"""模型服务回 5xx 时自动再试（2026-10-16 用户报整理页「模型服务暂时故障」）。

那一次是百炼回的 HTTP 500「InternalError.Algo … Please try again later」，人手在整理页再点一次就过了。
`llm_client.chat` 现在遇到 5xx 隔几秒自动再试（`request.server_error_retries` / `server_error_wait_s`，
缺省 1 次 / 3 秒）；别的状态码（400 / 401 / 429…）照旧当场交回；等着再试时按停止照样一秒内停下。

用一台本机假模型服务（127.0.0.1），按事先排好的状态码一个个回；不碰外网、不碰真模型。
"""

from __future__ import annotations

import http.server
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import llm_client  # noqa: E402
from bll.ai.llm_client import LlmError  # noqa: E402

_ERR_500 = ('{"error":{"message":"<500> InternalError.Algo: An error occurred in model serving, error message is: '
            '[An internal error occurred while processing the request. Please try again later.]",'
            '"type":"internal_server_error","code":"internal_server_error"}}')


class _Scripted:
    """按 `statuses` 一个个回：非 200 回 `_ERR_500` 那样的正文；200 按请求要不要流式回 SSE 或 JSON。
    排完了就一直回最后那一个。"""

    def __init__(self, statuses: list[int]) -> None:
        self.statuses = list(statuses)
        self.hits = 0
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server 的写法
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                stream = bool(json.loads(body or b"{}").get("stream"))
                i = owner.hits
                owner.hits += 1
                status = owner.statuses[min(i, len(owner.statuses) - 1)]
                if status != 200:
                    out, ctype = _ERR_500.encode("utf-8"), "application/json"
                elif stream:
                    chunks = [{"choices": [{"delta": {"content": "第一段"}}]},
                              {"choices": [{"delta": {"content": "第二段"}}]},
                              {"choices": [{"delta": {}, "finish_reason": "stop"}]}]
                    out = b"".join(b"data: " + json.dumps(c, ensure_ascii=False).encode("utf-8") + b"\n\n"
                                   for c in chunks) + b"data: [DONE]\n\n"
                    ctype = "text/event-stream"
                else:
                    out = json.dumps({"choices": [{"message": {"content": "好的"}, "finish_reason": "stop"}]},
                                     ensure_ascii=False).encode("utf-8")
                    ctype = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cfg(self, **request) -> dict:
        req = {"timeout_s": 10, "server_error_wait_s": 0}
        req.update(request)
        return {"mock": False, "request": req,
                "text": {"base_url": f"http://127.0.0.1:{self.srv.server_port}/v1", "model": "假模型",
                         "api_key": "sk-test"}}

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture(autouse=True)
def _no_system_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


@pytest.fixture
def scripted():
    made: list = []

    def make(statuses: list[int]) -> _Scripted:
        srv = _Scripted(statuses)
        made.append(srv)
        return srv

    yield make
    for srv in made:
        srv.close()


def _msgs():
    return [{"role": "user", "content": "你好"}]


@pytest.mark.parametrize("stream", [False, True], ids=["once", "stream"])
def test_one_500_then_ok_comes_back_as_a_normal_reply(scripted, stream):
    srv = scripted([500, 200])
    pieces: list = []
    kw = {"stream_cb": pieces.append} if stream else {}
    result = llm_client.chat(_msgs(), cfg=srv.cfg(), **kw)
    assert srv.hits == 2
    if stream:
        assert result.content == "第一段第二段" and pieces == ["第一段", "第二段"], "内容只交了一遍"
    else:
        assert result.content == "好的"
    assert result.finish_reason == "stop" and not result.stopped


@pytest.mark.parametrize("stream", [False, True], ids=["once", "stream"])
def test_a_500_that_keeps_coming_back_is_still_said_in_chinese(scripted, stream):
    srv = scripted([500])
    kw = {"stream_cb": lambda _p: None} if stream else {}
    with pytest.raises(LlmError) as err:
        llm_client.chat(_msgs(), cfg=srv.cfg(), **kw)
    assert srv.hits == 2, "缺省只再试一次"
    assert str(err.value) == "模型服务暂时故障" and err.value.status == 500 and err.value.retryable


@pytest.mark.parametrize("status", [400, 401, 403, 413, 429])
def test_other_failures_are_not_resent(scripted, status):
    srv = scripted([status, 200])
    with pytest.raises(LlmError) as err:
        llm_client.chat(_msgs(), cfg=srv.cfg(), stream_cb=lambda _p: None)
    assert srv.hits == 1 and err.value.status == status


def test_the_number_of_retries_comes_from_the_config(scripted):
    srv = scripted([502, 503, 500, 200])
    result = llm_client.chat(_msgs(), cfg=srv.cfg(server_error_retries=3), stream_cb=lambda _p: None)
    assert srv.hits == 4 and result.content == "第一段第二段"

    srv0 = scripted([500, 200])
    with pytest.raises(LlmError):
        llm_client.chat(_msgs(), cfg=srv0.cfg(server_error_retries=0), stream_cb=lambda _p: None)
    assert srv0.hits == 1, "配 0 就不再试"


def test_stop_while_waiting_to_retry_stops_within_a_second(scripted):
    srv = scripted([500, 200])
    t0 = time.monotonic()
    result = llm_client.chat(_msgs(), cfg=srv.cfg(server_error_wait_s=20), stream_cb=lambda _p: None,
                             should_stop=lambda: time.monotonic() - t0 >= 0.3)
    took = time.monotonic() - t0
    assert result.stopped and result.content == ""
    assert took < 1.5, f"等着再试时按停止又等了 {took:.2f} 秒"
    assert srv.hits == 1, "停下来之后不许再发"


def test_the_retry_settings_are_read_safely():
    read = llm_client._server_retry
    assert read({}) == (1, 3.0)
    assert read({"request": None}) == (1, 3.0)
    assert read({"request": {"server_error_retries": 2, "server_error_wait_s": 5}}) == (2, 5.0)
    assert read({"request": {"server_error_retries": 99, "server_error_wait_s": 1e9}}) == (3, 30.0)
    assert read({"request": {"server_error_retries": -1, "server_error_wait_s": -4}}) == (0, 0.0)
    assert read({"request": {"server_error_retries": "多", "server_error_wait_s": float("nan")}}) == (1, 3.0)
    assert read({"request": {"server_error_retries": True}}) == (1, 3.0)
    assert llm_client.SERVER_RETRY_DEFAULTS == {"server_error_retries": 1, "server_error_wait_s": 3.0}


def test_the_template_says_the_same_numbers_as_the_code():
    """模板里写的两格与代码层缺省一样（llm.yaml 是服务器整份下发的，下发的那份多半没写，靠代码那一份）。"""
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "llm.example.yaml").read_text(encoding="utf-8"))
    req = tpl["request"]
    assert "max_retries" not in req
    assert {k: float(req[k]) for k in llm_client.SERVER_RETRY_DEFAULTS} == {
        k: float(v) for k, v in llm_client.SERVER_RETRY_DEFAULTS.items()}
