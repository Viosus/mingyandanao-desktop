"""明言AI 汇总同一客户几单的返利（2026-12-13 用户：「能在明言AI里面汇总几个订单的返利，逻辑在于同一客户多订单」）。

两个工具（登记在 `bll/ai/tools.py`「订单与出单」那一组）：
- `rebate_summary`（只读）：照客户（或点名的几单、可按下单日期筛）把这几单「返利明细」页签上那几张返利审批表合起来——每一单的
  结算面积与返利总计、按产品并一行、算得出的几单相加；缺返利单价 / 高宽数量的那几单照实点名、不算进合计；
- `rebate_summary_file`（只产一份文件，不弹卡）：同一份汇总出成 xlsx（汇总 / 按产品 / 明细三张表）放进对话，**不登记进库**（带价）。

判据、算法、写表全在 `bll/rebate_summary.py`（它又照 `bll/rebate_form.py` 那一份算），这里只拼参数、交回字。
看价与岗位那两道闸在 `rebate_summary._gate`（没有看价权限、岗位用不了「返利明细」的一行不读）。
"""

from __future__ import annotations

import json

#: 两个工具共用的参数
PROPS = {
    "customer": {"type": "string", "description": "客户名（全称、简称、别名都认；只认这一家的订单）"},
    "order_nos": {"type": "array", "items": {"type": "string"}, "description": "只汇总这几单：订单号（JX 号）"},
    "order_ids": {"type": "array", "items": {"type": "integer"}, "description": "只汇总这几单：订单编号（没有订单号的单靠它）"},
    "since": {"type": "string", "description": "下单日期从哪天起（含），YYYY-MM-DD；不给 = 不限"},
    "until": {"type": "string", "description": "下单日期到哪天止（含），YYYY-MM-DD；不给 = 不限"},
}


def _list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return [value]
    return [v for v in value if v not in (None, "")] if isinstance(value, (list, tuple)) else []


def _summary(conn, args: dict, ctx=None):
    from bll import rebate_summary

    args = args if isinstance(args, dict) else {}
    return rebate_summary.summarize(
        conn, customer=str(args.get("customer") or ""), order_ids=_list(args.get("order_ids")),
        order_nos=_list(args.get("order_nos")), since=str(args.get("since") or ""), until=str(args.get("until") or ""),
        should_stop=getattr(ctx, "should_stop", None))


def rebate_summary(conn, args: dict, ctx=None) -> str:
    """汇总这几单的返利（见文件头）。"""
    from bll import rebate_summary as rs

    return json.dumps(rs.to_json(_summary(conn, args, ctx)), ensure_ascii=False)


def rebate_summary_file(conn, args: dict, ctx=None) -> str:
    """同一份汇总出成 xlsx 放进对话（不登记进库）。一单都没汇总成时照实说、不出文件。"""
    from pathlib import Path

    from bll import errtext
    from bll import rebate_summary as rs

    summary = _summary(conn, args, ctx)
    if not summary.orders:
        return f"{summary.said or '没有要汇总的订单。'}没有出汇总表。"
    try:
        path = rs.export(summary)
    except OSError as exc:
        return f"返利汇总表没有出：{errtext.said(exc)}"
    outputs = getattr(ctx, "outputs", None)
    if outputs is not None:
        outputs.append({"file_id": None, "name": Path(path).name, "path": str(path), "note": "返利汇总"})
    return f"{rs.said_of(summary)}汇总表「{Path(path).name}」放进了对话。"


def brief_rebate_summary_file(conn, args: dict, ctx=None):
    """「出返利汇总表」那一句（工具条上摆的，`ToolSpec.brief`）：哪一家、哪几单、下单日期从哪天到哪天。不带钱。"""
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    customer = str(args.get("customer") or "").strip()
    nos = "、".join(str(n) for n in _list(args.get("order_nos")))
    ids = "、".join(f"#{i}" for i in _list(args.get("order_ids")))
    since, until = str(args.get("since") or "").strip(), str(args.get("until") or "").strip()
    span = f"{since or '最早'} 到 {until or '现在'}" if since or until else ""
    which = f"客户「{customer}」" if customer and not (nos or ids) else ("这几单" if nos or ids else "")
    said = f"出{which}的返利汇总表" + (f"（下单日期 {span}）" if span else "") + "。"
    return Brief(said, rows=(Row("客户", customer), Row("订单号", nos), Row("订单编号", ids), Row("下单日期", span)),
                 unit="份")
