"""丢文件的两条淡红带子（`ui/widgets/discard_zones.py`，2026-09-27 用户拍板）。

用户原话：「长按住文件进行移动的时候会唤出一片淡红区域在屏幕上下，把文件拖进去就可以丢掉」。

锁住的是：
1. 两条带子按**屏幕**摆：一条贴可用区上沿、一条贴下沿、与屏幕同宽——框在整页上、在眼睛的
   小浮层里、在拎出来的独立窗口里都是别的顶层窗，带子得是屏幕级的才在哪儿拖都在；
2. 只收本应用的框拖出来的那一条 mime（`BOX_MIME`），资源管理器拖来的文件不收；
3. 拖进去回 Move、发 `discard(path)`；
4. `hide_all` 两条都藏；
5. 不透明（不开 `WA_TranslucentBackground`）——Win7 Basic 主题没有合成器，半透明顶层窗画不出来；
6. 底色与字、描边在两套主题下都过对比度。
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

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from ui.widgets.discard_zones import BOX_MIME, ZONE_TEXT, DiscardZones  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_ACTIONS = Qt.DropAction.MoveAction | Qt.DropAction.CopyAction


def _box_mime(path: str) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    mime.setData(BOX_MIME, path.encode("utf-8"))
    return mime


def _url_only(path: str) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    return mime


def _enter(mime) -> QDragEnterEvent:
    return QDragEnterEvent(QPoint(5, 5), _ACTIONS, mime,
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def _drop(mime) -> QDropEvent:
    return QDropEvent(QPointF(5, 5), _ACTIONS, mime,
                      Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


@pytest.fixture
def zones():
    z = DiscardZones.instance()
    yield z
    z.hide_all()


def test_there_is_one_pair_of_zones_for_the_whole_process(zones) -> None:
    assert DiscardZones.instance() is zones
    top, bottom = zones.zones()
    assert top.where() == "top" and bottom.where() == "bottom"
    assert top is not bottom


def test_show_for_puts_one_zone_at_the_top_and_one_at_the_bottom_of_the_screen(zones) -> None:
    zones.show_for(None)
    _app.processEvents()
    top, bottom = zones.zones()
    g = QGuiApplication.primaryScreen().availableGeometry()

    assert ps.is_showing(zones) and not top.isHidden() and not bottom.isHidden()
    assert top.geometry().top() == g.top() and top.geometry().left() == g.left()
    assert top.width() == g.width() and bottom.width() == g.width(), "与屏幕同宽"
    assert bottom.geometry().bottom() == g.bottom(), "下面那条贴着可用区下沿"
    assert top.height() == bottom.height() > 0
    assert top.geometry().bottom() < bottom.geometry().top(), "两条不许叠在一起"


def test_zones_accept_only_the_box_mime(zones, tmp_path) -> None:
    top, _ = zones.zones()
    p = str(tmp_path / "料单.xls")

    # mime 对象要自己拿着：事件不持有它，只留一个临时量的话 Python 一回收，事件里就是野指针
    foreign, mine = _url_only(p), _box_mime(p)
    stranger = _enter(foreign)
    top.dragEnterEvent(stranger)
    assert not stranger.isAccepted() and not ps.is_hot(top), "资源管理器拖来的文件不收"

    ours = _enter(mine)
    top.dragEnterEvent(ours)
    assert ours.isAccepted() and ours.dropAction() == Qt.DropAction.MoveAction
    assert ps.is_hot(top), "拖到带子上要变「热」（底换深红）"
    from PySide6.QtGui import QDragLeaveEvent

    top.dragLeaveEvent(QDragLeaveEvent())
    assert not ps.is_hot(top)


def test_dropping_emits_discard_with_move_action(zones, tmp_path) -> None:
    _, bottom = zones.zones()
    p = str(tmp_path / "合同.pdf")
    got: list = []
    zones.discard.connect(got.append)

    foreign, mine = _url_only(p), _box_mime(p)
    stranger = _drop(foreign)
    bottom.dropEvent(stranger)
    assert not stranger.isAccepted() and got == []

    ours = _drop(mine)
    enter = _enter(mine)
    bottom.dragEnterEvent(enter)
    bottom.dropEvent(ours)
    assert ours.isAccepted() and ours.dropAction() == Qt.DropAction.MoveAction, \
        "回 Move，框那边收到 Move 才把文件拿掉"
    assert got == [p]
    assert not ps.is_hot(bottom), "放下之后不再「热」"
    zones.discard.disconnect(got.append)


def test_hide_all_hides_both(zones) -> None:
    zones.show_for(None)
    _app.processEvents()
    assert ps.is_showing(zones)
    zones.hide_all()
    _app.processEvents()
    top, bottom = zones.zones()
    assert top.isHidden() and bottom.isHidden() and not ps.is_showing(zones)
    # 再收一次无害
    zones.hide_all()


def test_zones_are_opaque_frameless_tool_windows_that_never_steal_focus(zones) -> None:
    for zone in zones.zones():
        assert not zone.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), \
            "Win7 Basic 主题下半透明顶层窗画不出来——带子必须不透明"
        flags = zone.windowFlags()
        assert flags & Qt.WindowType.Tool
        assert flags & Qt.WindowType.FramelessWindowHint
        assert flags & Qt.WindowType.WindowStaysOnTopHint
        assert zone.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert zone.acceptDrops()
        assert zone.parent() is None, "顶层窗，不挂在任何页面名下"


def _lum(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(fg: str, bg: str) -> float:
    hi, lo = max(_lum(fg), _lum(bg)), min(_lum(fg), _lum(bg))
    return (hi + 0.05) / (lo + 0.05)


@every_row("mode", ["dark", "light"])
def test_the_zone_colours_pass_contrast_in_both_themes(mode: str) -> None:
    t = theme.tokens(mode)
    assert "state.errorSoft" in t, "新 token 两套主题都要有（test_theme_tokens 也盯着）"
    assert _contrast(t["text.primary"], t["state.errorSoft"]) >= 4.5, "淡红底上的字"
    assert _contrast(t["state.error"], t["state.errorSoft"]) >= 3.0, "淡红底上的虚线描边"
    assert _contrast(t["text.onDanger"], t["state.errorBg"]) >= 4.5, "拖到上面时深红底上的字"


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_the_zone_really_paints_its_fill_in_both_states(zones, mode: str) -> None:
    """真画一遍：常态底是 state.errorSoft，拖到上面时换成 state.errorBg。"""
    before = theme.current_mode()
    theme.set_mode(mode)
    try:
        t = theme.tokens(mode)
        top, _ = zones.zones()
        top.resize(320, 64)
        cold = top.grab().toImage().pixelColor(8, 8).name().lower()
        assert cold == t["state.errorSoft"].lower(), f"常态底该是 state.errorSoft，画出来是 {cold}"
        mine = _box_mime("x.xls")
        enter = _enter(mine)
        top.dragEnterEvent(enter)
        hot = top.grab().toImage().pixelColor(8, 8).name().lower()
        assert hot == t["state.errorBg"].lower(), f"拖到上面底该换成 state.errorBg，画出来是 {hot}"
        from PySide6.QtGui import QDragLeaveEvent

        top.dragLeaveEvent(QDragLeaveEvent())
    finally:
        theme.set_mode(before)


def test_the_zone_text_is_plain_chinese() -> None:
    """带子上那几个字是画出来的，但字本身也守铁律 5：没有箭头、几何图形、emoji。

    2026-09-28 铁律 12：只画带子的名字「丢掉」，不画「拖到这里…」那种用法说明。
    """
    assert ZONE_TEXT == "丢掉"
    assert "拖到这里" not in ZONE_TEXT
    for ch in ZONE_TEXT:
        code = ord(ch)
        assert not (0x2190 <= code <= 0x21FF or 0x25A0 <= code <= 0x27BF or code >= 0x1F000), \
            f"{ch!r} 是图形记号"
