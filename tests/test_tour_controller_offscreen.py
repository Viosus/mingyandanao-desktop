"""新手引导什么时候冒、指着谁、看完记在谁名下（`activity/tour_controller.py`，离屏，2026-10-11）。

用户原话：「第一次打开应用的时候会有小助手告诉他们每个功能在哪里，点进功能里会有小助手告诉他们具体怎么用……
只有初次使用的用户会看到指引，不要让老用户被这些引导打扰。」钉住的：

- 第一次用：首页进门之后 `start_if_first_run` 冒认门那一圈（第一步的字逐字是文案第一行），「下一步」按到
  「知道了」记 `app`，接着冒首页那几步；
- 全看过的人（`"*"`）：气泡控件**根本不建**（`test_no_hints_ui` 的运行时扫描连藏着的标签都查）；
- 一页的引导只冒一次；没看完切走 = 那一页算看过、气泡收起；
- `interrupt` / `dispose` 收起但**不记**；跳过认门那一圈记 `"*"`（用户拍板：跳过就是别再冒了）；
- 认门时侧栏按住展开、完了放开；眼睛藏着那一步跳过；
- **文案里的每一个锚在真主窗口上都认得出**（文案与界面不许走散）；
- 设置页「重新看一遍」清掉记录从头来；登录那一刻没登录时看过的算到账号头上；
- 自检那一遍（`rehearse`）走两步、走完气泡收起、一个字不记；
- 切页那一刻不重读 ui.yaml（看过的名单按账号缓存，`test_switch_lag_guards` 那一族）。

conftest 会话级把 `seen.AUTO` 关着（别的用例建主窗口不冒泡），这里的 `tour_on` 夹具自己打开、把「现在是谁」
钉成一个名字；看过记录经 `update_ui_config` 写进 conftest 隔离出来的那份 ui.yaml。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from bll.onboarding import seen, tour  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 槽里抛过异常就判红（conftest 的 no_slot_errors：Qt 会把槽里的异常吞掉、用例照样绿）
pytestmark = pytest.mark.usefixtures("no_slot_errors")

USER = "张三"


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


def _wait(ms: int) -> None:
    QTest.qWait(ms)


@pytest.fixture
def tour_on(monkeypatch):
    """打开引导、把「现在是谁」钉死。"""
    monkeypatch.setattr(seen, "AUTO", True)
    monkeypatch.setattr(seen, "current_user", lambda: USER)
    yield


@pytest.fixture
def win(tour_on):
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _settle()
    yield w
    try:
        if w.isMinimized():
            w.showNormal()
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _ctl(win):
    return win._tour_ctl                                          # noqa: SLF001


def _mark_text(win) -> str:
    mark = ps.coach_mark(win)
    label = mark.findChild(QLabel, "tourText") if mark is not None else None
    return label.text() if label is not None else ""


def _press(win, text: str) -> None:
    mark = ps.coach_mark(win)
    for btn in mark.findChildren(QPushButton):
        if btn.text() == text and btn.isVisibleTo(mark):
            btn.click()
            _settle()
            return
    raise AssertionError(f"气泡上没有「{text}」这颗键")


def _next_text(win) -> str:
    mark = ps.coach_mark(win)
    for btn in mark.findChildren(QPushButton):
        if btn.text() in (tour.BTN_NEXT, tour.BTN_DONE):
            return btn.text()
    return ""


def _click_through(win, kind: str, limit: int = 30) -> list:
    """一直按「下一步」直到这一种引导结束，回每一步的字。"""
    texts = []
    for _ in range(limit):
        state = ps.tour_state(win)
        if state["kind"] != kind or not state["visible"]:
            break
        texts.append(_mark_text(win))
        _press(win, _next_text(win))
    return texts


def _prime(win, *keys: str) -> None:
    """先记下看过了哪些，再走一遍启动那一拍（认门那一圈于是不冒）。"""
    if keys:
        assert seen.mark_seen(USER, *keys)
    _ctl(win).start_if_first_run()
    _settle()


# ---------------------------------------------------------------- 认门那一圈

def test_first_run_shows_the_app_tour_then_the_home_tour(win) -> None:
    from ui.widgets.coach_mark import CoachMark

    win._go("home")                                               # noqa: SLF001
    assert win.findChild(CoachMark) is None, "认门之前气泡不该建"
    _ctl(win).start_if_first_run()
    _settle()
    state = ps.tour_state(win)
    assert state["kind"] == "app" and state["index"] == 0 and state["visible"]
    assert _mark_text(win) == tour.app_steps()[0].text
    texts = _click_through(win, "app")
    assert texts[0] == tour.app_steps()[0].text
    assert seen.is_seen(USER, seen.APP)
    assert not seen.is_seen(USER, seen.ALL)
    # 认完门接着冒首页那几步（进门时记下的 pending）
    state = ps.tour_state(win)
    assert state["kind"] == "page" and state["key"] == "home" and state["visible"], state
    assert _mark_text(win) == tour.steps_for("home")[0].text
    _click_through(win, "page")
    assert seen.is_seen(USER, "home")
    assert not ps.tour_state(win)["visible"]


def test_a_user_who_has_seen_everything_gets_no_mark_at_all(win) -> None:
    from ui.widgets.coach_mark import CoachMark

    _prime(win, seen.ALL)
    for key in ("home", "orders", "format", "check", "dict", "settings"):
        win._go(key)                                              # noqa: SLF001
    win.open_ai_panel(focus=False)
    _wait(450)
    assert win.findChild(CoachMark) is None
    assert not ps.tour_state(win)["mark"]


def test_skipping_the_app_tour_marks_everything_seen(win) -> None:
    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    assert ps.tour_state(win)["kind"] == "app"
    _press(win, tour.BTN_SKIP)
    assert not ps.tour_state(win)["visible"]
    assert seen.is_seen(USER, seen.ALL)
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert not ps.tour_state(win)["visible"], "跳过 = 别再冒了（用户拍板）"


def test_the_sidebar_is_held_open_during_the_app_tour_and_released_after(win) -> None:
    calls = []
    win._sidebar.hold_open = lambda on: calls.append(on)         # noqa: SLF001
    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    assert calls == [True]
    _press(win, tour.BTN_SKIP)
    assert calls == [True, False]


def test_a_hidden_eye_skips_the_eye_step(win) -> None:
    eye_text = next(s.text for s in tour.app_steps() if tour.anchor_kind(s.anchor)[0] == "eye")
    win._eye.hide()                                               # noqa: SLF001
    assert win._eye.isHidden()                                    # noqa: SLF001
    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    texts = _click_through(win, "app")
    assert eye_text not in texts
    assert len(texts) == len(tour.app_steps()) - 1, texts


def test_esc_skips_the_tour(win) -> None:
    from PySide6.QtCore import Qt

    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    assert ps.tour_state(win)["visible"]
    QTest.keyClick(ps.coach_mark(win), Qt.Key.Key_Escape)
    _settle()
    assert not ps.tour_state(win)["visible"]
    assert seen.is_seen(USER, seen.ALL)


# ---------------------------------------------------------------- 进某一页那几步

def test_each_page_tour_shows_once(win) -> None:
    _prime(win, seen.APP, "home")
    win._go("orders")                                             # noqa: SLF001
    assert not ps.tour_state(win)["visible"], "进门 300 毫秒后才冒"
    _wait(450)
    state = ps.tour_state(win)
    assert state["kind"] == "page" and state["key"] == "orders" and state["visible"], state
    assert _mark_text(win) == tour.steps_for("orders")[0].text
    texts = _click_through(win, "page")
    assert texts and seen.is_seen(USER, "orders")
    win._go("home")                                               # noqa: SLF001
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert not ps.tour_state(win)["visible"], "一页只冒一次"


def test_switching_pages_mid_tour_marks_that_page_seen_and_closes(win) -> None:
    _prime(win, seen.APP, "home", "check")
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["key"] == "orders"
    win._go("check")                                              # noqa: SLF001
    _settle()
    assert not ps.tour_state(win)["visible"]
    assert ps.tour_state(win)["kind"] is None
    assert seen.is_seen(USER, "orders"), "没看完切走 = 这一页算看过"
    _wait(450)
    assert not ps.tour_state(win)["visible"]


def test_opening_the_ai_panel_shows_the_chat_tour(win) -> None:
    _prime(win, seen.APP, "home")
    win.open_ai_panel(focus=False)
    _wait(450)
    state = ps.tour_state(win)
    assert state["kind"] == "page" and state["key"] == "chat" and state["visible"], state
    assert _mark_text(win) == tour.steps_for("chat")[0].text


def test_interrupt_and_dispose_hide_without_marking(win) -> None:
    _prime(win, seen.APP, "home")
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["visible"]
    _ctl(win).interrupt()
    assert not ps.tour_state(win)["visible"]
    assert not seen.is_seen(USER, "orders")
    win._go("home")                                               # noqa: SLF001
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["visible"], "没记看过，下次进来照冒"
    _ctl(win).dispose()
    assert ps.coach_mark(win) is None
    assert not seen.is_seen(USER, "orders")
    win._go("home")                                               # noqa: SLF001
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.coach_mark(win) is None, "关窗之后再也不冒"


def test_tearing_a_page_off_interrupts_its_tour(win) -> None:
    _prime(win, seen.APP, "home")
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["visible"]
    win.open_in_window("orders")
    _settle()
    assert not ps.tour_state(win)["visible"]
    assert not seen.is_seen(USER, "orders")
    win._windows["orders"].close()                                # noqa: SLF001
    _settle()


def test_page_switches_do_not_reread_the_seen_record(win, monkeypatch) -> None:
    _prime(win, seen.APP, "home", "orders", "check", "format")
    calls = []
    real = seen.seen_keys
    monkeypatch.setattr(seen, "seen_keys", lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    for key in ("orders", "check", "format", "orders", "home"):
        win._go(key)                                              # noqa: SLF001
    _wait(450)
    assert calls == [], "切页那一刻不重读看过的名单（按账号缓存）"


# ---------------------------------------------------------------- 文案与界面不许走散

def test_every_anchor_in_the_copy_resolves_on_a_real_window(win) -> None:
    from ui.widgets.coach_mark import find_anchor

    t = tour.load_tour()
    assert t.app and t.pages and not t.problems, t.problems
    buttons = win._sidebar.buttons                                # noqa: SLF001
    problems = []

    def check_shell(section: str, step) -> bool:
        kind, arg = tour.anchor_kind(step.anchor)
        if kind == "sidebar":
            aliases = [a for a, real in tour.PAGE_ALIASES.items() if real == arg]
            if arg not in buttons and not any(a in buttons for a in aliases):
                problems.append(f"{section}: 侧栏上没有「{arg}」这一项")
            return True
        if kind == "eye":
            if not hasattr(win._eye, "body_geometry"):          # noqa: SLF001
                problems.append(f"{section}: 眼睛没有 body_geometry")
            return True
        return False

    for step in t.app:
        if not check_shell("app", step):
            problems.append(f"app: 认门那一圈只许指侧栏与眼睛，「{step.anchor}」不是")
    for key, steps in t.pages.items():
        page = win._pages.get(key)                                # noqa: SLF001
        if page is None:
            problems.append(f"page:{key}: 没有这一页")
            continue
        win._go(key)                                              # noqa: SLF001
        _settle()
        for step in steps:
            if check_shell(f"page:{key}", step):
                continue
            if find_anchor(page, step.anchor) is None:
                problems.append(f"page:{key}: 页面上没有打「{step.anchor}」这个记号")
    assert not problems, "文案与界面走散了：\n" + "\n".join(problems)


# ---------------------------------------------------------------- 重来、登录、自检

def test_restart_clears_and_starts_again(win) -> None:
    _prime(win, seen.ALL)
    assert not ps.tour_state(win)["mark"]
    _ctl(win).restart()
    _settle()
    assert not seen.is_seen(USER, seen.ALL)
    state = ps.tour_state(win)
    assert state["kind"] == "app" and state["visible"], state
    assert _mark_text(win) == tour.app_steps()[0].text


def test_the_settings_button_restarts_through_the_shell_hook(win) -> None:
    _prime(win, seen.ALL)
    win._go("settings")                                           # noqa: SLF001
    settings = win._pages["settings"]                             # noqa: SLF001
    settings._tour_btn.click()                                    # noqa: SLF001
    _settle()
    assert ps.tour_state(win)["kind"] == "app" and ps.tour_state(win)["visible"]
    assert not seen.is_seen(USER, seen.ALL)


def test_logging_in_claims_what_the_guest_saw(win, monkeypatch) -> None:
    monkeypatch.setattr(seen, "current_user", lambda: seen.GUEST)
    assert seen.mark_seen(seen.GUEST, seen.APP, "home")
    _ctl(win).start_if_first_run()
    _settle()
    assert not ps.tour_state(win)["mark"], "没登录的人看过了，不冒"
    monkeypatch.setattr(seen, "current_user", lambda: USER)
    _ctl(win).on_identity_changed()
    assert seen.is_seen(USER, seen.APP) and seen.is_seen(USER, "home")
    assert not ps.tour_state(win)["visible"], "同一次启动里不再认一遍门"


# ---------------------------------------------------------------- 锚点上的描边（2026-10-12 第 6 条）

def test_the_current_anchor_wears_a_ring_that_follows_next_and_goes_away(win) -> None:
    """认门那一圈：第一步「首页」那一项戴着环（父件是侧栏、几何等于那一项）；按「下一步」环挪到「资源」；
    「跳过」之后环没了、它的呼吸动画停了。"""
    from PySide6.QtCore import QVariantAnimation

    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    assert ps.tour_state(win)["kind"] == "app"
    buttons = win._sidebar.buttons                                # noqa: SLF001
    first = tour.anchor_kind(tour.app_steps()[0].anchor)
    second = tour.anchor_kind(tour.app_steps()[1].anchor)
    assert first[0] == "sidebar" and second[0] == "sidebar", "这条用例按前两步都指侧栏写的"
    ring = ps.anchor_ring(win)
    assert ring is not None and not ring.isHidden()
    btn = buttons[first[1]]
    assert ring.parentWidget() is btn.parentWidget() is win._sidebar   # noqa: SLF001
    assert ring.geometry() == btn.geometry()
    assert ps.ring_animating(ring)
    _press(win, tour.BTN_NEXT)
    ring2 = ps.anchor_ring(win)
    assert ring2 is not None and not ring2.isHidden()
    assert ring2.geometry() == buttons[second[1]].geometry(), "环要跟着挪到下一步的锚点上"
    assert ring is not ring2 or ring2.anchor() is buttons[second[1]]
    _press(win, tour.BTN_SKIP)
    assert ps.anchor_ring(win) is None, "跳过之后环没了"
    assert ring2._anim.state() != QVariantAnimation.State.Running, "环收了动画也要停"   # noqa: SLF001
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_eye_step_and_centred_steps_wear_no_ring(win) -> None:
    """眼睛那一步与认不出锚、居中摆的那几步没有环（环是给控件戴的）。"""
    eye_i = next(i for i, s in enumerate(tour.app_steps()) if tour.anchor_kind(s.anchor)[0] == "eye")
    win._go("home")                                               # noqa: SLF001
    _ctl(win).start_if_first_run()
    _settle()
    for _ in range(eye_i):
        _press(win, tour.BTN_NEXT)
    state = ps.tour_state(win)
    assert state["index"] == eye_i and state["visible"]
    assert ps.anchor_ring(win) is None, "眼睛那一步没有环"
    _press(win, tour.BTN_SKIP)


def test_interrupt_and_window_hide_take_the_ring_off(win) -> None:
    _prime(win, seen.APP, "home")
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["visible"]
    had_ring = ps.anchor_ring(win) is not None
    _ctl(win).interrupt()
    assert ps.anchor_ring(win) is None
    # 再冒一次、把主窗口最小化：环跟着气泡一起收；回来再戴上
    win._go("home")                                               # noqa: SLF001
    win._go("orders")                                             # noqa: SLF001
    _wait(450)
    assert ps.tour_state(win)["visible"]
    assert (ps.anchor_ring(win) is not None) == had_ring
    win.showMinimized()
    _ctl(win).on_window_state_changed()
    assert ps.anchor_ring(win) is None
    win.showNormal()
    _settle()
    _ctl(win).on_window_state_changed()
    _settle()
    assert ps.tour_state(win)["visible"]
    assert (ps.anchor_ring(win) is not None) == had_ring
    _ctl(win).dispose()
    assert ps.anchor_ring(win) is None


def test_rehearse_exercises_two_steps_and_writes_nothing(monkeypatch) -> None:
    from activity.main_window import MainWindow

    monkeypatch.setattr(seen, "AUTO", False)
    writes = []
    monkeypatch.setattr(seen, "mark_seen", lambda *a: writes.append(a))
    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _settle()
    try:
        assert _ctl(w).rehearse() == 2
        mark = ps.coach_mark(w)
        assert mark is not None and mark.isHidden()
        assert ps.tour_state(w)["kind"] is None
        assert writes == []
    finally:
        w.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
