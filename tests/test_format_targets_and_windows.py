"""格式页下拉简化 + 第二个框 + 双开窗口（2026-09-16 用户五条里的 1/2/3/4/5）。

用户原话：
  1.「在开启 ai 对话框的时候，格式界面的 ui 有重叠。」
  2.「在没有选到转 excel 的选项时，导出 excel 格式的选择栏不应该出现。」
  3.「现在没法左边开接单界面，右边开格式界面，于是没法直接拖文件进去，
     这个 erpf 理应支持除了 ai 会话之外的双开窗口。」
  4.「现在转格式的选择栏长得太复杂，直接简化成『转excel』『转pdf』『提取文字』『转word』
     『转dxf』这几个选项。多余的工作可以在文件转出来以后再说。」
  5.「excel 转 pdf 的时候也需要可以选择导出的格式。」

第 1 条与第 4 条是同一个根因：那条 39 个字的下拉项一个人就要 498px 最小宽度，
把整页顶到 1032px，而外壳给工作区的下限只有 560px，于是一开对话栏三栏就互相压住。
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

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 这一模块造出来的页面与主窗口，每条用例跑完当场收掉（见 `_release_widgets`）
_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    """用完的页面 / 主窗口在 Qt 这边当场删干净：等名下的工作线程停下，deleteLater，再立刻处理 DeferredDelete。

    不删就留给 Python 的循环 GC，而 GC 哪一刻触发说不准——2026-09-28 复核实测它就在
    `test_chat_panel_open_does_not_overlap_the_columns` 的 showEvent 里触发，析构前面某个格式页
    那张成品表时去调 RowMenu.eventFilter，那时 RowMenu 的 __dict__ 已被 GC 清空，报
    `'RowMenu' object has no attribute '_table'`。光 processEvents 不处理 DeferredDelete，要显式送一遍。
    主窗口由用例自己先 close（那一步会等它的工作线程停），这里只删。
    """
    yield
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in _MADE:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass            # 已经被 Qt 收掉了
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    _MADE.append(p)
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    _app.processEvents()
    return p


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (16, 8), "white").save(path, format="PNG")
    return path


# ---------------------------------------------------------------- ④ 只剩五条

def test_the_dropdown_has_exactly_the_five_the_user_asked_for(page) -> None:
    """2026-09-16 用户点名的那五条，**一条不能少、不能改名**。

    2026-09-17 加了第六条「转图片」——同样是用户点名的（「dwg 文件没法转 pdf 和图片」）。
    **别把这条用例当成「不许再加」**：它锁的是那五条还在、名字还短
    （下一条用例盯着宽度，长名字会把整页顶宽、一开对话栏就三栏互压）。
    """
    texts = [page._fmt_combo.itemText(i) for i in range(page._fmt_combo.count())]  # noqa: SLF001
    assert texts == ["转 Excel", "转 PDF", "转 Word", "转 DXF", "转图片", "提取文字"]
    assert all(len(t) <= 8 for t in texts), "名字要短——长了会把整页的最小宽度顶上去"


def test_short_names_keep_the_page_narrow_enough_for_the_chat_panel(page) -> None:
    """第 1 条与第 4 条的连接点：下拉短了，页面才缩得进外壳给工作区的那点宽度。"""
    from activity.main_window import _WORK_MIN_W

    assert page._fmt_combo.minimumSizeHint().width() < 200          # noqa: SLF001 - 原先 498
    convert_tab = page._convert_page                                # noqa: SLF001 - 2026-09-28 起没有页签容器
    assert convert_tab.minimumSizeHint().width() <= _WORK_MIN_W, (
        "料单转换这一页必须塞得进工作区的下限，否则一开对话栏三栏就会互相压住")


def test_chat_panel_open_does_not_overlap_the_columns() -> None:
    """真外壳、真开对话栏，逐个窗口宽度看三栏有没有压在一起（用户第 1 条）。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    _MADE.append(win)
    win.resize(1440, 900)
    win.show()
    win._go("format")                                               # noqa: SLF001
    win.open_ai_panel(focus=False)
    page = win._pages["format"]                                     # noqa: SLF001
    for width in (1600, 1440, 1280, 1000):
        win.resize(width, 800)
        _app.processEvents()
        boxes = [page._src_box, page._fmt_combo.parentWidget(),     # noqa: SLF001
                 page._products.parentWidget()]                     # noqa: SLF001
        spans = []
        for b in boxes:
            left = b.mapTo(page, b.rect().topLeft()).x()
            spans.append((left, left + b.width()))
        for i in range(len(spans) - 1):
            assert spans[i][1] <= spans[i + 1][0], (
                f"窗口 {width} 宽时第 {i + 1} 栏压住了第 {i + 2} 栏")
    win.close()


