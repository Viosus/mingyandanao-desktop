"""合同 PDF 的识别与解析（真实单据金标准）。

2026-09-07 用户报「补上合同和料单的功能没有正常的运作」时查到的第三个面：
`bll/sources/importer` 对 PDF 只有一条路——`doc_kind == "task_sheet" or fmt == "pdf_text"`
全部丢给生产任务单解析器。于是真实的合同 PDF `26.8.17金昌达合同带料钢均质夹胶.pdf`
（文件名里明明写着「合同」）被存成**一张 0 明细行的空壳生产任务单**：库里凭空多一张
不存在的任务单，合同一个字段都没进去。这比读不出更糟，故这里逐字段锁死。

数值取自单据原件，可人工复核：
    7920×2415×1 = 19.1268 ㎡、7920×3063×5 = 121.2948 ㎡、1320×9610×1 = 12.6852 ㎡
    合计 153.1068 ㎡ / 93,395.15 元（= 140.4216 + 12.6852 ㎡，85,657.18 + 7,737.97 元）

samples/ 不进 git：本机无样例时跳过。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "samples"
CONTRACT_PDF = SAMPLES / "26.8.17金昌达合同带料钢均质夹胶.pdf"
TASK_SHEET_PDF = SAMPLES / "ReportServer.pdf"

pytestmark = pytest.mark.skipif(
    not CONTRACT_PDF.is_file(), reason="本机无金昌达合同样例"
)


def test_recognised_as_contract_not_task_sheet():
    from bll.parsers.pdf_contract import is_contract_pdf

    assert is_contract_pdf(CONTRACT_PDF) is True


@pytest.mark.skipif(not TASK_SHEET_PDF.is_file(), reason="本机无任务单样例")
def test_task_sheet_pdf_is_not_mistaken_for_a_contract():
    """真正的生产任务单不许被新分支抢走——原来那条路必须还在。"""
    from bll.parsers.pdf_contract import is_contract_pdf

    assert is_contract_pdf(TASK_SHEET_PDF) is False


def test_header_fields():
    from bll.parsers.pdf_contract import parse_contract_pdf

    c = parse_contract_pdf(CONTRACT_PDF)

    assert not hasattr(c, "contract_no")  # 2026-10-23：纸面合同号不读（用户「只用订单号」）
    assert c.supplier == "锦绣前程玻璃有限责任公司"
    assert c.customer == "河北金昌达玻璃制品有限公司"
    assert c.order_date == "2026-08-17"
    assert c.delivery_date == "2026-08-25"
    assert c.pickup_method == "自提"


def test_price_rows_merged_from_pieces():
    from bll.parsers.pdf_contract import parse_contract_pdf

    c = parse_contract_pdf(CONTRACT_PDF)

    assert len(c.price_rows) == 2
    first, second = c.price_rows
    assert first.product_config.startswith("19mm超白钢化均质")
    assert first.unit_price == 610.0
    assert first.area_m2 == pytest.approx(140.4216)
    assert first.amount == pytest.approx(85657.18, abs=0.01)
    assert second.product_config.startswith("10mm超白钢化均质")
    assert second.area_m2 == pytest.approx(12.6852)
    # 并档面积/金额之和 = 合同「合计」行的原值（合计取原值，不由价档重算）
    assert sum(r.area_m2 for r in c.price_rows) == pytest.approx(c.total_area_m2)
    assert sum(r.amount for r in c.price_rows) == pytest.approx(c.total_amount, abs=0.01)


def test_totals_and_payment():
    from bll.parsers.pdf_contract import parse_contract_pdf

    c = parse_contract_pdf(CONTRACT_PDF)

    assert c.total_area_m2 == pytest.approx(153.1068)
    assert c.total_amount == pytest.approx(93395.15)
    assert c.deposit == 0.0
    assert c.balance_due == pytest.approx(93395.15)


def test_right_column_notes_do_not_leak_into_the_table():
    """右栏「加工要求」和明细行在版面上交错——按整行读会把注释拼进明细。"""
    from bll.parsers.pdf_contract import parse_contract_pdf

    c = parse_contract_pdf(CONTRACT_PDF)

    assert "客户提供已切磨打孔好的原片和胶片" in c.requirements_text
    assert "均质：均质处理" in c.requirements_text
    for row in c.price_rows:
        assert "钢化：打客户自带标" not in row.product_config
        assert "成品质量符合国标" not in row.product_config
    assert c.terms_text.startswith("备注：1.")
    assert "不予退货" in c.terms_text


def test_piece_detail_also_readable_as_a_material_list():
    """客户只给了合同这一份文件时，逐片明细要能当料单读出来供核对用。"""
    from bll.parsers.pdf_contract import parse_material_list_pdf

    ml = parse_material_list_pdf(CONTRACT_PDF)

    assert len(ml.sheets) == 1
    lines = ml.sheets[0].lines
    assert len(lines) == 3
    assert [ln.qty for ln in lines] == [1, 5, 1]
    assert ml.sheets[0].total_qty == 7
    assert ml.sheets[0].total_area_m2 == pytest.approx(153.1068)
    assert ml.has_price is True
    assert lines[0].total_area_m2 == pytest.approx(19.1268)
