"""格式页「料单转换」三栏改版（2026-09-14 用户）。

用户原话：「把所有的按键删掉，只保留『从云库/本单里选文件』。然后把界面一分为二，
左边放要转化的文件，右边放转化好的格式，两瓣页面中间是转格式的可展开列表，
比如『转pdf』『转excel』『转word』『转dxf』。然后提示用户如果要用于做订单和合同
需要哪一种格式的文件。」

锁住四件事：
1. 动作按键只剩一个（图片查看器自带的三个视图按键不算动作，归 ImageViewer 管）；
2. 中间那棵树有四组，条目只列**真做得出来的**转换——不摆做不到的充数（铁律 3）；
3. 转不了的条目置灰，且双击它会把中文原因写到提示条上——点了没反应是最糟的（铁律 6）；
4. 「做订单和合同要哪种格式」的提示常显，且口径与 CLAUDE.md 一致
   （扫描件识别结果不自动入库、Excel/文字版 PDF 在接单页直接导入）。

另外锁住一条容易被改回去的：原图在左、逐格核对表在右——2026-09-08 定的核对姿势，
三栏化之后仍然并排，没有被挤成上下。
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

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QPushButton,
    QSplitter,
    QTreeWidget,
)


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    return FormatActivity()


def _action_buttons(page) -> list[str]:
    """页签上的动作按键。ImageViewer 自带的视图按键不算——那是看图的，不是转格式的。"""
    from ui.widgets.image_viewer import ImageViewer

    viewer_btns = {id(b) for v in page._tabs.widget(0).findChildren(ImageViewer)  # noqa: SLF001
                   for b in v.findChildren(QPushButton)}
    return [b.text() for b in page._tabs.widget(0).findChildren(QPushButton)  # noqa: SLF001
            if id(b) not in viewer_btns]


def test_only_one_action_button_left(page) -> None:
    assert _action_buttons(page) == ["从云库/本单里选文件"]


def test_three_panes_with_the_convert_list_in_the_middle(page) -> None:
    tab = page._tabs.widget(0)                                    # noqa: SLF001
    outer = next(s for s in tab.findChildren(QSplitter) if s.count() == 3)
    assert outer.widget(1).findChild(QTreeWidget) is not None, "中间那瓣应当是转格式列表"
    assert outer.widget(2).findChild(type(page._products)) is not None  # noqa: SLF001


def test_photo_and_check_grid_stay_side_by_side(page) -> None:
    """2026-09-08 的核对姿势：原图在左、逐格核对表在右，三栏化之后不许变成上下。"""
    from ui.widgets.image_viewer import ImageViewer

    tab = page._tabs.widget(0)                                    # noqa: SLF001
    inner = next(s for s in tab.findChildren(QSplitter)
                 if s.count() == 2 and s.findChild(ImageViewer) is not None)
    from PySide6.QtCore import Qt

    assert inner.orientation() == Qt.Orientation.Horizontal
    assert isinstance(inner.widget(0), ImageViewer)
    assert inner.widget(1).findChild(type(page._grid)) is not None  # noqa: SLF001


def test_four_groups_and_only_real_conversions(page) -> None:
    tree = page._convert_tree                                     # noqa: SLF001
    groups = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert groups == ["转 PDF", "转 Excel", "转 Word", "转 DXF"]
    # 每一条都要能对上一个真的 handler，不许有只摆着不干活的条目
    from activity.format_activity import _CONVERT_GROUPS

    keys = [k for _g, entries in _CONVERT_GROUPS for k, _l, _t in entries]
    assert set(keys) == set(page._convert_items)                  # noqa: SLF001
    for key in keys:
        assert page._convert_blocked(key)                         # noqa: SLF001 - 还没选文件，全都该有原因


def test_everything_greyed_before_a_file_is_picked(page) -> None:
    for key, item in page._convert_items.items():                 # noqa: SLF001
        assert item.isDisabled(), f"{key} 没选文件就不该是可用的"


def test_double_click_on_a_blocked_entry_says_why(page) -> None:
    page._on_convert_activated(page._convert_items["scan_xlsx"])  # noqa: SLF001
    assert "选" in page._hint.text()                               # noqa: SLF001


def test_unconvertible_file_still_lands_in_the_left_pane(page, tmp_path) -> None:
    """认不出的格式也摆进左栏，由中间的树逐条说清为什么转不了。"""
    f = tmp_path / "料单.xls"
    f.write_bytes(b"\xd0\xcf\x11\xe0")
    said = page.open_path(str(f))
    assert "不用识别" in said                       # 老口径保留：Excel 在接单页直接导入
    assert "料单.xls" in page._src_label.text()     # noqa: SLF001 - 但文件名要看得见
    why = page._convert_blocked("scan_pdf")         # noqa: SLF001
    assert "料单.xls" in why and "只认图片" in why
    assert "不是图片" in page._convert_blocked("underlay_dxf")     # noqa: SLF001


def test_products_pane_records_what_was_converted(page) -> None:
    assert page._products.rowCount() == 0                          # noqa: SLF001
    page._add_product("", "PDF")                                   # noqa: SLF001 - 没转成就不记
    assert page._products.rowCount() == 0                          # noqa: SLF001
    page._add_product(r"D:\out\料单_260914.xlsx", "Excel")          # noqa: SLF001
    assert page._products.rowCount() == 1                          # noqa: SLF001
    assert page._products.item(0, 1).text() == "Excel"             # noqa: SLF001
    assert page._products.item(0, 2).text() == "料单_260914.xlsx"   # noqa: SLF001


def test_purpose_hint_matches_the_claude_md_line(page) -> None:
    text = page._purpose.text()                                    # noqa: SLF001
    assert "订单和合同" in text
    assert "不自动入库" in text, "扫描件识别恒不自动入库，这句不能省"
    assert "导入资料" in text, "要指出 Excel / 文字版 PDF 走接单页直接入库"
    assert "*" not in text, "QLabel 不吃 markdown，星号会原样显示（铁律 5 纯文字）"
