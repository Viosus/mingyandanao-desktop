"""逐片加工费与计费尺寸加量（2026-12-02，照锦绣前程 2025 试行《产品报价说明》第 22–31 页）。

用户 2026-12-02 拍板把价格表上写着、程序原先一样都没算的「冷加工与加工中心」「其他费用」补进报价：

| charge | 怎么算 | 表上的口径 |
|---|---|---|
| `hole` / `hole_polished` | 每个孔按孔径档 × 单片 / 中空孔 × 片数 | 孔径 ≤20 / 20–50 / 50–100，超出常规另议 |
| `clamp` | 每个门夹按种类 × 片数 | 常规门夹、地锁 10；双孔门夹、合页夹 20 |
| `corner` | 每个倒圆角按半径档 × 精磨 / 抛光 × 片数 | ≤10 / 10–50 / 50–100 |
| `bevel_edge` / `angle_edge` | 元/延米 × 每片延米（不足 1 延米按 1）× 片数，按长边档 | 异形八字边 / 角度切边精磨 |
| `fly_black` | 元/公分/延米 × 宽几公分 × 每片延米 × 片数 | 除膜 2、不除膜 1 |
| `frame` | 元/延米 × 每片粘副框延米 × 片数，按长边档 | 6 米内 30、6–9 米 50、9 米以上 100 |
| `film` | 元/㎡ × 计费面积，按单面 / 双面 × 长边档 | 覆膜 |
| `shape_allowance` | 计费尺寸加量（不是钱）：长边 / 短边各加几 mm | 圆形直径 +60、平行四边形与直梯长边 +50、异形与三角形长宽 +50 |
| `bend_arc`（整单） | 每个不同的弯弧半径收一次 | 调弧费 500 元/个 |
| `film_splice` | 每一层胶片 × 片数（`sheets` 1 单层 / 2 双层，元/片） | 2026-12-04 用户：一条边超过 2400mm（本厂参数能改）胶片要拼接 |

胶片拼接（2026-12-04 用户：「胶片拼接需要加钱，拼接也要分两层和单层，目前是只要有一条边过了 2400mm 就需要拼接了，这个数字需要能变动」）。
拍板：按片收、**每一层胶片各收一份**；单层 / 双层 = 这一层胶片叠了几张 0.38——0.38 收单层价、0.76 收双层价、1.14 及以上由人填
（那一项单价空着、`edit="sales"`）；SGP 算一张（单层）。

格子与成本模型的价表放在同一本里（`config/cost_model.yaml` 导进云库「成本模型（自动算价）」那本），读法同 `cost.find_cell`。
**这几项是卖给客户的价，不是成本**：节点看法 customer（成本模型那几层才是 internal）。

三条口径，铁律 3：
- **只在原件说了才收**：条目上没有这一项（孔数、门夹数、写着「八字边」…）就不出节点；
- **说了却缺数**（孔径、几延米、单双面、除不除膜）这一项算不出、写清缺什么，这一行小计跟着不给——个数、延米、宽度这类输入
  人在计算明细上填了就算；孔径、单双面、除不除膜要在原件 / 规格里写上（树上没有那一格）；没写门夹种类的按常规收、标「程序推」；
- **价表里这一类一格都没有**（这家厂还没把这一项导进价表）不拦整行，在整单的说明里说一句没算（`notes`）。

纯标准库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .cost import SPLICE_OVER_DEFAULT, _in_band, find_cell, has_charge, pvb_layers, threshold
from .layers import parse_layers
from .model import QuoteItem, Source
from .num import D, text
from .tree import Builder

#: 加工名（条目 `processes` 里的写法）→ 收费那一类与给人看的名字
PROCESS_HOLE = "打孔"
PROCESS_CLAMP = "开夹"
PROCESS_CORNER = "倒圆角"
PROCESS_BEVEL = "八字边"
PROCESS_ANGLE = "角度切边"
PROCESS_FLY = "飞边涂黑"
PROCESS_FRAME = "粘副框"
PROCESS_FILM = "覆膜"
#: 拼接按几张收：1 单层价、2 双层价；再多由人填
SPLICE_SHEETS = {1: "单层", 2: "双层"}

#: 形状 → 加量规则那一格的叫法（`shape_allowance` 格子的 `shape`）。别的不是矩形的形一律按「异形」
SHAPE_ALIAS = {"圆形": "圆形", "平行四边形": "平行四边形", "菱形": "平行四边形", "直梯": "直梯", "直角梯形": "直梯",
               "三角形": "三角形"}
#: 不加量的形（矩形本身、斜放的矩形、圆角矩形：圆角另按倒圆角收）
SHAPE_PLAIN = ("", "矩形", "斜放的矩形", "圆角矩形", "扇环形")
#: 「不足 1 延米按 1 延米收」（2025 价格表第 27 页）
MIN_EDGE_M = Decimal(1)


@dataclass
class FeeOut:
    keys: list[str] = field(default_factory=list)     # 挂进这一行附加费的节点
    notes: list[str] = field(default_factory=list)    # 价表里还没有这一类、没算的那几句


def _src(cell: dict, label: str) -> Source:
    return Source("cost_cell", f"price_rules#{cell.get('rule_id')}", f"价格表「{label}」")


def _band_cell(cells: list[dict], charge: str, value: float, lo: str, hi: str, **exact) -> dict | None:
    """按一个数落档（开下限、闭上限，同 `cost._in_band`），再按精确键挑。"""
    hits = []
    for c in cells:
        if c.get("charge") != charge:
            continue
        if not _in_band(value, c.get(lo), c.get(hi)):
            continue
        if any(v is not None and c.get(k) is not None and str(c.get(k)) != str(v) for k, v in exact.items()):
            continue
        hits.append(c)
    return hits[0] if hits else None


def _said(item: QuoteItem, process: str) -> bool:
    return process in (item.processes or [])


def _status(item: QuoteItem, field: str, default: str = "原件") -> str:
    return str(item.status.get(field) or default)


def _input(b: Builder, item: QuoteItem, k: str, field: str, name: str, value, unit: str, src: Source,
           missing: str, places: int | None = None, default_status: str = "原件"):
    return b.input(f"{k}:{field}", name, value, unit, status=_status(item, field, default_status) if value is not None
                   else "缺", source=src, missing=missing, places=places)


def _missing(b: Builder, key: str, name: str, why: str, src: Source) -> str:
    """一项要收、却定不了：一个算不出的节点（这一行小计跟着不给）。"""
    return b.param(key, name, None, "元", source=src, vis="customer", missing=why).key


def build_fees(b: Builder, k: str, item: QuoteItem, cells: list[dict] | None, *, qty_key: str, area_key: str,
               length_m: float | None, src: Source, cost_params: dict | None = None) -> FeeOut:
    """这一行的逐片加工费节点。没有价表格子就什么都不做。"""
    out = FeeOut()
    if not cells:
        return out
    parsed = parse_layers(item.config)
    insulated = bool(parsed.spacers)

    def need(charge_names: tuple[str, ...], word: str) -> bool:
        if any(has_charge(cells, c) for c in charge_names):
            return True
        out.notes.append(f"成本模型价表里还没有「{word}」这一项，{item.label(0) if item.glass_no else '这一行'}的{word}没算")
        return False

    # ---- 打孔 ----
    if item.holes or _said(item, PROCESS_HOLE):
        charge = "hole_polished" if item.hole_polished else "hole"
        word = "打孔（含内抛光）" if item.hole_polished else "打孔"
        if need((charge,), word):
            out.keys.append(_holes(b, k, item, cells, charge, word, insulated, qty_key, src))

    # ---- 开夹 ----
    if item.clamps or _said(item, PROCESS_CLAMP):
        if need(("clamp",), "开夹"):
            out.keys.append(_clamps(b, k, item, cells, qty_key, src))

    # ---- 倒圆角 ----
    if item.corners or _said(item, PROCESS_CORNER):
        if need(("corner",), "倒圆角"):
            out.keys.append(_corners(b, k, item, cells, qty_key, src))

    # ---- 异形边精磨（八字边 / 角度切边）----
    kind = item.edge_kind or (PROCESS_BEVEL if _said(item, PROCESS_BEVEL) else
                              PROCESS_ANGLE if _said(item, PROCESS_ANGLE) else "")
    if kind:
        charge = "angle_edge" if kind == PROCESS_ANGLE else "bevel_edge"
        word = f"异形{kind}精磨"
        if need((charge,), word):
            out.keys.append(_per_meter(b, k, item, cells, charge, word, "edge", item.edge_m, length_m, qty_key, src,
                                       min_m=MIN_EDGE_M))

    # ---- 飞边涂黑 ----
    if item.fly_cm is not None or item.fly_m is not None or _said(item, PROCESS_FLY):
        if need(("fly_black",), "飞边涂黑"):
            out.keys.append(_fly(b, k, item, cells, qty_key, src))

    # ---- 粘副框 ----
    if item.frame_m is not None or _said(item, PROCESS_FRAME):
        if need(("frame",), "粘副框"):
            out.keys.append(_per_meter(b, k, item, cells, "frame", "粘副框", "frame", item.frame_m, length_m, qty_key,
                                       src))

    # ---- 覆膜 ----
    if item.film_sides or _said(item, PROCESS_FILM):
        if need(("film",), "覆膜"):
            out.keys.append(_film(b, k, item, cells, area_key, length_m, src))

    # ---- 胶片拼接（2026-12-04）----
    over = threshold(cost_params, "film_splice_over_mm", SPLICE_OVER_DEFAULT)
    if parsed.films and over is not None and length_m is not None and D(length_m) * 1000 > over:
        if need(("film_splice",), "胶片拼接"):
            for i, f in enumerate(parsed.films, 1):
                out.keys.append(_splice(b, k, i, f, cells, over, qty_key, src))
    return out


def _splice(b: Builder, k: str, i: int, film, cells, over, qty_key: str, src: Source) -> str:
    """一层胶片的拼接费：张数 × 片数（见文件头）。"""
    key = f"{k}:fee:splice{i}"
    ft = D(film.thickness_mm)
    what = f"胶片 {i} 拼接（{text(ft)}{film.kind}）"
    if film.kind == "SGP":
        sheets = 1
    else:
        sheets = pvb_layers(film.thickness_mm)
        if sheets is None:
            return _missing(b, key, f"{what}费", f"{text(ft)}mm PVB 不是 0.38mm 的整数倍，拼接按单层还是双层定不了", src)
    if sheets in SPLICE_SHEETS:
        cell = find_cell(cells, "film_splice", sheets=sheets)
        word = SPLICE_SHEETS[sheets]
        if cell is None:
            return _missing(b, key, f"{what}费", f"价格表里没有胶片{word}拼接的价（film_splice）", src)
        price = b.param(f"cell:{cell.get('rule_id')}", f"胶片{word}拼接", cell.get("amount"), "元/片",
                        source=_src(cell, f"胶片{word}拼接"), vis="customer", edit="admin")
    else:
        price = b.param(f"{key}:price", f"胶片 {i} 拼接 单价", None, "元/片", source=src, vis="customer",
                        edit="sales", layer="quote",
                        missing=f"{text(ft)}mm 胶片叠了 {sheets} 张，拼接费由人填")
    node = b.calc(key, what, [qty_key, price.key], op="mul", unit="元", places=2, source=price.source)
    node.note = f"一条边超过 {text(over)}mm，胶片要拼接"
    return node.key


def _holes(b: Builder, k: str, item: QuoteItem, cells, charge: str, word: str, insulated: bool, qty_key: str,
           src: Source) -> str:
    key = f"{k}:fee:hole"
    where = "中空" if insulated else "单片"
    holes = item.holes
    if not holes:
        return _missing(b, key, f"{word}费", f"写了{word}，没写每片几个孔", src)
    dias = [d for d in (item.hole_dias or []) if d is not None]
    if not dias:
        return _missing(b, key, f"{word}费", f"{word}按孔径收（≤20 / 20–50 / 50–100mm 价不一样），没写孔径", src)
    if len(dias) == holes:
        counts: dict = {}
        for d in dias:
            counts[d] = counts.get(d, 0) + 1
    elif len(set(dias)) == 1:
        counts = {dias[0]: holes}
    else:
        return _missing(b, key, f"{word}费", f"每片 {holes} 个孔、写着 {len(set(dias))} 种孔径，分不清各几个", src)
    parts: list[str] = []
    for i, (dia, n) in enumerate(sorted(counts.items()), 1):
        cell = _band_cell(cells, charge, float(dia), "dia_min_mm", "dia_max_mm", where=where)
        if cell is None:
            return _missing(b, key, f"{word}费", f"孔径 {text(D(dia))}mm 的{where}孔价格表写另议", src)
        price = b.param(f"cell:{cell.get('rule_id')}", f"{where}孔 {_band_label(cell, 'dia')}", cell.get("amount"),
                        "元/个", source=_src(cell, f"{word} {where}孔"), vis="customer", edit="admin")
        cnt = b.input(f"{k}:holes_d{i}", f"孔径 {text(D(dia))}mm 每片个数", n, "个",
                      status=_status(item, "holes", "图纸"), source=src)
        parts.append(b.calc(f"{key}:{i}", f"{word}（孔径 {text(D(dia))}mm）", [cnt.key, qty_key, price.key],
                            op="mul", unit="元", places=2, source=price.source).key)
    return b.calc(key, f"{word}费", parts, op="sum", unit="元", places=2, source=src).key


def _band_label(cell: dict, what: str) -> str:
    lo, hi = cell.get(f"{what}_min_mm"), cell.get(f"{what}_max_mm")
    if lo is None and hi is not None:
        return f"≤{text(D(hi))}mm"
    if lo is not None and hi is not None:
        return f"{text(D(lo))}–{text(D(hi))}mm"
    if lo is not None:
        return f">{text(D(lo))}mm"
    return ""


def _clamps(b: Builder, k: str, item: QuoteItem, cells, qty_key: str, src: Source) -> str:
    key = f"{k}:fee:clamp"
    if not item.clamps:
        return _missing(b, key, "开夹费", "写了开夹，没写每片几个门夹", src)
    kind = item.clamp_kind or "常规"
    cell = find_cell(cells, "clamp", kind=kind)
    if cell is None:
        return _missing(b, key, "开夹费", f"价格表里没有「{kind}」门夹的价（clamp）", src)
    price = b.param(f"cell:{cell.get('rule_id')}", f"{kind}门夹", cell.get("amount"), "元/个",
                    source=_src(cell, f"开夹 {kind}"), vis="customer", edit="admin")
    cnt = b.input(f"{k}:clamps_fee", "每片门夹数", item.clamps, "个", status=_status(item, "clamps", "图纸"),
                  source=src)
    node = b.calc(key, f"开夹费（{kind}）", [cnt.key, qty_key, price.key], op="mul", unit="元", places=2,
                  source=price.source)
    if not item.clamp_kind:
        node.note = "没写门夹种类，按常规门夹收"
    return node.key


def _corners(b: Builder, k: str, item: QuoteItem, cells, qty_key: str, src: Source) -> str:
    key = f"{k}:fee:corner"
    if not item.corners:
        return _missing(b, key, "倒圆角费", "写了倒圆角，没写每片几个", src)
    if item.corner_r is None:
        return _missing(b, key, "倒圆角费", "倒圆角按半径收（≤10 / 10–50 / 50–100mm 价不一样），没写半径", src)
    cell = _band_cell(cells, "corner", float(item.corner_r), "r_min_mm", "r_max_mm",
                      polished=1 if item.corner_polished else 0)
    finish = "精磨抛光" if item.corner_polished else "精磨不抛光"
    if cell is None:
        return _missing(b, key, "倒圆角费", f"倒圆角 R{text(item.corner_r)} 价格表写另议", src)
    price = b.param(f"cell:{cell.get('rule_id')}", f"倒圆角 {_band_label(cell, 'r')} {finish}", cell.get("amount"),
                    "元/个", source=_src(cell, f"倒圆角 {finish}"), vis="customer", edit="admin")
    cnt = _input(b, item, k, "corners", "每片倒圆角数", item.corners, "个", src, "")
    return b.calc(key, f"倒圆角费（R{text(item.corner_r)}，{finish}）", [cnt.key, qty_key, price.key], op="mul",
                  unit="元", places=2, source=price.source).key


def _per_meter(b: Builder, k: str, item: QuoteItem, cells, charge: str, word: str, field: str, meters, length_m,
               qty_key: str, src: Source, *, min_m: Decimal | None = None) -> str:
    key = f"{k}:fee:{field}"
    m = _input(b, item, k, f"{field}_m", f"每片{word}延米", meters, "米", src, f"写了{word}，没写每片几延米", places=3)
    cell = find_cell(cells, charge, length_m=length_m)
    if cell is None:
        where = f"长边 {text(D(length_m))} 米这一档" if length_m is not None else "这一行（没有宽高定不了长边档）"
        return _missing(b, key, f"{word}费", f"价格表里没有{where}的{word}价（{charge}）", src)
    price = b.param(f"cell:{cell.get('rule_id')}", f"{word} 单价", cell.get("amount"), "元/延米",
                    source=_src(cell, word), vis="customer", edit="admin")
    if min_m is not None:
        mm = b.calc(f"{key}:billed_m", f"每片{word}计费延米", [m.key], op="custom",
                    fn=lambda v: max(v[0], min_m), formula=f"不足 {text(min_m)} 延米按 {text(min_m)} 延米", unit="米",
                    places=3)
        m_key = mm.key
    else:
        m_key = m.key
    return b.calc(key, f"{word}费", [m_key, qty_key, price.key], op="mul", unit="元", places=2,
                  source=price.source).key


def _fly(b: Builder, k: str, item: QuoteItem, cells, qty_key: str, src: Source) -> str:
    key = f"{k}:fee:fly"
    if item.fly_removed not in ("除膜", "不除膜"):
        return _missing(b, key, "飞边涂黑费", "飞边涂黑按除膜 / 不除膜两种价收，没写是哪一种", src)
    cell = find_cell(cells, "fly_black", removed=1 if item.fly_removed == "除膜" else 0)
    if cell is None:
        return _missing(b, key, "飞边涂黑费", f"价格表里没有飞边{item.fly_removed}涂黑的价（fly_black）", src)
    price = b.param(f"cell:{cell.get('rule_id')}", f"飞边{item.fly_removed}涂黑", cell.get("amount"), "元/公分/延米",
                    source=_src(cell, f"飞边{item.fly_removed}涂黑"), vis="customer", edit="admin")
    cm = _input(b, item, k, "fly_cm", "飞边宽", item.fly_cm, "公分", src, "写了飞边涂黑，没写宽几公分")
    m = _input(b, item, k, "fly_m", "每片飞边延米", item.fly_m, "米", src, "写了飞边涂黑，没写每片几延米", places=3)
    return b.calc(key, f"飞边{item.fly_removed}涂黑费", [cm.key, m.key, qty_key, price.key], op="mul", unit="元",
                  places=2, source=price.source).key


def _film(b: Builder, k: str, item: QuoteItem, cells, area_key: str, length_m, src: Source) -> str:
    key = f"{k}:fee:film"
    if item.film_sides not in (1, 2):
        return _missing(b, key, "覆膜费", "覆膜按单面 / 双面两种价收，没写是哪一种", src)
    side = "双面" if item.film_sides == 2 else "单面"
    cell = find_cell(cells, "film", sides=item.film_sides, length_m=length_m)
    if cell is None:
        where = f"长边 {text(D(length_m))} 米这一档" if length_m is not None else "这一行（没有宽高定不了长边档）"
        return _missing(b, key, "覆膜费", f"价格表里没有{where}{side}覆膜的价（film）", src)
    price = b.param(f"cell:{cell.get('rule_id')}", f"{side}覆膜", cell.get("amount"), "元/㎡",
                    source=_src(cell, f"覆膜 {side}"), vis="customer", edit="admin")
    return b.calc(key, f"{side}覆膜费", [area_key, price.key], op="mul", unit="元", places=2,
                  source=price.source).key


# ---------------------------------------------------------------- 计费尺寸加量

def shape_word(shape: str) -> str:
    """条目上写的形状 → 加量规则那一格的叫法；不加量的回空串。"""
    s = str(shape or "").strip()
    if s in SHAPE_PLAIN:
        return ""
    return SHAPE_ALIAS.get(s, "异形")


def allowance(cells: list[dict] | None, shape: str) -> dict | None:
    """这种形状的加量那一格（`shape_allowance`：`long_add_mm` 长边加、`short_add_mm` 短边加）。没有回 None。"""
    word = shape_word(shape)
    if not word or not cells:
        return None
    return find_cell(cells, "shape_allowance", shape=word)


# ---------------------------------------------------------------- 整单：调弧费

def bent(item: QuoteItem) -> bool:
    """这一行有没有弯钢的片。"""
    return any(p.bend for p in parse_layers(item.config).panes)
