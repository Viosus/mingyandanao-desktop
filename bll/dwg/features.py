# -*- coding: utf-8 -*-
"""图纸上的加工特征：按轮廓分出每一片玻璃，数它的孔与门夹、取外形尺寸（2026-10-20，电动门那一单）。

**为什么要有这个**：客户的加工图（DWG 图纸汇总）上，孔是画出来的圆、门夹是角上画出来的缺口（两条小圆弧
+ 缺口里一个圆），外形尺寸是标注——都是几何不是文字。原先图纸交给模型的只有图上散着的文字（编号、块数、
「开孔直径20mm」），于是模型既不知道「夹」是什么、也数不出孔；员工开的合同却写着「py-7A/3孔2夹/图4」、
「成品打孔共计36个 5元/个」「成品开夹共计8个 10元/个」。数几何是程序的事（铁律 1），模型只看程序数出来的字。

**怎么认**（都是确定性的，参数在 config/dwg.yaml 的 `features` 段，代码层同缺省）：
- 轮廓 = LINE 与 ARC 端点相接连成的闭合环（每个顶点恰好接两段）；包围盒的横边是宽、竖边是高，
  两边都要在 `min_outline`～`max_outline` 之间（太小是符号，太大是图框）。闭合不上的不算（标注链、折断线）。
- 门夹 = 轮廓自己的圆弧里半径不超过 `clamp_arc_max_r` 的那几条，彼此离得不超过 `clamp_group_gap` 的算一组，
  一组 = 一个门夹；门夹要落在角上（离包围盒某个角不超过短边的 `corner_frac`），不在角上的照数、另记一句。
- 孔 = 圆心落在轮廓包围盒里的 CIRCLE；离某个门夹的弧不超过 `clamp_group_gap` 的那个圆是门夹里的孔，不算孔。
  孔径 = 圆的直径（去重）。
- 编号 / 块数 / 图号 = 落在包围盒里的文字（TEXT / MTEXT）；轮廓里没有编号时取离它最近、不超过短边一半的那一条。
- 外形标注（DIMENSION，组码 42 的 actual_measurement；ezdxf 自己画出来的标注不带 42，合成图要自己写进去，
  真图纸 AutoCAD 存盘时都带）：按两个定义点离哪一片的包围盒最近挂（`dim_reach` 内；
  真图上外形标注的定义点常离轮廓 100～400mm），挂上的里不小于那条边 `dim_overall_frac` 的是外形标注（链式的 120 / 820
  不算）；它与轮廓量出来的对不上就**按标注**（人写明的尺寸；电动门 py-8A 轮廓画成 3590、标注 3553，员工合同写 3553）并说一句。

**2026-10-28 补的**（组4《北立面异形玻璃尺寸》，用户「排查dwg格式里面的异形玻璃读取」）：
- 文字归**围着它的最里面那一圈**（按轮廓本身的多边形判）；套着带编号的玻璃 / 两圈以上 / 落了两个以上编号 / 被别的实线切开或画满了线的圈
  不是一片玻璃（整面幕墙的外框原先先到先得拿走了 B-XY-01～11 的编号）；
- 同一片画成里外两道线：只留外圈（`double_inners`，`pieces` 同用）；断开了的里圈不算「闭合不上」；
- 还没认上的编号交给 `dwg_faces`：从编号出发沿着线走出那一圈（分格画的、多段线画的、线在丁字口不断开的都走得出），只给外形与形状、不数孔与门夹。

**不读的、说在明处**：孔与门夹只在 LINE / ARC 的闭合环上数（多段线画的那几片走 `dwg_faces`，不数）；
折断线画的「省略中段」轮廓闭合不上，这一片认不出；只有图没有编号的轮廓照列（编号空着）。
真实样本只有电动门这一份（7 张图 32 个圆 16 条弧），别的绘图室的画法没验过——产出恒「未经核对」。
"""
from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor as _anchor
from bll.dwg.geom import dwg_params, point_in_polygon, xy
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

_DEFAULTS: dict = {
    # 轮廓的边长范围（图纸单位，一般是 mm）：太小是符号、太大是图框
    "min_outline": 100.0,
    "max_outline": 20000.0,
    # 端点相接的容差（mm）
    "snap": 0.5,
    # 门夹缺口的圆弧半径上限：比它大的弧是圆角 / 弯弧，不当门夹
    "clamp_arc_max_r": 200.0,
    # 几条弧、弧与圆之间离得不超过这么多算同一个门夹
    "clamp_group_gap": 200.0,
    # 门夹要落在角上：离包围盒某个角不超过短边的这个比例
    "corner_frac": 0.3,
    # 「像一个编号」：字母开头、带短横的末尾 1～4 位数字（py-1 / py-7A / BL-101），不带短横的要 3 位数字起（C001；
    # JT02 / XC23 这种节点代号不认，同 pieces.label_pattern 的理由）
    "label_pattern": r"^[A-Za-z]{1,6}(?:(?:-[A-Za-z0-9]{1,6}){0,3}-\d{1,4}|\d{3,4})[A-Za-z]?$",
    "qty_pattern": r"^(\d+)\s*[块片樘]$",
    "figure_pattern": r"^图\s*-?\s*(\d+)$",
    # 轮廓里没有编号时，到轮廓外多远去找一条编号文字（短边的比例）
    "label_reach_frac": 0.5,
    # 同一片玻璃画成里外两道线（外圈是玻璃、里圈往里缩，2026-10-28 组4 北立面四边各缩 22～24 mm）：
    # 四边各往里缩不超过这么多（也不超过短边的 5%）就当同一片、只留外圈
    "double_outline_mm": 60.0,
    # 分格画的玻璃（`dwg_faces` 拼面认的）判异形时，曲线并起来弦长不超过短边的这个比例算小圆角，不算异形
    "face_small_curve_frac": 0.08,
    # 标注的两个定义点离轮廓包围盒多远以内算这一片的（mm）；不小于那条边这个比例的才是外形标注
    "dim_reach": 500.0,
    "dim_overall_frac": 0.8,
    # 图上量出来的外形与料单写的对不上时，差得少才照图纸（2026-10-23 用户拍板「差得少才照图纸」）：
    # 长边、短边各自差在 size_tolerance_mm 或那条边的 size_tolerance_ratio 以内（取大的）。差得多多半是认错了轮廓
    # （比对组组4 星创：编号文字落在整面幕墙的框里，B-XY-01 量成 9372×12620，合计凭空多出一万多），照料单、只说一句
    "size_tolerance_mm": 100.0,
    "size_tolerance_ratio": 0.03,
    # 照图纸改尺寸还要原文说了尺寸看图纸（2026-10-23 用户拍板「原件说了看图纸才照图纸」）：原文（料单、聊天、临时信息、图上的字）
    # 里有下面这几句之一，差得少的才照图纸改；一句都没有就一律照料单（比对组组4 星创 B-XY-15 两边各差 44，员工照料单；
    # 电动门那单料单写「图4-图7不清楚看cad图纸尺寸」，员工照图纸）。比的时候去掉空白、不分大小写
    "size_from_drawing_words": ["看cad图纸尺寸", "看cad尺寸", "看图纸尺寸", "按图纸尺寸", "照图纸尺寸", "以图纸尺寸为准",
                                "尺寸以图纸为准", "以图纸为准", "以cad为准", "以cad图纸为准", "尺寸见图纸", "按cad尺寸"],
}

