# -*- coding: utf-8 -*-
"""订单助手一题点了没过去（2026-12-13 用户：「订单助手在产品的页面点了确定但是陷入了轮回，同一个界面出不去了，怀疑有好几个页面
都有相同问题」「所有的页面轮回问题无非是程序本身bug或者是信息缺少，会话有义务让用户知道问题在哪里，并且给出解决方案」）。

bll 那一半（零 Qt）：
1. 录进 ERP 那一步的两处程序毛病改掉了：新建产品建不成——毛病不出在哪一层没找到时当场说、不再逐层问一遍；逐层挑完还建不成，
   回到产品那一题时**不再摆「新建产品」**、题目下面写着为什么（原先回去照样摆、点了又是逐层那几题，一圈一圈转）；
   每一层都对上了、拼出来的名字和合同上不一样时摆一题「照 ERP 的层新建？」（原先这一行凭空没了题）；
2. 「其他」写的名字 ERP 里没有：交回名字相近的那几项与「新建」当办法；
3. 点了「录进 ERP」后台在录：卡上摆「正在录进 ERP」，不再马上摆回「录进 ERP？」；
4. `stuck.explain`：原因只取程序手上的事实，都没有才说「点了「X」，这一题照旧在这儿。」并标「程序没做成」。
界面那一半（离屏，真资源页 + 真明言AI 页 + 订单助手控制器，真鼠标点）：「其他」写错 → 卡上那一题下面摆「这一题没过去」那一块、
对话里记一行；点那一块上名字相近的那一项就过去了；录进 ERP 在后台没成回到「录进 ERP？」时那一块照录那一串说的那一句说为什么；
「其他」里写的字不跟到下一题。
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton  # noqa: E402

from bll.erp_api import order_push, product_name  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.order_assist import erp_ask, flow, stuck  # noqa: E402
from bll.order_assist import text as T  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402
from tests.test_erp_ask_1213 import DRAFT, PROF  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(product_name, "program_rules", lambda: [])
    erp_ask.drop_all()
    yield
    erp_ask.drop_all()


def _ask(fake: FakeErp | None = None, **more) -> erp_ask.ErpAsk:
    fake = fake or FakeErp()
    draft = copy.deepcopy(dict(DRAFT, **more))
    session = ErpSession(URL, "2026017", "pw", transport=fake.transport())
    plan = order_push.make_plan(session, draft, prof=PROF)
    return erp_ask.ErpAsk(order_id=7, draft=draft, session=session, plan=plan)


def _q(ask, kind: str):
    return next(q for q in erp_ask.questions(ask) if erp_ask.parse_qid(q.qid)[0] == kind)


def _kinds(ask) -> list[str]:
    return [erp_ask.parse_qid(q.qid)[0] for q in erp_ask.questions(ask)]


# ======================================================================= 录进 ERP 那一步的程序毛病

def test_an_unbuildable_new_product_says_why_at_once_and_stops_offering_itself():
    ask = _ask(items=[dict(DRAFT["items"][0], product_config="8mm超白钢化+1.52PVB(透明)+8mm超白钢化")])
    q = _q(ask, "product")
    assert any(o.key == "newp:" for o in q.options)
    got = erp_ask.apply(ask, q.qid, "newp:")
    assert not got.changed and "没法新建" in got.said and got.cause == stuck.CAUSE_INFO
    assert "layer" not in _kinds(ask), "建不成的不再逐层问一遍"
    again = _q(ask, "product")
    assert all(o.key != "newp:" for o in again.options), "建不成就不再摆「新建产品」（原先点了又是一圈）"
    assert T.ERP_NEW_FAILED.split("：")[0] in again.head


def test_a_layer_walk_that_still_fails_goes_back_without_new_product(monkeypatch):
    from tests.test_erp_new_product_layers_1204b import CONTRACT, _fake

    ask = _ask(_fake(), items=[dict(DRAFT["items"][0], product_config=CONTRACT)])
    q = _q(ask, "product")
    got = erp_ask.apply(ask, q.qid, "newp:")
    assert got.changed and "layer" in _kinds(ask), "缺一层：逐层挑"
    monkeypatch.setattr(order_push, "choose_new_product", lambda *a, **k: False)
    for _round in range(6):
        layers = [x for x in erp_ask.questions(ask) if erp_ask.parse_qid(x.qid)[0] == "layer"]
        if not layers:
            break
        lay = layers[0]
        opt = next(o for o in lay.options if o.key.startswith("ly:"))
        got = erp_ask.apply(ask, lay.qid, opt.key)
    assert got.back == ("product", "0") and got.cause == stuck.CAUSE_INFO, "挑完了还建不成：回到产品那一题"
    back = _q(ask, "product")
    assert all(o.key != "newp:" for o in back.options)
    assert "layer" not in _kinds(ask)


def test_a_name_that_assembles_differently_is_shown_and_built_on_click(monkeypatch):
    from bll.erp_api import new_product

    ask = _ask(items=[dict(DRAFT["items"][0], product_config="8mm超白钢化+12A+8mm超白钢化")])
    q = _q(ask, "product")
    norm = __import__("bll.erp_api.match", fromlist=["norm"]).norm(ask.plan.lines[0]["product"])
    draft = new_product.ProductDraft(name=ask.plan.lines[0]["product"], layers=[{"x": 1}],
                                     form={"itemname": "8mm超白钢化+12A(结)+8mm超白钢化"},
                                     parts=["8mm超白钢化", "12A", "8mm超白钢化"])
    def _plan_new(*_a, **_k):
        ask.plan.product_drafts[norm] = draft
        return draft

    monkeypatch.setattr(order_push, "plan_new_product", _plan_new)
    made: list = []
    monkeypatch.setattr(order_push, "choose_new_product", lambda plan, i, **k: made.append(i) or True)
    got = erp_ask.apply(ask, q.qid, "newp:")
    assert got.changed
    conf = _q(ask, "newconf")
    assert "8mm超白钢化+12A(结)+8mm超白钢化" in conf.head, "照 ERP 的规矩拼出来的名字摆出来给人看"
    assert [o.key for o in conf.options] == ["mk:", "window:"]
    assert "product" not in _kinds(ask)
    got = erp_ask.apply(ask, conf.qid, "mk:")
    assert got.changed and made == [0]


def test_a_typed_name_erp_does_not_have_offers_the_close_ones():
    ask = _ask(items=[dict(DRAFT["items"][0], product_config="神秘玻璃X")])
    q = _q(ask, "product")
    got = erp_ask.apply(ask, q.qid, flow.OTHER, "8mm超白")
    assert not got.changed and got.said == T.ERP_NOT_FOUND.format(value="8mm超白")
    assert got.cause == stuck.CAUSE_INPUT
    labels = [label for _k, label in got.fixes]
    assert any("8mm超白钢化" in label for label in labels), labels
    assert all("（旧）" not in label for label in labels), "停用的不摆"
    customer = _ask(customer="某某不认识的公司")
    cq = _q(customer, "customer")
    got = erp_ask.apply(customer, cq.qid, flow.OTHER, "有限公司")       # 几家都含着：认不准一家，摆出来让人挑
    keys = [k for k, _l in got.fixes]
    assert any(k.startswith("c:") for k in keys) and "new:" in keys


def test_pushing_shows_its_own_busy_question():
    from bll.order_assist import stage as st
    from bll.order_assist.card import Card

    card = Card(order_id=7, stage=st.READY_ERP, actions=("erp",))
    erp_ask.mark_pushing(7, True)
    titles = [q.title for q in flow.questions(card)]
    assert titles == [T.ERP_PUSHING], "录着的时候不再摆回「录进 ERP？」"
    assert flow.is_busy(flow.questions(card)[0])
    erp_ask.mark_pushing(7, False)
    assert [q.title for q in flow.questions(card)] == [T.Q_ERP]


# ======================================================================= stuck.explain

def _question(step=flow.STEP_GAPS, item_key="edge", title="「磨边」按哪一种？", options=(), other=True, qid=None):
    return flow.Question(qid=qid or f"{step}:{item_key}:x", step=step, title=title, item_key=item_key,
                         item_label="磨边", item_kind="text", options=list(options), other=other)


def test_slot_of_ignores_material_and_tells_kinds_apart():
    a = _question(qid="gaps:edge:aaa")
    b = _question(qid="gaps:edge:bbb")
    assert flow.slot_of(a) == flow.slot_of(b) == ("item", "gaps", "edge")
    erp = flow.Question(qid="erp:product:0:abc", step=flow.STEP_ERP, title="x")
    assert flow.slot_of(erp) == ("erp", "product", "0")
    act = flow.Question(qid="erp:deadbeef", step=flow.STEP_ERP, title=T.Q_ERP)
    assert flow.slot_of(act) == ("act", flow.STEP_ERP)
    ask = flow.Question(qid="gaps:ask:123", step=flow.STEP_GAPS, title="x")
    assert flow.slot_of(ask) == ("ask",)


def test_explain_takes_reasons_only_from_program_facts():
    q = _question(options=[flow.Option(key="excuse", label=T.EXCUSE_OPTION, do=flow.DO_EXCUSE)])
    failed = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown="精磨四边",
                           said="「磨边」没记下：写库出错了")
    got = stuck.explain(failed, q)
    assert got.why == "「磨边」没记下：写库出错了。" and got.cause == stuck.CAUSE_PROGRAM
    assert [f.do for f in got.fixes] == [stuck.DO_INBOX, stuck.DO_EXCUSE, stuck.DO_ASK_AI]
    written = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown="精磨四边",
                            said="已记下「磨边」：精磨四边", changed=True)

    class _Row:
        status = "conflict"
        note = "料单写的粗磨四边"

    got = stuck.explain(written, q, row=_Row())
    assert got.why.startswith("记下了「精磨四边」，「磨边」照旧是有冲突") and got.cause == stuck.CAUSE_INFO
    silent = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown="精磨四边", said="已记下「磨边」：精磨四边")
    got = stuck.explain(silent, q)
    assert got.why == T.STUCK_SAME.format(shown="精磨四边") and got.cause == stuck.CAUSE_PROGRAM, \
        "写进去了、题却没动：那就是程序的事"


def test_explain_for_actions_uses_the_fill_reason_and_offers_account_and_retry():
    from bll.order_assist.stage import FolderFacts

    q = flow.Question(qid="contract:abc", step=flow.STEP_CONTRACT, title=T.Q_CONTRACT,
                      options=[flow.Option(key="fill", label=T.FILL_CONTRACT, do=flow.DO_FILL)])
    att = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown=T.FILL_CONTRACT, key="fill",
                        said="正在填写", pending=True)
    got = stuck.explain(att, q, facts=FolderFacts(order_id=7, draft="failed", draft_why="连不上模型服务"))
    assert got.why == "合同没填成：连不上模型服务。"
    assert [f.do for f in got.fixes] == [stuck.DO_PREVIEW, stuck.DO_RETRY, stuck.DO_ASK_AI]
    q = flow.Question(qid="erp:x", step=flow.STEP_ERP, title=T.Q_ERP,
                      options=[flow.Option(key="erp", label=T.PUSH_ERP, do=flow.DO_ERP)])
    att = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown=T.PUSH_ERP, key="erp",
                        said="这台电脑上还没有存 ERP 账号，没有录进 ERP。", pending=True)
    got = stuck.explain(att, q)
    assert got.cause == stuck.CAUSE_INFO and got.fixes[0].do == stuck.DO_ERP_ACCOUNT
    lost = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown=T.PUSH_ERP, said="正在读 ERP",
                         pending=True)
    assert stuck.explain(lost, q).why == T.STUCK_LOST.format(shown=T.PUSH_ERP)


def test_the_conversation_line_names_the_question_the_reason_and_what_to_do():
    q = _question()
    att = stuck.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown="x", said="「磨边」没记下：写库出错了")
    got = stuck.explain(att, q)
    line = stuck.line(got, q.title)
    assert line.startswith("「「磨边」按哪一种」没过去：「磨边」没记下：写库出错了。可以：")
    assert line.endswith(T.FIX_SKIP) and T.FIX_INBOX in line
    assert stuck.is_stuck_line(flow.LINE_HEAD + line)
    assert not stuck.is_stuck_line(f"{flow.LINE_HEAD}磨边：精磨四边")


# ======================================================================= 界面：卡上那一块、对话里那一行

@pytest.fixture
def erp_rig(monkeypatch, tmp_path):
    from tests.inbox_builders import add_file
    from tests.test_order_flow_offscreen import _make_rig, _open, _teardown

    r = _make_rig(monkeypatch, tmp_path, conflict=False)
    from bll.store import db

    conn = db.connect()
    r.fid = add_file(conn, r.oid, "已制合同.xlsx", doc_kind="contract_final")
    conn.close()
    _open(r)
    yield r
    _teardown(r)


def _hand_over(r, **more):
    fake = FakeErp()
    session = ErpSession(URL, "2026017", "pw", transport=fake.transport())
    draft = copy.deepcopy(dict(DRAFT, **more))
    plan = order_push.make_plan(session, draft, prof=PROF)
    pusher = r.orders.erp_flow()
    pusher._open(r.oid, draft, session, plan, final_id=r.fid, numbered_ok=True)     # noqa: SLF001
    return pusher


def _type_other(qc, text: str) -> None:
    from tests.test_order_flow_offscreen import _click, _shown

    _click(_shown(qc, "questionOther"))
    edit = qc.findChild(QPlainTextEdit, "questionOtherEdit")
    edit.setFocus()
    edit.setPlainText(text)
    _click(_shown(qc, "questionOtherOk"))


def _block(qc):
    return next((w for w in qc.findChildren(QLabel, "questionStuckWhy") if w.isVisible()), None)


def test_a_typed_name_that_goes_nowhere_is_explained_on_the_card_and_in_the_chat(erp_rig):
    from tests.test_order_flow_offscreen import _click, _qcard
    from ui.widgets.question_card import FlowAnswerLine

    r = erp_rig
    _hand_over(r, customer="嘉林建设集团有限公司", items=[dict(DRAFT["items"][0], product_config="神秘玻璃X")])
    q = _qcard(r).question()
    assert erp_ask.parse_qid(q.qid)[0] == "product"
    _type_other(_qcard(r), "8mm超白")
    QApplication.processEvents()
    qc = _qcard(r)
    assert flow.slot_of(qc.question()) == flow.slot_of(q), "这一题没过去"
    why = _block(qc)
    assert why is not None and why.text() == T.STUCK_WHY.format(why="ERP 里没有「8mm超白」。")
    title = next(w for w in qc.findChildren(QLabel, "questionStuckTitle") if w.isVisible())
    assert title.text() == T.STUCK_TITLE
    cause = next(w for w in qc.findChildren(QLabel, "questionStuckCause") if w.isVisible())
    assert cause.text() == T.CAUSE_NAMES["input"]
    fixes = [b for b in qc.findChildren(QPushButton, "questionFix") if b.isVisible()]
    labels = [b.text() for b in fixes]
    assert T.FIX_WINDOW in labels and T.FIX_ASK_AI in labels and T.FIX_OTHER in labels, labels
    lines = [w for w in r.chat.findChildren(FlowAnswerLine, "flowAnswer") if stuck.is_stuck_line(w.text())]
    assert len(lines) == 1 and "ERP 里没有「8mm超白」" in lines[0].text() and lines[0].property("stuck") == "true"
    edit = qc.findChild(QPlainTextEdit, "questionOtherEdit")
    assert edit.toPlainText() == "8mm超白", "写的字留着，改一改再交"
    near = next(b for b in fixes if "8mm超白钢化" in b.text())
    _click(near)
    QApplication.processEvents()
    after = _qcard(r).question()
    assert erp_ask.parse_qid(after.qid)[0] != "product", "点了名字相近的那一项就过去了"
    assert _block(_qcard(r)) is None
    assert erp_ask.active(r.oid).plan.lines[0]["item"]["ItemName"] == "8mm超白钢化"
    edit = _qcard(r).findChild(QPlainTextEdit, "questionOtherEdit")
    assert edit is None or edit.toPlainText() == "", "上一题写的字不跟到下一题"


def test_a_push_that_fails_in_the_background_says_why_when_the_question_comes_back(erp_rig, monkeypatch):
    from tests.test_order_flow_offscreen import _click, _qcard

    r = erp_rig
    said = "这台电脑上还没有存 ERP 账号，没有录进 ERP。"
    monkeypatch.setattr(r.orders, "_erp_push_usable", lambda: True, raising=False)   # 本厂资料里有 ERP 地址
    from bll import erp_entry

    monkeypatch.setattr(erp_entry, "finals_left", lambda *_a, **_k: 1)              # 已制合同还没录进 ERP
    _hand_over(r)
    pusher = r.orders.erp_flow()
    monkeypatch.setattr(pusher, "go", lambda plan: pusher.say(said))   # 后台录、没录成：录那一串说一句
    from tests.test_erp_ask_offscreen_1213 import _option

    _click(_option(r, T.ERP_GO))
    QApplication.processEvents()
    QApplication.processEvents()
    q = _qcard(r).question()
    assert flow.slot_of(q) == ("act", flow.STEP_ERP), "没录成：回到「录进 ERP？」那一题"
    why = _block(_qcard(r))
    assert why is not None and why.text() == T.STUCK_WHY.format(why=said)
    labels = [b.text() for b in _qcard(r).findChildren(QPushButton, "questionFix") if b.isVisible()]
    assert labels[:2] == [T.FIX_ERP_ACCOUNT, T.FIX_RETRY]
    went: list = []
    monkeypatch.setattr(r.orders, "go", lambda key, params=None: went.append((key, params)) or "", raising=False)
    _click(next(b for b in _qcard(r).findChildren(QPushButton, "questionFix") if b.text() == T.FIX_ERP_ACCOUNT))
    assert went == [("settings", {"focus": "account"})]


def test_a_push_that_went_through_is_not_called_stuck_and_its_number_goes_into_the_chat(erp_rig, monkeypatch):
    """2026-12-15 排查：文件夹里还有一份已制合同没录时，录成了卡上接着摆「录进 ERP？」问下一份——同一样，原先当成这一下
    没过去，卡上与对话里都说「上一次点了「录进 ERP」，没做成」，录成的 JX 号对话里也没有；人以为没录上，再去 ERP 手录就是重单。"""
    from tests.test_order_flow_offscreen import _click, _qcard
    from ui.widgets.question_card import FlowAnswerLine

    r = erp_rig
    said = "已录进 ERP：JX261215001，3 行。已审核到生效。"
    monkeypatch.setattr(r.orders, "_erp_push_usable", lambda: True, raising=False)   # 本厂资料里有 ERP 地址
    from bll import erp_entry

    monkeypatch.setattr(erp_entry, "finals_left", lambda *_a, **_k: 1)              # 还有一份已制合同没录
    _hand_over(r)
    pusher = r.orders.erp_flow()
    monkeypatch.setattr(pusher, "go", lambda plan: pusher.say(said))   # 后台录成了：录那一串说那一句
    from tests.test_erp_ask_offscreen_1213 import _option

    _click(_option(r, T.ERP_GO))
    QApplication.processEvents()
    QApplication.processEvents()
    q = _qcard(r).question()
    assert flow.slot_of(q) == ("act", flow.STEP_ERP), "还有一份没录：接着问「录进 ERP？」"
    assert _block(_qcard(r)) is None, "录成了不是「没过去」"
    lines = [w.text() for w in r.chat.findChildren(FlowAnswerLine, "flowAnswer")]
    assert not any(stuck.is_stuck_line(t) for t in lines), lines
    assert any("JX261215001" in t for t in lines), lines


def test_ask_ai_sends_the_question_and_the_reason(erp_rig, monkeypatch):
    from tests.test_order_flow_offscreen import _click, _qcard

    r = erp_rig
    _hand_over(r, items=[dict(DRAFT["items"][0], product_config="神秘玻璃X")])
    _type_other(_qcard(r), "随便写的")
    QApplication.processEvents()
    sent: list = []
    monkeypatch.setattr(r.chat, "submit", lambda text, **k: sent.append(text) or "")
    _click(next(b for b in _qcard(r).findChildren(QPushButton, "questionFix") if b.text() == T.FIX_ASK_AI))
    assert len(sent) == 1 and "随便写的" in sent[0] and "ERP 里没有「随便写的」" in sent[0]
