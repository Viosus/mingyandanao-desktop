"""审单详情有冲突的那一行：几份资料各写的那几种，人在下拉里挑一个（2026-12-12 用户：「审单查出几份文件说法不一样时，
人要能在审单里挑对的那一个」）。

判据只此一份（`bll/inbox/checklist.ItemResult.said` → `bll/inbox/view.said_values` / `cell_entries` / `choose_plan`）：
电脑版页签的下拉、网页版那一份、订单助手卡、明言AI 替人挑（`bll/ai/assist_tools`，要弹确认卡）都照它摆。
这里钉：几份资料各写的那几种（带出处）排在下拉前面；填空题有冲突也摆下拉、末尾「其他…」自己写；老格子（没记 `seen`）
下拉上摆着人填的那一个；挑了就记、记着当时看到的几种说法、这一行定了；AI 替人挑冲突的那一项要弹卡；空着的「填写」不许
悄悄清掉人填过的那一格；订单助手卡问推荐那一阵键照常能点。临时库，零联网、零模型。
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
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from bll.inbox import actions, answers, checklist, service, view  # noqa: E402
from bll.inbox.checklist import CONFLICT, MANUAL, Evidence, ItemResult, ItemSpec  # noqa: E402
from bll.store import db  # noqa: E402
from tests import probes_inbox as probe  # noqa: E402
from tests.inbox_builders import (add_contract, add_file, add_material, add_order, add_task_sheet, item,  # noqa: E402
                                  new_db)
from ui.widgets.inbox_panel import InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _order(tmp_path):
    """磨边有冲突（合同粗磨、料单精磨），业务员有冲突（两张任务单一张张三、一张李四）。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、粗磨四边")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    t1 = add_file(conn, oid, "任务单1.pdf", doc_kind="task_sheet")
    t2 = add_file(conn, oid, "任务单2.pdf", doc_kind="task_sheet")
    add_task_sheet(conn, oid, t1, salesman="张三", task_no="JX260814051.1")
    add_task_sheet(conn, oid, t2, salesman="李四", task_no="JX260814051.2")
    return conn, oid


def _connect(tmp_path):
    return lambda: db.connect(tmp_path / "inbox.db")


# ======================================================================= 判据：几份资料各写的什么

def test_the_result_carries_what_each_file_says(tmp_path):
    conn, oid = _order(tmp_path)
    res = service.evaluate(conn, oid, plant={})
    edge = item(res, "edge")
    assert edge.status == CONFLICT
    said = view.said_values(edge)
    assert [(s.value, s.source) for s in said] == [("粗磨四边", "合同《合同.xls》 · 加工要求"),
                                                    ("精磨四边", "料单《料单.xls》 · 表尾备注")]
    assert said[0].quote == "1、粗磨四边", "原文片段照留（悬停、问人的那一句用）"
    sales = item(res, "salesman")
    assert sales.status == CONFLICT and [s.value for s in view.said_values(sales)] == ["张三", "李四"]


def test_rule_inferred_statements_say_which_rule():
    spec = ItemSpec(key="gas", no=1, label="充气", kind="choice", options=("氩气", "否"))
    rows = checklist.resolve([spec], [Evidence(key="gas", value="否", kind="inferred", rule="12A 不带 R"),
                                      Evidence(key="gas", value="氩气", source="聊天截图")], {}, {}, {})
    assert rows[0].status == CONFLICT
    assert [(s.value, s.source) for s in view.said_values(rows[0])] == [("氩气", "聊天截图"), ("否", "按12A 不带 R")]


def test_a_hand_built_row_without_said_falls_back_to_its_evidence():
    """手搭的结论（测试、老结论）`said` 是空的：照证据现算，单选题认得出选项的写选项原文。"""
    spec = ItemSpec(key="edge", no=1, label="磨边", kind="choice", options=("精磨四边", "粗磨四边", "其他"))
    row = ItemResult(spec=spec, status="conflict", value="x",
                     evidences=[Evidence(key="edge", value="四边精磨", source="A", norm="精磨四边"),
                                Evidence(key="edge", value="粗磨四边", source="B"),
                                Evidence(key="edge", value="粗磨四边", source="C"),
                                Evidence(key="edge", value="精磨四边", kind="manual", source="人工")])
    assert [(s.value, s.source) for s in view.said_values(row)] == [("精磨四边", "A"), ("粗磨四边", "B；C")]