#: 图上数出来的清单那一段的标题（第二层转换的骨架按它认；`drawing_brief._skeleton_of` 截的是散文字标题之前的一切）
FEATURES_TITLE = "【图上数出来的孔与门夹"
#: 矢量图纸 PDF 上读出的每一片（`pdf_figures`，2026-10-28 比对组组9）那一段的标题
OUTLINE_TITLE = "【程序从图纸上读出的每一片玻璃"
#: 加工图插件那种「一片一张详图」读出的每一片（`detail_frames`，2026-11-09 武清）那一段的标题
DETAIL_TITLE = "【加工图上每一片的编号表与尺寸标注"


def load_params(overrides: dict | None = None) -> dict:
    return dwg_params("features", _DEFAULTS, overrides)


@dataclass
class Figure:
    """一片玻璃的轮廓与它上面的特征。"""

    glass_no: str = ""
    drawing_no: str = ""            # 「图4」里的 4
    qty: int | None = None
    width: float | None = None      # 包围盒横向
    height: float | None = None     # 包围盒纵向
    holes: int = 0                  # 孔（不含门夹里的那个）
    hole_dias: list[float] = field(default_factory=list)
    clamps: int = 0                 # 门夹（角上的缺口）
    #: 轮廓是什么形状：「异形」「矩形」，判不出是空串（2026-10-28 比对组组9：员工合同编号写「B-1；异形」「N-1；矩形」）
    shape: str = ""
    texts: list[str] = field(default_factory=list)   # 轮廓里别的文字（开孔直径20mm、室外面）
    space: str = "Model"
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    flags: list[str] = field(default_factory=list)
    #: 这一片的孔与门夹数过没有（2026-10-28）：LINE / ARC 闭合环那条数过；沿线走出来的（`dwg_faces`）、矢量图纸 PDF 上的没数——
    #: `holes` / `clamps` 的 0 是「没数」不是「数过是 0」，清单那几列摆「-」，报价那边孔数、门夹数空着
    counted: bool = True
    #: 每个孔的圆心、每个门夹那组圆弧的中心（图纸坐标，`space` 那个布局里的）——编号对照图在这几处画圈
    #: （`bll/dwg/bubbles`，2026-10-21）。孔数 / 门夹数照旧看 `holes` / `clamps`，这两样只管位置
    hole_points: list[tuple[float, float]] = field(default_factory=list)
    clamp_points: list[tuple[float, float]] = field(default_factory=list)
    #: 加工图插件那种「一片一张详图」读出来的（`bll/dwg/detail_frames`，2026-11-09 武清）：弯钢半径（外面那一面）、
    #: 平面上有没有弯弧；`width` 在弯玻璃上是外面那一面的弧长。`detail` 是那一片的 `DetailPiece`（几条竖边、S 弧每一段、玻璃总厚）
    radius: float | None = None
    curved: bool = False
    detail: object = None
    #: 详图那几片的玻璃配置（图上原文，弯的写成弯钢化）：照「玻璃尺寸表（加工图）」那一份认法认的
    #: （`detail_takeoff.assign_configs`，由 `drawing_sheets.tag_detail_configs` 写上；这一层不认配置）。认不出空着。
    #: 2026-11-14 武清合同：转合同时交给模型的清单原先没有这一列，模型把下沉电梯那批夹胶玻璃配成了中空
    config: str = ""

    @property
    def center(self) -> tuple[float, float]:
        """轮廓包围盒的中心（画玻璃编号圈的位置）。"""
        x0, y0, x1, y1 = self.bbox
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    @property
    def feature_tag(self) -> str:
        """「3孔2夹」这一截；什么都没有是空串。"""
        bits = []
        if self.holes:
            bits.append(f"{self.holes}孔")
        if self.clamps:
            bits.append(f"{self.clamps}夹")
        return "".join(bits)


