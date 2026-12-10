# -*- coding: utf-8 -*-
"""图纸上的粘附框（副框）画在玻璃的哪几条边上（2026-11-03）。

用户：「现在对于粘附框的识别依旧很差，应当所有格式的聊天记录里面如果提到了粘附框和价格时就应该自动计算。」
当天那一单（山东友玻 · 井字峪S8）料单每一行写「粘附框见图BL-Z101」、聊天里「友玻粘附框你还没给他报价 / 四十五一米」，
**哪几条边粘框一个字都没写，画在图上**：BL-Z101 那张图里副框（LT010-J01）是贴着玻璃上下两条边画的两条细长框，
员工按两条宽算 153 米（用户确认「153米是对的」）；比对组组8 的图三、图七同样只画在顶上一条宽边上。原先程序只认字
（「四周」「双宽」），图上画的一律交给人在确认窗里填米数。

**怎么认**（几何，确定性；参数在 config/dwg.yaml 的 `frame_strips` 段，代码层同缺省）：
- 玻璃轮廓 = 闭合的、横平竖直的四边形多段线（LWPOLYLINE / POLYLINE）。里面套着一个不小的矩形的（两边都不小于它的
  `region_frac`，又不是同一片画成的里外两道线）是图框、不是玻璃——它只拿来圈这张图的字。
- 粘框的边 = 轮廓里贴着某一条边、和它平行的长线（不短于那条边的 `min_len_frac`），离那条边不超过垂直方向边长的
  `max_offset_frac`，而且**至少 `min_lines` 条离边不一样远**（一条细长框有里外两道边线；只有一道线的多半是别的东西）。
  轮廓自己的边、套在里面的那一圈（两边都不小于 `inset_outline_frac`，间隔条 / 里圈）不算。
- 横着的边是宽、竖着的是高（「玻璃正面」那一张图本来就是这么摆的）。
- 这张图叫什么：图框里「图 号：」右边那一格、图框块属性里的图号、「…加工图三」这种图名（连同它末尾的「图三」），
  外加只在这一张图里出现的编号样子的字（T-BL-01 这种）。同一份图纸里几张图都有的字（LT010-J01 这种型材代号）不算。
- 图里写着副框 / 附框的，记一笔 `named`；转合同那边只用「这张图写着副框、或者料单 / 聊天里提副框的那一行点了它的名」的图。

**不读的、说在明处**：轮廓要是闭合多段线（四条 LINE 拼的、带圆弧的不认）；斜着画的不认；块（INSERT）里画的框不认；
一张图里几片玻璃画法不一样就当这张图说不清。样本只有友玻这一家绘图室（组8、井字峪S8 两份），产出恒要人核。
"""
from __future__ import annotations

import bisect
import logging
import re
import unicodedata
from dataclasses import dataclass, field

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor, dwg_params, is_axis_rect, poly_points, xy

log = logging.getLogger(__name__)

_DEFAULTS: dict = {
    # 贴边的线不短于那条边的这个比例才算一条框（真图 86%～96%）
    "min_len_frac": 0.6,
    # 离那条边不超过垂直方向边长的这个比例（真图 2.8%～8.4%）
    "max_offset_frac": 0.15,
    # 一条框至少有这么多道离边不一样远的线（细长框的里外两道边线）
    "min_lines": 2,
    # 套在轮廓里、两边都不小于它这个比例的闭合矩形是里圈（间隔条 / 同一片的里外两道线），它的边不算框
    "inset_outline_frac": 0.6,
    # 里面套着一个两边都不小于它这个比例的矩形（又不是里圈）：这是图框，不是玻璃
    "region_frac": 0.15,
    # 一份图纸里最多看这么多个闭合矩形（再多就是大总图，不读，说一句）
    "max_rects": 3000,
}

#: 副框 / 附框 / 粘附框（「付框」是聊天里常见的错字）。`bll/formats/frame_text` 用同一份
FRAME_WORD_RE = re.compile(r"附框|副框|付框")
#: 「…加工图三」「图4」「图 B」这种图名：整条与末尾那一截「图X」都是这张图的名字
_FIG_TITLE_RE = re.compile(r"图\s*([0-9A-Za-z]{1,4}|[一二三四五六七八九十]{1,3})$")
#: 「图号」那一格的标签（「图 号：」「图号:」）
_NO_LABEL_RE = re.compile(r"^图\s*号\s*[:：]?\s*(.*)$")
#: 编号样子的字：有字母也有数字，不带「+」（配置），不太长
_CODE_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9\-_./]{3,20}$")


