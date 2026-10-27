# -*- coding: utf-8 -*-
"""应用内自动更新的编排：什么时候查、问不问、下载、装（2026-10-11 用户：「写一个自动更新的功能，让客户不要每次都
重新下我们的最新应用」）。

业务全在 `bll/update/`：查签名过的版本信息 `service.check`、下载并核 sha256 与大小 `service.download_update`、
算出装的命令 `service.plan_install`、**全仓唯一起子进程的地方** `launcher.spawn`、记上一次查与「稍后」的 `state`。
这里同 `tour_controller` / `profile_task` 的写法：逻辑全在控制器，`MainWindow` 只留几行转调（建窗口时建一份、
头像菜单「检查更新」→ `check_now`、关窗 `stop`、退出确认与 × 那道闸门问 `downloading()`）。

流程（用户拍板）：
1. 真正启动、首页摆出来 `FIRST_CHECK_MS`（30 秒）之后在后台查一次，之后每小时看一眼到没到点（`state.due`，
   间隔 `check_hours`，缺省 24 小时）。查到更新的版本 → 问「有新版本 X，现在更新？」（「更新」/「稍后」）；
   「稍后」= `state.snooze(X)`：这个版本不再问，更新的版本还会问。
2. 「更新」→ 后台线程下载，底栏进度环写「下载新版本」；sha256 / 大小由 service 核；没成底栏说「新版本没下载成：原因」。
3. 下载好了 → 走退出那道闸门 `MainWindow._ask_to_exit(title="安装新版本", question=…, confirm_text="安装")`
   （草稿、上传、明言大脑任务那几句照问）。确认 → `window._pending_update = (cmd, cwd)`、关窗；
   **安装器由 `main._run_event_loop` 在 `app.exec()` 返回、线程都等完之后才起**——这里一个进程都不起。
4. 头像菜单「检查更新」（`check_now`）不看到没到点、不看「稍后」，结果一律写底栏，那句话由 service 给
   （「已是最新版本 0.15.1。」「连不上下载服务器。」…）。
5. 源码运行（`service.can_install()` 为假）从不提议安装，只在底栏说一句、关于页摆「最新版本」那一行。
6. **ERP 助手扩展那一路**（2026-10-27，`bll/update/erp_extension`，`_ExtWorker`）：启动后 `EXT_FIRST_CHECK_MS` 查一次、
   之后照 `check_hours`（只记在内存里）；本厂资料没写 ERP 地址就不发请求。签过名的新版**不问人**直接下载、核、换进数据盘的
   `erp_extension/`（浏览器扩展自己挑没开着 ERP 页面的时候换上）；换成了、没装成写底栏，没新版、连不上不说。
   「检查更新」两路一起查。

两条线程（`_CheckWorker` / `_DownloadWorker`）都以主窗口为父：关窗时 `stop_child_threads` 请停、等停；
线程里不碰任何控件，只发信号。`service.AUTO` 关着（测试、自检、截图）`start()` 什么都不排。
测试用的缝同各页：`_exec_dialogs = False` 时不弹，交给 `_dialog_hook(title, body, confirm_text)` 答。
界面上的字只有名字与结果（铁律 12）；写操作（下载、关程序去装）都先问人（铁律 2）。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QThread, QTimer, Signal

#: 首页摆出来之后多久查第一次（毫秒）
FIRST_CHECK_MS = 30_000
#: ERP 助手扩展那一路第一次查（毫秒）：错开电脑版那一次
EXT_FIRST_CHECK_MS = 45_000
#: 之后每隔多久看一眼到没到点（毫秒）；到没到点由 `state.due` 按 `check_hours` 判
RECHECK_MS = 3_600_000
#: 底栏进度环上的动词
DOWNLOAD_VERB = "下载新版本"
#: 退出确认里那一句（正在下载时）
DOWNLOAD_QUIT_TEXT = "新版本还在下载。"


class _CheckWorker(QThread):
    """跑一次 `service.check()`。不碰任何控件。"""

    #: (UpdateInfo | None, 一句中文结果)
    done = Signal(object, str)

    def run(self) -> None:  # noqa: D401
        from bll.update import service

        try:
            info, said = service.check()
        except Exception as exc:  # noqa: BLE001 - 线程里抛出去是静默的，至少留一行、给人一句话
            print(f"[update] 检查更新出错：{exc!r}", file=sys.stderr, flush=True)
            info, said = None, "检查更新没做成。"
        self.done.emit(info, str(said or ""))


class _DownloadWorker(QThread):
    """跑一次 `service.download_update()`。进度与结果只发信号。"""

    #: (已收字节, 总字节, 文件名)
    progress = Signal(int, int, str)
    #: (下载好的路径 | None, 没成的原因)
    done = Signal(object, str)

    def __init__(self, info, parent=None) -> None:
        super().__init__(parent)
        self._info = info

    def run(self) -> None:  # noqa: D401
        from bll.update import service

        try:
            path, why = service.download_update(self._info, report=self._report,
                                                should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 同上
            print(f"[update] 下载新版本出错：{exc!r}", file=sys.stderr, flush=True)
            path, why = None, "下载出错了。"
        self.done.emit(path, str(why or ""))

    def _report(self, done: int, total: int, name: str) -> None:
        self.progress.emit(int(done), int(total), str(name or ""))


class _ExtWorker(QThread):
    """ERP 助手扩展那一路（2026-10-27，`bll/update/erp_extension`）：查 → 有新版就下载、核、装进数据盘的文件夹。
    不问人：包是签过名的、只换进一个文件夹，扩展自己挑没开着 ERP 页面的时候换上。不碰任何控件。"""

    #: (installed / failed / none, 一句中文结果)
    done = Signal(str, str)

    def run(self) -> None:  # noqa: D401
        from bll.update import erp_extension

        try:
            info, said = erp_extension.check()
            if info is None:
                self.done.emit("none", str(said or ""))
                return
            version, said = erp_extension.install(info, should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 线程里抛出去是静默的，至少留一行、给人一句话
            print(f"[update] 更新 ERP 助手扩展出错：{exc!r}", file=sys.stderr, flush=True)
            self.done.emit("failed", "ERP 助手扩展没更新成。")
            return
        if version:
            self.done.emit("installed", str(said or ""))
        elif said in (erp_extension.said_latest(info.version), erp_extension.client.SAID_STOPPED):
            self.done.emit("none", str(said or ""))       # 别的电脑版进程先装好了 / 关窗时停下来了
        else:
            self.done.emit("failed", str(said or ""))


class UpdateController(QObject):
    """自动更新的主人。父对象是主窗口。"""

    #: 测试时置 False：不弹确认窗，交给 `_dialog_hook(title, body, confirm_text)` 答（同各页的口径）
    _exec_dialogs = True
    _dialog_hook = None

    def __init__(self, window) -> None:
        super().__init__(window)
        self._win = window
        self._check_worker = None
        self._dl_worker = None
        #: 这一次要装的是哪个版本（下载那一步起）
        self._info = None
        #: 这一次查是人点的「检查更新」（结果要上屏）还是后台自动的
        self._manual = False
        self._stopped = False
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._auto_check)
        # ERP 助手扩展那一路：每次启动都查一次，之后照 check_hours（只记在内存里，不进 ui.yaml）
        self._ext_worker = None
        self._ext_last = None
        self._ext_timer = QTimer(window)
        self._ext_timer.setSingleShot(True)
        self._ext_timer.timeout.connect(self._auto_ext)

    # ------------------------------------------------------------ 入口（壳层调）

    def start(self) -> None:
        """真正启动那条路调（`main.py`，首页摆出来之后）：30 秒后第一次自动查。AUTO 关着、配置关着不排。"""
        from bll.update import service
        from bll.update.config import settings

        if not service.AUTO or self._stopped:
            return
        if not settings().get("enabled", True):
            return
        self._timer.start(FIRST_CHECK_MS)
        self._ext_timer.start(EXT_FIRST_CHECK_MS)

    def check_now(self) -> None:
        """头像菜单「检查更新」：不看到没到点、不看「稍后」，结果写底栏。ERP 助手扩展那一路一起查，
        只有真换了版本或没装成才说（不然它那句「已是最新」会盖掉电脑版的结果）。"""
        self._begin_check(manual=True)
        self._begin_ext()

    def downloading(self) -> bool:
        """新版本是不是正在下载（退出确认与 × 那道闸门问它）。"""
        return _running(self._dl_worker)

    def stop(self) -> None:
        """关窗时调：不再查；在跑的下载请它停、等到停（每一块之间看停止标志）；在跑的检查等它回来。"""
        self._stopped = True
        self._timer.stop()
        self._ext_timer.stop()
        for worker in (self._dl_worker, self._check_worker, self._ext_worker):
            try:
                if worker is not None and worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了

    # ------------------------------------------------------------ 查

    def _auto_check(self) -> None:
        from bll import clock
        from bll.update import service, state
        from bll.update.config import settings

        if self._stopped or not service.AUTO:
            return
        try:
            hours = settings().get("check_hours", 24)
            if state.due(clock.now(), hours):
                self._begin_check(manual=False)
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[update] 自动检查更新出错：{exc!r}", file=sys.stderr, flush=True)
        finally:
            if not self._stopped:
                self._timer.start(RECHECK_MS)

    def _begin_check(self, *, manual: bool) -> None:
        if self._stopped:
            return
        if _running(self._check_worker):
            if manual:
                self._say("正在检查更新。")
            return
        if _running(self._dl_worker):
            if manual:
                self._say("新版本正在下载。")
            return
        self._manual = bool(manual)
        worker = _CheckWorker(self._win)                    # 以窗口为父：关窗时 stop_child_threads 等它
        worker.done.connect(self._on_checked)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._forget_check)
        self._check_worker = worker
        worker.start()

    def _forget_check(self) -> None:
        self._check_worker = None

    def _on_checked(self, info, said: str) -> None:
        from bll import clock
        from bll.update import service, state

        # 记这次查的时间，顺带记服务器上是哪一版（关于页「最新版本」那一行读它）：查到更新的版本记它，
        # service 说「已是最新版本」记在跑的这一版，连不上 / 签名验不过这类不知道是哪一版就不动上一次记的
        if info is not None:
            latest = str(info.version or "")
        elif said == service.said_latest():
            latest = service.current_version()
        else:
            latest = None
        try:
            state.mark_checked(clock.now_str(), latest_seen=latest)
        except Exception as exc:  # noqa: BLE001 - 记不下上一次查的时间不拦结果
            print(f"[update] 记检查时间出错：{exc!r}", file=sys.stderr, flush=True)
        if self._stopped:
            return
        manual, self._manual = self._manual, False
        if info is None:
            if manual:
                self._say(said)
            return
        if not manual and state.is_snoozed(info.version):
            return
        can, _why = service.can_install()
        if not can:
            # 源码运行从不提议安装（用户拍板）：只说一句事实
            self._say(said)
            return
        if not self._ask("有新版本", f"有新版本 {info.version}，现在更新？", "更新", "稍后"):
            state.snooze(info.version)
            return
        self._start_download(info)

    # ------------------------------------------------------------ ERP 助手扩展

    def _auto_ext(self) -> None:
        import time

        from bll.update import service
        from bll.update.config import settings

        if self._stopped or not service.AUTO:
            return
        try:
            span = settings().get("check_hours", 24) * 3600
            if self._ext_last is None or time.monotonic() - self._ext_last >= span:
                self._begin_ext()
        except Exception as exc:  # noqa: BLE001 - 定时器里抛出去是静默的，至少留一行
            print(f"[update] 自动检查 ERP 助手扩展出错：{exc!r}", file=sys.stderr, flush=True)
        finally:
            if not self._stopped:
                self._ext_timer.start(RECHECK_MS)

    def _begin_ext(self) -> None:
        import time

        if self._stopped or _running(self._ext_worker):
            return
        self._ext_last = time.monotonic()
        worker = _ExtWorker(self._win)                      # 以窗口为父：关窗时 stop_child_threads 等它
        worker.done.connect(self._on_ext_done)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._forget_ext)
        self._ext_worker = worker
        worker.start()

    def _forget_ext(self) -> None:
        self._ext_worker = None

    def _on_ext_done(self, outcome: str, said: str) -> None:
        if self._stopped:
            return
        if outcome in ("installed", "failed"):
            self._say(said)

    # ------------------------------------------------------------ 下载

    def _start_download(self, info) -> None:
        self._info = info
        worker = _DownloadWorker(info, self._win)           # 以窗口为父：关窗时 stop_child_threads 等它
        worker.progress.connect(self._on_progress)
        worker.done.connect(self._on_downloaded)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._forget_download)
        self._dl_worker = worker
        worker.start()

    def _on_progress(self, done: int, total: int, name: str) -> None:
        footer = getattr(self._win, "_footer", None)
        if footer is not None:
            footer.set_progress(done, total, name, DOWNLOAD_VERB)

    def _forget_download(self) -> None:
        self._dl_worker = None
        clear = getattr(self._win, "_clear_progress_if_idle", None)
        if callable(clear):
            try:
                clear()
            except RuntimeError:
                pass

    def _on_downloaded(self, path, why: str) -> None:
        if self._stopped:
            return
        if path is None:
            self._say(f"新版本没下载成：{why}")
            return
        self._offer_install(path)

    # ------------------------------------------------------------ 装

    def _offer_install(self, path) -> None:
        from bll.update import service

        info = self._info
        version = str(getattr(info, "version", "") or "")
        question = f"下载好了。关闭程序、安装 {version}？"
        win = self._win
        if self._exec_dialogs:
            # 退出那道闸门：草稿、上传、明言大脑任务那几句照问（同菜单「退出」）
            ok = win._ask_to_exit(title="安装新版本", question=question, confirm_text="安装")   # noqa: SLF001
        else:
            ok = self._ask("安装新版本", question, "安装", "取消")
        if not ok:
            self._say(f"新版本 {version} 已下载，没有安装。")
            return
        try:
            cmd, cwd = service.plan_install(path)
        except Exception as exc:  # noqa: BLE001 - 算不出装的命令就不关程序
            print(f"[update] 准备安装出错：{exc!r}", file=sys.stderr, flush=True)
            self._say("新版本没能准备安装。")
            return
        win._pending_update = (list(cmd), cwd)              # noqa: SLF001 - main._run_event_loop 取走它
        win._exit_confirmed = True                          # noqa: SLF001 - closeEvent 不再问第二遍
        try:
            win.close()
        finally:
            win._exit_confirmed = False                     # noqa: SLF001

    # ------------------------------------------------------------ 问与说

    def _ask(self, title: str, body: str, confirm_text: str, cancel_text: str) -> bool:
        if not self._exec_dialogs:
            hook = self._dialog_hook
            return bool(hook(title, body, confirm_text)) if callable(hook) else False
        from ui.widgets.confirm_dialog import ask

        return bool(ask(self._win, title, body, confirm_text=confirm_text, cancel_text=cancel_text))

    def _say(self, text: str) -> None:
        footer = getattr(self._win, "_footer", None)
        if footer is None or not text:
            return
        try:
            footer.notice(text)
        except RuntimeError:
            pass


def _running(worker) -> bool:
    try:
        return bool(worker is not None and worker.isRunning())
    except RuntimeError:
        return False