@dataclass
class FeatureIndex:
    figures: list[Figure] = field(default_factory=list)
    skipped_open: int = 0           # 闭合不上的轮廓
    note: str = ""
    flags: list[str] = field(default_factory=list)
    #: 孔与门夹数过没有：DWG / DXF 那条数过；矢量图纸 PDF 那条（`pdf_figures`）只认轮廓、形状与尺寸，没数——
    #: 清单上就不摆孔与门夹那几列，别让「孔 0」读成「这一片没有孔」
    counted: bool = True
    #: 矢量图纸 PDF 上线条描出来的尺寸数字有几块该认而没认（没要认、视觉模型用不上、这一次没认成），与原因
    #: （2026-10-28 收件箱：读后记录是公司共享的，尺寸没认成就存下去，这份图纸的高宽以后谁都不会再认）
    dims_unread: int = 0
    dims_why: str = ""
    #: 加工图插件那种「一片一张详图」（`detail_frames.DetailIndex`，`merge_details` 并进来的）；没有是 None。
    #: 认出了编号表、一片都没按详图读时也挂着（`notes` 里是原因，2026-11-09 复核 reader-11）
    details: object = None
    #: 算进 `skipped_open` 的那几个闭合不上的轮廓（布局名, 包围盒）：详图框里的剖面与框线由 `merge_details` 减掉（2026-11-09 复核 reader-13）
    open_boxes: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.figures)

    def totals(self) -> tuple[int, int, bool]:
        """(孔总数, 门夹总数, 每片数量都认出来了没有)——按每片数量乘出来；数量不明的按 1 片算并说出来。"""
        return _totals_of(self.figures)

    def digest_lines(self, *, max_figures: int = 400) -> list[str]:
        if not self.figures:
            # 认出了编号表、一片都没按详图读：只剩那几句原因（没有就是空的，2026-11-09 复核 reader-11）
            return self._detail_lines(max_figures)
        if not self.counted:
            return self._outline_lines(max_figures)
        plain = [f for f in self.figures if f.detail is None]
        if not plain:
            # 整张图都是「一片一张」的详图（2026-11-09 武清）：只摆那一段，不摆一张空的孔与门夹表
            return self._detail_lines(max_figures) + ["要注意：" + s for s in self.flags]
        lines = [FEATURES_TITLE + "（程序按轮廓里的圆与角上的缺口数的，未经核对；孔径按圆的直径）】",
                 "玻璃编号 | 图号 | 数量 | 宽 | 高 | 形状 | 孔（个/片） | 孔径 | 门夹（个/片） | 轮廓里的文字 | 要注意的"]
        for f in plain[:max_figures]:
            lines.append(" | ".join([
                f.glass_no or "-", f"图{f.drawing_no}" if f.drawing_no else "-",
                str(f.qty) if f.qty is not None else "-",
                fmt_num(f.width) if f.width is not None else "-", fmt_num(f.height) if f.height is not None else "-",
                f.shape or "-",
                str(f.holes) if f.counted else "-", "、".join(f"Ø{fmt_num(d)}" for d in f.hole_dias) or "-",
                str(f.clamps) if f.counted else "-",
                "；".join(f.texts) or "-", "；".join(f.flags) or "-"]))
        if len(plain) > max_figures:
            lines.append(f"（还有 {len(plain) - max_figures} 片没列）")
        # 合计只算这一段的（详图那几片的孔与门夹在详图那一段自己合计，2026-11-09 复核 reader-3；没有详图时就是全部）
        holes, clamps, complete = _totals_of(plain)
        tail = f"合计：孔 {holes} 个、门夹 {clamps} 个（每片的数乘数量）"
        if not complete:
            tail += "；有的片数量没认出来、按 1 片算的"
        lines.append(tail)
        lines.extend(self._detail_lines(max_figures))
        lines.extend("要注意：" + s for s in self.flags)
        return lines

    def _detail_lines(self, max_figures: int) -> list[str]:
        """加工图插件那种「一片一张详图」读出来的那几片（`detail_frames`）：自己一段，列名收件箱照「玻璃编号 / 宽 / 高 / 孔（个/片）/
        门夹（个/片）」认。宽、高、弯钢半径照图上印的（2026-11-09 复核约定 B）；孔与门夹是正面那一圈上数出来的，没数过的写「-」
        （2026-11-09 复核 reader-3）。一片都没认出、编号表上又有话要说（不在外框里、认不出是哪一片…）时只摆那几句原因。
        有一片认出了配置（`Figure.config`，2026-11-14）才多一列「玻璃配置」（收件箱照这个列名认产品明细）；一片都没认出的图逐字照旧。"""
        figs = [f for f in self.figures if f.detail is not None]
        notes = ["要注意：" + s for s in (getattr(self.details, "notes", None) or [])]
        if not figs:
            return notes
        with_cfg = any(f.config for f in figs)
        head = ["玻璃编号", "数量", "宽", "高", "弯钢半径"] + (["玻璃配置"] if with_cfg else []) + \
            ["形状", "孔（个/片）", "门夹（个/片）", "玻璃厚", "要注意的"]
        lines = [DETAIL_TITLE + "（程序按每一片外框里的编号表与尺寸标注读的，未经核对；宽、高、弯钢半径照图上印的数，"
                 "弯玻璃的宽是外面那一面的弧长；S 弧（几段半径不同的弧，或弧没标全）没有一个弯钢半径、宽空着、高照写；"
                 "孔与门夹按正面那一圈数，没数过的写「-」"
                 + ("；玻璃配置照图上写着的那几套认，按剖面厚度或同一排认不出的写「-」" if with_cfg else "") + "）】",
                 " | ".join(head)]
        for f in figs[:max_figures]:
            d = f.detail
            thick = "、".join(fmt_num(t, 2) for t in (getattr(d, "thickness", None) or [])[:3])
            radius = str(getattr(d, "radius_text", "") or "") or (f"R{fmt_num(f.radius)}" if f.radius else "")
            lines.append(" | ".join([
                f.glass_no or "-", str(f.qty) if f.qty is not None else "-",
                fmt_num(f.width) if f.width is not None else "-", fmt_num(f.height) if f.height is not None else "-",
                radius or "-"] + ([f.config or "-"] if with_cfg else []) + [f.shape or "-",
                str(f.holes) if f.counted else "-", str(f.clamps) if f.counted else "-", thick or "-",
                "；".join(f.flags) or "-"]))
        if len(figs) > max_figures:
            lines.append(f"（还有 {len(figs) - max_figures} 片没列）")
        if any(f.counted for f in figs):
            holes, clamps, complete = _totals_of([f for f in figs if f.counted])
            tail = f"合计：孔 {holes} 个、门夹 {clamps} 个（每片的数乘数量）"
            if not complete:
                tail += "；有的片数量没认出来、按 1 片算的"
            lines.append(tail)
        lines.extend(notes)
        return lines


    def _outline_lines(self, max_figures: int) -> list[str]:
        """矢量图纸 PDF 那条（`pdf_figures`）：只有轮廓、形状与尺寸，孔与门夹没数，那几列不摆。"""
        lines = [OUTLINE_TITLE + "（程序按轮廓与尺寸标注读的，未经核对；高、宽取挂在这一片上的竖向、横向标注里最大的那个，"
                 "弧长标注不算）】",
                 "玻璃编号 | 数量 | 高 | 宽 | 形状 | 要注意的"]
        for f in self.figures[:max_figures]:
            lines.append(" | ".join([
                f.glass_no or "-", str(f.qty) if f.qty is not None else "-",
                fmt_num(f.height) if f.height is not None else "-", fmt_num(f.width) if f.width is not None else "-",
                f.shape or "-", "；".join(f.flags) or "-"]))
        if len(self.figures) > max_figures:
            lines.append(f"（还有 {len(self.figures) - max_figures} 片没列）")
        lines.extend("要注意：" + s for s in self.flags)
        return lines


def _totals_of(figs) -> tuple[int, int, bool]:
    """(孔总数, 门夹总数, 每片数量都认出来了没有)——按每片数量乘出来；数量不明的按 1 片算。"""
    holes = clamps = 0
    complete = True
    for f in figs:
        q = f.qty if f.qty is not None else 1
        if f.qty is None and (f.holes or f.clamps):
            complete = False
        holes += f.holes * q
        clamps += f.clamps * q
    return holes, clamps, complete


