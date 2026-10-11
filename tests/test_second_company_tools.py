# -*- coding: utf-8 -*-
"""接第二家公司（明之言测试版，2026-10-10）：一个只有 erpf_* 表、没有综合管理系统（若依）的库，三样工具要跟得上。

1. `db_migrate_to_mysql.print_grants(..., ruoyi=False)` / 命令行 `--no-ruoyi`：若依那十一张 GRANT 一条不印——
   MySQL 的表级 GRANT 要求表存在，对着新库照常规输出执行，第一条若依 GRANT 就 1146、后面整段中断。
   **缺省行为逐字不变**（锦绣前程那条路照旧印若依的）。
2. `db_smoke --no-ruoyi`：若依那几张不试读、不算问题；不带这个开关时读不了照旧算问题（别把两种库混成一种判法）。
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


def test_grants_without_ruoyi_skip_every_crm_table(capsys):
    out = _grants(capsys, ruoyi=False)
    assert "CREATE USER 'erpf_app'@'%' IDENTIFIED BY '<口令>' REQUIRE SSL;" in out
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON mzy_erpf.erpf_orders TO 'erpf_app'@'%';" in out
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON mzy_erpf.erpf_knowledge_pages TO" in out, "可选表也要授"
    assert not _CRM.search(out), _CRM.search(out).group(0)
    assert "没有综合管理系统" in out and out.rstrip().endswith("FLUSH PRIVILEGES;")


def test_grants_default_still_cover_the_crm_tables(capsys):
    from tools.db_migrate_to_mysql import RUOYI_FINANCE_TABLES, RUOYI_READ_TABLES

    out = _grants(capsys)
    for name in (*RUOYI_READ_TABLES, *RUOYI_FINANCE_TABLES):
        assert f"GRANT SELECT ON mzy_erpf.{name} TO 'erpf_app'@'%';" in out, name


def test_cli_no_ruoyi_flag_reaches_print_grants(capsys):
    from tools import db_migrate_to_mysql as tool

    assert tool.main(["--print-grants", "--no-ruoyi", "--db", "mzy_erpf", "--user", "erpf_app"]) == 0
    out = capsys.readouterr().out
    assert "ON mzy_erpf.erpf_orders TO 'erpf_app'@'%'" in out
    assert not _CRM.search(out)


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


def test_db_smoke_no_ruoyi_skips_the_crm_tables_and_passes(monkeypatch, capsys):
    db_smoke = _patched_smoke(monkeypatch)
    assert db_smoke.main(["--no-ruoyi"]) == 0
    out = capsys.readouterr().out
    assert "不试读" in out and "全部通过" in out
    assert "读不了" not in out


def test_db_smoke_without_the_flag_still_counts_missing_crm_tables_as_problems(monkeypatch, capsys):
    db_smoke = _patched_smoke(monkeypatch)
    assert db_smoke.main([]) == 1
    out = capsys.readouterr().out
    assert "读不了" in out and "全部通过" not in out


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
