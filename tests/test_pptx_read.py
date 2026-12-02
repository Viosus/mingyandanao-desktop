"""PowerPoint 读得了（2026-12-02）：`bll/parsers/pptx_io` + `sniff` 的 pptx 档 + `content` / 知识库导入 / 核对框那几条路。

用户往 docs/报价文件 放了两份报价培训讲义（.pptx），原先 `sniff` 一律判 unknown、哪儿都读不了；知识库「从文件导入」
还把它说成「这份 Word 打不开（ValueError）」，图片说成「存进 0 页」。测试里用 zipfile 现造 pptx，不依赖 docs 里的真文件。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from bll.formats import content
from bll.formats.sniff import sniff
from bll.knowledge import doc_import
from bll.parsers import pptx_io

_CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
       'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _png(w: int = 220, h: int = 200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _sp(text_paras: list[str], title: bool = False) -> str:
    ph = '<p:nvPr><p:ph type="title"/></p:nvPr>' if title else "<p:nvPr/>"
    paras = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in text_paras)
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="t"/><p:cNvSpPr/>{ph}</p:nvSpPr><p:spPr/>'
            f"<p:txBody><a:bodyPr/>{paras}</p:txBody></p:sp>")


def _tc(text: str, attrs: str = "") -> str:
    return f"<a:tc{attrs}><a:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></a:txBody></a:tc>"


def _table(rows: list[str]) -> str:
    trs = "".join(f'<a:tr h="1">{r}</a:tr>' for r in rows)
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="tb"/><p:cNvGraphicFramePr/><p:nvPr/>'
            '</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData uri="x"><a:tbl><a:tblGrid/>'
            f"{trs}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>")


def _pic(rid: str) -> str:
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="4" name="pic"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/></p:blipFill><p:spPr/></p:pic>')


def _slide(shapes: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><p:sld {_NS}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>'


def _rels(items: list[tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{_REL}/{t}" Target="{tg}"/>' for i, t, tg in items)
    return ('<?xml version="1.0" encoding="UTF-8"?><Relationships '
            f'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>')


def make_pptx(path: Path, *, with_picture_only_slide: bool = True) -> Path:
    """三页（文件名 slide1..3，放映顺序 3、1、2）：价格表那页带合并格，图片页只有一张图。"""
    price = _table([
        _tc("长度") + _tc("12A") + _tc("15A"),
        _tc("L≤6") + _tc("40") + _tc("45"),
        _tc("6&lt;L≤9", ' rowSpan="2"') + _tc("50") + _tc("55"),
        _tc("", ' vMerge="1"') + _tc("50") + _tc("60"),
        _tc("★充氩气另加10元/㎡", ' gridSpan="3"') + _tc("", ' hMerge="1"') + _tc("", ' hMerge="1"'),
    ])
    slides = {
        "ppt/slides/slide1.xml": _slide(_sp(["中空玻璃定价"], title=True) + _sp(["单位：元/㎡"]) + price),
        "ppt/slides/slide2.xml": _slide(_pic("rId2")) if with_picture_only_slide else _slide(_sp(["空"])),
        "ppt/slides/slide3.xml": _slide(_sp(["产品报价说明"], title=True) + _sp(["锦绣前程", "主讲：某某"])),
    }
    pres = (f'<?xml version="1.0" encoding="UTF-8"?><p:presentation {_NS}><p:sldIdLst>'
            '<p:sldId id="256" r:id="rId3"/><p:sldId id="257" r:id="rId1"/><p:sldId id="258" r:id="rId2"/>'
            "</p:sldIdLst></p:presentation>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/_rels/presentation.xml.rels", _rels([
            ("rId1", "slide", "slides/slide1.xml"), ("rId2", "slide", "slides/slide2.xml"),
            ("rId3", "slide", "slides/slide3.xml")]))
        for name, xml in slides.items():
            z.writestr(name, xml)
        z.writestr("ppt/slides/_rels/slide2.xml.rels", _rels([
            ("rId2", "image", "../media/image1.png"), ("rId9", "video", "../media/media1.mp4")]))
        z.writestr("ppt/media/image1.png", _png())
        z.writestr("ppt/media/media1.mp4", b"\0" * 16)
    return path


def test_sniff_calls_a_pptx_a_powerpoint_not_unknown(tmp_path) -> None:
    got = sniff(make_pptx(tmp_path / "讲义.pptx"))
    assert got.kind == "pptx" and got.zh == "PowerPoint" and not got.why
    nameless = tmp_path / "没有后缀"
    nameless.write_bytes((tmp_path / "讲义.pptx").read_bytes())
    assert sniff(nameless).kind == "pptx"          # 看内容不看后缀


def test_slides_come_in_show_order_with_title_text_tables_and_pictures(tmp_path) -> None:
    doc = pptx_io.read_pptx(make_pptx(tmp_path / "a.pptx"))
    assert doc.ok and [s.title for s in doc.slides] == ["产品报价说明", "中空玻璃定价", ""]
    first, price, pic = doc.slides
    assert first.texts == ["锦绣前程", "主讲：某某"]
    table = price.tables[0]
    assert table[0] == ["长度", "12A", "15A"]
    assert table[3][0] == "6<L≤9"                         # 纵向合并照写上面那一格
    assert table[4] == ["★充氩气另加10元/㎡"] * 3           # 横向合并照写（认表头用）
    assert price.spans[0] == {(4, 1), (4, 2)}
    assert pic.images == ["ppt/media/image1.png"] and pic.videos == 1
    assert [n for n, _b in pptx_io.pptx_images(tmp_path / "a.pptx")] == ["image1.png"]


def test_content_reads_a_powerpoint_page_by_page(tmp_path) -> None:
    c = content.read_content(make_pptx(tmp_path / "b.pptx"))
    assert c.ok and c.kind == "pptx" and c.fmt == "pptx" and c.pages == 3
    assert c.text.index("【第 1 页】产品报价说明") < c.text.index("【第 2 页】中空玻璃定价")
    assert "6<L≤9\t50\t60" in c.text
    assert c.text.count("★充氩气另加10元/㎡") == 1         # 正文里横向合并只摆一次
    assert c.grids and c.grids[0][1][1] == ["L≤6", "40", "45"]
    assert len(c.images) == 1                               # 贴的图收进来，下游照扫描件抄字
    assert any("1 段视频" in f for f in c.flags)
    assert "读出 3 页、1 张表格" in c.note


def test_same_numbers_in_neighbouring_cells_are_not_merged_away(tmp_path) -> None:
    """两格本来就写着同一个数（1.00 1.00）不是合并格，正文里两个都要在（2026-12-02 写的时候先错过一次）。"""
    p = tmp_path / "c.pptx"
    with zipfile.ZipFile(make_pptx(tmp_path / "base.pptx")) as src, zipfile.ZipFile(p, "w") as z:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "ppt/slides/slide1.xml":
                data = _slide(_table([_tc("奥华") + _tc("1.00") + _tc("1.00") + _tc("112%")])).encode("utf-8")
            z.writestr(info, data)
    assert "奥华\t1.00\t1.00\t112%" in content.read_content(p).text


def test_a_slide_that_will_not_parse_is_reported_not_skipped_silently(tmp_path) -> None:
    p = tmp_path / "e.pptx"
    with zipfile.ZipFile(make_pptx(tmp_path / "base.pptx")) as src, zipfile.ZipFile(p, "w") as z:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "ppt/slides/slide1.xml":
                data = b"<p:sld><broken"
            z.writestr(info, data)
    doc = pptx_io.read_pptx(p)
    assert doc.broken == [2] and len(doc.slides) == 2
    assert any("第 2 页读不出来" in f for f in content.read_content(p).flags)
    assert "第 2 页读不出来，没有进来" in doc_import.from_file(p).warnings


def test_knowledge_import_files_a_powerpoint_page_per_slide(tmp_path) -> None:
    got = doc_import.from_file(make_pptx(tmp_path / "报价培训.pptx"))
    assert got.ok and got.page is not None and got.page.kind == "reference"
    body = got.page.body
    assert body.startswith("### 第 1 页 产品报价说明")
    assert "### 第 2 页 中空玻璃定价" in body and "6<L≤9 | 50 | 60" in body
    assert body.count("★充氩气另加10元/m2") == 1           # NFKC 同 Word 那条（㎡ 写成 m2），横向合并只写一次
    assert got.warnings == ["第 3 页只有图片，图上的字没有进来"]
    assert "Word" not in got.note and "Error" not in got.note


def test_knowledge_import_says_plainly_what_it_cannot_take(tmp_path) -> None:
    png = tmp_path / "报价计算方法.png"
    png.write_bytes(_png())
    assert doc_import.from_file(png).note == doc_import.PICTURE_SAID
    broken = tmp_path / "坏的.docx"
    broken.write_bytes(b"PK\x03\x04" + b"\0" * 64)
    note = doc_import.from_file(broken).note
    assert "Error" not in note and "（" in note           # 异常类名不上屏（原先「（ValueError）」）


def test_unreadable_files_do_not_end_in_two_full_stops() -> None:
    from bll.widgets import format_text

    said = format_text.unreadable("a.xlsb", "这是 Excel 二进制工作簿（.xlsb），程序读不了。")
    assert said.endswith("读不了。") and not said.endswith("。。")


def test_the_check_box_reads_a_powerpoint_like_a_word_file(tmp_path) -> None:
    from bll.check import from_files

    box = from_files.read_box([make_pptx(tmp_path / "d.pptx")], label="核对框 1")
    bf = box.files[0]
    assert bf.fmt == "pptx" and bf.read, bf.note
    assert any("中空玻璃定价" in t for t in box.texts)