def _open_flag(n: int) -> str:
    """「N 个像玻璃大小的轮廓闭合不上」那一句（`read_features` 写、`merge_details` 按详图框减掉之后重写，同一份字）。"""
    return f"{n} 个像玻璃大小的轮廓闭合不上（折断线或没画完），没数"


# ---------------------------------------------------------------- 几何

def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class _Nodes:
    """端点按 snap 归并成顶点。"""

    def __init__(self, snap: float):
        self.snap = max(float(snap), 1e-6)
        self.bins: dict[tuple[int, int], list[tuple[tuple[float, float], int]]] = defaultdict(list)
        self.pts: list[tuple[float, float]] = []

    def node(self, p: tuple[float, float]) -> int:
        bx, by = int(math.floor(p[0] / self.snap)), int(math.floor(p[1] / self.snap))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q, i in self.bins.get((bx + dx, by + dy), ()):
                    if _dist(p, q) <= self.snap:
                        return i
        i = len(self.pts)
        self.pts.append(p)
        self.bins[(bx, by)].append((p, i))
        return i


def _segments(layout):
    """(实体, 端点 a, 端点 b)：LINE 与 ARC。"""
    out = []
    for e in layout:
        t = e.dxftype()
        try:
            if t == "LINE":
                out.append((e, xy(e, e.dxf.start), xy(e, e.dxf.end)))
            elif t == "ARC":
                sp, ep = e.start_point, e.end_point
                out.append((e, (float(sp.x), float(sp.y)), (float(ep.x), float(ep.y))))
        except Exception:  # noqa: BLE001 - 坏实体跳过
            continue
    return out


def _components(segs, snap: float):
    nodes = _Nodes(snap)
    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_node: dict[int, list[int]] = defaultdict(list)
    ends: list[tuple[int, int]] = []
    for k, (_e, a, b) in enumerate(segs):
        na, nb = nodes.node(a), nodes.node(b)
        ends.append((na, nb))
        by_node[na].append(k)
        by_node[nb].append(k)
    for ks in by_node.values():
        for k in ks[1:]:
            parent[find(ks[0])] = find(k)
    comps: dict[int, list[int]] = defaultdict(list)
    for k in range(len(segs)):
        comps[find(k)].append(k)
    return nodes, ends, by_node, list(comps.values())


def _closed(ks: list[int], ends, by_node) -> bool:
    """每个顶点恰好接两段（简单闭合环）。"""
    seen = set()
    for k in ks:
        for n in ends[k]:
            if n in seen:
                continue
            seen.add(n)
            if len(by_node[n]) != 2:
                return False
    return True


def _component_shape(parts, clamp_r: float) -> str:
    """闭合轮廓是不是正放的矩形（2026-10-28 比对组组9：员工合同编号写「B-1；异形」「N-1；矩形」）。

    矩形 = 每条直线都是横平竖直的、每条圆弧都不大于门夹缺口的半径（`clamp_arc_max_r`，门夹、小圆角不算异形）；
    否则异形。斜放的矩形算异形（图纸上玻璃大样都是正放的，斜着画的多半真是异形）。"""
    for e, a, b in parts:
        t = e.dxftype()
        if t == "ARC":
            try:
                if float(e.dxf.radius) > clamp_r:
                    return "异形"
            except Exception:  # noqa: BLE001
                return "异形"
            continue
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if min(dx, dy) > 0.01 * max(dx, dy, 1e-9):
            return "异形"
    return "矩形"


def _arc_center(e) -> tuple[float, float]:
    return xy(e, e.dxf.center)


def _group_arcs(arcs, gap: float):
    groups: list[list] = []
    for a in arcs:
        c = _arc_center(a)
        for g in groups:
            if any(_dist(c, _arc_center(o)) <= gap for o in g):
                g.append(a)
                break
        else:
            groups.append([a])
    return groups


def _near_corner(c, box, frac: float) -> bool:
    x0, y0, x1, y1 = box
    reach = frac * max(1.0, min(x1 - x0, y1 - y0))
    return any(_dist(c, p) <= reach for p in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)))


def _inside(p, box, margin: float = 0.0) -> bool:
    return box[0] - margin <= p[0] <= box[2] + margin and box[1] - margin <= p[1] <= box[3] + margin


def _text_of(e) -> str:
    try:
        # MTEXT 走 `mtext_plain`：先解 LibreDWG 写的 \U+XXXX（2026-11-09 复核 critic-2），再剥格式码
        raw = mtext_plain(e) if e.dxftype() == "MTEXT" else strip_text_codes(str(e.dxf.text or ""))
    except Exception:  # noqa: BLE001
        return ""
    return " ".join(str(raw or "").split())


def _gap_to_box(p, box) -> float:
    dx = max(box[0] - p[0], 0.0, p[0] - box[2])
    dy = max(box[1] - p[1], 0.0, p[1] - box[3])
    return math.hypot(dx, dy)


def _natural(text: str) -> tuple:
    return tuple((0, int(t)) if t.isdigit() else (1, t.lower()) for t in re.split(r"(\d+)", text))


@dataclass
class _Loop:
    """一个闭合环：组成它的线段下标、包围盒、按顺序走一圈的点（拼不成时空着）。"""

    ks: list
    box: tuple
    poly: list
    fig: Figure | None = None


def _seg_points(seg) -> list:
    """一段线从它自己的起点走到终点的点（圆弧展开成几段）。"""
    e, a, b = seg
    if e.dxftype() != "ARC":
        return [a, b]
    from bll.dwg.dwg_faces import arc_points

    pts = arc_points(e)
    if len(pts) < 2:
        return [a, b]
    if _dist(pts[0], a) > _dist(pts[-1], a):
        pts.reverse()
    return pts


def _loop_polygon(ks: list, ends, segs, nodes) -> list:
    """闭合环按顺序走一圈的点。走不通（不该发生：每个顶点恰好接两段）回 []。"""
    at: dict = defaultdict(list)
    for k in ks:
        u, v = ends[k]
        at[u].append(k)
        at[v].append(k)
    k = ks[0]
    node = ends[k][0]
    poly: list = []
    seen: set = set()
    while k not in seen:
        seen.add(k)
        u, v = ends[k]
        pts = _seg_points(segs[k])
        if _dist(pts[0], nodes.pts[node]) > _dist(pts[-1], nodes.pts[node]):
            pts = list(reversed(pts))
        poly.extend(pts[:-1])
        node = v if u == node else u
        nxt = [j for j in at[node] if j != k]
        if not nxt:
            return []
        k = nxt[0]
    return poly if len(seen) == len(ks) and len(poly) >= 3 else []


