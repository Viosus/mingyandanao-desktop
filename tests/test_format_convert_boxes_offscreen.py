"""格式页「料单转换」重做成三个框（2026-09-15 用户）。

用户原话：「我格式里面的转格式功能长得太复杂了，我们根本不需要预览，也不需要三个栏，
就左边栏里放进去文件，中间有个确认按钮，下面有栏位选择转化格式，右边栏里出现了文件的
转化完的文件名字，让这个文件可以直接从框里拖出去或者存进选中的云文件夹。」

这份用例替掉了 `test_format_three_pane_offscreen.py`——那份锁的是 09-14 那版的三栏 +
可展开树 + 常驻预览，正是用户这次要求砍掉的东西。**沿用下来的四条仍然锁着**：
只列真做得出来的转换、转不了要说清为什么、「做订单和合同要哪种格式」那段话找得到
（2026-09-25 起不常显、挂在「要转的文件」框的悬停里）、原图与核对表并排。

锁住的是：
1. 版式：左＝放文件的框（一次一份）、中＝确认按钮 + **按钮下面**的格式栏位、右＝转出来的文件；
2. 页面上**不再常摆预览**，但逐格核对那套一格没少——它挪进了点确认时弹的那扇窗；
3. **「识别件必须人逐格核对过才转」这道闸门没松**：没勾行就不转，理由说人话；
4. 右栏能把文件**当真文件拖出去**（`QMimeData.setUrls`），不是拖出一串文本。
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

from PySide6.QtWidgets import QApplication, QComboBox, QPushButton  # noqa: E402


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    _app = QApplication.instance() or QApplication([])
    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001 - 不真 exec 模态框
    yield p
    # 用完当场删干净，别留给 Python 的循环 GC：GC 在后面别的用例里半路收它时，析构那张成品表
    # 会调到一个 __dict__ 已被清空的 RowMenu（2026-09-28 复核实测红过）。
    # 光 processEvents 不处理 DeferredDelete，要显式送一遍；名下还在跑的工作线程先等它停
    try:
        for t in p.findChildren(QThread):
            t.wait(30000)
        p.deleteLater()
    except RuntimeError:
        pass            # 已经被 Qt 收掉了
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _tab(page):
    return page._convert_page      # noqa: SLF001 - 2026-09-28 起没有页签容器，转换那一页直接摆着


def _buttons(page) -> list[str]:
    return [b.text() for b in _tab(page).findChildren(QPushButton)]


# ---------------------------------------------------------------- 版式

def test_three_boxes_left_middle_right(page) -> None:
    from ui.widgets.check_drop_box import CheckDropBox
    from ui.widgets.file_drag_table import FileDragTable

    assert isinstance(page._src_box, CheckDropBox)          # noqa: SLF001
    assert isinstance(page._products, FileDragTable)        # noqa: SLF001
    assert "确认转换" in _buttons(page)


def test_format_field_sits_below_the_confirm_button(page) -> None:
    """用户原话是「中间有个确认按钮，下面有栏位选择转化格式」——顺序不能反。"""
    box = page._confirm_btn.parentWidget()                  # noqa: SLF001
    layout = box.layout()
    order = [layout.itemAt(i).widget() for i in range(layout.count())]
    assert page._confirm_btn in order                       # noqa: SLF001
    assert page._fmt_combo in order                         # noqa: SLF001
    assert order.index(page._confirm_btn) < order.index(page._fmt_combo)  # noqa: SLF001
    assert isinstance(page._fmt_combo, QComboBox)           # noqa: SLF001


def test_no_preview_left_on_the_page(page) -> None:
    """「我们根本不需要预览」：页面上不该再常摆着原图查看器与核对表。"""
    from ui.widgets.image_viewer import ImageViewer

    assert _tab(page).findChildren(ImageViewer) == []
    # 但它们没被删掉，只是挪进了那扇平时不显示的窗
    assert page._photo is not None and page._grid is not None   # noqa: SLF001
    assert not page._review_dlg.isVisible()                     # noqa: SLF001


def test_photo_and_grid_stay_side_by_side_in_the_review_window(page) -> None:
    """2026-09-08 定的核对姿势：原图在左、表格在右。挪进窗口之后仍然并排。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter
    from ui.widgets.image_viewer import ImageViewer

    split = page._review_dlg.findChild(QSplitter)           # noqa: SLF001
    assert split is not None
    assert split.orientation() == Qt.Orientation.Horizontal
    assert isinstance(split.widget(0), ImageViewer)
    assert split.widget(1).findChild(type(page._grid)) is not None   # noqa: SLF001


