"""审单详情「值」那一格的下拉：用真鼠标、真键盘点（2026-12-12 用户：「一些下拉选不上——比如磨边『精磨四边』、是 / 否的项，
选了什么都没发生」）。

原先的用例只调 `combo.activated.emit(i)`（`tests/probes_inbox.py`），从没真点开过下拉、真点过弹出来的那张列表——
Qt 自己的那条路（按下弹出、松开选中、先收起列表再发 `activated`、PySide2 上 `activated` 有数字与文字两种重载）一步都没走过。
这里照资源页的接法（`OrdersActivity._inbox_fill` 等：写 `form_drafts`、当场零模型重算、把新算的那一份摆回页签）把页签接到
一个临时库上，然后：

- 点下拉、等它弹出来、点列表里那一项（鼠标）；按 F4 弹出、方向键、回车（键盘）；
- 磨边有冲突（合同写粗磨、料单写精磨）、老格子没记 `seen`、可推断、没收到、人填过之后再换一个；
- 列表开着时后台换来一份新结论（AI 读完一份文件）：人的那一下照样要记上；
- 「是」那一边要写具体的、点了弹小窗，小窗里真点「保存」。

PySide6 上普通跑；Win7 那套（PySide2 + Python 3.8）照 `tools/win7_pytest.py` 的办法跑同步过去的这一份。
全部落在临时库，零联网、零模型。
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
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.inbox import actions, answers, service  # noqa: E402
from bll.inbox.checklist import CONFIRMED, CONFLICT, MANUAL  # noqa: E402
from bll.store import db  # noqa: E402
from tests import probes_inbox as probe  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402
from ui.widgets.inbox_panel import InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


# ======================================================================= 一单：磨边有冲突、粘附框可推断、彩釉没收到

def _order(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、粗磨四边\n2、粘附框见图")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    return conn, oid


class _Wired:
    """页签接到临时库上，接法照资源页（`OrdersActivity._inbox_fill` / `_inbox_fill_many` / `_inbox_confirm` /
    `_inbox_apply`）：写完当场零模型重算，新算的那一份摆回页签。"""

    def __init__(self, tmp_path, conn, oid):
        self.conn, self.oid = conn, oid
        self.said: list = []

        def connect():
            return db.connect(tmp_path / "inbox.db")

        self.connect = connect
        panel = InboxPanel()
        panel.exec_dialogs = False
        panel.resize(1100, 900)
        panel.fill_requested.connect(lambda k, v: self._apply(
            actions.write(oid, panel.result(), k, "fill", v, connect=connect)))
        panel.confirm_requested.connect(lambda k, v: self._apply(
            actions.write(oid, panel.result(), k, "confirm", v, connect=connect)))
        panel.clear_requested.connect(lambda k: self._apply(
            actions.write(oid, panel.result(), k, "clear", connect=connect)))
        panel.answers_requested.connect(lambda picks: self._apply(
            actions.fill_many(oid, panel.result(), picks, connect=connect)))
        self.panel = panel
        panel.show_result(service.evaluate(conn, oid, plant={}))
        panel.show()
        QTest.qWaitForWindowExposed(panel)

    def _apply(self, out) -> None:
        self.said.append(out.said)
        if out.result is not None:
            self.panel.show_result(out.result)

    def cell(self, key: str):
        cell = probe.cell_for(self.panel, key)
        assert cell is not None, f"「{key}」那一格没摆下拉"
        return cell

    def answer(self, key: str) -> dict:
        return answers.load(self.conn, self.oid).get(key) or {}

    def row(self, key: str):
        return item(self.panel.result(), key)

    def close(self) -> None:
        self.panel.hide()
        self.panel.deleteLater()
        QApplication.processEvents()


@pytest.fixture
def wired(tmp_path):
    conn, oid = _order(tmp_path)
    w = _Wired(tmp_path, conn, oid)
    yield w
    w.close()


def _wait(cond, ms: int = 2000) -> bool:
    for _ in range(ms // 20):
        if cond():
            return True
        QTest.qWait(20)
    return bool(cond())


def _open_popup(combo) -> None:
    """真点下拉：按下就弹出那张列表。"""
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    assert _wait(lambda: combo.view().isVisible()), "点了下拉，列表没弹出来"


def _row_index(combo, text: str) -> int:
    for i in range(combo.count()):
        if text in (combo.itemText(i), combo.itemData(i)):
            return i
    raise KeyError(text)


def _click_item(combo, text: str) -> None:
    """真点列表里那一项：等过双击间隔（Qt 在弹出后这一段里不认松开），再在那一项的正中按下、松开。"""
    view = combo.view()
    rect = view.visualRect(combo.model().index(_row_index(combo, text), 0))
    QTest.qWait(QApplication.doubleClickInterval() + 80)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    QApplication.processEvents()


def _pick(w: _Wired, key: str, text: str) -> None:
    combo = w.cell(key).combo
    _open_popup(combo)
    _click_item(combo, text)
    assert _wait(lambda: not combo.isVisible() or not combo.view().isVisible())


def _keyboard_pick(w: _Wired, key: str, text: str) -> None:
    """键盘：焦点放进下拉、F4 弹出列表、方向键走到那一项、回车。"""
    combo = w.cell(key).combo
    combo.setFocus()
    QTest.keyClick(combo, Qt.Key.Key_F4)
    assert _wait(lambda: combo.view().isVisible()), "按 F4 列表没弹出来"
    view = combo.view()
    target = _row_index(combo, text)
    for _ in range(combo.count() + 1):
        if view.currentIndex().row() == target:
            break
        QTest.keyClick(view, Qt.Key.Key_Down)
    assert view.currentIndex().row() == target
    QTest.keyClick(view, Qt.Key.Key_Return)
    QApplication.processEvents()


# ======================================================================= 鼠标

def test_the_activated_signal_reaches_the_cell_with_a_real_click(wired):
    """真点一下，`activated` 送到格子里的是什么（PySide2 上有数字与文字两种重载）——格子两种都得认。"""
    combo = wired.cell("frit").combo
    got: list = []
    combo.activated.connect(lambda *a: got.append(a))
    _pick(wired, "frit", "否")
    assert got, "真点了列表里的一项，activated 一次都没发"
    assert wired.answer("frit").get("value") == "否"


def test_picking_fine_grinding_on_a_conflict_row_by_mouse(wired):
    """磨边：合同写粗磨、料单写精磨（有冲突），下拉里真点「精磨四边」——记下、记着当时看到的两种说法、这一行定了。"""
    assert wired.row("edge").status == CONFLICT
    _pick(wired, "edge", "精磨四边")
    cell = wired.answer("edge")
    assert cell.get("value") == "精磨四边"
    assert set(cell.get("seen") or ()) == {"精磨四边", "粗磨四边"}
    edge = wired.row("edge")
    assert (edge.status, edge.value) == (MANUAL, "精磨四边")
    assert probe.shown_option(wired.cell("edge")) == "精磨四边"


def test_picking_no_on_an_inferred_yes_by_mouse(wired):
    """粘附框：加工要求写「粘附框见图」推出「是」；真点「否」——记下，下拉上摆着「否」，粘附框图纸跟着不问。"""
    assert wired.row("adhesive_frame").status == "inferred"
    _pick(wired, "adhesive_frame", "否")
    assert wired.answer("adhesive_frame").get("value") == "否"
    assert wired.row("adhesive_frame").status == MANUAL
    assert probe.shown_option(wired.cell("adhesive_frame")) == "否"
    assert wired.row("adhesive_frame_drawing").status == "not_needed"


def test_picking_the_inferred_value_by_mouse_confirms_it(wired):
    """可推断的那一个真点一下 = 确认推断。"""
    _pick(wired, "gas", "否")
    assert wired.answer("gas").get("mode") == "confirm"
    assert wired.row("gas").status == CONFIRMED


def test_picking_on_a_missing_row_by_mouse(wired):
    """没收到（下拉里摆灰色「未提供」）：真点「否」记下。"""
    assert wired.row("frit").status == "missing"
    _pick(wired, "frit", "否")
    assert wired.answer("frit").get("value") == "否"
    assert probe.shown_option(wired.cell("frit")) == "否"
    assert not wired.cell("frit").combo.property("unset")


def test_changing_a_manual_answer_by_mouse(wired):
    """人填过「否」，再真点「是」——要写具体的那一扇小窗弹出来，小窗里真点「保存」。"""
    _pick(wired, "frit", "否")
    seen: list = []

    def hook(dlg):
        seen.append(dlg.field_keys())
        probe.set_field(dlg, "frit_pattern", "满版彩釉")
        save = dlg.findChild(QPushButton, "inboxPickSave")
        QTest.mouseClick(save, Qt.MouseButton.LeftButton)

    wired.panel.pick_hook = hook
    _pick(wired, "frit", "是")
    assert seen == [["frit_pattern", "frit_color"]]
    assert wired.answer("frit").get("value") == "是"
    assert wired.answer("frit_pattern").get("value") == "满版彩釉"
    assert probe.shown_option(wired.cell("frit")) == "是"


def test_an_old_answer_without_seen_shows_its_pick_and_takes_a_new_click(tmp_path):
    """2026-12-07 之前填的老格子（没记 `seen`）：照旧是有冲突，可下拉上要摆着人选过的那一个（原先什么都不摆，
    看着就是没选上）；再真点一次同一个，记上 `seen`、这一行定了。"""
    conn, oid = _order(tmp_path)
    answers.fill(conn, oid, "edge", "精磨四边", label="磨边", actor="t@pc")      # 老格子：没有 seen
    w = _Wired(tmp_path, conn, oid)
    try:
        assert w.row("edge").status == CONFLICT
        assert probe.shown_option(w.cell("edge")) == "精磨四边"
        _pick(w, "edge", "精磨四边")
        assert set(w.answer("edge").get("seen") or ()) == {"精磨四边", "粗磨四边"}
        assert w.row("edge").status == MANUAL
        assert probe.shown_option(w.cell("edge")) == "精磨四边"
    finally:
        w.close()


def test_a_redraw_while_the_list_is_open_does_not_swallow_the_click(wired):
    """列表开着时后台换来一份新结论（AI 读完一份文件、说明变了）：原先整棵树当场重摆、那个下拉被收掉，
    人点下去的那一项落了空。现在等列表收起再摆，人的那一下照样记上。"""
    combo = wired.cell("frit").combo
    _open_popup(combo)
    wired.panel.show_result(wired.panel.result(), ai_said="后台换来的一份")
    assert combo.view().isVisible(), "列表开着时被重摆收掉了"
    _click_item(combo, "否")
    assert _wait(lambda: wired.answer("frit").get("value") == "否")
    assert probe.shown_option(wired.cell("frit")) == "否"


def test_the_pending_redraw_is_shown_once_the_list_closes_without_a_pick(wired):
    """列表开着时攒下的那一份，人没选、按 Esc 收起列表之后照样摆上。"""
    combo = wired.cell("frit").combo
    _open_popup(combo)
    wired.panel.show_result(wired.panel.result(), ai_said="后台换来的一份")
    QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    assert _wait(lambda: any(wired.panel.tree().topLevelItem(i).text(0) == "说明"
                             for i in range(wired.panel.tree().topLevelItemCount())))


def test_a_save_that_landed_with_the_same_look_keeps_the_pick(wired):
    """记上了、重算出来的那一份摆出来一个字没变（页签不重摆）：下拉不许被放回原来那一个。"""
    _pick(wired, "frit", "否")
    _pick(wired, "frit", "否")                     # 同一个再选一次：记上了，摆的样子没变
    assert probe.shown_option(wired.cell("frit")) == "否"
    assert wired.answer("frit").get("value") == "否"


def test_a_landed_save_whose_redraw_is_skipped_does_not_snap_back(tmp_path):
    """资源页记下了、交回来的是摆出来一个字都不变的一份（页签不重摆、这一格还在）：原先照「这一格还在 = 没记下」
    把下拉放回原来那一个（没收到的就是灰色「未提供」），人看着就是没选上。现在看页签手上那一份换没换。"""
    import copy

    conn, oid = _order(tmp_path)
    panel = InboxPanel()
    panel.resize(1100, 900)
    try:
        panel.show_result(service.evaluate(conn, oid, plant={}))
        panel.fill_requested.connect(lambda _k, _v: panel.show_result(copy.copy(panel.result())))
        panel.show()
        QTest.qWaitForWindowExposed(panel)
        cell = probe.cell_for(panel, "frit")
        _open_popup(cell.combo)
        _click_item(cell.combo, "否")
        assert probe.cell_for(panel, "frit") is cell             # 没重摆
        assert probe.shown_option(cell) == "否"
    finally:
        panel.hide()
        panel.deleteLater()
        QApplication.processEvents()


# ======================================================================= 键盘

def test_keyboard_pick_on_the_conflict_row(wired):
    _keyboard_pick(wired, "edge", "精磨四边")
    assert wired.answer("edge").get("value") == "精磨四边"
    assert wired.row("edge").status == MANUAL


def test_keyboard_pick_on_a_missing_row(wired):
    _keyboard_pick(wired, "frit", "否")
    assert wired.answer("frit").get("value") == "否"
    assert probe.shown_option(wired.cell("frit")) == "否"


def test_keys_on_a_closed_list_do_not_write(wired):
    """列表收着、焦点留在下拉上（人刚在里面点过一次）：方向键、翻页、Home / End、敲一个字都不换格、不写（2026-12-12 复核）——
    有冲突那一行原先按一下 Down 就写进第一份资料的说法、冲突当场消失。F4 照旧弹出列表。"""
    combo = wired.cell("edge").combo
    combo.setFocus()
    before = combo.currentIndex()
    for key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_End, Qt.Key.Key_Home):
        QTest.keyClick(combo, key)
    QTest.keyClicks(combo, "j")              # 敲一个字（离屏上 keyClicks 打中文会让进程直接退出，用字母）
    QApplication.processEvents()
    assert not combo.view().isVisible() and combo.currentIndex() == before
    assert not wired.answer("edge"), "一个键都不许替人记下一项"
    assert wired.row("edge").status == "conflict"
    QTest.keyClick(combo, Qt.Key.Key_F4)
    assert _wait(lambda: combo.view().isVisible()), "F4 照旧弹出列表"
    QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    QApplication.processEvents()


# ======================================================================= 资源页那一整套（真页面、真调度）

@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    """真资源页：页签接的是 `OrdersActivity._inbox_fill` 那一套（写库、当场重算、交给调度、调度发 changed 再摆回页签）。"""
    from activity import inbox_board
    from bll.store import db as db_mod

    db_path = str(tmp_path / "inbox.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn, oid = _order(tmp_path)
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid = oid
    p.resize(1400, 1000)
    yield p
    p.hide()
    p.inbox_board.shutdown()
    p.deleteLater()
    QApplication.processEvents()


def _open_inbox(p):
    p.refresh()
    p.enter_folder(p.oid)
    p.show_section("inbox")
    p.show()
    QTest.qWaitForWindowExposed(p)
    panel = p._inbox_panel              # noqa: SLF001
    assert panel.result() is not None
    return panel


def test_a_real_click_on_the_resources_page_records_the_pick(orders_page):
    from bll.store import db as db_mod

    panel = _open_inbox(orders_page)
    assert item(panel.result(), "edge").status == CONFLICT
    combo = probe.cell_for(panel, "edge").combo
    _open_popup(combo)
    _click_item(combo, "精磨四边")
    assert orders_page._hint.text() == "已记下「磨边」：精磨四边"            # noqa: SLF001
    assert item(panel.result(), "edge").status == MANUAL
    conn = db_mod.connect()
    try:
        assert answers.load(conn, orders_page.oid)["edge"]["value"] == "精磨四边"
    finally:
        conn.close()


def test_the_board_redrawing_while_the_list_is_open_does_not_swallow_the_click(orders_page):
    """后台那一轮交来 AI 说的那一句（调度发 changed → 页签重摆）恰好碰上人正开着下拉：等列表收起再摆，人点的那一项照样记上。"""
    panel = _open_inbox(orders_page)
    combo = probe.cell_for(panel, "frit").combo
    _open_popup(combo)
    orders_page.inbox_board._on_ai_said(orders_page.oid, "后台读完了一份文件")     # noqa: SLF001
    assert combo.view().isVisible(), "列表开着时被重摆收掉了"
    _click_item(combo, "否")
    assert orders_page._hint.text() == "已记下「彩釉」：否"                       # noqa: SLF001
    assert probe.shown_option(probe.cell_for(panel, "frit")) == "否"
    assert _wait(lambda: any(panel.tree().topLevelItem(i).text(0) == "说明"
                             for i in range(panel.tree().topLevelItemCount())))
