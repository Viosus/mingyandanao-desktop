"""单号出号与归属（bll/store/order_ops.py，2026-09-04 用户第 3、4 条）。"""

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, db, order_ops  # noqa: E402


def test_generate_order_no_follows_rule_and_skips_taken(monkeypatch):
    monkeypatch.setattr(order_ops, "load_app_config", lambda: {
        "order_no": {"prefix": "LS", "date_format": "%y%m%d", "seq_digits": 3}})
    conn = db.connect(":memory:")
    when = datetime(2026, 9, 4, 10, 0)
    assert order_ops.generate_order_no(conn, when) == "LS260904001"
    oid, no = order_ops.create_order(conn, customer="山东冠鲁玻璃", contract_no="LS260904001")
    assert no == "LS260904001" and oid > 0
    assert order_ops.generate_order_no(conn, when) == "LS260904002"
    # 换一天从 001 重来
    assert order_ops.generate_order_no(conn, datetime(2026, 9, 5)) == "LS260905001"
    conn.close()


def test_rule_falls_back_when_config_broken(monkeypatch):
    monkeypatch.setattr(order_ops, "load_app_config", lambda: {"order_no": {"seq_digits": "x"}})
    rule = order_ops.order_no_rule()
    assert rule["seq_digits"] == 3 and rule["prefix"] == "LS"
    assert rule["external_pattern"] == r"^JX\d{9}$"


def test_jx_numbers_are_adopted_not_generated(monkeypatch):
    """2026-09-05 拍板：JX 号由 LKD ERP 出，ERPF 只采用不生成。"""
    conn = db.connect(":memory:")
    assert order_ops.is_external_order_no("JX260904001")
    assert not order_ops.is_external_order_no("LS260904001") and not order_ops.is_external_order_no("JX-1")

    # 库里查不到的 JX 号不许当单号
    with pytest.raises(ValueError, match="只能采用"):
        order_ops.create_order(conn, customer="甲", contract_no="JX260904001")
    # 任务单里有 JX260904001.1 → 订单号 JX260904001 可以采用
    conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('JX260904001.1','甲')")
    conn.commit()
    oid, no = order_ops.create_order(conn, customer="甲", contract_no="JX260904001")
    assert no == "JX260904001" and order_ops.external_order_exists(conn, "JX260904001")

    # 前缀被改成会撞 JX 形态时，出号直接拒绝，绝不生成 JX
    monkeypatch.setattr(order_ops, "load_app_config", lambda: {"order_no": {"prefix": "JX"}})
    with pytest.raises(ValueError, match="撞上"):
        order_ops.generate_order_no(conn, datetime(2026, 9, 5))
    conn.close()


def test_create_order_validates_and_registers_customer():
    conn = db.connect(":memory:")
    with pytest.raises(ValueError, match="客户名"):
        order_ops.create_order(conn, customer="")
    with pytest.raises(ValueError, match="日期"):
        order_ops.create_order(conn, customer="甲", delivery_date="2026/9/4")

    oid, no = order_ops.create_order(conn, customer="甲", project_name="项目一",
                                     delivery_date="2026-09-20")
    row = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone())
    assert row["contract_no"] == no and row["customer"] == "甲" and row["status"] == "draft"
    assert row["order_date"] == datetime.now().strftime("%Y-%m-%d")
    assert conn.execute("SELECT COUNT(*) FROM customers WHERE name='甲'").fetchone()[0] == 1

    with pytest.raises(ValueError, match="已存在"):
        order_ops.create_order(conn, customer="甲", contract_no=no)
    assert order_ops.find_order(conn, no)["id"] == oid
    assert order_ops.find_order(conn, "没有的") is None
    conn.close()


def test_orders_for_selector_and_label():
    conn = db.connect(":memory:")
    order_ops.create_order(conn, customer="甲", project_name="A", order_date="2026-09-01",
                           contract_no="N1")
    order_ops.create_order(conn, customer="甲", order_date="2026-09-03", contract_no="N2")
    order_ops.create_order(conn, customer="乙", contract_no="N3")
    rows = order_ops.orders_for_selector(conn, ["甲"])
    assert [r["contract_no"] for r in rows] == ["N2", "N1"]        # 最近的在前
    assert order_ops.order_label(rows[1]) == "N1 · A"
    assert order_ops.order_label(rows[0]) == "N2"
    assert len(order_ops.orders_for_selector(conn, [])) == 3
    conn.close()