def _in_loop(p, lp: _Loop) -> bool:
    if not lp.poly:
        return _inside(p, lp.box)
    return point_in_polygon(p[0], p[1], lp.poly)


def _box_area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _box_inside(inner, outer, tol: float = 1e-6) -> bool:
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1]
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol and _box_area(inner) < _box_area(outer))


def _inset_ok(outer, inner, limit: float) -> bool:
    """`inner` 在 `outer` 里、四边各往里缩不超过 `limit`（也不超过短边的 5%）：同一片玻璃画了两道线。"""
    if limit <= 0 or not _box_inside(inner, outer, tol=0.5):
        return False
    cap = min(limit, 0.05 * min(outer[2] - outer[0], outer[3] - outer[1]))
    insets = (inner[0] - outer[0], inner[1] - outer[1], outer[2] - inner[2], outer[3] - inner[3])
    return all(-0.5 <= d <= cap for d in insets)


def double_inners(boxes: list, limit: float) -> set:
    """同一片玻璃画成里外两道线（外圈是玻璃，里圈往里缩二三十毫米，是胶缝或可视线）：回里圈那几个的下标
    （2026-10-28 组4 北立面：B-XY-03 外圈 1954.7 × 2489、里圈 1907.1 × 2445，员工订货明细写 2489 × 1955）。
    外圈里只套着这一个里圈才算；套着别的就是一组玻璃的外框，不并。`pieces` 那条（多段线）同用这一份。"""
    drop: set = set()
    for k, outer in enumerate(boxes):
        inner = [j for j, b in enumerate(boxes) if j != k and _box_inside(b, outer, tol=0.5)]
        if len(inner) == 1 and _inset_ok(outer, boxes[inner[0]], limit):
            drop.add(inner[0])
    return drop


def _merge_double_outlines(loops: list, limit: float) -> None:
    drop = double_inners([lp.box for lp in loops], limit)
    loops[:] = [lp for k, lp in enumerate(loops) if k not in drop]


def _dashed_ids(layout, entities: list) -> set:
    """这几个实体里画出来是虚线、点划线的那几个（`id`）。"""
    from bll.dwg.dwg_faces import _dashed_names, _is_dashed  # noqa: PLC2701 - 同仓，虚线判据只此一处

    doc = getattr(layout, "doc", None)
    names = _dashed_names(doc)
    if not names:
        return set()
    out = set()
    for e in entities:
        try:
            if _is_dashed(e, doc, names):
                out.add(id(e))
        except Exception:  # noqa: BLE001
            continue
    return out


def _crossed(lp: _Loop, loose: list, dashed: set, open_boxes: list, double_max: float, tol: float) -> bool:
    """圈里有别的实线：两头都搭在圈上、中间在圈里的（把它切开了），或一头落在圈里的线加起来超过周长的一半（画满了线）。
    同一片的里圈（双线、断开了的那种）不算；虚线（副框、开启线、轴线）不算。"""
    if not lp.poly:
        return False
    poly = lp.poly
    box = lp.box
    perim = sum(_dist(poly[k], poly[(k + 1) % len(poly)]) for k in range(len(poly)))

    def edge_gap(q) -> float:
        best = float("inf")
        for k in range(len(poly)):
            a, b = poly[k], poly[(k + 1) % len(poly)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            n2 = dx * dx + dy * dy
            t = 0.0 if n2 <= 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / n2))
            best = min(best, _dist(q, (a[0] + dx * t, a[1] + dy * t)))
        return best

    def strictly_in(q) -> bool:
        return _inside(q, box) and point_in_polygon(q[0], q[1], poly) and edge_gap(q) > 2 * tol

    inner_boxes = [b for b in open_boxes if _inset_ok(box, b, double_max)]
    inner = 0.0
    for e, a, b in loose:
        if not (_inside(a, box, tol) or _inside(b, box, tol)):
            continue
        if any(_inside(a, ib, tol) and _inside(b, ib, tol) for ib in inner_boxes):
            continue                        # 同一片的里圈
        if id(e) in dashed:
            continue
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        if edge_gap(a) <= 2 * tol and edge_gap(b) <= 2 * tol and strictly_in(mid):
            return True                     # 两头搭在圈上、中间在圈里：把这一圈切开了
        if strictly_in(a) or strictly_in(b):
            inner += _dist(a, b)
            if inner > 0.5 * perim:
                return True
    return False


def _figures_from_faces(layout, texts: list, used_text: set, p: dict, label_re, qty_re, fig_re,
                        lo: float, hi: float) -> list:
    """还没认上的编号按拼出来的面认（`bll/dwg/dwg_faces`）。认上的编号、落在面里的块数与图号记进 `used_text`。"""
    left = [i for i, (_a, s) in enumerate(texts) if i not in used_text and label_re.match(s)]
    if not left:
        return []
    from bll.dwg import dwg_faces

    heights = _text_heights(layout)
    labels = [(i, texts[i][0], heights.get(texts[i], 0.0)) for i in left]
    others = [(a, s) for a, s in texts if not label_re.match(s)]
    every = [a for a, s in texts if label_re.match(s)]
    try:
        hits = dwg_faces.faces_for_labels(layout, labels, others, lo=lo, hi=hi, snap=float(p["snap"]),
                                          small_frac=float(p["face_small_curve_frac"]), all_labels=every)
    except Exception:  # noqa: BLE001 - 拼不出就算了，别拖累这一页别的片
        log.exception("features：%s 拼面失败", getattr(layout, "name", "?"))
        return []
    out: list = []
    for hit in hits:
        x0, y0, x1, y1 = hit.box
        f = Figure(glass_no=texts[hit.label][1], width=round(x1 - x0, 2), height=round(y1 - y0, 2),
                   space=str(layout.name), bbox=hit.box, shape=hit.shape, counted=False)
        used_text.add(hit.label)
        for k, (a, s) in enumerate(texts):
            if k in used_text or not _inside(a, hit.box) or not point_in_polygon(a[0], a[1], hit.poly):
                continue
            if qty_re.match(s):
                f.qty = int(qty_re.match(s).group(1)) if f.qty is None else f.qty
                used_text.add(k)
            elif fig_re.match(s):
                f.drawing_no = f.drawing_no or fig_re.match(s).group(1)
                used_text.add(k)
        f.flags.append("按线围出来的那一圈量的")
        out.append(f)
    return out


