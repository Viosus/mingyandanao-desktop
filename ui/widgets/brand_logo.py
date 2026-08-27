"""品牌 Logo（PNG）。复制自 D:\\GlassApp正式版\\ui\\widgets\\brand_logo.py。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from ui.assets import LOGO_PATH


def make_brand_logo(
    parent: QWidget | None = None,
    *,
    object_name: str = "navLogoImg",
    max_width: int | None = 64,
    height: int | None = None,
) -> QLabel:
    lbl = QLabel(parent)
    lbl.setObjectName(object_name)
    pix = QPixmap(str(LOGO_PATH))
    if not pix.isNull():
        if max_width is not None:
            scaled = pix.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)
        else:
            scaled = pix.scaledToHeight(height or 34, Qt.TransformationMode.SmoothTransformation)
        lbl.setPixmap(scaled)
    return lbl
