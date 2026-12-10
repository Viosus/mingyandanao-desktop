"""出单格式的通用填写器（2026-12-03，单据格式自助管理一期第 2 步）：照一份带占位的公司模板填出单据。

零联网；模板是用例自己现造的一张「别家样子」的表（标签在前、组头一行、合计行、下面还有合并的落款）。
"""

from __future__ import annotations

from openpyxl import Workbook, load_workbook

from bll import exports_template as et
from bll.formats import doc_fields as df


def _template(path, *, group=True, summary_sheet=False):
    wb = Workbook()
    ws = wb.active
    ws.title = "订货单"
    ws["A1"] = "某某玻璃厂订货单"
    ws.merge_cells("A1:G1")
    ws["A2"] = "需方：{{customer}}"
    ws["E2"] = "订单号："
    ws["F2"] = "{{contract_no}}"
    ws["A3"] = "交货日期：{{delivery_date}}"
    ws["E3"] = "{{pickup_ship}}送货 {{pickup_self}}自提"
    heads = ["序号", "编号", "宽", "高", "数量", "面积", "金额"]
    for i, h in enumerate(heads, start=1):
        ws.cell(row=4, column=i, value=h)
    r = 5
    if group:
        ws.cell(row=5, column=1, value="{{group.product}}")
        ws.merge_cells("A5:G5")
        r = 6
    for i, role in enumerate(["seq", "glass_no", "width", "height", "qty", "area", "amount"], start=1):
        ws.cell(row=r, column=i, value=f"{{{{row.{role}}}}}")
    ws.row_dimensions[r].height = 18
    ws.cell(row=r + 1, column=1, value="合计")
    ws.cell(row=r + 1, column=5, value="{{total.qty}}")
    ws.cell(row=r + 1, column=6, value="{{total.area}}")
    ws.cell(row=r + 1, column=7, value="{{total.amount}}")
    ws.cell(row=r + 2, column=1, value="大写：{{total.amount_upper}}")
    ws.merge_cells(start_row=r + 2, start_column=1, end_row=r + 2, end_column=7)
    ws.cell(row=r + 3, column=1, value="预付定金：")
    ws.cell(row=r + 3, column=2, value="{{deposit}}")
    ws.cell(row=r + 4, column=1, value="制单人：{{preparer}}　业务经理：{{salesman}}")
    ws.merge_cells(start_row=r + 4, start_column=1, end_row=r + 4, end_column=7)
    ws.row_dimensions[r + 4].height = 30
    if summary_sheet:
        s2 = wb.create_sheet("汇总")
        s2["A1"] = "产品"
        s2["B1"] = "面积"
        s2["C1"] = "单价"
        s2["D1"] = "金额"
        s2["A2"], s2["B2"], s2["C2"], s2["D2"] = "{{sum.product}}", "{{sum.area}}", "{{sum.unit_price}}", "{{sum.amount}}"
        s2["A3"] = "合计 {{total.amount}}"
    wb.save(str(path))
    return path


def _data():
    items = [
        {"product_config": "6mm钢化+12A+6mm钢化", "glass_no": "C1", "height_mm": 1500, "width_mm": 1000, "qty": 2,
         "area_m2": 3.0, "unit_price": 200, "amount": 600.0, "_ref": "a"},
        {"product_config": "6mm钢化+12A+6mm钢化", "glass_no": "C2", "height_mm": 1200, "width_mm": 800, "qty": 1,
         "area_m2": 0.96, "unit_price": 200, "amount": 192.0, "_ref": "b"},
        {"product_config": "8mm超白钢化", "glass_no": "D1", "height_mm": 2000, "width_mm": 1000, "qty": 1,
         "area_m2": 2.0, "unit_price": 150, "amount": 300.0, "_ref": "c"},
    ]
    return {"customer": "某某门窗", "contract_no": "JX260101001", "items": items, "total_qty": 4,
            "total_area": 5.96, "total_amount": 1092.0, "delivery_date": "2026-12-20"}


def _cells(ws):
    return {(c.row, c.column): c.value for row in ws.iter_rows() for c in row if c.value is not None}


