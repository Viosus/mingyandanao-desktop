# -*- coding: utf-8 -*-
"""同一种玻璃，原文里两处对钢化程度的说法不一样：程序不替人选，确认窗里问（2026-11-24 用户拍板「不一样就问」）。

来历：比对组组9（长沙大板玻璃）。图纸上每一片写「HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃」
（HS = 半钢化、TP = 钢化），聊天里报价写的是「8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空5米内570元一平方」（每一片钢化）。
员工照聊天写了钢化，程序照图纸写半钢化——哪一个对只有开单的人知道。拍板：**先照图纸印，并在确认窗里问一句「产品名称」，
下拉里摆两种写法**。

做法（零模型，铁律 1）：
- 「同一种玻璃」= 那一串数一样（厚度、胶片、中空层：8, 1.9, 8, 16, 15）。原文里连着写的一串（中间没有空白与句读），
  开头那几个数正好是这一串数、后面不再接着一层，就是在说这一种玻璃；后面跟着的价钱、尺寸档（「5米内570元」）不算在里面。
  **只认数对得上的**：多一层胶片、带着膜系号的认不出、不问——少问一句比问错一句好。
- 每一处写了哪几片是什么钢化程度，交给 `sheet_facts.canonical_config` + `glass_layers` 读（程序写产品名称用的同一份）；
  没写钢化程度的那一片不算说了（`6+12A+6` 对 `6钢+12A+6钢` 不是两种说法）。
- 这一单里另一种产品正是那样写的（同一串数、钢化程度不一样的两种产品都在明细里）不算打架——那是两种货。
- 哪一处是图纸：几份并起来的原文里每一份有抬头（`content.read_contents`），图纸那一份 = 后缀是 dwg / dxf，或者里面有
  程序从图上读出来的清单；图纸那一层整理出来的两段（`drawing_brief`）也算。印出来的不是照图纸的、而图纸说了另一种，
  缺省换成图纸那一种（「先照图纸印」）；两处都不是图纸就照已经印的。

改名字只换「钢化 / 半钢化」这几个字，别的一个字不动。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 原文里连着写的一串：中间没有空白、句读与表格的竖线
_RUN_RE = re.compile(r"[^\s，,。；;：:|｜、【】]+")
#: 一种玻璃的写法前面顶多带一个钢化代号（「HS8」「TP15」）
_HEAD_RE = re.compile(r"[A-Za-z]{0,4}")
#: 那一串数后面紧跟着又是一层（「…8夹胶-12Ar」「6钢+12A」）：这一处说的是层数更多的另一种玻璃
_MORE_LAYERS_RE = re.compile(r"[+＋/／]|[-－—]\s*$")
#: 原文里分段的抬头：每一份文件、看图抄出来的字、图纸那一层整理出来的两段
_SECTION_RE = re.compile(
    r"【第\s*\d+\s*份\s*/\s*共\s*\d+\s*份：(?P<name>[^】\n]+)】"
    r"|(?P<image>【以下是图片 / 扫描页上的字】)"
    r"|(?P<skeleton>【图纸上由程序整理的清单)"
    r"|(?P<brief>【图纸信息（图纸已先按图纸规矩单独整理)"
    r"|(?P<end>【图纸信息到此为止】)")
_NOT_TEMPERED_RE = re.compile(r"(?<!半)钢化")


@dataclass(frozen=True)
class Said:
    """原文里一处对这一种玻璃的写法。"""

    text: str                # 原文那一截
    tempers: tuple           # 每一片写的钢化程度（钢化 / 半钢化 / 空串 = 这一片没写）
    drawn: bool              # 在图纸那几份里


@dataclass(frozen=True)
class Conflict:
    """一种产品名称的钢化程度，原文里另有不一样的说法。"""

    printed: str             # 眼下印的那一份
    choices: tuple           # 确认窗下拉里摆的几种写法，第一种是缺省印的
    said: tuple              # 说法不一样的那几处（`Said`）
    by_drawing: bool         # 缺省那一种是照图纸的

    @property
    def default(self) -> str:
        return self.choices[0]


def sig_of(text: str) -> tuple:
    """一种玻璃写法里的那串数（「8+1.9pvb+8…+16A+15」→ (8, 1.9, 8, 16, 15)）。"""
    return tuple(float(x) for x in _NUM_RE.findall(str(text or "")))


def _drawing_ranges(source: str) -> list[tuple[int, int]]:
    """原文里哪几段是图纸那几份（起止下标）。"""
    from bll.dwg.features import FEATURES_TITLE, OUTLINE_TITLE
    from bll.formats.drawing_sheets import LIST_TITLE

    titles = (OUTLINE_TITLE, FEATURES_TITLE, LIST_TITLE)
    marks = list(_SECTION_RE.finditer(source))
    starts = [0] + [m.start() for m in marks]
    ends = [m.start() for m in marks] + [len(source)]
    out: list[tuple[int, int]] = []
    for mark, a, b in zip([None] + marks, starts, ends):
        if b <= a:
            continue
        chunk = source[a:b]
        if mark is None:
            drawn = any(t in chunk for t in titles)
        elif mark.group("name") is not None:
            name = mark.group("name").strip().lower()
            drawn = name.endswith((".dwg", ".dxf")) or any(t in chunk for t in titles)
        else:
            drawn = bool(mark.group("skeleton") or mark.group("brief"))
        if drawn:
            out.append((a, b))
    return out


def statements(source: str, sig: tuple) -> list[Said]:
    """原文里说到这一种玻璃（那一串数是 `sig`）、而且写了钢化程度的每一处。"""
    from bll.formats.sheet_facts import canonical_config, glass_layers

    source = str(source or "")
    if not sig or not source.strip():
        return []
    ranges = _drawing_ranges(source)
    out: list[Said] = []
    for run in _RUN_RE.finditer(source):
        text = run.group(0)
        nums = list(_NUM_RE.finditer(text))
        if len(nums) < len(sig) or tuple(float(n.group(0)) for n in nums[:len(sig)]) != sig:
            continue
        if not _HEAD_RE.fullmatch(text[:nums[0].start()]):
            continue
        if len(nums) > len(sig):
            cut = nums[len(sig)].start()
            if _MORE_LAYERS_RE.search(text[nums[len(sig) - 1].end():cut]):
                continue
            text = text[:cut]
        canon, _notes = canonical_config(text, "")
        layers = glass_layers(canon)
        if not layers or sig_of(canon) != sig:
            continue
        tempers = tuple(str(x.get("temper") or "") for x in layers)
        if not any(tempers):
            continue
        at = run.start()
        out.append(Said(text=text, tempers=tempers, drawn=any(a <= at < b for a, b in ranges)))
    return out


def _differs(a: tuple, b: tuple) -> bool:
    """两处都写了、而且写得不一样的片至少有一片。"""
    return len(a) == len(b) and any(x and y and x != y for x, y in zip(a, b))


def retempered(printed: str, tempers: tuple) -> str | None:
    """`printed`（程序写好的产品名称）里每一片的钢化程度换成 `tempers`（空串 = 这一片不动）；别的字一个不动。
    换不了（认不出是哪几片、那一片上找不到要换的字）回 None。"""
    from bll.formats.sheet_facts import glass_layers, split_panes

    got = split_panes(printed)
    layers = glass_layers(printed)
    if got is None or not layers or len(layers) != len(tempers):
        return None
    raw, panes = got
    raw = list(raw)
    if "+".join(raw) != printed:
        return None
    for k, i in enumerate(panes):
        cur, want = str(layers[k].get("temper") or ""), tempers[k]
        if not want or want == cur:
            continue
        part = raw[i]
        if cur == "半钢化" and want == "钢化":
            new = part.replace("半钢化", "钢化", 1) if "半钢化" in part else part.replace("半钢", "钢化", 1)
        elif cur == "钢化" and want == "半钢化":
            new = _NOT_TEMPERED_RE.sub("半钢化", part, count=1)
        else:
            return None
        if new == part:
            return None
        raw[i] = new
    return "+".join(raw)


def conflict_of(printed: str, source: str, *, siblings=()) -> Conflict | None:
    """`printed` 这一种产品名称的钢化程度，原文里另有不一样的说法就回那一份（没有回 None）。
    `siblings`：这一单里别的几种产品名称——另一处写的正是它们当中的一种，就不是打架。"""
    from bll.formats.sheet_facts import glass_layers

    printed = str(printed or "").strip()
    layers = glass_layers(printed) if printed else None
    if not layers:
        return None
    mine = tuple(str(x.get("temper") or "") for x in layers)
    sig = sig_of(printed)
    if not any(mine) or not sig:
        return None
    others = []
    for name in siblings:
        name = str(name or "").strip()
        if not name or name == printed or sig_of(name) != sig:
            continue
        got = glass_layers(name)
        if got and len(got) == len(mine):
            others.append(tuple(str(x.get("temper") or "") for x in got))
    if others:
        # 同一串数的产品这一单里不止一种：另一处说的是哪一种分不清，不问
        return None
    said = [s for s in statements(source, sig) if len(s.tempers) == len(mine)]
    diff = [s for s in said if _differs(s.tempers, mine)]
    if not diff:
        return None
    drawn_agrees = any(s.drawn and not _differs(s.tempers, mine) for s in said)
    drawn_diff = [s for s in diff if s.drawn]
    patterns: list[tuple] = []
    if drawn_diff and not drawn_agrees:
        patterns.append(tuple(t or m for t, m in zip(drawn_diff[0].tempers, mine)))
    patterns.append(mine)
    for s in diff:
        patterns.append(tuple(t or m for t, m in zip(s.tempers, mine)))
    choices: list[str] = []
    for pattern in patterns:
        text = printed if pattern == mine else retempered(printed, pattern)
        if text and text not in choices:
            choices.append(text)
    if len(choices) < 2:
        return None
    return Conflict(printed=printed, choices=tuple(choices), said=tuple(diff),
                    by_drawing=bool(drawn_diff and not drawn_agrees) or any(
                        s.drawn and not _differs(s.tempers, mine) for s in said))