# ---------------------------------------------------------------- 格式栏位

def test_every_real_conversion_is_offered_and_nothing_else(page) -> None:
    from activity.format_activity import _TARGETS

    keys = [page._fmt_combo.itemData(i)                     # noqa: SLF001
            for i in range(page._fmt_combo.count())]        # noqa: SLF001
    wanted = [k for k, _label in _TARGETS]
    assert keys == wanted


def _put(page, path):
    """把一份文件「放进框」但**不触发后台识别**：判一次档、记下源路径就够了。
    真走 open_path 会起一个识别线程，那不是这两条用例要验的东西。"""
    from bll.formats.sniff import sniff

    page._sniff = sniff(path)          # noqa: SLF001
    page._source_path = str(path)      # noqa: SLF001
    return path


def _real_png(path):
    """造一张**真** PNG。2026-09-16 起格式页按内容判档（用户「不要让后缀影响功能」），
    `b"x"` 改名叫 .png 不再算图片——那是对的，但下面几条用例要的是真图片。"""
    from PIL import Image

    Image.new("RGB", (40, 20), "white").save(path, format="PNG")
    return path


def test_confirm_is_dead_until_a_file_is_in_the_box(page) -> None:
    """2026-09-16 用户「『转成什么格式』的选择框下面保持干净，不要写任何的备注」：
    原先那个 `_fmt_why` 标签没了，理由改写进提示条与按钮的 tooltip——**一句都不能少**
    （按钮灰着却不说为什么，是铁律 6 点名最糟的那种）。"""
    assert not page._confirm_btn.isEnabled()                # noqa: SLF001
    assert not hasattr(page, "_fmt_why"), "下拉框下面不许再摆备注标签"
    assert "框里还没有文件" in page._confirm_btn.toolTip()   # noqa: SLF001


def test_clicking_confirm_while_blocked_says_why(page) -> None:
    """按钮灰着也要有话说——点了没反应是最糟的（铁律 6）。"""
    page._on_confirm()                                      # noqa: SLF001
    assert "框里还没有文件" in page._hint.text()             # noqa: SLF001


def test_unconvertible_file_still_lands_in_the_box(page, tmp_path) -> None:
    f = tmp_path / "料单.xls"
    f.write_bytes(b"\xd0\xcf\x11\xe0")
    said = page.open_path(str(f))
    # 2026-09-16 起按内容判（用户「不要让后缀影响功能」）：这份只有 4 个字节，
    # 连 OLE2 的 8 字节魔数都不完整，认不出是什么——如实说，别照后缀当成 Excel
    assert "认不出" in said
    assert str(f) in page._src_box.paths()                   # noqa: SLF001 - 文件名要看得见
    assert not page._confirm_btn.isEnabled()                 # noqa: SLF001
    assert "认不出" in page._hint.text()                      # noqa: SLF001 - 理由摆在提示条上


def test_the_box_now_holds_several_files(page, tmp_path) -> None:
    """**2026-09-18 起这个框装得下几份**（用户「那就改成接受多份转」）。

    在这之前它是 `single=True`，第二份会把第一份顶掉——那时整条链
    （`read_content` → qwen → 渲染）也只认一份，框里摆两份却只转一份更糟。
    现在链路收多份（`read_contents`），框跟着放开；`_source_path` 仍然是「主文件」
    = 最后放进来的那份，一次只对一份的那几种转换照旧只认它。
    """
    a, b = tmp_path / "一.png", tmp_path / "二.png"
    a.write_bytes(b"x")
    b.write_bytes(b"y")
    page._src_box.add_paths([str(a)])                        # noqa: SLF001
    page._src_box.add_paths([str(b)])                        # noqa: SLF001
    assert page._src_box.paths() == [str(a), str(b)]         # noqa: SLF001
    QApplication.processEvents()
    assert page._all_sources() == [str(a), str(b)]           # noqa: SLF001
    assert page._source_path == str(b), "主文件是最后放进来的那一份"   # noqa: SLF001


