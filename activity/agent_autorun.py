# -*- coding: utf-8 -*-
"""助手自己跑的定时与线程（2026-12-15，业务在 `bll/agent/autorun.py`）。

由来：用户 2026-12-15 要能自己建贴合自己工作流的助手，问「建好的助手怎么开始干活」时选了「还要能自己跑」
（挂在定时、新文件进来上）。这一份只管什么时候看一眼、起一条线程、跑完说一声；看什么、抢哪一次、怎么跑全在 bll。

写法照 `activity/contract_learn_task.py`：
- **定时器只在真正启动这条路上起**（`main.py`）：自检、截图、离屏用例都碰不到（`AUTO` 关着，`main._isolate_db_for_selftest`
  与 `tests/conftest.py` 各关一道）。启动后 `FIRST_DELAY_S` 秒看第一眼，之后最长 `poll_minutes` 分钟看一眼；
  下一个定时、还在攒的新文件更早到点就对准它（`autorun.sweep` 回的秒数）。
- **看一眼也不在界面线程上连库**：到点就起**一条**线程（`AutorunWorker`，以主窗口为父——关窗时 `stop_child_threads`
  请它停、等它停；模型那一轮看 `should_stop`），连库、抢、跑都在它里面；上一条还没跑完就不起第二条。
- 跑完一次（`ran`）：记一条手写待办（`TodoFeed.add_manual`，登录着存服务器、手机也看得见）+ 底栏一句，字由程序照这一轮的
  事件拼（`autorun.summary`）；停在确认卡上的、没跑成的带提醒时间（到点即提醒），跑完了的不带。对话页开着的话往列表里添一行，
  不重开眼前的对话。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QThread, QTimer, Signal

#: 自检、截图、离屏用例关着（见文件头）
AUTO = True
#: 启动后多久看第一眼（秒）：别跟开机那几趟后台抢
FIRST_DELAY_S = 60
#: 两次看之间最短隔多久（秒）
MIN_WAIT_S = 5


class AutorunWorker(QThread):
    """看一遍、该跑的跑（`autorun.sweep`）。不碰任何控件；每跑完一次发 `ran(RunResult)`。"""

    ran = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        #: 最晚多少秒后再看一遍（`sweep` 回的；没跑完就是 None）
        self.wait_s: float | None = None

    def request_stop(self) -> None:
        self.requestInterruption()

    def run(self) -> None:  # noqa: D401
        from bll.agent import autorun
        from bll.ai.chat_service import ChatService
        from bll.ai.tool_names import TOOL_NAME_ZH

        def make_service():
            return ChatService(tool_names=TOOL_NAME_ZH, should_stop=self.isInterruptionRequested)

        try:
            results, self.wait_s = autorun.sweep(make_service, should_stop=self.isInterruptionRequested,
                                                 on_result=self.ran.emit)
        except Exception as exc:  # noqa: BLE001 - sweep 不该抛；抛了也只进日志，等下一遍
            print(f"[autorun] 看一遍出错: {exc!r}", file=sys.stderr, flush=True)
            return
        if results:
            print(f"[autorun] 这一遍跑了 {len(results)} 次", file=sys.stderr, flush=True)


class AutorunScheduler:
    """挂在主窗口上：定时看一眼、起线程、跑完说一声。`start()` 只由 main.py 真正启动那条路调。"""

    def __init__(self, window) -> None:
        self._window = window
        self._worker: AutorunWorker | None = None
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        # 对准定时的那一下要准：粗计时器能早到 5%，早了就白看一遍
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.tick)
        self._stopped = False

    def start(self) -> None:
        if not AUTO:
            return
        self._timer.start(FIRST_DELAY_S * 1000)

    def stop(self) -> None:
        """关窗时调：不再看、不再起线程（已经在跑的那一条由 `stop_child_threads` 请停、等停）。"""
        self._stopped = True
        self._timer.stop()

    def tick(self) -> bool:
        """看一眼：能自己跑就起一条线程去看。返回起没起。"""
        if self._stopped or not AUTO:
            return False
        if self._worker is not None:
            return False                      # 上一条跑完会自己对准下一次
        try:
            from bll.agent import autorun

            if not autorun.allowed():
                self._again(None)
                return False
            worker = AutorunWorker(self._window)      # 以窗口为父：关窗时 stop_child_threads 等它
            worker.ran.connect(self._on_ran)
            worker.finished.connect(lambda w=worker: self._on_finished(w))
            worker.finished.connect(worker.deleteLater)
            self._worker = worker
            worker.start(QThread.Priority.LowPriority)
            return True
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[autorun] 定时检查出错: {exc!r}", file=sys.stderr, flush=True)
            self._again(None)
            return False

    def _on_finished(self, worker) -> None:
        if self._worker is worker:
            self._worker = None
        self._again(getattr(worker, "wait_s", None))

    def _again(self, wait_s) -> None:
        if self._stopped or not AUTO:
            return
        from bll.agent import autorun

        poll = float(autorun.settings()["poll_minutes"]) * 60
        wait = poll if wait_s is None else min(poll, max(float(MIN_WAIT_S), float(wait_s)))
        self._timer.start(int(wait * 1000))

    def _on_ran(self, result) -> None:
        """跑完一次：记待办、底栏说一句、对话页列表里添一行。哪一样做不成只进日志。"""
        from bll import clock
        from bll.agent import autorun

        said = autorun.summary(result)
        remind = clock.now_str()[:16] if (result.waiting or result.error or result.session_id is None) else ""
        feed = getattr(self._window, "_todo_feed", None)
        if feed is not None:
            try:
                feed.add_manual(said, remind)
            except Exception as exc:  # noqa: BLE001
                print(f"[autorun] 结果没记成待办: {exc!r}", file=sys.stderr, flush=True)
        footer = getattr(self._window, "_footer", None)
        if footer is not None:
            footer.notice(said)
        chat = getattr(self._window, "_chat", None)
        if chat is not None and result.session_id is not None:
            try:
                chat.add_autorun_session(result.session_id, result.title, result.mode_key)
            except Exception as exc:  # noqa: BLE001
                print(f"[autorun] 对话列表没添上: {exc!r}", file=sys.stderr, flush=True)
