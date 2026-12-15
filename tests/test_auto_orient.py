"""读之前自动摆正（2026-10-14 用户：「确实现在的 ai 收件箱能不能读图纸和没有正确转向的 pdf，不能读就改成能读」）。

钉住的口径（`bll/formats/auto_orient.py`、`bll/inbox/ai_read.py`）：
- 有文字层的页按字的方向判（pdfium 每个字的角度 + 页上的 `/Rotate`），零模型；四个方向写的字、四个 `/Rotate` 都转得正；
- **倒着的页原先抽出来的字逐字倒读**（「93395.15」→「51.59339」）——转正之后抽得对（逐字画的 PDF 复现得出来，同 Excel 打的）；
- 扫描页问视觉模型（这里换成假的）；一份最多问几页，后面的照前面几页（说法一样才转）；按了停止就停；
- 要转的页写进副本的 `/Rotate`，原件一个字节不动；一页都不用转时原样交回原件；
- 照片的 EXIF 方向照它摆正（整理页与收件箱都走 `content._read_image`）；
- 收件箱读文件：倒着的 PDF 交给模型的是转正之后的字，读后记录里写「第 1 页倒着，读之前转正了」；
  图片问视觉模型转正；**没有文字层的矢量图纸 PDF 交给模型认、只算可推断**（原先记成没读成）；
  画满表格线的单据按文字版读（原先仍按矢量图纸读，表不划）。
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import auto_orient  # noqa: E402
from bll.formats import pdf_excel_scan as scan  # noqa: E402
from tests.every_row import every_row


def _text_pdf(path: Path, angles=(0,)) -> Path:
    """每页四行字，按 `angles` 里的角度逆时针转着写（reportlab 的 rotate 是逆时针的）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    w, h = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    for a in angles:
        c.saveState()
        c.translate(w / 2, h / 2)
        c.rotate(a)
        c.setFont("Helvetica", 14)
        for i, t in enumerate(("TOTAL 93395.15 YUAN", "CONTRACT 20260814051-1", "EDGE GRIND FOUR SIDES",
                               "DELIVERY 2026-09-30")):
            c.drawString(-200, 120 - i * 30, t)
        c.restoreState()
        c.showPage()
    c.save()
    return path


def _char_pdf(path: Path) -> Path:
    """逐字画的一页（同 Excel 打出来的 PDF）：这种 PDF 倒过来时 pdfium 抽出来的字是逐字倒读的。"""
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.setFont("Helvetica", 14)
    for n, text in enumerate(("TOTAL 93395.15 YUAN", "CONTRACT 20260814051-1", "SALESMAN ZHANG")):
        x = 72.0
        for ch in text:
            c.drawString(x, 700 - n * 30, ch)
            x += c.stringWidth(ch, "Helvetica", 14)
    c.save()
    return path


def _set_rotation(path: Path, out: Path, rotation: int) -> Path:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    for i in range(len(doc)):
        doc[i].set_rotation(rotation)
    doc.save(str(out))
    doc.close()
    return out


def _scan_pdf(path: Path, pages: int = 1) -> Path:
    """整页是一张图、没有文字层的 PDF（扫描件的样子）。"""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    im = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(im).rectangle((50, 50, 550, 120), fill="black")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    c = canvas.Canvas(str(path), pagesize=(600, 800))
    for _ in range(pages):
        c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 0, 0, width=600, height=800)
        c.showPage()
    c.save()
    return path


def _pdfium_text(path: Path) -> str:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
    finally:
        doc.close()


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ======================================================================= 有文字层的页

