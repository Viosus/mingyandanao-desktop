"""读图共用的一把几何小工具：WCS 坐标、多边形、正放矩形（2026-09-21）。

`sheets.py`（切小图）与 `pieces.py`（读玻璃）各要一份同样的判据——OCS 反向纠正、
闭合多段线取点、点在不在多边形里、是不是正放矩形。**两处各写一份的下场是修了一处、
另一处还错着**（`pdf_scale.is_scale_pair` 那条教训），所以收在这里，谁用谁 import。

2026-10-04（卡顿与瘦身第五波 W21）又收进来三样，原先都是几个模块逐字各一份：
- `tags_of`：块引用的属性 → {tag: 文字}（`pieces` 与 `sheets` 各一份）；
- `new_doc`：按 dwg.yaml 写的版本号新建一份 DXF（`pdf_vector` 与 `sketch_vector` 各一份——
  后者在第五波合并那一笔跟着收过来）；
- `dwg_params`：「代码缺省 ← dwg.yaml 的某一段 ← 调用方 overrides」那一套读法（`pdf_classify` /
  `pdf_scale` / `pdf_vector` / `pieces` / `sheets` 五份，合并那一笔再加 `sketch_vector` 一份）。
  **布尔改成严格认**：原先一律 `type(缺省)(值)`（`sketch_vector` 是 `bool(值)`），于是 YAML 里写成带引号的
  `"false"` 会被读成 True（`bool("false")`）；现在只认 true / false / 1 / 0 / yes / no / on / off，认不出的跳过、照缺省。
各模块的 `load_params` 名字照旧留着（用例会 monkeypatch 它），只是转调这里。

零 Qt、不读库、不写文件（`dwg_params` 读一份配置，`new_doc` 只在内存里建文档）。
"""

from __future__ import annotations

import math

#: 端点吸附精度（图纸单位）。人画的时候回到起点，坐标常差 1e-9
SNAP = 1e-3

#: `_coerce` 认不出时的记号（区别于合法的 None / False / 0）
_BAD = object()
_TRUE_WORDS = frozenset({"true", "1", "yes", "on"})
_FALSE_WORDS = frozenset({"false", "0", "no", "off"})


def dwg_params(section: str, defaults: dict, overrides: dict | None = None, *,
               legacy: dict | None = None) -> dict:
    """缺省 ← `config/dwg.yaml` 的 `section` 段 ← 调用方 overrides（铁律 4：现读现用）。

    - 只认缺省里有的键（多写的键不理）；**代码层缺省就是兜底**——装过老版本的机器上 dwg.yaml
      没有新加的那一段（升级机器读不到新增配置段那个坑），照缺省跑；
    - 列表：给的是列表才换，逐项转成字符串；字符串：`str(值)`；布尔：严格认（见文件头）；
      数：`type(缺省)(值)`，转不了跳过；
    - 配置读不了（文件坏了）一律照缺省，不让一格配置拖垮功能。
    - `legacy` = {键: [以前随包发过的那几个值]}：dwg.yaml 里那一格**正好等于**以前的缺省，当没写过、照现在的缺省
      （2026-11-28：装机那天由模板铺出来的 dwg.yaml 之后原样保留，改了缺省值的那几格在升级上来的机器上一直是老值；
      同 `bll.config.is_legacy_eye_offset` 那种口径）。人改过的值照用。只管 dwg.yaml 那一层，调用方 overrides 照用。
    """
    params = {k: (list(v) if isinstance(v, list) else v) for k, v in defaults.items()}
    try:
        from bll.config import load_dwg_config

        cfg = (load_dwg_config() or {}).get(section)
    except Exception:                        # noqa: BLE001 - 配置读不了就用缺省
        cfg = None
    old = legacy or {}
    for layer, src in enumerate(((cfg if isinstance(cfg, dict) else {}), (overrides or {}))):
        for key, value in (src or {}).items():
            if key not in defaults:
                continue
            got = _coerce(value, defaults[key])
            if got is _BAD:
                continue
            if layer == 0 and key in old and any(got == _coerce(v, defaults[key]) for v in old[key]):
                continue
            params[key] = got
    return params


