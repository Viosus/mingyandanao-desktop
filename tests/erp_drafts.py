"""测试造待录入单用（2026-12-09 从 `bll/erp_entry.draft_from_form` 挪来）。

原先整理页「录入 ERP…」把填好的合同 / 订单收成一份待录入单交给 ERP 助手插件，产品代码里就是这个函数；插件 2026-12-08
全部电脑卸载弃用、12-09 那一路删了，生产代码再没人调它。ERP 直连录入的几份用例还拿它造「填好的合同」那种草稿
（键同 `bll/erp_entry.py` 文件头），就搬到这里，逐字照旧。
"""

from __future__ import annotations

from bll.numfmt import fmt_num

#: 逐片一行里带过去的键（与 `FormResult.data["items"]` 同名）
ITEM_KEYS = ("glass_no", "product_config", "width_mm", "height_mm", "qty", "area_m2", "unit_price", "amount")
#: 其中是数的那几格（写成给人看的数：去浮点噪声、不拖「.0」）
_ITEM_NUMBERS = frozenset({"width_mm", "height_mm", "qty", "area_m2", "unit_price", "amount"})
_HEAD_KEYS = ("customer", "project_name", "salesman", "order_date", "delivery_date")
#: 附加计费一行里带过去的键（与 `FormResult.data["contract_extras"]` 同名）
EXTRA_KEYS = ("name", "qty", "unit", "unit_price", "amount")
_EXTRA_NUMBERS = frozenset({"qty", "unit_price", "amount"})
#: 合计与定金余款（单据上印的那几个数）
TOTAL_KEYS = ("total_qty", "total_area", "total_amount", "deposit", "balance")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _n(value) -> str:
    """一个数照给人看的写法（`fmt_num`）：1200.0 → 1200、None → 空串；读不成数的原样（去首尾空白）。"""
    return _s(fmt_num(value)) if value is not None else ""


def _lines(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [x for x in (_s(v) for v in value) if x]
    return [x for x in (_s(v) for v in _s(value).splitlines()) if x]


def draft_from_form(data: dict, *, layout_key: str, source_file: str = "", customer_no: str = "",
                    salesman: str = "", values: dict | None = None) -> dict:
    """把填好的单据（`data` 表体与合计、`values` 模板上那几格）收成一份待录入单（纯函数）。值原样取、缺的空着，一个数不补。
    `customer_no` / `salesman` 是调用方另查来的；`data` 里有同名格时 `data` 的优先，
    业务员先看单据上「业务经理」那一格（`values["salesman"]`）。数字写成给人看的样子（`fmt_num`）。"""
    data = dict(data or {})
    values = dict(values or {})
    draft: dict = {"status": "pending", "layout": _s(layout_key), "source_file": _s(source_file)}
    for key in _HEAD_KEYS:
        draft[key] = _s(data.get(key)) or (_s(values.get(key)) if key != "salesman" else "")
    if not draft["salesman"]:
        draft["salesman"] = _s(values.get("salesman")) or _s(salesman)
    draft["delivery_mode"] = _s(values.get("delivery_mode"))
    draft["customer_no"] = _s(data.get("customer_no")) or _s(customer_no)
    for key in ("customer_rep", "customer_tel"):        # 需方代表人、电话：ERP 里新建客户时预填（2026-11-18）
        value = _s(data.get(key)) or _s(values.get(key))
        if value:
            draft[key] = value
    draft["requirements"] = _lines(data.get("requirements") or values.get("requirements"))
    items = []
    for row in data.get("items") or []:
        if not isinstance(row, dict):
            continue
        item = {key: (_n(row.get(key)) if key in _ITEM_NUMBERS else _s(row.get(key))) for key in ITEM_KEYS}
        if any(item.values()):
            items.append(item)
    draft["items"] = items
    extras = []
    for row in data.get("contract_extras") or []:
        if not isinstance(row, dict):
            continue
        extra = {key: (_n(row.get(key)) if key in _EXTRA_NUMBERS else _s(row.get(key))) for key in EXTRA_KEYS}
        if any(extra.values()):
            extras.append(extra)
    draft["contract_extras"] = extras
    for key in TOTAL_KEYS:
        draft[key] = _n(data.get(key))
    return draft
