"""数据库适配层（bll/store/dbapi.py + db.py 的 MySQL 侧，2026-09-05 共库）。零联网。

锁四件事：
1. SQL 翻译规则逐条正确，且**全仓 bll/ activity/ ui/ 里的每一条 SQL 字符串**翻译后不再含
   裸表名、`datetime(`、`INSERT OR`、`?`（AST 扫语料，新写 SQL 用了没覆盖的 sqlite 写法先在这里红）；
2. DDL 翻译：无 AUTOINCREMENT、被索引的 TEXT 列都有长度、`*_json` 是 MEDIUMTEXT、部分索引降级；
3. Row 双向取值；MySqlConn 的 with 语义、空参数传 None、FOUND_ROWS；
4. 配置占位 / 连不上 → DbUnavailable（OSError 子类，中文，不带口令）。
"""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import db, dbapi  # noqa: E402

# 2026-09-20 起还有一档「可选表」（如今是知识页、向量、收件箱那三张；第一张「转换规则按人存」2026-10-05 退役）：
# **SQL 翻译要认它**（不然 `FROM knowledge_pages` 不会被翻成 `erpf_knowledge_pages`），但 `verify_schema`
# 不要求它存在——共库上 erpf_app 没有建表权，要求它存在就是「谁都连不上库」。
# 2026-10-05 退役的五张表不在这两张名单里，下面的翻译例子也换成了还在用的表（`tests/test_retired_tables.py`）。
TABLES = tuple({**db._TABLES, **db._OPTIONAL_TABLES})  # noqa: SLF001
REQUIRED_TABLES = tuple(db._TABLES)  # noqa: SLF001
PREFIX = "erpf_"


def _tx(sql: str) -> str:
    return dbapi.translate_sql(sql, prefix=PREFIX, tables=TABLES)


# ---------------------------------------------------------------- 翻译规则

def test_translate_placeholders_prefix_time_and_ignore():
    assert _tx("SELECT * FROM files WHERE id = ?") == "SELECT * FROM erpf_files WHERE id = %s"
    assert _tx("INSERT INTO orders(contract_no) VALUES(?)") == "INSERT INTO erpf_orders(contract_no) VALUES(%s)"
    assert _tx("UPDATE task_sheets SET order_id = ? WHERE id IN (?,?)") == \
        "UPDATE erpf_task_sheets SET order_id = %s WHERE id IN (%s,%s)"
    assert _tx("DELETE FROM task_lines WHERE task_sheet_id = ?") == "DELETE FROM erpf_task_lines WHERE task_sheet_id = %s"
    assert _tx("SELECT c.name FROM files f JOIN customers c ON c.name = f.customer") == \
        "SELECT c.name FROM erpf_files f JOIN erpf_customers c ON c.name = f.customer"
    # 限定名 table.col 也加前缀；列名 customer 不会碰到表 customers
    assert _tx("SELECT 1 WHERE d.rule_id = check_findings.rule_id AND customer = ?") == \
        "SELECT 1 WHERE d.rule_id = erpf_check_findings.rule_id AND customer = %s"
    assert _tx("UPDATE orders SET customer = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?") == \
        "UPDATE erpf_orders SET customer = %s, updated_at = NOW() WHERE id = %s"
    assert _tx("INSERT OR IGNORE INTO check_dismissals(rule_id) VALUES(?)") == \
        "INSERT IGNORE INTO erpf_check_dismissals(rule_id) VALUES(%s)"
    # 已带前缀的不重复加；information_schema 不碰
    assert _tx("SELECT 1 FROM erpf_files") == "SELECT 1 FROM erpf_files"
    assert _tx("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()") == \
        "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
    # ORDER BY 不受 orders 表名影响
    assert _tx("SELECT * FROM orders ORDER BY order_date") == "SELECT * FROM erpf_orders ORDER BY order_date"


_SQL_HINT = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
_BARE = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE)\s+({'|'.join(TABLES)})\b", re.IGNORECASE)
_SCAN_DIRS = ("bll", "activity", "ui", "tools")
_SKIP_FILES = {"bll/store/db.py", "bll/store/dbapi.py"}


def _sql_strings():
    """AST 扫全仓：所有含 SELECT/INSERT/UPDATE/DELETE 的字符串常量（含 f-string 片段）。"""
    for d in _SCAN_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in _SKIP_FILES:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                elif isinstance(node, ast.JoinedStr):
                    text = "".join(v.value for v in node.values
                                   if isinstance(v, ast.Constant) and isinstance(v.value, str))
                else:
                    continue
                if _SQL_HINT.search(text) and ("FROM" in text.upper() or "INTO" in text.upper()
                                              or "UPDATE" in text.upper()):
                    yield rel, node.lineno, text


