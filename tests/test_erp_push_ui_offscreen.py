"""ERP 直连录入的界面（2026-11-18）：「录进 ERP」那一串（`activity/erp_push_flow.py`）、挑选窗、设置页「ERP 账号」那一块。

2026-11-20 起只录这一单「已制合同」里的合同（用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」）：
整理页转出来的那一份、审单详情里的合同草稿、存着的待录入单都不再直接录（`bll/erp_entry.final_problem`）。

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


def _draft(data=None, salesman="翟某"):
    return erp_entry.draft_from_form(data or DATA, layout_key="contract", values={"salesman": salesman})


def _order():
    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    conn.close()
    return oid


def _final(oid, name="已制合同.xlsx") -> int:
    """这一单「已制合同」里放一份（只登记那一行；读成待录入单那一步用例自己给）。"""
    from tests.inbox_builders import add_file

    conn = db.connect()
    try:
        return add_file(conn, oid, name, doc_kind="contract_final")
    finally:
        conn.close()


class _Page:
    """`ErpPushFlow` 要的那几样：离屏不 exec、模态窗的父件。"""
    _exec_dialogs = False

    def dialog_parent(self):
        return None


def _flow():
    from activity.erp_push_flow import ErpPushFlow

    said: list[str] = []
    flow = ErpPushFlow(_Page(), said.append)
    return flow, said


def test_the_format_page_offers_no_erp_item_when_the_factory_records_straight_into_erp(page, fake):
    """直连 ERP 的厂：整理页转出来的那一份不是定稿，右键既没有「录进 ERP…」也没有「录入 ERP…」（2026-11-20）。"""
    from PySide6.QtWidgets import QMenu

    menu = QMenu()
    menu.anchor_row = _row()
    page._product_menu_extra(menu, [menu.anchor_row])                         # noqa: SLF001
    texts = [a.text() for a in menu.actions()]
    assert "对照" in texts and "录进 ERP…" not in texts and "录入 ERP…" not in texts
    page._erp_entry_for(_row())                                               # noqa: SLF001 - 代码硬调也不存
    from bll.widgets import erp_text

    assert page._hint.text() == erp_text.NOT_FINAL_ENTRY                     # noqa: SLF001
    assert fake.calls == []


def test_push_needs_a_current_order_and_a_saved_erp_account(fake, monkeypatch):
    from bll.erp_api import account

    flow, said = _flow()
    flow.start(None, _draft())
    assert said[-1] == "没有当前单，没有录进 ERP。"
    oid = _order()
    monkeypatch.setattr(account, "saved", lambda host, account=None: "")
    flow.start(oid, _draft(), final_id=_final(oid))
    assert said[-1] == "这台电脑上还没有存 ERP 账号，没有录进 ERP。"
    assert fake.calls == []                                                   # 一个请求都没发


def test_push_is_refused_without_a_final_contract_of_this_order(fake):
    """只录这一单「已制合同」里的合同：已制合同里一份都没有 / 交来的不是其中一份，读 ERP 之前就停（2026-11-20）。"""
    from bll.widgets import erp_text

    flow, said = _flow()
    oid = _order()
    flow.start(oid, _draft())                                                 # 没有已制合同
    assert said[-1] == erp_text.NO_FINAL and flow.last_dialog is None
    other = _order()
    stranger = _final(other, "别家的合同.xlsx")
    _final(oid)
    flow.start(oid, _draft(), final_id=stranger)                             # 别的单的已制合同
    assert said[-1] == erp_text.NOT_FINAL and flow.last_dialog is None
    conn = db.connect()
    try:
        from tests.inbox_builders import add_file

        plain = add_file(conn, oid, "转出来的合同.xlsx", doc_kind="converted")
    finally:
        conn.close()
    flow.start(oid, _draft(), final_id=plain)                                 # 这一单的转格式产物
    assert said[-1] == erp_text.NOT_FINAL and flow.last_dialog is None
    assert fake.calls == []


def test_a_contract_moved_out_while_the_window_is_open_is_not_recorded(fake):
    """窗开着的时候那份合同被移出了已制合同：点「录进 ERP」时再核一遍，不录、待录入单也不存。"""
    from bll.widgets import erp_text

    flow, said = _flow()
    oid = _order()
    fid = _final(oid)
    flow.start(oid, _draft(dict(DATA, items=[DATA["items"][0]])), final_id=fid)
    plan = flow.last_dialog.plan()
    conn = db.connect()
    try:
        conn.execute("UPDATE files SET doc_kind = '' WHERE id = ?", (fid,))  # 人在资源页右键「移出已制合同」
        conn.commit()
    finally:
        conn.close()
    flow.go(plan)
    assert said[-1] == erp_text.NO_FINAL                                      # 它是唯一一份：已制合同里空了
    assert fake.orders == {}
    conn = db.connect()
    try:
        assert erp_entry.load(conn, oid) == {}
    finally:
        conn.close()


def test_push_shows_the_plan_lets_the_person_pick_and_then_enters_and_approves(fake):
    flow, said = _flow()
    oid = _order()
    flow.start(oid, _draft(), final_id=_final(oid))
    dlg = flow.last_dialog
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
    flow.go(dlg.plan())
    text = said[-1]
    assert text.startswith("已录进 ERP：JX") and "挂上销售合同 S2611010003" in text and "已审到第 2 级" in text
    conn = db.connect()
    try:
        entry = erp_entry.load(conn, oid)
        assert entry["status"] == "done" and order_ops.order_no_of(conn, oid) == entry["order_no"]
    finally:
        conn.close()
    head = fake.orders[entry["order_no"]]
    assert head["Placed"] == "2" and head["TransNo"] == "S2611010003" and head["BizOpName"] == "翟某"


def test_a_scanned_contract_is_checked_row_by_row_before_erp_is_read(fake):
    """扫描件读出来的那一份（`scanned`）先弹「核对明细」：能改、每一行勾「核对过」才读 ERP（2026-11-21 用户拍板）。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QCheckBox, QTableWidget

    QApplication.instance() or QApplication([])
    flow, said = _flow()
    oid = _order()
    draft = dict(_draft(), scanned=True)
    flow.start(oid, draft, final_id=_final(oid))
    dlg = flow.last_review
    assert dlg is not None and flow.last_dialog is None                       # ERP 还没读
    table = dlg.findChild(QTableWidget, "erpScanItems")
    assert table.rowCount() == 2 and table.item(0, 0).checkState() == Qt.CheckState.Unchecked
    assert not dlg.try_accept() and "抬头" in dlg.findChild(type(dlg._status), "erpScanStatus").text()
    dlg.findChild(QCheckBox, "erpScanHeadCheck").setChecked(True)
    assert not dlg.try_accept() and dlg._status.text() == "还有 2 行没勾核对过。"
    table.item(0, 3).setText("1050")                                          # 人把宽改成 1050
    table.item(1, 5).setText("一")                                            # 数量写成不是数
    for r in range(table.rowCount()):
        table.item(r, 0).setCheckState(Qt.CheckState.Checked)
    assert not dlg.try_accept() and "不是数" in dlg._status.text()
    table.item(1, 5).setText("1")
    assert dlg.try_accept()
    got = dlg.result_draft()
    assert got["items"][0]["width_mm"] == "1050" and got["items"][0]["area_m2"] == "" and got["reviewed"] is True
    assert got["items"][1]["area_m2"] == "0.3"                                # 没改的行照原样
    flow.review_go(got)
    plan = flow.last_dialog.plan()
    assert plan.lines[0]["width"] == 1050


