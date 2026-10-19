"""AI 收件箱「工艺审核」：按公司知识库里写的工艺与限制，逐片判这一单的玻璃能不能做（2026-10-19）。

用户：「现在的ai收件箱缺失一个工艺审核的功能，现在公司知识库里面已经有了所有工艺的信息，以及工艺的限制，可以作为参考，
以判断一单中哪些玻璃能做哪些不能做。」

与 2026-10-15 那一段「工厂能不能做」（`capability_ai`：AI 照知识库**按产品**判、一单一次模型调用）的分工
---------------------------------------------------------------------------------------------
那一段判的是「这一种产品能不能做」，几十片玻璃只说最长边；用户要的是**哪几片**能做、哪几片不能。所以这里换一条路
（当时三种做法里的另一种，CLAUDE.md 2026-10-15「费用高了往哪儿改 ③」）：
- **AI 只把知识库读成参数表**（`extract`）：拿随程序发的 `plant.example.yaml` 那张设备参数表当骨架（每台设备有没有、最大 / 最小
  长短边、厚度范围、原片厚度、胶片单张厚度、中空层厚度……），让模型在知识库原文里找**明确写了**的那几格，每格配一句逐字原文；
  程序把关（`gate`）：格子要在表里、原文要逐字在知识库里、值里的数要在那句原文里，没写的留 `TODO(plant)`。
  **知识库每改一次才问一次模型**（存一份，公司共享：`facts_store`，键 `cap-plant-<库>`，记着它对应的知识库版本），
  每一单判的时候**零模型**。
- **程序逐片判**（`review`）：拿读出来的参数表交给原有的确定性判法 `capability.judge_line`（切割 / 磨边 / 钢化 / 均质 /
  夹胶 / 中空 / 异形 / 钻铣逐道查设备有没有、尺寸在不在范围里；参数没填的判「判断不了」，不当成能做也不当成不能做），
  每一片一行结论与理由；再并上按产品判的那一段（同一种产品 AI 判了「先钢后镀外协」这类参数表装不下的限制，
  这一种的每一片跟着它，取更重的那一档）。
- 结果恒要人核、不进任何写库的判定；界面上只摆结论与理由（铁律 12：不说 AI 怎么干的活）。

判法的优先级同 `capability`：外协 > 判断不了 > 要确认 > 能做。知识库里一页都挑不出 / 参数表一格都没填出来，整单「判断不了」并说清缺哪几格
（`Review.missing`：「平钢化炉最大长边」这种——知识库要补的正是这几格，不是判法要改）。

花钱：知识库每变一次一次模型调用（`capability.model` 那一档，缺省 flash；输入 = 知识页 + 参数表，几千 token）。
纯 bll、零 Qt；模型调用只在 `extract` 里。
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import sys
import unicodedata
from dataclasses import dataclass, field

from bll.inbox import capability, products as pm
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN
from bll.inbox.checklist import norm_text

_log = logging.getLogger(__name__)

#: 存进读后记录那张表的版本（骨架 / 提示词 / 闸门改了、老的参数表要作废时加一）
SPEC_VERSION = 1
KEY_PREFIX = "cap-plant-"
#: 设置的代码层缺省（`config/inbox.example.yaml` 的 `capability.review_rows` 同值）
DEFAULTS = {"review_rows": True}
#: 一格原文最长多少字（同 `capability_ai._QUOTE_MAX`）
_QUOTE_MAX = 150
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 参数表里值是「是 / 否」那几格（骨架里 unit 为空的参数、设备有没有、镀膜那两格）
_FLAG_WORDS_YES = ("能", "是", "有", "yes", "true")
_FLAG_WORDS_NO = ("不能", "否", "没有", "无", "no", "false")
#: 知识库挑页时用的探针：参数表本身（命中「钢化」「磨边」「切割」这些词的作业指导书跟着带进来）
_RANK = {OUTSOURCE: 3, UNKNOWN: 2, CONFIRM: 1, OK: 0}
STATUS_ZH = capability.STATUS_ZH


def enabled(settings: dict | None) -> bool:
    """`capability.review_rows`（缺省开）；`capability.enabled` 关着也不判。"""
    cap = (settings or {}).get("capability") if isinstance(settings, dict) else None
    cap = cap if isinstance(cap, dict) else {}
    if cap.get("enabled", True) in (False, "false", "no", "off", 0, "0"):
        return False
    return cap.get("review_rows", DEFAULTS["review_rows"]) not in (False, "false", "no", "off", 0, "0")


# ---------------------------------------------------------------- 骨架与参数表

@dataclass(frozen=True)
class Slot:
    path: str            # equipment.temper_flat.params.max_long / equipment.temper_flat.present / raw_glass.thicknesses_mm
    title: str           # 平钢化炉最大长边
    unit: str = ""       # mm / 张 / 空 = 是 / 否
    kind: str = "number"  # number / flag / list


def template_plant() -> dict:
    """参数表的骨架：随程序发的 `plant.example.yaml`（全是 TODO(plant)）盖在代码缺省上。**不读数据盘那份**——
    这里要的是知识库说了什么，不是哪台机器上手填过什么。读不出回 {}。"""
    try:
        from bll import config as _cfg
        from bll.inbox.config import PLANT_DEFAULTS, _merge  # noqa: PLC2701 - 同一份合并口径

        template = _cfg.load_template_yaml("plant")
        return _merge(PLANT_DEFAULTS, template if isinstance(template, dict) else {})
    except Exception:  # noqa: BLE001
        _log.exception("工艺审核读参数表骨架出错")
        return {}


_FIXED_SLOTS = (
    Slot("raw_glass.thicknesses_mm", "原片常用厚度", "mm", "list"),
    Slot("interlayer.pvb_mm", "PVB 单张厚度", "mm", "list"),
    Slot("interlayer.sgp_mm", "SGP 单张厚度", "mm", "list"),
    Slot("interlayer.max_stack", "胶片最多叠几张", "张", "number"),
    Slot("insulating.spacer_mm", "中空层厚度", "mm", "list"),
    Slot("coating.own_line", "厂里有没有自己的镀膜线", "", "flag"),
    Slot("coating.temper_after_coat_outsource", "先钢化后镀膜是不是外协", "", "flag"),
)


def catalog(plant: dict | None = None) -> list[Slot]:
    """参数表（给模型看、也是闸门认的那几格）：每台设备「有没有」+ 它的每个参数，外加原片 / 胶片 / 中空层 / 镀膜那几格。"""
    plant = plant if plant is not None else template_plant()
    out: list[Slot] = list(_FIXED_SLOTS)
    for eq_key, eq in (plant.get("equipment") or {}).items():
        if not isinstance(eq, dict):
            continue
        name = str(eq.get("name") or eq_key)
        out.append(Slot(f"equipment.{eq_key}.present", f"{name}：有没有这台设备", "", "flag"))
        for key, raw in (eq.get("params") or {}).items():
            label = str((raw or {}).get("label") or key) if isinstance(raw, dict) else str(key)
            unit = str((raw or {}).get("unit") or "") if isinstance(raw, dict) else ""
            out.append(Slot(f"equipment.{eq_key}.params.{key}", f"{name}{label}", unit, "number" if unit else "flag"))
    return out


def catalog_text(slots) -> str:
    lines = ["【参数表（path | 名字 | 单位 / 填法）】"]
    for s in slots:
        how = ("数字，单位 " + s.unit) if s.kind == "number" and s.unit else \
              ("几个数字的列表，单位 " + s.unit) if s.kind == "list" else "是 / 否"
        lines.append(f"{s.path} | {s.title} | {how}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 问模型、把关

def _prompt_rules() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_plant.md")
    if not rules.strip():
        rules = ("把本厂资料里明确写了的设备参数填进参数表，每格配一句本厂资料逐字原文；没写的不填、不猜。"
                 '只输出 {"values": [{"path", "value", "quote"}]}。')
    return rules.strip()


def _squash(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def _num_text(v) -> str:
    text = f"{float(v):g}" if isinstance(v, (int, float)) else str(v)
    return text


def _flag(value):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in _FLAG_WORDS_YES:
        return True
    if text in _FLAG_WORDS_NO:
        return False
    return None


def gate(raw, slots, knowledge: str) -> tuple[dict, dict, list[str]]:
    """模型交回来的 → 过得了关的格子。回 ({path: 值}, {path: 原文}, 丢掉的原因)。

    每格：path 要在参数表里；quote 逐字在本厂资料里（去空白、NFKC）、不超过 `_QUOTE_MAX` 字；数字 / 列表里的每个数
    要在 quote 里原样写着（「3600」在「宽不超过 3600」里）；「不限」照收（`capability.is_unlimited`）；是 / 否只认那几个词。"""
    by_path = {s.path: s for s in slots}
    squashed = _squash(knowledge)
    values: dict = {}
    quotes: dict = {}
    dropped: list[str] = []
    items = (raw or {}).get("values") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}, {}, ["模型没交出 values 这一格"]
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            dropped.append(f"第 {n} 格不是一份参数")
            continue
        path = str(item.get("path") or "").strip()
        slot = by_path.get(path)
        if slot is None:
            dropped.append(f"第 {n} 格「{path or '（空）'}」不在参数表里")
            continue
        quote = str(item.get("quote") or "").strip()
        if not quote or len(quote) > _QUOTE_MAX or _squash(quote) not in squashed:
            dropped.append(f"{slot.title}：原文核不上本厂资料")
            continue
        value = item.get("value")
        if slot.kind == "flag":
            got = _flag(value)
            if got is None:
                dropped.append(f"{slot.title}：值要是「是 / 否」，收到的是 {value!r}")
                continue
            value = got
        elif capability.is_unlimited(value):
            value = "不限"
        else:
            nums = value if isinstance(value, list) else [value]
            cleaned: list = []
            ok = bool(nums)
            for v in nums:
                try:
                    f = float(str(v).strip())
                except (TypeError, ValueError):
                    ok = False
                    break
                if _num_text(f) not in quote and _num_text(f).rstrip("0").rstrip(".") not in quote \
                        and str(v).strip() not in quote:
                    ok = False
                    break
                cleaned.append(int(f) if f == int(f) else f)
            if not ok:
                dropped.append(f"{slot.title}：值 {value!r} 里的数不在原文里")
                continue
            value = cleaned if slot.kind == "list" else cleaned[0]
        values[path] = value
        quotes[path] = quote
    return values, quotes, dropped


def fill(plant: dict, values: dict) -> dict:
    """把过了关的值写进骨架（深拷贝）：`equipment.X.params.Y` 写进那一格的 `value`，别的路径直接写值。"""
    out = copy.deepcopy(plant or {})
    for path, value in (values or {}).items():
        parts = path.split(".")
        node = out
        for key in parts[:-1]:
            nxt = node.get(key)
            if not isinstance(nxt, dict):
                nxt = node[key] = {}
            node = nxt
        last = parts[-1]
        if parts[:1] == ["equipment"] and len(parts) == 4 and parts[2] == "params":
            cell = node.get(last)
            if isinstance(cell, dict):
                cell["value"] = value
            else:
                node[last] = {"value": value, "label": last}
        else:
            node[last] = value
    return out


def extract(knowledge: str, settings: dict, *, should_stop=None, cfg: dict | None = None) -> tuple[dict | None, str, bool]:
    """让模型把知识库读成参数表、程序把关。返回 (要存的那一份, 没成时的说明, 没成是不是一时的)。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object
    from bll.inbox.capability_ai import params as cap_params

    plant = template_plant()
    slots = catalog(plant)
    if not slots or not str(knowledge or "").strip():
        return None, "没有参数表骨架或知识库是空的", False
    model = str(cap_params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    prompt = (f"{_prompt_rules()}\n\n【本厂资料】\n{knowledge}\n\n{catalog_text(slots)}\n\n"
              "再说一遍：只填本厂资料里明确写了的格，每格配本厂资料逐字原文，只输出那一个 JSON。")
    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0, model=model,
                      thinking=bool((settings.get("ai") or {}).get("thinking", False)), should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, "已停下来了", True
    if result.truncated:
        return {"ok": False, "note": result.truncated_note}, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict) or not isinstance(obj.get("values"), list):
        print(f"[inbox] 工艺参数表不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return {"ok": False, "note": "模型这次没有按格式回答"}, "模型这次没有按格式回答", False
    values, quotes, dropped = gate(obj, slots, knowledge)
    return {"ok": True, "plant": fill(plant, values), "values": values, "quotes": quotes, "dropped": dropped}, "", False


# ---------------------------------------------------------------- 存一份、什么时候重读

def plant_key() -> str:
    """参数表存在读后记录那张表里的键：`cap-plant-<连的是哪个库>`（换到别家库不认错）。"""
    try:
        from bll.store.db_identity import db_key

        return f"{KEY_PREFIX}{db_key()}"
    except Exception:  # noqa: BLE001
        return f"{KEY_PREFIX}db"


def stored(conn) -> dict | None:
    from bll.inbox import facts_store

    try:
        got = facts_store.get(conn, plant_key(), SPEC_VERSION)
    except Exception:  # noqa: BLE001
        _log.exception("工艺审核取参数表出错")
        return None
    return got if isinstance(got, dict) else None


def store(conn, record: dict, settings: dict) -> str:
    from bll.inbox import facts_store
    from bll.inbox.capability_ai import params as cap_params

    model = str(cap_params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    return facts_store.put(conn, plant_key(), record, model=model, spec_version=SPEC_VERSION)


def knowledge_text(settings: dict, *, conn=None, pages=None) -> tuple[str, list]:
    """给参数表用的本厂资料：同按产品判那一路（公司共享、已确认的知识页），探针是参数表本身。回 (正文, 带了哪几页)。"""
    from bll.inbox.capability_ai import knowledge_for, params as cap_params

    probe = catalog_text(catalog())
    text, included, _omitted = knowledge_for(probe, conn=conn, pages=pages, budget=cap_params(settings)["knowledge_chars"])
    return text, included


def ensure(conn, settings: dict, pages, ai_ready: bool, *, should_stop=None, cfg: dict | None = None) -> tuple[dict | None, str]:
    """这一轮用的参数表：存着的那一份对应的知识库版本没变就用它；变了（或还没有）且模型用得上，就读一次知识库、存下来。
    回 (记录, 没读成时的一句)。知识库里一页都挑不出：存一份空的（`no_knowledge`），下次知识库变了再读。"""
    from bll.inbox.service import knowledge_version

    if not enabled(settings):
        return None, ""
    version = knowledge_version(pages)
    record = stored(conn)
    if record is not None and str(record.get("knowledge") or "") == version:
        # 同一版知识库已经读过（读成了、知识库里没有、或模型回的不能用——那种重来多半一样）：不再问，知识库变了才再读；
        # 一时没成（连不上、限流、停了）的那种不存，所以到不了这里
        return record, ""
    if not ai_ready:
        return record, ""
    text, included = knowledge_text(settings, conn=conn, pages=pages)
    if not text.strip():
        fresh = {"ok": False, "no_knowledge": True, "knowledge": version, "pages": []}
        store(conn, fresh, settings)
        return fresh, ""
    got, why, transient = extract(text, settings, should_stop=should_stop, cfg=cfg)
    if got is None:
        return record, why or "参数表这次没读成"
    got["knowledge"] = version
    got["pages"] = list(included)
    if got.get("ok") or not transient:
        store(conn, got, settings)
    return got, ""


def record_tag(record: dict | None) -> str:
    """指纹里参数表那一截：参数表换了（知识库变了、第一次读出来）列着的单都要重算一遍（零模型）。没有回空串。"""
    if not isinstance(record, dict) or not record.get("ok"):
        return ""
    body = json.dumps(record.get("values") or {}, ensure_ascii=False, sort_keys=True)
    return "p" + hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- 逐片判

@dataclass
class RowReview:
    no: str                   # 编号 / 第几行
    size: str                 # 宽 × 高
    name: str                 # 玻璃配置
    qty: str = ""
    status: str = UNKNOWN
    reasons: list = field(default_factory=list)
    source: str = ""

    @property
    def status_zh(self) -> str:
        return STATUS_ZH.get(self.status, self.status)


@dataclass
class Review:
    rows: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    summary: str = ""
    chip: str = ""              # 卡片上那枚：只有有外协的片才有
    status: str = UNKNOWN
    missing: list = field(default_factory=list)      # 知识库里没写、判到了的参数（标题）
    note: str = ""              # 参数表那一头的事实（没读过 / 知识库里没有）

    @property
    def total(self) -> int:
        return len(self.rows)


def _flag_item(items, key: str) -> bool:
    for r in items or []:
        if getattr(getattr(r, "spec", None), "key", "") == key:
            return str(getattr(r, "value", "") or "").strip().startswith("是")
    return False


def _texts(data, said) -> list[str]:
    from bll.inbox.evidence import note_lines

    texts = [str(c.get("requirements_text") or "") for c in getattr(data, "contracts", []) or []]
    texts += [str(s.get("remark_raw") or "") for s in getattr(data, "sheets", []) or []]
    for m in getattr(data, "lists", []) or []:
        texts += note_lines(m.get("notes_json"))
    texts += [str(x or "") for x in said or ()]
    return [t for t in texts if t.strip()]


def review(data, items, pieces, record: dict | None, cap=None, *, said=()) -> Review | None:
    """这一单逐片的结论。没有逐片尺寸回 None（没得判）。`record` = `stored` 的那一份参数表；`cap` = 按产品判的那一段
    （`capability.Verdict`，同一种产品那一段判得更重时每一片跟着它）。"""
    rows = pm.sized(pieces)
    if not rows:
        return None
    out = Review()
    plant = (record or {}).get("plant") if isinstance(record, dict) and record.get("ok") else None
    if not isinstance(plant, dict):
        plant = template_plant()
        out.note = "知识库里没有挑得出的工艺资料" if isinstance(record, dict) and record.get("no_knowledge") \
            else "参数表还没从知识库里读出来"
    shape, drill = _flag_item(items, "shape"), _flag_item(items, "cnc")
    coat_after = capability.coat_after_temper_in(_texts(data, said), plant)
    by_product: dict = {}
    for g in getattr(cap, "groups", None) or []:
        by_product.setdefault(norm_text(g.config), g)
    specs: dict = {}
    needs: list = []
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    for i, p in enumerate(rows, 1):
        name = str(p.name or "")
        spec = specs.get(name) or specs.setdefault(name, capability.glass_spec.read(name))
        line = capability.judge_line(spec, p.width, p.height, plant, shape=shape, drill=drill,
                                     coat_after_temper=coat_after)
        status, reasons = line.status, list(line.reasons)
        for n in line.needs:
            if n.title not in needs:
                needs.append(n.title)
        g = by_product.get(norm_text(name))
        if g is not None and _RANK.get(g.status, 0) > _RANK.get(status, 0):
            status = g.status
            reasons += [f"按产品判：{r}" for r in g.reasons] or ["按产品判"]
        elif g is not None and g.status == status == OUTSOURCE:
            reasons += [f"按产品判：{r}" for r in g.reasons]
        counts[status] += 1
        size = f"{p.width} × {p.height}" if p.has_size else (p.text or "宽高未提供")
        out.rows.append(RowReview(no=p.no or f"第 {i} 行", size=size, name=name, qty=str(p.qty or ""),
                                  status=status, reasons=reasons, source=p.source))
    out.counts = counts
    out.missing = needs
    total = len(rows)
    bits = [f"{counts[k]} 片{STATUS_ZH[k]}" for k in (OK, OUTSOURCE, CONFIRM, UNKNOWN) if counts[k]]
    out.summary = "、".join(bits)
    if counts[OUTSOURCE]:
        out.status = OUTSOURCE if counts[OUTSOURCE] == total else "partial"
        out.chip = "需外协" if counts[OUTSOURCE] == total else f"外协 {counts[OUTSOURCE]} 片"
    elif counts[UNKNOWN]:
        out.status = UNKNOWN
    elif counts[CONFIRM]:
        out.status = CONFIRM
    else:
        out.status = OK
    return out


def review_said(rv: Review | None) -> dict | None:
    """给 AI 工具 `inbox_status` 的那一段（数据）。"""
    if rv is None:
        return None
    out: dict = {"结论": rv.summary or "没得判"}
    if rv.note:
        out["参数表"] = rv.note
    if rv.missing:
        out["知识库里没写的参数"] = list(rv.missing)
    out["逐片"] = [{"编号": r.no, "尺寸": r.size, "配置": r.name or "未提供", "结论": r.status_zh,
                  "理由": "；".join(r.reasons) or "未提供"} for r in rv.rows[:60]]
    if len(rv.rows) > 60:
        out["逐片还有"] = f"{len(rv.rows) - 60} 行没列出"
    return out


__all__ = ["SPEC_VERSION", "DEFAULTS", "Slot", "Review", "RowReview", "enabled", "template_plant", "catalog",
           "catalog_text", "gate", "fill", "extract", "stored", "store", "ensure", "record_tag", "review",
           "review_said", "plant_key", "knowledge_text", "STATUS_ZH"]
