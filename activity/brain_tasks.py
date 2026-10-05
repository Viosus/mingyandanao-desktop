# -*- coding: utf-8 -*-
"""明言大脑的后台任务：每次访问服务器都放进一个 `BrainTask`（QThread）里跑（2026-09-25 P8a）。

为什么一定要线程
----------------
服务器在公网上，连接超时 5 秒、读超时 20 秒；放在主线程里跑，网络一抖整个窗口就「点了没反应」。
范式照抄 `check_activity._RunCheckWorker`：线程里只跑业务、不碰任何控件，结果用信号交回主线程。

用法（两页的作者照做）
----------------------
::

    from activity.brain_tasks import BrainTask, ReadGeneration

    self._reads = ReadGeneration()          # 页面上一个

    def _load(self):
        gen = self._reads.next()             # 读请求：先拿一个代次
        self._state.show_loading("正在从明言大脑取客户……")
        task = BrainTask(lambda c, cancel, progress: c.list_customers(q=self._q),
                         label="取客户列表")
        task.done.connect(lambda result, err, g=gen: self._on_loaded(g, result, err))
        task.finished.connect(self._on_task_finished)     # 收尾挂在 finished 上
        task.start()

    def _on_loaded(self, gen, result, err):
        if not self._reads.is_current(gen):
            return                           # 过期的读结果丢掉（人已经换了关键词 / 离开了）
        if err is not None:
            self._state.show_error(err, retry=self._load)
            return
        ...

    def _save(self):                         # 写请求：writes=True，结果**永远不丢**
        task = BrainTask(lambda c, cancel, progress: c.update_customer(cid, patch),
                         label="正在保存客户", writes=True)
        task.done.connect(self._on_saved)
        task.start()

四条规矩
--------
1. **收尾（停转圈、放开按钮）挂在 `finished` 上，不挂在 `done` 上**：`done` 只在跑完时发一次，
   万一哪条路没发（线程被杀、槽里抛了），挂在 `done` 上的转圈就永远转着（CLAUDE.md 2026-09-15）。
2. **读请求带代次，过期的结果丢掉**（`ReadGeneration`）：离开页面、换关键词、换账号都 `bump()`。
3. **写请求（保存、删除、改关联、勾待办）的结果永远不丢**：人点了「保存」，成没成都得告诉他；
   写成功之后再按需要刷新读的那部分。
4. **client 在线程里面建**（`client_factory` 缺省 `BrainClient.from_login`——它要读凭证与配置文件，
   也是一次磁盘 IO）；每个任务一个 client，用完就关。

生命周期
--------
- 不要把任务挂在会被删掉的控件上当 parent（小窗关了、线程还在跑，Qt 会在析构正在跑的线程时崩）：
  缺省 parent=None，模块级 `_LIVE` 集合握着强引用，start 时放进去、`finished` 时拿出来；
- 退出程序前壳层调 `wait_all(None)`：先请求中断，再**等到全停**（见 `wait_all` 那条实测）；
- `busy_quit_note()`：退出确认框说的那几句（2026-09-27 第二轮 S7 起壳层只用它），每个跑着的写任务
  一句，去重后逐行拼起来。任务自己带的 `quit_note` 优先，没带就是 `default_quit_note(label)`。
  **`quit_note` 的语义**：空 = 退出会等它做完再关（缺省写法：写请求的 job 不看中断标志，一次 httpx
  请求也打断不了，照实说「会等它做完，只是这次看不到结果」）；**上传录音是有意的例外**——它的 job
  看中断标志，退出落在发录音那一步时会被中断（约一秒内停下）、在同一个 job 里把服务器上那场空记录删掉
  （读回话最多 10 秒，连不上另加 `connect_s`），所以它自带一句写明「会被中断并清理」，不许借缺省那句
  （那句对它是假话）。**「约一秒停下」只管发录音那一步**（2026-09-27 第二轮 S7 复核 #104）：建场与提交
  那两次是普通请求（`connect_s` + `read_s`），退出落在那两步时照普通请求等——落在建场上，等它回话之后
  还要接着删那一场，缺省配置下合起来可到四十秒上下；提交那一次已经发出去就不作废，录音照常提交生成复盘。
  它那句「十几秒」说的是最常见的情形（退出时正在发录音），**不是上限**，别在别处当上限引用。
  （原先还有个 `busy_reason()` 只答「在写什么」，S7 之后没有调用方了，2026-09-27 复核删掉：
  它拼出来的缺省句对上传是假话，留着迟早被人捡回去用。）
- `interrupts_on_quit` / `interrupting_tasks()`（2026-09-27 第二轮 S7 复核）：**退出会毁掉它的活**的任务
  自己举手——上传录音开始时置 True，人按了「停止」（这趟反正要作废了）当场放回 False。标题栏 × /
  Alt+F4 / 任务栏关闭原先只在有草稿时问，S7 之前退出从不毁掉任何东西（写请求都等它做完），× 不问也
  不丢东西；上传是第一件退出会毁掉的活，所以它举手时 × 也要问。问的还是
  `busy_quit_note()` 那几句，**举了手的任务一定在里面**（读任务举了手也算）：问了却不说为什么，比不问还糟。
  举手的任务要自带 `quit_note`——缺省那句说的是「会等它做完」，对会被中断的活是假话。
- `asks_on_quit` / `asking_tasks()`（2026-09-27 第二轮 S7 第二轮复核 #124）：**不会被中断、但退出等它
  会等得很久、人又看不见**的任务也举手——重新生成复盘（同步一次请求，最多 `timeout.rerun_s` 秒，缺省
  180 秒）。× 原先不为它问：窗口一藏，进程在后台等上三分钟，人以为已经关了；程序没有单实例闸门，
  马上重开一份，新进程里没有「这一场正在重新生成」的按住，那颗键亮着，再点一次就是同一场跑两轮模型。
  × 一问，确认框里就是它自带的那句（「会等它做完再关……这次看不到结果」），人至少读到了。
  `asking_tasks()` = 还在跑、`interrupts_on_quit` **或** `asks_on_quit` 为真的任务，壳层 × 用它决定问不问；
  `interrupting_tasks()` 只数会被中断的那种，**它唯一的生产调用方是 `asking_tasks()`**（会被中断的那一半
  由它给，2026-09-27 第二轮 S7 第三轮复核 #212 定下的：壳层不直接调它，「被中断」怎么数只此一处）。
  两个旗都是普通属性，页面在主线程上随时改。

退出时的「正在退出」开关（2026-09-25 P8a 第二轮复核 C32）
--------------------------------------------------------
壳层 `closeEvent` 里 `wait_all(None)` 等到全停之后，任务的 `done` 还排在事件队列里、要等 closeEvent
返回后才送到页面——页面照常收尾，于是又起新任务（客户页保存完重取列表、会话记录页写完重取），
而这时已经没人再等了，进程退出那一刻析构一条还在跑的 QThread → qFatal（0xC0000409）。
所以壳层在 `wait_all` 之前调 `begin_quit()`，打开之后 `BrainTask.start()` **不再起线程、什么都不发**
（人已经点了退出，这次看不到结果；收尾挂在 `finished` 上的转圈也不必停——窗口马上就没了）。
`main.py` 在 `app.exec()` 返回之后再 `wait_all(None)` 一次，兜住开关打开之前漏进来的。
`end_quit()` 只给用例与「新建了主窗口」用：同一个进程里后面的用例还要起任务。
"""

