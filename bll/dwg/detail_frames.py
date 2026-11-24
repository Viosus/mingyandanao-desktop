# -*- coding: utf-8 -*-
"""加工图插件那种「一片一张详图」的图纸：编号小表落在哪个打印外框里，框里的尺寸标注就是这一片的（2026-11-09）。

**由来**：比对组「天津武清区示范区」。用户：「用户反应没法把任何一张图纸和其中 excel 的尺寸表进行核对，他们把图纸放进核对框1，
excel 放进核对框2……目前 excel 表是正确的尺寸，往后需要直接根据图纸出表，所以这次要改进整理和核对两个系统。」
那五份 DWG 是幕墙加工图插件出的（图层 `JG_加工图$…`）：每片玻璃一个闭合的「打印外线」矩形框，框里是这一片的正面视图、
A-A / B-B 剖面、尺寸标注，框的一角一张小表「序号 | 铝板编号 | 数量 | 备注」，值那一行写着编号「1F玻璃-1A」和数量。
原先程序按轮廓读出了每一片的外形（`features`），可编号在小表里、不在轮廓里，一片都配不上编号——核对框里「图纸那一边没有逐片明细」，
报告一条逐片比对都没有。

**怎么认**（确定性的，参数在 `config/dwg.yaml` 的 `detail_frames` 段，代码层 `DEFAULTS` 同值）：
1. **编号小表**：一格的字整格就是 `no_headers` 之一（铝板编号 / 玻璃编号 / 编号…），同一行（差不到 0.6 个字高）右边不远处有一格是
   `qty_headers` 之一（数量 / 块数…）；值那一行是紧挨着表头（`value_gap_min_h`～`value_gap_max_h` 个字高）、横向落在表头那一格范围里的字。
   **值要像一个编号**：值没有数字、是表头词或 `label_words` 里的标签词（日期 / 比例 / 图号…）、是日期或比例的样子，就换表头
   另一边找；两边都不成这张表不认、说一句（`notes`）——图签「编号 | XM-2026-01 | 数量 | 1 / 日期 | 2026.11 | 比例 | 1:100」原先把
   下一行的标签「日期」读成了玻璃编号（2026-11-09 复核 reader-4）。日期**只认年份在前**（19xx / 20xx 开头）的写法，「12-01」
   「1103-05」「301-2」「15.02」这类楼层-序号的编号照读（第二轮复核）。同一行数量那一格读得出数（数后面可以跟 `qty_units` 里的单位）
   的那一边优先；两边都读不出数（空着、「1套」「若干」）而值像编号：**照读这一片、数量记空、说一句**（第二轮复核口径 3：第一轮
   整片不读，核对时成了「核对框 2 有、核对框 1 没有」）。
   **表头下面不止一行值的不是「一片一张」**（那是一张清单），整张不认，说一句。
   同一张表叠着画了两遍（复制粘贴留下的重复对象）只算一张（编号相同、表的范围重合，2026-11-09 复核 reader-12）。
   LibreDWG 转的图（网页版、Win7 走它）里汉字写成 `\\U+XXXX`：字先解码再认（`dxf_reader.decode_cad_escapes`），
   每一格的宽也按解过码的字量（ezdxf 按原文估宽，一个汉字算 7 个字符，2026-11-09 复核 critic-2）。
2. **这一片的框**：包住整张小表、面积够大（`frame_area_factor` 倍以上）的闭合正放矩形里**最里面**那一个（多段线的点按 OCS→WCS 换过，
   镜像过的外框照样认，2026-11-09 复核 reader-11）；一个框里落着两张小表的不认（分不清哪条标注是哪一片的，不猜，说一句）。
   没有框的小表也说一句。**不按远近配**（`sheets.py` 口径 2）。框里另有别的带编号的玻璃（图幅外框套着几片玻璃、小表是材料表）
   由 `features.merge_details` 认出来、不按详图读（那一层才有轮廓上的编号，2026-11-09 复核 reader-1）；框里除了正面那一圈
   **另画着两片以上像一片玻璃大小的闭合轮廓**（不带编号也算：两边都不小于 `front_min_width`、长边不到正面那一圈一半的不算、
   套在它里面的里圈不算、碰着编号小表的边框不算）这一层自己就不认、说一句（第二轮复核 reader-1：原先把整张图幅认成一片、
   框里三圈轮廓连孔一起删了）。
3. **框里的标注**（DIMENSION 的定义点在框里）——**数照图上印出来的字**（2026-11-09 复核约定 B：员工表抄的就是图上印的字，
   2P / 4P / 第五份的标注样式 dimdec=0，印「300」「5844」「R400」，组码 42 是 300.3121 / 5843.9015 / 400.4281）：
   - 没改写的：先读标注几何块（`*D…`）里的 MTEXT / TEXT（印出来的就是它）；读不到、或它和组码 42 差得离谱（块过时）就按这条标注
     自己的 dimdec / dimzin / dimrnd / dimlfac（实体覆盖压过标注样式，再退到文件头的同名变量）把组码 42 排成字；
   - 改写成数字的取写着的数（「3×400=1200」取等号后面那个）；改写成字母 / 汉字、或一句里几个数分不清的（「宽度（W）」「2-1200」）
     不用、记一句「写的是字」——参数化模板图那种占位标注因此读不出尺寸；
   - 高 = 竖向标注里最大的；宽 = 横向标注里最大的（平的玻璃）。**拿正面那一圈核**（2026-11-09 复核 reader-2）：找到正面那一圈时，
     最大那条横向标注和它的宽对不上（链式分段、孔位标注）就不当宽、空着说一句；没找到正面那一圈、框里却有一圈像玻璃大小的闭合轮廓时，
     宽 / 高要对得上那一圈的宽 / 高或它的一条横 / 竖边（平行四边形的栏板每条竖边各标一条），对不上空着说一句；
     框里一圈闭合轮廓都没有（真图上那几片异形正面画得不闭合，1103 栏杆玻璃1）照最大那条取。拿来核的那一圈（替身）不碰编号小表、
     长边不小于最大那条标注的一半——小表外面那一圈边框、200×200 的节点框不是这片玻璃，不拿它核（第二轮复核）；
   - **弯玻璃**：带「弧长」字样的角度标注（插件写「弧长859.8」「弧长728、半径8885.9」，字可能带 MTEXT 字体码）与 ARC_DIMENSION
     是弧长；半径标注（dimtype 4；直径标注 dimtype 3 的圆心是两个定义点的中点、半径取一半）的圆心到这段弧两个端点的距离都等于它的半径
     （`radius_tol_*` 以内），才算这段弧的半径——**每段弧取误差最小的那条**（2026-11-09 复核 reader-5：R12000 的 18 厚玻璃，
     内外两条半径都落在 24 mm 的容差里，原先取第一条，外面那段弧配上 R11982）；一条半径只给首尾相接的一串弧共用（同一段弧分两半标），
     不给另一面的弧；弧长文字里写了半径的以文字为准。框里还会有别的半径（正面斜顶边那条 R7800，2P 栏杆-20），按「最大的那个」取就错。
     弧分两种：落在正面视图高度范围里（竖向整高标注的上下沿以内）的是**轮廓的一条弧边**（异形，1103 栏杆玻璃1 的 R7583），
     落在外面的是**平面剖面上的弯弧**。首尾相接、同圆心同半径的几段先并成一段（弧长相加，2026-11-09 复核 reader-7）。
     弯弧取外面那一面（最长的那段）：宽 = 外面的弧长、弯钢半径 = 外面的半径（员工表 1F玻璃-4A 写 R3750 / 859.8，图上外面
     R3750 弧长 859.8、里面 R3732 弧长 855.7）；里面那一面只用来算厚度，没标半径也不碍事；
     `radius_text` 是图上印出来的那个半径，规整成「R」+ 数（1F 印「R3750.0」就是「R3750.0」）。
     ARC_DIMENSION 没配上半径标注时，用它自带的圆心（defpoint4）量出半径、按这条标注的显示精度排；图上没印，`radius_text` 留空、
     说一句（第二轮复核口径 4：第一轮半径空着）；
   - 外面那一面（**最长那一串**）弯弧是首尾相接的几段、半径不一样（S 弧，2P 栏杆-05「弧长728、半径8885.9」+「弧长728、半径5619.1」）：
     **没有一个弯钢半径**；里面那一面分两半标、两半都没标半径（并不成一段）的只用来算厚度，不算 S 弧（第二轮复核）。S 弧
     宽、半径留空、每一段写进 `arcs`（员工表上这 11 片宽高都空着、配置后面写「S弧」）；弯弧加起来比横向的弦长还短（弧没标全，
     `arc_incomplete`）同样留空。**S 弧只是这两种**；只有一段弧、没配上半径的照普通弯玻璃（宽写那段弧长、半径空着），
     几段弧不同心的宽空着、说一句（2026-11-09 复核 takeoff-7）；
   - 平面上一段弧都没标（只标了半径、弧长写成了普通字）、框里却有半径标注落在正面高度范围外：照弯玻璃认、半径记下、宽空着、说一句
     （2026-11-09 复核 reader-6；原先当成平玻璃、半径静默丢掉）。标注点落在正面那一圈上、或圆心半径都对得上那一圈里的一段弧边的
     不算——那是平玻璃拱形顶边的半径（标注点在弧顶、比竖向整高标注的上沿还高，第二轮复核）。
4. **形状**：框里连续线型（不是虚线）的直线、圆弧、多段线拼成的闭合环里，高度等于这一片的高、宽不小于 `front_min_width` 的
   最大那一圈是正面视图；每条直线横平竖直、每条圆弧都不大于门夹缺口的半径（`features` 段 `clamp_arc_max_r`，门夹、小圆角不算异形，
   同 `features` 的判法）= 矩形，否则异形；找不到正面那一圈时，有弧边就是异形，否则不说（`shape` 空）。
   异形片几条竖边长短不一（平行四边形的栏板 1141.2 / 1142.9）记进 `heights`——高取最长的，员工有两片取了左边那条，核对时几条都认。
   宽或高不超过 `thickness_max` 的窄条（宽 100 的电梯玻璃条）：正面那一圈量得到时，和它对得上的那几条小标注就是宽 / 高、不当厚度
   （2026-11-09 复核 reader-8）。宽（横条是高）连 `front_min_width` 都不到的（80、60 宽）：正面、剖面两个细长环都有时，
   横截那条最大的小标注对得上哪一圈的窄边、长边对得上整高（横条是整宽），哪一圈就是正面（`_strip_front`，第二轮复核）。
5. **玻璃总厚**：剖面上标的厚度——`thickness_min`～`thickness_max` 之间、两个定义点都落在**剖面那个细长的轮廓**（短边不超过
   `thickness_max`、不是正面那一圈）上的小标注，照图上印的数（2026-11-09 复核 reader-9：原先框里所有小标注都算、不取整，
   清单里印「18.0000002237793」「91.0078935277998」）——与内外两面的半径差，交给出表那一边按厚度认配置（`bll/formats/detail_takeoff.py`）。

**做不到的，说在明处**：「反弯」认不出（2P 那一串栏杆里反弯的那几片弧心都在弦的下面，可 2P 的「玻璃-xx」、4P 弧心有上有下、员工都没标反弯——
员工是照栏杆的走向判的，图上没有确定的依据，不猜）；配置不在这一层（图上的配置写在节点图里，出表那一层按厚度认）；
宽不到 `front_min_width` 的窄条只画了一个细长环（没画剖面）时分不出是正面还是剖面，正面那一圈认不出（宽空着、说一句）；
只验过这一家绘图室（这一组五份图纸、一个插件），别的插件、别的写法没样本。产出恒「程序从图上读的、未经核对」（2026-09-14 口径）。

**快**（2026-11-09 复核 reader-10）：标注的位置、文字先整份算一遍，框按横坐标排好二分着取；原先每一框都把整层标注拆一遍，
400 框 9.7 秒。

零 Qt、不读库、不写文件（铁律 9）。
"""
from __future__ import annotations

