# -*- coding: utf-8 -*-
"""同一条规则的几个版本由程序认；确认、关掉、二选一、驳回的结构性修补（2026-10-04 用户拍板，四条都按推荐）。

由来：两台电脑把同一条规则各改了一遍、先后交进公司库——第二份 `unique_slug` 补成 `-2`，按 `(owner, slug)`
盖不住第一份、也盖不住随程序发的那一条，谁先确认谁生效，确认了第二份就是两种写法一起发给模型。审计在临时库上
复现过：二选一「留第二台、关随包」撞唯一索引只回「没改成。」而留下那条已被改成已确认、没回滚；「关掉」待确认的
#8 连带关掉随包原条而界面只说关了 1 条；#8 已确认时第二份不经二选一直接确认，两条一起生效。

锁住的（`bll/knowledge/versions.py` + `store.py` + `conflicts.py`）：
- 程序查出「同一条的两个版本」：随包规则 S 的两个改法（S 与 S-数字）、公司库里同 owner 的 X 与 X-数字
  （其中一条迁来 / 导入，或标题归一后相同）；**待确认的 S 对随包原条不标**；标题本身带数字的不算；
- 没二选一之前确认不了（单独确认、同一批两条一起确认都拦）；单独一条时确认就接替随包那条（slug 改回 S）；
- 二选一：留第二份、驳回第一份 → 第二份改回基名并确认；占着随包 slug 的待确认那条要先处理，否则什么都不改；
  任何一步出错整笔回滚；
- 关掉：待确认、和随包同名的不关；已确认的随包改法缺省退回待确认（随包那条重新生效），`with_shipped` 才连带关；
- 驳回：有「审核确认」就能驳回待确认的、驳不了已确认的；驳回 / 删除待确认的规则都在 change_log 记一笔；
- 查冲突的缓存只写原来四格；`cached_report` 只读缓存。
库是临时 SQLite、随包规则是真文件（`config/prompt_knowledge_rules.md`），身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge import conflicts, store, versions
from bll.knowledge.model import Page

S = "fmt-product-config-full-name"
T = "玻璃配置写全称，不照抄简写"
SHIPPED_ID = f"shipped:rules/{S}"


def _who(*granted, membership="basic", username="czzhy"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "versions.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")
    return use


def _add(conn, slug, title, body, *, status="pending", source_ref="", owner=""):
    page = Page(slug=slug, title=title, body=body, feature="format", layout="forms", kind="rule",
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


def _live(conn, root=S) -> list[str]:
    """填单据时真会发给模型的那几条里，属于这一组（slug 为 root 或 root-数字）的 id。"""
    from bll.knowledge import sources

    shipped, _problems = sources.load_shipped()
    db_pages, _why = store.load_for_prompt(conn, "")
    merged = sources.merge(shipped, db_pages)
    return sorted(p.id for p in merged if p.slug == root or p.slug.startswith(root + "-"))


def _rejects(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT entity_kind, entity_id, field, new_value FROM change_log WHERE action = ? ORDER BY id",
        (store.REJECT_ACTION,))]


def _two_edits(conn):
    """#8 那种（随包 S 的一个改法，待确认）+ 第二台交上来的另一个改法（撞名补成 S-2，待确认）。"""
    first = _add(conn, S, T, "补 mm、钢写成钢化，另外产品名称写全称。",
                 source_ref="从张浩雨（czzhy） 这台电脑上的转换规则迁来（旧 common 节第三条）")
    second = _add(conn, S, T, "玻璃配置照原件原样抄，不补 mm。",
                  source_ref="从张浩雨（czzhy） 这台电脑上的转换规则迁来（旧 common 节第三条）")
    assert _row(conn, second).slug == f"{S}-2"
    return first, second


# ---------------------------------------------------------------- 程序认「同一条的两个版本」

def test_the_program_marks_two_edits_of_a_shipped_rule_but_not_the_edit_against_the_original(conn, as_user):
    as_user(_who())
    first, second = _two_edits(conn)
    pending, existing, _why = conflicts.gather(conn, "czzhy")
    got = conflicts.version_conflicts(pending, existing)
    assert [(c.by, c.kind, {c.new_id, c.old_id}) for c in got] == [
        ("program", versions.VERSION_KIND, {f"db:{first}", f"db:{second}"})]
    assert not any(SHIPPED_ID in (c.new_id, c.old_id) for c in got), "待确认的改法对随包原条是有意的替换，不标"
    assert f"随程序发的「{T}」的改法" in got[0].why and f"编号 {first}" in got[0].why


