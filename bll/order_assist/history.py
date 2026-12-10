"""这家客户以前几单在审单详情里定过的值（2026-12-09，订单助手的材料之一）。

一条查询：同一个客户（订单上那一格逐字相等）最近 `LIMIT` 单在 `form_drafts(form_key="inbox")` 里人填过 / 确认过的那几格。
交给模型当材料（`advise`），也是程序核推荐时认的来源之一（填空题推荐的值要在材料里逐字找得到）。
只认人自己定的（fill / confirm），「不算缺」「还是要问」那两种格不是值；看不见的单不读（`limits.order_clause`）。
永不抛：读不出就当没有。
"""

from __future__ import annotations

import json
import logging

_log = logging.getLogger(__name__)

#: 往前看几单
LIMIT = 20
#: 一项最多给几个以前的值
PER_KEY = 3


def values_for(conn, res) -> dict:
    """{项的键: [(值, 「上一单 JX…」), …]}，新的在前、同一个值只摆一次。没有客户名 / 读不出回 {}。"""
    if res is None or conn is None:
        return {}
    customer = str((res.order or {}).get("customer") or "").strip()
    try:
        oid = int(res.order_id)
    except (TypeError, ValueError):
        return {}
    if not customer or oid <= 0:
        return {}
    from bll.auth import limits
    from bll.store.order_ops import order_no_text

    try:
        rows = conn.execute(
            "SELECT o.id AS id, o.order_no AS order_no, d.values_json AS values_json"
            " FROM orders o JOIN form_drafts d ON d.order_id = o.id AND d.form_key = ?"
            " WHERE o.customer = ? AND o.id <> ?" + limits.order_clause("o")
            + " ORDER BY o.id DESC LIMIT ?", ("inbox", customer, oid, LIMIT)).fetchall()
    except Exception:  # noqa: BLE001 - 读不出就当没有，别拦住卡片
        _log.exception("订单助手读这家客户以前几单出错")
        return {}
    out: dict = {}
    for r in rows:
        try:
            cells = json.loads(r["values_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(cells, dict):
            continue
        no = order_no_text(dict(r))
        where = f"上一单 {no}" if no and no != "未提供" else f"上一单（编号 {r['id']}）"
        for key, cell in cells.items():
            if not isinstance(cell, dict) or str(cell.get("mode") or "") not in ("fill", "confirm"):
                continue
            value = str(cell.get("value") or "").strip()
            detail = str(cell.get("detail") or "").strip()
            if detail:
                value = f"{value}：{detail}"
            if not value:
                continue
            got = out.setdefault(str(key), [])
            if len(got) < PER_KEY and all(v != value for v, _w in got):
                got.append((value, where))
    return out
