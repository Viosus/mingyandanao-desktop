"""搭一份报价的计算明细：输入（每一片）+ 公司数据（价目表、加价规则、成本模型）+ 本单改动 → Ledger。

一行（一片 / 一种同尺寸玻璃）的那棵子树：

    GL-01 小计            = 基价 + 附加费
      基价                = 计费面积 × 单价
        计费面积          = 数量 × 单片计费面积
          单片计费面积    = max(单片面积, 起算面积)          （有起算面积才有这一层）
            单片面积      = 宽 × 高 ÷ 1,000,000             （原件写了单片面积就用原件的）
        单价              价目表某一行 / 成本模型各层相加
      附加费              = 各条加价规则相加（打孔、延米磨边……）

整单：总报价 = 各行小计 + 整单项 - 让价，有整单起步价时再取 max(…, 起步价)。

舍入口径两种（`QuoteParams.rounding`）：
- **exact**（缺省，2026-10-21 拍板「照员工 Excel」）：面积不取整，金额 = 面积 × 单价，显示到分；
  合计 = 没取整的各行相加再五入到分，和逐行显示值相加差的那几分记成尾差（`Node.residual`）。
- **area_first**：面积先按位数五入、基价与小计先舍到分再往上加（老引擎的算法，也是按价档先把面积留两位再乘的那种合同的算法）。
两种都有真单据在用，所以是参数不是写死的；起算面积、步长进位两种口径都照算。

纯标准库。
"""

from __future__ import annotations

import datetime as _dt

from .version import CORE_VERSION
from .cost import COST_BOOK_NAME, build_unit_price, find_cell, has_charge
from .prices import in_force
from .fees import allowance, bent, build_fees
from .match import (
    book_in_force,
    has_condition,
    hole_count_from_remark,
    match_price_item,
    rule_applies,
)
from .model import Ledger, QuoteItem, QuoteParams, Source, Tables
from .num import D, MILLION, ceil_step, text
from .tree import Builder

#: 加价规则的算法与单位
RULE_UNIT = {"per_m2": "元/㎡", "per_piece": "元/片", "per_hole": "元/个", "per_notch": "元/个",
             "per_clamp": "元/个", "per_meter": "元/米", "percent_of_base": "%", "fixed": "元"}
RULE_KIND_ZH = {"per_m2": "按面积", "per_piece": "按片", "per_hole": "按孔", "per_notch": "按缺口",
                "per_clamp": "按门夹", "per_meter": "按延米", "percent_of_base": "按基价百分比", "fixed": "一口价"}
#: 加价规则的算法（数据驱动；加新算法要同时改这里与报价页的下拉）
RULE_KINDS = tuple(RULE_KIND_ZH)


def _book_label(book: dict | None) -> str:
    return str((book or {}).get("name") or "价目表")


def _item_line(item: QuoteItem, b: Builder, k: str) -> dict:
    """匹配价目表、判加价规则要用的那一行（字段名照料单）。本单改过的尺寸数量按改过的算。"""
    w = b.effective(f"{k}:width", item.width_mm)
    h = b.effective(f"{k}:height", item.height_mm)
    return {
        "product_config": item.config, "width_mm": None if w is None else float(w),
        "height_mm": None if h is None else float(h),
        "piece_area_m2": None if item.piece_area_m2 is None else float(b.effective(f"{k}:piece_area", item.piece_area_m2)),
        "remark": item.remark,
    }


def _status(item: QuoteItem, field: str, default: str = "原件") -> str:
    return str(item.status.get(field) or default)


