"""线条图标（ui/widgets/line_icons.py）：每一枚都画得出来、颜色跟着主题走、没有图形字符。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from ui.widgets import line_icons  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _ink(name: str, side: int = 48) -> int:
    img = QImage(side, side, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        line_icons.paint_icon(painter, QRectF(0, 0, side, side), name, QColor("#000000"))
    finally:
        painter.end()
    return sum(1 for y in range(side) for x in range(side) if img.pixelColor(x, y).alpha() > 40)


@pytest.mark.parametrize("name", line_icons.ICON_NAMES)
def test_every_icon_draws_something(name: str) -> None:
    ink = _ink(name)
    assert 20 < ink < 48 * 48 * 0.8, f"{name} 画出来 {ink} 个像素，不像一枚线条图标"


def test_unknown_name_draws_nothing_and_does_not_raise() -> None:
    assert _ink("no-such-icon") == 0


def test_the_nav_and_quick_action_icons_exist() -> None:
    """侧栏、首页「你还可以」、工具栏、AI 面板头要用的名字一个都不能少。
    （「sidebar」那枚 2026-09-27 随收起键退休删掉了，没人再画它，所以不在名单里。）"""
    for name in ("home", "folder", "eye", "convert", "check", "book", "users", "chat", "gear",
                 "search", "grid", "list", "filter", "sort", "refresh", "more",
                 "expand", "collapse", "send", "paperclip", "contract", "drawing", "user-plus",
                 "book-plus", "new-chat", "history", "window", "logout", "user", "play",
                 "workbench", "close", "files"):
        assert name in line_icons.ICON_NAMES, name


def test_icon_colour_follows_the_theme() -> None:
    """颜色画的时候现取：同一个 token，深浅两套画出来的颜色不同（不许缓存成一枚位图）。"""
    colours = {}
    for mode in ("light", "dark"):
        theme.set_mode(mode)
        img = line_icons.icon_pixmap("more", size=24, token="text.primary", ratio=1.0).toImage()
        opaque = [img.pixelColor(x, y) for y in range(24) for x in range(24)
                  if img.pixelColor(x, y).alpha() == 255]
        assert opaque, mode
        colours[mode] = opaque[0].name()
    assert colours["light"] != colours["dark"]
    assert colours["light"].lower() == theme.tokens("light")["text.primary"].lower()


def test_icon_button_says_what_it_does_in_words() -> None:
    btn = line_icons.IconButton("search", "搜索（Ctrl+K）")
    assert btn.toolTip() == "搜索（Ctrl+K）"
    assert btn.accessibleName() == "搜索（Ctrl+K）"
    assert btn.text() == "", "图标按钮上不写字；说明在 tooltip 与读屏名里"
    btn.grab()                                       # 能画，不抛


def test_bound_icons_are_redrawn_when_the_style_changes() -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton

    btn = QPushButton("刷新")
    line_icons.bind_icon(btn, "refresh")
    first = btn.icon().pixmap(16, 16).toImage()
    theme.set_mode("dark" if theme.current_mode() == "light" else "light")
    QApplication.sendEvent(btn, QEvent(QEvent.Type.StyleChange))
    second = btn.icon().pixmap(16, 16).toImage()
    assert first != second, "换了主题，按钮上的图标要跟着重画"


def test_module_contains_no_pictographs() -> None:
    """铁律 5：本模块只存「怎么画」，一个图形字符都不许有。"""
    from tests.test_plain_text_ui import _pictograph_in

    src = (ROOT / "ui" / "widgets" / "line_icons.py").read_text(encoding="utf-8")
    assert not _pictograph_in(src)


# ---------------------------------------------------------------- 2026-09-26 文字键换图标键

def test_the_icons_for_the_replaced_text_buttons_exist() -> None:
    """删除 / 复制 / 改 / 存 / 下载 / 上传 / 外部打开 / 归到 / 放大缩小 / 左右转 / 功能栏 / 原始大小
    ——换掉文字键要用的名字一个都不能少（少一枚就是一颗什么都不画的空键）。"""
    for name in ("trash", "copy", "edit", "save", "download", "upload", "open-external", "link",
                 "zoom-in", "zoom-out", "rotate-left", "rotate-right", "panel-right", "actual-size"):
        assert name in line_icons.ICON_NAMES, name


def test_icon_button_label_keeps_the_old_text_in_the_accessible_name() -> None:
    """`label=` 是换掉的那颗文字键原来写的字，就是它的名字：读屏名与悬停**都只是它**。
    2026-09-28 铁律 12：原先悬停是「它：一句说明」，第二个参数里那句说明从此不上屏（给了也不用）；
    没给 `label` 时第二个参数就是名字（老调用方传的本来就是名字）。不许空着。"""
    btn = line_icons.IconButton("trash", "删除文件：删档案记录，原件不动", label="删除文件")
    assert btn.accessibleName() == "删除文件"
    assert btn.toolTip() == "删除文件", "说明不上屏：悬停只是名字"
    assert btn.text() == ""
    bare = line_icons.IconButton("copy", label="复制纪要")
    assert bare.accessibleName() == bare.toolTip() == "复制纪要"
    old = line_icons.IconButton("refresh", "刷新")
    assert old.accessibleName() == old.toolTip() == "刷新"


def _image(name: str, side: int = 48) -> QImage:
    img = QImage(side, side, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        line_icons.paint_icon(painter, QRectF(0, 0, side, side), name, QColor("#000000"))
    finally:
        painter.end()
    return img


def test_the_split_mark_exists_and_is_not_the_side_panel_icon() -> None:
    """页签拖到工作区左半 / 右半分屏（2026-09-28）：签上「这一页在分屏的另一格里」那枚小标。
    并排两格——别和「右侧功能栏」那枚（一个框、右边一道竖线）画成一个样子。"""
    assert "split" in line_icons.ICON_NAMES
    assert _ink("split") > 20
    assert _image("split") != _image("panel-right")
    assert _image("split") != _image("window")


def _icon_buttons(root) -> list:
    return [b for b in root.findChildren(line_icons.IconButton)]


def _assert_every_icon_button_says_what_it_does(page, where: str, converted=()) -> None:
    buttons = _icon_buttons(page)
    assert buttons, f"{where}上一颗图标键都没有"
    for b in buttons:
        assert b.accessibleName(), f"{where}：{b.icon_name()} 没有读屏名"
        assert b.toolTip(), f"{where}：{b.icon_name()}（{b.accessibleName()}）没有悬停提示"
        assert b.text() == "", f"{where}：{b.icon_name()} 图标键上不该写字"
    names = {b.accessibleName(): b for b in buttons}
    for want in converted:
        assert want in names, (where, want, sorted(names))
        # 换掉的文字键：悬停就是原来那几个字（2026-09-28 铁律 12：不再接「：一句说明」）
        tip = names[want].toolTip()
        assert tip == want, (where, want, tip)


def test_every_converted_icon_button_on_the_pages_has_a_name_and_a_tooltip(tmp_path) -> None:
    """资源 / 对话 / 知识库三页上每一枚 IconButton 都叫得出名字（读屏名 + 悬停，两处同一个名字，铁律 12）。

    换掉的文字键（导入资料、新建合同号、更多、检索、清除、客户资料、文件那一排、功能栏、停止……）
    键上没有字，全靠这两样；漏一样就是一枚没人看得懂的灰图标。conftest 已把库隔离到临时目录。
    """
    from activity.chat_activity import ChatActivity
    from activity.kb_activity import KbActivity
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders._exec_dialogs = False                     # noqa: SLF001
    orders._confirm_dialogs = False                  # noqa: SLF001
    _assert_every_icon_button_says_what_it_does(
        orders, "资源页",
        converted=("导入资料", "新建合同号", "更多", "检索", "清除", "客户资料",
                   "用电脑程序打开", "归到合同号", "改单据类型", "同步到云端", "删除文件"))

    chat = ChatActivity()
    _assert_every_icon_button_says_what_it_does(
        chat, "对话页", converted=("停止", "在工作台打开", "新建对话", "对话历史"))
    assert "功能栏" in {b.accessibleName() for b in _icon_buttons(chat)}
    assert chat._send_btn.accessibleName() == "发送"                    # noqa: SLF001
    assert chat._send_btn.toolTip() == "发送"                          # noqa: SLF001
    # 功能栏那枚是可勾选的：功能栏藏着时不勾、露出来就勾上；开没开由勾不勾说，
    # 悬停一直是名字「功能栏」（铁律 12：原先「显示功能栏…/收起功能栏…」是说明）
    assert chat._panel_btn.isCheckable()                               # noqa: SLF001
    chat._sync_panel_btn()                                             # noqa: SLF001
    assert not chat._panel_btn.isChecked()                             # noqa: SLF001
    assert chat._panel_btn.toolTip() == "功能栏"                       # noqa: SLF001
    chat._side_panel.set_pinned(True)                                  # noqa: SLF001
    chat._sync_panel_btn()                                             # noqa: SLF001
    assert chat._panel_btn.isChecked()                                 # noqa: SLF001
    assert chat._panel_btn.toolTip() == "功能栏"                       # noqa: SLF001

    kb = KbActivity()
    _assert_every_icon_button_says_what_it_does(kb, "知识库", converted=("检索",))


# ---------------------------------------------------------------- 标题栏里的悬停（2026-09-28）

def _hover_fill(btn) -> QColor:
    """把一颗 IconButton 画成「鼠标在上面」的样子，取它四角往里两格那一点的颜色（底，不压图标）。"""
    from PySide6.QtCore import Qt

    btn.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    img = QImage(btn.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    btn.render(img)
    return img.pixelColor(4, btn.height() // 2)


def test_icon_buttons_in_the_title_band_hover_with_a_colour_that_shows_on_the_grey() -> None:
    """开窗、明言AI 两颗搬进了外壳灰的标题栏（2026-09-28）：`bg.hover`（浅色 #F2F3F5）压在
    `bg.chrome`（#F5F5F6）上看不出来，那里悬停换成页签排用的那一档 `bg.navHover`；标题栏外照旧。"""
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

    band = QFrame()
    band.setObjectName("titleBar")
    QHBoxLayout(band).addWidget(QWidget())
    inner = QWidget(band)
    in_band = line_icons.IconButton("window", label="开窗", parent=inner)
    elsewhere = line_icons.IconButton("window", label="开窗")
    assert line_icons._in_title_band(in_band)                           # noqa: SLF001
    assert not line_icons._in_title_band(elsewhere)                     # noqa: SLF001
    want_band = line_icons.token_color("bg.navHover")
    want_else = line_icons.token_color("bg.hover")
    assert _hover_fill(in_band).name() == want_band.name()
    assert _hover_fill(elsewhere).name() == want_else.name()
    assert want_band.name() != line_icons.token_color("bg.chrome").name(), "那一档得和外壳灰分得开"
    band.deleteLater()
    elsewhere.deleteLater()


def test_the_back_key_in_the_title_band_hovers_with_the_same_colour() -> None:
    """「返回」是带字的 QPushButton（QSS 画底）：标题栏里那一条悬停换 `bg.navHover`、按下换 `bg.captionPress`。"""
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    flat = " ".join(qss.split())
    assert "#titleBar QPushButton#contentBack:hover { background-color: @{bg.navHover}; }" in flat
    assert "#titleBar QPushButton#contentBack:pressed { background-color: @{bg.captionPress}; }" in flat
