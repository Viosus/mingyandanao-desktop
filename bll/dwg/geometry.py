"""DXF 几何抽取：把图纸的线条 / 文字按图层摊成纯 Python 结构，给格式页的「读图纠错」画图用。

定位（2026-09-08 用户：「读图纠错根本看不到图，光分了图层，根本不知道 AI 到底有没有纠错」）：
- 读图纠错之前只列图层名，人对着一串「!ZN3-玻璃幕墙-4」猜不出哪层是玻璃。现在把图**画出来**，
  点哪个图层就亮哪个图层，人一眼就能判断该层的含义、以及词典里已有的含义对不对。
- 本模块只产**数据**（折线点列 + 文字位置），不碰 Qt（分层铁律 9：bll 不许 import ui）；
  画到屏幕上是 ui/widgets/dxf_view.py 的事。

口径：
- 坐标取图纸单位原值（mm），y 轴保持 CAD 方向（向上为正），翻转由画图的一侧做。
- 曲线（圆 / 弧 / 椭圆 / 样条 / 带凸度的多段线）经 ezdxf.path 展平成折线，展平公差 FLATTEN_MM。
- 块引用（INSERT）与尺寸标注（DIMENSION）用 ezdxf 的 virtual_entities 展开到世界坐标；
  子实体挂在图层「0」的按 CAD 惯例**继承块引用所在层**，否则块里的线全归到 0 层、点图层不亮。
- 颜色：实体色 256（随层）/ 0（随块）→ 用图层色；1–255 用实体自己的 ACI 色。ACI 转 RGB 走 ezdxf。
  负色号 / 冻结 = 图层在原图里关着，`off=True`，画图默认不显示（与 survey 的「负色号」口径一致）。
- 大图保护：总点数超过 MAX_POINTS 就停，`truncated=True` 并在 note 里如实说「画了前多少」，不静默。
- 读不了的文件不抛栈：note 写中文原因，layers 为空（铁律 6）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

#: 曲线展平公差（图纸单位，玻璃图惯例 mm）
FLATTEN_MM = 0.5
#: 总点数上限：真实幕墙图几万实体、十几万点，1e6 以内 QGraphicsView 还画得动
MAX_POINTS = 800_000
#: 块引用嵌套展开深度上限
_MAX_DEPTH = 4
#: 只取几何、不展开的实体类型（区域填充等画出来只会糊成一片）
_SKIP_TYPES = frozenset({"HATCH", "IMAGE", "WIPEOUT", "POINT", "VIEWPORT", "ACAD_TABLE"})
_PATH_TYPES = frozenset({"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE",
                         "SPLINE", "SOLID", "TRACE", "3DFACE", "HELIX"})
_TEXT_TYPES = frozenset({"TEXT", "MTEXT", "ATTRIB", "ATTDEF"})


@dataclass
class LayerGeom:
    """一个图层里画得出来的东西。"""

    name: str
    aci: int = 7                            # 图层 ACI 色号（负数 = 关闭）
    rgb: tuple[int, int, int] = (255, 255, 255)
    off: bool = False                       # 原图里关闭 / 冻结
    polylines: list[tuple[tuple[int, int, int], list[tuple[float, float]]]] = field(default_factory=list)
    texts: list[tuple[float, float, float, str]] = field(default_factory=list)   # x, y, 字高, 内容
    entity_count: int = 0                   # 顶层实体数（与 survey 的 count 同口径）

    @property
    def points(self) -> int:
        return sum(len(pts) for _rgb, pts in self.polylines)


@dataclass
class DrawingGeometry:
    source_file: str = ""
    layers: dict[str, LayerGeom] = field(default_factory=dict)
    bbox: tuple[float, float, float, float] | None = None      # minx, miny, maxx, maxy
    truncated: bool = False
    note: str = ""

    @property
    def points(self) -> int:
        return sum(g.points for g in self.layers.values())

    @property
    def ok(self) -> bool:
        return bool(self.layers)


def extract_geometry(path: str | Path, *, max_points: int = MAX_POINTS,
                     flatten: float = FLATTEN_MM) -> DrawingGeometry:
    """读一张 DXF，把每层的折线与文字摊出来。DWG 请先经 CAD 通道转 DXF。"""
    p = Path(str(path))
    out = DrawingGeometry(source_file=str(p))
    if not p.is_file():
        out.note = f"找不到文件：{p}"
        return out
    if p.suffix.lower() != ".dxf":
        out.note = f"{p.suffix} 画不了——DWG 请先转成 DXF（设置页的 CAD 通道），再来读。"
        return out
    try:
        import ezdxf
        from ezdxf import colors as ezcolors

        doc = ezdxf.readfile(str(p))
    except Exception:  # noqa: BLE001 - 坏文件如实说
        log.exception("ezdxf 打开失败：%s", p)
        out.note = "这个文件读不出来，可能不是有效的 DXF。"
        return out

    def layer_geom(name: str) -> LayerGeom:
        g = out.layers.get(name)
        if g is None:
            aci, off = 7, False
            try:
                layer = doc.layers.get(name)
                aci = int(layer.dxf.color if layer.dxf.hasattr("color") else 7) or 7
                off = aci < 0 or bool(layer.is_off()) or bool(layer.is_frozen())
            except Exception:  # noqa: BLE001 - 实体挂在不存在的层上：按默认色处理
                pass
            g = LayerGeom(name=name, aci=aci, rgb=_rgb(ezcolors, abs(aci)), off=off)
            out.layers[name] = g
        return g

    # 图层表里的层先全部建出来（空层也列：survey 也是这么列的，两边对得上）
    for layer in doc.layers:
        layer_geom(str(layer.dxf.name))

    budget = {"points": 0, "stop": False}
    bounds = [None]

    def take(pts: list[tuple[float, float]], rgb, g: LayerGeom) -> None:
        if len(pts) < 2:
            return
        if budget["points"] + len(pts) > max_points:
            budget["stop"] = True
            return
        budget["points"] += len(pts)
        g.polylines.append((rgb, pts))
        for x, y in pts:
            b = bounds[0]
            bounds[0] = (x, y, x, y) if b is None else (min(b[0], x), min(b[1], y),
                                                        max(b[2], x), max(b[3], y))

    def color_of(entity, g: LayerGeom):
        try:
            aci = int(entity.dxf.color) if entity.dxf.hasattr("color") else 256
        except Exception:  # noqa: BLE001
            aci = 256
        if 0 < aci < 256:
            return _rgb(ezcolors, aci)
        return g.rgb

    def walk(entity, depth: int, inherited_layer: str | None) -> None:
        if budget["stop"]:
            return
        kind = entity.dxftype()
        if kind in _SKIP_TYPES:
            return
        try:
            layer = str(entity.dxf.layer) if entity.dxf.hasattr("layer") else "0"
        except Exception:  # noqa: BLE001
            layer = "0"
        if inherited_layer is not None and layer == "0":
            layer = inherited_layer          # 块里挂 0 层的线随块引用所在层
        g = layer_geom(layer)
        if kind in _TEXT_TYPES:
            t = _text_of(entity)
            if t is not None:
                g.texts.append(t)
            return
        if kind in ("INSERT", "DIMENSION", "LEADER", "MLEADER", "MLINE") and depth < _MAX_DEPTH:
            try:
                subs = list(entity.virtual_entities())
            except Exception:  # noqa: BLE001 - 个别块展不开：跳过它，别让整张图画不出来
                log.debug("virtual_entities 失败：%s", kind, exc_info=True)
                return
            for sub in subs:
                walk(sub, depth + 1, layer)
            return
        if kind in _PATH_TYPES:
            rgb = color_of(entity, g)
            for pts in _flatten(entity, flatten):
                take(pts, rgb, g)

    for entity in doc.modelspace():
        try:
            layer = str(entity.dxf.layer) if entity.dxf.hasattr("layer") else "0"
        except Exception:  # noqa: BLE001
            layer = "0"
        layer_geom(layer).entity_count += 1
        walk(entity, 0, None)
        if budget["stop"]:
            break

    out.bbox = bounds[0]
    out.truncated = budget["stop"]
    n_layers = sum(1 for g in out.layers.values() if g.polylines or g.texts)
    out.note = f"画出 {n_layers} 个图层、{budget['points']} 个点。"
    if out.truncated:
        out.note += f" 这张图太大，只画了前 {max_points} 个点，后面的没画（图层名单仍是全的）。"
    return out


def _rgb(ezcolors, aci: int) -> tuple[int, int, int]:
    try:
        r, g, b = ezcolors.aci2rgb(int(aci))
        return int(r), int(g), int(b)
    except Exception:  # noqa: BLE001 - 越界色号
        return (255, 255, 255)


def _flatten(entity, distance: float) -> list[list[tuple[float, float]]]:
    """实体 → 若干折线（点列）。展不平的实体返回空列表，不抛。"""
    kind = entity.dxftype()
    try:
        if kind == "LINE":
            s, e = entity.dxf.start, entity.dxf.end
            return [[(float(s.x), float(s.y)), (float(e.x), float(e.y))]]
        if kind in ("SOLID", "TRACE", "3DFACE"):
            pts = [entity.dxf.get(k) for k in ("vtx0", "vtx1", "vtx2", "vtx3")]
            pts = [(float(v.x), float(v.y)) for v in pts if v is not None]
            if len(pts) >= 3:
                return [[*pts, pts[0]]]
            return []
        from ezdxf import path as ezpath

        pth = ezpath.make_path(entity)
        pts = [(float(v.x), float(v.y)) for v in pth.flattening(distance)]
        return [pts] if len(pts) >= 2 else []
    except Exception:  # noqa: BLE001 - 单个实体坏了不影响整张图
        log.debug("展平失败：%s", kind, exc_info=True)
        return []


def _text_of(entity) -> tuple[float, float, float, str] | None:
    kind = entity.dxftype()
    try:
        if kind == "MTEXT":
            text = str(entity.plain_text() or "").strip()
            pos = entity.dxf.insert
            height = float(entity.dxf.char_height or 0) or 2.5
        else:
            text = str(entity.dxf.text if entity.dxf.hasattr("text") else "").strip()
            pos = entity.dxf.insert
            height = float(entity.dxf.height or 0) or 2.5
    except Exception:  # noqa: BLE001
        return None
    if not text or pos is None:
        return None
    return float(pos.x), float(pos.y), height, text