def test_text_pages_in_four_directions_are_all_turned_upright(tmp_path):
    src = _text_pdf(tmp_path / "四个方向.pdf", angles=(0, 90, 180, 270))
    turns, unsure, total = auto_orient.text_turns(src)
    assert total == 4 and not unsure
    assert turns == {1: 90, 2: 180, 3: 270}
    before = _sha(src)
    got = auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated")
    assert got.path != src and got.turns == turns
    assert got.notes[0] == "第 3 页倒着、第 2、4 页横着，读之前转正了"
    assert auto_orient.text_turns(got.path)[0] == {}          # 副本里每一页都是正的
    assert _sha(src) == before                                # 原件一个字节不动


@every_row("rotation", [90, 180, 270])
def test_a_wrong_page_rotation_is_undone(tmp_path, rotation):
    src = _set_rotation(_text_pdf(tmp_path / "正的.pdf"), tmp_path / f"转了{rotation}.pdf", rotation)
    turns, _unsure, _total = auto_orient.text_turns(src)
    assert turns == {0: (360 - rotation) % 360}
    got = auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated")
    assert auto_orient.text_turns(got.path)[0] == {}


def test_an_upside_down_page_reads_right_after_turning(tmp_path):
    """逐字画的 PDF 倒过来：pdfium 抽出来「51. 59339」——过得了核对、却是错的。转正之后是「93395.15」。"""
    src = _set_rotation(_char_pdf(tmp_path / "合同.pdf"), tmp_path / "倒着的合同.pdf", 180)
    assert "93395.15" not in _pdfium_text(src)
    got = auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated")
    assert got.turns == {0: 180}
    assert "93395.15" in _pdfium_text(got.path) and "20260814051-1" in _pdfium_text(got.path)


def test_an_upright_pdf_comes_back_untouched_and_silent(tmp_path):
    src = _text_pdf(tmp_path / "正的.pdf")
    got = auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated")
    assert got.path == src and got.turns == {} and got.notes == []
    assert not (tmp_path / "rotated").exists()


def test_a_page_without_a_main_direction_is_left_alone():
    """图纸上横竖都有标注：说不出主方向就不转。"""
    assert auto_orient._turn_from(0, 0) == 0  # noqa: SLF001
    assert auto_orient._turn_from(270, 0) == 90  # noqa: SLF001
    assert auto_orient._turn_from(0, 90) == 270  # noqa: SLF001
    assert auto_orient._turn_from(180, 180) == 0  # noqa: SLF001


# ======================================================================= 扫描页（视觉模型换成假的）

def test_scan_pages_are_asked_page_by_page_up_to_the_cap(tmp_path, monkeypatch):
    src = _scan_pdf(tmp_path / "扫描.pdf", pages=4)
    asked: list = []

    def fake(path, index, *, should_stop=None):
        asked.append(index)
        return 90, ""

    monkeypatch.setattr(auto_orient, "page_turn_by_vision", fake)
    got = auto_orient.upright_pdf(src, scan_pages=2, out_dir=tmp_path / "rotated")
    assert asked == [0, 1]
    assert got.turns == {0: 90, 1: 90, 2: 90, 3: 90}
    assert "第 3、4 页没有逐页看方向，照前面几页转的" in got.notes


def test_scan_pages_that_disagree_leave_the_rest_alone(tmp_path, monkeypatch):
    src = _scan_pdf(tmp_path / "扫描.pdf", pages=3)
    answers = iter([(90, ""), (0, "")])
    monkeypatch.setattr(auto_orient, "page_turn_by_vision", lambda *a, **k: next(answers))
    got = auto_orient.upright_pdf(src, scan_pages=2, out_dir=tmp_path / "rotated")
    assert got.turns == {0: 90}
    assert any("前面几页的方向不一样，照原样读的" in n for n in got.notes)


