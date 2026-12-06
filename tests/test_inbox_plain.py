# -*- coding: utf-8 -*-
"""收件核对的规矩用一句话写（2026-10-18 用户：「现在这个太难理解了，能否做成用户可以直接写自然语言进行维护」，
`bll/inbox/plain.py` + 对话工具 `bll/ai/inbox_tools.py`）。

钉住的：
- 模型只翻译，程序认：翻出来的东西拼成六行句式走同一个解析器，清单上没有的项、不许放宽的项、要带范围的图纸项、
  不认的选项一个都存不进去，原因点名；说不清就是「没听懂」+ 要问的一句；
- 七种改动各自走原来那条存的路：收件规则（审核人当场生效、别人待确认、同一条不再交）、只这一单、加项、停项、改级别、撤掉；
- 大白话（`explain`）读句式、不改句式：规则 / 检查项 / 停用 / 级别四种都有一句，读不出回空；
- 对话里：`inbox_rule_draft` 交回读到的那一句与草稿，`inbox_rule_save` 重新认一遍再存，认不出拦在确认卡之前；
- 页签与对话同一句话得出同一个结果（`from_args(to_args())` 往返逐字相同）。
库是临时 SQLite，零模型（翻译那一步钉成假模型）。
"""

from __future__ import annotations

import json

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.inbox import answers, custom_items, plain, policy, service
from bll.inbox.config import inbox_settings
from bll.knowledge.model import Page
from tests.inbox_builders import add_contract, add_file, add_material, add_order, legacy_checklist, new_db

_WHO = "张浩雨（czhy）"


@pytest.fixture(autouse=True)
def _old_checklist(monkeypatch):
    """照 2026-10-14 之前那份清单测（封胶这类加工选项必答），同别的收件规则用例。"""
    legacy_checklist(monkeypatch)


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


@pytest.fixture
def switch(monkeypatch):
    from bll import company

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(True)
    return use


@pytest.fixture
def as_user(monkeypatch):
    def use(username="czxx", membership="pro", granted=()):
        ident = Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
        monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")
        return ident
    return use


@pytest.fixture
def conn(tmp_path):
    c = new_db(tmp_path)
    yield c
    c.close()


def _seed(conn) -> int:
    """一张中空单：封胶、胶深、充气这类没收到。"""
    oid = add_order(conn, order_no="JX261018001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], project="某小区一期")
    return oid


def _pol(conn=None):
    if conn is not None:
        return policy.load(conn)
    s = inbox_settings(company=False)
    pol = policy.build([], settings=s)
    pol.settings = s
    return pol


def _fake_model(monkeypatch, raw):
    monkeypatch.setattr(plain, "_ask_model", lambda prompt, settings, **k: (raw, ""))


# ======================================================================= 大白话

def test_explain_speaks_plainly_for_each_kind() -> None:
    pol = _pol()
    s = pol.settings
    d = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["中空", "夹层中空"]}]},
                    pol, settings=s, switch=True)
    assert plain.explain(d.page, settings=s) == "加工是中空、夹层中空的单子，「封胶」没收到不算缺。"
    d = plain.build({"kind": "rule", "item": "seal_depth", "action": "没收齐不算缺", "customers": ["某某门窗"],
                     "conds": [{"item": "加工", "options": ["中空"]}]}, pol, settings=s, switch=True)
    assert d.readout == "某某门窗的单子，加工是中空时，「胶深（结构胶+铝隔条）」只收到一部分也不算缺（一点没收到照旧算缺）。"
    d = plain.build({"kind": "rule", "item": "客户开票信息", "action": "算缺"}, pol, settings=s, switch=True)
    assert d.ok and d.readout == "所有单子，「客户开票信息」一定要有，没收到算缺。"
    assert plain.explain(custom_items.StopItem(key="sealant", label="封胶")) == "清单上不再问「封胶」。"
    assert plain.explain(custom_items.LevelItem(key="gas", level="必答", label="充气")) == "「充气」定为必答。"
    item = custom_items.CustomItem(label="付款方式", kind="choice", options=("现金", "转账"), required=True,
                                   conds=(("process", ("中空",)),), hint="合同末尾写的付款方式")
    assert plain.explain(item, settings=s) == ("清单上多一项「付款方式」：单选（现金、转账），必答，加工是中空时才问；"
                                             "怎么认：合同末尾写的付款方式。")
    assert plain.explain(Page(slug="x", title="t", body="随便写的"), settings=s) == ""


