"""在应用里预览一份本机文件（2026-12-07 用户第 9 条：「整理功能里面需要有文件预览」）。

整理页框里的文件（双击一行、右键「预览」）、「转出来的文件」右键「预览」走这里；怎么分在 `bll/widgets/preview_kind.py`
（看内容不看后缀，网页版同一份判据）：

- PDF：`ui/widgets/pdf_viewer.PdfPreviewDialog`（pdfium 渲页，能转能缩能画，文件一个字节都不动）；本机没有 pdfium 交给电脑上的程序；
- 图片：`ui/widgets/image_viewer.show_image_dialog`；
- 表格：只读格子 `ui/widgets/table_preview_dialog.py`（框里那一份是要转的原件，预览不改它）；
- Word / 老版 Word / RTF / 文本：看字 `ui/widgets/text_preview_dialog.py`；一个字都没读出来交给电脑上的程序；
- CAD：交给 CAD 程序（`files_open.open_in_cad`）；别的交给电脑上的程序（`files_open.open_file`）。

预览窗用完一律收掉（`activity/file_fetch.dispose`；PDF 那扇窗先 `shutdown` 渲染线程）。`exec_=False`（离屏用例）只建不弹。
返回中文一句结果（铁律 12：只说做成了什么、没做成的原因）。
"""

from __future__ import annotations

from pathlib import Path


def show_preview(parent, path: str, *, name: str = "", exec_: bool = True) -> str:
    """预览 `path`（本机文件）。`name` 是摆给人看的原名（云端取回的那份本机叫哈希名）。返回一句结果。"""
    from activity.file_fetch import dispose
    from bll.files_open import open_file, open_in_cad
    from bll.widgets import preview_kind as pk

    path = str(path or "")
    if not path or not Path(path).is_file():
        return "找不到这份文件，没有预览。"
    shown = str(name or "") or Path(path).name
    kind = pk.kind_of(path)
    if kind == pk.PDF:
        from ui.widgets.pdf_viewer import PdfPreviewDialog, available

        ok, why = available()
        if not ok:
            _ok, said = open_file(path)
            return f"{why} {said}".strip()
        dlg = PdfPreviewDialog(path, parent)
        said = f"已预览 {shown}" if dlg.ok else dlg.why_not
        try:
            if exec_:
                dlg.exec()
        finally:
            dlg.shutdown()
            dispose(dlg)
        return said
    if kind == pk.IMAGE:
        from ui.widgets.image_viewer import show_image_dialog

        _ok, said = show_image_dialog(parent, path, title=shown, exec_=exec_)
        return said
    if kind == pk.SHEET:
        sheets = pk.sheets_of(path)
        if not sheets:
            _ok, said = open_file(path)
            return f"{shown} 里没读出格子，已改用电脑上的程序打开。{said}".strip()
        from ui.widgets.table_preview_dialog import TablePreviewDialog

        dlg = TablePreviewDialog(shown, sheets, path=path, parent=parent)
        try:
            if exec_:
                dlg.exec()
        finally:
            dispose(dlg)
        return f"已预览 {shown}"
    if kind == pk.WORD:
        text = pk.text_of(path)
        if not text.strip():
            from bll.widgets.viewer_text import docx_empty

            _ok, said = open_file(path)
            return f"{docx_empty(shown)}，已改用电脑上的程序打开。{said}".strip()
        from ui.widgets.text_preview_dialog import TextPreviewDialog

        dlg = TextPreviewDialog(shown, text, path=path, parent=parent)
        try:
            if exec_:
                dlg.exec()
        finally:
            dispose(dlg)
        return f"已预览 {shown}"
    if kind == pk.CAD:
        _ok, said = open_in_cad(path)
        return said
    _ok, said = open_file(path)
    return said