def _text_heights(layout) -> dict:
    """{(锚点, 字): 字高}：拼面那一步拿它挡画在格子里的料单表。"""
    out: dict = {}
    for e in layout:
        t = e.dxftype()
        if t not in ("TEXT", "MTEXT"):
            continue
        try:
            a = _anchor(e)
            s = _text_of(e)
            h = float(e.dxf.height if t == "TEXT" else e.dxf.char_height)
        except Exception:  # noqa: BLE001
            continue
        if a is not None and s:
            out[(a, s)] = h
    return out


# ---------------------------------------------------------------- 入口

def read_features(doc, *, params: dict | None = None) -> FeatureIndex:
    """一份 ezdxf Drawing → 每片玻璃的孔、门夹、外形。**不抛**：读不了的布局跳过。"""
    p = load_params(params)
    label_re = re.compile(str(p["label_pattern"]))
    qty_re = re.compile(str(p["qty_pattern"]))
    fig_re = re.compile(str(p["figure_pattern"]))
    lo, hi = float(p["min_outline"]), float(p["max_outline"])
    gap = float(p["clamp_group_gap"])
    out = FeatureIndex()
    for layout in doc.layouts:
        try:
            _read_layout(layout, out, p, label_re, qty_re, fig_re, lo, hi, gap)
        except Exception:  # noqa: BLE001 - 一个布局读坏了别拖累整张图
            log.exception("features：布局 %s 读坏了", getattr(layout, "name", "?"))
    out.figures.sort(key=lambda f: (_natural(f.glass_no or "~"), f.bbox[0], -f.bbox[1]))
    n = len(out.figures)
    if n:
        holes, clamps, _complete = out.totals()
        out.note = f"按轮廓数出 {n} 片的孔与门夹（孔 {holes} 个、门夹 {clamps} 个）"
    if out.skipped_open:
        out.flags.append(_open_flag(out.skipped_open))
    return out