def test_the_program_refuses_what_the_syntax_refuses() -> None:
    pol = _pol()
    s = pol.settings
    bad = plain.build({"kind": "rule", "item": "打胶", "action": "不算缺"}, pol, settings=s, switch=True)
    assert not bad.ok and bad.problems == ["清单上没有「打胶」这一项"]
    never = plain.build({"kind": "rule", "item": "尺寸", "action": "不算缺"}, pol, settings=s, switch=True)
    assert not never.ok and "不许放宽" in never.problems[0]
    drawing = plain.build({"kind": "rule", "item": "是否异形", "action": "不算缺"}, pol, settings=s, switch=True)
    assert not drawing.ok and "没写客户也没写条件" in drawing.problems[0]
    opt = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["三层"]}]},
                      pol, settings=s, switch=True)
    assert not opt.ok and "对不上问卷选项" in opt.problems[0]
    act = plain.build({"kind": "rule", "item": "封胶", "action": "随便"}, pol, settings=s, switch=True)
    assert not act.ok and act.problems[0].startswith("处理只认")
    off = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺"}, pol, settings=s, switch=False)
    assert not off.ok and off.problems == [policy.SWITCH_OFF_SAID]
    lvl = plain.build({"kind": "item_level", "item": "尺寸", "level": "可不填"}, pol, settings=s, switch=True)
    assert not lvl.ok and "不许改成可不填" in lvl.problems[0]
    unclear = plain.build({"kind": "unclear", "question": "你说的是哪一项？"}, pol, settings=s)
    assert not unclear.ok and unclear.question == "你说的是哪一项？" and unclear.lines() == ["你说的是哪一项？"]
    odd = plain.build({"kind": "whatever"}, pol, settings=s)
    assert odd.kind == plain.UNCLEAR and "认不出要做的是哪一种改动" in odd.problems[0]
    two = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺",
                       "conds": [{"item": "加工", "options": ["中空"]}, {"item": "加工", "options": ["夹层"]}]},
                      pol, settings=s, switch=True)
    assert not two.ok and "写了两次" in two.problems[0]


def test_synonyms_in_conditions_are_read_by_the_same_parser() -> None:
    pol = _pol()
    d = plain.build({"kind": "rule", "item": "sealant", "action": "不算缺", "conds": [{"item": "process", "options": ["中空玻璃"]}]},
                    pol, settings=pol.settings, switch=True)
    assert d.ok and d.conds == (("process", ("中空",)),)


def test_to_args_and_from_args_round_trip_for_every_kind() -> None:
    pol = _pol()
    s = pol.settings
    for raw in ({"kind": "rule", "item": "封胶", "action": "不算缺", "customers": ["某某门窗"],
                 "conds": [{"item": "加工", "options": ["中空"]}], "reason": "本厂一律黑胶"},
                {"kind": "item_add", "name": "付款方式", "type": "单选", "options": ["现金", "转账"], "required": False,
                 "when": {"item": "加工", "options": ["中空"]}, "hint": "合同末尾", "reason": "财务要"},
                {"kind": "item_stop", "item": "封胶", "reason": "不问打胶"},
                {"kind": "item_level", "item": "充气", "level": "必答"}):
        d = plain.build(raw, pol, settings=s, switch=True)
        assert d.ok, (raw, d.problems)
        again = plain.from_args(d.to_args(), pol, settings=s, switch=True)
        assert again.ok and again.readout == d.readout and again.to_args() == d.to_args()