# ---------------------------------------------------------------- ② / ⑤ 第二个框

def test_option_box_hides_when_there_is_nothing_to_choose(page, tmp_path) -> None:
    """用户第 2 条：没什么可选的时候，这个框连标题一起不该出现。

    2026-09-22 起「提取文字」也有得选了（输出文本的格式：原样 / qwen 整理成文字 / Excel / Word），
    所以「没得选」的例子换成一份 txt 转图片——那条本来就转不了，框自然没东西可摆。
    """
    txt = tmp_path / "说明.txt"
    txt.write_text("一行字", encoding="utf-8")
    page.open_path(str(txt))
    wait_workers(page)
    _app.processEvents()

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("image"))  # noqa: SLF001
    _app.processEvents()
    assert not page._layout_combo.isVisible()                       # noqa: SLF001 - txt 转图片没得选
    assert not page._option_label.isVisible()                       # noqa: SLF001
    assert page._current_option() == ""                             # noqa: SLF001

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("text"))   # noqa: SLF001
    _app.processEvents()
    assert page._layout_combo.isVisible()                           # noqa: SLF001 - 提取文字选输出格式
    assert page._option_label.text() == "输出文本的格式"              # noqa: SLF001
    assert page._current_option() == ""                             # noqa: SLF001 - 文字文件缺省原样

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))   # noqa: SLF001
    _app.processEvents()
    assert page._layout_combo.isVisible()                           # noqa: SLF001
    assert page._option_label.text() == "导出 Excel 的格式"          # noqa: SLF001


def test_layout_applies_to_pdf_and_word_too(page, tmp_path) -> None:
    """用户第 5 条：转 PDF 的时候也要能选导出的格式，不只 Excel。

    2026-09-16 收窄了一格：「加工承揽合同」「订单」两种版式的**模板本身就是 Excel**，
    只出得了 Excel，所以它们不在转 PDF / 转 Word 下面摆出来（摆出来是骗人）；
    但那个框照样出现，「不指定」与「订货明细」两条对三种产物都管用。
    2026-09-28 铁律 12：下拉的条目不再挂悬停说明（少了两条也不说为什么）。
    """
    txt = tmp_path / "说明.txt"
    txt.write_text("一行字", encoding="utf-8")
    page.open_path(str(txt))
    wait_workers(page)
    for target, title in (("pdf", "导出 PDF 的格式"), ("docx", "导出 Word 的格式")):
        page._fmt_combo.setCurrentIndex(page._fmt_combo.findData(target))   # noqa: SLF001
        _app.processEvents()
        assert page._layout_combo.isVisible(), target               # noqa: SLF001
        assert page._option_label.text() == title                   # noqa: SLF001
        keys = [page._layout_combo.itemData(i)                      # noqa: SLF001
                for i in range(page._layout_combo.count())]         # noqa: SLF001
        assert "detail" in keys
        assert "contract" not in keys and "order" not in keys
        assert page._layout_combo.itemData(0, 3) in (None, "")      # noqa: SLF001 - 铁律 12：条目不挂悬停说明

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))       # noqa: SLF001
    _app.processEvents()
    keys = [page._layout_combo.itemData(i)                          # noqa: SLF001
            for i in range(page._layout_combo.count())]             # noqa: SLF001
    assert "contract" in keys and "order" in keys


