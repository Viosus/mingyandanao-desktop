"""资源卡片网格（`ui/widgets/card_grid.py`，离屏，2026-09-24 明言大脑电脑版改版）。

用户原话：文件夹摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」。锁这几件事：
1. 每行几张：1120 宽 6 张、640 宽 3 张、480 宽 2 张、300 宽 1 张，永不超过 `max_columns`；
   **没有一张卡片越过视区右边**（Qt 按「滚动条出现之后」的宽度排，这里不扣滚动条就会被切掉半张）；
2. 月份组头独占一行，键盘上下左右都跳过它；Home / End；回车打开；Shift+F10 / 菜单键弹菜单；
3. 点空白处清掉选中（2026-09-28 起选中只是样子，同资源管理器）；按「···」发的是右键菜单那个信号；
4. 拖放高亮是一圈强调色虚线；换主题后卡片底色跟着变（颜色不缓存）；
5. 两千张卡片只画看得见的那几十张；内容没变时 `set_items` 不重置（选中留着）；
6. `cards` 配置的代码缺省与 config/ui.example.yaml 同值，写坏了夹紧、退回缺省；
7. 换了一批卡片之后「选中并滚到那一张」真的滚到（分批排版还没排到它时等排到再滚），
   按 End 也一样；重置后拖放高亮与「···」悬停不指到别的卡片上；
8. 设置里调大字号，每行张数与卡宽跟着 `T.px(最小卡宽)` 重算（不重算的话卡片比最小卡宽还窄）。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from bll.widgets import card_text as ct  # noqa: E402
from bll.widgets import theme  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from ui.widgets import card_grid as cg  # noqa: E402
from ui.widgets.card_grid import ROLE_ITEM, CardDelegate, CardGridView  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

TODAY = datetime(2026, 9, 24)


@pytest.fixture(autouse=True)
def _release_stale_input():
    """每条用例之后把 QTest 留下的「还按着」放掉（2026-09-24 实测）。

    QTest 模拟 Shift+F10、Ctrl+C 时，松开修饰键那一下的事件里仍带着修饰键，Qt 就把全局的
    `keyboardModifiers()` 记成 Shift / Ctrl 一直按着；双击之后 `mouseButtons()` 也记成左键按着。
    同一进程里后面别的文件 `table.selectRow(...)` 会按「Shift 还按着」去扩选，选中的就不是那一行
    （test_check_readable_offscreen、test_orders_workbench_offscreen 排在这里之后跑就红）。
    对一个临时窗口松一次 Shift、松一次左键（都不带修饰键），两样都回到「没按」。
    """
    yield
    probe = QWidget()
    probe.resize(10, 10)
    probe.show()
    QTest.keyRelease(probe, Qt.Key.Key_Shift)
    QTest.mouseRelease(probe, Qt.MouseButton.LeftButton)
    probe.close()
    probe.deleteLater()


def _order(i: int, date: str = "2026-09-16", **kw) -> dict:
    row = {"id": i, "order_no": f"JX2609{i:05d}", "customer": "山东冠鲁玻璃",
           "project_name": f"歇甲庄{i}号楼", "status": "draft", "source": "erpf",
           "order_date": date, "created_at": "2026-09-01 08:00:00"}
    row.update(kw)
    return row


def _items(september: int = 7, august: int = 2) -> list:
    orders = [_order(i + 1, f"2026-09-{20 - i:02d}") for i in range(september)]
    orders += [_order(100 + i, f"2026-08-{20 - i:02d}") for i in range(august)]
    return ct.folder_cards(orders, today=TODAY)


def _settle(view=None) -> None:
    for _ in range(6):
        _app.processEvents()
    if view is not None:
        ps.relayout(view)
        for _ in range(6):
            _app.processEvents()


def _grid(width: int = 640, height: int = 600, items=None, *, kind: str = "folder") -> CardGridView:
    view = CardGridView(kind=kind)
    view.resize(width, height)
    view.show()
    view.set_items(_items() if items is None else items)
    _settle(view)
    return view


def _rect(view: CardGridView, row: int):
    return view.visualRect(view.model().index(row, 0))


def _row_of(view: CardGridView, key) -> int:
    return view.card_model().row_of_key(key)


# ---------------------------------------------------------------- 配置

def test_code_default_equals_the_template() -> None:
    """升级上来的机器 ui.yaml 里没有 cards 段，照代码缺省摆——两份必须同值。"""
    from tests.probes_shell import load_ui_template

    assert load_ui_template().get("cards") == cg.GRID_DEFAULT
    assert cg.GRID_DEFAULT["sort"] in ct.SORT_KEYS
    # 2026-09-28：资源页两个开关都缺省卡片；老的 view 一格模板里没有、代码也不认
    assert cg.GRID_DEFAULT["folder_view"] == cg.GRID_DEFAULT["file_view"] == "cards"
    assert "view" not in cg.GRID_DEFAULT and "view" not in cg.GRID_CHOICES


def test_a_stored_legacy_rows_view_is_not_read(monkeypatch) -> None:
    """老机器 ui.yaml 里记着 `cards.view: rows`（原先在文件夹里看一次「详细信息」就被写进去）：
    不再读它，两个开关都回到卡片（用户「应该是默认以框的形式排列而非条的形式」）。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"cards": {"view": "rows"}})
    got = cg.grid_config()
    assert got["folder_view"] == "cards" and got["file_view"] == "cards" and "view" not in got


