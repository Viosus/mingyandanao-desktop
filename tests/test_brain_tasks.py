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


def test_session_reason_and_waiting_for_tasks_are_one_copy() -> None:
    """「连不连得上明言大脑」与「等页面发出去的任务都回来」只此一份（`brain_tasks.session_reason` /
    `wait_tasks_idle`，2026-10-04 第五波合并）：客户页与首页待办原先各抄一份逐字相同的。"""
    assert brain_tasks.session_reason(_FakeClient) == "", "注入了工厂就不判"
    assert brain_tasks.session_reason() == "测试不联网", "conftest 把网断了：说的是 from_login 给的原因"
    bucket: set = set()
    task = BrainTask(lambda c, cancel, progress: "ok", client_factory=_FakeClient)
    bucket.add(task)
    brain_tasks.discard_on_finish(task, bucket)
    task.start()
    assert brain_tasks.wait_tasks_idle(bucket, 5000) and not bucket
    for rel in ("activity/customers_activity.py", "activity/todo_feed.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "= BrainClient.from_login()" not in src and "= QElapsedTimer()" not in src, rel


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


def test_busy_quit_note_names_the_running_writes_and_wait_all_stops_everything() -> None:
    """2026-09-27 第二轮 S7 复核：`busy_reason()` 没有调用方了、删掉，这条改问壳层真在用的 `busy_quit_note()`。
    它仍是 `wait_all(3000)` 的主要用例，别整条删。"""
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
    lines = brain_tasks.busy_quit_note().split("\n")
    assert len(lines) == 2, lines                                # 两个写任务各一句，读的不算
    assert all(line.startswith(("正在保存客户", "正在把改动存到明言大脑")) for line in lines), lines
    assert "取客户" not in "".join(lines)
    assert len(brain_tasks.live_tasks()) >= 3
    assert brain_tasks.wait_all(3000) is True                   # 请求中断 → job 看到 cancel() → 停
    assert _spin(lambda: len(got) == 3)
    assert got == ["停了", "停了", "停了"]
    assert brain_tasks.busy_quit_note() == ""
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


# ── 2026-09-27 第二轮 S7：退出确认说哪句（`quit_note` / `busy_quit_note`） ───────────────
# 缺省那句是「退出会等它做完再关」（写请求打断不了，C34）；上传录音退出会被中断并清理，自带一句。
# 自带那句的原文归会话记录页，这里用一句同样意思的字面量——这份用例只管「自带的话原样说出来」。

_OWN_NOTE = "正在上传录音，还没传完；退出会中断上传、删掉服务器上那场空记录（最多等十几秒），这次上传作废。"


def _blocking(release: threading.Event):
    def job(client, cancel, progress):
        while not cancel() and not release.is_set():
            time.sleep(0.01)
        return "停了"
    return job


def _start_all(*tasks) -> None:
    for t in tasks:
        t.start()
    assert _spin(lambda: all(t.isRunning() for t in tasks))


def _stop_all(release: threading.Event, *tasks) -> None:
    release.set()
    assert _spin(lambda: all(t.isFinished() for t in tasks))
    assert _spin(lambda: not any(t in brain_tasks._LIVE for t in tasks))  # noqa: SLF001


def test_quit_note_defaults_to_empty() -> None:
    task = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                     label="正在保存客户", writes=True)
    assert task.quit_note == ""
    own = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                    label="正在上传录音", writes=True, quit_note=_OWN_NOTE)
    assert own.quit_note == _OWN_NOTE


def test_nothing_running_says_nothing() -> None:
    assert brain_tasks.busy_quit_note() == ""


def test_a_running_write_with_its_own_note_says_exactly_that() -> None:
    """自带的那句原样说出来，不拼缺省那句「会等它做完」（对会被中断的上传那是假话）；读请求不算。"""
    release = threading.Event()
    upload = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                       writes=True, quit_note=_OWN_NOTE)
    read = BrainTask(_blocking(release), client_factory=_FakeClient, label="取会话记录",
                     quit_note="读请求说的这句不该出现")
    _start_all(upload, read)
    try:
        note = brain_tasks.busy_quit_note()
        assert note == _OWN_NOTE
        assert "等它做完" not in note
    finally:
        _stop_all(release, upload, read)
    assert brain_tasks.busy_quit_note() == ""


