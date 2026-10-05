"""成批写、成批读、进页只刷一次（2026-10-04 卡顿第二波 W10）。

共库（阿里云 RDS）上每条语句 40～60 ms、新连一次 0.6～0.75 s。原先一行明细一条语句：
75 行料单入库 78 条、存 169 行报价 172 条（在界面线程上）、380 张任务单读回 382 条、
删 5 份文件 51 条；报价页带着订单进来连 3 次库、同一组查询跑三遍；知识库第一次进来连 2 次。

本套锁的是「来回次数」（execute / executemany / commit 各算一次——PyMySQL 把一条 INSERT 的
executemany 并成一条多行 INSERT，所以这就是共库上的来回数），外加结果与原先逐行写的完全一样：
- 明细 INSERT 翻成 MySQL 之后仍被 PyMySQL 认成多行形态（翻不对它会悄悄退回逐行发）；
- 读明细按 IN (…) 分批，批与批的边界上行不丢不重、先后不乱；
- 删文件：共用的归档副本按选中先后判、重复 id 只算一次、变更日志一份一行；
- 报价页带参数进门只连一次库、返回值仍是 apply_params 那一句、回程那颗键照旧出现；
- 知识库第一次进门只列一次；没有 on_enter 跟上来时下一次进门照常列；库打不开时照旧说「列不出」。
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db as db_mod  # noqa: E402
from bll.store import dbapi, stores  # noqa: E402
from schemas.order import (  # noqa: E402
    CheckFinding,
    CheckReport,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)

_app = QApplication.instance() or QApplication([])


class Counted:
    """包一层连接，数来回：execute / executemany / commit 各一次，另记下每条 SQL。"""

    def __init__(self, raw):
        object.__setattr__(self, "_raw", raw)
        object.__setattr__(self, "trips", 0)
        object.__setattr__(self, "sqls", [])

    def _hit(self, sql=""):
        object.__setattr__(self, "trips", self.trips + 1)
        self.sqls.append(" ".join(str(sql).split()))

    def execute(self, sql, params=()):
        self._hit(sql)
        return self._raw.execute(sql, params)

    def executemany(self, sql, rows):
        self._hit(sql)
        return self._raw.executemany(sql, rows)

    def commit(self):
        self._hit("COMMIT")
        return self._raw.commit()

    def __enter__(self):
        self._raw.__enter__()
        return self

    def __exit__(self, *exc):
        if exc[0] is None:
            self._hit("COMMIT")
        return self._raw.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self._raw, name)


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "batched.db"))
    yield c
    c.close()


def _ml(n: int, *, sheets: int = 1) -> MaterialList:
    out = []
    for s in range(sheets):
        out.append(MaterialSheet(sheet_name=f"{s + 1}-玻璃单", lines=[
            MaterialLine(seq=i + 1, glass_no=f"BL-{s}-{i}", product_config="6+12A+6",
                         width_mm=1000.0 + i, height_mm=1500.0, qty=2, piece_area_m2=1.5,
                         total_area_m2=3.0, unit_price=200.0 if i % 3 else None,
                         drawing_no=f"BLJG-{i}", frame_drawing_no="-", remark="异形" if i == 1 else "")
            for i in range(n)]))
    return MaterialList(project_name="P", has_price=True, sheets=out)


def _file(conn, name: str, *, order_id=None, archive: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, doc_kind) VALUES(?,?,?,?,?,?)",
        (order_id, name.encode("utf-8").hex()[:64].ljust(64, "0"), f"C:/客户/{name}", archive, "xls",
         "material_list"))
    return int(cur.lastrowid)


# ---------------------------------------------------------------- 翻成 MySQL 之后仍是一条多行 INSERT

def _translated(sql: str) -> str:
    return dbapi.translate_sql(sql, prefix=dbapi.DEFAULT_PREFIX, tables=tuple(db_mod._TABLES))  # noqa: SLF001


def _batched_inserts():
    from bll.pricing import engine

    return {
        "material_lines": stores.MATERIAL_LINE_INSERT,
        "task_lines": stores.TASK_LINE_INSERT,
        "check_findings": stores.CHECK_FINDING_INSERT,
        "quote_lines": engine.QUOTE_LINE_INSERT,
    }


@pytest.mark.parametrize("table", ["material_lines", "task_lines", "check_findings", "quote_lines"])
def test_translated_insert_matches_pymysql_multirow_form(table):
    pymysql_cursors = pytest.importorskip("pymysql.cursors")
    text = _translated(_batched_inserts()[table])
    assert f"INTO {dbapi.DEFAULT_PREFIX}{table}(" in text
    assert pymysql_cursors.RE_INSERT_VALUES.match(text), text


class _FakeRaw:
    """够 PyMySQL 的 Cursor 用的假连接：记下真正发出去的每一条 SQL，不连任何库。"""

    encoding = "utf8"

    def __init__(self):
        self.sent: list[str] = []

    def escape(self, obj, mapping=None):
        import pymysql.converters as conv

        return conv.escape_item(obj, "utf8", mapping)

    literal = escape

    def cursor(self):
        import pymysql.cursors as pc

        cur = pc.Cursor(self)
        raw = self

        def execute(query, args=None):
            raw.sent.append(query.decode("utf8") if isinstance(query, (bytes, bytearray)) else str(query))
            return 1

        cur.execute = execute
        return cur


def test_mysql_executemany_sends_one_statement_for_75_lines():
    pytest.importorskip("pymysql")
    raw = _FakeRaw()
    conn = dbapi.MySqlConn(raw, prefix=dbapi.DEFAULT_PREFIX, tables=tuple(db_mod._TABLES))  # noqa: SLF001
    ml = _ml(75)
    rows = [(1, s.sheet_name, ln.seq, ln.glass_no, ln.product_config, ln.width_mm, ln.height_mm, ln.qty,
             ln.piece_area_m2, ln.total_area_m2, ln.unit_price, None, ln.drawing_no, ln.frame_drawing_no,
             ln.remark) for s in ml.sheets for ln in s.lines]
    conn.executemany(stores.MATERIAL_LINE_INSERT, rows)
    assert len(raw.sent) == 1, raw.sent[:3]
    assert raw.sent[0].startswith("INSERT INTO erpf_material_lines(")
    assert raw.sent[0].count("),(") == 74
    assert conn._dirty and conn._used           # noqa: SLF001 - 还回池子时据它回滚


# ---------------------------------------------------------------- 写：来回次数与结果

def test_material_list_of_75_lines_is_a_handful_of_trips(conn):
    fid = _file(conn, "料单.xls")
    c = Counted(conn)
    stores.save_material_list(c, _ml(75), file_id=fid)
    assert c.trips <= 30, c.sqls
    assert sum("INTO material_lines" in s for s in c.sqls) == 1
    # 重导同一份文件：先删旧的再写，仍是一小把
    c2 = Counted(conn)
    stores.save_material_list(c2, _ml(75), file_id=fid)
    assert c2.trips <= 30, c2.sqls
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 75
    assert conn.execute("SELECT COUNT(*) FROM material_lists").fetchone()[0] == 1


def test_material_list_roundtrip_keeps_order_and_amounts(conn):
    fid = _file(conn, "料单.xls")
    ml = _ml(7, sheets=3)
    lid = stores.save_material_list(conn, ml, order_id=None, file_id=fid)
    rows = conn.execute("SELECT sheet_name, seq, glass_no, amount, remark FROM material_lines"
                        " WHERE material_list_id = ? ORDER BY id", (lid,)).fetchall()
    want = [(s.sheet_name, ln.seq, ln.glass_no, stores._line_amount(ln), ln.remark)  # noqa: SLF001
            for s in ml.sheets for ln in s.lines]
    assert [tuple(r) for r in rows] == want
    # 有一格缺就留空，不用 0 顶替
    assert any(r["amount"] is None for r in rows)


def test_empty_material_list_writes_no_lines(conn):
    lid = stores.save_material_list(conn, MaterialList(project_name="空", sheets=[]))
    assert lid > 0
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0


def test_task_sheet_lines_are_written_in_one_batch(conn):
    fid = _file(conn, "任务单.pdf")
    ts = TaskSheet(page_no=1, task_no="RW1", lines=[
        TaskLine(seq=i, glass_no=f"BL-{i}", width_mm=1000, height_mm=2000, qty=1) for i in range(40)])
    c = Counted(conn)
    stores.save_task_sheet(c, ts, file_id=fid)
    assert sum("INTO task_lines" in s for s in c.sqls) == 1
    stores.save_task_sheet(conn, ts, file_id=fid)          # 同一页重导：覆盖，不长行
    assert conn.execute("SELECT COUNT(*) FROM task_lines").fetchone()[0] == 40
    assert [r[0] for r in conn.execute("SELECT glass_no FROM task_lines ORDER BY id")] == \
        [f"BL-{i}" for i in range(40)]


def test_check_report_batch_keeps_file_ids_and_severity_order(conn):
    fid = _file(conn, "合同.xls")
    findings = [
        CheckFinding(rule_id="r-info", severity="info", message="说一下"),
        CheckFinding(rule_id="r-err", severity="error", message="错了", source_file="C:\\客户\\合同.xls",
                     source_kind="contract"),
        CheckFinding(rule_id="r-warn", severity="warning", message="留意"),
        CheckFinding(rule_id="r-err2", severity="error", message="又错了"),
    ]
    report = CheckReport(passed=False, summary="错误 2 条", findings=findings)
    c = Counted(conn)
    run_id = stores.save_check_report(c, report, order_id=None)
    assert sum("INTO check_findings" in s for s in c.sqls) == 1
    run = conn.execute("SELECT passed, summary FROM check_runs WHERE id = ?", (run_id,)).fetchone()
    assert run["passed"] == 0 and run["summary"] == "错误 2 条"
    got = [r["rule_id"] for r in conn.execute(
        "SELECT rule_id FROM check_findings WHERE check_run_id = ?"
        " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id", (run_id,))]
    assert got == ["r-err", "r-err2", "r-warn", "r-info"]
    row = conn.execute("SELECT file_id FROM check_findings WHERE rule_id = 'r-err'").fetchone()
    assert row["file_id"] == fid                            # 路径写法不同（\ 对 /）照样对上


def test_save_quote_of_169_lines(conn):
    from bll.pricing.engine import Quote, QuoteLine, TraceStep, load_quote, save_quote, save_quote_versioned

    conn.execute("INSERT INTO orders(contract_no) VALUES('HT-Q')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    q = Quote(order_id=oid, price_book_id=None)
    for i in range(169):
        q.lines.append(QuoteLine(glass_no=f"BL-{i}", product_config="6", width_mm=1000, height_mm=1000, qty=1,
                                 charge_area_m2=1.0, base_unit_price=100.0, base_amount=100.0,
                                 extra_amount=0.0, amount=100.0, needs_input=i == 5,
                                 reason="缺单价" if i == 5 else "",
                                 trace=[TraceStep("基价", f"第 {i} 行", value=100.0)]))
    c = Counted(conn)
    qid, version = save_quote_versioned(c, q, note="首版")
    assert c.trips <= 10, c.sqls
    assert version == 1
    assert save_quote(conn, q) != qid                       # 老接口仍只回 id
    assert conn.execute("SELECT MAX(version) FROM quotes").fetchone()[0] == 2
    back = load_quote(conn, qid)
    assert [ln.glass_no for ln in back.lines] == [f"BL-{i}" for i in range(169)]
    assert back.lines[5].needs_input and back.lines[5].reason == "缺单价"
    assert back.lines[7].trace[0].detail == "第 7 行"


# ---------------------------------------------------------------- 读：按 IN 分批

def _many_sheets(conn, n: int, lines: int = 3) -> int:
    conn.execute("INSERT INTO orders(contract_no) VALUES('HT-T')")
    oid = conn.execute("SELECT id FROM orders WHERE contract_no='HT-T'").fetchone()[0]
    fid = _file(conn, "任务单.pdf", order_id=oid)
    for k in range(n):
        sid = conn.execute("INSERT INTO task_sheets(order_id, file_id, page_no, task_no) VALUES(?,?,?,?)",
                           (oid, fid, k + 1, f"RW{k:04d}")).lastrowid
        conn.executemany("INSERT INTO task_lines(task_sheet_id, seq, glass_no) VALUES(?,?,?)",
                         [(sid, j, f"BL-{k}-{j}") for j in range(lines)])
    conn.commit()
    return oid


def test_380_task_sheets_load_with_ceil_380_over_900_line_queries(conn):
    oid = _many_sheets(conn, 380)
    c = Counted(conn)
    sheets = stores.load_task_sheets(c, order_id=oid, limit=500)
    assert len(sheets) == 380
    line_queries = [s for s in c.sqls if "FROM task_lines" in s]
    assert len(line_queries) == math.ceil(380 / stores.IN_CHUNK) == 1
    assert c.trips <= 4, c.sqls
    assert all(s.source_file == "C:/客户/任务单.pdf" for s in sheets)
    assert [ln.glass_no for ln in sheets[17].lines] == ["BL-17-0", "BL-17-1", "BL-17-2"]


def test_chunk_boundaries_lose_nothing(conn, monkeypatch):
    oid = _many_sheets(conn, 23, lines=2)
    whole = stores.load_task_sheets(conn, order_id=oid)
    monkeypatch.setattr(stores, "IN_CHUNK", 5)
    c = Counted(conn)
    split = stores.load_task_sheets(c, order_id=oid)
    assert sum("FROM task_lines" in s for s in c.sqls) == math.ceil(23 / 5)
    assert [(s.task_no, [ln.glass_no for ln in s.lines]) for s in split] == \
        [(s.task_no, [ln.glass_no for ln in s.lines]) for s in whole]


def test_material_lists_load_in_one_line_query(conn):
    conn.execute("INSERT INTO orders(contract_no) VALUES('HT-M')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    for k in range(4):
        fid = _file(conn, f"料单{k}.xls", order_id=oid)
        stores.save_material_list(conn, _ml(3, sheets=2), order_id=oid, file_id=fid)
    conn.commit()
    c = Counted(conn)
    lists = stores.load_material_lists(c, order_id=oid)
    assert len(lists) == 4 and c.trips == 3, c.sqls      # 单头一条、明细一条、来源文件一条
    assert [ln.glass_no for ln in lists[2].sheets[1].lines] == ["BL-1-0", "BL-1-1", "BL-1-2"]
    assert lists[3].source_file == "C:/客户/料单3.xls"


def test_backfill_reads_orphans_in_one_query_and_never_guesses(conn):
    conn.execute("INSERT INTO orders(contract_no) VALUES('HT-B')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    fid = _file(conn, "料单.xls", order_id=oid)
    stores.save_material_list(conn, _ml(5), order_id=oid, file_id=fid)
    tf = _file(conn, "任务单.pdf")
    for k in range(12):
        sid = conn.execute("INSERT INTO task_sheets(file_id, page_no, task_no) VALUES(?,?,?)",
                           (tf, k + 1, f"OR{k}")).lastrowid
        if k == 11:
            continue                                        # 一行明细都没有：不归
        nos = [f"BL-0-{j}" for j in range(2)] if k % 2 == 0 else [f"别的-{k}"]
        conn.executemany("INSERT INTO task_lines(task_sheet_id, seq, glass_no) VALUES(?,?,?)",
                         [(sid, j, g) for j, g in enumerate(nos)])
    conn.commit()
    c = Counted(conn)
    said = stores.backfill_task_sheet_orders(c)
    assert said == "已把 6 张任务单归到对应订单；另有 6 张没对上编号，保持无归属。"
    assert sum("FROM task_lines" in s for s in c.sqls) == 1
    assert c.trips <= 6, c.sqls
    assert conn.execute("SELECT COUNT(*) FROM task_sheets WHERE order_id IS NULL").fetchone()[0] == 6
    assert stores.backfill_task_sheet_orders(conn).startswith("6 张任务单都没能")


def test_order_stats_is_one_statement_with_the_same_wording(conn):
    conn.execute("INSERT INTO orders(contract_no) VALUES('A')")
    _file(conn, "甲.xls")
    conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('e', 'C:/导出.xlsx', 'export')")
    conn.execute("INSERT INTO task_sheets(task_no) VALUES('RW')")
    c = Counted(conn)
    assert stores.order_stats_text(c) == "订单 1 个，任务单 1 张，文件 1 份"
    assert c.trips == 1
    text = _translated(c.sqls[0])
    assert "FROM erpf_orders" in text and "FROM erpf_task_sheets" in text and "FROM erpf_files" in text


# ---------------------------------------------------------------- 删文件

def _archive_root(tmp_path, monkeypatch):
    from bll.store import deletes

    root = tmp_path / "data" / "archive"
    root.mkdir(parents=True)
    monkeypatch.setattr(deletes, "_archive_root", lambda: root)
    return root


def test_delete_five_files_is_a_handful_of_trips_and_same_outcome(conn, tmp_path, monkeypatch):
    from bll.store import deletes

    root = _archive_root(tmp_path, monkeypatch)
    conn.execute("INSERT INTO orders(contract_no) VALUES('HT-D')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    ids = []
    for k in range(5):
        copy = root / f"副本{k}.xls"
        copy.write_bytes(b"x")
        fid = _file(conn, f"删{k}.xls", order_id=oid, archive=str(copy))
        stores.save_material_list(conn, _ml(4), order_id=oid, file_id=fid)
        ids.append(fid)
    conn.execute("INSERT INTO contracts(order_id, file_id, contract_no) VALUES(?,?,'C1')", (oid, ids[0]))
    conn.execute("INSERT INTO contracts(order_id, scan_file_id, contract_no) VALUES(?,?,'C2')", (oid, ids[1]))
    stores.save_task_sheet(conn, TaskSheet(page_no=1, task_no="RW", lines=[TaskLine(seq=1, glass_no="a")]),
                           file_id=ids[2])
    run = stores.save_check_report(conn, CheckReport(passed=True, findings=[
        CheckFinding(rule_id="x", severity="info", message="m", source_file=f"C:/客户/删3.xls")]))
    conn.commit()
    c = Counted(conn)
    said = deletes.delete_files(c, ids + [ids[0], 99999])
    assert c.trips <= 20, c.sqls
    assert said == ("已删除 5 份文件的档案记录，连同解析出来的 1 张任务单、5 份料单、2 份合同，"
                    "数据盘上的 5 份归档副本也已删除，原文件一个字节没动。")
    for table in ("files", "material_lists", "material_lines", "task_sheets", "task_lines", "contracts"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert conn.execute("SELECT file_id FROM check_findings WHERE check_run_id = ?", (run,)).fetchone()[0] is None
    logs = conn.execute("SELECT entity_id, old_value FROM change_log WHERE action = 'delete_file'"
                        " ORDER BY id").fetchall()
    # 记的名字与资源页显示的同一个取法（`bll.ai.tools.name_of`：归档名 → 原始路径名 → 云端对象键，
    # 2026-10-04 第五波合并）。这几份的归档副本特意起了与原件不同的名字，资源页上列的是「副本k」
    assert [(r[0], r[1]) for r in logs] == [(fid, f"副本{k}.xls") for k, fid in enumerate(ids)]
    assert not any(p.exists() for p in root.iterdir())


def test_shared_archive_copy_is_judged_in_selection_order(conn, tmp_path, monkeypatch):
    from bll.store import deletes

    root = _archive_root(tmp_path, monkeypatch)
    shared = root / "共用.xls"
    shared.write_bytes(b"x")
    a = _file(conn, "甲.xls", archive=str(shared))
    b = _file(conn, "乙.xls", archive=str(shared))
    other = _file(conn, "丙.xls", archive=str(shared))       # 不删：一直有人在用
    conn.commit()
    said = deletes.delete_files(conn, [a])
    assert "另有 1 份归档副本还有别的记录在用" in said and shared.exists()
    # 两份共用一个副本、都在这次删的里面：先删的留着、后删的删掉（与逐份删一样），丙还在用就都留着
    said = deletes.delete_files(conn, [b, other])
    assert "数据盘上的 1 份归档副本也已删除" in said and "另有 1 份" in said
    assert not shared.exists()


class _CaseBlindArchive:
    """模拟共库 utf8mb4_0900_ai_ci：archive_path 的 IN 比较不分大小写（SQLite 缺省逐字比）。"""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        sql = sql.replace("WHERE archive_path IN", "WHERE archive_path COLLATE NOCASE IN")
        return self._conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)


def test_shared_archive_copy_matches_like_the_database_does(conn, tmp_path, monkeypatch):
    """库里认作同一个副本（只差大小写）的另一条记录还在，副本就得留着。"""
    from bll.store import deletes

    root = _archive_root(tmp_path, monkeypatch)
    shared = root / "共用.xls"
    shared.write_bytes(b"x")
    a = _file(conn, "甲.xls", archive=str(shared))
    _file(conn, "乙.xls", archive=str(shared).upper())      # 盘符 / 目录大小写不同，同一个文件
    conn.commit()
    said = deletes.delete_files(_CaseBlindArchive(conn), [a])
    assert "另有 1 份归档副本还有别的记录在用" in said and shared.exists()


def test_archive_copy_that_is_the_original_is_kept(conn, tmp_path, monkeypatch):
    from bll.store import deletes

    root = _archive_root(tmp_path, monkeypatch)
    orig = root / "原件.xls"
    orig.write_bytes(b"x")
    fid = int(conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path) VALUES('s', ?, ?)",
        (str(orig), str(orig))).lastrowid)
    conn.commit()
    said = deletes.delete_files(conn, [fid], remove_archive=True)
    assert "另有 1 份归档副本" in said and orig.exists()
    assert deletes.delete_files(conn, [fid]) == "这些文件记录已经不在了。"


# ---------------------------------------------------------------- 报价页：带参数进门只刷一次

@pytest.fixture
def page_db(monkeypatch, tmp_path):
    path = str(tmp_path / "pages.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    hits = {"n": 0}

    def counted(p=None):
        hits["n"] += 1
        return real(path)

    monkeypatch.setattr(db_mod, "connect", counted)
    return path, hits


def _seed_order_with_price(real_connect, path):
    conn = real_connect(path)
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT001','山东冠鲁')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm,"
                 " qty, remark) VALUES(1,'1-1','6厚钢化',1000,2000,2,'')")
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.commit()
    conn.close()


def test_pricing_entry_with_an_order_connects_once(page_db, monkeypatch):
    path, hits = page_db
    from activity.pricing_activity import PricingActivity

    real = sqlite_connect()
    _seed_order_with_price(real, path)
    page = PricingActivity()
    monkeypatch.setattr(page, "_can_see_price", lambda: True)
    calls = {"n": 0}
    import bll.pricing.engine as engine

    orig = engine.quote_for_order

    def counting(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)

    monkeypatch.setattr(engine, "quote_for_order", counting)
    hits["n"] = 0
    said = page.on_enter({"order_id": 1, "focus": "quote", "return_to": "orders_export"})
    assert hits["n"] == 1 and calls["n"] == 1
    assert said == ("已打开报价页的「报价单」。这一单是从「导出订单」转过来的："
                    "报完价点提示条上的「报价完成，回去出订单」。")
    assert page._order_id == 1                                   # noqa: SLF001
    assert page._bar._alt_signal == "finish_return"              # noqa: SLF001 - 回程那颗键在刷新之后出现
    assert page._quote is not None and page._quote.lines[0].amount is not None   # noqa: SLF001

    hits["n"] = 0
    said = page.on_enter({"order_id": 1})
    assert hits["n"] == 1 and said == (page._hint.text() or "已打开报价页。")    # noqa: SLF001
    hits["n"] = 0
    assert page.on_enter(None) == "" and hits["n"] == 1


def test_pricing_entry_without_orders_still_says_so(page_db, monkeypatch):
    path, hits = page_db
    from activity.pricing_activity import _NO_ORDERS, PricingActivity

    page = PricingActivity()
    monkeypatch.setattr(page, "_can_see_price", lambda: True)
    hits["n"] = 0
    assert page.on_enter({"focus": "quote"}) == "已打开报价页的「报价单」。"
    assert hits["n"] == 1 and page._hint.text() == _NO_ORDERS     # noqa: SLF001


def test_pricing_save_says_the_version_without_reading_it_back(page_db, monkeypatch):
    path, hits = page_db
    from activity.pricing_activity import PricingActivity

    _seed_order_with_price(sqlite_connect(), path)
    page = PricingActivity()
    monkeypatch.setattr(page, "_can_see_price", lambda: True)
    page.on_enter({"order_id": 1})
    page._save_quote()                                           # noqa: SLF001
    page._quote_saved = False                                    # noqa: SLF001
    page._save_quote()                                           # noqa: SLF001
    assert page._hint.text() == "已存为第 2 版报价。"              # noqa: SLF001


def sqlite_connect():
    """绕开被计数的 db.connect，直接按路径开库（造数用）。"""
    import sqlite3

    def _open(path):
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    return _open


# ---------------------------------------------------------------- 知识库：第一次进门只列一次

def _kb_page(monkeypatch):
    from activity.kb_activity import KbActivity

    page = KbActivity()
    return page


def test_kb_first_visit_lists_once(page_db, monkeypatch):
    path, hits = page_db
    page = _kb_page(monkeypatch)
    hits["n"] = 0
    page.show()                                      # 切栈时 showEvent 先于 on_enter
    assert page.on_enter(None) == ""
    assert hits["n"] == 1
    # 事件循环转过一圈，「刚列过」作废：下一次进门照常列
    _app.processEvents()
    hits["n"] = 0
    page.on_enter(None)
    assert hits["n"] == 1
    page.hide()


def test_kb_shown_without_entry_then_entered_later_relists(page_db, monkeypatch):
    path, hits = page_db
    page = _kb_page(monkeypatch)
    page.show()                                      # 分屏 / 拖回来：没进门就露出来
    _app.processEvents()
    conn = sqlite_connect()(path)
    conn.execute("INSERT INTO kb_entries(kind, title, body) VALUES('note', '后来写的', 'x')")
    conn.commit()
    conn.close()
    hits["n"] = 0
    page.on_enter(None)
    assert hits["n"] == 1 and len(page._rows) == 1   # noqa: SLF001
    page.hide()


def test_kb_entry_with_keyword_lists_once(page_db, monkeypatch):
    path, hits = page_db
    conn = sqlite_connect()(path)
    conn.execute("INSERT INTO kb_entries(kind, title, body) VALUES('note', '钢化炉', 'x')")
    conn.commit()
    conn.close()
    page = _kb_page(monkeypatch)
    page.refresh()
    hits["n"] = 0
    said = page.on_enter({"keyword": "钢化"})
    assert hits["n"] == 1 and "列出 1 条" in said


def test_kb_unreachable_db_still_says_it_cannot_list(monkeypatch):
    def broken(p=None):
        raise dbapi.DbUnavailable("连不上公司云库")

    monkeypatch.setattr(db_mod, "connect", broken)
    page = _kb_page(monkeypatch)
    page.show()
    said = page.on_enter({"entry_id": 3})
    assert "列不出条目" in said and "连不上公司云库" in said
    page.hide()
