# -*- coding: utf-8 -*-
"""矢量图纸 PDF 上的每一片玻璃：轮廓、异形、外形尺寸（2026-10-28 比对组组9）。

**为什么要有这个**：用户报「整理功能里面对于 pdf 的识别有问题。首先没法识别 pdf 的图纸，也不能识别图纸上的标注。
然后异形玻璃不能识别。最后有可能存在数字过小识别不到的问题」。组9 的两份 PDF 是 CAD 打出来的玻璃大样图：
文字层里只有编号（B-1）、块数（「1」「块」两个对象）与玻璃配置，**尺寸标注全是线条描出来的数字**（SHX 字体炸开），
还有的竖着写、有的倒着写（B-2 左边那个倒着读是「6089」，其实是 6803）；第 1 页一个数字只有 4 pt 高。
原先整理页对矢量图纸 PDF 只把文字层交给模型，模型看不到一个尺寸、也看不到哪片是异形，出来的合同高宽全空。

**分工（铁律 1）**——能算的全由程序做，模型只认字：
1. 程序从 pdfium 读出每个对象的线段与曲线（应用对象矩阵与 `/Rotate`，坐标是人看到的方向、y 向上、单位 pt，
   口径同 `pdf_vector.read_page`）；
2. **轮廓**：所有线段与曲线按端点相接连成图，去掉挂在外面的枝，按平面图的面找出围着编号文字的最小那一圈
   （同一片的直边与圆弧常是好几个对象，靠端点相接才拼得起来）；
3. **异形**：轮廓上有不算小的曲线、或者不是四条直边四个直角，就是异形（小圆角、小缺口不算）；
4. **编号与块数**：文字层里像玻璃编号的、「1」「块」挨着的（`features` 段的 `label_pattern` / `qty_pattern`）；
5. **尺寸标注**：线条描出来的字按大小与远近聚成一块块（一块是一个数），每块找它贴着的那条尺寸线
   （平行、离得近）——尺寸线是曲线的是弧长标注，不当高宽；按「字在尺寸线的哪一边」把那一块转正，
   裁下来放大（一个字 `glyph_px` 像素高，第 1 页 4 pt 的字也看得清）交给视觉模型**只认数字**；
   文字层里本来就是数字的那几个不用问模型；
6. **核对**：每条标注的数 ÷ 它那条尺寸线的长度应当是同一个比例（CAD 按比例出图）。程序找出大多数标注
   对得上的那个比例，对不上的转 180° 换强一档再认一次；还对不上：两次认的一样就按标注（人改过的标注）、
   不一样就按比例量出来的数，都说一句。**定不出比例（对得上的不到 `min_agree` 条）就一个尺寸都不用**；
7. **高与宽**：一片的高 = 挂在它身上的竖向标注里最大的那个，宽 = 横向的最大那个（员工合同就是这么写的：
   B-1 左 6890、右 6816 写 6890；B-6 顶上那道弧长 1410 不算、写底边 1400）；没有标注的那一向
   按比例量那一向最长的直边，说一句。

**2026-11-16 补的：每一片具体是什么形、弧边的半径弧长**（原先 PDF 上只判「矩形 / 异形」）：
8. PDF 里的弧边是贝塞尔曲线。落在同一段圆弧上的认回圆心与半径（`shapes.fit_arc`：离三点圆不超过 0.1 pt 与半径万分之四里大的那个；
   椭圆弧、随手拉的样条落不上，照「带曲线边」说、不报假半径），整圈交给 `shapes.describe` 认（拱形 / 圆形 / 梯形 / 平行四边形…，
   与 DWG 那条路同一份认法）；整圈都是曲线、落在一个正放椭圆上的是椭圆形（`_ellipse_of`）。写进 `Figure.kind` / `shape_text`；
9. 尺寸**按第 6 步定下的比例量、取整到毫米**——比例本身差着千分之几，弧越平半径越是约数（清单标题里说明）；
   没定比例的只说是什么形、不给数。真图（组9）上量出来的弧长 1410 与图上印的弧长标注一毫米不差，底边 1401 / 1398 对标注的 1400；
10. 文字层里**写成字的**「R3340」「Ø1200」「弧长1570」读成那一片的 `curve_dims`（`features` 段的 `curve_note_patterns`），
    不再被当成玻璃编号；挨不上哪一片的进 `FeatureIndex.loose_dims`。认出来的**弧长标注**（尺寸线是曲线的、模型标了小弧线的）
    要和那一片某条弧边按比例量的长对得上才收（`_attach_curve_marks`）。
**认不了的**：描出来的「R3340」（字炸成了线条：认字那一步只认数）、沿着弧斜着写的弧长数字（`_as_number` 只收横排竖排的）——
这两种的半径 / 弧长看「具体形状与尺寸」里按比例量的那个数。

产出是 `features.FeatureIndex`（一片一个 `Figure`，`shape` 写「异形」「矩形」），交给整理页的转换
（`content._read_pdf` 接进正文与 `Content.features`，`ai_form._apply_drawing_features` 按编号并进逐片行）。
**恒「未经核对」**——样本只有组9 这一家绘图室。读不了、认不成都不抛，原因写进 `FeatureIndex.flags`。

认数字那一步要花一次视觉模型（一页一两次调用）：只有调用方要（`read_dims=True`，整理页、明言AI 读文件）
且视觉模型能用时才问；认过的按文件内容存在 `<data_root>/cache/pdf_figures/`，同一份文件再转不再问。
参数在 `config/dwg.yaml` 的 `pdf_figures` 段，代码层同缺省（升级机器读不到新增段那个坑）。
零 Qt、不读库（铁律 9）；pdfium 的每一句都在 `pdfium_guard.held()` 里。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from bll.dwg import shapes
from bll.dwg.features import Figure, FeatureIndex
from bll.dwg.geom import dwg_params
from bll.numfmt import fmt_num

_DEFAULTS: dict = {
    # 端点相接的容差（pt）：CAD 打出来的 PDF 坐标有小数点后几位的出入
    "snap_pt": 0.3,
    # 一页超过这么多对象不读（太密的图纸，读了也拼不出几片）
    "max_objects": 60000,
    # 一份 PDF 最多读几页
    "max_pages": 20,
    # 裁下来给模型认的数字放到一个字多高（像素）。第 1 页 4 pt 的字照这个放大
    "glyph_px": 44,
    # 一次问模型最多几块
    "read_batch": 30,
    # 一页最多问几块数字（太多的不是大样图）
    "max_numbers": 400,
    # 大家对得上同一个比例的相对容差（定比例用）
    "scale_tol": 0.004,
    # 定了比例之后，每条标注的数与按比例量出来的允许差多少：毫米数与这条标注的这个比例取大的。
    # 组9 两份真图纸上最多差 2.2 毫米（图本身画得就有这点出入）；十位上认错一位就差 10 毫米
    "dim_tol_mm": 3.0,
    "dim_tol_ratio": 0.0005,
    # 至少几条标注对得上同一个比例才算定了比例；定不出就一个尺寸都不用
    "min_agree": 3,
    # 轮廓上的曲线弦长不超过短边的这个比例算小圆角 / 小缺口，不算异形
    "small_curve_frac": 0.08,
}

#: 认过的数字存盘的版本：认法（聚块、转正、提示词）改了加一，老的作废
READ_VERSION = 1

#: 给模型的那一句（只给模型看，铁律 12 不在射程里）
_PROMPT = """图里从上到下排着 {n} 行，每行左边的红色数字是编号，右边是从一张 CAD 图纸上裁下来的一小块，多半是一个尺寸标注的数字。
请逐行照抄右边那一块上的数字，不要抄红色编号。