import bisect
import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from bll.dwg.dxf_reader import decode_cad_escapes, mtext_plain, plain_mtext_text, strip_text_codes
from bll.dwg.geom import dwg_params, xy

log = logging.getLogger(__name__)

DEFAULTS: dict = {
    # 关掉 = 不认「一片一张」的详图（老行为）
    "enabled": True,
    # 小表里编号那一格的表头：**整格就是**这几个词之一（去掉空白后判等，不认「包含」——「加工图编号」不是）
    "no_headers": ["铝板编号", "玻璃编号", "板块编号", "面板编号", "编号"],
    # 这几个具体的表头是插件那种详图表；表头只是光秃秃的「编号」（图签、材料表也这么写）时收严两条：框里另有一圈玻璃大小的
    # 闭合轮廓就不按详图读、正面那一圈自己带着别的编号也不按详图读（2026-11-09 第三轮复核：原先图幅里一片带编号的玻璃被
    # 改成图签上的号，另一片不带编号的连孔一起静默丢掉；真图纸 337 个详图框全是「铝板编号」，不受影响）
    "specific_no_headers": ["铝板编号", "玻璃编号", "板块编号", "面板编号"],
    "qty_headers": ["数量", "块数", "片数", "件数"],
    "note_headers": ["备注"],
    # 数量那一格：数后面可以跟的单位（2026-11-09 复核 reader-14）
    "qty_units": ["块", "片", "件", "樘"],
    # 值那一行不是玻璃编号的标签词（图签下一行的「日期 | 比例」，2026-11-09 复核 reader-4）
    "label_words": ["日期", "比例", "图号", "图名", "设计", "制图", "审核", "校对", "批准", "版本", "工程名称", "项目名称"],
    # 同一行的表头最远隔几个字高；值那一行离表头几个字高
    "row_reach_h": 20.0,
    "value_gap_min_h": 1.0,
    "value_gap_max_h": 4.0,
    # 框（闭合正放矩形）的边长下限（图纸单位，一般是 mm）；比小表大多少倍才算是这一片的框
    "min_frame": 200.0,
    "frame_area_factor": 4.0,
    # 正面视图那一圈的宽（横条是高）不小于这么多才认（mm；剖面那几个细长框不当正面，2026-11-09 复核 reader-14）
    "front_min_width": 100.0,
    # 框里除了正面那一圈另画着这么多片（以上）像一片玻璃大小的闭合轮廓：这是图幅，不是一片一张的详图（2026-11-09 第二轮复核）
    "sheet_extra_loops": 2,
    # 「像这片玻璃」：长边不小于正面那一圈（找不到时是最大那条标注）的这个比例；没找到正面那一圈时拿来核的替身同样要过这一条
    "glass_like_frac": 0.5,
    # 细长环（窄条的正面、剖面）：长边至少是短边的这么多倍（2026-11-09 第二轮复核）
    "slim_ratio": 2.0,
    # 整高 / 整宽标注：不小于这个方向上最大那条的这个比例（链式的分段标注不算）
    "overall_frac": 0.8,
    # 同一条边的几条标注差不到这么多算一样长（mm）
    "same_tol": 0.5,
    # 弧长 / 半径写在标注文字里的写法
    "arc_length_pattern": r"弧长\s*[:：=]?\s*(\d+(?:\.\d+)?)",
    "arc_radius_pattern": r"半径\s*[:：=]?\s*[Rr]?\s*(\d+(?:\.\d+)?)",
    # 半径标注的圆心到弧端点的距离与半径差多少以内算是这段弧的（mm，或半径的这个比例，取大的）
    "radius_tol_mm": 2.0,
    "radius_tol_ratio": 0.002,
    # 首尾相接（mm）
    "snap": 0.5,
    # 剖面上标的玻璃厚度落在这个范围里（mm）
    "thickness_min": 3.0,
    "thickness_max": 120.0,
}

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 值那一格是日期 / 比例的样子（图签那一行的值），不是玻璃编号。日期**只认年份在前、19xx / 20xx 开头**的写法
#: （2026.11、2026-11-09、2026年11月9日）：「12-01」「1103-05」「301-2」「15.02」这类「楼层-序号」的纯数字编号照读
#: （2026-11-09 第二轮复核：原先按「两到四位数 + 分隔 + 一两位数」认日期，这几片整片不读）
_DATE_RE = re.compile(r"^(?:19|20)\d{2}[./\-年](?:0?[1-9]|1[0-2])(?:月|[./\-月](?:0?[1-9]|[12]\d|3[01])日?)?$")
_RATIO_RE = re.compile(r"^\d+(?:\.\d+)?[:：]\d+(?:\.\d+)?$")


def load_params(overrides: dict | None = None) -> dict:
    """限值 / 词表现读现用（铁律 4）；读法同 `pieces` / `features`（`geom.dwg_params`）。"""
    return dwg_params("detail_frames", DEFAULTS, overrides)


@dataclass
class DetailPiece:
    """一片玻璃的详图：编号小表 + 框里的标注读出来的。宽、高、半径都是**图上印出来的那个数**（2026-11-09 复核约定 B）。"""

    glass_no: str = ""
    qty: int | None = None             # 小表上写的数量；认不出数是 None（不按 1 算）
    remark: str = ""                   # 小表「备注」那一格
    width: float | None = None         # 平的：横向整宽标注；弯的：外面那一面的弧长
    height: float | None = None        # 竖向整高标注里最长的
    radius: float | None = None        # 弯钢半径（外面那一面）
    #: 图上印出来的弯钢半径原文，规整成「R」+ 数（1F 印「R3750.0」就是 "R3750.0"、4P 印「R400」）；没有是空串
    radius_text: str = ""
    #: `radius` 是按 ARC_DIMENSION 自带的圆心量出来的、图上没印（`radius_text` 空着；2026-11-09 第二轮复核口径 4，
    #: 下游别去比 flags 的字）
    radius_from_center: bool = False
    curved: bool = False               # 平面上有弯弧
    #: 平面上的弯弧（S 弧 / 多段弧时每一段一条）：(弧长, 半径或 None)
    arcs: list[tuple[float, float | None]] = field(default_factory=list)
    multi_arc: bool = False            # 几段半径不一样的弧首尾相接（S 弧）：没有一个弯钢半径
    #: 平面弧加起来比弦长短（弧没标全）：同样是 S 弧，宽、半径留空（2026-11-09 复核 takeoff-7，别去比 flags 的字）
    arc_incomplete: bool = False
    shape: str = ""                    # 矩形 / 异形 / 判不出是空串
    heights: list[float] = field(default_factory=list)   # 几条整高竖边各多长（异形时可能不一样）
    #: 宽1、宽2…、高1、高2…（2026-11-24，图纸清单与玻璃尺寸表分列用，`features.side_lists`）：平玻璃的异形片几条整高竖边
    #: 长短不一时，**从左到右**照竖向整高标注印的数（`heights` 是从大到小、给核对用的，别拿它的先后）。只有一个值的空着
    box_widths: list[float] = field(default_factory=list)
    box_heights: list[float] = field(default_factory=list)
    #: 剖面上标的厚度与内外两面的半径差（给出表那边按厚度认配置）
    thickness: list[float] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)       # 要注意的（人话，进清单与备注）
    frame: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    #: 正面视图那一圈的包围盒（找到了的话；编号对照图画圈的位置），没找到是框
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    space: str = "Model"
    #: 编号小表的表头是插件那种具体的（`specific_no_headers`）；光秃秃的「编号」是 False——`features.merge_details`
    #: 遇到正面那一圈自己带着别的编号时不并（2026-11-09 第三轮复核）
    specific_header: bool = True

    @property
    def s_arc(self) -> bool:
        """S 弧：几段半径不一样（`multi_arc`）或弧没标全（`arc_incomplete`）。员工表上这几片宽高都空着、配置后面写「S弧」。"""
        return bool(self.multi_arc or self.arc_incomplete)


@dataclass
class DetailIndex:
    pieces: list[DetailPiece] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.pieces)


# ---------------------------------------------------------------- 小工具

def _plain(e) -> str:
    """一条文字的纯文字（去掉空白）：MTEXT 走 `mtext_plain`（编号写成了 `{\\fSimSun|…;示范区}1F-…`，`strip_text_codes`
    只管单行文字的 %% 码，剥不掉这种字体码；LibreDWG 转的图里中文是 `\\U+XXXX`，两条都先解它，2026-11-09 复核 critic-2）。"""
    try:
        raw = mtext_plain(e) if e.dxftype() == "MTEXT" else strip_text_codes(str(e.dxf.text or ""))
    except Exception:  # noqa: BLE001 - 畸形文字跳过
        raw = ""
    return re.sub(r"\s+", "", str(raw or ""))


