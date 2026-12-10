"""订单号与归属（bll/store/order_ops.py，2026-09-04 用户第 3、4 条；2026-10-23 起一单只有订单号——
ERP 的 JX 号，没有就空着，不再出 LS 临时号，见 tests/test_order_no_only.py）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import clock  # noqa: E402
from bll.store import chat_records, db, order_ops  # noqa: E402


def test_create_order_validates_and_registers_customer():
    conn = db.connect(":memory:")
    with pytest.raises(ValueError, match="客户名"):
        order_ops.create_order(conn, customer="")
    with pytest.raises(ValueError, match="日期"):
        order_ops.create_order(conn, customer="甲", delivery_date="2026/9/4")

    oid, no = order_ops.create_order(conn, customer="甲", project_name="项目一",
                                     delivery_date="2026-09-20", order_no="JX260904001")
    row = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone())
    assert row["order_no"] == no == "JX260904001" and row["customer"] == "甲" and row["status"] == "collecting"
    # 默认下单日期按**厂里的日期**（北京时间）算，不跟本机时区走（2026-09-11）
    assert row["order_date"] == clock.today_str()
    assert conn.execute("SELECT COUNT(*) FROM customers WHERE name='甲'").fetchone()[0] == 1

    with pytest.raises(ValueError, match="已经有一单"):
        order_ops.create_order(conn, customer="甲", order_no=no)
    assert order_ops.find_order(conn, no)["id"] == oid
    assert order_ops.find_order(conn, "没有的") is None
    conn.close()


def test_orders_for_selector_and_label():
    conn = db.connect(":memory:")
    order_ops.create_order(conn, customer="甲", project_name="A", order_date="2026-09-01",
                           order_no="JX260901001")
    order_ops.create_order(conn, customer="甲", order_date="2026-09-03", order_no="JX260903001")
    order_ops.create_order(conn, customer="乙", project_name="B")
    rows = order_ops.orders_for_selector(conn, ["甲"])
    assert [r["order_no"] for r in rows] == ["JX260903001", "JX260901001"]        # 最近的在前
    assert order_ops.order_label(rows[1]) == "JX260901001 · A"
    assert order_ops.order_label(rows[0]) == "JX260903001"
    everyone = order_ops.orders_for_selector(conn, [])
    assert len(everyone) == 3
    # 没有订单号的单：照实写「未提供」，用客户与项目认
    blank = next(r for r in everyone if not r["order_no"])
    assert order_ops.order_label(blank) == "订单号未提供 · 乙 · B"
    conn.close()


def test_bind_and_unbind_files_chat_task_sheets():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲", order_no="JX260901001")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','D:/a.dwg')").lastrowid
    mid = chat_records.add_message(conn, customer="甲", sender="张三", content="hi",
                                   sent_at="2026-09-01 10:00:00")
    tid = conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('T1','甲')").lastrowid
    conn.commit()

    assert "归到订单号「JX260901001」名下" in order_ops.bind_files(conn, oid, [fid])
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] == oid
    assert "归到订单号「JX260901001」名下" in order_ops.bind_chat_messages(conn, oid, [mid])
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
    oid, no = order_ops.create_order(conn, customer="甲")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','料单.xls')").lastrowid
    conn.execute("INSERT INTO material_lists(file_id) VALUES(?)", (fid,))
    conn.execute("INSERT INTO contracts(scan_file_id) VALUES(?)", (fid,))
    conn.execute("INSERT INTO task_sheets(task_no, customer, file_id) VALUES('T1','甲',?)", (fid,))
    conn.commit()
    said = order_ops.bind_files(conn, oid, [fid])
    assert "1 份料单" in said and "1 份合同" in said and "1 张任务单" in said
    assert "「甲」这一单（订单号未提供）" in said            # 没号的单用客户认
    for table in ("material_lists", "contracts", "task_sheets"):
        assert conn.execute(f"SELECT order_id FROM {table}").fetchone()[0] == oid, table
    order_ops.bind_files(conn, None, [fid])
    for table in ("material_lists", "contracts", "task_sheets", "files"):
        assert conn.execute(f"SELECT order_id FROM {table}").fetchone()[0] is None, table
    conn.close()


def test_set_order_no_fills_the_number_when_it_arrives():
    """2026-09-06 用户「单号在 ERP 录入前就是选填的」；2026-10-23 起没号就空着（不再出 LS 临时号），
    客户确认、ERP 录入拿到 JX 号后填上。只动订单号那一格，名下资料靠 order_id 关联不受影响。"""
    conn = db.connect(":memory:")
    oid, blank = order_ops.create_order(conn, customer="甲公司", project_name="一期")
    assert blank == ""
    fid = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('x','a.xls',?)",
                       (oid,)).lastrowid
    conn.execute("INSERT INTO task_sheets(task_no, customer, order_id) VALUES('JX260901001.1','甲公司',?)",
                 (oid,))
    conn.commit()

    said = order_ops.set_order_no(conn, oid, "JX260901001")
    assert "已填上「JX260901001」" in said and "一条都没动" in said
    row = order_ops.find_order(conn, "JX260901001")
    assert row["id"] == oid
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] == oid
    assert conn.execute("SELECT COUNT(*) FROM task_sheets WHERE order_id=?", (oid,)).fetchone()[0] == 1

    # JX 号只核形态（不再要求库里先有）；不是订单号形态的拒
    assert "改成「JX260999999」" in order_ops.set_order_no(conn, oid, "JX260999999")
    with pytest.raises(ValueError, match="不是订单号的形态"):
        order_ops.set_order_no(conn, oid, "LS260906001")
    _oid2, _ = order_ops.create_order(conn, customer="乙公司", order_no="JX260901002")
    with pytest.raises(ValueError, match="另一单"):        # 撞号
        order_ops.set_order_no(conn, oid, "JX260901002")
    assert "没有改动" in order_ops.set_order_no(conn, oid, "JX260999999")
    assert "已清掉" in order_ops.set_order_no(conn, oid, "  ")
    conn.close()


def test_ai_cannot_change_the_order_number():
    """订单号不走「改订单字段」那一条（填 / 改订单号走 `set_order_no`，带形态与一号一单的校验）。"""
    for key in ("order_no", "contract_no", "doc_no"):
        assert key not in order_ops.ORDER_FIELDS
        assert "不允许" in order_ops.validate_order_field(key, "JX260901001")


def test_validate_order_field():
    assert order_ops.validate_order_field("order_date", "2026-09-04") == ""
    assert "YYYY-MM-DD" in order_ops.validate_order_field("delivery_date", "下周")
    assert "空" in order_ops.validate_order_field("customer", "  ")
    assert "不允许" in order_ops.validate_order_field("total_amount", "1")
    assert order_ops.validate_order_field("project_name", "") == ""


# ---------------------------------------------------------------- 一号一单（2026-09-11 用户「此号必须 one-to-one」）

def test_two_orders_can_never_share_an_order_no():
    """一号一单是**库层**的事：应用层查重拦不住多机并发，唯一索引才拦得住。"""
    import sqlite3

    conn = db.connect(":memory:")
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260901001','甲')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260901001','乙')")
    # 空号不受限：还没有 JX 号的单可以并存
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('','丙')")
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('','丁')")
    conn.commit()
    conn.close()


def test_new_order_from_a_document_has_no_number():
    """导入的合同没挂到哪一单时另立的那一单：订单号空着（2026-10-23 起不再当场补 LS 临时号）。"""
    from bll.store import stores

    conn = db.connect(":memory:")
    oid = stores.insert_order(conn, customer="金昌达")
    conn.commit()
    row = conn.execute("SELECT order_no, contract_no FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_no"] == "" and row["contract_no"] == ""
    conn.close()


def test_duplicate_number_never_reaches_the_user_as_a_crash():
    """库层唯一索引撞号时必须说中文人话，不能把 IntegrityError 抛到界面上。

    界面那层只接 ValueError 与 OSError；订单号有库层唯一索引，并发撞号会抛
    IntegrityError，不翻译的话用户看到的就是一个崩溃（铁律 6）。
    """
    import sqlite3

    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", order_no="JX260901001")
    order_ops.create_order(conn, customer="乙", order_no="JX260901002")

    # 应用层的查重先兜住
    with pytest.raises(ValueError, match="已经有一单"):
        order_ops.create_order(conn, customer="丙", order_no="JX260901001")
    with pytest.raises(ValueError, match="另一单"):
        order_ops.set_order_no(conn, oid, "JX260901002")

    # 查重被绕过时（模拟另一台机器抢先占号）：仍然是 ValueError + 中文，不是 IntegrityError
    import bll.store.order_ops as mod

    real_find = mod.find_order
    try:
        mod.find_order = lambda *a, **k: None
        with pytest.raises(ValueError) as e1:
            order_ops.create_order(conn, customer="丁", order_no="JX260901001")
        assert "只能对一单" in str(e1.value)
        with pytest.raises(ValueError) as e2:
            order_ops.set_order_no(conn, oid, "JX260901002")
        assert "只能对一单" in str(e2.value)
    finally:
        mod.find_order = real_find

    assert not isinstance(e1.value, sqlite3.IntegrityError)
    conn.close()


def test_the_local_folder_lookup_is_gone(tmp_path):
    """「打开订单文件夹」那一族（按 files.archive_path 在本机找目录）2026-09-15 整个删掉。

    它曾经是「有归档记录就绝不能说没有文件」（2026-09-11 铁律 3 那次事故）的修补对象——
    现在这条口径挪到了 AI 的 `order_files` / `get_order`（tests/test_ai_file_tools.py），
    文件在不在以库里的记录为准，本机目录建没建不再说明任何事。
    """
    from bll import files_open

    for name in ("order_folder_of", "open_order_folder", "open_folder", "reveal_in_explorer",
                 "_local_only_path", "file_paths"):
        assert not hasattr(files_open, name), f"本机盘那条路 {name} 又长回来了"


# ---------------------------------------------------------------- 按订单号采用（2026-10-14 挪进本模块）

def test_adopt_order_fills_blanks_but_never_overwrites():
    """`adopt_order` 2026-10-14 从 `bll/erp_link/orders.py` 挪来（只碰本库）：已有的单只补空着的格子。"""
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲公司", order_no="JX260905001")
    conn.execute("UPDATE orders SET project_name = '运营改过的', order_date = '' WHERE id = ?", (oid,))
    conn.commit()
    same, created = order_ops.adopt_order(conn, "JX260905001", customer="别的名", project_name="别的项目",
                                          order_date="2026-01-01", source="lkd", external_ref="x")
    assert same == oid and not created
    row = order_ops.find_order(conn, "JX260905001")
    assert row["customer"] == "甲公司" and row["project_name"] == "运营改过的"
    assert row["order_date"] == "2026-01-01", "空着的字段才补"

    new_id, created = order_ops.adopt_order(conn, "JX260801001", customer="乙公司", project_name="一期",
                                            source="lkd", external_ref="task_sheet")
    assert created and new_id != oid
    row = order_ops.find_order(conn, "JX260801001")
    assert row["order_no"] == "JX260801001" and row["external_ref"] == "task_sheet" and row["source"] == "lkd"
    with pytest.raises(ValueError, match="不是订单号的形态"):
        order_ops.adopt_order(conn, "LS260905001")
    assert conn.execute("SELECT COUNT(*) FROM customers WHERE name='乙公司'").fetchone()[0] == 1
    conn.close()


def test_importer_adopts_jx_from_task_sheet():
    from bll.sources.importer import adopt_order_for_sheet
    from schemas.order import TaskSheet

    conn = db.connect(":memory:")
    ts = TaskSheet(task_no="JX260801001.1", customer="甲公司", project_name="一期", order_date="2026-08-01")
    oid, created = adopt_order_for_sheet(conn, ts)
    assert created and oid
    row = order_ops.find_order(conn, "JX260801001")
    assert row["id"] == oid and row["source"] == "lkd" and row["external_ref"] == "task_sheet"
    assert row["customer"] == "甲公司" and row["project_name"] == "一期"
    oid2, created2 = adopt_order_for_sheet(conn, TaskSheet(task_no="JX260801001.2", customer="甲公司"))
    assert oid2 == oid and not created2
    assert adopt_order_for_sheet(conn, TaskSheet(task_no="T-1", customer="甲公司")) == (None, False)
    assert adopt_order_for_sheet(conn, TaskSheet(task_no="", customer="甲公司")) == (None, False)
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    conn.close()


def test_import_task_sheet_pdf_binds_sheets_to_adopted_order(monkeypatch, tmp_path):
    from bll.parsers import pdf_task_sheet
    from bll.sources import importer
    from schemas.order import TaskSheet

    conn = db.connect(":memory:")
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    # 只换 order_no 那一段（采不采用 JX 号每次现读）；数据盘根由 conftest 换
    monkeypatch.setattr(importer, "load_app_config",
                        lambda: {"order_no": {"adopt_from_task_sheets": True}})
    sheets = [TaskSheet(task_no="JX260801001.1", customer="甲公司", project_name="一期"),
              TaskSheet(task_no="JX260801001.2", customer="甲公司", project_name="一期")]
    monkeypatch.setattr(pdf_task_sheet, "parse_task_sheets", lambda path: sheets)
    pdf = tmp_path / "ReportServer.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    res = importer._import_task_sheets(conn, pdf, "pdf", "task_sheet", None, None)   # noqa: SLF001
    assert res.ok and "已入库生产任务单 2 张" in res.message
    assert "按订单号归到 1 单（新建 1 单）" in res.message
    oid = order_ops.find_order(conn, "JX260801001")["id"]
    assert res.order_id == oid
    assert [r[0] for r in conn.execute("SELECT order_id FROM task_sheets")] == [oid, oid]
    assert conn.execute("SELECT order_id FROM files WHERE id = ?", (res.file_id,)).fetchone()[0] == oid

    # 配置关掉就不采用（每次现读）
    monkeypatch.setattr(importer, "load_app_config",
                        lambda: {"order_no": {"adopt_from_task_sheets": False}})
    conn.execute("DELETE FROM task_sheets")
    conn.execute("DELETE FROM files")
    conn.commit()
    res2 = importer._import_task_sheets(conn, pdf, "pdf", "task_sheet", None, None)   # noqa: SLF001
    assert res2.ok and "归到" not in res2.message and res2.order_id is None
    conn.close()
