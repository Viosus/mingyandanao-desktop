"""明言AI「ERP」那一组工具：读公司 ERP 里的单子、按 ERP 的单汇总返利、出一张返利审批表（2026-12-14）。

由来：用户 2026-12-14「很多erp里面的信息不知道能不能读到，今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，
没有成功。」明言AI 原先读不了 ERP。四个工具（登记在 `bll/ai/tools.py` 的 `erp` 组）：
- `erp_orders`（只读）：按客户 + 日期范围（单据日期 / 交货日期 / 审核日期）、只按日期范围、或按订单号列 ERP 里的订单表头；
- `erp_order_lines`（只读）：几单的明细（产品、楼层编号、宽高数量、面积、单价、销售合同价、返利平方单价、挂的销售合同、加工要求）；
- `erp_rebate`（只读）：照 ERP 的单汇总返利（每一单、合计、返利单价对不上 / 空着的行，`bll/erp_rebate.py`）；
- `erp_rebate_file`（只产一份文件，不弹卡）：同一份出成**一张**返利审批表（用户同日拍板「所有单并成一张表」），放进对话、不登记进库。

口径
----
- 读法、判据全在 `bll/erp_api/orders_read.py` 与 `bll/erp_rebate.py`，这里只拼参数、开会话、交回字。
- 用这个人自己存在这台电脑上的 ERP 账号（`session.open_session`，同录进 ERP）；没存、连不上照 `ErpError.said` 说原因。
- `needs_db=False`（不碰公司库）；`needs_data="erp"`（`bll/ai/company_data`：只在电脑版、本厂资料配了 ERP 地址时摆）；
  组归 `features.GROUP_FEATURES["erp"]`（用不了 ERP 那一项的岗位不给）。
- 带价：`erp_orders` / `erp_order_lines` 没有看价权限时金额、单价、返利单价一格不交（`tools.price_allowed`）；
  返利两个工具整个拦（`erp_rebate.gate`，同 `rebate_summary`：`orders.rebate` + 看价权限），拦了一个请求都不发给 ERP。
- 工具面没有 path 参数。
"""

from __future__ import annotations

import json

#: 一次交给模型最多几单表头 / 几行明细（多了写个数；`fit_messages` 另有兜底）
MAX_HEADS = 300
MAX_LINES = 1500
#: `erp_order_lines` 一次最多读几单
MAX_LINE_ORDERS = 20

_DATE_TYPE_PROP = {"type": "string", "enum": ["单据日期", "交货日期", "审核日期"],
                   "description": "since / until 按哪一种日期筛（缺省单据日期，就是下单那一天）"}

#: `erp_orders` / `erp_rebate` / `erp_rebate_file` 共用的参数
PROPS = {
    "customer": {"type": "string", "description": "客户名（ERP 客户档案上的全称、简称都认，也认 ERP 客户编号）；不给 = 这段日期里所有客户"},
    "since": {"type": "string", "description": "日期从哪天起（含），YYYY-MM-DD；不给订单号时必须给"},
    "until": {"type": "string", "description": "日期到哪天止（含），YYYY-MM-DD；不给 = 到今天"},
    "date_type": _DATE_TYPE_PROP,
    "order_nos": {"type": "array", "items": {"type": "string"},
                  "description": "只读这几单：ERP 订单号（JX 开头）。给了就不再按客户、日期筛"},
}
LINE_PROPS = {
    "order_nos": {"type": "array", "items": {"type": "string"},
                  "description": f"要读明细的 ERP 订单号（JX 开头），一次最多 {MAX_LINE_ORDERS} 单"},
}


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return [value]
    return [v for v in value if v not in (None, "")] if isinstance(value, (list, tuple)) else []


def _args(args) -> dict:
    args = args if isinstance(args, dict) else {}
    return {"customer": _s(args.get("customer")) if isinstance(args.get("customer"), str) else "",
            "order_nos": [_s(n) for n in _list(args.get("order_nos"))],
            "since": _s(args.get("since")) if isinstance(args.get("since"), str) else "",
            "until": _s(args.get("until")) if isinstance(args.get("until"), str) else "",
            "date_type": _s(args.get("date_type")) if isinstance(args.get("date_type"), str) else ""}


def _open_session():
    """开这个人的 ERP 会话（用例换成假 ERP）。没存账号、没配地址抛 ErpError。"""
    from bll.erp_api import session

    return session.open_session()


