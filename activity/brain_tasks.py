# -*- coding: utf-8 -*-
"""明言大脑的后台任务：每次访问服务器都放进一个 `BrainTask`（QThread）里跑（2026-09-25 P8a）。

为什么一定要线程
----------------
服务器在公网上，连接超时 5 秒、读超时 20 秒；放在主线程里跑，网络一抖整个窗口就「点了没反应」。
范式照抄 `check_activity._RunCheckWorker`：线程里只跑业务、不碰任何控件，结果用信号交回主线程。

用法（两页的作者照做）
----------------------
::

    from activity.brain_tasks import BrainTask, ReadGeneration

    self._reads = ReadGeneration()          # 页面上一个

    def _load(self):
        gen = self._reads.next()             # 读请求：先拿一个代次
        self._state.show_loading("正在从明言大脑取客户……")
        task = BrainTask(lambda c, cancel, progress: c.list_customers(q=self._q),
                         label="取客户列表")
        task.done.connect(lambda result, err, g=gen: self._on_loaded(g, result, err))
        task.finished.connect(self._on_task_finished)     # 收尾挂在 finished 上
        task.start()

    def _on_loaded(self, gen, result, err):
        if not self._reads.is_current(gen):
            return                           # 过期的读结果丢掉（人已经换了关键词 / 离开了）
        if err is not None:
            self._state.show_error(err, retry=self._load)
            return
        ...

    def _save(self):                         # 写请求：writes=True，结果**永远不丢**
        task = BrainTask(lambda c, cancel, progress: c.update_customer(cid, patch),
                         label="正在保存客户", writes=True)
        task.done.connect(self._on_saved)
        task.start()

四条规矩
--------
1. **收尾（停转圈、放开按钮）挂在 `finished` 上，不挂在 `done` 上**：`done` 只在跑完时发一次，
   万一哪条路没发（线程被杀、槽里抛了），挂在 `done` 上的转圈就永远转着（CLAUDE.md 2026-09-15）。
2. **读请求带代次，过期的结果丢掉**（`ReadGeneration`）：离开页面、换关键词、换账号都 `bump()`。
3. **写请求（保存、删除、改关联、勾待办）的结果永远不丢**：人点了「保存」，成没成都得告诉他；
   写成功之后再按需要刷新读的那部分。
4. **client 在线程里面建**（`client_factory` 缺省 `BrainClient.from_login`——它要读凭证与配置文件，
   也是一次磁盘 IO）；每个任务一个 client，用完就关。

生命周期
--------
- 不要把任务挂在会被删掉的控件上当 parent（小窗关了、线程还在跑，Qt 会在析构正在跑的线程时崩）：
  缺省 parent=None，模块级 `_LIVE` 集合握着强引用，start 时放进去、`finished` 时拿出来；
- 退出程序前壳层调 `wait_all(None)`：先请求中断，再**等到全停**（见 `wait_all` 那条实测）；
- `busy_reason()`：有写请求在跑时返回它的 label（退出确认框用：「正在保存客户，还没做完……」）。

退出时的「正在退出」开关（2026-09-25 P8a 第二轮复核 C32）
--------------------------------------------------------
壳层 `closeEvent` 里 `wait_all(None)` 等到全停之后，任务的 `done` 还排在事件队列里、要等 closeEvent
返回后才送到页面——页面照常收尾，于是又起新任务（客户页保存完重取列表、会话记录页写完重取），
而这时已经没人再等了，进程退出那一刻析构一条还在跑的 QThread → qFatal（0xC0000409）。
所以壳层在 `wait_all` 之前调 `begin_quit()`，打开之后 `BrainTask.start()` **不再起线程、什么都不发**
（人已经点了退出，这次看不到结果；收尾挂在 `finished` 上的转圈也不必停——窗口马上就没了）。
`main.py` 在 `app.exec()` 返回之后再 `wait_all(None)` 一次，兜住开关打开之前漏进来的。
`end_quit()` 只给用例与「新建了主窗口」用：同一个进程里后面的用例还要起任务。
"""

from __future__ import annotations

import sys
import traceback
from typing import Any, Callable, Optional

from PySide6.QtCore import QElapsedTimer, QThread, QTimer, Signal

from bll.brain.errors import FALLBACK_MSG, BrainError

#: 正在跑的任务（强引用：没有 parent 的 QThread 在跑的时候被 Python 回收会直接崩）
_LIVE: set = set()

#: 写请求没给 label 时 busy_reason 说的那句
_DEFAULT_WRITE_LABEL = "正在把改动存到明言大脑"

#: 程序正在退出（见文件头「正在退出」开关）：打开之后 `BrainTask.start()` 不再起线程
_QUITTING = False


def begin_quit() -> None:
    """程序要退出了：从此不再起新任务（壳层 closeEvent 在 `wait_all` 之前调）。"""
    global _QUITTING
    _QUITTING = True


def end_quit() -> None:
    """把「正在退出」关掉（用例与新建主窗口用；正常退出那条路上没人调它）。"""
    global _QUITTING
    _QUITTING = False


def quitting() -> bool:
    """是不是正在退出。"""
    return _QUITTING


