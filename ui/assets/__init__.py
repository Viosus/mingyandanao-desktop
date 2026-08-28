"""UI 资产路径。

Logo 有两个变体，**必须按底色选**（VI 铁律：深色底用白字版，浅色底用深字版）：
- `logo.png`       深底白字版（来自 GlassApp 正式版），用于深色主题
- `logo_light.png` 浅底深字版（来自 D:\GlassApp\app\assets\brand\logo_color_vertical.png），
  用于浅色主题——深底版画在白底上「DECISION」几乎看不见（2026-08-28 截图实见）

一律禁拉伸、禁改色。
"""

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent

LOGO_PATH = _ASSETS_DIR / "logo.png"
LOGO_LIGHT_PATH = _ASSETS_DIR / "logo_light.png"


def logo_path(mode: str = "") -> Path:
    """按主题取 logo。mode 省略时读当前主题。找不到浅底版就退回深底版。"""
    if not mode:
        from bll.widgets.theme import current_mode

        mode = current_mode()
    if mode == "light" and LOGO_LIGHT_PATH.is_file():
        return LOGO_LIGHT_PATH
    return LOGO_PATH
