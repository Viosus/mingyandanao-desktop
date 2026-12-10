# -*- coding: utf-8 -*-
"""conftest 的断网开关覆盖到用例之间的空档与会话收尾（2026-09-25 P8a 复核）。

原先 `_never_call_the_brain_server` 在每条用例收尾时 `unblock_network()`：上一条用例起的
`BrainTask` 线程若还活着，它在网放开之后才跑到 `from_login()`，就拿着开发机上真的会话令牌
去打真服务器；两条用例之间、整个会话收尾时也都是放开的。现在改成「导入即断、收尾重新断」。

这一份怎么证明收尾那一步：一条用例把网放开且**不恢复**，挂一个模块级夹具——模块级夹具的收尾
排在函数级（conftest 那条）收尾**之后**，它看到的就是「这条用例收完尾之后」的状态。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from bll.brain import client as brain_client

ROOT = Path(__file__).resolve().parents[1]
REASON = "测试不联网"


@pytest.fixture(scope="module")
def _state_after_teardown():
    seen = {}
    yield seen
    # 走到这里时，下面那条用例的函数级收尾（含 conftest 的断网夹具）都已经跑完了
    assert brain_client.network_blocked() == REASON, \
        "用例收尾之后网是放开的：还活着的后台线程会拿真令牌去打真服务器"


def test_a_test_that_unblocks_and_forgets_to_restore(_state_after_teardown) -> None:
    brain_client.unblock_network()
    assert brain_client.network_blocked() == ""
    _state_after_teardown["ran"] = True


def test_every_test_starts_blocked() -> None:
    assert brain_client.network_blocked() == REASON


def test_importing_conftest_blocks_before_any_fixture_runs() -> None:
    """收集阶段（模块级代码、模块级建的页面）也在断网之内：conftest 一被导入就断。"""
    code = ("import tests.conftest\n"
            "from bll.brain.client import network_blocked\n"
            "print(repr(network_blocked()))\n")
    import os

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True,
                         text=True, encoding="utf-8", timeout=120, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == repr(REASON)
