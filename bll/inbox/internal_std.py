"""客户加工要求对内控标准：哪几条跟厂里的内控标准不一样（2026-11-08）。

用户原话：「（青县）内控质量标准是公司的内控标准，内勤在下单的时候需要AI检测客户加工要求，标注出与内控标准不同处」。
问过拍的三条：**两级都比**（内控标准把一项分成 A 级、B 级的，每一处不同都写清跟两级的关系：「严于内控」「严于B级、A级做得到」
「松于内控」）；**每一单的文件 + 客户自带的标准**（合同、下单资料、聊天、图纸上写的质量 / 检验 / 包装要求与加工方式那几句，
再加上客户自带的标准文件逐条）；锦绣前程那一份导进公司库、当场生效。

分工（铁律 1：AI 读语义，程序把关、程序检索、程序存）
------------------------------------------------------
1. **客户的要求从哪来**（零模型，不另取件）：读文件那一步存下的原句——质量 / 检验 / 包装那几句（`FileFacts.quality`，
   2026-11-08 起读文件时另抄，`ai_read.READER_REV` 7）、加工方式那几句（`FileFacts.requirements`）；这份要是客户自带的加工标准，
   再加上它逐条摘出的条款（`standards` 比对记录里的 `clauses`）。都过过「逐字在原文里」那一道。
2. **内控标准是哪几页**（零模型）：知识库里打了「内控标准」标签的参考资料（`model.is_internal_standard`）、公司共享、已确认。
   整份不超过 `full_chars` 字就整份交给模型（锦绣前程那一份六千多字）；超了每一批按客户那几句检索出前几段交（`retrieve.search`）。
3. **逐条比**（`compare`，一批一次模型调用，`config/prompt_inbox_internal_std.md`）：模型只在六个词里选一个（`VERDICTS`）、
   配内控标准里逐字的一句（分级的项另配另一级那一格）、一句话说差在哪；程序核两句都逐字在交给它的内控标准里、why 里的数
   在客户原句与那两句里、组号对得上——std_quote 核不上整条丢、std_quote2 核不上只丢那一句、why 核不上只留结论。
   出处（「（青县）内控质量标准 · 3.尺寸公差(mm)」）由程序照那一句落在哪一节找（`cite_of`），不让模型写。
4. **存**：一份文件存一份（`facts_store`，键 `ics-<文件指纹>`，公司共享、表不在退回本机）；记着比的是哪几句（`lines`）、
   比的是哪一版内控标准（`std_sig`），两样都没变就不再比。同一单另一份文件里、同一版内控标准下比过的同一句直接拿来用，不再问模型。
   只比近 `ai.auto_read_days` 天登记的文件、标成「客户加工标准」的、人点了「让 AI 读一遍」的（同读文件那一条）；
   老文件存着的照摆。一时没成（连不上、停止）不存、下一轮再来；没按格式回答这种重来多半一样的，记一行、下一次这几句或内控标准
   变了才再比。

页签上「客户要求与内控标准不同（N）」一组排在「客户标准与国标不同」上面：一条一行（哪一项与结论、客户原句、内控出处与原句；
差在哪、出自哪份在悬停里），「内控标准里没写」「与内控标准一致」两小组收着；整理页的「临时信息」带不同的那几条（`handoff`），
转合同时模型看得见——这就是用户说的「标注出与内控标准不同处」。

花钱：一份文件每 `batch` 句一次（缺省 12 句一次），模型用强模型（`internal_std.model` 留空 = `ai_routing.yaml` 的 heavy_model）；
一句话只比一次（同一单里别的文件比过的直接用）。纯 bll、零 Qt；模型调用只在 `compare` 里。
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import unicodedata
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)

#: 读后记录那张表里这一种记录的键前缀
KEY_PREFIX = "ics-"
#: 存进去的版本（提示词 / 格式改了、老的要作废时加一）
SPEC_VERSION = 1
#: 设置的代码层缺省（`config/inbox.example.yaml` 的 `internal_std` 段同值；升级机器读不到新增段那个坑）
DEFAULTS = {"enabled": True, "model": "", "full_chars": 24000, "max_lines": 40, "top_k": 3,
            "excerpt_chars": 800, "batch": 12}
#: 模型只许交的六个结论
STRICTER = "严于内控"
STRICTER_THAN_B = "严于B级"
LOOSER = "松于内控"
OTHER = "不同"
SAME = "一致"
SILENT = "内控没写"
VERDICTS = (STRICTER, STRICTER_THAN_B, LOOSER, OTHER, SAME, SILENT)
DIFFERENT = (STRICTER, STRICTER_THAN_B, LOOSER, OTHER)
#: 页签、临时信息上怎么写结论（「严于B级」那一个要说清 A 级做得到，用户拍板「两级都比」）
VERDICT_ZH = {STRICTER_THAN_B: "严于B级、A级做得到"}
#: 不同的那几条怎么排：严的在前
_ORDER = {STRICTER: 0, STRICTER_THAN_B: 1, OTHER: 2, LOOSER: 3}
_WHY_MAX = 80
_QUOTE_MAX = 120
_TOPIC_MAX = 15
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
STRONG_WHY = "客户加工要求对内控标准逐条比"


@dataclass
class Diff:
    """一条客户要求与内控标准的比对（页签、临时信息、AI 工具摆的就是它）。"""

    file_id: int | None
    file_name: str
    topic: str
    quote: str                 # 客户原句
    verdict: str               # VERDICTS 之一
    cite: str = ""             # 内控标准出处（「（青县）内控质量标准 · 3.尺寸公差(mm)」）
    std_quote: str = ""        # 内控标准原句
    std_quote2: str = ""       # 分级的项另一级那一格
    why: str = ""

    @property
    def different(self) -> bool:
        return self.verdict in DIFFERENT

    @property
    def unmatched(self) -> bool:
        return self.verdict == SILENT

    @property
    def verdict_zh(self) -> str:
        return VERDICT_ZH.get(self.verdict, self.verdict)


@dataclass
class ScanReport:
    read: int = 0                       # 这一轮比了几份
    stored_where: set = field(default_factory=set)
    retry: bool = False                 # 有一时没成的
    stopped: bool = False
    said: list = field(default_factory=list)


# ---------------------------------------------------------------- 设置

def params(settings: dict | None) -> dict:
    got = (settings or {}).get("internal_std") if isinstance(settings, dict) else None
    out = dict(DEFAULTS)
    if isinstance(got, dict):
        for k in DEFAULTS:
            if got.get(k) is not None:
                out[k] = got[k]
    for k in ("full_chars", "max_lines", "top_k", "excerpt_chars", "batch"):
        try:
            out[k] = max(1, int(out[k]))
        except (TypeError, ValueError):
            out[k] = DEFAULTS[k]
    return out


def enabled(settings: dict | None) -> bool:
    val = params(settings).get("enabled", True)
    if isinstance(val, str):
        return val.strip().lower() not in ("false", "0", "no", "off", "否")
    return bool(val)


def model_name(settings: dict | None) -> str:
    """用哪个模型：`internal_std.model`；留空 = 强模型（`ai_routing.yaml` 的 heavy_model，再空 = llm.yaml text 段）。"""
    name = str(params(settings).get("model") or "").strip()
    if name:
        return name
    try:
        from bll.ai.router import pick_route

        return str(pick_route("", strong=STRONG_WHY).model or "")
    except Exception:  # noqa: BLE001 - 分流配置读不出就不覆盖模型名
        _log.exception("内控标准比对取强模型名出错")
        return ""


# ---------------------------------------------------------------- 内控标准是哪几页（零模型）

def reference_pages(pages) -> list:
    """知识库里的内控标准：打了「内控标准」标签的参考资料（`model.is_internal_standard`）、公司共享、已确认。"""
    from bll.knowledge.model import is_internal_standard

    return [p for p in pages or [] if is_internal_standard(p) and not getattr(p, "owner", "")
            and getattr(p, "status", "") == "confirmed"]


def _squash(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def standard_text(refs: list) -> str:
    """几页内控标准拼成一段（整份交给模型时就是它）：每页一个「【标题】」开头。"""
    return "\n\n".join(f"【{getattr(p, 'title', '') or ''}】\n{getattr(p, 'body', '') or ''}".strip() for p in refs)


def std_sig(refs: list) -> str:
    """这一版内控标准的指纹（标题 + 正文）：改了一个字，存着的比对就当这一版没比过。"""
    return hashlib.sha1(standard_text(refs).encode("utf-8")).hexdigest()[:16] if refs else ""


def _sections(page) -> list[tuple[str, str]]:
    """一页内控标准按「### 」标题切成几节：[(标题, 那一节的正文)]；第一个标题之前那一截标题是空串。"""
    out: list[tuple[str, str]] = []
    head, buf = "", []
    for line in str(getattr(page, "body", "") or "").splitlines():
        if line.startswith("### "):
            out.append((head, "\n".join(buf)))
            head, buf = line[4:].strip(), []
        else:
            buf.append(line)
    out.append((head, "\n".join(buf)))
    return [(h, t) for h, t in out if t.strip() or h]


