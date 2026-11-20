"""待录入单（2026-10-24）：整理页转出合同 / 订单之后「录入 ERP…」存成一条、插件那边列出来录进 ERP。

拍板：录入 ERP 从电脑版转出合同后发起；录完 JX 号写回这一单的 `order_no`。2026-11-02 起插件自动录（扩展 1.4.0
的 erp.order.*：填表头、加明细、点保存、认出 JX），10-24 那句「插件先只填、人在 ERP 里点保存」作废。
这里锁电脑版这一半：草稿的形状（一个数不编、数字不拖「.0」、带面积与附加计费合计）、确认窗回显原值、
存进 form_drafts 一单一条、已经有订单号的单不存、整理页右键那条路**真从落文件走到右键**（10-24 那版恒灰，测试手搓行盖住了）。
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
from bll.store import db, order_ops  # noqa: E402
from bll.store.customers import create_customer  # noqa: E402

DATA = {
    "customer": "山东冠鲁玻璃", "project_name": "歇甲庄村 A 地块", "order_date": "2026 年 08月 14日",
    "delivery_date": "", "requirements": "精磨四边。\n钢化：打CCC标+代码。\n\n裸片，自提。",
    "items": [
        {"glass_no": "BL-503", "product_config": "6mm超白钢化", "width_mm": "1200", "height_mm": "2400", "qty": 2,
         "unit_price": "370", "amount": "2131.2"},
        {"glass_no": "BL-504", "product_config": "6mm超白钢化", "width_mm": "", "height_mm": "", "qty": "", "unit_price": "", "amount": ""},
        "不是一行", {"glass_no": "", "product_config": "", "width_mm": "", "height_mm": "", "qty": ""},
    ],
}


# ---------------------------------------------------------------- 草稿的形状

def test_draft_takes_values_as_they_are_and_invents_nothing():
    draft = erp_entry.draft_from_form(DATA, layout_key="contract", source_file="合同.xlsx", customer_no="C0012")
    assert draft["status"] == "pending" and draft["layout"] == "contract" and draft["source_file"] == "合同.xlsx"
    assert draft["customer"] == "山东冠鲁玻璃" and draft["customer_no"] == "C0012"
    assert draft["delivery_date"] == "" and draft["salesman"] == ""          # 缺的空着，不补
    assert draft["requirements"] == ["精磨四边。", "钢化：打CCC标+代码。", "裸片，自提。"]
    # 不是字典的、整行空的不算一行；数字原样、不算面积金额
    assert [r["glass_no"] for r in draft["items"]] == ["BL-503", "BL-504"]
    assert draft["items"][0] == {"glass_no": "BL-503", "product_config": "6mm超白钢化", "width_mm": "1200",
                                 "height_mm": "2400", "qty": "2", "area_m2": "", "unit_price": "370", "amount": "2131.2"}
    assert set(draft["items"][1].keys()) == set(erp_entry.ITEM_KEYS)
    # data 里自带的客户编号压过另查来的
    assert erp_entry.draft_from_form({**DATA, "customer_no": "C9"}, layout_key="order", customer_no="C0012")["customer_no"] == "C9"


def test_summary_lines_echo_the_values_and_say_missing_plainly():
    draft = erp_entry.draft_from_form(DATA, layout_key="contract")
    lines = erp_entry.summary_lines(draft)
    assert lines[0] == "客户：山东冠鲁玻璃" and lines[1] == "客户编号：未提供" and lines[4] == "交货：未提供"
    assert "明细：2 行" in lines and any("BL-503" in x and "1200×2400" in x and "2 片" in x for x in lines)
    assert lines[-1] == "加工要求：3 条"
    many = erp_entry.draft_from_form({**DATA, "items": [dict(DATA["items"][0], glass_no=f"B-{i}") for i in range(7)]},
                                     layout_key="order")
    assert any("还有 4 行" in x for x in erp_entry.summary_lines(many))


# ---------------------------------------------------------------- 存进 form_drafts

def test_save_lists_and_replaces_one_entry_per_order():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁玻璃", project_name="A 地块")
    create_customer(conn, "山东冠鲁玻璃")
    conn.execute("UPDATE customers SET customer_no = ? WHERE name = ?", ("C0012", "山东冠鲁玻璃"))   # ERP 客户编号是来源系统的事实，只有导入 / 同步写
    conn.commit()
    assert erp_entry.customer_no_for(conn, "山东冠鲁玻璃") == "C0012"
    assert erp_entry.customer_no_for(conn, "没这家") == ""
    draft = erp_entry.draft_from_form(DATA, layout_key="contract", source_file="合同.xlsx",
                                      customer_no=erp_entry.customer_no_for(conn, "山东冠鲁玻璃"))
    did, said = erp_entry.save(conn, oid, draft)
    assert said.startswith("已存为待录入单：山东冠鲁玻璃 歇甲庄村 A 地块，2 行明细。") and "换成" not in said
    entries = erp_entry.list_entries(conn)
    assert [e["id"] for e in entries] == [did]
    e = entries[0]
    assert e["order_id"] == oid and e["status"] == "pending" and e["status_zh"] == "待录入"
    assert e["draft"]["customer_no"] == "C0012" and e["draft"]["saved_at"] and e["draft"]["saved_by"]
    assert erp_entry.status_of(conn, oid) == "pending"
    # 同一单再存：换掉原来那一份（还是一条），并说出来；录完的那几格不带过去
    did2, said2 = erp_entry.save(conn, oid, {**draft, "order_no": "JX260907007", "done_by": "x", "status": "done"})
    assert did2 == did and "换成这一份" in said2
    only = erp_entry.list_entries(conn)
    assert len(only) == 1 and only[0]["status"] == "pending" and "order_no" not in only[0]["draft"]
    # 录完的（插件那边把 status 写成 done）缺省不列、按 statuses 列得到
    conn.execute("UPDATE form_drafts SET values_json = ? WHERE id = ?",
                 ('{"status":"done","customer":"甲","order_no":"JX260907007"}', did))
    conn.commit()
    assert erp_entry.list_entries(conn) == []
    assert erp_entry.list_entries(conn, statuses=("done",))[0]["status_zh"] == "已录入"
    assert erp_entry.status_of(conn, oid) == "done"
    with pytest.raises(ValueError, match="没有当前单"):
        erp_entry.save(conn, None, draft)


def test_only_a_final_contract_of_this_order_may_be_recorded():
    """2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」——判据只此一处（`final_problem`）。"""
    from bll.widgets import erp_text
    from tests.inbox_builders import add_file

    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", project_name="一号楼")
    other, _ = order_ops.create_order(conn, customer="乙", project_name="二号楼")
    assert erp_entry.final_problem(conn, None, 1) == "没有当前单，没有录进 ERP。"
    assert erp_entry.final_problem(conn, oid, None) == erp_text.NO_FINAL
    converted = add_file(conn, oid, "转出来的合同.xlsx", doc_kind="converted")
    assert erp_entry.final_problem(conn, oid, converted) == erp_text.NO_FINAL, "转格式产物不算已制合同"
    first = add_file(conn, oid, "第一版.xlsx", doc_kind="contract_final")
    second = add_file(conn, oid, "改过的.xlsx", doc_kind="contract_final")
    stranger = add_file(conn, other, "乙的合同.xlsx", doc_kind="contract_final")
    assert erp_entry.final_contract_ids(conn, oid) == [second, first]
    assert erp_entry.final_problem(conn, oid, first) == "" and erp_entry.final_problem(conn, oid, str(second)) == ""
    for bad in (None, "", True, "x", converted, stranger):
        assert erp_entry.final_problem(conn, oid, bad) == erp_text.NOT_FINAL, bad
    conn.close()


def test_plugin_side_reads_the_same_keys():
    """插件的 `lib/erp_entries.js` 与这里要逐字同一个 form_key（两边各写一份，钉死）。"""
    js = Path(r"D:\ERP拓展\erp-assistant-cloud-server\lib\erp_entries.js")
    if not js.is_file():
        pytest.skip("插件源码不在这台机器上")
    text = js.read_text(encoding="utf-8")
    assert f'FORM_KEY = "{erp_entry.FORM_KEY}"' in text
    # 侧栏（2026-11-02）按这几个键摆明细、交给扩展；扩展认这三条能力
    app = js.parents[1] / "iframe-web" / "app.js"
    cap = js.parents[2] / "erp-assistant-extension" / "capability.js"
    if app.is_file() and cap.is_file():
        app_text, cap_text = app.read_text(encoding="utf-8"), cap.read_text(encoding="utf-8")
        for key in erp_entry.ITEM_KEYS:
            assert f"{key}:" in app_text, key
        for name in ("erp.order.prepare", "erp.order.create", "erp.order.status"):
            assert f'"{name}"' in cap_text and f'"{name}"' in app_text, name


# ---------------------------------------------------------------- 整理页那条路

@pytest.fixture
def page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    yield p
    p.close()
    p.deleteLater()


def _row(layout="contract"):
    return {"src_path": r"D:\x\合同.xlsx", "archive_path": "", "kind": "export", "doc_kind": "converted",
            "erp": {"layout": layout, "data": DATA}}


def test_products_menu_offers_erp_entry_only_for_contract_or_order(page):
    from PySide6.QtWidgets import QMenu

    for layout, enabled in (("contract", True), ("contract_flat", True), ("order", True), ("statement", False)):
        menu = QMenu()
        menu.anchor_row = _row(layout)
        page._product_menu_extra(menu, [menu.anchor_row])                       # noqa: SLF001
        act = next(a for a in menu.actions() if a.text() == "录入 ERP…")
        assert act.isEnabled() is enabled, layout
    menu = QMenu()
    menu.anchor_row = {"src_path": "x.txt"}                                      # 没经过填表的产物
    page._product_menu_extra(menu, [menu.anchor_row])                           # noqa: SLF001
    assert not next(a for a in menu.actions() if a.text() == "录入 ERP…").isEnabled()


def test_erp_entry_needs_a_current_order_and_saves_only_after_confirm(page):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    page.context_provider = lambda: {}
    page._erp_entry_for(_row())                                                   # noqa: SLF001
    assert page._hint.text() == "没有当前单，没有存待录入单。"                    # noqa: SLF001

    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁玻璃", project_name="A 地块")
    create_customer(conn, "山东冠鲁玻璃")
    conn.execute("UPDATE customers SET customer_no = ? WHERE name = ?", ("C0012", "山东冠鲁玻璃"))   # ERP 客户编号是来源系统的事实，只有导入 / 同步写
    conn.commit()
    conn.close()
    page.context_provider = lambda: {"order_id": oid, "customer": "山东冠鲁玻璃"}
    page._exec_dialogs = True                                                     # noqa: SLF001
    seen: list[str] = []

    def _press(accept: bool) -> None:
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            QTimer.singleShot(20, lambda: _press(accept))
            return
        from PySide6.QtWidgets import QLabel

        body = dlg.findChild(QLabel, "confirmBody")
        seen.append(body.text() if body is not None else "")
        dlg.accept() if accept else dlg.reject()

    QTimer.singleShot(0, lambda: _press(False))
    page._erp_entry_for(_row())                                                   # noqa: SLF001
    conn = db.connect()
    assert erp_entry.list_entries(conn) == []                                     # 取消 = 一个字不写
    assert page._hint.text() == "没有存待录入单。"                                # noqa: SLF001
    QTimer.singleShot(0, lambda: _press(True))
    page._erp_entry_for(_row())                                                   # noqa: SLF001
    entries = erp_entry.list_entries(conn)
    assert len(entries) == 1 and entries[0]["order_id"] == oid
    assert entries[0]["draft"]["customer_no"] == "C0012"                          # 客户编号从本机客户资料带
    assert entries[0]["draft"]["source_file"] == "合同.xlsx"
    assert page._hint.text().startswith("已存为待录入单：")                       # noqa: SLF001
    conn.close()
    body = seen[-1]
    assert "客户：山东冠鲁玻璃" in body and "明细：2 行" in body and "客户编号：C0012" in body


# ---------------------------------------------------------------- 2026-11-02 自动制单

def test_draft_carries_what_was_printed_numbers_without_float_noise_and_totals():
    data = {"customer": "冠鲁", "requirements": "精磨四边。",
            "items": [{"glass_no": "A1", "product_config": "6mm超白钢化", "width_mm": 1200.0, "height_mm": 2400.0,
                       "qty": 2.0, "area_m2": 5.760000000000001, "unit_price": 370.0, "amount": 2131.2}],
            "contract_extras": [{"name": "副框", "qty": 3.5, "unit": "米", "unit_price": 45.0, "amount": 157.5}, {}],
            "total_qty": 2, "total_area": 5.76, "total_amount": 2288.7, "deposit": None, "balance": None}
    values = {"salesman": "李经理", "delivery_mode": "甲方自提", "customer": "冠鲁"}
    draft = erp_entry.draft_from_form(data, layout_key="order", values=values, salesman="本机登录人")
    assert draft["items"][0] == {"glass_no": "A1", "product_config": "6mm超白钢化", "width_mm": "1200", "height_mm": "2400",
                                 "qty": "2", "area_m2": "5.76", "unit_price": "370", "amount": "2131.2"}
    assert draft["contract_extras"] == [{"name": "副框", "qty": "3.5", "unit": "米", "unit_price": "45", "amount": "157.5"}]
    assert (draft["total_qty"], draft["total_area"], draft["total_amount"], draft["deposit"]) == ("2", "5.76", "2288.7", "")
    assert draft["salesman"] == "李经理"                       # 单据上「业务经理」那一格压过本机登录人
    assert draft["delivery_mode"] == "甲方自提"
    lines = erp_entry.summary_lines(draft)
    assert "合计：2 片　5.76 ㎡　2288.7 元" in lines and "附加计费：1 行" in lines and lines[-1] == "加工要求：1 条"


def test_an_order_that_already_has_an_order_number_is_not_queued_again():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="冠鲁", project_name="A 地块", order_no="JX260907007")
    with pytest.raises(ValueError, match="已经有订单号 JX260907007"):
        erp_entry.save(conn, oid, erp_entry.draft_from_form(DATA, layout_key="contract"))
    assert erp_entry.list_entries(conn) == []


def test_landing_a_planned_document_really_reaches_the_right_click(page, monkeypatch, tmp_path):
    """10-24 那版：`_landing_plan` 只在 render_plan 期间设、finally 还原，`_add_product` 读到 None，「录入 ERP…」恒灰。
    这条真走 `_render_planned` → `_add_product`，并且待录入单要的是人在缺漏确认窗里补过的那一份（final_data），不是填表那一刻的。"""
    from PySide6.QtWidgets import QMenu

    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    out = tmp_path / "订单.xlsx"
    out.write_bytes(b"x")
    form = FormResult(data={**DATA, "customer": ""}, values={"salesman": ""}, ok=True)
    plan = any_export.DocPlan(kind="layout", layout_key="order", title="订单", form=form, ok=True)

    def fake_render(plan_, conn=None, filled=None, out_path=None):
        plan_.final_data = {**DATA, "customer": "人补的客户"}
        plan_.final_values = {"salesman": "李经理"}
        return str(out), "已出好"

    monkeypatch.setattr(any_export, "render_plan", fake_render)
    page._exec_dialogs = False                                                    # noqa: SLF001
    path, said, ok = page._render_planned(plan, "")                              # noqa: SLF001
    assert ok and path == str(out)
    page._add_product(path, "Excel（订单）", doc_kind="converted")               # noqa: SLF001
    row = page._product_rows[0]                                                  # noqa: SLF001
    assert row["erp"]["layout"] == "order"
    assert row["erp"]["data"]["customer"] == "人补的客户"
    assert row["erp"]["values"]["salesman"] == "李经理"
    menu = QMenu()
    menu.anchor_row = row
    page._product_menu_extra(menu, [row])                                         # noqa: SLF001
    acts = [a for a in menu.actions() if a.text() == "录入 ERP…"]
    if acts:                                                                       # 岗位收掉了这一项时不摆（另一条用例管）
        assert acts[0].isEnabled()
    # 只认这一次落的那一份：别的路径摆进来不带 erp
    page._add_product(str(tmp_path / "别的.pdf"), "PDF")                          # noqa: SLF001
    assert page._product_rows[0]["erp"] is None                                  # noqa: SLF001
