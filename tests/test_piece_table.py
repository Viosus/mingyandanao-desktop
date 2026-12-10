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


# ---------------------------------------------------------------- 宽高空着的行（2026-11-09 武清 + 同日复核）
#
# 武清员工尺寸表把 11 片 S 弧排在「合计」下面、宽高空着。核对框读它时要收（`with_unsized=True`），不然图纸上这几片成了
# 「料单里没有」；导入、整理页转合同 / 订单 / 对账单、报价、收件箱照旧不收（复核 sheets-1：原先所有下游一起多出这几行，
# 合同的合计面积空了、收件箱多一项缺）。

def _size_table(path: Path) -> Path:
    """员工尺寸表的样子（武清 1104 那张）：配置 | 编号 | 弯钢半径 | 宽（弧长） | 高 | 数量 | 面积 | 备注，配置那一格合并几行，
    「合计」下面另列两片 S 弧（宽高空着、配置那一格也合并）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "1104-下沉庭院加工图2P"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积", ""])
    ws.append(["12钢化Low-e+12Ar+12钢化", "玻璃-04", None, 2968, 4665, 1, 13.84572, "下沉庭院"])
    ws.append([None, "玻璃-05", None, 2968, 4665, 1, 13.84572, None])
    ws.append(["8弯钢化+1.52Pvb+8弯钢化", "栏杆-01", "R4161", 1456, 1315, 1, 1.91464, None])
    ws.append([None, "栏杆-02", "R4353", 1456, 1315, 1, 1.91464, None])
    ws.append(["合计", None, None, None, None, 4, 31.52072, None])
    ws.append(["8弯钢化+1.52Pvb+8弯钢化S弧", "栏杆-05", None, None, None, 1, None, None])
    ws.append([None, "栏杆-09", None, None, None, 1, None, None])
    ws.merge_cells("A2:A3")
    ws.merge_cells("A4:A5")
    ws.merge_cells("A7:A8")
    wb.save(path)
    return path


def _nos(ml) -> list[str]:
    return [ln.glass_no for s in ml.sheets for ln in s.lines]


def test_size_less_rows_are_only_read_when_the_check_asks(tmp_path):
    """缺省（导入、整理、报价、收件箱）与改动之前一样不收；`with_unsized=True`（核对框）才收，合计下面的也是这一单的玻璃。"""
    path = str(_size_table(tmp_path / "尺寸表.xlsx"))

    plain = parse_material_list(path)
    assert _nos(plain) == ["玻璃-04", "玻璃-05", "栏杆-01", "栏杆-02"]

    checked = parse_material_list(path, with_unsized=True)
    assert _nos(checked) == ["玻璃-04", "玻璃-05", "栏杆-01", "栏杆-02", "栏杆-05", "栏杆-09"]
    s_arc = checked.sheets[0].lines[-1]
    assert (s_arc.width_mm, s_arc.height_mm, s_arc.qty, s_arc.total_area_m2) == (None, None, 1, None)
    assert s_arc.product_config == "8弯钢化+1.52Pvb+8弯钢化S弧"      # 配置那一格是合并格，取左上角
    # 合计下面那几行合计本来就不管：面积照常对账（对得上）、也不算「公式没缓存值」
    assert plain.warnings == [] and checked.warnings == []
    assert checked.sheets[0].total_qty == 4


def test_format_page_and_quote_read_the_size_table_as_before(tmp_path):
    """复核 sheets-4 / sheets-7：整理页读料单表（`sheet_scan`）与报价页读料单（`items_from_sheet`）都不传 with_unsized——
    合计下面那两片不进明细，不出假的「合计数量对不上」、面积照常对账，报价也不多出两条算不出的。"""
    from bll.parsers.sheet_scan import read_sheet_table
    from bll.quote.inputs import items_from_sheet

    path = _size_table(tmp_path / "尺寸表.xlsx")
    table = read_sheet_table(str(path))
    assert [r.cells["glass_no"].raw for r in table.detail_rows] == ["玻璃-04", "玻璃-05", "栏杆-01", "栏杆-02"]
    assert not any("对不上" in x or "对账" in x for x in table.issues), table.issues
    items, _problems = items_from_sheet(str(path))
    assert len(items) == 4


def _contract_body(path: Path, body: list[list]) -> Path:
    """加工承揽合同的表体（编号在第一列）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司加工承揽合同"])
    ws.append(["需方：测试"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元", "备注"])
    for row in body:
        ws.append(row)
    wb.save(path)
    return path


def test_rows_that_are_not_glass_are_not_taken_as_size_less_pieces(tmp_path):
    """复核 sheets-3：编号那一格有字、数量是正整数、宽高空着的不一定是一片玻璃——附加计费、合计、汇总、分组行、落款、
    说明都不收；「注：」那一行照旧进表尾备注。真没写宽高的那一片（「见图」）照收，排在它原来的位置。
    （2026-11-09 第二轮：不收的字只比编号、配置那两格，落款那一行的字写在编号那一格里——备注里写什么见下一条用例）"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 2, 4.0, 100, 400],
        ["BL-2", "见图", "见图", 1, None, 100, None],         # 真没写宽高的一片
        ["汇总", None, None, 4, 8.8, None, 880],                # 编号没有数字
        ["总片数", None, None, 2, None, None, None],
        ["调弧3个", None, None, 3, None, "300元/个", 900],      # 量词写法（没写「共计」的附加计费）
        ["2层", None, None, 12, None, None, None],              # 分组行
        ["电话：13812345678", None, None, 1, None, None, None],  # 带冒号
        ["BL-7", None, None, 13812345678, None, None, None],    # 数量超过上限（电话被读成数量）
        ["制单 张三 2026.11.09", None, None, 1, None, None, None],  # 落款写在编号那一格（没写冒号）
        ["BL-9", None, None, 1, None, None, 500],               # 只有金额没有面积：一笔费用
        ["BL-10", None, None, 2, 1.0, "30元/个", None],         # 单价是「元/个」：附加计费
        ["3m以内具体尺寸见明细", None, None, 9, 81.9, 1650, 135135],  # 大合同那种价档行
        ["合    计", None, None, 3, 4.0, None, 400],
        ["注：本单另有备片3", None, None, 3, None, None, None],
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    assert _nos(checked) == ["BL-1", "BL-2"]
    assert checked.sheets[0].lines[1].product_config == "8mm超白钢化"
    assert "注：本单另有备片3" in checked.sheets[0].notes
    plain = parse_material_list(str(path))
    assert _nos(plain) == ["BL-1"]
    assert "注：本单另有备片3" in plain.sheets[0].notes


def test_a_size_less_row_keeps_its_place_and_its_own_numbers(tmp_path):
    """复核 sheets-5：没写宽高的那一行插回它在表里原来的位置（原先一律追加在表尾，转出来的单据上同一个产品名称印两遍），
    这一行自己写着的面积、单价、金额照读（原先丢了），面积照算进合计对账。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["BL-2", "见图", "见图", 1, 2.5, 100, 250],
        ["产品名称：10mm超白钢化"],
        ["BL-3", 1500, 1000, 1, 1.5, 120, 180],
        ["合    计", None, None, 3, 6.0, None, 630],
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    lines = checked.sheets[0].lines
    assert [ln.glass_no for ln in lines] == ["BL-1", "BL-2", "BL-3"]
    second = lines[1]
    assert (second.product_config, second.width_mm, second.height_mm, second.qty) == ("8mm超白钢化", None, None, 1)
    assert (second.total_area_m2, second.unit_price, second.amount) == (2.5, 100.0, 250.0)
    assert checked.warnings == []                   # 2.0 + 2.5 + 1.5 = 合计 6.0
    # 缺省照旧不收这一行，对账那句也照旧（那一行丢了，逐行加起来就是对不上）
    plain = parse_material_list(str(path))
    assert _nos(plain) == ["BL-1", "BL-3"]
    assert plain.warnings == ["「Sheet」逐行面积合计 3.5000 ㎡，与表内「合计」6.0000 ㎡ 对不上。"]


def _quote_sheet(path: Path, header: list[str], rows: list[list]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "报价单"
    ws.append(["某某项目玻璃报价单"])
    ws.append(header)
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def test_tables_numbered_by_position_do_not_take_size_less_rows(tmp_path):
    """复核 sheets-9：「位置」「使用部位」当编号的表（组5 报价单、组10 下单汇总）不收没写宽高的行——
    原先「运费」这种连配置都没有的行也收成了一片。"""
    by_position = _quote_sheet(tmp_path / "位置.xlsx",
                               ["位置", "配置", "宽度（mm）", "高度（mm）", "数量", "平方数/㎡", "合同单价"], [
                                   ["GS-01", "8超白钢化", 1000, 2000, 1, 2.0, 300],
                                   ["GS-02", "8超白钢化", None, None, 2, None, 300],
                                   ["运费", None, None, None, 1, None, None],
                               ])
    assert _nos(parse_material_list(str(by_position), with_unsized=True)) == ["GS-01"]
    by_use = _quote_sheet(tmp_path / "使用部位.xlsx",
                          ["玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位", "面积", "合同价"], [
                              ["19超白钢化", 1000, 2000, 1, "一区一层东侧", 2.0, 300],
                              [None, None, None, 2, "B2西侧", None, 300],
                              [None, None, None, 1, "含税含运费到北京", None, None],
                          ])
    assert _nos(parse_material_list(str(by_use), with_unsized=True)) == ["一区一层东侧"]


#: 弯钢半径那一格的写法 → 读出来的半径（复核 sheets-10）
_RADIUS_FORMS = [
    ("R1578", 1578.0), ("1578mm", 1578.0), ("r1578", 1578.0), ("R1,578", 1578.0), (0, None), ("R 1578", 1578.0),
    ("R1578mm", 1578.0), ("Ｒ１５７８", 1578.0), (-1578, None), ("R=1578", 1578.0), ("R：1578", 1578.0),
    ("1578", 1578.0), (1578, 1578.0), ("R1578.5", 1578.5), ("约R1578", 1578.0), ("Φ1578", None), ("φ1578", None),
    ("R1578㎜", 1578.0), ("1,578", 1578.0), ("-1578", None), ("见图", None),
]


def _radius_sheet(path: Path, header: str, values: list) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "尺寸表"
    ws.append(["配置", "编号", header, "宽（弧长）", "高", "数量", "面积"])
    for i, v in enumerate(values, 1):
        ws.append(["8弯钢化+1.52Pvb+8弯钢化" if i == 1 else None, f"A-{i}", v, 1456, 1315, 1, 1.91464])
    wb.save(path)
    return path


def test_bending_radius_cell_forms(tmp_path):
    """复核 sheets-10：带 mm、千分位、全角、「约」开头的都认；「Φ」开头的是直径不当半径；0 和负数当没写
    （原先编号下印「R0」「R-1578」、配置许写「弯」）。"""
    from bll.formats.sheet_facts import _row_of  # noqa: PLC2701

    path = _radius_sheet(tmp_path / "半径.xlsx", "弯钢半径", [v for v, _ in _RADIUS_FORMS])
    lines = parse_material_list(str(path)).sheets[0].lines
    assert [ln.radius_mm for ln in lines] == [want for _, want in _RADIUS_FORMS]
    rows = [_row_of(ln) for ln in lines]
    assert rows[0]["glass_no"] == "A-1\nR1578" and rows[0]["curved"] is True
    for row, (_v, want) in zip(rows, _RADIUS_FORMS):
        if want is None:
            assert row["curved"] is False and "\n" not in row["glass_no"], row


@pytest.mark.parametrize("header", ["半径", "弯钢半径", "弯弧半径", "弯曲半径", "曲率半径", "弯钢半径(mm)", "弯弧半径（mm）",
                                    "半径(mm)", "半径R(mm)", "曲率半径R", "弯钢半径mm", "半径值", "半径大小"])
def test_bending_radius_headers(tmp_path, header):
    """复核 sheets-10：表头去掉括号里的单位、结尾的 mm / R 再认——「弯钢半径(mm)」原先整列不认。
    2026-11-09 第二轮：「半径」开头的（「半径值」「半径大小」）同改动之前一样照认（第一轮收成整格相等，把它们漏了）。"""
    path = _radius_sheet(tmp_path / "半径.xlsx", header, ["R1578", 900])
    assert [ln.radius_mm for ln in parse_material_list(str(path)).sheets[0].lines] == [1578.0, 900.0]


@pytest.mark.parametrize("header", ["圆角半径", "倒角半径", "孔半径", "R角半径", "R(mm)", "弧长", "角半径", "转角半径",
                                    "半径（圆角）", "R角"])
def test_corner_and_hole_radius_columns_are_not_bending_radius(tmp_path, header):
    """复核 checkui-8：「圆角半径」那一列（淋浴房 50、30）原先被读成弯钢半径——编号写成「LY-1」下一行「R50」、标成弯玻璃，
    配置改写许写「弯」。只认「半径」「弯钢半径」「弯弧半径」「弯曲半径」「曲率半径」。"""
    from bll.formats.sheet_facts import _row_of  # noqa: PLC2701

    path = _radius_sheet(tmp_path / "圆角.xlsx", header, [50, 30])
    lines = parse_material_list(str(path)).sheets[0].lines
    assert [ln.radius_mm for ln in lines] == [None, None]
    assert [(_row_of(ln)["glass_no"], _row_of(ln)["curved"]) for ln in lines] == [("A-1", False), ("A-2", False)]


def test_the_knobs_are_read_once_per_table_and_only_when_needed(tmp_path, monkeypatch):
    """那三格只在碰到编号像个编号、宽高没写全的行时才读配置，一张表最多读一次——导入一份合同（空行、价档行、落款一大堆）
    不为它多读一次配置。"""
    import bll.config as config

    calls = []
    real = config.load_check_rules
    monkeypatch.setattr(config, "load_check_rules", lambda: calls.append(1) or real())
    parse_material_list(str(_order_sheet(tmp_path / "订单.xlsx")))          # 没有宽高空着的候选行
    assert calls == []
    parse_material_list(str(_size_table(tmp_path / "尺寸表.xlsx")), with_unsized=True)   # 两行候选，一张表
    assert calls == [1]


def _patterns(knobs: dict) -> list[str]:
    return [p.pattern for p in knobs["skip_patterns"]]


def test_size_less_row_knobs_come_from_check_rules():
    """复核 sheets-3 的三格（数量上限、不收的字、不收的编号样子）读 check_rules.yaml 的 `unsized_rows` 段，缺什么用
    `UNSIZED_DEFAULTS`；随包模板的这一段与代码缺省逐项相等（2026-11-09 第二轮：模板加上了这一段，这一条不再跳过）。"""
    import yaml

    from bll.parsers.piece_table import UNSIZED_DEFAULTS, _unsized_params  # noqa: PLC2701

    plain = _unsized_params({})
    assert (plain["max_qty"], plain["skip_words"]) == (9999, tuple(UNSIZED_DEFAULTS["skip_words"]))
    assert _patterns(plain) == UNSIZED_DEFAULTS["skip_patterns"]
    got = _unsized_params({"unsized_rows": {"max_qty": 5, "skip_words": ["备片", " 样片 ", ""],
                                            "skip_patterns": ["^XX", "", "(写坏了", 3]}})
    assert (got["max_qty"], got["skip_words"]) == (5, ("备片", "样片"))
    assert _patterns(got) == ["^XX"]                 # 写坏了的那一条、空的、不是字的不用，别的照用
    assert _patterns(_unsized_params({"unsized_rows": {"skip_patterns": []}})) == []   # 写空 = 不按样子挡
    # 写坏了（不是数、小于 1；样子那一格不是一张单子）照缺省
    assert _unsized_params({"unsized_rows": {"max_qty": "很多"}})["max_qty"] == 9999
    assert _unsized_params({"unsized_rows": {"max_qty": 0}})["max_qty"] == 9999
    assert _patterns(_unsized_params({"unsized_rows": {"skip_patterns": "^XX"}})) == UNSIZED_DEFAULTS["skip_patterns"]
    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    assert tpl["unsized_rows"] == UNSIZED_DEFAULTS
    # 「注」不在里面：配置里的「注胶」是一道工序（编号以「注」开头的另有一道挡着）
    assert "注" not in UNSIZED_DEFAULTS["skip_words"]


def test_words_in_the_size_and_remark_cells_do_not_drop_a_piece(tmp_path):
    """2026-11-09 第二轮（复核新问题第 1 条）：不收的字只比编号、配置那两格。宽高写「具体尺寸见图纸」「以图纸为准」、
    备注写「尺寸以图纸标注为准」「公差2mm以内」「制单：张三」的都是这一单没写宽高的玻璃，照收——第一轮拿整行去比，
    这几片被挡掉，核对报告说「核对框 2 里没有这一号」外加一条「合计片数对不上」。编号写成「2号」的也照收。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["BL-2", "具体尺寸见图纸", None, 1, None, None, None],
        ["BL-3", "以图纸为准", "以图纸为准", 1, None, None, None],
        ["BL-4", None, None, 1, None, None, None, "尺寸以图纸标注为准"],
        ["BL-5", None, None, 1, None, None, None, "公差2mm以内"],
        ["BL-6", None, None, 1, None, None, None, "制单：张三"],
        ["2号", None, None, 1, None, None, None],
        ["合    计", None, None, 7, 2.0, None, 200],
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    assert _nos(checked) == ["BL-1", "BL-2", "BL-3", "BL-4", "BL-5", "BL-6", "2号"]
    assert checked.sheets[0].lines[4].remark == "公差2mm以内"
    assert checked.warnings == []
    assert _nos(parse_material_list(str(path))) == ["BL-1"]      # 缺省照旧只有写了宽高的那一片


def test_config_cell_words_still_drop_summary_rows(tmp_path):
    """配置那一格照旧比不收的字：配置在第一列的表（员工尺寸表）里「汇总 | 12 | … | 12」这种合计行编号那一格只是个数，
    要靠配置那一格的「汇总」挡；配置写着「注胶」的那一片照收（「注」不在不收的字里）。"""
    path = tmp_path / "尺寸表.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "加工图"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积"])
    ws.append(["8钢化+12A+8钢化", "BL-1", None, 1000, 2000, 1, 2.0])
    ws.append(["8钢化+12A+8钢化（中空注胶）", "BL-2", None, None, None, 1, None])
    ws.append(["汇总", "12", None, None, None, 12, None])
    ws.append(["运费另计", "BL-3", None, None, None, 1, None])
    wb.save(path)
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1", "BL-2"]


@pytest.mark.parametrize("label", ["1F", "12F", "B1F", "第1批", "第2层", "备片2", "备用1", "样片3", "2层", "3区", "12樘",
                                   "2号楼", "1#楼", "２＃栋",
                                   # 2026-11-09 第三轮补的几种写法
                                   "第1批次", "第2批次", "第1层次", "B1层", "地下1层", "-1F", "1-3层", "1~3层", "1～3层",
                                   "1F-2F", "1至3层", "B1-1F"])
def test_group_floor_batch_and_spare_rows_are_not_pieces(tmp_path, label):
    """2026-11-09 第二轮（复核 sheets-3 剩下的）：「1F | 12」「第1批 | 30」「备片2 | 2」这种分组、楼层、批次、备片行
    不是一片玻璃——认法在 `unsized_rows.skip_patterns`（可配，代码层同缺省），不再写死一条「数字 + 一两个字」。
    第三轮（复核新问题第 2 条）：「第1批次」「B1层」「地下1层」「1-3层」「1~3层」「1F-2F」原先照样收成了玻璃。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        [label, None, None, 12, None, None, None],
    ])
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1"]


def test_skip_patterns_are_read_from_check_rules(tmp_path, monkeypatch):
    """不收的编号样子是配置：模板那一段改了就照改的认（写空 = 不按样子挡；加一条 = 多挡一种）。"""
    import bll.config as config

    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["1F", None, None, 12, None, None, None],
        ["BL-2", None, None, 1, None, None, None],
    ])
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1", "BL-2"]
    monkeypatch.setattr(config, "load_check_rules", lambda: {"unsized_rows": {"skip_patterns": []}})
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1", "1F", "BL-2"]
    monkeypatch.setattr(config, "load_check_rules", lambda: {"unsized_rows": {"skip_patterns": [r"^BL-2$"]}})
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1", "1F"]


