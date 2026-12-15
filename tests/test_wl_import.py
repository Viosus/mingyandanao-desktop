"""总包订单包两种单据接进导入链路的测试（2026-12；2026-12-12 细化）。

- 表头《非集采材料批次采购计划表》→ procure_plan、提料单《玻璃提料单》→ glass_takeoff：
  判据 = 内容表头（材料名称+规格型号+使用位置 / 玻璃编号+发运地），文件名关键词只给先试哪个的提示，
  结论一律由内容定（同 `_sniff_xls` 的口径）；解析结果落 `files.parsed_json` 快照（照 xls_material /
  pdf_task_sheet 调用方的写法）。
- 提料单 PDF 文本版只登记档案、认对类型（不读明细，不硬造）。
- 2026-12-12：没有后缀的表格照内容认；同一份文件从前被当成料单读进库的那几行再导一次时拿掉；重解析（明言AI 的
  file_parse、tools/reparse_files.py）同一条路；「从文件读出来的信息」面板不再摆代码词。
- 收件箱清单（config/inbox.example.yaml）里那三项只跟着单据问（`only_with_docs`），写法不带哪一家的代号。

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


#: 真提料单 PDF 第 1 页上有的三样：抬头、表头里的玻璃编号与发运地（49 份真文件逐份量过）
TAKEOFF_PDF_TEXT = "玻 璃 提 料 单　提料单编号 ZQWL-BLT-101　序号 玻璃编号 发运地　共 2 页，第 1 页"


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
                       TAKEOFF_PDF_TEXT)
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and not res.parsed
    assert res.doc_kind == "glass_takeoff"
    assert "玻璃提料单的 PDF 版不读明细" in res.message
    row = _file_row(conn, res.file_id)
    assert row["doc_kind"] == "glass_takeoff" and row["parse_status"] == "registered"


def test_takeoff_named_pdf_without_the_title_goes_the_old_way(conn, tmp_path):
    """文件名带「提料单」、第 1 页没写着《玻璃提料单》：照旧走任务单那条路，不借名字改判。"""
    pdf = _make_cn_pdf(tmp_path / "提料单.pdf", "另一张单据表")
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and not res.parsed
    assert res.doc_kind != "glass_takeoff"
    assert "没读出生产任务单" in res.message


def test_a_takeoff_pdf_is_known_by_its_first_page_not_its_name(conn, tmp_path):
    """2026-12-12：49 份真提料单 PDF 里 31 份文件名写的是「…玻璃提料.pdf」（没有「单」字），原先要文件名带「提料单」
    才认，这 31 份按老词表登记成了料单。现在看第 1 页：抬头 + 玻璃编号 + 发运地。"""
    pdf = _make_cn_pdf(tmp_path / "ZQWL-BLT205 2A#窗玻璃提料.pdf", TAKEOFF_PDF_TEXT)
    res = importer.import_file(conn, pdf, parse=True)
    assert res.doc_kind == "glass_takeoff" and not res.parsed, res.message
    assert _file_row(conn, res.file_id)["doc_kind"] == "glass_takeoff"
    quiet = _make_cn_pdf(tmp_path / "随手存的.pdf", TAKEOFF_PDF_TEXT)
    res = importer.import_file(conn, quiet, parse=False)                 # 只登记档案那条路也认对类型
    assert res.doc_kind == "glass_takeoff" and "没有解析内容" in res.message


def test_a_title_without_the_table_header_is_not_a_takeoff(conn, tmp_path):
    """只有「玻璃提料单」几个字、没有玻璃编号与发运地的表头：不认（别的单据里提一句提料单的不算）。"""
    pdf = _make_cn_pdf(tmp_path / "提料单.pdf", "玻璃提料单 详见附件")
    res = importer.import_file(conn, pdf, parse=True)
    assert res.doc_kind != "glass_takeoff"


# ---------------------------------------------------------------- 收件箱检查项（config/inbox.example.yaml）

def test_inbox_template_order_package_items():
    """那三项照通用的写法：只跟着单据问、缺省可不填，不带哪一家的代号与合同附件号（这份模板发给每一家厂）。"""
    from bll.inbox.config import inbox_settings

    settings = inbox_settings(company=False)
    items = settings["items"]
    plan = items["plan_arrival_date"]
    assert plan["kind"] == "text" and plan["required"] is False and plan["qno"] == 45
    assert plan["only_with_docs"] == ["procure_plan"] and plan["date"] is True
    site = items["dispatch_site"]
    assert site["kind"] == "text" and site["required"] is False and not site.get("options")
    assert site["only_with_docs"] == ["glass_takeoff"] and site["merge"] is True
    scope = items["config_in_contract"]
    assert scope["required"] is False and scope["only_with_docs"] == ["glass_takeoff"]
    assert scope["options"] == ["在合同范围内", "对不上"]
    assert "dispatch_site" not in (settings.get("synonyms") or {})
    text = json.dumps([plan, site, scope], ensure_ascii=False)
    for word in ("AZ", "GC", "KF", "附件五", "送检", "ZQWL", "五局"):
        assert word not in text, word


# ---------------------------------------------------------------- 2026-12-12 细化

def _misread_as_material(conn, src: Path, tmp_path: Path) -> int:
    """模拟认得订单包之前的老版本：同一份文件登记成料单、挂着一份读出来的假料单。"""
    from openpyxl import Workbook

    from bll.store import stores
    from tests.probes_column_map import read as read_customer      # 客户料单经 column_map（2026-12-15）

    wb = Workbook()
    ws = wb.active
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积"])
    ws.append([1, "A-01", "8超白", 1000, 2000, 2, 2.0, 4.0])
    other = tmp_path / "别的料单.xlsx"
    wb.save(other)
    ml = read_customer(other)
    assert sum(len(s.lines) for s in ml.sheets) == 1
    fid = stores.register_file(conn, src_path=src, kind="material_xls")
    conn.execute("UPDATE files SET doc_kind = 'material_list' WHERE id = ?", (fid,))
    stores.save_material_list(conn, ml, order_id=None, file_id=fid)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id = ?", (fid,)).fetchone()[0] == 1
    return fid


def test_reimport_drops_what_an_older_version_misread(conn, tmp_path):
    takeoff = _build_takeoff_xlsx(tmp_path)
    fid = _misread_as_material(conn, takeoff, tmp_path)
    res = importer.import_file(conn, takeoff, parse=True)
    assert res.file_id == fid and res.doc_kind == "glass_takeoff"
    assert "拿掉" in res.message
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id = ?", (fid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0
    row = _file_row(conn, fid)
    assert row["kind"] == "glass_takeoff_xls" and row["parse_status"] == "parsed"
    again = importer.import_file(conn, takeoff, parse=True)
    assert "拿掉" not in again.message


def test_a_table_without_a_suffix_is_read_by_content(conn, tmp_path):
    """云端取回的文件按对象键命名、可能没有后缀：照内容认，不交给料单那条路。"""
    plan = _build_plan_xlsx(tmp_path)
    bare = tmp_path / "3f2a9c0e1b"
    bare.write_bytes(plan.read_bytes())
    res = importer.import_file(conn, bare, parse=True)
    assert res.parsed and res.doc_kind == "procure_plan", res.message
    snap = json.loads(_file_row(conn, res.file_id)["parsed_json"])
    assert snap["fields"]["arrival_date"] == "2026-05-15"


def test_dispatch_in_the_snapshot_keeps_the_order_on_the_sheet(conn, tmp_path):
    from openpyxl import load_workbook

    takeoff = _build_takeoff_xlsx(tmp_path)
    wb = load_workbook(takeoff)
    ws = wb["1"]
    ws.cell(6, 19).value = "KF"          # 第一行发运地改成 KF：单子上先出现的是 KF，再是 AZ
    wb.save(takeoff)
    res = importer.import_file(conn, takeoff, parse=True)
    snap = json.loads(_file_row(conn, res.file_id)["parsed_json"])
    assert snap["fields"]["dispatch"] == ["KF", "AZ"]
    assert "发运地 KF 1、AZ 1" in res.message


def test_reparse_a_registered_takeoff_in_place(conn, tmp_path, monkeypatch):
    """明言AI 的 file_parse / tools/reparse_files.py 走的那一条：写回原来那条档案、拿掉从前的假料单。"""
    from bll.sources import reparse
    from bll.store import blobs

    takeoff = _build_takeoff_xlsx(tmp_path)
    fid = _misread_as_material(conn, takeoff, tmp_path)
    cache = tmp_path / "cache" / "a1b2c3"          # 取件回来的缓存按对象键命名、没有后缀
    cache.parent.mkdir()
    cache.write_bytes(takeoff.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(cache), ""))
    out = reparse.parse_registered(conn, fid)
    assert out.status == "ok" and out.doc_kind == "glass_takeoff", out.said
    assert "拿掉" in out.said
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id = ?", (fid,)).fetchone()[0] == 0
    row = _file_row(conn, fid)
    assert row["kind"] == "glass_takeoff_xls" and row["doc_kind"] == "glass_takeoff"
    assert json.loads(row["parsed_json"])["fields"]["line_count"] == 2
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


def test_reparse_leaves_a_takeoff_pdf_alone(conn, tmp_path, monkeypatch):
    """登记成玻璃提料单的 PDF 版：重解析只留档案，不交给任务单解析器（缓存文件没有「提料单」字样，按登记的名字认）。"""
    from bll.sources import reparse
    from bll.store import blobs, stores

    pdf = _make_cn_pdf(tmp_path / "提料单.pdf", TAKEOFF_PDF_TEXT)
    fid = stores.register_file(conn, src_path=pdf, kind="pdf_text", parse_status="registered")
    conn.execute("UPDATE files SET doc_kind = 'glass_takeoff' WHERE id = ?", (fid,))
    conn.commit()
    cache = tmp_path / "cache" / "9f8e7d"
    cache.parent.mkdir()
    cache.write_bytes(pdf.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(cache), ""))
    out = reparse.parse_registered(conn, fid)
    assert out.status == "skip" and "玻璃提料单的 PDF 版不读明细" in out.said, out.said
    row = _file_row(conn, fid)
    assert row["doc_kind"] == "glass_takeoff" and row["parse_status"] == "registered"
    assert conn.execute("SELECT COUNT(*) FROM task_sheets").fetchone()[0] == 0


def test_the_reparse_tool_handles_order_package_documents(conn, tmp_path, monkeypatch):
    """tools/reparse_files.py 原先把订单包的表头 / 提料单落到料单那一支，取 `parsed.sheets` 当场抛。"""
    import tools.reparse_files as tool
    from bll.store import blobs

    takeoff = _build_takeoff_xlsx(tmp_path)
    fid = _misread_as_material(conn, takeoff, tmp_path)
    row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
    monkeypatch.setattr(tool, "_readable_copy", lambda c, r, **_kw: (takeoff, ""))
    monkeypatch.setattr(blobs, "materialize", lambda c, r, **kw: (str(takeoff), ""))
    status, said = tool._reparse_one(conn, row, apply=False)          # noqa: SLF001
    assert status == "ok" and "会重判为玻璃提料单 2 行明细" in said, said
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id = ?", (fid,)).fetchone()[0] == 1
    status, said = tool._reparse_one(conn, row, apply=True)           # noqa: SLF001
    assert status == "ok" and "已解析入库" in said, said
    assert conn.execute("SELECT COUNT(*) FROM material_lists WHERE file_id = ?", (fid,)).fetchone()[0] == 0
    assert _file_row(conn, fid)["doc_kind"] == "glass_takeoff"


def test_the_readout_panel_speaks_plainly(conn, tmp_path):
    """「从文件读出来的信息」面板：格式写 Excel、合计块数有中文名、提料单 PDF 说清为什么没读（原先摆代码词）。"""
    from bll import readout
    from tests.inbox_builders import add_order

    oid = add_order(conn)
    importer.import_file(conn, _build_takeoff_xlsx(tmp_path), parse=True, order_id=oid)
    pdf = _make_cn_pdf(tmp_path / "提料单.pdf", TAKEOFF_PDF_TEXT)
    importer.import_file(conn, pdf, parse=True, order_id=oid)
    entries = {e["name"]: e for e in readout.order_readout(conn, oid)}
    xlsx = entries["提料单.xlsx"]
    assert xlsx["fmt"] == "Excel" and xlsx["parsed"]
    labels = [label for label, _ in xlsx["rows"]]
    assert "合计块数" in labels and "total_qty" not in labels
    assert entries["提料单.pdf"]["reason"] == "玻璃提料单的 PDF 版不读明细，只登记了档案。"
