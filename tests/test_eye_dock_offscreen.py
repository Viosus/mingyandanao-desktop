"""点眼睛冒四个泡、泡开小窗口（离屏）。2026-09-23 用户拍板；2026-09-25（P7）随眼睛浮到桌面上。

原话：「单击它的时候它头上会冒出四个泡，对话、格式、核对、工作台，点击就可以使用功能」，
外加对话 / 格式 / 核对三个小页面各自长什么样。泡上的字 2026-09-24 随页面改名成
明言AI / 整理 / 核对 / 工作台。

**这一份用例真正盯着的是「借了要还」**——小窗不自己写业务，它把三页上的控件借过来摆；
借了不还，那一页就从此少一块，而人会以为功能没了（同 `page_window` 那条
「关窗必须把页面还回去」）。所以每一条都比「原来在哪一格、stretch 多少、藏没藏」。

另外几条：
- 四个泡是只有图标的圆钮（2026-09-27 S6），读屏名就是那四个词，顺序也是用户说的那个顺序；
- 小窗与泡不许跑出眼睛那块屏的可用区（跑出去的那一半里可能正好是「确认转换」）；
- 核对那个小页面**不自动跑**，框里那句「正在读…」要跟着改掉（没人在读却说正在读是假话）；
- 泡与小窗上的字守纯文字铁律（这几个控件不在 `test_plain_text_ui` 的射程里，自己扫）；
- 2026-09-25 起小窗是**眼睛名下能拿焦点的工具窗**（不是 Popup）：Alt+F4 也得把借的东西还回去，
  从借来的那几件上点出来的对话框挂在小窗名下。

**对话借进小窗走眼睛右键的「打开小对话框」**（`_dock_chat`）：改版计划定稿，主窗口摆在桌面上时
「明言AI」那个泡开的是窗里右半边的明言AI 栏，不是小窗（那两条规矩锁在 test_eye_desktop_offscreen）。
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

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QBoxLayout,
    QComboBox,
    QLabel,
    QPushButton,
    QWidget,
)
from tests import probes_shell as ps

_app = QApplication.instance() or QApplication([])


#: 这一条用例建的主窗口（跑完由下面那个 fixture 关掉）
_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    """每条用例跑完把它建的主窗口关掉：眼睛、泡、小窗是桌面上的顶层窗（2026-09-25），
    关主窗口走 `EyeController.dispose`——还借走的东西、摘泡的应用级过滤器、停眼睛的计时器。
    主窗口本身照旧不攒着（见 `_win`），关完就放手。"""
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _win():
    """一条用例一扇窗（照 `test_v041_layout.py` 的 `win` fixture）。

    **不要把它们攒进一个模块级清单留到最后**：主窗口带着 12 个页面，一扇就是几十 MB，
    攒满一整个文件之后，后面所有用例都被这几十扇窗拖着走（实测整套 pytest 的常驻内存涨到 1.6GB）。
    `_OPEN` 只存到这一条跑完：fixture 关掉它、放手。关的时候眼睛那几扇桌面上的窗跟着藏起来、
    计时器停掉；万一有哪扇主窗口没关就被析构了，`destroyed` 连着的 hide / deleteLater 兜底。
    """
    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    _OPEN.append(win)
    return win


def _dock_chat(win) -> None:
    """把对话借进眼睛头上那扇小窗：眼睛右键「打开小对话框」（主窗口在不在桌面上都开小窗）。"""
    win._eye_ctl.on_eye_menu("chat")                         # noqa: SLF001
    assert win._dock.current_key() == "chat"                 # noqa: SLF001


def _inside(area: QRect, rect: QRect) -> bool:
    return (rect.x() >= area.x() and rect.y() >= area.y()
            and rect.x() + rect.width() <= area.x() + area.width()
            and rect.y() + rect.height() <= area.y() + area.height())


def _seat(widget: QWidget):
    """这件控件此刻坐在哪一格：(装着它的 layout, 下标, stretch, 藏没藏)。"""
    parent = widget.parentWidget()
    if parent is None or parent.layout() is None:
        return None
    stack = [parent.layout()]
    while stack:
        lay = stack.pop()
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item is None:
                continue
            if item.widget() is widget:
                stretch = lay.stretch(i) if isinstance(lay, QBoxLayout) else 0
                return (lay, i, stretch, widget.isHidden())
            sub = item.layout()
            if sub is not None:
                stack.append(sub)
    return None


def _seats(widgets):
    return {id(w): _seat(w) for w in widgets}


#: 对话借走之前可能摆着的三种样子（2026-09-24 改版）：收着 / 右边半屏 / 占满工作区（侧栏「明言AI」）
_CHAT_MODES = ("closed", "panel", "page")


def _put_chat(win, mode: str) -> None:
    """把对话摆成 `mode` 那个样子（启动时是收着的）。"""
    if mode == "panel":
        win.open_ai_panel(focus=False)
    elif mode == "page":
        win.show_chat_page(focus=False)
    _app.processEvents()
    assert win.chat_mode() == mode


# ---------------------------------------------------------------- 四个泡

def test_clicking_the_eye_pops_four_bubbles() -> None:
    win = _win()
    assert not win._bubbles.isVisible()                      # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert win._bubbles.isVisible()                          # noqa: SLF001
    # 圆钮上不写字（2026-09-27 改成图标圆钮），那四个词在读屏名里
    assert [b.accessibleName() for b in win._bubbles.buttons()] == [    # noqa: SLF001
        "明言AI", "整理", "核对", "新建订单文件夹", "工作台"]


def test_clicking_the_eye_again_puts_them_away() -> None:
    """再点一次眼睛：倒放那 180ms 的弹出动画再藏（2026-09-27 S6）；放完就不可见。"""
    win = _win()
    win._eye.clicked.emit()                                  # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert ps.animating(win._bubbles), "第二下该倒放动画收起来，不是立刻消失"  # noqa: SLF001
    win._bubbles._finish_now()                               # noqa: SLF001
    assert not win._bubbles.isVisible()                      # noqa: SLF001


def _chip_circles(bubbles) -> list:
    """四颗圆钮在屏幕上的 (圆心, 半径)（圆钮那扇窗四周有一圈留给阴影的空，不算）。

    圆心按 `宽 // 2` 算，不用 `rect().center()`——后者对 40 像素的方块给 19（Qt 的 right 是 l+w-1），
    差的那一像素会让「正落在锚点水平线上」那颗判成在上面。
    """
    out = []
    for btn in bubbles.buttons():
        centre = btn.mapToGlobal(QPoint(btn.width() // 2, btn.height() // 2))
        out.append((centre, min(btn.width(), btn.height()) / 2.0))
    return out


def _eye_disc(eye):
    """眼睛圆盘的 (圆心, 半径)，屏幕坐标——与圆钮摆位用的是同一份判据。"""
    from ui.widgets.eye_bubbles import eye_disc

    return eye_disc(eye)


def _clear_of_the_eye(bubbles, eye) -> None:
    """每颗圆钮整个在可用区里，而且一颗都不压到眼睛的圆盘（2026-09-27 环形排布）。"""
    anchor, eye_r = _eye_disc(eye)
    area = eye.area()
    for centre, r in _chip_circles(bubbles):
        assert _inside(area, QRect(int(centre.x() - r), int(centre.y() - r), int(2 * r), int(2 * r))), \
            "圆钮跑出屏幕了"
        dx, dy = centre.x() - anchor.x(), centre.y() - anchor.y()
        assert (dx * dx + dy * dy) ** 0.5 >= eye_r + r, "圆钮压到眼睛了"


def test_the_bubbles_ring_the_eye_from_above_and_stay_inside_the_screen() -> None:
    win = _win()
    win._eye.set_corner("br", (16, 96))                      # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles, eye = win._bubbles, win._eye                    # noqa: SLF001
    anchor, _eye_r = _eye_disc(eye)
    # 贴着右边时扇面往里转 30 度，最左那颗正落在锚点的水平线上，所以是「不低于」不是「高于」
    assert all(centre.y() <= anchor.y() for centre, _r in _chip_circles(bubbles)), \
        "头上有地方时扇面该朝上"
    assert bubbles.isWindow() and bubbles.parentWidget() is eye
    assert bubbles.layout() is None, "圆钮不用布局，位置由 eye_geometry.radial_layout 算"
    assert _inside(eye.area(), bubbles.geometry()), "圆钮那扇窗跑出屏幕了"
    _clear_of_the_eye(bubbles, eye)


def test_bubbles_flip_below_when_the_eye_is_at_the_top() -> None:
    """眼睛贴着屏幕顶时头上没地方——整个扇面翻到它脚下，别摆到屏幕外（摆出去等于没冒）。"""
    win = _win()
    win._eye.set_corner("tl", (16, 0))                       # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles, eye = win._bubbles, win._eye                    # noqa: SLF001
    anchor, _eye_r = _eye_disc(eye)
    assert all(centre.y() >= anchor.y() for centre, _r in _chip_circles(bubbles)), \
        "顶上放不下就该翻到下面"
    assert _inside(eye.area(), bubbles.geometry())
    _clear_of_the_eye(bubbles, eye)


def test_the_bubbles_go_away_when_one_is_picked() -> None:
    win = _win()
    win._eye.clicked.emit()                                  # noqa: SLF001
    win._bubbles.buttons()[1].click()                        # noqa: SLF001 - 「整理」
    assert not win._bubbles.isVisible()                      # noqa: SLF001
    assert win._dock.current_key() == "format"               # noqa: SLF001


# ---------------------------------------------------------------- 借了要还

def test_the_format_panel_borrows_and_gives_everything_back() -> None:
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    parts = page.compact_parts()
    watched = list(parts["body"]) + list(parts["foot"])
    before = _seats(watched)

    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    for widget in watched:
        assert widget.parentWidget() is not None
        # 借走了：此刻坐的不是原来那一格
        assert _seat(widget) != before[id(widget)]
    # 用户点名的那几件都在浮层里：放文件的框、选格式的下拉、转换规则那颗键
    assert page._src_box_w.isVisible()                       # noqa: SLF001
    assert page._fmt_combo.isVisible()                       # noqa: SLF001
    assert page._rules_btn.isVisible()                       # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    for widget in watched:
        assert _seat(widget) == before[id(widget)], "借走的没还回原来那一格"


@pytest.mark.parametrize("mode_before", _CHAT_MODES)
def test_the_chat_panel_borrows_the_whole_page_and_restores_the_splitter(mode_before) -> None:
    """对话页整页借进小浮层，分栏结构一动不动；收浮层时照借之前的样子摆回去。

    2026-09-24 改版起分栏只有两格 [工作区 | AI 栏]，对话在右边（原先三格、对话在最左）。
    借走期间右边那一格是个空壳：收起来（hide，不是宽 0），工作区铺满，内容区顶上那颗
    明言AI 开关也不许说「开着」。对话原先是收着 / 半屏 / 占满工作区哪一种，还回来就是哪一种。
    """
    win = _win()
    _put_chat(win, mode_before)
    chat = win._pages["chat"]                                # noqa: SLF001
    before = _seat(chat)
    sizes_before = list(win._split.sizes())                  # noqa: SLF001

    _dock_chat(win)
    assert win.chat_mode() == "dock"
    assert win._dock.isAncestorOf(chat), "对话页没进小窗"     # noqa: SLF001
    assert not win.is_chat_open(), "对话页借走了，右边那一格该收起来"
    assert win._chat_holder.isHidden(), "收起 = hide()，不是宽 0"  # noqa: SLF001
    assert win.is_workspace_open(), "对话借走了，工作区该铺满"
    assert win._split.count() == 2, "分栏永远两格"            # noqa: SLF001
    assert not win._content_header._chat_btn.isChecked(), \
        "对话浮在小页面里，顶上的开关还说右边开着"            # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    _app.processEvents()
    assert _seat(chat) == before, "对话页没还回壳里那一格"
    assert win._chat_holder.isAncestorOf(chat)               # noqa: SLF001
    assert win.chat_mode() == mode_before, "还回来没照借之前的样子摆"
    assert win._split.count() == 2                           # noqa: SLF001
    # 半屏那一格还回来是按五五分重算的，差一两个像素的取整不算没还（同 test_shell_layout 的 4px 容差）
    after = list(win._split.sizes())                         # noqa: SLF001
    assert all(abs(a - b) <= 4 for a, b in zip(after, sizes_before)), (after, sizes_before)


def test_going_to_a_page_gives_its_widgets_back_first() -> None:
    """有人要去那一页：先还回去，否则切过去看到的是缺了几块的页面。"""
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    before = _seat(page._boxes[0])                           # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    assert _seat(page._boxes[0]) != before                   # noqa: SLF001

    win._go("check")                                         # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._boxes[0]) == before                   # noqa: SLF001


def test_opening_another_bubble_closes_the_first_one() -> None:
    """同一个控件不可能同时在两个地方——开第二个先把第一个还了。"""
    win = _win()
    fmt = win._pages["format"]                               # noqa: SLF001
    before = _seat(fmt._src_box_w)                           # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    assert win._dock.current_key() == "check"                # noqa: SLF001
    assert _seat(fmt._src_box_w) == before                   # noqa: SLF001


def test_picking_the_same_bubble_twice_closes_the_panel() -> None:
    win = _win()
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    said = win._dock.open_for("format", win._eye)            # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert "收起" in said


def test_turning_the_eye_off_puts_the_panel_away(monkeypatch) -> None:
    """眼睛关掉了，从它身上长出来的那两层要收干净——借着不还那一页就空着一块。"""
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    before = _seat(page._src_box_w)                          # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001

    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"eye": {"enabled": False}})
    win._load_eye_position()                                 # noqa: SLF001
    assert win._eye.isHidden()                               # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._src_box_w) == before                  # noqa: SLF001


# ---------------------------------------------------------------- 核对那一页

def test_the_check_panel_does_not_run_by_itself(tmp_path) -> None:
    """这个小页面上人要的是一颗「核对」键。自动跑的话，放一份扫描件进去就先花几十秒
    打一次视觉模型，人还没点任何东西。"""
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    assert page._auto_box_check is True                      # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    assert page._auto_box_check is False                     # noqa: SLF001

    sample = tmp_path / "料单.csv"
    sample.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    page._boxes[0].add_paths([str(sample)])                  # noqa: SLF001
    assert not page._debounce.isActive(), "关掉自动核对之后不该还排着一拍"  # noqa: SLF001
    # 框里那句话要跟着改：没人在读却说「正在读」，是本仓最不想再有的那种假话
    assert "正在读" not in page._boxes[0]._state.text()      # noqa: SLF001
    # 只写几份文件（事实）；原先接「等你点「核对」」，是下一步（2026-09-28 铁律 12）
    assert page._boxes[0]._state.text() == "1 份文件"        # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert page._auto_box_check is True, "还回去要原样打开"   # noqa: SLF001


def test_the_check_panel_turns_into_a_report_and_back() -> None:
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    dock = win._dock                                         # noqa: SLF001
    assert dock._inputs.isVisible()                          # noqa: SLF001
    assert not dock._report.isVisible()                      # noqa: SLF001

    page.box_check_shown.emit(True)          # 跑完一次（真跑在 test_check_boxes 里锁着）
    assert not dock._inputs.isVisible(), "框和键该收起来"     # noqa: SLF001
    assert dock._report.isVisible(), "该换成那段报告"         # noqa: SLF001

    # 「改文件重核」回到框那一面，**一个字不说**（2026-09-28 铁律 12：原先「换完文件再点一次「核对」…」
    # 是下一步）
    for btn in dock._report.findChildren(QPushButton):       # noqa: SLF001
        if btn.text() == "改文件重核":
            btn.click()
            break
    assert dock._inputs.isVisible()                          # noqa: SLF001
    assert not dock._report.isVisible()                      # noqa: SLF001
    assert dock._note.text() == "" and dock._note.isHidden()  # noqa: SLF001


def test_a_failed_check_stays_on_the_boxes() -> None:
    """没出结果就留在框这一面：让人看得见自己放进去的是什么，别换成一张空报告。"""
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    page.box_check_shown.emit(False)
    assert win._dock._inputs.isVisible()                     # noqa: SLF001
    assert not win._dock._report.isVisible()                 # noqa: SLF001


def test_pressing_check_with_empty_boxes_says_so_and_stays() -> None:
    win = _win()
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    win._dock._run_btn.click()                               # noqa: SLF001
    assert win._dock._inputs.isVisible()                     # noqa: SLF001
    assert "空的" in win._dock._note.text()                  # noqa: SLF001


def test_adding_a_box_puts_it_in_the_panel_not_on_the_hidden_page() -> None:
    """浮层里点「增加核对框」，新框要出现在浮层里——出现在藏着的那一页上等于点了没反应。"""
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    before = len(page._boxes)                                # noqa: SLF001
    dock = win._dock                                         # noqa: SLF001
    for btn in dock._inputs.findChildren(QPushButton):       # noqa: SLF001
        if btn.text() == "增加核对框":
            btn.click()
            break
    assert len(page._boxes) == before + 1                    # noqa: SLF001
    new_box = page._boxes[-1]                                # noqa: SLF001
    assert dock.isAncestorOf(new_box), "新框没摆进浮层里"
    # 只说结果（铁律 12：原先接「框与框之间两两都会比对」，是说明）
    assert dock._note.text() == f"已经加到 {before + 1} 个框"  # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert page.isAncestorOf(new_box), "关掉浮层，新框要回到那一页上"


def test_the_panels_own_keys_carry_only_their_names() -> None:
    """小窗自己的几颗键（2026-09-28 铁律 12）：有字的键不配悬停说明；只有图标的「收起」悬停就是名字，
    不接「按 Esc 也一样」。借来的页面控件归各页自己的用例管，这里只看浮层自己建的那几颗。"""
    win = _win()
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    dock = win._dock                                         # noqa: SLF001
    own = [dock._full_btn, dock._run_btn]                    # noqa: SLF001
    own += [b for b in dock._inputs.findChildren(QPushButton) if b.text() == "增加核对框"]  # noqa: SLF001
    own += [b for b in dock._report.findChildren(QPushButton) if b.text() == "改文件重核"]  # noqa: SLF001
    assert len(own) == 4, [b.text() for b in own]
    for btn in own:
        assert btn.text() and btn.toolTip() == "", (btn.text(), btn.toolTip())
    close = dock._close_btn                                  # noqa: SLF001
    assert close.toolTip() == close.accessibleName() == "收起"
    win._dock.close_dock()                                   # noqa: SLF001


def test_a_panel_that_cannot_open_says_why_without_a_next_step() -> None:
    """借不到东西时那一句只说开不了与原因，不接「到工作台打开那一页一样能用」（铁律 12）。"""
    from ui.widgets import eye_dock as dock_mod

    assert dock_mod._CANT_UNKNOWN.startswith(dock_mod._CANT)          # noqa: SLF001
    assert "工作台" not in dock_mod._CANT_UNKNOWN                     # noqa: SLF001
    win = _win()
    said = win._dock.open_for("nope", win._eye)              # noqa: SLF001
    assert said.startswith(dock_mod._CANT) and win._dock.current_key() == ""  # noqa: SLF001


# ---------------------------------------------------------------- 摆位与大小

def test_the_panel_follows_a_screen_that_shrinks() -> None:
    """三个小页面都要跟着缩回眼睛那块屏的可用区——跑到屏外的那一半里可能正好是「确认转换」。
    2026-09-25 起跟的是屏幕（插拔屏、任务栏挪了），不再是主窗口的大小。"""
    small = QRect(0, 0, 520, 420)
    for key in ("chat", "format", "check"):
        win = _win()
        win._dock.open_for(key, win._eye)                    # noqa: SLF001
        ps.set_screens_provider(win._eye_ctl, lambda: [("", QRect(small))])   # noqa: SLF001
        win._eye_ctl.on_screens_changed()                    # noqa: SLF001
        dock = win._dock                                     # noqa: SLF001
        assert _inside(small, dock.geometry()), (key, dock.geometry())
        assert _inside(small, win._eye.geometry()), key      # noqa: SLF001
        win._dock.close_dock()                               # noqa: SLF001


# ---------------------------------------------------------------- 纯文字

def test_the_new_surfaces_are_plain_text() -> None:
    """铁律 5：界面文字里不许有 emoji 与象形字符。判据取 `test_plain_text_ui` 那一份，
    不另写——两处各写一份判据的下场本仓记了一整页。"""
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    win = _win()
    win._eye.clicked.emit()                                  # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001

    texts: list[str] = []

    def collect(root) -> None:
        for widget in [root, *root.findChildren(QWidget)]:
            for getter in ("text", "toolTip", "placeholderText", "windowTitle",
                           "accessibleName"):
                fn = getattr(widget, getter, None)
                if callable(fn):
                    texts.append(str(fn() or ""))
            if isinstance(widget, QComboBox):
                texts.extend(widget.itemText(i) for i in range(widget.count()))
            if isinstance(widget, QLabel):
                texts.append(widget.text())

    # 眼睛名下的每一扇窗都算（泡、小窗）——它们现在是各自的顶层窗；眼睛不说话，没有说话气泡可扫
    for root in (win._bubbles, win._dock, win._eye):         # noqa: SLF001
        collect(root)
    win._dock.close_dock()                                   # noqa: SLF001
    _dock_chat(win)                                          # 对话借进来时面板头那几颗键也扫
    collect(win._dock)                                       # noqa: SLF001
    for text in texts:
        assert not _pictograph_in(text), f"界面文字里有象形字符: {text!r}"
        # Markdown 记号同样禁（`test_plain_text_ui` 扫的是同一份名单）：
        # 星号会原样印在界面上，也会跟着「复制核对报告」被发出去
        for marker in _MARKDOWN_MARKERS:
            assert marker not in text, f"界面文字里有 Markdown 记号 {marker!r}: {text!r}"


@pytest.mark.parametrize("mode_before", _CHAT_MODES)
def test_expanding_the_chat_column_while_it_is_docked_really_expands_it(mode_before) -> None:
    """对话浮着的时候，明言AI 开关没按下（右边的栏收着）——按下去必须真的看见对话。
    （原先判的是悬停写着「打开」；2026-09-28 铁律 12 起悬停只是名字，开没开由按下态说。）

    照常走的话会先「还回来」（照借之前的样子摆回去，可能正是开着的）再收一次，
    人点了「打开」对话反而整个不见了。2026-09-24 改版起这颗键从阶段条挪到内容区顶上那条
    细栏（ContentHeader），打开 = 右边半屏；借之前是哪种样子都一样。
    """
    win = _win()
    _put_chat(win, mode_before)
    _dock_chat(win)
    assert not win.is_chat_open()
    assert not win._content_header._chat_btn.isChecked()     # noqa: SLF001

    assert win.toggle_chat() is True
    _app.processEvents()
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert win._chat_holder.isAncestorOf(win._chat)          # noqa: SLF001
    assert win.chat_mode() == "panel", "该在右边半屏打开"
    assert win.chat_width() > 0 and win._chat.isVisible(), \
        "点了「打开明言AI」，AI 栏却是空的"                    # noqa: SLF001
    assert win._content_header._chat_btn.isChecked()         # noqa: SLF001


def test_the_docked_chat_never_clips_its_right_column() -> None:
    """眼睛那扇小窗缺省 400px 宽：人在里面点开功能栏，列**不许伸出页面**、发送键要整个在页面里
    （2026-09-26 复核实见：列定死 240px，在小窗里右边被裁掉一截）。装不下就整列藏起来
    ——不许第三种「露着、裁掉一截」。藏起来时不写字（2026-09-28 铁律 12：原先那句
    「太窄」的说明删了）。
    """
    from bll.widgets.theme import T

    win = _win()
    _dock_chat(win)
    chat = win._pages["chat"]                                # noqa: SLF001
    assert chat.width() <= T.px(400), f"小窗里的对话页比缺省的 400px 还宽：{chat.width()}"
    chat._toggle_side_panel()                                # noqa: SLF001
    _app.processEvents()
    root = chat.layout()
    main, col = root.itemAt(0).widget(), root.itemAt(1).widget()
    send = chat._send_btn                                    # noqa: SLF001
    right = send.mapTo(chat, send.rect().bottomRight()).x()
    assert 0 < right < chat.width(), f"发送键被裁掉了：右边缘 {right}，页宽 {chat.width()}"
    if col.isHidden():
        assert chat._hint.text() == "", "列藏起来不写说明（铁律 12）"  # noqa: SLF001
    else:
        assert col.geometry().right() < chat.width(), f"列伸出页面了：{col.geometry()} 页宽 {chat.width()}"
        assert main.geometry().right() <= col.x(), "消息列压到列底下去了"
        assert chat._side_panel.width() == col.width(), "功能栏没跟着列的宽走"  # noqa: SLF001
        assert chat._hint.text() == "", "列明明摆出来了，还说太窄"      # noqa: SLF001
    chat._toggle_side_panel()                                # noqa: SLF001


def test_asking_ai_from_a_table_goes_to_the_docked_chat() -> None:
    """对话正浮在小页面里时，右键「问 AI」填在那儿——别把人正用着的浮层收掉。"""
    win = _win()
    _dock_chat(win)
    win._ask_ai("这一单的料单有几行？")                        # noqa: SLF001
    assert win._dock.current_key() == "chat", "浮层被收掉了"  # noqa: SLF001
    assert "料单" in win._chat._input.toPlainText()          # noqa: SLF001


def test_the_how_to_sentence_follows_the_mode() -> None:
    """「这几个框该怎么用」那句话：两种模式下都不写（2026-09-28 铁律 12）。

    原先换模式时换上「放下就自动核对」/「然后点「核对」」两句用法说明，都删了；
    浮层借走、还回去，提示条上都不许冒出这两句。空框点「核对」只说结果。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001

    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    assert "点「核对」" not in page._hint.text()               # noqa: SLF001
    assert "自动核对" not in page._hint.text()                # noqa: SLF001
    win._dock._run_btn.click()          # 空框：这条路也不许说「自动」  # noqa: SLF001
    assert "自动核对" not in page._hint.text()                # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001