def _hours() -> float:
    try:
        from bll.erp_api.settings import order_settings

        return float(order_settings()["catalog_hours"] or 24)
    except Exception:  # noqa: BLE001 - 本厂资料读不出照缺省
        return 24.0


def _stopper(ctx):
    stop = getattr(ctx, "should_stop", None)
    return stop if callable(stop) else None


def _num(value, places: int | None = None) -> str:
    from bll.numfmt import fmt_num

    if value is None:
        return "未提供"
    return fmt_num(float(value), places) if places is not None else fmt_num(float(value))


def _failed(exc) -> str:
    return f"{_s(getattr(exc, 'said', '')) or 'ERP 没读成。'}没有读 ERP。" if getattr(exc, "code", "") in (
        "config", "blocked") else f"ERP 没读成：{_s(getattr(exc, 'said', '')) or '原因不明'}"


# ---------------------------------------------------------------- 订单清单

def erp_orders(conn, args: dict, ctx=None) -> str:  # noqa: ARG001 - needs_db=False，conn 是 None
    """列 ERP 里的订单表头（见文件头）。"""
    from bll.ai.tools import price_allowed
    from bll.erp_api import orders_read as rd
    from bll.erp_api.session import ErpError

    a = _args(args)
    if not a["order_nos"] and not a["since"]:
        return rd.NEED_RANGE
    priced = not price_allowed()
    try:
        with _open_session() as session:
            got = rd.list_orders(session, customer=a["customer"], order_nos=a["order_nos"], since=a["since"],
                                 until=a["until"], date_type=a["date_type"], max_hours=_hours())
    except ErpError as exc:
        return _failed(exc)
    out: dict = {}
    if got.said:
        out["说明"] = got.said
    if got.candidates:
        out["客户名对不上，ERP 客户档案里相近的客户"] = rd.near_said(got.candidates)
    if not got.orders:
        return json.dumps(out, ensure_ascii=False)
    if got.customer is not None:
        out["客户"] = f"{_s(got.customer.get('CTName'))}（ERP 编号 {_s(got.customer.get('CTNo'))}）"
    if got.since:
        out["日期"] = got.span_said
    out["订单数"] = len(got.orders)
    if not priced:
        out["看价"] = price_allowed()
    rows = []
    for h in got.orders[:MAX_HEADS]:
        one = {"订单号": h["order_no"] or "未提供", "单据日期": h["date"] or "未提供",
               "交货日期": h["delivery_date"] or "未提供", "审核日期": h["approved_date"] or "未提供",
               "客户": h["customer"] or "未提供", "项目": h["project"] or "未提供", "状态": h["state"],
               "片数": _num(h["pieces"]), "面积": _num(h["area"], 4), "结算面积": _num(h["settle_area"], 4),
               "业务员": h["salesman"] or "未提供", "销售合同": h["contract_no"] or "未提供"}
        if priced:
            one["金额"] = _num(h["amount"], 2)
        rows.append(one)
    out["订单"] = rows
    if len(got.orders) > MAX_HEADS:
        out["另有几单没列"] = len(got.orders) - MAX_HEADS
    if got.dropped:
        out["ERP 交回而客户或日期对不上、没算的单"] = got.dropped
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- 明细

