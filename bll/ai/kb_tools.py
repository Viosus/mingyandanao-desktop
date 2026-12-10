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
- **文件夹、标签与原件**（2026-11-08，知识库原件存进 OSS 知识分区 + 文件夹与标签，计划第七节）：用户 2026-11-07「需要一个用
  文件夹和 tag 分类的知识管理格式」。分类的唯一写入口是 `bll/knowledge/classify.py`（分类一个字都不写 `knowledge_pages`，
  不改哪一页进提示词），原件的判据在 `bll/knowledge/originals.py`。对话里：`kb_page_search` 按文件夹（含子文件夹）/ 标签找、
  每行带文件夹 / 标签 / 原件；`kb_page_get` 多交这三样（原件只交看得见的、带 file_id，读原件用 read_file）；`kb_folder_list` 看一棵树；
  `kb_folder_create` 新建（只新增、不弹卡）；`kb_folder_edit` 改名 / 删（弹卡）；`kb_page_classify` 放进文件夹、加去标签（弹卡）；
  `kb_file_import` 把对话里的文件存进知识库（只新增、不弹卡；认上已经导过的只报「已有」、一个字不写，`doc_digest.import_item(heal=False)`）。
  拍板 5（导入、新增时不让 AI 归类）：`kb_page_propose` 与 `kb_file_import` 都不收文件夹与标签，新页落「未分类」——用户在这句话里
  点名了放哪儿，模型接着调 `kb_page_classify`。带「段」（页签：公司知识 / 行业通识）的几个先过岗位那一段
  （`features.allowed('kb.'+段)`，与外协、看不到公司知识库同一道闸 `classify._base_refusal`），在 bll 这一层拒；
  `tools.TOOL_VIEW` 的 kb.hidden 与 `requires_cap` 在 chat_service 另拦。
- **按编号动页的老工具同一道闸**（2026-11-08 复核）：kb_page_get 读不到的页（别人的个人页、用户记忆、规则样本、岗位用不了
  那一段的页），kb_page_update / kb_page_hide / kb_page_confirm / kb_page_delete 也动不了，删除的确认卡上不摆它们的标题
  （`_db_pages_gate`；弹卡前 `precheck_kb_page_ids` 先拦一次）。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, as_list, file_said, int_list, listed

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


def _tag_hit(tags, keyword: str) -> bool:
    """关键词在这一页的标签里（不分大小写、全角半角，开头的「#」不算；同 `classify.tag_hit_refs` 的认法）。"""
    from bll.knowledge import classify

    want = classify.fold(classify.norm_tag(keyword))
    return bool(want) and any(want in classify.fold(t) for t in tags or ())


def _file_knowledge(keyword: str, status: str, *, tags_of=None) -> list:
    """知识文件里的页（随程序发的、本机数据盘上的；规则与用户记忆不算）。公司库里同 (归属, slug) 的那一行盖住它，
    由调用方去重。关键词按标题 / 正文 / 命中词逐字找（同库里那条 LIKE 的口径）；`tags_of(页) -> 标签`（2026-11-08，
    `classify.Shelf.tags_of`）给了，标签里含着这几个字的也算。"""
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
        if keyword and keyword not in (p.title + p.body + "".join(p.match_terms or ())) \
                and not (tags_of is not None and _tag_hit(tags_of(p), keyword)):
            continue
        out.append(p)
    return out


def _page_row(p, snippet: int = 300) -> dict:
    from bll.knowledge.model import FEATURE_ZH, SOURCE_ZH, STATUS_ZH, kind_zh

    body = p.body or ""
    return {"id": p.db_id if p.db_id is not None else p.id, "title": p.title,
            "status": STATUS_ZH.get(p.status, p.status), "kind": kind_zh(p),
            "feature": FEATURE_ZH.get(p.feature, p.feature), "owner": _owner_zh(p.owner),
            "source": SOURCE_ZH.get(p.source, p.source), "字数": len(body),
            "body": body[:snippet] + ("…" if len(body) > snippet else "")}


#: `section` 那一格（页签，= 文件夹的那两棵树）：键与中文名都认，不给 = 公司知识
_SECTION_WORDS = {"pages": "pages", "industry": "industry", "公司知识": "pages", "行业通识": "industry"}


def _given(raw) -> bool:
    """参数给没给（空串、空列表都算没给）。"""
    if raw is None:
        return False
    if isinstance(raw, (list, tuple)):
        return any(str(x if x is not None else "").strip() for x in raw)
    return bool(str(raw).strip())


def _section_arg(args: dict) -> tuple[str, str]:
    """`section` → (pages / industry, 认不出时那一句)。不给 = 公司知识。"""
    raw = str(args.get("section") or "").strip()
    if not raw:
        return "pages", ""
    sec = _SECTION_WORDS.get(raw) or _SECTION_WORDS.get(raw.lower())
    if sec is None:
        return "", f"section 只认 pages（公司知识）和 industry（行业通识），收到的是「{raw}」。"
    return sec, ""


def _section_refusal(section: str) -> str:
    """这一段（页签）这个人用不用得了：外协、看不到公司知识库、岗位用不了 `kb.<段>` 回那一句；空串 = 放行。
    判据只在 `classify._base_refusal`（分类写入口同一道闸），这里不另写一份。"""
    from bll.knowledge import classify

    try:
        return classify._base_refusal(section)                  # noqa: SLF001 - 同一道闸，不抄第二份
    except Exception as exc:  # noqa: BLE001 - 判不出就当用不了（往紧的方向错）
        print(f"[kb-tools] 判不出这一段能不能用: {exc!r}", file=sys.stderr, flush=True)
        return "判不出这个账号能不能用这一段"


def _open_sections() -> list[str]:
    """这个人用得了的那几段（公司知识 / 行业通识，照 `classify.SECTIONS` 的先后）。"""
    from bll.knowledge import classify

    return [s for s in classify.SECTIONS if not _section_refusal(s)]


def _listed(conn, keyword: str, status: str, shelf=None) -> tuple[list, str]:
    """kb_page_search / kb_folder_list 列的那一份：公司库里的（公司共享的 + 自己的；规则、用户记忆、规则样本不算）
    + 知识文件里的（库里同 (归属, slug) 的那一行盖住它）。关键词按标题 / 正文 / 客户 / 命中词找；`shelf`（`classify.load`
    读好的、ok 的）给了，**标签里含着这几个字的也算**（2026-11-08：标签在另一张表里，库里的页按编号补查 `store.pages_by_ids`，
    别人的个人页它照样不交）。返回 (页, 公司库读不出时那一句)。"""
    from bll.knowledge import store
    from bll.knowledge.sources import current_owner_name

    me = current_owner_name()
    got, why = store.list_pages(conn, owner=me, keyword=keyword, status=status, rules=False, limit=5000)
    pages = list(got)
    tagged = shelf is not None and getattr(shelf, "ok", False)
    if keyword and tagged and not why:
        have = {p.db_id for p in pages}
        extra = [int(r[3:]) for r in shelf.tag_hit_refs(keyword)
                 if r.startswith("db:") and r[3:].isdigit() and int(r[3:]) not in have]
        if extra:
            more, why = store.pages_by_ids(conn, extra, owner=me, status=status)
            if more:
                pages = sorted(pages + list(more), key=lambda p: (0 if p.status == "pending" else 1, -(p.db_id or 0)))
    keys = {(p.owner, p.slug) for p in pages}
    files = [p for p in _file_knowledge(keyword, status, tags_of=shelf.tags_of if tagged else None)
             if (p.owner, p.slug) not in keys]
    return pages + files, why


