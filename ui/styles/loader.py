"""加载 QSS：base + 组件 + 各页独立样式（类似 HTML 的 base.css + page.css）。

改造自 D:\\GlassApp正式版\\ui\\styles\\loader.py：页面表换成 ERPF 页面集，
去掉时间轴/图片槽相关的重排逻辑；btnRole 等属性选择器机制原样保留（themeKey 那条 2026-10-04 拆了）。

**占位符替换（2026-08-27 加）**：QSS 里可以写
- ``__ASSETS__``            → 资产目录绝对路径（Qt QSS 的 url() 不认相对路径）
- ``@{token}``              → 当前主题的色值（token 表见 bll/widgets/theme.py）
- ``@{token|lighten:12}``   → 同色提亮 12%（``darken`` 同理），用于 hover/pressed 变体

替换**下沉在 `_read()` 里**：任何直接调 `_read()` / `load_*_stylesheet()` 的地方（测试把整份样式设在
一棵小控件树上就是这么取的）拿到的都是换好的值，不会拿到字面量 `@{bg.panel}` 导致整条规则失效
（Qt 会静默丢弃非法值）。

未定义的 token 会**抛异常并指明出处**，绝不静默留字面量——静默留着就等于
某个控件透明或花掉，而且很难查。

**换主题 / 字号只抛光一遍（2026-10-04 卡顿与瘦身 W17）**：`app.setStyleSheet()` 本身就会把每个活着的
控件重抛光一遍，属性选择器（btnRole / kind / dragOver …）跟着重算——离屏探针在 PySide6 与 PySide2 上都量过。
原先 `reload_app_styles` 之后再对每个顶层窗口 `refresh_style_tree`、`MainWindow.refresh_theme` 里再来一遍，
是 themeKey 机制留下的两遍整树抛光，机制早拆了。开发机离屏实测（约 2100 个控件）：老路约 1.3 秒，
那两遍多出约 3.8 千次抛光；新路约 1.1–1.2 秒，剩下的大头是 Qt 自己的 repolish(qApp)
（每个控件按祖先数各抛光一次，约 13 次），不归这里管。
`refresh_style_tree` 函数本身留着：**祖先的**动态属性变了 Qt 不重刷后代（核对框的 dragOver 就靠它）。
同日删掉的：`message_box.qss` 与 `apply_message_box_style`（全仓早已没有 QMessageBox，确认框是 QDialog）、
`set_theme_key` / `set_nav_theme`（没有一条 QSS 认 themeKey / navTheme）。
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication, QWidget

from bll.widgets import theme
from bll.widgets.cjk_font import pick_cjk_family, register_cjk_fonts

_STYLES_DIR = Path(__file__).parent
_PAGES_DIR = _STYLES_DIR / "pages"
_WIDGETS_DIR = _STYLES_DIR / "widgets"

_ASSETS_DIR = (_STYLES_DIR.parents[0] / "assets").resolve()

# @{token} 或 @{token|lighten:12}
_TOKEN_RE = re.compile(r"@\{([a-zA-Z][\w.]*)(?:\|(lighten|darken):(\d{1,3}))?\}")
# 只缩放高度类尺寸：padding/width 跟着缩会让布局失控（字号变大时行高才是瓶颈）
_HEIGHT_RE = re.compile(r"\b(min-height|max-height)\s*:\s*(\d+)px")
_FONT_SIZE_RE = re.compile(r"\bfont-size\s*:\s*(\d+)px")

# 页面 key → qss 文件名。**只登记真有文件的页**（2026-10-04 卡顿与瘦身第五波）：原先还列着 dwg / dict /
# kb / settings / about 五个磁盘上没有的文件（dwg 那一页 2026-09-06 就删了，另外四页从来没有专属样式），
# 每次拼全应用样式都白拿五个文件名去碰一下磁盘；`_read` 对不存在的文件回空串，删掉它们一个像素都不变。
# 哪一页要加专属样式：在 pages/ 下建文件、再在这里登一行——**两步缺一不可**，只建文件不登记，那份样式
# 一条都进不了全应用样式表、也不报错。`tests/test_qss_guards.py` 两个方向都盯着：这张表里每一行都有文件，
# pages/ 与 widgets/ 下每一份 qss 都登记了
PAGE_STYLES: dict[str, str] = {
    "chat": "chat.qss",
    "orders": "orders.qss",
    "check": "check.qss",
    "pricing": "pricing.qss",
    "home": "home.qss",
    # 2026-09-25 改版 P8a：明言大脑的两页（数据在手机版服务器上）。文件先由第一波建空、登记在这里，
    # 两页的作者各填各的——本表只此一处，两页并行写时谁都不用再动 loader.py
    "customers": "customers.qss",
    "meetings": "meetings.qss",
}

# 组件级 qss（按顺序拼在 base 之后）。brain = 两页共用的小控件（ui/widgets/brain/）；
# details_table = 「详细信息」那种表（ui/widgets/details_table.py，2026-10-12）；
# formula_tree = 报价页的计算明细树（ui/widgets/formula_tree.py，2026-10-21）
WIDGET_STYLES: tuple[str, ...] = ("buttons", "menus", "brain", "details_table", "formula_tree")


def _shift(hex_color: str, mode: str, percent: int) -> str:
    """按百分比提亮/压暗一个色值（用于 hover/pressed 这类同族变体）。"""
    color = QColor(hex_color)
    if not color.isValid():
        return hex_color
    factor = 100 + max(0, min(100, percent))
    shifted = color.lighter(factor) if mode == "lighten" else color.darker(factor)
    return shifted.name()


def _sub_tokens(qss: str, tokens: dict[str, str], where: str) -> str:
    """把 @{token} 换成当前主题色值；未定义的 token 直接报错（不静默）。"""
    def repl(m: re.Match) -> str:
        key, mode, pct = m.group(1), m.group(2), m.group(3)
        if key not in tokens:
            raise KeyError(f"{where} 里用了未定义的样式令牌 @{{{key}}}；"
                           f"请在 bll/widgets/theme.py 的 DARK/LIGHT 里补上")
        value = tokens[key]
        return _shift(value, mode, int(pct)) if mode else value

    return _TOKEN_RE.sub(repl, qss)


def _scale_px(qss: str, scale: float) -> str:
    """字号与高度类尺寸随缩放走。

    只动 font-size 与 min/max-height：padding/width 一起缩会让布局失控。
    缩放后强制 max-height ≥ min-height，避免出现互相矛盾的约束。
    """
    if abs(scale - 1.0) < 1e-6:
        return qss
    qss = _FONT_SIZE_RE.sub(
        lambda m: f"font-size: {max(9, round(int(m.group(1)) * scale))}px", qss)
    return _HEIGHT_RE.sub(
        lambda m: f"{m.group(1)}: {max(12, round(int(m.group(2)) * scale))}px", qss)


def _substitute(qss: str, where: str) -> str:
    qss = qss.replace("__ASSETS__", _ASSETS_DIR.as_posix())
    qss = _sub_tokens(qss, theme.tokens(), where)
    return _scale_px(qss, theme.font_scale())


def _read(path: Path) -> str:
    """读一个 qss 并完成全部占位符替换。

    替换放这里而不是放在拼装函数里——单独取某一份样式的调用方直接调本函数，
    放在上层会漏掉它们。
    """
    if not path.is_file():
        return ""
    return _substitute(path.read_text(encoding="utf-8"), path.name)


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
    """完整应用：base + 全部组件 + 全部页面 qss（占位符已在 _read 里替换完）。"""
    widget_parts = [load_widget_stylesheet(n) for n in WIDGET_STYLES]
    page_parts = [load_page_stylesheet(k) for k in PAGE_STYLES]
    return _concat(load_base_stylesheet(), *widget_parts, *page_parts)


def _apply_font(app: QApplication) -> None:
    """应用字体与基准字号。

    坑：`base.qss` 里有全局 `QWidget { font-family; font-size }`，**它会盖过
    setFont()**（Qt 中样式表的字体属性优先级高于 QWidget::setFont）。所以 QSS
    才是主战场；这里设 setFont 是给 QSS 命中不到的原生弹窗（QMenu/QToolTip 的
    某些子部件）兜底，让它们的字号也跟着缩放走。
    """
    register_cjk_fonts()
    family = pick_cjk_family()
    cfg_family = _ui_font_family()
    font = QFont(cfg_family or family)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setPixelSize(theme.px(16))
    app.setFont(font)


def _ui_font_family() -> str:
    """用户在设置页选的字体（空=自动挑中文字体）。读不到配置不报错。"""
    try:
        from bll.config import load_ui_config

        return str(load_ui_config().get("font_family") or "").strip()
    except Exception:  # noqa: BLE001 - 配置模块尚未就绪时不该拖垮启动
        return ""


def apply_app_styles(app: QApplication, *, sync_config: bool = True) -> None:
    """应用级外观：主题 + 字体 + QSS + 调色板。

    `sync_config=True`（启动时）先从 config/ui.yaml 读主题与字号；
    `False` 则沿用**内存里当前的** theme 状态——切换主题时用这个，
    否则刚 `set_mode()` 的值会被配置里的旧值覆盖回去（2026-08-28 截图实测到）。
    """
    if sync_config:
        _sync_theme_from_config()
    _apply_font(app)
    from ui.styles.palette import apply_palette

    apply_palette(app)
    app.setStyleSheet(load_app_stylesheet())


def _sync_theme_from_config() -> None:
    """把 config/ui.yaml 的主题与字号同步进 theme 模块。读不到就用缺省。"""
    try:
        from bll.config import load_ui_config, ui_theme

        cfg = load_ui_config()
    except Exception:  # noqa: BLE001
        return
    # 走 ui_theme 而不是直接读 theme：老机器 ui.yaml 里的 `theme: dark` 是模板抄出来的，
    # 不是人选的（2026-09-24 改版起浅色为缺省，见 bll/config.migrate_ui_config）
    theme.set_mode(ui_theme(cfg))
    theme.set_font_scale(cfg.get("font_scale", 1.0))


def reload_app_styles(app: QApplication | None = None, *, from_config: bool = False) -> None:
    """主题/字号/字体改动后重刷全应用，不用重启。

    调用方式（设置页的标准流程）：
        update_ui_config(theme="light")   # 先落盘
        theme.set_mode("light")           # 再改内存状态
        reload_app_styles()               # 最后重刷

    缺省 `from_config=False`：沿用内存里当前的 theme 状态。若传 True 则重新读配置
    （比如外部改了 ui.yaml 想让界面跟上）。

    **只抛光这一遍**：`app.setStyleSheet()` 自己会把每个活着的控件重抛光、属性选择器跟着重算
    （见文件头）。画出来的东西（logo、头像、图标位图）QSS 管不着，由 `MainWindow.refresh_theme` 重画。
    """
    app = app or QApplication.instance()
    if app is None:
        return
    apply_app_styles(app, sync_config=from_config)


def refresh_style(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    QWidget.update(widget)


def refresh_style_tree(widget: QWidget) -> None:
    """重刷 widget 及其全部后代控件。

    Qt 不会在**祖先**的动态属性变化时自动重刷后代，依赖 ``[prop=x] 后代选择器`` 的样式
    （如核对框的 ``[dragOver=true] #checkDropTitle``）需手动遍历重刷。换主题 / 字号用不着它
    （`app.setStyleSheet` 已经整体抛光过一遍）。
    """
    refresh_style(widget)
    for child in widget.findChildren(QWidget):
        refresh_style(child)


def mark_page_key(page: QWidget, key: str) -> None:
    page.setObjectName("pageRoot")
    page.setProperty("pageKey", key)
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    refresh_style(page)


def set_btn_role(button: QWidget, role: str) -> None:
    button.setProperty("btnRole", role)
    refresh_style(button)


def wire_button_cursors(root: QWidget) -> None:
    """为所有 QPushButton 设置手型光标（QSS 不支持 cursor 属性），顺带把按下的波纹接上。

    波纹那一半（2026-09-26 用户「按键会往里凹，周边会出现回声一样的波澜」）挂在这里而不是另开
    一个入口：40 多处调用点本来就在每页建完控件之后跑一遍，页面一行不用改就都有了。
    接哪些、不接哪些（返回键、侧栏、勾选框）的判据只在 `ui/widgets/press_feedback.py` 一处；
    重复调无害（接过的按钮打了 `pressFx="on"`）。函数内导入是为了不让 loader 反过来依赖 widgets。
    """
    from PySide6.QtWidgets import QPushButton

    for btn in root.findChildren(QPushButton):
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
    from ui.widgets import press_feedback

    press_feedback.attach(root)


def mark_panel(frame: QWidget) -> None:
    frame.setProperty("zjRole", "panel")
    refresh_style(frame)


def mark_card(frame: QWidget) -> None:
    frame.setProperty("zjRole", "card")
    refresh_style(frame)


#: 单列最大宽度。九张表都在 refresh 里调 `resizeColumnsToContents()`，
#: 一条超长内容就能把那一列撑到把别的列全挤出屏幕——2026-08-29 截图实见：
#: 订单页某个项目名把「项目名称」撑到 979px（表宽才 896px），
#: 业务员、日期、数量、面积四列全被推到视区外，横向滑到底才看得见。
#: 封顶之后超长内容按 Qt 默认省略成「…」，列宽仍可手动拖开。
_MAX_COLUMN_W = 320


def mark_table(table: QWidget) -> None:
    table.setProperty("zjRole", "table")
    header = getattr(table, "horizontalHeader", None)
    if callable(header):
        head = header()
        if head is not None:
            head.setMaximumSectionSize(_MAX_COLUMN_W)
    refresh_style(table)