def test_choice_entries_put_what_the_files_say_first_with_where_from(tmp_path):
    conn, oid = _order(tmp_path)
    edge = item(service.evaluate(conn, oid, plant={}), "edge")
    got = view.cell_entries(edge)
    assert [(e["value"], e["note"], e["said"]) for e in got] == [
        ("粗磨四边", "合同《合同.xls》 · 加工要求", True), ("精磨四边", "料单《料单.xls》 · 表尾备注", True),
        ("其他", "", False)]
    assert view.OTHER not in [e["value"] for e in got], "单选题清单上的选项就是全部，不另摆「其他…」"
    assert view.inline(edge)


def test_text_conflicts_get_a_dropdown_with_other(tmp_path):
    conn, oid = _order(tmp_path)
    sales = item(service.evaluate(conn, oid, plant={}), "salesman")
    assert view.inline(sales)
    got = view.cell_entries(sales)
    assert [e["value"] for e in got] == ["张三", "李四", view.OTHER]
    assert got[-1]["label"] == view.OTHER_NAME == "其他…"
    res = service.evaluate(conn, oid, plant={})
    assert view.choose_plan(res, "salesman", "李四") == {"do": "fill", "value": "李四"}
    assert view.choose_plan(res, "salesman", view.OTHER) == {"do": "other"}
    assert view.choose_plan(res, "salesman", "王五") is None, "下拉里没有的值不认"
    missing = next(r for r in res.items if r.status == "missing" and r.spec.kind == "text")
    assert not view.inline(missing), "填空题只有冲突时才摆下拉"


def test_an_old_answer_without_seen_shows_in_the_dropdown(tmp_path):
    """2026-12-07 之前填的（没记 `seen`）：照旧有冲突、照旧标红，下拉上摆着人填的那一个；填空题的那一个也在下拉里。"""
    conn, oid = _order(tmp_path)
    answers.fill(conn, oid, "edge", "精磨四边", label="磨边", actor="t@pc")
    answers.fill(conn, oid, "salesman", "王五", label="业务员姓名", actor="t@pc")
    res = service.evaluate(conn, oid, plant={})
    edge, sales = item(res, "edge"), item(res, "salesman")
    assert edge.status == sales.status == CONFLICT
    assert view.choice_values(edge) == ("精磨四边",) and view.row_problem(edge)
    assert view.choice_values(sales) == ("王五",)
    assert [e["value"] for e in view.cell_entries(sales)] == ["张三", "李四", "王五", view.OTHER]
    assert view.cell_entries(sales)[2]["note"].startswith("人工")


def test_picking_a_files_value_on_a_text_conflict_settles_it(tmp_path):
    conn, oid = _order(tmp_path)
    shown = service.evaluate(conn, oid, plant={})
    plan = view.choose_plan(shown, "salesman", "李四")
    out = actions.write(oid, shown, "salesman", plan["do"], plan["value"], connect=_connect(tmp_path))
    assert out.ok and out.said == "已记下「业务员姓名」：李四"
    assert set(answers.load(conn, oid)["salesman"]["seen"]) == {"张三", "李四"}
    sales = item(out.result, "salesman")
    assert (sales.status, sales.value) == (MANUAL, "李四")


def test_an_empty_fill_does_not_quietly_clear_an_answer(tmp_path):
    conn, oid = _order(tmp_path)
    answers.fill(conn, oid, "salesman", "王五", label="业务员姓名", actor="t@pc")
    shown = service.evaluate(conn, oid, plant={})
    out = actions.write(oid, shown, "salesman", "fill", "  ", connect=_connect(tmp_path))
    assert not out.ok and out.said == "「业务员姓名」没记下：空着"
    assert answers.load(conn, oid)["salesman"]["value"] == "王五"