def test_dropping_several_on_the_page_keeps_them_all(page, tmp_path) -> None:
    """拖到页面空白处 = 拖进框，**几份就收几份**。

    2026-09-18 之前这里是 `open_path(paths[0])`：一声不吭丢掉其余的，而且取的是
    **第一份**——而拖到框上走的是另一条路，它会如实说「一次只转一份，用最后那份」。
    同一个动作两种结果、其中一条还不说话。
    """
    a, b = tmp_path / "甲.txt", tmp_path / "乙.txt"
    a.write_text("一", encoding="utf-8")
    b.write_text("二", encoding="utf-8")
    said = page.open_paths([str(a), str(b)])
    page.wait_workers()
    assert page._all_sources() == [str(a), str(b)]           # noqa: SLF001
    assert "2 份" in said, said
    assert "一起" in said, "要说清楚哪几条是几份一起转的"


# ---------------------------------------------------------------- 核对闸门

def _fake_table(selected: bool):
    from bll.parsers.scan_table import ScanRow, ScanTable

    return ScanTable(rows=[ScanRow(index=0, selected=selected)], note="假表")


def test_recognized_rows_must_be_reviewed_before_converting(page, tmp_path, monkeypatch) -> None:
    """一行都没勾＝没有可转的内容。**这道闸门是 2026-08-27 视觉实测顶着的，别放宽。**"""
    f = _real_png(tmp_path / "手写料单.png")
    _put(page, f)                                            # 判档但不真去识别
    page._table_data = _fake_table(selected=False)           # noqa: SLF001
    ran = []
    monkeypatch.setattr(page, "_export_xlsx", lambda: ran.append("转了"))
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))   # noqa: SLF001
    page._on_confirm()                                       # noqa: SLF001
    assert ran == [], "没勾行就不该真转"
    assert "没勾上" in page._hint.text()                      # noqa: SLF001


def test_reviewed_and_ticked_rows_do_convert(page, tmp_path, monkeypatch) -> None:
    f = _real_png(tmp_path / "手写料单.png")
    _put(page, f)                                            # 判档但不真去识别
    page._table_data = _fake_table(selected=True)            # noqa: SLF001
    ran = []
    monkeypatch.setattr(page, "_export_xlsx", lambda: ran.append("转了"))
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))   # noqa: SLF001
    page._on_confirm()                                       # noqa: SLF001
    assert ran == ["转了"]
    assert page._reviewed_for == str(f)                      # noqa: SLF001


def test_recognized_hint_names_the_format_box_not_its_position(page, tmp_path) -> None:
    """P9（2026-09-25）：识别完那句话叫格式框的名字，不说「在中间」（小浮层里没有中间）；
    也要说清「存为本单料单」同样先过核对窗——那颗按钮就是这时候露出来的。"""
    f = _real_png(tmp_path / "手写料单.png")
    _put(page, f)
    page._on_recognized(_fake_table(selected=True), "")      # noqa: SLF001
    said = page._hint.text()                                 # noqa: SLF001
    assert "「转成什么格式」" in said and "「确认转换」" in said, said
    assert "中间" not in said, said
    assert "「存为本单料单」" in said, said


def _refusing_review_window(page, monkeypatch) -> list:
    """把逐格核对窗换成一扇「人点了关掉」的假窗，返回记着它被弹过几次的列表。"""
    from PySide6.QtWidgets import QDialog

    shown: list = []

    class _Dlg:
        def exec(self):
            shown.append(1)
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(page, "_ensure_review_dialog", lambda: _Dlg())
    page._exec_dialogs = True                                # noqa: SLF001 - 这一条要走真的「弹窗」分支
    return shown


