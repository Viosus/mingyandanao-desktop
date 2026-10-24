# -*- coding: utf-8 -*-
"""变更日志（change_log）与订单号——2026-09-07 用户第 2、6、8 条；2026-10-23 起一单只有订单号。

锁：① record 绝不抛、自带 actor；② 建单 / 填改订单号 / 删单 / 归属 / 删文件 / 改类型都留痕；
③ 单据号（S 打头）2026-10-23 弃用：不能填、不能按它找单（原先这份文件叫 test_changelog_and_doc_no）；
④ 按单取日志倒序、describe 说人话；⑤ 订单按日期筛：下单日期空的按建单时间兜底；⑥ order_summary 数量如实。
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


def _order(conn, no="JX260907001", customer="甲客户", project="项目一"):
    return order_ops.create_order(conn, customer=customer, project_name=project, order_no=no)


def test_record_never_raises_and_has_actor(conn):
    changelog.record(conn, action="create_order", entity_kind="order", entity_id=1, order_id=1,
                     field="订单号", new="JX260907001")
    rows = changelog.list_changes(conn)
    assert len(rows) == 1 and rows[0]["actor"] and rows[0]["action_zh"] == "新建订单"
    assert "JX260907001" in rows[0]["text"]
    # 连接坏了也不抛
    class Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("boom")

        def commit(self):
            pass

    changelog.record(Broken(), action="x", entity_kind="order")


def test_old_actions_still_read_in_chinese():
    """老客户端记的几笔（换合同号 / 自动补合同号 / 填单据号）新版照样翻得出中文。"""
    for action in ("rename_order", "assign_order_no", "set_doc_no", "set_order_no", "migrate_order_no"):
        assert changelog.ACTION_ZH.get(action), action


def test_create_set_delete_all_leave_trail(conn):
    oid, no = _order(conn)
    assert "改成「JX260907009」" in order_ops.set_order_no(conn, oid, "JX260907009")
    assert deletes.delete_order(conn, oid).startswith("已删除订单号「JX260907009」")

    actions = [r["action"] for r in changelog.list_changes(conn, order_id=oid)]
    assert actions == ["delete_order", "set_order_no", "create_order"]   # 倒序
    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid)]
    assert any("JX260907001 改成 JX260907009" in t for t in texts)


def test_doc_no_is_retired(conn):
    """2026-10-23 用户「单据号一起弃用」：没有填它的函数，检索栏、按号找单都不认它。"""
    from bll.store import order_filter

    for name in ("set_doc_no", "normalize_doc_no", "find_order_by_any_no"):
        assert not hasattr(order_ops, name), name
    conn.execute("INSERT INTO orders(doc_no, customer) VALUES('S2026-001', '甲')")
    conn.commit()
    assert order_ops.find_visible_order(conn, "S2026-001") is None
    assert order_filter.resolve_filters(conn, order_no="s2026").order_ids == ()


def test_file_move_delete_and_doc_kind_leave_trail(conn, tmp_path):
    oid, _ = _order(conn)
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x" * 10)
    fid = stores.register_file(conn, src_path=f, kind="xls", order_id=None, parse_status="registered")
    conn.commit()
    assert "归到订单号「JX260907001」名下" in order_ops.bind_files(conn, oid, [fid])
    assert "改成「料单」" in stores.set_doc_kind(conn, fid, "material_list")
    assert "不是已登记" in stores.set_doc_kind(conn, fid, "whatever")
    assert "已删除 1 份文件" in deletes.delete_files(conn, [fid], remove_archive=False)
    actions = [r["action"] for r in changelog.list_changes(conn, order_id=oid)]
    assert actions[:3] == ["delete_file", "set_doc_kind", "move_file"]


def test_orders_date_filter_falls_back_to_created_at(conn):
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    order_ops.create_order(conn, customer="甲", order_no="JX260801001", order_date="2026-08-01")
    conn.execute("INSERT INTO orders(order_no, customer, source, created_at)"
                 " VALUES('JX260901001', '乙', 'lkd', '2026-09-01 10:00:00')")   # 镜像来的：下单日期空
    conn.commit()
    got = customer_overview.list_orders(conn, LedgerFilter(date_from="2026-09-01", date_to="2026-09-30"))
    assert [o["order_no"] for o in got] == ["JX260901001"]
    got = customer_overview.list_orders(conn, LedgerFilter(date_from="2026-08-01", date_to="2026-08-31"))
    assert [o["order_no"] for o in got] == ["JX260801001"]
    assert "doc_no" not in got[0] and "contract_no" not in got[0]


def test_order_summary_counts(conn, tmp_path):
    from bll.store import customer_overview

    oid, _ = _order(conn)
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer) VALUES(?, 'JX260907001.1', '甲客户')", (oid,))
    conn.execute("INSERT INTO files(order_id, doc_kind, src_path) VALUES(?, 'export', 'a.docx')", (oid,))
    conn.execute("INSERT INTO files(order_id, doc_kind, src_path) VALUES(?, 'drawing', 'b.dxf')", (oid,))
    conn.commit()
    s = customer_overview.order_summary(conn, oid)
    # outputs = 本系统出的四种产物合计（2026-10-04 第五波 W21，exports 只数导出文书）
    assert s == {"task_sheets": 1, "material_lists": 0, "contracts": 0, "files": 1, "quotes": 0, "exports": 1,
                 "outputs": 1}


def test_schema_has_change_log_and_order_no():
    assert "change_log" in db._TABLES  # noqa: SLF001
    assert db._ADDED_COLUMNS["orders"]["order_no"].startswith("TEXT")  # noqa: SLF001
    schema = db.mysql_schema("erpf_")
    assert any(t == "change_log" for t, _ in schema["tables"])
    assert any(i[0] == "idx_changelog_order" for i in schema["indexes"])


def test_changing_the_number_moves_the_old_archive_folder(conn, tmp_path, monkeypatch):
    """改订单号后 客户/项目/旧号 目录改名为新号，files.archive_path 同步改写（一单一个文件夹不拆）。"""
    import bll.sources.importer as imp

    monkeypatch.setattr(imp, "_archive_root", lambda: tmp_path / "archive")
    oid, no = _order(conn, no="JX260907009")
    old_dir = imp.archive_dir_for("甲客户", "项目一", no)
    old_dir.mkdir(parents=True)
    (old_dir / "料单.xls").write_bytes(b"x")
    conn.execute("INSERT INTO files(order_id, src_path, archive_path) VALUES(?, ?, ?)",
                 (oid, str(tmp_path / "src.xls"), str(old_dir / "料单.xls")))
    conn.commit()
    said = order_ops.set_order_no(conn, oid, "JX260907010")
    assert "归档目录已改名为「JX260907010」" in said and "1 份文件路径" in said
    new_dir = imp.archive_dir_for("甲客户", "项目一", "JX260907010")
    assert new_dir.is_dir() and not old_dir.exists() and (new_dir / "料单.xls").is_file()
    assert conn.execute("SELECT archive_path FROM files WHERE order_id = ?",
                        (oid,)).fetchone()["archive_path"] == str(new_dir / "料单.xls")
    # 没归过文件的单改号：目录本来就没有，什么都不搬、不报错
    oid2, _ = _order(conn, no="JX260907011", customer="乙客户")
    assert "归档目录" not in order_ops.set_order_no(conn, oid2, "JX260907012")


def test_mysql_schema_has_order_no_column_and_unique_index():
    schema = db.mysql_schema("erpf_")
    orders_ddl = dict(schema["tables"])["orders"]
    assert "order_no VARCHAR(100)" in orders_ddl
    assert any(t == "orders" and c == "order_no" for t, c, _ in schema["columns"])
    idx = {i[0]: i[2] for i in schema["indexes"]}
    assert idx["idx_orders_orderno"].startswith("CREATE INDEX idx_orders_orderno ON erpf_orders")
    assert idx["idx_orders_orderno_uniq"].startswith("CREATE UNIQUE INDEX idx_orders_orderno_uniq ON erpf_orders")
    assert "NULLIF(order_no" in idx["idx_orders_orderno_uniq"]
    # 老列的索引还在（给还没升级的客户端）
    assert "idx_orders_docno_uniq" in idx and "idx_orders_contract_uniq" in idx