def test_a_scanned_contract_is_not_reviewed_when_this_computer_cannot_push(fake, monkeypatch):
    """录不了（这台电脑没存 ERP 账号）先说，不让人逐行核完了才听说。"""
    from bll.erp_api import account

    monkeypatch.setattr(account, "saved", lambda host, account=None: "")
    flow, said = _flow()
    oid = _order()
    flow.start(oid, dict(_draft(), scanned=True), final_id=_final(oid))
    assert flow.last_review is None and said[-1] == "这台电脑上还没有存 ERP 账号，没有录进 ERP。"


def test_review_marks_numbers_that_do_not_add_up():
    """面积对不上宽 × 高 × 数量、金额对不上面积 × 单价的那几格标出来（只标、不改）。"""
    from bll.erp_api import scan_review as sr

    good = {"width_mm": "1000", "height_mm": "2000", "qty": "1", "area_m2": "2", "unit_price": "120", "amount": "240"}
    assert sr.item_flags(good, min_area=0) == set()
    small = {"width_mm": "300", "height_mm": "400", "qty": "2", "area_m2": "1", "unit_price": "100", "amount": "100"}
    assert sr.item_flags(small, min_area=0) == set()                         # 一片不足 0.5 ㎡ 按 0.5 计也认
    bad = dict(good, area_m2="20", amount="2500")
    assert sr.item_flags(bad, min_area=0) == {"area_m2", "amount"}
    assert sr.item_flags({"width_mm": "1000"}, min_area=0) == set()          # 缺一样不比
    assert sr.extra_flags({"qty": "10", "unit_price": "5", "amount": "51"}) == {"amount"}


