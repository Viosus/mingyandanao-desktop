"""在应用里预览一份本机文件：一律进右半屏那扇预览窗（2026-12-16 用户：「双击任何文件以后默认半屏预览」）。

起头是 2026-12-07 用户第 9 条「整理功能里面需要有文件预览」；2026-12-16 起各页「双击 / 回车 = 预览」都走这里，
进同一扇**不模态**的半屏窗（`ui/widgets/half_preview.py`），再双击别的就在那一扇里换着看。怎么分在
`bll/widgets/preview_kind.py`（看内容不看后缀，网页版同一份判据）：

- PDF：pdfium 渲页（能转能缩能画、停到某页点亮某串字，文件一个字节都不动）；本机没有渲染库交给电脑上的程序；
- 图片：同一个查看器（按 EXIF 摆正）；
- 表格：只读格子（看的是原件，预览不改它；资源页库里的 Excel 照旧双击进 Excel 编辑页，那一支不走这里）；
- Word / 老版 Word / RTF / 文本：看字；一个字都没读出来交给电脑上的程序；
- CAD：交给 CAD 程序（`files_open.open_in_cad`）；别的交给电脑上的程序（`files_open.open_file`）。

`exec_=False`（离屏用例）：照样建窗、装内容、摆到右半边，只是不露面；有要点亮的当场等找字跑完，然后停渲染线程。
读表格与读字的那一步能挪到后台的调用方先在工作线程上调 `prepare(path)`，把结果交给 `prepared=`。
返回中文一句结果（铁律 12：只说做成了什么、没做成的原因）。
"""

from __future__ import annotations

from pathlib import Path


def prepare(path) -> tuple | None:
    """在工作线程上先把要摆的内容读好（`fetch_then(prepare=…)`）：表格回 ("sheet", 格子)，
    看字那一种回 ("word", 全文)，别的回 None（PDF / 图片由查看器自己在线程里渲）。只碰文件、不碰控件。"""
    from bll.widgets import preview_kind as pk

    kind = pk.kind_of(path)
    if kind == pk.SHEET:
        return pk.SHEET, pk.sheets_of(path)
    if kind == pk.WORD:
        return pk.WORD, pk.text_of(path)
    return None


def show_pdf(parent, path, *, name: str = "", page=None, highlight: str = "", rects=(),
             exec_: bool = True, later=None) -> tuple:
    """PDF 进半屏预览窗。返回 (成败, 一句, 点亮那半句)。

    没成（缺渲染库 / 打不开）：一句是原因，窗不为它露面，调用方决定退不退系统程序（`available()` 那句里已经说了「改用系统程序打开」）。
    `exec_=True`：露面，第三格空；找字跑完把那半句交给 `later`（没给就不交）。
    `exec_=False`：不露面，有要点亮的当场等找字跑完、第三格就是那半句，然后停渲染线程。"""
    from ui.widgets.half_preview import preview_window
    from ui.widgets.pdf_viewer import available

    ok, why = available()
    if not ok:
        return False, why, ""
    win = preview_window(parent)
    ok, said = win.show_pdf(path, name=name, page=page, highlight=highlight, rects=rects)
    if not ok:
        if exec_ and not win.isHidden():
            win.present()           # 窗本来就开着：原因写在窗里那一格，人正看着它
        return False, said, ""
    if exec_:
        win.present()
        if later is not None:
            win.on_highlight(later)
        return True, said, win.highlight_note() if win.highlight_done() else ""
    win.present(show=False)
    if highlight:
        win.wait_for_highlight()
    note = win.highlight_note()
    win.shutdown()
    return True, said, note


def show_image(parent, path, *, name: str = "", rects=(), exec_: bool = True) -> tuple:
    """图片进半屏预览窗。返回 (成败, 一句)；读不出如实说、不露空窗。"""
    from ui.widgets.half_preview import preview_window

    p = Path(str(path or ""))
    if not p.is_file():
        return False, f"文件已经不在了：{p}"
    win = preview_window(parent)
    ok, said = win.show_image(p, name=name, rects=rects)
    if ok:
        win.present(show=exec_)
    return ok, said


def show_table(parent, name: str, sheets, *, path: str = "", exec_: bool = True) -> str:
    from ui.widgets.half_preview import preview_window

    win = preview_window(parent)
    said = win.show_table(name, sheets, path=path)
    win.present(show=exec_)
    return said


def show_text(parent, name: str, text: str, *, path: str = "", exec_: bool = True) -> str:
    from ui.widgets.half_preview import preview_window

    win = preview_window(parent)
    said = win.show_text(name, text, path=path)
    win.present(show=exec_)
    return said


def box_handler(host):
    """给文件框（`CheckDropBox.preview_handler`）的那一个：双击一行 / 右键「预览」进半屏预览窗（2026-12-16 起每个文件框都有）。
    `host` 是页面：借它的 `dialog_parent()` 与 `_exec_dialogs`（离屏用例只建不露面）。"""
    def handler(path, name: str = "") -> str:
        parent = host.dialog_parent() if callable(getattr(host, "dialog_parent", None)) else host
        return show_preview(parent, str(path), name=name or Path(str(path)).name,
                            exec_=bool(getattr(host, "_exec_dialogs", True)))

    return handler


def show_preview(parent, path: str, *, name: str = "", exec_: bool = True, prepared=None) -> str:
    """预览 `path`（本机文件）。`name` 是摆给人看的原名（云端取回的那份本机叫哈希名）。返回一句结果。
    `prepared`：`prepare(path)` 在后台读好的那一份（没给就当场读）。"""
    from bll.files_open import open_file, open_in_cad
    from bll.widgets import preview_kind as pk

    path = str(path or "")
    if not path or not Path(path).is_file():
        return "找不到这份文件，没有预览。"
    shown = str(name or "") or Path(path).name
    if isinstance(prepared, tuple) and len(prepared) == 2:
        kind, content = prepared
    else:
        kind, content = pk.kind_of(path), None
    if kind == pk.PDF:
        from ui.widgets.pdf_viewer import available

        ok, why = available()
        if not ok:
            _ok, said = open_file(path)
            return f"{why} {said}".strip()
        ok, said, note = show_pdf(parent, path, name=shown, exec_=exec_)
        return said + note if ok else said
    if kind == pk.IMAGE:
        _ok, said = show_image(parent, path, name=shown, exec_=exec_)
        return said
    if kind == pk.SHEET:
        sheets = content if content is not None else pk.sheets_of(path)
        if not sheets:
            _ok, said = open_file(path)
            return f"{shown} 里没读出格子，已改用电脑上的程序打开。{said}".strip()
        return show_table(parent, shown, sheets, path=path, exec_=exec_)
    if kind == pk.WORD:
        text = content if content is not None else pk.text_of(path)
        if not str(text or "").strip():
            from bll.widgets.viewer_text import docx_empty

            _ok, said = open_file(path)
            return f"{docx_empty(shown)}，已改用电脑上的程序打开。{said}".strip()
        return show_text(parent, shown, text, path=path, exec_=exec_)
    if kind == pk.CAD:
        _ok, said = open_in_cad(path)
        return said
    _ok, said = open_file(path)
    return said
