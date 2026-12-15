# -*- coding: utf-8 -*-
"""当场记下的绕路（`bll/loop_detours.py`，2026-12-15 用户「用户绕路的那一刻目前你就记录就行了」）：
人把不是程序出的文件放成已制合同、人手给一单添订单号那一刻记一笔，程序自己做的不记；记不上不拦业务；回路账照它数。
临时 SQLite，零联网。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import loop_detours, loop_ledger  # noqa: E402
from bll.store import db, order_ops, stores  # noqa: E402

A, B = "JX261215001", "JX261215002"


def _conn():
    return db.connect(":memory:")


def _file(conn, order_id, doc_kind="", tag=""):
    fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                       (order_id, f"h{order_id}{doc_kind}{tag}", "x.xlsx", "xlsx", doc_kind)).lastrowid
    conn.commit()
    return fid


def _events(conn, order_id) -> list[dict]:
    return [e for e in loop_detours.events_since(conn, "2000-01-01") if e["order_id"] == order_id]


def test_final_from_outside_is_noted_with_what_the_order_had_then():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    _file(conn, oid, "converted", "a")                       # 本单已有一份整理产物
    outside = _file(conn, oid, "contract", "b")              # 人从电脑上放进来的
    assert stores.set_doc_kind(conn, outside, "contract_final").startswith("单据类型已从")
    got = _events(conn, oid)
    assert [(e["what"], e["from"], e["converted"]) for e in got] == [(loop_detours.FINAL_OUTSIDE, "contract", 1)]
    assert got[0]["at"] and "@" in got[0]["by"]


def test_finals_the_program_made_are_not_noted():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    made = _file(conn, oid, "converted", "a")               # 整理产物 / 订单助手的合同预览
    exported = _file(conn, oid, "export", "b")              # 导出的单据
    stores.set_doc_kind(conn, made, "contract_final")
    stores.set_doc_kind(conn, exported, "contract_final")
    loose = _file(conn, None, "contract", "c")              # 没挂单的
    stores.set_doc_kind(conn, loose, "contract_final")
    other = _file(conn, oid, "contract", "d")
    stores.set_doc_kind(conn, other, "drawing")             # 改成别的类型
    assert loop_detours.events_since(conn, "2000-01-01") == []


def test_first_number_by_hand_is_noted_with_finals_and_the_erp_draft():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    _file(conn, oid, "contract_final", "a")
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 ("erp-entry:1", oid, "", '{"status": "filled"}'))
    conn.commit()
    order_ops.set_order_no(conn, oid, A)
    order_ops.set_order_no(conn, oid, B)                     # 改号：不算
    order_ops.set_order_no(conn, oid, "")                    # 清号：不算
    got = _events(conn, oid)
    assert [(e["what"], e["via"], e["finals"], e["erp"]) for e in got] == [
        (loop_detours.NO_BY_HAND, loop_detours.VIA_FILL, 1, "filled")]


def test_create_with_number_and_a_number_added_to_the_folder_are_noted():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    order_ops.set_order_numbers(conn, oid, [A, B])                           # 人手添了第二个号
    order_ops.set_order_numbers(conn, oid, [A], expected=[A, B], note="x")   # 拿掉号：不算
    assert [(e["what"], e["via"]) for e in _events(conn, oid)] == [
        (loop_detours.NO_BY_HAND, loop_detours.VIA_CREATE), (loop_detours.NO_BY_HAND, loop_detours.VIA_FILL)]


def test_numbers_the_program_fills_are_not_noted():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    assert order_ops.fill_order_no(conn, oid, A, note="明言大脑直连 ERP 录入") == A
    conn.commit()
    assert order_ops.add_order_no(conn, oid, B) == B
    assert loop_detours.events_since(conn, "2000-01-01") == []


def test_a_note_that_cannot_be_written_never_blocks_the_change(monkeypatch):
    import bll.forms

    def boom(*_a, **_k):
        raise RuntimeError("写不进去")

    monkeypatch.setattr(bll.forms, "save_draft", boom)
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    fid = _file(conn, oid, "contract")
    assert stores.set_doc_kind(conn, fid, "contract_final").startswith("单据类型已从")
    row = conn.execute("SELECT doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
    assert row["doc_kind"] == "contract_final"
    assert conn.execute("SELECT order_no FROM orders WHERE id = ?", (oid,)).fetchone()["order_no"] == A


def test_a_folder_keeps_only_the_latest_notes():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲")
    for _ in range(loop_detours._KEEP + 5):
        loop_detours.number_by_hand(conn, oid, loop_detours.VIA_FILL)
    assert len(_events(conn, oid)) == loop_detours._KEEP


def test_ledger_counts_the_notes_and_skips_the_dev_machine():
    conn = _conn()
    oid, _ = order_ops.create_order(conn, customer="甲", order_no=A)
    _file(conn, oid, "converted", "a")
    stores.set_doc_kind(conn, _file(conn, oid, "contract", "b"), "contract_final")
    events = loop_detours.events_since(conn, "2000-01-01")
    lines = loop_ledger.report_lines(loop_ledger.summarize([], "2000-01-01", moments=events))
    assert "  已制合同是从外面放进来的：1 次（1 单）；放的时候本单已有整理产物 1" in lines
    assert ("  订单号是人手填的：1 次（1 单）；建单时就带着号 1；填号时已有已制合同 0；"
            "填号时存着没录完的待录入单 0") in lines
    here = loop_detours.machine_of(events[0]["by"])
    assert loop_detours.events_since(conn, "2000-01-01", skip_machines=[here]) == []
    assert loop_detours.events_since(conn, "2999-01-01") == []
    assert not any("当场记下" in line for line in loop_ledger.report_lines(loop_ledger.summarize([], "2000-01-01")))


def test_deleting_orders_drops_their_notes_instead_of_unbinding_them():
    from bll.store import deletes

    conn = _conn()
    for no in (A, B):                                       # 两单都带号建：各有一行当场记录
        oid, _ = order_ops.create_order(conn, customer="甲", order_no=no)
        assert deletes.delete_order(conn, oid).startswith("已删除")
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?",
                        (loop_detours.DRAFT_KEY,)).fetchone()[0] == 0