def test_a_real_check_keeps_its_own_sentence() -> None:
    """跑完一次核对之后提示条上写的是「不写进数据库」那句——**换模式不许把它抹掉**，
    那句比「该怎么用」要紧得多。"""
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    page._hint.setText("按框比对是即时的，不写进数据库（要留档请用「订单云文件夹」）。")  # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    assert "不写进数据库" in page._hint.text()                # noqa: SLF001


def test_a_broken_panel_size_in_the_config_still_opens(monkeypatch) -> None:
    """ui.yaml 被写歪（负数、空、写成字符串）也得开得出来——开成一个看不见的点
    就是「点了没反应」，而那正是这一整笔要治的病。"""
    import bll.config as cfg_mod

    from bll.widgets.theme import T

    for bad in ({"width": -5, "height": 0}, {"width": "abc"}, {"width": None}):
        monkeypatch.setattr(cfg_mod, "load_ui_config",
                            lambda bad=bad: {"eye": {"enabled": True, "panel": bad}})
        win = _win()
        win._dock.open_for("format", win._eye)               # noqa: SLF001
        assert win._dock.width() >= 200 and win._dock.height() >= 160, bad
        win._dock.close_dock()                               # noqa: SLF001

    # 半屏那一种：占几成写歪了（不是数、负数、大于 1）也得开得出来，而且不许比屏幕还宽
    for ratio in ("abc", -1, 5):
        monkeypatch.setattr(cfg_mod, "load_ui_config",
                            lambda ratio=ratio: {"eye": {"enabled": True,
                                                         "panel": {"half_ratio": ratio}}})
        win = _win()
        win._dock.open_for("chat", win._eye, mode="half")    # noqa: SLF001
        area = win._eye.area()                               # noqa: SLF001
        assert T.px(240) <= win._dock.width() <= area.width(), ratio     # noqa: SLF001
        assert win._dock.height() == area.height(), ratio    # noqa: SLF001
        win._dock.close_dock()                               # noqa: SLF001


