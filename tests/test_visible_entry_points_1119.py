"""三处看得见的入口（2026-11-19）。

用户原话：「现在依然没法折叠资源界面的预览功能，依然没有一个显目的按钮让使用者把合同录入erp，依然没有在整理界面里面
新建云文件夹然后把所有文件放进去的功能。」

查下来三样都在代码里，只是找不到：合同预览只能点标题前那枚小箭头收；「录进 ERP」只在右键里；新建文件夹藏在挑文件夹那一扇的
第三颗键里。现在：
- 合同预览那一行最右边一颗写着字的「收起预览 / 展开预览」（`doc_preview_view._fold_btn`）；
- 资源页文件夹那一行一颗主色「录进 ERP」（`orders_activity.push_folder_to_erp`）、整理页「转出来的文件」下面一颗
  （`format_activity.push_product_to_erp`）；2026-11-20 起只录这一单「已制合同」里的合同：直连 ERP 的厂整理页那颗不摆，
  资源页那颗只认已制合同；
- 整理页「放进云文件夹」点了先弹三项：放进本单 / 放进已有文件夹 / 新建文件夹（`build_box_folder_menu`）。
离屏、临时库、零联网（ERP 那几条只到「交给 erp_flow」为止，读 ERP 那一段在 test_erp_push_ui_offscreen 里）。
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
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from bll.widgets import format_text as ft  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 6) -> None:
    for _ in range(n):
        _app.processEvents()


def _txt(path: Path, text: str = "一") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# ================================================================ 合同预览：收起 / 展开那颗键


@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    from activity import inbox_board

    db_path = str(tmp_path / "entry.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid = oid
    p.resize(1200, 820)
    p.show()
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _enter(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _settle()


def test_the_preview_has_a_labelled_fold_button(orders_page) -> None:
    from bll.inbox import doc_preview as dp
    from ui.widgets import fold_bar

    page = orders_page
    _enter(page)
    page._preview_build(force=True)        # noqa: SLF001
    _settle()
    view = page._preview_view              # noqa: SLF001
    btn = view._fold_btn                   # noqa: SLF001
    assert not btn.isHidden() and btn.text() == dp.FOLD_HIDE
    open_files, _ = page._files_split.sizes()   # noqa: SLF001
    btn.click()
    _settle()
    assert view._fold.folded() and view._table.isHidden()                    # noqa: SLF001
    assert btn.text() == dp.FOLD_SHOW and not btn.isHidden(), "收着时那颗键还在、换成「展开预览」"
    assert page._files_split.sizes()[0] > open_files, "文件那一块拿到让出来的高度"   # noqa: SLF001
    assert fold_bar.remembered("orders.preview") is True
    btn.click()
    _settle()
    assert not view._fold.folded() and btn.text() == dp.FOLD_HIDE
    assert fold_bar.remembered("orders.preview") is False
    assert btn.minimumWidth() >= max(btn.sizeHint().width(), 1), "两个名字换来换去键不跳"


# ================================================================ 资源页文件夹那一行「录进 ERP」


def _erp_on(monkeypatch, on: bool = True) -> None:
    import bll.erp_web

    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: "https://erp.example.invalid/" if on else "")


def test_the_folder_button_shows_only_with_an_erp_address(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch, False)
    page._apply_features()                 # noqa: SLF001
    assert page._erp_btn.isHidden()        # noqa: SLF001
    _erp_on(monkeypatch, True)
    page._apply_features()                 # noqa: SLF001
    assert not page._erp_btn.isHidden() and page._erp_btn.text() == erp_text.PUSH_TITLE   # noqa: SLF001
    assert page._erp_btn.objectName() == "orderErpBtn"                       # noqa: SLF001 - 同「导出订单/合同」那一身


def test_the_folder_button_says_why_when_nothing_can_be_pushed(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    _enter(page)
    assert page.push_folder_to_erp() == erp_text.NO_FINAL
    assert page._hint.text() == erp_text.NO_FINAL                            # noqa: SLF001


def test_only_final_contracts_count_as_something_to_push(orders_page, monkeypatch) -> None:
    """2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」——存着的待录入单、审单详情里转好的合同草稿
    都不再算能录的；已制合同里没有就不录。"""
    from bll import erp_entry

    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    erp_entry.save(conn, page.oid, {"status": "pending", "layout": "contract", "source_file": "转出来的合同.xlsx",
                                    "items": [{"glass_no": "A-1"}]})
    conn.close()
    _enter(page)
    monkeypatch.setattr(page, "_draft_state", lambda oid: {"status": "ready", "files": [{"path": __file__}]})
    monkeypatch.setattr(page.erp_flow(), "start", lambda *a, **k: pytest.fail("不是已制合同不录"))
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: pytest.fail("没有能录的，不问"))
    assert page.push_folder_to_erp() == erp_text.NO_FINAL


def test_one_final_contract_is_pushed_straight_away(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "员工合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    seen = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: seen.append(rows) or "取回来读")
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: pytest.fail("只有一份不问"))
    assert page.push_folder_to_erp() == "取回来读"
    assert len(seen) == 1 and seen[0][0]["name"] == "员工合同.xlsx"


def test_several_final_contracts_ask_which_one(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "第一版合同.xlsx", doc_kind="contract_final")
    add_file(conn, page.oid, "改过的合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    asked = []
    pushed = []
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: asked.append(labels) or 1)
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append(rows) or "取回来读")
    page.push_folder_to_erp()
    assert asked == [[erp_text.final_label("改过的合同.xlsx"), erp_text.final_label("第一版合同.xlsx")]]
    assert pushed and pushed[0][0]["name"] == "第一版合同.xlsx"


def test_cancelling_the_choice_records_nothing(orders_page, monkeypatch) -> None:
    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "第一版合同.xlsx", doc_kind="contract_final")
    add_file(conn, page.oid, "改过的合同.xlsx", doc_kind="contract_final")
    conn.close()
    _enter(page)
    monkeypatch.setattr(page.erp_flow(), "start", lambda *a, **k: pytest.fail("取消了不录"))
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pytest.fail("取消了不录"))
    assert page.push_folder_to_erp() == erp_text.NOT_PICKED                  # 离屏 `_ask_erp_source` 回 None = 取消


def test_an_order_already_in_erp_is_not_pushed_again(orders_page, monkeypatch) -> None:
    from bll.store import order_ops

    page = orders_page
    _erp_on(monkeypatch)
    conn = db.connect()
    add_file(conn, page.oid, "员工合同.xlsx", doc_kind="contract_final")
    order_ops.set_order_no(conn, page.oid, "JX261119001")
    conn.close()
    _enter(page)
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pytest.fail("有订单号了不再录"))
    assert page.push_folder_to_erp() == erp_text.has_order_no("JX261119001")


def test_the_shared_flow_stops_before_reading_erp_for_an_order_with_a_number(monkeypatch, tmp_path) -> None:
    """已制合同右键、文件夹那一行的键、明言AI 都走 `ErpPushFlow.start`：有订单号的单读 ERP 之前就停（不让人挑完一整窗才被拦）。"""
    from activity.erp_push_flow import ErpPushFlow
    from bll.erp_api import account
    from bll.erp_api import session as erp_session

    db_path = str(tmp_path / "flow.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX261119002", project="甲")
    conn.close()
    _erp_on(monkeypatch)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    monkeypatch.setattr(erp_session, "open_session", lambda **k: pytest.fail("不该连 ERP"))
    said = []

    class _Page:
        _exec_dialogs = False

        def dialog_parent(self):
            return None

    flow = ErpPushFlow(_Page(), said.append)
    flow.start(oid, {"items": [{"glass_no": "A"}]})
    assert said[-1] == erp_text.has_order_no("JX261119002")
    assert flow.last_dialog is None


# ================================================================ 整理页：「放进云文件夹」三项、「录进 ERP」那颗键


@pytest.fixture
def format_page(monkeypatch, tmp_path):
    db_path = str(tmp_path / "fmt.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    _app.processEvents()
    yield p
    from tests.probes_pages import wait_workers

    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_box_folder_menu_lists_three_ways(format_page, tmp_path) -> None:
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    acts = page.build_box_folder_menu().actions()
    assert [a.text() for a in acts] == [ft.BOX_INTO_ORDER, ft.BOX_INTO_EXISTING, ft.TO_FOLDER_NEW]
    assert not acts[0].isEnabled(), "没有当前单：「放进本单」灰着"
    assert acts[1].isEnabled() and acts[2].isEnabled()
    assert page.show_box_folder_menu() is not None, "离屏只建不弹"


def test_a_confirmed_only_account_has_no_new_folder_item(format_page, monkeypatch) -> None:
    from bll.auth import limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    assert ft.TO_FOLDER_NEW not in [a.text() for a in format_page.build_box_folder_menu().actions()]


def test_new_folder_from_the_menu_skips_the_picker(format_page, tmp_path, monkeypatch) -> None:
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    monkeypatch.setattr(page, "_ask_folder", lambda *a: pytest.fail("「新建文件夹」直接填几格，不先挑一单"))
    monkeypatch.setattr(page, "_ask_new_folder", lambda customers: {
        "customer": "菜单新建客户", "order_no": "", "project_name": "五号楼", "order_date": "2026-11-19",
        "delivery_date": ""})
    said = page._on_to_folder("new")                          # noqa: SLF001
    assert said.startswith("已新建一单（订单号未提供）。")
    conn = db.connect()
    try:
        oid = int(conn.execute("SELECT id FROM orders WHERE customer = ?", ("菜单新建客户",)).fetchone()["id"])
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 1
    finally:
        conn.close()
    assert page.order_context()["order_id"] == oid


def test_existing_from_the_menu_offers_no_new_button(format_page, tmp_path, monkeypatch) -> None:
    page = format_page
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    seen = {}

    def ask(orders, current, can_new):
        seen["can_new"] = can_new
        return "cancel", None

    monkeypatch.setattr(page, "_ask_folder", ask)
    assert page._on_to_folder("existing") == ft.TO_FOLDER_CANCELLED   # noqa: SLF001
    assert seen["can_new"] is False, "新建是菜单里另一项"


def test_into_this_order_puts_the_box_into_the_current_order(format_page, tmp_path) -> None:
    from bll.store import order_ops

    page = format_page
    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="本单客户", project_name="六号楼")
    conn.close()
    page.context_provider = lambda: {"order_id": oid}
    page.open_paths([str(_txt(tmp_path / "甲.txt")), str(_txt(tmp_path / "乙.txt", "乙"))])
    acts = page.build_box_folder_menu().actions()
    assert acts[0].isEnabled(), "有当前单：「放进本单」亮着"
    said = page._box_to_order()                               # noqa: SLF001
    assert "已处理 2 份文件" in said
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE order_id = ?", (oid,)).fetchone()[0] == 2
    finally:
        conn.close()


def test_into_this_order_without_one_says_so(format_page, tmp_path) -> None:
    page = format_page
    page.context_provider = lambda: {}
    page.open_paths([str(_txt(tmp_path / "甲.txt"))])
    assert page._box_to_order() == "没有当前单，没有放进云文件夹。"   # noqa: SLF001


def _erp_row(name: str = "合同.xlsx") -> dict:
    return {"src_path": rf"D:\x\{name}", "erp": {"layout": "contract", "data": {"customer": "甲", "items": []},
                                                 "values": {}}}


def test_the_format_erp_button_shows_only_for_factories_without_direct_erp(format_page, monkeypatch) -> None:
    """2026-11-20：直连 ERP 的厂只录「已制合同」里的合同（在资源页录），整理页那颗键不摆；没配 ERP 地址的厂照旧
    「录入 ERP」（存待录入单给 ERP 助手扩展）。"""
    page = format_page
    _erp_on(monkeypatch, True)
    page._sync_erp_btn()                                      # noqa: SLF001
    assert page._erp_btn.isHidden()                           # noqa: SLF001
    _erp_on(monkeypatch, False)
    page._sync_erp_btn()                                      # noqa: SLF001
    assert not page._erp_btn.isHidden() and page._erp_btn.text() == ft.ERP_ENTRY_BUTTON   # noqa: SLF001
    assert page._erp_btn.isEnabled(), "主色键不灰（灰着看不出来），点了说一句"            # noqa: SLF001


def test_the_format_erp_button_hides_for_a_role_without_erp(format_page, monkeypatch) -> None:
    from bll.auth import features

    _erp_on(monkeypatch, False)
    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key, *a, **k: False if key == "format.erp_entry" else real(key, *a, **k))
    format_page._sync_erp_btn()                               # noqa: SLF001
    assert format_page._erp_btn.isHidden()                    # noqa: SLF001


def test_the_format_erp_button_with_nothing_to_save(format_page, monkeypatch) -> None:
    _erp_on(monkeypatch, False)
    assert format_page.push_product_to_erp() == ft.ERP_NOTHING


def test_the_format_page_does_not_push_for_a_direct_erp_factory(format_page, monkeypatch) -> None:
    page = format_page
    _erp_on(monkeypatch)
    page._product_rows.insert(0, _erp_row())                            # noqa: SLF001
    monkeypatch.setattr(page, "_ask_erp_row", lambda rows: pytest.fail("不录，不问"))
    assert page.push_product_to_erp() == erp_text.NOT_FINAL_ENTRY
    assert not hasattr(page, "_erp_push_for") and not hasattr(page, "erp_flow"), "整理页不再直连 ERP 录"


def test_the_format_erp_button_without_an_erp_address_saves_a_pending_entry(format_page, monkeypatch) -> None:
    page = format_page
    _erp_on(monkeypatch, False)
    page._product_rows.insert(0, {"src_path": r"D:\x\说明.txt"})         # noqa: SLF001 - 不是按版式填出来的
    page._product_rows.insert(0, _erp_row())                            # noqa: SLF001
    saved = []
    monkeypatch.setattr(page, "_erp_entry_for", lambda row: saved.append(row))
    monkeypatch.setattr(page, "_ask_erp_row", lambda rows: pytest.fail("只有一份不问"))
    page.push_product_to_erp()
    assert len(saved) == 1 and saved[0]["src_path"].endswith("合同.xlsx")


def test_the_format_erp_button_asks_when_several_can_be_saved(format_page, monkeypatch) -> None:
    page = format_page
    _erp_on(monkeypatch, False)
    page._product_rows.insert(0, _erp_row("旧合同.xlsx"))               # noqa: SLF001
    page._product_rows.insert(0, _erp_row("新合同.xlsx"))               # noqa: SLF001
    asked = []
    saved = []
    monkeypatch.setattr(page, "_ask_erp_row", lambda rows: asked.append(rows) or rows[1])
    monkeypatch.setattr(page, "_erp_entry_for", lambda row: saved.append(row))
    page.push_product_to_erp()
    assert [Path(r["src_path"]).name for r in asked[0]] == ["新合同.xlsx", "旧合同.xlsx"]
    assert saved[0]["src_path"].endswith("旧合同.xlsx")
    monkeypatch.setattr(page, "_ask_erp_row", lambda rows: None)
    assert page.push_product_to_erp() == ft.ERP_NOT_PICKED


def test_the_box_folder_menu_is_in_the_selftest_menu_gate() -> None:
    import inspect

    import main

    assert "show_box_folder_menu" in inspect.getsource(main.selftest_menu_targets)
