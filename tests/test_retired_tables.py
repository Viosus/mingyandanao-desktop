# -*- coding: utf-8 -*-
"""五张退役的表：代码不读不写、新装不建、核对不要求、发给管理员的语句里不提（2026-10-05）。

由来：用户「没人读写的表是哪几张我看着删」。当天只读实测公司库：`erpf_data_sources` 0 行（`files.source_id`
有值的 0 行）、`erpf_skill_entries` 0 行、`erpf_pending_ops` 0 行、`erpf_read_hints` 669 行（0.9.0 的老客户端还在写）；
`erpf_doc_rules` 是可选表，只有 2026-10-05 删掉的旧规则迁移读过它。程序这一侧先把读的人全拿掉、再把五张表从
`_TABLES` / `_OPTIONAL_TABLES` / 建表语句 / 补列 / 索引里拿掉——**删表由用户自己动手**，程序任何地方都不发 DROP。

锁住的：
- `verify_schema`：公司库里没有这五张也照样过（它们原先四张在必需名单里，缺一张谁都连不上库）；还有它们也照样过；
  真缺一张必需的照旧拦；`--check` 不再把它们当「缺的表」开给管理员；
- 新装的 SQLite 不再建这五张、也不再建它们身上的四条索引；`knowledge_vectors` 照旧建（没人写，等用户拍板向量检索）；
- **老的 SQLite 库照旧能开**：库里还留着这五张（带数据、带老索引、章是老版本的），重开一次照常补列盖章、
  五张表一行不少（程序不删）、照常读写；
- 守门：activity / bll / ui / tools / main.py 里除文件头与注释之外，一处字面量都不提这五张表；
  建表、补列、索引、MySQL 列宽那几张名单里没有它们；`--print-ddl` / `--print-grants` 印出来的语句里没有它们，
  也没有一句 DROP。
"""

from __future__ import annotations

import ast
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db, dbapi  # noqa: E402

RETIRED = ("skill_entries", "read_hints", "pending_ops", "data_sources", "doc_rules")
#: 原先建在这几张表身上的索引
RETIRED_INDEXES = ("idx_sources_root", "idx_skills_stage", "idx_skills_cat", "idx_hints_type")
PREFIX = "erpf_"
#: 边界只看 ASCII 标识符字符：Python 的 `\b` 把汉字也当「词」字符，「读read_hints表」这种贴着汉字写的会漏
_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:erpf_)?(" + "|".join(RETIRED) + r")(?![A-Za-z0-9_])")


def test_the_name_guard_catches_a_table_name_written_against_chinese_text():
    """守门那道正则自己要能逮住东西：贴着汉字写、带 erpf_ 前缀、在 SQL 里，都算；更长的标识符不算。"""
    for text in ("读read_hints表", "FROM erpf_data_sources WHERE", "表doc_rules", "(pending_ops)"):
        assert _NAME_RE.search(text), text
    for text in ("my_read_hints_view", "skill_entries2", "data_sources_v2"):
        assert not _NAME_RE.search(text), text


# ---------------------------------------------------------------- verify_schema（公司库上那道「连不连得上」的闸）

class _InfoSchemaConn:
    """只回答 `verify_schema` / `--check` 问的那几句 information_schema（表、列、索引）。"""

    def __init__(self, tables, columns, indexes=(), host="rds.example"):
        self.host, self.database, self.prefix = host, "jxqchrm2026", PREFIX
        self.tables = set(tables)
        self.columns = set(columns)
        self.indexes = set(indexes)

    def execute(self, sql, params=()):
        if "information_schema.tables" in sql:
            return iter([(t,) for t in sorted(self.tables)])
        if "information_schema.columns" in sql:
            return iter(sorted(self.columns))
        if "information_schema.statistics" in sql:
            return iter(sorted(self.indexes))
        raise AssertionError(f"没料到的查询：{sql}")

    def close(self):
        pass


def _live_tables() -> dict:
    """这一版之后还在用的表（必需 + 可选），不含退役的那五张。"""
    every = {**db._TABLES, **db._OPTIONAL_TABLES}            # noqa: SLF001
    return {n: ddl for n, ddl in every.items() if n not in RETIRED}


