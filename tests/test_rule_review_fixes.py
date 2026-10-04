# -*- coding: utf-8 -*-
"""规则库「确认与二选一」那一批的复核修补（2026-10-04，复核后成立的发现逐条修，每条一个修之前红的用例）。

锁住的（`bll/knowledge/store.py` / `versions.py` / `conflicts.py` / `migrate_rules.py`）：
- **落回基名**：二选一「留第二台那条、关掉已确认的 #8」之后，留下的那条落回随包 slug S（S 上那一行已关掉的换位到
  S-2）——原先停在 S-2，之后删掉 / 改 / 退回那一行已关掉的，随包原条和留下的那条一起生效，程序查不出来；
- **关掉按随包那一组认**：老客户端留下的残局（S-2 已确认、S 上一行已关掉）里关掉 / 退回 / 改 / 删 S-2，随包原条
  重新生效，不再整组一条不剩；两条都已确认时关掉 #8，只剩另一条在生效（不让随包原条跟着回来）；
- **留随程序发的那条**：不要的那条刚被别人确认了也不许把随包那条连带关掉；
- **留自己的个人规则**：只对他自己关掉随包那条，别的人照旧用它；
- **改文件里那一条**：同一个位置上已经有一行库里的就不另存 -2（页签与对话同一道）；
- **版本判据不看版式**的那一处收窄：一条只管合同、一条只管订单的同名规则不认作两个版本；标题那一支有正反用例；
- 程序查出「随包原条还在生效、它的改法 S-2 也已确认」那一对；
- **驳回过的不看「指着哪一条」**：别的电脑上被指的那一条标题不一样，原文逐字相同的同一条不再交上来；
- **跨进程一把锁**：两份程序同时启动，同一份旧规则只交一遍；
- `resolve_conflict` 那几支原先没有用例走到的说法（复核行覆盖报的）。
库是临时 SQLite、随包规则是真文件（`config/prompt_knowledge_rules.md`），身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge import conflicts, store, versions
from bll.knowledge.model import Page

ROOT = Path(__file__).resolve().parents[1]

S = "fmt-product-config-full-name"
T = "玻璃配置写全称，不照抄简写"
SHIPPED_ID = f"shipped:rules/{S}"


def _who(*granted, membership="basic", username="czzhy"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "review_fixes.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")
    return use


def _add(conn, slug, title, body, *, status="pending", source_ref="", owner="", layout="forms", feature="format"):
    page = Page(slug=slug, title=title, body=body, feature=feature, layout=layout, kind="rule",
                status="pending", owner=owner, source="db", source_ref=source_ref)
    ok, said = store.add_page(conn, page, updated_by="张浩雨（czzhy）")
    assert ok, said
    if status != "pending":
        conn.execute("UPDATE knowledge_pages SET status = ? WHERE id = ?", (status, page.db_id))
        conn.commit()
    return page.db_id


def _row(conn, pid):
    got = conn.execute("SELECT * FROM knowledge_pages WHERE id = ?", (pid,)).fetchone()
    return store.row_to_page(got) if got is not None else None


def _shipped():
    from bll.knowledge.sources import load_shipped

    pages, _ = load_shipped()
    return next(p for p in pages if p.slug == S)


def _live(conn, root=S, owner="") -> list[str]:
    """填单据时真会发给模型的那几条里，属于这一组（slug 为 root 或 root-数字）的 id。"""
    from bll.knowledge import sources

    shipped, _problems = sources.load_shipped()
    db_pages, _why = store.load_for_prompt(conn, owner)
    merged = sources.merge(shipped, db_pages)
    return sorted(p.id for p in merged if p.slug == root or p.slug.startswith(root + "-"))


def _program_pairs(conn, owner="czzhy") -> set:
    got = conflicts.gather_all(conn, owner)
    return {frozenset((c.new_id, c.old_id)) for c in conflicts.program_conflicts(got)}


def _residue(conn) -> tuple[int, int]:
    """老客户端（0.11 / 0.12）二选一「留第二台那条、关掉已确认的 #8」留下的样子：#8 已关掉、原地占着 S，
    第二台那条已确认、停在 S-2（它们没有换位那一步）。"""
    first = _add(conn, S, T, "补 mm、钢写成钢化。", status="hidden")
    second = _add(conn, S, T, "照原件原样抄，不补 mm。", status="confirmed")
    assert (_row(conn, first).slug, _row(conn, second).slug) == (S, f"{S}-2")
    assert _live(conn) == [f"db:{second}"]
    return first, second


# ======================================================================= 落回基名（二选一，评审「二选一后 slug 改回基名」）

@pytest.mark.parametrize("cleanup", ["pending", "edit", "delete"])
def test_keeping_the_second_over_a_confirmed_first_lands_it_on_the_shipped_slug(conn, as_user, cleanup):
    """审计 s2b 那条路（也是审计建议的审核顺序「先确认 #8，再审第二台交上来的」）：#8 已确认、第二台那条 S-2
    待确认，二选一留第二台那条。原先它停在 S-2、#8 已关掉原地占着 S——之后有人把那一行已关掉的删掉 / 改一个字 /
    退回待确认，随包原条就和留下的那条一起发给模型，程序与 AI 都查不出来。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    store.set_status(conn, [first], "confirmed")
    second = _add(conn, S, T, "照原件原样抄，不补 mm。")
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), updated_by="李群（czlq）")
    assert ok and f"它接替了随程序发的「{T}」" in said, said
    assert (_row(conn, second).slug, _row(conn, second).status) == (S, "confirmed"), "留下的那条落回 S"
    assert (_row(conn, first).slug, _row(conn, first).status) == (f"{S}-2", "hidden"), "关掉的那一行换到 S-2"
    assert _live(conn) == [f"db:{second}"]

    if cleanup == "delete":
        assert store.delete_pages(conn, [first], updated_by="李群（czlq）").startswith("已删除 1 页")
    elif cleanup == "edit":
        page = _row(conn, first)
        page.body += "（补一句）"
        assert store.update_page(conn, first, page, updated_by="李群（czlq）")[0]
    else:
        store.set_status(conn, [first], "pending", updated_by="李群（czlq）")
    assert _live(conn) == [f"db:{second}"], "清理那一行已关掉的之后，随包原条不会和留下的那条一起生效"


