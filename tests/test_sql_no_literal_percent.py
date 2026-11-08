# -*- coding: utf-8 -*-
"""SQL 里不许写字面的 `LIKE '%…'`（2026-11-08，知识库原件那一笔的存储层审查顺带查出）。

公司库走 `bll/store/dbapi.MySqlConn`：`?` 换成 `%s`，参数非空时 PyMySQL 拿 `query % args` 拼语句——于是 SQL 文本里
任何一个字面 `%` 都会被当成格式符。`bll/check/from_db.load_drawings` 原先写着
`WHERE order_id = ? AND (kind LIKE '%dwg%' OR …)`：单机 SQLite 上一直好好的，公司 MySQL 上「按库里那一单核对」
（明言AI 的 run_check、导入之后的自动重跑）一调就抛「not enough arguments for format string」。
不带参数的那一支（`order_id is None`）参数传 None、PyMySQL 不格式化，所以只有带单号那一支坏。

两条：
- 照 PyMySQL 的做法格式化（`query % 转义过的参数`），`load_drawings(conn, 单号)` 要走得通；
- 扫 bll / activity / web/server / tools 里的字符串常量（文档串除外），不许再出现字面的 `LIKE '…%…'`——
  模式一律当参数绑（`kind LIKE ?`，参数 '%dwg%'），PyMySQL 转义参数值时不会把里面的 % 当格式符。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import dbapi  # noqa: E402


class _FormattingCursor:
    """照 PyMySQL `Cursor.mogrify` 的做法拼语句：参数非空才 `query % 转义过的参数`。"""

    description = None
    lastrowid = 0
    rowcount = 0

    def __init__(self, log: list):
        self.log = log

    def execute(self, sql, args=None):
        if args is not None:
            sql = sql % tuple(f"'{a}'" if isinstance(a, str) else str(a) for a in args)
        self.log.append(sql)

    def fetchall(self):
        return []

    def fetchone(self):
        return None

    def close(self):
        pass


class _Raw:
    def __init__(self):
        self.log: list = []

    def cursor(self):
        return _FormattingCursor(self.log)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def test_load_drawings_for_one_order_formats_on_the_company_mysql():
    from bll.check import from_db

    raw = _Raw()
    conn = dbapi.MySqlConn(raw, prefix="erpf_", tables=("files",), host="h", database="d")
    drawings, unreadable = from_db.load_drawings(conn, 5)
    assert (drawings, unreadable) == ([], 0)
    sent = raw.log[-1]
    assert "erpf_files" in sent and "order_id = 5" in sent
    assert "'%dwg%'" in sent and "'%dxf%'" in sent and "'%drawing%'" in sent


def test_load_drawings_for_the_whole_library_still_works():
    from bll.check import from_db

    raw = _Raw()
    conn = dbapi.MySqlConn(raw, prefix="erpf_", tables=("files",), host="h", database="d")
    assert from_db.load_drawings(conn, None) == ([], 0)


_LITERAL_LIKE = re.compile(r"LIKE\s+'[^']*%", re.IGNORECASE)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def test_no_literal_percent_like_patterns_in_sql_strings():
    hits = []
    for top in ("bll", "activity", "web/server", "tools"):
        for path in sorted((ROOT / top).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            docs = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    if _LITERAL_LIKE.search(node.value):
                        hits.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert not hits, hits
