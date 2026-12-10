"""公司 logo（PNG）：侧栏顶上那一枚（2026-09-25 用户拍板「放回侧栏顶上」）。

来历：改版前 logo 摆在顶部阶段条最左（`make_brand_logo(max_width=40)`，QLabel + 缩好的 QPixmap）；
2026-09-24 阶段条退休，侧栏顶上换成了一枚 QPainter 画的眼睛标，logo 从此哪儿都不显示——
设计稿把它列为要问用户的开放问题，P9 验收（doc 23「待确认」第 1 条）问了，用户选了放回侧栏顶上、
替掉那枚眼睛标。老的 `make_brand_logo` / `refresh_logo` 没有调用方了，连同那枚眼睛标一起删掉。

几条口径：
- **VI：按底色选版、禁拉伸、禁改色、禁裁切**（`ui/assets/__init__.py`）。所以这里只做一件事：
  把当前主题那一版**等比**缩进给它的格子里（`fit_into`），格子里居中，多出来的地方留空。
- **先按设备像素缩好一张、再 1:1 画上去**：原图 720～1200 像素宽，侧栏里只有 50～70 像素，
  要缩 15～25 倍。直接 `drawImage(目标矩形, 原图)` 走的是双线性采样，缩这么多会漏掉笔画、
  「DECISION」几个字母发毛（2026-09-25 复核实测，比老的那张预先缩好的 QPixmap 还糙）；
  `QImage.scaled(..., SmoothTransformation)` 是按面积平均的，缩得干净。缩的尺寸按
  `devicePixelRatioF()` 算、再 `setDevicePixelRatio`，所以高分屏上也是满分辨率、不发糊。
  缩好的那张按（哪一版、多大、几倍屏）缓存，换主题 / 换字号 / 拖到另一块屏都会换键。
- **颜色版本画的那一刻现取主题**（`logo_path()` 每次都问），同 `arrow_marks` / `line_icons` 那条：
  缓存下来的东西不会跟着主题变。深浅两版宽高比不一样，换主题要重新 `fit_into`
  （侧栏的 `refresh_theme` 做了）。
- 图片读不出来（文件被删了）什么都不画、记一行日志，不拦界面。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.assets import logo_path
from ui.widgets.tips import data_tip

#: 悬停与读屏里说的是谁家的 logo
COMPANY_NAME = "上海明之言玻璃技术有限公司"

#: 图读不出来时按这个宽高比留位置（只影响留多大，不影响画什么——读不出就什么都不画）
_FALLBACK_ASPECT = 2.0

#: 缩好的图最多留几张（深浅两版 × 展开 / 图标轨，再留点余量）
_SCALED_KEEP = 6


def fitted_size(aspect: float, max_w: float, max_h: float) -> tuple[float, float]:
    """宽高比为 aspect 的图，等比缩进 max_w × max_h 里有多大（顶到哪一边算哪一边）。"""
    aspect = aspect if aspect > 0 else _FALLBACK_ASPECT
    w = float(max_w)
    h = w / aspect
    if h > max_h:
        h = float(max_h)
        w = h * aspect
    return w, h


class BrandLogo(QWidget):
    """按当前主题画公司 logo：`fit_into(宽上限, 高上限)` 定大小，等比、不拉伸。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("brandLogo")
        data_tip(self, COMPANY_NAME)            # 悬停是这枚 logo 的名字（公司名）；读屏名多「标志」二字、两句不等，按数据登记
        self.setAccessibleName(f"{COMPANY_NAME} 标志")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._images: dict = {}
        self._scaled: dict = {}

    def aspect(self) -> float:
        """当前主题那一版的宽高比。"""
        img = self._image()
        if img.isNull() or img.height() <= 0:
            return _FALLBACK_ASPECT
        return img.width() / float(img.height())

    def fit_into(self, max_w: int, max_h: int) -> None:
        """等比缩进上限里，控件就定成缩出来那么大。"""
        w, h = fitted_size(self.aspect(), max(1, int(max_w)), max(1, int(max_h)))
        self.setFixedSize(QSize(max(1, round(w)), max(1, round(h))))
        self.update()

    def target_rect(self) -> QRectF:
        """图实际画在哪：控件里等比、居中（控件被谁拉成别的比例也不会把图拉变形）。"""
        box = QRectF(self.rect())
        w, h = fitted_size(self.aspect(), box.width(), box.height())
        return QRectF(box.x() + (box.width() - w) / 2.0, box.y() + (box.height() - h) / 2.0, w, h)

    def image_path(self) -> str:
        """现在画的是哪一张（测试与排查用）。"""
        return str(logo_path())

    def _image(self) -> QImage:
        path = self.image_path()
        if path not in self._images:
            img = QImage(path)
            if img.isNull():
                print(f"[brand_logo] 读不出 logo：{path}", file=sys.stderr, flush=True)
            self._images[path] = img
        return self._images[path]

    def scaled_image(self, dpr: float = 0.0) -> QImage:
        """按设备像素缩好的那一张（空图 = 原图读不出来）。测试拿它当「应该画成什么样」的参照。"""
        img = self._image()
        if img.isNull():
            return img
        dpr = float(dpr or self.devicePixelRatioF() or 1.0)
        r = self.target_rect()
        size = (max(1, round(r.width() * dpr)), max(1, round(r.height() * dpr)))
        key = (self.image_path(), size, dpr)
        got = self._scaled.get(key)
        if got is None:
            got = img.scaled(size[0], size[1], Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            got.setDevicePixelRatio(dpr)
            if len(self._scaled) >= _SCALED_KEEP:
                self._scaled.clear()
            self._scaled[key] = got
        return got

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        scaled = self.scaled_image()
        if scaled.isNull():
            return
        painter = QPainter(self)
        try:
            # 已经缩好了，1:1 画上去（按逻辑坐标摆位，设备像素由 devicePixelRatio 对齐）
            painter.drawImage(self.target_rect().topLeft(), scaled)
        finally:
            painter.end()
