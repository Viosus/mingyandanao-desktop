# -*- coding: utf-8 -*-
"""agent 层第 3 步的接线（离屏，2026-11-08）：资源页只对刚导过资料的那几单提议、同一件事不再提；壳层把提议记成待办、底栏说一句。
库是临时 SQLite（`db.connect` 钉到它上面）；收件箱调度自动排打开（`AUTO`），线程当场跑完（conftest 的 `SYNC`）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "agent_resources.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    cf = add_file(conn, oid, "A合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")
    mf = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1000, 2000)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid = oid
    yield p
    p.inbox_board.shutdown()
    p.deleteLater()


def test_only_orders_just_imported_here_get_a_proposal_and_only_once(page):
    page.refresh()
    chip, level, _tip = page.inbox_board.chip(page.oid)
    assert chip.startswith("缺 ") and level == "alarm", "这一单缺着重要的项（前提）"
    got: list = []
    page.proposals_ready.connect(lambda items: got.extend(items))
    # 后台扫出来的结论（不是这一页刚导的）：不提
    page._on_inbox_changed(page.oid)  # noqa: SLF001
    assert got == []
    # 刚导过的那一单：提一条，字里是哪一单、要向客户要什么
    page._agent_watch.add(page.oid)  # noqa: SLF001
    page._on_inbox_changed(page.oid)  # noqa: SLF001
    assert len(got) == 1 and got[0]["title"].startswith("订单号「JX-A」：向客户要 ")
    assert page.oid not in page._agent_watch  # noqa: SLF001 - 提过就拿掉
    # 再导一次、结论没变：账在库里，不再提
    page._agent_watch.add(page.oid)  # noqa: SLF001
    got.clear()
    page._on_inbox_changed(page.oid)  # noqa: SLF001
    assert got == []


def test_inbox_text_is_the_cached_summary_without_a_query(page):
    assert page.inbox_text(page.oid) == ""
    page.refresh()
    text = page.inbox_text(page.oid)
    assert "收到" in text and "没收到" in text
    assert page.inbox_text(None) == ""


def test_the_shell_records_each_proposal_as_a_manual_todo_and_says_so():
    from activity.main_window import MainWindow

    added: list = []
    noticed: list = []
    fake = SimpleNamespace(_todo_feed=SimpleNamespace(add_manual=lambda title: added.append(title)),
                           _footer=SimpleNamespace(notice=lambda text: noticed.append(text)))
    MainWindow._on_proposals(fake, [{"title": "订单号「JX-A」：向客户要 联系人电话", "kind": "inbox", "order_id": 1},  # noqa: SLF001
                                    {"title": "  ", "kind": "inbox", "order_id": 1}])
    assert added == ["订单号「JX-A」：向客户要 联系人电话"]
    assert noticed == ["已记一条待办：订单号「JX-A」：向客户要 联系人电话"]
    # 没有待办那一份（岗位用不了 / 没建）：什么都不做
    MainWindow._on_proposals(SimpleNamespace(_todo_feed=None, _footer=None), [{"title": "x"}])  # noqa: SLF001
