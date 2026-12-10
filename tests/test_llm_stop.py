"""模型调用一秒上下停得下来（2026-10-04 卡顿与瘦身 W15，实测 F6-1 / F7-7）。

原先 `should_stop` 只在流式时「每收一行」查一次：模型看图首字要 35 秒、`request.timeout_s` 是 120 秒，
这段时间里按「停止」或关窗都要干等，关窗等不完就是 0xC0000409 闪退。`bll/ai/llm_client` 现在另起守望线程，
要停就关掉这次请求的 httpx 客户端。

这里用一台**本机的假模型服务**（127.0.0.1 上的 TCP 服务器，只会收请求、迟迟不回）而不是 MockTransport：
MockTransport 的回调是在调用线程上同步跑的，关客户端打断不了它，验不出真正要验的那件事——
真 socket 上卡在等首字时，从另一个线程关客户端能不能当场断开。全程不碰外网、不碰真模型。
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import llm_client  # noqa: E402


class _FakeModel:
    """本机假模型服务。`mode`：
    - "stall"：收下请求，一个字节都不回（等首字那一段）；
    - "partial"：回 200 + 两段 SSE 分片，然后不再回（等下一段那一段）；
    - "sse"：正常回一整段 SSE（`finish` 给 finish_reason）；
    - "json"：正常回一次非流式 JSON；
    - "silent"：收下 TCP 连接后一个字节都不回、也不读——配 https 用，客户端卡在 TLS 握手上。
    """

    def __init__(self, mode: str, finish: str = "stop") -> None:
        self.mode = mode
        self.finish = finish
        self.accepted = 0
        self._release = threading.Event()
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        self._conns: list = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @property
    def cfg(self) -> dict:
        return {"mock": False, "request": {"timeout_s": 30},
                "text": {"base_url": f"http://127.0.0.1:{self.port}/v1", "model": "假模型",
                         "api_key": "sk-test"}}

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            self.accepted += 1
            self._conns.append(conn)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _read_request(self, conn) -> None:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(65536)
            if not chunk:
                return
            data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip())
        while len(body) < length:
            chunk = conn.recv(65536)
            if not chunk:
                return
            body += chunk

    @staticmethod
    def _sse(obj) -> bytes:
        return b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n"

    def _chunk(self, conn, payload: bytes) -> None:
        conn.sendall(b"%x\r\n" % len(payload) + payload + b"\r\n")

    def _handle(self, conn) -> None:
        try:
            if self.mode == "silent":
                # 收下 TCP 连接，TLS 的 ClientHello 一个字不回：客户端卡在握手上（还没「连上」）
                self._release.wait(60)
                return
            self._read_request(conn)
            if self.mode == "stall":
                self._release.wait(60)
                return
            if self.mode == "json":
                body = json.dumps({"choices": [{"message": {"content": "好的"},
                                                "finish_reason": self.finish}]},
                                  ensure_ascii=False).encode("utf-8")
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                             b"Content-Length: %d\r\n\r\n" % len(body) + body)
                return
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                         b"Transfer-Encoding: chunked\r\n\r\n")
            self._chunk(conn, self._sse({"choices": [{"delta": {"content": "第一段"}}]}))
            self._chunk(conn, self._sse({"choices": [{"delta": {"content": "第二段"}}]}))
            if self.mode == "partial":
                self._release.wait(60)
                return
            self._chunk(conn, self._sse({"choices": [{"delta": {}, "finish_reason": self.finish}]}))
            self._chunk(conn, b"data: [DONE]\n\n")
            conn.sendall(b"0\r\n\r\n")
        except OSError:
            pass

    def close(self) -> None:
        self._release.set()
        try:
            self._srv.close()
        except OSError:
            pass
        for c in self._conns:
            try:
                c.close()
            except OSError:
                pass


@pytest.fixture(autouse=True)
def _no_system_proxy(monkeypatch):
    """假模型在本机：别让系统代理（Windows 注册表里的那个，httpx 照 trust_env 会用）把请求转走。
    实见：Win7 那套 Python 3.8 把 https 代理读成 `https://127.0.0.1:7897`，TLS 用例的请求根本到不了假模型。"""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


@pytest.fixture
def server_factory():
    made: list = []

    def make(mode: str, finish: str = "stop") -> _FakeModel:
        srv = _FakeModel(mode, finish)
        made.append(srv)
        return srv

    yield make
    for srv in made:
        srv.close()


def _stop_after(seconds: float):
    t0 = time.monotonic()
    return lambda: time.monotonic() - t0 >= seconds


def _msgs():
    return [{"role": "user", "content": "你好"}]


# ---------------------------------------------------------------- 等首字时按停止

def test_streaming_call_stops_within_a_second_while_waiting_for_the_first_byte(server_factory):
    srv = server_factory("stall")
    pieces: list = []
    t0 = time.monotonic()
    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=pieces.append,
                             should_stop=_stop_after(0.2))
    took = time.monotonic() - t0

    assert result.stopped, result
    assert took < 1.0, f"按停止之后又等了 {took:.2f} 秒（超时线是 30 秒）"
    assert result.content == "" and result.tool_calls == [] and pieces == []


def test_non_streaming_call_stops_within_a_second_too(server_factory):
    """非流式那一次整次等回话，原先 `should_stop` 根本不看。"""
    srv = server_factory("stall")
    t0 = time.monotonic()
    result = llm_client.chat(_msgs(), cfg=srv.cfg, should_stop=_stop_after(0.2))
    took = time.monotonic() - t0

    assert result.stopped, result
    assert took < 1.0, f"按停止之后又等了 {took:.2f} 秒"


def test_stop_while_waiting_for_the_next_chunk_keeps_what_arrived(server_factory):
    """回了两段之后卡住：停下来时已收的两段原样交回，结果是「用户中断」。"""
    srv = server_factory("partial")
    pieces: list = []
    t0 = time.monotonic()
    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=pieces.append,
                             should_stop=_stop_after(0.4))
    took = time.monotonic() - t0

    assert result.stopped and took < 1.2, (result, took)
    assert result.content == "第一段第二段" and pieces == ["第一段", "第二段"]
    assert result.tool_calls == [], "中断时不交半截的工具调用"
    assert not result.truncated


def test_asked_to_stop_before_sending_sends_nothing(server_factory):
    srv = server_factory("stall")
    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=lambda _p: None,
                             should_stop=lambda: True)
    assert result.stopped
    time.sleep(0.1)
    assert srv.accepted == 0, "已经要停了还发了请求"


# ---------------------------------------------------------------- 不停的时候行为不变

def test_a_normal_streaming_reply_is_unchanged(server_factory):
    srv = server_factory("sse")
    pieces: list = []
    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=pieces.append,
                             should_stop=lambda: False)
    assert result.content == "第一段第二段" and result.finish_reason == "stop"
    assert pieces == ["第一段", "第二段"] and not result.stopped


def test_truncation_is_still_reported_as_truncation(server_factory):
    srv = server_factory("sse", finish="length")
    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=lambda _p: None,
                             should_stop=lambda: False)
    assert result.truncated and result.truncated_note and not result.stopped


def test_a_normal_non_streaming_reply_is_unchanged(server_factory):
    srv = server_factory("json")
    for stop in (None, lambda: False):
        result = llm_client.chat(_msgs(), cfg=srv.cfg, should_stop=stop)
        assert result.content == "好的" and result.finish_reason == "stop", result


def test_a_broken_stop_callback_does_not_kill_the_call(server_factory):
    """问「停不停」那个回调自己抛了：按不停算，照常拿到回话。"""
    srv = server_factory("sse")

    def broken():
        raise RuntimeError("boom")

    result = llm_client.chat(_msgs(), cfg=srv.cfg, stream_cb=lambda _p: None, should_stop=broken)
    assert result.content == "第一段第二段" and not result.stopped


@pytest.fixture
def configured_timeout_only(monkeypatch):
    """等多久就照配置里那个 `timeout_s`，不按输入大小放宽（2026-10-26）。

    `model_limits.read_timeout` 对任何输入都在估算上再加 30 秒（2026-10-22），这里配的 0.5 秒于是成了约 30 秒，
    下面两条用例各干等半分钟。它们验的是超时那句话怎么说，放宽本身由 `test_model_limits` 管。"""
    from bll import model_limits

    monkeypatch.setattr(model_limits, "read_timeout", lambda _est, timeout_s, _b=None: float(timeout_s))


def test_a_real_timeout_still_says_how_long_it_waited(server_factory, configured_timeout_only):
    """没人按停止时，超时那句话不变（带秒数、不出英文类名）。"""
    srv = server_factory("stall")
    cfg = srv.cfg
    cfg["request"] = {"timeout_s": 0.5}
    with pytest.raises(llm_client.LlmError) as err:
        llm_client.chat(_msgs(), cfg=cfg, stream_cb=lambda _p: None, should_stop=lambda: False)
    said = str(err.value)
    assert "超时" in said and "Timeout" not in said and "httpx" not in said


# ---------------------------------------------------------------- 还在连的时候按停止（2026-10-04 复核补）

def _https_cfg(srv: _FakeModel, timeout_s: float) -> dict:
    cfg = srv.cfg
    cfg["request"] = {"timeout_s": timeout_s}
    cfg["text"]["base_url"] = f"https://127.0.0.1:{srv.port}/v1"
    return cfg


@pytest.mark.parametrize("streaming", [True, False])
def test_stop_while_the_tls_handshake_hangs(server_factory, streaming):
    """慢网 / 防火墙吞了握手包：还没连上时关客户端什么都关不到，原先要干等到 timeout_s。
    现在发请求那一下在另一条线程上，调用线程要停就当场交回。"""
    srv = server_factory("silent")
    cfg = _https_cfg(srv, 15)
    t0 = time.monotonic()
    result = llm_client.chat(_msgs(), cfg=cfg,
                             stream_cb=(lambda _p: None) if streaming else None,
                             should_stop=_stop_after(0.3))
    took = time.monotonic() - t0
    assert result.stopped, result
    assert took < 1.5, f"握手卡住时按停止又等了 {took:.2f} 秒（超时线 15 秒）"
    assert result.content == "" and result.tool_calls == []


def test_a_hanging_handshake_without_stop_still_times_out_in_chinese(server_factory, configured_timeout_only):
    """没人按停止时握手卡住照旧按超时说人话（发请求挪到别的线程上之后，异常照样交回调用线程）。"""
    srv = server_factory("silent")
    cfg = _https_cfg(srv, 0.5)
    with pytest.raises(llm_client.LlmError) as err:
        llm_client.chat(_msgs(), cfg=cfg, should_stop=lambda: False)
    said = str(err.value)
    assert "超时" in said and "Timeout" not in said and "httpx" not in said
