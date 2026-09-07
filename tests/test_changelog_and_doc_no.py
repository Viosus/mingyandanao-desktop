# -*- coding: utf-8 -*-
"""变更日志（change_log）与单据号（orders.doc_no）——2026-09-07 用户第 2、6、8 条。

锁：① record 绝不抛、自带 actor；② 建号 / 换号 / 填单据号 / 删单 / 归属 / 删文件 / 删任务单 / 改类型都留痕；
③ 单据号 S 打头、唯一、可清空，与单号并存不覆盖；④ 按单号取日志倒序、describe 说人话；
⑤ 订单按日期筛：下单日期空的按建单时间兜底；⑥ order_summary 数量如实。
"""

from __future__ import annotations

import pytest

from bll.store import changelog, db, deletes, order_ops, stores


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    try:
        yield c
    finally:
        c.close()


def _order(conn, no="LS260907001", customer="甲客户", project="项目一"):
    oid, contract_no = order_ops.create_order(conn, customer=customer, project_name=project, contract_no=no)
    return oid, contract_no


def test_record_never_raises_and_has_actor(conn):
    changelog.record(conn, action="create_order", entity_kind="order", entity_id=1, order_id=1,
                     field="单号", new="LS1")
    rows = changelog.list_changes(conn)
    assert len(rows) == 1 and rows[0]["actor"] and rows[0]["action_zh"] == "新建单号"
    assert "LS1" in rows[0]["text"]
    # 连接坏了也不抛
    class Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("boom")

        def commit(self):
            pass

    changelog.record(Broken(), action="x", entity_kind="order")


def test_create_rename_docno_delete_all_leave_trail(conn):
    oid, no = _order(conn)
    assert order_ops.rename_order_no(conn, oid, "LS260907009").startswith("单号已从")
    said = order_ops.set_doc_no(conn, oid, "s2026-001")
    assert "S2026-001" in said                       # 首字母统一大写 S
    row = conn.execute("SELECT contract_no, doc_no FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["contract_no"] == "LS260907009" and row["doc_no"] == "S2026-001"   # 并存不覆盖
    assert deletes.delete_order(conn, oid).startswith("已删除单号")

    actions = [r["action"] for r in changelog.list_changes(conn, order_id=oid)]
    assert actions == ["delete_order", "set_doc_no", "rename_order", "create_order"]   # 倒序
    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid)]
    assert any("单据号：（空） → S2026-001" in t for t in texts)
    assert any("LS260907001 → LS260907009" in t for t in texts)


def test_doc_no_rules(conn):
    oid, _ = _order(conn)
    oid2, _ = _order(conn, no="LS260907002", customer="乙客户")
    with pytest.raises(ValueError, match="S 打头"):
        order_ops.set_doc_no(conn, oid, "JX260907001")
    order_ops.set_doc_no(conn, oid, "S1")
    with pytest.raises(ValueError, match="只能对一单"):
        order_ops.set_doc_no(conn, oid2, "s1")
    assert "没有改动" in order_ops.set_doc_no(conn, oid, "S1")
    assert "已清掉" in order_ops.set_doc_no(conn, oid, "")
    with pytest.raises(ValueError, match="没有 id"):
        order_ops.set_doc_no(conn, 9999, "S9")


def test_file_move_delete_and_doc_kind_leave_trail(conn, tmp_path):
    oid, _ = _order(conn)
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x" * 10)
    fid = stores.register_file(conn, src_path=f, kind="xls", order_id=None, parse_status="registered")
    conn.commit()
    assert "归到单号" in order_ops.bind_files(conn, oid, [fid])
    assert "改成「料单」" in stores.set_doc_kind(conn, fid, "material_list")
    assert "不是已登记" in stores.set_doc_kind(conn, fid, "whatever")
    assert "已删除 1 份文件" in deletes.delete_files(conn, [fid], remove_archive=False)
    actions = [r["action"] for r in changelog.list_changes(conn, order_id=oid)]
    assert actions[:3] == ["delete_file", "set_doc_kind", "move_file"]


def test_task_sheet_delete_leaves_trail(conn):
    oid, _ = _order(conn)
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer) VALUES(?, 'JX1.1', '甲客户')", (oid,))
    conn.commit()
    ts = conn.execute("SELECT id FROM task_sheets").fetchone()["id"]
    assert "1 张任务单" in deletes.delete_task_sheets(conn, [ts])
    rows = changelog.list_changes(conn, order_id=oid)
    assert rows[0]["action"] == "delete_task_sheet" and "JX1.1" in rows[0]["text"]


def test_orders_date_filter_falls_back_to_created_at(conn):
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    order_ops.create_order(conn, customer="甲", contract_no="LS1", order_date="2026-08-01")
    conn.execute("INSERT INTO orders(contract_no, customer, source, created_at)"
                 " VALUES('JX260901001', '乙', 'lkd', '2026-09-01 10:00:00')")   # 镜像来的：下单日期空
    conn.commit()
    got = customer_overview.list_orders(conn, LedgerFilter(date_from="2026-09-01", date_to="2026-09-30"))
    assert [o["contract_no"] for o in got] == ["JX260901001"]
    got = customer_overview.list_orders(conn, LedgerFilter(date_from="2026-08-01", date_to="2026-08-31"))
    assert [o["contract_no"] for o in got] == ["LS1"]
    assert "doc_no" in got[0]


def test_order_summary_counts(conn, tmp_path):
    from bll.store import customer_overview

    oid, _ = _order(conn)
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer) VALUES(?, 'JX1.1', '甲客户')", (oid,))
    conn.execute("INSERT INTO files(order_id, doc_kind, src_path) VALUES(?, 'export', 'a.docx')", (oid,))
    conn.execute("INSERT INTO files(order_id, doc_kind, src_path) VALUES(?, 'drawing', 'b.dxf')", (oid,))
    conn.commit()
    s = customer_overview.order_summary(conn, oid)
    assert s == {"task_sheets": 1, "material_lists": 0, "contracts": 0, "files": 1, "quotes": 0, "exports": 1}


def test_schema_has_change_log_and_doc_no():
    assert "change_log" in db._TABLES  # noqa: SLF001
    assert db._ADDED_COLUMNS["orders"]["doc_no"].startswith("TEXT")  # noqa: SLF001
    schema = db.mysql_schema("erpf_")
    assert any(t == "change_log" for t, _ in schema["tables"])
    assert any(i[0] == "idx_changelog_order" for i in schema["indexes"])
