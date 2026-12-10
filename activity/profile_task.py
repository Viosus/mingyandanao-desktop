# -*- coding: utf-8 -*-
"""后台总结「使用画像」的定时与线程（2026-10-08，业务在 `bll/knowledge/profile.py`）。

用户：「这个总结在后台自动做，频率不能太高，占用必须极小，花费最好能控制一下。」
- **定时器只在真正启动这条路上起**（`main.py`，同补传上云那一条）：自检、截图、离屏用例都碰不到。
  启动后 `FIRST_DELAY_MIN` 分钟看第一眼（别跟开机那几趟后台抢），之后每 `check_every_min`（缺省 60）分钟看一眼。
- **看一眼只读本机一个小 JSON**（`profile.quick_due`，比时间）：没到钟点就什么都不做，不读日志、不连库、不联网。
- 到点了才起**一条**线程（`ProfileWorker`，最低优先级，以主窗口为父——关窗时 `stop_child_threads` 请它停、等它停；
  模型调用一秒内停得下来）；上一条还没跑完就不起第二条。
- 一个字都不上屏（铁律 12：不是人刚做的事，没有结果要报）；成没成只记日志。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QThread, QTimer

#: 启动后多久看第一眼（分钟）
FIRST_DELAY_MIN = 10


class ProfileWorker(QThread):
    """跑一次 `profile.run`。不碰任何控件。"""

    def __init__(self, owner: str, parent=None) -> None:
        super().__init__(parent)
        self._owner = owner
        self.result: tuple[bool, str] = (False, "")

    def request_stop(self) -> None:
        self.requestInterruption()

    def run(self) -> None:  # noqa: D401
        from bll.knowledge import profile

        self.result = profile.run(self._owner, should_stop=self.isInterruptionRequested)
        print(f"[profile] {self._owner}: {self.result[1]}", file=sys.stderr, flush=True)


class ProfileScheduler:
    """挂在主窗口上：定时看一眼、到点起线程。`start()` 只由 main.py 真正启动那条路调。"""

    def __init__(self, window) -> None:
        self._window = window
        self._worker: ProfileWorker | None = None
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.tick)
        self._stopped = False

    def stop(self) -> None:
        """关窗时调：不再看、不再起线程（已经在跑的那一条由 `stop_child_threads` 请停、等停）。"""
        self._stopped = True
        self._timer.stop()

    def start(self) -> None:
        from bll.knowledge import profile

        if not profile.AUTO:
            return
        self._timer.start(FIRST_DELAY_MIN * 60_000)

    def _again(self) -> None:
        from bll.knowledge import profile

        if not profile.AUTO or self._stopped:
            return
        self._timer.start(int(profile.settings()["check_every_min"]) * 60_000)

    def tick(self) -> bool:
        """看一眼；到点了就起线程。返回起没起。"""
        from bll.knowledge import profile
        from bll.knowledge.sources import current_owner_name

        if self._stopped:
            return False
        try:
            if self._worker is not None and self._worker.isRunning():
                return False
            owner = current_owner_name()
            if not profile.quick_due(owner):
                return False
            worker = ProfileWorker(owner, self._window)       # 以窗口为父：关窗时 stop_child_threads 等它
            worker.finished.connect(worker.deleteLater)
            worker.finished.connect(self._forget)
            self._worker = worker
            worker.start(QThread.Priority.LowestPriority)
            return True
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[profile] 定时检查出错：{exc!r}", file=sys.stderr, flush=True)
            return False
        finally:
            self._again()

    def _forget(self) -> None:
        self._worker = None
