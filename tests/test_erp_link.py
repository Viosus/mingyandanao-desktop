"""与综合管理系统联动（bll/erp_link，2026-09-05 共库）：零联网，在 SQLite 里建同名若依表当替身。

锁：
- 客户以 CRM 为准：新建档、补 crm_customer_id，不动已有别名/备注；重复同步不重复插。
- JX 号只采用不生成：班组订单 / 补片表 / 任务单 PDF 三条路都能采用，已有单只补空字段不覆盖。
- 图纸 URL 登记幂等；下载只认白名单主机，落到数据盘归档并回填 archive_path。
- CRM 跟进只读镜像；ERPF 里删不掉（如实说）；对不上客户的如实数出来。
- 对方表读不了逐步如实说，不拖垮整次同步；AI 工具 sync_crm 是写工具且不缩表。
"""

import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.erp_link import customers as ec  # noqa: E402
from bll.erp_link import drawings, follow_ups, orders as eo, sync  # noqa: E402
from bll.store import chat_records, db, deletes, order_ops  # noqa: E402

_RUOYI_DDL = (
    "CREATE TABLE tb_hrmcrm_customer(customer_id INTEGER PRIMARY KEY, customer_name TEXT,"
    " del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmpdteam_order(pdteam_id INTEGER PRIMARY KEY, order_no TEXT, customer TEXT,"
    " project_name TEXT, order_date TEXT, drawing_url TEXT, del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_api_erp_bupian(id INTEGER PRIMARY KEY, sodjno TEXT, scdjno TEXT, ctname TEXT,"
    " projectname TEXT, del_flag TEXT DEFAULT '0')",
    # 2026-09-06：这张替身表原先多建了一列 del_flag，真库（RDS 与 ECS）根本没有——
    # 于是 pull_follow_ups 的 SQL 带着 del_flag 过滤，测试全绿、真库上 1054。替身照真表建。
    "CREATE TABLE tb_hrmcrm_follow_up(follow_id INTEGER PRIMARY KEY, owner_type TEXT, owner_id INTEGER,"
    " follow_type TEXT, follow_time TEXT, content TEXT, attachment_urls TEXT, create_by TEXT)",
)
OSS = "https://oceanjacy-big-event.oss-cn-beijing.aliyuncs.com"


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    for ddl in _RUOYI_DDL:
        c.execute(ddl)
    c.commit()
    yield c
    c.close()


def _seed_ruoyi(conn):
    conn.executemany("INSERT INTO tb_hrmcrm_customer VALUES(?,?,?)", [
        (1, "甲公司", "0"), (2, "乙公司", "0"), (3, "已删客户", "2"), (4, "  ", "0")])
    conn.executemany("INSERT INTO tb_hrmpdteam_order VALUES(?,?,?,?,?,?,?)", [
        (10, "JX260801001", "甲公司", "一期", "2026-08-01",
         f"{OSS}/drawings/a1.dwg,{OSS}/drawings/a2.pdf", "0"),
        (11, "JX260801002", "乙公司", "", "2026-08-01", "", "0"),
        (12, "JX260801003", "乙公司", "删掉的", "", f"{OSS}/x.dwg", "2"),
        (13, "", "乙公司", "没单号", "", "", "0")])
    conn.executemany("INSERT INTO tb_api_erp_bupian VALUES(?,?,?,?,?,?)", [
        (1, "JX260801001", "SC1", "甲公司", "一期", "0"),
        (2, "JX260802009", "SC2", "丙公司", "二期", "0"),
        (3, "JX260802009", "SC3", "丙公司", "二期", "0"),
        (4, "JX260802010", "SC4", "丁公司", "", "1")])
    conn.executemany("INSERT INTO tb_hrmcrm_follow_up VALUES(?,?,?,?,?,?,?,?)", [
        (100, "customer", 1, "电话", "2026-08-02 09:00:00", "问了交期", f"{OSS}/f/1.jpg,{OSS}/f/2.jpg", "小王"),
        (101, "customer", 99, "电话", "2026-08-02 10:00:00", "对不上的客户", "", "小王"),
        (102, "order", 5, "拜访", "2026-08-03 10:00:00", "挂在销售订单上", "", "小李")])
    conn.commit()


