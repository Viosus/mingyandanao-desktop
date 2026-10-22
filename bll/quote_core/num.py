"""报价算法里的数：一律 Decimal、四舍五入是「五入」（同 Excel 的 ROUND）。

为什么不用 float：0.1 + 0.2 这种二进制尾差会让「逐项相加等于合计」这条自查在分位上翻车，
而 Python 的 `round()` 是银行家舍入（2.675 → 2.67），和员工 Excel、合同上的数对不上。

本包要原样带到销售服务端（`tools/sync_quote_core.py`），所以只用标准库。
"""

from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

ZERO = Decimal(0)
ONE = Decimal(1)
MILLION = Decimal(1_000_000)
THOUSAND = Decimal(1000)


def D(value) -> Decimal | None:
    """读成 Decimal。None、空串、读不出、nan / inf、布尔一律回 None（缺值就是缺值，不当 0）。

    float 先过 `repr`（最短的那个十进制写法），不把二进制尾差带进来：0.1 读成 0.1，不是 0.1000000000000000055…。
    字串里的千分位逗号与空白去掉；全角数字与小数点先换成半角。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(repr(value))
    text = str(value).strip()
    if not text:
        return None
    text = text.translate(_FULLWIDTH).replace(",", "").replace(" ", "")
    try:
        out = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() else None


_FULLWIDTH = str.maketrans("０１２３４５６７８９．－，", "0123456789.-,")


def q(value: Decimal | None, places: int) -> Decimal | None:
    """按 places 位五入。None 原样回。"""
    if value is None:
        return None
    return value.quantize(ONE.scaleb(-int(places)), rounding=ROUND_HALF_UP)


def ceil_step(value: Decimal, step: Decimal) -> Decimal:
    """不足一个步长按一个步长算（「不足 0.5 ㎡ 按 0.5 计」那种）。step ≤ 0 原样回。"""
    if step is None or step <= 0:
        return value
    n = (value / step).to_integral_value(rounding=ROUND_CEILING)
    return n * step


def text(value: Decimal | None, places: int | None = None, *, group: bool = False) -> str:
    """给人看的数。places 给了就按位数写（补零），没给就去掉无意义的尾零。group=True 加千分位。
    None 写「未提供」（铁律 3：缺值如实说）。"""
    if value is None:
        return "未提供"
    if places is not None:
        v = q(value, places)
        return f"{v:,.{places}f}" if group else f"{v:.{places}f}"
    v = value.normalize()
    if v == v.to_integral_value():
        v = v.quantize(ONE)
    s = f"{v:,f}" if group else f"{v:f}"
    return s


def to_float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)