def test_bind_and_unbind_files_chat_task_sheets():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲", contract_no="N1")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','D:/a.dwg')").lastrowid
    mid = chat_records.add_message(conn, customer="甲", sender="张三", content="hi",
                                   sent_at="2026-09-01 10:00:00")
    tid = conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('T1','甲')").lastrowid
    conn.commit()

    assert "归到单号「N1」" in order_ops.bind_files(conn, oid, [fid])
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] == oid
    assert "归到单号「N1」" in order_ops.bind_chat_messages(conn, oid, [mid])
    assert conn.execute("SELECT order_id FROM chat_messages WHERE id=?", (mid,)).fetchone()[0] == oid
    said = order_ops.bind_task_sheets(conn, oid, [tid])
    assert said and conn.execute("SELECT order_id FROM task_sheets WHERE id=?", (tid,)).fetchone()[0] == oid

    assert "取消" in order_ops.bind_files(conn, None, [fid])
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] is None
    with pytest.raises(ValueError, match="没有 id"):
        order_ops.bind_files(conn, 999, [fid])
    assert "没有给出" in order_ops.bind_files(conn, oid, [])

    # 不存在的任务单 id 不报假成功
    said = order_ops.bind_task_sheets(conn, oid, [tid, 9999])
    assert "9999" in said and "不存在" in said
    assert "没有找到这些任务单" in order_ops.bind_task_sheets(conn, oid, [8888])
    conn.close()


def test_bind_files_propagates_to_parsed_content():
    """复核意见：files.order_id 与 material_lists/contracts/task_sheets 的 order_id 是不同列，
    归属文件必须连带，否则订单文书仍无明细。"""
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲", contract_no="N1")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','料单.xls')").lastrowid
    conn.execute("INSERT INTO material_lists(file_id) VALUES(?)", (fid,))
    conn.execute("INSERT INTO contracts(scan_file_id, contract_no) VALUES(?, 'C')", (fid,))
    conn.execute("INSERT INTO task_sheets(task_no, customer, file_id) VALUES('T1','甲',?)", (fid,))
    conn.commit()
    said = order_ops.bind_files(conn, oid, [fid])
    assert "1 份料单" in said and "1 份合同" in said and "1 张任务单" in said
    for table in ("material_lists", "contracts", "task_sheets"):
        assert conn.execute(f"SELECT order_id FROM {table}").fetchone()[0] == oid, table
    order_ops.bind_files(conn, None, [fid])
    for table in ("material_lists", "contracts", "task_sheets", "files"):
        assert conn.execute(f"SELECT order_id FROM {table}").fetchone()[0] is None, table
    conn.close()


def test_rename_order_no_swaps_temp_for_erp_number():
    """2026-09-06 用户「单号在 ERP 录入前就是选填的」：先用 LS 占位出订单文书，
    客户确认、ERP 录入拿到 JX 号后换过来。只动单号那一格，名下资料靠 order_id 关联不受影响。"""
    conn = db.connect(":memory:")
    oid, temp = order_ops.create_order(conn, customer="甲公司", project_name="一期")
    assert temp.startswith("LS")
    fid = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('x','a.xls',?)",
                       (oid,)).lastrowid
    conn.execute("INSERT INTO task_sheets(task_no, customer, order_id) VALUES('JX260901001.1','甲公司',?)",
                 (oid,))
    conn.commit()

    said = order_ops.rename_order_no(conn, oid, "JX260901001")   # 任务单里查得到这个号
    assert f"已从「{temp}」换成「JX260901001」" in said and "一条都没动" in said
    row = order_ops.find_order(conn, "JX260901001")
    assert row["id"] == oid and row["external_order_no"] == "JX260901001" and row["source"] == "lkd"
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] == oid
    assert conn.execute("SELECT COUNT(*) FROM task_sheets WHERE order_id=?", (oid,)).fetchone()[0] == 1
    assert order_ops.find_order(conn, temp) is None

    with pytest.raises(ValueError, match="查不到"):          # 只采用不生成
        order_ops.rename_order_no(conn, oid, "JX260999999")
    with pytest.raises(ValueError, match="不能换回临时号"):
        order_ops.rename_order_no(conn, oid, "LS260906001")
    _oid2, temp2 = order_ops.create_order(conn, customer="乙公司")
    with pytest.raises(ValueError, match="已经有了"):        # 撞号
        order_ops.rename_order_no(conn, oid, temp2)
    assert "没有改动" in order_ops.rename_order_no(conn, oid, "JX260901001")
    with pytest.raises(ValueError, match="不能为空"):
        order_ops.rename_order_no(conn, oid, "  ")
    conn.close()


def test_ai_cannot_change_the_order_number():
    """换单号是人的动作：`contract_no` 不在 AI 可改字段白名单里（JX 号是 ERP 的事实）。"""
    assert "contract_no" not in order_ops.ORDER_FIELDS
    assert "不允许" in order_ops.validate_order_field("contract_no", "JX260901001")


def test_validate_order_field():
    assert order_ops.validate_order_field("order_date", "2026-09-04") == ""
    assert "YYYY-MM-DD" in order_ops.validate_order_field("delivery_date", "下周")
    assert "空" in order_ops.validate_order_field("customer", "  ")
    assert "不允许" in order_ops.validate_order_field("total_amount", "1")
    assert order_ops.validate_order_field("project_name", "") == ""
