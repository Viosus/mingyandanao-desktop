"""一个文件夹几份已制合同各录一次 ERP 的界面那一半（2026-12-12 用户第 1 条：「一个订单文件夹可以对应几个 ERP 的订单号，
文件夹里几份已制合同各录一次 ERP，录出来的号都记在这个文件夹上」）。

钉的是：「录进 ERP」那一串（`activity/erp_push_flow.py`）按这一份已制合同走——第二份不被第一份录出来的号拦、录出来的号
另记在这个文件夹上、这一份录过了不再录；文件夹上有人手填的号先问「录成新单？」，取消什么都不录、点了才读 ERP；
资源页文件夹那一行的「录进 ERP」只列还没录的那几份、都录过了说那几个号；明言AI 不点名用唯一一份还没录的；
放进已制合同之后接着录只在号都认得出是哪一份录出来的时候走；订单助手数还有几份没录。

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
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import erp_drafts  # noqa: E402
from bll import erp_entry  # noqa: E402
from bll.erp_api import session as erp_session  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402

PROF = {"name": "某厂", "erp": {
    "url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
    "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01", "MinMJ": 0.5},
    "contract_defaults": {"DJType": "内销"}, "contract_required": True, "approve_until": "2"}}
DATA = {"customer": "嘉林建设集团有限公司", "project_name": "尊御府", "order_date": "2026-11-18",
        "delivery_date": "2026-11-25", "requirements": "磨边：精磨四边；",
        "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": 1,
                   "area_m2": "2", "unit_price": "120", "amount": "240"}]}
NAME_A, NAME_B = "皇派合同.xlsx", "派雅合同.xlsx"

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def fake(monkeypatch):
    erp = FakeErp()
    erp.add_contract("S2611010003", "01169", "嘉林建设集团有限公司",
                     [contract_line(15001, "S2611010003", 186, "6mm白玻", 120)], project=("002620", "尊御府"))
    import bll.company
    import bll.erp_web
    from bll.erp_api import account

    monkeypatch.setattr(bll.company, "profile", lambda *a, **k: PROF)
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    monkeypatch.setattr(erp_session, "open_session",
                        lambda **k: erp_session.ErpSession(URL, "2026017", "pw", transport=erp.transport()))
    return erp


class _Page:
    """`ErpPushFlow` 要的那几样：离屏不 exec、模态窗的父件；录过一回记一笔（`after_erp_push`）。"""
    _exec_dialogs = False

    def __init__(self) -> None:
        self.refreshed = 0

    def dialog_parent(self):
        return None

    def after_erp_push(self) -> None:
        self.refreshed += 1


def _flow():
    from activity.erp_push_flow import ErpPushFlow

    said: list[str] = []
    page = _Page()
    return ErpPushFlow(page, said.append), said, page


def _draft(name: str) -> dict:
    return erp_drafts.draft_from_form(DATA, layout_key="contract", values={"salesman": ""}, source_file=name)


def _order(order_no: str = "") -> int:
    conn = db.connect()
    try:
        oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府", order_no=order_no)
        return int(oid)
    finally:
        conn.close()


def _final(oid: int, name: str) -> int:
    conn = db.connect()
    try:
        return add_file(conn, oid, name, doc_kind="contract_final")
    finally:
        conn.close()


def _numbers(oid: int) -> list[str]:
    conn = db.connect()
    try:
        return order_ops.order_numbers(conn, oid)
    finally:
        conn.close()


def _push(flow, said, oid, fid, name) -> str:
    flow.start(oid, _draft(name), final_id=fid)
    assert flow.last_numbered is None or flow._numbered_args is None, "不该问「录成新单」"        # noqa: SLF001
    dlg = flow.last_dialog
    assert dlg is not None, said
    flow.last_dialog = None
    flow.go(dlg.plan())
    return said[-1]


# ---------------------------------------------------------------- 「录进 ERP」那一串：一份已制合同一次


def test_two_final_contracts_each_go_into_erp_and_both_numbers_land_on_the_folder(fake):
    flow, said, page = _flow()
    oid = _order()
    a, b = _final(oid, NAME_A), _final(oid, NAME_B)
    assert _push(flow, said, oid, a, NAME_A).startswith("已录进 ERP：JX")
    first = _numbers(oid)
    assert len(first) == 1 and page.refreshed == 1, "录过一回，发起那一页重列"
    said_b = _push(flow, said, oid, b, NAME_B)
    assert said_b.startswith("已录进 ERP：JX") and "也记在这一单上" in said_b, said_b
    both = _numbers(oid)
    assert both[0] == first[0] and len(both) == 2 and both[1] != both[0]
    conn = db.connect()
    try:
        states = erp_entry.file_states(conn, oid)
    finally:
        conn.close()
    assert states[a]["status"] == states[b]["status"] == "done"
    assert states[a]["numbers"] == [both[0]] and states[b]["numbers"] == [both[1]]
    # 这一份录过了：读 ERP 之前就停，说的是这一份与它的号
    flow.start(oid, _draft(NAME_A), final_id=a)
    assert flow.last_dialog is None and said[-1] == erp_entry.pushed_said(NAME_A, [both[0]])


def test_a_number_typed_by_hand_asks_first_and_the_new_order_is_kept_beside_it(fake):
    flow, said, _page = _flow()
    oid = _order("JX261201999")
    a = _final(oid, NAME_A)
    flow.start(oid, _draft(NAME_A), final_id=a)
    assert flow.last_dialog is None and flow.last_numbered is not None
    assert said[-1] == ""                                       # 问着的时候不说结果
    flow.numbered_go()                                           # 点了「录成新单」
    dlg = flow.last_dialog
    assert dlg is not None
    flow.go(dlg.plan())
    assert said[-1].startswith("已录进 ERP：JX"), said[-1]
    nos = _numbers(oid)
    assert nos[0] == "JX261201999" and len(nos) == 2, "人手填的号照旧是订单号，ERP 出的号另记"


def test_cancelling_the_new_order_question_enters_nothing(fake, monkeypatch):
    from ui.widgets.confirm_dialog import ConfirmDialog

    flow, said, _page = _flow()
    flow.page._exec_dialogs = True                               # noqa: SLF001 - 真走 exec 那条路（exec 打桩成「取消」）
    monkeypatch.setattr(ConfirmDialog, "exec", lambda self: 0)
    oid = _order("JX261201998")
    a = _final(oid, NAME_A)
    flow.start(oid, _draft(NAME_A), final_id=a)
    assert said[-1] == erp_text.NOT_PICKED and flow.last_dialog is None
    assert fake.orders == {} and _numbers(oid) == ["JX261201998"]


def test_the_new_order_question_names_the_numbers_and_the_contract():
    assert erp_text.numbered_question("JX1、JX2", NAME_A) == f"这一单已有订单号 JX1、JX2，照样把「{NAME_A}」录成一张新单？"
    assert erp_text.numbered_question("JX1", "") == "这一单已有订单号 JX1，照样把这一份已制合同录成一张新单？"
    assert erp_text.NUMBERED_OK == "录成新单"


# ---------------------------------------------------------------- 资源页：只列还没录的那几份


def _erp_on(monkeypatch) -> None:
    import bll.erp_web

    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: "https://erp.example.invalid/")


@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    from activity import inbox_board

    db_path = str(tmp_path / "multi.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.resize(1200, 820)
    p.show()
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _settle() -> None:
    for _ in range(6):
        _app.processEvents()


def _pushed_by_hand(oid: int, fid: int, name: str, no: str) -> None:
    """这一份已制合同录完了（不走 ERP：直接记成 done、号写回）。"""
    conn = db.connect()
    try:
        erp_entry.save(conn, oid, {"items": [{"glass_no": "A"}], "source_file": name}, file_id=fid)
        erp_entry.mark_done(conn, oid, no, {"djno": no}, file_id=fid)
    finally:
        conn.close()


def _folder(page, *names):
    conn = db.connect()
    try:
        oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
        ids = [add_file(conn, oid, n, doc_kind="contract_final") for n in names]
    finally:
        conn.close()
    return int(oid), ids


def _enter(page, oid) -> None:
    page.refresh()
    page.enter_folder(oid)
    _settle()


def test_the_folder_button_lists_only_contracts_not_yet_in_erp(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _folder(page, NAME_A, NAME_B)
    _pushed_by_hand(oid, a, NAME_A, "JX261212001")
    _enter(page, oid)
    pushed = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append(rows) or "取回来读")
    monkeypatch.setattr(page, "_ask_erp_source", lambda labels: pytest.fail("只剩一份没录，不问"))
    assert page.push_folder_to_erp() == "取回来读"
    assert [r["id"] for r in pushed[0]] == [b]
    _pushed_by_hand(oid, b, NAME_B, "JX261212002")
    _enter(page, oid)
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pytest.fail("都录过了"))
    assert page.push_folder_to_erp() == erp_text.already_pushed("JX261212002、JX261212001")
    assert _numbers(oid) == ["JX261212001", "JX261212002"]


def test_the_ai_without_a_file_uses_the_only_one_not_yet_in_erp(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _folder(page, NAME_A, NAME_B)
    _enter(page, oid)
    assert "没点名录哪一份" in page.erp_push_order(oid)
    _pushed_by_hand(oid, b, NAME_B, "JX261212003")
    _enter(page, oid)
    pushed = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append(rows) or "")
    said = page.erp_push_order(oid)
    assert [r["id"] for r in pushed[0]] == [a] and "还没录进 ERP 的那一份已制合同" in said


def test_after_putting_a_final_contract_it_goes_on_only_when_every_number_is_known(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _folder(page, NAME_A, NAME_B)
    _pushed_by_hand(oid, a, NAME_A, "JX261212004")
    _enter(page, oid)
    pushed = []
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append(rows) or "")
    page._assist_push_after_final(oid, {"id": b, "name": NAME_B})            # noqa: SLF001
    assert [r["id"] for r in pushed[0]] == [b], "文件夹上的号是皇派那一份录出来的：派雅那一份接着录"
    conn = db.connect()
    try:
        order_ops.set_order_numbers(conn, oid, ["JX261212004", "JX261212999"])     # 人手另记了一个号
    finally:
        conn.close()
    _enter(page, oid)
    pushed.clear()
    page._assist_push_after_final(oid, {"id": b, "name": NAME_B})            # noqa: SLF001
    assert pushed == [], "有认不出是哪一份录出来的号：不自己弹"


def test_the_assistant_counts_contracts_still_to_enter(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, _b) = _folder(page, NAME_A, NAME_B)
    _pushed_by_hand(oid, a, NAME_A, "JX261212005")
    _enter(page, oid)
    _res, facts = page.assist_facts(oid)
    assert facts.finals_left == 1 and facts.order_no == "JX261212005"


def test_the_new_order_question_comes_before_the_contract_is_fetched_and_read(orders_page, monkeypatch):
    """复核（2026-12-12）：文件夹上有人手填的号时「录成新单？」那一问排在取件、读文件（扫描件要问视觉模型）、核对明细之前；
    取消什么都没取，点了「录成新单」才取回来读、那一串不再问第二遍。"""
    from activity import file_fetch
    from bll.erp_api import account

    page = orders_page
    _erp_on(monkeypatch)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    oid, (a,) = _folder(page, NAME_A)
    conn = db.connect()
    try:
        order_ops.set_order_no(conn, oid, "JX261212901")
    finally:
        conn.close()
    _enter(page, oid)
    fetched = []
    monkeypatch.setattr(file_fetch, "fetch_then", lambda *a, **k: fetched.append(a) or "取回来读")
    page.push_folder_to_erp()
    flow = page.erp_flow()
    assert fetched == [] and flow.last_numbered is not None, "问之前一份都不取"
    started = []
    monkeypatch.setattr(flow, "start", lambda *a, **k: started.append(k))
    flow.numbered_go()                                          # 点了「录成新单」
    assert len(fetched) == 1, "点了才取回来读"
    ready = fetched[0][2]
    ready("", "", type("R", (), {"draft": _draft(NAME_A), "why": "", "choices": []})())
    assert started and started[0]["numbered_ok"] is True and started[0]["final_id"] == a


def test_a_contract_waiting_for_approval_is_asked_to_resume_without_reading_it(orders_page, monkeypatch):
    """录完了、审核没走完的那一份：文件夹那一行的「录进 ERP」直接问「接着审核？」——接着审用不上那份合同，不取件不读。"""
    from activity import file_fetch
    from bll.erp_api import account

    page = orders_page
    _erp_on(monkeypatch)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    oid, (a,) = _folder(page, NAME_A)
    conn = db.connect()
    try:
        erp_entry.save(conn, oid, {"items": [{"glass_no": "A"}], "source_file": NAME_A}, file_id=a)
        erp_entry.mark_done(conn, oid, "JX261212902", {"djno": "JX261212902", "approved": False}, file_id=a)
    finally:
        conn.close()
    _enter(page, oid)
    monkeypatch.setattr(file_fetch, "fetch_then", lambda *a, **k: pytest.fail("接着审核不用取那份合同"))
    page.push_folder_to_erp()
    flow = page.erp_flow()
    assert flow.last_approve is not None and flow.last_numbered is None
    assert flow._approve_args[-1] == a                                       # noqa: SLF001 - 记在这一份上
