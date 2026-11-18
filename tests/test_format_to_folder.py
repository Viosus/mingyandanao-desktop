"""整理页「放进云文件夹」（2026-11-02 用户：「给整理功能增加一个功能：把所有放进文件框的文件都打包放进一个云文件夹
或者创建一个新云文件夹再把东西放进去」）。判据在 `bll/formats/to_folder.py`，页面在 `activity/format_activity.py`。

盯的几件：
- 本机文件走 `import_paths(order_id=那一单)`：登记进那一单（与资源页拖文件进文件夹同一条路）；
- 新建文件夹走 `create_order`：真的多一单，文件挂在新那一单上；客户空着一单不建、一份不放；
- 库里的文件不按缓存再导一遍：没在任何文件夹里的归过来（连带解析出的料单），本来就在的不动，
  **在别的文件夹里的不挪**（经它解析出来的料单挂在别的单上也算在别的单里——五路并集），库里没有了的点名；
- 同一份放两次只放一次；
- 页面：框空着键灰着；挑了一单 / 新建一单之后那一单钉成这一页的当前单（右上角那一行跟着换）；取消什么都不做；
- 资源页「新建订单」与这一扇是同一个类：客户空着「新建」灰着；
- 「转出来的文件」下面一颗「存进云文件夹」（2026-11-17 两颗并成一颗）：点了三项——存进本单（没有当前单灰着）/
  存进已有文件夹（挑一单，那一扇不再摆「新建文件夹」）/ 新建文件夹（直接填几格，不先挑）；不能新建的账号没有第三项。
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


def test_the_button_is_grey_until_the_box_has_files(page, tmp_path) -> None:
    btn = page._folder_btn                                     # noqa: SLF001
    assert btn.text() == "放进云文件夹"
    assert not btn.isEnabled()
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    _app.processEvents()
    assert btn.isEnabled()
    page._src_box.clear_files()                                # noqa: SLF001
    _app.processEvents()
    assert not btn.isEnabled()


def test_picking_a_folder_puts_the_files_there_and_pins_it(page, tmp_path, monkeypatch) -> None:
    conn = _conn()
    try:
        oid = _new_order(conn, "页面挑一单客户", "三号楼")
    finally:
        conn.close()
    a, b = _txt(tmp_path / "甲.txt"), _txt(tmp_path / "乙.txt", "乙")
    page.open_paths([str(a), str(b)])
    seen = {}

    def ask(orders, current, can_new):
        seen["orders"] = [o["id"] for o in orders]
        seen["can_new"] = can_new
        return "picked", oid

    monkeypatch.setattr(page, "_ask_folder", ask)
    said = page._on_to_folder()                               # noqa: SLF001
    _app.processEvents()
    assert oid in seen["orders"] and seen["can_new"] is True
    assert "已处理 2 份文件" in said and said == page._hint.text()   # noqa: SLF001
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 2
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid, "放进去的那一单钉成这一页的当前单"
    assert "三号楼" in page._ctx_label.text()                   # noqa: SLF001
    assert page._folder_btn.isEnabled(), "放完了键又点得动"     # noqa: SLF001
    assert page._src_box.paths(), "框里的文件照留（还要转）"    # noqa: SLF001


def test_a_new_folder_from_the_page(page, tmp_path, monkeypatch) -> None:
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current, can_new: ("new", None))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: {
        "customer": "页面新建客户", "order_no": "", "project_name": "四号楼",
        "order_date": "2026-11-02", "delivery_date": ""})
    said = page._on_to_folder()                               # noqa: SLF001
    assert said.startswith("已新建一单（订单号未提供）。")
    conn = _conn()
    try:
        row = conn.execute("SELECT id FROM orders WHERE customer = ?", ("页面新建客户",)).fetchone()
        assert row is not None
        oid = int(row["id"])
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 1
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_cancelling_puts_nothing_anywhere(page, tmp_path, monkeypatch) -> None:
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current, can_new: ("new", None))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: None)
    said = page._on_to_folder()                               # noqa: SLF001
    assert said == "没有放进云文件夹。"
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    finally:
        conn.close()


def test_a_confirmed_only_account_is_not_offered_a_new_folder(page, tmp_path, monkeypatch) -> None:
    """只看标过「信息收集完全」的文件夹的账号不能新建（`create_order` 那道闸）：挑文件夹那一扇不摆「新建文件夹」。"""
    from bll.auth import limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    seen = {}

    def ask(orders, current, can_new):
        seen["can_new"] = can_new
        return "cancel", None

    monkeypatch.setattr(page, "_ask_folder", ask)
    page._on_to_folder()                                      # noqa: SLF001
    assert seen["can_new"] is False


def test_two_quick_clicks_list_the_folders_once(page, tmp_path, monkeypatch) -> None:
    """点下去到订单文件夹列回来那一会儿键就灰着：连点两下不会列两趟、弹两扇。"""
    from activity import upload_tasks
    from bll.widgets import format_text as ft

    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    calls: list = []
    monkeypatch.setattr(upload_tasks, "run_task", lambda *a, **k: calls.append(k.get("label")))
    page._on_to_folder()                                      # noqa: SLF001
    assert not page._folder_btn.isEnabled()                    # noqa: SLF001
    assert page._on_to_folder() == ft.TO_FOLDER_BUSY           # noqa: SLF001
    assert calls == ["正在列订单文件夹"]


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
                                "order_date": clock.today_str(), "delivery_date": ""}
        names = [dlg._edits[k].accessibleName() for k in dlg._edits]   # noqa: SLF001
        assert names == ["客户", "订单号", "项目", "下单日期", "交货日期"]
    finally:
        dlg.deleteLater()


# ---------------------------------------------------------------- 「转出来的文件」存进指定云文件夹（同日第二件）


def _doc_kind_and_order(conn, path: Path):
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path = ?", (str(path),)).fetchone()
    return None if row is None else (row["doc_kind"], row["order_id"])


def test_products_go_into_the_picked_folder_with_their_own_doc_kind(tmp_path) -> None:
    from bll.formats.to_folder import Made, put_products_into_folder

    contract = _txt(tmp_path / "加工承揽合同.xlsx", "合同")
    sheet = _txt(tmp_path / "图纸清单.xlsx", "清单")
    conn = _conn()
    try:
        oid = _new_order(conn, "产物客户", "六号楼")
        got = put_products_into_folder(conn, [Made(str(contract), "converted"), Made(str(sheet), "drawing_sheets"),
                                              Made(str(contract), "converted")], order_id=oid)
        assert got.ok and got.order["order_id"] == oid and got.attached == 2
        assert _doc_kind_and_order(conn, contract) == ("converted", oid), "单据类型照它自己的，不改写成 export"
        assert _doc_kind_and_order(conn, sheet) == ("drawing_sheets", oid)
        assert got.said.startswith("2 份已存进")
    finally:
        conn.close()


def test_a_product_already_in_another_folder_is_not_reported_as_saved(tmp_path) -> None:
    """库里一份文件只归一单：早先存进过别的单的，登记完还留在那一单——照实说「没有挪」，不报成「已存进」。"""
    from bll.formats.to_folder import Made, put_products_into_folder

    made = _txt(tmp_path / "订单.xlsx", "订单")
    conn = _conn()
    try:
        first = _new_order(conn, "早先那一单")
        second = _new_order(conn, "这回挑的")
        put_products_into_folder(conn, [Made(str(made), "converted")], order_id=first)
        got = put_products_into_folder(conn, [Made(str(made), "converted")], order_id=second)
        assert got.ok and got.attached == 0 and got.elsewhere == ["订单.xlsx"]
        assert "1 份在别的订单文件夹里，没有挪：订单.xlsx" in got.said and "已存进" not in got.said
        assert _doc_kind_and_order(conn, made) == ("converted", first)
    finally:
        conn.close()


def test_products_into_a_new_folder_and_nothing_picked(tmp_path) -> None:
    from bll.formats.to_folder import Made, put_products_into_folder
    from bll.widgets import format_text as ft

    made = _txt(tmp_path / "对账单.xlsx", "对账")
    conn = _conn()
    try:
        assert put_products_into_folder(conn, [], order_id=1).said == ft.NO_PRODUCT_PICKED
        got = put_products_into_folder(conn, [Made(str(made), "converted")],
                                       new_order={"customer": "产物新建客户", "project_name": "七号楼"})
        assert got.ok and got.created and got.said.startswith("已新建一单（订单号未提供）。1 份已存进")
        assert _doc_kind_and_order(conn, made) == ("converted", got.order["order_id"])
        bad = put_products_into_folder(conn, [Made(str(made), "converted")], new_order={"customer": ""})
        assert not bad.ok and "客户名不能为空" in bad.said
    finally:
        conn.close()


def test_the_page_saves_picked_products_into_the_chosen_folder(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        oid = _new_order(conn, "页面产物客户", "八号楼")
    finally:
        conn.close()
    btn = page._save_folder_btn                                 # noqa: SLF001
    assert btn.text() == ft.PRODUCTS_TO_FOLDER and btn.isEnabled()
    assert page._on_products_to_folder() == ft.NO_PRODUCT_PICKED   # noqa: SLF001 - 没选中不存
    made = _txt(tmp_path / "加工承揽合同.xlsx", "合同")
    other = _txt(tmp_path / "另一份.xlsx", "另一份")
    page._add_product(str(made), "Excel", doc_kind="converted")   # noqa: SLF001
    page._add_product(str(other), "Excel", doc_kind="converted")  # noqa: SLF001
    # 最新的排最上面（2026-11-14）：照路径找 made 那一行
    page._products.selectRow(next(i for i in range(page._products.rowCount())   # noqa: SLF001
                                  if page._products.path_of(i) == str(made)))   # noqa: SLF001
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current, can_new: ("picked", oid))
    said = page._on_products_to_folder()                        # noqa: SLF001
    assert said.startswith("1 份已存进") and said == page._hint.text()   # noqa: SLF001
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, made) == ("converted", oid)
        assert _doc_kind_and_order(conn, other) is None, "没选中的那份不存"
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid, "存进去的那一单钉成这一页的当前单"
    assert btn.isEnabled()


# ---------------------------------------------------------------- 「存进云文件夹」三项（2026-11-17）


def _menu_action(page, label: str):
    for act in page.build_products_folder_menu().actions():
        if act.text() == label:
            return act
    return None


def _pick_product(page, path: Path) -> None:
    page._products.clearSelection()                              # noqa: SLF001
    page._products.selectRow(next(i for i in range(page._products.rowCount())   # noqa: SLF001
                                  if page._products.path_of(i) == str(path)))   # noqa: SLF001


def test_one_products_button_with_three_choices(page) -> None:
    """原先「存进本单（云文件夹）」「存进指定云文件夹」两颗并成一颗；点了三项，没有当前单时「存进本单」灰着。"""
    from bll.widgets import format_text as ft

    assert not hasattr(page, "_save_btn"), "「存进本单（云文件夹）」那颗并进来了"
    btn = page._save_folder_btn                                  # noqa: SLF001
    assert btn.text() == ft.PRODUCTS_TO_FOLDER == "存进云文件夹"
    acts = page.build_products_folder_menu().actions()
    assert [a.text() for a in acts] == ["存进本单", "存进已有文件夹", "新建文件夹"]
    assert [a.isEnabled() for a in acts] == [False, True, True]
    assert page.show_products_folder_menu() is not None, "离屏只建不弹"


def test_existing_choice_picks_a_folder_without_offering_new(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        oid = _new_order(conn, "三项·已有客户", "九号楼")
    finally:
        conn.close()
    made = _txt(tmp_path / "订单.xlsx", "订单")
    page._add_product(str(made), "Excel", doc_kind="converted")   # noqa: SLF001
    _pick_product(page, made)
    seen = {}

    def ask(orders, current, can_new):
        seen["can_new"] = can_new
        return "picked", oid

    monkeypatch.setattr(page, "_ask_folder", ask)
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: pytest.fail("挑已有的不弹新建那一扇"))
    _menu_action(page, ft.PRODUCTS_INTO_EXISTING).trigger()
    assert seen["can_new"] is False, "新建是菜单里另一项，挑文件夹那一扇不再摆第三颗键"
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, made) == ("converted", oid)
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_new_choice_goes_straight_to_the_new_folder_form(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    made = _txt(tmp_path / "对账单.xlsx", "对账")
    page._add_product(str(made), "Excel", doc_kind="converted")   # noqa: SLF001
    _pick_product(page, made)
    monkeypatch.setattr(page, "_ask_folder", lambda *a: pytest.fail("新建不先挑一单"))
    seen = {}

    def ask_new(customers):
        seen["asked"] = True
        return {"customer": "三项·新建客户", "order_no": "", "project_name": "十号楼",
                "order_date": "2026-11-17", "delivery_date": ""}

    monkeypatch.setattr(page, "_ask_new_folder", ask_new)
    _menu_action(page, ft.TO_FOLDER_NEW).trigger()
    assert seen.get("asked")
    assert page._hint.text().startswith("已新建一单（订单号未提供）。1 份已存进")   # noqa: SLF001
    conn = _conn()
    try:
        row = conn.execute("SELECT id FROM orders WHERE customer = ?", ("三项·新建客户",)).fetchone()
        assert row is not None
        assert _doc_kind_and_order(conn, made) == ("converted", int(row["id"]))
    finally:
        conn.close()
    assert page.order_context()["order_id"] == int(row["id"])


def test_new_choice_cancelled_saves_nothing(page, tmp_path, monkeypatch) -> None:
    from bll.widgets import format_text as ft

    made = _txt(tmp_path / "合同.xlsx", "合同")
    page._add_product(str(made), "Excel", doc_kind="converted")   # noqa: SLF001
    _pick_product(page, made)
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: None)
    _menu_action(page, ft.TO_FOLDER_NEW).trigger()
    assert page._hint.text() == ft.TO_FOLDER_CANCELLED              # noqa: SLF001
    conn = _conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert _doc_kind_and_order(conn, made) is None
    finally:
        conn.close()


def test_order_choice_saves_into_the_current_order(page, tmp_path, monkeypatch) -> None:
    """「存进本单」：有当前单才点得动，存进当前单（之前「存进已有文件夹」挑过的那一单就钉成了当前单）。"""
    from bll.widgets import format_text as ft

    conn = _conn()
    try:
        oid = _new_order(conn, "三项·本单客户", "十一号楼")
    finally:
        conn.close()
    first, second = _txt(tmp_path / "一.xlsx", "一"), _txt(tmp_path / "二.xlsx", "二")
    page._add_product(str(first), "Excel", doc_kind="converted")   # noqa: SLF001
    page._add_product(str(second), "Excel", doc_kind="converted")  # noqa: SLF001
    _pick_product(page, first)
    monkeypatch.setattr(page, "_ask_folder", lambda orders, current, can_new: ("picked", oid))
    _menu_action(page, ft.PRODUCTS_INTO_EXISTING).trigger()
    assert page.order_context()["order_id"] == oid
    act = _menu_action(page, ft.PRODUCTS_INTO_ORDER)
    assert act is not None and act.isEnabled(), "有了当前单「存进本单」点得动"
    _pick_product(page, second)
    act.trigger()
    assert "1 份已存进" in page._hint.text()                         # noqa: SLF001
    conn = _conn()
    try:
        assert _doc_kind_and_order(conn, second) == ("converted", oid)
    finally:
        conn.close()


def test_who_cannot_create_a_folder_gets_no_new_choice(page, monkeypatch) -> None:
    """只看标过「信息收集完全」的账号、岗位用不了「新建订单」的：没有「新建文件夹」那一项（`to_folder.can_new_folder`）。"""
    from bll.auth import features, limits
    from bll.widgets import format_text as ft

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    assert ft.TO_FOLDER_NEW not in [a.text() for a in page.build_products_folder_menu().actions()]
    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: False)
    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "orders.new" and real(key, ident))
    assert [a.text() for a in page.build_products_folder_menu().actions()] == ["存进本单", "存进已有文件夹"]