def test_a_running_write_without_a_note_gets_the_default_sentence_once() -> None:
    """没自带的用缺省句（C34：等它做完、看不到结果、等多久说个数）；同一句只说一遍。
    2026-09-28 铁律 12：原先末尾「下次打开先刷新看看存上没有，别重复新建」是下一步，删了——这里钉它不再回来。"""
    release = threading.Event()
    write = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在新建客户", writes=True)
    twin = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在新建客户", writes=True)
    _start_all(write, twin)
    try:
        note = brain_tasks.busy_quit_note()
        assert note == brain_tasks.default_quit_note("正在新建客户")
        assert note.startswith("正在新建客户，还没做完。")
        assert "等它做完" in note and "看不到结果" in note
        assert "别重复新建" not in note and "下次打开" not in note
        assert "约 25 秒" in note                                  # 缺省连接 5 秒 + 读取 20 秒
        assert "\n" not in note
    finally:
        _stop_all(release, write, twin)
    assert brain_tasks.busy_quit_note() == ""


def test_every_running_write_gets_its_own_line() -> None:
    release = threading.Event()
    upload = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                       writes=True, quit_note=_OWN_NOTE)
    write = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在新建客户", writes=True)
    silent = BrainTask(_blocking(release), client_factory=_FakeClient, writes=True)
    _start_all(upload, write, silent)
    try:
        lines = brain_tasks.busy_quit_note().split("\n")
        assert len(lines) == 3, lines
        assert set(lines) == {
            _OWN_NOTE,
            brain_tasks.default_quit_note("正在新建客户"),
            brain_tasks.default_quit_note(brain_tasks._DEFAULT_WRITE_LABEL),  # noqa: SLF001
        }
    finally:
        _stop_all(release, upload, write, silent)


def test_default_quit_note_counts_the_wait_from_the_config(monkeypatch) -> None:
    """等多久按 `config/brain.yaml` 的连接 + 读取两个超时说；满两分钟改说分钟；读不出配置按缺省 25 秒。"""
    from bll.brain import settings as brain_settings

    class _Slow:
        connect_s = 5
        read_s = 175

    monkeypatch.setattr(brain_settings, "load_settings", lambda: _Slow())
    assert "每次请求最多约 3 分钟" in brain_tasks.default_quit_note("正在保存客户")

    def _broken():
        raise OSError("配置文件读不出来")

    monkeypatch.setattr(brain_settings, "load_settings", _broken)
    assert "每次请求最多约 25 秒" in brain_tasks.default_quit_note("正在保存客户")


# ── 2026-09-27 第二轮 S7 复核：`busy_reason` 退役；`interrupts_on_quit` / `interrupting_tasks` ─────

def test_busy_reason_is_gone() -> None:
    """S7 之后它没有调用方了，而它拼出来的缺省句对上传是假话——留着迟早被人捡回去用。
    也别留一层转调 `busy_quit_note` 的壳：两个函数答同一个问题，改一处漏一处。"""
    assert not hasattr(brain_tasks, "busy_reason")


def test_interrupts_on_quit_defaults_off_and_is_a_plain_attribute() -> None:
    task = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                     label="正在保存客户", writes=True)
    assert task.interrupts_on_quit is False
    flagged = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                        label="正在上传录音", writes=True, quit_note=_OWN_NOTE, interrupts_on_quit=True)
    assert flagged.interrupts_on_quit is True
    flagged.interrupts_on_quit = False                          # 页面按了「停止」就这么放回去
    assert flagged.interrupts_on_quit is False