def _dim_text(e) -> str:
    """标注上改写的字（解过 `\\U+`、去掉 MTEXT 格式码）；没改写是空串或「<>」。"""
    raw = str(e.dxf.get("text", "") or "")
    if not raw:
        return ""
    return plain_mtext_text(raw)


def _extent(e):
    """实体的包围盒 (x0, y0, x1, y1)；算不出回 None。"""
    try:
        from ezdxf import bbox as ebbox

        b = ebbox.extents([e], fast=True)
    except Exception:  # noqa: BLE001
        return None
    if not b.has_data:
        return None
    return (float(b.extmin.x), float(b.extmin.y), float(b.extmax.x), float(b.extmax.y))


_ESCAPED_RE = re.compile(r"\\[UuMm]\+")


def _text_extent(e):
    """一条文字的包围盒。原文里带 `\\U+` / `\\M+`（LibreDWG 写的汉字）时按解过码的字量：ezdxf 按原文估宽，一个汉字算成
    7 个字符，没设宽度的 MTEXT 小表那一格就宽出好几倍、横着罩住旁边「序号」那一格，编号读成了「1」（2026-11-09 复核 critic-2）。"""
    try:
        raw = str((e.text if e.dxftype() == "MTEXT" else e.dxf.text) or "")
    except Exception:  # noqa: BLE001
        raw = ""
    if not _ESCAPED_RE.search(raw):
        return _extent(e)
    try:
        c = e.copy()
        if e.dxftype() == "MTEXT":
            c.text = decode_cad_escapes(raw)
        else:
            c.dxf.text = decode_cad_escapes(raw)
        box = _extent(c)
    except Exception:  # noqa: BLE001 - 复制不了就照原文量
        box = None
    return box if box is not None else _extent(e)


def _pt(p) -> tuple[float, float]:
    return (float(p[0]), float(p[1]))


def _inside(p, box, margin: float = 0.5) -> bool:
    return box[0] - margin <= p[0] <= box[2] + margin and box[1] - margin <= p[1] <= box[3] + margin


def _box_in(inner, outer, margin: float = 0.5) -> bool:
    return (inner[0] >= outer[0] - margin and inner[1] >= outer[1] - margin
            and inner[2] <= outer[2] + margin and inner[3] <= outer[3] + margin)


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _close(a: float, b: float) -> bool:
    """两个长度对得上：差不到 max(2 mm, 1%)（同正面那一圈按高度认的容差；真图 2P 栏杆-27 整高标注与轮廓差 1.01 mm）。"""
    return abs(a - b) <= max(2.0, 0.01 * max(abs(a), abs(b)))


def _rect_of(e, min_side: float):
    """闭合、正放的矩形多段线 → 包围盒（WCS）；不是回 None。

    点过 `geom.xy`（OCS→WCS）：extrusion=(0,0,-1) 的外框存的 x 是反号的，原样取出来表明明在框里却说「不在任何一个外框里」
    （2026-11-09 复核 reader-11，同 `features` / `sheets` 的判据）。"""
    t = e.dxftype()
    try:
        if t == "LWPOLYLINE":
            pts = [xy(e, (float(p[0]), float(p[1]))) for p in e.get_points("xy")]
            closed = bool(e.closed)
        elif t == "POLYLINE":
            if not e.is_2d_polyline:
                return None
            pts = [xy(e, (float(v.dxf.location[0]), float(v.dxf.location[1]))) for v in e.vertices]
            closed = bool(e.is_closed)
        else:
            return None
    except Exception:  # noqa: BLE001
        return None
    if len(pts) == 5 and math.dist(pts[0], pts[-1]) < 1e-6:
        pts, closed = pts[:4], True
    if not closed or len(pts) != 4:
        return None
    xs = sorted({round(p[0], 3) for p in pts})
    ys = sorted({round(p[1], 3) for p in pts})
    if len(xs) != 2 or len(ys) != 2:
        return None
    box = (xs[0], ys[0], xs[1], ys[1])
    if box[2] - box[0] < min_side or box[3] - box[1] < min_side:
        return None
    return box


@dataclass
class _Text:
    s: str
    x: float
    y: float
    h: float
    box: tuple[float, float, float, float]


@dataclass
class _Table:
    no: str
    qty: int | None
    note: str
    box: tuple[float, float, float, float]
    #: 数量那一格写着的原文（数量读不出数时拿它说一句；空着是空串）
    qty_text: str = ""
    #: 编号那一格的表头是 `specific_no_headers` 之一（插件那种详图表）；光秃秃的「编号」是 False（2026-11-09 第三轮）
    specific: bool = True


class _ByX:
    """按横坐标排好的一串东西，二分着取一段横坐标范围里的（2026-11-09 复核 reader-10：原先每一框 / 每个表头都把整层扫一遍）。"""

    def __init__(self, items: list, key):
        pairs = sorted(((float(key(it)), k) for k, it in enumerate(items)), key=lambda kv: kv[0])
        self._xs = [x for x, _k in pairs]
        self._items = [items[k] for _x, k in pairs]

    def between(self, lo: float, hi: float) -> list:
        i = bisect.bisect_left(self._xs, lo)
        j = bisect.bisect_right(self._xs, hi)
        return self._items[i:j]


def _texts(layout) -> list[_Text]:
    out = []
    for e in layout:
        t = e.dxftype()
        if t not in ("TEXT", "MTEXT"):
            continue
        s = _plain(e)
        if not s:
            continue
        box = _text_extent(e)
        if box is None:
            continue
        try:
            h = float(e.dxf.get("char_height", 0) if t == "MTEXT" else e.dxf.get("height", 0))
        except Exception:  # noqa: BLE001
            h = 0.0
        if h <= 0:
            h = max(1e-6, box[3] - box[1])
        out.append(_Text(s, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, h, box))
    return out


def _qty_of(text: str, units=("块", "片", "件", "樘")) -> int | None:
    """数量那一格 → 整数；数后面可以跟单位（`qty_units`）。别的写法（「两」「若干」）认不出、回 None，不按 1 算。"""
    words = "|".join(re.escape(u) for u in units if u)
    m = re.fullmatch(r"(\d+)" + (f"(?:{words})?" if words else ""), text or "")
    return int(m.group(1)) if m else None


def _value_ok(s: str, words: set) -> bool:
    """值那一格像一个玻璃编号：带数字、不是表头词 / 标签词（日期 / 比例…）、不是以冒号结尾的标签、不是日期或比例的样子
    （2026-11-09 复核 reader-4）。插件的编号都带汉字或字母（「示范区1F-栏杆玻璃32」「玻璃-01」），只是数字的编号
    （「12-01」「1103-05」）也照认——日期只认年份在前的写法（`_DATE_RE`，2026-11-09 第二轮复核）。"""
    if not s or not re.search(r"\d", s):
        return False
    if s in words or s.endswith((":", "：")):
        return False
    return not (_DATE_RE.match(s) or _RATIO_RE.match(s))


def _overlap(a, b) -> float:
    """两个框重合的面积占小的那一个的几成。"""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min(_area(a), _area(b))
    return (w * h) / small if small > 0 else 0.0


def _tables(texts: list[_Text], p: dict, notes: list[str]) -> list[_Table]:
    """编号小表（见文件头 1）。"""
    def norm(s) -> str:
        return re.sub(r"\s+", "", str(s))

    no_heads = {norm(s) for s in p["no_headers"]}
    specific = {norm(s) for s in p.get("specific_no_headers", [])}
    qty_heads = {norm(s) for s in p["qty_headers"]}
    note_heads = {norm(s) for s in p["note_headers"]}
    words = no_heads | qty_heads | note_heads | {norm(s) for s in p.get("label_words", [])}
    units = [str(u) for u in p.get("qty_units", []) if str(u)]
    reach = float(p["row_reach_h"])
    lo_gap, hi_gap = float(p["value_gap_min_h"]), float(p["value_gap_max_h"])
    heads = [t for t in texts if t.s in no_heads]
    if not heads:
        return []
    index = _ByX(texts, key=lambda t: t.x)

    def row_mate(head: _Text, names: set) -> _Text | None:
        """表头同一行（差不到 0.6 个字高、不超过 row_reach_h 个字高远）离它最近的那一格表头。"""
        got = [t for t in index.between(head.x - reach * head.h, head.x + reach * head.h)
               if t is not head and t.s in names and abs(t.y - head.y) <= 0.6 * head.h]
        return min(got, key=lambda t: abs(t.x - head.x)) if got else None

    def under(head: _Text, direction: int | None = None) -> list[_Text]:
        """横向落在表头这一格范围里、离表头 lo_gap～hi_gap 个字高的字（direction 给了就只认那一边）。"""
        half = (head.box[2] - head.box[0]) / 2 + 0.2 * head.h
        got = []
        for t in index.between(head.x - half, head.x + half):
            if t is head:
                continue
            dy = t.y - head.y
            if direction is not None and (dy > 0) != (direction > 0):
                continue
            if lo_gap * head.h <= abs(dy) <= hi_gap * head.h:
                got.append(t)
        return got

    out: list[_Table] = []
    lists = 0
    unknown: list[str] = []
    for head in heads:
        qty_head = row_mate(head, qty_heads)
        if qty_head is None:
            continue
        note_head = row_mate(head, note_heads)
        cands = under(head)
        if not cands:
            continue
        nearest = min(cands, key=lambda t: abs(t.y - head.y))
        first = 1 if nearest.y > head.y else -1
        got = None
        #: 值像编号、只是数量那一格空着或读不出数（「1套」「若干」）的那一边：两边都找过、没有数量读得出的才照它读这一片
        #: （数量记空、`_piece` 说一句；2026-11-09 第二轮复核口径 3：原先整片不读，核对时成了「核对框 2 有、核对框 1 没有」）
        fallback = None
        is_list = False
        for direction in (first, -first):
            vals = under(head, direction)
            if not vals:
                continue
            value = min(vals, key=lambda t: abs(t.y - head.y))

            def alike(t: _Text, value=value) -> bool:
                """和值那一格像是同一张表里的又一行：字高差不到三成（视图名、剖面名那些大字不算）。"""
                return t is not value and abs(t.h - value.h) <= 0.3 * value.h

            # 表头那一边不止一行值：这是一张清单（几片列在一张表里），不是「一片一张」的详图
            if any(alike(t) and abs(t.y - value.y) > 0.6 * value.h for t in vals) \
                    or any(alike(t) for t in under(value, direction)):
                is_list = True
                break
            if not _value_ok(value.s, words):
                continue                                  # 值那一格不像编号：这一边不是值那一行，换另一边找
            qv = sorted((t for t in under(qty_head, direction) if abs(t.y - value.y) <= 0.6 * value.h),
                        key=lambda t: abs(t.x - qty_head.x))
            qty = _qty_of(qv[0].s, units) if qv else None
            nv = sorted((t for t in under(note_head, direction) if abs(t.y - value.y) <= 0.6 * value.h),
                        key=lambda t: abs(t.x - note_head.x)) if note_head else []
            cand = (value, qv[0] if qv else None, nv[0] if nv else None, qty)
            if qty is not None:
                got = cand
                break
            if fallback is None:
                fallback = cand
        if is_list:
            lists += 1
            continue
        if got is None:
            got = fallback
        if got is None:
            unknown.append(nearest.s)
            continue
        value, qcell, ncell, qty = got
        parts = [head.box, value.box, qty_head.box] + [c.box for c in (qcell, ncell) if c is not None]
        box = (min(b[0] for b in parts), min(b[1] for b in parts), max(b[2] for b in parts), max(b[3] for b in parts))
        out.append(_Table(no=value.s, qty=qty, note=ncell.s if ncell is not None else "", box=box,
                          qty_text=qcell.s if qcell is not None else "", specific=head.s in specific))
    if lists:
        notes.append(f"有 {lists} 张编号表下面不止一行（是清单，不是一片一张的详图），没按详图读。")
    if unknown:
        shown = "、".join(dict.fromkeys(unknown[:5]))
        notes.append(f"有 {len(unknown)} 张「编号 | 数量」表认不出是哪一片（值那一行不像编号；"
                     f"表头旁边写着 {shown}），没按详图读。")
    # 同一张表叠着画了两遍（复制粘贴留下的重复对象）：编号相同、范围重合的只算一张（2026-11-09 复核 reader-12）
    uniq: list[_Table] = []
    for tb in out:
        if any(u.no == tb.no and _overlap(u.box, tb.box) >= 0.5 for u in uniq):
            continue
        uniq.append(tb)
    return uniq


