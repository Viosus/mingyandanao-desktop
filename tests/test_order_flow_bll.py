# -*- coding: utf-8 -*-
"""订单助手的「一次问一题」bll 那一半（2026-12-12 用户第 2、3 条，`bll/order_assist/flow.py`）。

- 程序定先后：查缺补漏（要向客户要的先合成一题）→ 定疑惑项（有冲突的、推出来还没确认的）→ 信息收集完全 → 填写合同 →
  放进已制合同 → 录进 ERP；一题最多一个推荐（只认程序核过的那一个）、动作题没有；「其他」自己写；
- 有冲突的那一题摆出几份资料各写的每一种说法（带出处）；新冒出来的冲突排到最前面、今天开过了也再自动打开一次；
- 跳过 / 拿回来 / 复制过追问不再问；人点了哪一个怎么写、记进对话的那一行怎么写；
- 对话这一头：记一行「订单助手：…」（连着点几下并成一条）、交给模型之前并进人打的那一句（不出现两条 user 挨着）、
  任务那一段只交跳过的题、工作模式「订单助手」不摆进模式切换。
全程临时 SQLite、假模型（不联网）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.inbox.checklist import Evidence, ItemResult, ItemSpec, tally  # noqa: E402
from bll.inbox.service import InboxResult  # noqa: E402
from bll.order_assist import advise, card as card_mod, flow, settings, stage as st  # noqa: E402
from bll.order_assist import text as TX  # noqa: E402

TEMPER = ItemSpec(key="temper", no=3, label="钢化", kind="choice", options=("全钢", "半钢", "不钢化"))
EDGE = ItemSpec(key="edge", no=4, label="磨边", kind="choice", options=("精磨四边", "粗磨", "其他"), detail=("其他",))
DELIVERY = ItemSpec(key="delivery_date", no=1, label="交货日期", kind="text", important=True)
CONTACT = ItemSpec(key="contact", no=2, label="联系人", kind="text")
DRAWING = ItemSpec(key="drawing", no=5, label="加工图", kind="file")
ADDRESS = ItemSpec(key="address", no=6, label="送货地址", kind="text")


def _ev(key, value, source="合同《A》", quote="", rule="", kind="received"):
    return Evidence(key=key, value=value, source=source, quote=quote or value, rule=rule, kind=kind)


def _res(rows, *, files=("A合同.xls",), final=(), nonexistent=()):
    return InboxResult(order_id=7, order={"customer": "冠鲁", "project_name": "歇甲庄", "order_no": "JX260101001"},
                       items=list(rows), tally=tally(list(rows)), files=list(files), final_files=list(final),
                       nonexistent=list(nonexistent))


def _gaps_rows(*, address_said=("青岛市黄岛区", "济南市历下区")):
    return [
        ItemResult(spec=DELIVERY, status="missing"),
        ItemResult(spec=CONTACT, status="missing"),
        ItemResult(spec=TEMPER, status="conflict", value="全钢；半钢",
                   evidences=[_ev("temper", "全钢", "料单 · 玻璃配置", "6钢+12A+6钢"),
                              _ev("temper", "半钢", "聊天截图", "半钢就行")]),
        ItemResult(spec=EDGE, status="inferred", value="精磨四边",
                   evidences=[_ev("edge", "精磨四边", rule="本厂缺省精磨四边", kind="inferred")]),
        ItemResult(spec=ADDRESS, status="conflict", value="；".join(address_said),
                   evidences=[_ev("address", v, src) for v, src in zip(address_said, ("合同《A》", "聊天截图", "料单"))]),
    ]


def _facts(**kw):
    base = {"order_id": 7, "status": "collecting", "priced": True}
    base.update(kw)
    return st.FolderFacts(**base)


def _card(rows=None, facts=None, **kw):
    facts = facts or _facts()
    return card_mod.build(_res(rows if rows is not None else _gaps_rows(), **kw), facts), facts


# ======================================================================= 排题

def test_questions_follow_the_program_order():
    card, facts = _card()
    qs = flow.questions(card, facts, {})
    steps = [q.step for q in qs]
    assert steps == sorted(steps, key=[s for s, _n in flow.STEPS].index), "按步骤先后排"
    ask = qs[0]
    assert ask.step == flow.STEP_GAPS and ask.title == TX.Q_ASK.format(n=1) and "交货日期" in ask.head
    assert [o.label for o in ask.options] == [TX.COPY_ASK, TX.EACH] and not ask.other and ask.recommended is None
    assert [q.item_key for q in qs[1:]] == ["contact", "temper", "edge", "address"]
    assert {q.item_key: q.step for q in qs[1:]}["temper"] == flow.STEP_DECIDE
    contact = qs[1]
    assert contact.title == TX.Q_TEXT.format(label="联系人") and contact.other
    edge = next(q for q in qs if q.item_key == "edge")
    assert edge.title == TX.Q_INFERRED.format(label="磨边", value="精磨四边")


def test_each_spreads_the_customer_items_into_their_own_questions():
    card, facts = _card()
    qs = flow.questions(card, facts, {"each": True})
    assert qs[0].item_key == "delivery_date" and qs[0].step == flow.STEP_GAPS
    assert not any(q.options and q.options[0].do == flow.DO_COPY for q in qs)


def test_a_conflict_offers_every_statement_with_its_source_and_other():
    card, facts = _card()
    q = next(q for q in flow.questions(card, facts, {}) if q.item_key == "temper")
    assert q.title == TX.Q_CONFLICT.format(label="钢化")
    said = [(o.value, o.note) for o in q.options][:2]
    assert said == [("全钢", "料单 · 玻璃配置"), ("半钢", "聊天截图")]
    assert {o.value for o in q.options} >= {"全钢", "半钢", "不钢化"} and q.other
    text_q = next(q for q in flow.questions(card, facts, {}) if q.item_key == "address")
    assert [o.value for o in text_q.options] == ["青岛市黄岛区", "济南市历下区"] and text_q.other


def test_at_most_one_recommendation_and_only_the_verified_one():
    rows = _gaps_rows()
    # 推荐只从卡上来：卡上那几项的推荐是 `advise.apply` 标的、模型交回的先过 `advise.gate`（程序核过）
    raw = {"items": [{"key": "temper", "pick": "半钢", "why": "聊天里客户说的"},
                     {"key": "address", "pick": "编出来的地址", "why": ""}]}
    from bll.order_assist import items as items_mod

    advice, dropped = advise.gate(raw, items_mod.collect(_res(rows)))
    assert dropped == 1, "资料里没有的地址过不了闸"
    card = card_mod.build(_res(rows), _facts(), advice=advice)
    assert next(q for q in flow.questions(card, _facts(), {}) if q.item_key == "address").recommended is None
    qs = flow.questions(card, _facts(), {})
    temper = next(q for q in qs if q.item_key == "temper")
    assert temper.recommended is not None and temper.recommended.value == "半钢"
    assert temper.recommended.why == "聊天里客户说的"
    assert sum(o.recommended for o in temper.options) == 1
    # 卡上那一项被人手搭成两个推荐：题上只认第一个
    it = next(i for i in card.items if i.key == "temper")
    for c in it.choices:
        c.recommended = True
    again = flow.item_question(it, flow.STEP_DECIDE)
    assert sum(o.recommended for o in again.options) == 1
    # 动作题一个推荐都没有
    ok_card, ok_facts = _card([ItemResult(spec=DELIVERY, status="received", value="12月20日")],
                              _facts(draft="ready", preview_ready=True, final_name="JX1_加工承揽合同"))
    for q in flow.questions(ok_card, ok_facts, {}):
        assert q.recommended is None


def test_files_only_get_a_question_when_they_can_be_excused():
    rows = [ItemResult(spec=DRAWING, status="missing")]
    card, facts = _card(rows)
    assert all(q.item_key != "drawing" for q in flow.questions(card, facts, {"each": True}))
    it = next(i for i in card.items if i.key == "drawing")
    it.excusable = True
    q = flow.item_question(it, flow.STEP_GAPS)
    assert q is not None and not q.other and [o.do for o in q.options] == [flow.DO_EXCUSE]


def test_actions_become_questions_in_order():
    rows = [ItemResult(spec=DELIVERY, status="received", value="12月20日")]
    card, facts = _card(rows, _facts())
    assert [q.step for q in flow.questions(card, facts, {})] == [flow.STEP_COMPLETE, flow.STEP_CONTRACT]
    card, facts = _card(rows, _facts(status="complete", draft="ready", preview_ready=True, final_name="JX1_加工承揽合同"))
    final = flow.questions(card, facts, {})
    assert [q.step for q in final] == [flow.STEP_FINAL]
    assert final[0].title == TX.FINAL_ASK.format(name="JX1_加工承揽合同")
    assert [o.do for o in final[0].options] == [flow.DO_FINAL, flow.DO_REFILL]
    card, facts = _card(rows, _facts(erp_usable=True), final=[{"id": 9}])
    assert [q.step for q in flow.questions(card, facts, {})] == [flow.STEP_ERP]
    card, facts = _card(rows, _facts(order_no="JX1", erp_usable=True), final=[{"id": 9}])
    assert flow.questions(card, facts, {}) == []


def test_front_puts_new_conflicts_first():
    card, facts = _card()
    qs = flow.questions(card, facts, {}, front={"address"})
    assert qs[0].item_key == "address"


def test_skip_bring_back_and_done():
    card, facts = _card()
    qs = flow.questions(card, facts, {})
    state = flow.skip({}, qs[0])
    v = flow.view(qs, state, in_flow=True)
    assert v.question is qs[1] and v.skipped == 1 and v.left == len(qs) - 1
    assert flow.view(qs, flow.bring_back(state), in_flow=True).question is qs[0]
    done = flow.mark_done({}, qs[0])
    assert all(q.qid != qs[0].qid for q in flow.questions(card, facts, done))
    assert not flow.view(qs, {}, in_flow=False).in_flow and flow.view(qs, {}, in_flow=False).question is None


def test_a_question_comes_back_when_its_material_changes():
    card, facts = _card()
    q = next(q for q in flow.questions(card, facts, {}) if q.item_key == "address")
    state = flow.skip({}, q)
    card2, _f = _card(_gaps_rows(address_said=("青岛市黄岛区", "济南市历下区", "烟台市芝罘区")))
    q2 = next(q for q in flow.questions(card2, facts, state) if q.item_key == "address")
    assert q2.qid != q.qid and q2 in flow.open_questions(flow.questions(card2, facts, state), state)
    assert flow.conflict_marks(card) != flow.conflict_marks(card2)
    assert {flow.mark_key(m) for m in flow.conflict_marks(card)} == {"temper", "address"}


# ======================================================================= 点了怎么写

def test_answer_plans_and_lines():
    card, facts = _card()
    qs = flow.questions(card, facts, {})
    temper = next(q for q in qs if q.item_key == "temper")
    pick = next(o for o in temper.options if o.value == "半钢")
    plan = flow.answer_plan(temper, pick.key)
    assert plan == {"do": flow.DO_VALUE, "key": "temper", "value": "半钢", "shown": "半钢"}
    assert flow.answer_line(temper, plan) == "钢化：半钢"
    assert flow.answer_plan(temper, flow.OTHER, "   ") is None
    other = flow.answer_plan(temper, flow.OTHER, " 钢化  均质 ")
    assert other["value"] == "钢化 均质" and other["shown"] == "钢化 均质"
    edge = next(q for q in qs if q.item_key == "edge")
    assert flow.answer_plan(edge, flow.OTHER, "倒棱")["value"] == "其他：倒棱"     # 清单上有「其他」那一项
    ask = qs[0]
    copy = flow.answer_plan(ask, "copy")
    assert copy == {"do": flow.DO_COPY, "shown": TX.COPY_ASK}
    assert flow.answer_line(ask, copy, "追问清单已复制") == "复制追问（追问清单已复制）"
    assert flow.answer_plan(ask, "nope") is None and flow.answer_plan(None, "copy") is None


def test_env_part_names_the_question_and_marks_the_recommendation():
    advice = advise.Advice(picks={"temper": {"pick": "半钢", "why": "", "quote": ""}})
    card = card_mod.build(_res(_gaps_rows()), _facts(), advice=advice)
    qs = flow.questions(card, _facts(), {}, front={"temper"})
    part = flow.env_part(flow.view(qs, {}, in_flow=True))
    assert part["title"] == TX.Q_CONFLICT.format(label="钢化") and "半钢（推荐）" in part["options"]
    assert part["options"][-1] == TX.OTHER_OPTION and part["left"] == len(qs)
    assert flow.env_part(flow.view(qs, {}, in_flow=False)) == {}
    from bll.agent import env as env_mod

    lines = env_mod.assist_lines({"flow": part})
    assert any("卡上眼下问他的" in x and "钢化" in x for x in lines)


# ======================================================================= 新冒出来的冲突（第 2 条）

def test_new_conflicts_reopen_once_and_old_format_counts_as_seen(monkeypatch, tmp_path):
    seen_file = tmp_path / "seen.json"
    monkeypatch.setattr(settings, "_seen_path", lambda: seen_file)
    marks = {"temper#a"}
    assert settings.should_auto_open(77, marks) and settings.new_conflicts(77, marks) == marks
    settings.mark_seen(77, marks)
    assert settings.seen_today(77) and not settings.should_auto_open(77, marks)
    assert settings.new_conflicts(77, marks | {"address#b"}) == {"address#b"}
    assert settings.should_auto_open(77, marks | {"address#b"}), "今天开过了、又冒出一个没见过的冲突：照样开"
    settings.mark_seen(77, {"address#b"})
    assert not settings.should_auto_open(77, marks | {"address#b"})
    # 老格式（只记了日子）：那一天的冲突当都见过，升级那天不多弹
    data = json.loads(seen_file.read_text(encoding="utf-8"))
    who = settings._who()                                                     # noqa: SLF001
    data[who]["78"] = settings._today()                                       # noqa: SLF001
    seen_file.write_text(json.dumps(data), encoding="utf-8")
    assert settings.seen_today(78) and settings.new_conflicts(78, {"x#1"}) == set()
    assert not settings.should_auto_open(78, {"x#1"})
    settings.mark_seen(78, {"x#1"})
    assert settings.new_conflicts(78, {"x#1", "y#2"}) == {"y#2"}


# ======================================================================= 任务、工作模式

def test_task_note_only_names_skipped_questions():
    from bll.agent import tasks

    task = tasks.make(5, tasks.ORDER_FLOW, title=flow.task_title(12), state={"order_id": 12})
    assert tasks.note(task) == ""
    task.state["skipped"] = {"gaps:x:1": "「联系人」填什么？"}
    text = tasks.note(task)
    assert "跳过的 1 题" in text and "「联系人」填什么？" in text
    assert not tasks.tasked(tasks.ORDER_FLOW), "不在第一轮里自动建：没有那一单就没有这件任务"


def test_order_flow_work_mode(monkeypatch):
    from bll.ai import work_modes

    assert work_modes.normalize_key("order_flow") == "order_flow"
    mode = next(m for m in work_modes.builtins() if m.key == work_modes.ORDER_FLOW)
    assert not mode.in_menu and mode.groups == ("orders",) and not mode.strong
    assert work_modes.ORDER_FLOW_FALLBACK in work_modes.prompt_block(mode, {})
    assert "照这一段" in work_modes.prompt_block(mode, {"order_flow": "照这一段"})
    monkeypatch.setattr(settings, "usable", lambda: True)
    assert work_modes.resolve(None, "order_flow").key == "order_flow"
    monkeypatch.setattr(settings, "usable", lambda: False)
    assert work_modes.resolve(None, "order_flow").key == "normal", "用不了订单助手的人照普通对话答"


def test_the_prompt_file_has_the_order_flow_section():
    from bll.ai.chat_service import split_prompt

    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    _head, _guides, modes = split_prompt(text)
    assert "订单助手：" in modes.get("order_flow", "")


# ======================================================================= 对话这一头

def _service(tmp_path):
    import bll.ai.chat_service as cs
    from bll.store import db

    db_path = str(tmp_path / "flow_chat.db")
    db.connect(db_path).close()
    return cs, cs.ChatService(db_path=db_path), db_path


def test_flow_lines_are_recorded_merged_and_folded_for_the_model(tmp_path, monkeypatch):
    from bll.ai.llm_client import ChatResult
    from bll.ai import work_modes

    cs, svc, _db = _service(tmp_path)
    monkeypatch.setattr(settings, "usable", lambda: True)
    sid = svc.create_session("冠鲁 · 歇甲庄", mode=work_modes.ORDER_FLOW)
    svc.start_task(sid, work_modes.ORDER_FLOW, title=flow.task_title(12), state={"order_id": 12})
    assert svc.order_flow_session(12) == (sid, {"order_id": 12})
    assert svc.order_flow_session(13) == (None, {})
    assert svc.flow_state(sid) == (12, {"order_id": 12})
    svc.save_flow_state(sid, {"skipped": {"q": "标题"}, "order_id": 99})
    assert svc.flow_state(sid) == (12, {"order_id": 12, "skipped": {"q": "标题"}}), "订单不许被改"
    assert svc.record_flow_line(sid, "钢化：半钢") == ""
    assert svc.record_flow_line(sid, "磨边：精磨四边") == ""
    hist = svc.load_history(sid)
    assert [t["role"] for t in hist] == ["user"]
    assert flow.split_lines(hist[0]["content"]) == ["订单助手：钢化：半钢", "订单助手：磨边：精磨四边"]
    seen: list = []

    def fake(messages, **kw):
        seen.append(messages)
        return ChatResult(content="好的。")

    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "交货日期是 12 月 20 日", lambda *_a: None)
    msgs = [m for m in seen[0] if m["role"] != "system"]
    assert [m["role"] for m in msgs] == ["user"], "点过的那几行并进人打的这一句：不出现两条 user 挨着"
    assert msgs[0]["content"].startswith("订单助手：钢化：半钢\n订单助手：磨边：精磨四边\n\n交货日期是")
    # 下一轮：库里是 [点过的那一条, 人打的那一句, 回答]，交给模型时照样并好
    assert svc.record_flow_line(sid, "信息收集完全") == ""
    svc.run_turn(sid, "好了吗", lambda *_a: None)
    msgs = [m for m in seen[1] if m["role"] != "system"]
    roles = [m["role"] for m in msgs]
    assert roles == ["user", "assistant", "user"]
    assert msgs[0]["content"].startswith("订单助手：钢化：半钢") and msgs[-1]["content"].startswith("订单助手：信息收集完全")
    # 订单助手那件任务：没跳过的题时任务那一段一个字不多发
    assert not any("【任务" in str(m.get("content")) for m in seen[0] if m["role"] == "system")


def test_fold_flow_lines_leaves_other_turns_alone():
    from bll.ai.chat_service import fold_flow_lines

    hist = [{"role": "user", "content": "你好"}, {"role": "assistant", "content": "在"},
            {"role": "user", "content": "订单助手：钢化：半钢"}, {"role": "assistant", "content": "好"},
            {"role": "user", "content": "订单助手：磨边：精磨四边"}]
    out, lead = fold_flow_lines(hist)
    assert out[:2] == hist[:2] and out[2] == hist[2] and out[3] == hist[3] and lead == "订单助手：磨边：精磨四边"
    assert fold_flow_lines([{"role": "user", "content": "x"}]) == ([{"role": "user", "content": "x"}], "")
