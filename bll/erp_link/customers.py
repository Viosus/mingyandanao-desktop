"""客户主数据：tb_hrmcrm_customer → customers（2026-09-05 共库，客户以 CRM 为准）。

口径
----
- 只拉 `del_flag = '0'`（或空）的有效客户；按 `customer_name` **精确**对到 ERPF 的 customers.name。
- 没建档的新建（name + crm_customer_id）；已建档的只补 crm_customer_id，**不动** 简称 / 别名 / 备注
  ——那些是运营在 ERPF 里维护的东西。
- CRM 目前只有演示数据（勘察时 10 条）；真实客户名散在补片表里，那边不自动建档（见结构说明第九节）。
"""

from __future__ import annotations

import sqlite3

_SQL = ("SELECT customer_id, customer_name, del_flag FROM tb_hrmcrm_customer"
        " WHERE del_flag IS NULL OR del_flag = '0' OR del_flag = ''")


def pull_customers(conn: sqlite3.Connection) -> str:
    """同步客户档案。返回中文汇总；对方表读不了时抛 dbapi.Error（由 sync_all 翻成人话）。"""
    total = added = linked = 0
    for r in conn.execute(_SQL).fetchall():
        name = str(r["customer_name"] or "").strip()
        if not name:
            continue
        total += 1
        crm_id = int(r["customer_id"])
        row = conn.execute("SELECT id, crm_customer_id FROM customers WHERE name = ?",
                           (name,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO customers(name, short_name, aliases_json, note, crm_customer_id)"
                " VALUES(?,?,?,?,?)", (name, "", "[]", "", crm_id))
            added += 1
        elif row["crm_customer_id"] != crm_id:
            conn.execute("UPDATE customers SET crm_customer_id = ? WHERE id = ?",
                         (crm_id, int(row["id"])))
            linked += 1
    conn.commit()
    return (f"客户：综合管理系统里 {total} 个有效客户，新建档 {added} 个，"
            f"补上 CRM 编号 {linked} 个，其余已一致。")