def test_keeping_the_second_without_confirming_it_brings_the_shipped_rule_back(conn, as_user):
    """`confirm_keep=False`（留下的那条还和第三条有冲突）：#8 关掉、留下的那条照旧待确认——原先这期间整组一条都不生效
    （#8 那一行已关掉的压着随包原条），现在留下的那条落回 S（待确认的不盖），随包原条接着生效、话里说清。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    store.set_status(conn, [first], "confirmed")
    second = _add(conn, S, T, "照原件原样抄，不补 mm。")
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), confirm_keep=False)
    assert ok and f"随程序发的「{T}」重新生效" in said, said
    assert (_row(conn, second).slug, _row(conn, second).status) == (S, "pending")
    assert _live(conn) == [SHIPPED_ID]


def test_confirming_an_edit_swaps_it_past_a_switched_off_row_on_the_shipped_slug(conn, as_user):
    """先对 #8 点「连随程序发的一起关」（S 上留下一行已关掉的），再确认第二台那条 S-2：原先确认闸也只在 S 空着时改名，
    它停在 S-2，之后清理那一行已关掉的，随包原条照样复活。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    store.set_status(conn, [first], "confirmed")
    store.set_status(conn, [first], "hidden", with_shipped=True)
    second = _add(conn, S, T, "照原件原样抄，不补 mm。")
    said = store.set_status(conn, [second], "confirmed")
    assert said.startswith("已确认 1 页") and f"接替了随程序发的「{T}」" in said, said
    assert _row(conn, second).slug == S and _row(conn, first).slug == f"{S}-2"
    assert store.delete_pages(conn, [first]).startswith("已删除 1 页")
    assert _live(conn) == [f"db:{second}"]


