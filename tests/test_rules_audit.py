# -*- coding: utf-8 -*-
"""规则体检（`bll/rules/audit.py`，2026-10-09）：已生效对已生效、待确认对已生效、规则对护栏。

钉住的口径：
- 已生效的两条之间也查（原先 `conflicts.check` 只查待确认对已生效，生效之后谁都不再查）；
- 护栏只取自真发给模型的那几句（`ai_form._BASE_RULES` 里规则推不翻的两条 + 对话那三条），不另抄；
- 程序只核编号与种类：「与护栏相反」的另一边必须是护栏、规则之间的不许是它；对不上的丢掉并数出来；
- 收件规则不放进这一批；同一批问过一次就走缓存；mock 模式不打模型；
- 「不算冲突」要「审核确认」，按两边各自那一版的指纹记，不分先后。
"""

from __future__ import annotations

import json

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge.model import Page
from bll.rules import audit, store


def _rule(pid, title, body, *, status="confirmed", feature="format", layout="contract") -> Page:
    p = Page(slug=pid, title=title, body=body, kind="rule", feature=feature, layout=layout, status=status)
    p.id = pid
    return p


LIVE = [
    _rule("rule:1", "加工要求怎么排", "切割那一条只给车间看，不往合同上印。", layout="forms"),
    _rule("rule:2", "加工要求规则按此顺序", "1.切割，底单有要求则将底单中的要求写入。", layout="forms"),
    _rule("shipped:rules/fmt-x", "必须完整保留", "加工、包装要求必须完整保留，不得只提取其中部分内容。"),
]
PENDING = [_rule("ver:9", "默认精磨四边", "磨边，底单中如无特殊要求则默认精磨四边。", status="pending")]


class _Reply:
    def __init__(self, content):
        self.content = content
        self.stopped = False
        self.truncated = False


def _fake(payload, calls):
    def chat(messages, **kw):
        calls.append(messages[0]["content"])
        return _Reply(json.dumps(payload, ensure_ascii=False))
    return chat


def test_guardrails_come_from_what_the_model_really_receives():
    from bll.ai import chat_service
    from bll.formats import ai_form

    got = audit.guardrails()
    fmt = [g.text for g in got if g.feature == "format"]
    assert fmt[:2] == [ai_form._NULL_GUARD, ai_form._BASE_RULES[4].replace("**", "").rstrip("；")]
    # 第一条 = 第 2 条并上前言里那句例外（模型拿到的就是挨着的这两句）：规则写好的固定写法不算与它相反，
    # 要 AI 自己算 / 编的照样算（2026-10-16 真跑）。两处说的要是同一个意思：
    assert "原文里没有提供信息" in ai_form._BASE_RULES[1] and "原文里没有提供信息" in fmt[0]
    assert "绝不编、绝不算" in ai_form._BASE_RULES[1] and "绝不编、绝不算" in fmt[0]
    assert "原文没写也算提供了信息" in ai_form._RULES_PREAMBLE and "固定写法照规则填" in fmt[0]
    # 2026-10-12 起随程序发的是程序规则：本厂规则推得翻它们，推不翻的只有标了必守的那两条，也当护栏查
    hard = [g for g in got if g.code.startswith(audit.GUARD_PREFIX + "format-fmt-")]
    assert [g.code for g in hard] == [audit.GUARD_PREFIX + "format-fmt-delivery-mode",
                                      audit.GUARD_PREFIX + "format-fmt-contract-header"]
    assert fmt[2:] == [g.text for g in hard]
    assert hard[0].text.startswith("提货方式只在原文明确说了才回答：") and "**" not in hard[0].text
    # 2026-10-23 只用订单号：合同号那一格由程序填，这条必守只剩「表上印好的不抄」
    assert "表上印好的" in hard[1].text and "合同号" not in hard[1].text
    chat = [g.text for g in got if g.feature == "chat"]
    assert len(chat) == 3 and all(t in chat_service._HARD_RULES for t in chat)
    assert all(g.code.startswith(audit.GUARD_PREFIX) for g in got)