def _build_item(b: Builder, item: QuoteItem, index: int, tables: Tables, params: QuoteParams,
                exact: bool, cost_steps_out: dict, warnings: list | None = None) -> str:
    k = f"item:{item.key}"
    label = item.label(index)
    src = item.source or Source("material_line", "", "")
    line = _item_line(item, b, k)

    # ---- 输入：数量、宽高、单片面积 ----
    qty = b.input(f"{k}:qty", "数量", item.qty, "片", status=_status(item, "qty"), source=src,
                  missing="料单这一行没写数量")
    if qty.value is not None and qty.value <= 0:
        qty.value, qty.missing = None, "料单这一行没写数量"
    # 原件只给了这一行的总面积、没给片数（2026-12-02，Word 询价单 / 旧报价单常见）：计费面积就用总面积
    by_total = item.total_area_m2 is not None and qty.value is None
    alw = allowance(tables.cost_cells, item.shape)
    if item.piece_area_m2 is not None and f"{k}:width" not in b.over and f"{k}:height" not in b.over:
        piece = b.input(f"{k}:piece_area", "单片面积", item.piece_area_m2, "㎡", status=_status(item, "area"),
                        source=src, places=4)
    else:
        width = b.input(f"{k}:width", "宽", item.width_mm, "mm", status=_status(item, "width"), source=src,
                        missing="料单这一行没有宽高也没有面积，算不出计费面积")
        height = b.input(f"{k}:height", "高", item.height_mm, "mm", status=_status(item, "height"), source=src,
                         missing="料单这一行没有宽高也没有面积，算不出计费面积")
        if alw is not None:
            # 计费尺寸加量（2025 价格表第 29 页：圆形直径 +60、平行四边形与直梯长边 +50、异形与三角形长宽各 +50）
            asrc = Source("cost_cell", f"price_rules#{alw.get('rule_id')}", f"价格表「{alw.get('shape')}加量」")
            la = b.param(f"cell:{alw.get('rule_id')}:long", f"{alw.get('shape')}长边加量", alw.get("long_add_mm") or 0,
                         "mm", source=asrc, vis="customer", edit="admin")
            sa = b.param(f"cell:{alw.get('rule_id')}:short", f"{alw.get('shape')}短边加量",
                         alw.get("short_add_mm") or 0, "mm", source=asrc, vis="customer", edit="admin")
            piece = b.calc(f"{k}:piece_area", "单片面积（按加量后的尺寸）", [width.key, height.key, la.key, sa.key],
                           op="custom",
                           fn=lambda v: (max(v[0], v[1]) + v[2]) * (min(v[0], v[1]) + v[3]) / MILLION,
                           formula="（长边 + 加量）×（短边 + 加量）÷ 1,000,000", unit="㎡", places=4)
            if piece.value is not None:
                lo, sh = max(width.value, height.value), min(width.value, height.value)
                piece.shown = (f"（{text(lo)} + {text(la.value)}）×（{text(sh)} + {text(sa.value)}）mm = "
                               f"{text(piece.value, 4)} ㎡")
            piece.note = f"{item.shape}按加量后的尺寸计面积"
        else:
            piece = b.calc(f"{k}:piece_area", "单片面积", [width.key, height.key], op="custom",
                           fn=lambda v: v[0] * v[1] / MILLION, formula="宽 × 高 ÷ 1,000,000", unit="㎡", places=4)
            if piece.value is not None:
                piece.shown = (f"{text(width.value)} × {text(height.value)} mm = {text(piece.value, 4)} ㎡")

    # ---- 单价：价目表 → 成本模型兜底 ----
    unit_key = f"{k}:unit_price"
    matched, why, others = match_price_item(tables.items, line)
    pct = params.max_discount_percent
    cost_steps: list = []
    manual = False          # 2026-12-04：有一片厚于「厚于多少交给人」→ 整行交给人（附加费不算，单价与小计由人填）
    if matched is not None:
        layer = "customer" if (tables.book or {}).get("customer_id") else "company"
        unit_price = matched.get("unit_price")
        floor = None
        if unit_price is not None:
            base_price = D(unit_price)
            floor = base_price * (1 - pct / 100) if pct is not None else base_price
        unit = b.param(unit_key, "单价", unit_price, "元/㎡",
                       source=Source("price_item", f"price_items#{matched.get('id')}",
                                     f"价目表「{_book_label(tables.book)}」编号 {matched.get('id')}"
                                     f"（{matched.get('product_config') or matched.get('config_pattern') or ''}）"),
                       vis="customer", edit="sales", layer=layer, places=2, floor=floor,
                       missing=f"价目表第 {matched.get('id')} 行没有填单价")
        if others:
            unit.flags.append("ambiguous")
            unit.note = ("同样对得上的还有编号 " + "、".join(str(o.get("id")) for o in others)
                         + "，取面积档最窄的这条")
    else:
        cost = None
        if tables.cost_cells is not None and tables.cost_params:
            cost = build_unit_price(b, unit_key, line, tables.cost_cells, tables.cost_params,
                                    supplier=params.raw_supplier, brands=params.brands,
                                    item_brands=(params.item_brands or {}).get(item.key))
        if cost is not None and cost.key:
            unit = b.nodes[unit_key]
            unit.vis = "customer"
            unit.places = 2
            # 底价按本厂缺省利润系数算出的单价定（2026-12-04：报价框把系数改大了，照样标「低于底价」）
            base = cost.base_at_default if cost.base_at_default is not None else unit.default
            if base is not None:
                unit.floor = base * (1 - pct / 100) if pct is not None else base
            if unit.default is not None and unit.floor is not None and unit.default < unit.floor                     and "below_floor" not in unit.flags:
                unit.flags.append("below_floor")
            cost_steps = cost.steps
        else:
            reason = why
            if cost is not None and cost.why:
                reason = f"{why}；成本模型也算不出：{cost.why}"
            if cost is not None and cost.manual:
                manual = True
                reason = cost.why
            if tables.book is None and not (tables.cost_cells and tables.cost_params):
                reason = "还没有可用的价目表，也没导入成本模型价表"
            unit = b.param(unit_key, "单价", None, "元/㎡", vis="customer", edit="sales", places=2,
                           source=Source("", "", ""), missing=reason)
            if others:
                unit.flags.append("ambiguous")
    if unit.value is not None and unit.floor is not None and unit.value < unit.floor and "below_floor" not in unit.flags:
        unit.flags.append("below_floor")

    # ---- 计费面积 ----
    min_area = None
    if matched is not None and matched.get("min_charge_m2") is not None:
        min_area = b.param(f"price_item:{matched.get('id')}:min_area", "起算面积", matched.get("min_charge_m2"),
                           "㎡/片", source=Source("price_item", f"price_items#{matched.get('id')}",
                                                 f"价目表「{_book_label(tables.book)}」编号 {matched.get('id')} 的最小计费面积"),
                           vis="customer", edit="admin", places=2)
    elif params.min_area_m2 is not None and params.min_area_m2 > 0:
        min_area = b.param("co:min_area", "起算面积", params.min_area_m2, "㎡/片",
                           source=Source("company", "company.yaml quote.min_area_m2", "本厂资料「起算面积」"),
                           vis="customer", edit="admin", places=2)
    charge_piece_key = piece.key
    if min_area is not None:
        cp = b.calc(f"{k}:charge_piece", "单片计费面积", [piece.key, min_area.key], op="max", unit="㎡", places=4)
        charge_piece_key = cp.key
    step = params.area_step_m2
    if step is not None and step > 0:
        st = b.param("co:area_step", "进位步长", step, "㎡", source=Source(
            "company", "rounding.area_step_m2", "报价口径「面积进位步长」"), vis="sales", edit="admin")
        stepped = b.calc(f"{k}:charge_piece_step", "单片计费面积（进位）", [charge_piece_key, st.key], op="custom",
                         fn=lambda v: ceil_step(v[0], v[1]), formula=f"不足 {text(step)} ㎡ 按 {text(step)} ㎡ 进位",
                         unit="㎡", places=4)
        charge_piece_key = stepped.key
    if by_total:
        total_in = b.input(f"{k}:total_area", "总面积", item.total_area_m2, "㎡", status=_status(item, "area"),
                           source=src, places=4)
        area = b.calc(f"{k}:area", "计费面积", [total_in.key], op="sum", unit="㎡",
                      places=4 if exact else params.area_decimals, quantize=not exact)
        area.note = "原件只写了这一行的总面积、没写片数"
        need_first = [total_in.key]
    else:
        area = b.calc(f"{k}:area", "计费面积", [charge_piece_key, qty.key], op="mul", unit="㎡",
                      places=4 if exact else params.area_decimals, quantize=not exact,
                      missing_from=[qty.key, piece.key])
        need_first = [qty.key, piece.key]

    # ---- 基价 ----
    base = b.calc(f"{k}:base", "基价", [area.key, unit.key], op="mul", unit="元", places=params.amount_decimals,
                  quantize=not exact, missing_from=need_first + [unit.key])

    # ---- 附加费（逐行加价规则）----
    extra_keys: list[str] = []
    if not manual:
        for rule in tables.rules:
            if str(rule.get("kind")) == "fixed" and not has_condition(rule):
                continue
            if not rule_applies(rule, line):
                continue
            extra_keys.append(_rule_node(b, k, rule, item, line, qty.key, area.key, base.key, src).key)
        # ---- 逐片加工费（2026-12-02，`fees.py`：打孔、开夹、倒圆角、异形边、飞边涂黑、粘副框、覆膜；2026-12-04 胶片拼接）----
        w_eff, h_eff = line.get("width_mm"), line.get("height_mm")
        length_m = max(w_eff, h_eff) / 1000.0 if w_eff and h_eff else None
        fo = build_fees(b, k, item, tables.cost_cells, qty_key=qty.key, area_key=area.key, length_m=length_m, src=src,
                        cost_params=tables.cost_params)
        extra_keys.extend(fo.keys)
        if warnings is not None:
            warnings.extend(fo.notes)
    parts = [base.key]
    if extra_keys:
        extras = b.calc(f"{k}:extras", "附加费", extra_keys, op="sum", unit="元", places=params.amount_decimals)
        parts.append(extras.key)
    # 整行交给人的那一行（2026-12-04）：小计也能由人直接填
    sub = b.calc(k, f"{label} 小计", parts, op="sum", unit="元", places=params.amount_decimals,
                 quantize=not exact, missing_from=need_first + [unit.key] + extra_keys,
                 source=src, overridable=manual, edit="sales" if manual else "")
    sub.note = item.config
    if manual:
        sub.flags.append("manual")
    if cost_steps:
        cost_steps_out[unit_key] = cost_steps
    return k