# ======================================================================= 老客户端留下的残局：关掉 / 退回 / 改 / 删 S-2

@pytest.mark.parametrize("how", ["hide", "pending", "edit", "delete"])
def test_dropping_the_kept_suffixed_edit_brings_the_shipped_rule_back(conn, as_user, how):
    """残局里对留下的那条 S-2 做什么都不许让这一条规矩整条从提示词里消失（原先五种做法 live 都是 []，
    关掉那一句也一个字不提随包那条：关掉那道闸按 slug 精确认随包标题，S-2 查不到）。"""
    as_user(_who("kb.review", "rules.edit"))
    _first, second = _residue(conn)
    if how == "hide":
        said = store.set_status(conn, [second], "hidden", updated_by="李群（czlq）")
        assert f"（编号 {second}）退回了待确认，随程序发的「{T}」重新生效" in said, said
    elif how == "pending":
        said = store.set_status(conn, [second], "pending")
        assert f"随程序发的「{T}」重新生效" in said, said
    elif how == "edit":
        page = _row(conn, second)
        page.body += "（补一句）"
        assert store.update_page(conn, second, page)[0]
    else:
        said = store.delete_pages(conn, [second])
        assert f"随程序发的「{T}」重新生效" in said, said
    assert _live(conn) == [SHIPPED_ID]


def test_switching_off_with_the_shipped_rule_on_a_suffixed_edit_really_closes_it(conn, as_user):
    """S 上没有任何一行时「连随程序发的一起关」S-2：原先只把 S-2 改成已关掉（它在 S-2 上什么都盖不住）还说
    「随程序发的也跟着关掉了」——现在挪进 S、关着，随包那条真的关掉了。"""
    as_user(_who("kb.review", "rules.edit"))
    edit = _add(conn, f"{S}-2", T, "照原件原样抄。", status="confirmed")
    said = store.set_status(conn, [edit], "hidden", with_shipped=True)
    assert f"随程序发的「{T}」也跟着关掉了（能恢复）" in said, said
    assert (_row(conn, edit).slug, _row(conn, edit).status) == (S, "hidden") and _live(conn) == []


