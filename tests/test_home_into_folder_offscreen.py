"""首页会话框「收入文件夹」（2026-11-04 用户：「在首页上在ai对话框里面多加一个按键“收入文件夹”，此选项在用户放入文件时出现，
点击后会有“追加进已有”和“新建文件夹”两个功能选项」）。键在 `ui/widgets/prompt_box.py`，事在 `activity/home_activity.py`，
判据是整理页「放进云文件夹」那一份（`bll/formats/to_folder.put_into_folder`，那一半的细节由 `test_format_to_folder.py` 钉着）。

盯的几件：
- 框里没附件时那颗键不摆，挂上附件（本机文件或库里的文件）才露出来，拿掉又藏起来；放不了文件、用不了导入资料时根本不摆；
- 点它弹两项：追加进已有 / 新建文件夹；用不了新建订单、只看标过「信息收集完全」的账号只有第一项；
- 追加进已有：本机文件导进挑的那一单；库里没在任何文件夹里的散件归到那一单；
- 新建文件夹：真的多一单，附件挂在新那一单上；
- 取消什么都不做；放完附件照留在框里；列着 / 放着的时候那颗键灰着，同一批不放两回。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _txt(path: Path, text: str = "下单资料") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _conn():
    from bll.store import db

    return db.connect()


def _new_order(conn, customer: str, project: str = "") -> int:
    from bll.store.order_ops import create_order

    oid, _no = create_order(conn, customer=customer, project_name=project)
    return int(oid)


@pytest.fixture
def home():
    from activity.home_activity import HomeActivity

    page = HomeActivity()
    page._exec_dialogs = False                         # noqa: SLF001
    page._prompt._exec_dialogs = False                 # noqa: SLF001
    yield page
    page.close()
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _btn(home):
    return home._prompt._folder_btn                    # noqa: SLF001


def _actions(menu) -> list[str]:
    return [a.text() for a in menu.actions()]


def _trigger(home, text: str) -> None:
    menu = home.build_into_folder_menu()
    try:
        act = next(a for a in menu.actions() if a.text() == text)
        act.trigger()
    finally:
        menu.deleteLater()


# ---------------------------------------------------------------- 键什么时候露


def test_the_button_shows_only_while_files_are_attached(home, tmp_path) -> None:
    btn = _btn(home)
    assert btn.text() == "收入文件夹"
    assert btn.isHidden(), "没附件时不摆"
    a = _txt(tmp_path / "甲.txt")
    home._prompt.add_paths([str(a)])                   # noqa: SLF001
    assert not btn.isHidden(), "挂上本机文件就露出来"
    home._prompt.remove_path(str(a))                   # noqa: SLF001
    assert btn.isHidden(), "拿掉又藏起来"
    home._prompt.add_library([{"id": 7, "name": "库里的.pdf"}])   # noqa: SLF001
    assert not btn.isHidden(), "库里的文件也算附件"


def test_no_button_when_the_role_cannot_import(home, tmp_path, monkeypatch) -> None:
    from bll.auth import features

    home._prompt.add_paths([str(_txt(tmp_path / "甲.txt"))])   # noqa: SLF001
    assert not _btn(home).isHidden()
    monkeypatch.setattr(features, "allowed", lambda key, *a, **k: key != "orders.import")
    home._apply_features()                             # noqa: SLF001
    assert _btn(home).isHidden(), "用不了导入资料：整颗键不摆"
    monkeypatch.setattr(features, "allowed", lambda key, *a, **k: key != "chat.files")
    home._apply_features()                             # noqa: SLF001
    assert _btn(home).isHidden(), "放不了文件：也不摆"


def test_clicking_the_button_opens_the_two_item_menu(home, tmp_path, monkeypatch) -> None:
    home._prompt.add_paths([str(_txt(tmp_path / "甲.txt"))])   # noqa: SLF001
    built: list = []
    real = home.build_into_folder_menu

    def spy():
        menu = real()
        built.append(_actions(menu))
        return menu

    monkeypatch.setattr(home, "build_into_folder_menu", spy)
    _btn(home).click()
    assert built == [["追加进已有", "新建文件夹"]]


def test_no_new_folder_for_accounts_that_cannot_create(home, monkeypatch) -> None:
    from bll.auth import features, limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    menu = home.build_into_folder_menu()
    assert _actions(menu) == ["追加进已有"], "只看标过「信息收集完全」的账号不摆「新建文件夹」"
    menu.deleteLater()
    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: False)
    monkeypatch.setattr(features, "allowed", lambda key, *a, **k: key != "orders.new")
    menu = home.build_into_folder_menu()
    assert _actions(menu) == ["追加进已有"], "用不了新建订单也不摆"
    menu.deleteLater()


# ---------------------------------------------------------------- 放进去


def test_append_into_an_existing_folder(home, tmp_path, monkeypatch) -> None:
    conn = _conn()
    try:
        oid = _new_order(conn, "首页收入客户", "一号楼")
    finally:
        conn.close()
    a, b = _txt(tmp_path / "下单资料.txt"), _txt(tmp_path / "聊天说明.txt", "另一份")
    home._prompt.add_paths([str(a), str(b)])           # noqa: SLF001
    seen = {}

    def ask(orders):
        seen["orders"] = [o["id"] for o in orders]
        return oid

    monkeypatch.setattr(home, "_ask_folder", ask)
    _trigger(home, "追加进已有")
    assert oid in seen["orders"]
    said = home._note.text()                           # noqa: SLF001
    assert "已处理 2 份文件" in said, said
    conn = _conn()
    try:
        rows = conn.execute("SELECT src_path FROM files WHERE order_id = ?", (oid,)).fetchall()
        assert {Path(r["src_path"]).name for r in rows} == {"下单资料.txt", "聊天说明.txt"}
    finally:
        conn.close()
    assert len(home._prompt.attachments()) == 2, "附件照留在框里"   # noqa: SLF001
    assert _btn(home).isEnabled(), "放完了键又点得动"


def test_new_folder_is_created_and_the_files_land_in_it(home, tmp_path, monkeypatch) -> None:
    home._prompt.add_paths([str(_txt(tmp_path / "下单资料.txt"))])   # noqa: SLF001
    seen = {}

    def ask(customers):
        seen["customers"] = list(customers)
        return {"customer": "首页新建客户", "order_no": "", "project_name": "二号楼",
                "order_date": "2026-11-04", "delivery_date": ""}

    monkeypatch.setattr(home, "_ask_new_folder", ask)
    _trigger(home, "新建文件夹")
    assert "customers" in seen
    said = home._note.text()                           # noqa: SLF001
    assert said.startswith("已新建一单（订单号未提供）。"), said
    conn = _conn()
    try:
        row = conn.execute("SELECT id, customer, project_name FROM orders WHERE customer = ?",
                           ("首页新建客户",)).fetchone()
        assert row is not None and row["project_name"] == "二号楼"
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (row["id"],)).fetchone()[0] == 1
    finally:
        conn.close()


def test_a_loose_library_file_is_bound_to_the_picked_folder(home, tmp_path, monkeypatch) -> None:
    from bll.sources import importer

    conn = _conn()
    try:
        oid = _new_order(conn, "首页归散件客户")
        res = importer.import_file(conn, _txt(tmp_path / "库里的.txt", "库"), parse=False, order_id=None)
        fid = int(res.file_id)
    finally:
        conn.close()
    home._prompt.add_library([{"id": fid, "name": "库里的.txt"}])   # noqa: SLF001
    monkeypatch.setattr(home, "_ask_folder", lambda orders: oid)
    _trigger(home, "追加进已有")
    conn = _conn()
    try:
        assert conn.execute("SELECT order_id FROM files WHERE id = ?", (fid,)).fetchone()["order_id"] == oid
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1, "库里的文件不按缓存再导一遍"
    finally:
        conn.close()


def test_cancelling_puts_nothing_anywhere(home, tmp_path, monkeypatch) -> None:
    home._prompt.add_paths([str(_txt(tmp_path / "甲.txt"))])   # noqa: SLF001
    monkeypatch.setattr(home, "_ask_folder", lambda orders: None)
    monkeypatch.setattr(home, "_ask_new_folder", lambda customers: None)
    _trigger(home, "追加进已有")
    assert home._note.text() == "没有放进云文件夹。"     # noqa: SLF001
    _trigger(home, "新建文件夹")
    assert home._note.text() == "没有放进云文件夹。"     # noqa: SLF001
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    finally:
        conn.close()
    assert _btn(home).isEnabled()


def test_nothing_attached_puts_nothing(home) -> None:
    _trigger(home, "追加进已有")
    assert home._note.text() == "框里没有文件，没有放进云文件夹。"   # noqa: SLF001


def test_two_quick_picks_list_the_folders_once(home, tmp_path, monkeypatch) -> None:
    """点下去到订单文件夹列回来那一会儿键就灰着：连点两下不会列两趟、弹两扇。"""
    from activity import upload_tasks
    from bll.widgets import format_text as ft

    home._prompt.add_paths([str(_txt(tmp_path / "甲.txt"))])   # noqa: SLF001
    calls: list = []
    monkeypatch.setattr(upload_tasks, "run_task", lambda *a, **k: calls.append(k.get("label")))
    _trigger(home, "追加进已有")
    assert not _btn(home).isEnabled()
    _trigger(home, "新建文件夹")
    assert home._note.text() == ft.TO_FOLDER_BUSY       # noqa: SLF001
    assert calls == ["正在列订单文件夹"]


def test_the_menu_is_in_the_selftest_gate() -> None:
    """自检与 Win7 排查那份菜单名单里有它：菜单得被真 exec 过（PySide2 上 `QMenu.exec` 那次事故）。"""
    import inspect

    import main

    assert '"show_into_folder_menu"' in inspect.getsource(main.selftest_menu_targets)
