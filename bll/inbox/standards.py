"""客户自带的加工标准对国标：哪几条不同于国标（2026-10-25 用户三条里的第 1 条）。

用户原话：「现在好多客户会自带加工标准，但是我们厂里遵循的是国标，我希望我们将客户的加工标准放到AI收件箱后，他可以给我们
标出哪些标准是不同于国标的，这样我们在下单时可以将不同点重点标注。」

分工（铁律 1：AI 读语义，程序把关、程序检索、程序存）
------------------------------------------------------
1. **哪份文件是客户的加工标准**：单据类型标成「客户加工标准」（`CUSTOMER_STANDARD_KIND`，资源页「改单据类型」里有）的一定是；
   没标的由程序按字面认（`looks_like_standard`：正文够长、带着「技术要求 / 验收标准 / 质量要求」这类标题词、又有一串
   「允许偏差 / 不得 / 应符合 / ≤」这类条款词）。图纸、图片、扫描件不认（扫描件要先让视觉模型抄字，只在人标成「客户加工标准」时才读）。
2. **逐条摘要求**（`extract`，一次模型调用，`config/prompt_inbox_standards.md`）：模型只交「这一条说的是哪一项 + 逐字原句」，
   程序核 quote 逐字在原文里（去空白、NFKC）、长度、条数上限。
3. **找国标**（零模型）：每一条拿「项 + 原句」到知识库「行业通识」里检索（`bll/knowledge/retrieve.search`，只在公司共享、已确认、
   打了行业通识标签的参考资料里（`model.is_industry`），就是「知识库 · 行业通识」里导进来的国标全文），取前几段带标准号与条号的
   条文；一段都找不到的这一条记「没找到对应条文」，不问模型。
   **2026-10-26 起只认行业通识**：原先在全部参考资料里找，厂里自己的作业指导书、性能报告、别家的报价单也在里面，检到哪一段就当
   「国标条文」交给模型、页签上也写成国标出处（用户：「要给国标的文档打标签，要和公司内容分开管理，这属于行业通识」）。
   新记录多一格 `refs = "industry"`；**真比过、又没有这一格的老记录当作没比过**（`fresh`），下一轮重比、页签上不摆。
   不加 `SPEC_VERSION`：那会连带作废「不是标准」的那几十条记录，每一份都要重新取件嗅一遍（锦绣前程库里当天 57 条，真比过的 4 条）。
4. **逐条比**（`compare`，按组分几次模型调用，`config/prompt_inbox_standards_compare.md`）：模型只在五个词里选一个
   （严于国标 / 松于国标 / 不同 / 一致 / 国标没写）、配一句国标逐字原文、一句话说差在哪；程序核 gb_quote 逐字在给它的那几段里、
   why 里的数在两边的原句里、组号对得上；核不上的那一组丢掉并记下。
5. **存**：一份文件存一份（`facts_store`，键 `std-<文件指纹>`，公司共享、表不在退回本机），同一份文件只读一次；
   不是标准的文件也存一行「不是」（下一轮不再取件嗅探）。一时没成（连不上、停止、原件取不回）不存、下一轮再来。

页签上「客户标准与国标不同（N）」一组排在工艺审核下面：一条一行（哪一项、客户原句、国标出处与原句，差在哪在悬停里），
「国标里没找到对应条文」「与国标一致」两小组收着；整理页的「临时信息」带「客户标准与国标不同」那几条（`handoff`），
转合同时模型看得见、能写进加工要求——这就是用户说的「下单时把不同点重点标注」。

花钱：一份标准文件 1 次摘要 + 每 `batch` 条一次比对（缺省 8 条一次，30 条最多 4 次），模型用强模型（`standards.model` 留空 =
`ai_routing.yaml` 的 heavy_model）。同一份文件只跑一次。
纯 bll、零 Qt；模型调用只在 `extract` / `compare` 里。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
import unicodedata
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)

#: 单据类型：客户加工标准（`customer_overview.DOC_KIND_ZH` 翻成「客户加工标准」）
CUSTOMER_STANDARD_KIND = "customer_standard"
#: 读后记录那张表里这一种记录的键前缀
KEY_PREFIX = "std-"
#: 存进去的版本（提示词 / 格式改了、老的要作废时加一）
SPEC_VERSION = 1
#: 比对用的国标只在行业通识里找的记录带这一格（2026-10-26，见文件头第 3 条）
REFS = "industry"
#: 设置的代码层缺省（`config/inbox.example.yaml` 的 `standards` 段同值）
DEFAULTS = {"enabled": True, "model": "", "max_chars": 20000, "max_clauses": 30, "top_k": 2,
            "excerpt_chars": 500, "batch": 8}
#: 模型只许交的五个结论
VERDICTS = ("严于国标", "松于国标", "不同", "一致", "国标没写")
DIFFERENT = ("严于国标", "松于国标", "不同")
SAME = "一致"
GB_SILENT = "国标没写"
#: 程序自己的结论：知识库里一段对得上的条文都检索不到
NOT_FOUND = "没找到对应条文"
#: 一句话说差在哪、原句最长多少字
_WHY_MAX = 80
_QUOTE_MAX = 160
_GB_QUOTE_MAX = 160
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 不认的文件类型（扫描件、图片要先让视觉模型抄字，只在人标成客户加工标准时才读）
VISUAL_KINDS = ("image", "pdf_scan", "pdf_scan_marked")
#: 认「像不像客户的加工标准」：标题词（至少一个）与条款词（至少 `_HINT_MIN` 个不同的），正文至少 `_MIN_CHARS` 字
_TITLE_WORDS = ("技术要求", "技术标准", "加工标准", "验收标准", "质量标准", "质量要求", "检验标准", "技术协议", "技术规范",
                "企业标准", "技术条件", "验收规范", "检验规范", "Q/")
_HINT_WORDS = ("允许偏差", "偏差", "公差", "不得", "应符合", "应满足", "不大于", "不小于", "不超过", "不低于", "≤", "≥",
               "露点", "气泡", "弯曲度", "表面应力", "碎片", "划伤", "缺陷", "外观", "检验", "抽样", "合格", "mpa", "mm",
               "厚度", "对角线", "波形", "密封", "杂质", "脱胶", "光学", "透光", "边部", "崩边", "爆边", "色差")
_HINT_MIN = 5
_MIN_CHARS = 400
STRONG_WHY = "客户加工标准对国标逐条比"


@dataclass
class Diff:
    """一条客户要求与国标的比对（页签、临时信息、AI 工具摆的就是它）。"""

    file_id: int | None
    file_name: str
    topic: str
    quote: str                 # 客户原句
    verdict: str               # VERDICTS 之一，或 NOT_FOUND
    cite: str = ""             # 国标出处（「GB/T 11944-2025 中空玻璃 第 6.3 条」）
    gb_quote: str = ""         # 国标原句
    why: str = ""

    @property
    def different(self) -> bool:
        return self.verdict in DIFFERENT

    @property
    def unmatched(self) -> bool:
        return self.verdict in (GB_SILENT, NOT_FOUND)


@dataclass
class ScanReport:
    read: int = 0                       # 这一轮比了几份
    stored_where: set = field(default_factory=set)
    retry: bool = False                 # 有一时没成的
    stopped: bool = False
    said: list = field(default_factory=list)


# ---------------------------------------------------------------- 设置

def params(settings: dict | None) -> dict:
    got = (settings or {}).get("standards") if isinstance(settings, dict) else None
    out = dict(DEFAULTS)
    if isinstance(got, dict):
        for k in DEFAULTS:
            if got.get(k) is not None:
                out[k] = got[k]
    for k in ("max_chars", "max_clauses", "top_k", "excerpt_chars", "batch"):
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
    """用哪个模型：`standards.model`；留空 = 强模型（`ai_routing.yaml` 的 heavy_model，再空 = llm.yaml text 段）。"""
    name = str(params(settings).get("model") or "").strip()
    if name:
        return name
    try:
        from bll.ai.router import pick_route

        return str(pick_route("", strong=STRONG_WHY).model or "")
    except Exception:  # noqa: BLE001 - 分流配置读不出就不覆盖模型名
        _log.exception("客户标准比对取强模型名出错")
        return ""


# ---------------------------------------------------------------- 哪几份

def record_key(f: dict) -> str:
    from bll.inbox.ai_read import fact_key

    return f"{KEY_PREFIX}{fact_key(f)}"


def forced(f: dict) -> bool:
    return str(f.get("doc_kind") or "") == CUSTOMER_STANDARD_KIND


def candidates(data, settings: dict | None, *, now=None) -> list[dict]:
    """这一单里要看一眼的文件：标成「客户加工标准」的一律要；没标的只看近 `ai.auto_read_days` 天登记的、不是图纸 / 图片 / 扫描件的。"""
    from bll.inbox import ai_read

    ai = (settings or {}).get("ai") or {}
    try:
        days = int(ai.get("auto_read_days") or 14)
    except (TypeError, ValueError):
        days = 14
    if now is None:
        from bll import clock

        now = clock.now()                # 北京时间（登记时间是库里的北京时间，别拿本机时钟比）
    out: list[dict] = []
    for f in getattr(data, "files", None) or []:
        if forced(f):
            out.append(f)
            continue
        if ai_read.is_drawing(f) or str(f.get("kind") or "").lower() in VISUAL_KINDS:
            continue
        if ai_read._recent(f, days, now):  # noqa: SLF001 - 同读文件那一条「只自动读近几天登记的」
            out.append(f)
    return out


def _squash(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def looks_like_standard(text: str) -> bool:
    """按字面认：正文够长、有标题词、条款词够多。合同的加工要求、下单资料的几句要求一般不够（没有标题词、条款词少）。"""
    raw = str(text or "")
    if len(raw) < _MIN_CHARS:
        return False
    low = _squash(raw)
    if not any(_squash(w) in low for w in _TITLE_WORDS):
        return False
    hits = {w for w in _HINT_WORDS if _squash(w) in low}
    return len(hits) >= _HINT_MIN


# ---------------------------------------------------------------- 摘要求（模型第一问）

def _prompt_extract() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_standards.md")
    if not rules.strip():
        rules = ('把客户加工标准里对加工 / 质量 / 检验提了要求的条款逐条找出来，每条交 topic 与逐字原句 quote，'
                 '只输出 {"clauses": [{"topic", "quote"}]}。')
    return rules.strip()


def _prompt_compare() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_standards_compare.md")
    if not rules.strip():
        rules = ("逐组判断客户这一条与国标是不是一回事（严于国标 / 松于国标 / 不同 / 一致 / 国标没写），配一句国标逐字原句，"
                 '只输出 {"pairs": [{"i", "verdict", "gb_quote", "why"}]}。')
    return rules.strip()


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
        print(f"[inbox] 客户标准比对不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答", False
    return obj, "", False


def gate_clauses(raw, text: str, settings: dict | None) -> tuple[list[dict], list[str]]:
    """模型交回的条款 → 站得住的（quote 逐字在原文里、不超长）与丢掉的原因。"""
    cap = params(settings)["max_clauses"]
    body = _squash(text)
    kept: list[dict] = []
    dropped: list[str] = []
    seen: set = set()
    items = raw.get("clauses") if isinstance(raw, dict) else None
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        topic = " ".join(str(it.get("topic") or "").split())[:30]
        quote = " ".join(str(it.get("quote") or "").split())
        if not quote:
            dropped.append(f"「{topic}」没给原句")
            continue
        if len(quote) > _QUOTE_MAX:
            dropped.append(f"「{topic}」的原句超过 {_QUOTE_MAX} 字")
            continue
        if _squash(quote) not in body:
            dropped.append(f"「{topic}」的原句在文件里找不到")
            continue
        mark = _squash(quote)
        if mark in seen:
            continue
        seen.add(mark)
        kept.append({"i": len(kept) + 1, "topic": topic or quote[:15], "quote": quote})
        if len(kept) >= cap:
            break
    return kept, dropped


def extract(text: str, settings: dict, *, should_stop=None, cfg=None) -> tuple[list[dict] | None, list[str], str, bool]:
    """第一问：逐条摘要求。返回 (条款, 丢掉的原因, 没成的说明, 没成是不是一时的)。"""
    cut = str(text or "")[: params(settings)["max_chars"]]
    prompt = f"{_prompt_extract()}\n\n【客户的加工标准】\n{cut}\n\n再说一遍：quote 逐字连续、数字照原文抄，只输出那一个 JSON。"
    obj, err, transient = _ask(prompt, settings, should_stop=should_stop, cfg=cfg)
    if obj is None:
        return None, [], err, transient
    kept, dropped = gate_clauses(obj, cut, settings)
    return kept, dropped, "", False


# ---------------------------------------------------------------- 找国标（零模型）

def reference_pages(pages) -> list:
    """知识库里的国标：行业通识（`model.is_industry`）、公司共享、已确认。厂里自己的参考资料不算（见文件头第 3 条）。"""
    from bll.knowledge.model import is_industry

    return [p for p in pages or [] if is_industry(p) and not getattr(p, "owner", "")
            and getattr(p, "status", "") == "confirmed"]


def lookup(clause: dict, refs: list, settings: dict | None) -> list[dict]:
    """一条客户要求对应的几段国标条文：[{"cite", "text"}]（检索不到回空表）。永不抛。"""
    if not refs:
        return []
    from bll.knowledge import retrieve

    p = params(settings)
    query = f"{clause.get('topic') or ''} {clause.get('quote') or ''}".strip()
    try:
        found = retrieve.search(query, refs, top_k=p["top_k"])
    except Exception:  # noqa: BLE001 - 检索出错当没找到
        _log.exception("客户标准比对检索国标出错")
        return []
    out: list[dict] = []
    for h in found.hits:
        text = str(h.chunk.text or "")
        if len(text) > p["excerpt_chars"]:
            text = text[: p["excerpt_chars"]]
        out.append({"cite": h.chunk.cite, "text": text})
    return out


# ---------------------------------------------------------------- 逐条比（模型第二问）

def _pairs_text(group: list[tuple[dict, list[dict]]]) -> str:
    parts = []
    for clause, refs in group:
        lines = [f"【第 {clause['i']} 组】", f"客户要求（{clause['topic']}）：{clause['quote']}", "国标条文："]
        for n, r in enumerate(refs, start=1):
            lines.append(f"  〔{n}　{r['cite']}〕{r['text']}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def gate_pairs(raw, group: list[tuple[dict, list[dict]]]) -> tuple[list[dict], list[str]]:
    """模型交回的几组 → 站得住的与丢掉的原因（见文件头第 4 条）。"""
    by_i = {int(c["i"]): (c, refs) for c, refs in group}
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
        clause, refs = by_i[i]
        verdict = " ".join(str(it.get("verdict") or "").split())
        if verdict not in VERDICTS:
            dropped.append(f"「{clause['topic']}」的结论「{verdict}」不是五个词之一")
            continue
        gb_quote = " ".join(str(it.get("gb_quote") or "").split())
        why = " ".join(str(it.get("why") or "").split())[:_WHY_MAX]
        cite = ""
        if verdict != GB_SILENT:
            hit = next((r for r in refs if gb_quote and len(gb_quote) <= _GB_QUOTE_MAX
                        and _squash(gb_quote) in _squash(r["text"])), None)
            if hit is None:
                dropped.append(f"「{clause['topic']}」配的国标原句在条文里找不到")
                continue
            cite = hit["cite"]
        else:
            gb_quote = ""
        allowed = _squash(clause["quote"]) + _squash(gb_quote)
        if any(n not in allowed for n in _NUM_RE.findall(_squash(why))):
            why = ""                                   # 说法里的数在两边原句里都没有：只留结论，不留那句
        done.add(i)
        kept.append({"i": i, "topic": clause["topic"], "quote": clause["quote"], "verdict": verdict,
                     "cite": cite, "gb_quote": gb_quote, "why": why})
    return kept, dropped


def compare(clauses: list[dict], refs: list, settings: dict, *, should_stop=None,
            cfg=None) -> tuple[list[dict] | None, list[str], str, bool]:
    """每一条找国标、分组问模型。返回 (比对结果, 丢掉的原因, 没成的说明, 没成是不是一时的)。"""
    p = params(settings)
    pairs: list[dict] = []
    dropped: list[str] = []
    with_refs: list[tuple[dict, list[dict]]] = []
    for c in clauses:
        got = lookup(c, refs, settings)
        if got:
            with_refs.append((c, got))
        else:
            pairs.append({"i": c["i"], "topic": c["topic"], "quote": c["quote"], "verdict": NOT_FOUND,
                          "cite": "", "gb_quote": "", "why": ""})
    head = _prompt_compare()
    for start in range(0, len(with_refs), p["batch"]):
        if should_stop is not None and should_stop():
            return None, dropped, "已停下来了", True
        group = with_refs[start:start + p["batch"]]
        prompt = f"{head}\n\n{_pairs_text(group)}\n\n再说一遍：gb_quote 逐字抄国标条文，只输出那一个 JSON。"
        obj, err, transient = _ask(prompt, settings, should_stop=should_stop, cfg=cfg)
        if obj is None:
            return None, dropped, err, transient
        kept, lost = gate_pairs(obj, group)
        pairs.extend(kept)
        dropped.extend(lost)
        answered = {k["i"] for k in kept}
        for c, _refs in group:
            if c["i"] not in answered and not any(f"「{c['topic']}」" in d for d in lost):
                dropped.append(f"「{c['topic']}」这一组模型没交")
    pairs.sort(key=lambda x: int(x["i"]))
    return pairs, dropped, "", False


# ---------------------------------------------------------------- 跑一份、跑一单、存

def stored_many(conn, files: list) -> dict:
    """这几份文件存着的比对记录：{键: 记录}。永不抛。"""
    from bll.inbox import facts_store

    keys = [record_key(f) for f in files]
    if not keys:
        return {}
    try:
        got = facts_store.get_many(conn, [], SPEC_VERSION, extra={k: SPEC_VERSION for k in keys})
    except Exception:  # noqa: BLE001
        _log.exception("收件箱取客户标准比对记录出错")
        return {}
    return {k: v for k, v in got.items() if fresh(v)}


def fresh(record) -> bool:
    """这一条存着的记录还算数吗：「不是标准」的都算；真比过的要是只在行业通识里找国标的那一种（`refs`，见文件头第 3 条）。"""
    return isinstance(record, dict) and (not record.get("standard") or record.get("refs") == REFS)


def run_file(conn, data, f: dict, settings: dict, pages, *, should_stop=None, cfg=None) -> tuple[dict | None, str, bool]:
    """读一份、认是不是标准、摘要求、找国标、比。返回 (要存的记录, 没成的说明, 没成是不是一时的)。一时没成的不存。"""
    from bll import clock
    from bll.inbox import ai_read

    must = forced(f)
    text, transcribed, why, transient, origin, _told = ai_read._source_full(conn, data, f, should_stop=should_stop,  # noqa: SLF001
                                                                           settings=settings)
    if not text.strip():
        if transient:
            return None, why or "原件这一刻取不回来", True
        return {"ok": False, "standard": must, "note": why or "没有读出文字"}, why, False
    if origin == ai_read.ORIGIN_DRAWING and not must:
        return {"ok": True, "standard": False, "note": "是图纸"}, "", False
    if not must and not looks_like_standard(text):
        return {"ok": True, "standard": False}, "", False
    clauses, dropped, err, transient = extract(text, settings, should_stop=should_stop, cfg=cfg)
    if clauses is None:
        if transient:
            return None, err, True
        # 带上 refs：不带的话 `fresh` 把它当没比过，每一轮都再花一次
        return {"ok": False, "standard": True, "note": err, "refs": REFS}, err, False
    record = {"ok": True, "standard": True, "clauses": clauses, "pairs": [], "dropped": dropped,
              "transcribed": bool(transcribed), "judged_at": clock.now_str(), "refs": REFS,
              "note": f"只读了前 {params(settings)['max_chars']} 字" if len(text) > params(settings)["max_chars"] else ""}
    refs = reference_pages(pages)
    if not refs:
        record["note"] = "；".join(x for x in (record["note"], "行业通识里没有国标，没法比") if x)
        return record, "", False
    if not clauses:
        return record, "", False
    pairs, lost, err, transient = compare(clauses, refs, settings, should_stop=should_stop, cfg=cfg)
    if pairs is None:
        if transient:
            return None, err, True
        record["note"] = "；".join(x for x in (record["note"], err) if x)
        record["dropped"] = dropped + lost
        return record, err, False
    record["pairs"] = pairs
    record["dropped"] = dropped + lost
    record["pages"] = sorted({str(getattr(p, "title", "") or "") for p in refs})
    return record, "", False


def store(conn, f: dict, record: dict, settings: dict) -> str:
    from bll.inbox import facts_store

    return facts_store.put(conn, record_key(f), record, model=model_name(settings), spec_version=SPEC_VERSION)


def scan_order(conn, data, settings: dict, pages, *, should_stop=None, cfg=None) -> ScanReport:
    """这一单里还没比过的候选文件逐份跑一遍并存下（后台那一轮调）。一份出错不拖垮别的份。"""
    report = ScanReport()
    if not enabled(settings):
        return report
    todo = candidates(data, settings)
    if not todo:
        return report
    known = stored_many(conn, todo)
    for f in todo:
        if should_stop is not None and should_stop():
            report.stopped = True
            break
        if record_key(f) in known:
            continue
        name = data.file_name(f.get("id")) if hasattr(data, "file_name") else str(f.get("id"))
        must = forced(f)
        try:
            record, why, transient = run_file(conn, data, f, settings, pages, should_stop=should_stop, cfg=cfg)
        except Exception:  # noqa: BLE001 - 一份出错不拖垮这一单（堆栈进日志）
            _log.exception("客户标准比对读文件 %s 出错", f.get("id"))
            if must:
                report.said.append(f"《{name}》这次没比成")
            continue
        if record is None:
            # 一时没成。**只有标成客户加工标准的、或已经认出是标准的才打记号、才说**：别的文件只是来嗅一下像不像标准，
            # 原件这一刻取不回来就算了（读文件那条路本来就会为它打记号、下一轮再来，到时这里跟着再嗅）
            if must or _standard_said(why):
                report.retry = True
                if why:
                    report.said.append(f"《{name}》：{why}")
            if should_stop is not None and should_stop():
                report.stopped = True
                break
            continue
        where = store(conn, f, record, settings)
        if not where:
            if record.get("standard"):
                report.retry = True
                report.said.append(f"《{name}》：比对结果没存下来")
            continue
        if record.get("standard"):
            # 只有真比了的才算「存下了东西」（调用方据此再算一遍结论）；记一行「不是标准」不改任何结论
            report.stored_where.add(where)
            report.read += 1
    return report


#: `run_file` 在认出是标准之后一时没成（模型那头）的那几句（照 `_ask` 的说法认）：这种才该下一轮再来
_MODEL_SAID = ("模型", "已停下来了", "连不上", "服务", "超时", "限流")


def _standard_said(why: str) -> bool:
    return any(w in str(why or "") for w in _MODEL_SAID)


# ---------------------------------------------------------------- 存着的 → 页签上那一组

def records_in(known: dict, data) -> list[tuple[dict, dict]]:
    """这一单文件夹里每份文件存着的比对记录（只要是标准的那几份）：[(文件, 记录)]，按文件编号。"""
    out = []
    for f in getattr(data, "files", None) or []:
        got = known.get(record_key(f)) if isinstance(known, dict) else None
        if isinstance(got, dict) and got.get("standard") and fresh(got):
            out.append((f, got))
    return out


def diffs(records: list[tuple[dict, dict]], data) -> list[Diff]:
    """存着的记录 → 逐条比对（页签 / 临时信息 / AI 工具摆的就是它）。"""
    out: list[Diff] = []
    for f, rec in records:
        name = data.file_name(f.get("id")) if hasattr(data, "file_name") else ""
        for p in rec.get("pairs") or []:
            if not isinstance(p, dict):
                continue
            out.append(Diff(file_id=f.get("id"), file_name=name, topic=str(p.get("topic") or ""),
                            quote=str(p.get("quote") or ""), verdict=str(p.get("verdict") or ""),
                            cite=str(p.get("cite") or ""), gb_quote=str(p.get("gb_quote") or ""),
                            why=str(p.get("why") or "")))
    return out


def notes_of(records: list[tuple[dict, dict]], data) -> list[str]:
    """「说明」里说的几句：没法比（行业通识里没有国标）、这一份没比成。"""
    out: list[str] = []
    for f, rec in records:
        name = data.file_name(f.get("id")) if hasattr(data, "file_name") else ""
        note = str(rec.get("note") or "").strip()
        if not rec.get("ok"):
            out.append(f"《{name}》的客户标准没比成：{note}" if note else f"《{name}》的客户标准没比成")
        elif note:
            out.append(f"《{name}》：{note}")
    return out


def summary_text(found: list[Diff]) -> str:
    """一句：「客户标准与国标不同 N 处」；没有不同回空串。"""
    n = sum(1 for d in found if d.different)
    return f"客户标准与国标不同 {n} 处" if n else ""


def handoff_lines(found: list[Diff], *, limit: int = 12) -> list[str]:
    """带进整理页临时信息的几行（只带不同的，一行一条，数据原样）。"""
    rows = [d for d in found if d.different]
    out: list[str] = []
    for d in rows[:limit]:
        gb = f"国标 {d.cite}：{d.gb_quote}" if d.gb_quote else "国标"
        out.append(f"{d.topic}（{d.verdict}）：客户要求「{d.quote}」；{gb}")
    if len(rows) > limit:
        out.append(f"还有 {len(rows) - limit} 条")
    return out


__all__ = ["CUSTOMER_STANDARD_KIND", "KEY_PREFIX", "SPEC_VERSION", "REFS", "fresh", "DEFAULTS", "VERDICTS", "DIFFERENT", "SAME",
           "GB_SILENT", "NOT_FOUND", "Diff", "ScanReport", "params", "enabled", "model_name", "record_key",
           "candidates", "looks_like_standard", "gate_clauses", "extract", "reference_pages", "lookup",
           "gate_pairs", "compare", "stored_many", "run_file", "store", "scan_order", "records_in", "diffs",
           "notes_of", "summary_text", "handoff_lines"]
