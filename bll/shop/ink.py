"""勾与手写的数据格式：电脑版、网页版服务端、手机 App 三处同一份（2026-12-02）。

为什么单列一个模块：笔迹由客户端画、服务端校验、别的客户端再画出来。三处各写一份量化与简化，同一笔在两块屏上就不是一个样子。
这里是纯函数、零 Qt、零库；手机 App 那一份 Dart（`lib/shop/shop_ink.dart`）照这里写，两边拿同一份
`tests/fixtures/shop_ink_vectors.json` 对拍（`tools/make_shop_ink_vectors.py` 生成）。

格式
----
- **坐标**：页的点（1/72 英寸），原点左上、y 向下；存成整数**分点**（点 × 10，四舍五入）。页图多大、屏幕怎么缩放都不影响它。
- **一条操作**（客户端交来、也是存下来再发给别的客户端的样子）::

      {"cid": "<32 位十六进制>", "op": "stroke", "layer": "钢化", "page": "<页键>",
       "color": "#D4380D", "w": 20, "pts": [x0, y0, x1, y1, …]}
      {"cid": …, "op": "erase", "layer": "钢化", "target": "<被擦那一笔的 cid>"}
      {"cid": …, "op": "tick" | "untick", "layer": "钢化", "row": "<行键>"}

  服务端另补 `seq`（这张单里的序号）、`by` / `by_name`（谁）、`at`（几点，北京时间）。
- **笔迹**：`w` 是线宽（分点，5～80）；折线直连、圆头圆角；只有一个点时画直径 `w` 的实心圆。
  采点时丢掉离上一点不足 0.5 点的；抬笔后做 Douglas-Peucker（容差 0.3 点）；一笔最多 `max_points` 个点，超了断成几笔
  （下一笔的第一个点 = 上一笔的最后一个点，看起来还是连着的）。
- **擦**是整笔擦：记一条 `erase` 指向那一笔，原来那一条不删（只增不改）。
- **勾**：同一个 (行, 图层) 上序号最大的那一条说了算。字形由格子的矩形算出来（`tick_glyph`），三处画出来一个样。
- **撤销**不是单独的操作：撤一笔 = 擦它，撤一个勾 = `untick`。

纯 bll，只 import 标准库。
"""

from __future__ import annotations

import json
import re
import uuid

#: 点 → 存的整数
SCALE = 10
OP_STROKE = "stroke"
OP_ERASE = "erase"
OP_TICK = "tick"
OP_UNTICK = "untick"
OPS = (OP_STROKE, OP_ERASE, OP_TICK, OP_UNTICK)

W_MIN = 5
W_MAX = 80
#: 界面上给的三档线宽（分点）
PEN_WIDTHS = (10, 20, 40)
#: 采点：离上一点不足这么远的丢掉（分点）
MIN_STEP = 5
#: 抬笔后简化的容差（分点）
SIMPLIFY_TOL = 3
#: 坐标的上限（分点）：图纸页可以很大（A0 长边约 3370 点），再大就是写坏了
COORD_MAX = 600000

_CID_RE = re.compile(r"[0-9a-f]{32}\Z")
_COLOR_RE = re.compile(r"#[0-9A-F]{6}\Z")
_LAYER_MAX = 24
_KEY_MAX = 64

BAD_SHAPE = "这一条标注的格式不对。"
BAD_CID = "这一条标注没有编号。"
BAD_OP = "认不出这一条标注是哪一种。"
BAD_LAYER = "这一条标注没写是哪一层。"
BAD_STROKE = "这一笔的点或线宽不对。"
TOO_BIG = "这一笔太长了。"
BAD_TARGET = "这一条标注没写是哪一行 / 哪一页 / 哪一笔。"


def new_cid() -> str:
    """客户端给一条操作起的编号（32 位十六进制）。"""
    return uuid.uuid4().hex


def norm_cid(value) -> str:
    """交来的编号规整成 32 位小写十六进制；带短横的 UUID 也认；不对回空串。"""
    text = str(value or "").strip().lower().replace("-", "")
    return text if _CID_RE.match(text) else ""