# ---------------------------------------------------------------- 标注：图上印出来的那个数（约定 B）

def _style_value(ov, doc, name: str, default):
    """标注样式的一项：实体覆盖 / 标注样式（`DimStyleOverride.get`）→ 文件头的同名变量 → DXF 的缺省。"""
    v = None
    if ov is not None:
        try:
            v = ov.get(name)
        except Exception:  # noqa: BLE001
            v = None
    if v is None and doc is not None:
        try:
            v = doc.header.get("$" + name.upper())
        except Exception:  # noqa: BLE001
            v = None
    return default if v is None else v


def _dim_format(e, doc) -> tuple[int, int, float, float]:
    """(dimdec, dimzin, dimrnd, dimlfac)：这一条标注排字用的那几项（实体覆盖压过标注样式）。"""
    try:
        ov = e.override()
    except Exception:  # noqa: BLE001 - 标注样式表坏了：退到文件头、再退到缺省
        ov = None
    try:
        dec = max(0, min(8, int(_style_value(ov, doc, "dimdec", 4))))
    except (TypeError, ValueError):
        dec = 4
    try:
        zin = int(_style_value(ov, doc, "dimzin", 0))
    except (TypeError, ValueError):
        zin = 0
    try:
        rnd = abs(float(_style_value(ov, doc, "dimrnd", 0.0)))
    except (TypeError, ValueError):
        rnd = 0.0
    try:
        lfac = abs(float(_style_value(ov, doc, "dimlfac", 1.0))) or 1.0
    except (TypeError, ValueError):
        lfac = 1.0
    return dec, zin, rnd, lfac


def format_measure(meas: float, dec: int, zin: int = 0, rnd: float = 0.0, lfac: float = 1.0) -> str:
    """组码 42 → 照 AutoCAD 的排法印出来的那串数：乘 dimlfac、按 dimrnd 取整、留 dimdec 位小数（四舍五入），
    dimzin 带 8 去尾零、带 4 去前导零。"""
    try:
        v = Decimal(repr(float(meas) * float(lfac or 1.0)))
        if rnd and rnd > 0:
            step = Decimal(repr(float(rnd)))
            v = (v / step).to_integral_value(rounding=ROUND_HALF_UP) * step
        q = v.quantize(Decimal(1).scaleb(-int(dec)), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, OverflowError):
        return ""
    s = format(q, "f")
    if s.startswith("-0") and q == 0:
        s = s[1:]
    if zin & 8 and "." in s:
        s = s.rstrip("0").rstrip(".")
    if zin & 4 and s.startswith("0."):
        s = s[1:]
    return s


def _measured(e) -> float | None:
    try:
        v = float(e.dxf.actual_measurement)
    except Exception:  # noqa: BLE001 - 没有组码 42 的不算
        return None
    return v if v > 0 else None


def _block_number(e, txt: str) -> str | None:
    """标注几何块（`*D…`）里印出来的那个数的原文；改写里带「<>」的（「弧长<>」）先去掉前后那两截。读不到回 None。"""
    try:
        blk = e.get_geometry_block()
    except Exception:  # noqa: BLE001
        return None
    if blk is None:
        return None
    pre = post = ""
    if txt and "<>" in txt:
        pre, post = re.sub(r"\s+", "", txt).split("<>", 1)
    try:
        items = list(blk)
    except Exception:  # noqa: BLE001
        return None
    for x in items:
        t = x.dxftype()
        try:
            if t == "MTEXT":
                s = plain_mtext_text(str(x.text or ""))
            elif t == "TEXT":
                s = strip_text_codes(str(x.dxf.text or ""))
            else:
                continue
        except Exception:  # noqa: BLE001
            continue
        s = re.sub(r"\s+", "", s)
        if pre or post:
            if not (s.startswith(pre) and s.endswith(post)) or len(s) < len(pre) + len(post):
                continue
            s = s[len(pre):len(s) - len(post)] if post else s[len(pre):]
        m = _NUM_RE.search(s)
        if m:
            return m.group(0)
    return None


def _override_number(txt: str) -> tuple[str | None, bool]:
    """改写的字 → (数的原文或 None, 是不是写的是字)。「3×400=1200」取等号后面那个；一句里几个数分不清、或一个数都没有算字。"""
    s = re.sub(r"\s+", "", txt or "")
    for sep in ("=", "＝"):
        if sep in s:
            nums = _NUM_RE.findall(s.rsplit(sep, 1)[1])
            return (nums[0], False) if len(nums) == 1 else (None, True)
    nums = _NUM_RE.findall(s)
    return (nums[0], False) if len(nums) == 1 else (None, True)


def _printed(e, txt: str, doc) -> tuple[str | None, bool]:
    """一条标注图上印出来的那个数：(原文或 None, 改写成字没用)。见文件头 3（约定 B）。"""
    if txt and "<>" not in txt:
        return _override_number(txt)
    meas = _measured(e)
    dec, zin, rnd, lfac = _dim_format(e, doc)
    shown = _block_number(e, txt)
    if shown is not None:
        if meas is None:
            return shown, False
        # 块里的字和组码 42 差得离谱：块过时了（别家程序改过几何、没重画标注），照组码 42 排
        if abs(float(shown) - meas * lfac) <= max(0.5, 0.5 * rnd, 1e-4 * meas) + 1e-6:
            return shown, False
    if meas is None:
        return None, False
    return (format_measure(meas, dec, zin, rnd, lfac) or None), False


# ---------------------------------------------------------------- 框里的标注

@dataclass
class _Lin:
    value: float                    # 图上印的数
    text: str                       # 印的那串（「300」「2578.7」）
    measured: float                 # 组码 42（几何上量的）：拿去和轮廓比
    a: tuple[float, float]
    b: tuple[float, float]


@dataclass
class _Rad:
    value: float                    # 图上印的半径（直径标注取一半）
    text: str                       # 「R」+ 印的数
    measured: float                 # 几何上的半径：拿去配弧
    center: tuple[float, float]
    on: tuple[float, float]         # 弧上那一点


@dataclass
class _Arc:
    length: float
    ends: tuple[tuple[float, float], tuple[float, float]]
    radius: float | None = None
    center: tuple[float, float] | None = None
    radius_text: str = ""
    #: 弧长文字里写着的半径（「弧长728、半径8885.9」）：以文字为准，配上的半径标注只给圆心
    text_radius: float | None = None
    #: ARC_DIMENSION 自带的圆心量出来的半径（按这条标注的显示精度排过）：没配上半径标注时才用（2026-11-09 第二轮复核口径 4）
    center_radius: float | None = None
    #: `radius` 是按圆心量的（图上没印半径，`radius_text` 留空）
    from_center: bool = False


@dataclass
class _Dims:
    hs: list[_Lin] = field(default_factory=list)            # 横向
    vs: list[_Lin] = field(default_factory=list)            # 竖向
    arcs: list[_Arc] = field(default_factory=list)
    radii: list[_Rad] = field(default_factory=list)
    words: int = 0                                         # 改写成字、不是数的标注
    ambiguous: list[str] = field(default_factory=list)     # 配半径分不开的那几段弧（人话）


@dataclass
class _Rec:
    """一条标注先算好的那几样（位置、类型），印出来的数到用的时候才算（读几何块、排字比较贵）。"""

    e: object
    kind: str                         # lin / radius / dia / arcdim / angle
    pts: tuple                        # 都要落在框里的那几个点
    a: tuple | None = None
    b: tuple | None = None
    center: tuple | None = None
    on: tuple | None = None
    vertical: bool = False
    horizontal: bool = False

    @property
    def x(self) -> float:
        return min(q[0] for q in self.pts)


