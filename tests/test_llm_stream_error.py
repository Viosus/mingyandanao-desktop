# -*- coding: utf-8 -*-
"""流里夹着的 `error` 帖要当错误交回（2026-10-25 用户报「生产加工表的 excel 文件转订货明细没能转成」）。

查实：原始表（一箱一行）按只有 9 列的订货明细版式整理时，几行在模型眼里一模一样，qwen3.8-flash（换 max 也一样）在里面
打转，百炼的 JSON 看门把生成中止，在流里发一帖 `data: {"error": {"message": "<400> InternalError.Algo.InvalidParameter:
Model output became abnormal while generating a JSON response for response_format. The generation was aborted…"}}`
然后断流。`_read_stream` 原先只认带 `choices` 的帖，这一帖被跳过，流到此结束、记成「完成=stop」、用量那一帖也没有，
半截正文交回去被说成「模型输出不是 JSON」——中止的真因一个字没上过屏。现在它是 `LlmError`：JSON 被中止的那一种单说一句、
不算一时的；别的照 HTTP 那套说法，5xx 照 `chat` 的自动再试。

用一台本机假模型服务（127.0.0.1）按脚本回流；不碰外网、不碰真模型（同 tests/test_llm_server_retry.py 的写法）。
"""

from __future__ import annotations

import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import llm_client  # noqa: E402
from bll.ai.llm_client import LlmError  # noqa: E402

ABORT_MESSAGE = ("<400> InternalError.Algo.InvalidParameter: Model output became abnormal while generating a JSON "
                 "response for response_format. The generation was aborted because the partial output may be incomplete "
                 "or invalid JSON. Please retry the request or adjust your prompt or JSON schema.")


def _sse(chunks: list[dict], *, done: bool) -> bytes:
    out = b"".join(b"data: " + json.dumps(c, ensure_ascii=False).encode("utf-8") + b"\n\n" for c in chunks)
    return out + (b"data: [DONE]\n\n" if done else b"")


class _Server:
    """`scripts` 一个请求一项：`None` = 正常答完的流；dict = 答了两段之后夹进这一帖 error、随即断流（百炼就是这样）。
    排完了就一直回最后那一项。"""

    def __init__(self, scripts: list) -> None:
        self.scripts = list(scripts)
        self.hits = 0
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server 的写法
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                script = owner.scripts[min(owner.hits, len(owner.scripts) - 1)]
                owner.hits += 1
                head = [{"choices": [{"delta": {"content": '{"headers"'}}]},
                        {"choices": [{"delta": {"content": ': ["a"], "rows": [['}}]}]
                if script is None:
                    body = _sse(head + [{"choices": [{"delta": {"content": '"x"]]}'}, "finish_reason": "stop"}]},
                                        {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 5}}], done=True)
                else:
                    body = _sse(head + [{"error": dict(script), "id": "chatcmpl-x", "request_id": "x"}], done=False)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cfg(self) -> dict:
        return {"mock": False, "request": {"timeout_s": 10, "server_error_wait_s": 0},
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
def server():
    made: list = []

    def make(scripts: list) -> _Server:
        srv = _Server(scripts)
        made.append(srv)
        return srv

    yield make
    for srv in made:
        srv.close()


def _chat(srv: _Server):
    return llm_client.chat([{"role": "user", "content": "整理成表"}], cfg=srv.cfg(), json_mode=True,
                           stream_cb=lambda piece: None)


def test_the_json_abort_is_said_in_chinese_and_not_retried(server):
    srv = server([{"message": ABORT_MESSAGE, "type": "invalid_request_error", "code": "invalid_parameter_error"}])
    with pytest.raises(LlmError) as info:
        _chat(srv)
    assert str(info.value) == llm_client.JSON_ABORTED
    assert info.value.retryable is False and info.value.status == 400
    assert "generation was aborted" in info.value.upstream
    assert srv.hits == 1, "400 不自动再试"


def test_other_in_stream_errors_use_the_http_wording(server):
    srv = server([{"message": "<429> Throttling.RateQuota: Requests rate limit exceeded", "code": "throttling"}])
    with pytest.raises(LlmError) as info:
        _chat(srv)
    assert "繁忙" in str(info.value) and info.value.retryable is True and info.value.status == 429


def test_an_in_stream_5xx_is_retried_like_an_http_5xx(server):
    srv = server([{"message": "<500> InternalError.Algo: An error occurred in model serving", "code": "internal_server_error"},
                  None])
    result = _chat(srv)
    assert result.content == '{"headers": ["a"], "rows": [["x"]]}' and result.finish_reason == "stop"
    assert srv.hits == 2, "流中途报的 5xx 与 HTTP 回的 5xx 一样自动再试一次"


def test_an_error_without_a_status_counts_as_a_server_fault(server):
    srv = server([{"message": "something broke", "code": "unknown"}] * 3)
    with pytest.raises(LlmError) as info:
        _chat(srv)
    assert info.value.status == 500 and info.value.retryable is True and "故障" in str(info.value)


def test_a_normal_stream_is_unchanged(server):
    srv = server([None])
    result = _chat(srv)
    assert result.content == '{"headers": ["a"], "rows": [["x"]]}'
    assert result.finish_reason == "stop" and result.usage.get("completion_tokens") == 5
