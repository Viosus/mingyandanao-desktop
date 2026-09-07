"""JX 订单的采用：tb_hrmpdteam_order / tb_api_erp_bupian → orders（+ 图纸 URL → files）。

口径（2026-09-05 拍板：单号以 LKD ERP 的 JX 号为准，ERPF 只采用不生成）
---------------------------------------------------------------------
- 班组订单表（人工录入，含图纸 URL）与补片表（LKD 同步，1200+ 行真实单号）都是 JX 号的来源；
  两边按 `contract_no = 单号` 幂等 upsert 进 orders，`source` 记来源（pdteam / lkd），
  `external_order_no` 记采用的号，`external_ref` 记来源主键。
- 已有的订单只补空着的客户 / 项目 / 来源字段，**不覆盖**运营在 ERPF 里改过的值。
- `del_flag`：班组订单删除写 '2'、补片表写 '1'（结构说明第五节），各自跳过。
- `external_order_exists_remote(conn, no)`：order_ops 建单时的远端校验——JX 形态的号在这两张表
  里查得到才允许当单号；表读不了时抛 dbapi.Error，调用方按「查不到」处理（不放行）。
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime

from bll.erp_link.drawings import register_url_files, split_urls

_PDTEAM_SQL = ("SELECT pdteam_id, order_no, customer, project_name, order_date, drawing_url, del_flag"
               " FROM tb_hrmpdteam_order")
_BUPIAN_SQL = ("SELECT DISTINCT sodjno, ctname, projectname FROM tb_api_erp_bupian"
               " WHERE sodjno IS NOT NULL AND sodjno <> ''"
               " AND (del_flag IS NULL OR del_flag <> '1')")


def _iso_date(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else text


def adopt_order(conn: sqlite3.Connection, no: str, *, customer: str = "", project_name: str = "",
                order_date: str = "", source: str = "lkd", external_ref: str = "") -> tuple[int, bool]:
    """按单号采用一单：有就补空字段并返回 (id, False)；没有就新建返回 (id, True)。"""
    from bll.store.order_ops import find_order

    no = (no or "").strip()
    customer = (customer or "").strip()
    project_name = (project_name or "").strip()
    row = find_order(conn, no)
    if row is not None:
        oid = int(row["id"])
        sets, params = [], []
        if customer and not str(row.get("customer") or "").strip():
            sets += ["customer = ?", "customer_raw = ?"]
            params += [customer, customer]
        if project_name and not str(row.get("project_name") or "").strip():
            sets.append("project_name = ?")
            params.append(project_name)
        if order_date and not str(row.get("order_date") or "").strip():
            sets.append("order_date = ?")
            params.append(order_date)
        if not str(row.get("external_order_no") or "").strip():
            sets += ["external_order_no = ?", "source = ?", "external_ref = ?"]
            params += [no, source, external_ref]
        if sets:
            conn.execute(f"UPDATE orders SET {', '.join(sets)} WHERE id = ?", [*params, oid])
        return oid, False
    cur = conn.execute(
        "INSERT INTO orders(contract_no, customer, customer_raw, project_name, status, order_date,"
        " external_order_no, source, external_ref) VALUES(?,?,?,?,'draft',?,?,?,?)",
        (no, customer, customer, project_name, order_date, no, source, external_ref))
    if customer:
        try:
            from bll.sources.store import upsert_customer

            upsert_customer(conn, customer)
        except Exception:  # noqa: BLE001 - 建档失败不该拦住采用单号
            pass
    return int(cur.lastrowid), True


def pull_external_orders(conn: sqlite3.Connection) -> str:
    """同步班组订单与补片表里的 JX 单号（含图纸 URL）。返回中文汇总。"""
    pd_total = pd_new = files_new = 0
    for r in conn.execute(_PDTEAM_SQL).fetchall():
        if str(r["del_flag"] or "") == "2":
            continue
        no = str(r["order_no"] or "").strip()
        if not no:
            continue
        pd_total += 1
        customer = str(r["customer"] or "").strip()
        oid, created = adopt_order(conn, no, customer=customer,
                                   project_name=str(r["project_name"] or ""),
                                   order_date=_iso_date(r["order_date"]),
                                   source="pdteam", external_ref=f"pdteam:{r['pdteam_id']}")
        pd_new += int(created)
        files_new += register_url_files(conn, oid, customer, split_urls(r["drawing_url"]))
    bp_total = bp_new = 0
    for r in conn.execute(_BUPIAN_SQL).fetchall():
        no = str(r["sodjno"] or "").strip()
        if not no:
            continue
        bp_total += 1
        _oid, created = adopt_order(conn, no, customer=str(r["ctname"] or ""),
                                    project_name=str(r["projectname"] or ""),
                                    source="lkd", external_ref="bupian")
        bp_new += int(created)
    conn.commit()
    return (f"订单：班组订单 {pd_total} 单（新采用 {pd_new}，图纸新登记 {files_new} 份），"
            f"补片表里 {bp_total} 个单号（新采用 {bp_new}）。")


def external_order_exists_remote(conn: sqlite3.Connection, no: str) -> bool:
    """JX 号在综合管理系统的两张表里有没有。表读不了会抛 dbapi.Error（调用方当查不到）。"""
    no = (no or "").strip()
    if not no:
        return False
    if conn.execute(
            "SELECT 1 FROM tb_hrmpdteam_order WHERE order_no = ?"
            " AND (del_flag IS NULL OR del_flag <> '2') LIMIT 1", (no,)).fetchone() is not None:
        return True
    return conn.execute(
        "SELECT 1 FROM tb_api_erp_bupian WHERE sodjno = ?"
        " AND (del_flag IS NULL OR del_flag <> '1') LIMIT 1", (no,)).fetchone() is not None
