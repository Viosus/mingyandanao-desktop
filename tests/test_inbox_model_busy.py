"""收件箱读文件：模型那头一时用不上（429 / 5xx / 连不上）就停下这一单剩下的文件（2026-10-05，0.13.1 放行审报）。

原先 `read_order` 遇到一份「一时没成」只是跳过它、接着问下一份——而下一份问的是同一个模型，于是限流的时候
一单二十份文件逐份撞一遍、每份都等一遍超时。现在只看**模型那头**的一时失败（`FileFacts.model_busy`）：
- 剩下的不再问，也**不算进 `left`**（算进去就成了「没轮到」，不进冷却期，下一次刷新马上又撞一遍）；
- 一份原件这一刻取不回来不算——那是这一份的事，别的照常读；
- 模型明确拒收（400 内容审核这类，`retryable=False`）不算——那份记成没读成，别的照常读。

全部落在临时 SQLite 库里，模型一律打桩，不联网。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult, LlmError
from bll.inbox import ai_read, evidence
from bll.inbox.config import inbox_settings
from bll.store import blobs
from tests.inbox_builders import add_file, add_order, new_db


def _order_with_texts(tmp_path, n: int):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    ids = []
    for i in range(n):
        p = tmp_path / f"资料{i}.txt"
        p.write_bytes(f"业务员：张三 第{i}份".encode("utf-8"))
        fid = add_file(conn, oid, p.name, kind="txt")
        conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
        ids.append(fid)
    conn.commit()
    return conn, oid, ids


def _stored(conn, oid, fid):
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == int(fid))
    return ai_read.known_facts(conn, data, inbox_settings(), fresh=True).get(ai_read.fact_key(f))


@pytest.fixture
def calls(monkeypatch):
    """记下模型被问了几次；`calls.raise_with` 设成一个异常就每次都抛它，None 就回一条读得出来的结论。"""
    box = {"n": 0, "raise_with": None}

    def fake(messages, **kw):
        box["n"] += 1
        if box["raise_with"] is not None:
            raise box["raise_with"]
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三",
                                                         "quote": "业务员：张三"}]}, ensure_ascii=False),
                          finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return box


@pytest.mark.parametrize("exc", [
    LlmError("模型服务这会儿太忙（429），请稍后再试"),
    LlmError("模型服务暂时出错（503）"),
    LlmError("连不上模型服务，请检查网络后重试"),
])
def test_model_busy_stops_the_rest_of_the_order(tmp_path, calls, exc):
    conn, oid, ids = _order_with_texts(tmp_path, 4)
    calls["raise_with"] = exc
    report = ai_read.read_order(conn, oid)
    assert calls["n"] == 1                                       # 撞了一次就停，没把剩下三份逐份再撞
    assert report.retry and not report.stopped
    assert report.left == 0                                      # 不算「没轮到」：要进冷却期
    assert any("剩下 3 份这一轮先不读" in s for s in report.transient), report.transient
    assert all(_stored(conn, oid, f) is None for f in ids)       # 一份都没记：冷却过后照常读


def test_rejected_by_the_model_keeps_reading_the_others(tmp_path, calls):
    """400 拒收这份（重来多半一样）是这一份的事：记成没读成，别的照常问。"""
    conn, oid, ids = _order_with_texts(tmp_path, 3)
    calls["raise_with"] = LlmError("模型服务未能处理本次请求（400）", retryable=False)
    report = ai_read.read_order(conn, oid)
    assert calls["n"] == 3
    assert not report.retry
    assert all((_stored(conn, oid, f) or {}).get("final") is True for f in ids)


def test_a_file_that_cannot_be_fetched_does_not_stop_the_others(tmp_path, monkeypatch, calls):
    """原件这一刻取不回来是这一份的事（没走到模型），别的照常读、照常存。"""
    conn, oid, (gone, a, b) = _order_with_texts(tmp_path, 3)
    real = blobs.materialize

    def fake(conn_, row, *args, **kw):
        if int(row.get("id")) == gone:
            return None, "这台机器连不上云存储"
        return real(conn_, row, *args, **kw)

    monkeypatch.setattr(blobs, "materialize", fake)
    report = ai_read.read_order(conn, oid)
    assert report.retry and calls["n"] == 2
    assert not any("这一轮先不读" in s for s in report.transient)
    assert (_stored(conn, oid, a) or {}).get("ok") is True
    assert (_stored(conn, oid, b) or {}).get("ok") is True


def test_the_last_file_failing_says_nothing_about_the_rest(tmp_path, calls):
    """只剩这一份时撞了墙：没有「剩下 0 份」这种话。"""
    conn, oid, _ids = _order_with_texts(tmp_path, 1)
    calls["raise_with"] = LlmError("模型服务这会儿太忙（429），请稍后再试")
    report = ai_read.read_order(conn, oid)
    assert report.retry and calls["n"] == 1
    assert not any("这一轮先不读" in s for s in report.transient)


def test_pressing_stop_is_not_model_busy(tmp_path, monkeypatch):
    """按了停止回来的「已停下来了」也是 retry，但不是模型用不上：`model_busy` 不打。"""
    conn, oid, (fid,) = _order_with_texts(tmp_path, 1)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: ChatResult(content="", finish_reason="stopped"))
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    facts = ai_read.read_one(conn, data, f, [], inbox_settings(), should_stop=lambda: True)
    assert facts.retry and not facts.model_busy
    assert "model_busy" not in facts.to_dict()                   # 不存进读后记录
