# -*- coding: utf-8 -*-
"""对话里的规则助手（`bll/rules/assistant.py` + `kb_tools.skill_check` / `skill_propose`，2026-10-09 规则中心第 ⑧ 件）。

钉住的口径：
- `source_text`（写规则的人的原话）只收**这段对话里用户真说过的**那一句：空白、全角半角归一之后逐字找得到才存，
  模型改写过的、别的会话里说的一律存空，并在结果里照实说一句；
- `skill_check` 只读：和已有的、等审的规则、程序护栏一起体检一份草稿，**不写体检缓存**；改的是哪一条时它自己那几行不拿来比；
  像「原件没写就补默认值」的附上程序执行的规则那份类型目录；带了程序参数的当场校验，对不上不去体检；
- `skill_propose` 交程序执行的规则：参数过程序校验、正文由程序按参数写；给随程序发的那一条交改法落在它那个位置上；
- 确认卡上看得见改的是哪一条、它现在的正文、程序执行的规则写成的那一句、用在哪（范围变了写「改成」）
  （`kb_tools.brief_skill_propose`，2026-12-06 之前是 `chat_service._rule_arg_note`）；
- 一整轮：用户在对话里说一句，模型没查就交被拦回去，查过同一份再交，确认卡弹出来，点了才存，原话存下来。
2026-10-10 真 qwen 四个场景各 3 遍之后补的（每一条都对着一次实测里的错）：
- 原话分几句、用「／」接起来交的，每一句都找得到才存；
- 没用 skill_check 查过同一份草稿的，在弹确认卡之前拦回去（改过一个字就要再查）；
- 改已有那一条、没给「用在哪」的照那一条原来的，不缺省成对话；
- 程序执行的规则只管加工要求里的工序，名字是金额、数量、日期这类格子的不收；
- 和护栏相反时，交回程序在钱、提货方式、交期上本来就怎么做（模型曾照护栏推出「程序会把金额算出来填上」）。
库是临时 SQLite，模型全是假的。
"""

from __future__ import annotations

import json

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge.model import Page
from bll.rules import assistant, audit
from bll.rules import store as rules_store

GRIND = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
SAID = "以后原件里没写磨边的，就默认按 精磨四边 来"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    c = db.connect(tmp_path / "assistant.db")
    yield c
    c.close()


def _turns(conn, session_id: int, *texts: str) -> None:
    for t in texts:
        conn.execute("INSERT INTO chat_turns(session_id, role, content) VALUES(?, 'user', ?)", (session_id, t))
    conn.execute("INSERT INTO chat_turns(session_id, role, content) VALUES(?, 'assistant', ?)",
                 (session_id, "好的，我问清楚再记。"))
    conn.commit()


class _Reply:
    def __init__(self, content):
        self.content, self.stopped, self.truncated = content, False, False


_REAL = {"text": {"model": "qwen3.8-max", "api_key": "x", "base_url": "https://example"}}


# ---------------------------------------------------------------- 原话

def test_the_original_words_must_be_what_the_user_said_in_this_chat(conn) -> None:
    _turns(conn, 7, "帮我记一条规则", SAID)
    _turns(conn, 8, "别的会话里说的：交期一律写 12 天")
    assert assistant.said_by_user(conn, 7, SAID) == SAID
    assert assistant.said_by_user(conn, 7, "以后原件里没写磨边的，就默认按　精磨四边　来") != "", "全角空格、空白不算改写"
    assert assistant.said_by_user(conn, 7, "原件没写磨边就补精磨四边") == "", "模型改写过的不收"
    assert assistant.said_by_user(conn, 7, "交期一律写 12 天") == "", "别的会话里说的不收"
    assert assistant.said_by_user(conn, 0, SAID) == ""


def test_words_said_in_several_messages_can_be_joined(conn) -> None:
    """真 qwen 实测（2026-10-10）：用户分两句说的，模型交「第一句／第二句」，原先整段找不到、原话存空。"""
    _turns(conn, 7, "记一条规则：不得改写。", "就是原件上写的东西不要改写。")
    joined = "记一条规则：不得改写。／就是原件上写的东西不要改写。"
    assert assistant.said_by_user(conn, 7, joined) == joined
    assert assistant.said_by_user(conn, 7, "不得改写。 / 就是原件上写的东西不要改写。") != ""
    assert assistant.said_by_user(conn, 7, "就是原件上写的东西不要改写。（范围：合同里的加工要求那一栏）") == "", \
        "模型自己加的括号不收"
    assert assistant.said_by_user(conn, 7, "不得改写。／合同里的加工要求那一栏") == "", "有一句不是他说的就不收"