def test_the_prompt_lists_guards_live_and_pending_and_leaves_out_inbox_rules():
    inbox = _rule("rule:7", "收件：封胶不算缺", "收件规则\n封胶：不算缺", feature="inbox", layout="any")
    text, codes = audit.build_prompt(audit.ai_batch(LIVE + [inbox]), PENDING, audit.guardrails())
    assert "【程序护栏】" in text and "【已生效的规则】" in text and "【待确认的规则】" in text
    assert codes["E1"] == "rule:1" and codes["N1"] == "ver:9" and codes["G1"].startswith("guard:")
    assert "封胶" not in text, "收件规则不交给模型（程序另查）"


def test_parse_keeps_only_well_formed_findings():
    _text, codes = audit.build_prompt(LIVE, PENDING, audit.guardrails())
    titles = {p.id: p.title for p in LIVE + PENDING}
    obj = {"conflicts": [
        {"a": "E1", "b": "E2", "kind": "矛盾", "why": "E1 说切割不印，E2 把切割列为第 1 条"},
        {"a": "E2", "b": "E1", "kind": "矛盾", "why": "正反又报一次"},
        {"a": "G1", "b": "N1", "kind": "与护栏相反", "why": "护栏要求原文没有的留空，这一条要补默认值"},
        {"a": "E1", "b": "E3", "kind": "与护栏相反", "why": "规则之间写成了护栏那一种"},
        {"a": "N1", "b": "G1", "kind": "矛盾", "why": "护栏那一边写成了矛盾"},
        {"a": "E9", "b": "E1", "kind": "矛盾", "why": "编号是编的"},
        {"a": "E1", "b": "E1", "kind": "重复", "why": "自己对自己"},
        {"a": "E1", "b": "E3", "kind": "重复", "why": ""},
    ]}
    found, dropped = audit.parse(obj, codes, titles)
    assert [(f.a, f.b, f.kind) for f in found] == [
        ("rule:1", "rule:2", "矛盾"), ("ver:9", codes["G1"], "与护栏相反")]
    assert found[0].why == "「加工要求怎么排」说切割不印，「加工要求规则按此顺序」把切割列为第 1 条", "理由里的编号换成标题"
    assert dropped == 5


def test_run_uses_the_cache_the_second_time(monkeypatch):
    calls: list = []
    payload = {"conflicts": [{"a": "E1", "b": "E2", "kind": "矛盾", "why": "说法相反"}]}
    llm = {"text": {"base_url": "x", "model": "m", "api_key": "k"}}
    first = audit.run(LIVE, PENDING, llm_cfg=llm, chat_fn=_fake(payload, calls))
    assert first.ok and not first.cached and len(first.findings) == 1 and len(calls) == 1
    again = audit.run(LIVE, PENDING, llm_cfg=llm, chat_fn=_fake(payload, calls))
    assert again.ok and again.cached and len(calls) == 1, "同一批问过一次就不再花钱"
    changed = [LIVE[0], _rule("rule:2", LIVE[1].title, "改过的正文。", layout="forms"), LIVE[2]]
    audit.run(changed, PENDING, llm_cfg=llm, chat_fn=_fake(payload, calls))
    assert len(calls) == 2, "有一条变了就重问"
    assert audit.cached(LIVE, PENDING, llm_cfg=llm).ok


