"""「模型这会儿用不用得上」的判据（`bll/ai/availability.llm_available`，2026-09-27）。

核对页从这天起模型可用就缺省走 AI，这个函数就是拖进框那一拍问的那一句。锁三件事：
四条判据各给对的中文原因、全过才是 (True, "")；`llm_client.load_llm_config` 是**调用时**
从模块上取的（conftest 钉那一格，这里得跟着走）；`ai_review.understand` 也从模块上取
——原先它直接 import `bll.config.load_llm_config`，绕过了 conftest 那面 mock 旗，
离屏用例真的打到过模型。
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _real_predicate():
    """conftest 把 `availability.llm_available` 钉成了 lambda（双保险）；这里要测的是真函数。
    重载模块拿回真的那一份——monkeypatch 收尾时会把模块属性放回原来那个函数对象，别的用例不受影响。"""
    from bll.ai import availability

    fn = availability.llm_available
    if getattr(fn, "__name__", "") != "llm_available":
        fn = importlib.reload(availability).llm_available
    return fn


_FULL = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                  "model": "qwen3.8-max", "api_key": "sk-real"}}
_ON = {"ai_review": {"enabled": True}}


@every_row("cfg, rules, want_ok, want_words", [
    (_FULL, {"ai_review": {"enabled": False}}, False, "被关掉了"),
    ({"mock": True, **_FULL}, _ON, False, "演示（mock）"),
    ({"text": {"model": "qwen3.8-max", "api_key": "sk-real"}}, _ON, False, "base_url / model"),
    ({"text": {"base_url": "https://x", "api_key": "sk-real"}}, _ON, False, "base_url / model"),
    ({"text": {"base_url": "https://x", "model": "m", "api_key": "TODO(plant)"}}, _ON, False,
     "API key"),
    ({"text": {"base_url": "https://x", "model": "m", "api_key": ""}}, _ON, False, "API key"),
    (_FULL, _ON, True, ""),
    (_FULL, {}, True, ""),          # 升级机器上没有 ai_review 那一段 = 缺省开着
])
def test_predicate_matrix(cfg, rules, want_ok, want_words) -> None:
    ok, why = _real_predicate()(cfg, rules_cfg=rules)
    assert ok is want_ok, (ok, why)
    assert want_words in why, why
    if want_ok:
        assert why == ""


def test_config_is_taken_from_llm_client_at_call_time(monkeypatch) -> None:
    """不传 cfg 时读的是 `llm_client.load_llm_config` **此刻**模块上那一个——conftest 钉的就是它。"""
    from bll.ai import llm_client

    fn = _real_predicate()
    monkeypatch.setattr(llm_client, "load_llm_config", lambda: dict(_FULL))
    assert fn(rules_cfg=_ON) == (True, "")
    monkeypatch.setattr(llm_client, "load_llm_config", lambda: {"mock": True, **_FULL})
    ok, why = fn(rules_cfg=_ON)
    assert ok is False and "演示" in why


def test_an_unreadable_config_says_why_without_a_next_step(monkeypatch) -> None:
    """读不出 llm.yaml 要说「读不出来」（别说成缺字段，铁律 6），且只说原因——
    这句上核对页的提示条，2026-09-28 铁律 12 起不接「可到设置页…刷新配置」。"""
    from bll.ai import llm_client

    def boom():
        raise OSError("坏了")

    fn = _real_predicate()
    monkeypatch.setattr(llm_client, "load_llm_config", boom)
    ok, why = fn(rules_cfg=_ON)
    assert ok is False and "读不出来" in why
    assert "设置页" not in why and "刷新配置" not in why and "可到" not in why


def test_conftest_pins_the_predicate_off_for_the_whole_suite() -> None:
    """全套用例里这个名字被钉成「用不上」：核对页拖进框那一拍绝不会起 AI 线程去打模型。"""
    from bll.ai import availability

    ok, why = availability.llm_available()
    assert ok is False and why


def test_understand_reads_the_llm_config_through_llm_client(monkeypatch) -> None:
    """`ai_review.understand` 取模型配置要从 `llm_client` 模块上取，不许直接走 `bll.config`。

    修之前它 `from bll.config import load_llm_config`——conftest 只钉 `llm_client` 那一格，
    于是 mock 旗被绕过、真配置照读、真模型照打。这里把两条路钉成相反的值：
    `bll.config` 那份说「不是 mock」，`llm_client` 那份说「是 mock」——按对的那条走就会
    在 mock 早退，走错的那条会去调 chat_fn，当场抛。
    """
    from bll import config as config_mod
    from bll.ai import llm_client
    from bll.check import ai_review

    monkeypatch.setattr(config_mod, "load_llm_config", lambda: dict(_FULL))
    monkeypatch.setattr(llm_client, "load_llm_config", lambda: {"mock": True, **_FULL})

    def _boom(*a, **k):
        raise AssertionError("understand 绕过了 llm_client 的配置，真的去调模型了")

    view = ai_review.FileView(index=1, box="核对框 1", path="a.csv", name="a.csv",
                              module_kind="table", module_note="普通表格")
    u, model, why = ai_review.understand([view], cfg=_ON, chat_fn=_boom)
    assert u is None and "演示（mock）" in why