# ---------------------------------------------------------------- 查草稿

def test_a_default_value_draft_gets_the_program_catalog_and_no_cache_is_written(conn) -> None:
    seen: list = []

    def fake(messages, **_kw):
        seen.append(messages[0]["content"])
        return _Reply(json.dumps({"conflicts": []}))

    before = audit.cache_path()
    before_text = before.read_text(encoding="utf-8") if before is not None and before.is_file() else None
    got = assistant.check(conn, {"title": "默认精磨四边", "body": "磨边，底单中如无特殊要求则默认精磨四边。",
                                 "feature": "format", "layout": "contract"}, "zhy", llm_cfg=_REAL, chat_fn=fake)
    assert "像是程序执行的那一类" in got and "when_missing" in json.dumps(got["程序执行的规则能做的"], ensure_ascii=False)
    assert got["和它有关的"] == "没有矛盾、重复或与护栏相反的"
    assert seen and "默认精磨四边" in seen[0], "草稿交给了体检"
    after = audit.cache_path()
    after_text = after.read_text(encoding="utf-8") if after is not None and after.is_file() else None
    assert after_text == before_text, "查草稿不写体检缓存"


def test_findings_about_the_draft_name_the_other_rule_and_the_guard(conn) -> None:
    _ok, _s, ref = rules_store.propose(conn, Page(slug="", title="切割印不印", body="切割不印进合同。",
                                                 kind="rule", feature="format", layout="forms"))
    rid = rules_store.get_version(conn, int(ref[4:])).rule_id
    with_review = Identity("rev", "admin", "cloud", "jxqc")
    real = caps._identity                                                           # noqa: SLF001
    caps._identity = lambda ident_=None: with_review                                # noqa: SLF001
    try:
        rules_store.confirm(conn, [ref])
    finally:
        caps._identity = real                                                       # noqa: SLF001
    def fake(messages, **_kw):
        text = messages[0]["content"]
        codes = {line.split("]")[0].lstrip("["): line for line in text.splitlines() if line.startswith("[")}
        draft = next(c for c, line in codes.items() if c.startswith("N") and "【加工要求顺序】" in line)
        live = next(c for c, line in codes.items() if c.startswith("E") and "【切割印不印】" in line)
        return _Reply(json.dumps({"conflicts": [
            {"a": draft, "b": live, "kind": "矛盾", "why": "一条说切割不印，一条说切割写第一条"},
            {"a": draft, "b": "G1", "kind": "与护栏相反", "why": "要补原文没有的东西"}]}, ensure_ascii=False))

    got = assistant.check(conn, {"title": "加工要求顺序", "body": "加工要求切割写第一条。", "feature": "format",
                                 "layout": "forms"}, "zhy", llm_cfg=_REAL, chat_fn=fake)
    hits = got["和它有关的"]
    assert any(h.get("另一条") == "切割印不印" and h["编号"] == f"rule:{rid}" and h["种类"] == "矛盾" for h in hits), hits
    assert any(str(h.get("另一边", "")).startswith("程序护栏：") and h["种类"] == "与护栏相反" for h in hits), hits
    assert got["程序本来就怎么做"] == assistant.PROGRAM_FACTS, "和护栏相反时把程序实际怎么做交给它，别让它照护栏去推"
    # 2026-10-12 起原件给了单价、没写金额的由程序算（用户「给了价格就自动计算」）：交给模型的实情跟着改，
    # 别让它对用户说「程序不补」这句已经不成立的话
    money = assistant.PROGRAM_FACTS["合同、订单、订货明细每一行的面积与金额"]
    assert "程序按面积×单价算" in money and "模型自己不算" in money and "不拿面积×单价去补" not in money
    assert "改不了也关不掉" in assistant.PROGRAM_FACTS["程序规则（通用写法）"]

    # 改的就是那一条：它现在生效的那一版也放进同一次体检，草稿与它之间那一对不算
    asked: list = []
    base = rules_store.page_of(conn, f"rule:{rid}")

    def fake_amend(messages, **_kw):
        text = messages[0]["content"]
        asked.append(text)
        codes = {line.split("]")[0].lstrip("["): line for line in text.splitlines() if line.startswith("[")}
        draft = next(c for c in codes if c.startswith("N"))
        orig = next(c for c, line in codes.items() if c.startswith("E") and "【切割印不印】" in line)
        return _Reply(json.dumps({"conflicts": [
            {"a": draft, "b": orig, "kind": "矛盾", "why": "改法和原来那一版说法相反"}]}, ensure_ascii=False))

    got = assistant.check(conn, {"title": "切割印不印", "body": "切割也印进合同。", "feature": "format", "layout": "forms"},
                          "zhy", base=base, llm_cfg=_REAL, chat_fn=fake_amend)
    assert asked and "切割不印进合同" in asked[0], "原来那一版也交给体检"
    assert got["和它有关的"] == "没有矛盾、重复或与护栏相反的", "草稿和它自己原来那一版不算冲突"
    assert "原来那一条就有的" not in got
    assert "用在哪改了" not in got
    moved = assistant.check(conn, {"title": "切割印不印", "body": "切割也印进合同。", "feature": "format", "layout": "any"},
                            "zhy", base=base, llm_cfg=_REAL, chat_fn=lambda *_a, **_k: _Reply('{"conflicts": []}'))
    assert "原来是「转格式 · 各种单据」" in moved["用在哪改了"], "草稿改了范围要在查草稿时摆出来（真 qwen 顺手改过一次）"