def test_approval_warnings_are_asked_before_approving_anyway(fake):
    fake.accounts_warning = "账款余额不足！</br>是否继续审核！"
    flow, said = _flow()
    oid = _order()
    flow.start(oid, _draft(dict(DATA, items=[DATA["items"][0]]), salesman=""), final_id=_final(oid))
    plan = flow.last_dialog.plan()
    assert plan.problems() == []
    flow.go(plan)
    assert "没有审核：账款余额不足！" in said[-1]
    from PySide6.QtWidgets import QLabel

    body = flow.last_approve.findChild(QLabel, "confirmBody").text()
    assert body.startswith("照样审核 JX") and "账款余额不足！" in body
    flow.approve_go()                                                         # 人点了「照样审核」
    assert said[-1].endswith("已审到第 2 级。")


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


def test_a_scanned_pdf_falls_back_to_layout_reading(tmp_path, monkeypatch):
    """扫描件（没有文字层）：借「照原样排版」那条路排成 Excel、再按同一份读法读（2026-11-20 用户：导入 ERP 要能读扫描件合同）。"""
    import openpyxl
    from types import SimpleNamespace

    from bll.formats import pdf_excel
    from bll.formats import pdf_excel_scan as scan
    from bll.erp_api.from_contract import draft_from_file

    src = _final_contract(tmp_path)
    page = SimpleNamespace(vision="qwen-vl", picture=b"", picture_why="")
    monkeypatch.setattr(scan, "vision_unready", lambda: "")
    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda path, params, **k: ([page], 1, "", False))
    monkeypatch.setattr(pdf_excel, "build_workbook",
                        lambda pages, params: (openpyxl.load_workbook(src), {"vision_failed": []}))

    scanned = tmp_path / "扫描件.pdf"
    scanned.write_bytes(b"%PDF-1.4\n% scan, no text layer")
    draft, why = draft_from_file(scanned, "扫描件.pdf")
    assert why == "" and draft is not None and draft["customer"] == "嘉林建设集团有限公司"
    assert draft["items"][0]["glass_no"] == "A-1" and draft["source_file"] == "扫描件.pdf"


def test_a_scanned_pdf_says_why_when_vision_is_unready(tmp_path, monkeypatch):
    """扫描页没让模型认（没配视觉模型）：`pdf_excel` 把原因记在那一页上，照实说、不录。"""
    from types import SimpleNamespace

    from bll.formats import pdf_excel
    from bll.erp_api.from_contract import draft_from_file

    page = SimpleNamespace(vision="", picture=b"png", picture_why="scan", vision_note="视觉模型没有配置。")
    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda path, params, **k: ([page], 1, "", False))
    scanned = tmp_path / "扫描件.pdf"
    scanned.write_bytes(b"%PDF-1.4\n% scan, no text layer")
    draft, why = draft_from_file(scanned, "扫描件.pdf")
    assert draft is None and why == "「扫描件.pdf」第 1 页是扫描件，没认出字：视觉模型没有配置，没有录进 ERP。"


