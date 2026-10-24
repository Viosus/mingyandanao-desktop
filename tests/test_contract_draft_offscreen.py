"""合同草稿接进资源页「AI收件箱」页签（离屏，2026-10-21，`activity/contract_drafts` + `InboxPanel.show_draft`）。

锁的是意图：
- 页签上那一行只在有草稿（或正在转、没转成）时露出来，字是数据与结果；
- 收件箱判这一单齐了 → 排进去转；同一个状态只排一次；`AUTO` 关着时收件箱那条路不排、人点「重新转」照排；
- 「存进本单」才登记进这一单（`converted`）、草稿随之拿掉；没点之前库里一行不多；
- 关窗时调度停下、不再排。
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
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from activity import contract_drafts  # noqa: E402
from bll.formats import contract_draft as cd  # noqa: E402
from tests.test_contract_draft import _order, _Plan  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _labels(panel, name: str) -> list:
    return [w.text() for w in panel.findChildren(QLabel, name) if not w.isHidden()]


def _buttons(panel, name: str) -> list:
    return [w for w in panel.findChildren(QPushButton, name) if not w.isHidden()]


def test_the_panel_shows_the_draft_row_only_when_there_is_one() -> None:
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    try:
        panel.show_draft(None)
        assert panel._draft_box.isHidden()                         # noqa: SLF001
        panel.show_draft({"status": "running", "files": [], "why": "", "made_at": ""})
        _app.processEvents()
        assert not panel._draft_box.isHidden()                     # noqa: SLF001
        assert _labels(panel, "inboxDraftState") == ["正在转"]
        assert not _buttons(panel, "inboxDraftRedo")
        panel.show_draft({"status": "ready", "made_at": "2026-10-21 14:30:05",
                          "files": [{"name": "合同草稿_JX-A.xlsx", "path": "D:/x/合同草稿_JX-A.xlsx", "asks": []}]})
        _app.processEvents()
        assert _labels(panel, "inboxDraftState") == ["10-21 14:30 转好"]
        assert _labels(panel, "inboxDraftName") == ["合同草稿_JX-A.xlsx"]
        opened, saved, redo = [], [], []
        panel.draft_open_requested.connect(opened.append)
        panel.draft_save_requested.connect(saved.append)
        panel.draft_redo_requested.connect(lambda: redo.append(1))
        _buttons(panel, "inboxDraftOpen")[0].click()
        _buttons(panel, "inboxDraftSave")[0].click()
        _buttons(panel, "inboxDraftRedo")[0].click()
        assert opened == saved == ["D:/x/合同草稿_JX-A.xlsx"] and redo == [1]
        panel.show_draft({"status": "failed", "why": "取不回原件。", "files": [], "made_at": ""})
        _app.processEvents()
        assert _labels(panel, "inboxDraftState") == ["没转成：取不回原件。"]
        assert not _buttons(panel, "inboxDraftSave")
    finally:
        panel.deleteLater()
        _app.processEvents()


@pytest.fixture
def page(monkeypatch, tmp_path):
    """资源页 + 一单资料齐了的单（JX-A）；草稿那一路假模型、当场转完。"""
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
    src = tmp_path / "下单资料.xlsx"
    src.write_bytes(b"x")
    calls = {"plan": 0}
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda c, ids, what="": (file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""))

    def plan(paths, *, layout_key, should_stop=None, **_k):
        calls["plan"] += 1
        return [_Plan(asks=[("customer_tel", "需方电话", "")])]

    def render(p, *, conn=None, out_path=None, filled=None):
        calls["render"] = calls.get("render", 0) + 1
        Path(out_path).write_bytes(b"xlsx")
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
    monkeypatch.setattr(any_export, "render_plan", render)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid, p.calls, p.db_path = oid, calls, db_path
    level = {"value": "ok"}
    monkeypatch.setattr(p._inbox, "chip", lambda o: ("齐了", level["value"], "") if int(o) == oid else ("", "", ""))  # noqa: SLF001
    p.level = level
    yield p
    p.contract_drafts.shutdown()
    p.inbox_board.shutdown()
    p.deleteLater()
    _app.processEvents()


def _file_rows(page) -> list:
    from bll.store import db

    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT id, order_id, doc_kind, src_path FROM files ORDER BY id")]
    finally:
        conn.close()


def test_entering_a_ready_folder_drafts_it_once_and_shows_it(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    assert page.calls["plan"] == 1
    assert _labels(page._inbox_panel, "inboxDraftName") == ["合同草稿_JX-A.xlsx"]   # noqa: SLF001
    assert [r["doc_kind"] for r in _file_rows(page)] == ["material_list"]          # 还没存：库里一行不多
    # 同一个状态只排一次：收件箱再说一遍这一单变了，不再转
    page._on_inbox_changed(page.oid)                                               # noqa: SLF001
    assert page.calls["plan"] == 1


def test_save_into_the_order_registers_it_and_drops_the_draft(page, monkeypatch) -> None:
    from bll.store import blobs

    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    path = page.contract_drafts.state(page.oid)["files"][0]["path"]
    said = page._draft_save(path)                                                   # noqa: SLF001
    rows = _file_rows(page)
    saved = [r for r in rows if r["doc_kind"] == "converted"]
    assert len(saved) == 1 and saved[0]["order_id"] == page.oid, (said, rows)
    assert "加工承揽合同" in Path(saved[0]["src_path"]).name
    assert "JX-A" in said and "名下" in said and "合同号" not in said, said
    assert not Path(path).exists() and page.contract_drafts.state(page.oid) is None
    assert page._inbox_panel._draft_box.isHidden()                                 # noqa: SLF001


def test_save_carries_the_bubbles_pdf_along(page, monkeypatch) -> None:
    """草稿旁边有编号对照图：存进本单时一起带过去、一起登记（converted），草稿那一份一起拿掉。"""
    from bll.dwg.bubbles import companion_path
    from bll.formats import any_export
    from bll.store import blobs

    def render(p, *, conn=None, out_path=None, filled=None):
        Path(out_path).write_bytes(b"xlsx")
        companion_path(out_path).write_bytes(b"%PDF-1.4")
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "render_plan", render)
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    f = page.contract_drafts.state(page.oid)["files"][0]
    said = page._draft_save(f["path"])                                              # noqa: SLF001
    saved = [r for r in _file_rows(page) if r["doc_kind"] == "converted"]
    names = sorted(Path(r["src_path"]).name for r in saved)
    assert len(saved) == 2 and any(n.endswith("_编号对照.pdf") for n in names), (said, names)
    assert "编号对照图" in said
    assert not Path(f["bubbles"]).exists()


def test_a_draft_edited_in_excel_is_saved_as_edited(page, monkeypatch) -> None:
    """人在 Excel 页改过草稿再存进本单：照人改的那份原样存，不按模型那一份重新渲染（会盖掉人改的）。"""
    import os
    import time

    from bll.store import blobs

    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    path = page.contract_drafts.state(page.oid)["files"][0]["path"]
    Path(path).write_bytes(b"edited by hand")
    later = time.time() + 30
    os.utime(path, (later, later))
    renders = page.calls.get("render", 0)
    page._draft_save(path)                                                         # noqa: SLF001
    saved = [r for r in _file_rows(page) if r["doc_kind"] == "converted"]
    assert len(saved) == 1 and Path(saved[0]["src_path"]).read_bytes() == b"edited by hand"
    assert page.calls.get("render", 0) == renders


def test_not_ready_orders_are_not_drafted_and_auto_off_skips_the_inbox_path(page, monkeypatch) -> None:
    page.level["value"] = "alarm"
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    assert page.calls["plan"] == 0 and page.contract_drafts.state(page.oid) is None
    page.level["value"] = "ok"
    monkeypatch.setattr(cd, "AUTO", False)
    page._on_inbox_changed(page.oid)                                               # noqa: SLF001
    assert page.calls["plan"] == 0
    # 人点「重新转」照排
    page._draft_redo()                                                             # noqa: SLF001
    assert page.calls["plan"] == 1
    assert _labels(page._inbox_panel, "inboxDraftName") == ["合同草稿_JX-A.xlsx"]   # noqa: SLF001


def test_after_shutdown_nothing_more_is_queued(page) -> None:
    page.contract_drafts.shutdown()
    page._on_inbox_changed(page.oid)                                               # noqa: SLF001
    page.contract_drafts.redo(page.oid)
    assert page.calls["plan"] == 0
