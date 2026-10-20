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

2026-10-19 同日第二版：数字由程序按格式读，模型只逐组复核、两遍都认才收
----------------------------------------------------------------
第一版让模型整页读成参数表，真 qwen3.8-max 两遍各漏了七到九格「300～22000」这种一眼能读的最大长边、把性能报告里试验配置的
12A 当成了能做的中空层、两遍之间还差两格；我照同一份文字手填了 51 格。用户拍板：「花多少 token、核查花多少时间，对于工厂来说
完全没有负担。如果 max 的复杂任务做的比 flash 好，就全盘用 max，不考虑成本。」于是：
- **数字这一层由程序读**（`plant_parse.parse`：这一页本来就是「设备名：A～B，宽 C～D；能做 X」的写法，连页上的两条约定
  「最小 N 指两条边都不能小于 N」「最大尺寸按钢化炉判」也认），每格带着它出自的那一句，照旧过 `gate`；
- **模型只复核**（`verify_group`）：一组一组问（一台设备一组，只给它那几句资料 + 这一组的格 + 程序读出来的值），
  逐格答「对 / 错」，资料写了而程序没读到的格补上；**同一组问 `review_runs`（缺省 2）遍，两遍都答「对」的程序值才留、
  两遍都补且值一样的才收**，有一遍不认的格丢掉并记进 `disagree`（那一片照旧「判断不了」并列出缺哪几格——宁可少填，不填错）；
- 复核用强模型（`capability.review_model` 留空 = `ai_routing.yaml` 的 heavy_model，再空 = llm.yaml text 段，锦绣前程是 qwen3.8-max）；
- 交给参数表的知识不带拖进来的文件写出来的「要点」页（那是模型写的摘要，不是厂里的资料；`knowledge_text` 过滤，
  `_for_params`）。
花钱：知识库每变一次约「组数 × review_runs」次强模型调用（锦绣前程那页约 16 组 × 2），每一单零模型。
纯 bll、零 Qt；模型调用只在 `extract` / `verify_group` 里。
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
#: 2 = 2026-10-19 第二版：程序解析 + 逐组复核两遍（第一版整页让模型读的那份作废）
SPEC_VERSION = 3
KEY_PREFIX = "cap-plant-"
#: 设置的代码层缺省（`config/inbox.example.yaml` 的 `capability.review_rows` / `review_model` / `review_runs` 同值）
DEFAULTS = {"review_rows": True, "review_model": "", "review_runs": 2}
#: 复核那一步要强模型的原因（`router.pick_route(strong=)`）
STRONG_WHY = "工艺审核逐格复核参数表"
#: 一组最多问几次才凑够 review_runs 遍有效回答（没按格式回答的那一遍不算）
_MAX_ATTEMPTS_EXTRA = 1
#: 一格原文最长多少字（同 `capability_ai._QUOTE_MAX`）
_QUOTE_MAX = 150
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 参数表里值是「是 / 否」那几格（骨架里 unit 为空的参数、设备有没有、镀膜那两格）
_FLAG_WORDS_YES = ("能", "是", "有", "yes", "true")
_FLAG_WORDS_NO = ("不能", "否", "没有", "无", "no", "false")
#: 知识库挑页时用的探针：参数表本身（命中「钢化」「磨边」「切割」这些词的作业指导书跟着带进来）
_RANK = {OUTSOURCE: 3, UNKNOWN: 2, CONFIRM: 1, OK: 0}
STATUS_ZH = capability.STATUS_ZH
#: 有产品、没有一行带尺寸时那一组的结论（数据：`service._review_rows`）
NO_ROWS = "没有逐片尺寸"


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


#: 随包模板 `plant.example.yaml` 里这四份清单填的是**样例值**（原片厚度、PVB / SGP 单张、中空层），不是哪家厂的。
#: 骨架里一律空着：判法里空清单 = 不查（`capability.judge_line`），知识库写了才按知识库的。不空的话知识页一字没提
#: 中空层厚度的厂也会被按样例清单判「24A 不在工艺清单里」（2026-10-19 消化查缺补漏表时查出：米兰之窗那单就是 24A）。
_SAMPLE_LISTS = (("raw_glass", "thicknesses_mm"), ("interlayer", "pvb_mm"), ("interlayer", "sgp_mm"),
                 ("insulating", "spacer_mm"))