def test_switching_off_the_first_of_two_confirmed_versions_keeps_only_the_other(conn, as_user):
    """审计 s2c：老客户端两条都确认过。对 #8 点「关掉选中」，原先缺省「退回随程序发的」把 #8 改回待确认，随包原条
    和 S-2 一起生效、程序只标 #8 对 S-2。现在照关 #8、另一条落回 S 接着生效，随包原条不回来。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。", status="confirmed")
    second = _add(conn, S, T, "照原件原样抄，不补 mm。", status="confirmed")
    said = store.set_status(conn, [first], "hidden", updated_by="李群（czlq）")
    assert said.startswith("已关掉 1 页") and f"另一个版本「{T}」（编号 {second}）接着生效" in said, said
    assert _live(conn) == [f"db:{second}"]
    assert (_row(conn, second).slug, _row(conn, first).status) == (S, "hidden")


def test_the_program_marks_a_confirmed_suffixed_edit_next_to_the_live_original(conn, as_user):
    """残局里删掉 S 上那一行已关掉的（老客户端上删的，新版的删除会自己落回 S）：随包原条和 S-2 一起生效。原先程序不标
    （随包原条不算版本）、AI 不查（已生效对已生效）——现在程序标出这一对，二选一留 S-2 它落回 S。"""
    as_user(_who("kb.review", "rules.edit"))
    first, second = _residue(conn)
    conn.execute("DELETE FROM knowledge_pages WHERE id = ?", (first,))     # 老客户端那一笔删除
    conn.commit()
    assert _live(conn) == sorted([SHIPPED_ID, f"db:{second}"])
    pairs = _program_pairs(conn)
    assert frozenset((f"db:{second}", SHIPPED_ID)) in pairs, pairs
    ok, said = store.resolve_conflict(conn, _row(conn, second), _shipped())
    assert ok and f"随程序发的「{T}」被它盖住了" in said, said
    assert _row(conn, second).slug == S and _live(conn) == [f"db:{second}"]
    assert frozenset((f"db:{second}", SHIPPED_ID)) not in _program_pairs(conn)


# ======================================================================= 二选一「留随程序发的那条」

def test_keeping_the_shipped_rule_over_an_edit_someone_just_confirmed_keeps_it_live(conn, as_user):
    """页签上那一份还是待确认的 #8，这期间别的审核人确认了它；这边点「留「T」（随程序发）」——原先 #8 改成已关掉、
    原地占着 S，随包那条跟着被关掉：人点的是「留它」，它反而被关了，整组一条不剩。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    stale = _row(conn, first)
    store.set_status(conn, [first], "confirmed")
    ok, said = store.resolve_conflict(conn, _shipped(), stale, updated_by="李群（czlq）")
    assert ok and said.startswith(f"留下「{T}」") and f"随程序发的「{T}」重新生效" in said, said
    assert "也跟着关掉了" not in said
    assert _row(conn, first).status == "hidden" and _row(conn, first).slug != S
    assert _live(conn) == [SHIPPED_ID]


def test_keeping_the_shipped_rule_over_an_edit_already_switched_off_with_it(conn, as_user):
    """别人已经对 #8 点了「连随程序发的一起关」，这边点「留随程序发的那条」：原先回「本来就关着」、没改，
    而随包那条其实并没有生效。"""
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    stale = _row(conn, first)
    store.set_status(conn, [first], "confirmed")
    store.set_status(conn, [first], "hidden", with_shipped=True)
    ok, said = store.resolve_conflict(conn, _shipped(), stale)
    assert ok and f"随程序发的「{T}」重新生效" in said, said
    assert _live(conn) == [SHIPPED_ID]


# ======================================================================= 留自己的个人规则

def test_keeping_a_personal_rule_over_the_shipped_one_only_switches_it_off_for_that_person(conn, as_user):
    as_user(_who("kb.review", "rules.edit"))
    mine = _add(conn, "my-glass-config", "我自己的玻璃配置写法", "照原件抄。", owner="czzhy")
    ok, said = store.resolve_conflict(conn, _row(conn, mine), _shipped(), updated_by="张浩雨（czzhy）")
    assert ok and f"随程序发的「{T}」只对 czzhy 自己关掉了（能恢复），别的人照旧用它" in said, said
    assert _live(conn, owner="czlq") == [SHIPPED_ID], "别的人那里随包那条照旧生效"
    assert _live(conn, owner="czzhy") == [], "他自己那里关掉了"
    from bll.knowledge import sources

    shipped, _p = sources.load_shipped()
    db_pages, _w = store.load_for_prompt(conn, "czzhy")
    assert f"db:{mine}" in {p.id for p in sources.merge(shipped, db_pages)}
    rows = conn.execute("SELECT owner, slug, status FROM knowledge_pages WHERE slug = ?", (S,)).fetchall()
    assert [tuple(r) for r in rows] == [("czzhy", S, "hidden")]


