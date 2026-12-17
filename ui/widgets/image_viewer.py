"""图片查看器的兼容层（用户反馈 v0.4 第 6 条起就叫这个名字；2026-10-12 起里面是 `doc_viewer`）。

2026-10-12 人性化改动第 4 条：PDF 与图片共用 `ui/widgets/doc_viewer.DocViewer`（撑满、旋转、缩放、画笔）。
这里只留下老名字与老契约，调用方一行不用改：

- `ImageViewer(parent=None, *, allow_fullscreen=True)`：`set_pixmap / clear / has_image / view() / show_fullscreen`，
  `view()` 上有 `zoom_by / zoom / fit / reset_actual`（`tests/test_v04_pages.py`、整理页逐格核对窗那扇里的原图）。
  工具条缺省是 旋转 / 缩放 / 画笔（+ 全屏查看），整理页按需传 `tools=`。
- 弹窗看图的 `show_image_dialog` 2026-12-16 删了：各处双击预览改进右半屏那扇不模态的预览窗（`ui/widgets/half_preview.py`，
  用户「双击任何文件以后默认半屏预览」）；「文件已经不在了：…」「读不出 X 的图像内容…」「已预览 X」三句照旧在那边说。

老毛病（留档）：原先 `set_pixmap` 在控件还是 98×28 时就 `fitInView` 了、之后不再重算，4000×3000 的图开出来 0.008×；
现在 fit 粘着、`showEvent` / `resizeEvent` 重算（`doc_viewer.DocView`）。全屏那条走同一个 `DocPreviewDialog`，用完就收
（Win7 版不收的话每次全屏都留一份整图，F9-12）。
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ui.widgets.doc_viewer import DocPreviewDialog, DocViewer


class ImageViewer(DocViewer):
    """带工具条的图片查看器：旋转 / 缩放 / 画笔 / 全屏查看。"""

    def __init__(self, parent: QWidget | None = None, *, allow_fullscreen: bool = True,
                 tools=("rotate", "zoom", "pen")) -> None:
        super().__init__(parent, tools=tools, fullscreen=allow_fullscreen)
        self.fullscreen_requested.connect(self.show_fullscreen)

    def show_fullscreen(self) -> None:
        """全屏对话框（最大化），里面还是同一套查看器。空图不弹。"""
        pix = self.pixmap()
        if pix is None or pix.isNull():
            return
        dlg = DocPreviewDialog(self.window(), title="预览：图片")
        dlg.show_pixmap(pix, path=self.path())
        try:
            dlg.exec()
        finally:
            _dispose(dlg)


def _dispose(dlg) -> None:
    """把用完的预览窗交给 Qt 收；exec 期间已经被 Qt 收掉的不报错（PySide2 实见）。"""
    try:
        dlg.shutdown()
        dlg.deleteLater()
    except RuntimeError:
        pass
