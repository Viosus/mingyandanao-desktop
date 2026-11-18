"""ERP 直连录入的界面（2026-11-18）：整理页右键「录进 ERP…」、挑选窗、设置页「ERP 账号」那一块。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网；后台活在测试里同步跑（`upload_tasks.SYNC`，conftest 钉的）。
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

from bll import erp_entry  # noqa: E402
from bll.erp_api import session as erp_session  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402

PROF = {"name": "某厂", "erp": {
    "url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
    "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01", "MinMJ": 0.5},
    "contract_defaults": {"DJType": "内销"}, "contract_required": True, "approve_until": "2"}}
DATA = {"customer": "嘉林建设集团有限公司", "project_name": "尊御府", "order_date": "2026-11-18",
        "delivery_date": "2026-11-25", "requirements": "磨边：精磨四边；",
        "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": 1,
                   "area_m2": "2", "unit_price": "120", "amount": "240"},
                  {"glass_no": "A-2", "product_config": "8mm超白钢化（新）", "width_mm": "500", "height_mm": "600",
                   "qty": 1, "area_m2": "0.3", "unit_price": "200", "amount": "60"}]}


@pytest.fixture
def fake(monkeypatch):
    erp = FakeErp()
    erp.add_contract("S2611010003", "01169", "嘉林建设集团有限公司",
                     [contract_line(15001, "S2611010003", 186, "6mm白玻", 120),
                      contract_line(15002, "S2611010003", 310, "8mm超白钢化", 200)], project=("002620", "尊御府"))
    import bll.company
    import bll.erp_web
    from bll.erp_api import account

    monkeypatch.setattr(bll.company, "profile", lambda *a, **k: PROF)
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    monkeypatch.setattr(erp_session, "open_session",
                        lambda **k: erp_session.ErpSession(URL, "2026017", "pw", transport=erp.transport()))
    return erp


@pytest.fixture
def page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False                                                   # noqa: SLF001 - 离屏不真弹模态窗
    yield p
    p.close()
    p.deleteLater()


def _row():
    return {"src_path": r"D:\x\合同.xlsx", "erp": {"layout": "contract", "data": DATA, "values": {"salesman": "翟某"}}}


def _order():
    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    conn.close()
    return oid


def test_the_menu_says_push_when_the_factory_has_an_erp_address(page, fake):
    from PySide6.QtWidgets import QMenu

    menu = QMenu()
    menu.anchor_row = _row()
    page._product_menu_extra(menu, [menu.anchor_row])                         # noqa: SLF001
    act = next(a for a in menu.actions() if a.text() == "录进 ERP…")
    assert act.isEnabled() and not any(a.text() == "录入 ERP…" for a in menu.actions())


def test_push_needs_a_current_order_and_a_saved_erp_account(page, fake, monkeypatch):
    from bll.erp_api import account

    page.context_provider = lambda: {}
    page._erp_push_for(_row())                                                # noqa: SLF001
    assert page._hint.text() == "没有当前单，没有录进 ERP。"                  # noqa: SLF001
    page.context_provider = lambda: {"order_id": _order()}
    monkeypatch.setattr(account, "saved", lambda host, account=None: "")
    page._erp_push_for(_row())                                                # noqa: SLF001
    assert page._hint.text() == "这台电脑上还没有存 ERP 账号，没有录进 ERP。"  # noqa: SLF001
    assert fake.calls == []                                                   # 一个请求都没发


def test_push_shows_the_plan_lets_the_person_pick_and_then_enters_and_approves(page, fake):
    oid = _order()
    page.context_provider = lambda: {"order_id": oid}
    page._erp_push_for(_row())                                                # noqa: SLF001
    dlg = page.erp_flow().last_dialog
    assert dlg is not None and dlg.findChild(type(dlg._customer), "erpPushCustomer").currentText() == "嘉林建设集团有限公司"
    plan = dlg.plan()
    assert plan.lines[1]["item"] is None                                      # 「8mm超白钢化（新）」ERP 里没有这个名字
    assert not dlg.try_accept()                                               # 点「录进 ERP」：还有不录的理由
    assert dlg._status.text().startswith("没有录：") and "8mm超白钢化（新）" in dlg._status.text()
    from bll.erp_api import order_push

    cand = next(c for c in plan.lines[1]["candidates"] if c["ItemID"] == 310)
    order_push.choose_product(plan, 1, cand)                                  # 窗里挑了 ERP 的「8mm超白钢化」
    dlg._fill()
    order_push.choose_contract(plan, plan.contract_candidates[0])
    dlg._fill()
    assert dlg._contract.currentText().startswith("S2611010003")
    assert dlg.try_accept()
    page.erp_flow().go(dlg.plan())
    said = page._hint.text()                                                  # noqa: SLF001
    assert said.startswith("已录进 ERP：JX") and "挂上销售合同 S2611010003" in said and "已审到第 2 级" in said
    conn = db.connect()
    try:
        entry = erp_entry.load(conn, oid)
        assert entry["status"] == "done" and order_ops.order_no_of(conn, oid) == entry["order_no"]
    finally:
        conn.close()
    head = fake.orders[entry["order_no"]]
    assert head["Placed"] == "2" and head["TransNo"] == "S2611010003" and head["BizOpName"] == "翟某"


def test_approval_warnings_are_asked_before_approving_anyway(page, fake):
    fake.accounts_warning = "账款余额不足！</br>是否继续审核！"
    oid = _order()
    page.context_provider = lambda: {"order_id": oid}
    data = dict(DATA, items=[DATA["items"][0]])
    page._erp_push_for({"src_path": "x.xlsx", "erp": {"layout": "contract", "data": data, "values": {}}})  # noqa: SLF001
    plan = page.erp_flow().last_dialog.plan()
    assert plan.problems() == []
    page.erp_flow().go(plan)
    assert "没有审核：账款余额不足！" in page._hint.text()                     # noqa: SLF001
    from PySide6.QtWidgets import QLabel

    body = page.erp_flow().last_approve.findChild(QLabel, "confirmBody").text()
    assert body.startswith("照样审核 JX") and "账款余额不足！" in body
    page.erp_flow().approve_go()                                              # 人点了「照样审核」
    assert page._hint.text().endswith("已审到第 2 级。")                       # noqa: SLF001


def test_a_second_save_keeps_the_erp_number_already_taken(fake):
    oid = _order()
    conn = db.connect()
    try:
        draft = erp_entry.draft_from_form(DATA, layout_key="contract")
        erp_entry.save(conn, oid, draft)
        erp_entry.set_erp_state(conn, oid, {"djno": "JX261118101", "djid": 14101, "step": "lines"})
        erp_entry.save(conn, oid, draft)                                      # 再点一次「录进 ERP」又存一次
        got = erp_entry.load(conn, oid)
    finally:
        conn.close()
    assert got["status"] == "filled" and got["erp_state"]["djno"] == "JX261118101"


# ---------------------------------------------------------------- 设置页

@pytest.fixture
def settings_page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.settings_activity import SettingsActivity

    p = SettingsActivity()
    yield p
    p.close()
    p.deleteLater()


def test_the_erp_account_block_shows_only_with_an_erp_address(settings_page, monkeypatch):
    import bll.erp_web

    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: "")
    settings_page._refresh_erp_account()                                      # noqa: SLF001
    assert settings_page._erp_box.isHidden()                                  # noqa: SLF001
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    settings_page._refresh_erp_account()                                      # noqa: SLF001
    assert not settings_page._erp_box.isHidden()                              # noqa: SLF001


def test_saving_the_erp_account_logs_in_first_and_keeps_wrong_passwords_out(settings_page, monkeypatch):
    import bll.erp_web
    from bll.erp_api import account

    fake = FakeErp()
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    real = erp_session.ErpSession
    monkeypatch.setattr(erp_session, "ErpSession",
                        lambda url, user, pw, **k: real(url, user, pw, transport=fake.transport()))
    settings_page._erp_user.setText("2026017")                               # noqa: SLF001
    settings_page._erp_pass.setText("bad")                                   # noqa: SLF001
    said = settings_page._do_erp_save()                                      # noqa: SLF001
    assert said.startswith("没存：没登上 ERP：密码错误！") and account.saved("erp.example.com") == ""
    settings_page._erp_pass.setText("pw")                                    # noqa: SLF001
    said = settings_page._do_erp_save()                                      # noqa: SLF001
    assert said == "已存好 ERP 账号 2026017，登上了 ERP。" and account.saved("erp.example.com") == "2026017"
    assert settings_page._erp_pass.text() == ""                              # noqa: SLF001 - 口令不留在框里
    assert settings_page._do_erp_forget() == "ERP 账号已删掉。"               # noqa: SLF001
    assert account.saved("erp.example.com") == ""


# ---------------------------------------------------------------- 资源页「已制合同」

def _final_contract(tmp_path) -> Path:
    """一份员工开好的加工承揽合同（不附明细，逐片写在合同这一张上）。"""
    from bll.exports_contract_xls import render_contract_flat_sheet

    data = {"customer": "嘉林建设集团有限公司", "project_name": "尊御府", "order_date": "2026 年 11月 18日",
            "delivery_date": "2026 年 11月 25日", "requirements": "精磨四边。",
            "items": [{"product_config": "6mm白玻", "glass_no": "A-1\nR1500", "height_mm": 2000, "width_mm": 1000,
                       "qty": 1, "area_m2": 2, "unit_price": 120, "amount": 240}],
            "total_qty": 1, "total_area": 2, "total_amount": 240}
    out, _missing, _note = render_contract_flat_sheet(data, {"customer": data["customer"]},
                                                      out_path=tmp_path / "已制合同.xlsx")
    return Path(out)


def test_a_finished_contract_reads_into_a_draft(tmp_path):
    from bll.erp_api.from_contract import draft_from_file

    draft, why = draft_from_file(_final_contract(tmp_path), "已制合同.xlsx")
    assert why == "" and draft["customer"] == "嘉林建设集团有限公司" and draft["project_name"] == "尊御府"
    item = draft["items"][0]
    assert item["glass_no"] == "A-1" and item["width_mm"] == "1000" and item["height_mm"] == "2000"   # 半径那一行不进编号
    assert item["unit_price"] == "120" and draft["source_file"] == "已制合同.xlsx"
    empty = tmp_path / "空.txt"
    empty.write_text("不是合同", encoding="utf-8")
    assert draft_from_file(empty)[0] is None


def test_the_finished_contract_tab_pushes_the_file_of_this_folder(fake, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMenu

    QApplication.instance() or QApplication([])
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs

    path = _final_contract(tmp_path)
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(path), ""))
    oid = _order()
    page = OrdersActivity()
    try:
        page._exec_dialogs = False                                            # noqa: SLF001
        monkeypatch.setattr(page, "current_order_id", lambda: oid)
        rows = [{"id": 7, "file_name": "已制合同.xlsx", "src_path": str(path)}]
        menu = QMenu()
        page._final_menu_extra(menu, rows)                                    # noqa: SLF001
        act = next(a for a in menu.actions() if a.text() == "录进 ERP…")
        assert act.isEnabled()
        page._erp_push_final(rows)                                            # noqa: SLF001
        plan = page.erp_flow().last_dialog.plan()
        assert plan.customer["CTNo"] == "01169" and plan.lines[0]["glass_no"] == "A-1"
        assert plan.contract_mode == "existing"                               # 那一张合同盖得住、价钱一样
    finally:
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 审单详情「合同草稿」那一行

def test_the_inbox_draft_row_offers_push_only_when_the_page_says_so():
    from PySide6.QtWidgets import QApplication, QPushButton

    QApplication.instance() or QApplication([])
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    try:
        got = []
        panel.draft_erp_requested.connect(got.append)
        f = {"name": "合同草稿_JX.xlsx", "path": r"D:\x\合同草稿_JX.xlsx"}
        assert panel._draft_file_row(f).findChild(QPushButton, "inboxDraftErp") is None   # noqa: SLF001
        panel.set_erp_push(True)
        row = panel._draft_file_row(f)                                                    # noqa: SLF001
        btn = row.findChild(QPushButton, "inboxDraftErp")
        assert btn is not None and btn.text() == "录进 ERP"
        btn.click()
        assert got == [f["path"]]
        assert panel._draft_file_row(f, can_save=False).findChild(QPushButton, "inboxDraftErp") is None  # noqa: SLF001
    finally:
        panel.deleteLater()


def test_pushing_a_contract_draft_reads_it_like_a_finished_contract(fake, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.orders_activity import OrdersActivity

    path = _final_contract(tmp_path)
    oid = _order()
    page = OrdersActivity()
    try:
        page._exec_dialogs = False                                            # noqa: SLF001
        monkeypatch.setattr(page, "_current_inbox_oid", lambda: oid)
        monkeypatch.setattr(page, "_draft_state", lambda o: {"stale": True})
        assert page._draft_erp(str(path)) == "这一单的原件变了，这份草稿没有录进 ERP。"   # noqa: SLF001
        monkeypatch.setattr(page, "_draft_state", lambda o: {"stale": False})
        page._draft_erp(str(path))                                            # noqa: SLF001
        plan = page.erp_flow().last_dialog.plan()
        assert plan.customer["CTNo"] == "01169" and plan.draft["source_file"] == path.name
    finally:
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 明言AI「录进 ERP」

def test_the_ai_action_opens_the_push_window_for_that_order(fake, tmp_path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import ui_actions
    from activity.orders_activity import OrdersActivity
    from bll.ai import tool_names, tools

    assert ui_actions.resolve("erp_push", {"order_id": "x"})[2]                    # 编号不是数：照实说
    page_key, params, problem = ui_actions.resolve("erp_push", {"order_id": 5, "file_id": 9})
    assert (page_key, params, problem) == ("orders", {"order_id": 5, "focus": "erp_push", "file_id": 9}, "")
    spec = tools.TOOLS["erp_push"]
    assert spec.surface == "ui" and spec.readonly and tool_names.TOOL_NAME_ZH["erp_push"] == "录进 ERP"
    oid = _order()
    conn = db.connect()
    try:
        erp_entry.save(conn, oid, erp_entry.draft_from_form(DATA, layout_key="contract"))
    finally:
        conn.close()
    page = OrdersActivity()
    try:
        page._exec_dialogs = False                                                # noqa: SLF001
        said = page.apply_params({"order_id": oid, "focus": "erp_push"})
        assert "正在读 ERP" in said and "待录入单" in said
        plan = page.erp_flow().last_dialog.plan()
        assert plan.customer["CTNo"] == "01169" and len(plan.lines) == 2
    finally:
        page.close()
        page.deleteLater()


def test_the_web_chat_says_it_cannot_push_to_erp():
    from web.server.chat import Relay

    holder = Relay.__new__(Relay)
    holder.nav_result = ""
    Relay._navigate(holder, {"action": "erp_push", "arguments": {"order_id": 1}})
    assert holder.nav_result == "网页版还没有「录进 ERP」，要在电脑版上录"