def _coerce(value, like):
    """把配置里的一格转成缺省那一格的类型；转不了返回 `_BAD`（调用方照缺省）。"""
    if isinstance(like, list):
        return [str(v) for v in value] if isinstance(value, (list, tuple)) else _BAD
    if isinstance(like, bool):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE_WORDS:
            return True
        if text in _FALSE_WORDS:
            return False
        return _BAD
    if isinstance(like, str):
        return str(value)
    try:
        return type(like)(value)
    except (TypeError, ValueError):
        return _BAD


def tags_of(insert) -> dict[str, str]:
    """块引用的属性 → {tag: 文字}（去掉 MTEXT 格式码、两头空白）；tag 是空的不收。"""
    from bll.dwg.dxf_reader import strip_text_codes   # 局部 import：geom 不该带上读图那一整串依赖

    out: dict[str, str] = {}
    for a in insert.attribs:
        tag = str(a.dxf.tag or "").strip()
        if tag:
            out[tag] = strip_text_codes(str(a.dxf.text or "")).strip()
    return out


def tag_key(tag) -> str:
    """属性 tag 拿来**比**的样子：去掉所有空白、全角冒号当半角、去掉末尾的冒号（2026-11-28）。

    图签块的 tag 有的绘图室写成「图号:」「图 名」——比的时候按「图号」「图名」认；
    界面上照旧摆 tag 原文（`tags_of` 一个字不改）。2026-11-28 那份「高铁沿线地块折线玻璃加工图」
    10 张图框的 tag 全写着「图号:」，原先逐字比，一张都没认成图框、图纸清单是空的。
    """
    s = "".join(str(tag or "").split()).replace("：", ":")
    return s.rstrip(":")


def tag_core(tag) -> str:
    """tag 去掉前缀之后的那一截：「ZN图框-图号」→「图号」（2026-11-28 外协奥特那份：ZNA2 图框块的 tag 全带「ZN图框-」）。
    先过 `tag_key`，再取最后一个分隔符（- _ . | /）后面那一截；没有分隔符就是 `tag_key` 本身。只拿来**比**。"""
    k = tag_key(tag)
    for sep in "-_.|/":
        k = k.rsplit(sep, 1)[-1] if sep in k and k.rsplit(sep, 1)[-1] else k
    return k


def dropped_tch(doc) -> int:
    """转换时根本没进 DXF 的天正实体有几个（2026-10-22，LibreDWG 读图通道）。

    读图那几处靠数 `ACAD_PROXY_ENTITY` / `TCH_*` 来说「图里有 N 个天正对象读不出来」——ODA 把天正实体写成
    代理实体，数得到；**LibreDWG 不输出它们**，照老办法数是 0，那句如实交代就悄悄没了。它们的数还在 DXF 的
    类表里（`TCH_DIMENSION2` 这类实体类的 instance_count，实测 220 个对 ODA 的 220 个代理实体）。
    所以：类表里 `TCH_*` 实体类有实例、而整份文档里**一个代理实体都没有**时，回类表上的数；
    ODA 的结果（有代理实体）回 0，读图那几处照老办法数，两边不会加重。类表读不了回 0。
    这个数含块定义里的（ODA 那边只数图面上的），所以两条通道报的数可能不一样，都是图上真有的。
    """
    try:
        total = 0
        for c in doc.classes:
            d = c.dxf
            name = str(d.get("name", "") or "").upper()
            if name.startswith("TCH_") and d.get("is_an_entity", 0):
                total += max(0, int(d.get("instance_count", 0) or 0))
        if total <= 0:
            return 0
        for e in doc.entitydb.values():
            t = e.dxftype()
            if t.startswith("ACAD_PROXY") or t.startswith("TCH_"):
                return 0
        return total
    except Exception:  # noqa: BLE001 - 类表 / 实体库读不了就按没有算，不拖垮读图
        return 0


