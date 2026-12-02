"""返回圆钮让开当前页右下角的键（离屏，2026-11-16）。

用户：「权限管理右下角的按键和返回键重叠了」。逐页量下来同病的有四页：权限管理（人员那一面的「保存」、岗位那一面的
「保存这个岗位」）、整理页右栏「存进本单（云文件夹）」「存进指定云文件夹」、报价页「存成报价文件」、外协管理「外协可见…」。
修法不是一页一页补 `back_fab_lift`，而是壳层摆圆钮时找出那个角上露着的键 / 下拉 / 输入框、往上挪到它们上面
（`ui/widgets/back_fab.obstacles` / `clear_top`）；页里切页签、键挪了藏了，排到下一轮再摆一次。

下面这几条：
- `clear_top` 的算术（让开一颗、上面还摞着一颗、顶到头就停）；
- **每一页、页里每一个栈的每一面**，圆钮都不压着露着的键（判据在这里另写一份，不借 `obstacles`）；
- 权限管理切页签**不手动摆**，只靠壳层自己接的触发：人员 → 岗位 → 文件夹，每一面都不压着，文件夹那一面没有底下的键，
  圆钮回到右下角原位。
"""

from __future__ import annotations  # Win7 那套 Python 3.8 也要跑这一份

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QStackedWidget,
    QWidget,
)

_app = QApplication.instance() or QApplication([])


def _spin(n: int = 4) -> None:
    for _ in range(n):
        _app.processEvents()


def _shown_window():
    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _spin(3)
    return win


def _under_fab(win, page) -> list[str]:
    """page 里露着、被圆钮压着的键 / 下拉 / 输入框（滚动区里的不算）。"""
    fab = win._back_fab                                             # noqa: SLF001
    g = fab.geometry()
    out = []
    for w in page.findChildren(QWidget):
        if w is fab or not isinstance(w, (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox)):
            continue
        if not w.isVisible() or w.window() is not win:
            continue
        a = w.parentWidget()
        scrolls = False
        while a is not None and a is not page:
            if isinstance(a, (QAbstractScrollArea, QComboBox, QAbstractSpinBox)):
                scrolls = True
                break
            a = a.parentWidget()
        if scrolls:
            continue
        r = QRect(w.mapTo(win._body, w.rect().topLeft()), w.size())  # noqa: SLF001
        if r.intersects(g):
            label = w.text() if isinstance(w, QAbstractButton) else w.accessibleName()
            out.append(f"{type(w).__name__}「{label}」")
    return out


# ---------------------------------------------------------------- 算术

def test_clear_top_steps_above_one_block_then_the_one_stacked_on_it() -> None:
    from ui.widgets.back_fab import clear_top

    fab = QRect(900, 600, 68, 68)                                   # 底边 667
    save = QRect(880, 640, 100, 32)                                 # 压着圆钮下半截
    assert clear_top(fab, [save], 4, 0) == 640 - 4 - 68
    above = QRect(880, 540, 100, 32)                                # 让开 save 之后又压着这一颗
    assert clear_top(fab, [save, above], 4, 0) == 540 - 4 - 68
    assert clear_top(fab, [QRect(10, 10, 30, 30)], 4, 0) == 600, "不沾边的不让"
    assert clear_top(fab, [save], 4, 590) == 590, "顶到这一格的上沿就停"


# ---------------------------------------------------------------- 每一页、每一面

def test_the_round_button_never_sits_on_a_visible_control_on_any_page() -> None:
    win = _shown_window()
    try:
        bad = []
        for key in list(win._pages):                                # noqa: SLF001
            win._go(key)                                            # noqa: SLF001
            _spin()
            page = win._pages[key]                                  # noqa: SLF001
            win._back_fab.set_available(True)                       # noqa: SLF001
            win._place_back_fab()                                   # noqa: SLF001
            hit = _under_fab(win, page)
            if hit:
                bad.append(f"{key}: {hit}")
            for st in page.findChildren(QStackedWidget):
                if not st.isVisible():
                    continue
                keep = st.currentIndex()
                for i in range(st.count()):
                    st.setCurrentIndex(i)
                    _spin()
                    hit = _under_fab(win, page)
                    if hit:
                        bad.append(f"{key} 栈 {st.objectName() or '?'} 第 {i} 面: {hit}")
                st.setCurrentIndex(keep)
                _spin()
        assert not bad, "返回圆钮压着键：\n" + "\n".join(bad)
    finally:
        win.close()


def test_access_page_tabs_move_the_button_without_anyone_calling_place() -> None:
    from bll.widgets.theme import T
    from ui.widgets.back_fab import MARGIN

    win = _shown_window()
    try:
        win._go("orders")                                           # noqa: SLF001
        win._go("access")                                           # noqa: SLF001
        _spin()
        page = win._pages["access"]                                 # noqa: SLF001
        fab = win._back_fab                                         # noqa: SLF001
        assert fab.isVisible(), "从资源页过来：有得回"
        assert not _under_fab(win, page), "人员那一面：不压「保存」"
        save = page._save_btn                                       # noqa: SLF001
        assert fab.geometry().bottom() < save.mapTo(win._body, save.rect().topLeft()).y()  # noqa: SLF001

        page._on_segment("roles")                                   # noqa: SLF001
        _spin()
        assert not _under_fab(win, page), "岗位那一面：不压「保存这个岗位」"

        page._on_segment("folders")                                 # noqa: SLF001
        _spin()
        assert not _under_fab(win, page)
        region = win.back_fab_region()
        assert region.bottom() - fab.geometry().bottom() <= T.px(MARGIN) + 2, \
            "文件夹那一面底下没有键：圆钮回到右下角原位"

        page._on_segment("people")                                  # noqa: SLF001
        _spin()
        assert not _under_fab(win, page), "切回人员那一面：又让开「保存」"
    finally:
        win.close()


def test_a_button_that_moves_under_the_round_button_is_noticed() -> None:
    """让开的那颗键自己挪了（窗口变矮、页里布局变了），圆钮跟着再摆。"""
    win = _shown_window()
    try:
        win._go("orders")                                           # noqa: SLF001
        win._go("access")                                           # noqa: SLF001
        _spin()
        page = win._pages["access"]                                 # noqa: SLF001
        win.resize(1440, 760)
        _spin(6)
        assert not _under_fab(win, page)
        win.resize(1300, 980)
        _spin(6)
        assert not _under_fab(win, page)
    finally:
        win.close()
