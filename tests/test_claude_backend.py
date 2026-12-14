"""`tools/claude_backend.py`：黄金集「和最强模型对照」那一层的翻译与闸门（零联网，SDK 的客户端换成假的）。

- 请求：整理那条路发给百炼的一份（文字、图片 data URI、整份 PDF 的 file 段）照先后翻成 Anthropic 的内容块；
  不带温度、不带 thinking，深浅只走 effort，带上拒答换模型的开关；工具调用与认不出的内容段停下说清，不悄悄丢。
- 图：不收的格式、过大、边太长的缩成 JPEG。
- 回答：文字连起来；中途拒答换了模型的只取接手那一段；用量照百炼那几个键记；拒答记类别。
- 闸门：清单不在黄金集里、或有一组仿制没人核过，`run_compare_groups --claude` 父进程与子进程都不发。
"""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import claude_backend as cb  # noqa: E402
import run_compare_groups as rcg  # noqa: E402

import bll.ai.llm_client as llm  # noqa: E402


def _png(size=(4, 3), fmt="PNG") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buf, format=fmt)
    return buf.getvalue()


def _uri(raw: bytes, kind: str) -> str:
    return f"data:{kind};base64," + base64.b64encode(raw).decode("ascii")


def test_request_keeps_order_and_drops_bailian_knobs():
    pdf = b"%PDF-1.4 fake"
    payload = {"model": "qwen4-max", "temperature": 0.1, "enable_thinking": False, "stream": True,
               "response_format": {"type": "json_object"},
               "messages": [{"role": "system", "content": "你是抄单的"},
                            {"role": "user", "content": [
                                {"type": "text", "text": "看这张"},
                                {"type": "image_url", "image_url": {"url": _uri(_png(), "image/png")}},
                                {"type": "file", "file": {"filename": "a.pdf", "file_data": _uri(pdf, "application/pdf")}},
                                {"type": "text", "text": ""}]}]}
    req = cb.to_request(payload, llm.LlmError)
    assert req["model"] == cb.MODEL and req["output_config"] == {"effort": cb.EFFORT}
    assert req["betas"] == [cb.FALLBACK_BETA] and req["fallbacks"] == "default"
    for gone in ("temperature", "thinking", "enable_thinking", "response_format", "stream"):
        assert gone not in req
    assert req["system"] == "你是抄单的"
    blocks = req["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["text", "image", "document"]        # 空文字段不发
    assert blocks[1]["source"]["media_type"] == "image/png"
    assert base64.b64decode(blocks[2]["source"]["data"]) == pdf


@pytest.mark.parametrize("payload, said", [
    ({"tools": [{"type": "function"}], "messages": []}, "工具"),
    ({"messages": [{"role": "user", "content": [{"type": "input_audio"}]}]}, "内容段"),
    ({"messages": [{"role": "user", "content": [{"type": "file", "file": {"file_data": _uri(b"x", "text/csv")}}]}]},
     "text/csv"),
    ({"messages": [{"role": "tool", "content": "x"}]}, "消息"),
], ids=["工具", "认不出的段", "不是PDF的文件", "认不出的角色"])
def test_what_it_cannot_carry_stops_instead_of_dropping(payload, said):
    with pytest.raises(llm.LlmError) as got:
        cb.to_request(payload, llm.LlmError)
    assert said in str(got.value) and got.value.retryable is False


def test_images_claude_does_not_take_are_shrunk_to_jpeg(monkeypatch):
    bmp = cb._image_block(_uri(_png(fmt="BMP"), "image/bmp"))       # noqa: SLF001
    assert bmp["source"]["media_type"] == "image/jpeg"
    monkeypatch.setattr(cb, "IMAGE_MAX_EDGE", 2)
    wide = cb._image_block(_uri(_png((9, 3)), "image/png"))         # noqa: SLF001
    from PIL import Image

    assert wide["source"]["media_type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(base64.b64decode(wide["source"]["data"]))).size) <= 2
    small = cb._image_block(_uri(_png(), "image/png"))             # noqa: SLF001
    assert small["source"]["media_type"] == "image/jpeg"            # 边仍超 2：照缩
    monkeypatch.setattr(cb, "IMAGE_MAX_EDGE", 7680)
    keep = cb._image_block(_uri(_png(), "image/png"))               # noqa: SLF001
    assert keep["source"]["media_type"] == "image/png"


def _usage(**kw):
    base = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 3,
            "iterations": None}
    return NS(**{**base, **kw})


def test_result_maps_text_usage_and_stop():
    msg = NS(content=[NS(type="thinking", thinking=""), NS(type="text", text='{"a":'), NS(type="text", text=" 1}")],
             stop_reason="end_turn", usage=_usage(), model=cb.MODEL, stop_details=None)
    got = cb.to_result(msg, llm.ChatResult)
    assert got.content == '{"a": 1}' and got.finish_reason == "stop"
    assert got.usage["prompt_tokens"] == 108 and got.usage["completion_tokens"] == 20
    assert got.usage["prompt_tokens_details"] == {"cached_tokens": 5} and got.usage["model"] == cb.MODEL
    assert "fallback" not in got.usage and "refusal" not in got.usage
    cut = NS(content=[NS(type="text", text="{")], stop_reason="max_tokens", usage=_usage(), model=cb.MODEL,
             stop_details=None)
    assert cb.to_result(cut, llm.ChatResult).finish_reason == "length"


def test_mid_stream_fallback_keeps_only_the_serving_models_text():
    msg = NS(content=[NS(type="text", text='{"rows": ['), NS(type="fallback"), NS(type="text", text='{"rows": []}')],
             stop_reason="end_turn", model="claude-opus-5-5", stop_details=None,
             usage=_usage(iterations=[NS(type="message", model=cb.MODEL),
                                      NS(type="fallback_message", model="claude-opus-5-5")]))
    got = cb.to_result(msg, llm.ChatResult)
    assert json.loads(got.content) == {"rows": []}
    assert got.usage["fallback"] == "claude-opus-5-5"


def test_refusal_is_recorded_with_its_category():
    msg = NS(content=[], stop_reason="refusal", usage=_usage(), model=cb.MODEL,
             stop_details=NS(category="general_harms"))
    got = cb.to_result(msg, llm.ChatResult)
    assert got.finish_reason == "refusal" and got.usage["refusal"] == "general_harms" and got.content == ""


class _Stream:
    def __init__(self, pieces, final):
        self.text_stream, self._final = pieces, final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._final


def _client(stream=None, error=None):
    sent = []

    def make(**req):
        sent.append(req)
        if error is not None:
            raise error
        return stream

    return NS(beta=NS(messages=NS(stream=make))), sent


def _payload():
    return {"model": cb.MODEL, "messages": [{"role": "user", "content": "抄"}]}


def test_installed_call_streams_pieces_and_returns_chat_result(monkeypatch):
    pytest.importorskip("anthropic")      # 只装在开发机的 .venv 里（不随包、Win7 那套没有）
    final = NS(content=[NS(type="text", text="好的")], stop_reason="end_turn", usage=_usage(), model=cb.MODEL,
               stop_details=None)
    client, sent = _client(_Stream(["好", "的"], final))
    cb.install(client, patch=monkeypatch.setattr)
    pieces: list[str] = []
    got = llm._call_once("https://x", "k", _payload(), 30, False, pieces.append, None)   # noqa: SLF001
    assert got.content == "好的" and pieces == ["好", "的"]
    assert sent[0]["model"] == cb.MODEL and sent[0]["messages"][0]["content"] == [{"type": "text", "text": "抄"}]
    stopped = llm._call_once("https://x", "k", _payload(), 30, False, None, lambda: True)  # noqa: SLF001
    assert stopped.finish_reason == "stopped"


@pytest.mark.parametrize("status, again", [(429, True), (529, True), (400, False)], ids=["限流", "过载", "参数"])
def test_installed_call_turns_sdk_errors_into_llm_errors(monkeypatch, status, again):
    anthropic = pytest.importorskip("anthropic")
    import httpx

    resp = httpx.Response(status, request=httpx.Request("POST", "https://api.example.invalid/v1/messages"))
    client, _sent = _client(error=anthropic.APIStatusError("上游原文", response=resp, body=None))
    cb.install(client, patch=monkeypatch.setattr)
    with pytest.raises(llm.LlmError) as got:
        llm._call_once("https://x", "k", _payload(), 30, False, None, None)               # noqa: SLF001
    assert got.value.status == status and got.value.retryable is again


def test_client_key_comes_from_the_data_disk_file(monkeypatch, tmp_path):
    pytest.importorskip("anthropic")
    import bll.config as cfg

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / cb.CRED_FILE).write_text("api_key: sk-ant-test-only\n", encoding="utf-8")
    monkeypatch.setattr(cfg, "data_root", lambda: tmp_path)
    assert cb.make_client().api_key == "sk-ant-test-only"


