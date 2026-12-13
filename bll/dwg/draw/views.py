"""把一张图的各个视图画进文档：每一片的立面、成品图、片内的字（2026-12-02，手画图转绘）。

排版（旋钮在绘图标准的 `layout` / `notes` 段）
------------------------------------------
- 几片左右并排，A 在左、B 在右，底边对齐；两片之间留的空取「片宽 × `pair_gap`」与「两边标注伸出去的宽度」里大的那个。
- 成品图摆在最右边；朝向说明在左下，底部标注外廓再往下 `notes.below`。
- 片标签写在片内中下部；「标」写在标准指定的那个角里。

顶层只有玻璃真形用 LINE / ARC / CIRCLE（`emit` 文件头）：这里的引线、缩进线一律用多段线。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.dwg.draw import annotate, emit
from bll.dwg.draw import geometry as g
from bll.dwg.draw.annotate import Annot
from bll.dwg.draw.geometry import Pt
from bll.dwg.draw.resolve import Model, PaneModel
from bll.dwg.draw.standard import Std

#: 片内的字离轮廓多远（毫米）
_INSET = 40.0


@dataclass
class Placed:
    """一个视图摆在哪：`off` 是它的局部坐标挪到图纸上的位移；`box` 是连标注在内的外廓。"""

    name: str
    pane: PaneModel
    annot: Annot
    off: Pt
    finished: bool = False
    box: tuple = (0.0, 0.0, 0.0, 0.0)


@dataclass
class Sheet:
    views: list[Placed] = field(default_factory=list)
    extra_dims: list = field(default_factory=list)      # 不属于哪一片的标注（放大图、剖面里的）


def _extent(pane: PaneModel, annot: Annot, off: Pt) -> tuple:
    x0, y0, x1, y1 = pane.box
    m = annot.margin
    return (x0 - m.get("left", 0.0) + off[0], y0 - m.get("bottom", 0.0) + off[1],
            x1 + m.get("right", 0.0) + off[0], y1 + m.get("top", 0.0) + off[1])


def _outline_decimals(spec) -> int:
    """外形那几个数写成几位（最多）：异形边长、四边形第二条对角线都是照这几个数算出来的，按它的位数显示。
    从客户的 CAD 图上直接读的数（`src="cad"`，图上的精确坐标）不算：人工拆的图照样写整数（2026-12-12 中融案例）。"""
    from bll.dwg.draw.emit import written_decimals

    o = spec.outline
    nums: list = []
    if o.kind == "rect":
        nums += [o.width, o.height]
    elif o.kind == "points":
        nums += [o.width, o.height]
        for v in o.points:
            nums += [v.x.dist, v.y.dist]
    elif o.kind == "quad":
        nums += list(o.sides) + [o.diag, o.diag2]
    vals = [float(n.v) for n in nums if n.v is not None and n.src != "cad"]
    return max((written_decimals(v) for v in vals), default=0)


def arrange(model: Model, std: Std) -> Sheet:
    """排版：每个视图的标注先排好，再从左往右摆。"""
    rect = model.spec.outline.kind == "rect"
    outline_dec = _outline_decimals(model.spec)
    overall: bool | str = True          # 四边形也标外接框（2026-12-12 照中融人工拆的图）
    details = wants_details(model)
    spans = ()
    bend = getattr(model, "bend", None)
    if bend is not None:
        # 圆弧玻璃的展开图：顶上「直段 | 弧长 N | 直段」，总宽不标（程序加出来的数）
        from bll.dwg.draw.emit import shown_number

        word = std.s("notes.arc_len")
        cuts = [(0.0, bend.a, "")] if bend.a > 0 else []
        shown = shown_number(round(bend.arc_len, bend.arc_decimals))
        cuts.append((bend.a, bend.a + bend.arc_len, f"{word}{shown}" if word else ""))
        if bend.b > 0:
            cuts.append((bend.a + bend.arc_len, bend.unfolded, ""))
        spans, overall = tuple(cuts), "h"
    sheet = Sheet()
    cursor = 0.0
    prev_right = 0.0
    items: list[tuple[str, PaneModel, bool]] = [(p.key, p, False) for p in model.panes]
    if model.finished_view:
        items += [(p.key, _finished_copy(p), True) for p in model.panes[:1]]
    for k, (name, pane, finished) in enumerate(items):
        notch_only = finished and any(m.kind == "vnotch" for m in pane.mods)
        annot = annotate.plan(pane, std, rect=rect, details=details, holes=not finished, overall=overall,
                              spans=spans, outline_dec=outline_dec, notch_only=notch_only)
        m = annot.margin
        x0, y0, _x1, _y1 = pane.box
        if k:
            cursor += max(pane.width * std.n("layout.pair_gap"), prev_right + m.get("left", 0.0) + 120.0)
        off = (cursor - x0, -y0)
        sheet.views.append(Placed(name, pane, annot, off, finished, _extent(pane, annot, off)))
        cursor += pane.width
        prev_right = m.get("right", 0.0)
    return sheet


def wants_details(model: Model) -> bool:
    want = model.spec.views.details
    return bool(want) if want is not None else True


def _finished_copy(pane: PaneModel) -> PaneModel:
    """成品图：同一片，实线画成品外形，不带水切线。"""
    from dataclasses import replace

    mods = [replace(m, waterjet=False) for m in pane.mods]
    return replace(pane, solid=list(pane.ring), hidden=[], mods=mods)


def shown_radius(h) -> float:
    """一个圆孔在正视图上画多大：喇叭孔沉头画大口那一圈，别的画孔径。"""
    return (h.dia_big if h.shape == "countersunk" and h.dia_big > h.dia else h.dia) / 2.0


def _note_leader(msp, p_from: Pt, p_to: Pt, std: Std) -> None:
    row = std.line("dim")
    msp.add_lwpolyline([p_from, p_to], dxfattribs=row)


def _lines_of(text: str) -> list[str]:
    return [s.strip() for s in str(text or "").replace("\n", "/").split("/") if s.strip()]


def draw_pane(doc, msp, view: Placed, std: Std, model: Model) -> None:
    pane, off = view.pane, view.off
    glass = std.line("glass")
    emit.add_segs(msp, pane.solid, glass, off)
    for path in pane.hidden:
        emit.add_polyline(msp, path, std.line("waterjet"), off, dashed=True)
    for h in pane.holes:
        c = (h.center[0] + off[0], h.center[1] + off[1])
        if h.shape == "rect":
            pts = [(c[0] - h.w / 2, c[1] - h.h / 2), (c[0] + h.w / 2, c[1] - h.h / 2),
                   (c[0] + h.w / 2, c[1] + h.h / 2), (c[0] - h.w / 2, c[1] + h.h / 2)]
            emit.add_segs(msp, [g.line(pts[i], pts[(i + 1) % 4]) for i in range(4)], glass)
        else:
            # 喇叭孔沉头：正视面上看得见的是大口那一圈，小孔的孔径写在剖面示意里（中融模板只画一个圆）
            msp.add_circle(c, shown_radius(h), dxfattribs=dict(glass))
    x0, y0, x1, y1 = pane.box
    cx = (x0 + x1) / 2.0

    # 卡槽：片内的一块，画框加填充
    for m in pane.mods:
        if m.kind == "slot" and m.frame is not None:
            w, d = m.t1 - m.t0, m.params.get("depth", 0.0)
            pts = [m.frame.pt(0, 0), m.frame.pt(w, 0), m.frame.pt(w, d), m.frame.pt(0, d)]
            row = std.line("hatch")
            msp.add_lwpolyline([(p[0] + off[0], p[1] + off[1]) for p in pts], close=True, dxfattribs=row)
            emit.add_hatch(msp, pts, [], std, angle=std.n("hatch.slot_angle"), step=std.n("hatch.slot_step"), off=off)

    # 彩釉带：外形与不彩釉的窗口之间填充
    if pane.frit:
        row = std.line("hatch")
        msp.add_lwpolyline([(p[0] + off[0], p[1] + off[1]) for p in pane.frit], close=True, dxfattribs=row)
        emit.add_hatch(msp, emit.ring_path(pane.ring), [list(pane.frit)], std,
                       angle=std.n("hatch.frit_angle"), step=std.n("hatch.frit_step"), off=off)
        legend = [s for row_ in (std.get("notes.frit") or []) for s in (row_ if isinstance(row_, list) else [row_])]
        if legend and not view.finished:
            h = std.n("text.label_h")
            px = x1 + view.annot.margin.get("right", 0.0) + 200.0
            py = (y0 + y1) / 2.0
            band = ((pane.frit[1][0] + x1) / 2.0, py)
            _note_leader(msp, (band[0] + off[0], band[1] + off[1]), (px - 40.0 + off[0], py + off[1]), std)
            for i, line in enumerate(legend):
                emit.add_text(msp, line, (px + off[0], py + off[1] - i * h * 1.5), h, std)
            view.box = (view.box[0], view.box[1], max(view.box[2], px + off[0] + h * 8), view.box[3])

    # 大小片：小片的边画成虚线
    for key, v in pane.step.items():
        if key in ("L", "R"):
            x = x0 + v if key == "L" else x1 - v
            segs = [g.line((x, y0), (x, y1))]
        else:
            y = y0 + v if key == "B" else y1 - v
            segs = [g.line((x0, y), (x1, y))]
        emit.add_polyline(msp, segs, std.line("section"), off, dashed=True)

    for dim in view.annot.dims:
        emit.add_dim(doc, msp, dim, std, off)

    # 水切线那一句：写在片外（那一侧的标注外面），从虚线引过去
    wj = std.s("notes.waterjet")
    if pane.hidden and wj and not view.finished:
        h = std.n("text.label_h")
        m0 = next((m for m in pane.mods if m.waterjet), None)
        path = pane.hidden[0]
        p = path[len(path) // 2].mid()
        cy_ = (y0 + y1) / 2.0
        if m0 is not None and m0.kind == "vnotch":
            # 顶点缺口：那一句写在片里、离口一截，引线拉到口的那一刀上（人工图 NC612）
            chord = ((m0.a[0] + m0.b[0]) / 2.0, (m0.a[1] + m0.b[1]) / 2.0)
            inward = g.unit(g.sub((cx, cy_), chord))
            q = g.add(chord, g.mul(inward, h * 7.0))
            _note_leader(msp, (chord[0] + off[0], chord[1] + off[1]), (q[0] + off[0], q[1] + off[1]), std)
            emit.add_text(msp, wj, (q[0] + off[0], q[1] + off[1] + h * 0.3), h, std, align="CENTER")
        else:
            if m0 is not None and m0.where == "edge" and m0.frame is not None:
                way = g.mul(m0.frame.v, -1.0)
            else:
                way = g.unit(g.sub(p, (cx, cy_)))
            if g.norm(way) == 0:
                way = (0.0, -1.0)
            mg = view.annot.margin
            if abs(way[0]) >= abs(way[1]):
                reach = (x1 - p[0] + mg.get("right", 0.0)) if way[0] > 0 else (p[0] - x0 + mg.get("left", 0.0))
            else:
                reach = (y1 - p[1] + mg.get("top", 0.0)) if way[1] > 0 else (p[1] - y0 + mg.get("bottom", 0.0))
            q = g.add(p, g.mul(way, reach / max(abs(way[0]), abs(way[1])) + h * 0.8))
            _note_leader(msp, (p[0] + off[0], p[1] + off[1]), (q[0] + off[0], q[1] + off[1]), std)
            right = way[0] >= 0
            ty = q[1] + off[1] - (h * 1.2 if way[1] < 0 else -h * 0.2)
            emit.add_text(msp, wj, (q[0] + off[0], ty), h, std, align="LEFT" if right else "RIGHT")
            bx0, by0, bx1, by1 = view.box
            view.box = (min(bx0, q[0] + off[0] - h * 4), min(by0, ty - h * 0.3), max(bx1, q[0] + off[0] + h * 4),
                        max(by1, ty + h * 1.3))

    # 成品图三个字、片标签、「标」
    if view.finished:
        word = std.s("notes.finished")
        if word:
            emit.add_text(msp, word, (cx + off[0], (y0 + y1) / 2.0 + off[1]), std.n("text.note_h"), std, align="MIDDLE")
        return
    label = pane.label
    if label and pane.holes:
        # 开孔的合片：片标签写在这一片下面（标注外面），片里留给孔位尺寸
        # （2026-12-12 照中融模板「开大小孔」「开喇叭孔沉头」与中山项目人工图）
        h = std.n("text.label_h")
        ty = view.box[1] - h * 1.8
        emit.add_text(msp, label, (cx + off[0], ty), h, std, align="CENTER")
        view.box = (view.box[0], ty - h * 0.4, view.box[2], view.box[3])
    elif label:
        emit.add_text(msp, label, (cx + off[0], (y0 + y1) / 2.0 + off[1]), std.n("text.label_h"), std,
                      align="MIDDLE")
    mark = std.s("notes.mark_text")
    corner = (model.spec.mark or "").upper()          # 写不写、写在哪个角由这一张图定（标准只给缺省的角）
    marked = pane.key != "A" or len(model.panes) == 1       # 有 A / B 两片时只写在 B 片上
    if mark and corner in ("BL", "BR", "TL", "TR") and marked:
        h = std.n("text.mark_h")
        from bll.dwg.draw.annotate import dim_lines

        segs = [s for d in view.annot.dims for s in dim_lines(d, std)]
        circles = [(x.center, shown_radius(x)) for x in pane.holes if x.shape != "rect"]
        for x in pane.holes:
            if x.shape == "rect":
                c0, c1 = (x.center[0] - x.w / 2.0, x.center[1] - x.h / 2.0), (x.center[0] + x.w / 2.0, x.center[1] + x.h / 2.0)
                segs += [(c0, (c1[0], c0[1])), ((c1[0], c0[1]), c1), (c1, (c0[0], c1[1])), ((c0[0], c1[1]), c0)]
        mx, my = mark_at(pane, corner, h, len(mark), avoid_segs=segs, avoid_circles=circles)
        emit.add_text(msp, mark, (mx + off[0], my + off[1]), h, std, align="LEFT" if corner.endswith("L") else "RIGHT")


def mark_at(pane: PaneModel, corner: str, h: float, chars: int = 1, *, avoid_segs=(), avoid_circles=()) -> Pt:
    """「标」的插入点（左对齐写左下 / 左上角的、右对齐写右边的）：贴着那个角的**真顶点**、往片内让开，字整个落在玻璃里。

    原先摆在外接框的角上：斜边的四边形、异形片那个角并不在外接框角上，字会写到玻璃外面或压在线上
    （2026-12-12 照中融人工拆的图改：人工图上「标」在左下角顶点里面、离两条边各一截）。
    `avoid_segs` / `avoid_circles`：标注的线与孔，「标」躲开它们——先顺着那条边往里挪，挪不开再往上（下）让一截
    （2026-12-13 排版检查查出：角上有孔时「标」正压在孔上，片里的孔距链穿过「标」）。"""
    x0, y0, x1, y1 = pane.box
    cx = x0 if corner.endswith("L") else x1
    cy = y0 if corner.startswith("B") else y1
    verts = list(pane.verts) or [(cx, cy)]
    vx, vy = min(verts, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    sx = 1.0 if corner.endswith("L") else -1.0
    sy = 1.0 if corner.startswith("B") else -1.0
    w = h * max(1, int(chars))
    poly = g.flatten(pane.ring) if pane.ring else [tuple(p) for p in verts]
    margin = h * 0.35
    from bll.dwg.draw.layout_check import circle_hits_quad, seg_hits_quad

    first = None
    for j in range(12):
        my = vy + sy * (_INSET + j * h * 0.6 + (0.0 if sy > 0 else h))
        lo_y, hi_y = my, my + h
        for k in range(60):
            mx = vx + sx * (_INSET + k * h * 0.25)
            left = mx if sx > 0 else mx - w
            box = [(left - margin, lo_y - margin), (left + w + margin, lo_y - margin),
                   (left + w + margin, hi_y + margin), (left - margin, hi_y + margin)]
            if not all(g.inside(p, poly) for p in box):
                continue
            first = first or (mx, my)
            if any(circle_hits_quad(c, r, box) for c, r in avoid_circles):
                continue
            if any(seg_hits_quad(p, q, box) for p, q in avoid_segs):
                continue
            return mx, my
    if first is not None:
        return first
    return vx + sx * _INSET, vy + sy * (_INSET + (0.0 if sy > 0 else h))


def draw_notes(msp, sheet: Sheet, std: Std, model: Model) -> float:
    """朝向说明：左下，底部标注外廓再往下。交回画到的最低处（下面的剖面、示意从它往下摆）。"""
    if not sheet.views:
        return 0.0
    floor = min(v.box[1] for v in sheet.views)
    lines = _lines_of(model.spec.front.v)
    if not lines:
        return floor
    h = std.n("text.note_h")
    x = min(v.off[0] + v.pane.box[0] for v in sheet.views)
    y = floor - std.n("notes.below")
    for i, line in enumerate(lines):
        emit.add_text(msp, line, (x, y - i * h * 1.5), h, std)
    return y - (len(lines) - 1) * h * 1.5 - h * 0.5


def draw_extras(doc, msp, sheet: Sheet, std: Std, model: Model, floor: float) -> None:
    """主视图下面另摆的几张：圆弧玻璃的 1-1 剖面、分面示意（都装成块，见 `bent` 文件头）。从左往右排。"""
    if not sheet.views:
        return
    from bll.dwg.draw import bent

    gap = std.n("layout.view_gap")
    x = min(v.off[0] + v.pane.box[0] for v in sheet.views)
    top = floor - gap * 0.5
    spec = model.spec
    bend = getattr(model, "bend", None)
    if bend is not None:
        w, _h = bent.draw_section(doc, msp, bend, std, (x, top), sheet.extra_dims)
        x += w + gap
    from bll.dwg.draw import countersink

    if countersink.facts(model) is not None:              # 合片开喇叭孔沉头：剖面示意（2026-12-12）
        labels = {p.key: p.label for p in model.panes}
        w, _h = countersink.draw(doc, msp, model, std, (x, top), sheet.extra_dims, labels)
        x += w + gap
    if spec.lites and (spec.views.section is None or spec.views.section):
        curved = spec.kind in ("bent", "arc_straight") or spec.bend is not None
        width = max(v.pane.width for v in sheet.views)
        bent.draw_stack(doc, msp, spec.lites, std, (x, top), curved=curved,
                        cavity=bool(spec.cavity or (spec.pair is not None and spec.pair.kind == "big_small")),
                        width=width)
