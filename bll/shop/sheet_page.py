"""车间草稿本的任务单页：程序把一张生产任务单排成固定版式的页，出成 PNG（2026-12-02）。

定位
----
排单人的电脑把归一好的 `ShopTask`（`model.py`，来源是 ERP 或已导入的任务单 PDF）排成任务单页、出成 PNG 留在本机
（`pages.keep_local`），发布那一步再传上云、写进清单（`manifest.py` 的 `pages` / `rows`）。平板与别的电脑不渲染任何东西，
只显示这张图、在上面叠勾与手写——所以**版面几何由这里算出来并交出去**：每一行在第几页、上下沿在哪、每道工序那一格勾单格
的矩形、「图」那一格的矩形。客户端靠它判断手指点的是哪一行哪一格、把勾画在哪。这条路零模型。

口径（别退回去）
--------------
- **页键 = 版面几何的指纹**（`model.sheet_page_key`）。几何里只有排版算出来的整数（1/100 点）：版式版本、第几页、页宽高、
  表头上沿、各列（勾单列的 id 带工序名）、各行的行键与上下沿——**不含文字**。文字变了而格子没动，页键不变，这一页上别人的手写
  就留着；多一行、行高变了、工序换了，页键才变。页序也在几何里：两张只印备注的续页几何可能一模一样，页键不许撞。
- **折行不量字体**：一个字多宽按固定的宽度模型算（全角与中文 1 个字宽，其余 0.6 个字宽），折行、行高、分页全由它定；
  真画的时候才量这台电脑上那份字体，比格子宽就把这一段的字号缩小。字体不同的两台电脑折出来的行、算出来的页键一模一样。
- **行高**不低于 `layout.row_min_h`（要够手指点），取整到 2 点的倍数；两行字正好放得进缺省的最小行高，
  所以一行字改成两行不挪格，折到第三行才长高。一行不拆到两页，每页表头重复。
- **工序太多**：先换紧凑的列宽，再一号一号缩小正文字号（到 7 点为止）；勾单格的宽度始终夹在 `check_col_min` 与
  `check_col_max` 之间。还排不下就不排、说原因——不许把勾单格挤到手指点不中。
- **备注不丢字**：任务单的加工要求块按宽度折行、不截断；首页排不下的逐行续到下一页（标签位置印「（续）」），表格跟在它后面。
  续页抬头只印任务单号、产品名称（太长截断加省略号，全文在首页）、「第 N / M 页」。
- **缺就是缺**（铁律 3）：客户、项目、产品、交货日期、包装、质量等级、工艺流程、备注、楼层编号、宽、高、数量、面积读不到印
  「未提供」，一个数都不编；订序、加工要求、流程卡空着就空着。数字一律 `model.num_text`。
- **没有任何单价、金额**：`ShopTask` 里本来就没有，这里也不从别处取——下车间的东西不带价。
- **只用真 TTF 的中文字体**（`pdf_cn.register_cjk_font` 注册的那个）。它找不到 TTF 时会退到 reportlab 内置的 CID 字体，
  那种字体不嵌进 PDF、pdfium 渲出来靠系统替换，多半是空白或方框——认出来就不排（`cjk_font`）。
- **出图**：reportlab 把排版对象画成内存里的 PDF → pdfium 渲成图（每一句 pypdfium2 都在 `pdfium_guard.held()` 里、
  渲染走 `render_pil`、在锁里显式关；PNG 编码与落盘在锁外）→ `pages.keep_local`。全部页都出完才落盘：
  半路停下（`should_stop`）一页都不留。最长边照 `render.sheet_dpi` 取整到整像素，超过 `render.max_px` 按比例降。

坐标：排版对象里一律整数 1/100 点、原点左上、y 向下；交出去的 `SheetPages.rows` 与清单里是点（两位小数）。

纯 bll、零 Qt；reportlab / pypdfium2 / PIL 用到时才 import。Win7 那套 Python 3.8 同一份代码。
"""

from __future__ import annotations

import dataclasses
import io
import logging
import string
import unicodedata
from dataclasses import dataclass, field

from bll.shop import model
from bll.shop import pages as page_store
from bll.shop.config import flow_colors, settings

_LOG = logging.getLogger(__name__)

#: 版式改了加一（发布那一步靠它判要不要重排；也在页键的几何里）
LAYOUT_VERSION = 1

#: 一点 = 100 个排版单位
_U = 100
#: A4 横向
PAGE_W = 842 * _U
PAGE_H = 595 * _U
_MARGIN_X = 20 * _U
_MARGIN_TOP = 18 * _U
_MARGIN_BOTTOM = 16 * _U

