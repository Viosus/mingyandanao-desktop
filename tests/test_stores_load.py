"""存储层读接口与幂等测试。

背景（2026-08-28）：stores.py 原先是**纯只写层**，各页面与 AI 工具各自手写 SQL；
且 save_* 不幂等，同一份文件重复导入会让明细行成倍增长。这两条是所有新功能的地基。

本套锁三件事：
1. 存进去能原样读回来（往返一致）；
2. 重复导入不长行（幂等）；
3. 历史任务单的 order_id 能按玻璃编号回填，对不上的保持 NULL（不猜）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db, stores
from schemas.order import (
    CheckFinding,
    CheckReport,
    Contract,
    ContractExtraRow,
    ContractPriceRow,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)


def _conn(tmp_path, name="stores.db"):
    return db.connect(str(tmp_path / name))


def _material(has_price=True) -> MaterialList:
    return MaterialList(
        source_file="料单.xls", project_name="某项目", has_price=has_price,
        sheets=[
            MaterialSheet(sheet_name="1-玻璃单", lines=[
                MaterialLine(seq=1, glass_no="BL-101", product_config="8超白+1.9PVB",
                             width_mm=1736.0, height_mm=4653.8, qty=1,
                             piece_area_m2=8.079, total_area_m2=8.079, unit_price=570.0,
                             drawing_no="BLJG-101", frame_drawing_no="FKJG-101"),
                MaterialLine(seq=2, glass_no="BL-102", width_mm=1615.0, height_mm=4653.8,
                             qty=2, piece_area_m2=7.520, total_area_m2=15.040,
                             unit_price=580.0, drawing_no="BLJG-102J",
                             frame_drawing_no="-", remark="异形"),
            ]),
            MaterialSheet(sheet_name="2-南楼", lines=[
                MaterialLine(seq=1, glass_no="BL-201", width_mm=1736.0, height_mm=3762.0,
                             qty=1, piece_area_m2=6.531, total_area_m2=6.531,
                             unit_price=610.0, drawing_no="BLJG-201"),
            ]),
        ],
    )


def _contract() -> Contract:
    return Contract(
        contract_no="20260814051-1", supplier="锦绣前程玻璃有限责任公司",
        customer="山东冠鲁百川幕墙有限公司", order_date="2026-08-14",
        delivery_date="2026-09-04",
        price_rows=[ContractPriceRow(product_config="8超白", size_tier="6米以内",
                                     area_m2=189.3, unit_price=370.0, amount=70041.0)],
        extra_rows=[ContractExtraRow(name="粘附框共计156.55米", qty=156.55, unit="米",
                                     unit_price=15.0, amount=2348.25)],
        total_area_m2=1283.86, total_amount=622384.45,
        deposit=19000.0, balance_due=603384.45,
        requirements_text="精磨四边。钢化：打CCC标+代码；",
    )


def _task(task_no="JX260801004.1", page_no=4) -> TaskSheet:
    return TaskSheet(
        page_no=page_no, task_no=task_no, quality_grade="B", customer="北京孙建峰",
        project_name="长春万象城DG", salesman="邱爽", order_date="2026-08-01",
        delivery_date="2026-08-08", packaging="不需包装", product_name="19mm超白钢化",
        process_flow=["切割", "磨边", "打孔", "钢化", "包装"],
        remark_raw="切割：使用同厂家同批次原片；\n磨边：精磨四边；",
        total_qty=2, total_area_m2=6.44, total_perimeter_m=17.0,
        lines=[
            TaskLine(seq=2, glass_no="R5夹1孔", width_mm=989.5, height_mm=3259.0,
                     qty=1, area_m2=3.22, perimeter_m=8.5, flow_card="001"),
            TaskLine(seq=1, glass_no="L5夹1孔", width_mm=989.5, height_mm=3259.0,
                     qty=1, area_m2=3.22, perimeter_m=8.5, flow_card="002"),
        ],
    )


# ---------------------------------------------------------------- 往返

def test_material_list_roundtrip(tmp_path) -> None:
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="C-1", customer="某客户")
    stores.save_material_list(conn, _material(), order_id=oid)
    conn.commit()

    got = stores.load_material_lists(conn, order_id=oid)
    assert len(got) == 1
    ml = got[0]
    assert ml.has_price is True
    assert [s.sheet_name for s in ml.sheets] == ["1-玻璃单", "2-南楼"]
    line = ml.sheets[0].lines[0]
    assert line.glass_no == "BL-101"
    assert line.width_mm == 1736.0 and line.height_mm == 4653.8
    assert line.unit_price == 570.0
    assert line.drawing_no == "BLJG-101"
    assert ml.sheets[0].lines[1].remark == "异形"
    conn.close()


def test_material_amount_computed(tmp_path) -> None:
    """DB 存一份行金额（总面积×单价）；缺任一项则留空不编数。"""
    conn = _conn(tmp_path)
    ml = _material()
    ml.sheets[0].lines[1].unit_price = None      # 缺单价
    stores.save_material_list(conn, ml, file_id=1)
    conn.commit()
    rows = conn.execute(
        "SELECT glass_no, amount FROM material_lines ORDER BY id").fetchall()
    by_no = {r["glass_no"]: r["amount"] for r in rows}
    assert by_no["BL-101"] == round(8.079 * 570.0, 2)
    assert by_no["BL-102"] is None               # 缺单价 → 不算
    conn.close()


def test_contract_roundtrip(tmp_path) -> None:
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="20260814051-1")
    stores.save_contract(conn, _contract(), order_id=oid)
    conn.commit()

    got = stores.load_contract(conn, order_id=oid)
    assert got is not None
    assert got.contract_no == "20260814051-1"
    assert got.total_amount == 622384.45
    assert got.deposit == 19000.0
    assert len(got.price_rows) == 1 and got.price_rows[0].unit_price == 370.0
    assert len(got.extra_rows) == 1 and got.extra_rows[0].unit == "米"
    assert "精磨四边" in got.requirements_text

    # 也能按合同号取
    assert stores.load_contract(conn, contract_no="20260814051-1") is not None
    assert stores.load_contract(conn, contract_no="不存在") is None
    conn.close()


def test_task_sheet_roundtrip(tmp_path) -> None:
    conn = _conn(tmp_path)
    stores.save_task_sheet(conn, _task(), file_id=7)
    conn.commit()

    sheets = stores.load_task_sheets(conn, task_no="JX260801004.1")
    assert len(sheets) == 1
    ts = sheets[0]
    assert ts.customer == "北京孙建峰"
    assert ts.process_flow == ["切割", "磨边", "打孔", "钢化", "包装"]
    assert ts.total_area_m2 == 6.44
    assert len(ts.lines) == 2
    assert {ln.glass_no for ln in ts.lines} == {"R5夹1孔", "L5夹1孔"}
    assert "精磨四边" in ts.remark_raw

    # 只要单头时不带明细（列表页更快）
    heads = stores.load_task_sheets(conn, with_lines=False)
    assert heads[0].lines == []
    conn.close()


def test_check_run_roundtrip(tmp_path) -> None:
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="C-9")
    report = CheckReport(
        passed=False, summary="核对 10 条规则，发现 2 处错误、1 处提醒。",
        checked_rules=["area-formula", "perimeter-formula"],
        findings=[
            CheckFinding(rule_id="area-formula", severity="error", message="面积对不上",
                         expected="8.079", actual="8.1", where="料单/1-玻璃单/BL-101"),
            CheckFinding(rule_id="flow-remark-consistency", severity="warning", message="需现场复尺"),
            CheckFinding(rule_id="qty-reconcile", severity="info", message="未提供"),
        ],
    )
    stores.save_check_report(conn, report, order_id=oid)
    conn.commit()

    got = stores.load_check_run(conn, order_id=oid)
    assert got is not None
    run, findings = got
    assert run["passed"] == 0
    assert "2 处错误" in run["summary"]
    # 按 error → warning → info 排序
    assert [f.severity for f in findings] == ["error", "warning", "info"]
    assert findings[0].expected == "8.079"
    assert stores.load_check_run(conn, order_id=99999) is None
    conn.close()


# ---------------------------------------------------------------- 幂等

def test_material_list_import_is_idempotent(tmp_path) -> None:
    """同一份文件重导不长行——原先会成倍增长。"""
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="C-1")
    for _ in range(3):
        stores.save_material_list(conn, _material(), order_id=oid, file_id=42)
    conn.commit()

    assert conn.execute("SELECT COUNT(1) n FROM material_lists").fetchone()["n"] == 1
    assert conn.execute("SELECT COUNT(1) n FROM material_lines").fetchone()["n"] == 3
    conn.close()


def test_material_list_replace_false_appends(tmp_path) -> None:
    """显式关掉幂等时才追加（留给"同一订单多份不同料单"的场景）。"""
    conn = _conn(tmp_path)
    stores.save_material_list(conn, _material(), file_id=1, replace=False)
    stores.save_material_list(conn, _material(), file_id=1, replace=False)
    conn.commit()
    assert conn.execute("SELECT COUNT(1) n FROM material_lists").fetchone()["n"] == 2
    conn.close()


def test_task_sheet_import_is_idempotent(tmp_path) -> None:
    """按 (file_id, page_no) 去重：同一份 PDF 重导不会又插 380 张。"""
    conn = _conn(tmp_path)
    for _ in range(3):
        stores.save_task_sheet(conn, _task(page_no=4), file_id=7)
        stores.save_task_sheet(conn, _task(task_no="JX260801005.1", page_no=5), file_id=7)
    conn.commit()
    assert conn.execute("SELECT COUNT(1) n FROM task_sheets").fetchone()["n"] == 2
    assert conn.execute("SELECT COUNT(1) n FROM task_lines").fetchone()["n"] == 4
    conn.close()


def test_task_sheet_same_no_different_pages_kept(tmp_path) -> None:
    """跨页任务单：同单号多页都要留着（所以键不能只用 task_no）。"""
    conn = _conn(tmp_path)
    stores.save_task_sheet(conn, _task(page_no=35), file_id=7)
    stores.save_task_sheet(conn, _task(page_no=36), file_id=7)
    conn.commit()
    assert conn.execute("SELECT COUNT(1) n FROM task_sheets").fetchone()["n"] == 2
    conn.close()


def test_contract_import_is_idempotent(tmp_path) -> None:
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="20260814051-1")
    for _ in range(3):
        stores.save_contract(conn, _contract(), order_id=oid)
    conn.commit()
    assert conn.execute("SELECT COUNT(1) n FROM contracts").fetchone()["n"] == 1
    conn.close()


# ---------------------------------------------------------------- 订单与客户

def test_load_orders_filters(tmp_path) -> None:
    conn = _conn(tmp_path)
    stores.upsert_order(conn, contract_no="C-1", customer="山东冠鲁", project_name="歇甲庄")
    stores.upsert_order(conn, contract_no="C-2", customer="北京孙建峰", project_name="万象城")
    conn.commit()

    assert len(stores.load_orders(conn)) == 2
    assert len(stores.load_orders(conn, customer="山东冠鲁")) == 1
    assert len(stores.load_orders(conn, keyword="万象")) == 1
    assert len(stores.load_orders(conn, keyword="不存在")) == 0
    assert stores.load_order_by_contract(conn, "C-1")["customer"] == "山东冠鲁"
    assert stores.load_order_by_contract(conn, "C-9") is None
    conn.close()


def test_load_customers_aggregates(tmp_path) -> None:
    conn = _conn(tmp_path)
    stores.upsert_order(conn, contract_no="C-1", customer="山东冠鲁")
    stores.upsert_order(conn, contract_no="C-2", customer="山东冠鲁")
    stores.upsert_order(conn, contract_no="C-3", customer="北京孙建峰")
    conn.commit()
    by_name = {c["customer"]: c["order_count"] for c in stores.load_customers(conn)}
    assert by_name == {"山东冠鲁": 2, "北京孙建峰": 1}
    conn.close()


# ---------------------------------------------------------------- order_id 回填

def test_backfill_links_task_sheets(tmp_path) -> None:
    """历史任务单按玻璃编号归到订单（原先 order_id 恒 NULL）。"""
    conn = _conn(tmp_path)
    oid = stores.upsert_order(conn, contract_no="C-1", customer="山东冠鲁")
    stores.save_material_list(conn, _material(), order_id=oid, file_id=1)

    # 这张任务单的楼层编号能对上料单（带「·1孔」修饰，回填时要剥掉）
    hit = _task(page_no=1)
    hit.lines = [TaskLine(seq=1, glass_no="BL-101·1孔", width_mm=1736.0,
                          height_mm=4653.8, qty=1)]
    stores.save_task_sheet(conn, hit, file_id=9)
    # 这张对不上（别的工程）
    miss = _task(task_no="JX260899001.1", page_no=2)
    miss.lines = [TaskLine(seq=1, glass_no="XX-999", width_mm=100.0, height_mm=100.0, qty=1)]
    stores.save_task_sheet(conn, miss, file_id=9)
    conn.commit()

    assert conn.execute(
        "SELECT COUNT(1) n FROM task_sheets WHERE order_id IS NULL").fetchone()["n"] == 2

    msg = stores.backfill_task_sheet_orders(conn)
    assert "1 张" in msg
    linked = conn.execute(
        "SELECT task_no FROM task_sheets WHERE order_id = ?", (oid,)).fetchall()
    assert len(linked) == 1 and linked[0]["task_no"] == "JX260801004.1"
    # 对不上的保持 NULL——不猜
    assert conn.execute(
        "SELECT COUNT(1) n FROM task_sheets WHERE order_id IS NULL").fetchone()["n"] == 1
    conn.close()


def test_backfill_reports_when_nothing_to_do(tmp_path) -> None:
    conn = _conn(tmp_path)
    msg = stores.backfill_task_sheet_orders(conn)
    assert "无需补录" in msg
    conn.close()


# ---------------------------------------------------------------- 老库迁移

def test_old_db_gets_new_columns(tmp_path) -> None:
    """老库缺列时 ensure_schema 应补上（CREATE TABLE IF NOT EXISTS 加不了列）。"""
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(str(path))
    # 造一个"旧版"files 表：没有 source_id/doc_kind/mtime/size_bytes/review_status
    old.execute("""CREATE TABLE files (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER,
        sha256 TEXT NOT NULL DEFAULT '', src_path TEXT NOT NULL DEFAULT '',
        archive_path TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
        parse_status TEXT NOT NULL DEFAULT 'pending',
        parsed_json TEXT NOT NULL DEFAULT '{}',
        thumbnail_path TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')))""")
    old.execute("INSERT INTO files(kind, src_path) VALUES('material_xls','老数据.xls')")
    old.commit()
    old.close()

    conn = db.connect(str(path))          # 触发迁移
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(files)")}
    assert {"source_id", "doc_kind", "mtime", "size_bytes", "review_status"} <= cols
    # 老数据还在
    assert conn.execute("SELECT COUNT(1) n FROM files").fetchone()["n"] == 1
    assert conn.execute("SELECT src_path FROM files").fetchone()["src_path"] == "老数据.xls"
    conn.close()
