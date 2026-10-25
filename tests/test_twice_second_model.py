"""跑两遍比一比的第二遍换成 kimi（2026-10-24 用户「正式换成kimi吧」，`bll/formats/twice.second_models`）。

缺省 `second_model` = kimi-k3、`second_model_fallback` 空（10-24 晚曾按用户「全换成 kimi/kimi-k3.1-pro-highspeed」改成 k3.1 + 备选 kimi-k3，
10-25 对比之后用户「回退到 k3，先不用 k3.1」）。链路留着：第二遍填表、第二遍看图抄字、合议的第二边按先后试 `second_model` 与
`second_model_fallback`，只换模型名（百炼上调，base_url 与 key 照 llm.yaml）；那一段不是百炼、整份 PDF 直发（kimi 不收 file 段，实测 400）
照第一遍的模型；第一个没开通（百炼回「product is not activated」）、没成就试备选，备选也没成照第一遍的模型重跑那一遍；
模型服务说没开通 / 没有这个模型的记成本次运行里不可用，不再每次白撞。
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
NEW = "kimi/kimi-k3.1-pro-highspeed"
OLD = "kimi-k3"


@pytest.fixture(autouse=True)
def _fresh_unavailable():
    from bll.formats import twice

    twice.reset_unavailable()
    yield
    twice.reset_unavailable()


@pytest.fixture
def chain(monkeypatch):
    """把配置摆成「先 k3.1、再 kimi-k3」那一套（10-24 晚那一版），专门测按先后试的链路。
    改 `settings` 而不是 `DEFAULTS`：随包模板里写着的值会盖过 DEFAULTS。调用方自己给了 twice 段的照它的。"""
    from bll.formats import twice

    real = twice.settings

    def patched(cfg=None):
        out = real(cfg)
        if not (isinstance(cfg, dict) and "twice" in cfg):
            out["second_model"], out["second_model_fallback"] = NEW, OLD
        return out

    monkeypatch.setattr(twice, "settings", patched)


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


def test_the_default_second_model_is_kimi_k3_only_on_bailian():
    from bll.formats import twice

    assert twice.DEFAULTS["second_model"] == OLD and twice.DEFAULTS["second_model_fallback"] == ""
    assert twice.second_models(_cfg()) == [OLD]
    assert twice.second_model(_cfg()) == OLD
    assert twice.second_models(_cfg(text_url=DEEPSEEK)) == [], "DeepSeek 直连没有 kimi：照第一遍的模型"
    assert twice.second_models(_cfg(vision_url=DEEPSEEK), vision=True) == []
    assert twice.second_models(_cfg(vision_url=DEEPSEEK)) == [OLD], "填表看的是 text 段"
    assert twice.second_models(_cfg(), cfg={"twice": {"second_model": ""}}) == [], "留空 = 两遍同一个模型"
    assert twice.second_models(_cfg(), cfg={"twice": {"second_model": NEW, "second_model_fallback": OLD}}) == [NEW, OLD]
    assert twice.second_models(_cfg(), cfg={"twice": {"second_model": OLD, "second_model_fallback": OLD}}) == [OLD], "一样的名字只列一次"
    assert twice.second_models(_cfg(text_url="https://dashscope.aliyuncs.com.evil.example/v1")) == []


def test_a_model_the_service_says_is_not_activated_is_skipped_for_the_rest_of_the_run(chain):
    from bll.ai.llm_client import MODEL_NOT_ACTIVATED, MODEL_NOT_FOUND
    from bll.formats import twice

    assert twice.mark_unavailable(NEW, f"{MODEL_NOT_ACTIVATED}（{NEW}，400）")
    assert twice.second_models(_cfg()) == [OLD]
    assert twice.second_model(_cfg()) == OLD
    # 限流、超时、截断、没按格式回答都是一时的，不记
    assert not twice.mark_unavailable(OLD, "模型服务当前繁忙（调用太频繁）")
    assert not twice.mark_unavailable(OLD, "模型这次没有按格式回答。")
    assert twice.second_models(_cfg()) == [OLD]
    assert twice.mark_unavailable(OLD, f"{MODEL_NOT_FOUND}（{OLD}，404）")
    assert twice.second_models(_cfg()) == []
    twice.reset_unavailable()
    assert twice.second_models(_cfg()) == [NEW, OLD]


def test_the_service_saying_not_activated_becomes_a_plain_sentence():
    from bll.ai import llm_client as c

    body = ('{"error":{"message":"The product is not activated, please confirm that you have activated products '
            'and try again after activation.","type":"invalid_request_error","code":"invalid_parameter_error"}}')
    said = c._http_error_text(400, body, NEW)  # noqa: SLF001
    assert said.startswith(c.MODEL_NOT_ACTIVATED) and NEW in said and "400" in said
    assert c._http_error_text(404, '{"error":{"message":"The model `x` does not exist"}}', "x").startswith(c.MODEL_NOT_FOUND)  # noqa: SLF001
    # 别的 400 照旧那一句
    assert c._http_error_text(400, '{"error":{"message":"Range of input length should be [1, 991808]"}}', NEW) \
        == "模型服务未能处理本次请求（400）"  # noqa: SLF001
    assert c._http_error_text(500, body, NEW) == "模型服务暂时故障"  # noqa: SLF001


def _models(monkeypatch, *, fail_models=(), reply=None, fail_text: str = "模型服务未能处理本次请求（400）") -> list:
    """假模型：记下每一次调用（线程、模型名、看没看图）；`fail_models` 里的模型一律报错（错的那句是 `fail_text`）。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult, LlmError

    calls: list = []
    lock = threading.Lock()

    def fake_chat(messages, **kw):
        model = kw.get("model") or ""
        with lock:
            calls.append((threading.current_thread().name.split("_")[0], model, bool(kw.get("use_vision"))))
        if model in fail_models:
            raise LlmError(fail_text, retryable=False, status=400)
        text = reply(messages, kw) if reply is not None else _payload()
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(text)
        return ChatResult(content=text, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    monkeypatch.setattr(client, "load_llm_config", _cfg)
    return calls


@pytest.mark.twice_pass
def test_the_second_fill_uses_kimi_k3_and_the_first_one_does_not(monkeypatch):
    from bll.formats.ai_form import fill_doc_form

    calls = _models(monkeypatch)
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran
    fills = [(th, m) for th, m, vision in calls if not vision]
    assert ("twice", OLD) in fills
    assert all(m not in (NEW, OLD) for th, m in fills if th != "twice"), "第一遍照 llm.yaml / formats.yaml 的模型"
    assert NEW not in [m for _th, m in fills], "缺省不碰 k3.1"
    assert form.twice.receipt()["第二遍的模型"] == OLD
    assert form.twice.receipt()["第二个模型没成"] == ""


@pytest.mark.twice_pass
def test_the_first_candidate_not_activated_falls_back_to_the_second_and_is_not_asked_again(monkeypatch, chain):
    """百炼上 `kimi/` 那一族没开通：第一遍转换撞一下、退到 kimi-k3；同一次运行里第二遍转换直接用 kimi-k3。"""
    from bll.ai.llm_client import MODEL_NOT_ACTIVATED
    from bll.formats.ai_form import fill_doc_form

    calls = _models(monkeypatch, fail_models=(NEW,), fail_text=f"{MODEL_NOT_ACTIVATED}（{NEW}，400）")
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran
    second = [m for th, m, _v in calls if th == "twice"]
    assert second[:2] == [NEW, OLD], second
    receipt = form.twice.receipt()
    assert receipt["第二遍的模型"] == OLD and MODEL_NOT_ACTIVATED in receipt["第二个模型没成"]
    calls.clear()
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran
    assert NEW not in [m for _th, m, _v in calls], "记下来了，不再撞"
    assert form.twice.receipt()["第二遍的模型"] == OLD and form.twice.receipt()["第二个模型没成"] == ""


@pytest.mark.twice_pass
def test_both_candidates_failing_rerun_the_second_fill_on_the_first_model(monkeypatch, chain):
    from bll.formats.ai_form import fill_doc_form

    calls = _models(monkeypatch, fail_models=(NEW, OLD))
    form = fill_doc_form(_content(), "contract")
    assert form.ok and form.twice.ran, "kimi 都没成照第一遍的模型重跑，照样比得成"
    second = [m for th, m, _v in calls if th == "twice"]
    assert second[:3] == [NEW, OLD, ""], second
    receipt = form.twice.receipt()
    assert receipt["第二遍的模型"] == "" and "400" in receipt["第二个模型没成"]
    # 普通的 400 是一时的，不记成用不了：下一次照样先试
    from bll.formats import twice

    assert twice.second_models(_cfg()) == [NEW, OLD]


@pytest.mark.twice_pass
def test_a_whole_pdf_sent_to_the_model_keeps_the_second_fill_on_the_first_model(monkeypatch):
    """kimi 不收 file 段（2026-10-24 实测百炼回 400），整份 PDF 直发那一支第二遍照第一遍的模型。"""
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    calls = _models(monkeypatch)
    scan = Content(path="扫描.pdf", kind="pdf", fmt="pdf_scan", text="", ok=True, raw_pdf=("扫描.pdf", b"%PDF-1.4"))
    form = fill_doc_form(scan, "contract")
    assert form.ok, form.note
    assert not {NEW, OLD} & {m for _th, m, _v in calls}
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
    assert ("twice", OLD) in looks and ("MainThread", "") in looks, looks


@pytest.mark.twice_pass
def test_kimi_failing_to_read_the_picture_tries_the_fallback_then_the_first_model(monkeypatch, chain):
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    def reply(messages, kw):
        if kw.get("use_vision"):
            return json.dumps({"text": _SOURCE}, ensure_ascii=False)
        return _payload()

    calls = _models(monkeypatch, fail_models=(NEW, OLD), reply=reply)
    pic = Content(path="a.png", kind="image", fmt="image", text="", ok=True, images=[_png()])
    form = fill_doc_form(pic, "contract")
    assert form.ok and form.twice.ran
    second_looks = [m for th, m, vision in calls if vision and th == "twice"]
    assert second_looks == [NEW, OLD, ""], second_looks


@pytest.mark.twice_pass
def test_a_not_activated_model_seen_while_reading_the_picture_is_not_asked_again_when_filling(monkeypatch, chain):
    from bll.ai.llm_client import MODEL_NOT_ACTIVATED
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    def reply(messages, kw):
        if kw.get("use_vision"):
            return json.dumps({"text": _SOURCE}, ensure_ascii=False)
        return _payload()

    calls = _models(monkeypatch, fail_models=(NEW,), reply=reply, fail_text=f"{MODEL_NOT_ACTIVATED}（{NEW}，400）")
    pic = Content(path="a.png", kind="image", fmt="image", text="", ok=True, images=[_png()])
    form = fill_doc_form(pic, "contract")
    assert form.ok and form.twice.ran
    assert [m for th, m, _v in calls if m == NEW] == [NEW], "看图那一步撞过一次，填表就不再撞"
    assert form.twice.receipt()["第二遍的模型"] == OLD


def test_the_vote_asks_the_second_side_in_order_and_falls_back(monkeypatch):
    from bll.formats import twice, twice_vote

    seen: list = []
    fail: dict = {"models": set()}

    def fake_ask(text, *, llm_cfg, model, thinking, should_stop):
        seen.append((threading.current_thread().name.split("_")[0], model))
        return None if model in fail["models"] else {"answers": []}

    monkeypatch.setattr(twice_vote, "_ask", fake_ask)
    res = twice.compare({"customer": "肖文"}, {"customer": "昆山越翔"}, header={"customer": "需方"},
                        source_text="需方：昆山越翔", cfg=None)
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b=[NEW, OLD], cfg=None)
    assert ("twice", NEW) in seen and ("MainThread", "qwen3.8-max") in seen and ("twice", OLD) not in seen
    assert report.model_b == NEW and report.model_b_fallback is False
    seen.clear()
    fail["models"] = {NEW}
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b=[NEW, OLD], cfg=None)
    assert [m for th, m in seen if th == "twice"] == [NEW, OLD]
    assert report.model_b == OLD and report.model_b_fallback is False
    seen.clear()
    fail["models"] = {NEW, OLD}
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b=[NEW, OLD], cfg=None)
    assert [m for th, m in seen if th == "twice"] == [NEW, OLD, "qwen3.8-max"]
    assert report.model_b_fallback is True and res.vote["第二个模型没回来"] is True
    # 老写法：一个名字的字符串照收
    seen.clear()
    fail["models"] = set()
    report = twice_vote.run(res, source_a="需方：昆山越翔", model="qwen3.8-max", model_b=OLD, cfg=None)
    assert ("twice", OLD) in seen and report.model_b == OLD
