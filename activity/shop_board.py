# -*- coding: utf-8 -*-
"""车间：排单人电脑上的同步调度与后台线程（2026-12-02，业务在 `bll/shop/sync.py`）。

排单的人开着电脑版时，程序用他本人的 ERP 账号把生产任务单读进公司库、排成页、对上图纸、传上云——
平板与别的电脑看到的「最新」就是这台电脑最近一次同步到的。三种活，一次只跑一条线程，后来的排队：

- **同步**（`sync`）：定时那一趟（照 `scope` 算哪几张订单）与人点的那一趟（手输订单号，或「同步」）；
- **读已导入的任务单**（`pdf`）：没有 ERP 账号的厂、ERP 读不出逐行明细时的退路；
- **重新对图**（`rematch`）：排单的人改了这一单的图纸对应之后，不读来源、只把变了的任务单出新版。

写法照 `activity/contract_learn_task.py` 与 `inbox_board.py`：
- **定时器只在真正启动这条路上起**（`main.py` 调 `start()`）；自检、截图、离屏用例把 `AUTO` 关着，一条线程都不起。
- **看一眼不连库、不联网**（`can_auto`）：没登录 / 岗位没有「排单」/ 本厂资料没有 ERP 地址 / 这台电脑没存 ERP 账号，就什么都不做。
  是不是排单的人要读车间名单，在线程里判；判出不是就记住这个账号、之后不再起线程（换了账号重来）。
- 线程以主窗口为父：关窗时 `stop_child_threads` 叫它的 `request_stop`（顺手关掉 ERP 会话，等着的那一次请求马上断）、等它停。
- **定时那一趟一个字都不上屏**（铁律 12：不是人刚做的事）；人点的那一趟交回一句结果（`said`）。
- `SYNC = True` 时不起线程、当场跑完——测试的唯一开关（conftest 置上）。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QThread, QTimer, Signal

#: 定时同步的总开关：测试、自检、截图关着
AUTO = True
#: True = 不起线程、当场跑完（测试的唯一开关，同 `upload_tasks.SYNC`）
SYNC = False
#: 启动后多久同步第一趟（秒）：别跟开机那几趟后台抢
FIRST_DELAY_S = 90

KIND_SYNC = "sync"
KIND_PDF = "pdf"
KIND_REMATCH = "rematch"


@dataclass
class Job:
    kind: str = KIND_SYNC
    order_nos: tuple = ()            # 空 = 照 `sync.scope` 算（只对 sync）
    quiet: bool = False              # 定时那一趟：不上屏


@dataclass
class JobResult:
    ok: bool = False
    said: str = ""
    changed: bool = False
    stopped: bool = False
    not_planner: bool = False
    notes: list = field(default_factory=list)


def can_auto() -> bool:
    """定时那一趟值不值得起线程（不连库、不联网）：登录着（或单机）、岗位有「排单」、本厂资料有 ERP 地址、
    这台电脑存了 ERP 账号。"""
    try:
        from urllib.parse import urlsplit

        from bll.auth import features
        from bll.erp_api import account as erp_account
        from bll.erp_api.session import origin_of
        from bll.erp_web import configured_url
        from bll.shop import access

        if not features.allowed(access.FEATURE_PLAN):
            return False
        url = configured_url()
        if not url:
            return False
        host = urlsplit(origin_of(url)).hostname or ""
        return bool(erp_account.saved(host))
    except Exception as exc:  # noqa: BLE001 - 看一眼出错就当不同步，留一行
        print(f"[shop] 看能不能同步时出错：{exc!r}", file=sys.stderr, flush=True)
        return False


def run_job(job: Job, *, should_stop=None, progress=None, session_box: list | None = None) -> JobResult:
    """在调用它的线程上跑一件活：自己开库连接、自己开 ERP 会话。永不抛。
    `session_box`：开出来的 ERP 会话放进去，给 `request_stop` 关（等着的那一次请求马上断）。"""
    from bll import errtext
    from bll.shop import access, store, sync, text
    from bll.store import db

    out = JobResult()
    try:
        conn = db.connect()
    except OSError as exc:
        out.said = errtext.said(exc)
        return out
    try:
        try:
            viewer = access.viewer(conn)
        except store.ShopUnavailable as exc:
            out.said = errtext.said(exc)
            return out
        if not viewer.planner:
            out.not_planner = True
            out.said = text.NOT_PLANNER
            return out
        by = viewer.username
        if job.kind == KIND_REMATCH:
            for order_no in job.order_nos:
                got = sync.rematch_order(conn, order_no, by=by, should_stop=should_stop, progress=progress)
                _fold(out, got)
            return out
        if job.kind == KIND_PDF:
            for order_no in job.order_nos:
                got = sync.sync_order(conn, order_no, source=sync.SOURCE_PDF, by=by, should_stop=should_stop,
                                      progress=progress)
                _fold(out, got)
            return out
        from bll.erp_api.session import ErpError, open_session

        try:
            session = open_session()
        except ErpError as exc:
            out.said = text.SYNC_NOT_RUN.format(why=errtext.said(exc))
            return out
        if session_box is not None:
            session_box.append(session)
        try:
            got = sync.run(conn, session, order_nos=list(job.order_nos) if job.order_nos else None, by=by,
                           should_stop=should_stop, progress=progress)
        finally:
            try:
                session.close()
            except Exception:  # noqa: BLE001 - 已经被 request_stop 关过了
                pass
        out.ok = any(o.ok for o in got.orders) or not got.orders
        out.changed = got.changed()
        out.stopped = got.stopped
        out.said = got.orders[0].line() if len(got.orders) == 1 else got.said
        for one in got.orders:
            out.notes.extend(one.notes)
            if one.cloud_said and one.cloud_said not in out.notes:
                out.notes.append(one.cloud_said)
            for task_no, why in one.failed:
                out.notes.append(f"{task_no}：{why}")
        return out
    except Exception as exc:  # noqa: BLE001 - 线程里漏出去的错界面上一个字都没有，至少落成一句
        print(f"[shop] 同步出错：{exc!r}", file=sys.stderr, flush=True)
        out.ok = False
        out.said = errtext.said(exc)
        return out
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _fold(out: JobResult, got) -> None:
    out.ok = out.ok or got.ok
    out.changed = out.changed or got.changed()
    out.stopped = out.stopped or got.stopped
    out.said = got.line()
    out.notes.extend(got.notes)
    if got.cloud_said and got.cloud_said not in out.notes:
        out.notes.append(got.cloud_said)
    for task_no, why in got.failed:
        out.notes.append(f"{task_no}：{why}")


class ShopWorker(QThread):
    """跑一件活。不碰任何控件。"""

    progress = Signal(str)

    def __init__(self, job: Job, parent=None) -> None:
        super().__init__(parent)
        self.job = job
        self.result = JobResult()
        self._sessions: list = []

    def request_stop(self) -> None:
        self.requestInterruption()
        for session in list(self._sessions):
            try:
                session.close()
            except Exception:  # noqa: BLE001 - 关不掉就等它自己超时
                pass

    def run(self) -> None:  # noqa: D401
        self.result = run_job(self.job, should_stop=self.isInterruptionRequested, progress=self.progress.emit,
                              session_box=self._sessions)


class ShopBoard(QObject):
    """挂在主窗口上：定时同步、人点的同步、重新对图，一次一条线程。

    信号：`changed()` 库里的任务单变了（车间页重列）；`busy_changed(bool)`；`said(str)` 人点的那一趟的一句结果；
    `progress(str)` 正在读哪一张。"""

    changed = Signal()
    busy_changed = Signal(bool)
    said = Signal(str)
    progress = Signal(str)

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window
        self._worker: ShopWorker | None = None
        self._queue: list = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.tick)
        self._stopped = False
        self._not_planner = ""           # 判出不是排单的人的那个账号：换账号之前定时那一趟不再起线程
        self.last_notes: list = []       # 人点的那一趟附带的几句（哪张图纸没出成、页图没上云）

    # ---- 生灭 ----
    def start(self) -> None:
        """只由 main.py 真正启动那条路调。"""
        if AUTO and not self._stopped:
            self._timer.start(FIRST_DELAY_S * 1000)

    def stop(self) -> None:
        """关窗时调：不再定时、不再起线程；在跑的那一条请它停（等由 `stop_child_threads` 做）。"""
        self._stopped = True
        self._timer.stop()
        self._queue.clear()
        self.request_stop()

    def on_identity_changed(self) -> None:
        """换了账号 / 公司：重新判是不是排单的人；记着的图纸索引是上一个库的文件编号，丢掉。"""
        from bll.shop import sync

        self._not_planner = ""
        sync.forget_indexes()

    # ---- 状态 ----
    def is_busy(self) -> bool:
        worker = self._worker
        try:
            return worker is not None and worker.isRunning()
        except RuntimeError:
            return False

    def request_stop(self) -> None:
        worker = self._worker
        if worker is not None:
            try:
                worker.request_stop()
            except RuntimeError:
                pass

    # ---- 人点的 ----
    def sync_now(self, order_nos=()) -> None:
        self._submit(Job(KIND_SYNC, tuple(str(n) for n in order_nos or () if str(n).strip())))

    def read_pdf(self, order_nos) -> None:
        nos = tuple(str(n) for n in order_nos or () if str(n).strip())
        if nos:
            self._submit(Job(KIND_PDF, nos))

    def rematch(self, order_no: str) -> None:
        if str(order_no or "").strip():
            self._submit(Job(KIND_REMATCH, (str(order_no).strip(),)))

    # ---- 定时那一趟 ----
    def tick(self) -> bool:
        """看一眼；值得就排一趟安静的同步。返回排没排。"""
        if self._stopped or not AUTO:
            return False
        try:
            if self.is_busy() or self._queue or not can_auto():
                return False
            if self._not_planner and self._not_planner == self._who():
                return False
            self._submit(Job(KIND_SYNC, (), quiet=True))
            return True
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[shop] 定时同步出错：{exc!r}", file=sys.stderr, flush=True)
            return False
        finally:
            self._again()

    def _again(self) -> None:
        if self._stopped or not AUTO:
            return
        from bll.shop import config as shop_config

        self._timer.start(int(shop_config.settings()["sync"]["minutes"]) * 60_000)

    @staticmethod
    def _who() -> str:
        try:
            from bll.auth.service import current_identity

            return str(getattr(current_identity(), "username", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    # ---- 排队与线程 ----
    def _submit(self, job: Job) -> None:
        if self._stopped:
            return
        if SYNC:
            self._finish(job, run_job(job))
            return
        self._queue.append(job)
        self._pump()

    def _pump(self) -> None:
        if self._stopped or self.is_busy() or not self._queue:
            return
        job = self._queue.pop(0)
        worker = ShopWorker(job, self._window)            # 以窗口为父：关窗时 stop_child_threads 等它
        worker.progress.connect(self.progress)
        worker.finished.connect(lambda w=worker: self._on_finished(w))
        self._worker = worker
        self.busy_changed.emit(True)
        worker.start(QThread.Priority.LowPriority)

    def _on_finished(self, worker: ShopWorker) -> None:
        if self._worker is worker:
            self._worker = None
        try:
            job, result = worker.job, worker.result
            worker.deleteLater()
        except RuntimeError:
            return
        self._finish(job, result)
        if not self._queue:
            self.busy_changed.emit(False)
        self._pump()

    def _finish(self, job: Job, result: JobResult) -> None:
        if result.not_planner and job.quiet:
            self._not_planner = self._who()
        if result.changed:
            self.changed.emit()
        if not job.quiet:
            self.last_notes = list(result.notes)
            self.said.emit(result.said)
