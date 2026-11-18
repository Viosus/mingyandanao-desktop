"""员工开好的成品合同（资源页「已制合同」那一格）读成一份待录入单，好录进 ERP（2026-11-18）。

读法借规则学习那一份（`bll/rules/contract_diff.read_contract`：加工承揽合同 .xls / .xlsx、厂里合同另存成的 PDF），
这里只把它读出来的东西换成待录入单的形状（同 `bll/erp_entry.draft_from_form` 交出的那几个键）。一个数不编：
读不出的格空着；没读出逐片明细就不录（ERP 订单的明细就是逐片）。编号那一格下面一行写着弯钢半径的只取第一行。
"""

from __future__ import annotations

from pathlib import Path

from bll.numfmt import fmt_num


def _n(value) -> str:
    return str(fmt_num(value)) if value is not None else ""


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def draft_from_file(path, name: str = "") -> tuple[dict | None, str]:
    """(待录入单, "") 或 (None, 一句为什么没读成)。永不抛。"""
    from bll.rules.contract_diff import read_contract

    shown = name or Path(str(path)).name
    doc = read_contract(path, shown)
    if not doc.ok:
        return None, "；".join(n.rstrip("。") for n in doc.notes) + "。" if doc.notes else f"「{shown}」读不出来。"
    if not doc.pieces:
        return None, f"「{shown}」里没读出逐片明细，没有录进 ERP。"
    head = doc.head
    items = []
    for piece in doc.pieces:
        items.append({"glass_no": _s(piece.glass_no).splitlines()[0].strip() if _s(piece.glass_no) else "",
                      "product_config": _s(piece.product), "width_mm": _n(piece.width), "height_mm": _n(piece.height),
                      "qty": _n(piece.qty), "area_m2": _n(piece.area), "unit_price": _n(piece.unit_price),
                      "amount": _n(piece.amount)})
    extras = [{"name": _s(e.get("name")), "qty": _n(e.get("qty")), "unit": _s(e.get("unit")),
               "unit_price": _n(e.get("unit_price")), "amount": _n(e.get("amount"))} for e in doc.extras]
    totals = doc.totals or {}
    draft = {
        "status": "pending", "layout": "contract", "source_file": shown,
        "customer": _s(head.get("customer")), "customer_no": "", "project_name": _s(head.get("project_name")),
        "salesman": "", "order_date": _s(head.get("order_date")), "delivery_date": _s(head.get("delivery_date")),
        "delivery_mode": _s(head.get("pickup_method")), "requirements": list(doc.requirements),
        "items": items, "contract_extras": extras,
        "total_qty": _n(totals.get("合计数量")), "total_area": _n(totals.get("合计面积")),
        "total_amount": _n(totals.get("合计金额")), "deposit": _n(totals.get("预付定金")),
        "balance": _n(totals.get("应结算货款")),
    }
    return draft, ""
