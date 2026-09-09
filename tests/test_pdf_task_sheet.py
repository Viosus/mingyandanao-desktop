"""生产任务单 PDF 解析器金标准测试（对 samples/ReportServer.pdf 380 页实测口径）。

口径（2026-08-26 实测拍板）：
- 一页一 TaskSheet，不跨页合并；跨页任务单的续页可能无明细行（合计在首页）或
  无备注（备注在末页），故「页内数量平帐」只对非跨页页断言；
- 面积/周长列是行合计口径，解析器已按 qty 归一到每片（除法舍入），公式容差放到 0.015/0.025；
- samples/ 不进 git：本套测试要求本机存在样例文件，缺失时跳过。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PDF = ROOT / "samples" / "ReportServer.pdf"

pytestmark = pytest.mark.skipif(not PDF.is_file(), reason="本机无样例 ReportServer.pdf")

# 跨页任务单涉及的页（合计覆盖整单而本页只有部分明细，或本页无明细/无备注）
_CROSS_PAGE_QTY = {37, 41, 45, 190, 192, 206, 236, 291}
_NO_LINE_PAGES = {207, 233, 237, 281}


@pytest.fixture(scope="module")
def sheets():
    from bll.parsers.pdf_task_sheet import parse_task_sheets

    return parse_task_sheets(PDF)


def test_page_count(sheets) -> None:
    assert len(sheets) == 380


def test_task_no_format(sheets) -> None:
    for s in sheets:
        assert re.fullmatch(r"JX\d{9}\.\d+", s.task_no), f"页 {s.page_no} 单号异常: {s.task_no!r}"


def test_quality_grade_distribution(sheets) -> None:
    from collections import Counter

    grades = Counter(s.quality_grade for s in sheets)
    assert grades == {"B": 174, "C": 157, "D": 32, "A": 17}


def test_page4_gold(sheets) -> None:
    s = sheets[3]
    assert s.task_no == "JX260801004.1"
    assert s.customer == "北京孙建峰"
    assert s.salesman == "邱爽"
    assert s.packaging == "不需包装"
    assert s.product_name == "19mm超白钢化"
    assert s.process_flow == ["切割", "磨边", "打孔", "钢化", "包装"]
    assert s.order_date == "2026-08-01"
    assert s.delivery_date == "2026-08-08"
    assert len(s.lines) == 2
    by_no = {ln.glass_no: ln for ln in s.lines}
    assert set(by_no) == {"R5夹1孔", "L5夹1孔"}
    for ln in s.lines:
        assert ln.width_mm == 989.5
        assert ln.height_mm == 3259.0
        assert ln.qty == 1
        assert ln.area_m2 == 3.22
        assert ln.perimeter_m == 8.5
    assert s.total_qty == 2
    assert s.total_area_m2 == 6.44
    assert s.total_perimeter_m == 17.0
    remark_lines = s.remark_raw.splitlines()
    assert any(line.startswith("切割：") for line in remark_lines)
    assert any(line.startswith("磨边：") for line in remark_lines)


def test_area_perimeter_formulas(sheets) -> None:
    """全 380 页每明细行的面积/周长公式核验（每片口径；行合计除 qty 有舍入）。"""
    checked = 0
    for s in sheets:
        for ln in s.lines:
            if not (ln.width_mm and ln.height_mm):
                continue
            if ln.area_m2 is not None:
                diff = abs(round(ln.width_mm * ln.height_mm / 1e6, 2) - ln.area_m2)
                assert diff <= 0.015, f"页 {s.page_no} {ln.glass_no} 面积差 {diff}"
                checked += 1
            if ln.perimeter_m is not None:
                diff = abs(round(2 * (ln.width_mm + ln.height_mm) / 1000, 2) - ln.perimeter_m)
                assert diff <= 0.025, f"页 {s.page_no} {ln.glass_no} 周长差 {diff}"
    assert checked > 1500  # 1653 行的绝大多数应可核验


def test_page_qty_reconcile(sheets) -> None:
    """非跨页页：合计数量 == Σ 行数量。跨页任务单的页豁免（合计覆盖整单）。"""
    for s in sheets:
        if s.page_no in _CROSS_PAGE_QTY or s.page_no in _NO_LINE_PAGES:
            continue
        if s.total_qty is None or not s.lines:
            continue
        if any(ln.qty is None for ln in s.lines):
            continue
        assert sum(ln.qty for ln in s.lines) == s.total_qty, f"页 {s.page_no} 数量不平"


def test_lines_present(sheets) -> None:
    """除已知跨页续页外每页都应有明细行。"""
    for s in sheets:
        if s.page_no in _NO_LINE_PAGES:
            continue
        assert s.lines, f"页 {s.page_no} 无明细行"


def test_remark_prefix_coverage(sheets) -> None:
    """备注块拆条抽查：全库备注按 split_remark_block 拆条后，工序前缀覆盖主要类别。"""
    from bll.remarks.split import split_remark_block

    seen: set[str] = set()
    for s in sheets:
        for e in split_remark_block(s.remark_raw):
            if e.process:
                seen.add(e.process)
    assert {"切割", "磨边", "钢化", "包装", "中空", "夹层", "彩釉", "打孔"} <= seen
