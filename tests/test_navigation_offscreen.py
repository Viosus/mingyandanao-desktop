"""页面导航与动作契约测试（离屏）。

背景（2026-08-28）：各页原先**零跳转**——想从核对页去订单页只能靠一句死文案，
用户得自己在侧栏找。而 AI 要能「打开核对页并定位到这 8 条错误」也需要这条通道。

锁四件事：
1. 页面 emit navigate → 壳层真的切页；
2. `_go(key)` 的旧调用不破（main.py 的自检循环依赖它）；
3. 带参数跳转会走到 on_enter/apply_params，并返回中文结果（AI 回灌用）；
4. 提示条的按钮点下去能发出正确的跳转请求。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _window():
    from activity.main_window import MainWindow

    return MainWindow()


# ---------------------------------------------------------------- 基础导航

def test_legacy_go_still_works() -> None:
    """`_go(key)` 不带参数的旧调用必须继续可用（main.py 自检循环靠它）。

    v0.2 起对话常驻左侧、不在页面栈里，所以 `_go("chat")` 走的是「展开对话栏」
    那条路——`_pages` 里仍有它（自检要遍历），但栈不会切过去。
    """
    win = _window()
    for key in win._pages:  # noqa: SLF001
        said = win._go(key)  # noqa: SLF001
        assert isinstance(said, str) and said
        if key == "chat":
            # 窗口没 show 时分栏按比例缩到实际宽度，所以只断言「没被折叠」，
            # 不断言绝对像素（那会锁死一个跟窗口尺寸相关的偶然值）
            assert win._split.sizes()[0] > 0      # noqa: SLF001
        else:
            assert win._stack.currentWidget() is win._pages[key]  # noqa: SLF001


def test_go_returns_chinese_result() -> None:
    """返回中文人话——AI 跳转后这句会作为工具结果回灌给模型。"""
    win = _window()
    msg = win._go("check")  # noqa: SLF001
    assert isinstance(msg, str)
    assert "核对" in msg or "已打开" in msg
    # 未知页面如实说，不静默
    bad = win._go("no_such_page")  # noqa: SLF001
    assert "没有" in bad


def test_page_navigate_signal_switches_page() -> None:
    """页面 emit navigate → 壳层切页（页面之间不互相持有引用）。"""
    win = _window()
    win._go("orders")  # noqa: SLF001
    orders = win._pages["orders"]  # noqa: SLF001

    orders.navigate.emit("check", None)
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["check"]  # noqa: SLF001


def test_page_go_helper() -> None:
    """PageActivity.go() 是页面内部发起跳转的便捷方法。"""
    win = _window()
    win._go("check")  # noqa: SLF001
    win._pages["dwg"].go("orders")  # noqa: SLF001
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["orders"]  # noqa: SLF001


# ---------------------------------------------------------------- 参数与生命周期

def test_params_reach_apply_params() -> None:
    """带参数跳转要走到 apply_params，并把中文结果返回。"""
    from activity._base import PageActivity

    win = _window()
    seen: list[dict] = []

    class Probe(PageActivity):
        page_key = "orders"
        page_title = "订单"

        def apply_params(self, params: dict) -> str:
            seen.append(params)
            return f"已定位到 {params.get('focus')}"

    probe = Probe()
    win._pages["orders"] = probe          # noqa: SLF001
    win._stack.addWidget(probe)           # noqa: SLF001

    msg = win._go("orders", {"focus": "import"})  # noqa: SLF001
    assert seen == [{"focus": "import"}]
    assert msg == "已定位到 import"


def test_enter_leave_lifecycle() -> None:
    from activity._base import PageActivity

    win = _window()
    events: list[str] = []

    class Probe(PageActivity):
        page_key = "kb"
        page_title = "记录库"

        def on_enter(self, params=None) -> None:
            events.append("enter")

        def on_leave(self) -> None:
            events.append("leave")

    probe = Probe()
    win._pages["kb"] = probe       # noqa: SLF001
    win._stack.addWidget(probe)    # noqa: SLF001

    win._go("kb")        # noqa: SLF001 - 进入
    win._go("orders")    # noqa: SLF001 - 离开
    assert events == ["enter", "leave"]


def test_history_and_back() -> None:
    """历史只记页面栈里的页；对话常驻不参与前进后退。"""
    win = _window()
    win._go("dwg")      # noqa: SLF001
    win._go("orders")   # noqa: SLF001
    win._go("check")    # noqa: SLF001

    assert win.go_back() is True
    assert win._stack.currentWidget() is win._pages["orders"]  # noqa: SLF001
    assert win.go_back() is True
    assert win._stack.currentWidget() is win._pages["dwg"]     # noqa: SLF001


def test_history_is_bounded() -> None:
    """历史有上限，长时间使用不会无限增长。"""
    win = _window()
    for _ in range(40):
        win._go("chat")     # noqa: SLF001
        win._go("orders")   # noqa: SLF001
    assert len(win._history) <= win._HISTORY_MAX  # noqa: SLF001


def test_stage_changed_signal_reaches_shell() -> None:
    """页面通知阶段变化 → 壳层收到（阶段条落地前先只刷底栏，不该抛异常）。"""
    win = _window()
    win._pages["orders"].notify_stage_changed()  # noqa: SLF001
    _app.processEvents()


# ---------------------------------------------------------------- 提示条

def test_hint_bar_emits_navigate() -> None:
    from ui.widgets.hint_bar import HintBar

    bar = HintBar()
    got: list[tuple] = []
    bar.navigate.connect(lambda page, params: got.append((page, params)))

    assert bar.isHidden()
    bar.show_hint("库里还没有单据。", action="去导入", page="chat",
                  params={"focus": "import"})
    assert not bar.isHidden()
    bar._action.click()  # noqa: SLF001
    assert got == [("chat", {"focus": "import"})]

    bar.clear()
    assert bar.isHidden()


def test_hint_bar_alt_action() -> None:
    """不跳页的动作按钮（如「立即重跑核对」）发 triggered。"""
    from ui.widgets.hint_bar import HintBar

    bar = HintBar()
    fired: list[str] = []
    bar.triggered.connect(fired.append)
    bar.show_hint("还没跑过核对。", alt_action="立即重跑", alt_signal="rerun_check")
    bar._alt.click()  # noqa: SLF001
    assert fired == ["rerun_check"]


def test_pages_show_actionable_hint_when_empty(tmp_path, monkeypatch) -> None:
    """空库时订单页/核对页给的是**可点的**提示，不再是死文案。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / "empty.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders.refresh()
    assert not orders._bar.isHidden()          # noqa: SLF001
    assert orders._bar._target == ("chat", {"focus": "import"})  # noqa: SLF001

    check = CheckActivity()
    check.refresh()
    assert not check._bar.isHidden()           # noqa: SLF001


