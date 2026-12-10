"""从图纸里读出「每一片玻璃是什么」：编号、数量、宽高、配置、加工图号（2026-09-21）。

定位
----
用户原话：「dwg 的文件并不能做到自动分页，且就算做到了自动分页之后也不能把每一张图的编号
和信息对应上，且对应上了也没有把信息以一个合适的格式导出。」——`sheets.py` 管前半句
（切成小图），本模块管中间那半句：**每张小图上有哪几片玻璃、每片是什么**。
`bll/formats/drawing_sheets.py` 再把两边并成一份人能看的清单（后半句）。

2026-09-14 在真实编号图上量过、一直没落代码的那件事，就落在这里：
`02-玻璃编号图.dwg` 与同批料单逐实例对照（n=194），玻璃编号双向 73/73、加工图号 194/194、
配置逐字 194/194、数量 73/73、尺寸 ±1mm 194/194。今天（2026-09-21）拿库里那份料单
（material_lists id=14，75 行）重新核了一遍：BL-101 1736×4653.8×1、BL-102 1614.75×3554×2、
BL-105 1971×4653.8×8、BL-217 ×11、BL-408 ×10，图上读出来的与料单逐项相同。

三种「一片玻璃」的形态，硬度递减，**一份图上三种都跑，按编号去重（块 > 轮廓 > 裸文字）**
--------------------------------------------------------------------------------------
- **块属性件**（编号图）：一个带属性的 INSERT = 一片。tag 名由绘图室定（这一家是
  `BH`=编号、`BZ`=配置、`JGTH`=加工图号、`BZ2`=备注），对照表在 `config/dwg.yaml` 的
  `pieces` 段（铁律 4）。**尺寸取块定义里最大的那个闭合矩形 × 块缩放**——真实块里有两个
  矩形（外框与 3mm 内缩的边线），取小的就错 6mm；块里那两条 DIMENSION 的测量值
  （`actual_measurement`，组码 42）用来**交叉自证**：对得上才敢说「块内矩形」，
  对不上如实标出。**数量 = 同一个编号出现了几次**（真实图 BL-105 画了 8 次、料单写 8 片）。
  同一个编号画成了两种尺寸（真实图 BL-414：1654.0 与 1654.3）→ **宽高留空、两个数都写进
  「要注意的」**，不替图挑一个（铁律 3）。
  编号不像玻璃编号的（`120X60X4方钢`、`隔热条-…`）归到 `others`，不混进玻璃清单。
- **轮廓 + 编号文字**（没有块的编号图、本仓自己出的编号图）：一个闭合轮廓里落着一条像编号的
  文字 = 一片。轮廓来自闭合 LWPOLYLINE / POLYLINE，以及**由 LINE 首尾相接围成的纯环**
  （每个顶点度数恰为 2；带 T 字接头或缺口的链不算——那种「差一条线才闭合」的形，
  硬闭合就是编一条边）。轮廓是正放矩形时宽高就是它的边长（`轮廓矩形`）；不是矩形（异形）
  就给外接矩形并标明（`轮廓外接矩形（异形）`）。轮廓里若还写着 `1736×4653.8` / `数量8片`
  这种文字，照原文解析进来（本仓 `numbering_plan.py` 出的图就是这么写的）。
  图上的 DIMENSION，**两个定义点都落在这个轮廓的顶点上**才算是量它的（`dims`），
  不按远近凑（同 `sheets.py` 口径 2：绝不就近归属）。
  一条编号落进几层嵌套轮廓时取**最里面那层**（框 > 玻璃，里层才是它自己的）。
- **裸编号文字**：像编号、却不在任何轮廓里的文字。只给编号与出现次数，尺寸列空着，
  「要注意的」写明「图上只有编号，没找到围着它的轮廓」。真实 `北立面异形玻璃尺寸.dwg`
  的 56 条编号里大多数是这种——形是用散线画的、还缺口，读不出就说读不出。

2026-11-16 补的（用户：「没法读出 CAD 文件里面的半径直径弧长等内容，需要对于圆形、椭圆形、梯形、平行四边形等形状进行读取上的加强」）
--------------------------------------------------------------------------------------
- **圆（CIRCLE）、整个椭圆（ELLIPSE）里写着编号也是一片**：宽高是直径（椭圆是外接框），`shape` 写「圆形」「椭圆形」、
  `shape_dims` 写「直径 1200、半径 600」。索引圈、轴号圈不算（圈的短边不到编号字高的 `features.round_min_text_ratio` 倍）。
- **带凸度的多段线按圆弧算**：外接框连拱出去的那一截一起算（原先只按顶点：拱形玻璃的高少一截拱高；两个顶点、凸度是 1 的
  闭合多段线是一个圆，原先点太少、不算轮廓）。
- **异形轮廓说得出是什么形**（`bll/dwg/shapes`）：梯形、平行四边形、三角形、拱形、圆角矩形…，关键尺寸写在 `shape_dims`
  （图上量的）；宽高照旧是外接矩形。
- **「R800」「Ø1200」这种写成字的半径 / 直径不当玻璃编号**（判据同 `features.curve_notes`）：真图上一条「R1143」原先被认成
  一片只有编号的玻璃。

做不到的（写在这里免得后人顺手取，铁律 3）
------------------------------------------
- **加工图上不读尺寸**。参数化加工图的玻璃轮廓是同一个占位矩形（真实 01 图 59 张全是
  783.17×441.80，济钢那份 43 张全是 200×150，金茂 566×400），标注文字就是字面「W」「H」。
  本模块只在**轮廓里落着编号文字**时才把轮廓当成一片玻璃——加工图的占位矩形里没有编号
  （里面写的是「玻璃标签」「外视面」），天然不会被认成玻璃。
- **天正 / 代理实体读不出**（真实编号图 199 个 `TCH_*` / `ACAD_PROXY_ENTITY`，
  北立面那份 220 个 `PUB_DIM`），它们里面的文字与尺寸不在清单里——要报数。
- **编号像不像玻璃编号**只此一份判据：`bll/dwg/glass_no.py`（2026-11-28，读图回归网第二步），按上下文分档——
  一条字光秃秃写在图上只认严格那一档（`BL-101` / `B-XY-01` / `YPBL-001` / `C001`）；落在轮廓里、写在「编号」块属性里
  再认带短横的（`py-1` / `G8-01` / `GL01b-02-13`）；表格那一格再认短代号（`C1`）；加工图号（`JG-BL-001`）、规范号哪儿都不认。
  `A3`、`22.090`、`Low-E` 不认。判错的两种后果都看得见：漏的落在 `sheets.py` 的文字清单里，多认的会带着「只有编号」的说明。
- **「宽x高(编号)」写在一条字里**（天津百泰那份：`8404x1134.09(NL-16)`）：一条字就是一片，宽高照写的先后。
- **孔与门夹那一路认出、这边没认出的编号并进来**（`merge_features`，2026-11-28）：同一份图纸两张清单原先各认各的
  （电动门 py-1…py-8B 在「孔与门夹」里有、玻璃清单里一片没有；PRADA 的「A1号=1件」同样）。

说给人听的尺寸、标注与旋转角一律 `numfmt.fmt_num(x, 3)`（2026-10-04 卡顿与瘦身第五波 W21）：原先是
`%g`，只留 6 位有效数字——12345.67 与 12345.68 两种尺寸在「画成了 2 种尺寸」那句里都印成 12345.7，
同一句话里摆出两个一模一样的数。

零 Qt、不读库、不写文件（铁律 9）。
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from bll.dwg import shapes
from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import SNAP as _SNAP
from bll.dwg.geom import anchor as _anchor
from bll.dwg.geom import bbox as _bbox
from bll.dwg.geom import dropped_tch, dwg_params, flip, tags_of
from bll.dwg.geom import is_axis_rect as _is_axis_rect
from bll.dwg.geom import point_in_polygon as _point_in_polygon
from bll.dwg.geom import poly_points as _poly_points
from bll.dwg.geom import xy as _xy
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

_DEFAULTS: dict = {
    # 块属性 tag → 字段。**按出现顺序找，第一个命中的算**；翻不出的原样留在 raw_tags。
    "glass_no_tags": ["BH", "编号", "玻璃编号", "BLBH", "GLASS_NO", "NO"],
    "config_tags": ["BZ", "配置", "玻璃配置", "PZ", "CONFIG"],
    "drawing_no_tags": ["JGTH", "加工图号", "图号", "TH", "DWG_NO"],
    "note_tags": ["BZ2", "备注", "BZ1", "REMARK"],
    "qty_tags": ["SL", "数量", "QTY"],
    # 「像一个编号」那几格（label_pattern 等）在 `bll/dwg/glass_no.DEFAULTS`，同在 dwg.yaml 的 pieces 段（2026-11-28）
    # 轮廓里写着的尺寸 / 数量文字（本仓 numbering_plan 出的图就是这两种写法）
    "size_text_pattern": r"^(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)$",
    "qty_text_pattern": r"^数量\s*(\d+)\s*片?$",
    # 图上的配置写法：以这些开头的整段文字当成「玻璃配置（图上原文）」（加工图技术要求里的那一句）
    "config_hint_prefixes": ["玻璃配置为", "玻璃规格为", "玻璃选用", "玻璃配置：", "玻璃配置:",
                             "配置：", "配置:"],
    # 窗型图那种表格（2026-09-22 客户微信发来的「格拉斯1045」实见）：一格标签、右边同一行一格值
    # ——「门窗编号 | C1」「门窗数量 | 1樘」「玻璃规格 | 5G+24A+6G双层钢化中空玻璃」。
    # 标签文字要**整格就是**这几个词（可带冒号），别放宽成「包含」。
    "form_no_labels": ["门窗编号", "玻璃编号", "编号", "窗号", "门窗号"],
    "form_qty_labels": ["门窗数量", "玻璃数量", "数量"],
    "form_config_labels": ["玻璃规格", "玻璃配置", "配置", "规格"],
    # 值格离标签格最多多少个字高：真实表上值格 4.8 倍、再右边的下一个标签 15 倍——
    # 空模板里值格是空的，不设上限就会抓到下一个标签（实跑抓到过「门窗类型」）
    "form_value_max_gap_h": 12.0,
    # 轮廓的边长范围（图纸单位，一般是 mm）：太小是符号，太大是图框 / 立面总轮廓
    "min_outline": 100.0,
    "max_outline": 20000.0,
    # 块内矩形与块内标注对得上的容差（mm）
    "size_tol": 1.0,
    # LINE 数超过这个数就不去找 LINE 围成的环（真实编号图 Model 有 31 万条 LINE，
    # 全建图要好几秒，而那种图的玻璃本来就是块）
    "max_lines_for_loops": 60000,
}

_FIELD_TAG_KEYS = ("glass_no_tags", "config_tags", "drawing_no_tags", "note_tags", "qty_tags")
_FIELD_OF_KEY = {"glass_no_tags": "glass_no", "config_tags": "config",
                 "drawing_no_tags": "drawing_no", "note_tags": "note", "qty_tags": "qty"}


def load_params(overrides: dict | None = None) -> dict:
    """限值 / 词表现读现用（铁律 4）。**代码层缺省与 YAML 一致**：装过老版本的机器上
    `dwg.yaml` 没有 `pieces` 段（升级机器读不到新增配置段那个坑），照缺省跑。
    读法只此一份：`geom.dwg_params`（2026-10-04 第五波 W21，与 sheets / pdf_* 原先各一份）。"""
    return dwg_params("pieces", _DEFAULTS, overrides)


# ── 结构 ──────────────────────────────────────────────────────────────────
@dataclass
class Piece:
    """一个编号的玻璃（同一编号画了几次就合成一行，`qty` 记次数）。"""

    glass_no: str = ""
    qty: int | None = 0          # None = 图上没写数量（表格那一路），不按 1 算、不按 0 算
    width: float | None = None
    height: float | None = None
    size_from: str = ""          # 块内矩形 / 轮廓矩形 / 轮廓外接矩形（异形） / 图上文字 / 空
    config: str = ""
    drawing_no: str = ""
    note: str = ""
    dims: list[float] = field(default_factory=list)      # 图上量这一片的标注值（原样）
    sheets: list[str] = field(default_factory=list)      # 出现在哪几张小图上（标题）
    space: str = ""
    method: str = ""             # block / outline / label
    raw_tags: dict[str, str] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)       # 要注意的：尺寸不一致 / 异形 / 只有编号…
    is_glass: bool = True
    #: 这一片在图上画在哪几处：(布局名, x, y)，一处一条（块是块内最大矩形的中心、轮廓是包围盒中心、
    #: 只有编号 / 表格的是那条文字的位置）。编号对照图在这几处画圈（`bll/dwg/bubbles`，2026-10-21）
    marks: list[tuple[str, float, float]] = field(default_factory=list)
    #: 轮廓具体是什么形（圆形 / 椭圆形 / 梯形 / 平行四边形 / 拱形…，`bll/dwg/shapes`，2026-11-16）；正放的矩形、块、只有编号的空着
    shape: str = ""
    #: 这种形状的关键尺寸，图上量的（「直径 1200、半径 600」「上底 800、下底 1200、高 1500…」）
    shape_dims: str = ""
    #: 异形轮廓贴着外接框的几条边：宽1、宽2…、高1、高2…（2026-11-24，`shapes.side_values`，读法同 `features.settle_sides`）。
    #: 只有一个值的空着；最大的那个恒等于 `width` / `height`。同一个编号几处画得不一样按第一处、说一句
    box_widths: list[float] = field(default_factory=list)
    box_heights: list[float] = field(default_factory=list)
    #: 同一个编号几处画出了几种尺寸时那几种（宽高留空）：`merge_features` 拿孔与门夹那一路的认法对一下（2026-11-28）
    size_options: list[tuple[float, float]] = field(default_factory=list, repr=False)


@dataclass
class PieceIndex:
    """一份图纸上读出来的全部玻璃 + 读不出 / 说不清的东西。"""

    path: str = ""
    pieces: list[Piece] = field(default_factory=list)        # 玻璃（块 / 轮廓）
    labels_only: list[Piece] = field(default_factory=list)   # 只有编号文字，没轮廓
    others: list[Piece] = field(default_factory=list)        # 带编号属性但不像玻璃（型材等）
    drawing_refs: dict[str, list[str]] = field(default_factory=dict)   # 加工图号 → 玻璃编号
    config_texts: list[str] = field(default_factory=list)    # 图上写着「玻璃配置为…」的整句
    conflicts: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.pieces or self.labels_only)

    @property
    def total_qty(self) -> int:
        return sum(p.qty or 0 for p in self.pieces)


# ── 几何 ──────────────────────────────────────────────────────────────────
# 坐标 / 多边形 / 矩形那几把小工具在 `bll/dwg/geom.py`，与 `sheets.py` 共用一份判据。


def _sides_of(ring, pts, bb, size, marks) -> tuple[list, list]:
    """一处异形轮廓的宽1、宽2…、高1、高2…（`shapes.box_sides` → `side_values`）：带弧的多段线用拼好的那一圈，别的按顶点连成一圈；
    `size` 是这一处定下来的 (宽, 高)，`marks` 是量这一圈的标注值。只有一个值的回空列表。"""
    edges = ring or [shapes.line(pts[k], pts[(k + 1) % len(pts)]) for k in range(len(pts))]
    widths, heights = shapes.box_sides(edges, 0.5)
    return (shapes.side_values(widths, size[0], bb[2] - bb[0], marks),
            shapes.side_values(heights, size[1], bb[3] - bb[1], marks))


def _line_loops(lines, limit: int) -> tuple[list[list[tuple[float, float]]], str]:
    """由 LINE 首尾相接围成的**纯环**。返回 (环列表, 为什么没找 / 空串)。

    只认「每个顶点度数恰为 2」的连通分量——有 T 字接头、缺口、分叉的一律不算：
    那种「差一条线才闭合」的形，硬闭合就是替图补一条边（铁律 3）。
    """
    if len(lines) > limit:
        return [], (f"图上有 {len(lines)} 条散线，超过 {limit} 条，没去找由散线围成的轮廓"
                    "（这种图的玻璃一般是块，块那一路照读）。")

    def key(x: float, y: float) -> tuple[int, int]:
        return (int(round(x / _SNAP)), int(round(y / _SNAP)))

    adj: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    coord: dict[tuple[int, int], tuple[float, float]] = {}
    for ln in lines:
        try:
            a = _xy(ln, ln.dxf.start)
            b = _xy(ln, ln.dxf.end)
        except Exception:                    # noqa: BLE001
            continue
        ka, kb = key(*a), key(*b)
        if ka == kb:
            continue
        adj[ka].append(kb)
        adj[kb].append(ka)
        coord.setdefault(ka, a)
        coord.setdefault(kb, b)

    seen: set[tuple[int, int]] = set()
    loops: list[list[tuple[float, float]]] = []
    for start in list(adj):
        if start in seen:
            continue
        # 先把整个连通分量找出来，看是不是全 2 度
        comp: list[tuple[int, int]] = []
        stack = [start]
        seen.add(start)
        pure = True
        while stack:
            v = stack.pop()
            comp.append(v)
            if len(adj[v]) != 2:
                pure = False
            for w in adj[v]:
                if w not in seen:
                    seen.add(w)
                    stack.append(w)
        if not pure or len(comp) < 3:
            continue
        # 全 2 度的连通分量就是一个环：沿着走一圈
        ring = [start]
        prev, cur = None, start
        while True:
            nxt = [w for w in adj[cur] if w != prev]
            if not nxt:
                break
            nxt_v = nxt[0] if prev is None or nxt[0] != prev else nxt[-1]
            if nxt_v == start:
                break
            ring.append(nxt_v)
            prev, cur = cur, nxt_v
            if len(ring) > len(comp):
                break
        if len(ring) == len(comp):
            loops.append([coord[k] for k in ring])
    return loops, ""


def _bulged_ring(e) -> list | None:
    """带凸度（圆弧段）的闭合多段线 → 一圈的边（`shapes.Edge`）；没有凸度、不闭合、拼不成一圈回 None（照旧按顶点读）。"""
    t = e.dxftype()
    try:
        if t == "LWPOLYLINE":
            if not e.has_arc:
                return None
            closed = bool(e.closed)
        elif t == "POLYLINE":
            if not e.is_2d_polyline or not any(abs(float(v.dxf.get("bulge", 0.0) or 0.0)) > 1e-9 for v in e.vertices):
                return None
            closed = bool(e.is_closed)
        else:
            return None
        edges = []
        for v in e.virtual_entities():
            vt = v.dxftype()
            if vt == "LINE":
                a, b = _xy(v, v.dxf.start), _xy(v, v.dxf.end)
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) > 1e-9:
                    edges.append(shapes.line(a, b))
            elif vt == "ARC":
                sp, ep = v.start_point, v.end_point
                edges.append(shapes.arc(_xy(v, v.dxf.center), float(v.dxf.radius), (float(sp.x), float(sp.y)),
                                        (float(ep.x), float(ep.y)), ccw=not flip(v)))
            if len(edges) > 400:
                return None
        if len(edges) < 2:
            return None
        if not closed and abs(edges[0].a[0] - edges[-1].b[0]) + abs(edges[0].a[1] - edges[-1].b[1]) > _SNAP:
            return None
        return shapes.chain(edges, 0.5)
    except Exception:                        # noqa: BLE001 - 畸形多段线：照旧按顶点读
        return None


def _poly_shape(pts: list[tuple[float, float]]):
    """只有直边的轮廓（顶点表）是什么形。"""
    return shapes.describe([shapes.line(pts[k], pts[(k + 1) % len(pts)]) for k in range(len(pts))])


# ── 块属性件 ──────────────────────────────────────────────────────────────
#: 块引用的属性 → {tag: 文字}：与 sheets 同一份（`geom.tags_of`，2026-10-04 第五波 W21 起）
_tags_of = tags_of


def _map_tags(raw: dict[str, str], params: dict) -> dict[str, str]:
    """tag 原文 → 字段。**按词表顺序找第一个命中的**，翻不出的不写这一格。"""
    out: dict[str, str] = {}
    for key in _FIELD_TAG_KEYS:
        for tag in params[key]:
            if tag in raw and raw[tag] and raw[tag] != tag:
                out[_FIELD_OF_KEY[key]] = raw[tag]
                break
    return out


def _block_shapes(doc, insert) -> tuple[list[tuple[float, float]], list[float], list]:
    """块定义里的闭合矩形（× 缩放）、DIMENSION 测量值（× 缩放）、别的闭合轮廓 [(宽, 高, 顶点表)]（× 缩放）。"""
    block = doc.blocks.get(str(insert.dxf.name or ""))
    if block is None:
        return [], [], []
    sx = abs(float(insert.dxf.xscale or 1.0))
    sy = abs(float(insert.dxf.yscale or 1.0))
    rects: list[tuple[float, float]] = []
    dims: list[float] = []
    others: list = []
    for e in block:
        t = e.dxftype()
        if t in ("LWPOLYLINE", "POLYLINE"):
            pts = _poly_points(e)
            if not pts:
                continue
            x0, y0, x1, y1 = _bbox(pts)
            if _is_axis_rect(pts):
                rects.append(((x1 - x0) * sx, (y1 - y0) * sy))
            else:
                others.append(((x1 - x0) * sx, (y1 - y0) * sy, pts))
        elif t == "DIMENSION":
            try:
                v = float(e.dxf.actual_measurement)
            except Exception:                # noqa: BLE001 - 没有组码 42 的标注不算
                continue
            if v > 0:
                dims.append(v * sx)          # 块内一般等比缩放，取 x 向
    return rects, dims, others


def _size_of_block(doc, insert, params: dict
                   ) -> tuple[tuple[float, float] | None, list[float], str, str]:
    """一个块引用 → (宽, 高) / 块内标注 / 说明 / 异形时是什么形。宽高取**最大**的闭合矩形；转了 90 度就换边。

    块里一个正放的矩形都没有、只画着别的闭合轮廓（卢旺达那两份：动态块画的是直角梯形，2026-11-28）：照轮廓那一路的口径
    给最大那一圈的外接矩形、标明异形（客户表上的宽正是梯形的底边 L2 = 外接框的横向）。"""
    rects, dims, others = _block_shapes(doc, insert)
    kind = ""
    why = ""
    if rects:
        w, h = max(rects, key=lambda r: r[0] * r[1])
        what = "块内矩形"
    elif others:
        w, h, pts = max(others, key=lambda r: r[0] * r[1])
        sh = _poly_shape(pts)
        kind = sh.kind if sh.kind and sh.kind != "矩形" else "异形"
        why = "块里的轮廓不是正放的矩形（异形），给的是外接矩形的宽高"
        what = "块内轮廓的外接矩形"
    else:
        return None, dims, "块里没有闭合矩形，尺寸读不出", ""
    try:
        rot = float(insert.dxf.rotation or 0.0) % 360.0
    except Exception:                        # noqa: BLE001
        rot = 0.0
    if abs(rot - 90.0) < 1e-6 or abs(rot - 270.0) < 1e-6:
        w, h = h, w
    elif rot > 1e-6:
        why = (why + "；" if why else "") + f"块转了 {fmt_num(rot, 3)} 度，宽高按{what}原样给"
    tol = float(params["size_tol"])
    if dims:
        hit_w = any(abs(d - w) <= tol for d in dims)
        hit_h = any(abs(d - h) <= tol for d in dims)
        if not (hit_w and hit_h):
            why = (why + "；" if why else "") + (
                "块内标注与块内矩形对不上（标注 " + "、".join(fmt_num(d, 3) for d in dims[:4])
                + f"，矩形 {fmt_num(w, 3)}×{fmt_num(h, 3)}）")
    return (round(w, 2), round(h, 2)), [round(d, 2) for d in dims], why, kind


def _block_center(doc, insert, cache: dict) -> tuple[float, float] | None:
    """块引用里最大那个闭合矩形的中心，换到 WCS（编号对照图画圈的位置）。没有矩形回 None。

    块内坐标 → WCS 用 ezdxf 自己的 `Insert.matrix44()`（插入点、缩放、旋转、OCS、块基点都算进去，
    ezdxf 1.1.4 与 1.4.4 都有）。同一个块的矩形中心按块名记一次。
    """
    name = str(insert.dxf.name or "")
    if name not in cache:
        local = None
        block = doc.blocks.get(name)
        if block is not None:
            best = None
            for e in block:
                if e.dxftype() not in ("LWPOLYLINE", "POLYLINE"):
                    continue
                pts = _poly_points(e)
                if not pts or not _is_axis_rect(pts):
                    continue
                x0, y0, x1, y1 = _bbox(pts)
                area = (x1 - x0) * (y1 - y0)
                if best is None or area > best[0]:
                    best = (area, ((x0 + x1) / 2.0, (y0 + y1) / 2.0))
            local = best[1] if best else None
        cache[name] = local
    local = cache[name]
    if local is None:
        return None
    try:
        p = insert.matrix44().transform((local[0], local[1], 0.0))
        return float(p[0]), float(p[1])
    except Exception:                        # noqa: BLE001 - 换不过去就退回插入点
        return None


def _sheets_of(index, space_name: str, x: float, y: float) -> list[str]:
    if index is None:
        return []
    from bll.dwg.sheets import _contains

    return [s.title for s in index.sheets if s.space == space_name and _contains(s.rect, x, y)]


def _in_frame_sheet(index, space_name: str, x: float, y: float) -> bool:
    """这个点落在「图框块」那种小图里（加工图图幅）。"""
    if index is None:
        return False
    from bll.dwg.sheets import _contains

    return any(s.kind == "frame" and s.space == space_name and _contains(s.rect, x, y)
               for s in index.sheets)


_FRAME_CAVEAT = ("这一片落在加工图的图框里；加工图上的轮廓常是示意或按比例画的，"
                 "宽高以料单为准，这里的数只当参考")


# ── 主入口 ────────────────────────────────────────────────────────────────
def read_pieces(doc, index=None, *, params: dict | None = None, path: str = "") -> PieceIndex:
    """把一份 DXF（已 `ezdxf.readfile`）上的玻璃读成清单。

    `index` 传 `sheets.read_sheet_index` 的结果可以把每片归到小图；不传就只出清单。
    **不抛异常**：读不出就返回空清单 + 一句中文人话（铁律 6）。
    """
    cfg = load_params(params)
    out = PieceIndex(path=str(path or getattr(doc, "filename", "") or ""))
    from bll.dwg import features as _features

    fcfg = _features.load_params()
    try:
        # 像不像玻璃编号：`glass_no` 那一份，按上下文分档（2026-11-28）；「R800」「Ø1200」这种写成字的半径 / 直径不当编号
        # （2026-11-16；判据同 features 那一份）
        from bll.dwg import glass_no

        rules = glass_no.Rules(note_pats=_features.note_patterns(fcfg))
        size_re = re.compile(cfg["size_text_pattern"])
        qty_re = re.compile(cfg["qty_text_pattern"])
        # 轮廓里写的「2块」「3片」（`features` 段的 `qty_pattern`，孔与门夹那张清单认的就是它，2026-11-16）：原先这边只认本仓
        # 编号图的「数量8片」，客户图上写「2块」的按画了几次数成 1——同一份图两张清单的数量对不上，收件箱取的是这一张
        # （真模型跑现画的异形图时查出）。**「N块」写的是这个编号一共几片，不是这一处几片**：同一个编号画了几处
        # （内外两片、两个视图）各写一遍的不相加（真图上 BL-01 两处各写「8块」，立面上正是 8 片）
        total_re = re.compile(str(fcfg["qty_pattern"]))
    except re.error as exc:
        out.note = f"config/dwg.yaml 的 pieces 段里有一条正则写错了（{exc}），这一次没读玻璃。"
        return out

    spaces: list[tuple[str, object]] = []
    try:
        for layout in doc.layouts:
            name = str(layout.name)
            spaces.append((name, doc.modelspace() if name == "Model" else doc.layouts.get(name)))
    except Exception:                        # noqa: BLE001
        spaces = [("Model", doc.modelspace())]

    # —— 第一路：块属性件 ——
    occurrences: dict[str, list[dict]] = defaultdict(list)
    centers: dict[str, tuple[float, float] | None] = {}
    proxy = 0
    for space_name, space in spaces:
        for e in space:
            t = e.dxftype()
            if t.startswith("ACAD_PROXY") or t.startswith("TCH_"):
                proxy += 1
                continue
            if t != "INSERT" or not e.attribs:
                continue
            raw = _tags_of(e)
            fields = _map_tags(raw, cfg)
            no = fields.get("glass_no", "")
            if not no:
                continue
            size, dims, why, kind = _size_of_block(doc, e, cfg)
            x, y = _xy(e, e.dxf.insert)
            mid = _block_center(doc, e, centers) or (x, y)
            occurrences[no].append({
                "space": space_name, "x": x, "y": y, "mid": mid, "size": size, "dims": dims, "why": why, "kind": kind,
                "fields": fields, "raw": raw, "sheets": _sheets_of(index, space_name, x, y),
            })

    for no, occ in occurrences.items():
        piece = Piece(glass_no=no, qty=len(occ), method="block", space=occ[0]["space"])
        # 写在「编号」类属性里就是上下文：带短横的（GL01b-02-13，卢旺达那两份）也认
        piece.is_glass = rules.in_outline(no)
        piece.raw_tags = dict(occ[0]["raw"])
        for key in ("config", "drawing_no", "note"):
            vals = list(dict.fromkeys(o["fields"].get(key, "") for o in occ if o["fields"].get(key)))
            if len(vals) > 1:
                piece.flags.append(f"同一个编号的 {len(occ)} 处{_ZH[key]}写得不一样：" + " / ".join(vals))
            setattr(piece, key, " / ".join(vals))
        declared = [o["fields"].get("qty", "") for o in occ if o["fields"].get("qty")]
        if declared:
            piece.flags.append("块属性里另写着数量 " + "、".join(dict.fromkeys(declared))
                               + f"，清单按图上画了 {len(occ)} 次算")
        sizes = list(dict.fromkeys(o["size"] for o in occ if o["size"]))
        if len(sizes) == 1:
            piece.width, piece.height = sizes[0]
            kinds = list(dict.fromkeys(o["kind"] for o in occ if o["kind"]))
            piece.size_from = "块内轮廓的外接矩形（异形）" if kinds else "块内矩形"
            if kinds:
                piece.shape = " / ".join(kinds)
        elif len(sizes) > 1:
            piece.flags.append(
                f"图上把这个编号画成了 {len(sizes)} 种尺寸："
                + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in sizes) + "，宽高列留空")
            out.conflicts.append(f"{no}：图上有 {len(sizes)} 种尺寸（"
                                 + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in sizes) + "）")
        whys = list(dict.fromkeys(o["why"] for o in occ if o["why"]))
        piece.flags.extend(whys)
        piece.dims = sorted({d for o in occ for d in o["dims"]})
        piece.sheets = list(dict.fromkeys(t for o in occ for t in o["sheets"]))
        piece.marks = [(o["space"], o["mid"][0], o["mid"][1]) for o in occ]
        (out.pieces if piece.is_glass else out.others).append(piece)

    known = {p.glass_no for p in out.pieces} | {p.glass_no for p in out.others}

    # —— 第二 / 三路：轮廓 + 编号文字、裸编号文字 ——
    for space_name, space in spaces:
        outlines: list[tuple[list[tuple[float, float]], tuple[float, float, float, float]]] = []
        lines = []
        # 带弧的多段线、圆、椭圆（2026-11-16）：这一圈是什么形（按顶点表那个 list 对象认）；圆与椭圆另记短边，挡索引圈用
        shape_of: dict[int, object] = {}
        round_short: dict[int, float] = {}
        ring_of: dict[int, list] = {}          # 带弧的多段线拼好的那一圈（分宽1、宽2…要它，2026-11-24）
        lo, hi = float(cfg["min_outline"]), float(cfg["max_outline"])
        for e in space:
            t = e.dxftype()
            if t in ("LWPOLYLINE", "POLYLINE"):
                ring = _bulged_ring(e)
                if ring:
                    pts = shapes.polygon(ring)
                    outlines.append((pts, shapes.bbox(ring)))
                    shape_of[id(pts)] = shapes.describe(ring)
                    ring_of[id(pts)] = ring
                    continue
                pts = _poly_points(e)
                if pts:
                    outlines.append((pts, _bbox(pts)))
            elif t == "LINE":
                lines.append(e)
            elif t == "CIRCLE":
                try:
                    c, r = _xy(e, e.dxf.center), float(e.dxf.radius)
                except Exception:            # noqa: BLE001
                    continue
                if lo <= 2 * r <= hi:
                    pts = shapes.polygon(shapes.circle_edges(c, r))
                    outlines.append((pts, (c[0] - r, c[1] - r, c[0] + r, c[1] + r)))
                    shape_of[id(pts)] = shapes.describe_circle(r)
                    round_short[id(pts)] = 2 * r
            elif t == "ELLIPSE":
                try:
                    span = (float(e.dxf.end_param) - float(e.dxf.start_param)) % (2 * 3.141592653589793)
                    if 1e-6 < span < 2 * 3.141592653589793 - 1e-6:
                        continue             # 椭圆弧：不是一圈
                    c = e.dxf.center
                    major = (float(e.dxf.major_axis.x), float(e.dxf.major_axis.y))
                    ratio = float(e.dxf.ratio)
                    cx = -float(c.x) if flip(e) else float(c.x)
                    mj = (-major[0], major[1]) if flip(e) else major
                    box = shapes.ellipse_bbox((cx, float(c.y)), mj, ratio)
                    half = (major[0] ** 2 + major[1] ** 2) ** 0.5
                except Exception:            # noqa: BLE001
                    continue
                if lo <= box[2] - box[0] <= hi and lo <= box[3] - box[1] <= hi:
                    pts = shapes.ellipse_points((cx, float(c.y)), mj, ratio)[:-1]
                    outlines.append((pts, box))
                    shape_of[id(pts)] = shapes.describe_ellipse(half, half * ratio)
                    round_short[id(pts)] = min(box[2] - box[0], box[3] - box[1])
        loops, why_no_loops = _line_loops(lines, int(cfg["max_lines_for_loops"]))
        if why_no_loops:
            out.unreadable.append(f"{space_name}：{why_no_loops}")
        outlines.extend((pts, _bbox(pts)) for pts in loops)
        outlines = [(pts, bb) for pts, bb in outlines
                    if lo <= (bb[2] - bb[0]) <= hi and lo <= (bb[3] - bb[1]) <= hi]
        # 同一片画成里外两道线的只留外圈（2026-10-28 组4 北立面：原先编号归了里圈，B-XY-03 读成 1907，员工写 1955；
        # 判据与 `features` 同一份）
        inners = _features.double_inners([bb for _pts, bb in outlines], float(fcfg["double_outline_mm"]))
        outlines = [o for k, o in enumerate(outlines) if k not in inners]
        round_ratio = float(fcfg["round_min_text_ratio"])

        texts: list[tuple[str, float, float, float]] = []      # (文字, x, y, 字高)
        for e in space.query("TEXT MTEXT"):
            if e.dxftype() == "MTEXT":
                try:
                    raw = mtext_plain(e)
                except Exception:            # noqa: BLE001
                    raw = str(getattr(e.dxf, "text", "") or "")
                h_attr = "char_height"
            else:
                raw = strip_text_codes(str(e.dxf.text or ""))
                h_attr = "height"
            text = raw.strip()
            if not text:
                continue
            for line in text.splitlines():
                line = line.strip()
                if line and any(line.startswith(p) for p in cfg["config_hint_prefixes"]):
                    out.config_texts.append(line)
            pt = _anchor(e)
            if pt is not None:
                try:
                    h = float(getattr(e.dxf, h_attr, 0) or 0)
                except (TypeError, ValueError):
                    h = 0.0
                texts.append((text, pt[0], pt[1], h))

        # 每条文字落在哪个（最里面的）轮廓里
        def innermost(x: float, y: float, h: float = 0.0) -> int | None:
            best, best_area = None, None
            for i, (pts, bb) in enumerate(outlines):
                if not (bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3]):
                    continue
                if not _point_in_polygon(x, y, pts):
                    continue
                # 索引圈、轴号圈：圈里的字几乎占满整个圈，不是一片玻璃（2026-11-16）
                if h > 0 and id(pts) in round_short and round_short[id(pts)] < round_ratio * h:
                    continue
                area = (bb[2] - bb[0]) * (bb[3] - bb[1])
                if best_area is None or area < best_area:
                    best, best_area = i, area
            return best

        by_outline: dict[int, dict] = defaultdict(
            lambda: {"labels": [], "size": None, "qty": None, "below": False, "drawing_nos": []})
        bare: list[tuple[str, float, float]] = []
        sized: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)  # 「宽x高(编号)」不在轮廓里的
        stray: list[tuple[str, float, float]] = []      # 尺寸 / 数量文字，却不在任何轮廓里
        for text, x, y, _h in texts:
            i = innermost(x, y, _h)
            sl = rules.size_label(text)
            if sl is not None:
                # 「8404x1134.09(NL-16)」：编号与宽高写在一条字里（2026-11-28 天津百泰）
                if i is None:
                    sized[sl.no].append((sl.width, sl.height, x, y))
                else:
                    by_outline[i]["labels"].append((sl.no, x, y))
                    if by_outline[i]["size"] is None:
                        by_outline[i]["size"] = (sl.width, sl.height)
                continue
            if rules.drawing_no(text):
                # 加工图号（JG-BL-001）不是玻璃编号；落在一片玻璃的轮廓里就是这一片的加工图号（2026-11-28 组4 北立面）
                if i is not None:
                    by_outline[i]["drawing_nos"].append(text)
                continue
            if rules.strong(text) if i is None else rules.in_outline(text):
                if i is None:
                    bare.append((text, x, y))
                else:
                    by_outline[i]["labels"].append((text, x, y))
                continue
            m_size, m_qty = size_re.match(text), qty_re.match(text)
            if i is None:
                if m_size or m_qty:
                    stray.append((text, x, y))
                continue
            if m_size:
                by_outline[i]["size"] = (float(m_size.group(1)), float(m_size.group(2)))
            elif m_qty:
                by_outline[i]["qty"] = int(m_qty.group(1))
            elif by_outline[i]["qty"] is None:
                m_total = total_re.match(text)
                if m_total:
                    by_outline[i]["qty"] = int(m_total.group(1))
                    by_outline[i]["total"] = True

        # 轮廓**正下方、同一列**里的尺寸 / 数量文字也算它的（本仓 `numbering_plan.py` 出的
        # 编号图把 `1736×4653.8` / `数量8片` 写在片的下面，不在框里）。判据收得很窄：
        # 文字的 x 落在轮廓的 x 跨度里、在底边往下不超过半个轮廓高的范围内、且中间不隔着
        # 别的轮廓——这是人读这种图时的读法，不是「离谁近就算谁的」。
        if stray and by_outline:
            for i, info in by_outline.items():
                x0, y0, x1, y1 = outlines[i][1]
                gap_max = 0.5 * (y1 - y0)
                for text, x, y in stray:
                    if not (x0 <= x <= x1 and (y0 - gap_max) <= y < y0):
                        continue
                    blocked = any(j != i and ob[0] <= x <= ob[2] and y < ob[3] <= y0
                                  for j, (_p, ob) in enumerate(outlines))
                    if blocked:
                        continue
                    m = size_re.match(text)
                    if m and info["size"] is None:
                        info["size"] = (float(m.group(1)), float(m.group(2)))
                        info["below"] = True
                    m = qty_re.match(text)
                    if m and info["qty"] is None:
                        info["qty"] = int(m.group(1))
                        info["below"] = True

        # 图上的标注：两个定义点都在轮廓顶点上才算量它的
        dims_of: dict[int, list[float]] = defaultdict(list)
        if by_outline:
            vertex_index: dict[tuple[int, int], set[int]] = defaultdict(set)
            for i in by_outline:
                for px, py in outlines[i][0]:
                    vertex_index[(int(round(px / _SNAP)), int(round(py / _SNAP)))].add(i)
            for d in space.query("DIMENSION"):
                try:
                    v = float(d.dxf.actual_measurement)
                    p2 = _xy(d, d.dxf.defpoint2)
                    p3 = _xy(d, d.dxf.defpoint3)
                except Exception:            # noqa: BLE001
                    continue
                if v <= 0:
                    continue
                a = vertex_index.get((int(round(p2[0] / _SNAP)), int(round(p2[1] / _SNAP))), set())
                b = vertex_index.get((int(round(p3[0] / _SNAP)), int(round(p3[1] / _SNAP))), set())
                for i in a & b:
                    dims_of[i].append(round(v, 2))

        grouped: dict[str, list[tuple[int, dict, float, float]]] = defaultdict(list)
        for i, info in by_outline.items():
            for text, x, y in info["labels"]:
                grouped[text].append((i, info, x, y))
        for no, hits in grouped.items():
            if no in known:
                continue                     # 块那一路已经读到了，块是权威形态
            piece = Piece(glass_no=no, method="outline", space=space_name)
            qty = 0
            totals: list[int] = []                     # 图上写成「8块」的那几处：写的是这个编号一共几片
            sizes: list[tuple[float, float]] = []
            froms: set[str] = set()
            kinds: list[tuple[str, str]] = []          # 每一处轮廓是什么形、关键尺寸（正放的矩形不记）
            side_sets: list[tuple[list, list]] = []    # 每一处异形轮廓的宽1、宽2…、高1、高2…（2026-11-24）
            dns: list[str] = []                        # 轮廓里另写着的加工图号（2026-11-28）
            tol = float(cfg["size_tol"])
            for i, info, x, y in hits:
                pts, bb = outlines[i]
                dns.extend(info.get("drawing_nos", []))
                if len(info["labels"]) > 1:
                    piece.flags.append("一个轮廓里落着 " + "、".join(t for t, _x, _y in info["labels"])
                                       + f" 共 {len(info['labels'])} 个编号，分不清哪个是它的")
                if info.get("total"):
                    totals.append(int(info["qty"]))
                else:
                    qty += info["qty"] if info["qty"] else 1
                rect_size = (round(bb[2] - bb[0], 2), round(bb[3] - bb[1], 2))
                axis = _is_axis_rect(pts)
                if not axis:
                    sh = shape_of.get(id(pts)) or _poly_shape(pts)
                    if sh.kind and sh.kind != "矩形":
                        kinds.append((sh.kind, sh.text))
                    if id(pts) not in round_short:
                        side_sets.append(_sides_of(ring_of.get(id(pts)), pts, bb, info["size"] or rect_size,
                                                   dims_of.get(i, [])))
                if info["size"]:
                    sizes.append(info["size"])
                    froms.add("轮廓下方的文字" if info["below"] else "轮廓里的文字")
                    if axis and (abs(info["size"][0] - rect_size[0]) > tol
                                 or abs(info["size"][1] - rect_size[1]) > tol):
                        piece.flags.append(
                            f"图上写的 {fmt_num(info['size'][0], 3)}×{fmt_num(info['size'][1], 3)} 与轮廓量出来的 "
                            f"{fmt_num(rect_size[0], 3)}×{fmt_num(rect_size[1], 3)} 对不上，清单按写的那个给")
                elif axis:
                    sizes.append(rect_size)
                    froms.add("轮廓矩形")
                else:
                    sizes.append(rect_size)
                    froms.add("轮廓外接矩形（异形）")
                piece.dims.extend(dims_of.get(i, []))
                piece.marks.append((space_name, (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0))
                piece.sheets.extend(_sheets_of(index, space_name, x, y))
                if _in_frame_sheet(index, space_name, x, y) and _FRAME_CAVEAT not in piece.flags:
                    piece.flags.append(_FRAME_CAVEAT)
            if totals:
                # 写着「N块」的：照写的（几处写的不一样取大的并说出来），不和画了几处相加
                piece.qty = max(totals)
                if len(set(totals)) > 1:
                    piece.flags.append("图上这个编号几处写的块数不一样：" + " / ".join(str(n) for n in dict.fromkeys(totals))
                                       + f"，按 {max(totals)} 算")
            else:
                piece.qty = qty
            uniq = list(dict.fromkeys(sizes))
            if len(uniq) == 1:
                piece.width, piece.height = uniq[0]
                piece.size_from = "、".join(sorted(froms))
            elif len(uniq) > 1:
                piece.flags.append(
                    f"图上把这个编号画成了 {len(uniq)} 种尺寸："
                    + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in uniq) + "，宽高列留空")
                out.conflicts.append(f"{no}：图上有 {len(uniq)} 种尺寸")
                piece.size_options = list(uniq)
            if "轮廓外接矩形（异形）" in froms:
                piece.flags.append("轮廓不是正放的矩形（异形），给的是外接矩形的宽高")
            if side_sets and len(uniq) == 1:
                piece.box_widths, piece.box_heights = side_sets[0]
                if any(s != side_sets[0] for s in side_sets[1:]):
                    piece.flags.append("这个编号几处画得不一样，宽1、宽2…、高1、高2… 按第一处")
            uniq_kinds = list(dict.fromkeys(kinds))
            if uniq_kinds:
                piece.shape = " / ".join(dict.fromkeys(k for k, _t in uniq_kinds))
                piece.shape_dims = " / ".join(t for _k, t in uniq_kinds if t)
            piece.dims = sorted(set(piece.dims))
            piece.sheets = list(dict.fromkeys(piece.sheets))
            if dns and not piece.drawing_no:
                piece.drawing_no = " / ".join(dict.fromkeys(dns))
            out.pieces.append(piece)
            known.add(no)

        # 「宽x高(编号)」写在一条字里、不在任何轮廓里：一条字就是一片（2026-11-28 天津百泰）
        for no, hits in sized.items():
            if no in known:
                continue
            piece = Piece(glass_no=no, qty=len(hits), method="sized", space=space_name)
            uniq = list(dict.fromkeys((w, h) for w, h, _x, _y in hits))
            if len(uniq) == 1:
                piece.width, piece.height = uniq[0]
                piece.size_from = "图上写的「宽x高(编号)」"
            else:
                piece.flags.append(
                    f"图上把这个编号写成了 {len(uniq)} 种尺寸："
                    + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in uniq) + "，宽高列留空")
                out.conflicts.append(f"{no}：图上有 {len(uniq)} 种尺寸")
            if len(hits) > 1:
                piece.flags.append(f"这个编号在图上写了 {len(hits)} 处，按 {len(hits)} 片算")
            piece.marks = [(space_name, x, y) for _w, _h, x, y in hits]
            piece.sheets = list(dict.fromkeys(t for _w, _h, x, y in hits for t in _sheets_of(index, space_name, x, y)))
            out.pieces.append(piece)
            known.add(no)

        bare_count: Counter = Counter(t for t, _x, _y in bare)
        for no, n in bare_count.items():
            if no in known:
                continue
            piece = Piece(glass_no=no, qty=n, method="label", space=space_name)
            piece.marks = [(space_name, x, y) for text, x, y in bare if text == no]
            piece.flags.append("图上只有编号文字，没找到围着它的闭合轮廓，尺寸读不出")
            piece.sheets = list(dict.fromkeys(
                t for text, x, y in bare if text == no for t in _sheets_of(index, space_name, x, y)))
            out.labels_only.append(piece)
            known.add(no)

        # —— 第四路：窗型图那种表格（标签格 + 右边同一行的值格）——
        for piece in _form_pieces(space_name, texts, index, cfg, known, rules):
            out.pieces.append(piece)
            known.add(piece.glass_no)

    # —— 第五路：图上画的横排表格（一行表头 + 数据行，含 ACAD_TABLE，2026-11-28 外协海智和那份）——
    _table_pieces(doc, out, index, known, rules)

    out.pieces.sort(key=lambda p: _natural(p.glass_no))
    out.labels_only.sort(key=lambda p: _natural(p.glass_no))
    out.others.sort(key=lambda p: p.glass_no)
    out.config_texts = list(dict.fromkeys(out.config_texts))
    out.drawing_refs = _drawing_refs(out.pieces)

    proxy += dropped_tch(doc)                   # LibreDWG 转的图里天正实体不输出，数在类表上（2026-10-22）
    if proxy:
        out.unreadable.append(
            f"这张图里有 {proxy} 个天正/代理实体（TCH_* 之类），它们的文字与尺寸读不出来——"
            "清单里没有它们，不是图上没有。")
    out.note = _summary(out)
    return out


_ZH = {"config": "配置", "drawing_no": "加工图号", "note": "备注"}


def _table_pieces(doc, out: PieceIndex, index, known: set[str], rules) -> None:
    """图上画的横排表格（`drawing_tables`）读出的每一行：别的路没读到的编号进玻璃清单（`method="table"`）；
    只读到编号文字、没尺寸的（labels_only）换成表格这一行。同一个编号表里写了几行的按第一行、说一句。"""
    from bll.dwg import drawing_tables
    from bll.dwg.features import norm_no

    try:
        rows = drawing_tables.read_tables(doc, rules)
    except Exception:                        # noqa: BLE001 - 附加的一路，读坏了别拖累整张图
        log.exception("pieces：读图上的表格失败")
        return
    seen: dict[str, Piece] = {}
    labels = {norm_no(p.glass_no): p for p in out.labels_only}
    for r in rows:
        key = norm_no(r.glass_no)
        if key in seen:
            seen[key].flags.append(f"图上的表格里这个编号另有一行（{r.glass_no}），按第一行算")
            continue
        if r.glass_no in known and key not in labels:
            continue
        old = labels.pop(key, None)
        if old is not None:
            out.labels_only.remove(old)
        piece = Piece(glass_no=r.glass_no, qty=r.qty if r.qty is not None else (old.qty if old else None),
                      width=r.width, height=r.height, config=r.config, note=r.note, method="table", space=r.space)
        piece.size_from = "图上的表格" + ("（表头写的单位是米，换成了毫米）" if r.meters else "")
        piece.flags.append("从图上的表格读出（表头：" + " / ".join(r.header) + "）")
        if r.qty is None:
            piece.flags.append("表格里没有写数量（或写的不是整数），数量留空")
        piece.marks = [(r.space, r.x, r.y)]
        piece.sheets = _sheets_of(index, r.space, r.x, r.y)
        out.pieces.append(piece)
        known.add(r.glass_no)
        seen[key] = piece


def _drawing_refs(pieces: list[Piece]) -> dict[str, list[str]]:
    """加工图号 → 写着它的那几个玻璃编号。"""
    refs: dict[str, set[str]] = defaultdict(set)
    for p in pieces:
        for dn in (d.strip() for d in p.drawing_no.split("/") if d.strip()):
            refs[dn].add(p.glass_no)
    return {k: sorted(v, key=_natural) for k, v in sorted(refs.items())}


def merge_features(px: PieceIndex | None, fx, index=None) -> PieceIndex | None:
    """孔与门夹那一路（`features`）认出、这边没认出的编号并进玻璃清单（2026-11-28 读图回归网第二步）。

    同一份图纸原先两张清单各认各的：电动门 py-1…py-8B 画在 LINE 与门夹圆弧拼成的矩形里，这边拼不成闭合环、
    只剩光秃秃的编号文字，那一路沿着线拼得出来；PRADA 那份「A1号=1件」只有那一路认。
    - 这边一个都没有的编号：并进来（`method="feature"`），宽高照那几处轮廓（几处不一样留空、说一句）；块数照图上写的
      「N块」「名字=N件」（写的是这个编号一共几片，几处写的不一样取大的、说一句），都没写按画了几处数；
    - 这边只有编号文字、没找到轮廓的（`labels_only`）：那一路找着了、宽高只有一种，挪进玻璃那一栏、补上宽高；
      块数照图上写的，没写照这边数的；
    - 写成「名字=N件」、哪一片都没挂上的（`FeatureIndex.loose_titles`）：只有名字与块数，进「只有编号」那一栏；
    - 加工详图那几片（`Figure.detail`）不并（`drawing_sheets._details` 另摆一行、带着配置与半径）；反过来，这边按文字认出的
      编号正是某一片详图的（详图框角小表里写的那个，落在外框线里被当成了轮廓里的编号），让给详图：从这边拿掉。不拿掉的话
      详图那一行（按框里的标注量的宽高、弯钢半径）被挤掉，核对那边还会因为「图号与玻璃编号混着」把框外几片当图号剔了；
      块属性、轮廓两路已经读到的别的编号、「其他构件」里的一个都不动。
    不抛：读不了就原样返回。"""
    if px is None or fx is None:
        return px
    from bll.dwg.features import norm_no

    every = list(getattr(fx, "figures", None) or [])
    owned = {norm_no(f.glass_no) for f in every
             if getattr(f, "detail", None) is not None and str(getattr(f, "glass_no", "") or "").strip()}
    changed = False
    if owned:
        def yields(p: Piece) -> bool:
            return p.method != "block" and norm_no(p.glass_no) in owned

        if any(yields(p) for p in list(px.pieces) + list(px.labels_only)):
            px.pieces = [p for p in px.pieces if not yields(p)]
            px.labels_only = [p for p in px.labels_only if not yields(p)]
            changed = True
    figs = [f for f in every
            if str(getattr(f, "glass_no", "") or "").strip() and getattr(f, "detail", None) is None]
    groups: dict[str, list] = defaultdict(list)
    for f in figs:
        groups[norm_no(f.glass_no)].append(f)
    # 这边几处画出了几种尺寸（宽高留空）、那一路几处都只拼出其中一种（哈尔滨附框图 BL-01：一处只读到四边各缩 27 的里线，
    # 那一路两处都拼出外圈）：按那一种，说清另一种是什么（2026-11-28）
    for piece in px.pieces:
        if piece.width is not None or not piece.size_options:
            continue
        sizes = {(round(f.width, 2), round(f.height, 2)) for f in groups.get(norm_no(piece.glass_no), [])
                 if f.width and f.height}
        if len(sizes) != 1:
            continue
        w, h = sizes.pop()
        hit = [o for o in piece.size_options if abs(o[0] - w) <= 1.0 and abs(o[1] - h) <= 1.0]
        if not hit:
            continue
        rest = [o for o in piece.size_options if o not in hit]
        piece.width, piece.height = w, h
        piece.size_from = (piece.size_from + "；" if piece.size_from else "") + "几种尺寸里沿线拼出的那一种"
        piece.flags = [x for x in piece.flags if "宽高列留空" not in x]
        piece.flags.append(f"图上这个编号几处画出了 {len(piece.size_options)} 种尺寸，沿线拼出的轮廓只有 {fmt_num(w, 3)}×{fmt_num(h, 3)}"
                           " 一种，按它算；另" + "、".join(f"{fmt_num(a, 3)}×{fmt_num(b, 3)}" for a, b in rest)
                           + " 多半是里面那一圈线")
        px.conflicts = [c for c in px.conflicts if not c.startswith(f"{piece.glass_no}：")]
        changed = True
    # 弯玻璃的立面配上了它的平面（`features.pair_bent_plans`，哈尔滨两张）：这边按立面量出来的宽是弦长，换成外弧长
    for piece in px.pieces:
        if piece.method == "block":
            continue
        widths = {round(f.width, 2) for f in groups.get(norm_no(piece.glass_no), [])
                  if getattr(f, "unrolled", None) and f.width}
        if len(widths) != 1:
            continue
        w = widths.pop()
        if piece.width is not None and abs(piece.width - w) <= 1.0:
            continue
        if piece.width is not None:
            piece.flags.append(f"弯玻璃：宽照平面图上外面那一面的弧长 {fmt_num(w, 2)}（立面量的 {fmt_num(piece.width, 2)} 是弦长）")
        piece.width = w
        piece.size_from = (piece.size_from + "；" if piece.size_from else "") + "宽是平面图上外面那一面的弧长（弯玻璃）"
        changed = True
    have = {norm_no(p.glass_no) for p in list(px.pieces) + list(px.others)}
    labels = {norm_no(p.glass_no): p for p in px.labels_only}
    for key, fs in groups.items():
        if key in have:
            continue
        sizes = list(dict.fromkeys((f.width, f.height) for f in fs if f.width and f.height))
        declared = [int(f.qty) for f in fs if f.qty]
        old = labels.get(key)
        if old is not None:
            if len(sizes) != 1:
                continue                     # 那一路也没量出一种尺寸：照旧只有编号
            piece, qty = old, (max(declared) if declared else old.qty)
            px.labels_only.remove(old)
            piece.flags = [x for x in piece.flags if "没找到围着它的闭合轮廓" not in x]
        else:
            piece = Piece(glass_no=str(fs[0].glass_no).strip(), space=fs[0].space)
            qty = max(declared) if declared else len(fs)
            piece.marks = [(f.space, *f.center) for f in fs]
            piece.sheets = list(dict.fromkeys(t for f in fs for t in _sheets_of(index, f.space, *f.center)))
        piece.method = "feature"
        piece.qty = qty
        if declared and len(set(declared)) > 1:
            piece.flags.append("图上这个编号几处写的块数不一样：" + " / ".join(str(n) for n in dict.fromkeys(declared))
                               + f"，按 {max(declared)} 算")
        if len(sizes) == 1:
            piece.width, piece.height = sizes[0]
            piece.size_from = "轮廓（沿着图上的线拼出来的）"
            f0 = next(f for f in fs if (f.width, f.height) == sizes[0])
            kind = str(getattr(f0, "kind", "") or "")
            if kind and kind != "矩形":
                piece.shape, piece.shape_dims = kind, str(getattr(f0, "shape_text", "") or "")
            elif getattr(f0, "shape", "") == "异形":
                piece.shape = "异形"
                piece.flags.append("轮廓不是正放的矩形（异形），给的是外接矩形的宽高")
            piece.box_widths = list(getattr(f0, "box_widths", None) or [])
            piece.box_heights = list(getattr(f0, "box_heights", None) or [])
            piece.flags.extend(x for x in getattr(f0, "flags", None) or [] if x not in piece.flags)
        elif len(sizes) > 1:
            piece.flags.append(f"图上把这个编号画成了 {len(sizes)} 种尺寸："
                               + " / ".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in sizes) + "，宽高列留空")
            px.conflicts.append(f"{piece.glass_no}：图上有 {len(sizes)} 种尺寸")
        dns = list(dict.fromkeys(f"图{f.drawing_no}" for f in fs if getattr(f, "drawing_no", "")))
        if dns and not piece.drawing_no:
            piece.drawing_no = " / ".join(dns)
        px.pieces.append(piece)
        have.add(key)
        changed = True
    # 写成「名字=N件」、哪一片都没挂上的（PRADA 那份：大门左侧玻 / 大门右侧玻只写了名字、图上没认出轮廓）：只有名字与块数，单列
    known = have | {norm_no(p.glass_no) for p in px.labels_only}
    titles: dict[str, list] = defaultdict(list)
    for space, a, name, qty in getattr(fx, "loose_titles", None) or []:
        titles[norm_no(name)].append((space, a, name, qty))
    for key, hits in titles.items():
        if key in known:
            continue
        piece = Piece(glass_no=str(hits[0][2]).strip(), qty=max(int(q) for *_r, q in hits), method="label",
                      space=hits[0][0])
        piece.marks = [(sp, a[0], a[1]) for sp, a, _n, _q in hits]
        piece.sheets = list(dict.fromkeys(t for sp, a, _n, _q in hits for t in _sheets_of(index, sp, a[0], a[1])))
        piece.flags.append("图上只写了「名字=N件」，没找到它是哪一片，尺寸读不出")
        px.labels_only.append(piece)
        known.add(key)
        changed = True
    if changed:
        px.labels_only.sort(key=lambda p: _natural(p.glass_no))
        px.pieces.sort(key=lambda p: _natural(p.glass_no))
        px.drawing_refs = _drawing_refs(px.pieces)
        px.note = _summary(px)
    return px


def _norm_label(text: str) -> str:
    return re.sub(r"[\s:：]+", "", str(text or ""))


def _form_pieces(space_name: str, texts: list[tuple[str, float, float, float]], index,
                 cfg: dict, known: set[str], rules) -> list[Piece]:
    """窗型图上的表格：「门窗编号 | C1 / 门窗数量 | 1樘 / 玻璃规格 | 5G+24A+6G…」（2026-09-22）。

    标签格**整格就是**词表里的词（可带冒号），值 = 同一行（|dy| 不超过 0.8 个字高）右边最近的
    一格、且那一格不是另一个标签。数量与规格取**同一张小图里离编号标签最近**的那一对；
    图上没写数量就留 None（不按 1 算——铁律 3），配置读不到就空着。
    真实案例：客户微信发来的「格拉斯1045」窗型图，布局 1 上一张表，编号 C1、1 樘、
    5G+24A+6G双层钢化中空玻璃，此前三路都读不到（C1 不像玻璃编号、也不在轮廓里）。
    """
    no_labels = {_norm_label(w) for w in cfg["form_no_labels"]}
    qty_labels = {_norm_label(w) for w in cfg["form_qty_labels"]}
    cfg_labels = {_norm_label(w) for w in cfg["form_config_labels"]}
    all_labels = no_labels | qty_labels | cfg_labels
    if not any(_norm_label(t) in no_labels for t, _x, _y, _h in texts):
        return []
    max_gap = float(cfg["form_value_max_gap_h"])
    # 同一个 x 位置上重复出现的文字是模板标签（真实图上一张纸摆着 4 张一样的空表），不当值
    repeats = Counter((_norm_label(tt), int(round(tx / 10.0))) for tt, tx, _ty, _th in texts)

    def value_right_of(x: float, y: float, h: float) -> str:
        cands = []
        for tt, tx, ty, th in texts:
            if tx <= x or _norm_label(tt) in all_labels:
                continue
            if repeats[(_norm_label(tt), int(round(tx / 10.0)))] >= 2:
                continue
            row = max(h, th, 1e-9)
            if abs(ty - y) <= row * 0.8 and (tx - x) <= row * max_gap:
                cands.append((tx - x, tt.strip()))
        return min(cands)[1] if cands else ""

    pairs: list[tuple[str, str, float, float]] = []       # (kind, value, x, y)
    for t, x, y, h in texts:
        n = _norm_label(t)
        kind = ("no" if n in no_labels else "qty" if n in qty_labels
                else "cfg" if n in cfg_labels else "")
        if not kind:
            continue
        value = value_right_of(x, y, h)
        if value:
            pairs.append((kind, value, x, y))

    out: list[Piece] = []
    for kind, value, x, y in pairs:
        if kind != "no" or value in known or any(p.glass_no == value for p in out):
            continue
        if not rules.in_form(value):
            # 「编号」右边那一格写的是一句话（济钢那 43 张图签旁边的「3、长、宽方向加工误差…」）：不是编号（2026-11-28）
            continue
        here = _sheets_of(index, space_name, x, y)

        def nearest(want: str) -> str:
            cands = [(abs(px - x) + abs(py - y), pv) for pk, pv, px, py in pairs
                     if pk == want and _sheets_of(index, space_name, px, py) == here]
            return min(cands)[1] if cands else ""

        qty_text = nearest("qty")
        m = re.search(r"\d+", qty_text)
        piece = Piece(glass_no=value, qty=int(m.group()) if m else None, config=nearest("cfg"),
                      method="form", space=space_name, sheets=list(here), marks=[(space_name, x, y)])
        piece.flags.append("从图上的表格读出（标签格右边同一行那一格），没有轮廓也没有块，尺寸读不出")
        if qty_text and not m:
            piece.flags.append(f"数量格写的是「{qty_text}」，读不出数字，数量留空")
        elif not qty_text:
            piece.flags.append("表格里没有数量那一格，数量留空")
        out.append(piece)
    return out


def _natural(text: str) -> tuple:
    """BL-101 < BL-102 < BL-110：按字段里的数字比大小，不按字符串。"""
    return tuple(int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or ""))


def _summary(out: PieceIndex) -> str:
    """一句实话：读出了什么、怎么读的、有多少没读到。「跑完没读到」和「根本没跑」要分得出来。"""
    if not out.pieces and not out.labels_only:
        parts = ["这张图上没读出玻璃编号——既没有带编号属性的块，也没有像编号的文字。"]
        if out.others:
            parts.append(f"（有 {len(out.others)} 种带编号属性的构件，但编号不像玻璃编号，列在「其他构件」。）")
        parts.extend(out.unreadable)
        return "".join(parts)
    by = Counter(p.method for p in out.pieces)
    how = "、".join(f"{n} 种{_METHOD_ZH[m]}" for m, n in by.items())
    parts = ([f"读出 {len(out.pieces)} 种玻璃编号、共 {out.total_qty} 片（{how}）。"]
             if out.pieces else ["没读出带块属性或带闭合轮廓的玻璃。"])
    sized = sum(1 for p in out.pieces if p.width is not None)
    if out.pieces and sized < len(out.pieces):
        parts.append(f"其中 {len(out.pieces) - sized} 种读不出尺寸（宽高列空着，原因写在「要注意的」）。")
    if out.labels_only:
        parts.append(f"另有 {len(out.labels_only)} 种编号只有文字、没找到轮廓，单列并只给编号与次数。")
    if out.others:
        parts.append(f"{len(out.others)} 种带编号属性的构件不像玻璃编号（型材之类），列在「其他构件」。")
    if out.drawing_refs:
        parts.append(f"编号图上引用了 {len(out.drawing_refs)} 个加工图号。")
    if out.conflicts:
        parts.append(f"发现 {len(out.conflicts)} 处图上自己说不清的地方（同一编号几种尺寸），已逐条列出。")
    return "".join(parts)


_METHOD_ZH = {"block": "按块属性读", "outline": "按轮廓加编号文字读", "label": "只有编号文字",
              "form": "按图上的表格读", "sized": "按图上写的「宽x高(编号)」读", "feature": "按沿线拼出的轮廓读",
              "table": "按图上画的横排表格读", "convention": "按这家图纸的读法读"}