def _in_folder(shelf, pages, raw, sections) -> tuple[list, str, str]:
    """按文件夹筛（含它下面的子文件夹）：(留下的页, 那个文件夹摆给人看的写法, 哪棵树上都没有它时那一句)。
    路径在每一页自己那一棵树上认（公司知识与行业通识是两棵树，只认这个人用得了的那几棵）；「未分类」= 没放进任何文件夹的；
    「全部」= 不筛。"""
    from bll.knowledge import classify

    text = raw if isinstance(raw, (list, tuple)) else str(raw or "").strip()
    if text == classify.ALL_NAME:
        return list(pages), "", ""
    parts, why = (), ""
    if text != classify.NONE_NAME:
        parts, why = classify.split_path(text)
        if why:
            return [], "", why
    if not parts:
        return [p for p in pages if shelf.folder_of(p) == 0], classify.NONE_NAME, ""
    shown = classify.PATH_SEP.join(parts)
    found = {sec: shelf.resolve_path(sec, parts) for sec in sections}
    unders = {sec: shelf.subtree(fid) for sec, fid in found.items() if fid}
    if not unders:
        return [], shown, f"没有「{shown}」这个文件夹。"
    return [p for p in pages if shelf.folder_of(p) in unders.get(classify.section_of(p), set())], shown, ""


def kb_page_search(conn, args: dict) -> str:
    """按关键词查公司知识的页：公司库里的 + 知识文件里的（随程序发的、本机文件）。只读。**不含规则**——规则用 skill_list。
    2026-10-14：原先只列公司库里的、一次最多 20 页，看不全；现在能翻页（`offset`），正文全文用 kb_page_get。
    2026-11-08（计划第七节）：多收 `folder`（路径或「未分类」，含子文件夹）与 `tag`，关键词也认标签；每行多交「文件夹」「标签」
    （两张分类表没建时不交）与「原件」（原文件名与大小，没有、看不见写「未提供」，`originals.cell`）。
    岗位用不了的那一段（公司知识 / 行业通识）的页不列（`features.allowed('kb.'+段)`）。"""
    from bll.knowledge import classify, originals
    from bll.knowledge.listing import empty_fact
    from bll.knowledge.model import STATUS_ZH

    sections = _open_sections()
    if not sections:
        return f"{_section_refusal('pages')}，没有查。"
    keyword = str(args.get("keyword") or "").strip()
    status = str(args.get("status") or "").strip()
    tag = str(args.get("tag") or "").strip()
    folder = args.get("folder")
    limit = _int_arg(args, "limit", 20, 1, _PAGE_LIST_CAP)
    offset = _int_arg(args, "offset", 0, 0, 100000)
    shelf = classify.load(conn)
    if (tag or _given(folder)) and not shelf.ok:
        return shelf.said
    every, why = _listed(conn, keyword, status, shelf)
    every = [p for p in every if classify.section_of(p) in sections]
    folder_text = ""
    if _given(folder):
        every, folder_text, bad = _in_folder(shelf, every, folder, sections)
        if bad:
            return bad
    if tag:
        every = classify.pick(shelf, every, classify.ALL_KEY, tag)
    if not every:
        if why:
            return why
        if folder_text or tag:
            return empty_fact(keyword, STATUS_ZH.get(status, status), folder=folder_text, tag=tag)
        return "公司知识里没有相关的页" if keyword else "公司知识里还没有页"
    shown = every[offset:offset + limit]
    try:
        origs = originals.describe(conn, shown, shelf=shelf)
    except Exception as exc:  # noqa: BLE001 - 原件判不出就写「未提供」，不把整次查找拖黄
        print(f"[kb-tools] 判不出原件: {exc!r}", file=sys.stderr, flush=True)
        origs = {}
    rows = []
    for p in shown:
        row = _page_row(p)
        if shelf.ok:
            row["文件夹"] = shelf.path_text(shelf.folder_of(p))
            row["标签"] = list(shelf.tags_of(p))
        row["原件"] = originals.cell(origs.get(str(p.id)))
        rows.append(row)
    out = {"count": len(every), "这次列的是": f"第 {offset + 1}～{offset + len(shown)} 页" if shown else "没有了",
           "pages": rows,
           "说明": "正文只列了开头；要看全文用 kb_page_get 传 id。"}
    if offset + len(shown) < len(every):
        out["后面还有"] = f"{len(every) - offset - len(shown)} 页，接着列传 offset={offset + len(shown)}"
    if why:
        out["公司库"] = why
    return _dump(out)


def _visible_page(page) -> bool:
    """看的人看得见这一页：公司共享的、或他自己的个人页；用户记忆、规则样本不是知识页（2026-11-08：kb_page_get 原先
    按编号就能读到别人的个人页与别人的用户记忆，kb_page_classify 也按这一份认页）。规则由调用方照旧说「用 skill_get 看」。"""
    from bll.knowledge.model import MEMORY_KIND, SAMPLE_KIND
    from bll.knowledge.sources import current_owner_name

    if page.kind in (MEMORY_KIND, SAMPLE_KIND):
        return False
    owner = str(page.owner or "")
    return not owner or owner == current_owner_name()


def _find_page(conn, raw):
    """kb_page_get / 预览用：整数 = 公司库里的那一页；字串 = 知识文件里的那一页（kb_page_search 列出来的 id）。
    返回 (Page 或 None, 找不到时那一句)。别人的个人页、用户记忆、规则样本当没有（`_visible_page`）。"""
    from bll.knowledge import store

    text = str(raw if raw is not None else "").strip()
    if text.startswith("db:") and text[3:].isdigit():
        text = text[3:]
    if not text:
        return None, "参数缺失：id（kb_page_search 列出来的 id）"
    if text.isdigit():
        try:
            row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id = ?", (int(text),)).fetchone()
        except Exception as exc:  # noqa: BLE001
            return None, store._trouble(exc, "读不出这一页")       # noqa: SLF001
        page = store.row_to_page(row) if row is not None else None
        if page is None or not _visible_page(page):
            return None, f"没有编号为 {text} 的页。"
        return page, ""
    hit = next((p for p in _file_knowledge("", "") if p.id == text), None)
    if hit is None:
        return None, f"公司知识里没有「{text}」这一页。"
    return hit, ""


def _original_of(conn, page, shelf):
    """kb_page_get 那一格「原件」：看得见的原件交原文件名、大小与 file_id（读原件用 read_file 传它）；
    没有、或看不见都是「未提供」（判据只在 `originals.describe`：1.13.0 改过类型、换过内容的也算没有）。"""
    from bll.knowledge import originals
    from bll.store.customer_overview import size_text

    try:
        orig = originals.describe(conn, [page], shelf=shelf).get(str(page.id))
    except Exception as exc:  # noqa: BLE001 - 判不出就当没有（往「未提供」那边错，不交编号）
        print(f"[kb-tools] 判不出这一页的原件: {exc!r}", file=sys.stderr, flush=True)
        orig = None
    if orig is None or not orig.visible or not orig.name:
        return "未提供"
    return {"文件名": orig.name, "大小": size_text(orig.size), "file_id": orig.file_id}


def kb_page_get(conn, args: dict) -> str:
    """读公司知识的一页全文（2026-10-14 用户「可否查询所有公司知识」：原先只看得到前 300 字）。只读。
    一次最多交 `_PAGE_TEXT_CAP` 字，长的（参考资料一页能有几万字）按 `offset` 接着取。
    2026-11-08（计划第七节）：多交「文件夹」「标签」（两张分类表没建时不交）与「原件」（`_original_of`）；
    岗位用不了这一页那一段的不读。"""
    from bll.knowledge import classify
    from bll.knowledge.model import RULE_KIND

    page, why = _find_page(conn, args.get("id"))
    if page is None:
        return why
    if page.kind == RULE_KIND:
        return f"「{page.title}」是 AI 规则，用 skill_get 看。"
    refusal = _section_refusal(classify.section_of(page))
    if refusal:
        return f"{refusal}，没有读。"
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
    shelf = classify.load(conn)
    if shelf.ok:
        row["文件夹"] = shelf.path_text(shelf.folder_of(page))
        row["标签"] = list(shelf.tags_of(page))
    row["原件"] = _original_of(conn, page, shelf)
    return _dump(row)