# ---------------------------------------------------------------- 客户

def test_pull_customers_creates_links_and_keeps_local_edits(conn):
    _seed_ruoyi(conn)
    conn.execute("INSERT INTO customers(name, aliases_json, note) VALUES('乙公司', '[\"乙\"]', '老客户')")
    conn.commit()
    said = ec.pull_customers(conn)
    assert "2 个有效客户" in said and "新建档 1 个" in said and "补上 CRM 编号 1 个" in said
    rows = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM customers")}
    assert set(rows) == {"甲公司", "乙公司"}, "已删客户与空名不建档"
    assert rows["甲公司"]["crm_customer_id"] == 1
    assert rows["乙公司"]["crm_customer_id"] == 2
    assert rows["乙公司"]["aliases_json"] == '["乙"]' and rows["乙公司"]["note"] == "老客户"
    again = ec.pull_customers(conn)
    assert "新建档 0 个" in again and "补上 CRM 编号 0 个" in again
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 2


# ---------------------------------------------------------------- 订单与图纸

def test_pull_external_orders_adopts_jx_and_registers_drawings(conn):
    _seed_ruoyi(conn)
    said = eo.pull_external_orders(conn)
    assert "班组订单 2 单（新采用 2，图纸新登记 2 份）" in said
    orders = {r["contract_no"]: dict(r) for r in conn.execute("SELECT * FROM orders")}
    assert set(orders) == {"JX260801001", "JX260801002"}
    assert orders["JX260801001"]["source"] == "pdteam"
    assert orders["JX260801001"]["external_ref"] == "pdteam:10"
    assert orders["JX260801001"]["order_date"] == "2026-08-01"
    files = conn.execute("SELECT src_path, kind, doc_kind, order_id, customer FROM files ORDER BY id").fetchall()
    assert [f["src_path"] for f in files] == [f"{OSS}/drawings/a1.dwg", f"{OSS}/drawings/a2.pdf"]
    assert all(f["kind"] == "url" and f["doc_kind"] == "drawing" for f in files)
    assert all(f["order_id"] == orders["JX260801001"]["id"] and f["customer"] == "甲公司" for f in files)

    again = eo.pull_external_orders(conn)
    assert "新采用 0，图纸新登记 0 份" in again
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2


def test_bupian_is_never_adopted_as_an_order(conn):
    """2026-09-07 用户「那 348 单完全是干扰项」：补片表是补破片明细，不是待办订单。
    首次同步曾据它建了 340 个空壳单，把真在做的几单淹没。现在只查号、不建单。"""
    _seed_ruoyi(conn)
    said = eo.pull_external_orders(conn)
    assert "补片表只作查号用，不再自动建单" in said
    nos = {r[0] for r in conn.execute("SELECT contract_no FROM orders")}
    assert "JX260802009" not in nos, "补片表里的号不该被建成订单"
    assert conn.execute("SELECT COUNT(*) FROM customers WHERE name='丙公司'").fetchone()[0] == 0

    # 但查号那条路必须还通：人要做这一单时填得进去
    assert eo.external_order_exists_remote(conn, "JX260802009")
    oid, no = order_ops.create_order(conn, customer="丙公司", contract_no="JX260802009")
    assert oid and no == "JX260802009"


def test_adopt_order_fills_blanks_but_never_overwrites(conn):
    oid, _ = order_ops.create_order(conn, customer="甲公司", contract_no="LS260905001")
    conn.execute("UPDATE orders SET project_name = '运营改过的', order_date = '' WHERE id = ?", (oid,))
    conn.commit()
    same, created = eo.adopt_order(conn, "LS260905001", customer="别的名", project_name="别的项目",
                                   order_date="2026-01-01", source="lkd", external_ref="x")
    assert same == oid and not created
    row = order_ops.find_order(conn, "LS260905001")
    assert row["customer"] == "甲公司" and row["project_name"] == "运营改过的"
    assert row["order_date"] == "2026-01-01", "空着的字段才补"
    assert row["external_order_no"] == "LS260905001" and row["source"] == "lkd"


