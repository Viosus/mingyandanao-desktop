"""ERP 新的两种任务单打印版式（2026-12-07）：「任务单尺寸合并」（成品）与「任务单单片明细表」（半成品 A片 / B片）。

原先 `bll/parsers/pdf_task_sheet.py` 照 ReportServer 版式写死列位、表头要有「订序」，这两种一行明细都读不出
（项目名称还吞进「内勤制单：张浩雨」，单片那份号读成空）。这里两套：
- 照新版式现画几页（reportlab，进 git）：列位照表头定、内勤制单不进业务员、单片页记 `semi_piece`、
  跨页那一行 ERP 重印的那一份去掉、导入时单片页不存成任务单；
- `docs/车间/` 里王德石 12-07 打的 19 份真单（客户数据不进 git，没有就跳过）：每张单读出的数量、面积 = 它自己印的合计。
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers import pdf_task_sheet as pts  # noqa: E402

REAL = ROOT / "docs" / "车间"
REAL_PDFS = sorted(REAL.glob("任务单*.pdf")) if REAL.is_dir() else []
needs_real = pytest.mark.skipif(not REAL_PDFS, reason="docs/车间 的真单据不在（客户数据，不进 git）")

H = 841.89
#: 尺寸合并那份的竖线与列序（照真单量的）
MERGED = ([11.2, 73.5, 124.5, 175.5, 222.8, 277.5, 339.0, 449.2, 515.2, 582.0],
          ["宽（弧长）", "高", "数量", "面积", "楼层编号", "周长", "流程卡", "加工要求", "备注"])
#: 单片明细表：楼层编号挪到流程卡后面
SEMI = ([13.5, 68.2, 114.0, 153.8, 204.8, 266.2, 383.2, 462.0, 525.0, 577.5],
        ["宽（弧长）", "高", "数量", "面积", "周长", "流程卡", "楼层编号", "加工要求", "备注"])


def _font(c) -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception:      # noqa: BLE001
        pytest.skip("reportlab 注册不上 STSong-Light")
    return "STSong-Light"


def _page(c, font: str, *, title: str, task_no: str, layout, rows: list[dict], total=None,
          remarks=(), footer: str = "") -> None:
    xs, heads = layout
    y = lambda top: H - top            # noqa: E731 - pdfplumber 的 top 换成 reportlab 的 y
    c.setFont(font, 9)
    c.drawString(200, y(36), "锦绣前程玻璃有限责任公司")
    c.drawString(16, y(62), "质量等级：B")
    c.drawString(150, y(62), title)
    c.drawString(400, y(62), task_no)
    c.drawString(16, y(86), "客户名称：天津测试幕墙有限公司")
    c.drawString(210, y(86), "项目名称：")
    c.drawString(262, y(86), "测试项目")
    c.drawString(390, y(86), "内勤制单：")
    c.drawString(447, y(86), "张三")
    c.drawString(16, y(107), "制单日期：2026-11-23")
    c.drawString(210, y(107), "交货日期：")
    c.drawString(262, y(107), "2026-11-30")
    c.drawString(390, y(107), "包装方式：")
    c.drawString(447, y(107), "不需包装")
    c.drawString(16, y(126), "产品名称：8mm超白钢化+1.52PVB(透明)+8mm超白钢化")
    c.drawString(16, y(147), "工艺流程：")
    c.drawString(70, y(147), "切割,磨边,钢化,夹层合片,包装")
    tops = [73.5, 96.0, 115.5, 135.8, 155.2, 175.5]
    row_h = 34.0
    for _ in rows:
        tops.append(tops[-1] + row_h)
    if total is not None:
        tops.append(tops[-1] + 20)
    remark_top, remark_bottom = tops[-1], tops[-1] + 20 + 12 * len(remarks)
    tops.append(remark_bottom)
    c.setLineWidth(0.5)
    for t in tops:
        c.line(xs[0], y(t), xs[-1], y(t))
    table_bottom = remark_top
    for x in xs:                                  # 表的竖线：从表头带一直到合计行
        c.line(x, y(155.2), x, y(table_bottom))
    c.line(xs[0], y(73.5), xs[0], y(remark_bottom))
    c.line(xs[-1], y(73.5), xs[-1], y(remark_bottom))
    short_x = (xs[0] + xs[1]) / 2                 # 备注块那条短竖线
    c.line(short_x, y(remark_top), short_x, y(remark_bottom))
    for x0, x1, text in zip(xs, xs[1:], heads):
        c.drawString(x0 + 4, y(168), text)
    for i, row in enumerate(rows):
        mid = 175.5 + row_h * i + row_h / 2 + 3
        for x0, head in zip(xs, heads):
            val = row.get(head, "")
            if not val:
                continue
            parts = val.split("\n")
            for k, part in enumerate(parts):
                c.drawString(x0 + 3, y(mid + (k - (len(parts) - 1) / 2) * 11), part)
    if total is not None:
        ty = tops[-3] + 14
        c.drawString(xs[0] + 40, y(ty), "合计")
        for x0, head in zip(xs, heads):
            if head in total:
                c.drawString(x0 + 3, y(ty), total[head])
    for k, ch in enumerate("加工要求"):
        c.drawString(xs[0] + 6, y(remark_top + 14 + 9 * k), ch)
    for k, line in enumerate(remarks):
        c.drawString(short_x + 2, y(remark_top + 14 + 12 * k), line)
    if footer:
        c.drawString(130, y(remark_bottom + 14), footer)
    c.showPage()


def _pdf(path: Path, pages: list[dict]) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(595.28, H))
    font = _font(c)
    for spec in pages:
        _page(c, font, **spec)
    c.save()
    return path


ROWS = [
    {"宽（弧长）": "1440", "高": "3129", "数量": "1", "面积": "4.51", "楼层编号": "栏杆-24；异\n形R9251",
     "周长": "9.14", "流程卡": "001"},
    {"宽（弧长）": "1988", "高": "2857", "数量": "2", "面积": "11.36", "楼层编号": "西邻3  C2阳\n光房西",
     "周长": "19.38", "流程卡": "002,002P01", "加工要求": "图号：G05-\n050", "备注": "中空"},
]


def _merged(tmp_path: Path) -> Path:
    return _pdf(tmp_path / "尺寸合并.pdf", [dict(
        title="生产任务单（成品）", task_no="JX261123009.1", layout=MERGED, rows=ROWS,
        total={"数量": "3", "面积": "15.87", "周长": "28.52"},
        remarks=["切割：使用同厂家同批次原片；", "磨边：精磨四边；"],
        footer="分架人：王五 打印人：王五 打印时间：2026-12-07 15:29 第1/1页")])


def test_the_merged_layout_reads_rows_by_its_own_header(tmp_path) -> None:
    [s] = pts.parse_task_sheets(_merged(tmp_path))
    assert s.task_no == "JX261123009.1" and not s.semi_piece
    assert s.project_name == "测试项目"                 # 原先吞进「测试项目内勤制单：张三」
    assert s.clerk == "张三" and s.salesman == ""        # 内勤制单不是业务员（检索栏业务员下拉读 salesman）
    assert s.process_flow == ["切割", "磨边", "钢化", "夹层合片", "包装"]
    assert [(ln.width_mm, ln.height_mm, ln.qty) for ln in s.lines] == [(1440.0, 3129.0, 1), (1988.0, 2857.0, 2)]
    first, second = s.lines
    assert first.seq is None and first.glass_no == "栏杆-24；异形R9251" and first.flow_card == "001"
    assert second.glass_no == "西邻3 C2阳光房西"           # 编号里的空格照原样
    assert second.flow_card == "002,002P01"
    assert second.process_req == "图号：G05-050 中空"      # 备注列接在加工要求后面
    assert second.area_m2 == 5.68                        # 行合计按数量归一到每片
    assert (s.total_qty, s.total_area_m2, s.total_perimeter_m) == (3, 15.87, 28.52)
    assert s.remark_raw.splitlines()[0] == "切割：使用同厂家同批次原片；"   # 每行第一个字没被切掉
    assert s.rack_person == "王五"


def test_a_semi_finished_page_is_marked_and_kept_out_of_finished(tmp_path) -> None:
    rows = [dict(r) for r in ROWS]
    path = _pdf(tmp_path / "单片.pdf", [
        dict(title="生产任务单（半成品", task_no="JX261123009.1`A", layout=SEMI, rows=rows,
             total={"数量": "3"}, remarks=["切割：使用同厂家同批次原片；"]),
        dict(title="生产任务单（半成品", task_no="JX261123009.1`B", layout=SEMI, rows=rows,
             total={"数量": "3"}, remarks=["切割：使用同厂家同批次原片；"]),
    ])
    sheets = pts.parse_task_sheets(path)
    assert [(s.task_no, s.semi_piece) for s in sheets] == [("JX261123009.1", "A"), ("JX261123009.1", "B")]
    assert sheets[0].quality_grade == "B"                # 标题、片别、号都不进抬头字段
    assert [ln.glass_no for ln in sheets[0].lines] == ["栏杆-24；异形R9251", "西邻3 C2阳光房西"]  # 楼层编号在流程卡后面也认得
    kept, dropped = pts.finished_only(sheets)
    assert kept == [] and dropped == 2


def test_the_row_erp_prints_again_at_the_top_of_the_next_page_counts_once(tmp_path) -> None:
    last = {"宽（弧长）": "450", "高": "7152", "数量": "1", "面积": "3.22", "楼层编号": "G05-036/2缺",
            "周长": "15.20", "流程卡": "019", "加工要求": "图号：G05-036"}
    again = {k: v for k, v in last.items() if k not in ("流程卡", "加工要求")}
    nxt = {"宽（弧长）": "450", "高": "7088", "数量": "1", "面积": "3.19", "楼层编号": "G05-037/2缺",
           "周长": "15.08", "流程卡": "020"}
    path = _pdf(tmp_path / "跨页.pdf", [
        dict(title="生产任务单（成品）", task_no="JX261205009.1", layout=MERGED, rows=[last]),
        dict(title="生产任务单（成品）", task_no="JX261205009.1", layout=MERGED, rows=[again, nxt],
             total={"数量": "2", "面积": "6.41"}),
    ])
    p1, p2 = pts.parse_task_sheets(path)
    assert [ln.flow_card for ln in p1.lines] == ["019"]
    assert [ln.flow_card for ln in p2.lines] == ["020"]
    assert sum(ln.qty for p in (p1, p2) for ln in p.lines) == p2.total_qty


def test_a_row_without_a_card_on_another_task_is_kept(tmp_path) -> None:
    row = {"宽（弧长）": "450", "高": "7152", "数量": "1", "面积": "3.22", "楼层编号": "G05-036/2缺", "周长": "15.20"}
    path = _pdf(tmp_path / "两张单.pdf", [
        dict(title="生产任务单（成品）", task_no="JX261205009.1", layout=MERGED, rows=[dict(row, 流程卡="019")]),
        dict(title="生产任务单（成品）", task_no="JX261205010.1", layout=MERGED, rows=[row]),
    ])
    _p1, p2 = pts.parse_task_sheets(path)
    assert len(p2.lines) == 1                              # 不是同一张单，不当重印那一份


def test_importing_a_semi_only_pdf_registers_the_file_and_stores_no_task(tmp_path, monkeypatch) -> None:
    from bll.sources import importer
    from bll.store import db

    path = _pdf(tmp_path / "任务单单片明细表JX261123009.1.pdf", [
        dict(title="生产任务单（半成品", task_no="JX261123009.1`A", layout=SEMI, rows=ROWS, total={"数量": "3"})])
    monkeypatch.setattr(importer, "_upload_and_log", lambda *a, **k: "", raising=True)
    conn = db.connect(str(tmp_path / "t.db"))
    try:
        res = importer._import_task_sheets(conn, path, "pdf_text", "task_sheet", None, None)   # noqa: SLF001
        assert "半成品单片明细" in res.message
        assert conn.execute("SELECT COUNT(*) FROM task_sheets").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        conn.close()


# ------------------------------------------------------------------ docs/车间 的真单据

def _groups(path: Path) -> dict:
    out: dict = defaultdict(list)
    for s in pts.parse_task_sheets(path):
        out[(s.task_no, s.semi_piece)].append(s)
    return out


@needs_real
@pytest.mark.parametrize("path", REAL_PDFS, ids=lambda p: p.name)
def test_every_real_task_adds_up_to_its_own_printed_total(path) -> None:
    for (task_no, piece), pages in _groups(path).items():
        assert task_no, f"{path.name} 有一页没读出任务单号"
        qty = sum(ln.qty or 0 for p in pages for ln in p.lines)
        area = sum((ln.area_m2 or 0) * (ln.qty or 0) for p in pages for ln in p.lines)
        total_qty = next(p.total_qty for p in pages if p.total_qty is not None)
        total_area = next(p.total_area_m2 for p in pages if p.total_area_m2 is not None)
        assert qty == total_qty, f"{task_no}{piece} 数量 {qty} 对 合计 {total_qty}"
        assert abs(area - total_area) <= 0.02 * max(qty, 1), f"{task_no}{piece} 面积 {area:.2f} 对 合计 {total_area}"
        assert all(p.clerk for p in pages) and all("内勤制单" not in p.project_name for p in pages)
        assert all(p.remark_raw for p in pages if p.total_qty is not None) or task_no == "JX261205011.1"


@needs_real
def test_real_merged_and_semi_sheets_of_one_task() -> None:
    merged = REAL / "任务单尺寸合并JX261123009.1.pdf"
    semi = REAL / "任务单单片明细表JX261123009.1.pdf"
    if not (merged.is_file() and semi.is_file()):
        pytest.skip("武清那一单的两份不在")
    [m] = pts.parse_task_sheets(merged)
    assert not m.semi_piece and m.project_name == "武清示范区" and m.clerk == "张浩雨"
    assert (m.lines[0].glass_no, m.lines[0].width_mm, m.lines[-1].flow_card) == ("栏杆-24；异形R9251", 1440.0, "012,012P01")
    a, b = pts.parse_task_sheets(semi)
    assert (a.semi_piece, b.semi_piece) == ("A", "B") and a.task_no == b.task_no == "JX261123009.1"
    assert a.lines[0].width_mm == 1439.37 and b.lines[0].width_mm == 1437.89      # 弯钢两片宽不一样
    assert a.process_flow[3] == "外协钢化"
