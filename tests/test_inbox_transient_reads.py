"""收件箱读文件：一时没读成的不许记进公司共享的读后记录（2026-10-04，用户拍板「全查并补漏」那一轮复核查出来的）。

读后记录（`facts_store`）是**公司共享**的：记成「没读成」之后，哪台机器都不再自动读这份文件，要人点「让 AI 读一遍」。
原先有两种「一时的」也这么记了——
- **原件这一刻取不回来**（网断了、这台没配云存储、文件只在别的机器上）：`blobs.materialize` 没给路径；
- **抄扫描件 / 图片时连不上模型、按了停止**：`ai_convert.extract_text` 没成。
别的机器明明取得回来、连得上，也被这一笔挡住。现在这两种交给 `read_one` 当一时没成：不存、打 retry、下一轮再读；
截断、没按格式回答、文件太大、矢量图纸这些「重来多半一样」的照旧记成没读成（不每次刷新都花钱）。

全部落在临时 SQLite 库里，模型一律打桩（conftest 另把模型钉成 mock），不联网。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult, LlmError
from bll.formats import ai_convert
from bll.formats.content import Content
from bll.inbox import ai_read, evidence
from bll.inbox.config import inbox_settings
from bll.store import blobs
from tests.inbox_builders import add_file, add_order, new_db


def _png_bytes() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _order_with(tmp_path, *names_and_kinds):
    """一单若干份本机文件：[(文件名, 文件类型, 内容字节)…]。返回 (conn, 订单 id, [文件 id…])。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    ids = []
    for name, kind, body in names_and_kinds:
        p = tmp_path / name
        p.write_bytes(body)
        fid = add_file(conn, oid, name, kind=kind)
        conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
        ids.append(fid)
    conn.commit()
    return conn, oid, ids


def _stored(conn, oid, fid):
    """这份文件在读后记录里的那一笔（没有 = None）。"""
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == int(fid))
    return ai_read.known_facts(conn, data, inbox_settings(), fresh=True).get(ai_read.fact_key(f))


@pytest.fixture
def model_ok(monkeypatch):
    """文字模型回一条读得出来的结论；视觉那一路各条用例自己打桩。"""
    def fake(messages, **kw):
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三",
                                                         "quote": "业务员：张三"}]}, ensure_ascii=False),
                          finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))


def test_a_file_that_cannot_be_fetched_right_now_is_retried_not_recorded(tmp_path, monkeypatch, model_ok):
    conn, oid, (good, gone) = _order_with(
        tmp_path, ("下单资料.txt", "txt", "业务员：张三".encode("utf-8")),
        ("聊天记录.txt", "txt", "业务员：张三".encode("utf-8")))
    real = blobs.materialize

    def fake(conn_, row, *a, **k):
        if int(row.get("id")) == gone:
            return None, "这台机器连不上云存储"
        return real(conn_, row, *a, **k)

    monkeypatch.setattr(blobs, "materialize", fake)
    report = ai_read.read_order(conn, oid)
    assert report.retry                                            # 打 retry：下一轮再读
    assert any("聊天记录.txt" in s and "连不上云存储" in s for s in report.transient), report.transient
    assert _stored(conn, oid, gone) is None                         # 没记进公司共享的读后记录
    assert (_stored(conn, oid, good) or {}).get("ok") is True       # 取得回来的那份照常读、照常存


def test_read_one_marks_a_fetch_failure_as_transient(tmp_path, monkeypatch):
    conn, oid, (fid,) = _order_with(tmp_path, ("下单资料.txt", "txt", b"x"))
    monkeypatch.setattr(blobs, "materialize", lambda *a, **k: (None, "取件网址打不开"))
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    facts = ai_read.read_one(conn, data, f, [], inbox_settings())
    assert (facts.ok, facts.retry, facts.note) == (False, True, "取件网址打不开")
    # 对外那个三格的接口不变（测试与别处照旧按三格拆）
    assert ai_read.source_text(conn, data, f, settings=inbox_settings()) == ("", False, "取件网址打不开")