def test_draft_asks_the_model_once_and_falls_back_plainly(monkeypatch) -> None:
    pol = _pol()
    seen = {}

    def fake(prompt, settings, **k):
        seen["prompt"] = prompt
        return {"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["中空"]}],
                "reason": "本厂一律黑胶"}, ""
    monkeypatch.setattr(plain, "_ask_model", fake)
    d = plain.draft("中空单不用追封胶，本厂一律黑胶", pol=pol, settings=pol.settings, switch=True)
    assert d.ok and d.readout == "加工是中空的单子，「封胶」没收到不算缺。" and d.reason == "本厂一律黑胶"
    assert "中空单不用追封胶" in seen["prompt"] and "sealant | 封胶" in seen["prompt"]
    monkeypatch.setattr(plain, "_ask_model", lambda *a, **k: (None, plain.NO_MODEL_SAID))
    off = plain.draft("随便", pol=pol, settings=pol.settings)
    assert not off.ok and off.problems == [plain.NO_MODEL_SAID]
    assert plain.draft("   ", pol=pol).problems == [plain.EMPTY_SAID]


def test_no_model_means_no_translation_not_a_guess(monkeypatch) -> None:
    """演示模式 / 没配模型：一个字不猜，照实说。"""
    monkeypatch.setattr("bll.knowledge.rule_keys.model_ready", lambda cfg=None: (False, "模型是演示模式"))
    got, why = plain._ask_model("x", {}, cfg={"mock": True})            # noqa: SLF001
    assert got is None and why.startswith(plain.NO_MODEL_SAID)


# ======================================================================= 存

def test_a_reviewer_saves_a_rule_that_takes_effect_at_once(conn, switch, as_user) -> None:
    as_user(granted=(caps.KB_REVIEW,))
    pol = _pol(conn)
    d = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["中空"]}],
                     "reason": "本厂一律黑胶"}, pol, settings=pol.settings, who=_WHO)
    ok, said = plain.commit(conn, d, who=_WHO)
    assert ok and "已确认 1 条" in said, said
    pol = policy.load(conn)
    assert [r.item for r in pol.rules] == ["sealant"] and not pol.pending
    assert pol.rules[0].reason.startswith("本厂一律黑胶")
    # 同一条再交：不再交，说出那一条
    again = plain.build(d.to_args(), pol, settings=pol.settings)
    assert not again.ok and "已经有了" in again.problems[0]


def test_without_review_right_the_rule_waits_for_confirmation(conn, switch, as_user) -> None:
    as_user(granted=())
    pol = _pol(conn)
    d = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺"}, pol, settings=pol.settings, who=_WHO)
    ok, said = plain.commit(conn, d, who=_WHO)
    assert ok and "待确认" in said and "已确认" not in said, said
    pol = policy.load(conn)
    assert not pol.rules and [r.item for r in pol.pending] == ["sealant"]


def test_a_rule_written_from_an_order_also_marks_that_order(conn, switch, as_user) -> None:
    as_user(granted=(caps.KB_REVIEW,))
    oid = _seed(conn)
    res = service.evaluate(conn, oid, rules=policy.load(conn))
    order = plain.order_ctx(res)
    assert order["order_no"] == "JX261018001" and order["customer"] and "加工" in order["class_values"]
    pol = policy.load(conn)
    d = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["中空"]}]},
                    pol, settings=pol.settings, order=order, who=_WHO)
    assert d.ok and d.trial[0] == "这一单套得上" and d.also_waive
    ok, said = plain.commit(conn, d, who=_WHO, order_id=oid)
    assert ok and "这一单已标「封胶」不算缺" in said, said
    assert answers.load(conn, oid)["sealant"]["mode"] == answers.WAIVE
    # 套不上的（别家客户）不标这一单
    pol = policy.load(conn)
    d2 = plain.build({"kind": "rule", "item": "seal_depth", "action": "不算缺", "customers": ["别家门窗"]},
                     pol, settings=pol.settings, order=order, who=_WHO)
    assert d2.ok and d2.trial[0].startswith("这一单套不上") and not d2.also_waive


