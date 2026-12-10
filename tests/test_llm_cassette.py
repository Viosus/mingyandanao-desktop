# -*- coding: utf-8 -*-
"""模型回答的录与放（`tools/llm_cassette.py`，2026-11-24）。

录下来的一盘以后要拿去放给改过的程序看——所以钉的是「放的时候怎么认是哪一次」：
- 问的一字不差：按原文认；同一句问两次，回答按先后各用一次；
- 问法改了（多一条规则）：同一个地方问的、同一个模型，按先后认；
- 看图的：提示词改了、图没变，按图认；
- 模型名换了（第二遍换了模型）：同一个地方问的照样认；
- 程序多问了一次（盘里没有）：不拿别的回答顶，记进 misses、按模型没回来抛；
- 模型那边拒了的（400）照样录、照样抛；5xx 自动再试的那几次不录；
- 文档解析服务按文件字节认。
图片与整份 PDF 不存进盘里（只存指纹）。全是假的 `_call_once`，零联网。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import llm_cassette  # noqa: E402
from bll.ai import llm_client  # noqa: E402

CFG = {"mock": False,
       "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "m-text", "api_key": "k"},
       "vision": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "m-vision", "api_key": "k"}}


class _Model:
    """假的模型服务：按次序交回答，记下收到的每一次。"""

    def __init__(self, answers) -> None:
        self.answers = list(answers)
        self.seen: list[dict] = []

    def __call__(self, base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        self.seen.append(payload)
        got = self.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return llm_client.ChatResult(content=got, finish_reason="stop")


def _record(monkeypatch, answers) -> tuple[llm_cassette.Recorder, _Model]:
    model = _Model(answers)
    monkeypatch.setattr(llm_client, "_call_once", model)
    rec = llm_cassette.Recorder()
    rec.install(monkeypatch.setattr)
    return rec, model


def _play(monkeypatch, tape) -> llm_cassette.Player:
    def never(*_a, **_k):
        raise AssertionError("回放时不许真发请求")

    monkeypatch.setattr(llm_client, "_call_once", never)
    player = llm_cassette.Player(tape)
    player.install(monkeypatch.setattr)
    return player


def _ask(prompt: str, model: str = ""):
    from bll.formats import ai_form

    return ai_form._ask(prompt, cfg=CFG, progress=None, model=model or "m-text")  # noqa: SLF001


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_the_same_question_gets_the_recorded_answer_back(monkeypatch) -> None:
    rec, _m = _record(monkeypatch, ['{"a": 1}'])
    assert _ask("问题一") == ({"a": 1}, "")
    tape = rec.dump()
    row = tape["问模型"][0]
    assert row["谁问的"].startswith("ai_form._ask") and row["模型"] == "m-text" and row["回答"] == '{"a": 1}'
    assert "问题一" in row["prompt"] and row["media"] == []
    player = _play(monkeypatch, tape)
    assert _ask("问题一") == ({"a": 1}, "")
    assert player.tiers == [1] and player.misses == [] and player.unused() == []


def test_the_same_question_asked_twice_gets_its_answers_in_order(monkeypatch) -> None:
    rec, _m = _record(monkeypatch, ['{"n": 1}', '{"n": 2}'])
    _ask("同一句")
    _ask("同一句")
    player = _play(monkeypatch, rec.dump())
    assert [_ask("同一句")[0], _ask("同一句")[0]] == [{"n": 1}, {"n": 2}]
    assert _ask("同一句") == ({}, "回放里没有这一次问模型的回答。") and len(player.misses) == 1


def test_a_changed_prompt_from_the_same_place_still_finds_its_answer(monkeypatch) -> None:
    rec, _m = _record(monkeypatch, ['{"a": 1}', '{"b": 2}'])
    _ask("老问法 甲")
    _ask("老问法 乙")
    player = _play(monkeypatch, rec.dump())
    assert _ask("新问法 甲（多了一条规则）")[0] == {"a": 1}
    assert _ask("新问法 乙（多了一条规则）")[0] == {"b": 2}
    assert player.tiers == [3, 3] and player.misses == []


def test_a_changed_model_name_from_the_same_place_still_finds_its_answer(monkeypatch) -> None:
    rec, _m = _record(monkeypatch, ['{"a": 1}'])
    _ask("问题", model="第二遍的老模型")
    player = _play(monkeypatch, rec.dump())
    assert _ask("问题（改过）", model="第二遍的新模型")[0] == {"a": 1}
    assert player.tiers == [4]


def test_a_question_from_somewhere_else_is_a_miss_not_a_borrowed_answer(monkeypatch) -> None:
    from bll.formats import ai_convert

    rec, _m = _record(monkeypatch, ['{"a": 1}'])
    _ask("填表")
    player = _play(monkeypatch, rec.dump())
    obj, err = ai_convert._ask_text("别处问的", cfg=CFG, progress=None)  # noqa: SLF001
    assert not obj and err
    assert len(player.misses) == 1 and "ai_convert._ask_text" in player.misses[0]
    assert player.unused() != [], "填表那一条没被别处借走"


def test_pictures_are_matched_by_the_picture_and_never_stored(monkeypatch) -> None:
    from bll.formats import ai_convert

    rec, model = _record(monkeypatch, ['{"text": "抄出来的字"}'])
    got, err, _t = ai_convert._ask_vision_x("老的抄字提示", [_png()], cfg=CFG, progress=None, should_stop=None)  # noqa: SLF001
    assert got == {"text": "抄出来的字"} and not err
    tape = rec.dump()
    row = tape["问模型"][0]
    assert row["看图"] is True and len(row["media"]) == 1 and row["media"][0].startswith("img:")
    assert "base64" not in row["prompt"] and len(row["prompt"]) < 400, "图不存进盘里"
    assert "base64" in str(model.seen[0]["messages"]), "真发出去的那一份带着图"
    player = _play(monkeypatch, tape)
    got, err, _t = ai_convert._ask_vision_x("新的抄字提示（改过）", [_png()], cfg=CFG, progress=None, should_stop=None)  # noqa: SLF001
    assert got == {"text": "抄出来的字"} and player.tiers == [2]


def test_a_refusal_is_recorded_and_raised_again_but_a_retried_5xx_is_not(monkeypatch) -> None:
    monkeypatch.setattr(llm_client, "_server_retry", lambda cfg: (1, 0.0))
    rec, _m = _record(monkeypatch, [llm_client.LlmError("上游忙", status=503),
                                    llm_client.LlmError("内容审核没过", status=400, retryable=False)])
    obj, err = _ask("问题")
    assert obj == {} and "内容审核没过" in err
    tape = rec.dump()
    assert [c.get("错", {}).get("状态码") for c in tape["问模型"]] == [400], "5xx 那一次不录"
    player = _play(monkeypatch, tape)
    obj, err = _ask("问题")
    assert obj == {} and "内容审核没过" in err and player.misses == []


def test_the_parse_service_is_recorded_and_replayed_by_file_bytes(monkeypatch) -> None:
    from bll.formats import parsex

    real = parsex.ParseText(text="解析出来的字", pages=2, ok=True, picture_pages=(2,))
    monkeypatch.setattr(parsex, "_transcribe", lambda name, data, **kw: real)
    monkeypatch.setattr(llm_client, "_call_once", _Model([]))
    rec = llm_cassette.Recorder()
    rec.install(monkeypatch.setattr)
    got = parsex._transcribe("某份.pdf", b"PDF-BYTES", should_stop=None, cfg=CFG, why="", transport=None)  # noqa: SLF001
    assert got is real
    tape = rec.dump()
    assert tape["文档解析"][0]["文件"] == "某份.pdf" and "PDF-BYTES" not in str(tape)
    player = llm_cassette.Player(tape)
    player.install(monkeypatch.setattr)
    again = parsex._transcribe("某份.pdf", b"PDF-BYTES", should_stop=None, cfg=CFG, why="", transport=None)  # noqa: SLF001
    assert (again.text, again.pages, again.ok, again.picture_pages) == ("解析出来的字", 2, True, (2,))
    other = parsex._transcribe("另一份.pdf", b"OTHER", should_stop=None, cfg=CFG, why="", transport=None)  # noqa: SLF001
    assert not other.ok and player.misses == ["文档解析｜另一份.pdf"]


def test_a_whole_pdf_is_fingerprinted_not_stored(monkeypatch) -> None:
    from bll.formats import ai_form

    rec, _m = _record(monkeypatch, ['{"a": 1}'])
    ai_form._ask("读这份", cfg=CFG, progress=None, pdf=("合同.pdf", b"%PDF-1.4 fake"), model="m-text")  # noqa: SLF001
    row = rec.dump()["问模型"][0]
    assert row["media"] and row["media"][0].startswith("file:") and "JVBER" not in row["prompt"]
