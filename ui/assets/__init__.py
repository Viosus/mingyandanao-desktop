"""UI 资产路径。

公司 logo **必须按底色选**（VI 铁律：深色底用白字版，浅色底用深字版），一律禁拉伸、禁改色、禁裁切：
- `logo_light.png` 浅底深字版（来自 D:\\GlassApp\\app\\assets\\brand\\logo_color_vertical.png，
  带「上海明之言玻璃技术有限公司」），用于浅色主题（缺省）；
- `logo_dark.png`  深底白字版（来自 D:\\GlassApp\\app\\assets\\brand\\logo_dark_en.png，
  「DECISION」是白字），用于深色主题——2026-09-25 补进来的；
- `logo.png`       老的那一张（来自 GlassApp 正式版）。**它的「DECISION」其实是深字**（像素实测 RGB 52,43,44），
  原先这里把它当「深底白字版」给深色主题用，深色底上那几个字几乎看不见。现在不再按主题取它，只当兜底。

2026-09-25 用户拍板把公司 logo 放回侧栏顶上（改版后它一度哪儿都不显示），画它的是
`ui/widgets/brand_logo.BrandLogo`。
"""

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent

#: 应用图标（2026-11-23，`tools/make_app_icon.py` 照 logo 里那只眼睛画的，ICO 里 16～256 十档）：
#: `main.py` 给 QApplication 设成窗口图标（主窗口、单独的页面窗、对话框、任务栏都取它），`ERPF.spec` 嵌进 exe，
#: `installer/erpf.iss` 当安装包与「应用和功能」那一行的图标
APP_ICON_PATH = _ASSETS_DIR / "app_icon.ico"

LOGO_PATH = _ASSETS_DIR / "logo.png"
LOGO_LIGHT_PATH = _ASSETS_DIR / "logo_light.png"
LOGO_DARK_PATH = _ASSETS_DIR / "logo_dark.png"


def logo_path(mode: str = "") -> Path:
    """按主题取 logo。mode 省略时读当前主题。深色取白字版、其余取深字版；找不到才退回老的那一张。"""
    if not mode:
        from bll.widgets.theme import current_mode

        mode = current_mode()
    if mode == "dark" and LOGO_DARK_PATH.is_file():
        return LOGO_DARK_PATH
    if mode != "dark" and LOGO_LIGHT_PATH.is_file():
        return LOGO_LIGHT_PATH
    return LOGO_PATH