def test_a_file_dropped_into_the_docked_chat_shows_a_card(tmp_path) -> None:
    """小对话框里放文件要看得见那张卡片。

    浮层里装的就是对话页本人，所以这一条真正证明的是「借过来之后它照常干活」
    ——卡片、后面那条登记上云的链一样都没换（2026-12-13 起放进来就登记，卡片上没有键）。
    """
    from ui.widgets.file_drop import FileDropCard

    win = _win()
    _dock_chat(win)
    chat = win._pages["chat"]                                # noqa: SLF001
    sample = tmp_path / "料单.csv"
    sample.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")

    chat.offer_files([str(sample)])
    cards = chat.findChildren(FileDropCard)
    assert cards, "文件卡片没出来"
    assert win._dock.isAncestorOf(cards[0]), "卡片不在小页面里"  # noqa: SLF001
    assert "让 AI 读" not in [b.text() for b in cards[0].findChildren(QPushButton)]
    assert cards[0]._status.text(), "放进来就登记：卡片最下面一行要写到哪了 / 结果"   # noqa: SLF001


def test_every_borrowed_check_widget_lands_back_in_its_own_slot() -> None:
    """同一条 layout 里借走好几件时，**每一件**都要回原格，不能只有第一件对。

    核对页那一排是 [框1, 框2, 撑开的空白]：还错顺序的话第二个框会落到空白后面，
    贴在最右边——而它的下标与 stretch 看上去还都是对的，光看第一个框发现不了。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    watched = [*page._boxes, page._table,                    # noqa: SLF001
               page._report_btn, page._busy]                 # noqa: SLF001
    before = _seats(watched)

    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    win._dock.close_dock()                                   # noqa: SLF001
    for widget in watched:
        assert _seat(widget) == before[id(widget)]

    # 浮层里加出来的框，关掉之后要排在原有那几个后面、且在末尾那段空白之前
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    for btn in win._dock._inputs.findChildren(QPushButton):  # noqa: SLF001
        if btn.text() == "增加核对框":
            btn.click()
            break
    added = page._boxes[-1]                                  # noqa: SLF001
    win._dock.close_dock()                                   # noqa: SLF001
    seats = [_seat(b) for b in page._boxes]                  # noqa: SLF001
    assert [s[1] for s in seats] == list(range(len(page._boxes))), seats  # noqa: SLF001
    assert _seat(added)[1] == len(page._boxes) - 1           # noqa: SLF001


def test_a_file_the_ai_made_shows_up_in_the_small_chat(tmp_path) -> None:
    """用户点名的那一句：「它也会直接给输出的文件」——做好的文件要摆在小对话框里，
    带一颗「打开」。摆在别处等于没交付（2026-09-15 起「打开导出目录」那一族按钮全删了）。"""
    from ui.widgets.file_drop import FileResultCard

    win = _win()
    _dock_chat(win)
    chat = win._pages["chat"]                                # noqa: SLF001
    made = tmp_path / "加工承揽合同.xlsx"
    made.write_bytes(b"x")

    chat._on_file_ready({"name": made.name, "note": "已登记进档案",  # noqa: SLF001
                         "file_id": 7, "path": str(made)})
    cards = chat.findChildren(FileResultCard)
    assert cards, "做好的文件没摆出来"
    assert win._dock.isAncestorOf(cards[-1]), "卡片不在小页面里"   # noqa: SLF001
    assert "打开" in [b.text() for b in cards[-1].findChildren(QPushButton)]


def test_the_right_click_shortcut_opens_and_never_closes() -> None:
    """眼睛右键那条写的是「打开小对话框」——按两次也还是开着。

    顺手把它当成开关的话，按了「打开」反而把它关掉了（说的和做的不是一回事）。
    """
    win = _win()
    win._eye.menu_action.emit("chat")                        # noqa: SLF001
    assert win._dock.current_key() == "chat"                 # noqa: SLF001
    win._eye.menu_action.emit("chat")                        # noqa: SLF001
    assert win._dock.current_key() == "chat"                 # noqa: SLF001


def test_every_bubble_leads_somewhere() -> None:
    """四个泡的 key 与浮层认得的那几个必须对得上。

    key 列在两个模块里（eye_bubbles.BUBBLES 与 eye_dock._TITLE），加一个泡却忘了另一边，
    表现是「点了那个泡，底栏说『没有叫 xxx 的页面』」——本仓为「同一件事两处各写一份」
    吃过好几次亏，这一条就是那道钉子。
    """
    from ui.widgets.eye_bubbles import EyeBubbleMenu
    from ui.widgets.eye_dock import _TITLE

    win = _win()
    keys = EyeBubbleMenu.keys()
    assert keys == ["chat", "format", "check", "new_folder", "workbench"]
    for key in keys:
        if key == "workbench":
            continue
        if key == "new_folder":
            # 不是哪一页：小窗按 key 向壳层要的是那块面板（2026-10-08）
            assert key in _TITLE and win._eye_ctl._dock_part(key) is not None   # noqa: SLF001
            continue
        assert key in _TITLE, f"泡「{key}」没有对应的小页面标题"
        assert key in win._pages, f"泡「{key}」指的页面不存在"     # noqa: SLF001
    assert set(_TITLE) <= set(keys), "浮层认得的 key 里有泡上没有的"


def test_a_real_mouse_click_on_a_bubble_actually_opens_the_panel() -> None:
    """**走窗口系统那条路**点泡，不是 btn.click()。

    2026-09-23 对抗式复核实跑逮到的那条：真鼠标按下时 Qt 第一个 notify 的是
    QWidgetWindow（QWindow，不是 QWidget），泡那道「点了别处就收起来」的过滤器
    照着它找不到爹，于是按下那一刻泡就没了、松手时按钮已经不在——四个泡点哪个
    都没反应，而所有 `btn.click()` 的用例照样全绿（那条路不经过应用级过滤器）。
    这一条必须走 windowHandle，别改回 btn.click()。2026-09-25 起泡是眼睛名下自己的一扇窗，
    点的是**泡那扇窗**的 windowHandle（点「整理」：主窗口在桌面上时它开小窗）。
    """
    from PySide6.QtTest import QTest

    win = _win()
    QTest.qWaitForWindowExposed(win)
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles = win._bubbles                                   # noqa: SLF001
    QTest.qWaitForWindowExposed(bubbles)
    _app.processEvents()
    assert not bubbles.isHidden()

    btn = bubbles.buttons()[1]                               # 「整理」
    at = btn.mapTo(bubbles, btn.rect().center())
    QTest.mouseClick(bubbles.windowHandle(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(at.x(), at.y()))
    _app.processEvents()
    assert win._dock.current_key() == "format", "真鼠标点了泡，小窗没开出来"  # noqa: SLF001


def test_a_real_mouse_click_on_the_eye_toggles_the_bubbles() -> None:
    """同一条路的另一半症状：连点两次眼睛，泡要收得起来。点的是**眼睛那扇窗**的 windowHandle，
    别改回 btn.click()（理由同上一条）。两次分开的点击不会被当成双击（QTest 每次松手之后
    都把双击间隔让过去了）。"""
    from PySide6.QtTest import QTest

    win = _win()
    QTest.qWaitForWindowExposed(win)
    eye = win._eye                                           # noqa: SLF001
    QTest.qWaitForWindowExposed(eye)
    _app.processEvents()
    at = eye.rect().center()
    for expect in (True, False):
        QTest.mouseClick(eye.windowHandle(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(at.x(), at.y()))
        _app.processEvents()
        if not expect:
            win._bubbles._finish_now()                       # noqa: SLF001 - 第二下是倒放动画再藏，跳到头再看
        assert (not win._bubbles.isHidden()) is expect       # noqa: SLF001


def test_hiding_the_eye_from_its_menu_also_puts_the_panel_away() -> None:
    """右键「不显示眼睛助手」要把从眼睛长出来的两层都收干净。

    只藏眼睛的话：浮层还浮着、唤它的那只眼睛已经不在，而那一页一直缺着几块
    （2026-09-23 对抗式复核实跑逮到；老用例盯的是 `_load_eye_position`，恰好绕开了
    人真正会点的那条路）。
    """
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    before = _seat(page._src_box_w)                          # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001

    win._eye.menu_action.emit("hide")                        # noqa: SLF001
    assert win._eye.isHidden()                               # noqa: SLF001
    assert win._bubbles.isHidden()                           # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._src_box_w) == before                  # noqa: SLF001


def test_the_second_check_click_keeps_its_promise(tmp_path) -> None:
    """上一次还在跑时再点「核对」，页面说「跑完会自动再对一遍」——那一遍必须真跑。

    手动模式下 `_schedule_check` 是空操作，兑现那句承诺的路原先是断的：
    屏幕上写着还会再对一遍，人就不会再点，而他改过的文件根本没进过这一趟。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    sample = tmp_path / "料单.csv"
    sample.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    page._boxes[0].add_paths([str(sample)])                  # noqa: SLF001

    page._box_worker = object()          # 假装上一次还在跑     # noqa: SLF001
    said = page.run_box_check()
    assert "还在跑" in said
    assert page._box_rerun_pending is True                   # noqa: SLF001

    ran: list[str] = []
    page.run_box_check = lambda: ran.append("跑了") or "跑了"  # type: ignore[method-assign]
    page._clear_box_worker()                                 # noqa: SLF001
    assert ran == ["跑了"], "承诺了再对一遍，结果一遍都没跑"