def test_config_is_clamped_and_bad_values_fall_back(monkeypatch) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"cards": {
        "max_columns": 99, "min_card_width": "168px", "gap": -3, "folder_card_height": True,
        "file_card_height": 10 ** 12, "folder_view": "grid", "file_view": "rows", "sort": "updated"}})
    got = cg.grid_config()
    assert got == {"max_columns": 12, "min_card_width": 168, "gap": 4, "folder_card_height": 136,
                   "file_card_height": 400, "folder_view": "cards", "file_view": "rows",
                   "sort": "updated"}
    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"cards": "乱写"})
    assert cg.grid_config() == cg.GRID_DEFAULT

    def boom():
        raise OSError("读不到")

    monkeypatch.setattr(cfg_mod, "load_ui_config", boom)
    assert cg.grid_config() == cg.GRID_DEFAULT


# ---------------------------------------------------------------- 每行几张

@every_row(("width", "cols"), [(1120, 6), (640, 3), (480, 2), (300, 1)])
def test_column_counts(width: int, cols: int) -> None:
    view = _grid(width, items=_items(september=14))
    assert view.columns() == cols
    first_row = [n for n in view.card_model().card_rows()
                 if _rect(view, n).top() == _rect(view, 1).top()]
    assert len(first_row) == cols, "Qt 真排出来的一行张数要与算的一样"


def test_never_more_than_max_columns(monkeypatch) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"cards": {"max_columns": 4}})
    view = _grid(2400, items=_items(september=14))
    assert view.columns() == 4
    tops = {}
    for n in view.card_model().card_rows():
        tops.setdefault(_rect(view, n).top(), []).append(n)
    assert max(len(v) for v in tops.values()) == 4


@every_row("width", [1120, 777, 640, 481, 300, 200])
def test_no_card_extends_past_the_viewport(width: int) -> None:
    """卡片多到出竖滚动条时，最右那一列也完整落在视区里（见模块文件头第 1 条）。"""
    view = _grid(width, 400, items=_items(september=40, august=10))
    assert view.verticalScrollBar().maximum() > 0, "要有滚动条才测得到"
    vw = view.viewport().width()
    for n in range(view.model().rowCount()):
        rect = _rect(view, n)
        assert rect.isValid()
        assert rect.left() >= 0 and rect.right() < vw, (n, rect, vw)


