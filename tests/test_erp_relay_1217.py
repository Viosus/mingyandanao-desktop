"""ERP 中转库（2026-12-17，`bll/erp_relay.py` + `bll/ai/relay_tools.py`）：配置判定、只读三道、说人话的错、两道闸、三个工具。

零联网：`bll.erp_relay._connect` 换成假连接，记下发出的每一句。
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from bll import erp_relay
from bll.ai import company_data, relay_tools, tool_names
from bll.ai.tools import TOOL_GROUPS, TOOLS

GOOD = {"engine": "postgresql", "host": "pgm-abc123.pg.rds.aliyuncs.com", "port": 5432, "database": "relay",
        "user": "reader", "password": "pw", "ssl": False}


class FakeConn:
    def __init__(self, sink, rows=None, columns=("a", "b"), fail=None):
        self.sink = sink
        self.rows = rows if rows is not None else []
        self.columns = [{"name": c} for c in columns]
        self.fail = fail
        self.closed = False

    def run(self, sql, **params):
        self.sink.append(sql)
        if self.fail is not None and sql.lstrip().startswith("SELECT"):
            raise self.fail
        return list(self.rows) if sql.lstrip().startswith("SELECT") else None

    def close(self):
        self.closed = True


@pytest.fixture
def relay(monkeypatch):
    """配好中转库、换上假连接；交回 (发出的语句, 连接们, 连接参数们)。"""
    sent: list = []
    conns: list = []
    cfgs: list = []
    state = {"rows": [], "columns": ("a", "b"), "fail": None}

    def fake_connect(cfg, timeout_s):
        cfgs.append((cfg, timeout_s))
        conn = FakeConn(sent, state["rows"], state["columns"], state["fail"])
        conns.append(conn)
        return conn

    monkeypatch.setattr("bll.erp_relay._connect", fake_connect)
    monkeypatch.setattr("bll.config.load_db_config", lambda: {"engine": "mysql", "relay": dict(GOOD)})
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr("bll.auth.limits.restricted", lambda *a, **k: False)
    monkeypatch.setattr(company_data, "_CACHE", {})
    return SimpleNamespace(sent=sent, conns=conns, cfgs=cfgs, state=state)


def _ctx():
    return SimpleNamespace(outputs=[], should_stop=None)


# ================================================================ 配置判定

@pytest.mark.parametrize("section", [
    None, "不是字典", {**GOOD, "engine": "mysql"}, {**GOOD, "host": ""}, {**GOOD, "host": "TODO(plant)"},
    {**GOOD, "database": "TODO(plant)"}, {**GOOD, "user": ""}, {**GOOD, "password": "TODO(plant)"},
    {**GOOD, "host": "relay.example.com"}, {**GOOD, "user": "postgres"}, {**GOOD, "user": "root"},
], ids=["缺段", "不是字典", "engine不对", "host空", "host占位", "库名占位", "账号空", "口令占位", "主机不在白名单",
        "postgres账号", "root账号"])
def test_not_configured(monkeypatch, section):
    cfg = {"engine": "mysql"}
    if section is not None:
        cfg["relay"] = section
    monkeypatch.setattr("bll.config.load_db_config", lambda: cfg)
    assert erp_relay.configured() is False
    with pytest.raises(erp_relay.RelayError) as err:
        erp_relay.run_select("select 1")
    assert err.value.code == "config"


def test_configured_and_defaults(monkeypatch):
    minimal = {k: GOOD[k] for k in ("engine", "host", "database", "user", "password")}
    monkeypatch.setattr("bll.config.load_db_config", lambda: {"engine": "mysql", "relay": minimal})
    assert erp_relay.configured() is True
    cfg = erp_relay._settings()
    assert (cfg["port"], cfg["ssl"], cfg["connect_timeout_s"], cfg["statement_timeout_s"],
            cfg["export_timeout_s"]) == (5432, True, 10, 30, 120)


# ================================================================ run_select

def test_run_select_wraps_and_stays_read_only(relay):
    relay.state["rows"] = [[1, "x"], [2, "y"], [3, "z"]]
    names, rows, cut = erp_relay.run_select('  SELECT "a", "b" FROM "t" ;; ', 2)
    assert names == ["a", "b"] and rows == [[1, "x"], [2, "y"]] and cut is True
    assert relay.sent[0] == "SET statement_timeout = 30000"
    assert relay.sent[1] == "START TRANSACTION READ ONLY"
    assert relay.sent[2] == 'SELECT * FROM (\nSELECT "a", "b" FROM "t"\n) AS _q LIMIT 3'
    assert relay.sent[-1] == "ROLLBACK" and relay.conns[0].closed
    assert relay.cfgs[0][1] == 30 + 15


def test_run_select_not_truncated_and_empty_sql(relay):
    relay.state["rows"] = [[1, "x"]]
    assert erp_relay.run_select("select 1", 5)[2] is False
    with pytest.raises(erp_relay.RelayError):
        erp_relay.run_select("  ; ")
    assert len(relay.conns) == 1


def test_trailing_line_comment_cannot_eat_the_closing_paren(relay):
    erp_relay.run_select("select 1 -- 注释", 5)
    assert relay.sent[2].endswith("\n) AS _q LIMIT 6") and "-- 注释\n)" in relay.sent[2]


def test_sql_error_carries_pg_words(relay):
    relay.state["fail"] = Exception({"S": "ERROR", "C": "42P01", "M": 'relation "t" does not exist'})
    with pytest.raises(erp_relay.RelayError) as err:
        erp_relay.run_select("select * from t")
    assert err.value.code == "sql" and 'relation "t" does not exist' in err.value.said
    assert relay.sent[-1] == "ROLLBACK" and relay.conns[0].closed


def test_timeout_says_seconds(relay):
    relay.state["fail"] = Exception({"S": "ERROR", "C": "57014", "M": "canceling statement due to statement timeout"})
    with pytest.raises(erp_relay.RelayError) as err:
        erp_relay.run_select("select 1", timeout_s=7)
    assert err.value.code == "timeout" and err.value.said == "查询超过 7 秒被停了"
    assert relay.sent[0] == "SET statement_timeout = 7000"


def test_cannot_connect_says_so(relay, monkeypatch):
    def down(cfg, timeout_s):
        raise OSError("connection refused: secret-host")

    monkeypatch.setattr("bll.erp_relay._connect", down)
    with pytest.raises(erp_relay.RelayError) as err:
        erp_relay.run_select("select 1")
    assert err.value.code == "connect" and err.value.said == "连不上 ERP 中转库"


def test_tables_and_columns_use_the_same_read_only_path(relay):
    relay.state["rows"] = [["public", "orders", "r", 10, 8192, 3, "订单"]]
    got = erp_relay.tables()
    assert got == [{"schema": "public", "name": "orders", "kind": "表", "rows_est": 10, "size_bytes": 8192,
                    "columns": 3, "comment": "订单"}]
    assert "START TRANSACTION READ ONLY" in relay.sent and relay.sent[-1] == "ROLLBACK"
    relay.state["rows"] = [["public", "Orders", "单号", "text", None], ["public", "Other", "x", "int4", ""]]
    cols = erp_relay.columns(["orders"])
    assert [(c["table"], c["name"]) for c in cols] == [("Orders", "单号")]


# ================================================================ 两道闸

@pytest.mark.parametrize("tool,args", [("relay_tables", {}), ("relay_query", {"sql": "select 1"}),
                                       ("relay_export", {"sql": "select 1"})])
def test_gates_stop_before_any_request(relay, monkeypatch, tool, args):
    fn = getattr(relay_tools, tool)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    assert fn(None, args, _ctx()) == "没有看价权限，读不了 ERP 中转库。"
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr("bll.auth.limits.restricted", lambda *a, **k: True)
    assert fn(None, args, _ctx()) == "这个账号只看得见一部分订单，读不了 ERP 中转库。"
    monkeypatch.setattr("bll.auth.limits.restricted", lambda *a, **k: False)
    monkeypatch.setattr("bll.config.load_db_config", lambda: {"engine": "mysql"})
    assert fn(None, args, _ctx()) == "这家厂没有配 ERP 中转库。"
    assert relay.conns == []


# ================================================================ relay_query

def test_query_json_shape_and_cell_text(relay):
    relay.state["columns"] = ("n", "d", "t", "b", "x", "none")
    relay.state["rows"] = [[Decimal("12.50"), dt.date(2026, 11, 3), dt.datetime(2026, 11, 3, 8, 5, 9), b"\x00\x01",
                            "字" * 400, None]]
    out = json.loads(relay_tools.relay_query(None, {"sql": "select 1", "max_rows": 5000}, _ctx()))
    assert out["columns"] == ["n", "d", "t", "b", "x", "none"] and out["row_count"] == 1 and out["truncated"] is False
    n, d, t, b, x, none = out["rows"][0]
    assert (n, d, t, b, none) == ("12.5", "2026-11-03", "2026-11-03 08:05:09", "二进制 2 字节", "")
    assert x.startswith("字" * 300) and len(x) < 400
    assert relay.sent[2].endswith("LIMIT 1001")          # 上限 1000，多取一行


def test_query_default_rows_and_missing_sql(relay):
    assert relay_tools.relay_query(None, {}, _ctx()) == "没给查询语句，没有查。"
    relay_tools.relay_query(None, {"sql": "select 1"}, _ctx())
    assert relay.sent[2].endswith("LIMIT 201")


def test_query_total_length_is_cut(relay):
    relay.state["columns"] = ("a",)
    relay.state["rows"] = [["x" * 290] for _ in range(400)]
    out = json.loads(relay_tools.relay_query(None, {"sql": "select 1", "max_rows": 1000}, _ctx()))
    assert out["truncated"] is True and 0 < out["row_count"] < 400
    assert len(json.dumps(out, ensure_ascii=False)) < 62000


def test_query_error_is_said(relay):
    relay.state["fail"] = Exception({"C": "42703", "M": "column \"zz\" does not exist"})
    said = relay_tools.relay_query(None, {"sql": "select zz"}, _ctx())
    assert said.startswith("ERP 中转库没读成：") and "zz" in said


# ================================================================ relay_tables

def test_tables_tool(relay):
    relay.state["rows"] = [["public", "orders", "r", -1, 1 << 21, 3, None]]
    out = json.loads(relay_tools.relay_tables(None, {}, _ctx()))
    assert out["表数"] == 1 and out["表"][0]["估计行数"] == "未统计" and out["表"][0]["大小"] == "2.0 MB"
    relay.state["rows"] = [["public", "orders", "单号", "text", "编号"]]
    out = json.loads(relay_tools.relay_tables(None, {"tables": ["Orders", "nope"]}, _ctx()))
    assert out["表"][0]["列"] == [{"列名": "单号", "类型": "text", "注释": "编号"}] and out["没找到的表"] == ["nope"]


# ================================================================ relay_export

def test_export_writes_a_real_xlsx(relay, monkeypatch, tmp_path):
    from openpyxl import load_workbook

    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path)
    relay.state["columns"] = ("单号", "面积", "日期", "公式样")
    relay.state["rows"] = [["JX1", Decimal("2.5"), dt.date(2026, 11, 3), "=1+1"], ["JX2", 3, None, "x"]]
    ctx = _ctx()
    said = relay_tools.relay_export(None, {"sql": "select 1", "title": "11月/订单"}, ctx)
    assert said.startswith("2 行出成了「") and "11月订单" in said
    assert len(ctx.outputs) == 1 and ctx.outputs[0]["note"] == "中转库导出" and ctx.outputs[0]["file_id"] is None
    ws = load_workbook(ctx.outputs[0]["path"])["查询结果"]
    assert [c.value for c in ws[1]] == ["单号", "面积", "日期", "公式样"]
    assert ws["B2"].value == 2.5 and ws["C2"].value == dt.datetime(2026, 11, 3) and ws["D2"].value == "=1+1"
    assert ws["D2"].data_type == "s" and ws["B3"].value == 3 and ws["C3"].value is None
    assert ws.freeze_panes == "A2"
    assert relay.cfgs[0][1] == 120 + 15 and relay.sent[0] == "SET statement_timeout = 120000"
    assert relay.sent[2].endswith("LIMIT 100001")


def test_export_with_no_rows_makes_no_file(relay, monkeypatch, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr("bll.exports.export_root", lambda: out)
    ctx = _ctx()
    assert relay_tools.relay_export(None, {"sql": "select 1"}, ctx) == "查询没有查到一行，没有出表。"
    assert ctx.outputs == [] and list(out.iterdir()) == []


def test_brief_of_export():
    brief = TOOLS["relay_export"].brief(None, {"sql": "select " + "x" * 300, "title": "订单"}, None)
    assert brief.said == "把中转库里查到的出成一张表。" and brief.unit == "份"
    assert brief.rows[0].name == "查询语句" and len(brief.rows[0].value) == 200 and brief.rows[0].full
    assert brief.rows[1].value == "订单"


# ================================================================ 登记

def test_registration(relay):
    names = TOOL_GROUPS["relay"][2]
    assert names == ("relay_tables", "relay_query", "relay_export")
    for name in names:
        spec = TOOLS[name]
        assert spec.needs_data == "relay" and spec.needs_db is False and tool_names.tool_name_zh(name) != name
        assert "path" not in (spec.parameters.get("properties") or {})
    assert [n for n in names if not TOOLS[n].readonly] == ["relay_export"]
    assert TOOLS["relay_export"].asks is False and TOOLS["relay_export"].brief is not None
    from bll.auth.features import GROUP_FEATURES

    assert GROUP_FEATURES["relay"] == "erp"


def test_offered_follows_configured(relay, monkeypatch):
    company_data.refresh(None)
    assert company_data.offered("relay")
    monkeypatch.setattr(company_data, "_CACHE", {})
    monkeypatch.setattr("bll.config.load_db_config", lambda: {"engine": "mysql"})
    company_data.refresh(None)
    assert not company_data.offered("relay")
    assert company_data.why_not("relay") == "这家厂没有配 ERP 中转库"