MISSING = "未提供"
NO_FONT = "这台电脑上没有可用的中文字体，任务单页排不出来。"
NO_RENDERER = "这台电脑缺少把页面画成图的库，任务单页排不出来。"
TOO_MANY_STEPS = "工艺流程有 {n} 道工序，一页排不下每道工序一列勾单格，任务单页没有排。"
ROW_TOO_TALL = "第 {n} 行的字太多，一页排不下，任务单页没有排。"
HEAD_TOO_TALL = "抬头的字太多，一页排不下，任务单页没有排。"
DRAW_FAILED = "任务单页没画成：{why}"
KEEP_FAILED = "任务单页存不进这台电脑：{why}"

#: 正文字号最小缩到几点（与 `config._CLAMPS` 里 font_pt 的下限同值）
_FONT_MIN_PT = 7
#: 工序名在列头里最小缩到多少
_HEAD_FONT_MIN = 6 * _U
#: 行高、表头块高取整到多少（2 点）
_SNAP = 2 * _U

#: 固定列：(列 id, 表头, 正常宽, 紧凑宽)，宽的单位是十分之一个字宽。「加工要求」是弹性列，夹在「面积」与「流程卡」之间
_COLS_BEFORE = (
    ("seq", "序", 26, 24),
    ("glass", "楼层编号", 70, 60),
    ("w", "宽", 44, 40),
    ("h", "高", 44, 40),
    ("qty", "数量", 38, 38),
    ("area", "面积", 44, 42),
)
_COLS_AFTER = (("cards", "流程卡", 60, 50),)
_COL_REQ = ("req", "加工要求")
_COL_DWG = ("dwg", "图")
#: 勾单列的 id 前缀（后面接工序名）
_CHECK_PREFIX = "k:"
#: 弹性列想要多宽、两档列宽下各自最少多宽（单位：字宽）
_FLEX_WANT = 20
_TIERS = ((2, 14), (3, 9))          # (取 _COLS_* 里第几格的宽, 弹性列最少几个字宽)

_INK = "#000000"
_LABEL = "#595959"
_GRID = "#8C8C8C"
_FRAME = "#262626"
_HEAD_FILL = "#F0F2F5"
#: 勾单列列头顶上那条工序颜色的高
_STRIP_H = 3 * _U

#: 不拆开的一串（图号、尺寸、卡号范围）。「/」「+」不在里面：「FKJG-106J/BLJG-301」「6mm+12A+6mm」可以在它们后面折
_GLUE = frozenset(string.ascii_letters + string.digits + "-._#*=%:×")
#: 不放在行首的标点
_NO_HEAD = frozenset("，。；：、！？）】》」』,.;:!?)]}")


class _Unfit(Exception):
    """排不下：原因就是异常的那一句。"""


# ---------------------------------------------------------------- 排版对象

@dataclass
class Text:
    """要印的一段字。`x`、`y` 是基线上的定位点（1/100 点，原点左上）；`align` 是 l / c / r（x 是左 / 中 / 右）。"""

    x: int
    y: int
    text: str
    size: int
    align: str = "l"
    fit: int = 0                    # 最宽能占多少；真量出来比它宽就把这一段的字号缩小。0 = 不管
    role: str = ""                  # 这段字是什么：task_no / label / field:客户 / remark / head:w / cell:w / pageno …
    color: str = _INK


@dataclass
class PageLayout:
    """一页要画的东西与它的几何。"""

    index: int = 0
    key: str = ""
    geometry: dict = field(default_factory=dict)
    texts: list = field(default_factory=list)       # list[Text]
    lines: list = field(default_factory=list)       # (x0, y0, x1, y1, 线宽, 颜色)
    fills: list = field(default_factory=list)       # (x0, y0, x1, y1, 颜色)
    boxes: list = field(default_factory=list)       # (x0, y0, x1, y1, 线宽, 颜色)
    table_top: int = -1                             # 这一页表头的上沿；没有表是 -1
    end_y: int = 0                                  # 这一页排到哪儿
    spans: list = field(default_factory=list)       # [[行键, y0, y1]]，照页上的先后


@dataclass
class Layout:
    """`layout()` 的结果：每页画什么、各行各格在哪。数一律是 1/100 点的整数。"""

    ok: bool = False
    said: str = ""
    w: int = PAGE_W
    h: int = PAGE_H
    font: int = 0                                   # 正文字号
    steps: list = field(default_factory=list)       # 勾单列的工序名，照先后（去掉了空的与重复的）
    cols: list = field(default_factory=list)        # [[列 id, x0, x1]]
    pages: list = field(default_factory=list)       # list[PageLayout]
    rows: dict = field(default_factory=dict)        # 行键 -> {"page", "y0", "y1", "cells": {工序: [x0, y0, x1, y1]}, "dwg"}