def test_the_web_payload_carries_the_entries_and_the_statements(tmp_path):
    conn, oid = _order(tmp_path)
    tab = view.payload(service.evaluate(conn, oid, plant={}))
    rows = {it["key"]: it for g in tab["groups"] for it in g.get("items") or ()}
    assert [o["value"] for o in rows["edge"]["choice"]["options"]][:2] == ["粗磨四边", "精磨四边"]
    assert rows["edge"]["said"][1] == {"value": "精磨四边", "label": "精磨四边", "source": "料单《料单.xls》 · 表尾备注"}
    assert rows["salesman"]["choice"]["other"] == view.OTHER
    assert [o["label"] for o in rows["salesman"]["choice"]["options"]] == ["张三", "李四", "其他…"]
    assert "said" not in rows["rebate"]                     # 没有冲突的不带


# ======================================================================= 订单助手：同一份判据

def test_the_assist_card_offers_the_same_statements(tmp_path):
    from bll.order_assist import items as assist_items

    conn, oid = _order(tmp_path)
    res = service.evaluate(conn, oid, plant={})
    by = {it.key: it for it in assist_items.collect(res)}
    said = [c for c in by["edge"].choices if c.kind == "said"]
    assert [(c.value, c.source) for c in said] == [(s.value, s.source) for s in view.said_values(item(res, "edge"))]
    assert [c.value for c in by["edge"].choices] == ["粗磨四边", "精磨四边", "其他"], "单选题说法与清单选项不重摆"
    assert [c.value for c in by["salesman"].choices if c.kind == "said"] == ["张三", "李四"]