def _db_pages_gate(conn, ids: list[int], verb: str) -> tuple[list[int], list[str], str]:
    """按编号动库里那几页的老工具（改 / 关掉 / 确认 / 删）先过的那一道（2026-11-08 复核：kb_page_get 读不到的页，
    写的这几个原先照样动得了，删除的确认卡上还摆着别人个人页与用户记忆的标题）：别人的个人页、用户记忆、规则样本当没有
    （`_visible_page`，同 kb_page_get）；这几页所在那一段岗位用不了的整次不做（`_section_refusal`，同读的那一道）。
    返回 (交给 store 的编号, 当没有的那几句, 整次不做时那一句)。库里不在的编号、旧的规则行照旧交给 store（它自己点名）。"""
    from bll.knowledge import classify, store
    from bll.knowledge.model import RULE_KIND

    try:
        found = {p.db_id: p for p in store.pages_of(conn, ids)}
    except Exception as exc:  # noqa: BLE001
        return [], [], store._trouble(exc, "读不出这几页")         # noqa: SLF001 - 同包口径的那句人话
    keep: list[int] = []
    gone: list[str] = []
    for i in dict.fromkeys(ids):
        page = found.get(i)
        if page is not None and not _visible_page(page):
            gone.append(f"没有编号为 {i} 的页。")
        else:
            keep.append(i)
    for page in found.values():
        if page.kind == RULE_KIND or not _visible_page(page):
            continue
        refusal = _section_refusal(classify.section_of(page))
        if refusal:
            return [], [], f"{refusal}，没有{verb}。"
    return keep, gone, ""


def precheck_kb_page_ids(verb: str):
    """给按编号动库里那几页的写工具造弹卡前的检查（`ToolSpec.precheck`）：这几页所在那一段岗位用不了、或一页都看不见的，
    拦在卡片之前（`_db_pages_gate`）；空串放行。要不要那一项维护权限由 `requires_cap` 在更前面拦。"""
    def precheck(conn, args: dict) -> str:
        if "ids" in args:
            ids = _ids(args)
        else:
            try:
                ids = [int(args.get("id"))]
            except (TypeError, ValueError):
                return ""
        if not ids:
            return ""
        keep, gone, refused = _db_pages_gate(conn, ids, verb)
        if refused:
            return refused
        return "" if keep else " ".join(gone)
    return precheck


def kb_page_delete(conn, args: dict) -> str:
    """删公司知识的几页（2026-10-14 删除放开：过确认卡片；权限照界面那道闸，公司共享的要「维护知识库」，
    自己的个人页不拦）。只删公司库里的页——知识文件里的（随程序发的、本机文件）删不了，只能关掉。
    别人的个人页、用户记忆当没有，岗位用不了那一段的不删（`_db_pages_gate`）。"""
    from bll.knowledge import store

    ids = _ids(args)
    if not ids:
        return "参数缺失：ids（公司库里那几页的编号，整数）"
    keep, gone, refused = _db_pages_gate(conn, ids, "删")
    if refused:
        return refused
    said = store.delete_pages(conn, keep, updated_by=_who()) if keep else ""
    return " ".join(s for s in [said, *gone] if s)


def _named_pages(conn, ids) -> dict:
    """确认卡上点名用：这几个编号里看的人看得见的知识页 {编号: 页}。别人的个人页、用户记忆、规则样本、旧的规则行、
    岗位用不了那一段的页都不在里面（同 `_db_pages_gate` 那几条判据）——句子里一律写「没查到」，不摆标题。"""
    from bll.knowledge import classify, store
    from bll.knowledge.model import RULE_KIND

    out: dict = {}
    try:
        found = store.pages_of(conn, ids)
    except Exception as exc:  # noqa: BLE001 - 读不出就都不点名
        print(f"[kb-tools] 确认卡点名时读不出这几页: {exc!r}", file=sys.stderr, flush=True)
        return out
    for page in found:
        if page.kind == RULE_KIND or not _visible_page(page):
            continue
        if _section_refusal(classify.section_of(page)):
            continue
        out[page.db_id] = page
    return out


def _page_said(pages: dict, page_id: int, *, owner: bool = False) -> str:
    """一页在句子里的写法：「标题」（编号 N）；`owner` 时把归谁一起摆。不在 `pages` 里的写没查到。"""
    page = pages.get(page_id)
    if page is None:
        return f"知识页（编号 {page_id}，没查到）"
    return f"「{page.title}」（编号 {page_id}" + (f"，{_owner_zh(page.owner)}" if owner else "") + "）"


def brief_kb_page_ids(verb: str, *, owner: bool = False):
    """给按编号动几页公司知识的写工具（关掉 / 确认 / 删除）造确认卡上那一句（`ToolSpec.brief`）：
    「<verb>公司知识 N 页：「A」（编号 3）、…。」。`owner`：删除时把这一页归谁（公司共享 / 个人）一起摆出来。"""
    def brief(conn, args: dict, ctx=None) -> Brief:
        ids = int_list(args.get("ids"))
        if not ids:
            return Brief(f"{verb}公司知识（没给是哪几页）。", unit="页")
        pages = _named_pages(conn, ids)
        names = [_page_said(pages, i, owner=owner) for i in ids]
        return Brief(f"{verb}公司知识 {len(ids)} 页：{listed(names, '页')}。",
                     lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="页")
    return brief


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
    """提议一页公司共享的知识（待确认，确认之前不发给 AI）。人人可。规则走 skill_propose。
    **不收文件夹与标签**（2026-11-08 拍板 5：新增时不让 AI 归类）：参数里带了也不看，新页落「未分类」；
    用户在这句话里点名了放哪儿，模型接着调 kb_page_classify（弹卡）。"""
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


def brief_kb_page_propose(conn, args: dict, ctx=None) -> Brief:
    """工具条上那一句（`ToolSpec.brief`）：提议一页什么、哪一类（没给时 handler 按制度文档）。不读库。"""
    from bll.ai import arg_labels

    title = str(args.get("title") or "").strip()
    kind_zh = arg_labels.say("kb_page_propose", "kind", str(args.get("kind") or "doc").strip() or "doc")[0]
    rows = list(arg_labels.arg_rows("kb_page_propose", args, conn, skip=("kind",)))
    rows.insert(1 if rows else 0, Row(arg_labels.label("kb_page_propose", "kind"), kind_zh))
    name = f"「{title}」" if title else "（没给标题）"
    return Brief(f"提议一页公司知识{name}（{kind_zh}），存成待确认。", rows=tuple(rows))


# ---------------------------------------------------------------- AI 规则（2026-09-30；2026-10-09 起读写规则中心）
# 工具名沿用 skill_*（提示词、确认卡上的中文名、维护模式的口令都按它写着）。2026-10-09 起读写的是规则中心
# （`bll/rules/store.py`，一条规则一个身份、按版本只增不改）+ 随程序发的那几条（`config/prompt_knowledge_rules.md`）。
# **编号是字串**：生效 / 关掉的那一行 `rule:N`，等审的那一版 `ver:N`，本机文件里的 `local:…`；老的整数编号按 `rule:N` 认。
# 随程序发的那几条（`shipped:…`）2026-10-12 起是程序规则：不在 skill_list 里，交来它的编号一律回 `_HARD_REFUSED`。

_SEVERITY = {"must": 3, "should": 2, "hint": 1}


