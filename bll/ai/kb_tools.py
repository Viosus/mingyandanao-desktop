"""对话里维护公司知识的工具（2026-09-29，知识库维护权限按人按公司分发）。

由来：用户 2026-09-29「现在用户能不能通过 ai 会话窗口维护知识库？」——在此之前对话里**一个公司知识的工具都没有**，
AI 只是被动收到装配好的几页。（记录库 / 常用功能那两个 `kb_update` / `kb_confirm` 2026-10-08 随常用功能删了。）登记在 `bll/ai/tools.TOOLS`，这里只放处理函数
（`tools.py` 已经一千多行，同 `file_tools.py` 的分法）。

口径：
- 写操作一律 `readonly=False`，过确认卡片；**权限的判据在 bll 那一层**（`bll/knowledge/store` 调 `bll/auth/caps.py`），这里不另判一份。工具上的 `requires_cap` 只是让模型在出卡片之前就知道做不了。
- 提议人人可：`kb_page_propose` 存成待确认、公司共享。
- **AI 不能删**（2026-09-04 用户第 6 条，`tests/test_ai_no_delete.py` 锁着）：公司知识给的是「关掉」
  （状态改成已关掉，能恢复）；要删回界面上由有权限的人删。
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


# ---------------------------------------------------------------- AI 规则（2026-09-30；2026-10-09 起读写规则中心）
# 工具名沿用 skill_*（提示词、确认卡上的中文名、维护模式的口令都按它写着）。2026-10-09 起读写的是规则中心
# （`bll/rules/store.py`，一条规则一个身份、按版本只增不改）+ 随程序发的那几条（`config/prompt_knowledge_rules.md`）。
# **编号是字串**：生效 / 关掉的那一行 `rule:N`，等审的那一版 `ver:N`，本机文件里的 `local:…`；老的整数编号按 `rule:N` 认。
# 随程序发的那几条（`shipped:…`）2026-10-12 起是程序规则：不在 skill_list 里，交来它的编号一律回 `_HARD_REFUSED`。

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
    """规则库的全册：本机文件里的 + 规则中心里的。库里**生效或关掉**的那一条盖住文件里同 slug 的；
    等审的改法不盖（它还没生效，文件里那一条一直在生效，同知识库那一页的口径）。
    **程序规则（随程序发的那几条）不在里面**（2026-10-12 用户「不予显示」，`model.is_hard_rule`）：改不了、关不掉，
    同「AI 规矩」页签那一份列表。"""
    from bll.knowledge.model import is_hard_rule, is_rule
    from bll.knowledge.sources import current_owner_name, load_shipped
    from bll.rules import store as rules_store

    files, _problems = load_shipped()
    got, why = rules_store.list_entries(conn, owner=current_owner_name(), limit=500)
    keys = {(p.owner, p.slug) for p in got if p.status in ("confirmed", "hidden")}
    return [p for p in files if is_rule(p) and not is_hard_rule(p) and (p.owner, p.slug) not in keys] + got, why


#: 模型交来随程序发的那几条的编号（`shipped:…`，老会话里 skill_list 摆过）时回给它的那句（只给模型看，不上屏）
_HARD_REFUSED = ("{ref} 是程序规则（随程序发给每一家厂的通用写法），不在规则库里，改不了、关不掉、删不了。"
                 "要换一种写法就新提一条本厂规则（skill_propose，不给 rule_id）：本厂的规则和程序规则说法不一样时，"
                 "转格式那一趟以本厂的为准；只有「原文没有的填 null」「钱与面积由程序算」「提货方式只在原文明说时才填」"
                 "「合同号原件没有就填 null」这几条推不翻。")


def _ref_of(raw) -> str:
    """模型交来的编号 → 规则中心认的编号。整数（老说法）当 `rule:N`；字串原样（去空白）。"""
    if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
        return f"rule:{int(raw)}"
    return str(raw or "").strip()


def _refs(args: dict) -> list[str]:
    raw = args.get("ids")
    if isinstance(raw, (int, str)):
        raw = [raw]
    return [r for r in (_ref_of(x) for x in raw or []) if r]


def _base_page(conn, raw):
    """`rule_id` 那一格 → (改的是哪一条的 Page, 认不出时那一句)。空 = 新提一条，回 (None, "")。"""
    from bll.rules import store as rules_store

    if raw in (None, ""):
        return None, ""
    ref = _ref_of(raw)
    if ref.startswith("shipped:"):
        return None, _HARD_REFUSED.format(ref=ref)
    if ref.startswith("local:"):
        files, _why = _all_rules(conn)
        hit = next((p for p in files if p.id == ref), None)
        if hit is None:
            return None, f"规则库里没有「{ref}」这一条（skill_list 里 id 那一格写的是什么就传什么）。"
        return hit, ""
    try:
        page = rules_store.page_of(conn, ref)
    except Exception as exc:  # noqa: BLE001
        return None, rules_store._trouble(exc, "读不出这一条")            # noqa: SLF001
    if page is None:
        return None, f"没有编号为 {ref} 的规则。"
    return page, ""


def skill_check(conn, args: dict, ctx=None) -> str:
    """规则助手交之前先查一份草稿（只读，2026-10-09 规则中心第 ⑧ 件，`bll/rules/assistant.check`）：
    和已有的、等审的规则、程序护栏一起体检一遍（一次模型调用，不写缓存）；像「原件没写就补缺省值」的附上程序执行的规则
    那份类型目录；带了程序参数的当场校验。交回的是给模型看的一份 JSON。"""
    from bll.knowledge.sources import current_owner_name
    from bll.rules import assistant

    if not str(args.get("body") or "").strip() and str(args.get("enforce") or "") != "program":
        return "参数缺失：body（规则正文）"
    base, why = _base_page(conn, args.get("rule_id"))
    if why:
        return why
    got = assistant.check(conn, args, current_owner_name(), base=base,
                          should_stop=getattr(ctx, "should_stop", None))
    checked = getattr(ctx, "checked", None)
    if checked is not None and not {"程序规则的参数对不上", "说明", "用在哪对不上"} & set(got):
        # 查过的这一份记下来，chat_service 弹确认卡之前按它认「交的是不是查过的那一份」（体检没跑成也算查过：
        # 模型连不上时不能把交规则这条路一起堵死，没跑成那句已经交回去让它照实说）
        checked.add(assistant.draft_key(args))
    return _dump(got)


def skill_propose(conn, args: dict, ctx=None) -> str:
    """提议一条规则（公司共享、待确认，确认之前不发给 AI）。人人可。`ctx` 带着是哪次会话哪一轮提的。
    给了 `rule_id` 就是给那一条交一份改法（人人可，确认之前生效的那一版不动）；没给「用在哪」「阶段」的照那一条原来的
    （`assistant.with_base_scope`）。对话里交之前必须用 `skill_check` 查过同一份草稿，拦在 chat_service 弹确认卡之前。
    收件规则不收（文件头最后一条）：「适用」写着收件核对、正文首行是「收件规则」、命中词带那个记号，任一样都不收。

    2026-10-09 规则中心第 ⑧ 件：`enforce=program` + `type` + `params` = 程序执行的规则（参数由程序校验、正文由程序按参数写，
    不发给模型，`bll/rules/program.py`）；`source_text` = 用户自己的原话，**逐字在这段对话的用户发言里找得到才存**
    （`assistant.said_by_user`），只留档、不发给模型。"""
    from bll.knowledge.model import RULE_KIND, Page, is_inbox_page, slugify
    from bll.rules import assistant
    from bll.rules import store as rules_store

    program_rule = str(args.get("enforce") or "") == "program"
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not program_rule and (not title or not body):
        return "参数缺失：title 与 body 都必填"
    base, why = _base_page(conn, args.get("rule_id"))
    if why:
        return why
    args = assistant.with_base_scope(args, base)
    page = Page(slug=slugify(title), title=title or "程序执行的规则", body=body or "（由程序按参数写）",
                feature=str(args.get("feature") or assistant.DEFAULT_FEATURE).strip() or assistant.DEFAULT_FEATURE,
                layout=str(args.get("layout") or "any").strip() or "any",
                stage=str(args.get("stage") or "global").strip() or "global",
                kind=RULE_KIND, priority=_rule_priority(args), owner="", status="pending",
                source="db", source_ref=str(getattr(ctx, "source_ref", "") or "对话里提议"))
    if is_inbox_page(page):
        return _inbox_refused("交")
    if program_rule:
        params = args.get("params") if isinstance(args.get("params"), dict) else {}
        page.extra = {"enforce": "program", "type_code": str(args.get("type") or "when_missing"),
                      "params": dict(params)}
    if base is not None and getattr(base, "source", "") == "local":
        page.slug = base.slug
    wanted = str(args.get("source_text") or "").strip()
    source_text = assistant.said_by_user(conn, getattr(ctx, "session_id", 0), wanted) if wanted else ""
    ok, said, _ref = rules_store.propose(conn, page, base=base, updated_by=_who(), source_text=source_text)
    if ok and wanted and not source_text:
        said += " 原话没在这段对话里找到，没存原话。"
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
    """规则库的全册（按适用 / 阶段 / 状态 / 关键词筛）。只读。收件规则标明「程序判缺用」（文件头最后一条）。
    等审的改法单列一行（id 是 `ver:N`）并写明它改的是哪一条。"""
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
              and (not keyword or keyword in (p.title + p.body))]
    head = {"count": len(picked)}
    if why:
        head["公司库"] = why
    if not picked:
        return _dump({**head, "rules": [], "说明": "没有匹配的规则"})
    out = []
    for p in picked[:50]:
        extra = p.extra or {}
        row = {"id": p.id, "title": p.title,
               "status": STATUS_ZH.get(p.status, p.status), "level": priority_zh(p),
               "feature": _INBOX_FEATURE_SHOWN if is_inbox_rule(p) else FEATURE_ZH.get(p.feature, p.feature),
               "layout": LAYOUT_ZH.get(p.layout, p.layout),
               "stage": STAGE_ZH.get(p.stage, p.stage),
               "source": SOURCE_ZH.get(p.source, p.source),
               "body": p.body[:300] + ("…" if len(p.body) > 300 else "")}
        if str(p.id).startswith("ver:") and extra.get("live_version_id"):
            row["改的是"] = f"rule:{p.db_id}"
        if extra.get("enforce") == "program":
            row["怎么执行"] = "程序执行（不发给 AI）"
        out.append(row)
    return _dump({**head, "rules": out})


def skill_confirm(conn, args: dict) -> str:
    """等审的那一版 → 生效（开始约束 AI）。要「审核确认」。

    确认之前看一眼本机缓存里的规则体检（`bll/rules/audit.cached`：只读缓存、不调模型；体检看的是已生效的、等审的、
    规则推翻不了的护栏一起）：这几条有还没判过「不算冲突」的问题就不确认，说出和谁打架；这一批没体检过照确认，
    并写一句「这一批规则还没让 AI 体检过」。收件规则不在体检那一批里（程序另查、确认时拦说法相反的）。"""
    from bll.knowledge.sources import current_owner_name
    from bll.rules import audit
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格：ver:N 或 rule:N）"
    held: list[str] = []
    ok_refs: list[str] = []
    checked = False
    try:
        live, pending, _why = audit.gather(conn, current_owner_name())
        report = audit.cached(live, pending)
        dismissed, _dwhy = rules_store.dismissed_keys(conn)
        guards = audit.guardrails()
        titles = {p.id: p.title for p in live + pending}
        titles.update({g.code: "程序护栏：" + g.text for g in guards})
        pending_by_rule = {f"rule:{p.db_id}": p.id for p in pending}
        open_ = audit.open_findings(report, live + pending, guards, dismissed) if report.ok else []
        checked = report.ok
    except Exception as exc:  # noqa: BLE001 - 看不了缓存就当没体检过，照确认并说出来
        import sys

        print(f"[rule-audit] 对话里确认前读缓存出错: {exc!r}", file=sys.stderr, flush=True)
        open_, titles, pending_by_rule = [], {}, {}
    for ref in refs:
        ver = pending_by_rule.get(ref, ref)
        hits = [f for f in open_ if ver in (f.a, f.b)]
        if not hits:
            ok_refs.append(ref)
            continue
        f = hits[0]
        other = titles.get(f.b if f.a == ver else f.a, "另一条规则")
        held.append(f"{ref}「{titles.get(ver, '')}」没确认：AI 体检过这一批，它和「{other}」{f.kind}——{f.why}")
    # 收件规则不在体检那一批里（`audit.gather`）：这一次只确认收件规则（或编号都对不上）时，「还没体检过」那句与它们无关
    prompted = [r for r in ok_refs if _is_prompt_rule(conn, r)]
    parts: list[str] = []
    if ok_refs:
        parts.append(rules_store.confirm(conn, ok_refs, updated_by=_who()))
    parts += [h + "。" for h in held]
    if not checked and prompted:
        parts.append("这一批规则还没让 AI 体检过。")
    return " ".join(p for p in parts if p)


def _is_prompt_rule(conn, ref: str) -> bool:
    """这个编号是不是一条发给模型的规则（在规则中心里、不是收件规则）。读不出当是：宁可多说一句「还没体检过」。"""
    from bll.knowledge.model import is_inbox_page
    from bll.rules import store as rules_store

    try:
        page = rules_store.page_of(conn, ref)
    except Exception:  # noqa: BLE001
        return True
    return page is not None and not is_inbox_page(page)


def skill_delete(conn, args: dict) -> str:
    """删规则（只在维护模式里给看）。要「维护 AI 规则」。`ver:N` = 撤回那一份等审的改法；随程序发的删不了，只能关掉。"""
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格）"
    hard = next((r for r in refs if r.startswith("shipped:")), "")
    if hard:
        return _HARD_REFUSED.format(ref=hard)
    if any(r.startswith("local:") for r in refs):
        return "本机文件里的规则删不了（界面上能关掉）。"
    return rules_store.delete(conn, refs, updated_by=_who())


def skill_update(conn, args: dict) -> str:
    """改一条规则（只改给到的字段）：交一份新的改法，确认之前生效的那一版不动。要「维护 AI 规则」。

    `id`：skill_list 里 id 那一格——`rule:N` / `ver:N`（老的整数当 `rule:N`）= 规则中心里的那一条；
    `local:…` = 本机文件里的那一条，交一份它在这家公司的改法，确认之后盖住它。
    `shipped:…`（程序规则，2026-10-12）改不了。收件规则不改，也不许把一条规则改成收件规则（文件头最后一条）。"""
    from bll.knowledge.model import RULE_KIND, is_inbox_page
    from bll.rules import store as rules_store

    ref = _ref_of(args.get("id"))
    if not ref:
        return "参数缺失：id（skill_list 里 id 那一格）"
    if ref.startswith("shipped:"):
        return _HARD_REFUSED.format(ref=ref)
    if ref.startswith("local:"):
        files, _why = _all_rules(conn)
        page = next((p for p in files if p.id == ref), None)
        if page is None:
            return f"规则库里没有「{ref}」这一条（skill_list 里 id 那一格写的是什么就传什么）。"
    else:
        try:
            page = rules_store.page_of(conn, ref)
        except Exception as exc:  # noqa: BLE001
            return rules_store._trouble(exc, "读不出这一条")           # noqa: SLF001
        if page is None:
            return f"没有编号为 {ref} 的规则。"
    if page.kind != RULE_KIND:
        return f"「{page.title}」不是规则（知识页用 kb_page_update）。"
    if is_inbox_page(page):
        return _inbox_refused("改")
    for key in ("title", "body", "feature", "layout", "stage"):
        value = str(args.get(key) or "").strip()
        if value:
            setattr(page, key, value)
    if args.get("severity") or args.get("priority"):
        page.priority = _rule_priority(args, int(page.priority or 2))
    if is_inbox_page(page):
        return _inbox_refused("改")
    if ref.startswith("local:"):
        page.owner, page.status = "", "pending"
        page.source_ref = f"对话里改本机文件里的 {ref}"
        page.db_id = None
        _ok, said = rules_store.add_file_edit(conn, page, updated_by=_who())
        return said
    page.status = "pending"
    _ok, said = rules_store.update_page(conn, ref, page, updated_by=_who())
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