def test_a_page_open_in_its_own_window_is_not_torn_in_half() -> None:
    """那一页已经被拎到单独窗口里时，泡要如实拒绝，不许把那扇窗掏空。"""
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    win.open_in_window("format")
    before = _seat(page._src_box_w)                          # noqa: SLF001

    win._eye_ctl.on_bubble_picked("format")                  # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._src_box_w) == before, "那扇窗被掏空了"  # noqa: SLF001
    win._return_page("format")                               # noqa: SLF001


def test_a_new_box_lands_after_the_boxes_even_if_one_was_removed() -> None:
    """人在浮层里从框自己的菜单去掉一个框之后，再「增加核对框」，新框仍要排在框那一摞里。

    按「浮层接过几个框」数是不行的——去掉框这件事浮层收不到任何通知，
    下一个新框就会插到「核对 / 增加核对框」那一排底下去
    （2026-09-23 对抗式复核实跑逮到）。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    dock = win._dock                                         # noqa: SLF001

    add = next(b for b in dock._inputs.findChildren(QPushButton)   # noqa: SLF001
               if b.text() == "增加核对框")
    add.click()
    add.click()
    assert len(page._boxes) == 4                             # noqa: SLF001
    page.remove_box(page._boxes[1])                          # noqa: SLF001
    add.click()

    col = dock._box_col                                      # noqa: SLF001
    alive = {id(b) for b in page._boxes}                     # noqa: SLF001
    rows = [i for i in range(col.count())
            if col.itemAt(i).widget() is not None and id(col.itemAt(i).widget()) in alive]
    keys_row = next(i for i in range(col.count()) if col.itemAt(i).layout() is not None)
    assert rows, "框都不见了"
    assert max(rows) < keys_row, "新框排到那一排按钮下面去了"


def test_the_small_report_shows_every_row() -> None:
    """浮层里**整份报告都摆出来**：分区那三颗键留在藏着的那一页上，这里一颗都没有。

    不解开筛选的话，报告自己写着「没核成的 N 类。下面逐条摆出来」，而那 N 类一行都不摆
    ——借来的「复制核对报告」出的又是完整的，同一个小页面上屏幕与剪贴板对不上
    （2026-09-23 对抗式复核用真文件实跑逮到：30 行里藏了 7 行）。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    before = page._filter                                    # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001

    rows = [{"severity": "error", "rule_id": "r1", "message": "要处理的一条",
             "where_text": "", "expected": "", "actual": ""},
            {"severity": "cannot_check", "rule_id": "r2", "message": "没核成的一条",
             "where_text": "", "expected": "", "actual": ""}]
    page._show_findings(rows)                                # noqa: SLF001
    hidden = [i for i in range(page._table.rowCount())       # noqa: SLF001
              if page._table.isRowHidden(i)]                 # noqa: SLF001
    assert page._table.rowCount() > 0                        # noqa: SLF001
    assert hidden == [], f"浮层里还藏着 {len(hidden)} 行"

    win._dock.close_dock()                                   # noqa: SLF001
    assert page._filter == before, "还回去要把这一页的筛选复位"  # noqa: SLF001