def test_a_row_with_only_one_size_is_read_for_the_check(tmp_path):
    """2026-11-09 第二轮（复核新问题第 2 条）：只写了宽、或只写了高的一行，核对框那一读（with_unsized=True）也收，
    读到的那一格照留，判据同两格都空着的行（落款、合计、分组照旧不收）——原先整行丢掉，核对报告说「核对框 2 里没有这一号」，
    而同一片两格都空着时说的是「没写宽高」。合计上面写了面积的照算进面积对账；缺省读法照旧不收这种行。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["BL-2", 2400, None, 1, 2.4, 100, 240],       # 只写了高
        ["BL-3", "见图", 1200, 1, None, None, None],  # 只写了宽
        ["2层", 3000, None, 12, None, None, None],     # 分组行：照旧不收
        ["合    计", None, None, 3, 4.4, None, 440],
        ["BL-4", None, 900, 1, None, None, None],     # 合计下面、只写了宽
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    got = [(ln.glass_no, ln.height_mm, ln.width_mm, ln.qty, ln.total_area_m2) for ln in checked.sheets[0].lines]
    assert got == [("BL-1", 2000.0, 1000.0, 1, 2.0), ("BL-2", 2400.0, None, 1, 2.4), ("BL-3", None, 1200.0, 1, None),
                   ("BL-4", None, 900.0, 1, None)]
    assert checked.sheets[0].lines[1].product_config == "8mm超白钢化"
    assert checked.sheets[0].lines[3].product_config == ""     # 合计下面不继承上面那组的产品名称
    assert checked.warnings == []                                # 2.0 + 2.4 = 合计 4.4；没写面积的不拿去对账
    plain = parse_material_list(str(path))
    assert _nos(plain) == ["BL-1"]
    assert plain.warnings == ["「Sheet」逐行面积合计 2.0000 ㎡，与表内「合计」4.4000 ㎡ 对不上。"]


def test_a_one_size_row_is_not_counted_as_an_uncached_formula(tmp_path):
    """只写了一格的那几行表上本来就空着一格，不是公式没缓存值：工作簿里别处有公式格（合计那一格是 =SUM），也不冒那句提醒。"""
    path = tmp_path / "尺寸表.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "加工图"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积"])
    ws.append(["8钢化+1.52Pvb+8钢化", "栏杆-01", "R4161", 1456, 1315, 1, 1.91464])
    ws.append([None, "栏杆-02", "R4353", 1456, None, 1, None])
    ws.append(["合计", None, None, None, None, "=SUM(F2:F3)", 1.91464])
    wb.save(path)
    ml = parse_material_list(str(path), with_unsized=True)
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.radius_mm) for s in ml.sheets for ln in s.lines] == [
        ("栏杆-01", 1456.0, 1315.0, 4161.0), ("栏杆-02", 1456.0, None, 4353.0)]
    assert ml.warnings == []


# ---------------------------------------------------------------- 2026-11-09 第三轮（复核 sheets2 新问题 1、2、3、5）

@pytest.mark.parametrize("label", ["F1", "1F-01", "2号A", "B1", "1上", "1下", "3左", "2右", "1内", "1外", "1东侧", "2号"])
def test_position_and_floor_like_numbers_are_still_pieces(tmp_path, label):
    """「1上」「1下」「3左」「1东侧」这种方位写法是真编号（第二轮第一条正则把它们当「数字 + 一两个字」的分组挡掉了），
    「F1」「1F-01」「2号A」「B1」「2号」照旧收。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        [label, None, None, 1, None, None, None],
    ])
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["BL-1", label]


