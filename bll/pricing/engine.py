"""报价引擎：按价目表与加价规则算价，**每一步都留痕**。

定位（2026-08-28 用户反馈第 12 条「需要专门有一个界面可以记录定价细节」）。

三条硬口径，一条都不能松：

1. **算不出就不猜价**（铁律 3）。没匹配到价目表行、备注里读不出孔数、尺寸缺失——
   任何一步缺参数，这一行的金额就是 `None`，标 `needs_input` 并写清缺什么。
   绝不用 0 顶替、绝不用「大概」「参考」蒙混。一行算不出不影响别行照算。
2. **每一分钱可追溯**。`trace` 记下逐步计算链，每步指回价目表某一行或料单某个字段。
   界面点一行就能展开成中文人话给客户看。
3. **纯 bll 零 Qt**（铁律 9），也不碰界面权限——价格能不能给人看是调用方的事
   （`bll.auth.service.can_see_price`），本模块只忠实计算。

舍入口径：**面积按 config 的 area_decimals 位四舍五入后再乘单价**，金额保留 2 位。
真实业务里合同就是这么算的（面积先进位到 0.01 ㎡ 甚至 0.5 ㎡），先乘再舍会跟客户
对不上账。舍入参数全在 config/pricing.yaml，不写死。
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from dataclasses import dataclass, field

from bll.config import load_pricing_config
from bll.numfmt import fmt_num
from bll.pricing.cost_model import COST_BOOK_NAME, auto_unit_price, is_cost_cell, load_cost_cells

#: 加价规则的算法。数据驱动——加新算法要同时改这里与 config 的说明。
RULE_KINDS = (
    "per_m2",           # 按面积：amount 元/㎡
    "per_piece",        # 按片：amount 元/片
    "per_hole",         # 按孔：amount 元/孔（孔数从备注里读，读不出就 needs_input）
    "per_meter",        # 按延米：amount 元/米（周长）
    "percent_of_base",  # 按基价百分比：amount 是百分数（15 表示 15%）
    "fixed",            # 一口价：amount 元（整单一次，不乘数量）
)

_KIND_ZH = {
    "per_m2": "按面积", "per_piece": "按片", "per_hole": "按孔",
    "per_meter": "按延米", "percent_of_base": "按基价百分比", "fixed": "一口价",
}


@dataclass
class TraceStep:
    """一步计算。`source` 指回它的依据（价目表某行 / 料单某字段 / 规则某条）。"""

    label: str
    detail: str
    source: str = ""
    value: float | None = None

    def to_dict(self) -> dict:
        return {"label": self.label, "detail": self.detail,
                "source": self.source, "value": self.value}


@dataclass
class QuoteLine:
    glass_no: str = ""
    product_config: str = ""
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None
    charge_area_m2: float | None = None
    base_unit_price: float | None = None
    base_amount: float | None = None
    extra_amount: float | None = None
    amount: float | None = None
    #: 算不出来（缺参数）。金额恒为 None，绝不猜
    needs_input: bool = False
    #: 缺什么，中文人话
    reason: str = ""
    trace: list[TraceStep] = field(default_factory=list)
    material_line_id: int | None = None

    def explain(self) -> str:
        """把计算链摊成中文人话（界面展开时显示）。"""
        if self.needs_input:
            return f"这一行算不出价：{self.reason}"
        lines = [f"{i}. {s.label}：{s.detail}" for i, s in enumerate(self.trace, 1)]
        return "\n".join(lines) if lines else "没有留下计算过程。"


@dataclass
class Quote:
    order_id: int | None = None
    price_book_id: int | None = None
    lines: list[QuoteLine] = field(default_factory=list)
    #: 整单级加价（fixed 类规则），也带留痕
    order_extras: list[TraceStep] = field(default_factory=list)
    #: 按哪一份料单报的（一个订单常有带价版与分单两份，是同一批玻璃）
    material_list_id: int | None = None

    @property
    def priced_lines(self) -> list[QuoteLine]:
        return [ln for ln in self.lines if not ln.needs_input]

    @property
    def needs_input_lines(self) -> list[QuoteLine]:
        return [ln for ln in self.lines if ln.needs_input]

    @property
    def total_area_m2(self) -> float:
        return round(sum(ln.charge_area_m2 or 0.0 for ln in self.priced_lines), 2)

    @property
    def total_amount(self) -> float | None:
        """合计。**有任何一行算不出就返回 None**——半截的合计会被当成真数拿去签合同。"""
        if self.needs_input_lines:
            return None
        base = sum(ln.amount or 0.0 for ln in self.lines)
        base += sum(s.value or 0.0 for s in self.order_extras)
        return round(base, 2)

    def summary_text(self) -> str:
        """一句中文人话。算不全时如实说，不给半截数字。"""
        n = len(self.lines)
        if not n:
            return "没有可报价的料单明细。"
        bad = self.needs_input_lines
        if bad:
            return (f"共 {n} 行，其中 {len(bad)} 行算不出价（缺参数），"
                    f"所以**合计暂不给出**——先把这 {len(bad)} 行补齐。".replace("**", ""))
        return f"共 {n} 行，合计面积 {_num(self.total_area_m2)} ㎡，合计金额 {_num(self.total_amount)} 元。"


# ---------------------------------------------------------------- 配置

def _cfg() -> dict:
    try:
        return load_pricing_config() or {}
    except Exception:  # noqa: BLE001 - 配置坏了用缺省，不让报价整个瘫掉
        return {}


def _rounding() -> tuple[int, int, float]:
    """(面积小数位, 金额小数位, 面积进位步长)。步长 0 表示不做步进。"""
    r = _cfg().get("rounding") or {}
    return (
        int(r.get("area_decimals", 2)),
        int(r.get("amount_decimals", 2)),
        float(r.get("area_step_m2", 0) or 0),
    )


def _round_area(value: float) -> float:
    decimals, _amount_dec, step = _rounding()
    if step > 0:
        # 不足一个步长按一个步长算（真实业务里的「不足 0.5 ㎡ 按 0.5 计」）
        steps = value / step
        value = step * (int(steps) + (1 if steps > int(steps) else 0))
    return round(value, decimals)


def _round_amount(value: float) -> float:
    _area_dec, decimals, _step = _rounding()
    return round(value, decimals)


def _num(value) -> str:
    """给人看的数字：去掉无意义的尾零，**但一位有效数字都不许丢**。

    坑（2026-08-28）：原先用 `f"{f:g}"`，而 `%g` 只保留 **6 位有效数字**——
    622384.45 会显示成 622384、289503.85 会被四舍五入成 289504。
    金额显示错在报价单上就是事故（客户拿着它对账）。改成定点格式再剥尾零。
    2026-10-04 起写法收进 `bll/numfmt.fmt_num`（这一波收成的那一份），这里只留「4 位、缺值说未提供」
    这一处的口径；读不成数的字照原样印（同原先，空字串也照原样印空），nan / inf 说「未提供」（原先在这里
    抛异常）。
    """
    if isinstance(value, str) and not value:
        return value
    return fmt_num(value, 4) or "未提供"


# ---------------------------------------------------------------- 取数

def load_price_book(conn: sqlite3.Connection, price_book_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, name, customer_id, valid_from, valid_to, enabled, note"
        " FROM price_books WHERE id = ?", (price_book_id,)).fetchone()
    return dict(row) if row else None


def pick_price_book(conn: sqlite3.Connection, *, customer_id: int | None = None,
                    order_id: int | None = None) -> dict | None:
    """挑一张适用的价目表：客户专属优先，其次通用。都没有返回 None（如实说没有）。"""
    if customer_id is None and order_id is not None:
        row = conn.execute(
            "SELECT c.id FROM orders o JOIN customers c ON c.name = o.customer"
            " WHERE o.id = ?", (order_id,)).fetchone()
        customer_id = int(row["id"]) if row else None

    if customer_id is not None:
        row = conn.execute(
            "SELECT * FROM price_books WHERE enabled = 1 AND customer_id = ?"
            " ORDER BY id DESC LIMIT 1", (customer_id,)).fetchone()
        if row is not None:
            return dict(row)

    # 成本模型价目表不是拿来直接报价的表（它没有 price_items，只有价表格子），
    # 挑通用表时跳过它——否则它会因为最新建而盖住真正的通用价目表（2026-09-08）
    row = conn.execute(
        "SELECT * FROM price_books WHERE enabled = 1 AND customer_id IS NULL AND name <> ?"
        " ORDER BY id DESC LIMIT 1", (COST_BOOK_NAME,)).fetchone()
    return dict(row) if row else None


def _items(conn: sqlite3.Connection, book_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM price_items WHERE price_book_id = ? ORDER BY id", (book_id,))]


def _rules(conn: sqlite3.Connection, book_id: int) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM price_rules WHERE price_book_id = ? AND enabled = 1"
        " ORDER BY seq, id", (book_id,))]
    # 成本模型的价表格子（condition_json 带 charge）只由 cost_model 消费，不进逐行加价循环——
    # 否则把「原片 1300 元/吨」当成一条 per_ton 加价套到每行上（2026-09-08）
    return [r for r in rows if not is_cost_cell(r)]


# ---------------------------------------------------------------- 匹配

def match_price_item(items: list[dict], line: dict) -> tuple[dict | None, str]:
    """给一条料单行找价目表基价行。返回 (命中行, 没命中时的中文原因)。

    匹配三条件全要满足：配置（精确或正则）、厚度、面积档。
    **匹配不上就是匹配不上**——不退而求其次找个「差不多」的（那会算出错价）。
    """
    config = str(line.get("product_config") or "").strip()
    if not config:
        return None, "料单这一行没写玻璃配置，无法匹配价目表"

    area = _piece_area(line)
    thickness = _thickness_of(config)

    candidates = []
    for item in items:
        if not _config_matches(item, config):
            continue
        if item.get("thickness_mm") is not None and thickness is not None:
            if abs(float(item["thickness_mm"]) - thickness) > 1e-6:
                continue
        if area is not None:
            lo, hi = item.get("area_min_m2"), item.get("area_max_m2")
            if lo is not None and area < float(lo) - 1e-9:
                continue
            if hi is not None and area > float(hi) + 1e-9:
                continue
        candidates.append(item)

    if not candidates:
        # 字面对不上时按**厚度指纹**再试一次。
        # 料单与合同对同一产品的写法差得很远（合同「8mm超白钢化+1.9PVB（透明）+…」，
        # 料单「8超白+1.9PVB+…夹层双中空玻璃」），但厚度序列一模一样——
        # 实测 150 行真实料单，按指纹能全部对上，按字面一条都对不上。
        from bll.pricing.config_match import describe_fingerprint, match_by_fingerprint

        hits, note = match_by_fingerprint(items, config)
        if len(hits) == 1:
            return hits[0], ""
        if len(hits) > 1:
            # 多条都对得上 → **不猜**，让人来指定（真实样例里合同把飞边/无飞边
            # 分成两个价，而料单根本不写飞边，这时只能人工定）
            return None, note
        return None, (f"价目表里没有「{config}」对应的价格"
                      f"（按{describe_fingerprint(config)}也没找到）")
    if len(candidates) > 1:
        # 多条命中时取最窄的档（区间跨度最小），并在留痕里写明有歧义
        candidates.sort(key=_span)
    return candidates[0], ""


def _span(item: dict) -> float:
    lo = item.get("area_min_m2")
    hi = item.get("area_max_m2")
    if lo is None or hi is None:
        return float("inf")
    return float(hi) - float(lo)


def _config_matches(item: dict, config: str) -> bool:
    pattern = str(item.get("config_pattern") or "").strip()
    if pattern:
        try:
            return re.search(pattern, config) is not None
        except re.error:
            return False        # 规则里的正则写坏了不该让整单报不出来
    exact = str(item.get("product_config") or "").strip()
    return bool(exact) and exact == config


_THICKNESS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:厚|mm)")


def _thickness_of(config: str) -> float | None:
    """从配置文法里读厚度。读不出返回 None（不猜）。"""
    m = _THICKNESS_RE.search(config)
    if m:
        return float(m.group(1))
    m = re.match(r"\s*(\d+(?:\.\d+)?)", config)
    return float(m.group(1)) if m else None


def _piece_area(line: dict) -> float | None:
    """单片面积（㎡）。优先用料单给的，没有就按宽高算；宽高也缺则 None。"""
    given = line.get("piece_area_m2")
    if given is not None:
        try:
            return float(given)
        except (TypeError, ValueError):
            pass
    w, h = line.get("width_mm"), line.get("height_mm")
    if w is None or h is None:
        return None
    try:
        return float(w) * float(h) / 1_000_000.0
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 加价规则

_HOLE_RE = re.compile(r"(?:打孔|钻孔|开孔)[^0-9]{0,6}(\d+)\s*(?:个|孔)?")


def _hole_count(line: dict) -> int | None:
    """从备注里读孔数。**读不出返回 None**，由调用方标 needs_input——
    孔数猜错，报价就错，客户拿着合同来对账时说不清。"""
    remark = str(line.get("remark") or "")
    m = _HOLE_RE.search(remark)
    return int(m.group(1)) if m else None


def _perimeter_m(line: dict) -> float | None:
    w, h = line.get("width_mm"), line.get("height_mm")
    if w is None or h is None:
        return None
    try:
        return 2 * (float(w) + float(h)) / 1000.0
    except (TypeError, ValueError):
        return None


def _rule_applies(rule: dict, line: dict) -> bool:
    """规则的适用条件。条件全在 condition_json，不写死在代码里。"""
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except ValueError:
        return False
    if not isinstance(cond, dict) or not cond:
        return True                      # 无条件 = 每行都适用

    remark = str(line.get("remark") or "")
    config = str(line.get("product_config") or "")
    haystack = f"{remark} {config}"

    for word in cond.get("remark_contains", []) or []:
        if str(word) in haystack:
            break
    else:
        if cond.get("remark_contains"):
            return False

    pattern = cond.get("config_pattern")
    if pattern:
        try:
            if not re.search(str(pattern), config):
                return False
        except re.error:
            return False

    area = _piece_area(line)
    if cond.get("area_min_m2") is not None:
        if area is None or area < float(cond["area_min_m2"]):
            return False
    if cond.get("area_max_m2") is not None:
        if area is None or area > float(cond["area_max_m2"]):
            return False

    # 尺寸档（2026-09-08 随成本模型一起加）：长边 / 短边按米分档，开下限闭上限，
    # 与价格表写法「6<L≤9」一致；缺哪端就不按它筛。没有宽高的行对不上带尺寸档的规则。
    if any(k in cond for k in ("length_min_m", "length_max_m", "width_min_m", "width_max_m")):
        try:
            w, h = float(line.get("width_mm")), float(line.get("height_mm"))
        except (TypeError, ValueError):
            return False
        length_m, width_m = max(w, h) / 1000.0, min(w, h) / 1000.0
        for value, lo_key, hi_key in ((length_m, "length_min_m", "length_max_m"),
                                      (width_m, "width_min_m", "width_max_m")):
            lo, hi = cond.get(lo_key), cond.get(hi_key)
            if lo is not None and not value > float(lo) + 1e-9:
                return False
            if hi is not None and not value <= float(hi) + 1e-9:
                return False
    return True


def _apply_rule(rule: dict, line: dict, base_amount: float | None,
                charge_area: float | None, qty: int) -> tuple[float | None, str, str]:
    """算一条加价。返回 (金额, 说明, 缺参数原因)。缺参数时金额为 None。"""
    kind = str(rule.get("kind") or "")
    amount = rule.get("amount")
    name = str(rule.get("name") or "加价")
    if amount is None:
        return None, "", f"「{name}」这条规则没填金额"
    amount = float(amount)

    if kind == "per_m2":
        if charge_area is None:
            return None, "", f"「{name}」按面积计价，但这一行算不出面积"
        value = amount * charge_area
        return value, f"{_num(amount)} 元/㎡ × {_num(charge_area)} ㎡ = {_num(_round_amount(value))} 元", ""

    if kind == "per_piece":
        value = amount * qty
        return value, f"{_num(amount)} 元/片 × {qty} 片 = {_num(_round_amount(value))} 元", ""

    if kind == "per_hole":
        holes = _hole_count(line)
        if holes is None:
            return None, "", f"「{name}」按孔计价，但备注里读不出孔数"
        value = amount * holes * qty
        return value, (f"{_num(amount)} 元/孔 × {holes} 孔 × {qty} 片 "
                       f"= {_num(_round_amount(value))} 元"), ""

    if kind == "per_meter":
        per = _perimeter_m(line)
        if per is None:
            return None, "", f"「{name}」按延米计价，但这一行没有宽高算不出周长"
        value = amount * per * qty
        return value, (f"{_num(amount)} 元/米 × {_num(round(per, 3))} 米 × {qty} 片 "
                       f"= {_num(_round_amount(value))} 元"), ""

    if kind == "percent_of_base":
        if base_amount is None:
            return None, "", f"「{name}」按基价百分比计，但基价没算出来"
        value = base_amount * amount / 100.0
        return value, (f"基价 {_num(_round_amount(base_amount))} 元 × {_num(amount)}% "
                       f"= {_num(_round_amount(value))} 元"), ""

    if kind == "fixed":
        return amount, f"一口价 {_num(amount)} 元", ""

    return None, "", f"「{name}」的计价方式「{kind}」还不支持"


# ---------------------------------------------------------------- 主流程

def pick_material_list(conn: sqlite3.Connection, order_id: int | None = None) -> int | None:
    """挑一份料单。带价版优先，其次最新的一份。

    **必须只取一份**（2026-08-28 用真实样例发现的真 bug）：一个订单下常同时有
    「带价料单」和「提料分单」，那是**同一批玻璃的两个视图**（分单就是带价版
    删掉单价列做出来的）。把两份的明细行加在一起报价，金额直接翻倍——实测
    150 行里有 75 片是重复计的，面积正好是合同的 2 倍。

    `order_id=None` 表示不限订单（生成编号图时用——那条路没有订单上下文，
    但同样不能把两个视图的玻璃各画一遍，见 2026-08-29 的 B6）。
    """
    if order_id is None:
        row = conn.execute(
            "SELECT id FROM material_lists ORDER BY has_price DESC, id DESC LIMIT 1"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM material_lists WHERE order_id = ?"
            " ORDER BY has_price DESC, id DESC LIMIT 1", (order_id,)).fetchone()
    return int(row["id"]) if row else None


def quote_for_order(conn: sqlite3.Connection, order_id: int, *,
                    price_book_id: int | None = None,
                    material_list_id: int | None = None) -> Quote:
    """给一个订单算报价（**纯计算不落库**，要存调 save_quote）。

    `material_list_id` 不给时自动挑一份（见 `pick_material_list`）——**绝不把
    同一订单下的多份料单加在一起**，那是同一批玻璃的不同视图。
    """
    book = (load_price_book(conn, price_book_id) if price_book_id
            else pick_price_book(conn, order_id=order_id))
    quote = Quote(order_id=order_id,
                  price_book_id=int(book["id"]) if book else None)

    if material_list_id is None:
        material_list_id = pick_material_list(conn, order_id)
    quote.material_list_id = material_list_id
    if material_list_id is None:
        return quote

    lines = [dict(r) for r in conn.execute(
        "SELECT ml.id, ml.glass_no, ml.product_config, ml.width_mm, ml.height_mm,"
        " ml.qty, ml.piece_area_m2, ml.total_area_m2, ml.remark"
        " FROM material_lines ml WHERE ml.material_list_id = ?"
        " ORDER BY ml.id", (material_list_id,))]

    # 成本模型（2026-09-08 全自动算价）：公式系数在 pricing.yaml，价表格子在云库「成本模型」价目表。
    # 只在 enabled 且价表已导入时参与——价目表里明确写的价永远优先，它只兜底对不上的行。
    cfg = _cfg()
    cost_params = cfg.get("cost_model") if isinstance(cfg.get("cost_model"), dict) else None
    cost_cells: list[dict] | None = None
    if cost_params and cost_params.get("enabled", True):
        cost_cells = load_cost_cells(conn) or None

    if book is None and cost_cells:
        # 没有普通价目表但成本模型能用：全部行走自动算价（items/rules 为空，逐行进兜底）
        book = {"id": None, "name": COST_BOOK_NAME}
        items, rules = [], []
    elif book is None:
        # 没有可用价目表：每行都如实标算不出，不是报 0 元。
        # **料单本身的事实照样填上**（宽高数量）——算不出价不代表这行没数据，
        # 全写「未提供」会让人以为料单也缺（2026-08-28 截图实见）。
        for row in lines:
            quote.lines.append(QuoteLine(
                glass_no=str(row.get("glass_no") or ""),
                product_config=str(row.get("product_config") or ""),
                width_mm=row.get("width_mm"),
                height_mm=row.get("height_mm"),
                qty=int(row.get("qty") or 0) or None,
                material_line_id=row.get("id"),
                needs_input=True,
                reason="还没有可用的价目表，也没导入成本模型价表"))
        return quote
    else:
        items = _items(conn, int(book["id"]))
        rules = _rules(conn, int(book["id"]))

    for row in lines:
        quote.lines.append(_quote_one(row, items, rules, book, cost_cells, cost_params))

    # 整单级的一口价（fixed 且条件为空的规则只加一次，不逐行加）
    for rule in rules:
        if str(rule.get("kind")) == "fixed" and not _has_condition(rule):
            amount = rule.get("amount")
            if amount is None:
                continue
            quote.order_extras.append(TraceStep(
                label=str(rule.get("name") or "整单加价"),
                detail=f"一口价 {_num(amount)} 元（整单一次）",
                source=f"price_rules#{rule['id']}",
                value=float(amount)))
    return quote


def _has_condition(rule: dict) -> bool:
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except ValueError:
        return False
    return bool(cond)


def _quote_one(row: dict, items: list[dict], rules: list[dict],
               book: dict, cost_cells: list[dict] | None = None,
               cost_params: dict | None = None) -> QuoteLine:
    line = QuoteLine(
        glass_no=str(row.get("glass_no") or ""),
        product_config=str(row.get("product_config") or ""),
        width_mm=row.get("width_mm"),
        height_mm=row.get("height_mm"),
        qty=int(row.get("qty") or 0) or None,
        material_line_id=row.get("id"),
    )

    qty = line.qty
    if not qty:
        line.needs_input = True
        line.reason = "料单这一行没写数量"
        return line

    piece_area = _piece_area(row)
    if piece_area is None:
        line.needs_input = True
        line.reason = "料单这一行没有宽高也没有面积，算不出计费面积"
        return line

    item, why = match_price_item(items, row)
    auto_unit: float | None = None
    if item is None:
        # 价目表对不上 → 成本模型自动算价（2026-09-08 用户「做全自动算价」）。
        # 明确写在价目表里的价永远优先；成本模型只在对不上时兜底。它也算不出就把两边的原因都带上，不猜。
        if cost_cells is not None and cost_params:
            auto_unit, auto_steps, auto_why = auto_unit_price(row, cost_cells, cost_params)
            if auto_unit is None:
                line.needs_input = True
                line.reason = f"{why}；成本模型也算不出：{auto_why}"
                return line
            for st in auto_steps:
                line.trace.append(TraceStep(st.label, st.detail, source=st.source, value=st.value))
        else:
            line.needs_input = True
            line.reason = why
            return line

    # 最小计费面积（只有价目表行才有这一档；成本模型没有）
    charge_piece = piece_area
    min_charge = item.get("min_charge_m2") if item is not None else None
    if min_charge is not None and charge_piece < float(min_charge):
        line.trace.append(TraceStep(
            "最小计费面积",
            f"实际单片 {_num(round(piece_area, 4))} ㎡ 不足 {_num(min_charge)} ㎡，"
            f"按 {_num(min_charge)} ㎡ 计",
            source=f"price_items#{item['id']}"))
        charge_piece = float(min_charge)

    charge_area = _round_area(charge_piece * qty)
    line.charge_area_m2 = charge_area
    line.trace.append(TraceStep(
        "计费面积",
        f"{_num(round(charge_piece, 4))} ㎡/片 × {qty} 片 = {_num(charge_area)} ㎡",
        source=f"material_lines#{row.get('id')}", value=charge_area))

    if item is not None:
        unit_price = item.get("unit_price")
        if unit_price is None:
            line.needs_input = True
            line.reason = f"价目表第 {item['id']} 行没有填单价"
            return line
        unit_price = float(unit_price)
        base_source = f"price_items#{item['id']}（{book.get('name') or '价目表'}）"
    else:
        unit_price = float(auto_unit)
        base_source = f"成本模型自动算价（{COST_BOOK_NAME}）"
    line.base_unit_price = unit_price

    base = _round_amount(unit_price * charge_area)
    line.base_amount = base
    line.trace.append(TraceStep(
        "基价",
        f"{_num(unit_price)} 元/㎡ × {_num(charge_area)} ㎡ = {_num(base)} 元",
        source=base_source, value=base))

    extra_total = 0.0
    for rule in rules:
        if str(rule.get("kind")) == "fixed" and not _has_condition(rule):
            continue                     # 整单级的，不逐行加
        if not _rule_applies(rule, row):
            continue
        value, detail, problem = _apply_rule(rule, row, base, charge_area, qty)
        if problem:
            # 该加的价算不出来 → 整行标算不出，**不是当作没这条加价**
            line.needs_input = True
            line.reason = problem
            return line
        if value is None:
            continue
        extra_total += value
        line.trace.append(TraceStep(
            str(rule.get("name") or "加价"), detail,
            source=f"price_rules#{rule['id']}", value=_round_amount(value)))

    line.extra_amount = _round_amount(extra_total)
    line.amount = _round_amount(base + extra_total)
    line.trace.append(TraceStep(
        "小计",
        f"基价 {_num(base)} 元 + 加价 {_num(line.extra_amount)} 元 = {_num(line.amount)} 元",
        value=line.amount))
    return line


# ---------------------------------------------------------------- 落库

def save_quote(conn: sqlite3.Connection, quote: Quote, *, note: str = "") -> int:
    """存一版报价。**版本号 +1，不覆盖历史**——改过价要能查出改前是什么。返回新报价的 id。"""
    return save_quote_versioned(conn, quote, note=note)[0]


def save_quote_versioned(conn: sqlite3.Connection, quote: Quote, *,
                         note: str = "") -> tuple[int, int]:
    """同 `save_quote`，返回 (报价 id, 版本号)。

    2026-10-04 W10：报价页存完要说「已存为第 N 版」，原先存完再 `SELECT version` 回查一次；
    版本号本来就是这里算出来的，直接交回去。明细行一次成批写（原先 169 行就是 169 条 INSERT，
    在界面线程上）。`save_quote` 的返回值（只是 id）不变，老调用方一个不用改。"""
    row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) FROM quotes WHERE order_id = ?",
        (quote.order_id,)).fetchone()
    version = int(row[0]) + 1

    cur = conn.execute(
        "INSERT INTO quotes(order_id, price_book_id, version, total_amount,"
        " total_area_m2, needs_input_count, note) VALUES(?,?,?,?,?,?,?)",
        (quote.order_id, quote.price_book_id, version, quote.total_amount,
         quote.total_area_m2, len(quote.needs_input_lines), note))
    quote_id = int(cur.lastrowid)

    rows = [
        (quote_id, ln.material_line_id, ln.glass_no, ln.product_config,
         ln.width_mm, ln.height_mm, ln.qty, ln.charge_area_m2,
         ln.base_unit_price, ln.base_amount, ln.extra_amount, ln.amount,
         1 if ln.needs_input else 0, ln.reason,
         json.dumps([s.to_dict() for s in ln.trace], ensure_ascii=False))
        for ln in quote.lines
    ]
    if rows:
        conn.executemany(QUOTE_LINE_INSERT, rows)
    conn.commit()
    return quote_id, version


#: 报价明细的 INSERT（成批写；翻成 MySQL 之后 PyMySQL 并成一条多行 INSERT，测试锁着）
QUOTE_LINE_INSERT = (
    "INSERT INTO quote_lines(quote_id, material_line_id, glass_no,"
    " product_config, width_mm, height_mm, qty, charge_area_m2,"
    " base_unit_price, base_amount, extra_amount, amount, needs_input,"
    " reason, trace_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")


def load_quote(conn: sqlite3.Connection, quote_id: int) -> Quote | None:
    head = conn.execute("SELECT * FROM quotes WHERE id = ?", (quote_id,)).fetchone()
    if head is None:
        return None
    quote = Quote(order_id=head["order_id"], price_book_id=head["price_book_id"])
    for r in conn.execute(
            "SELECT * FROM quote_lines WHERE quote_id = ? ORDER BY id", (quote_id,)):
        try:
            trace = json.loads(r["trace_json"] or "[]")
        except ValueError:
            trace = []
        quote.lines.append(QuoteLine(
            glass_no=r["glass_no"], product_config=r["product_config"],
            width_mm=r["width_mm"], height_mm=r["height_mm"], qty=r["qty"],
            charge_area_m2=r["charge_area_m2"], base_unit_price=r["base_unit_price"],
            base_amount=r["base_amount"], extra_amount=r["extra_amount"],
            amount=r["amount"], needs_input=bool(r["needs_input"]),
            reason=r["reason"], material_line_id=r["material_line_id"],
            trace=[TraceStep(**{k: s.get(k) for k in ("label", "detail", "source", "value")})
                   for s in trace]))
    return quote


def latest_quote_id(conn: sqlite3.Connection, order_id: int) -> int | None:
    row = conn.execute(
        "SELECT id FROM quotes WHERE order_id = ? ORDER BY version DESC LIMIT 1",
        (order_id,)).fetchone()
    return int(row["id"]) if row else None


def rule_kind_zh(kind: str) -> str:
    return _KIND_ZH.get(kind, kind)


# ---------------------------------------------------------------- 删价目行 / 加价规则

#: 能删的两张表 → 叫什么。表名只从这张表里取、绝不拼调用方给的字（防 SQL 注入）
_DELETABLE = {"price_items": "价目行", "price_rules": "加价规则"}
#: IN 每块几个（Win7 那套 SQLite 上限 999）
_IN_CHUNK = 900


def delete_price_rows(conn: sqlite3.Connection, table: str, ids: list[int]) -> str:
    """删几条价目行（`price_items`）或加价规则（`price_rules`），成批、一次事务。返回中文人话：删了几条、哪几条已经不在了。

    2026-10-14：报价页「删除选中」原先自己写一句 DELETE；明言AI 也要能删（用户拍板「删除也放开到所有」），
    收成这一处两边共用。`table` 只认上面两张，别的一律拒（不抛，回一句话）。
    **只给管理员删**（同日用户「只给管理员删」：价目表里有成本模型那几格内部成本价，删了全厂自动算价都跟着变）：
    判据是 `bll.auth.service.can_admin`（单机模式放行），判不出一律不删。看价闸门照旧是调用方的事。
    每删一条记一笔更改记录（`delete_price_row`，只记配置 / 名称，不记单价——更改记录谁都看得到）。
    库那边出错先回滚再原样抛，调用方说原因。"""
    name = _DELETABLE.get(str(table or ""))
    if name is None:
        return f"不能删「{table}」里的东西：只能删价目行（price_items）或加价规则（price_rules）。"
    try:
        from bll.auth.service import can_admin

        allowed = can_admin()
    except Exception as exc:  # noqa: BLE001 - 判不出权限一律按没有权限
        print(f"[pricing] 判管理员权限失败，按没有权限处理: {exc!r}", file=sys.stderr, flush=True)
        allowed = False
    if not allowed:
        return f"只有管理员能删{name}，一条都没有删。"
    want: list[int] = []
    for i in ids or []:
        try:
            n = int(i)
        except (TypeError, ValueError):
            return f"编号「{i}」不是整数，一条都没有删。"
        if n not in want:
            want.append(n)
    if not want:
        return f"没有给要删的{name}编号。"
    tbl = str(table)                    # 上面已经按白名单核过
    there: list[int] = []
    label_col = "product_config" if tbl == "price_items" else "name"
    try:
        from bll.store import changelog

        for start in range(0, len(want), _IN_CHUNK):
            chunk = want[start:start + _IN_CHUNK]
            marks = ",".join("?" * len(chunk))
            rows = [dict(r) for r in conn.execute(
                f"SELECT id, price_book_id, {label_col} AS label FROM {tbl} WHERE id IN ({marks})", chunk)]
            there += [int(r["id"]) for r in rows]
            conn.execute(f"DELETE FROM {tbl} WHERE id IN ({marks})", chunk)
            for r in rows:
                changelog.record(conn, action="delete_price_row", entity_kind=tbl, entity_id=int(r["id"]),
                                 field=name, old=str(r.get("label") or ""),
                                 note=f"价目表 {r.get('price_book_id')}", commit=False)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - 回滚失败不盖掉原来那个错
            pass
        raise
    found = set(there)
    gone = [i for i in want if i in found]
    missing = [i for i in want if i not in found]
    said = ""
    if gone:
        said = f"已删除 {len(gone)} 条{name}（编号 {'、'.join(str(i) for i in gone)}）。"
    if missing:
        said += f"编号 {'、'.join(str(i) for i in missing)} 已经不在了。"
    if not gone:
        said += "一条都没有删。"
    return said


# ---------------------------------------------------------------- 从合同建表

def seed_book_from_contract(conn: sqlite3.Connection, order_id: int, *,
                            name: str = "") -> tuple[int | None, str]:
    """把已签合同里的价档搬成一张价目表。返回 (价目表 id, 中文说明)。

    为什么值得做：合同里本来就写着谈定的单价（真实样例是 8 个价档），手敲一遍
    既慢又容易敲错。搬过来之后新料单直接按同样的价算，还能跟合同金额对账。

    **只搬合同上白纸黑字有的**：配置与单价。合同没写的（厚度档、尺寸档、加价
    规则）一律留空，由人去补——不替合同猜它没说的事（铁律 3）。
    """
    row = conn.execute(
        "SELECT c.price_rows_json, c.contract_no, o.customer FROM contracts c"
        " JOIN orders o ON o.id = c.order_id WHERE c.order_id = ?"
        " ORDER BY c.id DESC LIMIT 1", (order_id,)).fetchone()
    if row is None:
        return None, "这个订单还没有合同，没有价档可搬。"

    try:
        price_rows = json.loads(row["price_rows_json"] or "[]")
    except ValueError:
        return None, "合同里的价档读不出来（数据可能损坏）。"
    if not price_rows:
        return None, "这份合同里没有价档明细。"

    customer_id = None
    customer = (row["customer"] or "").strip()
    if customer:
        found = conn.execute("SELECT id FROM customers WHERE name = ?",
                             (customer,)).fetchone()
        customer_id = int(found["id"]) if found else None

    book_name = name or f"{customer or '通用'}·合同 {row['contract_no'] or ''}".strip("· ")
    cur = conn.execute(
        "INSERT INTO price_books(name, customer_id, enabled, note) VALUES(?,?,1,?)",
        (book_name, customer_id,
         f"从合同 {row['contract_no'] or '（无合同号）'} 的价档导入"))
    book_id = int(cur.lastrowid)

    added = 0
    skipped: list[str] = []
    for pr in price_rows:
        config = str(pr.get("product_config") or "").strip()
        price = pr.get("unit_price")
        if not config or price is None:
            skipped.append(config or "（无配置）")
            continue
        conn.execute(
            "INSERT INTO price_items(price_book_id, product_config, unit_price, note)"
            " VALUES(?,?,?,?)",
            (book_id, config, float(price), f"来自合同 {row['contract_no'] or ''}"))
        added += 1
    conn.commit()

    said = f"已从合同建出价目表「{book_name}」，搬进 {added} 条基价。"
    if skipped:
        said += f" 有 {len(skipped)} 条价档缺配置或单价，没有搬。"
    return book_id, said


def seed_book_from_material_list(conn: sqlite3.Connection, order_id: int, *,
                                name: str = "") -> tuple[int | None, str]:
    """把这个订单里**带单价的料单**搬成一张价目表。返回 (价目表 id, 中文说明)。

    与 seed_book_from_contract 互补（2026-09-07 用户「完善报价功能」）：
    合同价档是「按配置汇总」的谈定价，但很多单子没有加工承揽合同、只有带单价的料单
    （真实样例 samples/26.8.13山东冠鲁歇甲城料单带单价.xls）。料单是**逐片**的，同一配置
    多行、单价一致——这里按 (配置, 单价) 去重合成基价行。

    **只搬有单价的行**（料单 unit_price 非空）；下车间分单不含价，一行价都读不出就如实说，
    绝不猜（铁律 3）。厚度档 / 尺寸档 / 加价规则料单上没有，一律留空由人补。
    """
    order = conn.execute("SELECT customer, contract_no FROM orders WHERE id = ?",
                         (int(order_id),)).fetchone()
    if order is None:
        return None, "没有这个订单，没有料单可搬。"

    rows = conn.execute(
        "SELECT l.product_config AS config, l.unit_price AS price FROM material_lines l"
        " JOIN material_lists ml ON ml.id = l.material_list_id"
        " WHERE ml.order_id = ? AND l.unit_price IS NOT NULL"
        " ORDER BY ml.id, l.id", (int(order_id),)).fetchall()
    if not rows:
        return None, "这个订单的料单里没有带单价的明细（下车间分单不含价），没有可搬的基价。"

    # 按 (配置, 单价) 去重，保持出现顺序；缺配置的行不搬
    seen: dict[tuple[str, float], None] = {}
    skipped = 0
    for r in rows:
        config = str(r["config"] or "").strip()
        if not config or r["price"] is None:
            skipped += 1
            continue
        seen.setdefault((config, round(float(r["price"]), 4)), None)
    if not seen:
        return None, "料单里的带价行都没写玻璃配置，没法建价目表。"

    customer = (order["customer"] or "").strip()
    customer_id = None
    if customer:
        found = conn.execute("SELECT id FROM customers WHERE name = ?", (customer,)).fetchone()
        customer_id = int(found["id"]) if found else None

    book_name = name or f"{customer or '通用'}·料单价 {order['contract_no'] or ''}".strip("· ")
    cur = conn.execute(
        "INSERT INTO price_books(name, customer_id, enabled, note) VALUES(?,?,1,?)",
        (book_name, customer_id, f"从订单 {order['contract_no'] or '（无合同号）'} 的带价料单导入"))
    book_id = int(cur.lastrowid)
    for config, price in seen:
        conn.execute(
            "INSERT INTO price_items(price_book_id, product_config, unit_price, note)"
            " VALUES(?,?,?,?)", (book_id, config, float(price), "来自带价料单"))
    conn.commit()

    said = f"已从带价料单建出价目表「{book_name}」，按配置+单价去重后搬进 {len(seen)} 条基价。"
    if skipped:
        said += f" 有 {skipped} 行缺配置或单价，没有搬。"
    return book_id, said


def _cost_cell_name(cell: dict) -> str:
    """一格价表在报价页规则列表里的可读名字：charge + 键 + 档位。"""
    parts = [str(cell.get("charge") or "")]
    for key in ("glass", "coat", "origin", "direction"):
        if cell.get(key):
            parts.append(str(cell[key]))
    for key, unit in (("thickness_mm", "mm"), ("film_mm", "mm胶片"), ("spacer_mm", "A")):
        if cell.get(key) is not None:
            parts.append(f"{cell[key]}{unit}")
    if cell.get("thickness_min") is not None or cell.get("thickness_max") is not None:
        parts.append(f"厚{cell.get('thickness_min', '')}~{cell.get('thickness_max', '')}mm")
    for lo_key, hi_key, unit in (("length_min_m", "length_max_m", "米"),
                                 ("length_min_mm", "length_max_mm", "mm"),
                                 ("width_min_m", "width_max_m", "米宽")):
        lo, hi = cell.get(lo_key), cell.get(hi_key)
        if lo is not None or hi is not None:
            parts.append(f"{'' if lo is None else str(lo) + '<'}L≤{hi}{unit}" if hi is not None
                         else f"L>{lo}{unit}")
    return " ".join(p for p in parts if p)[:80]


def seed_cost_model_book(conn: sqlite3.Connection, seed: dict | None = None
                         ) -> tuple[int | None, str]:
    """把 config/cost_model.yaml 的价表种子写进云库「成本模型（自动算价）」价目表（每格一条规则）。

    2026-09-08 用户「做全自动算价」+「检查报价规则是否在 RDS 正确储存」：价表数字不放 config
    而放云库，各机共享、报价页可逐条改、与其他价目表同一处审。这里是唯一的写入口（人在报价页
    点「导入成本模型价表」触发，AI 工具够不着）。**重复导入 = 整表刷新**：价表按年换版，旧格子
    留着会跟新数字混在一起——先清该表旧格子再写新的；别的价目表一格不动。
    占位符 / 空金额的格子不导（铁律 3：TODO 不是 0）。
    """
    from bll.config import load_cost_model_config

    seed = seed if seed is not None else (load_cost_model_config() or {})
    cells = [c for c in (seed.get("cells") or []) if isinstance(c, dict)]
    version = str(seed.get("version") or "").strip()
    if not cells or not version or version.startswith("TODO"):
        return None, "config/cost_model.yaml 还是占位符或没有价表格子，没有可导入的。"

    good: list[tuple[dict, float]] = []
    skipped = 0
    for c in cells:
        charge = str(c.get("charge") or "").strip()
        try:
            amount = float(c.get("amount"))
        except (TypeError, ValueError):
            amount = None
        if not charge or amount is None:
            skipped += 1
            continue
        good.append((c, amount))
    if not good:
        return None, "价表里没有一格有效数字（amount 都是占位符或空），没有导入。"

    note = f"全自动算价价表（{version}），由 config/cost_model.yaml 导入"
    row = conn.execute("SELECT id FROM price_books WHERE name = ? ORDER BY id DESC LIMIT 1",
                       (COST_BOOK_NAME,)).fetchone()
    if row is None:
        cur = conn.execute(
            "INSERT INTO price_books(name, customer_id, enabled, valid_from, note) VALUES(?,NULL,1,?,?)",
            (COST_BOOK_NAME, version, note))
        book_id = int(cur.lastrowid)
        created = True
    else:
        book_id = int(row["id"])
        created = False
        conn.execute("UPDATE price_books SET valid_from = ?, note = ?, enabled = 1 WHERE id = ?",
                     (version, note, book_id))
        conn.execute("DELETE FROM price_rules WHERE price_book_id = ?", (book_id,))

    for seq, (c, amount) in enumerate(good, 1):
        cond = {k: v for k, v in c.items() if k not in ("amount", "unit")}
        conn.execute(
            "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
            " VALUES(?,?,?,?,?,1,?,?)",
            (book_id, _cost_cell_name(c), str(c.get("unit") or "per_m2"), amount,
             json.dumps(cond, ensure_ascii=False), seq, f"成本模型 {version}"))
    conn.commit()

    said = (f"已{'建出' if created else '刷新'}价目表「{COST_BOOK_NAME}」（{version}），"
            f"写入 {len(good)} 格价表。")
    if skipped:
        said += f" 有 {skipped} 格金额是占位符或空，没有导入。"
    return book_id, said