def test_a_title_that_carries_its_own_number_is_not_a_version(conn, as_user):
    """「加工要求 2」自己的标题就生出 slug「加工要求-2」，那个数字不是撞名补的：不认作「加工要求」的版本，
    认了就确认不了（误报在这里的代价是一条规则卡死）。"""
    as_user(_who())
    base = _add(conn, "加工要求", "加工要求", "按工序排。", source_ref="从张浩雨（czzhy） 这台电脑上的转换规则迁来")
    numbered = _add(conn, "", "加工要求 2", "第二道工序另写。")
    assert _row(conn, numbered).slug == "加工要求-2"
    pending, existing, _why = conflicts.gather(conn, "czzhy")
    assert conflicts.version_conflicts(pending, existing) == []
    as_user(_who("kb.review"))
    assert store.set_status(conn, [numbered], "confirmed").startswith("已确认 1 页")
    assert _row(conn, numbered).slug == "加工要求-2" and _row(conn, base).status == "pending"


# ---------------------------------------------------------------- 没二选一之前确认不了

def test_one_edit_cannot_be_confirmed_while_the_other_is_pending(conn, as_user):
    as_user(_who())
    first, second = _two_edits(conn)
    as_user(_who("kb.review"))
    said = store.set_status(conn, [second], "confirmed")
    assert f"随程序发的「{T}」还有另一个改法「{T}」（编号 {first}，待确认）" in said, said
    assert "没确认" in said and not said.startswith("已确认")
    said = store.set_status(conn, [first, second], "confirmed")
    assert "都没确认" in said and f"编号 {first}" in said and f"编号 {second}" in said, said
    assert {_row(conn, first).status, _row(conn, second).status} == {"pending"}
    assert _live(conn) == [SHIPPED_ID], "两个改法都没生效，随包那条照旧"


def test_with_the_first_edit_confirmed_the_second_still_needs_a_pick(conn, as_user):
    as_user(_who("kb.review"))
    first = _add(conn, S, T, "补 mm、钢写成钢化。")
    said = store.set_status(conn, [first], "confirmed")
    assert said.startswith("已确认 1 页") and f"接替了随程序发的「{T}」" in said, said
    second = _add(conn, S, T, "照原件原样抄。")
    said = store.set_status(conn, [second], "confirmed")
    assert f"（编号 {first}，已确认）" in said and _row(conn, second).status == "pending", said
    assert _live(conn) == [f"db:{first}"]
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), updated_by="李群（czlq）")
    assert ok, said
    assert _row(conn, first).status == "hidden" and _row(conn, second).status == "confirmed"
    assert _live(conn) == [f"db:{second}"], "只剩第二份在生效"


def test_an_edit_on_its_own_takes_over_the_shipped_rule(conn, as_user):
    as_user(_who())
    first, second = _two_edits(conn)
    as_user(_who("kb.review"))
    assert "驳回了 1 条提议" in store.reject_pending(conn, [first])
    said = store.set_status(conn, [second], "confirmed")
    assert said.startswith("已确认 1 页") and f"接替了随程序发的「{T}」" in said, said
    assert _row(conn, second).slug == S, "确认 S-2 而 S 空着：改回 S，才盖得住随包那条"
    assert _live(conn) == [f"db:{second}"]


# ---------------------------------------------------------------- 二选一

def test_keep_the_second_edit_and_reject_the_first(conn, as_user):
    as_user(_who())
    first, second = _two_edits(conn)
    first_body = _row(conn, first).body
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), updated_by="李群（czlq）")
    assert ok and "驳回" in said, said
    assert _row(conn, first) is None
    kept = _row(conn, second)
    assert (kept.slug, kept.status) == (S, "confirmed"), "基名空出来了，留下的那条改回 S"
    assert _live(conn) == [f"db:{second}"], "合成之后这一组只剩它一条生效"
    assert _rejects(conn) == [("knowledge_page", first, T, first_body)], "驳回在同一事务里记一笔"


