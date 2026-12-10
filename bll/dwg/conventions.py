"""「这张图的约定」：程序认不出一张图纸时，照这家绘图室的写法读（2026-11-28，读图回归网第四步）。

由来
----
用户 2026-11-28：「为什么每次出现新的 dwg 都很有可能读不出来」→ 普查、拍板四步：回归网 → 编号判据收成一份 → 按结构认 →
**认不出时让模型读「这张图的约定」、程序照约定读并按公司记住**。前三步之后图纸组 35 张都对上了，可下一家绘图室还会有新写法：
属性 tag 叫 `PANEL` / `W` / `H`，编号写成「幕1」，一条字写成「W1200*H800」。词表、正则一家一家地加是第一到三步的路；
这一步换个办法——**模型只读程序摆给它的普查**（`bll/dwg/census.py`），答「哪一组块属性、哪一种字写着编号与尺寸」；
**数一个都不让模型给**：宽高数量由程序照约定从图上读，约定本身也由程序逐条核过才用（铁律 1）。

三种约定（`KINDS`，存进规则的参数只有下面这几格，**正则不存**——每次照例子现推，库里一行字指挥不了程序跑什么正则）：
- `block`「块属性的读法」：同一组属性名的块引用，一个是一片玻璃；`roles` 写哪个 tag 是玻璃编号、宽、高、数量、配置、加工图号、备注
  （`ROLES`）。核：tag 都在那一组里；编号那一格八成以上的块填了、不是纯数字、不像加工图号规范号、带数字；宽高八成以上是
  100～20000 之间的数；数量是 1～9999 的整数。块里画着矩形时宽高照矩形的方向摆（属性写反了照矩形，并说一句）。
- `number`「编号的样子」：`examples` 是图上真有的几条编号，程序照它们推出样子（一串数字几位、字母与汉字照写），
  只在有上下文的地方多认（落在玻璃轮廓里、写在编号属性里，`glass_no.extra_numbers`）；推出来的样子盖住图上六成以上的字
  就是太宽、只对得上一条字就是没根据，都不用；例子本来就认得的不用（毛病不在这儿）；**答的例子里有一条是小图自己的图号，整条不用**
  （模型认错了这张图，别的例子也不信）。
- `line`「一条字写着一片」：`template` 用〈编号〉〈宽〉〈高〉〈数量〉〈配置〉几个空位写出这条字的样子、`example` 是图上真有的
  一条；程序照样子编出正则、核例子正好对上，再拿它读图上每一条字。宽高数量照样核范围，编号照样核。

什么时候用（`blank`）：程序**一片玻璃都没读出来**的图——玻璃清单空、没有加工详图、孔与门夹那一路没有带编号的轮廓
（切出了小图的也算）。读出了一点的不碰（那是哪儿漏了，归前三步那种改法）。小图自己的图号 / 图名哪儿都不当玻璃编号。
- **记下的约定**（`remembered`：「AI 规矩」里已确认的「读图纸」那一类）每一张这样的图都先照着读一遍，零模型——
  收件箱、核对框、提取文字，凡是读图的地方都受益。
- **问模型**只在人自己点的读图里（整理页「图纸清单」、整理页 / 明言AI 读图纸那几条，`learn`）：问了、核过、读出了玻璃，
  这几条约定交进「AI 规矩」（公司共享、程序执行的规则，类型 `drawing_convention`）——有「审核确认」的人交了当场生效，
  没有的停在待确认，等人在「AI 规矩」的「读图纸」那一类里确认。**人关掉、驳回过的那一条，这一次也不用、不再交。**
  交上去的规则正文由程序照参数写（`render`），说的是这张图的写法（数据），不说 AI 怎么干的活（2026-10-15）。

读出来的玻璃恒要人核（同 2026-09-14「CAD 里读出的数恒 needs_review」）：`method = "convention"`，`size_from` 写宽高取自哪儿。
参数在 `config/dwg.yaml` 的 `conventions` 段，代码层 `DEFAULTS` 同值。零 Qt；只有 `learn` 读库、问模型。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field

from bll.dwg.census import Census, norm
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

#: 规则中心里的类型码、「AI 规矩」页签「用在哪」那一类的键与名字（同 `bll/naming.py` 的做法）
TYPE_CODE = "drawing_convention"
FILTER_KEY = "drawing_read"
CATEGORY_ZH = "读图纸"

KINDS = {"block": "块属性的读法", "number": "编号的样子", "line": "一条字写着一片"}
ROLES = {"glass_no": "玻璃编号", "width": "宽", "height": "高", "qty": "数量", "config": "配置",
         "drawing_no": "加工图号", "note": "备注"}
#: 一条字的样子里认得的几个空位 → 角色
SLOTS = {"编号": "glass_no", "宽": "width", "高": "height", "数量": "qty", "配置": "config"}

#: 代码层缺省（与 config/dwg.yaml 的 conventions 段同值；用例钉着）
DEFAULTS: dict = {
    # 关掉 = 认不出的图照旧认不出（记下的约定也不用）
    "enabled": True,
    # 问哪个模型：留空 = 强模型（ai_routing.yaml 的 heavy_model，再空 = llm.yaml 的 text 段）
    "model": "",
    # 宽高的范围（mm）、数量的上限
    "min_size": 100.0,
    "max_size": 20000.0,
    "max_qty": 9999,
    # 一格「八成以上」那个比例
    "share_ok": 0.8,
    # 推出来的编号样子盖住图上这么多的字就是太宽
    "too_general": 0.6,
    # 一种编号样子里一串数字最多几位、一条编号最多几个字
    "max_digits": 6,
    "max_no_chars": 24,
}


def load_params(overrides: dict | None = None) -> dict:
    from bll.dwg.geom import dwg_params

    return dwg_params("conventions", DEFAULTS, overrides)


# ---------------------------------------------------------------- 规则那一边：参数、正文

def is_convention_rule(page) -> bool:
    """这一条是不是「读图纸」那一类（程序执行的规则、类型 `drawing_convention`）。"""
    extra = getattr(page, "extra", None) or {}
    return (str(getattr(page, "kind", "") or "") == "rule" and str(extra.get("enforce") or "") == "program"
            and str(extra.get("type_code") or "") == TYPE_CODE)


def _short(s, n: int = 40) -> bool:
    return isinstance(s, str) and 0 < len(s.strip()) <= n and "\n" not in s


def validate_params(params: dict) -> list[str]:
    """存进规则之前的校验（不看图纸，只看参数长得对不对）。空列表 = 合法。"""
    p = params if isinstance(params, dict) else {}
    kind = str(p.get("kind") or "")
    if kind not in KINDS:
        return ["读法只能是：" + "、".join(KINDS.values())]
    if kind == "block":
        tags = p.get("tags")
        roles = p.get("roles")
        if not isinstance(tags, list) or not tags or not all(_short(t, 30) for t in tags) or len(tags) > 40:
            return ["块的属性名要有（每个最多 30 个字，最多 40 个）"]
        if not isinstance(roles, dict) or not str(roles.get("glass_no") or "").strip():
            return ["要写明哪个属性是玻璃编号"]
        bad = [r for r in roles if r not in ROLES]
        if bad:
            return ["属性只能对到：" + "、".join(ROLES.values())]
        used = [str(v) for v in roles.values() if str(v or "").strip()]
        if any(t not in tags for t in used):
            return ["对到的属性不在这一组属性名里"]
        if len(set(used)) != len(used):
            return ["一个属性只能对到一样"]
        return []
    if kind == "number":
        ex = p.get("examples")
        if not isinstance(ex, list) or not ex or len(ex) > 12 or not all(_short(e, 24) for e in ex):
            return ["编号的例子要有（每条最多 24 个字，最多 12 条）"]
        if not number_patterns(ex):
            return ["从这几条例子推不出编号的样子（要带数字、不能是纯数字）"]
        return []
    tpl = str(p.get("template") or "")
    ex = str(p.get("example") or "")
    if not _short(tpl, 80) or not _short(ex, 120):
        return ["一条字的样子与例子都要有（样子最多 80 个字）"]
    rx, why = line_regex(tpl)
    if rx is None:
        return [why]
    if not rx.fullmatch(norm(ex)):
        return ["例子和样子对不上"]
    return []


def render(params: dict) -> tuple[str, str]:
    """按参数写出（标题, 正文）——「AI 规矩」里人看到的就是这一句（程序执行的规则不进提示词）。"""
    p = params or {}
    kind = str(p.get("kind") or "")
    if kind == "block":
        tags = [str(t) for t in p.get("tags") or []]
        roles = {k: str(v) for k, v in (p.get("roles") or {}).items() if str(v or "").strip()}
        shown = "、".join(tags[:6]) + ("…" if len(tags) > 6 else "")
        said = "，".join(f"{ROLES[r]}取「{roles[r]}」" for r in ROLES if r in roles)
        body = (f"图纸上带「{'、'.join(tags)}」这几个属性的块引用，一个是一片玻璃：{said}。"
                "同一个编号画了几处按几片算（写了数量属性的照数量）；没写宽高的照块里画的矩形量。")
        return f"图纸上带「{shown}」属性的块：一个块是一片玻璃", body
    if kind == "number":
        ex = [str(e) for e in p.get("examples") or []]
        shapes = "、".join(_shape_zh(pat) for pat in number_patterns(ex))
        return (f"图纸上的玻璃编号写成「{ex[0]}」这种样子",
                f"落在玻璃轮廓里、写在编号属性里的「{'」「'.join(ex[:4])}」这种字当玻璃编号认（样子：{shapes}）。")
    tpl = str(p.get("template") or "")
    ex = str(p.get("example") or "")
    return (f"图纸上一条字写着一片玻璃：「{tpl}」",
            f"图纸上写成「{tpl}」的一条字是一片玻璃（例：{ex}）。同一个编号写了几处按几片算（写了数量的照数量）。")


def summary(params: dict) -> str:
    p = params or {}
    kind = str(p.get("kind") or "")
    if kind == "block":
        roles = p.get("roles") or {}
        return "块属性 " + "、".join(f"{ROLES[r]}={roles[r]}" for r in ROLES if str(roles.get(r) or "").strip())
    if kind == "number":
        return "编号写成 " + "、".join(str(e) for e in (p.get("examples") or [])[:3])
    return "一条字 " + str(p.get("template") or "")


def slug_of(params: dict) -> str:
    """一条约定的身份：同一个读法只记一条（交规则之前按它查重）。"""
    p = params or {}
    kind = str(p.get("kind") or "")
    if kind == "block":
        sig = ["block", sorted(str(t) for t in p.get("tags") or []),
               sorted((str(k), str(v)) for k, v in (p.get("roles") or {}).items() if str(v or "").strip())]
    elif kind == "number":
        sig = ["number", sorted(number_patterns([str(e) for e in p.get("examples") or []]))]
    else:
        sig = ["line", norm(str(p.get("template") or ""))]
    digest = hashlib.sha1(json.dumps(sig, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:10]
    return f"dwg-read-{kind}-{digest}"


# ---------------------------------------------------------------- 编号的样子：照例子推

_TOKEN = re.compile(r"\d+|[A-Za-z]+|[\u4e00-\u9fff]+|\s+|.", re.S)


def _tokens(s: str) -> list[tuple[str, str]]:
    out = []
    for m in _TOKEN.finditer(s):
        t = m.group(0)
        if t.isdigit():
            out.append(("d", t))
        elif t.isascii() and t.isalpha():
            out.append(("a", t))
        elif re.fullmatch(r"[\u4e00-\u9fff]+", t):
            out.append(("c", t))
        elif t.isspace():
            out.append(("s", " "))
        else:
            out.append(("o", t))
    return out


def _skeleton(tokens) -> tuple:
    return tuple(k if k in ("d", "a", "c", "s") else ("o", v) for k, v in tokens)


def number_patterns(examples, *, max_digits: int | None = None) -> list[str]:
    """照几条编号的例子推出样子（正则字符串，整条对上才算）。纯数字、不带数字的例子不算；推不出回空表。

    同一个骨架（数字 / 字母 / 汉字 / 符号的先后）的例子并成一条：一串数字写成「几位到几位（多放一位）」，
    字母、汉字几条都一样就照写、不一样写成「几个字母 / 汉字」，符号照写，空格可有可无。
    **紧跟在数字后面的那一串字母一律写成「几个字母」**（编号末尾的 A / B：例子里只见过「门玻7A」，图上还有「门玻7B」，
    2026-11-28 真模型量的时候 10 片漏了 2 片）；开头那一串照写（那是这一家编号的字头）。"""
    md = int(max_digits or DEFAULTS["max_digits"])
    groups: dict[tuple, list[list[tuple[str, str]]]] = defaultdict(list)
    for e in examples or []:
        s = norm(e)
        if not s or s.isdigit() or not re.search(r"\d", s) or len(s) > DEFAULTS["max_no_chars"]:
            continue
        toks = _tokens(s)
        if not any(k in ("a", "c", "o") for k, _v in toks):
            continue
        groups[_skeleton(toks)].append(toks)
    out: list[str] = []
    for skel, members in groups.items():
        parts = []
        for i, kind in enumerate(skel):
            vals = [m[i][1] for m in members]
            if kind == "d":
                lo = min(len(v) for v in vals)
                hi = min(md, max(len(v) for v in vals) + 1)
                if lo > md:
                    parts = []
                    break
                parts.append(rf"\d{{{lo},{max(lo, hi)}}}")
            elif kind == "a":
                after_digits = i > 0 and skel[i - 1] == "d"
                if len({v.upper() for v in vals}) == 1 and not after_digits:
                    parts.append("(?i:" + re.escape(vals[0]) + ")")
                else:
                    lo, hi = min(len(v) for v in vals), max(len(v) for v in vals)
                    parts.append(rf"[A-Za-z]{{{lo},{hi}}}")
            elif kind == "c":
                if len(set(vals)) == 1:
                    parts.append(re.escape(vals[0]))
                else:
                    lo, hi = min(len(v) for v in vals), max(len(v) for v in vals)
                    parts.append(rf"[\u4e00-\u9fff]{{{lo},{hi}}}")
            elif kind == "s":
                parts.append(r"\s?")
            else:
                parts.append(re.escape(kind[1]))
        if parts:
            pat = "".join(parts)
            if pat not in out:
                out.append(pat)
    return out[:4]


def _shape_zh(pat: str) -> str:
    """推出来的样子写成人话（「幕〈一到三位数〉」）。"""
    s = pat
    s = re.sub(r"\\d\{(\d+),(\d+)\}", lambda m: f"〈{m.group(1)}到{m.group(2)}位数〉" if m.group(1) != m.group(2)
               else f"〈{m.group(1)}位数〉", s)
    s = re.sub(r"\[A-Za-z\]\{(\d+),(\d+)\}", lambda m: f"〈{m.group(1)}到{m.group(2)}个字母〉", s)
    s = re.sub(r"\[\\u4e00-\\u9fff\]\{(\d+),(\d+)\}", lambda m: f"〈{m.group(1)}到{m.group(2)}个汉字〉", s)
    s = re.sub(r"\(\?i:([^)]*)\)", r"\1", s)
    s = s.replace(r"\s?", " ").replace("\\", "")
    return s


# ---------------------------------------------------------------- 一条字的样子：照空位编正则

_SLOT_RE = re.compile(r"[〈<{＜｛]\s*(编号|宽|高|数量|配置)\s*[〉>}＞｝]")
_NUM = r"\d+(?:\.\d+)?"


def line_regex(template: str) -> tuple[re.Pattern | None, str]:
    """〈编号〉〈宽〉〈高〉〈数量〉〈配置〉几个空位写成的样子 → 编好的正则（整条对上）。编不出回 (None, 为什么)。"""
    tpl = norm(template)
    slots = [m.group(1) for m in _SLOT_RE.finditer(tpl)]
    if not slots:
        return None, "样子里要有〈编号〉〈宽〉〈高〉〈数量〉这几个空位"
    if len(set(slots)) != len(slots):
        return None, "一个空位只能写一次"
    have = set(slots)
    if "编号" not in have or not ({"宽", "高"} <= have or "数量" in have):
        return None, "样子里要有〈编号〉，再有〈宽〉〈高〉或〈数量〉"
    pieces: list[str] = []
    pos = 0
    last_slot = False
    for m in _SLOT_RE.finditer(tpl):
        lit = tpl[pos:m.start()]
        if not lit and last_slot:
            return None, "两个空位挨着写，分不出哪儿是哪一个"
        if lit:
            pieces.append(_literal(lit))
        role = SLOTS[m.group(1)]
        if role in ("width", "height"):
            pieces.append(rf"(?P<{role}>{_NUM})")
        elif role == "qty":
            pieces.append(r"(?P<qty>\d{1,4})")
        elif role == "glass_no":
            pieces.append(r"(?P<glass_no>[^\s]{1,24}?)")
        else:
            pieces.append(r"(?P<config>.{1,60}?)")
        pos = m.end()
        last_slot = True
    tail = tpl[pos:]
    if tail:
        pieces.append(_literal(tail))
    if not any(not p.startswith("(?P<") for p in pieces):
        return None, "样子里除了空位还要有几个字（分隔用的那几个）"
    try:
        return re.compile("".join(pieces)), ""
    except re.error:
        return None, "样子编不成正则"


def _literal(text: str) -> str:
    out = []
    for ch in text:
        out.append(r"\s*" if ch.isspace() else re.escape(ch))
    return "".join(out)


# ---------------------------------------------------------------- 模型答的 → 核过的约定

@dataclass
class Part:
    """一条核过的约定（参数就是存进规则的那几格）。"""

    params: dict
    #: 普查里核出来的几样数（给结果句用）：这一条照着读能读出几个编号
    hits: int = 0

    @property
    def kind(self) -> str:
        return str(self.params.get("kind") or "")


@dataclass
class Checked:
    parts: list[Part] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)      # 没收的，各一句（只进日志）
    none_said: str = ""


def _num(v) -> float | None:
    try:
        x = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return x if x == x and x not in (float("inf"), float("-inf")) else None


def _in_range(v, lo: float, hi: float) -> bool:
    x = _num(v)
    return x is not None and lo <= x <= hi


def _count_ok(v, mq: int) -> bool:
    x = _num(v)
    return x is not None and x == int(x) and 1 <= x <= mq


def _share(pairs: list[tuple[str, int]], ok) -> float:
    total = sum(n for _v, n in pairs)
    if not total:
        return 0.0
    return sum(n for v, n in pairs if ok(v)) / total


def _rules():
    from bll.dwg import glass_no

    return glass_no.Rules()


def _looks_no(s: str, rules, p: dict, sheet_names=()) -> bool:
    """像一条玻璃编号：不空、不是纯数字、带数字、不太长、不像加工图号规范号半径，也不是这张图上哪一张小图的图号 / 图名
    （2026-11-28 真模型量的：组框图上五张小图的图号 BL-Z101… 被答成了玻璃编号）。"""
    s = norm(s)
    return (bool(s) and not s.isdigit() and bool(re.search(r"\d", s)) and len(s) <= int(p["max_no_chars"])
            and not rules.not_glass(s) and s not in sheet_names)


def check(obj, census: Census, params: dict | None = None) -> Checked:
    """模型答的 JSON → 程序核过的约定。每一样都对着普查核（例子要是图上真有的字、tag 要在那一组里、数要在范围里），
    核不过的不收、只记一句。永不抛。"""
    p = load_params(params)
    out = Checked()
    if not isinstance(obj, dict):
        out.dropped.append("答的不是那份 JSON")
        return out
    out.none_said = str(obj.get("none") or "").strip()[:80]
    try:
        rules = _rules()
    except re.error:
        out.dropped.append("编号判据编不成正则")
        return out
    for item in obj.get("blocks") or []:
        part, why = _check_block(item, census, rules, p)
        if part is not None:
            out.parts.append(part)
        elif why:
            out.dropped.append(why)
    nums = obj.get("numbers")
    if isinstance(nums, list) and nums:
        part, why = _check_numbers(nums, census, rules, p)
        if part is not None:
            out.parts.append(part)
        elif why:
            out.dropped.append(why)
    for item in obj.get("lines") or []:
        part, why = _check_line(item, census, rules, p)
        if part is not None:
            out.parts.append(part)
        elif why:
            out.dropped.append(why)
    # 同一个读法只留一条
    seen: set[str] = set()
    kept = []
    for part in out.parts:
        s = slug_of(part.params)
        if s not in seen:
            seen.add(s)
            kept.append(part)
    out.parts = kept
    return out


def _check_block(item, census: Census, rules, p: dict) -> tuple[Part | None, str]:
    if not isinstance(item, dict):
        return None, "块那一条不是一个对象"
    try:
        idx = int(item.get("block"))
    except (TypeError, ValueError):
        return None, "块那一条没说是第几组"
    if not 1 <= idx <= len(census.blocks):
        return None, f"没有第 {idx} 组块"
    kind = census.blocks[idx - 1]
    roles = {}
    for role in ROLES:
        tag = str(item.get(role) or "").strip()
        if not tag:
            continue
        if tag not in kind.tags:
            return None, f"第 {idx} 组块没有属性「{tag}」"
        roles[role] = tag
    if "glass_no" not in roles:
        return None, f"第 {idx} 组块没说哪个属性是编号"
    if len(set(roles.values())) != len(roles):
        return None, f"第 {idx} 组块一个属性对到了两样"
    values = kind.values
    ok = float(p["share_ok"])
    no_vals = values.get(roles["glass_no"]) or []
    filled = sum(n for _v, n in no_vals)
    if kind.count and filled / kind.count < ok:
        return None, f"第 {idx} 组块的「{roles['glass_no']}」大多空着"
    if _share(no_vals, lambda v: _looks_no(v, rules, p, census.sheet_names)) < ok:
        return None, f"第 {idx} 组块的「{roles['glass_no']}」不像玻璃编号（纯数字、没有数字、像加工图号或是小图的图号）"
    lo, hi = float(p["min_size"]), float(p["max_size"])
    for role in ("width", "height"):
        if role in roles:
            vals = values.get(roles[role]) or []
            if _share(vals, lambda v: _in_range(v, lo, hi)) < ok:
                return None, f"第 {idx} 组块的「{roles[role]}」不是 {fmt_num(lo, 0)}～{fmt_num(hi, 0)} 之间的数"
    if "qty" in roles:
        vals = values.get(roles["qty"]) or []
        mq = int(p["max_qty"])
        if _share(vals, lambda v: _count_ok(v, mq)) < ok:
            return None, f"第 {idx} 组块的「{roles['qty']}」不是片数"
    if "config" in roles:
        vals = values.get(roles["config"]) or []
        if _share(vals, lambda v: len(v) <= 80 and bool(re.search(r"\d", v))) < 0.5:
            return None, f"第 {idx} 组块的「{roles['config']}」不像玻璃配置"
    for role in ("drawing_no", "note"):
        if role in roles:
            vals = values.get(roles[role]) or []
            if _share(vals, lambda v: len(v) <= 60) < ok:
                return None, f"第 {idx} 组块的「{roles[role]}」太长"
    params = {"kind": "block", "tags": list(kind.tags), "roles": roles}
    if validate_params(params):
        return None, f"第 {idx} 组块：" + "；".join(validate_params(params))
    return Part(params=params, hits=len(no_vals)), ""


def _check_numbers(nums, census: Census, rules, p: dict) -> tuple[Part | None, str]:
    on_drawing = census.texts | {v for kinds in census.values.values() for vals in kinds.values() for v in vals}
    ex = []
    for e in nums[:12]:
        s = norm(e)
        if not s:
            continue
        if s not in on_drawing:
            return None, f"编号例子「{s[:24]}」不是图上的字"
        if s in census.sheet_names:
            # 把小图自己的图号当成了玻璃编号：这张图认错了，别的例子也不信（2026-11-28 真模型量的：组框图上一遍答小图图号、
            # 一遍答「三条小图图号 + 一条节点号 LT010-J01」——只拿掉小图那几条，剩下的节点号就当成玻璃读了）
            return None, f"编号例子「{s[:24]}」是小图的图号或图名"
        if not _looks_no(s, rules, p):
            return None, f"编号例子「{s[:24]}」不像玻璃编号"
        if s not in ex:
            ex.append(s)
    if not ex:
        return None, "没给编号的例子"
    if all(rules.in_outline(s) for s in ex):
        return None, ""                       # 本来就认得：毛病不在编号的样子上
    pats = number_patterns(ex, max_digits=int(p["max_digits"]))
    if not pats:
        return None, "从编号例子推不出样子"
    compiled = [re.compile(x) for x in pats]
    texts = list(census.texts)
    hits = [t for t in texts if any(c.fullmatch(t) for c in compiled)]
    if len(texts) > 10 and len(hits) / len(texts) > float(p["too_general"]):
        return None, "推出来的编号样子盖住了图上大多数的字，太宽"
    hits = [h for h in hits if _looks_no(h, rules, p, census.sheet_names)]
    if len(hits) < 2:
        # 一个样子要在图上对得上两条以上不同的编号才算（照一条字推出来的样子只是这一条字本身；同一条节点号写了四遍也只是一条）
        return None, "推出来的编号样子在图上只对得上一条字"
    params = {"kind": "number", "examples": ex}
    return Part(params=params, hits=len(hits)), ""


def _check_line(item, census: Census, rules, p: dict) -> tuple[Part | None, str]:
    if not isinstance(item, dict):
        return None, "一条字那一条不是一个对象"
    tpl = norm(item.get("template"))
    ex = norm(item.get("example"))
    if not tpl or not ex:
        return None, "一条字那一条没写样子或例子"
    if ex not in census.texts:
        return None, f"例子「{ex[:30]}」不是图上的字"
    rx, why = line_regex(tpl)
    if rx is None:
        return None, why
    m = rx.fullmatch(ex)
    if m is None:
        return None, f"样子「{tpl[:30]}」和例子对不上"
    lo, hi = float(p["min_size"]), float(p["max_size"])
    mq = int(p["max_qty"])
    good = bad = 0
    already = 0
    for t in census.texts:
        mm = rx.fullmatch(t)
        if mm is None:
            continue
        row = _line_row(mm, rules, p, lo, hi, mq)
        if row is None or row["glass_no"] in census.sheet_names:
            bad += 1
            continue
        good += 1
        if rules.size_label(t) is not None:
            already += 1
    if not good:
        return None, f"样子「{tpl[:30]}」读不出一片像样的玻璃"
    if good / (good + bad) < float(p["share_ok"]):
        return None, f"照样子「{tpl[:30]}」读出来的有一大半不像样"
    if already == good:
        return None, ""                       # 「宽x高(编号)」本来就认得
    params = {"kind": "line", "template": tpl, "example": ex}
    if validate_params(params):
        return None, "；".join(validate_params(params))
    return Part(params=params, hits=good), ""


def _line_row(m: re.Match, rules, p: dict, lo: float, hi: float, mq: int) -> dict | None:
    g = m.groupdict()
    no = norm(g.get("glass_no") or "")
    if not _looks_no(no, rules, p):
        return None
    row = {"glass_no": no}
    for role in ("width", "height"):
        if g.get(role) is not None:
            x = _num(g[role])
            if x is None or not lo <= x <= hi:
                return None
            row[role] = x
    if g.get("qty") is not None:
        x = _num(g["qty"])
        if x is None or x != int(x) or not 1 <= x <= mq:
            return None
        row["qty"] = int(x)
    if g.get("config") is not None:
        row["config"] = norm(g["config"])
    return row


# ---------------------------------------------------------------- 照约定读

def blank(read) -> bool:
    """程序一片玻璃都没读出来的图：玻璃清单空、没有加工详图、孔与门夹那一路没有带编号的轮廓。
    **切出了小图的也算**（2026-11-28 真模型量的：新一家的编号图常带图框，只认没有小图的就漏了它们；参数化加工图、组框图
    这些本来就没有玻璃的，硬问一遍下来十张里九张答不出读法，剩下那一张答的是小图自己的图号，由 `_looks_no` 那一道拦下）。"""
    px = getattr(read, "pieces", None)
    if px is not None and getattr(px, "ok", False):
        return False
    det = getattr(read, "details", None)
    if det is not None and getattr(det, "figures", None):
        return False
    fx = getattr(read, "features", None)
    for f in getattr(fx, "figures", None) or []:
        if str(getattr(f, "glass_no", "") or "").strip():
            return False
    return getattr(read, "doc", None) is not None


@dataclass
class Applied:
    """照约定读出来的。"""

    pieces: list = field(default_factory=list)            # bll.dwg.pieces.Piece（块属性、一条字那两种）
    numbers: list[str] = field(default_factory=list)      # 编号的样子（正则；交给重读那一遍）
    #: 编号的样子那几条：(标题, 它推出来的正则)——重读读出的玻璃里有编号对得上它的才算用上
    number_parts: list[tuple[str, list[str]]] = field(default_factory=list)
    used: list[str] = field(default_factory=list)         # 块属性、一条字那两种里读出了玻璃的那几条的标题
    flags: list[str] = field(default_factory=list)


def read_parts(ezdoc, doc, parts: list[Part], *, index=None, params: dict | None = None) -> Applied:
    """块属性、一条字那两种照约定从图上读成玻璃；编号的样子交回正则（调用方在 `glass_no.extra_numbers` 里重读一遍）。
    `doc` 是 `DrawingDoc`（一条字那种读它的文字），`ezdoc` 是解析好的 ezdxf 文档（块属性那种读块引用）。永不抛。"""
    p = load_params(params)
    out = Applied()
    try:
        rules = _rules()
    except re.error:
        return out
    seen: set[str] = set()
    for part in parts:
        try:
            if part.kind == "block":
                got = _read_blocks(ezdoc, part.params, index, rules, p, out.flags)
            elif part.kind == "line":
                got = _read_lines(doc, part.params, index, rules, p)
            elif part.kind == "number":
                pats = number_patterns(part.params.get("examples") or [], max_digits=int(p["max_digits"]))
                if pats:
                    out.numbers.extend(x for x in pats if x not in out.numbers)
                    out.number_parts.append((render(part.params)[0], pats))
                continue
            else:
                continue
        except Exception:  # noqa: BLE001 - 一条约定读坏了不拖累别的
            log.exception("conventions：照约定读出错")
            continue
        fresh = [pc for pc in got if pc.glass_no not in seen]
        if fresh:
            out.used.append(render(part.params)[0])
            for pc in fresh:
                seen.add(pc.glass_no)
            out.pieces.extend(fresh)
    return out


def _merge_rows(rows: list[dict], *, how: str, method_flag: str = "") -> list:
    """同一个编号的几处并成一片：数量照写的（几处写的一样）、没写就按几处算；几种尺寸就宽高留空、说一句。"""
    from bll.dwg.pieces import Piece

    by_no: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_no[r["glass_no"]].append(r)
    out = []
    for no, occ in by_no.items():
        pc = Piece(glass_no=no, method="convention", size_from=how)
        qtys = [o["qty"] for o in occ if o.get("qty") is not None]
        if qtys:
            if len(set(qtys)) == 1:
                pc.qty = qtys[0]
            else:
                pc.qty = None
                pc.flags.append("几处写的数量不一样：" + "、".join(str(q) for q in dict.fromkeys(qtys)) + "，数量列留空")
        else:
            pc.qty = len(occ)
        sizes = list(dict.fromkeys((o.get("width"), o.get("height")) for o in occ
                                   if o.get("width") is not None and o.get("height") is not None))
        if len(sizes) == 1:
            pc.width, pc.height = sizes[0]
        elif len(sizes) > 1:
            pc.size_options = list(sizes)
            pc.flags.append(f"图上把这个编号写成了 {len(sizes)} 种尺寸："
                            + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in sizes) + "，宽高列留空")
        for key in ("config", "drawing_no", "note"):
            vals = list(dict.fromkeys(o.get(key) for o in occ if o.get(key)))
            if vals:
                setattr(pc, key, " / ".join(vals))
        pc.sheets = list(dict.fromkeys(t for o in occ for t in o.get("sheets") or []))
        pc.marks = [m for o in occ for m in o.get("marks") or []]
        pc.space = str(occ[0].get("space") or "")
        for f in (o.get("flag") for o in occ):
            if f and f not in pc.flags:
                pc.flags.append(f)
        if method_flag and method_flag not in pc.flags:
            pc.flags.append(method_flag)
        out.append(pc)
    return out


def _read_blocks(ezdoc, params: dict, index, rules, p: dict, flags: list[str]) -> list:
    from bll.dwg.geom import tags_of, xy
    from bll.dwg.pieces import _sheets_of, _size_of_block

    roles = {k: str(v) for k, v in (params.get("roles") or {}).items() if str(v or "").strip()}
    want = set(roles.values())
    stored = {str(t) for t in params.get("tags") or []}
    if ezdoc is None or not want:
        return []
    lo, hi = float(p["min_size"]), float(p["max_size"])
    mq = int(p["max_qty"])
    tol = 1.0
    rows: list[dict] = []
    swapped = 0
    for layout in ezdoc.layouts:
        name = str(layout.name)
        for e in layout:
            if e.dxftype() != "INSERT" or not e.attribs:
                continue
            raw = {str(k): norm(v) for k, v in tags_of(e).items()}
            have = set(raw)
            if not want <= have or (stored and len(have & stored) < 0.8 * len(stored)):
                continue
            no = raw.get(roles["glass_no"], "")
            if not _looks_no(no, rules, p):
                continue
            row: dict = {"glass_no": no, "space": name}
            w = _num(raw.get(roles.get("width", ""), "")) if "width" in roles else None
            h = _num(raw.get(roles.get("height", ""), "")) if "height" in roles else None
            size, _dims, _why, _kind = _size_of_block(ezdoc, e, {"size_tol": tol})
            if w is not None and h is not None and lo <= w <= hi and lo <= h <= hi:
                if size and abs(w - size[0]) > tol and abs(w - size[1]) <= tol and abs(h - size[0]) <= tol:
                    w, h = size                     # 属性写反了：照块里画的矩形的方向
                    swapped += 1
                row["width"], row["height"] = w, h
            elif size:
                row["width"], row["height"] = size
            if "qty" in roles:
                q = _num(raw.get(roles["qty"], ""))
                if q is not None and q == int(q) and 1 <= q <= mq:
                    row["qty"] = int(q)
            for key in ("config", "drawing_no", "note"):
                if key in roles and raw.get(roles[key]):
                    row[key] = raw[roles[key]]
            x, y = xy(e, e.dxf.insert)
            row["sheets"] = _sheets_of(index, name, x, y)
            row["marks"] = [(name, x, y)]
            rows.append(row)
    if swapped:
        flags.append(f"有 {swapped} 个块的宽高属性和块里画的矩形方向相反，照矩形的方向摆")
    how = "块属性「" + "」×「".join(roles[r] for r in ("width", "height") if r in roles) + "」" \
        if "width" in roles and "height" in roles else "块里的矩形"
    return _merge_rows(rows, how=how)


def _read_lines(doc, params: dict, index, rules, p: dict) -> list:
    from bll.dwg.pieces import _sheets_of

    rx, _why = line_regex(str(params.get("template") or ""))
    if rx is None or doc is None:
        return []
    lo, hi = float(p["min_size"]), float(p["max_size"])
    mq = int(p["max_qty"])
    rows: list[dict] = []
    for t in doc.texts or []:
        if str(getattr(t, "kind", "") or "") == "ATTRIB":
            continue
        s = norm(getattr(t, "text", ""))
        m = rx.fullmatch(s) if s else None
        if m is None:
            continue
        row = _line_row(m, rules, p, lo, hi, mq)
        if row is None:
            continue
        space = str(getattr(t, "space", "") or "Model")
        x, y = getattr(t, "x", None), getattr(t, "y", None)
        row["space"] = space
        if x is not None and y is not None:
            row["sheets"] = _sheets_of(index, space, x, y)
            row["marks"] = [(space, x, y)]
        rows.append(row)
    return _merge_rows(rows, how="图上一条字（照这家图纸的写法）")


# ---------------------------------------------------------------- 记下的约定

#: 记下的读法按快照文件记一份（路径、改动时间、大小对得上就不再解析）：切出了小图、没有玻璃的参数化加工图也算认不出，
#: 收件箱一轮读几十张时每一张都要问一次「记下了哪几条」
_REMEMBERED: dict = {}


def remembered(*, pages=None) -> list[Part]:
    """「AI 规矩」里已确认的「读图纸」那几条（读本机的规则快照，不连库：读法只在公司库里，随程序发的知识文件里没有）。
    参数不对的不用。永不抛。"""
    if pages is None:
        try:
            from bll.knowledge import snapshot

            target = snapshot.path()
            if target is None or not target.is_file():
                return []
            st = target.stat()
            key = (str(target), st.st_mtime_ns, st.st_size)
            if _REMEMBERED.get("key") == key:
                return list(_REMEMBERED["parts"])
            pages, _taken = snapshot.read()
        except Exception:  # noqa: BLE001
            return []
        parts = _confirmed_parts(pages)
        _REMEMBERED.update(key=key, parts=parts)
        return list(parts)
    return _confirmed_parts(pages)


def _confirmed_parts(pages) -> list[Part]:
    out = []
    for page in pages or []:
        if not is_convention_rule(page) or getattr(page, "status", "") != "confirmed":
            continue
        params = (page.extra or {}).get("params")
        if isinstance(params, dict) and not validate_params(params):
            out.append(Part(params=dict(params)))
    return out
