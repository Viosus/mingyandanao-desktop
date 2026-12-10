"""计算明细的结构：一份报价就是一棵（准确说是一张有向无环图）节点。

三种节点（2026-10-21 用户「每一块钱是怎么来的都说清楚，并且可调」；界面照
`docs/明言大脑电脑版ui设计/报价界面.png` 那棵「计算明细」）：

- **calc** 计算节点：`op` + `args`（子节点的 key）。值由程序按 op 从子节点算出；`formula`
  是给人看的符号公式（「计费面积 × 单价」），由程序生成，**人写不了公式**（铁律 1）。
- **param** 参数叶子：一个数、它从哪来（`source`）、在哪一层（公司 / 客户 / 本单）、谁能改
  （`edit`）、本单改之前是多少（`default`）。只有它能被本单改（`overrides` 按 key 盖上去）。
- **input** 输入叶子：一片玻璃的宽高数量、孔数这类从原件 / 图纸 / 人填来的事实，带 `status`。

`vis`（看法等级）决定谁看得到：customer < sales < internal。裁剪在 `views.py` 一处。

算不出的节点 `value` 是 None、`missing` 写缺什么——绝不当 0（铁律 3）。

纯标准库，可序列化成 JSON（`to_dict` / `from_dict`），存进 `quote_versions.ledger_json`。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal

from .num import D

#: 看法等级，从低到高（低的看到的少）
VIS_ORDER = ("customer", "sales", "internal")

@dataclass
class Source:
    """一个数的出处。`kind` 给程序认，`label` 给人看。"""

    kind: str = ""        # price_item / price_rule / cost_cell / coefficient / company / drawing /
    #                       material_line / paste / manual / derived
    ref: str = ""         # price_items#12 这类机读引用
    label: str = ""       # 价目表「通用」第 12 行


@dataclass
class Node:
    key: str
    name: str
    kind: str = "calc"                 # calc / param / input
    op: str = ""                       # sum / mul / div / max / value
    args: list[str] = field(default_factory=list)   # 子节点 key；sum 里以「-」开头表示减
    value: Decimal | None = None
    unit: str = ""
    places: int | None = None          # 显示几位；quantize=True 时值本身也按这个位数五入
    quantize: bool = False
    formula: str = ""                  # 符号公式
    shown: str = ""                    # 代入数字之后的式子
    source: Source | None = None
    vis: str = "customer"
    edit: str = ""                     # 谁能改（参数叶子）：""=谁都不能在报价里改 / sales=销售及以上 / admin=只有管理员
    layer: str = ""                    # 节点所在的层（参数叶子才有）：company 公司 / customer 客户 / quote 本单
    default: Decimal | None = None     # 本单改之前的值（没改过时等于 value）
    floor: Decimal | None = None       # 底价（只有单价有）
    missing: str = ""                  # 算不出时写缺什么
    status: str = ""                   # 输入叶子：原件 / 图纸 / 程序推 / 人填 / 缺
    residual: Decimal | None = None    # 子项显示值相加与本节点显示值差的那几分（尾差）
    note: str = ""
    flags: list[str] = field(default_factory=list)  # below_floor / overridden / ambiguous …

    def display(self) -> Decimal | None:
        """显示出来的那个值（按 places 五入）。"""
        from .num import q
        if self.value is None or self.places is None:
            return self.value
        return q(self.value, self.places)


@dataclass
class Ledger:
    """一版报价的计算明细。"""

    nodes: dict[str, Node] = field(default_factory=dict)
    root: str = "total"
    items: list[str] = field(default_factory=list)      # 每一行（每种产品 / 每片）的小计节点 key，按原件顺序
    whole: list[str] = field(default_factory=list)      # 整单项节点 key
    policy: str = "exact"                               # 舍入口径：exact / area_first
    warnings: list[str] = field(default_factory=list)
    core_version: str = ""

    def node(self, key: str) -> Node:
        return self.nodes[key]

    @property
    def total(self) -> Decimal | None:
        n = self.nodes.get(self.root)
        return None if n is None else n.display()

    def missing_items(self) -> list[str]:
        return [k for k in self.items if self.nodes[k].value is None]

    def params(self) -> list[Node]:
        return [n for n in self.nodes.values() if n.kind == "param"]

    # ---------------------------------------------------------------- 序列化

    def to_dict(self) -> dict:
        def enc(v):
            if isinstance(v, Decimal):
                return str(v)
            return v
        nodes = {}
        for k, n in self.nodes.items():
            d = asdict(n)
            for f in ("value", "default", "floor", "residual"):
                d[f] = enc(d[f])
            nodes[k] = d
        return {"core_version": self.core_version, "root": self.root, "items": list(self.items),
                "whole": list(self.whole), "policy": self.policy, "warnings": list(self.warnings),
                "nodes": nodes}

    @classmethod
    def from_dict(cls, data: dict) -> "Ledger":
        out = cls(root=data.get("root") or "total", items=list(data.get("items") or []),
                  whole=list(data.get("whole") or []), policy=data.get("policy") or "exact",
                  warnings=list(data.get("warnings") or []), core_version=data.get("core_version") or "")
        for k, d in (data.get("nodes") or {}).items():
            src = d.get("source")
            node = Node(
                key=d.get("key") or k, name=d.get("name") or "", kind=d.get("kind") or "calc",
                op=d.get("op") or "", args=list(d.get("args") or []), value=D(d.get("value")),
                unit=d.get("unit") or "", places=d.get("places"), quantize=bool(d.get("quantize")),
                formula=d.get("formula") or "", shown=d.get("shown") or "",
                source=Source(**src) if isinstance(src, dict) else None,
                vis=d.get("vis") or "customer", edit=d.get("edit") or "", layer=d.get("layer") or "",
                default=D(d.get("default")), floor=D(d.get("floor")), missing=d.get("missing") or "",
                status=d.get("status") or "", residual=D(d.get("residual")), note=d.get("note") or "",
                flags=list(d.get("flags") or []))
            out.nodes[k] = node
        return out


@dataclass
class QuoteItem:
    """一行要报价的东西（一片 / 一种同尺寸的玻璃）。字段缺就是 None，不填 0。"""

    key: str
    glass_no: str = ""
    config: str = ""
    width_mm: Decimal | None = None
    height_mm: Decimal | None = None
    qty: int | None = None
    piece_area_m2: Decimal | None = None   # 原件写的单片面积（异形件常给这个）
    holes: int | None = None               # 每片孔数（图纸上程序数的 / 人填的）
    notches: int | None = None             # 每片缺口数
    clamps: int | None = None              # 每片门夹数
    perimeter_m: Decimal | None = None     # 每片周长（不给就按宽高算矩形）
    remark: str = ""
    source: Source | None = None           # 这一行从哪来
    status: dict = field(default_factory=dict)   # 字段 → 原件 / 图纸 / 程序推 / 人填
    material_line_id: int | None = None
    # ---- 逐片加工费要的几样（2026-12-02，2025 价格表第 22–31 页；`fees.py`）。没写就是空，不填 0 ----
    #: 原件里说了要做的加工（「打孔」「开夹」「倒圆角」「八字边」「角度切边」「飞边涂黑」「粘副框」「覆膜」）：
    #: 说了却没给数（几延米、多大孔）时这一项算不出、写清缺什么——不说就当没有
    processes: list = field(default_factory=list)
    hole_dias: list = field(default_factory=list)   # 每个孔多大（mm）；只写了一种孔径时一项
    hole_polished: bool = False            # 打孔含内抛光
    clamp_kind: str = ""                   # 常规 / 双孔 / 合页（地锁算常规）
    corners: int | None = None             # 每片倒圆角几个
    corner_r: Decimal | None = None        # 倒圆角半径（mm）
    corner_polished: bool = False          # 倒圆角要抛光
    edge_kind: str = ""                    # 八字边 / 角度切边
    edge_m: Decimal | None = None          # 每片异形边磨几延米
    fly_cm: Decimal | None = None          # 飞边涂黑宽几公分
    fly_m: Decimal | None = None           # 每片飞边涂黑几延米
    fly_removed: str = ""                  # 除膜 / 不除膜
    frame_m: Decimal | None = None         # 每片粘副框几延米
    film_sides: int | None = None          # 覆膜 1 单面 / 2 双面
    shape: str = ""                        # 形状（圆形 / 平行四边形 / 直梯 / 三角形 / 异形…），计费尺寸加量用
    bend_radius: Decimal | None = None     # 弯钢半径（mm），调弧费按不同半径的个数收
    total_area_m2: Decimal | None = None   # 原件只给了这一行的总面积、没给片数（Word 询价单常见）

    def label(self, index: int) -> str:
        return self.glass_no or f"第 {index} 行"

    _DEC_FIELDS = ("width_mm", "height_mm", "piece_area_m2", "perimeter_m", "corner_r", "edge_m", "fly_cm", "fly_m",
                   "frame_m", "bend_radius", "total_area_m2")
    _INT_FIELDS = ("qty", "holes", "notches", "clamps", "material_line_id", "corners", "film_sides")
    _STR_FIELDS = ("glass_no", "config", "remark", "clamp_kind", "edge_kind", "fly_removed", "shape")

    def to_dict(self) -> dict:
        d = asdict(self)
        for f in self._DEC_FIELDS:
            d[f] = None if d[f] is None else str(d[f])
        d["hole_dias"] = [str(x) for x in self.hole_dias]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "QuoteItem":
        out: dict = {"key": str(d.get("key") or "")}
        for k in cls._STR_FIELDS:
            out[k] = str(d.get(k) or "")
        for k in cls._INT_FIELDS:
            v = d.get(k)
            try:
                out[k] = None if v is None or v == "" else int(v)
            except (TypeError, ValueError):
                out[k] = None
        for f in cls._DEC_FIELDS:
            out[f] = D(d.get(f))
        out["processes"] = [str(x) for x in d.get("processes") or [] if str(x).strip()]
        out["hole_dias"] = [v for v in (D(x) for x in d.get("hole_dias") or []) if v is not None]
        out["hole_polished"] = bool(d.get("hole_polished"))
        out["corner_polished"] = bool(d.get("corner_polished"))
        src = d.get("source")
        out["source"] = Source(**src) if isinstance(src, dict) else None
        out["status"] = dict(d.get("status") or {})
        return cls(**out)


@dataclass
class Tables:
    """报价用到的公司数据：价目表、加价规则、成本模型价表与系数。"""

    book: dict | None = None               # {"id":…, "name":…}
    items: list[dict] = field(default_factory=list)       # price_items 行
    rules: list[dict] = field(default_factory=list)       # price_rules 行（不含成本模型格子）
    cost_cells: list[dict] | None = None   # 成本模型价表格子（带 charge、rule_id）
    cost_params: dict | None = None        # pricing.yaml 的 cost_model 段


@dataclass
class QuoteParams:
    """报价口径（本厂资料 / pricing.yaml 给的），外加本单填的整单项与让价。"""

    rounding: str = "exact"                 # exact = 照员工 Excel；area_first = 面积先舍再乘
    area_decimals: int = 2
    amount_decimals: int = 2
    area_step_m2: Decimal | None = None     # 计费面积按步长进位（0 / None = 不进位）
    min_area_m2: Decimal | None = None      # 起算面积（本厂资料；价目行自己写了 min_charge_m2 以行上为准）
    start_price: Decimal | None = None      # 整单起步价
    max_discount_percent: Decimal | None = None   # 销售在列表价上最多让几个百分点（底价 = 列表价 × (1 − 这个/100)）
    whole_items: list[dict] = field(default_factory=list)  # 本单整单项 [{key, name, amount}]
    discount: Decimal | None = None         # 本单让价（元）
    raw_supplier: str = ""                  # 老单的「原片厂家」（2026-12-02）；2026-12-04 起只当老数据的入口：原片那几类没选品牌时拿它当选的
    #: 这一单每一类材料选的品牌（2026-12-04 流动价格表，`brands.resolve`）：{类别键 cat: 品牌名}
    brands: dict = field(default_factory=dict)
    #: 某一条单换的品牌：{条目 key: {类别键: 品牌名}}
    item_brands: dict = field(default_factory=dict)
