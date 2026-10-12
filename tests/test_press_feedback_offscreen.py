# -*- coding: utf-8 -*-
"""按下反馈（ui/widgets/press_feedback.py，2026-09-26 用户「按键会往里凹，周边会出现回声一样的波澜」）。

锁：
- 每一页建出来、`attach` 一遍之后，树上每颗 QAbstractButton 要么接上了（`pressFx="on"`）、要么是明写的
  例外（勾选框 / 单选、返回键与侧栏那几个 objectName、`pressFeedback="off"`），且接上的不止零颗；
- `wire_button_cursors` 顺带接波纹——40 多处调用点一处不改就都有了；
- `pressed` 在顶层窗上生一层 PressRipple：是窗的直接子控件、盖着按钮四周 `spread()` 像素、对鼠标透明、
  动画在跑；再按一次不叠第二层；`_finish()` 藏掉；例外的、置灰的一律不生；
- 画出来的按钮按下时图标往下挪**正好 1 px**（底不动）；
- 波纹永远不画进按钮矩形里（钉在 p=0.5 渲进透明图：按钮中心全透明，按钮边外那一圈有色）；
- 三颗返回键是例外：顶栏那颗按名字、客户页 / 会话记录页页内那两颗按属性；
- 示例问题（#suggestChip）按下上 +1 下 -1，总高不变。

零联网、零真库：只建控件。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QCheckBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import theme  # noqa: E402
from tests.test_plain_text_ui import _PAGE_CLASSES  # noqa: E402
from ui.widgets import press_feedback as pf  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

STYLES = ROOT / "ui" / "styles"


def _ripples_on(win: QWidget) -> list:
    """`win` 名下直接挂着的波纹层（不算别的窗的、不算孙辈）。"""
    return [r for r in win.findChildren(pf.PressRipple) if r.parent() is win]


def _window_with_button(text: str = "确定"):
    win = QWidget()
    lay = QVBoxLayout(win)
    lay.setContentsMargins(11, 11, 11, 11)
    btn = QPushButton(text)
    lay.addWidget(btn)
    return win, btn


# ================================================================ 接法

@pytest.mark.parametrize(("module", "cls"), _PAGE_CLASSES)
def test_attach_wires_every_button_on_every_page(module: str, cls: str) -> None:
    """每一页：接过一遍之后没有一颗按钮是「既没接、也不是例外」的，而且接上的不止零颗。"""
    import importlib

    page = getattr(importlib.import_module(module), cls)()
    pf.attach(page)
    left_out, wired, candidates = [], 0, 0
    for btn in page.findChildren(QAbstractButton):
        if pf.excluded(btn):
            assert not pf.is_wired(btn), f"{cls}：例外的按钮 {btn.objectName()!r} 被接上了"
            continue
        candidates += 1
        if pf.is_wired(btn):
            wired += 1
        else:
            left_out.append(f"{type(btn).__name__}#{btn.objectName()}「{btn.text()}」")
    assert not left_out, f"{cls} 里这些按钮没接上波纹：{left_out}"
    # 关于页整页只有文字、一颗按钮都没有，那一页接上零颗是实情；有按钮的页不许一颗都没接
    assert wired > 0 or candidates == 0, f"{cls} 一颗按钮都没接上"


def test_wire_button_cursors_also_wires_the_ripple() -> None:
    """接在光标那条现成的路上：调用方一行不改。重复调不重复接。"""
    from ui.styles.loader import wire_button_cursors

    win, btn = _window_with_button()
    assert btn.property("pressFx") is None
    wire_button_cursors(win)
    assert btn.property("pressFx") == "on"
    assert btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert pf.attach(win) == 0, "接过的又接了一遍，按一下会荡两圈"


def test_the_root_itself_counts_when_it_is_a_button() -> None:
    btn = QPushButton("单独一颗")
    assert pf.attach(btn) == 1
    assert btn.property("pressFx") == "on"


# ================================================================ 波纹

def test_pressing_raises_one_ripple_on_the_window_and_finish_hides_it() -> None:
    win, btn = _window_with_button()
    pf.attach(win)
    win.show()
    _app.processEvents()

    btn.pressed.emit()
    ripples = _ripples_on(win)
    assert len(ripples) == 1, "按一下要在顶层窗上生一层波纹"
    layer = ripples[0]
    s = pf.spread()
    expected = QRect(btn.mapTo(win, QPoint(0, 0)), btn.size()).adjusted(-s, -s, s, s)
    assert layer.geometry() == expected, f"波纹盖的范围 {layer.geometry()} 不是按钮四周各放 {s}px"
    assert ps.is_running(layer), "动画没跑起来"
    assert not layer.isHidden()
    assert layer.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents), \
        "波纹层不能接鼠标，否则松手那一下落不到按钮上"

    btn.pressed.emit()                                # 还在荡的时候又按了一下
    again = _ripples_on(win)
    assert len(again) == 1 and again[0] is layer, "同一颗按钮同一时刻只该有一圈（从头再荡，不叠第二层）"

    layer._finish()                                   # noqa: SLF001 - 动画到头那条路
    assert layer.isHidden()
    assert not ps.is_running(layer)
    win.close()
    win.deleteLater()
    _app.processEvents()


def test_excluded_and_disabled_buttons_get_no_ripple() -> None:
    win = QWidget()
    lay = QVBoxLayout(win)
    named = []
    for name in sorted(pf.EXCLUDED):
        b = QPushButton(name)
        b.setObjectName(name)
        lay.addWidget(b)
        named.append(b)
    opted_out = QPushButton("页内返回")
    opted_out.setProperty("pressFeedback", "off")
    lay.addWidget(opted_out)
    check, radio = QCheckBox("勾选"), QRadioButton("单选")
    lay.addWidget(check)
    lay.addWidget(radio)
    disabled = QPushButton("置灰")
    disabled.setEnabled(False)
    lay.addWidget(disabled)

    assert pf.attach(win) == 1, "只有那颗置灰的算「接上」（置灰是运行时的事，接法上不算例外）"
    win.show()
    _app.processEvents()
    for b in named + [opted_out, check, radio, disabled]:
        b.pressed.emit()
    assert _ripples_on(win) == [], "例外的与置灰的按下去不许荡"
    for b in named + [opted_out, check, radio]:
        assert b.property("pressFx") is None, f"{b.text()} 不该被打上 pressFx"
    win.close()
    win.deleteLater()
    _app.processEvents()


def test_the_ripple_never_paints_over_the_button_face() -> None:
    """钉在 p=0.5 渲进一张透明图：按钮中心那一点全透明；按钮边外那一圈真有颜色（不是整层什么都没画）。"""
    win, btn = _window_with_button()
    win.show()
    _app.processEvents()
    layer = pf.PressRipple(btn, win)
    layer.set_progress(0.5)
    img = QImage(layer.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    layer.render(img)

    face = layer.button_rect()
    assert img.pixelColor(face.center()).alpha() == 0, "波纹画到按钮脸上了"
    inside = sum(1 for y in range(face.top(), face.bottom() + 1)
                 for x in range(face.left(), face.right() + 1)
                 if img.pixelColor(x, y).alpha() != 0)
    assert inside == 0, f"按钮矩形里有 {inside} 个像素被画上了颜色"
    s = pf.spread()
    ring = img.pixelColor(face.center().x(), s - 3)
    assert ring.alpha() > 0, "按钮上边外那一圈没画出来"
    assert ring.alpha() < 255, "波纹该是半透明的，荡到一半时不该是实色"
    # 半透明像素在 ARGB32 里经预乘再除回来，每个分量差一两个数是正常的；差得多就不是强调色
    accent = QColor(theme.tokens()["accent.primary"])
    drift = (abs(ring.red() - accent.red()) + abs(ring.green() - accent.green())
             + abs(ring.blue() - accent.blue()))
    assert drift < 12, f"波纹的颜色该是强调色 {accent.name()}，画出来是 {ring.name()}"
    layer.deleteLater()
    win.close()
    win.deleteLater()
    _app.processEvents()


# ================================================================ 凹

def _top_icon_row(pixmap, icon: QColor):
    """位图里第一行含「就是图标那个颜色」的像素在第几行（不透明且与 token 差不到 24）。"""
    img = pixmap.toImage()
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() == 255 and (abs(c.red() - icon.red()) + abs(c.green() - icon.green())
                                     + abs(c.blue() - icon.blue())) < 24:
                return y
    return None


@pytest.mark.parametrize("mode", ("light", "dark"))
def test_a_painted_icon_button_sinks_its_icon_by_exactly_one_pixel(mode: str) -> None:
    """底不动、图标往下挪一格：抓两张图比图标最上面那一行在哪。"""
    from ui.widgets.line_icons import IconButton

    from PySide6.QtWidgets import QWidget

    theme.set_mode(mode)
    # 按主题给按钮垫一层底再抓（真应用里它永远压在某一层底上）：单抓按钮时离屏位图的底是 Fusion 缺省的浅灰
    # #efefef，深色主题按下去那块 bg.active 圆角底压在它上面的抗锯齿角会混出 #d2d6db——与 text.secondary
    # （2026-10-12 起是 slate 灰 #CED1D5）差不到 24，第 0 行就被当成「图标」。那不是按钮的事，是抓图没有底。
    host = QWidget()
    host.setObjectName("pressProbeHost")
    host.setStyleSheet("#pressProbeHost { background-color: %s; }" % theme.tokens()["bg.app"])
    btn = IconButton("stop", "停下")
    btn.setParent(host)
    btn.move(0, 0)
    host.resize(btn.size())
    icon = QColor(theme.tokens()["text.secondary"])
    btn.setDown(False)
    up = _top_icon_row(host.grab(), icon)
    btn.setDown(True)
    down = _top_icon_row(host.grab(), icon)
    assert up is not None and down is not None, "没在位图里找到图标的颜色"
    assert down - up == 1, f"按下去图标该往下挪正好 1px，实际 {up} -> {down}"
    assert pf.press_offset(btn) == 1
    btn.setDown(False)
    assert pf.press_offset(btn) == 0


def test_the_other_painted_buttons_paint_in_both_states() -> None:
    """发送键、「你还可以」的卡、播放键：按下 / 没按下都画得出来（挪一格那句不许把画坏了）。"""
    from ui.widgets.brain.visit_list import PlayMark
    from ui.widgets.prompt_box import SendButton
    from ui.widgets.quick_action_card import QuickActionCard

    for btn in (SendButton(), QuickActionCard("k", "导出合同", "contract"), PlayMark()):
        for down in (False, True):
            btn.setDown(down)
            assert pf.press_offset(btn) == (1 if down else 0)
            btn.grab()


# ================================================================ 例外与 QSS

def test_every_back_button_is_an_exception() -> None:
    from activity.customers_activity import CustomersActivity
    from activity.meetings_activity import MeetingsActivity
    from ui.widgets.content_header import ContentHeader

    assert ContentHeader()._back_btn.objectName() in pf.EXCLUDED           # noqa: SLF001
    for page in (CustomersActivity(), MeetingsActivity()):
        back = page._back_btn                                              # noqa: SLF001
        assert back.property("pressFeedback") == "off", f"{type(page).__name__} 的返回键会荡"
        assert pf.excluded(back)
        assert back.property("pressFx") is None


def test_suggest_chip_sinks_by_one_pixel_in_qss() -> None:
    """#suggestChip 走 QSS：按下上 +1 下 -1、横向不变、总高不变（同 buttons.qss 那五种角色的写法）。"""
    base = (STYLES / "base.qss").read_text(encoding="utf-8")
    chat = (STYLES / "pages" / "chat.qss").read_text(encoding="utf-8")
    m = re.search(r"QPushButton#suggestChip\s*\{([^}]*)\}", re.sub(r"@\{[^{}]*\}", "T", base))
    assert m, "base.qss 里没有 #suggestChip 的基态"
    b = re.search(r"padding:\s*(\d+)px\s+(\d+)px", m.group(1))
    p = re.search(r"QPushButton#suggestChip:pressed\s*\{[^}]*padding:\s*(\d+)px\s+(\d+)px\s+(\d+)px\s+(\d+)px",
                  chat)
    assert b and p, "示例问题的按下内边距没写全"
    top, side = int(b.group(1)), int(b.group(2))
    assert int(p.group(1)) == top + 1 and int(p.group(3)) == top - 1, "按下去没下沉或总高变了"
    assert int(p.group(2)) == int(p.group(4)) == side, "按下时横向内边距和基态不一样，会横着跳一下"


