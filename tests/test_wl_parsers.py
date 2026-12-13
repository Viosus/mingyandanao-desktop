"""五局订单包解析器金标准测试（2026-12，案例1-五局-正奇未来城版式）。

夹具用 openpyxl 按真实版式生成（.xlsx）；真实 .xls 用 xlrd==1.2.0 读，仓库里造不了 .xls，
真文件那一轮在开发机数据盘上跑（docs/案例1-五局-正奇未来城/订单文件 37 个 RAR 解包后的表头/提料单）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bll.parsers.glass_takeoff import parse_glass_takeoff  # noqa: E402
from bll.parsers.procure_plan import parse_procure_plan  # noqa: E402

# 46157 = 2026-05-15（案例表头「计划到货时间」Excel 日期序列真值）
SERIAL_20260515 = 46157


def _build_plan_xlsx(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "批次材料采购计划表——非集采"
    ws.append(["", "中建五局装饰幕墙有限公司  材料招标管理表格"])
    ws.append(["", "非集采材料批次采购计划表", "", "", "", "", "", "", "表格编号"])
    ws.append(["", "", "", "", "", "", "", "", "ZQWL-BLT-101"])
    ws.append(["项目名称：正奇未来城项目"])
    ws.append(["送货地址：广东省惠州市博罗县湖镇镇响水埔头工业区亚银镜业科技博罗生产基地   收货人:吴金龙   13553416268"])
    ws.append(["供应商：佛山市中融昊特玻璃有限公司         联系人：黄翠琼         联系电话：13431659556"])
    ws.append([
        "材料名称", "规格型号(mm)", "单位", "总需用量", "累计供货量", "本次计划量",
        "单价", "金额", "材料加工及技术参数要求", "计划到货时间", "备注", "使用位置",
    ])
    ws.append([
        "玻璃", "详见提料单ZQWL-BLT-101", "", "", "", "",
        "", "", "", SERIAL_20260515, "", "1A栋",
    ])
    ws.append(["项目生产技术员"])
    ws.append(["项目商务经理"])
    ws.append(["项目经理"])
    out = path / "表头.xlsx"
    wb.save(out)
    return out


def _build_takeoff_xlsx(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "1"
    ws.append(["玻 璃 提 料 单"])
    ws.append(["工程名称", "正奇未来城", "工程编号", "", "对应图纸编号", "", "配套表"])
    ws.append(["项目名称", "1A#1F~6F", "提料单编号", "ZQWL-BLT-101", "应用部位", "1A#1F~6F", "共 2 页，第 1 页"])
    ws.append([
        "序号", "玻璃编号", "加工图", "外片尺寸", "", "", "数量（块）", "", "",
        "玻璃配置", "", "", "", "铝合金U槽", "", "", "面积（m2）", "", "发运地", "备注",
    ])
    ws.append([
        "", "", "", "W", "×", "H", "理论", "备料", "总数",
        "", "", "", "", "单块玻璃数量", "总数", "U槽长度", "单块面积", "合计面积", "", "",
    ])
    ws.append([
        1, "BL01", "ZQWL-BLJG-QL-01", 1736.6, "×", 1161, 80, 0, 80,
        "6Low-E+16A+6mm钢化中空玻璃\n(色号：信义双银DG4119LOW)", "", "", "",
        1, 80, 1695.6, 2.0161926, 161.295408, "AZ", "玻璃需均质处理",
    ])
    ws.append([
        2, "BL02", "ZQWL-BLJG-QL-02", 1308.3, "×", 1161, 2, 0, 2,
        "6Low-E+16A+6mm钢化中空玻璃\n(色号：信义双银DG4119LOW)", "", "", "",
        1, 2, 1267.3, 1.5189363, 3.0378726, "AZ", "",
    ])
    ws.append([
        "本页合计", "", "", "", "", "", "", "", 82, "", "", "", "", "", 82, "", "", 164.3332806, "", "",
    ])
    ws.append(["技术要求", "1、产品发运地代码：现场库房（KF）；安装队（AZ）；加工厂（GC）；"])
    ws.append(["", "2、附上材质报告、复检报告、合格证、质量证明书等质量证明资料及货单随车。"])
    ws.append(["", "3、内外片玻璃都打上3C标志+加条码；"])
    ws.append(["索引", "变更单号", "更改签字"])
    ws.append(["", "设计：", "校对：", "审核：", "批准："])
    # 同一文件带一张原始提料表（无「发运地」表头，应跳过）
    ws2 = wb.create_sheet("Sheet1")
    ws2.append(["", "ITEM", "加工图", "W", "H", "玻璃配置", "u槽数量", "计数"])
    ws2.append(["", "E-BL301-01", "ZQWL-BLJG301", 1466, 2284, "8Low-E+16A+8mm钢化中空玻璃", 2, 389])
    out = path / "提料单.xlsx"
    wb.save(out)
    return out


@pytest.fixture()
def plan_xlsx(tmp_path):
    return _build_plan_xlsx(tmp_path)


@pytest.fixture()
def takeoff_xlsx(tmp_path):
    return _build_takeoff_xlsx(tmp_path)


# ---------- 批次采购计划表 ----------

def test_plan_labels_and_contacts(plan_xlsx):
    p = parse_procure_plan(str(plan_xlsx))
    assert p.form_no == "ZQWL-BLT-101"
    assert p.project_name == "正奇未来城项目"
    assert p.receiver == "吴金龙"
    assert p.receiver_phone == "13553416268"
    assert "亚银镜业科技博罗生产基地" in p.delivery_address
    assert "吴金龙" not in p.delivery_address  # 收货人别混进地址
    assert p.supplier == "佛山市中融昊特玻璃有限公司"
    assert p.supplier_contact == "黄翠琼"
    assert p.supplier_phone == "13431659556"


def test_plan_row_values(plan_xlsx):
    p = parse_procure_plan(str(plan_xlsx))
    assert p.material_name == "玻璃"
    assert p.spec_text == "详见提料单ZQWL-BLT-101"
    assert p.arrival_date == "2026-05-15"  # 46157
    assert p.usage_position == "1A栋"
    assert p.warnings == []


def test_plan_receiver_without_label(tmp_path):
    """没写「收货人:」的版式（阳台栏杆表头）：人名直接跟在地址后面。"""
    wb = Workbook()
    ws = wb.active
    ws.append(["", "", "", "", "", "", "", "", "表格编号"])
    ws.append(["", "", "", "", "", "", "", "", "ZQWL-BLT-YT-003"])
    ws.append(["项目名称：正奇未来城项目"])
    ws.append(["送货地址：深圳市坪山区深汕路坪山段272号中建七局正奇未来城项目部    文敬     18570044064"])
    ws.append(["供应商：佛山市中融昊特玻璃有限公司         联系人：黄翠琼         联系电话：13431659556"])
    ws.append(["材料名称", "规格型号(mm)", "单位", "总需用量", "累计供货量", "本次计划量", "单价", "金额", "计划到货时间", "使用位置"])
    ws.append(["玻璃", "详见提料单ZQWL-BLT-YT-003", "", "", "", "", "", "", 46142, "1A栋"])
    out = tmp_path / "表头2.xlsx"
    wb.save(out)
    p = parse_procure_plan(str(out))
    assert p.receiver == "文敬"
    assert p.receiver_phone == "18570044064"
    assert p.delivery_address.endswith("正奇未来城项目部")
    assert "文敬" not in p.delivery_address


def test_plan_no_header_returns_warning(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["随便一张表"])
    out = tmp_path / "别的.xlsx"
    wb.save(out)
    p = parse_procure_plan(str(out))
    assert p.form_no == ""
    assert p.warnings and any("表头" in w for w in p.warnings)


# ---------- 玻璃提料单 ----------

def test_takeoff_header_fields(takeoff_xlsx):
    t = parse_glass_takeoff(str(takeoff_xlsx))
    assert t.takeoff_no == "ZQWL-BLT-101"
    assert t.project_name == "1A#1F~6F"
    assert t.application == "1A#1F~6F"
    assert t.page_info == "共 2 页，第 1 页"
    assert len(t.lines) == 2


def test_takeoff_lines_content(takeoff_xlsx):
    t = parse_glass_takeoff(str(takeoff_xlsx))
    first = t.lines[0]
    assert first.seq == 1
    assert first.glass_no == "BL01"
    assert first.drawing_no == "ZQWL-BLJG-QL-01"
    assert first.width_mm == pytest.approx(1736.6)
    assert first.height_mm == pytest.approx(1161)
    assert first.qty_theory == 80 and first.qty_spare == 0 and first.qty_total == 80
    assert "6Low-E+16A+6" in first.product_config
    assert first.u_qty_per == 1 and first.u_total == 80
    assert first.u_len_mm == pytest.approx(1695.6)
    assert first.piece_area_m2 == pytest.approx(2.0161926)
    assert first.total_area_m2 == pytest.approx(161.295408)
    assert first.dispatch == "AZ"
    assert first.remark == "玻璃需均质处理"
    second = t.lines[1]
    assert second.glass_no == "BL02" and second.qty_total == 2 and second.remark == ""


def test_takeoff_totals_and_tech_notes(takeoff_xlsx):
    t = parse_glass_takeoff(str(takeoff_xlsx))
    assert t.total_qty == 82
    assert t.total_area_m2 == pytest.approx(164.3332806)
    assert t.warnings == []  # 明细行面积合计与「本页合计」相符
    assert any("发运地代码" in n for n in t.tech_notes)
    assert any("3C标志" in n for n in t.tech_notes)


def test_takeoff_area_mismatch_warns(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "1"
    ws.append(["项目名称", "2C#", "提料单编号", "ZQWL-BLT-423", "应用部位", "破损玻璃"])
    ws.append(["序号", "玻璃编号", "加工图", "外片尺寸", "", "", "数量（块）", "", "", "玻璃配置", "", "", "", "铝合金U槽", "", "", "面积（m2）", "", "发运地", "备注"])
    ws.append(["", "", "", "W", "×", "H", "理论", "备料", "总数", "", "", "", "", "单块玻璃数量", "总数", "U槽长度", "单块面积", "合计面积", "", ""])
    ws.append([1, "BL01", "ZQWL-BLJG-QL-01", 1000, "×", 2000, 2, 0, 2, "6Low-E+16A+6mm钢化中空玻璃", "", "", "", 1, 2, 1000, 2.0, 4.0, "AZ", ""])
    ws.append(["本页合计", "", "", "", "", "", "", "", 2, "", "", "", "", "", 2, "", "", 9.9, "", ""])
    out = tmp_path / "面积对不上.xlsx"
    wb.save(out)
    t = parse_glass_takeoff(str(out))
    assert t.warnings and any("不符" in w for w in t.warnings)


def test_takeoff_no_header_returns_warning(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["不是提料单"])
    out = tmp_path / "别的.xlsx"
    wb.save(out)
    t = parse_glass_takeoff(str(out))
    assert t.lines == []
    assert t.warnings and any("表头" in w for w in t.warnings)