def _recs(dims: list) -> list[_Rec]:
    out: list[_Rec] = []
    for e in dims:
        t = e.dxftype()
        try:
            if t == "ARC_DIMENSION":
                a, b = _pt(e.dxf.defpoint2), _pt(e.dxf.defpoint3)
                out.append(_Rec(e, "arcdim", (a, b), a=a, b=b, center=_pt(e.dxf.defpoint4)))
                continue
            dt = int(e.dxf.get("dimtype", 0)) & 7
            if dt in (0, 1):
                a, b = _pt(e.dxf.defpoint2), _pt(e.dxf.defpoint3)
                ang = (float(e.dxf.get("angle", 0.0)) if dt == 0
                       else math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))) % 180.0
                out.append(_Rec(e, "lin", (a, b), a=a, b=b, horizontal=ang < 1.0 or ang > 179.0,
                                vertical=abs(ang - 90.0) < 1.0))
            elif dt == 4:
                pt4 = e.dxf.get("defpoint4", None)
                if pt4 is None:
                    continue
                on = _pt(pt4)
                out.append(_Rec(e, "radius", (on,), center=_pt(e.dxf.defpoint), on=on))
            elif dt == 3:
                # 直径标注：defpoint 与 defpoint4 是圆上相对的两点，圆心是中点（ezdxf add_diameter_dim 实测，2026-11-09 复核 reader-7）
                pt4 = e.dxf.get("defpoint4", None)
                if pt4 is None:
                    continue
                on, other = _pt(pt4), _pt(e.dxf.defpoint)
                center = ((on[0] + other[0]) / 2.0, (on[1] + other[1]) / 2.0)
                out.append(_Rec(e, "dia", (on,), center=center, on=on))
            elif dt in (2, 5):
                a, b = _pt(e.dxf.defpoint), _pt(e.dxf.defpoint2)
                out.append(_Rec(e, "angle", (a, b), a=a, b=b))
        except Exception:  # noqa: BLE001 - 一条畸形标注别拖累这一片
            continue
    return out


def _dims_in(recs: list[_Rec], p: dict, doc) -> _Dims:
    """一个框里的标注（`recs` 已经按框挑好了）→ 横、竖、弧、半径。"""
    out = _Dims()
    arc_re = re.compile(str(p["arc_length_pattern"]))
    rad_re = re.compile(str(p["arc_radius_pattern"]))
    for r in recs:
        e = r.e
        try:
            txt = _dim_text(e)
            if txt and not txt.strip():
                continue                              # 改写成一个空格 = 这条标注不印字（AutoCAD 的写法），不算数也不算字
            if r.kind == "arcdim":
                m = arc_re.search(txt or "")
                if m:
                    length = float(m.group(1))
                else:
                    num, _w = _printed(e, txt, doc)
                    length = float(num) if num else None
                if length:
                    out.arcs.append(_Arc(length, (r.a, r.b), center=r.center,
                                         center_radius=_center_radius(e, r, p, doc)))
            elif r.kind == "lin":
                if txt and "<>" not in txt and not _NUM_RE.search(txt):
                    out.words += 1
                    continue
                num, words = _printed(e, txt, doc)
                if words:
                    out.words += 1
                    continue
                meas = _measured(e)
                if num is None:
                    continue
                lin = _Lin(float(num), num, meas if meas is not None else float(num), r.a, r.b)
                if r.horizontal:
                    out.hs.append(lin)
                elif r.vertical:
                    out.vs.append(lin)
            elif r.kind in ("radius", "dia"):
                num, words = _printed(e, txt, doc)
                if not num or words:
                    continue
                meas = _measured(e)
                if r.kind == "dia":
                    half = Decimal(num) / 2           # 「7500.0」→「3750.0」、「7501」→「3750.5」：照印的精度
                    text = format(half, "f")
                    value = float(half)
                    measured = (meas / 2.0) if meas else value
                else:
                    text, value, measured = num, float(num), (meas if meas else float(num))
                if value > 0:
                    out.radii.append(_Rad(value, "R" + text, measured, r.center, r.on))
            elif r.kind == "angle":
                m = arc_re.search(txt or "")
                if not m:
                    continue
                rm = rad_re.search(txt)
                out.arcs.append(_Arc(float(m.group(1)), (r.a, r.b),
                                     text_radius=float(rm.group(1)) if rm else None,
                                     radius=float(rm.group(1)) if rm else None,
                                     radius_text=("R" + rm.group(1)) if rm else ""))
        except Exception:  # noqa: BLE001 - 一条畸形标注别拖累这一片
            continue
    _pair_radii(out, p)
    for arc in out.arcs:
        # ARC_DIMENSION 没配上半径标注：用它自带的圆心量出半径（口径 4），图上没印、`radius_text` 留空
        if arc.radius is None and arc.center_radius is not None:
            arc.radius, arc.radius_text, arc.from_center = arc.center_radius, "", True
    return out


def _center_radius(e, rec: "_Rec", p: dict, doc) -> float | None:
    """ARC_DIMENSION 自带的圆心（defpoint4）到弧两端的距离 = 这段弧的半径，按这条标注自己的显示精度排（dimdec / dimzin /
    dimrnd / dimlfac，同 `format_measure`）。两端到圆心不一样远（`radius_tol_*` 以外）的不认、回 None（2026-11-09 第二轮复核口径 4）。"""
    if rec.center is None or rec.a is None or rec.b is None:
        return None
    d1, d2 = math.dist(rec.center, rec.a), math.dist(rec.center, rec.b)
    r = (d1 + d2) / 2.0
    if r <= 0 or abs(d1 - d2) > max(float(p["radius_tol_mm"]), float(p["radius_tol_ratio"]) * r):
        return None
    dec, zin, rnd, lfac = _dim_format(e, doc)
    s = format_measure(r, dec, zin, rnd, lfac)
    try:
        v = float(s)
    except ValueError:
        return None
    return v if v > 0 else None


def _pair_radii(dims: _Dims, p: dict) -> None:
    """弧配半径（文件头 3）：半径标注的圆心到这段弧两个端点都正好是那个半径；**每段弧取误差最小的那条**，
    一条半径只给首尾相接的一串弧共用（同一段弧分两半标），不给另一面的弧（2026-11-09 复核 reader-5）。"""
    tol_mm, tol_ratio = float(p["radius_tol_mm"]), float(p["radius_tol_ratio"])
    snap = max(float(p["snap"]), 1.0)
    cands: list[tuple[float, int, int]] = []
    for i, arc in enumerate(dims.arcs):
        for j, rad in enumerate(dims.radii):
            r = rad.measured
            tol = max(tol_mm, tol_ratio * r)
            err = max(abs(math.dist(rad.center, end) - r) for end in arc.ends)
            if err > tol:
                continue
            if arc.center is not None and math.dist(arc.center, rad.center) > max(5.0, tol_ratio * r):
                continue                                        # ARC_DIMENSION 自己有圆心：圆心要对得上
            if arc.text_radius is not None and abs(arc.text_radius - rad.value) > tol:
                continue                                        # 弧长文字里写了半径：半径要对得上
            cands.append((err, i, j))
    cands.sort()

    def touches(a: _Arc, b: _Arc) -> bool:
        return any(math.dist(x, y) <= snap for x in a.ends for y in b.ends)

    owner: dict[int, list[int]] = defaultdict(list)          # 半径标注 → 已经配给了哪几段弧
    done: set[int] = set()
    by_arc: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for err, i, j in cands:
        by_arc[i].append((err, j))
    for err, i, j in cands:
        if i in done:
            continue
        if owner[j] and not any(touches(dims.arcs[i], dims.arcs[k]) for k in owner[j]):
            continue                                            # 这条半径已经是另一面那段弧的了
        # 分不开：另一条半径对这段弧的误差差不多、半径却不一样（内外两面的圆心对不齐时会有）
        rivals = [(e2, j2) for e2, j2 in by_arc[i] if j2 != j and e2 - err <= 0.05
                  and abs(dims.radii[j2].value - dims.radii[j].value) > max(tol_mm, tol_ratio * dims.radii[j].value)]
        if rivals:
            done.add(i)
            names = "、".join([dims.radii[j].text] + [dims.radii[j2].text for _e, j2 in rivals])
            dims.ambiguous.append(f"弧长{_fmt(dims.arcs[i].length)} 对得上的半径标注不止一条（{names}），没认")
            continue
        done.add(i)
        owner[j].append(i)
        arc, rad = dims.arcs[i], dims.radii[j]
        arc.center = rad.center
        if arc.text_radius is None:
            arc.radius, arc.radius_text = rad.value, rad.text


# ---------------------------------------------------------------- 正面视图那一圈

def _segs_of(e, out: list) -> None:
    """(类型, 起点, 终点, 圆弧半径)；圆弧另带 (圆心, (起始角, 终止角))——逆时针、度（判半径标注是不是正面那一圈上的一段弧边，
    2026-11-09 第二轮复核）。多段线拆成直线与圆弧（ezdxf 的 virtual_entities 已经换成 WCS）。"""
    t = e.dxftype()
    try:
        if t == "LINE":
            out.append(("L", _pt(e.dxf.start), _pt(e.dxf.end), 0.0))
        elif t == "ARC":
            sp, ep = e.start_point, e.end_point
            center = _arc_wcs_center(e)
            out.append(("A", (float(sp.x), float(sp.y)), (float(ep.x), float(ep.y)), float(e.dxf.radius),
                        center, _arc_wcs_span(e, center, (float(sp.x), float(sp.y)), (float(ep.x), float(ep.y)))))
        elif t in ("LWPOLYLINE", "POLYLINE"):
            for v in e.virtual_entities():
                _segs_of(v, out)
    except Exception:  # noqa: BLE001
        return


def _arc_wcs_center(e):
    """圆弧的圆心（WCS；反向挤出的 x 取负，同 `geom.xy`）。取不到回 None。"""
    try:
        c = e.dxf.center
        return xy(e, (float(c[0]), float(c[1])))
    except Exception:  # noqa: BLE001
        return None


def _arc_wcs_span(e, center, sp, ep):
    """圆弧在 WCS 里逆时针的 (起始角, 终止角)（度）：法向朝 -Z 的圆弧在 WCS 里是顺时针画的，两端对调。取不到回 None。"""
    if center is None:
        return None
    a0 = math.degrees(math.atan2(sp[1] - center[1], sp[0] - center[0])) % 360.0
    a1 = math.degrees(math.atan2(ep[1] - center[1], ep[0] - center[0])) % 360.0
    try:
        flipped = float(e.dxf.extrusion[2]) < 0
    except Exception:  # noqa: BLE001
        flipped = False
    return (a1, a0) if flipped else (a0, a1)


