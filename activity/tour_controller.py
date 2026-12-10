"""新手引导什么时候冒、指着谁、看完记在谁名下（2026-10-11 用户点名要的）。

用户原话：「第一次打开应用的时候会有小助手告诉他们每个功能在哪里，点进功能里会有小助手告诉他们具体怎么用……
只有初次使用的用户会看到指引，不要让老用户被这些引导打扰。」

分工：文案在 `config/prompt_tour.md`（`bll/onboarding/tour.py` 读）、看过没看过在 `bll/onboarding/seen.py`、
气泡本身在 `ui/widgets/coach_mark.py`（`CoachMark`：一扇跟着主窗口的小窗，`set_step / point_at / show_quietly`，
两颗键发 `advance` / `skip`）。这里只管**编排**：同 `split_controller` / `eye_controller` 的写法——逻辑全在控制器，
`MainWindow` 只留一行转调（`_switch_stack` 之后 `on_page_shown`、开窗之前 `interrupt`、关窗 `dispose`、
窗口状态变了 `on_window_state_changed`、换了账号 `on_identity_changed`、设置页「重新看一遍」→ `restart`）。

两种引导：
- **认门那一圈**（`app`）：真正启动、首页进门之后 400 毫秒（`main._first_enter`）起，围着侧栏逐项指一遍；
  侧栏这段时间按住展开（`Sidebar.hold_open`），完了放开。
- **进某一页那几步**（`page:<key>`）：`_switch_stack` 进门之后 300 毫秒起；进门之前认门那一圈还没跑过（或正在跑）
  时先记成 `_pending_page`，认完门接着冒它。人在一页的引导没看完就切走 = 那一页算看过（他已经知道这一页在哪了，
  再冒就是打扰）。

**记法**（`seen.py`，用户 2026-10-11 拍板）：认门那一圈看完记 `app`、**跳过记 `"*"`**（跳过就是「别再冒了」，
想再看设置页「外观」里有「重新看一遍」）；一页看完或切走记那一页的 key。`interrupt`（页面被拎到单独窗口、
被眼睛小窗借走之前）**不记**——不是人看完的。看过的名单按账号缓存一份（`_seen`），写过、换过账号才重读：
切页那一刻不许每次都去读 ui.yaml（`tests/test_switch_lag_guards` 那一族）。

**锚怎么认**（`_resolve`）：`sidebar:<页key>` 找侧栏那一项（`kb` 这种别名两个名字都试，找不到跳过这一步）；
`account` / `search` 是侧栏头像块与搜索框——**但在某一页的引导里先找这一页上同名的记号**（资源页的「搜索」是页里那格）；
`eye` 看桌面上的眼睛（`body_geometry`，眼睛藏着跳过）；别的是页面里打了 `tourAnchor` 记号的控件（`find_anchor`）：
找得到但此刻不露着、或不在主窗口里（被拎走了）就跳过这一步，找不到记号就居中摆（`point_at(None)`），绝不抛。
窗口挪了 / 改了大小、侧栏宽度变了，按现在的位置重指一遍（`_replace`）。

`seen.AUTO` 关着（测试、自检、截图）时**气泡控件根本不建**：`tests/test_no_hints_ui.py` 的运行时扫描把主窗口底下
连藏着的标签都查一遍。`rehearse()` 是自检专用：关着 AUTO 也把气泡建出来真走一遍（两颗键、Esc），什么都不记。

纯壳层：不读库、不联网；配置只动 ui.yaml 的 `onboarding` 段（经 `seen.py`）。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QTimer

from bll.onboarding import seen, tour

#: 进门之后多久冒出这一页的第一步（毫秒）
PAGE_DELAY_MS = 300
#: 侧栏锚的几种（认门那一圈把侧栏按住展开的判据）
_SIDEBAR_KINDS = ("sidebar", "account", "search")


class TourController(QObject):
    """新手引导的主人。父对象是主窗口；气泡（`CoachMark`）第一次要用时才建。"""

    def __init__(self, window) -> None:
        super().__init__(window)
        self._win = window
        #: 正在跑哪一种：app / page / None
        self._kind: str | None = None
        #: page 那一种跑的是哪一页（栈里的 key）
        self._key = ""
        self._steps: tuple = ()
        self._i = -1
        self._mark = None
        #: 认门那一圈还没跑完时进过的最后一页（认完门接着冒它）
        self._pending_page = ""
        #: 这一次启动里「要不要认门」已经判过（restart 把它清掉）
        self._done_this_session = False
        #: 缓存：现在是谁、他看过哪些（写过 / 换过账号就作废）
        self._user: str | None = None
        self._seen: set | None = None
        #: 进门延时的代次：切走了就让排着的那一拍作废
        self._page_gen = 0
        #: 自检那一遍：什么都不记
        self._dry_run = False
        self._held = False
        self._disposed = False
        #: 当前这一步的锚点上戴着的那圈描边（`coach_mark._AnchorRing`）；眼睛与居中那几步没有
        self._ring = None
        window.installEventFilter(self)
        sidebar = getattr(window, "_sidebar", None)
        if sidebar is not None:
            sidebar.width_changed.connect(self._on_sidebar_width)

    # ------------------------------------------------------------ 谁、看过什么

    def _user_name(self) -> str:
        if self._user is None:
            self._user = seen.current_user()
        return self._user

    def _seen_set(self) -> set:
        if self._seen is None:
            self._seen = set(seen.seen_keys(self._user_name()))
        return self._seen

    def _is_seen(self, key: str) -> bool:
        return seen.is_seen("", key, keys=self._seen_set())

    def _forget(self) -> None:
        self._user = None
        self._seen = None

    def _mark_seen(self, *keys: str) -> None:
        if self._dry_run:
            return
        seen.mark_seen(self._user_name(), *keys)
        self._seen = None

    # ------------------------------------------------------------ 入口（壳层调）

    def busy(self) -> bool:
        """气泡正冒着（认门那一圈或某一页的几步）：启动时的更新公告这时不弹（2026-12-07，红点照挂）。"""
        return self._kind is not None

    def start_if_first_run(self) -> None:
        """真正启动那条路首页进门之后调（`main._first_enter`，400 毫秒后）；设置页「重新看一遍」经 `restart` 也到这里。
        该认门就认门；不该（看过了、AUTO 关着、窗口没露面）就接着冒排着的那一页的引导。"""
        if self._disposed:
            return
        win = self._win
        due = bool(seen.AUTO and not self._done_this_session and not win.isHidden()
                   and not self._is_seen(seen.APP))
        self._done_this_session = True
        if due:
            steps = tour.app_steps()
            if steps:
                self._begin("app", "", steps)
                return
        key = self._pending_page or (win.current_page_key() or "")
        self._pending_page = ""
        self._maybe_page_tour(key, delay=0)

    def on_page_shown(self, key: str) -> None:
        """壳层把某一页摆到人眼前之后（`_switch_stack` 进门之后；明言AI 占满或开在右边也算）。"""
        if not seen.AUTO or self._disposed:
            return
        key = tour.page_key(key)
        if self._kind == "app":
            self._pending_page = key
            return
        if self._kind == "page":
            if self._key == key:
                return
            # 没看完就切走了：这一页算看过（他已经知道这一页在哪了，下次再冒就是打扰）
            self._finish(skipped=True)
        if not self._done_this_session and not self._is_seen(seen.APP):
            self._pending_page = key
            return
        self._maybe_page_tour(key, delay=PAGE_DELAY_MS)

    def interrupt(self) -> None:
        """把气泡收起来、侧栏放开，**不记看过**（页面要被拎到单独窗口 / 被眼睛小窗借走之前）。"""
        self._page_gen += 1
        self._hide_mark()
        self._release_hold()
        self._kind, self._key, self._steps, self._i = None, "", (), -1

    def dispose(self) -> None:
        """关窗：收起、删掉气泡；之后再也不冒。"""
        self.interrupt()
        self._disposed = True
        mark, self._mark = self._mark, None
        if mark is not None:
            try:
                mark.close()
                mark.deleteLater()
            except RuntimeError:
                pass
        try:
            self._win.removeEventFilter(self)
        except RuntimeError:
            pass

    def on_window_state_changed(self) -> None:
        """主窗口最小化 / 藏起来就把气泡收起来；回来了把现在这一步再摆出来。"""
        if self._mark is None or self._kind is None or self._disposed:
            return
        win = self._win
        if win.isMinimized() or win.isHidden():
            self._ring_off()
            self._mark.hide()
            return
        self._show_from(self._i)

    def on_identity_changed(self) -> None:
        """登录 / 登出之后：没登录时看过的算到刚登录的账号头上（`seen.claim_guest`）；缓存作废。
        **不在同一次启动里再认一遍门**。"""
        if not seen.AUTO or self._disposed:
            return
        before = self._user
        self._forget()
        after = self._user_name()
        if before == seen.GUEST and after != seen.GUEST:
            seen.claim_guest(after)
            self._seen = None

    def restart(self) -> None:
        """设置页「重新看一遍」：清掉这个人的记录，从认门那一圈重来。"""
        if self._disposed:
            return
        self.interrupt()
        seen.clear_seen(self._user_name())
        self._seen = None
        self._done_this_session = False
        self._pending_page = self._win.current_page_key() or ""
        self.start_if_first_run()

    def rehearse(self) -> int:
        """自检（`main.selftest_tour_pass`）：AUTO 关着也把气泡建出来真走一遍——认门第一步（指着侧栏「首页」）、
        资源页第一步（指着「导入资料」，认不出记号就居中），「下一步」「知道了」真点、Esc 真按；走完气泡要收起、
        一个字都不记。返回走了几步。任何一步不对都抛（同 `selftest_caption_pass` 的契约）。"""
        from bll.onboarding.tour import BTN_DONE, BTN_NEXT, BTN_SKIP

        win = self._win
        start = win.current_page_key()
        app = [s for s in tour.app_steps() if tour.anchor_kind(s.anchor) == ("sidebar", "home")]
        page = [s for s in tour.steps_for("orders") if tour.anchor_kind(s.anchor) == ("widget", "import")]
        if not app or not page:
            raise RuntimeError("新手引导：文案里没有「sidebar:home」或资源页「import」那两步（config/prompt_tour.md）")
        steps = (app[0], page[0])

        def expect(ok: bool, what: str) -> None:
            if not ok:
                raise RuntimeError(f"新手引导：{what}")

        self.interrupt()
        self._dry_run = True
        try:
            win._go("orders")                                   # noqa: SLF001 - 资源页露着，「import」才找得到
            self._ensure_mark()
            expect(self._mark is not None, "气泡建不出来（ui/widgets/coach_mark.py）")
            mark = self._mark
            self._kind, self._key, self._steps, self._i = "page", "orders", steps, -1
            self._show_from(0)
            expect(not mark.isHidden() and self._i == 0, "第一步没摆出来")
            self._press(BTN_NEXT)
            expect(not mark.isHidden() and self._i == 1, f"按下「{BTN_NEXT}」之后没换到第二步")
            self._press(BTN_DONE)
            expect(mark.isHidden() and self._kind is None, f"按下「{BTN_DONE}」之后气泡没收起")
            # Esc 那条路：再摆一步，按 Esc（气泡不收焦点时退回按「跳过」那颗键），要收起
            self._kind, self._key, self._steps, self._i = "page", "orders", steps, -1
            self._show_from(0)
            expect(not mark.isHidden(), "再摆一步没摆出来")
            # 不用 QtTest：生产代码一 import 它，PyInstaller 的 QtTest hook 就把 Win7 垫片那份 .py 当 DLL 读、
            # 整个 Win7 构建当场失败（2026-10-12 打 0.16.0 撞到）。直接发一对按键事件，效果同 QTest.keyClick
            try:
                from PySide6.QtCore import QEvent, Qt
                from PySide6.QtGui import QKeyEvent
                from PySide6.QtWidgets import QApplication

                for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                    QApplication.sendEvent(mark, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
            except Exception:  # noqa: BLE001 - 发不出去就只走键
                pass
            if not mark.isHidden():
                self._press(BTN_SKIP)
            expect(mark.isHidden() and self._kind is None, "Esc / 「跳过」之后气泡没收起")
        finally:
            self.interrupt()
            self._dry_run = False
            if start and start != win.current_page_key():
                win._go(start)                                  # noqa: SLF001
        return len(steps)

    def _press(self, text: str) -> None:
        from PySide6.QtWidgets import QAbstractButton

        for btn in self._mark.findChildren(QAbstractButton):
            if btn.text().replace("&", "") == text and btn.isVisibleTo(self._mark):
                btn.click()
                return
        raise RuntimeError(f"新手引导：气泡上没有「{text}」这颗键")

    # ------------------------------------------------------------ 跑

    @staticmethod
    def _page_usable(key: str) -> bool:
        """这个岗位用不用得了这一页（2026-11-02，`bll/auth/features`）：用不了的页不冒它的引导——那一页根本不摆。
        认门那一圈指着侧栏项的几步不用另判：侧栏上藏着的项 `_widget_rect` 本来就跳过。"""
        try:
            from bll.auth import features

            return features.page_allowed(key)
        except Exception:  # noqa: BLE001 - 判不出来就照旧冒
            return True

    def _maybe_page_tour(self, key: str, *, delay: int) -> None:
        key = tour.page_key(key)
        if not key or self._kind is not None or self._disposed:
            return
        if not tour.steps_for(key) or self._is_seen(key) or not self._page_usable(key):
            return
        self._page_gen += 1
        gen = self._page_gen
        if delay <= 0:
            self._start_page_if_still(gen, key)
            return
        QTimer.singleShot(delay, lambda: self._start_page_if_still(gen, key))

    def _start_page_if_still(self, gen: int, key: str) -> None:
        if gen != self._page_gen or self._kind is not None or self._disposed:
            return
        if not self._page_is_up(key) or self._is_seen(key) or not self._page_usable(key):
            return
        steps = tour.steps_for(key)
        if steps:
            self._begin("page", key, steps)

    def _page_is_up(self, key: str) -> bool:
        win = self._win
        if win.isHidden() or win.isMinimized():
            return False
        if key == "chat":
            return bool(win.is_chat_open())
        try:
            return key in win.visible_page_keys()
        except RuntimeError:
            return False

    def _begin(self, kind: str, key: str, steps: tuple) -> None:
        self._ensure_mark()
        if self._mark is None:
            return
        self._kind, self._key, self._steps, self._i = kind, key, tuple(steps), -1
        self._show_from(0)

    def _show_from(self, i: int) -> None:
        """从第 `i` 步起摆第一个认得出锚的那一步；一步都没有了就算看完。"""
        steps = self._steps
        n = len(steps)
        rect = None
        while i < n:
            status, rect, _on_sidebar = self._resolve(steps[i])
            if status != "skip":
                break
            i += 1
        if i >= n or self._mark is None:
            self._finish(skipped=False)
            return
        self._i = i
        last = not any(self._resolve(s)[0] != "skip" for s in steps[i + 1:])
        self._sync_hold(steps[i])
        self._mark.set_step(steps[i].text, i, n, last)
        self._mark.point_at(rect)
        self._mark.show_quietly()
        # 锚点上那圈描边：指着控件的那几步戴着（眼睛、居中的没有）
        self._ring_on(self._target_widget(steps[i])[0] if rect is not None else None)

    def _replace(self) -> None:
        """窗口 / 侧栏动了：现在这一步按新位置再指一遍（锚此刻认不出就不动）。"""
        if self._mark is None or self._kind is None or self._i < 0 or self._i >= len(self._steps):
            return
        if self._mark.isHidden():
            return
        status, rect, _on_sidebar = self._resolve(self._steps[self._i])
        if status != "skip":
            self._mark.point_at(rect)
            self._ring_follow()

    def _on_advance(self) -> None:
        if self._kind is None:
            return
        self._show_from(self._i + 1)

    def _on_skip(self) -> None:
        if self._kind is None:
            return
        self._finish(skipped=True)

    def _finish(self, *, skipped: bool) -> None:
        kind, key = self._kind, self._key
        self._page_gen += 1
        self._hide_mark()
        self._release_hold()
        self._kind, self._key, self._steps, self._i = None, "", (), -1
        if kind == "app":
            # 跳过 = 「别再冒了」（用户拍板）；看完只记认门那一圈，接着冒排着的那一页
            self._mark_seen(seen.ALL if skipped else seen.APP)
            if not skipped:
                pending = self._pending_page or (self._win.current_page_key() or "")
                self._pending_page = ""
                self._maybe_page_tour(pending, delay=0)
        elif kind == "page" and key:
            self._mark_seen(key)

    # ------------------------------------------------------------ 锚

    def _resolve(self, step) -> tuple:
        """这一步指着哪：("ok", 全局矩形 | None, 在不在侧栏上) / ("skip", None, False)。永不抛。
        自检那一遍（`_dry_run`）一步都不跳：自检的窗口从没显示过，什么都不「露着」，认不出就居中摆。"""
        try:
            status, rect, on_sidebar = self._resolve_raw(step)
        except RuntimeError:
            status, rect, on_sidebar = "skip", None, False
        if status == "skip" and self._dry_run:
            return "ok", None, on_sidebar
        return status, rect, on_sidebar

    def _target_widget(self, step) -> tuple:
        """这一步指着哪个控件：(控件 | None, 在不在侧栏上)。眼睛那一步与认不出记号的给 (None, False)。
        同一份查法给 `_resolve_raw`（算矩形）与锚点描边（`_ring_on`）用，两边不许各写一份。"""
        win = self._win
        kind, arg = tour.anchor_kind(step.anchor)
        if kind == "eye":
            return None, False
        page = self._page_widget()
        if kind != "sidebar" and page is not None:
            # 某一页的引导里先找这一页上同名的记号（资源页的「搜索」是页里那一格，不是侧栏那颗）
            w = self._find_anchor(page, step.anchor)
            if w is not None:
                return w, False
            if kind == "widget":
                return None, False
        if kind == "sidebar":
            sidebar = getattr(win, "_sidebar", None)
            buttons = getattr(sidebar, "buttons", None) or {}
            btn = buttons.get(arg)
            if btn is None:
                for alias, real in tour.PAGE_ALIASES.items():
                    if real == arg and alias in buttons:
                        btn = buttons[alias]
                        break
            return btn, btn is not None
        if kind in ("account", "search"):
            sidebar = getattr(win, "_sidebar", None)
            w = getattr(sidebar, "_account" if kind == "account" else "_search", None)
            return w, w is not None
        return None, False

    def _resolve_raw(self, step) -> tuple:
        win = self._win
        kind, _arg = tour.anchor_kind(step.anchor)
        if kind == "eye":
            eye = getattr(win, "_eye", None)
            if eye is None or eye.isHidden():
                return "skip", None, False
            return "ok", QRect(eye.body_geometry()), False
        w, on_sidebar = self._target_widget(step)
        if w is None:
            # 侧栏上没有这一项 / 没有头像与搜索框：跳过；页面上认不出记号：居中摆
            if kind in _SIDEBAR_KINDS:
                return "skip", None, False
            return "ok", None, False
        status, rect, _ = self._widget_rect(w)
        return status, rect, bool(on_sidebar)

    def _page_widget(self):
        key = self._key if self._kind == "page" else (self._win.current_page_key() or "")
        pages = getattr(self._win, "_pages", None) or {}
        return pages.get(key)

    @staticmethod
    def _find_anchor(root, name: str):
        try:
            from ui.widgets.coach_mark import find_anchor
        except ImportError:
            return None
        return find_anchor(root, name)

    def _widget_rect(self, w) -> tuple:
        if w.isHidden() or not w.isVisible() or w.window() is not self._win:
            return "skip", None, False
        return "ok", QRect(w.mapToGlobal(QPoint(0, 0)), w.size()), False

    # ------------------------------------------------------------ 气泡与侧栏

    def _ensure_mark(self) -> None:
        if self._mark is not None or self._disposed:
            return
        try:
            from ui.widgets.coach_mark import CoachMark
        except ImportError as exc:
            print(f"[tour] 气泡控件建不出来: {exc!r}", file=sys.stderr, flush=True)
            return
        mark = CoachMark(self._win)
        mark.advance.connect(self._on_advance)
        mark.skip.connect(self._on_skip)
        self._mark = mark

    def _hide_mark(self) -> None:
        self._ring_off()
        if self._mark is not None:
            try:
                self._mark.hide()
            except RuntimeError:
                self._mark = None

    # ------------------------------------------------------------ 锚点上的那圈描边（2026-10-12）

    def _ring_on(self, widget) -> None:
        """给这一步的锚点戴上那圈会呼吸的描边（侧栏项 / 头像 / 搜索 / 页面上打了记号的控件）；
        `widget` 为 None（眼睛、居中那几步）或它没有父件就摘掉。同一个锚点只是重摆，不重建。"""
        if widget is None or self._disposed:
            self._ring_off()
            return
        try:
            parent = widget.parentWidget()
        except RuntimeError:
            parent = None
        if parent is None:
            self._ring_off()
            return
        ring = self._ring
        if ring is not None:
            try:
                if ring.anchor() is widget:
                    ring.follow()
                    if ring.isHidden():
                        ring.show()
                    return
            except RuntimeError:
                self._ring = None
            self._ring_off()
        try:
            from ui.widgets.coach_mark import _AnchorRing
        except ImportError as exc:
            print(f"[tour] 锚点描边建不出来: {exc!r}", file=sys.stderr, flush=True)
            return
        ring = _AnchorRing(widget)
        ring.show()
        self._ring = ring

    def _ring_off(self) -> None:
        ring, self._ring = self._ring, None
        if ring is None:
            return
        try:
            ring.hide()
            ring.deleteLater()
        except RuntimeError:
            pass

    def _ring_follow(self) -> None:
        if self._ring is None:
            return
        try:
            self._ring.follow()
        except RuntimeError:
            self._ring = None

    def _sync_hold(self, step) -> None:
        kind, _arg = tour.anchor_kind(step.anchor)
        want = self._kind == "app" or (kind in _SIDEBAR_KINDS and self._resolve(step)[2])
        self._set_hold(bool(want))

    def _release_hold(self) -> None:
        self._set_hold(False)

    def _set_hold(self, on: bool) -> None:
        if on == self._held:
            return
        fn = getattr(getattr(self._win, "_sidebar", None), "hold_open", None)
        if not callable(fn):
            return
        self._held = on
        try:
            fn(on)
        except RuntimeError:
            self._held = False

    def _on_sidebar_width(self, _width: int) -> None:
        self._replace()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        if obj is self._win and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._replace()
        return False