def quantize(points_pt) -> list:
    """[(x 点, y 点), …] 或扁平的 [x0, y0, …] → 扁平的整数分点。"""
    flat: list = []
    for item in points_pt or ():
        if isinstance(item, (tuple, list)):
            flat.extend(item[:2])
        else:
            flat.append(item)
    if len(flat) % 2:
        flat = flat[:-1]
    out: list = []
    for value in flat:
        number = float(value) * SCALE
        out.append(int(number + 0.5) if number >= 0 else -int(-number + 0.5))
    return out


def thin(pts, min_step: int = MIN_STEP) -> list:
    """采点时的抽稀：离上一个留下的点不足 `min_step` 的丢掉；最后一个点总留着。"""
    pts = list(pts or ())
    n = len(pts) // 2
    if n <= 2:
        return pts[:n * 2]
    out = [pts[0], pts[1]]
    limit = min_step * min_step
    for i in range(1, n - 1):
        dx = pts[2 * i] - out[-2]
        dy = pts[2 * i + 1] - out[-1]
        if dx * dx + dy * dy >= limit:
            out.extend((pts[2 * i], pts[2 * i + 1]))
    out.extend((pts[2 * n - 2], pts[2 * n - 1]))
    return out


def _dist2_to_segment(px: int, py: int, ax: int, ay: int, bx: int, by: int) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return float((px - ax) ** 2 + (py - ay) ** 2)
    t = ((px - ax) * dx + (py - ay) * dy) / float(dx * dx + dy * dy)
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    cx, cy = ax + t * dx, ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def simplify(pts, tol: int = SIMPLIFY_TOL) -> list:
    """Douglas-Peucker：离两端连线不超过 `tol` 的中间点去掉。不递归（一笔上千点也不怕栈深）。
    距离相等时取下标小的那个点——三处实现照这一条才对得上。"""
    pts = list(pts or ())
    n = len(pts) // 2
    if n <= 2:
        return pts[:n * 2]
    keep = [False] * n
    keep[0] = keep[n - 1] = True
    limit = float(tol * tol)
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay, bx, by = pts[2 * a], pts[2 * a + 1], pts[2 * b], pts[2 * b + 1]
        worst, where = -1.0, -1
        for i in range(a + 1, b):
            d = _dist2_to_segment(pts[2 * i], pts[2 * i + 1], ax, ay, bx, by)
            if d > worst:
                worst, where = d, i
        if worst > limit:
            keep[where] = True
            stack.append((a, where))
            stack.append((where, b))
    out: list = []
    for i in range(n):
        if keep[i]:
            out.extend((pts[2 * i], pts[2 * i + 1]))
    return out


def split(pts, max_points: int) -> list:
    """一笔超过 `max_points` 个点就断成几笔；下一笔的第一个点 = 上一笔的最后一个点。"""
    pts = list(pts or ())
    n = len(pts) // 2
    max_points = max(2, int(max_points))
    if n <= max_points:
        return [pts[:n * 2]] if n else []
    out = []
    start = 0
    while start < n - 1:
        end = min(start + max_points - 1, n - 1)
        out.append(pts[2 * start:2 * end + 2])
        start = end
    return out


def prepare(points_pt, *, max_points: int) -> list:
    """抬笔时客户端做的那一整套：量化 → 抽稀 → 简化 → 太长就断。交回一笔或几笔的 `pts`。"""
    return split(simplify(thin(quantize(points_pt))), max_points)


def tick_glyph(cell) -> list:
    """一个勾单格 `[x0, y0, x1, y1]`（点）里的勾怎么画：三个点的折线（分点）。

    格内居中取边长 `0.8 × min(宽, 高)` 的方块，折线过 (0.20, 0.55) → (0.42, 0.78) → (0.80, 0.25)。"""
    x0, y0, x1, y1 = [float(v) for v in cell]
    side = 0.8 * min(x1 - x0, y1 - y0)
    left = (x0 + x1) / 2.0 - side / 2.0
    top = (y0 + y1) / 2.0 - side / 2.0
    return quantize([(left + side * fx, top + side * fy) for fx, fy in ((0.20, 0.55), (0.42, 0.78), (0.80, 0.25))])


def tick_width(cell) -> int:
    """勾的线宽（分点）：`max(1.2 点, 边长 × 0.12)`。"""
    x0, y0, x1, y1 = [float(v) for v in cell]
    side = 0.8 * min(x1 - x0, y1 - y0)
    return int(max(1.2, side * 0.12) * SCALE + 0.5)


