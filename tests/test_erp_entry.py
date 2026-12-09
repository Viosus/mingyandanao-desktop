"""待录入单（2026-10-24 起；2026-12-09 插件弃用之后只剩资源页直连录 ERP 那一路在存、在记进度）。
整理页给 ERP 助手插件存待录入单那一路（右键「录入 ERP…」与那颗键）12-09 删了，这里不再测它。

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


# 资源页「录进 ERP」读已制合同交来的那种草稿（`from_contract` 的形状，只摆这里用得到的几格）
DRAFT = {"status": "pending", "layout": "contract", "source_file": "合同.xlsx", "customer": "山东冠鲁玻璃",
         "project_name": "歇甲庄村 A 地块", "customer_no": "C0012",
         "items": [{"glass_no": "BL-503", "qty": "2"}, {"glass_no": "BL-504", "qty": ""}]}


def test_save_lists_and_replaces_one_entry_per_order():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁玻璃", project_name="A 地块")
    create_customer(conn, "山东冠鲁玻璃")
    conn.execute("UPDATE customers SET customer_no = ? WHERE name = ?", ("C0012", "山东冠鲁玻璃"))   # ERP 客户编号是来源系统的事实，只有导入 / 同步写
    conn.commit()
    assert erp_entry.customer_no_for(conn, "山东冠鲁玻璃") == "C0012"
    assert erp_entry.customer_no_for(conn, "没这家") == ""
    draft = dict(DRAFT)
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
    # 录完的（status 写成 done）缺省不列、按 statuses 列得到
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


def test_an_order_that_already_has_an_order_number_is_not_queued_again():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="冠鲁", project_name="A 地块", order_no="JX260907007")
    with pytest.raises(ValueError, match="已经有订单号 JX260907007"):
        erp_entry.save(conn, oid, dict(DRAFT))
    assert erp_entry.list_entries(conn) == []


def test_landing_a_planned_document_really_reaches_the_right_click(page, monkeypatch, tmp_path):
    """真走 `_render_planned` → `_add_product`：「转出来的文件」那一行记着的是人在缺漏确认窗里补过的那一份（final_data），
    不是填表那一刻的（「存进文件夹」新建文件夹时预填客户与交期读它）。右键里不再有「录入 ERP…」（2026-12-09 插件弃用）。"""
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
    assert not [a for a in menu.actions() if a.text() == "录入 ERP…"]
    # 只认这一次落的那一份：别的路径摆进来不带 erp
    page._add_product(str(tmp_path / "别的.pdf"), "PDF")                          # noqa: SLF001
    assert page._product_rows[0]["erp"] is None                                  # noqa: SLF001
