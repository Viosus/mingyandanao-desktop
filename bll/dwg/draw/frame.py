"""图框与标题栏：按国标图幅挑一个出图比例，把整张图框进去（2026-12-13，公共格式）。

用户：「公共格式（对外）设想的是拿一个市面上最受欢迎的模板去做。」对外那一份标准照用得最广的那一套画：
AutoCAD 公制缺省模板 acadiso.dwt 的 ISO-25 标注样式（实心箭头）、GB/T 14689 的图幅与图框、GB/T 14690 的比例系列、
GB/T 14691 的长仿宋字、GB/T 17450 的粗细线 2:1。这个模块管图框那一半；标准里 `frame.on` 关着（对内那一份）一个字都不动。

怎么画
------
- 图还是 1:1 毫米画在模型空间里（读图、自检照旧），图框按出图比例放大了套在外面：图框与标题栏是**纸上 1:1** 的一个块，
  插进来时 X、Y 都放大 S 倍（中国的加工图常这么出：模型空间里套一个放大的图框）。块里的线不在玻璃那一层、
  又是 INSERT，本仓读图与画完自检都不把它当玻璃。
- 比例从 GB/T 14690 的比例系列里挑（1:1、1:2、1:5、1:10、1:15、1:20……）：标准里字高、间距这些看着的大小按「长度基准比例」1:N 定，
  出图比例 1:S 时乘 S / N（`standard.scaled`）——纸上的字高恒定，不随玻璃大小变。所以挑比例要画几遍：从玻璃本身就能放下的
  那一档往大里试，第一档整张图（连标注）放得进标题栏上面那块的就是它。幅面横放、竖放各试一遍，取比例大的（一样大取横放）。
- 标题栏放右下角，宽 180（同 GB/T 10609.1 的宽），四行：设计 / 审核 / 比例 / 数量与张次、单位名称 / 图名 / 图号。
  要填的那几格是属性（ATTRIB），CAD 里双击就能改；图名、图号、日期由调用方给（`info`），比例程序填。

零 Qt、不读库。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from bll.dwg.draw import standard
from bll.dwg.draw.standard import Std

log = logging.getLogger(__name__)

#: 幅面（横放的宽, 高），GB/T 14689 基本幅面
PAPERS = {"A4": (297.0, 210.0), "A3": (420.0, 297.0)}
#: 出图比例（缩小，1:S 的 S）：GB/T 14690 的优先系列与允许系列（1:1.5、1:2.5、1:3、1:4、1:6 乘 10 的整数次方）里的整数，
#: 从小往大试，第一个放得下的就是——图在纸上尽量大
SCALES = (1, 2, 3, 4, 5, 6, 10, 15, 20, 25, 30, 40, 50, 60, 100, 150, 200, 250, 300, 400, 500, 600, 1000)
#: 图框留边（A3、A4）：留装订边时装订那一边 25、另三边 5；不留装订边四边 10（GB/T 14689）
BINDING_A, BINDING_C, PLAIN_E = 25.0, 5.0, 10.0
#: 标题栏：宽、每行高、行数
TB_W, TB_ROW, TB_ROWS = 180.0, 8.0, 4
#: 标题栏里的字高（GB/T 14691 的字号系列）、最小字高
TEXT_SMALL, TEXT_BIG, TEXT_MIN = 3.5, 5.0, 1.8
#: 图与图框（标题栏）之间至少留多少（纸上的毫米）
MARGIN = 5.0
#: 线宽（百分之一毫米）：图框线、标题栏外框粗，纸边与格子细
LW_THICK, LW_THIN = 50, 25
BLOCK_PREFIX = "BZ-图框"

#: 标题栏左半边的格子：每行（名字, 值的属性名）两对；值的属性名空 = 这一格留着手写
_LEFT_ROWS = (
    (("设计", ""), ("日期", "日期")),
    (("审核", ""), ("日期", "")),
    (("比例", "比例"), ("单位", "单位")),
    (("数量", ""), ("张次", "张次")),
)
#: 左半边四列的宽（名字、值、名字、值）
_LEFT_COLS = (13.0, 27.0, 13.0, 27.0)
#: 右半边：名字那一列的宽
_RIGHT_LABEL = 13.0


@dataclass
class Placement:
    """挑出来的版：幅面（纸上的宽高）、比例、插入点（模型坐标）。"""

    paper: str
    width: float
    height: float
    scale: int
    insert: tuple


def wanted(std: Std) -> bool:
    return bool(std.get("frame.on", False))


def _inner(width: float, height: float, binding: bool) -> tuple:
    """图框里面那一圈（纸上的坐标，左下角为原点）：留装订边时装订边在左。"""
    if binding:
        return (BINDING_A, BINDING_C, width - BINDING_C, height - BINDING_C)
    return (PLAIN_E, PLAIN_E, width - PLAIN_E, height - PLAIN_E)


def _tb_height() -> float:
    return TB_ROW * TB_ROWS


def drawing_area(width: float, height: float, binding: bool) -> tuple:
    """放图的那一块（纸上的坐标）：图框里面、标题栏上面，四边再让 `MARGIN`。"""
    x0, y0, x1, y1 = _inner(width, height, binding)
    return (x0 + MARGIN, y0 + _tb_height() + MARGIN, x1 - MARGIN, y1 - MARGIN)


def _extents(doc) -> tuple | None:
    from ezdxf import bbox

    box = bbox.extents(doc.modelspace(), fast=True)
    if not box.has_data:
        return None
    return (float(box.extmin.x), float(box.extmin.y), float(box.extmax.x), float(box.extmax.y))


def _fits(ext: tuple, area: tuple, scale: int) -> bool:
    w, h = (ext[2] - ext[0]) / scale, (ext[3] - ext[1]) / scale
    return w <= area[2] - area[0] + 1e-9 and h <= area[3] - area[1] + 1e-9


def framed(built, std: Std, info: dict | None, draw):
    """带图框画一份：挑幅面方向与比例，照那个比例缩放标准里的长度画，再把图框标题栏套上。

    `draw(built, std)` 是不带图框画一遍的那个函数（`draw.to_doc` 里那一段）。交回 ezdxf 文档；`built.sheet` 是挑中的那一遍的排版。"""
    paper = std.s("frame.paper") if std.s("frame.paper") in PAPERS else "A4"
    pw, ph = PAPERS[paper]
    binding = bool(std.get("frame.binding", True))
    ref = max(1.0, std.n("frame.ref_scale"))
    cache: dict = {}

    def attempt(scale: int):
        if scale not in cache:
            doc = draw(built, Std(standard.scaled(std.d, scale / ref)))
            cache[scale] = (doc, built.sheet, _extents(doc))
        return cache[scale]

    floor = attempt(SCALES[0])[2]        # 字最小的那一遍：比它还放不下的比例不用画就知道放不下（字只会越缩越大）
    best = None
    for (w, h) in ((pw, ph), (ph, pw)):
        area = drawing_area(w, h, binding)
        for scale in SCALES:
            if floor is not None and not _fits(floor, area, scale):
                continue
            _doc, _sheet, ext = attempt(scale)
            if ext is None:
                break
            if _fits(ext, area, scale):
                if best is None or scale < best[0]:
                    best = (scale, w, h, area)
                break
    if best is None:
        scale = SCALES[-1]
        w, h = pw, ph
        area = drawing_area(w, h, binding)
        log.warning("图框：最大的比例 1:%s 也放不下，照它画", scale)
    else:
        scale, w, h, area = best
    doc, sheet, ext = attempt(scale)
    built.sheet = sheet
    if ext is None:
        return doc
    cx, cy = (ext[0] + ext[2]) / 2.0, (ext[1] + ext[3]) / 2.0
    ax, ay = (area[0] + area[2]) / 2.0, (area[1] + area[3]) / 2.0
    place = Placement(paper, w, h, scale, (cx - ax * scale, cy - ay * scale))
    add_frame(doc, place, std, binding, info or {})
    return doc


# ---------------------------------------------------------------- 图框块

def _text_units(text: str) -> float:
    """一行字大概占几个字高宽：汉字算 1.45、别的算 0.75（TrueType 字按大写字母的高缩放，汉字比字高宽出四成多，
    CAD 与本仓的预览都这样，2026-12-13 量的）。"""
    return sum(1.45 if ord(ch) > 0x2E80 else 0.75 for ch in text)


def fitted_height(text: str, width: float, h: float) -> float:
    """这行字在 `width` 宽的格子里用多高的字：放得下就 `h`，放不下缩小，最小 `TEXT_MIN`。"""
    units = _text_units(text)
    if units <= 0:
        return h
    return max(TEXT_MIN, min(h, (width - 3.0) / units))


def _rect(blk, x0, y0, x1, y1, lw):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    blk.add_lwpolyline(pts, close=True, dxfattribs={"layer": "0", "lineweight": lw})


def _line(blk, a, b, lw=LW_THIN):
    blk.add_line(a, b, dxfattribs={"layer": "0", "lineweight": lw})


def _label(blk, text, cell, h, style):
    from ezdxf.enums import TextEntityAlignment

    x0, y0, x1, y1 = cell
    t = blk.add_text(text, dxfattribs={"height": fitted_height(text, x1 - x0, h), "style": style, "layer": "0"})
    t.set_placement(((x0 + x1) / 2.0, (y0 + y1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)


def _attdef(blk, tag, value, cell, h, style):
    from ezdxf.enums import TextEntityAlignment

    x0, y0, x1, y1 = cell
    a = blk.add_attdef(tag, text=value, dxfattribs={"height": fitted_height(value, x1 - x0, h), "style": style,
                                                    "layer": "0", "prompt": tag})
    a.set_placement(((x0 + x1) / 2.0, (y0 + y1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)


def values(place: Placement, std: Std, info: dict) -> dict:
    """标题栏里程序填的那几格（属性名 → 值）。"""
    return {
        "单位名称": std.s("frame.company"),
        "图名": str(info.get("title") or ""),
        "图号": str(info.get("number") or ""),
        "日期": str(info.get("date") or ""),
        "比例": f"1:{place.scale}",
        "单位": "mm",
        "张次": "共1张 第1张",
    }


def add_frame(doc, place: Placement, std: Std, binding: bool, info: dict) -> None:
    """在纸上 1:1 建一个图框块（纸边、图框线、标题栏），放大 `place.scale` 倍插进模型空间。"""
    from bll.dwg.draw.emit import TEXT_STYLE

    vals = values(place, std, info)
    name = BLOCK_PREFIX
    n = 1
    while name in doc.blocks:
        n += 1
        name = f"{BLOCK_PREFIX}{n}"
    blk = doc.blocks.new(name)
    w, h = place.width, place.height
    _rect(blk, 0.0, 0.0, w, h, LW_THIN)                       # 纸边（细）
    ix0, iy0, ix1, iy1 = _inner(w, h, binding)
    _rect(blk, ix0, iy0, ix1, iy1, LW_THICK)                  # 图框线（粗）
    tx0, ty0 = ix1 - TB_W, iy0
    tx1, ty1 = ix1, iy0 + _tb_height()
    _rect(blk, tx0, ty0, tx1, ty1, LW_THICK)                  # 标题栏外框（粗）
    left_w = sum(_LEFT_COLS)
    xs = [tx0]
    for cw in _LEFT_COLS:
        xs.append(xs[-1] + cw)
    for x in xs[1:-1]:
        _line(blk, (x, ty0), (x, ty1))
    _line(blk, (tx0 + left_w, ty0), (tx0 + left_w, ty1))      # 左右两半的分界
    for i in range(1, TB_ROWS):
        y = ty0 + i * TB_ROW
        _line(blk, (tx0, y), (tx0 + left_w, y))
    for i in (1, 2):                                           # 右半边：下面两行（图名、图号），上面两行并成一格
        y = ty0 + i * TB_ROW
        _line(blk, (tx0 + left_w, y), (tx1, y))
    xr = tx0 + left_w + _RIGHT_LABEL
    _line(blk, (xr, ty0), (xr, ty0 + 2 * TB_ROW))
    for r, pairs in enumerate(_LEFT_ROWS):
        y1 = ty1 - r * TB_ROW
        y0 = y1 - TB_ROW
        for c, (label, tag) in enumerate(pairs):
            lx0, lx1 = xs[c * 2], xs[c * 2 + 1]
            vx0, vx1 = xs[c * 2 + 1], xs[c * 2 + 2]
            _label(blk, label, (lx0, y0, lx1, y1), TEXT_SMALL, TEXT_STYLE)
            if tag:
                _attdef(blk, tag, vals.get(tag, ""), (vx0, y0, vx1, y1), TEXT_SMALL, TEXT_STYLE)
    rx0 = tx0 + left_w
    _attdef(blk, "单位名称", vals["单位名称"], (rx0, ty0 + 2 * TB_ROW, tx1, ty1), TEXT_BIG, TEXT_STYLE)
    _label(blk, "图名", (rx0, ty0 + TB_ROW, xr, ty0 + 2 * TB_ROW), TEXT_SMALL, TEXT_STYLE)
    _attdef(blk, "图名", vals["图名"], (xr, ty0 + TB_ROW, tx1, ty0 + 2 * TB_ROW), TEXT_BIG, TEXT_STYLE)
    _label(blk, "图号", (rx0, ty0, xr, ty0 + TB_ROW), TEXT_SMALL, TEXT_STYLE)
    _attdef(blk, "图号", vals["图号"], (xr, ty0, tx1, ty0 + TB_ROW), TEXT_SMALL, TEXT_STYLE)

    row = std.line("frame")
    ins = doc.modelspace().add_blockref(name, place.insert, dxfattribs={
        "xscale": float(place.scale), "yscale": float(place.scale), "layer": row["layer"]})
    ins.add_auto_attribs(vals)
    for a in ins.attribs:
        a.dxf.layer = row["layer"]