def test_interrupting_tasks_lists_only_running_tasks_that_raised_the_flag() -> None:
    """只数「还在跑 + 举了手」的；普通写任务不算（退出会等它做完，× 不问也不丢）；
    放回 False（人按了停止）当场不算；跑完了不算。"""
    release = threading.Event()
    upload = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                       writes=True, quit_note=_OWN_NOTE, interrupts_on_quit=True)
    write = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在新建客户", writes=True)
    idle = BrainTask(_blocking(release), client_factory=_FakeClient, label="没起的上传",
                     writes=True, quit_note=_OWN_NOTE, interrupts_on_quit=True)
    assert brain_tasks.interrupting_tasks() == []
    _start_all(upload, write)
    try:
        assert brain_tasks.interrupting_tasks() == [upload]
        assert idle not in brain_tasks.interrupting_tasks()     # 没起的不算
        upload.interrupts_on_quit = False
        assert brain_tasks.interrupting_tasks() == []
        upload.interrupts_on_quit = True
        assert brain_tasks.interrupting_tasks() == [upload]
    finally:
        _stop_all(release, upload, write)
    assert brain_tasks.interrupting_tasks() == []


def test_a_flagged_read_task_still_says_why() -> None:
    """× 为举了手的任务问了，确认框就得说为什么：读任务举了手也进 `busy_quit_note`（没举手的读仍不算）。"""
    release = threading.Event()
    flagged = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                        quit_note=_OWN_NOTE, interrupts_on_quit=True)
    plain = BrainTask(_blocking(release), client_factory=_FakeClient, label="取会话记录",
                      quit_note="读请求说的这句不该出现")
    _start_all(flagged, plain)
    try:
        assert brain_tasks.interrupting_tasks() == [flagged]
        assert brain_tasks.busy_quit_note() == _OWN_NOTE
    finally:
        _stop_all(release, flagged, plain)


# ── 2026-09-27 第二轮 S7 第二轮复核 #124：`asks_on_quit` / `asking_tasks` ─────────────────────
# 重新生成复盘退出不会被中断（同步一次请求），但要等最多 `timeout.rerun_s` 秒、窗口藏着人看不见：
# × 不问，人以为已经关了、马上重开，新进程里那颗键亮着，同一场跑两轮。它举 `asks_on_quit`，
# × 按 `asking_tasks()` 问；`interrupting_tasks()` 照旧只数会被中断的，并且就是 `asking_tasks()`
# 会被中断那一半的来源（第三轮复核 #212，见本文件末尾两条）。
# 那句原文归会话记录页（`rerun_quit_note`），这里用同样意思的字面量。

_RERUN_NOTE = "正在重新生成复盘，还没做完；退出会等它做完再关（最多约 3 分钟），这次看不到结果。"


def test_asks_on_quit_defaults_off_and_is_a_plain_attribute() -> None:
    task = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                     label="正在保存客户", writes=True)
    assert task.asks_on_quit is False
    flagged = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                        label="正在重新生成复盘", writes=True, quit_note=_RERUN_NOTE, asks_on_quit=True)
    assert flagged.asks_on_quit is True
    assert flagged.interrupts_on_quit is False                  # 两个旗互不牵连
    later = BrainTask(lambda c, cancel, progress: None, client_factory=_FakeClient,
                      label="正在重新生成复盘", writes=True, quit_note=_RERUN_NOTE)
    later.asks_on_quit = True                                   # 页面建好任务再举手也行
    assert later.asks_on_quit is True


def test_asking_tasks_lists_running_tasks_with_either_flag() -> None:
    """× 要问的 = 还在跑、举了 `interrupts_on_quit` **或** `asks_on_quit` 的；普通写、读都不算；
    放回 False 当场不算；没起的、跑完的都不算。`interrupting_tasks()` 不把重新生成算进去。"""
    release = threading.Event()
    upload = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                       writes=True, quit_note=_OWN_NOTE, interrupts_on_quit=True)
    rerun = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在重新生成复盘",
                      writes=True, quit_note=_RERUN_NOTE, asks_on_quit=True)
    write = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在新建客户", writes=True)
    read = BrainTask(_blocking(release), client_factory=_FakeClient, label="取会话记录")
    idle = BrainTask(_blocking(release), client_factory=_FakeClient, label="没起的重新生成",
                     writes=True, quit_note=_RERUN_NOTE, asks_on_quit=True)
    assert brain_tasks.asking_tasks() == []
    _start_all(upload, rerun, write, read)
    try:
        assert set(brain_tasks.asking_tasks()) == {upload, rerun}
        assert len(brain_tasks.asking_tasks()) == 2
        assert idle not in brain_tasks.asking_tasks()
        assert brain_tasks.interrupting_tasks() == [upload]     # 重新生成不会被中断，不进这一份
        rerun.asks_on_quit = False
        assert brain_tasks.asking_tasks() == [upload]
        upload.interrupts_on_quit = False
        assert brain_tasks.asking_tasks() == []
        rerun.asks_on_quit = True
        assert brain_tasks.asking_tasks() == [rerun]
    finally:
        _stop_all(release, upload, rerun, write, read)
    assert brain_tasks.asking_tasks() == []


