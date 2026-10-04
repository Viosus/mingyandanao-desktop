"""话术库播种与备注回填的语句数不随库的大小涨（2026-10-04 卡顿与瘦身 W09）。

导入每一份任务单都会跑 `backfill_all`：原先每一条去重话术各查一次库，话术库 1000 条时一次导入在共库上
就是 1000 多个来回、40 多秒。现在整张话术库一次读进来、按批写。口径不变：计数取全库最大值、只增不减，
跑两遍不翻倍。语句数用 SQLite 的 trace 数（每条语句一次回调，同共库上的一个来回）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.remarks import backfill, seed  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from schemas.order import TaskSheet  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _library(conn, fragments: int) -> None:
    rows = [(f"JX2608{i:05d}.1", f"钢化：片号{i}均质处理") for i in range(fragments)]
    conn.executemany("INSERT INTO task_sheets(task_no, remark_raw) VALUES(?, ?)", rows)
    conn.commit()
    backfill.backfill_all(conn)                          # 第一遍：把话术库种满
    conn.execute("INSERT INTO task_sheets(task_no, remark_raw) VALUES(?, ?)",
                 ("JX2609999.1", "钢化：片号0均质处理\n中空：充氩气\n包装：木箱"))
    conn.commit()


def _statements(conn, fn) -> int:
    seen: list = []
    conn.set_trace_callback(seen.append)
    try:
        fn(conn)
    finally:
        conn.set_trace_callback(None)
    return len(seen)


def test_backfill_uses_the_same_statements_for_10_and_1000_fragments(tmp_path):
    counts = {}
    for n in (10, 1000):
        c = db_mod.connect(str(tmp_path / f"lib{n}.db"))
        try:
            _library(c, n)
            counts[n] = _statements(c, backfill.backfill_all)
            # 那一份新任务单：1 张补槽位、2 句新话术、1 句老话术的计数 1 → 2
            assert c.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0] == n + 2
            got = c.execute("SELECT seen_count FROM remark_templates WHERE text = ?",
                            ("片号0均质处理",)).fetchone()[0]
            assert got == 2
        finally:
            c.close()
    assert counts[10] == counts[1000], counts
    assert counts[1000] <= 12, counts


def test_seeding_keeps_the_full_library_max_and_never_doubles(conn):
    sheets = [TaskSheet(task_no="A.1", remark_raw="钢化：均质\n包装：木箱"),
              TaskSheet(task_no="A.2", remark_raw="钢化：均质")]
    first = seed.seed_templates(conn, sheets)
    assert first["inserted"] == 2 and first["updated"] == 0
    again = seed.seed_templates(conn, sheets)
    assert again["inserted"] == 0 and again["updated"] == 0
    assert conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0] == 2
    # 计数只取大：拿更少的任务单再播一遍，计数不往下掉
    seed.seed_templates(conn, sheets[:1])
    got = conn.execute("SELECT seen_count FROM remark_templates WHERE text = '均质'").fetchone()[0]
    assert got == 2
    # 更多就往上抬
    seed.seed_templates(conn, sheets + [TaskSheet(task_no="A.3", remark_raw="钢化：均质")])
    got = conn.execute("SELECT seen_count FROM remark_templates WHERE text = '均质'").fetchone()[0]
    assert got == 3


def test_more_rows_than_one_batch_are_all_written(conn):
    n = seed.INSERT_CHUNK * 2 + 7
    sheets = [TaskSheet(task_no=f"B.{i}", remark_raw=f"中空：第{i}句") for i in range(n)]
    assert seed.seed_templates(conn, sheets)["inserted"] == n
    bigger = sheets + sheets                             # 每句出现两次：全部计数改成 2
    assert seed.seed_templates(conn, bigger)["updated"] == n
    assert conn.execute("SELECT MIN(seen_count) FROM remark_templates").fetchone()[0] == 2


def test_on_the_shared_db_matching_follows_its_case_insensitive_collation(conn, monkeypatch):
    """共库那张表不分大小写 / 全半角：原先 `WHERE text = ?` 在共库上会查到同一行，这里不能多插一行。"""
    from bll.store import dbapi

    seed.seed_templates(conn, [TaskSheet(task_no="C.1", remark_raw="夹胶：SGP")])
    monkeypatch.setattr(dbapi, "is_mysql", lambda _c: True)
    stats = seed.seed_templates(conn, [TaskSheet(task_no="C.2", remark_raw="夹胶：ｓｇｐ\n夹胶：sgp")])
    assert stats["inserted"] == 0
    assert conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0] == 1
    monkeypatch.setattr(dbapi, "is_mysql", lambda _c: False)    # SQLite 上照旧逐字比
    assert seed.seed_templates(conn, [TaskSheet(task_no="C.3", remark_raw="夹胶：sgp")])["inserted"] == 1


def test_material_notes_backfill_only_touches_pre_0829_rows_once(conn, tmp_path, monkeypatch):
    """老料单（列缺省值 '[]'）补一遍；确实没备注的写成空串，下次不再重读；新导入的空串行不碰。"""
    import bll.parsers.xls_material as xm
    from schemas.order import MaterialList

    src = tmp_path / "料单.xls"
    src.write_bytes(b"x")
    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)", (str(src), "a" * 8, "xls"))
    fid = conn.execute("SELECT MAX(id) FROM files").fetchone()[0]
    conn.execute("INSERT INTO material_lists(file_id, project_name) VALUES(?, '老单')", (fid,))
    conn.execute("INSERT INTO material_lists(file_id, project_name, notes_json) VALUES(?, '新单', '')",
                 (fid,))
    conn.commit()
    parsed: list = []
    monkeypatch.setattr(xm, "parse_material_list",
                        lambda p: parsed.append(p) or MaterialList(sheets=[]))
    first = backfill.backfill_material_notes(conn)
    assert first == {"filled": 0, "missing": 0, "no_notes": 1} and len(parsed) == 1
    second = backfill.backfill_material_notes(conn)
    assert second == {"filled": 0, "missing": 0, "no_notes": 0} and len(parsed) == 1
