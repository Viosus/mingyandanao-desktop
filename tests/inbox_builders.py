"""AI 收件箱测试共用的建库函数（不以 test_ 开头，pytest 不收集）。

全部落在调用方给的临时 SQLite 库里（`db.connect(tmp_path / ...)`），绝不碰真数据盘。
"""

from __future__ import annotations

from pathlib import Path


def new_db(tmp_path: Path):
    from bll.store import db

    return db.connect(tmp_path / "inbox.db")


def add_order(conn, *, contract_no="JX260814051", customer="山东冠鲁玻璃", project="冠鲁（A地块）",
              order_date="2026-08-14") -> int:
    cur = conn.execute("INSERT INTO orders(contract_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                       (contract_no, customer, project, order_date))
    conn.commit()
    return int(cur.lastrowid)


def add_file(conn, oid, name, *, doc_kind="", kind="xls", sha=None, created_at=None) -> int:
    sha = sha or (name.encode("utf-8").hex() * 4)[:64]
    cur = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                       (oid, sha, f"C:\\资料\\{name}", kind, doc_kind))
    fid = int(cur.lastrowid)
    if created_at:
        conn.execute("UPDATE files SET created_at = ? WHERE id = ?", (created_at, fid))
    conn.commit()
    return fid


def add_contract(conn, oid, fid, *, customer="山东冠鲁玻璃有限公司", order_date="2026.8.14",
                 requirements="") -> int:
    cur = conn.execute("INSERT INTO contracts(order_id, file_id, customer, order_date, requirements_text)"
                       " VALUES(?,?,?,?,?)", (oid, fid, customer, order_date, requirements))
    conn.commit()
    return int(cur.lastrowid)


def add_material(conn, oid, fid, rows, *, project="冠鲁(A地块)", notes=None) -> int:
    """rows = [(配置, 宽, 高), …]；notes = 表尾备注，**照真库的形状存成 {工作表名: [备注…]}**
    （`stores.save_material_list`；2026-09-28 复核：这里原先写列表，把一个只在真数据上出现的 bug 掩住了）。"""
    import json

    stored = json.dumps({"1-玻璃单": list(notes)}, ensure_ascii=False) if notes else ""
    ml = int(conn.execute("INSERT INTO material_lists(order_id, file_id, project_name, notes_json)"
                          " VALUES(?,?,?,?)", (oid, fid, project, stored)).lastrowid)
    for i, (cfg, w, h) in enumerate(rows):
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm,"
                     " height_mm, qty) VALUES(?,?,?,?,?,?)", (ml, f"BL-{i + 1}", cfg, w, h, 1))
    conn.commit()
    return ml


def add_task_sheet(conn, oid, fid=None, *, salesman="", packaging="", remark="", task_no="T-1") -> int:
    cur = conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no, salesman, packaging, remark_raw)"
                       " VALUES(?,?,?,?,?,?)", (oid, fid, task_no, salesman, packaging, remark))
    conn.commit()
    return int(cur.lastrowid)


def item(result, key):
    for r in result.items:
        if r.spec.key == key:
            return r
    raise KeyError(key)