def test_external_order_exists_remote_and_create_order_gate(conn):
    _seed_ruoyi(conn)
    assert eo.external_order_exists_remote(conn, "JX260801001")
    assert eo.external_order_exists_remote(conn, "JX260802009")
    assert not eo.external_order_exists_remote(conn, "JX260801003"), "班组订单 del_flag='2' 视为不存在"
    assert not eo.external_order_exists_remote(conn, "JX260802010"), "补片表 del_flag='1' 视为不存在"
    assert not eo.external_order_exists_remote(conn, "")
    # order_ops 的建单闸门经由远端校验放行：综合管理系统里有的 JX 号可以采用
    oid, no = order_ops.create_order(conn, customer="丙公司", contract_no="JX260802009")
    assert no == "JX260802009" and oid
    with pytest.raises(ValueError):
        order_ops.create_order(conn, customer="丙公司", contract_no="JX260802010")


def test_external_order_exists_without_ruoyi_tables_is_false():
    plain = db.connect(":memory:")
    assert not order_ops.external_order_exists(plain, "JX260801001")
    plain.close()


# ---------------------------------------------------------------- 图纸下载

def test_split_urls():
    assert drawings.split_urls(f" {OSS}/a.dwg ,, {OSS}/b.pdf\n{OSS}/a.dwg") == [f"{OSS}/a.dwg", f"{OSS}/b.pdf"]
    assert drawings.split_urls(None) == []


def test_drawings_no_longer_download_into_a_local_archive(conn):
    """`drawings.ensure_local`（把云端图纸下到 <data_root>/archive/ 并回写 archive_path）2026-09-15 删：
    用户「本机备份目录去掉」，且它在生产代码里早已零调用——取件统一走 `blobs.materialize`（落 cache/，
    不写库）。登记那条路（register_url_files → 私有桶）不变。"""
    assert not hasattr(drawings, "ensure_local") and not hasattr(drawings, "_target_path")
    oid, _ = order_ops.create_order(conn, customer="甲公司", contract_no="LS260905001")
    url = f"{OSS}/drawings/%E4%B8%80%E6%9C%9F.dwg"
    assert drawings.register_url_files(conn, oid, "甲公司", [url]) == 1
    row = conn.execute("SELECT src_path, archive_path FROM files").fetchone()
    assert row["src_path"] == url and row["archive_path"] == ""


def test_best_path_explains_cloud_files():
    from bll.files_open import best_path

    path, note = best_path({"src_path": f"{OSS}/a.dwg", "archive_path": ""})
    # 2026-09-15 起不带 id 的行不再退回看 src_path（本机盘接口全部弃用）：如实说没法按云端取件；
    # 2026-09-28 铁律 12 起只说原因，不再指去「文件」页签
    assert path == "" and "云端" in note and "文件」页签" not in note
    assert "取到本机" not in note                       # 没有 id 就没有云端记录可取，别说成「已取到」


# ---------------------------------------------------------------- 跟进记录

def test_pull_follow_ups_mirrors_customer_rows_and_reports_rest(conn):
    _seed_ruoyi(conn)
    ec.pull_customers(conn)
    said = follow_ups.pull_follow_ups(conn)
    assert "客户维度 2 条，新镜像 1 条" in said
    assert "1 条对不上本库客户" in said
    assert "1 条挂在 CRM 销售订单上的" in said
    rows = conn.execute("SELECT * FROM chat_messages").fetchall()
    assert len(rows) == 1
    m = dict(rows[0])
    assert m["customer"] == "甲公司" and m["sender"] == "小王" and m["source"] == "crm_follow_up"
    assert m["source_ref"] == "crm:follow:100" and m["sent_at"] == "2026-08-02 09:00:00"
    assert m["attachment_path"] == f"{OSS}/f/1.jpg" and f"{OSS}/f/2.jpg" in m["content"]
    assert m["customer_id"] == conn.execute("SELECT id FROM customers WHERE name='甲公司'").fetchone()[0]
    follow_ups.pull_follow_ups(conn)
    assert conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 1


