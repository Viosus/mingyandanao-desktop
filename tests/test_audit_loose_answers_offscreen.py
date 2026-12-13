"""「AI审单」页「审几个文件」那一半能答了（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」，
`activity/audit_activity.py` + `ui/widgets/inbox_panel.InboxPanel.set_loose` + `bll/inbox/actions.write_loose`）：离屏。

钉住：散件的审单详情里有冲突的那一行真点下拉挑一个（鼠标），记进按审单键存的答案、这一行定了、页上那一行写结果；
「其他…」弹补答小窗自己写；右键只有填写、确认、撤回、打开出处文件；框里的文件变了，上一组的答案跟过去（`carry_from`）；
清空框之后不再跟。全程沙盒库（conftest 把 `db.connect()` 指到临时目录）、零模型、后台那一轮当场跑完。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity.audit_activity import AuditActivity  # noqa: E402
from bll.inbox import loose_answers, view  # noqa: E402
from bll.inbox.checklist import CONFLICT, MANUAL  # noqa: E402
from tests import probes_inbox as pi  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_task_sheet, item  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


def _db():
    from bll.store import db

    return db.connect()


def _loose_set() -> list:
    """四份散件（沙盒库）：两张任务单业务员张三 / 李四、合同粗磨四边、料单表尾精磨四边——业务员、磨边各有冲突。"""
    conn = _db()
    try:
        a = add_file(conn, None, "任务单1.pdf", doc_kind="task_sheet")
        b = add_file(conn, None, "任务单2.pdf", doc_kind="task_sheet")
        add_task_sheet(conn, None, a, salesman="张三", task_no="JX260814051.1")
        add_task_sheet(conn, None, b, salesman="李四", task_no="JX260814051.2")
        c = add_file(conn, None, "合同.xls", doc_kind="contract")
        add_contract(conn, None, c, requirements="1、粗磨四边")
        m = add_file(conn, None, "料单.xls", doc_kind="material_list")
        add_material(conn, None, m, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
        return [a, b, c, m]
    finally:
        conn.close()


@pytest.fixture
def page():
    p = AuditActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    p._panel.exec_dialogs = False                                 # noqa: SLF001
    p.resize(1200, 900)
    p._show_files_tab()                                          # noqa: SLF001
    p.show()
    QTest.qWaitForWindowExposed(p)
    yield p
    p.shutdown()
    p.hide()
    p.deleteLater()
    QApplication.processEvents()


def _audit(page, ids):
    """照「接着审」之后那一下：后台那一轮（SYNC 当场跑完）交来结论，摆到第 2 步「找缺项」那几组。"""
    page._board.start(ids, carry_from=page._carry_key)          # noqa: SLF001
    page._on_step_picked("items")                                # noqa: SLF001
    QApplication.processEvents()
    res = page._panel.result()                                   # noqa: SLF001
    assert res is not None and res.loose
    return res


def _wait(cond, ms: int = 2000) -> bool:
    for _ in range(ms // 20):
        if cond():
            return True
        QTest.qWait(20)
    return bool(cond())


def _click_pick(combo, text: str) -> None:
    """真点下拉、等列表弹出来、真点列表里那一项（同 `tests/test_inbox_choice_clicks_1212.py`）。"""
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    assert _wait(lambda: combo.view().isVisible()), "点了下拉，列表没弹出来"
    row = next(i for i in range(combo.count()) if text in (combo.itemText(i), combo.itemData(i)))
    view_ = combo.view()
    rect = view_.visualRect(combo.model().index(row, 0))
    QTest.qWait(QApplication.doubleClickInterval() + 80)
    QTest.mouseClick(view_.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    QApplication.processEvents()


def test_a_conflict_row_takes_a_real_click_and_is_stored_under_the_audit_key(page):
    ids = _loose_set()
    res = _audit(page, ids)
    assert pi.loose(page._panel) and not pi.rules_enabled(page._panel)       # noqa: SLF001
    assert item(res, "salesman").status == CONFLICT
    cell = pi.cell_for(page._panel, "salesman")                  # noqa: SLF001
    assert cell is not None, "散件那一页有冲突的那一行也摆下拉"
    _click_pick(cell.combo, "张三")
    conn = _db()
    try:
        got = loose_answers.load(conn, res.audit_key)["salesman"]
    finally:
        conn.close()
    assert got["value"] == "张三" and sorted(got["seen"]) == ["张三", "李四"]
    now = page._panel.result()                                   # noqa: SLF001
    assert item(now, "salesman").status == MANUAL and page._board.result() is now   # noqa: SLF001
    assert page.note_text() == "已记下「业务员姓名」：张三"


def test_the_choice_row_and_other_both_work(page):
    ids = _loose_set()
    res = _audit(page, ids)
    _click_pick(pi.cell_for(page._panel, "edge").combo, "精磨四边")         # noqa: SLF001
    assert item(page._panel.result(), "edge").status == MANUAL    # noqa: SLF001
    # 「其他…」：几份资料各写的都不对，自己写（补答小窗，一格不预填）
    seen: list = []

    def hook(dlg):
        seen.append(dlg.value())
        dlg.set_value("王五")
        dlg._done("fill")                                         # noqa: SLF001

    page._panel.answer_hook = hook                               # noqa: SLF001
    _click_pick(pi.cell_for(page._panel, "salesman").combo, view.OTHER_NAME)     # noqa: SLF001
    assert seen == [""], "补答小窗一格不预填（铁律 3）"
    conn = _db()
    try:
        assert loose_answers.load(conn, res.audit_key)["salesman"]["value"] == "王五"
    finally:
        conn.close()


def test_the_row_menu_only_has_fill_confirm_clear_and_open(page):
    ids = _loose_set()
    _audit(page, ids)
    row = page._panel.row_for("salesman")                        # noqa: SLF001
    menu = page._panel.build_menu(row)                           # noqa: SLF001
    names = [a.text() for a in menu.actions()]
    menu.deleteLater()
    assert set(names) <= {view.MENU_ZH[k] for k in view.LOOSE_MENU} and view.MENU_ZH["fill"] in names
    assert view.MENU_ZH["excuse"] not in names


def test_answers_follow_the_box_and_stop_after_clearing(page):
    ids = _loose_set()
    first = _audit(page, ids)
    _click_pick(pi.cell_for(page._panel, "salesman").combo, "张三")         # noqa: SLF001
    assert page._carry_key == first.audit_key                    # noqa: SLF001
    page._board.clear()                                          # noqa: SLF001
    second = _audit(page, ids[:3])                               # 框里拿掉了料单：审单键换了
    assert second.audit_key != first.audit_key
    assert item(second, "salesman").status == MANUAL, "上一组的答案跟过来了"
    page.clear_files()
    assert page._carry_key == ""                                 # noqa: SLF001
