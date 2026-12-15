# -*- coding: utf-8 -*-
"""对话评测（`tools/run_chat_eval.py` + `tools/chat_eval_cases.py`，2026-12-13）不打模型的那一半。

要钉住的：每个用例的造数据在一个空库上跑得通（bll 的接口改了名、改了参数，这里先红，别等真跑花了钱才发现）；
没问模型时判法不会白给过（判法真在查东西）；三个变体拿掉的那几样在 bll 里还叫这个名字、拿掉之后真没了；
普通对话不排「去教法」那一档。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import chat_eval_cases as cases  # noqa: E402
import run_chat_eval as runner  # noqa: E402
from tests.every_row import every_row

FAST = [k for k, c in cases.CASES.items() if not c.slow]


@every_row("key", FAST)
def test_each_case_seeds_an_empty_db_and_does_not_pass_without_the_model(key, tmp_path, monkeypatch):
    from bll.store import db

    cases.grant_everything(monkeypatch.setattr)
    case = cases.CASES[key]
    conn = db.connect(str(tmp_path / "eval.db"))
    try:
        facts = case.seed(conn, tmp_path) or {}
        conn.commit()
        run = cases.Run(facts=facts, trace=[], cards=[], answers=[], errors=[], ui=[], files=[], conn=conn)
        checks = list(case.check(run))
    finally:
        conn.close()
    assert checks and all(len(c) == 3 for c in checks)
    assert not all(ok for _n, ok, _s in checks), "一个工具都没调、一句话都没答也全过：判法没在查东西"


def test_the_variants_strip_the_mode_text_the_task_note_and_the_preopened_groups(monkeypatch):
    from bll.agent import tasks as agent_tasks
    from bll.ai import chat_service as cs
    from bll.ai import tools as tools_mod
    from bll.ai import work_modes

    mode = next(m for m in work_modes.builtins() if m.key == work_modes.PRICE_MAINTAIN)
    assert work_modes.prompt_block(mode)
    seen = {}
    monkeypatch.setattr(cs.ChatService, "_groups_to_carry",
                        lambda self, sid, m, extra=(): seen.setdefault("extra", tuple(extra)))
    runner._apply_variant("去教法", monkeypatch.setattr)
    assert work_modes.prompt_block(mode) == ""
    assert agent_tasks.note(agent_tasks.make(1, "rule_learn")) == ""
    svc = cs.ChatService.__new__(cs.ChatService)
    svc._groups_to_carry(1, "price_maintain", ("pricing",))
    assert seen["extra"] == ()
    seen.clear()
    monkeypatch.setattr(cs.ChatService, "_groups_to_carry",           # 一个进程只跑一个变体：先放回原样再套
                        lambda self, sid, m, extra=(): seen.setdefault("extra", tuple(extra)))
    runner._apply_variant("全摊开", monkeypatch.setattr)
    svc._groups_to_carry(1, "normal", ())
    assert set(seen["extra"]) == set(tools_mod.TOOL_GROUPS)


def test_an_unknown_variant_stops():
    with pytest.raises(SystemExit):
        runner._apply_variant("没有这个")


def test_normal_chat_cases_skip_the_strip_variant():
    args = type("A", (), {"variant": "", "case": "", "skip_slow": True, "repeat": 1})()
    plan = runner._plan(args)
    for key, variant, _n in plan:
        if cases.CASES[key].mode == "normal":
            assert variant != "去教法"
    assert not any(cases.CASES[k].slow for k, _v, _n in plan)