class _CountingConn:
    """数一个连接上发了几条语句（execute / executemany 各算一条）。"""

    def __init__(self, conn):
        self._c = conn
        self.n = 0

    def execute(self, sql, *a, **k):
        self.n += 1
        return self._c.execute(sql, *a, **k)

    def executemany(self, sql, *a, **k):
        self.n += 1
        return self._c.executemany(sql, *a, **k)

    def __getattr__(self, name):
        return getattr(self._c, name)


def test_pull_follow_ups_reads_and_writes_in_batches(conn):
    """2026-10-04 第五波合并：已镜像过的 source_ref 一次读回、要插的行一次 executemany。
    原先每一条跟进先查一次、再插一次——300 条首次同步 562 条语句、再同步 283 条，共库上一条
    40～60 毫秒。写进去的行与原先逐行相同（合并那一笔拿隔离库逐行比过）。"""
    _seed_ruoyi(conn)
    ec.pull_customers(conn)
    conn.executemany("INSERT INTO tb_hrmcrm_follow_up VALUES(?,?,?,?,?,?,?,?)", [
        (200 + i, "customer", 1, "电话", "2026-08-04 09:00:00", f"第{i}条", "", "小王") for i in range(40)])
    conn.commit()
    first = _CountingConn(conn)
    said = follow_ups.pull_follow_ups(first)
    assert "新镜像 41 条" in said, said
    assert first.n <= 6, f"每条跟进各查各插：{first.n} 条语句"
    again = _CountingConn(conn)
    assert "新镜像 0 条" in follow_ups.pull_follow_ups(again)
    assert again.n <= 5, again.n
    refs = [r[0] for r in conn.execute("SELECT source_ref FROM chat_messages ORDER BY id")]
    assert refs == ["crm:follow:100"] + [f"crm:follow:{200 + i}" for i in range(40)]


def test_already_mirrored_is_judged_without_folding_case_but_ignoring_trailing_spaces(conn):
    """「镜像过没有」一次读回来之后在 Python 里比：去掉尾部空白、不折大小写（2026-10-04 第五波合并的口径）。
    尾部空格照共库 collation 的 `=`（PAD SPACE）算同一个键；大小写不跟——程序自己写的 `crm:follow:<数字>`
    碰不到大小写，折了大小写 SQLite 上（`=` 分大小写）反倒会比原先多认出一条「已经有了」。"""
    _seed_ruoyi(conn)
    ec.pull_customers(conn)
    conn.executemany("INSERT INTO tb_hrmcrm_follow_up VALUES(?,?,?,?,?,?,?,?)", [
        (300, "customer", 1, "电话", "2026-08-04 09:00:00", "大写", "", "小王"),
        (301, "customer", 1, "电话", "2026-08-04 09:00:00", "尾部空格", "", "小王")])
    for ref in ("CRM:FOLLOW:300", "crm:follow:301 "):
        conn.execute("INSERT INTO chat_messages(customer, sender, content, source, source_ref)"
                     " VALUES('甲公司', '小王', '旧', 'crm_follow_up', ?)", (ref,))
    conn.commit()
    follow_ups.pull_follow_ups(conn)
    refs = {r[0] for r in conn.execute("SELECT source_ref FROM chat_messages")}
    assert "crm:follow:300" in refs, "大写的那一条不算同一个键（与原先 SQLite 上逐条 `=` 的结论相同）"
    assert "crm:follow:301" not in refs, "尾部带空格的那一条算已经镜像过（共库 `=` 不看尾部空格）"


def test_mirrored_follow_ups_cannot_be_deleted_in_erpf():
    """镜像来的跟进记录在 ERPF 里不许删（真源在综合管理系统，删了下次同步又回来，只会让人误以为删掉了）。
    原先靠 `deletes.delete_chat_messages` 跳过它们；那个函数 2026-10-04 随沟通记录页签的右键删除一起删了，
    ERPF 里从此**没有任何一条删沟通记录的路**——删模块里不许再长出一个碰 chat 的函数来。"""
    assert not [name for name in dir(deletes) if "chat" in name.lower()]


# ---------------------------------------------------------------- 一键同步 / AI 工具

