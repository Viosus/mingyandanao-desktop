"""合同预览直接用整理功能填（离屏，2026-11-21，`activity/contract_drafts` + `OrdersActivity._preview_*` + `contract_draft`）。

用户：「让 ai 审单的合同预览功能做到直接填写，也就是说直接调用整理功能自动出合同、订单等东西，默认只出合同，客户切换预览
格式的时候就填订单」；拍板「打开文件夹就填，但是设置里面可以调，调成手动点一下才填」「往里面加新文件，就自动停止正在运行的
填表进程，重新根据新文件开始」「（审单详情里的合同草稿那一行）并进预览、删掉那一行」。锁的是意图：
- 审单详情页签上不再有合同草稿那一行；
- 打开文件夹就让整理功能填合同（`plan_docs_with_layout`，同整理页那一条），预览摆的就是填出来的那一份；同一批原件不再填；
- 换成订单才填订单；设置成手动时进门不填，点「填写」才填；
- 填着的那一单加了新文件：停下在填的那一件，照新的原件重填，两条线程不重叠；
- 「存进本单」登记成这一单的一份文件（`converted`），编号对照图一起带过去；
- 收件箱那条后台路：`AUTO` 关着、设置成手动时都不排；关窗之后不再排。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

from activity import contract_drafts  # noqa: E402
from bll.formats import contract_draft as cd  # noqa: E402
from tests.test_contract_draft import _order, _Plan  # noqa: E402

_app = QApplication.instance() or QApplication([])

DATA = {"customer": "填出来的需方", "project_name": "歇甲庄",
        "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "height_mm": 2000, "width_mm": 1000, "qty": 1,
                   "area_m2": 2.0, "unit_price": 120, "amount": 240.0}],
        "total_qty": 1, "total_area": 2.0, "total_amount": 240.0}
VALUES = {"customer": "填出来的需方"}


def test_the_inbox_panel_has_no_draft_row() -> None:
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    try:
        assert not hasattr(panel, "show_draft")
        assert panel.findChild(QWidget, "inboxDraftBox") is None
    finally:
        panel.deleteLater()
        _app.processEvents()


@pytest.fixture
def page(monkeypatch, tmp_path):
    """资源页 + 一单（JX-A，文件夹里一份下单资料）；整理功能那一路假模型、当场填完。"""
    from activity import inbox_board
    from bll.ai import availability, file_tools
    from bll.formats import any_export
    from bll.store import db as db_mod
    from tests.inbox_builders import add_file

    db_path = str(tmp_path / "drafts_page.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = _order(conn, "JX-A", project="歇甲庄")
    add_file(conn, oid, "A下单资料.xlsx", doc_kind="material_list")
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    monkeypatch.setattr(contract_drafts, "SYNC", True)
    monkeypatch.setattr(cd, "AUTO", True)
    mode = {"auto": True}
    monkeypatch.setattr(cd, "auto_fill", lambda: mode["auto"])
    src = tmp_path / "下单资料.xlsx"
    src.write_bytes(b"x")
    calls = {"plan": 0, "layouts": [], "bubbles": False}
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda c, ids, what="": (file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""))

    def plan(paths, *, layout_key, should_stop=None, **_k):
        calls["plan"] += 1
        calls["layouts"].append(layout_key)
        return [_Plan(asks=[("customer_tel", "需方电话", "")])]

    def render(p, *, conn=None, out_path=None, filled=None):
        from bll.dwg.bubbles import companion_path

        Path(out_path).write_bytes(b"xlsx")
        if calls["bubbles"]:
            companion_path(out_path).write_bytes(b"%PDF-1.4")
        p.final_data, p.final_values = dict(DATA), dict(VALUES)
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
    monkeypatch.setattr(any_export, "render_plan", render)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid, p.calls, p.db_path, p.mode = oid, calls, db_path, mode
    yield p
    p.contract_drafts.shutdown()
    p.inbox_board.shutdown()
    p.deleteLater()
    _app.processEvents()


def _open(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    page._preview_build(force=True)        # noqa: SLF001 - conftest 关着 doc_preview.AUTO，这里点名拼一次
    _app.processEvents()


def _rows(page) -> list:
    t = page._preview_view._table          # noqa: SLF001
    return [" | ".join(t.item(r, c).text() if t.item(r, c) else "" for c in range(t.columnCount()))
            for r in range(t.rowCount())]


def _fill_button(page) -> QPushButton:
    return page._preview_view.findChild(QPushButton, "docPreviewFill")   # noqa: SLF001


def _file_rows(page) -> list:
    from bll.store import db

    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT id, order_id, doc_kind, src_path FROM files ORDER BY id")]
    finally:
        conn.close()


def test_opening_a_folder_fills_the_contract_and_the_preview_shows_it(page) -> None:
    _open(page)
    assert page.calls["plan"] == 1 and page.calls["layouts"] == ["contract"]
    pv = page._preview_view.preview()                                       # noqa: SLF001
    assert pv is not None and pv.ok and pv.filled and pv.layout == "contract"
    assert any("填出来的需方" in r for r in _rows(page)), _rows(page)
    texts = [c.text for s in pv.sheets for c in s.cells.values()]
    assert any("A-1" in t for t in texts)                                   # 逐片在「明细」那一张上
    assert _fill_button(page).text() == "重新填写" and not _fill_button(page).isHidden()
    assert [r["doc_kind"] for r in _file_rows(page)] == ["material_list"]   # 还没存：库里一行不多
    # 同一批原件不再填：重进、重拼都不花第二次
    page._preview_build(force=True)                                         # noqa: SLF001
    page.enter_folder(page.oid)
    page._preview_build(force=True)                                         # noqa: SLF001
    assert page.calls["plan"] == 1


def test_switching_the_preview_to_an_order_fills_the_order(page) -> None:
    _open(page)
    page._on_preview_layout("order")                                        # noqa: SLF001
    _app.processEvents()
    assert page.calls["layouts"] == ["contract", "order"]
    pv = page._preview_view.preview()                                       # noqa: SLF001
    assert pv.layout == "order" and pv.filled
    assert cd.read_meta(page.oid, "order")["files"][0]["name"].startswith("订单草稿_")
    page._on_preview_layout("contract")                                     # noqa: SLF001 - 换回来：合同那一份还在，不再填
    assert page.calls["plan"] == 2 and page._preview_view.preview().filled  # noqa: SLF001


def test_manual_mode_waits_for_the_fill_button(page) -> None:
    page.mode["auto"] = False
    _open(page)
    assert page.calls["plan"] == 0
    pv = page._preview_view.preview()                                       # noqa: SLF001
    assert pv is not None and pv.ok and not pv.filled                      # 没填之前照库里的数拼
    button = _fill_button(page)
    assert button.text() == "填写" and not button.isHidden() and button.isEnabled()
    button.click()
    _app.processEvents()
    assert page.calls["plan"] == 1 and page._preview_view.preview().filled  # noqa: SLF001
    assert button.text() == "重新填写"
    button.click()                                                          # 「重新填写」：不看指纹照填
    _app.processEvents()
    assert page.calls["plan"] == 2


def test_a_failed_click_says_why_and_an_automatic_failure_does_not(page, monkeypatch) -> None:
    from bll.ai import availability

    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (False, "连不上模型服务。"))
    _open(page)
    note = page._preview_view._note.text()                                  # noqa: SLF001
    assert "连不上" not in note                                              # 自动那一路没成：不说（同 2026-10-15）
    _fill_button(page).click()
    _app.processEvents()
    assert page._preview_view._note.text() == "没填出来：连不上模型服务。"   # noqa: SLF001


def test_save_into_the_order_registers_the_filled_preview_and_its_bubbles(page, monkeypatch) -> None:
    from bll.store import blobs

    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    page.calls["bubbles"] = True
    _open(page)
    said = page._preview_save()                                             # noqa: SLF001
    saved = [r for r in _file_rows(page) if r["doc_kind"] == "converted"]
    names = sorted(Path(r["src_path"]).name for r in saved)
    assert len(saved) == 2 and any(n.endswith("_编号对照.pdf") for n in names), (said, names)
    assert all(r["order_id"] == page.oid for r in saved)
    assert "编号对照图" in said and "还没上云" in said and "并上云" not in said, said


def test_the_background_inbox_path_respects_auto_and_the_setting(page, monkeypatch) -> None:
    board = page.contract_drafts
    monkeypatch.setattr(cd, "AUTO", False)
    assert not board.consider(page.oid, "ok", tag=("a",))
    monkeypatch.setattr(cd, "AUTO", True)
    page.mode["auto"] = False
    assert not board.consider(page.oid, "ok", tag=("b",))
    page.mode["auto"] = True
    assert not board.consider(page.oid, "alarm", tag=("c",))               # 没齐不排
    assert board.consider(page.oid, "ok", tag=("d",)) and page.calls["layouts"] == ["contract"]
    assert not board.consider(page.oid, "ok", tag=("d",))                  # 同一个状态只排一次


def test_after_shutdown_nothing_more_is_queued(page) -> None:
    page.contract_drafts.shutdown()
    page._on_inbox_changed(page.oid)                                        # noqa: SLF001
    assert not page.contract_drafts.want(page.oid, "contract", force=True)
    assert page.calls["plan"] == 0


# ---------------------------------------------------------------- 加了新文件：停下来照新的重填（真线程）

def _wait(pred, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        _app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def test_new_files_stop_the_running_fill_and_start_over(monkeypatch) -> None:
    monkeypatch.setattr(contract_drafts, "SYNC", False)
    monkeypatch.setattr(cd, "AUTO", True)
    monkeypatch.setattr(cd, "auto_fill", lambda: True)
    from bll.store import db as db_mod

    class _Conn:
        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(db_mod, "connect", lambda *a, **k: _Conn())
    entered = threading.Event()
    state = {"calls": 0, "live": 0, "most": 0, "stopped_first": False}
    lock = threading.Lock()

    def make(conn, oid, *, layout=None, should_stop=None, force=False, opened=False, **_k):
        with lock:
            state["calls"] += 1
            state["live"] += 1
            state["most"] = max(state["most"], state["live"])
            n = state["calls"]
        try:
            if n == 1:
                entered.set()
                end = time.monotonic() + 10
                while time.monotonic() < end and not should_stop():
                    time.sleep(0.01)
                state["stopped_first"] = bool(should_stop())
                return cd.Made(order_id=int(oid))                         # 停下来了：这一件不算
            return cd.Made(order_id=int(oid), status="ready", meta={"files": [], "made_at": "x"})
        finally:
            with lock:
                state["live"] -= 1

    monkeypatch.setattr(cd, "make", make)
    board = contract_drafts.DraftBoard()
    try:
        assert board.want(7, "contract")
        assert entered.wait(5)
        assert board.state(7)["status"] == "running"
        assert board.files_changed(7)
        assert _wait(lambda: state["calls"] == 2 and board.state(7, layout="contract")["status"] == "ready")
        assert state["stopped_first"] and state["most"] == 1                # 停透了才起第二条：不重叠
        assert not board.files_changed(7)                                   # 没在填这一单：什么都不做
    finally:
        board.shutdown()
        board.deleteLater()
        _app.processEvents()


def test_folders_left_before_their_turn_are_not_filled(monkeypatch) -> None:
    """一路点过几个文件夹：还没轮到的那几件自动填扔掉，只留眼前这一件；人点过「填写」的照留。"""
    monkeypatch.setattr(contract_drafts, "SYNC", False)
    monkeypatch.setattr(cd, "AUTO", True)
    monkeypatch.setattr(cd, "auto_fill", lambda: True)
    from bll.store import db as db_mod

    class _Conn:
        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(db_mod, "connect", lambda *a, **k: _Conn())
    entered = threading.Event()
    done: list = []

    def make(conn, oid, *, layout=None, should_stop=None, **_k):
        if oid == 1 and not entered.is_set():
            entered.set()
            end = time.monotonic() + 10
            while time.monotonic() < end and not should_stop():
                time.sleep(0.01)
        done.append((oid, layout))
        return cd.Made(order_id=int(oid))

    monkeypatch.setattr(cd, "make", make)
    board = contract_drafts.DraftBoard()
    try:
        assert board.want(1, "contract") and entered.wait(5)
        board.want(2, "contract")
        board.want(3, "contract", force=True)                                # 人点过「填写」的
        board.want(4, "contract")
        board.want(4, "order")                                              # 同一单换了版式
        assert [j.key for j in board._queue] == [(4, "order"), (3, "contract")]   # noqa: SLF001
        board.files_changed(1)                                              # 让第一件停下，看后面怎么排
        assert _wait(lambda: len(done) >= 4)
        assert done == [(1, "contract"), (1, "contract"), (4, "order"), (3, "contract")], done
    finally:
        board.shutdown()
        board.deleteLater()
        _app.processEvents()