def test_scan_pages_without_vision_or_with_a_stop(tmp_path, monkeypatch):
    src = _scan_pdf(tmp_path / "扫描.pdf")
    monkeypatch.setattr(auto_orient, "page_turn_by_vision", lambda *a, **k: pytest.fail("不该问"))
    got = auto_orient.upright_pdf(src, vision=False, out_dir=tmp_path / "rotated")
    assert got.path == src and not got.notes
    monkeypatch.setattr(auto_orient, "page_turn_by_vision", lambda *a, **k: (None, scan._STOPPED))  # noqa: SLF001
    assert auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated").stopped
    monkeypatch.setattr(auto_orient, "page_turn_by_vision", lambda *a, **k: (None, "模型这次没有按格式回答。"))
    got = auto_orient.upright_pdf(src, out_dir=tmp_path / "rotated")
    assert got.path == src and got.notes == ["第 1 页方向没判出来，照原样读的"]


# ======================================================================= 图片

def _jpeg(width=40, height=20, orientation=None) -> bytes:
    from PIL import Image

    im = Image.new("RGB", (width, height), "white")
    buf = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(buf, format="JPEG", exif=exif)
    else:
        im.save(buf, format="JPEG")
    return buf.getvalue()


def _size(data: bytes) -> tuple:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        return im.size


def test_exif_orientation_is_applied_and_plain_photos_are_left_alone():
    plain = _jpeg()
    assert auto_orient.exif_upright(plain) == plain
    assert _size(auto_orient.exif_upright(_jpeg(orientation=6))) == (20, 40)
    assert auto_orient.exif_upright(b"not an image") == b"not an image"


def test_the_image_reader_applies_exif_for_every_path(tmp_path):
    from bll.formats import content

    p = tmp_path / "竖着拍.jpg"
    p.write_bytes(_jpeg(orientation=8))
    got = content.read_content(p)
    assert got.fmt == "image" and _size(got.images[0]) == (20, 40)


def test_an_image_is_turned_by_the_vision_answer(monkeypatch):
    monkeypatch.setattr(scan, "ask_turn", lambda rgb, should_stop=None: (90, ""))
    data, said, stopped = auto_orient.upright_image(_jpeg())
    assert _size(data) == (20, 40) and said == "图片横着，读之前转正了" and not stopped
    monkeypatch.setattr(scan, "ask_turn", lambda rgb, should_stop=None: (0, ""))
    assert auto_orient.upright_image(_jpeg())[1:] == ("", False)
    monkeypatch.setattr(scan, "ask_turn", lambda rgb, should_stop=None: (None, scan._STOPPED))  # noqa: SLF001
    assert auto_orient.upright_image(_jpeg())[2] is True
    assert auto_orient.upright_image(_jpeg(), vision=False) == (_jpeg(), "", False)


# ======================================================================= AI 收件箱读文件

def _order_file(tmp_path, name, kind, writer):
    from bll.inbox import evidence
    from tests.inbox_builders import add_file, add_order, new_db

    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, name, kind=kind)
    p = tmp_path / name
    writer(p)
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
    conn.commit()
    data = evidence.load(conn, oid)
    return conn, data, next(x for x in data.files if x["id"] == fid)


def test_the_inbox_reads_an_upside_down_pdf_the_right_way_round(tmp_path):
    from bll.inbox import ai_read
    from bll.inbox.config import inbox_settings

    conn, data, f = _order_file(tmp_path, "倒着的合同.pdf", "pdf",
                                lambda p: _set_rotation(_char_pdf(tmp_path / "src.pdf"), p, 180))
    text, transcribed, _why, transient, _origin, told = ai_read._source_full(  # noqa: SLF001
        conn, data, f, settings=inbox_settings())
    assert "93395.15" in text and not transcribed and not transient
    assert told == "第 1 页倒着，读之前转正了"
    off = dict(inbox_settings(), ai=dict(inbox_settings()["ai"], auto_orient=False))
    text, *_rest = ai_read._source_full(conn, data, f, settings=off)  # noqa: SLF001
    assert "93395.15" not in text                              # 关掉就照原样读（倒读的那一份）