def test_a_finding_carries_the_draft_sentence_it_is_about(conn) -> None:
    """体检每一对只报一条、理由可能说偏（2026-10-16 真跑：真毛病是「〈原片品牌〉原片」，理由却说成质量要求那一行，
    规则助手照理由删错了）：把体检摘的、程序核过的那一句原样交给规则助手。摘得不对的那一句不交。"""
    body = "切割：只写原片品牌，如「〈原片品牌〉原片」。\n质量要求：一律写「成品质量符合国标。」"

    def reply_with(a_text: str):
        def fake(messages, **_kw):
            text = messages[0]["content"]
            draft = next(line.split("]")[0].lstrip("[") for line in text.splitlines()
                         if line.startswith("[N") and "【加工要求顺序】" in line)
            return _Reply(json.dumps({"conflicts": [
                {"a": draft, "b": "G1", "kind": "与护栏相反", "why": "原件没写品牌时要编一个",
                 "a_text": a_text, "b_text": "绝不编"}]}, ensure_ascii=False))
        return fake

    args = {"title": "加工要求顺序", "body": body, "feature": "format", "layout": "forms"}
    hit = assistant.check(conn, args, "zhy", llm_cfg=_REAL, chat_fn=reply_with("如「〈原片品牌〉原片」"))["和它有关的"][0]
    assert hit["种类"] == "与护栏相反" and hit["草稿里打架的那一句"] == "如「〈原片品牌〉原片」", hit
    hit = assistant.check(conn, args, "zhy", llm_cfg=_REAL, chat_fn=reply_with("草稿里没有的一句话"))["和它有关的"][0]
    assert "草稿里打架的那一句" not in hit, "摘的不在草稿里（程序核不上清空了）就不交"


