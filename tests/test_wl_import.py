"""五局订单包两种新单据接进导入链路的测试（2026-12，zr 接单侧）。

- 表头《非集采材料批次采购计划表》→ procure_plan、提料单《玻璃提料单》→ glass_takeoff：
  判据 = 内容表头（材料名称+规格型号+使用位置 / 玻璃编号+发运地），文件名关键词只给先试哪个的提示，
  结论一律由内容定（同 `_sniff_xls` 的口径）；解析结果落 `files.parsed_json` 快照（照 xls_material /
  pdf_task_sheet 调用方的写法）。
- 提料单 PDF 文本版只登记档案、认对类型（解析留 TODO，不硬造）。
- 收件箱清单（config/inbox.example.yaml）里 zr 三项检查项的缺省口径（默认可不填，zr 按公司升级别）。

夹具复用 tests/test_wl_parsers.py 的 openpyxl 造表；零联网、可重复。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import importer  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from tests.test_wl_parsers import _build_plan_xlsx, _build_takeoff_xlsx  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    # 数据盘根由 conftest 换成每条用例自己的空目录；上云与归档目录打桩（同 test_import_detect_routing）
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _file_row(conn, fid):
    return conn.execute(
        "SELECT kind, doc_kind, parse_status, parsed_json FROM files WHERE id = ?",
        (fid,)).fetchone()


def _make_cn_pdf(path: Path, text: str) -> Path:
    """一页写着中文文字的 PDF（判档 pdf_text）。STSong 注册不上就跳过（字体不在这台机器上）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception as exc:  # noqa: BLE001 - 字体注册不上就不测这条
        pytest.skip(f"reportlab 注册不上 STSong-Light：{exc}")
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("STSong-Light", 12)
    c.drawString(72, 720, text)
    c.save()
    return path


# ---------------------------------------------------------------- 表头 / 提料单 xls 入库

def test_plan_xlsx_imports_as_procure_plan(conn, tmp_path):
    plan = _build_plan_xlsx(tmp_path)
    res = importer.import_file(conn, plan, parse=True)
    assert res.ok and res.parsed and res.fmt == "xlsx"
    assert res.doc_kind == "procure_plan"
    assert "《批次材料采购计划表》" in res.message
    assert "ZQWL-BLT-101" in res.message and "2026-05-15" in res.message
    row = _file_row(conn, res.file_id)
    assert row["kind"] == "procure_plan_xls"
    assert row["doc_kind"] == "procure_plan" and row["parse_status"] == "parsed"
    snap = json.loads(row["parsed_json"])
    assert snap["kind"] == "procure_plan"
    assert snap["fields"]["arrival_date"] == "2026-05-15"
    assert snap["fields"]["form_no"] == "ZQWL-BLT-101"
    assert snap["fields"]["usage_position"] == "1A栋"
    assert snap["fields"]["receiver"] == "吴金龙"


def test_takeoff_xlsx_imports_as_glass_takeoff(conn, tmp_path):
    takeoff = _build_takeoff_xlsx(tmp_path)
    res = importer.import_file(conn, takeoff, parse=True)
    assert res.ok and res.parsed and res.fmt == "xlsx"
    assert res.doc_kind == "glass_takeoff"
    assert "玻璃提料单 2 行明细" in res.message
    assert "发运地 AZ 2" in res.message
    row = _file_row(conn, res.file_id)
    assert row["kind"] == "glass_takeoff_xls"
    assert row["doc_kind"] == "glass_takeoff" and row["parse_status"] == "parsed"
    snap = json.loads(row["parsed_json"])
    assert snap["kind"] == "glass_takeoff"
    assert snap["fields"]["line_count"] == 2
    assert snap["fields"]["takeoff_no"] == "ZQWL-BLT-101"
    assert snap["fields"]["dispatch"] == ["AZ"]
    assert len(snap["lines"]) == 2
    assert snap["lines"][0]["glass_no"] == "BL01"
    assert snap["lines"][0]["product_config"].startswith("6Low-E+16A+6")


def test_import_is_idempotent(conn, tmp_path):
    takeoff = _build_takeoff_xlsx(tmp_path)
    first = importer.import_file(conn, takeoff, parse=True)
    again = importer.import_file(conn, takeoff, parse=True)
    assert again.file_id == first.file_id
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


