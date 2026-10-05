# -*- coding: utf-8 -*-
"""真连 RDS MySQL 的集成测试（2026-09-05 共库）。**CI 不跑**：需要

    set ERPF_TEST_MYSQL=1
    <数据盘>/config/db.yaml 已由「登录并连接」取回（或手工放一份有真值的）

用临时前缀 erpf_t_<pid>_ 建表、跑一遍关键写读路径、最后 DROP，不碰正式的 erpf_* 表。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402



def _list_files(conn, f, *, limit=None):
    """资源页文件夹里那份文件清单走的那段代码（`build_overview` 里的 `_files`），不带概况与统计。

    2026-09-24 P6 复核：原先另有一个公开的 `customer_overview.list_files`，生产代码一处都没调用
    （资源页进文件夹用的是 build_overview），删了；这些用例锁的是 `_files` 本身，照原样调它。
    """
    from bll.store import customer_overview as _co

    orders = _co._orders(conn, f) if f.order_ids is not None else []
    return _co._files(conn, f, orders, limit or _co.file_limit())
pytestmark = pytest.mark.skipif(not os.environ.get("ERPF_TEST_MYSQL"),
                                reason="需要 ERPF_TEST_MYSQL=1 与本机 db.yaml 才跑")


@pytest.fixture
def mysql_conn():
    from bll.config import _load_yaml
    from bll.store import db, dbapi

    cfg = dict(_load_yaml("db") or {})
    prefix = f"erpf_t_{os.getpid()}_"
    cfg["table_prefix"] = prefix
    conn = dbapi.connect_mysql(cfg, tables=tuple(db._TABLES), verify=None)  # noqa: SLF001
    schema = db.mysql_schema(prefix)
    for _name, ddl in schema["tables"]:
        conn.execute(ddl)
    for _idx, _table, sql in schema["indexes"]:
        conn.execute(sql)
    conn.commit()
    try:
        yield conn
    finally:
        for name in db._TABLES:  # noqa: SLF001
            conn.execute(f"DROP TABLE IF EXISTS {prefix}{name}")
        conn.commit()
        conn.close()


def test_roundtrip_on_mysql(mysql_conn):
    from bll.store import chat_records, customer_overview, deletes, order_filter, order_ops

    conn = mysql_conn
    oid, no = order_ops.create_order(conn, customer="集成测试客户", project_name="P", contract_no="LS990101001")
    assert conn.execute("SELECT customer FROM orders WHERE id = ?", (oid,)).fetchone()["customer"] == "集成测试客户"
    # FOUND_ROWS：改到同值也算匹配
    assert "归到合同号" in order_ops.bind_files(conn, oid, [conn.execute(
        "INSERT INTO files(sha256, src_path) VALUES('x','a.dwg')").lastrowid])
    sheet = conn.execute("INSERT INTO task_sheets(task_no, customer, order_id, order_date)"
                         " VALUES('LS990101001.1','集成测试客户',?, '2026-09-05')", (oid,)).lastrowid
    conn.commit()
    rows = order_filter.filter_task_sheets(conn, order_ids=(oid,))
    assert [r["id"] for r in rows] == [sheet]

    tmp = Path(os.environ.get("TEMP") or ".") / f"erpf_it_{os.getpid()}.txt"
    tmp.write_text("2026-09-01 10:00 张三：料单发你了\n", encoding="utf-8")
    try:
        first = chat_records.import_chat_file(conn, tmp, customer="集成测试客户", order_id=oid)
        again = chat_records.import_chat_file(conn, tmp, customer="集成测试客户", order_id=oid)
    finally:
        tmp.unlink(missing_ok=True)
    assert first.added == 1 and again.added == 0          # INSERT IGNORE + 应用层去重

    f = order_filter.resolve_filters(conn, order_no=no)
    ov = customer_overview.build_overview(conn, filters=f)
    # 沟通记录那一段 2026-10-04 删了（第五波 B5），stats 里不再有 message_count
    assert ov["order"]["id"] == oid and ov["stats"]["file_count"] == 1
    # 资源页进文件夹的文件清单（2026-09-24，`_files`）：与 build_overview 同一份文件，带 mtime
    listed = _list_files(conn, f)
    assert [x["id"] for x in listed] == [x["id"] for x in ov["files"]] and "mtime" in listed[0]
    # 只经任务单挂进这一单的文件：五路并集那句 UNION ALL 在 MySQL 上真跑一遍，「所属订单」写这一单
    reached = conn.execute("INSERT INTO files(sha256, src_path, doc_kind)"
                           " VALUES('y','b.pdf','plugin_new_kind')").lastrowid
    conn.execute("UPDATE task_sheets SET file_id = ? WHERE id = ?", (reached, sheet))
    conn.commit()
    for scope in (f, order_filter.LedgerFilter()):
        by_id = {x["id"]: x for x in _list_files(conn, scope)}
        assert by_id[reached]["order_label"].startswith(no), scope
        assert by_id[reached]["doc_kind_zh"] == "未知类型"
    # 「一单有哪些文件」只此一份（2026-10-04 第五波 W21）：五路并集与订单概况那一句在 MySQL 上真跑一遍
    mine = [x["id"] for x in customer_overview.order_file_rows(conn, oid)]
    assert reached in mine
    assert customer_overview.order_summary(conn, oid)["files"] == len(mine)

    said = deletes.delete_order(conn, oid)
    assert "已删除合同号" in said
    assert conn.execute("SELECT order_id FROM files").fetchone()[0] is None
