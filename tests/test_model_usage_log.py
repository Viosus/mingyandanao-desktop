# -*- coding: utf-8 -*-
"""每问一次模型记一行：`bll/ai/model_usage_log`（2026-12-18 省模型钱要拿真账对）。零联网。"""

from __future__ import annotations

import json

from bll.ai import llm_client as c
from bll.ai import model_usage_log as mul
from bll.ai import usage_log

CFG = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen4-max", "api_key": "k"},
       "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen4-vl", "api_key": "k"},
       "request": {"server_error_retries": 0, "server_error_wait_s": 0}}


def _rows():
    path = mul.log_path()
    assert path is not None
    return [json.loads(x) for x in path.read_text(encoding="utf-8-sig").splitlines()]


def _ask_from(module_name: str, func_name: str, fn):
    """在一个「名字叫 bll.xxx」的函数里调 fn，造出调用栈上的 bll 调用方。"""
    ns = {"__name__": module_name, "fn": fn}
    exec(f"def {func_name}():\n    return fn()\n", ns)
    return ns[func_name]()


def test_installed_by_default_and_a_real_call_writes_one_row(monkeypatch):
    assert mul.on_usage in c._USAGE_LISTENERS
    usage = {"prompt_tokens": 1200, "completion_tokens": 30, "prompt_tokens_details": {"cached_tokens": 512}}
    monkeypatch.setattr(c, "_call_once", lambda *a: c.ChatResult(content="回答原文", finish_reason="stop", usage=dict(usage)))
    msgs = [{"role": "user", "content": "提示词原文-客户甲"}]
    _ask_from("bll.formats.ai_form", "_ask", lambda: _ask_from(
        "bll.formats.ai_form", "_ask_both", lambda: c.chat(msgs, cfg=CFG)))
    row = _rows()[-1]
    assert row["谁问的"] == "ai_form._ask_both<ai_form._ask"
    assert row["种类"] == "文字" and row["模型"] == "qwen4-max" and row["结束"] == "stop"
    assert (row["输入token"], row["输出token"], row["命中缓存token"]) == (1200, 30, 512)
    assert isinstance(row["秒"], (int, float)) and row["时间"]
    text = mul.log_path().read_text(encoding="utf-8-sig")
    assert "llm_client" not in row["谁问的"] and "提示词原文" not in text and "回答原文" not in text and "客户甲" not in text


def test_who_asked_keeps_three_layers_and_skips_non_bll():
    got = _ask_from("bll.a.m1", "f1", lambda: _ask_from("bll.a.m2", "f2", lambda: _ask_from(
        "bll.a.m3", "f3", lambda: _ask_from("bll.a.m4", "f4", mul.who_asked))))
    assert got == "m4.f4<m3.f3<m2.f2"
    assert _ask_from("tests.x", "g", mul.who_asked) == ""


def test_vision_error_and_unreported_usage_rows():
    ev = {"kind": "chat", "model": "m", "vision": True, "seconds": 2.0, "usage": {}, "finish": "error",
          "status": 400, "code": "arrearage"}
    mul.on_usage(ev)
    mul.on_usage({**ev, "finish": "stop", "vision": False})
    a, b = _rows()[-2:]
    assert a["种类"] == "看图" and a["状态码"] == 400 and a["错误码"] == "arrearage" and a["用量"] == "平台没报"
    assert b["用量"] == "平台没报" and "输入token" not in b


def test_write_failure_never_raises(monkeypatch):
    def boom(path, row):
        raise OSError("盘满了")

    monkeypatch.setattr(usage_log, "append_row", boom)
    mul.on_usage({"kind": "chat", "model": "m", "vision": False, "seconds": 1, "usage": {}, "finish": "stop"})


def test_no_data_root_means_no_record(monkeypatch):
    monkeypatch.setattr(mul, "log_path", lambda: None)
    mul.on_usage({"kind": "chat", "model": "m", "vision": False, "seconds": 1, "usage": {}, "finish": "stop"})


def test_rotates_like_the_chat_usage_log(monkeypatch):
    monkeypatch.setattr(usage_log, "MAX_BYTES", 50)
    ev = {"kind": "chat", "model": "m", "vision": False, "seconds": 1, "usage": {}, "finish": "stop"}
    mul.on_usage(ev)
    mul.on_usage(ev)
    path = mul.log_path()
    assert path.with_name(path.stem + ".上一份" + path.suffix).is_file()
    assert len(_rows()) >= 1


def test_log_lives_under_the_isolated_data_root():
    from bll.config import data_root

    assert mul.log_path() == data_root() / "logs" / "模型用量记录.log"


def test_threads_do_not_tear_lines():
    import threading

    ev = {"kind": "chat", "model": "m", "vision": False, "seconds": 1, "usage": {"prompt_tokens": 1}, "finish": "stop"}
    ts = [threading.Thread(target=lambda: [mul.on_usage(ev) for _ in range(20)]) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert all(r["输入token"] == 1 for r in _rows() if r.get("输入token") is not None)