#: 对话里碰到收件规则时回给模型的那半句（文件头最后一条）
_INBOX_NOT_HERE = ("收件核对的规则不从这里{verb}——它由程序照着判 AI收件箱里哪一项算不算缺、不发给 AI；"
                   "要改就把用户那一句交给 inbox_rule_draft，他点头了再用 inbox_rule_save 存")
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
                 "这几条推不翻；合同上「合同号」那一格由程序填这一单的订单号，规则管不了。")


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
    from bll.knowledge.model import RULE_KIND, Page, is_inbox_page, norm_layout, slugify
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
                layout=norm_layout(args.get("layout") or "any"),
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
        live, confirmed = rules_store.confirm_now(conn, ref, updated_by=_who())
        # 当场生效了就说「已生效」一句（2026-10-16 真千问跑「总结规则」：原先接成「（编号 8，待确认）。 已确认 1 条。」，
        # 卡片上前后打架）；没生效照旧「待确认」+ 没确认的原因
        said = said.replace("，待确认）", "，已生效）", 1) if live else f"{said} {confirmed}"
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
    from bll.knowledge.model import (FEATURE_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, is_inbox_rule, layout_zh,
                                      priority_zh)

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
               "layout": layout_zh(p.layout),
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
    from bll.knowledge.model import FEATURE_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, layout_zh, priority_zh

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
               "feature": FEATURE_ZH.get(p.feature, p.feature), "layout": layout_zh(p.layout),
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


def _ref_tail(ref) -> str:
    """规则编号写进括号里的那一截（内部写法不上屏）：生效 / 关掉的那一行「编号 12」，等审的那一版「等审的改法，编号 7」，
    本机文件里的、随程序发的各有说法。"""
    text = _ref_of(ref if isinstance(ref, (int, str)) else "")
    head, _, tail = text.partition(":")
    if head in ("rule", "db") and tail.isdigit():
        return f"编号 {int(tail)}"
    if head == "ver" and tail.isdigit():
        return f"等审的改法，编号 {int(tail)}"
    if head == "local":
        return "本机文件里的"
    if head == "shipped":
        return "随程序发的"
    return f"编号 {text}" if text else "没给编号"


def _rule_page(conn, ref):
    """确认卡上点名用：按编号取一条规矩。查不到、读不出、别人的个人规矩都交 None（看得见才点名）；
    本机文件里的在 `_all_rules` 那一册里找，随程序发的不在规则库里。"""
    from bll.knowledge.sources import current_owner_name
    from bll.rules import store as rules_store

    ref = _ref_of(ref if isinstance(ref, (int, str)) else "")
    if not ref or ref.startswith("shipped:"):
        return None
    try:
        if ref.startswith("local:"):
            files, _why = _all_rules(conn)
            return next((p for p in files if p.id == ref), None)
        page = rules_store.page_of(conn, ref)
    except Exception as exc:  # noqa: BLE001 - 读不出就不点名
        print(f"[kb-tools] 确认卡点名时读不出这一条规矩: {exc!r}", file=sys.stderr, flush=True)
        return None
    if page is None:
        return None
    owner = str(getattr(page, "owner", "") or "")
    return page if not owner or owner == current_owner_name() else None


def _rule_named(page, ref) -> str:
    """一条规矩在句子里的写法：「标题」（编号 12）；没查到的只有括号那一截（前面的「规矩」由句子自己带）。"""
    tail = _ref_tail(ref)
    return f"「{page.title}」（{tail}）" if page is not None else f"（{tail}，没查到）"


def brief_skill_ids(verb: str):
    """给几个按编号动规矩的写工具（确认 / 驳回 / 关掉 / 重新打开 / 删除）造确认卡上那一句（`ToolSpec.brief`）：
    「<verb> N 条规矩：「A」（编号 12）、「B」（等审的改法，编号 7）。」。多于三条的全量另列。

    2026-10-15 用户「检查所有页面上的提醒文字，全删」：只说动的是哪几条，删除那条不接「找不回来」这类后果。"""
    def brief(conn, args: dict, ctx=None) -> Brief:
        refs = [r for r in (_ref_of(x) for x in as_list(args.get("ids"))) if r]
        if not refs:
            return Brief(f"{verb}规矩（没给是哪几条）。", unit="条")
        names = []
        for ref in refs:
            page = _rule_page(conn, ref)
            names.append(_rule_named(page, ref) if page is not None else "规矩" + _rule_named(None, ref))
        return Brief(f"{verb} {len(refs)} 条规矩：{listed(names, '条')}。",
                     lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="条")
    return brief


def _program_said(args: dict) -> str:
    """程序执行的规矩由程序写成的那一句（【标题】正文）；参数不对照实说存不进去。不是程序执行的回空串。"""
    if str(args.get("enforce") or "") != "program":
        return ""
    from bll.rules import program

    type_code = str(args.get("type") or "when_missing")
    params = args.get("params") if isinstance(args.get("params"), dict) else {}
    try:
        bad = program.validate(type_code, params)
        if bad:
            return "参数不对，存不进去（" + "；".join(str(b) for b in bad) + "）"
        title, body = program.render(type_code, params)
    except Exception as exc:  # noqa: BLE001 - 写不出这一句只是少一行
        print(f"[kb-tools] 程序规矩那一句没写成: {exc!r}", file=sys.stderr, flush=True)
        return ""
    return f"【{title}】{body}"


def _scope_said(args: dict, base) -> tuple[str, str]:
    """(这一份要用在哪, 「用在哪」那一行)。改已有那一条而范围变了，那一行写「原来的，改成 现在的」
    （真 qwen 实测：一份只该改合同加工要求的提议把范围放到了各种单据，人得在卡上看得见）。认不出回两个空串。"""
    from bll.rules import assistant

    try:
        eff = assistant.with_base_scope(args, base)
        now = assistant.scope_zh(eff.get("feature"), eff.get("layout"))
        was = assistant.scope_zh(base.feature, base.layout) if base is not None else now
    except Exception as exc:  # noqa: BLE001
        print(f"[kb-tools] 「用在哪」那一行没写成: {exc!r}", file=sys.stderr, flush=True)
        return "", ""
    return now, (now if was == now else f"{was}，改成 {now}")


def _can_review() -> bool:
    """这个人有没有「审核确认」（判不出按没有）。"""
    try:
        from bll.auth import caps

        return bool(caps.has(caps.KB_REVIEW))
    except Exception:  # noqa: BLE001
        return False


def _coded_row(tool: str, args: dict, key: str) -> Row:
    """参数里是码的那一格（阶段、级别）摆成一行：中文名 + 翻好的值；没给就是空行（出口那边不摆）。"""
    from bll.ai import arg_labels

    value = str(args.get(key) or "").strip()
    return Row(arg_labels.label(tool, key), arg_labels.say(tool, key, value)[0] if value else "")


def brief_skill_propose(conn, args: dict, ctx=None) -> Brief:
    """确认卡 / 工具条上那一句与这一次动作的名字（`ToolSpec.brief`；2026-12-06 之前这几行由 `chat_service` 另补）：
    新提一条 = 提议一条规矩；带 `rule_id` = 给已有那一条交改法（摆出它现在的正文，范围变没变写在「用在哪」）；
    `mine` = 记一条自己的规矩。程序执行的规矩把程序会写成的那一句摆出来（参数不对照实说存不进去）。
    参数原值里只有 `rule:12` 与一串 params，人看不出自己在确认什么（铁律 2 的「参数原值回显」要让人看得懂）。"""
    from bll.ai import arg_labels

    ref = args.get("rule_id")
    changing = ref not in (None, "")
    base = _rule_page(conn, ref) if changing else None
    title = str(args.get("title") or "").strip()
    program_said = _program_said(args)
    scope_now, scope_row = _scope_said(args, base)
    name = f"「{title}」" if title else "（没给标题）"
    mine = not changing and _truthy(args.get("mine"))
    if changing:
        said, action = f"给规矩{_rule_named(base, ref)}交一份改法", "给规矩交改法"
    else:
        action = "记一条自己的规矩" if mine else "提议一条规矩"
        said = action + name + (f"，用在{scope_now}" if scope_now else "")
        if program_said:
            said += "，由程序执行"
    if _truthy(args.get("confirm_now")) and (mine or _can_review()):
        # 当场确认只有有「审核确认」的人做得成（自己的规矩不用审）；没有这一项的照旧是待确认，这半句不说
        said += "，交完当场生效"
    rows = (Row(arg_labels.label("skill_propose", "title"), title),
            Row(arg_labels.label("skill_propose", "body"), str(args.get("body") or "").strip()),
            Row("用在哪", scope_row),
            _coded_row("skill_propose", args, "stage"), _coded_row("skill_propose", args, "severity"),
            Row("现在的正文", str(getattr(base, "body", "") or "")),
            Row("程序会写成", program_said),
            Row(arg_labels.label("skill_propose", "source_text"), str(args.get("source_text") or "").strip()))
    return Brief(said + "。", rows=rows, title=action)