def test_dropping_the_shipped_rule_while_a_pending_edit_holds_its_slot_changes_nothing(conn, as_user):
    """审计 s2a 第二种选法：二选一「留第二份、关随包」，而随包那个 slug 被待确认的 #8 占着。
    原先补插遮盖行撞唯一索引、只回「没改成。」，同一事务里第二份已被改成已确认、没回滚。"""
    as_user(_who())
    first, second = _two_edits(conn)
    as_user(_who("kb.review"))
    before = conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0]
    ok, said = store.resolve_conflict(conn, _row(conn, second), _shipped())
    assert not ok and said == f"没改成：随程序发的「{T}」还有一个待确认的改法「{T}」（编号 {first}）。", said
    assert _row(conn, second).status == "pending" and _row(conn, second).slug == f"{S}-2", "回滚了"
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == before


def test_dropping_the_shipped_rule_when_its_slot_is_taken_never_inserts_a_second_row(conn, as_user):
    """要关的随包 slug 被库里一行占着时不再补插遮盖行：已关掉的跳过，已确认的改成已关掉。"""
    as_user(_who("kb.review", "rules.edit"))
    other = _add(conn, "fmt-other", "另一条规则", "和玻璃配置那条打架。")
    mask = Page(slug=S, title=T, body="x", kind="rule", owner="", status="hidden", source="db")
    assert store.add_page(conn, mask)[0]
    ok, said = store.resolve_conflict(conn, _row(conn, other), _shipped())
    assert ok and f"随程序发的「{T}」本来就关着" in said, said
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages WHERE slug = ?", (S,)).fetchone()[0] == 1

    conn.execute("DELETE FROM knowledge_pages")
    conn.commit()
    live = _add(conn, S, T, "补 mm。", status="confirmed")
    other = _add(conn, "fmt-other", "另一条规则", "和玻璃配置那条打架。")
    ok, said = store.resolve_conflict(conn, _row(conn, other), _shipped())      # 界面上那一份是旧的
    assert ok and f"关掉了「{T}」（编号 {live}）（能恢复）" in said, said
    assert f"随程序发的「{T}」也跟着关掉了（能恢复）" in said
    assert _row(conn, live).status == "hidden" and _live(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages WHERE slug = ?", (S,)).fetchone()[0] == 1


def test_keeping_an_edit_over_its_shipped_original_moves_it_into_the_slot(conn, as_user):
    """留下的那条正是随包那条的改法（S-数字）、S 空着：不放遮盖行，它改回 S 自己就盖住了。"""
    as_user(_who("kb.review"))
    edit = _add(conn, f"{S}-2", T, "照原件原样抄。")
    ok, said = store.resolve_conflict(conn, _row(conn, edit), _shipped())
    assert ok and f"随程序发的「{T}」被它盖住了" in said, said
    kept = _row(conn, edit)
    assert (kept.slug, kept.status) == (S, "confirmed")
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 1, "没有另放遮盖行"
    assert _live(conn) == [f"db:{edit}"]


def test_any_error_in_the_middle_rolls_the_whole_pick_back(conn, as_user, monkeypatch):
    as_user(_who())
    first, second = _two_edits(conn)
    as_user(_who("kb.review"))

    def boom(*_a, **_k):
        raise RuntimeError("连接被重置")

    monkeypatch.setattr(store, "_rule_rows", boom)        # 驳回第一份之后、确认第二份之前出错
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first))
    assert not ok and said == "没改成。" and "RuntimeError" not in said
    assert _row(conn, first) is not None and _row(conn, first).status == "pending", "驳回的那一步也回滚了"
    assert _rejects(conn) == [], "驳回记录跟着回滚"


def test_keeping_one_version_without_confirming_it(conn, as_user):
    """`confirm_keep=False`：只处理另一条，留下的那条照旧待确认（界面上：它还和别的有冲突）。"""
    as_user(_who())
    first, second = _two_edits(conn)
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, _row(conn, second), _row(conn, first), confirm_keep=False)
    assert ok and "驳回" in said and "已确认" not in said, said
    kept = _row(conn, second)
    assert (kept.slug, kept.status) == (S, "pending")
    assert _live(conn) == [SHIPPED_ID]


# ---------------------------------------------------------------- 关掉不许连带关掉随包那一条