def _on_arc(pt, seg, tol: float) -> bool:
    """这一点落在这段圆弧上（到圆心的距离等于半径、角度落在弧的范围里，各留 tol 的余量）。"""
    if seg[0] != "A" or len(seg) < 6 or seg[4] is None or seg[5] is None:
        return False
    r, center, (a0, a1) = seg[3], seg[4], seg[5]
    if r <= 0 or abs(math.dist(pt, center) - r) > tol:
        return False
    slack = math.degrees(tol / r)
    ang = math.degrees(math.atan2(pt[1] - center[1], pt[0] - center[0])) % 360.0
    sweep = (a1 - a0) % 360.0 or 360.0
    off = (ang - a0) % 360.0
    return off <= sweep + slack or off >= 360.0 - slack


def _continuous(e, doc) -> bool:
    """实体是连续线型（不是虚线、点划线）。"""
    try:
        lt = str(e.dxf.get("linetype", "BYLAYER") or "BYLAYER")
        if lt.upper() == "BYLAYER":
            layer = doc.layers.get(str(e.dxf.layer)) if doc is not None else None
            lt = str(layer.dxf.linetype) if layer is not None else "CONTINUOUS"
    except Exception:  # noqa: BLE001
        return True
    return lt.upper() in ("CONTINUOUS", "BYBLOCK", "")


@dataclass
class _Comp:
    """框里连在一起的一串线：包围盒、闭没闭合、横平竖直没有（门夹那种小圆弧不算拐）。"""

    box: tuple[float, float, float, float]
    segs: list
    closed: bool
    straight: bool

    @property
    def w(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def h(self) -> float:
        return self.box[3] - self.box[1]


def _comps(segs: list, snap: float, clamp_r: float) -> list[_Comp]:
    if not segs:
        return []

    def key(q):
        return (round(q[0] / snap), round(q[1] / snap))

    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_node: dict = defaultdict(list)
    for i, sg in enumerate(segs):
        by_node[key(sg[1])].append(i)
        by_node[key(sg[2])].append(i)
    for ks in by_node.values():
        for k in ks[1:]:
            parent[find(ks[0])] = find(k)
    groups: dict = defaultdict(list)
    for i in range(len(segs)):
        groups[find(i)].append(i)
    out: list[_Comp] = []
    for ks in groups.values():
        nodes: dict = defaultdict(int)
        for k in ks:
            nodes[key(segs[k][1])] += 1
            nodes[key(segs[k][2])] += 1
        pts = [q for k in ks for q in (segs[k][1], segs[k][2])]
        box = (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts))
        closed = len(ks) >= 3 and all(v == 2 for v in nodes.values())
        straight = all((segs[k][0] == "L" and (abs(segs[k][1][0] - segs[k][2][0]) < snap
                                                or abs(segs[k][1][1] - segs[k][2][1]) < snap))
                       or (segs[k][0] == "A" and segs[k][3] <= clamp_r) for k in ks)
        out.append(_Comp(box, [segs[k] for k in ks], closed, straight))
    return out


def _front(comps: list[_Comp], height: float | None, width: float | None, min_w: float, table_box=None):
    """框里的闭合环里，高度等于这一片的高、宽不小于 `min_w` 的最大那一圈（没有高、只有宽的横条：宽等于它、高不小于 `min_w`）。
    碰着编号小表的那一圈（小表外面画的边框）不算（2026-11-09 第二轮复核，同 `_glass_loops`）。"""
    best = None
    for c in comps:
        if not c.closed:
            continue
        if table_box is not None and _overlap(c.box, table_box) > 0.0:
            continue
        if height:
            if c.w < min_w or abs(c.h - height) > max(2.0, 0.01 * height):
                continue
        elif width:
            if c.h < min_w or abs(c.w - width) > max(2.0, 0.01 * width):
                continue
        else:
            return None
        if best is None or c.w * c.h > best.w * best.h:
            best = c
    return best


def _glass_loops(comps: list[_Comp], frame, table_box, min_w: float) -> list[_Comp]:
    """框里像一片玻璃大小的闭合环：两边都不小于 `min_w`（同 `features` 的 `min_outline` 那一档）、不是外框本身
    （面积不到外框的九成）、**不碰编号小表**——小表外面画的那一圈闭合边框（800×114）不是玻璃（2026-11-09 第二轮复核：
    正面视图画得不闭合时原先拿它当替身去核，高 1140 对上 114.4，宽高都被空掉）。"""
    farea = _area(frame)
    return [c for c in comps if c.closed and c.w >= min_w and c.h >= min_w and _area(c.box) < 0.9 * farea
            and _overlap(c.box, table_box) <= 0.0]


def _strip_front(comps: list[_Comp], vtop, htop, dims: _Dims, min_w: float, tmax: float, table_box,
                 slim_ratio: float = 2.0):
    """宽（横条是高）不到 `min_w` 的窄条（80、60 宽的电梯玻璃条）：正面那一圈和剖面那一圈都是细长的闭合环，`_front` 按 `min_w`
    认不出正面，原先这一片自己的正面那一圈被当成剖面、宽当成了玻璃厚（2026-11-09 第二轮复核 reader-8）。

    **两个细长闭合环都有时**，横截那条最大的小标注（竖条是横向、横条是竖向，都不超过 `thickness_max`）对得上哪一圈的窄边、
    而它的长边对得上这一片的整高（横条是整宽），哪一圈就是正面，另一圈是剖面。竖条要求横向没有大于 `thickness_max` 的标注
    （横条反过来）——那样的玻璃不是窄条（1103 的平行四边形栏板正面那一圈找不到，剖面也是细长环，不许把剖面认成正面）。
    只有一个细长环、或几圈都对得上：分不出，回 None。"""
    if vtop is not None and htop is None:
        along, across = (lambda c: c.h), (lambda c: c.w)
        target, small = vtop.measured, [d for d in dims.hs if d.value <= tmax]
    elif htop is not None and vtop is None:
        along, across = (lambda c: c.w), (lambda c: c.h)
        target, small = htop.measured, [d for d in dims.vs if d.value <= tmax]
    else:
        return None
    if not small:
        return None
    slim = [c for c in comps if c.closed and 0.0 < min(c.w, c.h) <= tmax and max(c.w, c.h) >= slim_ratio * min(c.w, c.h)
            and _overlap(c.box, table_box) <= 0.0]                 # 编号小表外面那一圈边框不算
    if len(slim) < 2:
        return None
    cross = max(small, key=lambda d: d.measured)
    hit = [c for c in slim if across(c) < min_w and _close(along(c), target) and _close(across(c), cross.measured)]
    return hit[0] if len(hit) == 1 else None


def _ring_owns_radius(ring: _Comp | None, rad: "_Rad", p: dict) -> bool:
    """这条半径标注是正面那一圈自己的一段弧边：标注点落在这一圈上（含圆弧中段），或这一圈里有一段圆弧圆心、半径都对得上
    （2026-11-09 第二轮复核：平玻璃的拱形顶边，半径标注点在弧顶、比竖向整高标注的上沿还高，原先被推成弯玻璃）。"""
    if ring is None:
        return False
    r = rad.measured
    tol = max(float(p["radius_tol_mm"]), float(p["radius_tol_ratio"]) * r)
    if _on_comp(rad.on, ring, tol) or any(_on_arc(rad.on, sg, tol) for sg in ring.segs):
        return True
    near = max(5.0, float(p["radius_tol_ratio"]) * r)
    return any(sg[0] == "A" and len(sg) > 4 and sg[4] is not None and abs(sg[3] - r) <= tol
               and math.dist(sg[4], rad.center) <= near for sg in ring.segs)


def _edges(comp: _Comp, vertical: bool, snap: float) -> list[float]:
    """一圈轮廓里横平（或竖直）的直边各多长；共线、首尾相接的几段并成一条。"""
    runs: dict = defaultdict(list)
    for t, a, b, _r, *_arc in comp.segs:
        if t != "L":
            continue
        if vertical and abs(a[0] - b[0]) < snap:
            runs[round(a[0] / max(snap, 1e-6))].append(sorted((a[1], b[1])))
        elif not vertical and abs(a[1] - b[1]) < snap:
            runs[round(a[1] / max(snap, 1e-6))].append(sorted((a[0], b[0])))
    out: list[float] = []
    for spans in runs.values():
        spans.sort()
        lo, hi = spans[0]
        for s0, s1 in spans[1:]:
            if s0 <= hi + snap:
                hi = max(hi, s1)
            else:
                out.append(hi - lo)
                lo, hi = s0, s1
        out.append(hi - lo)
    return out


def _on_comp(pt, comp: _Comp, tol: float) -> bool:
    """这一点落在这一串线上（直线按点到线段的距离；圆弧只认两个端点——量厚度那几条小标注只落在剖面的角上）。"""
    for t, a, b, _r, *_arc in comp.segs:
        if t != "L":
            if math.dist(pt, a) <= tol or math.dist(pt, b) <= tol:
                return True
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        n2 = dx * dx + dy * dy
        u = 0.0 if n2 <= 0 else max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / n2))
        if math.dist(pt, (a[0] + dx * u, a[1] + dy * u)) <= tol:
            return True
    return False


# ---------------------------------------------------------------- 一个框 → 一片

def _left_to_right(dims: list, tol: float) -> list[float]:
    """几条竖向整高标注从左到右（按量的那条边的横坐标）的数，差不到 tol 的算一个；只有一个值回空列表。"""
    out: list[float] = []
    for d in sorted(dims, key=lambda d: min(d.a[0], d.b[0])):
        if not any(abs(d.value - u) <= tol for u in out):
            out.append(float(d.value))
    return out if len(out) > 1 else []


def _same(values: list[float], tol: float) -> list[float]:
    """去重（差不到 tol 的算一个），从大到小。"""
    out: list[float] = []
    for v in sorted(values, reverse=True):
        if not any(abs(v - u) <= tol for u in out):
            out.append(v)
    return out


