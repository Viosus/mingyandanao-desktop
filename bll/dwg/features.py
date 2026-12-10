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

**2026-11-16 补的**（用户：「没法读出 CAD 文件里面的半径直径弧长等内容，需要对于圆形、椭圆形、梯形、平行四边形等形状进行读取上的
加强」「很多时候其实是具体尺寸标注没识别到，比如 R3340 就是 Radius 3340mm」）：
- **具体是什么形、关键尺寸多少**（`bll/dwg/shapes`）：每一圈轮廓除了「矩形 / 异形」另给 `kind`（圆形、梯形、平行四边形、拱形、
  圆角矩形…）与 `shape_text`（「上底 800、下底 1200、高 1500…」「弧边 R600（弧长…、弦长…、拱高…）」），图上量的；
- **圆（CIRCLE）、整个椭圆（ELLIPSE）、闭合样条也能是一片玻璃**：里面写着编号（而且比编号的字大得多，索引圈、轴号圈不算），
  或图上给它标了直径 / 半径 / 对得上的线性标注；落在别的玻璃里的圆照旧是孔；比轮廓还大的圆不再当孔
  （图签里圆套三角的徽标原先数成「一片 231×200 的玻璃、一个 Ø533 的孔」）；
- **带弧边的轮廓，外接框连拱出去的那一截一起算**（原先只按端点算：拱形玻璃的高少一截拱高，弯玻璃的平面那一圈被当成 10 毫米高的符号扔掉）；
  椭圆弧、样条接在线头上围成的一圈也认（只接在原来闭合不上的线头上，原来闭合的环一个不动）；
- **半径 / 直径 / 弧长 / 角度标注**与图上写成字的「R3340」「Ø1200」「弧长 1570」读成这一片的 `curve_dims`（照图上印的字）：
  按圆心与半径配轮廓上的弧，配不上的挂给最近的那一片（`dim_reach` 内），都挂不上的进 `FeatureIndex.loose_dims`、清单里单列；
  「R800」这种字**不再当成玻璃编号**（原先它像编号，被认成一片只有编号的玻璃）；
- 往外凸、和两条边相切的 90° 小圆弧是**圆角**，不是门夹（圆角矩形原先数成 4 个门夹）；
- **没写编号的闭合多段线**有凭据也算一片（`_polyline_figures`）：有一条线性标注量的正是它的宽或高、图上给它的弧标了半径 / 直径 / 弧长、
  或里面写着「名字=N件」（名字当编号）。整个换成字的标注（「宽度（W）」）不算凭据；到最后还是没编号、没孔、没字的光矩形不列；
- **斜着量的对齐标注不当宽高**（`_dim_axis`：平行四边形斜边上的 2497.03 原先顶掉了高 2489.02），量的正是异形片某一条边的标注
  也不顶总宽 / 总高（`Figure.side_lens`）；
- **弯玻璃的平面照弯玻璃写**（`settle_bent_plan`）：同心的内外两条弧围成的扇环形、内外半径差是玻璃的厚（`bent_plan_thick_mm`，
  缺省 3～120 毫米）的，弯钢半径 = 外面那一面的半径（`Figure.radius`、`curved`）、宽 = 外面那一面的弧长、高在这一圈上看不出（空着）
  ——同加工图详图那一层（`detail_frames`）与员工尺寸表的口径。原先照外接框写宽高（90° 的平面量成 1414×303），转合同时会被当成
  这一片的宽高填进去；外接框上的线性标注不顶它的宽高。内外半径差更大的是一片扇环形的平板玻璃（弧形雨棚板），照外接框。
  转合同那一步（`ai_form._apply_drawing_features`）把读出的弯钢半径写在编号下一行「R1000」。

