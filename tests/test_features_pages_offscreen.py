# -*- coding: utf-8 -*-
"""页里的子功能按岗位开门关门（2026-11-02，`activity/feature_gates.py` + 各页 `_apply_features`、公共右键、AI 工具硬闸）。

由来：用户「每一个能使用的功能都需要可以管理，若是有些功能不被允许使用，那么用户的界面上根本就不显示此功能相应的选项和界面」
「每一个功能下面的子功能的使用也要能管理」。判据只在 `bll/auth/features.py`；这里钉的是界面上那一处处真门。

锁：
- 资源页：十把钥匙各自的键 / 菜单项 / 页签 / 状态片摆与藏（藏 = `hide`，不是灰）、收件箱不起线程、硬调到只回那一句；
- 核对页三样、报价页三样、客户页三样、会话记录页四样；公共右键的「问 AI」「从列表中删除」「放进整理 / 核对框」；
- **没岗位 / 单机 / admin 一切照旧**（最要紧：别把现在的用户弄坏）；
- 身份换了之后门跟着换（`on_identity_changed`）；
- AI 工具硬闸回的那一句就是 `features.hidden_said`。
零联网、离屏、库隔离（临时 SQLite）。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.auth import features  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _ident(*feats, membership="pro", via="cloud", role="外协人员"):
    return Identity("w", membership, via, "jxqc", caps=(), role=role, features=tuple(feats) if feats else None)


ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=())
NO_ROLE = _ident(role="")                       # 令牌里没有 f：不限
STANDALONE = Identity("", "admin", "standalone", "")
EVERYTHING = [ADMIN, NO_ROLE, STANDALONE, _ident("*")]


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
        monkeypatch.setattr(features, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    path = str(tmp_path / "features.db")
    conn = db_mod.connect(path)
    conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX260801001','山东冠鲁玻璃','歇甲庄')")
    conn.execute("INSERT INTO files(sha256, src_path, doc_kind, order_id) VALUES('ab', ?, 'material', 1)",
                 (str(tmp_path / "料单.xls"),))
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


def _texts(menu) -> list[str]:
    return [a.text() for a in menu.actions() if not a.isSeparator()]


# ================================================================ 资源页

def _orders_page(temp_db):
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    return page


_ORDER_SUB_BUTTONS = {
    "orders.new": ("_new_order_btn",),
    "orders.import": ("_import_btn",),
    "orders.export": ("_export_btn",),
    "orders.edit": ("_complete_btn", "_customer_btn", "_rename_order_btn", "_bind_btn", "_kind_btn"),
    "orders.delete": ("_del_order_btn", "_files_delete_btn", "_final_delete_btn"),
    "orders.cloud": ("_sync_btn",),
    "orders.final": ("_final_put_btn", "_final_unmark_btn"),
    "pricing": ("_quote_btn",),
}


def test_orders_page_hides_every_sub_feature_the_role_lacks(as_user, temp_db):
    """只给资源页本身（没有任何子功能）：每一颗键都藏起来（hide），不是灰着。"""
    as_user(_ident("orders"))
    page = _orders_page(temp_db)
    for key, names in _ORDER_SUB_BUTTONS.items():
        for name in names:
            assert getattr(page, name).isHidden(), f"{key} 的 {name} 没藏起来"
    assert page._f_inbox.isHidden()                                    # noqa: SLF001
    assert all(k != "inbox" for k, _zh in page.sort_choices())
    # 「更多」只剩「当前范围」那一条（报价 / 价目表 / Excel 编辑 / 交付 / 台账 / 客户资料都是别的钥匙）
    assert [t for t in page._more_menu_actions() if t is not None] == [        # noqa: SLF001
        ("当前范围的全部文件、概况与更改记录", page.enter_scope_view)]
    # 「导入资料」的菜单：一项都不摆，只说那一句
    assert _texts(page._show_import_menu()) == []                        # noqa: SLF001
    assert page._hint.text() == features.hidden_said("orders.import")   # noqa: SLF001


def test_orders_page_shows_everything_for_unrestricted_users(as_user, temp_db):
    """没岗位 / 单机 / admin / 全部：一个都不藏，「更多」整份都在（别把现在的用户弄坏）。"""
    for ident in EVERYTHING:
        as_user(ident)
        page = _orders_page(temp_db)
        for key, names in _ORDER_SUB_BUTTONS.items():
            for name in names:
                assert not getattr(page, name).isHidden(), f"{ident.via}/{ident.membership}: {name} 被藏了"
        assert not page._f_inbox.isHidden() or page._filters_collapsed  # noqa: SLF001 - 折叠时空着的本来就藏
        assert any(k == "inbox" for k, _zh in page.sort_choices())
        assert len([t for t in page._more_menu_actions() if t is not None]) == 7   # noqa: SLF001
        assert page.inbox_board.enabled
        assert _texts(page._show_import_menu()) == ["从电脑上选文件", "导入客户资料表"]   # noqa: SLF001


def test_orders_page_hard_calls_only_say_the_sentence(as_user, temp_db):
    as_user(_ident("orders"))
    page = _orders_page(temp_db)
    said = features.hidden_said
    assert page.import_paths(["x.xls"]) == said("orders.import")
    assert page.export_doc_via_format() == said("orders.export")
    assert page.new_folder_dialog() == said("orders.new")
    assert said("orders.new") in page.apply_params({"focus": "new_folder"})
    assert said("orders.import") in page.apply_params({"focus": "import"})
    assert said("orders.export") in page.apply_params({"focus": "export"})
    assert page.set_order_status([1], "complete") == said("orders.edit")
    assert page.rename_order(1, "JX260801002") == said("orders.edit")
    assert page.bind_files_to(1, [1]) == said("orders.edit")
    assert page.customer_profile_dialog("山东冠鲁玻璃") == said("orders.edit")
    assert page.delete_current_order() == said("orders.delete")
    assert page._delete_files([1]) == said("orders.delete")              # noqa: SLF001
    assert page._delete_order_rows([{"id": 1}]) == said("orders.delete")  # noqa: SLF001
    assert page.sync_files_to_cloud() == said("orders.cloud")
    assert page.export_ledger() == said("orders.deliver")
    assert page.show_section("inbox") == said("orders.inbox")
    assert page.show_section("final") == said("orders.final")
    assert page.import_final_contracts(["x.pdf"]) == said("orders.final")
    assert page.mark_final_contracts([{"id": 1}]) == said("orders.final")
    assert page.send_files_to("format", [{"id": 1}]) == said("format")
    assert page.send_files_to("check", [{"id": 1}], box=2) == said("check")
    # 库里什么都没改
    from bll.store import db as db_mod

    conn = db_mod.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        conn.close()


def test_orders_inbox_is_off_for_that_role(as_user, temp_db):
    """收件箱：不起线程、不摆状态片、页签不摆、检索栏那一格不摆。"""
    as_user(_ident("orders"))
    page = _orders_page(temp_db)
    board = page.inbox_board
    assert not board.enabled
    board.scan([1])
    board.recheck(1)
    assert not board.is_busy()
    assert board.chip(1) == ("", "", "")
    page.enter_folder(1)
    from activity.orders_activity import _FOLDER_TABS

    assert not page._folder_tabs.isTabVisible(_FOLDER_TABS.index("inbox"))    # noqa: SLF001
    assert not page._folder_tabs.isTabVisible(_FOLDER_TABS.index("final"))    # noqa: SLF001
    assert not board.is_busy()


def test_orders_inbox_tabs_stay_for_unrestricted_users(as_user, temp_db, monkeypatch):
    from activity import inbox_board

    monkeypatch.setattr(inbox_board, "AUTO", False)       # 不真起线程，只看页签摆不摆
    as_user(NO_ROLE)
    page = _orders_page(temp_db)
    page.enter_folder(1)
    from activity.orders_activity import _FOLDER_TABS

    assert page._folder_tabs.isTabVisible(_FOLDER_TABS.index("inbox"))        # noqa: SLF001
    assert page._folder_tabs.isTabVisible(_FOLDER_TABS.index("final"))        # noqa: SLF001


def test_orders_menus_drop_the_items_the_role_lacks(as_user, temp_db):
    as_user(_ident("orders"))
    page = _orders_page(temp_db)
    texts = _texts(page._orders_menu.build_menu(QPoint(-10, -10), only=[0]))   # noqa: SLF001
    for gone in ("填订单号…", "改订单号…", "客户资料…", "改状态", "按库里这一单出订单…", "按库里这一单出合同…",
                 "从列表中删除", "问 AI"):
        assert gone not in texts, gone
    assert "看这一单的文件" in texts
    page.enter_folder(1)
    ftexts = _texts(page._files_menu.build_menu(QPoint(-10, -10), only=[0]))   # noqa: SLF001
    # 2026-12-07 第 9 条：「放进…」收进「发送到 / 移到」两个子菜单；岗位一样都用不了时两个子菜单都不摆
    for gone in ("改单据类型…", "发送到", "移到", "从列表中删除", "问 AI"):
        assert gone not in ftexts, gone
    assert "复制文件" not in ftexts, "复制那几项从右键拿掉了（Ctrl+C 照旧）"


def test_orders_menus_keep_everything_for_a_full_role(as_user, temp_db):
    as_user(_ident("orders.*", "chat", "format", "check"))
    page = _orders_page(temp_db)
    texts = _texts(page._orders_menu.build_menu(QPoint(-10, -10), only=[0]))   # noqa: SLF001
    for kept in ("改订单号…", "客户资料…", "改状态", "按库里这一单出订单…", "从列表中删除", "问 AI"):
        assert kept in texts, kept
    page.enter_folder(1)
    ftexts = _texts(page._files_menu.build_menu(QPoint(-10, -10), only=[0]))   # noqa: SLF001
    built = page._files_menu.build_menu(QPoint(-10, -10), only=[0])          # noqa: SLF001
    for kept in ("改单据类型…", "发送到", "移到", "从列表中删除", "问 AI"):
        assert kept in ftexts, kept
    subs = {a.text(): _texts(a.menu()) for a in built.actions() if a.menu() is not None}
    assert subs["发送到"] == ["整理", "核对框 1", "核对框 2", "明言AI"]
    assert subs["移到"] == ["另一个文件夹…", "已制合同"]


def test_orders_doors_follow_identity_changes(as_user, temp_db):
    """登录 / 登出之后壳层调 `on_identity_changed`：门跟着换，两个方向都要。"""
    as_user(_ident("orders.*"))
    page = _orders_page(temp_db)
    assert not page._export_btn.isHidden() and page.inbox_board.enabled        # noqa: SLF001
    as_user(_ident("orders"))
    page.on_identity_changed()
    assert page._export_btn.isHidden() and page._new_order_btn.isHidden()      # noqa: SLF001
    assert not page.inbox_board.enabled
    as_user(_ident("orders.*"))
    page.on_identity_changed()
    assert not page._export_btn.isHidden() and not page._new_order_btn.isHidden()   # noqa: SLF001
    assert page.inbox_board.enabled


def test_orders_drop_is_refused_without_import(as_user, temp_db):
    as_user(_ident("orders"))
    page = _orders_page(temp_db)
    page.on_files_dropped(["x.xls"])
    assert page._hint.text() == features.hidden_said("orders.import")   # noqa: SLF001


# ================================================================ 核对页

_CHECK_CTX = {"order_id": 1, "order_no": "JX260801001", "customer": "山东冠鲁玻璃"}


def _check_page(temp_db):
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page.context_provider = lambda: _CHECK_CTX
    return page


def test_check_page_three_doors(as_user, temp_db, monkeypatch, tmp_path):
    from bll.ai import availability

    as_user(_ident("check"))
    page = _check_page(temp_db)
    assert page._report_btn.isHidden()                                   # noqa: SLF001
    assert "导入文件到这一单…" not in _texts(page.show_page_menu())
    assert page._copy_report() == features.hidden_said("check.copy")     # noqa: SLF001
    assert page.import_paths(["x.xls"]) == features.hidden_said("check.import")
    # AI 核对：模型可用也走模块那一支
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    runs: list = []
    monkeypatch.setattr(page, "_start_box_worker", lambda jobs, *, use_ai: runs.append(use_ai))
    f = tmp_path / "a.xls"
    f.write_bytes(b"x")
    page._boxes[0].add_paths([str(f)])                                   # noqa: SLF001
    from activity import check_activity as ca

    assert page._debounce.interval() == ca._DEBOUNCE_MS                  # noqa: SLF001 - 不是 AI 那一档
    page.run_box_check()
    assert runs == [False]


def test_check_page_keeps_doors_for_unrestricted_users(as_user, temp_db, monkeypatch, tmp_path):
    from bll.ai import availability

    for ident in EVERYTHING + [_ident("check.*")]:
        as_user(ident)
        page = _check_page(temp_db)
        assert not page._report_btn.isHidden()                           # noqa: SLF001
        assert "导入文件到这一单…" in _texts(page.show_page_menu())
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    runs: list = []
    monkeypatch.setattr(page, "_start_box_worker", lambda jobs, *, use_ai: runs.append(use_ai))
    f = tmp_path / "a.xls"
    f.write_bytes(b"x")
    page._boxes[0].add_paths([str(f)])                                   # noqa: SLF001
    page.run_box_check()
    assert runs == [True]
    as_user(_ident("check"))
    page.on_identity_changed()
    assert page._report_btn.isHidden()                                   # noqa: SLF001


# ================================================================ 报价页

def _pricing_page(temp_db, monkeypatch):
    from bll.quote import service

    monkeypatch.setattr(service, "current_role", lambda: "pro")
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def test_pricing_page_three_doors(as_user, temp_db, monkeypatch):
    as_user(_ident("pricing"))
    page = _pricing_page(temp_db, monkeypatch)
    wb, files = page._workbench, page._files                             # noqa: SLF001
    assert wb._save_btn.isHidden()                                       # noqa: SLF001
    assert wb.save() == features.hidden_said("pricing.save")
    assert files._delete_rows([{"id": 1}]) == features.hidden_said("pricing.delete")   # noqa: SLF001
    from ui.widgets.table_menu import RowMenu

    menu = files._table.findChild(RowMenu)                               # noqa: SLF001
    texts = _texts(menu.build_menu(QPoint(-10, -10), only=[]))
    assert "转成订单" not in texts and "从列表中删除" not in texts and "问 AI" not in texts
    as_user(_ident("pricing.*", "chat"))
    page.on_identity_changed()
    assert not wb._save_btn.isHidden()                                   # noqa: SLF001
    texts = _texts(menu.build_menu(QPoint(-10, -10), only=[]))
    assert "转成订单" in texts and "从列表中删除" in texts and "问 AI" in texts


def test_pricing_page_keeps_doors_for_unrestricted_users(as_user, temp_db, monkeypatch):
    from ui.widgets.table_menu import RowMenu

    for ident in EVERYTHING:
        as_user(ident)
        page = _pricing_page(temp_db, monkeypatch)
        assert not page._workbench._save_btn.isHidden()                  # noqa: SLF001
        menu = page._files._table.findChild(RowMenu)                     # noqa: SLF001
        texts = _texts(menu.build_menu(QPoint(-10, -10), only=[]))
        assert "转成订单" in texts and "从列表中删除" in texts and "问 AI" in texts


# ================================================================ 客户页

def _customers_page():
    from activity.customers_activity import CustomersActivity

    page = CustomersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    return page


def test_customers_page_three_doors(as_user):
    from activity import customers_activity as ca

    as_user(_ident("customers"))
    page = _customers_page()
    assert page._new_btn.isHidden() and page._sync_btn.isHidden()         # noqa: SLF001
    assert page._save_btn.isHidden() and page._delete_btn.isHidden()      # noqa: SLF001
    assert page.new_customer() is False
    assert pb.list_state(page).message() == features.hidden_said("customers.new")
    assert page.sync_both() == features.hidden_said("customers.sync")
    assert pb.list_state(page).message() == features.hidden_said("customers.sync")
    assert features.hidden_said("customers.new") in page.apply_params({"focus": "new", "name": "金昌达"})
    page.delete_customer(5)
    assert pb.list_state(page).message() == features.hidden_said("customers.edit")
    assert ca.DELETE_MENU_TEXT not in page.show_card_menu()
    # 换成全有：键回来、菜单项回来
    as_user(_ident("customers.*"))
    page.on_identity_changed()
    assert not page._new_btn.isHidden() and not page._sync_btn.isHidden()   # noqa: SLF001
    assert not page._save_btn.isHidden()                                  # noqa: SLF001
    assert ca.DELETE_MENU_TEXT in page.show_card_menu()


def test_customers_new_without_edit_still_lets_the_new_sheet_be_saved(as_user):
    """只给「新建客户」不给「改 / 删客户」：新建那一张的「保存」归新建那把钥匙，不然「新建」是假的。"""
    as_user(_ident("customers", "customers.new"))
    page = _customers_page()
    assert not page._new_btn.isHidden()                                   # noqa: SLF001
    page._is_new = True                                                   # noqa: SLF001
    page._sync_detail_buttons()                                           # noqa: SLF001
    assert not page._save_btn.isHidden() and page._delete_btn.isHidden()  # noqa: SLF001


def test_customers_page_keeps_doors_for_unrestricted_users(as_user):
    from activity import customers_activity as ca

    for ident in EVERYTHING:
        as_user(ident)
        page = _customers_page()
        assert not page._new_btn.isHidden() and not page._sync_btn.isHidden()   # noqa: SLF001
        assert not page._save_btn.isHidden()                              # noqa: SLF001
        assert ca.DELETE_MENU_TEXT in page.show_card_menu()


# ================================================================ 会话记录页

def _meeting(**kw) -> dict:
    d = {"id": 11, "customer_id": 1, "customer_name": "山东冠鲁", "contact_id": 5, "contact_name": "王总",
         "started_at": "2026-09-23 10:36:12", "ended_at": "2026-09-23 10:44:28", "mode": "realtime",
         "segment_kind": "in_person", "parent_meeting_id": None, "status": "analyzed", "share_state": "private",
         "visit_purpose": "报价跟进", "conversation_kind": "business", "has_audio": True,
         "audio_sha256": "ab" * 32, "fail_reason": None, "title": None, "tags": []}
    d.update(kw)
    return d


def _meetings_page():
    from activity.meetings_activity import MeetingsActivity

    page = MeetingsActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    return page


def test_meetings_page_four_doors(as_user):
    from activity import meetings_activity as ma

    as_user(_ident("meetings"))
    page = _meetings_page()
    assert page._upload_btn.isHidden()                                    # noqa: SLF001
    assert page.start_upload() == features.hidden_said("meetings.upload")
    assert pb.list_state(page).message() == features.hidden_said("meetings.upload")
    assert features.hidden_said("meetings.upload") in page.apply_params({"focus": "upload"})
    assert ma.MENU_DELETE not in _texts(page.show_card_menu())
    page.rerun(11)
    assert pb.list_state(page).message() == features.hidden_said("meetings.rerun")
    page.delete(11)
    assert pb.list_state(page).message() == features.hidden_said("meetings.delete")
    # 详情上的两颗键：摆一场已复盘的，重新生成 / 删除都不摆
    detail = page._detail                                                 # noqa: SLF001
    detail.set_meeting(_meeting())
    assert detail._btn_rerun.isHidden() and detail._btn_delete.isHidden()   # noqa: SLF001
    as_user(_ident("meetings.*"))
    page.on_identity_changed()
    assert not page._upload_btn.isHidden()                                # noqa: SLF001
    assert not detail._btn_rerun.isHidden() and not detail._btn_delete.isHidden()   # noqa: SLF001
    assert ma.MENU_DELETE in _texts(page.show_card_menu())


def test_meetings_page_keeps_doors_for_unrestricted_users(as_user):
    from activity import meetings_activity as ma

    for ident in EVERYTHING:
        as_user(ident)
        page = _meetings_page()
        assert not page._upload_btn.isHidden()                            # noqa: SLF001
        assert ma.MENU_DELETE in _texts(page.show_card_menu())
        detail = page._detail                                             # noqa: SLF001
        detail.set_meeting(_meeting())
        assert not detail._btn_rerun.isHidden() and not detail._btn_delete.isHidden()   # noqa: SLF001


def test_build_customer_button_follows_the_customers_new_key(as_user):
    from ui.widgets.brain.visit_detail import VisitDetail

    kept: list = []                   # 摆完排着一拍放滚动条的计时器（`_restore_scroll`）：窗先留着，别让它在计时器前被回收

    def button_for(ident):
        as_user(ident)
        d = VisitDetail()
        kept.append(d)
        d.set_meeting(_meeting(id=13, customer_id=None, customer_name=None, facts={"customer_name": "金昌达"}))
        _app.processEvents()
        return [b for b in d.findChildren(QPushButton) if b.text() == "建档并关联"]

    assert button_for(_ident("meetings.*")) == []          # 用不了「新建客户」：那颗键根本不摆
    assert len(button_for(_ident("meetings.*", "customers.*"))) == 1
    assert len(button_for(NO_ROLE)) == 1
    for d in kept:
        d.deleteLater()
    _app.processEvents()


# ================================================================ AI 工具硬闸

def test_ai_tools_refuse_with_the_same_sentence(as_user, temp_db):
    from bll.ai import biz_tools, brain_tools, library_tools
    from bll.store import db as db_mod

    conn = db_mod.connect()
    try:
        as_user(_ident("orders"))
        assert library_tools.file_delete(conn, {"file_ids": [1]}).startswith(features.hidden_said("orders.delete"))
        assert library_tools.order_delete(conn, {"order_ids": [1]}).startswith(features.hidden_said("orders.delete"))
        assert library_tools.order_rename(conn, {"order_id": 1, "new_no": "JX1"}).startswith(
            features.hidden_said("orders.edit"))
        assert library_tools.precheck_order_rename(conn, {"new_no": "JX1"}).startswith(features.hidden_said("orders.edit"))
        assert library_tools.file_set_kind(conn, {"file_id": 1, "doc_kind": "contract"}).startswith(
            features.hidden_said("orders.edit"))
        assert library_tools.file_parse(conn, {"file_id": 1}).startswith(features.hidden_said("orders.import"))
        as_user(_ident("pricing"))
        assert biz_tools.quote_save(conn, {"order_id": 1}).startswith(features.hidden_said("pricing.save"))
        as_user(_ident("settings"))
        assert biz_tools.price_rows_delete(conn, {"table": "price_items", "ids": [1]}).startswith(
            features.hidden_said("pricing.prices"))
        as_user(_ident("customers"))
        assert brain_tools.brain_customer_delete(None, {"customer_id": 1}).startswith(features.hidden_said("customers.edit"))
        as_user(_ident("meetings"))
        assert brain_tools.precheck_brain_meeting_delete(None, {"meeting_id": 1}).startswith(
            features.hidden_said("meetings.delete"))
        assert brain_tools.brain_meeting_delete(None, {"meeting_id": 1}).startswith(features.hidden_said("meetings.delete"))
        # 库里一行没动
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        conn.close()


def test_ai_tools_pass_the_gate_for_unrestricted_users(as_user, temp_db):
    from bll.ai import library_tools
    from bll.store import db as db_mod

    conn = db_mod.connect()
    try:
        for ident in EVERYTHING:
            as_user(ident)
            # 参数缺失那一句说明闸门放行、走到了下一步（不碰库）
            assert library_tools.file_delete(conn, {}).startswith("参数缺失")
            assert library_tools.precheck_order_rename(conn, {"new_no": ""}) == ""
    finally:
        conn.close()
