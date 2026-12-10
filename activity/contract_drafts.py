"""整理功能在后台填单据：资源页上的调度与线程（2026-10-21 起的合同草稿；2026-11-21 起就是合同预览的底子）。

业务在 `bll/formats/contract_draft.py`（整理页那一条转法、同一套 AI 规则与闸门）。这里只管什么时候排、一条线程一件一件填、
填好了告诉页面：

- **一件 = (哪一单, 哪种版式)**。缺省只填合同；人在合同预览上把版式换成订单（或对账单）时才填那一种（2026-11-21 用户：
  「默认只出合同，客户切换预览格式的时候就填订单」）。
- **什么时候排**：① 人打开了这一单的文件夹 / 换了预览的版式（`want`，`opened=True`：不看「最近几天」、不看「人自己转过没有」）；
  ② AI 收件箱判某一单齐了（`consider`，只填合同，照旧只在那一单最近来过资料时）；③ 人点了预览上的「填写 / 重新填写」
  （`want(force=True)`：不看指纹，照现在的原件重填）。①② 只在设置成「打开文件夹就填」时排（`contract_draft.auto_fill`，
  2026-11-21 用户：「设置里面可以调，调成手动点一下才填，有些厂家对于成本控制有要求」）；③ 什么时候都排。
- **加了新文件就停下重来**（`files_changed`，2026-11-21 用户：「如果往里面加新文件，就自动停止正在运行的填表进程，重新根据
  新文件开始」）：在填的正是这一单，就请它停（模型调用一秒内停得下来），停完照新的原件把同一件排在最前面重填。
- **人离开了就不再排着**：另开了一个文件夹、换了版式，还没轮到的那几件自动填（①）扔掉；正在填的那一件照填完（填出来记在本机）。
- **一次只跑一条线程**（`_DraftWorker`，最低优先级，以本对象为父）：前一件没停透不起下一条——两条线程同时开 PDF、同时转
  同一单只会更卡；停下来的那一条等它自己跑完 `finished` 才交给 Qt 收（析构一条还在跑的 QThread 进程当场就没了，0xC0000409）。
  关窗时 `shutdown` 请它停、等它停。线程里用自己一条库连接，只读。
- **测试缝**：`contract_draft.AUTO = False` 时 ①② 不排（人点的 ③ 照排）；`SYNC = True` 时当场在界面线程上跑完（只给用例用）。
- 一个字都不往提示条上写（不是人刚做的事）；页面上摆的是数据（填好了没有、几点填的）与人点了之后的结果。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QThread, Signal

#: 用例用：True = 当场在界面线程上转（不起线程）
SYNC = False


def _log(msg: str) -> None:
    print(f"[contract_drafts] {msg}", file=sys.stderr, flush=True)


@dataclass
class _Job:
    oid: int
    layout: str = "contract"
    force: bool = False
    opened: bool = False

    @property
    def key(self) -> tuple:
        return (self.oid, self.layout)


class _DraftWorker(QThread):
    """填一件（`contract_draft.make`）。不碰任何控件。"""

    begin = Signal(int, str)
    one = Signal(int, str, object)          # (订单 id, 版式, Made)

    def __init__(self, job: _Job, parent=None) -> None:
        super().__init__(parent)
        self._job = job

    def request_stop(self) -> None:
        self.requestInterruption()

    def run(self) -> None:  # noqa: D401
        _run_one(self._job, self.isInterruptionRequested, self.begin.emit, self.one.emit)


def _run_one(job: _Job, should_stop, on_begin, on_one) -> None:
    from bll.formats import contract_draft as cd
    from bll.store import db

    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库这一件就算了，下一次触发再来
        _log(f"连不上库：{exc!r}")
        on_one(int(job.oid), job.layout, cd.Made(order_id=int(job.oid), status="failed", why="连不上数据库。"))
        return
    try:
        on_begin(int(job.oid), job.layout)
        made = cd.make(conn, int(job.oid), layout=job.layout, should_stop=should_stop, force=job.force,
                       opened=job.opened)
        try:
            conn.rollback()            # 只读：别把一个读事务攥着
        except Exception:  # noqa: BLE001
            pass
        on_one(int(job.oid), job.layout, made)
    except Exception as exc:  # noqa: BLE001 - 一件出错不拖垮调度
        _log(f"填 {job.oid}/{job.layout} 出错：{exc!r}")
        on_one(int(job.oid), job.layout, cd.Made(order_id=int(job.oid), status="failed", why="填这份单据的时候出错了。"))
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


class DraftBoard(QObject):
    """资源页挂一个。`changed(订单 id)`：那一单某一种版式的填写状态变了（排着 / 正在填 / 填好了 / 没填成 / 没了）。"""

    changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: list[_Job] = []
        self._running: _Job | None = None
        self._worker: _DraftWorker | None = None
        #: 停下来的那一件要不要照新的原件重来（`files_changed` / 人点了「重新填写」时正在填同一件）
        self._restart: _Job | None = None
        #: (订单 id, 版式) → 这一进程里最近一次的结果（`state` 的形状）；没有的到盘上读说明
        self._states: dict[tuple, dict] = {}
        #: 订单 id → 上一次排它时的状态片（收件箱那条路：同一个状态只排一次）
        self._seen: dict[int, tuple] = {}
        self._closing = False

    # ------------------------------------------------------------ 排

    def consider(self, order_id, level: str, tag=None) -> bool:
        """收件箱那边这一单的状态是 `level`：够得上就排一件合同。返回排没排。`tag` 是这一单状态的指纹（同一个只排一次）。"""
        from bll.formats import contract_draft as cd

        if self._closing or not cd.AUTO or not cd.auto_fill() or not cd.ready(level):
            return False
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return False
        mark = (str(level), tag)
        if self._seen.get(oid) == mark:
            return False
        self._seen[oid] = mark
        return self._enqueue(_Job(oid, "contract"), front=False)

    def want(self, order_id, layout: str = "contract", *, force: bool = False) -> bool:
        """合同预览要这一单这一种版式的底子（人打开了文件夹 / 换了版式；`force` = 人点了「填写 / 重新填写」）。
        返回排没排。设置成「点『填写』才填」时只有 `force` 才排。"""
        from bll.formats import contract_draft as cd

        if self._closing:
            return False
        if not force and (not cd.AUTO or not cd.auto_fill()):
            return False
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return False
        job = _Job(oid, cd.norm_layout(layout), force=bool(force), opened=True)
        # 人已经离开的那几件（另开了一个文件夹、换了版式）还没轮到就不填了：一路点过十个文件夹不该在后台排十次模型调用。
        # 人点过「填写」的、收件箱那条后台路排的照留；正在填的那一件照填完（填出来记在本机，回来就用得上）
        self._queue = [j for j in self._queue if j.force or not j.opened or j.key == job.key]
        if self._running is not None and self._running.key == job.key:
            if force:
                # 正在填同一件：人点了「重新填写」——停下来照现在的原件从头填
                self._restart = job
                self._stop_running()
            return False
        return self._enqueue(job, front=True)

    def files_changed(self, order_id) -> bool:
        """这一单文件夹里的原件变了（加了新文件 / 拿掉了一份）：正在填这一单就停下，照新的原件把同一件重新排在最前面。
        返回停没停。没在填这一单什么都不做（排着的那几件轮到时本来就照新的原件填）。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return False
        running = self._running
        if self._closing or running is None or running.oid != oid:
            return False
        if self._restart is None or self._restart.key != running.key:
            self._restart = _Job(running.oid, running.layout, force=running.force, opened=True)
        self._stop_running()
        return True

    def _stop_running(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.request_stop()

    def _enqueue(self, job: _Job, *, front: bool) -> bool:
        for i, old in enumerate(self._queue):
            if old.key == job.key:
                if job.force and not old.force:
                    self._queue[i] = job
                if front and i:
                    self._queue.insert(0, self._queue.pop(i))
                self._kick()
                return False
        if front:
            self._queue.insert(0, job)
        else:
            self._queue.append(job)
        self.changed.emit(job.oid)
        self._kick()
        return True

    def _kick(self) -> None:
        if self._closing or not self._queue:
            return
        if self._worker is not None:
            return                          # 前一件还没停透（包括请它停了、还没跑完的）：等 `finished`
        if SYNC:
            while self._queue and not self._closing:
                job = self._queue.pop(0)
                self._running = job
                _run_one(job, lambda: self._closing, self._on_begin, self._on_one)
                self._running = None
                if self._restart is not None:
                    self._queue.insert(0, self._restart)
                    self._restart = None
            return
        job = self._queue.pop(0)
        self._running = job
        worker = _DraftWorker(job, self)
        worker.begin.connect(self._on_begin)
        worker.one.connect(self._on_one)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start(QThread.Priority.LowestPriority)
        self.changed.emit(job.oid)

    # ------------------------------------------------------------ 回来

    def _on_begin(self, oid: int, layout: str) -> None:
        if self._running is None:
            self._running = _Job(int(oid), str(layout))

    def _on_one(self, oid: int, layout: str, made) -> None:
        key = (int(oid), str(layout))
        if self._closing:
            return
        status = str(getattr(made, "status", "") or "")
        if status == "skipped":
            # 这一件没轮到填（停下来了、不够新、人已经转过、模型用不上）：照盘上那份说明摆（可能是上一回填好的）
            self._states.pop(key, None)
        else:
            meta = getattr(made, "meta", None) or {}
            self._states[key] = {"status": status, "files": list(meta.get("files") or []),
                                 "why": str(getattr(made, "why", "") or meta.get("why") or ""),
                                 "made_at": str(meta.get("made_at") or ""),
                                 "sources": list(meta.get("sources") or [])}
        if SYNC:
            self.changed.emit(int(oid))

    def _on_finished(self) -> None:
        worker, self._worker = self._worker, None
        done = self._running
        self._running = None
        if worker is not None:
            worker.deleteLater()            # 跑完了才交给 Qt 收
        if self._closing:
            return
        if self._restart is not None:
            restart, self._restart = self._restart, None
            self._queue = [j for j in self._queue if j.key != restart.key]
            self._queue.insert(0, restart)
        if done is not None:
            self.changed.emit(done.oid)
        self._kick()

    # ------------------------------------------------------------ 给页面

    def state(self, order_id, current_ids=None, *, layout: str = "contract") -> dict | None:
        """这一单这一种版式的填写状态：{"status": queued / running / ready / failed, "files", "why", "made_at", "stale"}；
        什么都没有回 None。只读内存与本机那份说明，不连库。`current_ids` = 这一单文件夹里此刻的原件编号（不连库，
        页面手上那份）：和填的时候不一样就是 `stale`。给不出就不判。"""
        from bll.formats import contract_draft as cd

        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return None
        key = (oid, cd.norm_layout(layout))
        if self._running is not None and self._running.key == key:
            return {"status": "running", "files": [], "why": "", "made_at": "", "stale": False}
        if any(j.key == key for j in self._queue) or (self._restart is not None and self._restart.key == key):
            return {"status": "queued", "files": [], "why": "", "made_at": "", "stale": False}
        got = self._states.get(key)
        if got is None:
            meta = cd.read_meta(oid, key[1])
            if meta is None:
                return None
            got = {"status": str(meta.get("status") or "ready"), "files": list(meta.get("files") or []),
                   "why": str(meta.get("why") or ""), "made_at": str(meta.get("made_at") or ""),
                   "sources": list(meta.get("sources") or [])}
        out = dict(got)
        out["stale"] = cd.is_stale(out, current_ids)
        return out

    def shutdown(self) -> None:
        """关窗时：不再排，在填的那一件请它停、等它停（模型调用一秒内停得下来）。"""
        self._closing = True
        self._queue = []
        self._restart = None
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.request_stop()
            worker.wait()
