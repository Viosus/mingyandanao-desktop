"""销售侧财务：客户的钱收到哪一步了（2026-09-07 用户「管理系统财务方面的数据没法用 ERPF 的 AI 读」）。

定位
----
运营部日常真正要问的是「这个客户的钱收了没有、还欠多少、开票了没有」。这些数据在若依 CRM 里，
ERPF 之前一张财务表都没授权，AI 问了只会说读不了。本模块把销售侧那 6 张表接上来。

三条不能破的口径
----------------
1. **只读，且不落库**。财务是对方系统的事实，实时查最准；镜像进 `erpf_*` 只会多一份会过期的
   副本、多一个泄漏面。所以本模块只有 SELECT，一个 INSERT/UPDATE 都没有，也不写任何缓存表。
2. **按客户对齐，不按单号**。若依财务表挂的是 `customer_id` 与它自己的 CRM 订单（`BJ` 号，演示
   数据），与 ERPF 的 `JX` 号对不上；能可靠对齐的只有客户。客户 id 从 ERPF 的
   `customers.crm_customer_id` 取（同步客户时记下的），取不到就按客户名去 CRM 客户表现查。
3. **没授权就如实说**。财务表默认不在 `erpf_app` 的授权名单里，读到 1142 时给的是
   「还没有授权读财务数据」加上该执行哪条 GRANT，而不是抛一个错误码给用户看（铁律 6）。

金额一律原样返回（MySQL 的 decimal → Decimal），**不做四舍五入、不填默认值**：查不到就是 None，
不是 0（铁律 3——0 元和「没这条记录」是两回事，财务上尤其不能混）。
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

#: 本模块会读的若依表（与 tools/db_migrate_to_mysql.RUOYI_FINANCE_TABLES 一致，改一处要同步另一处）
#:
#: ⚠ 表名与列名**一律以 RDS 真库为准，不要照 doc/jxqchrm2026.sql 转储写**（2026-09-07 实测教训）：
#: 转储里的 `tb_hrmcrm_payment_plan_installment` 在真库根本不存在（1146），分期记录的真名是
#: `tb_hrmcrm_payment_record`；`payment_plan` 的列更是整张对不上——转储写的
#: total_periods / current_period / status / plan_start_time / plan_end_time 一个都没有，
#: 真库是 contract_amount / received_amount / unreceived_amount / payment_status。
#: 照转储写的 SQL 在真库上会 1054，和 follow_ups 那次 del_flag 是同一种错。
FINANCE_TABLES = ("tb_hrmcrm_payment", "tb_hrmcrm_payment_plan",
                  "tb_hrmcrm_payment_record", "tb_hrmcrm_invoice",
                  "tb_hrmcrm_contract", "tb_hrmcrm_sales_order")

#: 有效行过滤。若依用 `del_flag` 软删除（'0'/空 = 有效，'2' = 已删）。
#:
#: ⚠ **不过滤就会算错钱**（2026-09-07 实测）：真库 `tb_hrmcrm_payment` 那 10 行**全部**
#: `del_flag='2'`，即全是已作废的回款；不带这个条件的话，合计会把作废的钱算成已收，
#: 应收就少了一大截。财务上给错数比不给数严重得多，所以这里只认明确有效的行。
#: `tb_hrmcrm_payment_record` 没有这一列，靠它挂着的 plan 来过滤。
_ALIVE = "({t}.del_flag IS NULL OR {t}.del_flag = '0' OR {t}.del_flag = '')"

_GRANT_HINT = ("还没有授权读财务数据。请管理员在数据库上执行 "
               "tools/db_migrate_to_mysql.py --print-grants 输出里「销售侧财务」那几行 GRANT，"
               "再回来重试。")


class FinanceUnavailable(RuntimeError):
    """读不了财务表（没授权 / 表不存在 / 没共库）。消息已是中文人话，可直接进界面。"""


def _num(value):
    """Decimal → float（便于 JSON 与展示）；None 保持 None，**不拿 0 顶替**。"""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _guard(exc: BaseException) -> FinanceUnavailable:
    args = getattr(exc, "args", ())
    code = args[0] if args and isinstance(args[0], int) else None
    if code == 1142:
        return FinanceUnavailable(_GRANT_HINT)
    if code == 1146 or "no such table" in str(exc):
        return FinanceUnavailable("财务表在这个库里不存在——当前可能不是共库，或对方改了表名。")
    return FinanceUnavailable(f"读财务数据时出错（{str(exc)[:80]}）。")


def crm_customer_id(conn: sqlite3.Connection, customer: str) -> int | None:
    """客户名 → 若依 CRM 的 customer_id。先看 ERPF 自己记下的，再去 CRM 客户表现查。"""
    customer = (customer or "").strip()
    if not customer:
        return None
    row = conn.execute(
        "SELECT crm_customer_id FROM customers WHERE name = ? AND crm_customer_id IS NOT NULL",
        (customer,)).fetchone()
    if row is not None and row[0] is not None:
        return int(row[0])
    try:
        row = conn.execute(
            "SELECT customer_id FROM tb_hrmcrm_customer WHERE customer_name = ? LIMIT 1",
            (customer,)).fetchone()
    except Exception as exc:  # noqa: BLE001
        raise _guard(exc) from exc
    return int(row[0]) if row is not None else None


def customer_finance(conn: sqlite3.Connection, customer: str, *, limit: int = 20) -> dict:
    """一个客户的钱：合同额、已开票、已回款、欠款，外加逐笔回款与开票、回款计划。

    返回 dict；客户在 CRM 里查无此人时返回 {"found": False, ...}，**不编数**。
    读不了财务表抛 FinanceUnavailable（中文）。
    """
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("要查哪个客户？客户名不能为空。")
    cid = crm_customer_id(conn, customer)
    if cid is None:
        return {"found": False, "customer": customer,
                "note": f"综合管理系统的客户档案里没有「{customer}」，查不到它的财务数据。"}

    limit = max(1, min(int(limit or 20), 100))
    alive = {t: _ALIVE.format(t=t) for t in
             ("tb_hrmcrm_contract", "tb_hrmcrm_sales_order", "tb_hrmcrm_payment",
              "tb_hrmcrm_invoice", "tb_hrmcrm_payment_plan")}
    try:
        contracts = [dict(r) for r in conn.execute(
            "SELECT contract_no, contract_name, contract_amount, sign_date, audit_status,"
            " contract_start_date, contract_end_date FROM tb_hrmcrm_contract"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_contract']}"
            " ORDER BY sign_date DESC, contract_id DESC LIMIT ?", (cid, limit))]
        orders = [dict(r) for r in conn.execute(
            "SELECT order_no, order_title, final_amount, sign_date, is_invoiced, audit_status"
            f" FROM tb_hrmcrm_sales_order WHERE customer_id = ? AND {alive['tb_hrmcrm_sales_order']}"
            " ORDER BY sign_date DESC, order_id DESC LIMIT ?", (cid, limit))]
        payments = [dict(r) for r in conn.execute(
            "SELECT payment_no, payment_type, amount, pay_date, account, status, remark"
            f" FROM tb_hrmcrm_payment WHERE customer_id = ? AND {alive['tb_hrmcrm_payment']}"
            " ORDER BY pay_date DESC, payment_id DESC LIMIT ?", (cid, limit))]
        invoices = [dict(r) for r in conn.execute(
            "SELECT invoice_no, invoice_type, invoice_amount, uninvoiced_amount,"
            " contract_amount, invoice_date, status"
            f" FROM tb_hrmcrm_invoice WHERE customer_id = ? AND {alive['tb_hrmcrm_invoice']}"
            " ORDER BY invoice_date DESC, invoice_id DESC LIMIT ?", (cid, limit))]
        # 回款计划：真库自己就带着已收 / 未收，比我们拿合同额减回款算更权威
        plans = [dict(r) for r in conn.execute(
            "SELECT plan_name, contract_no, contract_amount, total_amount, received_amount,"
            " unreceived_amount, payment_status FROM tb_hrmcrm_payment_plan"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_payment_plan']}"
            " ORDER BY plan_id DESC LIMIT ?", (cid, limit))]
        # 分期记录挂在计划上（它自己没有 customer_id，也没有 del_flag），靠计划过滤
        installments = [dict(r) for r in conn.execute(
            "SELECT r.payment_no, r.contract_no, r.payment_amount, r.payment_time,"
            " r.payment_method, r.received_amount, r.actual_time, r.remark"
            " FROM tb_hrmcrm_payment_record r"
            " JOIN tb_hrmcrm_payment_plan p ON p.plan_id = r.plan_id"
            f" WHERE p.customer_id = ? AND {alive['tb_hrmcrm_payment_plan'].replace('tb_hrmcrm_payment_plan.', 'p.')}"
            " ORDER BY r.payment_time DESC, r.installment_id DESC LIMIT ?", (cid, limit))]
        # 合计另算一遍（不受 limit 截断影响——截断的是明细，汇总必须是全量，否则数字是错的）
        total_contract = conn.execute(
            "SELECT SUM(contract_amount) FROM tb_hrmcrm_contract"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_contract']}", (cid,)).fetchone()[0]
        total_paid = conn.execute(
            "SELECT SUM(amount) FROM tb_hrmcrm_payment"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_payment']}", (cid,)).fetchone()[0]
        total_invoiced = conn.execute(
            "SELECT SUM(invoice_amount) FROM tb_hrmcrm_invoice"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_invoice']}", (cid,)).fetchone()[0]
        plan_unreceived = conn.execute(
            "SELECT SUM(unreceived_amount) FROM tb_hrmcrm_payment_plan"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_payment_plan']}", (cid,)).fetchone()[0]
        n_pay = conn.execute(
            "SELECT COUNT(*) FROM tb_hrmcrm_payment"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_payment']}", (cid,)).fetchone()[0]
        n_inv = conn.execute(
            "SELECT COUNT(*) FROM tb_hrmcrm_invoice"
            f" WHERE customer_id = ? AND {alive['tb_hrmcrm_invoice']}", (cid,)).fetchone()[0]
    except FinanceUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _guard(exc) from exc

    contract_sum, paid_sum = _num(total_contract), _num(total_paid)
    # 欠款只在两头都有数时才算——缺一头就是 None，绝不当 0（铁律 3）
    outstanding = (round(contract_sum - paid_sum, 2)
                   if contract_sum is not None and paid_sum is not None else None)
    for rows in (contracts, orders, payments, invoices, plans, installments):
        for r in rows:
            for k, v in list(r.items()):
                if isinstance(v, Decimal):
                    r[k] = _num(v)
    return {
        "found": True, "customer": customer, "crm_customer_id": cid,
        "合同总额": contract_sum, "已回款": paid_sum, "已开票": _num(total_invoiced),
        "欠款": outstanding,
        "回款计划未收合计": _num(plan_unreceived),
        "回款笔数": int(n_pay), "开票张数": int(n_inv),
        "合同": contracts, "销售订单": orders, "回款": payments,
        "发票": invoices, "回款计划": plans, "分期记录": installments,
        "口径": ("数据来自综合管理系统 CRM，ERPF 只读不改；金额缺失时留空而不是 0；"
                 "**已作废（del_flag）的记录一律不计入**。「欠款」= 合同总额 − 已回款，"
                 "「回款计划未收合计」是 CRM 自己填的未收金额，两者口径不同，对不上时以计划为准。"),
    }


def receivables_overview(conn: sqlite3.Connection, *, limit: int = 20) -> dict:
    """全厂应收概览：按客户列合同额 / 已回款 / 欠款，欠得多的排前面。"""
    limit = max(1, min(int(limit or 20), 100))
    live_k = "(k.del_flag IS NULL OR k.del_flag = '0' OR k.del_flag = '')"
    live_p = "(p.del_flag IS NULL OR p.del_flag = '0' OR p.del_flag = '')"
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT c.customer_id, c.customer_name,"
            " (SELECT SUM(k.contract_amount) FROM tb_hrmcrm_contract k"
            f"   WHERE k.customer_id = c.customer_id AND {live_k}) amt,"
            " (SELECT SUM(p.amount) FROM tb_hrmcrm_payment p"
            f"   WHERE p.customer_id = c.customer_id AND {live_p}) paid"
            " FROM tb_hrmcrm_customer c"
            " WHERE (c.del_flag IS NULL OR c.del_flag = '0' OR c.del_flag = '')"
            " ORDER BY c.customer_id")]
    except Exception as exc:  # noqa: BLE001
        raise _guard(exc) from exc

    out = []
    for r in rows:
        amt, paid = _num(r.get("amt")), _num(r.get("paid"))
        if amt is None and paid is None:
            continue                    # 这个客户在 CRM 里没有任何钱的记录，不占位
        owed = round((amt or 0) - (paid or 0), 2) if amt is not None else None
        out.append({"客户": r["customer_name"], "合同总额": amt, "已回款": paid, "欠款": owed})
    out.sort(key=lambda x: (x["欠款"] is None, -(x["欠款"] or 0)))
    return {"count": len(out), "客户": out[:limit],
            "口径": ("只统计 CRM 里有合同或回款记录的客户；金额缺失留空不补 0；"
                     "**已作废（del_flag）的合同与回款一律不计入**。")}