def test_save_to_order_goes_through_the_review_window_too(page, tmp_path, monkeypatch) -> None:
    """P9（2026-09-25）：「存为本单料单」是把识别出来的数字落进库的那一步，它也得先过逐格核对窗。

    2026-09-16 它从格式下拉里搬成中栏一颗按钮时，原先那道 `_SCAN_KEYS` → `_ensure_reviewed`
    的闸门没跟着搬：识别完直接点它，没问题的行（默认勾着）就不经人看一眼入了库，
    识别件还被回标成「核对过了」——正是页面文件头写着「永远没有」的那条「识别直接入库」（铁律 1/3）。
    """
    import bll.formats.to_order as to_order

    f = _real_png(tmp_path / "手写料单.png")
    _put(page, f)                                            # 判档但不真去识别
    page._table_data = _fake_table(selected=True)            # noqa: SLF001
    monkeypatch.setattr(page, "order_context", lambda: {"order_id": 7, "order_no": "JX-1"})
    saved: list = []
    monkeypatch.setattr(to_order, "save_scan_as_order_material",
                        lambda *a, **k: saved.append(1) or ("", "假存"))
    shown = _refusing_review_window(page, monkeypatch)
    said = page._save_to_order()                             # noqa: SLF001
    assert shown == [1], "没核对过就该先弹逐格核对窗"
    assert saved == [], "核对窗被关掉了就不许存"
    assert "没有存" in said and "没有转" not in said, said
    assert page._reviewed_for != str(f)                      # noqa: SLF001


def test_save_to_order_refuses_when_no_row_is_ticked(page, tmp_path, monkeypatch) -> None:
    """核对过、但一行都没勾：没有可存的内容，照实说「存」不说「转」。"""
    import bll.formats.to_order as to_order

    f = _real_png(tmp_path / "手写料单.png")
    _put(page, f)
    page._table_data = _fake_table(selected=False)           # noqa: SLF001
    monkeypatch.setattr(page, "order_context", lambda: {"order_id": 7, "order_no": "JX-1"})
    saved: list = []
    monkeypatch.setattr(to_order, "save_scan_as_order_material",
                        lambda *a, **k: saved.append(1) or ("", "假存"))
    said = page._save_to_order()                             # noqa: SLF001
    assert saved == []
    assert "没勾上" in said and "可存" in said, said


# ---------------------------------------------------------------- 右栏

def test_products_are_listed_and_draggable_as_real_files(page, tmp_path) -> None:
    from PySide6.QtCore import QUrl

    out = tmp_path / "料单_260915.xlsx"
    out.write_bytes(b"x")
    page._add_product(str(out), "Excel")                     # noqa: SLF001
    assert page._products.rowCount() == 1                    # noqa: SLF001
    assert page._products.item(0, 2).text() == "料单_260915.xlsx"   # noqa: SLF001
    assert page._products.path_of(0) == str(out)             # noqa: SLF001
    page._products.selectRow(0)                              # noqa: SLF001
    assert page._products.selected_paths() == [str(out)]     # noqa: SLF001
    # 拖出去的是**文件**，不是一串文本
    from PySide6.QtCore import QMimeData

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in page._products.selected_paths()])  # noqa: SLF001
    # QUrl 在 Windows 上把反斜杠换成正斜杠，逐字比会假红——比的是**指到同一个文件**
    assert Path(mime.urls()[0].toLocalFile()) == out


def test_a_product_that_is_gone_is_not_draggable(page, tmp_path) -> None:
    """本机那份不在了就不给拖——拖过去落一个空文件比拖不动糟。"""
    out = tmp_path / "没了.xlsx"
    out.write_bytes(b"x")
    page._add_product(str(out), "Excel")                     # noqa: SLF001
    out.unlink()
    page._products.selectRow(0)                              # noqa: SLF001
    assert page._products.selected_paths() == []             # noqa: SLF001


def test_save_to_order_without_a_locked_order_says_so(page, tmp_path) -> None:
    out = tmp_path / "料单_260915.xlsx"
    out.write_bytes(b"x")
    page._add_product(str(out), "Excel")                     # noqa: SLF001
    page._products.selectRow(0)                              # noqa: SLF001
    said = page._save_selected_to_order()                    # noqa: SLF001
    assert "合同号" in said and "编出来" in said


def test_save_to_order_needs_a_selection(page) -> None:
    """P9（2026-09-25）：叫那一栏的名字，不说「右边」——眼睛的小浮层把三个框竖着摆，
    「转出来的文件」那一栏在最底下，说「右边」就是指了个不存在的地方（同 2026-09-23 那条口径）。"""
    said = page._save_selected_to_order()                    # noqa: SLF001
    assert "先在「转出来的文件」那一栏里选中" in said, said
    assert "右边" not in said


