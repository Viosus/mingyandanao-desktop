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
    assert fmt == [ai_form._BASE_RULES[1].replace("**", "").rstrip("；"),
                   ai_form._BASE_RULES[4].replace("**", "").rstrip("；")]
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


def test_mock_mode_does_not_call_the_model():
    calls: list = []
    got = audit.run(LIVE, [], llm_cfg={"mock": True, "text": {"model": "m"}}, chat_fn=_fake({}, calls),
                    use_cache=False)
    assert not got.ok and "mock" in got.note and calls == []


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
