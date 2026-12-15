"""一个文件夹几个 JX 号（2026-12-12 用户：「一个订单文件夹可以对应几个 ERP 的订单号」「哪一个都能删，哪一个当订单号由人挑（第一个）」）。
bll 那一半：`order_ops.numbers_problem` / `set_order_numbers` / `order_numbers`、`set_order_no` 与 `fill_order_no` 不让一个号在两处、
清掉订单号时第一个另记的号改作订单号、导入任务单认另记的号、订单概况按另记的号认当前单。临时 SQLite，零联网。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import changelog, db, order_ops  # noqa: E402
from tests.every_row import every_row

A, B, C, D, E = (f"JX26120100{i}" for i in range(1, 6))


class _Sheet:
    def __init__(self, task_no: str) -> None:
        self.task_no = task_no


def _conn():
    return db.connect(":memory:")


def _logs(conn, oid) -> list:
    return [(r["old_value"], r["new_value"], r["note"]) for r in conn.execute(
        "SELECT old_value, new_value, note FROM change_log WHERE order_id = ? AND action = 'set_order_no' ORDER BY id",
        (oid,))]


def test_numbers_problem_checks_shape_and_repeats_without_touching_the_database():
    assert order_ops.numbers_problem([]) == "" and order_ops.numbers_problem(None) == ""
    assert order_ops.numbers_problem([A, " ", "", B]) == ""                     # 编辑窗里多出来的空行不算
    assert order_ops.numbers_problem([A, A.lower()]) == f"「{A}」写了两遍。"
    assert order_ops.numbers_problem([A, "ABC"]).startswith("「ABC」不是订单号的形态")
    assert order_ops.numbers_problem(A) == ""                                    # 一个字串当一个号


def test_numbers_of_and_order_numbers_list_the_primary_first():
    assert order_ops.numbers_of({"order_no": A, "order_nos_extra": [B, A, ""]}) == [A, B]
    assert order_ops.numbers_of(None) == [] and order_ops.numbers_of({"order_no": ""}) == []
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    assert order_ops.order_numbers(conn, oid) == [A, B]
    assert order_ops.order_numbers(conn, None) == []


def test_set_order_numbers_adds_reorders_removes_and_clears():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", project_name="一号楼", order_no=A)
    said = order_ops.set_order_numbers(conn, oid, [A, B])
    assert said == f"订单号还是「{A}」，另记「{B}」，名下的资料一条都没动。"
    assert order_ops.order_numbers(conn, oid) == [A, B]
    assert int(order_ops.find_order(conn, B)["id"]) == oid
    assert _logs(conn, oid)[-1] == ("", B, "这个文件夹另记的号")
    assert order_ops.set_order_numbers(conn, oid, [A, B]) == f"订单号还是「{A}」，另记「{B}」，没有改动。"
    # 换哪一个当订单号：号都还在，只记订单号那一格换了
    before = len(_logs(conn, oid))
    said = order_ops.set_order_numbers(conn, oid, [B, A])
    assert said == f"订单号已从「{A}」改成「{B}」，另记「{A}」，名下的资料一条都没动。"
    assert order_ops.order_no_of(conn, oid) == B and order_ops.extra_order_nos(conn, oid) == [A]
    assert _logs(conn, oid)[before:] == [(A, B, "原来的订单号另记在这个文件夹上")]
    assert changelog.list_changes(conn, order_id=oid)[0]["action_zh"] == "改订单号"
    # 删掉一个另记的
    said = order_ops.set_order_numbers(conn, oid, [B])
    assert said == f"订单号还是「{B}」，另记的号已清掉，名下的资料一条都没动。"
    assert order_ops.order_numbers(conn, oid) == [B]
    assert _logs(conn, oid)[-1] == (A, "", "拿掉这个文件夹另记的号")
    assert order_ops.find_order(conn, A) is None
    # 都清掉
    order_ops.set_order_numbers(conn, oid, [B, C, D])
    said = order_ops.set_order_numbers(conn, oid, [])
    assert said == f"订单号「{B}、{C}、{D}」已清掉，这一单现在没有订单号，名下的资料一条都没动。"
    assert order_ops.order_numbers(conn, oid) == []


def test_one_number_without_extras_goes_through_set_order_no_unchanged():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    assert order_ops.set_order_numbers(conn, oid, [A]) == f"订单号已填上「{A}」，名下的资料一条都没动。"
    assert order_ops.set_order_numbers(conn, oid, [B]) == f"订单号已从「{A}」改成「{B}」，名下的资料一条都没动。"
    assert order_ops.set_order_numbers(conn, oid, [" ", ""]) == \
        f"订单号「{B}」已清掉，这一单现在没有订单号，名下的资料一条都没动。"
    with pytest.raises(ValueError, match="没有 id 为 999"):
        order_ops.set_order_numbers(conn, 999, [A, B])


@every_row("taken_as", ["primary", "extra", "legacy"])
def test_a_number_on_another_folder_changes_nothing(taken_as):
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", project_name="一号楼", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    other, _ = order_ops.create_order(conn, customer="乙", project_name="二号楼", order_no=D if taken_as != "legacy" else "")
    if taken_as == "primary":
        order_ops.set_order_no(conn, other, E)
    elif taken_as == "extra":
        order_ops.add_order_no(conn, other, E)
    else:
        conn.execute("UPDATE orders SET contract_no = ? WHERE id = ?", (E, other))   # 过渡期老客户端写在老列里
        conn.commit()
    with pytest.raises(ValueError, match=f"订单号「{E}」已经在另一单上了（「乙 · 二号楼」那一单）"):
        order_ops.set_order_numbers(conn, oid, [C, B, E])
    assert order_ops.order_numbers(conn, oid) == [A, B]
    assert int(order_ops.find_order(conn, E)["id"]) == other


def test_a_set_based_on_numbers_that_changed_since_is_refused():
    """复核（2026-12-12）：编辑那一窗开着时 ERP 录入另记了一个号——整组换不许把它悄悄拿掉（`expected`），一个字不改。"""
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    seen = order_ops.order_numbers(conn, oid)
    order_ops.add_order_no(conn, oid, B)
    with pytest.raises(ValueError) as err:
        order_ops.set_order_numbers(conn, oid, [C], expected=seen)
    assert str(err.value) == f"这一单的订单号刚被改过，现在是「{A}、{B}」，没有改。"
    assert order_ops.order_numbers(conn, oid) == [A, B]
    assert order_ops.set_order_numbers(conn, oid, [A, B, C], expected=[A, B.lower()]).startswith(f"订单号还是「{A}」")
    assert order_ops.order_numbers(conn, oid) == [A, B, C]
    other, _ = order_ops.create_order(conn, customer="乙")
    with pytest.raises(ValueError, match="现在没有订单号"):
        order_ops.set_order_numbers(conn, other, [D], expected=[E])


def test_the_old_contract_no_cell_follows_the_new_primary():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    assert conn.execute("SELECT contract_no FROM orders WHERE id = ?", (oid,)).fetchone()[0] == A
    order_ops.set_order_numbers(conn, oid, [B, A])
    assert conn.execute("SELECT contract_no FROM orders WHERE id = ?", (oid,)).fetchone()[0] == B


def test_set_order_no_never_leaves_a_number_in_two_places_and_promotes_on_clear():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    order_ops.add_order_no(conn, oid, C)
    order_ops.set_order_no(conn, oid, B)                     # 另记的 B 改作订单号：另记的那一行跟着拿掉
    assert order_ops.order_numbers(conn, oid) == [B, C]
    said = order_ops.set_order_no(conn, oid, "")            # 清掉订单号：另记的第一个（C）改作订单号
    assert said == f"订单号「{B}」已清掉，「{C}」现在是这一单的订单号，名下的资料一条都没动。"
    assert order_ops.order_numbers(conn, oid) == [C]
    assert _logs(conn, oid)[-1] == (B, C, "清掉订单号，原先另记的号改作订单号")
    assert order_ops.set_order_no(conn, oid, "").endswith("这一单现在没有订单号，名下的资料一条都没动。")


def test_fill_order_no_drops_the_same_extra_row():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    conn.execute("UPDATE orders SET order_no = '' WHERE id = ?", (oid,))   # 老版本清掉了订单号，另记的号还在
    conn.commit()
    assert order_ops.fill_order_no(conn, oid, B) == B
    conn.commit()
    assert order_ops.order_numbers(conn, oid) == [B]


def test_task_sheets_carrying_an_extra_number_are_not_said_to_differ():
    from bll.sources import importer

    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    assert importer._fill_order_no_from_sheets(conn, oid, [_Sheet(f"{B}.1"), _Sheet(f"{A}.2")]) == ""  # noqa: SLF001
    said = importer._fill_order_no_from_sheets(conn, oid, [_Sheet(f"{C}.1")])  # noqa: SLF001
    assert said == f"任务单上的订单号是 {C}，与这一单的 {A}、{B} 不一样。"


def test_the_overview_finds_the_current_folder_by_an_extra_number():
    from bll.store.customer_overview import build_overview
    from bll.store.order_filter import resolve_filters

    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.add_order_no(conn, oid, B)
    order_ops.create_order(conn, customer="乙", order_no=C)
    overview = build_overview(conn, filters=resolve_filters(conn, order_no=B))
    assert overview["order"] is not None and int(overview["order"]["id"]) == oid