# ---------------------------------------------------------------- 老口径没丢

def test_purpose_hint_lives_in_the_source_box_tooltip_not_on_the_page(page) -> None:
    """2026-09-25 用户拍板：纯说明文字删掉、结果只说一句短话。那五句「这一页能做三类事…」
    原先是一段常显的 QLabel，与这条拍板正面冲突；话本身还有用（说清做订单和合同要哪种
    格式），所以挪进「要转的文件」框的悬停提示——想看的人停一下鼠标就有，页面上不摆。"""
    from PySide6.QtWidgets import QLabel

    tip = page._src_box.toolTip()                            # noqa: SLF001
    assert "订单和合同" in tip, tip
    assert not hasattr(page, "_purpose"), "那段话不该再有一个常显的 QLabel"
    shown = [lb.text() for lb in page.findChildren(QLabel) if "订单和合同" in lb.text()]
    assert not shown, f"页面上还摆着那段说明：{shown}"


def test_purpose_hint_names_the_save_button_as_it_is_now(page) -> None:
    """P9（2026-09-25）：那段话原先叫人去用「转 Excel 并存为本单料单」——那是 2026-09-16
    之前格式下拉里的一条，下拉简化成六条时它搬成了中栏一颗按钮，名字叫「存为本单料单」。
    照着一个已经不存在的名字去找，人只会以为这个功能没了。（话现在在框的悬停里，判据不变。）"""
    text = page._src_box.toolTip()                           # noqa: SLF001
    assert "转 Excel 并存为本单料单" not in text
    assert f"「{page._save_order_btn.text()}」" in text, text   # noqa: SLF001
    # 那颗按钮只在认出料单表之后才露出来，话里要说清先「按料单识别」
    assert f"「{page._recognize_btn.text()}」" in text, text    # noqa: SLF001


# ---------------------------------------------------------------- 没登录 ≠ 没文件

def test_not_logged_in_is_not_reported_as_no_files(page, monkeypatch) -> None:
    """2026-09-15 用户报「转格式读不了文件」：真因是公司库要登录才连（388d6f8），这台机器没登录，
    而页面把 DbUnavailable 吞成「文件夹里还没有文件」——对着一张没打开的库说它是空的。
    OSS 权限当天实测没问题。原因必须原样带给用户（铁律 6）。"""
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    monkeypatch.setattr(page, "order_context",
                        lambda: {"order_id": 7, "order_no": "JX-1", "customer": "甲", "project": "乙"})

    def refuse():
        raise DbUnavailable("这台机器还没登录过公司账号。公司数据库要登录之后才能连。")

    monkeypatch.setattr(db, "connect", refuse)
    page._exec_dialogs = False                                    # noqa: SLF001
    page._choose_order_file("any")                                # noqa: SLF001
    said = page._hint.text()                                      # noqa: SLF001
    assert "还没登录" in said, said
    assert "还没有" not in said or "文件夹里还没有" not in said, "不许把没登录说成没文件"


def test_menu_hint_goes_to_the_page_hint_bar(page, monkeypatch) -> None:
    """which='any'（转格式那个框的菜单）的话要落在这一页的提示条上。
    原先写的是 `which == "scan"` 才用 `_hint`，于是 'any' 的话全写到了「读图纠错」那边——
    人盯着转格式页，话却出现在另一个页签里（那个页签 2026-09-28 整个删了）。"""
    monkeypatch.setattr(page, "order_context", lambda: {"order_id": None})
    page._choose_order_file("any")                                # noqa: SLF001
    assert "合同号" in page._hint.text()                           # noqa: SLF001


# ---------------------------------------------------------------- 云端文件显示原名

