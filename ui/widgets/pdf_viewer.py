"""应用内 PDF 预览弹窗（接单页「文件」页签 2026-09-04 起；2026-10-12 起里面是 `doc_viewer`，不再走 QtPdf）。

2026-10-12 人性化改动第 4 条：PDF 与图片共用 `ui/widgets/doc_viewer.py` 那一套（撑满、旋转、缩放、画笔）。
渲页与找字由 pdfium（`bll/formats/pdf_render`）做，两份安装包都带着它——**Win7 版从此也有应用内 PDF 预览与点亮**
（原先 Win7 的 PySide2 没有 QtPdf，只能退回系统程序）。这个文件只留老名字与老契约：

- `available() -> (bool, 原因)`：缺渲染库时第二格是「这台机器缺少 PDF 渲染库，改用系统程序打开。」，
  调用方照旧退回系统程序；异常原文只进 stderr（铁律 6）。
- `PdfPreviewDialog(path, parent=None, *, page=None, highlight="")`：`ok / why_not / hits / page_count() /
  current_page() / wait_for_highlight() / highlight_note()`，标题「预览：<名字>」。

**高亮是画在视图上的，绝不碰这份 PDF**（2026-09-20 用户点名：「这个高亮不能修改 pdf，只能是暂时的高亮」）。
找字用 pdfium 的文字页，矩形画在 `DocView` 的页项上，关掉窗口就没了，文件一个字节没动。
**别改成往 PDF 里写注释**：那是在改人家的原始单据，和 `custom_form` 那条「空白表上原有的字一个都不动」
是同一条底线；何况核对看的往往是客户回传的签章件，改一下就说不清了。
`tests/test_pdf_highlight_readonly.py` 全文扫这个文件（含注释）不许出现存盘 / 写注释那几个名字、
预览前后 sha256 相同；`tests/test_win7_shim.py` 要求 `available()` 的降级那句与 stderr 日志都在。

- 中文路径：pdfium 收的是 Python 字符串，没有 cv2.imread 那个坑（铁律 7）。
- 工具栏上那几颗是画出来的图标键，悬停与读屏名**只是名字**（2026-09-28 铁律 12）；界面文字纯文字（铁律 5）。
- 信号一律接绑定方法、不接捕获 self 的 lambda（2026-10-04 W05，F6-5）。
- **找字是在线程里跑的**：窗刚建出来那一刻 `hits` 恒为 0，调用方要在 `exec()` 之后、或 `wait_for_highlight()`
  之后才问 `highlight_note()`——当场读那个 0 会说出一句「没在这份 PDF 里找到」的假话。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QWidget

from ui.widgets.doc_viewer import DocPreviewDialog


def available() -> tuple[bool, str]:
    """这台机器能不能在应用内预览 PDF（有没有 pdfium 那个渲染库）。

    缺库时这句话不是异常情况的提示，是那台机器的常态说辞，更得说人话：**异常原文只进日志**
    （铁律 6；2026-09-12 Win7 排查时扫出来过把英文异常加构建机路径印给用户那一处）。
    """
    try:
        from bll.formats import pdf_render

        return pdf_render.available()
    except Exception as exc:  # noqa: BLE001 - 渲染库本身坏了也走降级，不让预览把页面带崩
        import sys

        print(f"[pdf_viewer] PDF 渲染库不可用，走降级路径：{exc!r}", file=sys.stderr, flush=True)
        return False, "这台机器缺少 PDF 渲染库，改用系统程序打开。"


class PdfPreviewDialog(DocPreviewDialog):
    """翻页 + 旋转 + 缩放 + 画笔的 PDF 预览。`ok` 为 False 时 `why_not` 里是中文原因。"""

    def __init__(self, path: str | Path, parent: QWidget | None = None, *,
                 page: int | None = None, highlight: str = "", rects=()) -> None:
        """`highlight` 是要在页上点亮的那串字（玻璃编号、单号这类），只在 `page` 那一页上找
        （没给页就每一页都找）；找到几处记在 `hits`，找不到不是错误、`highlight_note()` 如实说。
        `rects`：在 `page` 那一页上直接点亮的几块（点；核对页图纸逐处比对那一条，2026-12-14），不用找字。"""
        self._path_given = Path(str(path))
        self._highlight = str(highlight or "").strip()
        self._hl_page = int(page) if page is not None else None
        self.ok = False
        self.why_not = ""
        super().__init__(parent, title=f"预览：{self._path_given.name}")
        ok, why = available()
        if ok:
            ok, why = self.show_pdf(self._path_given, page=page, highlight=self._highlight, rects=rects)
        self.ok = bool(ok)
        self.why_not = "" if ok else (why or "这份 PDF 打不开。")
        if not self.ok:
            self.viewer._hint.setText(self.why_not)         # noqa: SLF001 - 结果那一格

    # ------------------------------------------------------------ 点亮

    @property
    def hits(self) -> int:
        """点亮了几处。0 = 那串字在这份 PDF 里没找到（要如实说，别让人以为点亮过）。"""
        return int(self.viewer.hits)

    def wait_for_highlight(self, ms: int = 2000) -> int:
        """等找字出结果（**只给不 exec 的调用方用**：离屏用例、先读数再决定说什么）。

        正常走 `exec()` 的那条路不必调它——模态循环一转结果自然就到了。
        """
        if not self._highlight or not self.ok:
            return self.hits
        return self.viewer.wait_for_highlight(ms)

    def highlight_note(self) -> str:
        """给调用方接在提示条后面的那半句（没有要说的就返回空串）。"""
        if not self._highlight or not self.ok:
            return ""
        # 只说这一下做成了什么（2026-09-28 铁律 12：不接「位置要你自己看一眼」这类下一步）；
        # 2026-10-15 用户：界面上不留提醒——「没有改这份 PDF」那半句也删了（高亮照旧只画在视图上）
        # 那几句在 bll/widgets/viewer_text.highlight_said（网页版预览窗同一份）
        from bll.widgets.viewer_text import highlight_said

        return highlight_said(self._highlight, self.hits, self.viewer.highlight_done())
