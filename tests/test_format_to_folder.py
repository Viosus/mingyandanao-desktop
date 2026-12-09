"""整理页「放进云文件夹」（2026-11-02 用户：「给整理功能增加一个功能：把所有放进文件框的文件都打包放进一个云文件夹
或者创建一个新云文件夹再把东西放进去」）。判据在 `bll/formats/to_folder.py`，页面在 `activity/format_activity.py`。

盯的几件：
- 本机文件走 `import_paths(order_id=那一单)`：登记进那一单（与资源页拖文件进文件夹同一条路）；
- 新建文件夹走 `create_order`：真的多一单，文件挂在新那一单上；客户空着一单不建、一份不放；
- 库里的文件不按缓存再导一遍：没在任何文件夹里的归过来（连带解析出的料单），本来就在的不动，
  **在别的文件夹里的不挪**（经它解析出来的料单挂在别的单上也算在别的单里——五路并集），库里没有了的点名；
- 同一份放两次只放一次；
- 资源页「新建订单」与这一扇是同一个类：客户空着「新建」灰着；
- 页面（2026-11-23 用户：「整理功能里面只显示一个“存进文件夹”按钮，默认存储所有页面上的文件」）：中间「放进云文件夹」与
  右栏「存进云文件夹」并成右栏一颗「存进文件夹」——框里的文件与转出来的文件一起存（`to_folder.put_all_into_folder`）；
  点了三项：存进本单（没有当前单灰着）/ 存进已有文件夹（挑一单）/ 新建文件夹（直接填几格）；不能新建的账号没有第三项；
  挑了一单 / 新建一单之后那一单钉成这一页的当前单；取消什么都不做；
- 「转出来的文件」能修改、改名、从列表里拿掉：改过的再存是换掉库里那一行，不多出一行；早先存进别的文件夹、没再改过的不带。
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


def _txt(path: Path, text: str = "料单") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _conn():
    from bll.store import db

    return db.connect()


def _new_order(conn, customer: str, project: str = "") -> int:
    from bll.store.order_ops import create_order

    oid, _no = create_order(conn, customer=customer, project_name=project)
    return int(oid)


def _register(conn, path: Path, order_id: int | None = None) -> int:
    """登记一份库里的文件（只登记档案），挂不挂单由 order_id 定。"""
    from bll.sources import importer

    res = importer.import_file(conn, path, parse=False, order_id=order_id)
    assert res.file_id is not None, res.message
    return int(res.file_id)


def _order_of_file(conn, fid: int):
    row = conn.execute("SELECT order_id FROM files WHERE id = ?", (int(fid),)).fetchone()
    return None if row is None else row["order_id"]


# ---------------------------------------------------------------- bll：put_into_folder


def test_local_files_go_into_the_picked_folder(tmp_path) -> None:
    from bll.formats.to_folder import BoxFile, put_into_folder

    a, b = _txt(tmp_path / "下单资料.txt"), _txt(tmp_path / "聊天截图说明.txt", "另一份")
    conn = _conn()
    try:
        oid = _new_order(conn, "放进去测试客户", "一号楼")
        got = put_into_folder(conn, [BoxFile(str(a)), BoxFile(str(b))], order_id=oid)
        assert got.ok and got.order["order_id"] == oid and not got.created
        assert got.order["customer"] == "放进去测试客户" and got.order["project"] == "一号楼"
        rows = [dict(r) for r in conn.execute("SELECT src_path FROM files WHERE order_id = ?", (oid,))]
        assert {Path(r["src_path"]).name for r in rows} == {"下单资料.txt", "聊天截图说明.txt"}
        assert "已处理 2 份文件" in got.said
    finally:
        conn.close()


def test_a_new_folder_is_created_and_the_files_land_in_it(tmp_path) -> None:
    from bll.formats.to_folder import BoxFile, put_into_folder

    a = _txt(tmp_path / "下单资料.txt")
    conn = _conn()
    try:
        got = put_into_folder(conn, [BoxFile(str(a))], new_order={
            "customer": "新建文件夹客户", "order_no": "", "project_name": "二号楼",
            "order_date": "2026-11-02", "delivery_date": "2026-11-20"})
        assert got.ok and got.created
        oid = got.order["order_id"]
        row = dict(conn.execute("SELECT customer, project_name, order_date, delivery_date, order_no FROM orders"
                                " WHERE id = ?", (oid,)).fetchone())
        assert row == {"customer": "新建文件夹客户", "project_name": "二号楼", "order_date": "2026-11-02",
                       "delivery_date": "2026-11-20", "order_no": ""}
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 1
        assert got.said.startswith("已新建一单（订单号未提供）。")
    finally:
        conn.close()


def test_a_folder_that_cannot_be_created_takes_no_files(tmp_path) -> None:
    from bll.formats.to_folder import BoxFile, put_into_folder

    a = _txt(tmp_path / "下单资料.txt")
    conn = _conn()
    try:
        before = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        got = put_into_folder(conn, [BoxFile(str(a))], new_order={"customer": "  "})
        assert not got.ok and got.order is None
        assert "客户名不能为空" in got.said and "没有放进去" in got.said
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == before
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0, "建不成一份都不放"
    finally:
        conn.close()


def test_library_files_are_sorted_by_where_they_are_now(tmp_path) -> None:
    """库里的文件不再导一遍：散件归过来（连带料单），本来就在的不动，在别的文件夹里的不挪，删掉了的点名。"""
    from bll.formats.to_folder import BoxFile, put_into_folder

    conn = _conn()
    try:
        target = _new_order(conn, "目标客户")
        other = _new_order(conn, "别家客户")
        loose = _register(conn, _txt(tmp_path / "散件.txt", "散件"))
        conn.execute("INSERT INTO material_lists(order_id, file_id) VALUES(NULL, ?)", (loose,))
        here = _register(conn, _txt(tmp_path / "本来就在.txt", "在这儿"), order_id=target)
        there = _register(conn, _txt(tmp_path / "别家的.txt", "别家"), order_id=other)
        # 只经解析出来的料单挂在别家那一单上（files.order_id 是空的）：五路并集里它在别家
        via_list = _register(conn, _txt(tmp_path / "料单挂在别家.txt", "料单"))
        conn.execute("INSERT INTO material_lists(order_id, file_id) VALUES(?, ?)", (other, via_list))
        conn.commit()
        cache = tmp_path / "cache"
        cache.mkdir()
        box = [BoxFile(str(cache / "a1"), "散件.txt", loose), BoxFile(str(cache / "a2"), "本来就在.txt", here),
               BoxFile(str(cache / "a3"), "别家的.txt", there), BoxFile(str(cache / "a4"), "料单挂在别家.txt", via_list),
               BoxFile(str(cache / "a5"), "删掉了的.txt", 987654)]
        got = put_into_folder(conn, box, order_id=target)
        assert got.ok
        assert (got.attached, got.already) == (1, 1)
        assert got.elsewhere == ["别家的.txt", "料单挂在别家.txt"]
        assert got.missing == ["删掉了的.txt"]
        assert _order_of_file(conn, loose) == target
        assert conn.execute("SELECT order_id FROM material_lists WHERE file_id = ?", (loose,)).fetchone()[0] == target, \
            "散件解析出来的料单跟着归过来"
        assert _order_of_file(conn, there) == other, "在别的文件夹里的不挪"
        assert _order_of_file(conn, via_list) is None
        assert conn.execute("SELECT order_id FROM material_lists WHERE file_id = ?", (via_list,)).fetchone()[0] == other
        assert "1 份本来就在这个文件夹里" in got.said
        assert "2 份在别的订单文件夹里，没有挪：别家的.txt、料单挂在别家.txt" in got.said
        assert "1 份库里已经没有了" in got.said
        # 库里的文件一份都没按缓存路径再登记一遍
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 4
    finally:
        conn.close()


def test_the_same_file_twice_is_put_in_once(tmp_path, monkeypatch) -> None:
    from bll.formats.to_folder import BoxFile, put_into_folder
    from bll.sources import importer

    seen: list = []
    real = importer.import_paths

    def spy(conn, paths, **kw):
        seen.append(list(paths))
        return real(conn, paths, **kw)

    monkeypatch.setattr(importer, "import_paths", spy)
    a = _txt(tmp_path / "下单资料.txt")
    conn = _conn()
    try:
        oid = _new_order(conn, "重复客户")
        same = str(a).replace("\\", "/").upper() if os.name == "nt" else str(a)
        put_into_folder(conn, [BoxFile(str(a)), BoxFile(same)], order_id=oid)
        assert seen == [[str(a)]]
    finally:
        conn.close()


def test_nothing_in_the_box_puts_nothing() -> None:
    from bll.formats.to_folder import put_into_folder
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        got = put_into_folder(conn, [], order_id=1)
        assert not got.ok and got.said == ft.TO_FOLDER_NOTHING
    finally:
        conn.close()


def test_a_missing_folder_takes_no_files(tmp_path) -> None:
    from bll.formats.to_folder import BoxFile, put_into_folder
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        got = put_into_folder(conn, [BoxFile(str(_txt(tmp_path / "甲.txt")))], order_id=424242)
        assert not got.ok and got.said == ft.TO_FOLDER_GONE
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    finally:
        conn.close()


def test_sheet_picks_reach_the_import(tmp_path, monkeypatch) -> None:
    """框里勾了哪几张 Excel 表，解析时只读那几张（同眼睛「新建订单文件夹」那块面板）。"""
    from bll.formats import sheet_pick
    from bll.formats.to_folder import BoxFile, put_into_folder
    from bll.sources import importer

    a = _txt(tmp_path / "料单.txt")
    seen = {}

    def fake(conn, paths, **kw):
        seen["keep"] = sheet_pick.keep(str(a), "Sheet2")
        seen["drop"] = sheet_pick.keep(str(a), "Sheet1")
        return [], "已处理 1 份文件。", False

    monkeypatch.setattr(importer, "import_paths", fake)
    conn = _conn()
    try:
        oid = _new_order(conn, "勾表客户")
        put_into_folder(conn, [BoxFile(str(a))], order_id=oid, sheets={str(a): ["Sheet2"]})
        assert seen == {"keep": True, "drop": False}
    finally:
        conn.close()


# ---------------------------------------------------------------- 页面


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    _app.processEvents()
    yield p
    from tests.probes_pages import wait_workers

    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _menu_action(page, label: str):
    for act in page.build_folder_menu().actions():
        if act.text() == label:
            return act
    return None


def _doc_kind_and_order(conn, path: Path):
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path = ?", (str(path),)).fetchone()
    return None if row is None else (row["doc_kind"], row["order_id"])


def test_there_is_one_folder_button_with_three_choices(page) -> None:
    """中间「放进云文件夹」与右栏「存进云文件夹」并成一颗「存进文件夹」；点了三项，没有当前单时「存进本单」灰着。"""
    from PySide6.QtWidgets import QPushButton

    from bll.widgets import format_text as ft

    assert not hasattr(page, "_save_folder_btn"), "右栏那颗「存进云文件夹」并进来了"
    btn = page._folder_btn                                       # noqa: SLF001
    assert btn.text() == ft.SAVE_TO_FOLDER == "存进文件夹" and btn.isEnabled()
    texts = [b.text() for b in page.findChildren(QPushButton)]
    assert "放进云文件夹" not in texts and "存进云文件夹" not in texts
    assert texts.count("存进文件夹") == 1, "整页只有这一颗"
    assert page._product_box_w.isAncestorOf(btn), "摆在「转出来的文件」那一栏下面"   # noqa: SLF001
    acts = page.build_folder_menu().actions()
    assert [a.text() for a in acts] == ["存进本单", "存进已有文件夹", "新建文件夹"]
    assert [a.isEnabled() for a in acts] == [False, True, True]
    assert page.show_folder_menu() is not None, "离屏只建不弹"


def test_nothing_on_the_page_stores_nothing(page) -> None:
    from bll.widgets import format_text as ft

    assert page._on_save_to_folder("existing") == ft.SAVE_NOTHING == page._hint.text()   # noqa: SLF001
    assert page._on_save_to_folder("new") == ft.SAVE_NOTHING                              # noqa: SLF001


def test_picking_a_folder_stores_the_box_and_the_products_and_pins_it(page, tmp_path, monkeypatch) -> None:
    """页面上的全部文件一起存：框里两份（导入进那一单）+ 转出来的两份（按各自的单据类型登记，不用先选中）。"""
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        oid = _new_order(conn, "页面挑一单客户", "三号楼")
    finally:
        conn.close()
    a, b = _txt(tmp_path / "甲.txt"), _txt(tmp_path / "乙.txt", "乙")
    page.open_paths([str(a), str(b)])
    contract = _txt(tmp_path / "加工承揽合同.xlsx", "合同")
    sheet = _txt(tmp_path / "图纸清单.xlsx", "清单")
    page._add_product(str(contract), "Excel", doc_kind="converted")        # noqa: SLF001
    page._add_product(str(sheet), "Excel", doc_kind="drawing_sheets")      # noqa: SLF001
    seen = {}

    def ask(orders, current):
        seen["orders"] = [o["id"] for o in orders]
        return "picked", oid

    monkeypatch.setattr(page, "_ask_folder", ask)
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: pytest.fail("挑已有的不弹新建那一扇"))
    _menu_action(page, ft.PRODUCTS_INTO_EXISTING).trigger()
    _app.processEvents()
    said = page._hint.text()                                               # noqa: SLF001
    assert oid in seen["orders"]
    assert "已处理 2 份文件" in said and "转出来的 2 份已存进" in said, said
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 4
        assert _doc_kind_and_order(conn, contract) == ("converted", oid), "单据类型照它自己的，不改写成 export"
        assert _doc_kind_and_order(conn, sheet) == ("drawing_sheets", oid)
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid, "存进去的那一单钉成这一页的当前单"
    assert "三号楼" in page._ctx_label.text()                   # noqa: SLF001
    assert page._folder_btn.isEnabled(), "存完了键又点得动"     # noqa: SLF001
    assert page._src_box.paths(), "框里的文件照留（还要转）"    # noqa: SLF001
    assert page._products.rowCount() == 2, "转出来的文件照留"   # noqa: SLF001


def test_only_the_box_is_stored_when_nothing_was_converted(page, tmp_path, monkeypatch) -> None:
    """没转出来就只存放进去的文件。"""
    conn = _conn()
    try:
        oid = _new_order(conn, "只有框客户")
    finally:
        conn.close()
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", oid))
    said = page._on_save_to_folder("existing")                 # noqa: SLF001
    assert "已处理 1 份文件" in said and "转出来的" not in said
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 1
    finally:
        conn.close()


def test_only_the_products_are_stored_when_the_box_is_empty(page, tmp_path, monkeypatch) -> None:
    conn = _conn()
    try:
        oid = _new_order(conn, "只有产物客户")
    finally:
        conn.close()
    made = _txt(tmp_path / "订单.xlsx", "订单")
    page._add_product(str(made), "Excel", doc_kind="converted")           # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", oid))
    said = page._on_save_to_folder("existing")                 # noqa: SLF001
    assert said.startswith("转出来的 1 份已存进") and said == page._hint.text()   # noqa: SLF001
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, made) == ("converted", oid)
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_a_new_folder_from_the_page(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    made = _txt(tmp_path / "对账单.xlsx", "对账")
    page._add_product(str(made), "Excel", doc_kind="converted")           # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda *a: pytest.fail("新建不先挑一单"))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: {
        "customer": "页面新建客户", "order_no": "", "project_name": "四号楼",
        "order_date": "2026-11-02", "delivery_date": ""})
    _menu_action(page, ft.TO_FOLDER_NEW).trigger()
    said = page._hint.text()                                               # noqa: SLF001
    assert said.startswith("已新建一单（订单号未提供）。") and "转出来的 1 份已存进" in said
    conn = _conn()
    try:
        row = conn.execute("SELECT id FROM orders WHERE customer = ?", ("页面新建客户",)).fetchone()
        assert row is not None
        oid = int(row["id"])
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 2
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_cancelling_puts_nothing_anywhere(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    made = _txt(tmp_path / "合同.xlsx", "合同")
    page._add_product(str(made), "Excel", doc_kind="converted")           # noqa: SLF001
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: None)
    assert page._on_save_to_folder("new") == ft.SAVE_CANCELLED == "没有存进文件夹。"   # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("cancel", None))
    assert page._on_save_to_folder("existing") == ft.SAVE_CANCELLED       # noqa: SLF001
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    finally:
        conn.close()


def test_who_cannot_create_a_folder_gets_no_new_choice(page, monkeypatch) -> None:
    """只看标过「信息收集完全」的账号、岗位用不了「新建订单」的：没有「新建文件夹」那一项（`to_folder.can_new_folder`）。"""
    from bll.auth import features, limits
    from bll.widgets import format_text as ft

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    assert ft.TO_FOLDER_NEW not in [a.text() for a in page.build_folder_menu().actions()]
    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: False)
    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "orders.new" and real(key, ident))
    assert [a.text() for a in page.build_folder_menu().actions()] == ["存进本单", "存进已有文件夹"]


def test_two_quick_clicks_list_the_folders_once(page, tmp_path, monkeypatch) -> None:
    """点下去到订单文件夹列回来那一会儿键就灰着：连点两下不会列两趟、弹两扇。"""
    from activity import upload_tasks
    from bll.widgets import format_text as ft

    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    calls: list = []
    monkeypatch.setattr(upload_tasks, "run_task", lambda *a, **k: calls.append(k.get("label")))
    page._on_save_to_folder("existing")                        # noqa: SLF001
    assert not page._folder_btn.isEnabled()                    # noqa: SLF001
    assert page._on_save_to_folder("existing") == ft.SAVE_BUSY  # noqa: SLF001
    assert page._save_to_current() == ft.SAVE_BUSY              # noqa: SLF001
    assert calls == ["正在列订单文件夹"]


def test_order_choice_stores_into_the_current_order(page, tmp_path, monkeypatch) -> None:
    """「存进本单」：有当前单才点得动，存进当前单（之前挑过的那一单就钉成了当前单）；没有当前单硬调照实说、不存。"""
    from bll.widgets import format_text as ft

    assert page._save_to_current() == "没有当前单，没有存进文件夹。"          # noqa: SLF001
    conn = _conn()
    try:
        oid = _new_order(conn, "三项·本单客户", "十一号楼")
    finally:
        conn.close()
    first = _txt(tmp_path / "一.xlsx", "一")
    page._add_product(str(first), "Excel", doc_kind="converted")   # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", oid))
    _menu_action(page, ft.PRODUCTS_INTO_EXISTING).trigger()
    assert page.order_context()["order_id"] == oid
    act = _menu_action(page, ft.PRODUCTS_INTO_ORDER)
    assert act is not None and act.isEnabled(), "有了当前单「存进本单」点得动"
    second = _txt(tmp_path / "二.xlsx", "二")
    page._add_product(str(second), "Excel", doc_kind="converted")  # noqa: SLF001
    act.trigger()
    said = page._hint.text()                                         # noqa: SLF001
    assert "转出来的 1 份已存进" in said and "转出来的 1 份本来就在这个文件夹里" in said, said
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, second) == ("converted", oid)
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 2
    finally:
        conn.close()


def test_library_files_in_the_box_carry_their_ids(page, tmp_path) -> None:
    """从库里取回来的那份（框里记着编号）交给 bll 时带着编号，本机的不带。"""
    conn = _conn()
    try:
        fid = _register(conn, _txt(tmp_path / "库里的.txt", "库"))
    finally:
        conn.close()
    cached = _txt(tmp_path / "0123abcd.txt", "库")
    local = _txt(tmp_path / "本机的.txt")
    page.open_path(str(cached), name="库里的.txt", file_id=fid)
    page.open_paths([str(local)])
    files = {Path(f.path).name: f for f in page._box_files()}  # noqa: SLF001
    assert files["0123abcd.txt"].file_id == fid and files["0123abcd.txt"].name == "库里的.txt"
    assert files["本机的.txt"].file_id is None


# ---------------------------------------------------------------- 新建那一扇


def test_the_new_order_dialog_needs_a_customer() -> None:
    from bll import clock
    from ui.widgets.new_order_dialog import NewOrderDialog

    dlg = NewOrderDialog(None, customers=["山东冠鲁"])
    try:
        assert not dlg._ok.isEnabled(), "客户空着「新建」灰着"      # noqa: SLF001
        dlg._customer.setText("山东冠鲁")                           # noqa: SLF001
        assert dlg._ok.isEnabled()                                  # noqa: SLF001
        assert dlg.values() == {"customer": "山东冠鲁", "order_no": "", "project_name": "",
                                "order_date": clock.today_str(), "delivery_date": "",
                                "private": False}          # 2026-12-08「不公开」，缺省不勾
        names = [dlg._edits[k].accessibleName() for k in dlg._edits]   # noqa: SLF001
        assert names == ["客户", "订单号", "项目", "下单日期", "交货日期"]
    finally:
        dlg.deleteLater()


# ---------------------------------------------------------------- 「转出来的文件」存进指定云文件夹（同日第二件）


def test_products_go_into_the_picked_folder_with_their_own_doc_kind(tmp_path) -> None:
    from bll.formats.to_folder import Made, put_all_into_folder

    contract = _txt(tmp_path / "加工承揽合同.xlsx", "合同")
    sheet = _txt(tmp_path / "图纸清单.xlsx", "清单")
    conn = _conn()
    try:
        oid = _new_order(conn, "产物客户", "六号楼")
        got = put_all_into_folder(conn, [], [Made(str(contract), "converted"), Made(str(sheet), "drawing_sheets"),
                                             Made(str(contract), "converted")], order_id=oid)
        assert got.ok and got.order["order_id"] == oid and got.attached == 2
        assert _doc_kind_and_order(conn, contract) == ("converted", oid), "单据类型照它自己的，不改写成 export"
        assert _doc_kind_and_order(conn, sheet) == ("drawing_sheets", oid)
        assert got.said.startswith("转出来的 2 份已存进")
    finally:
        conn.close()


def test_a_product_already_in_another_folder_is_not_reported_as_saved(tmp_path) -> None:
    """库里一份文件只归一单：早先存进过别的单的，登记完还留在那一单——照实说「没有挪」，不报成「已存进」。"""
    from bll.formats.to_folder import Made, put_all_into_folder

    made = _txt(tmp_path / "订单.xlsx", "订单")
    conn = _conn()
    try:
        first = _new_order(conn, "早先那一单")
        second = _new_order(conn, "这回挑的")
        put_all_into_folder(conn, [], [Made(str(made), "converted")], order_id=first)
        got = put_all_into_folder(conn, [], [Made(str(made), "converted")], order_id=second)
        assert got.ok and got.attached == 0 and got.elsewhere == ["订单.xlsx"]
        assert "1 份在别的订单文件夹里，没有挪：订单.xlsx" in got.said and "已存进" not in got.said
        assert _doc_kind_and_order(conn, made) == ("converted", first)
    finally:
        conn.close()


def test_products_into_a_new_folder_and_nothing_on_the_page(tmp_path) -> None:
    from bll.formats.to_folder import Made, put_all_into_folder
    from bll.widgets import format_text as ft

    made = _txt(tmp_path / "对账单.xlsx", "对账")
    conn = _conn()
    try:
        nothing = put_all_into_folder(conn, [], [], order_id=1)
        assert not nothing.ok and nothing.said == ft.SAVE_NOTHING
        got = put_all_into_folder(conn, [], [Made(str(made), "converted")],
                                  new_order={"customer": "产物新建客户", "project_name": "七号楼"})
        assert got.ok and got.created and got.said.startswith("已新建一单（订单号未提供）。转出来的 1 份已存进")
        assert _doc_kind_and_order(conn, made) == ("converted", got.order["order_id"])
        bad = put_all_into_folder(conn, [], [Made(str(made), "converted")], new_order={"customer": ""})
        assert not bad.ok and "客户名不能为空" in bad.said
    finally:
        conn.close()


# ---------------------------------------------------------------- 改过的再存：换掉库里那一行（2026-11-23）


def _older(path: Path, seconds: int = 30) -> None:
    """把这份文件的改动时间往前拨：之后再写它，改动时间一定比登记时那一刻新。"""
    st = path.stat()
    os.utime(path, (st.st_atime - seconds, st.st_mtime - seconds))


def test_a_changed_product_replaces_its_row_instead_of_adding_one(tmp_path) -> None:
    """转出来的文件存进去之后人又改了内容，再存：库里还是那一行（内容换成新的），文件夹里不多出一份同名的。"""
    from bll.formats.to_folder import Made, put_all_into_folder
    from bll.store.stores import file_sha256

    made = _txt(tmp_path / "合同.xlsx", "第一版")
    _older(made)
    conn = _conn()
    try:
        oid = _new_order(conn, "改过再存客户")
        first = put_all_into_folder(conn, [], [Made(str(made), "converted")], order_id=oid)
        assert first.ok and first.attached == 1 and list(first.product_ids) == [str(made)]
        fid = first.product_ids[str(made)]
        made.write_text("第二版：改过了", encoding="utf-8")
        again = put_all_into_folder(conn, [], [Made(str(made), "converted")], order_id=oid)
        assert again.ok and again.updated == 1 and again.attached == 0 and "1 份改过的已换成新的" in again.said
        rows = conn.execute("SELECT id, sha256 FROM files WHERE order_id = ?", (oid,)).fetchall()
        assert [int(r["id"]) for r in rows] == [fid], "还是那一行，没有多出一行"
        assert rows[0]["sha256"] == file_sha256(made), "内容换成了改过的那一份"
        same = put_all_into_folder(conn, [], [Made(str(made), "converted")], order_id=oid)
        assert same.updated == 0 and same.already == 1 and "本来就在这个文件夹里" in same.said
    finally:
        conn.close()


def test_a_product_registered_at_conversion_is_adopted_not_duplicated(tmp_path) -> None:
    """转换那一刻登记过（还没挂单）的那一行：存进文件夹时挂上这一单，改过内容 / 改过名的一并换掉——不另登记一行。"""
    from bll.formats import product_files
    from bll.formats.to_folder import Made, put_all_into_folder
    from bll.store import stores

    made = _txt(tmp_path / "订单_原名.xlsx", "转出来那一刻")
    _older(made)
    conn = _conn()
    try:
        fid = stores.register_export(conn, str(made), doc_kind="converted")   # 转换那一刻：没挂单
        assert fid is not None
        made.write_text("人改过的内容", encoding="utf-8")
        new, said = product_files.rename(str(made), "261123甲公司订单")
        assert new and Path(new).name == "261123甲公司订单.xlsx" and said == "已改名：261123甲公司订单.xlsx。"
        oid = _new_order(conn, "认回那一行客户")
        got = put_all_into_folder(conn, [], [Made(new, "converted", was=[str(made)])], order_id=oid)
        assert got.ok and got.attached == 1 and got.product_ids == {new: int(fid)}
        rows = conn.execute("SELECT id, order_id, src_path, sha256, doc_kind FROM files").fetchall()
        assert len(rows) == 1, "没有另登记一行"
        row = rows[0]
        assert (int(row["id"]), row["order_id"], row["src_path"], row["doc_kind"]) == (int(fid), oid, new, "converted")
        assert row["sha256"] == stores.file_sha256(new)
    finally:
        conn.close()


def test_rename_keeps_the_suffix_and_refuses_bad_names(tmp_path) -> None:
    from bll.formats import product_files
    from bll.widgets import format_text as ft

    made = _txt(tmp_path / "合同.xlsx", "合同")
    other = _txt(tmp_path / "已有的.xlsx", "别的")
    assert product_files.rename(str(made), "  ") == ("", ft.RENAME_EMPTY)
    assert product_files.rename(str(made), "合同") == ("", ft.RENAME_SAME)
    assert product_files.rename(str(made), "合同.xlsx") == ("", ft.RENAME_SAME), "带着原来的后缀也认得出没变"
    new, said = product_files.rename(str(made), "甲/乙")
    assert new == "" and said == "名字里不能有 /，没有改名。"
    assert product_files.rename(str(made), "已有的") == ("", ft.RENAME_EXISTS)
    assert other.read_text(encoding="utf-8") == "别的", "同名的那一份没被盖掉"
    new, said = product_files.rename(str(made), "新合同.pdf")
    assert Path(new).name == "新合同.pdf.xlsx", "后缀不许改：别的后缀照字面当名字的一部分"
    assert not made.exists() and Path(new).read_text(encoding="utf-8") == "合同"
    assert product_files.rename(str(made), "再改")[1] == "「合同.xlsx」已经不在了。"


def test_the_page_renames_a_product_and_the_folder_shows_the_new_name(page, tmp_path, monkeypatch) -> None:
    """页面上改名：表上那一行、行缓存跟着换；存进文件夹之后库里那一行叫新名字；再改名再存还是那一行。"""
    import activity.format_activity as fa

    conn = _conn()
    try:
        oid = _new_order(conn, "页面改名客户")
    finally:
        conn.close()
    made = _txt(tmp_path / "转出来的.xlsx", "合同")
    page._add_product(str(made), "Excel", doc_kind="converted")           # noqa: SLF001
    assert page.rename_product() == "", "离屏不弹窗、不给名字：什么都不做"
    said = page.rename_product(new_name="261123页面改名客户")
    new = tmp_path / "261123页面改名客户.xlsx"
    assert said == "已改名：261123页面改名客户.xlsx。" == page._hint.text()   # noqa: SLF001
    assert new.is_file() and not made.exists()
    assert page._products.path_of(0) == str(new)                           # noqa: SLF001
    assert page._product_rows[0]["src_path"] == str(new) and page._product_rows[0]["was"] == [str(made)]   # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", oid))
    page._on_save_to_folder("existing")                                    # noqa: SLF001
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, new) == ("converted", oid)
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        conn.close()
    assert page._product_rows[0]["was"] == [] and page._product_rows[0]["file_id"]   # noqa: SLF001
    # 弹窗问名字那条路：填了才改，取消不动
    page._exec_dialogs = True                                              # noqa: SLF001
    monkeypatch.setattr(fa, "_ask_name", lambda parent, title, label, text: None)
    assert page.rename_product() == "" and new.is_file()
    asked = {}

    def ask(parent, title, label, text):
        asked.update(title=title, label=label, text=text)
        return "终稿"

    monkeypatch.setattr(fa, "_ask_name", ask)
    assert page.rename_product() == "已改名：终稿.xlsx。"
    assert asked == {"title": "改名", "label": "文件名", "text": "261123页面改名客户"}, "编辑框里先放着现在的名字（不带后缀）"
    page._exec_dialogs = False                                             # noqa: SLF001
    page._save_to_current()                                                # noqa: SLF001
    conn = _conn()
    try:
        rows = conn.execute("SELECT src_path, order_id FROM files").fetchall()
        assert [(r["src_path"], r["order_id"]) for r in rows] == [(str(tmp_path / "终稿.xlsx"), oid)], "还是那一行，名字换成新的"
    finally:
        conn.close()
    assert "1 份改过的已换成新的" in page._hint.text()                       # noqa: SLF001


def test_products_stored_in_another_folder_are_left_out_unless_touched(page, tmp_path, monkeypatch) -> None:
    """早先存进了别的文件夹、之后没改过的那几份：这一趟不带（它已经在它那个文件夹里），也不报「没有挪」；改过的照带。"""
    conn = _conn()
    try:
        first = _new_order(conn, "早先那一单")
        second = _new_order(conn, "这回挑的")
    finally:
        conn.close()
    old = _txt(tmp_path / "上一单的合同.xlsx", "上一单")
    page._add_product(str(old), "Excel", doc_kind="converted")            # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", first))
    page._on_save_to_folder("existing")                                    # noqa: SLF001
    fresh = _txt(tmp_path / "这一单的合同.xlsx", "这一单")
    page._add_product(str(fresh), "Excel", doc_kind="converted")          # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", second))
    said = page._on_save_to_folder("existing")                             # noqa: SLF001
    assert said.startswith("转出来的 1 份已存进") and "没有挪" not in said, said
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, old) == ("converted", first)
        assert _doc_kind_and_order(conn, fresh) == ("converted", second)
    finally:
        conn.close()
    assert [m.name for m in page._products_to_store(first)] == ["上一单的合同.xlsx"]   # noqa: SLF001 - 存回它自己那一单照带


def test_dropping_a_product_takes_it_off_the_list_only(page, tmp_path) -> None:
    one, two = _txt(tmp_path / "合同一.xlsx", "一"), _txt(tmp_path / "合同二.xlsx", "二")
    page._add_product(str(one), "Excel", doc_kind="converted")            # noqa: SLF001
    page._add_product(str(two), "Excel", doc_kind="converted")            # noqa: SLF001
    assert page.drop_products() == "「转出来的文件」里没有选中哪一份。", "两份、一份都没选中：不知道拿哪一份"
    row = next(r for r in page._product_rows if r["src_path"] == str(one))   # noqa: SLF001
    assert page.drop_products([row]) == "已从列表里拿掉：合同一.xlsx。"
    assert page._products.rowCount() == 1 and page._products.path_of(0) == str(two)   # noqa: SLF001
    assert one.is_file(), "文件本身不删"
    assert [m.name for m in page._products_to_store(None)] == ["合同二.xlsx"]         # noqa: SLF001


def test_edit_and_rename_sit_under_the_products_and_in_the_row_menu(page, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QMenu

    from bll import files_open

    assert page._edit_btn.text() == "修改" and page._rename_btn.text() == "改名"     # noqa: SLF001
    assert page._edit_btn.toolTip() == "" and page._rename_btn.toolTip() == ""      # noqa: SLF001
    assert page.edit_product() == "「转出来的文件」里没有选中哪一份。"
    made = _txt(tmp_path / "说明.txt", "文字")
    page._add_product(str(made), "文字", doc_kind="converted")            # noqa: SLF001
    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda p: (opened.append(str(p)) or True, "已打开"))
    assert page.edit_product() == "已打开" and opened == [str(made)], "不是 Excel：交给电脑上的程序（只有一份不用选）"
    menu = QMenu()
    menu.anchor_row = page._product_rows[0]                                # noqa: SLF001
    page._product_menu_extra(menu, [page._product_rows[0]])                # noqa: SLF001
    texts = [a.text() for a in menu.actions() if a.text()]
    assert texts[:6] == ["预览", "发送到", "修改", "改名", "从列表里拿掉", "对照"]   # 预览、发送到 2026-12-07 第 9 条
    made.unlink()
    assert page.edit_product() == "「说明.txt」已经不在了。"


def test_editing_an_excel_product_opens_it_in_the_app_by_file_id(page, tmp_path) -> None:
    """Excel 的那一份在应用里改：按库里登记着它的那一行的编号跳去 Excel 页（保存时回传到那一行）；没登记过的先登记。"""
    made = _txt(tmp_path / "合同.xlsx", "合同")
    page._add_product(str(made), "Excel", doc_kind="converted")           # noqa: SLF001
    went = []
    page.navigate.connect(lambda key, params: went.append((key, dict(params or {}))))
    page.edit_product()
    _app.processEvents()
    conn = _conn()
    try:
        row = conn.execute("SELECT id, doc_kind, order_id FROM files WHERE src_path = ?", (str(made),)).fetchone()
    finally:
        conn.close()
    assert row is not None and row["doc_kind"] == "converted" and row["order_id"] is None, "照它自己的单据类型登记、不挂单"
    assert went == [("excel", {"path": str(made), "file_id": int(row["id"])})]
    assert page._product_rows[0]["file_id"] == int(row["id"])              # noqa: SLF001


# ---------------------------------------------------------------- 新建那一扇预填转格式时填过的客户与交期（2026-11-23）


def _form(customer: str = "", delivery: str = "", *, in_values: bool = False) -> dict:
    """一份转出来的单据真印出去的那一份（产物上记着的 `erp`）。"""
    got = {"customer": customer, "delivery_date": delivery}
    return {"layout": "contract", "data": {} if in_values else got, "values": got if in_values else {}}


def test_prefill_takes_the_customer_and_delivery_the_conversion_printed() -> None:
    from bll.formats.to_folder import new_folder_prefill

    got = new_folder_prefill([_form("山东冠鲁建设集团有限公司", "2026 年 09月 30日")])
    assert got == {"customer": "山东冠鲁建设集团有限公司", "delivery_date": "2026-09-30"}, "交货日期写成 YYYY-MM-DD"
    assert new_folder_prefill([_form("冠鲁", "2026-10-08", in_values=True)]) == {
        "customer": "冠鲁", "delivery_date": "2026-10-08"}, "data 里没有就看 values"
    assert new_folder_prefill([]) == {"customer": "", "delivery_date": ""}
    assert new_folder_prefill([None, {"layout": "order"}]) == {"customer": "", "delivery_date": ""}


def test_prefill_leaves_a_field_empty_when_the_conversions_disagree() -> None:
    """几份说法不一样的那一格空着（不替人挑）；说法一样（多一个空格、全角半角）照填；空着的那几份不算一种说法。"""
    from bll.formats.to_folder import new_folder_prefill

    got = new_folder_prefill([_form("甲公司", "2026-09-30"), _form("乙公司", "2026 年 09月 30日")])
    assert got == {"customer": "", "delivery_date": "2026-09-30"}
    got = new_folder_prefill([_form("山东冠鲁（A地块）", ""), _form("山东冠鲁 (A地块)", "2026-10-01")])
    assert got == {"customer": "山东冠鲁（A地块）", "delivery_date": "2026-10-01"}


def test_prefill_does_not_turn_an_agreement_into_a_date() -> None:
    """交期写成一句约定（「定金到账后 15 个工作日」）认不出日子：空着，不编一个日子（那一格只收日期）。"""
    from bll.formats.to_folder import new_folder_prefill

    assert new_folder_prefill([_form("冠鲁", "定金到账后 15 个工作日")]) == {"customer": "冠鲁", "delivery_date": ""}


def test_the_new_order_dialog_takes_a_delivery_date() -> None:
    from ui.widgets.new_order_dialog import NewOrderDialog

    dlg = NewOrderDialog(None, customer="冠鲁", delivery_date="2026-09-30")
    try:
        assert dlg.values()["customer"] == "冠鲁" and dlg.values()["delivery_date"] == "2026-09-30"
    finally:
        dlg.deleteLater()
    dlg = NewOrderDialog(None, delivery_date="9月30日前")
    try:
        assert dlg.values()["delivery_date"] == "", "不是 YYYY-MM-DD 的当没给（那一格只读点选，建单也只收这一种）"
    finally:
        dlg.deleteLater()


def _shown_new_folder(monkeypatch, *, accept: bool) -> dict:
    """让新建那一扇真建出来、不真 exec：记下它弹出来时那几格（`accept` = 点「新建并放进去」）。"""
    from ui.widgets.new_order_dialog import NewOrderDialog

    seen: dict = {}

    def fake_exec(dlg):
        seen.update(dlg.values())
        return 1 if accept else 0

    monkeypatch.setattr(NewOrderDialog, "exec", fake_exec)
    return seen


def test_new_folder_fills_what_the_conversion_had(page, tmp_path, monkeypatch) -> None:
    """转过合同（客户、交期是缺漏确认窗里补的也一样记在产物上）：「存进文件夹 → 新建文件夹」那一扇先填好，点了就建成那样。"""
    src = _txt(tmp_path / "下单资料.txt", "需方 冠鲁")
    page.open_paths([str(src)])
    made = _txt(tmp_path / "加工承揽合同.xlsx", "合同")
    page._erp_by_path = {str(made): _form("预填·冠鲁", "2026 年 09月 30日")}   # noqa: SLF001
    page._add_product(str(made), "Excel", doc_kind="converted")               # noqa: SLF001
    page._exec_dialogs = True                                                  # noqa: SLF001
    seen = _shown_new_folder(monkeypatch, accept=True)
    page._on_save_to_folder("new")                                             # noqa: SLF001
    assert seen["customer"] == "预填·冠鲁" and seen["delivery_date"] == "2026-09-30"
    conn = _conn()
    try:
        row = conn.execute("SELECT delivery_date FROM orders WHERE customer = ?", ("预填·冠鲁",)).fetchone()
        assert row is not None and row["delivery_date"] == "2026-09-30"
    finally:
        conn.close()


def test_new_folder_is_not_prefilled_from_products_already_stored_elsewhere(page, tmp_path, monkeypatch) -> None:
    """上一单的那份合同已经存进了它自己的文件夹（没再改过）：这一趟不带它，新建那一扇也不带上一单的客户。"""
    conn = _conn()
    try:
        first = _new_order(conn, "甲公司")
    finally:
        conn.close()
    made = _txt(tmp_path / "合同.xlsx", "合同")
    page._erp_by_path = {str(made): _form("甲公司", "2026-09-30")}             # noqa: SLF001
    page._add_product(str(made), "Excel", doc_kind="converted")               # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current: ("picked", first))
    page._on_save_to_folder("existing")                                        # noqa: SLF001
    page.open_paths([str(_txt(tmp_path / "另一单.txt", "需方 乙"))])
    page._exec_dialogs = True                                                  # noqa: SLF001
    seen = _shown_new_folder(monkeypatch, accept=False)
    assert page._on_save_to_folder("new") == "没有存进文件夹。"                   # noqa: SLF001
    assert seen["customer"] == "" and seen["delivery_date"] == ""


def test_new_folder_fills_only_what_the_products_agree_on(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    one, two = _txt(tmp_path / "合同一.xlsx", "一"), _txt(tmp_path / "合同二.xlsx", "二")
    page._erp_by_path = {str(one): _form("甲公司", "2026-09-30"), str(two): _form("乙公司", "2026 年 09月 30日")}   # noqa: SLF001
    page._add_product(str(one), "Excel", doc_kind="converted")                # noqa: SLF001
    page._add_product(str(two), "Excel", doc_kind="converted")                # noqa: SLF001
    page._exec_dialogs = True                                                  # noqa: SLF001
    seen = _shown_new_folder(monkeypatch, accept=False)
    _menu_action(page, ft.TO_FOLDER_NEW).trigger()
    assert seen["customer"] == "", "客户两份不一样：空着，不替人挑"
    assert seen["delivery_date"] == "2026-09-30", "交期两份一样（写法不同）：照填"
    page.drop_products([next(r for r in page._product_rows if r["src_path"] == str(two))])   # noqa: SLF001
    _menu_action(page, ft.TO_FOLDER_NEW).trigger()
    assert seen["customer"] == "甲公司", "拿掉了另一份：只剩这一份的说法"
