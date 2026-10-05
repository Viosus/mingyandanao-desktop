# -*- coding: utf-8 -*-
"""AI 规则并进规则库（2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免 ai 规则
没读全的问题」「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」；拍板：护栏留在程序里、
别的电脑上改过的自动交成待确认的提议、按标签挑且对上的一条不少）。

锁住的：
- 挑选：规则与知识页同一套键；规则**一条不裁**（预算再小也全带）、照文件顺序、通用在前；
  `forms` 版式只在填厂里那几种单据时带；必守的标题另记一份，填单据时在原文之后再点一次名；
- 权限：规矩（AI 规则）要「维护 AI 规则」，另外三类要「维护知识库」，一次动两类两项都要；
- 迁移：出厂原样的条目不交、改过的交成待确认、旧序号互指换成标题、整节写的节整节一条、
  交成了才改名留底并记标记、库出错什么都不改、第二次不重交；
- 本机一份快照都没有时，转格式那条路如实说一句；
- 对话里的 skill_* 工具读写规则库；随程序发的规则被改时另存一条同 slug 的；
- 界面：「AI 规矩」页签只列规则、「公司知识」页签不列规则；格式页「转换规则」跳过去并筛成转格式。
库是临时 SQLite，身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402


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
    from bll.knowledge.assemble import RULES_HEAD, Context, assemble

    pages = [_rule("r-contract", "合同那条", layout="contract"),
             _rule("r-a", "通用一", layout="forms", body="甲" * 3000),
             _rule("r-b", "通用二", layout="forms", body="乙" * 3000),
             _rule("r-draw", "图纸那条", layout="drawing"),
             _doc("k-1", "一页很长的知识", body="丙" * 5000)]
    got = assemble(Context(feature="format", layout="contract", drawing=True), pages=pages,
                   cfg={"budget_chars": {"format": 100}})
    assert got.rules == ["shipped:t/r-a", "shipped:t/r-b", "shipped:t/r-contract", "shipped:t/r-draw"], \
        "通用在前、版式其次、图纸再次，同一档照文件顺序；预算再小一条不裁"
    assert got.rules_text.startswith(RULES_HEAD)
    assert got.rules_text.index("【通用一】") < got.rules_text.index("【合同那条】")
    assert got.omitted == ["shipped:t/k-1"], "知识页照旧按预算裁"
    assert got.text.startswith(RULES_HEAD)


def test_forms_rules_only_go_to_the_document_layouts() -> None:
    from bll.knowledge.assemble import Context, assemble

    pages = [_rule("r-forms", "填单据用的", layout="forms")]
    for layout in ("contract", "contract_flat", "order", "statement", "statement_plain", "detail"):
        assert assemble(Context(feature="format", layout=layout), pages=pages).rules, layout
    for ctx in (Context(feature="format", layout=""), Context(feature="format", layout="drawing", drawing=True),
                Context(feature="chat")):
        assert not assemble(ctx, pages=pages).rules, "整理成文 / 图纸单独整理 / 对话都不带填单据那几条"


def test_pending_and_other_features_stay_out() -> None:
    from bll.knowledge.assemble import Context, assemble

    pending = _rule("r-p", "还没确认的")
    pending.status = "pending"
    chat = _rule("r-c", "对话用的", feature="chat")
    got = assemble(Context(feature="format", layout="contract"), pages=[pending, chat])
    assert got.rules == []
    assert assemble(Context(feature="chat"), pages=[pending, chat]).rules == ["shipped:t/r-c"]


def test_the_shipped_rules_cover_what_the_old_sections_did() -> None:
    """随包规则替了原先整节接的 common + 版式那一节：填合同 10 条、合同加图纸 15 条、整理成文 0 条。"""
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.sources import load_shipped

    pages, problems = load_shipped()
    assert problems == []
    assert len(assemble(Context(feature="format", layout="contract"), pages=pages).rules) == 10
    assert len(assemble(Context(feature="format", layout="contract", drawing=True), pages=pages).rules) == 15
    assert assemble(Context(feature="format", layout=""), pages=pages).rules == []
    must = assemble(Context(feature="format", layout="order"), pages=pages).must_titles
    assert must == ["提货方式只在原文明确说了才回答"]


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
    head = seen[0].split("【原文开始】", 1)[0]
    assert "【需方和项目名称是两样东西，别混】" in head and "（必守）" in head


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
    from bll.knowledge import store

    as_user(_who("kb.review", "rules.edit"))
    ok, _ = store.add_page(conn, Page(slug="chat-r", title="对话里先说结论", body="第一句就是结论",
                                      feature="chat", kind="rule", status="confirmed"))
    assert ok
    prompt, _fell, _asm = build_system_prompt_ex(conn, "intake", "normal")
    assert "【对话里先说结论】" in prompt
    assert "需方和项目名称是两样东西" not in prompt, "转格式的规则不进对话"


# ---------------------------------------------------------------- 权限按类型分

def test_rules_need_the_rules_cap_and_knowledge_needs_the_kb_cap(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who("kb.review", "rules.edit", "kb.edit", membership="admin"))
    _ok, _ = store.add_page(conn, Page(slug="r1", title="规则", body="b", kind="rule", status="confirmed"))
    _ok, _ = store.add_page(conn, Page(slug="k1", title="知识", body="b", kind="doc", status="confirmed"))
    rid = conn.execute("SELECT id FROM knowledge_pages WHERE slug='r1'").fetchone()[0]
    kid = conn.execute("SELECT id FROM knowledge_pages WHERE slug='k1'").fetchone()[0]

    as_user(_who("kb.edit"))
    assert "维护 AI 规则" in store.set_status(conn, [rid], "hidden")
    assert store.set_status(conn, [kid], "hidden").startswith("已关掉")
    assert "维护 AI 规则" in store.delete_pages(conn, [rid, kid]), "一次动两类，两项都要"

    as_user(_who("rules.edit"))
    assert store.set_status(conn, [rid], "hidden").startswith("已关掉")
    assert "维护知识库" in store.set_status(conn, [kid], "pending")
    ok, said = store.update_page(conn, rid, Page(slug="r1", title="规则改", body="b2", kind="rule"))
    assert ok, said
    ok, said = store.update_page(conn, rid, Page(slug="r1", title="改成知识", body="b2", kind="doc"))
    assert not ok and "维护知识库" in said, "把一条规则改成知识页，新旧两类的权限都要"


def test_list_pages_splits_rules_from_knowledge(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="r1", title="规则", body="b", kind="rule"))
    store.add_page(conn, Page(slug="k1", title="知识", body="b", kind="case"))
    assert [p.slug for p in store.list_pages(conn, rules=True)[0]] == ["r1"]
    assert [p.slug for p in store.list_pages(conn, rules=False)[0]] == ["k1"]


# ---------------------------------------------------------------- 迁移

_OLD = """# 单据格式细节

