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
)
_NEGATIONS = ("不能", "不可", "不做", "没有", "无法", "不")


#: 复核时按组问（一台设备一组；原片 / 胶片 / 中空层 / 镀膜各一组），顺序 = 参数表骨架里的顺序
FIXED_GROUPS = ("raw_glass", "interlayer", "insulating", "coating")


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


def parse(knowledge: str, slot_paths) -> Parsed:
    """`slot_paths`：参数表里有的路径（`process_review.catalog`），没有的格不填。"""
    paths = set(slot_paths or ())
    out = Parsed()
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
            if _not_size(clause):
                continue
            if dev == "laminating" and "高压釜" in clause:
                pair = _size_pair(_CROSS.search(clause))
                if pair:
                    param(dev, "autoclave_long", max(pair), cq)
                continue
            if dev == "temper_flat":
                cm = _CONFIRM_OVER.search(clause)
                if cm:
                    param(dev, "confirm_long", _num(cm.group(1)), cq)
            if "厚度" in clause:
                rm = _RANGE.search(clause)
                if rm and dev == "cutting":
                    param(dev, "thickness_min", _num(rm.group(1)), cq)
                    param(dev, "thickness_max", _num(rm.group(2)), cq)
                continue
            if "半径" in clause:
                rm = _RANGE.search(clause.split("半径", 1)[1])
                if rm:
                    param(dev, "radius_min", _num(rm.group(1)), cq)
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