def test_headers_sit_alone_on_their_row() -> None:
    view = _grid(640, items=_items(september=7, august=2))
    model = view.card_model()
    header_rows = [n for n in range(model.rowCount()) if not model.item(n).is_card]
    assert len(header_rows) == 2
    for h in header_rows:
        hr = _rect(view, h)
        assert hr.width() == view.row_width()
        for n in range(model.rowCount()):
            if n == h:
                continue
            other = _rect(view, n)
            overlap = min(hr.bottom(), other.bottom()) - max(hr.top(), other.top())
            assert overlap < 0, f"第 {n} 项和组头挤在了一行"
    assert not (model.flags(model.index(header_rows[0], 0)) & Qt.ItemFlag.ItemIsSelectable)
    assert header_rows[0] == 0, "第一行就是月份组头"


# ---------------------------------------------------------------- 键盘

def _set_current(view: CardGridView, key) -> None:
    assert view.select_key(key)


def _key(view: CardGridView, key, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(view, key, mods)
    _app.processEvents()


def test_keyboard_moves_between_cards_and_skips_headers() -> None:
    # 640 宽 3 列：9月 [1 2 3] [4 5 6] [7] / 8月 [100 101]
    view = _grid(640, items=_items(september=7, august=2))
    assert view.columns() == 3
    _set_current(view, 3)
    _key(view, Qt.Key.Key_Right)
    assert view.current_item().key == 4, "行尾往右到下一行第一张"
    _set_current(view, 7)
    _key(view, Qt.Key.Key_Right)
    assert view.current_item().key == 100, "往右跳过组头"
    _set_current(view, 7)
    _key(view, Qt.Key.Key_Down)
    assert view.current_item().key == 100, "往下跳过组头那一行"
    _set_current(view, 2)
    _key(view, Qt.Key.Key_Down)
    assert view.current_item().key == 5
    _set_current(view, 101)
    _key(view, Qt.Key.Key_Up)
    assert view.current_item().key == 7
    _set_current(view, 100)
    _key(view, Qt.Key.Key_Left)
    assert view.current_item().key == 7
    _key(view, Qt.Key.Key_End)
    assert view.current_item().key == 101
    _key(view, Qt.Key.Key_Home)
    assert view.current_item().key == 1
    assert view.selected_rows() == [_row_of(view, 1)], "键盘走到哪张就选中哪张"


def test_enter_opens_and_menu_keys_ask_for_the_menu() -> None:
    view = _grid(640)
    opened, asked = [], []
    view.open_requested.connect(opened.append)
    view.customContextMenuRequested.connect(asked.append)
    _set_current(view, 2)
    _key(view, Qt.Key.Key_Return)
    assert [c.key for c in opened] == [2]
    _key(view, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    _key(view, Qt.Key.Key_Menu)
    center = view.card_rect(2).center()
    assert asked == [center, center]


def test_keyboard_focus_does_not_pick_a_card_by_itself() -> None:
    """Qt 缺省在焦点进来时把第一项设成当前；资源页把「当前项变了」接成「换当前单」，
    Tab 一下就悄悄换了当前单。这里不许。"""
    from PySide6.QtGui import QFocusEvent

    view = _grid(640)
    changes = []
    view.selectionModel().currentChanged.connect(lambda *a: changes.append(a))
    assert not view.currentIndex().isValid()
    QApplication.sendEvent(view, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    _app.processEvents()
    assert not view.currentIndex().isValid() and changes == []
    _key(view, Qt.Key.Key_Right)
    assert view.current_item().key == 1, "之后按方向键从第一张开始走"


# ---------------------------------------------------------------- 鼠标

def test_blank_click_clears_the_selection_and_card_click_selects() -> None:
    """2026-09-28 起同资源管理器：点空白处 / 组头清掉选中（选中只是样子，不再是「当前单」）；
    按着 Ctrl / Shift 点空白不清；单击一张卡片只是选中它——网格没有「点了哪一张」的信号。"""
    assert not hasattr(cg.CardGridView, "card_clicked"), "单击不该有自己的信号（页面不为它做任何事）"
    view = _grid(640, items=_items(september=7, august=2))
    _set_current(view, 1)
    before = view.selected_rows()
    assert before
    last = view.card_rect(7)                       # 那一行只有一张，右边是空白
    blank = QPoint(last.right() + view.card_width(), last.center().y())
    assert ps.item_at(view, blank) is None
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, blank)
    QTest.keyRelease(view, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    assert view.selected_rows() == before, "按着 Ctrl 点空白不清（同资源管理器）"
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, blank)
    assert view.selected_rows() == [], "点空白清掉选中"
    assert view.current_item().key == 1, "只清选中，不动当前那一格（方向键从这儿接着走）"

    _set_current(view, 1)
    header = _rect(view, _row_of(view, 100) - 1)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     header.center())
    assert view.selected_rows() == [], "点组头同点空白"

    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     view.card_rect(5).center())
    assert view.selected_rows() == [_row_of(view, 5)]


