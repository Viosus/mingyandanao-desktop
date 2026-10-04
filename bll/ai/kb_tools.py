"""对话里维护公司知识与记录库的工具（2026-09-29，知识库维护权限按人按公司分发）。

由来：用户 2026-09-29「现在用户能不能通过 ai 会话窗口维护知识库？」——在此之前对话里**一个公司知识的工具都没有**，
AI 只是被动收到装配好的几页；记录库只能 `kb_add`。登记在 `bll/ai/tools.TOOLS`，这里只放处理函数
（`tools.py` 已经一千多行，同 `file_tools.py` 的分法）。

口径：
- 写操作一律 `readonly=False`，过确认卡片；**权限的判据在 bll 那一层**（`bll/knowledge/store`、`bll/store/kb_entries`
  各自调 `bll/auth/caps.py`），这里不另判一份。工具上的 `requires_cap` 只是让模型在出卡片之前就知道做不了。
- 提议人人可：`kb_page_propose` 存成待确认、公司共享；`kb_add`（在 tools.py）没有维护权限时自动存成提议。
- **AI 不能删**（2026-09-04 用户第 6 条，`tests/test_ai_no_delete.py` 锁着）：公司知识给的是「关掉」
  （状态改成已关掉，能恢复），记录库只有改和确认；要删回界面上由有权限的人删。
- 检索只看公司库里的页（知识文件里随程序发的那几页不在这里改，也改不了）。
- **收件规则不从对话里交、也不从对话里改**（2026-10-04，`model.is_inbox_page`）：它是程序照着判 AI收件箱
  「这一项算不算缺」的结构化句式，第一版不让 AI 起草（评审：AI 起草会漏掉客户，规则一下就放宽到所有单）；
  `skill_propose` / `skill_update` 碰到它一律不写。确认（`skill_confirm`）与删除照常走 `store` 那几道闸。
  `skill_list` 列它时标明「收件规则，程序判缺用」，按 `inbox` 筛时只列收件规则（不带「都适用」的那些）。
"""

from __future__ import annotations

import json

def _who() -> str:
    """记在「谁交的 / 谁改的」那一格：对话里谁在说话（2026-09-30 起写明是谁，审核的人分得清）。"""
    try:
        from bll.knowledge.sources import current_proposer_label

        return f"对话（{current_proposer_label()}）"
    except Exception:  # noqa: BLE001
        return "对话"


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _ids(args: dict) -> list[int]:
    raw = args.get("ids")
    if isinstance(raw, int):
        raw = [raw]
    out = []
    for x in raw or []:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            continue
    return out


def _owner_zh(owner: str) -> str:
    return "公司共享" if not owner else f"个人（{owner}）"


# ---------------------------------------------------------------- 公司知识

def kb_page_search(conn, args: dict) -> str:
    """按关键词查公司库里的知识页（标题、正文、客户、命中词）。只读。**不含规则**——规则用 skill_list。"""
    from bll.knowledge import store
    from bll.knowledge.model import FEATURE_ZH, KIND_ZH, STATUS_ZH
    from bll.knowledge.sources import current_owner_name

    keyword = str(args.get("keyword") or "").strip()
    status = str(args.get("status") or "").strip()
    pages, why = store.list_pages(conn, owner=current_owner_name(), keyword=keyword, status=status,
                                  rules=False, limit=20)
    if why:
        return why
    if not pages:
        return "公司知识里没有相关的页" if keyword else "公司知识里还没有页"
    return _dump({"count": len(pages), "pages": [
        {"id": p.db_id, "title": p.title, "status": STATUS_ZH.get(p.status, p.status),
         "kind": KIND_ZH.get(p.kind, p.kind),
         "feature": FEATURE_ZH.get(p.feature, p.feature), "owner": _owner_zh(p.owner),
         "body": p.body[:300] + ("…" if len(p.body) > 300 else "")}
        for p in pages]})


def search_reference(conn, args: dict) -> str:
    """按问题从参考资料（国标、作业指导书全文）与公司知识里检索几段原文，带出处。只读。"""
    from bll.knowledge import retrieve

    query = str(args.get("query") or args.get("keyword") or "").strip()
    if not query:
        return "要给出想查什么（query）"
    try:
        top_k = max(1, min(8, int(args.get("top_k") or 5)))
    except (TypeError, ValueError):
        top_k = 5
    found = retrieve.search(query, top_k=top_k, conn=conn)
    if not found.hits:
        why = f"（{found.note}）" if found.note else ""
        return (f"按「{query}」在资料库里没查到相关的条文{why}。"
                f"资料库现有 {found.pages} 页、{found.chunks} 段可检索。")
    return _dump({"query": query, "count": len(found.hits), "hits": [
        {"出处": h.chunk.cite, **({"怎么来的": h.via} if h.via else {}),
         "原文": h.chunk.text if len(h.chunk.text) <= 1500 else h.chunk.text[:1500] + "…"}
        for h in found.hits]})