# ---------------------------------------------------------------- 对话常驻

def test_chat_panel_collapses_and_reopens() -> None:
    """对话栏可折叠：折起来工作区占满，再展开回来。"""
    win = _window()
    assert win._split.sizes()[0] > 0        # noqa: SLF001 - 默认展开

    assert win.toggle_chat() is False
    assert win._split.sizes()[0] == 0       # noqa: SLF001 - 真折没了

    assert win.toggle_chat() is True
    assert win._split.sizes()[0] > 0        # noqa: SLF001


def test_go_chat_expands_collapsed_panel() -> None:
    """折起来之后 AI 说「我们聊聊」也能把它叫回来。"""
    win = _window()
    win.toggle_chat()
    assert win._split.sizes()[0] == 0       # noqa: SLF001
    said = win._go("chat")                  # noqa: SLF001
    assert win._split.sizes()[0] > 0        # noqa: SLF001
    assert "对话" in said


def test_ask_ai_prefills_but_does_not_send() -> None:
    """阶段底栏的「问 AI」只起个头，发不发由用户决定（人在环）。"""
    win = _window()
    win._ask_ai("我现在该做什么？")          # noqa: SLF001
    assert "我现在该做什么？" in win._chat._input.toPlainText()  # noqa: SLF001
    # 没有真的发出去：消息流里没有用户气泡
    assert win._chat._worker is None         # noqa: SLF001


def test_prefill_never_clobbers_user_typing() -> None:
    """用户自己打了一半的字，绝不能被引导文案覆盖掉。"""
    win = _window()
    win._chat._input.setPlainText("我自己打的半句")   # noqa: SLF001
    win._ask_ai("引导文案")                            # noqa: SLF001
    assert win._chat._input.toPlainText() == "我自己打的半句"  # noqa: SLF001