def test_conflicts_the_amended_rule_already_had_are_set_apart(conn) -> None:
    """真 qwen 实测（2026-10-10）：只改 rule:2 切割那一句的改法带着整条正文，rule:2 原来就和随包两条打架，
    每查一次都再报一遍，模型为它们反复改草稿查了 4 遍、近 7 分钟。原来那一版也有的冲突单列出来，并说明不是这次改出来的。"""
    real = caps._identity                                                           # noqa: SLF001
    caps._identity = lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc")   # noqa: SLF001
    try:
        refs = []
        for title, body in (("加工要求顺序", "1.切割写进合同。2.磨边照底单。"), ("切割印不印", "切割不印进合同。"),
                            ("膜面写法", "膜面写在室外看第二面。")):
            _ok, _s, ref = rules_store.propose(conn, Page(slug="", title=title, body=body, kind="rule",
                                                          feature="format", layout="forms"))
            rules_store.confirm(conn, [ref])
            refs.append(rules_store.get_version(conn, int(ref[4:])).rule_id)
    finally:
        caps._identity = real                                                       # noqa: SLF001
    base = rules_store.page_of(conn, f"rule:{refs[0]}")

    def fake(messages, **_kw):
        text = messages[0]["content"]
        codes = {line.split("]")[0].lstrip("["): line for line in text.splitlines() if line.startswith("[")}
        draft = next(c for c in codes if c.startswith("N"))
        orig = next(c for c, line in codes.items() if c.startswith("E") and "【加工要求顺序】" in line)
        cut = next(c for c, line in codes.items() if c.startswith("E") and "【切割印不印】" in line)
        film = next(c for c, line in codes.items() if c.startswith("E") and "【膜面写法】" in line)
        return _Reply(json.dumps({"conflicts": [
            {"a": orig, "b": cut, "kind": "矛盾", "why": "原来那一版就说切割写进合同"},
            {"a": draft, "b": cut, "kind": "矛盾", "why": "改法里切割还写进合同"},
            {"a": draft, "b": film, "kind": "矛盾", "why": "改法新加的膜面写法不一样"},
            {"a": draft, "b": orig, "kind": "重复", "why": "说的是同一件事"}]}, ensure_ascii=False))

    got = assistant.check(conn, {"title": "加工要求顺序", "body": "1.切割写进合同。2.磨边照底单。3.膜面写室内。",
                                 "feature": "format", "layout": "forms"}, "zhy", base=base, llm_cfg=_REAL, chat_fn=fake)
    assert [h["另一条"] for h in got["和它有关的"]] == ["膜面写法"], got
    assert [h["另一条"] for h in got["原来那一条就有的"]] == ["切割印不印"], got
    assert "不是这一次改出来的" in got["原来那一条就有的·说明"]


def test_bad_program_params_are_said_and_nothing_is_asked(conn) -> None:
    got = assistant.check(conn, {"title": "x", "body": "", "enforce": "program", "type": "when_missing",
                                 "params": {"name": "磨边"}}, "zhy", llm_cfg=_REAL,
                          chat_fn=lambda *_a, **_k: pytest.fail("参数对不上不该去体检"))
    assert got["程序规则的参数对不上"] and "程序执行的规则能做的" in got


def test_a_program_rule_only_names_a_process_in_the_requirements() -> None:
    """真 qwen 实测（2026-10-10）：「原件没写金额就算出来填」被拒之后，模型退而交了一条工序名叫「金额」的程序规则
    ——照它执行就是往加工要求里补一行「金额：」。"""
    from bll.rules import program

    for name in ("金额", "单价", "合计面积", "交期", "需方"):
        bad = program.validate("when_missing", {**GRIND, "name": name, "mode": "ask_empty", "value": ""})
        assert any("不是加工要求里的一项工序" in b for b in bad), (name, bad)
    assert program.validate("when_missing", GRIND) == []
    assert "金额" in assistant.catalog()["只管什么"]


# ---------------------------------------------------------------- 交规则

def test_skill_propose_stores_a_program_rule_with_the_users_words(conn) -> None:
    from bll.ai import kb_tools
    from bll.ai.tools import ToolContext

    _turns(conn, 7, "帮我记一条规则", SAID)
    ctx = ToolContext(session_id=7, mode="normal", source_ref="session:7/turn:2")
    said = kb_tools.skill_propose(conn, {"title": "默认精磨四边", "body": "随便", "feature": "format",
                                         "layout": "contract", "enforce": "program", "type": "when_missing",
                                         "params": GRIND, "source_text": SAID}, ctx)
    assert "待确认" in said and "原话" not in said, said
    rule = rules_store.load_rules(conn)[0]
    v = rule.pending
    assert (v.enforce, v.type_code, v.params, v.source_text) == ("program", "when_missing", GRIND, SAID)
    from bll.rules import program

    assert (v.title, v.body) == program.render("when_missing", GRIND), "正文由程序按参数写，不收模型写的那一段"

    said = kb_tools.skill_propose(conn, {"title": "合同号别编", "body": "没有就空着", "feature": "format",
                                         "source_text": "合同号没有就别编"}, ctx)
    assert said.endswith("原话没在这段对话里找到，没存原话。"), said
    assert rules_store.load_rules(conn)[-1].pending.source_text == ""
    bad = kb_tools.skill_propose(conn, {"title": "x", "body": "y", "enforce": "program", "params": {"name": "磨边"}}, ctx)
    assert bad.startswith("程序规则的参数不对"), bad