def kb_page_propose(conn, args: dict) -> str:
    """提议一页公司共享的知识（待确认，确认之前不发给 AI）。人人可。规则走 skill_propose。"""
    from bll.knowledge import store
    from bll.knowledge.model import KNOWLEDGE_KINDS, Page, is_inbox_page, slugify, split_terms

    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title or not body:
        return "参数缺失：title 与 body 都必填"
    kind = str(args.get("kind") or "doc").strip() or "doc"
    if kind not in KNOWLEDGE_KINDS:
        return "kind 只能是 profile（客户档案）/ case（案例）/ doc（制度文档）；规则请用 skill_propose"
    page = Page(slug=slugify(title), title=title, body=body,
                feature=str(args.get("feature") or "any").strip() or "any",
                match_terms=split_terms(args.get("match_terms") or ""),
                kind=kind, priority=2, owner="", status="pending", source="db",
                source_ref="对话里提议")
    if is_inbox_page(page):
        return _inbox_refused("交")
    _ok, said = store.add_page(conn, page, updated_by=_who())
    return said


# ---------------------------------------------------------------- AI 规则（2026-09-30）
# 工具名沿用 skill_*（提示词、确认卡上的中文名、维护模式的口令都按它写着），读写的是规则库：
# 公司知识表里「类型 = 规矩」的页 + 随程序发的那几条（`config/prompt_knowledge_rules.md`）。
# 原先的 skill_entries 表停用（用户「把 ai 规则做进 RAG 里面」「个人转换规则……不应该独立于 ai 规则存在」）。

_SEVERITY = {"must": 3, "should": 2, "hint": 1}


#: 对话里碰到收件规则时回给模型的那半句（文件头最后一条）
_INBOX_NOT_HERE = ("收件核对的规则不从对话里{verb}——它由程序照着判 AI收件箱里哪一项算不算缺、不发给 AI，"
                   "只在资源页 AI收件箱那一单上交，交成待确认、由审核的人确认")
#: skill_list 里收件规则「用在哪」那一格
_INBOX_FEATURE_SHOWN = "收件核对（收件规则，程序判缺用，不发给 AI）"


def _inbox_refused(verb: str) -> str:
    return f"没有{'记下' if verb == '交' else '改'}：" + _INBOX_NOT_HERE.format(verb=verb) + "。"


def _rule_priority(args: dict, default: int = 2) -> int:
    from bll.knowledge.model import PRIORITY_WORD

    raw = str(args.get("severity") or args.get("priority") or "").strip()
    if not raw:
        return default
    if raw.isdigit():
        return min(3, max(1, int(raw)))
    return int(_SEVERITY.get(raw, PRIORITY_WORD.get(raw, default)))


def _all_rules(conn) -> tuple[list, str]:
    """规则库的全册：随程序发的（含本机文件）+ 公司库里的，库里同 slug 的盖住文件里的。"""
    from bll.knowledge import store
    from bll.knowledge.model import is_rule
    from bll.knowledge.sources import current_owner_name, load_shipped

    files, _problems = load_shipped()
    got, why = store.list_pages(conn, owner=current_owner_name(), rules=True, limit=500)
    keys = {(p.owner, p.slug) for p in got}
    return [p for p in files if is_rule(p) and (p.owner, p.slug) not in keys] + got, why


def skill_propose(conn, args: dict, ctx=None) -> str:
    """提议一条规则（公司共享、待确认，确认之前不发给 AI）。人人可。`ctx` 带着是哪次会话哪一轮提的。
    收件规则不收（文件头最后一条）：「适用」写着收件核对、正文首行是「收件规则」、命中词带那个记号，任一样都不收。"""
    from bll.knowledge import store
    from bll.knowledge.model import RULE_KIND, Page, is_inbox_page, slugify, split_terms

    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title or not body:
        return "参数缺失：title 与 body 都必填"
    page = Page(slug=slugify(title), title=title, body=body,
                feature=str(args.get("feature") or "chat").strip() or "chat",
                layout=str(args.get("layout") or "any").strip() or "any",
                stage=str(args.get("stage") or "global").strip() or "global",
                customer=str(args.get("customer") or "").strip(),
                match_terms=split_terms(args.get("match_terms") or ""),
                kind=RULE_KIND, priority=_rule_priority(args), owner="", status="pending",
                source="db", source_ref=str(getattr(ctx, "source_ref", "") or "对话里提议"))
    if is_inbox_page(page):
        return _inbox_refused("交")
    _ok, said = store.add_page(conn, page, updated_by=_who())
    return said


