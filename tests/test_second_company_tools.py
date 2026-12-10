# -*- coding: utf-8 -*-
"""接第二家公司（明之言测试版，2026-10-10）：一个只有 erpf_* 表、没有综合管理系统（若依）的库，三样工具要跟得上。

1. `db_migrate_to_mysql.print_grants`：若依那十一张 GRANT 一条不印——MySQL 的表级 GRANT 要求表存在，
   对着新库执行，第一条若依 GRANT 就 1146、后面整段中断。2026-10-10 时这是 `--no-ruoyi` 的行为、缺省照旧印若依的；
   **2026-10-14 若依弃用（用户「若依相关的都可以删了」）之后它就是唯一的行为**，`--no-ruoyi` 留作照收、什么都不改的
   兼容参数（留档里照抄的命令要能跑）。
2. `db_smoke`：同一天起不再试读若依那几张（缺省就不碰），`--no-ruoyi` 同样只是兼容参数。
3. `tools/setup_private_routing.sh`：按公司目录分发的是五份（auth|db|oss|company|plant，与 2026-09-29 之后的真机一致），
   老的三份正则不许再印出来给人贴；服务器上的 shell 脚本必须 LF、无 BOM
   （docs/发版与运维.md：BOM+CRLF 让 `set -e` 与 reload 静默失效）。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_CRM = re.compile(r"\btb_hrm\w+|\btb_api_erp_bupian\b")


def _grants(capsys, **kw) -> str:
    from tools import db_migrate_to_mysql as tool

    tool.print_grants("erpf_app", "%", "mzy_erpf", "erpf_", **kw)
    return capsys.readouterr().out


def test_grants_never_cover_any_crm_table(capsys):
    """2026-10-14 起缺省就是只授 erpf_* 表：若依的表一张不授，`ruoyi=` 形参与两份若依表名单都删了。"""
    from tools import db_migrate_to_mysql as tool

    out = _grants(capsys)
    assert "CREATE USER 'erpf_app'@'%' IDENTIFIED BY '<口令>' REQUIRE SSL;" in out
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON mzy_erpf.erpf_orders TO 'erpf_app'@'%';" in out
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON mzy_erpf.erpf_knowledge_pages TO" in out, "可选表也要授"
    assert not _CRM.search(out), _CRM.search(out).group(0)
    assert out.rstrip().endswith("FLUSH PRIVILEGES;")
    assert not hasattr(tool, "RUOYI_READ_TABLES") and not hasattr(tool, "RUOYI_FINANCE_TABLES")


def test_cli_no_ruoyi_flag_is_still_accepted_and_changes_nothing(capsys):
    """留档里照抄的 `--no-ruoyi` 照旧能跑（兼容参数），输出与不带它逐字相同。"""
    from tools import db_migrate_to_mysql as tool

    assert tool.main(["--print-grants", "--no-ruoyi", "--db", "mzy_erpf", "--user", "erpf_app"]) == 0
    with_flag = capsys.readouterr().out
    assert tool.main(["--print-grants", "--db", "mzy_erpf", "--user", "erpf_app"]) == 0
    without = capsys.readouterr().out
    assert with_flag == without
    assert "ON mzy_erpf.erpf_orders TO 'erpf_app'@'%'" in with_flag
    assert not _CRM.search(with_flag)


class _Row:
    def __init__(self, value):
        self._value = value

    def fetchone(self):
        return (self._value,)


class _FakeConn:
    """只有 erpf_* 表的库：数 erpf 表给 0 行，碰若依表就像 MySQL 1146 那样抛。"""

    host = "rm-test.mysql.rds.aliyuncs.com"
    database = "mzy_erpf"
    prefix = "erpf_"

    def execute(self, sql, params=None):
        if _CRM.search(sql):
            raise sqlite3.OperationalError("no such table")
        if "VERSION()" in sql:
            return _Row("8.0.36")
        if "time_zone" in sql:
            return _Row("+08:00")
        return _Row(0)

    def close(self):
        pass


def _patched_smoke(monkeypatch):
    from tools import db_smoke

    monkeypatch.setattr(db_smoke, "_connect", lambda cfg, prefix=None: _FakeConn())
    monkeypatch.setattr(db_smoke, "_load_db_cfg", lambda: {"user": "erpf_app"})
    return db_smoke


def test_db_smoke_never_reads_the_crm_tables(monkeypatch, capsys):
    """2026-10-14 起缺省就不碰若依的表（假库一碰就抛 1146 那样的错）：只有 erpf_* 表的库全部通过。"""
    db_smoke = _patched_smoke(monkeypatch)
    assert db_smoke.main([]) == 0
    out = capsys.readouterr().out
    assert "全部通过" in out and "读不了" not in out
    assert not _CRM.search(out)


def test_db_smoke_still_accepts_the_old_no_ruoyi_flag(monkeypatch, capsys):
    db_smoke = _patched_smoke(monkeypatch)
    assert db_smoke.main(["--no-ruoyi"]) == 0
    assert "全部通过" in capsys.readouterr().out


def test_print_ddl_also_prints_the_added_columns_a_fresh_db_would_lack(capsys):
    """2026-10-11 撞到的：新库照 --print-ddl 建、--check 说齐了，客户端 verify_schema 却拒「缺列 files.oss_key」——
    `files.oss_key` 只在 `_ADDED_COLUMNS` 里、CREATE TABLE 里没有。建新库的清单里必须带上这几条 ALTER。"""
    from tools import db_migrate_to_mysql as tool

    alters = tool.added_column_alters("erpf_")
    assert any(a.startswith("ALTER TABLE erpf_files ADD COLUMN oss_key") for a in alters), alters
    # CREATE 里已经有的列（files.customer 早就折进建表语句了）不印，否则新库执行到它就 1060
    assert not any(a.startswith("ALTER TABLE erpf_files ADD COLUMN customer ") for a in alters), alters
    tool.print_ddl("erpf_")
    out = capsys.readouterr().out
    assert "ALTER TABLE erpf_files ADD COLUMN oss_key" in out and "补列" in out


class _SchemaConn:
    """按 HEAD 的 schema 伪造一个 MySQL 库的 information_schema：全部表、索引都在，列可以按名字挖掉几个。"""

    prefix = "erpf_"

    def __init__(self, missing_cols=()):
        from bll.store import db, dbapi

        schema = db.mysql_schema(self.prefix)
        all_tables = {**db._TABLES, **db._OPTIONAL_TABLES}  # noqa: SLF001
        self._tables = [self.prefix + n for n, _ in schema["tables"]]
        cols = set()
        for name, ddl in all_tables.items():
            for col, _d in dbapi.parse_columns(ddl.format(name=name)):
                cols.add((self.prefix + name, col))
        for t, c, _d in schema["columns"]:
            cols.add((self.prefix + t, c))
        self._cols = cols - set(missing_cols)
        self._idx = [(self.prefix + t, i) for i, t, _s in list(schema["indexes"]) + list(schema.get("extra") or [])]

    def execute(self, sql, params=None):
        if "information_schema.tables" in sql:
            rows = [(t,) for t in self._tables]
        elif "information_schema.columns" in sql:
            rows = sorted(self._cols)
        elif "information_schema.statistics" in sql:
            rows = self._idx
        else:
            raise AssertionError(sql)
        return iter(rows)

    def close(self):
        pass


def test_check_reports_a_missing_added_column_and_is_quiet_when_all_present(monkeypatch, capsys):
    from tools import db_migrate_to_mysql as tool

    monkeypatch.setattr(tool, "_connect", lambda cfg, prefix=None, **kw: _SchemaConn(missing_cols={("erpf_files", "oss_key")}))
    assert tool.check({}) == 1
    out = capsys.readouterr().out
    assert "ALTER TABLE erpf_files ADD COLUMN oss_key" in out and "缺 0 张表、1 列" in out

    monkeypatch.setattr(tool, "_connect", lambda cfg, prefix=None, **kw: _SchemaConn())
    assert tool.check({}) == 0
    assert "都齐了" in capsys.readouterr().out


def test_routing_script_matches_the_five_file_nginx_location_and_stays_lf_without_bom():
    raw = (ROOT / "tools" / "setup_private_routing.sh").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "服务器脚本不许带 BOM"
    assert b"\r" not in raw, "服务器脚本必须 LF"
    text = raw.decode("utf-8")
    assert "(auth|db|oss|company|plant)" in text, "nginx 那段要与真机一致：五份"
    assert "(auth|db|oss)\\.yaml" not in text, "老的三份正则不许再印出来给人贴"
    assert 'REQUIRED_FILES="auth.yaml db.yaml oss.yaml"' in text
    assert 'OPTIONAL_FILES="company.yaml plant.yaml"' in text
    assert "llm.yaml 保持扁平" in text
