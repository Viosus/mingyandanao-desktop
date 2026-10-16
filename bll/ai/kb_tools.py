"""对话里维护公司知识的工具（2026-09-29，知识库维护权限按人按公司分发）。

由来：用户 2026-09-29「现在用户能不能通过 ai 会话窗口维护知识库？」——在此之前对话里**一个公司知识的工具都没有**，
AI 只是被动收到装配好的几页。（记录库 / 常用功能那两个 `kb_update` / `kb_confirm` 2026-10-08 随常用功能删了。）登记在 `bll/ai/tools.TOOLS`，这里只放处理函数
（`tools.py` 已经一千多行，同 `file_tools.py` 的分法）。

口径：
- 写操作一律 `readonly=False`，过确认卡片；**权限的判据在 bll 那一层**（`bll/knowledge/store` 调 `bll/auth/caps.py`），这里不另判一份。工具上的 `requires_cap` 只是让模型在出卡片之前就知道做不了。
- 提议人人可：`kb_page_propose` 存成待确认、公司共享。
- **删除放开了**（2026-10-14 用户「删除要放开到所有，可以推翻 9.04 的那一条，用户确定就行」）：原先「AI 不能删」，
  公司知识只给「关掉」。现在 `kb_page_delete` / `skill_delete` 都在普通对话里，每次都过确认卡片（readonly=False），
  权限照界面同一道闸（`bll/knowledge/store` / `bll/rules/store` 调 `bll/auth/caps.py`）。
- **普通对话里能确认规则**（同日拍板「普通对话里有审核权限的人可以直接确认规则」）：`skill_confirm` / `skill_reject` /
  `skill_reopen` 要「审核确认」、`skill_update` / `skill_close` / `skill_delete` 要「维护 AI 规则」，不再要维护模式对话；
  `skill_propose` 带 `confirm_now` 时有审核权限的人一张卡交完就生效，带 `mine` 记成「我自己」的规则（不用审核，同 10-08 口径）。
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

#: kb_page_search 一次最多列几页；kb_page_get 一次最多交多少字正文（参考资料一页能有几万字，分段取）
_PAGE_LIST_CAP = 100
_PAGE_TEXT_CAP = 8000


def _int_arg(args: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        n = int(args.get(key) if args.get(key) not in (None, "") else default)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _file_knowledge(keyword: str, status: str) -> list:
    """知识文件里的页（随程序发的、本机数据盘上的；规则与用户记忆不算）。公司库里同 (归属, slug) 的那一行盖住它，
    由调用方去重。关键词按标题 / 正文 / 命中词逐字找（同库里那条 LIKE 的口径）。"""
    from bll.knowledge.model import MEMORY_KIND, RULE_KIND
    from bll.knowledge.sources import load_shipped

    try:
        files, _problems = load_shipped()
    except Exception:  # noqa: BLE001 - 文件读不出就只列库里的
        return []
    out = []
    for p in files:
        if p.kind in (RULE_KIND, MEMORY_KIND):
            continue
        if status and p.status != status:
            continue
        if keyword and keyword not in (p.title + p.body + "".join(p.match_terms or ())):
            continue
        out.append(p)
    return out


def _page_row(p, snippet: int = 300) -> dict:
    from bll.knowledge.model import FEATURE_ZH, KIND_ZH, SOURCE_ZH, STATUS_ZH

    body = p.body or ""
    return {"id": p.db_id if p.db_id is not None else p.id, "title": p.title,
            "status": STATUS_ZH.get(p.status, p.status), "kind": KIND_ZH.get(p.kind, p.kind),
            "feature": FEATURE_ZH.get(p.feature, p.feature), "owner": _owner_zh(p.owner),
            "source": SOURCE_ZH.get(p.source, p.source), "字数": len(body),
            "body": body[:snippet] + ("…" if len(body) > snippet else "")}


def kb_page_search(conn, args: dict) -> str:
    """按关键词查公司知识的页：公司库里的 + 知识文件里的（随程序发的、本机文件）。只读。**不含规则**——规则用 skill_list。
    2026-10-14：原先只列公司库里的、一次最多 20 页，看不全；现在能翻页（`offset`），正文全文用 kb_page_get。"""
    from bll.knowledge import store
    from bll.knowledge.sources import current_owner_name

    keyword = str(args.get("keyword") or "").strip()
    status = str(args.get("status") or "").strip()
    limit = _int_arg(args, "limit", 20, 1, _PAGE_LIST_CAP)
    offset = _int_arg(args, "offset", 0, 0, 100000)
    pages, why = store.list_pages(conn, owner=current_owner_name(), keyword=keyword, status=status,
                                  rules=False, limit=5000)
    keys = {(p.owner, p.slug) for p in pages}
    files = [p for p in _file_knowledge(keyword, status) if (p.owner, p.slug) not in keys]
    every = list(pages) + files
    if not every:
        if why:
            return why
        return "公司知识里没有相关的页" if keyword else "公司知识里还没有页"
    shown = every[offset:offset + limit]
    out = {"count": len(every), "这次列的是": f"第 {offset + 1}～{offset + len(shown)} 页" if shown else "没有了",
           "pages": [_page_row(p) for p in shown],
           "说明": "正文只列了开头；要看全文用 kb_page_get 传 id。"}
    if offset + len(shown) < len(every):
        out["后面还有"] = f"{len(every) - offset - len(shown)} 页，接着列传 offset={offset + len(shown)}"
    if why:
        out["公司库"] = why
    return _dump(out)


def _find_page(conn, raw):
    """kb_page_get / 预览用：整数 = 公司库里的那一页；字串 = 知识文件里的那一页（kb_page_search 列出来的 id）。
    返回 (Page 或 None, 找不到时那一句)。"""
    from bll.knowledge import store

    text = str(raw if raw is not None else "").strip()
    if not text:
        return None, "参数缺失：id（kb_page_search 列出来的 id）"
    if text.isdigit():
        try:
            row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id = ?", (int(text),)).fetchone()
        except Exception as exc:  # noqa: BLE001
            return None, store._trouble(exc, "读不出这一页")       # noqa: SLF001
        if row is None:
            return None, f"没有编号为 {text} 的页。"
        return store.row_to_page(row), ""
    hit = next((p for p in _file_knowledge("", "") if p.id == text), None)
    if hit is None:
        return None, f"公司知识里没有「{text}」这一页。"
    return hit, ""


def kb_page_get(conn, args: dict) -> str:
    """读公司知识的一页全文（2026-10-14 用户「可否查询所有公司知识」：原先只看得到前 300 字）。只读。
    一次最多交 `_PAGE_TEXT_CAP` 字，长的（参考资料一页能有几万字）按 `offset` 接着取。"""
    from bll.knowledge.model import RULE_KIND

    page, why = _find_page(conn, args.get("id"))
    if page is None:
        return why
    if page.kind == RULE_KIND:
        return f"「{page.title}」是 AI 规则，用 skill_get 看。"
    body = page.body or ""
    offset = _int_arg(args, "offset", 0, 0, max(0, len(body)))
    part = body[offset:offset + _PAGE_TEXT_CAP]
    row = _page_row(page, snippet=0)
    row.pop("body", None)
    row["正文"] = part
    end = offset + len(part)
    if end < len(body):
        row["后面还有"] = f"{len(body) - end} 字，接着读传 offset={end}"
    if offset:
        row["这次从第几个字起"] = offset + 1
    if page.match_terms:
        row["命中词"] = "、".join(page.match_terms)
    if page.customer:
        row["客户"] = page.customer
    return _dump(row)


def kb_page_delete(conn, args: dict) -> str:
    """删公司知识的几页（2026-10-14 删除放开：过确认卡片；权限照界面那道闸，公司共享的要「维护知识库」，
    自己的个人页不拦）。只删公司库里的页——知识文件里的（随程序发的、本机文件）删不了，只能关掉。"""
    from bll.knowledge import store

    ids = _ids(args)
    if not ids:
        return "参数缺失：ids（公司库里那几页的编号，整数）"
    return store.delete_pages(conn, ids, updated_by=_who())


def preview_kb_page_delete(conn, args: dict) -> list[str]:
    """确认卡上摆的那几行：删的是哪几页、删了找不回来。查不到返回空列表，不拦确认。"""
    from bll.knowledge import store

    ids = _ids(args)
    if not ids:
        return []
    try:
        marks = ",".join("?" * len(ids))
        rows = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id IN ({marks})", ids).fetchall()
        pages = [store.row_to_page(r) for r in rows]
    except Exception:  # noqa: BLE001
        return []
    if not pages:
        return []
    names = "；".join(f"「{p.title}」（编号 {p.db_id}，{_owner_zh(p.owner)}）" for p in pages)
    return [f"动的是：删除公司知识 {len(pages)} 页：{names}", "删掉之后：找不回来"]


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
    # 这段对话里放进来的单据（2026-10-16「规则学习」第 ④ 件）：草稿里带着它们上的原话就点出来（只提醒不拦）
    from bll.ai.rule_learn_tools import session_sample_paths

    got = assistant.check(conn, args, current_owner_name(), base=base,
                          should_stop=getattr(ctx, "should_stop", None),
                          samples=session_sample_paths(conn, ctx))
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

    from bll.knowledge.sources import current_owner_name

    program_rule = str(args.get("enforce") or "") == "program"
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not program_rule and (not title or not body):
        return "参数缺失：title 与 body 都必填"
    base, why = _base_page(conn, args.get("rule_id"))
    if why:
        return why
    # 「我自己」的规则（2026-10-14）：归属记成现在登录的这个人，提了就生效、只对他自己（`rules_store.propose` 认 owner）。
    # 改已有的那一条时归属照那一条的（公司共享的那一条交的改法还是公司的，要审核）。
    mine = _truthy(args.get("mine")) and base is None
    owner = ""
    if mine:
        owner = current_owner_name()
        if not owner:
            return "没登录公司账号，记不了「我自己」的规则（个人规则按账号记）。"
    elif base is not None:
        owner = str(getattr(base, "owner", "") or "")
    args = assistant.with_base_scope(args, base)
    page = Page(slug=slugify(title), title=title or "程序执行的规则", body=body or "（由程序按参数写）",
                feature=str(args.get("feature") or assistant.DEFAULT_FEATURE).strip() or assistant.DEFAULT_FEATURE,
                layout=str(args.get("layout") or "any").strip() or "any",
                stage=str(args.get("stage") or "global").strip() or "global",
                kind=RULE_KIND, priority=_rule_priority(args), owner=owner, status="pending",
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
    ok, said, ref = rules_store.propose(conn, page, base=base, updated_by=_who(), source_text=source_text)
    if ok and wanted and not source_text:
        said += " 原话没在这段对话里找到，没存原话。"
    if ok and _truthy(args.get("confirm_now")) and str(ref).startswith("ver:"):
        # 有「审核确认」的人交完当场确认（2026-10-14 拍板「普通对话里有审核权限的人可以直接确认规则」）：
        # 只走 `rules_store.confirm` 那一条路（权限、收件规则、程序参数那几道闸一道不少），没权限时那一句照实接在后面。
        # 冲突在交之前已经由 skill_check 查过并告诉了用户（chat_service 拦着「没查过不许交」）
        _live, confirmed = rules_store.confirm_now(conn, ref, updated_by=_who())
        said = f"{said} {confirmed}"
    return said


def _truthy(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "是", "对")
    return bool(value)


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
    limit = _int_arg(args, "limit", 50, 1, _PAGE_LIST_CAP)
    offset = _int_arg(args, "offset", 0, 0, 100000)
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
    shown = picked[offset:offset + limit]
    for p in shown:
        extra = p.extra or {}
        row = {"id": p.id, "title": p.title,
               "status": STATUS_ZH.get(p.status, p.status), "level": priority_zh(p),
               "owner": "我自己" if p.owner else "公司共享",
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
    head["这次列的是"] = f"第 {offset + 1}～{offset + len(shown)} 条" if shown else "没有了"
    head["说明"] = "正文只列了开头；要看全文用 skill_get 传 id。"
    if offset + len(shown) < len(picked):
        head["后面还有"] = f"{len(picked) - offset - len(shown)} 条，接着列传 offset={offset + len(shown)}"
    return _dump({**head, "rules": out})


def skill_get(conn, args: dict) -> str:
    """读一条规则的全文（2026-10-14 用户「可否查询所有 AI 规矩」：skill_list 只给前 300 字）。只读。
    等审的改法与生效的那一版都在时两份都给；程序执行的规则给参数。程序规则（`shipped:…`）不在规则库里。"""
    from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, priority_zh

    ref = _ref_of(args.get("id"))
    if not ref:
        return "参数缺失：id（skill_list 里 id 那一格）"
    if ref.startswith("shipped:"):
        return _HARD_REFUSED.format(ref=ref)
    rules, why = _all_rules(conn)
    hits = [p for p in rules if p.id == ref or (ref.startswith("rule:") and f"rule:{p.db_id}" == ref)]
    if not hits:
        return why or f"规则库里没有「{ref}」这一条（skill_list 里 id 那一格写的是什么就传什么）。"
    out = []
    for p in hits:
        extra = p.extra or {}
        row = {"id": p.id, "title": p.title, "status": STATUS_ZH.get(p.status, p.status),
               "level": priority_zh(p), "owner": "我自己" if p.owner else "公司共享",
               "feature": FEATURE_ZH.get(p.feature, p.feature), "layout": LAYOUT_ZH.get(p.layout, p.layout),
               "stage": STAGE_ZH.get(p.stage, p.stage), "source": SOURCE_ZH.get(p.source, p.source),
               "body": p.body}
        if getattr(p, "updated_by", ""):
            row["提议人 / 改的人"] = p.updated_by
        if extra.get("enforce") == "program":
            row["怎么执行"] = "程序执行（不发给 AI）"
            row["参数"] = extra.get("params") or {}
        out.append(row)
    return _dump(out[0] if len(out) == 1 else {"这一条有几份": len(out), "rules": out})


def skill_reject(conn, args: dict) -> str:
    """驳回等审的规则（新提的整条没了；给已有那一条交的改法驳回之后生效的那一版不动）。要「审核确认」。"""
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格：ver:N 或 rule:N）"
    hard = next((r for r in refs if r.startswith(("shipped:", "local:"))), "")
    if hard:
        return f"{hard} 不是等审的规则，驳回不了。"
    return rules_store.reject(conn, refs, updated_by=_who())


def skill_close(conn, args: dict) -> str:
    """关掉生效的规则（不再发给 AI，能重新打开）。要「维护 AI 规则」（自己的个人规则不拦）。
    本机文件里的那一条在这个位置上记一行「已关掉」（`close_file_rule`）。"""
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格）"
    hard = next((r for r in refs if r.startswith("shipped:")), "")
    if hard:
        return _HARD_REFUSED.format(ref=hard)
    said: list[str] = []
    local = [r for r in refs if r.startswith("local:")]
    if local:
        files, _why = _all_rules(conn)
        for ref in local:
            page = next((p for p in files if p.id == ref), None)
            if page is None:
                said.append(f"规则库里没有「{ref}」这一条。")
                continue
            _ok, one = rules_store.close_file_rule(conn, page, updated_by=_who())
            said.append(one)
    rest = [r for r in refs if not r.startswith("local:")]
    if rest:
        said.append(rules_store.close(conn, rest, updated_by=_who()))
    return " ".join(s for s in said if s)


def skill_reopen(conn, args: dict) -> str:
    """重新打开关掉的规则（那一版重新发给 AI）。要「审核确认」。"""
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格：rule:N）"
    return rules_store.reopen(conn, refs, updated_by=_who())


def _rule_titles(conn, refs) -> list[str]:
    """确认卡上点名用：编号 → 「标题」（编号）。查不到的照编号写。"""
    from bll.rules import store as rules_store

    out = []
    for ref in refs:
        try:
            page = rules_store.page_of(conn, ref)
        except Exception:  # noqa: BLE001
            page = None
        out.append(f"「{page.title}」（{ref}）" if page is not None else ref)
    return out


def preview_skill_ids(verb: str, tail: str = ""):
    """给几个按编号动规则的写工具造确认卡预览：「动的是：<verb> N 条规则：…」+ 可选的后果那一行。"""
    def preview(conn, args: dict) -> list[str]:
        refs = _refs(args)
        if not refs:
            return []
        try:
            names = _rule_titles(conn, refs)
        except Exception:  # noqa: BLE001
            return []
        lines = [f"动的是：{verb} {len(refs)} 条规则：" + "；".join(names)]
        if tail:
            lines.append(f"删掉之后：{tail}")
        return lines
    return preview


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
    """删规则（2026-10-14 起普通对话里也有，过确认卡片）。要「维护 AI 规则」（自己的个人规则不拦）。
    `ver:N` = 撤回那一份等审的改法；程序规则删不了。"""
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
    """改一条规则（只改给到的字段）：交一份新的改法，确认之前生效的那一版不动。要「维护 AI 规则」（2026-10-14 起普通对话里也有）。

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
    绕过了确认规则前看冲突那一眼（skill_confirm）。2026-10-14 起 skill_confirm 也在普通对话里了，这道分流照旧留着。"""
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
                    "（规则用 skill_confirm）。")
    return ids, ""


def kb_page_confirm(conn, args: dict) -> str:
    """待确认 → 已确认（开始发给 AI）。要「审核确认」。只收公司知识的页，规则用 skill_confirm。"""
    from bll.knowledge import store

    ids, why = _page_ids(conn, args)
    if why:
        return why
    return store.set_status(conn, ids, "confirmed", updated_by=_who())
