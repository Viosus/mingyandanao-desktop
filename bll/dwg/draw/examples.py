"""设置页「绘图标准」右边那几张示例图的参数（2026-12-02，手画图转绘 CAD）。

改标准的人要当场看得见这一格管的是图上的哪儿：字高、标注离轮廓多远、开口画成实线还是虚线水切线、五金开口切多深。
所以示例图不是存好的图片，是**参数 + 眼前这份标准**现画的（`draw.build` → `draw.to_doc` → `picture.picture_of`），
改一格重画一次。

口径
----
- 尺寸都是现编的中性数（不取自任何一家的单据），只为把每一类特征摆出来：孔、角上与边上的开口、圆角、四边形、
  彩釉带、两片、弧边。
- 图上的字用**这份标准自己的**：朝向说明取标准里的第一条、「标」写在标准指定的那个角、片标签照标准——
  改这几格示例图跟着变。
- 五金那两张用标准里**第一个填全了的**角上的预设 / 边上的预设现拼，玻璃的大小跟着预设的尺寸放；
  标准里没有这种预设就不出那一张。彩釉带那一张要标准里写了彩釉说明才出（基线里那一格是空的）。
- `names(std)` 只交这份标准现在画得出的那几张的名字；`spec(name, std)` 交参数（认不得的名字、出不了的那一张回 None）。

零 Qt、不读库。
"""

from __future__ import annotations

import math

from bll.dwg.draw import hardware, standard
from schemas.sketch import SketchSpec

HOLES = "矩形带孔"
CUTOUTS = "角上与边上的开口"
QUAD = "四边形"
ARC_EDGE = "弧边"
FRIT = "彩釉带"
PAIR = "两片"
CORNER_HW = "角上的五金"
EDGE_HW = "边上的五金"

#: 先后就是下拉里的先后
_ORDER = (HOLES, CUTOUTS, QUAD, ARC_EDGE, FRIT, PAIR, CORNER_HW, EDGE_HW)


def _n(v) -> dict:
    return {"v": v, "src": "typed"}


def _at(to: str, v, way: str = "") -> dict:
    return {"to": to, "dist": _n(v), "dir": way}


def _rect(w, h, **more) -> dict:
    return {"kind": "rect", "outline": {"kind": "rect", "width": _n(w), "height": _n(h)}, **more}


def _front(std: dict) -> dict:
    """朝向说明：标准里的第一条（分几行写的用「/」接起来）；没有就不写。"""
    rows = standard.get(std, "notes.orientation") or []
    first = rows[0] if isinstance(rows, list) and rows else ""
    text = "/".join(str(s) for s in first) if isinstance(first, (list, tuple)) else str(first or "")
    return {"v": text}


def _mark(std: dict) -> str:
    """「标」写在哪个角：标准里写了字、指定了角才写。"""
    corner = str(standard.get(std, "notes.mark_corner") or "")
    return corner if str(standard.get(std, "notes.mark_text") or "").strip() else ""


def _ceil(v: float, step: float = 100.0) -> float:
    return float(math.ceil(v / step) * step)


def first_preset(std: dict, where: str) -> tuple[str, hardware.Family, dict] | None:
    """标准里第一个**填全了的**这种预设（`where`：corner 角上的 / edge 边上的）：(名字, 族, 尺寸)。没有回 None。"""
    presets = standard.get(std, "hardware")
    if not isinstance(presets, dict):
        return None
    for name, row in presets.items():
        if not isinstance(row, dict):
            continue
        fam = hardware.FAMILIES.get(str(row.get("family") or ""))
        params = row.get("params")
        if fam is None or fam.where != where or not isinstance(params, dict):
            continue
        if hardware.params_problem(fam, params):
            continue
        return str(name), fam, {k: float(params[k]) for k, _zh in fam.params}
    return None