def _read_layout(layout, out: FeatureIndex, p: dict, label_re, qty_re, fig_re, lo: float, hi: float, gap: float) -> None:
    segs = _segments(layout)
    if len(segs) < 3:
        return
    nodes, ends, by_node, comps = _components(segs, float(p["snap"]))
    circles = []
    dims = []
    texts = []
    for e in layout:
        t = e.dxftype()
        try:
            if t == "CIRCLE":
                circles.append((xy(e, e.dxf.center), float(e.dxf.radius)))
            elif t == "DIMENSION" and e.dxf.hasattr("actual_measurement") and e.dxf.hasattr("defpoint2") \
                    and e.dxf.hasattr("defpoint3"):
                p2, p3 = e.dxf.defpoint2, e.dxf.defpoint3
                dims.append(((float(p2.x), float(p2.y)), (float(p3.x), float(p3.y)), float(e.dxf.actual_measurement)))
            elif t in ("TEXT", "MTEXT"):
                a = _anchor(e)
                s = _text_of(e)
                if a is not None and s:
                    texts.append((a, s))
        except Exception:  # noqa: BLE001
            continue
    figures: list[Figure] = []
    used_text: set[int] = set()
    # 先收齐所有闭合环（与闭合不上、像玻璃大小的那几个）
    loops: list = []
    open_boxes: list = []
    for ks in comps:
        pts = [nodes.pts[n] for k in ks for n in ends[k]]
        x0, y0 = min(q[0] for q in pts), min(q[1] for q in pts)
        x1, y1 = max(q[0] for q in pts), max(q[1] for q in pts)
        w, h = x1 - x0, y1 - y0
        if w < lo or h < lo or w > hi or h > hi or len(ks) < 3:
            continue
        if not _closed(ks, ends, by_node):
            open_boxes.append((x0, y0, x1, y1))
            continue
        loops.append(_Loop(ks=ks, box=(x0, y0, x1, y1), poly=_loop_polygon(ks, ends, segs, nodes)))
    double_max = float(p["double_outline_mm"])
    closed_ks = {k for lp in loops for k in lp.ks}       # 并掉的里圈也是闭合环，下面不当「圈里的线」
    _merge_double_outlines(loops, double_max)
    # 闭合不上的那一圈是一片玻璃的里圈（双线画的、里圈断开了一处）：不算「闭合不上」
    counted_open = [b for b in open_boxes if not any(_inset_ok(lp.box, b, double_max) for lp in loops)]
    out.skipped_open += len(counted_open)
    out.open_boxes.extend((str(layout.name), b) for b in counted_open)
    for lp in loops:
        ks, box = lp.ks, lp.box
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        f = Figure(width=round(w, 2), height=round(h, 2), space=str(layout.name), bbox=box)
        f.shape = _component_shape([segs[k] for k in ks], float(p["clamp_arc_max_r"]))
        arcs = [segs[k][0] for k in ks if segs[k][0].dxftype() == "ARC"
                and float(segs[k][0].dxf.radius) <= float(p["clamp_arc_max_r"])]
        groups = _group_arcs(arcs, gap)
        clamp_centers = [_arc_center(a) for g in groups for a in g]
        off_corner = 0
        for g in groups:
            cx = sum(_arc_center(a)[0] for a in g) / len(g)
            cy = sum(_arc_center(a)[1] for a in g) / len(g)
            f.clamp_points.append((cx, cy))
            if not _near_corner((cx, cy), box, float(p["corner_frac"])):
                off_corner += 1
        f.clamps = len(groups)
        if off_corner:
            f.flags.append(f"{off_corner} 个缺口不在角上，也按门夹数了")
        dias: list[float] = []
        for c, r in circles:
            if not _inside(c, box, 1.0):
                continue
            if any(_dist(c, cc) <= gap for cc in clamp_centers):
                continue                      # 门夹里的那个孔
            f.holes += 1
            f.hole_points.append((float(c[0]), float(c[1])))
            d = round(2 * r, 1)
            if d not in dias:
                dias.append(d)
        f.hole_dias = sorted(dias)
        figures.append(f)
        lp.fig = f
    # 轮廓里的文字：每一条归**围着它的最里面那一圈**（2026-10-28 组4 北立面：整面幕墙的外框是一个 9372×12620 的闭合环，
    # 原先先到先得，B-XY-01～11 的编号全归了外框，B-XY-01 量成 9372×12620）。按轮廓本身的形状判在不在里面
    # （平行四边形的包围盒互相压着），轮廓拼不成多边形的退回按包围盒
    texts_in: dict = defaultdict(list)
    for i, (a, s) in enumerate(texts):
        holder = None
        for lp in loops:
            if lp.fig is None or not _inside(a, lp.box) or not _in_loop(a, lp):
                continue
            if holder is None or _box_area(lp.box) < _box_area(holder.box):
                holder = lp
        if holder is not None:
            texts_in[id(holder)].append(i)
    # 套着别的玻璃的大圈（立面的外框、一组玻璃的外轮廓）不是一片玻璃：套着带编号的、或套着两圈以上的，整个不要；
    # 它自己那几条编号（不在任何里圈里的）留给后面「外面最近」与拼面去认
    children: dict = defaultdict(list)
    for lp in loops:
        for other in loops:
            if other is lp or not _box_inside(other.box, lp.box):
                continue
            c = ((other.box[0] + other.box[2]) / 2.0, (other.box[1] + other.box[3]) / 2.0)
            if _in_loop(c, lp):
                children[id(lp)].append(other)
    labeled = {id(lp) for lp in loops if any(label_re.match(texts[i][1]) for i in texts_in[id(lp)])}
    frames = {id(lp) for lp in loops
              if len(children[id(lp)]) >= 2 or any(id(c) in labeled for c in children[id(lp)])}
    # 一圈里落了两个以上编号（分格画的外圈、一组玻璃的外轮廓），或圈里有别的实线把它切开、画满了线（料单表、图框里的小图）：
    # 不是一片玻璃，它的编号交给后面沿线走的那条路去认（`dwg_faces`）
    loose = [segs[k] for k in range(len(segs)) if k not in closed_ks]
    dashed = _dashed_ids(layout, [e for e, _a, _b in loose])
    tol = max(float(p["snap"]), 1.0)
    for lp in loops:
        if id(lp) in frames:
            continue
        if sum(1 for i in texts_in[id(lp)] if label_re.match(texts[i][1])) >= 2 or \
                (id(lp) in labeled and _crossed(lp, loose, dashed, open_boxes, double_max, tol)):
            frames.add(id(lp))
    for lp in loops:
        if id(lp) in frames:
            continue
        f = lp.fig
        for i in texts_in[id(lp)]:
            a, s = texts[i]
            if qty_re.match(s):
                f.qty = int(qty_re.match(s).group(1)) if f.qty is None else f.qty
            elif fig_re.match(s):
                f.drawing_no = f.drawing_no or fig_re.match(s).group(1)
            elif label_re.match(s):
                if f.glass_no and f.glass_no != s:
                    f.flags.append(f"轮廓里另有编号 {s}，没认")
                    continue
                f.glass_no = f.glass_no or s
            else:
                f.texts.append(s)
            used_text.add(i)
    # 带编号的玻璃里套着的没编号的小圈（挖缺、开孔画成的方框）：不另算一片，记在那一片上
    for lp in loops:
        if id(lp) in frames or not lp.fig.glass_no:
            continue
        inner = [c for c in children[id(lp)] if id(c) not in frames and not c.fig.glass_no]
        if inner:
            lp.fig.flags.append(f"轮廓里还画着 {len(inner)} 个闭合的圈（挖缺或别的线），没单算")
            frames.update(id(c) for c in inner)
    figures = [lp.fig for lp in loops if id(lp) not in frames]
    # 分格画的玻璃（共用边、丁字口，拼不成闭合环）：还没认上的编号，按拼出来的面认（`dwg_faces`）
    figures.extend(_figures_from_faces(layout, texts, used_text, p, label_re, qty_re, fig_re, lo, hi))
    # 外形标注：按两个定义点离哪一片最近挂，不小于那条边 dim_overall_frac 的才是外形；对不上按标注
    reach_dim = float(p["dim_reach"])
    frac = float(p["dim_overall_frac"])
    hs: dict[int, list[float]] = defaultdict(list)
    vs: dict[int, list[float]] = defaultdict(list)
    for a, b, m in dims:
        best = None
        for i, f in enumerate(figures):
            d = max(_gap_to_box(a, f.bbox), _gap_to_box(b, f.bbox))
            if d <= reach_dim and (best is None or d < best[0]):
                best = (d, i)
        if best is None:
            continue
        (hs if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else vs)[best[1]].append(m)
    for i, f in enumerate(figures):
        for name, got, side in (("宽", hs.get(i, []), f.width), ("高", vs.get(i, []), f.height)):
            cands = [m for m in got if side and m >= frac * side]
            if not cands:
                continue
            m = max(cands)
            if abs(m - side) > 1.0:
                f.flags.append(f"{name}按标注 {fmt_num(m)}（轮廓量出来 {fmt_num(side)}）")
                if name == "宽":
                    f.width = round(m, 2)
                else:
                    f.height = round(m, 2)
    # 轮廓里没有编号的：取外面最近的一条编号文字（不超过短边的 label_reach_frac）
    for f in figures:
        if f.glass_no:
            continue
        reach = float(p["label_reach_frac"]) * min(f.width or 0.0, f.height or 0.0)
        best = None
        for i, (a, s) in enumerate(texts):
            if i in used_text or not label_re.match(s):
                continue
            d = _gap_to_box(a, f.bbox)
            if d <= reach and (best is None or d < best[0]):
                best = (d, i, s)
        if best is not None:
            f.glass_no = best[2]
            used_text.add(best[1])
    out.figures.extend(figures)


def _within(box, frame, margin: float = 0.5) -> bool:
    return (box[0] >= frame[0] - margin and box[1] >= frame[1] - margin
            and box[2] <= frame[2] + margin and box[3] <= frame[3] + margin)


