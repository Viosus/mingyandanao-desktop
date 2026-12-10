"""车间页「打开任务单」那扇窗的控制器，外加车间页与它共用的后台跑法（2026-12-02 车间草稿本）。

定位
----
`ui/widgets/shop_sheet_window.ShopSheetWindow` 是纯视图（不碰库、不发网络、不起线程）。这里把它接上库：

- 打开：后台 `service.open_sheet` → 建窗（**非模态、以主窗口为父**）→ `show_sheet` → 再后台取这张单全部标注
  （`marks.all_marks`）→ `apply_marks`；同一张单再点一次只把已开的窗抬到前面（车间页按单号记着窗）。
- 要页图（`page_wanted(sha)`）→ 后台 `service.page_path` → `set_page_image`；取不回来 `say(那一句)`。
- 人写了东西（`ops_ready`）→ 排队，一批一批交给后台 `marks.append(..., device="电脑版")` → `settle` + `set_head`；
  `found=False` → `say(text.NO_SHEET)`。上一批没回来，后来的排在后面；一批最多 `me()["max_batch"]` 条。
  没交成（库断了）那一批放回队头，下一次轮询时再交——`marks.append` 按 client_id 查重，重交不会记两遍。
- 轮询：窗开着时每 `me()["poll_s"]` 秒后台 `service.follow(after=游标)` → `apply_marks` + `set_head`，`more` 为真马上再取；
  游标用回来的 `next`；上一趟没回来不发下一趟；`follow` 交回 None（这张单不再分到他）就说一句、停下；窗关了停。
- 版本换了（`reload_wanted`）→ 重新 `open_sheet` → `show_sheet`（窗不重建），标注从头取一遍。
- 岗位没有「勾单与标注」（`shop.mark`）时把 `writable` 置空交给窗——画布锁着、一笔都写不了（`features.py` 那把钥匙的门之一）。

后台一律 `upload_tasks.run_task(page, job, transfer=False)`：只读那几趟 `ask_on_quit=False`，记标注那一趟 `ask_on_quit=True`
（关窗时退出确认里问一句，照样等它停）。`upload_tasks.SYNC = True`（conftest 置上）时当场跑完——测试的唯一开关。
每一个 job 自己现判这个人是谁（`access.viewer`），不把上一刻的身份带进线程；库那边的错交回 `store.ShopUnavailable` 那一句。

窗上的字只有名字、数据与结果（铁律 12），一句都不在这里现拼：那几句都在 `bll/shop/text.py`。
Win7（Python 3.8 + PySide2）同一份：不写 3.9+ 的语法、`QTimer.singleShot` 两参数。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer

from bll import errtext

#: 后台任务的名字（底栏转圈旁边、退出确认里说「X 还没做完」用）
LABEL_OPEN = "打开任务单"
LABEL_MARKS = "读标注"
LABEL_PAGE = "取页图"
LABEL_WRITE = "记标注"
LABEL_FOLLOW = "看新标注"
#: 标注记的是哪种设备写的（`shop_marks.device`）
DEVICE = "电脑版"


def viewer_of(conn):
    """在后台线程里现判这个人在车间里是谁：交回 (Viewer, "") 或 (None, 那一句原因)。永不抛。"""
    from bll.shop import access, store

    try:
        v = access.viewer(conn)
    except store.ShopUnavailable as exc:
        return None, errtext.said(exc)
    if not v.ok:
        return None, v.why
    return v, ""


class BackgroundJobs:
    """一页（或一扇窗）在跑的后台活：`run(job(conn) -> dict, on_done(dict | None, 那一句))`，关窗时 `stop()` 等它们停。

    `job` 交回 dict（三格的元组会被 `upload_tasks` 拆开，别交元组）；没跑成（连不上库、job 抛了）时 `on_done(None, 原因)`。
    `stop()` 之后（页面在收尾）再回来的结果一律不摆。"""

    def __init__(self, page) -> None:
        self._page = page
        self._live: dict = {}
        self.closing = False

    def run(self, job, *, label: str, on_done, ask_on_quit: bool = False) -> bool:
        if self.closing:
            return False
        from activity import upload_tasks

        token = object()
        self._live[token] = None

        def done(payload, said, _flag) -> None:
            self._live.pop(token, None)
            if self.closing:
                return
            try:
                on_done(payload if isinstance(payload, dict) else None, str(said or ""))
            except RuntimeError:
                pass                      # 页面 / 窗已经被 Qt 收掉了

        task = upload_tasks.run_task(self._page, lambda conn, _report: job(conn), label=label, on_done=done,
                                     transfer=False, ask_on_quit=ask_on_quit)
        if token in self._live:
            self._live[token] = task
        return True

    def stop(self, *, wait: bool = True) -> None:
        """不再起新活；`wait` 时等在跑的那几件停（壳层收尾时调）。"""
        self.closing = True
        if not wait:
            return
        for task in list(self._live.values()):
            if task is None:
                continue
            try:
                task.wait()
            except RuntimeError:
                pass
        self._live.clear()


class SheetViewer(QObject):
    """一张任务单的查看窗与它的后台接线。车间页按单号记着它；窗关了调 `on_closed(单号)`。"""

    def __init__(self, page, sheet_id: int, *, can_mark: bool, poll_s: int, max_batch: int,
                 say, on_closed) -> None:
        super().__init__(page)
        self._page = page
        self._sid = int(sheet_id)
        self._can_mark = bool(can_mark)
        self._max_batch = max(1, int(max_batch or 1))
        self._say_page = say
        self._on_closed = on_closed
        self._jobs = BackgroundJobs(page)
        self._window = None
        self._cursor = 0
        self._queue: list = []
        self._sending = False
        self._following = False
        self._light = ""
        self._alive = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(1, int(poll_s or 4)) * 1000)
        self._timer.timeout.connect(self._poll)

    # ================================================================ 车间页调的

    def open(self, row_key: str = "") -> None:
        """打开它（已经开着就抬到前面）；`row_key` 给了点亮那一行（按流程卡号找到的）。"""
        if not self._alive:
            return
        if self._window is not None:
            self._window.show()
            self._window.raise_()
            self._window.activateWindow()
            if row_key:
                self._window.light_row(row_key)
            return
        self._light = str(row_key or "")
        self._load()

    def close(self) -> None:
        """关掉这扇窗、停轮询（不等在跑的那几件——它们回来时结果不摆）。"""
        window = self._window
        if window is not None and window.isVisible():
            window.close()                # 走 closed 信号那条路收尾
            return
        self._finish()

    def stop(self) -> None:
        """壳层收尾：关窗、停轮询，等在跑的那几件停。"""
        self.close()
        self._jobs.stop(wait=True)

    # ================================================================ 打开 / 重取

    def _load(self) -> None:
        sid = self._sid

        def job(conn) -> dict:
            from bll.shop import service, store, text

            v, why = viewer_of(conn)
            if v is None:
                return {"opened": None, "said": why}
            try:
                got = service.open_sheet(conn, v, sid)
            except store.ShopUnavailable as exc:
                return {"opened": None, "said": errtext.said(exc)}
            return {"opened": got, "said": "" if got else text.NO_SHEET}

        self._jobs.run(job, label=LABEL_OPEN, on_done=self._on_opened)

    def _on_opened(self, payload, said: str) -> None:
        from bll.shop import text

        if not self._alive:
            return
        opened = (payload or {}).get("opened")
        if not opened:
            msg = (payload or {}).get("said") or said or text.NO_SHEET
            if self._window is None:
                self._say_page(msg)
                self._finish()
            else:
                self._window.say(msg)
            return
        if not self._can_mark:
            opened = dict(opened, writable=[])
        first = self._window is None
        if first:
            self._build_window()
        self._window.show_sheet(opened)
        if first:
            self._window.show()
            self._window.raise_()
        if self._light:
            self._window.light_row(self._light)
            self._light = ""
        self._load_marks()

    def _build_window(self) -> None:
        from ui.widgets.shop_sheet_window import ShopSheetWindow

        window = ShopSheetWindow(self._page.window())
        window.page_wanted.connect(self._on_page_wanted)
        window.ops_ready.connect(self._on_ops)
        window.reload_wanted.connect(self._load)
        window.closed.connect(self._finish)
        self._window = window

    def _load_marks(self) -> None:
        sid = self._sid

        def job(conn) -> dict:
            from bll.shop import marks, store

            try:
                return {"marks": marks.all_marks(conn, sid)}
            except store.ShopUnavailable as exc:
                return {"error": errtext.said(exc)}

        self._jobs.run(job, label=LABEL_MARKS, on_done=self._on_marks)

    def _on_marks(self, payload, said: str) -> None:
        if not self._alive or self._window is None:
            return
        if payload is None or "error" in payload:
            self._window.say((payload or {}).get("error") or said)
            self._timer.start()
            return
        got = list(payload.get("marks") or [])
        self._window.apply_marks(got)
        if got:
            self._cursor = max(self._cursor, max(int(m.get("seq") or 0) for m in got))
        self._timer.start()

    # ================================================================ 页图

    def _on_page_wanted(self, sha: str) -> None:
        sid, sha = self._sid, str(sha or "")

        def job(conn) -> dict:
            from bll.shop import service, store

            v, why = viewer_of(conn)
            if v is None:
                return {"path": None, "said": why}
            try:
                path, msg = service.page_path(conn, v, sid, sha)
            except store.ShopUnavailable as exc:
                return {"path": None, "said": errtext.said(exc)}
            return {"path": str(path) if path else None, "said": msg}

        def done(payload, said: str) -> None:
            if not self._alive or self._window is None:
                return
            path = (payload or {}).get("path")
            if path:
                self._window.set_page_image(sha, path)
            else:
                self._window.say((payload or {}).get("said") or said)

        self._jobs.run(job, label=LABEL_PAGE, on_done=done)

    # ================================================================ 写

    def _on_ops(self, ops) -> None:
        self._queue.extend(o for o in (ops or []) if isinstance(o, dict))
        self._flush()

    def _flush(self) -> None:
        if not self._alive or self._sending or not self._queue:
            return
        batch = self._queue[:self._max_batch]
        del self._queue[:self._max_batch]
        self._sending = True
        sid = self._sid

        def job(conn) -> dict:
            from bll.shop import marks, store

            v, why = viewer_of(conn)
            if v is None:
                return {"error": why}
            try:
                got = marks.append(conn, v, sid, batch, device=DEVICE)
            except store.ShopUnavailable as exc:
                return {"error": errtext.said(exc)}
            return {"found": got.found, "results": list(got.results), "head": dict(got.head)}

        def done(payload, said: str) -> None:
            from bll.shop import text

            self._sending = False
            if not self._alive or self._window is None:
                return
            if payload is None or "error" in payload:
                self._queue[0:0] = batch          # 放回队头，下一次轮询时再交（按 client_id 查重，不会记两遍）
                self._window.say((payload or {}).get("error") or said)
                return
            if not payload.get("found"):
                self._window.say(text.NO_SHEET)
            else:
                self._window.settle(payload.get("results") or [])
                self._window.set_head(payload.get("head") or {})
            self._flush()

        if not self._jobs.run(job, label=LABEL_WRITE, on_done=done, ask_on_quit=True):
            self._sending = False
            self._queue[0:0] = batch

    # ================================================================ 轮询

    def _poll(self) -> None:
        if not self._alive or self._window is None:
            return
        self._flush()
        if self._following:
            return
        self._following = True
        sid, after = self._sid, self._cursor

        def job(conn) -> dict:
            from bll.shop import service, store

            v, why = viewer_of(conn)
            if v is None:
                return {"error": why}
            try:
                return {"follow": service.follow(conn, v, sid, after=after)}
            except store.ShopUnavailable as exc:
                return {"error": errtext.said(exc)}

        if not self._jobs.run(job, label=LABEL_FOLLOW, on_done=self._on_followed):
            self._following = False

    def _on_followed(self, payload, said: str) -> None:
        from bll.shop import text

        self._following = False
        if not self._alive or self._window is None:
            return
        if payload is None or "error" in payload:
            self._window.say((payload or {}).get("error") or said)
            self._timer.start()
            return
        got = payload.get("follow")
        if got is None:
            self._window.say(text.NO_SHEET)          # 这张单不再分到他：停下，不再问
            return
        self._window.apply_marks(got.get("marks") or [])
        self._window.set_head(got.get("head") or {})
        self._cursor = max(self._cursor, int(got.get("next") or 0))
        if got.get("more"):
            self._poll()
        else:
            self._timer.start()

    # ================================================================ 收尾

    def _finish(self) -> None:
        if not self._alive:
            return
        self._alive = False
        self._timer.stop()
        self._jobs.stop(wait=False)
        window, self._window = self._window, None
        if window is not None:
            try:
                window.deleteLater()
            except RuntimeError:
                pass
        self._on_closed(self._sid)
