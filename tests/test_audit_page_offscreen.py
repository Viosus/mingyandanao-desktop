"""「AI审单」页（2026-11-08，`activity/audit_activity.py`）：离屏。

钉住：侧栏与 Ctrl+K 有它、紧跟资源；「云文件夹」各组数照网格里的状态片；点一组去资源页按那一组筛；双击卡片进那一单的审单详情；
「审几个文件」拖进来不建单、出散件的审单详情（2026-12-12 起能答：只有填写、确认、撤回，收件规则那几样不摆，
另见 `tests/test_audit_loose_answers_offscreen.py`）；放进已有 / 新建文件夹走 `loose.put_into_folder`；用不了的页签不摆。
全程沙盒库（conftest 把 `db.connect()` 指到临时目录）、假模型、后台任务当场跑完。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity.audit_activity import AuditActivity  # noqa: E402
from tests.probes_pages import audit_current_step, audit_step_state  # noqa: E402
from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.widgets import card_text as ct  # noqa: E402
from tests import probes_inbox as pi  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def model(monkeypatch):
    calls: list = []

    def fake(messages, **kw):
        calls.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"}]},
                                             ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return calls


@pytest.fixture
def page(monkeypatch):
    p = AuditActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    went: list = []
    p.navigate.connect(lambda key, params: went.append((key, params)))
    p.went = went
    yield p
    p.shutdown()
    p.deleteLater()


def _db():
    from bll.store import db

    return db.connect()


def test_sidebar_and_switcher_list_it_right_after_resources():
    from activity.nav_map import NAV_SECTIONS, SWITCHER_PAGES

    first = [k for k, _l, _i in NAV_SECTIONS[0][1]]
    assert first[first.index("orders") + 1] == "audit"
    assert any(k == "audit" and name == "AI审单" and "审单" in aliases for k, name, aliases, _w in SWITCHER_PAGES)


def test_group_buttons_count_the_cards_and_a_click_goes_to_the_filtered_resource_page(page):
    cards = [ct.folder_card({"id": 1, "project_name": "甲"}, inbox=("缺 3 项", "alarm", "")),
             ct.folder_card({"id": 2, "project_name": "乙"}, inbox=("待确认 1 项", "wait", "")),
             ct.folder_card({"id": 3, "project_name": "丙"}, inbox=("完单", "done", "")),
             ct.folder_card({"id": 4, "project_name": "丁"})]
    page._grid.set_items(cards)                                  # noqa: SLF001
    page._count_groups()                                         # noqa: SLF001
    btns = page._group_btns                                      # noqa: SLF001
    assert btns[""].text() == "全部（4）" and btns["ask"].text() == "要向客户要的（1）"
    assert btns["fill"].text() == "要自己补的（1）" and btns["pending"].text() == "还没核对（1）"
    assert btns["done"].text() == "完单（1）" and btns["minor"].text() == "只缺可不填的（0）"
    btns["ask"].click()
    assert page.went[-1] == ("orders", {"inbox": "ask", "focus": "orders"})
    page._on_card_open(cards[0])                                 # noqa: SLF001
    assert page.went[-1] == ("orders", {"order_id": 1, "focus": "inbox"})


def test_dropped_files_are_audited_without_creating_an_order_and_the_panel_is_loose(page, model, tmp_path):
    conn = _db()
    orders_before = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    conn.close()
    f = tmp_path / "下单资料.txt"
    f.write_text("业务员：张三\n无返利", encoding="utf-8")
    page.on_files_dropped([str(f)])
    QApplication.processEvents()
    ids = page.file_ids()
    assert len(ids) == 1 and page._tabs.current() == "files"     # noqa: SLF001
    conn = _db()
    try:
        assert conn.execute("SELECT order_id FROM files WHERE id = ?", (ids[0],)).fetchone()[0] is None
        assert int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]) == orders_before, "不建单"
    finally:
        conn.close()
    res = page._panel.result()                                   # noqa: SLF001
    assert res is not None and res.loose and len(model) == 1
    assert pi.loose(page._panel) and not pi.rules_enabled(page._panel)      # noqa: SLF001
    assert page._panel._say.isHidden() and page._panel._items_btn.isHidden()   # noqa: SLF001
    # 三步工作流程（2026-11-24）：跑完停在最后那一步「工艺审核」；清单那几组在第 2 步「找缺项」
    assert audit_current_step(page) == "review" and page._panel.sections() == "review"   # noqa: SLF001
    assert page._panel.row_for("salesman") is None              # noqa: SLF001
    page._on_step_picked("items")                                # noqa: SLF001
    row = page._panel.row_for("salesman")                        # noqa: SLF001
    assert row is not None


def test_put_into_an_existing_folder_binds_the_files_and_creates_nothing(page, model, tmp_path):
    from bll.store import order_ops

    conn = _db()
    try:
        oid, _no = order_ops.create_order(conn, customer="山东冠鲁玻璃", order_no="JX261108001")
        orders_before = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    finally:
        conn.close()
    f = tmp_path / "料单.txt"
    f.write_text("业务员：张三", encoding="utf-8")
    page.on_files_dropped([str(f)])
    ids = page.file_ids()
    said = page.put_into(ids, order_id=oid)
    assert said
    conn = _db()
    try:
        assert conn.execute("SELECT order_id FROM files WHERE id = ?", (ids[0],)).fetchone()[0] == oid
        assert int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]) == orders_before
    finally:
        conn.close()
    assert page.file_ids() == [] and not page._open_btn.isHidden()   # noqa: SLF001
    page._open_last_order()                                      # noqa: SLF001
    assert page.went[-1] == ("orders", {"order_id": oid, "focus": "inbox"})


def test_put_into_a_new_folder_creates_exactly_one_order(page, model, tmp_path):
    conn = _db()
    try:
        before = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    finally:
        conn.close()
    f = tmp_path / "合同.txt"
    f.write_text("业务员：张三", encoding="utf-8")
    page.on_files_dropped([str(f)])
    page.put_into(page.file_ids(), new_order={"customer": "山东冠鲁玻璃"})
    conn = _db()
    try:
        assert int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]) == before + 1
    finally:
        conn.close()


def test_tabs_the_role_cannot_use_are_not_shown(page, monkeypatch):
    from bll.auth import features

    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "audit.files")
    page._apply_features()                                       # noqa: SLF001
    assert page._tabs.visible_keys() == ["folders"]              # noqa: SLF001
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key not in ("orders.inbox",))
    page._apply_features()                                       # noqa: SLF001
    assert page._tabs.visible_keys() == ["files"] and page._tabs.current() == "files"   # noqa: SLF001
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "orders.new")
    page._apply_features()                                       # noqa: SLF001
    assert not page._into_new.isVisible() and page._into_existing.isVisible()   # noqa: SLF001