def test_keeping_a_personal_rule_over_a_confirmed_company_rule_leaves_it_for_everyone_else(conn, as_user):
    as_user(_who("kb.review", "rules.edit"))
    company = _add(conn, "fmt-other", "公司的写法", "公司这样写。", status="confirmed")
    mine = _add(conn, "my-way", "我的写法", "我这样写。", owner="czzhy")
    ok, said = store.resolve_conflict(conn, _row(conn, mine), _row(conn, company))
    assert ok and "「公司的写法」只对 czzhy 自己关掉了（能恢复）" in said, said
    assert _row(conn, company).status == "confirmed", "公司那一行一个字没动"
    from bll.knowledge import sources

    for owner, want in (("czlq", True), ("czzhy", False)):
        db_pages, _w = store.load_for_prompt(conn, owner)
        assert (f"db:{company}" in {p.id for p in sources.merge([], db_pages)}) is want, owner


# ======================================================================= 改文件里那一条：不另存 -2

def test_editing_a_file_page_twice_does_not_store_a_second_copy(conn, as_user):
    as_user(_who())
    edit = Page(slug=S, title=T, body="第一次改。", feature="format", layout="forms", kind="rule", source="db")
    ok, said = store.add_file_edit(conn, edit, updated_by="张浩雨（czzhy）")
    assert ok, said
    again = Page(slug=S, title=T, body="第二次改。", feature="format", layout="forms", kind="rule", source="db")
    ok, said = store.add_file_edit(conn, again, updated_by="张浩雨（czzhy）")
    assert not ok and said == f"「{T}」没存：同一个位置上已经有一条待确认的改法「{T}」（编号 {edit.db_id}）。", said
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 1


def test_the_chat_edit_of_a_shipped_rule_does_not_store_a_second_copy(conn, as_user, monkeypatch):
    """对话里改随包规则同一道（`skill_update` 走 `store.add_file_edit`）。规则全册（`_all_rules`）本来就让库里那一行
    盖住文件那一条，这里把全册换成「文件那一条还列着」的样子（页签与对话之间、两个人之间的先后），闸照样拦得住。"""
    from bll.ai import kb_tools

    as_user(_who("rules.edit", "kb.edit"))
    first = kb_tools.skill_update(conn, {"id": SHIPPED_ID, "body": "第一次改。"})
    assert "已记下" in first, first
    monkeypatch.setattr(kb_tools, "_all_rules", lambda _conn: ([_shipped()], ""))
    second = kb_tools.skill_update(conn, {"id": SHIPPED_ID, "body": "第二次改。"})
    assert "没存：同一个位置上已经有一条待确认的改法" in second, second
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 1


# ======================================================================= 版本判据：标题那一支、版式收窄

def test_two_rules_with_the_same_title_are_versions_and_different_titles_are_not(conn, as_user):
    """标题归一后相同（全角半角、空白标点不算）那一支原先一条用例都没走到。"""
    as_user(_who("kb.review"))
    a = _add(conn, "", "加工要求怎么写", "按工序排。")
    c = _add(conn, "", "加工要求怎么写！", "另一种写法。")              # 标点不算：归一之后同名
    assert _row(conn, c).slug == "加工要求怎么写-2"
    assert versions.title_key("加工要求 怎么写！") == versions.title_key("加工要求怎么写")
    assert versions.same_rule(_row(conn, a), _row(conn, c), {}) == "加工要求怎么写"
    assert frozenset((f"db:{a}", f"db:{c}")) in _program_pairs(conn)
    other = _add(conn, "加工要求怎么写-3", "合同里的另一条规矩", "别的事。")
    assert versions.same_rule(_row(conn, a), _row(conn, other), {}) == "", "标题不同、也不是迁来的：不是版本"
    assert store.set_status(conn, [other], "confirmed").startswith("已确认 1 页")
    assert "没确认" in store.set_status(conn, [c], "confirmed")


