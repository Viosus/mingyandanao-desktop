# -*- coding: utf-8 -*-
"""上传 / 导入的后台任务：把「登记 + 解析 + 上云」整条路从界面线程上挪下来，进度交回壳层（2026-09-27 #13b）。

为什么要有这个模块
------------------
用户 2026-09-27：「上传文件也有卡顿，要做系统性优化……上传的文件如果在上传中，给一个小的环形的进度条
说明进度」。查实在此之前**没有任何一处字节级进度**，而且每一次导入 / 上传都跑在界面线程上——
`importer.import_paths` 一路调到 `oss.put_object`，一份 20MB 的图纸传上去的几秒钟里窗口就是「点了没反应」。
范式照抄 `check_activity._RunCheckWorker` 与 `activity/brain_tasks.py`：线程里只跑业务、不碰任何控件，
库连接在 `run()` 里面开、用完就关，结果与进度用信号交回主线程。

用法（页面那一侧；资源 / 核对 / 对话 / 整理四页已照此接上）
--------------------------------------------------------------
::

    from activity.upload_tasks import run_import

    def import_paths(self, paths):
        said_box = []
        run_import(self, paths, ctx=self.order_context(), label="正在上传",
                   on_done=lambda results, said, parsed_any: self._after_import(results, said, parsed_any))

`run_import` 把 `importer.import_paths` 装进一个 `UploadTask`：客户 / 合同号 / 单号从 `ctx` 里取
（与资源页、核对页原先自己调 `import_paths` 时给的那几个关键字一模一样），进度接到页面上壳层注进来的
`progress_sink`（底栏那枚环形进度），跑完清掉（`progress_done`），结果交给 `on_done(results, said, parsed_any)`
——没跑成也交（`results=[]`、`said` 是中文原因），**结果从不静默丢掉**。

`SYNC` 这一个测试缝
-------------------
既有的二十多处用例都是同步写的：调 `page.import_paths([...])` 立刻拿返回的那句话。页面挪到线程上之后，
它们拿到的会是「已开始上传」——于是留一个模块级开关 `SYNC`：为 True 时 `start()` **不起线程**，
在调用它的线程上当场把任务跑完、按同样的顺序发同样的信号（progress → done / failed → finished），
调用方写的 `on_done` 在 `start()` 返回之前就已经被调过。`tests/conftest.py` 用 autouse 夹具把它钉成 True；
要验证真线程的用例自己 monkeypatch 回 False（`tests/test_upload_progress.py` 有一条）。**只此一个缝**，
别再在页面里另写「测试时同步跑」的分支。

三条规矩
--------
1. **收尾（清进度圈、放开按钮）挂在 `finished` 上，不挂在 `done` 上**（同 brain_tasks 规矩 1）：
   `done` / `failed` 只在跑完时发一次，哪条路漏了，挂在它们上面的圈就永远转着。
2. **进度回调在工作线程上被调**：`UploadTask._emit_progress` 只发信号；接信号的必须是主线程 QObject 的方法
   （底栏的 `set_progress` 就是），Qt 会自动排队送到主线程。别把 lambda 直接接到 `progress` 上去改控件。
3. **任务不可中途打断**：`oss.put_object` 一次 PUT 是阻塞的，中间打断等于传了半份
   还不记键。`wait_all` 只是等（它会挂一次 `requestInterruption`，但没有哪个 job 去看那面旗——留着只为
   与 brain_tasks 同形，将来有能打断的 job 时用），**没有总上限**：httpx 的 60 秒超时只管单次连接 / 读 / 写
   停下来多久，流式上传每一块各算各的，一整批还要逐份解析——大文件在慢线路上要好几分钟（0.9.0 放行审）；退出程序时壳层 `closeEvent`
   传 `None` 等到全停、`main._run_event_loop` 在 `app.exec()` 之后再等一次
   （等 3 秒就放手、进程退出时析构一条还在跑的 QThread 就是 qFatal，brain_tasks 那条实测过）。

`run_import` 里那道「对方认不认 `progress`」的判断
--------------------------------------------------
几份既有用例把 `importer.import_paths` 换成了**不认 `progress` 关键字**的假件
（`tests/test_check_cloud_folder_offscreen.py::fake_import`），而这里要它们在页面接上线程之后一字不改照样过。
所以 `_accepts_progress` 看一眼签名：认就传、不认就不传（那时只是没有进度圈，导入本身照跑）。
这不是给生产代码留的退路——真的 `import_paths` 一直认。
"""

