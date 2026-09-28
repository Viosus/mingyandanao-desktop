"""AI 收件箱：让 qwen 读订单文件夹里的文件（2026-09-28）。

**模型只做一件事**：这份文件里写了清单上的哪几项、原文是哪一句（`config/prompt_inbox.md`）。
推断、比冲突、判工厂能不能做全由代码做（铁律 1）。

读哪些、怎么读：
- **解析器已经结构化过的**（合同 / 料单 / 任务单）不整份重发——表体早就进库了，只把库里那几段**正文**
  （合同加工要求、料单表尾备注、任务单备注）交给模型；零模型那一遍已经在这几段上跑过正则，模型补的是
  正则认不出的写法。
- **没结构化的**（docx 下单资料、txt / 聊天记录、没认出的 PDF、图片、扫描件、插件写进来的
  `customer_source` / `other`）：走云端取件 `blobs.materialize` → `formats.content.read_content`；
  只有图的（图片、扫描件）先让模型抄成字（`ai_convert.extract_text`，整份扫描 PDF 直发、图片走视觉），
  有字又有图的走 `transcribe_first`。**抄出来的恒标「模型抄录，需人工核对」**（2026-08-27 视觉口径）。
- 图纸（DWG / DXF）不读（`auto_parse.dwg` 本来就关着，太慢）。
- **只自动读登记时间在 `ai.auto_read_days` 天内的文件**；更老的要人点「让 AI 读一遍」才读——
  否则第一次开资源页就会把全库几百份历史文件全送去读一遍。

**落地前闸门**（铁律 1，照 `formats/form_check` 的口径，代码层、不靠提示词）：
- key 必须是清单里的项；
- quote 必须逐字在给模型看的原文里（去空白、NFKC 之后比）；
- value 里的每个数字必须在 quote 里（`ai_convert.num_in_text`）；
- 占位话丢掉（`ai_convert.is_placeholder`）。
丢掉几条、为什么，记进这一份的 `dropped`，页签上说在明处。

**玻璃配置说了算的几项**（加工、钢化、胶片厚度）：这一单有料单逐行配置时，模型从文字里读到的这几项不用
——配置是逐行的原值，一段文字里的「中空」多半只说了其中一种玻璃，拿来比会造出一堆假冲突。
"""

from __future__ import annotations

import datetime as _dt
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass, field

from bll.inbox import checklist, evidence, facts_store
from bll.inbox.checklist import Evidence

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_PARSED_KINDS = ("contract", "material_list", "task_sheet")
_SKIP_KINDS = ("dwg", "dxf")
#: 这一单有料单逐行配置时，模型读到的这几项不用（见文件头）
CONFIG_OWNED = ("process", "temper", "film_thickness")

_TAIL = "再说一遍：只交原文里真写了的项，quote 逐字、数字照抄，只输出那一个 JSON。"


@dataclass
class FileFacts:
    items: list = field(default_factory=list)          # [{"key", "value", "quote"}]
    transcribed: bool = False                           # 正文是模型抄出来的
    dropped: list = field(default_factory=list)         # 被闸门丢掉的，每条一句
    note: str = ""
    ok: bool = False

    def to_dict(self) -> dict:
        return {"items": self.items, "transcribed": self.transcribed, "dropped": self.dropped,
                "note": self.note, "ok": self.ok}

    @classmethod
    def from_dict(cls, d: dict) -> "FileFacts":
        return cls(items=list(d.get("items") or []), transcribed=bool(d.get("transcribed")),
                   dropped=list(d.get("dropped") or []), note=str(d.get("note") or ""),
                   ok=bool(d.get("ok")))


@dataclass
class ReadReport:
    read: int = 0
    skipped_old: int = 0
    failed: list = field(default_factory=list)          # 每条一句
    stopped: bool = False
    stored_where: set = field(default_factory=set)


# ---------------------------------------------------------------- 闸门

#: 乘号的几种写法：原文「6451×1782」、模型回「6451*1782」是同一句（2026-09-28 真模型试跑被误拦）
_TIMES = str.maketrans({"×": "*", "✕": "*", "╳": "*", "Ｘ": "*"})


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).translate(_TIMES))


#: 这几项要的是**客户**的：模型交回来的值或片段里含本厂自己的东西，整条不要
_OWN_KEYS = ("invoice_info", "contact_phone", "delivery_address", "customer")
#: 本厂资料里拿来认「这是我方自己的」那几格（`bll/company`，按公司下发，不写死某一家）
_OWN_FIELDS = ("name", "short_name", "tax_id", "address", "phone", "bank_name", "bank_account")