#: skill_update 能改的几格 → 句子里的叫法（适用与版式合起来就是「用在哪」）
_RULE_EDIT_ZH = (("title", "标题"), ("body", "正文"), ("feature", "用在哪"), ("layout", "用在哪"),
                 ("stage", "阶段"), ("severity", "级别"), ("priority", "级别"))


def brief_skill_update(conn, args: dict, ctx=None) -> Brief:
    """确认卡上那一句（`ToolSpec.brief`）：改的是哪一条规矩、改哪几样；它现在的正文与「用在哪」变没变摆在下面几行。"""
    from bll.ai import arg_labels

    ref = args.get("id")
    if ref in (None, ""):
        return Brief("改一条规矩（没给是哪一条）。")
    page = _rule_page(conn, ref)
    names: list[str] = []
    for key, zh in _RULE_EDIT_ZH:
        raw = args.get(key)
        given = bool(raw) if isinstance(raw, (list, tuple)) else bool(str(raw or "").strip())
        if given and zh not in names:
            names.append(zh)
    _now, scope_row = _scope_said(args, page)
    what = _rule_named(page, ref)
    said = f"改规矩{what}的{'、'.join(names)}。" if names else f"改规矩{what}（没给要改什么）。"
    rows = (Row(arg_labels.label("skill_update", "title"), str(args.get("title") or "").strip()),
            Row(arg_labels.label("skill_update", "body"), str(args.get("body") or "").strip()),
            Row("用在哪", scope_row),
            _coded_row("skill_update", args, "stage"), _coded_row("skill_update", args, "severity"),
            Row("现在的正文", str(getattr(page, "body", "") or "")))
    return Brief(said, rows=rows)


def skill_confirm(conn, args: dict) -> str:
    """等审的那一版 → 生效（开始约束 AI）。要「审核确认」。

    确认之前看一眼本机缓存里的规则体检（`bll/rules/audit.cached`：只读缓存、不调模型；体检看的是已生效的、等审的、
    规则推翻不了的护栏一起）：这几条有还没判过「不算冲突」的问题就不确认，说出和谁打架；这一批没体检过照确认。
    收件规则不在体检那一批里（程序另查、确认时拦说法相反的）。
    结果印在确认卡上：2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」（铁律 12 延伸）——没确认的那条原先写
    「没确认：AI 体检过这一批，它和「X」矛盾——…」，「AI 体检过这一批」删了，原因（和谁打架、为什么）照说；
    没体检过时末尾那句「这一批规则还没让 AI 体检过。」也删了（连同只给它用的 `_is_prompt_rule`）。"""
    from bll.knowledge.sources import current_owner_name
    from bll.rules import audit
    from bll.rules import store as rules_store

    refs = _refs(args)
    if not refs:
        return "参数缺失：ids（skill_list 里 id 那一格：ver:N 或 rule:N）"
    held: list[str] = []
    ok_refs: list[str] = []
    try:
        live, pending, _why = audit.gather(conn, current_owner_name())
        report = audit.cached(live, pending)
        dismissed, _dwhy = rules_store.dismissed_keys(conn)
        guards = audit.guardrails()
        titles = {p.id: p.title for p in live + pending}
        titles.update({g.code: "程序护栏：" + g.text for g in guards})
        pending_by_rule = {f"rule:{p.db_id}": p.id for p in pending}
        open_ = audit.open_findings(report, live + pending, guards, dismissed) if report.ok else []
    except Exception as exc:  # noqa: BLE001 - 看不了缓存就当没体检过，照确认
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
        held.append(f"{ref}「{titles.get(ver, '')}」没确认：它和「{other}」{f.kind}——{f.why}")
    parts: list[str] = []
    if ok_refs:
        parts.append(rules_store.confirm(conn, ok_refs, updated_by=_who()))
    parts += [h + "。" for h in held]
    return " ".join(p for p in parts if p)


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
    from bll.knowledge.model import RULE_KIND, is_inbox_page, norm_layout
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
        raw = args.get(key)
        if key == "layout" and isinstance(raw, (list, tuple)):
            raw = ",".join(str(x) for x in raw)       # 几种版式交成一串（2026-10-21）
        value = str(raw or "").strip()
        if value:
            setattr(page, key, norm_layout(value) if key == "layout" else value)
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
    """改一页（只改给到的字段）。改完退回待确认。要「维护知识库」。收件规则不改（文件头最后一条）。
    别人的个人页、用户记忆当没有，岗位用不了那一段的不改（2026-11-08 复核，同 kb_page_get）。"""
    from bll.knowledge import classify, store
    from bll.knowledge.model import RULE_KIND, is_inbox_page, split_terms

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
    if not _visible_page(page):
        return f"没有编号为 {page_id} 的页。"
    if page.kind != RULE_KIND:
        refusal = _section_refusal(classify.section_of(page))
        if refusal:
            return f"{refusal}，没有改。"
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


def brief_kb_page_update(conn, args: dict, ctx=None) -> Brief:
    """确认卡上那一句（`ToolSpec.brief`）：改的是哪一页、改哪几样。别人的个人页、用户记忆、岗位用不了那一段的页
    不摆标题（`_named_pages`）。改正文时把它现在的正文摆在下面。"""
    from bll.ai import arg_labels

    try:
        page_id = int(args.get("id"))
    except (TypeError, ValueError):
        return Brief("改公司知识的一页（没给是哪一页）。")
    page = _named_pages(conn, [page_id]).get(page_id)
    keys = [k for k in ("title", "body", "feature") if str(args.get(k) or "").strip()]
    if args.get("match_terms") is not None:
        keys.append("match_terms")
    names = [arg_labels.label("kb_page_update", k) for k in keys]
    what = f"「{page.title}」（编号 {page_id}）" if page is not None else f"（编号 {page_id}，没查到）"
    said = f"改公司知识{what}的{'、'.join(names)}。" if names else f"改公司知识{what}（没给要改什么）。"
    rows = list(arg_labels.arg_rows("kb_page_update", args, conn, only=keys))
    if page is not None and "body" in keys:
        rows.append(Row("现在的正文", page.body))
    return Brief(said, rows=tuple(rows))


def kb_page_hide(conn, args: dict) -> str:
    """关掉几页（不再发给 AI，能恢复）。要「维护知识库」。别人的个人页、用户记忆当没有，岗位用不了那一段的不动
    （`_db_pages_gate`）。"""
    from bll.knowledge import store

    ids = _ids(args)
    if not ids:
        return "参数缺失：ids（整数列表）"
    keep, gone, refused = _db_pages_gate(conn, ids, "改")
    if refused:
        return refused
    said = store.set_status(conn, keep, "hidden", updated_by=_who()) if keep else ""
    return " ".join(s for s in [said, *gone] if s)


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
    """待确认 → 已确认（开始发给 AI）。要「审核确认」。只收公司知识的页，规则用 skill_confirm。
    别人的个人页、用户记忆当没有，岗位用不了那一段的不动（`_db_pages_gate`）。"""
    from bll.knowledge import store

    ids, why = _page_ids(conn, args)
    if why:
        return why
    keep, gone, refused = _db_pages_gate(conn, ids, "改")
    if refused:
        return refused
    said = store.set_status(conn, keep, "confirmed", updated_by=_who()) if keep else ""
    return " ".join(s for s in [said, *gone] if s)