#: 成本模型价表里的逐片加工费 ↔ 老的加价规则里同一件事的算法：两边都有就会重复收（2026-12-02）
_OVERLAP = {"hole": ("per_hole", "打孔", "孔"), "hole_polished": ("per_hole", "打孔", "孔"),
            "clamp": ("per_clamp", "开夹", "门夹")}


def _overlap_warning(ledger: Ledger, tables: Tables) -> None:
    """价表里有了打孔 / 开夹费，加价规则里还留着按孔 / 按门夹计价的那几条：两边会各收一遍，说在明处（不替人删）。"""
    kinds = {str(r.get("kind")) for r in tables.rules or []}
    said = set()
    for charge, (kind, word, unit) in _OVERLAP.items():
        if word not in said and kind in kinds and has_charge(tables.cost_cells, charge):
            said.add(word)
            ledger.warnings.append(f"加价规则里有按{unit}计价的，价格表里也有{word}费，两边会各收一遍")


def _bend_arc(b: Builder, items: list[QuoteItem], tables: Tables) -> str:
    """整单的调弧费（2025 价格表第 5–6 页：调弧费 500 元/个）：有弯钢的行按不同的弯弧半径各收一次。

    价表里没有 `bend_arc` 这一格就不收（老价表）；有弯钢的行有一行没写半径，几个弧定不了——这一项算不出、合计跟着不给。"""
    cell = find_cell(tables.cost_cells or [], "bend_arc") if tables.cost_cells else None
    if cell is None:
        return ""
    bent_items = [it for it in items if bent(it)]
    if not bent_items:
        return ""
    src = Source("cost_cell", f"price_rules#{cell.get('rule_id')}", "价格表「调弧费」")
    price = b.param(f"cell:{cell.get('rule_id')}", "调弧费 单价", cell.get("amount"), "元/个", source=src,
                    vis="customer", edit="admin")
    unknown = [it.label(i) for i, it in enumerate(bent_items, 1) if it.bend_radius is None]
    if unknown:
        cnt = b.input("whole:bend_arc:count", "不同的弯弧个数", None, "个", status="缺", source=src,
                      missing="有弯钢的行没写弯弧半径（" + "、".join(unknown[:3]) + ("……" if len(unknown) > 3 else "")
                      + "），调弧费几个定不了")
    else:
        radii = sorted({it.bend_radius for it in bent_items})
        cnt = b.input("whole:bend_arc:count", "不同的弯弧个数", len(radii), "个", status="程序推", source=src)
        cnt.note = "半径 " + "、".join(f"R{text(r)}" for r in radii)
    node = b.calc("whole:bend_arc", "调弧费", [cnt.key, price.key], op="mul", unit="元", places=2, source=src)
    return node.key