def own_values() -> list[str]:
    """本厂自己的厂名、税号、地址、电话、开户行、账号（读不出就是空表；太短的不要，免得误伤）。

    2026-09-28 真模型试跑：合同落款里我方的开户行与账号被模型报成「客户开票信息」——提示词第 6 条
    写着「落款里我方公司自己的……不算」，模型照样交。那一次是被数字闸门碰巧拦下的，这里拦得名正言顺。
    """
    try:
        from bll import company

        prof = company.profile()
        values = [company.value_of(k, prof) for k in _OWN_FIELDS]
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        return []
    return [_squash(v) for v in values if len(_squash(v)) >= 4]


def gate(raw_items, source_text: str, specs: list, *, own=()) -> tuple[list[dict], list[str]]:
    """模型交回来的逐条过闸门。返回 (留下的, 丢掉的原因)。`own` = `own_values()`（测试可直接给）。"""
    from bll.formats.ai_convert import is_placeholder, num_in_text

    labels = {s.key: s.label for s in specs}
    src = _squash(source_text)
    own = [o for o in own if o]
    kept: list[dict] = []
    dropped: list[str] = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "").strip()
        value = str(raw.get("value") if raw.get("value") is not None else "").strip()
        quote = str(raw.get("quote") if raw.get("quote") is not None else "").strip()
        name = labels.get(key, key or "（没写是哪一项）")
        if key not in labels:
            dropped.append(f"「{name}」不是清单上的项")
            continue
        if not value or is_placeholder(value):
            continue                                    # 占位话：等于没写，不算丢
        if not quote or _squash(quote) not in src:
            dropped.append(f"{name}「{value}」：给的原文片段在文件里找不到")
            continue
        if key in _OWN_KEYS and any(o in _squash(value) or o in _squash(quote) for o in own):
            dropped.append(f"{name}「{value}」：是本厂自己的，不是客户的")
            continue
        # 数字在片段里逐字出现也算（同 ai_convert.check_numbers 的并集口径）：日期「2026.09.16」里的 16
        # 前面紧挨着点，num_in_text 按小数的规矩认不出它（2026-09-28 真模型试跑被误拦）
        squashed_quote = _squash(quote)
        bad = [n for n in _NUM_RE.findall(value) if n not in squashed_quote and not num_in_text(n, quote)]
        if bad:
            dropped.append(f"{name}「{value}」：数字 {'、'.join(bad)} 不在原文片段里")
            continue
        kept.append({"key": key, "value": value, "quote": quote[:120]})
    return kept, dropped


# ---------------------------------------------------------------- 哪些文件要读

def _parsed_kind(f: dict) -> str:
    import json

    try:
        got = json.loads(f.get("parsed_json") or "{}")
    except (TypeError, ValueError):
        return ""
    return str(got.get("kind") or "") if isinstance(got, dict) else ""


def _recent(f: dict, days: int, now: _dt.datetime) -> bool:
    raw = str(f.get("created_at") or "")[:19]
    try:
        at = _dt.datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True                                     # 读不出登记时间：当新的（宁可多读一份）
    return (now - at).days < max(0, int(days))


def pending_files(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict, *,
                  include_old: bool = False, now: _dt.datetime | None = None) -> tuple[list[dict], int]:
    """这一单还没读过的文件。返回 (要读的, 因为太老而没自动读的份数)。"""
    from bll import clock

    now = now or clock.now().replace(tzinfo=None)
    ver = int(settings.get("spec_version") or 1)
    days = int((settings.get("ai") or {}).get("auto_read_days") or 14)
    todo: list[dict] = []
    old = 0
    for f in data.files:
        if str(f.get("kind") or "").lower() in _SKIP_KINDS:
            continue
        if facts_store.get(conn, str(f.get("sha256") or ""), ver) is not None:
            continue
        if not include_old and not _recent(f, days, now):
            old += 1
            continue
        todo.append(f)
    return todo, old


# ---------------------------------------------------------------- 读一份

def _structured_text(data: evidence.OrderData, f: dict) -> str:
    """已解析文件交给模型的那几段正文（表体不重发）。"""
    fid = f.get("id")
    parts: list[str] = []
    for c in data.contracts:
        if c.get("file_id") == fid and str(c.get("requirements_text") or "").strip():
            parts.append(f"加工要求：\n{c['requirements_text']}")
    for m in data.lists:
        if m.get("file_id") == fid:
            import json

            try:
                notes = json.loads(m.get("notes_json") or "[]")
            except ValueError:
                notes = []
            if notes:
                parts.append("表尾备注：\n" + "\n".join(str(n) for n in notes if n))
    for s in data.sheets:
        if s.get("file_id") == fid and str(s.get("remark_raw") or "").strip():
            parts.append(f"任务单备注：\n{s['remark_raw']}")
    return "\n\n".join(parts)