def erp_order_lines(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """几单的明细（见文件头）。"""
    from bll.ai.tools import price_allowed
    from bll.erp_api import orders_read as rd
    from bll.erp_api.session import ErpError

    nos = [n for n in dict.fromkeys(_s(x) for x in _list((args or {}).get("order_nos") if isinstance(args, dict)
                                                          else None)) if n]
    if not nos:
        return "没给 ERP 订单号，没有读明细。"
    out: dict = {}
    if len(nos) > MAX_LINE_ORDERS:
        out["说明"] = f"一次最多读 {MAX_LINE_ORDERS} 单的明细，后面 {len(nos) - MAX_LINE_ORDERS} 单没读。"
        nos = nos[:MAX_LINE_ORDERS]
    priced = not price_allowed()
    if not priced:
        out["看价"] = price_allowed()
    stop = _stopper(ctx)
    orders, left = [], MAX_LINES
    try:
        with _open_session() as session:
            heads = rd.list_orders(session, order_nos=nos)
            if heads.said:
                out["说明"] = (out.get("说明", "") + heads.said).strip()
            for h in heads.orders:
                if stop is not None and stop():
                    break
                lines = rd.order_lines(session, h["order_no"])
                shown = []
                for ln in lines[:max(0, left)]:
                    one = {"序": ln["seq"] or "未提供", "楼层编号": ln["glass_no"] or "未提供",
                           "产品": ln["product"] or "未提供", "宽": _num(ln["width_mm"]), "高": _num(ln["height_mm"]),
                           "数量": _num(ln["qty"]), "面积": _num(ln["area"], 4), "结算面积": _num(ln["settle_area"], 4),
                           "销售合同": ln["contract_no"] or "未挂", "加工要求": ln["process_req"] or "未提供"}
                    if priced:
                        one.update({"单价": _num(ln["price"], 2), "销售合同单价": _num(ln["contract_price"], 2),
                                    "返利平方单价": _num(ln["rebate_price"], 2)})
                    shown.append(one)
                left -= len(shown)
                entry = {"订单号": h["order_no"], "客户": h["customer"] or "未提供", "项目": h["project"] or "未提供",
                         "单据日期": h["date"] or "未提供", "行数": len(lines), "明细": shown}
                if len(shown) < len(lines):
                    entry["另有几行没列"] = len(lines) - len(shown)
                orders.append(entry)
    except ErpError as exc:
        return _failed(exc)
    out["订单"] = orders
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- 返利

def _rebate(args: dict, ctx):
    """(ErpRebate 或 None, 拦下 / 读不成的那一句)。"""
    from bll import erp_rebate
    from bll.erp_api import orders_read as rd
    from bll.erp_api.session import ErpError

    why = erp_rebate.gate()
    if why:
        return None, why
    a = _args(args)
    if not a["order_nos"] and not a["since"]:
        return None, rd.NEED_RANGE
    try:
        with _open_session() as session:
            got = erp_rebate.collect(session, customer=a["customer"], order_nos=a["order_nos"], since=a["since"],
                                     until=a["until"], date_type=a["date_type"], should_stop=_stopper(ctx),
                                     max_hours=_hours())
    except ErpError as exc:
        return None, _failed(exc)
    return got, ""


def erp_rebate(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """照 ERP 的单汇总返利（见文件头）。"""
    from bll import erp_rebate as er

    got, why = _rebate(args, ctx)
    if got is None:
        return why
    return json.dumps(er.to_json(got), ensure_ascii=False)


def erp_rebate_file(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """出一张返利审批表（所有单并成一张）放进对话，不登记进库。一单都没读到时照实说、不出文件。"""
    from pathlib import Path

    from bll import erp_rebate as er
    from bll import errtext

    got, why = _rebate(args, ctx)
    if got is None:
        return why
    if not got.orders:
        return f"{got.said or 'ERP 里没有要汇总的订单。'}没有出返利审批表。"
    try:
        path = er.export(got)
    except (OSError, ValueError) as exc:
        # 看价闸门抛的 PermissionError 没有 errno、话是中文；写盘那种照 errtext 说人话
        said = str(exc) if isinstance(exc, (PermissionError, ValueError)) and getattr(exc, "errno", None) is None \
            else errtext.said(exc)
        return f"返利审批表没有出：{said}"
    outputs = getattr(ctx, "outputs", None)
    if outputs is not None:
        outputs.append({"file_id": None, "name": Path(path).name, "path": str(path), "note": "返利审批表"})
    return f"{er.said_of(got)}返利审批表「{Path(path).name}」放进了对话。"


def brief_erp_rebate_file(conn, args: dict, ctx=None):  # noqa: ARG001
    """「出返利审批表（ERP）」那一句（工具条上摆的，`ToolSpec.brief`）：哪一家、哪几单、什么日期从哪天到哪天。不带钱。"""
    from bll.ai.tool_brief import Brief, Row
    from bll.erp_api.orders_read import date_type_of

    a = _args(args)
    nos = "、".join(a["order_nos"])
    kind = date_type_of(a["date_type"])
    span = f"{a['since'] or '最早'} 到 {a['until'] or '今天'}" if a["since"] or a["until"] else ""
    which = f"客户「{a['customer']}」" if a["customer"] and not nos else ("这几单" if nos else "")
    said = f"照 ERP 里{which}的单出一张返利审批表" + (f"（{kind} {span}）" if span and not nos else "") + "。"
    return Brief(said, rows=(Row("客户", a["customer"]), Row("订单号", nos),
                             Row(kind, span if not nos else "")), unit="份")


__all__ = ["PROPS", "LINE_PROPS", "erp_orders", "erp_order_lines", "erp_rebate", "erp_rebate_file",
           "brief_erp_rebate_file"]
