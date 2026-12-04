"""AI 收件箱接进资源页（离屏，2026-09-28）：卡片上的状态片、文件夹里第 4 个页签「AI收件箱」、补答、范围视图。

库是临时 SQLite（`db.connect` 钉到它上面）；调度自动排打开（`AUTO`），线程当场跑完（conftest 的 `SYNC`）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "inbox_resources.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    ids = {"A": add_order(conn, order_no="JX-A", project="歇甲庄"),
           "B": add_order(conn, order_no="JX-B", project="项目二", customer="别家")}
    cf = add_file(conn, ids["A"], "A合同.xls", doc_kind="contract")
    add_contract(conn, ids["A"], cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")
    mf = add_file(conn, ids["A"], "A料单.xls", doc_kind="material_list")
    add_material(conn, ids["A"], mf, [("6钢+12A+6钢", 1000, 2000)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.ids = ids
    p.db_path = db_path
    yield p
    p.inbox_board.shutdown()
    p.deleteLater()


def _card(p, oid):
    model = p._folder_model          # noqa: SLF001
    n = model.row_of_key(oid)
    return model.item(n) if n >= 0 else None


def test_building_the_page_does_not_scan(page):
    assert not page.inbox_board.is_busy()
    assert page.inbox_board.chip(page.ids["A"]) == ("", "", "")


def test_refresh_puts_a_chip_on_every_listed_card(page):
    page.refresh()
    a = _card(page, page.ids["A"])
    b = _card(page, page.ids["B"])
    # 2026-10-21 起交货日期、原片要求、价格……是大字必查的（重要）：这一单缺着，红字
    assert a.status.startswith("缺 ") and a.status_level == "alarm"
    assert "收件：" in a.tooltip
    assert b.status == "未上传文件" and b.status_level == "warn"   # 什么都没放的那一单不数缺几项（2026-10-05）
    # 「复制全部信息」那几格不带状态片（2026-10-23 起 7 格：合同号 / 单据号并成一格订单号）
    assert len(a.copy_values) == 7 and a.status not in a.copy_values


def test_entering_the_folder_shows_the_inbox_tab(page):
    page.refresh()
    said = page.enter_folder(page.ids["A"])
    assert "文件夹" in said
    # 2026-10-19：文件夹从 8dfc742 起多了第五个页签「已制合同」，AI收件箱不再是最后一个
    assert "审单详情" in page.section_titles()        # 2026-11-04「AI收件箱」页签改名「审单详情」
    assert "已切到「审单详情」页签" in page.show_section("AI收件箱")
    assert page.current_section() == "inbox"
    panel = page._inbox_panel        # noqa: SLF001
    assert panel._summary.toolTip().startswith("收到 ")      # noqa: SLF001 - 完整那一句在悬停里（2026-11-17）
    assert panel.row_for("edge").text(1) == "精磨四边"
    assert panel.row_for("salesman").text(1) == "未提供"


def test_answering_updates_the_card_in_place_and_keeps_the_selection(page):
    page.refresh()
    before = _card(page, page.ids["A"]).status
    grid = page._order_grid          # noqa: SLF001
    b_row = page._folder_model.row_of_key(page.ids["B"])     # noqa: SLF001
    grid.selectionModel().select(page._folder_model.index(b_row, 0),   # noqa: SLF001
                                 grid.selectionModel().SelectionFlag.Select)
    page.enter_folder(page.ids["A"])
    # 2026-10-21 起业务员可不填（不算缺），拿必查的「联系人电话」来答
    page._inbox_panel.fill_requested.emit("contact_phone", "王总 13800000000")         # noqa: SLF001
    assert page._hint.text() == "已记下「联系人电话」：王总 13800000000"           # noqa: SLF001
    after = _card(page, page.ids["A"]).status
    n_before, n_after = int(before.split()[1]), int(after.split()[1])
    assert n_after == n_before - 1
    # 只换了那一张（replace_item），网格没重置：人选着的 B 还选着
    assert any(it.key == page.ids["B"] for it in grid.selected_items())
    assert page._inbox_panel.row_for("contact_phone").text(1) == "王总 13800000000"    # noqa: SLF001
    from bll.store import db

    conn = db.connect()
    row = conn.execute("SELECT action, new_value FROM change_log WHERE action = 'inbox_answer'"
                       " ORDER BY id DESC").fetchone()
    # 2026-12-03 起人填的联系人电话还补进那一家客户资料里空着的联系人 / 手机（`customer_link.fill_archive`），
    # 那几笔记在补答后面
    fills = {r["field"]: r["new_value"] for r in conn.execute(
        "SELECT field, new_value FROM change_log WHERE action = 'customer_fill'")}
    conn.close()
    assert (row["action"], row["new_value"]) == ("inbox_answer", "王总 13800000000")
    assert fills.get("手机") in (None, "13800000000")


def test_the_yes_window_saves_several_items_at_once(page):
    """页签上点「是」那扇小窗保存（2026-10-21）：几项一次记下、当场重算，提示条一句说全。"""
    page.refresh()
    page.enter_folder(page.ids["A"])
    panel = page._inbox_panel        # noqa: SLF001
    panel.answers_requested.emit({"frit": ("是", ""), "frit_color": ("白色", "")})
    assert page._hint.text() == "已记下「彩釉：是」；「彩釉油墨颜色：白色」"           # noqa: SLF001
    res = panel.result()
    assert {r.spec.key: r.status for r in res.items if r.spec.key in ("frit", "frit_color")} == {
        "frit": "manual", "frit_color": "manual"}


def test_scope_view_hides_the_inbox_tab(page):
    from activity.orders_activity import _FOLDER_TABS

    page.refresh()
    page.enter_scope_view()
    tabs = page._folder_tabs         # noqa: SLF001
    assert not tabs.isTabVisible(_FOLDER_TABS.index("inbox"))
    page.enter_folder(page.ids["A"])
    assert tabs.isTabVisible(_FOLDER_TABS.index("inbox"))


def test_a_file_written_behind_our_back_is_noticed_on_refresh(page):
    page.refresh()
    before = _card(page, page.ids["B"]).status
    from bll.store import db

    conn = db.connect()
    oid = page.ids["B"]
    add_contract(conn, oid, add_file(conn, oid, "B合同.pdf", doc_kind="contract", kind="pdf"),
                 customer="别家", requirements="精磨四边，客户自提")
    conn.close()
    page.refresh()
    assert _card(page, oid).status != before


def _stub_fetch(monkeypatch, path):
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(path), ""))


def test_open_source_file_without_a_quote_goes_to_the_system_program(page, monkeypatch, tmp_path):
    """没有可停的字、或认不出的档：照旧交给系统程序，打开过的记下来好回传（不在这一单文件里的也照样交出去）。"""
    from bll import files_open

    page.refresh()
    page.enter_folder(page.ids["A"])
    doc = tmp_path / "说明.bin"
    doc.write_bytes(bytes([0, 1]) + b" unknown")
    _stub_fetch(monkeypatch, doc)
    opened = []
    monkeypatch.setattr(files_open, "open_file", lambda path: (opened.append(path) or True, "已用系统程序打开。"))
    page._inbox_panel.open_file_requested.emit(123456, "")    # noqa: SLF001
    assert opened == [str(doc)]
    assert page._opened_file_ids[123456] == str(doc)         # noqa: SLF001


def test_open_source_file_lands_on_the_quoted_pdf_page(page, monkeypatch, tmp_path):
    """收件箱双击一项：PDF 进应用内预览、停到有那一句的那一页、点亮那一句（2026-10-21）。"""
    from tests.test_inbox_source_locate import _pdf

    page.refresh()
    page.enter_folder(page.ids["A"])
    pdf = _pdf(tmp_path / "合同.pdf", [["ORDER JX-A"], ["GLASS 6+12A+6 TEMPERED"]])
    _stub_fetch(monkeypatch, pdf)
    said = page._inbox_open_file(777, "6+12A+6 TEMPERED")      # noqa: SLF001
    hint = page._hint.text()                                  # noqa: SLF001
    assert "第 2 页" in hint and "已在页上点亮「6+12A+6 TEMPERED」" in hint, (said, hint)


def test_open_source_file_lands_on_the_quoted_sheet_row(page, monkeypatch, tmp_path):
    from openpyxl import Workbook

    page.refresh()
    page.enter_folder(page.ids["A"])
    wb = Workbook()
    wb.active.title = "料单"
    wb.active["C4"] = "6钢+12A+6钢"
    xlsx = tmp_path / "料单.xlsx"
    wb.save(xlsx)
    _stub_fetch(monkeypatch, xlsx)
    went = []
    monkeypatch.setattr(page, "go", lambda key, params=None: went.append((key, dict(params or {}))) or "")
    page._inbox_open_file(888, "6钢+12A+6钢")                  # noqa: SLF001
    assert went and went[0][0] == "excel"
    assert went[0][1]["sheet"] == "料单" and went[0][1]["row"] == 4 and went[0][1]["file_id"] == 888
    assert "第 4 行" in page._hint.text()                      # noqa: SLF001


def test_the_row_menu_for_selftest_works_on_an_empty_tab(page):
    """自检与 Win7 那一关从 `show_inbox_row_menu` 真 exec：页签空着也得弹得出，弹完摆回原样。"""
    menu = page.show_inbox_row_menu()
    assert menu is not None and "填写…" in [a.text() for a in menu.actions()]
    assert page._inbox_panel.result() is None        # noqa: SLF001 - 没有当前单：摆回空的
    # 自检与 Win7 点击那一关共用的名单里有它（属性名写错就等于没测，名单取不到时自检会抛）
    import inspect

    from main import selftest_menu_targets

    assert '"show_inbox_row_menu"' in inspect.getsource(selftest_menu_targets)