def _rule_node(b: Builder, k: str, rule: dict, item: QuoteItem, line: dict, qty_key: str, area_key: str,
               base_key: str, src: Source):
    rid = rule.get("id")
    name = str(rule.get("name") or "加价")
    kind = str(rule.get("kind") or "")
    key = f"{k}:rule:{rid}"
    rsrc = Source("price_rule", f"price_rules#{rid}", f"加价规则「{name}」（{RULE_KIND_ZH.get(kind, kind)}）")
    amount = b.param(f"rule:{rid}:amount", f"{name} 单价" if kind != "percent_of_base" else f"{name} 比例",
                     rule.get("amount"), RULE_UNIT.get(kind, ""), source=rsrc, vis="customer", edit="admin",
                     missing=f"「{name}」这条规则没填金额")
    if amount.value is None:
        return b.calc(key, name, [amount.key], op="sum", unit="元", places=2, source=rsrc)

    if kind == "per_m2":
        return b.calc(key, name, [area_key, amount.key], op="mul", unit="元", places=2, source=rsrc)
    if kind == "per_piece":
        return b.calc(key, name, [qty_key, amount.key], op="mul", unit="元", places=2, source=rsrc)
    if kind == "per_hole":
        if item.holes is not None:
            holes = b.input(f"{k}:holes", "每片孔数", item.holes, "个", status=_status(item, "holes", "图纸"),
                            source=src)
        else:
            from_remark = hole_count_from_remark(line.get("remark") or "")
            holes = b.input(f"{k}:holes", "每片孔数", from_remark, "个", status="原件备注" if from_remark is not None else "缺",
                            source=src, missing=f"「{name}」按孔计价，但备注里读不出孔数")
        return b.calc(key, name, [holes.key, qty_key, amount.key], op="mul", unit="元", places=2, source=rsrc)
    if kind in ("per_notch", "per_clamp"):
        field, word = ("notches", "缺口") if kind == "per_notch" else ("clamps", "门夹")
        count = getattr(item, field)
        cnt = b.input(f"{k}:{field}", f"每片{word}数", count, "个",
                      status=_status(item, field, "图纸") if count is not None else "缺", source=src,
                      missing=f"「{name}」按{word}计价，但这一行没有{word}数")
        return b.calc(key, name, [cnt.key, qty_key, amount.key], op="mul", unit="元", places=2, source=rsrc)
    if kind == "per_meter":
        if item.perimeter_m is not None:
            per = b.input(f"{k}:perimeter", "每片周长", item.perimeter_m, "米", status=_status(item, "perimeter", "图纸"),
                          source=src, places=3)
        else:
            wk, hk = f"{k}:width", f"{k}:height"
            if wk not in b.nodes:
                b.input(wk, "宽", item.width_mm, "mm", status=_status(item, "width"), source=src)
                b.input(hk, "高", item.height_mm, "mm", status=_status(item, "height"), source=src)
            per = b.calc(f"{k}:perimeter", "每片周长", [wk, hk], op="custom",
                         fn=lambda v: 2 * (v[0] + v[1]) / 1000, formula="2 × (宽 + 高) ÷ 1000", unit="米", places=3,
                         missing=f"「{name}」按延米计价，但这一行没有宽高算不出周长")
        return b.calc(key, name, [per.key, qty_key, amount.key], op="mul", unit="元", places=2, source=rsrc)
    if kind == "percent_of_base":
        return b.calc(key, name, [base_key, amount.key], op="custom", fn=lambda v: v[0] * v[1] / 100,
                      formula=f"基价 × {name} 比例 ÷ 100", unit="元", places=2, source=rsrc,
                      missing=f"「{name}」按基价百分比计，但基价没算出来")
    if kind == "fixed":
        return b.calc(key, name, [amount.key], op="sum", unit="元", places=2, source=rsrc)
    node = b.param(key, name, None, "元", source=rsrc, missing=f"「{name}」的计价方式「{kind}」还不支持")
    return node


