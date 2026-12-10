# -*- coding: utf-8 -*-
"""知识库「公司知识」页签收拖放与 Ctrl+V（2026-10-13）：问一句「确认导入」，点了在后台读全文、AI 写要点、存两页。

锁：只有「公司知识」页签收文件（别的页签不亮、不收）；确认窗只有问题与文件名、点取消什么都不导；
确认了之后两页出现在列表上、状态行说结果；落在输入框上的文件交给页面（不插成一段路径字），拖一段字照旧进输入框；
资源页复制 / 拖过来的库里的文件按编号取回；后台那一条线程关窗时请它停、等到停，壳层退出时说一句。
模型一律打桩（conftest 钉成 mock），库是临时 SQLite。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

SOURCE = "钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm。\n中空玻璃间隔条用 12A 铝条，充氩气。\n"


class _Result:
    def __init__(self, content: str, *, stopped: bool = False) -> None:
        self.content, self.stopped, self.truncated = content, stopped, False


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    p._pages._import_threads = False   # noqa: SLF001 - 当场导，不起线程
    p.apply_params({"focus": "pages"})
    yield p
    p.stop_workers()
    p.deleteLater()


@pytest.fixture
def model(monkeypatch):
    """让 `doc_digest` 以为模型配齐了，回一份要点。"""
    reply = {"summary": "钢化与中空的加工要求。",
             "points": ["钢化炉最大加工尺寸 3600×22000mm，最小 300×400mm", "中空玻璃间隔条用 12A 铝条，充氩气"]}
    calls: list[str] = []

    def chat(messages, **_kw):
        calls.append(messages[0]["content"])
        return _Result(json.dumps(reply, ensure_ascii=False))

    monkeypatch.setattr("bll.knowledge.doc_digest.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr("bll.ai.llm_client.chat", chat)
    return calls


def _file(tmp_path, name="钢化工艺.txt"):
    p = tmp_path / name
    p.write_text(SOURCE, encoding="utf-8")
    return p


def _mime(paths) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def _db_rows(page):
    return [p for p in page._pages.rows if p.source == "db"]       # noqa: SLF001


def test_dropping_on_company_knowledge_imports_two_pages(page, tmp_path, model) -> None:
    said = page.take_files([], [str(_file(tmp_path))])
    rows = _db_rows(page)
    assert sorted(p.kind for p in rows) == ["doc", "reference"], said
    assert {p.title for p in rows} == {"钢化工艺", "钢化工艺（要点）"}
    assert len(model) == 1
    assert page._pages.hint.text() == said and "钢化工艺.txt" in said     # noqa: SLF001
    summary = next(p for p in rows if p.kind == "doc")
    assert (summary.feature, summary.layout, summary.stage, summary.priority) == ("any", "any", "global", 2)
    # 选中的是 AI 写的那一页要点，编辑区里摆着它
    assert page._pages.body.toPlainText() == summary.body       # noqa: SLF001


def test_other_tabs_take_no_files(page, tmp_path, model) -> None:
    page.apply_params({"focus": "skills"})
    assert page.take_files([], [str(_file(tmp_path))]) == ""
    assert page.paste_files([], [str(_file(tmp_path, "b.txt"))]) == ""
    page.apply_params({"focus": "pages"})
    assert _db_rows(page) == [] and not model


def test_the_drag_is_only_accepted_on_company_knowledge(page, tmp_path) -> None:
    mime = _mime([_file(tmp_path)])

    def enter() -> bool:
        ev = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
        page.dragEnterEvent(ev)
        return ev.isAccepted()

    assert enter() is True and page.property("dragOver") == "true"
    page.page_drop_done()
    page.apply_params({"focus": "normalize"})
    assert enter() is False


def test_the_confirm_window_asks_with_the_file_names_and_cancel_imports_nothing(page, tmp_path, model) -> None:
    page._confirm_dialogs = True          # noqa: SLF001 - 建窗不弹（_exec_dialogs=False 按取消算）
    assert page.take_files([], [str(_file(tmp_path)), str(_file(tmp_path, "价格.txt"))]) == ""
    dlg = page._last_confirm              # noqa: SLF001
    assert dlg.windowTitle() == "导入公司知识"
    body = dlg._body.text()                # noqa: SLF001
    assert body.startswith("把这 2 份文件导入公司知识？") and "钢化工艺.txt" in body and "价格.txt" in body
    assert _db_rows(page) == [] and not model


def test_a_real_drop_waits_one_turn_before_asking(page, tmp_path, model) -> None:
    mime = _mime([_file(tmp_path)])
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    page.dropEvent(drop)
    assert _db_rows(page) == []          # 落下那一下不弹窗、不导
    QApplication.processEvents()
    assert sorted(p.kind for p in _db_rows(page)) == ["doc", "reference"]


def test_files_dropped_on_the_editor_go_to_the_page_not_into_the_text(page, tmp_path, model) -> None:
    body = page._pages.body                # noqa: SLF001
    body.setPlainText("")
    mime = _mime([_file(tmp_path)])
    target = body.viewport()
    enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(target, drop)
    assert body.toPlainText() == ""          # 落下那一下：路径没被插成一段字
    QApplication.processEvents()
    assert sorted(p.kind for p in _db_rows(page)) == ["doc", "reference"]
    # 导完编辑区摆的是 AI 写的那一页要点（选中了它），不是文件路径
    assert "file:" not in body.toPlainText() and str(tmp_path) not in body.toPlainText()
    assert body.toPlainText().startswith("《钢化工艺》要点：")    # 2026-10-15 起开头不写「AI 按…整理的」


def test_dragging_plain_text_into_the_editor_still_works(page) -> None:
    title = page._pages.title             # noqa: SLF001
    title.setText("")
    mime = QMimeData()
    mime.setText("一段字")
    enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(title, enter)
    assert enter.isAccepted()             # 输入框自己收（页面没插手）
    assert page.property("dragOver") != "true"


def test_library_files_from_the_resource_page_are_fetched_by_id(page, tmp_path, model, monkeypatch) -> None:
    cached = _file(tmp_path, "9c1e.bin")
    monkeypatch.setattr("bll.store.blobs.materialize", lambda _c, row, **_k: (str(cached), ""))
    said = page.paste_files([{"id": 12, "name": "报价说明.txt"}], [])
    rows = _db_rows(page)
    assert {p.title for p in rows} == {"报价说明", "报价说明（要点）"}, said
    # 2026-11-08 起两页挂的是另登记的知识库原件（`files.doc_kind = 'kb_original'`），不挂业务那一行（编号 12）
    (fid,) = {p.file_id for p in rows}
    assert fid is not None and fid != 12
    from bll.store import db

    conn = db.connect()
    try:
        row = conn.execute("SELECT doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
    finally:
        conn.close()
    assert row is not None and row["doc_kind"] == "kb_original"


def test_the_background_import_stops_when_the_window_closes(page, tmp_path, monkeypatch) -> None:
    """真起线程：模型那头一直在等，关窗时请它停、等到停，什么都不存。"""
    import threading

    gate = threading.Event()

    def slow_chat(messages, should_stop=None, **_kw):
        while not (should_stop and should_stop()):
            gate.wait(0.02)
        return _Result("", stopped=True)

    monkeypatch.setattr("bll.knowledge.doc_digest.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr("bll.ai.llm_client.chat", slow_chat)
    page._pages._import_threads = True     # noqa: SLF001
    said = page.take_files([], [str(_file(tmp_path))])
    assert said == "正在整理 1 份文件……"
    worker = next(w for w in page._pages._conflict_workers if w.isRunning())   # noqa: SLF001
    for _ in range(200):
        if page.importing_files():
            break
        QApplication.processEvents()
    assert page.importing_files() and page.workers_running()
    page.stop_workers()
    assert not worker.isRunning() and not page.importing_files()
    from bll.knowledge import store
    from bll.store import db

    conn = db.connect()
    try:
        got, _why = store.list_pages(conn, owner=None)
    finally:
        conn.close()
    assert got == []


def test_the_shell_says_one_line_on_quit_while_importing() -> None:
    from activity.main_window import MainWindow

    class _Dict:
        @staticmethod
        def importing_files() -> bool:
            return True

    class _Shell:
        _pages = {"dict": _Dict()}

    notes = MainWindow._work_quit_notes(_Shell())
    assert any(n.startswith("知识库还在整理拖进来的文件") for n in notes)
