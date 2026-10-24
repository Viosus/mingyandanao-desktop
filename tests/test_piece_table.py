"""逐片明细表体（厂里自己开的订单 / 加工承揽合同）的读取与分流。

锁的是 2026-09-07 那次事故的三个面（用户报「补上合同和料单的功能没有正常的运作」）：

1. **料单读不出整张表**：`26.8.17廊坊顺捷.xls` 表头写「编号」不写「玻璃编号」、明细行
   连序号都不填，`xls_material._find_header` 因此判「不是料单」，一行都没读出来；
2. **合同价档 0 行**：`26.8.19北京米兰之窗…xls` 表体是逐片明细、明细行首列是空的，
   而 `xls_contract` 认价档行的判据是「首列有文字」（大合同的尺寸档），于是读出了合同号
   却是个空壳；
3. **静默丢行**：同一份合同里有一行的尺寸格是**文本**而不是数字，按格式判行会把整行
   丢掉，面积当场差 10.788012 ㎡，导入却还报「已入库」。

另外锁两条边界：厂里自己开的订单**不许**被当成合同（没有合同号/供方就不并档），
大合同的尺寸档版式**行为不变**（两种表体并存，各走各的路）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.piece_table import merge_piece_rows  # noqa: E402
from bll.parsers.xls_contract import parse_contract  # noqa: E402
from bll.parsers.xls_material import parse_material_list  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")


def _order_sheet(path: Path, *, text_numbers: bool = False) -> Path:
    """厂里自己开的「订单」版式：序号列空、表头写「编号」、尺寸压在合并的「规格」次行。

    `text_numbers=True` 把第二行明细的尺寸与数量写成**文本**——真实文件里就有这种格
    （人手打的），用来锁「静默丢行」那条回归。
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "sheet1"
    ws.append(["锦绣前程玻璃有限责任公司订单"])
    ws.append(["客户名称：廊坊顺捷运输有限公司"])
    ws.append(["序号", "编号", "规    格", "", "数量（块）", "平方米",
               "单价\n（元/㎡）", "金额（元）", "备       注"])
    ws.append(["", "", "高度（mm）", "宽度（mm）", "", "", "", "", ""])
    ws.append(["产品名称:19mm超白钢化", "", "", "", "", "", "", "",
               "加工要求：\n 1、精磨四边。"])
    ws.append(["", "", 3130, 1415, 2, 8.8579, 165, 1461.5535, ""])
    if text_numbers:
        ws.append(["", "2孔3夹", "3080", "1087", "2", 6.69592, 165, 1104.8268, ""])
    else:
        ws.append(["", "2孔3夹", 3080, 1087, 2, 6.69592, 165, 1104.8268, ""])
    ws.append(["产品名称：19mm超白弯钢化", "", "", "", "", "", "", "", ""])
    ws.append(["", "R10767.44", 3130, 1609.33, 1, 5.0372029, 350, 1763.021015, ""])
    ws.append(["调弧共计3个", "", "", "", "", "", "300元/个", 900.0, ""])
    ws.append(["成品孔共计8个", "", "", "", "", "", "5元/个", 40.0, ""])
    ws.append(["合计", "", "", "", 5, 20.5910229, "", 5269.4013, ""])
    ws.append(["注：若货物有质量问题须在收到货物三日内提出。"])
    ws.append(["合计金额", "", 5269.4013, "预付订金", "", 0.0, "", "应付余额", 5269.4013])
    wb.save(path)
    return path


