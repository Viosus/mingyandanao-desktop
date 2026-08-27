"""烘焙/绘制用中文字体：优先系统已装族，必要时从 Windows Fonts 注册。

与 ``theme`` 同理落在 ``bll.widgets``：图表控件在链路第 6 步离屏烘焙时要取字体，
放在 ``ui`` 会造成 ``bll → ui`` 反向依赖。
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

_CJK_FAMILIES = (
    "Microsoft YaHei",
    "Microsoft YaHei UI",
    "Noto Sans SC",
    "Noto Sans CJK SC",
    "PingFang SC",
    "SimHei",
    "SimSun",
    "黑体",
    "宋体",
)

_FONT_FILES = (
    "msyh.ttc",
    "msyhbd.ttc",
    "simhei.ttf",
    "simsun.ttc",
)

_picked: str | None = None


def _windows_fonts_dir() -> Path | None:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if not windir:
        return None
    path = Path(windir) / "Fonts"
    return path if path.is_dir() else None


def register_cjk_fonts() -> list[str]:
    fonts_dir = _windows_fonts_dir()
    if fonts_dir is None:
        return []
    loaded: list[str] = []
    for name in _FONT_FILES:
        path = fonts_dir / name
        if not path.is_file():
            continue
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid < 0:
            continue
        for fam in QFontDatabase.applicationFontFamilies(fid):
            if fam and fam not in loaded:
                loaded.append(fam)
    return loaded


def pick_cjk_family() -> str:
    global _picked
    if _picked and _picked in set(QFontDatabase.families()):
        return _picked
    available = set(QFontDatabase.families())
    if not available:
        register_cjk_fonts()
        available = set(QFontDatabase.families())
    for fam in _CJK_FAMILIES:
        if fam in available:
            _picked = fam
            return fam
    registered = register_cjk_fonts()
    available = set(QFontDatabase.families())
    for fam in list(registered) + list(_CJK_FAMILIES):
        if fam in available:
            _picked = fam
            return fam
    _picked = _CJK_FAMILIES[0]
    return _picked


def cjk_font(pixel_size: int = 11, *, bold: bool = False) -> QFont:
    family = pick_cjk_family()
    font = QFont(family)
    font.setFamilies([family, *_CJK_FAMILIES])
    font.setPixelSize(pixel_size)
    font.setBold(bold)
    return font