# ---------------------------------------------------------------- 判据：内容定，文件名只给提示

def test_name_keyword_alone_does_not_parse(conn, tmp_path):
    """文件名叫「表头」、内容不是表头：照旧只登记档案，绝不硬塞给新解析器（铁律 3）。"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["随便一张表"])
    out = tmp_path / "表头.xlsx"
    wb.save(out)
    res = importer.import_file(conn, out, parse=True)
    assert res.ok and not res.parsed
    assert "只登记档案" in res.message
    row = _file_row(conn, res.file_id)
    assert row["doc_kind"] != "procure_plan"
    assert row["parse_status"] == "registered"


def test_plan_content_parses_even_when_renamed(conn, tmp_path):
    """文件名里没有「表头」、内容就是表头：照样按内容判成 procure_plan。"""
    plan = _build_plan_xlsx(tmp_path)
    renamed = plan.rename(tmp_path / "到货安排.xlsx")
    res = importer.import_file(conn, renamed, parse=True)
    assert res.parsed and res.doc_kind == "procure_plan"


def test_takeoff_content_parses_even_when_renamed(conn, tmp_path):
    """文件名里没有「提料单」、内容就是提料单：照样按内容判成 glass_takeoff。"""
    takeoff = _build_takeoff_xlsx(tmp_path)
    renamed = takeoff.rename(tmp_path / "正奇未来城-1.xlsx")
    res = importer.import_file(conn, renamed, parse=True)
    assert res.parsed and res.doc_kind == "glass_takeoff"
    row = _file_row(conn, res.file_id)
    assert row["doc_kind"] == "glass_takeoff"


def test_name_hint_never_overrides_content(conn, tmp_path):
    """文件名叫「表头」、内容是提料单：按内容判 glass_takeoff（文件名只决定先试哪个）。"""
    takeoff = _build_takeoff_xlsx(tmp_path)
    renamed = takeoff.rename(tmp_path / "表头.xlsx")
    res = importer.import_file(conn, renamed, parse=True)
    assert res.parsed and res.doc_kind == "glass_takeoff"


# ---------------------------------------------------------------- 提料单 PDF 文本版：只登记、留 TODO

def test_text_pdf_takeoff_registers_only_with_the_right_kind(conn, tmp_path):
    pdf = _make_cn_pdf(tmp_path / "提料单.pdf",
                       "玻 璃 提 料 单　提料单编号 ZQWL-BLT-101　共 2 页，第 1 页")
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and not res.parsed
    assert res.doc_kind == "glass_takeoff"
    assert "PDF 版解析还没接上" in res.message
    row = _file_row(conn, res.file_id)
    assert row["doc_kind"] == "glass_takeoff" and row["parse_status"] == "registered"


def test_takeoff_named_pdf_without_the_title_goes_the_old_way(conn, tmp_path):
    """文件名带「提料单」、第 1 页没写着《玻璃提料单》：照旧走任务单那条路，不借名字改判。"""
    pdf = _make_cn_pdf(tmp_path / "提料单.pdf", "另一张单据表")
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and not res.parsed
    assert res.doc_kind != "glass_takeoff"
    assert "没读出生产任务单" in res.message


# ---------------------------------------------------------------- 收件箱检查项（config/inbox.example.yaml）

def test_inbox_template_has_the_zr_items():
    from bll.inbox.config import inbox_settings

    items = inbox_settings(company=False)["items"]
    plan = items["plan_arrival_date"]
    assert plan["kind"] == "text" and plan["required"] is False and plan["qno"] == 45
    # 默认「可不填」：这份模板发给每一家厂，没这两样单据的公司不报缺、不催；
    # zr 在「检查项」窗按公司定级别为「必答」（要标红再定「重要」）
    assert "计划到货时间" in plan["hint"]
    site = items["dispatch_site"]
    assert site["required"] is False and site["options"] == ["AZ", "GC", "KF", "送检"]
    assert "送检" in site["hint"]
    scope = items["config_in_contract"]
    assert scope["required"] is False            # 「要核」级：可不填、不拦
    assert scope["options"] == ["在附件五及补充协议范围", "对不上"]
