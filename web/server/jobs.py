"""网页版的后台任务（2026-10-26 网页版第 0 期）：转格式、读图纸、核对、取件这类几秒到几分钟的活。

- 一家厂一个进程、一个任务器：重活一个线程池（缺省 2 件同时跑）、轻活一个（缺省 4 件）——同一台机器上
  pdfium 是全进程一把锁（`bll/pdfium_guard.py`），重活开多了只是排队抢锁。
- 提交时 `contextvars.copy_context()`：任务线程里 `bll.context.current()` 就是提交它的那个人（身份、按人存的文件）。
- 任务函数收一个 `Job`：`job.progress(...)` 报进度，`job.should_stop()` 交给 bll 那些带 `should_stop` 的入口，
  `job.emit(kind, data)` 发别的事件（比如转格式要人补格子时）。返回值是结果，抛出来的异常变成一句人话（`bll/errtext.said`）。
- 只有提交它的人看得见、停得了（`owner`）。做完的任务留 `keep_finished_minutes` 分钟再清。
- 事件按序号存在内存里，SSE 断了按序号接着推（`Last-Event-ID`），不丢不重。进程重启就没了——界面照实说这一件没做完。
"""

from __future__ import annotations

import contextvars
import logging
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

_LOG = logging.getLogger(__name__)

QUEUED, RUNNING, DONE, ERROR, STOPPED = "queued", "running", "done", "error", "stopped"
TERMINAL = frozenset({DONE, ERROR, STOPPED})
STOPPED_SAID = "已停下来了。"


class JobStopped(Exception):
    """任务函数自己发现被叫停时可以抛它：任务记成「已停下」，不算出错。"""


@dataclass
class Job:
    id: str
    owner: str
    kind: str
    state: str = QUEUED
    result: Any = None
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    events: list = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event, repr=False)
    _cond: threading.Condition = field(default_factory=threading.Condition, repr=False)

    def emit(self, kind: str, data: Optional[dict] = None) -> None:
        with self._cond:
            self.events.append({"seq": len(self.events) + 1, "event": kind, "data": dict(data or {})})
            self._cond.notify_all()

    def progress(self, **data) -> None:
        self.emit("progress", data)

    def should_stop(self) -> bool:
        return self._stop.is_set()

    def request_stop(self) -> None:
        self._stop.set()
        self.emit("stopping", {})

    def snapshot(self) -> dict:
        return {"id": self.id, "kind": self.kind, "state": self.state, "error": self.error,
                "result": self.result if self.state == DONE else None,
                "events": len(self.events)}

    def wait_events(self, after: int, timeout: float) -> list:
        """序号大于 `after` 的事件；没有就等到有、或等满 `timeout` 秒。"""
        with self._cond:
            if len(self.events) <= after and self.state not in TERMINAL:
                self._cond.wait(timeout)
            return list(self.events[after:])


class JobRunner:
    def __init__(self, *, heavy_workers: int = 2, light_workers: int = 4, keep_finished_s: float = 7200) -> None:
        self._heavy = ThreadPoolExecutor(max_workers=heavy_workers, thread_name_prefix="web-heavy")
        self._light = ThreadPoolExecutor(max_workers=light_workers, thread_name_prefix="web-light")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._keep = float(keep_finished_s)

    def submit(self, owner: str, kind: str, fn: Callable[[Job], Any], *, heavy: bool = False) -> Job:
        self._purge()
        job = Job(id=secrets.token_urlsafe(12), owner=owner, kind=kind)
        with self._lock:
            self._jobs[job.id] = job
        # 先记「排上队了」再交给线程池：反过来的话，线程跑得快时「开始了」会排在「排上队了」前面，序号就乱了
        job.emit("queued", {})
        ctx = contextvars.copy_context()
        pool = self._heavy if heavy else self._light
        pool.submit(ctx.run, self._run, job, fn)
        return job

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        if job.should_stop():
            self._finish(job, STOPPED, error=STOPPED_SAID)
            return
        job.state = RUNNING
        job.emit("started", {})
        try:
            result = fn(job)
        except JobStopped:
            self._finish(job, STOPPED, error=STOPPED_SAID)
            return
        except Exception as exc:  # noqa: BLE001 - 任务里任何异常都变成一句人话，原文进日志
            from bll.errtext import said

            _LOG.exception("后台任务 %s（%s）没做成", job.id, job.kind)
            self._finish(job, ERROR, error=said(exc))
            return
        if job.should_stop():
            self._finish(job, STOPPED, error=STOPPED_SAID)
            return
        job.result = result
        self._finish(job, DONE)

    def _finish(self, job: Job, state: str, *, error: str = "") -> None:
        job.state = state
        job.error = error
        job.finished_at = time.time()
        payload = {"state": state}
        if error:
            payload["error"] = error
        if state == DONE:
            payload["result"] = job.result
        job.emit(state, payload)

    def get(self, job_id: str, owner: str) -> Optional[Job]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        return job

    def list(self, owner: str) -> list:
        """这个人名下还记着的任务（在跑的与刚跑完、还没清掉的）。"""
        with self._lock:
            return [j for j in self._jobs.values() if j.owner == owner]

    def stop(self, job_id: str, owner: str) -> bool:
        job = self.get(job_id, owner)
        if job is None:
            return False
        if job.state not in TERMINAL:
            job.request_stop()
        return True

    def _purge(self) -> None:
        cutoff = time.time() - self._keep
        with self._lock:
            for key in [k for k, j in self._jobs.items() if j.state in TERMINAL and j.finished_at < cutoff]:
                del self._jobs[key]

    def shutdown(self) -> None:
        """进程退出时：叫停所有没做完的，等线程池收完。"""
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            if job.state not in TERMINAL:
                job.request_stop()
        self._heavy.shutdown(wait=True, cancel_futures=True)
        self._light.shutdown(wait=True, cancel_futures=True)


def stream(job: Job, *, after: int = 0, heartbeat_s: float = 15) -> Iterator[str]:
    """把任务事件写成 SSE 文本（`id` = 序号，断线按 `Last-Event-ID` 接着推）；到了终态那一条就停。"""
    from web.server.sse import comment, event

    sent = max(0, int(after))
    while True:
        batch = job.wait_events(sent, heartbeat_s)
        if not batch:
            if job.state in TERMINAL and sent >= len(job.events):
                return
            yield comment("ping")
            continue
        for item in batch:
            sent = item["seq"]
            yield event(item["event"], item["data"], event_id=item["seq"])
            if item["event"] in TERMINAL:
                return
