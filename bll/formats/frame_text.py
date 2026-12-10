# -*- coding: utf-8 -*-
"""原文（聊天、料单、临时信息……）里关于粘附框（副框）的话：按米的价、粘哪几条边；外加按图纸上画的边给每一片定粘法（2026-11-03）。

用户：「现在对于粘附框的识别依旧很差，应当所有格式的聊天记录里面如果提到了粘附框和价格时就应该自动计算。」
当天那一单（山东友玻 · 井字峪S8）转出来的合同只有「粘附框 | 45元/米」，米数、金额、合计全空，确认窗里问米数。三处病根：
- **价没认出来**：聊天截图上是「友玻粘附框你还没给他报价」「四十五一米」两条消息——中文数字、价在下一条消息里。原先只认
  同一行里「副框45元/米」这种阿拉伯数字，这一回全靠模型自己读到；模型漏了这一行就一个字都没有。
- **粘哪几条边**：聊天、料单一个字没写，画在图纸 BL-Z101 上（上下两条宽，`bll/dwg/frame_strips.py`），程序原先只认字。
- 「四周」「双宽」那几个词之外的说法（「上下两边」「两条长边」「一宽一高」……）一概不认。

**认价**（`frame_price`，确定性，铁律 1）：提到副框 / 附框 / 粘附框的那一行里按米报的价（「45元/米」「四十五一米」「45块钱一米」
「每米45元」「45/m」「每延米四十五」），没有就往下看紧跟着的几行（聊天里价是另一条消息）——那几行提到磨边、打胶、铝条、孔、
运费这些别的按米收的东西就停；问「多少钱一米」的，下面那一条只有一个数也算价。几个说法给出几个不一样的价：不挑，当没认出。
「四十一米」这种（四十一米还是四十一米一米？）说不清，不认；「一米四五」是一米四五长，不是价。

**认边**（`edges_in`）：同一行（或紧跟着的、带「粘」「框」字的那一两行，问「粘几边」的下一条短回答）里的说法，
`price_fill.FRAME_EDGES` / `FRAME_LONG_SHORT` 的键；「精磨四边」这种磨边的说法不算。图纸上的字照旧不算（2026-10-27 比对组组8）。

**按图纸给每一片定粘法**（`drawing_edges`）：料单那一行写着这一片见哪张图（「粘附框见图BL-Z101」「副框粘接加工图三」）就照那张图上
画的边；对不上行的，料单 / 聊天里提副框的那几行点名的图都画得一样也照它；一张都没点名、图纸上写着副框的图又都画得一样也照它。
**有一片定不了就整单不算**（回 None，交给确认窗问人——2026-11-03 用户没选「按周长算」，照旧问）。只用写着副框、或者被提副框的那一行
点了名的图（一份普通的玻璃加工图里画的间隔条不当粘框）。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from bll.dwg.frame_strips import FRAME_WORD_RE, norm_label
from bll.formats import price_fill
from bll.formats.glass_no_marks import base_of as _no_base

#: 副框行的名字：原文怎么叫就怎么叫（「付框」是错字，写成「副框」）
_NAME_RE = re.compile(r"粘?(?:附框|副框|付框)")

_CN = "零〇一二两三四五六七八九十百千"
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_YUAN = r"(?:元|块钱|块)"
_PER_M = r"(?:延长米|延米|米|[mM](?![mM²2]))"
#: 「45元/米」「四十五一米」「45块钱一米」「45元每延米」「45/m」：数在前。中文数字取最短的那一截（「四十五一米」的「一」是「每」）
_PRICE_BEFORE = re.compile(rf"(?<![\d.{_CN}])(\d+(?:\.\d+)?|[{_CN}]+?)\s*({_YUAN})?\s*(/|每|一)\s*{_PER_M}")
#: 「每米45元」「每延米四十五」「一米45块」：数在后（「一米」开头的要带元 / 块——「一米四五」「1米45」是长度）
_PRICE_AFTER = re.compile(rf"(每|一)\s*{_PER_M}\s*(?:是|为|按|要|收|算|的)?\s*(?:价格|价|单价)?\s*[:：]?\s*"
                          rf"(\d+(?:\.\d+)?|[{_CN}]+)\s*({_YUAN})?")
#: 问「多少钱一米」——下面那一条只有一个数也是价
_ASK_PER_M = re.compile(rf"(?:多少|几)(?:钱|块|元)?\s*(?:一|每|/)\s*{_PER_M}|(?:一|每)\s*{_PER_M}\s*(?:多少|几)")
_BARE_NUM = re.compile(rf"^\s*(\d+(?:\.\d+)?|[{_CN}]+)\s*({_YUAN})?\s*[。.！!～~]*\s*$")
#: 别的按米收的东西：价落在提到它们的那一行就不是副框的价
_OTHER_ITEMS = re.compile(r"磨|倒角|打胶|胶条|结构胶|铝条|暖边|间隔条|[Uu]槽|压条|运费|孔|门夹|开夹|切边|包边|扣条|玻璃")
#: 几份并起来的原文里每一份的抬头、程序整理的那几段标题：不是谁说的话
_HEAD_RE = re.compile(r"^【.*】$")
#: 往下看几行（聊天里价、粘法常是下一条消息）
_WINDOW = 4

#: 粘哪几条边的说法（同一行里先找周长、再数宽与高；长边短边单算）
_PERIMETER = re.compile(r"四周|四边|四面|四条边|一圈|整圈|周圈|周长|满框|全框|满粘|全周")
_W2 = re.compile(r"双宽|两条宽|两宽|两个宽|上下两边|上下两条|上下边|上下各|上下都|宽边都")
_W1 = re.compile(r"单宽|一条宽|一边宽|一个宽边|一宽一高|只粘上边|只粘上面|只粘顶|只粘下边|只粘底|顶上一条|顶边")
_H2 = re.compile(r"双高|两条高|两高|两个高|左右两边|左右两条|左右边|左右各|左右都|高边都")
_H1 = re.compile(r"单高|一条高|一边高|一个高边|一宽一高|只粘左|只粘右")
_L2 = re.compile(r"两长边|两条长边|双长边|长边都|两个长边")
_L1 = re.compile(r"一条长边|单长边|一个长边|一长边")
_S2 = re.compile(r"两短边|两条短边|双短边|短边都|两个短边")
_S1 = re.compile(r"一条短边|单短边|一个短边|一短边")
#: 说的是磨边（「精磨四边」「四边磨」），不是粘框
_GRIND_RE = re.compile(r"磨|倒角")
#: 问粘几条边
_ASK_EDGES = re.compile(r"几边|哪几|哪边|几条边|哪条边|粘几")


def cn_int(text: str) -> int | None:
    """「四十五」「十五」「一百二」「两百」「一百零五」→ 数；「四五」（一米四五）这种连着两个数字的、认不得的字回 None。"""
    s = str(text or "").strip()
    if not s or any(ch not in _CN_DIGITS and ch not in _CN_UNITS for ch in s):
        return None
    total, cur, last_unit, prev_digit, zero = 0, None, None, False, False
    for ch in s:
        if ch in _CN_DIGITS:
            d = _CN_DIGITS[ch]
            if prev_digit and cur:
                return None
            if d == 0:
                zero = True
            cur, prev_digit = d, True
            continue
        unit = _CN_UNITS[ch]
        if last_unit is not None and unit >= last_unit:
            return None
        if cur is None:
            if unit != 10 or total:
                return None
            cur = 1
        if cur == 0:
            return None
        total += cur * unit
        cur, last_unit, prev_digit = None, unit, False
    if cur:
        if last_unit and last_unit >= 100 and not zero:
            cur *= last_unit // 10          # 「一百二」= 120
        total += cur
    return total or None


def _number(raw: str) -> float | None:
    raw = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not raw:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", raw):
        value = float(raw)
    else:
        got = cn_int(raw)
        value = float(got) if got is not None else None
    return value if value is not None and value > 0 else None


def _prices_in(text: str) -> list[float]:
    """一段话里按米报的价（不管说的是什么东西）。"""
    s = unicodedata.normalize("NFKC", str(text or ""))
    found: list[float] = []
    for m in _PRICE_BEFORE.finditer(s):
        raw, sep = m.group(1), m.group(3)
        if not raw[0].isdigit() and sep == "一" and raw.endswith("十"):
            continue                        # 「四十一米」：四十一米长还是四十一米一米，说不清
        value = _number(raw)
        if value is not None:
            found.append(value)
    for m in _PRICE_AFTER.finditer(s):
        if m.group(1) == "一" and not m.group(3):
            continue                        # 「一米45」「一米四五」：多半是长度
        value = _number(m.group(2))
        if value is not None:
            found.append(value)
    return found


def _frame_name(line: str) -> str:
    m = _NAME_RE.search(str(line or ""))
    return m.group(0).replace("付框", "副框") if m else ""


@dataclass
class FramePrice:
    value: float | None = None
    name: str = ""                          # 原文对它的叫法（「粘附框」「副框」）
    ambiguous: bool = False                 # 原文给了几个不一样的价


def frame_price(text: str) -> FramePrice:
    """原文里副框按米的价（文件头「认价」）。"""
    lines = [ln.strip() for ln in str(text or "").splitlines()]
    near: list[tuple[int, float, str]] = []           # (远近：0 = 同一行，1 = 后面几行, 价, 叫法)
    for i, line in enumerate(lines):
        if not line or not FRAME_WORD_RE.search(line):
            continue
        name = _frame_name(line)
        clauses = re.split(r"[，。；,;！!？?]", line)
        own = [c for c in clauses if FRAME_WORD_RE.search(c)]
        same = [v for c in own for v in _prices_in(c)]
        if not same and not _OTHER_ITEMS.search(line):
            same = _prices_in(line)
        near.extend((0, v, name) for v in same)
        if same:
            continue
        asked = bool(_ASK_PER_M.search(line))
        seen = 0
        for nxt in lines[i + 1:]:
            if not nxt:
                continue
            seen += 1
            if seen > _WINDOW or _HEAD_RE.match(nxt) or FRAME_WORD_RE.search(nxt) or _OTHER_ITEMS.search(nxt):
                break
            got = _prices_in(nxt)
            if not got and asked:
                m = _BARE_NUM.match(unicodedata.normalize("NFKC", nxt))
                value = _number(m.group(1)) if m else None
                got = [value] if value is not None else []
            if got:
                near.extend((1, v, name) for v in got)
                break
    if not near:
        return FramePrice()
    best = min(t for t, _v, _n in near)
    values = {round(v, 6) for t, v, _n in near if t == best}
    name = next((n for t, _v, n in near if t == best and n), "")
    if len(values) != 1:
        return FramePrice(name=name, ambiguous=True)
    return FramePrice(value=values.pop(), name=name)


def edges_in_line(line: str) -> str:
    """一行里说的粘法：`price_fill` 的键；没说回空串。磨边的「精磨四边」不算。"""
    s = unicodedata.normalize("NFKC", str(line or ""))

    def said(pat) -> bool:
        for m in pat.finditer(s):
            before, after = s[max(0, m.start() - 2):m.start()], s[m.end():m.end() + 3]
            if not _GRIND_RE.search(before) and not _GRIND_RE.search(after):
                return True
        return False

    if said(_PERIMETER):
        return "perimeter"
    n_w = 2 if said(_W2) else (1 if said(_W1) else 0)
    n_h = 2 if said(_H2) else (1 if said(_H1) else 0)
    if n_w or n_h:
        return price_fill.edges_key(n_w, n_h)
    if said(_L2):
        return "l2"
    if said(_L1):
        return "l1"
    if said(_S2):
        return "s2"
    if said(_S1):
        return "s1"
    return ""


def edges_in(lines: list[str]) -> str:
    """几行原文里说的粘法（文件头「认边」）：一种回它的键，几种不一样的回 "mixed"，没说回空串。"""
    found: set[str] = set()
    for i, line in enumerate(lines):
        if not line or not FRAME_WORD_RE.search(line):
            continue
        key = edges_in_line(line)
        if key:
            found.add(key)
            continue
        asked = bool(_ASK_EDGES.search(line))
        seen = 0
        for nxt in lines[i + 1:]:
            if not nxt:
                continue
            seen += 1
            if seen > 2 or _HEAD_RE.match(nxt) or FRAME_WORD_RE.search(nxt):
                break
            if _OTHER_ITEMS.search(nxt):
                continue
            if re.search(r"粘|框", nxt) or (asked and len(nxt) <= 12):
                key = edges_in_line(nxt)
                if key:
                    found.add(key)
                    break
    if not found:
        return ""
    return found.pop() if len(found) == 1 else "mixed"


@dataclass
class FrameHints:
    """一次转换里关于粘附框的全部线索（`hints_of`），交给 `ai_form._build`。"""

    edges: str = ""                                     # 原文的字说的粘法（键 / "mixed" / ""）
    price: FramePrice = field(default_factory=FramePrice)
    figures: list = field(default_factory=list)         # 图纸上画着粘框的图（`frame_strips.FrameFigure`）
    lines: list[str] = field(default_factory=list)      # 不是图纸的那几份原文，逐行


#: 几份并起来的原文里每一份的抬头（`content.read_contents` / `drawing_brief.prepare_mixed`）：「【第 2 份 / 共 5 份：图.dwg】」
_PART_HEAD_RE = re.compile(r"^【第\s*\d+\s*份\s*/\s*共\s*\d+\s*份：(.+)】$")


def plain_lines(content) -> list[str]:
    """不是图纸的那几份原文，逐行（图纸那一份、程序整理的图纸清单、图纸那一层整理出的「图纸信息」整段都不要；
    2026-10-27 比对组组8：图纸汇总里别的图写着「双宽粘副框」，按整份图纸的字认就成了这一单的粘法）。表格逐行接在后面。"""
    out = plain_text_lines(content)
    for rows in plain_grids(content):
        for row in rows:
            cells = [str(c or "").strip() for c in row]
            if any(cells):
                out.append(" | ".join(cells))
    return out


def plain_grids(content) -> list[list[list]]:
    """不是图纸的那几份里程序读出来的表（Excel、文字版 PDF 划出来的表），一张一张。"""
    from bll.formats.drawing_brief import split_parts

    drawings, _others = split_parts(content)
    drawing_ids = {id(d) for d in drawings}
    out = []
    for part in (list(getattr(content, "parts", None) or []) or [content]):
        if id(part) in drawing_ids:
            continue
        for entry in (getattr(part, "grids", None) or []):
            rows = entry[1] if isinstance(entry, (list, tuple)) and len(entry) == 2 else entry
            if isinstance(rows, list):
                out.append([list(r) for r in rows if isinstance(r, (list, tuple))])
    return out


def plain_text_lines(content) -> list[str]:
    """`plain_lines` 的正文那一半（不接表格）。"""
    from pathlib import Path

    from bll.formats.drawing_brief import BRIEF_TITLE, split_parts

    drawings, _others = split_parts(content)
    drawing_lines = {ln.strip() for d in drawings for ln in str(getattr(d, "text", "") or "").splitlines() if ln.strip()}
    names = {Path(str(getattr(d, "path", "") or "")).name for d in drawings if getattr(d, "path", "")}
    out: list[str] = []
    in_drawing = False
    for line in str(getattr(content, "text", "") or "").splitlines():
        s = line.strip()
        head = _PART_HEAD_RE.match(s)
        if head:
            name = head.group(1).strip()
            in_drawing = name in names or name.lower().endswith((".dwg", ".dxf"))
            out.append(s)
            continue
        if s.startswith("【图纸上由程序整理的清单") or s.startswith(BRIEF_TITLE):
            in_drawing = True
            continue
        if s.startswith("【图纸信息到此为止】"):
            in_drawing = False
            continue
        if in_drawing or (s and s in drawing_lines):
            continue
        out.append(s)
    return out


def hints_of(content) -> FrameHints:
    lines = plain_lines(content)
    figures, seen = [], set()
    for part in [content] + list(getattr(content, "parts", None) or []):
        fs = getattr(part, "frame_strips", None)
        if fs is None or id(fs) in seen:
            continue
        seen.add(id(fs))
        figures.extend(getattr(fs, "figures", None) or [])
    return FrameHints(edges=edges_in(lines), price=frame_price("\n".join(lines)), figures=figures, lines=lines)


# ── 按图纸给每一片定粘法 ─────────────────────────────────────────────────────

def _has_label(norm_line: str, label: str) -> bool:
    """`label` 作为一个完整的名字出现在这一行里（「BL-Z10」不算「BL-Z101」里出现过，「图三」不算「图十三」）。"""
    start = 0
    while True:
        k = norm_line.find(label, start)
        if k < 0:
            return False
        before = norm_line[k - 1] if k else ""
        after = norm_line[k + len(label)] if k + len(label) < len(norm_line) else ""
        ok_before = not (label[0].isalnum() and label[0].isascii() and before and (before.isalnum() and before.isascii() or before in "-_"))
        ok_after = not after or not (after.isascii() and after.isalnum() or after in "零一二两三四五六七八九十")
        if ok_before and ok_after:
            return True
        start = k + 1


def glass_base(no: str) -> str:
    """编号一格里的编号本身（「S8-19-B01/粘附框」「S8-19-B01；粘附框」→「S8-19-B01」，判据在 `glass_no_marks`）。"""
    return _no_base(str(no or ""))


def drawing_edges(pieces: list[dict], hints: FrameHints) -> tuple[dict[int, str] | None, list[str]]:
    """每一片按图纸上画的边定的粘法 {第几片: 键}，外加用到的那几张图（「BL-Z101：两条宽」）。有一片定不了回 (None, [])。"""
    figs = [f for f in (hints.figures or []) if getattr(f, "clear", False)
            and price_fill.edges_key(getattr(f, "n_w", 0), getattr(f, "n_h", 0))]
    if not figs or not pieces:
        return None, []
    key_of = {id(f): price_fill.edges_key(f.n_w, f.n_h) for f in figs}

    def named_in(norm_line: str) -> list:
        return [f for f in figs if any(lab and _has_label(norm_line, lab) for lab in f.labels)]

    norm_lines = [norm_label(ln) for ln in hints.lines if ln]
    frame_lines = [norm_label(ln) for ln in hints.lines if ln and FRAME_WORD_RE.search(ln)]
    pointed = {id(f): f for ln in frame_lines for f in named_in(ln)}
    related = {id(f) for f in figs if getattr(f, "named", False)} | set(pointed)
    per: dict[int, str] = {}
    used: dict[int, object] = {}
    for i, it in enumerate(pieces):
        base = norm_label(glass_base(it.get("glass_no")))
        if not base:
            continue
        found = [f for f in figs if base in f.labels]
        for ln in norm_lines:
            if _has_label(ln, base):
                found.extend(named_in(ln))
        found = [f for f in found if id(f) in related]
        keys = {key_of[id(f)] for f in found}
        if len(keys) == 1:
            per[i] = keys.pop()
            used.update((id(f), f) for f in found)
    rest = [i for i in range(len(pieces)) if i not in per]
    if rest:
        pool = list(pointed.values()) or [f for f in figs if getattr(f, "named", False)]
        keys = {key_of[id(f)] for f in pool}
        if len(keys) != 1:
            return None, []
        key = keys.pop()
        for i in rest:
            per[i] = key
        used.update((id(f), f) for f in pool)
    said = [f"{f.name or '图'}：{price_fill.FRAME_EDGES_ZH.get(key_of[id(f)], '')}" for f in used.values()]
    return per, list(dict.fromkeys(said))