def test_a_non_chat_rule_from_chat_is_always_all_stages(conn) -> None:
    """真模型实测（2026-10-09）：模型给一条转格式的程序规则填了 stage=format。装配按阶段挑时转格式那一趟没有阶段，
    这一条就一次都用不上、而且一句话都不说。阶段只对用在对话里的规则有意义：写入口把别的一律收成全阶段。"""
    from bll.ai import kb_tools
    from bll.knowledge.assemble import Context, assemble

    kb_tools.skill_propose(conn, {"title": "t", "body": "b", "feature": "format", "layout": "contract",
                                  "stage": "format", "enforce": "program", "type": "when_missing", "params": GRIND})
    kb_tools.skill_propose(conn, {"title": "对话先说结论", "body": "第一句就是结论", "feature": "chat", "stage": "quote"})
    rows = {r.pending.feature: r.pending.stage for r in rules_store.load_rules(conn)}
    assert rows == {"format": "global", "chat": "quote"}
    ref = f"ver:{rules_store.load_rules(conn)[0].pending.id}"
    real = caps._identity                                                           # noqa: SLF001
    caps._identity = lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc")   # noqa: SLF001
    try:
        rules_store.confirm(conn, [ref])
    finally:
        caps._identity = real                                                       # noqa: SLF001
    got = assemble(Context(feature="format", layout="contract", owner="zhy"), conn=conn)
    assert [t for _ref, t, _p in got.program_rules] == ["when_missing"], "转格式那一趟用得上它"


def test_skill_propose_on_a_shipped_rule_is_refused(conn) -> None:
    """随程序发的那几条 2026-10-12 起是程序规则：交不出改法，回给模型的话教它另提一条本厂规则（只给模型看）。"""
    from bll.ai import kb_tools

    said = kb_tools.skill_propose(conn, {"title": "日期写法", "body": "日期照原件抄。", "feature": "format",
                                         "layout": "forms", "rule_id": "shipped:rules/fmt-date-style"})
    assert "是程序规则" in said and "新提一条本厂规则" in said, said
    assert rules_store.find_slot(conn, "", "fmt-date-style") is None


def test_skill_propose_on_an_existing_rule_keeps_its_scope_unless_told(conn) -> None:
    """改已有那一条、模型没给「用在哪」：原先缺省成「对话 · 各种单据」，一份只想改正文的提议把合同规则挪进了对话。"""
    from bll.ai import kb_tools

    _ok, _s, ref = rules_store.propose(conn, Page(slug="", title="合同号照抄", body="合同号逐字照抄。", kind="rule",
                                                 feature="format", layout="contract"))
    rid = rules_store.get_version(conn, int(ref[4:])).rule_id
    real = caps._identity                                                           # noqa: SLF001
    caps._identity = lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc")   # noqa: SLF001
    try:
        rules_store.confirm(conn, [ref])
    finally:
        caps._identity = real                                                       # noqa: SLF001
    said = kb_tools.skill_propose(conn, {"rule_id": f"rule:{rid}", "title": "合同号照抄", "body": "合同号逐字照抄，不编。"})
    assert "待确认" in said or "改法" in said, said
    v = rules_store.get_rule(conn, rid).pending
    assert (v.feature, v.layout, v.body) == ("format", "contract", "合同号逐字照抄，不编。")
    kb_tools.skill_propose(conn, {"rule_id": f"rule:{rid}", "title": "合同号照抄", "body": "合同号逐字照抄。",
                                  "layout": "forms"})
    assert rules_store.get_rule(conn, rid).pending.layout == "forms", "明说了才改"
    assert assistant.with_base_scope({"layout": ""}, None) == {"layout": ""}