@pytest.fixture
def tool_conn(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    conn, oid = _order(tmp_path)
    path = str(tmp_path / "inbox.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return conn, oid


def test_the_ai_picking_between_conflicting_files_asks_first(tool_conn):
    """AI 替人在几份资料的说法里挑一个 = 改这一单上写着的东西：要弹确认卡（铁律 2）；卡上写文件上另写着什么。"""
    from bll.ai import assist_tools

    conn, oid = tool_conn
    args = {"order_id": oid, "answers": [{"key": "edge", "value": "精磨四边"}]}
    assert assist_tools.asks_inbox_answer(conn, args) is True
    assert assist_tools.precheck_inbox_answer(conn, args) == ""
    brief = assist_tools.brief_inbox_answer(conn, args)
    assert brief.lines == ("磨边：精磨四边（文件上另写着：粗磨四边）",)
    # 没有冲突、空着的照旧直接记
    plain = {"order_id": oid, "answers": [{"key": "rebate", "value": "否"}]}
    assert assist_tools.asks_inbox_answer(conn, plain) is False


# ======================================================================= 电脑版页签：真点

class _Wired:
    def __init__(self, tmp_path, conn, oid):
        self.conn, self.oid = conn, oid
        connect = _connect(tmp_path)
        panel = InboxPanel()
        panel.exec_dialogs = False
        panel.resize(1100, 900)
        panel.fill_requested.connect(lambda k, v: self._apply(
            actions.write(oid, panel.result(), k, "fill", v, connect=connect)))
        panel.answers_requested.connect(lambda picks: self._apply(
            actions.fill_many(oid, panel.result(), picks, connect=connect)))
        self.panel = panel
        panel.show_result(service.evaluate(conn, oid, plant={}))
        panel.show()
        QTest.qWaitForWindowExposed(panel)

    def _apply(self, out) -> None:
        if out.result is not None:
            self.panel.show_result(out.result)

    def close(self) -> None:
        self.panel.hide()
        self.panel.deleteLater()
        QApplication.processEvents()



@pytest.fixture
def wired(tmp_path):
    conn, oid = _order(tmp_path)
    w = _Wired(tmp_path, conn, oid)
    yield w
    w.close()


def _click(combo, text: str) -> None:
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    for _ in range(100):
        if combo.view().isVisible():
            break
        QTest.qWait(20)
    i = next(i for i in range(combo.count()) if text in (combo.itemText(i), combo.itemData(i)))
    rect = combo.view().visualRect(combo.model().index(i, 0))
    QTest.qWait(QApplication.doubleClickInterval() + 80)
    QTest.mouseClick(combo.view().viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    QApplication.processEvents()


def test_the_dropdown_lists_the_statements_with_their_sources_in_the_popup(wired):
    from ui.widgets import inbox_panel

    cell = probe.cell_for(wired.panel, "edge")
    assert probe.option_names(cell) == ["粗磨四边", "精磨四边", "其他"]      # 收起时只摆名字
    combo = cell.combo
    notes = [combo.itemData(i, inbox_panel._NOTE_ROLE) for i in range(combo.count())]   # noqa: SLF001
    assert notes == ["合同《合同.xls》 · 加工要求", "料单《料单.xls》 · 表尾备注", None]
    assert probe.shown_option(cell) == ""                                   # 有冲突、没人填过：不替人摆一个


def test_clicking_a_files_value_on_a_text_conflict(wired):
    sales = probe.cell_for(wired.panel, "salesman")
    assert sales is not None and probe.option_names(sales) == ["张三", "李四", "其他…"]
    _click(sales.combo, "李四")
    assert answers.load(wired.conn, wired.oid)["salesman"]["value"] == "李四"
    assert item(wired.panel.result(), "salesman").status == MANUAL


def test_other_opens_the_answer_window_with_the_statements_and_nothing_filled(wired):
    seen: list = []

    def hook(dlg):
        edit = dlg.findChild(QComboBox, "inboxAnswerEdit")
        seen.append(([edit.itemText(i) for i in range(edit.count())], edit.currentText()))
        dlg.set_value("王五")
        dlg._done("fill")                                                   # noqa: SLF001

    wired.panel.answer_hook = hook
    _click(probe.cell_for(wired.panel, "salesman").combo, "其他…")
    assert seen == [(["张三", "李四"], "")], "几份资料各写的摆在小窗的下拉里，一格不预填"
    assert answers.load(wired.conn, wired.oid)["salesman"]["value"] == "王五"
    assert item(wired.panel.result(), "salesman").status == MANUAL


def test_the_assist_card_buttons_stay_clickable_while_advice_is_fetched():
    """订单助手卡问推荐那一阵（10～30 秒）原先整张卡的键全灰着，主色那几颗看着和能点的一样——点了什么都不发生。
    2026-12-12 起卡上是「一次问一题」（`bll/order_assist/flow.py`）：有冲突的那一题照样每个说法一颗键、问推荐时照样能点。"""
    from bll.order_assist import card as card_mod
    from bll.order_assist import flow
    from bll.order_assist.stage import FolderFacts
    from bll.inbox.service import InboxResult
    from ui.widgets.order_assist_card import OrderAssistCard

    spec = ItemSpec(key="edge", no=1, label="磨边", kind="choice", options=("精磨四边", "粗磨四边"), important=True)
    row = ItemResult(spec=spec, status="conflict", value="精磨四边；粗磨四边",
                     evidences=[Evidence(key="edge", value="精磨四边", source="料单"),
                                Evidence(key="edge", value="粗磨四边", source="合同")])
    res = InboxResult(order_id=7, order={"customer": "冠鲁", "project_name": "歇甲庄", "order_no": "JX260101001"},
                      items=[row], tally=checklist.tally([row]), files=["A合同.xls"])
    card = card_mod.build(res, FolderFacts(order_id=7))
    qs = flow.questions(card, FolderFacts(order_id=7), {})
    w = OrderAssistCard()
    try:
        got: list = []
        w.answered.connect(lambda qid, k, text: got.append((qid, k, text)))
        w.show_card(card, flow.view(qs, {}, in_flow=True))
        w.resize(600, 500)
        w.show()
        QTest.qWaitForWindowExposed(w)
        w.set_busy(True)
        from PySide6.QtWidgets import QPushButton

        btn = next(b for b in w.findChildren(QPushButton, "assistChoice") if b.text().startswith("粗磨四边"))
        assert btn.isEnabled()
        QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
        q = w.question_card().question()
        assert q.item_key == "edge" and len(got) == 1 and got[0][0] == q.qid
        assert q.option(got[0][1]).value == "粗磨四边"
    finally:
        w.hide()
        w.deleteLater()
        QApplication.processEvents()