def cite_of(quote: str, refs: list) -> str:
    """内控标准里那一句落在哪一页哪一节：「标题 · 节」（落在第一个标题之前就只写标题）。找不到回空串。
    **落在几节里的只写标题**（2026-11-08 真跑：模型只抄了一格「不允许」，原文里好几节都有，第一处是「2.原片杂质」，
    出处就写错了一节）——宁可少写一节，不写错。"""
    sq = _squash(quote)
    if not sq:
        return ""
    for p in refs:
        title = str(getattr(p, "title", "") or "")
        heads = [head for head, text in _sections(p) if sq in _squash(text)]
        if len(heads) == 1:
            return f"{title} · {heads[0]}" if heads[0] else title
        if heads or sq in _squash(getattr(p, "body", "") or ""):
            return title                 # 几节里都有，或跨了一个标题行
    return ""


#: 内控标准原句至少多少字（去空白）：只抄一格「不允许」「±1.0」看不出说的是哪一条，摆出来也没用（2026-11-08 真跑）
_QUOTE_MIN = 4


def excerpts(lines: list[dict], refs: list, settings: dict | None) -> str:
    """交给模型的那一段内控标准：整份不超过 `full_chars` 就整份；超了按这一批客户的几句检索前几段（去重、照检索的先后）。"""
    p = params(settings)
    whole = standard_text(refs)
    if len(whole) <= p["full_chars"]:
        return whole
    from bll.knowledge import retrieve

    parts: list[str] = []
    seen: set = set()
    for line in lines:
        query = f"{line.get('topic') or ''} {line.get('quote') or ''}".strip()
        try:
            # 不设「覆盖率」那道门槛：客户那一句常比内控标准的写法长（「中空玻璃胶深不小于12mm」对「胶深≥7mm」），
            # 按覆盖率卡会一段都取不到；字面上沾边的前几段都交，判不判得出由模型说、原句由程序核
            found = retrieve.search(query, refs, top_k=p["top_k"], min_coverage=0.0)
        except Exception:  # noqa: BLE001 - 检索出错当这一句没找到
            _log.exception("内控标准比对检索出错")
            continue
        for h in found.hits:
            text = str(h.chunk.text or "")[: p["excerpt_chars"]]
            mark = _squash(text)
            if mark and mark not in seen:
                seen.add(mark)
                parts.append(f"〔{h.chunk.cite}〕{text}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- 客户的要求从哪来（零模型）

def record_key(f: dict) -> str:
    from bll.inbox.ai_read import fact_key

    return f"{KEY_PREFIX}{fact_key(f)}"


def lines_of(facts, std_record: dict | None, settings: dict | None) -> list[dict]:
    """一份文件里客户的要求：[{"quote", "topic"}]——质量要求原句、客户标准的条款、加工要求原句，按这个先后、
    同一句只收一次、最多 `max_lines` 句。`facts` 是 `ai_read.FileFacts`（没读成的回空表）。"""
    out: list[dict] = []
    seen: set = set()

    def add(quote, topic: str = "") -> None:
        quote = " ".join(str(quote or "").split())
        mark = _squash(quote)
        if quote and mark not in seen:
            seen.add(mark)
            out.append({"quote": quote, "topic": " ".join(str(topic or "").split())[:_TOPIC_MAX]})

    if facts is not None and getattr(facts, "ok", False):
        for q in getattr(facts, "quality", None) or []:
            add(q)
    if isinstance(std_record, dict) and std_record.get("standard"):
        for c in std_record.get("clauses") or []:
            if isinstance(c, dict):
                add(c.get("quote"), str(c.get("topic") or ""))
    if facts is not None and getattr(facts, "ok", False):
        for q in getattr(facts, "requirements", None) or []:
            add(q)
    return out[: params(settings)["max_lines"]]


def candidates(data, settings: dict | None, *, include_old: bool = False, now=None) -> list[dict]:
    """这一单里该比的文件：标成「客户加工标准」的一律要；别的只看近 `ai.auto_read_days` 天登记的（人点「让 AI 读一遍」时全看）。
    图纸、图片照样算——它们的字读文件那一步早抄出来了，这里不再取件。"""
    from bll.inbox import ai_read, standards

    ai = (settings or {}).get("ai") or {}
    try:
        days = int(ai.get("auto_read_days") or 14)
    except (TypeError, ValueError):
        days = 14
    if now is None:
        from bll import clock

        now = clock.now()                # 北京时间（登记时间是库里的北京时间）
    return [f for f in getattr(data, "files", None) or []
            if include_old or standards.forced(f) or ai_read._recent(f, days, now)]  # noqa: SLF001


# ---------------------------------------------------------------- 逐条比（模型）

def _prompt_head() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_internal_std.md")
    if not rules.strip():
        rules = ("逐组判断客户这一条与本厂内控标准是什么关系（严于内控 / 严于B级 / 松于内控 / 不同 / 一致 / 内控没写），"
                 "配一句内控标准逐字原句，"
                 '只输出 {"pairs": [{"i", "topic", "verdict", "std_quote", "std_quote2", "why"}]}。')
    return rules.strip()


def prompt_of(group: list[dict], standard: str) -> str:
    asks = "\n".join(f"【第 {i} 组】{line['quote']}" for i, line in group)
    return (f"{_prompt_head()}\n\n【本厂的内控标准】\n{standard}\n\n【客户这一单的要求】\n{asks}\n\n"
            "再说一遍：std_quote 逐字抄内控标准，只输出那一个 JSON。")


def _ask(prompt: str, settings: dict, *, should_stop=None, cfg=None) -> tuple[dict | None, str, bool]:
    """问一次模型。返回 (JSON, 没成的说明, 没成是不是一时的)。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0,
                      model=model_name(settings), thinking=bool((settings.get("ai") or {}).get("thinking", False)),
                      should_stop=should_stop, stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc), bool(getattr(exc, "retryable", True))
    if result.stopped:
        return None, "已停下来了", True
    if result.truncated:
        return None, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[inbox] 内控标准比对不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答", False
    return obj, "", False


def gate_pairs(raw, group: list[tuple[int, dict]], standard: str, refs: list) -> tuple[list[dict], list[str]]:
    """模型交回的几组 → 站得住的与丢掉的原因（文件头第 3 条）。"""
    by_i = {int(i): line for i, line in group}
    body = _squash(standard)
    kept: list[dict] = []
    dropped: list[str] = []
    done: set = set()
    items = raw.get("pairs") if isinstance(raw, dict) else None
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        try:
            i = int(it.get("i"))
        except (TypeError, ValueError):
            dropped.append("一组没写组号")
            continue
        if i not in by_i or i in done:
            dropped.append(f"第 {i} 组对不上")
            continue
        line = by_i[i]
        topic = " ".join(str(it.get("topic") or "").split())[:_TOPIC_MAX] or line.get("topic") or line["quote"][:12]
        verdict = " ".join(str(it.get("verdict") or "").split())
        if verdict not in VERDICTS:
            dropped.append(f"「{line['quote'][:20]}」的结论「{verdict}」不是六个词之一")
            continue
        std_quote = " ".join(str(it.get("std_quote") or "").split())
        std_quote2 = " ".join(str(it.get("std_quote2") or "").split())
        cite = ""
        if verdict == SILENT:
            std_quote = std_quote2 = ""
        else:
            if not std_quote or len(std_quote) > _QUOTE_MAX or _squash(std_quote) not in body:
                dropped.append(f"「{line['quote'][:20]}」配的内控标准原句在内控标准里找不到")
                continue
            if len(_squash(std_quote)) < _QUOTE_MIN:
                dropped.append(f"「{line['quote'][:20]}」配的内控标准原句太短，看不出是哪一条")
                continue
            if std_quote2 and (len(std_quote2) > _QUOTE_MAX or _squash(std_quote2) not in body
                               or len(_squash(std_quote2)) < _QUOTE_MIN or _squash(std_quote2) == _squash(std_quote)):
                std_quote2 = ""                         # 另一级那一格核不上：只丢这一句
            cite = cite_of(std_quote, refs)
        why = " ".join(str(it.get("why") or "").split())[:_WHY_MAX]
        allowed = _squash(line["quote"]) + _squash(std_quote) + _squash(std_quote2)
        if any(n not in allowed for n in _NUM_RE.findall(_squash(why))):
            why = ""                                   # 说法里的数在原句里都没有：只留结论，不留那句
        done.add(i)
        kept.append({"quote": line["quote"], "topic": topic, "verdict": verdict, "std_quote": std_quote,
                     "std_quote2": std_quote2, "cite": cite, "why": why})
    return kept, dropped


def compare(lines: list[dict], refs: list, settings: dict, *, should_stop=None,
            cfg=None) -> tuple[list[dict] | None, list[str], str, bool]:
    """分批问模型。返回 (比对结果, 丢掉的原因, 没成的说明, 没成是不是一时的)。"""
    p = params(settings)
    pairs: list[dict] = []
    dropped: list[str] = []
    numbered = list(enumerate(lines, start=1))
    for start in range(0, len(numbered), p["batch"]):
        if should_stop is not None and should_stop():
            return None, dropped, "已停下来了", True
        group = numbered[start:start + p["batch"]]
        standard = excerpts([line for _i, line in group], refs, settings)
        if not standard.strip():
            continue                                   # 检索不到一段：这几句不比（不替内控标准说没写）
        obj, err, transient = _ask(prompt_of(group, standard), settings, should_stop=should_stop, cfg=cfg)
        if obj is None:
            return None, dropped, err, transient
        kept, lost = gate_pairs(obj, group, standard, refs)
        pairs.extend(kept)
        dropped.extend(lost)
        answered = {_squash(k["quote"]) for k in kept}
        for _i, line in group:
            if _squash(line["quote"]) not in answered and not any(f"「{line['quote'][:20]}」" in d for d in lost):
                dropped.append(f"「{line['quote'][:20]}」这一组模型没交")
    return pairs, dropped, "", False


# ---------------------------------------------------------------- 跑一单、存

def stored_many(conn, files: list) -> dict:
    """这几份文件存着的比对记录：{键: 记录}。永不抛。"""
    from bll.inbox import facts_store

    keys = [record_key(f) for f in files]
    if not keys:
        return {}
    try:
        return facts_store.get_many(conn, [], SPEC_VERSION, extra={k: SPEC_VERSION for k in keys})
    except Exception:  # noqa: BLE001
        _log.exception("收件箱取内控标准比对记录出错")
        return {}


def fresh(record, lines: list[dict], sig: str) -> bool:
    """存着的这一条还算不算数：比的就是这几句、比的就是这一版内控标准。"""
    if not isinstance(record, dict):
        return False
    return (str(record.get("std_sig") or "") == sig
            and [_squash(x) for x in record.get("lines") or []] == [_squash(x["quote"]) for x in lines])


def store(conn, f: dict, record: dict, settings: dict) -> str:
    from bll.inbox import facts_store

    return facts_store.put(conn, record_key(f), record, model=model_name(settings), spec_version=SPEC_VERSION)


def scan_order(conn, data, settings: dict, pages, *, should_stop=None, cfg=None,
               include_old: bool = False) -> ScanReport:
    """这一单里该比、还没比过（或比的句子 / 内控标准变了）的文件逐份比并存下（后台那一轮调，排在客户标准对国标之后——
    要用它摘出的条款）。一份出错不拖垮别的份。永不抛给调用方以外的东西（调用方再兜一层）。"""
    from bll import clock
    from bll.inbox import ai_read, standards

    report = ScanReport()
    if not enabled(settings):
        return report
    refs = reference_pages(pages)
    if not refs:
        return report                                  # 知识库里没有内控标准：不比、不说
    sig = std_sig(refs)
    todo = candidates(data, settings, include_old=include_old)
    if not todo:
        return report
    known = ai_read.known_facts(conn, data, settings)
    std_known = standards.stored_many(conn, todo) if standards.enabled(settings) else {}
    mine = stored_many(conn, list(getattr(data, "files", None) or []))
    # 同一单里别的文件、同一版内控标准下比过的句子：直接拿来用（合同与下单资料常写着同一句）
    reuse: dict = {}
    for rec in mine.values():
        if isinstance(rec, dict) and str(rec.get("std_sig") or "") == sig:
            for pr in rec.get("pairs") or []:
                if isinstance(pr, dict) and pr.get("quote"):
                    reuse.setdefault(_squash(pr["quote"]), pr)
    for f in todo:
        if should_stop is not None and should_stop():
            report.stopped = True
            break
        got = ai_read._fact_of(known, f, settings)  # noqa: SLF001
        facts = ai_read.FileFacts.from_dict(got) if isinstance(got, dict) else None
        lines = lines_of(facts, std_known.get(standards.record_key(f)), settings)
        if not lines:
            continue                                   # 这一份没写什么要求：零模型就知道，不存
        old = mine.get(record_key(f))
        if fresh(old, lines, sig):
            continue
        name = data.file_name(f.get("id")) if hasattr(data, "file_name") else str(f.get("id"))
        ready = [dict(reuse[_squash(x["quote"])], quote=x["quote"]) for x in lines if _squash(x["quote"]) in reuse]
        ask = [x for x in lines if _squash(x["quote"]) not in reuse]
        record = {"ok": True, "std_sig": sig, "lines": [x["quote"] for x in lines], "pairs": list(ready),
                  "dropped": [], "judged_at": clock.now_str(),
                  "pages": sorted({str(getattr(p, "title", "") or "") for p in refs})}
        if ask:
            try:
                pairs, lost, err, transient = compare(ask, refs, settings, should_stop=should_stop, cfg=cfg)
            except Exception:  # noqa: BLE001 - 一份出错不拖垮这一单（堆栈进日志）
                _log.exception("内控标准比对 %s 出错", f.get("id"))
                continue
            if pairs is None:
                if transient:
                    report.retry = True                # 一时没成：不存，下一轮再来
                    if should_stop is not None and should_stop():
                        report.stopped = True
                        break
                    continue
                record["ok"] = False                   # 重来多半一样：记一行，这几句或内控标准变了才再比
                record["note"] = err
            else:
                record["pairs"].extend(pairs)
                record["dropped"] = lost
                for pr in pairs:
                    reuse.setdefault(_squash(pr["quote"]), pr)
        where = store(conn, f, record, settings)
        if not where:
            report.retry = True
            report.said.append(f"《{name}》：比对内控标准的结果没存下来")
            continue
        report.stored_where.add(where)
        report.read += 1
    return report


# ---------------------------------------------------------------- 存着的 → 页签上那一组

def records_in(known: dict, data) -> list[tuple[dict, dict]]:
    """这一单文件夹里每份文件存着的比对记录：[(文件, 记录)]，按文件编号。"""
    out = []
    for f in getattr(data, "files", None) or []:
        got = known.get(record_key(f)) if isinstance(known, dict) else None
        if isinstance(got, dict) and got.get("pairs"):
            out.append((f, got))
    return out


def diffs(records: list[tuple[dict, dict]], data) -> list[Diff]:
    """存着的记录 → 逐条比对；几份文件里的同一句只摆一次（摆第一次出现的那一份）。不同的排前面、严的在前。"""
    out: list[Diff] = []
    seen: set = set()
    for f, rec in records:
        name = data.file_name(f.get("id")) if hasattr(data, "file_name") else ""
        for p in rec.get("pairs") or []:
            if not isinstance(p, dict):
                continue
            mark = _squash(p.get("quote"))
            if not mark or mark in seen:
                continue
            seen.add(mark)
            out.append(Diff(file_id=f.get("id"), file_name=name, topic=str(p.get("topic") or ""),
                            quote=str(p.get("quote") or ""), verdict=str(p.get("verdict") or ""),
                            cite=str(p.get("cite") or ""), std_quote=str(p.get("std_quote") or ""),
                            std_quote2=str(p.get("std_quote2") or ""), why=str(p.get("why") or "")))
    out.sort(key=lambda d: _ORDER.get(d.verdict, 9))
    return out


def summary_text(found: list[Diff]) -> str:
    """一句：「客户要求与内控标准不同 N 处」；没有不同回空串。"""
    n = sum(1 for d in found if d.different)
    return f"客户要求与内控标准不同 {n} 处" if n else ""


def std_said(d: Diff) -> str:
    """内控那一格：「出处：原句」（分级的项另一级那一格接在后面）。"""
    text = d.std_quote + (f"；{d.std_quote2}" if d.std_quote2 else "")
    if d.cite and text:
        return f"{d.cite}：{text}"
    return d.cite or text


def handoff_lines(found: list[Diff], *, limit: int = 12) -> list[str]:
    """带进整理页临时信息的几行（只带不同的，一行一条，数据原样）。"""
    rows = [d for d in found if d.different]
    out: list[str] = []
    for d in rows[:limit]:
        std = std_said(d)
        out.append(f"{d.topic}（{d.verdict_zh}）：客户要求「{d.quote}」" + (f"；内控 {std}" if std else ""))
    if len(rows) > limit:
        out.append(f"还有 {len(rows) - limit} 条")
    return out


__all__ = ["KEY_PREFIX", "SPEC_VERSION", "DEFAULTS", "VERDICTS", "DIFFERENT", "STRICTER", "STRICTER_THAN_B", "LOOSER",
           "OTHER", "SAME", "SILENT", "VERDICT_ZH", "Diff", "ScanReport", "params", "enabled", "model_name",
           "reference_pages", "standard_text", "std_sig", "cite_of", "excerpts", "record_key", "lines_of", "candidates",
           "prompt_of", "gate_pairs", "compare", "stored_many", "fresh", "store", "scan_order", "records_in", "diffs",
           "summary_text", "std_said", "handoff_lines"]
