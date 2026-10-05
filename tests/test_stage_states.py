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
    assert all(st[k].state == "pending" for k in ("check", "quote", "deliver"))
    assert current_stage(states).key == "intake"


def test_empty_db_has_five_stages_and_format_is_skipped_not_done(tmp_path) -> None:
    """v0.3 起插入了「格式」、2026-09-05 裁掉「图纸」→ 五个阶段；空库下格式是 skipped（本单用不上），
    **不算完成**——用不上的那步不混进完成数里充数。

    原先这条锁的是那句总览（`summary_text`：「0/5 步已完成 · …本单用不上」），那句话只给阶段底栏用，
    底栏 2026-09-28 删了之后没人上屏，2026-10-04 删；同一条规矩改在状态本身上钉。"""
    from bll.workflow import stages

    conn = fresh(tmp_path)
    states = stage_states(conn)
    assert [s.title for s in states] == ["接单", "格式", "核对", "报价", "交付"]
    st = by_key(states)
    assert st["format"].state == "skipped" and not st["format"].done
    assert not any(s.done for s in states), "空库一步都没做完"
    for s in states:
        assert "None" not in s.detail and "null" not in s.detail
    assert not hasattr(stages, "summary_text"), "那句总览没人上屏，删了就别再长回来（铁律 12）"


# ------------------------------------------------------------------ 接单

def _add_order(conn, *, contract=True, mlist=True, no: str = "HT001") -> int:
    # 合同号库层唯一（2026-09-11 起，一号一单）：同一个用例里要两张单就得给两个号
    cur = conn.execute(
        "INSERT INTO orders(contract_no, customer) VALUES(?,'山东冠鲁')", (no,))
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

    for key in ("quote", "deliver"):
        assert st[key].state == "pending", key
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


# ------------------------------------------------------------------ 图纸阶段已裁（2026-09-05）

def _add_material_line(conn, order_id, drawing_no: str) -> None:
    row = conn.execute(
        "SELECT id FROM material_lists WHERE order_id = ?", (order_id,)).fetchone()
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, drawing_no)"
        " VALUES(?,?,?)", (int(row["id"]), "1-1", drawing_no))
    conn.commit()


def test_no_drawing_stage_after_check(tmp_path) -> None:
    """核对通过后直接轮到报价——「图纸」阶段 2026-09-05 裁掉，中间不再有一步。"""
    conn = fresh(tmp_path)
    oid = _add_order(conn)
    _add_check_run(conn, oid, passed=1)
    states = stage_states(conn)
    assert "dwg" not in by_key(states)
    assert current_stage(states).key == "quote"
    assert "图纸" not in [s.title for s in states]
    # 原先那句总览还带着当前这一步的说明；说明照样在对话侧栏上屏（「当前：标题——说明」）
    assert "图纸" not in current_stage(states).detail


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


def test_all_done_rests_on_the_last_stage(tmp_path) -> None:
    """五步都走完（或用不上）：当前那一步停在交付，不往回指。"""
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
    assert current_stage(states).key == "deliver"


def test_order_scoped_view(tmp_path) -> None:
    """限定订单时，别的订单的数据不该影响本单的阶段。"""
    conn = fresh(tmp_path)
    a = _add_order(conn, no="HT001")
    b = _add_order(conn, no="HT002")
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
        for text in (st.detail, st.badge):
            assert "None" not in text
            assert "Error" not in text and "Traceback" not in text