def _fmt(v: float) -> str:
    """要注意的那几句里摆的数（一位小数）；宽高半径本身照图上印的，不经过它。"""
    from bll.numfmt import fmt_num

    return fmt_num(round(v, 1), 1)


def _merge_halves(arcs: list[_Arc], p: dict) -> list[_Arc]:
    """首尾相接、同圆心同半径的几段弧并成一段（弧长相加，同一段弧分两半标，2026-11-09 复核 reader-7）。"""
    snap = max(float(p["snap"]), 1.0)
    tol_mm, tol_ratio = float(p["radius_tol_mm"]), float(p["radius_tol_ratio"])
    arcs = list(arcs)
    changed = True
    while changed:
        changed = False
        for i in range(len(arcs)):
            for j in range(i + 1, len(arcs)):
                a, b = arcs[i], arcs[j]
                if a.center is None or b.center is None or a.radius is None or b.radius is None:
                    continue
                r = max(a.radius, b.radius)
                if abs(a.radius - b.radius) > max(tol_mm, tol_ratio * r) or math.dist(a.center, b.center) > max(5.0, tol_ratio * r):
                    continue
                shared = [(x, y) for x in a.ends for y in b.ends if math.dist(x, y) <= snap]
                if len(shared) != 1:
                    continue
                ea = next(x for x in a.ends if x is not shared[0][0])
                eb = next(y for y in b.ends if y is not shared[0][1])
                src = b if a.from_center and not b.from_center else a      # 有一半配上了印出来的半径就用那一半的
                merged = _Arc(float(Decimal(repr(a.length)) + Decimal(repr(b.length))), (ea, eb), radius=src.radius,
                              center=src.center, radius_text=src.radius_text, text_radius=src.text_radius,
                              from_center=src.from_center)
                arcs = [x for k, x in enumerate(arcs) if k not in (i, j)] + [merged]
                changed = True
                break
            if changed:
                break
    return arcs


def _piece(table: _Table, frame, dims: _Dims, segs: list, p: dict, space: str, clamp_r: float,
           sheets: list | None = None) -> DetailPiece | None:
    """一个框 → 一片（见文件头 3～5）。框里除了正面那一圈另画着两片以上像玻璃大小的闭合轮廓：这是图幅不是一片的详图，
    回 None、编号记进 `sheets`（2026-11-09 第二轮复核 reader-1）。"""
    piece = DetailPiece(glass_no=table.no, qty=table.qty, remark=table.note, frame=frame, bbox=frame, space=space,
                        specific_header=table.specific)
    tol = float(p["same_tol"])
    frac = float(p["overall_frac"])
    tmin, tmax = float(p["thickness_min"]), float(p["thickness_max"])
    min_w = float(p["front_min_width"])
    snap = float(p["snap"])
    if table.qty is None:
        piece.flags.append(f"编号表上的数量写的是「{table.qty_text}」，不是一个数" if table.qty_text
                           else "编号表上数量那一格空着")
    comps = _comps(segs, snap, clamp_r)
    # 厚度范围里的那几条是剖面上的玻璃厚度，不当宽高（整宽标注读不出时，剩下那条 18 原先被当成了宽）
    big_h = [d for d in dims.hs if d.value > tmax]
    big_v = [d for d in dims.vs if d.value > tmax]
    vtop = max(big_v, key=lambda d: d.value, default=None)
    htop = max(big_h, key=lambda d: d.value, default=None)
    front = _front(comps, vtop.measured if vtop else None, None, min_w, table.box)
    if front is None and vtop is None and htop is not None:
        front = _front(comps, None, htop.measured, min_w, table.box)   # 横条：没有大于 120 的竖向标注，按宽找那一圈
    strip = None
    if front is None:
        # 宽（横条是高）不到 front_min_width 的窄条：正面、剖面两个细长环里按横截那条最大的小标注认出正面（第二轮复核 reader-8）
        strip = front = _strip_front(comps, vtop, htop, dims, min_w, tmax, table.box, float(p["slim_ratio"]))
    used: set[int] = set()
    overall_v = [d for d in big_v if vtop and d.value >= frac * vtop.value]
    # 窄条（宽或高不超过 thickness_max，2026-11-09 复核 reader-8）：和正面那一圈对得上的小标注就是宽 / 高，不当厚度
    if htop is None and front is not None:
        hit = [d for d in dims.hs if d.value <= tmax and _close(d.measured, front.w)]
        if hit:
            htop = max(hit, key=lambda d: d.value)
            used.update(id(d) for d in hit)
    if vtop is None and front is not None:
        hit = [d for d in dims.vs if d.value <= tmax and _close(d.measured, front.h)]
        if hit:
            vtop = max(hit, key=lambda d: d.value)
            overall_v = hit
            used.update(id(d) for d in hit)
    # 没找到正面那一圈时，框里像玻璃大小的最大那一圈闭合轮廓拿来核（不是外框本身、不碰编号小表，`_glass_loops`）；
    # 它的长边不到最大那条标注的一半就不是这片玻璃，不拿它核、照最大那条取（2026-11-09 第二轮复核）
    glass = _glass_loops(comps, frame, table.box, min_w)
    biggest = max((d.measured for d in (vtop, htop) if d is not None), default=0.0)
    like = float(p["glass_like_frac"])
    loose = None
    if front is None:
        loose = max(glass, key=lambda c: c.w * c.h, default=None)
        if loose is not None and max(loose.w, loose.h) < like * biggest:
            loose = None
    # 框里除了正面那一圈（或替身）另画着两片以上像一片玻璃大小的闭合轮廓（不带编号也算；套在它里面、套着它的不算，
    # 小得不到它一半的也不算）：这是图幅，角上的小表是材料表 / 图签，不是一片一张的详图（2026-11-09 第二轮复核 reader-1：
    # 原先把框里那几圈轮廓连孔一起删了、换成一片拿整幅总宽当宽的假的）
    stand = front or loose
    ref = max(stand.w, stand.h) if stand is not None else biggest
    extra = [c for c in glass if c is not stand and max(c.w, c.h) >= like * ref
             and not (stand is not None and (_box_in(c.box, stand.box, 1.0) or _box_in(stand.box, c.box, 1.0)))]
    # 光秃秃的「编号」表头（图签、材料表也这么写）：另有一圈就不认（第三轮复核，见 DEFAULTS 的 specific_no_headers）
    if len(extra) >= (max(1, int(p["sheet_extra_loops"])) if table.specific else 1):
        if sheets is not None:
            sheets.append(table.no)
        return None
    # 高（reader-2：拿那一圈核）
    h_said = w_said = False
    if vtop is not None and front is None and loose is not None \
            and not (_close(vtop.measured, loose.h) or any(_close(vtop.measured, x) for x in _edges(loose, True, max(snap, 1.0)))):
        piece.flags.append(f"竖向标注最大是 {vtop.text}，和正面那一圈的高 {_fmt(loose.h)} 对不上，没当高")
        vtop, overall_v, h_said = None, [], True
    if vtop is not None and overall_v:
        piece.heights = _same([d.value for d in overall_v], tol)
        piece.height = round(piece.heights[0], 6)
    # 正面视图的高度范围（竖向整高标注的上下沿）：落在里面的弧是轮廓的一条弧边，外面的是平面剖面上的弯弧
    band = None
    if overall_v:
        lo = min(min(d.a[1], d.b[1]) for d in overall_v)
        hi = max(max(d.a[1], d.b[1]) for d in overall_v)
        band = (lo - max(5.0, 0.02 * (hi - lo)), hi + max(5.0, 0.02 * (hi - lo)))
    hmax = htop.value if htop is not None else 0.0

    def on_edge(arc: _Arc) -> bool:
        return band is not None and all(band[0] <= end[1] <= band[1] for end in arc.ends)

    edges = [a for a in dims.arcs if on_edge(a)]
    plan = [a for a in dims.arcs if not on_edge(a)]
    if band is None:
        # 没有竖向整高标注，分不出弧在哪儿：比横向弦长还短的弧当轮廓边（弯弧总比它自己的弦长）
        edges = [a for a in dims.arcs if hmax and a.length < hmax - 1.0]
        plan = [a for a in dims.arcs if a not in edges]
    plan = _merge_halves(plan, p)
    near = max(float(p["snap"]), 1.0)

    def touches(a: _Arc, b: _Arc) -> bool:
        return any(math.dist(x, y) <= near for x in a.ends for y in b.ends)

    def concentric(a: _Arc, b: _Arc) -> bool:
        if a.center is None or b.center is None:
            return False
        r = max(a.radius or 0.0, b.radius or 0.0)
        return math.dist(a.center, b.center) <= max(5.0, float(p["radius_tol_ratio"]) * r)

    chains: list[list[_Arc]] = []
    for a in plan:
        hit = next((ch for ch in chains if any(touches(a, b) for b in ch)), None)
        if hit is None:
            chains.append([a])
        else:
            hit.append(a)
    piece.flags.extend(dims.ambiguous)
    if plan:
        piece.curved = True
        longest = max(chains, key=lambda ch: sum(x.length for x in ch))
        total = sum(a.length for a in longest)
        said = "、".join(f"弧长{_fmt(a.length)}" + (f" {a.radius_text or 'R' + _fmt(a.radius)}" if a.radius else "")
                         + ("（按圆心量的）" if a.radius and a.from_center else "") for a in longest)
        if len(longest) > 1:
            # S 弧：外面那一面（最长那一串）是首尾相接的几段、半径不一样（或没配上半径）——没有一个弯钢半径。
            # 只看最长那一串：里面那一面分两半标、两半都没标半径（并不成一段）的只用来算厚度，不算 S 弧
            # （2026-11-09 第二轮复核：原先任何一串不止一段就判 S 弧，说明还写成「平面上是 1 段弧…没有一个弯钢半径」）
            piece.multi_arc = True
            piece.arcs = [(round(a.length, 6), round(a.radius, 6) if a.radius else None) for a in longest]
            piece.flags.append(f"平面上是 {len(longest)} 段弧（{said}），没有一个弯钢半径")
        else:
            main = longest[0]                                  # 外面那一面：最长那一串（只有一段）
            others = [a for a in plan if a is not main]
            if hmax and total < hmax - 1.0:
                piece.arc_incomplete = True
                piece.arcs = [(round(a.length, 6), round(a.radius, 6) if a.radius else None) for a in longest]
                piece.flags.append(f"平面上的弧只标了 {said}，比弦长 {htop.text} 还短，弧长没标全")
            elif any(o.center is not None and main.center is not None and not concentric(o, main) for o in others):
                piece.arcs = [(round(a.length, 6), round(a.radius, 6) if a.radius else None) for a in plan]
                piece.flags.append("平面上几段弧不同心（" + "、".join(
                    f"弧长{_fmt(a.length)}" + (f" {a.radius_text}" if a.radius_text else "") for a in plan) + "）")
            else:
                piece.width = round(main.length, 6)
                piece.arcs = [(round(main.length, 6), round(main.radius, 6) if main.radius else None)]
                if main.radius:
                    piece.radius = round(float(main.radius), 6)
                    if main.from_center:
                        # 只有 ARC_DIMENSION、没配上半径标注：半径是按它自带的圆心量的（2026-11-09 第二轮复核口径 4），图上没印
                        piece.radius_from_center = True
                        piece.flags.append("半径是按弧长标注的圆心量出来的，图上没印")
                    else:
                        piece.radius_text = main.radius_text or ("R" + _fmt(main.radius))
                    inner = [a for a in others if a.radius and a.center is not None and concentric(a, main)]
                    if inner:
                        piece.thickness.append(round(float(main.radius) - max(a.radius for a in inner), 6))
                else:
                    inner_r = [a.radius_text for a in others if a.radius_text]
                    piece.flags.append(f"平面上的弧（弧长{_fmt(main.length)}）没找到对得上的半径标注"
                                       + (f"（里面那一面 {'、'.join(inner_r)}）" if inner_r else ""))
    else:
        # 平面上一段弧都没标、半径标注却落在正面高度范围外（2026-11-09 复核 reader-6）：照弯玻璃认、半径记下、宽空着。
        # 标注点落在正面那一圈（或替身）上、或对得上它的一段弧边（圆心、半径都对）的不算——那是平玻璃拱形顶边的半径，
        # 标注点在弧顶、比竖向整高标注的上沿还高（2026-11-09 第二轮复核）
        bend = [r for r in dims.radii if r.value > tmax and band is not None and not (band[0] <= r.on[1] <= band[1])
                and not _ring_owns_radius(front or loose, r, p)]
        if bend:
            outer = max(bend, key=lambda r: r.value)
            piece.curved = True
            piece.radius = round(outer.value, 6)
            piece.radius_text = outer.text
            piece.flags.append(f"框里有半径标注 {outer.text}，没找到弧长")
            inner = [r for r in bend if r is not outer
                     and math.dist(r.center, outer.center) <= max(5.0, float(p["radius_tol_ratio"]) * outer.value)]
            if inner:
                piece.thickness.append(round(outer.value - max(r.value for r in inner), 6))
    if not piece.curved and htop is not None:
        if front is not None and not _close(htop.measured, front.w):
            # 最大那条横向标注和正面那一圈的宽对不上（链式分段、孔位标注，2026-11-09 复核 reader-2）：不当宽、不取次大的
            piece.flags.append(f"横向标注最大是 {htop.text}，和正面那一圈的宽 {_fmt(front.w)} 对不上，没当宽")
            w_said = True
        elif front is None and loose is not None and not (
                _close(htop.measured, loose.w) or any(_close(htop.measured, x) for x in _edges(loose, False, max(snap, 1.0)))):
            piece.flags.append(f"横向标注最大是 {htop.text}，和正面那一圈的宽 {_fmt(loose.w)} 对不上，没当宽")
            w_said = True
        else:
            piece.width = round(htop.value, 6)
    if piece.width is None and not piece.curved and not w_said:
        # 照实说（reader-8）：横向只有不超过 thickness_max 的小标注时，不是「框里没有横向尺寸标注」
        small = _same([d.value for d in dims.hs if d.value <= tmax], 0.25)
        piece.flags.append("横向标注只有 " + "、".join(_fmt(v) for v in sorted(small)) + f"（都不超过 {_fmt(tmax)}），没当宽"
                           if small else "框里没有横向尺寸标注")
    if piece.height is None and not h_said:
        small = _same([d.value for d in dims.vs if d.value <= tmax], 0.25)
        piece.flags.append("竖向标注只有 " + "、".join(_fmt(v) for v in sorted(small)) + f"（都不超过 {_fmt(tmax)}），没当高"
                           if small else "框里没有竖向尺寸标注")
    if dims.words:
        piece.flags.append(f"框里有 {dims.words} 条标注写的是字不是数，没用")
    if front is not None:
        piece.shape, piece.bbox = ("矩形" if front.straight else "异形"), front.box
    elif edges or (not piece.curved and len(piece.heights) > 1):
        # 找不到正面那一圈（平行四边形的栏板：那一圈的外接框比竖边高）：有弧边、或平玻璃几条整高竖边长短不一，就是异形。
        # 弯玻璃不按竖边判——内外两面的竖线本来就差一点（1F玻璃-4A 2578.7 / 2576.9）
        piece.shape = "异形"
    if piece.shape == "异形" and len(piece.heights) > 1:
        piece.flags.append("几条竖边不一样长：" + " / ".join(_fmt(v) for v in piece.heights) + "（高取最长的）")
        if not piece.curved and not piece.s_arc and overall_v:
            piece.box_heights = _left_to_right(overall_v, tol)
    # 玻璃总厚：两个定义点都落在剖面那个细长的轮廓上的小标注（2026-11-09 复核 reader-8 / reader-9）。
    # 窄条（`_strip_front` 认出的正面）的横截剖面长边就是窄条那一窄边（2000×80 的横条，剖面 18×80），也算剖面
    narrow = [c for c in comps if c is not front and min(c.w, c.h) <= tmax
              and (max(c.w, c.h) >= min_w or (strip is not None and _close(max(c.w, c.h), min(strip.w, strip.h))))]
    on_tol = max(snap, 1.0)
    small = [d.value for d in dims.hs + dims.vs if id(d) not in used and tmin <= d.value <= tmax
             and any(_on_comp(d.a, c, on_tol) and _on_comp(d.b, c, on_tol) for c in narrow)]
    piece.thickness = _same(piece.thickness + small, 0.25)
    return piece