def test_scope_written_as_the_labels_skill_list_shows_is_taken(conn) -> None:
    """真 qwen 实测（2026-10-10）：skill_list 交给模型看的「用在哪」是中文（转格式、各种单据），模型照抄回来交，
    确认卡点了之后写入口才拒收「适用只能是 any/chat/format…」，又查又交了一遍。中文叫法换回代码；换不回的在查草稿时就说。"""
    from bll.ai import kb_tools
    from bll.ai.tools import ToolContext

    said = kb_tools.skill_propose(conn, {"title": "合同号照抄", "body": "合同号逐字照抄。", "feature": "转格式",
                                         "layout": "加工承揽合同", "stage": "全阶段"})
    assert "待确认" in said, said
    v = rules_store.load_rules(conn)[0].pending
    assert (v.feature, v.layout) == ("format", "contract")
    assert assistant.draft_key({"title": "t", "body": "b", "feature": "转格式"}) == \
        assistant.draft_key({"title": "t", "body": "b", "feature": "format"}), "两种写法是同一份草稿"
    ctx = ToolContext(session_id=7, mode="normal", source_ref="")
    got = json.loads(kb_tools.skill_check(conn, {"title": "t", "body": "b", "feature": "整理页"}, ctx))
    assert got["用在哪对不上"] and not ctx.checked, "写入口会拒收的范围在查草稿时就说，也不算查过"


def test_the_draft_key_is_what_will_become_the_rule() -> None:
    a = {"title": "合同号照抄", "body": "合同号逐字照抄。", "feature": "format", "layout": "contract"}
    key = assistant.draft_key(a)
    assert assistant.draft_key({**a, "body": "合同号　逐字照抄。", "stage": "quote", "source_text": "x"}) == key, \
        "空白、阶段、原话不算改了草稿"
    assert assistant.draft_key({**a, "body": "合同号逐字照抄，不编。"}) != key
    assert assistant.draft_key({**a, "layout": "any"}) != key
    assert assistant.draft_key({**a, "rule_id": "5"}) == assistant.draft_key({**a, "rule_id": "rule:5"})
    prog = {"enforce": "program", "type": "when_missing", "params": GRIND, "feature": "format", "layout": "contract"}
    assert assistant.draft_key({**prog, "title": "随便", "body": "随便"}) == assistant.draft_key(prog), \
        "程序执行的看参数，标题正文由程序写"
    assert assistant.draft_key({**prog, "params": {**GRIND, "value": "粗磨"}}) != assistant.draft_key(prog)


def test_skill_check_is_read_only_and_reports_json(conn, monkeypatch) -> None:
    from bll.ai import kb_tools
    from bll.ai.tools import ToolContext

    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"体检": "假的"})
    ctx = ToolContext(session_id=7, mode="normal", source_ref="")
    got = json.loads(kb_tools.skill_check(conn, {"title": "t", "body": "b"}, ctx))
    assert got == {"体检": "假的"}
    assert ctx.checked == {assistant.draft_key({"title": "t", "body": "b"})}, "查过的那一份记下来"
    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"程序规则的参数对不上": ["x"]})
    kb_tools.skill_check(conn, {"title": "t2", "body": "b2"}, ctx)
    assert len(ctx.checked) == 1, "参数没过校验的不算查过"
    assert kb_tools.skill_check(conn, {"title": "t", "body": "b", "rule_id": "rule:99"}) == "没有编号为 rule:99 的规则。"
    assert rules_store.load_rules(conn) == []
    from bll.ai import tools

    spec = tools.TOOLS["skill_check"]
    assert spec.readonly and "skill_check" in tools.TOOL_GROUPS["knowledge"][2]


# ---------------------------------------------------------------- 确认卡与一整轮

def test_one_turn_from_the_users_words_to_a_stored_program_rule(tmp_path, monkeypatch) -> None:
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    db_path = str(tmp_path / "turn.db")
    db.connect(db_path).close()
    svc = cs.ChatService(db_path=db_path)
    sid = svc.create_session("规则")
    args = {"title": "默认精磨四边", "body": "x", "feature": "format", "layout": "contract", "enforce": "program",
            "type": "when_missing", "params": GRIND, "source_text": SAID}
    checked_args = {k: v for k, v in args.items() if k != "source_text"}

    def call(cid, name, a):
        return ChatResult(tool_calls=[ToolCall(call_id=cid, name=name, arguments=json.dumps(a, ensure_ascii=False))],
                          finish_reason="tool_calls")

    # 先没查就交（被拦回去）→ 查同一份 → 再交（新提一条：2026-11-05 起直接交、不弹卡）→ 收笔
    replies = [call("c1", "skill_propose", args), call("c2", "skill_check", checked_args),
               call("c3", "skill_propose", args), ChatResult(content="交上去了，等审核。")]
    told: list = []                      # 每次问模型时消息里那几条工具结果（回给模型的那一份）

    def fake_chat(messages, **kw):
        told[:] = [str(m.get("content") or "") for m in messages if m.get("role") == "tool"] + told
        return replies.pop(0)

    monkeypatch.setattr(cs, "chat", fake_chat)
    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"体检": "假的", "和它有关的": "没有"})
    events: list = []
    state = svc.run_turn(sid, SAID, lambda kind, payload: events.append((kind, payload)))
    first = next(p for k, p in events if k == "tool_result" and p.get("name") == "skill_propose")
    # 上屏的那一句只说没查过、没有交；「先用 skill_check 查一遍」只回给模型（2026-12-06）
    assert first == {"name": "skill_propose", "result": "这一条规矩还没查过和别的规矩有没有矛盾、重复，没有交。",
                     "cancelled": True}, first
    assert any("还没用 skill_check 查过" in t for t in told), "回给模型的那一份照旧说要先查"
    assert state is None and not any(k == "confirm_required" for k, _p in events)
    conn = db.connect(db_path)
    try:
        v = rules_store.load_rules(conn)[0].pending
    finally:
        conn.close()
    assert (v.enforce, v.source_text) == ("program", SAID)