@pytest.mark.parametrize("failure, transient", [
    ("connect", True),          # 连不上模型：一时的
    ("rejected", False),        # 模型回 400 拒收这份：重来多半一样（放行审：原先也当一时的、每轮整份重传）
    ("stopped", True),          # 按了停止：一时的
    ("length", False),          # 被截断：重来多半一样
    ("garbled", False),         # 没按格式回答：重来多半一样
])
def test_extract_text_says_which_failures_are_transient(monkeypatch, failure, transient):
    def fake(messages, **kw):
        if failure == "connect":
            raise LlmError("连不上模型服务，请检查网络后重试")
        if failure == "rejected":
            raise LlmError("模型服务未能处理本次请求（400）", retryable=False)
        if failure == "stopped":
            return ChatResult(content="", finish_reason="stopped")
        if failure == "length":
            return ChatResult(content='{"text": "半截', finish_reason="length")
        return ChatResult(content="这不是 JSON", finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    got = ai_convert.extract_text(Content(ok=True, images=[_png_bytes()], note="一张图"))
    assert got.ok is False and got.note
    assert got.transient is transient


@pytest.mark.parametrize("connect_fails, stored", [(True, False), (False, True)])
def test_a_scan_the_model_could_not_be_reached_for_is_not_recorded(tmp_path, monkeypatch,
                                                                    connect_fails, stored):
    """图片 / 扫描件抄字那一步：连不上模型 → 不存、下一轮再读；模型回了乱码 → 照旧记成没读成（不每次都花钱重读）。"""
    conn, oid, (fid,) = _order_with(tmp_path, ("回传合同.png", "image", _png_bytes()))

    def fake(messages, **kw):
        if connect_fails:
            raise LlmError("连不上模型服务，请检查网络后重试")
        return ChatResult(content="这不是 JSON", finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    report = ai_read.read_order(conn, oid)
    got = _stored(conn, oid, fid)
    if stored:
        assert got is not None and got.get("ok") is False           # 重来多半一样的：记一笔，不每次刷新都重读
        assert not report.retry
    else:
        assert got is None                                         # 一时的：公司共享的读后记录里没有它
        assert report.retry and any("回传合同.png" in s for s in report.transient)


def test_which_http_failures_count_as_one_off():
    """模型服务回的状态码：请求本身过不去的（400 / 413 / 415 / 422）不是一时的；key、额度、限流、服务端故障、
    模型名配错这类整个账号或整台机器的事是（管理员改了就好，不该把文件记成永远读不成）。"""
    from bll.ai import llm_client as lc

    for status in (400, 413, 415, 422):
        assert lc._http_retryable(status) is False, status
    for status in (401, 402, 403, 404, 408, 429, 500, 502, 503):
        assert lc._http_retryable(status) is True, status
    assert LlmError("连不上").retryable is True                  # 缺省：一时的（老的抛法不变）
    assert LlmError("拒收", retryable=False).retryable is False


def test_a_scan_the_model_rejects_is_recorded_once_not_resent_every_round(tmp_path, monkeypatch):
    """模型回 400 拒收这份扫描件：记一笔「没读成」、不打 retry——原先当一时的，每一轮、每台机器都整份重传一遍。"""
    conn, oid, (fid,) = _order_with(tmp_path, ("回传合同.png", "image", _png_bytes()))
    calls = []

    def fake(messages, **kw):
        calls.append(1)
        raise LlmError("模型服务未能处理本次请求（400）", retryable=False)

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    report = ai_read.read_order(conn, oid)
    got = _stored(conn, oid, fid)
    assert got is not None and got.get("ok") is False and "400" in (got.get("note") or "")
    assert not report.retry
    n = len(calls)
    ai_read.read_order(conn, oid)                               # 下一轮：不再发
    assert len(calls) == n
