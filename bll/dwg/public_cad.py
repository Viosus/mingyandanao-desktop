"""客户的 CAD 图纸 → 一片一片的绘图参数（2026-12-12，照中融的画图案例校）。

用户：「应该说需要做的就是CAD转内部格式，用户来的手画图纸要先化成一个美观的公共格式CAD，然后确认之后再把它转化为内部格式。」
案例在 `docs/中融画图/`（不进 git）：每个文件夹一份客户原 CAD，加员工照中融标准一片一张拆出来的图。

客户的 CAD 是**精确的**——轮廓的顶点、孔心、标注的数都在图上，所以这一路**不叫模型、不渲图**：程序直接从图上读，
交回每一片一份 `SketchSpec`（数的来历记 `cad`），再由绘图引擎照这家公司的标准画（`bll/dwg/draw`）。

怎么认（照两份真实客户图归纳：索马里 4 片、中山项目 2 片）
--------------------------------------------------------------
1. **一片玻璃 = 模型空间里一圈首尾相接的直线**（LINE / 多段线，图层不限），面积够大、圈上至少挂着两条标注
   （客户的加工图一片一片都标了尺寸；图框、表格那些圈没有挂标注）。套在另一片里面的不算（大小片的小片、片里的开口，
   交给下面第 7 条去说）。**挂着 = 量的两头都落在这一圈的线上**（2026-12-13 起：原先落在圈里的也算，用线画的图框
   把几张小图都围在里面时，框里每一片的尺寸都算成了图框的，图框当成一片、真正的几片全没了）。尺寸炸成块的
   （块里一个数、界线离顶点一个字高以内起头，中融的图就这样）也算挂着。
   **圈上可以有弧**（多段线的凸度、ARC，2026-12-13 照中融出图 skill 带的两份异形模板加的）：弧照它的半径与往外鼓 /
   往里凹记成那条边的弧（`EdgeArc`，弧长另记一份只拿来核对）；带弧的圈不要求挂标注（图框、表格没有弧；中融那两份模板
   的标注是炸开的块，没有一条 DIMENSION）。孔量位置只量到直边（量到弧的弦上不是员工的量法）。
2. **摆正**：员工拆的图把最下面那条边摆平（客户图上 NC612 上边是平的、下边斜 3°，员工那张转过来让下边平）。
   最下面那条差不多平（30° 以内）的边转成水平，顶点从它左头起逆时针。
3. **四个顶点**给四条边长加两条对角线（`quad`）；**更多顶点**给外接框与每个顶点（`points`）。
   挨着的两条边都短（不到外接框短边的四分之一）、中间那个顶点往里凹的，是**角上的缺口**——记成顶点缺口
   （`Cutout(shape="vertex")`），按标准的画法出水切线与成品图（NC612）。
4. **孔** = 圈里的圆（含块里画的，中山那份孔是块）；同心的两圈是**喇叭孔沉头**（小圈是孔、大圈是大口）。
   孔位照员工的写法：量到最近的一条边、再量到另一条不平行的边，都是垂距（中山人工图的 102 / 95 / 255 / 101）。
5. 有喇叭孔沉头的是**合片**（A / B 两片）：沉头开在 A 片；B 片的孔径照客户剖面上另写的那个直径（`%%C42`），
   找不到就不填（B 片照 A 片画）。
6. **编号**：圈里或圈旁边最近的那条像编号的字（NC612 / 7P-BL02）；**配置**：最近的那条带「+」的字（8+1.52pvb+8）。
7. **没读进来的线**（2026-12-13，用户：「没读进来的线用户要知道是哪一条，而且如果一张cad里有复数的图，是需要拆分成
   多个单张图的」）：一片里画着、却没读进外形与孔的东西（虚线画的缺口、大小片的小片、太大不像孔的圆、填充、
   画着一圈线的块……）一样一样列在 `Piece.left`，同一个编号记进 `spec.unread`（确认窗里一样一行、恒待核，勾过才出图），
   左边那张原图上描红标号（`piece_pngs(lefts=)`）。孔的十字中心线、标注（标注图层、炸开的尺寸块）、围着一行字的小框
   不算；同样的一圈画了几处并成一行，一片超过 `max_left` 行并成一行（参数在 `dwg.yaml` 的 `public_cad` 段）。
   **画着尺寸、却没认出一片玻璃的那一处**（一张小图的玻璃线没接成一圈）点名记在 `Read.skipped`，不悄悄丢掉。
8. 块里的东西一个块名只读一遍（`_Blocks`）：原先每个插入都展开一遍，大图上光找块里的圆就要十几秒。

做不到的说在 `notes` 里（圈数为零、孔定不了位）。零 Qt、不读库、不联网。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from schemas.sketch import SketchSpec, Unread

#: 端点挨着多近算同一点（毫米）
SNAP = 0.5
#: 一片玻璃至少多大（平方毫米）
MIN_AREA = 20000.0
#: 角上缺口那两条边至多是外接框短边的几分之几
NOTCH_FRAC = 0.25
#: 最下面那条边斜多少以内转平（度）
LEVEL_WITHIN = 30.0
#: 圈上至少挂几条标注才算一片玻璃
MIN_DIMS = 2
#: 编号的样子（宽松：字母数字、短横，至少一个字母一个数字；带空格、带「+」的不是）
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_#.]{1,23}$")
_CONFIG_RE = re.compile(r"\d[^+]{0,20}\+")
_DIA_RE = re.compile(r"(?:%%[cC]|[ØøΦφ⌀])\s*(\d+(?:\.\d+)?)?")


@dataclass
class Piece:
    """读出来的一片。`box` 是这一片在客户图上的外接框（原图坐标，裁预览图用）。"""

    name: str
    spec: SketchSpec
    box: tuple
    config: str = ""
    notes: list = field(default_factory=list)
    marks: list = field(default_factory=list)   # 客户图上的角点与孔心（这一片的局部坐标；顶点缺口那个阴角不算）
    left: list = field(default_factory=list)    # 这一片里没读进来的东西：[`Left`]，编号同 `spec.unread`


@dataclass
class Left:
    """一片玻璃里没读进来的一样东西。`paths` 是原图坐标的折线（左边那张原图上照它描红、标 `no`）。"""

    no: int
    what: str
    paths: list = field(default_factory=list)


@dataclass
class Read:
    pieces: list = field(default_factory=list)
    said: str = ""                  # 一片都没读出来时的原因（一句）
    notes: list = field(default_factory=list)
    skipped: list = field(default_factory=list)   # 画着尺寸、却没认出一片玻璃的那几处：编号（认不出编号的是空串）
    doc: object = None              # 读到的 ezdxf 文档（裁预览图用）


# ---------------------------------------------------------------- 入口

def read_pieces(path, *, should_stop=None) -> Read:
    """DWG / DXF → 一片一片。永不抛：读不了的原因在 `said`。"""
    from bll.dwg import service

    dxf, why = service.resolve_dxf_path(path, should_stop=should_stop)
    if dxf is None:
        return Read(said=why or "这份图纸读不出来。")
    try:
        import ezdxf

        doc = ezdxf.readfile(str(dxf))
    except Exception:  # noqa: BLE001 - 坏文件：说一句，别抛到界面上
        return Read(said="这份图纸读不出来。")
    got = read_doc(doc)
    got.doc = doc
    return got


def read_doc(doc) -> Read:
    """一份已经打开的 ezdxf 文档 → 一片一片（测试直接喂内存里的文档）。"""
    ms = doc.modelspace()
    segs, srcs = _segments(ms)
    loops = _loops(segs)
    dims = _dims(ms)
    texts = _texts(ms)
    blocks = _Blocks(doc)
    circles = _circles(ms, blocks)
    out = Read()
    cfg = params()
    found = []
    for poly, bulges, ids in loops:
        if abs(_area(poly)) < MIN_AREA:
            continue
        bx0, by0, bx1, by1 = _bbox(poly)
        if max(bx1 - bx0, by1 - by0) > float(cfg["piece_max_mm"]):
            continue
        if _area(poly) < 0:
            poly, bulges = _reversed(poly, bulges)
        found.append((poly, bulges, ids))
    kept = [(poly, bulges, ids) for poly, bulges, ids in found if _own_dims(poly, dims) >= MIN_DIMS]
    rest = [f for f in found if not any(f[0] is k[0] for k in kept)]
    if rest:
        # 尺寸炸成块的图（中融的模板）：块里的数 + 两条界线在这一圈的两个顶点旁边，也算这一圈的标注
        marks = _dim_blocks(ms, [_bbox(q) for q, _b, _i in rest], blocks)
        kept += [f for f in rest if _block_dims_on(f[0], marks) >= MIN_DIMS]
        rest = [f for f in rest if not any(f[0] is k[0] for k in kept)]
    # 带弧的圈不要求挂标注（弧是玻璃才有的）——但圈里还套着一片的是圆角的图框，不是玻璃；
    # 一圈全是弧、弧又多的是云线（审图圈出来的那一圈），也不是
    kept += [f for f in rest if any(f[1]) and not any(_inside(_centroid(k[0]), f[0]) for k in kept)
             and (sum(1 for b in f[1] if b) <= 4 or not all(f[1]))]
    # 套在另一片里的不是一片（大小片的小片、片里画的开口）：留给「没读进来的线」去说
    seen = [p for p, _b, _i in kept]                  # 认成过一片的（套在里面的、剖面，下面拿掉了也不算「没认出」）
    kept = [(p, bs, ids) for p, bs, ids in kept
            if not any(q is not p and _inside(_centroid(p), q) and abs(_area(q)) > abs(_area(p)) for q, _b, _i in kept)]
    kept = _drop_sections(kept, float(cfg["section_max_mm"]))
    kept = [(_piece(poly, dims, texts, circles, bulges), poly, ids) for poly, bulges, ids in kept]
    used = set().union(*(ids for _p, _q, ids in kept)) if kept else set()
    others = _other_shapes(ms, [_bbox(q) for _p, q, _i in kept], blocks) if kept else []
    for piece, poly, _ids in kept:
        piece.left = _left_in(poly, segs, srcs, used, circles, others, texts, cfg)
        piece.spec.unread = [Unread(no=x.no, text=x.what) for x in piece.left]
    out.pieces = [p for p, _q, _i in kept]
    out.pieces.sort(key=lambda p: (-round(p.box[3] / 50.0), p.box[0]))
    if kept:
        out.skipped = _skipped(found, kept, dims, texts, seen)
    if not out.pieces:
        out.said = "图上没认出一片玻璃（要一圈首尾相接的线、圈上标了尺寸）。"
    return out


def _drop_sections(kept: list, thick: float) -> list:
    """一片旁边画的剖面、侧面（细长方框，窄边就是玻璃的厚度，长边和那一片的宽或高一样长）不是一片。
    武清那种加工图一个框里画正面加上下、左右两个剖面，原先三样各算一片，一片玻璃出三张图。"""
    def sides(poly):
        return [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(poly, poly[1:] + poly[:1])]

    thin = []
    for k, (poly, bulges, _ids) in enumerate(kept):
        if len(poly) != 4 or any(bulges):
            continue
        ss = sides(poly)
        if min(ss) <= thick and max(ss) >= 3 * min(ss):
            thin.append(k)
    drop = set()
    for k in thin:
        poly = kept[k][0]
        long = max(sides(poly))
        bx = _bbox(poly)
        for j, (other, _b, _i) in enumerate(kept):
            if j in thin:
                continue
            ox = _bbox(other)
            gap = max(ox[0] - bx[2], bx[0] - ox[2], ox[1] - bx[3], bx[1] - ox[3], 0.0)
            if gap <= long and any(abs(s - long) <= max(1.0, long * 0.001) for s in sides(other)):
                drop.add(k)
                break
    return [f for k, f in enumerate(kept) if k not in drop]

def _skipped(found: list, kept: list, dims: list, texts: list, seen: list = ()) -> list:
    """画着尺寸、却没认出一片玻璃的那几处（一张图上好几张小图，其中一张的玻璃没接成一圈）：
    一圈不是玻璃的线（多半是那张小图的框）里面量着至少两条尺寸、却一片玻璃都没有。只报最里面那一圈；
    交回每一处里写着的编号（认不出的是空串）。用户 2026-12-13：「一张cad里有复数的图，是需要拆分成多个单张图的」
    ——拆不出来的那一张要说出来。"""
    pieces = [q for _p, q, _i in kept]
    hits = []
    for poly, _b, _ids in found:
        if any(poly is q for q in seen) or any(_inside(_centroid(q), poly) or _inside(_centroid(poly), q)
                                               for q in pieces):
            continue
        inside = sum(1 for d in dims if len(d["pts"]) >= 2 and all(_inside(p, poly) for p in d["pts"][:2]))
        if inside >= MIN_DIMS:
            hits.append(poly)
    hits = [p for p in hits
            if not any(q is not p and _inside(_centroid(q), p) and abs(_area(q)) < abs(_area(p)) for q in hits)]
    return [_inside_text(texts, poly, _is_name) for poly in hits]


def _inside_text(texts, poly, ok) -> str:
    for p, s in texts:
        if ok(s) and _inside(p, poly):
            return s
    return ""


# ---------------------------------------------------------------- 一片

def _piece(poly: list, dims: list, texts: list, circles: list, bulges: list | None = None) -> Piece:
    from bll.dwg.draw import geometry as g

    bulges = list(bulges) if bulges else [0.0] * len(poly)
    x0, y0, x1, y1 = _bbox(poly)
    size = max(x1 - x0, y1 - y0)
    notes: list[str] = []
    # 摆正：最下面那条差不多平的边转成水平
    n = len(poly)
    flat = []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        tilt = (ang + 90.0) % 180.0 - 90.0
        if abs(tilt) <= LEVEL_WITHIN:
            flat.append(((a[1] + b[1]) / 2.0, i, tilt))
    # 逆时针走时下边是从左往右的：最低那条平边的起点就是 V1
    _y, start, tilt = min(flat) if flat else (0.0, 0, 0.0)
    rot = -math.radians(tilt)
    cos, sin = math.cos(rot), math.sin(rot)

    def turn(p):
        return (p[0] * cos - p[1] * sin, p[0] * sin + p[1] * cos)

    ring = [turn(p) for p in poly]
    ring = ring[start:] + ring[:start]
    bulges = bulges[start:] + bulges[:start]
    rx0, ry0, rx1, ry1 = _bbox(ring)
    ring = [(round(p[0] - rx0, 6), round(p[1] - ry0, 6)) for p in ring]
    w, h = rx1 - rx0, ry1 - ry0

    holes = _holes(poly, circles, turn, (rx0, ry0))
    dia_b = None
    if any(len(r) > 1 for _c, r in holes):
        big = max(max(r) for _c, r in holes) * 2.0
        small = min(min(r) for _c, r in holes) * 2.0
        dia_b = _other_dia(dims, (x0, y0, x1, y1), size, {round(big, 1), round(small, 1)})

    raw: dict = {"kind": "polygon"}
    if len(ring) == 4:
        sides = [g.dist(ring[i], ring[(i + 1) % 4]) for i in range(4)]
        raw["outline"] = {"kind": "quad", "sides": [_n(s) for s in sides], "diag": _n(g.dist(ring[0], ring[2])),
                          "diag2": _n(g.dist(ring[1], ring[3]))}
    else:
        pts = []
        for x, y in ring:
            px = {"to": "L", "dist": _n(x)} if x <= w - x else {"to": "R", "dist": _n(w - x)}
            py = {"to": "B", "dist": _n(y)} if y <= h - y else {"to": "T", "dist": _n(h - y)}
            pts.append({"x": px, "y": py})
        raw["outline"] = {"kind": "points", "width": _n(w), "height": _n(h), "points": pts}
        cuts = []
        m = len(ring)
        for i in range(m):
            a, v, b = ring[i - 1], ring[i], ring[(i + 1) % m]
            concave = (v[0] - a[0]) * (b[1] - v[1]) - (v[1] - a[1]) * (b[0] - v[0]) < 0
            short = g.dist(a, v) < NOTCH_FRAC * min(w, h) and g.dist(v, b) < NOTCH_FRAC * min(w, h)
            straight = not bulges[i - 1] and not bulges[i]
            if concave and short and straight:
                cuts.append({"on": f"V{i + 1}", "shape": "vertex"})
        if cuts:
            raw["cutouts"] = cuts
    arcs = []
    for i, bulge in enumerate(bulges):
        if not bulge:
            continue
        a, b = ring[i], ring[(i + 1) % len(ring)]
        r, length = _arc_of(a, b, bulge)
        arcs.append({"edge": i + 1, "radius": _n(r), "bulge": "out" if bulge > 0 else "in", "arc_len": _n(length)})
    if arcs:
        raw["outline"]["arcs"] = arcs
    # 孔只量到直边：弧边的弦不是员工量孔位的那条线
    edges = [(ring[i], ring[(i + 1) % len(ring)]) if not bulges[i] else None for i in range(len(ring))]
    hole_rows = []
    for k, (c, radii) in enumerate(holes, start=1):
        at = _refs(c, edges)
        if at is None:
            notes.append(f"第 {k} 个孔挨不着两条不平行的边，没有定位")
            continue
        row = {"id": f"h{k}", "at": at}
        if len(radii) > 1:
            row.update(shape="countersunk", dia=_n(min(radii) * 2.0), dia_big=_n(max(radii) * 2.0))
            if dia_b is not None:
                row["dia_b"] = _n(dia_b)
        else:
            row.update(shape="round", dia=_n(radii[0] * 2.0))
        hole_rows.append(row)
    if hole_rows:
        raw["holes"] = hole_rows
    if any(r.get("shape") == "countersunk" for r in hole_rows):
        raw["pair"] = {"kind": "ab"}
    name = _nearest_text(texts, (x0, y0, x1, y1), size, _is_name)
    config = _nearest_text(texts, (x0, y0, x1, y1), size * 2.0, _is_config)
    notched = {int(c["on"][1:]) - 1 for c in raw.get("cutouts", []) if c.get("shape") == "vertex"}
    marks = [p for i, p in enumerate(ring) if i not in notched] + [c for c, _r in holes]
    return Piece(name=name, spec=SketchSpec.model_validate(raw), box=(x0, y0, x1, y1), config=config, notes=notes,
                 marks=marks)


def _n(v: float) -> dict:
    return {"v": round(float(v), 3), "src": "cad"}


def _refs(c, edges) -> list | None:
    """孔心量到最近的一条边、再量到另一条不平行的边（垂距）。"""
    cand = []
    for i, edge in enumerate(edges):
        if edge is None:
            continue
        a, b = edge
        ux, uy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(ux, uy)
        if length < 1e-9:
            continue
        ux, uy = ux / length, uy / length
        t = ((c[0] - a[0]) * ux + (c[1] - a[1]) * uy) / length
        d = abs((c[0] - a[0]) * uy - (c[1] - a[1]) * ux)
        cand.append((0 if -0.05 <= t <= 1.05 else 1, d, i, (ux, uy)))
    cand.sort()
    if not cand:
        return None
    first = cand[0]
    for other in cand[1:]:
        if abs(first[3][0] * other[3][1] - first[3][1] * other[3][0]) > 0.5:
            return [{"to": f"E{first[2] + 1}", "dist": _n(first[1])}, {"to": f"E{other[2] + 1}", "dist": _n(other[1])}]
    return None


def _holes(poly, circles, turn, origin) -> list:
    """圈里的孔：[(摆正后的孔心, [半径…])]，同心的几圈并成一个孔；比片子短边三成还大的圆不算孔。"""
    x0, y0, x1, y1 = _bbox(poly)
    limit = 0.3 * min(x1 - x0, y1 - y0)
    groups: list = []
    for (cx, cy), r in circles:
        if r <= 0 or r > limit or not _inside((cx, cy), poly):
            continue
        for gp in groups:
            if math.hypot(gp[0][0] - cx, gp[0][1] - cy) <= SNAP:
                if all(abs(r - q) > 0.05 for q in gp[1]):
                    gp[1].append(r)
                break
        else:
            groups.append(((cx, cy), [r]))
    out = []
    for c, radii in groups:
        p = turn(c)
        out.append(((p[0] - origin[0], p[1] - origin[1]), sorted(radii)))
    out.sort(key=lambda t: (-round(t[0][1]), t[0][0]))
    return out


def _other_dia(dims, box, size, known: set) -> float | None:
    """客户剖面上另写的那个直径（喇叭孔沉头：大口、小孔之外的那一个 = B 片的孔径）。恰好一种才用。"""
    found = set()
    for d in dims:
        if not d["dia"] or _gap(d["anchor"], box) > size * 1.5:
            continue
        v = d["value"]
        if v is None or v <= 0:
            continue
        if all(abs(v - k) > 0.6 for k in known):
            found.add(round(v, 1))
    return next(iter(found)) if len(found) == 1 else None


# ---------------------------------------------------------------- 读图上的东西

@dataclass
class _Src:
    """一段线是哪一个实体画的（没读进来的线要说得出是什么线）。"""

    kind: str
    layer: str
    dashed: bool


def _dashed(e, doc) -> bool:
    """这个实体是不是虚线（线型写在实体上，或随图层）。"""
    lt = str(e.dxf.get("linetype", "BYLAYER") or "BYLAYER")
    if lt.upper() == "BYLAYER" and doc is not None:
        try:
            lt = str(doc.layers.get(e.dxf.get("layer", "0")).dxf.get("linetype", "CONTINUOUS") or "CONTINUOUS")
        except Exception:  # noqa: BLE001 - 图层表里没有：当实线
            lt = "CONTINUOUS"
    return lt.upper() not in ("CONTINUOUS", "BYLAYER", "BYBLOCK", "")


def _segments(ms) -> tuple[list, list]:
    """模型空间里的线：([(起点, 终点, 凸度, 来历编号)], [来历 `_Src`])。凸度 0 是直线；不是 0 的是从起点到终点的一段弧
    （DXF 多段线的凸度：正的是逆时针那一段，等于 tan(圆心角 / 4)）。ARC 也换成同样的写法（ARC 总是从起角逆时针到止角）。"""
    doc = getattr(ms, "doc", None)
    segs, srcs = [], []
    for e in ms:
        t = e.dxftype()
        if t not in ("LINE", "ARC", "LWPOLYLINE", "POLYLINE"):
            continue
        if t == "POLYLINE" and (e.is_3d_polyline or e.is_polygon_mesh or e.is_poly_face_mesh):
            continue
        src = len(srcs)
        srcs.append(_Src(t, str(e.dxf.get("layer", "0") or "0"), _dashed(e, doc)))
        if t == "LINE":
            segs.append(((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y), 0.0, src))
        elif t == "ARC":
            c, r = e.dxf.center, float(e.dxf.radius)
            a0, a1 = float(e.dxf.start_angle), float(e.dxf.end_angle)
            sweep = (a1 - a0) % 360.0
            if r <= 0 or sweep < 1e-6:
                continue
            pa = (c.x + r * math.cos(math.radians(a0)), c.y + r * math.sin(math.radians(a0)))
            pb = (c.x + r * math.cos(math.radians(a1)), c.y + r * math.sin(math.radians(a1)))
            segs.append((pa, pb, math.tan(math.radians(sweep) / 4.0), src))
        elif t == "LWPOLYLINE":
            pts = list(e.get_points("xyb"))
            closed = bool(e.closed)
            for i in range(len(pts) - (0 if closed else 1)):
                a, b = pts[i], pts[(i + 1) % len(pts)]
                segs.append(((a[0], a[1]), (b[0], b[1]), float(a[2]) if abs(a[2]) > 1e-9 else 0.0, src))
        else:
            vs = [v for v in e.vertices]
            closed = bool(e.is_closed)
            for i in range(len(vs) - (0 if closed else 1)):
                a, b = vs[i], vs[(i + 1) % len(vs)]
                bulge = float(a.dxf.get("bulge", 0.0) or 0.0)
                segs.append(((a.dxf.location.x, a.dxf.location.y), (b.dxf.location.x, b.dxf.location.y),
                             bulge if abs(bulge) > 1e-9 else 0.0, src))
    return [s for s in segs if math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]) > 1e-6], srcs


def _arc_of(a, b, bulge: float) -> tuple[float, float]:
    """一段弧的半径与弧长（凸度 = tan(圆心角 / 4)）。"""
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    theta = 4.0 * math.atan(abs(bulge))
    r = chord / (2.0 * math.sin(theta / 2.0))
    return r, r * theta


def _reversed(poly: list, bulges: list) -> tuple[list, list]:
    """一圈反过来走：顶点倒序，第 i 条边是原来第 n-2-i 条倒着走，凸度变号。"""
    n = len(poly)
    return poly[::-1], [-bulges[(n - 2 - i) % n] for i in range(n)]


def _loops(segs: list) -> list:
    """首尾相接、每个点正好接两条线的那几圈：[(顶点, 每条边的凸度, 用了哪几段)]（顶点按走的先后，共线的点去掉；
    第 i 条边从第 i 个顶点走到下一个，凸度照这个走向；「用了哪几段」是 `segs` 里的下标）。"""
    cells: dict = {}
    nodes: list = []

    def node(p) -> int:
        cx, cy = round(p[0] / SNAP), round(p[1] / SNAP)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in cells.get((cx + dx, cy + dy), ()):
                    if math.hypot(nodes[k][0] - p[0], nodes[k][1] - p[1]) <= SNAP:
                        return k
        nodes.append(p)
        cells.setdefault((cx, cy), []).append(len(nodes) - 1)
        return len(nodes) - 1

    edges = []
    bulge_of = []
    seg_of = []
    adj: dict = {}
    for k, (a, b, bulge, _src) in enumerate(segs):
        ia, ib = node(a), node(b)
        if ia == ib:
            continue
        edges.append((ia, ib))
        bulge_of.append(bulge)
        seg_of.append(k)
        adj.setdefault(ia, []).append(len(edges) - 1)
        adj.setdefault(ib, []).append(len(edges) - 1)
    seen: set = set()
    out = []
    for start in range(len(edges)):
        if start in seen:
            continue
        comp, stack, verts = set(), [start], set()
        while stack:
            j = stack.pop()
            if j in comp:
                continue
            comp.add(j)
            for v in edges[j]:
                verts.add(v)
                stack += [x for x in adj[v] if x not in comp]
        seen |= comp
        if len(comp) < 3 or any(len(adj[v]) != 2 for v in verts):
            continue
        order = [edges[start][0], edges[start][1]]
        bulges = [bulge_of[start]]
        used = {start}
        while len(used) < len(comp):
            tail = order[-1]
            nxt = next((j for j in adj[tail] if j not in used), None)
            if nxt is None:
                break
            used.add(nxt)
            a, b = edges[nxt]
            order.append(b if a == tail else a)
            bulges.append(bulge_of[nxt] if a == tail else -bulge_of[nxt])
        ring = [nodes[v] for v in order[:-1]]
        out.append(_drop_collinear(ring, bulges[:len(ring)]) + ({seg_of[j] for j in comp},))
    return [r for r in out if len(r[0]) >= 3]


def _drop_collinear(ring: list, bulges: list | None = None) -> tuple[list, list]:
    """去掉直线中间的点（两头挨着弧的不去）。交回 (顶点, 凸度)。"""
    bulges = list(bulges) if bulges is not None else [0.0] * len(ring)
    keep = []
    n = len(ring)
    for i in range(n):
        a, v, b = ring[i - 1], ring[i], ring[(i + 1) % n]
        if bulges[i - 1] or bulges[i]:
            keep.append(i)
            continue
        ux, uy = v[0] - a[0], v[1] - a[1]
        wx, wy = b[0] - v[0], b[1] - v[1]
        la, lb = math.hypot(ux, uy), math.hypot(wx, wy)
        if la < 1e-9 or lb < 1e-9:
            continue
        if abs(ux * wy - uy * wx) / (la * lb) < math.sin(math.radians(0.3)) and ux * wx + uy * wy > 0:
            continue
        keep.append(i)
    return [ring[i] for i in keep], [bulges[i] for i in keep]


def _dims(ms) -> list:
    out = []
    for e in ms.query("DIMENSION"):
        pts = []
        for k in ("defpoint2", "defpoint3", "defpoint4"):
            if e.dxf.hasattr(k):
                p = e.dxf.get(k)
                pts.append((p.x, p.y))
        text = str(e.dxf.get("text", "") or "")
        m = _DIA_RE.search(text)
        value = e.dxf.get("actual_measurement", None)
        if m and m.group(1):
            value = float(m.group(1))
        anchor = (e.dxf.defpoint.x, e.dxf.defpoint.y)
        out.append({"pts": pts, "value": float(value) if value is not None else None, "dia": bool(m),
                    "anchor": anchor})
    return out


def _own_dims(poly: list, dims: list) -> int:
    """这一圈自己的标注有几条：量的两头都落在这一圈的线上（顶点或边上）。

    2026-12-13 起不再算「落在圈里」的：一张图上用线画的图框把几片都围在里面，原先框里每一片的尺寸都算成图框的，
    图框当成了一片、真正的几片全没了（「一张cad里有复数的图，是需要拆分成多个单张图的」）。"""
    x0, y0, x1, y1 = _bbox(poly)
    tol = SNAP * 4
    hit = 0
    for d in dims:
        pts = d["pts"][:2]
        if len(pts) < 2:
            continue
        if all(x0 - tol <= p[0] <= x1 + tol and y0 - tol <= p[1] <= y1 + tol for p in pts) \
                and all(_edge_gap(p, poly) <= tol for p in pts):
            hit += 1
    return hit


def _dim_blocks(ms, boxes: list, blocks) -> list:
    """炸成块的尺寸（块里有一个数、几条线）：[(线的端点, 字高)]。只看落在这几圈附近的块。"""
    near = [(x0 - (x1 - x0), y0 - (y1 - y0), x1 + (x1 - x0), y1 + (y1 - y0)) for x0, y0, x1, y1 in boxes]
    out = []
    for ins in ms.query("INSERT"):
        at = ins.dxf.insert
        if not any(a <= at.x <= c and b <= at.y <= d for a, b, c, d in near):
            continue
        for one in blocks.placed(ins):
            if one["numeric_h"] and one["ends"]:
                out.append((one["ends"], max(one["numeric_h"], SNAP * 4)))
    return out


def _block_dims_on(poly: list, marks: list) -> int:
    """挂在这一圈上的炸开的尺寸有几条：两个不同的顶点旁边（一个字高以内）各有这个块的一条线头。"""
    hit = 0
    for ends, h in marks:
        near = {i for i, v in enumerate(poly) for p in ends if math.hypot(p[0] - v[0], p[1] - v[1]) <= h}
        if len(near) >= 2:
            hit += 1
    return hit


def _texts(ms) -> list:
    out = []
    for e in ms.query("TEXT MTEXT"):
        try:
            s = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        except Exception:  # noqa: BLE001
            continue
        s = str(s or "").strip()
        if s:
            out.append(((e.dxf.insert.x, e.dxf.insert.y), s))
    return out


def _circles(ms, blocks=None) -> list:
    """图上的圆：模型空间里的，加块里画的（块一层，同 2026-12-12 起的认法；孔常是块）。"""
    blocks = blocks if blocks is not None else _Blocks(getattr(ms, "doc", None))
    out = []
    for e in ms.query("CIRCLE"):
        out.append(((e.dxf.center.x, e.dxf.center.y), float(e.dxf.radius)))
    for ins in ms.query("INSERT"):
        for one in blocks.placed(ins):
            out += one["circles"]
    return out


class _Blocks:
    """块定义里画的东西：一个块名只读一遍（块自己的坐标），插到图上时按那一次插入的变换换过来。

    2026-12-13：原先每个插入都 `virtual_entities()` 一遍（逐个深拷贝图元），T6 加工图上光找块里的圆就要十几秒；
    同一个块插几百次是常事，读一遍记着就够了。只看块里一层（块里再套的块不展开），同原先的认法。"""

    def __init__(self, doc) -> None:
        self.doc = doc
        self._local: dict = {}

    def local(self, name: str) -> dict:
        if name in self._local:
            return self._local[name]
        from ezdxf import path as ezpath

        got = {"paths": [], "circles": [], "ends": [], "numeric_h": 0.0, "dashed": False, "curved": False,
               "segs": [], "words": 0}
        block = None
        try:
            block = self.doc.blocks.get(name) if self.doc is not None else None
        except Exception:  # noqa: BLE001 - 坏块表：当空块
            block = None
        for v in block if block is not None else ():
            t = v.dxftype()
            try:
                if t in ("TEXT", "MTEXT"):
                    word = str(v.dxf.text if t == "TEXT" else v.plain_text()).strip()
                    if word:
                        got["words"] += 1
                    if t == "TEXT" and _NUMERIC_RE.match(word):
                        got["numeric_h"] = max(got["numeric_h"], float(v.dxf.height or 0.0))
                    continue
                if t in ("ATTDEF", "INSERT", "DIMENSION"):
                    continue
                if t == "CIRCLE":
                    got["circles"].append(((v.dxf.center.x, v.dxf.center.y), float(v.dxf.radius)))
                pts = [(q.x, q.y) for q in ezpath.make_path(v).flattening(0.5)]
            except Exception:  # noqa: BLE001 - 认不得的图元：不描
                continue
            if len(pts) < 2:
                continue
            got["paths"].append(pts)
            got["dashed"] = got["dashed"] or _dashed(v, self.doc)
            if t == "LINE":
                a, b = (v.dxf.start.x, v.dxf.start.y), (v.dxf.end.x, v.dxf.end.y)
                got["segs"].append((a, b, 0.0, 0))
                got["ends"] += [a, b]
            elif t == "LWPOLYLINE" and not any(abs(bb) > 1e-9 for _x, _y, bb in v.get_points("xyb")):
                ps = list(v.get_points("xy"))
                got["segs"] += [((a[0], a[1]), (b[0], b[1]), 0.0, 0)
                                for a, b in zip(ps, ps[1:] + (ps[:1] if v.closed else []))]
            else:
                got["curved"] = True
        segs = [sg for sg in got["segs"] if math.hypot(sg[1][0] - sg[0][0], sg[1][1] - sg[0][1]) > 1e-6]
        closed = bool(_loops(segs))
        # 标注：块里的字是数，或者只有几条不闭合的实直线（断开的界线、引线）
        got["note"] = bool(got["numeric_h"]) or (not got["dashed"] and not got["curved"] and not closed
                                                 and not got["circles"])
        self._local[name] = got
        return got

    def placed(self, ins) -> list:
        """这一次插入画在图上的样子（阵列插入一格一份）：每份 {paths, circles, ends, numeric_h, note, name}。"""
        out = []
        try:
            ones = list(ins.multi_insert()) if getattr(ins, "mcount", 1) > 1 else [ins]
        except Exception:  # noqa: BLE001
            ones = [ins]
        for one in ones:
            try:
                name = str(one.dxf.get("name", "") or "")
                loc = self.local(name)
                m = one.matrix44()
            except Exception:  # noqa: BLE001 - 坏插入：跳过
                continue

            def tf(pts, m=m):
                return [(q.x, q.y) for q in m.transform_vertices([(x, y, 0.0) for x, y in pts])]

            k = m.transform_direction((1.0, 0.0, 0.0)).magnitude
            out.append({"name": name, "note": loc["note"],
                        "paths": [tf(path) for path in loc["paths"]],
                        "circles": [(tf([c])[0], r * k) for c, r in loc["circles"]],
                        "ends": tf(loc["ends"]) if loc["ends"] else [],
                        "numeric_h": loc["numeric_h"] * k})
        return out



# ---------------------------------------------------------------- 没读进来的（2026-12-13）

#: 离外形线多近算压在线上（毫米）
EDGE_TOL = 1.0
#: 标注上的数（块里只有这种字的是炸开的尺寸）
_NUMERIC_RE = re.compile(r"^(?:[RrΦφØø⌀]|%%[cC])?\s*\d+(?:\.\d+)?\s*(?:mm)?$")


def _other_shapes(ms, boxes: list, blocks) -> list:
    """线以外、可能画在玻璃里面的东西：圆、椭圆、样条、填充、块。每样一条：
    {"kind", "paths"（原图坐标的折线）, "c"/"r"（圆）, "name"/"circles"/"note"（块）}。
    只看落在某一片附近的（`boxes` 是每一片的外接框）——大图上几千个块一个个展开要好几秒。"""
    near = [(x0 - (x1 - x0), y0 - (y1 - y0), x1 + (x1 - x0), y1 + (y1 - y0)) for x0, y0, x1, y1 in boxes]

    def close(p) -> bool:
        return any(a <= p[0] <= c and b <= p[1] <= d for a, b, c, d in near)

    out = []
    for e in ms:
        t = e.dxftype()
        if t not in ("CIRCLE", "ELLIPSE", "SPLINE", "HATCH", "INSERT"):
            continue
        try:
            at = e.dxf.center if t in ("CIRCLE", "ELLIPSE") else (e.dxf.insert if t == "INSERT" else None)
            if at is not None and not close((at.x, at.y)):
                continue
            if t == "CIRCLE":
                c, r = (e.dxf.center.x, e.dxf.center.y), float(e.dxf.radius)
                out.append({"kind": "circle", "c": c, "r": r, "paths": [_circle_pts(c, r)], "layer": e.dxf.layer})
            elif t in ("ELLIPSE", "SPLINE"):
                pts = [(v.x, v.y) for v in e.flattening(0.5)]
                if len(pts) >= 2:
                    out.append({"kind": t.lower(), "paths": [pts], "layer": e.dxf.layer})
            elif t == "HATCH":
                from ezdxf import path as ezpath

                paths = [[(v.x, v.y) for v in p.flattening(0.5)] for p in ezpath.from_hatch(e)]
                paths = [p for p in paths if len(p) >= 2]
                if paths:
                    out.append({"kind": "hatch", "paths": paths, "layer": e.dxf.layer})
            elif t == "INSERT":
                out += [dict(one, kind="insert", layer=e.dxf.layer) for one in blocks.placed(e)]
        except Exception:  # noqa: BLE001 - 坏实体：跳过这一个
            continue
    return [x for x in out if x and x["paths"]]


def _circle_pts(c, r, n: int = 48) -> list:
    return [(c[0] + r * math.cos(2 * math.pi * i / n), c[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def _arc_mid(a, b, bulge: float):
    """一段（可能是弧）的中点。"""
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    if not bulge:
        return mx, my
    # 弦中点沿弦的左法线偏出拱高（凸度为正 = 往弦的右边鼓：从 a 走到 b 逆时针转的那一段在右手边）
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    sag = bulge * chord / 2.0
    nx, ny = (b[1] - a[1]) / chord, -(b[0] - a[0]) / chord
    return mx + nx * sag, my + ny * sag


def _seg_pts(a, b, bulge: float) -> list:
    """一段画成折线（弧按 8° 一段展开）。"""
    if not bulge:
        return [a, b]
    r, _len = _arc_of(a, b, bulge)
    theta = 4.0 * math.atan(bulge)
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    ux, uy = (b[0] - a[0]) / chord, (b[1] - a[1]) / chord
    off = math.sqrt(max(r * r - (chord / 2.0) ** 2, 0.0)) * (1 if abs(theta) < math.pi else -1)
    sign = 1 if bulge > 0 else -1
    cx, cy = mx - uy * off * sign, my + ux * off * sign
    a0 = math.atan2(a[1] - cy, a[0] - cx)
    n = max(2, int(abs(math.degrees(theta)) / 8.0) + 1)
    return [(cx + r * math.cos(a0 + theta * i / n), cy + r * math.sin(a0 + theta * i / n)) for i in range(n + 1)]


def _edge_gap(p, poly) -> float:
    """点到这一圈外形线（按直边算）最近多远。"""
    best = float("inf")
    for a, b in zip(poly, poly[1:] + poly[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 < 1e-12 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def _seg_gap(c, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 < 1e-12 else max(0.0, min(1.0, ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy) / length2))
    return math.hypot(c[0] - a[0] - t * dx, c[1] - a[1] - t * dy)


#: 没读进来的线那几样参数（`config/dwg.yaml` 的 `public_cad` 段，代码里同样的缺省）
DEFAULTS = {
    # 这几样图层上的线是标注、不是玻璃（图层名里带这几个字之一，大小写不分）
    "note_layers": ["DIM", "标注", "尺寸"],
    # 挨得多近的几样并成一行（这一片短边的几分之几）
    "merge_frac": 0.02,
    # 一片最多列几行；再多就并成一行（那多半不是一张加工图，是平面图、立面图）
    "max_left": 30,
    # 剖面 / 侧面：窄边不过这么厚（毫米）、长边和旁边一片的一条边一样长的细长方框，是那一片的剖面，不是一片
    "section_max_mm": 120.0,
    # 比这还长（毫米）的圈不是一片玻璃（平面图、立面图的大框）
    "piece_max_mm": 25000.0,
}


def params(overrides: dict | None = None) -> dict:
    from bll.dwg.geom import dwg_params

    return dwg_params("public_cad", DEFAULTS, overrides)


def _left_in(poly: list, segs: list, srcs: list, used: set, circles: list, others: list,
             texts: list = (), cfg: dict | None = None) -> list:
    """这一片玻璃里面画着、却没读进外形与孔的东西：一串连着的线、太大不像孔的圆、椭圆、样条、填充、块。

    不算的：孔的十字中心线、孔的块（块里有当了孔的圆）、标注（标注图层上的线、炸开的尺寸块）、围着一行字的小框。
    挨着的几样并成一行（同样的一串写「共 N 处」）；一片超过 `max_left` 行就并成一行。交回 [`Left`]，从上往下、
    从左往右编号。"""
    cfg = cfg or params()
    x0, y0, x1, y1 = _bbox(poly)
    short = min(x1 - x0, y1 - y0)
    limit = 0.3 * short
    holes = [(c, r) for c, r in circles if 0 < r <= limit and _inside(c, poly)]
    words = [str(w).upper() for w in cfg["note_layers"] if str(w).strip()]

    def note_layer(layer: str) -> bool:
        up = str(layer or "").upper()
        return any(w in up for w in words)

    def inner(p) -> bool:
        return (x0 < p[0] < x1 and y0 < p[1] < y1 and _inside(p, poly)
                and _edge_gap(p, poly) > EDGE_TOL)

    def hole_mark(a, b) -> bool:
        for c, r in holes:
            far = max(math.hypot(a[0] - c[0], a[1] - c[1]), math.hypot(b[0] - c[0], b[1] - c[1]))
            if far <= r + SNAP or (_seg_gap(c, a, b) <= SNAP and far <= 2.5 * r + 5.0):
                return True
        return False

    # 连着的线收成一串
    pick = []
    for k, (a, b, bulge, src) in enumerate(segs):
        if k in used or note_layer(srcs[src].layer) or not inner(_arc_mid(a, b, bulge)) or hole_mark(a, b):
            continue
        pick.append(k)
    parent = {k: k for k in pick}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    ends: dict = {}
    for k in pick:
        a, b = segs[k][0], segs[k][1]
        for p in (a, b):
            key = (round(p[0] / SNAP), round(p[1] / SNAP))
            hit = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    hit = ends.get((key[0] + dx, key[1] + dy), hit)
            if hit is not None:
                parent[root(k)] = root(hit)
            ends.setdefault(key, k)
    chains: dict = {}
    for k in pick:
        chains.setdefault(root(k), []).append(k)
    found = []
    for ks in chains.values():
        paths = [_seg_pts(segs[k][0], segs[k][1], segs[k][2]) for k in ks]
        what, closed = _chain_said(ks, segs, srcs)
        box = _bbox([q for path in paths for q in path])
        if closed and _boxes_text(box, texts, short):
            continue
        found.append({"what": what, "paths": paths, "chain": True,
                      "dashed": all(srcs[segs[k][3]].dashed for k in ks)})
    for x in others:
        pts = [p for path in x["paths"] for p in path]
        if not pts or note_layer(x.get("layer", "")):
            continue
        bx0, by0, bx1, by1 = _bbox(pts)
        if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
            continue
        if x["kind"] == "circle":
            if x["r"] <= limit or not inner(x["c"]):
                continue
            found.append({"what": f"一个圆（直径 {_mm(2 * x['r'])}，太大，不像孔）", "paths": x["paths"]})
            continue
        share = sum(1 for p in pts if _inside(p, poly)) / len(pts)
        if share < 0.5 or not any(inner(p) for p in pts):
            continue
        if x["kind"] == "insert":
            if x["note"] or any(any(math.hypot(c[0] - hc[0], c[1] - hc[1]) <= SNAP for hc, _r in holes)
                                for c, _cr in x["circles"]):
                continue
            name = x["name"]
            what = f"一个块「{name}」" if name and not name.startswith("*") else "一个块"
        else:
            what = {"hatch": "一块填充", "ellipse": "一个椭圆"}.get(x["kind"], "一条样条曲线")
        found.append({"what": what, "paths": x["paths"]})
    groups = _near_groups(found, max(SNAP * 4, float(cfg["merge_frac"]) * short), 0.1 * short)
    if len(groups) > max(1, int(cfg["max_left"])):
        groups = [[m for g in groups for m in g]]
        pts = [q for m in groups[0] for path in m["paths"] for q in path]
        bx0, by0, bx1, by1 = _bbox(pts)
        said = [f"一大片线（{len(groups[0])} 样，占 {_mm(bx1 - bx0)}×{_mm(by1 - by0)}）"]
    else:
        said = [_group_said(g) for g in groups]
    rows = [(what, [path for m in g for path in m["paths"]]) for what, g in zip(said, groups)]
    rows.sort(key=lambda t: (-round(max(p[1] for path in t[1] for p in path) / 20.0),
                             min(p[0] for path in t[1] for p in path)))
    return [Left(no=i, what=what, paths=paths) for i, (what, paths) in enumerate(rows, start=1)]


def _boxes_text(box, texts, short: float) -> bool:
    """一圈小框里写着字：那是围着一行字的框（「玻璃标签位置」），不是玻璃上的东西。"""
    bx0, by0, bx1, by1 = box
    if max(bx1 - bx0, by1 - by0) > 0.25 * short:
        return False
    return any(bx0 <= p[0] <= bx1 and by0 <= p[1] <= by1 for p, _s in texts)


def _near_groups(found: list, gap: float, small: float) -> list:
    """并成几组：说法一模一样的并成一组（同样的一圈画了好多处）；小的几样（外接框不过 `small`）挨得近
    （相距 `gap` 以内）的并成一组（玻璃上画的三道斜线、一条框带两头的短线）。大的不按远近并——
    一圈大框的外接框把片里别的都框在里面，按外接框并就全并成一样了。"""
    boxes = [_bbox([q for path in f["paths"] for q in path]) for f in found]
    parent = list(range(len(found)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict = {}
    for i, f in enumerate(found):
        j = seen.setdefault(f["what"], i)
        if j != i:
            parent[root(i)] = root(j)
    little = [i for i, (bx0, by0, bx1, by1) in enumerate(boxes) if max(bx1 - bx0, by1 - by0) <= small]
    for n, i in enumerate(little):
        ax0, ay0, ax1, ay1 = boxes[i]
        for j in little[n + 1:]:
            bx0, by0, bx1, by1 = boxes[j]
            if ax0 - gap <= bx1 and bx0 - gap <= ax1 and ay0 - gap <= by1 and by0 - gap <= ay1:
                parent[root(i)] = root(j)
    out: dict = {}
    for i, f in enumerate(found):
        out.setdefault(root(i), []).append(f)
    return list(out.values())


def _group_said(group: list) -> str:
    """一组说成一句：一样就照它；几样一样的写「共 N 处」；不一样的写几样、多大。"""
    if len(group) == 1:
        return group[0]["what"]
    whats = {m["what"] for m in group}
    if len(whats) == 1:
        return f"{group[0]['what']}，共 {len(group)} 处"
    pts = [q for m in group for path in m["paths"] for q in path]
    x0, y0, x1, y1 = _bbox(pts)
    if all(m.get("chain") for m in group):
        kind = "虚线" if all(m.get("dashed") for m in group) else "线"
    else:
        kind = "图形"
    return f"一组{kind}（{len(group)} 样，占 {_mm(x1 - x0)}×{_mm(y1 - y0)}）"


def _mm(v: float) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(round(float(v), 1))


def _chain_said(ks: list, segs: list, srcs: list) -> tuple[str, bool]:
    """一串连着的线说成一句：几段、闭没闭合、虚线还是实线、多大、在哪个图层。交回 (那一句, 闭没闭合)。"""
    dashed = all(srcs[segs[k][3]].dashed for k in ks)
    line = "虚线" if dashed else "线"
    layers = {srcs[segs[k][3]].layer for k in ks}
    pts = [p for k in ks for p in _seg_pts(segs[k][0], segs[k][1], segs[k][2])]
    x0, y0, x1, y1 = _bbox(pts)
    deg: dict = {}
    for k in ks:
        for p in (segs[k][0], segs[k][1]):
            key = (round(p[0] / SNAP), round(p[1] / SNAP))
            deg[key] = deg.get(key, 0) + 1
    closed = len(ks) >= 3 and all(v == 2 for v in deg.values())
    if len(ks) == 1:
        a, b, bulge, _src = segs[ks[0]]
        if bulge:
            r, length = _arc_of(a, b, bulge)
            what = f"一段弧{line}（半径 {_mm(r)}，弧长 {_mm(length)}）"
        else:
            what = f"一条直{line}（长 {_mm(math.hypot(b[0] - a[0], b[1] - a[1]))}）"
    elif closed:
        what = f"一圈闭合的{line}（{_mm(x1 - x0)}×{_mm(y1 - y0)}）"
    else:
        what = f"一串{line}（{len(ks)} 段，占 {_mm(x1 - x0)}×{_mm(y1 - y0)}）"
    layer = next(iter(layers)) if len(layers) == 1 else ""
    if layer and layer != "0":
        what += f"，图层「{layer}」"
    return what, closed


def _is_name(s: str) -> bool:
    from bll.dwg.glass_no import Rules

    s = s.strip()
    if not _NAME_RE.match(s) or not re.search(r"[A-Za-z]", s) or not re.search(r"\d", s):
        return False
    try:
        return not Rules().not_glass(s)
    except Exception:  # noqa: BLE001 - 配错的正则：照宽松的认
        return True


def _is_config(s: str) -> bool:
    return bool(_CONFIG_RE.search(s)) and len(s) <= 60


def _nearest_text(texts, box, reach: float, ok) -> str:
    best = None
    for p, s in texts:
        if not ok(s):
            continue
        d = _gap(p, box)
        if d <= reach and (best is None or d < best[0]):
            best = (d, s)
    return best[1] if best else ""


# ---------------------------------------------------------------- 几何小件

def _bbox(pts) -> tuple:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _area(poly) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2.0


def _centroid(poly) -> tuple:
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


def _inside(p, poly) -> bool:
    x, y = p
    hit = False
    for (xa, ya), (xb, yb) in zip(poly, poly[1:] + poly[:1]):
        if (ya > y) != (yb > y) and x < (xb - xa) * (y - ya) / (yb - ya) + xa:
            hit = not hit
    return hit


def _gap(p, box) -> float:
    x0, y0, x1, y1 = box
    dx = max(x0 - p[0], 0.0, p[0] - x1)
    dy = max(y0 - p[1], 0.0, p[1] - y1)
    return math.hypot(dx, dy)


# ---------------------------------------------------------------- 预览图

def piece_pngs(doc, boxes: list, *, dpi: int = 110, lefts: list | None = None) -> list:
    """客户图上每一片那一块（外接框四周放出半片）各渲一张 PNG（字节）。渲不出的那一张是空字节。

    `lefts`：每一片没读进来的东西（[[`Left`]]，同 `boxes` 一一对应）——描红、标编号（同确认窗里那一行的编号），
    用户 2026-12-13：「没读进来的线用户要知道是哪一条」。"""
    import io
    import tempfile

    from bll.dwg import to_pdf

    out = [b"" for _ in boxes]
    try:
        from reportlab.pdfgen import canvas
        import pypdfium2 as pdfium
    except ImportError:
        return out
    from bll import pdfium_guard

    try:
        player = to_pdf.record_doc(doc, color=True)
    except Exception:  # noqa: BLE001 - 画不出：左边就不摆原图
        return out
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "片.pdf"
        c = canvas.Canvas(str(pdf_path))
        drawn = []
        for k, (x0, y0, x1, y1) in enumerate(boxes):
            pad = 0.45 * max(x1 - x0, y1 - y0)
            count, fit = to_pdf.draw_page(c, player, (x0 - pad, y0 - pad, x1 + pad, y1 + pad))
            drawn.append(count > 0)
            if count:
                if fit is not None and lefts and k < len(lefts) and lefts[k]:
                    _mark_left(c, fit, lefts[k])
                c.showPage()
        c.save()
        if not any(drawn):
            return out
        scale = dpi / 72.0
        with pdfium_guard.held():
            pdoc = pdfium.PdfDocument(str(pdf_path))
        try:
            page_no = 0
            for k, ok in enumerate(drawn):
                if not ok:
                    continue
                with pdfium_guard.held():
                    page = pdoc[page_no]
                with pdfium_guard.held():
                    try:
                        img = pdfium_guard.render_pil(page, scale=scale)
                    finally:
                        page.close()
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                out[k] = buf.getvalue()
                page_no += 1
        finally:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(pdoc)
    return out


def _mark_left(c, fit, lefts: list) -> None:
    """没读进来的那几样在这一页上描红，旁边一个圈写编号（同确认窗里那一行）。"""
    c.saveState()
    try:
        c.setStrokeColorRGB(0.85, 0.12, 0.12)
        c.setLineWidth(2.2)
        c.setLineCap(1)
        c.setLineJoin(1)
        for item in lefts:
            for path in item.paths:
                pts = [fit.to_paper(x, y) for x, y in path]
                if len(pts) < 2:
                    continue
                p = c.beginPath()
                p.moveTo(*pts[0])
                for q in pts[1:]:
                    p.lineTo(*q)
                c.drawPath(p, stroke=1, fill=0)
        size = 8.5
        for item in lefts:
            pts = [fit.to_paper(x, y) for path in item.paths for x, y in path]
            if not pts:
                continue
            top = max(pts, key=lambda q: (q[1], q[0]))
            x = min(max(top[0] + size, size + 2), fit.width - size - 2)
            y = min(max(top[1] + size, size + 2), fit.height - size - 2)
            c.setFillColorRGB(1, 1, 1)
            c.setLineWidth(1.4)
            c.circle(x, y, size, stroke=1, fill=1)
            c.setFillColorRGB(0.85, 0.12, 0.12)
            c.setFont("Helvetica-Bold", 10 if item.no < 10 else 8)
            c.drawCentredString(x, y - 3.5, str(item.no))
    finally:
        c.restoreState()