def read_details(doc, *, params: dict | None = None) -> DetailIndex:
    """一份 ezdxf Drawing → 每一片的详图。**不抛**：读坏的布局跳过。没有编号小表的图纸很快就回空的。"""
    p = load_params(params)
    out = DetailIndex()
    if not p.get("enabled", True):
        return out
    try:
        layouts = list(doc.layouts)
    except Exception:  # noqa: BLE001
        layouts = [doc.modelspace()]
    try:
        from bll.dwg.features import load_params as feature_params

        clamp_r = float(feature_params()["clamp_arc_max_r"])
    except Exception:  # noqa: BLE001 - 读不了 features 段就照它的缺省
        clamp_r = 200.0
    for layout in layouts:
        try:
            _read_layout(layout, doc, p, out, clamp_r)
        except Exception:  # noqa: BLE001 - 一个布局读坏了别拖累整张图
            log.exception("detail_frames：布局 %s 读坏了", getattr(layout, "name", "?"))
    return out


def _read_layout(layout, doc, p: dict, out: DetailIndex, clamp_r: float = 200.0) -> None:
    texts = _texts(layout)
    tables = _tables(texts, p, out.notes)
    if not tables:
        return
    space = str(getattr(layout, "name", "Model") or "Model")
    min_frame = float(p["min_frame"])
    rects, dims, segsrc = [], [], []
    for e in layout:
        t = e.dxftype()
        if t in ("LWPOLYLINE", "POLYLINE"):
            r = _rect_of(e, min_frame)
            if r is not None:
                rects.append(r)
        if t in ("DIMENSION", "ARC_DIMENSION"):
            dims.append(e)
        elif t in ("LINE", "ARC", "LWPOLYLINE", "POLYLINE"):
            segsrc.append(e)
    factor = float(p["frame_area_factor"])
    by_frame: dict = defaultdict(list)
    orphans = 0
    for tb in tables:
        need = factor * max(1.0, _area(tb.box))
        cands = [r for r in rects if _box_in(tb.box, r) and _area(r) >= need]
        if not cands:
            orphans += 1
            continue
        by_frame[min(cands, key=_area)].append(tb)
    if orphans:
        out.notes.append(f"有 {orphans} 张编号表不在任何一个外框里，没认是哪一片的标注。")
    crowded = [f for f, tbs in by_frame.items() if len(tbs) > 1]
    if crowded:
        out.notes.append(f"有 {len(crowded)} 个外框里落着不止一张编号表"
                         f"（{'、'.join(tb.no for f in crowded for tb in by_frame[f])}），分不清标注是哪一片的，没按详图读。")
    # 框里的线段（只要连续线型的）与标注：先整份算一遍，按横坐标排好，一个框一个框二分着取（2026-11-09 复核 reader-10）
    seg_boxes = []
    for e in segsrc:
        if not _continuous(e, doc):
            continue
        box = _extent(e)
        if box is not None:
            seg_boxes.append((box, e))
    seg_index = _ByX(seg_boxes, key=lambda be: be[0][0])
    dim_index = _ByX(_recs(dims), key=lambda r: r.x)
    sheets: list[str] = []
    for frame, tbs in by_frame.items():
        if len(tbs) != 1:
            continue
        segs: list = []
        for box, e in seg_index.between(frame[0] - 0.5, frame[2] + 0.5):
            if _box_in(box, frame):
                _segs_of(e, segs)
        recs = [r for r in dim_index.between(frame[0] - 0.5, frame[2] + 0.5) if all(_inside(q, frame) for q in r.pts)]
        piece = _piece(tbs[0], frame, _dims_in(recs, p, doc), segs, p, space, clamp_r, sheets)
        if piece is not None:
            out.pieces.append(piece)
    if sheets:
        # 图幅外框套着几片玻璃（不带编号也算）、角上的小表是材料表或图签：不按详图读，框里那几圈轮廓留给 `features` 照数
        # （2026-11-09 第二轮复核 reader-1）
        out.notes.append(f"有 {len(sheets)} 个外框（编号表写着 {'、'.join(dict.fromkeys(sheets))}）里另画着两片以上"
                         "玻璃大小的闭合轮廓，不是一片一张的详图，没按详图读。")
