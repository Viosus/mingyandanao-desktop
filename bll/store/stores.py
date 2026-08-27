"""存储层写入/查询函数：把解析产物（pydantic 模型）落库、登记文件档案、保存核对结果。

约定：所有函数吃 sqlite3.Connection（由 db.connect() 给出，schema 已就绪），
调用方管事务边界；本层只做 SQL，不做业务校验（校验在 bll/check）。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from schemas.order import CheckReport, Contract, MaterialList, TaskSheet


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def upsert_order(
    conn: sqlite3.Connection,
    *,
    contract_no: str = "",
    customer: str = "",
    customer_raw: str = "",
    project_name: str = "",
) -> int:
    """按合同号找已有订单，无则新建。返回 order_id。"""
    if contract_no:
        row = conn.execute(
            "SELECT id FROM orders WHERE contract_no = ?", (contract_no,)
        ).fetchone()
        if row is not None:
            return int(row["id"])
    cur = conn.execute(
        "INSERT INTO orders(contract_no, customer, customer_raw, project_name) VALUES(?,?,?,?)",
        (contract_no, customer, customer_raw or customer, project_name),
    )
    return int(cur.lastrowid)


def register_file(
    conn: sqlite3.Connection,
    *,
    src_path: str | Path,
    kind: str,
    order_id: int | None = None,
    archive_path: str = "",
    parse_status: str = "parsed",
    parsed_json: str = "{}",
) -> int:
    """登记文件档案（同 sha256+路径已登记则直接返回旧 id）。"""
    sha = file_sha256(src_path)
    row = conn.execute(
        "SELECT id FROM files WHERE sha256 = ? AND src_path = ?", (sha, str(src_path))
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status, parsed_json)"
        " VALUES(?,?,?,?,?,?,?)",
        (order_id, sha, str(src_path), archive_path, kind, parse_status, parsed_json),
    )
    return int(cur.lastrowid)


def save_material_list(
    conn: sqlite3.Connection,
    ml: MaterialList,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO material_lists(order_id, file_id, project_name, has_price, sheet_count)"
        " VALUES(?,?,?,?,?)",
        (order_id, file_id, ml.project_name, 1 if ml.has_price else 0, len(ml.sheets)),
    )
    list_id = int(cur.lastrowid)
    for sheet in ml.sheets:
        for line in sheet.lines:
            conn.execute(
                "INSERT INTO material_lines(material_list_id, sheet_name, seq, glass_no,"
                " product_config, width_mm, height_mm, qty, piece_area_m2, total_area_m2,"
                " unit_price, drawing_no, frame_drawing_no, remark)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    list_id, sheet.sheet_name, line.seq, line.glass_no,
                    line.product_config, line.width_mm, line.height_mm, line.qty,
                    line.piece_area_m2, line.total_area_m2, line.unit_price,
                    line.drawing_no, line.frame_drawing_no, line.remark,
                ),
            )
    return list_id


def save_contract(
    conn: sqlite3.Connection,
    c: Contract,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO contracts(order_id, file_id, contract_no, supplier, customer,"
        " order_date, delivery_date, price_rows_json, extra_rows_json, total_area_m2,"
        " total_amount, deposit, balance_due, requirements_text)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            order_id, file_id, c.contract_no, c.supplier, c.customer,
            c.order_date, c.delivery_date,
            _dump([r.model_dump() for r in c.price_rows]),
            _dump([r.model_dump() for r in c.extra_rows]),
            c.total_area_m2, c.total_amount, c.deposit, c.balance_due,
            c.requirements_text,
        ),
    )
    return int(cur.lastrowid)


def save_task_sheet(
    conn: sqlite3.Connection,
    ts: TaskSheet,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO task_sheets(order_id, file_id, page_no, task_no, quality_grade,"
        " customer, project_name, salesman, order_date, delivery_date, packaging,"
        " product_name, process_flow_json, remark_raw, total_qty, total_area_m2,"
        " total_perimeter_m)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            order_id, file_id, ts.page_no, ts.task_no, ts.quality_grade,
            ts.customer, ts.project_name, ts.salesman, ts.order_date,
            ts.delivery_date, ts.packaging, ts.product_name,
            _dump(ts.process_flow), ts.remark_raw, ts.total_qty,
            ts.total_area_m2, ts.total_perimeter_m,
        ),
    )
    sheet_id = int(cur.lastrowid)
    for line in ts.lines:
        conn.execute(
            "INSERT INTO task_lines(task_sheet_id, seq, glass_no, width_mm, height_mm,"
            " qty, area_m2, perimeter_m, process_req, flow_card)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                sheet_id, line.seq, line.glass_no, line.width_mm, line.height_mm,
                line.qty, line.area_m2, line.perimeter_m, line.process_req,
                line.flow_card,
            ),
        )
    return sheet_id


def save_check_report(
    conn: sqlite3.Connection,
    report: CheckReport,
    *,
    order_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json) VALUES(?,?,?,?)",
        (order_id, 1 if report.passed else 0, report.summary, _dump(report.checked_rules)),
    )
    run_id = int(cur.lastrowid)
    for f in report.findings:
        conn.execute(
            "INSERT INTO check_findings(check_run_id, rule_id, severity, message,"
            " expected, actual, where_text) VALUES(?,?,?,?,?,?,?)",
            (run_id, f.rule_id, f.severity, f.message, f.expected, f.actual, f.where),
        )
    return run_id


def order_stats_text(conn: sqlite3.Connection) -> str:
    """底栏统计文案：订单/任务单/文件数。"""
    orders = conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]
    sheets = conn.execute("SELECT COUNT(*) AS n FROM task_sheets").fetchone()["n"]
    files = conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]
    return f"订单 {orders} 个，任务单 {sheets} 张，文件 {files} 份"
