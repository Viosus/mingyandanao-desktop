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
    # 原因照记在报告里（`failed`）；2026-10-15 起「《X》这次没读成」不再交给页签（`transient` 删了）
    assert any("聊天记录.txt" in s and "连不上云存储" in s for s in report.failed), report.failed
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
        assert report.retry and any("回传合同.png" in s for s in report.failed)


def test_which_http_failures_count_as_one_off():
    """不是一时的只有「这份东西本身过不去」：413 / 415 / 422，与 400 里内容审核没过的那一种。别的 400（百炼欠费
    回的就是 400 Arrearage、参数 / 模型名配错）与 key、额度、限流、服务端故障都算一时的——充了值、改了配置就好，
    不该把文件记成永远读不成（第一版只按状态码分，对改法的复核查出欠费那一格）。"""
    from bll.ai import llm_client as lc

    for status in (413, 415, 422):
        assert lc._http_retryable(status) is False, status
    assert lc._http_retryable(400, '{"error": {"code": "data_inspection_failed"}}') is False   # 兼容格式
    assert lc._http_retryable(400, '{"code": "DataInspectionFailed", "message": "x"}') is False  # 百炼原生
    assert lc._http_retryable(400, '{"error": {"code": "Arrearage"}}') is True                    # 欠费
    assert lc._http_retryable(400, '{"error": {"code": "InvalidParameter"}}') is True
    assert lc._http_retryable(400, "") is True and lc._http_retryable(400, "不是 JSON") is True
    for status in (401, 402, 403, 404, 408, 429, 500, 502, 503):
        assert lc._http_retryable(status) is True, status
    assert LlmError("连不上").retryable is True                  # 缺省：一时的（老的抛法不变）
    assert LlmError("拒收", retryable=False).retryable is False


def test_a_scan_the_model_rejects_is_recorded_once_not_resent_every_round(tmp_path, monkeypatch):
    """模型拒收这份扫描件（内容审核没过这类）：记一笔「没读成」、不打 retry——原先当一时的，每一轮、每台机器都整份重传一遍。"""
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


@pytest.mark.parametrize("retryable", [True, False])
def test_ask_passes_the_errors_retryable_through(monkeypatch, retryable):
    """收件箱文字那一步（`ai_read.ask_parts`）照 `LlmError.retryable` 分，不再一律当一时的。"""
    def fake(messages, **kw):
        raise LlmError("模型服务未能处理本次请求（400）", retryable=retryable)

    monkeypatch.setattr(llm_client, "chat", fake)
    items, _reqs, _quality, why, transient = ai_read.ask_parts("业务员：张三", [], inbox_settings())
    assert items == [] and why and transient is retryable


def test_a_whole_pdf_the_model_rejects_is_not_called_one_off(monkeypatch):
    """整份 PDF 直发那一支（`_ask_text_x`）也照它分：内容审核没过的不是一时的，欠费是。"""
    for retryable in (False, True):
        def fake(messages, **kw):
            raise LlmError("模型服务未能处理本次请求（400）", retryable=retryable)

        monkeypatch.setattr(llm_client, "chat", fake)
        got = ai_convert.extract_text(Content(ok=True, raw_pdf=("扫描.pdf", b"%PDF-1.4"), note="扫描件"))
        assert got.ok is False and got.transient is retryable


class _Reply:
    """本机假模型服务：每个请求都回同一个状态码与正文（127.0.0.1，不碰外网、不碰真模型）。"""

    def __init__(self, status: int, body: str) -> None:
        import http.server
        import threading

        status_, body_ = status, body.encode("utf-8")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server 的写法
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(status_)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body_)))
                self.end_headers()
                self.wfile.write(body_)

            def log_message(self, *args):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        # 5xx 会自动再试一次（2026-10-16），这里不等那 3 秒
        self.cfg = {"text": {"base_url": f"http://127.0.0.1:{self.srv.server_port}/v1", "model": "m",
                             "api_key": "sk-test"}, "request": {"timeout_s": 10, "server_error_wait_s": 0}}

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


@pytest.mark.parametrize("stream", [False, True], ids=["once", "stream"])
@pytest.mark.parametrize("status, body, retryable", [
    (400, '{"error": {"code": "Arrearage", "message": "Access denied, please make sure your account is in good standing."}}',
     True),
    (400, '{"error": {"code": "data_inspection_failed", "message": "Input data may contain inappropriate content."}}',
     False),
    (413, "", False),
    (503, "", True),
], ids=["arrears", "inspection", "too-big", "server"])
def test_both_raise_sites_carry_retryable_from_the_status_and_the_error_code(monkeypatch, stream, status, body,
                                                                              retryable):
    """非流式与流式两处 raise 都把状态码与正文交给 `_http_retryable`（删掉任何一处的 retryable=，这条就红）。"""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    fake = _Reply(status, body)
    try:
        kw = {"stream_cb": lambda _piece: None} if stream else {}
        with pytest.raises(LlmError) as got:
            llm_client.chat([{"role": "user", "content": "你好"}], cfg=fake.cfg, **kw)
        assert got.value.retryable is retryable
    finally:
        fake.close()
