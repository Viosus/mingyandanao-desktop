"""转换之前先看一眼 PDF 正不正，人确认方向再转（2026-09-18 用户拍板）。

用户原话：「很简单，pdf 在转换前给用户一个自动预览弹窗，让用户确定旋转就行。」
起因是他报「pdf 有些时候如果没有旋转过就读不出来了」——现在的土办法是自己到看图软件里
转一下再另存，这扇窗就是把那个动作搬进应用里。

**只管方向，不管别的**：这一步问的是「这页正没正」，不是「内容对不对」，所以预览图
按最长边缩到千把像素就够（看得清方向即可），字看不清不要紧。
按下确定之后由 `bll/formats/pdf_rotate.rotated_copy` 把角度真正写进一份副本，
下游四条路（抽文字 / 划表 / 渲染 / 整份直发给模型）看到的是同一份摆正了的文件。

转 / 翻页那四颗 2026-09-26 起是画出来的图标键，界面文字本身仍是纯文字（铁律 5）。
2026-09-28 铁律 12：窗里只剩问题 + 文件名、预览、已转几度；图标键的悬停与读屏名就是名字本身
（「向左转 90 度」「上一页」），不接说明；翻页键灰着就是灰着，不说「已经是第一页了」。
所有算法都在 `bll/formats/pdf_rotate.py`，这里只摆控件。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from bll.formats import pdf_rotate
from ui.widgets.line_icons import IconButton

#: 预览区最小高度（像素）。矮了看不出横竖，人就没法判断
_VIEW_MIN_H = 380
#: 记着最近几张渲好的预览（页 × 角度）。一张约 5 MB，翻页来回转几下够用，不一路攒着
_RENDER_KEEP = 6


class PdfRotateDialog(QDialog):
    """一份 PDF 的方向确认窗。`turn()` 返回人选的顺时针角度（0 / 90 / 180 / 270）。

    多份文件时由调用方一份一份弹，`index` / `total` 只用来在标题里写「第几份」
    ——**别在一扇窗里塞几份**：人分不清自己正在给哪一份定方向，定错了不会有人发现。
    """

    def __init__(self, path: str | Path, *, index: int = 1, total: int = 1,
                 display_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = Path(str(path))
        self._turn = 0
        self._page = 1
        self._pages = max(1, pdf_rotate.page_count(self._path))
        #: (页, 角度) -> (QPixmap | None, 渲出来没有, 说明)，见 `_rendered`；按用过的先后排
        self._renders: dict = {}
        #: 预览区此刻摆着的那一份（含渲不出来的那一份），改大小只把它重新缩一下
        self._shown = None
        shown = display_name or self._path.name

        self.setWindowTitle("确认方向" + (f"（第 {index} 份 / 共 {total} 份）"
                                           if total > 1 else ""))
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)

        # 只留问题 + 对象名（2026-09-28 铁律 12；原先后面接着「歪着的转正了再转格式——方向不对，
        # 模型多半认不出上面的字」那句说明）
        head = QLabel(f"{shown}：方向对吗？")
        head.setObjectName("pdfRotateQuestion")
        head.setWordWrap(True)
        box.addWidget(head)

        self._view = QLabel()
        self._view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._view.setMinimumHeight(_VIEW_MIN_H)
        self._view.setObjectName("pdfRotatePreview")
        box.addWidget(self._view, 1)

        # 已转几度、预览渲不出来的原因——数据与结果，objectName 给提示护栏认
        self._note = QLabel("")
        self._note.setObjectName("pdfRotateNote")
        self._note.setWordWrap(True)
        box.addWidget(self._note)

        row = QHBoxLayout()
        # 转 / 翻页四颗 2026-09-26 起是图标键（左右转的圈箭头、左右折线）；悬停与读屏名就是名字
        # （IconButton 只给 label 时两样都是它）。「按这个方向转」「取消」两颗带字（对话框的确定 / 取消）
        self._left = IconButton("rotate-left", label="向左转 90 度")
        self._right = IconButton("rotate-right", label="向右转 90 度")
        self._left.clicked.connect(lambda: self._add_turn(-90))
        self._right.clicked.connect(lambda: self._add_turn(90))
        row.addWidget(self._left)
        row.addWidget(self._right)
        row.addStretch(1)
        self._prev = IconButton("chevron-left", label="上一页")
        self._next = IconButton("chevron-right", label="下一页")
        self._prev.clicked.connect(lambda: self._go_page(-1))
        self._next.clicked.connect(lambda: self._go_page(1))
        # 一页的文件不摆翻页键（摆了也点不动，白占地方）
        for btn in (self._prev, self._next):
            btn.setVisible(self._pages > 1)
            row.addWidget(btn)
        box.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("按这个方向转")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

        try:
            from ui.styles.loader import wire_button_cursors

            wire_button_cursors(self)
        except Exception:      # noqa: BLE001 - 样式挂不上不该拦住这扇窗
            pass
        self._refresh()

    # ---- 对外 ----

    def turn(self) -> int:
        """人选的顺时针角度（0 / 90 / 180 / 270）。"""
        return self._turn % 360

    # ---- 内部 ----

    def _add_turn(self, deg: int) -> None:
        self._turn = (self._turn + deg) % 360
        self._refresh()

    def _go_page(self, step: int) -> None:
        self._page = max(1, min(self._pages, self._page + step))
        self._refresh()

    def _rendered(self) -> tuple:
        """这一页、这个角度渲出来的图与说明 `(QPixmap | None, png 渲出来没有, 说明)`。

        按 (页, 角度) 记着（2026-10-04）：原先改一下窗口大小就把这一页从 PDF 重新渲一遍
        （pdfium 渲染 + PNG 编码再解码，一次 70～80 ms，拖一下窗边十几次就是一秒多），
        现在只有换页、换角度才渲，改大小只把记着的那张重新缩一下。只记最近几张——一页一张
        千把像素的图约 5 MB，翻几十页不能一路攒着。"""
        key = (self._page, self._turn % 360)
        hit = self._renders.pop(key, None)
        if hit is None:
            png, said = pdf_rotate.preview_png(self._path, page_no=self._page, turn=self._turn)
            pix = None
            if png:
                pix = QPixmap()
                pix.loadFromData(png, "PNG")
            hit = (pix, bool(png), said)
            if not png:
                # 渲不出来的不记：多半是文件一时被同步盘 / 杀毒占着，换页回来或转一圈要能重试
                return hit
        self._renders[key] = hit                       # 放回最后 = 最近用过
        while len(self._renders) > _RENDER_KEEP:
            self._renders.pop(next(iter(self._renders)))
        return hit

    def _refresh(self) -> None:
        self._shown = self._rendered()
        pix, rendered, said = self._shown
        self._show_pixmap(pix, rendered, said)
        turned = f"已转 {self._turn} 度" if self._turn else "没转"
        self._note.setText("　".join(t for t in ((said if rendered else ""), turned) if t))
        # 翻页键灰着就是灰着，悬停仍是名字本身（2026-09-28 铁律 12，原先置灰时换成「为什么点不动」）
        self._prev.setEnabled(self._page > 1)
        self._next.setEnabled(self._page < self._pages)

    def _show_pixmap(self, pix, rendered: bool, said: str) -> None:
        """把记着的那张按预览区现在的大小缩进去（改大小只走这一步，不重渲）。"""
        if rendered:
            if pix is not None and not pix.isNull():
                self._view.setPixmap(pix.scaled(
                    self._view.width() or 520, self._view.height() or _VIEW_MIN_H,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
            else:
                self._view.setText("预览图显示不出来。")
        else:
            # **渲不出来也要让人能往下走**：说清为什么，按确定就按原方向转
            self._view.setText(said or "这一页渲染不出来。")

    def resizeEvent(self, event):      # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        if self._shown is None:
            if self.isVisible():               # 关掉之后（done 已放掉预览）藏着改大小不重渲
                self._refresh()
            return
        self._show_pixmap(*self._shown)       # 渲不出来的那一份也只摆说明，不重渲

    def done(self, r):                         # noqa: D401 - Qt 命名
        # 确定 / 取消 / Esc 都走这里。调用方读完 turn() 未必把窗删掉（窗挂在页面上活到页面没了），
        # 记着的那几张整页预览（一张几 MB）在这儿就放掉；turn() 只读角度，不受影响。
        self._renders.clear()
        self._shown = None
        super().done(r)
