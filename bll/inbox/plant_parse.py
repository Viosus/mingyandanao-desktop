# -*- coding: utf-8 -*-
"""把知识库里「设备与加工能力」那一页按格式解析成设备参数表（2026-10-19，零模型）。

由来
----
2026-10-19 用真 qwen3.8-max 把知识库读成参数表，两遍各漏了七到九格「300～22000」这种一眼能读的最大长边，还把性能报告里
试验配置的 12A 当成了能做的中空层；我自己照同一份文字填了 51 格。用户拍板：准确性第一，不考虑 token 与时间。
所以数字这一层先由程序按格式读（这一页本来就是「设备名：A～B，宽 C～D；能做 X」的写法），模型只做逐格复核
（`process_review.extract`），一格一格、两遍一致才算。

只解析「名字：正文」这一种行（每行一台设备），别的页（钢化参数、作业指导书）一个数都不从这里读——那些页是给模型复核时
当上下文的。读出来的每一格都带着它出自的那一句，之后照旧过 `process_review.gate`（原文逐字在知识库里、数在原文里）。

页上的两条约定也认（都要页上真写了那句话才用，引文就是那句话）：
- 「最小 N 指两条边都不能小于 N」：一台设备只写「A～B」时，最小长边与最小短边都填 A；
- 「最大尺寸按钢化炉判」：只给一个最大值、没分长短的设备，最大短边填「不限」（宽由每片都要过的切割 / 磨边 / 钢化管着，
  与 2026-09-29 厂里设备表的填法一致）。平钢化炉、切割、磨边自己不套这一条。
平钢化炉那一行写了「超过 N 的单子要跟车间确认」就填 `confirm_long = N`（新格，`capability._machine` 对 N 到最大长边之间判要确认）。

2026-11-15（设备参数调研、「填设备参数」问卷）补的读法
---------------------------------------------------
- **「名字：值」的规整写法**（`slots` 给了参数表时）：一句以某一格的名字开头（「最大长边 22000」「能做半钢化：不能」
  「单片最大重量：3800 公斤」「3C 证书：有」），就照那一格的类型读出值，不再往下猜。问卷那一页（`plant_answers`）
  就是照这个写法由程序写出来的，读回来一格不差；人照这个写法写的也认。
- 软上限每台设备都认（「超过 N 的单子要跟车间确认」→ `confirm_long`；这一句里先说了「宽」的 → `confirm_short`）；
- 「高压釜 21000×3660」两个数都收（长与宽）；「半径 2300～100000」两头都收；「夹胶总厚度不限」「中空总厚度不超过 60」；
  钢化 / 弯钢 / 均质那一行的「玻璃厚度 4～19」；「整片重量不超过 10 吨」→ 那台设备最重（公斤）；「单片最大重量 3800 公斤」；
  平钢化炉那一行的「半钢化」「单银 / 双银 / 三银」；
- 「三银不能」这种否定写在词后面的也认（原先只看词前面三个字）。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

NUM = r"\d+(?:\.\d+)?"
_RANGE = re.compile(rf"({NUM})\s*(?:～|~|—|–|-|到|至)\s*({NUM})")
_CROSS = re.compile(rf"({NUM})\s*(?:×|x|X|\*|乘)\s*({NUM})")
_LINE = re.compile(r"^\s*[-*•·]?\s*(?P<name>[^：:\n]{1,14})[：:](?P<body>.+)$")
_NONE_LIST = re.compile(r"(?:厂里)?没有[：:]\s*(?P<names>[^。；\n]+)")
_CONFIRM_OVER = re.compile(rf"超过\s*({NUM})\s*(?:mm|毫米)?\s*的?[^。；]*?确认")
_BOTH_EDGES = re.compile(r"最小\s*N[^。\n]*两条边都不能小于")
_BY_TEMPER = re.compile(r"最大尺寸[^。\n]*按[^。\n]*钢化炉")
_LIST_HEAD = {
    "raw_glass.thicknesses_mm": re.compile(rf"原片(?:常用)?厚度[^0-9]{{0,6}}((?:{NUM}\s*[、,，/]\s*)+{NUM})"),
    "insulating.spacer_mm": re.compile(rf"中空层(?:厚度)?[^0-9]{{0,6}}((?:{NUM}\s*[、,，/]\s*)+{NUM})"),
    "interlayer.pvb_mm": re.compile(rf"PVB(?:\s*单张)?(?:厚度)?[^0-9]{{0,6}}((?:{NUM}\s*[、,，/]\s*)+{NUM})"),
    "interlayer.sgp_mm": re.compile(rf"SGP(?:\s*单张)?(?:厚度)?[^0-9]{{0,6}}((?:{NUM}\s*[、,，/]\s*)+{NUM})"),
}

#: 设备名的几种叫法（长的先认：「弯钢化炉」压过「钢化炉」）
ALIASES: dict[str, tuple[str, ...]] = {
    "cutting": ("自动切割机", "切割机", "切割"),
    "edging": ("双边磨连线", "双边磨", "磨边连线", "磨边线", "磨边机", "磨边"),
    "cnc": ("CNC 加工中心", "CNC加工中心", "加工中心", "CNC"),
    "waterjet": ("水刀",),
    "drilling": ("钻孔机", "钻孔"),
    "screen_print": ("丝网印刷（彩釉）", "丝网印刷", "丝印", "彩釉"),
    "digital_print": ("数码打印",),
    "temper_flat": ("平钢化炉", "平钢炉", "钢化炉"),
    "temper_bent": ("弯钢化炉", "弯钢炉"),
    "temper_multi_bent": ("多曲弯钢化炉", "多曲弯"),
    "hot_bend": ("热弯炉", "热弯"),
    "heat_soak": ("均质（热浸炉）", "均质炉", "热浸炉", "均质"),
    "laminating": ("夹胶线", "夹层线", "夹胶"),
    "insulating_line": ("中空生产线", "中空线"),
    "packing": ("包装",),
}
#: 复核时给模型看哪几句：这台设备的别名，外加这几个词
GROUP_WORDS: dict[str, tuple[str, ...]] = {
    "raw_glass": ("原片", "厚度"),
    "interlayer": ("胶片", "PVB", "SGP", "夹胶", "中间层"),
    "insulating": ("中空层", "中空", "间隔条"),
    "coating": ("镀膜", "Low-E", "LOW-E", "low-e"),
    "handling": ("单片最大重量", "单片最重", "重量"),
    "ccc": ("3C", "CCC", "证书"),
}
_FLAG_WORDS = (
    # (正文里的词, 设备, 参数)
    (("四边精磨",), "edging", "four_edge_fine"),
    (("Low-E", "LOW-E", "low-e"), "temper_bent", "lowe_ok"),
    (("充氩",), "insulating_line", "argon"),
    (("三玻两腔", "多玻多腔", "多腔"), "insulating_line", "three_pane"),
    (("弯玻璃能做中空", "弯玻璃可做中空", "弯中空"), "insulating_line", "bent_ok"),
    (("弯玻璃能夹胶", "弯玻璃可夹胶", "弯夹胶"), "laminating", "bent_ok"),
    (("SGP",), "laminating", "sgp_ok"),
    (("木箱",), "packing", "wooden_case"),
    (("A 字架", "A字架"), "packing", "a_frame"),
    (("半钢化", "半钢"), "temper_flat", "hs_ok"),
    (("单银",), "temper_flat", "lowe_single"),
    (("双银",), "temper_flat", "lowe_double"),
    (("三银",), "temper_flat", "lowe_triple"),
)
_NEGATIONS = ("不能", "不可", "不做", "没有", "无法", "不")
#: 否定写在词后面（「三银不能」「半钢化做不了」）
_AFTER_NEGATIONS = ("不能", "不可", "不行", "做不了", "不做", "没有")


def group_of(path: str) -> str:
    """参数表里一格归哪一组：`equipment.X.…` 归设备 X，`raw_glass.…` 这几段按第一截。"""
    parts = str(path or "").split(".")
    if parts[:1] == ["equipment"] and len(parts) >= 2:
        return parts[1]
    return parts[0] if parts and parts[0] else ""


@dataclass
class Parsed:
    values: dict = field(default_factory=dict)       # path → 值（数字 / 列表 / True / False / "不限"）
    quotes: dict = field(default_factory=dict)       # path → 出自哪一句
    notes: list = field(default_factory=list)        # 没读成的说明（人看）


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def _num(text: str):
    f = float(text)
    return int(f) if f == int(f) else f


def device_of(name: str) -> str | None:
    """「名字：」里的名字是哪台设备：去掉空格与括号里的话之后要**恰好**是一个别名。
    「切割压力（公斤）：…」「磨边线是高力威双边端头磨：…」这种作业指导书里的行名字里带着设备名，但不是设备那一行，
    照「包含」认会把切割压力 1.25 读成版面长边（2026-10-19 真知识页上实测）。"""
    plain = re.sub(r"[（(].*?[)）]", "", _norm(name)).replace(" ", "").strip("：: ")
    if not plain:
        return None
    for key, aliases in ALIASES.items():
        for a in aliases:
            flat = _norm(a).replace(" ", "")
            if plain == flat or plain == re.sub(r"[（(].*?[)）]", "", flat):
                return key
    return None


def _flag_value(clause: str, words) -> bool | None:
    text = _norm(clause)
    for w in words:
        i = text.find(_norm(w))
        if i < 0:
            continue
        before = text[max(0, i - 3):i]
        after = text[i + len(_norm(w)):].lstrip()
        if any(after.startswith(n) for n in _AFTER_NEGATIONS):
            return False
        return not any(before.endswith(n) for n in _NEGATIONS)
    return None


def _clauses(body: str) -> list[str]:
    """按 ；。，, 切成一句一句（NFKC 之后全角逗号已经是半角）；括号里的逗号不切。"""
    parts: list[str] = []
    depth = 0
    cur = ""
    for ch in body:
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "；;。，,":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


#: 数字后面跟着这些单位的句子不是尺寸（作业指导书里的气压、压力、温度、速度、目数、角度）；
#: 「厚度」「角度」里的「度」、「毫米」里的「米」不算，所以按「数字 + 单位」认
_NOT_SIZE = re.compile(rf"(?:{NUM}\s*(?:MPa|mpa|公斤|kg|吨|°C|℃|%|秒|目|m/s|(?<!毫)米|度)|公差)")
#: 「一道胶最多叠 2 张」→ 胶片最多叠几张（参数表 `interlayer.max_stack`，2026-10-19 厂里填的查缺补漏表）
_MAX_STACK = re.compile(rf"最多叠\s*({NUM})\s*(?:张|层)")
#: 「中空层厚度小于 30」「中空层不超过 30」→ 中空层最大厚度（`insulating.spacer_max_mm`）；列出几档的仍走 `_LIST_HEAD`
_SPACER_MAX = re.compile(rf"中空层(?:厚度)?\s*(?:不超过|不大于|最大|小于|≤)\s*({NUM})")
_MIN_SIZE_MM = 50.0
#: 「整片重量不超过 10 吨」「最重 1100 公斤」（2026-11-15）→ 那台设备的 `max_weight_kg`；吨换成公斤（闸门认这一种换算）
_WEIGHT = re.compile(rf"(?:重量|最重)\s*(?:不超过|不大于|最大|最重|≤)?\s*({NUM})\s*(吨|t|公斤|千克|kg)", re.IGNORECASE)
#: 「单片最大重量 3800 公斤」（一行，不在哪台设备底下）→ `handling.max_weight_kg`
_HANDLING_WEIGHT = re.compile(rf"单片(?:最大)?(?:重量|最重)\s*(?:不超过|不大于|最大|≤)?\s*({NUM})\s*(吨|t|公斤|千克|kg)",
                              re.IGNORECASE)
#: 「总厚度不限 / 不超过 60」：夹胶线 → 成品最厚，中空线 → 中空成品最厚
_TOTAL_KEYS = {"laminating": "max_total_mm", "insulating_line": "unit_max_mm"}
_TOTAL_MAX = re.compile(rf"(?:不超过|不大于|最大|最厚|≤)\s*({NUM})")
#: 「玻璃厚度 4～19」在这几台设备那一行时是它能做的厚度范围
_THICKNESS_DEVICES = ("cutting", "temper_flat", "temper_bent", "heat_soak")
#: 规整写法里一格的值：是 / 否那几种说法（`capability._yes` 同一张词表）
_YES_WORDS = ("能", "是", "有", "yes", "true")
_NO_WORDS = ("不能", "否", "没有", "无", "no", "false")
_LABEL_LINE = re.compile(r"^\s*[-*•·]?\s*(?P<name>[^：:\n]{1,40})[：:](?P<body>.+)$")


def _weight_kg(num: str, unit: str):
    v = float(num) * (1000 if unit.lower() in ("吨", "t") else 1)
    return int(v) if v == int(v) else v


def _flat(text: str) -> str:
    return _norm(text).replace(" ", "").lower()


def label_value(text: str, slot):
    """规整写法里一格的值（2026-11-15）：`text` 是名字后面那一截（「22000」「不能」「3800 公斤」「3、4、6」）。
    读不出回 None。数：第一个数，后面跟着「吨」而这一格是公斤的乘 1000；跟着「米」（不是「毫米」）的不认（换算了闸门对不上）。"""
    body = _norm(text).strip().strip("：:").strip().rstrip("。；;，,").strip()
    kind = getattr(slot, "kind", "number")
    if kind == "flag":
        low = body.lower()
        if low in _NO_WORDS:
            return False
        if not low or low in _YES_WORDS:
            return True
        return None
    if body.startswith(("不限", "无限制", "不限制")):
        return "不限"
    if kind == "list":
        nums = re.findall(NUM, body)
        return [_num(x) for x in nums] if nums else None
    m = re.match(rf"({NUM})\s*(.*)$", body)
    if not m:
        return None
    unit = m.group(2).strip()
    if unit.startswith(("吨", "t", "T")) and getattr(slot, "unit", "") == "kg":
        return _weight_kg(m.group(1), "吨")
    if unit.startswith("米") or unit.lower() == "m":
        return None
    return _num(m.group(1))


def _match_label(clause: str, slots):
    """这一句以哪一格的名字开头：回 (那一格, 名字后面那一截)；都不是回 None。长的名字先认。"""
    flat_clause = _flat(clause)
    for slot in sorted(slots, key=lambda s: -len(_flat(getattr(s, "label", "") or ""))):
        label = getattr(slot, "label", "") or ""
        flat = _flat(label)
        if not flat or not flat_clause.startswith(flat):
            continue
        # 名字后面那一截按原句切：数一数去掉空格之后名字占了几个字
        text = _norm(clause).lstrip(" -*•·")
        seen = 0
        cut = 0
        for i, ch in enumerate(text):
            if ch != " ":
                seen += 1
            if seen == len(flat):
                cut = i + 1
                break
        return slot, text[cut:]
    return None


def _not_size(clause: str) -> bool:
    return bool(_NOT_SIZE.search(clause))


def _size_pair(m) -> tuple | None:
    """一对像玻璃尺寸的数（都 ≥ 50 毫米），否则 None。"""
    if m is None:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if a < _MIN_SIZE_MM or b < _MIN_SIZE_MM:
        return None
    return _num(m.group(1)), _num(m.group(2))


def _quote(line: str, clause: str, limit: int = 150) -> str:
    """引文取整行（≤ limit 字），放不下就取那一句。"""
    line = line.strip()
    return line if len(line) <= limit else clause.strip()[:limit]


def parse(knowledge: str, slot_paths, *, slots=None) -> Parsed:
    """`slot_paths`：参数表里有的路径（`process_review.catalog`），没有的格不填。`slots`：参数表本身（带名字与类型），
    给了就认「名字：值」的规整写法（2026-11-15）。"""
    paths = set(slot_paths or ())
    out = Parsed()
    by_device: dict[str, list] = {}
    fixed: list = []
    for slot in slots or ():
        if slot.path not in paths:
            continue
        parts = slot.path.split(".")
        if parts[0] == "equipment" and len(parts) == 4:
            by_device.setdefault(parts[1], []).append(slot)
        elif parts[0] != "equipment":
            fixed.append(slot)
    text = _norm(knowledge)
    both_edges = _BOTH_EDGES.search(text)
    by_temper = _BY_TEMPER.search(text)

    def put(path: str, value, quote: str) -> None:
        if path in paths and path not in out.values:
            out.values[path] = value
            out.quotes[path] = quote

    def param(eq: str, key: str, value, quote: str) -> None:
        put(f"equipment.{eq}.params.{key}", value, quote)

    seen_devices: set[str] = set()
    originals = str(knowledge or "").splitlines()
    normed = text.splitlines()
    if len(originals) != len(normed):          # NFKC 不该改行数；万一改了，引文退回归一后的那一行
        originals = normed
    for raw_line, orig_line in zip(normed, originals):
        line = raw_line.strip()
        if not line:
            continue
        orig = orig_line.strip() or line
        lm_fixed = _LABEL_LINE.match(line)
        if lm_fixed and fixed:
            hit = _match_label(lm_fixed.group("name"), fixed)
            if hit is not None and not _flat(hit[1]):
                value = label_value(lm_fixed.group("body"), hit[0])
                if value is not None:
                    put(hit[0].path, value, _quote(orig, line))
        m = _HANDLING_WEIGHT.search(line)
        if m and not _LINE.match(line):
            put("handling.max_weight_kg", _weight_kg(m.group(1), m.group(2)), _quote(orig, m.group(0)))
        # 「厂里没有：水刀、数码打印…」
        for m in _NONE_LIST.finditer(line):
            for part in re.split(r"[、,，/ ]+", m.group("names")):
                part = re.sub(r"[（(].*?[)）]", "", part).strip()
                dev = device_of(part) if part else None
                if dev:
                    put(f"equipment.{dev}.present", False, _quote(orig, m.group(0)))
        if "没有自有镀膜线" in line or "没有镀膜线" in line or "无镀膜线" in line:
            put("coating.own_line", False, _quote(orig, "没有自有镀膜线"))
        if ("先钢化后镀膜" in line or "先钢后镀" in line) and "外协" in line:
            put("coating.temper_after_coat_outsource", True, _quote(orig, "先钢化后镀膜"))
        for path, rx in _LIST_HEAD.items():
            m = rx.search(line)
            if m:
                nums = [_num(x) for x in re.findall(NUM, m.group(1))]
                if nums:
                    put(path, nums, _quote(orig, m.group(0)))
        m = _MAX_STACK.search(line)
        if m:
            put("interlayer.max_stack", _num(m.group(1)), _quote(orig, m.group(0)))
        m = _SPACER_MAX.search(line)
        if m:
            put("insulating.spacer_max_mm", _num(m.group(1)), _quote(orig, m.group(0)))
        m = _LINE.match(line)
        if not m:
            continue
        head = m.group("name").strip()
        dev = device_of(head)
        if not dev or head.startswith(("厂里没有", "没有")):
            continue
        seen_devices.add(dev)
        body = m.group("body")
        q = _quote(orig, body)
        put(f"equipment.{dev}.present", True, q)
        has_long = has_short = False
        for clause in _clauses(body):
            cq = _quote(orig, clause)
            hit = _match_label(clause, by_device.get(dev, ()))
            if hit is not None:
                value = label_value(hit[1], hit[0])
                if value is not None:
                    put(hit[0].path, value, cq)
                    continue
            wm = _WEIGHT.search(clause)
            if wm:
                param(dev, "max_weight_kg", _weight_kg(wm.group(1), wm.group(2)), cq)
                continue
            if _not_size(clause):
                continue
            if dev == "laminating" and "高压釜" in clause:
                pair = _size_pair(_CROSS.search(clause))
                if pair:
                    param(dev, "autoclave_long", max(pair), cq)
                    param(dev, "autoclave_short", min(pair), cq)
                continue
            cm = _CONFIRM_OVER.search(clause)
            if cm:
                head = _norm(clause)[:cm.start()]
                wide = "宽" in head or "短边" in head
                param(dev, "confirm_short" if wide else "confirm_long", _num(cm.group(1)), cq)
            if "厚度" in clause or "总厚" in clause:
                if ("总厚" in clause) and dev in _TOTAL_KEYS:
                    if "不限" in clause:
                        param(dev, _TOTAL_KEYS[dev], "不限", cq)
                    else:
                        tm = _TOTAL_MAX.search(clause)
                        if tm:
                            param(dev, _TOTAL_KEYS[dev], _num(tm.group(1)), cq)
                    continue
                rm = _RANGE.search(clause)
                skip = any(w in clause for w in ("胶片", "PVB", "SGP", "中空层", "单张"))
                if rm and dev in _THICKNESS_DEVICES and not skip:
                    param(dev, "thickness_min", _num(rm.group(1)), cq)
                    param(dev, "thickness_max", _num(rm.group(2)), cq)
                continue
            if "半径" in clause:
                rm = _RANGE.search(clause.split("半径", 1)[1])
                if rm:
                    param(dev, "radius_min", _num(rm.group(1)), cq)
                    param(dev, "radius_max", _num(rm.group(2)), cq)
                continue
            if "孔径" in clause:
                km = re.search(rf"最小孔径\s*({NUM})", clause)
                if km:
                    param(dev, "hole_min", _num(km.group(1)), cq)
                continue
            if "拱高" in clause or "间距" in clause:
                continue
            if "片数不限" in clause:
                param(dev, "max_plies", "不限", cq)
            lm = _size_pair(re.search(rf"长\s*(?:边)?\s*{_RANGE.pattern}", clause))
            if lm:
                param(dev, "min_long", lm[0], cq)
                param(dev, "max_long", lm[1], cq)
                has_long = True
            lm2 = re.search(rf"长\s*(?:边)?\s*(?:不超过|不大于|最大)\s*({NUM})", clause)
            if lm2:
                param(dev, "max_long", _num(lm2.group(1)), cq)
                has_long = True
            sm = _size_pair(re.search(rf"宽\s*(?:边)?\s*{_RANGE.pattern}", clause))
            if sm:
                param(dev, "min_short", sm[0], cq)
                param(dev, "max_short", sm[1], cq)
                has_short = True
            sm2 = re.search(rf"宽\s*(?:边)?\s*(?:不超过|不大于|最大)\s*({NUM})", clause)
            if sm2:
                param(dev, "max_short", _num(sm2.group(1)), cq)
                has_short = True
            if not (lm or lm2 or sm or sm2):
                cm = _size_pair(_CROSS.search(clause))
                rm = _size_pair(_RANGE.search(clause))
                if cm:
                    param(dev, "max_long", max(cm), cq)
                    param(dev, "max_short", min(cm), cq)
                    has_long = has_short = True
                elif rm and not has_long:
                    lo, hi = rm
                    param(dev, "min_long", lo, cq)
                    param(dev, "max_long", hi, cq)
                    has_long = True
                    if both_edges:
                        param(dev, "min_short", lo, cq)
                    if by_temper and dev not in ("temper_flat", "cutting", "edging") and not has_short:
                        param(dev, "max_short", "不限", _quote(by_temper.group(0), by_temper.group(0)))
            for words, w_dev, key in _FLAG_WORDS:
                if w_dev != dev:
                    continue
                got = _flag_value(clause, words)
                if got is not None:
                    param(dev, key, got, cq)
        lo_path = f"equipment.{dev}.params.min_long"
        if both_edges and lo_path in out.values and f"equipment.{dev}.params.min_short" not in out.values:
            # 引文用最小长边那一句（数在里面）；约定那一句本身没有数，过不了 gate
            param(dev, "min_short", out.values[lo_path], out.quotes[lo_path])
    return out


def _group_words(group: str) -> tuple[str, ...]:
    return tuple(_norm(w).replace(" ", "") for w in tuple(ALIASES.get(group, ())) + tuple(GROUP_WORDS.get(group, ())))


def mentioned(knowledge: str, group: str) -> bool:
    """资料里有没有哪一行提到这一组（设备别名 / 这一类的词）。没提到的组不用问模型——`context_lines` 恒带着页上的
    约定与「厂里没有」那一行，不能拿它空不空判。"""
    words = _group_words(group)
    if not words:
        return False
    for line in _norm(knowledge).splitlines():
        flat = line.strip().replace(" ", "")
        if flat and any(w in flat for w in words):
            return True
    return False


def context_lines(knowledge: str, group: str, *, limit: int = 2500) -> str:
    """复核某一组时给模型看的几句：提到这台设备（或这一类）的行 + 页上的两条约定 + 「厂里没有」那一行。"""
    text = _norm(knowledge)
    words = _group_words(group)
    keep: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        flat = s.replace(" ", "")
        if any(w in flat for w in words) or _BOTH_EDGES.search(s) \
                or _BY_TEMPER.search(s) or _NONE_LIST.search(s):
            keep.append(s)
    body = "\n".join(keep)
    return body[:limit] if len(body) > limit else body