def test_flow_numbered_rows_with_summary_words_elsewhere_are_not_pieces(tmp_path):
    """复核新问题第 1 条：手编号的表编号那一格只是流水号（1、2、3、12），「合计」「运费另计」「注：另有备片3片」写在备注、
    序号、宽那几格——第二轮只比编号、配置两格，这几行被收成了玻璃（报告多出「没有这一号」、合计片数算多）。
    备注只比一组强词，宽高只认只写着「合计 / 小计 / 总计 / 汇总」的；「见图」那一片、备注写「公差2mm以内」的照收。"""
    numbered = _contract_body(tmp_path / "手编号.xlsx", [
        ["产品名称：8mm超白钢化"],
        [1, 2000, 1000, 2, 4.0, 100, 400],
        [2, 1500, 1000, 1, 1.5, 100, 150],
        [3, None, None, 3, None, None, None, "注：另有备片3片"],
        [4, None, None, 1, None, None, None, "运费另计"],
        [5, None, None, 1, None, None, None, "合计"],
        [6, "见图", "见图", 1, None, None, None, "S弧"],
        [7, None, None, 1, None, None, None, "备注：另发"],
        [8, "小计", None, 3, 6.0, None, None],
        [9, "合计：", None, 3, None, None, None],
        [10, None, None, 1, None, None, None, "公差2mm以内"],
        [11, None, None, 2, None, None, None, "单价另议"],
    ])
    assert _nos(parse_material_list(str(numbered), with_unsized=True)) == ["1", "2", "6", "10"]

    # 订单版式：「汇总」写在序号那一格、编号那一格是片数
    order = tmp_path / "订单.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["订单"])
    ws.append(["序号", "编号", "高度（mm）", "宽度（mm）", "数量", "平方米", "单价", "金额", "备注"])
    ws.append(["产品名称：8mm超白钢化"])
    ws.append([1, "BL-1", 2000, 1000, 1, 2.0, 100, 200])
    ws.append(["汇总", "12", None, None, 12, 30.5, None, None])
    wb.save(order)
    assert _nos(parse_material_list(str(order), with_unsized=True)) == ["BL-1"]

    # 员工尺寸表：「合计」在备注那一格；「小计」在宽那一格；「小计」写在半径那一格、合并到高（合并格左上角那一格有字）
    staff = tmp_path / "尺寸表.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "加工图"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积", "备注"])
    ws.append(["8钢化", "BL-1", None, 1000, 2000, 1, 2.0, None])
    ws.append([None, "12", None, None, None, 12, None, "合计"])
    ws.append([None, "3", None, "小计", None, 3, 6.0, None])
    ws.append([None, "4", "小计", None, None, 4, 8.0, None])
    ws.merge_cells("C5:E5")
    ws.append([None, "BL-2", None, None, None, 1, None, "尺寸以图纸标注为准"])
    ws.append([None, "BL-3", None, None, None, 1, None, "制单：张三"])
    wb.save(staff)
    checked = parse_material_list(str(staff), with_unsized=True)
    assert _nos(checked) == ["BL-1", "BL-2", "BL-3"]
    assert checked.sheets[0].total_qty is None


