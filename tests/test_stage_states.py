"""阶段状态真值表（纯 bll，不起 Qt）。

这套断言就是「阶段条什么时候亮什么」的规格。改判定口径必须先改这里。
重点锁两条不能松的：
- **有 error 就 blocked，且后面的阶段一律退回 pending**（铁律 1：错着的数据不往下走）；
- **定价模块没落地时报价阶段如实说未启用**，不能假装通过（铁律 3）。
"""

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db as db_mod  # noqa: E402
from bll.workflow.stages import (  # noqa: E402
    STAGE_ORDER,
    current_stage,
    stage_states,
    summary_text,
)


def fresh(tmp_path) -> sqlite3.Connection:
    return db_mod.connect(str(tmp_path / "t.db"))


def by_key(states) -> dict:
    return {s.key: s for s in states}


# ------------------------------------------------------------------ 空库

def test_empty_db_starts_at_intake(tmp_path) -> None:
    conn = fresh(tmp_path)
    states = stage_states(conn)
    assert [s.key for s in states] == list(STAGE_ORDER)

    st = by_key(states)
    assert st["intake"].state == "active"
    assert "还没有订单" in st["intake"].detail
    # 后面的全部还没轮到
    assert all(st[k].state == "pending" for k in ("check", "dwg", "quote", "deliver"))
    assert current_stage(states).key == "intake"


def test_summary_is_chinese_and_counts(tmp_path) -> None:
    conn = fresh(tmp_path)
    text = summary_text(stage_states(conn))
    # v0.3 起六个阶段（插入了「格式」）；空库下它 skipped，单独说不充数
    assert "0/6" in text and "接单" in text
    assert "格式" in text and "本单用不上" in text
    assert "None" not in text and "null" not in text


# ------------------------------------------------------------------ 接单

def _add_order(conn, *, contract=True, mlist=True) -> int:
    cur = conn.execute(
        "INSERT INTO orders(contract_no, customer) VALUES('HT001','山东冠鲁')")
    oid = int(cur.lastrowid)
    if contract:
        conn.execute(
            "INSERT INTO contracts(order_id, contract_no) VALUES(?, 'HT001')", (oid,))
    if mlist:
        conn.execute(
            "INSERT INTO material_lists(order_id, project_name) VALUES(?, '歇甲庄村')", (oid,))
    conn.commit()
    return oid


def test_intake_incomplete_says_what_is_missing(tmp_path) -> None:
    conn = fresh(tmp_path)
    _add_order(conn, contract=False, mlist=True)
    st = by_key(stage_states(conn))["intake"]
    assert st.state == "active"
    assert "合同" in st.badge and "合同" in st.detail
    assert "料单" not in st.badge          # 料单有了就别再喊缺料单


def test_intake_done_moves_active_to_check(tmp_path) -> None:
    conn = fresh(tmp_path)
    _add_order(conn)
    states = stage_states(conn)
    st = by_key(states)
    assert st["intake"].state == "done"
    assert st["intake"].badge == "1 单"
    assert st["check"].state == "active"
    assert current_stage(states).key == "check"


# ------------------------------------------------------------------ 核对

def _add_check_run(conn, order_id, *, passed: int, errors: int = 0, warnings: int = 0):
    cur = conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(?,?,?,'[]')", (order_id, passed, "核对结论"))
    rid = int(cur.lastrowid)
    for i in range(errors):
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, message)"
            " VALUES(?,'error','r%d','对不上')" % i, (rid,))
    for i in range(warnings):
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, message)"
            " VALUES(?,'warning','w%d','看一眼')" % i, (rid,))
    conn.commit()
    return rid


def test_errors_block_and_freeze_everything_after(tmp_path) -> None:
    """铁律 1：核对有错就卡住，后面的阶段一律不许显示为进行中。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=0, errors=8, warnings=73)

    states = stage_states(conn)
    st = by_key(states)
    assert st["check"].state == "blocked"
    assert st["check"].badge == "8 个错误"
    assert "8" in st["check"].detail and "73" in st["check"].detail
    assert st["check"].params == {"focus": "errors"}

    for key in ("dwg", "quote", "deliver"):
        assert st[key].state == "pending", key
        assert st[key].next_hint == ""      # 卡住时不给后面的步骤出主意
    # 卡住的那步优先当「当前阶段」
    assert current_stage(states).key == "check"


def test_not_passed_without_errors_is_still_blocked(tmp_path) -> None:
    """规则判了不通过却没 error：如实转述结论，不替它改判。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=0, errors=0, warnings=2)
    st = by_key(stage_states(conn))["check"]
    assert st.state == "blocked"
    assert st.badge == "未通过"
    assert st.detail == "核对结论"


def test_check_passed_with_warnings(tmp_path) -> None:
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1, errors=0, warnings=3)
    st = by_key(stage_states(conn))["check"]
    assert st.state == "done"
    assert st.badge == "3 条提醒"