def _parsed_with_body(data: evidence.OrderData, f: dict) -> bool:
    """这份文件解析出了表体没有（料单 / 任务单有行、合同有价表）。

    **解析过 ≠ 解析出了东西**（2026-09-28 真模型试跑踩到）：青岛沐鑫那份扫描下单资料被导入器当成
    任务单，存成一张 0 行明细的空壳任务单（CLAUDE.md 记过的老问题）。只看「解析过」就只发库里的正文——
    而正文是空的——于是模型一次都没调，这份还被记成「读过了」，以后再也不会读。
    """
    import json

    fid = f.get("id")
    list_ids = {m.get("id") for m in data.lists if m.get("file_id") == fid}
    if any(ln.get("material_list_id") in list_ids for ln in data.lines):
        return True
    sheet_ids = {s.get("id") for s in data.sheets if s.get("file_id") == fid}
    if any(t.get("task_sheet_id") in sheet_ids for t in data.task_lines):
        return True
    for c in data.contracts:
        if c.get("file_id") == fid:
            try:
                if json.loads(c.get("price_rows_json") or "[]"):
                    return True
            except ValueError:
                pass
    return False


def source_text(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, *,
                should_stop=None) -> tuple[str, bool, str]:
    """一份文件交给模型的正文。返回 (正文, 是不是模型抄的, 没读成时的说明)。"""
    parsed = _parsed_kind(f) in _PARSED_KINDS or any(
        f.get("id") in (r.get("file_id") for r in rows)
        for rows in (data.contracts, data.lists, data.sheets))
    if parsed:
        text = _structured_text(data, f)
        if text.strip() or _parsed_with_body(data, f):
            return text, False, ""
        # 解析出的是空壳：照没解析过的读原件（见 _parsed_with_body）
    from bll.formats import ai_convert, content
    from bll.store import blobs

    path, said = blobs.materialize(conn, {"id": f.get("id")})
    if not path:
        return "", False, said or "文件取不回来"
    got = content.read_content(path)
    if not got.ok and not got.images and not got.raw_pdf:
        return "", False, got.note or "这份文件读不出内容"
    if got.text.strip() and not got.images:
        return got.text, False, ""
    if got.text.strip():
        shot, note = ai_convert.transcribe_first(got, should_stop=should_stop)
        return shot.text, True, note
    said = ai_convert.extract_text(got, should_stop=should_stop)
    if said.ok and said.text.strip():
        return said.text, True, ""
    return "", False, said.note or "图上的字没抄出来"


def _prompt(text: str, specs: list, settings: dict) -> str:
    from bll.config import load_prompt_text

    rules, _ = load_prompt_text("prompt_inbox.md")
    if not rules.strip():
        rules = ("只交原文里真写了的项，quote 逐字抄原文，数字照抄，不猜不推。"
                 '只输出 {"items": [{"key", "value", "quote"}]}。')
    lines = []
    for s in specs:
        opts = f"｜选项：{' / '.join(s.options)}" if s.options else ""
        lines.append(f"- {s.key}｜{s.label}{opts}")
    return (f"{rules.strip()}\n\n收件清单（键｜名字｜选项）：\n" + "\n".join(lines)
            + f"\n\n原文：\n{text}\n\n{_TAIL}")


