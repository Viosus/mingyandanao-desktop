"""画完看排版：字叠字、孔压字、线穿字（2026-12-13，照中融给 Claude 用的出图 skill「出图前全量复查」第 2 条）。

和 `verify` 不一样：`verify` 核的是**数**（孔、轮廓段数、每条标注的值），对不上就不出文件；这里核的是**摆得清不清楚**，
只报出来、不拦——一张字有点挤的图照样是一张对的图，拦了反倒让人拿不到图。报出来的放进出图那一句（人去 CAD 里挪一下），
测试里拿它当回归网：示例图与真案例上不许多出新的（`tests/test_draw_layout_check.py`）。

把画出来的文档当一张陌生图纸看（不看排版时算的坐标）：
- **字**：模型空间与块里的 TEXT / MTEXT，标注（含 φ / R 引线）几何块里的字；外框用 ezdxf 照字体量出来的那一圈
  （`disassemble.make_primitive`，斜着写的字是斜的框），上下各收字高的 `SHRINK`、左右收两成字高——字框本来就比笔画宽一圈，
  不收会把刚好挨着的两个字当成叠着。
- **线**：玻璃轮廓、水切线、别的标注的尺寸线与界线（同一条标注自己的线不算：字本来就写在自己的尺寸线上）；
  块里画的示意（沉头剖面、放大图、断面示意）的线不看——中轴线穿过「A片」「开喇叭孔沉头」是中融员工图上本来的画法；
  填充、箭头、图框标题栏不看。
- **孔**：圆。
规矩照那份 skill：字与字不许叠；字不许压在孔上；线不许穿过字——**400 以内的短尺寸例外**（孔到边那种短尺寸，
字贴着孔写、压到边线是客户图上本来的样子）。
"""

from __future__ import annotations

import math

#: 字框上下各收字高的几成、左右各收几成（字框比笔画大一圈）
SHRINK = 0.18
SIDE_SHRINK = 0.2
#: 短尺寸：显示的数小于它的标注，字允许压线（skill 原话「除 400 以内的短尺寸外」）
SHORT = 400.0
#: 报几条就停（一张图挤成一团时不刷一长串）
MAX_SAID = 5

Pt = tuple


def _estimate(label: str, h: float) -> float:
    """照字数估宽（不靠字体）：中文一个字高，数字字母 0.6，点、逗号这类 0.3。"""
    w = 0.0
    for ch in label:
        if ord(ch) > 0x2E7F:
            w += 1.0
        elif ch in ".,:;'|!":
            w += 0.3
        else:
            w += 0.6
    return w * h


def _quad_of(text, label: str, h: float) -> list[Pt] | None:
    """一条字的外框（四个角，按顺序）；量不出来交回 None。
    照字体量（`disassemble.make_primitive`，斜着写的字是斜的框）；量出来比照字数估的宽一倍多——这台机器上没那个字体、
    或者 MTEXT 量成了它的栏宽——就留下那一圈的方向与中心、宽换成估的。"""
    try:
        from ezdxf import disassemble

        prim = disassemble.make_primitive(text)
        vs = [(float(v[0]), float(v[1])) for v in prim.vertices()]
    except Exception:  # noqa: BLE001 - 量不出的字不看
        return None
    if len(vs) >= 5 and abs(vs[0][0] - vs[-1][0]) < 1e-9 and abs(vs[0][1] - vs[-1][1]) < 1e-9:
        vs = vs[:-1]
    if len(vs) != 4:
        return None
    est = _estimate(label, h) if h > 0 else 0.0
    a, b, c, d = vs
    along = math.hypot(b[0] - a[0], b[1] - a[1])
    if est > 0 and along > 2.0 * est:
        ua = ((b[0] - a[0]) / along, (b[1] - a[1]) / along)
        mid = ((a[0] + c[0]) / 2.0, (a[1] + c[1]) / 2.0)
        up = (d[0] - a[0], d[1] - a[1])
        half = est / 2.0
        a = (mid[0] - ua[0] * half - up[0] / 2.0, mid[1] - ua[1] * half - up[1] / 2.0)
        b = (a[0] + ua[0] * est, a[1] + ua[1] * est)
        c = (b[0] + up[0], b[1] + up[1])
        d = (a[0] + up[0], a[1] + up[1])
        vs = [a, b, c, d]
    return vs