def _feature_hit(page, feature: str) -> bool:
    """skill_list 按「适用」筛：`inbox` 只列收件规则（严格等于，不带「都适用」的那些；被老版编辑器强转成
    「都适用」的收件规则也认得出、列在这里）；别的功能照旧「等于所选或都适用」、不列收件规则；空 = 全列。"""
    from bll.knowledge.model import INBOX_FEATURE, is_inbox_rule

    if not feature:
        return True
    if feature == INBOX_FEATURE:
        return is_inbox_rule(page)
    return page.feature in (feature, "any") and not is_inbox_rule(page)


def skill_list(conn, args: dict) -> str:
    """规则库的全册（按适用 / 阶段 / 状态 / 关键词筛）。只读。收件规则标明「程序判缺用」（文件头最后一条）。"""
    from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, is_inbox_rule, priority_zh

    rules, why = _all_rules(conn)
    feature = str(args.get("feature") or "").strip()
    stage = str(args.get("stage") or "").strip()
    status = str(args.get("status") or "").strip()
    keyword = str(args.get("keyword") or "").strip()
    picked = [p for p in rules
              if _feature_hit(p, feature)
              and (not stage or p.stage in (stage, "global"))
              and (not status or p.status == status)
              and (not keyword or keyword in (p.title + p.body + p.customer))]
    head = {"count": len(picked)}
    if why:
        head["公司库"] = why
    if not picked:
        return _dump({**head, "rules": [], "说明": "没有匹配的规则"})
    return _dump({**head, "rules": [
        {"id": p.db_id if p.db_id is not None else p.id, "title": p.title,
         "status": STATUS_ZH.get(p.status, p.status), "level": priority_zh(p),
         "feature": _INBOX_FEATURE_SHOWN if is_inbox_rule(p) else FEATURE_ZH.get(p.feature, p.feature),
         "layout": LAYOUT_ZH.get(p.layout, p.layout),
         "stage": STAGE_ZH.get(p.stage, p.stage), "customer": p.customer,
         "source": SOURCE_ZH.get(p.source, p.source),
         "body": p.body[:300] + ("…" if len(p.body) > 300 else "")}
        for p in picked[:50]]})


def _rule_ids(conn, args: dict) -> tuple[list[int], str]:
    """ids 里只收公司库里的规则；混进了别的（知识页、不存在的编号）如实说。"""
    from bll.knowledge import store
    from bll.knowledge.model import RULE_KIND

    ids = _ids(args)
    if not ids:
        return [], "参数缺失：ids（整数列表）"
    marks = ",".join("?" * len(ids))
    try:
        rows = conn.execute(f"SELECT id, kind FROM {store.TABLE} WHERE id IN ({marks})", ids).fetchall()
    except Exception as exc:  # noqa: BLE001
        return [], store._trouble(exc, "读不出这几条")          # noqa: SLF001 - 同包口径的那句人话
    ok = [int(r["id"]) for r in rows if str(r["kind"] or "") == RULE_KIND]
    bad = [i for i in ids if i not in ok]
    if bad:
        return [], f"编号 {'、'.join(map(str, bad))} 不是规则库里的规则（知识页用 kb_page_* 那几个工具）。"
    return ok, ""


