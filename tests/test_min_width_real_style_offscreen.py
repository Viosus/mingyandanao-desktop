"""套上应用的真样式表，每一页、每个常见状态的最窄宽度都塞得进工作区下限（2026-12-02）。

由来：claude-af 在 Win7 那套（PySide2）上跑全套时，几条半屏用例红了；查下来那几条不套应用样式表，量的是离屏平台的缺省字体
（Qt5 Helvetica 12pt、Qt6 Sans Serif 9pt），所以 Qt6 上一直绿——而套上真样式表之后 Win10、Win7 一样超宽。用户拍板
「你提到的通用问题现在就需要改」。当天套真样式表量下来超过 `_WORK_MIN_W`（600）的：

- 资源页进了文件夹：合同预览那一行（版式下拉 + 自动报价 + 表名 + 空着 N 格 + 四颗键）要 967，整页 1019；开着「录进 ERP」时
  文件夹那一行 657，而且「导出订单/合同」的最窄宽度是建键时（样式表还没套上）量的旧数，窄的时候字被裁掉；
- AI审单那一排七颗分组键 920；Excel 页顶上那一行 902；交付页四颗导出键加页边 620；
- 设置页 675：「CAD 通道」三颗键、「外观」字体下拉、「模型」组里缓存那一行（一长串路径，自动换行也断不开，980）；
- 整理页选了「其他」版式、「当版式的空白表」那个框露出来，674。

修法：一排写死的横排换成 `ui/widgets/wrap_row.WrapRow`（放不下就折行、右边那组靠右、能缩的先缩）；下拉、长路径给一个小的
最窄宽度。这里锁住：每一页每个状态最窄 ≤ 600；工作区缩到 600 时页面上的键不许被挤得比它套了样式的 sizeHint 窄；
`WrapRow` 自己的几条规矩。

量的时候不注册中文字体（离屏平台上中文画成方块）：方块比真字体宽一点，量下来更严；也不改这个进程的字体库，别的用例不受影响。
库是临时 SQLite（`db.connect` 钉到它上面），零模型、零联网。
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
from PySide6.QtCore import QRect, QSize  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 4) -> None:
    for _ in range(n):
        _app.processEvents()


# ---------------------------------------------------------------- WrapRow 自己的规矩

class _Box(QWidget):
    """固定大小的方块（sizeHint / 最窄都是 w×h）。"""

    def __init__(self, w: int, h: int = 20, low: int | None = None) -> None:
        super().__init__()
        self._w, self._h, self._low = w, h, w if low is None else low

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._w, self._h)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._low, self._h)


def _row(lead, trail=(), *, gap=10):
    from ui.widgets.wrap_row import WrapRow

    host = QWidget()
    row = WrapRow(host, spacing=gap)
    for w, stretch in lead:
        row.addWidget(w, stretch)
    if trail:
        row.addStretch()
        for w in trail:
            row.addWidget(w)
    return host, row


def _place(row, width: int) -> int:
    height = row.heightForWidth(width)
    row.setGeometry(QRect(0, 0, width, height))
    return height


def test_one_line_when_there_is_room_and_trailing_keys_sit_at_the_right() -> None:
    a, b, k1, k2 = _Box(100), _Box(80), _Box(60), _Box(50)
    _host, row = _row([(a, 0), (b, 0)], [k1, k2])
    assert _place(row, 600) == 20
    assert a.geometry().x() == 0 and b.geometry().x() == 110
    assert k2.geometry().right() == 599 and k1.geometry().right() == k2.geometry().x() - 10 - 1


def test_minimum_is_the_widest_item_not_the_sum() -> None:
    _host, row = _row([(_Box(100), 0), (_Box(80), 0)], [_Box(160), _Box(50)])
    assert row.minimumSize().width() == 160
    assert row.sizeHint().width() == 100 + 80 + 160 + 50 + 3 * 10


def test_narrow_wraps_and_the_trailing_group_keeps_to_the_right() -> None:
    a, b, k1, k2 = _Box(100), _Box(80), _Box(60), _Box(50)
    _host, row = _row([(a, 0), (b, 0)], [k1, k2])
    assert _place(row, 250) == 50                              # 两行：a b ／ k1 k2
    assert a.geometry().y() == b.geometry().y() == 0
    assert k1.geometry().y() == k2.geometry().y() == 30
    assert k2.geometry().right() == 249


def test_a_trailing_group_wider_than_a_line_first_uses_the_room_left_on_the_last_line() -> None:
    a, k1, k2, k3 = _Box(100), _Box(120), _Box(120), _Box(120)
    _host, row = _row([(a, 0)], [k1, k2, k3])
    assert _place(row, 300) == 50                               # a k1 ／ k2 k3，不是三行
    assert k1.geometry().y() == 0 and k1.geometry().right() == 299
    assert k2.geometry().y() == k3.geometry().y() == 30


def test_hidden_items_take_no_room() -> None:
    a, hidden, b = _Box(100), _Box(300), _Box(80)
    _host, row = _row([(a, 0), (hidden, 0), (b, 0)])
    hidden.hide()
    assert row.minimumSize().width() == 100
    _place(row, 200)
    assert b.geometry().x() == 110, "藏着的项不许多算一个间隔"


def test_an_elastic_item_shrinks_before_the_row_wraps_and_takes_the_spare_room() -> None:
    note, k1 = _Box(300, low=40), _Box(100)
    _host, row = _row([(note, 1)], [k1])
    assert _place(row, 250) == 20, "能缩的灰字先缩，不折行"
    assert note.geometry().width() == 250 - 10 - 100
    _place(row, 600)
    assert note.geometry().width() == 300, "宽的时候给到它想要的宽度为止"
    assert k1.geometry().right() == 599


def test_items_are_centered_vertically_in_their_line() -> None:
    tall, short = _Box(50, 40), _Box(50, 20)
    _host, row = _row([(tall, 0), (short, 0)])
    _place(row, 400)
    assert short.geometry().y() == 10


def test_take_at_keeps_the_trailing_group_in_step() -> None:
    a, k = _Box(50), _Box(50)
    _host, row = _row([(a, 0)], [k])
    item = row.takeAt(0)
    assert item is not None and item.widget() is a
    a.setParent(None)
    _place(row, 400)
    assert k.geometry().right() == 399, "拿掉左边一项之后，右边那组照旧靠右"


# ---------------------------------------------------------------- 每一页、每个状态

@pytest.fixture
def window(monkeypatch, tmp_path):
    from activity import inbox_board
    from activity.main_window import MainWindow
    from bll.store import db as db_mod
    from ui.styles.loader import load_app_stylesheet

    db_path = str(tmp_path / "min_width.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("8钢", 500, 400)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    win = MainWindow()
    win.setStyleSheet(load_app_stylesheet())
    win.resize(1366, 800)
    win.show()
    _settle(6)
    win.oid = oid
    yield win
    win.close()
    _settle()


def _open_folder(win):
    orders = win._pages["orders"]                       # noqa: SLF001
    win._go("orders")                                   # noqa: SLF001
    orders.refresh()
    orders.enter_folder(win.oid)
    _settle()
    orders._preview_build(force=True)                   # noqa: SLF001 - conftest 关着 AUTO，这里点名拼一次
    _settle()
    return orders


def test_every_page_and_state_fits_the_work_area(window) -> None:
    from activity.main_window import _WORK_MIN_W

    win = window
    got: dict[str, int] = {}

    def note(name: str, page) -> None:
        _settle(3)
        got[name] = page.minimumSizeHint().width()

    for key, page in list(win._pages.items()):          # noqa: SLF001
        win._go(key)                                    # noqa: SLF001
        note(key, page)

    orders = _open_folder(win)
    assert not orders._preview_view.isHidden()          # noqa: SLF001 - 合同预览那一行真在量的里面
    for i in range(orders._folder_tabs.count()):        # noqa: SLF001
        orders._folder_tabs.setCurrentIndex(i)          # noqa: SLF001
        note(f"orders.folder.tab{i}", orders)
    orders._erp_btn.show()                              # noqa: SLF001 - 配了 ERP 的厂（锦绣前程）这颗键是摆着的
    note("orders.folder.erp", orders)
    orders._erp_btn.hide()                              # noqa: SLF001

    fmt = win._pages["format"]                          # noqa: SLF001
    win._go("format")                                   # noqa: SLF001
    for i in range(fmt._fmt_combo.count()):             # noqa: SLF001
        fmt._fmt_combo.setCurrentIndex(i)               # noqa: SLF001
        _settle()
        for j in range(max(1, fmt._layout_combo.count())):   # noqa: SLF001
            if fmt._layout_combo.count():               # noqa: SLF001
                fmt._layout_combo.setCurrentIndex(j)    # noqa: SLF001
            note(f"format.{fmt._fmt_combo.itemText(i)}.{fmt._layout_combo.itemText(j)}", fmt)   # noqa: SLF001

    knowledge = win._pages["dict"]                      # noqa: SLF001
    for key in ("normalize", "skills", "pages", "industry", "memory"):
        win._go("dict", {"focus": key})                 # noqa: SLF001
        note(f"dict.{key}", knowledge)

    access = win._pages["access"]                       # noqa: SLF001
    win._go("access")                                   # noqa: SLF001
    for key in ("people", "roles", "folders"):
        access.apply_params({"focus": key})
        note(f"access.{key}", access)

    audit = win._pages["audit"]                         # noqa: SLF001
    win._go("audit")                                    # noqa: SLF001
    for key in ("folders", "files"):
        audit._on_tab(key)                              # noqa: SLF001
        note(f"audit.{key}", audit)

    check = win._pages["check"]                         # noqa: SLF001
    win._go("check")                                    # noqa: SLF001
    check.add_box(quiet=True)
    check.add_box(quiet=True)
    note("check.four_boxes", check)

    settings = win._pages["settings"]                   # noqa: SLF001
    win._go("settings")                                 # noqa: SLF001
    for key in list(settings._pages_by_key):            # noqa: SLF001
        settings.show_section(key)
        note(f"settings.{key}", settings)

    # 车间页（2026-12-02）：右详情摊开时（工序进度、图纸对应两张表与一排排单的键）
    shop = win._pages["shop"]                           # noqa: SLF001
    win._go("shop")                                     # noqa: SLF001
    shop._show_detail(True)                             # noqa: SLF001
    note("shop.detail", shop)
    shop._show_detail(False)                            # noqa: SLF001

    too_wide = {k: v for k, v in got.items() if v > _WORK_MIN_W}
    assert not too_wide, f"这几页（状态）套上真样式表最窄比工作区下限 {_WORK_MIN_W} 宽：{too_wide}"


def test_no_key_on_a_page_is_squeezed_at_the_work_area_minimum(window) -> None:
    """工作区缩到下限时，页面上的键都按套了样式的 sizeHint 摆全，字不许被裁（截图实见过「导出订单/合」）。"""
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet
    from ui.widgets.pill_button import PillButton

    win = window
    orders = _open_folder(win)
    orders._erp_btn.show()                              # noqa: SLF001
    sheet = load_app_stylesheet()
    squeezed = []
    for key in ("orders", "audit", "excel", "deliver", "format", "check", "dict", "access", "settings", "pricing",
                "todos", "outsource", "customers", "meetings", "shop"):
        win._go(key)                                    # noqa: SLF001
        _settle()
        page = win._pages[key]                          # noqa: SLF001
        page.setParent(None)                            # 拿出来单独量：宽度给到下限
        page.setStyleSheet(sheet)
        page.resize(_WORK_MIN_W, 760)
        page.show()
        _settle(6)
        for b in page.findChildren(QPushButton):
            if b.window() is not page or not b.isVisibleTo(page):
                continue
            if type(b) not in (QPushButton, PillButton):
                continue
            if b.width() < b.sizeHint().width() - 2:
                squeezed.append(f"{key}:{b.text() or b.objectName()} {b.width()}<{b.sizeHint().width()}")
        page.hide()
        page.deleteLater()
    assert not squeezed, f"工作区缩到 {_WORK_MIN_W} 时这几颗键被挤窄了：{squeezed}"


def test_the_preview_bar_folds_to_one_line_high_even_when_narrow(window) -> None:
    """合同预览收着时整块只剩标题那一行；那一行窄得折成两行时按折出来的高度算，不把键切掉一半。"""
    orders = _open_folder(window)
    view = orders._preview_view                         # noqa: SLF001
    view.set_folded(True)
    _settle()
    m = view.layout().contentsMargins()
    need = view._bar.heightForWidth(view.width()) + m.top() + m.bottom()   # noqa: SLF001
    assert view.maximumHeight() >= need
    view.set_folded(False)
    _settle()
    assert view.maximumHeight() == 16777215
