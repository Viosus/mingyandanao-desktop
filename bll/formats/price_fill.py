"""原件给了价格就由程序算价（2026-10-12，程序规则）。

用户原话：「如果给到了价格信息，则自动计算价格」。同日拍板两条：面积按**实际面积**；原件写了合计、和逐行加出来的
对不上时**两个都不印、说清差多少**（那一半在调用方：`ai_form._totals` / `_keep_prices_if_they_add_up` 原有的口径）。

这是一条**程序规则**——不摆在任何规则列表里、改不了，由程序算、**不让模型算**：模型算钱不可靠，提示词照旧要它
「钱与面积照抄原文」（`ai_form._BASE_RULES` 第 5 条），落地前那道闸门（`form_check`）照旧清掉它自己算错的数。
程序只补原件**没写**的那几格，原件写着的面积、金额一个不动（铁律 1、3）。

- 面积：一行没写面积、宽 / 高 / 数量都在 → 宽 × 高 × 数量 ÷ 1,000,000，留 4 位（实际面积；09-18 那一单人工开出去的
  合同 6451 × 1782 × 2 写的就是 22.9914 ㎡）。**原件印的面积只是没取整面积取整后的样子**（委外单、报价单的 Excel
  显示两位：6809 × 2329 印成 15.86）、而金额要由程序算的：面积也改写成 4 位的实际面积（2026-10-19 比对组组6，
  员工合同写的是 15.858161 × 740 = 11735.04，照印出来的 15.86 乘是 11736.40）；原件自己写了金额的那一行两格都不动。
- 金额：一行给了单价、没写金额 → 面积 × 单价，留 2 位。**宽 / 高 / 数量都在时乘的是没取整的面积**
  （宽 × 高 × 数量 ÷ 1,000,000 原样，`exact_area`），和员工的 Excel 一样：2026-10-16 比对组三单 + ALA 那一单的员工合同
  都是这么算的（3334 × 439 × 2 × 370：没取整 1083.08，人工合同写的就是 1083.08；先取整成 2.9273 再乘是 1083.10）。
  原件写着的面积和没取整的面积不只是差在取整上（比如原件按最低计费面积写的），就乘原件写的那个。
  **2026-10-16 之前乘的是印在单据上的那个面积**（照 09-18 那一份人工合同：22.9914 × 700 = 16093.98），
  四份新的人工合同都不是这么算的，改了；09-18 那一单现在算出来是 16093.95。
  合计金额照 Excel 的 SUM 加没取整的金额再留 2 位（`EXACT_AMOUNT`，`ai_form._totals` 用），所以合计可能比逐行印出来的
  加起来多或少一分——员工的合同就是这样（比对组西安那一单：逐行加 12369.39、合计 12369.40）。
- 附加计费行（粘附框按米、切边按个）：给了数量和单价、没写金额 → 数量 × 单价。
- 副框 / 附框 / 粘附框按米收、原件没写多少米（2026-10-26 用户：「虽然有了副框的明细，但是依旧算不出来有多少米」）：
  米数 = 带副框的那几片粘副框的那几条边 × 片数 ÷ 1000，留 3 位（`frame_meters`）。哪几片带副框：编号里写着副框 / 附框 /
  粘附框的、料单「副框加工图编号」那一列有图号的；**一片都没标就按全部玻璃算**（用户拍板「按全部玻璃算」）。
  **粘哪几条边要原件写明**（「四周」「双宽」「单宽」…，2026-10-27 用户拍板「写明了才算，没写问人」）：华腾那一单员工按周长
  （编号写「粘附框；BL-xx」的 8 种片算出 330.936 米，员工写 330.928 米），比对组组8 图纸上副框只粘顶上一条宽边、员工按
  Σ宽 × 片数——两单两种粘法，没写就不替人挑。有一片缺高、宽或片数就不算（算出来的会少一截，比空着糟）。
  调用方是 `ai_form._ensure_frame_extras`。
- **原件写的面积 / 金额和算出来的对不上，不在这里挑**（2026-12-03 用户：「所有对不上的不确定的都要问人」）：
  `area_agrees` / `amount_agrees` 判对不对得上（只是取整、一片先取整再乘片数、按一片多少起算这类写法不同的算对得上），
  对不上的那一行由调用方清空、缺漏确认窗里问（`ai_form._area_asks`、订货明细 `any_export._table_area_asks`），
  `fill_items` 见到 `ASKED` 那一行整行不碰。上面「原件写着的一个不动」「乘原件写的那个」说的是**对得上**的那几行。
- 四舍五入是「五入」（同 Excel 的 ROUND），不是 Python 的银行家舍入；算的时候走 Decimal（不带二进制尾差）。
- 只有单价、没有尺寸也没有面积的行算不出，照旧空着；价档表（「4 米以内 370 元」）对不上是哪一片，不拿它算。

用在哪：转格式填合同 / 订单（`ai_form._build`，dict 形状的逐片行）与按订货明细这类版式整理成一张表
（`ai_convert.to_table`，按列角色的字串行）。**对账单不走这里**：它在表里按本厂的最低计费面积写面积与金额的公式，
自己就会算（`exports_statement_xls`），程序再补一份按实际面积的数反倒和表里的公式对不上。
接单页那条路（库里的明细）入库时本来就按面积 × 单价算（`stores._line_amount`），不经过这里。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from bll.numfmt import fmt_num, parse_num
from bll.quote_core.num import q as _q

#: 面积、金额、副框米数各留几位（见文件头）
AREA_PLACES = 4
MONEY_PLACES = 2
METER_PLACES = 3


def _dec(value) -> Decimal | None:
    """读成 Decimal（经 `parse_num` 再经 `str`，不带二进制尾差）。读不出回 None。"""
    num = parse_num(value)
    if num is None:
        return None
    try:
        return Decimal(str(num))
    except (InvalidOperation, ValueError):
        return None


def _half_up(value: Decimal, places: int) -> float:
    """五入（2026-10-21 起与报价算法 `quote_core.num.q` 同一份）。"""
    return float(_q(value, places))


#: 逐片行上记着「没取整的金额」的那一格（不印，只给合计照 Excel 的 SUM 加，`ai_form._totals`）
EXACT_AMOUNT = "_amount_exact"
EXACT_AREA = "_area_exact"


def exact_area(height, width, qty) -> Decimal | None:
    """宽 × 高 × 数量 ÷ 1,000,000，**不取整**。三样缺一样、或不是正数，回 None。"""
    h, w, q = _dec(height), _dec(width), _dec(qty)
    if h is None or w is None or q is None or h <= 0 or w <= 0 or q <= 0:
        return None
    return h * w * q / Decimal(1_000_000)


def billing_area(height, width, qty, min_area: float = 0.0) -> Decimal | None:
    """计费面积：一片不足 `min_area` ㎡ 的按 `min_area` ㎡ 计，乘数量，**不取整**（同员工合同上的
    `=MAX(高*宽/1000000,0.5)*数量`，2026-10-23）。`min_area` 是 0 就是实际面积。三样缺一样回 None。"""
    got = exact_area(height, width, qty)
    if got is None or not min_area or min_area <= 0:
        return got
    q = _dec(qty)
    one = got / q
    floor = Decimal(str(min_area))
    return (one if one >= floor else floor) * q


def piece_area(height, width, qty) -> float | None:
    """宽 × 高 × 数量 ÷ 1,000,000（实际面积，留 4 位）。三样缺一样、或不是正数，回 None。"""
    got = exact_area(height, width, qty)
    return None if got is None else _half_up(got, AREA_PLACES)


def times(a, b) -> float | None:
    """a × b，留 2 位（面积 × 单价、数量 × 单价）。缺一样回 None。"""
    x, y = _dec(a), _dec(b)
    if x is None or y is None:
        return None
    return _half_up(x * y, MONEY_PLACES)


def money(value) -> float | None:
    """钱留 2 位、五入（合计用）。读不出回 None。"""
    got = _dec(value)
    return None if got is None else _half_up(got, MONEY_PLACES)


def is_rounded_of(shown: Decimal | None, exact: Decimal | None) -> bool:
    """`shown` 是不是 `exact` 按它自己的位数（0～4 位）五入之后的样子（15.86 对 15.858161 是；1.2 对 1.0 不是）。"""
    if shown is None or exact is None:
        return False
    places = max(0, min(4, -shown.as_tuple().exponent))
    return shown == exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


#: 逐片行上记着「这一行的面积在缺漏确认窗里问人」（`ai_form._area_asks`，2026-12-03）：`fill_items` 不补这一行的面积、
#: 不算它的金额——补了就是替人挑了一个
ASKED = "_area_asked"
#: 原件按一片多少平方米起算时那个数只写到一位小数（0.3、0.5、1）：一片不足它、写的正是它 × 片数的，算对得上
_FLOOR_MAX = Decimal(1)


def area_agrees(shown, height, width, qty, min_area: float = 0.0) -> bool | None:
    """原件写的这一行面积和宽 × 高 × 数量对不对得上（2026-12-03 用户：「面积和宽高对不上就问人是必须的，应该说，
    所有对不上的不确定的都要问人」——订单组1 看图把原件上的 7.85 抄成 7.65，程序照 7.65 乘单价，合计少了一百多块）。

    算对得上的（只是写法、取整、起算面积不一样，不是两个数）：
    - 没取整面积按写的位数五入之后就是它（7.85 对 7.8508）；本厂最低计费面积算出来的那个同样；
    - 一片的面积先按某个位数取整再乘片数（1234 × 1234 一片写 1.52、50 片写 76）；
    - 一片不足某个一位小数的起算面积（0.3、0.5、1）、写的正是它 × 片数（原件按自己的起算面积写的）；
    - 差在核对规则 area-formula 的容差里：行总面积 `line_total_tol` + 片数 × 单件 `material_piece_tol`
      （同 `scan_selfcheck` 对 Excel 读出来那一行的口径，核对页也按这两个数判）。
    没写面积、宽高数量缺一样、读不成数：回 None（没得比）。"""
    s = _dec(shown)
    exact = exact_area(height, width, qty)
    if s is None or exact is None:
        return None
    if is_rounded_of(s, exact):
        return True
    billing = billing_area(height, width, qty, min_area) if min_area else None
    if billing is not None and is_rounded_of(s, billing):
        return True
    q = _dec(qty)
    one = exact / q
    for places in range(5):
        step = Decimal(1).scaleb(-places)
        if s == one.quantize(step, rounding=ROUND_HALF_UP) * q:
            return True
    per = s / q
    if one < per <= _FLOOR_MAX and per == per.quantize(Decimal("0.1")):
        return True
    from bll.check.rules import area_formula_params

    tol = area_formula_params()
    limit = Decimal(str(tol["line_total_tol"])) + q * Decimal(str(tol["material_piece_tol"]))
    return abs(s - exact) <= limit + Decimal("1e-9")


def amount_agrees(amount, area, unit_price, height, width, qty, min_area: float = 0.0) -> bool | None:
    """原件写的这一行金额和面积 × 单价对不对得上（2026-12-03，同 `area_agrees`：金额抄错一位，合计跟着错）。

    面积取这几种里任一种都算对得上（原件怎么取整的我们不知道）：原件写的面积、没取整的、本厂最低计费面积算的、
    一片先按 0～4 位取整再乘片数的、整行按 0～4 位取整的；金额照 Excel 的 ROUND 留 2 位，差一分以内算对得上。
    一片的金额先取整再乘片数的同样算。金额、单价缺一样、面积一样都拿不到：回 None（没得比）。"""
    a, price = _dec(amount), _dec(unit_price)
    if a is None or price is None:
        return None
    areas: list[Decimal] = []
    shown = _dec(area)
    if shown is not None:
        areas.append(shown)
    exact = exact_area(height, width, qty)
    q = _dec(qty)
    if exact is not None:
        areas.append(exact)
        if min_area:
            areas.append(billing_area(height, width, qty, min_area))
        for places in range(5):
            step = Decimal(1).scaleb(-places)
            areas.append(exact.quantize(step, rounding=ROUND_HALF_UP))
            areas.append((exact / q).quantize(step, rounding=ROUND_HALF_UP) * q)
    if not areas:
        return None
    cent = Decimal("0.01")
    for each in areas:
        if abs(a - (each * price).quantize(cent, rounding=ROUND_HALF_UP)) <= cent + Decimal("1e-9"):
            return True
        if q and abs(a - (each / q * price).quantize(cent, rounding=ROUND_HALF_UP) * q) <= cent + Decimal("1e-9"):
            return True
    return False


def _money_area(printed, exact: Decimal | None) -> Decimal | None:
    """算金额用哪个面积：尺寸算得出、原件写的面积（或刚算的）只是它取整之后的样子 → 用没取整的；
    原件写的和它差得不只是取整（按最低计费面积写的这类）→ 用原件写的。"""
    shown = _dec(printed)
    if exact is None:
        return shown
    if shown is None or is_rounded_of(shown, exact):
        return exact
    return shown


def amount_of(printed_area, unit_price, height=None, width=None, qty=None) -> tuple[float | None, float | None]:
    """一行的金额：(印出来的那个、留 2 位；没取整的那个)。单价或面积缺一样回 (None, None)。"""
    price = _dec(unit_price)
    area = _money_area(printed_area, exact_area(height, width, qty))
    if price is None or area is None:
        return None, None
    raw = area * price
    return _half_up(raw, MONEY_PLACES), float(raw)


@dataclass
class Priced:
    """算了哪几格（行下标）。`said()` 说给人听的只说留下来的那几格（调用方可能撤掉一部分，见 `ai_form`）。"""

    area_rows: list[int] = field(default_factory=list)
    amount_rows: list[int] = field(default_factory=list)
    extra_rows: list[int] = field(default_factory=list)
    #: 原件印的是取整后的面积、程序改写成 4 位实际面积的那几行（只在金额也由程序算时）
    area_fixed_rows: list[int] = field(default_factory=list)
    #: 不足最低计费面积、按最低计费面积计的那几行（加工承揽合同，2026-10-23）与那个面积
    min_rows: list[int] = field(default_factory=list)
    min_area: float = 0.0

    def said(self) -> list[str]:
        bits = []
        if self.area_rows:
            bits.append(f"{len(self.area_rows)} 行面积按宽 × 高 × 数量算的")
        if self.area_fixed_rows:
            bits.append(f"{len(self.area_fixed_rows)} 行面积原件印的是取整后的数、按宽 × 高 × 数量写成 4 位")
        if self.min_rows:
            bits.append(f"{len(self.min_rows)} 行不足 {fmt_num(self.min_area)} ㎡、按 {fmt_num(self.min_area)} ㎡ 计")
        if self.amount_rows:
            bits.append(f"{len(self.amount_rows)} 行金额按面积 × 单价算的")
        if self.extra_rows:
            bits.append(f"{len(self.extra_rows)} 行附加计费的金额按数量 × 单价算的")
        return ["、".join(bits) + "（原件没写，程序算的）"] if bits else []


#: 副框粘在哪几条边（2026-10-27 比对组组8：图三、图七上副框只粘顶上一条宽边，按周长算多出 9 倍）→ (几条宽, 几条高)。
#: 2026-11-03 补上一宽一高这几种拼法（图纸上一张图画两条边的）
FRAME_EDGES = {"perimeter": (2, 2), "w1": (1, 0), "w2": (2, 0), "h1": (0, 1), "h2": (0, 2),
               "w1h1": (1, 1), "w2h1": (2, 1), "w1h2": (1, 2)}
#: 按长边 / 短边说的（「两条长边粘附框」，2026-11-03）→ (几条长边, 几条短边)；哪条是长边每一片自己算
FRAME_LONG_SHORT = {"l1": (1, 0), "l2": (2, 0), "s1": (0, 1), "s2": (0, 2)}
#: 每一种边怎么说（给人看的那一截）
FRAME_EDGES_ZH = {"perimeter": "周长", "w1": "一条宽", "w2": "两条宽", "h1": "一条高", "h2": "两条高",
                  "w1h1": "一条宽一条高", "w2h1": "两条宽一条高", "w1h2": "一条宽两条高",
                  "l1": "一条长边", "l2": "两条长边", "s1": "一条短边", "s2": "两条短边"}
#: 一片自己的粘法（`frame_meters` 认它，压过整单那一个；2026-11-03 图纸上每张图画的边不一样时按片给）
PIECE_EDGES_KEY = "_frame_edges"


def edges_key(n_w: int, n_h: int) -> str:
    """(几条宽, 几条高) → `FRAME_EDGES` 的键；一条边都没有回空串。"""
    for key, counts in FRAME_EDGES.items():
        if counts == (int(n_w), int(n_h)):
            return key
    return ""


def is_frame_edges(key) -> bool:
    return str(key or "") in FRAME_EDGES or str(key or "") in FRAME_LONG_SHORT


def frame_meters(pieces: list[dict], edges: str = "perimeter") -> tuple[float | None, int]:
    """这几片粘副框的那几条边加起来多少米：Σ（几条宽 × 宽 + 几条高 × 高）× 片数 ÷ 1000，留 3 位；`edges` 见
    `FRAME_EDGES` / `FRAME_LONG_SHORT`，缺省周长；一片自己带着 `PIECE_EDGES_KEY` 的照它自己的。
    回 (米数, 缺尺寸或片数的片数)；有一片缺就回 (None, 缺了几片)，一片都没有回 (None, 0)。"""
    total = Decimal(0)
    missing = 0
    for it in pieces:
        h, w, q = _dec(it.get("height_mm")), _dec(it.get("width_mm")), _dec(it.get("qty"))
        if h is None or w is None or q is None or h <= 0 or w <= 0 or q <= 0:
            missing += 1
            continue
        key = str(it.get(PIECE_EDGES_KEY) or edges or "")
        if key in FRAME_LONG_SHORT:
            n_long, n_short = FRAME_LONG_SHORT[key]
            total += (n_long * max(h, w) + n_short * min(h, w)) * q
            continue
        n_w, n_h = FRAME_EDGES.get(key, FRAME_EDGES["perimeter"])
        total += (n_w * w + n_h * h) * q
    if missing or not pieces:
        return None, missing
    return _half_up(total / Decimal(1000), METER_PLACES), 0


def fill_items(items: list[dict], extras: list[dict] | None = None, *, fix_rounded_area: bool = True,
               min_area: float = 0.0) -> Priced:
    """逐片行（`height_mm` / `width_mm` / `qty` / `area_m2` / `unit_price` / `amount`）与附加计费行
    （`qty` / `unit_price` / `amount`）里空着的面积、金额由程序算上（就地改）。返回算了哪几格。
    `fix_rounded_area`：原件印的面积只是取整后的样子、金额又由程序算时，面积也写成 4 位的实际面积——
    只对模型从扫描件、PDF 上抄的行开（印出来的是显示值）；程序从 Excel 读的格子里是什么就是什么，调用方传 False。
    `min_area`（2026-10-23，只给加工承揽合同）：本厂的最低计费面积，一片不足它的按它计（同合同上写的面积公式
    `=MAX(高*宽/1000000,最低)*数量`）。原件印的是那一片的实际面积（或没印）时改成计费面积、金额跟着按它算；
    原件自己按别的口径写了金额的那一行两格都不动。"""
    out = Priced(min_area=float(min_area or 0.0))
    for i, it in enumerate(items):
        if it.get(ASKED):
            continue        # 这一行的面积在缺漏确认窗里问人：面积、金额都等人定（`ai_form._area_asks`）
        dims = (it.get("height_mm"), it.get("width_mm"), it.get("qty"))
        exact = exact_area(*dims)
        billing = billing_area(*dims, min_area) if min_area else exact
        if billing is not None and exact is not None and billing != exact:
            # 不足最低计费面积的那一片：原件印的是实际面积（或没印）就改成计费面积，金额按计费面积重算
            shown, price, amount = _dec(it.get("area_m2")), _dec(it.get("unit_price")), _dec(it.get("amount"))
            if shown is None or is_rounded_of(shown, exact):
                on_actual = (amount is not None and price is not None
                             and abs(amount - (exact * price)) <= Decimal("0.005"))
                if amount is None or on_actual:
                    it["area_m2"] = _half_up(billing, AREA_PLACES)
                    if on_actual:
                        it["amount"] = None
                    out.min_rows.append(i)
            exact = billing
        if it.get("area_m2") is None and exact is not None:
            it["area_m2"] = _half_up(exact, AREA_PLACES)
            out.area_rows.append(i)
        money_area = _money_area(it.get("area_m2"), exact)
        if money_area is not None and money_area == exact:
            it[EXACT_AREA] = float(exact)
        if it.get("amount") is None:
            amount, raw = amount_of(it.get("area_m2"), it.get("unit_price"), *dims)
            if amount is not None:
                it["amount"] = amount
                it[EXACT_AMOUNT] = raw
                out.amount_rows.append(i)
                if fix_rounded_area and i not in out.area_rows and exact is not None and money_area == exact:
                    # 原件印的面积只是取整后的样子（委外单显示两位）：面积也写成 4 位的实际面积，和金额对得上
                    fixed = _half_up(exact, AREA_PLACES)
                    if _dec(it.get("area_m2")) != _dec(fixed):
                        it["area_m2"] = fixed
                        out.area_fixed_rows.append(i)
    for i, ex in enumerate(extras or []):
        if ex.get("amount") is None:
            amount = times(ex.get("qty"), ex.get("unit_price"))
            if amount is not None:
                ex["amount"] = amount
                out.extra_rows.append(i)
    return out


def fill_table(rows: list[list[str]], roles: list[str]) -> Priced:
    """按列角色（`excel_layouts.ExcelLayout.roles`：height / width / qty / area / unit_price / amount）摆的字串行，
    空着的面积、金额格由程序算上（就地改，写成 `numfmt.fmt_num` 那个样子）。版式里没有单价或金额那一列就什么都不做。"""
    out = Priced()
    col = {role: i for i, role in enumerate(roles)}
    if "unit_price" not in col or "amount" not in col:
        return out

    def cell(row, role):
        i = col.get(role)
        return row[i] if i is not None and i < len(row) else None

    def blank(text) -> bool:
        return text is None or not str(text).strip()

    for r, row in enumerate(rows):
        if "area" in col and blank(cell(row, "area")) and col["area"] < len(row):
            area = piece_area(cell(row, "height"), cell(row, "width"), cell(row, "qty"))
            if area is not None:
                row[col["area"]] = fmt_num(area, AREA_PLACES)
                out.area_rows.append(r)
        if blank(cell(row, "amount")) and col["amount"] < len(row) and "area" in col:
            dims = (cell(row, "height"), cell(row, "width"), cell(row, "qty"))
            amount, _raw = amount_of(cell(row, "area"), cell(row, "unit_price"), *dims)
            if amount is not None:
                row[col["amount"]] = fmt_num(amount, MONEY_PLACES)
                out.amount_rows.append(r)
                exact = exact_area(*dims)
                shown = _dec(cell(row, "area"))
                if r not in out.area_rows and exact is not None and is_rounded_of(shown, exact):
                    fixed = fmt_num(_half_up(exact, AREA_PLACES), AREA_PLACES)
                    if _dec(fixed) != shown:
                        row[col["area"]] = fixed
                        out.area_fixed_rows.append(r)
    return out