def test_dxf_options_follow_what_the_file_is(page, tmp_path) -> None:
    """转 DXF 能选哪几种做法，由这份文件本身决定——不是固定一张表。"""
    png = _png(tmp_path / "手绘.png")
    page.open_path(str(png))
    wait_workers(page)
    ways = {k for k, _t, _ok in page._options_for("dxf")}           # noqa: SLF001
    assert "underlay" in ways and "sketch" in ways
    assert "pdf_raw" not in ways and "pdf_scaled" not in ways

    # 2026-09-18 框放开成多份之后，这里要先清空——否则框里是「手绘.png + 说明.txt」两份，
    # 挡住转 DXF 的理由就变成「一次只对一份」，盖住了这条用例真正想验的那一条
    page._src_box.clear_files()                                     # noqa: SLF001
    _app.processEvents()
    txt = tmp_path / "说明.txt"
    txt.write_text("一行字", encoding="utf-8")
    page.open_path(str(txt))
    wait_workers(page)
    assert page._options_for("dxf") == []                           # noqa: SLF001
    assert "转不了 DXF" in page._convert_blocked("dxf")             # noqa: SLF001


def test_save_as_order_material_moved_out_of_the_dropdown(page, tmp_path) -> None:
    """「存为本单料单」不是一种格式，是一个动作——从下拉里搬出来，只在有料单表时露出来。"""
    keys = [page._fmt_combo.itemData(i) for i in range(page._fmt_combo.count())]  # noqa: SLF001
    assert "save_order" not in keys
    assert not page._save_order_btn.isVisible()                     # noqa: SLF001
    from bll.parsers.scan_table import ScanRow, ScanTable

    page._table_data = ScanTable(rows=[ScanRow(index=0, selected=True)])   # noqa: SLF001
    page._sync_convert_choices()                                    # noqa: SLF001
    _app.processEvents()
    assert page._save_order_btn.isVisible()                         # noqa: SLF001


# ---------------------------------------------------------------- ③ 双开窗口

def test_a_page_can_be_opened_in_its_own_window_and_comes_back() -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    _MADE.append(win)
    win.show()
    win._go("orders")                                               # noqa: SLF001
    page = win._pages["format"]                                     # noqa: SLF001

    said = win.open_in_window("format")
    assert "单独的窗口" in said
    assert win.windowed_pages() == ["format"]
    assert win._stack.indexOf(page) < 0, "拎出去之后不该还留在页面栈里"   # noqa: SLF001
    assert page.window() is not win, "它应该在一扇真正的顶层窗口里"

    # 这时候再跳到这一页：抬那扇窗，别去切栈（栈里根本没有它）
    said = win._go("format")                                        # noqa: SLF001
    assert "单独的窗口" in said

    # 关掉那扇窗 → 页面回到主窗口，而且是**同一个对象**（不是新建一份）
    holder = win._windows["format"]                                 # noqa: SLF001
    holder.close()
    assert win.windowed_pages() == []
    assert win._stack.indexOf(page) >= 0                            # noqa: SLF001
    assert win._pages["format"] is page                             # noqa: SLF001
    win.close()


def test_opening_two_pages_side_by_side(tmp_path) -> None:
    """用户要的就是这个：左边接单、右边格式，两扇窗同时开着。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    _MADE.append(win)
    win.show()
    win.open_in_window("orders")
    win.open_in_window("format")
    assert win.windowed_pages() == ["format", "orders"]
    # 两扇窗是各自独立的顶层窗口，能并排摆
    a = win._windows["orders"]                                      # noqa: SLF001
    b = win._windows["format"]                                      # noqa: SLF001
    assert a is not b and a.isWindow() and b.isWindow()
    # 拎出去的那一页仍然照常收文件（拖进去是它最主要的入口）
    txt = tmp_path / "说明.txt"
    txt.write_text("一行字", encoding="utf-8")
    said = win._pages["format"].open_path(str(txt))                 # noqa: SLF001
    # 说的是**框的名字**不是它在哪一边：同样三个框，眼睛那个小浮层是竖着摆的
    # （2026-09-23），写「左边那个框」在那儿就是一句对不上的话
    assert "已收进「要转的文件」那个框" in said
    for w in list(win._windows.values()):                           # noqa: SLF001
        w.close()
    assert win.windowed_pages() == []
    win.close()
