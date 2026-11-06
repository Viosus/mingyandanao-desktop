# -*- coding: utf-8 -*-
"""AI 规则并进规则库（2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免 ai 规则
没读全的问题」「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」；拍板：护栏留在程序里、
别的电脑上改过的自动交成待确认的提议、按标签挑且对上的一条不少）。

锁住的：
- 挑选：规则与知识页同一套键；规则**一条不裁**（预算再小也全带）、照文件顺序、通用在前；
  `forms` 版式只在填厂里那几种单据时带；必守的标题另记一份，填单据时在原文之后再点一次名；
- 权限：规矩（AI 规则）要「维护 AI 规则」，另外三类要「维护知识库」，一次动两类两项都要；
- （迁移那几条 2026-10-05 随旧规则迁移整条链删了，见文中「迁移」那一节的说明）；
- 本机一份快照都没有时，转格式那条路如实说一句；
- 对话里的 skill_* 工具读写规则库；随程序发的规则被改时另存一条同 slug 的；
- 界面：「AI 规矩」页签只列规则、「公司知识」页签不列规则；格式页「转换规则」2026-10-05 起开小窗
  （只列那一条转换会带的规则，细节在 `tests/test_format_rules_window.py`），不再跳过去；
- `forms` 版式 2026-10-05 起不管订货明细（用户拍板）。
库是临时 SQLite，身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.probes_pages import refresh_pages, refresh_skills  # noqa: E402


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "rules.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


def _rule(slug, title, *, layout="any", feature="format", priority=2, body="正文", **kw):
    return Page(slug=slug, title=title, body=body, feature=feature, layout=layout, kind="rule",
                priority=priority, status="confirmed", source="shipped", id=f"shipped:t/{slug}", **kw)


def _doc(slug, title, *, body="知识正文", feature="format", priority=2):
    return Page(slug=slug, title=title, body=body, feature=feature, kind="doc", priority=priority,
                status="confirmed", source="shipped", id=f"shipped:t/{slug}")


# ---------------------------------------------------------------- 挑选

def test_rules_are_never_cut_by_the_budget_and_keep_file_order() -> None:
    from bll.knowledge.assemble import HARD_MARK, RULES_HEAD_HARD, Context, assemble

    pages = [_rule("r-contract", "合同那条", layout="contract"),
             _rule("r-a", "通用一", layout="forms", body="甲" * 3000),
             _rule("r-b", "通用二", layout="forms", body="乙" * 3000),
             _rule("r-draw", "图纸那条", layout="drawing"),
             _doc("k-1", "一页很长的知识", body="丙" * 5000)]
    got = assemble(Context(feature="format", layout="contract", drawing=True), pages=pages,
                   cfg={"budget_chars": {"format": 100}})
    assert got.rules == ["shipped:t/r-a", "shipped:t/r-b", "shipped:t/r-contract", "shipped:t/r-draw"], \
        "通用在前、版式其次、图纸再次，同一档照文件顺序；预算再小一条不裁"
    # 随程序发的是程序规则（2026-10-12）：照旧一条不裁地带，抬头换成说清「本厂的规则压过通用写法」的那一份
    assert got.rules_text.startswith(RULES_HEAD_HARD)
    assert f"【通用一】{HARD_MARK}" in got.rules_text
    assert got.rules_text.index("【通用一】") < got.rules_text.index("【合同那条】")
    assert got.omitted == ["shipped:t/k-1"], "知识页照旧按预算裁"
    assert got.text.startswith(RULES_HEAD_HARD)


def test_without_program_rules_the_rules_head_is_unchanged() -> None:
    """没带程序规则的那一趟（对话、只有本厂规则的转换）抬头照旧，提示词逐字节不变。"""
    from dataclasses import replace

    from bll.knowledge.assemble import HARD_MARK, RULES_HEAD, Context, assemble

    mine = replace(_rule("r-db", "本厂那条", layout="contract"), source="db", id="rule:7")
    got = assemble(Context(feature="format", layout="contract"), pages=[mine])
    assert got.rules_text.startswith(RULES_HEAD) and HARD_MARK not in got.rules_text


def test_forms_rules_only_go_to_the_document_layouts() -> None:
    from bll.knowledge.assemble import Context, assemble

    pages = [_rule("r-forms", "填单据用的", layout="forms")]
    for layout in ("contract", "contract_flat", "order", "statement", "statement_plain"):
        assert assemble(Context(feature="format", layout=layout), pages=pages).rules, layout
    for ctx in (Context(feature="format", layout=""), Context(feature="format", layout="drawing", drawing=True),
                Context(feature="chat")):
        assert not assemble(ctx, pages=pages).rules, "整理成文 / 图纸单独整理 / 对话都不带填单据那几条"
    # 订货明细不带「各种单据」（2026-10-05 用户拍板：那几条讲的需方 / 项目名称 / 加工要求 / 提货方式明细表上没有）
    for ctx in (Context(feature="format", layout="detail"), Context(feature="format", layout="detail", drawing=True)):
        assert not assemble(ctx, pages=pages).rules, "订货明细不带「各种单据」那几条"


def test_pending_and_other_features_stay_out() -> None:
    from bll.knowledge.assemble import Context, assemble

    pending = _rule("r-p", "还没确认的")
    pending.status = "pending"
    chat = _rule("r-c", "对话用的", feature="chat")
    got = assemble(Context(feature="format", layout="contract"), pages=[pending, chat])
    assert got.rules == []
    assert assemble(Context(feature="chat"), pages=[pending, chat]).rules == ["shipped:t/r-c"]


def test_the_shipped_rules_cover_what_the_old_sections_did() -> None:
    """随包规则替了原先整节接的 common + 版式那一节：填合同 10 条、合同加图纸 15 条、整理成文 0 条。
    2026-11-05 规则归类：每家厂都一样的那几条从公司库挪进随包（加工要求通用写法、不写进单据的玻璃、玻璃肋、聊天里的单价、
    改过的单子），填合同多 5 条。同日用户「把所有适用于合同的规则都适用于大合同、订单、订货明细」：订单、订货明细
    也带合同那几条（填订单 15 条、订货明细 12 条：标题带「加工要求」「配置」的那三条在订货明细上没有交给它们的那一步），
    只有「合同上的加工要求在最右边一整栏」仍只管合同。"""
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.sources import load_shipped

    pages, problems = load_shipped()
    assert problems == []
    assert len(assemble(Context(feature="format", layout="contract"), pages=pages).rules) == 15
    assert len(assemble(Context(feature="format", layout="contract", drawing=True), pages=pages).rules) == 20
    assert assemble(Context(feature="format", layout=""), pages=pages).rules == []
    assert len(assemble(Context(feature="format", layout="order"), pages=pages).rules) == 15
    assert len(assemble(Context(feature="format", layout="detail"), pages=pages).rules) == 12
    contract_only = {p.slug for p in pages if p.layout == "contract"}
    assert contract_only == {"fmt-contract-requirements-column"}
    must = assemble(Context(feature="format", layout="order"), pages=pages).must_titles
    assert must == ["提货方式只在原文明确说了才回答", "合同抬头：表上印好的不抄"]


def test_the_form_prompt_names_the_must_rules_after_the_source(monkeypatch) -> None:
    from bll.formats import ai_form
    from bll.formats.content import Content

    seen = []

    def fake(prompt, **_kw):
        seen.append(prompt)
        return {}, ""

    monkeypatch.setattr(ai_form, "_ask", fake)
    ai_form.fill_doc_form(Content(path="a.txt", kind="text", fmt="text", text="需方：甲公司", ok=True), "contract")
    tail = seen[0].split("【原文结束】", 1)[1]
    assert "【提货方式只在原文明确说了才回答】" in tail, "必守的那条在原文之后再点一次名"
    # 2026-10-23 只用订单号：合同号那一格由程序填这一单的订单号、不问模型，这条必守规则只剩「表上印好的不抄」
    assert "【合同抬头：表上印好的不抄】" in tail, "合同抬头那条必守规则在原文之后再点一次名"
    assert "合同号原件没有就填 null" not in tail
    head = seen[0].split("【原文开始】", 1)[0]
    # 随程序发的是程序规则（2026-10-12）：列表上不摆，照旧发给模型，标「通用写法」、本厂的规则压过它
    assert "【需方和项目名称是两样东西，别混】（通用写法）" in head and "（必守）" in head
    assert "其次本厂的规则压过标了（通用写法）的" in head


def test_a_form_with_no_rules_at_all_says_so(monkeypatch) -> None:
    from bll.formats import ai_form
    from bll.formats.content import Content
    from bll.knowledge import sources

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: ({}, ""))
    out = ai_form.fill_doc_form(Content(path="a.txt", kind="text", fmt="text", text="x", ok=True), "order")
    assert any("规则库里没有适用于" in f for f in out.flags), out.flags


def test_the_chat_prompt_carries_chat_rules_not_format_rules(conn, as_user) -> None:
    from bll.ai.chat_service import build_system_prompt_ex
    from bll.rules import store                          # 2026-10-09 起规则在规则中心

    as_user(_who("kb.review", "rules.edit"))
    ok, _ = store.add_page(conn, Page(slug="chat-r", title="对话里先说结论", body="第一句就是结论",
                                      feature="chat", kind="rule", status="confirmed"))
    assert ok
    prompt, _fell, _asm = build_system_prompt_ex(conn, "intake", "normal")
    assert "【对话里先说结论】" in prompt
    assert "需方和项目名称是两样东西" not in prompt, "转格式的规则不进对话"


# ---------------------------------------------------------------- 权限按类型分

def test_rules_need_the_rules_cap_and_knowledge_needs_the_kb_cap(conn, as_user) -> None:
    """2026-10-09 起规则在规则中心、知识在 knowledge_pages，两个写入口各管各的权限；公司知识那一边存不进规则。"""
    from bll.knowledge import store as knowledge
    from bll.rules import store as rules

    as_user(_who("kb.review", "rules.edit", "kb.edit", membership="admin"))
    _ok, _ = rules.add_page(conn, Page(slug="r1", title="规则", body="b", kind="rule", status="confirmed"))
    _ok, _ = knowledge.add_page(conn, Page(slug="k1", title="知识", body="b", kind="doc", status="confirmed"))
    rid = f"rule:{rules.find_slot(conn, '', 'r1').id}"
    kid = conn.execute("SELECT id FROM knowledge_pages WHERE slug='k1'").fetchone()[0]

    as_user(_who("kb.edit"))
    assert "维护 AI 规则" in rules.set_status(conn, [rid], "hidden")
    assert knowledge.set_status(conn, [kid], "hidden").startswith("已关掉")
    assert "维护 AI 规则" in rules.delete_pages(conn, [rid])

    as_user(_who("rules.edit"))
    assert rules.set_status(conn, [rid], "hidden").startswith("已关掉")
    assert "维护知识库" in knowledge.set_status(conn, [kid], "pending")
    ok, said = rules.update_page(conn, rid, Page(slug="r1", title="规则改", body="b2", kind="rule"))
    assert ok, said
    ok, said = knowledge.update_page(conn, kid, Page(slug="k1", title="改成规则", body="b2", kind="rule"))
    assert not ok and "规则中心" in said, "公司知识那一边存不进规则"


def test_list_pages_splits_rules_from_knowledge(conn, as_user) -> None:
    from bll.knowledge import store as knowledge
    from bll.rules import store as rules

    as_user(_who(membership="admin"))
    rules.add_page(conn, Page(slug="r1", title="规则", body="b", kind="rule"))
    knowledge.add_page(conn, Page(slug="k1", title="知识", body="b", kind="case"))
    assert [p.slug for p in rules.list_pages(conn)[0]] == ["r1"]
    assert [p.slug for p in knowledge.list_pages(conn, rules=False)[0]] == ["k1"]
    assert knowledge.list_pages(conn, rules=True) == ([], ""), "规则不在 knowledge_pages 里列"


# ---------------------------------------------------------------- 迁移

# 原先这里有六条迁移用例（出厂原样的不交、改过的交成待确认、改名留底记标记、库出错什么都不改、公司库那一行
# 每人只迁一次、出厂指纹表）。2026-10-05 用户「旧规则迁移代码肯定是可以删了」（D14），`bll/knowledge/migrate_rules.py`
# 与指纹表整条链删了，用例随之删掉；删掉之后那几样不再长回来由 `tests/test_wave5_dead_code_gone.py` 钉着，
# 启动时那一步只剩刷快照由 `tests/test_knowledge_warm.py` 钉着。


# ---------------------------------------------------------------- 没有快照要说出来

def test_no_snapshot_on_this_machine_is_said_out_loud() -> None:
    from bll.knowledge.assemble import Context, assemble

    got = assemble(Context(feature="format", layout="contract"))
    assert got.rules, "随程序发的规则照常带"
    assert "还没有公司库里规则与知识的本机副本" in got.note


# ---------------------------------------------------------------- 对话里的规则工具

def test_skill_tools_read_and_write_the_rule_library(conn, as_user) -> None:
    import json

    from bll.ai import kb_tools

    as_user(_who())
    said = kb_tools.skill_propose(conn, {"title": "合同号别编", "body": "没有就填 null", "feature": "format",
                                         "layout": "contract", "severity": "must"})
    assert "待确认" in said
    row = conn.execute("SELECT v.feature, v.layout, v.priority, r.status FROM rules r"
                       " JOIN rule_versions v ON v.id = r.pending_version_id").fetchone()
    assert tuple(row) == ("format", "contract", 3, "pending")

    listed = json.loads(kb_tools.skill_list(conn, {"feature": "format"}))
    titles = [r["title"] for r in listed["rules"]]
    assert titles == ["合同号别编"], "随程序发的是程序规则（2026-10-12）：不在规则库的列表里，只列库里的"

    as_user(_who("rules.edit"))
    for call in (lambda: kb_tools.skill_update(conn, {"id": "shipped:rules/fmt-date-style", "body": "照原件抄日期"}),
                 lambda: kb_tools.skill_propose(conn, {"title": "日期照抄", "body": "照原件抄日期",
                                                       "rule_id": "shipped:rules/fmt-date-style"}),
                 lambda: kb_tools.skill_delete(conn, {"ids": ["shipped:rules/fmt-date-style"]})):
        said = call()
        assert "是程序规则" in said and "改不了" in said, said
    assert conn.execute("SELECT COUNT(*) FROM rules WHERE slug = 'fmt-date-style'").fetchone()[0] == 0, \
        "程序规则交不出改法：一行都没存"


def test_skill_tools_refuse_knowledge_pages(conn, as_user) -> None:
    from bll.ai import kb_tools
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="k1", title="知识", body="b", kind="doc"))
    kid = conn.execute("SELECT id FROM knowledge_pages WHERE slug='k1'").fetchone()[0]
    # 规则在规则中心：知识页的编号在那边对不上任何一条规则，一个字都不动
    said = kb_tools.skill_confirm(conn, {"ids": [kid]})
    assert said == f"没有编号为 {kid} 的规则，没动。", said
    assert kb_tools.skill_delete(conn, {"ids": [kid]}) == f"没有编号为 {kid} 的规则，没动。"
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 1


def test_kb_page_search_leaves_rules_to_skill_list(conn, as_user) -> None:
    import json

    from bll.ai import kb_tools
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="r1", title="规则甲", body="b", kind="rule"))
    store.add_page(conn, Page(slug="k1", title="知识甲", body="b", kind="case"))
    got = json.loads(kb_tools.kb_page_search(conn, {"keyword": "甲"}))
    assert [p["title"] for p in got["pages"]] == ["知识甲"]
    assert "规则请用 skill_propose" in kb_tools.kb_page_propose(conn, {"title": "t", "body": "b", "kind": "rule"})


# ---------------------------------------------------------------- 界面

def test_the_rules_tab_lists_only_rules_and_the_knowledge_tab_none(monkeypatch, tmp_path, as_user) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.dict_activity import DictActivity
    from bll.store import db

    from bll.rules import store as rules_store

    real_connect = db.connect
    path = tmp_path / "ui.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    as_user(_who(membership="admin"))
    c = real_connect(path)
    try:
        ok, said = rules_store.add_page(c, Page(slug="mine-f", title="本厂转格式那条", body="b", feature="format",
                                                kind="rule", status="confirmed"))
        assert ok, said
    finally:
        c.close()
    page = DictActivity()
    try:
        refresh_skills(page)
        refresh_pages(page)
        rules = page._rules.rows                                   # noqa: SLF001
        knowledge = page._pages.rows                               # noqa: SLF001
        assert [p.title for p in rules] == ["本厂转格式那条"], \
            "随程序发的是程序规则（2026-10-12）：「AI 规矩」页签不摆它们，只摆库里的"
        assert knowledge and all(p.kind != "rule" for p in knowledge)
        said = page.apply_params({"focus": "skills", "feature": "chat"})
        assert "AI 规矩" in said and page._rules.table.rowCount() == 0, "库里那一条是转格式的"  # noqa: SLF001
        said = page.apply_params({"focus": "skills", "feature": "format"})
        assert "转格式用的" in said and page._rules.table.rowCount() == len(rules)  # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_format_page_rules_button_opens_the_small_rules_window() -> None:
    """2026-10-05 起「转换规则」不再跳到知识库，开一扇只列这一条转换会带的规则的小窗
    （细节在 `tests/test_format_rules_window.py`）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    went = []
    page.navigate.connect(lambda key, params: went.append((key, params)))
    try:
        page._open_rules()                                         # noqa: SLF001
        assert went == []
        dlg = page.last_rules_window
        assert dlg is not None and dlg.panel is not None and dlg.panel.scope.feature == "format"
    finally:
        if getattr(page, "last_rules_window", None) is not None:
            page.last_rules_window.deleteLater()
        page.deleteLater()