def test_a_task_that_asks_is_always_named_in_the_quit_note() -> None:
    """× 为它问了，确认框就得说为什么：写的重新生成说自带那句；读任务举了 `asks_on_quit` 也进
    `busy_quit_note`（没举手的读仍不算）。"""
    release = threading.Event()
    rerun = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在重新生成复盘",
                      writes=True, quit_note=_RERUN_NOTE, asks_on_quit=True)
    _start_all(rerun)
    try:
        assert brain_tasks.busy_quit_note() == _RERUN_NOTE
    finally:
        _stop_all(release, rerun)

    release = threading.Event()
    asking_read = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在重新生成复盘",
                            quit_note=_RERUN_NOTE, asks_on_quit=True)
    plain = BrainTask(_blocking(release), client_factory=_FakeClient, label="取会话记录",
                      quit_note="读请求说的这句不该出现")
    _start_all(asking_read, plain)
    try:
        assert brain_tasks.asking_tasks() == [asking_read]
        assert brain_tasks.busy_quit_note() == _RERUN_NOTE
    finally:
        _stop_all(release, asking_read, plain)
    assert brain_tasks.busy_quit_note() == ""


# ── 2026-09-27 第二轮 S7 第三轮复核 #212：`interrupting_tasks()` 要有生产调用方 ─────────────────
# 原先它只被用例与注释提到（壳层按 `asking_tasks()` 问，那边自己又写了一份「举了 `interrupts_on_quit`
# 且在跑」），而好几处注释说壳层在用它——改 × 逻辑的人照着注释去改它，改了不生效。
# 定下的：`asking_tasks()` 会被中断的那一半就取自它，它唯一的生产调用方是 `asking_tasks()`。

def test_asking_tasks_takes_the_interrupted_half_from_interrupting_tasks(monkeypatch) -> None:
    """`asking_tasks()` 走 `interrupting_tasks()`：换掉后者，前者跟着变——「被中断」怎么数只此一处。"""
    sentinel = object()
    monkeypatch.setattr(brain_tasks, "interrupting_tasks", lambda: [sentinel])
    assert brain_tasks.asking_tasks() == [sentinel]


def test_a_task_with_both_flags_is_asked_about_once() -> None:
    """两个旗都举的只算一次（确认框按这一份决定问不问，重复算不出错，但名单不该有两份同一个任务）。"""
    release = threading.Event()
    both = BrainTask(_blocking(release), client_factory=_FakeClient, label="正在上传录音",
                     writes=True, quit_note=_OWN_NOTE, interrupts_on_quit=True, asks_on_quit=True)
    _start_all(both)
    try:
        assert brain_tasks.interrupting_tasks() == [both]
        assert brain_tasks.asking_tasks() == [both]
        both.interrupts_on_quit = False                         # 按了停止：只剩 asks_on_quit 那一格
        assert brain_tasks.asking_tasks() == [both]
    finally:
        _stop_all(release, both)
    assert brain_tasks.asking_tasks() == []


def test_only_asking_tasks_calls_interrupting_tasks_in_production_code() -> None:
    """按语法树找调用（注释与文档字符串里的提法不算）：生产代码里调 `interrupting_tasks()` 的只有
    `brain_tasks.asking_tasks`。壳层要是改回直接调它，重新生成复盘跑着时 × 就又不问了（#124）。"""
    import ast

    callers = []
    files = [ROOT / "main.py"]
    for sub in ("activity", "bll", "ui"):
        files.extend(sorted((ROOT / sub).rglob("*.py")))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name == "interrupting_tasks":
                    callers.append((path.relative_to(ROOT).as_posix(), fn.name))
    assert set(callers) == {("activity/brain_tasks.py", "asking_tasks")}