from __future__ import annotations

import sys
import traceback
import weakref
from typing import Any, Callable, Optional

from PySide6.QtCore import QCoreApplication, QElapsedTimer, QThread, QTimer, Signal

from bll.brain.errors import FALLBACK_MSG, BrainError

#: 正在跑的任务（强引用：没有 parent 的 QThread 在跑的时候被 Python 回收会直接崩）
_LIVE: set = set()

#: 写请求没给 label 时 `busy_quit_note()` 拿它当名字去拼 `default_quit_note`
_DEFAULT_WRITE_LABEL = "正在把改动存到明言大脑"

#: 程序正在退出（见文件头「正在退出」开关）：打开之后 `BrainTask.start()` 不再起线程
_QUITTING = False


def begin_quit() -> None:
    """程序要退出了：从此不再起新任务（壳层 closeEvent 在 `wait_all` 之前调）。"""
    global _QUITTING
    _QUITTING = True


def end_quit() -> None:
    """把「正在退出」关掉（用例与新建主窗口用；正常退出那条路上没人调它）。"""
    global _QUITTING
    _QUITTING = False


def quitting() -> bool:
    """是不是正在退出。"""
    return _QUITTING


def _default_client_factory():
    from bll.brain.client import BrainClient

    return BrainClient.from_login()