def test_more_button_asks_for_the_context_menu_and_selects_its_card() -> None:
    view = _grid(640)
    asked = []
    view.customContextMenuRequested.connect(asked.append)
    _set_current(view, 1)
    more = view.itemDelegate().more_rect(view.card_rect(3))
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     more.center())
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       more.center())
    assert asked == [more.bottomLeft()]
    assert view.selected_rows() == [_row_of(view, 3)]
    assert view.current_item().key == 3


def test_double_click_opens_the_card() -> None:
    view = _grid(640)
    opened = []
    view.open_requested.connect(opened.append)
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      view.card_rect(4).center())
    assert [c.key for c in opened] == [4]


# ---------------------------------------------------------------- 画

def _pixel(view: CardGridView, point: QPoint) -> str:
    return view.viewport().grab().toImage().pixelColor(point).name().lower()


def _body_point(view: CardGridView, key) -> QPoint:
    rect = view.card_rect(key)
    return QPoint(rect.left() + T.px(6), rect.center().y())      # 左边留白里，碰不到字


def test_card_body_follows_a_theme_switch() -> None:
    from ui.styles.loader import refresh_style_tree

    view = _grid(640)
    theme.set_mode("light")
    refresh_style_tree(view)
    assert _pixel(view, _body_point(view, 4)) == theme.LIGHT["bg.card"].lower()
    theme.set_mode("dark")
    refresh_style_tree(view)
    assert _pixel(view, _body_point(view, 4)) == theme.DARK["bg.card"].lower()


def test_style_change_repaints_the_cards() -> None:
    class Counting(CardDelegate):
        paints = 0

        def paint(self, painter, option, index):
            Counting.paints += 1
            super().paint(painter, option, index)

    view = _grid(640)
    view.setItemDelegate(Counting(view))
    _settle(view)
    Counting.paints = 0
    QApplication.sendEvent(view, QEvent(QEvent.Type.StyleChange))
    _settle()
    assert Counting.paints > 0, "换主题后没人重画，卡片就停在旧颜色上"


def _accent_pixels_on_left_edge(view: CardGridView, key) -> int:
    rect = view.card_rect(key)
    image = view.viewport().grab().toImage()
    accent = QColor(T.token("accent.primary")).name().lower()
    x = rect.left() + 1
    return sum(1 for y in range(rect.top() + T.px(20), rect.bottom() - T.px(12))
               if image.pixelColor(x, y).name().lower() == accent)


def test_drop_highlight_is_a_dashed_accent_ring() -> None:
    view = _grid(640)
    row = _row_of(view, 4)
    assert _accent_pixels_on_left_edge(view, 4) == 0
    view.set_drop_row(row)
    assert view.drop_row() == row
    token, width, dashed = view.itemDelegate().border_style(view.model().index(row, 0))
    assert (token, width, dashed) == ("accent.primary", 2, True)
    lit = _accent_pixels_on_left_edge(view, 4)
    assert lit > 0
    span = view.card_rect(4).height() - T.px(32)
    assert lit < span, "虚线：有断开的地方"
    view.clear_drop()
    assert view.drop_row() == -1 and _accent_pixels_on_left_edge(view, 4) == 0
    view.set_drop_row(_row_of(view, 100) - 1)       # 组头不圈
    assert view.drop_row() == -1