def _groups_file(folder: Path, checked: bool, *, materials: str = "本厂资料", materials_checked: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "清单.json"
    top = {"本厂资料": materials, "本厂资料核过": materials_checked} if materials else {}
    f.write_text(json.dumps({**top, "groups": {"ga": {"name": "甲", "inputs": ["a.xlsx"], "仿制核过": checked}}},
                            ensure_ascii=False), encoding="utf-8")
    return f


def test_golden_gate(tmp_path):
    golden = tmp_path / "黄金集"
    outside = _groups_file(tmp_path / "比对组", True)
    assert "只许跑黄金集" in cb.golden_only(outside, golden, rcg.load_groups(outside))
    for f, said in ((_groups_file(golden, False), "ga"),
                    (_groups_file(golden / "a", True, materials=""), "本厂资料"),                  # 照真的那一套
                    (_groups_file(golden / "b", True, materials="../../比对组"), "本厂资料"),      # 指到黄金集外头
                    (_groups_file(golden / "c", True, materials_checked=False), "本厂资料")):
        assert said in cb.golden_only(f, golden, rcg.load_groups(f)), f
    raw = rcg.load_groups(_groups_file(golden / "d", True))
    raw["ga"]["仿制核过"] = "true"                                                                # 只认真的 true
    assert "ga" in cb.golden_only(golden / "d" / "清单.json", golden, raw)
    ok = _groups_file(golden / "e", True)
    assert cb.golden_only(ok, golden, rcg.load_groups(ok)) == ""


@pytest.mark.parametrize("checked, where", [(True, "比对组"), (False, "黄金集")], ids=["清单不在黄金集", "没核过"])
def test_runner_refuses_before_sending_in_parent_and_child(monkeypatch, tmp_path, checked, where):
    monkeypatch.setattr(rcg, "GOLDEN_DIR", tmp_path / "黄金集")
    f = _groups_file(tmp_path / where, checked)

    def boom(*_a, **_k):
        raise AssertionError("不该开跑")

    monkeypatch.setattr(rcg, "run_child", boom)
    monkeypatch.setattr(rcg, "run_round", boom)
    assert rcg.main(["--groups-file", str(f), "--claude", "--once"]) == 2
    assert rcg.main(["--child", "ga", "--out", str(tmp_path / "out"), "--groups-file", str(f), "--claude"]) == 2


def test_a_golden_list_carries_its_own_inputs_and_materials(tmp_path):
    f = _groups_file(tmp_path / "黄金集", True)
    spec = rcg.load_groups(f)["ga"]
    assert rcg.input_dir(spec) == tmp_path / "黄金集"
    assert rcg.input_dir({"inputs": []}) == rcg.GROUP_DIR
    with pytest.raises(SystemExit, match="company.yaml"):          # 写了本厂资料却缺：停下，不退回真的那一套
        rcg.golden_materials(spec)
    (tmp_path / "黄金集" / "本厂资料").mkdir()
    for name in ("company.yaml", "pages.json"):
        (tmp_path / "黄金集" / "本厂资料" / name).write_text("{}", encoding="utf-8")
    company, pages, label = rcg.golden_materials(spec)
    assert company.parent == pages.parent == tmp_path / "黄金集" / "本厂资料" and label
    assert rcg.golden_materials({"inputs": []}) is None