def new_doc(version: str, *, setup: bool = True):
    """按版本号新建一份 DXF 文档（ezdxf，缺省 `setup=True`）。

    config/dwg.yaml 的 dxf_version 用的是 ODA 的写法（ACAD2018，给 CAD 通道转 DWG 用），
    ezdxf.new 只认 R2018 / AC1032——直接传会 DXFVersionError（2026-09-08 测试踩到）。
    这里把 ACADxxxx 换成 Rxxxx；ezdxf 仍不认就回落 R2010（raster_underlay 已验证能开）。

    `setup=False`（2026-12-02，手画图转绘）：不带 ezdxf 自带的那一套线型、文字样式、标注样式——
    照公司的绘图标准画图时这些都自己建；自带的 `EZDXF` 标注样式是按米设的（`dimlfac=100`），混进来标出来的数放大一百倍。
    **不论哪一种，新文档的 `$INSUNITS` 都是 6（米）**，毫米图要调用方自己写成 4。
    """
    import ezdxf
    from ezdxf.lldxf.const import DXFVersionError

    v = str(version or "").strip().upper()
    if v.startswith("ACAD"):
        v = "R" + v[4:]
    try:
        return ezdxf.new(v, setup=setup)
    except (DXFVersionError, ValueError):
        return ezdxf.new("R2010", setup=setup)


def flip(entity) -> bool:
    """这个实体的坐标是不是 OCS 反向的（extrusion 的 Z 为负）。"""
    try:
        return float(entity.dxf.extrusion[2]) < 0
    except Exception:                        # noqa: BLE001 - 取不到就按正向算
        return False


def xy(entity, point) -> tuple[float, float]:
    """实体上的一个点 → WCS 的 (x, y)。反向挤出时 x 取负。"""
    try:
        x, y = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError):
        return 0.0, 0.0
    return (-x, y) if flip(entity) else (x, y)


def anchor(entity) -> tuple[float, float] | None:
    """文字的锚点：有对齐点就用对齐点（居中 / 右对齐时 insert 是空的 0,0）。"""
    for name in ("align_point", "insert"):
        try:
            pt = entity.dxf.get(name)
        except Exception:                    # noqa: BLE001 - 该类型没这属性
            continue
        if pt is None:
            continue
        x, y = xy(entity, pt)
        if name == "align_point" and x == 0.0 and y == 0.0:
            continue
        return x, y
    return None


def point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def bbox(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def is_axis_rect(pts: list[tuple[float, float]], tol: float = 1e-3) -> bool:
    """四个不重复顶点、每条边都水平或竖直。"""
    uniq: list[tuple[float, float]] = []
    for p in pts:
        if not uniq or math.hypot(p[0] - uniq[-1][0], p[1] - uniq[-1][1]) > tol:
            uniq.append(p)
    if len(uniq) > 1 and math.hypot(uniq[0][0] - uniq[-1][0], uniq[0][1] - uniq[-1][1]) <= tol:
        uniq.pop()
    if len(uniq) != 4:
        return False
    for i in range(4):
        a, b = uniq[i], uniq[(i + 1) % 4]
        if abs(a[0] - b[0]) > tol and abs(a[1] - b[1]) > tol:
            return False
    return True


def poly_points(entity) -> list[tuple[float, float]] | None:
    """闭合的 LWPOLYLINE / POLYLINE → 顶点表（WCS）；不闭合、点太少返回 None。

    「首尾同一点」也算闭合——人画的时候回到起点没按 C，形状是闭合的、标志位没有。
    """
    t = entity.dxftype()
    pts: list[tuple[float, float]] = []
    try:
        if t == "LWPOLYLINE":
            pts = [xy(entity, (q[0], q[1])) for q in entity.get_points()]
            closed = bool(entity.closed)
        elif t == "POLYLINE":
            if not entity.is_2d_polyline:
                return None
            pts = [xy(entity, (v.dxf.location.x, v.dxf.location.y)) for v in entity.vertices]
            closed = bool(entity.is_closed)
        else:
            return None
    except Exception:                        # noqa: BLE001 - 畸形多段线跳过
        return None
    if len(pts) < 3:
        return None
    if not closed:
        if len(pts) >= 4 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= SNAP:
            pts = pts[:-1]
        else:
            return None
    return pts if len(pts) >= 3 else None