def test_module_contains_no_pictographs() -> None:
    """铁律 5：它是界面元素，源码里一个图形字符、一个箭头都不许有。"""
    from tests.test_plain_text_ui import _pictograph_in

    src = (ROOT / "ui" / "widgets" / "press_feedback.py").read_text(encoding="utf-8")
    assert not _pictograph_in(src)


# ================================================================ 2026-09-26 复核补的三条

def test_a_button_moved_to_another_window_gets_a_fresh_ripple_there() -> None:
    """眼睛的小浮层把页面控件借到另一扇顶层窗上：上一圈还挂在老窗名下，拿老窗当坐标系去量它在
    新窗里的位置，祖先链是断的（Qt5 上当场崩）。要在新窗上另起一圈、老的收掉；`restart()` 自己
    也要认得出来——按钮不在它那扇窗里就收掉了事，不重算。"""
    a, btn = _window_with_button()
    pf.attach(a)
    a.show()
    _app.processEvents()
    btn.pressed.emit()
    old = _ripples_on(a)[0]
    assert ps.is_running(old) and old.same_window(btn)

    b = QWidget()                                     # 借走：换了爹、换了顶层窗
    QVBoxLayout(b).addWidget(btn)
    b.show()
    _app.processEvents()
    assert btn.window() is b and not old.same_window(btn)

    btn.pressed.emit()                                # 老的那圈还在荡，在新窗上又按了一下
    assert old.isHidden() and not ps.is_running(old), "老窗名下那一圈该收掉"
    fresh = _ripples_on(b)
    assert len(fresh) == 1 and fresh[0] is not old and fresh[0].parent() is b
    s = pf.spread()
    assert fresh[0].geometry() == QRect(btn.mapTo(b, QPoint(0, 0)), btn.size()).adjusted(-s, -s, s, s)

    c = QWidget()                                     # 又借到第三扇窗：直接调 restart() 也不许拿老窗去量
    QVBoxLayout(c).addWidget(btn)
    c.show()
    _app.processEvents()
    layer = fresh[0]
    layer.restart()
    assert layer.isHidden() and not ps.is_running(layer)
    for w in (a, b, c):
        w.close()
        w.deleteLater()
    _app.processEvents()


