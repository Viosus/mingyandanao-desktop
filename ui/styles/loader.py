"""加载 QSS：base + 组件 + 各页独立样式（类似 HTML 的 base.css + page.css）。

改造自 D:\\GlassApp正式版\\ui\\styles\\loader.py：页面表换成 ERPF 八页，
去掉时间轴/图片槽相关的重排逻辑；themeKey/btnRole 机制原样保留。
QSS 内 url() 需要绝对路径（Qt 不认相对路径），用 __ASSETS__ 占位符加载时替换。
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

from bll.widgets.cjk_font import pick_cjk_family, register_cjk_fonts

_STYLES_DIR = Path(__file__).parent
_PAGES_DIR = _STYLES_DIR / "pages"
_WIDGETS_DIR = _STYLES_DIR / "widgets"

_ASSETS_DIR = (_STYLES_DIR.parents[0] / "assets").resolve()


def _resolve_assets(qss: str) -> str:
    return qss.replace("__ASSETS__", _ASSETS_DIR.as_posix())


# 页面 key → qss 文件名（文件不存在时按空样式处理，占位页可先不建 qss）
PAGE_STYLES: dict[str, str] = {
    "chat": "chat.qss",
    "orders": "orders.qss",
    "check": "check.qss",
    "dwg": "dwg.qss",
    "dict": "dict.qss",
    "kb": "kb.qss",
    "settings": "settings.qss",
    "about": "about.qss",
}


def _read(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _concat(*parts: str) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def load_base_stylesheet() -> str:
    return _read(_STYLES_DIR / "base.qss")


def load_widget_stylesheet(name: str) -> str:
    return _read(_WIDGETS_DIR / f"{name}.qss")


def load_page_stylesheet(page_key: str) -> str:
    filename = PAGE_STYLES.get(page_key)
    if not filename:
        raise KeyError(f"未知页面样式: {page_key!r}，可选: {list(PAGE_STYLES)}")
    return _read(_PAGES_DIR / filename)


def load_app_stylesheet() -> str:
    """完整应用：base + 全部组件 + 全部页面 qss。"""
    page_parts = [load_page_stylesheet(k) for k in PAGE_STYLES]
    return _resolve_assets(_concat(
        load_base_stylesheet(),
        load_widget_stylesheet("buttons"),
        load_widget_stylesheet("message_box"),
        load_widget_stylesheet("calendar"),
        *page_parts,
    ))


def apply_app_styles(app: QApplication) -> None:
    """应用级外观：QSS 与中文字体，启动时设一次。"""
    register_cjk_fonts()
    font = QFont(pick_cjk_family())
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)
    app.setStyleSheet(load_app_stylesheet())


def refresh_style(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    QWidget.update(widget)


def refresh_style_tree(widget: QWidget) -> None:
    """重刷 widget 及其全部后代控件。

    Qt 不会在祖先动态属性（如 themeKey）变化时自动重刷后代，
    依赖 ``[themeKey=x] 子选择器`` 的样式需手动遍历重刷。
    """
    refresh_style(widget)
    for child in widget.findChildren(QWidget):
        refresh_style(child)


def mark_page_key(page: QWidget, key: str) -> None:
    page.setObjectName("pageRoot")
    page.setProperty("pageKey", key)
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    refresh_style(page)


def set_theme_key(widget: QWidget, key: str) -> None:
    widget.setProperty("themeKey", key)
    refresh_style(widget)


def set_nav_theme(nav: QWidget, key: str) -> None:
    nav.setProperty("navTheme", key)
    refresh_style(nav)


def set_btn_role(button: QWidget, role: str) -> None:
    button.setProperty("btnRole", role)
    refresh_style(button)


def wire_button_cursors(root: QWidget) -> None:
    """为所有 QPushButton 设置手型光标（QSS 不支持 cursor 属性）。"""
    from PySide6.QtWidgets import QPushButton

    for btn in root.findChildren(QPushButton):
        btn.setCursor(Qt.CursorShape.PointingHandCursor)


def mark_panel(frame: QWidget) -> None:
    frame.setProperty("zjRole", "panel")
    refresh_style(frame)


def mark_card(frame: QWidget) -> None:
    frame.setProperty("zjRole", "card")
    refresh_style(frame)


def mark_table(table: QWidget) -> None:
    table.setProperty("zjRole", "table")
    refresh_style(table)


def apply_message_box_style(box: QWidget) -> None:
    """为 QMessageBox 强制应用深色样式（Windows 下需单独 setStyleSheet）。"""
    box.setObjectName("appMessageBox")
    box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    box.setStyleSheet(load_widget_stylesheet("message_box"))
    wire_button_cursors(box)


def apply_calendar_style(cal: QWidget) -> None:
    """为弹出日历强制应用深色样式（Popup 且无 pageRoot 祖先，需单独 setStyleSheet）。"""
    cal.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    cal.setStyleSheet(load_widget_stylesheet("calendar"))
