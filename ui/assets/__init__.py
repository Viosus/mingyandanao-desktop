"""UI 资产路径（logo 来自 GlassApp 正式版；深色底可用，禁拉伸/改色）。"""

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent

LOGO_PATH = _ASSETS_DIR / "logo.png"
