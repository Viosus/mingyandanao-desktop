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
对话页里面那几条（右边那一列里的对话历史与功能栏）要先把对话摆出来再验：
藏着的控件 `isVisible()` 恒假，不摆出来就是在测一个看不见的东西。
2026-09-26 用户「对话历史的展开放到 ai 会话的右边」：对话历史从左边缘那条悬浮侧栏挪进
消息流右边那一列（与功能栏上下叠），左边缘的触发带、浮出的按钮、鼠标移开自动收整个退役。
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
from tests import probes_shell as ps  # noqa: E402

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
    按下态 = 开着。**悬停与读屏名只是它的名字「明言AI」，开与收都一样**（2026-09-28 铁律 12：
    原先「打开明言AI（在右边半屏）/ 收起明言AI」两句是说明，开没开由按下态说）。
    """
    from bll.version import AI_NAME

    head = win._content_header                 # noqa: SLF001
    btn = head._chat_btn                       # noqa: SLF001
    assert not win.is_chat_open()
    assert not btn.isChecked()
    assert btn.toolTip() == btn.accessibleName() == AI_NAME

    btn.click()
    _app.processEvents()
    assert win.chat_mode() == "panel", "点了开关，右边的 AI 栏没开"
    assert btn.isChecked()
    assert btn.toolTip() == btn.accessibleName() == AI_NAME, btn.toolTip()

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
    work, chat = ps.work_width(win), win.chat_width()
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


# ---------------------------------------------------------------- 对话历史（右边那一列）
#
# 2026-09-26 用户「对话历史的展开放到 ai 会话的右边」：列表开在消息流**右边**那一列的上半，
# 功能栏在同一列的下半；开关只剩面板头的「对话历史」（`toggle_history`）与输入框那排的
# 「功能栏」键。2026-09-15 / 09-23 那套左边缘悬浮触发带 + 浮出的按钮 + 鼠标移开自动收
# 整个退役——原先锁它们的四条用例随之删了，下面三条锁的是新的摆法。

def _root_children(chat) -> tuple:
    """对话页根布局里的两格：(消息流那一大块, 右边那一列)。"""
    root = chat.layout()
    assert root.count() == 2, f"对话页根布局该只有两格，现在 {root.count()} 格"
    return root.itemAt(0).widget(), root.itemAt(1).widget()


def test_history_opens_in_a_column_on_the_right(win) -> None:
    """点面板头的「对话历史」，列表在消息流右边那一列里出来；再点收回去。

    左边缘那两样东西（触发带 sidebarEdge、浮出的按钮 sessionsFloatBtn）不许再有：
    留着一个没人接的热区，等于界面上有一处点了没反应的地方。
    """
    from PySide6.QtWidgets import QWidget

    from bll.widgets.theme import T
    from ui.widgets.chat_side_panel import PANEL_WIDTH

    chat = _chat_on_screen(win)
    main, col = _root_children(chat)
    assert col is chat._right_col                              # noqa: SLF001
    assert col.objectName() == "chatRightColumn"
    assert chat._sidebar.isHidden() and col.isHidden(), "还没点就开着，那不叫默认收起"  # noqa: SLF001
    assert chat.findChild(QWidget, "sidebarEdge") is None, "左边缘那条触发带还在"
    assert chat.findChild(QWidget, "sessionsFloatBtn") is None, "浮出的那颗「对话历史」还在"

    chat.toggle_history()
    _app.processEvents()
    assert chat._sidebar.isVisible(), "点了「对话历史」，列表没出来"          # noqa: SLF001
    assert chat._sidebar.parentWidget() is col, "列表没摆在右边那一列里"      # noqa: SLF001
    assert col.isVisible()
    assert col.x() >= main.x() + main.width(), f"列没在消息流右边：main={main.geometry()} col={col.geometry()}"
    assert col.width() == T.px(PANEL_WIDTH), "列宽没跟功能栏那份 PANEL_WIDTH 走"
    assert chat._sidebar.width() == col.width(), "列表比列窄，叠在一列里会露一截底色"  # noqa: SLF001

    chat.toggle_history()
    _app.processEvents()
    assert chat._sidebar.isHidden() and col.isHidden()          # noqa: SLF001


def test_history_and_the_side_panel_share_the_right_column(win) -> None:
    """一列装两样：历史在上、功能栏在下。都露着就上下叠；只剩一样列还在；两样都藏了整列不占位
    ——不然消息列白白被一根 240px 的空柱子压窄。
    """
    chat = _chat_on_screen(win)
    col, hist, panel = chat._right_col, chat._sidebar, chat._side_panel   # noqa: SLF001
    assert col.isHidden() and hist.isHidden() and panel.isHidden()

    chat.toggle_history()
    chat._toggle_side_panel()                                  # noqa: SLF001
    _app.processEvents()
    assert hist.isVisible() and panel.isVisible() and col.isVisible()
    assert hist.parentWidget() is col and panel.parentWidget() is col
    assert hist.geometry().bottom() < panel.geometry().top(), "两样没有上下叠：历史该在功能栏上面"
    assert hist.width() == panel.width() == col.width()

    chat.toggle_history()                                      # 收掉历史，只剩功能栏
    _app.processEvents()
    assert hist.isHidden() and panel.isVisible() and col.isVisible(), "只剩功能栏，列却没了"

    chat.toggle_history()                                      # 历史回来、功能栏收掉
    chat._toggle_side_panel()                                  # noqa: SLF001
    _app.processEvents()
    assert hist.isVisible() and panel.isHidden() and col.isVisible(), "只剩历史，列却没了"

    chat.toggle_history()                                      # 两样都藏
    _app.processEvents()
    assert hist.isHidden() and panel.isHidden(), "两样都该藏了"
    assert col.isHidden(), "两样都藏了，空柱子还占着位"


def test_panel_and_dock_modes_hide_history_but_the_side_panel_still_toggles(win) -> None:
    """摆到半边栏 / 浮窗里时历史**先收着**（得到2 只在点「对话历史」时才出来），
    功能栏不受牵连：它有自己的键，照样开得出来；历史也照样点得出来——收着不等于永远藏着。
    """
    chat = _chat_on_screen(win)
    chat.toggle_history()
    _app.processEvents()
    assert chat._sidebar.isVisible()                           # noqa: SLF001

    chat.set_host_mode("panel")
    _app.processEvents()
    assert chat._sidebar.isHidden(), "摆到半边栏里，历史还开着"          # noqa: SLF001
    assert chat._right_col.isHidden(), "历史收了、功能栏没开，列却还占着位"  # noqa: SLF001

    chat._toggle_side_panel()                                  # noqa: SLF001
    _app.processEvents()
    assert chat._side_panel.isVisible(), "半边栏里功能栏叫不出来"       # noqa: SLF001
    assert chat._right_col.isVisible()                         # noqa: SLF001
    chat.toggle_history()
    _app.processEvents()
    assert chat._sidebar.isVisible(), "半边栏里「对话历史」点不出来"    # noqa: SLF001

    chat.set_host_mode("dock")
    _app.processEvents()
    assert chat._sidebar.isHidden(), "摆到浮窗里，历史还开着"            # noqa: SLF001
    assert chat._side_panel.isVisible(), "换到浮窗把人开着的功能栏也收了"  # noqa: SLF001
    assert chat._right_col.isVisible()                         # noqa: SLF001

    chat._toggle_side_panel()                                  # noqa: SLF001
    _app.processEvents()
    assert chat._right_col.isHidden()                          # noqa: SLF001
    chat.set_host_mode("page")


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


# ---------------------------------------------------------------- 右边那一列让着消息列
#
# 2026-09-26 复核实见：那一列定死 240px，对话摆在右半边 AI 栏拉到最窄（320px，
# `main_window._CHAT_MIN_W`）时列右边伸出页面 80px、发送键跟着被裁掉；眼睛那扇 400px 的小窗里
# 也裁掉一截。修法在 `chat_activity._sync_right_col`：列宽 = min(PANEL_WIDTH, 页宽 − 消息列的
# 最小宽)，让到 `_COL_MIN_W` 以下就整列藏起来、输入框下面那一行说一句为什么。下面四条锁的是：
# 最窄时不裁（藏 + 说一句）、400px 时两样都装得下或者说一句、够宽时仍是 PANEL_WIDTH、
# 宽回去列自己回来且只清自己写的那句话。

def _chat_in_panel_at(win, width: int):
    """把对话摆到右半边 AI 栏里、把那一栏拖到 `width` 宽，返回对话页。

    栏最窄 320（`main_window._CHAT_MIN_W`）；要 900 那么宽先把窗口拉大，不然工作区 600 的下限
    （`_WORK_MIN_W`）让不出来、分栏会把宽度悄悄扣回去——所以最后要验一下真拖到了。
    窗口要拉到多宽按实况算：左边固定占着的只有 72px 的侧栏空位加几处间隙（2026-09-27 起侧栏展开
    是盖在内容列上的浮层，不占布局，展开到 220 也不改开销），开销 = 窗宽 − 分栏两格之和。
    """
    from activity.main_window import _WORK_MIN_W
    from bll.widgets.theme import T

    win.open_ai_panel(focus=False)
    _app.processEvents()
    total = sum(win._split.sizes())                            # noqa: SLF001
    if total - width < T.px(_WORK_MIN_W):
        overhead = win.width() - total
        win.resize(overhead + T.px(_WORK_MIN_W) + width + 16, 900)
        _app.processEvents()
        total = sum(win._split.sizes())                        # noqa: SLF001
    win._split.setSizes([total - width, width])                # noqa: SLF001
    _app.processEvents()
    chat = win._chat                                           # noqa: SLF001
    assert abs(chat.width() - width) <= _HALF_SLACK, f"AI 栏没拖到 {width}px：{chat.width()}"
    return chat


def _send_btn_right(chat) -> int:
    """发送键右边缘在对话页坐标里的 x。"""
    btn = chat._send_btn                                       # noqa: SLF001
    return btn.mapTo(chat, btn.rect().bottomRight()).x()


def test_at_the_narrowest_panel_the_column_gives_way_and_says_so(win) -> None:
    """AI 栏拉到最窄 320px、人开着对话历史：列**不许伸出页面**，发送键要整个在页面里。

    320 减去消息列的最小宽（输入框那一排 204px）只剩 116px，连一行标题都放不下，
    所以列整个藏起来（不许露着裁掉一截）。2026-09-28 铁律 12：藏起来不再写「太窄」那句说明，
    输入框下面那一行空着。
    """
    chat = _chat_in_panel_at(win, 320)
    chat.toggle_history()
    _app.processEvents()
    main, col = _root_children(chat)
    assert not chat._sidebar.isHidden(), "人点开的历史不许被改成「没开」——藏的该是列，不是他的选择"  # noqa: SLF001
    assert col.isHidden() or col.geometry().right() < chat.width(), \
        f"列伸出页面了：col={col.geometry()} 页宽 {chat.width()}"
    assert main.geometry().right() < chat.width(), f"消息列伸出页面了：{main.geometry()}"
    assert 0 < _send_btn_right(chat) < chat.width(), f"发送键被裁掉了：右边缘 {_send_btn_right(chat)}"
    assert col.isHidden() and chat._hint.text() == "", \
        f"列该藏起来且不写说明：hidden={col.isHidden()} hint={chat._hint.text()!r}"  # noqa: SLF001


def test_in_a_400px_panel_both_parts_fit_or_the_column_says_why(win) -> None:
    """400px（眼睛小窗的缺省宽）里开着历史 + 功能栏：两样都装在列里、列装在页面里，
    要么列藏起来（2026-09-28 铁律 12 起不写说明）。**不许第三种**：列露着、右边被裁掉一截。"""
    chat = _chat_in_panel_at(win, 400)
    chat.toggle_history()
    chat._toggle_side_panel()                                  # noqa: SLF001
    _app.processEvents()
    main, col = _root_children(chat)
    hist, panel = chat._sidebar, chat._side_panel              # noqa: SLF001
    assert 0 < _send_btn_right(chat) < chat.width(), f"发送键被裁掉了：右边缘 {_send_btn_right(chat)}"
    if col.isHidden():
        assert chat._hint.text() == "", "列藏起来不写说明（铁律 12）"   # noqa: SLF001
        return
    assert col.geometry().right() < chat.width(), f"列伸出页面了：{col.geometry()} 页宽 {chat.width()}"
    assert main.geometry().right() <= col.x(), "消息列压到列底下去了"
    assert hist.isVisible() and panel.isVisible()
    assert hist.width() == panel.width() == col.width(), "两样没跟着列的宽走，会从列里伸出去被裁掉"
    assert panel.geometry().right() < col.width() and hist.geometry().right() < col.width()
    assert chat._hint.text() == "", "列明明摆出来了，还说太窄"  # noqa: SLF001


def test_a_wide_panel_keeps_the_column_at_panel_width(win) -> None:
    """够宽（900px）时列还是功能栏那份 PANEL_WIDTH：让宽只在挤的时候让。"""
    from bll.widgets.theme import T
    from ui.widgets.chat_side_panel import PANEL_WIDTH

    chat = _chat_in_panel_at(win, 900)
    chat.toggle_history()
    _app.processEvents()
    main, col = _root_children(chat)
    assert col.isVisible() and col.width() == T.px(PANEL_WIDTH), f"列宽 {col.width()}"
    assert main.geometry().right() <= col.x() and col.geometry().right() < chat.width()
    assert chat._hint.text() == ""                             # noqa: SLF001


def test_the_column_comes_back_when_the_panel_widens_and_only_its_own_note_is_cleared(win) -> None:
    """窄的时候藏起来的列，栏一拉宽就自己回来；
    那一行里别人写的话（「打不开数据库」这类）**不动**——藏列、回列都不许碰它。
    （2026-09-28 铁律 12：藏列时原先写的那句「太窄」删了，藏列不再写任何字。）"""
    chat = _chat_in_panel_at(win, 320)
    chat.toggle_history()
    _app.processEvents()
    main, col = _root_children(chat)
    assert col.isHidden() and chat._hint.text() == ""        # noqa: SLF001

    _chat_in_panel_at(win, 900)
    assert col.isVisible(), "栏拉宽了，人开着的历史没回来"
    assert chat._hint.text() == "", "列回来了，那一行不该冒出字来"  # noqa: SLF001

    chat._hint.setText("打不开数据库，没改成：测试用")              # noqa: SLF001
    _chat_in_panel_at(win, 320)
    assert col.isHidden() and chat._hint.text() == "打不开数据库，没改成：测试用", \
        "藏列不许盖掉别人写的话"                                   # noqa: SLF001
    _chat_in_panel_at(win, 900)
    assert col.isVisible() and chat._hint.text() == "打不开数据库，没改成：测试用", \
        "宽回去不许清掉别人写的话"                                 # noqa: SLF001
    win.resize(win.width() + 40, 900)                          # 宽着再动一下：不是自己写的一个字不动
    _app.processEvents()
    assert chat._hint.text() == "打不开数据库，没改成：测试用"        # noqa: SLF001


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

    # 拖窗口不许把它弹回去：人的选择（panel 没被 hide）必须留着。窗口缩到 1200 时对话只剩 364px，
    # 右栏够不够放由 `_sync_right_col` 按消息列的最小宽度算——Qt6 上正好剩 160px 放得下，
    # Qt5（Win7 版）报的最小宽度大 18px 就放不下：那时整列藏起来（2026-09-28 铁律 12 起不写说明），
    # 也是对的（2026-09-26 复核：露着裁掉一截才是错），两种都接受；窗口拉回来右栏要回来
    win.resize(1200, 900)
    _app.processEvents()
    assert not panel.isHidden(), "缩窗口不许替人把功能栏关掉"
    assert panel.isVisible() or chat._right_col.isHidden(), "放不下就整列藏起来，不许露着裁掉"  # noqa: SLF001
    win.resize(1440, 900)
    _app.processEvents()
    assert panel.isVisible(), "窗口拉宽了右栏要回来"
    assert chat._hint.text() == ""              # noqa: SLF001 - 藏列、回列都不写字

    chat._toggle_side_panel()                  # noqa: SLF001
    assert panel.isHidden()


# ---------------------------------------------------------------- 二级导航

def test_settings_and_pricing_navs_have_no_collapse_button(win) -> None:
    """2026-09-25 用户推翻第 3 条在这两页上的做法：「设置里面的收起展开功能完全没用，删掉」。

    这一列只摆分组按钮：没有「收起 / 展开」那颗键，也没有 toggle / is_open 那套接口
    （留着接口而没有键，等于一个谁也点不到的功能）。报价页 2026-10-21 起顶上是一排胶囊页签、
    没有这一列了（独立报价功能），只剩设置页。
    """
    from PySide6.QtWidgets import QPushButton

    assert not hasattr(win._pages["pricing"], "_nav")   # noqa: SLF001
    for key in ("settings",):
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
