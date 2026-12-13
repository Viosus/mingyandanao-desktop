"""手画图转绘 CAD 的参数契约（pydantic）：一张玻璃加工图用哪些参数说得清（2026-12-02）。

怎么来的
--------
手画草图由视觉模型读成这一份（`bll/dwg/sketch_read`），人在确认窗里对着原图改（`bll/dwg/redraw_review`），
绘制引擎照它与公司的绘图标准画 DXF（`bll/dwg/draw`）。不放草图、从空白填起的也是这一份。

口径
----
- **每个数带来历**（`Num.src`）：`sketch` 图上写的 / `typed` 人填的 / `standard` 本厂标准里的 / `derived` 程序算的 /
  `cad` 程序从客户的 CAD 图上直接读的（图上的精确坐标与标注，`bll/dwg/public_cad`，2026-12-12）。
  `v=None` 就是「未提供」，引擎绝不拿 0 或猜的数顶上（铁律 3）。`review=True` = 待核：图上读来的数一律待核，
  人改过或勾过才清掉。`ref` 指向 `Seen.id`——模型只许引用它自己逐个抄下来的数，结构里写不出字面数。
- **定位保持人写的基准**（`Ref`）：孔、开口的位置写成「离哪条边多少」，不换算成坐标——图上标出来的就是人写的那个数。
- **图型只有四种**：矩形 `rect`、异形 `polygon`、弯钢 `bent`（展开图 + 剖面弧示意）、圆弧直加弯 `arc_straight`；
  开孔、开口、圆角、门夹、彩釉、A/B 片、大小片都是往上加的特征。
- 边与角怎么叫：矩形的四条边 `B` 下 `R` 右 `T` 上 `L` 左，四个角 `BL` `BR` `TR` `TL`；
  异形按逆时针（从最左下那个顶点起）`V1…Vn`，边 `Ei` 是 `Vi → Vi+1`，角就写 `Vi`。
  异形里 `Ref.to` 也可以写 `L/R/T/B`，量的是到外接框那条边的水平 / 竖直距离。

不 import ui、不读库。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

#: 来历 → 给人看的说法
SRC_ZH = {"": "", "sketch": "图上写的", "typed": "人填的", "standard": "本厂标准", "derived": "程序算的",
          "cad": "CAD 图上的"}
KIND_ZH = {"rect": "矩形", "polygon": "异形", "bent": "弯钢", "arc_straight": "圆弧（直加弯）"}


class Num(BaseModel):
    """一个数。`v=None` = 未提供。"""

    v: float | None = None
    src: str = ""
    review: bool = False
    ref: str = ""          # 抄录表里的编号（Seen.id）
    other: str = ""        # 另一遍读作（两遍不一样时）

    @property
    def given(self) -> bool:
        return self.v is not None


class Txt(BaseModel):
    """一句字。"""

    v: str = ""
    src: str = ""
    review: bool = False
    ref: str = ""


class Seen(BaseModel):
    """图上抄到的一个数或一句字（模型逐个抄的；结构只许引用它的 id）。"""

    id: str = ""
    text: str = ""
    kind: str = "number"                 # number / text
    box: list[float] = Field(default_factory=list)   # 在原图上的位置框 [x0, y0, x1, y1]，0～1 的比例；没有就空
    unsure: bool = False                 # 模型自己说拿不准
    used: bool = False


class Unread(BaseModel):
    """客户 CAD 上这一片里没读进来的一样东西（2026-12-13）：一串连着的线、一个大圆、一块填充、一个块。

    用户：「没读进来的线用户要知道是哪一条」——确认窗里一行（`no` 与左边原图上描红的编号是同一个），
    恒待核，人勾过才出图；绘图引擎不看它。"""

    no: int = 0
    text: str = ""
    review: bool = True


class Ref(BaseModel):
    """一条定位：离 `to` 多少。`to` 是边（`B/R/T/L`、`E3`）或另一个孔（`hole:h1`，这时要写 `dir`）。"""

    to: str = ""
    dist: Num = Field(default_factory=Num)
    dir: str = ""                        # 对孔定位时：left / right / up / down


class Hole(BaseModel):
    id: str = ""
    shape: str = "round"                 # round 圆孔 / rect 方孔 / countersunk 喇叭孔沉头
    dia: Num = Field(default_factory=Num)       # 孔径（沉头孔是通孔那一截的直径）
    dia_big: Num = Field(default_factory=Num)   # 沉头孔大口的直径
    dia_b: Num = Field(default_factory=Num)     # B 片的孔径（A/B 片孔径不一样时）
    w: Num = Field(default_factory=Num)         # 方孔 宽
    h: Num = Field(default_factory=Num)         # 方孔 高
    at: list[Ref] = Field(default_factory=list)  # 两条不平行的基准
    panes: str = ""                      # 空 = 每一片都有；"A" / "B" = 只这一片有


class Cutout(BaseModel):
    """开口。`on` 是一条边（边上的开口）或一个角（角上的开口）。"""

    id: str = ""
    on: str = ""
    shape: str = "rect"                  # rect 方口 / arc 弧形口（弦长 w、深 d）/ vertex 异形上一个阴角就是缺口（on = Vk）
    start: Ref | None = None             # 边上的开口：靠近 `start.to` 那一端的口边离那一端多少
    w: Num = Field(default_factory=Num)  # 沿边的宽（角上的开口：沿水平边 / 沿出边的那一截）
    d: Num = Field(default_factory=Num)  # 深（角上的开口：沿竖直边 / 沿入边的那一截）
    inner_r: Num = Field(default_factory=Num)   # 阴角的圆角半径（水切圆角）
    draw_as: str = ""                    # 空 = 照标准；finished 成品外形 / waterjet 切割外形加水切线
    panes: str = ""


class Corner(BaseModel):
    """外角的圆角或切角。"""

    at: str = ""
    kind: str = "fillet"                 # fillet 圆角 / chamfer 切角
    r: Num = Field(default_factory=Num)
    a: Num = Field(default_factory=Num)  # 切角：沿水平边（入边）切多少
    b: Num = Field(default_factory=Num)  # 切角：沿竖直边（出边）切多少
    panes: str = ""


class Hardware(BaseModel):
    """五金开口（门夹、地锁、蝴蝶夹、卡槽…）：用标准里的哪个预设、开在哪。尺寸在标准里，`over` 是这一张图自己改的。"""

    id: str = ""
    preset: str = ""
    on: str = ""                         # 角（门夹、地锁）或边（蝴蝶夹、卡槽）
    along: str = ""                      # 角上的：沿哪条边开——h 水平那条 / v 竖直那条（空 = h）
    start: Ref | None = None             # 边上的：靠近 `start.to` 那一端的口边离那一端多少
    over: dict[str, Num] = Field(default_factory=dict)
    panes: str = ""


class Frit(BaseModel):
    """彩釉带：四边各留多宽的彩釉（没写的那一边不彩釉到边 = 0）。"""

    left: Num = Field(default_factory=Num)
    right: Num = Field(default_factory=Num)
    top: Num = Field(default_factory=Num)
    bottom: Num = Field(default_factory=Num)
    panes: str = ""


class Vertex(BaseModel):
    """异形的一个顶点：离外接框左 / 右边多少、离下 / 上边多少。"""

    x: Ref = Field(default_factory=Ref)
    y: Ref = Field(default_factory=Ref)


class EdgeArc(BaseModel):
    """异形的一条边是弧：第几条边、半径、往外鼓还是往里凹。"""

    edge: int = 0
    radius: Num = Field(default_factory=Num)
    bulge: str = "out"                   # out 往外鼓 / in 往里凹
    arc_len: Num = Field(default_factory=Num)   # 图上另写了弧长的，只拿来核对


class Outline(BaseModel):
    """外形。`rect`：宽高；`points`：外接框宽高 + 逆时针的顶点；`quad`：四条边长（下、右、上、左）+ 对角线。"""

    kind: str = "rect"
    width: Num = Field(default_factory=Num)
    height: Num = Field(default_factory=Num)
    points: list[Vertex] = Field(default_factory=list)
    sides: list[Num] = Field(default_factory=list)
    diag: Num = Field(default_factory=Num)      # 左下 → 右上
    diag2: Num = Field(default_factory=Num)     # 右下 → 左上（多给的那一条只拿来核对）
    arcs: list[EdgeArc] = Field(default_factory=list)


class Pair(BaseModel):
    """两片：`ab` = A / B 两片左右并排各画一张；`big_small` = 大小片（一张立面 + 下面的剖面示意）。"""

    kind: str = "ab"
    label_a: Txt = Field(default_factory=Txt)   # 片内标签（空 = 照标准）
    label_b: Txt = Field(default_factory=Txt)
    # 大小片：小片在哪几条边比大片缩进多少
    step_left: Num = Field(default_factory=Num)
    step_right: Num = Field(default_factory=Num)
    step_top: Num = Field(default_factory=Num)
    step_bottom: Num = Field(default_factory=Num)


class Lite(BaseModel):
    """剖面 / 分面示意里的一片：在室内还是室外那一侧、规格那一行字。"""

    side: str = ""                       # inner / outer
    text: Txt = Field(default_factory=Txt)


class Bend(BaseModel):
    """弯钢 / 圆弧：半径、弧长、弦长、拱高、角度给任意两样，其余程序算；多给的拿来核对。"""

    radius: Num = Field(default_factory=Num)
    arc_len: Num = Field(default_factory=Num)
    chord: Num = Field(default_factory=Num)
    rise: Num = Field(default_factory=Num)
    angle: Num = Field(default_factory=Num)
    straight_a: Num = Field(default_factory=Num)   # 圆弧直加弯：两头的直段
    straight_b: Num = Field(default_factory=Num)
    thickness: Num = Field(default_factory=Num)    # 圆弧直加弯的剖面要画厚度
    convex: str = "outer"                # 鼓出去的那一面是 outer 室外 / inner 室内


class Views(BaseModel):
    """另出哪几张视图（None = 照标准与特征自己定）。"""

    finished: bool | None = None         # 成品图
    details: bool | None = None          # 五金的放大图
    section: bool | None = None          # 剖面 / 分面示意


class SketchSpec(BaseModel):
    schema_version: int = 1
    kind: str = "rect"
    outline: Outline = Field(default_factory=Outline)
    holes: list[Hole] = Field(default_factory=list)
    cutouts: list[Cutout] = Field(default_factory=list)
    corners: list[Corner] = Field(default_factory=list)
    hardware: list[Hardware] = Field(default_factory=list)
    frit: Frit | None = None
    pair: Pair | None = None
    bend: Bend | None = None
    lites: list[Lite] = Field(default_factory=list)   # 分面示意里的几片：从室内那一片排到室外那一片
    cavity: bool = False                 # 片与片之间是中空层（分面示意里两头画间隔条）
    front: Txt = Field(default_factory=Txt)       # 朝向说明那一句（几行的用「/」隔开）
    mark: str = ""                       # 「标」写在哪个角（BL / BR / TL / TR）；空 = 这一张不写
    views: Views = Field(default_factory=Views)
    seen: list[Seen] = Field(default_factory=list)
    unread: list[Unread] = Field(default_factory=list)   # 客户 CAD 上这一片里没读进来的东西（引擎不看，确认窗要人勾）
