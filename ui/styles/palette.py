r"""QPalette 兜底：让 QSS 管不到的原生控件也跟着主题走。

**为什么必须有这个文件**（2026-08-27 排查第 14 条对比度问题时定位到的根因）：

`main.py` 里 `app.setStyle("Fusion")` 之后如果不铺 QPalette，Fusion 会用**系统调色板**
画那些 QSS 没显式给 `background-color` 的控件。本机 Windows 应用模式是浅色，
于是 Fusion 画出近白的底；而 `base.qss` 的全局 `QWidget { color: ... }` 又把文字
改成了近白 —— **白字画在白底上，对比度 1.03:1**。

受害的不只是用户点名的词典页 Tab，还有：
| 控件 | 修复前对比度 |
|---|---|
| QTabWidget 标签（词典页「话术库」「归一词典」） | 1.03:1 |
| QMenu（每个输入框的右键菜单） | 1.03:1 |
| QToolTip（如订单页「下车间版」提示） | 1.15:1 |
| QTabWidget 内容区白底板（3 行提示落其上） | 2.37:1 |

对照 `D:\GlassApp\app\main.py:32-46`：那边在 setStyle 之后立刻铺了整套深色 QPalette，
所以没这个病。ERPF 移植外壳时漏掉了这一段。

分工口径：
- **QPalette 是兜底**——保证任何原生控件都不会掉进系统浅色；
- **QSS 是质感**——具体的圆角、边线、hover 态还是靠 `ui/styles/*.qss`。
两者都从 `bll/widgets/theme.py` 的同一份 token 取值，不再出现第三个真值源
（GlassApp 那边是写死的字面量，这里**不照抄**，否则主题切换会对不上）。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette


def build_palette(tokens: dict[str, str]) -> QPalette:
    """按 token 字典造一套完整 QPalette（深浅通用）。"""
    def c(key: str) -> QColor:
        return QColor(tokens[key])

    pal = QPalette()

    # 窗口与面板
    pal.setColor(QPalette.ColorRole.Window, c("bg.app"))
    pal.setColor(QPalette.ColorRole.WindowText, c("text.primary"))
    # 输入类控件的底（QLineEdit/QTextEdit/列表视图等）
    pal.setColor(QPalette.ColorRole.Base, c("bg.input"))
    pal.setColor(QPalette.ColorRole.AlternateBase, c("table.rowAlt"))
    pal.setColor(QPalette.ColorRole.Text, c("text.primary"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, c("text.faint"))
    # 按钮（Fusion 画 QTabBar、QComboBox 箭头等也吃这一组）
    pal.setColor(QPalette.ColorRole.Button, c("bg.panel"))
    pal.setColor(QPalette.ColorRole.ButtonText, c("text.primary"))
    pal.setColor(QPalette.ColorRole.BrightText, c("state.error"))
    # 工具提示——Qt 默认是淡黄底，深色主题下必须显式改
    pal.setColor(QPalette.ColorRole.ToolTipBase, c("tooltip.bg"))
    pal.setColor(QPalette.ColorRole.ToolTipText, c("tooltip.text"))
    # 选中态
    pal.setColor(QPalette.ColorRole.Highlight, c("table.sel"))
    pal.setColor(QPalette.ColorRole.HighlightedText, c("text.primary"))
    # 链接：同一支橙；访问过的压暗一档（四维度并成一支之后 accent.dwg 与 accent.chat 同色，
    # 再用它们两个当 Link / LinkVisited 就分不出访问过没有；那四个维度键 2026-10-05 第五波删了）
    pal.setColor(QPalette.ColorRole.Link, c("accent.primary"))
    pal.setColor(QPalette.ColorRole.LinkVisited, c("accent.primary").darker(135))
    # 立体感边（Fusion 用它画分隔线与凹槽）
    pal.setColor(QPalette.ColorRole.Light, c("border.ctrl"))
    pal.setColor(QPalette.ColorRole.Midlight, c("border.main"))
    pal.setColor(QPalette.ColorRole.Dark, c("bg.app"))
    pal.setColor(QPalette.ColorRole.Mid, c("border.main"))
    pal.setColor(QPalette.ColorRole.Shadow, c("bg.app"))

    # 禁用态：统一压到 hint 级，避免 Fusion 自算出发灰到看不见的颜色
    disabled = QPalette.ColorGroup.Disabled
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        pal.setColor(disabled, role, c("text.hint"))
    pal.setColor(disabled, QPalette.ColorRole.Highlight, c("bg.hover"))
    pal.setColor(disabled, QPalette.ColorRole.HighlightedText, c("text.hint"))

    return pal


def apply_palette(app, tokens: dict[str, str] | None = None) -> None:
    """把当前主题的调色板铺到 QApplication 上。

    必须在 `setStyle("Fusion")` 之后调用；主题切换时重复调用即可。
    """
    from bll.widgets import theme

    app.setPalette(build_palette(tokens if tokens is not None else theme.tokens()))
