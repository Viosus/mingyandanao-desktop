"""幕墙立面图 → 玻璃清单：配置看填充、尺寸看标注（2026-09-29）。

定位
----
用户原话：「现在在 docs 里面有一份 s1 配置平立面图和一份 s1 配置楼的玻璃尺寸统计，尺寸统计是给
claude 平立面图做的，现在要让 qwen 也能实现一样的功能。」那份统计是 Claude 边写脚本边看图做出来的
（九步：转 DXF → 递归抽实体 → 渲染看图 → 图例填充对照 → 尺寸分链 → 问人取哪一排 → 逐行录入 →
出 Excel → 回复）。qwen 在应用里既跑不了脚本、也看不见填充，所以那九步里**能算的全在这里算**，
qwen 只做理解语义的那一半（部位叫什么、哪几行该挪去待确认、要人核实什么，见
`bll/formats/glass_takeoff.py`）。**数字只从这里来**（铁律 1、2）。

这张图（samples 里那份 S1 配套楼平立面图，n = 1 份真实立面图）上量出来的几件事，写成了判据：

- **真内容在图块里**：模型空间顶层只有 44 个填充、31 条标注；递归进 253 个图块（深 8 层）之后是
  2898 个填充、741 条标注、2697 条文字。所以一律递归 `virtual_entities()`。
  **不含填充 / 标注 / 文字的块不进去**（`_relevant`）：这张图 19 万条 LINE，全展开要多 13 秒，
  而线在这里一条都用不上。
- **坐标要转 WCS**：extrusion 朝下的填充、文字，存的 x 是反号的——不转的话西立面的包围盒
  从 70 万横跨到 -86 万（同 `geom.py` 那条 OCS 教训）。这里用 `ocs().to_wcs()`，任意挤出方向都对。
- **图例按排列认，不按「图例」二字认**：一列同样大小的色块、每块右边同一行一条文字 = 图例
  （这张图两个图框各一份，21 行，玻璃 9 种）。「图例」二字找得到只是加分项，找不到照认并说一句。
  **同一个图案名在图例里可能是非玻璃材料**（ZIGZAG = 仿石铝板），所以材料是不是玻璃看的是图例里
  的**文字**（`glass_keywords`），不看图案名。
- **立面按空间聚，不按图块分**：LM-02 的「棋牌室西立面」是一个时间戳块 + 一块散在顶层的玻璃填充
  + 另一个块里的栏板拼成的；「桌球室东立面」左边的曲面玻璃和中间的窗隔着 8 米非玻璃区，靠一条
  横跨两边的总尺寸连起来。所以：玻璃区按间距聚成团 → 一条连续的尺寸链跨着两团就并 →
  两团的标题是同一个也并。
- **立面名先认图上的标题**：立面正下方一条带「立面」二字的文字（这张图 LM-02 七个立面全是这种，
  Claude 那份当时没读出来、按轴号起了名），再认图块名（西立面 / 北立面…），再认轴号（「4~6轴立面」）。
- **标注值只认 `actual_measurement`（组码 42）**，全仓禁用 `get_measurement()`（CLAUDE.md 那条：
  它对没有 angle 的对齐标注静默返回 0）。文字被改写成别的数时以改写的为准（图上印的就是它）。

宽度取哪一排（Claude 工作流第 6 步「遇到歧义先问用户」）
------------------------------------------------------
同一玻璃区里上下两排尺寸常常不一样（西立面主幕墙上排 2050+2050、下排 4100）。那一次用户在对话里
拍的板是：**主幕墙按玻璃区内贴底边那一排，栏板按最上一排**。这里照这个作缺省
（`config/dwg.yaml` 的 `elevation.width_row`，铁律 4），但**每一行都把另一排的写法记进备注**
（「上排为 2050+2050」），所选那一排横跨柱子或饰面也逐条记（「跨柱：含约 600 宽铝板，实际玻璃约
1400」）——同 Claude 那份的做法：按选定的出表，冲突标出来。

- 栏板（配置里带「栏板」）：从玻璃区里到区顶上方 `rail_above_max` 以内，**逐段取最高的那一排**
  （北立面的栏板是两条不同高度的链拼起来的）。上方隔着别的玻璃区的链不算——那是别人的。
- 其余：只取**玻璃区里面**的链，逐段取最低的那一排。区里一条链都没有的，**不退到区外的链**，
  整块放进待确认并把区外那几排写出来（北立面 15+2.28SGP 左中段就是这样，Claude 同样放进了待确认）。
- 门、亮子这类**嵌在玻璃区里的另一种玻璃填充**（西立面 2100 那一格：十字花纹 + ANGLE）单独成行：
  宽度找一段与它两边对得上的标注（交并比 ≥ `sub_iou`），高度同理找竖向标注。被它们占掉大半的那一段
  主幕墙不再另计。
- 区里没有分块尺寸、又不是一块独立的小玻璃的（大门洞、弧形门厅、柱间大片），不编分块，放进待确认
  并写上配置与填充范围的尺寸（Claude 工作流第 7 步）。独立的小玻璃（四周不挨着别的玻璃、两边都
  不超过 `single_pane_max`，比如桌球室东立面那两块窗）计块数，宽高没标注就是缺数据（见下一节）。

宽、高只写图上标注的数；没有标注就是「缺数据」（2026-09-30 用户拍板）
--------------------------------------------------------------------
用户原话：「claude 出的结果里面有几片玻璃其实是缺失了数据，但是依旧伪造数据标上去了，望现在的版本
不要伪造数据，没有数据可以提醒数据缺失。」逐行查过：Claude 那份有 15 行 41 块的高度在所在立面上
根本没有标注——东立面 19+3.04SGP 那 6 块写的 5870（来源还写着「图上标注」）是借了泳池那张图的，
LM-02 那 35 块栏板的 2020 图上一条都没有，南立面右段那 3 块的 4650 是沿用左段的。
第一版这里也犯同一个毛病，只是换成了「量」：124 块的高（4 块连宽）是按填充范围或玻璃竖线**量**出来
填进去的——填充画多大不等于玻璃多大（东立面那块填充 6070，真高是多少图上没说）。所以：

- 宽、高那两个字段（`TakeoffRow.w` / `h`）**只放标注值**，没有标注就是 None、`w_how` / `h_how` 写
  `MISSING`（「缺数据」）；
- 量得的数放在 `w_ref` / `h_ref`（连同怎么量的：按填充范围 / 按玻璃竖线），**只供参考、不进面积**；
- 块数照计（块数来自填充与分格，是图上有的）；面积只算宽高都有标注的行（`ElevationRead.total_area`），
  缺了几块单独报（`missing_pieces`）。

做不到的（铁律 3，别让人顺手取）
--------------------------------
- **打孔 / 飞边 / 涂黑 / 挖缺**：立面图上本来就没有，这里不读，出表写「未标注」。
- **天正代理实体**（ACAD_PROXY_ENTITY，天正的图名、标高）读不出，要报数。
- **分格尺寸不等于玻璃尺寸**：这里给的是图上的分格标注，不扣胶缝、不扣框；跨柱的在备注里写明。
- 样本只有这一份，判据是照它量的；产物恒 needs_review，不落库、不进报价与导出。

零 Qt、不读库、不写文件（铁律 9）。
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Tuple

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

_DEFAULTS: dict = {
    # 递归进图块的最大深度（Claude 工作流写的是「8 层左右」）
    "max_depth": 8,
    # 图例上方的标题字样（找得到只是加分项）
    "legend_titles": ["图例", "材料图例", "材质图例"],
    # 图例里一列色块至少这么多行才当成图例
    "legend_min_rows": 3,
    # 图例文字里带这些字样的是玻璃；带 non_glass_keywords 的一律不是（「玻璃幕墙铝板」这种）
    "glass_keywords": ["玻璃", "中空", "夹层", "夹胶", "SGP", "PVB", "Low-E", "LOW-E", "low-e"],
    "non_glass_keywords": ["铝板", "石材", "不锈钢", "水包砂", "涂料", "格栅", "百叶", "钢板",
                           "铝单板", "蜂窝", "真石漆"],
    # 配置里带这些字样的玻璃区按「栏板」取排
    "rail_keywords": ["栏板", "栏杆"],
    # 玻璃填充任一边小于这个数（mm）就当成节点细部，不当玻璃区（图例同名图案被细部节点用）
    "min_zone_side": 250.0,
    # 两块玻璃区之间空这么远以内算同一个立面（mm）
    "cluster_gap": 3000.0,
    # 尺寸线离玻璃区这么远以内才算它的（mm）
    "dim_link_gap": 6000.0,
    # 两条标注的尺寸线位置差这么多以内算同一排（mm）
    "chain_tol": 60.0,
    # 两段标注首尾相差这么多以内算连着（mm）
    "join_tol": 5.0,
    # 栏板：区顶上方这么远以内的链还算它的「最上一排」（mm）。
    # 北立面区顶上方 3221 那条是雨棚的总尺寸，457 那条才是栏板分格。
    "rail_above_max": 1500.0,
    # 所选那一段里玻璃不到这么大比例，就不是一块玻璃（柱子、饰面那一段）
    "min_glass_ratio": 0.2,
    # 所选那一段里压着这么宽的非玻璃（mm）就在备注里写「跨柱」
    "column_note_min": 100.0,
    # 嵌在玻璃区里的小块（门、亮子）与标注对得上的判据：交并比
    "sub_iou": 0.9,
    # 一段里第二块玻璃填充占到这么大比例，才在备注里写「可能不止一块玻璃」
    "straddle_min_ratio": 0.2,
    # 两块玻璃填充之间空这么多以内算「紧挨着」（一段里有这种接缝就放进待确认）
    "seam_tol": 100.0,
    # 按玻璃竖线量出来的栏板高度最多是填充高的几倍（东立面 / 棋牌室是 2020 对 1200～1220，1.7 倍；
    # 北立面柱间那块 1220 高的栏板旁边是 2980 高的一格，它的边线跨过栏板填充，2.4 倍）
    "rail_line_max_ratio": 2.0,
    # 门扇至少这么高（mm），矮的嵌块不叫门
    "door_min_h": 1800.0,
    # 栏板玻璃竖线至少这么多条同一长度才采信
    "min_rail_lines": 3,
    # 同一条链上首尾相接的几段标注加起来正好盖住一块玻璃时，最多看几段——**只当参考写进
    # 「图上量得」，不当尺寸**（南立面圆柱外包板的分块、洽谈区楼层标高的分段都会碰巧和玻璃一样高）
    "max_sum_parts": 4,
    # 画在立面中间（不在立面两边）的竖向尺寸，只给离它这么近（mm）的玻璃当高度用
    "local_dim_reach": 1000.0,
    # 分格线落在门里、离门两边都远于这个数（mm），这一排就不是这块区的分格
    "cut_tol": 100.0,
    # 小块占掉那一段这么大比例，那一段的主幕墙就不再另计
    "sub_cover": 0.6,
    # 高度：竖向标注与玻璃区高度的交并比到这个数、而且数值与填充高差在 height_tol 以内才采信。
    # 东立面 19+3.04SGP 那块填充高 6070，竖向只有层高 6500（交并比 0.905）——光看交并比就采信成 6500
    "height_iou": 0.9,
    "height_tol": 150.0,
    # 量出来的尺寸取整到几毫米（填充边界常差一两毫米：5021 → 5020）
    "measure_round": 5.0,
    # 独立的小玻璃（四周不挨着别的玻璃、没有分块尺寸）两边都不超过这个数才计块数（宽高没标注照样是缺数据）（mm）
    "single_pane_max": [3000.0, 6000.0],
    # 挨着：两块玻璃区之间空这么多以内算挨着（mm）
    "touch_tol": 50.0,
    # 立面标题里带这些字样；标题在立面正下方这么远以内（mm）
    "title_keywords": ["立面"],
    "title_max_gap": 12000.0,
    # 轴号文字所在的图层 / 块名里带这些字样
    "axis_hints": ["AXIS", "轴"],
    # 图框的图号长这样（LM-01、A-101、JS03）
    "sheet_no_pattern": r"^[A-Za-z]{1,4}[-_]?\d{1,3}[A-Za-z]?$",
    # 宽度取哪一排：rail = 栏板，default = 其余。
    #   top = 最上一排（含区顶上方 rail_above_max 以内）；bottom = 区内最低一排；
    #   inside_top = 区内最高一排
    "width_row_rail": "top",
    "width_row_default": "bottom",
    # 标注值保留几位小数（立面分格图上都是整数）
    "dim_decimals": 0,
    # qwen 写的「需要人工核实」里出现这些字样（叫人去推算尺寸）就整条丢掉（bll/formats/glass_takeoff.py）。
    # 2026-09-30 评测实见：「按立面整体比例及相邻构件关系补全」「依据周边分格线或设计意图拆分计算」「反推」
    "ai_guess_words": ["反推", "倒推", "推算", "估算", "按比例", "整体比例", "相邻构件", "设计意图",
                       "拆分计算", "按周边", "根据周边", "依据周边", "参照周边", "折算"],
}

_ROW_ZH = {"top": "最上一排", "bottom": "玻璃区内最低一排", "inside_top": "玻璃区内最高一排"}

#: 宽或高图上没有标注时，表上那一格写这个（2026-09-30 用户：「不要伪造数据，没有数据可以提醒数据缺失」）
MISSING = "缺数据"
LABELED = "图上标注"


def load_params(overrides: dict | None = None) -> dict:
    """限值 / 词表现读现用（铁律 4）。**代码层缺省与 YAML 一致**：装过老版本的机器上
    `dwg.yaml` 没有 `elevation` 段（升级机器读不到新增配置段那个坑），照缺省跑。"""
    params = {k: (list(v) if isinstance(v, list) else v) for k, v in _DEFAULTS.items()}
    try:
        from bll.config import load_dwg_config

        cfg = (load_dwg_config() or {}).get("elevation")
    except Exception:                        # noqa: BLE001 - 配置坏了用默认
        cfg = None
    for src in ((cfg if isinstance(cfg, dict) else {}), (overrides or {})):
        for key, value in (src or {}).items():
            if key == "width_row" and isinstance(value, dict):
                for sub in ("rail", "default"):
                    if str(value.get(sub) or "") in _ROW_ZH:
                        params[f"width_row_{sub}"] = str(value[sub])
                continue
            if key not in _DEFAULTS:
                continue
            base = _DEFAULTS[key]
            if isinstance(base, list):
                if isinstance(value, (list, tuple)):
                    try:
                        params[key] = [type(base[0])(v) for v in value] if base else list(value)
                    except (TypeError, ValueError):
                        continue
            elif isinstance(base, str):
                params[key] = str(value)
            else:
                try:
                    params[key] = type(base)(value)
                except (TypeError, ValueError):
                    continue
    for sub in ("rail", "default"):
        if params[f"width_row_{sub}"] not in _ROW_ZH:
            params[f"width_row_{sub}"] = _DEFAULTS[f"width_row_{sub}"]
    return params


# ── 结构 ──────────────────────────────────────────────────────────────────
#: `typing.Tuple` 不写 `tuple[...]`：这一行在运行时求值，Win7 那一版是 Python 3.8
Box = Tuple[float, float, float, float]


@dataclass
class FlatHatch:
    pattern: str
    key: str                  # 对图例用的键：图案名（实心填充带上颜色）
    box: Box
    parts: list[Box]          # 每条边界各自的外接矩形
    layer: str
    top: str                  # 顶层图块（名@句柄），顶层散着的是 ""
    #: 在哪个布局里（"Model" 或图纸空间布局名）：编号对照图按它找页（`bll/dwg/bubbles`，2026-10-21）
    space: str = "Model"


@dataclass
class FlatDim:
    axis: str                 # "H" 量水平方向 / "V" 量竖直方向
    pos: float                # 尺寸线所在的 y（H）或 x（V）
    a: float                  # 量的那一段的起点（H 是 x，V 是 y）
    b: float
    value: float
    text: str                 # 图上改写过的文字（没改写是空串）
    top: str


@dataclass
class FlatText:
    text: str
    x: float
    y: float
    height: float
    layer: str
    path: tuple[str, ...]     # 所在图块链（顶层在前）


@dataclass
class Flat:
    hatches: list[FlatHatch] = field(default_factory=list)
    dims: list[FlatDim] = field(default_factory=list)
    texts: list[FlatText] = field(default_factory=list)
    inserts: list[object] = field(default_factory=list)   # 顶层带属性的块引用（认图框用）
    #: 竖直的线段 (x, 下端 y, 上端 y)：栏板玻璃的竖线（量高度用）。只留够长的
    vlines: list[tuple[float, float, float]] = field(default_factory=list)
    proxies: int = 0
    skipped: int = 0          # 展开失败的块引用


@dataclass
class LegendEntry:
    key: str
    pattern: str
    material: str
    is_glass: bool
    ambiguous: bool = False   # 同一种填充在图例里写着两种材料


@dataclass
class Segment:
    a: float
    b: float
    value: float

    @property
    def width(self) -> float:
        return self.b - self.a


@dataclass
class Chain:
    """一排尺寸：同一条尺寸线上的几段。"""

    axis: str
    pos: float
    segs: list[Segment]
    cid: int = 0

    @property
    def lo(self) -> float:
        return min(s.a for s in self.segs)

    @property
    def hi(self) -> float:
        return max(s.b for s in self.segs)


@dataclass
class Zone:
    zid: int
    config: str
    pattern: str
    box: Box
    parts: list[Box]
    parent: int = -1          # 嵌在哪块玻璃区里（门、亮子）；-1 = 自己就是一块区
    elev: int = -1
    space: str = "Model"      # 填充在哪个布局里（同 FlatHatch.space）

    @property
    def w(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def h(self) -> float:
        return self.box[3] - self.box[1]


@dataclass
class TakeoffRow:
    """明细一行。**配置与尺寸在同一行**（Claude 工作流的第一条要求）。"""

    rid: str
    elev: int
    sheet_no: str
    elevation: str
    part: str
    config: str
    w: float | None
    h: float | None
    qty: int = 1
    w_how: str = ""           # 图上标注 / 缺数据
    h_how: str = ""
    notes: list[str] = field(default_factory=list)
    x: float = 0.0            # 排序用
    y: float = 0.0
    #: 图上**量得**的数（缺数据时才有）：只供参考，**不进宽高那两格、不进面积**（2026-09-30 用户：
    #: 「claude 出的结果里面有几片玻璃其实是缺失了数据，但是依旧伪造数据标上去了……没有数据可以提醒数据缺失」）
    w_ref: float | None = None
    h_ref: float | None = None
    w_ref_how: str = ""       # 按填充范围量 / 按玻璃竖线量（…）
    h_ref_how: str = ""
    #: 这一行的每一块玻璃在图上的中心：(布局名, x, y)，一块一条（几块并成一行时跟着并）。
    #: 编号对照图在这几处画圈，圈里是这一行的序号（`bll/dwg/bubbles`，2026-10-21）
    marks: list[tuple[str, float, float]] = field(default_factory=list)
    #: 来自哪份图纸（`read_elevations` 的 path；几份图一起统计时编号对照图按它分份）
    src: str = ""

    @property
    def complete(self) -> bool:
        return self.w is not None and self.h is not None

    @property
    def source(self) -> str:
        if self.w is None and self.h is None:
            return "宽高都缺数据"
        if self.w is None:
            return "宽度缺数据"
        if self.h is None:
            return "高度缺数据"
        return "图上标注"

    @property
    def ref_text(self) -> str:
        """「图上量得（仅供参考）」那一格：宽约 1600（按填充范围量）；高约 2625（按填充范围量）。"""
        parts = []
        if self.w is None and self.w_ref:
            parts.append(f"宽约 {_fmt(self.w_ref)}（{self.w_ref_how}）")
        if self.h is None and self.h_ref:
            parts.append(f"高约 {_fmt(self.h_ref)}（{self.h_ref_how}）")
        return "；".join(parts)


@dataclass
class PendingZone:
    """待确认：有玻璃填充、但没有分块尺寸的区域（不编分块）。"""

    elev: int
    sheet_no: str
    elevation: str
    region: str
    config: str
    reason: str
    w: float = 0.0
    h: float = 0.0
    #: 这一处在图上的中心（同 TakeoffRow.marks）、来自哪份图纸
    marks: list[tuple[str, float, float]] = field(default_factory=list)
    src: str = ""


@dataclass
class ElevationInfo:
    idx: int
    name: str
    name_how: str             # 标题 / 图块名 / 轴号 / 编号
    sheet_no: str
    sheet_title: str
    box: Box
    zones: int = 0
    chains: int = 0
    #: 立面范围里的文字（去掉纯数字 / 标高 / 尺寸，去重，至多 40 条）——给 qwen 起部位名、立面名用
    texts: list[str] = field(default_factory=list)
    #: 立面**正下方**的文字（图名一般写在这儿），由近到远，至多 8 条。程序认不出图名时
    #: （标题里没写「立面」二字、写的是「展开图」之类），qwen 靠它起名——2026-09-30 测过：
    #: 不给它这一段，立面名抹掉之后它 0/10 认得回来（它没瞎起，是没线索）
    below: list[str] = field(default_factory=list)


@dataclass
class ElevationRead:
    path: str = ""
    legend: list[LegendEntry] = field(default_factory=list)
    legend_note: str = ""
    elevations: list[ElevationInfo] = field(default_factory=list)
    rows: list[TakeoffRow] = field(default_factory=list)
    pending: list[PendingZone] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    rule: str = ""
    note: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.rows or self.pending)

    @property
    def total_pieces(self) -> int:
        return sum(r.qty for r in self.rows)

    @property
    def missing_pieces(self) -> int:
        """宽或高图上没有标注的块数（表上写「缺数据」，不进面积）。"""
        return sum(r.qty for r in self.rows if not r.complete)

    @property
    def total_area(self) -> float:
        """**只算宽高都有标注的行**。缺数据的那几块不拿量得的数去凑（铁律 3）。"""
        return sum(r.w * r.h * r.qty for r in self.rows if r.complete) / 1e6


# ── 第 2 步：递归抽实体 ────────────────────────────────────────────────────
_KEEP = {"TEXT", "MTEXT", "ATTRIB", "DIMENSION", "HATCH", "LINE", "LWPOLYLINE"}


def _wcs(entity, x: float, y: float) -> tuple[float, float]:
    try:
        p = entity.ocs().to_wcs((x, y, 0.0))
        return float(p[0]), float(p[1])
    except Exception:                        # noqa: BLE001 - 取不到 OCS 就按 WCS
        return x, y


def _hatch_parts(e) -> list[Box]:
    parts: list[Box] = []
    for bp in e.paths:
        pts: list[tuple[float, float]] = []
        if hasattr(bp, "vertices"):
            pts = [(float(v[0]), float(v[1])) for v in bp.vertices]
        elif hasattr(bp, "edges"):
            for ed in bp.edges:
                for name in ("start", "end"):
                    v = getattr(ed, name, None)
                    if v is not None:
                        pts.append((float(v[0]), float(v[1])))
                c = getattr(ed, "center", None)
                r = getattr(ed, "radius", None)
                if c is not None and r:
                    pts += [(float(c[0]) - r, float(c[1]) - r), (float(c[0]) + r, float(c[1]) + r)]
        if len(pts) < 2:
            continue
        pts = [_wcs(e, x, y) for x, y in pts]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        parts.append((min(xs), min(ys), max(xs), max(ys)))
    return parts


def _dim_of(e, top: str, decimals: int) -> FlatDim | None:
    d = e.dxf
    try:
        if int(d.get("dimtype", 0)) & 7 not in (0, 1):     # 只要线性 / 对齐标注
            return None
        value = d.get("actual_measurement")
        if value is None:
            return None
        p2 = d.get("defpoint2")
        p3 = d.get("defpoint3")
        p0 = d.get("defpoint")
        if p2 is None or p3 is None or p0 is None:
            return None
        text = str(d.get("text", "") or "").strip()
        shown = re.sub(r"\\[A-Za-z][^;]*;|[{}]", "", text).replace("<>", "").strip()
        if shown and re.fullmatch(r"\d+(?:\.\d+)?", shown):
            value = float(shown)            # 图上改写成了别的数：以印出来的为准
        if int(d.get("dimtype", 0)) & 7 == 1:
            dx, dy = float(p3[0]) - float(p2[0]), float(p3[1]) - float(p2[1])
            ang = 0.0 if abs(dx) >= abs(dy) else 90.0
            if min(abs(dx), abs(dy)) > 0.02 * max(abs(dx), abs(dy), 1e-9):
                return None                 # 斜着量的，不是分格
        else:
            ang = float(d.get("angle", 0.0) or 0.0) % 180.0
    except Exception:                        # noqa: BLE001 - 畸形标注跳过
        return None
    value = round(float(value), decimals) if decimals else float(round(float(value)))
    if value <= 0:
        return None
    if ang < 1 or ang > 179:
        a, b = sorted((float(p2[0]), float(p3[0])))
        return FlatDim("H", float(p0[1]), a, b, value, text, top)
    if abs(ang - 90) < 1:
        a, b = sorted((float(p2[1]), float(p3[1])))
        return FlatDim("V", float(p0[0]), a, b, value, text, top)
    return None


def flatten(doc, params: dict | None = None, should_stop=None) -> Flat:
    """模型空间里的填充 / 标注 / 文字全部抽出来（递归进图块，坐标一律 WCS）。"""
    params = params or load_params()
    depth_max = int(params["max_depth"])
    decimals = int(params["dim_decimals"])
    min_line = float(params["min_zone_side"])
    out = Flat()
    relevant: dict[str, bool] = {}
    here = ["Model"]                         # 正在抽哪个布局（填充记下它，编号对照图按它找页）

    def _relevant(name: str, seen: frozenset = frozenset()) -> bool:
        if name in relevant:
            return relevant[name]
        if name in seen:
            return False
        block = doc.blocks.get(name)
        hit = False
        if block is not None:
            for e in block:
                t = e.dxftype()
                if t in _KEEP or t == "ATTDEF":
                    hit = True
                    break
                if t == "INSERT" and (_relevant(str(e.dxf.name), seen | {name})
                                      or len(getattr(e, "attribs", []) or [])):
                    hit = True
                    break
        relevant[name] = hit
        return hit

    def _take(e, path: tuple[str, ...], top: str) -> None:
        t = e.dxftype()
        try:
            lay = str(e.dxf.get("layer", "") or "")
            if t in ("TEXT", "ATTRIB"):
                p = e.dxf.insert
                ap = e.dxf.get("align_point")
                if ap is not None and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)):
                    p = ap
                x, y = _wcs(e, float(p[0]), float(p[1]))
                txt = strip_text_codes(str(e.dxf.get("text", "") or "")).strip()
                if txt:
                    out.texts.append(FlatText(txt, x, y, float(e.dxf.get("height", 0) or 0), lay, path))
            elif t == "MTEXT":
                p = e.dxf.insert                 # MTEXT 的插入点本来就是 WCS
                txt = str(mtext_plain(e) or "").strip()
                if txt:
                    out.texts.append(FlatText(txt, float(p[0]), float(p[1]),
                                              float(e.dxf.get("char_height", 0) or 0), lay, path))
            elif t == "DIMENSION":
                d = _dim_of(e, top, decimals)
                if d is not None:
                    out.dims.append(d)
            elif t == "HATCH":
                parts = _hatch_parts(e)
                if parts:
                    box = (min(p[0] for p in parts), min(p[1] for p in parts),
                           max(p[2] for p in parts), max(p[3] for p in parts))
                    pat = str(e.dxf.get("pattern_name", "") or "")
                    key = pat
                    if int(e.dxf.get("solid_fill", 0) or 0) and pat.upper() == "SOLID":
                        key = f"SOLID/{int(e.dxf.get('color', 256) or 256)}"
                    out.hatches.append(FlatHatch(pat, key, box, parts, lay, top, here[0]))
            elif t == "LINE":
                s0, s1 = e.dxf.start, e.dxf.end
                if abs(float(s0[0]) - float(s1[0])) < 1.0 and abs(float(s0[1]) - float(s1[1])) >= min_line:
                    lo, hi = sorted((float(s0[1]), float(s1[1])))
                    out.vlines.append((float(s0[0]), lo, hi))
            elif t == "LWPOLYLINE":
                pts = [_wcs(e, float(q[0]), float(q[1])) for q in e.get_points("xy")]
                if e.closed and len(pts) > 2:
                    pts.append(pts[0])
                for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
                    if abs(xa - xb) < 1.0 and abs(ya - yb) >= min_line:
                        out.vlines.append((xa, min(ya, yb), max(ya, yb)))
            elif t == "ACAD_PROXY_ENTITY":
                out.proxies += 1
            elif t == "INSERT":
                name = str(e.dxf.name)
                for a in getattr(e, "attribs", []) or []:
                    _take(a, path + (name,), top)
                if len(path) >= depth_max or not _relevant(name):
                    return
                try:
                    for ve in e.virtual_entities():
                        _take(ve, path + (name,), top)
                except Exception:            # noqa: BLE001 - 展不开的块要报数
                    out.skipped += 1
        except Exception:                    # noqa: BLE001 - 单个坏实体不拖垮整张图
            log.debug("跳过一个实体 %s", t, exc_info=True)

    spaces = [doc.modelspace()]
    try:
        spaces += [lay for lay in doc.layouts if lay.name != "Model"]
    except Exception:                        # noqa: BLE001
        pass
    for space in spaces:
        try:
            here[0] = str(space.name)
        except Exception:                    # noqa: BLE001
            here[0] = "Model"
        for e in space:
            if should_stop is not None and should_stop():
                return out
            if e.dxftype() == "INSERT":
                top = f"{e.dxf.name}@{e.dxf.handle}"
                if len(getattr(e, "attribs", []) or []):
                    out.inserts.append(e)
                name = str(e.dxf.name)
                for a in e.attribs:
                    _take(a, (top,), top)
                if not _relevant(name):
                    continue
                try:
                    for ve in e.virtual_entities():
                        _take(ve, (top,), top)
                except Exception:            # noqa: BLE001
                    out.skipped += 1
            else:
                _take(e, (), "")
    return out


# ── 第 4 步：图例 ─────────────────────────────────────────────────────────
def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def is_glass_material(material: str, params: dict) -> bool:
    m = str(material or "")
    if any(k in m for k in params["non_glass_keywords"]):
        return False
    return any(k in m for k in params["glass_keywords"])


def read_legend(flat: Flat, params: dict) -> tuple[list[LegendEntry], list[FlatHatch], str]:
    """认图例：一列同样大小的色块、每块右边同一行一条文字。

    返回 (图例条目, 当成图例色块的那几个填充, 一句说明)。"""
    cands = [h for h in flat.hatches if h.box[2] > h.box[0] and h.box[3] > h.box[1]]
    cands.sort(key=lambda h: (h.box[0], -h.box[3]))
    groups: list[list[FlatHatch]] = []
    for h in cands:
        w, hh = h.box[2] - h.box[0], h.box[3] - h.box[1]
        for g in groups:
            r = g[0]
            rw, rh = r.box[2] - r.box[0], r.box[3] - r.box[1]
            if (abs(h.box[0] - r.box[0]) <= 0.02 * rw and abs(w - rw) <= 0.03 * rw
                    and abs(hh - rh) <= 0.05 * rh):
                g.append(h)
                break
        else:
            groups.append([h])

    entries: dict[str, LegendEntry] = {}
    swatches: list[FlatHatch] = []
    titled = 0
    min_rows = int(params["legend_min_rows"])
    titles = {_norm(t) for t in params["legend_titles"]}
    for g in groups:
        ys = {round(h.box[1]) for h in g}
        if len(g) < min_rows or len(ys) < min_rows:
            continue
        paired: list[tuple[FlatHatch, str]] = []
        for h in g:
            x0, y0, x1, y1 = h.box
            w, hh = x1 - x0, y1 - y0
            best = None
            for t in flat.texts:
                if not (x1 < t.x <= x1 + 15 * w):
                    continue
                if not (y0 - 0.3 * hh <= t.y <= y1 + 0.3 * hh):
                    continue
                d = (t.x - x1, abs(t.y - (y0 + y1) / 2))
                if best is None or d < best[0]:
                    best = (d, t.text)
            if best is not None:
                paired.append((h, best[1]))
        if len(paired) < 0.6 * len(g):
            continue
        top_y = max(h.box[3] for h in g)
        gx0 = min(h.box[0] for h in g)
        rh = g[0].box[3] - g[0].box[1]
        if any(_norm(t.text) in titles and top_y <= t.y <= top_y + 4 * rh
               and abs(t.x - gx0) <= 3 * (g[0].box[2] - g[0].box[0]) for t in flat.texts):
            titled += 1
        swatches += g
        for h, material in paired:
            material = material.strip()
            old = entries.get(h.key)
            if old is None:
                entries[h.key] = LegendEntry(h.key, h.pattern, material,
                                             is_glass_material(material, params))
            elif _norm(old.material) != _norm(material):
                old.ambiguous = True
                old.material = f"{old.material} / {material}"
    legend = sorted(entries.values(), key=lambda e: (not e.is_glass, e.material))
    if not legend:
        note = "图上没认出图例（一列色块、每块右边写着材料名），分不出哪块填充是哪种玻璃。"
    elif titled:
        note = f"图例 {len(legend)} 种，其中玻璃 {sum(e.is_glass for e in legend)} 种。"
    else:
        note = (f"图例 {len(legend)} 种（其中玻璃 {sum(e.is_glass for e in legend)} 种）；"
                "图上没找到「图例」二字，是按「一列色块 + 右边的材料名」认的。")
    return legend, swatches, note


# ── 第 5 步：分立面、尺寸分链 ────────────────────────────────────────────
def _gap(a: Box, b: Box) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return max(dx, dy)


def _union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _inside(inner: Box, outer: Box, tol: float) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _iou(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = _overlap(a0, a1, b0, b1)
    union = max(a1, b1) - min(a0, b0)
    return inter / union if union > 0 else 0.0


def _merge_intervals(iv: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _covered(a: float, b: float, iv: list[tuple[float, float]]) -> float:
    return sum(_overlap(a, b, x0, x1) for x0, x1 in iv)


class _DSU:
    def __init__(self, n: int) -> None:
        self.p = list(range(n))

    def find(self, i: int) -> int:
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def join(self, i: int, j: int) -> None:
        a, b = self.find(i), self.find(j)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def _runs(dims: list[FlatDim], params: dict) -> list[list[FlatDim]]:
    """同一排（尺寸线位置差 ≤ chain_tol）里首尾相接的一串标注。"""
    tol, jt = float(params["chain_tol"]), float(params["join_tol"])
    rows: list[list[FlatDim]] = []
    for d in sorted(dims, key=lambda d: d.pos):
        if rows and abs(d.pos - rows[-1][0].pos) <= tol:
            rows[-1].append(d)
        else:
            rows.append([d])
    out: list[list[FlatDim]] = []
    for row in rows:
        run: list[FlatDim] = []
        for d in sorted(row, key=lambda d: d.a):
            if run and d.a > max(x.b for x in run) + jt:
                out.append(run)
                run = []
            run.append(d)
        if run:
            out.append(run)
    return out


def _chains(dims: list[FlatDim], params: dict) -> list[Chain]:
    """按尺寸线位置聚成排。同一排里重复画的同一段只留一次；位置差 ≤ chain_tol 且互不重叠的并成一排
    （北立面左段栏板的链有两条尺寸线差 23mm，是同一排）。"""
    tol = float(params["chain_tol"])
    chains: list[Chain] = []
    for d in sorted(dims, key=lambda d: (d.axis, d.pos)):
        seg = Segment(d.a, d.b, d.value)
        placed = False
        for c in chains:
            if c.axis != d.axis or abs(c.pos - d.pos) > tol:
                continue
            if any(abs(s.a - seg.a) < 1 and abs(s.b - seg.b) < 1 for s in c.segs):
                placed = True               # 同一段画了两遍
                break
            if all(_overlap(s.a, s.b, seg.a, seg.b) <= 1.0 for s in c.segs):
                c.segs.append(seg)
                placed = True
                break
        if not placed:
            chains.append(Chain(d.axis, d.pos, [seg]))
    for i, c in enumerate(chains):
        c.segs.sort(key=lambda s: s.a)
        c.cid = i
    return chains


# ── 主入口 ────────────────────────────────────────────────────────────────
def read_elevations(doc, *, path: str = "", params: dict | None = None,
                    flat: Flat | None = None, progress=None, should_stop=None) -> ElevationRead:
    """一份立面图（ezdxf 文档）→ 玻璃明细 + 待确认。纯计算，不调模型。"""
    params = params or load_params()
    out = ElevationRead(path=path)
    say = progress or (lambda _msg: None)
    if flat is None:
        say("正在进图块里抽填充、标注和文字")
        flat = flatten(doc, params, should_stop)
    if not flat.proxies:
        from bll.dwg.geom import dropped_tch

        flat.proxies = dropped_tch(doc)         # LibreDWG 转的图里天正实体不输出，数在类表上（2026-10-22）
    out.stats = {"hatches": len(flat.hatches), "dims": len(flat.dims), "texts": len(flat.texts),
                 "proxies": flat.proxies, "skipped": flat.skipped}
    if flat.proxies:
        out.caveats.append(f"图上有 {flat.proxies} 个天正代理实体（图名、标高这类）读不出来。")
    if flat.skipped:
        out.caveats.append(f"有 {flat.skipped} 个图块展不开，里面的东西没读到。")

    legend, swatches, out.legend_note = read_legend(flat, params)
    out.legend = legend
    out.rule = (f"栏板宽度按{_ROW_ZH[params['width_row_rail']]}取；"
                f"其余玻璃宽度按{_ROW_ZH[params['width_row_default']]}取")
    if not legend:
        out.note = out.legend_note
        return out
    by_key = {e.key: e for e in legend}
    swatch_ids = {id(h) for h in swatches}

    # 玻璃区与非玻璃（柱子、饰面）区
    min_side = float(params["min_zone_side"])
    zones: list[Zone] = []
    facings: list[tuple[Box, str]] = []
    ambiguous_zones: list[FlatHatch] = []
    for h in flat.hatches:
        if id(h) in swatch_ids:
            continue
        w, hh = h.box[2] - h.box[0], h.box[3] - h.box[1]
        ent = by_key.get(h.key)
        if ent is None or w < min_side or hh < min_side:
            continue
        if ent.ambiguous and ent.is_glass:
            ambiguous_zones.append(h)
            continue
        if ent.is_glass:
            zones.append(Zone(len(zones), ent.material, h.pattern, h.box, list(h.parts), space=h.space))
        else:
            facings.append((h.box, ent.material))
    if ambiguous_zones:
        out.caveats.append(f"有 {len(ambiguous_zones)} 块填充的图案在图例里对应两种材料，没当成玻璃计。")
    if not zones:
        out.note = "图上认出了图例，但立面里没有一块玻璃填充。"
        return out

    # 同一种玻璃的几块填充互相叠着（曲面玻璃顶上补画的 1330×1330、底下的 645×835 压在
    # 2030×10370 身上）：是同一片玻璃面，并成一块，不然每块各报一条待确认
    zones = _merge_overlapping(zones)

    # 嵌在别的玻璃区里的小块（门扇、亮子）
    tol = float(params["touch_tol"])
    for z in zones:
        best = None
        for o in zones:
            if o is z or o.w * o.h <= z.w * z.h:
                continue
            if _inside(z.box, o.box, tol) and (best is None or o.w * o.h < best.w * best.h):
                best = o
        if best is not None:
            z.parent = best.zid
    for z in zones:                          # 只挂到最外那一层
        seen = set()
        while z.parent >= 0 and zones[z.parent].parent >= 0 and z.parent not in seen:
            seen.add(z.parent)
            z.parent = zones[z.parent].parent

    # 聚成立面
    say("正在把玻璃区分到各个立面")
    tops = [z for z in zones if z.parent < 0]
    dsu = _DSU(len(zones))
    gap = float(params["cluster_gap"])
    for i, a in enumerate(tops):
        for b in tops[i + 1:]:
            if _gap(a.box, b.box) <= gap:
                dsu.join(a.zid, b.zid)
    for z in zones:
        if z.parent >= 0:
            dsu.join(z.zid, z.parent)
    link = float(params["dim_link_gap"])

    def _clusters() -> dict[int, Box]:
        boxes: dict[int, Box] = {}
        for z in zones:
            r = dsu.find(z.zid)
            boxes[r] = _union(boxes[r], z.box) if r in boxes else z.box
        return boxes

    # 一串连续的标注横着跨过**左右并排**的两团 → 同一个立面（桌球室东立面：左边曲面玻璃、
    # 中间的窗，隔着 8 米非玻璃区，一条总尺寸连着）。上下叠着的两个立面之间也夹着尺寸链
    # （上一个的轴线总尺寸离下一个的顶不远），所以**两团在竖向上得有重叠**才并，不然
    # LM-02 七个立面会被一路串成一个（2026-09-29 实跑踩到）。
    # 还有一层：**只算离这串尺寸最近的那几团**。东立面的轴线总尺寸离它自己 2874、离下面并排的
    # 洽谈区南 / 北两个立面 5985，都在 dim_link_gap 以内，不这么收就把两个洽谈区并成一个（实跑踩到）。
    for run in _runs([d for d in flat.dims if d.axis == "H"], params):
        a, b, pos = min(d.a for d in run), max(d.b for d in run), run[0].pos
        cl = _clusters()
        far = {r: max(0.0, bx[1] - pos, pos - bx[3]) for r, bx in cl.items()
               if _overlap(a, b, bx[0], bx[2]) > 0}
        if not far:
            continue
        nearest = min(far.values())
        n0 = min(far, key=far.get)
        # 离得最近的那几团，或者和最近那团在尺寸线同一侧、中间没隔着别的团的（桌球室东立面：
        # 顶上那条总尺寸离左边曲面玻璃 336、离中间那扇窗 5577——窗在立面下半截）。
        # 东立面的轴线尺寸在东立面下面、在洽谈区上面，不同侧，所以不会把两个洽谈区串起来
        hit = [r for r, d in far.items() if d <= link and (
            d <= nearest + float(params["chain_tol"]) * 10
            or (_run_side(cl[r], pos) == _run_side(cl[n0], pos) != 0 and _run_clear(r, cl, pos)))]
        for i, r in enumerate(hit):
            for o in hit[i + 1:]:
                if _overlap(cl[r][1], cl[r][3], cl[o][1], cl[o][3]) > 0:
                    dsu.join(r, o)

    boxes = _clusters()
    # 标注分给立面：量的那一段和立面对得上、尺寸线离立面不远
    dims_of: dict[int, list[FlatDim]] = defaultdict(list)
    for d in flat.dims:
        best = None
        for r, bx in boxes.items():
            if d.axis == "H":
                ov = _overlap(d.a, d.b, bx[0], bx[2])
                far = max(0.0, bx[1] - d.pos, d.pos - bx[3])
            else:
                ov = _overlap(d.a, d.b, bx[1], bx[3])
                far = max(0.0, bx[0] - d.pos, d.pos - bx[2])
            if ov <= 0 or far > link:
                continue
            if best is None or far < best[0]:
                best = (far, r)
        if best is not None:
            dims_of[best[1]].append(d)

    # 立面名
    say("正在给每个立面找图名")
    names: dict[int, tuple[str, str]] = {}
    for r, bx in boxes.items():
        names[r] = _elevation_name(r, bx, zones, flat, dsu, params)
    # 标题相同的两团并成一个
    by_title: dict[str, int] = {}
    for r in sorted(boxes, key=lambda r: boxes[r][0]):
        nm, how = names[r]
        if how != "标题":
            continue
        if nm in by_title:
            dsu.join(by_title[nm], r)
            dims_of[by_title[nm]] += dims_of.pop(r, [])
        else:
            by_title[nm] = r
    boxes = _clusters()
    roots = {r: dsu.find(r) for r in list(dims_of)}
    merged_dims: dict[int, list[FlatDim]] = defaultdict(list)
    for r, ds in dims_of.items():
        merged_dims[roots[r]] += ds

    frames = _frames(doc, flat, params)
    order = sorted(boxes, key=lambda r: (_sheet_of(boxes[r], frames)[0], -boxes[r][3], boxes[r][0]))
    for n, r in enumerate(order, start=1):
        for z in zones:
            if dsu.find(z.zid) == r:
                z.elev = n
        nm, how = names.get(r) or _elevation_name(r, boxes[r], zones, flat, dsu, params)
        sheet_no, sheet_title = _sheet_of(boxes[r], frames)
        info = ElevationInfo(n, nm or f"立面{n}", how if nm else "编号", sheet_no, sheet_title, boxes[r])
        info.texts = _texts_in(boxes[r], flat)
        info.below = _texts_below(boxes[r], flat, params, [b for o, b in boxes.items() if o != r])
        out.elevations.append(info)
        vl = [v for v in flat.vlines if boxes[r][0] - link <= v[0] <= boxes[r][2] + link
              and v[2] >= boxes[r][1] - link and v[1] <= boxes[r][3] + link]
        _takeoff_one(info, [z for z in zones if z.elev == n], facings,
                     _chains(merged_dims.get(r, []), params), vl, params, out)
    # 同名立面（没有标题、图块名撞了）加序号，免得两行合并
    seen: dict[str, int] = defaultdict(int)
    for e in out.elevations:
        seen[e.name] += 1
    for e in out.elevations:
        if seen[e.name] > 1:
            e.name = f"{e.name}（{e.idx}）"
    name_of = {e.idx: e.name for e in out.elevations}
    for row in out.rows:
        row.elevation = name_of.get(row.elev, row.elevation)
    for p in out.pending:
        p.elevation = name_of.get(p.elev, p.elevation)
    out.rows = _merge_rows(out.rows)
    for row in out.rows:
        row.src = path
    for p in out.pending:
        p.src = path
    out.note = _summary(out)
    return out


_NUMERIC = re.compile(r"^[\s\d.,，。±+\-%PpXx×*/:：()（）mM]+$")


def _texts_in(box: Box, flat: Flat, limit: int = 40) -> list[str]:
    """立面范围里（外扩一成）有字义的文字：纯数字、标高、尺寸不要。"""
    x0, y0, x1, y1 = box
    px, py = 0.1 * (x1 - x0), 0.1 * (y1 - y0)
    seen: list[str] = []
    for t in flat.texts:
        if not (x0 - px <= t.x <= x1 + px and y0 - py <= t.y <= y1 + py):
            continue
        txt = re.sub(r"\s+", "", t.text)
        if len(txt) < 2 or len(txt) > 30 or _NUMERIC.match(txt) or txt in seen:
            continue
        seen.append(txt)
        if len(seen) >= limit:
            break
    return seen


def _texts_below(box: Box, flat: Flat, params: dict, others: list[Box], limit: int = 8) -> list[str]:
    """立面正下方（与认标题同一个范围）有字义的文字，由近到远。落在别的立面里的不要。"""
    x0, y0, x1, _y1 = box
    gap = float(params["title_max_gap"])
    pad = max(1000.0, 0.1 * (x1 - x0))
    hits: list[tuple[float, str]] = []
    for t in flat.texts:
        if not (x0 - pad <= t.x <= x1 + pad and y0 - gap <= t.y < y0):
            continue
        if any(o[0] <= t.x <= o[2] and o[1] <= t.y <= o[3] for o in others):
            continue
        txt = re.sub(r"\s+", "", t.text)
        if len(txt) < 2 or len(txt) > 20 or _NUMERIC.match(txt):
            continue
        hits.append((y0 - t.y, txt))
    seen: list[str] = []
    for _d, txt in sorted(hits):
        if txt not in seen:
            seen.append(txt)
        if len(seen) >= limit:
            break
    return seen


def _elevation_name(root: int, box: Box, zones: list[Zone], flat: Flat, dsu: _DSU,
                    params: dict) -> tuple[str, str]:
    """立面叫什么：图上的标题 > 图块名 > 轴号。都没有返回空串。"""
    x0, y0, x1, y1 = box
    gap = float(params["title_max_gap"])
    kws = params["title_keywords"]
    # 标题的锚点常在字中间，立面又常是玻璃区偏一边：「桌球室东立面图」的锚点比玻璃区右边缘
    # 偏出去 250（实跑踩到），所以左右各放宽一截
    pad = max(1000.0, 0.1 * (x1 - x0))
    best = None
    for t in flat.texts:
        if not any(k in t.text for k in kws) or len(t.text) > 20:
            continue
        if not (x0 - pad <= t.x <= x1 + pad) or not (y0 - gap <= t.y < y0):
            continue
        d = y0 - t.y
        if best is None or d < best[0]:
            best = (d, t.text)
    if best is not None:
        return re.sub(r"\s+", "", best[1]), "标题"
    tops: dict[str, int] = defaultdict(int)
    for h in flat.hatches:
        if h.top and any(k in h.top.split("@")[0] for k in kws) and _inside(h.box, box, 1.0):
            tops[h.top.split("@")[0]] += 1
    if tops:
        return max(tops.items(), key=lambda kv: kv[1])[0], "图块名"
    axes = [t for t in flat.texts
            if len(t.text) <= 3 and re.fullmatch(r"[A-Za-z0-9/]+", t.text)
            and any(h.upper() in (t.layer + "|" + "|".join(t.path)).upper() for h in params["axis_hints"])
            and x0 - 2000 <= t.x <= x1 + 2000 and y0 - gap <= t.y < y0]
    if len(axes) >= 2:
        axes.sort(key=lambda t: t.x)
        return f"{axes[0].text}~{axes[-1].text}轴立面", "轴号"
    return "", ""


def _frames(doc, flat: Flat, params: dict) -> list[tuple[Box, str, str]]:
    """图框：顶层带属性、把立面框在里面的大块引用。返回 (矩形, 图号, 图名)。"""
    from bll.dwg.sheets import _frame_rect

    pat = re.compile(params["sheet_no_pattern"])
    out: list[tuple[Box, str, str]] = []
    for ins in flat.inserts:
        try:
            vals = [strip_text_codes(str(a.dxf.text or "")).strip() for a in ins.attribs]
        except Exception:                    # noqa: BLE001
            continue
        no = next((v for v in vals if pat.match(v)), "")
        if not no:
            continue
        rect = _frame_rect(doc, ins)
        if rect is None:
            continue
        title = next((v for v in vals if "图" in v and v != no and ":" not in v), "")
        out.append((rect, no, title))
    return out


def _sheet_of(box: Box, frames: list[tuple[Box, str, str]]) -> tuple[str, str]:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    for rect, no, title in frames:
        if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
            return no, title
    return "", ""


# ── 第 5～7 步：一个立面里逐段定尺寸 ─────────────────────────────────────
def _is_rail(z: Zone, params: dict) -> bool:
    return any(k in z.config for k in params["rail_keywords"])


def _zone_glass_iv(z: Zone) -> list[tuple[float, float]]:
    return _merge_intervals([(p[0], p[2]) for p in z.parts]) or [(z.box[0], z.box[2])]


def _band(z: Zone, box: Box) -> bool:
    """这块填充和玻璃区是不是在同一个高度带上（竖向重叠过半）。"""
    return _overlap(box[1], box[3], z.box[1], z.box[3]) >= 0.5 * min(z.h, box[3] - box[1])


def _width_chains(z: Zone, zones: list[Zone], chains: list[Chain], params: dict
                  ) -> tuple[list[Chain], list[Chain]]:
    """按规则排好先后的候选链 + 同一玻璃区里别的几排（写备注用）。"""
    x0, y0, x1, y1 = z.box
    covering = [c for c in chains if c.axis == "H" and _overlap(c.lo, c.hi, x0, x1) > 0]
    inside = [c for c in covering if y0 < c.pos < y1]
    mode = params["width_row_rail"] if _is_rail(z, params) else params["width_row_default"]
    if mode == "top":
        above = float(params["rail_above_max"])
        cand = []
        for c in covering:
            if not (y0 < c.pos <= y1 + above):
                continue
            if c.pos > y1 and any(o is not z and o.parent < 0 and _overlap(o.box[0], o.box[2], x0, x1) > 0
                                  and y1 <= o.box[1] < c.pos for o in zones):
                continue                    # 中间隔着别的玻璃区：那一排是人家的
            cand.append(c)
        # 「最上一排」= 贴着栏板顶的那一排：按离区顶的远近排，不按绝对高度。棋牌室栏板顶上方
        # 1120 处还有一排屋面的 2000，按绝对高度它会把 1100、900 那两段顶掉（实跑踩到）
        cand.sort(key=lambda c: abs(c.pos - y1))
    elif mode == "inside_top":
        cand = sorted(inside, key=lambda c: -c.pos)
    else:
        cand = sorted(inside, key=lambda c: c.pos)
    return cand, inside


def _describe_chain(c: Chain, z: Zone, a: float, b: float) -> str:
    rel = "区内" if z.box[1] < c.pos < z.box[3] else ("区外上方" if c.pos >= z.box[3] else "区外下方")
    vals = [s for s in c.segs if _overlap(s.a, s.b, a, b) > 0.5 * s.width]
    return f"{rel}一排：" + "、".join(_fmt(s.value) for s in vals) if vals else ""


def _fmt(v: float | None) -> str:
    """毫米数写成给人看的样子：整数不拖 `.0`，小数最多 3 位（写法是 `bll/numfmt.fmt_num` 那一份）。

    原先小数走 `f"{v:g}"`（2026-10-04 换掉）：6 位有效数字，`dim_decimals` 配成 2 时 12345.67 会被说成
    12345.7——和图上标注对不上的那一位正是人要核的那一位。截到 3 位而不是照原样写全：CAD 里量出来的数
    带着第十位小数上的浮点噪声（1599.9999999998），原先靠「离整数不到 1e-6 就写整数」挡掉，
    定点 3 位同样挡得住，毫米以下 3 位也够写下任何一个真标注。None 照旧印空串。"""
    if v is None:
        return ""
    return fmt_num(v, 3)


def _pos_word(x: float, box: Box) -> str:
    t = (x - box[0]) / max(box[2] - box[0], 1e-9)
    return "左段" if t < 1 / 3 else ("中段" if t < 2 / 3 else "右段")


def _round_measure(v: float, params: dict) -> float:
    """量出来的尺寸取整到 measure_round（缺省 5mm）：填充边界常差个一两毫米（5021 → 5020）。"""
    step = float(params["measure_round"]) or 1.0
    return float(round(v / step) * step)


def _takeoff_one(info: ElevationInfo, zones: list[Zone], facings: list[tuple[Box, str]],
                 chains: list[Chain], vlines: list[tuple[float, float, float]],
                 params: dict, out: ElevationRead) -> None:
    info.zones = len(zones)
    info.chains = len(chains)
    by_id = {z.zid: z for z in zones}
    # 同一种玻璃的填充叠在自己身上（曲面玻璃的圆角、补画的一小块）不是另一块玻璃
    subs = [z for z in zones if z.parent >= 0 and z.parent in by_id
            and _norm(by_id[z.parent].config) != _norm(z.config)]
    tops = [z for z in zones if z.parent < 0]
    rows: list[TakeoffRow] = []
    got_width: dict[int, list[tuple[float, float, float]]] = defaultdict(list)   # zid → (值, a, b)
    rows_of: dict[int, list[TakeoffRow]] = defaultdict(list)
    n_row = [0]
    col_min = float(params["column_note_min"])

    def _row(part: str, config: str, w: tuple, h: tuple, notes, x, y, at: tuple) -> None:
        """w / h 是 (值或 None, 图上标注 / 缺数据, 量得的参考值或 None, 怎么量的 / 几段相加的算式)。
        `at` = (布局名, x, y)：这一块玻璃在图上的中心（编号对照图画圈的位置）。"""
        n_row[0] += 1
        # 同一句备注只留一次：两排别的链写出同一句「上排为 2175」（西立面那行实见重复了两遍）
        notes = list(dict.fromkeys(notes))
        rows.append(TakeoffRow(f"E{info.idx}-{n_row[0]}", info.idx, info.sheet_no, info.name, part,
                               config, w[0], h[0], 1, w[1], h[1], list(notes), x, y,
                               w_ref=w[2], h_ref=h[2], w_ref_how=w[3] if w[0] is None else "",
                               h_ref_how=h[3] if h[0] is None else "", marks=[at]))

    def _mid(z: Zone) -> tuple:
        return (z.space, (z.box[0] + z.box[2]) / 2.0, (z.box[1] + z.box[3]) / 2.0)

    # 立面边上的竖向尺寸管整条横向带子（西立面最左边那条 5050 管到最右那块玻璃）；立面**中间**某个
    # 构件旁边的竖向尺寸只管它自己——南立面圆柱外包板那串 1201、1059 被 18 米外一扇门的亮子拿去当了高
    # （2026-09-30 实图看过）。所以中间那种只给离它 local_dim_reach 以内的玻璃用。
    glass_x0 = min((z.box[0] for z in tops), default=0.0)
    glass_x1 = max((z.box[2] for z in tops), default=0.0)
    reach = float(params["local_dim_reach"])

    def _v_chain_reaches(c: Chain, xlo: float, xhi: float) -> bool:
        if c.pos <= glass_x0 + reach or c.pos >= glass_x1 - reach:
            return True                     # 画在立面边上
        return xlo - reach <= c.pos <= xhi + reach

    def _dim_match(axis: str, lo: float, hi: float, size: float, iou_min: float,
                   tol: float | None, *, sums: bool = False, xlo: float = 0.0,
                   xhi: float = 0.0) -> tuple[float | None, str]:
        """(标注值或 None, 几段相加时的算式)。

        **只有一段标注直接对得上才算图上有数**（`sums=False`）。`sums=True` 时找的是「同一条链上
        首尾相接的几段加起来正好盖住它」——**那只当参考，不算有数**：2026-09-30 实图上看过，
        南立面那串 1201+1201+1059+1059 标的是圆柱外包板的分块，洽谈区那串 750+1270 是楼层标高的
        分段，都只是碰巧和玻璃一样高；当成玻璃高就是拿别的构件的分格造了一个数。"""
        best = None
        jt = float(params["join_tol"])
        for c in chains:
            if c.axis != axis:
                continue
            if axis == "V" and not _v_chain_reaches(c, xlo, xhi):
                continue
            segs = c.segs
            for i in range(len(segs)):
                total = 0.0
                top = min(len(segs), i + int(params["max_sum_parts"])) if sums else i + 1
                for j in range(i, top):
                    if j > i and abs(segs[j].a - segs[j - 1].b) > jt:
                        break
                    total += segs[j].value
                    if sums and j == i:
                        continue                  # 找相加的时候单段不算（单段那一路另外找过了）
                    r = _iou(segs[i].a, segs[j].b, lo, hi)
                    if r < iou_min or (tol is not None and abs(total - size) > tol):
                        continue
                    key = (r, -(j - i))
                    if best is None or key > best[0]:
                        expr = "+".join(_fmt(x.value) for x in segs[i:j + 1]) if j > i else ""
                        best = (key, total, expr)
        return (best[1], best[2]) if best is not None else (None, "")

    def _sum_ref(axis: str, lo: float, hi: float, size: float, iou_min: float,
                 tol: float | None, xlo: float = 0.0, xhi: float = 0.0) -> tuple[float | None, str]:
        v, expr = _dim_match(axis, lo, hi, size, iou_min, tol, sums=True, xlo=xlo, xhi=xhi)
        if v is None:
            return None, ""
        return v, (f"图上 {expr} 几段标注首尾相接、加起来正好盖住这块；"
                   "也可能是柱子、饰面或楼层的分格，不当尺寸用")

    def _height(z: Zone) -> tuple:
        """(高或 None, 图上标注 / 缺数据, 量得的参考值, 怎么量的)。

        **只有竖向标注才算有数**。没有标注就是缺数据——栏板按玻璃竖线量、别的按填充范围量，
        量得的数只当参考，不填进高那一格（2026-09-30 用户：Claude 那份「缺失了数据，但是依旧伪造数据
        标上去了」——东立面那 6 块写的 5870 是借了泳池那张图的标注，LM-02 那 35 块栏板的 2020 图上一条
        标注都没有）。"""
        v, _ = _dim_match("V", z.box[1], z.box[3], z.h, float(params["height_iou"]),
                          float(params["height_tol"]), xlo=z.box[0], xhi=z.box[2])
        if v is not None:
            return v, LABELED, None, ""
        sv, shows = _sum_ref("V", z.box[1], z.box[3], z.h, float(params["height_iou"]),
                             float(params["height_tol"]), z.box[0], z.box[2])
        if _is_rail(z, params):
            tol = float(params["touch_tol"])
            lens: dict[float, int] = defaultdict(int)
            xs: dict[float, set] = defaultdict(set)
            for x, lo, hi in vlines:
                if not (z.box[0] - tol <= x <= z.box[2] + tol):
                    continue
                # 玻璃竖线盖住整块填充、比填充长（被雨棚挡了下半截：东立面、泳池；被铝板挡了
                # 上半截：棋牌室）。**取出现最多的那个长度、至少 min_rail_lines 条**——门框、
                # 旁边那扇门的边也会跨过填充，但每种只有一两条（北立面那块实跑量出过 2980）
                if (lo <= z.box[1] + tol and hi >= z.box[3] - tol
                        and z.h + tol < hi - lo <= float(params["rail_line_max_ratio"]) * z.h):
                    lens[_round_measure(hi - lo, params)] += 1
                    xs[_round_measure(hi - lo, params)].add(round(x / 10))
            if lens:
                length, cnt = max(lens.items(), key=lambda kv: (kv[1], kv[0]))
                # 还得在区里铺开：门边那两三条线也跨过填充，但都挤在一两个位置上
                # （北立面柱间那块 3900 宽的栏板实跑量出过 2980）
                spread = len(xs[length])
                if cnt >= int(params["min_rail_lines"]) and spread >= max(3, int(z.w / 2000)):
                    return None, MISSING, length, (f"按玻璃竖线量，{cnt} 条都是这么长；"
                                                   f"栏板填充只画了露出来的 {_fmt(_round_measure(z.h, params))}")
        if sv is not None:
            return None, MISSING, sv, shows
        return None, MISSING, _round_measure(z.h, params), "按填充范围量"

    def _width_of(z: Zone) -> tuple:
        v, _ = _dim_match("H", z.box[0], z.box[2], z.w, float(params["sub_iou"]), None)
        if v is not None:
            return v, LABELED, None, ""
        sv, shows = _sum_ref("H", z.box[0], z.box[2], z.w, float(params["sub_iou"]), None)
        if sv is not None:
            return None, MISSING, sv, shows
        return None, MISSING, _round_measure(z.w, params), "按填充范围量"

    # ---- 每块区各自按规则挑段；同一段被几块区挑中时归玻璃最多的那块
    picked: dict[tuple[int, int], tuple[Zone, Chain, Segment, list[Chain]]] = {}
    unchained: list[Zone] = []
    cut_tol = float(params["cut_tol"])
    for z in tops:
        cand, inside = _width_chains(z, zones, chains, params)
        kids = [u for u in subs if u.parent == z.zid]
        # 分格线从区里的门中间穿过去 → 这一排不是这块区的分格（北立面柱间那两块：
        # 门上方那排 2000、2000 的分界落在门正中，Claude 那份同样把这两块放进了待确认）
        cand = [c for c in cand if not _cuts_through(c, z, kids, cut_tol)]
        band = [o for o in tops if _band(z, o.box)]
        # 一整排标注两头正好对着一块饰面的两边 → 这排标的是那块饰面（棋牌室栏板前面那块仿石铝板，
        # 上面那排 1750×3 从铝板左边标到右边）。**不按「这段压在饰面上」判**：LM-02 有几块
        # 11120×12788 的铝板整片铺在玻璃后面当底，那样判会把整张图的玻璃都判成饰面（实跑踩到）
        cand = [c for c in cand if not _marks_facing(c, z, facings, cut_tol)]
        covered: list[tuple[float, float]] = []
        got = 0
        for c in cand:
            for i, s in enumerate(c.segs):
                mine = _covered(s.a, s.b, _zone_glass_iv(z))
                if mine <= 0:
                    continue
                # 这一段归玻璃大头落在谁身上的那块区——不看整段宽度的一半：北立面 5501 那段
                # 有 3250 压在铝板上，玻璃只占 2250，按宽度算会把它整段丢掉
                all_glass = _covered(s.a, s.b, _merge_intervals(
                    [(q[0], q[2]) for o in band for q in o.parts]))
                # 优先那一排已经标过的地方，后面的排只能补空隙、不能压上去（棋牌室那行 3400：
                # 最低那排标到 1400 为止，上面一排的 3400 压着那 1400 又往外伸了 2000）
                if _covered(s.a, s.b, covered) > max(col_min, 0.1 * s.width):
                    continue
                # **先记「这块区被标到了」，再判这段归谁**：玻璃大头在隔壁区的那段，照样盖住了本区
                # 那一小截；不记的话「没标宽度的一截」会凭空冒出来（南立面实跑出过两条假的待确认）
                covered = _merge_intervals(covered + [(s.a, s.b)])
                if mine < 0.5 * all_glass:
                    continue
                key = (c.cid, i)
                glass = _covered(s.a, s.b, _zone_glass_iv(z))
                old = picked.get(key)
                if old is None or glass > _covered(s.a, s.b, _zone_glass_iv(old[0])):
                    others = [o for o in (cand if _is_rail(z, params) else inside) if o is not c]
                    picked[key] = (z, c, s, others)
                got += 1
        if not got:
            unchained.append(z)
            continue
        rest = _zone_glass_iv(z)
        left = sum(b - a for a, b in rest) - _covered_iv(rest, covered)
        if left > 4 * float(params["min_zone_side"]):
            mode = params["width_row_rail" if _is_rail(z, params) else "width_row_default"]
            out.pending.append(PendingZone(
                info.idx, info.sheet_no, info.name,
                f"{_pos_word((z.box[0] + z.box[2]) / 2, info.box)}玻璃区"
                f"（{_fmt(_round_measure(z.w, params))}×{_fmt(_round_measure(z.h, params))}）里没标宽度的一截",
                z.config, f"按{_ROW_ZH[mode]}取宽度，约 {_fmt(_round_measure(left, params))} 宽没有落在任何一段标注里",
                _round_measure(left, params), _round_measure(z.h, params), marks=[_mid(z)]))

    # ---- 挑中的每一段 → 一行（被嵌块占掉大半的那一段让给嵌块）
    for (_cid, _i), (z, c, s, others) in sorted(picked.items(), key=lambda kv: kv[1][2].a):
        in_seg = [u for u in subs if u.parent == z.zid
                  and _overlap(u.box[0], u.box[2], s.a, s.b) >= 0.5 * u.w]
        sub_w = _covered(s.a, s.b, _merge_intervals([(u.box[0], u.box[2]) for u in in_seg]))
        if in_seg and sub_w >= float(params["sub_cover"]) * s.width:
            continue
        band = [o for o in tops if _band(z, o.box)]
        glass_iv = _merge_intervals([(p[0], p[2]) for o in band for p in o.parts]
                                    + [(u.box[0], u.box[2]) for u in subs if u.parent == z.zid])
        glass = _covered(s.a, s.b, glass_iv)
        if glass < float(params["min_glass_ratio"]) * s.width:
            continue                        # 这一段是柱子 / 饰面，不是玻璃
        owner = max(band, key=lambda o: _covered(s.a, s.b, _zone_glass_iv(o)))
        h = _height(owner)
        notes: list[str] = []
        non_glass = max(0.0, s.width - glass)
        if non_glass >= col_min:
            mats = sorted({m for b, m in facings if _band(z, b) and _overlap(b[0], b[2], s.a, s.b) > 0})
            what = "、".join(mats) if mats else "非玻璃"
            notes.append(f"跨柱或饰面：含约 {_fmt(_round_measure(non_glass, params))} 宽{what}，"
                         f"实际玻璃约 {_fmt(_round_measure(glass, params))} 宽")
        spans = [o for o in band if _covered(s.a, s.b, _zone_glass_iv(o)) >= col_min]
        seam = _seam_inside(spans, s, float(params["seam_tol"]), float(params["cut_tol"]))
        if seam:
            out.pending.append(PendingZone(
                info.idx, info.sheet_no, info.name,
                f"{_pos_word(s.a, info.box)}一段 {_fmt(s.value)} 宽的分格",
                owner.config, f"这一段里有两块紧挨着的玻璃填充（{seam}），分界落在段中间，"
                              f"分不清这一格是哪一块、是不是一块玻璃", s.value, h,
                marks=[(owner.space, (s.a + s.b) / 2.0, (owner.box[1] + owner.box[3]) / 2.0)]))
            continue
        # 只有两块都占得不少才写「可能不止一块」：伸进旁边玻璃区三百来宽（北立面 4000 那段）
        # 那是分格线落在柱子另一边，不是两块玻璃；写了反而诱导 qwen 把整行挪走（实跑出过）
        big = [o for o in spans
               if _covered(s.a, s.b, _zone_glass_iv(o)) >= max(col_min, float(params["straddle_min_ratio"]) * s.width)]
        if len(big) >= 2:
            spans = big
            each = "、".join(
                f"{o.config} 约 {_fmt(_round_measure(_covered(s.a, s.b, _zone_glass_iv(o)), params))} 宽"
                for o in spans)
            notes.append(f"这一段横跨 {len(spans)} 块玻璃填充（{each}），可能不止一块玻璃")
        if in_seg:
            notes.append(f"这一格里另有嵌入的玻璃 {len(in_seg)} 块（另列，宽度未扣）")
        for o in others:
            inner = [x for x in o.segs if x.a >= s.a - 5 and x.b <= s.b + 5]
            if not inner or (len(inner) == 1 and abs(inner[0].value - s.value) < 1):
                continue
            if owner.box[1] < o.pos < owner.box[3]:
                rel = "上排" if o.pos > c.pos else "下排"
            else:
                rel = "区外上方一排" if o.pos >= owner.box[3] else "区外下方一排"
            notes.append(f"{rel}为 " + "+".join(_fmt(x.value) for x in inner))
        part = "栏板玻璃" if _is_rail(owner, params) else "主幕墙"
        _row(part, owner.config, (s.value, LABELED, None, ""), h, notes, s.a, c.pos,
             (owner.space, (s.a + s.b) / 2.0, (owner.box[1] + owner.box[3]) / 2.0))
        got_width[owner.zid].append((s.value, s.a, s.b))
        rows_of[owner.zid].append(rows[-1])

    # ---- 嵌入的小块（门扇、亮子）：每块一行
    for u in sorted(subs, key=lambda u: (u.box[0], u.box[1])):
        parent = by_id.get(u.parent)
        w = _width_of(u)
        h = _height(u)
        part = _sub_part(u, parent, subs, params)
        if part == "嵌入玻璃" and parent is not None and parent in unchained:
            out.pending.append(PendingZone(
                info.idx, info.sheet_no, info.name,
                f"{_pos_word((u.box[0] + u.box[2]) / 2, info.box)}嵌在 {parent.config} 里的一块"
                f"（填充区约 {_fmt(_round_measure(u.w, params))}×{_fmt(_round_measure(u.h, params))}）",
                u.config, "外圈玻璃区没有分块尺寸，这一块也没有", _round_measure(u.w, params),
                _round_measure(u.h, params), marks=[_mid(u)]))
            continue
        notes = []
        if part == "门扇玻璃":
            notes.append("按门洞整体尺寸，单扇尺寸待门窗深化")
        if parent is not None and parent in unchained:
            notes.append(f"所在玻璃区（{parent.config}）没有分块尺寸，已列入待确认")
        _row(part, u.config, w, h, notes, u.box[0], u.box[1], _mid(u))

    # ---- 没挑到标注的区
    tol = float(params["touch_tol"])
    iou_min = float(params["sub_iou"])
    for z in unchained:
        # 叠在一块已经计了宽度的玻璃上下、左右边对得上的（门扇上面的亮子）：跟着它取宽
        mate = None
        for o in tops:
            if o is z or o.zid not in got_width:
                continue
            if _iou(o.box[0], o.box[2], z.box[0], z.box[2]) < iou_min:
                continue
            if min(abs(o.box[3] - z.box[1]), abs(z.box[3] - o.box[1])) > tol:
                continue
            fit = [v for v in got_width[o.zid] if _iou(v[1], v[2], z.box[0], z.box[2]) >= iou_min]
            if fit:
                mate = (o, fit[0][0])
                break
        if mate is not None:
            o, w = mate
            h = _height(z)
            above = z.box[1] >= o.box[3] - tol
            door = above and _looks_door(o) and o.h >= float(params["door_min_h"])
            part = "门上亮子" if door else ("栏板玻璃" if _is_rail(z, params) else "主幕墙")
            if door:
                # 下面那块是门扇（东立面：门扇与亮子是独立的一列，不嵌在别的玻璃区里）
                for r0 in rows_of.get(o.zid, []):
                    if r0.part == "主幕墙":
                        r0.part = "门扇玻璃"
                        r0.notes.append("按门洞整体尺寸，单扇尺寸待门窗深化")
            notes = [f"宽度跟着{'下面' if above else '上面'}那块（{o.config}）的分格取"]
            _row(part, z.config, (w, LABELED, None, ""), h, notes, z.box[0], z.box[1], _mid(z))
            continue
        group = _stack(z, unchained, params)
        alone = not any(o is not z and o not in group and _gap(o.box, z.box) <= tol for o in tops)
        gb = group[0].box
        for g in group[1:]:
            gb = _union(gb, g.box)
        mw, mh = params["single_pane_max"][0], params["single_pane_max"][1]
        if alone and (gb[2] - gb[0]) <= mw and all(g.h <= mh for g in group):
            w = _width_of(z)
            h = _height(z)
            notes = ["没有分格标注" if w[0] is None else "宽度按与它两边对得上的那段标注取"]
            part = "栏板玻璃" if _is_rail(z, params) else "窗"
            _row(part, z.config, w, h, notes, z.box[0], z.box[1], _mid(z))
            continue
        alts = []
        for c in chains:
            if c.axis != "H" or _overlap(c.lo, c.hi, z.box[0], z.box[2]) <= 0:
                continue
            d = _describe_chain(c, z, z.box[0], z.box[2])
            if d:
                alts.append(d)
        reason = "玻璃区内没有分块尺寸" + (f"（图上别的几排：{'；'.join(alts[:3])}）" if alts else "")
        kids = [u for u in subs if u.parent == z.zid]
        if kids:
            reason += f"；里面嵌着的 {len(kids)} 块已计入明细"
        out.pending.append(PendingZone(
            info.idx, info.sheet_no, info.name,
            f"{_pos_word((z.box[0] + z.box[2]) / 2, info.box)}玻璃区"
            f"（填充区约 {_fmt(_round_measure(z.w, params))}×{_fmt(_round_measure(z.h, params))}）",
            z.config, reason, _round_measure(z.w, params), _round_measure(z.h, params), marks=[_mid(z)]))
    out.rows += rows


def _looks_door(z: Zone) -> bool:
    """门扇：竖长的一块（高大于宽）。只用来给「门上亮子」起缺省名，qwen 可以改。"""
    return z.h > z.w


def _seam_inside(spans: list[Zone], s: Segment, touch: float, tol: float) -> str:
    """一段里两块**紧挨着**的玻璃填充、分界落在段中间（离段两头都远于 tol）→ 说明这两块是谁。
    隔着柱子 / 饰面的两块不算（南立面圆柱两边各一块，那是「跨柱」，写备注就行）。"""
    for i, a in enumerate(spans):
        for b in spans[i + 1:]:
            for left, right in ((a, b), (b, a)):
                for pa in left.parts:
                    for pb in right.parts:
                        if abs(pa[2] - pb[0]) > touch:
                            continue
                        if _overlap(pa[1], pa[3], pb[1], pb[3]) <= 0:
                            continue
                        x = (pa[2] + pb[0]) / 2
                        if s.a + tol < x < s.b - tol:
                            if left.config == right.config:
                                return f"都是 {left.config}"
                            return f"{left.config}、{right.config}"
    return ""


def _marks_facing(c: Chain, z: Zone, facings: list[tuple[Box, str]], tol: float) -> bool:
    """这一排（落在这块区范围里的那几段）两头正好对着一块饰面的两边，而且那块饰面比区窄。"""
    segs = [s for s in c.segs if _overlap(s.a, s.b, z.box[0], z.box[2]) > 0]
    if not segs:
        return False
    lo, hi = min(s.a for s in segs), max(s.b for s in segs)
    for b, _m in facings:
        if b[2] - b[0] >= z.w - tol:
            continue
        if _overlap(b[1], b[3], z.box[1], z.box[3]) < 0.5 * z.h:
            continue
        if abs(b[0] - lo) <= tol and abs(b[2] - hi) <= tol:
            return True
    return False


def _run_side(bx: Box, pos: float) -> int:
    """尺寸线在这一团的上面（1）、下面（-1），还是穿过它（0）。"""
    return 1 if pos > bx[3] else (-1 if pos < bx[1] else 0)


def _run_clear(r: int, cl: dict[int, Box], pos: float) -> bool:
    """尺寸线和这一团之间没隔着别的团（在它正上方 / 正下方）。"""
    bx = cl[r]
    lo, hi = (bx[3], pos) if pos > bx[3] else (pos, bx[1])
    return not any(o != r and _overlap(cl[o][0], cl[o][2], bx[0], bx[2]) > 0
                   and _overlap(cl[o][1], cl[o][3], lo, hi) > 0 for o in cl)


def _merge_overlapping(zones: list[Zone]) -> list[Zone]:
    """同配置、互相叠着（交叠面积到小的那块的三成）的填充并进大的那块。不是包含关系——包含的
    （门在玻璃区里）另有「嵌入」那一路。"""
    zones = sorted(zones, key=lambda z: -z.w * z.h)
    kept: list[Zone] = []
    for z in zones:
        host = None
        for k in kept:
            if _norm(k.config) != _norm(z.config) or _inside(z.box, k.box, 1.0):
                continue
            inter = _overlap(z.box[0], z.box[2], k.box[0], k.box[2]) * _overlap(z.box[1], z.box[3], k.box[1], k.box[3])
            if inter >= 0.3 * z.w * z.h:
                host = k
                break
        if host is None:
            kept.append(z)
            continue
        host.box = _union(host.box, z.box)
        host.parts += z.parts
    for i, z in enumerate(kept):
        z.zid = i
    return kept


def _cuts_through(c: Chain, z: Zone, kids: list[Zone], tol: float) -> bool:
    """这一排的哪条分格线落在区里某块嵌入玻璃（门）的中间（离两边都远于 tol）。"""
    for s in c.segs:
        for x in (s.a, s.b):
            if not (z.box[0] < x < z.box[2]):
                continue
            for u in kids:
                if u.box[0] + tol < x < u.box[2] - tol:
                    return True
    return False


def _covered_iv(iv: list[tuple[float, float]], cov: list[tuple[float, float]]) -> float:
    return sum(_covered(a, b, cov) for a, b in iv)


def _stack(z: Zone, pool: list[Zone], params: dict) -> list[Zone]:
    """和 z 挨着的一串（都没有分块尺寸的）区——上下叠着的窗算一组。"""
    tol = float(params["touch_tol"])
    group = [z]
    changed = True
    while changed:
        changed = False
        for o in pool:
            if o in group:
                continue
            if any(_gap(o.box, g.box) <= tol for g in group):
                group.append(o)
                changed = True
    return group


def _sub_part(u: Zone, parent: Zone | None, subs: list[Zone], params: dict) -> str:
    """嵌入小块的缺省叫法：贴着区底的是门扇，叠在门扇上面的是门上亮子，别的叫嵌入玻璃。
    这是缺省，qwen 可以改名（`glass_takeoff`），数不变。"""
    if parent is None:
        return "嵌入玻璃"
    tol = float(params["touch_tol"]) * 2
    if abs(u.box[1] - parent.box[1]) <= tol and u.h > u.w and u.h >= float(params["door_min_h"]):
        return "门扇玻璃"
    below = [o for o in subs if o is not u and o.parent == u.parent
             and _overlap(o.box[0], o.box[2], u.box[0], u.box[2]) > 0.5 * u.w
             and abs(o.box[3] - u.box[1]) <= tol and abs(o.box[1] - parent.box[1]) <= tol]
    if below:
        return "门上亮子"
    return "嵌入玻璃"


def _merge_rows(rows: list[TakeoffRow]) -> list[TakeoffRow]:
    """配置、宽、高、备注都相同的并成一行计数量（Claude 工作流第 8 步）。"""
    merged: dict[tuple, TakeoffRow] = {}
    order: list[tuple] = []
    for r in sorted(rows, key=lambda r: (r.elev, r.part != "栏板玻璃", r.x)):
        key = (r.elev, r.part, r.config, r.w, r.h, r.w_ref, r.h_ref, r.w_ref_how, r.h_ref_how,
               tuple(r.notes))
        if key in merged:
            merged[key].qty += r.qty
            merged[key].marks += r.marks
        else:
            merged[key] = TakeoffRow(**{**r.__dict__, "notes": list(r.notes), "marks": list(r.marks)})
            order.append(key)
    out = [merged[k] for k in order]
    for i, r in enumerate(out, start=1):
        r.rid = f"R{i}"
    return out


def _summary(out: ElevationRead) -> str:
    if not out.ok:
        return out.note or "图上没读出玻璃。"
    parts = [f"{len(out.elevations)} 个立面", f"明细 {len(out.rows)} 行、共 {out.total_pieces} 块"]
    if out.missing_pieces:
        parts.append(f"其中 {out.missing_pieces} 块缺宽或高")
    parts.append(f"宽高齐全的约 {out.total_area:.2f}㎡")
    if out.pending:
        parts.append(f"待确认 {len(out.pending)} 处")
    return "，".join(parts) + "（模块从图上读出、未经核对）"
