"""「AI审单」页「审几个文件」的后台（2026-11-08，`bll/inbox/loose.py`）：几份散件读一轮、交出结论。

`LooseWorker(QThread, loose.pass_class())`：同资源页 `InboxWorker(QThread, Pass)` 的写法——活在 `bll/inbox/loose`（网页版
同一份），这里只把它交出的东西接到信号上、放进线程。`LooseBoard`：一页一份，管「现在审的是哪几份、最后那一份结论、
在不在读」，换了一组文件就停掉上一轮。

两个测试缝（同 `inbox_board`）：`SYNC = True` 时 `start` 当场在调用线程上跑完；conftest 缺省打开。

**人在页上填的答案**（2026-12-12，`bll/inbox/loose_answers`）：页面写完当场重算的那一份交给 `put_result`（照常发 `changed`、
不停后台那一轮——那一轮交结论之前重读答案）；`start(carry_from=)` 是框里的文件变了之前那一组的审单键，这一组还没有答案时抄过来。

**走到哪一步**（2026-11-24「AI审单」三步工作流程，`bll/inbox/audit_flow.py`）：`LooseBoard.phase_changed` 发
"items"（一开始：读文件、套清单）→ "review"（读完了：比客户标准与内控标准、判工厂能不能做）→ "done"（这一轮跑完）。
"review" 由 `LooseWorker` 覆盖的三个钩子（`_standards` / `_standards_scan` / `_capability`）进门先发——**只是电脑版这个子类**，
共享的 `bll/inbox/board.py`、`loose.py` 一个字没动（网页版、手机照用）。模型用不上时那一轮一个钩子都不走，从 items 直接到 done。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from bll.inbox import loose

#: 测试缝：True = 当场在调用线程上跑完（离屏用例）
SYNC = False

_Pass = loose.pass_class()


class LooseWorker(QThread, _Pass):
    """几份散件跑一轮（`bll/inbox/loose`），交出的东西接到信号上。"""

    #: 一份结论（InboxResult，`res.loose` 为真）
    evaluated = Signal(object)
    #: 正在读的份数；0 = 读完了
    reading = Signal(int)
    #: 整轮没跑成（中文原因）
    failed = Signal(str)
    #: 这一轮的一句结果（空 = 没事）
    said = Signal(str)
    #: 走到工艺那一截了（"review"，见文件头）
    phase = Signal(str)

    def __init__(self, file_ids=(), *, username: str = "", reread: bool = False, carry_from: str = "",
                 parent=None) -> None:
        QThread.__init__(self, parent)
        _Pass.__init__(self, file_ids, username=username, reread=reread, carry_from=carry_from)

    def start(self, *args) -> None:  # noqa: D102
        if SYNC:
            self._execute()
            self.finished.emit()
            return
        super().start(*args)

    def run(self) -> None:  # noqa: D102
        self._execute()

    def emit_evaluated(self, oid: int, res) -> None:  # noqa: D102
        self.result = res
        self.evaluated.emit(res)

    def emit_reading(self, oid: int, count: int) -> None:  # noqa: D102
        self.reading.emit(int(count))

    def emit_ai_said(self, oid: int, text: str) -> None:  # noqa: D102
        self.said.emit(str(text or ""))

    def emit_failed(self, text: str) -> None:  # noqa: D102
        self.failed.emit(str(text or ""))

    # ---- 走到工艺那一截（见文件头）：进门先报一声，再照原样跑
    def _standards(self, *args, **kwargs):  # noqa: D102
        self.phase.emit("review")
        return super()._standards(*args, **kwargs)

    def _standards_scan(self, *args, **kwargs):  # noqa: D102
        self.phase.emit("review")
        return super()._standards_scan(*args, **kwargs)

    def _capability(self, *args, **kwargs):  # noqa: D102
        self.phase.emit("review")
        return super()._capability(*args, **kwargs)


class LooseBoard(QObject):
    """一页一份：审的是哪几份、最后那一份结论、在不在读。"""

    #: 结论变了（InboxResult）
    changed = Signal(object)
    #: 在读 / 读完了
    busy_changed = Signal(bool)
    #: 整轮没跑成（中文原因）
    failed = Signal(str)
    #: 后台那一轮的一句结果
    said = Signal(str)
    #: 走到哪一步了："items" / "review" / "done"（见文件头）
    phase_changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._ids: list[int] = []
        self._username = ""
        self._result = None
        self._worker: LooseWorker | None = None
        self._busy = False
        self._dropped: dict = {}
        self._phase = ""

    def ids(self) -> list[int]:
        return list(self._ids)

    def result(self):
        return self._result

    def is_busy(self) -> bool:
        return self._busy

    def phase(self) -> str:
        return self._phase

    def start(self, file_ids, *, username: str = "", reread: bool = False, carry_from: str = "") -> None:
        """审这几份（换了一组就停掉上一轮）。`reread` = 人点了「让 AI 读一遍」。`carry_from` = 框里的文件变了之前那一组的
        审单键：这一组还没有人填的答案时把那一组的抄过来（2026-12-12，`loose.carry_answers`）。"""
        self.stop()
        self._ids = [int(i) for i in file_ids or ()]
        self._username = str(username or "")
        if not self._ids:
            self._result = None
            self.changed.emit(None)
            return
        worker = LooseWorker(self._ids, username=self._username, reread=reread, carry_from=carry_from, parent=self)
        # 每一条都认是不是**现在这一个**交来的：换了一组之后，上一个还在收尾的那一轮交来的结论 / 在读 / 那一句一律不收（2026-11-08 复审）
        worker.evaluated.connect(lambda res, w=worker: self._on_evaluated(w, res))
        worker.reading.connect(lambda n, w=worker: w is self._worker and self._set_busy(n > 0))
        worker.failed.connect(lambda text, w=worker: w is self._worker and self.failed.emit(text))
        worker.said.connect(lambda text, w=worker: w is self._worker and self._on_said(text))
        worker.phase.connect(lambda p, w=worker: w is self._worker and self._set_phase(p))
        worker.finished.connect(lambda w=worker: self._on_finished(w))
        self._worker = worker
        self._set_busy(True)
        self._set_phase("items")
        worker.start()

    def recheck(self) -> None:
        """照现有的读后记录重算一遍（读过的不再读）。"""
        if self._ids:
            self.start(self._ids, username=self._username)

    def reread(self) -> None:
        """「让 AI 读一遍」：读失败过的也重读、工厂能不能做整份重判。"""
        if self._ids:
            self.start(self._ids, username=self._username, reread=True)

    def stop(self) -> None:
        worker = self._worker
        if worker is not None:
            try:
                worker.request_stop()
            except RuntimeError:
                pass
        self._set_busy(False)

    def clear(self) -> None:
        self.stop()
        self._worker = None                     # 还在收尾的那一轮交来的一律不收
        self._ids = []
        self._result = None
        self._dropped = {}
        self._phase = ""
        self.changed.emit(None)

    def shutdown(self, wait_ms: int = 3000) -> None:
        """关窗口时：停掉在跑的那一轮、等它收尾。"""
        worker = self._worker
        self.stop()
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.wait(wait_ms)
            except RuntimeError:
                pass

    def put_result(self, res) -> None:
        """人在页上填了一格、当场零模型重算的那一份（2026-12-12，`actions.write_loose`）：换上、照常发 `changed`。
        后台那一轮还在跑也不停它——它交结论之前重读答案（`evidence.refresh_drafts`），交来的那一份带着人刚填的。"""
        if res is None or not getattr(res, "loose", False):
            return
        self._result = res
        self.changed.emit(res)

    def _on_evaluated(self, worker, res) -> None:
        if worker is not self._worker or res is None or not getattr(res, "loose", False):
            return
        self._result = res
        self._dropped = dict(getattr(getattr(worker, "data", None), "dropped", None) or {})
        self.changed.emit(res)

    def dropped(self) -> dict:
        """最后那一份没收的那几份：{原因: [编号]}（`loose.LooseData.dropped`）。"""
        return dict(self._dropped)

    def _on_said(self, text: str) -> None:
        if text:
            self.said.emit(text)

    def _on_finished(self, worker) -> None:
        if worker is self._worker:
            self._worker = None
            self._set_busy(False)
            self._set_phase("done")
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    def _set_phase(self, phase: str) -> None:
        if phase != self._phase:
            self._phase = phase
            self.phase_changed.emit(phase)

    def _set_busy(self, busy: bool) -> None:
        busy = bool(busy)
        if busy != self._busy:
            self._busy = busy
            self.busy_changed.emit(busy)


__all__ = ["SYNC", "LooseWorker", "LooseBoard"]