from __future__ import annotations

import inspect
import sys
import traceback
from typing import Any, Callable, Optional

from PySide6.QtCore import QElapsedTimer, QThread, QTimer, Signal

from bll import errtext

#: 正在跑的任务（强引用：没有 parent 的 QThread 在跑的时候被 Python 回收会直接崩）
_LIVE: set = set()

#: 测试缝（见文件头）：True 时 `start()` 在调用它的线程上当场跑完、同步发同样的信号
SYNC = False

#: 没给 label 时的通用说法
_DEFAULT_LABEL = "上传"


class UploadTask(QThread):
    """跑一次 `job(conn, progress_cb)`，把 `(结果, 中文一句话, 有没有解析出东西)` 交回主线程。

    `job` 返回 `(payload, said, flag)` 三元组（`importer.import_paths` 正是这个形状）；返回别的东西时
    按 `(它, "", False)` 交出去。`progress_cb(已传字节, 总字节, 正在传的文件名)` 由 job 在工作线程上调。
    """

    #: (已传字节, 总字节, 正在传的文件名)
    #: (已传字节, 总字节, 正在传的文件名, 这一趟在干什么)——第四格是任务的 label（「正在上传」/「正在取回文件」…），
    #: 底栏拿它当动词：取回云端文件时圈旁边写着「正在上传」是假话（2026-09-27 复核实跑）
    progress = Signal(int, int, str, str)
    #: (结果, 中文一句话, 有没有解析出东西)
    done = Signal(object, str, bool)
    #: 没跑成：打不开数据库 / job 抛了。参数是中文原因，堆栈只进日志
    failed = Signal(str)

    def __init__(self, job: Callable[..., Any], *, label: str = "", transfer: bool = True,
                 ask_on_quit: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._job = job
        self.label = str(label or "")
        #: 这一趟是不是在搬字节（上传 / 取回）：退出确认那句话按它说「还没传完」还是「还没做完」
        self.transfer = bool(transfer)
        #: 关窗时要不要为它先问一句（2026-10-04 第四波：进文件夹、列文件夹这类只读的一两秒的活不问——
        #: 原先一双击就点 × 会弹「打开文件夹还没做完」，还可能顶掉真在上传的那一趟的说法）。不问也照样等它停
        self.ask_on_quit = bool(ask_on_quit)
        self.finished.connect(self._forget)

    # ------------------------------------------------------------------ 线程里

    def run(self) -> None:  # noqa: D102
        self._execute()

    def _execute(self) -> None:
        """真正干活的那一段；`run()`（线程上）与 `SYNC` 的 `start()`（当场）都走它。"""
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - 连不上库的原因五花八门，一条都不许让线程带着异常死掉
            # `DbUnavailable` 是 OSError、带中文原因（照说）；SQLite 那条路抛的是 `sqlite3.OperationalError`
            # （2026-09-27 复核抓到：只接 OSError 时它从 run() 里漏出去，Qt 只在 stderr 打一行英文，页面上
            # 「已开始导入…」之后再没有一句话——「全程没有一句话」那一族）
            print(f"[upload_tasks] 任务「{self.label or _DEFAULT_LABEL}」连库失败：{type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)
            # 结果 + 原因（2026-09-28 铁律 12：不接「请检查数据盘后重试」这类下一步）
            why = errtext.said(exc) if isinstance(exc, OSError) and errtext.said(exc) else "打不开数据库"
            self.failed.emit(f"{self.label or _DEFAULT_LABEL}没做成：{why}")
            return
        try:
            result = self._job(conn, self._emit_progress)
        except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
            print(f"[upload_tasks] 任务「{self.label or _DEFAULT_LABEL}」出错：{type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)
            traceback.print_exc(file=sys.stderr)
            # 结果（原因只进日志：异常名不上屏，铁律 6）；原先接「请重试；若反复出现请联系管理员」，
            # 2026-09-28 铁律 12 删掉
            self.failed.emit(f"{self.label or _DEFAULT_LABEL}时出错了。")
            return
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 关不上也不该把结果吞掉
                pass
        payload, said, flag = _unpack(result)
        self.done.emit(payload, said, flag)

    def _emit_progress(self, done: int, total: int, label: str = "") -> None:
        try:
            self.progress.emit(int(done), int(total), str(label or ""), str(self.label or _DEFAULT_LABEL))
        except (TypeError, ValueError):
            pass          # 上游给了个怪值：少报一次进度，不能把上传本身拖黄

    # ------------------------------------------------------------------ 主线程里

    def start(self, *args: Any) -> None:  # noqa: D102
        if SYNC:
            # 测试缝：当场跑完，信号顺序与线程那条路一致（progress → done / failed → finished）
            self._execute()
            self.finished.emit()
            return
        _LIVE.add(self)
        super().start(*args)

    def _forget(self) -> None:
        if SYNC:
            _LIVE.discard(self)
            return
        # 同 brain_tasks：先等线程真退出，再排到事件队列最后才松手——页面接在 finished 上的收尾槽
        # 排在后面，这里当场松手的话 Python 就把这个 QThread 回收了，排队的信号送给一个没了的发送者
        if self.isRunning():
            self.wait(2000)
        QTimer.singleShot(0, self._drop)

    def _drop(self) -> None:
        _LIVE.discard(self)


def _unpack(result: Any) -> tuple:
    if isinstance(result, tuple) and len(result) == 3:
        payload, said, flag = result
        return payload, str(said or ""), bool(flag)
    return result, "", False


def live_tasks() -> list:
    """还没跑完的任务（测试与退出确认用）。"""
    return [t for t in list(_LIVE) if t.isRunning() or not t.isFinished()]


def busy_reason() -> str:
    """有上传在跑时返回它的 label（退出确认框用）；没有返回空串。"""
    task = _busy_task()
    return (task.label or _DEFAULT_LABEL) if task is not None else ""


def _busy_task():
    """退出确认要说的那一趟：只看要问的（`ask_on_quit`）；好几趟在跑时**先说真在搬字节的**——
    「还没传完」比「还没做完」要紧，别让一趟只读的活把正在上传的那一趟的话顶掉。"""
    running = [t for t in list(_LIVE) if t.isRunning() and getattr(t, "ask_on_quit", True)]
    for task in running:
        if getattr(task, "transfer", True):
            return task
    return running[0] if running else None


def busy_quit_note() -> str:
    """退出确认框那一句；没有上传在跑返回空串。

    **不许写一个没人兜着的上限**（0.9.0 放行审：原先写「最多约 60 秒」，而 60 秒超时只管单次读写
    停顿，一整批大文件在慢线路上要好几分钟；窗口先收起、进程在后台等，人以为卡死就会去杀进程或再开一份）。
    """
    label = busy_reason()            # 说的是哪一趟：只认这一处（几份用例换的就是它）
    if not label:
        return ""
    task = _busy_task()
    if task is not None and not getattr(task, "transfer", True):
        # 不搬字节的活（明言AI 解析入库之后的自动核对，2026-10-04）：说「还没传完」是假话
        return f"{label}还没做完；退出会等它做完再关，窗口先收起来，这一次的结果不再显示。"
    # 只说退出会怎样、要等多久（事实）：窗口先收起来那半句要留——人以为卡死就会去杀进程或再开一份
    return (f"{label}还没传完；退出会等它传完：文件大、份数多时要好几分钟，"
            "窗口先收起来、程序在后台传完再关，这一次的结果不再显示。")


def wait_all(timeout_ms: Optional[int] = 3000) -> bool:
    """等全部任务停下，最多等 `timeout_ms` 毫秒；**`None` = 等到全停**。全都停了返回 True。主线程调。

    退出程序时必须传 None（见文件头规矩 3）。上传不可中途打断，也没有总上限（见文件头规矩 3）。
    """
    tasks = list(_LIVE)
    for task in tasks:
        task.requestInterruption()
    if timeout_ms is None:
        for task in tasks:
            if task.isRunning():
                task.wait()
        return True
    timer = QElapsedTimer()
    timer.start()
    ok = True
    for task in tasks:
        left = max(0, int(timeout_ms) - int(timer.elapsed()))
        if task.isRunning() and not task.wait(left):
            ok = False
    return ok


def _accepts_progress(fn: Callable[..., Any]) -> bool:
    """`fn` 收不收 `progress=` 关键字（见文件头最后一节）。看不出签名的按「收」算——真的 import_paths 收。"""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    if "progress" in params:
        return True
    return any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def run_import(page, paths, *, ctx: Optional[dict], label: str = "正在上传",
               on_done: Callable[[Any, str, bool], Any]) -> UploadTask:
    """把一批文件导进 `ctx` 说的那一单，跑在 `UploadTask` 里；进度交给页面上壳层注入的 `progress_sink`。

    `ctx` 是 `order_context()` 那种字典（`customer` / `order_id` / `order_no`），
    关键字与资源页、核对页原先直接调 `importer.import_paths` 时给的一模一样。
    `on_done(results, said, parsed_any)` 成没成都会被调一次（没成时 `results=[]`、`said` 是原因）。
    返回那个任务（用例要等它、页面一般不用留）。
    """
    from bll.sources import importer

    path_list = [str(p) for p in (paths or [])]
    # 本机使用记录（2026-10-08，`bll/use_log.py`；后台画像读它）：只记从哪一页、导了几份，不记文件名
    from bll import use_log

    use_log.record("import", where=getattr(page, "page_title", "") or "", files=len(path_list))
    ctx = dict(ctx or {})
    customer = str(ctx.get("customer") or "")
    oid = ctx.get("order_id")
    order_id = int(oid) if oid is not None else None
    order_no = str(ctx.get("order_no") or "")

    def job(conn, report):
        fn = importer.import_paths          # 调用那一刻才取，用例 monkeypatch 得进来
        kwargs: dict = {"customer": customer, "order_id": order_id, "order_no": order_no}
        if _accepts_progress(fn):
            kwargs["progress"] = report
        return fn(conn, path_list, **kwargs)

    task = UploadTask(job, label=label)
    sink = getattr(page, "progress_sink", None)
    if callable(sink):
        task.progress.connect(sink)
    clear = getattr(page, "progress_done", None)
    if callable(clear):
        task.finished.connect(clear)       # 收尾挂 finished（规矩 1）
    task.done.connect(on_done)
    task.failed.connect(lambda said: on_done([], said, False))
    task.start()
    return task


def run_task(page, job: Callable[..., Any], *, label: str,
             on_done: Callable[[Any, str, bool], Any], transfer: bool = True,
             ask_on_quit: bool = True) -> UploadTask:
    """把任意一段 `job(conn, report)` 装进 `UploadTask` 跑（对话 / 整理 / 核对页取件那几处用，2026-09-27）。

    与 `run_import` 同一套接线：进度接页面上壳层注入的 `progress_sink`、跑完清掉（`progress_done`）、
    结果交给 `on_done(payload, said, flag)`，没跑成也交（`payload=[]`、`said` 是中文原因）。
    对话页导的是**一份**文件（`importer.import_file`）、格式页取回的是一条 files 行
    （`blobs.materialize`）或登记几份产物（`stores.register_export`）——都不是 `import_paths`，
    所以要这一个通用入口；`run_import` 只是它的一种 job。
    `job` 的 `report(已传字节, 总字节, 正在传的文件名)` 在工作线程上被调（文件头规矩 2）；
    报 `总字节 < 0` = 不知道总量（底栏的环像转圈一样转，不写百分比）。
    `transfer=False`：这一趟不搬字节（自动核对之类），退出确认里说「还没做完」而不是「还没传完」。
    `ask_on_quit=False`：只读的一两秒的活（进文件夹、列文件夹），关窗时不为它先问一句；照样等它停（`wait_all`）。
    """
    task = UploadTask(job, label=label, transfer=transfer, ask_on_quit=ask_on_quit)
    sink = getattr(page, "progress_sink", None)
    if callable(sink):
        task.progress.connect(sink)
    clear = getattr(page, "progress_done", None)
    if callable(clear):
        task.finished.connect(clear)       # 收尾挂 finished（规矩 1）
    task.done.connect(on_done)
    task.failed.connect(lambda said: on_done([], said, False))
    task.start()
    return task


def progress_kwargs(fn: Callable[..., Any], report: Callable[..., Any], name: str) -> dict:
    """给一个只报 `(已传, 总)` 两个数的 bll 函数（`import_file` / `materialize` / `register_export`）
    拼 `progress=` 关键字：对方认它就把文件名补上交给 `report`，不认（既有用例的假件）就不硬塞。"""
    if not _accepts_progress(fn):
        return {}
    return {"progress": lambda sent, total: report(sent, total, name)}