def test_same_title_rules_for_disjoint_layouts_are_not_versions(conn, as_user):
    """一条只管合同、一条只管订单的同名规则永远进不了同一份提示词：原先被认成两个版本、两条都确认不了。
    「各种单据」碰得到合同，照旧是两个版本。"""
    as_user(_who("kb.review"))
    contract = _add(conn, "", "加工要求怎么写", "合同的写法。", layout="contract")
    order = _add(conn, "", "加工要求怎么写", "订单的写法。", layout="order")
    assert _row(conn, order).slug == "加工要求怎么写-2"
    assert versions.same_rule(_row(conn, contract), _row(conn, order), {}) == ""
    assert _program_pairs(conn) == set()
    said = store.set_status(conn, [contract, order], "confirmed")
    assert said.startswith("已确认 2 页"), said
    forms = _add(conn, "加工要求怎么写-3", "加工要求怎么写", "各种单据的写法。", layout="forms")
    assert versions.same_rule(_row(conn, contract), _row(conn, forms), {}) == "加工要求怎么写"
    assert "没确认" in store.set_status(conn, [forms], "confirmed")
    chat = _add(conn, "加工要求怎么写-4", "加工要求怎么写", "对话里的写法。", feature="chat", layout="any")
    assert versions.same_rule(_row(conn, contract), _row(conn, chat), {}) == "", "用在哪不一样"


# ======================================================================= resolve_conflict 那几支（复核行覆盖报的）

def test_resolving_against_a_rule_that_is_gone_changes_nothing(conn, as_user):
    as_user(_who("kb.review"))
    a = _add(conn, "a", "规则甲", "甲。")
    b = _add(conn, "b", "规则乙", "乙。")
    stale = _row(conn, b)
    conn.execute("DELETE FROM knowledge_pages WHERE id = ?", (b,))
    conn.commit()
    ok, said = store.resolve_conflict(conn, _row(conn, a), stale)
    assert (ok, said) == (False, f"「规则乙」（编号 {b}）已经不在了，没有改。")
    assert _row(conn, a).status == "pending"


def test_the_kept_one_with_a_third_version_is_not_confirmed(conn, as_user):
    as_user(_who())
    v1 = _add(conn, S, T, "第一种。")
    v2 = _add(conn, S, T, "第二种。")
    v3 = _add(conn, S, T, "第三种。")
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, _row(conn, v3), _row(conn, v2))
    assert ok and f"「{T}」（编号 {v3}）没确认：随程序发的「{T}」还有另一个改法「{T}」（编号 {v1}，待确认）" in said, said
    assert _row(conn, v2) is None and _row(conn, v3).status == "pending"


def test_dropping_a_confirmed_edit_for_an_unrelated_rule_says_the_shipped_one_went_too(conn, as_user):
    as_user(_who("kb.review"))
    eight = _add(conn, S, T, "补 mm。", status="confirmed")
    other = _add(conn, "fmt-other", "另一条规则", "和玻璃配置那条打架。")
    ok, said = store.resolve_conflict(conn, _row(conn, other), _row(conn, eight))
    assert ok and f"随程序发的同名「{T}」也跟着关掉了（能恢复）" in said, said
    assert _live(conn) == []


def test_a_pick_that_changes_nothing_says_so_and_rolls_back(conn, as_user):
    as_user(_who("kb.review"))
    kept = _add(conn, "kept", "留着的", "留。", status="confirmed")
    gone = _add(conn, "gone", "关着的", "关。", status="hidden")
    ok, said = store.resolve_conflict(conn, _row(conn, kept), _row(conn, gone))
    assert (ok, said) == (False, "留下「留着的」；「关着的」本来就关着。")


def test_keeping_a_pending_edit_without_confirming_it_says_the_shipped_rule_stays(conn, as_user):
    as_user(_who())
    first = _add(conn, S, T, "第一种。")
    second = _add(conn, S, T, "第二种。")
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), confirm_keep=False)
    assert ok and f"随程序发的「{T}」照旧生效" in said, said


# ======================================================================= 迁移：驳回过的不看「指着哪一条」

_A = ("## common 每种单据都适用\n\n四、加工要求怎么排（甲机改过的标题）\n\n按工序先后排。\n\n"
      "八、合同里的加工要求\n\n按上面第四条排好，再接固定尾段。\n")