def ask(text: str, specs: list, settings: dict, *, should_stop=None, cfg: dict | None = None) -> tuple[list, str]:
    """问一次模型。返回 (原样的 items, 没成时的说明)。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    ai = settings.get("ai") or {}
    try:
        # 走流式（回调什么都不做）：`should_stop` 只在流式时每收一段查一次——非流式那一次调用没法中途断开，
        # 关窗口时就得干等模型回完（后台线程还在跑时进程退出是 qFatal）
        result = chat([{"role": "user", "content": _prompt(text, specs, settings)}], cfg=cfg,
                      json_mode=True, temperature=0.0, model=str(ai.get("model") or ""),
                      thinking=bool(ai.get("thinking", False)), should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        return [], str(exc)
    if result.stopped:
        return [], "已停下来了"
    if result.truncated:
        return [], result.truncated_note
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict) or not isinstance(obj.get("items"), list):
        print(f"[inbox] 模型输出不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return [], "模型这次没有按格式回答"
    return obj["items"], ""


def read_one(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, specs: list, settings: dict, *,
             should_stop=None, cfg: dict | None = None) -> FileFacts:
    """读一份文件并过闸门（不存）。"""
    text, transcribed, why = source_text(conn, data, f, should_stop=should_stop)
    if not text.strip():
        # 已解析文件没有正文可给（料单只有表体）不算没读成：零模型那一遍已经全看过了
        return FileFacts(ok=not why, note=why)
    limit = int((settings.get("ai") or {}).get("max_chars_per_file") or 12000)
    cut = text[:limit]
    items, err = ask(cut, specs, settings, should_stop=should_stop, cfg=cfg)
    if err:
        return FileFacts(ok=False, note=err, transcribed=transcribed)
    kept, dropped = gate(items, cut, specs, own=own_values())
    note = f"只读了前 {limit} 字" if len(text) > limit else ""
    return FileFacts(items=kept, transcribed=transcribed, dropped=dropped, note=note, ok=True)


def read_order(conn: sqlite3.Connection, order_id: int, *, files: list | None = None,
               include_old: bool = False, should_stop=None, on_file=None,
               settings: dict | None = None, cfg: dict | None = None) -> ReadReport:
    """把这一单还没读过的文件逐份读一遍并存下。`on_file(文件名)` 每读完一份回调一次。"""
    from bll.ai import availability
    from bll.inbox.config import inbox_settings

    settings = settings if settings is not None else inbox_settings()
    report = ReadReport()
    ai = settings.get("ai") or {}
    if not ai.get("enabled", True):
        return report
    if cfg is None:
        ok, why = availability.llm_available()
        if not ok:
            report.failed.append(f"AI 这次没读：{why}")
            return report
    data = evidence.load(conn, order_id, files=files)
    if data is None:
        return report
    specs = checklist.load_specs(settings)
    if include_old:
        facts_store.reset_probe()
    todo, report.skipped_old = pending_files(conn, data, settings, include_old=include_old)
    ver = int(settings.get("spec_version") or 1)
    limit = int(ai.get("max_files_per_pass") or 20)
    for f in todo[:limit]:
        if should_stop is not None and should_stop():
            report.stopped = True
            break
        name = data.file_name(f.get("id"))
        facts = read_one(conn, data, f, specs, settings, should_stop=should_stop, cfg=cfg)
        if should_stop is not None and should_stop():
            report.stopped = True          # 停在半路的那一份不存（半截结果比没有更糟）
            break
        if not facts.ok:
            report.failed.append(f"《{name}》：{facts.note}")
            continue
        where = facts_store.put(conn, str(f.get("sha256") or ""), facts.to_dict(),
                                model=str(ai.get("model") or ""), spec_version=ver)
        if where:
            report.stored_where.add(where)
        report.read += 1
        if on_file is not None:
            on_file(name)
    return report


# ---------------------------------------------------------------- 读过的 → 证据

def aspect_of(key: str, value: str) -> str:
    """模型读到的这一条是这一项的哪个侧面（与 `evidence` 里零模型那一遍用的同一套名字）。

    不配侧面的话，模型读到的「PVB」与配置里的「SGP」根本不会被拿来比冲突（侧面不同不比），
    同一个「国产SGP」也会在界面上摆两遍（2026-09-28 真模型试跑看到的）。
    """
    text = str(value or "")
    if key == "film_type":
        return "type"
    if key == "spacer":
        return "width" if re.match(r"^\s*\d+(?:\.\d+)?\s*(?:mm)?\s*A", text, re.IGNORECASE) else "type"
    if key == "coating":
        if re.search(r"low-?e|银|镀膜", text, re.IGNORECASE):
            return "coat"
        return "surface" if "面" in text else "series"
    if key == "mark_position":
        return "side" if re.search(r"正标|反标", text) else "size"
    return ""




def model_evidence(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict) -> tuple[list, list]:
    """这一单读过的文件里模型读到的，变成证据。返回 (证据, 说在明处的话)。"""
    ver = int(settings.get("spec_version") or 1)
    owned = set(CONFIG_OWNED) if data.lines else set()
    out: list[Evidence] = []
    notes: list[str] = []
    for f in data.files:
        got = facts_store.get(conn, str(f.get("sha256") or ""), ver)
        if got is None:
            continue
        facts = FileFacts.from_dict(got)
        name = data.file_name(f.get("id"))
        tag = "（AI 读，模型抄录，需人工核对）" if facts.transcribed else "（AI 读）"
        for it in facts.items:
            key = str(it.get("key") or "")
            if key in owned:
                continue
            value = str(it.get("value") or "")
            out.append(Evidence(key, value, source=f"《{name}》{tag}", aspect=aspect_of(key, value),
                                quote=str(it.get("quote") or ""), file_id=f.get("id"), by_model=True))
        if facts.dropped:
            notes.append(f"《{name}》里 AI 读到的有 {len(facts.dropped)} 条没过核对、没采用："
                         + "；".join(facts.dropped[:3]) + ("……" if len(facts.dropped) > 3 else ""))
    return out, notes