def test_remark_and_size_words_are_read_from_check_rules(tmp_path, monkeypatch):
    """备注那一组强词、开头的记号、宽高那一格的汇总字是配置（`unsized_rows.remark_words / remark_prefixes / size_words`）：
    写空 = 这一道不挡；缺了用 `UNSIZED_DEFAULTS`（随包模板逐项同值，见 `test_size_less_row_knobs_come_from_check_rules`）。"""
    import bll.config as config
    from bll.parsers.piece_table import UNSIZED_DEFAULTS, _unsized_params  # noqa: PLC2701

    plain = _unsized_params({})
    assert plain["remark_words"] == tuple(UNSIZED_DEFAULTS["remark_words"])
    assert plain["remark_prefixes"] == ("注:", "备注")             # 全角冒号折成半角之后与「注:」是同一个
    assert plain["size_words"] == tuple(UNSIZED_DEFAULTS["size_words"])
    got = _unsized_params({"unsized_rows": {"remark_words": [" 运 费 "], "remark_prefixes": "注", "size_words": []}})
    assert (got["remark_words"], got["remark_prefixes"], got["size_words"]) == (("运费",), plain["remark_prefixes"], ())

    path = _contract_body(tmp_path / "手编号.xlsx", [
        ["产品名称：8mm超白钢化"],
        [1, 2000, 1000, 1, 2.0, 100, 200],
        [2, None, None, 1, None, None, None, "运费另计"],
        [3, "小计", None, 1, None, None, None],
    ])
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["1"]
    monkeypatch.setattr(config, "load_check_rules",
                        lambda: {"unsized_rows": {"remark_words": [], "size_words": []}})
    assert _nos(parse_material_list(str(path), with_unsized=True)) == ["1", "2", "3"]