def _company_db(*, keep_retired: bool, drop: str = "", host: str = "rds.example") -> _InfoSchemaConn:
    """照这一版应有的样子摆一份公司库：表、建表语句里的列、补的列、索引都齐；`keep_retired` 时五张退役的也在
    （今天公司库就是这样，等用户自己删）；`drop` 给一个表名就假装它不在。"""
    tables = {PREFIX + n for n in _live_tables() if n != drop}
    columns = set()
    for name, ddl in _live_tables().items():
        for col, _definition in dbapi.parse_columns(ddl.format(name=name)):
            columns.add((PREFIX + name, col))
    for table, cols in db._ADDED_COLUMNS.items():            # noqa: SLF001
        if table not in RETIRED:
            columns |= {(PREFIX + table, c) for c in cols}
    schema = db.mysql_schema(PREFIX)
    indexes = {(PREFIX + table, name) for name, table, _sql in schema["indexes"] + schema["extra"]}
    if keep_retired:
        tables |= {PREFIX + n for n in RETIRED}
    return _InfoSchemaConn(tables, columns, indexes, host=host)


@pytest.fixture(autouse=True)
def _fresh_verified(monkeypatch):
    monkeypatch.setattr(db, "_VERIFIED", set())


def test_verify_schema_passes_once_the_retired_tables_are_dropped():
    """用户把五张表删掉之后：新版照样连得上（原先四张在必需名单里，缺一张就 DbUnavailable、谁都连不上库）。"""
    db.verify_schema(_company_db(keep_retired=False, host="dropped"))


def test_verify_schema_passes_while_the_retired_tables_are_still_there():
    """删之前（今天公司库的样子）：多出来的表不碍事。"""
    db.verify_schema(_company_db(keep_retired=True, host="today"))


def test_verify_schema_still_refuses_a_missing_required_table():
    """闸门本身没松：真缺一张还在用的必需表，照旧说缺了哪张。"""
    with pytest.raises(dbapi.DbUnavailable, match="files"):
        db.verify_schema(_company_db(keep_retired=False, drop="files", host="broken"))


def test_the_admin_check_does_not_ask_for_the_retired_tables(monkeypatch, capsys):
    """`tools/db_migrate_to_mysql.py --check`：五张表删掉之后报「都齐了」，不把它们当成缺的表开给管理员再建回来。"""
    from tools import db_migrate_to_mysql as tool

    monkeypatch.setattr(tool, "_connect", lambda cfg, prefix=None: _company_db(keep_retired=False))
    assert tool.check({}) == 0
    out = capsys.readouterr().out
    assert "都齐了" in out and not _NAME_RE.search(out), out


# ---------------------------------------------------------------- SQLite：新装不建，老库照开

def _sqlite_names(conn, kind: str) -> set:
    return {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))}


def test_a_fresh_sqlite_database_no_longer_creates_them(tmp_path):
    conn = db.connect(tmp_path / "fresh.db")
    try:
        tables = _sqlite_names(conn, "table")
        indexes = _sqlite_names(conn, "index")
    finally:
        conn.close()
    assert not tables & set(RETIRED), tables & set(RETIRED)
    assert not indexes & set(RETIRED_INDEXES), indexes & set(RETIRED_INDEXES)
    assert {"orders", "files", "change_log", "knowledge_pages", "inbox_facts"} <= tables
    assert "knowledge_vectors" in tables, "向量那张没人写、等用户拍板，照旧建"