**不读的、说在明处**：孔与门夹在 LINE / ARC 的闭合环与上面那种没编号的多段线上数（写了编号的多段线走 `pieces` / `dwg_faces`，不数）；
折断线画的「省略中段」轮廓闭合不上，这一片认不出；只有图没有编号的轮廓照列（编号空着）。
真实样本只有电动门这一份（7 张图 32 个圆 16 条弧），别的绘图室的画法没验过——产出恒「未经核对」。
"""
from __future__ import annotations

import contextvars
import logging
import math
import re
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field

from bll.dwg import shapes
from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor as _anchor
from bll.dwg.geom import dwg_params, flip, point_in_polygon, xy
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
    # 外形标注两头要落在这一片相对的两条边上：每一头离边不超过 dim_edge_tol_mm 毫米或那条边的 dim_edge_tol_ratio（取大的）。
    # 2026-11-28 北创鱼缸那份：孔位的连续标注从底边量到最上面那个孔（1231，边长 1316 的九成多），原先被当成了外形高；
    # 电动门 py-8A 那条外形标注一头在底边上方 37，照样算
    "dim_edge_tol_mm": 50.0,
    "dim_edge_tol_ratio": 0.03,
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
    # —— 2026-11-16：圆 / 椭圆也是一片玻璃，半径、直径、弧长 ——
    # 圆（CIRCLE）、椭圆（ELLIPSE）、闭合样条里写着编号时，它的短边至少是那条编号字高的这么多倍才当一片玻璃
    # （索引圈、轴号圈里的字几乎占满整个圈）
    "round_min_text_ratio": 4.0,
    # 孔的直径不超过轮廓短边的这个比例；更大的圆不当孔（图签里圆套三角的徽标：圆比三角还大）
    "hole_max_frac": 0.8,
    # 圆形玻璃里画着的同心圆：半径不小于外圆的这个比例算边线 / 可视线（间隔条内口、飞边线），不当孔
    "ring_inner_frac": 0.6,
    # 半径 / 直径 / 弧长标注配轮廓上的弧：圆心、半径各差不超过这么多毫米或半径的这个比例（取大的）
    "radius_tol_mm": 1.0,
    "radius_tol_ratio": 0.002,
    # 图上写成字的尺寸（「R3340」就是半径 3340）：「名字|正则」。整条文字按顿号、逗号、分号拆开后，每一截都对得上其中一条才算；
    # 算的那几截读成这一片的半径 / 直径 / 弧长，**不再当玻璃编号**
    "curve_note_patterns": [
        r"半径|^S?[Rr]\s*[=＝:：]?\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
        r"半径|^(?:外|内)?半径\s*[=＝:：为]?\s*R?\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
        r"直径|^(?:[ΦφØ⌀∅]|直径\s*[=＝:：为]?\s*[ΦφØ⌀∅]?)\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
        r"弧长|^(?:外|内)?弧长\s*[=＝:：为]?\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
        r"弦长|^弦长\s*[=＝:：为]?\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
        r"拱高|^拱高\s*[=＝:：为]?\s*\d+(?:\.\d+)?\s*(?:mm|MM|毫米)?$",
    ],
    # 弯玻璃的平面（同心的内外两条弧围成的扇环形）：内外半径差在这个范围里（毫米，玻璃的总厚）才当弯玻璃——
    # 弯钢半径取外面那一面、宽取外面那一面的弧长、高在这一圈上看不出（同加工图详图那一层的口径）；
    # 差得更多的是一片扇环形的平板玻璃，照外接框写宽高
    "bent_plan_thick_mm": [3.0, 120.0],
    # 弯玻璃的立面（画的是弦长）配它的平面：立面的宽与平面外面那一面的弦长差在这个比例以内（也不超过 bent_pair_mm 毫米取大的），
    # 离得不超过两者里最大那条边的 bent_pair_reach 倍，算同一片（2026-11-28 哈尔滨两张：立面 1125.27、平面外弦 1124.85）
    "bent_pair_ratio": 0.005,
    "bent_pair_mm": 1.0,
    "bent_pair_reach": 2.0,
    # 写在一片里的「名字=数量」「名字：数量」（「M3弧型=1件」「感应门固定玻璃：4块」）：这一片没有编号时，名字当它的编号、
    # 数量照它。名字是下面那几个词、或以两个字以上的那几个词结尾（「门窗数量：1樘」）的不算
    "title_pattern": r"^(?P<no>[^=＝:：|]{1,16}?)\s*[=＝:：]\s*(?P<qty>\d+)\s*[件块片樘]$",
    "title_stop_words": ["数量", "合计", "共计", "总计", "小计", "共", "总数", "规格", "编号", "备注", "名称", "品名"],
    # 「名字=N件」写在一片的正下方或正上方、离得比 dim_reach 远时（PRADA 那份：字高 150、离片的底边约 700）：字的横向中点落在
    # 这一片的横向范围里、上下离它不超过这么多个字高，算这一片的（2026-11-28）
    "title_reach_h": 8.0,
    # 没写编号、也没标外形尺寸的闭合多段线：里面**同时**有一句像玻璃配置的字（这一条正则，search）和至少两个孔，也算一片
    # （2026-11-28 北创鱼缸那份：两块板各写「19mm白玻」「15+瓷白+15双超白夹胶」、各一排孔，没编号也没外形标注）。
    # 光有配置那句不算：画出来的图框里也写着「玻璃配置为…」
    "config_text_pattern": r"\d+(?:\.\d+)?\s*(?:mm|MM|毫米|厘|[Cc])?.{0,12}?(?:玻|钢化|夹胶|夹层|中空|超白|Low-?[Ee]|PVB|SGP)",
    "config_text_max_chars": 40,
}

#: 以前随包发过、现在改了缺省的那几格（`geom.dwg_params` 的 legacy）：装机那天铺出来的 dwg.yaml 里还是老值，当没写过
_LEGACY: dict = {
    "title_pattern": [r"^(?P<no>[^=＝:：|]{1,16}?)\s*[=＝]\s*(?P<qty>\d+)\s*[件块片樘]$"],
    "title_stop_words": [["数量", "合计", "共计", "总计", "小计", "共", "总数"]],
}

#: 图上数出来的清单那一段的标题（第二层转换的骨架按它认；`drawing_brief._skeleton_of` 截的是散文字标题之前的一切）
FEATURES_TITLE = "【图上数出来的孔与门夹"
#: 矢量图纸 PDF 上读出的每一片（`pdf_figures`，2026-10-28 比对组组9）那一段的标题
OUTLINE_TITLE = "【程序从图纸上读出的每一片玻璃"
#: 加工图插件那种「一片一张详图」读出的每一片（`detail_frames`，2026-11-09 武清）那一段的标题
DETAIL_TITLE = "【加工图上每一片的编号表与尺寸标注"
#: 图上标的半径 / 直径 / 弧长里没挂到哪一片上的那一段的标题（2026-11-16）
LOOSE_TITLE = "【图上别处标的半径、直径、弧长"
#: 清单里多出来的两列的列名（有一片认出了具体形状、或标了半径直径弧长才摆；图纸清单 xlsx 同名）
SHAPE_COLUMN = "具体形状与尺寸（图上量的）"
CURVE_COLUMN = "半径直径弧长（图上标的）"


def load_params(overrides: dict | None = None) -> dict:
    return dwg_params("features", _DEFAULTS, overrides, legacy=_LEGACY)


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
    #: 具体是什么形（圆形 / 椭圆形 / 梯形 / 平行四边形 / 拱形 / 圆角矩形…，`bll/dwg/shapes`，2026-11-16）；认不出空着。
    #: `shape` 照旧只有「矩形」「异形」两种（转合同编号后面接的、收件箱「是否异形」看的都是它）
    kind: str = ""
    #: 这种形状的关键尺寸，**图上量的**：「直径 3250、半径 1625」「上底 800、下底 1200、高 1500、左腰 …」
    #: 「弧边 R600（弧长 1884.96、弦长 1200、拱高 600）」。正放的矩形空着（宽、高那两格就是）
    shape_text: str = ""
    #: 图上给这一片**标的**半径、直径、弧长、角度：标注印的字（「R3340」「Ø1200」「弧长 1570.8」）与写成文字的那几条，
    #: 照图上的先后、不重复。量的（`shape_text`）与标的两样都摆，不互相顶
    curve_dims: list[str] = field(default_factory=list)
    #: 轮廓上每条弧边（与整圆）的 (圆心 x, 圆心 y, 半径)：配半径 / 直径 / 弧长标注用
    arc_marks: list = field(default_factory=list, repr=False)
    #: 矢量图纸 PDF 上这一圈各条弧边按比例量的半径（毫米，约数；没定比例是空的）——那条路不记圆心，只记半径
    arc_radii: list = field(default_factory=list, repr=False)
    #: 异形轮廓每条直边的长：量的正是其中一条边的标注（平行四边形的底边 1200），不是这一片的总宽 / 总高
    side_lens: list = field(default_factory=list, repr=False)
    #: 这一圈是扇环形时的 (外半径, 内外半径差, 外面那一面的弧长)：`settle_bent_plan` 按它判是不是弯玻璃的平面
    ring: tuple | None = field(default=None, repr=False)
    #: 异形片贴着外接框的几条边：宽1、宽2…、高1、高2…（2026-11-24 用户：「异形玻璃的宽高不能只显示一个」，`shapes.side_values`）。
    #: 只有一个值的（矩形、梯形的高）空着——照旧一个宽一个高；最大的那个恒等于 `width` / `height`。取值走 `side_lists`
    box_widths: list = field(default_factory=list)
    box_heights: list = field(default_factory=list)
    #: 量出来的贴外框的横边、竖边（`shapes.box_sides`），定了宽高之后才算成上面两格
    side_runs: tuple | None = field(default=None, repr=False)
    #: 立面配上了它的弯玻璃平面（`pair_bent_plans`，2026-11-28 哈尔滨两张）：(立面量的宽 = 弦长, 平面的外弧长)。
    #: 这时 `width` 已经换成外弧长、`radius` 是外面那一面的半径
    unrolled: tuple | None = field(default=None, repr=False)
    #: 这一圈上每条圆弧 (半径, 弧长)（`_apply_shape` 记的）：平面画成带弧边的异形、立面已经画成展开宽时，按弧长配立面
    arc_lens: list = field(default_factory=list, repr=False)

    def edge_radii(self) -> list[float]:
        """这一圈轮廓上各条弧边的半径（圆形玻璃是它自己的半径）。转合同时用：编号下面写的「R3340」正是其中一条的，
        说的就是这一片平板玻璃的外形、不是弯钢半径（`ai_form._drop_edge_radius`，2026-11-17）。"""
        return [float(m[2]) for m in self.arc_marks] + [float(r) for r in self.arc_radii]

    @property
    def shape_cell(self) -> str:
        """清单里「具体形状与尺寸」那一格：「梯形：上底 800、下底 1200…」；正放的矩形、认不出的回空串。"""
        if not self.kind or self.kind == "矩形":
            return ""
        return f"{self.kind}：{self.shape_text}" if self.shape_text else self.kind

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
    #: 图上标的半径 / 直径 / 弧长 / 角度里**没挂到哪一片上**的那几条：(布局名, (x, y), 字)。清单里单列一段，
    #: 一片玻璃都没认出来的图也照摆（2026-11-16：标注上的「R3340」原先哪儿都读不到）
    loose_dims: list = field(default_factory=list)
    #: 写成「名字=N件」、哪一片都没挂上的那几条：(布局名, (x, y), 名字, 块数)。玻璃清单照它单列（只有名字与块数，
    #: `pieces.merge_features`，2026-11-28 PRADA 那份：大门左侧玻 / 大门右侧玻只写了名字、图上没认出轮廓）
    loose_titles: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.figures)

    def totals(self) -> tuple[int, int, bool]:
        """(孔总数, 门夹总数, 每片数量都认出来了没有)——按每片数量乘出来；数量不明的按 1 片算并说出来。"""
        return _totals_of(self.figures)

    def digest_lines(self, *, max_figures: int = 400) -> list[str]:
        if not self.figures:
            # 认出了编号表、一片都没按详图读：只剩那几句原因（没有就是空的，2026-11-09 复核 reader-11）
            return self._detail_lines(max_figures) + self._loose_lines()
        if not self.counted:
            return self._outline_lines(max_figures)
        plain = [f for f in self.figures if f.detail is None]
        if not plain:
            # 整张图都是「一片一张」的详图（2026-11-09 武清）：只摆那一段，不摆一张空的孔与门夹表
            return self._detail_lines(max_figures) + ["要注意：" + s for s in self.flags] + self._loose_lines()
        # 有一片认出了具体的形状、或图上给它标了半径 / 直径 / 弧长，才多两列（2026-11-16）；全是矩形又没这类标注的图逐字照旧
        rich = any(f.shape_cell or f.curve_dims for f in plain)
        sided = sides_on() and has_sides(plain)
        lines = [FEATURES_TITLE + "（程序按轮廓里的圆与角上的缺口数的，未经核对；孔径按圆的直径"
                 + ("；具体形状与尺寸是程序按轮廓量的，半径直径弧长是图上标注印的字与图上写的字——"
                    "和这一片轮廓的弧边对得上的半径说的是平板玻璃的外形，不是弯钢半径，弯玻璃在「要注意的」里写着" if rich else "")
                 + "）】",
                 "玻璃编号 | 图号 | 数量 | 宽 | 高 | 形状 | "
                 + (f"{SHAPE_COLUMN} | {CURVE_COLUMN} | " if rich else "")
                 + "孔（个/片） | 孔径 | 门夹（个/片） | 轮廓里的文字 | "
                 + (" | ".join(SIDES_COLUMNS) + " | " if sided else "") + "要注意的"]
        for f in plain[:max_figures]:
            lines.append(" | ".join([
                f.glass_no or "-", f"图{f.drawing_no}" if f.drawing_no else "-",
                str(f.qty) if f.qty is not None else "-",
                fmt_num(f.width) if f.width is not None else "-", fmt_num(f.height) if f.height is not None else "-",
                f.shape or "-"]
                + ([f.shape_cell or "-", "、".join(f.curve_dims) or "-"] if rich else [])
                + [str(f.holes) if f.counted else "-", "、".join(f"Ø{fmt_num(d)}" for d in f.hole_dias) or "-",
                str(f.clamps) if f.counted else "-",
                "；".join(f.texts) or "-"]
                + ([x or "-" for x in sides_text(f)] if sided else [])
                + ["；".join(f.flags) or "-"]))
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
        lines.extend(self._loose_lines())
        return lines

    def _loose_lines(self, limit: int = 40) -> list[str]:
        """图上标的半径 / 直径 / 弧长里没挂到哪一片上的：单列一段（同一个字出现几处的写「（N 处）」）。没有回 []。"""
        if not self.loose_dims:
            return []
        seen: dict = {}
        for _space, _pos, text in self.loose_dims:
            seen[text] = seen.get(text, 0) + 1
        shown = [t if n == 1 else f"{t}（{n} 处）" for t, n in list(seen.items())[:limit]]
        more = f"…另有 {len(seen) - limit} 种" if len(seen) > limit else ""
        return [LOOSE_TITLE + "（没挂到哪一片玻璃上，照图上印的字，未经核对）】", "、".join(shown) + more]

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
        sided = sides_on() and has_sides(f.detail for f in figs)
        head = ["玻璃编号", "数量", "宽", "高", "弯钢半径"] + (["玻璃配置"] if with_cfg else []) + \
            ["形状", "孔（个/片）", "门夹（个/片）", "玻璃厚"] + (list(SIDES_COLUMNS) if sided else []) + ["要注意的"]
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
                str(f.holes) if f.counted else "-", str(f.clamps) if f.counted else "-", thick or "-"]
                + ([x or "-" for x in sides_text(d)] if sided else [])
                + ["；".join(f.flags) or "-"]))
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
        """矢量图纸 PDF 那条（`pdf_figures`）：只有轮廓、形状与尺寸，孔与门夹没数，那几列不摆。
        有一片认出了具体的形状、或图上给它标了半径 / 直径 / 弧长，才多两列（2026-11-16，同 DWG 那一张）；没有的图逐字照旧。
        PDF 上「具体形状与尺寸」是**按图上的比例量的、取整到毫米**（弧越平，半径越是约数），标题里说明。"""
        rich = any(f.shape_cell or f.curve_dims for f in self.figures)
        sided = sides_on() and has_sides(self.figures)
        lines = [OUTLINE_TITLE + "（程序按轮廓与尺寸标注读的，未经核对；高、宽取挂在这一片上的竖向、横向标注里最大的那个，"
                 "弧长标注不算"
                 + ("；具体形状与尺寸是程序按图上的比例量的约数（取整到毫米），半径直径弧长是图上标的字与核得上的弧长标注——"
                    "和这一片轮廓的弧边对得上的半径说的是平板玻璃的外形，不是弯钢半径"
                    if rich else "") + "）】",
                 "玻璃编号 | 数量 | 高 | 宽 | 形状 | "
                 + (f"{SHAPE_COLUMN} | {CURVE_COLUMN} | " if rich else "")
                 + (" | ".join(SIDES_COLUMNS) + " | " if sided else "") + "要注意的"]
        for f in self.figures[:max_figures]:
            lines.append(" | ".join([
                f.glass_no or "-", str(f.qty) if f.qty is not None else "-",
                fmt_num(f.height) if f.height is not None else "-", fmt_num(f.width) if f.width is not None else "-",
                f.shape or "-"]
                + ([f.shape_cell or "-", "、".join(f.curve_dims) or "-"] if rich else [])
                + ([x or "-" for x in sides_text(f)] if sided else [])
                + ["；".join(f.flags) or "-"]))
        if len(self.figures) > max_figures:
            lines.append(f"（还有 {len(self.figures) - max_figures} 片没列）")
        lines.extend("要注意：" + s for s in self.flags)
        lines.extend(self._loose_lines())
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

    def find(self, p: tuple[float, float]) -> int | None:
        """已经有的顶点里离 p 不超过 snap 的那一个；没有回 None（不新建）。"""
        bx, by = int(math.floor(p[0] / self.snap)), int(math.floor(p[1] / self.snap))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q, i in self.bins.get((bx + dx, by + dy), ()):
                    if _dist(p, q) <= self.snap:
                        return i
        return None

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


def _curve_points(e) -> list:
    """椭圆弧 / 样条从头到尾经过的点（WCS）。取不出回 []。"""
    t = e.dxftype()
    try:
        if t == "ELLIPSE":
            c = e.dxf.center
            return shapes.ellipse_points((c.x, c.y), (e.dxf.major_axis.x, e.dxf.major_axis.y), float(e.dxf.ratio),
                                         float(e.dxf.start_param), float(e.dxf.end_param), flip_x=flip(e))
        if t == "SPLINE":
            pts = [(float(q[0]), float(q[1])) for q in e.flattening(max(1.0, _SPLINE_SAG))]
            return pts if len(pts) <= _SPLINE_MAX_POINTS else pts[::max(1, len(pts) // _SPLINE_MAX_POINTS)] + [pts[-1]]
    except Exception:  # noqa: BLE001 - 坏曲线：当没有
        return []
    return []


#: 样条展开成折线的弦高（mm）与一条样条最多留几个点
_SPLINE_SAG = 1.0
_SPLINE_MAX_POINTS = 400


def _is_full_ellipse(e) -> bool:
    try:
        span = (float(e.dxf.end_param) - float(e.dxf.start_param)) % (2 * math.pi)
    except Exception:  # noqa: BLE001
        return False
    return span <= 1e-6 or span >= 2 * math.pi - 1e-6


def _curve_segments(layout):
    """(实体, 端点 a, 端点 b)：椭圆弧（不是整个椭圆的）与不闭合的样条。只拿来接原来闭合不上的线头（见 `_components`）。"""
    out = []
    for e in layout:
        t = e.dxftype()
        try:
            if t == "ELLIPSE":
                if _is_full_ellipse(e):
                    continue
            elif t == "SPLINE":
                if e.closed:
                    continue
            else:
                continue
            pts = _curve_points(e)
            if len(pts) >= 2 and _dist(pts[0], pts[-1]) > 1e-6:
                out.append((e, pts[0], pts[-1]))
        except Exception:  # noqa: BLE001
            continue
    return out


def _components(segs, snap: float, curves=()):
    """端点相接的线连成一个个连通分量。回 (顶点表, 每段的两个顶点, 顶点 → 接着的段, 分量, 全部的段)。

    `curves`（椭圆弧、样条）**只接在原来的线头上**：两头都落在只接着一段 LINE / ARC 的顶点上才算进来——原来就闭合的环
    （每个顶点恰好接两段）一个顶点都不碰，所以加进曲线不会让哪一片原来读得出的玻璃读不出（2026-11-16）。"""
    nodes = _Nodes(snap)
    by_node: dict[int, list[int]] = defaultdict(list)
    ends: list[tuple[int, int]] = []
    segs = list(segs)
    for k, (_e, a, b) in enumerate(segs):
        na, nb = nodes.node(a), nodes.node(b)
        ends.append((na, nb))
        by_node[na].append(k)
        by_node[nb].append(k)
    if curves:
        loose_ends = {n for n, ks in by_node.items() if len(ks) == 1}
        for seg in curves:
            na, nb = nodes.find(seg[1]), nodes.find(seg[2])
            if na is None or nb is None or na == nb or na not in loose_ends or nb not in loose_ends:
                continue
            loose_ends.discard(na)
            loose_ends.discard(nb)
            k = len(segs)
            segs.append(seg)
            ends.append((na, nb))
            by_node[na].append(k)
            by_node[nb].append(k)
    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for ks in by_node.values():
        for k in ks[1:]:
            parent[find(ks[0])] = find(k)
    comps: dict[int, list[int]] = defaultdict(list)
    for k in range(len(segs)):
        comps[find(k)].append(k)
    return nodes, ends, by_node, list(comps.values()), segs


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
        if t != "LINE":
            return "异形"                   # 椭圆弧、样条围进来的边
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if min(dx, dy) > 0.01 * max(dx, dy, 1e-9):
            return "异形"
    return "矩形"


def _arc_center(e) -> tuple[float, float]:
    return xy(e, e.dxf.center)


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
    if e.dxftype() in ("ELLIPSE", "SPLINE"):
        pts = _curve_points(e)
        return pts if len(pts) >= 2 else [a, b]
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
        _apply_shape(f, hit.edges, max(float(p["snap"]), 0.5))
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


def _text_spans(layout) -> dict:
    """{(锚点, 字): (横向中点, 字高)}：只收横着写的字（转了角度的不收）。宽按一个汉字一个字高、别的字 0.6 个字高估；
    对齐方式（左 / 中 / 右）照 MTEXT 的 attachment_point、TEXT 的 halign 换成中点（2026-11-28）。"""
    out: dict = {}
    for e in layout:
        t = e.dxftype()
        if t not in ("TEXT", "MTEXT"):
            continue
        try:
            a = _anchor(e)
            s = _text_of(e)
            h = float(e.dxf.height if t == "TEXT" else e.dxf.char_height)
            rot = float(e.dxf.get("rotation", 0.0) or 0.0) % 180.0
            if t == "TEXT":
                col = {0: 0, 1: 1, 2: 2, 4: 1}.get(int(e.dxf.get("halign", 0) or 0), 0)
            else:
                col = (int(e.dxf.get("attachment_point", 1) or 1) - 1) % 3
        except Exception:  # noqa: BLE001
            continue
        if a is None or not s or h <= 0 or min(rot, 180.0 - rot) > 1.0:
            continue
        w = sum(1.0 if ord(c) > 0x2E7F else 0.6 for c in s) * h
        out[(a, s)] = (a[0] + w / 2.0 - col * w / 2.0, h)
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


# ---------------------------------------------------------------- 形状、圆与椭圆、半径直径弧长（2026-11-16）

def note_patterns(p: dict) -> list:
    """`curve_note_patterns`（「名字|正则」）→ [(名字, 编好的正则)]；写坏的那一条跳过。"""
    out = []
    for row in p.get("curve_note_patterns") or []:
        name, sep, rx = str(row).partition("|")
        if not sep or not rx.strip():
            continue
        try:
            out.append((name.strip(), re.compile(rx.strip())))
        except re.error:
            log.warning("features：curve_note_patterns 里有一条正则写错了：%s", row)
    return out


_NOTE_SPLIT_RE = re.compile(r"[、，,；;]")


def curve_notes(text: str, pats: list) -> list[str]:
    """图上的一条文字是不是写成字的半径 / 直径 / 弧长（「R3340」「Ø1200」「弧长728、半径8885.9」）：
    按顿号、逗号、分号拆开，**每一截都对得上才算**，回那几截（照图上的字，只收掉多余的空白）；不是回 []。"""
    s = " ".join(str(text or "").split())
    if not s or not pats:
        return []
    parts = [x.strip() for x in _NOTE_SPLIT_RE.split(s) if x.strip()]
    if not parts:
        return []
    for part in parts:
        if not any(rx.match(part) for _name, rx in pats):
            return []
    return parts


def label_matcher(pats: list | None = None):
    """这一路认玻璃编号的那个匹配器：落在轮廓里的那一档（`glass_no.Rules.in_outline`，判据只此一份，2026-11-28）。
    写成字的半径 / 直径（「R800」）不算——它正好长得像编号（2026-11-16：真图上一条「R1143」原先被认成一片只有编号的玻璃）。
    用法同编好的正则（`.match` 回真假）。`pats` 是 `note_patterns` 那一份，不传就现读。"""
    from bll.dwg import glass_no

    return glass_no.Matcher(glass_no.Rules(note_pats=pats if pats is not None else note_patterns(load_params())).in_outline)


def _seg_edge(seg) -> shapes.Edge:
    """轮廓上的一段 → `shapes.Edge`（带着实体的 id，圆角 / 门夹按它对回去）。"""
    e, a, b = seg
    t = e.dxftype()
    if t == "ARC":
        edge = shapes.arc(_arc_center(e), float(e.dxf.radius), a, b, ccw=not flip(e))
    elif t == "LINE":
        edge = shapes.line(a, b)
    else:
        edge = shapes.curve(_curve_points(e)) or shapes.line(a, b)
    edge.tag = id(e)
    return edge


def _loop_edges(ks: list, ends, segs, nodes) -> list | None:
    """闭合环按顺序走一圈的边（方向不对的调头）。走不通回 None。走法同 `_loop_polygon`。"""
    at: dict = defaultdict(list)
    for k in ks:
        u, v = ends[k]
        at[u].append(k)
        at[v].append(k)
    k = ks[0]
    node = ends[k][0]
    out: list = []
    seen: set = set()
    while k not in seen:
        seen.add(k)
        u, v = ends[k]
        edge = _seg_edge(segs[k])
        if _dist(edge.a, nodes.pts[node]) > _dist(edge.b, nodes.pts[node]):
            edge = edge.reversed()
        out.append(edge)
        node = v if u == node else u
        nxt = [j for j in at[node] if j != k]
        if not nxt:
            return None
        k = nxt[0]
    return out if len(seen) == len(ks) else None


def _edges_shape(edges: list, clamp_r: float) -> str:
    """一圈的边是不是正放的矩形：同 `_component_shape` 的口径（直线都横平竖直、圆弧都不大于门夹缺口的半径）。"""
    for e in edges:
        if e.kind == "arc":
            if e.radius > clamp_r:
                return "异形"
        elif e.kind != "line":
            return "异形"
        else:
            dx, dy = abs(e.b[0] - e.a[0]), abs(e.b[1] - e.a[1])
            if min(dx, dy) > 0.01 * max(dx, dy, 1e-9):
                return "异形"
    return "矩形"


def _apply_shape(f: Figure, edges: list | None, tol: float) -> None:
    """按这一圈的边认具体是什么形（`kind` / `shape_text`）、记下每条弧的圆心与半径。`f.shape`（矩形 / 异形）不在这儿改。"""
    if not edges:
        return
    for e in edges:
        if e.kind == "arc" and e.center is not None:
            mark = (e.center[0], e.center[1], e.radius)
            if not any(_dist(m, mark) <= 1e-6 and abs(m[2] - mark[2]) <= 1e-6 for m in f.arc_marks):
                f.arc_marks.append(mark)
            if not e.full:
                f.arc_lens.append((float(e.radius), float(e.length)))
    sh = shapes.describe(edges, tol)
    if f.shape == "矩形":
        # 照旧的判法是矩形（带门夹缺口的也算）：只有认出是圆角矩形才另说
        if sh.kind.startswith("圆角矩形"):
            f.kind, f.shape_text = sh.kind, sh.text
        else:
            f.kind = "矩形"
        if all(e.kind == "line" for e in edges):
            # 横平竖直的 L 形、开缺口的（照旧算矩形）也分宽1、宽2…（2026-11-24）；带圆弧的（门夹缺口）不分
            f.side_runs = shapes.box_sides(edges, tol)
        return
    if sh.kind and sh.kind != "矩形":
        f.kind, f.shape_text = sh.kind, sh.text
        f.side_lens = list(sh.sides)
        f.ring = ring_of(sh)
    # 异形片贴着外接框的几条边（宽1、宽2…，2026-11-24）：宽高定了之后在 `_finish_layout` 里算成 `box_widths` / `box_heights`
    f.side_runs = shapes.box_sides(edges, tol)


def settle_sides(f: Figure, h_marks=(), v_marks=(), *, tol: float = 0.5) -> None:
    """异形片的宽1、宽2…、高1、高2…（2026-11-24）：贴外框的边（`side_runs`）按这一片定下来的宽高与挂在它上面的标注算成
    `box_widths` / `box_heights`（`shapes.side_values`）。弯玻璃的平面、详图那几片（宽是弧长）不分；正放的矩形算出来只有一个值、
    本来就不分；横平竖直的 L 形、开缺口的照旧判成矩形，也分（`_apply_shape` 只给它们算了 `side_runs`）。"""
    if not f.side_runs or f.curved or f.detail is not None or f.ring is not None:
        return
    widths, heights = f.side_runs
    bw, bh = f.bbox[2] - f.bbox[0], f.bbox[3] - f.bbox[1]
    f.box_widths = shapes.side_values(widths, f.width, bw, h_marks, tol=tol)
    f.box_heights = shapes.side_values(heights, f.height, bh, v_marks, tol=tol)


def side_lists(x) -> tuple[list, list]:
    """一片玻璃（`Figure`、`pieces.Piece`、`detail_frames.DetailPiece`）的宽1、宽2… 与高1、高2…；没分过的就是 [宽] / [高]
    （宽高没读出来是空列表）。图纸清单、玻璃尺寸表、审单详情都按它摆，判据只此一份。"""
    w = list(getattr(x, "box_widths", None) or [])
    h = list(getattr(x, "box_heights", None) or [])
    if not w and getattr(x, "width", None) is not None:
        w = [x.width]
    if not h and getattr(x, "height", None) is not None:
        h = [x.height]
    return w, h


def has_sides(items) -> bool:
    """这几片里有没有一片要分几列（宽或高不止一个值）。"""
    return any(len(getattr(x, "box_widths", None) or []) > 1 or len(getattr(x, "box_heights", None) or []) > 1
               for x in items or [])


def sides_text(x) -> tuple[str, str]:
    """(各边宽, 各边高) 写成字：「926 / 811」；只有一个值的回空串。审单读图纸时那两列（`listing_sides`）。"""
    w = list(getattr(x, "box_widths", None) or [])
    h = list(getattr(x, "box_heights", None) or [])
    return (" / ".join(fmt_num(v) for v in w) if len(w) > 1 else "",
            " / ".join(fmt_num(v) for v in h) if len(h) > 1 else "")


#: 审单（收件箱）读图纸时，程序整理的清单多两列「各边宽 | 各边高」（2026-11-24）。转合同、提取文字交给模型的清单逐字节不变，
#: 所以只在 `with listing_sides():` 里摆（`bll/inbox/ai_read` 读图纸那一下套着）
_SIDES = contextvars.ContextVar("erpf_drawing_sides", default=False)
SIDES_COLUMNS = ("各边宽", "各边高")


@contextmanager
def listing_sides():
    token = _SIDES.set(True)
    try:
        yield
    finally:
        _SIDES.reset(token)


def sides_on() -> bool:
    return bool(_SIDES.get())


def ring_of(sh) -> tuple | None:
    """`shapes.Shape` 是扇环形时的 (外半径, 内外半径差, 外面那一面的弧长)；别的形回 None。"""
    if getattr(sh, "kind", "") != "扇环形":
        return None
    m = dict(sh.measures)
    try:
        return float(m["外半径"]), float(m["厚"]), float(m["外弧长"])
    except (KeyError, TypeError, ValueError):
        return None


def is_bent_plan(f: Figure, p: dict | None = None) -> bool:
    """这一圈是不是弯玻璃的平面：扇环形、内外半径差落在玻璃总厚的范围里（`bent_plan_thick_mm`）。"""
    if f.ring is None:
        return False
    span = (p if p is not None else load_params()).get("bent_plan_thick_mm") or []
    try:
        lo, hi = float(span[0]), float(span[1])
    except (IndexError, TypeError, ValueError):
        return False
    return lo <= f.ring[1] <= hi


def settle_bent_plan(f: Figure, p: dict | None = None, digits: int = 2) -> bool:
    """弯玻璃的平面（`is_bent_plan`）照弯玻璃写（2026-11-16）：弯钢半径 = 外面那一面的半径、宽 = 外面那一面的弧长、
    高在这一圈上看不出（空着）——同加工图详图那一层（`detail_frames`）与员工尺寸表的口径。原先照外接框写宽高，
    90° 的弯玻璃平面量出来是 1000×1000，转合同时会被当成这一片的尺寸填进去。不是弯玻璃平面的不动、回 False。"""
    if not is_bent_plan(f, p):
        return False
    outer, thick, length = f.ring
    f.curved = True
    f.radius = round(outer, digits)
    f.width = round(length, digits)
    f.height = None
    f.flags.append(f"弯玻璃的平面（厚 {fmt_num(thick, digits)}）：弯钢半径取外面那一面 R{fmt_num(outer, digits)}，"
                   "宽是外面那一面的弧长，高在这一圈上看不出")
    return True


def _box_gap(a: tuple, b: tuple) -> float:
    dx = max(b[0] - a[2], 0.0, a[0] - b[2])
    dy = max(b[1] - a[3], 0.0, a[1] - b[3])
    return math.hypot(dx, dy)


def pair_bent_plans(figures: list, p: dict) -> list:
    """弯玻璃的立面配它的平面（2026-11-28 哈尔滨两张、外协奥特 15 超白弯）：立面画的是正放的矩形，宽是**弦长**
    （BL-07 量出来 1125.27），平面那一圈（`settle_bent_plan` 认出的扇环形）给的是外面那一面的弧长 1247.44——员工合同写的是弧长。
    立面的宽对得上平面外面那一面的弦长（`bent_pair_ratio` / `bent_pair_mm`）、离得不远（`bent_pair_reach`）就是同一片：
    立面的宽换成外弧长、带上弯钢半径与平面上标的半径弧长，平面那一圈并进立面、不再单算一片（一片算两次就是两片）。
    几片立面对得上同一个弦长（哈尔滨 BL-07 / BL-08 一样弯）时按离得近的先配。两边各有名字、名字又不一样的不配。
    回配掉的那几个平面（调用方从清单里拿掉）。"""
    ratio, floor, reach_k = float(p["bent_pair_ratio"]), float(p["bent_pair_mm"]), float(p["bent_pair_reach"])
    pairs = []
    for pl in figures:
        if pl.detail is not None:
            continue
        if pl.curved and pl.ring is not None:
            outer, _thick, arc = pl.ring
            if outer <= 0 or arc <= 0:
                continue
            # 立面画的是弦长（哈尔滨），或者已经画成了展开宽（弧长）——两种都认
            targets = [(2.0 * outer * math.sin(arc / outer / 2.0), outer, arc), (arc, outer, arc)]
        elif pl.shape == "异形" and pl.arc_lens and not pl.unrolled:
            # 平面画成带弧边的异形（PRADA「弧型玻璃」那一圈：四分之一圆、不是干净的扇环）：只认立面已经画成展开宽的
            r, arc = max(pl.arc_lens, key=lambda t: t[1])
            targets = [(arc, r, arc)]
        else:
            continue
        for want, radius, arc in targets:
            tol = max(floor, ratio * want)
            for el in figures:
                if el is pl or el.curved or el.detail is not None or el.shape != "矩形" or not el.width or not el.height:
                    continue
                if abs(el.width - want) > tol:
                    continue
                if pl.glass_no and el.glass_no and norm_no(pl.glass_no) != norm_no(el.glass_no):
                    continue
                gap = _box_gap(el.bbox, pl.bbox)
                if gap > reach_k * max(el.width, el.height, want):
                    continue
                pairs.append((gap, id(el), id(pl), el, pl, radius, arc))
    if not pairs:
        return []
    used: set = set()
    gone: list = []
    for _gap, ie, ip, el, pl, radius, arc in sorted(pairs, key=lambda t: t[0]):
        if ie in used or ip in used:
            continue
        used.update((ie, ip))
        drawn = el.width
        el.unrolled = (drawn, round(arc, 2))
        el.radius, el.curved = round(radius, 2), True
        el.glass_no = el.glass_no or pl.glass_no
        if el.qty is None:
            el.qty = pl.qty
        el.curve_dims = list(dict.fromkeys(list(el.curve_dims) + list(pl.curve_dims)))
        el.arc_marks = list(el.arc_marks) + list(pl.arc_marks)
        if abs(drawn - arc) <= max(floor, ratio * arc):
            el.flags.append(f"弯玻璃：立面画的就是展开宽 {fmt_num(drawn, 2)}（平面图上那条弧长 {fmt_num(arc, 2)}），"
                            f"弯钢半径 R{fmt_num(radius, 2)}")
        else:
            el.width = round(arc, 2)
            el.flags.append(f"弯玻璃：宽照平面图上外面那一面的弧长 {fmt_num(arc, 2)}（立面量的 {fmt_num(drawn, 2)} 是弦长），"
                            f"弯钢半径 R{fmt_num(radius, 2)}")
        gone.append(pl)
    return gone


def _count_clamps(f: Figure, centers: list, box: tuple, gap: float, corner_frac: float) -> list:
    """门夹：缺口上那几条小圆弧（`centers` 是它们的圆心）离得不超过 gap 的算一组，一组一个。回每条弧的圆心（数孔时让开）。"""
    groups: list[list] = []
    for c in centers:
        for g in groups:
            if any(_dist(c, o) <= gap for o in g):
                g.append(c)
                break
        else:
            groups.append([c])
    off_corner = 0
    for g in groups:
        cx = sum(c[0] for c in g) / len(g)
        cy = sum(c[1] for c in g) / len(g)
        f.clamp_points.append((cx, cy))
        if not _near_corner((cx, cy), box, corner_frac):
            off_corner += 1
    f.clamps = len(groups)
    if off_corner:
        f.flags.append(f"{off_corner} 个缺口不在角上，也按门夹数了")
    return [c for g in groups for c in g]


def _count_holes(f: Figure, circles: list, box: tuple, clamp_centers: list, gap: float, hole_max: float,
                 holds=None) -> None:
    """数落在这一片里的孔。比这一片的短边还大（超过 `hole_max_frac`）的圆不是孔（2026-11-16：图签里圆套三角的徽标，
    圆比三角还大，原先数成了一个 Ø533 的孔）——整个画在轮廓里的说一句，画到轮廓外面去的不提。"""
    short = min(box[2] - box[0], box[3] - box[1])
    dias: list[float] = []
    big: list[float] = []
    for c, r in circles:
        if not _inside(c, box, 1.0) or (holds is not None and not holds(c)):
            continue
        if any(_dist(c, cc) <= gap for cc in clamp_centers):
            continue                      # 门夹里的那个孔
        if 2 * r > hole_max * short:
            if _inside((c[0] - r, c[1] - r), box, 1.0) and _inside((c[0] + r, c[1] + r), box, 1.0):
                big.append(round(2 * r, 1))
            continue
        f.holes += 1
        f.hole_points.append((float(c[0]), float(c[1])))
        d = round(2 * r, 1)
        if d not in dias:
            dias.append(d)
    f.hole_dias = sorted(dias)
    if big:
        f.flags.append("轮廓里还画着 " + "、".join(f"Ø{fmt_num(d)}" for d in sorted(set(big))) + " 的大圆，没当孔数")


@dataclass
class _Round:
    """一个自己就闭合的实体：圆、整个椭圆、闭合的样条。"""

    box: tuple
    kind: str
    text: str
    circle: tuple | None = None          # (圆心 x, 圆心 y, 半径)
    poly: list = field(default_factory=list)

    def holds(self, q) -> bool:
        if self.circle is not None:
            return _dist(q, self.circle) <= self.circle[2]
        return _inside(q, self.box) and point_in_polygon(q[0], q[1], self.poly)

    @property
    def short(self) -> float:
        return min(self.box[2] - self.box[0], self.box[3] - self.box[1])

    @property
    def mid(self) -> tuple:
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)


def _round_outlines(layout, circles: list, lo: float, hi: float) -> list[_Round]:
    """像玻璃那么大的圆、整个椭圆、闭合样条（从大到小）。"""
    out: list[_Round] = []
    for c, r in circles:
        if lo <= 2 * r <= hi:
            sh = shapes.describe_circle(r)
            out.append(_Round((c[0] - r, c[1] - r, c[0] + r, c[1] + r), sh.kind, sh.text, circle=(c[0], c[1], r)))
    for e in layout:
        t = e.dxftype()
        try:
            if t == "ELLIPSE" and _is_full_ellipse(e):
                c = e.dxf.center
                major = (float(e.dxf.major_axis.x), float(e.dxf.major_axis.y))
                ratio = float(e.dxf.ratio)
                cx = -float(c.x) if flip(e) else float(c.x)
                mj = (-major[0], major[1]) if flip(e) else major
                box = shapes.ellipse_bbox((cx, float(c.y)), mj, ratio)
                half = math.hypot(*major)
                sh = shapes.describe_ellipse(half, half * ratio)
                poly = shapes.ellipse_points((cx, float(c.y)), mj, ratio)[:-1]
            elif t == "SPLINE" and e.closed:
                poly = _curve_points(e)
                if len(poly) < 4:
                    continue
                box = (min(q[0] for q in poly), min(q[1] for q in poly), max(q[0] for q in poly), max(q[1] for q in poly))
                sh = shapes.Shape(kind="异形（带曲线边）")
            else:
                continue
        except Exception:  # noqa: BLE001
            continue
        w, h = box[2] - box[0], box[3] - box[1]
        if lo <= w <= hi and lo <= h <= hi:
            out.append(_Round(box, sh.kind, sh.text, poly=poly))
    out.sort(key=lambda r: -_box_area(r.box))
    return out


@dataclass
class _CurveDim:
    """图上的一条半径 / 直径 / 弧长 / 角度标注：印出来的字、它量的那条弧（圆心、半径）、定位用的点。"""

    kind: str                            # radius / dia / arc / angle
    text: str
    center: tuple | None
    radius: float | None
    pts: list


def _curve_dims(entities: list, doc) -> list[_CurveDim]:
    """半径、直径、弧长、角度标注 → `_CurveDim`。印出来的字照图上的（`detail_frames._printed`：几何块里的字，
    没有就按这条标注自己的精度排组码 42）；改写成别的字的（「弧长859.8」）照改写的印。读不出数的那一条跳过。"""
    if not entities:
        return []
    from bll.dwg import detail_frames as df

    out: list[_CurveDim] = []
    for rec in df._recs(entities):  # noqa: SLF001 - 同仓：标注分类与「照图上印的字」只此一份
        e = rec.e
        try:
            if rec.kind == "lin":
                continue
            txt = df._dim_text(e)  # noqa: SLF001
            if txt and not txt.strip():
                continue                               # 改写成一个空格 = 这条标注不印字
            meas = df._measured(e)  # noqa: SLF001
            num, words = df._printed(e, txt, doc)  # noqa: SLF001
            shown = num if num and not words else ""
            if txt and "<>" in txt:
                override = " ".join(txt.replace("<>", shown or "").split()) if shown else ""
            else:
                override = " ".join(txt.split()) if txt else ""
            if rec.kind == "angle":
                if override:
                    text = override
                elif meas is not None:
                    text = f"角度 {fmt_num(math.degrees(meas), 1)}°"
                else:
                    continue
                out.append(_CurveDim("angle", text, None, None, [q for q in (rec.a, rec.b) if q is not None]))
                continue
            if rec.kind == "radius":
                radius = meas
                text = _prefixed(override, "R") or (f"R{shown}" if shown else "")
                pts = [rec.on]
            elif rec.kind == "dia":
                radius = (meas / 2.0) if meas else None
                text = _prefixed(override, "Ø") or (f"Ø{shown}" if shown else "")
                pts = [rec.on]
            else:                                      # arcdim
                radius = math.dist(rec.center, rec.a) if rec.center is not None else None
                text = _prefixed(override, "弧长 ") or (f"弧长 {shown}" if shown else "")
                pts = [rec.a, rec.b]
            if text:
                out.append(_CurveDim("arc" if rec.kind == "arcdim" else rec.kind, text, rec.center, radius, pts))
        except Exception:  # noqa: BLE001 - 一条畸形标注别拖累这一页
            continue
    return out


_BARE_NUM_RE = re.compile(r"^\d+(?:\.\d+)?")


def _prefixed(override: str, prefix: str) -> str:
    """标注上改写的字：只写了个数（或数后面接着「*4」这种）的前面补上「R」「Ø」「弧长」，本来就带着字的照原样。空串回空串。"""
    if not override:
        return ""
    return prefix + override if _BARE_NUM_RE.match(override) else override


def _lin_override(e, meas: float, doc) -> tuple[float, str, bool]:
    """一条线性标注上改写的字 → (这条标注说的数, 带着字的那一串或空串, 是不是整个换成了字)（2026-11-16）。

    真图上常见三种：改写成另一个数（「4300」：折断着画、没按比例，印的 4300 才是尺寸）→ 用印的数；
    「弧形<>」这种前后加了字的 → 数照量的，「弧形2782」记下来挂给那一片；
    整个换成字的（参数化加工图的「宽度（W）」「W1」「H2」：这条标注量的那个矩形只是个占位的示意）→ 数照量的，第三格为真——
    它不算「有人给这一圈标了尺寸」的凭据；字里带着两位以上的数的（「R3340」）照样记下来。
    一个空格（这条标注不印字）、没改写的原样。"""
    try:
        from bll.dwg import detail_frames as df

        txt = df._dim_text(e)  # noqa: SLF001
        if not txt or not txt.strip() or txt.strip() == "<>":
            return meas, "", False
        plain = " ".join(txt.split())
        if "<>" in plain:
            num, _words = df._printed(e, txt, doc)  # noqa: SLF001
            return meas, plain.replace("<>", num or fmt_num(meas, 2)), False
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:mm|MM)?", plain)
        if m and float(m.group(1)) > 0:
            return float(m.group(1)), "", False
        return meas, (plain if re.search(r"\d{2}", plain) else ""), True
    except Exception:  # noqa: BLE001 - 改写的字读不出就照量的
        return meas, "", False


def _dim_axis(e, dt: int, a, b) -> str:
    """一条线性标注量的是哪一向：「h」横、「v」竖、空串 = 斜着量的（2026-11-16）。

    转角标注（类型 0）看它自己的角度（两个定义点可以不在一条横线上，量的仍是横向 / 竖向的距离）；对齐标注（类型 1）沿着
    两个定义点的连线量——连线是斜的，量的就是那条斜边的长。原先一律按「两点横向差得多还是竖向差得多」分，
    平行四边形斜边上的对齐标注（2497.03）被当成了高（外接框 2489.02）。别的类型照旧按两点差得多的那一向。"""
    try:
        if dt == 0:
            ang = float(e.dxf.get("angle", 0.0)) % 180.0
        elif dt == 1:
            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
        else:
            return "h" if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else "v"
    except Exception:  # noqa: BLE001
        return "h" if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else "v"
    if ang < 1.0 or ang > 179.0:
        return "h"
    if abs(ang - 90.0) < 1.0:
        return "v"
    return ""


def _marks_hit(marks: list, center, radius, tol_mm: float, tol_ratio: float) -> bool:
    if center is None or not radius:
        return False
    tol = max(tol_mm, tol_ratio * radius)
    return any(_dist(m, center) <= tol and abs(m[2] - radius) <= tol for m in marks)


def _add_curve(f: Figure, text: str) -> None:
    if text and text not in f.curve_dims:
        f.curve_dims.append(text)


def _nearest_figure(figures: list, pts: list, reach: float):
    """这几个点离哪一片的外接框最近（都不超过 reach）；离得一样近取小的那一片。"""
    best = None
    for f in figures:
        d = max(_gap_to_box(q, f.bbox) for q in pts)
        if d > reach:
            continue
        key = (d, _box_area(f.bbox))
        if best is None or key < best[0]:
            best = (key, f)
    return best[1] if best else None


def _take_texts(f: Figure, idxs: list, texts: list, notes: dict, used_text: set, label_re, qty_re, fig_re) -> None:
    """落在这一片里的字：块数、图号、写成字的半径直径弧长、编号，其余进「轮廓里的文字」。"""
    for i in idxs:
        _a, s = texts[i]
        if qty_re.match(s):
            f.qty = int(qty_re.match(s).group(1)) if f.qty is None else f.qty
        elif fig_re.match(s):
            f.drawing_no = f.drawing_no or fig_re.match(s).group(1)
        elif i in notes:
            for part in notes[i]:               # 「R3340」这种写成字的半径 / 直径 / 弧长
                _add_curve(f, part)
        elif label_re.match(s):
            if f.glass_no and f.glass_no != s:
                f.flags.append(f"轮廓里另有编号 {s}，没认")
                continue
            f.glass_no = f.glass_no or s
        else:
            f.texts.append(s)
        used_text.add(i)


def _title_of(text: str, title_re, stops: set):
    """「M3弧型=1件」这种写在一片里的「名字=数量」→ (名字, 数量)；不是回 None。名字是「合计」「数量」这类的不算。"""
    if title_re is None:
        return None
    m = title_re.match(" ".join(str(text or "").split()))
    if not m:
        return None
    name = (m.group("no") or "").strip()
    if not name or name.isdigit() or name in stops or any(len(w) >= 2 and name.endswith(w) for w in stops):
        return None
    try:
        return name, int(m.group("qty"))
    except (TypeError, ValueError):
        return None


def _take_title(f: Figure, title_re, stops: set) -> None:
    """这一片没有编号、里面却写着「名字=N件」：名字当它的编号、N 当数量（2026-11-16：客户的弧形玻璃图不写编号，
    每一片里写「M3弧型=1件」）。那条字从「轮廓里的文字」里拿走。"""
    if f.glass_no or title_re is None:
        return
    for s in list(f.texts):
        got = _title_of(s, title_re, stops)
        if got is None:
            continue
        f.glass_no = got[0]
        if f.qty is None:
            f.qty = got[1]
        f.texts.remove(s)
        return


# ---------------------------------------------------------------- 入口

def read_features(doc, *, params: dict | None = None) -> FeatureIndex:
    """一份 ezdxf Drawing → 每片玻璃的孔、门夹、外形。**不抛**：读不了的布局跳过。"""
    p = load_params(params)
    pats = note_patterns(p)
    label_re = label_matcher(pats)
    qty_re = re.compile(str(p["qty_pattern"]))
    fig_re = re.compile(str(p["figure_pattern"]))
    lo, hi = float(p["min_outline"]), float(p["max_outline"])
    gap = float(p["clamp_group_gap"])
    out = FeatureIndex()
    for layout in doc.layouts:
        try:
            _read_layout(layout, out, p, label_re, qty_re, fig_re, lo, hi, gap, pats)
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


def _read_layout(layout, out: FeatureIndex, p: dict, label_re, qty_re, fig_re, lo: float, hi: float, gap: float,
                 pats: list) -> None:
    segs = _segments(layout)
    n_basic = len(segs)                     # LINE / ARC 有几段：不到 3 段的页照旧不走「沿线走」那条路
    doc = getattr(layout, "doc", None)
    circles = []
    # 线性标注：(定义点 a, 定义点 b, 这条标注说的数, 图上量的数, 是不是整个换成了字, 量的是哪一向：h 横 / v 竖 / 空 = 斜着量的)
    dims = []
    dim_words = []              # 线性标注上改写的、带着字的那一串：(a, b, 字)
    texts = []
    curve_src = []
    has_curve = False           # 有椭圆 / 样条
    has_poly = False            # 有多段线
    for e in layout:
        t = e.dxftype()
        try:
            if t == "CIRCLE":
                circles.append((xy(e, e.dxf.center), float(e.dxf.radius)))
            elif t == "DIMENSION":
                dt = int(e.dxf.get("dimtype", 0)) & 7
                if e.dxf.hasattr("actual_measurement") and e.dxf.hasattr("defpoint2") and e.dxf.hasattr("defpoint3"):
                    p2, p3 = e.dxf.defpoint2, e.dxf.defpoint3
                    meas = float(e.dxf.actual_measurement)
                    shown, word, literal = meas, "", False
                    if dt in (0, 1) and e.dxf.get("text", ""):
                        shown, word, literal = _lin_override(e, meas, doc)
                    a, b = (float(p2.x), float(p2.y)), (float(p3.x), float(p3.y))
                    dims.append((a, b, shown, meas, literal, _dim_axis(e, dt, a, b)))
                    if word:
                        dim_words.append((a, b, word))
                if dt in (2, 3, 4, 5):
                    curve_src.append(e)
            elif t == "ARC_DIMENSION":
                curve_src.append(e)
            elif t in ("TEXT", "MTEXT"):
                a = _anchor(e)
                s = _text_of(e)
                if a is not None and s:
                    texts.append((a, s))
            elif t in ("ELLIPSE", "SPLINE"):
                has_curve = True
            elif t in ("LWPOLYLINE", "POLYLINE"):
                has_poly = True
        except Exception:  # noqa: BLE001
            continue
    space = str(layout.name)
    notes = {i: got for i, (_a, s) in enumerate(texts) for got in [curve_notes(s, pats)] if got}
    cdims = _curve_dims(curve_src, doc)
    if len(segs) < 3 and not circles and not has_curve:
        # 这一页没有能围成轮廓的线（多段线画的由 `pieces` 与下面「标了尺寸的闭合多段线」认）
        figures = _polyline_figures(layout, [], circles, texts, notes, set(), cdims, dims, p,
                                    label_re, qty_re, fig_re, lo, hi) if has_poly else []
        _finish_layout(space, figures, texts, notes, set(), cdims, dims, dim_words, p, label_re, out,
                       {id(f) for f in figures}, layout=layout)
        return
    curves = _curve_segments(layout) if has_curve else []
    nodes, ends, by_node, comps, segs = _components(segs, float(p["snap"]), curves)
    curved = [s[0].dxftype() != "LINE" for s in segs]
    figures: list[Figure] = []
    used_text: set[int] = set()
    tol = max(float(p["snap"]), 1.0)
    clamp_r = float(p["clamp_arc_max_r"])
    hole_max = float(p["hole_max_frac"])
    # 先收齐所有闭合环（与闭合不上、像玻璃大小的那几个）
    loops: list = []
    open_boxes: list = []
    for ks in comps:
        pts = [nodes.pts[n] for k in ks for n in ends[k]]
        x0, y0 = min(q[0] for q in pts), min(q[1] for q in pts)
        x1, y1 = max(q[0] for q in pts), max(q[1] for q in pts)
        # 带弧、带曲线的边：外接框连拱出去的那一截一起算（2026-11-16：只按端点算，拱形玻璃的高少一截拱高）
        bent = [k for k in ks if curved[k]]
        for k in bent:
            ex = _seg_edge(segs[k]).extent()
            x0, y0, x1, y1 = min(x0, ex[0]), min(y0, ex[1]), max(x1, ex[2]), max(y1, ex[3])
        w, h = x1 - x0, y1 - y0
        if w < lo or h < lo or w > hi or h > hi:
            continue
        if len(ks) < 3 and not (len(ks) == 2 and bent):
            continue                                    # 一条直线加一条弧（半圆、弓形）、两条弧围成的一圈也是轮廓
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
    out.open_boxes.extend((space, b) for b in counted_open)
    for lp in loops:
        ks, box = lp.ks, lp.box
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        f = Figure(width=round(w, 2), height=round(h, 2), space=space, bbox=box)
        parts = [segs[k] for k in ks]
        f.shape = _component_shape(parts, clamp_r)
        # 全是直线的正放矩形不用再认形状（绝大多数轮廓是它）；带弧的、异形的走一圈、交给 `shapes`
        # 判成矩形、却不止四条线的（横平竖直的 L 形、开缺口的）也走一圈：分宽1、宽2…要它（2026-11-24，`settle_sides`）
        edges = (_loop_edges(ks, ends, segs, nodes)
                 if (f.shape == "异形" or any(curved[k] for k in ks) or len(ks) > 4) else None)
        # 往外凸、和两条边相切的 90° 小圆弧是圆角，不是门夹（2026-11-16：圆角矩形原先数成 4 个门夹）
        fillets = {e.tag for e in (edges or [])
                   if e.kind == "arc" and e.radius <= clamp_r and shapes.is_fillet(edges, e, tol)}
        arcs = [segs[k][0] for k in ks if segs[k][0].dxftype() == "ARC"
                and float(segs[k][0].dxf.radius) <= clamp_r and id(segs[k][0]) not in fillets]
        clamp_centers = _count_clamps(f, [_arc_center(a) for a in arcs], box, gap, float(p["corner_frac"]))
        _count_holes(f, circles, box, clamp_centers, gap, hole_max)
        _apply_shape(f, edges, tol)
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
    for lp in loops:
        if id(lp) in frames:
            continue
        if sum(1 for i in texts_in[id(lp)] if label_re.match(texts[i][1])) >= 2 or \
                (id(lp) in labeled and _crossed(lp, loose, dashed, open_boxes, double_max, tol)):
            frames.add(id(lp))
    for lp in loops:
        if id(lp) in frames:
            continue
        _take_texts(lp.fig, texts_in[id(lp)], texts, notes, used_text, label_re, qty_re, fig_re)
    # 带编号的玻璃里套着的没编号的小圈（挖缺、开孔画成的方框）：不另算一片，记在那一片上
    for lp in loops:
        if id(lp) in frames or not lp.fig.glass_no:
            continue
        inner = [c for c in children[id(lp)] if id(c) not in frames and not c.fig.glass_no]
        if inner:
            lp.fig.flags.append(f"轮廓里还画着 {len(inner)} 个闭合的圈（挖缺或别的线），没单算")
            frames.update(id(c) for c in inner)
    figures = [lp.fig for lp in loops if id(lp) not in frames]
    kept_loops = [lp for lp in loops if id(lp) not in frames]
    # 圆、整个椭圆、闭合样条画的一片（2026-11-16）：排在沿线走之前——圆里的编号不交给沿线走那条路
    if circles or has_curve:
        figures.extend(_round_figures(layout, circles, kept_loops, texts, notes, used_text, cdims, dims, p,
                                      label_re, qty_re, fig_re, lo, hi))
    # 分格画的玻璃（共用边、丁字口，拼不成闭合环）：还没认上的编号，按拼出来的面认（`dwg_faces`）
    if n_basic >= 3:
        figures.extend(_figures_from_faces(layout, texts, used_text, p, label_re, qty_re, fig_re, lo, hi))
    # 标了外形尺寸（或弧长、半径）、却没写编号的闭合多段线（2026-11-16）
    weak: set = set()
    if has_poly:
        more = _polyline_figures(layout, figures, circles, texts, notes, used_text, cdims, dims, p,
                                 label_re, qty_re, fig_re, lo, hi)
        weak = {id(f) for f in more}
        figures.extend(more)
    _finish_layout(space, figures, texts, notes, used_text, cdims, dims, dim_words, p, label_re, out, weak, layout=layout)


def _finish_layout(space: str, figures: list, texts: list, notes: dict, used_text: set, cdims: list, dims: list,
                   dim_words: list, p: dict, label_re, out: FeatureIndex, weak: set | None = None, layout=None) -> None:
    """这一页的轮廓都认完之后：外形标注、写在片里的「名字=N件」、外面最近的编号、半径直径弧长，最后交出去。

    `weak` 是「标了尺寸的闭合多段线」那一步认出来的那几片（`id`）：到最后还是没编号、没孔没夹、里面没字、也没挂上半径直径弧长的
    **光矩形**不交出去——标了尺寸的空矩形在图上到处都是（立面的分格、型材的外框、表格），列出来只是一行行没有名字的数。"""
    # 外形标注：按两个定义点离哪一片最近挂，不小于那条边 dim_overall_frac 的才是外形；对不上按标注
    reach_dim = float(p["dim_reach"])
    frac = float(p["dim_overall_frac"])
    hs: dict[int, list[float]] = defaultdict(list)
    vs: dict[int, list[float]] = defaultdict(list)
    ends: dict[tuple[int, str, float], list[tuple[float, float]]] = defaultdict(list)   # 每条标注两头落在哪
    for a, b, m, _meas, _literal, axis in dims:
        if not axis:
            continue                        # 沿着斜边量的：是那条斜边的长，不是这一片的宽或高
        best = None
        for i, f in enumerate(figures):
            d = max(_gap_to_box(a, f.bbox), _gap_to_box(b, f.bbox))
            if d <= reach_dim and (best is None or d < best[0]):
                best = (d, i)
        if best is None:
            continue
        (hs if axis == "h" else vs)[best[1]].append(m)
        k = 0 if axis == "h" else 1
        ends[(best[1], axis, m)].append((min(a[k], b[k]), max(a[k], b[k])))
    edge_mm, edge_ratio = float(p["dim_edge_tol_mm"]), float(p["dim_edge_tol_ratio"])

    def spans(i: int, axis: str, m: float, side: float) -> bool:
        """这条标注两头落在这一片相对的两条边上（差不超过边长的 dim_edge_tol_ratio 或 dim_edge_tol_mm）。"""
        box = figures[i].bbox
        lo, hi = (box[0], box[2]) if axis == "h" else (box[1], box[3])
        tol = max(edge_mm, edge_ratio * side)
        return any(abs(u - lo) <= tol and abs(v - hi) <= tol for u, v in ends.get((i, axis, m), []))
    for i, f in enumerate(figures):
        if is_bent_plan(f, p):
            continue                        # 弯玻璃的平面：宽是外面那一面的弧长（`settle_bent_plan`），不照外接框上的标注
        for name, axis, got, side in (("宽", "h", hs.get(i, []), f.width), ("高", "v", vs.get(i, []), f.height)):
            # 异形片上量的正是它某一条边的那条标注（平行四边形的底边 1200，外接框宽 1500）是那条边的长，不是总宽 / 总高
            cands = [m for m in got if side and m >= frac * side and spans(i, axis, m, side)
                     and not any(abs(m - s) <= 1.0 for s in f.side_lens if abs(s - side) > 1.0)]
            if not cands:
                continue
            m = max(cands)
            if abs(m - side) > 1.0:
                f.flags.append(f"{name}按标注 {fmt_num(m, 2)}（轮廓量出来 {fmt_num(side, 2)}）")
                if name == "宽":
                    f.width = round(m, 2)
                else:
                    f.height = round(m, 2)
    # 没有编号、里面写着「名字=N件」的：名字当编号
    title_re, stops = _title_re(p)
    for f in figures:
        _take_title(f, title_re, stops)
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
    # 还没有编号的：外面最近的那句「名字=N件」（客户的弧形玻璃图把「M1弧型=1件」写在片的下面）
    if title_re is not None:
        for i, (a, s) in enumerate(texts):
            if i in used_text:
                continue
            got = _title_of(s, title_re, stops)
            if got is None:
                continue
            owner = _nearest_figure([f for f in figures if not f.glass_no], [a], reach_dim)
            if owner is not None:
                owner.glass_no = got[0]
                if owner.qty is None:
                    owner.qty = got[1]
                used_text.add(i)
        _take_titles_below(figures, texts, used_text, title_re, stops, float(p["title_reach_h"]), layout)
        for i, (a, s) in enumerate(texts):
            if i in used_text or not ("=" in s or "＝" in s):
                continue                    # 「名字：N块」这种写法也常是说明里的一句（「6mm钢化玻璃：20块」），不单列
            got = _title_of(s, title_re, stops)
            if got is not None:
                out.loose_titles.append((space, a, got[0], got[1]))
    _attach_curves(space, figures, cdims, dim_words, notes, texts, used_text, p, out)
    for f in figures:
        settle_bent_plan(f, p)
    for i, f in enumerate(figures):
        settle_sides(f, hs.get(i, []), vs.get(i, []))
    gone = {id(f) for f in pair_bent_plans(figures, p)}
    if gone:
        figures = [f for f in figures if id(f) not in gone]
    if weak:
        figures = [f for f in figures if id(f) not in weak or f.shape != "矩形" or f.glass_no or f.holes or f.clamps
                   or f.texts or f.curve_dims or f.unrolled]
    out.figures.extend(figures)


def _take_titles_below(figures: list, texts: list, used_text: set, title_re, stops: set, reach_h: float, layout) -> None:
    """还没挂上的「名字=N件」写在一片的正下方或正上方（PRADA 那份：字高 150、离片的底边约 700，`dim_reach` 500 够不着）：
    字的横向中点落在这一片的横向范围里、上下离它不超过 `reach_h` 个字高，挂到离得最近的那片没名字的上（2026-11-28）。"""
    if layout is None or reach_h <= 0:
        return
    cands = [(i, a, s, got) for i, (a, s) in enumerate(texts) if i not in used_text
             for got in [_title_of(s, title_re, stops)] if got is not None]
    if not cands:
        return
    spans = _text_spans(layout)
    for i, a, s, got in cands:
        span = spans.get((a, s))
        if span is None:
            continue
        cx, h = span
        best = None
        for f in figures:
            if f.glass_no:
                continue
            x0, y0, x1, y1 = f.bbox
            if not (x0 <= cx <= x1):
                continue
            gap = (y0 - a[1]) if a[1] < y0 else (a[1] - y1) if a[1] > y1 else None
            if gap is None or gap > reach_h * h:
                continue
            if best is None or gap < best[0]:
                best = (gap, f)
        if best is not None:
            best[1].glass_no = got[0]
            if best[1].qty is None:
                best[1].qty = got[1]
            used_text.add(i)


def _title_re(p: dict):
    """(`title_pattern` 编好的正则或 None, 不当名字的那几个词)。"""
    try:
        rx = re.compile(str(p.get("title_pattern") or "")) if str(p.get("title_pattern") or "").strip() else None
        if rx is not None and not {"no", "qty"} <= set(rx.groupindex):
            rx = None
    except re.error:
        rx = None
    return rx, {str(w).strip() for w in (p.get("title_stop_words") or []) if str(w).strip()}


def _round_figures(layout, circles: list, kept_loops: list, texts: list, notes: dict, used_text: set, cdims: list,
                   dims: list, p: dict, label_re, qty_re, fig_re, lo: float, hi: float) -> list:
    """圆、整个椭圆、闭合样条画的玻璃（2026-11-16：采光井那份真图的圆形玻璃 Ø3250 是两个同心圆加直径标注，原先一片没认出）。

    一个圆（椭圆）算一片玻璃要有凭据，三样里占一样：里面写着编号（而且它的短边至少是编号字高的 `round_min_text_ratio` 倍——
    索引圈、轴号圈里的字几乎占满整个圈）；图上给它标了直径 / 半径（圆心、半径对得上）；有一条线性标注量的正是它的直径（宽 / 高）。
    落在别的玻璃轮廓里的是孔或挖缺，不算；套着带编号的玻璃的是外框，不算；里面落了两个以上编号的不算。
    圆形玻璃里的同心圆（半径不小于外圆的 `ring_inner_frac`）是边线 / 可视线，记一句、不当孔；更小的圆是孔。"""
    rounds = _round_outlines(layout, circles, lo, hi)
    if not rounds:
        return []
    heights = _text_heights(layout)
    ratio = float(p["round_min_text_ratio"])
    ring_frac = float(p["ring_inner_frac"])
    tol_mm, tol_ratio = float(p["radius_tol_mm"]), float(p["radius_tol_ratio"])
    reach = float(p["dim_reach"])
    space = str(layout.name)
    out: list = []
    done: list[_Round] = []                 # 已经认成一片的
    eaten: set = set()                      # 落在认成一片的圆里的那几个（同心圆、孔），不再单算
    for k, rd in enumerate(rounds):
        if k in eaten:
            continue
        # 落在别的玻璃轮廓里：孔 / 挖缺（孔那一步数过了）。套着带编号的玻璃：外框
        if any(_box_inside(rd.box, lp.box, tol=1.0) and _in_loop(rd.mid, lp) for lp in kept_loops):
            continue
        if any(lp.fig.glass_no and _box_inside(lp.box, rd.box, tol=1.0)
               and rd.holds(((lp.box[0] + lp.box[2]) / 2.0, (lp.box[1] + lp.box[3]) / 2.0)) for lp in kept_loops):
            continue
        if any(_box_inside(rd.box, d.box, tol=1.0) and d.holds(rd.mid) for d in done):
            continue
        inside = [i for i, (a, _s) in enumerate(texts) if i not in used_text and rd.holds(a)]
        labels = [i for i in inside if label_re.match(texts[i][1])]
        if len(labels) >= 2:
            continue
        proof = False
        if labels:
            th = heights.get(texts[labels[0]], 0.0)
            if th and rd.short < ratio * th:
                continue                    # 索引圈、轴号圈：字几乎占满整个圈
            proof = True
        if not proof and rd.circle is not None:
            proof = any(d.kind in ("radius", "dia") and _marks_hit([rd.circle], d.center, d.radius, tol_mm, tol_ratio)
                        for d in cdims)
        w, h = rd.box[2] - rd.box[0], rd.box[3] - rd.box[1]
        if not proof:
            proof = any(max(_gap_to_box(a, rd.box), _gap_to_box(b, rd.box)) <= reach
                        and (abs(meas - w) <= 1.0 or abs(meas - h) <= 1.0)
                        for a, b, _m, meas, literal, _axis in dims if not literal)
        if not proof:
            continue
        f = Figure(width=round(w, 2), height=round(h, 2), space=space, bbox=rd.box, shape="异形",
                   kind=rd.kind, shape_text=rd.text)
        if rd.circle is not None:
            f.arc_marks.append(rd.circle)
        _take_texts(f, inside, texts, notes, used_text, label_re, qty_re, fig_re)
        # 里面的圆：同心的大圆是边线，别的是孔
        rings: list[float] = []
        ring_marks: list = []
        for j, other in enumerate(rounds):
            if j == k or not (_box_inside(other.box, rd.box, tol=1.0) and rd.holds(other.mid)):
                continue
            eaten.add(j)
            if other.circle is not None and rd.circle is not None \
                    and _dist(other.circle, rd.circle) <= max(tol_mm, tol_ratio * rd.circle[2]) \
                    and other.circle[2] >= ring_frac * rd.circle[2]:
                rings.append(2 * other.circle[2])
                ring_marks.append(other.circle)

        def same(c, r, mark) -> bool:
            return mark is not None and _dist(c, mark) <= 1e-6 and abs(r - mark[2]) <= 1e-6

        holes = [(c, r) for c, r in circles if not same(c, r, rd.circle) and not any(same(c, r, m) for m in ring_marks)]
        _count_holes(f, holes, rd.box, [], 0.0, float(p["hole_max_frac"]), holds=rd.holds)
        f.arc_marks.extend(ring_marks)
        if rings:
            f.flags.append("里面还画着同心圆 " + "、".join(f"Ø{fmt_num(d, 2)}" for d in sorted(set(rings), reverse=True))
                           + "（边线或可视线，没单算）")
        done.append(rd)
        out.append(f)
    return out


#: 一条闭合多段线最多多少段（再多的是填充边界、地形线，不认形状）
_POLY_MAX_SEGS = 400


def _polyline_outlines(layout, lo: float, hi: float, tol: float) -> list:
    """像玻璃那么大的闭合多段线 → [(一圈的边, 外接框)]（从大到小）。带凸度的段是圆弧。"""
    out = []
    for e in layout:
        t = e.dxftype()
        if t not in ("LWPOLYLINE", "POLYLINE"):
            continue
        try:
            if t == "POLYLINE" and not e.is_2d_polyline:
                continue
            closed = bool(e.closed) if t == "LWPOLYLINE" else bool(e.is_closed)
            edges = []
            for v in e.virtual_entities():
                vt = v.dxftype()
                if vt == "LINE":
                    a, b = xy(v, v.dxf.start), xy(v, v.dxf.end)
                    if _dist(a, b) > 1e-9:
                        edges.append(shapes.line(a, b))
                elif vt == "ARC":
                    sp, ep = v.start_point, v.end_point
                    edges.append(shapes.arc(xy(v, v.dxf.center), float(v.dxf.radius), (float(sp.x), float(sp.y)),
                                            (float(ep.x), float(ep.y)), ccw=not flip(v)))
                if len(edges) > _POLY_MAX_SEGS:
                    break
            if len(edges) < 2 or len(edges) > _POLY_MAX_SEGS:
                continue
            if not closed and _dist(edges[0].a, edges[-1].b) > tol:
                continue
            ring = shapes.chain(edges, tol)
            if not ring:
                continue
            box = shapes.bbox(ring)
        except Exception:  # noqa: BLE001 - 畸形多段线跳过
            continue
        w, h = box[2] - box[0], box[3] - box[1]
        if lo <= w <= hi and lo <= h <= hi:
            out.append((ring, box))
    out.sort(key=lambda it: -_box_area(it[1]))
    return out


def _polyline_figures(layout, figures: list, circles: list, texts: list, notes: dict, used_text: set, cdims: list,
                      dims: list, p: dict, label_re, qty_re, fig_re, lo: float, hi: float) -> list:
    """标了尺寸、却没写编号的闭合多段线也是一片（2026-11-16）。

    客户的加工图常常不写玻璃编号：多段线画外形、圆画孔、标注写尺寸，或者片里写一句「M3弧型=1件」——原先编号那几条路
    （`pieces`、沿线走）都要先有一条像编号的字，这种图整份读出来是空的。凭据占一样才认：有一条线性标注量的正是它的宽或高；
    图上给它的弧标了半径 / 直径 / 弧长；里面写着「名字=N件」（最里面那一圈才算、一圈里两句的不算）。
    已经认成一片的（按线拼的环、沿线走出来的、圆）、落在一片里面的（里圈、挖缺）、套着一片的（外框）都不再算。"""
    tol = max(float(p["snap"]), 1.0)
    cands = _polyline_outlines(layout, lo, hi, tol)
    if not cands:
        return []
    reach = float(p["dim_reach"])
    tol_mm, tol_ratio = float(p["radius_tol_mm"]), float(p["radius_tol_ratio"])
    clamp_r = float(p["clamp_arc_max_r"])
    space = str(layout.name)
    by_meas: dict = defaultdict(list)
    for a, b, _m, meas, literal, _axis in dims:
        if not literal:                     # 整个换成字的标注（「宽度（W）」）量的是占位的示意，不算凭据
            by_meas[int(round(meas))].append((a, b, meas))
    title_re, stops = _title_re(p)
    polys = [shapes.polygon(ring) for ring, _box in cands]
    try:
        cfg_re = re.compile(str(p.get("config_text_pattern") or "")) if str(p.get("config_text_pattern") or "").strip() else None
    except re.error:
        cfg_re = None
    cfg_max = int(p.get("config_text_max_chars") or 0)

    def holds(k: int, q) -> bool:
        return _inside(q, cands[k][1]) and point_in_polygon(q[0], q[1], polys[k])

    # 「名字=N件」归围着它的最里面那一圈
    titles: dict = defaultdict(list)
    for i, (a, s) in enumerate(texts):
        if i in used_text or _title_of(s, title_re, stops) is None:
            continue
        best = None
        for k in range(len(cands) - 1, -1, -1):         # 从小到大：第一个围着它的就是最里面那一圈
            if holds(k, a):
                best = k
                break
        if best is not None:
            titles[best].append(i)

    def sized(box) -> bool:
        for side in (box[2] - box[0], box[3] - box[1]):
            for key in (int(round(side)) - 1, int(round(side)), int(round(side)) + 1):
                for a, b, meas in by_meas.get(key, ()):
                    if abs(meas - side) <= 1.0 and max(_gap_to_box(a, box), _gap_to_box(b, box)) <= reach:
                        return True
        return False

    out: list = []
    for k, (ring, box) in enumerate(cands):
        known = figures + out
        if any(_box_inside(box, f.bbox, tol=1.0) or _box_inside(f.bbox, box, tol=1.0)
               or all(abs(u - v) <= 1.0 for u, v in zip(box, f.bbox)) for f in known):
            continue
        marks = [(e.center[0], e.center[1], e.radius) for e in ring if e.kind == "arc" and e.center is not None]
        if len(titles[k]) >= 2:
            continue
        proof = bool(titles[k]) or sized(box) or any(
            d.kind != "angle" and _marks_hit(marks, d.center, d.radius, tol_mm, tol_ratio) for d in cdims)
        w, h = box[2] - box[0], box[3] - box[1]
        if not proof and cfg_re is not None:
            frac = float(p["hole_max_frac"]) * min(w, h)
            holes_in = sum(1 for c, r in circles if 2 * r <= frac and holds(k, c))
            # 那句字要落在最里面这一圈（`cands` 从大到小排，后面更小的一圈也围着它就不算这一圈的）
            said = any(len(s) <= cfg_max and cfg_re.search(s) and holds(k, a)
                       and not any(holds(j, a) for j in range(k + 1, len(cands)))
                       for i, (a, s) in enumerate(texts) if i not in used_text)
            proof = holes_in >= 2 and said
        if not proof:
            continue
        small = [e for e in ring if e.kind == "arc" and e.radius <= clamp_r]
        fillets = {id(e) for e in small if shapes.is_fillet(ring, e, tol)}
        f = Figure(width=round(w, 2), height=round(h, 2), space=space, bbox=box, shape=_edges_shape(ring, clamp_r))
        clamp_centers = _count_clamps(f, [e.center for e in small if id(e) not in fillets], box,
                                      float(p["clamp_group_gap"]), float(p["corner_frac"]))
        _count_holes(f, circles, box, clamp_centers, float(p["clamp_group_gap"]), float(p["hole_max_frac"]),
                     holds=lambda q, k=k: holds(k, q))
        _apply_shape(f, ring, tol)
        inside = [i for i, (a, _s) in enumerate(texts) if i not in used_text and holds(k, a)]
        _take_texts(f, inside, texts, notes, used_text, label_re, qty_re, fig_re)
        out.append(f)
    return out


def _attach_curves(space: str, figures: list, cdims: list, dim_words: list, notes: dict, texts: list, used_text: set,
                   p: dict, out: FeatureIndex) -> None:
    """半径 / 直径 / 弧长 / 角度标注与写成字的那几条，挂到它说的那一片上（2026-11-16）。

    标注先按圆心与半径配轮廓上的弧（与整圆）；量的是这一片的孔的（圆心落在孔上）不另写——孔径那一格已经有了；
    配不上的、和写成字的，挂给离它最近的那一片（不超过 `dim_reach`，落在外接框里就是 0）；都挂不上进 `out.loose_dims`。
    线性标注上改写的、带着字的那一串（「弧形2782」）同样挂给最近的那一片，挂不上的不提。"""
    tol_mm, tol_ratio = float(p["radius_tol_mm"]), float(p["radius_tol_ratio"])
    reach = float(p["dim_reach"])
    for d in cdims:
        owner = None
        if d.kind != "angle":
            owner = next((f for f in figures if _marks_hit(f.arc_marks, d.center, d.radius, tol_mm, tol_ratio)), None)
            if owner is None and d.center is not None and d.kind in ("radius", "dia") and any(
                    _dist(hp, d.center) <= max(tol_mm, 1.0) for f in figures for hp in f.hole_points):
                continue                    # 标的是一个孔的直径
        if owner is None and d.pts:
            owner = _nearest_figure(figures, d.pts, reach)
        if owner is not None:
            _add_curve(owner, d.text)
        else:
            out.loose_dims.append((space, d.pts[0] if d.pts else (0.0, 0.0), d.text))
    for a, b, word in dim_words:
        owner = _nearest_figure(figures, [a, b], reach)
        if owner is not None:
            _add_curve(owner, word)
    for i, parts in notes.items():
        if i in used_text:
            continue
        a = texts[i][0]
        owner = _nearest_figure(figures, [a], reach)
        for part in parts:
            if owner is not None:
                _add_curve(owner, part)
            else:
                out.loose_dims.append((space, a, part))
        used_text.add(i)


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
    # 详图框里的半径 / 弧长标注，详图那一层已经读成了这一片的弯钢半径与弧长：不再当「没挂到哪一片上的」（2026-11-16）
    if index.loose_dims:
        index.loose_dims = [it for it in index.loose_dims
                            if not any(it[0] == d.space and _inside(it[1], d.frame, 0.5) for d in kept)]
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
