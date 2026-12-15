# -*- coding: utf-8 -*-
"""回路账（`bll/loop_ledger.py`，2026-12-15 路线第 0 段第 2 条）：一单走到哪一步、各段用时、人碰了几次，只读。

造数照真库的形状：收件箱答案是 {项键: {mode, value, by, at}}、合同来历是 {文件编号字串: {by, edits, at}}、
待录入单一份已制合同一行（`erp-entry` 老那一行 + `erp-entry:<文件编号>`），更改记录里状态自动改写的 note 是「自动」。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import loop_ledger as ll  # noqa: E402
from bll.store import db  # noqa: E402


def _order(conn, created, *, order_no=""):
    return conn.execute("INSERT INTO orders(order_no, customer, created_at) VALUES(?, ?, ?)",
                        (order_no, "某客户", created)).lastrowid


def _file(conn, order_id, created, doc_kind=""):
    return conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, created_at) VALUES(?,?,?,?,?,?)",
                        (order_id, f"h{created}{doc_kind}", "x.pdf", "pdf", doc_kind, created)).lastrowid


def _draft(conn, key, order_id, values):
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (key, order_id, "", json.dumps(values, ensure_ascii=False)))


def _log(conn, order_id, note=""):
    conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id, note) VALUES(?,?,?,?,?)",
                 ("czzhy@某机器", "import_file", "file", order_id, note))


def _build():
    conn = db.connect()
    for t in ("orders", "files", "form_drafts", "change_log", "rule_usage"):
        conn.execute(f"DELETE FROM {t}")
    # A：两份资料、整理转出来存进本单、助手放的已制合同一格没改、程序录完 ERP、收件箱没人答
    a = _order(conn, "2026-12-01 08:00:00")
    _file(conn, a, "2026-12-01 10:00:00")
    _file(conn, a, "2026-12-01 09:00:00")
    _file(conn, a, "2026-12-02 08:50:00", "converted")
    fa = _file(conn, a, "2026-12-02 09:00:00", "contract_final")
    _file(conn, a, "2026-12-02 09:30:00", "export")
    _draft(conn, "final-origin", a, {str(fa): {"by": "assist", "edits": 0, "at": "2026-12-02 09:00"}})
    _draft(conn, f"erp-entry:{fa}", a, {"status": "done", "saved_at": "2026-12-02 12:00", "done_at": "2026-12-03 09:00",
                                        "final_id": fa})
    _log(conn, a)
    _log(conn, a)
    _log(conn, a, note="自动")
    # B：订单号人手填、没走程序录
    b = _order(conn, "2026-12-05 08:00:00", order_no="JX20261205001")
    _file(conn, b, "2026-12-05 09:00:00")
    # C：标了收齐、收件箱人答了两格（一格只记了看到的说法、不算）
    c = _order(conn, "2026-12-06 08:00:00")
    _file(conn, c, "2026-12-06 09:00:00")
    _draft(conn, "order-status", c, {"files": [1], "answers": [], "n": 0, "first_complete_at": "2026-12-08 09:00:00"})
    _draft(conn, "inbox", c, {"tel": {"mode": "fill", "value": "1380000", "by": "x", "at": "2026-12-07 10:00"},
                              "edge": {"mode": "waive", "value": "", "why": "", "by": "x", "at": "2026-12-07 10:01"},
                              "note": "不是格子"})
    # D：只有导出产物，没有客户资料
    d = _order(conn, "2026-12-07 08:00:00")
    _file(conn, d, "2026-12-07 09:00:00", "export")
    # E：两份已制合同：一份人自己放的、一份助手放的改了 3 格；老那一行录到一半
    e = _order(conn, "2026-12-08 08:00:00")
    _file(conn, e, "2026-12-08 09:00:00")
    _file(conn, e, "2026-12-09 09:00:00", "contract_final")
    fe = _file(conn, e, "2026-12-09 10:00:00", "contract_final")
    _draft(conn, "final-origin", e, {str(fe): {"by": "assist", "edits": 3, "at": "2026-12-09 10:00"}})
    _draft(conn, "erp-entry", e, {"status": "filled", "saved_at": "2026-12-09 11:00"})
    _file(conn, e, "2026-12-09 12:00:00", "converted")          # 合同之后才转的：不算合同是整理做的
    # F：早于起点，不算
    f = _order(conn, "2026-10-01 08:00:00")
    _file(conn, f, "2026-10-01 09:00:00")
    # 规则效果账：一次转换带了两条规则记两行；开发机那一次、起点之前那一次都不算
    for at, machine, actor, layout, ref in (
            ("2026-12-01 10:00:00", "PC-A", "甲", "contract_flat", "rule:1"),
            ("2026-12-01 10:00:00", "PC-A", "甲", "contract_flat", "rule:2"),
            ("2026-12-08 10:00:00", "PC-B", "乙", "order", "rule:3"),
            ("2026-12-08 11:00:00", "DEV", "甲", "order", "rule:3"),
            ("2026-10-01 10:00:00", "PC-A", "甲", "order", "rule:3")):
        conn.execute("INSERT INTO rule_usage(at, machine, actor, feature, layout, ref, fp, checked, violated, fixed)"
                     " VALUES(?,?,?,?,?,?,?,?,?,?)", (at, machine, actor, "format", layout, ref, "", 1, 0, 0))
    conn.commit()
    return conn, {"a": a, "b": b, "c": c, "d": d, "e": e, "f": f}


def test_each_order_lands_on_its_furthest_step_and_counts():
    conn, ids = _build()
    try:
        conn.execute("PRAGMA query_only = ON")      # 只读：写一句就会抛
        loops = {x.order_id: x for x in ll.collect(conn, "2026-11-01")}
    finally:
        conn.close()
    assert ids["f"] not in loops
    a, b, c, d, e = (loops[ids[k]] for k in "abcde")
    assert (a.stage, a.files, a.finals, a.assist_untouched, a.log_rows) == (ll.STAGE_PUSHED, 2, 1, 1, 2)
    assert a.first_file.hour == 9 and a.erp_done.day == 3 and a.untouched_to_contract
    assert b.stage == ll.STAGE_MANUAL_NO and b.manual_no
    assert c.stage == ll.STAGE_COMPLETE and c.answers == 2 and c.complete.day == 8
    assert d.stage == ll.STAGE_EMPTY and d.files == 0
    assert e.stage == ll.STAGE_PUSHING and (e.finals, e.assist_edited, e.assist_edits, e.assist_untouched) == (2, 1, 3, 0)
    assert not e.untouched_to_contract and not e.manual_no
    assert a.converted == 1 and a.final_by_format and e.converted == 1 and not e.final_by_format


def test_format_runs_fold_rule_rows_into_conversions():
    conn, _ids = _build()
    try:
        conn.execute("PRAGMA query_only = ON")
        runs = ll.format_runs(conn, "2026-11-01", skip_machines=["DEV"])
    finally:
        conn.close()
    assert (runs.total, runs.machines) == (2, 2)
    assert runs.by_week == [("2026-11-30", 1), ("2026-12-07", 1)]
    assert dict(runs.by_layout) == {"加工承揽合同（不附明细）": 1, "订单": 1}
    assert dict(runs.by_actor) == {"甲": 1, "乙": 1}


def test_summary_counts_steps_contracts_and_spans():
    conn, _ids = _build()
    try:
        s = ll.summarize(ll.collect(conn, "2026-11-01"), "2026-11-01")
    finally:
        conn.close()
    assert s.orders == 5 and s.with_files == 4 and s.with_final == 2 and s.finals == 3
    assert s.by_stage[ll.STAGE_PUSHED] == 1 and s.by_stage[ll.STAGE_EMPTY] == 1
    assert (s.assist_untouched, s.assist_edited, s.assist_edits, s.untouched_to_contract) == (1, 1, 3, 1)
    spans = {name: (n, mid) for name, n, mid, _p75 in s.spans}
    assert spans["首份资料到首份已制合同"] == (2, 1.0)
    assert spans["首份已制合同到程序录完 ERP"] == (1, 1.0)
    assert spans["首份资料到程序录完 ERP"] == (1, 2.0)
    assert spans["首份资料到标收齐"] == (1, 2.0)
    assert (s.with_converted, s.final_by_format) == (2, 1)
    text = "\n".join(ll.report_lines(s))
    assert "共 5 单" in text and "人自己放的：1" in text and "合同是用整理做的（同一单有整理产物、不晚于合同）：1 / 2" in text


def test_detours_count_only_facts_against_their_own_base():
    from datetime import datetime as dt

    elsewhere = ll.OrderLoop(order_id=1, files=2, finals=1, first_final=dt(2026, 12, 2), order_no="JX1")
    by_format = ll.OrderLoop(order_id=2, files=1, finals=1, first_final=dt(2026, 12, 2), converted=1,
                             first_converted=dt(2026, 12, 1), erp_state="pending")
    by_assist = ll.OrderLoop(order_id=3, files=1, finals=1, first_final=dt(2026, 12, 2), assist_edited=1, assist_edits=2,
                             erp_state="done", order_no="JX3")
    asked = ll.OrderLoop(order_id=4, files=3, answers=ll.MANY_ANSWERS)
    no_final_with_no = ll.OrderLoop(order_id=5, files=1, order_no="JX5")       # 建文件夹就带着号：没合同，不算绕路
    loops = [elsewhere, by_format, by_assist, asked, no_final_with_no]
    names = [name for name, _hit, _base in ll.DETOURS]
    assert elsewhere.detours == names[:2]
    assert by_format.detours == [names[2]] and by_assist.detours == [] and asked.detours == [names[3]]
    assert no_final_with_no.detours == []
    s = ll.summarize(loops, "2026-12-01")
    assert [(n, base) for _name, n, base in s.detours] == [(1, 3), (1, 3), (1, 2), (1, 5)]
    rows = ll.table_rows(loops)
    assert rows[0][-1] == "绕路" and rows[1][-1] == "；".join(names[:2])
    assert f"{names[0]}：1 / 3" in "\n".join(ll.report_lines(s))


def test_missing_ends_say_not_provided_and_table_has_no_customer():
    s = ll.summarize([ll.OrderLoop(order_id=1)], "2026-12-01")
    text = "\n".join(ll.report_lines(s))
    assert "未提供 / 未提供（0 单）" in text
    rows = ll.table_rows([ll.OrderLoop(order_id=7, order_no="JX1")])
    assert "客户" not in "".join(rows[0]) and rows[1][0] == "7" and rows[1][1] == "JX1"
