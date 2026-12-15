"""XLS 解析器金标准测试（真实样例逐格核对，2026-08-26）。

金标准来自 samples/ 真实单据人工核对：
- 带价料单 5 表，总片数 52+54+22+20+46=194，五表总面积之和≈1283.86；
- 分单版与带价版内容逐格相同但无单价列；
- 合同 8 个价档 + 2 条附加计费；合计/定金/余款源文件真值为 622384.45 / 19000 / 603384.45
  （口头说的 622384/603384 是抹分约数；铁律 3 保留原值，断言按真值 ±0.01）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.probes_column_map import read_contract            # noqa: E402
from tests.probes_column_map import read as parse_material_list     # noqa: E402
from tests.probes_column_map import read as read_customer     # noqa: E402 - 客户料单经 column_map（2026-12-15）

PRICED_XLS = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
NOPRICE_XLS = (
    ROOT / "samples" / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
    / "T6-01 玻璃提料单-分单-0804.xls"
)
CONTRACT_XLS = ROOT / "samples" / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"


@pytest.fixture(scope="module")
def priced():
    return read_customer(PRICED_XLS)


@pytest.fixture(scope="module")
def noprice():
    return read_customer(NOPRICE_XLS)


@pytest.fixture(scope="module")
def contract():
    return read_contract(str(CONTRACT_XLS))


# ---------- 带价料单 ----------

def test_priced_sheets_and_totals(priced):
    assert priced.has_price is True
    assert [s.sheet_name for s in priced.sheets] == [
        "1-玻璃单", "2-南楼首层玻璃单", "3-北楼首层玻璃单", "4-南立面玻璃", "5-东北角二层玻璃",
    ]
    assert [s.total_qty for s in priced.sheets] == [52, 54, 22, 20, 46]
    assert sum(s.total_qty for s in priced.sheets) == 194
    # 每表明细行 qty 之和 == 表内总计行数量（明细无漏行）
    for s in priced.sheets:
        assert sum(line.qty for line in s.lines) == s.total_qty
    total_area = sum(s.total_area_m2 for s in priced.sheets)
    assert total_area == pytest.approx(1283.86, abs=0.01)


def test_priced_lines_content(priced):
    for s in priced.sheets:
        assert s.project_name.startswith("昌平区北七家镇歇甲庄村")
        assert s.notes and s.notes[0].startswith("备注：")
        for line in s.lines:
            assert line.glass_no.startswith("BL-")
            assert line.unit_price is not None and line.unit_price > 0
            assert isinstance(line.qty, int) and line.qty >= 1
    first = priced.sheets[0].lines[0]
    assert first.glass_no == "BL-101"
    assert first.width_mm == pytest.approx(1736.0)
    assert first.height_mm == pytest.approx(4653.8)
    assert first.unit_price == pytest.approx(570.0)
    assert first.drawing_no == "BLJG-101"
    assert first.frame_drawing_no == "FKJG-101"


def test_piece_area_consistency(priced, noprice):
    """每行 |单件面积 − W*H/1e6| < 0.001（两个版本都验）。"""
    for doc in (priced, noprice):
        for s in doc.sheets:
            for line in s.lines:
                calc = line.width_mm * line.height_mm / 1e6
                assert abs(line.piece_area_m2 - calc) < 0.001, (s.sheet_name, line.glass_no)


# ---------- 分单版（下车间，无单价列） ----------

def test_noprice_matches_priced(priced, noprice):
    assert noprice.has_price is False
    assert len(noprice.sheets) == len(priced.sheets)
    for sp, sn in zip(priced.sheets, noprice.sheets):
        assert sn.sheet_name == sp.sheet_name
        assert len(sn.lines) == len(sp.lines)
        assert sn.total_qty == sp.total_qty
        for line in sn.lines:
            assert line.unit_price is None
    # 逐行编号一致（内容逐格相同，仅删单价列）
    for sp, sn in zip(priced.sheets, noprice.sheets):
        assert [ln.glass_no for ln in sn.lines] == [ln.glass_no for ln in sp.lines]


# ---------- 合同 ----------

def test_contract_head(contract):
    assert not hasattr(contract, "contract_no")  # 2026-10-23：纸面合同号不读（用户「只用订单号」）
    assert contract.supplier == "锦绣前程玻璃有限责任公司"
    assert contract.customer == "山东冠鲁百川幕墙有限公司"
    assert contract.order_date == "2026-08-14"
    assert contract.delivery_date == "2026-09-04"
    assert contract.pickup_method == "自提"
    assert contract.project_name.startswith("昌平区北七家镇歇甲庄村")
    assert "加工要求" in contract.requirements_text
    assert contract.terms_text.startswith("备注：1.")


def test_contract_price_and_money(contract):
    assert len(contract.price_rows) == 8
    for row in contract.price_rows:
        assert row.product_config
        assert "尺寸见料单" in row.size_tier
        assert row.area_m2 is not None and row.unit_price is not None and row.amount is not None
    assert contract.total_area_m2 == pytest.approx(1283.86, abs=0.01)
    # 源文件真值 622384.45 / 603384.45（不抹分）
    assert contract.total_amount == pytest.approx(622384.45, abs=0.01)
    assert contract.deposit == pytest.approx(19000)
    assert contract.balance_due == pytest.approx(603384.45, abs=0.01)

    assert len(contract.extra_rows) == 2
    frame, cut = contract.extra_rows
    assert frame.qty == pytest.approx(156.55)
    assert frame.unit == "米"
    assert frame.unit_price == pytest.approx(15)
    assert frame.amount == pytest.approx(2348.25)
    assert cut.qty == pytest.approx(4)
    assert cut.unit == "个"
    assert cut.unit_price == pytest.approx(30)
    assert cut.amount == pytest.approx(120)


def test_contract_area_reconciles_with_material(contract, priced):
    """对账：合同各价档面积 == 带价料单按单价分组的总面积（±0.01）。"""
    material_by_price: dict[float, float] = {}
    for s in priced.sheets:
        for line in s.lines:
            material_by_price[line.unit_price] = (
                material_by_price.get(line.unit_price, 0.0) + line.total_area_m2
            )
    contract_by_price = {row.unit_price: row.area_m2 for row in contract.price_rows}
    # 8 个价档单价互不相同，才能按单价一一对账
    assert len(contract_by_price) == len(contract.price_rows)
    assert set(contract_by_price) == set(material_by_price)
    for price, contract_area in contract_by_price.items():
        assert contract_area == pytest.approx(material_by_price[price], abs=0.01), price


# ---------- 武清员工尺寸表（2026-11-09 比对组「天津武清区示范区」，同日复核） ----------

WUQING_DIR = ROOT / "docs" / "比对组" / "天津武清区示范区"
WUQING_XLSX = WUQING_DIR / "天津武清区示范区.xlsx"
WUQING_FIRST = WUQING_DIR / "武清区示范区第一批东立面，下沉庭院.xlsx"


def test_wuqing_size_table_default_and_check_reads():
    """真表：缺省（导入、整理、报价、收件箱）照旧 155 行、合计下面那 11 片 S 弧不收；核对框那一读（with_unsized=True）
    1104 那张多出这 11 片（排在表尾、宽高面积空着、配置是合并格里的「…S弧」），别的表一行不多；两种读法都没有提醒。
    「弯钢半径」那一列写成「R1578」读成半径（2026-11-09），平的那几片没有半径。"""
    if not WUQING_XLSX.is_file():
        pytest.skip("武清那份员工尺寸表不在这台机器上（docs/ 不进 git）")
    plain = parse_material_list(str(WUQING_XLSX))
    assert [len(s.lines) for s in plain.sheets] == [39, 68, 38, 10]
    assert plain.warnings == []
    checked = parse_material_list(str(WUQING_XLSX), with_unsized=True)
    assert [len(s.lines) for s in checked.sheets] == [39, 79, 38, 10]
    assert checked.warnings == []
    s_arcs = checked.sheets[1].lines[68:]
    assert [ln.glass_no for ln in s_arcs] == ["栏杆-05", "栏杆-09", "栏杆-12", "栏杆-16", "栏杆-18", "栏杆-24",
                                               "栏杆-29", "栏杆-36", "栏杆-41", "栏杆-44", "栏杆-46"]
    assert all((ln.width_mm, ln.height_mm, ln.total_area_m2, ln.qty) == (None, None, None, 1) for ln in s_arcs)
    assert all(ln.product_config.endswith("S弧") for ln in s_arcs)
    # 合计上面那几行两种读法逐字一样
    assert [ln.model_dump() for ln in checked.sheets[1].lines[:68]] == [ln.model_dump() for ln in plain.sheets[1].lines]
    by_no = {ln.glass_no: ln for s in plain.sheets for ln in s.lines}
    assert by_no["示范区1F-立面玻璃6"].radius_mm == 1578.0
    assert by_no["1F玻璃-10A"].radius_mm == 8654.6
    assert by_no["示范区1F-立面玻璃1"].radius_mm is None
    if WUQING_FIRST.is_file():
        first_plain = parse_material_list(str(WUQING_FIRST))
        first_checked = parse_material_list(str(WUQING_FIRST), with_unsized=True)
        assert first_checked.model_dump() == first_plain.model_dump()


GROUP2_CONTRACT = (ROOT / "docs" / "比对组" / "组2"
                   / "加工承揽合同_广东新华强玻璃科技有限公司_无合同号_20261016_175204.xlsx")


def test_group2_contract_glass_below_the_first_total():
    """真表（2026-11-09 第三轮，复核 sheets2 新问题第 3 条）：组2 那份合同把第二份委外单的玻璃 26101220.002.1（2296×7600）
    排在第一个「总计」下面，原先两种读法都丢。核对框那一读（with_unsized=True）照收：宽高照留、数量那一格原件空着就记空、
    不继承上面那组的产品名称；缺省读法照旧只有第一片。"""
    if not GROUP2_CONTRACT.is_file():
        pytest.skip("组2 那份合同不在这台机器上（docs/ 不进 git）")
    plain = parse_material_list(str(GROUP2_CONTRACT))
    assert [ln.glass_no for s in plain.sheets for ln in s.lines] == ["26100989.004.1"]
    checked = parse_material_list(str(GROUP2_CONTRACT), with_unsized=True)
    lines = [ln for s in checked.sheets for ln in s.lines]
    assert [ln.glass_no for ln in lines] == ["26100989.004.1", "26101220.002.1"]
    assert lines[0].model_dump() == plain.sheets[0].lines[0].model_dump()
    second = lines[1]
    assert (second.height_mm, second.width_mm, second.qty, second.total_area_m2, second.product_config) == (
        2296.0, 7600.0, None, 17.4496, "")
    assert checked.warnings == [] and plain.warnings == []