def test_every_sql_string_in_repo_translates_cleanly():
    """全仓 SQL 语料：翻译后不得残留 sqlite 专有写法。"""
    offenders = []
    seen = 0
    for rel, lineno, text in _sql_strings():
        seen += 1
        out = _tx(text)
        if "?" in out:
            offenders.append(f"{rel}:{lineno} 残留 ?")
        if "datetime(" in out:
            offenders.append(f"{rel}:{lineno} 残留 datetime(")
        if re.search(r"\bINSERT\s+OR\b", out, re.IGNORECASE):
            offenders.append(f"{rel}:{lineno} 残留 INSERT OR")
        if _BARE.search(out):
            offenders.append(f"{rel}:{lineno} 表名没加前缀：{text[:60]!r}")
        if "sqlite_master" in out or "PRAGMA" in out.upper() or "rowid" in out:
            offenders.append(f"{rel}:{lineno} 用了 sqlite 专有对象：{text[:60]!r}")
        if "||" in out:
            offenders.append(f"{rel}:{lineno} 用了 || 拼接（MySQL 是 OR）")
    assert seen > 100, "语料数异常少，扫描没起作用"
    assert not offenders, "\n".join(offenders)


def test_no_sqlite_only_null_safe_equality():
    """全仓不许再出现 `列 IS ?`——SQLite 的 NULL 安全等于，MySQL 上是语法错。

    2026-09-07 的真实事故：`bll/store/stores.py` 的 save_contract / save_material_list
    去重写成 `(order_id IS ? OR order_id = ?)`。pymysql 是**客户端插值**，所以绑 NULL 时
    拼成 `IS NULL` 侥幸通过、绑真实单号拼成 `IS 349` → 1064。上面那条翻译体检查不出它：
    `?` 已经被换成 `%s`，语法错要到真库才炸。共库后凡是挂到某一单的合同/料单一律入库失败，
    contracts / material_lists / material_lines 全 0 行，用户看到「导进去了但什么都没有」。

    要按 order_id 匹配就用 `bll/store/stores.py::_order_scope`：None 出 `IS NULL`，
    有值出 `= ?`，两个引擎都认。
    """
    # 尾部不能加 \b：`?` 后面通常跟空格或右括号，两边都不是词字符，\b 不成立会整条漏掉。
    bad = re.compile(r"\bIS\s+(?:NOT\s+)?(?:\?|%s)", re.IGNORECASE)
    offenders = [f"{rel}:{lineno} 用了 sqlite 专有的 `IS ?`：{text.strip()[:70]!r}"
                 for rel, lineno, text in _sql_strings() if bad.search(text)]
    assert not offenders, "\n".join(offenders)


# ---------------------------------------------------------------- DDL

def test_mysql_ddl_for_every_table():
    """建表语句要覆盖**每一张**表，含可选那一档——管理员照着建了，公司知识与收件箱的结论才存得进公司库；
    漏了它，那个功能在所有云端机器上永远是本机模式（当初是「规则跟着人走」那张，2026-10-05 退役）。"""
    schema = db.mysql_schema(PREFIX)
    names = [n for n, _ in schema["tables"]]
    assert names == list(TABLES)
    assert "knowledge_pages" in names
    assert "knowledge_pages" not in REQUIRED_TABLES, "可选表不许进 verify_schema 的必需名单"
    for name, ddl in schema["tables"]:
        assert ddl.startswith(f"CREATE TABLE IF NOT EXISTS {PREFIX}{name} (")
        assert ddl.endswith("ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci")
        assert "AUTOINCREMENT" not in ddl and "datetime(" not in ddl
        assert re.search(r"\bINTEGER\b|\bREAL\b", ddl) is None, name
        for line in ddl.splitlines()[1:-1]:
            col, _, rest = line.strip().partition(" ")
            if col.endswith("_json"):
                assert rest.startswith("MEDIUMTEXT"), f"{name}.{col}"
            if rest.startswith(("TEXT", "MEDIUMTEXT")) and "DEFAULT" in rest:
                assert "DEFAULT ('" in rest, f"{name}.{col} 的 TEXT 默认值必须是表达式默认：{rest}"
            if col in ("created_at", "updated_at") and "NOW()" in rest:
                assert rest.startswith("VARCHAR(32)")


