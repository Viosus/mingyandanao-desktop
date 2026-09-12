"""单号出号与归属（bll/store/order_ops.py，2026-09-04 用户第 3、4 条）。"""

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import clock  # noqa: E402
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
    # 默认下单日期按**厂里的日期**（北京时间）算，不跟本机时区走（2026-09-11）
    assert row["order_date"] == clock.today_str()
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

    assert "归到合同号「N1」" in order_ops.bind_files(conn, oid, [fid])
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] == oid
    assert "归到合同号「N1」" in order_ops.bind_chat_messages(conn, oid, [mid])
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


# ---------------------------------------------------------------- 自动补合同号（2026-09-11 用户第 1 条）

def test_missing_order_no_is_filled_with_a_temp_ls_number():
    """「如果没有单号，则自动添加一个 LS 单号」——插件/老数据直接写库的那些单靠这条兜底。"""
    conn = db.connect(":memory:")
    ids = []
    for customer in ("甲公司", "乙公司", "丙公司"):
        ids.append(int(conn.execute(
            "INSERT INTO orders(contract_no, customer) VALUES('', ?)", (customer,)).lastrowid))
    conn.commit()

    filled = order_ops.assign_missing_order_nos(conn)
    assert [oid for oid, _no in filled] == ids
    nos = [no for _oid, no in filled]
    assert all(no.startswith("LS") for no in nos)
    # one-to-one：三单三个号，一个都不重
    assert len(set(nos)) == 3
    # 幂等：再跑一遍不补也不换
    assert order_ops.assign_missing_order_nos(conn) == []
    again = [str(r["contract_no"]) for r in conn.execute(
        "SELECT contract_no FROM orders ORDER BY id")]
    assert again == nos
    conn.close()


def test_assign_order_no_never_touches_an_order_that_has_one():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲公司", contract_no="JX-KEEP")
    assert order_ops.assign_order_no(conn, oid) == "JX-KEEP" == no
    conn.close()


def test_two_orders_can_never_share_a_contract_no():
    """一号一单是**库层**的事：应用层查重拦不住多机并发，唯一索引才拦得住。"""
    import sqlite3

    conn = db.connect(":memory:")
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('LS-1','甲')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('LS-1','乙')")
    # 空号不受限：补号失败的单可以并存，等着下一次补
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('','丙')")
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('','丁')")
    conn.commit()
    conn.close()


def test_new_order_from_a_document_gets_a_number_on_the_spot():
    """合同上没有合同号时 upsert_order 新立的那一单，当场就有号（不再是「未提供」）。"""
    from bll.store import stores

    conn = db.connect(":memory:")
    oid = stores.upsert_order(conn, contract_no="", customer="金昌达")
    conn.commit()
    no = str(conn.execute("SELECT contract_no FROM orders WHERE id = ?", (oid,)).fetchone()[0])
    assert no.startswith("LS")
    conn.close()


def test_duplicate_number_never_reaches_the_user_as_a_crash():
    """库层唯一索引撞号时必须说中文人话，不能把 IntegrityError 抛到界面上。

    界面那层（activity/orders_activity.create_order_no / rename_current_order）只接
    ValueError 与 OSError；2026-09-11 加了合同号唯一索引之后，并发撞号会抛
    IntegrityError，不翻译的话用户看到的就是一个崩溃（铁律 6）。
    """
    import sqlite3

    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", contract_no="DUP-1")
    order_ops.create_order(conn, customer="乙", contract_no="DUP-2")

    # 应用层的查重先兜住（原有行为，不变）
    with pytest.raises(ValueError, match="已存在"):
        order_ops.create_order(conn, customer="丙", contract_no="DUP-1")
    with pytest.raises(ValueError, match="已经有了"):
        order_ops.rename_order_no(conn, oid, "DUP-2")

    # 查重被绕过时（模拟另一台机器抢先占号）：仍然是 ValueError + 中文，不是 IntegrityError
    import bll.store.order_ops as mod

    real_find = mod.find_order
    try:
        mod.find_order = lambda *a, **k: None
        with pytest.raises(ValueError) as e1:
            order_ops.create_order(conn, customer="丁", contract_no="DUP-1")
        assert "只能对一单" in str(e1.value)
        with pytest.raises(ValueError) as e2:
            order_ops.rename_order_no(conn, oid, "DUP-2")
        assert "只能对一单" in str(e2.value)
    finally:
        mod.find_order = real_find

    assert not isinstance(e1.value, sqlite3.IntegrityError)
    conn.close()


def test_folder_lookup_never_claims_an_order_has_no_files(tmp_path, monkeypatch):
    """有归档记录就绝不能说「还没有文件归到它名下」（铁律 3）。

    2026-09-11 真机上真的发生了：补 LS 号只写号、不搬归档目录（rename_order_no 是搬的），
    再叠加数据盘从 D 换到 E，于是算出来的目录和文件实际所在的目录两头都对不上，
    「打开订单文件夹」对着 4 份文件的单答「还没有文件归到它名下」。
    """
    from bll import files_open
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    # order_folder_of 自己开连接、用完就 close，所以不能把同一个连接塞给它
    db_path = str(tmp_path / "f.db")
    real_connect = db.connect
    db.connect(db_path).close()
    monkeypatch.setattr(db, "connect", lambda p=None: real_connect(db_path))
    conn = real_connect(db_path)
    oid, no = order_ops.create_order(conn, customer="甲公司", project_name="一期",
                                     contract_no="LS-F1")

    # ① 真的没有文件：照旧说「还没建」
    folder, why = files_open.order_folder_of({"order_id": oid})
    assert folder == "" and "还没有文件归到它名下" in why

    # ② 有文件、但归档目录在别处且**盘上还在**：退回那个目录并说明
    other = tmp_path / "archive" / "甲公司" / "一期" / "未分类"
    other.mkdir(parents=True)
    (other / "料单.xlsx").write_bytes(b"x")
    conn.execute("INSERT INTO files(order_id, archive_path, kind) VALUES(?,?,'material_xls')",
                 (oid, str(other / "料单.xlsx")))
    conn.commit()
    folder, why = files_open.order_folder_of({"order_id": oid})
    assert folder == str(other) and "不一致" in why

    # ③ 有文件、但那个目录在这台机器上没了（换过数据盘）：如实报，**不许说没有文件**
    (other / "料单.xlsx").unlink()
    other.rmdir()
    folder, why = files_open.order_folder_of({"order_id": oid})
    assert folder == ""
    assert "1 份文件登记在案" in why and "找不到" in why
    assert "还没有文件归到它名下" not in why

    # ④ 算出来的目录有了、但还有文件留在别处：两边都要说
    want = tmp_path / "archive" / "甲公司" / "一期" / no
    want.mkdir(parents=True)
    other.mkdir(parents=True)
    (other / "料单.xlsx").write_bytes(b"x")
    folder, why = files_open.order_folder_of({"order_id": oid})
    assert folder == str(want) and "还有文件在别的目录" in why
    conn.close()
