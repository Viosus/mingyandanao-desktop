"""外协单的确认窗，与弹它的那几处（2026-11-23）。

用户：「需要能手工点外协的几张，起码要有调整的办法。外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查出问题。
整理功能的转excel里面要加上外协单选项。」

锁的是意图：
- 确认窗里一种产品一组、一片一行，工艺审核判外协的缺省勾着，人勾上 / 去掉的说了算；一行都没勾「确认」灰着；
  单价写的不是数不收；卖给客户的价不在窗里；
- 资源页：人换到「外协单」、点「调整外协单」、点「存进本单」（还没确认过）才弹；点了取消回到原来那一种、什么都不存；
  文件夹里来了新文件这种后台重拼不弹，那一格数据里看得出还没确认；换一个文件夹从合同看起；
- 整理页：外协单那一条落文件之前恒要人确认（人不在这一页上就停在队里「待确认」），点了取消真的不出。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from bll.formats import convert_queue as fq  # noqa: E402
from bll.inbox import doc_preview as dp  # noqa: E402
from bll.inbox import outsource_doc as od  # noqa: E402
from bll.inbox.capability import OK, OUTSOURCE  # noqa: E402
from bll.inbox.process_review import Review, RowReview  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])

FLAT = "10mm超白钢化"
BENT = "8mm超白弯钢化+12Ar(结)+8mm超白弯钢化"


def _row(no, w, h, status, name=BENT, qty="1", reasons=()) -> RowReview:
    return RowReview(no=no, size=f"{w} × {h}", name=name, qty=qty, status=status, reasons=list(reasons),
                     glass_no=no, width=str(w), height=str(h))


def _choice(priced: bool = True, edits: dict | None = None):
    items = [{"glass_no": "A-1", "product_config": FLAT, "height_mm": 800, "width_mm": 1200, "qty": 2,
              "unit_price": 260},
             {"glass_no": "B-1", "product_config": BENT, "height_mm": 3937, "width_mm": 1584, "qty": 1,
              "unit_price": 900},
             {"glass_no": "B-2", "product_config": BENT, "height_mm": 4067, "width_mm": 1584, "qty": 1,
              "unit_price": 900}]
    review = Review(rows=[_row("A-1", 1200, 800, OK, name=FLAT),
                          _row("B-1", 1584, 3937, OUTSOURCE, reasons=["弯钢半径小于本厂弯钢化炉的最小半径", "第二条"]),
                          _row("B-2", 1584, 4067, OUTSOURCE)])
    return od.collect({"items": items}, {"requirements": "磨边：精磨四边；"}, review=review, edits=edits,
                      priced=priced).choice


def _tick(dlg, keys) -> None:
    """照一串行键摆勾（人一行一行点的那个结果）。"""
    from ui.widgets.outsource_confirm_dialog import KEY_ROLE

    want = {str(k) for k in keys}
    for row in dlg._rows:                                            # noqa: SLF001
        row.setCheckState(0, Qt.CheckState.Checked if str(row.data(0, KEY_ROLE)) in want else Qt.CheckState.Unchecked)


# ================================================================ 确认窗

def test_the_dialog_groups_by_product_and_ticks_what_the_review_judged() -> None:
    from ui.widgets.outsource_confirm_dialog import KEY_ROLE, OutsourceConfirmDialog

    dlg = OutsourceConfirmDialog(_choice())
    try:
        tree = dlg._tree                                             # noqa: SLF001
        assert dlg.windowTitle() == "确认外协单"
        assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == [FLAT, BENT]
        flat, bent = tree.topLevelItem(0), tree.topLevelItem(1)
        assert flat.childCount() == 1 and bent.childCount() == 2
        assert [bent.child(i).data(0, KEY_ROLE) for i in range(2)] == ["c:B-1#0", "c:B-2#0"]
        # 工艺审核判外协的缺省勾着；组那一行跟着它下面的行
        assert dlg.picked() == ["c:B-1#0", "c:B-2#0"]
        assert bent.checkState(0) == Qt.CheckState.Checked and flat.checkState(0) == Qt.CheckState.Unchecked
        first = bent.child(0)
        assert first.text(4) == "外协：弯钢半径小于本厂弯钢化炉的最小半径" and "第二条" in first.toolTip(4)
        assert (first.text(1), first.text(2), first.text(3)) == ("3937", "1584", "1")
        assert dlg._count.text() == "已勾 2 行" and dlg._ok.isEnabled()             # noqa: SLF001
        # 去掉一片：组成了半勾；勾上另一种的那一组：它下面的行跟着勾上
        bent.child(1).setCheckState(0, Qt.CheckState.Unchecked)
        assert bent.checkState(0) == Qt.CheckState.PartiallyChecked
        flat.setCheckState(0, Qt.CheckState.Checked)
        assert dlg.picked() == ["c:A-1#0", "c:B-1#0"] and dlg._count.text() == "已勾 2 行"   # noqa: SLF001
        # 一行都没勾：「确认」灰着
        _tick(dlg, [])
        assert not dlg._ok.isEnabled() and dlg._count.text() == "已勾 0 行"         # noqa: SLF001
    finally:
        dlg.deleteLater()


def test_the_dialog_hands_back_only_what_the_person_changed() -> None:
    from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

    choice = _choice()
    dlg = OutsourceConfirmDialog(choice)
    try:
        # 卖给客户的价不在窗里：单价那一格空着开
        assert set(dlg._price_edits) == {FLAT, BENT}                                 # noqa: SLF001
        assert all(e.text() == "" for e in dlg._price_edits.values())                # noqa: SLF001
        assert dlg._remark.toPlainText() == "磨边：精磨四边；"                          # noqa: SLF001
        assert dlg._order_date.text() == choice.head["order_date"]                    # noqa: SLF001
        got = dlg.answer()
        assert got == {"picked": ["c:B-1#0", "c:B-2#0"], "defaults": ["c:B-1#0", "c:B-2#0"],
                       "head": {"order_date": choice.head["order_date"]}, "prices": {}}
        dlg._outsourcer.setText("某某玻璃科技有限公司")                                 # noqa: SLF001
        dlg._process.setText("外协成品")                                               # noqa: SLF001
        dlg._delivery.setText("货到 7 天内")                                           # noqa: SLF001
        dlg._remark.setPlainText("磨边：精磨四边；\n我司提供膜玻")                        # noqa: SLF001
        dlg._price_edits[BENT].setText("六百")                                        # noqa: SLF001
        dlg._on_accept()                                                              # noqa: SLF001
        assert dlg.result() != QDialog.DialogCode.Accepted
        assert dlg._said.text() == "「六百」不是数，这一种的单价没有改。"                 # noqa: SLF001
        dlg._price_edits[BENT].setText("689")                                         # noqa: SLF001
        dlg._on_accept()                                                              # noqa: SLF001
        assert dlg.result() == QDialog.DialogCode.Accepted
        got = dlg.answer()
        assert got["head"] == {"outsourcer": "某某玻璃科技有限公司", "outsource_process": "外协成品",
                               "delivery_date": "货到 7 天内", "requirements": "磨边：精磨四边；\n我司提供膜玻",
                               "order_date": choice.head["order_date"]}
        assert got["prices"] == {BENT: "689"}
    finally:
        dlg.deleteLater()


def test_the_dialog_has_no_price_column_without_price_permission() -> None:
    from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

    dlg = OutsourceConfirmDialog(_choice(priced=False))
    try:
        assert dlg._tree.isColumnHidden(5) and not dlg._price_edits                  # noqa: SLF001
        assert "prices" not in dlg.answer()
    finally:
        dlg.deleteLater()


def test_the_dialog_shows_what_was_decided_before() -> None:
    from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

    edits, _said = od.apply_answer({}, {"picked": ["c:A-1#0", "c:B-1#0"], "defaults": ["c:B-1#0", "c:B-2#0"],
                                        "head": {"outsourcer": "某某玻璃科技有限公司", "requirements": "自己写的备注"},
                                        "prices": {BENT: "689"}})
    dlg = OutsourceConfirmDialog(_choice(edits=edits))
    try:
        assert dlg.picked() == ["c:A-1#0", "c:B-1#0"]
        assert dlg._outsourcer.text() == "某某玻璃科技有限公司"                        # noqa: SLF001
        assert dlg._remark.toPlainText() == "自己写的备注"                             # noqa: SLF001
        assert dlg._price_edits[BENT].text() == "689" and dlg._price_edits[FLAT].text() == ""   # noqa: SLF001
        assert dlg.answer()["prices"] == {}, "没动过的价不再交一遍"
    finally:
        dlg.deleteLater()


# ================================================================ 资源页的合同预览

@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity import inbox_board
    from bll import exports
    from bll.store import db as db_mod

    db_path = str(tmp_path / "outsource_page.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("8钢", 500, 400)])
    other = add_order(conn, order_no="JX-B", project="另一单")
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid, p.other, p.db_path = oid, other, db_path
    p.asked = []
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _open(page, *statuses) -> None:
    """进那一单的文件夹、拼一次合同；工艺审核的逐片结论直接摆上（参数表要知识库，离屏没有）。"""
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    page._preview_build(force=True)        # noqa: SLF001 - conftest 关着 AUTO，这里点名拼一次
    _app.processEvents()
    _review(page, *(statuses or (OUTSOURCE, OK)))


def _review(page, first, second) -> None:
    res = page._inbox.result(page.oid)              # noqa: SLF001
    assert res is not None
    res.review = Review(rows=[_row("BL-1", 1200, 800, first, name="6钢+12A+6钢"),
                              _row("BL-2", 500, 400, second, name="8钢")])


def _answers(page, answer) -> None:
    """把确认窗换成「人这样定」：`answer` 是函数（拿到窗里要摆的那一份）或 None（点了取消）。"""
    page._exec_dialogs = True                                        # noqa: SLF001

    def ask(choice):
        page.asked.append(choice)
        return answer(choice) if callable(answer) else answer

    page._ask_outsource = ask                                        # noqa: SLF001


def _switch(page, key: str) -> None:
    box = page._preview_view._layout_box                             # noqa: SLF001
    i = box.findData(key)
    box.setCurrentIndex(i)
    box.activated.emit(i)
    _app.processEvents()


def _grid(page) -> str:
    t = page._preview_view._table                                    # noqa: SLF001
    return "\n".join(" | ".join(t.item(r, c).text() if t.item(r, c) else "" for c in range(t.columnCount()))
                     for r in range(t.rowCount()))


def _stored(page) -> dict:
    from bll.store import db

    conn = db.connect()
    try:
        return dp.load_edits(conn, page.oid, form_key=od.FORM_KEY)
    finally:
        conn.close()


def test_switching_to_the_outsource_sheet_asks_first_and_keeps_what_the_person_ticked(page) -> None:
    _open(page)
    # 工艺审核判错了：人去掉 BL-1、勾上 BL-2，顺手补外协厂家
    _answers(page, lambda choice: {"picked": ["c:BL-2#0"], "defaults": choice.defaults,
                                   "head": {"outsourcer": "某某玻璃科技有限公司",
                                            "order_date": choice.head["order_date"]},
                                   "prices": {"8钢": "150"}})
    _switch(page, "outsource")
    assert len(page.asked) == 1, "换到外协单：弹一次确认窗（存完重拼不再弹）"
    choice = page.asked[0]
    assert choice.defaults == ["c:BL-1#0"] and [c.key for c in choice.rows] == ["c:BL-1#0", "c:BL-2#0"]
    view = page._preview_view                                        # noqa: SLF001
    assert view.current_layout() == "outsource" and not view._adjust_btn.isHidden()   # noqa: SLF001
    text = _grid(page)
    assert "BL-2" in text and "BL-1" not in text and "外协厂家：某某玻璃科技有限公司" in text and "150.00" in text
    assert "还没确认" not in view._note.text()                        # noqa: SLF001
    stored = _stored(page)
    assert stored["picks"] == {"on": ["c:BL-2#0"], "off": ["c:BL-1#0"]} and stored["prices"] == {"8钢": "150"}
    # 换回合同再换过来：确认过了，不再弹；换回合同那颗「调整外协单」不摆
    _switch(page, "contract")
    assert view._adjust_btn.isHidden()                               # noqa: SLF001
    _switch(page, "outsource")
    assert len(page.asked) == 1


def test_cancelling_the_confirmation_goes_back_and_saves_nothing(page) -> None:
    _open(page)
    _switch(page, "order")
    _answers(page, None)
    _switch(page, "outsource")
    view = page._preview_view                                        # noqa: SLF001
    assert len(page.asked) == 1
    assert view.current_layout() == "order" and page._preview_layout == "order"      # noqa: SLF001
    assert "外协加工单" not in _grid(page)
    assert _stored(page) == dp._empty_edits()                        # noqa: SLF001
    assert view._adjust_btn.isHidden()                               # noqa: SLF001


def test_the_adjust_button_reopens_the_confirmation(page) -> None:
    _open(page)
    _answers(page, lambda choice: {"picked": choice.defaults, "defaults": choice.defaults,
                                   "head": {"order_date": choice.head["order_date"]}})
    _switch(page, "outsource")
    assert len(page.asked) == 1 and "BL-1" in _grid(page)
    # 之后人想改：点「调整外协单」，这回两片都勾上
    _answers(page, lambda choice: {"picked": ["c:BL-1#0", "c:BL-2#0"], "defaults": choice.defaults, "head": {}})
    page._preview_view._adjust_btn.click()                           # noqa: SLF001
    _app.processEvents()
    assert len(page.asked) == 2 and page.asked[1].confirmed, "上一回确认过，窗里摆的是那一回定的"
    assert "BL-1" in _grid(page) and "BL-2" in _grid(page)
    # 点了取消：照旧摆着、什么都不改（不是刚换过来的，不往回跳）
    _answers(page, None)
    page._preview_view._adjust_btn.click()                           # noqa: SLF001
    _app.processEvents()
    assert page._preview_view.current_layout() == "outsource" and "BL-2" in _grid(page)   # noqa: SLF001


def test_a_background_rebuild_does_not_pop_but_saving_asks(page) -> None:
    from bll.store import db

    _open(page)
    _answers(page, lambda choice: {"picked": choice.defaults, "defaults": choice.defaults,
                                   "head": {"order_date": choice.head["order_date"]}})
    _switch(page, "outsource")
    assert len(page.asked) == 1
    # 文件夹里来了新文件、工艺审核把 BL-2 也判成外协：后台重拼不弹窗，那一格数据里看得出还没确认
    _review(page, OUTSOURCE, OUTSOURCE)
    page._preview_build(force=True)                                  # noqa: SLF001
    _app.processEvents()
    assert len(page.asked) == 1
    assert page._preview_view._note.text().endswith("还没确认")       # noqa: SLF001
    assert "BL-2" in _grid(page), "新判外协的那一片照样进来"
    # 这时点「存进本单」：先弹确认窗；点了取消就不存
    _answers(page, None)
    page._preview_save()                                             # noqa: SLF001
    _app.processEvents()
    assert len(page.asked) == 1 + 1
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE doc_kind IN ('converted', 'outsource_file')").fetchone()[0] == 0
    finally:
        conn.close()
    # 确认了：接着存进本单
    _answers(page, lambda choice: {"picked": ["c:BL-1#0"], "defaults": choice.defaults,
                                   "head": {"outsourcer": "某某玻璃科技有限公司"}})
    page._preview_save()                                             # noqa: SLF001
    _app.processEvents()
    conn = db.connect()
    try:
        # 2026-12-07 起外协单存进这一单的「外协」页签（单据类型外协资料）
        rows = conn.execute("SELECT src_path FROM files WHERE doc_kind = 'outsource_file'").fetchall()
    finally:
        conn.close()
    assert len(rows) == 1 and "某某玻璃科技有限公司外协单" in str(rows[0][0])
    from openpyxl import load_workbook

    saved = load_workbook(str(rows[0][0])).active
    cells = "\n".join(str(c.value) for row in saved.iter_rows() for c in row if c.value is not None)
    assert "BL-1" in cells and "BL-2" not in cells, "存的是人确认之后的那一张"


def test_with_nothing_judged_the_person_ticks_the_pieces(page) -> None:
    _open(page, OK, OK)
    _answers(page, lambda choice: {"picked": ["c:BL-2#0"], "defaults": choice.defaults, "head": {}})
    _switch(page, "outsource")
    assert len(page.asked) == 1 and page.asked[0].defaults == []
    assert "BL-2" in _grid(page) and "BL-1" not in _grid(page)


def test_another_folder_starts_from_the_contract(page) -> None:
    _open(page)
    _switch(page, "outsource")                                       # 离屏不弹窗：照缺省摆着
    assert page._preview_layout == "outsource" and page.asked == []  # noqa: SLF001
    _answers(page, lambda choice: pytest.fail("换文件夹不该弹确认窗"))
    page.enter_folder(page.other)
    _app.processEvents()
    page._preview_build(force=True)                                  # noqa: SLF001
    _app.processEvents()
    assert page._preview_layout == dp.DEFAULT_LAYOUT                 # noqa: SLF001
    assert page._preview_view.current_layout() == dp.DEFAULT_LAYOUT  # noqa: SLF001
    assert page._preview_view._adjust_btn.isHidden()                 # noqa: SLF001


# ================================================================ 整理页「转 Excel → 外协单」

_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    yield
    for w in _MADE:
        try:
            for gate in getattr(w, "_test_gates", ()):
                gate.set()
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _format_page(monkeypatch, tmp_path):
    from activity.format_activity import FormatActivity
    from bll import exports
    from bll.formats import any_export

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    form = SimpleNamespace(ok=True, flags=[], note="", values={}, data={
        "items": [{"glass_no": "A-1", "product_config": FLAT, "height_mm": 800, "width_mm": 1200, "qty": 2,
                   "unit_price": 260},
                  {"glass_no": "B-1", "product_config": BENT, "height_mm": 3937, "width_mm": 1584, "qty": 1,
                   "unit_price": 900}],
        "requirements": "磨边：精磨四边；"})
    seen: list = []

    def plan_docs_with_layout(src, *, layout_key, progress=None, should_stop=None, **kw):
        seen.append(layout_key)
        if progress is not None:
            progress("已读出文件内容：测试")
        return [any_export.DocPlan(kind="outsource", layout_key=layout_key, title="外协单", form=form, ok=True)]

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan_docs_with_layout)
    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    page._test_gates = []                                            # noqa: SLF001
    page.asked = []
    page.planned = seen
    _MADE.append(page)
    src = tmp_path / "下单资料.txt"
    src.write_text("宽 1200 高 800", encoding="utf-8")
    page.open_path(str(src))
    assert page.choose_target("xlsx", "outsource") == ""
    return page


def _drain(page, timeout: float = 20.0) -> None:
    t0 = time.monotonic()
    while (any(j.state in (fq.QUEUED, fq.RUNNING) for j in page._jobs)     # noqa: SLF001
           and time.monotonic() - t0 < timeout):
        _app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        _app.processEvents()


def _format_answers(page, answer) -> None:
    page._exec_dialogs = True                                        # noqa: SLF001

    def ask(plan, filled):
        from bll.formats.any_export import outsource_choice

        page.asked.append(outsource_choice(plan, filled))
        return answer

    page._ask_outsource = ask                                        # noqa: SLF001


def test_the_format_page_lists_the_outsource_sheet_and_waits_for_the_confirmation(monkeypatch, tmp_path) -> None:
    page = _format_page(monkeypatch, tmp_path)
    assert "外协单" in [page._layout_combo.itemText(i) for i in range(page._layout_combo.count())]   # noqa: SLF001
    _format_answers(page, {"picked": ["c:B-1#0"], "defaults": [], "head": {"outsourcer": "某某玻璃科技有限公司"},
                           "prices": {BENT: "689"}})
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    assert page.planned == ["outsource"] and job.label == "Excel（外协单）"
    # 人不在这一页上：填好了停在队里等人确认，不当场弹
    assert job.state == fq.AWAITING and job.state_text() == "待确认" and page.asked == []
    page._on_queue_clicked(job.seq)                                  # noqa: SLF001
    assert len(page.asked) == 1 and [c.key for c in page.asked[0].rows] == ["c:A-1#0", "c:B-1#0"]
    assert job.state == fq.DONE and len(job.products) == 1
    from openpyxl import load_workbook

    ws = load_workbook(job.products[0]).active
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    assert "外协厂家：某某玻璃科技有限公司" in text and "B-1" in text and "A-1" not in text
    assert ws["G7"].value == 689 and "900" not in text and "260" not in text
    assert Path(job.products[0]).name.endswith("某某玻璃科技有限公司外协单.xlsx")


def test_cancelling_on_the_format_page_writes_no_file(monkeypatch, tmp_path) -> None:
    page = _format_page(monkeypatch, tmp_path)
    _format_answers(page, None)
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    assert job.state == fq.AWAITING
    page._on_queue_clicked(job.seq)                                  # noqa: SLF001
    assert len(page.asked) == 1
    assert job.state == fq.FAILED and job.said == od.NOT_CONFIRMED_SAID and not job.products
    assert not list((tmp_path / "exports").glob("*.xlsx")) if (tmp_path / "exports").exists() else True


def test_without_dialogs_the_format_page_follows_the_process_review(monkeypatch, tmp_path) -> None:
    # 离屏（不弹窗）：照工艺审核判外协的那几行出；这里没有参数表、一行都没判 = 不出文件、照实说
    page = _format_page(monkeypatch, tmp_path)
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    assert job.state == fq.FAILED and job.said == od.NONE_PICKED


def test_the_real_dialog_is_what_the_pages_open(monkeypatch, tmp_path) -> None:
    """两页弹的就是那一扇窗（把 exec 换成「点了确认」）：交回来的那一份能直接存。"""
    from ui.widgets import outsource_confirm_dialog as mod

    made: list = []

    def fake_exec(self):
        made.append(self)
        _tick(self, ["c:B-1#0"])
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(mod.OutsourceConfirmDialog, "exec", fake_exec)
    page = _format_page(monkeypatch, tmp_path)
    page._exec_dialogs = True                                        # noqa: SLF001
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    page._on_queue_clicked(job.seq)                                  # noqa: SLF001
    assert len(made) == 1 and job.state == fq.DONE and len(job.products) == 1