def test_files_left_unchecked_go_back_to_the_pages_own_rule(tmp_path) -> None:
    """在浮层里放了文件却一次没核就收起来：那一页的规矩是「放下就自动核对」，
    收起时要把这一趟交回去。

    不补这一下的话，那两份单据一次都没核过，也没有一个字说过。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001
    sample = tmp_path / "料单.csv"
    sample.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    page._boxes[0].add_paths([str(sample)])                  # noqa: SLF001
    assert page._boxes[0]._state.text() == "1 份文件", "浮层里不自动跑：不许写「正在读」"  # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert page._debounce.isActive(), "收起浮层之后没人管这几份文件了"  # noqa: SLF001


@pytest.mark.parametrize("mode_before", _CHAT_MODES)
def test_navigating_while_the_chat_floats_is_not_swallowed(mode_before) -> None:
    """对话浮着的时候切去别的页面，收浮层时只补对话那一格，人切去的那一页要还摆在眼前。

    接替原先那条「对话浮着的时候开索引栏，收浮层时索引要还在」（索引栏 2026-09-24 改版退休，
    快速跳转与分栏两格的口径见 test_quick_search.py、test_shell_layout_offscreen.py）。
    意图不变：原先是把折叠前那一整份分栏尺寸灌回去，中间人做过的事（那时是开索引、拖分隔条，
    现在是切页面）被静默抹掉。
    page 那一格是改版当天写这条用例时逮到的：对话借之前占满工作区，借着的时候切去核对页，
    收浮层时照记下的 page 把工作区又藏掉了（不借的时候离开明言AI 页，对话是跟着收起的）。
    """
    win = _win()
    _put_chat(win, mode_before)
    _dock_chat(win)
    win._go("check")                                         # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "check"
    assert win._dock.current_key() == "chat", "切页面不该把浮着的对话收掉"  # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    _app.processEvents()
    assert win._chat_holder.isAncestorOf(win._chat), "对话没还回壳里那一格"  # noqa: SLF001
    assert win.current_page_key() == "check", "收浮层把人切去的那一页换掉了"
    assert win.is_workspace_open(), "收浮层把人切去的那一页盖住了"
    if mode_before == "panel":
        assert win.chat_mode() == "panel", "对话那一格没补回来"
        assert win.chat_width() > 0
    else:
        assert win.chat_mode() == "closed", "原先收着 / 人已经离开明言AI 页，还回来不该自己打开"


def test_the_chat_header_inside_the_dock_speaks_for_the_dock() -> None:
    """借在浮窗里时，对话面板头换成浮窗那一套：「收起」收的是浮窗，「在工作台打开」真打开。

    改版当天复核逮到：借走时没人把面板头切到 dock，它还是 panel 那一套，「收起」去收一个
    此刻本来就藏着的右栏——点了什么都不发生。
    """
    win = _win()
    _put_chat(win, "panel")
    _dock_chat(win)
    _app.processEvents()
    assert ps.host_mode(win._chat) == "dock"                   # noqa: SLF001
    win._chat._header._collapse_btn.click()                  # noqa: SLF001
    _app.processEvents()
    assert win._dock.current_key() == "", "「收起」没收浮窗"  # noqa: SLF001
    assert win.chat_mode() == "panel" and ps.host_mode(win._chat) == "panel"  # noqa: SLF001

    _dock_chat(win)
    win._chat._header._open_full_btn.click()                 # noqa: SLF001
    _app.processEvents()
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert win.is_chat_open() and win._chat_holder.isAncestorOf(win._chat)  # noqa: SLF001


def test_the_file_list_inside_a_borrowed_box_is_actually_visible(tmp_path) -> None:
    """框里那张文件清单在浮层里要真的画得出来。

    `CheckDropBox` 里那张清单是 (Expanding, Ignored)——它指望外面给高度。一放文件、
    空框提示被藏起来，整个框的 sizeHint 塌成 52px（跟装了几份文件无关），清单就是 0 高：
    放了哪几份、每份是什么、为什么没读，一个字都不画（2026-09-23 对抗式复核实测）。
    那几行恰恰是这条链上最要紧的交代通道。
    """
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    page._exec_dialogs = False                               # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    a = tmp_path / "料单甲.csv"
    b = tmp_path / "料单乙.csv"
    for f in (a, b):
        f.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    page.open_paths([str(a), str(b)])
    for _ in range(3):
        _app.processEvents()

    box = page._src_box_w                                    # noqa: SLF001
    lst = box._list                                          # noqa: SLF001
    assert lst.count() == 2, "两份文件没都列出来"
    assert lst.height() > 40, f"文件清单高 {lst.height()}px，等于没画"
    last = lst.visualItemRect(lst.item(lst.count() - 1))
    assert last.bottom() <= lst.height(), "最后一行落在可视区外面"


@pytest.mark.parametrize("scale", [1.0, 1.15, 1.3])
def test_four_files_fit_in_the_format_box_without_scrolling(tmp_path, scale) -> None:
    """2026-12-07 用户：「明言小眼睛的小整理界面现在在文件框里默认显示两个文件，看起来不方便，
    要改到起码能显示四个文件」。三档字号下放四份，清单里四行都在可视区里、不用在框里滚。"""
    from bll.widgets import theme
    from ui.styles.loader import reload_app_styles

    theme.set_font_scale(scale)
    reload_app_styles(_app)
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    page._exec_dialogs = False                               # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    files = []
    for i in range(4):
        f = tmp_path / f"料单{i}.csv"
        f.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
        files.append(str(f))
    page.open_paths(files)
    for _ in range(4):
        _app.processEvents()

    lst = page._src_box_w._list                              # noqa: SLF001
    assert lst.count() == 4
    last = lst.visualItemRect(lst.item(3))
    assert last.bottom() <= lst.viewport().height(), (
        f"字号 {scale}：第四份落在可视区外面（清单高 {lst.viewport().height()}，第四行下沿 {last.bottom()}）")
    win._dock.close_dock()                                   # noqa: SLF001


def test_the_box_rows_setting_is_clamped() -> None:
    from ui.widgets.eye_dock import _BOX_ROWS_RANGE, PANEL_DEFAULT

    assert _BOX_ROWS_RANGE[0] >= 3, "铁律 13：少于三行等于没压"
    assert _BOX_ROWS_RANGE[0] <= PANEL_DEFAULT["min_box_rows"] <= _BOX_ROWS_RANGE[1]


def test_the_old_fixed_floor_was_too_short_for_four_files() -> None:
    """钉住改法确实有用：原先只压 `min_box_height`（150），四份文件要的高度比它高。"""
    from bll.widgets import theme as T
    from ui.widgets.eye_dock import PANEL_DEFAULT

    win = _win()
    box = win._pages["format"]._src_box_w                     # noqa: SLF001
    assert box.rows_room(4) > T.px(PANEL_DEFAULT["min_box_height"])


def test_the_panel_config_matches_the_code_default() -> None:
    """`eye.panel` 那一段的每一格都是限值，要在 config 里；代码层必须有同样一份缺省。

    升级上来的机器那份 ui.yaml 是当初写出来的，新加的键一行都读不到——只认配置的话，
    浮层在那些机器上会开成一个看不见的点、框里的文件清单也压不住高度，而一个字都不说
    （这个坑本仓踩过六次）。**两份必须逐格相等。**
    """
    import yaml

    from ui.widgets.eye_dock import PANEL_DEFAULT

    text = (ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8")
    got = ((yaml.safe_load(text) or {}).get("eye") or {}).get("panel") or {}
    assert "min_box_height" in got and "min_box_rows" in got
    assert got == PANEL_DEFAULT


def test_the_page_you_are_looking_at_is_not_hollowed_out() -> None:
    """人正开着那一页时点同名的泡：如实拒绝，别把他眼前那一页掏空。

    与「那一页开在单独窗口里」是同一条规矩的两半（2026-09-23 对抗式复核两半都逮到）。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    win._go("check")                                         # noqa: SLF001
    before = _seat(page._boxes[0])                           # noqa: SLF001

    win._eye_ctl.on_bubble_picked("check")                   # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._boxes[0]) == before, "眼前那一页被掏空了"  # noqa: SLF001

    # 切去别的页面之后照常开得出来
    win._go("orders")                                        # noqa: SLF001
    win._eye_ctl.on_bubble_picked("check")                   # noqa: SLF001
    assert win._dock.current_key() == "check"                # noqa: SLF001


