# -*- coding: utf-8 -*-
"""环形进度控件与底栏上那一格（2026-09-27 #13b）。

锁住的东西：默认藏着；`set_progress` 露出来、`clear()` 藏回去、总量 0 不显示；
画得出来（render 不抛）；不定进度那一档才开表、藏起来必停（同 busy_spinner 那条）；
tooltip 是「正在上传 X（a / b MB）」纯文字；底栏 `set_progress` / `clear_progress` 环与短字同进同出；
源码与文案里没有象形字符。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

_MIB = 1024 * 1024

#: 与 tests/test_plain_text_ui.py 同一套区段
_PICTOGRAPH_RANGES = (
    (0x1F000, 0x1FAFF), (0x2190, 0x21FF), (0x2460, 0x24FF), (0x2500, 0x257F),
    (0x25A0, 0x25FF), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0xFE0F, 0xFE0F),
)


def _pictographs(text: str) -> list[str]:
    return [ch for ch in text if any(lo <= ord(ch) <= hi for lo, hi in _PICTOGRAPH_RANGES)]


@pytest.fixture
def ring():
    from ui.widgets.ring_progress import RingProgress

    return RingProgress(size=16)


def test_starts_hidden_and_shows_on_progress(ring):
    assert ring.isHidden() and ps.ring_fraction(ring) == 0.0 and ring.toolTip() == ""
    ring.set_progress(3 * _MIB, 8 * _MIB, "料单.xls")
    assert not ring.isHidden()
    assert abs(ps.ring_fraction(ring) - 0.375) < 1e-9
    assert ring.toolTip() == "正在上传 料单.xls（3.0 / 8.0 MB）"
    assert not ring._timer.isActive(), "定进度不该开表"        # noqa: SLF001


def test_paints_without_error_at_several_fractions(ring):
    ring.resize(16, 16)
    for done in (0, 1, 4 * _MIB, 8 * _MIB):
        ring.set_progress(done, 8 * _MIB, "x")
        pix = QPixmap(ring.size())
        ring.render(pix)
        assert not pix.isNull()
    ring.set_indeterminate("y")
    pix = QPixmap(ring.size())
    ring.render(pix)
    assert not pix.isNull()


def test_clear_hides_and_resets(ring):
    ring.set_progress(1, 2, "a")
    ring.clear()
    assert ring.isHidden() and ps.ring_fraction(ring) == 0.0 and ring.toolTip() == ""


def test_zero_total_means_nothing_to_show(ring):
    ring.set_progress(0, 0, "空的")
    assert ring.isHidden()
    ring.set_progress(5, 0, "空的")
    assert ring.isHidden()


def test_done_is_clamped_to_total(ring):
    ring.set_progress(99, 10, "a")
    assert ps.ring_fraction(ring) == 1.0
    ring.set_progress(-5, 10, "a")
    assert ps.ring_fraction(ring) == 0.0


def test_indeterminate_spins_only_while_shown(ring):
    ring.set_indeterminate("大图纸.dwg")
    assert ps.is_indeterminate(ring) and ring._timer.isActive()  # noqa: SLF001
    assert ring.toolTip() == "正在上传 大图纸.dwg"
    ring.hide()
    assert not ring._timer.isActive(), "藏起来了还在烧 CPU"    # noqa: SLF001
    ring.show()
    assert ring._timer.isActive()                                  # noqa: SLF001
    ring.set_progress(1, 4, "大图纸.dwg")                          # 换回定进度：表停
    assert not ps.is_indeterminate(ring) and not ring._timer.isActive()  # noqa: SLF001
    ring.set_indeterminate("z")
    ring.clear()
    assert ring.isHidden() and not ring._timer.isActive()         # noqa: SLF001


def test_tooltip_is_plain_text(ring):
    ring.set_progress(1234567, 9876543, "26.8.13山东冠鲁(A地块).xls")
    assert _pictographs(ring.toolTip()) == []
    assert "**" not in ring.toolTip()


def test_source_has_no_character_spinners_or_pictographs():
    text = (ROOT / "ui" / "widgets" / "ring_progress.py").read_text(encoding="utf-8")
    assert _pictographs(text) == [], "ring_progress.py 里出现了象形字符"


# ---------------------------------------------------------------- 底栏

def test_footer_shows_ring_and_short_text_together_and_clears_them():
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    assert not ps.progress_showing(bar) and bar._ring_text.isHidden()      # noqa: SLF001
    bar.set_progress(2 * _MIB, 8 * _MIB, "料单.xls")
    assert ps.progress_showing(bar) and not bar._ring_text.isHidden()      # noqa: SLF001
    assert ps.progress_text(bar) == "正在上传 料单.xls　25%"
    assert bar._ring_text.toolTip() == "正在上传 料单.xls（2.0 / 8.0 MB）"   # noqa: SLF001
    assert _pictographs(ps.progress_text(bar)) == []
    bar.clear_progress()
    assert not ps.progress_showing(bar) and bar._ring_text.isHidden() and ps.progress_text(bar) == ""  # noqa: SLF001
    assert not bar._ring._timer.isActive()                                 # noqa: SLF001
    bar._clock_timer.stop()                                                # noqa: SLF001


def test_footer_zero_total_hides_and_long_names_are_shortened():
    from bll.widgets import progress_text
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    bar.set_progress(0, 0, "x")
    assert not ps.progress_showing(bar) and bar._ring_text.isHidden()      # noqa: SLF001
    bar.set_progress(1, 2, "")
    assert ps.progress_text(bar) == "正在上传　50%"
    long_name = "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块)带单价料单.xls"
    short = progress_text.shorten(long_name)
    assert len(short) <= 18 and short.endswith(".xls") and _pictographs(short) == []
    bar.set_progress(1, 2, long_name)
    assert bar._ring_text.toolTip().endswith("（0.0 / 0.0 MB）")             # noqa: SLF001
    assert long_name in bar._ring_text.toolTip()                           # noqa: SLF001
    bar._clock_timer.stop()                                                # noqa: SLF001