def test_quotes_are_kept_only_when_they_appear_word_for_word():
    """对照窗标亮的那一句（2026-10-12）：模型摘的要逐字在那一条正文里（中间的空白不算），对不上就清空、发现照留。"""
    _text, codes = audit.build_prompt(LIVE, PENDING, audit.guardrails())
    titles = {p.id: p.title for p in LIVE + PENDING}
    bodies = {p.id: p.body for p in LIVE + PENDING}
    bodies.update({g.code: g.text for g in audit.guardrails()})
    obj = {"conflicts": [
        {"a": "E1", "b": "E2", "kind": "矛盾", "why": "切割印不印说法相反",
         "a_text": "切割那一条只给车间看", "b_text": "1. 切割，底单有要求"},       # 后一句多了个空格：照样认
        {"a": "N1", "b": "E3", "kind": "重复", "why": "说的是同一件事",
         "a_text": "默认磨四边", "b_text": "完整"},                                # 前一句是改写的、后一句太短
        {"a": "N1", "b": "G1", "kind": "与护栏相反", "why": "要补默认值",
         "a_text": "默认精磨四边", "b_text": "不存在的护栏原文"},
    ]}
    found, dropped = audit.parse(obj, codes, titles, bodies)
    assert dropped == 0 and len(found) == 3
    assert (found[0].a_text, found[0].b_text) == ("切割那一条只给车间看", "1. 切割，底单有要求")
    assert (found[1].a_text, found[1].b_text) == ("", ""), "改写的、太短的都不留"
    assert (found[2].a_text, found[2].b_text) == ("默认精磨四边", "")
    # 护栏写在前面的那一种换位置时摘句跟着换
    flipped = {"conflicts": [{"a": "G1", "b": "N1", "kind": "与护栏相反", "why": "要补默认值",
                              "a_text": "不存在的护栏原文", "b_text": "默认精磨四边"}]}
    got, _ = audit.parse(flipped, codes, titles, bodies)
    assert got[0].a == "ver:9" and got[0].a_text == "默认精磨四边"
    # 老调用方没给正文：摘句一律清空
    old, _ = audit.parse(obj, codes, titles)
    assert all(not f.a_text and not f.b_text for f in old)


def test_quotes_survive_the_cache_and_the_version_bump_invalidates_old_entries(monkeypatch):
    calls: list = []
    payload = {"conflicts": [{"a": "E1", "b": "E2", "kind": "矛盾", "why": "说法相反",
                              "a_text": "只给车间看", "b_text": "底单有要求则将底单中的要求写入"}]}
    llm = {"text": {"base_url": "x", "model": "m", "api_key": "k"}}
    first = audit.run(LIVE, PENDING, llm_cfg=llm, chat_fn=_fake(payload, calls))
    again = audit.run(LIVE, PENDING, llm_cfg=llm, chat_fn=_fake(payload, calls))
    assert again.cached and again.findings[0].a_text == "只给车间看"
    assert again.findings[0].b_text == first.findings[0].b_text
    key = audit.fingerprint(LIVE, PENDING, audit.guardrails(), "m")
    monkeypatch.setattr(audit, "AUDIT_VERSION", audit.AUDIT_VERSION + 1)
    assert audit.fingerprint(LIVE, PENDING, audit.guardrails(), "m") != key, "问法换了版本，老缓存作废"


def test_mock_mode_does_not_call_the_model():
    calls: list = []
    got = audit.run(LIVE, [], llm_cfg={"mock": True, "text": {"model": "m"}}, chat_fn=_fake({}, calls),
                    use_cache=False)
    assert not got.ok and "演示模式" in got.note and calls == []
    assert "AI" not in got.note                              # 2026-10-15 起不拿 AI 当主语


def _who(*granted):
    return Identity("rev", "basic", "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "audit.db")
    yield c
    c.close()


def test_a_dismissal_needs_review_and_is_keyed_by_both_versions(conn, monkeypatch):
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else _who())
    ok, said = store.dismiss_pair(conn, "rule:2", "bbb", "rule:1", "aaa", "矛盾")
    assert not ok and "审核确认" in said
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else _who("kb.review"))
    assert store.dismiss_pair(conn, "rule:2", "bbb", "rule:1", "aaa", "矛盾", "AI 说的", updated_by="审")[0]
    keys, why = store.dismissed_keys(conn)
    assert not why
    assert store.pair_key("rule:1", "aaa", "rule:2", "bbb", "矛盾") in keys, "不分先后"
    assert store.pair_key("rule:1", "aaa", "rule:2", "ccc", "矛盾") not in keys, "一边改过就重开"
    assert store.dismiss_pair(conn, "rule:1", "aaa", "rule:2", "bbb", "矛盾")[1] == "这一对已经判过不算冲突。"
