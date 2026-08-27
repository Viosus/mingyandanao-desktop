"""离线写队列与重放测试（多机部署预留）：幂等入队、重放三态、本地落地执行器。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db, sync


def _conn(tmp_path, name: str = "sync.db"):
    return db.connect(str(tmp_path / name))


# ---------------------------------------------------------------- 入队

def test_enqueue_is_idempotent(tmp_path) -> None:
    conn = _conn(tmp_path)
    payload = {"contract_no": "20260814051-1", "field": "status", "value": "已生效"}
    id1 = sync.enqueue(conn, sync.OP_UPDATE_ORDER_FIELD, payload)
    id2 = sync.enqueue(conn, sync.OP_UPDATE_ORDER_FIELD, dict(payload))
    assert id1 == id2
    assert sync.pending_count(conn) == 1

    # 参数不同 → 另一条
    sync.enqueue(conn, sync.OP_UPDATE_ORDER_FIELD,
                 {**payload, "value": "已作废"})
    assert sync.pending_count(conn) == 2
    conn.close()


def test_op_id_readable_and_stable(tmp_path) -> None:
    payload = {"title": "记一条", "body": "正文"}
    a = sync.make_op_id(sync.OP_ADD_KB_ENTRY, payload)
    b = sync.make_op_id(sync.OP_ADD_KB_ENTRY, {"body": "正文", "title": "记一条"})
    assert a == b                       # 键序不影响
    assert a.startswith(sync.OP_ADD_KB_ENTRY)   # 排障时肉眼可认


def test_explicit_op_id_respected(tmp_path) -> None:
    conn = _conn(tmp_path)
    assert sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "x"}, op_id="my-id") == "my-id"
    assert sync.list_pending(conn)[0].op_id == "my-id"
    conn.close()


def test_list_pending_order_and_count(tmp_path) -> None:
    conn = _conn(tmp_path)
    for i in range(3):
        sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": f"第{i}条", "body": "b"})
    ops = sync.list_pending(conn)
    assert [o.payload["title"] for o in ops] == ["第0条", "第1条", "第2条"]
    assert sync.pending_count(conn) == 3
    assert sync.list_pending(conn, limit=2) == ops[:2]
    conn.close()


def test_payload_has_no_meta_keys(tmp_path) -> None:
    """retry/last_error 存在 payload_json 里（表没这两列），但读出来时要剥掉。"""
    conn = _conn(tmp_path)
    op_id = sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "t", "body": "b"})
    sync.mark_failed(conn, op_id, "网络不通")
    op = sync.list_pending(conn)[0]
    assert op.payload == {"title": "t", "body": "b"}
    assert op.retry_count == 1
    assert op.last_error == "网络不通"
    conn.close()


# ---------------------------------------------------------------- 重放

def test_replay_all_success_clears_queue(tmp_path) -> None:
    conn = _conn(tmp_path)
    for i in range(3):
        sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": f"t{i}", "body": "b"})
    seen = []
    result = sync.replay(conn, lambda op: seen.append(op.op_id))
    assert result.sent == 3 and result.failed == 0 and result.given_up == 0
    assert len(seen) == 3
    assert sync.pending_count(conn) == 0
    assert "补记 3 条" in result.summary_zh()
    conn.close()


def test_replay_partial_failure_keeps_in_queue(tmp_path) -> None:
    conn = _conn(tmp_path)
    sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "好的", "body": "b"})
    sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "坏的", "body": "b"})

    def sender(op):
        if op.payload.get("title") == "坏的":
            raise ConnectionError("connection refused")

    result = sync.replay(conn, sender)
    assert result.sent == 1 and result.failed == 1
    assert sync.pending_count(conn) == 1
    left = sync.list_pending(conn)[0]
    assert left.payload["title"] == "坏的"
    assert left.retry_count == 1
    # 中文人话，且不含异常类名
    assert result.errors and "连不上服务端" in result.errors[0]
    assert "ConnectionError" not in result.errors[0]
    assert "失败 1 条" in result.summary_zh()
    conn.close()


def test_replay_gives_up_after_max_retry(tmp_path) -> None:
    """达到重试上限：计入 given_up、不再调 sender、也不静默删除。"""
    conn = _conn(tmp_path)
    op_id = sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "顽固", "body": "b"})
    for _ in range(3):
        sync.mark_failed(conn, op_id, "老是失败")

    called = []
    result = sync.replay(conn, lambda op: called.append(op.op_id), max_retry=3)
    assert result.given_up == 1 and result.sent == 0
    assert called == [], "达到上限的条目不该再调 sender"
    assert sync.pending_count(conn) == 1, "不能静默删除，要留给人工处理"
    assert "人工处理" in result.summary_zh()
    conn.close()


def test_replay_empty_queue_summary(tmp_path) -> None:
    conn = _conn(tmp_path)
    result = sync.replay(conn, lambda op: None)
    assert result.sent == 0
    assert result.summary_zh() == "没有要补记的操作。"
    conn.close()


def test_summary_zh_combined(tmp_path) -> None:
    r = sync.ReplayResult(sent=3, failed=1, given_up=2, errors=["某某失败"])
    text = r.summary_zh()
    assert "补记 3 条" in text and "失败 1 条" in text and "另有 2 条" in text


def test_dropped_op_not_sent_twice(tmp_path) -> None:
    conn = _conn(tmp_path)
    sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "一次", "body": "b"})
    calls = []
    sync.replay(conn, lambda op: calls.append(op.op_id))
    sync.replay(conn, lambda op: calls.append(op.op_id))
    assert len(calls) == 1
    conn.close()


def test_drop_is_idempotent(tmp_path) -> None:
    conn = _conn(tmp_path)
    op_id = sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, {"title": "t", "body": "b"})
    sync.drop(conn, op_id)
    sync.drop(conn, op_id)      # 再删不报错
    assert sync.pending_count(conn) == 0
    conn.close()


# ---------------------------------------------------------------- 本地落地

def test_local_apply_update_order_field(tmp_path) -> None:
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name)"
                 " VALUES('C-1','某客户','某项目')")
    conn.commit()
    out = sync.local_apply(conn, sync.OP_UPDATE_ORDER_FIELD,
                           {"contract_no": "C-1", "field": "status", "value": "已生效"})
    assert "已生效" in out
    row = conn.execute("SELECT status FROM orders WHERE contract_no='C-1'").fetchone()
    assert row["status"] == "已生效"

    # 白名单外的字段不许改
    bad = sync.local_apply(conn, sync.OP_UPDATE_ORDER_FIELD,
                           {"contract_no": "C-1", "field": "id", "value": "9"})
    assert "不允许" in bad or "不在" in bad
    # 不存在的合同如实说
    missing = sync.local_apply(conn, sync.OP_UPDATE_ORDER_FIELD,
                               {"contract_no": "C-9", "field": "status", "value": "x"})
    assert "没有找到" in missing or "找不到" in missing
    conn.close()


def test_local_apply_remark_template_flow(tmp_path) -> None:
    conn = _conn(tmp_path)
    out = sync.local_apply(conn, sync.OP_ADD_REMARK_TEMPLATE,
                           {"process": "磨边", "text": "精磨四边；"})
    assert "话术" in out
    row = conn.execute("SELECT id, status FROM remark_templates").fetchone()
    assert row["status"] == "pending"

    confirmed = sync.local_apply(conn, sync.OP_CONFIRM_REMARK, {"template_id": row["id"]})
    assert "确认" in confirmed
    assert conn.execute("SELECT status FROM remark_templates").fetchone()["status"] == "confirmed"
    conn.close()


def test_local_apply_kb_entry(tmp_path) -> None:
    conn = _conn(tmp_path)
    out = sync.local_apply(conn, sync.OP_ADD_KB_ENTRY,
                           {"kind": "note", "title": "客户带料", "body": "去掉切割工序"})
    assert "记录" in out
    row = conn.execute("SELECT kind, title FROM kb_entries").fetchone()
    assert row["title"] == "客户带料"
    conn.close()


def test_local_apply_unknown_op_is_chinese_not_raise(tmp_path) -> None:
    conn = _conn(tmp_path)
    out = sync.local_apply(conn, "no_such_op", {})
    assert isinstance(out, str) and out
    assert any("一" <= ch <= "鿿" for ch in out)
    conn.close()


def test_local_apply_missing_params_reported(tmp_path) -> None:
    conn = _conn(tmp_path)
    out = sync.local_apply(conn, sync.OP_ADD_KB_ENTRY, {})
    assert any("一" <= ch <= "鿿" for ch in out)
    assert conn.execute("SELECT COUNT(1) n FROM kb_entries").fetchone()["n"] == 0
    conn.close()


def test_offline_then_replay_end_to_end(tmp_path) -> None:
    """完整链路：断网时本地落地 + 入队 → 联网重放 → 队列清空。"""
    conn = _conn(tmp_path)
    payload = {"kind": "note", "title": "断网记的", "body": "内容"}
    sync.local_apply(conn, sync.OP_ADD_KB_ENTRY, payload)      # 本地先生效
    sync.enqueue(conn, sync.OP_ADD_KB_ENTRY, payload)          # 待补记
    assert conn.execute("SELECT COUNT(1) n FROM kb_entries").fetchone()["n"] == 1
    assert sync.pending_count(conn) == 1

    sent = []
    result = sync.replay(conn, lambda op: sent.append(op.payload["title"]))
    assert sent == ["断网记的"]
    assert result.sent == 1 and sync.pending_count(conn) == 0
    conn.close()