@dataclass
class PageOut:
    """出好的一页。"""

    key: str = ""                   # 页键
    sha: str = ""                   # PNG 的 sha256
    w: float = 0.0                  # 页宽高（点）
    h: float = 0.0
    px: tuple = (0, 0)              # (图宽, 图高) 像素


@dataclass
class SheetPages:
    """`render()` 的结果。"""

    ok: bool = False
    said: str = ""                  # 没排成的那一句原因
    stopped: bool = False
    pages: list = field(default_factory=list)       # list[PageOut]
    #: 行键 -> {"page": 第几页（0 起）, "y0", "y1", "cells": {工序: [x0, y0, x1, y1]}, "dwg": [x0, y0, x1, y1] | None}（点，两位小数）
    rows: dict = field(default_factory=dict)


@dataclass
class _Col:
    id: str
    title: str
    x0: int
    x1: int
    step: str = ""                  # 勾单列：这一列是哪道工序


# ---------------------------------------------------------------- 字宽、折行

def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F", "A")


def _tw(text: str, size: int) -> int:
    """一段字按宽度模型算多宽：全角与中文一个字宽，其余 0.6 个字宽。不量字体（见文件头）。"""
    units = 0
    for ch in text:
        units += 100 if _wide(ch) else 60
    return units * size // 100


def _clean(text) -> str:
    """去掉印不出来的控制字符，换行统一成 `\\n`、制表符当空格。别的一个字不动。"""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return "".join(ch for ch in raw if ch == "\n" or unicodedata.category(ch)[0] != "C")


def _tokens(par: str) -> list:
    out: list = []
    run = ""
    for ch in par:
        if ch in _GLUE:
            run += ch
            continue
        if run:
            out.append(run)
            run = ""
        out.append(ch)
    if run:
        out.append(run)
    return out


def _wrap(text, size: int, width: int) -> list:
    """按宽度折行，一个字都不丢（行首行尾的空白除外）。原文里的换行照断；图号、尺寸这种一串不拆开，
    除非它自己就比一行宽；标点不放行首（把上一行最后一个字带下来）。"""
    width = max(int(width), size)
    lines: list = []
    for par in _clean(text).split("\n"):
        par = par.strip()
        if not par:
            continue
        line, used = "", 0
        for tok in _tokens(par):
            w = _tw(tok, size)
            if line and used + w > width:
                carry = ""
                if tok in _NO_HEAD and len(line) > 1 and _wide(line[-1]) and line[-1] not in _NO_HEAD:
                    carry, line = line[-1], line[:-1]
                lines.append(line.rstrip())
                line, used = carry, _tw(carry, size)
            if w > width:
                for ch in tok:
                    cw = _tw(ch, size)
                    if line and used + cw > width:
                        lines.append(line.rstrip())
                        line, used = "", 0
                    line += ch
                    used += cw
                continue
            if not line and tok == " ":
                continue
            line += tok
            used += w
        if line.strip():
            lines.append(line.rstrip())
    return lines


def _clip(text: str, size: int, width: int) -> str:
    """放不下就截断加省略号（只给续页抬头用：全文在首页）。"""
    text = " ".join(_clean(text).split())
    if _tw(text, size) <= width:
        return text
    tail = "…"
    while text and _tw(text + tail, size) > width:
        text = text[:-1]
    return text + tail


def _head_lines(name: str, size: int, width: int) -> tuple:
    """工序名在列头里怎么摆：一行放得下就一行；放不下对半折成两行；还放不下就缩小字号再试。交回 (几行, 字号)。"""
    name = " ".join(_clean(name).split())
    while True:
        if _tw(name, size) <= width:
            return [name], size
        half = (len(name) + 1) // 2
        two = [part for part in (name[:half], name[half:]) if part]
        if size <= _HEAD_FONT_MIN or all(_tw(part, size) <= width for part in two):
            return two, size
        size -= _U // 2


def _up(value: int, step: int = _SNAP) -> int:
    return (int(value) + step - 1) // step * step


# ---------------------------------------------------------------- 列

def _steps(flow) -> list:
    """勾单列是哪几道工序：照工艺流程的先后，名字空的不要、重复的只留第一个（勾挂在「行 + 工序名」上）。"""
    out: list = []
    for step in flow or ():
        name = str(step)
        if name.strip() and name not in out:
            out.append(name)
    return out