class BrainTask(QThread):
    """跑一次 `job(client, cancel, progress)`，把结果或 BrainError 交回主线程。"""

    #: (结果 | None, BrainError | None)——两者恰有一个非 None（job 自己返回 None 时两个都是 None）
    done = Signal(object, object)
    #: 进度的一句话（下载「正在下载录音（3.2 MB）」这类），job 调 `progress(text)` 发出
    progress = Signal(str)

    def __init__(self, job: Callable[..., Any], *, parent=None,
                 client_factory: Optional[Callable[[], Any]] = None,
                 label: str = "", writes: bool = False, quit_note: str = "",
                 interrupts_on_quit: bool = False, asks_on_quit: bool = False) -> None:
        super().__init__(parent)
        self._job = job
        self._client_factory = client_factory or _default_client_factory
        self.label = str(label or "")
        self.writes = bool(writes)
        #: 它在跑时退出，确认框说的那句；空 = 用 `default_quit_note(label)`（见文件头「生命周期」）
        self.quit_note = str(quit_note or "")
        #: 退出会毁掉它的活（上传录音）：标题栏 × 也要问。普通属性，页面在主线程上随时改
        #: （人按了「停止」就放回 False）；只在主线程读写（见文件头「生命周期」）
        self.interrupts_on_quit = bool(interrupts_on_quit)
        #: 退出不毁它的活、但要等很久而人看不见（重新生成复盘）：标题栏 × 也要问（#124）。
        #: 同上是普通属性、只在主线程读写
        self.asks_on_quit = bool(asks_on_quit)
        self.finished.connect(self._forget)

    # ------------------------------------------------------------------ 线程里

    def run(self) -> None:  # noqa: D102
        client = None
        try:
            client = self._client_factory()
            result = self._job(client, self.isInterruptionRequested, self._emit_progress)
        except BrainError as err:
            self.done.emit(None, err)
        except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
            print(f"[brain_tasks] 任务「{self.label or '未命名'}」出错：{type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)
            traceback.print_exc(file=sys.stderr)
            self.done.emit(None, BrainError("server", FALLBACK_MSG))
        else:
            self.done.emit(result, None)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass

    def _emit_progress(self, text: str) -> None:
        self.progress.emit(str(text or ""))

    # ------------------------------------------------------------------ 主线程里

    def start(self, *args: Any) -> None:  # noqa: D102
        if _QUITTING:
            # 程序正在退出（C32）：排队送到的 done 里又想起一个任务——不起线程、什么都不发。
            # 起了也没人等它，进程退出时析构正在跑的 QThread 就是 qFatal
            print(f"[brain_tasks] 正在退出，不再发起「{self.label or '未命名'}」",
                  file=sys.stderr, flush=True)
            return
        _LIVE.add(self)
        super().start(*args)

    def cancel(self) -> None:
        """请求停下（job 拿到的 `cancel()` 从此返回 True）。下载会在下一块数据处停住。"""
        self.requestInterruption()

    def _forget(self) -> None:
        # `finished` 是线程收尾前发的、排队送到主线程；此刻线程可能还差最后一步没退出。
        # 先等它真退出，再**排到事件队列最后**才松手：页面接在 finished 上的收尾槽排在后面，
        # 这里要是当场松手，Python 就把这个 QThread 回收了，后面那几个排队的信号就送给了一个没了的发送者。
        if self.isRunning():
            self.wait(2000)
        QTimer.singleShot(0, self._drop)

    def _drop(self) -> None:
        _LIVE.discard(self)


def discard_on_finish(task: BrainTask, bucket: set) -> None:
    """任务跑完从页面那个集合 `bucket` 里拿出来（2026-10-04 卡顿与瘦身第二波）。

    原先两页写的是 `task.finished.connect(lambda t=task: bucket.discard(t))`：连接挂在任务自己身上，
    lambda 又握着任务本身——任务、它的 C++ 对象、连同挂着的几个 lambda 一个都放不掉，
    每次访问服务器留下一份（实测 5 个任务跑完 5 个都还在）。这里 lambda 只握一个弱引用，
    任务从 `_LIVE` 拿出来之后就真的回收了。**`_LIVE` 的退出语义一个字没动**：它仍在 `_drop` 时才松手。
    """
    ref = weakref.ref(task)

    def _discard() -> None:
        t = ref()
        if t is not None:
            bucket.discard(t)

    task.finished.connect(_discard)


def session_reason(client_factory: Optional[Callable[[], Any]] = None) -> str:
    """现在连不连得上明言大脑（不发请求）：连得上返回空串，连不上返回中文原因。主线程调。

    判据借 `BrainClient.from_login()` 那一份（断网 → 地址没配 → 不在授权名单 → 没会话），建出来的 client
    当场关掉，一个请求都不发。注入了 client 工厂（测试）时由它说了算、不判。
    客户页与首页待办原先各抄一份逐字相同的 `_session_reason`（2026-10-04 卡顿与瘦身第五波合并收到这里）。
    """
    if client_factory is not None:
        return ""
    try:
        from bll.brain.client import BrainClient

        client = BrainClient.from_login()
    except BrainError as err:
        return err.message
    except Exception as exc:  # noqa: BLE001 - 判不出来就让真去取的那一趟说
        print(f"[brain_tasks] 判会话出错：{type(exc).__name__}", file=sys.stderr, flush=True)
        return ""
    client.close()
    return ""


def wait_tasks_idle(tasks: set, ms: int = 3000) -> bool:
    """等页面发出去的任务都回来（回来之后又发的也等），再处理三遍事件。都回来了返回 True。主线程调。

    `tasks` 是页面自己那个集合——跑完的任务由 `discard_on_finish` 从里面拿掉，所以要传集合本身、
    每一轮现取。客户页与首页待办的 `wait_idle` 原先各抄一份逐字相同的（2026-10-04 第五波合并收到这里）；
    会话记录页那份按「连着几轮都没有在跑的」判、超时回 False，判法不一样，没并。
    """
    app = QCoreApplication.instance()
    timer = QElapsedTimer()
    timer.start()
    while True:
        pending = list(tasks)
        if not pending:
            break
        left = int(ms) - int(timer.elapsed())
        if left <= 0:
            break
        for task in pending:
            task.wait(max(0, left))
        if app is not None:
            for _ in range(3):
                app.processEvents()
    if app is not None:
        for _ in range(3):
            app.processEvents()
    return not tasks


def live_tasks() -> list:
    """还没跑完的任务（测试与退出确认用）。"""
    return [t for t in list(_LIVE) if t.isRunning() or not t.isFinished()]


def interrupting_tasks() -> list:
    """还在跑、且**退出会毁掉它的活**的任务（`interrupts_on_quit` 为真，上传录音）。主线程调。

    2026-09-27 第二轮 S7 复核加的：草稿之外，这是第二件「× 不问就会丢」的事。人按了「停止」的上传
    页面已经把标志放回 False，不再算。**壳层不直接调它**：`closeEvent` 按 `asking_tasks()` 问，而
    `asking_tasks()` 会被中断的那一半就取自这里——它唯一的生产调用方（同日第三轮复核 #212：原先两处
    各写一份「举了 `interrupts_on_quit` 且在跑」，这里又被说成壳层在用，实际没人调）。
    """
    return [t for t in list(_LIVE) if t.interrupts_on_quit and t.isRunning()]


def asking_tasks() -> list:
    """还在跑、且退出前**该先问一句**的任务：`interrupts_on_quit` 或 `asks_on_quit` 为真。主线程调。

    壳层 `closeEvent` 用它决定标题栏 × / Alt+F4 / 任务栏关闭要不要问（2026-09-27 第二轮 S7 第二轮
    复核 #124）：会被中断的（上传录音）之外，还有退出要等很久、人又看不见的（重新生成复盘，最多
    `timeout.rerun_s` 秒）——不问，窗口一藏人就以为关了、马上重开，同一场会跑两轮。
    会被中断的那一半直接取 `interrupting_tasks()`（同日第三轮复核 #212：判据只此一处），再补上只举了
    `asks_on_quit` 的；两个旗都举的只算一次。
    """
    interrupting = interrupting_tasks()
    return interrupting + [t for t in list(_LIVE)
                           if t not in interrupting and t.asks_on_quit and t.isRunning()]


def default_quit_note(label: str) -> str:
    """写请求在跑时退出、任务没自带 `quit_note` 时说的那句（2026-09-25 P8a 第二轮复核 C34）。

    原先说「现在退出会把它打断」——而 closeEvent 的 `wait_all(None)` 只请求中断，写请求的 job
    不看它（httpx 的一次请求也打断不了），会一直跑完，只是结果不再告诉人。对「正在新建客户」来说，
    那句话会让人以为没存上、下次进来再建一家，正是要防的重复建档。等多久说个数：一次请求最多等
    连接 + 读取两个超时（`config/brain.yaml`，取不到按缺省）。
    2026-09-27 第二轮 S7 从 `main_window._write_wait_note` 原样搬来（逻辑与文案一字未改），
    好让会被中断的任务（上传录音）换成自己那一句。
    2026-09-28 铁律 12：只说正在做什么、退出会怎样、要等多久、这次看不到结果（事实）；原先末尾那半句
    「下次打开先刷新看看存上没有，别重复新建」是下一步，删掉——防重复新建的闸在客户页
    （`_unsure_create`），不在这句话上。
    """
    secs = 25
    try:
        from bll.brain.settings import load_settings

        s = load_settings()
        secs = max(1, int(round(float(s.connect_s) + float(s.read_s))))
    except Exception:  # noqa: BLE001 - 读不出配置按缺省说，不拦退出
        pass
    wait = f"约 {secs} 秒" if secs < 120 else f"约 {round(secs / 60)} 分钟"
    return (f"{label}，还没做完。退出会等它做完再关（网络慢时要等到它超时，每次请求最多{wait}），"
            "只是这次看不到结果。")


def busy_quit_note() -> str:
    """退出确认框该说的话：每个还在跑的写任务一句（自带的 `quit_note` 优先），去重后逐行拼；没有返回空串。

    读请求不算（退出就作废，本来也不交代）——**举了 `interrupts_on_quit` / `asks_on_quit` 的除外**：
    × 为它问了，就得说为什么（2026-09-27 第二轮 S7 复核；`asks_on_quit` 是同日第二轮 #124 加的）。
    几个任务说的是同一句（同一个 label 的缺省句）只说一遍。
    """
    notes = []
    for task in list(_LIVE):
        if not ((task.writes or task.interrupts_on_quit or task.asks_on_quit) and task.isRunning()):
            continue
        note = task.quit_note or default_quit_note(task.label or _DEFAULT_WRITE_LABEL)
        if note not in notes:
            notes.append(note)
    return "\n".join(notes)


def wait_all(timeout_ms: Optional[int] = 3000) -> bool:
    """请求全部任务停下，最多等 `timeout_ms` 毫秒；**`None` = 等到全停**。全都停了返回 True。主线程调。

    **退出程序时必须传 None**（2026-09-25 P8a 复核两路都实测到）：等 3 秒就放手，而一次请求卡在网络上
    （读超时 20 秒）时线程还在跑，进程退出、Python 回收这个 QThread 的那一刻 Qt 直接 qFatal
    （0xC0000409，PySide6 与 PySide2 一样）。壳层等之前先把窗口藏起来，人看到的是「已经关了」。

    上限由各任务自己兜着——**有上限，但不一定短**（2026-09-27 第二轮 S7 复核改写，原先只写了头一条）：
    普通请求连接 `connect_s` + 读 `read_s`（缺省 5 + 20 秒）；重新生成复盘读 `rerun_s`（缺省 180 秒，
    job 不看中断标志，只能等它回话）；上传录音看中断标志，卡在发录音那一次上也会被打断，约一秒内停下，
    停下后同一个 job 里还要清理那场空记录（读回话最多 10 秒，连不上另加 `connect_s`，合起来十几秒）
    ——**这只是退出落在发录音那一步时**（2026-09-27 第二轮 S7 复核 #104，拿真 BrainTask 跑
    `upload.import_recording` 实测过）：建场与提交那两次是普通请求（`connect_s` + `read_s`），守望线程
    不管它们，退出落在那两步时照普通请求等。落在建场上：等建场回话，再清理那场，缺省配置下合起来
    四十秒上下；落在提交上：等提交回话，**提交已经发出去的那一次不作废**，录音照常提交生成复盘。
    下载每一块之间看中断标志。
    退出确认框说要等多久，由各任务的 `quit_note` 负责（`busy_quit_note`），这里不另说一份。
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


class ReadGeneration:
    """读请求的代次：发请求前 `g = next()`，回来时 `is_current(g)` 不成立就丢掉结果。

    离开页面、换关键词、换账号时 `bump()`——之前发出去的读请求回来一律作废。
    **只给读请求用**：写请求的结果永远要交代给人（见文件头规矩 3）。
    """

    def __init__(self) -> None:
        self._gen = 0

    def next(self) -> int:
        self._gen += 1
        return self._gen

    def bump(self) -> None:
        self._gen += 1

    def is_current(self, gen: int) -> bool:
        return gen == self._gen

    @property
    def value(self) -> int:
        return self._gen
