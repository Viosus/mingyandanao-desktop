"""确认窗里「没读进来的线」那一组（2026-12-13）：一样一行、编号同左边原图上描红的那个，恒待核，勾过才出图。

用户：「没读进来的线用户要知道是哪一条」。图是现画的（ezdxf 内存里建），离屏、零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("ezdxf")

import ezdxf  # noqa: E402
from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.dwg import public_cad  # noqa: E402
from bll.dwg import redraw_review as rv  # noqa: E402
from bll.formats import redraw  # noqa: E402
from tests import draw_fixtures as fx  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _piece_with_a_line_left():
    doc = ezdxf.new("R2010", setup=True)
    ms = doc.modelspace()
    pts = [(0, 0), (2000, 0), (2000, 1000), (0, 1000)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        ms.add_line(a, b)
    for a, b in ((pts[0], pts[1]), (pts[0], pts[3])):
        d = ms.add_aligned_dim(p1=a, p2=b, distance=120)
        d.render()
        d.dimension.dxf.actual_measurement = float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)
    ms.add_line((500, 200), (1500, 800))                                    # 片里一条没读进来的直线
    got = public_cad.read_doc(doc)
    piece = got.pieces[0]
    png = public_cad.piece_pngs(doc, [piece.box], lefts=[piece.left])[0]
    return redraw.cad_ready(piece.spec, fx.standard()), png, piece


def test_the_window_lists_the_line_and_will_not_draw_until_it_is_ticked():
    from ui.widgets.redraw_dialog import RedrawDialog

    spec, png, piece = _piece_with_a_line_left()
    assert [x.what for x in piece.left] == ["一条直线（长 1166.2）"]
    dlg = RedrawDialog(spec, fx.standard(), image=png)
    dlg.resize(1200, 720)
    dlg.show()
    QCoreApplication.processEvents()
    try:
        head, row = dlg._items["unread"], dlg._items["unread[0]"]           # noqa: SLF001
        assert head.text(0) == rv.UNREAD_GROUP and row.text(0) == "1　一条直线（长 1166.2）"
        assert row.text(3) == rv.REVIEW and "unread[0]" not in dlg._edits   # noqa: SLF001 - 没有输入框
        assert dlg._result.text() == "没读进来的还有 1 样待核。"           # noqa: SLF001
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 0, "没勾就不出图"
        row.setCheckState(3, Qt.CheckState.Checked)
        dlg._timer.stop()                                                    # noqa: SLF001
        dlg._refresh()                                                       # noqa: SLF001
        QCoreApplication.processEvents()
        assert dlg._items["unread[0]"].text(3) == ""                         # noqa: SLF001
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 1 and rv.pending(dlg.spec()) == 0
    finally:
        dlg.deleteLater()


def test_with_several_pieces_out_goes_nothing_until_every_page_is_ticked():
    """几片的图：哪一页还有没勾的，「出图」就换到那一页、不出。"""
    from ui.widgets.redraw_dialog import RedrawDialog

    spec, png, _piece = _piece_with_a_line_left()
    clean = spec.model_copy(deep=True)
    clean.unread = []
    pages = [{"title": "BL-01", "png": png, "spec": clean}, {"title": "BL-02", "png": png, "spec": spec}]
    dlg = RedrawDialog(clean, fx.standard(), pages=pages)
    dlg.show()
    QCoreApplication.processEvents()
    try:
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 0 and dlg._page_box.currentIndex() == 1      # noqa: SLF001 - 换到那一页
        dlg._items["unread"].setCheckState(3, Qt.CheckState.Checked)         # noqa: SLF001 - 勾组头清一整组
        QCoreApplication.processEvents()
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 1
        assert [rv.pending(s) for _t, s in dlg.specs()] == [0, 0]
    finally:
        dlg.deleteLater()