def test_a_scanned_pdf_with_one_page_unread_is_not_pushed_half(tmp_path, monkeypatch):
    """几页里有一页扫描件没认成（模型超时、限流）：别的页读出来的几片照录，就是一张少了玻璃的订单——整份不录（2026-11-21 复核）。"""
    import openpyxl
    from types import SimpleNamespace

    from bll.formats import pdf_excel
    from bll.erp_api.from_contract import draft_from_file

    src = _final_contract(tmp_path)
    read = SimpleNamespace(vision="qwen-vl", picture=b"", picture_why="", vision_note="")
    unread = SimpleNamespace(vision="", picture=b"png", picture_why="scan", vision_note="模型这一次没回音。")
    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda path, params, **k: ([read, unread], 2, "", False))
    monkeypatch.setattr(pdf_excel, "build_workbook",
                        lambda pages, params: (openpyxl.load_workbook(src), {"vision_failed": []}))
    scanned = tmp_path / "扫描件.pdf"
    scanned.write_bytes(b"%PDF-1.4\n% scan")
    draft, why = draft_from_file(scanned, "扫描件.pdf")
    assert draft is None and why == "「扫描件.pdf」第 2 页是扫描件，没认出字：模型这一次没回音，没有录进 ERP。"


def test_a_pdf_longer_than_the_page_cap_is_not_pushed_half(tmp_path, monkeypatch):
    """超过上限的页没读：照录就丢了后面的玻璃——整份不录。"""
    from types import SimpleNamespace

    from bll.formats import pdf_excel
    from bll.erp_api import from_contract

    asked = {}

    def read_pdf(path, params, **k):
        asked["max_pages"] = params["max_pages"]
        return [SimpleNamespace(vision="qwen-vl", picture=b"", picture_why="")] * params["max_pages"], 31, "", False

    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", read_pdf)
    scanned = tmp_path / "扫描件.pdf"
    scanned.write_bytes(b"%PDF-1.4\n% scan")
    draft, why = from_contract.draft_from_file(scanned, "扫描件.pdf")
    assert asked["max_pages"] == from_contract._SCAN_PAGES                    # noqa: SLF001
    assert draft is None and why == f"「扫描件.pdf」有 31 页，只读了前 {from_contract._SCAN_PAGES} 页，没有录进 ERP。"  # noqa: SLF001


def test_a_text_pdf_that_is_not_a_contract_keeps_its_own_reason_without_vision(tmp_path, monkeypatch):
    """有文字层、只是格式认不出的 PDF：没配视觉模型也不该说成「视觉模型没有配置」（原先开头先判视觉模型）。"""
    from types import SimpleNamespace

    from openpyxl import Workbook

    from bll.formats import pdf_excel
    from bll.formats import pdf_excel_scan as scan
    from bll.erp_api.from_contract import draft_from_file

    monkeypatch.setattr(scan, "vision_unready", lambda: "视觉模型没有配置。")
    text_page = SimpleNamespace(vision="", picture=b"", picture_why="")
    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda path, params, **k: ([text_page], 1, "", False))
    monkeypatch.setattr(pdf_excel, "build_workbook", lambda pages, params: (Workbook(), {"vision_failed": []}))
    pdf = tmp_path / "说明书.pdf"
    pdf.write_bytes(b"%PDF-1.4\n% text layer")
    draft, why = draft_from_file(pdf, "说明书.pdf")
    assert draft is None and "视觉模型" not in why and "扫描件" not in why


def test_a_scanned_pdf_with_no_readable_pieces_still_says_no_pieces(tmp_path, monkeypatch):
    """认出来的字里没有合同那种表：照旧不录、照实说没读出来（不编数）。"""
    from types import SimpleNamespace

    from openpyxl import Workbook

    from bll.formats import pdf_excel
    from bll.formats import pdf_excel_scan as scan
    from bll.erp_api.from_contract import draft_from_file

    page = SimpleNamespace(vision="qwen-vl", picture=b"", picture_why="")
    monkeypatch.setattr(scan, "vision_unready", lambda: "")
    monkeypatch.setattr(pdf_excel, "load_params", lambda: {"max_pages": 200})
    monkeypatch.setattr(pdf_excel, "read_pdf", lambda path, params, **k: ([page], 1, "", False))
    monkeypatch.setattr(pdf_excel, "build_workbook", lambda pages, params: (Workbook(), {"vision_failed": []}))

    scanned = tmp_path / "扫描件.pdf"
    scanned.write_bytes(b"%PDF-1.4\n% scan, no text layer")
    draft, why = draft_from_file(scanned, "扫描件.pdf")
    assert draft is None and why == "「扫描件.pdf」是扫描件，没读出逐片明细，没有录进 ERP。"