def test_only_visible_cards_are_painted() -> None:
    class Counting(CardDelegate):
        paints = 0

        def paint(self, painter, option, index):
            Counting.paints += 1
            super().paint(painter, option, index)

    orders = [_order(i + 1, f"2026-{(i % 9) + 1:02d}-10") for i in range(2000)]
    view = CardGridView(kind="folder")
    view.setItemDelegate(Counting(view))
    view.resize(1120, 700)
    view.show()
    view.set_items(ct.folder_cards(orders, today=TODAY))
    _settle(view)
    for _ in range(40):
        _app.processEvents()
    Counting.paints = 0
    view.viewport().repaint()
    assert 0 < Counting.paints < 100, Counting.paints


def _fonts_render() -> bool:
    """Qt5（Win7 版那套 PySide2）的离屏平台一个字体都没有，什么字都画不出来——
    那边只比「该不该写」，不比像素。"""
    from PySide6.QtWidgets import QLabel

    label = QLabel("字")
    label.resize(40, 30)
    image = label.grab().toImage()
    return any(image.pixelColor(x, y) != image.pixelColor(0, 0)
               for x in range(40) for y in range(30))


def test_empty_text_is_painted_when_there_are_no_cards() -> None:
    view = _grid(640, items=[])
    plain = view.viewport().grab().toImage()
    assert not view.showing_empty_text(), "没给话就什么都不写"
    view.set_empty_text("列不出订单：打不开数据库")
    assert ps.empty_text(view) == "列不出订单：打不开数据库"
    assert view.showing_empty_text()
    if _fonts_render():
        assert view.viewport().grab().toImage() != plain
    view.set_items(_items())
    _settle(view)
    assert not view.showing_empty_text(), "有卡片时不写空态的话"
    view.set_empty_text("")
    assert ps.empty_text(view) == ""


# ---------------------------------------------------------------- 模型

def test_set_items_with_equal_items_keeps_the_selection() -> None:
    view = _grid(640)
    model = view.card_model()
    resets = []
    model.modelReset.connect(lambda: resets.append(1))
    _set_current(view, 5)
    fresh = _items()
    for card in fresh:
        if isinstance(card.row, dict):
            card.row["sha256"] = "新的"
    assert model.set_items(fresh) is False
    assert resets == [] and view.selected_rows() == [_row_of(view, 5)]
    assert model.item(_row_of(view, 5)).row.get("sha256") == "新的", "行缓存换成新的那份"
    assert model.set_items(_items(september=3)) is True
    assert resets == [1]


def test_model_roles_and_flags() -> None:
    view = _grid(640, items=_items())
    model = view.card_model()
    idx = model.index(_row_of(view, 1), 0)
    item = idx.data(ROLE_ITEM)
    assert item.key == 1
    assert idx.data(Qt.ItemDataRole.DisplayRole) == "歇甲庄1号楼"
    assert "订单号：JX260900001" in idx.data(Qt.ItemDataRole.ToolTipRole)
    assert model.flags(idx) & Qt.ItemFlag.ItemIsSelectable
    assert ps.card_keys(view)[:2] == [1, 2]
    assert model.row_of_key("header:2026-09") == -1, "组头不算卡片"
    assert view.card_rect("不存在").isNull()
    assert view.select_key("不存在") is False


def test_file_grid_uses_the_file_card_height() -> None:
    files = [{"id": i, "file_name": f"合同{i}.pdf", "doc_kind_zh": "合同",
              "created_at": "2026-09-16 10:00:00"} for i in range(1, 5)]
    view = _grid(640, items=ct.file_cards(files, today=TODAY), kind="file")
    assert view.card_rect(1).height() == T.px(cg.GRID_DEFAULT["file_card_height"])
    folder = _grid(640)
    assert folder.card_rect(1).height() == T.px(cg.GRID_DEFAULT["folder_card_height"])