def test_switching_off_a_pending_edit_of_a_shipped_rule_is_refused(conn, as_user):
    as_user(_who())
    first = _add(conn, S, T, "补 mm。")
    as_user(_who("rules.edit"))
    said = store.set_status(conn, [first], "hidden")
    assert said == (f"「{T}」（编号 {first}）是待确认的提议，和随程序发的「{T}」同名，"
                    f"关掉它会连「{T}」一起关掉，这一条没关。"), said
    assert _row(conn, first).status == "pending"
    assert _live(conn) == [SHIPPED_ID], "随包那条还在"


def test_switching_off_a_confirmed_edit_goes_back_to_the_shipped_rule_unless_asked(conn, as_user):
    as_user(_who("kb.review", "rules.edit"))
    first = _add(conn, S, T, "补 mm。")
    store.set_status(conn, [first], "confirmed")
    said = store.set_status(conn, [first], "hidden")
    assert said == f"「{T}」（编号 {first}）退回了待确认，随程序发的「{T}」重新生效。", said
    assert _row(conn, first).status == "pending" and _live(conn) == [SHIPPED_ID]
    store.set_status(conn, [first], "confirmed")
    said = store.set_status(conn, [first], "hidden", with_shipped=True)
    assert said.startswith("已关掉 1 页") and f"随程序发的「{T}」也跟着关掉了（能恢复）" in said, said
    assert _row(conn, first).status == "hidden" and _live(conn) == []


def test_a_mask_row_never_lands_on_a_suffixed_slug(conn, as_user):
    """关掉随包那一条要在它自己的 slug 上放一行「已关掉」；那个位置被待确认的 #8 占着时，原先补成 S-2
    另存一行（什么都盖不住）还说「已关掉」。"""
    as_user(_who())
    first = _add(conn, S, T, "补 mm。")
    as_user(_who("rules.edit"))
    mask = Page(slug=S, title=T, body="x", kind="rule", owner="", status="hidden", source="db")
    ok, said = store.add_page(conn, mask)
    assert not ok and f"同一个位置上已经有一条待确认的改法「{T}」（编号 {first}）" in said, said
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 1


# ---------------------------------------------------------------- 公司库里自写规则的两个版本（评审第 1 条）

_MACHINE_A = ("## common 每种单据都适用\n\n八、加工要求规则按此顺序\n\n"
              "- 切割：底单有要求就写进合同；\n- 磨边：精磨四边；\n- 钢化：钢化。\n")
_MACHINE_B = _MACHINE_A.replace("- 切割：底单有要求就写进合同；", "- 切割：一律不写进合同；")


def _migrate(conn, monkeypatch, tmp_path, name: str, text: str) -> None:
    from bll.knowledge import migrate_rules

    cfg = tmp_path / f"{name}_config"
    cfg.mkdir()
    (cfg / migrate_rules.LEGACY_NAME).write_text(text, encoding="utf-8")
    monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg)
    got = migrate_rules.run(conn, "czzhy")
    assert got.done and got.proposed == 1, got.said


def test_two_machines_versions_of_a_self_written_rule(conn, as_user, monkeypatch, tmp_path):
    """张浩雨自写的那条（#9 那种，不是随包规则）两台电脑各迁一次、差一行：逐字指纹拦不住，
    程序照样认出是同一条的两个版本；两条都不能单独确认；二选一后留下的那条 slug 改回基名。"""
    as_user(_who())
    _migrate(conn, monkeypatch, tmp_path, "A", _MACHINE_A)
    _migrate(conn, monkeypatch, tmp_path, "B", _MACHINE_B)
    rows = {r["slug"]: int(r["id"]) for r in conn.execute("SELECT id, slug FROM knowledge_pages")}
    base = "加工要求规则按此顺序"
    assert set(rows) == {base, f"{base}-2"}
    a, b = rows[base], rows[f"{base}-2"]
    pending, existing, _why = conflicts.gather(conn, "czzhy")
    got = conflicts.version_conflicts(pending, existing)
    assert [(c.by, {c.new_id, c.old_id}) for c in got] == [("program", {f"db:{a}", f"db:{b}"})]
    assert "是同一条规则的两个版本" in got[0].why

    as_user(_who("kb.review"))
    for one in (a, b):
        said = store.set_status(conn, [one], "confirmed")
        assert "没确认" in said and "它还有另一个版本" in said, said
    assert "都没确认" in store.set_status(conn, [a, b], "confirmed")
    assert {_row(conn, a).status, _row(conn, b).status} == {"pending"}

    ok, said = store.resolve_conflict(conn, _row(conn, b), _row(conn, a))
    assert ok, said
    kept = _row(conn, b)
    assert (kept.slug, kept.status) == (base, "confirmed") and _row(conn, a) is None


