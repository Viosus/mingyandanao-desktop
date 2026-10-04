"""判档只有一份（2026-10-04 卡顿与瘦身 W09）。

`bll/parsers/registry.detect_format` 原先自己判一遍：PDF 用 pdfplumber 抽第 1 页文字（2.37MB 的矢量图纸
PDF 实测 4~6 秒、还判成「扫描件」），OLE2 / ZIP 看后缀，DXF 判 unknown 再由各处按 `.dxf` 后缀补丁。
现在它是 `bll/formats/sniff.py` 上面的一层换名适配（`registry.legacy_kind`），对话卡片与核对框也调同一处。

这里锁：
- 小矢量图纸 PDF 判成 pdf_vector，而且快（不再跑 pdfplumber）；
- 改了名 / 没后缀的二进制 DXF 认得出（各处的 `.dxf` 后缀补丁删掉之后全靠它）；
- OLE2 的目录落在 1MB 之后照样认得出流名；内容认不出时才看后缀；
- 换名只此一处：卡片与核对框都走 `legacy_kind`；
- 文件夹扫描里纯文本 / CSV 按杂物算（老判据对它们本来就是 unknown）；
- 讲 CAD 的 md 不是图纸，没有 `.xls` 后缀的网页不叫「假 Excel」。
"""

from __future__ import annotations

import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.registry import _OLE2_MAGIC, detect_format, legacy_kind  # noqa: E402,PLC2701


