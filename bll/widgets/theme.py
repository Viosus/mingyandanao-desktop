"""设计 Token（颜色常量供 Python 侧 QColor 等使用；视觉样式见 ui/styles/base.qss）。

口径：完全沿用 GlassApp 正式版"工控绿黑"风（2026-08-26 拍板，不用 VI 三蓝）。
结构复制自 D:\\GlassApp正式版\\bll\\widgets\\theme.py，维度键改为 ERPF 四维度：
    order(订单)=绿 / check(核对)=橙 / chat(对话)=青 / dwg(图纸)=紫。
落在 ``bll.widgets`` 而非 ``ui``：bll 层（导出、报告渲染）也要取色，
若 Token 留在 ``ui`` 会形成 ``bll → ui`` 的反向依赖。
"""

from dataclasses import dataclass

ACCENT = {"order": "#27c06b", "check": "#F19134", "chat": "#53B2CF", "dwg": "#845EED"}


@dataclass(frozen=True)
class Theme:
    bg_app: str = "#05070c"
    bg_panel: str = "#0e131d"
    bg_card: str = "#111726"
    bg_input: str = "#0a0f18"
    border_main: str = "#232c3c"
    border_ctrl: str = "#2a3344"
    text_primary: str = "#e8edf4"
    text_secondary: str = "#aab4c5"
    text_hint: str = "#8b94a6"
    text_faint: str = "#5b6577"

    brand_green: str = "#27c06b"
    header_green: str = "#53E7A6"
    blue: str = "#1f6feb"
    alarm_red: str = "#d83a3a"

    theme_order: str = ACCENT["order"]
    theme_check: str = ACCENT["check"]
    theme_chat: str = ACCENT["chat"]
    theme_dwg: str = ACCENT["dwg"]

    pass_list: str = "#22d3ee"
    fail_list: str = "#ff6b8a"
    pass_badge: str = "#34c98a"

    sider_width: int = 72
    header_height: int = 48
    footer_height: int = 36


T = Theme()

THEME_KEYS = {
    "order": T.theme_order,
    "check": T.theme_check,
    "chat": T.theme_chat,
    "dwg": T.theme_dwg,
}
