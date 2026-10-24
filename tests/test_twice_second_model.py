"""跑两遍比一比的第二遍换成 kimi-k3（2026-10-24 用户「正式换成kimi吧」，`bll/formats/twice.second_model`）。

第二遍填表、第二遍看图抄字、合议的第二边都用它，只换模型名（百炼上调，base_url 与 key 照 llm.yaml）；
那一段不是百炼、整份 PDF 直发（kimi-k3 不收 file 段，实测 400）照第一遍的模型；它这一次没成，照第一遍的模型重跑那一遍。
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("openpyxl")

from tests.test_format_ai_form import _SOURCE, _content, _payload  # noqa: E402

BAILIAN = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK = "https://api.deepseek.com"


def _png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="PNG")
    return buf.getvalue()


def _cfg(text_url: str = BAILIAN, vision_url: str = BAILIAN) -> dict:
    return {"mock": True,
            "text": {"base_url": text_url, "model": "qwen3.8-max", "api_key": "k"},
            "vision": {"base_url": vision_url, "model": "qwen3.8-flash", "api_key": "k"}}


def test_the_second_model_is_kimi_only_on_bailian():
    from bll.formats import twice

    assert twice.DEFAULTS["second_model"] == "kimi-k3"
    assert twice.second_model(_cfg()) == "kimi-k3"
    assert twice.second_model(_cfg(text_url=DEEPSEEK)) == "", "DeepSeek 直连没有 kimi-k3：照第一遍的模型"
    assert twice.second_model(_cfg(vision_url=DEEPSEEK), vision=True) == ""
    assert twice.second_model(_cfg(vision_url=DEEPSEEK)) == "kimi-k3", "填表看的是 text 段"
    assert twice.second_model(_cfg(), cfg={"twice": {"second_model": ""}}) == "", "留空 = 两遍同一个模型"
    assert twice.second_model(_cfg(), cfg={"twice": {"second_model": "qwen3.8-plus"}}) == "qwen3.8-plus"
    assert twice.second_model(_cfg(text_url="https://dashscope.aliyuncs.com.evil.example/v1")) == ""


def _models(monkeypatch, *, fail_model: str = "", reply=None) -> list:
    """假模型：记下每一次调用（线程、模型名、看没看图）；`fail_model` 那个模型一律报错。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult, LlmError

    calls: list = []
    lock = threading.Lock()

    def fake_chat(messages, **kw):
        model = kw.get("model") or ""
        with lock:
            calls.append((threading.current_thread().name.split("_")[0], model, bool(kw.get("use_vision"))))
        if fail_model and model == fail_model:
            raise LlmError("模型服务未能处理本次请求（400）", retryable=False)
        text = reply(messages, kw) if reply is not None else _payload()
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(text)
        return ChatResult(content=text, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    monkeypatch.setattr(client, "load_llm_config", _cfg)
    return calls


@pytest.mark.twice_pass
def test_the_second_fill_uses_kimi_and_the_first_one_does_not(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    calls = _models(monkeypatch)
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran
    fills = [(th, m) for th, m, vision in calls if not vision]
    assert ("twice", "kimi-k3") in fills
    assert all(m != "kimi-k3" for th, m in fills if th != "twice"), "第一遍照 llm.yaml / formats.yaml 的模型"
    assert form.twice.receipt()["第二遍的模型"] == "kimi-k3"
    assert form.twice.receipt()["第二个模型没成"] == ""


@pytest.mark.twice_pass
def test_kimi_failing_reruns_the_second_fill_on_the_first_model(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    calls = _models(monkeypatch, fail_model="kimi-k3")
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran, "kimi 没成照第一遍的模型重跑，照样比得成"
    second = [m for th, m, _v in calls if th == "twice"]
    assert second[:2] == ["kimi-k3", ""], second
    receipt = form.twice.receipt()
    assert receipt["第二遍的模型"] == "" and "400" in receipt["第二个模型没成"]


@pytest.mark.twice_pass
def test_a_whole_pdf_sent_to_the_model_keeps_the_second_fill_on_the_first_model(monkeypatch):
    """kimi-k3 不收 file 段（2026-10-24 实测百炼回 400），整份 PDF 直发那一支第二遍照第一遍的模型。"""
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    calls = _models(monkeypatch)
    scan = Content(path="扫描.pdf", kind="pdf", fmt="pdf_scan", text="", ok=True, raw_pdf=("扫描.pdf", b"%PDF-1.4"))
    form = fill_doc_form(scan, "contract")
    assert form.ok, form.note
    assert "kimi-k3" not in [m for _th, m, _v in calls]
    assert form.twice.receipt()["第二遍的模型"] == ""


@pytest.mark.twice_pass
def test_the_second_transcription_looks_at_the_picture_with_kimi(monkeypatch):
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    def reply(messages, kw):
        if kw.get("use_vision"):
            return json.dumps({"text": _SOURCE}, ensure_ascii=False)
        return _payload()

    calls = _models(monkeypatch, reply=reply)
    pic = Content(path="a.png", kind="image", fmt="image", text="", ok=True, images=[_png()])
    form = fill_doc_form(pic, "contract")
    assert form.ok, form.note
    looks = [(th, m) for th, m, vision in calls if vision]
    assert ("twice", "kimi-k3") in looks and ("MainThread", "") in looks, looks


@pytest.mark.twice_pass
def test_kimi_failing_to_read_the_picture_reads_it_again_on_the_first_model(monkeypatch):
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    def reply(messages, kw):
        if kw.get("use_vision"):
            return json.dumps({"text": _SOURCE}, ensure_ascii=False)
        return _payload()

    calls = _models(monkeypatch, fail_model="kimi-k3", reply=reply)
    pic = Content(path="a.png", kind="image", fmt="image", text="", ok=True, images=[_png()])
    form = fill_doc_form(pic, "contract")
    assert form.ok and form.twice.ran
    second_looks = [m for th, m, vision in calls if vision and th == "twice"]
    assert second_looks == ["kimi-k3", ""], second_looks


def test_the_vote_asks_the_second_side_with_kimi_and_falls_back(monkeypatch):
    from bll.formats import twice, twice_vote

    seen: list = []

    def fake_ask(text, *, llm_cfg, model, thinking, should_stop):
        seen.append((threading.current_thread().name.split("_")[0], model))
        return None if model == "kimi-k3" and fail["on"] else {"answers": []}

    fail = {"on": False}
    monkeypatch.setattr(twice_vote, "_ask", fake_ask)
    res = twice.compare({"customer": "肖文"}, {"customer": "昆山越翔"}, header={"customer": "需方"},
                        source_text="需方：昆山越翔", cfg=None)
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b="kimi-k3", cfg=None)
    assert ("twice", "kimi-k3") in seen and ("MainThread", "qwen3.8-max") in seen
    assert report.model_b == "kimi-k3" and report.model_b_fallback is False
    seen.clear()
    fail["on"] = True
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b="kimi-k3", cfg=None)
    assert [m for th, m in seen if th == "twice"] == ["kimi-k3", "qwen3.8-max"]
    assert report.model_b_fallback is True and res.vote["第二个模型没回来"] is True
