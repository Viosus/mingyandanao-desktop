"""合同 PDF 要读完所有页（2026-09-14）。

在此之前 `bll/parsers/pdf_contract._parse_page` 写死 `pdf.pages[0]`，
**多页合同第 2 页起的明细根本没进过系统**——不是定位不到，是数据从来没读出来过，
而界面上没有任何一句话提过这件事。

真实样例里只有单页合同（`samples/26.8.17金昌达合同带料钢均质夹胶.pdf`），
所以多页那条路用 reportlab 现造一份双页合同来验。造的版式刻意踩三个跨页状态：

    第 1 页：抬头 + 表头「编号 高度H…」+ 产品名称分组 + 2 行明细（**没有合计**）
            + 右栏「加工要求：」（真实合同就是这样横向分两栏的）
    第 2 页：**不重印表头、也没有右栏**，直接 2 行明细 + 合计 + 付款方式

少任何一个状态，第 2 页就整页丢：
- 没有 `in_body` → 续页 body_top 为 0，明细被整页跳过；
- 没有 `config` → 续页明细的产品名称为空；
- 没有 `table_done` → 合计后面的付款方式行被当成第 5 行明细；
- 没有 `right_x` 跨页沿用 → 续页没有「加工要求」这个词，分栏退回页宽 65%，
  **把最右边的「金 额」列切进右栏丢掉**（造这份夹具时实测踩到：金额与合计
  全跑进了 requirements_text，四行明细一行都认不出来）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.parsers.pdf_contract import (  # noqa: E402
    _parse_page,
    is_contract_pdf,
    parse_contract_pdf,
    parse_material_list_pdf,
)

SAMPLE = ROOT / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf"

_CONFIG = "19mm超白钢化均质+1.52SGP（透明）+19mm超白钢化均质"


def _two_page_contract(path: Path) -> Path:
    """造一份双页加工承揽合同。**第 2 页不重印表头**——真实续页就是这样。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from bll.formats.pdf_cn import register_cjk_font

    font, _ = register_cjk_font()
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont(font, 9)

    def line(y, *cells):
        x = 40
        for text, width in cells:
            c.drawString(x, y, str(text))
            x += width

    # ── 第 1 页 ──
    line(800, ("锦绣前程玻璃有限责任公司加工承揽合同", 0))
    line(786, ("供方：锦绣前程玻璃有限责任公司", 0))
    line(772, ("需方：河北金昌达玻璃制品有限公司", 300), ("合同号：20260818051-9", 0))
    line(758, ("订货时间：2026 年 08月 17日", 220), ("交货时间: 2026 年 08月 25日", 0))
    line(744, ("编号", 46), ("高度H（mm）", 70), ("宽度W（mm）", 70), ("数 量/片", 56),
         ("面积/㎡", 60), ("单价 元/㎡", 66), ("金 额/元", 0))
    line(730, (f"产品名称：{_CONFIG}", 0))
    line(716, ("", 46), (7920, 70), (2415, 70), (1, 56), (19.1268, 60),
         ("610.00", 66), (11667.35, 0))
    line(702, ("", 46), (7920, 70), (3063, 70), (5, 56), (121.2948, 60),
         ("610.00", 66), (73989.83, 0))
    # 右栏：真实合同的「加工要求」块。分栏位置就是靠这个词定出来的
    c.drawString(500, 730, "加工要求：")
    c.drawString(500, 716, "钢化：打客户自带标；")
    c.showPage()

    # ── 第 2 页：不重印表头，直接接着列明细 ──
    c.setFont(font, 9)
    line(800, ("", 46), (1320, 70), (9610, 70), (1, 56), (12.6852, 60),
         ("610.00", 66), (7737.97, 0))
    line(786, ("", 46), (2000, 70), (1000, 70), (2, 56), (4.0, 60),
         ("610.00", 66), (2440.0, 0))
    line(760, ("合 计", 172), (9, 56), (157.1068, 60), ("", 66), (95835.15, 0))
    line(746, ("付款方式", 100), ("预付定金: 0.00", 200),
         ("提(送)货前应结算货款： 95835.15", 0))
    c.save()
    return path