# ---------------------------------------------------------------- 文件夹、标签、把文件存进知识库（2026-11-08，计划第七节）
# 写入口只有 `bll/knowledge/classify.py`（文件夹与标签）与 `doc_digest`（导入），这里只认参数、拼确认卡上那一行。
# 弹不弹卡照计划那张表：看文件夹只读；新建文件夹、存文件只新增、不弹卡；改名删文件夹、给页分类改的是已有的，弹卡。

#: kb_folder_edit 的 action：英文键与中文都认
_FOLDER_ACTIONS = {"rename": "rename", "改名": "rename", "重命名": "rename",
                   "delete": "delete", "删除": "delete", "删": "delete"}


def kb_folder_list(conn, args: dict) -> str:
    """一个页签（公司知识 / 行业通识）的文件夹树：全部、未分类、每个文件夹里有几页（含子文件夹），外加已有的标签与各带几页。只读。
    数的只是看的人看得见的页（公司共享的、他自己的个人页、知识文件里的页），同知识库那一页左边那棵树（`classify.nodes`）；
    标签也只算这几页上的（`classify.tag_choices`）。两张分类表没建时回那一句（`classify.MISSING_SAID`）。"""
    from bll.knowledge import classify

    section, why = _section_arg(args)
    if why:
        return why
    refusal = _section_refusal(section)
    if refusal:
        return f"{refusal}，没有列。"
    shelf = classify.load(conn)
    if not shelf.ok:
        return shelf.said
    rows, db_why = _listed(conn, "", "", shelf)
    rows = [p for p in rows if classify.section_of(p) == section]
    out = {"页签": classify.SECTION_ZH[section],
           "文件夹": [{"文件夹": n.path or n.name, "页数": n.count} for n in classify.nodes(shelf, rows, section)],
           "已有的标签": [{"标签": t, "页数": n} for t, n in classify.tag_choices(shelf, rows)],
           "说明": "按文件夹或标签找页用 kb_page_search 传 folder（照这里的写法）或 tag。"}
    if db_why:
        out["公司库"] = db_why
    return _dump(out)


def kb_folder_create(conn, args: dict) -> str:
    """在一个页签的树上新建文件夹，缺的那几层一起建、已有的复用（`classify.ensure_path`，撞上同名的直接用那一个）。
    要「维护知识库」（闸在 classify，工具上的 `requires_cap` 让模型先知道）。只新增：不弹确认卡（2026-11-05「只新增的直接做」），
    结果摆在工具条上，所以只说结果。"""
    from bll.knowledge import classify

    section, why = _section_arg(args)
    if why:
        return why
    refusal = _section_refusal(section)
    if refusal:
        return f"{refusal}，没有新建文件夹。"
    raw = args.get("folder")
    if not _given(raw):
        return "参数缺失：folder（要建的文件夹，一层一层用「/」隔开，如「工艺/钢化」）"
    parts, why = classify.split_path(raw)
    if why:
        return why
    if not parts:
        return "「全部」「未分类」不是文件夹，没有新建。"
    _fid, said = classify.ensure_path(conn, section, parts, create=True, updated_by=_who())
    return said


def _folder_given(raw) -> str:
    """模型交来的那个文件夹照原样摆出来的写法（认不出、没查到时句子里用它）。"""
    if isinstance(raw, (list, tuple)):
        return " / ".join(str(x).strip() for x in raw if str(x if x is not None else "").strip())
    return str(raw if raw is not None else "").strip()


def brief_kb_folder_create(conn, args: dict, ctx=None) -> Brief:
    """工具条上那一句（`ToolSpec.brief`）：在哪个页签里新建哪个文件夹（路径照 `classify.split_path` 认）。不读库。"""
    from bll.knowledge import classify

    section, _why = _section_arg(args)
    where = classify.SECTION_ZH.get(section, "知识库")
    raw = args.get("folder")
    name = _folder_given(raw)
    try:
        parts, why = classify.split_path(raw if isinstance(raw, (list, tuple)) else name)
        if parts and not why:
            name = classify.PATH_SEP.join(parts)
    except Exception as exc:  # noqa: BLE001 - 路径认不出就照给的写
        print(f"[kb-tools] 文件夹路径没认成: {exc!r}", file=sys.stderr, flush=True)
    if not name:
        return Brief(f"在{where}里新建文件夹（没给叫什么）。")
    return Brief(f"在{where}里新建文件夹「{name}」。", rows=(Row("页签", where), Row("文件夹", name)))


def _folder_target(conn, args: dict) -> tuple[tuple | None, str]:
    """kb_folder_edit 指的那个文件夹：((段, 读好的分类, 文件夹编号), "") 或 (None, 认不出时那一句)。"""
    from bll.knowledge import classify

    section, why = _section_arg(args)
    if why:
        return None, why
    refusal = _section_refusal(section)
    if refusal:
        return None, f"{refusal}，没有改。"
    raw = args.get("folder")
    if not _given(raw):
        return None, "参数缺失：folder（要改的那个文件夹，一层一层用「/」隔开，如「工艺/钢化」）"
    text = raw if isinstance(raw, (list, tuple)) else str(raw).strip()
    if text in (classify.ALL_NAME, classify.NONE_NAME):
        return None, f"「{text}」不是文件夹，改不了。"
    parts, why = classify.split_path(text)
    if why:
        return None, why
    if not parts:
        return None, "「全部」「未分类」不是文件夹，改不了。"
    shelf = classify.load(conn)
    if not shelf.ok:
        return None, shelf.said
    fid = shelf.resolve_path(section, parts)
    if not fid:
        return None, f"{classify.SECTION_ZH[section]}里没有「{classify.PATH_SEP.join(parts)}」这个文件夹。"
    return (section, shelf, fid), ""


def _folder_action(args: dict) -> tuple[str, str]:
    """kb_folder_edit 的 action → (rename / delete, 认不出时那一句)。"""
    raw = str(args.get("action") or "").strip()
    action = _FOLDER_ACTIONS.get(raw) or _FOLDER_ACTIONS.get(raw.lower())
    if action:
        return action, ""
    if not raw:
        return "", "参数缺失：action（rename 改名 / delete 删除）"
    return "", f"action 只认 rename（改名）和 delete（删除），收到的是「{raw}」。"


def precheck_kb_folder_edit(conn, args: dict) -> str:
    """弹确认卡之前（`ToolSpec.precheck`）：文件夹不在、这一段用不了、新名字不合规、同一层重名的拦在卡片之前
    （别让人确认一张一定改不成的卡）；空串放行。要不要「维护知识库」由 `requires_cap` 在更前面拦。"""
    from bll.knowledge import classify

    got, why = _folder_target(conn, args)
    if why:
        return why
    action, why = _folder_action(args)
    if why:
        return why
    if action == "rename":
        section, shelf, fid = got
        if not str(args.get("new_name") or "").strip():
            return "参数缺失：new_name（这一层的新名字）"
        new, problem = classify.norm_name(args.get("new_name"))
        if problem:
            return problem
        here = shelf.folders.get(fid)
        clash = shelf.find_child(section, int(here.parent_id or 0), new) if here is not None else None
        if clash is not None and clash.id != fid:
            return f"同一层已经有「{clash.name}」。"
    return ""