def test_indexed_text_columns_have_length():
    """MySQL 的索引不能建在无长度的 TEXT 上：每个被索引的 TEXT 列都要在 _MYSQL_COLUMN_TYPES 里。"""
    schema = db.mysql_schema(PREFIX)
    ddl_by_table = {n: d for n, d in schema["tables"]}
    for _idx, table, sql in schema["indexes"]:
        cols = re.search(r"\((.*)\)$", sql).group(1)
        for part in dbapi._split_top_level(cols):  # noqa: SLF001
            if part.strip().startswith("("):
                continue            # 函数索引的表达式，如 (COALESCE(order_id, -1))
            col = part.strip()
            if not re.match(r"^\w+$", col):
                continue
            line = next((ln for ln in ddl_by_table[table].splitlines()
                         if ln.strip().startswith(col + " ")), None)
            assert line is not None, f"{table}.{col} 不在建表语句里"
            assert not re.search(r"\b(TEXT|MEDIUMTEXT)\b", line), \
                f"{table}.{col} 被索引却仍是 TEXT，请补 _MYSQL_COLUMN_TYPES"


def test_index_translation_special_cases():
    name, table, sql = dbapi.to_mysql_index(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_chatmsg_ref ON chat_messages(source_ref)"
        " WHERE source_ref <> ''")
    assert (name, table) == ("idx_chatmsg_ref", "chat_messages")
    assert sql == "CREATE INDEX idx_chatmsg_ref ON erpf_chat_messages (source_ref)"   # 部分索引降级、去 UNIQUE
    name, table, sql = dbapi.to_mysql_index(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_drafts_key ON form_drafts(form_key, COALESCE(order_id, -1))")
    assert sql == "CREATE UNIQUE INDEX idx_drafts_key ON erpf_form_drafts (form_key, (COALESCE(order_id, -1)))"
    name, table, sql = dbapi.to_mysql_index("CREATE INDEX IF NOT EXISTS idx_files_order ON files(order_id)")
    assert sql == "CREATE INDEX idx_files_order ON erpf_files (order_id)"


def test_added_columns_translate():
    schema = db.mysql_schema(PREFIX)
    cols = {f"{t}.{c}": ddl for t, c, ddl in schema["columns"]}
    assert cols["orders.external_order_no"].startswith("external_order_no TEXT NOT NULL DEFAULT ('')")
    assert cols["customers.crm_customer_id"] == "crm_customer_id BIGINT"
    assert cols["files.customer"].startswith("customer VARCHAR(200)")


# ---------------------------------------------------------------- Row / MySqlConn

def test_row_supports_name_and_position():
    row = dbapi.Row((1, "甲", None), {"id": 0, "customer": 1, "note": 2})
    assert row["id"] == 1 and row[1] == "甲" and row[2] is None
    assert dict(row) == {"id": 1, "customer": "甲", "note": None}
    assert row.keys() == ["id", "customer", "note"] and row.get("nope", 7) == 7
    with pytest.raises(IndexError):
        row["missing"]
    a, b, c = row
    assert (a, b, c) == (1, "甲", None)


class _FakeCursor:
    def __init__(self, log):
        self.log = log
        self.description = (("id",), ("customer",))
        self.lastrowid = 42
        self.rowcount = 1
        self._rows = [(1, "甲"), (2, "乙")]

    def execute(self, sql, args=None):
        self.log.append(("execute", sql, args))

    def executemany(self, sql, seq):
        self.log.append(("executemany", sql, list(seq)))

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchmany(self, n=1):
        rows, self._rows = self._rows[:n], self._rows[n:]
        return rows

    def __iter__(self):
        while self._rows:
            yield self._rows.pop(0)

    def close(self):
        self.log.append(("close",))


class _FakeRaw:
    def __init__(self):
        self.log = []

    def cursor(self):
        return _FakeCursor(self.log)

    def commit(self):
        self.log.append(("commit",))

    def rollback(self):
        self.log.append(("rollback",))

    def close(self):
        self.log.append(("closed",))


def test_mysqlconn_translates_and_keeps_sqlite_transaction_semantics():
    raw = _FakeRaw()
    conn = dbapi.MySqlConn(raw, prefix=PREFIX, tables=TABLES, host="h", database="d")
    cur = conn.execute("SELECT id, customer FROM orders WHERE id = ?", (1,))
    assert raw.log[-1] == ("execute", "SELECT id, customer FROM erpf_orders WHERE id = %s", (1,))
    row = cur.fetchone()
    assert row["customer"] == "甲" and row[0] == 1 and cur.lastrowid == 42 and cur.rowcount == 1
    # 空参数传 None（否则 pymysql 会对 SQL 里的 % 做格式化）
    conn.execute("SELECT 1 FROM files")
    assert raw.log[-1][2] is None
    conn.executemany("DELETE FROM task_lines WHERE task_sheet_id = ?", [(1,), (2,)])
    assert raw.log[-1] == ("executemany", "DELETE FROM erpf_task_lines WHERE task_sheet_id = %s", [(1,), (2,)])

    with conn:
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", ("x", 1))
    assert raw.log[-1] == ("commit",) and ("closed",) not in raw.log
    with pytest.raises(RuntimeError):
        with conn:
            raise RuntimeError("boom")
    assert raw.log[-1] == ("rollback",) and ("closed",) not in raw.log
    conn.close()
    assert raw.log[-1] == ("closed",)
    with pytest.raises(NotImplementedError):
        conn.cursor()


def test_connect_mysql_refuses_placeholders_without_touching_network():
    with pytest.raises(dbapi.DbUnavailable, match="连接配置"):
        dbapi.connect_mysql({"host": "TODO(plant)", "user": "erpf_app", "password": "TODO(plant)",
                             "database": "jxqchrm2026"}, tables=TABLES)
    assert issubclass(dbapi.DbUnavailable, OSError)


def test_connect_mysql_unreachable_host_says_human_words_without_password(monkeypatch):
    pymysql = pytest.importorskip("pymysql")

    def boom(**kwargs):
        raise pymysql.err.OperationalError(2003, "can't connect")

    monkeypatch.setattr(dbapi.pymysql, "connect", boom)
    with pytest.raises(dbapi.DbUnavailable) as info:
        dbapi.connect_mysql({"host": "rds.example", "user": "erpf_app", "password": "s3cret",
                             "database": "jxqchrm2026"}, tables=TABLES)
    assert "连不上公司数据库" in str(info.value) and "s3cret" not in str(info.value)


def test_db_connect_routes_by_engine(monkeypatch, tmp_path):
    """没给路径时按配置分流；engine=mysql 连不上 → DbUnavailable，**不静默回落 SQLite**。

    两条拦截各验一次（2026-09-15 加了登录闸门之后）：
    ① 没登录公司账号 → 闸门先拦（`company_db_login_gate`）；
    ② 登录了但连接配置还是占位 → `connect_mysql` 再拦。
    两条都必须抛 DbUnavailable 并说清原因（2026-09-28 铁律 12 起只说原因、不再指去设置页）
    ——**静默回落到空 SQLite 是这条链上最贵的一种失败**
    （CLAUDE.md「data_root 写错 = 整个系统静默退回空库」那条事故）。
    """
    import bll.store.db as db_mod

    monkeypatch.setattr(db_mod, "load_db_config", lambda: {"engine": "mysql", "host": "TODO(plant)"})

    # ① 未登录：闸门拦下
    with pytest.raises(OSError, match="公司账号") as got:
        db_mod.connect()
    assert "登录" in str(got.value) and "设置页" not in str(got.value)

    # ② 假装已登录：轮到连接配置那一关
    monkeypatch.setattr(db_mod, "company_db_login_gate", lambda cfg=None: "")
    with pytest.raises(OSError, match="连接配置") as got:
        db_mod.connect()
    assert "设置页" not in str(got.value)
    # 给了路径永远是 sqlite（测试与工具用）
    conn = db_mod.connect(tmp_path / "x.db")
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    conn.close()


def test_table_exists_on_sqlite():
    conn = db.connect(":memory:")
    assert dbapi.table_exists(conn, "orders") and not dbapi.table_exists(conn, "nope")
    conn.close()


def test_load_db_config_auto_engine(monkeypatch):
    """auto：取回过真 db.yaml 才是 mysql；显式 sqlite / mysql 强制；占位模板不算配置。"""
    import bll.config as cfg

    placeholder = {"engine": "mysql", "host": "TODO(plant)", "password": "TODO(plant)", "port": 3306}
    real = {"engine": "mysql", "host": "rm-x.mysql.rds.aliyuncs.com", "password": "p", "port": 3306}

    monkeypatch.setattr(cfg, "load_app_config", lambda: {})
    monkeypatch.setattr(cfg, "_load_yaml", lambda stem: placeholder if stem == "db" else {})
    assert cfg.load_db_config() == {"engine": "sqlite"}
    monkeypatch.setattr(cfg, "_load_yaml", lambda stem: real if stem == "db" else {})
    got = cfg.load_db_config()
    assert got["engine"] == "mysql" and got["host"] == "rm-x.mysql.rds.aliyuncs.com"

    monkeypatch.setattr(cfg, "load_app_config", lambda: {"database": {"engine": "sqlite"}})
    assert cfg.load_db_config() == {"engine": "sqlite"}            # 强制单机
    monkeypatch.setattr(cfg, "load_app_config", lambda: {"database": {"engine": "MySQL"}})
    monkeypatch.setattr(cfg, "_load_yaml", lambda stem: placeholder if stem == "db" else {})
    assert cfg.load_db_config()["engine"] == "mysql"                # 强制公司库，占位也不回落


def test_parse_version():
    assert dbapi.parse_version("8.0.36-log") == (8, 0, 36)
    assert dbapi.parse_version("5.7.44") < dbapi.MIN_MYSQL_VERSION
    assert dbapi.parse_version("") == (0, 0, 0)