def test_a_fully_sized_row_below_the_total_is_read_for_the_check(tmp_path):
    """复核新问题第 3 条：排在「合计」「总计」下面、宽高写全了的一片，原先两种读法都丢（核对报告说「没有这一号」），
    只写了一格的却说「没写高」。核对框那一读（with_unsized=True）照收：宽高照留、数量空着就记空、不继承上面那组的产品名称、
    不拿去跟合计对账；附加计费、分组行照旧不收。缺省读法一行不多。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["合    计", None, None, 1, 2.0, None, 200],
        ["BL-5", 2400, 1200, 1, 2.88, None, None],
        ["BL-6", None, 1200, 1, None, None, None],
        ["26101220.002.1", 2296, 7600, None, 17.4496, None, None],   # 组2 那份合同：数量那一格空着
        ["2层", 3000, 1200, 12, None, None, None],                    # 分组行：照旧不收
        ["BL-8", 2400, 1200, 1, None, "300元/个", 300],               # 附加计费：照旧不收
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    got = [(ln.glass_no, ln.height_mm, ln.width_mm, ln.qty, ln.total_area_m2, ln.product_config)
           for ln in checked.sheets[0].lines]
    assert got == [("BL-1", 2000.0, 1000.0, 1, 2.0, "8mm超白钢化"), ("BL-5", 2400.0, 1200.0, 1, 2.88, ""),
                   ("BL-6", None, 1200.0, 1, None, ""), ("26101220.002.1", 2296.0, 7600.0, None, 17.4496, "")]
    assert checked.warnings == []                 # 合计只管它上面那一片：2.0 对得上
    assert checked.sheets[0].total_qty == 1
    plain = parse_material_list(str(path))
    assert _nos(plain) == ["BL-1"] and plain.warnings == []


def test_size_cells_written_with_words_are_read_for_the_check(tmp_path):
    """复核新问题第 5 条：宽高写成「约1200」「1200mm」「１２００」「2400毫米」的，核对框那一读认出数来（照 `_radius` 那样），
    这一片就是宽高写全了的玻璃（面积照算进合计对账）；认不出数的（「见图」）、0 照旧当没写。缺省读法照旧不收这种行
    （导入、整理、报价靠它，读出来逐字不变）。"""
    path = _contract_body(tmp_path / "合同.xlsx", [
        ["产品名称：8mm超白钢化"],
        ["BL-1", 2000, 1000, 1, 2.0, 100, 200],
        ["BL-2", "约2400", 1200, 1, 2.88, 100, 288],
        ["BL-3", 2400, "1200mm", 1, None, None, None],
        ["BL-4", "２４００", "约 1,200 mm", 1, None, None, None],
        ["BL-5", "2400毫米", "见图", 1, None, None, None],
        ["BL-6", "0mm", 1200, 1, None, None, None],
        ["合    计", None, None, 6, 4.88, None, 488],
    ])
    checked = parse_material_list(str(path), with_unsized=True)
    got = [(ln.glass_no, ln.height_mm, ln.width_mm) for ln in checked.sheets[0].lines]
    assert got == [("BL-1", 2000.0, 1000.0), ("BL-2", 2400.0, 1200.0), ("BL-3", 2400.0, 1200.0),
                   ("BL-4", 2400.0, 1200.0), ("BL-5", 2400.0, None), ("BL-6", None, 1200.0)]
    assert checked.warnings == []                 # 2.0 + 2.88 = 合计 4.88
    plain = parse_material_list(str(path))
    assert _nos(plain) == ["BL-1"]
    assert plain.warnings == ["「Sheet」逐行面积合计 2.0000 ㎡，与表内「合计」4.8800 ㎡ 对不上。"]


def test_numbered_width_and_height_headers_take_the_biggest(tmp_path):
    """我们自己出的图纸清单 / 玻璃尺寸表里异形片分了列（「宽1（mm）」「宽2（mm）」「高1」「高2」，2026-11-24）：
    宽、高取几格里最大的那一个（= 外接框，同出表那一边）；矩形只填了第一格的照读。不认的话再放进核对框一片都读不回来。"""
    import openpyxl

    from bll.parsers.xls_material import parse_material_list

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["玻璃编号", "宽1（mm）", "宽2（mm）", "高1（mm）", "高2（mm）", "数量（片）", "玻璃配置"])
    ws.append(["FX-40", 926, 811, 3332, 3327, 2, "15mm超白钢化"])
    ws.append(["FX-41", 1200, None, 2000, None, 1, "15mm超白钢化"])
    path = tmp_path / "清单.xlsx"
    wb.save(path)
    ms = parse_material_list(path)
    got = {ln.glass_no: (ln.width_mm, ln.height_mm, ln.qty) for sh in ms.sheets for ln in sh.lines}
    assert got == {"FX-40": (926.0, 3332.0, 2), "FX-41": (1200.0, 2000.0, 1)}