def _height(text) -> float:
    key = "char_height" if text.dxftype() == "MTEXT" else "height"
    try:
        return float(text.dxf.get(key, 0) or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def _shrunk(quad: list[Pt], h: float) -> list[Pt] | None:
    """往里收：沿字的方向两头各收 `SIDE_SHRINK`×字高，垂直方向各收 `SHRINK`×字高。收没了交回 None。"""
    a, b, c, d = quad
    along = (b[0] - a[0], b[1] - a[1])
    up = (d[0] - a[0], d[1] - a[1])
    la, lu = math.hypot(*along), math.hypot(*up)
    if la <= 0 or lu <= 0:
        return None
    sa, su = SIDE_SHRINK * h, SHRINK * h
    if la <= 2 * sa or lu <= 2 * su:
        return None
    ua, uu = (along[0] / la, along[1] / la), (up[0] / lu, up[1] / lu)
    o = (a[0] + ua[0] * sa + uu[0] * su, a[1] + ua[1] * sa + uu[1] * su)
    wa, wu = la - 2 * sa, lu - 2 * su
    return [o, (o[0] + ua[0] * wa, o[1] + ua[1] * wa),
            (o[0] + ua[0] * wa + uu[0] * wu, o[1] + ua[1] * wa + uu[1] * wu),
            (o[0] + uu[0] * wu, o[1] + uu[1] * wu)]


def _axes(poly: list[Pt]) -> list[Pt]:
    out = []
    for i in range(len(poly)):
        p, q = poly[i], poly[(i + 1) % len(poly)]
        ex, ey = q[0] - p[0], q[1] - p[1]
        n = math.hypot(ex, ey)
        if n > 0:
            out.append((-ey / n, ex / n))
    return out


def _project(poly: list[Pt], ax: Pt) -> tuple[float, float]:
    vals = [p[0] * ax[0] + p[1] * ax[1] for p in poly]
    return min(vals), max(vals)


def _convex_hit(a: list[Pt], b: list[Pt]) -> bool:
    """两个凸多边形（含线段当两点的「多边形」）相交没有：分离轴。"""
    for ax in _axes(a) + _axes(b):
        a0, a1 = _project(a, ax)
        b0, b1 = _project(b, ax)
        if a1 <= b0 or b1 <= a0:
            return False
    return True


def seg_hits_quad(p: Pt, q: Pt, quad: list[Pt]) -> bool:
    """一条线段碰不碰一个凸四边形（排版时「标」躲线也用它）。"""
    return _seg_hits(p, q, quad)


def circle_hits_quad(c: Pt, r: float, quad: list[Pt]) -> bool:
    """一个圆碰不碰一个凸四边形（排版时「标」躲孔也用它）。"""
    return _circle_hits(c, r, quad)


def _seg_hits(p: Pt, q: Pt, quad: list[Pt]) -> bool:
    seg = [p, q]
    for ax in _axes(quad) + _axes(seg):
        s0, s1 = _project(seg, ax)
        b0, b1 = _project(quad, ax)
        if s1 <= b0 or b1 <= s0:
            return False
    return True


def _circle_hits(c: Pt, r: float, quad: list[Pt]) -> bool:
    # 圆心到四边形的最近点
    signs = [(q[0] - p[0]) * (c[1] - p[1]) - (q[1] - p[1]) * (c[0] - p[0]) for p, q in zip(quad, quad[1:] + quad[:1])]
    if all(s >= 0 for s in signs) or all(s <= 0 for s in signs):
        return True
    best = float("inf")
    for p, q in zip(quad, quad[1:] + quad[:1]):
        ex, ey = q[0] - p[0], q[1] - p[1]
        ll = ex * ex + ey * ey
        t = 0.0 if ll <= 0 else max(0.0, min(1.0, ((c[0] - p[0]) * ex + (c[1] - p[1]) * ey) / ll))
        x, y = p[0] + ex * t, p[1] + ey * t
        best = min(best, math.hypot(c[0] - x, c[1] - y))
    return best < r


def _number(s: str) -> float | None:
    import re

    m = re.search(r"\d+(?:\.\d+)?", s or "")
    return float(m.group()) if m else None


class _Sheet:
    def __init__(self):
        self.texts: list[dict] = []        # {quad, owner, short, label}
        self.segs: list[tuple] = []        # (p, q, owner)
        self.circles: list[tuple] = []     # (c, r)


def _arc_points(e, n_min: int = 8) -> list[Pt]:
    c = e.dxf.center
    r = float(e.dxf.radius)
    a0, a1 = math.radians(float(e.dxf.start_angle)), math.radians(float(e.dxf.end_angle))
    if a1 <= a0:
        a1 += 2 * math.pi
    n = max(n_min, int((a1 - a0) / math.radians(7.5)) + 1)
    return [(c[0] + r * math.cos(a0 + (a1 - a0) * i / n), c[1] + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def _take(sheet: _Sheet, e, owner, *, short: bool, skip_layers: set, depth: int = 0, in_block: bool = False) -> None:
    kind = e.dxftype()
    layer = str(e.dxf.get("layer", "0"))
    if layer in skip_layers or depth > 4:
        return
    if kind in ("TEXT", "MTEXT", "ATTRIB"):
        label = e.plain_text() if hasattr(e, "plain_text") else str(e.dxf.get("text", ""))
        label = " ".join(str(label).split())
        if not label:
            return
        h = _height(e)
        quad = _quad_of(e, label, h)
        if quad is None:
            return
        tag = owner if owner is not None else ("t", id(e))
        sheet.texts.append({"quad": quad, "h": h, "owner": tag, "short": short, "label": label})
    elif kind == "LINE":
        if in_block:
            return
        s, t = e.dxf.start, e.dxf.end
        sheet.segs.append(((s[0], s[1]), (t[0], t[1]), owner))
    elif kind == "ARC":
        if in_block:
            return
        pts = _arc_points(e)
        for p, q in zip(pts, pts[1:]):
            sheet.segs.append((p, q, owner))
    elif kind == "CIRCLE":
        c = e.dxf.center
        sheet.circles.append(((c[0], c[1]), float(e.dxf.radius)))
    elif kind in ("LWPOLYLINE", "POLYLINE"):
        try:
            for sub in e.virtual_entities():
                _take(sheet, sub, owner, short=short, skip_layers=skip_layers, depth=depth + 1, in_block=in_block)
        except Exception:  # noqa: BLE001
            return
    elif kind in ("DIMENSION", "ARC_DIMENSION"):
        handle = ("d", e.dxf.handle or id(e))
        try:
            subs = list(e.virtual_entities())
        except Exception:  # noqa: BLE001
            return
        texts = [s for s in subs if s.dxftype() in ("TEXT", "MTEXT")]
        num = None
        for s in texts:
            num = _number(s.plain_text() if hasattr(s, "plain_text") else "")
            if num is not None:
                break
        if num is None:
            num = float(e.dxf.get("actual_measurement", 0) or 0)
        is_short = num < SHORT
        for s in subs:
            _take(sheet, s, handle, short=is_short, skip_layers=set(), depth=depth + 1)
    elif kind == "INSERT":
        try:
            subs = list(e.virtual_entities())
        except Exception:  # noqa: BLE001
            return
        for s in subs:
            _take(sheet, s, None, short=short, skip_layers=skip_layers, depth=depth + 1, in_block=True)


def collect(doc, *, skip_layers=()) -> _Sheet:
    """把文档里的字、线、圆摊开（块与标注都展开、坐标换到模型空间）。"""
    sheet = _Sheet()
    skip = set(skip_layers)
    for e in doc.modelspace():
        _take(sheet, e, None, short=False, skip_layers=skip)
    return sheet


#: 三种毛病：字叠字、字压孔、线穿字
KINDS = ("overlap", "hole", "line")


def problems(doc, *, skip_layers=(), kinds=KINDS) -> list[str]:
    """排版上看得见的毛病（人话，最多 `MAX_SAID` 条）；空 = 摆得清楚。`kinds` 挑看哪几种：出图那一句只说前两种
    （中融员工的图上对角线照样穿过片里的孔距，那是人认可的画法），测试里三种都看。"""
    sheet = collect(doc, skip_layers=skip_layers)
    boxes = []
    for t in sheet.texts:
        inner = _shrunk(t["quad"], t["h"] or 1.0)
        if inner is not None:
            boxes.append((t, inner))
    said: list[str] = []
    seen: set = set()

    def say(key, text):
        if key in seen:
            return
        seen.add(key)
        said.append(text)

    for i, (ta, qa) in enumerate(boxes if "overlap" in kinds else []):
        for tb, qb in boxes[i + 1:]:
            if ta["owner"] == tb["owner"] and ta["owner"][0] == "d":
                continue                          # 同一条标注里的几段字（覆盖字拆的行）
            if _convex_hit(qa, qb):
                say(("tt", ta["label"], tb["label"]), f"「{ta['label']}」和「{tb['label']}」叠在一起")
    for t, q in (boxes if "hole" in kinds else []):
        for c, r in sheet.circles:
            if r > 3.0 * (t["h"] or 1.0) and all(math.hypot(p[0] - c[0], p[1] - c[1]) < r for p in q):
                continue                          # 字整个落在一个大圈里：那是放大图的圈，不是孔
            if _circle_hits(c, r, q):
                say(("tc", t["label"]), f"「{t['label']}」压在孔上")
                break
    for t, q in (boxes if "line" in kinds else []):
        if t["short"]:
            continue
        for p, r2, owner in sheet.segs:
            if owner is not None and owner == t["owner"]:
                continue
            if _seg_hits(p, r2, q):
                say(("tl", t["label"]), f"有线穿过「{t['label']}」")
                break
    return said[:MAX_SAID] + ([f"另有 {len(said) - MAX_SAID} 处"] if len(said) > MAX_SAID else [])