def test_field_under_the_pointer() -> None:
    """右键「复制「…」」复制的是指针下面那一项：标题上是项目名，客户那行是客户，别处是订单号
    （2026-10-23 只用订单号：那一行原先是「合同号 · 单据号」，指在「·」右边是单据号）。"""
    view = _grid(640, items=ct.folder_cards([_order(1, order_no="A1")], today=TODAY))
    delegate = view.itemDelegate()
    item = view.card_model().item(_row_of(view, 1))
    rect = view.card_rect(1)
    geo = delegate._geometry(item, rect)            # noqa: SLF001
    assert delegate.field_at(item, rect, geo.titles[0][0].center()) == "歇甲庄1号楼"
    assert delegate.field_at(item, rect, geo.lines[0][0].center()) == "山东冠鲁玻璃"
    line = geo.lines[1][0]
    assert delegate.field_at(item, rect, QPoint(line.left() + 2, line.center().y())) == "A1"
    assert delegate.field_at(item, rect, QPoint(line.right() - 2, line.center().y())) == "A1"
    assert delegate.field_at(item, rect, delegate.more_rect(rect).center()) == "A1"
    # 没有订单号的单：那一行写「订单号：未提供」，复制不出一个号来（不拿那几个字当号）
    view = _grid(640, items=ct.folder_cards([_order(1, order_no="")], today=TODAY))
    item = view.card_model().item(_row_of(view, 1))
    rect = view.card_rect(1)
    geo = view.itemDelegate()._geometry(item, rect)          # noqa: SLF001
    assert geo.lines[1][1] == "订单号：未提供"
    assert view.itemDelegate().field_at(item, rect, geo.lines[1][0].center()) == ""


# ---------------------------------------------------------------- 换了一批卡片之后滚到那一张（2026-09-24）

def _many(n: int = 2000) -> list:
    orders = [_order(i + 1, f"2026-{(i % 9) + 1:02d}-10") for i in range(n)]
    return ct.folder_cards(orders, today=TODAY)


def _fully_visible(view: CardGridView, key) -> bool:
    rect = view.card_rect(key)
    return rect.isValid() and view.viewport().rect().contains(rect)


def _pump_until(pred, rounds: int = 400) -> bool:
    for _ in range(rounds):
        if pred():
            return True
        _app.processEvents()
    return pred()


def _big_grid() -> CardGridView:
    view = CardGridView(kind="folder")
    view.resize(1120, 700)
    view.show()
    _settle()
    return view


def test_select_key_after_a_reset_scrolls_once_the_batched_layout_reaches_the_card() -> None:
    """两千张卡片，刚换一批（模型重置）就选中最后一张：分批排版只排了第一批，那张还没有位置，
    Qt 的 scrollTo 一声不响地什么都不做——当前单停在视区外。要等排到它再滚。"""
    view = _big_grid()
    view.set_items(_many())
    last = ps.card_keys(view)[-1]
    assert view.select_key(last)
    assert view._pending_scroll is not None, "前提：选中那一刻它确实还没排到"   # noqa: SLF001
    assert _pump_until(lambda: _fully_visible(view, last)), view.card_rect(last)
    assert view.current_item().key == last and view.selected_rows() == [_row_of(view, last)]
    assert view._pending_scroll is None                                        # noqa: SLF001


def test_end_key_right_after_a_reset_scrolls_to_the_last_card() -> None:
    """同一个毛病的另一个入口：换完一批马上按 End，当前卡片换了、视区却不动。"""
    view = _big_grid()
    view.set_items(_many())
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_End)
    last = ps.card_keys(view)[-1]
    assert view.current_item().key == last
    assert _pump_until(lambda: _fully_visible(view, last)), view.card_rect(last)


