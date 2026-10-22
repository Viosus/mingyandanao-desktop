"""收件齐了，后台先转一份合同草稿：资源页上的调度与线程（2026-10-21，业务在 `bll/formats/contract_draft.py`）。

用户拍板「做，草稿不登记」（见那边文件头）。这里只管什么时候排、一条线程一单一单转、转好了告诉页签：

- **什么时候排**：AI 收件箱某一单的结论变了（`InboxBoard.changed`）、或人进了某一单的文件夹，而这一单的状态片是
  「齐了」或「只缺可不填的」（`contract_draft.ready`）。同一单同一个状态只排一次（`_seen`），列表刷新几十遍也不重排；
  原件变没变、要不要真转由业务那一层看指纹决定（同样的原件不再花钱）。
- **一条线程**（`_DraftWorker`，最低优先级，以资源页为父——关窗时 `shutdown` 请它停、等它停；模型调用一秒内停得下来）：
  排着的一单一单转，前一单没转完不起第二条。用自己一条库连接，只读。
- **测试缝**：`AUTO = False`（`contract_draft.AUTO`）时收件箱触发的那条路不排；人点「重新转」照排。`SYNC = True` 时当场在
  界面线程上转完（只给用例用）。
- 一个字都不往提示条上写（不是人刚做的事）；页签上那一行摆的是数据（草稿叫什么、几点转好的、没转成的原因）。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QThread, Signal

#: 用例用：True = 当场在界面线程上转（不起线程）
SYNC = False


def _log(msg: str) -> None:
    print(f"[contract_drafts] {msg}", file=sys.stderr, flush=True)


class _DraftWorker(QThread):
    """一单一单地转（`contract_draft.make`）。不碰任何控件。"""

    begin = Signal(int)
    one = Signal(int, object)          # (订单 id, Made)

    def __init__(self, ids: list, force: set, parent=None) -> None:
        super().__init__(parent)
        self._ids = list(ids)
        self._force = set(force)

    def request_stop(self) -> None:
        self.requestInterruption()

    def run(self) -> None:  # noqa: D401
        _run_batch(self._ids, self._force, self.isInterruptionRequested, self.begin.emit, self.one.emit)


def _run_batch(ids, force, should_stop, on_begin, on_one) -> None:
    from bll.formats import contract_draft as cd
    from bll.store import db

    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库这一轮就算了，下一次触发再来
        _log(f"连不上库：{exc!r}")
        return
    try:
        for oid in ids:
            if should_stop():
                break
            on_begin(int(oid))
            made = cd.make(conn, int(oid), should_stop=should_stop, force=int(oid) in force)
            try:
                conn.rollback()            # 只读：别把一个读事务攥着跨过下一单的模型调用
            except Exception:  # noqa: BLE001
                pass
            on_one(int(oid), made)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


class DraftBoard(QObject):
    """资源页挂一个。`changed(订单 id)`：那一单的草稿状态变了（正在转 / 转好了 / 没转成 / 没了）。"""

    changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: list[int] = []
        self._force: set[int] = set()
        self._running: int | None = None
        self._worker: _DraftWorker | None = None
        #: 订单 id → 页签要摆的东西（`state` 的返回形状）；没有的到盘上读说明
        self._states: dict[int, dict] = {}
        #: 订单 id → 这一进程里转出来的 DocPlan（存进本单时问缺的那几格）
        self._plans: dict[int, list] = {}
        #: 订单 id → 上一次排它时的状态片（同一个状态只排一次）
        self._seen: dict[int, tuple] = {}
        self._closing = False

    # ------------------------------------------------------------ 排

    def consider(self, order_id, level: str, tag=None) -> bool:
        """收件箱那边这一单的状态是 `level`：够得上就排进去。返回排没排。`tag` 是这一单状态的指纹（同一个只排一次）。"""
        from bll.formats import contract_draft as cd

        if self._closing or not cd.AUTO or not cd.ready(level):
            return False
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return False
        mark = (str(level), tag)
        if self._seen.get(oid) == mark:
            return False
        self._seen[oid] = mark
        return self._enqueue(oid)

    def redo(self, order_id) -> bool:
        """人点「重新转」：不看指纹照转，排到最前。返回排没排。"""
        if self._closing:
            return False
        oid = int(order_id)
        self._force.add(oid)
        if oid in self._queue:
            self._queue.remove(oid)
        if self._running == oid:
            return False                   # 正在转这一单：转完就是新的
        self._queue.insert(0, oid)
        self._states[oid] = {"status": "queued", "files": [], "why": "", "made_at": ""}
        self.changed.emit(oid)
        self._kick()
        return True

    def _enqueue(self, oid: int) -> bool:
        if oid in self._queue or self._running == oid:
            return False
        self._queue.append(oid)
        self._kick()
        return True

    def _kick(self) -> None:
        if self._closing or not self._queue:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        ids, self._queue = list(self._queue), []
        force, self._force = set(self._force), set()
        if SYNC:
            _run_batch(ids, force, lambda: self._closing, self._on_begin, self._on_one)
            self._running = None
            return
        worker = _DraftWorker(ids, force, self)
        worker.begin.connect(self._on_begin)
        worker.one.connect(self._on_one)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start(QThread.Priority.LowestPriority)

    # ------------------------------------------------------------ 回来

    def _on_begin(self, oid: int) -> None:
        self._running = int(oid)

    def _on_one(self, oid: int, made) -> None:
        self._running = None
        if self._closing:
            return
        status = str(getattr(made, "status", "") or "")
        if status == "skipped":
            # 这一轮没轮到转（不够新、人已经转过、模型用不上）：页签照盘上那份说明摆（可能是上一回的草稿）
            self._states.pop(oid, None)
        else:
            meta = getattr(made, "meta", None) or {}
            self._states[oid] = {"status": status, "files": list(meta.get("files") or []),
                                 "why": str(getattr(made, "why", "") or meta.get("why") or ""),
                                 "made_at": str(meta.get("made_at") or ""),
                                 "sources": list(meta.get("sources") or [])}
            plans = list(getattr(made, "plans", None) or [])
            if plans:
                self._plans[oid] = plans
        self.changed.emit(int(oid))

    def _on_finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        self._running = None
        if not self._closing:
            self._kick()

    # ------------------------------------------------------------ 给页签

    def state(self, order_id, current_ids=None) -> dict | None:
        """页签要摆的：{"status": queued / running / ready / failed, "files": [{name, path, asks}], "why", "made_at",
        "stale"}；这一单没有草稿回 None。只读内存与本机那份说明，不连库。

        `current_ids` = 这一单文件夹里此刻的原件编号（页面手上那份文件列表，不连库）：和转草稿时的不一样就是
        `stale`（原件变了，2026-10-21 复核：原先照样摆「转好」、照样能存进本单）。给不出就不判。"""
        from bll.formats import contract_draft as cd

        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return None
        if self._running == oid:
            return {"status": "running", "files": [], "why": "", "made_at": "", "stale": False}
        got = self._states.get(oid)
        if got is None:
            meta = cd.read_meta(oid)
            if meta is None:
                return None
            got = {"status": str(meta.get("status") or "ready"), "files": list(meta.get("files") or []),
                   "why": str(meta.get("why") or ""), "made_at": str(meta.get("made_at") or ""),
                   "sources": list(meta.get("sources") or [])}
        out = dict(got)
        out["stale"] = cd.is_stale(out, current_ids)
        return out

    def plan_for(self, order_id, path: str):
        """这一份草稿是哪一份 DocPlan 落出来的（这一进程里转的才有；重启之后回 None）。"""
        st = self.state(order_id) or {}
        names = [str(f.get("path") or "") for f in st.get("files") or []]
        plans = self._plans.get(int(order_id)) or []
        try:
            i = names.index(str(path))
        except ValueError:
            return None
        return plans[i] if i < len(plans) else None

    def drop_file(self, order_id, path: str) -> None:
        """一份草稿存进本单了：从草稿里拿掉（全拿完了连说明一起删）。"""
        from bll.formats import contract_draft as cd

        oid = int(order_id)
        st = self.state(oid) or {}
        files = [f for f in st.get("files") or [] if str(f.get("path") or "") != str(path)]
        plans = self._plans.get(oid) or []
        names = [str(f.get("path") or "") for f in st.get("files") or []]
        if str(path) in names and len(plans) == len(names):
            plans = [p for p, n in zip(plans, names) if n != str(path)]
        from pathlib import Path

        for gone in (str(path), cd.companion_of(path)):     # 旁边那份编号对照图一起拿掉
            if not gone:
                continue
            try:
                Path(gone).unlink()
            except OSError:
                pass
        if files:
            st["files"] = files
            self._states[oid] = st
            self._plans[oid] = plans
            meta = cd.read_meta(oid)
            if meta is not None:
                meta["files"] = files
                try:
                    cd._write_meta(oid, meta)       # noqa: SLF001 - 同一个功能的两半
                except OSError:
                    pass
        else:
            cd.forget(oid)
            self._states.pop(oid, None)
            self._plans.pop(oid, None)
        self.changed.emit(oid)

    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def shutdown(self) -> None:
        """关窗时：不再排，在转的那一单请它停、等它停（模型调用一秒内停得下来）。"""
        self._closing = True
        self._queue = []
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.request_stop()
            worker.wait()
