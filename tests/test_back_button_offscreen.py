"""「返回」入口（离屏，2026-09-07）。

背景：MainWindow.go_back() 与 20 步跳转历史从 2026-08-28 起就在，但全仓没有任何调用方——
用户实测「没有做任何返回键」。于是加了「返回」按钮、壳层挂 Alt+左 快捷键，
两者都走 _on_back；没有历史时按钮置灰、点了也只在底栏说一句而不静默。
2026-09-28 铁律 12：按钮不配悬停（原先「回到上一页（Alt+左 也一样）」、灰着时「还没有可返回的上一页…」
都是说明），底栏那句「没有可返回的上一页」是 Alt+左 那一下的结果，留着。

2026-09-23 用户点名「很多界面根本没有返回上一步的箭头」，这颗按钮因此配了一枚
**画出来的**箭头图标。下面那条用例的本意一直是「按钮上不许出现箭头**字符**」
（铁律 5 扫的是文字），不是「不许有图标」——判据跟着 2026-09-15
「禁 emoji 继续，只放行界面元素」那条拍板走，见 ui/widgets/arrow_marks.py。

2026-09-24 明言大脑电脑版改版：顶部阶段条退休，这颗按钮搬到内容区顶上那条细栏
（`ui/widgets/content_header.py`），行为一样不少。
启动页从对话换成了首页，所以「第一次切页」本身就会压一条历史（回得去首页）。

2026-10-12 用户「返回键需要做的大而显眼，且远离左侧边栏」（选的是「工作区右下角浮着的大圆钮」）：它不在标题栏里了，
是 `ui/widgets/back_fab.BackFab`（`win._back_fab`）——画出来的实心主色圆钮，**没得回就藏起来**（不再灰着压在内容上），
悬停与读屏名是名字「返回」（只有图形的键，铁律 12）。判据、Alt+左、页内先回那一层一个字没动；下面几条照原样跑，
只把「灰着」读成「藏着」，末尾几条锁位置。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _window():
    from activity.main_window import MainWindow

    return MainWindow()


def _back_btn(win):
    return win._back_fab  # noqa: SLF001


def test_back_button_disabled_until_there_is_history() -> None:
    win = _window()
    btn = _back_btn(win)
    assert not btn.isEnabled() and btn.isHidden(), "没得回就藏起来"
    # 只有图形的键：悬停与读屏名就是名字本身（铁律 12），不说为什么藏着
    assert btn.toolTip() == "返回" and btn.accessibleName() == "返回"
    assert win.go_back() is False
    assert not btn.isEnabled() and btn.isHidden()


def test_back_button_returns_to_previous_page() -> None:
    win = _window()
    assert win.current_page_key() == "home"          # 启动在首页（2026-09-24 改版）
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    assert win.current_page_key() == "check"
    btn = _back_btn(win)
    assert btn.isEnabled() and not btn.isHidden()
    btn.click()
    assert win.current_page_key() == "orders"
    assert btn.isEnabled(), "还有首页那一步可回"
    btn.click()
    assert win.current_page_key() == "home"
    # 历史都走完了就藏起来
    assert not btn.isEnabled() and btn.isHidden()


def test_back_shortcut_is_alt_left_and_the_button_says_返回_with_an_arrow() -> None:
    from ui.widgets.line_icons import token_color

    win = _window()
    assert win._back_shortcut.key().toString() == "Alt+Left"  # noqa: SLF001
    btn = _back_btn(win)

    assert btn.accessibleName() == "返回"
    # 铁律 5 管的是**文字**：箭头（U+2190–U+21FF）与几何图形（U+25A0–U+25FF）
    # 不许出现在 text / tooltip 里。`tests/test_plain_text_ui.py` 扫的也是这些。
    banned = set(range(0x2190, 0x2200)) | set(range(0x25A0, 0x2600))
    assert not [c for c in btn.text() + btn.toolTip() if ord(c) in banned]
    # 箭头与圆底**必须画出来**：圆心是主色底上的白箭头，四个角透明
    btn.set_available(True)
    img = btn.grab().toImage()
    c = btn.circle_rect().center()
    accent = token_color("accent.primary")
    edge = img.pixelColor(int(c.x() + btn.circle_rect().width() * 0.4), int(c.y()))
    assert abs(edge.red() - accent.red()) < 24 and abs(edge.blue() - accent.blue()) < 24
    corner = img.pixelColor(0, 0)
    assert abs(corner.red() - accent.red()) + abs(corner.blue() - accent.blue()) > 60, "四个角不涂底（露出底下那一页）"
    assert not btn.hitButton(btn.rect().topLeft()), "点在角上不算点中"
    assert btn.hitButton(c.toPoint())
    btn.set_available(False)

    # 快捷键与按钮走的是同一条路（_on_back）：按一下真的回去
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    win._back_shortcut.activated.emit()  # noqa: SLF001
    assert win.current_page_key() == "orders"


def test_back_with_no_history_says_so_in_footer() -> None:
    win = _window()
    win._on_back()  # noqa: SLF001
    assert "没有可返回" in win._footer._alarm_text.text()  # noqa: SLF001


# ---------------------------------------------------------------- 页里有一层可回时，「返回」先回那一层
#
# 2026-09-25（改版第 20 步）：在一单的文件夹里看文件，按「返回」本该回到资源列表——原先直接弹跳转
# 历史，人被送回首页，文件夹那一层被跳过去了。现在壳层先问当前页 `handle_back`
# （`PageActivity` 的约定，资源页 / 客户页 / 会话记录页各自接），页接了这一下不动历史；
# 没有历史时只要页里有一层可回，「返回」键也要亮（页面 emit `back_state_changed` 让壳层重算）。


def _seed_order(no: str, customer: str = "米兰之窗", project: str = "返回键项目") -> int:
    """往（conftest 隔离出来的）临时库里放一单，返回 id。"""
    from bll.store import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) "
                     "VALUES(?,?,?,?)", (no, customer, project, "2026-09-25"))
        conn.commit()
        row = conn.execute("SELECT id FROM orders WHERE order_no = ?", (no,)).fetchone()
        return int(row["id"])
    finally:
        conn.close()


def test_back_inside_a_folder_returns_to_the_list_then_the_second_press_pops_history() -> None:
    from types import SimpleNamespace

    oid = _seed_order("JX-BACK-001")
    win = _window()
    try:
        home = win._pages["home"]                                   # noqa: SLF001
        orders = win._pages["orders"]                               # noqa: SLF001
        orders._exec_dialogs = False                                # noqa: SLF001
        # 首页双击一张文件夹卡片（`_on_card_open` 就是双击 / 回车接的那条）：去资源页、进这一单的文件夹
        home._on_card_open(SimpleNamespace(kind="folder", key=oid))  # noqa: SLF001
        assert win.current_page_key() == "orders"
        assert orders._folder_key == oid                            # noqa: SLF001
        history = list(win._history)                                # noqa: SLF001
        assert history and history[-1][0] == "home", "从首页跳过来那一步压进了历史"
        btn = _back_btn(win)
        assert btn.isEnabled()
        assert btn.toolTip() == "返回", "悬停只是名字（铁律 12）"

        # (a) 第一下：还在资源页，回到了列表层（面包屑只剩根「资源」）；历史一条没动
        btn.click()
        assert win.current_page_key() == "orders", "按「返回」被送回首页了：文件夹那一层被跳过去了"
        assert orders._folder_key is None                           # noqa: SLF001
        assert orders._views.currentIndex() == 0                    # noqa: SLF001
        assert orders._crumb_title.isHidden()                       # noqa: SLF001
        assert orders._crumb_sep.isHidden()                         # noqa: SLF001
        assert win._history == history                              # noqa: SLF001

        # (b) 第二下才弹历史：回首页
        assert btn.isEnabled()
        btn.click()
        assert win.current_page_key() == "home"
        assert not btn.isEnabled()
    finally:
        win.close()


def test_back_button_is_enabled_inside_a_folder_even_with_empty_history() -> None:
    oid = _seed_order("JX-BACK-002")
    win = _window()
    try:
        win._go("orders")                                           # noqa: SLF001
        win._history.clear()                                        # noqa: SLF001
        win._sync_chrome_state()                                    # noqa: SLF001
        btn = _back_btn(win)
        assert not btn.isEnabled(), "列表层、没有历史：没什么可回"
        orders = win._pages["orders"]                               # noqa: SLF001
        orders._exec_dialogs = False                                # noqa: SLF001

        # (c) 进文件夹：没有历史也要亮（页面 emit back_state_changed → 壳层重算）
        orders.enter_folder(oid)
        assert orders._folder_key == oid                            # noqa: SLF001
        assert btn.isEnabled(), "文件夹里有一层可回，没有历史「返回」也该亮"
        assert btn.toolTip() == "返回", "悬停只是名字（铁律 12）"
        win._on_back()                                              # noqa: SLF001
        assert win.current_page_key() == "orders"
        assert orders._folder_key is None                           # noqa: SLF001
        assert not btn.isEnabled(), "回到列表层、历史仍是空的：该灰回去"

        # 「当前范围」视图也是里面那一层；Alt+左 与按钮走同一条路
        orders.enter_scope_view()
        assert btn.isEnabled()
        win._back_shortcut.activated.emit()                         # noqa: SLF001
        assert win.current_page_key() == "orders"
        assert orders._folder_key is None                           # noqa: SLF001
        assert not btn.isEnabled()
    finally:
        win.close()


def test_back_from_a_customer_detail_returns_to_the_customer_list() -> None:
    win = _window()
    try:
        win._go("customers")                                        # noqa: SLF001
        page = win._pages["customers"]                              # noqa: SLF001
        page._exec_dialogs = False                                  # noqa: SLF001
        page._confirm_dialogs = False                               # noqa: SLF001
        assert pb.wait_idle(page, 5000)
        assert page.new_customer()
        assert page.showing_detail()
        btn = _back_btn(win)
        assert btn.isEnabled()

        # (d) 编辑区露着：第一下回客户列表，页没换、历史没动
        history = list(win._history)                                # noqa: SLF001
        btn.click()
        assert win.current_page_key() == "customers"
        assert not page.showing_detail()
        assert win._history == history                              # noqa: SLF001
        assert pb.wait_idle(page, 5000)
        # 列表层：这一下才回上一页
        btn.click()
        assert win.current_page_key() == "home"
    finally:
        win.close()


def test_back_from_a_meeting_detail_returns_to_the_meeting_list() -> None:
    win = _window()
    try:
        win._go("meetings")                                         # noqa: SLF001
        page = win._pages["meetings"]                               # noqa: SLF001
        page._exec_dialogs = False                                  # noqa: SLF001
        page._confirm_dialogs = False                               # noqa: SLF001
        assert pb.wait_idle(page, 5000)
        page.open_meeting(11)
        assert page._view == "detail"                               # noqa: SLF001
        assert pb.wait_idle(page, 5000)
        btn = _back_btn(win)
        assert btn.isEnabled()
        btn.click()
        assert win.current_page_key() == "meetings"
        assert page._view == "list"                                 # noqa: SLF001
        btn.click()
        assert win.current_page_key() == "home"
    finally:
        win.close()


# ---------------------------------------------------------------- 2026-10-12：摆在工作区右下角

def _shown_window():
    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    for _ in range(3):
        _app.processEvents()
    return win


def test_the_round_button_sits_in_the_bottom_right_of_the_work_area_far_from_the_sidebar() -> None:
    from ui.widgets.back_fab import MARGIN
    from ui.widgets.sidebar import SIDEBAR_WIDTH
    from bll.widgets.theme import T

    win = _shown_window()
    try:
        win._go("orders")                                           # noqa: SLF001
        _app.processEvents()
        btn = _back_btn(win)
        assert btn.isVisible()
        region = win.back_fab_region()
        g = btn.geometry()
        assert region.contains(g), "圆钮整颗在工作区里"
        assert region.right() - g.right() <= T.px(MARGIN) + 2
        assert region.bottom() - g.bottom() <= T.px(MARGIN) + 2
        # 侧栏展开那一层盖在正文左边 SIDEBAR_WIDTH 那么宽：圆钮离它远远的
        left_in_window = btn.mapTo(win, btn.rect().topLeft()).x()
        assert left_in_window > T.px(SIDEBAR_WIDTH) + region.width() // 2
    finally:
        win.close()


def test_with_the_ai_panel_open_the_button_stays_left_of_the_panel() -> None:
    win = _shown_window()
    try:
        win._go("orders")                                           # noqa: SLF001
        win._on_chat_toggled()                                      # noqa: SLF001
        for _ in range(3):
            _app.processEvents()
        assert win.chat_mode() == "panel"
        btn = _back_btn(win)
        chat_left = win._chat_holder.mapTo(win._body, win._chat_holder.rect().topLeft()).x()  # noqa: SLF001
        assert btn.geometry().right() < chat_left, "AI 半屏开着时不越过分栏压到对话上"
    finally:
        win.close()


def test_on_the_full_ai_page_the_button_does_not_cover_the_input_box() -> None:
    win = _shown_window()
    try:
        win._go("orders")                                           # noqa: SLF001
        win._go("chat")                                             # noqa: SLF001
        for _ in range(3):
            _app.processEvents()
        assert win.is_chat_page()
        btn = _back_btn(win)
        assert btn.isVisible(), "明言AI 占满时也回得去底下那一页"
        composer = win._chat._composer                              # noqa: SLF001
        top = composer.mapTo(win._body, composer.rect().topLeft()).y()  # noqa: SLF001
        assert btn.geometry().bottom() < top, "让开输入框与发送键"
    finally:
        win.close()


def test_the_title_bar_has_no_back_button_any_more() -> None:
    win = _window()
    header = win._content_header                                    # noqa: SLF001
    assert not hasattr(header, "_back_btn")
    assert all(b.objectName() != "contentBack" for b in header.button_widgets())