def test_this_order_only_goes_through_waive(conn, switch, as_user) -> None:
    as_user(granted=())
    oid = _seed(conn)
    res = service.evaluate(conn, oid, rules=policy.load(conn))
    order = plain.order_ctx(res)
    pol = policy.load(conn)
    d = plain.build({"kind": "once", "item": "封胶", "reason": "客户说了口头确认"}, pol, settings=pol.settings, order=order)
    assert d.ok and d.readout == "这一单「封胶」没收到不算缺（只这一单）。"
    ok, said = plain.commit(conn, d, order_id=oid)
    assert ok and said == "已标「封胶」这一单不算缺"
    assert answers.load(conn, oid)["sealant"]["mode"] == answers.WAIVE
    # 判不得的项这一单也标不了；不在一单上说的「这一单」拦下
    never = plain.build({"kind": "once", "item": "尺寸"}, pol, settings=pol.settings, order=order)
    assert not never.ok and "不许放宽" in never.problems[0]
    nowhere = plain.build({"kind": "once", "item": "封胶"}, pol, settings=pol.settings)
    assert not nowhere.ok and nowhere.problems == ["「只这一单」要在一单的文件夹里说"]


def test_items_stops_levels_and_withdraw_go_through_the_item_store(conn, switch, as_user) -> None:
    as_user(granted=(caps.KB_REVIEW, caps.RULES_EDIT))
    pol = _pol(conn)
    s = pol.settings
    add = plain.build({"kind": "item_add", "name": "付款方式", "type": "单选", "options": ["现金", "转账"],
                       "hint": "合同末尾写的付款方式", "reason": "财务要"}, pol, settings=s)
    ok, said = plain.commit(conn, add)
    assert ok and "已确认 1 条" in said, said
    stop = plain.build({"kind": "item_stop", "item": "封胶", "reason": "不问打胶"}, _pol(conn), settings=s)
    ok, said = plain.commit(conn, stop)
    assert ok and "已确认 1 条" in said, said
    level = plain.build({"kind": "item_level", "item": "充气", "level": "必答"}, _pol(conn), settings=s)
    ok, said = plain.commit(conn, level)
    assert ok and "已确认 1 条" in said, said
    pol = policy.load(conn)
    assert [it.label for it in pol.layer.items] == ["付款方式"]
    assert [st.key for st in pol.layer.stops] == ["sealant"]
    assert [(lv.key, lv.level) for lv in pol.layer.levels] == [("gas", "必答")]
    assert plain.build({"kind": "item_stop", "item": "封胶"}, pol, settings=pol.settings).problems == ["「封胶」已经停用了"]
    # 撤掉停用那一条：清单上「封胶」回来
    stop_ref = f"rule:{pol.layer.stops[0].page_id}"
    wd = plain.build({"kind": "withdraw", "ref": stop_ref}, pol, settings=pol.settings)
    assert wd.ok and wd.readout == f"撤掉编号 {pol.layer.stops[0].page_id}：清单上不再问「封胶」。"
    ok, said = plain.commit(conn, wd)
    assert ok and said.startswith("已删掉 1 条"), said
    assert not policy.load(conn).layer.stops
    gone = plain.build({"kind": "withdraw", "ref": "rule:999"}, policy.load(conn))
    assert not gone.ok and "没有编号为「rule:999」" in gone.problems[0]


def test_withdraw_needs_the_edit_right(conn, switch, as_user) -> None:
    as_user(granted=())
    pol = _pol(conn)
    d = plain.build({"kind": "rule", "item": "封胶", "action": "不算缺"}, pol, settings=pol.settings)
    assert plain.commit(conn, d)[0]
    pol = policy.load(conn)
    wd = plain.build({"kind": "withdraw", "ref": f"rule:{pol.pending[0].page_id}"}, pol)
    ok, said = plain.commit(conn, wd)
    assert not ok and "没有「维护 AI 规则」权限" in said


# ======================================================================= 对话工具

def _ctx(conn):
    from bll.ai.tools import ToolContext

    return ToolContext(session_id=1, mode="normal", source_ref="session:1/turn:1")


