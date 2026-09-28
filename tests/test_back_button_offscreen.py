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
（`ui/widgets/content_header.py`，`win._content_header._back_btn`），行为一样不少。
启动页从对话换成了首页，所以「第一次切页」本身就会压一条历史（回得去首页）。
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


def _back_btn(win):
    return win._content_header._back_btn  # noqa: SLF001


def test_back_button_disabled_until_there_is_history() -> None:
    win = _window()
    btn = _back_btn(win)
    assert not btn.isEnabled()
    # 灰着就是灰着，不说为什么（2026-09-28 铁律 12，取代了原先「灰着也要说为什么」）；
    # 键上有字「返回」，亮着也不另配悬停
    assert btn.toolTip() == ""
    assert win.go_back() is False
    assert not btn.isEnabled()


def test_back_button_returns_to_previous_page() -> None:
    win = _window()
    assert win.current_page_key() == "home"          # 启动在首页（2026-09-24 改版）
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    assert win.current_page_key() == "check"
    btn = _back_btn(win)
    assert btn.isEnabled()
    btn.click()
    assert win.current_page_key() == "orders"
    assert btn.isEnabled(), "还有首页那一步可回"
    btn.click()
    assert win.current_page_key() == "home"
    # 历史都走完了就该置灰
    assert not btn.isEnabled()


def test_back_shortcut_is_alt_left_and_the_button_says_返回_with_an_arrow() -> None:
    win = _window()
    assert win._back_shortcut.key().toString() == "Alt+Left"  # noqa: SLF001
    btn = _back_btn(win)

    assert btn.text() == "返回"          # 字还在，箭头是加的不是换的
    # 铁律 5 管的是**文字**：箭头（U+2190–U+21FF）与几何图形（U+25A0–U+25FF）
    # 不许出现在 text / tooltip 里。`tests/test_plain_text_ui.py` 扫的也是这些。
    banned = set(range(0x2190, 0x2200)) | set(range(0x25A0, 0x2600))
    assert not [c for c in btn.text() + btn.toolTip() if ord(c) in banned]
    # 而箭头本身**必须在**：2026-09-23 用户要的就是它，图标哪天被谁顺手删了要当场红
    assert not btn.icon().isNull()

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
        conn.execute("INSERT INTO orders(contract_no, customer, project_name, order_date) "
                     "VALUES(?,?,?,?)", (no, customer, project, "2026-09-25"))
        conn.commit()
        row = conn.execute("SELECT id FROM orders WHERE contract_no = ?", (no,)).fetchone()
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
        assert btn.toolTip() == "", "悬停不接说明（铁律 12）"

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
        assert btn.toolTip() == "", "悬停不接说明（铁律 12）"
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
        assert page.wait_idle(5000)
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
        assert page.wait_idle(5000)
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
        assert page.wait_idle(5000)
        page.open_meeting(11)
        assert page._view == "detail"                               # noqa: SLF001
        assert page.wait_idle(5000)
        btn = _back_btn(win)
        assert btn.isEnabled()
        btn.click()
        assert win.current_page_key() == "meetings"
        assert page._view == "list"                                 # noqa: SLF001
        btn.click()
        assert win.current_page_key() == "home"
    finally:
        win.close()