def test_closing_the_panel_does_not_restore_stale_severity_counts() -> None:
    """还回去时不许把「借之前那一次」的级别覆盖回来——那会让三颗分区键报假数。

    `_severities` 是**这一次跑出来的发现有哪些级别**，由 `_show_findings` 每次重算；
    存下来再还回去，等于用旧的级别去配新的结果（这条是修「报告被藏了 7 行」时
    自己引进来的，复核当场逮到）。
    """
    win = _win()
    page = win._pages["check"]                               # noqa: SLF001
    page._show_findings([])                                  # noqa: SLF001
    win._dock.open_for("check", win._eye)                    # noqa: SLF001

    rows = [{"severity": "error", "rule_id": "r1", "message": "一条错误",
             "where_text": "", "expected": "", "actual": ""}]
    page._show_findings(rows)                                # noqa: SLF001
    assert page._severities == ["error"]                     # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert page._severities == ["error"], "还回去把这一次的级别覆盖掉了"  # noqa: SLF001


# ---------------------------------------------------------------- 2026-09-25：小窗是眼睛名下的一扇窗


def test_the_dock_is_a_focusable_tool_window() -> None:
    """小窗里要打字：它是能拿焦点的工具窗——**不是 Popup**（会抓走键盘），也不设「不抢焦点」
    「显示时不激活」（那样小对话框里打不了字）。它挂在眼睛名下（跟着眼睛活、摆在它上面）。"""
    win = _win()
    dock = win._dock                                         # noqa: SLF001
    assert dock.isWindow() and dock.parentWidget() is win._eye   # noqa: SLF001
    assert dock.windowType() == Qt.WindowType.Tool
    assert dock.windowType() != Qt.WindowType.Popup
    assert not bool(dock.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
    assert not dock.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not dock.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), "小窗不透明（D5）"


