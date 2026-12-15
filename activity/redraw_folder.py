"""资源页文件夹里的「自动制图」：后台认出手画图、卡片右上角冒键、点了照公司的绘图标准画成 DXF 存进这个文件夹（2026-12-09）。

用户：「现在的ai画图功能根本没有使用的入口，预想的是在订单文件夹里自动识别出需要画的图然后在文件的右上角冒出“自动制图”按键，
用户点击以后就可以自动制图保存进文件夹。」

业务在 `bll/formats/redraw_detect.py`（认图、存进文件夹）与 `bll/formats/redraw.py`（读图 → 确认 → 出图，整理页「手画图转绘」
同一条）。这里只管什么时候认、点了之后那一串：

- **认图**（`on_files`）：资源页摆出这一单的文件时交进来。这家公司没配绘图标准、岗位用不了「自动制图」、`redraw.detect` 关着
  ——什么都不做。否则起一条线程（最低优先级，以本对象为父）：先读公司库里认过的答案，再把没认过的（新的在前，最多
  `detect_max_files` 份）一份一份交给视觉模型；每认出一份发 `changed`，页面重摆那几张卡片。换了文件夹、离开文件夹，
  在跑的那一条请它停（停透了才交给 Qt 收），晚到的结果按代号丢掉。这一趟模型没认成的那几份本进程里不再认（下次开程序再来）。
- **点了**（`start`）：一条线程取回原件（`blobs.materialize`）、读图上的尺寸（`_DrawWorker` → `redraw.plan_redraw`，同整理页那一条；
  取不回来、没读成都交回原因，不会卡在「上一张还没画完」）
  → **确认窗**（`ui/widgets/redraw_dialog.RedrawDialog`：左原图、中参数、右预览，图上读来的数一律待核，人核过才出图——
  这一步不省：数不由模型静默落地，铁律 1～3）→ 程序照标准画、自检 → 后台登记进这个文件夹、上云（`redraw_detect.save_into_folder`）
  → 页面刷新，「文件」页签里多一份「草图名_转绘_时间.dxf」，那张卡片上的键收回去。一次只画一张。
- 关窗时 `shutdown`：请两条线程停、等它们停（析构一条还在跑的 QThread 进程当场就没了，0xC0000409）。
- 测试缝：`upload_tasks.SYNC` 为 True 时两条线程的活当场在界面线程上跑完；页面的 `_exec_dialogs` 为 False 时不弹确认窗
  （参数没有待核的、画得出才直接出，同整理页）。
会上屏的只有结果与原因（铁律 12），写在页面的提示条上。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QThread, Signal


def _log(msg: str) -> None:
    print(f"[redraw_folder] {msg}", file=sys.stderr, flush=True)


BUSY_SAID = "上一张还没画完。"
FETCHING_SAID = "正在取回这份图"
LABEL_SAVE = "正在存进文件夹"


class RedrawPlanWorker(QThread):
    """对内 / 对外绘图的前一半（2026-12-02，`bll/formats/redraw.plan_redraw`）：取这家公司那一份绘图标准、让视觉模型把图
    读成参数（没给图就是一张空表）。**不落文件**——确认窗只能在 GUI 线程上弹，人确认了主线程才出图。
    整理页「转 DXF」那两条与资源页「自动制图」（恒对内）同用这一个。"""

    done = Signal(object, str)      # (RedrawPlan, 没做成时的那一句)
    progress = Signal(str)

    def __init__(self, src: str, name: str, parent=None, *, which: str = "in") -> None:
        super().__init__(parent)
        self._src = src
        self._name = name
        self._which = which
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        from bll.formats.redraw import plan_redraw

        plan = plan_redraw(self._src or None, which=self._which, name=self._name,
                           should_stop=lambda: self._stop, progress=self.progress.emit)
        self.done.emit(plan, "" if plan.ok else plan.note)


def _fetch_and_plan(row: dict, should_stop, progress, which: str = "in", name: str = "") -> tuple:
    """取回原件（`blobs.materialize`，云端为真）、读图上的尺寸（`redraw.plan_redraw`）。回 (RedrawPlan 或 None, 没做成的那一句)。
    `which`：`in` 对内（缺省，卡片右上角那颗）/ `out` 对外（2026-12-14 订单助手「文件加工」那一题另出对外格式）。
    `name`：产物照它起名（`redraw_detect.source_name`，文件夹里同名不同内容的接上一级目录）；不给照 `name_of`。"""
    from bll.errtext import said
    from bll.formats import redraw, redraw_detect as rd
    from bll.store import blobs, db

    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001
        return None, rd.NO_FILE_SAID.format(why=said(exc))
    try:
        path, note = blobs.materialize(conn, row)
    except Exception as exc:  # noqa: BLE001
        return None, rd.NO_FILE_SAID.format(why=said(exc))
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    if not path:
        return None, rd.NO_FILE_SAID.format(why=note or "云端没有这份文件。")
    # 产物照原件的名字起（`redraw_detect.name_of`）：不给的话 plan 照取回来的缓存路径起，那是内容指纹名
    plan = redraw.plan_redraw(path, which=which, name=name or rd.name_of(row),
                              should_stop=should_stop, progress=progress)
    return plan, "" if plan.ok else plan.note


class _DrawWorker(QThread):
    """「自动制图」的前一半：取回原件、读图上的尺寸。不落文件（确认窗只能在 GUI 线程上弹）。"""

    done = Signal(object, str)      # (RedrawPlan 或 None, 没做成时的那一句)
    progress = Signal(str)

    def __init__(self, row: dict, parent=None, *, which: str = "in", name: str = "") -> None:
        super().__init__(parent)
        self._row = row
        self._which = which
        self._name = name
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例走 SYNC
        plan, why = _fetch_and_plan(self._row, lambda: self._stop or self.isInterruptionRequested(),
                                    self.progress.emit, self._which, self._name)
        self.done.emit(plan, why)


class _CheckWorker(QThread):
    """认一个文件夹里的图：先读认过的答案，再认没认过的。不碰任何控件。"""

    known = Signal(int, object)          # (代号, {文件编号: True / False})
    one = Signal(int, int, object)       # (代号, 文件编号, Verdict)

    def __init__(self, gen: int, files, tried, parent=None) -> None:
        super().__init__(parent)
        self._gen = gen
        self._files = list(files)
        self._tried = set(tried)

    def run(self) -> None:  # noqa: D401
        _check(self._gen, self._files, self._tried, self.isInterruptionRequested, self.known.emit, self.one.emit)


def _check(gen: int, files, tried, should_stop, on_known, on_one) -> None:
    from bll.formats import redraw_detect as rd
    from bll.store import db

    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库这一趟就算了，下次进文件夹再来
        _log(f"连不上库：{exc!r}")
        return
    try:
        verdicts = rd.known(conn, files)
        on_known(gen, dict(verdicts))
        todo = [f for f in rd.pending(files, verdicts) if int(f["id"]) not in tried]
        for f in todo:
            if should_stop():
                break
            verdict = rd.check_file(conn, f, should_stop=should_stop)
            try:
                conn.rollback()            # 读写都已提交或没写：别攥着一个事务
            except Exception:  # noqa: BLE001
                pass
            on_one(gen, int(f["id"]), verdict)
    except Exception as exc:  # noqa: BLE001 - 一趟出错不拖垮页面
        _log(f"认图出错：{exc!r}")
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


class RedrawFolder(QObject):
    """资源页挂一个。`changed(订单 id)`：那一单卡片上的「自动制图」变了（认出了一份 / 画完了一份）。"""

    changed = Signal(int)

    def __init__(self, page, *, say=None) -> None:
        super().__init__(page)
        self._page = page
        self._say_cb = say
        self._gen = 0
        self._oid = None
        self._files: list = []
        self._verdicts: dict = {}         # 这个文件夹里认过的：文件编号 → True / False
        self._tried: set = set()          # 本进程里模型没认成的那几份（不再认）
        self._worker = None
        self._again = False               # 在认的那一趟跑完再来一趟（这期间文件夹里的文件变了）
        self._plan_worker = None
        self._drawing = None              # 正在画的那一份 (订单 id, 文件行)
        self._closing = False

    # ------------------------------------------------------------ 给页面

    @staticmethod
    def active() -> bool:
        """这家公司、这个岗位现在认不认图（配了绘图标准、`orders.redraw` 能用、`redraw.detect` 开着）。"""
        from bll.formats import redraw_detect as rd

        return rd.allowed() and rd.enabled()

    def marks(self, oid=None) -> set:
        """这个文件夹里卡片上冒键的那几份（文件编号）。"""
        from bll.formats import redraw_detect as rd

        if oid is not None and oid != self._oid:
            return set()
        if not self._verdicts or not self.active():
            return set()
        return rd.marks(self._files, self._verdicts)

    def actions(self, oid=None) -> dict:
        """{文件编号: 「自动制图」}：交给 `card_text.file_cards(actions=)`。"""
        from bll.formats import redraw_detect as rd

        return {fid: rd.ACTION for fid in self.marks(oid)}

    def is_sketch(self, row) -> bool:
        """这一份认成了手画图（右键「自动制图」那一项摆不摆；画过的照样摆，可以再画一张）。"""
        try:
            return self.active() and self._verdicts.get(int(row.get("id"))) is True
        except (TypeError, ValueError, AttributeError):
            return False

    def on_files(self, oid, files) -> None:
        """资源页摆出了这一单的文件（`oid` 为 None = 不在某一单的文件夹里）：认过的读回来、没认过的排进后台。"""
        try:
            oid = int(oid) if oid is not None else None
        except (TypeError, ValueError):
            oid = None
        if oid != self._oid:
            self._gen += 1
            self._verdicts = {}
            self._again = False
            self._stop_worker()
        self._oid = oid
        self._files = [f for f in (files or ()) if isinstance(f, dict)] if oid is not None else []
        if self._closing or oid is None or not self._files or not self.active():
            return
        if self._worker is not None:
            self._again = True
            return
        self._kick()

    def _kick(self) -> None:
        from activity import upload_tasks

        gen, files, tried = self._gen, list(self._files), set(self._tried)
        if upload_tasks.SYNC:
            _check(gen, files, tried, lambda: self._closing, self._on_known, self._on_one)
            return
        worker = _CheckWorker(gen, files, tried, self)
        worker.known.connect(self._on_known)
        worker.one.connect(self._on_one)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start(QThread.Priority.LowestPriority)

    def _stop_worker(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()

    def _on_known(self, gen: int, verdicts) -> None:
        if self._closing or gen != self._gen:
            return
        before = self.marks()
        self._verdicts.update(verdicts or {})
        if self.marks() != before and self._oid is not None:
            self.changed.emit(self._oid)

    def _on_one(self, gen: int, fid: int, verdict) -> None:
        if self._closing or gen != self._gen:
            return
        sketch = getattr(verdict, "sketch", None)
        if sketch is None:
            self._tried.add(int(fid))
            return
        before = self.marks()
        self._verdicts[int(fid)] = bool(sketch)
        if self.marks() != before and self._oid is not None:
            self.changed.emit(self._oid)

    def _on_finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()            # 跑完了才交给 Qt 收
        if self._closing:
            return
        if self._again:
            self._again = False
            if self._oid is not None and self._files and self.active():
                self._kick()

    # ------------------------------------------------------------ 点了

    def _say(self, text: str) -> str:
        if callable(self._say_cb) and text:
            try:
                self._say_cb(text)
            except RuntimeError:
                pass                        # 页面已经被 Qt 收了
        return text

    def start(self, row, *, which: str = "in") -> str:
        """点了「自动制图」：后台取回原件、读图上的尺寸 → 确认窗 → 画 → 存进这个文件夹。返回中文一句话。
        `which`：`in` 对内（卡片右上角那颗恒对内）/ `out` 对外（订单助手「文件加工」那一题，2026-12-14）。"""
        from activity import upload_tasks
        from bll.auth import features
        from bll.formats import redraw, redraw_detect as rd

        if not rd.allowed():
            return self._say(features.hidden_said(rd.FEATURE))
        if not isinstance(row, dict) or row.get("id") is None:
            return self._say("没有选中文件。")
        if self._drawing is not None:
            return self._say(BUSY_SAID)
        oid = self._oid
        if oid is None:
            return self._say("不在某一单的文件夹里，没有画。")
        which = "out" if which == "out" else "in"
        if which == "in" and not rd.enabled():
            return self._say(redraw.NO_STANDARD_SAID)
        self._drawing = (int(oid), dict(row))
        name = rd.source_name(row, self._files)
        if upload_tasks.SYNC:
            plan, why = _fetch_and_plan(dict(row), lambda: self._closing, None, which, name)
            return self._say(self._on_planned(plan, why))
        worker = _DrawWorker(dict(row), self, which=which, name=name)
        worker.progress.connect(self._say)
        worker.done.connect(lambda plan, why: self._say(self._on_planned(plan, why)))
        worker.finished.connect(self._on_plan_finished)
        self._plan_worker = worker
        worker.start()
        return self._say(FETCHING_SAID)

    def _on_plan_finished(self) -> None:
        worker, self._plan_worker = self._plan_worker, None
        if worker is not None:
            worker.deleteLater()

    def _on_planned(self, plan, why: str) -> str:
        """读完了（界面线程）：弹确认窗，人点了「出图」才画；画成了在后台存进文件夹。"""
        from bll.dwg import redraw_review
        from bll.formats import redraw

        drawing = self._drawing
        if self._closing or drawing is None:
            return ""
        if plan is None or not getattr(plan, "ok", False):
            self._drawing = None
            return why or getattr(plan, "note", "") or redraw.CANCELLED_SAID
        spec = plan.spec
        if getattr(self._page, "_exec_dialogs", True):
            import ui.widgets.redraw_dialog as dialog_mod
            from PySide6.QtWidgets import QDialog

            parent = self._page.dialog_parent() if hasattr(self._page, "dialog_parent") else None
            dlg = dialog_mod.RedrawDialog(spec, plan.std, parent, image=plan.image, note=plan.note,
                                          pages=getattr(plan, "pages", None) or None,
                                          std_out=getattr(plan, "std_out", None))
            try:
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    self._drawing = None
                    return redraw.CANCELLED_SAID
                spec = dlg.spec()
            finally:
                dlg.deleteLater()
        else:
            status = redraw_review.status(spec, plan.std)
            if not status.can_draw:
                self._drawing = None
                return " ".join(s for s in (plan.note, status.said) if s)
        path, said = redraw.render_redraw(plan, spec)
        if not path:
            self._drawing = None
            return said
        return self._save(drawing[0], path, said)

    def _save(self, oid: int, path: str, drew: str) -> str:
        """画好的 DXF 在后台登记进这个文件夹、上云；完了页面刷新。"""
        from activity import upload_tasks
        from bll.formats import redraw_detect as rd

        outcome: list = []

        def job(conn, report) -> dict:
            # 手画图配了公共格式时出两份（公共格式 + 内部格式，2026-12-12），换行接着：一份一份登记
            fid, saids = None, []
            for one in [p for p in str(path).split("\n") if p]:
                kwargs = upload_tasks.progress_kwargs(rd.save_into_folder, report, one)
                got, said = rd.save_into_folder(conn, one, oid, **kwargs)
                fid = fid if fid is not None else got
                saids.append(said)
            return {"fid": fid, "said": " ".join(s for s in saids if s)}

        def done(payload, said: str, _flag) -> None:
            self._drawing = None
            text = (payload or {}).get("said") if isinstance(payload, dict) else ""
            line = " ".join(s for s in (drew, text or said) if s)
            outcome.append(line)
            if self._closing:
                return
            refresh = getattr(self._page, "refresh", None)
            if callable(refresh):
                try:
                    refresh()
                except RuntimeError:
                    return
            notify = getattr(self._page, "notify_stage_changed", None)
            if callable(notify):
                notify()
            self._say(line)
            if self._oid == oid:
                self.changed.emit(int(oid))

        upload_tasks.run_task(self._page, job, label=LABEL_SAVE, on_done=done)
        if outcome:                         # 当场跑完了（SYNC）
            return outcome[0]
        return LABEL_SAVE

    # ------------------------------------------------------------ 收尾

    def shutdown(self) -> None:
        """关窗时：不再认、不再画；两条线程请它停、等它停。"""
        self._closing = True
        for worker in (self._worker, self._plan_worker):
            try:
                if worker is not None and worker.isRunning():
                    if hasattr(worker, "request_stop"):
                        worker.request_stop()
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass
