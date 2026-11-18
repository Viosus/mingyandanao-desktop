# -*- coding: utf-8 -*-
"""换 qwen4-max：要 JSON 时不发 json_object，顶层交回数组时不拿第一项顶上（2026-11-17）。

由来：销售仓实测 qwen4-max 关着思考链、带 `response_format: json_object` 时常交回顶层数组、键名自改
（复盘管线 10 次 7 次不是对象，实时分析 3 次全是数组）；不带 json_object 照样关思考链 10 次全对。
电脑版 15 处 `json_mode=True` 几乎全是关着思考链的；而 `extract_json_object` 原先遇到顶层数组会交回数组里第一个对象——
不报错，拿内层第一项当整份结果，键对不上的那一路就静默变空。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import model_limits  # noqa: E402
from bll.ai import llm_client as c  # noqa: E402

CFG = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen4-max", "api_key": "k"},
       "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-flash", "api_key": "k"}}


@pytest.fixture(autouse=True)
def _fresh():
    c.reset_param_memo()
    yield
    c.reset_param_memo()


def _capture(monkeypatch) -> list[dict]:
    sent: list[dict] = []

    def fake(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        sent.append(dict(payload))
        return c.ChatResult(content='{"ok": 1}', finish_reason="stop")

    monkeypatch.setattr(c, "_call_once", fake)
    return sent


@pytest.mark.parametrize("model, ok", [("qwen4-max", False), ("QWEN4-Max", False), (" qwen4-max ", False),
                                       ("qwen3.8-max", True), ("qwen3.8-flash", True), ("kimi-k3", True), ("", True)])
def test_which_models_get_json_object(model, ok):
    assert model_limits.json_object_ok(model) is ok


def test_the_template_and_the_code_default_agree():
    from bll import config

    tpl = config.load_template_yaml("model_limits") or {}
    assert tpl.get("protocol") == model_limits.PROTOCOL


def test_a_data_disk_copy_can_turn_it_back_on(monkeypatch):
    from bll import config

    monkeypatch.setattr(config, "load_model_limits_config", lambda: {"protocol": {"json_object_off": []}})
    assert model_limits.json_object_ok("qwen4-max") is True
    monkeypatch.setattr(config, "load_model_limits_config", lambda: {"protocol": {"json_object_off": "qwen4"}})
    assert model_limits.json_object_ok("qwen4-max") is False, "写坏了（不是清单）就照代码缺省"


def test_chat_leaves_json_object_out_for_qwen4_and_keeps_it_for_qwen3_8(monkeypatch):
    sent = _capture(monkeypatch)
    old = {"text": dict(CFG["text"], model="qwen3.8-max"), "vision": dict(CFG["vision"])}
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, json_mode=True, thinking=False)
    c.chat([{"role": "user", "content": "x"}], cfg=old, json_mode=True, thinking=False)
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, use_vision=True, json_mode=True)
    assert "response_format" not in sent[0]
    assert sent[1]["response_format"] == {"type": "json_object"}
    assert sent[2]["response_format"] == {"type": "json_object"} and sent[2]["model"] == "qwen3.8-flash"
    assert all(p["enable_thinking"] is False for p in sent[:2])


def test_a_retired_model_name_in_a_slot_follows_the_segment(monkeypatch):
    """装机那天冻进安装目录的老配置（ai_routing 的 fast_model、formats 的 model.text、inbox 的 ai.model 写着 qwen3.8-flash）
    升级不覆盖：这些「换模型名」的格子写着退役名时，用那一段自己的模型。"""
    sent = _capture(monkeypatch)
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="qwen3.8-flash")
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="QWEN3.8-MAX")
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="kimi-k3")
    assert [p["model"] for p in sent] == ["qwen4-max", "qwen4-max", "kimi-k3"]


def test_a_segment_still_on_a_retired_name_is_used_as_is(monkeypatch):
    """llm.yaml 那一段本身写着的照用（服务器下发）；看图认不出时换文本段那个模型再认（`pdf_excel_scan.strong_model`）也不换。"""
    sent = _capture(monkeypatch)
    old = {"text": dict(CFG["text"], model="qwen3.8-max"), "vision": dict(CFG["vision"])}
    c.chat([{"role": "user", "content": "x"}], cfg=old)
    c.chat([{"role": "user", "content": "x"}], cfg=old, use_vision=True, model="qwen3.8-max")
    c.chat([{"role": "user", "content": "x"}], cfg=old, use_vision=True)
    assert [p["model"] for p in sent] == ["qwen3.8-max", "qwen3.8-max", "qwen3.8-flash"]


def test_retirement_can_be_turned_off_on_the_data_disk(monkeypatch):
    from bll import config

    monkeypatch.setattr(config, "load_model_limits_config", lambda: {"protocol": {"retired_models": []}})
    sent = _capture(monkeypatch)
    c.chat([{"role": "user", "content": "x"}], cfg=CFG, model="qwen3.8-flash")
    assert sent[0]["model"] == "qwen3.8-flash"


@pytest.mark.parametrize("text", [
    '[{"name": "a", "quote": "x"}, {"name": "b", "quote": "y"}]',
    '```json\n[{"name": "a"}, {"name": "b"}]\n```',
    '结果如下：\n[{"name": "a"}, {"name": "b"}]',
])
def test_a_top_level_array_of_several_objects_is_not_taken_for_the_answer(text):
    assert c.extract_json_object(text) is None


@pytest.mark.parametrize("text, want", [
    ('[{"items": [1, 2]}]', {"items": [1, 2]}),
    ('{"items": [{"a": 1}, {"a": 2}]}', {"items": [{"a": 1}, {"a": 2}]}),
    ('```json\n{"t": ["一", "二"]}\n```', {"t": ["一", "二"]}),
    ('好的：{"a": 1} 以上', {"a": 1}),
    ('[说明] {"a": 1}', {"a": 1}),
    ('[1] {"a": 1}', {"a": 1}),
])
def test_ordinary_replies_read_as_before(text, want):
    assert c.extract_json_object(text) == want


def test_raw_tabs_and_newlines_inside_strings_are_read():
    """不发 json_object 之后 qwen4-max 把料单原文的制表符原样抄进 quote（2026-11-17 冠鲁料单实见，整份 75 行读不成）。"""
    reply = '{"items": [{"key": "sizes", "value": "1736×4653.8", "quote": "BL-101\t8超白\t1736\t4653.8\t1"}],\n"note": "两行\n说明"}'
    got = c.extract_json_object(reply)
    assert got is not None and got["items"][0]["quote"] == "BL-101\t8超白\t1736\t4653.8\t1"
    assert c.extract_json_object('好的：' + reply) == got, "前面带一句话、走平衡扫描那一路也一样"


def test_tool_arguments_with_raw_control_characters_are_read():
    """工具调用的参数也是模型写的，同样不经 json_object 转义。"""
    import json

    from bll.ai import chat_service

    src = open(chat_service.__file__, encoding="utf-8").read()
    assert "json.loads(arguments)" not in src and "json.loads(call.arguments)" not in src
    assert json.loads('{"cells": "A1\t值"}', strict=False) == {"cells": "A1\t值"}


def _reply(monkeypatch, content: str, finish: str = "stop") -> list[dict]:
    sent: list[dict] = []

    def fake(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        sent.append(dict(payload))
        return c.ChatResult(content=content, finish_reason=finish)

    monkeypatch.setattr(c, "_call_once", fake)
    return sent


def test_a_reply_missing_only_its_last_brace_is_closed(monkeypatch):
    """销售仓真跑：qwen4-max 不带 json_object 时纪要那一路 6 遍里 1 遍末尾少了最后一个「}」，前面一个字不缺。"""
    _reply(monkeypatch, '{"summary": "好", "points": [{"a": 1}, {"a": 2}]')
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, json_mode=True, thinking=False)
    assert c.extract_json_object(got.content) == {"summary": "好", "points": [{"a": 1}, {"a": 2}]}


@pytest.mark.parametrize("content, finish", [
    ('{"points": [{"a": 1}, {"a": 2}]', "length"),          # 被截断的：补齐会把半截当整份
    ('{"points": [{"a": 1}, {"a": 2}],', "stop"),            # 停在逗号上：后面还有东西没写
    ('{"points": [{"a": 1}, {"a": "半句', "stop"),           # 停在字符串中间
    ('{"points": [{"a": 1}}', "stop"),                       # 括号对不上
])
def test_replies_that_are_not_just_missing_a_brace_are_left_alone(monkeypatch, content, finish):
    _reply(monkeypatch, content, finish)
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, json_mode=True, thinking=False)
    assert got.content == content


def test_the_tail_is_not_touched_when_json_object_was_sent(monkeypatch):
    content = '{"points": [{"a": 1}]'
    _reply(monkeypatch, content)
    got = c.chat([{"role": "user", "content": "x"}], cfg=CFG, json_mode=True, model="kimi-k3")
    assert got.content == content


def test_a_list_of_strings_still_reaches_the_line_reader():
    """照原样排版逐行认字那一问交成一串字时，自己另读（`pdf_excel_scan._json_list`）——这一处不能被挡住。"""
    from bll.formats import pdf_excel_scan

    reply = '["第一行", "第二行"]'
    assert c.extract_json_object(reply) is None
    assert pdf_excel_scan._json_list(reply) == ["第一行", "第二行"]