def _default_client_factory():
    from bll.brain.client import BrainClient

    return BrainClient.from_login()


class BrainTask(QThread):
    """跑一次 `job(client, cancel, progress)`，把结果或 BrainError 交回主线程。"""

    #: (结果 | None, BrainError | None)——两者恰有一个非 None（job 自己返回 None 时两个都是 None）
    done = Signal(object, object)
    #: 进度的一句话（下载「正在下载录音（3.2 MB）」这类），job 调 `progress(text)` 发出
    progress = Signal(str)

    def __init__(self, job: Callable[..., Any], *, parent=None,
                 client_factory: Optional[Callable[[], Any]] = None,
                 label: str = "", writes: bool = False) -> None:
        super().__init__(parent)
        self._job = job
        self._client_factory = client_factory or _default_client_factory
        self.label = str(label or "")
        self.writes = bool(writes)
        self.finished.connect(self._forget)

    # ------------------------------------------------------------------ 线程里

    def run(self) -> None:  # noqa: D102
        client = None
        try:
            client = self._client_factory()
            result = self._job(client, self.isInterruptionRequested, self._emit_progress)
        except BrainError as err:
            self.done.emit(None, err)
        except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
            print(f"[brain_tasks] 任务「{self.label or '未命名'}」出错：{type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)
            traceback.print_exc(file=sys.stderr)
            self.done.emit(None, BrainError("server", FALLBACK_MSG))
        else:
            self.done.emit(result, None)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass

    def _emit_progress(self, text: str) -> None:
        self.progress.emit(str(text or ""))

    # ------------------------------------------------------------------ 主线程里

    def start(self, *args: Any) -> None:  # noqa: D102
        if _QUITTING:
            # 程序正在退出（C32）：排队送到的 done 里又想起一个任务——不起线程、什么都不发。
            # 起了也没人等它，进程退出时析构正在跑的 QThread 就是 qFatal
            print(f"[brain_tasks] 正在退出，不再发起「{self.label or '未命名'}」",
                  file=sys.stderr, flush=True)
            return
        _LIVE.add(self)
        super().start(*args)

    def cancel(self) -> None:
        """请求停下（job 拿到的 `cancel()` 从此返回 True）。下载会在下一块数据处停住。"""
        self.requestInterruption()

    def _forget(self) -> None:
        # `finished` 是线程收尾前发的、排队送到主线程；此刻线程可能还差最后一步没退出。
        # 先等它真退出，再**排到事件队列最后**才松手：页面接在 finished 上的收尾槽排在后面，
        # 这里要是当场松手，Python 就把这个 QThread 回收了，后面那几个排队的信号就送给了一个没了的发送者。
        if self.isRunning():
            self.wait(2000)
        QTimer.singleShot(0, self._drop)

    def _drop(self) -> None:
        _LIVE.discard(self)


def live_tasks() -> list:
    """还没跑完的任务（测试与退出确认用）。"""
    return [t for t in list(_LIVE) if t.isRunning() or not t.isFinished()]


def busy_reason() -> str:
    """有写请求在跑时返回它的 label（没给 label 用一句通用的）；没有返回空串。"""
    for task in list(_LIVE):
        if task.writes and task.isRunning():
            return task.label or _DEFAULT_WRITE_LABEL
    return ""


def wait_all(timeout_ms: Optional[int] = 3000) -> bool:
    """请求全部任务停下，最多等 `timeout_ms` 毫秒；**`None` = 等到全停**。全都停了返回 True。主线程调。

    **退出程序时必须传 None**（2026-09-25 P8a 复核两路都实测到）：等 3 秒就放手，而一次请求卡在网络上
    （读超时 20 秒）时线程还在跑，进程退出、Python 回收这个 QThread 的那一刻 Qt 直接 qFatal
    （0xC0000409，PySide6 与 PySide2 一样）。上限由请求自己的超时兜着（连接 5 秒 + 读 20 秒），
    下载每一块之间看中断标志——不会等到天荒。壳层等之前先把窗口藏起来，人看到的是「已经关了」。
    """
    tasks = list(_LIVE)
    for task in tasks:
        task.requestInterruption()
    if timeout_ms is None:
        for task in tasks:
            if task.isRunning():
                task.wait()
        return True
    timer = QElapsedTimer()
    timer.start()
    ok = True
    for task in tasks:
        left = max(0, int(timeout_ms) - int(timer.elapsed()))
        if task.isRunning() and not task.wait(left):
            ok = False
    return ok


class ReadGeneration:
    """读请求的代次：发请求前 `g = next()`，回来时 `is_current(g)` 不成立就丢掉结果。

    离开页面、换关键词、换账号时 `bump()`——之前发出去的读请求回来一律作废。
    **只给读请求用**：写请求的结果永远要交代给人（见文件头规矩 3）。
    """

    def __init__(self) -> None:
        self._gen = 0

    def next(self) -> int:
        self._gen += 1
        return self._gen

    def bump(self) -> None:
        self._gen += 1

    def is_current(self, gen: int) -> bool:
        return gen == self._gen

    @property
    def value(self) -> int:
        return self._gen
