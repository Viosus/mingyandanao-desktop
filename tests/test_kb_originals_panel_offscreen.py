# -*- coding: utf-8 -*-
"""知识库「原件」页签的界面（2026-12-11，`activity/knowledge_originals_panel.py` + dict_activity 的接线）。

锁：
- 页头多一段「原件」、点它 / `focus_dict originals` 切到那个页签；
- 列表：名称 / 大小 / 状态 / 登记时间 / 挂在，新的在前；状态与「挂在」的悬停是数据（云端键 / 还没上云）；
- 双击、「打开」= 打开（取件打桩，交系统程序的是只读副本）；「另存为…」= `save_as`（打桩）；「补传上云」= `upload_missing`（打桩）；
- 「删除选中」：先问「删除选中的 N 份原件？」，挂着的再问「连着挂着的「标题」…一起删？」（点「一起删」= 页一起删，
  点「只删原件」= 只摘挂绳）；没有「维护知识库」那颗键灰着（`originals.delete` 的闸在 bll，那边测试另锁）。
零联网：库是临时 SQLite、取件与系统程序打桩、`upload_tasks.SYNC`（conftest）当场跑完。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    monkeypatch.setattr("bll.knowledge.originals.open_root", lambda: tmp_path / "open")
    p = DictActivity()
    p._exec_dialogs = False             # noqa: SLF001
    p._confirm_dialogs = False          # noqa: SLF001
    p._pages._import_threads = False    # noqa: SLF001
    p.resize(1200, 800)
    p.show()
    _app.processEvents()
    yield p
    p.stop_workers()
    for panel in (p._rules, p._pages, p._industry):   # noqa: SLF001
        if panel.editor_window is not None:
            panel.editor_window.close()
    p.hide()
    p.deleteLater()
    _app.processEvents()


def _panel(page):
    return page._originals                                  # noqa: SLF001


def _with_original(page, tmp_path, *, name: str = "钢化工艺.docx", data: bytes = b"kb original",
                   with_page: bool = True) -> int:
    """登记一份原件（send=False，还没上云）；`with_page` 顺带挂一页公司共享的参考资料。"""
    from bll.knowledge import originals, store as kstore
    from bll.knowledge.model import Page
    from bll.store import db

    src = tmp_path / name
    src.write_bytes(data)
    conn = db.connect()
    try:
        fid, said = originals.register(conn, src, name=name, send=False)
        assert fid, said
        if with_page:
            p = Page(slug="", title=f"页：{name}", body="正文。", kind="reference")
            ok, said = kstore.add_page(conn, p, updated_by="测试")
            assert ok, said
            n, said = originals.attach(conn, [p], fid, sha256=originals.content_sha(src), name=name, gate=False)
            assert n == 1, said
            conn.commit()
        return int(fid)
    finally:
        conn.close()


def _focus(page, monkeypatch=None, can_edit: bool = True) -> str:
    """切到「原件」页签；`can_edit` 钉「维护知识库」（孤儿列不列、删除键亮不亮都看它）。"""
    import activity.knowledge_originals_panel as pane_mod

    if monkeypatch is not None:
        monkeypatch.setattr(pane_mod.OriginalsPanel, "_can_edit", lambda self: can_edit)
    said = page.apply_params({"focus": "originals"})
    _app.processEvents()
    return said


def _select(panel, rows) -> None:
    from PySide6.QtCore import QItemSelectionModel

    model = panel.table.selectionModel()
    panel.table.clearSelection()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for i in rows:
        model.select(panel.table.model().index(i, 0), flags)
    _app.processEvents()


# ---------------------------------------------------------------- 页头与页签

def test_the_header_has_the_originals_segment_and_it_switches(page) -> None:
    from activity.nav_map import KNOWLEDGE_SEGMENTS

    assert page._header.tabs.labels() == [zh for _k, zh in KNOWLEDGE_SEGMENTS] + ["原件"]   # noqa: SLF001
    said = page.apply_params({"focus": "originals"})
    assert page._tabs.currentIndex() == page._TAB_INDEX["originals"]                        # noqa: SLF001
    assert page._header.current() == "originals"                                            # noqa: SLF001
    assert said.startswith("已打开知识库的「原件」"), said
    # 页头上点那一段 = 同一个页签
    page._header.tabs.buttons["normalize"].click()                                          # noqa: SLF001
    _app.processEvents()
    page._header.tabs.buttons["originals"].click()                                          # noqa: SLF001
    _app.processEvents()
    assert page._tabs.currentIndex() == page._TAB_INDEX["originals"]                        # noqa: SLF001


def test_the_list_shows_name_size_state_time_and_pages(page, tmp_path, monkeypatch) -> None:
    first = _with_original(page, tmp_path, name="GB-T 11944.pdf")
    _with_original(page, tmp_path, name="没人挂的.pdf", with_page=False, data=b"orphan bytes")
    _focus(page, monkeypatch, can_edit=True)                 # 有维护权限：孤儿也列
    panel = _panel(page)
    heads = [panel.table.horizontalHeaderItem(c).text() for c in range(panel.table.columnCount())]
    assert heads == ["名称", "大小", "状态", "登记时间", "挂在"]
    assert panel.table.rowCount() == 2
    # 新的在前：GB-T 11944 先登记、后补的「没人挂的」排在它前面
    assert panel.table.item(1, 0).text() == "GB-T 11944.pdf"
    assert panel.table.item(0, 0).text() == "没人挂的.pdf"
    assert panel.table.item(0, 1).text() != "未提供"
    assert panel.table.item(1, 2).text() == "还没上云" and panel.table.item(1, 2).toolTip() == "还没上云"
    assert panel.table.item(1, 4).text() == "页：GB-T 11944.pdf" and "页：GB-T 11944.pdf" in panel.table.item(1, 4).toolTip()
    assert panel.table.item(0, 4).text() == ""
    _unused = first


def test_open_selected_fetches_and_hands_a_readonly_copy(page, tmp_path, monkeypatch) -> None:
    from bll import files_open
    from bll.config import data_root
    from bll.store import blobs

    _with_original(page, tmp_path)
    _focus(page, monkeypatch)
    panel = _panel(page)
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "ab" / "abc.docx"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(b"kb original")
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    opened: list = []
    monkeypatch.setattr(files_open, "open_file", lambda path: opened.append(str(path)) or (True, "已打开。"))
    _select(panel, [0])
    panel.open_selected()
    assert opened and Path(opened[-1]).name == "钢化工艺.docx"
    assert not os.access(opened[-1], os.W_OK), "交系统程序的是只读副本"


def test_save_selected_goes_through_save_as(page, tmp_path, monkeypatch) -> None:
    fid = _with_original(page, tmp_path, name="GB-T 11944.pdf")
    _focus(page, monkeypatch)
    panel = _panel(page)
    got: list = []
    monkeypatch.setattr("activity.save_as.save_as", lambda parent, items, say=None: got.extend(items) or "")
    _select(panel, [0])
    panel.save_selected()
    assert [(i.name, i.file_id) for i in got] == [("GB-T 11944.pdf", fid)]


def test_upload_missing_runs_originals_upload_missing(page, tmp_path, monkeypatch) -> None:
    _with_original(page, tmp_path)
    _focus(page, monkeypatch)
    panel = _panel(page)
    calls: list = []
    from bll.knowledge import originals

    monkeypatch.setattr(originals, "upload_missing", lambda conn, **kw: calls.append(1) or (1, 0, "原件补传：成功 1 份。"))
    panel.upload_missing()
    assert calls == [1]
    assert panel.hint.text() == "原件补传：成功 1 份。"


def test_upload_with_nothing_to_send_still_says_so(page, tmp_path, monkeypatch) -> None:
    """一份要补传的都没有（`upload_missing` 交空串）：点了也要有一句结果，不许一个字不写（2026-11-26 点了没反应那一族）。"""
    import activity.knowledge_originals_panel as pane_mod
    from bll.knowledge import originals

    _focus(page, monkeypatch)
    panel = _panel(page)
    monkeypatch.setattr(originals, "upload_missing", lambda conn, **kw: (0, 0, ""))
    assert panel.upload_missing() == pane_mod.NOTHING_TO_UPLOAD
    assert panel.hint.text() == pane_mod.NOTHING_TO_UPLOAD


def test_focus_on_the_hidden_originals_segment_says_why(page, monkeypatch) -> None:
    """公司知识与行业通识两段都用不了的岗位：「原件」整段不摆；AI 硬点名它时说得出为什么（2026-12-12 复核：原先只交回一个「。」——
    「原件」不在功能目录里，`features` 恒放行、`limits` 也不认这一段，两道门都说不出原因）。"""
    from bll.auth.service import Identity

    ident = Identity("czme", "pro", "cloud", "jxqc", caps=(), role="营运", features=("kb", "kb.skills"))
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
    said = page.apply_params({"focus": "originals"})
    assert said == "这个岗位用不了「公司知识」。", said
    assert "originals" not in page._header.tabs.visible_keys()                              # noqa: SLF001


def test_a_failed_read_is_said_not_counted(page, tmp_path, monkeypatch) -> None:
    """读原件那一趟库出错：回给明言AI 的是原因，不拿表上上一回的条数说「共 N 份」。"""
    from bll.knowledge import originals

    _with_original(page, tmp_path)
    assert _focus(page, monkeypatch).endswith("共 1 份。")
    monkeypatch.setattr(originals, "managed_rows", lambda conn, **kw: ([], "库里没登记上。"))
    said = page.apply_params({"focus": "originals"})
    assert said == "已打开知识库的「原件」，但列不出原件：库里没登记上。", said
    assert _panel(page).hint.text() == "库里没登记上。"


def test_the_register_time_is_beijing_time_whatever_the_machine_clock() -> None:
    """「登记时间」按北京时间写（2026-09-11 时间一律走北京时间），不跟机器时区走；没量到的写空。"""
    from activity.knowledge_originals_panel import _when

    assert _when(1700000000) == "2023-11-15 06:13"        # 2023-11-14 22:13:20 UTC
    assert _when(None) == "" and _when(0) == "" and _when("坏") == ""


# ---------------------------------------------------------------- 删除

def test_delete_asks_twice_and_deletes_with_or_without_the_pages(page, tmp_path, monkeypatch) -> None:
    with_page = _with_original(page, tmp_path, name="挂着页.pdf", data=b"with page")
    orphan = _with_original(page, tmp_path, name="孤儿.pdf", with_page=False, data=b"orphan")
    _focus(page, monkeypatch, can_edit=True)
    panel = _panel(page)
    deleted: list = []

    from bll.knowledge import originals

    monkeypatch.setattr(originals, "delete",
                        lambda conn, ids, **kw: deleted.append((list(ids), kw.get("with_pages"))) or (len(ids), "已删除。"))
    # 两份一起（其中一份挂着一页）：第二问按「一起删」走
    _select(panel, [0, 1])
    panel.delete_selected()
    assert deleted == [([orphan, with_page], True)], "两份都有选中，挂着的页一起删"
    # 只挑孤儿：没有第二问，with_pages=False
    deleted.clear()
    _select(panel, [0])
    panel.delete_selected()
    assert deleted == [([orphan], False)]


def test_delete_confirm_names_the_originals_then_the_pages(page, tmp_path, monkeypatch) -> None:
    """人点的确认：第一问点名「N 份原件」，第二问点名挂着的那几页标题；「只删原件」= 第二问取消，照样删、只是不删页。"""
    from bll.knowledge import originals

    _with_original(page, tmp_path, name="挂着页.pdf", data=b"with page")
    _with_original(page, tmp_path, name="孤儿.pdf", with_page=False, data=b"orphan")
    _focus(page, monkeypatch, can_edit=True)
    monkeypatch.setattr(originals, "delete",
                        lambda conn, ids, **kw: (len(ids), "已删除。"))
    panel = _panel(page)
    asked: list = []

    def fake_confirm(_self, body, **kw):
        asked.append((body, kw.get("confirm_text", "删除"), kw.get("cancel_text", "取消")))
        return len(asked) == 1        # 第一问放行，第二问（连着页一起删）按「只删原件」取消

    monkeypatch.setattr(type(page), "_confirm_delete", fake_confirm)
    _select(panel, [0, 1])
    panel.delete_selected()
    assert asked == [("删除选中的 2 份原件？", "删除", "取消"),
                     ("连着挂着的「页：挂着页.pdf」一起删？", "一起删", "只删原件")]


def test_delete_button_stays_grey_without_the_maintain_permission(page, tmp_path, monkeypatch) -> None:
    _with_original(page, tmp_path)
    _focus(page, monkeypatch, can_edit=False)
    panel = _panel(page)
    _select(panel, [0])
    assert not panel.delete_btn.isEnabled()
    assert panel.open_btn.isEnabled() and panel.save_btn.isEnabled()