@pytest.fixture
def two_pages(tmp_path):
    return _two_page_contract(tmp_path / "双页合同.pdf")


def test_second_page_details_are_read_at_all(two_pages) -> None:
    """最要紧的一条：第 2 页那两行以前**一行都读不出来**。"""
    _contract, rows = _parse_page(two_pages)
    assert len(rows) == 4, f"四行明细要全读到，实际 {len(rows)} 行"
    assert [r.page_no for r in rows] == [1, 1, 2, 2]
    assert [r.width_mm for r in rows] == [2415.0, 3063.0, 9610.0, 1000.0]


def test_grouping_carries_across_the_page_break(two_pages) -> None:
    """「产品名称：…」印在第 1 页，第 2 页的行属于同一个分组。"""
    _contract, rows = _parse_page(two_pages)
    assert all(r.product_config == _CONFIG for r in rows), \
        "续页明细的产品名称不该是空的"


def test_totals_come_from_the_last_page(two_pages) -> None:
    """合计印在第 2 页——以前连这一页都没读，合计自然是空的。"""
    contract, _rows = _parse_page(two_pages)
    assert contract.total_area_m2 == pytest.approx(157.1068)
    assert contract.total_amount == pytest.approx(95835.15)
    assert contract.deposit == pytest.approx(0.0)
    assert contract.balance_due == pytest.approx(95835.15)


def test_header_fields_still_come_from_page_one(two_pages) -> None:
    contract, _rows = _parse_page(two_pages)
    # 纸面合同上的合同号彻底不读（2026-10-23 只用订单号）：`Contract` 上没有这一格
    assert not hasattr(contract, "contract_no")
    assert contract.supplier == "锦绣前程玻璃有限责任公司"
    assert contract.customer == "河北金昌达玻璃制品有限公司"
    assert contract.order_date == "2026-08-17" and contract.delivery_date == "2026-08-25"


def test_nothing_after_the_total_is_mistaken_for_a_detail_row(two_pages) -> None:
    """合计之后的付款方式行不许被当成第 5 行明细。"""
    _contract, rows = _parse_page(two_pages)
    assert len(rows) == 4


def test_the_whole_thing_reaches_the_contract_and_the_material_list(two_pages) -> None:
    contract = parse_contract_pdf(two_pages)
    assert len(contract.price_rows) == 1, "四行同一配置同一单价，并成一个价档行"
    assert contract.price_rows[0].area_m2 == pytest.approx(157.1068)

    ml = parse_material_list_pdf(two_pages)
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert len(lines) == 4
    assert ml.sheets[0].total_qty == 9


def test_is_contract_pdf_still_only_needs_the_first_page(two_pages) -> None:
    assert is_contract_pdf(two_pages)


@pytest.mark.skipif(not SAMPLE.is_file(), reason="要真实样例合同")
def test_the_real_single_page_contract_is_byte_for_byte_unchanged() -> None:
    """单页合同的行为必须逐字不变——多页支持不许把已经对的那条路改坏。"""
    contract, rows = _parse_page(SAMPLE)
    assert not hasattr(contract, "contract_no")              # 合同号不读（2026-10-23）
    assert contract.supplier == "锦绣前程玻璃有限责任公司"
    assert contract.customer == "河北金昌达玻璃制品有限公司"
    assert contract.order_date == "2026-08-17" and contract.delivery_date == "2026-08-25"
    assert contract.pickup_method == "自提"
    assert contract.total_area_m2 == pytest.approx(153.1068)
    assert contract.total_amount == pytest.approx(93395.15)
    assert contract.deposit == pytest.approx(0.0)
    assert contract.balance_due == pytest.approx(93395.15)
    assert len(rows) == 3 and [r.page_no for r in rows] == [1, 1, 1]
    assert [r.width_mm for r in rows] == [2415.0, 3063.0, 9610.0]
