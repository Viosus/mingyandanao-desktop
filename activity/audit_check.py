"""「AI审单」审几个文件第 1 步「核对文件」的后台（2026-11-24，判据在 `bll/inbox/audit_flow.py`）。

用户：「先用核对功能确认文件之间信息对称」。就是核对页「按框核对」那一份（`bll/check/orchestrate.run_boxes`）：
**一份文件一个框**，`cross_box.compare_boxes` 两两比（编号小的那框当范本，同核对页）；一份也跑（框里那几条规则照查）。
走不走 AI 同核对页（`availability.llm_available()` 且岗位用得了「AI 核对」），AI 那条交 `should_stop`。
**只读文件，一个字节都不写**（不落库、不归档、不上云，同按框核对）；线程里不碰任何 Qt 控件，结果整包 emit 回主线程。

两个测试缝：`SYNC = True` 时 `start` 当场在调用线程上跑完（conftest 打开）；`AI = False` 时一律按模块核对（不问模型）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

#: 测试缝：True = 当场在调用线程上跑完（离屏用例）
SYNC = False
#: 测试缝：False = 第 1 步一律按模块核对
AI = True


def jobs_for(paths, names: dict | None = None) -> list:
    """一份文件一个框：[(框名, [路径])…]。框名是文件原名（同名的接「（2）」），报告里「在哪儿」写的就是它。"""
    names = names or {}
    seen: dict[str, int] = {}
    out = []
    for p in paths or ():
        label = str(names.get(str(p)) or Path(str(p)).name)
        n = seen.get(label, 0) + 1
        seen[label] = n
        out.append((label if n == 1 else f"{label}（{n}）", [str(p)]))
    return out


def use_ai() -> bool:
    """第 1 步走不走 AI：同核对页（模型用得上、岗位用得了「AI 核对」）。判不出按模块核对。"""
    if not AI:
        return False
    try:
        from bll.ai.availability import llm_available
        from bll.auth import features

        return bool(llm_available()[0]) and features.allowed("check.ai")
    except Exception:  # noqa: BLE001 - 判不出就不问模型
        return False


class CheckStepWorker(QThread):
    """按框核对一趟（`orchestrate.run_boxes`），交回 `BoxRun`。"""

    done = Signal(object)

    def __init__(self, jobs, *, ai: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._jobs = list(jobs or ())
        self._ai = bool(ai)
        self.result = None

    def start(self, *args) -> None:  # noqa: D102
        if SYNC:
            self.run()
            self.finished.emit()
            return
        super().start(*args)

    def run(self) -> None:  # noqa: D102
        from bll.check import orchestrate

        got = orchestrate.run_boxes(self._jobs, use_ai=self._ai,
                                    should_stop=self.isInterruptionRequested if self._ai else None)
        self.result = got
        self.done.emit(got)


__all__ = ["SYNC", "AI", "CheckStepWorker", "jobs_for", "use_ai"]
