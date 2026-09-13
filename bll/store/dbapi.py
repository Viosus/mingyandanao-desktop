"""数据库适配层：sqlite3 原样直通，MySQL 走一个模仿 sqlite3 表面的连接包装（2026-09-05）。

定位
----
用户拍板 ERPF 与「锦绣前程综合管理系统」共库（目标是阿里云 RDS MySQL 8.0，不存 ECS）。
全仓 30 多个模块写的是 sqlite3 风格的裸 SQL、吃 `conn` 参数；唯一的连接工厂是
bll/store/db.connect()。所以不上 ORM、不改几百处调用点，只在这一层把差异吃掉：

- SQLite 路径：`db.connect()` 仍返回原生 `sqlite3.Connection`，本模块不介入。
- MySQL 路径：`MySqlConn` 提供 execute / executemany / commit / rollback / close / with，
  `execute` 里做**确定性翻译**（规则有单测逐条锁定，tests/test_dbapi.py 还用 AST 扫全仓 SQL 语料）：
  1. 占位符 `?` → `%s`（SQL 字面量里没有 `?`，LIKE 的模式都走参数）；
  2. 表名加前缀：`FROM|JOIN|INTO|UPDATE <表>` 与 `<表>.<列>` 两种上下文里的 28 个已知表名
     换成 `erpf_<表>`（`\\b` 边界：`customer` 列不会碰到 `customers` 表）；
  3. `datetime('now', 'localtime')` → `NOW()`（文本列接受它的字符串形式，与 sqlite 逐字相同）；
  4. `INSERT OR IGNORE` → `INSERT IGNORE`。
- 行对象 `Row`：同时支持 `row["col"]`、`row[0]`、`dict(row)`、`keys()`——全仓约 160 处按位置取值不用改。
- 事务：与 sqlite3 一致——隐式开启、显式 commit；`with conn:` 无异常 commit、有异常 rollback、
  **不关连接**（pymysql 自己的 `with` 会关，不能透传）。会话隔离级别设为 READ COMMITTED：
  长寿命连接（对话服务）每次 SELECT 都看到最新提交，不会卡在旧快照上。
- `CLIENT.FOUND_ROWS`：让 `UPDATE` 的 rowcount = 匹配行数，与 sqlite 一致
  （bll/store/order_ops.bind_files、chat_records 补挂单号的逻辑靠它）。
- 连不上 / 没配好 / 缺表 → `DbUnavailable`（继承 OSError，activity 层几十处 `except OSError`
  自然接住，界面显示中文、表格不清空）。文案只带主机不带口令（铁律 6）。
- 应用账号只有 DML：建表 / 加列 / 建索引由管理员用 tools/db_migrate_to_mysql.py 执行，
  运行时只 `verify_schema` 核对，缺什么说什么（铁律 3）。

DDL 翻译（`to_mysql_ddl` / `to_mysql_index`，给工具与测试用）
--------------------------------------------------------------
- `INTEGER PRIMARY KEY AUTOINCREMENT` → `BIGINT PRIMARY KEY AUTO_INCREMENT`；`REAL` → `DOUBLE`；
  其余 `INTEGER` → `BIGINT`；`TEXT PRIMARY KEY` → `VARCHAR(100) PRIMARY KEY`；
- `TEXT DEFAULT (datetime('now','localtime'))` → `VARCHAR(32) DEFAULT (DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s'))`
  （表达式默认值需 MySQL ≥ 8.0.13，连接时校验版本）；
- 被索引的 TEXT 列按 db._MYSQL_COLUMN_TYPES 给 `VARCHAR(n)`（MySQL 的索引不能建在无长度的 TEXT 上）；
  `*_json`、content、body 这类长文本给 `MEDIUMTEXT`（MySQL TEXT 只有 64 KB，一份 PDF 的 parsed_json
  就能超）；其余 TEXT 保持 TEXT，其 `DEFAULT ''` 写成表达式默认 `DEFAULT ('')`；
- 表选项 `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci`（与若依表同库同排序规则）；
- 索引：MySQL 没有 `CREATE INDEX IF NOT EXISTS`，工具先查 information_schema 再建；
  chat_messages.source_ref 的部分唯一索引在 MySQL 不存在 → 普通索引 + 应用层去重；
  form_drafts 的 `COALESCE` 唯一索引 → 函数索引。

拍板留档（2026-09-04/05，同 docs/锦绣前程综合管理系统_结构说明.md 第十节）
----------------------------------------------------------------------------
ERPF 业务数据的第二去向 = RDS MySQL `jxqchrm2026` 库的 `erpf_*` 表，与综合管理系统共库、不存 ECS；
ERPF 只读它的 5 张表、零写入；客户以 CRM 为准、单号以 LKD 的 JX 号为准（只采用不生成，临时号 LS）；
连接口令走 bll/auth/db_provision.py 登录下发，不进安装包、不进 git。
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Callable, Iterable, Sequence

try:  # 驱动可选：SQLite 路径不需要它；缺了只在真要连 MySQL 时如实报
    import pymysql
    from pymysql.constants import CLIENT as _CLIENT

    _MYSQL_ERRORS: tuple = (pymysql.Error,)
    _MYSQL_INTEGRITY: tuple = (pymysql.err.IntegrityError,)
except ImportError:  # pragma: no cover - 取决于环境
    pymysql = None
    _CLIENT = None
    _MYSQL_ERRORS = ()
    _MYSQL_INTEGRITY = ()

#: `except dbapi.Error:` 同时接住两种驱动的错误（元组，直接放在 except 后面）
Error: tuple = (sqlite3.Error, *_MYSQL_ERRORS)
IntegrityError: tuple = (sqlite3.IntegrityError, *_MYSQL_INTEGRITY)

MIN_MYSQL_VERSION = (8, 0, 13)      # 表达式默认值（DEFAULT (expr)）从 8.0.13 起才有
DEFAULT_PREFIX = "erpf_"

#: 长文本列（MySQL TEXT 只有 64 KB）；`*_json` 另按后缀判
LONG_TEXT_COLUMNS = frozenset({
    "content", "body", "remark_raw", "requirements_text", "text", "process_req",
    "remark", "note", "where_text", "message", "detail",
})

# `datetime('now', …)` 整体翻成 MySQL 的 NOW()。修饰词写成通配是有意的：2026-09-11 把
# 全仓的 `'localtime'` 换成了 `'+8 hours'`（SQLite 的 'now' 是 UTC，加 8 小时才是北京时间，
# 与共库会话时区 +08:00 对齐，见 bll/clock.py），这里必须两种都认——只认一种的话，
# 漏改或回滚一处就会让那句 SQL 原样发给 MySQL，`datetime('now','localtime')` 在 MySQL 上
# 是「参数个数不对」的函数调用，直接 1582 报错。
_TIME_FN_RE = re.compile(r"datetime\(\s*'now'\s*,\s*'[^']*'\s*\)", re.IGNORECASE)
_OR_IGNORE_RE = re.compile(r"\bINSERT\s+OR\s+IGNORE\b", re.IGNORECASE)
_MYSQL_NOW_TEXT = "DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')"


class DbUnavailable(OSError):
    """连不上 / 没配好 / 缺表。消息已是中文人话，可直接进界面。"""


# ---------------------------------------------------------------- SQL 翻译

def _names_pattern(tables: Sequence[str]) -> str:
    return "|".join(sorted((re.escape(t) for t in tables), key=len, reverse=True))


def translate_sql(sql: str, *, prefix: str, tables: Sequence[str]) -> str:
    """把 sqlite 风格的语句翻成 MySQL 能吃的（规则见文件头）。纯函数，可单测。"""
    out = _TIME_FN_RE.sub("NOW()", sql)
    out = _OR_IGNORE_RE.sub("INSERT IGNORE", out)
    if prefix and tables:
        names = _names_pattern(tables)
        by_keyword = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE)(\s+)({names})\b(?!\.)", re.IGNORECASE)
        out = by_keyword.sub(lambda m: f"{m.group(1)}{m.group(2)}{prefix}{m.group(3)}", out)
        qualified = re.compile(rf"(?<![\w.])({names})(?=\.\w)")
        out = qualified.sub(lambda m: f"{prefix}{m.group(1)}", out)
    return out.replace("?", "%s")


# ---------------------------------------------------------------- 行与游标

class Row(tuple):
    """既能按列名取（`row["id"]`、`dict(row)`）也能按位置取（`row[0]`）的行，模仿 sqlite3.Row。"""

    def __new__(cls, values: Iterable[Any], keys: dict[str, int]):
        obj = tuple.__new__(cls, values)
        obj._keys = keys
        return obj

    def __getitem__(self, key):  # type: ignore[override]
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._keys[key])
            except KeyError:
                raise IndexError(f"No item with that key: {key}") from None
        return tuple.__getitem__(self, key)

    def keys(self) -> list[str]:
        return list(self._keys)

    def get(self, key: str, default=None):
        try:
            return self[key]
        except IndexError:
            return default


class _Cursor:
    """包一层 pymysql 游标：产出 Row，暴露 lastrowid / rowcount / description。"""

    def __init__(self, raw) -> None:
        self._raw = raw
        keys: dict[str, int] = {}
        for i, d in enumerate(raw.description or ()):
            keys.setdefault(d[0], i)          # 重名列取第一个，与 sqlite3.Row 一致
        self._keys = keys

    @property
    def lastrowid(self):
        return self._raw.lastrowid

    @property
    def rowcount(self):
        return self._raw.rowcount

    @property
    def description(self):
        return self._raw.description

    def fetchone(self):
        r = self._raw.fetchone()
        return None if r is None else Row(r, self._keys)

    def fetchall(self):
        return [Row(r, self._keys) for r in self._raw.fetchall()]

    def fetchmany(self, size: int = 1):
        return [Row(r, self._keys) for r in self._raw.fetchmany(size)]

    def __iter__(self):
        for r in self._raw:
            yield Row(r, self._keys)

    def close(self) -> None:
        self._raw.close()


# ---------------------------------------------------------------- 连接包装

class MySqlConn:
    """模仿 sqlite3.Connection 表面的 MySQL 连接。构造用 connect_mysql()，别直接 new。"""

    row_factory = None      # 与 sqlite3 同名属性，db.connect 不会去设它

    def __init__(self, raw, *, prefix: str, tables: Sequence[str], host: str = "",
                 database: str = "") -> None:
        self._raw = raw
        self.prefix = prefix
        self.tables = tuple(tables)
        self.host = host
        self.database = database

    # -- 翻译与参数 --

    def translate(self, sql: str) -> str:
        return translate_sql(sql, prefix=self.prefix, tables=self.tables)

    @staticmethod
    def _args(params) -> tuple | None:
        # 空参数必须传 None：pymysql 见到非 None 才做 % 格式化，DDL 里的 '%Y-%m-%d' 会被吃掉
        if params is None:
            return None
        if isinstance(params, dict):
            return params or None
        params = tuple(params)
        return params or None

    # -- sqlite3 表面 --

    def execute(self, sql: str, params=()) -> _Cursor:
        cur = self._raw.cursor()
        try:
            cur.execute(self.translate(sql), self._args(params))
        except BaseException:
            cur.close()
            raise
        return _Cursor(cur)

    def executemany(self, sql: str, seq_of_params) -> _Cursor:
        cur = self._raw.cursor()
        try:
            cur.executemany(self.translate(sql), [self._args(p) or () for p in seq_of_params])
        except BaseException:
            cur.close()
            raise
        return _Cursor(cur)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()

    def cursor(self):
        raise NotImplementedError("MySqlConn 不提供裸游标；请用 conn.execute()（全仓约定）。")

    def __enter__(self) -> "MySqlConn":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self._raw.commit()
        else:
            self._raw.rollback()


def is_mysql(conn) -> bool:
    return isinstance(conn, MySqlConn)


def table_exists(conn, name: str) -> bool:
    """某张 ERPF 表在不在。sqlite 查 sqlite_master；MySQL 查 information_schema（带前缀）。"""
    if is_mysql(conn):
        row = conn.execute(
            "SELECT 1 FROM information_schema.tables"
            " WHERE table_schema = DATABASE() AND table_name = ?",
            (conn.prefix + name,)).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return row is not None


def _placeholder(value) -> bool:
    text = str(value or "").strip()
    return not text or text.startswith("TODO")


def parse_version(text: str) -> tuple[int, ...]:
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    if not m:
        return (0, 0, 0)
    return tuple(int(x or 0) for x in m.groups())


def connect_mysql(cfg: dict, *, tables: Sequence[str],
                  verify: Callable[["MySqlConn"], None] | None = None) -> MySqlConn:
    """按 db.yaml 的参数连 MySQL。任何问题都抛 DbUnavailable（中文），不带口令。"""
    host = str(cfg.get("host") or "").strip()
    password = str(cfg.get("password") or "")
    user = str(cfg.get("user") or "").strip()
    database = str(cfg.get("database") or "").strip()
    if _placeholder(host) or _placeholder(password) or not user or not database:
        raise DbUnavailable("还没有取到公司数据库的连接配置，请到设置页登录公司账号连接。")
    if pymysql is None:
        raise DbUnavailable("这台机器缺少 PyMySQL 驱动，连不了公司数据库。请用安装包重装，"
                            "或在开发机上 pip install PyMySQL。")
    prefix = str(cfg.get("table_prefix") or DEFAULT_PREFIX)
    try:
        timeout = float(cfg.get("connect_timeout_s") or 8)
    except (TypeError, ValueError):
        timeout = 8.0
    ssl_opt = None
    if cfg.get("ssl", True):
        ca = str(cfg.get("ssl_ca") or "").strip()
        # 给了 CA 就校验证书；没给只加密不校验（RDS 的 CA 文件装机时可选）
        ssl_opt = {"ca": ca} if ca else {"check_hostname": False}
    try:
        port = int(cfg.get("port") or 3306)
    except (TypeError, ValueError):
        port = 3306
    try:
        raw = pymysql.connect(
            host=host, port=port, user=user, password=password, database=database,
            charset="utf8mb4", autocommit=False, client_flag=_CLIENT.FOUND_ROWS,
            connect_timeout=timeout, read_timeout=max(timeout, 30.0),
            write_timeout=max(timeout, 30.0), ssl=ssl_opt)
    except (*_MYSQL_ERRORS, OSError) as exc:
        code = exc.args[0] if getattr(exc, "args", None) else None
        if code in (1044, 1045):
            # 口令 / 授权被拒：**不是网络问题**，多半是管理员换过口令了（上线日收权靠的就是这一步，
            # 见 docs/账号系统上线_管理员落地.md 第 5 节）。这时说「检查网络」会把人往岔路上引。
            raise DbUnavailable("公司数据库拒绝了这台机器的口令——多半是管理员换过口令了。"
                                "到设置页「账号与权限」重新登录一次，会取回新的连接配置。") from exc
        raise DbUnavailable(f"连不上公司数据库（主机 {host}），请检查网络后点「刷新」重试。") from exc

    conn = MySqlConn(raw, prefix=prefix, tables=tables, host=host, database=database)
    try:
        with raw.cursor() as c:
            c.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            c.execute("SET time_zone = '+08:00'")
            c.execute("SELECT VERSION()")
            version = str((c.fetchone() or ("",))[0])
        raw.commit()
        if parse_version(version) < MIN_MYSQL_VERSION:
            raise DbUnavailable(
                f"公司数据库的 MySQL 版本是 {version}，低于 8.0.13，表达式默认值用不了，请升级。")
        if verify is not None:
            verify(conn)
    except DbUnavailable:
        raw.close()
        raise
    except _MYSQL_ERRORS as exc:
        raw.close()
        raise DbUnavailable(f"公司数据库连上了但初始化会话失败（主机 {host}），请联系管理员。") from exc
    return conn


# ---------------------------------------------------------------- DDL 翻译

def parse_columns(ddl: str) -> list[tuple[str, str]]:
    """把 db.py 的建表模板（已 format 表名）拆成 [(列名, 定义)]。模板一列一行，靠行结构。"""
    out: list[tuple[str, str]] = []
    inside = False
    for raw in ddl.splitlines():
        line = raw.strip()
        if not inside:
            if line.upper().startswith("CREATE TABLE"):
                inside = True
            continue
        if line.startswith(")"):
            break
        if not line:
            continue
        line = line.rstrip(",")
        name, _, definition = line.partition(" ")
        out.append((name, definition.strip()))
    return out


def _mysql_column(table: str, col: str, definition: str,
                  column_types: dict[str, str]) -> str:
    d = definition.strip()
    if re.match(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", d, re.IGNORECASE):
        return f"{col} BIGINT PRIMARY KEY AUTO_INCREMENT"
    if re.match(r"TEXT\s+PRIMARY\s+KEY", d, re.IGNORECASE):
        return f"{col} VARCHAR(100) PRIMARY KEY"
    m = re.match(r"(INTEGER|REAL|TEXT)\b(.*)$", d, re.IGNORECASE | re.DOTALL)
    if not m:
        raise ValueError(f"认不出的列定义：{table}.{col} {definition}")
    base, rest = m.group(1).upper(), m.group(2)
    if base == "INTEGER":
        return f"{col} BIGINT{rest}"
    if base == "REAL":
        return f"{col} DOUBLE{rest}"
    # TEXT
    if _TIME_FN_RE.search(rest):
        rest = _TIME_FN_RE.sub(_MYSQL_NOW_TEXT, rest)
        return f"{col} VARCHAR(32){rest}"
    key = f"{table}.{col}"
    if key in column_types:
        return f"{col} {column_types[key]}{rest}"
    mtype = "MEDIUMTEXT" if (col.endswith("_json") or col in LONG_TEXT_COLUMNS) else "TEXT"
    rest = re.sub(r"DEFAULT\s+('(?:[^']|'')*')", r"DEFAULT (\1)", rest)
    return f"{col} {mtype}{rest}"


def to_mysql_ddl(table: str, sqlite_ddl: str, *, prefix: str = DEFAULT_PREFIX,
                 column_types: dict[str, str] | None = None) -> str:
    """一张表的 sqlite 建表模板（已 format 表名）→ MySQL 建表语句。"""
    cols = parse_columns(sqlite_ddl)
    body = ",\n".join("    " + _mysql_column(table, c, d, column_types or {}) for c, d in cols)
    return (f"CREATE TABLE IF NOT EXISTS {prefix}{table} (\n{body}\n)"
            " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci")


_INDEX_RE = re.compile(
    r"CREATE\s+(UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s+ON\s+(\w+)\s*\((.*)\)\s*(WHERE\b.*)?$",
    re.IGNORECASE | re.DOTALL)


def _split_top_level(text: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return parts


def to_mysql_index(index_sql: str, *, prefix: str = DEFAULT_PREFIX) -> tuple[str, str, str]:
    """一条 sqlite 建索引语句 → (索引名, 表名(不带前缀), MySQL 语句)。

    部分索引（带 WHERE）在 MySQL 不存在：去掉 WHERE 与 UNIQUE（唯一性靠应用层去重）；
    含表达式的列写成函数索引 `(expr)`。
    """
    text = " ".join(index_sql.split())
    m = _INDEX_RE.match(text)
    if not m:
        raise ValueError(f"认不出的索引语句：{index_sql}")
    unique, name, table, cols, where = m.groups()
    parts = []
    for p in _split_top_level(cols):
        parts.append(f"({p})" if "(" in p else p)
    unique_kw = "UNIQUE " if (unique and not where) else ""
    return name, table, f"CREATE {unique_kw}INDEX {name} ON {prefix}{table} ({', '.join(parts)})"


def mysql_column_ddl(table: str, col: str, sqlite_def: str, *,
                     column_types: dict[str, str] | None = None) -> str:
    """补列用：一段 sqlite 列定义 → MySQL 的列定义（不含 ALTER TABLE 前缀）。"""
    return _mysql_column(table, col, sqlite_def, column_types or {})