def test_cloud_fetched_file_shows_its_registered_name(page, tmp_path) -> None:
    """从云端取回的文件在缓存里叫 <sha256>.xlsx（内容寻址）。左框与提示条要显示库里登记的原名，
    不然人看到的是一串哈希（2026-09-15 登录后端到端实测踩到）。"""
    cached = tmp_path / ("6e" * 32 + ".xlsx")
    cached.write_bytes(b"\xd0\xcf\x11\xe0")
    said = page.open_path(str(cached), name="20260911 奥特 苏州梦之缘 整单外协9.xlsx")
    assert said.startswith("20260911 奥特 苏州梦之缘 整单外协9.xlsx")
    assert page._src_box.display_name(str(cached)) == "20260911 奥特 苏州梦之缘 整单外协9.xlsx"   # noqa: SLF001
    assert "6e6e6e" not in page._hint.text()                             # noqa: SLF001 - 理由里也不许摆哈希
    assert "整单外协9" in page._hint.text()                               # noqa: SLF001
    # 拖进来的本机文件不传名字，照旧用文件名
    local = tmp_path / "料单.xls"
    local.write_bytes(b"\xd0\xcf\x11\xe0")
    page.open_path(str(local))
    assert page._src_box.display_name(str(local)) == "料单.xls"          # noqa: SLF001


# ---------------------------------------------------------------- 云端识别件按 id 回标

def test_cloud_source_file_id_reaches_save_to_order(page, tmp_path, monkeypatch) -> None:
    """从「这一单的文件里选（含云端）」打开的识别件带着 files.id；存为本单料单时要把它传给
    save_scan_as_order_material(source_file_id=)——云端取回的路径是 cache/ 那份，按路径回标
    review_status 必落空（2026-09-15，to_order 那边同日加的参数）。拖进来的本机文件没有 id，传 None。"""
    import bll.formats.to_order as to_order
    from bll.store import db

    cached = tmp_path / ("ab" * 32 + ".png")
    cached.write_bytes(b"x")
    # 不真识别；_source_path 本来由 _recognize_path 设，这里替它设上
    monkeypatch.setattr(page, "_recognize_path",
                        lambda p: setattr(page, "_source_path", p))
    page.open_path(str(cached), name="手写料单.png", file_id=37)
    page._table_data = _fake_table(selected=True)                     # noqa: SLF001
    page._reviewed_for = str(cached)                                  # noqa: SLF001
    monkeypatch.setattr(page, "order_context", lambda: {"order_id": 7, "order_no": "JX-1"})

    class _Conn:
        def close(self): pass

    monkeypatch.setattr(db, "connect", lambda: _Conn())
    seen = {}

    def fake_save(table, conn, *, order_id, source_path="", source_file_id=None):
        seen.update(order_id=order_id, source_path=source_path, source_file_id=source_file_id)
        return "", "假存"

    monkeypatch.setattr(to_order, "save_scan_as_order_material", fake_save)
    page._save_to_order()                                             # noqa: SLF001
    assert seen["source_file_id"] == 37 and seen["source_path"] == str(cached)

    # 拖进来的本机文件：没有 id
    local = tmp_path / "本机料单.png"
    local.write_bytes(b"x")
    page.open_path(str(local))
    page._table_data = _fake_table(selected=True)                     # noqa: SLF001
    page._reviewed_for = str(local)                                   # noqa: SLF001
    page._save_to_order()                                             # noqa: SLF001
    assert seen["source_file_id"] is None


# ------------------------------------------- 第二个框：选了要能留住（2026-09-16 用户报）

def _pdf(tmp_path):
    """真实文字版 PDF：samples/ 不在就跳过（真实客户数据，不进 git）。"""
    src = ROOT / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf"
    if not src.is_file():
        pytest.skip("samples/ 不在")
    return src


def test_picking_a_layout_sticks(page, tmp_path) -> None:
    """用户原话：「点了别的格式，但是切不过去」。

    病根：这个框的 currentIndexChanged 接的是 `_sync_convert_choices`，而它第一句
    就是 `_fill_option_combo()` —— clear() 一下就回到第 0 条「不指定」，signals 还是
    屏蔽着的，**一声都不吭**。表面是「切不过去」，真后果是他选了合同版式、
    转出来的却是不指定那条平表（前一天报的「文字一点都没提取出来」就是这么来的）。
    """
    page.refresh()
    page.open_path(str(_pdf(tmp_path)))
    combo = page._layout_combo                                        # noqa: SLF001
    i = combo.findData("contract")
    assert i > 0, "转 Excel 下面要有「加工承揽合同」这一条"
    combo.setCurrentIndex(i)
    assert combo.currentData() == "contract", "选了就要留住，不许弹回不指定"
    assert page._current_option() == "contract"                       # noqa: SLF001