def make_vector_pdf(path: Path, lines: int = 700) -> Path:
    """一页 A4 上画几百条独立线段：路径分段数过了「图纸」那道线（缺省 500）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for i in range(lines):
        x = 20 + (i % 50) * 10
        y = 20 + (i // 50) * 40
        c.line(x, y, x + 8, y + 30)
    c.save()
    return path


def make_text_pdf(path: Path, text: str = "生产任务单 JX260801001.1") -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawString(72, 720, "Production task sheet JX260801001.1")
    c.drawString(72, 700, text.encode("ascii", "ignore").decode() or "task")
    c.save()
    return path


# ---------------------------------------------------------------- PDF

def test_small_vector_pdf_is_pdf_vector_and_fast(tmp_path, monkeypatch):
    pdf = make_vector_pdf(tmp_path / "图纸")            # 没有后缀也得认得出
    assert detect_format(pdf) == "pdf_vector"          # 先跑一遍：把 pdfium 加载进来

    import pdfplumber

    def boom(*_a, **_k):
        raise AssertionError("判档又走了 pdfplumber")

    monkeypatch.setattr(pdfplumber, "open", boom)
    t0 = time.perf_counter()
    got = detect_format(pdf)
    ms = (time.perf_counter() - t0) * 1000
    assert got == "pdf_vector"
    assert ms < 100, f"判一份小矢量图纸 PDF 用了 {ms:.0f} ms"


def test_the_old_pdfplumber_probe_is_gone():
    import bll.parsers.registry as registry

    assert not hasattr(registry, "_pdf_has_text")


# ---------------------------------------------------------------- DXF

def test_renamed_binary_dxf_is_still_a_dxf(tmp_path):
    import ezdxf

    doc = ezdxf.new()
    doc.modelspace().add_line((0, 0), (100, 50))
    src = tmp_path / "立面.dxf"
    doc.saveas(str(src), fmt="bin")
    assert src.read_bytes().startswith(b"AutoCAD Binary DXF\r\n\x1a\x00")
    renamed = tmp_path / "没后缀的图"
    renamed.write_bytes(src.read_bytes())
    assert detect_format(renamed) == "dxf"
    assert detect_format(src) == "dxf"


def test_text_dxf_needs_its_group_code_structure(tmp_path):
    dxf = tmp_path / "云端取回的图"
    dxf.write_text("  0\nSECTION\n  2\nENTITIES\n  0\nENDSEC\n  0\nEOF\n", encoding="utf-8")
    assert detect_format(dxf) == "dxf"
    md = tmp_path / "CAD说明.dxf"                        # 后缀叫 .dxf 也不算：内容说了算
    md.write_text("DXF 的 SECTION 里有 HEADER 与 ENTITIES，AutoCAD 写 $ACADVER。\n", encoding="utf-8")
    assert detect_format(md) == "text"


def test_dwg_keeps_its_name_and_version(tmp_path):
    from bll.parsers.registry import dwg_version

    dwg = tmp_path / "加工图"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    assert detect_format(dwg) == "dwg"
    assert dwg_version(dwg) == "AC1032"


# ---------------------------------------------------------------- OLE2

def _ole2_with_directory_far_away(path: Path, stream: str, *, filler_sectors: int = 2200) -> Path:
    """造一份 OLE2：目录扇区落在 1MB 之后，开头 1MB 里一个流名的字节都没有。"""
    ssize = 512
    dir_sector = filler_sectors                         # 前面全是填充扇区
    header = bytearray(ssize)
    header[0:8] = _OLE2_MAGIC
    struct.pack_into("<H", header, 0x1A, 3)            # 主版本 3
    struct.pack_into("<H", header, 0x1C, 0xFFFE)       # 小端
    struct.pack_into("<H", header, 0x1E, 9)            # 扇区 512
    struct.pack_into("<H", header, 0x20, 6)
    struct.pack_into("<I", header, 0x30, dir_sector)   # 目录第一个扇区
    struct.pack_into("<109I", header, 0x4C, *([0xFFFFFFFF] * 109))   # 不给 FAT：只读这一个目录扇区

    def entry(name: str, kind: int, child: int = 0xFFFFFFFF) -> bytes:
        raw = bytearray(128)
        enc = name.encode("utf-16-le") + b"\x00\x00"
        raw[:len(enc)] = enc
        struct.pack_into("<H", raw, 0x40, len(enc))
        raw[0x42] = kind
        struct.pack_into("<III", raw, 0x44, 0xFFFFFFFF, 0xFFFFFFFF, child)
        return bytes(raw)

    directory = entry("Root Entry", 5, child=1) + entry(stream, 2) + bytes(256)
    body = b"\x11" * (ssize * filler_sectors)
    path.write_bytes(bytes(header) + body + directory)
    assert path.stat().st_size > (1 << 20) + ssize
    return path


def test_ole2_directory_past_one_mib_is_read_through_the_header_pointer(tmp_path):
    from bll.formats.sniff import sniff

    book = _ole2_with_directory_far_away(tmp_path / "大表.dat", "Workbook")
    head = book.read_bytes()[: 1 << 20]
    assert "Workbook".encode("utf-16-le") not in head
    assert sniff(book).kind == "sheet"
    assert detect_format(book) == "xls"

    word = _ole2_with_directory_far_away(tmp_path / "老文档.bin", "WordDocument")
    assert detect_format(word) == "doc"


def test_unreadable_ole2_falls_back_to_the_suffix_only_at_the_end(tmp_path):
    bare = _OLE2_MAGIC + b"\x00" * 64                   # 目录读不出、开头也没流名
    xls = tmp_path / "料单.xls"
    xls.write_bytes(bare)
    assert detect_format(xls) == "xls"
    other = tmp_path / "料单.bin"
    other.write_bytes(bare)
    assert detect_format(other) == "unknown"


def test_real_samples_keep_their_old_names():
    samples = ROOT / "samples"
    cases = {
        "26.8.13山东冠鲁歇甲城料单带单价.xls": "xls",
        "26.8.17山东冠鲁回传合同.pdf": "pdf_scan",
        "26.8.17金昌达合同带料钢均质夹胶.pdf": "pdf_text",
        "玻璃编号图.dxf": "dxf",
    }
    for name, want in cases.items():
        p = samples / name
        if p.is_file():
            assert detect_format(p) == want, name


# ---------------------------------------------------------------- 网页 / 文本

def test_html_is_a_fake_excel_only_when_it_is_called_xls(tmp_path):
    html = "<html><head><style>" + "x{}" * 3000 + "</style></head><body><table><tr><td>1</td></tr></table>"
    fake = tmp_path / "导出.xls"
    fake.write_text(html, encoding="utf-8")            # 大段样式表把 <table 挤到 4KB 之后
    assert detect_format(fake) == "xls_html"
    page = tmp_path / "报表.html"
    page.write_text(html, encoding="utf-8")
    assert detect_format(page) == "text"


# ---------------------------------------------------------------- 换名只此一处

def test_card_and_check_box_share_the_one_mapping(tmp_path, monkeypatch):
    import bll.parsers.registry as registry
    from ui.widgets import file_drop  # noqa: F401 - 只为确认它能导入

    seen: list = []
    real = registry.legacy_kind

    def spy(got, path=None):
        seen.append(got.kind)
        return real(got, path)

    monkeypatch.setattr(registry, "legacy_kind", spy)
    dwg = tmp_path / "图"
    dwg.write_bytes(b"AC1027" + b"\x00" * 64)
    assert file_drop.sniff_fmt(dwg) == "dwg"
    assert seen == ["drawing"]

    src = (ROOT / "bll" / "check" / "from_files.py").read_text(encoding="utf-8")
    assert "legacy_kind(got, path)" in src
    card = (ROOT / "ui" / "widgets" / "file_drop.py").read_text(encoding="utf-8")
    assert "_has_dxf_structure" not in card and "sheet_format" not in card


def test_legacy_kind_reads_the_path_from_the_sniff_when_not_given(tmp_path):
    from bll.formats.sniff import sniff

    p = tmp_path / "x"
    p.write_bytes(b"AC1018" + b"\x00" * 32)
    assert legacy_kind(sniff(p)) == "dwg"


# ---------------------------------------------------------------- 文件夹扫描

def test_scanner_treats_text_and_csv_as_clutter_but_finds_suffixless_dxf(tmp_path):
    from bll.sources.scanner import scan_folder

    (tmp_path / "说明.txt").write_text("随手记", encoding="utf-8")
    (tmp_path / "导出.csv").write_text("编号,宽,高\nA1,1000,500\nA2,800,600\n", encoding="utf-8")
    (tmp_path / "云端那张图").write_text("  0\nSECTION\n  2\nHEADER\n  0\nENDSEC\n  0\nEOF\n",
                                        encoding="utf-8")
    make_vector_pdf(tmp_path / "加工图.pdf")
    got = {Path(i.path).name: i.fmt for i in scan_folder(tmp_path).items}
    assert got == {"云端那张图": "dxf", "加工图.pdf": "pdf_vector"}


# ---------------------------------------------------------------- 复核修掉的几条（2026-10-04）

def _dense_task_sheet_page(tmp_path: Path) -> Path | None:
    """ReportServer.pdf 里画满表格线的那一页（第 44 页 JX260804009.2，38 行明细，2879 段路径）。"""
    src = ROOT / "samples" / "ReportServer.pdf"
    if not src.is_file():
        return None
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(src))
    new = pdfium.PdfDocument.new()
    try:
        new.import_pages(doc, [43])
        out = tmp_path / "任务单44"                       # 没有后缀也一样
        new.save(str(out))
    finally:
        new.close()
        doc.close()
    return out


def test_a_task_sheet_drawn_with_many_table_lines_is_not_a_drawing(tmp_path):
    import pytest

    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats.sniff import sniff
    from ui.widgets.file_drop import sniff_fmt

    page = _dense_task_sheet_page(tmp_path)
    if page is None:
        pytest.skip("samples/ReportServer.pdf 不在（真实客户数据，不进 git）")
    assert classify_pdf(page).kind == "pdf_vector"       # 判档那道线没动（格式页转 CAD 靠它）
    assert sniff(page).kind == "pdf_vector"
    assert detect_format(page) == "pdf_text"              # 导入
    assert sniff_fmt(page) == "pdf_text"                  # 对话卡片
    assert legacy_kind(sniff(page), page) == "pdf_text"   # 核对框


def test_a_real_vector_drawing_without_a_document_title_stays_a_drawing(tmp_path, monkeypatch):
    import pdfplumber

    def boom(*_a, **_k):
        raise AssertionError("改判那一步开了 pdfplumber")

    monkeypatch.setattr(pdfplumber, "open", boom)
    pdf = make_vector_pdf(tmp_path / "JX260801001 生产任务单.pdf")   # 文件名再像任务单也一样
    assert detect_format(pdf) == "pdf_vector"


def test_html_table_without_a_suffix_stays_an_html_table(tmp_path):
    from bll.formats.sniff import sniff

    p = tmp_path / "2fe81941a9f7"                     # 云端缓存按对象键命名，没有后缀
    p.write_text("<html><body><table><tr><td>编号</td><td>宽</td></tr></table>", encoding="utf-8")
    assert sniff(p).kind == "xls_html"
    assert legacy_kind(sniff(p), p) == "xls_html"
    assert detect_format(p) == "xls_html"


def test_check_box_does_not_diff_html_markup_line_by_line(tmp_path):
    from bll.check.from_files import Box, read_into

    p = tmp_path / "9c1d0e"
    p.write_text("<html><body><table><tr><td>编号</td><td>宽</td></tr></table>", encoding="utf-8")
    box = Box(label="核对框 1")
    read_into(box, p)
    assert not box.documents
    assert box.files and box.files[0].fmt == "xls_html"
    assert "网页表格" in box.files[0].note and ".xls" not in box.files[0].note


def test_an_unopenable_zip_is_honestly_unknown_on_the_format_page(tmp_path):
    from bll.formats.sniff import sniff

    p = tmp_path / "坏了.xlsx"
    p.write_bytes(b"PK\x03\x04" + b"\x00" * 200)
    got = sniff(p)
    assert got.kind == "unknown" and "打不开" in got.why
    # 导入 / 文件夹扫描那套老词表照旧按后缀兜底（老 detect_format 的行为）
    assert detect_format(p) == "xlsx"
    doc = tmp_path / "坏了.docx"
    doc.write_bytes(b"PK\x03\x04" + b"\x00" * 200)
    assert detect_format(doc) == "docx"
    other = tmp_path / "坏了.bin"
    other.write_bytes(b"PK\x03\x04" + b"\x00" * 200)
    assert detect_format(other) == "unknown"


def test_a_small_latin1_html_xls_is_still_an_html_table(tmp_path):
    p = tmp_path / "f.xls"
    p.write_bytes(b"<html>\xe9t\xe9 <table><tr><td>1</td></tr></table>")
    assert detect_format(p) == "xls_html"


def test_sniff_reads_only_a_small_head_of_a_big_file(tmp_path, monkeypatch):
    import pathlib

    from bll.formats import sniff as sniff_mod

    big = tmp_path / "图.dwg"
    big.write_bytes(b"AC1032" + b"\x00" * (3 << 20))
    asked: list = []
    real_open = pathlib.Path.open

    def spy_open(self, *a, **k):
        fh = real_open(self, *a, **k)
        real_read = fh.read

        def read(n=-1):
            asked.append(n)
            return real_read(n)

        fh.read = read
        return fh

    monkeypatch.setattr(pathlib.Path, "open", spy_open)
    assert sniff_mod.sniff(big).kind == "drawing"
    assert asked and max(asked) <= sniff_mod._HEAD_BYTES < (1 << 20)


def test_folder_scan_keeps_only_jpeg_png_images_and_xls_named_html(tmp_path):
    from bll.sources.scanner import scan_folder

    (tmp_path / "照片.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 64)
    (tmp_path / "扫描.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    (tmp_path / "动图.gif").write_bytes(b"GIF89a" + b"\x00" * 64)
    (tmp_path / "图.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 64)
    html = "<html><body><table><tr><td>1</td></tr></table>"
    (tmp_path / "导出.xls").write_text(html, encoding="utf-8")
    (tmp_path / "帮助.html").write_text(html, encoding="utf-8")
    got = {Path(i.path).name: i.fmt for i in scan_folder(tmp_path).items}
    assert got == {"照片.jpg": "image", "扫描.png": "image", "导出.xls": "xls_html"}