def test_the_inbox_turns_an_image_before_transcribing(tmp_path, monkeypatch):
    from bll.ai import availability
    from bll.formats import ai_convert
    from bll.inbox import ai_read
    from bll.inbox.config import inbox_settings

    seen: list = []
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(scan, "ask_turn", lambda rgb, should_stop=None: (270, ""))

    def fake_extract(got, should_stop=None):
        seen.append(_size(got.images[0]))
        return ai_convert.AiText(ok=True, text="业务员：张三")

    monkeypatch.setattr(ai_convert, "extract_text", fake_extract)
    conn, data, f = _order_file(tmp_path, "照片.jpg", "jpg", lambda p: p.write_bytes(_jpeg()))
    text, transcribed, _why, _t, _o, told = ai_read._source_full(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert text == "业务员：张三" and transcribed
    assert seen == [(20, 40)] and told == "图片横着，读之前转正了"


def test_a_vector_drawing_pdf_without_text_goes_to_the_model(tmp_path, monkeypatch):
    """字被转成了线条的矢量图纸 PDF：原先记成没读成，现在交给模型认（只算可推断、来自图纸）。"""
    from bll.formats import ai_convert
    from bll.inbox import ai_read

    class _Got:
        text = ""
        raw_pdf = ("图.pdf", b"%PDF-1.4")
        images: list = []

    monkeypatch.setattr(ai_convert, "extract_text",
                        lambda got, should_stop=None: ai_convert.AiText(ok=True, text="玻璃配置 6+12A+6"))
    assert ai_read._drawing_source(_Got(), "pdf", True) == (  # noqa: SLF001
        "玻璃配置 6+12A+6", True, "", False, ai_read.ORIGIN_DRAWING)
    monkeypatch.setattr(ai_convert, "extract_text",
                        lambda got, should_stop=None: ai_convert.AiText(ok=False, note="连不上模型服务",
                                                                         transient=True))
    assert ai_read._drawing_source(_Got(), "pdf", True) == ("", False, "连不上模型服务", True, "")  # noqa: SLF001


def test_a_ruled_document_is_read_as_text_not_as_a_drawing(tmp_path, monkeypatch):
    """首页写着任务单 / 合同抬头、画满表格线的单据（`legacy_kind` 改判 pdf_text）：照文字版读，不挂「被判成矢量图纸」。"""
    from bll.formats import content, sniff
    from bll.inbox import ai_read
    from bll.inbox.config import inbox_settings
    from bll.parsers import registry

    conn, data, f = _order_file(tmp_path, "任务单.pdf", "pdf", lambda p: _text_pdf(p))
    real = sniff.sniff
    monkeypatch.setattr(sniff, "sniff", lambda p: sniff.Sniff(path=str(p), kind="pdf_vector", pdf=real(p).pdf))
    monkeypatch.setattr(registry, "legacy_kind", lambda kind, path: "pdf_text")
    seen: list = []
    orig = content.read_content

    def spy(path, *a, **k):
        seen.append(getattr(k.get("known"), "kind", ""))
        return orig(path, *a, **k)

    monkeypatch.setattr(content, "read_content", spy)
    text, *_rest = ai_read._source_full(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert seen == ["pdf_text"] and "93395.15" in text


def test_the_reader_defaults_agree_with_the_template():
    from bll.inbox import ai_read
    from bll.inbox.config import INBOX_DEFAULTS, inbox_settings

    assert INBOX_DEFAULTS["ai"]["auto_orient"] is ai_read.AUTO_ORIENT is True
    assert INBOX_DEFAULTS["ai"]["orient_scan_pages"] == ai_read.ORIENT_SCAN_PAGES
    ai = inbox_settings()["ai"]
    assert ai["auto_orient"] is True and ai["orient_scan_pages"] == ai_read.ORIENT_SCAN_PAGES
    for off in (False, "false", "否"):
        assert not ai_read.auto_orient_on({"ai": {"auto_orient": off}})
    json.dumps(ai)                                             # 能进指纹的那一份是可序列化的