def test_a_layout_comes_back_after_switching_targets(page, tmp_path) -> None:
    """合同只在「转 Excel」下面摆（模板本身是 xlsx）。切去转 PDF 再切回来要接着选上，
    不然一样是「他选了、我们没用」。"""
    page.refresh()
    page.open_path(str(_pdf(tmp_path)))
    combo = page._layout_combo                                        # noqa: SLF001
    combo.setCurrentIndex(combo.findData("contract"))
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("pdf"))  # noqa: SLF001
    assert page._current_option() != "contract", "转 PDF 出不了合同，这时不该还挂着它"
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))  # noqa: SLF001
    assert page._current_option() == "contract"                       # noqa: SLF001


def test_a_single_option_still_counts_as_chosen(page) -> None:
    """Excel 料单 + 转 DXF：第二个框里只有「编号图」一条，按「没得挑就藏起来」被藏了，
    而 `_current_option()` 原先拿那个「藏没藏」的标志当「有没有选过」，于是值成了空串，
    `_DXF_HANDLERS.get("")` 拿不到出口，`_on_confirm` 一声不吭地 return
    ——按钮亮着、点下去不出文件、提示条一个字不变（2026-09-16 对抗式复核查出）。
    """
    src = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
    if not src.is_file():
        pytest.skip("samples/ 不在")
    page.refresh()
    page.open_path(str(src))
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("dxf"))    # noqa: SLF001
    assert page._layout_combo.count() == 1                             # noqa: SLF001
    assert page._layout_combo.isHidden(), "只有一条时这个框仍然该藏起来"   # noqa: SLF001
    assert page._current_option() == "numbering", "藏起来不等于没选"      # noqa: SLF001


def test_the_box_stops_saying_it_is_still_reading(page, tmp_path) -> None:
    """左边那个框放文件时自己写「1 份文件，正在读…」，判完档得有人把它收掉——
    这一页判档只要几十毫秒，那句橙字却一直挂着（2026-09-16 截图看到的）。"""
    page.refresh()
    page.open_path(str(_pdf(tmp_path)))
    said = page._src_box._state.text()                                # noqa: SLF001
    assert "正在读" not in said, said
    assert "PDF" in said, said


# ---------------------------------------------------------------- 2026-09-25 P10：常驻的备注全砍

def test_products_column_has_no_persistent_note(page, tmp_path) -> None:
    """右栏底下那句「这一栏列本次在这一页转出来的文件。还没有转过。」砍了：怎么用进表的
    tooltip；第一份转出来时提示条**后面接一句**说它在哪儿——接而不是换，调用方刚写在
    提示条上的这一次转换的结果（缺项、提货方式认不出）不许被盖掉。"""
    from PySide6.QtWidgets import QLabel

    assert not hasattr(page, "_product_note")
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert not any("还没有转过" in t or "这一栏列本次" in t for t in texts), texts
    assert "拖到资源管理器" in page._products.toolTip()           # noqa: SLF001

    page._hint.setText("已转成一份合同，定金原件没写、空着。")       # noqa: SLF001
    page._add_product(str(tmp_path / "a.xlsx"), "Excel")           # noqa: SLF001
    said = page._hint.text()                                       # noqa: SLF001
    assert said.startswith("已转成一份合同，定金原件没写、空着。"), said
    assert "可以直接拖出去" in said
    page._add_product(str(tmp_path / "b.xlsx"), "Excel")           # noqa: SLF001
    assert page._hint.text().count("可以直接拖出去") == 1            # noqa: SLF001 - 第二份不再重复


def test_products_tooltip_names_the_save_button_by_its_real_text(page) -> None:
    """那句「选中后点「X」会登记进这一单并上云」点的名要取键上真写的字（2026-09-26 复核：
    原先写死「存进本单」，键上写的是「存进本单（云文件夹）」，人照着找不到）。"""
    label = page._save_btn.text()                                  # noqa: SLF001
    assert label and "（" in label, "这颗键上的字带着括号，正是写死的那句会对不上的地方"
    assert f"点「{label}」" in page._products.toolTip()             # noqa: SLF001