def test_the_ripple_is_clipped_to_the_scroll_viewport() -> None:
    """按钮在滚动区里、滚出去一半：波纹层挂在顶层窗上不受视口裁剪，不自己裁一刀那圈就画到视口外。
    几何要与视口（换算到窗口坐标）相交；裁过之后按钮的脸在层里的位置仍然正对着按钮。"""
    from PySide6.QtWidgets import QScrollArea

    win = QWidget()
    outer = QVBoxLayout(win)
    outer.setContentsMargins(20, 20, 20, 20)
    area = QScrollArea()
    area.setWidgetResizable(True)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    for _ in range(2):
        filler = QWidget()
        filler.setFixedHeight(300)
        lay.addWidget(filler)
    btn = QPushButton("滚出去一半")
    btn.setFixedHeight(40)
    lay.insertWidget(1, btn)
    area.setWidget(inner)
    outer.addWidget(area)
    win.resize(320, 220)
    win.show()
    _app.processEvents()
    pf.attach(win)

    vp = area.viewport()
    # 滚到按钮只露出上半截：视口下边落在按钮正中
    area.verticalScrollBar().setValue(btn.mapTo(inner, QPoint(0, 0)).y() + btn.height() // 2 - vp.height())
    _app.processEvents()
    at = btn.mapTo(win, QPoint(0, 0))
    vp_rect = QRect(vp.mapTo(win, QPoint(0, 0)), vp.size())
    assert at.y() < vp_rect.bottom() < at.y() + btn.height(), "按钮该只露出上半截，这条用例才有意义"

    btn.pressed.emit()
    layer = _ripples_on(win)[0]
    s = pf.spread()
    full = QRect(at, btn.size()).adjusted(-s, -s, s, s)
    assert layer.geometry() == full.intersected(vp_rect), "波纹层没裁到视口里"
    assert layer.geometry().bottom() == vp_rect.bottom() < full.bottom()
    face = layer.button_rect()
    assert layer.mapToParent(face.topLeft()) == at and face.size() == btn.size(), "脸的位置对不上按钮了"
    layer.set_progress(0.5)
    img = QImage(layer.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    layer.render(img)
    assert img.pixelColor(face.center().x(), face.top() - 3).alpha() > 0, "视口里那半截的上边外该有圈"
    assert img.pixelColor(face.center()).alpha() == 0, "脸上不许画"
    win.close()
    win.deleteLater()
    _app.processEvents()


def test_every_button_under_the_main_window_and_the_dialogs_is_wired_by_itself(tmp_path) -> None:
    """壳层建出来的那些（内容区顶栏、快速跳转、规则窗、附件小块、选项 chip……）
    不经过任何页面的 `wire_button_cursors`，各自在建完控件时自己接。这里**不调 attach**，
    只看建出来是什么样：整个主窗口树上、以及那几扇窗里，没有一颗按钮是「既没接、也不是例外」的。"""
    from PySide6.QtCore import QCoreApplication, QEvent

    from activity.main_window import MainWindow
    from ui.widgets.brain.choice_chips import ChoiceChips
    from ui.widgets.content_header import ContentHeader
    from ui.widgets.image_viewer import ImageViewer
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog
    from ui.widgets.prompt_box import AttachmentChip
    from ui.widgets.quick_switcher import QuickSwitcher

    win = MainWindow()
    roots = [
        ("MainWindow", win),
        ("QuickSwitcher", QuickSwitcher(pages=[], run_search=False)),
        ("PdfRotateDialog", PdfRotateDialog(tmp_path / "没有这一份.pdf")),
        ("ImageViewer", ImageViewer()),
        ("ContentHeader", ContentHeader()),
        ("ChoiceChips", ChoiceChips(options=["工程", "门窗"], current="别的")),
        ("AttachmentChip", AttachmentChip(str(tmp_path / "料单.xlsx"))),
    ]
    left_out, wired = [], 0
    try:
        for name, root in roots:
            buttons = list(root.findChildren(QAbstractButton))
            for btn in buttons:
                if pf.excluded(btn):
                    assert not pf.is_wired(btn), f"{name}：例外的按钮 {btn.objectName()!r} 被接上了"
                    continue
                if pf.is_wired(btn):
                    wired += 1
                else:
                    left_out.append(f"{name}：{type(btn).__name__}#{btn.objectName()}"
                                    f"「{btn.text() or btn.accessibleName()}」")
        # 侧栏上没有该接的按钮（收起键 2026-09-27 随鼠标展开退休）：导航项 / 搜索 / 头像块按名字排除
        sidebar = win._sidebar                                              # noqa: SLF001
        nav_wired = [k for k, b in sidebar.buttons.items() if pf.is_wired(b)]
        sidebar_wired = [b.objectName() for b in sidebar.findChildren(QAbstractButton)
                         if pf.is_wired(b)]
    finally:
        for _name, root in roots:
            root.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not left_out, "这些按钮没人接波纹：\n" + "\n".join(left_out)
    assert wired > 0
    assert not nav_wired, f"侧栏导航项被接上了：{nav_wired}"
    assert not sidebar_wired, f"侧栏上不该有接了波纹的按钮：{sidebar_wired}"
