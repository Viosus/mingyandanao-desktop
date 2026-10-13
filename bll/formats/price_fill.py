"""原件给了价格就由程序算价（2026-10-12，程序规则）。

用户原话：「如果给到了价格信息，则自动计算价格」。同日拍板两条：面积按**实际面积**；原件写了合计、和逐行加出来的
对不上时**两个都不印、说清差多少**（那一半在调用方：`ai_form._totals` / `_keep_prices_if_they_add_up` 原有的口径）。

这是一条**程序规则**——不摆在任何规则列表里、改不了，由程序算、**不让模型算**：模型算钱不可靠，提示词照旧要它
「钱与面积照抄原文」（`ai_form._BASE_RULES` 第 5 条），落地前那道闸门（`form_check`）照旧清掉它自己算错的数。
程序只补原件**没写**的那几格，原件写着的面积、金额一个不动（铁律 1、3）。

- 面积：一行没写面积、宽 / 高 / 数量都在 → 宽 × 高 × 数量 ÷ 1,000,000，留 4 位（实际面积；人工开出去的那份
  青岛沐鑫合同 6451 × 1782 × 2 写的就是 22.9914 ㎡）。
- 金额：一行给了单价、没写金额、面积在（原件写的或刚算的）→ 面积 × 单价，留 2 位，**乘的是印在单据上的那个面积**
  （同一份合同：22.9914 × 700 = 16093.98；拿没留位的面积去乘是 16093.95，和面积那一格对不上）。
- 附加计费行（粘附框按米、切边按个）：给了数量和单价、没写金额 → 数量 × 单价。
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

#: 面积、金额各留几位（见文件头）
AREA_PLACES = 4
MONEY_PLACES = 2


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
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def piece_area(height, width, qty) -> float | None:
    """宽 × 高 × 数量 ÷ 1,000,000（实际面积，留 4 位）。三样缺一样、或不是正数，回 None。"""
    h, w, q = _dec(height), _dec(width), _dec(qty)
    if h is None or w is None or q is None or h <= 0 or w <= 0 or q <= 0:
        return None
    return _half_up(h * w * q / Decimal(1_000_000), AREA_PLACES)


def times(a, b) -> float | None:
    """a × b，留 2 位（面积 × 单价、数量 × 单价）。缺一样回 None。"""
    x, y = _dec(a), _dec(b)
    if x is None or y is None:
        return None
    return _half_up(x * y, MONEY_PLACES)


@dataclass
class Priced:
    """算了哪几格（行下标）。`said()` 说给人听的只说留下来的那几格（调用方可能撤掉一部分，见 `ai_form`）。"""

    area_rows: list[int] = field(default_factory=list)
    amount_rows: list[int] = field(default_factory=list)
    extra_rows: list[int] = field(default_factory=list)

    def said(self) -> list[str]:
        bits = []
        if self.area_rows:
            bits.append(f"{len(self.area_rows)} 行面积按宽 × 高 × 数量算的")
        if self.amount_rows:
            bits.append(f"{len(self.amount_rows)} 行金额按面积 × 单价算的")
        if self.extra_rows:
            bits.append(f"{len(self.extra_rows)} 行附加计费的金额按数量 × 单价算的")
        return ["、".join(bits) + "（原件没写，程序算的）"] if bits else []


def fill_items(items: list[dict], extras: list[dict] | None = None) -> Priced:
    """逐片行（`height_mm` / `width_mm` / `qty` / `area_m2` / `unit_price` / `amount`）与附加计费行
    （`qty` / `unit_price` / `amount`）里空着的面积、金额由程序算上（就地改）。返回算了哪几格。"""
    out = Priced()
    for i, it in enumerate(items):
        if it.get("area_m2") is None:
            area = piece_area(it.get("height_mm"), it.get("width_mm"), it.get("qty"))
            if area is not None:
                it["area_m2"] = area
                out.area_rows.append(i)
        if it.get("amount") is None:
            amount = times(it.get("area_m2"), it.get("unit_price"))
            if amount is not None:
                it["amount"] = amount
                out.amount_rows.append(i)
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
            amount = times(cell(row, "area"), cell(row, "unit_price"))
            if amount is not None:
                row[col["amount"]] = fmt_num(amount, MONEY_PLACES)
                out.amount_rows.append(r)
    return out