def skill_confirm(conn, args: dict) -> str:
    """待确认 → 已确认（开始约束 AI）。要「审核确认」。

    确认之前看一眼本机缓存里 AI 查冲突的结果（2026-10-04：对话这条确认路原先一眼都不看冲突）：
    `conflicts.cached_report` 只读缓存、不调模型；这一批查过、这几条有冲突的不确认，说出和谁打架；
    这一批没查过照确认，并写一句「这一批还没让 AI 查过冲突」。「同一条规则的两个版本」由 store 那道闸拦。
    收件规则不在 AI 那一批里（它们之间的冲突由程序查、store 确认时拦说法相反的）：只确认收件规则时不说那一句。"""
    from bll.knowledge import conflicts, store
    from bll.knowledge.sources import current_owner_name

    ids, why = _rule_ids(conn, args)
    if why:
        return why
    report = None
    titles: dict[str, str] = {}
    waiting: set[str] = set()
    try:
        pending, existing, _why = conflicts.gather(conn, current_owner_name())
        titles = {p.id: p.title for p in existing + pending}
        waiting = {p.id for p in pending}
        report = conflicts.cached_report(pending, existing)
    except Exception as exc:  # noqa: BLE001 - 看不了缓存就当没查过，照确认并说出来
        import sys

        print(f"[rule-conflicts] 对话里确认前读缓存出错: {exc!r}", file=sys.stderr, flush=True)
    held: list[str] = []
    ok_ids: list[int] = []
    for i in ids:
        # 只拦待确认的：已经生效的那条出现在别人的冲突里，确认它一遍什么都不变
        hits = report.for_page(f"db:{i}") if report is not None and report.ok and f"db:{i}" in waiting else []
        if not hits:
            ok_ids.append(i)
            continue
        c = hits[0]
        other = titles.get(c.old_id if c.new_id == f"db:{i}" else c.new_id, "另一条规则")
        held.append(f"编号 {i}「{titles.get(f'db:{i}', '')}」没确认：AI 查过这一批，它和「{other}」{c.kind}——{c.why}")
    parts: list[str] = []
    if ok_ids:
        parts.append(store.set_status(conn, ok_ids, "confirmed", updated_by=_who()))
    parts += [h + "。" for h in held]
    # 读缓存那一步出了错（report 是 None）就说不准是哪几条，照说；读成了而这几条都不在 AI 那一批（收件规则）就不说
    if report is None or (not report.ok and any(f"db:{i}" in waiting for i in ids)):
        parts.append("这一批还没让 AI 查过冲突。")
    return " ".join(p for p in parts if p)


def skill_delete(conn, args: dict) -> str:
    """删规则（只在维护模式里给看）。要「维护 AI 规则」。随程序发的规则删不了，只能关掉（界面上）。"""
    from bll.knowledge import store

    ids, why = _rule_ids(conn, args)
    if why:
        return why
    return store.delete_pages(conn, ids, updated_by=_who())


def skill_update(conn, args: dict) -> str:
    """改一条规则（只改给到的字段，改完退回待确认）。要「维护 AI 规则」。

    `id` 是整数 = 公司库里的那一条；是 `shipped:…` / `local:…` 那一串 = 随程序发的（或本机文件里的）
    那一条——它的原件在应用里改不了，照界面上的做法**另存一条同 slug 的**（待确认），确认之后盖住它。
    收件规则不改，也不许把一条规则改成收件规则（文件头最后一条）。"""
    from bll.knowledge import store
    from bll.knowledge.model import RULE_KIND, is_inbox_page, split_terms

    raw = args.get("id")
    page = None
    page_id = None
    if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
        page_id = int(raw)
        try:
            row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id = ?", (page_id,)).fetchone()
        except Exception as exc:  # noqa: BLE001
            return store._trouble(exc, "读不出这一条")           # noqa: SLF001
        if row is None:
            return f"没有编号为 {page_id} 的规则。"
        page = store.row_to_page(row)
    elif isinstance(raw, str) and raw.strip():
        rules, _why = _all_rules(conn)
        page = next((p for p in rules if p.id == raw.strip()), None)
        if page is None:
            return f"规则库里没有「{raw}」这一条（skill_list 里 id 那一格写的是什么就传什么）。"
    else:
        return "参数缺失：id（公司库里的是整数，随程序发的是 shipped:… 那一串）"
    if page.kind != RULE_KIND:
        return f"「{page.title}」不是规则（知识页用 kb_page_update）。"
    if is_inbox_page(page):
        return _inbox_refused("改")
    for key in ("title", "body", "feature", "layout", "stage", "customer"):
        value = str(args.get(key) or "").strip()
        if value:
            setattr(page, key, value)
    if args.get("match_terms") is not None:
        page.match_terms = split_terms(args.get("match_terms") or "")
    if args.get("severity") or args.get("priority"):
        page.priority = _rule_priority(args, int(page.priority or 2))
    if is_inbox_page(page):
        return _inbox_refused("改")
    if page_id is not None:
        _ok, said = store.update_page(conn, page_id, page, updated_by=_who())
        return said
    # 文件里的规则：另存一条同 slug 的公司共享规则盖住它（确认之后生效）。同一个位置上已经有一行库里的就不另存 -2，
    # 照那一行说一句（`store.add_file_edit`，2026-10-04 复核：同一条改两遍原先平白多出一对「两个版本」）
    page.owner, page.status, page.source = "", "pending", "db"
    page.source_ref = f"对话里改{'随程序发的' if page.id.startswith('shipped:') else '本机文件里的'} {page.id}"
    page.db_id = None
    _ok, said = store.add_file_edit(conn, page, updated_by=_who())
    return said