def test_groups_pieces_and_totals_land_in_their_cells(tmp_path):
    tpl = _template(tmp_path / "t.xlsx")
    out, missing, note = et.render(tpl, base="contract", data=_data(),
                                   values={"delivery_mode": "乙方送货", "salesman": "张三"},
                                   out_path=tmp_path / "o.xlsx", title="本厂订货单")
    ws = load_workbook(str(out)).active
    got = _cells(ws)
    # 组头 + 逐片交替：两个产品、三片
    assert got[(5, 1)] == "6mm钢化+12A+6mm钢化" and got[(6, 2)] == "C1" and got[(7, 2)] == "C2"
    assert got[(8, 1)] == "8mm超白钢化" and got[(9, 2)] == "D1"
    assert [got[(r, 1)] for r in (6, 7, 9)] == [1, 2, 3]                          # 序号只数片
    assert got[(6, 3)] == 1000 and got[(6, 4)] == 1500 and got[(6, 7)] == 600     # 宽、高、金额照数写
    assert ws.cell(row=6, column=7).number_format == "0.00"
    # 组头那一行横着的合并每一组都并一次；合计与下面的合并整体往下挪
    merges = {str(m) for m in ws.merged_cells.ranges}
    assert {"A5:G5", "A8:G8", "A11:G11", "A13:G13", "A1:G1"} <= merges
    assert got[(10, 1)] == "合计" and got[(10, 5)] == 4 and got[(10, 6)] == 5.96 and got[(10, 7)] == 1092
    assert got[(11, 1)] == "大写：壹仟零玖拾贰元整"
    assert ws.row_dimensions[13].height == 30                                     # 行高跟着挪
    # 表头那几格、打勾格
    assert got[(2, 1)] == "需方：某某门窗" and got[(2, 6)] == "JX260101001"
    assert got[(3, 5)] == f"{et.TICK_ON}送货 {et.TICK_OFF}自提"
    assert "张三" in got[(13, 1)]
    assert "本厂订货单" in note and "3 行逐片" in note
    assert not any("需方" in m for m in missing)


def test_no_group_row_puts_the_product_into_each_piece_and_blanks_are_reported(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "客户：{{customer}}"
    ws["A2"] = "项目：{{project_name}}"
    for i, role in enumerate(["product", "width", "height", "qty", "unit_price", "amount"], start=1):
        ws.cell(row=3, column=i, value=f"{{{{row.{role}}}}}")
    tpl = tmp_path / "flat.xlsx"
    wb.save(str(tpl))
    out, missing, _note = et.render(tpl, base="order", data=_data(), values={}, out_path=tmp_path / "o.xlsx")
    got = _cells(load_workbook(str(out)).active)
    assert [got[(r, 1)] for r in (3, 4, 5)] == ["6mm钢化+12A+6mm钢化", "6mm钢化+12A+6mm钢化", "8mm超白钢化"]
    assert got[(5, 6)] == 300
    assert any(m.startswith("单据上空着的：") and "项目名称" in m for m in missing)


def test_the_summary_table_on_a_second_sheet_is_one_row_per_product_and_price(tmp_path):
    tpl = _template(tmp_path / "t.xlsx", summary_sheet=True)
    out, _missing, _note = et.render(tpl, base="contract", data=_data(), values={}, out_path=tmp_path / "o.xlsx")
    s2 = load_workbook(str(out))["汇总"]
    got = _cells(s2)
    assert got[(2, 1)] == "6mm钢化+12A+6mm钢化" and got[(2, 2)] == 3.96 and got[(2, 4)] == 792
    assert got[(3, 1)] == "8mm超白钢化" and got[(3, 4)] == 300
    assert got[(4, 1)] == "合计 1092"


def test_an_empty_body_keeps_one_blank_row_and_says_so(tmp_path):
    tpl = _template(tmp_path / "t.xlsx", group=False)
    out, missing, _note = et.render(tpl, base="contract", data={"customer": "x"}, values={},
                                    out_path=tmp_path / "o.xlsx")
    got = _cells(load_workbook(str(out)).active)
    assert not any(isinstance(v, str) and "{{" in v for v in got.values())       # 一个占位都不留
    assert got[(6, 1)] == "合计" and (6, 5) not in got                            # 合计算不出就空着，不写 0
    assert "没有逐片明细，表体整个是空的。" in missing


def test_without_price_rights_no_money_is_written(tmp_path, monkeypatch):
    import pytest

    from bll import exports_contract

    def deny():
        raise PermissionError("没有看价权限")

    monkeypatch.setattr(exports_contract, "require_price_permission", deny)
    with pytest.raises(PermissionError):
        et.render(_template(tmp_path / "t.xlsx"), base="contract", data=_data(), values={},
                  out_path=tmp_path / "o.xlsx")


def test_preview_marks_the_body_and_the_fields(tmp_path):
    from bll.exports_piece_sheet import preview_marks

    tpl = _template(tmp_path / "t.xlsx")
    with preview_marks({}) as marks:
        et.render(tpl, base="contract", data=_data(), values={}, out_path=tmp_path / "o.xlsx")
    kinds = [(row, kind, ref) for _ws, row, kind, ref, _c, _v in marks.body]
    assert (6, "piece", "a") in kinds and (9, "piece", "c") in kinds and any(k == "group" for _r, k, _f in kinds)
    keys = {k for _ws, _r, _c, ks, _b in marks.placeholders for k in ks}
    assert {"customer", "contract_no", "pickup_ship", "deposit"} <= keys


def test_role_and_label_words_are_one_table():
    assert df.role_for_header("宽度（mm）") == "width" and df.role_for_header("数 量") == "qty"
    assert df.role_for_header("片数") == "qty" and df.role_for_header("玻璃配置") == "product"
    assert df.field_for_label("需方：") == "customer" and df.field_for_label("地址：") == ""   # 两边都有的交给模型
    assert df.name_of("row.width") == "宽" and df.name_of("group.product") == "组头·产品名称"
    assert df.number_key("deposit") and not df.number_key("customer")