def _columns(steps: list, lay: dict):
    """定正文字号与各列的左右沿。交回 (字号, [_Col…])；怎么都排不下交回 None。"""
    width = PAGE_W - 2 * _MARGIN_X
    cmin, cmax = int(lay["check_col_min"]) * _U, int(lay["check_col_max"]) * _U
    cmax = max(cmax, cmin)
    n = len(steps)
    for pt in range(max(int(lay["font_pt"]), _FONT_MIN_PT), _FONT_MIN_PT - 1, -1):
        fs = pt * _U
        dwg_w = max(3 * fs, cmin)
        for slot, flex_min in _TIERS:
            before = [(c[0], c[1], c[slot] * fs // 10) for c in _COLS_BEFORE]
            after = [(c[0], c[1], c[slot] * fs // 10) for c in _COLS_AFTER]
            used = sum(c[2] for c in before) + sum(c[2] for c in after) + dwg_w
            check_w = 0
            if n:
                check_w = min(max((width - used - _FLEX_WANT * fs) // n, cmin), cmax) // _U * _U
            flex = width - used - check_w * n
            if flex < flex_min * fs:
                continue
            cols: list = []
            x = _MARGIN_X
            for cid, title, w in before + [(_COL_REQ[0], _COL_REQ[1], flex)] + after + [(_COL_DWG[0], _COL_DWG[1], dwg_w)]:
                cols.append(_Col(cid, title, x, x + w))
                x += w
            for name in steps:
                cols.append(_Col(_CHECK_PREFIX + name, name, x, x + check_w, step=name))
                x += check_w
            return fs, cols
    return None


def _row_keys(rows) -> list:
    """每一行的行键，照任务单上的先后。来源那一步通常已经 `assign_row_keys` 过；有一行没有键就整份现算——
    算在副本上，不动交进来的任务单。"""
    rows = list(rows or ())
    if all(r.row_key for r in rows):
        return [r.row_key for r in rows]
    copies = [dataclasses.replace(r) for r in rows]
    model.assign_row_keys(copies)
    return [c.row_key for c in copies]


# ---------------------------------------------------------------- 排版

class _Builder:
    """把一张任务单一页一页排出来。只做整数运算，不碰字体、不出文件。"""

    def __init__(self, task, conf: dict, fs: int, cols: list) -> None:
        self.task = task
        self.fs = fs
        self.cols = cols
        self.left = _MARGIN_X
        self.right = PAGE_W - _MARGIN_X
        self.bottom = PAGE_H - _MARGIN_BOTTOM
        self.lead = fs * 14 // 10                   # 抬头那几行的行距
        self.row_lead = fs * 13 // 10               # 表格里一行字的行距
        self.pad = fs * 4 // 10                     # 格子里字离格线多远
        self.row_min = _up(int(conf["layout"]["row_min_h"]) * _U)
        self.head_h = _up(3 * fs)                   # 表头那一行多高
        self.head_fs = fs * 9 // 10
        self.colors: dict = {}
        for item in flow_colors(task.flow, conf):
            self.colors.setdefault(str(item.get("name") or ""), str(item.get("color") or ""))
        self.pages: list = []
        self.page = None
        self.y = 0
        self.rows: dict = {}

    # ---- 小件

    def _base(self, top: int, lead: int, size: int) -> int:
        """一行字的基线：这一行从 `top` 起、高 `lead`，字号 `size`。"""
        return top + (lead - size) // 2 + size * 85 // 100

    def _text(self, x: int, y: int, text: str, size: int, **kw) -> None:
        self.page.texts.append(Text(x, y, text, size, **kw))

    def _pageno(self, base: int) -> None:
        self._text(self.right, base, "", self.fs, align="r", role="pageno", color=_LABEL)

    def _pageno_w(self) -> int:
        return _tw("第 00 / 00 页", self.fs)

    def _rule(self, y: int) -> None:
        self.page.lines.append((self.left, y, self.right, y, 60, _FRAME))

    # ---- 页

    def first_page(self) -> None:
        fs = self.fs
        self.page = PageLayout(index=0)
        self.pages.append(self.page)
        big = fs * 18 // 10
        title_h = _up(big * 13 // 10)
        base = self._base(_MARGIN_TOP, title_h, big)
        label = "生产任务单"
        self._text(self.left, base, label, fs, role="label", color=_LABEL)
        x = self.left + _tw(label, fs) + fs * 6 // 10
        self._text(x, base, " ".join(_clean(self.task.task_no).split()) or MISSING, big,
                   fit=self.right - self._pageno_w() - fs - x, role="task_no")
        self._pageno(base)
        self.y = _MARGIN_TOP + title_h
        self._rule(self.y)
        self.y += fs * 6 // 10

    def next_page(self) -> None:
        """续页：只印任务单号、产品名称、第几页。"""
        fs = self.fs
        self.page.end_y = self.y
        self.page = PageLayout(index=len(self.pages))
        self.pages.append(self.page)
        base = self._base(_MARGIN_TOP, self.lead, fs)
        head = "　".join(part for part in (" ".join(_clean(self.task.task_no).split()),
                                         " ".join(_clean(self.task.product).split())) if part) or MISSING
        room = self.right - self.left - self._pageno_w() - fs
        self._text(self.left, base, _clip(head, fs, room), fs, fit=room, role="cont")
        self._pageno(base)
        self.y = _MARGIN_TOP + self.lead
        self._rule(self.y)
        self.y += fs * 5 // 10

    # ---- 抬头

    def field_row(self, fields) -> None:
        """并排的几格（标签：值），一起占一段高；这一段不拆页。"""
        fs, lead = self.fs, self.lead
        total = self.right - self.left
        each = total // len(fields)
        blocks = []
        for i, (label, value) in enumerate(fields):
            x = self.left + each * i
            w = each if i < len(fields) - 1 else total - each * i
            shown = label + "："
            lw = _tw(shown, fs)
            lines = _wrap(value or MISSING, fs, w - lw - fs)
            blocks.append((x, lw, shown, label, lines, w - lw - fs))
        height = max(len(b[4]) for b in blocks) * lead
        if self.y + height > self.bottom:
            self.next_page()
            if self.y + height > self.bottom:
                raise _Unfit(HEAD_TOO_TALL)
        for x, lw, shown, label, lines, room in blocks:
            self._text(x, self._base(self.y, lead, fs), shown, fs, role="label", color=_LABEL)
            for k, line in enumerate(lines):
                self._text(x + lw, self._base(self.y + k * lead, lead, fs), line, fs, fit=room,
                           role="field:" + label)
        self.y += height

    def flow_field(self, label: str, value, role: str = "") -> None:
        """占满一行宽的一格：值逐行往下排，这一页排不下的续到下一页（标签位置印「（续）」）。"""
        fs, lead = self.fs, self.lead
        shown = label + "："
        lw = _tw(shown, fs)
        room = self.right - self.left - lw
        first = True
        for line in _wrap(value or MISSING, fs, room):
            if self.y + lead > self.bottom:
                self.next_page()
                self._text(self.left, self._base(self.y, lead, fs), "（续）", fs, role="label", color=_LABEL)
            elif first:
                self._text(self.left, self._base(self.y, lead, fs), shown, fs, role="label", color=_LABEL)
            first = False
            self._text(self.left + lw, self._base(self.y, lead, fs), line, fs, fit=room, role=role or "field:" + label)
            self.y += lead

    # ---- 表

    def _cell_lines(self, row) -> dict:
        """这一行各格印什么：{列 id: [一行行的字]}。数字一律 `model.num_text`，缺了印「未提供」。"""
        fs = self.fs
        widths = {c.id: c.x1 - c.x0 - 2 * self.pad for c in self.cols}
        seq = model.num_text(row.seq)
        return {
            "seq": [seq] if seq else [],
            "glass": _wrap(row.glass_no or MISSING, fs, widths["glass"]),
            "w": [model.num_text(row.width_mm) or MISSING],
            "h": [model.num_text(row.height_mm) or MISSING],
            "qty": [model.num_text(row.qty) or MISSING],
            "area": [model.num_text(row.area_m2) or MISSING],
            "req": _wrap(row.process_req, fs, widths["req"]),
            "cards": _wrap(model.cards_said(row.flow_cards()), fs, widths["cards"]),
        }

    def _row_height(self, cells: dict) -> int:
        n = max([1] + [len(lines) for lines in cells.values()])
        return max(self.row_min, _up(n * self.row_lead + 2 * self.pad))

    def _table_head(self) -> None:
        """这一页的表头（每页重复）。"""
        page, top = self.page, self.y
        page.table_top = top
        page.fills.append((self.left, top, self.right, top + self.head_h, _HEAD_FILL))
        for col in self.cols:
            mid = (col.x0 + col.x1) // 2
            if col.step:
                color = self.colors.get(col.step, "")
                if color:
                    page.fills.append((col.x0, top, col.x1, top + _STRIP_H, color))
                room = col.x1 - col.x0 - 3 * _U
                lines, size = _head_lines(col.title, self.head_fs, room)
                lead = size * 12 // 10
                y0 = top + _STRIP_H + (self.head_h - _STRIP_H - len(lines) * lead) // 2
                for k, line in enumerate(lines):
                    self._text(mid, self._base(y0 + k * lead, lead, size), line, size, align="c", fit=room,
                               role="head:" + col.id)
            else:
                self._text(mid, self._base(top, self.head_h, self.head_fs), col.title, self.head_fs, align="c",
                           fit=col.x1 - col.x0 - 2 * _U, role="head:" + col.id)
        self.y = top + self.head_h

    def _table_grid(self) -> None:
        """这一页的格线：表头与各行的横线、各列的竖线、外框。"""
        page = self.page
        if page.table_top < 0:
            return
        top, end = page.table_top, self.y
        for y in [top + self.head_h] + [span[2] for span in page.spans[:-1]]:
            if y < end:
                page.lines.append((self.left, y, self.right, y, 40, _GRID))
        first_check = next((c.x0 for c in self.cols if c.step), None)
        for col in self.cols[1:]:
            heavy = col.x0 == first_check
            page.lines.append((col.x0, top, col.x0, end, 80 if heavy else 40, _FRAME if heavy else _GRID))
        page.boxes.append((self.left, top, self.right, end, 80, _FRAME))

    def _place_row(self, row, key: str, cells: dict, height: int) -> None:
        page, fs = self.page, self.fs
        y0, y1 = self.y, self.y + height
        page.spans.append([key, y0, y1])
        checks: dict = {}
        dwg = None
        for col in self.cols:
            if col.step:
                checks[col.step] = [col.x0, y0, col.x1, y1]
                continue
            if col.id == _COL_DWG[0]:
                # 每一行都留这一格、印一个空方框：哪一行对上了图纸由清单的 `drawings` 说（排单的人指定、按编号对上的行
                # 加工要求里没有图号），客户端给对上了的那几格画上记号、点它跳到图纸页。页上不印字——对图变了不用重排这一页。
                side = min(col.x1 - col.x0, self.row_min) - 6 * _U
                cx, cy = (col.x0 + col.x1) // 2, (y0 + y1) // 2
                dwg = [cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side]
                page.boxes.append((dwg[0], dwg[1], dwg[2], dwg[3], 70, _FRAME))
                continue
            lines = cells.get(col.id) or []
            room = col.x1 - col.x0 - 2 * self.pad
            top = y0 + (height - len(lines) * self.row_lead) // 2
            left_aligned = col.id in ("glass", "req", "cards")
            x = col.x0 + self.pad if left_aligned else (col.x0 + col.x1) // 2
            for k, line in enumerate(lines):
                self._text(x, self._base(top + k * self.row_lead, self.row_lead, fs), line, fs,
                           align="l" if left_aligned else "c", fit=room, role="cell:" + col.id)
        if key not in self.rows:                     # 行键撞了（来源数据的毛病）只认第一行
            self.rows[key] = {"page": page.index, "y0": y0, "y1": y1, "cells": checks, "dwg": dwg}
        self.y = y1

    def table(self, rows: list, keys: list) -> None:
        laid = []
        for row in rows:
            cells = self._cell_lines(row)
            laid.append((cells, self._row_height(cells)))
        self.y += self.fs * 6 // 10
        need = self.head_h + (laid[0][1] if laid else 0)
        if self.y + need > self.bottom:
            self.next_page()
        if self.y + need > self.bottom:
            raise _Unfit(ROW_TOO_TALL.format(n=1))
        self._table_head()
        for n, (row, key, (cells, height)) in enumerate(zip(rows, keys, laid), start=1):
            if self.y + height > self.bottom:
                self._table_grid()
                self.next_page()
                if self.y + self.head_h + height > self.bottom:
                    raise _Unfit(ROW_TOO_TALL.format(n=n))
                self._table_head()
            self._place_row(row, key, cells, height)
        self._table_grid()
        self.page.end_y = self.y


def layout(task, conf=None) -> Layout:
    """纯排版：算出每页画什么、各行各格在哪。不碰字体、不出文件；排不下时 `ok=False`、`said` 是原因。"""
    conf = conf or settings()
    out = Layout()
    steps = _steps(task.flow)
    grid = _columns(steps, conf["layout"])
    if grid is None:
        out.said = TOO_MANY_STEPS.format(n=len(steps))
        return out
    fs, cols = grid
    rows = list(task.rows or ())
    b = _Builder(task, conf, fs, cols)
    try:
        b.first_page()
        b.field_row([("客户", task.customer), ("项目", task.project)])
        b.flow_field("产品名称", task.product)
        b.field_row([("交货日期", task.delivery_date), ("包装", task.packaging), ("质量等级", task.quality)])
        b.flow_field("工艺流程", " > ".join(" ".join(_clean(s).split()) for s in task.flow if str(s).strip()))
        b.flow_field("备注", task.remark, role="remark")
        b.table(rows, _row_keys(rows))
    except _Unfit as exc:
        out.said = str(exc)
        return out
    cols_geo = [[c.id, c.x0, c.x1] for c in cols]
    total = len(b.pages)
    for page in b.pages:
        for t in page.texts:
            if t.role == "pageno":
                t.text = f"第 {page.index + 1} / {total} 页"
        has_table = page.table_top >= 0
        page.geometry = {"v": LAYOUT_VERSION, "p": page.index, "w": PAGE_W, "h": PAGE_H,
                         "header_h": page.table_top if has_table else page.end_y,
                         "cols": cols_geo if has_table else [],
                         "rows": [list(span) for span in page.spans]}
        page.key = model.sheet_page_key(page.geometry)
    out.ok, out.font, out.steps, out.cols = True, fs, steps, cols_geo
    out.pages, out.rows = b.pages, b.rows
    return out


# ---------------------------------------------------------------- 出图

def cjk_font() -> str:
    """能用来排任务单页的中文字体名（已注册进 reportlab）；没有回空串。

    只认 `pdf_cn` 注册上的真 TTF：它退到内置 CID 字体（不嵌进 PDF，pdfium 渲出来是空白或方框）时当没有。"""
    try:
        from bll.formats import pdf_cn

        name, _said = pdf_cn.register_cjk_font()
    except Exception:  # noqa: BLE001 - 注册不上就是没有
        _LOG.exception("车间：注册中文字体出错")
        return ""
    return name if name == pdf_cn.FONT_NAME else ""


def _stopped(should_stop) -> bool:
    try:
        return bool(should_stop and should_stop())
    except Exception:  # noqa: BLE001 - 回调坏了不当成停
        return False


def _rgb(color: str) -> tuple:
    text = str(color or "").lstrip("#")
    try:
        return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return (0.0, 0.0, 0.0)


def _pdf_bytes(lay: Layout, font: str, title: str, should_stop):
    """排版对象 → 内存里的 PDF。停了交回 None。"""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(lay.w / 100.0, lay.h / 100.0))
    try:
        c.setTitle(str(title or ""))
    except Exception:  # noqa: BLE001 - 元数据写不进去不影响出图
        pass
    height = lay.h
    for page in lay.pages:
        if _stopped(should_stop):
            return None
        for x0, y0, x1, y1, color in page.fills:
            c.setFillColorRGB(*_rgb(color))
            c.rect(x0 / 100.0, (height - y1) / 100.0, (x1 - x0) / 100.0, (y1 - y0) / 100.0, stroke=0, fill=1)
        for x0, y0, x1, y1, width, color in page.lines:
            c.setStrokeColorRGB(*_rgb(color))
            c.setLineWidth(width / 100.0)
            c.line(x0 / 100.0, (height - y0) / 100.0, x1 / 100.0, (height - y1) / 100.0)
        for x0, y0, x1, y1, width, color in page.boxes:
            c.setStrokeColorRGB(*_rgb(color))
            c.setLineWidth(width / 100.0)
            c.rect(x0 / 100.0, (height - y1) / 100.0, (x1 - x0) / 100.0, (y1 - y0) / 100.0, stroke=1, fill=0)
        for t in page.texts:
            if not t.text:
                continue
            size = t.size / 100.0
            real = stringWidth(t.text, font, size)
            room = t.fit / 100.0
            if t.fit > 0 and real > room > 0:        # 这台电脑的字体比宽度模型宽：这一段缩小字号放进去
                size *= room / real
                real = room
            x = t.x / 100.0
            if t.align == "c":
                x -= real / 2.0
            elif t.align == "r":
                x -= real
            c.setFillColorRGB(*_rgb(t.color))
            c.setFont(font, size)
            c.drawString(x, (height - t.y) / 100.0, t.text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _scale(w_pt: float, h_pt: float, conf: dict) -> float:
    """每点几像素：照 `sheet_dpi`，最长边不超过 `max_px`，并让最长边正好落在整像素上（页图与页的换算不带零头）。"""
    longest = max(float(w_pt), float(h_pt), 1.0)
    want = min(longest * float(conf["sheet_dpi"]) / 72.0, float(conf["max_px"]))
    return (max(1, int(want)) - 0.02) / longest


def _png_pages(data: bytes, lay: Layout, conf: dict, should_stop):
    """PDF → 每页一张 PNG：[(PNG 字节, (图宽, 图高))]。停了交回 None。

    pdfium 的每一句都在锁里、页与文档在锁里显式关；看停不停、PNG 编码在锁外（`pdfium_guard` 文件头的规矩）。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    scale = _scale(lay.w / 100.0, lay.h / 100.0, conf)
    out: list = []
    with pdfium_guard.held():
        doc = pdfium.PdfDocument(data)
    try:
        for i in range(len(lay.pages)):
            if _stopped(should_stop):
                return None
            with pdfium_guard.held():
                pdf_page = doc[i]
                try:
                    image = pdfium_guard.render_pil(pdf_page, scale=scale)
                finally:
                    pdfium_guard.close_quietly(pdf_page)
            if image.mode != "RGB":
                image = image.convert("RGB")
            buf = io.BytesIO()
            image.save(buf, format="PNG", optimize=True)
            out.append((buf.getvalue(), (int(image.size[0]), int(image.size[1]))))
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)
    return out


def _pt(value: int) -> float:
    return round(int(value) / 100.0, 2)


def _rect_pt(rect):
    return [_pt(v) for v in rect] if rect else None


def render(task, *, conf=None, should_stop=None) -> SheetPages:
    """把一张任务单排成页图：排版 → reportlab 出 PDF（内存里）→ pdfium 渲成 PNG → 留在本机（`pages.keep_local`）。

    不抛：排不下、没有字体、画不出来、存不进去都是 `ok=False` + `said`；`should_stop()` 为真就停，`stopped=True`、一页都不留。"""
    conf = conf or settings()
    out = SheetPages()
    if _stopped(should_stop):
        out.stopped = True
        return out
    lay = layout(task, conf)
    if not lay.ok:
        out.said = lay.said
        return out
    font = cjk_font()
    if not font:
        out.said = NO_FONT
        return out
    try:
        import pypdfium2  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        out.said = NO_RENDERER
        return out
    from bll import errtext

    try:
        data = _pdf_bytes(lay, font, task.task_no, should_stop)
        images = _png_pages(data, lay, conf["render"], should_stop) if data is not None else None
    except Exception as exc:  # noqa: BLE001 - 画坏了说原因，原文进日志
        _LOG.exception("车间：任务单页 %s 画不出来", task.task_no)
        out.said = DRAW_FAILED.format(why=errtext.said(exc))
        return out
    if images is None or _stopped(should_stop):
        out.stopped = True
        return out
    pages: list = []
    try:
        for page, (png, px) in zip(lay.pages, images):
            pages.append(PageOut(key=page.key, sha=page_store.keep_local(png), w=_pt(lay.w), h=_pt(lay.h), px=px))
    except OSError as exc:
        out.said = KEEP_FAILED.format(why=errtext.said(exc))
        return out
    out.ok = True
    out.pages = pages
    out.rows = {key: {"page": geo["page"], "y0": _pt(geo["y0"]), "y1": _pt(geo["y1"]),
                      "cells": {step: _rect_pt(rect) for step, rect in geo["cells"].items()},
                      "dwg": _rect_pt(geo["dwg"])}
                for key, geo in lay.rows.items()}
    return out


# ---------------------------------------------------------------- 写进清单的那两段

def manifest_pages(out: SheetPages) -> list:
    """清单里的 `pages`：[{"key", "sha", "w", "h", "px": [图宽, 图高]}]。"""
    return [{"key": p.key, "sha": p.sha, "w": p.w, "h": p.h, "px": [int(p.px[0]), int(p.px[1])]} for p in out.pages]


def manifest_rows(task, out: SheetPages) -> list:
    """清单里的 `rows`，照任务单上的先后（结构见 `manifest.py` 文件头）。`drawings` 先空着，由对图那一步填。"""
    rows = list(task.rows or ())
    got: list = []
    seen = set()
    for row, key in zip(rows, _row_keys(rows)):
        geo = out.rows.get(key)
        if geo is None or key in seen:
            continue
        seen.add(key)
        got.append({"key": key, "seq": row.seq, "glass_no": row.glass_no, "w": row.width_mm, "h": row.height_mm,
                    "qty": row.qty, "cards": row.flow_cards(), "card_text": row.flow_card_text,
                    "refs": [str(r) for r in row.drawing_refs],
                    "page": geo["page"], "y0": geo["y0"], "y1": geo["y1"],
                    "cells": {step: list(rect) for step, rect in geo["cells"].items()},
                    "dwg": list(geo["dwg"]) if geo["dwg"] else None, "drawings": []})
    return got
