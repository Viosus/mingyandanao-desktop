# -*- coding: utf-8 -*-
"""明言大脑的后台任务（activity/brain_tasks.py）：真 QThread 跑一遍（2026-09-25 P8a）。"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import brain_tasks  # noqa: E402
from activity.brain_tasks import BrainTask, ReadGeneration  # noqa: E402
from bll.brain.errors import FALLBACK_MSG, BrainError  # noqa: E402

_app = QApplication.instance() or QApplication([])

import pytest  # noqa: E402

#: 槽里抛过异常就判红（conftest 的 no_slot_errors：Qt 会把槽里的异常吞掉、用例照样绿，
#: 2026-09-25 第二轮核验在客户页逮到过一次 NameError 这样漏过去）
pytestmark = pytest.mark.usefixtures("no_slot_errors")


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    _app.processEvents()
    return cond()


class _FakeClient:
    closed = 0

    def __init__(self):
        self.thread = threading.get_ident()

    def close(self):
        type(self).closed += 1


def _run(task: BrainTask):
    got = []
    task.done.connect(lambda result, err: got.append((result, err)))
    task.start()
    assert _spin(lambda: bool(got) and task.isFinished())
    return got[0]


def test_result_reaches_done_and_the_client_is_built_in_the_thread() -> None:
    main = threading.get_ident()
    seen = {}

    def job(client, cancel, progress):
        seen["client_thread"] = client.thread
        seen["job_thread"] = threading.get_ident()
        return 42

    _FakeClient.closed = 0
    result, err = _run(BrainTask(job, client_factory=_FakeClient, label="取数"))
    assert (result, err) == (42, None)
    assert seen["client_thread"] == seen["job_thread"] != main
    assert _FakeClient.closed == 1                             # 用完就关


def test_brain_error_is_handed_over_unchanged() -> None:
    def job(client, cancel, progress):
        raise BrainError("expired", "登录过期了", status=401)

    result, err = _run(BrainTask(job, client_factory=_FakeClient))
    assert result is None and err.kind == "expired" and err.needs_login and err.status == 401


def test_any_other_exception_becomes_a_chinese_fallback(capsys) -> None:
    def job(client, cancel, progress):
        raise KeyError("some_english_key")

    result, err = _run(BrainTask(job, client_factory=_FakeClient, label="坏任务"))
    assert result is None and isinstance(err, BrainError)
    assert err.kind == "server" and err.message == FALLBACK_MSG
    assert "some_english_key" not in err.message
    assert "KeyError" in capsys.readouterr().err                # 堆栈只进日志


def test_the_default_factory_obeys_the_network_block() -> None:
    """conftest 把网断了：缺省的 `BrainClient.from_login` 一次都连不出去，交回 blocked。"""
    result, err = _run(BrainTask(lambda c, cancel, progress: c.me()))
    assert result is None and err.kind == "blocked" and err.message == "测试不联网"


def test_progress_is_delivered_on_the_main_thread() -> None:
    texts = []

    def job(client, cancel, progress):
        progress("正在下载录音（1.0 MB）")
        progress("正在下载录音（2.0 MB）")
        return "ok"

    task = BrainTask(job, client_factory=_FakeClient)
    task.progress.connect(texts.append)
    assert _run(task) == ("ok", None)
    assert _spin(lambda: len(texts) == 2)
    assert texts[-1] == "正在下载录音（2.0 MB）"


def test_busy_state_clears_on_finished_even_when_the_job_raises() -> None:
    """页面规矩 1：收尾挂在 finished 上。job 抛了异常，finished 照样来。"""
    busy = {"on": True}

    def job(client, cancel, progress):
        raise RuntimeError("炸了")

    task = BrainTask(job, client_factory=_FakeClient)
    task.finished.connect(lambda: busy.update(on=False))
    task.start()
    assert _spin(lambda: not busy["on"])


def test_stale_reads_are_dropped_but_writes_are_always_delivered() -> None:
    """页面规矩 2 与 3：读请求带代次，过期的丢；写请求的结果永远交代。"""
    reads = ReadGeneration()
    shown, saved = [], []
    gate = threading.Event()

    def slow_read(value):
        def job(client, cancel, progress):
            gate.wait(2)
            return value
        return job

    def deliver(gen, result, err):
        if reads.is_current(gen):
            shown.append(result)

    tasks = []
    for value in ("旧关键词的结果", "新关键词的结果"):
        gen = reads.next()
        t = BrainTask(slow_read(value), client_factory=_FakeClient)
        t.done.connect(lambda r, e, g=gen: deliver(g, r, e))
        tasks.append(t)
    write = BrainTask(lambda c, cancel, progress: "已保存", client_factory=_FakeClient,
                      label="正在保存客户", writes=True)
    write.done.connect(lambda r, e: saved.append(r))
    reads.bump()                                                 # 人离开了页面：之前的读全部作废
    for t in tasks + [write]:
        t.start()
    gate.set()
    assert _spin(lambda: all(t.isFinished() for t in tasks + [write]) and saved)
    _spin(lambda: False, 0.1)
    assert shown == [] and saved == ["已保存"]


def test_read_generation_basics() -> None:
    g = ReadGeneration()
    a = g.next()
    assert g.is_current(a)
    b = g.next()
    assert not g.is_current(a) and g.is_current(b)
    g.bump()
    assert not g.is_current(b) and g.value == b + 1


def test_busy_reason_names_the_running_write_and_wait_all_stops_everything() -> None:
    release = threading.Event()

    def blocking(client, cancel, progress):
        while not cancel() and not release.is_set():
            time.sleep(0.01)
        return "停了" if cancel() else "完了"

    read = BrainTask(blocking, client_factory=_FakeClient, label="取客户")
    write = BrainTask(blocking, client_factory=_FakeClient, label="正在保存客户", writes=True)
    silent = BrainTask(blocking, client_factory=_FakeClient, writes=True)
    got = []
    for t in (read, write, silent):
        t.done.connect(lambda r, e: got.append(r))
        t.start()
    assert _spin(lambda: read.isRunning() and write.isRunning() and silent.isRunning())
    assert brain_tasks.busy_reason() in ("正在保存客户", "正在把改动存到明言大脑")
    assert len(brain_tasks.live_tasks()) >= 3
    assert brain_tasks.wait_all(3000) is True                   # 请求中断 → job 看到 cancel() → 停
    assert _spin(lambda: len(got) == 3)
    assert got == ["停了", "停了", "停了"]
    assert brain_tasks.busy_reason() == ""
    assert _spin(lambda: not any(t in brain_tasks._LIVE for t in (read, write, silent)))  # noqa: SLF001


def test_nothing_starts_once_the_app_is_quitting() -> None:
    """C32：壳层关窗时打开「正在退出」，之后排队送到的 done 里再起的任务不起线程、什么都不发，
    也不算「还在跑」（不进 `_LIVE`，否则 live_tasks 里挂着一条永远跑不完的）。关掉开关照常起。"""
    ran, got = [], []
    brain_tasks.begin_quit()
    try:
        assert brain_tasks.quitting()
        task = BrainTask(lambda c, cancel, progress: ran.append("跑了"), client_factory=_FakeClient,
                         label="收尾时又起的任务")
        task.done.connect(lambda r, e: got.append((r, e)))
        task.start()
        _spin(lambda: False, 0.3)
        assert ran == [] and got == []
        assert not task.isRunning()
        assert task not in brain_tasks._LIVE                          # noqa: SLF001
        assert task not in brain_tasks.live_tasks()
    finally:
        brain_tasks.end_quit()
    assert not brain_tasks.quitting()
    assert _run(BrainTask(lambda c, cancel, progress: "照常", client_factory=_FakeClient)) == ("照常", None)


def test_cancel_asks_the_job_to_stop() -> None:
    def job(client, cancel, progress):
        for _ in range(500):
            if cancel():
                raise BrainError("cancelled", "已停下来了。")
            time.sleep(0.01)
        return "没停"

    task = BrainTask(job, client_factory=_FakeClient)
    got = []
    task.done.connect(lambda r, e: got.append((r, e)))
    task.start()
    assert _spin(task.isRunning)
    task.cancel()
    assert _spin(lambda: bool(got))
    assert got[0][0] is None and got[0][1].kind == "cancelled"
