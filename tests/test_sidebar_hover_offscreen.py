"""侧栏鼠标展开（ui/widgets/sidebar.py + activity/main_window.py，2026-09-27）。

用户拍板「把左侧边栏的展开逻辑从按键换成鼠标挪进微缩侧边栏的时候就会自动展开，鼠标挪开就会自动收起」。
锁的都是**意图**：
- 缺省是 72px 的图标轨（字藏着）；
- 侧栏**不在根布局里**，布局里坐着一个 72px 的空位，侧栏浮在它上面——展开 / 收起工作区一个像素不挪；
- 鼠标挪进来起展开计时器、到点展开（宽 220、字露出来）；挪开起收起计时器、到点收回图标轨；
- 菜单 / 模态窗开着时不收（弹出层一开 Qt 就给栏发 Leave，照收不误的话菜单底下那一栏当场缩没）；
- 展开先动宽度、到位才摆字；收起先收字再动宽度（字不被裁半截）；
- 三个时长与 `config/ui.example.yaml` 同值、越界夹住、只在建窗口 / 重载配置时读盘（resize 与悬停不读）；
- `set_collapsed(bool)` 当场到位（`--shots` 与测试用）；收起键、写进 ui.yaml 的「人手收起」都没了。

离屏平台的光标停在 (10, 10)、正压在图标轨上，主窗口一露面侧栏就会自己展开——要看图标轨的用例先
`set_collapsed(True)`；要走真实的进 / 出路径就 `QCursor.setPos`（离屏光标会给窗口发鼠标事件，
但要等窗口 exposed 之后才有效，第一下会被吞掉）。**离屏光标的事件发给光标底下最上面那扇
exposed 的顶层窗**，不问它属于哪条用例：前面某条用例 show 过、没 close 的窗（眼睛那几扇桌面顶层窗
也算）压在那个位置上，事件就落到它头上、主窗口一个都收不到——所以走真光标的那条用例开头先把
别的顶层窗全藏起来，只留自己那扇。
等待一律 `processEvents + sleep` 自己转（`_wait_until`）：PySide2 的 QTest 没有 `qWait`，Win7 那套
环境上一调就是 AttributeError。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QCursor, QEnterEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from ui.widgets.sidebar import SIDEBAR_WIDTH, TIMING_DEFAULT, Sidebar  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_ALL = ["home", "orders", "chat", "format", "check", "kb", "customers", "meetings", "settings"]
_CURSOR_HOME = QPoint(10, 10)


def _wait_until(cond, ms: int = 1500) -> bool:
    """等到 `cond` 成立或者过了 `ms` 毫秒，期间照常跑事件循环（计时器、动画的每一帧都靠它）。

    不用 `QTest.qWait`：PySide2 的 QTest 没有它（`test_resources_page_offscreen._wait` 同一口径）。
    """
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        if cond():
            return True
        QApplication.processEvents()
        time.sleep(0.01)
    return bool(cond())


def _hide_other_windows(keep) -> None:
    """把 `keep` 之外露着的顶层窗全藏起来，**并等到它们真的不再 exposed**（文件头那一条）。

    `hide()` 只是排了一个「不再露面」的窗口系统事件，`QWindow.isExposed()` 要等事件循环跑过才翻成假，
    而离屏光标挑窗只看 isExposed()；`qWaitForWindowExposed(win)` 在 win 早已露面时不转事件循环就返回。
    不等的话下一句 `setPos` 仍把 Enter / MouseMove 发给刚藏掉的那扇（探针实测）：栏虽然经 Qt 给主窗
    补发的 Enter 展开了，「上一个收鼠标的控件」却记成了那扇窗里的东西，之后挪开时栏收不到 Leave、
    一直 underMouse——用例在「挪开」那一半红，而不是「挪进」那一半。
    """
    hidden = []
    for w in QApplication.topLevelWidgets():
        if w is not keep and w.isWindow() and not w.isHidden():
            w.hide()
            hidden.append(w)
    assert _wait_until(lambda: all(w.windowHandle() is None or not w.windowHandle().isExposed()
                                   for w in hidden)), "藏起来的窗还露着"


def _enter(w) -> None:
    QApplication.sendEvent(w, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))


def _leave(w) -> None:
    QApplication.sendEvent(w, QEvent(QEvent.Type.Leave))


def _bar() -> Sidebar:
    bar = Sidebar(pages=_ALL)
    bar.resize(bar.width(), 800)
    bar.show()
    _app.processEvents()
    bar.set_collapsed(True)          # 离屏光标压在栏上，show 那一下已经起了展开计时器
    return bar


@pytest.fixture
def bar():
    b = _bar()
    yield b
    b.close()


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()
    QCursor.setPos(_CURSOR_HOME)       # 别把离屏光标留在别处，后面的用例按它在 (10, 10) 写


# ---------------------------------------------------------------- 缺省与浮层


def test_default_is_a_72px_rail_with_labels_hidden() -> None:
    bar = Sidebar(pages=_ALL)
    assert ps.is_rail(bar) and bar.width() == T.sider_width == 72
    assert bar.buttons["home"].text() == "" and bar._wordmark.isHidden()   # noqa: SLF001
    assert not any(isinstance(c, QAbstractButton) and "侧栏" in (c.toolTip() or "")
                   for c in bar.findChildren(QAbstractButton)), "收起键该没了"
    assert not hasattr(bar, "collapse_toggled") and not hasattr(bar, "set_auto_folded")


def test_the_sidebar_floats_over_a_seat_and_is_not_in_the_root_layout(win) -> None:
    root = win.centralWidget().layout()
    seat, sidebar = win._sidebar_seat, win._sidebar                        # noqa: SLF001
    assert root.indexOf(sidebar) == -1, "侧栏进了根布局，展开就会把内容列推走"
    assert root.indexOf(seat) == 0 and seat.objectName() == "sidebarSeat"
    assert seat.width() == T.sider_width == 72
    assert sidebar.parentWidget() is win.centralWidget()
    sidebar.set_collapsed(True)
    _app.processEvents()
    assert sidebar.geometry() == QRect(0, 0, 72, win.centralWidget().height())


def test_expanding_and_collapsing_do_not_move_the_work_cell(win) -> None:
    sidebar = win._sidebar                                                  # noqa: SLF001
    sidebar.set_collapsed(True)
    _app.processEvents()
    work0 = win._work_cell.geometry()                                       # noqa: SLF001
    column0 = win._split.parentWidget().geometry()                          # noqa: SLF001
    sidebar.set_collapsed(False)
    _app.processEvents()
    assert sidebar.width() == T.px(SIDEBAR_WIDTH) == 220
    assert win._work_cell.geometry() == work0, "展开把工作区推走了"          # noqa: SLF001
    assert win._split.parentWidget().geometry() == column0                  # noqa: SLF001
    assert sidebar.geometry().right() > win._sidebar_seat.width(), "展开时要盖到内容列上"  # noqa: SLF001
    # 半屏的 AI 栏开着也一样不动
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat0, work1 = win._chat_holder.geometry(), win._work_cell.geometry()   # noqa: SLF001
    sidebar.set_collapsed(True)
    _app.processEvents()
    assert (win._chat_holder.geometry(), win._work_cell.geometry()) == (chat0, work1)  # noqa: SLF001


def test_the_expanded_sidebar_stacks_above_the_content_column(win) -> None:
    """浮层要真的浮在**上面**：展开到 220 时，(150, 300) 这一点摸到的是侧栏里的东西，不是内容列。

    内容列（`contentColumn`）建在侧栏之后、在 central 的子控件里排它后面，所以谁在上面全靠
    `_place_sidebar` 里那一句 `raise_()`——它没了，侧栏「展开」了但整个压在内容列底下，
    工作区一个像素不挪的同时人也一个字看不见。`childAt` 按叠放顺序从最上面找，正好验这件事。
    三种到位方式都验：`set_collapsed(False)` 当场到位、`_on_expand_timer` 走动画（每一帧
    `width_changed` → `_place_sidebar`）、收回图标轨之后那一点该是内容列的。
    """
    sidebar, central = win._sidebar, win.centralWidget()                    # noqa: SLF001
    column = win._split.parentWidget()                                      # noqa: SLF001
    probe = QPoint(150, 300)

    def hit():
        w = central.childAt(probe)
        assert w is not None, "central 在 (150, 300) 摸不到任何子控件"
        return w

    sidebar.set_collapsed(True)
    _app.processEvents()
    assert column.isAncestorOf(hit()), "图标轨只有 72 宽，(150, 300) 该是内容列的"
    sidebar.set_collapsed(False)
    _app.processEvents()
    assert sidebar.geometry().contains(probe)
    assert sidebar.isAncestorOf(hit()), "展开了却压在内容列底下（raise_ 没起作用）"
    # 动画那条路：每一帧都经 width_changed → _place_sidebar，到位之后同样得在最上面
    sidebar.set_collapsed(True)
    _app.processEvents()
    assert column.isAncestorOf(hit())
    sidebar._on_expand_timer()                                              # noqa: SLF001
    assert _wait_until(lambda: sidebar.width() == 220 and sidebar.buttons["home"].text() == "首页")
    _app.processEvents()
    assert sidebar.isAncestorOf(hit()), "动画展开到位之后压在内容列底下"
    sidebar.set_collapsed(True)
    _app.processEvents()
    assert column.isAncestorOf(hit()), "收回图标轨之后 (150, 300) 该还给内容列"


def test_set_collapsed_is_synchronous_for_the_screenshots(bar) -> None:
    bar.set_collapsed(False)
    assert not ps.is_rail(bar) and bar.width() == 220
    assert bar.buttons["home"].text() == "首页" and not bar._wordmark.isHidden()   # noqa: SLF001
    assert bar._anim.state() != bar._anim.State.Running                     # noqa: SLF001
    bar.set_collapsed(True)
    assert ps.is_rail(bar) and bar.width() == 72 and bar.buttons["home"].text() == ""
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "set_collapsed(True)" in src and "set_collapsed(False)" in src
    assert "_rail" in src and "_sidebar_expanded" in src, "--shots 要有图标轨与展开浮层两张"


# ---------------------------------------------------------------- 进 / 出


def test_entering_starts_the_expand_timer_and_the_timer_expands(bar) -> None:
    assert not bar._expand_timer.isActive()                                 # noqa: SLF001
    _enter(bar)
    assert bar._expand_timer.isActive(), "鼠标进来没起展开计时器"            # noqa: SLF001
    assert bar.width() == 72, "扫过去的那一下就弹出来了，该等一小会"
    bar._on_expand_timer()                                                  # noqa: SLF001
    assert _wait_until(lambda: bar.width() == 220 and bar.buttons["home"].text() == "首页")
    assert not ps.is_rail(bar) and not bar._wordmark.isHidden()               # noqa: SLF001
    assert all(not cap.isHidden() for cap in bar._section_labels)           # noqa: SLF001


def test_leaving_starts_the_collapse_timer_and_it_collapses(bar) -> None:
    bar.set_collapsed(False)
    _leave(bar)
    assert bar._collapse_timer.isActive(), "鼠标挪开没起收起计时器"           # noqa: SLF001
    assert bar.width() == 220, "挪开那一下就缩了，从栏滑到菜单的路上会被抽走"
    # sendEvent 走的是 leaveEvent，不经过 Qt 的 enter/leave 派发，WA_UnderMouse 不会被清（离屏光标
    # 正压在栏上、show 那一下设上的）；真实的进 / 出路径由 test_a_real_cursor_move_drives_both_timers 盯
    bar.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    bar._maybe_collapse()                                                   # noqa: SLF001
    assert _wait_until(lambda: bar.width() == 72 and bar.buttons["home"].text() == "")
    assert ps.is_rail(bar) and bar._wordmark.isHidden()                       # noqa: SLF001


def test_a_real_cursor_move_drives_both_timers(win) -> None:
    """真挪一次离屏光标：进栏起展开计时器并展开，出栏起收起计时器并收回。

    这条对**别的用例留下的窗**敏感（文件头）：离屏光标的鼠标事件发给光标底下最上面那扇 exposed
    的顶层窗，前面哪条用例的窗（或眼睛那几扇桌面顶层窗）还露着、正压在 (30, 300) / (700, 400)
    上，事件就被它收走，这里的栏一个 Enter 都等不到——全套一起跑时曾因此稳定地红。所以先把
    别的顶层窗全藏起来；断言仍按几何算（光标落在栏的 72px 里 / 落到内容列上），不改口径。
    """
    sidebar = win._sidebar                                                  # noqa: SLF001
    _hide_other_windows(win)
    QTest.qWaitForWindowExposed(win)
    sidebar.set_collapsed(True)
    # 离屏光标：setPos 会给光标下面那扇窗发鼠标事件（进 / 出随之派发）。窗口是在光标底下 show 出来的，
    # Qt 只给栏设了 WA_UnderMouse、没记下「上一个收鼠标的控件」，第一下挪开不会派 Leave（真机上
    # 平台先发一个 Enter，没有这个坑）——所以先真挪进栏一次，再挪开，每一步都等一下、不拿单次 processEvents 赌
    QCursor.setPos(win.mapToGlobal(QPoint(30, 300)))
    assert _wait_until(lambda: sidebar._expand_timer.isActive() or not ps.is_rail(sidebar)),         "离屏光标挪进来，栏没收到 Enter / 没起展开计时器"                        # noqa: SLF001
    assert _wait_until(lambda: sidebar.width() == 220 and not ps.is_rail(sidebar),
                       ms=TIMING_DEFAULT["expand_delay_ms"] + TIMING_DEFAULT["animation_ms"] + 1500)
    QCursor.setPos(win.mapToGlobal(QPoint(700, 400)))
    assert _wait_until(lambda: not sidebar.underMouse())
    assert sidebar._collapse_timer.isActive() or ps.is_rail(sidebar), "挪开了却没起收起计时器"  # noqa: SLF001
    assert _wait_until(lambda: sidebar.width() == 72 and ps.is_rail(sidebar),
                       ms=TIMING_DEFAULT["collapse_delay_ms"] + TIMING_DEFAULT["animation_ms"] + 1500)


def test_an_open_menu_keeps_the_sidebar_from_collapsing(bar) -> None:
    bar.set_collapsed(False)
    menu = bar._build_nav_menu("orders")                                    # noqa: SLF001
    seen = {}

    def probe() -> None:
        seen["popup"] = QApplication.activePopupWidget() is menu
        bar._maybe_collapse()                                               # noqa: SLF001
        seen["width"] = bar.width()
        seen["rail"] = ps.is_rail(bar)
        seen["rearmed"] = bar._collapse_timer.isActive()                    # noqa: SLF001
        menu.close()

    QTimer.singleShot(0, probe)
    menu.exec(bar.mapToGlobal(QPoint(10, 10)))
    assert seen["popup"], "菜单没真的开成弹出层，这条用例没测到东西"
    assert seen["width"] == 220 and not seen["rail"], "菜单开着，栏被抽走了"
    assert seen["rearmed"], "菜单开着时要再等一轮，不是就此不管了"


def test_the_words_fade_in_at_the_end_of_expanding_and_fade_out_as_collapsing_starts(bar) -> None:
    """2026-10-12 第 3 条（用户「字跳出来」）：字不再在宽度到位那一刻瞬间出现，而是按宽度淡入——
    `reveal = clamp((p − REVEAL_FROM) / (1 − REVEAL_FROM))`，宽在 72～187 之间（p < 0.78）reveal 恒 0，到 220 才 1；
    收起时反过来：一开始逻辑上就是图标轨（`text()==""`）、宽还没缩，reveal 随宽度落到 0，到 72 才把词标藏起来。"""
    from ui.widgets.sidebar import REVEAL_FROM

    assert REVEAL_FROM == 0.78
    bar.set_timing(0, 0, 600)
    bar.set_expanded(True)
    assert _wait_until(lambda: 72 < bar.width() < 220, ms=400), "动画没动起来"
    assert not ps.is_rail(bar), "逻辑状态在动画一开始就该是「展开」"
    assert not bar._wordmark.isHidden(), "展开一开始词标就露面（透明度从 0 淡入），不是到位才 show"  # noqa: SLF001
    seen_zero = False
    while bar.width() <= 187 and bar._anim.state() == bar._anim.State.Running:    # noqa: SLF001
        assert ps.reveal(bar) == 0.0, (bar.width(), ps.reveal(bar))
        seen_zero = True
        _app.processEvents()
        time.sleep(0.005)
    assert seen_zero, "动画太快，没在 187 以内量到一帧"
    assert _wait_until(lambda: bar.width() == 220 and bar.buttons["home"].text() == "首页")
    assert ps.reveal(bar) == 1.0
    bar.set_expanded(False)
    assert ps.is_rail(bar) and bar.buttons["home"].text() == "", "收起一开始逻辑上就是图标轨"
    assert bar.width() > 72, "收起先淡字，宽度慢慢缩"
    assert _wait_until(lambda: bar.width() <= 187, ms=800)
    assert ps.reveal(bar) == 0.0, "宽缩到 187 以内字就该全透明了"
    assert not bar._wordmark.isHidden(), "词标要到 72 才藏"                      # noqa: SLF001
    assert _wait_until(lambda: bar.width() == 72)
    assert bar._wordmark.isHidden() and ps.reveal(bar) == 0.0                      # noqa: SLF001


@every_row("scale", [1.0, 1.15, 1.3])
def test_icons_do_not_move_between_rail_and_expanded(scale) -> None:
    """2026-10-12 第 3 条（用户「图标上下错位」）：每个导航键的图标、搜索框的放大镜、头像、logo 的左上角 x、
    每一项的 y，图标轨与展开态**逐像素相同**，动画停在半路（约 150 宽）时也一样——原先头行 28 → 32（+4）、
    两个分组标题图标轨时被布局跳过（+24 / +44）、居中的图标随宽度从 29 滑到 101 再跳回 26。"""
    theme.set_font_scale(scale)
    try:
        bar = Sidebar(pages=_ALL)
        bar.resize(bar.width(), 800)
        bar.move(400, 300)
        bar.show()
        _app.processEvents()
        bar.set_collapsed(True)

        def snapshot() -> dict:
            bar.layout().activate()
            _app.processEvents()
            out = {}
            for k, b in bar.buttons.items():
                out[k] = (b.geometry().y(), b.mapTo(bar, b.icon_rect().topLeft()).toTuple())
            s = bar._search                                                         # noqa: SLF001
            out["search"] = (s.geometry().y(), s.mapTo(bar, s.icon_rect().topLeft()).toTuple())
            a = bar._account                                                        # noqa: SLF001
            out["account"] = (a.geometry().y(), a.mapTo(bar, a.avatar_rect().topLeft()).toTuple())
            out["logo_x"] = bar._logo.geometry().x()                                # noqa: SLF001
            out["captions"] = [c.geometry().y() for c in bar._section_labels]       # noqa: SLF001
            return out

        rail = snapshot()
        assert rail["logo_x"] == T.px(12), "logo 左上角钉在 x=12"
        assert all(not c.isHidden() for c in bar._section_labels), "分组标题图标轨上也不藏（藏了下面的项就上移）"  # noqa: SLF001
        bar.set_collapsed(False)
        assert bar.width() == T.px(SIDEBAR_WIDTH)
        expanded = snapshot()
        assert expanded == rail, f"两态几何不同：\n图标轨 {rail}\n展开 {expanded}"
        # 动画停在半路：图标照样一个像素不挪
        bar.set_collapsed(True)
        bar.set_timing(0, 0, 900)
        bar.set_expanded(True)
        assert _wait_until(lambda: bar.width() >= 130, ms=700), "动画没走到半路"
        bar._anim.pause()                                                           # noqa: SLF001
        mid = snapshot()
        assert 72 < bar.width() < T.px(SIDEBAR_WIDTH), bar.width()
        assert mid == rail, f"动画途中几何挪了：{mid}"
        bar._anim.stop()                                                            # noqa: SLF001
        bar.set_collapsed(True)
        bar.close()
    finally:
        theme.set_font_scale(1.0)


def test_reversing_mid_animation_continues_from_the_current_width(bar) -> None:
    bar.set_timing(0, 0, 600)
    bar.set_expanded(True)
    assert _wait_until(lambda: 72 < bar.width() < 220, ms=400)
    mid = bar.width()
    bar.set_expanded(False)
    _app.processEvents()
    assert bar.width() <= mid, "折返时从头（220）开始缩，画面会跳一下"
    assert _wait_until(lambda: bar.width() == 72)


# ---------------------------------------------------------------- 配置


def test_the_timing_keys_equal_the_template() -> None:
    from activity.main_window import SIDEBAR_DEFAULT, SIDEBAR_INT_LIMITS
    from tests.probes_shell import load_ui_template

    assert load_ui_template().get("sidebar") == SIDEBAR_DEFAULT == TIMING_DEFAULT
    assert set(SIDEBAR_DEFAULT) == {"expand_delay_ms", "collapse_delay_ms", "animation_ms"}
    assert set(SIDEBAR_INT_LIMITS) == set(SIDEBAR_DEFAULT)
    assert all(lo <= SIDEBAR_DEFAULT[k] <= hi for k, (lo, hi) in SIDEBAR_INT_LIMITS.items())
    assert ps.timing(Sidebar(pages=_ALL)) == SIDEBAR_DEFAULT, "侧栏自带的缺省与模板不是一份"


def test_timing_is_clamped_and_garbage_falls_back(win, monkeypatch) -> None:
    import bll.config as cfg

    sidebar = win._sidebar                                                  # noqa: SLF001
    monkeypatch.setattr(cfg, "load_ui_config",
                        lambda: {"sidebar": {"expand_delay_ms": 99999, "collapse_delay_ms": -5,
                                             "animation_ms": "不是数"}})
    win._load_sidebar_timing()                                              # noqa: SLF001
    assert ps.timing(sidebar) == {"expand_delay_ms": 2000, "collapse_delay_ms": 0,
                                "animation_ms": TIMING_DEFAULT["animation_ms"]}
    # 老文件：只有 collapsed / autofold_below 两格 → 三个时长全按缺省，且不抛、不把 collapsed 当状态读
    sidebar.set_collapsed(False)
    monkeypatch.setattr(cfg, "load_ui_config",
                        lambda: {"sidebar": {"collapsed": True, "autofold_below": 1180}})
    win._load_sidebar_timing()                                              # noqa: SLF001
    assert ps.timing(sidebar) == TIMING_DEFAULT
    assert not ps.is_rail(sidebar) and sidebar.width() == 220, "老文件里的 collapsed 被当成状态读了"
    sidebar.set_collapsed(True)
    monkeypatch.setattr(cfg, "load_ui_config", lambda: {"sidebar": "写坏了"})
    win._load_sidebar_timing()                                              # noqa: SLF001
    assert ps.timing(sidebar) == TIMING_DEFAULT


def test_resize_and_hover_do_not_reread_the_ui_config(win, monkeypatch) -> None:
    import bll.config as cfg

    reads = []
    real = cfg.load_ui_config
    monkeypatch.setattr(cfg, "load_ui_config", lambda: reads.append(1) or real())
    sidebar = win._sidebar                                                  # noqa: SLF001
    for width in (1300, 1250, 1500):
        win.resize(width, 900)
        _app.processEvents()
    _enter(sidebar)
    _leave(sidebar)
    sidebar.set_collapsed(False)
    sidebar.set_collapsed(True)
    assert reads == [], "resize / 悬停 / 收放读了 ui.yaml"
    win.refresh_theme()
    assert len(reads) >= 1, "重载界面配置时该重读一次时长"


def test_expanding_never_writes_the_ui_config(win, monkeypatch) -> None:
    import bll.config as cfg

    def boom(**_kw):
        raise AssertionError("侧栏收放写了 ui.yaml——展开与否不再是要存的状态")

    monkeypatch.setattr(cfg, "update_ui_config", boom)
    sidebar = win._sidebar                                                  # noqa: SLF001
    sidebar.set_collapsed(False)
    sidebar.set_collapsed(True)
    _enter(sidebar)
    sidebar._on_expand_timer()                                              # noqa: SLF001
    assert _wait_until(lambda: sidebar.width() == 220)
    _leave(sidebar)


# ---------------------------------------------------------------- 换主题 / 换字号 / resize


def test_refresh_theme_rearms_the_hover_timer_it_stopped(bar) -> None:
    """换主题 / 换字号把两个悬停计时器停了之后，要按鼠标此刻在不在栏上把该等的那一个重新起起来。

    人从侧栏滑到设置页点一下「深色」，往往还在离栏之后那 350ms 里：`refresh_theme` 走
    `set_expanded(animate=False)` 把收起计时器停掉，不重起的话栏就一直展开着盖在内容上，
    直到下一次鼠标进出。反过来图标轨上鼠标压着、展开计时器在等，也不该被停掉就不管。
    状态与鼠标对得上（展开着且鼠标在栏上 / 图标轨且鼠标不在）就一个都不起。
    时长全设 0 是为了让重起的计时器真的走到头：收回去 / 展开来，不只看 isActive。
    """
    bar.set_timing(0, 0, 0)
    # 展开着、鼠标已经挪开、收起计时器在等
    bar.set_collapsed(False)
    bar.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    _leave(bar)
    assert bar._collapse_timer.isActive()                                   # noqa: SLF001
    bar.refresh_theme()
    assert not ps.is_rail(bar) and bar.width() == 220, "refresh_theme 本身不改展开与否"
    assert bar._collapse_timer.isActive(), "换主题把收起计时器停了又不重起，栏会一直展开着盖在内容上"  # noqa: SLF001
    assert not bar._expand_timer.isActive()                                 # noqa: SLF001
    assert _wait_until(lambda: ps.is_rail(bar) and bar.width() == 72), "重起的收起计时器没走到头"
    # 图标轨、鼠标在栏上、展开计时器在等
    bar.set_collapsed(True)
    bar.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    _enter(bar)
    assert bar._expand_timer.isActive()                                     # noqa: SLF001
    bar.refresh_theme()
    assert ps.is_rail(bar) and bar.width() == 72
    assert bar._expand_timer.isActive(), "换主题把展开计时器停了又不重起，鼠标压着栏也不展开"  # noqa: SLF001
    assert not bar._collapse_timer.isActive()                               # noqa: SLF001
    assert _wait_until(lambda: not ps.is_rail(bar) and bar.width() == 220), "重起的展开计时器没走到头"
    # 对得上的两种：一个计时器都不起
    bar.set_collapsed(False)                                                 # 展开着、鼠标在栏上
    bar.refresh_theme()
    assert not bar._collapse_timer.isActive() and not bar._expand_timer.isActive()   # noqa: SLF001
    bar.set_collapsed(True)                                                  # 图标轨、鼠标不在
    bar.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    bar.refresh_theme()
    assert not bar._collapse_timer.isActive() and not bar._expand_timer.isActive()   # noqa: SLF001


def test_refresh_theme_keeps_the_seat_and_the_overlay_consistent(win) -> None:
    sidebar, seat = win._sidebar, win._sidebar_seat                         # noqa: SLF001
    # 这条只看几何。离屏光标压在图标轨上（WA_UnderMouse 是 show 那一下设上的），refresh_theme 会按
    # 「图标轨且鼠标在栏上」重起展开计时器（上一条锁的就是它），重抛光整棵树要几百毫秒，下一次
    # processEvents 就可能把栏展开、把 72 的断言弄红——先把「鼠标在栏上」清掉，别让两条用例互相踩
    sidebar.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    theme.set_font_scale(1.0)
    try:
        for scale in (1.3, 1.15, 1.0):
            theme.set_font_scale(scale)
            sidebar.set_collapsed(True)
            win.refresh_theme()
            _app.processEvents()
            assert seat.width() == T.sider_width == sidebar.width(), scale
            assert sidebar.geometry().height() == win.centralWidget().height(), scale
            assert sidebar.geometry().topLeft() == QPoint(0, 0)
            work_x = win._work_cell.mapTo(win.centralWidget(), QPoint(0, 0)).x()   # noqa: SLF001
            assert work_x >= seat.width(), (scale, work_x, seat.width())
            sidebar.set_collapsed(False)
            _app.processEvents()
            assert sidebar.width() == T.px(SIDEBAR_WIDTH) and sidebar.geometry().width() == sidebar.width(), scale
    finally:
        theme.set_font_scale(1.0)
        win.refresh_theme()


def test_resizing_the_window_restretches_the_overlay(win) -> None:
    sidebar = win._sidebar                                                  # noqa: SLF001
    for size in ((1300, 700), (1500, 950)):
        win.resize(*size)
        _app.processEvents()
        assert sidebar.geometry().height() == win.centralWidget().height(), size
        assert sidebar.geometry().topLeft() == QPoint(0, 0)
        assert sidebar.width() in (72, 220), sidebar.width()
