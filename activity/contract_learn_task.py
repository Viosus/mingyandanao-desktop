# -*- coding: utf-8 -*-
"""每天后台拿「已制合同」改规则的定时与线程（2026-10-19，业务在 `bll/rules/contract_learn.py`）。

写法照 `activity/profile_task.py`（后台使用画像）：
- **定时器只在真正启动这条路上起**（`main.py`）：自检、截图、离屏用例都碰不到；启动后 `FIRST_DELAY_MIN` 分钟看第一眼
  （别跟开机那几趟后台抢），之后每 `check_every_min`（缺省 60）分钟看一眼。
- **看一眼只读本机一个小 JSON**（`contract_learn.quick_due`，比时间）：没到钟点就什么都不做，不连库、不联网。
- 到点了才起**一条**线程（`ContractLearnWorker`，最低优先级，以主窗口为父——关窗时 `stop_child_threads` 请它停、等它停；
  模型调用一秒内停得下来，试转那一步看 `should_stop`）；上一条还没跑完就不起第二条。
- 一个字都不上屏（铁律 12：不是人刚做的事）；干了什么只记日志。交上去的规则在知识库「AI 规矩」页签里等审。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QThread, QTimer

#: 启动后多久看第一眼（分钟）
FIRST_DELAY_MIN = 15


class ContractLearnWorker(QThread):
    """跑一轮 `contract_learn.run`。不碰任何控件。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.result: tuple[bool, str] = (False, "")

    def request_stop(self) -> None:
        self.requestInterruption()

    def run(self) -> None:  # noqa: D401
        from bll.rules import contract_learn

        self.result = contract_learn.run(should_stop=self.isInterruptionRequested)
        print(f"[contract_learn] {self.result[1]}", file=sys.stderr, flush=True)


class ContractLearnScheduler:
    """挂在主窗口上：定时看一眼、到点起线程。`start()` 只由 main.py 真正启动那条路调。"""

    def __init__(self, window) -> None:
        self._window = window
        self._worker: ContractLearnWorker | None = None
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.tick)
        self._stopped = False

    def stop(self) -> None:
        """关窗时调：不再看、不再起线程（已经在跑的那一条由 `stop_child_threads` 请停、等停）。"""
        self._stopped = True
        self._timer.stop()

    def start(self) -> None:
        from bll.rules import contract_learn

        if not contract_learn.AUTO:
            return
        self._timer.start(FIRST_DELAY_MIN * 60_000)

    def _again(self) -> None:
        from bll.rules import contract_learn

        if not contract_learn.AUTO or self._stopped:
            return
        self._timer.start(int(contract_learn.settings()["check_every_min"]) * 60_000)

    def tick(self) -> bool:
        """看一眼；到点了就起线程。返回起没起。"""
        from bll.rules import contract_learn

        if self._stopped:
            return False
        try:
            if self._worker is not None and self._worker.isRunning():
                return False
            if not contract_learn.quick_due():
                return False
            worker = ContractLearnWorker(self._window)        # 以窗口为父：关窗时 stop_child_threads 等它
            worker.finished.connect(worker.deleteLater)
            worker.finished.connect(self._forget)
            self._worker = worker
            worker.start(QThread.Priority.LowestPriority)
            return True
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[contract_learn] 定时检查出错：{exc!r}", file=sys.stderr, flush=True)
            return False
        finally:
            self._again()

    def _forget(self) -> None:
        self._worker = None