def _piece_contract(path: Path) -> Path:
    """加工承揽合同，表体是逐片明细（不是大合同那种尺寸档）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["TO：    请核对规格、尺寸、数量"])
    ws.append(["锦绣前程玻璃有限责任公司加工承揽合同"])
    ws.append(["供方：锦绣前程玻璃有限责任公司"])
    ws.append(["需方：北京米兰之窗节能建材有限公司", "", "", "", "", "", "",
               "合同号：20260819051-1"])
    ws.append(["订货时间：2026 年 08月 19日", "", "", "交货时间: 2026 年 09月 05日"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡",
               "单价 元/㎡", "金  额/元", "提货方式：      代办运输 （ ） 自提 （√）"])
    ws.append(["产品名称：8mm超白Low-e钢化", "", "", "", "", "", "",
               "加工要求：\n项目名称：天成御水澜湾"])
    ws.append(["", 1161, 3106, 2, 7.212132, 470, 3389.70204])
    ws.append(["", "1161", "4646", "2", 10.788012, 470, 5070.36564])   # 文本格式的数字
    ws.append(["以下为空白"])
    ws.append(["合    计", "", "", 4, 18.000144, "", 8460.06768])
    ws.append(["付款方式", "预付定金:", 0.0, "提(送)货前应结算货款：", "", 8460.06768])
    wb.save(path)
    return path


def _tier_contract(path: Path) -> Path:
    """大合同那种尺寸档表体——行为必须一字不变。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司加工承揽合同"])
    ws.append(["供方：锦绣前程玻璃有限责任公司"])
    ws.append(["需方：山东冠鲁百川幕墙有限公司", "", "", "", "", "", "",
               "合同号：20260814051-1"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡",
               "单价 元/㎡", "金  额/元"])
    ws.append(["产品名称：10mm超白双银Low-E钢化"])
    ws.append(["6米以内具体尺寸见料单", "", "", "", 189.3, 370, 70041.0])
    ws.append(["粘附框共计156.55米", "", "", "", "", "15元/米", 2348.25])
    ws.append(["合    计", "", "", "", 189.3, "", 72389.25])
    wb.save(path)
    return path


# ---------------------------------------------------------------- 料单那一面

def test_factory_order_sheet_parses_as_material_list(tmp_path):
    """表头只写「编号」、明细行没有序号——原先整张表读不出来，现在 3 行都在。"""
    ml = parse_material_list(str(_order_sheet(tmp_path / "订单.xlsx")))

    assert len(ml.sheets) == 1
    lines = ml.sheets[0].lines
    assert len(lines) == 3
    assert ml.has_price is True
    assert [ln.product_config for ln in lines] == [
        "19mm超白钢化", "19mm超白钢化", "19mm超白弯钢化"]
    assert [ln.glass_no for ln in lines] == ["", "2孔3夹", "R10767.44"]
    first = lines[0]
    assert (first.height_mm, first.width_mm, first.qty) == (3130.0, 1415.0, 2)
    # 面积列是**该行总面积**（数量已乘进去），单片面积源表没有，留空不编
    assert first.total_area_m2 == 8.8579
    assert first.piece_area_m2 is None
    assert first.unit_price == 165.0


def test_extra_charge_rows_stay_out_of_glass_lines(tmp_path):
    """附加计费行按个/按米算钱，不是玻璃明细：不进 lines，如实记进表尾备注。"""
    ml = parse_material_list(str(_order_sheet(tmp_path / "订单.xlsx")))
    sheet = ml.sheets[0]

    assert all("共计" not in ln.glass_no for ln in sheet.lines)
    notes = "".join(sheet.notes)
    assert "调弧共计3个" in notes and "300元/个" in notes
    assert "成品孔共计8个" in notes and "5元/个" in notes
    assert sheet.total_qty == 5 and sheet.total_area_m2 == 20.5910229


def test_text_formatted_numbers_are_not_dropped(tmp_path):
    """尺寸格是文本而不是数字时也要读进来——原先整行被静默丢掉。"""
    ml = parse_material_list(str(_order_sheet(tmp_path / "文本格.xlsx", text_numbers=True)))
    lines = ml.sheets[0].lines

    assert len(lines) == 3, "文本格式的尺寸把整行丢了"
    assert (lines[1].height_mm, lines[1].width_mm, lines[1].qty) == (3080.0, 1087.0, 2)


