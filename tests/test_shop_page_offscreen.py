# -*- coding: utf-8 -*-
"""车间页（`activity/shop_activity.py`）与它的查看窗控制器（`activity/shop_viewer.py`）、两扇小窗（2026-12-02 车间草稿本）。

钉住：
- 排单的人看到「待下发 / 已下发 / 完工」三段与排单那几颗键；工人一样都看不到（根本不摆），只看得到已下发给他工序的单；
- 选中一张：右详情的工序进度（勾了几行 / 共几行、最后是谁勾的、ERP 报的，没有写「未提供」）与图纸对应（等核过的只有排单的人看得到）；
- 「下发」之后状态行是 bll 交回的那一句（`text.RELEASED_OK`）、表里状态跟着变（换到「已下发」那一段）；
- 流程卡号回车：找到就选中那张、打开查看窗、点亮那一行；找不到写那一句；
- 车间那四张表没建：整页只剩状态行那一句；
- `apply_params`：`order_no`（排单的人没有这一单就填进框里）、`find`、`sheet_id`；
- 查看窗控制器：打开 → 页图请求 → 标注提交 → 结果对账 → 轮询拿到别人写的 → 撤回之后锁住；
- 车间名单窗：非管理员改不了「排单」，保存调到 `access.set_member`；指定图纸窗：保存调到 `pins.set_row` 等并 rematch。

库是 conftest 隔离的临时 SQLite；身份直接造 `Identity`、换掉 `bll.auth.service.current_identity`；后台一律 `upload_tasks.SYNC`
（conftest 置上）当场跑完，轮询的计时器手动走（`probes_shop.poll_now`）。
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
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth.service import Identity  # noqa: E402
from bll.shop import access, ink, manifest as mf, marks, model, service, store, text  # noqa: E402
from bll.shop import config as shop_config  # noqa: E402
from bll.store import db  # noqa: E402
from tests import probes_shop as ps  # noqa: E402
from ui.widgets import shop_canvas  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_slot_errors")

_app = QApplication.instance() or QApplication([])

ORDER = "JX260801004"
FLOW = ["切割", "磨边", "钢化", "中空"]


def _who(name: str, membership: str = "pro", feats=None, lim=()) -> Identity:
    return Identity(name, membership, "cloud", "jxqc", caps=(), limits=tuple(lim), features=feats)


ADMIN = _who("boss", "admin")


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda *_a, **_k: ident)
    return use


# ---------------------------------------------------------------- 造任务单（同 tests/test_shop_core.py）

def _task(task_no: str = f"{ORDER}.1", order_uid: str = "9001", rows: int = 3) -> model.ShopTask:
    task = model.ShopTask(task_no=task_no, order_no=task_no.split(".")[0], order_uid=order_uid, customer="某客户",
                          project="某项目", product="6mm钢化", flow=list(FLOW))
    for i in range(rows):
        task.rows.append(model.TaskRow(seq=i + 1, glass_no=f"BL-{i + 1:02d}", width_mm=1000 + i, height_mm=2000,
                                       qty=2, flow_card_text=f"{i * 2 + 1:03d},{i * 2 + 2:03d}"))
    model.assign_row_keys(task.rows)
    return task


def _manifest(task: model.ShopTask, *, pending: bool = False) -> dict:
    conf = shop_config.settings({})
    rows = []
    for i, r in enumerate(task.rows):
        y0 = 100 + i * 34
        rows.append({"key": r.row_key, "seq": r.seq, "glass_no": r.glass_no, "w": r.width_mm, "h": r.height_mm,
                     "qty": r.qty, "cards": r.flow_cards(), "card_text": r.flow_card_text, "refs": [], "page": 0,
                     "y0": y0, "y1": y0 + 34,
                     "cells": {s: [500 + j * 40, y0, 540 + j * 40, y0 + 34] for j, s in enumerate(task.flow)},
                     "dwg": None, "drawings": ["dabcp1"] if i == 0 else []})
    return {"v": mf.VERSION, "task": {"task_no": task.task_no}, "flow": shop_config.flow_colors(task.flow, conf),
            "pages": [{"key": "spage1", "sha": "a" * 64, "w": 842, "h": 595, "px": [1754, 1240]}],
            "rows": rows,
            "drawings": [{"key": "dabcp1", "sha": "b" * 64, "w": 842, "h": 595, "px": [1754, 1240],
                          "title": "BLJG-201 幕墙玻璃加工图", "how": mf.HOW_GLASS if pending else mf.HOW_REF,
                          "pending": pending}],
            "changed": [], "synced_at": "2026-12-02 10:00:00"}


def _seed(task: model.ShopTask, *, state: str = model.RELEASED, pending: bool = False) -> int:
    conn = db.connect()
    try:
        sheet, _new = store.upsert_sheet(conn, task, synced_at="2026-12-02 10:00:00")
        conn.commit()
        assert store.add_rev(conn, sheet, _manifest(task, pending=pending), content_hash=model.content_hash(task),
                             layout_ver=1) == 1
        if state != model.DRAFT:
            assert store.set_state(conn, store.get_sheet(conn, sheet.id), state, by="boss")
        return sheet.id
    finally:
        conn.close()


def _crew(user: str, steps, role: str = store.ROLE_WORKER) -> None:
    conn = db.connect()
    try:
        boss = access.viewer(conn, ADMIN)
        assert access.set_member(conn, boss, user, name=user, steps=list(steps), role=role)[0]
    finally:
        conn.close()


def _append(ident: Identity, sheet_id: int, ops) -> marks.Appended:
    conn = db.connect()
    try:
        return marks.append(conn, access.viewer(conn, ident), sheet_id, ops, device="平板1")
    finally:
        conn.close()


def _withdraw(sheet_id: int) -> tuple:
    conn = db.connect()
    try:
        return service.withdraw(conn, access.viewer(conn, ADMIN), sheet_id)
    finally:
        conn.close()


# ---------------------------------------------------------------- 页与假的同步调度

class _Board(QObject):
    """壳层那一份 `ShopBoard` 的样子：几个信号 + 记下人点了什么。"""

    changed = Signal()
    busy_changed = Signal(bool)
    said = Signal(str)
    progress = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.calls: list = []
        self.last_notes: list = []
        self.busy = False

    def is_busy(self) -> bool:
        return self.busy

    def sync_now(self, order_nos=()) -> None:
        self.calls.append(("sync", tuple(order_nos)))

    def read_pdf(self, order_nos) -> None:
        self.calls.append(("pdf", tuple(order_nos)))

    def rematch(self, order_no: str) -> None:
        self.calls.append(("rematch", order_no))


_PAGES: list = []


def _page(board=None):
    from activity.shop_activity import ShopActivity

    page = ShopActivity()
    page._exec_dialogs = False                                    # noqa: SLF001
    board = board if board is not None else _Board()
    page.shop_board_provider = lambda: board
    page.resize(1280, 820)
    page.show()
    _app.processEvents()
    _PAGES.append(page)
    return page, board


@pytest.fixture(autouse=True)
def _close_pages():
    yield
    while _PAGES:
        page = _PAGES.pop()
        try:
            page.stop_workers()
            page.close()
            page.deleteLater()
        except RuntimeError:
            pass
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()


def _shown(widget) -> bool:
    return not widget.isHidden()


# ================================================================ 段与键按身份摆

def test_a_planner_sees_three_segments_and_the_planning_keys_a_worker_sees_neither(as_user) -> None:
    a = _seed(_task(f"{ORDER}.1"), state=model.DRAFT)
    b = _seed(_task(f"{ORDER}.2"))
    _crew("temper", ["钢化"])

    as_user(ADMIN)
    page, _board = _page()
    page.on_enter(None)
    assert _shown(ps.segment_tabs(page)) and ps.segment_tabs(page).labels() == ["待下发", "已下发", "完工"]
    assert all(_shown(w) for w in ps.plan_widgets(page))
    assert ps.segment(page) == service.SEG_DRAFT
    assert [r[0] for r in ps.sheet_rows(page)] == [f"{ORDER}.1"]
    ps.segment_tabs(page).buttons[service.SEG_RELEASED].click()
    assert ps.segment(page) == service.SEG_RELEASED and [r[0] for r in ps.sheet_rows(page)] == [f"{ORDER}.2"]
    assert ps.page_hint(page) == ""

    as_user(_who("temper"))
    worker, _ = _page()
    worker.on_enter(None)
    assert not any(_shown(w) for w in ps.plan_widgets(worker)), "不是排单的人：段切换与排单的键根本不摆"
    assert _shown(ps.page_button(worker, "open"))
    assert [r[0] for r in ps.sheet_rows(worker)] == [f"{ORDER}.2"], "工人只看得到已下发、流程里有他工序的单"
    assert ps.page_count(worker) == text.SHEET_COUNT.format(n=1)
    assert a and b


def test_a_planner_role_without_the_plan_feature_gets_no_planning_keys(as_user) -> None:
    _seed(_task(f"{ORDER}.1"))
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    assert all(_shown(w) for w in ps.plan_widgets(page))
    _crew("p1", [], role=store.ROLE_PLANNER)
    as_user(_who("p1", feats=("shop", "shop.mark")))             # 名单里是排单的人，岗位里没有「排单」那一项
    page.on_identity_changed()
    assert not any(_shown(w) for w in ps.plan_widgets(page))


def test_a_worker_only_sees_sheets_released_to_one_of_his_steps(as_user) -> None:
    _seed(_task(f"{ORDER}.1"))
    _seed(_task(f"{ORDER}.2"), state=model.DRAFT)
    _crew("drill", ["打孔"])
    as_user(_who("drill"))
    page, _ = _page()
    page.on_enter(None)
    assert ps.sheet_rows(page) == [] and ps.page_count(page) == text.SHEET_NONE


# ================================================================ 右详情

def test_selecting_a_sheet_fills_the_step_progress_and_the_drawing_table(as_user) -> None:
    task = _task(f"{ORDER}.1")
    sid = _seed(task, pending=True)
    _crew("temper", ["钢化"])
    got = _append(_who("temper"), sid, [{"cid": ink.new_cid(), "op": "tick", "layer": "钢化", "row": task.rows[0].row_key}])
    assert got.results[0]["status"] == "ok"
    conn = db.connect()
    try:
        store.touch(conn, sid, erp_progress={"钢化": {"done": 2, "total": 6}})
    finally:
        conn.close()

    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    ps.segment_tabs(page).buttons[service.SEG_RELEASED].click()
    assert ps.sheet_rows(page)[0][4] == "切割 0/3  磨边 0/3  钢化 1/3  中空 0/3", "排单的人：每道工序都摆"
    ps.select_sheet_row(page, 0)
    assert not ps.detail_hidden(page) and ps.selected_sheet(page) == sid
    steps = ps.step_rows(page)
    assert [r[0] for r in steps] == FLOW
    temper = steps[2]
    assert temper[1] == "1/3" and temper[2].startswith("temper ") and temper[3] == "2/6 片"
    assert steps[0][1] == "0/3" and steps[0][2] == "" and steps[0][3] == text.NOT_GIVEN
    assert ps.drawing_rows(page) == [["BLJG-201 幕墙玻璃加工图", mf.HOW_ZH[mf.HOW_GLASS], text.DRAWING_PENDING]]
    assert ps.page_button(page, "withdraw").isEnabled() and not ps.page_button(page, "release").isEnabled()
    assert not ps.page_button(page, "check").isEnabled(), "图纸表里还没选中等核过的那一页"
    ps.select_drawing_rows(page, [0])
    assert ps.page_button(page, "check").isEnabled()

    as_user(_who("temper"))
    worker, _ = _page()
    worker.on_enter(None)
    assert ps.sheet_rows(worker)[0][4] == "钢化 1/3", "工人：只摆他那几道工序"
    ps.select_sheet_row(worker, 0)
    assert ps.drawing_rows(worker) == [], "还等排单的人点过的图纸页工人看不到"


def test_states_that_are_shut_are_drawn_in_the_warning_color(as_user) -> None:
    from ui.widgets.line_icons import token_color

    sid = _seed(_task(f"{ORDER}.1"))
    assert _withdraw(sid)[0]
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    assert [r[0] for r in ps.sheet_rows(page)] == [f"{ORDER}.1"]          # 撤回的留在「待下发」那一段
    cell = ps.sheet_cell(page, 0, 5)
    assert cell.text() == model.STATE_ZH[model.WITHDRAWN]
    assert cell.foreground().color().name() == token_color("state.warn").name()


# ================================================================ 排单的键

def test_release_says_the_bll_sentence_and_the_row_moves_to_released(as_user) -> None:
    sid = _seed(_task(f"{ORDER}.1"), state=model.DRAFT)
    _crew("temper", ["钢化"])
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    ps.select_sheet_row(page, 0)
    assert ps.page_button(page, "release").isEnabled()
    ps.page_button(page, "release").click()
    assert ps.page_hint(page) == text.RELEASED_OK.format(task_no=f"{ORDER}.1", people=1)
    assert ps.segment(page) == service.SEG_RELEASED, "下发之后换到它现在那一段"
    assert ps.selected_sheet(page) == sid and ps.sheet_rows(page)[0][5] == model.STATE_ZH[model.RELEASED]
    assert ps.page_button(page, "withdraw").isEnabled() and not ps.page_button(page, "release").isEnabled()


def test_moving_and_only_and_finish(as_user) -> None:
    a = _seed(_task(f"{ORDER}.1"), state=model.DRAFT)
    b = _seed(_task(f"{ORDER}.2"), state=model.DRAFT)
    _crew("temper", ["钢化"])
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    assert [r[0] for r in ps.sheet_rows(page)] == [f"{ORDER}.1", f"{ORDER}.2"]
    ps.select_sheet_row(page, 1)
    assert not ps.page_button(page, "down").isEnabled() and ps.page_button(page, "up").isEnabled()
    ps.page_button(page, "up").click()
    assert ps.page_hint(page) == text.MOVED_OK.format(task_no=f"{ORDER}.2", pos=1)
    assert [r[0] for r in ps.sheet_rows(page)] == [f"{ORDER}.2", f"{ORDER}.1"] and ps.selected_sheet(page) == b

    ps.page_button(page, "only").click()
    dlg = ps.last_dialog(page)
    assert dlg is not None
    from PySide6.QtCore import Qt as _Qt

    names = [dlg._list.item(i).text() for i in range(dlg._list.count())]        # noqa: SLF001
    assert "temper" in names, "名单上没停用的工人"
    dlg._list.item(names.index("temper")).setCheckState(_Qt.CheckState.Checked)  # noqa: SLF001
    dlg.accept()
    assert ps.page_hint(page) == text.ONLY_OK.format(task_no=f"{ORDER}.2", people="temper")

    ps.page_button(page, "finish").click()
    assert ps.page_hint(page) == text.DONE_OK.format(task_no=f"{ORDER}.2")
    assert ps.segment(page) == service.SEG_DONE and ps.page_button(page, "reopen").isEnabled()
    assert a


# ================================================================ 找

def _png(path: Path) -> str:
    image = QImage(1754, 1240, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    assert image.save(str(path))
    return str(path)


@pytest.fixture
def page_images(monkeypatch, tmp_path):
    """页图「取回来」就是一张白图（不碰云）。"""
    from bll.shop import pages

    path = _png(tmp_path / "页.png")
    asked: list = []

    def fetch(sha):
        asked.append(sha)
        return path, ""

    monkeypatch.setattr(pages, "fetch", fetch)
    return asked


def test_a_flow_card_number_selects_opens_and_lights_that_row(as_user, page_images) -> None:
    task = _task(f"{ORDER}.1")
    sid = _seed(task)
    _seed(_task(f"{ORDER}.2"))
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    assert ps.segment(page) == service.SEG_DRAFT and ps.sheet_rows(page) == []
    ps.find_box(page).setText(f"{ORDER}.003")
    ps.find_box(page).returnPressed.emit()
    assert ps.page_hint(page) == text.CARD_FOUND.format(card=f"{ORDER}.003", task_no=f"{ORDER}.1", seq=2)
    assert ps.segment(page) == service.SEG_RELEASED and ps.selected_sheet(page) == sid
    viewer = ps.viewers(page)[sid]
    window = ps.viewer_window(viewer)
    assert window is not None and window.isVisible()
    canvas = ps.canvas_of(window)
    lit = ps.lit_item(canvas)
    assert lit is not None
    assert "a" * 64 in page_images


def test_a_number_that_is_not_there_says_so(as_user) -> None:
    _seed(_task(f"{ORDER}.1"))
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    ps.find_box(page).setText(f"{ORDER}.999")
    page.find_now()
    assert ps.page_hint(page) == text.CARD_NOT_FOUND.format(card=f"{ORDER}.999")
    assert ps.viewers(page) == {}


def test_without_the_shop_tables_the_page_is_only_that_one_sentence(as_user) -> None:
    conn = db.connect()
    try:
        for name in store.TABLES:
            conn.execute(f"DROP TABLE {name}")
        conn.commit()
    finally:
        conn.close()
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter(None)
    assert ps.page_hint(page) == text.MISSING
    assert ps.body_hidden(page) and ps.find_box(page).isHidden()
    assert not any(_shown(w) for w in ps.plan_widgets(page))


def test_apply_params_order_no_find_and_sheet_id(as_user, page_images) -> None:
    a = _seed(_task(f"{ORDER}.1"))
    b = _seed(_task(f"{ORDER}.2"))
    as_user(ADMIN)
    page, _ = _page()
    page.on_enter({"order_no": ORDER})
    assert ps.selected_sheet(page) == a and ps.viewers(page) == {}, "订单号：选中排在最前的那张，不打开"
    page.apply_params({"order_no": "JX260809999"})
    assert ps.find_box(page).text() == "JX260809999", "排单的人还没有这一单：订单号填进框里"
    page.apply_params({"find": f"{ORDER}.2"})
    assert ps.selected_sheet(page) == b and b in ps.viewers(page)
    said = page.apply_params({"sheet_id": a})
    assert ps.selected_sheet(page) == a and a in ps.viewers(page)
    assert said


def test_sync_and_read_pdf_go_to_the_board_with_the_order_in_the_box(as_user) -> None:
    as_user(ADMIN)
    page, board = _page()
    page.on_enter(None)
    assert not ps.page_button(page, "pdf").isEnabled(), "框里没有订单号：灰着"
    ps.page_button(page, "sync").click()
    ps.find_box(page).setText(f"{ORDER}.2.016")
    assert ps.page_button(page, "pdf").isEnabled()
    ps.page_button(page, "sync").click()
    ps.page_button(page, "pdf").click()
    assert board.calls == [("sync", ()), ("sync", (ORDER,)), ("pdf", (ORDER,))]
    board.last_notes = ["BLJG-201：取不回来"]
    board.said.emit("JX260801004：新读入 2 张。")
    assert ps.page_hint(page) == "JX260801004：新读入 2 张。" and ps.page_notes(page) == "BLJG-201：取不回来"
    board.busy = True
    board.busy_changed.emit(True)
    assert not ps.page_button(page, "sync").isEnabled()


# ================================================================ 查看窗控制器

def _mouse(kind, pos, button, buttons) -> QMouseEvent:
    return QMouseEvent(kind, QPointF(pos), QPointF(pos), button, buttons, Qt.KeyboardModifier.NoModifier)


def _click(canvas, pos) -> None:
    QApplication.sendEvent(canvas.viewport(), _mouse(QEvent.Type.MouseButtonPress, pos, Qt.MouseButton.LeftButton,
                                                     Qt.MouseButton.LeftButton))
    QApplication.sendEvent(canvas.viewport(), _mouse(QEvent.Type.MouseButtonRelease, pos, Qt.MouseButton.LeftButton,
                                                     Qt.MouseButton.NoButton))


def test_the_viewer_opens_fetches_pages_writes_settles_follows_and_locks_when_withdrawn(as_user, page_images) -> None:
    task = _task(f"{ORDER}.1")
    sid = _seed(task)
    _crew("temper", ["钢化"])
    _crew("cut", ["切割"])
    as_user(_who("temper"))
    page, _ = _page()
    page.on_enter(None)
    ps.select_sheet_row(page, 0)
    page_btn = ps.page_button(page, "open")
    page_btn.click()
    viewer = ps.viewers(page)[sid]
    window = ps.viewer_window(viewer)
    canvas = ps.canvas_of(window)
    assert window.isVisible() and set(page_images) == {"a" * 64, "b" * 64}
    assert ps.image_paths(canvas).get("a" * 64)
    assert ps.poll_timer(viewer).isActive()
    page_btn.click()
    assert ps.viewers(page)[sid] is viewer and ps.viewer_window(viewer) is window, "再点一次只把已开的窗抬到前面"

    # 写：勾钢化那一格 → 交给 marks.append → 结果对账（不再挂着、勾画在那儿）
    ps.tool_button(window, shop_canvas.TOOL_TICK).click()
    window.resize(1100, 720)
    _app.processEvents()
    _click(canvas, ps.view_pos(canvas, "spage1", 200, 117))
    assert ps.pending_cids(canvas) == [] and ps.queued_ops(viewer) == []
    assert ps.tick_keys(canvas) == {(task.rows[0].row_key, "钢化")}
    assert ps.said_text(window) == text.TICKED.format(seq=1, layer="钢化")

    # 别人写的：轮询拿回来
    got = _append(_who("cut"), sid, [{"cid": ink.new_cid(), "op": "tick", "layer": "切割", "row": task.rows[1].row_key}])
    assert got.results[0]["status"] == "ok"
    ps.poll_now(viewer)
    assert (task.rows[1].row_key, "切割") in ps.tick_keys(canvas)
    assert ps.viewer_cursor(viewer) == got.results[0]["seq"]

    # 撤回之后：轮询只给状态，画布锁住
    assert _withdraw(sid)[0]
    ps.poll_now(viewer)
    assert ps.locked(canvas) and ps.alert_text(window) == text.WITHDRAWN

    window.close()
    _app.processEvents()
    assert ps.viewers(page) == {} and not ps.poll_timer(viewer).isActive()


def test_a_role_without_mark_opens_the_sheet_read_only(as_user, page_images) -> None:
    """岗位没有「勾单与标注」：排单的人 bll 照样给每一层（`access.layers` 不看 can_mark），控制器把可写层置空交给窗。"""
    sid = _seed(_task(f"{ORDER}.1"))
    _crew("p1", [], role=store.ROLE_PLANNER)
    as_user(_who("p1", feats=("shop", "shop.plan")))
    page, _ = _page()
    page.on_enter(None)
    assert all(_shown(w) for w in ps.plan_widgets(page))
    ps.segment_tabs(page).buttons[service.SEG_RELEASED].click()
    ps.select_sheet_row(page, 0)
    ps.page_button(page, "open").click()
    window = ps.viewer_window(ps.viewers(page)[sid])
    canvas = ps.canvas_of(window)
    assert ps.active_layer(canvas) == "" and ps.tool_now(canvas) == shop_canvas.TOOL_HAND
    assert not ps.tool_button(window, shop_canvas.TOOL_TICK).isEnabled()


# ================================================================ 两扇小窗

def test_the_crew_dialog_only_lets_an_admin_name_planners_and_saves_through_set_member(as_user, monkeypatch) -> None:
    _crew("temper", ["钢化"])
    _crew("p1", [], role=store.ROLE_PLANNER)
    _seed(_task(f"{ORDER}.1"))

    as_user(_who("p1"))
    page, _ = _page()
    page.on_enter(None)
    assert _shown(ps.page_button(page, "crew"))
    ps.page_button(page, "crew").click()
    dlg = ps.last_dialog(page)
    table = ps.crew_table(dlg)
    users = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert users == ["boss", "p1", "temper"] or users == ["p1", "temper"]
    row = users.index("temper")
    planner_cell = table.item(row, 2)
    assert not (planner_cell.flags() & Qt.ItemFlag.ItemIsEnabled), "不是管理员：「排单」那一格灰着"

    calls: list = []
    real = access.set_member

    def spy(conn, v, username, **kw):
        calls.append((username, kw))
        return real(conn, v, username, **kw)

    monkeypatch.setattr(access, "set_member", spy)
    table.selectRow(row)
    steps = ps.crew_steps(dlg)
    labels = [steps.item(i).text() for i in range(steps.count())]
    assert "钢化" in labels and "切割" in labels
    steps.item(labels.index("切割")).setCheckState(Qt.CheckState.Checked)
    ps.crew_save(dlg).click()
    assert calls and calls[0][0] == "temper"
    assert calls[0][1]["role"] is None, "没动「排单」那一格：不带 role，set_member 不会因为不是管理员拒他"
    assert calls[0][1]["steps"] == ["切割", "钢化"]
    assert "temper" in ps.crew_said(dlg)
    calls.clear()
    ps.crew_save(dlg).click()
    assert calls == [] and ps.crew_said(dlg) == text.CREW_SAME, "存成了的记成新的底，再点不重写"

    as_user(ADMIN)
    page.on_identity_changed()
    ps.page_button(page, "crew").click()
    dlg = ps.last_dialog(page)
    table = ps.crew_table(dlg)
    users = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert table.item(users.index("temper"), 2).flags() & Qt.ItemFlag.ItemIsEnabled, "管理员能定谁是排单的人"


def test_the_pin_dialog_saves_through_pins_and_asks_for_a_rematch(as_user, monkeypatch) -> None:
    from bll.shop import pins

    task = _task(f"{ORDER}.1")
    sid = _seed(task)
    monkeypatch.setattr(pins, "choices", lambda conn, v, order_no, **_k: {
        "ok": True, "said": "", "notes": [],
        "pages": [{"key": "dabcp1", "file_id": 1, "file": "加工图.dwg", "page": 1, "title": "BLJG-201", "unused": False},
                  {"key": "dxyzp2", "file_id": 1, "file": "加工图.dwg", "page": 2, "title": "BLJG-202", "unused": True}],
        "pins": store.load_pins(conn, order_no)})
    calls: list = []
    for name in ("set_row", "set_sheet", "set_none", "set_all"):
        real = getattr(pins, name)

        def spy(*args, _real=real, _name=name, **kw):
            calls.append((_name, args[2:]))
            return _real(*args, **kw)

        monkeypatch.setattr(pins, name, spy)

    as_user(ADMIN)
    page, board = _page()
    page.on_enter(None)
    ps.segment_tabs(page).buttons[service.SEG_RELEASED].click()
    ps.select_sheet_row(page, 0)
    assert ps.selected_sheet(page) == sid and ps.page_button(page, "pins").isEnabled()
    ps.page_button(page, "pins").click()
    dlg = ps.last_dialog(page)
    targets, pages_list = ps.pin_targets(dlg), ps.pin_pages(dlg)
    assert targets.item(0).text() == text.WHOLE_SHEET and targets.count() == 1 + len(task.rows)
    assert pages_list.count() == 2 and text.DRAWING_UNUSED in pages_list.item(1).text()
    targets.setCurrentRow(1)                                       # 第 1 行
    pages_list.item(1).setCheckState(Qt.CheckState.Checked)
    none_box, all_box = ps.pin_boxes(dlg)
    all_box.setChecked(True)
    ps.pin_save(dlg).click()
    assert ("set_row", (ORDER, f"{ORDER}.1", task.rows[0].row_key, ["dxyzp2"])) in calls
    assert ("set_all", (ORDER, True)) in calls
    assert not any(c[0] in ("set_sheet", "set_none") for c in calls), "没改的那几项不碰"
    assert board.calls[-1] == ("rematch", ORDER)
    assert ps.page_hint(page) == text.PINS_KEPT.format(order_no=ORDER)
    assert none_box is not None


def test_checking_selected_pending_drawings_merges_into_checked_and_rematches(as_user) -> None:
    task = _task(f"{ORDER}.1")
    _seed(task, pending=True)
    as_user(ADMIN)
    page, board = _page()
    page.on_enter(None)
    ps.segment_tabs(page).buttons[service.SEG_RELEASED].click()
    ps.select_sheet_row(page, 0)
    ps.select_drawing_rows(page, [0])
    ps.page_button(page, "check").click()
    conn = db.connect()
    try:
        assert store.load_pins(conn, ORDER)["checked"] == {f"{ORDER}.1": ["dabcp1"]}
    finally:
        conn.close()
    assert board.calls[-1] == ("rematch", ORDER)
    assert ps.page_hint(page) == text.PINS_KEPT.format(order_no=ORDER)