def _corner_hardware(std: dict) -> dict | None:
    got = first_preset(std, "corner")
    if got is None:
        return None
    name, fam, p = got
    _path, along, across = hardware.corner_path(fam.key, p)
    reach = max([along] + [a for a, _b, _d in hardware.corner_holes(fam.key, p)])
    depth = max([across] + [b for _a, b, _d in hardware.corner_holes(fam.key, p)])
    w = max(800.0, _ceil(reach * 3.0 + 200.0))
    h = max(2000.0, _ceil(depth * 8.0 + 400.0))
    return _rect(w, h, hardware=[{"preset": name, "on": "TL"}, {"preset": name, "on": "BL"}],
                 front=_front(std), mark=_mark(std))


def _edge_hardware(std: dict) -> dict | None:
    got = first_preset(std, "edge")
    if got is None:
        return None
    name, fam, p = got
    _path, along = hardware.edge_path(fam.key, p)
    depth = float(p.get("depth") or 0.0)
    w = max(700.0, _ceil(depth * 8.0 + 200.0))
    h = max(1800.0, _ceil(along * 4.0 + 900.0))
    gap = max(200.0, _ceil(along * 0.5))
    return _rect(w, h, hardware=[{"preset": name, "on": "L", "start": _at("T", gap)},
                                 {"preset": name, "on": "L", "start": _at("B", gap)}],
                 front=_front(std), mark=_mark(std))


def _build(name: str, std: dict) -> dict | None:
    if name == HOLES:
        holes = [{"id": f"h{i}", "dia": _n(30), "at": [_at(a, 100), _at(b, 130)]}
                 for i, (a, b) in enumerate((("L", "B"), ("R", "B"), ("L", "T"), ("R", "T")), 1)]
        return _rect(1000, 1600, holes=holes, front=_front(std), mark=_mark(std))
    if name == CUTOUTS:
        return _rect(900, 1400,
                     cutouts=[{"on": "TR", "w": _n(140), "d": _n(260), "inner_r": _n(30)},
                              {"on": "B", "start": _at("L", 320), "w": _n(180), "d": _n(110), "inner_r": _n(20)}],
                     corners=[{"at": "TL", "r": _n(40)}], front=_front(std))
    if name == QUAD:
        return {"kind": "polygon", "front": _front(std),
                "outline": {"kind": "quad", "sides": [_n(900), _n(1100), _n(880), _n(1300)], "diag": _n(1420)}}
    if name == ARC_EDGE:
        return {"kind": "polygon", "front": _front(std),
                "outline": {"kind": "points", "width": _n(1400), "height": _n(1700),
                            "points": [{"x": _at("L", 0), "y": _at("B", 0)}, {"x": _at("R", 0), "y": _at("B", 0)},
                                       {"x": _at("R", 0), "y": _at("T", 0)}, {"x": _at("L", 0), "y": _at("T", 500)}],
                            "arcs": [{"edge": 3, "radius": _n(3600), "bulge": "out"}]}}
    if name == FRIT:
        if not standard.get(std, "notes.frit"):
            return None
        return _rect(1300, 800, frit={"left": _n(110), "right": _n(110), "top": _n(60), "bottom": _n(30)},
                     front=_front(std))
    if name == PAIR:
        return _rect(1100, 1500, pair={"kind": "ab"},
                     holes=[{"id": "h1", "dia": _n(14), "dia_b": _n(18), "at": [_at("L", 260), _at("B", 100)]},
                            {"id": "h2", "dia": _n(14), "dia_b": _n(18), "at": [_at("R", 260), _at("B", 100)]}],
                     front=_front(std), mark=_mark(std))
    if name == CORNER_HW:
        return _corner_hardware(std)
    if name == EDGE_HW:
        return _edge_hardware(std)
    return None


def names(std: dict | None = None) -> list[str]:
    """这份标准现在出得了的示例图的名字（下拉里的先后）。不给标准 = 照中性基线。"""
    d = standard.merged(std)
    return [name for name in _ORDER if _build(name, d) is not None]


def spec(name: str, std: dict | None) -> SketchSpec | None:
    """这一张示例图的参数（照这份标准现拼）。认不得的名字、这份标准出不了的那一张回 None。"""
    raw = _build(str(name or ""), standard.merged(std))
    return SketchSpec.model_validate(raw) if raw is not None else None
