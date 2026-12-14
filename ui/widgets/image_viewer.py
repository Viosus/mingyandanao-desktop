"""图片查看器的兼容层（用户反馈 v0.4 第 6 条起就叫这个名字；2026-10-12 起里面是 `doc_viewer`）。

2026-10-12 人性化改动第 4 条：PDF 与图片共用 `ui/widgets/doc_viewer.DocViewer`（撑满、旋转、缩放、画笔）。
这里只留下老名字与老契约，调用方一行不用改：

- `ImageViewer(parent=None, *, allow_fullscreen=True)`：`set_pixmap / clear / has_image / view() / show_fullscreen`，
  `view()` 上有 `zoom_by / zoom / fit / reset_actual`（`tests/test_v04_pages.py`、整理页逐格核对窗那扇里的原图）。
  工具条缺省是 旋转 / 缩放 / 画笔（+ 全屏查看），整理页按需传 `tools=`。
- `show_image_dialog(parent, path, *, title="", exec_=True) -> (成败, 中文说明)`：
  「文件已经不在了：…」「读不出 X 的图像内容…」「已预览 X」三句照旧；窗改成最大化的 `DocPreviewDialog`。

老毛病（留档）：原先 `set_pixmap` 在控件还是 98×28 时就 `fitInView` 了、之后不再重算，4000×3000 的图开出来 0.008×；
现在 fit 粘着、`showEvent` / `resizeEvent` 重算（`doc_viewer.DocView`）。全屏那条走同一个 `DocPreviewDialog`，用完就收
（Win7 版不收的话每次全屏都留一份整图，F9-12）。
"""

from __future__ import annotations

from pathlib import Path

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


def show_image_dialog(parent: QWidget | None, path, *, title: str = "",
                      exec_: bool = True, rects=()) -> tuple[bool, str]:
    """把一张图片文件在弹窗里打开（接单页「文件」页签 2026-09-04 起；核对页双击图片的发现 2026-10-12 起）。

    返回 (是否打开成功, 中文说明)。读不出来如实说，不弹空窗。
    QImageReader 走 QString 路径，中文路径没问题（铁律 7）；按 EXIF 摆正。`exec_=False` 给测试用。
    `rects`：要点亮的几块 [(x, y, 宽, 高)]（摆正之后的像素；核对页图纸逐处比对那一条，2026-12-14），只画在视图上。
    """
    p = Path(str(path or ""))
    dlg = DocPreviewDialog(parent, title=title or f"预览：{p.name}")
    ok, said = dlg.show_image(p, rects=rects)           # 「文件已经不在了：」「读不出 X 的图像内容…」都由它说
    if not ok:
        _dispose(dlg)
        return False, said
    try:
        if exec_:
            dlg.exec()
    finally:
        # 用完就收（2026-10-04 W05，F6-5）：原先窗挂在页面下面从不删，每看一张 4000×3000 的照片
        # 就留下约 48 MB 的整图不还，看二三十张就是上 GB
        _dispose(dlg)
    return True, f"已预览 {p.name}"


def _dispose(dlg) -> None:
    """把用完的预览窗交给 Qt 收；exec 期间已经被 Qt 收掉的不报错（PySide2 实见）。"""
    try:
        dlg.shutdown()
        dlg.deleteLater()
    except RuntimeError:
        pass