只输出一个 JSON：{{"t": {{"1": "第1行", "2": "第2行", ...}}}}，编号一个都不能少。
规则：
1. 只抄数字（有小数点照抄），看不清的照你看到的样子抄，不猜、不补、不编。
2. 数字上方有一道小弧线（弧长标注）的，在数字前面加一个 ~。
3. 数字是上下颠倒的，在前面加一个 ^，后面照把它转正之后读出来的样子抄。
4. 那一块上没有数字（是线条、箭头、符号、汉字），写 "#"。"""

_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")


def load_params(overrides: dict | None = None) -> dict:
    return dwg_params("pdf_figures", _DEFAULTS, overrides)


# ---------------------------------------------------------------- 读页

@dataclass
class _Seg:
    """一段线：直线或一段贝塞尔曲线（`pts` 是展平后的折线，含两端）。坐标是人看到的方向、y 向上、pt。"""

    a: tuple
    b: tuple
    pts: list
    curve: bool
    obj: int


@dataclass
class _Obj:
    idx: int
    box: tuple
    segs: list
    draws: int          # 画线的段数（不算 moveto）

    @property
    def size(self) -> float:
        return max(self.box[2] - self.box[0], self.box[3] - self.box[1])


@dataclass
class _Text:
    text: str
    box: tuple
    angle: float        # 读的方向，度（人看到的方向，0 = 从左往右）

    @property
    def center(self) -> tuple:
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)


@dataclass
class _Page:
    no: int
    size: tuple = (0.0, 0.0)            # 人看到的宽、高（pt）
    objs: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    error: str = ""


def _bezier(p0, p1, p2, p3, n: int = 8) -> list:
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def _read_pages(path: Path, max_pages: int, max_objects: int) -> tuple[list, int, str]:
    """→ ([_Page], 总页数, 打不开的原因)。"""
    import ctypes

    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError:
        return [], 0, "这台机器缺少 pypdfium2，读不了 PDF。"
    from bll import pdfium_guard
    from bll.dwg.pdf_vector import _rotate_page  # noqa: PLC2701 - 同仓，/Rotate 的换算只此一份

    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(path))
        except Exception as exc:            # noqa: BLE001
            print(f"[pdf_figures] 打不开 {path.name}: {exc!r}", file=sys.stderr, flush=True)
            return [], 0, "这份 PDF 打不开。"
    pages: list = []
    total = 0
    try:
        with pdfium_guard.held():
            total = len(doc)
        for index in range(min(total, max_pages)):
            out = _Page(no=index + 1)
            pages.append(out)
            with pdfium_guard.held():
                page = doc[index]
                try:
                    count = raw.FPDFPage_CountObjects(page.raw)
                    if count > max_objects:
                        out.error = f"第 {index + 1} 页有 {count} 个对象，太密了，没读"
                        continue
                    rotation = int(raw.FPDFPage_GetRotation(page.raw)) * 90
                    vis_w, vis_h = float(page.get_width()), float(page.get_height())
                    raw_w, raw_h = (vis_h, vis_w) if rotation % 180 == 90 else (vis_w, vis_h)
                    place, out.size = _rotate_page(rotation, raw_w, raw_h)
                    text_page = raw.FPDFText_LoadPage(page.raw)
                    try:
                        _walk_page(raw, ctypes, page, place, rotation, text_page, out, count, pdfium_guard)
                    finally:
                        raw.FPDFText_ClosePage(text_page)
                finally:
                    page.close()
    except Exception as exc:                # noqa: BLE001 - 细节进日志
        print(f"[pdf_figures] 读 {path.name} 出错: {exc!r}", file=sys.stderr, flush=True)
        return pages, total, "读这份 PDF 的线条时出错了。"
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)
    return pages, total, ""


def _walk_page(raw, ctypes, page, place, rotation: int, text_page, out: _Page, count: int, guard) -> None:
    mat = raw.FS_MATRIX()
    fx, fy = ctypes.c_float(), ctypes.c_float()
    left, bottom = ctypes.c_float(), ctypes.c_float()
    right, top = ctypes.c_float(), ctypes.c_float()

    def walk(obj, pm) -> None:
        kind = raw.FPDFPageObj_GetType(obj)
        ok = raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(mat))
        m = (mat.a, mat.b, mat.c, mat.d, mat.e, mat.f) if ok else (1, 0, 0, 1, 0, 0)
        comp = (pm[0] * m[0] + pm[2] * m[1], pm[1] * m[0] + pm[3] * m[1],
                pm[0] * m[2] + pm[2] * m[3], pm[1] * m[2] + pm[3] * m[3],
                pm[0] * m[4] + pm[2] * m[5] + pm[4], pm[1] * m[4] + pm[3] * m[5] + pm[5])

        def apply(x, y):
            return place(comp[0] * x + comp[2] * y + comp[4], comp[1] * x + comp[3] * y + comp[5])

        if kind == raw.FPDF_PAGEOBJ_PATH:
            n_seg = raw.FPDFPath_CountSegments(obj)
            segs: list = []
            pts_all: list = []
            start = cur = None
            pending: list = []          # 贝塞尔三个点攒齐才成一段
            draws = 0
            idx = len(out.objs)
            for i in range(n_seg):
                seg = raw.FPDFPath_GetPathSegment(obj, i)
                kind_s = raw.FPDFPathSegment_GetType(seg)
                raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(fx), ctypes.byref(fy))
                pt = apply(fx.value, fy.value)
                pts_all.append(pt)
                if kind_s == raw.FPDF_SEGMENT_MOVETO:
                    start = cur = pt
                    pending = []
                elif kind_s == raw.FPDF_SEGMENT_LINETO:
                    if cur is not None:
                        segs.append(_Seg(cur, pt, [cur, pt], False, idx))
                        draws += 1
                    cur = pt
                elif kind_s == raw.FPDF_SEGMENT_BEZIERTO:
                    pending.append(pt)
                    if len(pending) == 3 and cur is not None:
                        flat = [cur] + _bezier(cur, pending[0], pending[1], pending[2])
                        segs.append(_Seg(cur, pending[2], flat, True, idx))
                        draws += 1
                        cur = pending[2]
                        pending = []
                if raw.FPDFPathSegment_GetClose(seg) and cur is not None and start is not None:
                    if math.hypot(cur[0] - start[0], cur[1] - start[1]) > 1e-6:
                        segs.append(_Seg(cur, start, [cur, start], False, idx))
                        draws += 1
                    cur = start
            if pts_all:
                xs = [q[0] for q in pts_all]
                ys = [q[1] for q in pts_all]
                out.objs.append(_Obj(idx, (min(xs), min(ys), max(xs), max(ys)), segs, draws))
        elif kind == raw.FPDF_PAGEOBJ_FORM:
            for i in range(raw.FPDFFormObj_CountObjects(obj)):
                walk(raw.FPDFFormObj_GetObject(obj, i), comp)
        elif kind == raw.FPDF_PAGEOBJ_TEXT:
            need = raw.FPDFTextObj_GetText(obj, text_page, None, 0)
            if need <= 2:
                return
            buf = ctypes.create_string_buffer(need)
            raw.FPDFTextObj_GetText(obj, text_page, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)), need)
            s = buf.raw[:need - 2].decode("utf-16-le", "replace").strip()
            if not s:
                return
            if not raw.FPDFPageObj_GetBounds(obj, ctypes.byref(left), ctypes.byref(bottom),
                                             ctypes.byref(right), ctypes.byref(top)):
                return
            # 文字对象的外框在它的父空间里：Form 里的再乘一次父矩阵，再按 /Rotate 摆
            corners = []
            for x, y in ((left.value, bottom.value), (right.value, top.value),
                         (left.value, top.value), (right.value, bottom.value)):
                corners.append(place(pm[0] * x + pm[2] * y + pm[4], pm[1] * x + pm[3] * y + pm[5]))
            xs = [q[0] for q in corners]
            ys = [q[1] for q in corners]
            angle = (math.degrees(math.atan2(comp[1], comp[0])) + rotation) % 360
            out.texts.append(_Text(s, (min(xs), min(ys), max(xs), max(ys)), round(angle, 3)))

    for i in range(count):
        walk(raw.FPDFPage_GetObject(page.raw, i), (1, 0, 0, 1, 0, 0))
        if not i & 0xFF:
            guard.breathe()


# ---------------------------------------------------------------- 小工具

def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _box_gap(a: tuple, b: tuple) -> float:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return max(dx, dy)


def _union(boxes: list) -> tuple:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _seg_angle(s: _Seg) -> float:
    """直线段的方向角（0～180 度）。"""
    return math.degrees(math.atan2(s.b[1] - s.a[1], s.b[0] - s.a[0])) % 180.0


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _seg_len(s: _Seg) -> float:
    return sum(_dist(s.pts[i], s.pts[i + 1]) for i in range(len(s.pts) - 1))


def _point_seg_dist(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    n2 = dx * dx + dy * dy
    if n2 <= 1e-12:
        return _dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / n2))
    return _dist(p, (ax + t * dx, ay + t * dy))


def _poly_dist(p, pts: list) -> float:
    return min(_point_seg_dist(p, pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def _inside(p, poly: list) -> bool:
    """点在多边形里（奇偶规则）。"""
    x, y = p
    hit = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xin > x:
                hit = not hit
    return hit


def _area(poly: list) -> float:
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


# ---------------------------------------------------------------- 字有多高、哪些是描出来的字

def _glyph_height(page: _Page) -> float | None:
    """描出来的字一个多高（pt）：小的、不止一段的对象里最常见的那个大小。没有就 None。"""
    cap = 0.03 * min(page.size) if min(page.size) > 0 else 40.0
    sizes = sorted(o.size for o in page.objs if o.draws >= 2 and 0.5 <= o.size <= cap)
    if len(sizes) < 3:
        return None
    best, best_n = None, 0
    for s in sizes:
        n = sum(1 for v in sizes if abs(v - s) <= 0.12 * s)
        if n > best_n:
            best, best_n = s, n
    near = [v for v in sizes if abs(v - best) <= 0.2 * best]
    near.sort()
    return near[len(near) // 2] if near else best


def _is_glyph(o: _Obj, g: float, tick: float | None) -> bool:
    if o.size > 1.6 * g or o.draws == 0:
        return False
    if o.draws == 1 and len(o.segs) == 1 and not o.segs[0].curve:
        s = o.segs[0]
        length = _seg_len(s)
        if length > 1.25 * g:
            return False                        # 尺寸界线、短线
        ang = _seg_angle(s)
        if 30.0 <= ang <= 60.0 or 120.0 <= ang <= 150.0:
            if tick is None or abs(length - tick) <= 0.15 * tick:
                return False                    # 尺寸线两头的斜杠
    return True


def _tick_length(page: _Page, g: float) -> float | None:
    """尺寸线两头那道斜杠多长：单独一段、斜着 45° 上下的直线里最常见的长度。"""
    lens = []
    for o in page.objs:
        if o.draws == 1 and len(o.segs) == 1 and not o.segs[0].curve:
            ang = _seg_angle(o.segs[0])
            if 35.0 <= ang <= 55.0 or 125.0 <= ang <= 145.0:
                lens.append(_seg_len(o.segs[0]))
    if len(lens) < 4:
        return None
    lens.sort()
    best, best_n = None, 0
    for v in lens:
        n = sum(1 for w in lens if abs(w - v) <= 0.05 * v)
        if n > best_n:
            best, best_n = v, n
    return best if best_n >= 4 else None


# ---------------------------------------------------------------- 轮廓

class _Nodes:
    def __init__(self, snap: float):
        self.snap = snap
        self.pts: list = []
        self.grid: dict = {}

    def key(self, p) -> int:
        cx, cy = int(math.floor(p[0] / self.snap)), int(math.floor(p[1] / self.snap))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in self.grid.get((cx + dx, cy + dy), ()):
                    if _dist(self.pts[k], p) <= self.snap:
                        return k
        k = len(self.pts)
        self.pts.append(p)
        self.grid.setdefault((cx, cy), []).append(k)
        return k


@dataclass
class _Face:
    poly: list                  # 展平后的点
    edges: list                 # [(_Seg, 正着走没有)]
    box: tuple

    @property
    def area(self) -> float:
        return abs(_area(self.poly))


def _faces(segs: list, snap: float) -> list:
    """线段按端点相接连成图 → 去掉挂在外面的枝 → 平面图的每一个面（含外圈）。"""
    nodes = _Nodes(snap)
    edges: list = []
    seen: set = set()
    for s in segs:
        u, v = nodes.key(s.a), nodes.key(s.b)
        if u == v:
            continue
        sig = (min(u, v), max(u, v), s.curve, round(_seg_len(s), 1))
        if sig in seen:
            continue                            # 同一段画了两遍
        seen.add(sig)
        edges.append((u, v, s))
    adj: dict = {}
    for i, (u, v, _s) in enumerate(edges):
        adj.setdefault(u, set()).add(i)
        adj.setdefault(v, set()).add(i)
    alive = set(range(len(edges)))
    stack = [n for n, es in adj.items() if len(es) <= 1]
    while stack:
        n = stack.pop()
        for i in list(adj.get(n, ())):
            if i not in alive:
                continue
            alive.discard(i)
            u, v, _s = edges[i]
            for m in (u, v):
                adj[m].discard(i)
                if len(adj[m]) == 1:
                    stack.append(m)
    if not alive:
        return []

    def leave_dir(i: int, at: int) -> float:
        u, v, s = edges[i]
        pts = s.pts if at == u else list(reversed(s.pts))
        p0 = pts[0]
        for q in pts[1:]:
            if _dist(p0, q) > 1e-6:
                return math.atan2(q[1] - p0[1], q[0] - p0[0])
        return 0.0

    order: dict = {}
    for n, es in adj.items():
        live = [i for i in es if i in alive]
        if live:
            order[n] = sorted(live, key=lambda i: leave_dir(i, n))
    used: set = set()
    faces: list = []
    for start in alive:
        for forward in (True, False):
            if (start, forward) in used:
                continue
            poly: list = []
            fedges: list = []
            i, fwd = start, forward
            guard = 0
            while (i, fwd) not in used and guard < 20000:
                guard += 1
                used.add((i, fwd))
                u, v, s = edges[i]
                frm, to = (u, v) if fwd else (v, u)
                pts = s.pts if fwd else list(reversed(s.pts))
                poly.extend(pts[:-1])
                fedges.append((s, fwd))
                ring = order.get(to, [])
                if not ring:
                    break
                back = leave_dir(i, to)
                k = ring.index(i) if i in ring else 0
                # 到了 to：顺着逆时针排好的出边，取回头那条的前一条（右手走法，面在左边）
                del back
                nxt = ring[(k - 1) % len(ring)]
                nu, nv, _ns = edges[nxt]
                i, fwd = nxt, (nu == to)
            if len(poly) >= 3:
                xs = [q[0] for q in poly]
                ys = [q[1] for q in poly]
                faces.append(_Face(poly, fedges, (min(xs), min(ys), max(xs), max(ys))))
    return faces


def _merge_straight(edges: list) -> list:
    """轮廓的边按顺序：相邻的、共线的直线并成一条。回 [(kind, 起点, 终点, 弦长, 曲线点)]。"""
    seq = []
    for s, fwd in edges:
        pts = s.pts if fwd else list(reversed(s.pts))
        seq.append(("curve" if s.curve else "line", pts[0], pts[-1], pts))
    merged: list = []
    for item in seq:
        if merged and item[0] == "line" and merged[-1][0] == "line":
            k, a, b, pts = merged[-1]
            ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
            ang2 = math.atan2(item[2][1] - item[1][1], item[2][0] - item[1][0])
            d = abs((ang1 - ang2 + math.pi) % (2 * math.pi) - math.pi)
            if d <= math.radians(0.6):
                merged[-1] = ("line", a, item[2], [a, item[2]])
                continue
        merged.append(item)
    # 首尾也可能共线
    if len(merged) > 2 and merged[0][0] == "line" and merged[-1][0] == "line":
        k, a, b, _p = merged[-1]
        k2, a2, b2, _p2 = merged[0]
        ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
        ang2 = math.atan2(b2[1] - a2[1], b2[0] - a2[0])
        if abs((ang1 - ang2 + math.pi) % (2 * math.pi) - math.pi) <= math.radians(0.6):
            merged[0] = ("line", a, b2, [a, b2])
            merged.pop()
    return merged


def _shape(face: _Face, small_frac: float) -> str:
    """异形 / 矩形。小圆角、小缺口（弦长不超过短边的 `small_frac`）不算异形。"""
    w, h = face.box[2] - face.box[0], face.box[3] - face.box[1]
    short = max(1e-6, min(w, h))
    merged = _merge_straight(face.edges)
    lines = []
    for kind, a, b, _pts in merged:
        chord = _dist(a, b)
        if kind == "curve":
            if chord > small_frac * short:
                return "异形"
            continue
        if chord > small_frac * short:
            lines.append((a, b))
    if len(lines) != 4:
        return "异形"
    for i in range(4):
        a1, b1 = lines[i]
        a2, b2 = lines[(i + 1) % 4]
        v1 = (b1[0] - a1[0], b1[1] - a1[1])
        v2 = (b2[0] - a2[0], b2[1] - a2[1])
        cos = abs(v1[0] * v2[0] + v1[1] * v2[1]) / max(1e-9, math.hypot(*v1) * math.hypot(*v2))
        if cos > math.sin(math.radians(1.0)):
            return "异形"
    return "矩形"


def _face_edges(face: _Face, k: float, tol: float) -> list:
    """轮廓走一圈的每一段 → `shapes.Edge`，坐标乘上 `k`（毫米 / 点；没定比例时是 1）。
    PDF 里的弧边是贝塞尔曲线：落在同一段圆弧上的当圆弧（`shapes.fit_arc`），落不上的照曲线。"""
    out = []
    for s, fwd in face.edges:
        pts = [(x * k, y * k) for x, y in (s.pts if fwd else reversed(s.pts))]
        if not s.curve:
            out.append(shapes.line(pts[0], pts[-1]))
            continue
        e = shapes.fit_arc(pts, tol) or shapes.curve(pts)
        if e is not None:
            out.append(e)
    return out


def _ellipse_of(face: _Face, k: float, tol: float):
    """整圈都是曲线、每个点都落在同一个**正放**的椭圆上：椭圆形。斜着放的椭圆认不出（照「带曲线边」说）。"""
    if not face.edges or any(not s.curve for s, _fwd in face.edges):
        return None
    pts = [(x * k, y * k) for s, _fwd in face.edges for x, y in s.pts]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    a, b = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    if a <= tol or b <= tol:
        return None
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    slack = max(tol, 0.002 * max(a, b))
    for p in pts:
        v = math.sqrt(((p[0] - cx) / a) ** 2 + ((p[1] - cy) / b) ** 2)
        if abs(v - 1.0) * min(a, b) > slack:
            return None
    return shapes.describe_ellipse(a, b)


def _apply_shape(f: Figure, face: _Face, scale: float | None, snap: float) -> list:
    """按轮廓认这一片具体是什么形（`Figure.kind` / `shape_text`，2026-11-16：原先 PDF 上只判「矩形 / 异形」）。

    定了比例的，尺寸按比例量、**取整到毫米**（比例本身就差着千分之几，写小数是假的精确）；没定比例只说是什么形、不给数。
    `f.shape`（矩形 / 异形）不在这儿改——小圆角、小缺口照旧算矩形（`_shape`），只有认出是圆角矩形才另说。
    回这一片每条弧边按比例量的长（毫米；没定比例回 []）：核图上认出来的弧长标注用。"""
    k = scale or 1.0
    tol = max(snap * k, 1.0) if scale else snap
    fit = max(0.1 * k, 0.5) if scale else 0.1
    edges = _face_edges(face, k, fit)
    sh = shapes.describe(edges, tol)
    # 贴外接框的横边、竖边（宽1、宽2…，2026-11-24）：定了比例才量（毫米），宽高定了之后在 `_settle_sides` 里算成那两格
    f.side_runs = shapes.box_sides(edges, tol) if scale else None
    if sh.kind.startswith("异形（带曲线边"):
        sh = _ellipse_of(face, k, fit) or sh
    arcs = [a.length for a in sh.arcs] if scale else []
    f.arc_radii = [a.radius for a in sh.arcs] if scale else []
    if f.shape == "矩形":
        if not sh.kind.startswith("圆角矩形"):
            f.kind = "矩形"
            return arcs
    elif not sh.kind or sh.kind == "矩形":
        return arcs
    f.kind = sh.kind
    if scale:
        f.shape_text = shapes.rounded(sh).text
    return arcs


def _settle_sides(f: Figure, box: tuple, scale: float, h_marks=(), v_marks=()) -> None:
    """宽1、宽2…、高1、高2…（2026-11-24，同 `features.settle_sides`）：贴外框的边按比例量（取整到毫米），能对上这一片横向 / 竖向
    标注的用标注印的数；最大的那个恒等于这一片定下来的宽 / 高（标题式编号那几片是标题上写的）。没定比例、弯玻璃的平面不分。"""
    if not f.side_runs or f.ring is not None:
        return
    widths, heights = f.side_runs
    bw, bh = (box[2] - box[0]) * scale, (box[3] - box[1]) * scale
    # 并「一样长」只容 2 毫米：组3 那块右下角缺口高 5 毫米，左右两条竖边 3332 / 3327 要分得开（按比例量的同一条边差不到 1 毫米）；
    # 对标注容 3 毫米（同定了比例之后每条标注与量的差，`_agrees` 的 `dim_tol_mm`）
    tol = 2.0
    f.box_widths = shapes.side_values([float(round(v)) for v in widths], f.width, bw, h_marks, tol=tol, mark_tol=3.0)
    f.box_heights = shapes.side_values([float(round(v)) for v in heights], f.height, bh, v_marks, tol=tol, mark_tol=3.0)


def _straight_extent(face: _Face, vertical: bool) -> float:
    """轮廓上那一向最长的直边（并过共线的）。"""
    best = 0.0
    for kind, a, b, _pts in _merge_straight(face.edges):
        if kind != "line":
            continue
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if vertical and dx <= 0.02 * max(dy, 1e-9):
            best = max(best, dy)
        elif not vertical and dy <= 0.02 * max(dx, 1e-9):
            best = max(best, dx)
    return best


# ---------------------------------------------------------------- 数字块与尺寸线

@dataclass
class _Number:
    """一块数字（一条标注的数）。"""

    box: tuple
    horizontal: bool            # 读的方向是横的（人看到的）
    turn: int = 0               # 裁下来之后顺时针转几度才是正的
    value: float | None = None  # 认出来的数
    text: str = ""              # 模型交回的原样
    known: bool = False         # 文字层里本来就是这个数，不用问模型
    arc: bool = False           # 弧长标注（尺寸线是曲线 / 数字上有小弧线）
    span: float = 0.0           # 尺寸线（两条界线之间）的长度，pt
    line_pos: float = 0.0       # 尺寸线在垂直方向上的位置（横的是 y，竖的是 x）
    lo: float = 0.0             # 尺寸线在读的方向上的两端
    hi: float = 0.0
    has_line: bool = False
    used: bool = False          # 核对后用上了
    how: str = ""               # "read" / "override" / "measured"

    @property
    def center(self) -> tuple:
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)


def _clusters(glyphs: list, g: float) -> list:
    """描出来的字按远近聚成块（`0.45 g` 以内算挨着）。"""
    n = len(glyphs)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cell = max(g, 1e-3)
    grid: dict = {}
    for i, o in enumerate(glyphs):
        cx0, cy0 = int(math.floor(o.box[0] / cell)), int(math.floor(o.box[1] / cell))
        cx1, cy1 = int(math.floor(o.box[2] / cell)), int(math.floor(o.box[3] / cell))
        for cx in range(cx0 - 1, cx1 + 2):
            for cy in range(cy0 - 1, cy1 + 2):
                for j in grid.get((cx, cy), ()):
                    if find(i) != find(j) and _box_gap(o.box, glyphs[j].box) <= 0.45 * g:
                        parent[find(i)] = find(j)
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                grid.setdefault((cx, cy), []).append(i)
    groups: dict = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(glyphs[i])
    return list(groups.values())


def _as_number(members: list, g: float) -> _Number | None:
    """一块描出来的字像不像一个横着或竖着写的数（斜着写的是弧长标注，不要）。"""
    if len(members) < 2:
        return None
    box = _union([m.box for m in members])
    w, h = box[2] - box[0], box[3] - box[1]
    cxs = [(m.box[0] + m.box[2]) / 2.0 for m in members]
    cys = [(m.box[1] + m.box[3]) / 2.0 for m in members]
    sx, sy = max(cxs) - min(cxs), max(cys) - min(cys)
    if h <= 2.2 * g and sx >= 1.5 * sy and w >= 0.6 * g and w <= 14 * g:
        return _Number(box=box, horizontal=True)
    if w <= 2.2 * g and sy >= 1.5 * sx and h >= 0.6 * g and h <= 14 * g:
        return _Number(box=box, horizontal=False)
    return None


def _dim_line(num: _Number, lines: list, curves: list, g: float, snap: float) -> None:
    """给一块数字找它贴着的尺寸线（平行、离得近、数字的中点落在线的范围里）；尺寸线是曲线的是弧长标注。
    找到了顺手定下「字头朝哪边」（字在尺寸线的哪一边）、转正要转几度、两条界线之间多长。"""
    c = num.center
    want = 0.0 if num.horizontal else 90.0
    best = None
    for s in lines:
        if _angle_diff(_seg_angle(s), want) > 2.0:
            continue
        if num.horizontal:
            lo, hi = sorted((s.a[0], s.b[0]))
            if not (lo - snap <= c[0] <= hi + snap):
                continue
            d = abs(c[1] - (s.a[1] + s.b[1]) / 2.0)
        else:
            lo, hi = sorted((s.a[1], s.b[1]))
            if not (lo - snap <= c[1] <= hi + snap):
                continue
            d = abs(c[0] - (s.a[0] + s.b[0]) / 2.0)
        if d <= 2.0 * g and (hi - lo) >= 0.8 * ((num.box[2] - num.box[0]) if num.horizontal else
                                               (num.box[3] - num.box[1])):
            if best is None or d < best[0]:
                best = (d, s, lo, hi)
    arc_d = None
    for s in curves:
        d = _poly_dist(c, s.pts)
        if d <= 2.0 * g and (arc_d is None or d < arc_d):
            arc_d = d
    straddle = None
    if best is None:
        # 字压在线中间、尺寸线被字断成两截的写法：两截共线、一左一右夹着字
        straddle = _straddling(num, lines, g, snap)
    if arc_d is not None and (best is None or arc_d < best[0] - 0.05 * g) and \
            (straddle is None or arc_d < straddle[0] - 0.05 * g):
        num.arc = True
        return
    if best is not None:
        d, s, lo, hi = best
        pos = (s.a[1] + s.b[1]) / 2.0 if num.horizontal else (s.a[0] + s.b[0]) / 2.0
    elif straddle is not None:
        d, pos, lo, hi = straddle
    else:
        return
    lo, hi = _ext_lines(lines, num.horizontal, pos, lo, hi, snap)
    num.has_line = True
    num.line_pos = pos
    num.lo, num.hi = lo, hi
    num.span = hi - lo
    side = (c[1] - pos) if num.horizontal else (c[0] - pos)
    if num.horizontal:
        num.turn = 0            # 横着的标注字 CAD 从来不倒着写（字在线上面、下面都是正的）
    else:
        # 竖着的：字在线的右边是从上往下读（字头朝右），逆时针转 90°（顺时针 270°）才正；
        # 在左边、压在线上的是从下往上读（CAD 缺省），顺时针转 90°。判反了模型会标 ^、核对时也会转过来再认
        num.turn = 270 if side > 0.05 * g else 90


def _straddling(num: _Number, lines: list, g: float, snap: float):
    """字压在尺寸线中间、线被字断成两截：找一左一右两截共线的、离字最近的那一对。回 (离多远, 线的位置, 两端) 或 None。

    **只在字没有贴着一整条线的时候才找**——原先一律把共线挨着的接起来，B-11 顶上那条 550 就和旁边一条连着画的
    标注接成了一条（量成 752，2026-10-28 比对组组9 真图纸）。"""
    c = num.center
    want = 0.0 if num.horizontal else 90.0
    along = (lambda q: q[0]) if num.horizontal else (lambda q: q[1])
    across = (lambda q: q[1]) if num.horizontal else (lambda q: q[0])
    lo_box, hi_box = (num.box[0], num.box[2]) if num.horizontal else (num.box[1], num.box[3])
    left, right = [], []
    for s in lines:
        if _angle_diff(_seg_angle(s), want) > 2.0:
            continue
        pos = (across(s.a) + across(s.b)) / 2.0
        if abs(pos - across(c)) > 0.6 * g:
            continue
        a, b = sorted((along(s.a), along(s.b)))
        if b <= lo_box + snap and lo_box - b <= g:
            left.append((pos, a, b))
        elif a >= hi_box - snap and a - hi_box <= g:
            right.append((pos, a, b))
    best = None
    for pl, a1, _b1 in left:
        for pr, _a2, b2 in right:
            if abs(pl - pr) > snap:
                continue
            d = abs((pl + pr) / 2.0 - across(c))
            if best is None or d < best[0]:
                best = (d, (pl + pr) / 2.0, a1, b2)
    return best


def _ext_lines(lines: list, horizontal: bool, pos: float, lo: float, hi: float, snap: float) -> tuple:
    """尺寸界线（与尺寸线垂直、穿过它的那几条）在两头的位置；两头都找到了就用它们，否则用尺寸线本身的两端。"""
    length = hi - lo
    if length <= 0:
        return lo, hi
    hits = []
    for s in lines:
        ang = _seg_angle(s)
        if _angle_diff(ang, 90.0 if horizontal else 0.0) > 2.0:
            continue
        if horizontal:
            x = (s.a[0] + s.b[0]) / 2.0
            y0, y1 = sorted((s.a[1], s.b[1]))
            if y0 - snap <= pos <= y1 + snap and lo - 0.05 * length <= x <= hi + 0.05 * length:
                hits.append(x)
        else:
            y = (s.a[1] + s.b[1]) / 2.0
            x0, x1 = sorted((s.a[0], s.b[0]))
            if x0 - snap <= pos <= x1 + snap and lo - 0.05 * length <= y <= hi + 0.05 * length:
                hits.append(y)
    near_lo = [t for t in hits if abs(t - lo) <= 0.08 * length]
    near_hi = [t for t in hits if abs(t - hi) <= 0.08 * length]
    if near_lo and near_hi:
        a = min(near_lo, key=lambda t: abs(t - lo))
        b = min(near_hi, key=lambda t: abs(t - hi))
        if b - a > 0.5 * length:
            return a, b
    return lo, hi


# ---------------------------------------------------------------- 认数字（视觉模型）

def _parse(text: str) -> tuple[float | None, bool, bool]:
    """模型交回的一格 → (数, 弧长, 倒着)。"""
    s = str(text or "").strip().replace(" ", "").replace("，", ",").replace("O", "0").replace("o", "0")
    arc = flipped = False
    while s[:1] in ("~", "^", "～"):
        if s[0] == "^":
            flipped = True
        else:
            arc = True
        s = s[1:]
    s = s.replace(",", "")
    if not _NUM_RE.match(s):
        return None, arc, flipped
    try:
        return float(s), arc, flipped
    except ValueError:
        return None, arc, flipped


def _crop(path: Path, page_no: int, size: tuple, box: tuple, g: float, turn: int, params: dict):
    """渲出一块数字（人看到的方向），转正，回 PIL 图。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    pad = 0.35 * g
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    w, h = size
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    scale = float(params["glyph_px"]) / max(g, 0.5)
    scale = max(1.0, min(scale, 40.0))
    doc = page = None
    try:
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(path))
            page = doc[page_no - 1]
        img = pdfium_guard.render_pil(page, scale=scale, crop=(x0, y0, w - x1, h - y1))
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(page, doc)
    img = img.convert("RGB")
    if turn:
        img = img.rotate(-turn, expand=True)
    return img