## common 每种单据都适用

一、需方和项目名称是两样东西，别混。

- `customer`（需方）= 下这一单的那家公司的全称，这一句是这台机器上改过的。

二、我们厂加的一条：日期照原件抄。

- 依据：样本 1 份。

## contract 加工承揽合同

五、加工要求照 common 第一条那样区分需方。

## order 订单

- 最右栏的备注照抄。
- 业务经理原件上有就抄。
"""


def test_the_plan_skips_shipped_entries_and_proposes_the_rest() -> None:
    from bll.knowledge.migrate_rules import entries_of, fingerprint, plan

    entries = entries_of(_OLD)
    assert [e.key for e in entries] == [("common", "一"), ("common", "二"), ("contract", "五"),
                                       ("order", "all")], "按序号切；按「- 」写的节整节一条"
    known = frozenset({fingerprint("order", entries[3].text)})     # order 那一节假装是出厂原样
    got = plan([("本机", _OLD)], known=known, existing=set())
    slugs = [p.slug for p in got.pages]
    assert got.unchanged == 1 and len(got.pages) == 3
    assert slugs[0] == "fmt-customer-vs-project", "旧模板里就有的那条，用随包规则的 slug（确认后盖住它）"
    assert all(p.kind == "rule" and p.status == "pending" and p.owner == "" for p in got.pages)
    assert got.pages[0].layout == "forms" and got.pages[2].layout == "contract"
    contract = got.pages[2]
    assert "第一条" not in contract.body and "「需方和项目名称是两样东西，别混」那条" in contract.body
    assert "换成了标题" in contract.source_ref


def test_a_dash_without_a_space_does_not_stay_in_the_title() -> None:
    """2026-10-01 张浩雨那台机器真迁出来一条标题「-加工要求规则按此顺序」：条目符号后面没空格。
    指纹不受影响（`normalize_text` 一个字没动，否则和出厂指纹表对不上）。"""
    from bll.knowledge.migrate_rules import _title_of, fingerprint

    assert _title_of("-加工要求规则按此顺序") == "加工要求规则按此顺序"
    assert _title_of("- 加工要求规则按此顺序") == "加工要求规则按此顺序"
    assert fingerprint("common", "-甲") != fingerprint("common", "甲")


def test_the_real_shipped_versions_are_known() -> None:
    """git 里随程序发过的每一版，逐条都在指纹表里（生成器 tools/make_legacy_rule_hashes.py）。"""
    from bll.knowledge.legacy_rule_hashes import SHIPPED

    assert len(SHIPPED) >= 20


def _patch_migration_dirs(monkeypatch, tmp_path):
    from bll.knowledge import migrate_rules

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg_dir)
    return cfg_dir


def test_run_proposes_renames_and_marks_then_does_nothing_twice(conn, as_user, monkeypatch, tmp_path) -> None:
    from bll.knowledge import migrate_rules

    as_user(_who())                                    # 没有任何维护权限：提议照样交得上
    cfg_dir = _patch_migration_dirs(monkeypatch, tmp_path)
    (cfg_dir / "prompt_doc_format.md").write_text(_OLD, encoding="utf-8")

    got = migrate_rules.run(conn, "sales")
    assert got.done and got.proposed == 4, got.said
    rows = conn.execute("SELECT status, kind, owner FROM knowledge_pages").fetchall()
    assert len(rows) == 4 and all(tuple(r) == ("pending", "rule", "") for r in rows)
    assert not (cfg_dir / "prompt_doc_format.md").exists()
    assert list(cfg_dir.glob("prompt_doc_format.md.migrated-*.bak")), "改名留底，不删"
    assert "sales" in (cfg_dir / migrate_rules.MARKER_NAME).read_text(encoding="utf-8")

    again = migrate_rules.run(conn, "sales")
    assert again.done and again.proposed == 0
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 4


def test_run_changes_nothing_when_the_database_fails(conn, as_user, monkeypatch, tmp_path) -> None:
    from bll.knowledge import migrate_rules, store

    as_user(_who())
    cfg_dir = _patch_migration_dirs(monkeypatch, tmp_path)
    (cfg_dir / "prompt_doc_format.md").write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(store, "_add_page", lambda *_a, **_k: (False, "没存进公司库。", True))

    got = migrate_rules.run(conn, "sales")
    assert not got.done and "没存进公司库" in got.said
    assert (cfg_dir / "prompt_doc_format.md").exists(), "库出错就什么都不改，下次再试"
    assert not (cfg_dir / migrate_rules.MARKER_NAME).exists()


def test_the_cloud_copy_is_migrated_once_per_person(conn, as_user, monkeypatch, tmp_path) -> None:
    from bll.knowledge import migrate_rules

    as_user(_who())
    cfg_dir = _patch_migration_dirs(monkeypatch, tmp_path)
    conn.execute("INSERT INTO doc_rules(owner, name, body, updated_at) VALUES(?,?,?,?)",
                 ("sales", "prompt_doc_format.md", _OLD, "2026-09-29 10:00:00"))
    conn.commit()
    assert migrate_rules.run(conn, "sales").proposed == 4
    assert migrate_rules.run(conn, "sales").proposed == 0, "公司库那一行不动，靠标记认迁过没有"
    assert migrate_rules.run(conn, "boss").proposed == 0, "别人没有那一行"
    assert "boss" in (cfg_dir / migrate_rules.MARKER_NAME).read_text(encoding="utf-8")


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
    row = conn.execute("SELECT kind, feature, layout, priority, status FROM knowledge_pages").fetchone()
    assert tuple(row) == ("rule", "format", "contract", 3, "pending")

    listed = json.loads(kb_tools.skill_list(conn, {"feature": "format"}))
    titles = [r["title"] for r in listed["rules"]]
    assert "合同号别编" in titles and "需方和项目名称是两样东西，别混" in titles, "随包的与库里的都在"

    as_user(_who("rules.edit"))
    said = kb_tools.skill_update(conn, {"id": "shipped:rules/fmt-date-style", "body": "照原件抄日期"})
    assert "待确认" in said
    got = conn.execute("SELECT slug, kind FROM knowledge_pages WHERE body = '照原件抄日期'").fetchone()
    assert tuple(got) == ("fmt-date-style", "rule"), "改随包的规则 = 另存一条同 slug 的（确认后盖住它）"


def test_skill_tools_refuse_knowledge_pages(conn, as_user) -> None:
    from bll.ai import kb_tools
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="k1", title="知识", body="b", kind="doc"))
    kid = conn.execute("SELECT id FROM knowledge_pages WHERE slug='k1'").fetchone()[0]
    assert "不是规则库里的规则" in kb_tools.skill_confirm(conn, {"ids": [kid]})
    assert "不是规则库里的规则" in kb_tools.skill_delete(conn, {"ids": [kid]})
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

    real_connect = db.connect
    path = tmp_path / "ui.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    as_user(_who(membership="admin"))
    page = DictActivity()
    try:
        page.refresh_skills()
        page.refresh_pages()
        rules = page._rules.rows                                   # noqa: SLF001
        knowledge = page._pages.rows                               # noqa: SLF001
        assert rules and all(p.kind == "rule" for p in rules)
        assert knowledge and all(p.kind != "rule" for p in knowledge)
        said = page.apply_params({"focus": "skills", "feature": "chat"})
        assert "AI 规矩" in said and page._rules.table.rowCount() == 0, "随包规则都是转格式的"  # noqa: SLF001
        said = page.apply_params({"focus": "skills", "feature": "format"})
        assert "转格式用的" in said and page._rules.table.rowCount() == len(rules)  # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_format_page_rules_button_goes_to_the_rules_tab() -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    went = []
    page.navigate.connect(lambda key, params: went.append((key, params)))
    try:
        page._open_rules()                                         # noqa: SLF001
        assert went == [("dict", {"focus": "skills", "feature": "format"})]
    finally:
        page.deleteLater()