def brief_kb_folder_edit(conn, args: dict, ctx=None) -> Brief:
    """确认卡上那一句与这一次动作的名字（`ToolSpec.brief`，与 handler、弹卡前的检查同一份 `_folder_target`）：
    「把文件夹「工艺 / 钢化」改名为「钢化线」。」/「删除文件夹「工艺」（连同下面 2 个）。」。"""
    from bll.knowledge import classify

    try:
        got, _why = _folder_target(conn, args)
    except Exception as exc:  # noqa: BLE001 - 认不出就照给的写
        print(f"[kb-tools] 确认卡上认文件夹出错: {exc!r}", file=sys.stderr, flush=True)
        got = None
    action, _bad = _folder_action(args)
    title = {"rename": "给文件夹改名", "delete": "删除文件夹"}.get(action, "")
    given = _folder_given(args.get("folder"))
    if got is None:
        path = f"「{given}」（没查到）" if given else "（没给是哪一个）"
        where, deleting = "", ""
    else:
        section, shelf, fid = got
        path = f"「{shelf.path_text(fid)}」"
        where = classify.SECTION_ZH.get(section, "")
        deleting = classify.delete_preview(shelf, fid)          # 「删除文件夹「工艺」（连同下面 2 个）」
    new = str(args.get("new_name") if args.get("new_name") is not None else "").strip()
    if action == "rename":
        said = f"把文件夹{path}改名为" + (f"「{new}」" if new else "（没给新名字）")
    elif action == "delete":
        said = deleting or f"删除文件夹{path}"
    else:
        said = f"改文件夹{path}（没说是改名还是删除）"
    rows = (Row("页签", where), Row("文件夹", path), Row("新名字", new if action == "rename" else ""))
    return Brief(said + "。", rows=rows, title=title)


def kb_folder_edit(conn, args: dict) -> str:
    """改一个文件夹的名字（`classify.rename_folder`），或删掉它（`classify.delete_folder`：子文件夹一起删、里面的页挪到被删那一层的
    上一层，顶层的进未分类，页本身一个字不动）。要「维护知识库」。写操作、弹卡（`brief_kb_folder_edit` 写清动的是哪个文件夹）。"""
    from bll.knowledge import classify

    got, why = _folder_target(conn, args)
    if why:
        return why
    action, why = _folder_action(args)
    if why:
        return why
    _section, _shelf, fid = got
    if action == "rename":
        new = str(args.get("new_name") or "").strip()
        if not new:
            return "参数缺失：new_name（这一层的新名字）"
        _ok, said = classify.rename_folder(conn, fid, new, updated_by=_who())
        return said
    _ok, said = classify.delete_folder(conn, fid, updated_by=_who())
    return said


@dataclass
class _Classify:
    """kb_page_classify 要做的那一份（`_classify_plan` 认好的）。"""

    pages: list
    #: 段 → 文件夹编号（0 = 未分类）；None = 不动文件夹
    target: dict | None
    #: 那个文件夹摆给人看的写法（「工艺 / 钢化」「未分类」）；不动文件夹时空串
    folder_text: str
    add: list = field(default_factory=list)
    remove: list = field(default_factory=list)


def _tags_arg(raw) -> list[str]:
    """add_tags / remove_tags：几个标签（列表）或一句（顿号逗号隔开）→ 归一过的标签（`classify.norm_tags`）。"""
    from bll.knowledge import classify

    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return classify.norm_tags([str(x) for x in raw if x is not None])
    return classify.norm_tags(str(raw))


def _pick_pages(conn, raw) -> tuple[list, list[str]]:
    """kb_page_classify 的 ids（kb_page_search 列出来的 id：库里的是数字，文件里的是一串）→ (页, 认不出的那几句)。
    只认这个人看得见的知识页：公司共享的、他自己的个人页、知识文件里的页（`store.pages_by_ids` 只交这几种——
    规则、用户记忆、规则样本、别人的个人页都当没有）。"""
    from bll.knowledge import store
    from bll.knowledge.sources import current_owner_name

    if isinstance(raw, (int, str)):
        raw = [raw]
    db_ids: list[int] = []
    file_ids: list[str] = []
    notes: list[str] = []
    for x in raw or []:
        text = str(x if x is not None else "").strip()
        if text.startswith("db:") and text[3:].isdigit():
            text = text[3:]
        if text.isdigit():
            if int(text) not in db_ids:
                db_ids.append(int(text))
        elif text.startswith(("shipped:", "local:")):
            if text not in file_ids:
                file_ids.append(text)
        elif text:
            notes.append(f"「{text}」不是公司知识页的编号。")
    pages: list = []
    if db_ids:
        got, why = store.pages_by_ids(conn, db_ids, owner=current_owner_name())
        if why:
            return [], [why]
        by_id = {p.db_id: p for p in got}
        for i in db_ids:
            if i in by_id:
                pages.append(by_id[i])
            else:
                notes.append(f"没有编号为 {i} 的页。")
    if file_ids:
        files = {p.id: p for p in _file_knowledge("", "")}
        for ref in file_ids:
            if ref in files:
                pages.append(files[ref])
            else:
                notes.append(f"公司知识里没有「{ref}」这一页。")
    return pages, notes


def _classify_plan(conn, args: dict) -> tuple[_Classify | None, str]:
    """kb_page_classify 要做的那一份（handler、弹卡前的检查、确认卡预览共用）：认页、过这几页所在那几段的闸、认文件夹、
    归一标签。返回 (那一份, 做不了时那一句)。文件夹只认已有的（建文件夹要「维护知识库」，由 kb_folder_create 另做）；
    路径在每一页自己那一棵树上认。改公司页要「维护知识库」那一道不在这里判（handler 交给 classify，弹卡前另查一次）。"""
    from bll.knowledge import classify

    pages, notes = _pick_pages(conn, args.get("ids"))
    if not pages:
        return None, " ".join(notes) or "参数缺失：ids（kb_page_search 列出来的 id）"
    if notes:
        return None, " ".join(notes) + "一页都没有改。"
    sections = sorted({classify.section_of(p) for p in pages})
    for sec in sections:
        refusal = _section_refusal(sec)
        if refusal:
            return None, f"{refusal}，没有改。"
    shelf = classify.load(conn)
    if not shelf.ok:
        return None, shelf.said
    target: dict | None = None
    folder_text = ""
    raw = args.get("folder")
    if _given(raw):
        text = raw if isinstance(raw, (list, tuple)) else str(raw).strip()
        if text == classify.ALL_NAME:
            return None, "「全部」不是文件夹，放不进去。"
        parts, why = ((), "") if text == classify.NONE_NAME else classify.split_path(text)
        if why:
            return None, why
        target = {}
        for sec in sections:
            fid = shelf.resolve_path(sec, parts) if parts else 0
            if fid is None:
                return None, f"{classify.SECTION_ZH[sec]}里没有「{classify.PATH_SEP.join(parts)}」这个文件夹。"
            target[sec] = fid
        folder_text = classify.PATH_SEP.join(parts) or classify.NONE_NAME
    add, remove = _tags_arg(args.get("add_tags")), _tags_arg(args.get("remove_tags"))
    if target is None and not add and not remove:
        return None, "参数缺失：folder（放进哪个文件夹）、add_tags（加哪几个标签）、remove_tags（去掉哪几个标签）至少给一样。"
    return _Classify(pages=pages, target=target, folder_text=folder_text, add=add, remove=remove), ""


def precheck_kb_page_classify(conn, args: dict) -> str:
    """弹确认卡之前（`ToolSpec.precheck`）：认不出的页、不在的文件夹、这一段用不了、改公司共享的页却没有「维护知识库」的，
    拦在卡片之前；空串放行。权限判据同 `classify._pages_refusal`（`store.denied`：自己的个人页不要这一项）。"""
    from bll.auth import caps
    from bll.knowledge import store

    plan, why = _classify_plan(conn, args)
    if why or plan is None:
        return why
    refused = store.denied(caps.KB_EDIT, [str(p.owner or "") for p in plan.pages])
    return f"{refused}，没有改。" if refused else ""