def _sheet(crops: list):
    """几块数字排成一张清单图：左边红色编号，右边那一块。"""
    from PIL import Image, ImageDraw, ImageFont

    line_h = 40
    gutter = 64
    rows = []
    for c in crops:
        s = line_h / max(1, c.height)
        if c.width * s > 1200:
            s = 1200 / max(1, c.width)
        rows.append(c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS))
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    width = gutter + max(r.width for r in rows) + 10
    height = sum(r.height + 12 for r in rows) + 6
    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    y = 4
    for k, r in enumerate(rows, start=1):
        draw.text((6, y + max(0, (r.height - 24) // 2)), str(k), fill=(220, 0, 0), font=font)
        sheet.paste(r, (gutter, y))
        y += r.height + 6
        draw.line([(0, y), (width, y)], fill=(200, 200, 200), width=1)
        y += 6
    return sheet


def vision_reader(model: str = ""):
    """缺省的认字的：问视觉模型（`model` 换强一档）。交回 `reader(crops, should_stop) -> ({下标: 原样}, 没成的原因)`。"""
    def read(crops: list, should_stop=None, batch: int = 30) -> tuple[dict, str]:
        from bll.formats import pdf_excel_scan as scan

        out: dict = {}
        why = ""
        for start in range(0, len(crops), max(1, batch)):
            part = crops[start:start + batch]
            if should_stop is not None and should_stop():
                return out, "已停下"
            sheet = _sheet(part)
            obj, why1 = scan._ask(_PROMPT.format(n=len(part)), [scan._encode(sheet)], 2560,  # noqa: SLF001
                                  should_stop, model)
            if why1:
                why = why1
            if obj is None:
                continue
            for k, v in scan._texts_of(obj, len(part)).items():  # noqa: SLF001
                out[start + k] = v
        return out, (why if not out else "")
    return read


def vision_ready() -> str:
    """视觉模型能不能用：能用回空串，不能用回原因。"""
    from bll.formats.pdf_excel_scan import vision_unready

    return vision_unready()


# ---------------------------------------------------------------- 存盘（认过的数字）

def _cache_path(sha: str, page_no: int) -> Path | None:
    try:
        from bll.config import data_path

        return Path(data_path("cache", "pdf_figures")) / f"{sha[:24]}-p{page_no}-v{READ_VERSION}.json"
    except Exception:                       # noqa: BLE001
        return None


def _load_cache(sha: str, page_no: int, n: int) -> dict | None:
    p = _cache_path(sha, page_no) if sha else None
    if p is None or not p.is_file():
        return None
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("n") != n or not isinstance(got.get("t"), dict):
        return None
    return {int(k): str(v) for k, v in got["t"].items()}


def _save_cache(sha: str, page_no: int, n: int, texts: dict) -> None:
    p = _cache_path(sha, page_no) if sha else None
    if p is None:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"n": n, "t": {str(k): v for k, v in texts.items()}}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


def _sha(path: Path) -> str:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


# ---------------------------------------------------------------- 比例

def _scale_of(nums: list, params: dict) -> tuple[float | None, int]:
    """大多数标注对得上的那个比例（mm / pt）与对得上的条数；定不出回 (None, 0)。"""
    ratios = [n.value / n.span for n in nums if n.value and n.span > 0 and not n.arc]
    if not ratios:
        return None, 0
    tol = float(params["scale_tol"])
    best, best_n = None, 0
    for r in ratios:
        group = [q for q in ratios if abs(q - r) <= tol * r]
        if len(group) > best_n:
            best_n = len(group)
            group.sort()
            best = group[len(group) // 2]
    if best is None or best_n < int(params["min_agree"]) or best_n < 0.5 * len(ratios):
        return None, best_n
    return best, best_n


def _agrees(num: _Number, scale: float, params: dict) -> bool:
    if num.value is None or num.span <= 0:
        return False
    measured = num.span * scale
    return abs(num.value - measured) <= max(float(params["dim_tol_mm"]), float(params["dim_tol_ratio"]) * num.value)


# ---------------------------------------------------------------- 一页

# ---------------------------------------------------------------- 标题式编号：「FX-39:2447*3334*15mm=1件」

#: 一行写着编号、两边尺寸、厚度、块数的标题（2026-10-28 比对组组3 西安miumiu：每页左上角一行，编号不在轮廓里；
#: 同一个标题下面紧接着的一行只写尺寸不写编号的，是同一个编号下的另一种尺寸）
_SPEC_RE = re.compile(
    r"^(?:(?P<no>[A-Za-z][A-Za-z0-9-]*)[:：])?(?P<a>\d+(?:\.\d+)?)[*×xX](?P<b>\d+(?:\.\d+)?)"
    r"(?:[*×xX](?P<t>\d+(?:\.\d+)?)(?:mm|MM)?)?=(?P<q>\d+)[件块片樘]?$")
#: 长宽比对得上的相对容差；两片之间比例对不上的相对容差
_SPEC_RATIO_TOL = 0.01


@dataclass
class _Spec:
    no: str
    a: float
    b: float
    qty: int | None
    box: tuple


def _text_lines(texts: list) -> list:
    """横着写的文字按行接起来（同一行、挨着的几个对象：「926*333」「2」「*15mm=2」）→ [(接起来的字, 外框)]，从上往下。"""
    flat = [t for t in texts if min(t.angle % 180.0, 180.0 - t.angle % 180.0) <= 2.0 and t.text.strip()]
    flat.sort(key=lambda t: -t.center[1])
    rows: list = []
    for t in flat:
        h = max(1e-6, t.box[3] - t.box[1])
        if rows and abs(rows[-1][0] - t.center[1]) <= 0.35 * max(h, rows[-1][1]):
            rows[-1][2].append(t)
        else:
            rows.append([t.center[1], h, [t]])
    lines: list = []
    for _cy, _h, members in rows:
        members.sort(key=lambda t: t.box[0])
        cur = None
        for t in members:
            h = max(1e-6, t.box[3] - t.box[1])
            if cur is not None and t.box[0] - cur["box"][2] <= 1.2 * h:
                cur["text"] += t.text
                cur["box"] = (cur["box"][0], min(cur["box"][1], t.box[1]), t.box[2], max(cur["box"][3], t.box[3]))
                continue
            cur = {"text": t.text, "box": t.box}
            lines.append(cur)
    return [(re.sub(r"\s+", "", unicodedata.normalize("NFKC", ln["text"])), ln["box"]) for ln in lines]


def _specs(texts: list, label_re) -> list:
    """一页上的标题式编号。只写尺寸的那一行接在它正上方那一行的编号下面（左边对齐、隔不到两行）。"""
    out: list = []
    for s, box in _text_lines(texts):
        m = _SPEC_RE.match(s)
        if not m:
            continue
        no = m.group("no") or ""
        if no and not label_re.match(no):
            continue
        if not no:
            above = out[-1] if out else None
            h = box[3] - box[1]
            if above is None or abs(above.box[0] - box[0]) > 2 * h or above.box[1] - box[3] > 2.5 * h:
                continue
            no = above.no
        try:
            a, b = float(m.group("a")), float(m.group("b"))
        except (TypeError, ValueError):
            continue
        if a <= 0 or b <= 0:
            continue
        out.append(_Spec(no=no, a=a, b=b, qty=int(m.group("q")) if m.group("q") else None, box=box))
    return out


def _spec_figures(page: _Page, specs: list, faces: list, params: dict, flags: list) -> list:
    """标题式编号 → 每一片：按长宽比找图上的那一圈（宽高照图上的横竖摆、形状照那一圈判），
    几片之间的比例（毫米 / 点）也要对得上。找不到那一圈的不出（标题上的字照样交给模型读）。"""
    page_min = min(page.size) if min(page.size) > 0 else 1.0
    cands = [f for f in faces if min(f.box[2] - f.box[0], f.box[3] - f.box[1]) >= 0.03 * page_min]
    used: set = set()
    picks: list = []
    for sp in specs:
        best = None
        for k, f in enumerate(cands):
            if k in used:
                continue
            w, h = f.box[2] - f.box[0], f.box[3] - f.box[1]
            for width, height in ((sp.a, sp.b), (sp.b, sp.a)):
                err = abs((w / h) - (width / height)) / (width / height)
                if err <= _SPEC_RATIO_TOL and (best is None or err < best[0]):
                    best = (err, k, width, height, max(width, height) / max(w, h))
        if best is not None:
            used.add(best[1])
            picks.append((sp, cands[best[1]], best[2], best[3], best[4]))
    if not picks:
        return []
    scales = sorted(s for *_x, s in picks)
    mid = scales[len(scales) // 2]
    out = []
    odd = 0
    for sp, face, width, height, s in picks:
        if abs(s - mid) > _SPEC_RATIO_TOL * mid:
            odd += 1
            continue
        f = Figure(glass_no=sp.no, qty=sp.qty, space=f"第{page.no}页", width=width, height=height, counted=False)
        f.shape = _shape(face, float(params["small_curve_frac"]))
        f.bbox = face.box
        _apply_shape(f, face, s, float(params["snap_pt"]))
        _settle_sides(f, face.box, s)
        f.flags.append("尺寸按标题上写的，横竖照图上的轮廓")
        out.append(f)
    if odd:
        flags.append(f"第 {page.no} 页有 {odd} 个标题上的尺寸与图上轮廓的比例对不上，没认轮廓")
    return out



@dataclass
class _Piece:
    no: str
    label_box: tuple
    qty: int | None = None
    face: _Face | None = None
    shape: str = ""
    hs: list = field(default_factory=list)      # 横向标注（宽）
    vs: list = field(default_factory=list)      # 竖向标注（高）
    table: bool = False                         # 编号写在表格的格子里


def _qty_texts(texts: list, qty_re) -> list:
    """「1块」一个对象，或「1」「块」两个挨着的对象 → [(数, 外框)]。用掉的数字对象记下来。"""
    out = []
    used: set = set()
    for i, t in enumerate(texts):
        m = qty_re.match(t.text.replace(" ", ""))
        if m:
            out.append((int(m.group(1)), t.box))
            used.add(i)
    units = [(i, t) for i, t in enumerate(texts) if t.text.replace(" ", "") in ("块", "片", "樘")]
    for i, t in enumerate(texts):
        if i in used or not re.fullmatch(r"\d{1,4}", t.text.replace(" ", "")):
            continue
        h = max(t.box[3] - t.box[1], t.box[2] - t.box[0], 1e-6)
        best = None
        for j, u in units:
            if j in used:
                continue
            gap = _box_gap(t.box, u.box)
            if gap <= 0.6 * h and (best is None or gap < best[0]):
                best = (gap, j, u)
        if best is not None:
            used.update((i, best[1]))
            out.append((int(t.text.replace(" ", "")), _union([t.box, best[2].box])))
    return out, used


def _read_page_figures(path: Path, page: _Page, params: dict, label_re, qty_re, *, read_dims: bool,
                       reader, strong_reader, should_stop, sha: str, flags: list,
                       unread: dict | None = None, notes: list | None = None, loose: list | None = None) -> list:
    g = _glyph_height(page)
    snap = float(params["snap_pt"])
    tick = _tick_length(page, g) if g else None

    glyphs: list = []
    geo: list = []
    for o in page.objs:
        if g is not None and _is_glyph(o, g, tick):
            glyphs.append(o)
        else:
            geo.extend(o.segs)
    lines = [s for s in geo if not s.curve]
    curves = [s for s in geo if s.curve]

    # 编号、块数
    labels = [t for t in page.texts if label_re.match(t.text.replace(" ", ""))]
    if not labels:
        specs = _specs(page.texts, label_re)
        if specs:
            # 标题式编号（编号与尺寸写成一行标题，不在轮廓里）：按长宽比认那一圈
            faces = [f for f in _faces(geo, snap) if _area(f.poly) > 0 and f.area < 0.6 * page.size[0] * page.size[1]]
            return _spec_figures(page, specs, faces, params, flags)
        return []
    qtys, used_text = _qty_texts(page.texts, qty_re)

    pieces = [_Piece(no=t.text.replace(" ", ""), label_box=t.box) for t in labels]
    # 只要围起来的那一面（左手走法下面积为正；每个闭合的圈另有一个面积为负的外圈）
    faces = [f for f in _faces(geo, snap) if _area(f.poly) > 0]
    page_area = page.size[0] * page.size[1]
    for p in pieces:
        c = ((p.label_box[0] + p.label_box[2]) / 2.0, (p.label_box[1] + p.label_box[3]) / 2.0)
        best = None
        for f in faces:
            if f.area <= 0 or f.area >= 0.6 * page_area:
                continue
            if not (f.box[0] <= c[0] <= f.box[2] and f.box[1] <= c[1] <= f.box[3]):
                continue
            if _inside(c, f.poly) and (best is None or f.area < best.area):
                best = f
        p.face = best
        if best is not None:
            p.shape = _shape(best, float(params["small_curve_frac"]))
    # 编号写在表格的格子里（画满表格线的料单、任务单被判成了矢量图纸）：写着编号的那一格与旁边写着别的字（数量、尺寸、配置）的
    # 格子共用一条边——那是一行表格，不是一片玻璃，这几个编号整个不出（不出一片片假「矩形」）。图纸上一片玻璃的轮廓
    # 自己围成一圈，挨着它的只会是别的玻璃（写着编号）或没写字的框
    seg_faces: dict = {}
    for k, f in enumerate(faces):
        for sg, _fwd in f.edges:
            seg_faces.setdefault(id(sg), set()).add(k)
    index = {id(f): k for k, f in enumerate(faces)}
    others = [t.center for t in page.texts if not label_re.match(t.text.replace(" ", ""))]

    def worded(k: int) -> bool:
        f = faces[k]
        return any(f.box[0] <= c[0] <= f.box[2] and f.box[1] <= c[1] <= f.box[3] and _inside(c, f.poly)
                   for c in others)

    table = 0
    for p in pieces:
        if p.face is None:
            continue
        k = index[id(p.face)]
        nbrs = {j for sg, _fwd in p.face.edges for j in seg_faces.get(id(sg), ()) if j != k}
        if any(worded(j) and not any(q.face is faces[j] for q in pieces) for j in nbrs):
            p.table = True
            table += 1
    if table:
        flags.append(f"第 {page.no} 页有 {table} 个编号写在表格的格子里，不是一片片玻璃的轮廓，没按图纸读")
        pieces = [p for p in pieces if not p.table]
        if not pieces:
            return []
    # 一个轮廓里落了两个编号：两个都不认轮廓
    by_face: dict = {}
    for p in pieces:
        if p.face is not None:
            by_face.setdefault(id(p.face), []).append(p)
    for group in by_face.values():
        if len(group) > 1:
            for p in group:
                p.face = None
                p.shape = ""
            flags.append(f"第 {page.no} 页 {'、'.join(q.no for q in group)} 画在同一个轮廓里，没按轮廓认")
    if not any(p.face is not None for p in pieces):
        # 一个编号都找不到围着它的轮廓：这一页不是玻璃大样图（表格线整条画过去、拼不成格子的料单也是这样），
        # 什么都不出——一个个「只有编号」的假玻璃比没有更糟；文字层照样交给模型
        return []
    for n, box in qtys:
        c = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        owner = None
        for p in pieces:
            if p.face is not None and _inside(c, p.face.poly):
                owner = p
                break
        if owner is None:
            near = sorted(pieces, key=lambda q: _box_gap(q.label_box, box))
            if near and _box_gap(near[0].label_box, box) <= 3.0 * max(1e-6, near[0].label_box[3] - near[0].label_box[1]):
                owner = near[0]
        if owner is not None and owner.qty is None:
            owner.qty = n

    # 数字块：文字层里本来就是数字的 + 描出来的
    nums: list = []
    for i, t in enumerate(page.texts):
        if i in used_text:
            continue
        s = t.text.replace(" ", "")
        if not _NUM_RE.match(s) or label_re.match(s):
            continue
        ang = t.angle % 180.0
        if min(ang, 180 - ang) <= 2.0:
            num = _Number(box=t.box, horizontal=True)
        elif abs(ang - 90.0) <= 2.0:
            num = _Number(box=t.box, horizontal=False)
        else:
            continue
        num.value = float(s)
        num.text = s
        num.known = True
        nums.append(num)
    gh = g
    if gh is None and nums:
        hs = sorted(min(n.box[2] - n.box[0], n.box[3] - n.box[1]) for n in nums)
        gh = hs[len(hs) // 2]
    if glyphs and g is not None:
        for members in _clusters(glyphs, g):
            num = _as_number(members, g)
            if num is not None:
                nums.append(num)
    if gh is None:
        gh = 1.0
    # 玻璃轮廓自己的边不当尺寸线（字贴着轮廓写的时候会挑错，字头朝哪边就跟着判反）
    outline = {id(s) for p in pieces if p.face is not None for s, _fwd in p.face.edges}
    dim_lines = [s for s in lines if id(s) not in outline]
    dim_curves = [s for s in curves if id(s) not in outline]
    for num in nums:
        _dim_line(num, dim_lines, dim_curves, gh, snap)
    to_read = [n for n in nums if not n.known and n.has_line and not n.arc]
    if len(to_read) > int(params["max_numbers"]):
        flags.append(f"第 {page.no} 页的尺寸数字太多（{len(to_read)} 个），没认")
        to_read = []

    if to_read and read_dims:
        why = _read_numbers(path, page, to_read, gh, params, reader, should_stop, sha, flags)
        if why and unread is not None:
            unread["n"] = unread.get("n", 0) + len(to_read)
            unread["why"] = unread.get("why") or why
    elif to_read and unread is not None:
        unread["n"] = unread.get("n", 0) + len(to_read)

    # 比例与核对
    scale, agree = _scale_of([n for n in nums if n.value is not None and n.has_line], params)
    if scale is None and any(n.value is not None for n in nums if n.has_line):
        # 认出来的大多对不上：可能是转反了。转 180° 换强一档再认一遍，再定一次
        retry = [n for n in to_read if n.value is not None or n.text]
        if retry and read_dims and strong_reader is not None:
            _reread(path, page, retry, gh, params, strong_reader, should_stop, flip=True)
            scale, agree = _scale_of([n for n in nums if n.value is not None and n.has_line], params)
    if scale is not None:
        bad = [n for n in to_read if not _agrees(n, scale, params)]
        if bad and read_dims and strong_reader is not None:
            first = {id(n): n.value for n in bad}
            again = _reread(path, page, bad, gh, params, strong_reader, should_stop, flip=True)
            for n in bad:
                if _agrees(n, scale, params):
                    n.how = "read"
                    continue
                a, b = first.get(id(n)), again.get(id(n))
                if a is not None and b is not None and abs(a - b) < 1e-6:
                    n.value = a
                    n.how = "override"          # 两回认的一样：人改过的标注，按标注
                else:
                    n.value = float(round(n.span * scale))
                    n.how = "measured"
        for n in nums:
            if n.value is None or not n.has_line or n.arc:
                continue
            if not n.how:
                n.how = "read" if _agrees(n, scale, params) else ("override" if n.known else "")
                if not n.how:
                    n.value = float(round(n.span * scale))
                    n.how = "measured"
            n.used = True
    elif any(n.value is not None for n in nums if n.has_line):
        flags.append(f"第 {page.no} 页图上的尺寸标注定不出比例（对得上的只有 {agree} 条），尺寸没用")

    # 标注挂到哪一片
    if scale is not None:
        for n in nums:
            if not n.used:
                continue
            owner = None
            for p in pieces:
                if p.face is None:
                    continue
                b = p.face.box
                if n.horizontal:
                    ext_lo, ext_hi = b[0], b[2]
                    gap = 0.0 if b[1] <= n.line_pos <= b[3] else min(abs(n.line_pos - b[1]), abs(n.line_pos - b[3]))
                    reach = 0.6 * (b[3] - b[1])
                else:
                    ext_lo, ext_hi = b[1], b[3]
                    gap = 0.0 if b[0] <= n.line_pos <= b[2] else min(abs(n.line_pos - b[0]), abs(n.line_pos - b[2]))
                    reach = 0.6 * (b[2] - b[0])
                overlap = min(n.hi, ext_hi) - max(n.lo, ext_lo)
                if overlap < 0.9 * n.span - snap or gap > max(reach, 8 * gh):
                    continue
                if owner is None or gap < owner[0]:
                    owner = (gap, p)
            if owner is not None:
                (owner[1].hs if n.horizontal else owner[1].vs).append(n)

    figures = []
    arc_lens: dict = {}
    for p in pieces:
        f = Figure(glass_no=p.no, qty=p.qty, space=f"第{page.no}页", counted=False)
        f.shape = p.shape
        if p.face is not None:
            f.bbox = p.face.box
            arc_lens[id(p)] = _apply_shape(f, p.face, scale, snap)
        if scale is not None and p.face is not None:
            for vertical, got in ((False, p.hs), (True, p.vs)):
                cand = [n for n in got if n.value]
                if cand:
                    best = max(cand, key=lambda n: n.value)
                    value = best.value
                    if best.how == "measured":
                        f.flags.append(f"{'高' if vertical else '宽'} {fmt_num(value)} 是按图上的比例量的")
                    elif best.how == "override":
                        f.flags.append(f"{'高' if vertical else '宽'}的标注 {fmt_num(value)} 与图上量的 "
                                       f"{fmt_num(round(best.span * scale))} 不一样，按标注")
                else:
                    edge = _straight_extent(p.face, vertical)
                    if edge <= 0:
                        edge = (p.face.box[3] - p.face.box[1]) if vertical else (p.face.box[2] - p.face.box[0])
                    value = float(round(edge * scale))
                    f.flags.append(f"图上没有{'高' if vertical else '宽'}的标注，按图上的比例量的 {fmt_num(value)}")
                if vertical:
                    f.height = value
                else:
                    f.width = value
        elif p.face is None:
            f.flags.append("图上只有编号，没找到围着它的轮廓")
        if scale is not None and p.face is not None:
            _settle_sides(f, p.face.box, scale, [n.value for n in p.hs if n.value], [n.value for n in p.vs if n.value])
        figures.append(f)
    _attach_curve_marks(page, pieces, figures, nums, arc_lens, scale, gh, params, notes, used_text, loose)
    return figures


def _attach_curve_marks(page: _Page, pieces: list, figures: list, nums: list, arc_lens: dict, scale, g: float,
                        params: dict, notes, used_text: set, loose) -> None:
    """图上给一片标的弧长、写成字的半径 / 直径，挂到那一片的 `Figure.curve_dims`（2026-11-16）。

    - **文字层里写成字的**「R3340」「Ø1200」「弧长1570」（`features` 段的 `curve_note_patterns`，同 DWG 那条路一份认法）：
      落在哪一片的轮廓里、或贴着哪一片（不超过 6 个字高）就是哪一片的；都挨不上的交回 `loose`，清单里单列；
    - **认出来的弧长标注**（尺寸线是曲线的、模型标了小弧线的那几个数）：数要和那一片某条弧边按比例量的长对得上才收——
      对不上的不用（看图认的数会认错，直线标注有比例可核，弧长只有这一样）。没定比例的一条都不收。
    描出来的「R3340」（字炸成了线条）认不了：认字那一步只认数；那一片的半径看「具体形状与尺寸」里按比例量的。"""
    owners = [(p, f) for p, f in zip(pieces, figures) if p.face is not None]
    if not owners:
        return

    def owner_of(c, reach: float):
        best = None
        for p, f in owners:
            b = p.face.box
            if b[0] <= c[0] <= b[2] and b[1] <= c[1] <= b[3] and _inside(c, p.face.poly):
                return p, f
            d = _poly_dist(c, p.face.poly)
            if d <= reach and (best is None or d < best[0]):
                best = (d, p, f)
        return (best[1], best[2]) if best is not None else None

    def add(f: Figure, text: str) -> None:
        if text and text not in f.curve_dims:
            f.curve_dims.append(text)

    if notes:
        from bll.dwg.features import curve_notes

        for i, t in enumerate(page.texts):
            if i in used_text:
                continue
            parts = curve_notes(t.text, notes)
            if not parts:
                continue
            h = max(1e-6, min(t.box[2] - t.box[0], t.box[3] - t.box[1]))
            got = owner_of(t.center, 6.0 * h)
            for part in parts:
                if got is not None:
                    add(got[1], part)
                elif loose is not None:
                    loose.append((f"第{page.no}页", t.center, part))
    if scale is None:
        return
    tol_mm, tol_ratio = float(params["dim_tol_mm"]), float(params["scale_tol"])
    for n in nums:
        if not n.arc or not n.value:
            continue
        got = owner_of(n.center, 10.0 * g)
        if got is None:
            continue
        if any(abs(length - n.value) <= max(tol_mm, tol_ratio * n.value) for length in arc_lens.get(id(got[0]), ())):
            add(got[1], f"弧长 {fmt_num(n.value)}")


def _crops_for(path: Path, page: _Page, nums: list, g: float, params: dict, *, flip: bool) -> list:
    out = []
    for n in nums:
        turn = (n.turn + (180 if flip else 0)) % 360
        out.append(_crop(path, page.no, page.size, n.box, g, turn, params))
    return out


def _apply_reading(n: _Number, text: str, *, flipped_crop: bool = False) -> None:
    value, arc, flipped = _parse(text)
    n.text = str(text or "")
    if arc:
        n.arc = True
    if value is None:
        n.value = None
        return
    n.value = value
    if flipped and not flipped_crop:
        n.turn = (n.turn + 180) % 360


def _read_numbers(path: Path, page: _Page, nums: list, g: float, params: dict, reader, should_stop,
                  sha: str, flags: list) -> str:
    """认这一页的数字。认成了（哪怕有几块是「#」）回空串；整页一块都没认回来回原因。"""
    cached = _load_cache(sha, page.no, len(nums))
    if cached is None:
        crops = _crops_for(path, page, nums, g, params, flip=False)
        texts, why = reader(crops, should_stop, int(params["read_batch"]))
        if why and not texts:
            flags.append(f"第 {page.no} 页图上的尺寸没读出来：{why}")
            return why
        if texts and len(texts) == len(nums):
            _save_cache(sha, page.no, len(nums), texts)
        cached = texts
    for i, n in enumerate(nums):
        if i in cached:
            _apply_reading(n, cached[i])
    return ""


def _reread(path: Path, page: _Page, nums: list, g: float, params: dict, reader, should_stop, *,
            flip: bool) -> dict:
    """转 180° 再认一遍：认出了数的那几块换成新的数。回 {id(块): 新认出的数}（没认出的不在里面）。"""
    if should_stop is not None and should_stop():
        return {}
    crops = _crops_for(path, page, nums, g, params, flip=flip)
    texts, _why = reader(crops, should_stop, int(params["read_batch"]))
    got: dict = {}
    for i, n in enumerate(nums):
        if i in texts:
            value, arc, _flipped = _parse(texts[i])
            if arc:
                n.arc = True
            if value is not None:
                n.value = value
                n.text = texts[i]
                got[id(n)] = value
    return got


# ---------------------------------------------------------------- 对外

def read_pdf_figures(path, *, read_dims: bool = False, reader=None, strong_reader=None,
                     should_stop=None, params: dict | None = None) -> FeatureIndex:
    """一份矢量图纸 PDF → 每片玻璃（编号、块数、异形 / 矩形、高宽）。不抛。

    `read_dims`：要不要认图上描出来的尺寸数字（要花一次视觉模型）。不认时高宽只在图上的标注本来就是
    文字的时候才有。`reader` / `strong_reader`：认字的（测试打桩用），缺省是视觉模型与它强一档的那个。"""
    p = Path(str(path))
    out = FeatureIndex(counted=False)
    prm = load_params(params)
    from bll.dwg.features import load_params as feature_params

    fp = feature_params()
    # 写成字的半径 / 直径（「R1143」）长得像编号：不当编号、读成那一片的半径（同 DWG 那条路，2026-11-16）
    from bll.dwg.features import label_matcher, note_patterns

    label_re = label_matcher(str(fp["label_pattern"]), fp)
    note_pats = note_patterns(fp)
    qty_re = re.compile(str(fp["qty_pattern"]))
    pages, total, why = _read_pages(p, int(prm["max_pages"]), int(prm["max_objects"]))
    if why:
        out.flags.append(why)
    if total > len(pages):
        out.flags.append(f"这份 PDF 共 {total} 页，只读了前 {len(pages)} 页")
    asked = read_dims
    unread: dict = {}
    if read_dims:
        unready = vision_ready()
        if unready and reader is None:
            read_dims = False
            unread["why"] = unready
        if read_dims and reader is None:
            reader = vision_reader()
            from bll.formats.pdf_excel_scan import strong_model

            strong = strong_model()
            strong_reader = vision_reader(strong) if strong_reader is None else strong_reader
        elif read_dims and strong_reader is None:
            strong_reader = reader
    sha = _sha(p) if read_dims else ""
    for page in pages:
        if page.error:
            out.flags.append(page.error)
            continue
        if should_stop is not None and should_stop():
            break
        try:
            figs = _read_page_figures(p, page, prm, label_re, qty_re, read_dims=read_dims, reader=reader,
                                      strong_reader=strong_reader, should_stop=should_stop, sha=sha,
                                      flags=out.flags, unread=unread, notes=note_pats, loose=out.loose_dims)
        except Exception as exc:            # noqa: BLE001 - 一页读坏了别拖累别的页
            print(f"[pdf_figures] {p.name} 第 {page.no} 页读坏了: {exc!r}", file=sys.stderr, flush=True)
            out.flags.append(f"第 {page.no} 页的线条没读成")
            continue
        out.figures.extend(figs)
    if should_stop is not None and should_stop() and read_dims:
        unread["why"] = unread.get("why") or "已停下"
        unread["n"] = max(1, unread.get("n", 0))
    out.dims_unread = int(unread.get("n", 0)) if out.figures else 0
    out.dims_why = (str(unread.get("why") or "") or ("没要认图上的尺寸" if not asked else "")) if out.dims_unread else ""
    if out.figures:
        odd = sum(1 for f in out.figures if f.shape == "异形")
        sized = sum(1 for f in out.figures if f.width and f.height)
        # 种数与片数分开说（2026-11-24 比对组3：5 种、标题上写着一共 7 件，原先说成「图上读出 5 片玻璃」）
        qtys = [f.qty for f in out.figures]
        total = sum(qtys) if all(q is not None for q in qtys) else None
        bits = [f"图上读出 {len(out.figures)} 种玻璃、共 {total} 片" if total is not None and total != len(out.figures)
                else f"图上读出 {len(out.figures)} 片玻璃"]
        if odd:
            kinds: dict = {}
            for f in out.figures:
                if f.shape == "异形" and f.kind and not f.kind.startswith("异形"):
                    kinds[f.kind] = kinds.get(f.kind, 0) + 1
            named = "、".join(f"{k} {n} 片" for k, n in kinds.items())
            bits.append(f"其中异形 {odd} 片" + (f"（{named}）" if named else ""))
        bits.append(f"{sized} 片有高宽" if sized else "高宽没读出")
        out.note = "，".join(bits)
    return out
