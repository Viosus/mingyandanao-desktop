"""「已制合同」里几份一起录进 ERP：合成一张录、各录一张（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是
不合理的，有时需要录入多份」；拍板「两样都要，挑几份时人定」）。

钉的是：
- 读：合成一张录的那几份宽松地读（合同那一份只有抬头、明细那一份只有逐片也收下，`read_final(partial=True)`），
  合起来（`merge_parts`）——逐片照先后接、同一份内容的两种写法只算一份、表头几份写得不一样的空着交给人挑、合计算得出才写；
  合起来再核内容全不全（`merged_problems`）。
- 记账（`bll/erp_entry`）：合成的那一张记在第一份那一行、`final_ids` 记全这几份；别的几份自己那一行没号的删掉；
  有了号以后那几份都算它的（录到哪儿、号都照它），**只许同样那几份接着录**（单独录其中一份、换几份合都不录）；
  只一份单独录到一半的可以合进几份接着录那一张（那一份排第一）；ERP 里删了那一张，几份都退回能录。
- 录：合成的那一张在假 ERP 里录成一张、文件夹上一个号；各录一张一份录成了接着下一份（`ErpPushFlow.queue`）。
- 资源页：挑的那一扇能勾几份、两颗键；文件夹那一行、右键、明言AI 都能几份一起录。
假 ERP（`tests/erp_fake.py`）、临时库，零联网；后台活同步跑（`upload_tasks.SYNC`）。
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton  # noqa: E402

from bll import erp_entry  # noqa: E402
from bll.erp_api import from_contract  # noqa: E402
from bll.erp_api import session as erp_session  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402

_app = QApplication.instance() or QApplication([])

NAME_A, NAME_B, NAME_C = "加工承揽合同.docx", "明细一.xlsx", "明细二.xlsx"
CUSTOMER = "嘉林建设集团有限公司"
HEAD = {"status": "pending", "layout": "contract", "customer": CUSTOMER, "customer_no": "", "project_name": "尊御府",
        "salesman": "", "order_date": "2026年11月18日", "delivery_date": "2026-11-25", "delivery_mode": "乙方送货",
        "requirements": ["磨边：精磨四边；"], "items": [], "contract_extras": [],
        "total_qty": "3", "total_area": "", "total_amount": "600", "deposit": "", "balance": ""}


def _items(*nos, price="120") -> list[dict]:
    return [{"glass_no": no, "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1",
             "area_m2": "2", "unit_price": price, "amount": "240"} for no in nos]


def _part(name: str, **more) -> tuple[str, dict]:
    base = {"status": "pending", "layout": "contract", "source_file": name, "customer": "", "project_name": "",
            "order_date": "", "delivery_date": "", "delivery_mode": "", "requirements": [], "items": [],
            "contract_extras": [], "total_qty": "", "total_area": "", "total_amount": "", "deposit": "", "balance": ""}
    base.update(copy.deepcopy(more))
    return name, base


# ---------------------------------------------------------------- 读：宽松地读、合起来


def test_a_header_only_contract_is_kept_when_reading_one_part_of_several():
    doc = SimpleNamespace(ok=True, notes=[], pieces=[], head={"customer": CUSTOMER, "project_name": "尊御府"},
                          extras=[], totals={}, requirements=["磨边"], guessed=[])
    draft, why = from_contract._draft_of(doc, NAME_A)                         # noqa: SLF001
    assert draft is None and "没读出逐片明细" in why, "单份录照旧：没有逐片不录"
    draft, why = from_contract._draft_of(doc, NAME_A, partial=True)           # noqa: SLF001
    assert why == "" and draft["customer"] == CUSTOMER and draft["items"] == []
    empty = SimpleNamespace(ok=True, notes=[], pieces=[], head={}, extras=[], totals={}, requirements=[], guessed=[])
    draft, why = from_contract._draft_of(empty, NAME_A, partial=True)         # noqa: SLF001
    assert draft is None and why, "抬头、逐片一样都没读出：照旧说原因"


def test_a_contract_and_its_detail_lists_merge_into_one_draft():
    merged = from_contract.merge_parts([
        _part(NAME_A, customer=CUSTOMER, project_name="尊御府", order_date="2026年11月18日",
              requirements=["磨边：精磨四边；"], total_amount="960"),
        _part(NAME_B, items=_items("A-1", "A-2"), order_date="2026-11-18", requirements=["磨边：精磨四边；", "钢化"],
              total_qty="2", total_area="4"),
        _part(NAME_C, items=_items("B-1"), total_qty="1", contract_extras=[{"name": "打孔", "qty": "4"}]),
    ])
    draft = merged.draft
    assert merged.conflicts == [], "同一天两种写法不算对不上"
    assert draft["customer"] == CUSTOMER and draft["project_name"] == "尊御府"
    assert [r["glass_no"] for r in draft["items"]] == ["A-1", "A-2", "B-1"]
    assert {r["sheet"] for r in draft["items"]} == {NAME_B, NAME_C}, "两份以上有逐片：记上是哪一份（按工作表分得回去）"
    assert draft["requirements"] == ["磨边：精磨四边；", "钢化"]
    assert draft["contract_extras"] == [{"name": "打孔", "qty": "4"}]
    assert draft["total_qty"] == "3", "有逐片的两份都印着：加起来"
    assert draft["total_amount"] == "960", "有逐片的几份都没印：照只有抬头的那一份（合同上印的整单合计）"
    assert draft["total_area"] == "", "有逐片的印了一份、没印一份：算不出就空着"
    assert draft["source_files"] == [NAME_A, NAME_B, NAME_C] and draft["source_file"] == "、".join(
        [NAME_A, NAME_B, NAME_C])
    assert from_contract.merged_problems(draft) == []


def test_a_total_printed_only_on_the_contract_is_used_when_no_detail_list_prints_one():
    merged = from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER, total_amount="960"),
                                        _part(NAME_B, items=_items("A-1"))])
    assert merged.draft["total_amount"] == "960"
    assert "sheet" not in merged.draft["items"][0], "只一份有逐片：不另记是哪一份"


def test_the_same_content_written_twice_counts_once():
    merged = from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER, items=_items("A-1", "A-2"), total_qty="2"),
                                        _part(NAME_B, items=_items("A-2", "A-1"), total_qty="2")])
    assert [r["glass_no"] for r in merged.draft["items"]] == ["A-1", "A-2"]
    assert merged.draft["total_qty"] == "2"


def test_heads_written_differently_are_left_blank_and_handed_to_a_person():
    merged = from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER, items=_items("A-1")),
                                        _part(NAME_B, customer="嘉林建设", items=_items("B-1")),
                                        _part(NAME_C, customer="嘉林建设集团有限公司 ", items=_items("C-1"))])
    assert merged.draft["customer"] == ""
    assert merged.conflicts == [("customer", "需方", [(CUSTOMER, [NAME_A, NAME_C]), ("嘉林建设", [NAME_B])])]
    assert from_contract.merged_problems(merged.draft) == ["没读出需方"]
    merged.draft["customer"] = "嘉林建设"                                       # 人挑了一个
    assert from_contract.merged_problems(merged.draft) == []


def test_what_is_still_missing_after_merging_is_said():
    merged = from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER), _part(NAME_B, customer=CUSTOMER)])
    assert from_contract.merged_problems(merged.draft) == ["没读出逐片明细"]
    rows = _items("A-1")
    rows[0]["width_mm"] = ""
    merged = from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER), _part(NAME_B, items=rows)])
    assert from_contract.merged_problems(merged.draft) == ["第 1 行没写宽"]
    assert from_contract.content_said("A、B", ["第 1 行没写宽"]) == "「A、B」缺：第 1 行没写宽，没有录进 ERP。"


def test_the_question_for_a_head_written_differently():
    assert erp_text.head_pick_question("需方") == "需方用哪一个？"
    assert erp_text.head_pick_option("嘉林建设", [NAME_A, NAME_B]) == f"嘉林建设（{NAME_A}、{NAME_B}）"


# ---------------------------------------------------------------- 记账：一张记几份


def _folder(*names):
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer=CUSTOMER, project_name="尊御府")
    return conn, int(oid), [add_file(conn, oid, n, doc_kind="contract_final") for n in names]


def _keys(conn, oid) -> set:
    return {r["form_key"] for r in conn.execute(
        "SELECT form_key FROM form_drafts WHERE order_id = ? AND SUBSTR(form_key, 1, 9) = 'erp-entry'", (oid,))}


def _merged_draft(*names) -> dict:
    return from_contract.merge_parts([_part(NAME_A, customer=CUSTOMER, project_name="尊御府", order_date="2026-11-18",
                                            delivery_date="2026-11-25", delivery_mode="乙方送货"),
                                      _part(NAME_B, items=_items("A-1", "A-2"))]).draft


def test_a_merged_entry_is_one_row_that_speaks_for_all_of_its_files():
    conn, oid, (a, b, c) = _folder(NAME_A, NAME_B, NAME_C)
    erp_entry.save(conn, oid, {"items": _items("B-1"), "source_file": NAME_B}, file_id=b)    # 先单独读过 B、没录
    assert erp_entry.file_key(b) in _keys(conn, oid) or "erp-entry" in _keys(conn, oid)
    erp_entry.save(conn, oid, _merged_draft(), file_id=a, members=[a, b])
    assert _keys(conn, oid) == {"erp-entry"}, "B 自己那一行（没号）被这一张替掉"
    saved = erp_entry.load(conn, oid, file_id=a)
    assert saved["final_id"] == a and saved["final_ids"] == [a, b]
    assert erp_entry.members_of(saved) == [a, b]
    # 还没号：B 不算它的（照样能单独录、能另合）
    assert erp_entry.plan_group(conn, oid, [b]) == ([b], "")
    erp_entry.set_erp_state(conn, oid, {"djno": "JX261214001", "djid": 7, "step": "header"}, file_id=a)
    states = erp_entry.file_states(conn, oid)
    assert states[b]["status"] == "filled" and states[b]["numbers"] == ["JX261214001"] and states[b]["with"] == [a]
    assert states[a]["with"] == [b] and states[c]["status"] == "" and states[c]["with"] == []
    # 有了号：只许同样那几份接着录
    said = f"「{NAME_B}」和「{NAME_A}」合成一张录到一半（JX261214001），没有录进 ERP。"
    assert erp_entry.plan_group(conn, oid, [b]) == ([b], said)
    with pytest.raises(ValueError, match="合成一张录到一半"):
        erp_entry.save(conn, oid, {"items": _items("B-1"), "source_file": NAME_B}, file_id=b)
    assert erp_entry.plan_group(conn, oid, [a])[1] == (
        f"「{NAME_A}」和「{NAME_B}」合成一张录到一半（JX261214001），没有录进 ERP。")
    assert "合成一张录到一半" in erp_entry.plan_group(conn, oid, [a, c])[1]
    assert erp_entry.plan_group(conn, oid, [b, a]) == ([a, b], ""), "同样那几份照那一次的先后接着录"
    erp_entry.save(conn, oid, _merged_draft(), file_id=a, members=[a, b])
    assert erp_entry.load(conn, oid, file_id=b)["erp_state"]["djno"] == "JX261214001", "再存一次号照留"
    # 录完：几份都录完了，号只写一次
    erp_entry.mark_done(conn, oid, "JX261214001", {"djno": "JX261214001"}, file_id=a)
    assert order_ops.order_numbers(conn, oid) == ["JX261214001"]
    rows = erp_entry.attach_states(conn, oid, [{"id": a}, {"id": b}, {"id": c}])
    assert [r["erp_status"] for r in rows] == ["done", "done", ""]
    assert erp_entry.finals_left(rows, order_ops.order_numbers(conn, oid)) == 1
    assert erp_entry.unaccounted_numbers(conn, oid) == []
    assert erp_entry.plan_group(conn, oid, [b])[1] == (
        f"「{NAME_B}」已经和「{NAME_A}」合成一张录进 ERP 了（JX261214001），没有再录。")
    listed = erp_entry.list_entries(conn, statuses=("done",))
    assert [e["file_ids"] for e in listed] == [[a, b]]


def test_one_file_half_entered_on_its_own_can_take_more_files_into_that_same_order():
    conn, oid, (a, b, c) = _folder(NAME_A, NAME_B, NAME_C)
    erp_entry.save(conn, oid, {"items": _items("B-1"), "source_file": NAME_B}, file_id=b)
    erp_entry.set_erp_state(conn, oid, {"djno": "JX261214002", "djid": 8}, file_id=b)
    assert erp_entry.plan_group(conn, oid, [a, b]) == ([b, a], ""), "单独录到一半的那一份排第一：接着录那一张"
    with pytest.raises(ValueError, match="单独录到一半"):
        erp_entry.save(conn, oid, _merged_draft(), file_id=a, members=[a, b])      # 不照那个先后存：拦下
    erp_entry.save(conn, oid, _merged_draft(), file_id=b, members=[b, a])
    saved = erp_entry.load(conn, oid, file_id=a)
    assert saved["final_ids"] == [b, a] and saved["status"] == "filled" and saved["erp_state"]["djno"] == "JX261214002"
    # 两份各自单独录到一半：不合
    erp_entry.save(conn, oid, {"items": _items("C-1"), "source_file": NAME_C}, file_id=c)
    erp_entry.set_erp_state(conn, oid, {"djno": "JX261214003", "djid": 9}, file_id=c)
    assert "合成一张录到一半" in erp_entry.plan_group(conn, oid, [a, b, c])[1]
    assert erp_entry.plan_group(conn, oid, [c, a])[1].startswith(f"「{NAME_A}」和")


def test_a_file_entered_on_its_own_is_not_merged_into_another_order():
    conn, oid, (a, b) = _folder(NAME_A, NAME_B)
    erp_entry.save(conn, oid, {"items": _items("B-1"), "source_file": NAME_B}, file_id=b)
    erp_entry.mark_done(conn, oid, "JX261214004", {"djno": "JX261214004"}, file_id=b)
    assert erp_entry.plan_group(conn, oid, [a, b])[1] == erp_entry.pushed_said(NAME_B, ["JX261214004"])
    assert erp_entry.plan_group(conn, oid, [b]) == ([b], ""), "单独录完的单独再点：照旧由录的那一串说已经录过"


def test_a_file_outside_the_final_contracts_stops_the_whole_group():
    conn, oid, (a,) = _folder(NAME_A)
    other = add_file(conn, oid, "客户料单.xlsx")
    assert erp_entry.plan_group(conn, oid, [a, other])[1] == erp_text.NOT_FINAL
    assert erp_entry.plan_group(conn, oid, [])[1] == erp_text.NOT_FINAL


def test_when_erp_drops_the_merged_order_every_file_can_be_entered_again():
    conn, oid, (a, b) = _folder(NAME_A, NAME_B)
    erp_entry.save(conn, oid, _merged_draft(), file_id=a, members=[a, b])
    erp_entry.mark_done(conn, oid, "JX261214005", {"djno": "JX261214005", "djid": 11}, file_id=a)
    key = erp_entry.key_of(conn, oid, b)
    assert key == erp_entry.key_of(conn, oid, a)
    assert erp_entry.forget_numbers(conn, oid, key, ["JX261214005"]) == ["JX261214005"]
    states = erp_entry.file_states(conn, oid)
    assert states[a]["status"] == "pending" and states[b]["status"] == "" and states[b]["with"] == []
    assert erp_entry.plan_group(conn, oid, [b]) == ([b], "")


# ---------------------------------------------------------------- 录：假 ERP 上走一遍


PROF = {"name": "某厂", "erp": {
    "url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
    "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01", "MinMJ": 0.5},
    "contract_defaults": {"DJType": "内销"}, "contract_required": True, "approve_until": "2"}}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    erp = FakeErp()
    erp.add_contract("S2611010003", "01169", CUSTOMER,
                     [contract_line(15001, "S2611010003", 186, "6mm白玻", 120)], project=("002620", "尊御府"))
    import bll.company
    import bll.erp_web
    from bll.erp_api import account

    db_path = str(tmp_path / "merge.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(bll.company, "profile", lambda *a, **k: PROF)
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    monkeypatch.setattr(account, "saved", lambda host, account=None: "2026017")
    monkeypatch.setattr(erp_session, "open_session",
                        lambda **k: erp_session.ErpSession(URL, "2026017", "pw", transport=erp.transport()))
    return erp


class _Page:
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
    return ErpPushFlow(_Page(), said.append), said


def _db_folder(*names):
    conn = db.connect()
    try:
        oid, _ = order_ops.create_order(conn, customer=CUSTOMER, project_name="尊御府")
        return int(oid), [add_file(conn, oid, n, doc_kind="contract_final") for n in names]
    finally:
        conn.close()


def _single(name: str, *nos) -> dict:
    return dict(copy.deepcopy(HEAD), source_file=name, order_date="2026-11-18", items=_items(*nos))


def test_merged_files_go_into_erp_as_one_order(fake):
    flow, said = _flow()
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    draft = _merged_draft()
    draft["final_ids"] = [a, b]
    flow.start(oid, draft, final_id=a)
    dlg = flow.last_dialog
    assert dlg is not None, said
    flow.go(dlg.plan())
    assert said[-1].startswith("已录进 ERP：JX") and "2 行" in said[-1], said[-1]
    assert len(fake.headers_posted) == 1, "几份合成一张：ERP 里一张单"
    conn = db.connect()
    try:
        nos = order_ops.order_numbers(conn, oid)
        states = erp_entry.file_states(conn, oid)
    finally:
        conn.close()
    assert len(nos) == 1 and states[a]["numbers"] == states[b]["numbers"] == nos
    assert states[a]["status"] == states[b]["status"] == "done"
    # 单独再录其中一份：读 ERP 之前就停
    flow.last_dialog = None
    flow.start(oid, _single(NAME_B, "B-1"), final_id=b)
    assert flow.last_dialog is None and said[-1] == erp_entry.pushed_said(NAME_B, nos)


def test_a_file_moved_out_while_the_window_was_open_stops_the_merged_entry(fake):
    flow, said = _flow()
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    draft = _merged_draft()
    draft["final_ids"] = [a, b]
    flow.start(oid, draft, final_id=a)
    dlg = flow.last_dialog
    conn = db.connect()
    try:
        conn.execute("UPDATE files SET doc_kind = '' WHERE id = ?", (b,))
        conn.commit()
    finally:
        conn.close()
    flow.go(dlg.plan())
    assert said[-1] == erp_text.NOT_FINAL and fake.headers_posted == []


def test_each_one_goes_on_to_the_next_after_the_first_is_entered(fake):
    flow, said = _flow()
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    started = []

    def start_b():
        started.append(b)
        flow.start(oid, _single(NAME_B, "B-1"), final_id=b)
        return "正在读 ERP"

    flow.queue([a], [([b], start_b)])
    flow.start(oid, _single(NAME_A, "A-1"), final_id=a)
    first = flow.last_dialog
    flow.last_dialog = None
    flow.go(first.plan())
    assert started == [b], "A 录成了：接着起 B"
    assert said[-1].startswith("已录进 ERP：JX") and said[-1].endswith("正在读 ERP"), "录成那一句没被盖掉"
    second = flow.last_dialog
    assert second is not None
    flow.go(second.plan())
    conn = db.connect()
    try:
        nos = order_ops.order_numbers(conn, oid)
    finally:
        conn.close()
    assert len(nos) == 2 and len(fake.headers_posted) == 2


def test_each_one_stops_when_one_is_not_entered_and_ignores_pushes_it_did_not_start():
    from activity.erp_push_flow import ErpPushFlow

    flow = ErpPushFlow(_Page(), lambda _t: None)
    ran = []
    flow.queue([1, 2], [([3], lambda: ran.append(3) or "")])
    assert flow._advance(9, True) == "" and ran == []                          # noqa: SLF001 - 人另点的那一份
    assert flow._advance(2, False) == "" and ran == []                         # noqa: SLF001 - 没录成：不往下
    assert flow._advance(1, True) == "" and ran == [], "排着的已经清掉"         # noqa: SLF001
    flow.queue(1, [])
    assert flow._advance(1, True) == ""                                        # noqa: SLF001


# ---------------------------------------------------------------- 资源页与挑的那一扇


def test_the_picker_checks_several_and_says_how_to_enter_them():
    from ui.widgets.erp_finals_dialog import EACH, MERGE, ErpFinalsDialog

    dlg = ErpFinalsDialog(["已制合同：甲", "已制合同：乙", "已制合同：丙"])
    box = dlg.findChild(QListWidget, "erpFinalsList")
    merge = dlg.findChild(QPushButton, "erpFinalsMerge")
    each = dlg.findChild(QPushButton, "erpFinalsEach")
    assert dlg.picked() == [] and not merge.isEnabled() and not each.isEnabled(), "一个都不预选"
    box.item(0).setCheckState(Qt.CheckState.Checked)
    assert each.isEnabled() and not merge.isEnabled()
    box.item(2).setCheckState(Qt.CheckState.Checked)
    assert merge.isEnabled()
    merge.click()
    assert dlg.result() == 1 and dlg.mode() == MERGE and dlg.picked() == [0, 2]
    dlg.deleteLater()
    dlg = ErpFinalsDialog(["已制合同：甲", "已制合同：乙"], checked=range(2))
    assert dlg.picked() == [0, 1]
    dlg.findChild(QPushButton, "erpFinalsEach").click()
    assert dlg.mode() == EACH
    dlg.deleteLater()
    dlg = ErpFinalsDialog(["已制合同：甲"])
    dlg.findChild(QPushButton, "erpFinalsCancel").click()
    assert dlg.result() == 0 and dlg.mode() == ""
    dlg.deleteLater()


def _erp_on(monkeypatch) -> None:
    import bll.erp_web

    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: "https://erp.example.invalid/")


@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    from activity import inbox_board

    db_path = str(tmp_path / "page.db")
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


def _enter(page, oid) -> None:
    page.refresh()
    page.enter_folder(oid)
    for _ in range(6):
        _app.processEvents()


def test_the_folder_button_merges_the_files_picked(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b, c) = _db_folder(NAME_A, NAME_B, NAME_C)
    _enter(page, oid)
    asked, merged = [], []
    monkeypatch.setattr(page, "_ask_erp_sources", lambda labels, checked=(): asked.append(labels) or ([0, 2], "merge"))
    monkeypatch.setattr(page, "_erp_push_merged", lambda rows: merged.append([r["id"] for r in rows]) or "取回来读")
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pytest.fail("合成一张：不一份一份录"))
    assert page.push_folder_to_erp() == "取回来读"
    assert len(asked[0]) == 3 and merged == [[c, a]], "新放的在前（同「已制合同」那张表）"


def test_the_folder_button_enters_each_one_in_turn(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    _enter(page, oid)
    pushed = []
    monkeypatch.setattr(page, "_ask_erp_sources", lambda labels, checked=(): ([0, 1], "each"))
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append([r["id"] for r in rows]) or "取回来读")
    assert page.push_folder_to_erp() == "取回来读"
    assert pushed == [[b]]
    assert page.erp_flow()._advance(b, True) == "取回来读" and pushed == [[b], [a]]     # noqa: SLF001


def test_files_entered_together_are_listed_as_one(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b, c) = _db_folder(NAME_A, NAME_B, NAME_C)
    conn = db.connect()
    try:
        erp_entry.save(conn, oid, _merged_draft(), file_id=a, members=[a, b])
        erp_entry.set_erp_state(conn, oid, {"djno": "JX261214006", "djid": 12}, file_id=a)
    finally:
        conn.close()
    _enter(page, oid)
    asked = []
    monkeypatch.setattr(page, "_ask_erp_sources", lambda labels, checked=(): asked.append(labels) or None)
    assert page.push_folder_to_erp() == erp_text.NOT_PICKED
    assert sorted(asked[0]) == sorted([erp_text.final_label(NAME_C), erp_text.final_label(f"{NAME_B}、{NAME_A}")])


def test_right_click_on_several_asks_with_them_checked(orders_page, monkeypatch):
    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    _enter(page, oid)
    seen = []
    monkeypatch.setattr(page, "_ask_erp_sources",
                        lambda labels, checked=(): seen.append((labels, list(checked))) or None)
    assert page.push_finals_to_erp([{"id": a, "name": NAME_A}, {"id": b, "name": NAME_B}]) == erp_text.NOT_PICKED
    assert seen == [([erp_text.final_label(NAME_A), erp_text.final_label(NAME_B)], [0, 1])]


def test_merging_reads_every_file_asks_about_heads_written_differently_and_starts_one_entry(orders_page, monkeypatch):
    from bll.store import blobs

    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    _enter(page, oid)
    names = {a: NAME_A, b: NAME_B}
    parts = {NAME_A: _part(NAME_A, customer=CUSTOMER, project_name="尊御府")[1],
             NAME_B: _part(NAME_B, customer="嘉林建设", items=_items("A-1", "A-2"))[1]}
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (f"/云端/{names[int(row['id'])]}", ""))
    monkeypatch.setattr(from_contract, "read_final",
                        lambda path, name="", **k: from_contract.FinalRead(dict(parts[name]) if k.get("partial") else None,
                                                                            "" if k.get("partial") else "要宽松地读"))
    asked, started = [], []
    monkeypatch.setattr(page, "_ask_head_pick", lambda label, options: asked.append((label, options)) or "嘉林建设")
    monkeypatch.setattr(page.erp_flow(), "start", lambda oid_, draft, **k: started.append((oid_, draft, k)))
    assert page._erp_push_merged([{"id": a, "name": NAME_A}, {"id": b, "name": NAME_B}]) == ""   # noqa: SLF001
    assert asked == [("需方", [(CUSTOMER, [NAME_A]), ("嘉林建设", [NAME_B])])]
    (got_oid, draft, kw), = started
    assert got_oid == oid and kw == {"final_id": a, "numbered_ok": False}
    assert draft["final_ids"] == [a, b] and draft["customer"] == "嘉林建设" and len(draft["items"]) == 2
    # 表头那一问取消：不录
    started.clear()
    monkeypatch.setattr(page, "_ask_head_pick", lambda label, options: None)
    assert page._erp_push_merged([{"id": a, "name": NAME_A}, {"id": b, "name": NAME_B}]) == erp_text.NOT_PICKED  # noqa: SLF001
    assert started == []
    # 合起来内容不全：照实说、不录
    parts[NAME_B] = _part(NAME_B, customer=CUSTOMER)[1]
    said = page._erp_push_merged([{"id": a, "name": NAME_A}, {"id": b, "name": NAME_B}])        # noqa: SLF001
    assert said == f"「{NAME_A}、{NAME_B}」缺：没读出逐片明细，没有录进 ERP。" and started == []


def test_the_ai_names_several_files_and_says_how(orders_page, monkeypatch):
    from activity import ui_actions

    page = orders_page
    _erp_on(monkeypatch)
    oid, (a, b) = _db_folder(NAME_A, NAME_B)
    _enter(page, oid)
    merged, pushed = [], []
    monkeypatch.setattr(page, "_erp_push_merged", lambda rows: merged.append([r["id"] for r in rows]) or "")
    monkeypatch.setattr(page, "_erp_push_final", lambda rows: pushed.append([r["id"] for r in rows]) or "")
    assert page.erp_push_order(oid, file_ids=[a, b]) == "没有录进 ERP：点名了几份，没说合成一张录还是各录一张"
    assert merged == pushed == []
    page.erp_push_order(oid, file_ids=[a, b], merge=True)
    assert merged == [[a, b]]
    page.erp_push_order(oid, file_ids=[a, b], merge=False)
    assert pushed == [[a]] and page.erp_flow()._queue                          # noqa: SLF001 - B 排着
    assert "（#999）" in page.erp_push_order(oid, file_ids=[a, 999], merge=True)
    assert "合成一张录还是各录一张" in page.erp_push_order(oid)
    assert ui_actions.resolve("erp_push", {"order_id": oid, "file_ids": [a, str(b)], "merge": True}) == (
        "orders", {"order_id": oid, "focus": "erp_push", "file_ids": [a, b], "merge": True}, "")


# ---------------------------------------------------------------- 真文件：合同一份只有抬头、明细另一份


def _xlsx(path: Path, rows) -> str:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "合同"
    for row in rows:
        ws.append(list(row))
    wb.save(str(path))
    return str(path)


def test_real_files_a_header_only_contract_and_a_detail_list_read_and_merge(tmp_path):
    head = _xlsx(tmp_path / "合同.xlsx", [["华北某某玻璃加工合同"],
                                         ["购货单位：华北幕墙工程有限公司", "", "签订日期：2026-12-01"],
                                         ["付款方式：款到发货"]])
    rows = _xlsx(tmp_path / "明细.xlsx", [["序号", "玻璃名称", "规格(宽×高)", "块数", "面积(㎡)", "单价(元/㎡)", "金额(元)"],
                                         [1, "6mm超白钢化", "1200×800", 2, 1.92, 150, 288],
                                         [2, "8mm超白钢化", "1500×1000", 3, 4.5, 180, 810]])
    alone_head = from_contract.read_final(head, "合同.xlsx")
    alone_rows = from_contract.read_final(rows, "明细.xlsx")
    assert alone_head.draft is None and alone_rows.draft is None, "单份录照旧：缺逐片 / 缺需方都不录"
    got_head = from_contract.read_final(head, "合同.xlsx", partial=True)
    got_rows = from_contract.read_final(rows, "明细.xlsx", partial=True)
    assert got_head.draft is not None, got_head.why
    assert got_rows.draft is not None, got_rows.why
    merged = from_contract.merge_parts([("合同.xlsx", got_head.draft), ("明细.xlsx", got_rows.draft)])
    assert merged.conflicts == []
    draft = merged.draft
    assert "华北幕墙工程有限公司" in draft["customer"]
    assert [(r["product_config"], r["qty"]) for r in draft["items"]] == [("6mm超白钢化", "2"), ("8mm超白钢化", "3")]
    assert from_contract.merged_problems(draft) == []
