"""项目卡片悬停展开成时间线（2026-12-13，`ui/widgets/project_timeline.py` + 资源页那几处接线）。

钉着：指针停在项目卡片上一小会儿才展开（换到别的卡片就不展开）；展开后那一串照下单日期排、一打开停在最后那一截；
能新建文件夹的人最后有一张「+」、不能的没有；双击一批进它的文件夹、双击项目那一张进项目；点「+」走「新建批次」那一扇，
建成了挂进这个项目、进这个新文件夹；网格一滚、进了文件夹就收起；项目卡片的右键菜单不沾订单那几项、「打开」进项目；
画得出来、悬停只放数据与名字、字里没有箭头。零联网、临时库、离屏。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_project_view_offscreen import page  # noqa: E402,F401 - 同一个临时库与两批

_app = QApplication.instance() or QApplication([])

_ARROWS = re.compile("[←-⇿➔-➿■-◿]")


@pytest.fixture(autouse=True)
def _no_animation(monkeypatch):
    from ui.widgets import project_timeline

    monkeypatch.setattr(project_timeline, "ANIMATE", False)


def _project_row(p) -> int:
    return next(n for n, it in enumerate(p._folder_model.items()) if it.kind == "project")   # noqa: SLF001


def _move(widget, pos: QPoint) -> None:
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), QPointF(widget.mapToGlobal(pos)), Qt.MouseButton.NoButton,
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)


def _open(p, monkeypatch, *, can_add: bool = True):
    from bll.projects import timeline

    monkeypatch.setattr(timeline, "can_add", lambda ident=None: can_add)
    p.show()
    QApplication.processEvents()
    grid = p._order_grid                                         # noqa: SLF001
    row = _project_row(p)
    rect = grid.visualRect(p._folder_model.index(row, 0))        # noqa: SLF001
    _move(grid.viewport(), rect.center())
    assert p._timeline_timer.isActive(), "停在项目卡片上要开始数那一小会儿"   # noqa: SLF001
    p._timeline_timer.timeout.emit()                             # noqa: SLF001
    QApplication.processEvents()
    t = p._timeline                                              # noqa: SLF001
    assert t.is_open()
    return t, rect


def test_hovering_a_project_card_unfolds_its_timeline(page, monkeypatch) -> None:
    p, ids = page
    t, rect = _open(p, monkeypatch)
    assert t.key() == "zq"
    assert [s.order_id for s in t._steps] == [ids["a"], ids["b"]]          # noqa: SLF001 - 10-21 在 10-30 前面
    assert [s.purpose for s in t._steps] == ["2B#", "2B#"]                  # noqa: SLF001
    kinds = [s[0] for s in t._slots()]                                      # noqa: SLF001
    assert kinds == ["gap", "step", "gap", "step", "gap_add", "ghost"]
    # 从那一格展开：上沿对齐、比那一格宽，留在视区里
    assert t.geometry().top() == rect.top() and t.width() > rect.width()
    assert t.geometry().right() <= p._order_grid.viewport().width()          # noqa: SLF001
    assert not t.grab().isNull()


def test_hovering_a_folder_card_does_not_unfold(page, monkeypatch) -> None:
    p, _ids = page
    p.show()
    QApplication.processEvents()
    grid = p._order_grid                                         # noqa: SLF001
    row = next(n for n, it in enumerate(p._folder_model.items()) if it.kind == "folder")   # noqa: SLF001
    _move(grid.viewport(), grid.visualRect(p._folder_model.index(row, 0)).center())         # noqa: SLF001
    assert not p._timeline_timer.isActive()                      # noqa: SLF001
    # 划过项目卡片又落到文件夹上：不展开
    _move(grid.viewport(), grid.visualRect(p._folder_model.index(_project_row(p), 0)).center())   # noqa: SLF001
    _move(grid.viewport(), grid.visualRect(p._folder_model.index(row, 0)).center())                # noqa: SLF001
    assert not p._timeline_timer.isActive()                      # noqa: SLF001
    assert not p._timeline.is_open()                             # noqa: SLF001


def test_a_long_chain_opens_at_its_latest_end_and_scrolls(page, monkeypatch) -> None:
    from bll.projects.timeline import Step

    p, _ids = page
    t, _rect = _open(p, monkeypatch)
    many = [Step(order_id=100 + n, title=f"第 {n} 包", order_no="", when=None, when_from="", purpose=f"第{n}批")
            for n in range(30)]
    t.show_over(t.geometry(), key="zq", head={"title": "某某未来城"}, steps=many, can_add=True,
                head_w=t._head_w, bounds=p._order_grid.viewport().rect())    # noqa: SLF001
    assert t._max_x() > 0 and t._x == t._max_x()                 # noqa: SLF001 - 停在最后那一截
    left, right = t._chevron_rects()                             # noqa: SLF001
    assert not left.isNull() and right.isNull()
    QTest.mouseClick(t, Qt.MouseButton.LeftButton, pos=left.center())
    assert t._x < t._max_x()                                     # noqa: SLF001
    assert not t._chevron_rects()[1].isNull()                    # noqa: SLF001


def test_without_the_right_to_add_there_is_no_ghost(page, monkeypatch) -> None:
    p, _ids = page
    t, _rect = _open(p, monkeypatch, can_add=False)
    assert [s[0] for s in t._slots()][-1] == "step"              # noqa: SLF001


def test_double_click_a_step_enters_its_folder(page, monkeypatch) -> None:
    p, ids = page
    t, _rect = _open(p, monkeypatch)
    slot = next(s for s in t._slots() if s[0] == "step" and s[3] == 1)   # noqa: SLF001
    QTest.mouseDClick(t, Qt.MouseButton.LeftButton, pos=t._slot_rect(slot).center())   # noqa: SLF001
    QApplication.processEvents()
    assert not t.is_open()
    assert p.folder_key() == ids["b"]


def test_double_click_the_head_enters_the_project(page, monkeypatch) -> None:
    p, _ids = page
    t, _rect = _open(p, monkeypatch)
    QTest.mouseDClick(t, Qt.MouseButton.LeftButton, pos=t._head_rect().center())   # noqa: SLF001
    QApplication.processEvents()
    assert p._views.currentIndex() == 2 and p._project_key == "zq"               # noqa: SLF001


def test_the_ghost_adds_a_batch_into_the_project(page, monkeypatch) -> None:
    from bll.projects import store
    from bll.store import db as db_mod

    p, ids = page
    t, _rect = _open(p, monkeypatch)
    slot = next(s for s in t._slots() if s[0] == "ghost")         # noqa: SLF001
    QTest.mouseClick(t, Qt.MouseButton.LeftButton, pos=t._slot_rect(slot).center())   # noqa: SLF001
    assert not t.is_open()
    assert p._hint.text() == "离屏模式不弹对话框。"               # noqa: SLF001 - 点「+」走「新建批次」那一扇
    said = p.create_project_batch("zq", customer="某某装饰", project_name="某某未来城 第三批")
    assert said.startswith("已新建一批，") and "挂进项目「某某未来城」了" in said
    new = p.folder_key()
    assert isinstance(new, int) and new not in (ids["a"], ids["b"])
    conn = db_mod.connect()
    try:
        state, _old = store.batch_of(conn, new)
    finally:
        conn.close()
    assert state is not None and state.project == "zq"
    p.handle_back()
    QApplication.processEvents()
    card = p._folder_model.item(_project_row(p))                  # noqa: SLF001
    assert card.footer.startswith("3 批")


def test_add_batch_gates(page, monkeypatch) -> None:
    from bll.projects import timeline

    p, _ids = page
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: False)
    assert p.add_project_batch("zq") == timeline.CANNOT_ADD_SAID
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: True)
    assert p.add_project_batch("没有这个") == "这个项目已经不在了。"


def test_scrolling_or_leaving_the_list_folds_it_back(page, monkeypatch) -> None:
    p, ids = page
    t, _rect = _open(p, monkeypatch)
    p._order_grid.verticalScrollBar().valueChanged.emit(5)       # noqa: SLF001
    assert not t.is_open()
    t, _rect = _open(p, monkeypatch)
    p.enter_folder(ids["loose"])
    assert not t.is_open()


def test_the_project_card_menu_leaves_the_order_items_alone(page) -> None:
    p, _ids = page
    p.show()
    QApplication.processEvents()
    grid = p._order_grid                                         # noqa: SLF001
    row = _project_row(p)
    pos = grid.visualRect(p._folder_model.index(row, 0)).center()   # noqa: SLF001
    menu = p._order_menu.build_menu(pos)                         # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    assert acts["打开"].isEnabled()
    assert not acts["从列表中删除"].isEnabled()
    assert not acts["只看这一单"].isEnabled()
    acts["打开"].trigger()
    QApplication.processEvents()
    assert p._views.currentIndex() == 2                          # noqa: SLF001
    menu.deleteLater()


def test_grid_double_click_on_the_project_card_enters_it(page) -> None:
    p, _ids = page
    item = p._folder_model.item(_project_row(p))                 # noqa: SLF001
    p._order_grid.open_requested.emit(item)                      # noqa: SLF001
    QApplication.processEvents()
    assert p._project_key == "zq" and p._views.currentIndex() == 2   # noqa: SLF001


def test_hover_tips_are_data_or_names_without_arrows(page, monkeypatch) -> None:
    from ui.widgets.project_timeline import ADD_NAME

    p, _ids = page
    t, _rect = _open(p, monkeypatch)
    step = next(s for s in t._slots() if s[0] == "step")          # noqa: SLF001
    _move(t, t._slot_rect(step).center())                         # noqa: SLF001
    assert t.property("tipKind") == "data" and "下单" in t.toolTip()
    ghost = next(s for s in t._slots() if s[0] == "ghost")        # noqa: SLF001
    _move(t, t._slot_rect(ghost).center())                        # noqa: SLF001
    assert t.toolTip() == ADD_NAME and t.accessibleName() == ADD_NAME
    for s in t._steps:                                            # noqa: SLF001
        assert not _ARROWS.search(s.purpose) and not _ARROWS.search(s.title)


def test_the_unfold_animation_ends_at_the_full_width(page, monkeypatch) -> None:
    from ui.widgets import project_timeline

    p, _ids = page
    t, rect = _open(p, monkeypatch)
    full = t.geometry()
    t.hide_now()
    monkeypatch.setattr(project_timeline, "ANIMATE", True)
    t.show_over(rect, key="zq", head={"title": "某某未来城"}, steps=t._steps, can_add=True,   # noqa: SLF001
                head_w=t._head_w, bounds=p._order_grid.viewport().rect())                   # noqa: SLF001
    assert t.geometry() == rect, "从项目卡片那一格起"
    anim = t._anim                                                # noqa: SLF001 - 拨动画的钟，不等墙上的时间
    anim.setCurrentTime(project_timeline.ANIM_MS // 2)
    assert rect.width() < t.geometry().width() < full.width(), "展开到一半"
    assert t._x == t._max_x(), "展开途中一直停在最后那一截"        # noqa: SLF001
    anim.setCurrentTime(project_timeline.ANIM_MS)
    assert t.geometry() == full
