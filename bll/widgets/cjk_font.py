"""烘焙/绘制用中文字体：优先系统已装族，必要时从 Windows Fonts 注册。

与 ``theme`` 同理落在 ``bll.widgets``：图表控件在链路第 6 步离屏烘焙时要取字体，
放在 ``ui`` 会造成 ``bll → ui`` 反向依赖。

现在只有样式加载（``ui/styles/loader.py``）在用：``pick_cjk_family`` / ``register_cjk_fonts``。
直接造一个 ``QFont`` 的 ``cjk_font()`` 一处都没人调，2026-10-04 卡顿与瘦身第五波合并删了。
"""

from __future__ import annotations

from PySide6.QtGui import QFontDatabase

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


def register_cjk_fonts() -> list[str]:
    from bll.fonts import windows_fonts_dir

    fonts_dir = windows_fonts_dir()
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
