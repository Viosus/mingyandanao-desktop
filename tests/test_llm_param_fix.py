# -*- coding: utf-8 -*-
"""模型不认的参数：撞一次 400 就改参数重发、记住（`llm_client._param_fix`，2026-10-24）。

由来：百炼上的 kimi/kimi-k3.1-pro-highspeed 带 `enable_thinking: false` 一律 400，回的那句是
「invalid temperature: only 0.6 is allowed for this model」——温度 0.0 / 0.6 都一样 400，去掉 enable_thinking 就通、温度 0.0 照收。
转格式那一路一律传 `thinking=False`，不学这一手 k3.1 永远用不上（每次都退到备选）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import llm_client as c  # noqa: E402

CFG = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max", "api_key": "k"},
       "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-flash", "api_key": "k"}}
TEMP_400 = '{"error":{"message":"invalid temperature: only 0.6 is allowed for this model","type":"InvalidParameter","code":"InvalidParameter"}}'


@pytest.fixture(autouse=True)
def _fresh():
    c.reset_param_memo()
    yield
    c.reset_param_memo()


def _fake_backend(monkeypatch, *, rejects):
    """假的 `_call_once`：payload 满足 `rejects(payload)` 就回 400，否则回「好」；记下每次发出去的 payload。"""
    sent: list[dict] = []

    def fake(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        sent.append(dict(payload))
        if rejects(payload):
            raise c.LlmError("模型服务未能处理本次请求（400）", status=400, upstream=TEMP_400)
        return c.ChatResult(content="好", finish_reason="stop")

    monkeypatch.setattr(c, "_call_once", fake)
    return sent


def test_a_model_that_rejects_the_thinking_switch_gets_it_dropped_and_remembered(monkeypatch):
    sent = _fake_backend(monkeypatch, rejects=lambda p: "enable_thinking" in p and p["model"].startswith("kimi/"))
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="kimi/kimi-k3.1-pro-highspeed", thinking=False,
                 temperature=0.0)
    assert got.content == "好"
    assert len(sent) == 2 and "enable_thinking" in sent[0] and "enable_thinking" not in sent[1]
    assert sent[1]["temperature"] == 0.0, "那句温度是误导，先去掉 enable_thinking、温度不动"
    # 记住了：同一个模型下一次直接不带，一次就通
    sent.clear()
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="kimi/kimi-k3.1-pro-highspeed", thinking=False)
    assert len(sent) == 1 and "enable_thinking" not in sent[0]
    # 别的模型不受影响
    sent.clear()
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="qwen3.8-max", thinking=False)
    assert len(sent) == 1 and sent[0]["enable_thinking"] is False


def test_a_model_that_really_only_takes_one_temperature_gets_it_pinned(monkeypatch):
    sent = _fake_backend(monkeypatch, rejects=lambda p: p.get("temperature") != 0.6)
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="some/strict", temperature=0.0)
    assert got.content == "好"
    assert [p["temperature"] for p in sent] == [0.0, 0.6]
    sent.clear()
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="some/strict", temperature=0.2)
    assert [p["temperature"] for p in sent] == [0.6], "记住了就直接钉"


def test_an_unrelated_400_is_not_retried(monkeypatch):
    sent: list[dict] = []

    def fake(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        sent.append(dict(payload))
        raise c.LlmError("模型服务未能处理本次请求（400）", status=400,
                         upstream='{"error":{"message":"Range of input length should be [1, 991808]"}}')

    monkeypatch.setattr(c, "_call_once", fake)
    with pytest.raises(c.LlmError):
        c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="qwen3.8-max", thinking=False)
    assert len(sent) == 1 and not c._PARAM_MEMO  # noqa: SLF001


def test_max_tokens_is_sent_explicitly_at_the_service_cap(monkeypatch):
    """不发 max_tokens 时平台按各模型自己的缺省截（deepseek-v4.1-flash 缺省 8192，79 行订货明细的 JSON 被切成半截）；
    现在一律发到服务的上限，调用方在 extra 里明说的照它的。"""
    from bll import model_limits

    sent = _fake_backend(monkeypatch, rejects=lambda p: False)
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="deepseek-v4.1-flash", thinking=False)
    assert sent[0]["max_tokens"] == int(model_limits.load()["service"]["max_output_tokens"]) == 131072
    sent.clear()
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="deepseek-v4.1-flash", thinking=False, extra={"max_tokens": 100})
    assert sent[0]["max_tokens"] == 100


def test_a_model_with_a_smaller_output_cap_teaches_it_once(monkeypatch):
    sent: list[dict] = []

    def fake(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        sent.append(dict(payload))
        if payload.get("max_tokens", 0) > 32768:
            raise c.LlmError("模型服务未能处理本次请求（400）", status=400,
                             upstream='{"error":{"message":"Range of max_tokens should be [1, 32768]"}}')
        return c.ChatResult(content="好", finish_reason="stop")

    monkeypatch.setattr(c, "_call_once", fake)
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="some/small", thinking=False)
    assert got.content == "好" and [p["max_tokens"] for p in sent] == [131072, 32768]
    sent.clear()
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="some/small", thinking=False)
    assert [p["max_tokens"] for p in sent] == [32768], "记住了就直接按它的上限发"


def test_free_tier_exhausted_is_not_called_a_bad_key():
    body = ('{"error":{"message":"Free quota exhausted. To continue accessing the model on a paid basis, please add funds or '
            'disable the \\"use free tier only\\" mode in the management console.","type":"AllocationQuota.FreeTierOnly",'
            '"code":"AllocationQuota.FreeTierOnly"}}')
    said = c._http_error_text(403, body, "deepseek-v4-pro")  # noqa: SLF001
    assert "免费额度" in said and "deepseek-v4-pro" in said and "key" not in said.lower()
    assert c._http_error_text(403, '{"error":{"message":"Invalid API key"}}') == "模型服务拒绝访问（API key 可能失效）"  # noqa: SLF001


def test_a_fix_that_still_fails_is_not_tried_twice(monkeypatch):
    sent = _fake_backend(monkeypatch, rejects=lambda p: True)
    with pytest.raises(c.LlmError):
        c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="kimi/kimi-k3.1-pro-highspeed", thinking=False)
    assert len(sent) == 2, "改一次参数再发一次，还 400 就交出去，不再绕"