def test_row_sum_mismatch_is_reported(tmp_path):
    """逐行面积合不上表内「合计」就如实提醒——静默丢行的最后一道岗。"""
    path = tmp_path / "缺行.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["序号", "编号", "高度（mm）", "宽度（mm）", "数量", "面积/㎡", "单价", "金额"])
    ws.append(["", "A-1", 1000, 1000, 1, 1.0, 100, 100.0])
    ws.append(["合计", "", "", "", 2, 9.0, "", 900.0])
    wb.save(path)

    ml = parse_material_list(str(path))
    assert ml.warnings and "对不上" in ml.warnings[0]
    assert "9.0000" in ml.warnings[0] and "1.0000" in ml.warnings[0]


# ---------------------------------------------------------------- 合同那一面

def test_piece_body_contract_gets_price_rows(tmp_path):
    """表体是逐片明细的合同：并成配置行，不再是 0 行价档的空壳。"""
    c = parse_contract(str(_piece_contract(tmp_path / "合同.xlsx")))

    assert not hasattr(c, "contract_no")  # 2026-10-23：纸面合同号不读（用户「只用订单号」）
    assert c.customer == "北京米兰之窗节能建材有限公司"
    assert len(c.price_rows) == 1
    row = c.price_rows[0]
    assert row.product_config == "8mm超白Low-e钢化"
    assert row.unit_price == 470.0
    # 两行面积相加 = 合同「合计」行的原值；文本格那一行必须算进来
    assert row.area_m2 == pytest.approx(18.000144)
    assert row.amount == pytest.approx(8460.07, abs=0.01)
    assert c.total_area_m2 == pytest.approx(18.000144)
    assert c.total_amount == pytest.approx(8460.06768)
    assert c.deposit == 0.0 and c.balance_due == pytest.approx(8460.06768)
    # 合同上没写尺寸档就留空——编一句「具体尺寸见料单」是替客户说话（铁律 3）
    assert row.size_tier == ""


def test_tier_contract_behaviour_unchanged(tmp_path):
    """大合同的尺寸档版式一字不变：仍按尺寸档出行，不走逐片那条路。"""
    c = parse_contract(str(_tier_contract(tmp_path / "大合同.xlsx")))

    assert len(c.price_rows) == 1
    assert c.price_rows[0].size_tier == "6米以内具体尺寸见料单"
    assert c.price_rows[0].area_m2 == 189.3
    assert len(c.extra_rows) == 1
    assert c.extra_rows[0].unit == "米" and c.extra_rows[0].unit_price == 15.0


def test_factory_order_sheet_is_not_taken_for_a_contract(tmp_path):
    """厂里自己开的订单没有供方，不许被并档抢去当合同（否则会走错分流）。"""
    c = parse_contract(str(_order_sheet(tmp_path / "订单.xlsx")))

    assert c.supplier == ""
    assert c.price_rows == []


# ---------------------------------------------------------------- 并档

def test_merge_groups_by_config_and_price():
    from bll.parsers.piece_table import PieceRow

    rows = [
        PieceRow(product_config="A", unit_price=100.0, total_area_m2=1.0, amount=100.0),
        PieceRow(product_config="A", unit_price=100.0, total_area_m2=2.0, amount=200.0),
        PieceRow(product_config="A", unit_price=120.0, total_area_m2=1.5, amount=180.0),
        PieceRow(product_config="B", unit_price=100.0, total_area_m2=4.0, amount=None),
    ]
    merged = merge_piece_rows(rows)

    assert [(m.product_config, m.unit_price) for m in merged] == [
        ("A", 100.0), ("A", 120.0), ("B", 100.0)]
    assert merged[0].area_m2 == 3.0 and merged[0].amount == 300.0
    # 有一行缺金额就整档留空——半截和数比没有更害人
    assert merged[2].area_m2 == 4.0 and merged[2].amount is None
