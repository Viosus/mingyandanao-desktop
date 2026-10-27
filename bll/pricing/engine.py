"""报价引擎：从库里取料单、价目表、成本模型、本厂资料，交给 `bll/quote_core` 搭计算明细；
再把计算明细摊成老界面认的 `Quote` / `QuoteLine` / `TraceStep`。

定位（2026-08-28 用户反馈第 12 条「需要专门有一个界面可以记录定价细节」；2026-10-21 起算法本身搬进
`bll/quote_core`，电脑版与销售服务端同一份——「每一块钱是怎么来的都说清楚，并且可调」）。

三条硬口径，一条都不能松：

1. **算不出就不猜价**（铁律 3）。没匹配到价目表行、读不出孔数、尺寸缺失——这一行的金额就是 `None`，
   标 `needs_input` 并写清缺什么。绝不用 0 顶替。一行算不出不影响别行照算，但**合计不给**。
2. **每一分钱可追溯**。完整的计算明细在 `Quote.ledger`（每个金额一个节点、点开到底）；`QuoteLine.trace`
   是给老界面「计算过程」的逐句，存进 `quote_lines.trace_json` 时**不带成本模型的内部层**（元/吨、取材率、
   利润系数只有内部核算看得到，2026-10-21 堵外泄）。
3. **纯 bll 零 Qt**（铁律 9），不碰界面权限——给谁看哪种看法是调用方的事（`quote_core.views`）。

舍入口径：`pricing.yaml` 的 `rounding.policy`——exact（缺省，照员工 Excel）或 area_first（面积先舍再乘，
老算法）。参数全在 config，不写死（铁律 4）。

料单取哪几份：这一单名下的**全部**料单，同一批玻璃的两种写法（带价版 + 提料分单）只留一份——判据就是
核对用的 `check.from_db.dedupe_material_views`（逐行「编号 + 宽 + 高 + 数量」的集合相同）。2026-10-21 之前
只挑一份，几栋楼几份不同料单的单子只报了其中一份。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace

from bll.config import load_pricing_config
from bll.numfmt import fmt_num
from bll.pricing.cost_model import COST_BOOK_NAME, is_cost_cell, load_cost_cells
from bll.quote_core import Ledger, QuoteItem, QuoteParams, Tables, build_ledger
from bll.quote_core import Source as QSource
from bll.quote_core.build import RULE_KIND_ZH, RULE_KINDS  # noqa: F401  （报价页与 AI 工具从这里取）
from bll.quote_core.match import book_in_force, has_condition
from bll.quote_core.match import match_price_item as _core_match
from bll.quote_core.num import D

_KIND_ZH = RULE_KIND_ZH


@dataclass
class TraceStep:
    """一步计算。`source` 指回它的依据（价目表某行 / 料单某字段 / 规则某条）。
    `internal`：成本模型的内部层（元/吨、利润系数…），只给管理员看、不存进 trace_json。"""

    label: str
    detail: str
    source: str = ""
    value: float | None = None
    internal: bool = False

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
    #: 计算明细里这一行小计节点的 key（新界面点一行展开那棵树用）
    ledger_key: str = ""

    def explain(self, *, internal: bool = True) -> str:
        """把计算链摊成中文人话（界面展开时显示）。`internal=False` 不摊成本模型的内部层。"""
        if self.needs_input:
            return f"这一行算不出价：{self.reason}"
        steps = [s for s in self.trace if internal or not s.internal]
        lines = [f"{i}. {s.label}：{s.detail}" for i, s in enumerate(steps, 1)]
        return "\n".join(lines) if lines else "没有留下计算过程。"


@dataclass
class Quote:
    order_id: int | None = None
    price_book_id: int | None = None
    lines: list[QuoteLine] = field(default_factory=list)
    #: 整单级加价（fixed 类规则、本单填的整单项、让价），也带留痕
    order_extras: list[TraceStep] = field(default_factory=list)
    #: 按哪一份料单报的（报了几份时是第一份；全部在 material_list_ids）
    material_list_id: int | None = None
    material_list_ids: list[int] = field(default_factory=list)
    #: 同一批玻璃的另一种写法丢掉了几份（带价版 + 分单只算一份）
    dropped_views: int = 0
    #: 完整的计算明细（2026-10-21）；手搓的 Quote（测试、老存档读回来）没有
    ledger: Ledger | None = None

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
        """合计。**有任何一行算不出就返回 None**——半截的合计会被当成真数拿去签合同。

        有计算明细时取明细里的总报价（照舍入口径算的那个，可能和逐行显示值相加差一两分，差的在明细里叫尾差）。"""
        if self.needs_input_lines:
            return None
        if self.ledger is not None:
            total = self.ledger.total
            return None if total is None else float(total)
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
            return f"共 {n} 行，其中 {len(bad)} 行算不出价（缺参数），合计暂不给出。"
        return f"共 {n} 行，合计面积 {_num(self.total_area_m2)} ㎡，合计金额 {_num(self.total_amount)} 元。"


# ---------------------------------------------------------------- 配置

def _cfg() -> dict:
    try:
        return load_pricing_config() or {}
    except Exception:  # noqa: BLE001 - 配置坏了用缺省，不让报价整个瘫掉
        return {}


def _num(value) -> str:
    """给人看的数字：去掉无意义的尾零，**但一位有效数字都不许丢**（写法是 `bll/numfmt.fmt_num`，4 位）。

    坑（2026-08-28）：原先用 `%g`，只保留 6 位有效数字——622384.45 显示成 622384。
    读不成数的字照原样印（空字串照原样印空），nan / inf 说「未提供」。
    """
    if isinstance(value, str) and not value:
        return value
    return fmt_num(value, 4) or "未提供"


def load_quote_params(*, discount=None, whole_items: list[dict] | None = None) -> QuoteParams:
    """报价口径：舍入取 pricing.yaml 的 `rounding`，起算面积 / 起步价 / 让价上限取本厂资料 `quote`。"""
    r = _cfg().get("rounding") or {}
    r = r if isinstance(r, dict) else {}
    policy = str(r.get("policy") or "exact").strip()

    def _int(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    try:
        from bll.company import quote_settings
        qs = quote_settings()
    except Exception as exc:  # noqa: BLE001 - 本厂资料读不出就当没配，报价照算
        print(f"[pricing] 本厂资料的报价口径读不出来：{exc!r}", file=sys.stderr, flush=True)
        qs = {}

    def _pos(key):
        value = D(qs.get(key))
        return value if value is not None and value > 0 else None
    pct = D(qs.get("max_discount_percent"))
    step = D(r.get("area_step_m2"))
    return QuoteParams(
        rounding="area_first" if policy == "area_first" else "exact",
        area_decimals=_int(r.get("area_decimals"), 2), amount_decimals=_int(r.get("amount_decimals"), 2),
        area_step_m2=step if step is not None and step > 0 else None,
        min_area_m2=_pos("min_area_m2"), start_price=_pos("start_price"),
        max_discount_percent=pct if pct is not None else None,
        whole_items=list(whole_items or []), discount=D(discount),
    )


# ---------------------------------------------------------------- 取数

def load_price_book(conn: sqlite3.Connection, price_book_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, name, customer_id, valid_from, valid_to, enabled, note"
        " FROM price_books WHERE id = ?", (price_book_id,)).fetchone()
    return dict(row) if row else None


def _today():
    try:
        from bll import clock
        return clock.now().date()
    except Exception:  # noqa: BLE001 - 时钟读不出就不判有效期
        return None


def pick_price_book(conn: sqlite3.Connection, *, customer_id: int | None = None,
                    order_id: int | None = None) -> dict | None:
    """挑一张适用的价目表：客户专属优先，其次通用；都没有返回 None（如实说没有）。

    还没生效 / 已经过期的不挑（`valid_from` / `valid_to` 写成日子的才判；成本模型那本写的是版本号，不当日子）。
    **一行基价、一条加价规则都没有的空表不挑**（2026-10-27）：原先挑的是最新那一本，于是在价目表那一组点一下「新建空表」，
    这本空表立刻顶掉原来那本有价的表，每一条都退去成本模型或算不出、一句话都不说（网页版第 6 期在沙箱里撞到，电脑版一样）。
    空表填上第一行之后照旧按「最新那一本」挑。
    """
    if customer_id is None and order_id is not None:
        row = conn.execute(
            "SELECT c.id FROM orders o JOIN customers c ON c.name = o.customer"
            " WHERE o.id = ?", (order_id,)).fetchone()
        customer_id = int(row["id"]) if row else None
    today = _today()

    def has_anything(book_id) -> bool:
        return (conn.execute("SELECT 1 FROM price_items WHERE price_book_id = ? LIMIT 1", (book_id,)).fetchone()
                is not None
                or conn.execute("SELECT 1 FROM price_rules WHERE price_book_id = ? AND enabled = 1 LIMIT 1",
                                (book_id,)).fetchone() is not None)

    def first_in_force(rows) -> dict | None:
        for r in rows:
            book = dict(r)
            if (today is None or book_in_force(book, today)) and has_anything(book["id"]):
                return book
        return None

    if customer_id is not None:
        got = first_in_force(conn.execute(
            "SELECT * FROM price_books WHERE enabled = 1 AND customer_id = ? ORDER BY id DESC", (customer_id,)))
        if got is not None:
            return got
    # 成本模型那本不是拿来直接报价的表（它只有价表格子），挑通用表时跳过它（2026-09-08）
    return first_in_force(conn.execute(
        "SELECT * FROM price_books WHERE enabled = 1 AND customer_id IS NULL AND name <> ?"
        " ORDER BY id DESC", (COST_BOOK_NAME,)))


def _items(conn: sqlite3.Connection, book_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM price_items WHERE price_book_id = ? ORDER BY id", (book_id,))]


def _rules(conn: sqlite3.Connection, book_id: int) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM price_rules WHERE price_book_id = ? AND enabled = 1"
        " ORDER BY seq, id", (book_id,))]
    # 成本模型的价表格子（condition_json 带 charge）只由成本模型消费，不进逐行加价（2026-09-08）
    return [r for r in rows if not is_cost_cell(r)]


def load_tables(conn: sqlite3.Connection, *, order_id: int | None = None, price_book_id: int | None = None,
                customer_id: int | None = None) -> Tables:
    """报价用到的公司数据。价目表给了编号就用它，没给就按客户 / 订单挑。"""
    book = (load_price_book(conn, price_book_id) if price_book_id
            else pick_price_book(conn, order_id=order_id, customer_id=customer_id))
    cfg = _cfg()
    cost_params = cfg.get("cost_model") if isinstance(cfg.get("cost_model"), dict) else None
    cost_cells = None
    if cost_params and cost_params.get("enabled", True):
        cost_cells = load_cost_cells(conn) or None
    if book is None and cost_cells:
        # 没有普通价目表但成本模型能用：全部行走自动算价
        return Tables(book={"id": None, "name": COST_BOOK_NAME}, items=[], rules=[],
                      cost_cells=cost_cells, cost_params=cost_params)
    if book is None:
        return Tables(book=None, cost_cells=None, cost_params=cost_params)
    return Tables(book=book, items=_items(conn, int(book["id"])), rules=_rules(conn, int(book["id"])),
                  cost_cells=cost_cells, cost_params=cost_params)


# ---------------------------------------------------------------- 匹配（老接口）

def match_price_item(items: list[dict], line: dict) -> tuple[dict | None, str]:
    """给一条料单行找价目表基价行。返回 (命中行, 没命中时的中文原因)。算法在 `quote_core.match`。"""
    hit, why, _others = _core_match(items, line)
    return hit, why


# ---------------------------------------------------------------- 料单 → 输入

def pick_material_list(conn: sqlite3.Connection, order_id: int | None = None) -> int | None:
    """挑一份料单：带价版优先，其次最新的一份。

    报价从 2026-10-21 起用 `material_lists_for_quote`（全部料单、同一批的两种写法只留一份）；这个函数留给
    只要一份的地方（生成编号图：那条路没有订单上下文，也不能把两个视图的玻璃各画一遍，2026-08-29 的 B6）。
    """
    if order_id is None:
        row = conn.execute(
            "SELECT id FROM material_lists ORDER BY has_price DESC, id DESC LIMIT 1").fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM material_lists WHERE order_id = ?"
            " ORDER BY has_price DESC, id DESC LIMIT 1", (order_id,)).fetchone()
    return int(row["id"]) if row else None


_LINE_SQL = ("SELECT ml.id, ml.material_list_id, ml.seq, ml.glass_no, ml.product_config, ml.width_mm,"
             " ml.height_mm, ml.qty, ml.piece_area_m2, ml.total_area_m2, ml.remark"
             " FROM material_lines ml WHERE ml.material_list_id IN ({marks}) ORDER BY ml.material_list_id, ml.id")


def material_lists_for_quote(conn: sqlite3.Connection, order_id: int) -> tuple[list[int], int, list[dict]]:
    """这一单报价用哪几份料单：(料单编号, 丢掉了几份另一种写法, 全部明细行)。

    判据同核对：`check.from_db.dedupe_material_views`（逐行「编号 + 宽 + 高 + 数量」的集合相同就是同一批，
    带价版优先留）。认不出编号的料单照单收。
    """
    heads = [dict(r) for r in conn.execute(
        "SELECT id, has_price FROM material_lists WHERE order_id = ? ORDER BY id", (int(order_id),))]
    if not heads:
        return [], 0, []
    ids = [int(h["id"]) for h in heads]
    rows = [dict(r) for r in conn.execute(_LINE_SQL.format(marks=",".join("?" * len(ids))), ids)]
    by_list: dict[int, list[dict]] = {i: [] for i in ids}
    for r in rows:
        by_list[int(r["material_list_id"])].append(r)
    views = [SimpleNamespace(id=int(h["id"]), has_price=bool(h["has_price"]),
                             sheets=[SimpleNamespace(lines=[SimpleNamespace(
                                 glass_no=str(r.get("glass_no") or ""), width_mm=r.get("width_mm"),
                                 height_mm=r.get("height_mm"), qty=r.get("qty")) for r in by_list[int(h["id"])]])])
             for h in heads]
    from bll.check.from_db import dedupe_material_views
    kept, dropped = dedupe_material_views(views)
    keep_ids = sorted(int(v.id) for v in kept)
    lines = [r for r in rows if int(r["material_list_id"]) in keep_ids]
    return keep_ids, dropped, lines


def items_from_lines(lines: list[dict], *, prefer_given_area: bool = False) -> list[QuoteItem]:
    """料单明细行 → 报价输入。宽高都在时面积按宽 × 高算（照员工 Excel）；`prefer_given_area`（area_first 口径）
    时原件写了单片面积就用原件的（老算法）。"""
    out: list[QuoteItem] = []
    for r in lines:
        w, h = D(r.get("width_mm")), D(r.get("height_mm"))
        given = D(r.get("piece_area_m2"))
        use_given = given is not None and (prefer_given_area or w is None or h is None)
        qty = r.get("qty")
        try:
            qty = int(qty) if qty is not None else None
        except (TypeError, ValueError):
            qty = None
        seq = r.get("seq")
        out.append(QuoteItem(
            key=f"L{r.get('id')}", glass_no=str(r.get("glass_no") or ""),
            config=str(r.get("product_config") or ""), width_mm=w, height_mm=h, qty=qty or None,
            piece_area_m2=given if use_given else None, remark=str(r.get("remark") or ""),
            source=QSource("material_line", f"material_lines#{r.get('id')}",
                           f"料单第 {seq} 行" if seq else f"料单明细 {r.get('id')}"),
            material_line_id=r.get("id")))
    return out


# ---------------------------------------------------------------- 主流程

def ledger_for_order(conn: sqlite3.Connection, order_id: int, *, price_book_id: int | None = None,
                     material_list_id: int | None = None, overrides: dict | None = None,
                     params: QuoteParams | None = None) -> tuple[Ledger, dict, dict]:
    """给一个订单搭计算明细（纯计算不落库）。返回 (Ledger, 成本模型逐句, 取了什么 meta)。"""
    params = params or load_quote_params()
    if material_list_id is not None:
        ids, dropped = [int(material_list_id)], 0
        lines = [dict(r) for r in conn.execute(_LINE_SQL.format(marks="?"), (int(material_list_id),))]
    else:
        ids, dropped, lines = material_lists_for_quote(conn, order_id)
    tables = load_tables(conn, order_id=order_id, price_book_id=price_book_id)
    items = items_from_lines(lines, prefer_given_area=params.rounding == "area_first")
    ledger, steps = build_ledger(items, tables, params, overrides=overrides, today=_today())
    meta = {"book": tables.book, "material_list_ids": ids, "dropped": dropped, "items": items, "tables": tables}
    return ledger, steps, meta


def quote_for_order(conn: sqlite3.Connection, order_id: int, *,
                    price_book_id: int | None = None,
                    material_list_id: int | None = None,
                    overrides: dict | None = None) -> Quote:
    """给一个订单算报价（**纯计算不落库**，要存调 save_quote）。

    `material_list_id` 不给时取这一单全部料单（同一批的两种写法只留一份，见 `material_lists_for_quote`）。
    """
    ledger, steps, meta = ledger_for_order(conn, order_id, price_book_id=price_book_id,
                                           material_list_id=material_list_id, overrides=overrides)
    return quote_from_ledger(ledger, steps, meta, order_id=order_id)


def quote_from_ledger(ledger: Ledger, steps: dict, meta: dict, *, order_id: int | None = None) -> Quote:
    """计算明细 → 老界面认的 Quote（每行一条 QuoteLine，逐句 trace）。"""
    book = meta.get("book") or {}
    ids = list(meta.get("material_list_ids") or [])
    quote = Quote(order_id=order_id, price_book_id=book.get("id"), ledger=ledger,
                  material_list_id=ids[0] if ids else None, material_list_ids=ids,
                  dropped_views=int(meta.get("dropped") or 0))
    items: list[QuoteItem] = list(meta.get("items") or [])
    rules = {int(r["id"]): r for r in (meta.get("tables").rules if meta.get("tables") else []) if r.get("id") is not None}
    for item, key in zip(items, ledger.items):
        quote.lines.append(_legacy_line(ledger, key, item, steps, book, rules))
    for wk in ledger.whole:
        n = ledger.nodes[wk]
        src = n.source.ref if n.source else ""
        detail = (f"一口价 {_num(_f(n.value))} 元（整单一次）" if src.startswith("price_rules#")
                  else f"{_num(_f(n.value))} 元（本单填）")
        quote.order_extras.append(TraceStep(n.name, detail, source=src, value=_f(n.display())))
    if "discount" in ledger.nodes:
        n = ledger.nodes["discount"]
        quote.order_extras.append(TraceStep("让价", f"减 {_num(_f(n.value))} 元（本单填）",
                                            value=None if n.value is None else -float(n.display())))
    return quote


def _f(value) -> float | None:
    return None if value is None else float(value)


def _legacy_line(ledger: Ledger, key: str, item: QuoteItem, steps: dict, book: dict, rules: dict) -> QuoteLine:
    nodes = ledger.nodes
    sub = nodes[key]
    area = nodes.get(f"{key}:area")
    unit = nodes.get(f"{key}:unit_price")
    base = nodes.get(f"{key}:base")
    extras = nodes.get(f"{key}:extras")
    line = QuoteLine(
        glass_no=item.glass_no, product_config=item.config,
        width_mm=_f(item.width_mm), height_mm=_f(item.height_mm), qty=item.qty,
        material_line_id=item.material_line_id, ledger_key=key)
    if sub.value is None:
        line.needs_input = True
        line.reason = sub.missing
        return line
    line.charge_area_m2 = _f(area.display()) if area is not None else None
    line.base_unit_price = _f(unit.value) if unit is not None else None
    line.base_amount = _f(base.display()) if base is not None else None
    line.extra_amount = _f(extras.display()) if extras is not None else 0.0
    line.amount = _f(sub.display())

    for label, detail, source, value in steps.get(f"{key}:unit_price", []):
        line.trace.append(TraceStep(label, detail, source=source, value=_f(value), internal=True))
    qty = item.qty
    cp = nodes.get(f"{key}:charge_piece")
    piece = nodes.get(f"{key}:piece_area")
    if cp is not None and piece is not None and piece.value is not None and cp.value is not None and cp.value > piece.value:
        mn = nodes[cp.args[1]]
        line.trace.append(TraceStep(
            "最小计费面积", f"实际单片 {_num(round(float(piece.value), 4))} ㎡ 不足 {_num(_f(mn.value))} ㎡，"
            f"按 {_num(_f(mn.value))} ㎡ 计", source=mn.source.ref if mn.source else ""))
    per_piece = (cp or piece)
    pp = _f(per_piece.value) if per_piece is not None else None
    line.trace.append(TraceStep(
        "计费面积", f"{_num(round(pp, 4) if pp is not None else None)} ㎡/片 × {qty} 片 = {_num(line.charge_area_m2)} ㎡",
        source=item.source.ref if item.source else "", value=line.charge_area_m2))
    from_book = unit is not None and unit.source is not None and unit.source.kind == "price_item"
    if from_book:
        base_source = f"{unit.source.ref}（{book.get('name') or '价目表'}）"
    else:
        base_source = f"成本模型自动算价（{COST_BOOK_NAME}）"
    if unit is not None and "overridden" in unit.flags:
        base_source += f"；本单改价，原价 {_num(_f(unit.default))} 元/㎡"
    whence = "" if from_book else "（成本模型算的）"
    line.trace.append(TraceStep(
        "基价", f"{_num(line.base_unit_price)} 元/㎡{whence} × {_num(line.charge_area_m2)} ㎡ = {_num(line.base_amount)} 元",
        source=base_source, value=line.base_amount))

    for a in (extras.args if extras is not None else []):
        rn = nodes[a]
        rid = int(a.rsplit(":", 1)[1]) if a.rsplit(":", 1)[1].isdigit() else None
        rule = rules.get(rid, {}) if rid is not None else {}
        line.trace.append(TraceStep(rn.name, _rule_detail(nodes, key, rule, rn, qty, line),
                                    source=rn.source.ref if rn.source else "", value=_f(rn.display())))
    line.trace.append(TraceStep(
        "小计", f"基价 {_num(line.base_amount)} 元 + 加价 {_num(line.extra_amount)} 元 = {_num(line.amount)} 元",
        value=line.amount))
    return line


def _rule_detail(nodes: dict, key: str, rule: dict, rn, qty, line: QuoteLine) -> str:
    kind = str(rule.get("kind") or "")
    amount = _f(D(rule.get("amount")))
    v = _num(_f(rn.display()))
    if kind == "per_m2":
        return f"{_num(amount)} 元/㎡ × {_num(line.charge_area_m2)} ㎡ = {v} 元"
    if kind == "per_piece":
        return f"{_num(amount)} 元/片 × {qty} 片 = {v} 元"
    if kind == "per_hole":
        holes = nodes.get(f"{key}:holes")
        return f"{_num(amount)} 元/孔 × {_num(_f(holes.value) if holes else None)} 孔 × {qty} 片 = {v} 元"
    if kind in ("per_notch", "per_clamp"):
        word, field = ("缺口", "notches") if kind == "per_notch" else ("门夹", "clamps")
        cnt = nodes.get(f"{key}:{field}")
        return f"{_num(amount)} 元/个 × {_num(_f(cnt.value) if cnt else None)} 个{word} × {qty} 片 = {v} 元"
    if kind == "per_meter":
        per = nodes.get(f"{key}:perimeter")
        pm = _f(per.value) if per is not None else None
        return f"{_num(amount)} 元/米 × {_num(round(pm, 3) if pm is not None else None)} 米 × {qty} 片 = {v} 元"
    if kind == "percent_of_base":
        return f"基价 {_num(line.base_amount)} 元 × {_num(amount)}% = {v} 元"
    if kind == "fixed":
        return f"一口价 {_num(amount)} 元"
    return rn.shown


def _has_condition(rule: dict) -> bool:
    return has_condition(rule)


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
         json.dumps([s.to_dict() for s in ln.trace if not s.internal], ensure_ascii=False))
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
        "SELECT c.price_rows_json, o.order_no, o.customer, o.project_name FROM contracts c"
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

    # 2026-10-23：一单只认订单号（纸面合同号不再读）；没号的价目表名只写客户
    from bll.store.order_ops import order_said

    no = str(row["order_no"] or "").strip()
    book_name = name or f"{customer or '通用'}·合同 {no}".strip("· ")
    cur = conn.execute(
        "INSERT INTO price_books(name, customer_id, enabled, note) VALUES(?,?,1,?)",
        (book_name, customer_id, f"从{order_said(dict(row))}的合同价档导入"))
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
            (book_id, config, float(price), f"来自合同（订单号 {no}）" if no else "来自合同"))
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
    order = conn.execute("SELECT customer, project_name, order_no FROM orders WHERE id = ?",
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

    from bll.store.order_ops import order_said

    book_name = name or f"{customer or '通用'}·料单价 {str(order['order_no'] or '').strip()}".strip("· ")
    cur = conn.execute(
        "INSERT INTO price_books(name, customer_id, enabled, note) VALUES(?,?,1,?)",
        (book_name, customer_id, f"从{order_said(dict(order))}的带价料单导入"))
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
