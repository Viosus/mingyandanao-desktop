"""「审几个文件」那一页上人填的答案（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」，
`bll/inbox/loose_answers.py` + `bll/inbox/actions.write_loose` / `fill_many_loose`）。

钉住：按审单键存在 form_drafts（零 DDL、`order_id` 空、一格的样子同订单那一份、`seen` 照记）；`loose.load` 读进来、冲突那一行
挑了就是人工填写；只有填写、确认、撤回（「不算缺」「还是要问」不收）；页面上摆的不是这几份文件不写；框里的文件变了，
有同一份文件、新那一组还没答案时抄过去（不重合的、已经有答案的不抄）；后台那一轮交结论之前重读答案；放进云文件夹时那一单
还没有的项带进去、记更改记录，已经有人填过的不动；散件那几行的右键只有填写、确认、撤回、打开出处文件。
全程临时 SQLite，零联网、零模型。
"""

from __future__ import annotations

import json

import pytest

from bll.inbox import actions, answers, evidence, loose, loose_answers, view
from bll.inbox.checklist import CONFLICT, MANUAL
from bll.store import db
from tests.inbox_builders import add_contract, add_file, add_material, add_order, add_task_sheet, item, new_db


def _loose_set(tmp_path):
    """四份散件：两张任务单（业务员张三 / 李四）、一份合同（粗磨四边）、一份料单（表尾精磨四边）——业务员、磨边各有冲突。"""
    conn = new_db(tmp_path)
    a = add_file(conn, None, "任务单1.pdf", doc_kind="task_sheet")
    b = add_file(conn, None, "任务单2.pdf", doc_kind="task_sheet")
    add_task_sheet(conn, None, a, salesman="张三", task_no="JX260814051.1")
    add_task_sheet(conn, None, b, salesman="李四", task_no="JX260814051.2")
    c = add_file(conn, None, "合同.xls", doc_kind="contract")
    add_contract(conn, None, c, requirements="1、粗磨四边")
    m = add_file(conn, None, "料单.xls", doc_kind="material_list")
    add_material(conn, None, m, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    return conn, [a, b, c, m]


def _connect(tmp_path):
    return lambda: db.connect(tmp_path / "inbox.db")


def _cells(conn, key):
    row = conn.execute("SELECT order_id, title, values_json FROM form_drafts WHERE form_key = ?",
                       (loose_answers.form_key(key),)).fetchone()
    return row


# ======================================================================= 存

def test_cells_live_under_the_audit_key_with_the_order_cell_shape(tmp_path):
    conn, ids = _loose_set(tmp_path)
    data, res = loose.audit(conn, ids)
    key = res.audit_key
    assert "_" not in loose_answers.FORM_PREFIX, "前缀不带下划线（MySQL 的 LIKE 当通配）"
    loose_answers.fill(conn, key, "salesman", "张三", seen=["张三", "李四"], files=["f1", "f2"])
    loose_answers.confirm(conn, key, "edge", "精磨四边")
    row = _cells(conn, key)
    assert row["order_id"] is None and row["title"] == loose_answers.TITLE
    whole = json.loads(row["values_json"])
    assert whole["v"] == 1 and whole["files"] == ["f1", "f2"]
    cell = whole["cells"]["salesman"]
    assert cell["mode"] == "fill" and cell["value"] == "张三" and cell["seen"] == ["张三", "李四"] and cell["by"] and cell["at"]
    assert whole["cells"]["edge"]["mode"] == "confirm"
    loose_answers.clear(conn, key, "edge")
    assert set(loose_answers.load(conn, key)) == {"salesman"}
    assert loose_answers.fill(conn, key, "salesman", "") == {}, "空着的填写 = 撤回（同订单那一份）"
    with pytest.raises(ValueError, match=loose_answers.NO_KEY_SAID):
        loose_answers.fill(conn, "", "salesman", "张三")
    assert not conn.execute("SELECT 1 FROM form_drafts WHERE form_key = ? AND order_id IS NOT NULL",
                            (loose_answers.form_key(key),)).fetchone()
    assert answers.load(conn, 0) == {}, "散件的答案不进任何一单"


def test_load_reads_the_answers_and_a_pick_settles_the_conflict(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _data, res = loose.audit(conn, ids)
    assert item(res, "salesman").status == CONFLICT and item(res, "edge").status == CONFLICT
    out = actions.write_loose(ids, res.audit_key, res, "salesman", "fill", "张三", connect=_connect(tmp_path))
    assert out.ok and out.said == "已记下「业务员姓名」：张三" and out.result is not None
    row = item(out.result, "salesman")
    assert row.status == MANUAL and row.value == "张三", "人看着两种说法挑的：这两种从此不和他比冲突"
    cell = loose_answers.load(conn, res.audit_key)["salesman"]
    assert sorted(cell["seen"]) == ["张三", "李四"] and len(json.loads(_cells(conn, res.audit_key)["values_json"])["files"]) == 4
    data = loose.load(conn, ids)
    assert data.answers["salesman"]["value"] == "张三", "下一次谁打开这几份都是同一份答案"


def test_the_choice_row_takes_a_pick_through_the_dropdown_plan(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _data, res = loose.audit(conn, ids)
    plan = view.choose_plan(res, "edge", "精磨四边")
    assert plan == {"do": "fill", "value": "精磨四边"}
    out = actions.write_loose(ids, res.audit_key, res, "edge", plan["do"], plan["value"], connect=_connect(tmp_path))
    assert out.ok and item(out.result, "edge").status == MANUAL
    assert view.choice_values(item(out.result, "edge")) == ("精磨四边",)


def test_only_fill_confirm_clear_and_only_for_these_files(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _data, res = loose.audit(conn, ids)
    c = _connect(tmp_path)
    assert not actions.write_loose(ids, res.audit_key, res, "salesman", "waive", "不要紧", connect=c).ok
    assert "还没放进云文件夹" in actions.write_loose(ids, res.audit_key, res, "salesman", "ask", connect=c).said
    empty = actions.write_loose(ids, res.audit_key, res, "salesman", "fill", "  ", connect=c)
    assert not empty.ok and empty.said == "「业务员姓名」没记下：空着"
    stale = actions.write_loose(ids[:3], res.audit_key, res, "salesman", "fill", "张三", connect=c)
    assert not stale.ok and stale.stale_view, "框里的文件变了（审单键对不上）：不写"
    other = actions.write_loose(ids, "0" * 16, None, "salesman", "fill", "张三", connect=c)
    assert not other.ok and other.stale_view
    assert loose_answers.load(conn, res.audit_key) == {}, "一格都没写"


def test_without_a_shown_result_it_works_out_one_first(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _data, res = loose.audit(conn, ids)
    out = actions.write_loose(ids, res.audit_key, None, "edge", "fill", "精磨四边", connect=_connect(tmp_path))
    assert out.ok and loose_answers.load(conn, res.audit_key)["edge"]["seen"], "网页版不记结论：当场算一份，seen 照记"


def test_fill_many_writes_several_at_once(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _data, res = loose.audit(conn, ids)
    out = actions.fill_many_loose(ids, res.audit_key, res, {"salesman": ("李四", ""), "edge": ("精磨四边", "")},
                                  connect=_connect(tmp_path))
    assert out.ok and out.said == "已记下「业务员姓名：李四」；「磨边：精磨四边」"
    got = loose_answers.load(conn, res.audit_key)
    assert got["salesman"]["value"] == "李四" and got["edge"]["value"] == "精磨四边"


# ======================================================================= 框里的文件变了

def test_answers_follow_the_box_when_files_overlap(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _d, old = loose.audit(conn, ids)
    actions.write_loose(ids, old.audit_key, old, "salesman", "fill", "张三", connect=_connect(tmp_path))
    data = loose.load(conn, ids[:3])
    assert data.audit_key != old.audit_key and data.answers == {}
    assert loose.carry_answers(conn, old.audit_key, data) == 1
    assert data.answers["salesman"]["value"] == "张三", "抄完换进这一份"
    assert loose_answers.load(conn, data.audit_key)["salesman"]["seen"], "seen 照抄：新文件上的新说法照旧比冲突"
    # 新那一组已经有答案了：不再抄（不盖掉）
    loose_answers.fill(conn, old.audit_key, "edge", "粗磨四边")
    assert loose.carry_answers(conn, old.audit_key, loose.load(conn, ids[:3])) == 0
    assert "edge" not in loose_answers.load(conn, data.audit_key)
    # 一份都不重合：那是另一批东西，不抄
    other = add_file(conn, None, "别的.pdf", doc_kind="task_sheet")
    add_task_sheet(conn, None, other, salesman="王五", task_no="JX1.1")
    assert loose.carry_answers(conn, old.audit_key, loose.load(conn, [other])) == 0


def test_a_background_pass_rereads_answers_before_it_hands_in_and_carries_from_the_last_set(tmp_path):
    conn, ids = _loose_set(tmp_path)
    data = loose.load(conn, ids)
    assert evidence.refresh_drafts(conn, data) is False
    loose_answers.fill(conn, data.audit_key, "salesman", "张三", seen=["张三", "李四"],
                       files=[loose.content_key(f) for f in data.files])
    assert evidence.refresh_drafts(conn, data) is True and data.answers["salesman"]["value"] == "张三"
    # 后台那一轮带着上一组的审单键：这一组没有答案时抄过来再判
    got: list = []
    p = loose.pass_class()(ids[:3], carry_from=data.audit_key)
    p.emit_evaluated = lambda oid, res: got.append(res)
    p._work(conn)                                                            # noqa: SLF001
    assert got and item(got[-1], "salesman").status == MANUAL


# ======================================================================= 放进云文件夹

def test_putting_into_a_folder_carries_the_answers_the_order_lacks(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _d, res = loose.audit(conn, ids)
    actions.write_loose(ids, res.audit_key, res, "salesman", "fill", "张三", connect=_connect(tmp_path))
    actions.write_loose(ids, res.audit_key, res, "edge", "fill", "精磨四边", connect=_connect(tmp_path))
    oid = add_order(conn)
    answers.fill(conn, oid, "edge", "粗磨四边")                     # 那一单自己已经有人填过「磨边」
    packed = loose.put_into_folder(conn, ids, order_id=oid)
    assert packed.ok and "带上人工填写 1 项" in packed.said
    got = answers.load(conn, oid)
    assert got["salesman"]["value"] == "张三" and got["salesman"]["seen"], "带进去的照旧记着当时看到的几种说法"
    assert got["edge"]["value"] == "粗磨四边", "那一单已经有人填过的一格不动"
    logs = conn.execute("SELECT field, new_value, note FROM change_log WHERE action = 'inbox_answer' AND order_id = ?"
                        " AND note = ?", (oid, loose_answers.CARRIED_NOTE)).fetchall()
    assert [(r["field"], r["new_value"]) for r in logs] == [("业务员姓名", "张三")]
    assert loose_answers.carry_into_order(conn, res.audit_key, oid) == 0, "再放一次：已经有了，不再带"


def test_new_folder_gets_them_too_and_nothing_extra_when_there_are_none(tmp_path):
    conn, ids = _loose_set(tmp_path)
    packed = loose.put_into_folder(conn, ids, new_order={"customer": "山东冠鲁玻璃"})
    assert packed.ok and "人工填写" not in packed.said, "没人填过：结果那一句一个字不多"
    conn2, ids2 = _loose_set(tmp_path / "b")
    _d, res = loose.audit(conn2, ids2)
    loose_answers.fill(conn2, res.audit_key, "salesman", "李四")
    packed = loose.put_into_folder(conn2, ids2, new_order={"customer": "山东冠鲁玻璃"})
    oid = int(packed.order["order_id"])
    assert packed.ok and answers.load(conn2, oid)["salesman"]["value"] == "李四"
    assert packed.said.endswith("，带上人工填写 1 项。") or packed.said.endswith("带上人工填写 1 项")


# ======================================================================= 右键与网页那一份

def test_loose_rows_offer_only_fill_confirm_clear_and_open(tmp_path):
    conn, ids = _loose_set(tmp_path)
    _d, res = loose.audit(conn, ids)
    d = view.row_data(item(res, "salesman"), loose=True)
    assert d["loose"] is True and d["excusable"] is False
    assert set(view.menu_keys(d)) <= set(view.LOOSE_MENU) and "fill" in view.menu_keys(d)
    assert view.menu_keys(dict(d, excusable=True, rule_ref=7, waived=True, asked=True, temper_pick=True)) == \
        [k for k in view.menu_keys(dict(d)) if k in view.LOOSE_MENU]
    got = view.payload(res, read_only=False)
    assert got["read_only"] is False and got["loose"] is True
    rows = [it for g in got["groups"] for it in g.get("items") or ()]
    sales = next(it for it in rows if it["key"] == "salesman")
    assert sales["choice"]["options"][-1]["value"] == view.OTHER, "冲突那一行能挑、能写「其他…」"
    assert all(set(m["key"] for m in it["menu"]) <= set(view.LOOSE_MENU) for it in rows)
    assert view.payload(res)["read_only"] is True, "缺省照旧只读（手机服务端快照那一路不变）"


def test_a_failed_carry_still_puts_the_files_and_says_so(tmp_path, monkeypatch):
    conn, ids = _loose_set(tmp_path)
    _d, res = loose.audit(conn, ids)
    loose_answers.fill(conn, res.audit_key, "salesman", "李四")

    def boom(*_a, **_k):
        raise RuntimeError("库坏了")

    monkeypatch.setattr(loose_answers, "carry_into_order", boom)
    packed = loose.put_into_folder(conn, ids, new_order={"customer": "山东冠鲁玻璃"})
    assert packed.ok and loose.NOT_CARRIED_SAID in packed.said and "库坏了" not in packed.said, "原文只进日志（铁律 6）"
