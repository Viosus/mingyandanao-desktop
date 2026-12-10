"""出单格式的标记（2026-12-03，单据格式自助管理一期第 3 步）：空白原件 → 带占位的模板。

零联网；模板是用例自己现造的一张「别家样子」的表（两行表头、组头、右边一整块加工要求、样例行、预印的 0、两种打勾格）。
`docs/` 里锦绣前程自己的空白原件在的话另跑一条对照：同一份数据，通用填写器与原有渲染器填出来的值要一样。
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from bll import exports_template as et
from bll.formats import template_mark as tm

ROOT = Path(__file__).resolve().parents[1]


def _blank() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "订货单"
    ws["A1"] = "某某玻璃有限公司订单"
    ws.merge_cells("A1:I1")
    ws["A2"] = "客户名称："
    ws.merge_cells("A2:D2")
    ws["E2"] = "订货日期：2026 年 月 日"
    ws["H2"] = "交货日期："
    ws["A3"], ws["B3"], ws["C3"] = "序号", "编号", "规    格"
    ws.merge_cells("A3:A4")
    ws.merge_cells("C3:D3")
    ws["C4"], ws["D4"] = "高度", "宽度W(mm)"
    ws["E3"], ws["F3"], ws["G3"], ws["H3"], ws["I3"] = "数量（块）", "平方米", "单价\n（元/㎡）", "金额（元）", "备注"
    ws["A5"] = "产品名称："
    ws.merge_cells("A5:H5")
    ws["I5"] = "加工要求：\n1、精磨四边。\n公司名称：某某玻璃有限公司\n开户行：某某银行"
    ws.merge_cells("I5:I9")
    for r in range(6, 10):                          # 上一单留下的样例行
        ws.cell(row=r, column=1, value=r - 5)
        ws.cell(row=r, column=6, value=1.5)
        ws.cell(row=r, column=8, value=300)
    ws["A10"], ws["E10"], ws["F10"], ws["H10"] = "合计", 0, 0, 0
    ws["A11"], ws["C11"], ws["D11"], ws["F11"], ws["H11"], ws["I11"] = "合计金额", 0, "预付订金", 0, "应付余额", 0
    ws.merge_cells("A11:B11")
    ws.merge_cells("D11:E11")
    ws["A12"] = "业务经理："
    ws["H12"] = "制单人：张三"
    ws["A13"] = "提货方式：代办运输（ ）  自提（√）"
    ws["A14"] = "□送货 □自提"
    ws["A15"] = "地  址："
    ws["A16"] = "TO：请核对规格、尺寸、数量等签字、盖章回传！"
    return wb


def _roundtrip(wb) -> Workbook:
    buf = io.BytesIO()
    wb.save(buf)
    return load_workbook(io.BytesIO(buf.getvalue()))


def test_the_program_sees_the_table_the_totals_the_block_and_the_labels():
    mp = tm.propose(_blank())
    t = mp.table
    assert (t.header_row, t.group_row, t.first_row, t.last_row, t.totals_row) == (4, 5, 6, 9, 10)
    assert t.columns == {1: "seq", 2: "glass_no", 3: "height", 4: "width", 5: "qty", 6: "area",
                         7: "unit_price", 8: "amount"}
    assert t.totals == {5: "total.qty", 6: "total.area", 8: "total.amount"}
    assert t.block[:3] == (5, 9, 9)                                   # 右边那一整块不是逐片的一列
    keys = {(s.cell, s.key, s.how) for s in mp.slots}
    assert {("E2", "order_date", "tail"), ("I2", "delivery_date", "cell"), ("I5", "requirements", "tail"),
            ("C11", "total.amount", "cell"), ("F11", "deposit", "cell"), ("I11", "balance", "cell"),
            ("H12", "preparer", "tail")} <= keys
    assert ("E2", "customer", "cell") not in keys                     # 客户名称右边那一格是下一个标签：写在标签那一格里
    assert ("A2", "customer", "tail") in keys
    assert any(s.key == "salesman" for s in mp.slots)
    ticks = {(s.how, s.key) for s in mp.slots if s.how in ("tick", "paren")}
    assert ticks == {("paren", "pickup_ship"), ("paren", "pickup_self"), ("tick", "pickup_ship"), ("tick", "pickup_self")}
    # 两边当事人都有的叫法（地址）交给模型；印好的一句话不碰
    assert [s.label for s in mp.unresolved] == ["地  址"]
    assert tm.problems(mp, "order") == []


def test_apply_writes_placeholders_clears_samples_and_keeps_printed_text():
    wb = _blank()
    mp = tm.propose(wb)
    tm.apply(wb, mp)
    wb = _roundtrip(wb)
    ws = wb.active
    row = [ws.cell(row=6, column=c).value for c in range(1, 9)]
    assert row == ["{{row.seq}}", "{{row.glass_no}}", "{{row.height}}", "{{row.width}}", "{{row.qty}}", "{{row.area}}",
                   "{{row.unit_price}}", "{{row.amount}}"]
    assert ws["A5"].value == "产品名称：{{group.product}}"
    # 样例行收成一行：合计挪到第 7 行，样例的数一个不留
    assert ws["A7"].value == "合计" and ws["E7"].value == "{{total.qty}}" and ws["H7"].value == "{{total.amount}}"
    assert ws["C8"].value == "{{total.amount}}" and ws["F8"].value == "{{deposit}}" and ws["I8"].value == "{{balance}}"
    assert ws["E2"].value == "订货日期：{{order_date}}" and ws["I2"].value == "{{delivery_date}}"
    assert ws["A2"].value == "客户名称：{{customer}}"
    # 加工要求那一整块：样例要求换成占位，后面印着的收款户头照留
    assert ws["I5"].value.startswith("加工要求：\n{{requirements}}") and "开户行：某某银行" in ws["I5"].value
    assert "1、精磨四边" not in ws["I5"].value
    assert ws["A10"].value == "提货方式：代办运输（{{pickup_ship}}）  自提（{{pickup_self}}）"
    assert ws["A11"].value == "{{pickup_ship}}送货 {{pickup_self}}自提"
    assert ws["A13"].value.startswith("TO：请核对")                   # 印好的一句话照留
    assert any("表体样例" in c for c in mp.cleared)
    merges = {str(m) for m in ws.merged_cells.ranges}
    assert "I5:I6" in merges and "A5:H5" in merges


def test_marked_template_fills_like_any_company_template(tmp_path):
    wb = _blank()
    mp = tm.propose(wb)
    tm.apply(wb, mp)
    path = tmp_path / "marked.xlsx"
    wb.save(str(path))
    out, missing, _note = et.render(path, base="order", data=tm.sample_data(),
                                    values={"salesman": "李四", "delivery_mode": "甲方自提"},
                                    out_path=tmp_path / "out.xlsx")
    ws = load_workbook(str(out)).active
    got = {(c.row, c.column): c.value for row in ws.iter_rows() for c in row if c.value not in (None, "")}
    assert got[(5, 1)] == "产品名称：6mm钢化+12A+6mm钢化" and got[(6, 2)] == "C1" and got[(8, 1)] == "产品名称：8mm钢化"
    assert got[(10, 1)] == "合计" and got[(10, 8)] == 1092
    assert got[(10 + 1, 3)] == 1092                                   # 合计金额那一格
    assert got[(10 + 3, 1)] == "提货方式：代办运输（ ）  自提（√）"
    assert got[(10 + 4, 1)] == f"{et.TICK_OFF}送货 {et.TICK_ON}自提"
    assert "I5:I9" in {str(m) for m in ws.merged_cells.ranges}      # 加工要求那一块跟着表体伸长
    assert not any(isinstance(v, str) and "{{" in v for v in got.values())


def test_reading_a_marked_template_back_gives_the_same_mapping():
    wb = _blank()
    tm.apply(wb, tm.propose(wb))
    back = tm.read_marked(_roundtrip(wb))
    t = back.table
    assert t.first_row == 6 and t.group_row == 5 and t.totals_row == 7
    assert t.columns[3] == "height" and t.totals[8] == "total.amount"
    keys = {s.key for s in back.slots}
    assert {"customer", "order_date", "delivery_date", "requirements", "deposit", "balance", "pickup_ship",
            "pickup_self"} <= keys
    # 再标一遍（打开现有的格式改）也成立：占位一格不多一格不少
    wb2 = _roundtrip(wb)
    tm.apply(wb2, back)
    assert wb2.active["E2"].value == "订货日期：{{order_date}}" and wb2.active["F8"].value == "{{deposit}}"


def test_unresolved_labels_go_to_the_model_and_only_catalog_keys_come_back(monkeypatch):
    from bll.formats import ai_convert

    seen = {}

    def fake(prompt, **_kw):
        seen["prompt"] = prompt
        return {"labels": [{"cell": "订货单!A15", "key": "customer_address"},
                           {"cell": "订货单!A99", "key": "customer"},
                           {"cell": "订货单!A16", "key": "随便编的键"}]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake)
    wb = _blank()
    mp = tm.propose(wb)
    assert tm.ask_model(wb, mp) == ""
    assert "customer_address：需方地址" in seen["prompt"] and "订货单!A15：地  址" in seen["prompt"]
    slot = next(s for s in mp.slots if s.label_cell == "A15")
    assert slot.key == "customer_address" and slot.source == "model" and mp.unresolved == []


def test_the_model_failing_leaves_the_labels_for_the_person(monkeypatch):
    from bll.formats import ai_convert

    monkeypatch.setattr(ai_convert, "_ask_text", lambda prompt, **_kw: (None, "连不上模型服务"))
    wb = _blank()
    mp = tm.propose(wb)
    assert tm.ask_model(wb, mp) == "连不上模型服务"
    assert [s.label for s in mp.unresolved] == ["地  址"]


def test_a_form_without_a_table_is_refused_for_documents_but_fine_without_a_base():
    wb = Workbook()
    wb.active["A1"] = "需方："
    mp = tm.propose(wb)
    assert tm.NO_TABLE in tm.problems(mp, "contract")
    assert tm.problems(mp, "") == []


def test_unkeyed_cells_with_a_preprinted_number_are_cleared():
    wb = Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "其中增值税金额", 0
    mp = tm.propose(wb)
    # 不是字段叫法、又不带冒号：印好的字，不碰；带冒号、没对上字段的：交给模型、模型说不填就清掉预印的 0
    ws["A2"], ws["B2"] = "其中税额：", "0.00"
    mp = tm.propose(wb)
    for s in mp.unresolved:
        s.key = ""
    tm.apply(wb, mp)
    assert ws["B1"].value == 0 and ws["B2"].value is None


@pytest.mark.skipif(not (ROOT / "docs" / "订单.xls").is_file(), reason="锦绣前程的空白原件不在这台电脑上（不进 git）")
def test_jinxiu_order_marked_and_filled_matches_the_builtin_renderer(tmp_path):
    from bll import exports_order_xls as ox

    op = tm.open_original(ROOT / "docs" / "订单.xls")
    mp = tm.propose(op.workbook)
    for s in mp.unresolved:
        s.key = ""
    tm.apply(op.workbook, mp)
    marked = tmp_path / "marked.xlsx"
    op.workbook.save(str(marked))
    data = tm.sample_data()
    values = {"salesman": "张三", "preparer": "李四"}
    g, _gm, _gn = et.render(marked, base="order", data=data, values=values, out_path=tmp_path / "g.xlsx")
    b, _bm, _bn = ox.render_order_sheet(data, values, out_path=tmp_path / "b.xlsx")

    def nums(p):
        ws = load_workbook(str(p)).active
        return sorted(c.value for row in ws.iter_rows() for c in row if isinstance(c.value, (int, float)))

    assert nums(g) == nums(b)                                          # 每一个数（逐片、合计、余额）都一样