def template_plant() -> dict:
    """参数表的骨架：随程序发的 `plant.example.yaml`（全是 TODO(plant)）盖在代码缺省上。**不读数据盘那份**——
    这里要的是知识库说了什么，不是哪台机器上手填过什么。四份样例清单空着（`_SAMPLE_LISTS`）。读不出回 {}。"""
    try:
        from bll import config as _cfg
        from bll.inbox.config import PLANT_DEFAULTS, _merge  # noqa: PLC2701 - 同一份合并口径

        template = _cfg.load_template_yaml("plant")
        plant = _merge(PLANT_DEFAULTS, template if isinstance(template, dict) else {})
        for section, key in _SAMPLE_LISTS:
            node = plant.get(section)
            if isinstance(node, dict):
                node[key] = []
        return plant
    except Exception:  # noqa: BLE001
        _log.exception("工艺审核读参数表骨架出错")
        return {}


_FIXED_SLOTS = (
    Slot("raw_glass.thicknesses_mm", "原片常用厚度", "mm", "list"),
    Slot("interlayer.pvb_mm", "PVB 单张厚度", "mm", "list"),
    Slot("interlayer.sgp_mm", "SGP 单张厚度", "mm", "list"),
    Slot("interlayer.max_stack", "胶片最多叠几张", "张", "number"),
    Slot("insulating.spacer_mm", "中空层厚度", "mm", "list"),
    Slot("insulating.spacer_max_mm", "中空层最大厚度", "mm", "number"),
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
    """数印成人写的样子（22000、1.52、3.6），不带浮点噪声；写法只此一份 `bll/numfmt.fmt_num`（`%g` 只留 6 位有效数字）。"""
    from bll.numfmt import fmt_num

    return fmt_num(float(v), None) if isinstance(v, (int, float)) else str(v)


def _flag(value):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in _FLAG_WORDS_YES:
        return True
    if text in _FLAG_WORDS_NO:
        return False
    return None


#: 列表格（原片厚度、胶片单张厚度、中空层厚度）的片段里带着这些词 = 资料给的是界、不是几档（「PVB 单张厚度不小于 1.52」），
#: 不收：收了判法就把 1.52 当成唯一一档、0.76 两张叠成 1.52 也成了「叠不出来」（2026-10-19 真 qwen3.8-max 复核两遍都这么填）
_BOUND_RE = re.compile(r"不小于|不大于|不超过|不低于|不少于|大于|小于|以上|以下|≥|≤|>=|<=")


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
        elif slot.kind == "list" and _BOUND_RE.search(unicodedata.normalize("NFKC", quote)):
            dropped.append(f"{slot.title}：「{quote[:30]}」是界不是清单")
            continue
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


def _check_prompt_rules() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_plant_check.md")
    if not rules.strip():
        rules = ("逐格复核程序从本厂资料里读出来的设备参数：每一格答「对」或「错」；资料里明确写了而程序没读到的格补上，"
                 '每格配一句逐字原文。只输出 {"checks": [{"path", "verdict", "why"}], "values": [{"path", "value", "quote"}]}。')
    return rules.strip()


def review_model(settings: dict) -> str:
    """复核那一步用哪个模型：`capability.review_model`；留空 = 强模型（`ai_routing.yaml` 的 heavy_model，再空 = llm.yaml text 段）。"""
    from bll.inbox.capability_ai import params as cap_params

    name = str(cap_params(settings).get("review_model") or "").strip()
    if name:
        return name
    try:
        from bll.ai.router import pick_route

        return str(pick_route("", strong=STRONG_WHY).model or "")
    except Exception:  # noqa: BLE001 - 分流配置读不出就不覆盖模型名（llm.yaml 的 text 段本来就是强模型）
        _log.exception("工艺审核取强模型名出错")
        return ""


def review_runs(settings: dict) -> int:
    from bll.inbox.capability_ai import params as cap_params

    try:
        return max(1, min(5, int(cap_params(settings).get("review_runs") or DEFAULTS["review_runs"])))
    except (TypeError, ValueError, OverflowError):
        return DEFAULTS["review_runs"]


def _group_title(group: str, plant: dict) -> str:
    eq = (plant.get("equipment") or {}).get(group)
    if isinstance(eq, dict):
        return str(eq.get("name") or group)
    return {"raw_glass": "原片", "interlayer": "胶片", "insulating": "中空层", "coating": "镀膜"}.get(group, group)


def _shown(value) -> str:
    """程序读出来的值印给模型看：是 / 否那几格印「是」「否」（印成 True 真 qwen3.8-max 一遍答对一遍答错），列表用顿号。"""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(_num_text(v) if isinstance(v, (int, float)) else str(v) for v in value)
    return _num_text(value) if isinstance(value, (int, float)) else str(value)


def _check_prompt(title: str, context: str, slots, program: dict, quotes: dict) -> str:
    lines = [f"{s.path} | {_shown(program[s.path])} | 出自：{quotes.get(s.path, '')}" for s in slots if s.path in program]
    read = "\n".join(lines) if lines else "（程序这一组一格都没读出来）"
    return (f"{_check_prompt_rules()}\n\n【本厂资料（只摘了与「{title}」有关的几句）】\n{context}\n\n"
            f"{catalog_text(slots).replace('【参数表（', '【参数表（这一组：', 1)}\n\n【程序按格式读出来的（path | 值 | 出自哪一句）】\n{read}\n\n"
            "再说一遍：程序读出来的每一格都要答「对」或「错」；资料里明确写了而程序没读到的才补进 values、每格配逐字原文；"
            "只输出那一个 JSON。")


_MISSING = object()


def _norm_value(v):
    if isinstance(v, list):
        return tuple(_norm_value(x) for x in v)
    return str(v).strip().lower()


def _ask_once(prompt: str, model: str, settings: dict, *, should_stop, cfg):
    """问一遍。返回 (ChatResult | None, 没成时的说明, 是不是一时的)。"""
    from bll.ai.llm_client import LlmError, chat

    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0, model=model,
                      thinking=bool((settings.get("ai") or {}).get("thinking", False)), should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, "已停下来了", True
    return result, "", False


def verify_group(group: str, title: str, context: str, slots, program: dict, quotes: dict, knowledge: str,
                 settings: dict, *, model: str, runs: int, should_stop=None, cfg: dict | None = None) -> dict:
    """一组参数交给模型复核 `runs` 遍：程序读出的格两遍都答「对」（且没给出另一个值）才留；程序没读到、两遍都补且值一样的才收。
    返回 {"values", "quotes", "verified", "added", "disagree", "notes"}，或 {"error": 说明, "transient": bool}（整趟停下）。"""
    from bll.ai.llm_client import extract_json_object

    prompt = _check_prompt(title, context, slots, program, quotes)
    got_runs: list[dict] = []
    attempts = 0
    notes: list[str] = []
    while len(got_runs) < runs and attempts < runs + _MAX_ATTEMPTS_EXTRA:
        attempts += 1
        result, why, transient = _ask_once(prompt, model, settings, should_stop=should_stop, cfg=cfg)
        if result is None:
            return {"error": why, "transient": transient}
        obj = extract_json_object(result.content) if not result.truncated else None
        if not isinstance(obj, dict):
            notes.append(f"{title}：模型有一遍没按格式回答" + ("（回答被截断）" if result.truncated else ""))
            continue
        checks: dict = {}
        for c in obj.get("checks") or []:
            if isinstance(c, dict):
                checks[str(c.get("path") or "").strip()] = str(c.get("verdict") or "").strip()
        values, vquotes, _dropped = gate({"values": obj.get("values") or []}, slots, knowledge)
        got_runs.append({"checks": checks, "values": values, "quotes": vquotes})
    out = {"values": {}, "quotes": {}, "verified": [], "added": [], "disagree": [], "notes": notes}
    if len(got_runs) < runs:
        out["disagree"] += [f"{s.title}：没凑够 {runs} 遍有效复核，没有采用" for s in slots if s.path in program]
        return out
    for s in slots:
        p = s.path
        if p in program:
            verdicts = [r["checks"].get(p, "") for r in got_runs]
            others = [r["values"][p] for r in got_runs if p in r["values"] and _norm_value(r["values"][p]) != _norm_value(program[p])]
            if all(v.startswith("对") for v in verdicts) and not others:
                out["values"][p] = program[p]
                out["quotes"][p] = quotes[p]
                out["verified"].append(p)
            else:
                said = "、".join(v or "没答" for v in verdicts)
                extra = f"，另给了 {others[0]!r}" if others else ""
                out["disagree"].append(f"{s.title}：程序读出 {program[p]!r}，复核答「{said}」{extra}，没有采用")
            continue
        vals = [r["values"].get(p, _MISSING) for r in got_runs]
        if all(v is not _MISSING for v in vals) and len({_norm_value(v) for v in vals}) == 1:
            out["values"][p] = vals[0]
            out["quotes"][p] = got_runs[0]["quotes"][p]
            out["added"].append(p)
        elif any(v is not _MISSING for v in vals):
            shown = "、".join("没填" if v is _MISSING else repr(v) for v in vals)
            out["disagree"].append(f"{s.title}：程序没读到，复核 {runs} 遍给的不一致（{shown}），没有采用")
    return out


def extract(knowledge: str, settings: dict, *, should_stop=None, cfg: dict | None = None) -> tuple[dict | None, str, bool]:
    """知识库 → 参数表：程序按格式解析，模型逐组复核两遍，两遍都认的才留。返回 (要存的那一份, 没成时的说明, 没成是不是一时的)。"""
    from bll.inbox import plant_parse

    plant = template_plant()
    slots = catalog(plant)
    if not slots or not str(knowledge or "").strip():
        return None, "没有参数表骨架或知识库是空的", False
    parsed = plant_parse.parse(knowledge, [s.path for s in slots])
    raw = {"values": [{"path": p, "value": v, "quote": parsed.quotes.get(p, "")} for p, v in parsed.values.items()]}
    program, pquotes, dropped = gate(raw, slots, knowledge)
    model = review_model(settings)
    runs = review_runs(settings)
    groups: dict[str, list] = {}
    for s in slots:
        groups.setdefault(plant_parse.group_of(s.path), []).append(s)
    values: dict = {}
    quotes: dict = {}
    verified: list = []
    added: list = []
    disagree: list = []
    notes: list = list(dropped)
    asked = 0
    for group, gslots in groups.items():
        gprogram = {s.path: program[s.path] for s in gslots if s.path in program}
        if not gprogram and not plant_parse.mentioned(knowledge, group):
            continue                        # 资料里没提到这一组，没得复核也没得补（约定那几句不算提到）
        context = plant_parse.context_lines(knowledge, group)
        got = verify_group(group, _group_title(group, plant), context, gslots, gprogram, pquotes, knowledge, settings,
                           model=model, runs=runs, should_stop=should_stop, cfg=cfg)
        if "error" in got:
            return None, str(got["error"]), bool(got.get("transient", True))
        asked += 1
        values.update(got["values"])
        quotes.update(got["quotes"])
        verified += got["verified"]
        added += got["added"]
        disagree += got["disagree"]
        notes += got["notes"]
    for d in disagree:
        print(f"[inbox] 工艺参数表复核没采用：{d}", file=sys.stderr, flush=True)
    return {"ok": True, "plant": fill(plant, values), "values": values, "quotes": quotes, "dropped": notes,
            "parsed": dict(program), "verified": verified, "added": added, "disagree": disagree,
            "groups_asked": asked, "runs": runs, "model": model}, "", False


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


def _for_params(pages) -> list:
    """给参数表用的页：去掉拖进来的文件写出来的「要点」页（模型写的摘要，不是厂里的资料——2026-10-19 真跑把一份性能报告
    要点里试验配置的 12A 当成了能做的中空层）。全文那一页是参考资料，`assemble` 本来就不按标签带。"""
    try:
        from bll.knowledge.doc_digest import REF_HEAD
    except Exception:  # noqa: BLE001
        REF_HEAD = "拖进来的文件："
    out = []
    for pg in pages or []:
        title = str(getattr(pg, "title", "") or "").strip()
        ref = str(getattr(pg, "source_ref", "") or "")
        if title.endswith(("（要点）", "(要点)")) or ref.startswith(REF_HEAD):
            continue
        out.append(pg)
    return out


def knowledge_text(settings: dict, *, conn=None, pages=None) -> tuple[str, list]:
    """给参数表用的本厂资料：同按产品判那一路（公司共享、已确认的知识页，不带「要点」页），探针是参数表本身。回 (正文, 带了哪几页)。"""
    from bll.inbox.capability_ai import knowledge_for, params as cap_params

    if pages is None:
        try:
            from bll.knowledge.sources import load_pages

            pages, _status = load_pages(conn, owner="")
        except Exception:  # noqa: BLE001
            _log.exception("工艺审核读知识页出错")
            pages = []
    probe = catalog_text(catalog())
    text, included, _omitted = knowledge_for(probe, conn=conn, pages=_for_params(pages),
                                             budget=cap_params(settings)["knowledge_chars"])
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


def _num(v) -> float | None:
    return pm._num(v)                                       # noqa: SLF001 - 同一份读法


def _spec_sig(spec) -> tuple | None:
    """一条配置读出来的层次（每片玻璃、每层胶片、每个中空层的厚度）；读不出回 None（跟谁都并得上）。
    钢不钢、超白不超白不比：图纸上只写「15mm」、合同上写「15mm超白钢化」说的是同一片（miumiu 那一单）。"""
    if spec.unreadable or not spec.panes:
        return None
    return (tuple(round(p.thickness_mm, 2) for p in spec.panes),
            tuple(round(f.thickness_mm, 2) for f in spec.films),
            tuple(round(s.mm, 2) for s in spec.spacers))


def _same_pieces(rows, specs: dict) -> list[list]:
    """几份文件里写的同一片收成一组（2026-10-20 用户报错审时实见：新华强那单家装单、回传单、委外单三份各写一遍，
    两片玻璃在工艺审核里摆了六行，「4 片要确认、2 片判断不了」）。

    只跨来源并（同一份文件里两行一样大的是两片，不并）：宽高一样（不分先后）、数量一样或有一边没写、两边的配置读出来
    一样（加工方式 + 每片厚度；有一边读不出也并）。宽高没写全的不并。先到的那一行起一组，后面的按出现的先后各找一组。"""
    groups: list[list] = []
    for p in rows:
        w, h = _num(p.width), _num(p.height)
        hit = None
        if w is not None and h is not None:
            size = tuple(sorted((round(w, 1), round(h, 1))))
            sig = _spec_sig(specs[p.name])
            for g in groups:
                head = g[0]
                gw, gh = _num(head.width), _num(head.height)
                if gw is None or gh is None or tuple(sorted((round(gw, 1), round(gh, 1)))) != size:
                    continue
                if any(q.source == p.source for q in g):
                    continue
                qtys = {str(q.qty).strip() for q in g + [p] if str(q.qty or "").strip()}
                if len(qtys) > 1:
                    continue
                sigs = {x for x in (_spec_sig(specs[q.name]) for q in g) if x is not None}
                if sig is not None and sigs and sig not in sigs:
                    continue
                hit = g
                break
        if hit is None:
            groups.append([p])
        else:
            hit.append(p)
    return groups


_DIM_NUM_RE = re.compile(r"\d{3,}(?:\.\d+)?")


def _dims(rows) -> set:
    """这一单逐行的宽、高（毫米，取一位小数比）。"""
    out = set()
    for p in rows:
        for v in (p.width, p.height):
            n = _num(v)
            if n is not None:
                out.add(round(n, 1))
    return out


def _ai_reasons(groups, piece, dims: set) -> list:
    """按产品判的几条理由里，落在这一片上的外协 / 要确认（[(结论码, 那句话)]，去重）。

    2026-10-20 用户报错审之后改：原先这种产品判「要确认」，它的每一片就跟着「要确认」、理由照抄——而理由说的常常是
    其中某一片的尺寸（「最短边150小于平钢化炉最小宽400」），宽 1148 的那几片也挂上了这一句。现在理由里（「依据」那半句
    之前）提到了这一单的某个尺寸、却没提到这一片的宽或高，就不是在说这一片，不并；没提尺寸的（「先钢化后镀膜要外协」）
    照旧每一片都并。判断不了、能做的那几条不并（尺寸、设备有没有程序自己逐片查过）。"""
    mine = set()
    for v in (piece.width, piece.height):
        n = _num(v)
        if n is not None:
            mine.add(round(n, 1))
    out: list = []
    seen: set = set()
    for g in groups:
        pairs = list(getattr(g, "items", None) or ()) or [(g.status, t) for t in g.reasons]
        for verdict, text in pairs:
            if verdict not in (OUTSOURCE, CONFIRM) or not text or text in seen:
                continue
            why = str(text).split("（依据：", 1)[0]
            cited = {round(float(n), 1) for n in _DIM_NUM_RE.findall(why)} & dims
            if cited and not (cited & mine):
                continue
            seen.add(text)
            out.append((verdict, text))
    return out


def _best_name(group, specs: dict) -> str:
    """一组里拿哪一条配置判：读得出的里面写得最全的（字最多）；都读不出用第一条。"""
    readable = [q.name for q in group if q.name and _spec_sig(specs[q.name]) is not None]
    if readable:
        return max(readable, key=lambda n: len(unicodedata.normalize("NFKC", n)))
    return group[0].name or ""


def review(data, items, pieces, record: dict | None, cap=None, *, said=()) -> Review | None:
    """这一单逐片的结论。没有逐片尺寸回 None（没得判）。`record` = `stored` 的那一份参数表；`cap` = 按产品判的那一段
    （`capability.Verdict`）。

    2026-10-20 用户报两单错审之后改的两处：
    - 几份文件里写的同一片只判一次、只摆一行（`_same_pieces`），拿读得出的、写得最全的那条配置判；
    - **按产品判的那一段只在它说「外协」「要确认」、而且有理由时才并进来**：它的「判断不了」（多半是它给的依据核不上本厂资料、
      或者它没判这一种）不再把程序逐片判出的「能做」盖成「判断不了」——尺寸、设备有没有这些程序自己逐片查过。"""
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
    for p in rows:
        name = str(p.name or "")
        if name not in specs:
            specs[name] = capability.glass_spec.read(name)
    dims = _dims(rows)
    needs: list = []
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    groups = _same_pieces(rows, specs)
    for i, group in enumerate(groups, 1):
        p = group[0]
        name = _best_name(group, specs)
        spec = specs[name] if name in specs else capability.glass_spec.read(name)
        line = capability.judge_line(spec, p.width, p.height, plant, shape=shape, drill=drill,
                                     coat_after_temper=coat_after)
        status, reasons = line.status, list(line.reasons)
        for n in line.needs:
            if n.title not in needs:
                needs.append(n.title)
        # 按产品判的那一段：这一组里各条配置对得上的那几种，挑**落在这一片上的**外协 / 要确认理由（`_ai_reasons`）
        named = [by_product.get(norm_text(q.name or "")) for q in group]
        heavy = _ai_reasons([g for g in named if g is not None], p, dims)
        top = max((v for v, _t in heavy), key=lambda v: _RANK.get(v, 0), default=None)
        if top is not None and _RANK.get(top, 0) > _RANK.get(status, 0):
            status = top
            reasons += [f"按产品判：{t}" for _v, t in heavy]
        elif top is not None and top == status == OUTSOURCE:
            reasons += [f"按产品判：{t}" for v, t in heavy if v == OUTSOURCE]
        counts[status] += 1
        size = f"{p.width} × {p.height}" if p.has_size else (p.text or "宽高未提供")
        no = next((str(q.no) for q in group if str(q.no or "").strip()), "") or f"第 {i} 行"
        qty = next((str(q.qty) for q in group if str(q.qty or "").strip()), "")
        source = "、".join(dict.fromkeys(q.source for q in group if q.source))
        out.rows.append(RowReview(no=no, size=size, name=name, qty=qty, status=status, reasons=reasons, source=source))
    out.counts = counts
    out.missing = needs
    total = len(groups)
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


__all__ = ["SPEC_VERSION", "DEFAULTS", "NO_ROWS", "Slot", "Review", "RowReview", "enabled", "template_plant", "catalog",
           "catalog_text", "gate", "fill", "extract", "verify_group", "review_model", "review_runs", "stored", "store",
           "ensure", "record_tag", "review", "review_said", "plant_key", "knowledge_text", "STATUS_ZH"]