def brief_kb_page_classify(conn, args: dict, ctx=None) -> Brief:
    """确认卡上那一句（`ToolSpec.brief`，与 handler、弹卡前的检查同一份 `_classify_plan`）：
    「把「X」、「Y」放进文件夹「工艺 / 钢化」，加标签：钢化。」/「给「X」去掉标签：中空。」。"""
    from bll.knowledge import classify

    try:
        plan, _why = _classify_plan(conn, args)
    except Exception as exc:  # noqa: BLE001 - 认不出就只说几页
        print(f"[kb-tools] 确认卡上认分类出错: {exc!r}", file=sys.stderr, flush=True)
        plan = None
    if plan is None:
        count = len(as_list(args.get("ids")))
        if not count:
            return Brief("给知识页分类（没给是哪几页）。", unit="页")
        return Brief(f"给 {count} 页知识页分类（这几页或要放进的文件夹没查到）。", unit="页")
    names = [f"「{p.title}」" for p in plan.pages]
    tags = ([f"加标签：{'、'.join(plan.add)}"] if plan.add else []) \
        + ([f"去掉标签：{'、'.join(plan.remove)}"] if plan.remove else [])
    who = listed(names, "页")
    if plan.target is not None:
        where = "「未分类」" if plan.folder_text == classify.NONE_NAME else f"文件夹「{plan.folder_text}」"
        said = f"把{who}放进{where}" + "".join("，" + t for t in tags)
    else:
        said = f"给{who}" + "，".join(tags)
    rows = (Row("哪几页", "、".join(names)), Row("放进", plan.folder_text),
            Row("加标签", "、".join(plan.add)), Row("去标签", "、".join(plan.remove)))
    return Brief(said + "。", rows=rows, lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="页")


def kb_page_classify(conn, args: dict) -> str:
    """给几页分类（2026-11-08）：放进一个已有的文件夹（`classify.set_folder`；「未分类」= 拿出文件夹）、加去标签
    （`classify.change_tags`，AI 交来的照导入那样截：太长的不收、多的截掉并报数）。只改分类行，页本身一个字不动、不退回待确认。
    闸在 classify（改公司共享的页要「维护知识库」，自己的个人页不要；这几页所在那一段要用得了）。写操作、弹卡
    （`brief_kb_page_classify` 写清动的是哪几页、放进哪儿、加去哪几个标签）。"""
    from bll.knowledge import classify

    plan, why = _classify_plan(conn, args)
    if why or plan is None:
        return why
    said: list[str] = []
    if plan.target is not None:
        groups: dict[int, list] = {}
        for p in plan.pages:
            groups.setdefault(plan.target[classify.section_of(p)], []).append(p)
        for fid, group in groups.items():
            ok, one = classify.set_folder(conn, group, fid, updated_by=_who())
            said.append(one)
            if not ok:
                return " ".join(said)
    if plan.add or plan.remove:
        _ok, one = classify.change_tags(conn, plan.pages, add=plan.add, remove=plan.remove,
                                        updated_by=_who(), cut=True)
        said.append(one)
    return " ".join(s for s in said if s)


def _file_rows_of(conn, ids) -> dict[int, dict]:
    """这几份文件在库里的那一行（取名字用：`tools.name_of`）。库里没有的不在里面；每批至多 800 个编号。"""
    want = list(dict.fromkeys(int(i) for i in ids or ()))
    out: dict[int, dict] = {}
    for start in range(0, len(want), 800):
        chunk = want[start:start + 800]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, src_path, archive_path, oss_key, doc_kind FROM files WHERE id IN ({marks})",
                              chunk).fetchall():
            out[int(r["id"])] = dict(r)
    return out


def kb_file_import(conn, args: dict, ctx=None) -> str:
    """把库里的几份文件存进公司知识（或行业通识）：读全文存一页参考资料、写一页要点（行业通识只存全文），原件拷进知识分区
    另登记一行——同拖进「公司知识」那一条（`doc_digest.import_all` → `import_item`），只是 **`heal=False`**：认上已经导过的页
    （`originals.match_existing` 那四条）只报「已有「T」（编号 N）」、一个字不写（补原件、补要点是改已有的，留给人再拖一次或在
    编辑小窗里补）。**不收文件夹与标签**（拍板 5），新页落「未分类」。
    `file_ids` 不给 = 对话里最近放进来的那一批（`file_tools.context_ids`）。先过「这个人看不看得见」那道闸
    （`library_tools.split_hidden`）：看不见的一份都不取件、按原因说。归属公司共享；没有「审核确认」的人存进去是待确认
    （`store.add_page` 那道闸，同拖进来）。只新增：不弹卡，结果摆在工具条上，所以只说结果。
    存进「公司知识」时，名字像一份标准的（`model.looks_like_standard`）会被 `doc_digest` 自动存进「行业通识」：岗位用不了
    「行业通识」的人，这几份不取件、不导入、按原因说（2026-11-08 复核：带段的工具不许写进用不了的那一段；
    换成 `industry=False` 存成公司知识不行——那会给国标另写一页「应带」的要点，整页带进每一次提示词，10-26 拍板正是不写它）。
    只认名字：封面上才认得出是标准的 PDF 照旧落进「行业通识」（同电脑版拖进「公司知识」）。"""
    from bll.ai.file_tools import context_ids
    from bll.ai.library_tools import hidden_refusal, split_hidden
    from bll.ai.tools import name_of
    from bll.knowledge import doc_digest
    from bll.knowledge.model import looks_like_standard

    section, why = _section_arg(args)
    if why:
        return why
    refusal = _section_refusal(section)
    if refusal:
        return f"{refusal}，没有导入。"
    raw = args.get("file_ids")
    if not _given(raw):
        raw = context_ids(ctx)
    visible, hidden = split_hidden(conn, raw)
    if not visible and not hidden:
        return "参数缺失：file_ids（库里的文件编号；用户刚放进对话的那几份可以不传）"
    said: list[str] = []
    if hidden:
        said.append(hidden_refusal(conn, hidden, "没有导入"))
    rows = _file_rows_of(conn, visible)
    no_industry = _section_refusal("industry") if section == "pages" else ""
    items = []
    for fid in visible:
        row = rows.get(fid)
        if row is None:
            said.append(f"库里没有编号为 {fid} 的文件。")
            continue
        name = name_of(row) or f"文件 #{fid}"
        if no_industry and looks_like_standard(doc_digest.title_of(name)):
            said.append(f"「{name}」：{no_industry}，这份标准没有导入。")
            continue
        items.append(doc_digest.Item(name=name, file_id=fid))
    if items:
        outs = doc_digest.import_all(conn, items, owner="", updated_by=_who(),
                                     should_stop=getattr(ctx, "should_stop", None),
                                     industry=True if section == "industry" else None, heal=False)
        said += [o.said for o in outs if o.said]
    return " ".join(s for s in said if s) or "没有导入。"


def brief_kb_file_import(conn, args: dict, ctx=None) -> Brief:
    """工具条上那一句（`ToolSpec.brief`）：把哪几份文件存进哪个页签。没给编号 = 对话里最近放进来的那一批
    （同 handler 的 `file_tools.context_ids`）；看不见的那几份不摆名字（`tool_brief.file_said`）。"""
    from bll.ai.file_tools import context_ids
    from bll.knowledge import classify

    section, _why = _section_arg(args)
    where = classify.SECTION_ZH.get(section, "知识库")
    raw = args.get("file_ids")
    ids = int_list(raw) if _given(raw) else context_ids(ctx)
    names = [file_said(conn, i) for i in ids]
    rows = (Row("页签", where),)
    if not names:
        return Brief(f"把文件存进{where}（没给是哪几份）。", rows=rows, unit="份")
    if len(names) == 1:
        return Brief(f"把{names[0]}存进{where}。", rows=rows, unit="份")
    return Brief(f"把 {len(names)} 份文件存进{where}：{listed(names, '份')}。", rows=rows,
                 lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="份")