def _front_figure(d, inside: list) -> Figure | None:
    """详图框里按轮廓读出来的那几圈里，哪一圈是这一片的正面视图：包围盒和详图认出的正面那一圈（`d.bbox`）对得上的那一个；
    详图没找到正面那一圈（平行四边形的栏板）、框里又只有一圈像玻璃大小的，就是它。分不出回 None。"""
    # 外框本身画成了线、被当成一圈轮廓的（外框炸成四条 LINE）不是正面视图
    inside = [f for f in inside if not all(abs(a - b) <= 2.0 for a, b in zip(f.bbox, d.frame))]
    if not inside:
        return None
    if tuple(d.bbox) != tuple(d.frame):
        hit = [f for f in inside if all(abs(a - b) <= 2.0 for a, b in zip(f.bbox, d.bbox))]
        if len(hit) == 1:
            return hit[0]
        if hit:
            return max(hit, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
    return inside[0] if len(inside) == 1 else None


def merge_details(index: FeatureIndex | None, details) -> FeatureIndex | None:
    """把「一片一张详图」读出来的每一片（`detail_frames.DetailIndex`）并进轮廓那一份（2026-11-09 武清）。

    详图框里按轮廓读出来的那几圈（正面视图、A-A / B-B 剖面）拿掉——它们没有编号、量的是同一片玻璃，留着就是一片算三次；
    每一片换成一个带编号的 `Figure`（宽高、弯钢半径照详图读的）。**正面那一圈上原本数出来的孔与门夹跟过来**
    （`holes` / `hole_dias` / `clamps` / 位置，`counted=True`；形状照这边的判法——门夹那几条小弧不算异形，2026-11-09 复核 reader-3：
    原先连轮廓一起删掉，点支式栏杆、门玻璃上的孔与门夹从清单和合同的附加计费里静默消失）；对不上正面那一圈的才 `counted=False`。
    **框里另有别的带编号的玻璃**（编号不是小表上这一个）时这一框不是「一片一张」的详图（图幅外框套着几片玻璃、角上的小表是材料表
    或图签，2026-11-09 复核 reader-1：原先把框里读对的玻璃全删了、换成一片拿整面立面总宽当宽的假的）：这一片不认、从
    `details.pieces` 里拿掉（出表那一路直接读它）、`details.notes` 记一句，框里那几片照留。**正面那一圈本身不算外人**——
    正面视图里写着的节点代号（JD-01、DY-1）被这边当成了它的编号（2026-11-09 第二轮复核）；框里不带编号、却画着两片以上玻璃大小
    轮廓的图幅，`detail_frames` 那一层自己就不认（同一轮）。
    落在详图框里的那几个闭合不上的轮廓（剖面、框线）从「N 个像玻璃大小的轮廓闭合不上」里减掉（2026-11-09 复核 reader-13）。
    认出了编号表、一片都没按详图读：`index.details` 照样挂上，原因进清单（2026-11-09 复核 reader-11）。
    没有编号表（`details` 空）原样返回，别的图纸逐字节不变。"""
    pieces = list(getattr(details, "pieces", None) or [])
    if not pieces:
        if index is not None and details is not None and getattr(details, "notes", None):
            index.details = details
        return index
    if index is None:
        index = FeatureIndex()
    kept: list = []
    dropped: list = []
    taken: set = set()
    merged: list[Figure] = []
    for d in pieces:
        inside = [f for f in index.figures if f.space == d.space and _within(f.bbox, d.frame)]
        front = _front_figure(d, inside)
        # 正面那一圈自己带的「编号」不算外人：正面视图里写的节点代号、大样号（JD-01、DY-1）会被轮廓那边当成这一圈的编号
        # （2026-11-09 第二轮复核：原先整片丢掉、换成一片假的 JD-01）。正面视图以外另有带别的编号的闭合轮廓才算
        # 表头只是光秃秃的「编号」（图签、材料表也这么写）时正面那一圈不豁免：它自己带着别的编号就不是这张表的那一片
        # （2026-11-09 第三轮复核：原先图幅里一片 BL-101 被改名成图签上的 XM-2026-01）
        foreign = [f for f in inside if (f is not front or not getattr(d, "specific_header", True))
                   and str(f.glass_no or "").strip() and norm_no(f.glass_no) != norm_no(d.glass_no)]
        if foreign:
            dropped.append((d, foreign))
            continue
        kept.append(d)
        taken.update(id(f) for f in inside)
        fig = Figure(glass_no=d.glass_no, qty=d.qty, width=d.width, height=d.height, shape=d.shape, space=d.space,
                     bbox=d.bbox, flags=list(d.flags), counted=False, radius=d.radius, curved=d.curved, detail=d)
        if front is not None:
            fig.holes, fig.hole_dias, fig.clamps = front.holes, list(front.hole_dias), front.clamps
            fig.hole_points, fig.clamp_points = list(front.hole_points), list(front.clamp_points)
            fig.counted = front.counted
            fig.texts = list(front.texts)
            if front.shape:
                fig.shape = front.shape
            # 轮廓那边量宽高的几句不要（宽高照详图的标注），孔与门夹那几句留着
            fig.flags.extend(s for s in front.flags if not s.startswith(("宽按标注", "高按标注")))
        merged.append(fig)
    if dropped:
        details.pieces = kept
        others = "、".join(dict.fromkeys(str(f.glass_no) for _d, fs in dropped for f in fs))
        nos = "、".join(d.glass_no for d, _fs in dropped)
        # 句子以「，没按详图读。」收尾（`drawings._pieces_said` 接在「没按加工详图读：」后面时去掉它，别说两遍）
        details.notes.append(f"有 {len(dropped)} 个外框（编号表写着 {nos}）里另有带编号的玻璃（{others}），"
                             "不是一片一张的详图，没按详图读。")
    index.details = details
    if not kept:
        return index
    index.figures = [f for f in index.figures if id(f) not in taken] + merged
    index.figures.sort(key=lambda f: (_natural(f.glass_no or "~"), f.bbox[0], -f.bbox[1]))
    # 详图框里的剖面、框线闭合不上的那几个，不算「像玻璃大小的轮廓闭合不上」
    inside_open = [ob for ob in index.open_boxes if any(ob[0] == d.space and _within(ob[1], d.frame) for d in kept)]
    if inside_open:
        old = _open_flag(index.skipped_open)
        index.skipped_open = max(0, index.skipped_open - len(inside_open))
        index.open_boxes = [ob for ob in index.open_boxes if ob not in inside_open]
        index.flags = [f for f in index.flags if f != old]
        if index.skipped_open:
            index.flags.append(_open_flag(index.skipped_open))
    said = f"按每一片外框里的编号表读出 {len(kept)} 片加工详图"
    counted = [f for f in merged if f.counted]
    if counted:
        holes, clamps, _complete = _totals_of(counted)
        if holes or clamps:
            said += f"（孔 {holes} 个、门夹 {clamps} 个）"
    plain = [f for f in index.figures if f.detail is None]
    if plain:
        holes, clamps, _complete = _totals_of(plain)
        said = f"按轮廓数出 {len(plain)} 片的孔与门夹（孔 {holes} 个、门夹 {clamps} 个）；{said}"
    index.note = said
    return index


def norm_no(no: str) -> str:
    """编号对得上的判据：去空白、全角短横归一、不分大小写。"""
    return re.sub(r"\s+", "", str(no or "")).replace("－", "-").replace("—", "-").casefold()
