"""预览窗用例共用的查法（2026-10-12 文件预览；口径同 `tests/probes_shell.py`：只给测试看的东西不长在界面类上）。

`ui/widgets/doc_viewer.py` 的 `DocView` / `DocViewer` 只留程序自己会调的公开方法（`tests/test_no_dead_code.py` 钉着）；
用例要看的那几样私有状态从这里取，名字照原意起，第一个参数是那个对象。
这份要在 Win7 那套（Python 3.8 + PySide2，经 `packaging/win7` 的垫片）上照样能跑：不写 3.9+ 的语法。
"""

from __future__ import annotations


# ---------------------------------------------------------------- DocView

def fit_mode(view):
    """粘着的 fit 模式："page" / "width" / None。"""
    return view._fit_mode                                                # noqa: SLF001


def pen_mode(view) -> bool:
    return bool(view._pen_on)                                            # noqa: SLF001


def pen_color(view):
    from PySide6.QtGui import QColor

    return QColor(view._pen_color)                                       # noqa: SLF001


def mark_count(view) -> int:
    """全部页上画了几笔。"""
    return sum(len(item.marks) for item in view.pages())


# ---------------------------------------------------------------- DocViewer

def pen_button(viewer):
    """工具条上那颗「画笔」（可勾选的 IconButton）。"""
    return viewer._pen_btn                                               # noqa: SLF001


def width_box(viewer):
    """「粗细」那个 QSpinBox。"""
    return viewer._width_box                                             # noqa: SLF001


def color_chips(viewer) -> list:
    """六枚颜色圆片，按 PEN_COLORS 的顺序。"""
    return list(viewer._chips.buttons()) if viewer._chips is not None else []   # noqa: SLF001


def wait_until(viewer, pred, ms: int = 3000) -> bool:
    """转事件循环直到 `pred()` 为真或超时（等某一页渲出来）。"""
    return viewer._spin(pred, ms)                                        # noqa: SLF001


def hint_text(viewer) -> str:
    """工具条左边「上一个动作的结果」那一格（`docHint`）。"""
    return viewer._hint.text()                                           # noqa: SLF001


def page_label_text(viewer) -> str:
    """「第 N / M 页」那一格（`docPageLabel`）。"""
    return viewer._page_label.text()                                     # noqa: SLF001


def pen_tools_hidden(viewer) -> bool:
    """颜色片与粗细那一排藏着没有。"""
    return viewer._pen_tools.isHidden()                                  # noqa: SLF001


def worker(viewer):
    """这一份 PDF 的渲染线程（没开 PDF 是 None）。"""
    return viewer._worker                                                # noqa: SLF001


def zoom(view) -> float:
    """此刻的缩放比（`DocView._zoom`）。"""
    return view._zoom                                                    # noqa: SLF001


def wait_for_pages(w, ms: int = 3000) -> bool:
    """等第一页渲出来（只给不 exec 的调用方用：离屏用例）。`w` 是 `DocViewer`，或身上挂着它的预览窗
    （`DocPreviewDialog`、2026-12-16 的半屏预览窗 `HalfPreview`）。"""
    viewer = w.viewer if any(c.__name__ in ("DocPreviewDialog", "HalfPreview") for c in type(w).__mro__) else w
    return viewer._spin(lambda: viewer._first_render, ms)                # noqa: SLF001