def build_ledger(items: list[QuoteItem], tables: Tables, params: QuoteParams | None = None, *,
                 overrides: dict | None = None, today: _dt.date | None = None) -> tuple[Ledger, dict]:
    """搭一份报价的计算明细。返回 (Ledger, 成本模型给老界面的逐句步骤 {单价节点 key: [...]})。

    `overrides`：本单改动，参数 / 输入 key → 新值（字符串或数都行）。没用上的 key（那一行已经删了）照旧忽略。
    `today`：判价目表有效期用（调用方给北京时间的今天；不给就不判）。
    """
    params = params or QuoteParams()
    exact = params.rounding != "area_first"
    b = Builder(overrides)
    cost_steps: dict = {}
    ledger = Ledger(policy="exact" if exact else "area_first", core_version=CORE_VERSION)

    # 价表格子按生效日期挑今天作数的那一份（2026-12-02，`prices.in_force`；today 不给就不筛）
    if today is not None and tables.cost_cells:
        tables = Tables(book=tables.book, items=tables.items, rules=tables.rules,
                        cost_cells=in_force(tables.cost_cells, today), cost_params=tables.cost_params)
    if today is not None and tables.book is not None and not book_in_force(tables.book, today):
        ledger.warnings.append(f"价目表「{_book_label(tables.book)}」不在有效期内，没有用")
        tables = Tables(book=None, items=[], rules=[], cost_cells=tables.cost_cells, cost_params=tables.cost_params)

    notes: list[str] = []
    for i, item in enumerate(items, 1):
        ledger.items.append(_build_item(b, item, i, tables, params, exact, cost_steps, notes))
    ledger.warnings.extend(dict.fromkeys(notes))
    _overlap_warning(ledger, tables)

    # ---- 整单项：没有条件的一口价规则、本单填的整单项 ----
    for rule in tables.rules:
        if str(rule.get("kind")) == "fixed" and not has_condition(rule) and rule.get("amount") is not None:
            rid = rule.get("id")
            n = b.param(f"rule:{rid}:amount", str(rule.get("name") or "整单加价"), rule.get("amount"), "元",
                        source=Source("price_rule", f"price_rules#{rid}", f"加价规则「{rule.get('name') or ''}」（整单一口价）"),
                        vis="customer", edit="admin", places=2)
            ledger.whole.append(n.key)
    arc = _bend_arc(b, items, tables)
    if arc:
        ledger.whole.append(arc)
    for w in params.whole_items:
        key = f"whole:{w.get('key') or w.get('name')}"
        n = b.param(key, str(w.get("name") or "整单项"), w.get("amount"), "元",
                    source=Source("manual", "", "本单填"), vis="customer", edit="sales", layer="quote", places=2)
        ledger.whole.append(n.key)
    args = list(ledger.items) + list(ledger.whole)
    if params.discount is not None or "discount" in b.over:
        d = b.param("discount", "让价", params.discount if params.discount is not None else 0, "元",
                    source=Source("manual", "", "本单填"), vis="customer", edit="sales", layer="quote", places=2)
        args.append("-" + d.key)

    n_missing = sum(1 for k in ledger.items if b.nodes[k].value is None)
    missing_text = f"有 {n_missing} 行算不出，合计暂不给出" if n_missing else ""
    if not ledger.items:
        missing_text = "没有可报价的明细"
    start = params.start_price
    if start is not None and start > 0:
        pre = b.calc("pre_total", "起步价前总价", args, op="sum", unit="元", places=params.amount_decimals,
                     quantize=not exact, formula="各行小计 + 整单项" + (" - 让价" if "discount" in b.nodes else ""),
                     missing=missing_text)
        sp = b.param("co:start_price", "整单起步价", start, "元",
                     source=Source("company", "company.yaml quote.start_price", "本厂资料「整单起步价」"),
                     vis="customer", edit="admin", places=2)
        root = b.calc("total", "总报价", [pre.key, sp.key], op="max", unit="元", places=params.amount_decimals,
                      quantize=True, missing=missing_text)
    else:
        root = b.calc("total", "总报价", args, op="sum", unit="元", places=params.amount_decimals, quantize=True,
                      formula=("各行小计" + (" + 整单项" if ledger.whole else "")
                               + (" - 让价" if "discount" in b.nodes else "")) if len(args) > 6 else None,
                      missing=missing_text)
    if not ledger.items:
        root.value = None
        root.missing = missing_text

    b.residuals()
    for node in b.nodes.values():
        if "below_floor" in node.flags:
            ledger.warnings.append(f"{_parent_label(b, node.key)}单价 {text(node.value, 2)} 低于底价 {text(node.floor, 2)}")
    ledger.nodes = _reachable(b, root.key)
    ledger.root = root.key
    return ledger, cost_steps


def _parent_label(b: Builder, unit_key: str) -> str:
    item_key = unit_key.rsplit(":", 1)[0]
    n = b.nodes.get(item_key)
    return (n.name.replace(" 小计", "") + " ") if n else ""


def _reachable(b: Builder, root: str) -> dict:
    """只留从总报价走得到的节点（成本模型算到一半没成留下的节点不存）。"""
    keep: dict = {}
    stack = [root]
    while stack:
        k = stack.pop()
        if k in keep or k not in b.nodes:
            continue
        node = b.nodes[k]
        keep[k] = node
        for a in node.args:
            stack.append(a[1:] if a.startswith("-") else a)
    # 保持原来的先后（界面按搭的顺序摆）
    return {k: n for k, n in b.nodes.items() if k in keep}


__all__ = ["build_ledger", "COST_BOOK_NAME", "RULE_KIND_ZH", "RULE_KINDS", "RULE_UNIT"]