_B = ("## common 每种单据都适用\n\n四、加工要求排法（乙机的标题）\n\n按工序先后排。\n\n"
      "八、合同里的加工要求\n\n按上面第四条排好，再接固定尾段。\n")


def _migrate(conn, monkeypatch, tmp_path, name: str, text: str):
    from bll.knowledge import migrate_rules

    cfg = tmp_path / f"{name}_config"
    cfg.mkdir()
    (cfg / migrate_rules.LEGACY_NAME).write_text(text, encoding="utf-8")
    monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg)
    monkeypatch.setattr(migrate_rules, "_RAN", set())
    return migrate_rules.run(conn, "czzhy")


def test_a_rejected_rule_is_not_proposed_again_when_the_referenced_title_differs(conn, as_user, monkeypatch,
                                                                                   tmp_path):
    as_user(_who("kb.review", "rules.edit"))
    got = _migrate(conn, monkeypatch, tmp_path, "A", _A)
    assert got.proposed == 2, got.said
    rows = {r["title"]: int(r["id"]) for r in conn.execute("SELECT id, title FROM knowledge_pages")}
    body = _row(conn, rows["合同里的加工要求"]).body
    assert "「加工要求怎么排（甲机改过的标题）」那条" in body, body
    assert "驳回了 1 条提议" in store.reject_pending(conn, [rows["合同里的加工要求"]])
    got = _migrate(conn, monkeypatch, tmp_path, "B", _B)
    assert got.done and got.proposed == 0 and "1 条之前被驳回过" in got.said, got.said
    titles = sorted(r["title"] for r in conn.execute("SELECT title FROM knowledge_pages"))
    assert titles == ["加工要求怎么排（甲机改过的标题）"]


def test_ref_free_maps_both_ways_of_pointing_to_one_mark():
    from bll.knowledge import migrate_rules

    a = migrate_rules.ref_free("按上面第四条排好，再接固定尾段。")
    b = migrate_rules.ref_free("按「加工要求怎么排（甲机改过的标题）」那条排好，再接固定尾段。")
    c = migrate_rules.ref_free("照 common 第四条排好")
    assert a == b == "按〔那条〕排好，再接固定尾段。" and c == "照 〔那条〕排好"
    assert migrate_rules.loose_fingerprint("common", a) == migrate_rules.loose_fingerprint("common", b)


# ======================================================================= 跨进程一把锁（两份程序同时启动）

_LEGACY = ("## common 每种单据都适用\n\n八、加工要求规则按此顺序\n\n"
           "- 切割：底单有要求就写进合同；\n- 磨边：精磨四边；\n- 钢化：钢化。\n\n"
           "九、送货地址照原件抄\n\n原件上写了送货地址就照抄，没写就空着。\n")

_CHILD = r'''
import contextlib, json, os, sys, time
from pathlib import Path

repo, root, role = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, repo)
import bll.config as cfg_mod
import bll.store.db as db_mod

cfg_mod.user_config_dir = lambda: root / "config"
db_mod.load_db_config = lambda: {"engine": "sqlite"}
db_mod.default_db_path = lambda: root / "never.db"
from bll.knowledge import migrate_rules

migrate_rules._label = lambda owner: "张浩雨（czzhy）"
migrate_rules._host = lambda: "PC-TEST"
if os.environ.get("ERPF_TEST_NO_PROCESS_LOCK"):        # 只给变异检查用：拿掉跨进程那一把，复现原来的样子
    migrate_rules.process_lock = lambda *a, **k: contextlib.nullcontext(True)
if role == "hold":
    with migrate_rules.process_lock(root / "config") as got:
        (root / "held").write_text(str(got), encoding="utf-8")
        time.sleep(float(sys.argv[4]))
    sys.exit(0)
real_plan = migrate_rules._plan_now


def slow_plan(conn, texts):
    got = real_plan(conn, texts)
    if role == "A":
        # 公司库在网那头：算好计划到第一条插进去之间有一段；拉长它，好让另一份程序正好在这时候起跑
        (root / "planned").write_text("x", encoding="utf-8")
        time.sleep(2.0)
    return got


migrate_rules._plan_now = slow_plan
if role == "B":
    deadline = time.time() + 60
    while not (root / "planned").exists() and time.time() < deadline:
        time.sleep(0.02)
conn = db_mod.connect(root / "shared.db")
try:
    got = migrate_rules.run(conn, "czzhy")
    print(json.dumps({"role": role, "done": got.done, "proposed": got.proposed}, ensure_ascii=False), flush=True)
finally:
    conn.close()
'''