def test_only_latest_run_counts(tmp_path) -> None:
    """跑过多次核对时只看最近一次——旧的错误早修了。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=0, errors=5)
    _add_check_run(conn, oid, passed=1, errors=0)
    assert by_key(stage_states(conn))["check"].state == "done"


# ------------------------------------------------------------------ 图纸

def _add_material_line(conn, order_id, drawing_no: str) -> None:
    row = conn.execute(
        "SELECT id FROM material_lists WHERE order_id = ?", (order_id,)).fetchone()
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, drawing_no)"
        " VALUES(?,?,?)", (int(row["id"]), "1-1", drawing_no))
    conn.commit()


def test_dwg_counts_linked_over_wanted(tmp_path) -> None:
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    _add_material_line(conn, oid, "BLJG-201")
    _add_material_line(conn, oid, "BLJG-202")

    st = by_key(stage_states(conn))["dwg"]
    assert st.state == "active"
    assert st.badge == "0/2"
    assert "2" in st.detail

    conn.execute(
        "INSERT INTO files(order_id, kind, src_path)"
        " VALUES(?, 'drawing_dwg', 'D:/图纸/BLJG-201.dwg')", (oid,))
    conn.execute(
        "INSERT INTO files(order_id, kind, src_path)"
        " VALUES(?, 'drawing_dwg', 'D:/图纸/BLJG-202.dwg')", (oid,))
    conn.commit()
    st = by_key(stage_states(conn))["dwg"]
    assert st.state == "done"
    assert st.badge == "2/2"


def test_dwg_skipped_when_no_drawing_numbers(tmp_path) -> None:
    """料单有明细但没点名图号 → 本单用不上这步。

    不能标 done（撒谎，铁律 3），也不能标 active（把用户停在一个干不了事的
    阶段上）——所以有了 skipped：推进时跳过，但不计入完成数。
    """
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    _add_material_line(conn, oid, "")

    states = stage_states(conn)
    st = by_key(states)
    assert st["dwg"].state == "skipped"
    assert st["dwg"].done is False          # 跳过 ≠ 做完
    assert "用不上" in st["dwg"].detail
    # 不挡路：后面的阶段照常推进
    assert current_stage(states).key == "quote"
    assert "用不上" in summary_text(states)


def test_dwg_pending_when_no_material_lines(tmp_path) -> None:
    """连料单明细都还没入库 → 是在等上游，不是用不上。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    st = by_key(stage_states(conn))["dwg"]
    assert st.state == "active"             # 轮到它了，但确实还没数据
    assert "还没入库" in st.detail


# ------------------------------------------------------------------ 报价 / 交付

def test_quote_says_module_not_ready_when_table_absent(tmp_path) -> None:
    """铁律 3：定价模块没落地时直说未启用，不许假装通过。

    定价表 2026-08-28 已落地，所以这里显式把表删掉来验这条降级路径——
    老库升级过来的那一刻就是这个状态。
    """
    conn = fresh(tmp_path)
    conn.execute("DROP TABLE IF EXISTS quotes")
    st = by_key(stage_states(conn))["quote"]
    assert st.state == "pending"
    assert "尚未启用" in st.detail
    assert st.badge == ""


def test_quote_pending_until_first_quote(tmp_path) -> None:
    """表在但还没报过价 → 如实说还没出过报价。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    _add_material_line(conn, oid, "")        # 图纸阶段跳过
    st = by_key(stage_states(conn))["quote"]
    assert st.state == "active"
    assert "还没出过报价" in st.detail


def test_deliver_counts_registered_exports(tmp_path) -> None:
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    st = by_key(stage_states(conn))["deliver"]
    assert st.state == "pending"      # 前面还没走完，轮不到它

    conn.execute(
        "INSERT INTO files(order_id, kind, doc_kind, src_path)"
        " VALUES(?, 'export_xlsx', 'export', 'D:/out/提料分单.xlsx')", (oid,))
    conn.commit()
    st = by_key(stage_states(conn))["deliver"]
    assert st.badge == "1 份"


def test_all_done_summary(tmp_path) -> None:
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    _add_material_line(conn, oid, "BLJG-201")
    conn.execute(
        "INSERT INTO files(order_id, kind, src_path)"
        " VALUES(?, 'drawing_dwg', 'D:/图纸/BLJG-201.dwg')", (oid,))
    conn.execute("INSERT INTO quotes(order_id, version) VALUES(?, 1)", (oid,))
    conn.execute(
        "INSERT INTO files(order_id, kind, doc_kind, src_path)"
        " VALUES(?, 'export_xlsx', 'export', 'D:/out/分单.xlsx')", (oid,))
    conn.commit()

    states = stage_states(conn, oid)
    # 「格式」在没有手写件的单子上是 skipped——用不上不等于没做完
    assert all(s.state in ("done", "skipped") for s in states),         [(s.key, s.state, s.detail) for s in states]
    assert "全部走完" in summary_text(states)


def test_order_scoped_view(tmp_path) -> None:
    """限定订单时，别的订单的数据不该影响本单的阶段。"""
    conn = fresh(tmp_path)
    a = _add_order(conn)
    b = _add_order(conn)
    _add_check_run(conn, a, passed=1)
    _add_check_run(conn, b, passed=0, errors=3)

    assert by_key(stage_states(conn, a))["check"].state == "done"
    assert by_key(stage_states(conn, b))["check"].state == "blocked"


def test_details_never_leak_python_repr(tmp_path) -> None:
    """铁律 6：给用户看的全是中文人话，不能漏出 None/异常类名。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=0, errors=2)
    for st in stage_states(conn):
        for text in (st.detail, st.badge, st.next_hint):
            assert "None" not in text
            assert "Error" not in text and "Traceback" not in text