def test_alt_f4_on_the_dock_gives_everything_back() -> None:
    """Alt+F4 / 别处调了 close()：照样把借走的东西还回去（原先它是子控件，没有这条路）。"""
    win = _win()
    page = win._pages["format"]                              # noqa: SLF001
    before = _seat(page._src_box_w)                          # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    assert _seat(page._src_box_w) != before                  # noqa: SLF001
    win._dock.close()                                        # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert _seat(page._src_box_w) == before, "Alt+F4 关了小窗，借走的没还"  # noqa: SLF001


def test_dialogs_from_a_borrowed_page_belong_to_the_dock() -> None:
    """借给小窗时，那一页点出来的对话框与菜单挂在小窗名下；还回去之后挂回页面自己。"""
    win = _win()
    for key in ("format", "check"):
        page = win._pages[key]                               # noqa: SLF001
        assert page.dialog_parent() is page
        win._dock.open_for(key, win._eye)                    # noqa: SLF001
        assert page.dialog_parent() is win._dock, key        # noqa: SLF001
        win._dock.close_dock()                               # noqa: SLF001
        assert page.dialog_parent() is page, key


def test_same_key_other_mode_switches_instead_of_closing() -> None:
    """同一个小页面换一种样子是「换」，不是「关」——小对话窗撑成半屏，里面的话一句不丢。"""
    win = _win()
    _dock_chat(win)
    dock = win._dock                                         # noqa: SLF001
    assert dock.mode() == "compact"
    said = dock.open_for("chat", win._eye, mode="half")      # noqa: SLF001
    assert dock.current_key() == "chat" and dock.mode() == "half", said
    assert "半屏" in said
    assert win._eye.isHidden(), "半屏开着时眼睛要让开"         # noqa: SLF001
    said = dock.open_for("chat", win._eye, mode="compact")   # noqa: SLF001
    assert dock.current_key() == "chat" and dock.mode() == "compact"
    assert not win._eye.isHidden()                           # noqa: SLF001
    said = dock.open_for("chat", win._eye, mode="compact")   # noqa: SLF001
    assert dock.current_key() == "" and "收起" in said