# ---------------------------------------------------------------- 驳回（拍板二）

def test_the_review_cap_rejects_pending_proposals_but_not_live_rules(conn, as_user):
    as_user(_who())
    pending = _add(conn, "p1", "合同号别编", "没有就填 null。")
    live = _add(conn, "c1", "日期照原件抄", "照原件。", status="confirmed")
    as_user(_who("kb.review"))                              # 有审核、没有「维护 AI 规则」
    said = store.reject_pending(conn, [pending, live], updated_by="李群（czlq）")
    assert "驳回了 1 条提议：「合同号别编」" in said, said
    assert f"「日期照原件抄」（编号 {live}）不是待确认的提议（已确认），没有动" in said
    assert _row(conn, pending) is None and _row(conn, live).status == "confirmed"
    assert _rejects(conn) == [("knowledge_page", pending, "合同号别编", "没有就填 null。")]
    assert "维护 AI 规则" in store.delete_pages(conn, [live]), "已生效的删除仍要维护权限"
    assert "维护 AI 规则" in store.set_status(conn, [live], "hidden"), "关掉也是"


def test_rejecting_needs_the_review_cap(conn, as_user):
    as_user(_who())
    pid = _add(conn, "p1", "合同号别编", "没有就填 null。")
    as_user(_who("rules.edit"))
    assert "没有「审核确认」权限" in store.reject_pending(conn, [pid])
    assert _row(conn, pid) is not None


def test_deleting_a_pending_rule_records_the_reject(conn, as_user):
    as_user(_who())
    pid = _add(conn, "p1", "合同号别编", "没有就填 null。")
    as_user(_who("rules.edit"))
    assert store.delete_pages(conn, [pid]).startswith("已删除 1 页")
    assert _rejects(conn) == [("knowledge_page", pid, "合同号别编", "没有就填 null。")]


def test_the_reject_action_reads_in_chinese():
    from bll.store import changelog

    assert changelog.ACTION_ZH[store.REJECT_ACTION] == "驳回规则提议"
    assert "knowledge_page" in changelog.ENTITY_ZH


# ---------------------------------------------------------------- 查冲突的缓存

_REAL_CFG = {"text": {"model": "qwen3.8-max", "api_key": "x", "base_url": "https://example"}}


def _rule(pid, title, *, status="pending"):
    p = Page(slug=pid.replace(":", "-"), title=title, body="正文", feature="format", layout="forms",
             kind="rule", status=status, source="db", id=pid)
    p.db_id = int(pid[3:]) if pid.startswith("db:") else None
    return p


def test_the_cache_keeps_the_four_old_fields_and_cached_report_never_asks_the_model():
    pending = [_rule("db:1", "甲"), _rule("db:2", "乙")]
    existing = [_rule("shipped:a", "丙", status="confirmed")]
    reply = {"conflicts": [{"new": "N1", "old": "E1", "kind": "矛盾", "why": "说反了"}]}

    def fake(messages, **_kw):
        return SimpleNamespace(content=json.dumps(reply, ensure_ascii=False), stopped=False, truncated=False)

    rep = conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=fake)
    assert rep.ok and rep.conflicts[0].by == "ai"
    data = json.loads(conflicts.cache_path().read_text(encoding="utf-8"))
    stored = [c for entry in data.values() for c in entry["conflicts"]]
    assert stored and all(set(c) == {"new_id", "old_id", "kind", "why"} for c in stored), \
        "多写一格 by，老版本读这份缓存时 Conflict(**c) 就当场抛"
    hit = conflicts.cached_report(pending, existing, llm_cfg=_REAL_CFG)
    assert hit.ok and hit.cached and [(c.new_id, c.old_id, c.kind) for c in hit.conflicts] == [
        ("db:1", "shipped:a", "矛盾")]
    miss = conflicts.cached_report(pending[:1], existing, llm_cfg=_REAL_CFG)
    assert not miss.ok and miss.note == "这一批还没让 AI 查过冲突。"
