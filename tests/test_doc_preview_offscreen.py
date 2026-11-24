"""资源页「文件」页签下面那张合同预览（离屏，2026-11-04，`ui/widgets/doc_preview_view.py` + `OrdersActivity._preview_*`）。

锁的是意图：
- 进某一单的文件夹，文件在上、预览在下（同一个页签里，中间能拖）；范围视图里没有、岗位用不了「合同预览」也没有；
- 空着、人能填的格子铺淡红底；双击 / F2 填的编辑框里先放这一格现在的值；「加工要求」是多行框、提货方式三选一；
- 人填一格：存进库、后台重拼一次，格子里就是他写的；数字那几格写的不是数，提示条说一句、库里不动；
- 换版式就拼那一种（缺省加工承揽合同）；
- 「存进本单」登记成这一单的一份文件（`converted`）；没有看价权限不摆那颗键。
库是临时 SQLite（`db.connect` 钉到它上面）；线程当场跑完（conftest 的 `SYNC`）。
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
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPlainTextEdit, QStyleOptionViewItem  # noqa: E402

from bll.inbox import doc_preview as dp  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity import inbox_board
    from bll.store import db as db_mod

    db_path = str(tmp_path / "doc_preview_page.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("8钢", 500, 400)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid, p.db_path = oid, db_path
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _open(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    page._preview_build(force=True)        # noqa: SLF001 - conftest 关着 AUTO，这里点名拼一次
    _app.processEvents()


def _view(page):
    return page._preview_view              # noqa: SLF001


def _table(page):
    return _view(page)._table              # noqa: SLF001


def _find(page, **want):
    from ui.widgets.doc_preview_view import CELL_ROLE

    t = _table(page)
    for r in range(t.rowCount()):
        for c in range(t.columnCount()):
            item = t.item(r, c)
            cell = item.data(CELL_ROLE) if item is not None else None
            if cell is not None and all(getattr(cell, k) == v for k, v in want.items()):
                return r, c, item, cell
    return None


def _rows(page) -> list:
    t = _table(page)
    return [" | ".join(t.item(r, c).text() if t.item(r, c) else "" for c in range(t.columnCount()))
            for r in range(t.rowCount())]


def test_the_preview_sits_under_the_files_in_a_folder(page) -> None:
    from PySide6.QtWidgets import QSplitter

    _open(page)
    view = _view(page)
    assert not view.isHidden()
    split = view.parentWidget()
    assert isinstance(split, QSplitter) and split.widget(0) is page._files_stack   # noqa: SLF001
    assert split.widget(1) is view
    assert view.current_layout() == "contract"
    assert any("需方：" in r for r in _rows(page))
    # 合同 + 明细：两张表摆两个表名
    assert not view._sheet_tabs.isHidden() and view._sheet_tabs.count() == 2   # noqa: SLF001


def test_blank_cells_that_a_person_can_fill_are_red(page) -> None:
    from ui.widgets.line_icons import token_color

    _open(page)
    red = token_color("state.errorSoft")
    hit = _find(page, kind="field", key="delivery_mode")
    assert hit is not None
    _r, _c, item, cell = hit
    assert cell.blank and item.background().color() == red
    note = _view(page)._note.text()            # noqa: SLF001
    assert note.startswith("空着 ") and note.endswith(" 格")
    # 程序算的格子（订单号那一格）不能填、不铺红
    t = _table(page)
    from PySide6.QtCore import Qt

    for r in range(t.rowCount()):
        for c in range(t.columnCount()):
            it = t.item(r, c)
            if it is not None and "合同号：JX-A" in it.text():
                assert not (it.flags() & Qt.ItemFlag.ItemIsEditable)
                assert it.background().color() != red


def test_the_editor_starts_with_the_current_value(page) -> None:
    from ui.widgets.doc_preview_view import _Delegate

    _open(page)
    view = _view(page)
    delegate = view._table.itemDelegate()           # noqa: SLF001
    assert isinstance(delegate, _Delegate)
    opt = QStyleOptionViewItem()
    r, c, item, cell = _find(page, kind="key", key="customer")
    editor = delegate.createEditor(view._table.viewport(), opt, view._table.indexFromItem(item))  # noqa: SLF001
    assert isinstance(editor, QLineEdit)
    delegate.setEditorData(editor, view._table.indexFromItem(item))   # noqa: SLF001
    assert editor.text() == "山东冠鲁玻璃", "编辑框里先放的是值，不是连着「需方：」的整句"
    r, c, item, cell = _find(page, kind="key", key="requirements")
    assert isinstance(delegate.createEditor(view._table.viewport(), opt, view._table.indexFromItem(item)),  # noqa: SLF001
                      QPlainTextEdit)
    r, c, item, cell = _find(page, kind="field", key="delivery_mode")
    box = delegate.createEditor(view._table.viewport(), opt, view._table.indexFromItem(item))  # noqa: SLF001
    assert isinstance(box, QComboBox) and [box.itemText(i) for i in range(box.count())] == list(dp.DELIVERY_MODES)
    # 没改就交回来：不发信号（不存、不重拼）
    seen = []
    view.edited.connect(lambda t, s: seen.append((t, s)))
    r, c, item, cell = _find(page, kind="key", key="customer")
    editor = delegate.createEditor(view._table.viewport(), opt, view._table.indexFromItem(item))  # noqa: SLF001
    delegate.setEditorData(editor, view._table.indexFromItem(item))   # noqa: SLF001
    delegate.setModelData(editor, view._table.model(), view._table.indexFromItem(item))   # noqa: SLF001
    assert seen == []
    editor.setText("山东冠鲁玻璃有限公司")
    delegate.setModelData(editor, view._table.model(), view._table.indexFromItem(item))   # noqa: SLF001
    assert seen == [({"kind": "key", "key": "customer", "ref": "", "role": ""}, "山东冠鲁玻璃有限公司")]


def test_typing_into_a_cell_saves_it_and_redraws(page) -> None:
    _open(page)
    view = _view(page)
    view.edited.emit({"kind": "key", "key": "customer_tel", "ref": "", "role": ""}, "13800000000")
    _app.processEvents()
    assert any("电  话：13800000000" in r for r in _rows(page))
    from bll.store import db

    conn = db.connect()
    try:
        assert dp.load_edits(conn, page.oid)["keys"]["customer_tel"] == "13800000000"
    finally:
        conn.close()
    hit = _find(page, kind="key", key="customer_tel")
    assert hit is not None and not hit[3].blank


def test_a_number_cell_that_is_not_a_number_is_refused(page) -> None:
    _open(page)
    view = _view(page)
    view._sheet_tabs.setCurrentIndex(1)             # noqa: SLF001 - 明细那一张
    _app.processEvents()
    r, c, item, cell = _find(page, kind="item", role="height")
    view.edited.emit(cell.target(), "约一米二")
    _app.processEvents()
    assert page._hint.text() == "「约一米二」不是数，没有改。"    # noqa: SLF001


def test_switching_the_layout_renders_that_layout(page) -> None:
    _open(page)
    view = _view(page)
    box = view._layout_box                          # noqa: SLF001
    box.setCurrentIndex(box.findData("order"))
    box.activated.emit(box.currentIndex())
    _app.processEvents()
    assert view.current_layout() == "order"
    assert any("客户名称：山东冠鲁玻璃" in r for r in _rows(page))
    assert view._sheet_tabs.isHidden()              # noqa: SLF001 - 订单只有一张表


def test_scope_view_and_role_hide_the_preview(page, monkeypatch) -> None:
    _open(page)
    assert not _view(page).isHidden()
    page.enter_scope_view()
    _app.processEvents()
    assert _view(page).isHidden()
    page.enter_folder(page.oid)
    _app.processEvents()
    assert not _view(page).isHidden()
    monkeypatch.setattr(page._feat, "ok", lambda key: key != "orders.preview")    # noqa: SLF001
    page._preview_schedule()                        # noqa: SLF001
    assert _view(page).isHidden()


def test_entering_a_folder_builds_it_on_its_own_when_auto_is_on(page, monkeypatch) -> None:
    from PySide6.QtTest import QTest

    monkeypatch.setattr(dp, "AUTO", True)
    page.refresh()
    page.enter_folder(page.oid)
    QTest.qWait(400)
    assert _view(page).preview() is not None and _view(page).preview().ok


def test_save_into_the_order_registers_a_file(page) -> None:
    _open(page)
    said = page._preview_save()                     # noqa: SLF001
    assert said.startswith("已存进本单"), said
    from bll.store import db

    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute("SELECT order_id, doc_kind, src_path FROM files WHERE doc_kind = 'converted'")]
    finally:
        conn.close()
    assert len(rows) == 1 and rows[0]["order_id"] == page.oid
    assert Path(rows[0]["src_path"]).name.startswith("JX-A_加工承揽合同")


def test_no_price_account_has_no_save_button(page, monkeypatch) -> None:
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    _open(page)
    assert _view(page)._save_btn.isHidden()         # noqa: SLF001
    assert _find(page, kind="field", key="deposit") is None
    assert page._preview_save() == dp.NOTHING_TO_SAVE    # noqa: SLF001


def test_the_inbox_tab_is_called_audit_details(page) -> None:
    assert "审单详情" in page.section_titles() and "AI收件箱" not in page.section_titles()
    page.refresh()
    page.enter_folder(page.oid)
    assert page.show_section("审单详情").startswith("已切到「审单详情」")
    assert page.show_section("AI收件箱").startswith("已切到「审单详情」"), "老叫法照认（AI 契约）"


def test_the_outsource_sheet_is_one_more_layout_with_its_own_edits(page, monkeypatch) -> None:
    """外协单（2026-11-22）：版式下拉多一项、带着工艺审核判外协的片数；它上面填的字存进它自己那一行，合同那一行不动。"""
    from bll.inbox import outsource_doc as od
    from bll.inbox.capability import OK, OUTSOURCE
    from bll.inbox.process_review import Review, RowReview
    from bll.store import db

    rows = [RowReview(no="BL-1", size="", name="6钢+12A+6钢", qty="1", status=OUTSOURCE, glass_no="BL-1",
                      width="1200", height="800"),
            RowReview(no="BL-2", size="", name="8钢", qty="1", status=OK, glass_no="BL-2", width="500", height="400")]
    _open(page)
    res = page._inbox.result(page.oid)              # noqa: SLF001 - 进文件夹那一下零模型算出来的那一份结论
    assert res is not None
    res.review = Review(rows=rows)                  # 工艺审核的逐片结论（这里直接摆上：参数表要知识库，离屏没有）
    view = _view(page)
    box = view._layout_box                          # noqa: SLF001
    i = box.findData("outsource")
    assert i == box.count() - 1
    box.setCurrentIndex(i)
    box.activated.emit(i)
    _app.processEvents()
    assert box.itemText(box.findData("outsource")) == "外协单（1 片）"
    assert view.current_layout() == "outsource" and view._sheet_tabs.isHidden()      # noqa: SLF001
    text = chr(10).join(_rows(page))
    assert "外协加工单" in text and "BL-1" in text and "BL-2" not in text
    hit = _find(page, kind="key", key="outsourcer")
    assert hit is not None and hit[3].blank
    view.edited.emit(hit[3].target(), "某某玻璃科技有限公司")
    _app.processEvents()
    assert any("外协厂家：某某玻璃科技有限公司" in r for r in _rows(page))
    conn = db.connect()
    try:
        assert dp.load_edits(conn, page.oid, form_key=od.FORM_KEY)["keys"]["outsourcer"] == "某某玻璃科技有限公司"
        assert dp.load_edits(conn, page.oid) == dp._empty_edits()       # noqa: SLF001
    finally:
        conn.close()


def test_the_auto_quote_box_fills_the_missing_prices(page) -> None:
    """「自动报价」（2026-11-24 用户：「把ai报价功能做成一个ai审单的可勾选项…价格已经确定的时候不勾」）：缺省不勾；
    人勾上，那一单那一行记下、重拼一张，没写单价的行照价目表补上；外协单那一种不摆这一格。"""
    from bll.store import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
        conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '8钢', 150)")
        conn.commit()
    finally:
        conn.close()
    _open(page)
    view = _view(page)
    box = view._auto_quote                          # noqa: SLF001
    assert not box.isHidden() and not box.isChecked()
    assert box.text() == dp.AUTO_QUOTE_LABEL
    box.click()
    _app.processEvents()
    assert box.isChecked() and view.preview().auto_quote
    conn = db.connect()
    try:
        assert dp.auto_quote_on(dp.load_edits(conn, page.oid))
    finally:
        conn.close()
    assert "自动报价补了 1 行单价" in view._note.text()   # noqa: SLF001
    layouts = view._layout_box                      # noqa: SLF001
    layouts.setCurrentIndex(layouts.findData(dp.OUTSOURCE))
    layouts.activated.emit(layouts.currentIndex())
    _app.processEvents()
    assert box.isHidden()


def test_no_price_account_has_no_auto_quote_box(page, monkeypatch) -> None:
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    _open(page)
    assert _view(page)._auto_quote.isHidden()      # noqa: SLF001