def _spawn(tmp_path: Path, *args: str) -> subprocess.Popen:
    script = tmp_path / "child.py"
    if not script.exists():
        script.write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.Popen([sys.executable, str(script), str(ROOT), str(tmp_path), *args], cwd=str(ROOT),
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _shared_rows(tmp_path: Path) -> list:
    from bll.store import db

    c = db.connect(tmp_path / "shared.db")
    try:
        return [r["slug"] for r in c.execute("SELECT slug FROM knowledge_pages ORDER BY id")]
    finally:
        c.close()


def test_two_programs_starting_together_propose_the_old_rules_once(tmp_path):
    """程序没有单实例闸门（双击两次、装完勾了「运行」又点了图标）：两份进程各自的进程内锁互相看不见，A 算好计划、
    还没插进去时 B 起跑，同一份旧规则交两遍（审计两份真进程实跑：库里四行，第二份全是 -2）。"""
    from bll.store import db

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "prompt_doc_format.md").write_text(_LEGACY, encoding="utf-8")
    db.connect(tmp_path / "shared.db").close()                 # 表先建好：两份进程不抢着建表
    a = _spawn(tmp_path, "A")
    b = _spawn(tmp_path, "B")
    outs = []
    for p in (a, b):
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, err.decode("utf-8", "replace")
        outs.append(json.loads(out.decode("utf-8").strip().splitlines()[-1]))
    assert sorted(o["proposed"] for o in outs) == [0, 2], outs
    assert all(o["done"] for o in outs), outs
    slugs = _shared_rows(tmp_path)
    assert len(slugs) == 2 and not any(s.endswith("-2") for s in slugs), slugs


def test_a_program_that_waits_too_long_for_the_lock_says_so_and_tries_again_later(tmp_path, monkeypatch):
    """另一份程序一直占着那一把锁：等满 `LOCK_WAIT_S` 就不迁，说一句事实、不记「迁成过」，下次再试。"""
    from bll.knowledge import migrate_rules
    from bll.store import db

    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / migrate_rules.LEGACY_NAME).write_text(_LEGACY, encoding="utf-8")
    holder = _spawn(tmp_path, "hold", "4")
    deadline = time.time() + 60
    while not (tmp_path / "held").exists() and time.time() < deadline:
        time.sleep(0.05)
    assert (tmp_path / "held").read_text(encoding="utf-8") == "True"
    monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg)
    monkeypatch.setattr(migrate_rules, "_RAN", set())
    monkeypatch.setattr(migrate_rules, "LOCK_WAIT_S", 0.3)
    c = db.connect(tmp_path / "mine.db")
    try:
        with migrate_rules.process_lock(cfg, 0.2) as got:
            assert got is False
        busy = migrate_rules.run(c, "czzhy")
        assert (busy.done, busy.proposed, busy.said) == (False, 0, migrate_rules.BUSY_SAID)
        holder.communicate(timeout=60)
        monkeypatch.setattr(migrate_rules, "LOCK_WAIT_S", 30.0)
        later = migrate_rules.run(c, "czzhy")
        assert later.done and later.proposed == 2, later.said
    finally:
        c.close()