def _text(value, limit: int) -> str:
    text = str(value or "").strip()
    return text if 0 < len(text) <= limit else ""


def clean_op(raw, *, max_points: int, max_bytes: int) -> tuple:
    """交来的一条操作规整成存的样子；形状不对交回 (None, 原因)。

    只看形状：编号、种类、图层名、笔迹的点与线宽颜色、指向的行 / 页 / 笔。**能不能写这一层、这一行这一页在不在**
    由 `marks.append` 照这张单的清单与这个人的权限判。认不得的键一律丢掉。"""
    if not isinstance(raw, dict):
        return None, BAD_SHAPE
    cid = norm_cid(raw.get("cid"))
    if not cid:
        return None, BAD_CID
    op = str(raw.get("op") or "")
    if op not in OPS:
        return None, BAD_OP
    layer = _text(raw.get("layer"), _LAYER_MAX)
    if not layer:
        return None, BAD_LAYER
    out = {"cid": cid, "op": op, "layer": layer}
    at = _text(raw.get("at"), 32)
    if at:
        out["at"] = at
    if op in (OP_TICK, OP_UNTICK):
        row = _text(raw.get("row"), _KEY_MAX)
        if not row:
            return None, BAD_TARGET
        out["row"] = row
        return out, ""
    if op == OP_ERASE:
        target = norm_cid(raw.get("target"))
        if not target:
            return None, BAD_TARGET
        out["target"] = target
        return out, ""
    page = _text(raw.get("page"), _KEY_MAX)
    if not page:
        return None, BAD_TARGET
    color = str(raw.get("color") or "").strip().upper()
    pts = raw.get("pts")
    width = raw.get("w")
    if (not _COLOR_RE.match(color) or isinstance(width, bool) or not isinstance(width, int)
            or not W_MIN <= width <= W_MAX or not isinstance(pts, list) or len(pts) < 2 or len(pts) % 2):
        return None, BAD_STROKE
    for value in pts:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= COORD_MAX:
            return None, BAD_STROKE
    if len(pts) // 2 > max_points:
        return None, TOO_BIG
    out.update(page=page, color=color, w=width, pts=list(pts))
    if len(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > max_bytes:
        return None, TOO_BIG
    return out, ""


def clamp_to_page(pts, width_pt: float, height_pt: float) -> list:
    """笔迹的点夹进页里（写出页边的那一截贴着边）。"""
    max_x = int(float(width_pt) * SCALE + 0.5)
    max_y = int(float(height_pt) * SCALE + 0.5)
    out = list(pts or ())
    for i in range(0, len(out) - 1, 2):
        out[i] = min(max(out[i], 0), max_x)
        out[i + 1] = min(max(out[i + 1], 0), max_y)
    return out


def fold(marks) -> dict:
    """一张单的操作日志（照序号从小到大）折成现在的样子。

    交回 `{"ticks": {(行键, 图层): 那一条 tick}, "strokes": {页键: [还在的笔迹，照序号]}}`。
    - 勾：同一个 (行, 图层) 上序号最大的那一条说了算，是 `untick` 就没有勾；
    - 笔迹：被 `erase` 指到的不算（擦与被擦的要在同一层，不在同一层的那条擦不作数）。"""
    last: dict = {}
    strokes: dict = {}
    by_cid: dict = {}
    erased: list = []
    for mark in sorted(marks or (), key=lambda m: int(m.get("seq") or 0)):
        op = mark.get("op")
        if op in (OP_TICK, OP_UNTICK):
            last[(str(mark.get("row") or ""), str(mark.get("layer") or ""))] = mark
        elif op == OP_STROKE:
            by_cid[str(mark.get("cid") or "")] = mark
        elif op == OP_ERASE:
            erased.append(mark)
    gone = set()
    for mark in erased:
        hit = by_cid.get(str(mark.get("target") or ""))
        if hit is not None and str(hit.get("layer") or "") == str(mark.get("layer") or ""):
            gone.add(str(hit.get("cid") or ""))
    for cid, mark in by_cid.items():
        if cid not in gone:
            strokes.setdefault(str(mark.get("page") or ""), []).append(mark)
    for page in strokes:
        strokes[page].sort(key=lambda m: int(m.get("seq") or 0))
    ticks = {key: mark for key, mark in last.items() if mark.get("op") == OP_TICK}
    return {"ticks": ticks, "strokes": strokes}