def test_sync_all_reports_each_step_and_survives_missing_tables():
    plain = db.connect(":memory:")
    said = sync.sync_all(plain)
    lines = said.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("客户：读不了综合管理系统的表") and "表不存在" in lines[0]
    assert lines[1].startswith("订单：读不了") and lines[2].startswith("跟进记录：读不了")
    assert "Traceback" not in said and "OperationalError" not in said
    plain.close()


def test_sync_all_end_to_end(conn):
    _seed_ruoyi(conn)
    said = sync.sync_all(conn)
    assert said.count("\n") == 2
    assert "新建档 2 个" in said and "新采用 2" in said and "新镜像 1 条" in said
    # 只有班组订单那 2 单进来；补片表的号不建单（2026-09-07）
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 1


def test_sync_crm_tool_is_write_tool_and_never_shrinks(conn):
    from bll.ai import tools

    spec = tools.TOOLS["sync_crm"]
    assert spec.readonly is False and spec.surface == "data"
    assert "不删" in spec.description
    _seed_ruoyi(conn)
    order_ops.create_order(conn, customer="本地客户", contract_no="LS260905001")
    chat_records.add_message(conn, customer="本地客户", sender="我", content="c", sent_at="2026-09-01 10:00:00")
    conn.commit()
    tables = ("orders", "files", "chat_messages", "customers", "task_sheets")
    before = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    said = spec.handler(conn, {})
    after = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    assert all(after[t] >= before[t] for t in tables), (before, after, said)
    assert conn.execute("SELECT COUNT(*) FROM orders WHERE contract_no='LS260905001'").fetchone()[0] == 1


def test_settings_page_sync_button_shows_summary(monkeypatch, tmp_path):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton

    QApplication.instance() or QApplication([])
    from activity.settings_activity import SettingsActivity
    from bll.store import db as db_mod

    db_path = str(tmp_path / "erpf.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    page = SettingsActivity()
    page.refresh()
    buttons = [b for b in page.findChildren(QPushButton) if b.text() == "同步综合管理系统"]
    assert len(buttons) == 1
    said = page._do_sync_crm()  # noqa: SLF001
    assert said.count("\n") == 2 and "读不了综合管理系统的表" in said
    assert page._hint.text() == said  # noqa: SLF001 - 2026-09-25 起结果写在页面提示条上（_sync_hint 砍了）
    assert "Traceback" not in said and "OperationalError" not in said


def test_erp_link_package_has_no_delete_sql():
    pkg = Path(ec.__file__).parent
    for py in pkg.glob("*.py"):
        text = py.read_text(encoding="utf-8").upper()
        assert "DELETE FROM" not in text and "DROP TABLE" not in text, py.name
        assert "TRUNCATE" not in text, py.name


# ---------------------------------------------------------------- 导入任务单时采用 JX 号

def test_importer_adopts_jx_from_task_sheet(conn):
    from bll.sources.importer import adopt_order_for_sheet
    from schemas.order import TaskSheet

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


def test_import_task_sheet_pdf_binds_sheets_to_adopted_order(conn, monkeypatch, tmp_path):
    from bll.sources import importer
    from schemas.order import TaskSheet

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    # 只换 order_no 那一段（采不采用 JX 号每次现读）；数据盘根由 conftest 换（2026-10-04 起只认
    # `bll.config._data_root`，原先这里一并塞的 data_root 从那天起没人读）
    monkeypatch.setattr(importer, "load_app_config",
                        lambda: {"order_no": {"adopt_from_task_sheets": True}})
    sheets = [TaskSheet(task_no="JX260801001.1", customer="甲公司", project_name="一期"),
              TaskSheet(task_no="JX260801001.2", customer="甲公司", project_name="一期")]
    from bll.parsers import pdf_task_sheet

    monkeypatch.setattr(pdf_task_sheet, "parse_task_sheets", lambda path: sheets)
    pdf = tmp_path / "ReportServer.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    res = importer._import_task_sheets(conn, pdf, "pdf", "task_sheet", None, None)
    assert res.ok and "已入库生产任务单 2 张" in res.message
    assert "归到 1 个订单（新建 1 单）" in res.message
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
    res2 = importer._import_task_sheets(conn, pdf, "pdf", "task_sheet", None, None)
    assert res2.ok and "归到" not in res2.message and res2.order_id is None