#: 0.13 之前那一版建这五张表的原文（逐字取自 2026-10-05 之前的 bll/store/db.py），外加它们身上的四条索引
_OLD_DDL = (
    """CREATE TABLE IF NOT EXISTS skill_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage TEXT NOT NULL DEFAULT 'global',
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    severity TEXT NOT NULL DEFAULT 'hint',
    seen_count INTEGER NOT NULL DEFAULT 1,
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    confirmed_at TEXT NOT NULL DEFAULT ''
)""",
    """CREATE TABLE IF NOT EXISTS read_hints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hint_type TEXT NOT NULL DEFAULT 'layer',
    pattern TEXT NOT NULL DEFAULT '',
    meaning TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'confirmed',
    seen_count INTEGER NOT NULL DEFAULT 1,
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    confirmed_at TEXT NOT NULL DEFAULT ''
)""",
    """CREATE TABLE IF NOT EXISTS pending_ops (
    op_id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)""",
    """CREATE TABLE IF NOT EXISTS data_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL DEFAULT '',
    root_path TEXT NOT NULL DEFAULT '',
    customer_id INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    scan_mode TEXT NOT NULL DEFAULT 'manual',
    last_scan_at TEXT NOT NULL DEFAULT '',
    last_scan_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)""",
    """CREATE TABLE IF NOT EXISTS doc_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')),
    updated_by TEXT NOT NULL DEFAULT ''
)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_root ON data_sources(root_path)",
    "CREATE INDEX IF NOT EXISTS idx_skills_stage ON skill_entries(stage, status)",
    "CREATE INDEX IF NOT EXISTS idx_skills_cat ON skill_entries(category, status)",
    "CREATE INDEX IF NOT EXISTS idx_hints_type ON read_hints(hint_type, status)",
)


#: files 表最早那一版的样子（补列那几列一列都没有）：老库重开时要走「补列」那条路，不只是重新盖章
#: （2026-10-05 复核：原先整份按这一版的建表语句摆，补列那一步实际上没走到几列）
_OLD_FILES_DDL = """CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    sha256 TEXT NOT NULL DEFAULT '',
    src_path TEXT NOT NULL DEFAULT '',
    archive_path TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    parse_status TEXT NOT NULL DEFAULT 'pending',
    parsed_json TEXT NOT NULL DEFAULT '{}',
    thumbnail_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours'))
)"""


def _old_database(path: Path) -> dict:
    """摆一份老版本留下的单机库：这一版的表（files 用最早那一版、缺着后来补的列）+ 五张退役的（带数据、带老索引），
    章是老版本的。返回每张退役表的行数。"""
    raw = sqlite3.connect(str(path))
    try:
        for name, ddl in {**db._TABLES, **db._OPTIONAL_TABLES}.items():     # noqa: SLF001
            raw.execute(_OLD_FILES_DDL if name == "files" else ddl.format(name=name))
        for sql in _OLD_DDL:
            raw.execute(sql)
        raw.execute("INSERT INTO skill_entries(title, body) VALUES('老规矩', '正文')")
        raw.executemany("INSERT INTO read_hints(pattern, meaning) VALUES(?, ?)",
                        [("RED", "红线是切割线"), ("BL-*", "玻璃编号")])
        raw.execute("INSERT INTO pending_ops(op_id, op_type) VALUES('op-1', 'upsert')")
        raw.execute("INSERT INTO data_sources(label, root_path, customer_id) VALUES('山东冠鲁', 'D:/客户/山东冠鲁', 1)")
        raw.execute("INSERT INTO doc_rules(owner, name, body) VALUES('czzhy', 'prompt_doc_format.md', '## common')")
        # 老版本盖的章与这一版不同：重开时要整套再跑一遍（补列、建索引）
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
        return {n: raw.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in RETIRED}
    finally:
        raw.close()


def test_an_old_sqlite_file_with_the_retired_tables_keeps_working(tmp_path, capsys):
    path = tmp_path / "old.db"
    before = _old_database(path)
    conn = db.connect(path)
    try:
        assert db._schema_stamp_of(conn) == db.SCHEMA_STAMP, "重开一次照常盖上这一版的章"   # noqa: SLF001
        after = {n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in RETIRED}
        assert after == before == {"skill_entries": 1, "read_hints": 2, "pending_ops": 1,
                                   "data_sources": 1, "doc_rules": 1}, "程序不删表、不删行"
        assert _sqlite_names(conn, "index") >= set(RETIRED_INDEXES), "老索引留着不碍事"
        have = {str(r[1]) for r in conn.execute("PRAGMA table_info(files)")}
        assert set(db._ADDED_COLUMNS["files"]) <= have, "老库重开照常补列"           # noqa: SLF001
        cur = conn.execute("INSERT INTO orders(contract_no, customer) VALUES('JX-OLD', '山东冠鲁玻璃')")
        conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, source_id) VALUES(?, 'x', 'D:/a.xls', 'k', 1)",
                     (cur.lastrowid,))
        conn.commit()
        from bll.store import customer_overview

        ov = customer_overview.build_overview(conn, "山东冠鲁玻璃")
        assert [f["src_path"] for f in ov["files"]] == ["D:/a.xls"]
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()
    again = db.connect(path)
    try:
        assert again.execute("SELECT COUNT(*) FROM read_hints").fetchone()[0] == 2
    finally:
        again.close()
    assert "索引没建成" not in capsys.readouterr().err


# ---------------------------------------------------------------- 守门：代码里不再提它们，也不发 DROP

_SCAN_DIRS = ("activity", "bll", "ui", "tools")


def _code_files():
    for d in _SCAN_DIRS:
        yield from sorted((ROOT / d).rglob("*.py"))
    yield ROOT / "main.py"


def _docstring_nodes(tree) -> set:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def _literals(path: Path):
    """一份源码里除文件头 / 类与函数说明之外的字符串字面量（f-string 只取写死的那几段）。注释不在 AST 里。"""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    docs = _docstring_nodes(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


def test_no_code_reads_or_writes_the_retired_tables():
    hits = []
    for path in _code_files():
        rel = path.relative_to(ROOT).as_posix()
        for lineno, text in _literals(path):
            if _NAME_RE.search(text):
                hits.append(f"{rel}:{lineno} {text.strip()[:70]!r}")
        source = path.read_text(encoding="utf-8-sig")
        for const in ("_SKILL_ENTRIES_TABLE_SQL", "_READ_HINTS_TABLE_SQL", "_PENDING_OPS_TABLE_SQL",
                      "_DATA_SOURCES_TABLE_SQL", "_DOC_RULES_TABLE_SQL"):
            if re.search(rf"\b{const}\b", source):
                hits.append(f"{rel} 还有 {const}")
    assert not hits, "退役的表又有人读写 / 建了：\n" + "\n".join(hits)


def test_the_schema_lists_leave_them_out():
    for name in RETIRED:
        assert name not in db._TABLES and name not in db._OPTIONAL_TABLES, name          # noqa: SLF001
        assert name not in db._ADDED_COLUMNS, name                                         # noqa: SLF001
        assert not any(k.startswith(name + ".") for k in db._MYSQL_COLUMN_TYPES), name     # noqa: SLF001
        assert not any(re.search(rf"\bON {name}\(", sql) for sql in db._INDEXES), name     # noqa: SLF001
        assert name not in db._schema_stamp_text(), "章跟着建表原文走：原文里不该再有它们"  # noqa: SLF001
    assert "knowledge_vectors" in db._OPTIONAL_TABLES, "向量那张留着，等用户拍板"          # noqa: SLF001


def test_the_admin_statements_neither_mention_nor_drop_them(capsys):
    from tools import db_migrate_to_mysql as tool

    tool.print_ddl(PREFIX)
    tool.print_grants("erpf_app", "%", "jxqchrm2026", PREFIX)
    out = capsys.readouterr().out
    assert "CREATE TABLE IF NOT EXISTS erpf_orders" in out and "GRANT SELECT, INSERT, UPDATE, DELETE" in out
    assert not _NAME_RE.search(out), _NAME_RE.search(out).group(0)
    assert "DROP" not in out.upper()


def test_no_code_ever_emits_a_drop():
    """删表由用户自己动手：程序里一句 DROP 都不写（注释与文件头里说「没有 DROP 权」不算）。"""
    hits = [f"{p.relative_to(ROOT).as_posix()}:{lineno}" for p in _code_files()
            for lineno, text in _literals(p) if re.search(r"\bDROP\s+(TABLE|INDEX)\b", text, re.IGNORECASE)]
    assert not hits, hits
