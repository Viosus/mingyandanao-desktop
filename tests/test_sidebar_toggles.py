"""侧栏收起/展开（第 3 条）、各栏底色（第 5 条）、滑条加粗（第 10 条）。

第 3 条原话：「每一个侧边栏都需要有收起和展开按钮，包括 ai 会话界面也要有」。
实测当时：`toggle_chat()` 写好了但**生产调用为 0**；会话列表的按钮只在窄栏时
才露出来；右侧功能栏要拖到 900px 才出现；设置页与定价页的左侧导航是裸的
`QVBoxLayout`，连个能挂按钮的容器都没有。

一条贯穿的口径：**用户手动收放过之后，resize 不许再覆盖他的选择**——
原先每次 resize 都按宽度重设一遍可见性，点开的东西下一次拖窗口就被弹回去。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _qss_block(qss: str, selector: str) -> str:
    """取一条 QSS 规则的内容。

    不能用 `[^}]*`——token 占位符 `@{bg.rail}` 里的 `}` 会把匹配提前截断
    （2026-08-29 踩到）。所以按嵌套深度扫。
    """
    start = qss.index(selector + " {") + len(selector) + 2
    depth = 1
    i = start
    while i < len(qss) and depth:
        if qss[i] == "{":
            depth += 1
        elif qss[i] == "}":
            depth -= 1
        i += 1
    return qss[start:i - 1]


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


# ---------------------------------------------------------------- 主对话栏

def test_stage_bar_can_collapse_the_chat(win) -> None:
    """阶段条上的按钮真的收得起对话栏——`toggle_chat()` 终于有调用方了。"""
    bar = win._stage_bar                       # noqa: SLF001
    assert win.is_chat_open()
    assert bar._chat_btn.text() == "收起对话"   # noqa: SLF001

    bar.chat_toggled.emit()
    _app.processEvents()
    assert not win.is_chat_open(), "点了收起，对话栏还开着"
    assert bar._chat_btn.text() == "展开对话"   # noqa: SLF001

    bar.chat_toggled.emit()
    _app.processEvents()
    assert win.is_chat_open()
    assert bar._chat_btn.text() == "收起对话"   # noqa: SLF001


def test_collapsed_chat_reopens_fifty_fifty(win) -> None:
    """收起再展开 = 与工作区五五分（v0.4.1 拍板），**不还原收起前的旧宽度**
    ——还原旧宽度正是用户抱怨的「再次展开就又是老界面」。
    """
    win._go("check")                           # noqa: SLF001
    win._split.setSizes([520, 0, 900])         # noqa: SLF001
    _app.processEvents()
    win.toggle_chat()
    win.toggle_chat()
    _app.processEvents()
    chat, _mid, work = win._split.sizes()      # noqa: SLF001
    assert abs(chat - work) <= 2, f"没有五五分:{[chat, work]}"


def test_ai_jump_to_chat_updates_the_button(win) -> None:
    """AI 跳到对话页会展开对话栏，按钮文案得跟上，不能还写着「展开对话」。"""
    win.toggle_chat()                          # 先收起
    assert not win.is_chat_open()
    win._go("chat")                            # noqa: SLF001
    _app.processEvents()
    assert win.is_chat_open()
    assert win._stage_bar._chat_btn.text() == "收起对话"   # noqa: SLF001


# ---------------------------------------------------------------- 会话列表

def test_session_list_toggle_is_reachable_from_the_left_edge(win) -> None:
    """会话列表的收放按钮仍然随时够得着，只是 2026-09-15 起挪到了最左边缘悬浮。

    锁的还是 v0.4.1 用户反馈第 3 条那条口径——**每个侧边栏都要有收放按钮**。
    变的只是「按钮摆在哪儿」：原先常驻在输入框那一排（用户 2026-09-15 要求删掉），
    现在贴着页面左边缘，鼠标靠过去才浮出来。所以这里测的是
    「碰一下触发带，按钮就出得来、点得动」，不是「按钮一直摆在那儿」。
    """
    chat = win._chat                           # noqa: SLF001
    assert chat._sessions_btn.isHidden(), "还没碰就浮出来了，那不叫隐藏侧栏"  # noqa: SLF001

    chat._on_edge_hover(True)                  # noqa: SLF001 - 等同鼠标压上触发带
    _app.processEvents()
    assert chat._sessions_btn.isVisibleTo(chat)   # noqa: SLF001
    assert chat._sessions_btn.text() == "会话"     # noqa: SLF001 - 纯文字，不用箭头（铁律 5）

    chat._sessions_btn.click()                 # noqa: SLF001
    _app.processEvents()
    assert chat._sidebar.isVisible(), "点了浮出来的按钮，会话栏没开"      # noqa: SLF001


def test_the_sidebar_folds_back_when_the_mouse_leaves(win) -> None:
    """用户 2026-09-15 拍板「鼠标移开就自动收回去」——按钮与侧栏都要收。

    收是**延迟**的（_EDGE_HIDE_MS）：从触发带挪到按钮上的那一瞬两个控件都不在
    鼠标底下，立刻收的话按钮会在手指够到之前消失。这里直接调收尾那一步，
    不睡 400ms 等定时器。
    """
    chat = win._chat                           # noqa: SLF001
    chat._on_edge_hover(True)                  # noqa: SLF001
    chat._toggle_sidebar()                     # noqa: SLF001 - 人点开了
    _app.processEvents()
    assert chat._sidebar.isVisible()           # noqa: SLF001

    chat._on_edge_hover(False)                 # noqa: SLF001 - 鼠标移开，起表
    assert chat._edge_timer.isActive(), "移开了却没安排收起"              # noqa: SLF001
    chat._collapse_after_hover()               # noqa: SLF001 - 定时器到点
    _app.processEvents()
    assert chat._sidebar.isHidden(), "鼠标移开后会话栏没收回去"           # noqa: SLF001
    assert chat._sessions_btn.isHidden(), "浮动按钮没跟着收"              # noqa: SLF001


def test_a_popup_keeps_the_sidebar_from_folding_underneath_it(win) -> None:
    """右键会话的菜单还开着时不许收侧栏——菜单是独立顶层窗口，鼠标移上去
    等于离开了侧栏。不拦一下，人正要点「重命名」，底下那栏先没了。
    """
    from PySide6.QtWidgets import QMenu

    chat = win._chat                           # noqa: SLF001
    chat._on_edge_hover(True)                  # noqa: SLF001
    chat._toggle_sidebar()                     # noqa: SLF001
    _app.processEvents()

    menu = QMenu(chat)
    menu.addAction("重命名…")
    menu.popup(chat.mapToGlobal(chat.rect().center()))
    _app.processEvents()
    try:
        chat._collapse_after_hover()           # noqa: SLF001 - 定时器到点了
        assert chat._sidebar.isVisible(), "菜单还开着，侧栏就被收走了"      # noqa: SLF001
        assert chat._edge_timer.isActive(), "没安排等菜单关了再收"          # noqa: SLF001
    finally:
        menu.close()
        menu.deleteLater()
        _app.processEvents()
    chat._collapse_after_hover()               # noqa: SLF001 - 菜单关了，这下该收了
    assert chat._sidebar.isHidden()            # noqa: SLF001


def test_hovering_again_cancels_a_pending_collapse(win) -> None:
    """鼠标从触发带移到按钮上：中间那一瞬会起表，碰到按钮必须把表掐掉。"""
    chat = win._chat                           # noqa: SLF001
    chat._on_edge_hover(True)                  # noqa: SLF001
    chat._on_edge_hover(False)                 # noqa: SLF001 - 离开触发带
    assert chat._edge_timer.isActive()         # noqa: SLF001
    chat._on_edge_hover(True)                  # noqa: SLF001 - 进到按钮上
    assert not chat._edge_timer.isActive(), "表没掐掉，按钮会在手够到之前消失"  # noqa: SLF001


def test_manual_toggle_survives_a_resize(win) -> None:
    """手动展开会话列表后，拖窗口不许把它弹回去。"""
    chat = win._chat                           # noqa: SLF001
    chat._toggle_sidebar()                     # noqa: SLF001
    _app.processEvents()
    want = chat._sidebar.isVisible()           # noqa: SLF001

    for w in (1200, 1600, 1000):
        win.resize(w, 900)
        _app.processEvents()
        assert chat._sidebar.isVisible() == want, f"窗口宽 {w} 时被自动改回去了"  # noqa: SLF001


# ---------------------------------------------------------------- 右侧功能栏

def test_side_panel_can_be_summoned_by_hand(win) -> None:
    """右栏要能手动叫出来——门槛 900px 太高，实际几乎见不到它。

    v0.4 起启动是对话独占（对话满宽会自动露出右栏，属正常），先把工作区
    展开回到 400px 常驻态再验这条。
    """
    win.show_workspace()
    _app.processEvents()
    chat = win._chat                           # noqa: SLF001
    panel = chat._side_panel                   # noqa: SLF001
    chat._sync_compact(chat.width())           # noqa: SLF001 - 按新宽度重算
    assert panel.isHidden(), "400px 的对话栏里不该自动露出右栏"

    chat._toggle_side_panel()                  # noqa: SLF001
    _app.processEvents()
    assert panel.isVisible()

    win.resize(1000, 900)                      # 拖窗口不许把它弹回去
    _app.processEvents()
    assert panel.isVisible()

    chat._toggle_side_panel()                  # noqa: SLF001
    assert panel.isHidden()


def test_side_panel_threshold_was_lowered() -> None:
    from ui.widgets.chat_side_panel import MIN_CHAT_WIDTH

    assert MIN_CHAT_WIDTH <= 700, "自动露出右栏的门槛还是太高"


# ---------------------------------------------------------------- 二级导航

def test_settings_and_pricing_navs_are_collapsible(win) -> None:
    """设置页与定价页的左侧导航要能收起（原先是裸布局，没地方挂按钮）。"""
    for key in ("settings", "pricing"):
        page = win._pages[key]                 # noqa: SLF001
        rail = page._nav                       # noqa: SLF001
        assert rail.is_open()
        rail.toggle()
        assert not rail.is_open(), f"{key} 页的导航收不起来"
        assert rail._toggle.text() == "展开"    # noqa: SLF001
        rail.toggle()
        assert rail.is_open()


def test_nav_rail_still_switches_sections(win) -> None:
    """换了控件不能把原来的功能弄丢：点导航仍要切分组。"""
    page = win._pages["settings"]              # noqa: SLF001
    page._nav.selected.emit("model")           # noqa: SLF001
    assert page._stack.currentWidget() is page._pages_by_key["model"]  # noqa: SLF001
    assert page._nav_buttons["model"].isChecked()                      # noqa: SLF001


def test_nav_rail_has_its_own_background() -> None:
    """第 5 条：这一列要有自己的底色，不能和内容区一个色。"""
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    assert "#navRail" in qss and "@{bg.rail}" in qss


# ---------------------------------------------------------------- 第 5 条底色

def test_columns_are_told_apart() -> None:
    """第 5 条（「每一栏之间底色不要一样」）的意图：一眼分得出几栏。

    2026-09-24 照抄得到大脑之后换了做法：面板都是白的，**面板之间隔一条外壳色的缝**
    （得到2 里左边内容与右边 AI 栏之间那条 #F5F5F6）。所以不再要求四档底色互不相同，
    改成锁：会话列表与消息流分得开，缝的颜色与两边的面板都不一样。深浅两套都锁。
    """
    from bll.widgets.theme import DARK, LIGHT

    for name, t in (("深色", DARK), ("浅色", LIGHT)):
        assert t["bg.rail"] != t["bg.chat"], f"{name}：会话列表与消息流一个底色"
        for panel in ("bg.work", "bg.chat"):
            assert t["bg.strip"] != t[panel], f"{name}：面板之间那条缝与 {panel} 同色，看不出分栏"


def test_chat_columns_use_the_new_tokens() -> None:
    qss = (ROOT / "ui" / "styles" / "pages" / "chat.qss").read_text(encoding="utf-8")
    assert "@{bg.rail}" in qss, "会话列表还在用页面底色"
    assert "@{bg.chat}" in qss, "消息流还在用页面底色"


def test_splitter_handle_is_visible() -> None:
    """分隔条要看得出来——原先用 border.subtle，和两侧几乎一个色。"""
    qss = (ROOT / "ui" / "styles" / "widgets" / "menus.qss").read_text(encoding="utf-8")
    assert "@{bg.strip}" in _qss_block(qss, "QSplitter::handle")


# ---------------------------------------------------------------- 第 10 条滑条

def test_scrollbars_are_thick_enough() -> None:
    """用户原话：滑条都太细了。6px 在 1440 宽的窗口上要瞄准才抓得住。"""
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    vertical = _qss_block(qss, "QScrollBar:vertical")
    horizontal = _qss_block(qss, "QScrollBar:horizontal")
    w = int(re.search(r"width:\s*(\d+)px", vertical).group(1))
    h = int(re.search(r"height:\s*(\d+)px", horizontal).group(1))
    assert w >= 10 and h >= 10, f"滑条还是太细：竖 {w}px 横 {h}px"


def test_scrollbar_handle_has_hover_and_pressed() -> None:
    """抓得住还要看得出「我抓住了」。"""
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    for state in ("QScrollBar::handle:vertical:hover",
                  "QScrollBar::handle:vertical:pressed",
                  "QScrollBar::handle:horizontal:hover"):
        assert state in qss, f"缺 {state}"


def test_horizontal_handle_has_a_minimum_width() -> None:
    """横向滑块要有最小宽度，否则内容一长它就细成一根线（左右移动更难）。"""
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    assert "min-width" in _qss_block(qss, "QScrollBar::handle:horizontal")


def test_scale_px_guard_still_untouched() -> None:
    """加粗滑条**刻意不动 `_scale_px`**——那会破字号缩放那条守卫测试。"""
    src = (ROOT / "ui" / "styles" / "loader.py").read_text(encoding="utf-8")
    assert "min-height" in src and "max-height" in src
    assert "scroll" not in src.split("_scale_px")[1][:400].lower()