def test_a_newer_scroll_request_replaces_the_pending_one() -> None:
    """排版还没排到那张时人又点了别的卡片：以后面那次为准，不许排完之后把人拽回旧的那张。"""
    view = _big_grid()
    view.set_items(_many())
    first, last = ps.card_keys(view)[0], ps.card_keys(view)[-1]
    view.select_key(last)
    assert view._pending_scroll is not None         # noqa: SLF001
    assert view.select_key(first)                   # 第一张早就排好了
    assert view._pending_scroll is None             # noqa: SLF001
    _pump_until(lambda: False, rounds=300)
    assert _fully_visible(view, first) and view.verticalScrollBar().value() == 0
    assert view.current_item().key == first


def test_a_reset_forgets_the_drop_row_and_the_more_hover_row() -> None:
    """拖放高亮与「···」悬停记的是行号：换了一批卡片，那一行已是另一张卡片，不能接着圈它。"""
    view = _grid(640)
    view.set_drop_row(_row_of(view, 4))
    more = view.itemDelegate().more_rect(view.card_rect(3))
    QTest.mouseMove(view.viewport(), more.center())
    _app.processEvents()
    if view.more_hover_row() < 0:                   # 离屏平台没把移动交给视区时，走同一个入口
        view._track_more(more.center())             # noqa: SLF001
    assert view.drop_row() == _row_of(view, 4) and view.more_hover_row() == _row_of(view, 3)

    assert view.set_items(_items(september=3, august=1)) is True
    assert view.drop_row() == -1 and view.more_hover_row() == -1
    for n in range(view.model().rowCount()):
        token, _w, dashed = view.itemDelegate().border_style(view.model().index(n, 0))
        assert not dashed and token != "accent.primary", n


# ---------------------------------------------------------------- 字号（2026-09-24）

