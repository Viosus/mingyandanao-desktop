"""模型答案共用存放处（`bll/ai/answer_cache`）：往返、抄字命中、重读不读缓存、认行读成才记、读写出错不抛。"""
from __future__ import annotations

import pytest

from bll.ai import answer_cache
from bll.formats import ai_convert, column_map


@pytest.fixture(autouse=True)
def _real_model_config(monkeypatch):
    """当成接的是真模型：缓存的「假模型不读不存」那道闸看 llm 配置的 `mock`。没有 `config/llm.yaml` 的树（发版工作树、
    Win7 那棵）读到模板的 `mock: true`，缓存整个关着、这几条全红（2026-12-18 发 1.36.0 时照出来）——别靠哪棵树里有真配置。"""
    from bll import config

    real = config.load_llm_config
    monkeypatch.setattr(config, "load_llm_config", lambda: {**(real() or {}), "mock": False})


def test_roundtrip_kinds_and_key_length():
    key = answer_cache.digest("提示词", "qwen4-max", b"\x00\x01")
    assert len(key) == 40
    assert answer_cache.get("ocr", key) is None
    assert answer_cache.put("ocr", key, {"text": "甲"})
    assert answer_cache.get("ocr", key) == {"text": "甲"}
    assert answer_cache.get("ask", key) is None              # kind 隔开
    assert answer_cache.put("ocr", key, {"text": "乙"})      # 同键再存 = 改那一行
    assert answer_cache.get("ocr", key) == {"text": "乙"}
    assert answer_cache.digest("a", "bc") != answer_cache.digest("ab", "c")
    assert not answer_cache.put("a_b", key, {"x": 1})        # kind 不许带下划线
    assert not answer_cache.put("ocr", "k" * 200, {"x": 1})  # 总长超 100 不存


def test_fresh_skips_reads_but_still_writes():
    answer_cache.put("ocr", "k1", {"text": "旧"})
    with answer_cache.fresh():
        assert answer_cache.get("ocr", "k1") is None
        answer_cache.put("ocr", "k1", {"text": "新"})
    assert answer_cache.get("ocr", "k1") == {"text": "新"}


def _count_asks(monkeypatch):
    calls: list = []

    def fake(prompt, images, *, cfg, progress, should_stop=None, model=""):
        calls.append((prompt, tuple(images), model))
        return {"text": "抄出来的字"}, "", False

    monkeypatch.setattr(ai_convert, "_ask_vision_x", fake)
    return calls


def test_transcribe_same_input_asked_once(monkeypatch):
    calls = _count_asks(monkeypatch)

    def run(images, model=""):
        return ai_convert._vision_text("抄", images, cfg=None, progress=None, should_stop=None, model=model)

    assert run([b"img-a"]) == ("抄出来的字", "", False)
    assert run([b"img-a"]) == ("抄出来的字", "", False)
    assert len(calls) == 1
    run([b"img-a"], model="kimi-k3")           # 换模型要再问
    run([b"img-b"])                             # 换图要再问
    assert len(calls) == 3
    with answer_cache.fresh():
        run([b"img-a"])                         # 人点重读：不看缓存
    assert len(calls) == 4


def test_transcribe_failure_or_empty_not_stored(monkeypatch):
    answers = iter([(None, "没成", True), ({"text": "  "}, "", False), ({"text": "好"}, "", False)])
    calls: list = []

    def fake(*a, **k):
        calls.append(1)
        return next(answers)

    monkeypatch.setattr(ai_convert, "_ask_vision_x", fake)

    def run():
        return ai_convert._vision_text("抄", [b"x"], cfg=None, progress=None, should_stop=None)

    run()
    run()
    assert run()[0] == "好"
    assert run()[0] == "好" and len(calls) == 3


def _fake_ask(counter):
    def ask(prompt):
        counter.append(prompt)
        return {"tables": []}
    return ask


def test_ask_once_stored_only_after_reading_ok(monkeypatch):
    counter: list = []
    ask = _fake_ask(counter)
    monkeypatch.setattr(column_map, "_REAL_ASK", ask)

    def forget_process():
        column_map._ASKED.clear()

    # 没认成：不记，下一个进程照样问
    forget_process()
    with column_map._asked_scope():
        column_map.ask_once(ask, "问1")
        column_map._commit_asks(column_map.Reading(why="没认出"))
    forget_process()
    with column_map._asked_scope():
        column_map.ask_once(ask, "问1")
        assert len(counter) == 2
        class _Ok:
            ok = True
        column_map._commit_asks(_Ok())
    forget_process()
    with column_map._asked_scope():
        assert column_map.ask_once(ask, "问1") == {"tables": []}
    assert len(counter) == 2                     # 认成了记进库：下一个进程不再问
    # 测试替身（不是真 ask_model）不进库
    other: list = []
    forget_process()
    for _ in range(2):
        with column_map._asked_scope():
            column_map.ask_once(lambda p: other.append(p) or {"a": 1}, "问2")
            column_map._commit_asks(_Ok())
        forget_process()
    assert len(other) == 2


def test_db_errors_never_raise(monkeypatch):
    from bll.store import db

    def boom(*a, **k):
        raise RuntimeError("库没了")

    monkeypatch.setattr(db, "connect", boom)
    assert answer_cache.get("ocr", "k") is None
    assert answer_cache.put("ocr", "k", {"text": "x"}) is False
    # 读写出错照样读得下去
    monkeypatch.setattr(ai_convert, "_ask_vision_x", lambda *a, **k: ({"text": "字"}, "", False))
    assert ai_convert._vision_text("抄", [b"y"], cfg=None, progress=None, should_stop=None)[0] == "字"


@pytest.mark.parametrize("kind", ["ocr", "ask"])
def test_key_form_within_varchar(kind):
    assert len(f"ans{kind}:{answer_cache.digest('x')}") <= 100


def test_the_second_pass_never_gets_the_first_pass_answer(monkeypatch) -> None:
    """「跑两遍」第二遍（`salted`）算出来的键跟第一遍不一样：整份 PDF 直发那一支两遍同一个模型，第二遍不许命中第一遍刚存的那份。"""
    from bll.ai import answer_cache

    first = answer_cache.digest("抄字提示词", "qwen4-max", "图的指纹")
    with answer_cache.salted("第二遍"):
        second = answer_cache.digest("抄字提示词", "qwen4-max", "图的指纹")
    assert first != second
    assert answer_cache.digest("抄字提示词", "qwen4-max", "图的指纹") == first, "出了那一段照旧"


def test_a_mock_model_config_neither_reads_nor_writes(monkeypatch) -> None:
    """演示用的假模型（llm 配置 mock）：假答案不进公司库，也不拿库里的给它用。"""
    from bll import config
    from bll.ai import answer_cache

    monkeypatch.setattr(config, "load_llm_config", lambda: {"mock": True})
    assert answer_cache.put("ocr", "k" * 40, {"text": "假的"}) is False
    assert answer_cache.get("ocr", "k" * 40) is None