def load_params(overrides: dict | None = None) -> dict:
    return dwg_params("frame_strips", _DEFAULTS, overrides)


def norm_label(text: str) -> str:
    """比名字用的写法：NFKC、去空白、大写。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()


@dataclass
class FrameFigure:
    """一张画着粘框的图。"""

    name: str = ""                                  # 给人看的名字（图号或图名）
    labels: tuple[str, ...] = ()                    # 比名字用的写法（`norm_label`）
    n_w: int = 0                                    # 粘框的宽边几条（横着的边）
    n_h: int = 0                                    # 粘框的高边几条（竖着的边）
    named: bool = False                             # 图里写着副框 / 附框
    clear: bool = True                              # 这张图里几片玻璃画法一样（不一样就说不清）
    space: str = "Model"


@dataclass
class FrameStrips:
    figures: list[FrameFigure] = field(default_factory=list)
    note: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.figures)


@dataclass
class _Rect:
    box: tuple[float, float, float, float]
    owner: int

    @property
    def w(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def h(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def area(self) -> float:
        return self.w * self.h


def _inside(inner, outer, tol: float) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def _poly_segments(e, owner: int, out: list) -> None:
    """多段线的直线段（带弧的那一段不要）。"""
    t = e.dxftype()
    try:
        if t == "LWPOLYLINE":
            pts = [(xy(e, (p[0], p[1])), float(p[2] or 0.0)) for p in e.get_points("xyb")]
            closed = bool(e.closed)
        elif t == "POLYLINE":
            if not e.is_2d_polyline:
                return
            pts = [(xy(e, (v.dxf.location.x, v.dxf.location.y)), float(v.dxf.get("bulge", 0.0) or 0.0))
                   for v in e.vertices]
            closed = bool(e.is_closed)
        else:
            return
    except Exception:                              # noqa: BLE001 - 畸形多段线跳过
        return
    n = len(pts)
    for i in range(n if closed else n - 1):
        (a, bulge), (b, _b2) = pts[i], pts[(i + 1) % n]
        if abs(bulge) < 1e-9:
            out.append((a, b, owner))


def _texts(layout) -> list[tuple[str, float, float, float]]:
    """(原文, x, y, 字高)：TEXT / MTEXT / 块属性。"""
    out = []
    for e in layout:
        t = e.dxftype()
        try:
            if t in ("TEXT", "MTEXT"):
                s = mtext_plain(e) if t == "MTEXT" else strip_text_codes(str(e.dxf.text or ""))
                at = anchor(e)
                if s.strip() and at is not None:
                    h = float(e.dxf.get("char_height" if t == "MTEXT" else "height", 0.0) or 0.0)
                    out.append((s.strip(), at[0], at[1], h))
            elif t == "INSERT":
                for a in e.attribs:
                    s = strip_text_codes(str(a.dxf.text or ""))
                    at = anchor(a)
                    if s.strip() and at is not None:
                        out.append((s.strip(), at[0], at[1], float(a.dxf.get("height", 0.0) or 0.0)))
        except Exception:                          # noqa: BLE001 - 坏实体跳过
            continue
    return out


def read_frame_strips(doc, sheets=None, *, params: dict | None = None) -> FrameStrips:
    """一份图纸（ezdxf 文档）上画着粘框的那几张图。读不出不抛：回一个空的、`note` 写原因。"""
    p = load_params(params)
    out = FrameStrips()
    try:
        layouts = list(doc.layouts)
    except Exception:                              # noqa: BLE001
        return out
    for layout in layouts:
        try:
            _read_layout(layout, sheets, p, out)
        except Exception:                          # noqa: BLE001 - 附加的一步，读坏了别拖累整张图
            log.exception("frame_strips：读 %s 失败", getattr(layout, "name", ""))
    _keep_unique_labels(out)
    return out


def _read_layout(layout, sheets, p: dict, out: FrameStrips) -> None:
    space = getattr(layout, "name", "Model")
    segs: list = []
    rects: list[_Rect] = []
    for owner, e in enumerate(layout):
        t = e.dxftype()
        if t == "LINE":
            try:
                segs.append((xy(e, e.dxf.start), xy(e, e.dxf.end), owner))
            except Exception:                      # noqa: BLE001
                continue
        elif t in ("LWPOLYLINE", "POLYLINE"):
            _poly_segments(e, owner, segs)
            pts = poly_points(e)
            if pts and is_axis_rect(pts):
                xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                box = (min(xs), min(ys), max(xs), max(ys))
                if box[2] > box[0] and box[3] > box[1]:
                    rects.append(_Rect(box, owner))
    if not rects or not segs:
        return
    if len(rects) > int(p["max_rects"]):
        out.note = f"图上闭合的矩形有 {len(rects)} 个，超过 {int(p['max_rects'])} 个，没认粘框画在哪几条边。"
        return
    # 只留横平竖直的线段，按左端 x 排好，按 x 范围挑一个轮廓里的线
    flat = []
    for a, b, owner in segs:
        if abs(a[1] - b[1]) <= 1e-6 * max(1.0, abs(a[0] - b[0])) or abs(a[0] - b[0]) <= 1e-6 * max(1.0, abs(a[1] - b[1])):
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            flat.append((x0, y0, x1, y1, owner))
    flat.sort()
    left = [s[0] for s in flat]
    texts = _texts(layout)
    sheet_rects = [(s.rect, s) for s in (getattr(sheets, "sheets", None) or []) if getattr(s, "space", "Model") == space]

    rects.sort(key=lambda r: r.box[0])
    starts = [r.box[0] for r in rects]
    by_region: dict[tuple, list] = {}
    for r in rects:
        tol = 0.002 * max(r.w, r.h)
        inner = [q for q in rects[bisect.bisect_left(starts, r.box[0] - tol):bisect.bisect_right(starts, r.box[2] + tol)]
                 if q is not r and q.area < r.area and _inside(q.box, r.box, tol)]
        insets = {q.owner for q in inner
                  if q.w >= p["inset_outline_frac"] * r.w and q.h >= p["inset_outline_frac"] * r.h}
        if any(q.owner not in insets and q.w >= p["region_frac"] * r.w and q.h >= p["region_frac"] * r.h
               for q in inner):
            continue                                # 里面套着一张不小的图：这是图框
        sides = _marked_sides(r, flat, left, insets, p)
        if not any(sides.values()):
            continue
        if any(q.area > r.area and _inside(r.box, q.box, 0.002 * max(q.w, q.h))
               and r.w >= p["inset_outline_frac"] * q.w and r.h >= p["inset_outline_frac"] * q.h
               for q in rects):
            continue                                # 它是另一圈的里圈（同一片画成里外两道线）：算外圈那一个
        n_w = int(sides["top"]) + int(sides["bottom"])
        n_h = int(sides["left"]) + int(sides["right"])
        region = _region_of(r, rects, sheet_rects)
        by_region.setdefault(region, []).append((n_w, n_h))
    for region, marks in by_region.items():
        inside = [t for t in texts if region[0] <= t[1] <= region[2] and region[1] <= t[2] <= region[3]]
        name, titles, codes = _names(inside, region, sheet_rects)
        fig = FrameFigure(name=name, labels=tuple(titles), space=space,
                          named=any(FRAME_WORD_RE.search(t[0]) for t in inside))
        fig._codes = codes                         # type: ignore[attr-defined]  只在本模块里挑唯一的编号用
        kinds = set(marks)
        if len(kinds) == 1:
            fig.n_w, fig.n_h = marks[0]
        else:
            fig.clear = False
        out.figures.append(fig)


def _marked_sides(r: _Rect, flat: list, left: list, skip: set, p: dict) -> dict[str, bool]:
    x0, y0, x1, y1 = r.box
    tol = 0.002 * max(r.w, r.h)
    offsets: dict[str, list[float]] = {"top": [], "bottom": [], "left": [], "right": []}
    hi = bisect.bisect_right(left, x1 + tol)
    lo = bisect.bisect_left(left, x0 - tol)
    for sx0, sy0, sx1, sy1, owner in flat[lo:hi]:
        if owner == r.owner or owner in skip:
            continue
        if sx1 > x1 + tol or sy0 < y0 - tol or sy1 > y1 + tol:
            continue
        if sy1 - sy0 <= tol and sx1 - sx0 >= p["min_len_frac"] * r.w:       # 横线
            y = (sy0 + sy1) / 2
            side, d = ("bottom", y - y0) if y - y0 < y1 - y else ("top", y1 - y)
            if tol < d <= p["max_offset_frac"] * r.h:
                offsets[side].append(d)
        elif sx1 - sx0 <= tol and sy1 - sy0 >= p["min_len_frac"] * r.h:     # 竖线
            x = (sx0 + sx1) / 2
            side, d = ("left", x - x0) if x - x0 < x1 - x else ("right", x1 - x)
            if tol < d <= p["max_offset_frac"] * r.w:
                offsets[side].append(d)
    out = {}
    for side, ds in offsets.items():
        distinct: list[float] = []
        for d in sorted(ds):
            if not distinct or d - distinct[-1] > tol:
                distinct.append(d)
        out[side] = len(distinct) >= int(p["min_lines"])
    return out


def _region_of(r: _Rect, rects: list[_Rect], sheet_rects: list) -> tuple:
    """圈这张图的字用的范围：套着它的最小的图框；没有就用切出来的小图；都没有就把轮廓往外放一半。"""
    tol = 0.002 * max(r.w, r.h)
    around = [q for q in rects if q.area > r.area * 1.5 and _inside(r.box, q.box, tol)]
    if around:
        return min(around, key=lambda q: q.area).box
    for rect, _s in sheet_rects:
        if _inside(r.box, rect, tol):
            return tuple(rect)
    pad = 0.5 * max(r.w, r.h)
    x0, y0, x1, y1 = r.box
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def _names(inside: list, region: tuple, sheet_rects: list) -> tuple[str, list[str], list[str]]:
    """(给人看的名字, 这张图的名字（比的写法）, 编号样子的字（要唯一才算）)。"""
    titles: list[str] = []
    shown = ""
    for rect, sheet in sheet_rects:
        if tuple(rect) == tuple(region):
            for key in ("图号", "图名"):
                v = str((getattr(sheet, "fields", {}) or {}).get(key, "") or "").strip()
                if v and (key == "图号" or _FIG_TITLE_RE.search(v)):
                    titles.append(norm_label(v))
                    shown = shown or v
    for text, x, y, h in inside:
        m = _NO_LABEL_RE.match(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)))
        if not m:
            continue
        value = m.group(1).strip()
        if not value:
            # 「图 号：」与图号是两条字：取同一行、在它右边最近的那一条
            row = [(tx - x, t) for t, tx, ty, th in inside
                   if tx > x and abs(ty - y) <= 0.8 * max(h, th, 1e-9) and not _NO_LABEL_RE.match(norm_label(t))]
            value = min(row)[1].strip() if row else ""
        if value:
            titles.append(norm_label(value))
            shown = shown or value
    for text, _x, _y, _h in inside:
        s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
        m = _FIG_TITLE_RE.search(s)
        if m and len(s) <= 20 and "+" not in s:
            titles.append(norm_label(s))
            titles.append(norm_label("图" + m.group(1)))
            shown = shown or s
    codes = [norm_label(t[0]) for t in inside if _CODE_RE.match(norm_label(t[0]))]
    return shown, list(dict.fromkeys(titles)), list(dict.fromkeys(codes))


def _keep_unique_labels(out: FrameStrips) -> None:
    """编号样子的字只在一张图里出现才当这张图的名字（LT010-J01 这种型材代号几张图都有）。"""
    seen: dict[str, int] = {}
    for fig in out.figures:
        for c in getattr(fig, "_codes", ()):
            seen[c] = seen.get(c, 0) + 1
    for fig in out.figures:
        extra = [c for c in getattr(fig, "_codes", ()) if seen.get(c) == 1 and c not in fig.labels]
        fig.labels = tuple(fig.labels) + tuple(extra)
        fig.name = fig.name or (extra[0] if extra else "")
        try:
            del fig._codes                         # type: ignore[attr-defined]
        except AttributeError:
            pass
