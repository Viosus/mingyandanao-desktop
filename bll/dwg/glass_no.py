"""「这串字是不是一个玻璃编号」只此一份（2026-11-28，读图回归网第二步）。

由来
----
用户报「每次出现新的 dwg 都很有可能读不出来」。普查本机 37 张真图纸、建了图纸组回归网（`tools/drawing_facts.py`）之后量出来：
没读出来的一大半是**编号写法不在正则里**——`pieces` 只认「字母开头、带短横时末尾 2～4 位数字、不带短横时 3～4 位」，
G8-01、py-1、GL01b-02-13、NL-16、BL-Z101 全被挡在外面；而 `features`（孔与门夹那一路）另有一条正则（末尾 1～4 位），
同一张电动门图上 py-1…py-8B 在「孔与门夹」里认出来了、玻璃清单里一片没有。两份判据各管各的，改一份另一份照旧错。

这里收成一份，**按上下文分档**，不再靠把形状卡死挡误认：
- **哪儿都认**（`strong`）：原来那条严格的（BL-101 / B-XY-01 / YPBL-001 / C001）。一条字光秃秃写在图上也算编号。
- **有上下文才认**（`in_outline`）：再多认带短横、末段是数字的编号（G8-01 / py-1 / py-7A / GL01b-02-13 / MQ3-02）。
  只在这几处认：落在一片玻璃的轮廓里、写在「编号」类块属性里、和尺寸写在一条字里（`size_label`）。
  光秃秃一条字不认。末段是「字母 + 数字」的哪儿都不认——井字峪那份图上 CC-J01、LT010-J01 是节点号、BL-Z101 是组框图的图号，
  都落在闭合的框线里（S8-19-B01 这种料单上的写法因此在图上认不出，记在 docs/claude/平台/14 三之十二）。
- **只在表格那一格认**（`in_form`）：再多认短代号（C1 / M2 / TC1215），只在「玻璃编号 | C1」这种标签右边那一格认
  （XC23、JT02 这种型材 / 节点代号光秃秃写在图上不认，同原来的口径）。表格那一格是一句话的（「3、长、宽方向加工误差…」）不认。
- **哪儿都不认**：加工图号这一族（JG-BL-001 / BLJG-101 / FKJG-101，写在玻璃旁边、说的是哪张加工图——组4 北立面
  原先把 25 个 JG-BL-xxx 当成了玻璃；落在一片玻璃轮廓里的记成这一片的加工图号）、规范号（JGJ113-2015 / GB11614），
  写成字的半径直径弧长（R800 / Ø1200，判据在 `features.curve_notes`，同一份）。

参数在 `config/dwg.yaml` 的 `pieces` 段，代码层 `DEFAULTS` 同值（升级机器读不到新增段那个坑）。
`pieces`、`features`、`pdf_figures` 都从这里取；别处再写一条「像不像编号」的正则就是第二份判据。

**这一张图另认的编号样子**（2026-11-28，第四步「认不出时读这张图的约定」）：`with extra_numbers([正则…])` 这一段里新建的
`Rules`，有上下文的两档（`in_outline` / `in_form`）多认这几条——正则由 `bll/dwg/conventions.py` 照这张图上真有的编号推出来、
程序核过，不是模型写的。光秃秃那一档（`strong`）不放宽；加工图号、规范号、半径直径照旧哪儿都不认。线程各管各的（ContextVar）。
零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from dataclasses import dataclass

#: 代码层缺省（与 config/dwg.yaml 的 pieces 段同值；用例钉着）
DEFAULTS: dict = {
    # 哪儿都认：字母开头；带短横分段时末尾 2~4 位数字，不带短横时末尾 3~4 位数字；可带一个字母后缀。
    # 不带短横的要 3 位数字起：真实加工图上 JT02（节点）、XC23 / XC83（型材代号）都是「两个字母 + 两位数」
    "label_pattern": r"^[A-Za-z]{1,6}(?:(?:-[A-Za-z0-9]{1,6}){0,3}-\d{2,4}|\d{3,4})[A-Za-z]?$",
    # 有上下文才认：字母开头、一到四段短横、末段是数字（可带一两个字母后缀）：py-1 / py-7A / G8-01 / GL01b-02-13 / MQ3-02。
    # 末段「字母 + 数字」的不认：CC-J01、LT010-J01 是节点号，BL-Z101 是组框图的图号（井字峪那份实见，2026-11-28）
    "label_dashed_pattern": r"^[A-Za-z][A-Za-z0-9]{0,8}(?:-[A-Za-z0-9]{1,8}){0,3}-\d{1,5}[A-Za-z]{0,2}$",
    # 只在表格那一格认的短代号（C1 / M2 / TC1215）
    "label_code_pattern": r"^[A-Za-z]{1,4}\d{1,4}[A-Za-z]?$",
    # 加工图号这一族：不当玻璃编号；落在一片玻璃轮廓里的是它的加工图号
    "drawing_no_pattern": r"^(?:JG|BLJG|FKJG|JGTH)(?:[-_][A-Za-z]{1,4})?[-_]?\d",
    # 规范号：不当玻璃编号
    "standard_no_pattern": r"^(?:GB|JGJ|JC|DB\d*|CECS|ISO|EN|ASTM)\s*(?:/\s*T)?\s*\d",
    # 「宽x高(编号)」写在一条字里（天津百泰那份：8404x1134.09(NL-16)）：编号照有上下文那一档认
    "size_label_pattern": r"^(?P<w>\d+(?:\.\d+)?)\s*[xX×*]\s*(?P<h>\d+(?:\.\d+)?)\s*[（(]\s*(?P<no>[^()（）\s]{1,24})\s*[)）]$",
}

_KEYS = tuple(DEFAULTS)

#: 这一段里另认的编号样子（编好的正则）；`extra_numbers` 设、`Rules` 新建时取
_EXTRA: contextvars.ContextVar[tuple] = contextvars.ContextVar("glass_no_extra", default=())


@contextlib.contextmanager
def extra_numbers(patterns):
    """这一段里新建的 `Rules` 在有上下文的两档多认这几条编号样子（字符串或编好的正则；编不出的跳过）。"""
    compiled = []
    for p in patterns or ():
        if isinstance(p, re.Pattern):
            compiled.append(p)
            continue
        try:
            compiled.append(re.compile(str(p)))
        except re.error:
            continue
    token = _EXTRA.set(tuple(_EXTRA.get()) + tuple(compiled))
    try:
        yield
    finally:
        _EXTRA.reset(token)


def load_params(overrides: dict | None = None) -> dict:
    """`DEFAULTS` ← dwg.yaml 的 pieces 段里同名的几格 ← 调用方 overrides。"""
    from bll.dwg.geom import dwg_params

    p = dwg_params("pieces", DEFAULTS, overrides)
    return {k: p[k] for k in _KEYS}


@dataclass
class SizeLabel:
    """一条「宽x高(编号)」：照写的先后，前一个是宽、后一个是高（图上就是这么写的，员工明细也照这个先后）。"""

    no: str
    width: float
    height: float


class Rules:
    """编好的一套判据。`Rules()` 读配置；测试可传 `params`。`note_pats` 是 `features.note_patterns` 那一份
    （写成字的半径直径弧长），不传就现读 features 段。配错的正则抛 `re.error`，由调用方说人话。"""

    def __init__(self, params: dict | None = None, note_pats: list | None = None):
        p = load_params(params)
        self._strong = re.compile(str(p["label_pattern"]))
        self._dashed = re.compile(str(p["label_dashed_pattern"]))
        self._code = re.compile(str(p["label_code_pattern"]))
        self._drawing = re.compile(str(p["drawing_no_pattern"]), re.IGNORECASE)
        self._standard = re.compile(str(p["standard_no_pattern"]), re.IGNORECASE)
        self._size = re.compile(str(p["size_label_pattern"]))
        self._extra = tuple(_EXTRA.get())
        if note_pats is None:
            from bll.dwg import features

            note_pats = features.note_patterns(features.load_params())
        self._notes = note_pats

    # ---- 排除 ----
    def drawing_no(self, s: str) -> bool:
        """像加工图号（JG-BL-001 / BLJG-101 / FKJG-101）。"""
        s = str(s or "").strip()
        return bool(s) and bool(self._drawing.match(s))

    def not_glass(self, s: str) -> bool:
        """加工图号、规范号、写成字的半径直径弧长：哪儿都不当玻璃编号。"""
        s = str(s or "").strip()
        if not s or self._drawing.match(s) or self._standard.match(s):
            return True
        if self._notes:
            from bll.dwg.features import curve_notes

            if curve_notes(s, self._notes):
                return True
        return False

    # ---- 分档 ----
    def strong(self, s: str) -> bool:
        """哪儿都认（一条字光秃秃写在图上也算编号）。"""
        s = str(s or "").strip()
        return bool(self._strong.match(s)) and not self.not_glass(s)

    def in_outline(self, s: str) -> bool:
        """落在一片玻璃的轮廓里 / 写在「编号」类块属性里：严格的与带短横的都认。"""
        s = str(s or "").strip()
        if not s:
            return False
        hit = bool(self._strong.match(s) or self._dashed.match(s)
                   or any(p.fullmatch(s) for p in self._extra))
        return hit and not self.not_glass(s)

    def in_form(self, s: str) -> bool:
        """表格里「玻璃编号」右边那一格：再多认短代号（C1 / M2）。一句话（带汉字、带空格）不是编号。"""
        s = str(s or "").strip()
        return self.in_outline(s) or (bool(self._code.match(s)) and not self.not_glass(s))

    def size_label(self, s: str) -> SizeLabel | None:
        """「8404x1134.09(NL-16)」→ 编号、宽、高；括号里的不像编号回 None。"""
        m = self._size.match(" ".join(str(s or "").split()))
        if not m:
            return None
        no = m.group("no").strip()
        if not self.in_form(no):
            return None
        try:
            return SizeLabel(no, float(m.group("w")), float(m.group("h")))
        except (TypeError, ValueError):
            return None


class Matcher:
    """给按 `label_re.match(文字)` 写的老代码用：`.match` 照 `Rules` 的某一档判，回 True / False。"""

    def __init__(self, fn):
        self._fn = fn

    def match(self, s: str) -> bool:
        return bool(self._fn(s))