def kb_page_update(conn, args: dict) -> str:
    """改一页（只改给到的字段）。改完退回待确认。要「维护知识库」。收件规则不改（文件头最后一条）。"""
    from bll.knowledge import store
    from bll.knowledge.model import is_inbox_page, split_terms

    try:
        page_id = int(args.get("id"))
    except (TypeError, ValueError):
        return "参数缺失：id（整数）"
    try:
        row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id = ?", (page_id,)).fetchone()
    except Exception as exc:  # noqa: BLE001
        return store._trouble(exc, "读不出这一页")        # noqa: SLF001 - 同包口径的那句人话
    if row is None:
        return f"没有编号为 {page_id} 的页。"
    page = store.row_to_page(row)
    if is_inbox_page(page):
        return _inbox_refused("改")
    for key in ("title", "body", "feature"):
        value = str(args.get(key) or "").strip()
        if value:
            setattr(page, key, value)
    if args.get("match_terms") is not None:
        page.match_terms = split_terms(args.get("match_terms") or "")
    if is_inbox_page(page):
        return _inbox_refused("改")
    _ok, said = store.update_page(conn, page_id, page, updated_by=_who())
    return said


def kb_page_hide(conn, args: dict) -> str:
    """关掉几页（不再发给 AI，能恢复）。要「维护知识库」。"""
    from bll.knowledge import store

    ids = _ids(args)
    if not ids:
        return "参数缺失：ids（整数列表）"
    return store.set_status(conn, ids, "hidden", updated_by=_who())


def _page_ids(conn, args: dict) -> tuple[list[int], str]:
    """ids 里只收公司知识的页（照 `_rule_ids` 反过来写）：混进了规则如实说、一条都不动。

    2026-10-04：普通会话里有「审核确认」的人用 kb_page_confirm 就能确认规则（它原先不分类型），
    绕过了「确认规则只在维护模式」，也绕过了确认规则前看冲突那一眼（skill_confirm）。"""
    from bll.knowledge import store
    from bll.knowledge.model import RULE_KIND

    ids = _ids(args)
    if not ids:
        return [], "参数缺失：ids（整数列表）"
    marks = ",".join("?" * len(ids))
    try:
        rows = conn.execute(f"SELECT id, kind FROM {store.TABLE} WHERE id IN ({marks})", ids).fetchall()
    except Exception as exc:  # noqa: BLE001
        return [], store._trouble(exc, "读不出这几页")          # noqa: SLF001 - 同包口径的那句人话
    rules = [int(r["id"]) for r in rows if str(r["kind"] or "") == RULE_KIND]
    if rules:
        return [], (f"编号 {'、'.join(map(str, rules))} 是 AI 规则，没有确认"
                    "（规则用 skill_confirm（维护模式））。")
    return ids, ""


def kb_page_confirm(conn, args: dict) -> str:
    """待确认 → 已确认（开始发给 AI）。要「审核确认」。只收公司知识的页，规则用 skill_confirm（维护模式）。"""
    from bll.knowledge import store

    ids, why = _page_ids(conn, args)
    if why:
        return why
    return store.set_status(conn, ids, "confirmed", updated_by=_who())


# ---------------------------------------------------------------- 记录库

def kb_update(conn, args: dict) -> str:
    """改记录库的一条（只改给到的字段，页面绑定原样保留）。要「维护知识库」。"""
    from bll.store import kb_entries

    try:
        entry_id = int(args.get("id"))
    except (TypeError, ValueError):
        return "参数缺失：id（整数）"
    row = conn.execute("SELECT id, kind, title, body, action_json FROM kb_entries WHERE id = ?",
                       (entry_id,)).fetchone()
    if row is None:
        return f"没有编号为 {entry_id} 的条目。"
    kind = str(args.get("kind") or row["kind"] or "note").strip()
    if kind not in ("note", "action"):
        return "kind 只能是 note（知识条目）或 action（常用功能）"
    title = str(args.get("title") or row["title"] or "").strip()
    body = str(args.get("body") or row["body"] or "").strip()
    _ok, said = kb_entries.update(conn, entry_id, kind, title, body, str(row["action_json"] or ""))
    return said


def kb_confirm(conn, args: dict) -> str:
    """记录库里待确认的提议 → 生效。要「审核确认」。"""
    from bll.store import kb_entries

    ids = _ids(args)
    if not ids:
        return "参数缺失：ids（整数列表）"
    return kb_entries.confirm(conn, ids)