def test_header_new_chat_and_history_reach_the_chat_page(monkeypatch) -> None:
    """对话借进小窗时，面板头只有一条——对话页自己那条（dock 模式）：「新建对话」「对话历史」
    落在对话页上；小窗自己的页头这时藏着。整理那一种反过来：小窗页头露着，没有对话那两颗键。"""
    win = _win()
    chat = win._pages["chat"]                                # noqa: SLF001
    calls: list[int] = []
    monkeypatch.setattr(chat, "_new_session", lambda: calls.append(1))
    _dock_chat(win)
    dock = win._dock                                         # noqa: SLF001
    assert dock._head.isHidden(), "对话自带面板头，小窗的页头不该再叠一条"   # noqa: SLF001
    assert ps.host_mode(chat) == "dock"
    before = len(calls)                  # 对话页头一回露面时自己也会开一个会话
    chat._header._new_btn.click()                            # noqa: SLF001
    assert len(calls) == before + 1, "「新建对话」没到对话页"
    hidden = chat._sidebar.isHidden()                        # noqa: SLF001
    chat._header._history_btn.click()                        # noqa: SLF001
    assert chat._sidebar.isHidden() is not hidden, "「对话历史」没反应"  # noqa: SLF001

    dock.close_dock()
    dock.open_for("format", win._eye)                        # noqa: SLF001
    assert not dock._head.isHidden()                         # noqa: SLF001
    labels = [b.text() for b in dock._head.findChildren(QPushButton)]   # noqa: SLF001
    assert "新建对话" not in labels and "对话历史" not in labels
    assert dock.windowTitle() == "整理"


def test_clicking_the_dock_puts_the_bubbles_away() -> None:
    """泡露着时点一下小窗：泡收起来。判「点在哪儿」看的是落在哪扇窗上——小窗也是眼睛名下的窗，
    顺着爹往上找会一路找到眼睛，点小窗就被当成了点眼睛（D11）。走真鼠标（窗口句柄），理由同上。"""
    from PySide6.QtTest import QTest

    win = _win()
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    dock = win._dock                                         # noqa: SLF001
    QTest.qWaitForWindowExposed(dock)
    win._eye.clicked.emit()                                  # noqa: SLF001
    _app.processEvents()
    assert not win._bubbles.isHidden()                       # noqa: SLF001
    at = QPoint(dock.width() // 2, 4)                        # 小窗顶上那一条边距里
    QTest.mouseClick(dock.windowHandle(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, at)
    _app.processEvents()
    assert win._bubbles.isHidden(), "点了小窗，泡还悬着"       # noqa: SLF001
    assert win._dock.current_key() == "format", "点小窗不该把小窗关掉"   # noqa: SLF001


def test_bubbles_leave_timer_hides_them_unless_a_popup_is_open() -> None:
    """鼠标离开眼睛与泡一会儿，泡自己收（点在别的程序上的那一下根本到不了我们的过滤器，D11）；
    人从泡上点开了菜单这类弹出层时不收、再等一轮。"""
    from PySide6.QtWidgets import QMenu

    win = _win()
    bubbles = win._bubbles                                   # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles.note_hover(True)                                 # 鼠标正压在眼睛上
    assert not bubbles._leave_timer.isActive()               # noqa: SLF001
    bubbles.note_hover(False)                                # 走开了
    assert bubbles._leave_timer.isActive()                   # noqa: SLF001

    menu = QMenu()
    menu.addAction("随便一条")
    menu.popup(QPoint(10, 10))
    _app.processEvents()
    try:
        bubbles._leave_timer.timeout.emit()                  # noqa: SLF001
        assert not bubbles.isHidden(), "弹出层开着，泡不该先没了"
        assert bubbles._leave_timer.isActive(), "该再等一轮"  # noqa: SLF001
    finally:
        menu.close()
        _app.processEvents()
    bubbles._leave_timer.timeout.emit()                      # noqa: SLF001
    assert bubbles.isHidden()
    assert bubbles._leave_timer.interval() > 0
