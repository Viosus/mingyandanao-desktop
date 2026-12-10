"""「整理分类」：一批知识页交给模型提议放进哪个文件夹、带哪些标签，人在审核窗里勾了才放（2026-11-08）。

用户拍板（计划第四节）：导入时**不让 AI 自动归类**——选了文件夹进那个文件夹，没选进「未分类」；把现有的几十页收拾好
靠这一步：AI 出建议、人勾了才放。电脑版（审核窗 `activity/kb_sort_dialog.py`）与网页版同一份。

分工（铁律 1）：
- **模型只交建议**：每 `sort_batch` 页问一次（编号、标题、类型、原件名、正文开头 `sort_excerpt_chars` 字 + 已有文件夹路径 +
  已有标签——**只是看的人看得见的那几页上的**，`classify.vocabulary`：别人的个人页上的标签不交给百炼，2026-11-08 复核），
  只回 `{"items":[{"id":…,"folder":"工艺/钢化","tags":["钢化"]}]}`。提示词在 `config/prompt_kb_classify.md`
  ——**不能叫 `prompt_knowledge_*.md`**（`sources.SHIPPED_GLOB` 会当成随程序发的知识页读进来）。
- **程序核**（`read_reply`）：编号得在这一批里；路径过文件夹名的规矩与层数（`classify.split_path`），不合规、或模型写了空串
  （看不出放哪儿）的那一格照现在的；已有的照树上那一个；新的标「（新建）」，这一次合起来要新建的文件夹（各层分开数）
  不超过 `sort_new_folders` 个，超了那一条照现在的；标签归一、照已有写法、截到上限（`classify.norm_tags` / `fit_tags`）。
  对不上的丢掉。
- **落库是 `apply`**：服务端整份重新核一遍（网页版的审核窗交回来的东西不信），先建浅层再建深层文件夹，标签按框里写的换。
  结果「已放好 12 页，新建 3 个文件夹。」；模型用不上「没整理成：原因」。界面上不说 AI 做了什么（2026-10-15）。

权限（计划第四节）：要「维护知识库」；**全是自己的个人页时放行，但只放进已有的文件夹**——`suggest` 按 `sort_new_folders = 0`
问、建议里的新路径丢掉，`apply` 再核一遍、带新文件夹的那几条不放（同 `.erpfkb.md` 导入时没权限只放进已有的）。
外协、看不到公司知识库、岗位用不了那一段的不能（同 `classify` 的闸）。
往百炼交的是标题、正文开头、原件名（`docs/数据去向与风险.md` 记着）。

纯 bll、零 Qt；网页服务端也 import 这里，只用 Python 3.10 的写法。**`suggest` 会打网**，只在后台线程里调。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

#: 提示词文件（只给模型看）
PROMPT_FILE = "prompt_kb_classify.md"
#: 新建的路径在建议里摆成「工艺 / 钢化（新建）」
NEW_MARK = "（新建）"
#: 提示词读不出时的兜底（同那份文件的意思，短一些；只给模型看）
_FALLBACK_RULES = ("把下面这几页公司资料放进文件夹、打上标签。只输出一个 JSON 对象："
                   '{"items": [{"id": 编号, "folder": "文件夹路径", "tags": ["标签"]}]}。'
                   "每一页交一条，id 照给你的编号抄；看不出该放哪儿的，folder 写空串。"
                   "folder 用「/」隔开，最多 {max_depth} 层，优先用已有的文件夹；{new_rule}"
                   "每层不超过 {name_chars} 个字；tags 每页最多 {max_tags} 个、每个不超过 {tag_chars} 个字。")
NOTHING_SAID = "没有要整理的页。"
NO_FORMAT_SAID = "模型这次没有按格式回答"
CUT_SAID = "模型交回来的内容被截断了"


@dataclass
class Suggestion:
    """一页的建议。`folder` 是建议的路径（各层名字，() = 未分类）；`folder_id` 是它在树上的编号（0 = 未分类，新路径是 None）；
    `prefill` = 标签框预填的「现有 + 建议」；`changed` = 和现在的不一样（审核窗预先勾上）。"""

    page: object
    ref: str
    title: str
    current_folder: int = 0
    current_path: str = "未分类"
    current_tags: tuple = ()
    folder: tuple = ()
    folder_id: int | None = 0
    new: bool = False
    tags: tuple = ()
    prefill: tuple = ()
    changed: bool = False

    @property
    def folder_text(self) -> str:
        """下拉里摆的那一项：「工艺 / 钢化」「工艺 / 钢化（新建）」「未分类」。"""
        from bll.knowledge.classify import NONE_NAME, PATH_SEP

        text = PATH_SEP.join(self.folder) or NONE_NAME
        return text + NEW_MARK if self.new else text

    @property
    def choice(self) -> tuple:
        """交给 `apply` 的那一条（照建议原样）：(页, 文件夹编号或新路径, 标签)。"""
        return self.page, (self.folder if self.new else self.folder_id), self.prefill


@dataclass
class Suggested:
    """一次整理分类的结果。`ok` 为假时 `said` 是没整理成的那一句（「没整理成：原因」/ 权限 / 表没建）；
    `ok` 为真时 `said` 是附带的那一句（「后面 N 页没整理成：原因」，或空串）。`new_paths` = 建议里要新建的路径（各层名字）。"""

    ok: bool
    said: str = ""
    items: list = field(default_factory=list)
    new_paths: list = field(default_factory=list)
    stopped: bool = False
    can_create: bool = False


def _settings(conf: dict | None = None) -> dict:
    from bll.knowledge import classify

    return conf or classify.settings()


def _owner_of(page) -> str:
    return str(getattr(page, "owner", "") or "")


def allowed(pages, section: str) -> tuple[bool, bool, str]:
    """(能不能整理这几页, 能不能新建文件夹, 不能时那一句)。外协、看不到知识库、岗位用不了那一段的不能；
    有「维护知识库」的能、也能新建；没有的只在全是自己的个人页时能、不能新建。判不出当不能。"""
    from bll.auth import caps
    from bll.knowledge import classify
    from bll.knowledge.sources import current_owner_name

    try:
        why = classify._base_refusal(section)                    # noqa: SLF001 - 同一层的闸，判据只此一处
        if why:
            return False, False, why
        if classify.can_edit(section):
            return True, True, ""
        me = current_owner_name()
        pages = list(pages or ())
        if pages and me and all(_owner_of(p) == me for p in pages):
            return True, False, ""
        _ok, why = caps.check(caps.KB_EDIT)
        return False, False, why or caps.denied_said(caps.KB_EDIT)
    except Exception as exc:  # noqa: BLE001 - 判不出就当不能（往紧的方向错）
        print(f"[kb-sort] 判不出能不能整理: {exc!r}", file=sys.stderr, flush=True)
        return False, False, "判不出能不能整理"


def scope_pages(shelf, rows, section: str, selected=None, conf: dict | None = None) -> tuple[list, str]:
    """整理哪几页：选中的那几行；没选就是这个页签「未分类」里的全部。只留这一棵树上、认得出 page_ref 的页；
    最多 `sort_max_pages` 页，多出来的说一句。纯函数，不连库。"""
    from bll.knowledge import classify

    conf = _settings(conf)
    pages = list(selected) if selected else classify.pick(shelf, rows, classify.NONE_KEY)
    pages = [p for p in pages if classify.ref_of(p) and classify.section_of(p) == section]
    cap = conf["sort_max_pages"]
    if len(pages) > cap:
        return pages[:cap], f"一次最多整理 {cap} 页，这一次整理前 {cap} 页。"
    return pages, ""


def _model_name(conf: dict) -> str:
    """`sort_model` → ai_routing.yaml 的 fast_model → 空（= llm.yaml 的 text 段）。同 `profile._model_name` 的口径。"""
    if conf.get("sort_model"):
        return str(conf["sort_model"])
    try:
        from bll.config import load_ai_routing_config

        routing = load_ai_routing_config() or {}
        if routing.get("enabled", True):
            return str(routing.get("fast_model") or "").strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _rules(conf: dict, can_create: bool, budget: int) -> str:
    from bll.config import load_prompt_text

    try:
        text, _where = load_prompt_text(PROMPT_FILE)
    except Exception:  # noqa: BLE001 - 读不出用兜底那一份
        text = ""
    text = (text or "").strip() or _FALLBACK_RULES
    if can_create and budget > 0:
        new_rule = f"已有的文件夹都不合适时可以新建，这一批最多新建 {budget} 个；新建的名字要短、要像一个分类。"
    else:
        new_rule = "不许新建文件夹：已有的都不合适，folder 就写空串。"
    for key, value in (("max_depth", conf["max_depth"]), ("name_chars", conf["name_chars"]),
                       ("max_tags", conf["max_tags"]), ("tag_chars", conf["tag_chars"]), ("new_rule", new_rule)):
        text = text.replace("{" + key + "}", str(value))      # 不用 str.format：提示词里有 JSON 的花括号
    return text


def _excerpt(body: str, limit: int) -> str:
    text = " ".join(str(body or "").split())
    return text[:limit] + ("……" if len(text) > limit else "")


def prompt_for(batch, *, shelf, section: str, conf: dict, can_create: bool, budget: int, names: dict,
               known=None) -> str:
    """一批页交给模型的那一份（规矩 + 已有文件夹 + 已有标签 + 这一批）。编号是这一批里的序号（1 起）。纯函数。
    `known` = 「已有的标签」那一行摆哪些（`suggest` 交他看得见的那几页上的，`classify.vocabulary`）；不给就只摆这一批自己的
    （2026-11-08 复核：原先摆 `labels` 里每一页的标签，别人的个人页上的标签也跟着交给了百炼）。"""
    from bll.knowledge.model import kind_zh

    ok = bool(getattr(shelf, "ok", False))
    folders = [path for _fid, path in shelf.choices(section, with_none=False)] if ok else []
    tags = (list(known) if known is not None else shelf.known_tags(batch)) if ok else []
    lines = [_rules(conf, can_create, budget), "", "已有的文件夹：", *(folders or ["（还没有文件夹）"]), "",
             "已有的标签：" + ("、".join(tags) if tags else "（还没有标签）"), "", "这一批："]
    for i, page in enumerate(batch, start=1):
        orig = names.get(str(getattr(page, "id", "")), "") or "未提供"
        lines.append(f"【编号 {i}】标题：{page.title}｜类型：{kind_zh(page)}｜原件：{orig}")
        lines.append(f"正文开头：{_excerpt(page.body, conf['sort_excerpt_chars'])}")
    return "\n".join(lines)


def _reason(exc: Exception) -> str:
    from bll.ai.llm_client import LlmError

    if isinstance(exc, LlmError):
        lines = str(exc).strip().splitlines()
        return (lines[0] if lines else "连不上模型服务").rstrip("。")
    print(f"[kb-sort] 问模型出错: {exc!r}", file=sys.stderr, flush=True)
    return "问模型时出错了"


def _index_of(raw, n: int) -> int | None:
    if isinstance(raw, bool):
        return None
    try:
        idx = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return idx if 1 <= idx <= n else None


def new_nodes(shelf, section: str, paths) -> set[tuple]:
    """这几条路径里树上还没有的那几层（每一层按「到这一层为止的各层名字」算一个）：新建文件夹按它数。纯函数。"""
    out: set[tuple] = set()
    for parts in paths:
        for depth in range(1, len(parts) + 1):
            prefix = tuple(parts[:depth])
            if shelf.resolve_path(section, prefix) is None:
                out.add(prefix)
    return out


def read_reply(obj, batch, *, shelf, section: str, conf: dict, can_create: bool,
               new_paths: list, budget: int, known=None) -> list[Suggestion]:
    """模型回的那一份 → 这一批的建议（文件头「程序核」那几条）。`new_paths` 是这一次已经提议过的新路径（就地追加），
    合起来要新建的文件夹不超过 `budget` 个（`new_nodes`）。`known` = 标签照哪一份写法（同 `prompt_for`，不给就只照这一批的）。
    纯函数（不连库）。"""
    from bll.knowledge import classify

    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        return []
    known = (list(known) if known is not None else shelf.known_tags(batch)) if getattr(shelf, "ok", False) else []
    seen: set[int] = set()
    out: list[Suggestion] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        idx = _index_of(item.get("id"), len(batch))
        if idx is None or idx in seen:
            continue
        seen.add(idx)
        page = batch[idx - 1]
        cur_fid = shelf.folder_of(page)
        cur_tags = tuple(shelf.tags_of(page))
        folder, folder_id, new = shelf.path_of(cur_fid), cur_fid, False      # 看不出 / 不合规：这一格照现在的
        raw_folder = item.get("folder")
        parts, why = classify.split_path(raw_folder if isinstance(raw_folder, (str, list)) else None, conf)
        if parts and not why:
            found = shelf.resolve_path(section, parts)
            if found is not None:
                folder, folder_id = shelf.path_of(found), found
            elif can_create and (parts in new_paths
                                 or len(new_nodes(shelf, section, [*new_paths, parts])) <= budget):
                if parts not in new_paths:
                    new_paths.append(parts)
                folder, folder_id, new = parts, None, True
        raw_tags = item.get("tags")
        tags, _lost = classify.fit_tags(
            classify.norm_tags(raw_tags if isinstance(raw_tags, (list, str)) else [], known=known), conf)
        merged: list[str] = list(cur_tags)
        have = {classify.fold(t) for t in merged}
        for t in tags:
            if classify.fold(t) not in have:
                have.add(classify.fold(t))
                merged.append(t)
        prefill, _lost2 = classify.fit_tags(merged, conf)
        changed = new or folder_id != cur_fid or list(prefill) != list(cur_tags)
        out.append(Suggestion(page=page, ref=classify.ref_of(page), title=str(getattr(page, "title", "")),
                              current_folder=cur_fid, current_path=shelf.path_text(cur_fid), current_tags=cur_tags,
                              folder=tuple(folder), folder_id=folder_id, new=new, tags=tuple(tags),
                              prefill=tuple(prefill), changed=bool(changed)))
    return out


def suggest(conn, pages, *, section: str, shelf=None, conf: dict | None = None, llm_cfg: dict | None = None,
            chat_fn=None, should_stop=None, progress=None, names: dict | None = None) -> Suggested:
    """问模型要建议（文件头）。`pages` 是要整理的那几页（`scope_pages` 挑好的）；`names` = {页 id: 原件名}，
    不给就按 `originals.describe` 现取（看不见的原件不交名字）。`progress(做到第几页, 共几页)` 每一批之前调。
    **会打网**，永不抛。`chat_fn` 给测试用（不给 = `llm_client.chat`，这时先看模型配齐了没有）。"""
    from bll.knowledge import classify

    conf = _settings(conf)
    stop = should_stop or (lambda: False)
    pages = [p for p in pages or () if classify.ref_of(p) and classify.section_of(p) == section]
    if not pages:
        return Suggested(ok=False, said=NOTHING_SAID)
    ok, can_create, why = allowed(pages, section)
    if not ok:
        return Suggested(ok=False, said=f"{why}，没有整理。")
    if shelf is None:
        shelf = classify.load(conn)
    if not getattr(shelf, "ok", False):
        return Suggested(ok=False, said=shelf.said, can_create=can_create)
    fn = chat_fn
    if fn is None:
        from bll.knowledge.rule_keys import model_ready

        ready, why = model_ready(llm_cfg)
        if not ready:
            return Suggested(ok=False, said=f"没整理成：{why}。", can_create=can_create)
        from bll.ai.llm_client import chat as fn
    if names is None:
        names = {}
        if conn is not None:
            try:
                from bll.knowledge import originals

                names = {k: v.name for k, v in originals.describe(conn, pages, shelf=shelf).items()
                         if v is not None and v.visible}
            except Exception as exc:  # noqa: BLE001 - 原件名读不出就不给（不拦整理）
                print(f"[kb-sort] 读原件名出错: {exc!r}", file=sys.stderr, flush=True)
    budget = conf["sort_new_folders"] if can_create else 0
    # 「已有的标签」只摆他看得见的那几页上的（公司共享的、自己的个人页、文件里的页，这一棵树上）：别人的个人页上的标签
    # 不交给百炼、也不拿来当写法（2026-11-08 复核）。没有连接时只摆这一次要整理的这几页自己的
    known = classify.vocabulary(conn, shelf, section=section) if conn is not None else shelf.known_tags(pages)
    model = _model_name(conf)
    from bll.ai.llm_client import extract_json_object

    out = Suggested(ok=True, can_create=can_create)
    step = conf["sort_batch"]
    answered = 0
    for start in range(0, len(pages), step):
        if stop():
            out.stopped = True
            break
        if progress is not None:
            try:
                progress(start, len(pages))
            except Exception:  # noqa: BLE001 - 报进度出错不拦整理
                pass
        batch = pages[start:start + step]
        prompt = prompt_for(batch, shelf=shelf, section=section, conf=conf, can_create=can_create, budget=budget,
                            names=names, known=known)
        try:
            result = fn([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0, model=model,
                        thinking=False, should_stop=stop, stream_cb=lambda _piece: None)
        except Exception as exc:  # noqa: BLE001 - 模型那头的错只说原因
            why = _reason(exc)
            if not answered:
                return Suggested(ok=False, said=f"没整理成：{why}。", can_create=can_create)
            out.said = f"后面 {len(pages) - start} 页没整理成：{why}。"
            break
        if getattr(result, "stopped", False) or stop():
            out.stopped = True
            break
        obj = extract_json_object(str(getattr(result, "content", "") or ""))
        if not isinstance(obj, dict):
            why = CUT_SAID if getattr(result, "truncated", False) else NO_FORMAT_SAID
            if not answered:
                return Suggested(ok=False, said=f"没整理成：{why}。", can_create=can_create)
            out.said = f"后面 {len(pages) - start} 页没整理成：{why}。"
            break
        answered += 1
        out.items += read_reply(obj, batch, shelf=shelf, section=section, conf=conf, can_create=can_create,
                                new_paths=out.new_paths, budget=budget, known=known)
    if out.stopped and not out.items:
        return Suggested(ok=False, said="", stopped=True, can_create=can_create)
    return out


def _target(folder) -> tuple[str, object]:
    """审核窗交回来的那一格：("id", 编号) / ("path", 路径) / ("none", 0)。**只有整数算编号**（名字可能就是「2024」）。"""
    from bll.knowledge.classify import NONE_NAME

    if folder is None or isinstance(folder, bool):
        return "none", 0
    if isinstance(folder, int):
        return ("none", 0) if folder <= 0 else ("id", folder)
    if isinstance(folder, str):
        text = folder.strip()
        if text.endswith(NEW_MARK):
            text = text[:-len(NEW_MARK)].strip()
        if not text or text == NONE_NAME:
            return "none", 0
        return "path", text
    try:
        return "path", tuple(str(x) for x in folder)
    except TypeError:
        return "none", 0


def _rows_of(choices) -> list[tuple]:
    rows: list[tuple] = []
    for c in choices or ():
        if isinstance(c, Suggestion):
            rows.append(c.choice)
        elif isinstance(c, (list, tuple)) and c:
            rows.append((c[0], c[1] if len(c) > 1 else None, c[2] if len(c) > 2 else ()))
    return rows


def apply(conn, choices, *, section: str, updated_by: str = "") -> tuple[bool, str]:
    """把人勾了的那几条放进去（审核窗「应用选中」、网页版的整理分类）：`choices` = [(页, 文件夹, 标签)] 或 `Suggestion`；
    文件夹是编号（整数，0 = 未分类）/ 路径（「工艺 / 钢化」「工艺 / 钢化（新建）」、几层名字）/ None（未分类），
    标签按框里写的整个换。**整份重新核一遍**：闸、这一棵树、名字与层数、新文件夹的个数（`sort_new_folders`）、
    没有「维护知识库」时带新文件夹的那几条不放；先建浅层再建深层文件夹。
    返回 (成没成, 那一句)：「已放好 12 页，新建 3 个文件夹。」。"""
    from bll.knowledge import classify

    conf = _settings()
    rows = [r for r in _rows_of(choices) if classify.ref_of(r[0])]
    if not rows:
        return False, classify.NOTHING_SAID
    ok, can_create, why = allowed([p for p, _f, _t in rows], section)
    if not ok:
        return False, f"{why}，没有整理。"
    shelf = classify.load(conn)
    if not shelf.ok:
        return False, shelf.said
    planned: list[tuple] = []          # (页, ("id", 编号) / ("path", 各层名字), 标签)
    new_paths: list[tuple] = []
    skipped_new = bad = 0
    for page, folder, tags in rows:
        if classify.section_of(page) != section:
            bad += 1
            continue
        kind, value = _target(folder)
        if kind == "none":
            planned.append((page, ("id", 0), tags))
            continue
        if kind == "id":
            f = shelf.folders.get(int(value))
            if f is None or f.section != section:
                bad += 1
                continue
            planned.append((page, ("id", f.id), tags))
            continue
        parts, why = classify.split_path(value, conf)
        if why:
            bad += 1
            continue
        found = shelf.resolve_path(section, parts) if parts else 0
        if found is not None:
            planned.append((page, ("id", found), tags))
            continue
        if not can_create or (parts not in new_paths
                              and len(new_nodes(shelf, section, [*new_paths, parts])) > conf["sort_new_folders"]):
            skipped_new += 1
            continue
        if parts not in new_paths:
            new_paths.append(parts)
        planned.append((page, ("path", parts), tags))
    before = shelf.count(section)
    made: dict[tuple, int] = {}
    unmade_why = ""
    for parts in sorted(new_paths, key=len):                    # 先建浅层再建深层
        fid, said = classify.ensure_path(conn, section, parts, create=True, updated_by=updated_by, shelf=shelf)
        if fid is None:
            unmade_why = unmade_why or said
            continue
        made[parts] = fid
    created = max(0, shelf.count(section) - before)
    entries: list[tuple] = []
    unmade = 0
    for page, (kind, value), tags in planned:
        if kind == "path":
            if value not in made:
                unmade += 1
                continue
            entries.append((page, made[value], tags))
        else:
            entries.append((page, int(value), tags))
    notes = ""
    if unmade:
        notes += f"另有 {unmade} 页没有放：{unmade_why.rstrip('。') or '新文件夹没建成'}。"
    if skipped_new:
        notes += f"另有 {skipped_new} 页要放进新文件夹，没有放。"
    if bad:
        notes += f"另有 {bad} 页的文件夹不对，没有放。"
    if not entries:
        return False, (f"新建了 {created} 个文件夹。" if created else "") + (notes or classify.NOTHING_SAID)
    n, dropped, why = classify.place(conn, entries, updated_by=updated_by)
    if why:
        return False, why
    said = f"已放好 {n} 页，新建 {created} 个文件夹。" if created else f"已放好 {n} 页。"
    if dropped:
        said += f"另有 {dropped} 个标签没有收（一页最多 {conf['max_tags']} 个、每个最多 {conf['tag_chars']} 个字）。"
    return True, said + notes


__all__ = ["CUT_SAID", "NEW_MARK", "NOTHING_SAID", "NO_FORMAT_SAID", "PROMPT_FILE", "Suggested", "Suggestion",
           "allowed", "apply", "new_nodes", "prompt_for", "read_reply", "scope_pages", "suggest"]
