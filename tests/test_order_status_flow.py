# -*- coding: utf-8 -*-
"""订单状态按阶段重做（2026-10-24 用户：销售传资料是「信息收集中」，只缺不到 5 项自动「信息补充中」，按键标「信息收集完全」，
之后再有补充自动「信息N次补充完成」要人再标；第一次标完制图才看得见）。四条拍板：这四个就是全部状态、旧的删了替换掉；
N 按批数累计不归零；标过一次就一直看得见；只数算缺的、标完不自动退回。

锁（`bll/inbox/status_sync` + `bll/widgets/card_text` + `bll/auth/limits` + `order_ops.set_status`）：
- 码 / 中文 / 旧码 / 「信息N次补充完成」互认；旧码按别名翻中文；认不出原样回；
- 标完之前按 `tally.missing` 与门槛来回推，没文件恒「收集中」，清单没读到不写；
- 旧码第一次 sync 改写成新码（confirmed 一族 → complete + 基线、不加 N）、中文一样不记更改记录；
- 人标完记基线（含 updated_at），之后一批新文件 / 一个新人工答案 = N 加一，自动标的不碰 updated_at，删文件与不算缺不算补充，
  再标完 n 留在基线里接着数，人退回「收集中」再标完也接着数，标完之后缺再多也不退回；
- 两台机器同时写只有一台写得进（条件 UPDATE），输的那台不写基线不记；
- 手改只许两种；`visible_sql` 对每一种码的真值表、`order_visible`、限制的文案；
- 后台那一轮改了状态发 `status_changed`，手上那份结论跟着是新码。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.inbox import answers, status_sync  # noqa: E402
from bll.inbox.checklist import Tally  # noqa: E402
from bll.inbox.service import InboxResult  # noqa: E402
from bll.store import changelog, db, order_ops  # noqa: E402
from bll.widgets import card_text  # noqa: E402
from tests.inbox_builders import add_file, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])

MARKED = ("complete", "supplemented:1", "supplemented:12", "confirmed", "quoted", "delivered", "closed")
UNMARKED = ("collecting", "topping_up", "draft", "")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "flow.db"))
    try:
        yield c
    finally:
        c.close()


def _row(conn, oid) -> dict:
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone())


def _status(conn, oid) -> str:
    return str(conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0])


def _set(conn, oid, code: str) -> None:
    conn.execute("UPDATE orders SET status = ? WHERE id = ?", (code, oid))
    conn.commit()


def _freeze_updated_at(conn, oid) -> str:
    conn.execute("UPDATE orders SET updated_at = '2020-01-01 00:00:00' WHERE id = ?", (oid,))
    conn.commit()
    return "2020-01-01 00:00:00"


def _files(conn, oid) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, sha256, doc_kind FROM files WHERE order_id = ? ORDER BY id", (oid,))]


def _res(conn, oid, *, missing: int = 0, items: bool = True, files=None) -> InboxResult:
    """一份只带状态机要看的那几格的结论（`items` 非空才算清单读到了）。"""
    return InboxResult(order_id=oid, order=_row(conn, oid), items=[object()] if items else [],
                       tally=Tally(missing=missing), files=_files(conn, oid) if files is None else files)


def _logs(conn, oid) -> list[dict]:
    return [r for r in changelog.list_changes(conn, order_id=oid) if r["field"] == "状态"]


# ---------------------------------------------------------------- 名册

def test_codes_names_and_legacy_aliases() -> None:
    assert order_ops.status_code("complete") == "complete"
    assert order_ops.status_code("信息收集完全") == "complete"
    assert order_ops.status_code("COLLECTING") == "collecting"
    assert order_ops.status_code("信息补充中") == "topping_up"
    assert order_ops.status_code("confirmed") == "complete" and order_ops.status_code("draft") == "collecting"
    assert order_ops.status_code("quoted") == order_ops.status_code("delivered") == order_ops.status_code("closed") == "complete"
    assert order_ops.status_code("supplemented:2") == "supplemented:2"
    assert order_ops.status_code("信息2次补充完成") == "supplemented:2"
    assert order_ops.status_code("supplemented:0") == "" and order_ops.status_code("报废") == ""
    assert order_ops.status_code("") == ""
    assert card_text.STATUS_ZH == {"collecting": "信息收集中", "topping_up": "信息补充中", "complete": "信息收集完全"}
    assert card_text.MANUAL_STATUSES == ("collecting", "complete")
    assert card_text.status_zh("supplemented:3") == "信息3次补充完成"
    assert card_text.status_zh("quoted") == "信息收集完全" and card_text.status_zh("draft") == "信息收集中"
    assert card_text.status_zh("odd_code") == "odd_code" and card_text.status_zh("") == ""
    assert card_text.supplemented_n("supplemented:12") == 12 and card_text.supplemented_n("complete") == 0
    assert card_text.supplemented_n("supplemented:x") == 0
    assert card_text.canonical_status("closed") == "complete" and card_text.canonical_status("odd") == "odd"
    assert all(card_text.is_marked_complete(c) for c in MARKED)
    assert not any(card_text.is_marked_complete(c) for c in UNMARKED)


# ---------------------------------------------------------------- 标完之前：按收件箱推

def test_before_the_mark_the_status_follows_the_missing_count(conn) -> None:
    oid = add_order(conn, order_no="JX1")
    assert _status(conn, oid) == "collecting", "新建缺省"
    assert status_sync.sync(conn, _res(conn, oid, missing=2)) is None, "文件夹里一份文件都没有：照旧信息收集中"
    frozen = _freeze_updated_at(conn, oid)
    add_file(conn, oid, "合同.pdf", doc_kind="contract")
    change = status_sync.sync(conn, _res(conn, oid, missing=4))
    assert change == status_sync.StatusChange(oid, "collecting", "topping_up")
    assert _status(conn, oid) == "topping_up"
    assert _row(conn, oid)["updated_at"] == frozen, "自动标的不碰 updated_at（指纹那一截）"
    logs = _logs(conn, oid)
    assert len(logs) == 1 and "信息收集中 改成 信息补充中" in logs[0]["text"] and "自动" in logs[0]["text"]
    # 缺回到 5 项以上：退回收集中（标完之前两边来回都自动）
    assert status_sync.sync(conn, _res(conn, oid, missing=5)) == status_sync.StatusChange(oid, "topping_up", "collecting")
    assert _status(conn, oid) == "collecting"
    # 门槛读配置
    assert status_sync.sync(conn, _res(conn, oid, missing=1), settings={"status": {"topping_up_below": 1}}) is None
    assert status_sync.sync(conn, _res(conn, oid, missing=1), settings={"status": {"topping_up_below": 2}}) is not None
    assert _status(conn, oid) == "topping_up"
    # 清单没读到（items 空）：missing 是 0 不是「只缺 0 项」，不写
    _set(conn, oid, "collecting")
    assert status_sync.sync(conn, _res(conn, oid, missing=0, items=False)) is None
    assert _status(conn, oid) == "collecting"
    assert status_sync.threshold({}) == 5 and status_sync.threshold({"status": {"topping_up_below": "x"}}) == 5


def test_legacy_codes_are_rewritten_on_first_sync(conn) -> None:
    a = add_order(conn, order_no="JX-A")
    _set(conn, a, "draft")
    add_file(conn, a, "x.xls", doc_kind="material_list")
    assert status_sync.sync(conn, _res(conn, a, missing=9)) == status_sync.StatusChange(a, "draft", "collecting")
    assert _logs(conn, a) == [], "草稿 → 信息收集中 中文一样，不记"
    for code in ("confirmed", "quoted", "delivered", "closed"):
        oid = add_order(conn, order_no=f"JX-{code}")
        _set(conn, oid, code)
        fid = add_file(conn, oid, f"{code}.xls", doc_kind="material_list")
        assert status_sync.sync(conn, _res(conn, oid, missing=0)) == status_sync.StatusChange(oid, code, "complete")
        base = status_sync.load_base(conn, oid)
        assert base["files"] == [fid] and base["n"] == 0 and base["first_complete_at"]
        assert _logs(conn, oid) == [], "已确认一族 → 信息收集完全：不是一次变更"
        assert status_sync.sync(conn, _res(conn, oid, missing=30)) is None, "改写完之后缺再多也不退回"


# ---------------------------------------------------------------- 标完之后：按批数加一、累计不归零

def test_marking_complete_then_supplements_count_batches(conn) -> None:
    oid = add_order(conn, order_no="JX2")
    f1 = add_file(conn, oid, "合同.pdf", doc_kind="contract")
    frozen = _freeze_updated_at(conn, oid)
    said = order_ops.set_status(conn, [oid], "信息收集完全")
    assert said == "订单号「JX2」的状态已改成「信息收集完全」（原为「信息收集中」）。"
    assert _status(conn, oid) == "complete"
    assert _row(conn, oid)["updated_at"] != frozen, "人标的是改动"
    base = status_sync.load_base(conn, oid)
    assert base["files"] == [f1] and base["answers"] == [] and base["n"] == 0
    assert base["first_complete_at"] and base["complete_at"] and base["complete_by"]
    first_at = base["first_complete_at"]
    assert any("信息收集中 改成 信息收集完全" in r["text"] for r in _logs(conn, oid))
    # 没新东西：不写、不记
    assert status_sync.sync(conn, _res(conn, oid, missing=0)) is None
    assert _status(conn, oid) == "complete" and len(_logs(conn, oid)) == 1
    frozen = _freeze_updated_at(conn, oid)
    # 一批新文件（两份）= 1 次
    f2 = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    f3 = add_file(conn, oid, "图.dwg", doc_kind="drawing")
    assert status_sync.sync(conn, _res(conn, oid, missing=0)) == status_sync.StatusChange(oid, "complete", "supplemented:1")
    assert _status(conn, oid) == "supplemented:1"
    assert _row(conn, oid)["updated_at"] == frozen, "自动标的不碰 updated_at"
    base = status_sync.load_base(conn, oid)
    assert base["files"] == sorted([f1, f2, f3]) and base["n"] == 1 and base["first_complete_at"] == first_at
    assert any("信息收集完全 改成 信息1次补充完成" in r["text"] for r in _logs(conn, oid))
    assert len(_logs(conn, oid)) == 2
    # 删掉一份不算补充；再来一份 = 2 次
    conn.execute("DELETE FROM files WHERE id = ?", (f3,))
    conn.commit()
    assert status_sync.sync(conn, _res(conn, oid, missing=0)) is None
    add_file(conn, oid, "聊天.png", doc_kind="chat_record")
    assert status_sync.sync(conn, _res(conn, oid, missing=0)) == status_sync.StatusChange(oid, "supplemented:1",
                                                                                           "supplemented:2")
    assert card_text.status_zh(_status(conn, oid)) == "信息2次补充完成"
    # 人再标完：码回「信息收集完全」，次数留在基线里；下一批接着数（累计不归零）
    assert order_ops.set_status(conn, [oid], "complete").endswith("（原为「信息2次补充完成」）。")
    assert _status(conn, oid) == "complete" and status_sync.load_base(conn, oid)["n"] == 2
    add_file(conn, oid, "补.pdf", doc_kind="other")
    assert status_sync.sync(conn, _res(conn, oid, missing=0)).new == "supplemented:3"
    assert card_text.status_zh(_status(conn, oid)) == "信息3次补充完成"
    # 标过之后不自动退回：缺再多也照旧
    assert status_sync.sync(conn, _res(conn, oid, missing=30)) is None
    assert _status(conn, oid) == "supplemented:3"


def test_a_human_answer_counts_as_a_batch_but_waiving_does_not(conn) -> None:
    oid = add_order(conn, order_no="JX3")
    add_file(conn, oid, "a.pdf", doc_kind="contract")
    order_ops.set_status(conn, [oid], "complete")
    answers.waive(conn, oid, "edge", "客户说不管")
    assert status_sync.sync(conn, _res(conn, oid)) is None, "不算缺不是信息"
    answers.ask(conn, oid, "mark")
    assert status_sync.sync(conn, _res(conn, oid)) is None, "还是要问也不是"
    answers.fill(conn, oid, "edge", "精磨四边", label="磨边")
    assert status_sync.sync(conn, _res(conn, oid)).new == "supplemented:1"
    assert status_sync.load_base(conn, oid)["answers"] == ["edge"]
    answers.confirm(conn, oid, "mark", "打CCC")
    assert status_sync.sync(conn, _res(conn, oid)).new == "supplemented:2"
    assert status_sync.load_base(conn, oid)["answers"] == ["edge", "mark"]
    assert status_sync.sync(conn, _res(conn, oid)) is None


def test_regressing_by_hand_keeps_the_count(conn) -> None:
    oid = add_order(conn, order_no="JX4")
    add_file(conn, oid, "a.pdf", doc_kind="contract")
    order_ops.set_status(conn, [oid], "complete")
    add_file(conn, oid, "b.pdf", doc_kind="other")
    assert status_sync.sync(conn, _res(conn, oid)).new == "supplemented:1"
    assert order_ops.set_status(conn, [oid], "信息收集中").endswith("（原为「信息1次补充完成」）。")
    assert status_sync.sync(conn, _res(conn, oid, missing=0)).new == "topping_up", "退回之后又按收件箱推"
    order_ops.set_status(conn, [oid], "complete")
    assert status_sync.load_base(conn, oid)["n"] == 1
    add_file(conn, oid, "c.pdf", doc_kind="other")
    assert status_sync.sync(conn, _res(conn, oid)).new == "supplemented:2"


def test_a_losing_writer_does_not_touch_the_baseline(conn) -> None:
    oid = add_order(conn, order_no="JX5")
    add_file(conn, oid, "a.pdf", doc_kind="contract")
    order_ops.set_status(conn, [oid], "complete")
    base = status_sync.load_base(conn, oid)
    logs = _logs(conn, oid)
    add_file(conn, oid, "b.pdf", doc_kind="other")
    res = _res(conn, oid)                       # 读到的还是 complete
    _set(conn, oid, "supplemented:1")           # 另一台机器先写了
    assert status_sync.sync(conn, res) is None
    assert _status(conn, oid) == "supplemented:1"
    assert status_sync.load_base(conn, oid) == base and _logs(conn, oid) == logs


def test_only_two_statuses_can_be_set_by_hand(conn) -> None:
    oid = add_order(conn, order_no="JX6")
    with pytest.raises(ValueError, match="不能手改"):
        order_ops.set_status(conn, [oid], "topping_up")
    with pytest.raises(ValueError, match="不能手改"):
        order_ops.set_status(conn, [oid], "信息2次补充完成")
    with pytest.raises(ValueError, match="认不出"):
        order_ops.set_status(conn, [oid], "已报价了")
    assert "不能手改" in order_ops.validate_order_field("status", "supplemented:1")
    assert order_ops.validate_order_field("status", "信息收集完全") == ""
    assert order_ops.validate_order_field("status", "collecting") == ""
    assert _status(conn, oid) == "collecting" and _logs(conn, oid) == []
    # 库里是旧码、人点「信息收集完全」：码改写、基线记下，中文没变不算一次变更
    _set(conn, oid, "confirmed")
    assert "本来就是「信息收集完全」" in order_ops.set_status(conn, [oid], "complete")
    assert _status(conn, oid) == "complete" and status_sync.load_base(conn, oid)["n"] == 0
    assert _logs(conn, oid) == []


def test_sync_uses_the_baseline_loaded_with_the_evidence(conn) -> None:
    from bll.inbox import evidence

    oid = add_order(conn, order_no="JX7")
    add_file(conn, oid, "a.xls", doc_kind="material_list")
    data = evidence.load(conn, oid)
    assert data.status_base == {}, "没标过：读了没有是 {}"
    order_ops.set_status(conn, [oid], "complete")
    data = evidence.load(conn, oid)
    assert data.status_base == status_sync.load_base(conn, oid)
    add_file(conn, oid, "b.xls", doc_kind="material_list")
    data = evidence.load(conn, oid)
    res = InboxResult(order_id=oid, order=data.order, items=[object()], tally=Tally(), files=data.files)
    assert status_sync.sync(conn, res, data=data).new == "supplemented:1"
    assert res.order["status"] == "supplemented:1", "手上那份结论跟库里一致"
    assert evidence.OrderData(order={"id": oid}).status_base is None, "自己造的 OrderData：sync 自己查一趟"


# ---------------------------------------------------------------- 制图看得见的判据

def test_visible_sql_matches_every_marked_code(conn, monkeypatch) -> None:
    from bll.auth import limits
    from bll.auth.service import Identity

    codes = list(MARKED) + list(UNMARKED)
    ids = {}
    for i, code in enumerate(codes):
        ids[code] = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                                 (f"JX-{i}", "甲", code)).lastrowid
    conn.commit()
    sql = limits.visible_sql("status")
    assert "%" not in sql and "LIKE" not in sql.upper(), "带参数的语句里 % 会被 dbapi 当格式符"
    got = {r[0] for r in conn.execute(f"SELECT id FROM orders WHERE {sql}")}
    want = {ids[c] for c in MARKED}
    assert got == want
    assert {r[0] for r in conn.execute(f"SELECT o.id FROM orders o WHERE {limits.visible_sql('o.status')}")} == want
    limited = Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,))
    monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else limited)
    assert limits.visible_order_ids(conn, ids.values()) == want
    assert {c for c in codes if limits.order_visible(c)} == set(MARKED)
    # 2026-12-08 起登录了公司账号的人多一截「不是别人不公开的文件夹」（`order_private.py`）
    assert limits.order_clause().startswith(f" AND {sql} AND ") and "order-private" in limits.order_clause()
    assert limits.LIMIT_LABELS[limits.CONFIRMED_ONLY] == "只看标过信息收集完全的订单文件夹"
    assert limits.hidden_tail() == "不在你能看的范围里（只看标过信息收集完全的订单文件夹）"


# ---------------------------------------------------------------- 后台那一轮

def test_the_background_round_marks_the_status_and_tells_the_page() -> None:
    from activity import inbox_board

    conn = db.connect()                         # conftest 已把它指到沙箱库；后台线程连的也是它
    try:
        oid = add_order(conn, order_no="JX8", customer="某某门窗", project="项目")
        add_file(conn, oid, "合同.pdf", doc_kind="contract")
        order_ops.set_status(conn, [oid], "complete")
        add_file(conn, oid, "料单.xls", doc_kind="material_list")
        got, statuses = [], []
        worker = inbox_board.InboxWorker([oid], known={})
        worker.evaluated.connect(lambda _oid, res: got.append(res))
        worker.status_changed.connect(lambda o, code: statuses.append((o, code)))
        worker.start()                          # conftest：SYNC，当场跑完
        assert statuses == [(oid, "supplemented:1")]
        assert got and got[-1].order["status"] == "supplemented:1"
        assert _status(conn, oid) == "supplemented:1"
        statuses.clear()
        again = inbox_board.InboxWorker([oid], known={})
        again.status_changed.connect(lambda o, code: statuses.append((o, code)))
        again.start()
        assert statuses == [], "没新东西：不再发"
    finally:
        conn.close()