def test_the_card_names_the_rule_being_changed(tmp_path, monkeypatch) -> None:
    from bll.ai import kb_tools
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    c = db.connect(str(tmp_path / "card.db"))
    try:
        _ok, _s, ref = rules_store.propose(c, Page(slug="", title="合同号照抄", body="合同号逐字照抄。\n不要自己编。",
                                                   kind="rule", feature="format"))
        rid = rules_store.get_version(c, int(ref[4:])).rule_id

        def rows_of(brief) -> dict:
            return {r.name: r.value for r in brief.rows if r.value}

        brief = kb_tools.brief_skill_propose(c, {"rule_id": f"rule:{rid}", "title": "t", "body": "b"}, None)
        assert (brief.title, brief.said) == ("给规矩交改法", f"给规矩「合同号照抄」（编号 {rid}）交一份改法。"), brief
        assert rows_of(brief)["现在的正文"] == "合同号逐字照抄。\n不要自己编。" and rows_of(brief)["用在哪"] == "转格式"
        assert f"rule:{rid}" not in brief.said, "内部的编号写法不上屏"
        moved = kb_tools.brief_skill_propose(c, {"rule_id": f"rule:{rid}", "title": "t", "body": "b",
                                                 "layout": "contract"}, None)
        assert rows_of(moved)["用在哪"] == f"转格式，改成 {assistant.scope_zh('format', 'contract')}", moved
        new = kb_tools.brief_skill_propose(c, {"title": "t", "body": "b"}, None)
        assert (new.title, new.said) == ("提议一条规矩", "提议一条规矩「t」，用在对话。"), new
        assert rows_of(new)["用在哪"] == "对话", "新提一条没说用在哪的，卡上照实写缺省"
        now = kb_tools.brief_skill_propose(c, {"title": "t", "body": "b", "mine": True, "confirm_now": True}, None)
        assert (now.title, now.said) == ("记一条自己的规矩", "记一条自己的规矩「t」，用在对话，交完当场生效。"), now
        # 没有「审核确认」的人带着 confirm_now 交公司的规矩：做不成当场确认，那半句不说
        plain = kb_tools.brief_skill_propose(c, {"title": "t", "body": "b", "confirm_now": True}, None)
        assert plain.said == "提议一条规矩「t」，用在对话。", plain
        bad = kb_tools.brief_skill_propose(c, {"enforce": "program", "params": {"name": "磨边"}}, None)
        assert rows_of(bad)["程序会写成"].startswith("参数不对，存不进去"), bad
        gone = kb_tools.brief_skill_propose(c, {"rule_id": "rule:9999", "title": "t", "body": "b"}, None)
        assert gone.said == "给规矩（编号 9999，没查到）交一份改法。", gone
        # 改已有那一条（skill_update）：哪一条、改哪几样、它现在的正文
        edit = kb_tools.brief_skill_update(c, {"id": f"rule:{rid}", "body": "合同号照抄。", "severity": "must"}, None)
        assert edit.said == f"改规矩「合同号照抄」（编号 {rid}）的正文、级别。", edit
        assert rows_of(edit)["现在的正文"] == "合同号逐字照抄。\n不要自己编。" and rows_of(edit)["级别"] == "必守"
    finally:
        c.close()