def _expected_columns(view: CardGridView) -> tuple:
    cfg = view.config()
    min_w = T.px(cfg["min_card_width"])
    gap = 2 * max(1, (T.px(cfg["gap"]) + 1) // 2)
    vw = view._available_width()                    # noqa: SLF001 - 与 Qt 排版同一个可用宽
    return max(1, min(int(cfg["max_columns"]), (vw - 1) // (min_w + gap))), min_w


def test_a_font_scale_change_relays_out_the_cards() -> None:
    """设置页调字号走的是 `theme.set_font_scale` + `reload_app_styles`，窗口大小一点没变——
    没有 resize，只有样式与字体换了。网格得在那一刻按新的 `T.px(最小卡宽)` 重算每行几张、卡多宽；
    不重算就停在旧的 6 张一行，卡片比放大后的最小卡宽还窄，字挤得看不全。
    这里**不调 `ps.relayout`**：那一步会替网格把活干了，测不出它自己跟没跟上。"""
    from ui.styles.loader import reload_app_styles

    view = _grid(1120, items=_items(september=14))
    assert view.columns() == 6
    old = theme.font_scale()
    try:
        theme.set_font_scale(1.5)
        reload_app_styles(_app)
        for _ in range(12):
            _app.processEvents()
        cols, min_w = _expected_columns(view)
        assert cols < 6
        assert view.columns() == cols
        assert view.card_width() >= min_w, (view.card_width(), min_w)
        assert view.card_rect(1).width() == view.card_width(), "Qt 真按新卡宽排了"
        first_row = [n for n in view.card_model().card_rows()
                     if _rect(view, n).top() == _rect(view, 1).top()]
        assert len(first_row) == cols
    finally:
        theme.set_font_scale(old)
        reload_app_styles(_app)
        for _ in range(6):
            _app.processEvents()
    assert view.columns() == 6, "字号调回来，网格也跟回来"


# ---------------------------------------------------------------- P6 复核补的三条

def test_typing_never_lands_on_a_month_header() -> None:
    """打一个数字（比如开始打订单号）：Qt 的逐字查找不许跳到「9月」「8月」组头上、把选中清掉。"""
    view = _grid(640, items=_items(september=5, august=3))
    _set_current(view, 2)
    view.setFocus()
    for key in (Qt.Key.Key_8, Qt.Key.Key_9):
        _key(view, key)
        current = view.current_item()
        assert current is not None and current.is_card, "逐字查找落到了组头上"
        assert view.selected_rows(), "逐字查找把选中清掉了"


def test_a_click_that_drifts_off_the_selected_card_keeps_the_selection() -> None:
    """在已选中的卡片边上按下、手一抖松在空隙里：选中不许被清掉（按下的是卡片，不是空白——点空白才清选中）。"""
    view = _grid(640, items=_items(september=5, august=0))
    _set_current(view, 1)
    before = view.selected_rows()
    rect = view.card_rect(1)
    press = QPoint(rect.right() - 1, rect.center().y())
    gap = QPoint(rect.right() + 4, rect.center().y())
    assert ps.item_at(view, gap) is None
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
    QTest.mouseMove(view.viewport(), gap)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, gap)
    assert view.selected_rows() == before


def test_changing_only_the_card_height_relays_out(monkeypatch) -> None:
    """只改了配置里的卡片高度（宽度一格没变）：露出来 / 重读配置之后要重排，上下两排不许叠在一起。"""
    view = _grid(640, 700, items=_items(september=9, august=0))
    import bll.config as bc

    real = bc.load_ui_config

    def taller():
        cfg = dict(real() or {})
        cfg["cards"] = dict(cfg.get("cards") or {}, folder_card_height=220)
        return cfg

    monkeypatch.setattr(bc, "load_ui_config", taller)
    ps.reload_config(view)
    _settle()
    rects = [view.card_rect(k) for k in range(1, 10)]
    assert view.card_height() == T.px(220)
    overlaps = [(a, b) for i, a in enumerate(rects) for b in rects[i + 1:] if a.intersects(b)]
    assert not overlaps, "卡片变高了却还摆在老位置上，上下两排叠在一起"


# ---------------------------------------------------------------- 一张网格自己的覆盖项（文件头第 8 条）

def test_overrides_survive_reload_config_and_reshow(monkeypatch) -> None:
    """`set_overrides` 压过 `cards` 段之后，重读配置、藏起来再露出来都不许把它冲掉——
    不然人一改 ui.yaml，首页那张网格就退回资源页的六张。"""
    view = _grid(1120, items=_items(september=14))
    assert view.columns() == 6, "没覆盖时照配置摆六张"
    view.set_overrides(max_columns=4)
    _settle(view)
    assert view.columns() == 4 and view.config()["max_columns"] == 4
    assert view.overrides() == {"max_columns": 4}

    import bll.config as bc

    real = bc.load_ui_config

    def wider_gap():
        cfg = dict(real() or {})
        cfg["cards"] = dict(cfg.get("cards") or {}, gap=20, max_columns=8)
        return cfg

    monkeypatch.setattr(bc, "load_ui_config", wider_gap)
    ps.reload_config(view)
    _settle(view)
    assert view.config()["gap"] == 20, "配置里别的项照常重读"
    assert view.config()["max_columns"] == 4 and view.columns() == 4, "重读配置不许冲掉覆盖"
    view.hide()
    view.show()
    _settle(view)
    assert view.config()["max_columns"] == 4 and view.columns() == 4, "再露出来也不许冲掉"
    tops = {}
    for n in view.card_model().card_rows():
        tops.setdefault(_rect(view, n).top(), []).append(n)
    assert max(len(v) for v in tops.values()) == 4, "Qt 真排出来的一行也是四张"


def test_overrides_are_clamped_and_malformed_ones_ignored() -> None:
    view = _grid(1120, items=_items(september=14))
    view.set_overrides(max_columns=99, min_card_width=10)
    assert view.overrides() == {"max_columns": 12, "min_card_width": 120}
    view.set_overrides(max_columns="六", min_card_width=True)
    assert view.overrides() == {"max_columns": 12, "min_card_width": 120}, "读不成整数的不当覆盖"
    view.set_overrides(min_card_width=300)
    _settle(view)
    assert view.overrides() == {"max_columns": 12, "min_card_width": 300}
    assert view.columns() == 3 and view.card_width() >= T.px(300), "最小卡宽 300 时 1120 宽只放得下三张"