def test_chat_draft_then_save_is_the_same_pipeline(conn, switch, as_user, monkeypatch) -> None:
    from bll.ai import inbox_tools
    from bll.ai.tools import TOOLS

    as_user(granted=(caps.KB_REVIEW,))
    oid = _seed(conn)
    _fake_model(monkeypatch, {"kind": "rule", "item": "封胶", "action": "不算缺",
                              "conds": [{"item": "加工", "options": ["中空"]}], "reason": ""})
    got = json.loads(inbox_tools.inbox_rule_draft(conn, {"text": "中空单不用追封胶", "order_no": "JX261018001"}, _ctx(conn)))
    assert got["读到的"] == "加工是中空的单子，「封胶」没收到不算缺。" and got["试跑"][0] == "这一单套得上"
    draft = got["草稿"]
    assert draft["kind"] == "rule" and draft["order_no"] == "JX261018001"
    assert TOOLS["inbox_rule_draft"].readonly and not TOOLS["inbox_rule_save"].readonly
    assert inbox_tools.precheck_inbox_rule_save(conn, draft) == ""
    brief = inbox_tools.brief_inbox_rule_save(conn, draft, None)
    assert brief.said == "加工是中空的单子，「封胶」没收到不算缺。" and brief.lines[0] == "这一单套得上", brief
    assert {r.name: r.value for r in brief.rows if r.value} == {"哪一单": "订单号「JX261018001」"}
    said = inbox_tools.inbox_rule_save(conn, draft, _ctx(conn))
    assert "已确认 1 条" in said and "这一单已标「封胶」不算缺" in said, said
    assert [r.item for r in policy.load(conn).rules] == ["sealant"]
    assert answers.load(conn, oid)["sealant"]["mode"] == answers.WAIVE
    # 第二次同样的草稿：卡片之前就拦下
    assert "已经有了" in inbox_tools.precheck_inbox_rule_save(conn, draft)
    assert inbox_tools.inbox_rule_save(conn, draft, _ctx(conn)).startswith("没存：")


def test_chat_draft_says_what_to_ask_and_what_cannot_be_stored(conn, switch, monkeypatch) -> None:
    from bll.ai import inbox_tools

    _fake_model(monkeypatch, {"kind": "unclear", "question": "你说的「打胶」是封胶还是胶深？"})
    got = json.loads(inbox_tools.inbox_rule_draft(conn, {"text": "打胶不用管"}, _ctx(conn)))
    assert got["要问用户的"] == "你说的「打胶」是封胶还是胶深？" and "草稿" not in got
    _fake_model(monkeypatch, {"kind": "rule", "item": "尺寸", "action": "不算缺"})
    got = json.loads(inbox_tools.inbox_rule_draft(conn, {"text": "尺寸不用追"}, _ctx(conn)))
    assert "不许放宽" in got["存不进去"][0] and "草稿" not in got
    assert inbox_tools.inbox_rule_draft(conn, {"text": ""}, _ctx(conn)).startswith("参数缺失")
    assert inbox_tools.inbox_rule_draft(conn, {"text": "x", "order_no": "JX0"}, _ctx(conn)) == "没有找到订单号「JX0」"
    why = inbox_tools.precheck_inbox_rule_save(conn, {"kind": "rule", "item": "尺寸", "action": "不算缺"})
    assert why.startswith("这一份存不了：") and "不许放宽" in why
    assert inbox_tools.brief_inbox_rule_save(conn, {"kind": "whatever"}, None).said == "存一条收件规矩（这一份没认出来）。"


def test_the_tools_are_registered_where_the_rules_are() -> None:
    from bll.ai import tools
    from ui.widgets.chat_bubbles import ToolStrip

    group = tools.TOOL_GROUPS["knowledge"][2]
    assert "inbox_rule_draft" in group and "inbox_rule_save" in group
    assert ToolStrip._NAME_ZH["inbox_rule_save"] and ToolStrip._NAME_ZH["inbox_rule_draft"]   # noqa: SLF001
    assert tools.TOOLS["inbox_rule_save"].precheck is not None and tools.TOOLS["inbox_rule_save"].brief is not None
