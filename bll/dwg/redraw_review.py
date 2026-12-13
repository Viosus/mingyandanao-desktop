"""「手画图转绘」确认窗的判据：参数表摆哪几行、改一格怎么落、能不能出图（2026-12-02）。

窗（`ui/widgets/redraw_dialog.py`）一件业务都不做，只摆这里交的行、把人的改动交回来。零 Qt、不读库。

口径
----
- **一行一个数或一样选择**：`rows(spec, std)` 照参数（`schemas.sketch.SketchSpec`）现摆——外形、每个孔、每个开口、
  每个圆角 / 切角、每个五金开口、彩釉带、两片、图上的字。组头那一行能删（外形与图上的字除外）。
- **缺值就是「未提供」**（铁律 3）：数那一格空着 = 未提供，引擎不画、问题那一句点名缺哪一个，绝不拿 0 顶。
- **图上读来的数一律待核**（`Num.review`）：人改过那一格、或勾了那一行（一行，或整组）才清掉；还有待核的不出图。
- 人填的数来历记「人填的」；选了标准里的五金预设，尺寸在标准里，不在这张表上。
- 「定位」那几行名字就是基准（「离左边」「离孔 1 往右」），能换。
- 能不能出图只有一处判：`status`——没有待核的、引擎解得出（`draw.build`）才行；解不出的那一句就是原因。
- 客户 CAD 上那一片里没读进来的线（`spec.unread`，2026-12-13）一样一行、恒待核：编号同左边原图上描红的那个，
  人勾过才出图（「没读进来的线用户要知道是哪一条」）；勾组头一下清一整组。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel

from bll.dwg.draw import hardware as hw
from bll.dwg.draw.resolve import CORNER_ZH, EDGE_ZH
from bll.numfmt import fmt_num, parse_num
from schemas.sketch import (SRC_ZH, Bend, Corner, Cutout, EdgeArc, Frit, Hardware, Hole, Lite, Num, Outline, Pair, Ref,
                            SketchSpec, Txt, Vertex)

NOT_GIVEN = "未提供"
REVIEW = "待核"
#: 客户 CAD 上那一片里没读进来的东西那一组（2026-12-13）
UNREAD_GROUP = "没读进来的线"
COLUMNS = ("名字", "值", "来历", "状态")

#: 图型（确认窗最上面那一格）：键 → 名字
SHAPES = {"rect": "矩形", "quad": "四边形（四条边长加对角线）", "points": "多边形（逐个顶点）",
          "arc": "圆弧玻璃（直加弯）"}
SIDES = {"inner": "室内那一片", "outer": "室外那一片", "": "中间的一片"}
CAVITY = {"": "贴着（夹胶）", "1": "隔着中空层"}
CURVED = {"": "平的", "1": "弯的"}
BULGE = {"out": "往外鼓", "in": "往里凹"}
HOLE_SHAPES = {"round": "圆孔", "rect": "方孔", "countersunk": "沉头孔"}
CUT_SHAPES = {"rect": "方口", "arc": "弧形口"}
DRAW_AS = {"": "照标准", "finished": "成品外形", "waterjet": "切割外形加水切线"}
CORNER_KINDS = {"fillet": "圆角", "chamfer": "切角"}
PAIR_KINDS = {"ab": "两片并排各画一张", "big_small": "大小片"}
PANES = {"": "每一片", "A": "只在第一片", "B": "只在第二片"}
ALONG = {"": "沿水平那条边", "v": "沿竖直那条边"}
MARKS = {"": "不写", "BL": "左下", "BR": "右下", "TL": "左上", "TR": "右上"}
DIR_ZH = {"right": "往右", "left": "往左", "up": "往上", "down": "往下"}
#: 能加的东西：键 → 键上的名字
ADDABLE = {"holes": "加孔", "cutouts": "加开口", "corners": "加圆角", "hardware": "加五金开口", "frit": "加彩釉带",
           "pair": "加第二片", "points": "加顶点", "arcs": "加弧边", "lites": "加分面示意"}

_SEG_RE = re.compile(r"([a-z_][a-z_0-9]*)(?:\[(\d+)\])?")


@dataclass
class Row:
    """表上的一行。`kind`：group 组头 / num 数 / text 一句字 / choice 一样选择 / ref 定位（名字是基准、值是距离）。"""

    path: str
    label: str
    kind: str = "num"
    value: str = ""
    src: str = ""
    review: bool = False
    choices: list[tuple[str, str]] = field(default_factory=list)
    chosen: str = ""                 # choice / ref：现在选的那个键
    label_path: str = ""             # ref：换基准时改的那一格
    group: str = ""                  # 属于哪一组（组头自己的 path）
    removable: bool = False
    other: str = ""                  # 读了两遍、两遍不一样时另一遍读作的数（只在还待核时摆）


# ---------------------------------------------------------------- 按路径取与放

def _walk(spec, path: str):
    """走到路径的倒数第二层，交回 (对象, 最后一段的名字, 下标或 None)。"""
    obj = spec
    parts = [p for p in path.split(".") if p]
    for k, part in enumerate(parts):
        m = _SEG_RE.fullmatch(part)
        if m is None:
            raise KeyError(path)
        name, idx = m.group(1), m.group(2)
        if k == len(parts) - 1:
            return obj, name, (int(idx) if idx is not None else None)
        obj = obj[name] if isinstance(obj, dict) else getattr(obj, name)
        if idx is not None:
            obj = obj[int(idx)]
    raise KeyError(path)


def get(spec, path: str):
    obj, name, idx = _walk(spec, path)
    val = obj[name] if isinstance(obj, dict) else getattr(obj, name)
    return val[idx] if idx is not None else val


def _put(spec, path: str, value) -> None:
    obj, name, idx = _walk(spec, path)
    if idx is not None:
        (obj[name] if isinstance(obj, dict) else getattr(obj, name))[idx] = value
    elif isinstance(obj, dict):
        obj[name] = value
    else:
        setattr(obj, name, value)


# ---------------------------------------------------------------- 摆行

def _num_row(path: str, label: str, num: Num, group: str) -> Row:
    return Row(path, label, "num", fmt_num(num.v) if num.v is not None else "", SRC_ZH.get(num.src, ""),
               bool(num.review), group=group, other=str(num.other or "") if num.review else "")


def state_text(row: Row) -> str:
    """状态那一格写什么：待核的写「待核」，另一遍读得不一样的接上那个数；核过的空着。"""
    if not row.review:
        return ""
    return f"{REVIEW}（另一遍读作 {row.other}）" if row.other else REVIEW


def _txt_row(path: str, label: str, txt: Txt, group: str) -> Row:
    return Row(path, label, "text", txt.v, SRC_ZH.get(txt.src, ""), bool(txt.review), group=group)


def _choice(path: str, label: str, chosen: str, table: dict, group: str) -> Row:
    choices = list(table.items())
    if chosen not in table:
        choices.append((chosen, chosen))
    return Row(path, label, "choice", dict(choices).get(chosen, chosen), choices=choices, chosen=chosen, group=group)


def shape_of(spec: SketchSpec) -> str:
    if spec.kind == "arc_straight":
        return "arc"
    if spec.outline.kind in ("quad", "points"):
        return spec.outline.kind
    return "rect"


def _rect_like(spec: SketchSpec) -> bool:
    """边、角照矩形那一套叫的图型：矩形，与圆弧玻璃（它的立面是展开的矩形，引擎也照矩形的边角认）。"""
    return shape_of(spec) in ("rect", "arc")


def _edges(spec: SketchSpec) -> dict:
    """能当基准 / 能开口的边：矩形四条；异形是外接框的四条边加每一条边。"""
    out = dict(EDGE_ZH)
    if not _rect_like(spec):
        n = 4 if spec.outline.kind == "quad" else len(spec.outline.points)
        out.update({f"E{i}": f"第 {i} 条边" for i in range(1, n + 1)})
    return out


def _corners(spec: SketchSpec) -> dict:
    if _rect_like(spec):
        return dict(CORNER_ZH)
    n = 4 if spec.outline.kind == "quad" else len(spec.outline.points)
    return {f"V{i}": f"第 {i} 个顶点" for i in range(1, n + 1)}


def _own_edges(spec: SketchSpec) -> dict:
    """玻璃自己的边（开口、五金开在这上面）：矩形 `B/R/T/L`，异形 `E1…`（第 i 条边从第 i 个顶点起）。"""
    if _rect_like(spec):
        return dict(EDGE_ZH)
    n = 4 if spec.outline.kind == "quad" else len(spec.outline.points)
    return {f"E{i}": f"第 {i} 条边" for i in range(1, n + 1)}


def _is_corner(spec: SketchSpec, on: str) -> bool:
    return on in _corners(spec)


def _ends(spec: SketchSpec, on: str) -> dict:
    """边上的开口从哪一头量起。"""
    if _rect_like(spec):
        if on in ("B", "T"):
            return {"L": "离左端", "R": "离右端"}
        return {"B": "离下端", "T": "离上端"}
    return {"START": "离起点一端", "END": "离终点一端"}


def _ref_choices(spec: SketchSpec, hole_index: int) -> dict:
    out = {k: f"离{v}" for k, v in _edges(spec).items()}
    for j, other in enumerate(spec.holes):
        if j >= hole_index:
            break
        hid = other.id or f"h{j + 1}"
        for d, zh in DIR_ZH.items():
            out[f"hole:{hid}|{d}"] = f"离孔 {j + 1} {zh}"
    return out


def _ref_key(ref: Ref) -> str:
    return f"{ref.to}|{ref.dir}" if str(ref.to).lower().startswith("hole:") else str(ref.to or "")


def _ref_row(path: str, ref: Ref, table: dict, group: str) -> Row:
    key = _ref_key(ref)
    choices = list(table.items())
    if key not in table:
        choices.append((key, f"离{key}" if key else "基准未提供"))
    r = _num_row(f"{path}.dist", dict(choices)[key], ref.dist, group)
    r.kind, r.choices, r.chosen, r.label_path = "ref", choices, key, path
    return r


def rows(spec: SketchSpec, std: dict | None) -> list[Row]:
    """整张参数表。"""
    out: list[Row] = []
    shape = shape_of(spec)
    two = spec.pair is not None and spec.pair.kind == "ab"

    out.append(Row("outline", "外形", "group"))
    out.append(_choice("shape", "图型", shape, SHAPES, "outline"))
    o = spec.outline
    if shape == "rect":
        out += [_num_row("outline.width", "宽", o.width, "outline"), _num_row("outline.height", "高", o.height, "outline")]
    elif shape == "arc":
        # 圆弧玻璃：半径、弧长、角度、弦长、拱高给任意两样，其余程序算；多给的拿来核对
        b = spec.bend if spec.bend is not None else Bend()
        out.append(_num_row("outline.height", "高", o.height, "outline"))
        for key, zh in (("radius", "半径"), ("arc_len", "弧长"), ("angle", "角度"), ("chord", "弦长"), ("rise", "拱高"),
                        ("straight_a", "直段一"), ("straight_b", "直段二"), ("thickness", "厚度")):
            out.append(_num_row(f"bend.{key}", zh, getattr(b, key), "outline"))
    elif shape == "quad":
        for i, zh in enumerate(("下边长", "右边长", "上边长", "左边长")):
            out.append(_num_row(f"outline.sides[{i}]", zh, o.sides[i], "outline"))
        out += [_num_row("outline.diag", "对角线（左下到右上）", o.diag, "outline"),
                _num_row("outline.diag2", "对角线（右下到左上）", o.diag2, "outline")]
    else:
        out += [_num_row("outline.width", "外接框宽", o.width, "outline"),
                _num_row("outline.height", "外接框高", o.height, "outline")]
        for i, v in enumerate(o.points):
            g = f"outline.points[{i}]"
            out.append(Row(g, f"顶点 {i + 1}", "group", removable=len(o.points) > 3))
            out.append(_ref_row(f"{g}.x", v.x, {"L": "离左边", "R": "离右边"}, g))
            out.append(_ref_row(f"{g}.y", v.y, {"B": "离下边", "T": "离上边"}, g))

    if shape in ("quad", "points"):
        which = {str(k): v for k, v in zip(range(1, len(_own_edges(spec)) + 1), _own_edges(spec).values())}
        for i, a in enumerate(o.arcs):
            g = f"outline.arcs[{i}]"
            out.append(Row(g, f"弧边 {i + 1}", "group", removable=True))
            out.append(_choice(f"{g}.edge", "哪一条边", str(int(a.edge or 0)), which, g))
            out.append(_num_row(f"{g}.radius", "半径", a.radius, g))
            out.append(_choice(f"{g}.bulge", "往哪边弯", a.bulge or "out", BULGE, g))
            out.append(_num_row(f"{g}.arc_len", "弧长（图上另写了的，拿来核对）", a.arc_len, g))

    for i, h in enumerate(spec.holes):
        g = f"holes[{i}]"
        out.append(Row(g, f"孔 {i + 1}", "group", removable=True))
        out.append(_choice(f"{g}.shape", "形状", h.shape or "round", HOLE_SHAPES, g))
        if h.shape == "rect":
            out += [_num_row(f"{g}.w", "宽", h.w, g), _num_row(f"{g}.h", "高", h.h, g)]
        else:
            out.append(_num_row(f"{g}.dia", "孔径", h.dia, g))
            if h.shape == "countersunk":
                out.append(_num_row(f"{g}.dia_big", "大口直径", h.dia_big, g))
            if two:
                out.append(_num_row(f"{g}.dia_b", "第二片的孔径", h.dia_b, g))
        table = _ref_choices(spec, i)
        for k in range(len(h.at)):
            out.append(_ref_row(f"{g}.at[{k}]", h.at[k], table, g))
        if two:
            out.append(_choice(f"{g}.panes", "哪一片", h.panes, PANES, g))

    for i, c in enumerate(spec.cutouts):
        g = f"cutouts[{i}]"
        corner = _is_corner(spec, c.on)
        out.append(Row(g, f"开口 {i + 1}", "group", removable=True))
        where = {**_own_edges(spec), **_corners(spec)}
        out.append(_choice(f"{g}.on", "开在", c.on, where, g))
        if c.shape == "vertex":
            # 顶点缺口（从客户 CAD 上读的阴角，2026-12-12）：口的样子就是那两条边，没有宽深可填
            out.append(_choice(f"{g}.draw_as", "画法", c.draw_as, DRAW_AS, g))
            continue
        if not corner:
            out.append(_choice(f"{g}.shape", "形状", c.shape or "rect", CUT_SHAPES, g))
            if c.start is not None:
                out.append(_ref_row(f"{g}.start", c.start, _ends(spec, c.on), g))
        out.append(_num_row(f"{g}.w", "沿水平边的宽" if corner else ("弦长" if c.shape == "arc" else "宽"), c.w, g))
        out.append(_num_row(f"{g}.d", "沿竖直边的深" if corner else "深", c.d, g))
        if c.shape != "arc":
            out.append(_num_row(f"{g}.inner_r", "阴角的圆角半径", c.inner_r, g))
        out.append(_choice(f"{g}.draw_as", "画法", c.draw_as, DRAW_AS, g))
        if two:
            out.append(_choice(f"{g}.panes", "哪一片", c.panes, PANES, g))

    for i, c in enumerate(spec.corners):
        g = f"corners[{i}]"
        out.append(Row(g, f"{CORNER_KINDS.get(c.kind, '圆角')} {i + 1}", "group", removable=True))
        out.append(_choice(f"{g}.at", "哪个角", c.at, _corners(spec), g))
        out.append(_choice(f"{g}.kind", "种类", c.kind or "fillet", CORNER_KINDS, g))
        if c.kind == "chamfer":
            out += [_num_row(f"{g}.a", "沿水平边切", c.a, g), _num_row(f"{g}.b", "沿竖直边切", c.b, g)]
        else:
            out.append(_num_row(f"{g}.r", "半径", c.r, g))
        if two:
            out.append(_choice(f"{g}.panes", "哪一片", c.panes, PANES, g))

    presets = {str(k): str(k) for k in ((std or {}).get("hardware") or {})}
    for i, h in enumerate(spec.hardware):
        g = f"hardware[{i}]"
        out.append(Row(g, f"五金开口 {i + 1}", "group", removable=True))
        out.append(_choice(f"{g}.preset", "预设", h.preset, presets, g))
        fam = hw.FAMILIES.get(str((((std or {}).get("hardware") or {}).get(h.preset) or {}).get("family") or ""))
        at_corner = fam is not None and fam.where == "corner"
        out.append(_choice(f"{g}.on", "开在", h.on, _corners(spec) if at_corner else _own_edges(spec), g))
        if at_corner:
            out.append(_choice(f"{g}.along", "方向", h.along, ALONG, g))
        elif h.start is not None:
            out.append(_ref_row(f"{g}.start", h.start, _ends(spec, h.on), g))
        if two:
            out.append(_choice(f"{g}.panes", "哪一片", h.panes, PANES, g))

    if spec.frit is not None:
        out.append(Row("frit", "彩釉带", "group", removable=True))
        for key, zh in (("left", "左边宽"), ("right", "右边宽"), ("top", "上边宽"), ("bottom", "下边宽")):
            out.append(_num_row(f"frit.{key}", zh, getattr(spec.frit, key), "frit"))

    if spec.pair is not None:
        out.append(Row("pair", "第二片", "group", removable=True))
        out.append(_choice("pair.kind", "怎么画", spec.pair.kind, PAIR_KINDS, "pair"))
        if spec.pair.kind == "ab":
            out += [_txt_row("pair.label_a", "第一片的标签", spec.pair.label_a, "pair"),
                    _txt_row("pair.label_b", "第二片的标签", spec.pair.label_b, "pair")]
        else:
            for key, zh in (("step_left", "左边缩进"), ("step_right", "右边缩进"), ("step_top", "上边缩进"),
                            ("step_bottom", "下边缩进")):
                out.append(_num_row(f"pair.{key}", zh, getattr(spec.pair, key), "pair"))

    if spec.lites:
        out.append(Row("section", "分面示意", "group"))
        if shape != "arc":
            out.append(_choice("curved", "画成", "1" if spec.bend is not None else "", CURVED, "section"))
        out.append(_choice("cavity", "片与片之间", "1" if spec.cavity else "", CAVITY, "section"))
        for i, lite in enumerate(spec.lites):
            g = f"lites[{i}]"
            out.append(Row(g, f"第 {i + 1} 片", "group", removable=True))
            out.append(_choice(f"{g}.side", "哪一侧", lite.side, SIDES, g))
            out.append(_txt_row(f"{g}.text", "规格", lite.text, g))

    out.append(Row("notes", "图上的字", "group"))
    lines = {"": "不写"}
    for item in ((std or {}).get("notes") or {}).get("orientation") or []:
        text = "/".join(item) if isinstance(item, (list, tuple)) else str(item)
        lines[text] = text.replace("/", "")
    front = _choice("front", "朝向说明", spec.front.v, lines, "notes")
    front.review, front.src = bool(spec.front.review), SRC_ZH.get(spec.front.src, "")
    out.append(front)
    mark_text = str(((std or {}).get("notes") or {}).get("mark_text") or "")
    if mark_text:
        out.append(_choice("mark", f"「{mark_text}」写在", spec.mark, MARKS, "notes"))

    if spec.unread:
        out.append(Row("unread", UNREAD_GROUP, "group"))
        out += [Row(f"unread[{i}]", f"{u.no}　{u.text}", "unread", review=bool(u.review), group="unread")
                for i, u in enumerate(spec.unread)]
    unused = [s for s in spec.seen if not s.used and s.kind == "number" and s.text.strip()]
    if unused:
        out.append(Row("seen", "图上没用上的数", "group"))
        out += [Row(f"seen[{spec.seen.index(s)}]", s.text, "seen", group="seen") for s in unused]
    return out


# ---------------------------------------------------------------- 改一格

def _fields(obj):
    """一个模型对象里的每一个 Num / Txt（连下面几层）。"""
    if isinstance(obj, (Num, Txt)):
        yield obj
    elif isinstance(obj, (list, tuple)):
        for x in obj:
            yield from _fields(x)
    elif isinstance(obj, dict):
        for x in obj.values():
            yield from _fields(x)
    elif isinstance(obj, BaseModel):
        for name in type(obj).model_fields:
            if name != "seen":
                yield from _fields(getattr(obj, name))


def pending(spec: SketchSpec) -> int:
    """还有几格待核（客户 CAD 上没读进来的那几样一样一格）。"""
    return sum(1 for f in _fields(spec) if f.review) + unread_pending(spec)


def unread_pending(spec: SketchSpec) -> int:
    """没读进来的那几样还有几样没勾。"""
    return sum(1 for u in spec.unread if u.review)


def confirm(spec: SketchSpec, path: str) -> None:
    """勾「核对过」：一行，或一组里的每一行（`path` 是组头时）。"""
    if path == "unread" or path.startswith("unread["):
        try:
            picked = spec.unread if path == "unread" else [get(spec, path)]
        except (KeyError, IndexError, AttributeError):
            return
        for u in picked:
            u.review = False
        return
    if path in ("notes", "front"):
        targets = [spec.front]
    elif path == "outline":
        # 「外形」这一组在表上还摆着圆弧玻璃的那几样（`bend.*`）：整组勾的时候一起清
        targets = [spec.outline] + ([spec.bend] if spec.kind == "arc_straight" and spec.bend is not None else [])
    else:
        try:
            targets = [get(spec, path)]
        except (KeyError, IndexError, AttributeError):
            return
    for t in targets:
        for f in _fields(t):
            f.review = False


def set_value(spec: SketchSpec, path: str, text: str) -> str:
    """人改了一格。返回空串 = 收下了；否则是为什么没收（表上那一格放回原样）。"""
    text = str(text if text is not None else "").strip()
    if path == "shape":
        return _set_shape(spec, text)
    if path == "cavity":
        spec.cavity = bool(text)
        return ""
    if path == "curved":
        spec.bend = Bend() if text else None
        return ""
    try:
        cur = get(spec, path)
    except (KeyError, IndexError, AttributeError):
        return ""
    if isinstance(cur, Num):
        if not text or text == NOT_GIVEN:
            cur.v, cur.src, cur.review, cur.ref = None, "", False, ""
            return ""
        v = parse_num(text)
        if v is None:
            return f"「{text}」不是一个数。"
        if v < 0:
            return "不能是负数。"
        cur.v, cur.src, cur.review = float(v), "typed", False
        return ""
    if isinstance(cur, Txt):
        cur.v, cur.src, cur.review = text.replace("\n", "/"), "typed" if text else "", False
        return ""
    if isinstance(cur, Ref):
        return _set_ref(cur, text)
    if isinstance(cur, int) and not isinstance(cur, bool):
        # 选的是「第几条边」这种序号：存成数
        if not text.isdigit():
            return ""
        _put(spec, path, int(text))
        return ""
    _put(spec, path, text)
    _after_choice(spec, path)
    return ""


def _set_ref(ref: Ref, key: str) -> str:
    if key.lower().startswith("hole:") and "|" in key:
        ref.to, ref.dir = key.split("|", 1)
    else:
        ref.to, ref.dir = key, ""
    return ""


def _set_shape(spec: SketchSpec, shape: str) -> str:
    if shape not in SHAPES or shape == shape_of(spec):
        return ""
    o = spec.outline
    was_arc = spec.kind == "arc_straight"
    if shape == "rect":
        spec.kind, spec.outline = "rect", Outline(kind="rect", width=o.width, height=o.height)
    elif shape == "arc":
        spec.kind, spec.outline = "arc_straight", Outline(kind="rect", height=o.height)
        spec.bend = spec.bend if spec.bend is not None else Bend()
    elif shape == "quad":
        spec.kind = "polygon"
        spec.outline = Outline(kind="quad", sides=[o.width.model_copy(), o.height.model_copy(),
                                                   o.width.model_copy(), o.height.model_copy()])
    else:
        spec.kind = "polygon"
        zero = lambda to: Ref(to=to, dist=Num(v=0.0, src="typed"))  # noqa: E731
        spec.outline = Outline(kind="points", width=o.width, height=o.height,
                               points=[Vertex(x=zero("L"), y=zero("B")), Vertex(x=zero("R"), y=zero("B")),
                                       Vertex(x=zero("R"), y=zero("T")), Vertex(x=zero("L"), y=zero("T"))])
    if was_arc and shape != "arc":
        spec.bend = None
    # 换了图型，开在边 / 角上的东西原来的位置不作数了：位置放回空着，等人重选（数留着）
    for c in spec.cutouts:
        c.on, c.start = "", None
    for h in spec.hardware:
        h.on, h.start = "", None
    for c in spec.corners:
        c.at = ""
    for h in spec.holes:
        for r in h.at:
            if r.to.upper().startswith("E"):
                r.to = ""
    return ""


def _after_choice(spec: SketchSpec, path: str) -> None:
    """选择换了之后跟着要动的格子。"""
    m = re.fullmatch(r"(cutouts|hardware)\[(\d+)\]\.(on|preset)", path)
    if m is None:
        return
    item = getattr(spec, m.group(1))[int(m.group(2))]
    if _is_corner(spec, item.on) or not item.on:
        item.start = None
        return
    ends = _ends(spec, item.on)
    if item.start is None or item.start.to not in ends:
        dist = item.start.dist if item.start is not None else Num()
        item.start = Ref(to=next(iter(ends)), dist=dist)


# ---------------------------------------------------------------- 加、删

def blank(shape: str = "rect") -> SketchSpec:
    """不放草图、从空白填起的那一份。"""
    spec = SketchSpec()
    if shape != "rect":
        _set_shape(spec, shape)
    return spec


def add(spec: SketchSpec, what: str, std: dict | None = None) -> str:
    """加一样东西，交回新那一组的 path（界面滚过去）。"""
    edges = list(_own_edges(spec))
    if what == "holes":
        hid = f"h{len(spec.holes) + 1}"
        while any(h.id == hid for h in spec.holes):
            hid += "a"
        spec.holes.append(Hole(id=hid, at=[Ref(to="L"), Ref(to="B")]))
        return f"holes[{len(spec.holes) - 1}]"
    if what == "cutouts":
        on = edges[0]
        spec.cutouts.append(Cutout(on=on, start=Ref(to=next(iter(_ends(spec, on))))))
        return f"cutouts[{len(spec.cutouts) - 1}]"
    if what == "corners":
        spec.corners.append(Corner(at=next(iter(_corners(spec)))))
        return f"corners[{len(spec.corners) - 1}]"
    if what == "hardware":
        presets = (std or {}).get("hardware") or {}
        name = next(iter(presets), "")
        fam = hw.FAMILIES.get(str((presets.get(name) or {}).get("family") or ""))
        item = Hardware(preset=str(name))
        if fam is not None and fam.where == "corner":
            item.on = "TL" if _rect_like(spec) else next(iter(_corners(spec)))
        else:
            item.on = "L" if _rect_like(spec) else edges[0]
            item.start = Ref(to=next(iter(_ends(spec, item.on))))
        spec.hardware.append(item)
        return f"hardware[{len(spec.hardware) - 1}]"
    if what == "frit" and spec.frit is None:
        spec.frit = Frit()
        return "frit"
    if what == "pair" and spec.pair is None:
        spec.pair = Pair()
        return "pair"
    if what == "points" and spec.outline.kind == "points":
        spec.outline.points.append(Vertex(x=Ref(to="L"), y=Ref(to="T")))
        return f"outline.points[{len(spec.outline.points) - 1}]"
    if what == "arcs" and shape_of(spec) in ("quad", "points"):
        # 新加的弧边先落在还不是弧的第一条边上
        taken = {int(a.edge or 0) for a in spec.outline.arcs}
        free = next((i for i in range(1, len(edges) + 1) if i not in taken), 1)
        spec.outline.arcs.append(EdgeArc(edge=free))
        return f"outline.arcs[{len(spec.outline.arcs) - 1}]"
    if what == "lites":
        # 第一下加室内、室外两片，之后一下加一片
        fresh = [Lite(side="inner"), Lite(side="outer")] if not spec.lites else [Lite()]
        spec.lites.extend(fresh)
        return f"lites[{len(spec.lites) - len(fresh)}]"
    return ""


def can_add(spec: SketchSpec, what: str, std: dict | None = None) -> bool:
    if what == "frit":
        return spec.frit is None
    if what == "pair":
        return spec.pair is None
    if what == "points":
        return spec.outline.kind == "points"
    if what == "arcs":
        return shape_of(spec) in ("quad", "points")
    if what == "hardware":
        return bool((std or {}).get("hardware"))
    return what in ADDABLE


def remove(spec: SketchSpec, group: str) -> bool:
    """删掉一组（孔、开口、圆角、五金、彩釉带、第二片、一个顶点）。"""
    if group in ("frit", "pair"):
        setattr(spec, group, None)
        return True
    m = re.fullmatch(r"(holes|cutouts|corners|hardware|lites)\[(\d+)\]", group)
    if m is not None:
        items = getattr(spec, m.group(1))
        if int(m.group(2)) < len(items):
            del items[int(m.group(2))]
            return True
    m = re.fullmatch(r"outline\.points\[(\d+)\]", group)
    if m is not None and len(spec.outline.points) > 3 and int(m.group(1)) < len(spec.outline.points):
        del spec.outline.points[int(m.group(1))]
        return True
    m = re.fullmatch(r"outline\.arcs\[(\d+)\]", group)
    if m is not None and int(m.group(1)) < len(spec.outline.arcs):
        del spec.outline.arcs[int(m.group(1))]
        return True
    return False


# ---------------------------------------------------------------- 能不能出图

@dataclass
class Status:
    built: object = None             # `draw.Built`
    said: str = ""                   # 这一下的结果 / 画不了的原因（一句）
    pending: int = 0

    @property
    def can_draw(self) -> bool:
        return self.built is not None and self.built.ok and self.pending == 0


def status(spec: SketchSpec, std: dict | None) -> Status:
    """解一遍：画不画得出、还有几格待核。"""
    from bll.dwg import draw

    built = draw.build(spec, std)
    left = pending(spec)
    if not built.ok:
        said = "；".join(built.problems[:3]) + "。"
    elif left:
        lines = unread_pending(spec)
        said = "；".join(x for x in (f"还有 {left - lines} 格{REVIEW}" if left > lines else "",
                                     f"没读进来的还有 {lines} 样{REVIEW}" if lines else "") if x) + "。"
    else:
        said = "；".join(built.notes[:2]) + ("。" if built.notes else "")
    return Status(built, said, left)
