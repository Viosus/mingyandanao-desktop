"""侧栏收起/展开（第 3 条）、各栏底色（第 5 条）、滑条加粗（第 10 条）。

第 3 条原话：「每一个侧边栏都需要有收起和展开按钮，包括 ai 会话界面也要有」。
实测当时：`toggle_chat()` 写好了但**生产调用为 0**；会话列表的按钮只在窄栏时
才露出来；右侧功能栏要拖到 900px 才出现；设置页与定价页的左侧导航是裸的
`QVBoxLayout`，连个能挂按钮的容器都没有。

一条贯穿的口径：**用户手动收放过之后，resize 不许再覆盖他的选择**——
原先每次 resize 都按宽度重设一遍可见性，点开的东西下一次拖窗口就被弹回去。

2026-09-24 照抄得到大脑改版之后（CLAUDE.md「外壳换成得到大脑那样」那一条）：顶部阶段条退休，
「收起 / 展开对话」那颗键搬到内容区顶上那条细栏（`ContentHeader._chat_btn`），明言AI 从左栏挪到
**右半边**，AI 栏自己的面板头上另有一颗「收起」与一颗「对话历史」；启动时 AI 栏收着。
这里锁的还是第 3 条那句话——每一栏都有真点得动的收放键——只是键换了地方。
**例外是设置页 / 定价页的二级导航**：那颗「收起」键 2026-09-25 用户拍板删掉
（「设置里面的收起展开功能完全没用，删掉」），下面那条用例锁的是「没有它」。
对话页里面那几条（左边缘悬浮的会话列表、右侧功能栏）要先把对话摆出来再验：
藏着的控件 `isVisible()` 恒假，不摆出来就是在测一个看不见的东西。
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
    yield w
    w.close()


#: 五五分的容差：两格中间那条 8px 的缝（`main_window._PANEL_GAP`）怎么摊是 Qt 的事，
#: 摊不匀最多差这一条缝；老界面（400 对 1000 上下）差的是几百像素，一眼分得出来
_HALF_SLACK = 8


def _chat_on_screen(win):
    """把明言AI 摆出来（占满工作区，侧栏点「明言AI」那样），返回对话页。

    2026-09-24 起启动时 AI 栏收着、对话页整个藏着；会话列表、功能栏都长在对话页里，
    不先摆出来，`isVisible()` 恒假，测的就不是人看得见的那个东西。
    """
    win.show_chat_page(focus=False)
    _app.processEvents()
    return win._chat                           # noqa: SLF001


# ---------------------------------------------------------------- 主对话栏（右半边的明言AI）

def test_the_ai_panel_has_buttons_to_open_and_collapse_it(win) -> None:
    """内容区顶上的开关打开 AI 栏、AI 栏面板头上的「收起」收掉它——`toggle_chat()` 仍有真按钮调用。

    点的是**真按钮**（`click()`），不是直接 emit 信号：信号那一截由
    tests/test_shell_layout_offscreen.py 的 test_the_content_header_toggle_follows_the_state 管。
    原先那颗键在阶段条上、写着「收起对话 / 展开对话」；现在是一颗只有图标的开关，
    按下态 = 开着，悬停说明白是开还是收。
    """
    head = win._content_header                 # noqa: SLF001
    btn = head._chat_btn                       # noqa: SLF001
    assert not win.is_chat_open()
    assert not btn.isChecked()
    assert "打开" in btn.toolTip()

    btn.click()
    _app.processEvents()
    assert win.chat_mode() == "panel", "点了开关，右边的 AI 栏没开"
    assert btn.isChecked()
    assert btn.toolTip().startswith("收起"), btn.toolTip()

    collapse = win._chat._header._collapse_btn  # noqa: SLF001
    assert collapse.isVisibleTo(win._chat), "右半边的 AI 栏上没有收起键"  # noqa: SLF001
    collapse.click()
    _app.processEvents()
    assert not win.is_chat_open(), "点了面板头的收起，AI 栏还开着"
    assert win.is_workspace_open(), "收起 AI 栏把工作区也收没了"
    assert not btn.isChecked(), "AI 栏收了，开关还按着"


def test_collapsed_chat_reopens_fifty_fifty(win) -> None:
    """收起再展开 = 与工作区五五分（v0.4.1 拍板），**不还原收起前的旧宽度**
    ——还原旧宽度正是用户抱怨的「再次展开就又是老界面」。

    2026-09-24 起对话在右边；这里走两颗真按钮（面板头的收起、内容区顶上的开关），
    tests/test_v041_layout.py 那条走 `toggle_chat()`。
    """
    win._go("check")                           # noqa: SLF001
    win.open_ai_panel(focus=False)
    win._split.setSizes([1000, 400])           # noqa: SLF001 - 人把 AI 栏拖窄了
    _app.processEvents()
    win._chat._header._collapse_btn.click()    # noqa: SLF001
    _app.processEvents()
    assert not win.is_chat_open()
    win._content_header._chat_btn.click()      # noqa: SLF001
    _app.processEvents()
    work, chat = win.work_width(), win.chat_width()
    assert chat > 0 and abs(chat - work) <= _HALF_SLACK, f"没有五五分:{[work, chat]}"


def test_the_button_follows_when_something_else_opens_the_chat(win) -> None:
    """AI 栏不止开关一个入口：「问 AI」、AI 自己开页面时把对话留在右边……
    开关的按下态得跟上真实状态，不能 AI 栏明明开着、键还显示「打开」。

    原先锁的是「AI 跳到对话页，阶段条上的文案得从展开对话变成收起对话」；
    跳到明言AI 页那一截（侧栏亮「明言AI」）由 tests/test_shell_layout_offscreen.py 管。
    """
    btn = win._content_header._chat_btn        # noqa: SLF001
    win._ask_ai("我现在该做什么？")              # noqa: SLF001 - 阶段底栏 / 表格右键的「问 AI」
    _app.processEvents()
    assert win.chat_mode() == "panel"
    assert btn.isChecked(), "「问 AI」打开了 AI 栏，开关却还显示没开"

    win.hide_ai_panel()
    assert not btn.isChecked()

    win._go("chat")                            # noqa: SLF001 - 人在明言AI 页上
    said = win._chat.navigate_handler("check", None)   # noqa: SLF001 - AI 说「打开核对页」
    _app.processEvents()
    assert said and win.chat_mode() == "panel"
    assert btn.isChecked(), "AI 开了页面、对话留在右边，开关却还显示没开"


# ---------------------------------------------------------------- 会话列表

def test_session_list_toggle_is_reachable_from_the_left_edge(win) -> None:
    """会话列表的收放按钮仍然随时够得着，只是 2026-09-15 起挪到了最左边缘悬浮。

    锁的还是 v0.4.1 用户反馈第 3 条那条口径——**每个侧边栏都要有收放按钮**。
    变的只是「按钮摆在哪儿」：原先常驻在输入框那一排（用户 2026-09-15 要求删掉），
    现在贴着页面左边缘，鼠标靠过去才浮出来。所以这里测的是
    「碰一下触发带，按钮就出得来、点得动」，不是「按钮一直摆在那儿」。
    """
    chat = _chat_on_screen(win)
    assert chat._sessions_btn.isHidden(), "还没碰就浮出来了，那不叫隐藏侧栏"  # noqa: SLF001

    chat._on_edge_hover(True)                  # noqa: SLF001 - 等同鼠标压上触发带
    _app.processEvents()
    assert chat._sessions_btn.isVisibleTo(chat)   # noqa: SLF001
    assert chat._sessions_btn.text() == "对话历史"     # noqa: SLF001 - 纯文字，不用箭头（铁律 5）

    chat._sessions_btn.click()                 # noqa: SLF001
    _app.processEvents()
    assert chat._sidebar.isVisible(), "点了浮出来的按钮，会话栏没开"      # noqa: SLF001


def test_the_sidebar_folds_back_when_the_mouse_leaves(win) -> None:
    """用户 2026-09-15 拍板「鼠标移开就自动收回去」——按钮与侧栏都要收。

    收是**延迟**的（_EDGE_HIDE_MS）：从触发带挪到按钮上的那一瞬两个控件都不在
    鼠标底下，立刻收的话按钮会在手指够到之前消失。这里直接调收尾那一步，
    不睡 400ms 等定时器。
    """
    chat = _chat_on_screen(win)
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

    chat = _chat_on_screen(win)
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
    chat = _chat_on_screen(win)
    chat._on_edge_hover(True)                  # noqa: SLF001
    chat._on_edge_hover(False)                 # noqa: SLF001 - 离开触发带
    assert chat._edge_timer.isActive()         # noqa: SLF001
    chat._on_edge_hover(True)                  # noqa: SLF001 - 进到按钮上
    assert not chat._edge_timer.isActive(), "表没掐掉，按钮会在手够到之前消失"  # noqa: SLF001


def test_manual_toggle_survives_a_resize(win) -> None:
    """手动展开会话列表后，拖窗口不许把它弹回去。"""
    chat = _chat_on_screen(win)
    chat._toggle_sidebar()                     # noqa: SLF001
    _app.processEvents()
    want = chat._sidebar.isVisible()           # noqa: SLF001
    assert want, "点了还没展开，后面测的「不被弹回去」就是空话"

    for w in (1200, 1600, 1000):
        win.resize(w, 900)
        _app.processEvents()
        assert chat._sidebar.isVisible() == want, f"窗口宽 {w} 时被自动改回去了"  # noqa: SLF001


def test_the_history_button_reaches_the_session_list_in_the_side_panel(win) -> None:
    """右半边的 AI 栏里会话列表先收着（面板窄，得到2 也是点了「对话历史」才出来），
    面板头的「对话历史」叫得出来、再点收回去——2026-09-24 起这是会话列表的第二个收放键。
    """
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat = win._chat                           # noqa: SLF001
    history = chat._header._history_btn        # noqa: SLF001
    assert chat._sidebar.isHidden(), "半屏的 AI 栏里会话列表自己开了"     # noqa: SLF001
    assert history.isVisibleTo(chat), "AI 栏面板头上没有「对话历史」"

    history.click()
    _app.processEvents()
    assert chat._sidebar.isVisible(), "点了「对话历史」，会话列表没出来"  # noqa: SLF001
    history.click()
    _app.processEvents()
    assert chat._sidebar.isHidden()            # noqa: SLF001


# ---------------------------------------------------------------- 右侧功能栏

def test_side_panel_can_be_summoned_by_hand(win) -> None:
    """右栏要能手动叫出来——门槛 900px 太高，实际几乎见不到它。

    原先在 400px 的常驻对话栏里验；2026-09-24 起对话在右半边（与工作区五五分），
    就在这半屏里验：不自动露出来、点得出来、拖窗口不弹回去、再点收得回去。
    """
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat = win._chat                           # noqa: SLF001
    panel = chat._side_panel                   # noqa: SLF001
    chat._sync_compact(chat.width())           # noqa: SLF001 - 按新宽度重算
    assert panel.isHidden(), "半屏的 AI 栏里不该自动露出右栏"

    chat._toggle_side_panel()                  # noqa: SLF001
    _app.processEvents()
    assert panel.isVisible()

    win.resize(1200, 900)                      # 拖窗口不许把它弹回去
    _app.processEvents()
    assert panel.isVisible()

    chat._toggle_side_panel()                  # noqa: SLF001
    assert panel.isHidden()


def test_side_panel_threshold_was_lowered() -> None:
    from ui.widgets.chat_side_panel import MIN_CHAT_WIDTH

    assert MIN_CHAT_WIDTH <= 700, "自动露出右栏的门槛还是太高"


# ---------------------------------------------------------------- 二级导航

def test_settings_and_pricing_navs_have_no_collapse_button(win) -> None:
    """2026-09-25 用户推翻第 3 条在这两页上的做法：「设置里面的收起展开功能完全没用，删掉」。

    这一列只摆分组按钮：没有「收起 / 展开」那颗键，也没有 toggle / is_open 那套接口
    （留着接口而没有键，等于一个谁也点不到的功能）。
    """
    from PySide6.QtWidgets import QPushButton

    for key in ("settings", "pricing"):
        page = win._pages[key]                 # noqa: SLF001
        rail = page._nav                       # noqa: SLF001
        texts = [b.text() for b in rail.findChildren(QPushButton)]
        assert "收起" not in texts and "展开" not in texts, f"{key} 页的导航还挂着收起键"
        assert sorted(texts) == sorted(b.text() for b in rail.buttons.values()), \
            f"{key} 页的导航上有分组以外的按钮：{texts}"
        assert not hasattr(rail, "toggle") and not hasattr(rail, "is_open")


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
