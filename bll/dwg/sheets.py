"""把一张大图切成「小图」，并把图上的文字各归各家（2026-09-14）。

定位
----
用户原话：「CAD 文件中的文字信息可以提取吗？提取以后可以把文字信息整合成能看的格式，
并且对应大图纸里的每一张小图吗？」——这个模块回答后两问。

一张幕墙玻璃加工图是**一个 DXF 里摆着几十张 A4 图幅**（真实 `01-玻璃加工图_t3.dwg`
是 19 列 × 6 行共 59 张）。每张图幅是一个带属性的图框块（这家绘图室叫 `JGTK-A4`），
属性里有图号/图名/比例/日期/原材料。所以「每一张小图」在 DXF 里**有实体对应物**，
不是靠聚类猜出来的——这是这条链最值钱的事实。

三层归属，硬度递减（2026-09-14 在真实 01 图上逐条量过，3137 个文字锚点）
------------------------------------------------------------------------
- 甲档 944 条：图框块**自己的** ATTRIB。DXF 所有权，零几何，不可能错。
- 乙档 521 条：别的块的 ATTRIB，经宿主 INSERT 的插入点落框。所有权 + 一跳几何。
- 丙档 1311 条：TEXT / DIMENSION，只能靠坐标。
- 丁档 361 条：落在所有框外，**一条都不许就近塞给最近的框**（见下）。

**歧义 0 条**——没有任何一条文字同时落进两个图框。失败模式只有「落在框外」，
没有「分不清是哪个框」，所以这件事是可判定的，不是概率的。

五个实测踩出来的口径（顺序就是踩的顺序）
----------------------------------------
1. **右边界不能写成 `x0 + 宽 × 缩放`**。相邻两列图框是**严格共边**的（净间隙 0），
   而 `16353.007733 + 1485.0` 在 IEEE754 下算成 `17838.007733000004`——比下一列的
   `x0` 大了 3.6e-12。后果不是理论上的：**59 个图框里有 6 个，自己的插入点同时落进
   两个框**。判定一律走 `_contains()` 的「右/上边界收 _EPS」，别自己写区间。
2. **绝不做「就近归属」**。框外 361 条里，最近框与次近框的距离余量中位数只有 289.6
   图纸单位，余量不足 200 的有 73 条——就近会给出**高置信的错误答案**。框外分三类
   如实呈现（行级 / 可校验的图号标注 / 读不出属于谁），不合并进 `Sheet.texts`。
3. **OCS 不是 WCS**。这张图里 extrusion=(0,0,-1) 的有 TEXT 1 条、ATTRIB 6 条、
   INSERT 宿主 21 个，它们存的 x 是**反号**的。`!!!【 原型材断面` 层的 `XC23`
   raw x=-17679.28，纠正后 +17679.28，从「框外」变成落在 FKJG-101 里。
   本模块自己做这个纠正——`bll/dwg/dxf_reader._point()` 至今没做（那是别人的地盘）。
4. **技术要求按 ATTRIB 的出现顺序拼，不按 tag 上的数字排**。真实图上 66/66 个说明块的
   tag 序号与正文条号是**错位**的（tag `3、` 装的是正文「2、」）。按 tag 排就会重排正文。
5. **一张小图上压着两套说明时，两套都留着，绝不挑一套**。真实图上有 7 张 A4 的两个
   说明块**插入点完全相同、同层同色都可见**，而内容互相矛盾（一套写 12超白+16Ar、
   另一套写 6超白+12Ar）。打印出来是两行字叠印的糊团，图上没有依据判断哪套作数——
   这是要端给人看的核对发现，不是要在代码里裁决的分歧（铁律 1/3）。

做不到的（写在这里免得后人顺手取，铁律 3）
------------------------------------------
- **不出玻璃尺寸**。参数化加工图的 59 个玻璃轮廓全是同一个 783.17×441.80 占位矩形，
  宽高标注的文字就是字面「宽度（W）」「高度（H）」；料单的 63 个去重宽高在全图命中 0。
  本模块只给 `dim_count`（标注条数），**一个尺寸数值都不给**。
- **配置（product_config）同样不可信**：同一张小图上最多能读出三个互不相同的配置。
  给的是 `note_blocks` 原文，不是结论。
- **天正 proxy 读不出**：真实编号图里 262 个 `TCH_*` proxy 实体，`virtual_entities()`
  返回 0 条，有一整个图层就叫「玻璃配置」且上面零个 TEXT。**读不出要说出来**
  （`unreadable`），别让人以为清单是全的——同 data_root 那条「全程没有一句话说过
  这不是云库」的教训。
- **整图没有块的图纸产出恒为 0**：手上 6 份真实第三方图纸里有 2 份 `INSERT=0`，
  业务数据全在裸文字里。这种要当场说人话，不许静默返回一张空表。

「小图」有两种形态，判据不同，产出的把握也不同
----------------------------------------------
- **图框块**（加工图）：一个带图号/比例属性的块 = 一张 A4 图幅。真实 01 图 59 张，
  **歧义 0**。这一路是干净的。
- **视口**（编号图）：图纸空间布局上开的一个个取景窗 = 一张立面图。真实 02 图
  12 个真视口（外加一个 id=1 的伪视口，覆盖整张纸，必须滤掉）。
  **这一路天生有歧义，不许假装没有**：194 片玻璃里 159 片只落 1 个视口、
  **22 片同时落进 2 个以上**、13 片一个都不碰。成因不是判不准——是**视口之间本来就有
  3 对真重叠**，同一片玻璃确实被画了两遍，几何上没有唯一答案。所以跨界的那 22 片
  **在每个视口下都列一遍并标明**，落空的 13 片单列，绝不就近塞。
- 认不出图框时**不要拿「图名标签」凑数**：02 图 Model 里有 13 个带「图名/比例」的块
  （「2轴~14轴立面图」，比例是空的），那是**视图标题**不是图框，没有图幅边界，
  当成图框会凭空多出 13 张假小图。所以图框判据要求「图号类 tag + 比例类 tag」同时在。

样本量：**6 份真实第三方图纸 / 5 家客户**，其中「按图框切分」在 3 份上成立
（59 框 / 43 框 / 4 框）。所以产出恒 `needs_review`，**不落库、不进报价与导出**。

零 Qt、不读库、不写文件（铁律 9）。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor, dropped_tch, dwg_params, flip, tag_core, tag_key, tags_of, xy
from bll.dwg.pdf_scale import is_scale_pair

log = logging.getLogger(__name__)

#: 共边容差。图框严格共边，右/上边界各收这么多，见文件头口径 1。
_EPS = 1e-6

_DEFAULTS: dict = {
    # 并联判据：任一命中即认作图框（单独用任何一条都会漏，见文件头）
    "frame_number_tags": ["图号", "图纸编号", "图别", "编号"],
    "frame_scale_tags": ["比例", "比 例"],
    "frame_block_hints": ["图框", "TK", "A0", "A1", "A2", "A3", "A4"],
    # 说明块：属性里全是序号 tag 的那种
    "note_block_hints": ["说明", "细则", "技术要求"],
    "max_frames": 500,
    # 视口面积占整张纸这么大就当成「伪视口」（那是图纸本身那个窗口，不是一张小图）
    "pseudo_viewport_cover": 0.9,
    # 画出来的图框里，图签上这几个字是别的格子的名字，不是「图号」右边那一格的值（2026-11-28 外协奥特那份：
    # 图号那一格空着，右边最近的是「设 计」，原先被当成了图号）
    "title_block_captions": ["设计", "制图", "绘图", "校对", "审核", "审定", "批准", "专业", "负责人", "项目负责人",
                             "签名", "签字", "会签", "制表", "版次"],
}

#: tag 原文 → 我们的字段名。翻不出的原样留在 raw_attribs，**不瞎配**。
_FIELD_SYNONYMS: dict[str, tuple[str, ...]] = {
    "图号": ("图号", "图纸编号", "图别"),
    "图名": ("图名", "图纸名称", "名称"),
    "比例": ("比例", "比 例"),
    "日期": ("日期", "制图日期"),
    "原材料": ("原材料", "材料"),
    # 「工程名」2026-11-28 补：高铁沿线那份图框的图签就叫这个
    "项目": ("项目名称", "工程名称", "工程编号", "项目", "工程名"),
    # 2026-09-21 补：济钢那份的图框块（`82A4图框`）图签里有「数量」「版本号」两格
    "数量": ("数量", "SL"),
    "版本": ("版本号", "版本"),
}

#: 全部已知的 tag 名，`_semantic_fields` 的「图名兜底」用来排除已经认得的那些
_KNOWN_TAGS = frozenset(tag_key(t) for names in _FIELD_SYNONYMS.values() for t in names)

#: 比例写法。全角冒号真实存在（另一家绘图室 43/43 写的是「1：2」），先归一再解析。
_SCALE_RE = re.compile(r"^\s*(\d{1,4})\s*[:：/]\s*(\d{1,5})\s*$")


def _parse_scale(text: str) -> str:
    """整段文字是不是一个制图比例。是就归一成 `N:M`，不是返回空串。

    **判据与 `bll/dwg/pdf_scale.is_scale_pair` 共用一份**（2026-09-15 发 0.6.7 前审出）：
    光「两个数中间有个冒号或斜杠」不够——图签里的时间与年月也是这个形状。实测这条正则
    原先认 `10:30`、`2026/09`、`01/5`、`2:3`；前三个显然不是比例，`2:3` 也不是制图比例
    （真实制图比例是 1:N 或 N:1，本仓实测那 59 个图框 59/59 都是 1:5）。
    认错的后果分两处：`_is_frame_block` 把不是图框的块当成一张小图（凭空多出假小图，
    同 CLAUDE.md 里「图名标签不是图框」防的那件事），`_frame_fields` 在清单上印一个错比例。
    收紧只会让它更容易判成「认不出」，而认不出是安全的（那一格写空，不写一个错数）。
    """
    m = _SCALE_RE.match(str(text or "").replace("：", ":"))
    if not m or not is_scale_pair(m.group(1), m.group(2)):
        return ""
    return f"{int(m.group(1))}:{int(m.group(2))}"


@dataclass
class SheetText:
    """图上的一条文字，外加它是怎么归到这张小图的。"""

    text: str = ""
    layer: str = ""
    x: float | None = None
    y: float | None = None
    height: float = 0.0         # 字高（图纸单位）；同一行的判据要用它（2026-09-22）
    kind: str = "TEXT"          # TEXT / MTEXT / ATTRIB / DIMENSION
    tag: str = ""               # ATTRIB 的 tag，原样不翻译
    owner: str = ""             # 宿主块名
    tier: str = "coord"         # own(甲) / host(乙) / coord(丙)
    why_out: str = ""           # 只有归不了属时才填：为什么


@dataclass
class Sheet:
    """一张小图。"""

    idx: int = 0
    space: str = "Model"
    kind: str = "frame"         # frame(图框块) / viewport(图纸空间视口)
    block_name: str = ""
    rect: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    raw_attribs: dict[str, str] = field(default_factory=dict)
    fields: dict[str, str] = field(default_factory=dict)
    texts: list[SheetText] = field(default_factory=list)
    note_blocks: list[str] = field(default_factory=list)
    dim_count: int = 0
    conflicts: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        """连接键。**必须是二元组**：真实图上 59 个图框只去重出 46 个图号，
        撞号 13 次（副框图沿用了玻璃编号），`(图号, 图名)` 才是 59/59 唯一。"""
        return (self.fields.get("图号", ""), self.fields.get("图名", ""))

    @property
    def title(self) -> str:
        no, name = self.key
        return (f"{no} {name}".strip()
                or (self.block_name if self.kind == "viewport" else "")
                or f"第 {self.idx} 张")


@dataclass
class SheetIndex:
    """一份图纸切出来的全部小图 + 归不了属的东西 + 没读到的东西。"""

    path: str = ""
    spaces: list[str] = field(default_factory=list)
    sheets: list[Sheet] = field(default_factory=list)
    unassigned: list[SheetText] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)     # 读出来了、但把握不足的地方（如几何图框）
    note: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.sheets)


def load_params(overrides: dict | None = None) -> dict:
    """限值/词表现读现用（铁律 4）。读法只此一份：`geom.dwg_params`（2026-10-04 第五波 W21，
    与 pieces / pdf_* 原先各一份）；配置坏了用默认，不让功能瘫掉。"""
    return dwg_params("sheet_index", _DEFAULTS, overrides)


# ── 坐标 ──────────────────────────────────────────────────────────────────
# OCS 纠正 / 锚点这几把小工具 2026-09-21 起收进 `bll/dwg/geom.py`，与 `pieces.py` 共用一份判据
# （文件头口径 3 的实现就在那边）。这里留别名，本模块内部与老用例照旧叫 `_xy` / `_anchor`。
_flip = flip
_xy = xy
_anchor = anchor


def _contains(rect: tuple[float, float, float, float], x: float, y: float) -> bool:
    """点在不在这个矩形里。**右/上边界收 `_EPS`**——图框严格共边，见文件头口径 1。"""
    x0, y0, x1, y1 = rect
    return (x0 - _EPS) <= x < (x1 - _EPS) and (y0 - _EPS) <= y < (y1 - _EPS)


# ── 认图框 ────────────────────────────────────────────────────────────────
#: 块引用的属性 → {tag: 文字}：与 pieces 同一份（`geom.tags_of`，2026-10-04 第五波 W21 起）
_tags_of = tags_of


def is_frame(insert, params: dict) -> bool:
    """这个块引用是不是一张小图的图框。**并联判据**——单用任何一条都会漏。

    2026-09-14 在 6 份真实图纸上量的：结构判据（属性里同时有图号类和比例类 tag）
    与块名判据（块名带 A0~A4/图框）**各自漏 4 条，且漏的不是同一批**：
    前者漏「tag 名被写成了样例值」的，后者漏「块名是匿名 `A$C...`」的。
    两条失效模式互相独立，并联起来在 110 个真实图框上 110/110。
    """
    return frame_tags(list(_tags_of(insert)), str(insert.dxf.name or ""), params)


def frame_tags(raw_tags, block_name: str, params: dict) -> bool:
    """`is_frame` 的判据本身：只看属性名与块名（普查那一路手上只有这两样，`bll/dwg/census`，2026-11-28）。"""
    # tag 按 `tag_key` 比（去空白、去末尾冒号）：「图号:」也是图号类（2026-11-28 高铁沿线那份 10 张图框）；
    # 带前缀的（「ZN图框-图号」，外协奥特那份）去掉前缀也比一次（`tag_core`）
    raw_tags = list(raw_tags or [])
    tags = ({tag_key(t) for t in raw_tags} | {tag_core(t) for t in raw_tags}) - {""}
    if not tags:
        return False
    has_no = any(tag_key(t) in tags for t in params["frame_number_tags"])
    has_scale = any(tag_key(t) in tags for t in params["frame_scale_tags"]) or any(
        _parse_scale(t) for t in tags)
    if has_no and has_scale:
        return True
    name = str(block_name or "").upper()
    return has_no and any(h.upper() in name for h in params["frame_block_hints"])


def _is_note_block(insert, params: dict) -> bool:
    """说明块：块名带「说明/细则/技术要求」，或者属性 tag 全是「n、」这种序号。"""
    name = str(insert.dxf.name or "")
    if any(h in name for h in params["note_block_hints"]):
        return True
    tags = [t.strip() for t in _tags_of(insert)]
    return bool(tags) and all(re.match(r"^\d+\s*[、.．]$", t) for t in tags)


def _note_text(insert) -> str:
    """把一个说明块的几条属性拼回整段。

    **按 ATTRIB 的出现顺序，不按 tag 上的数字排**——真实图上 66/66 个说明块的
    tag 序号与正文条号是错位的（tag `3、` 装的是正文「2、」），按 tag 排会重排正文。
    """
    parts = [strip_text_codes(str(a.dxf.text or "")) for a in insert.attribs]
    joined = "".join(parts)
    return re.sub(r"[ \t　]+", " ", joined).strip()


def _frame_rect(doc, insert) -> tuple[float, float, float, float] | None:
    """图框在 WCS 里的矩形。**从块定义算，不硬编 A4**。

    正放才算得准，所以旋转非 0 一律 fail-closed（返回 None），由调用方如实报
    「这张图的图框不是正放的，读不了」——照旧算会给出一个看着像模像样的错框。
    """
    try:
        if abs(float(insert.dxf.rotation or 0.0)) > 1e-9 or _flip(insert):
            return None
    except Exception:                        # noqa: BLE001
        return None
    block = doc.blocks.get(str(insert.dxf.name or ""))
    if block is None:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for e in block:
        t = e.dxftype()
        if t == "LWPOLYLINE":
            for q in e.get_points():
                xs.append(float(q[0]))
                ys.append(float(q[1]))
        elif t == "POLYLINE" and e.is_2d_polyline:
            # 老式二维多段线（R13 起的图里 LibreDWG 照原样写 POLYLINE，ODA 改写成 LWPOLYLINE）：图框外圈常是它。
            # 只算这一条漏掉时图框只剩里面几条 LINE 围的图签那一截高，整张小图的说明块全落在框外（2026-12-04 实测）
            for v in e.vertices:
                xs.append(float(v.dxf.location.x))
                ys.append(float(v.dxf.location.y))
        elif t == "LINE":
            xs += [float(e.dxf.start.x), float(e.dxf.end.x)]
            ys += [float(e.dxf.start.y), float(e.dxf.end.y)]
    if not xs:
        return None
    try:
        base = block.block.dxf.base_point
        bx, by = float(base[0]), float(base[1])
    except Exception:                        # noqa: BLE001 - 没有基点按原点算
        bx = by = 0.0
    sx = float(insert.dxf.xscale or 1.0)
    sy = float(insert.dxf.yscale or 1.0)
    ox, oy = float(insert.dxf.insert.x), float(insert.dxf.insert.y)
    px = sorted([ox + (min(xs) - bx) * sx, ox + (max(xs) - bx) * sx])
    py = sorted([oy + (min(ys) - by) * sy, oy + (max(ys) - by) * sy])
    return (px[0], py[0], px[1], py[1])


def _semantic_fields(raw: dict[str, str]) -> dict[str, str]:
    """tag 原文 → 字段。**翻不出的不写这一格**（原样留在 raw_attribs 里给人看）。"""
    out: dict[str, str] = {}
    # 按 `tag_key` 认 tag（「图号:」= 图号，2026-11-28）；同一个 key 有几条时取第一条有值的
    keyed: dict[str, str] = {}
    for tag, value in raw.items():
        k = tag_key(tag)
        if k and not keyed.get(k):
            keyed[k] = str(value or "")
    # 带前缀的 tag（「ZN图框-图号」）去掉前缀再认一次，原样认得上的优先（2026-11-28 外协奥特那份）
    for tag, value in raw.items():
        k = tag_core(tag)
        if k and not keyed.get(k):
            keyed[k] = str(value or "")
    for field_name, names in _FIELD_SYNONYMS.items():
        for tag in names:
            value = keyed.get(tag_key(tag), "").strip()
            # 未填的模板格里，值字面就等于 tag（实测另一家的「日期」值就是「日期」）
            if value and tag_key(value) != tag_key(tag):
                out[field_name] = value
                break
    scale = out.get("比例", "")
    if scale:
        # 解析不出就把这一格拿掉——比例错了玻璃就切错，宁可写「未提供」
        out["比例"] = _parse_scale(scale)
    if "图名" not in out:
        # 图名兜底（2026-09-21 济钢那份实见）：图签块里有个 tag 就叫「玻璃加工图」，值也是
        # 「玻璃加工图」——绘图室把图名做成了 tag 名本身。tag 与值相同、以「图」结尾、
        # 又不是我们认得的任何一个字段名，那它就是图名。只认这一种形状，别放宽。
        for tag, value in raw.items():
            t = str(tag).strip()
            if t and str(value).strip() == t and t.endswith("图") and tag_key(t) not in _KNOWN_TAGS:
                out["图名"] = t
                break
    return {k: v for k, v in out.items() if v}


# ── 主入口 ────────────────────────────────────────────────────────────────
def read_sheet_index(path: str | Path, *, doc=None, params: dict | None = None
                     ) -> SheetIndex:
    """把一份 DXF 切成小图并把文字归位。

    `doc` 传已经 `ezdxf.readfile` 好的 Drawing 可以省一次解析（真实 20MB 编号图
    光 readfile 就要 17 秒，界面上那条路必须复用）。

    **不抛异常**：认不出图框就返回 `sheets=[]` + 一句中文人话（铁律 6），
    调用方照着 `note` 说给用户听。
    """
    cfg = load_params(params)
    out = SheetIndex(path=str(path))
    if doc is None:
        try:
            import ezdxf

            doc = ezdxf.readfile(str(path))
        except Exception:                    # noqa: BLE001 - 坏文件说人话，不吐堆栈
            log.exception("读 DXF 失败：%s", path)
            out.note = "这个文件打不开，不是有效的 DXF 图纸。"
            return out

    # 逐个布局收图框。**必须遍历所有布局**：真实编号图的整份载荷在图纸空间里，
    # 只看 modelspace 会读出 0 张小图（`dxf_reader` 至今就卡在这儿）。
    spaces: list[tuple[str, object]] = []
    try:
        for layout in doc.layouts:
            name = str(layout.name)
            spaces.append((name, doc.modelspace() if name == "Model"
                           else doc.layouts.get(name)))
    except Exception:                        # noqa: BLE001
        spaces = [("Model", doc.modelspace())]
    out.spaces = [n for n, _ in spaces]

    sheets: list[Sheet] = []
    proxy = 0
    for space_name, space in spaces:
        frames: list[tuple[object, tuple[float, float, float, float]]] = []
        tilted = 0
        for ins in space.query("INSERT"):
            if not is_frame(ins, cfg):
                continue
            rect = _frame_rect(doc, ins)
            if rect is None:
                tilted += 1
                continue
            frames.append((ins, rect))
        if tilted:
            out.unreadable.append(
                f"{space_name}：有 {tilted} 个图框不是正放的（转过角度或镜像过），"
                "这些小图读不了——正放才算得准，不硬套。")
        if len(frames) > cfg["max_frames"]:
            out.unreadable.append(
                f"{space_name}：图框有 {len(frames)} 个，超过上限 {cfg['max_frames']}，"
                "这一页没读。")
            continue
        for ins, rect in frames:
            raw = _tags_of(ins)
            sheets.append(Sheet(
                idx=len(sheets) + 1, space=space_name, kind="frame",
                block_name=str(ins.dxf.name or ""), rect=rect,
                raw_attribs=raw, fields=_semantic_fields(raw),
                texts=[SheetText(text=v, tag=k, kind="ATTRIB", tier="own",
                                 owner=str(ins.dxf.name or ""), layer=str(ins.dxf.layer or ""))
                       for k, v in raw.items() if v]))
        # 这一页没有图框，但开着视口：那是编号图那种形态，一个视口 = 一张小图。
        # **只在没有图框时才退到这一路**——两种判据同时命中会把同一页数两遍。
        if not frames:
            before = len(sheets)
            sheets.extend(_viewport_sheets(space_name, space, cfg, start=len(sheets) + 1))
            if len(sheets) == before:
                # 块也没有、视口也没有：最后看有没有**画出来的**图框（2026-09-21）
                geo = _geometric_frames(space, cfg)
                if geo:
                    out.caveats.append(
                        f"{space_name}：这 {len(geo)} 张小图是按画出来的矩形加框内「图号」字样认的"
                        "（图框不是块），图签字段是从框内文字里对出来的，未在真实图纸上验过，"
                        "请核一下。")
                    for rect, raw in geo:
                        sheets.append(Sheet(
                            idx=len(sheets) + 1, space=space_name, kind="frame",
                            block_name="画出来的矩形图框", rect=rect,
                            raw_attribs=raw, fields=_semantic_fields(raw)))

    out.sheets = sheets
    if not sheets:
        out.note = _why_no_sheets(spaces)
        return out

    def owners_of(x: float, y: float) -> list[Sheet]:
        """落进哪几张小图。**返回列表不是单值**——视口之间真的会重叠（真实编号图
        12 个视口里有 3 对），同一个点确实同时属于两张小图，压成一个就是编数。"""
        return [s for s in sheets if _contains(s.rect, x, y)]

    for _space_name, space in spaces:
        for e in space:
            t = e.dxftype()
            if t.startswith("ACAD_PROXY") or t.startswith("TCH_"):
                proxy += 1
                continue
            if t in ("TEXT", "MTEXT"):
                _place_text(e, t, owners_of, out)
            elif t == "DIMENSION":
                _place_dim(e, owners_of, out)
            elif t == "INSERT":
                _place_insert(e, cfg, owners_of, out)

    _collect_conflicts(out)
    proxy += dropped_tch(doc)                   # LibreDWG 转的图里天正实体不输出，数在类表上（2026-10-22）
    out.note = _summary(out, proxy)
    if proxy:
        out.unreadable.append(
            f"这张图里有 {proxy} 个天正/代理实体（TCH_* 之类），它们的文字 ezdxf 读不出来——"
            "清单里没有它们，不是图上没有。")
    return out


def _place_text(e, kind: str, owners_of, out: SheetIndex) -> None:
    if kind == "MTEXT":
        try:
            raw = mtext_plain(e)             # MTEXT 的反斜杠族格式码只有它剥得掉
        except Exception:                    # noqa: BLE001 - 畸形 MTEXT 退回原文
            raw = str(getattr(e.dxf, "text", "") or "")
    else:
        raw = strip_text_codes(str(e.dxf.text or ""))
    text = raw.strip()
    if not text:
        return
    pt = _anchor(e)
    if pt is None:
        return
    try:
        height = float(getattr(e.dxf, "char_height" if kind == "MTEXT" else "height", 0) or 0)
    except (TypeError, ValueError):
        height = 0.0
    item = SheetText(text=text, layer=str(e.dxf.layer or ""), x=pt[0], y=pt[1],
                     height=height, kind=kind, tier="coord")
    _hand_out(owners_of(*pt), item, out, "落在所有小图之外")


def _place_dim(e, owners_of, out: SheetIndex) -> None:
    """标注只数条数，**不取数值**。

    为什么连覆盖文本都不往小图里塞：参数化加工图上宽高标注的文字就是字面
    「宽度（W）」「高度（H）」，而测量值量的是占位矩形。两个都不是这片玻璃的尺寸。
    """
    try:
        pt = _xy(e, e.dxf.defpoint)
    except Exception:                        # noqa: BLE001
        return
    for sheet in owners_of(*pt):
        sheet.dim_count += 1


def _place_insert(e, cfg: dict, owners_of, out: SheetIndex) -> None:
    attribs = list(e.attribs)
    if not attribs:
        return
    if is_frame(e, cfg):
        return                               # 图框自己的属性在建表时已经收过（甲档）
    try:
        pt = _xy(e, e.dxf.insert)
    except Exception:                        # noqa: BLE001
        return
    owners = owners_of(*pt)
    if _is_note_block(e, cfg):
        text = _note_text(e)
        if not text:
            return
        if not owners:
            out.unassigned.append(SheetText(
                text=text, kind="ATTRIB", owner=str(e.dxf.name or ""), x=pt[0], y=pt[1],
                tier="host", why_out="说明块落在所有小图之外"))
        for sheet in owners:
            sheet.note_blocks.append(text)
        return
    for a in attribs:
        value = strip_text_codes(str(a.dxf.text or "")).strip()
        if not value:
            continue
        item = SheetText(text=value, tag=str(a.dxf.tag or ""), kind="ATTRIB",
                         owner=str(e.dxf.name or ""), layer=str(e.dxf.layer or ""),
                         x=pt[0], y=pt[1], tier="host")
        _hand_out(owners, item, out, "所属的块落在所有小图之外")


def _hand_out(owners: list[Sheet], item: SheetText, out: SheetIndex, why: str) -> None:
    """把一条文字交给它落进的那几张小图。

    落进多张时**每张都给一份并标明**（图框那一路不会发生，视口那一路会）：
    压成一张等于替图做了它自己没做的决定。一张都没落进就单列，**不就近**。
    """
    if not owners:
        item.why_out = why
        out.unassigned.append(item)
        return
    if len(owners) > 1:
        where = "、".join(s.title for s in owners)
        item.why_out = f"这条文字同时落在 {len(owners)} 张小图上（{where}），每张都列了一份"
    for sheet in owners:
        sheet.texts.append(item)


def _viewport_sheets(space_name: str, space, cfg: dict, *, start: int) -> list[Sheet]:
    """图纸空间的视口 → 小图。

    两条实测口径：
    - **滤掉伪视口**。真实编号图有 13 个 VIEWPORT，其中 id=1 那个是「图纸本身」
      （257903×126626，覆盖整张纸），当成小图会让每一条文字都多落一张。
    - **名字只认落在视口里的图名标签**，认不到就叫「第 N 个视口」。真实图上
      12 个视口只有一部分取得到名字——**不许就近取名**：离得最近的标题
      («A轴~T轴立面图» 那几个）根本不在任何视口里。
    """
    vps = []
    for vp in space.query("VIEWPORT"):
        try:
            c = vp.dxf.center
            w, h = abs(float(vp.dxf.width)), abs(float(vp.dxf.height))
            vid = int(vp.dxf.id)
        except Exception:                    # noqa: BLE001 - 畸形视口跳过
            continue
        if w <= 0 or h <= 0:
            continue
        vps.append((vid, w * h, (c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2)))
    if not vps:
        return []
    widest = max(a for _i, a, _r in vps)

    def encloses_others(rect) -> bool:
        return all(rect[0] <= o[0] and rect[1] <= o[1] and rect[2] >= o[2] and rect[3] >= o[3]
                   for _i, _a, o in vps if o is not rect)

    # 伪视口 = id 是 1，或者「比别的都大**而且**把别的都套在里面」（那是图纸本身那个窗口）。
    # 2026-09-21 收紧：原先只看「面积到了最大那个的九成」，几个视口一样大时会**全部**当成伪视口、
    # 一张小图都不剩；ezdxf 新建的布局又没有那个 id=1 的主视口，合成用例当场踩到。
    keep = [v for v in vps
            if v[0] != 1 and not (len(vps) > 1 and v[1] >= widest * cfg["pseudo_viewport_cover"]
                                  and encloses_others(v[2]))]
    if not keep:
        return []

    # 图名标签：落在某个视口里的「图名」属性，才拿来当这张小图的名字
    labels: list[tuple[float, float, str]] = []
    for ins in space.query("INSERT"):
        tags = _tags_of(ins)
        name = str(tags.get("图名", "")).strip()
        if name:
            labels.append((float(ins.dxf.insert.x), float(ins.dxf.insert.y), name))

    sheets: list[Sheet] = []
    for n, (vid, _area, rect) in enumerate(sorted(keep), start=0):
        named = [t for x, y, t in labels if _contains(rect, x, y)]
        fields = {"图名": named[0]} if len(set(named)) == 1 and named else {}
        sheets.append(Sheet(idx=start + n, space=space_name, kind="viewport",
                            block_name=f"视口{vid}", rect=rect, fields=fields))
    return sheets


def _geometric_frames(space, cfg: dict
                      ) -> list[tuple[tuple[float, float, float, float], dict[str, str]]]:
    """块也没有、视口也没有时，按**画出来的正放矩形 + 框内「图号」字样**认图框（2026-09-21）。

    判据故意收得窄：矩形要闭合、正放，框里要有一条文字**就是**「图号 / 图纸编号 / 比例」
    这几个字（或以它加冒号开头）——光「一堆同样大的矩形」不够：本仓自己出的编号图就是
    150 个同样大的矩形、每个里面写着编号，按大小认会把每片玻璃都认成一张小图。
    双线图框（内框套在外框里）只留最外那一层。

    图签字段从框内文字里对：「图号：BLJG-01」整条带值的直接取；「图号」单独一条的，
    取**同一行右边最近**的那条文字当值（图签就是这么排的）。这一步带着「就近」，所以
    调用方要把这几张标成 caveat，别和块图框混为一谈。**至今没有一份真实图纸走到这一路**
    （手上 7 份：3 份块图框、1 份视口、3 份什么框都没有），合成样本验过，仅此而已。
    """
    from bll.dwg.geom import bbox, is_axis_rect, poly_points

    words = [_norm(w) for w in list(cfg["frame_number_tags"]) + list(cfg["frame_scale_tags"])]

    def is_label(text: str) -> bool:
        n = _norm(text)
        return any(n == w or n.startswith(w + ":") for w in words)

    texts: list[tuple[str, float, float, float]] = []
    for e in space.query("TEXT MTEXT"):
        if e.dxftype() == "MTEXT":
            try:
                raw = mtext_plain(e)
            except Exception:                # noqa: BLE001 - 畸形 MTEXT 退回原文
                raw = str(getattr(e.dxf, "text", "") or "")
            h = float(getattr(e.dxf, "char_height", 0) or 0)
        else:
            raw = strip_text_codes(str(e.dxf.text or ""))
            h = float(getattr(e.dxf, "height", 0) or 0)
        text = raw.strip()
        pt = _anchor(e)
        if text and pt is not None:
            texts.append((text, pt[0], pt[1], h))
    if not any(is_label(t[0]) for t in texts):
        return []

    rects: list[tuple[float, float, float, float]] = []
    for e in space.query("LWPOLYLINE POLYLINE"):
        pts = poly_points(e)
        if pts and is_axis_rect(pts):
            rects.append(bbox(pts))
    cands: list[tuple[tuple[float, float, float, float], list]] = []
    for r in rects:
        inside = [t for t in texts if _contains(r, t[1], t[2])]
        if any(is_label(t[0]) for t in inside):
            cands.append((r, inside))
    keep = []
    for r, inside in cands:
        nested = any(o != r and o[0] <= r[0] and o[1] <= r[1] and o[2] >= r[2] and o[3] >= r[3]
                     for o, _i in cands)
        if not nested:
            keep.append((r, inside))
    keep.sort(key=lambda k: (-round(k[0][3], 3), k[0][0]))      # 从上往下、从左往右
    return [(r, _fields_from_texts(inside, cfg["title_block_captions"])) for r, inside in keep]


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "").replace("：", ":"))


def _fields_from_texts(inside: list[tuple[str, float, float, float]], captions=()) -> dict[str, str]:
    """框内文字 → 图签 tag 原文表（喂 `_semantic_fields`）。

    「图号:BLJG-01」整条带值的直接取值；「图号」「图 号：」单独一条的（2026-11-28 井字峪那份：冒号后面没值、值在右边一格），
    取同一行右边最近的一条**不是标签**的文字当值；图签上别的格子的名字（`captions`：设计、校对…）也不是值。
    取不到就不写这一格（铁律 3）。
    """
    label_norms = {_norm(t) for names in _FIELD_SYNONYMS.values() for t in names}
    caps = {_norm(c).rstrip(":") for c in captions if _norm(c)}

    def is_any_label(text: str) -> bool:
        n = _norm(text)
        return n in label_norms or any(n.startswith(a + ":") for a in label_norms) or n.rstrip(":") in caps

    raw: dict[str, str] = {}
    for text, x, y, h in inside:
        n = _norm(text)
        for names in _FIELD_SYNONYMS.values():
            for w in names:
                wn = _norm(w)
                if n.startswith(wn + ":") and len(n) > len(wn) + 1:
                    raw.setdefault(w, text.replace("：", ":").split(":", 1)[1].strip())
                elif n in (wn, wn + ":"):
                    right = [(tx - x, tt) for tt, tx, ty, th in inside
                             if tx > x and abs(ty - y) <= max(h, th, 1e-9) * 0.8
                             and not is_any_label(tt)]
                    if right:
                        raw.setdefault(w, min(right)[1].strip())
    return raw


def _collect_conflicts(out: SheetIndex) -> None:
    """把「图上自己说不清」的地方收成人话。**只呈现，不裁决**（铁律 1/3）。"""
    for s in out.sheets:
        uniq = list(dict.fromkeys(s.note_blocks))
        if len(uniq) > 1:
            s.conflicts.append(
                f"这张图上压着 {len(uniq)} 套互不相同的技术要求，字叠在同一个位置，"
                "图上没有依据判断哪套作数，请人工确认。")
    seen: dict[tuple[str, str], int] = {}
    for s in out.sheets:
        if s.key == ("", ""):
            continue
        seen[s.key] = seen.get(s.key, 0) + 1
    dupes = [f"{k[0]} {k[1]}".strip() for k, n in seen.items() if n > 1]
    if dupes:
        out.conflicts.append(
            "这几张小图的「图号 + 图名」完全重复，连接时会撞在一起："
            + "、".join(dupes[:8]) + ("…" if len(dupes) > 8 else ""))
    for s in out.sheets:
        out.conflicts.extend(f"{s.title}：{c}" for c in s.conflicts)


def _why_no_sheets(spaces) -> str:
    """一张小图都没认出来时，说清是哪一种情况——绝不静默返回空表。"""
    inserts = attribs = 0
    for _name, space in spaces:
        for e in space.query("INSERT"):
            inserts += 1
            attribs += len(e.attribs)
    if inserts == 0:
        return ("这张图里一个块都没有——图框、图签、编号框全是散画的线和字，"
                "没有可依据的结构，切不出「每一张小图」。图上的文字仍可整份导出。")
    if attribs == 0:
        return (f"这张图里有 {inserts} 个块，但一个带属性的都没有——"
                "图号/图名/比例这些字是画上去的文字不是属性，认不出图框。")
    return (f"这张图里有 {inserts} 个块、{attribs} 条属性，但没有一个像图框"
            "（属性里既要有图号类、又要有比例类，或者块名带 A0~A4/图框）。"
            "如果这张图确实分小图，请把它的图框块名告诉我们，加进 config/dwg.yaml。")


def _summary(out: SheetIndex, proxy: int) -> str:
    """一句实话：切出了什么、有多少没归上、有多少没读到。

    **「跑完没问题」和「根本没跑」必须分得出来**——所以每一档即使是 0 也要能说清，
    别让一张空表看着像一张干净的表（同核对页总结那条）。
    """
    n = len(out.sheets)
    got = sum(len(s.texts) for s in out.sheets)
    by_kind = {}
    for s in out.sheets:
        by_kind[s.kind] = by_kind.get(s.kind, 0) + 1
    how = "、".join(f"{v} 张按{'图框' if k == 'frame' else '视口'}切"
                    for k, v in by_kind.items())
    parts = [f"切出 {n} 张小图（{how}；布局：{'、'.join(out.spaces)}），归位文字 {got} 条。"]
    if out.unassigned:
        parts.append(f"另有 {len(out.unassigned)} 条文字一张小图都没落进，"
                     "单列在「没归到小图的文字」里——不替它们挑最近的那张。")
    shared = sum(1 for s in out.sheets for t in s.texts if "同时落在" in t.why_out)
    if shared:
        parts.append(f"有 {shared} 条文字同时落在两张以上的小图里（小图之间本来就有重叠），"
                     "每张下面都列了一份并标了出处。")
    if out.conflicts:
        parts.append(f"发现 {len(out.conflicts)} 处图上自己说不清的地方，已逐条列出。")
    # 「尺寸只给条数」那句 2026-09-21 起不在这里说：玻璃尺寸由 `pieces.py` 从块 / 轮廓里读，
    # 读得出读不出各有各的说法，由 `drawing_sheets` 按实际结果写进清单的说明页。
    return "".join(parts)