def test_the_finished_contract_tab_pushes_the_file_of_this_folder(fake, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMenu

    QApplication.instance() or QApplication([])
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs

    path = _final_contract(tmp_path)
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(path), ""))
    oid = _order()
    fid = _final(oid)
    page = OrdersActivity()
    try:
        page._exec_dialogs = False                                            # noqa: SLF001
        monkeypatch.setattr(page, "current_order_id", lambda: oid)
        rows = [{"id": fid, "file_name": "已制合同.xlsx", "src_path": str(path)}]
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

def test_the_filled_preview_has_no_erp_button():
    """程序先填的那一份没人核过、不录 ERP（2026-11-20）。2026-11-21 起它摆在合同预览上（审单详情那一行并进来了）：
    预览上只有「填写 / 重新填写」「存进本单」与收展键，没有录 ERP 的键。"""
    from PySide6.QtWidgets import QApplication, QPushButton

    QApplication.instance() or QApplication([])
    from ui.widgets.doc_preview_view import DocPreviewView
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    view = DocPreviewView()
    try:
        assert not hasattr(panel, "show_draft") and not hasattr(panel, "draft_erp_requested")
        names = {b.text() for b in view.findChildren(QPushButton)}
        assert not any("ERP" in n for n in names), names
        assert not hasattr(view, "erp_requested")
    finally:
        panel.deleteLater()
        view.deleteLater()


# ---------------------------------------------------------------- 明言AI「录进 ERP」

def test_the_ai_action_opens_the_push_window_for_that_order(fake, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import ui_actions
    from activity.orders_activity import OrdersActivity
    from bll.ai import tool_names, tools
    from bll.store import blobs
    from bll.widgets import erp_text

    assert ui_actions.resolve("erp_push", {"order_id": "x"})[2]                    # 编号不是数：照实说
    page_key, params, problem = ui_actions.resolve("erp_push", {"order_id": 5, "file_id": 9})
    assert (page_key, params, problem) == ("orders", {"order_id": 5, "focus": "erp_push", "file_id": 9}, "")
    spec = tools.TOOLS["erp_push"]
    assert spec.surface == "ui" and spec.readonly and tool_names.TOOL_NAME_ZH["erp_push"] == "录进 ERP"
    path = _final_contract(tmp_path)
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(path), ""))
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
        assert erp_text.NO_FINAL.rstrip("。") in said, "存着的待录入单不算，已制合同里没有就不录"
        assert getattr(page, "_erp_flow", None) is None or page.erp_flow().last_dialog is None
        fid = _final(oid)
        said = page.apply_params({"order_id": oid, "focus": "erp_push", "file_id": fid + 99})
        assert erp_text.NOT_FINAL.rstrip("。") in said, "点名的不是这一单的已制合同"
        said = page.apply_params({"order_id": oid, "focus": "erp_push"})
        assert "正在读 ERP" in said and "已制合同" in said
        plan = page.erp_flow().last_dialog.plan()
        assert plan.customer["CTNo"] == "01169" and plan.lines[0]["glass_no"] == "A-1"
    finally:
        page.close()
        page.deleteLater()


def test_the_web_chat_says_it_cannot_push_to_erp():
    from web.server.chat import Relay

    holder = Relay.__new__(Relay)
    holder.nav_result = ""
    Relay._navigate(holder, {"action": "erp_push", "arguments": {"order_id": 1}})
    assert holder.nav_result == "网页版还没有「录进 ERP」，要在电脑版上录"
