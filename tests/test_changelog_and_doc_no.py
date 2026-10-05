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
                     field="合同号", new="LS1")
    rows = changelog.list_changes(conn)
    assert len(rows) == 1 and rows[0]["actor"] and rows[0]["action_zh"] == "新建合同号"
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
    assert order_ops.rename_order_no(conn, oid, "LS260907009").startswith("合同号已从")
    said = order_ops.set_doc_no(conn, oid, "s2026-001")
    assert "S2026-001" in said                       # 首字母统一大写 S
    row = conn.execute("SELECT contract_no, doc_no FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["contract_no"] == "LS260907009" and row["doc_no"] == "S2026-001"   # 并存不覆盖
    assert deletes.delete_order(conn, oid).startswith("已删除合同号")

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
    assert "归到合同号" in order_ops.bind_files(conn, oid, [fid])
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
    # outputs = 本系统出的四种产物合计（2026-10-04 第五波 W21，exports 只数导出文书）
    assert s == {"task_sheets": 1, "material_lists": 0, "contracts": 0, "files": 1, "quotes": 0, "exports": 1,
                 "outputs": 1}


def test_lookup_by_doc_no_and_ai_tool(conn):
    """拿着单据号也能找到那一单；AI 有「填单据号」工具（写操作、需确认）且认单据号。"""
    import json

    from bll.ai import tools as ai

    oid, no = _order(conn)
    assert "S2026-001" in ai._set_doc_no(conn, {"order_no": no, "doc_no": "s2026-001"})  # noqa: SLF001
    assert order_ops.find_order_by_any_no(conn, "S2026-001")["id"] == oid
    assert order_ops.find_order_by_any_no(conn, "s2026-001")["id"] == oid
    assert order_ops.find_order_by_any_no(conn, no)["id"] == oid
    assert order_ops.find_order_by_any_no(conn, "nope") is None
    # 用单据号当 order_no 也行；形态不对如实拒
    assert "没有改动" in ai._set_doc_no(conn, {"order_no": "S2026-001", "doc_no": "S2026-001"})  # noqa: SLF001
    assert "S 打头" in ai._set_doc_no(conn, {"order_no": no, "doc_no": "JX1"})  # noqa: SLF001
    assert "参数缺失" in ai._set_doc_no(conn, {"order_no": no})  # noqa: SLF001 - 不传 doc_no 不能当清空
    assert "没有找到" in ai._set_doc_no(conn, {"order_no": "nope", "doc_no": "S9"})  # noqa: SLF001
    assert '"set_doc_no"' in json.dumps(ai.tool_schemas(), ensure_ascii=False)
    # 检索栏解析也认单据号（包含匹配）
    from bll.store import order_filter

    f = order_filter.resolve_filters(conn, order_no="s2026")
    assert f.order_ids == (oid,)


def test_schema_has_change_log_and_doc_no():
    assert "change_log" in db._TABLES  # noqa: SLF001
    assert db._ADDED_COLUMNS["orders"]["doc_no"].startswith("TEXT")  # noqa: SLF001
    schema = db.mysql_schema("erpf_")
    assert any(t == "change_log" for t, _ in schema["tables"])
    assert any(i[0] == "idx_changelog_order" for i in schema["indexes"])


def test_doc_no_clear_reuse_uppercase_and_db_level_uniqueness(conn):
    """清空写回空串并留痕；清掉后同一号可给另一单；整串大写；库层唯一索引兜住绕过应用层的写入。"""
    import sqlite3

    oid1, _ = _order(conn)
    oid2, _ = _order(conn, no="LS260907002", customer="乙客户")
    order_ops.set_doc_no(conn, oid1, "s1-abc")
    assert conn.execute("SELECT doc_no FROM orders WHERE id = ?", (oid1,)).fetchone()["doc_no"] == "S1-ABC"
    assert "已清掉" in order_ops.set_doc_no(conn, oid1, "")
    assert conn.execute("SELECT doc_no FROM orders WHERE id = ?", (oid1,)).fetchone()["doc_no"] == ""
    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid1)]
    assert any("单据号：S1-ABC → （空）" in t for t in texts)
    assert "S1-ABC" in order_ops.set_doc_no(conn, oid2, "S1-ABC")       # 清掉后可给另一单
    with pytest.raises(sqlite3.IntegrityError):                          # 绕过 set_doc_no 也被库层拦
        conn.execute("UPDATE orders SET doc_no = 'S1-ABC' WHERE id = ?", (oid1,))
    conn.rollback()
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('LS3', '丙')")
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('LS4', '丁')")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM orders WHERE doc_no = ''").fetchone()[0] == 3   # 空串可多个


def test_rename_order_moves_archive_folder_and_rewrites_paths(conn, tmp_path, monkeypatch):
    """换单号后 客户/项目/旧单号 目录改名为新单号，files.archive_path 同步改写（一单一个文件夹不拆）。"""
    import bll.sources.importer as imp

    monkeypatch.setattr(imp, "_archive_root", lambda: tmp_path / "archive")
    oid, no = _order(conn, no="LS260907009")
    old_dir = imp.archive_dir_for("甲客户", "项目一", no)
    old_dir.mkdir(parents=True)
    (old_dir / "料单.xls").write_bytes(b"x")
    conn.execute("INSERT INTO files(order_id, src_path, archive_path) VALUES(?, ?, ?)",
                 (oid, str(tmp_path / "src.xls"), str(old_dir / "料单.xls")))
    conn.commit()
    said = order_ops.rename_order_no(conn, oid, "LS260907010")
    assert "归档目录已改名为「LS260907010」" in said and "1 份文件路径" in said
    new_dir = imp.archive_dir_for("甲客户", "项目一", "LS260907010")
    assert new_dir.is_dir() and not old_dir.exists() and (new_dir / "料单.xls").is_file()
    assert conn.execute("SELECT archive_path FROM files WHERE order_id = ?",
                        (oid,)).fetchone()["archive_path"] == str(new_dir / "料单.xls")
    # 没归过文件的单换号：目录本来就没有，什么都不搬、不报错
    oid2, no2 = _order(conn, no="LS260907011", customer="乙客户")
    assert "归档目录" not in order_ops.rename_order_no(conn, oid2, "LS260907012")


def test_mysql_schema_has_doc_no_column_and_unique_index():
    schema = db.mysql_schema("erpf_")
    orders_ddl = dict(schema["tables"])["orders"]
    assert "doc_no VARCHAR(100)" in orders_ddl
    assert any(t == "orders" and c == "doc_no" for t, c, _ in schema["columns"])
    idx = {i[0]: i[2] for i in schema["indexes"]}
    assert idx["idx_orders_docno"].startswith("CREATE INDEX idx_orders_docno ON erpf_orders")
    assert idx["idx_orders_docno_uniq"].startswith("CREATE UNIQUE INDEX idx_orders_docno_uniq ON erpf_orders")
    assert "NULLIF(doc_no" in idx["idx_orders_docno_uniq"]
