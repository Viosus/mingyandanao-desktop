"""读文件补五个洞 + 千问读不成时交给文档解析服务（阿里百炼 ParseX）兜底（2026-11-08）。

用户：「你去锦绣前程的oss里面挑10份。正好也看看现在我们的文件读写有什么问题。」→「修是肯定要修的……能否在qwen不力的时候
让parseX协助工作？」→「这个数据暴露的风险需要记下来，以后有一刻需要告诉在意这件事的公司。其他你放心干吧。」

五个洞（真文件真跑在会话 scratchpad，没进仓库；结论在 CLAUDE.md）：
1. Word 里贴的截图一个字读不出 → 图收进 `images`，下游照扫描件那样抄字；
2. 「字画成了线条」的 PDF 页（文字转曲线）当文字页读、整份又被判成图纸 → 按图读；
3. 图只盖住六成的扫描页 + 8 个字的水印 → 按扫描页读（水印那道门槛 0.8 → 0.3）；
4. 视觉抄字只抄出几个字也算读成 → 先换强一档的千问重抄，还短交给 ParseX；
5. 收件箱里读失败过的记录读法改好了也不重读 → READER_REV 6 再读一遍。
全程假模型、假服务器（httpx.MockTransport），不联网、不碰库。
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest

from bll.formats import ai_convert, parsex
from bll.formats.content import Content, read_content

_CFG = {"mock": False,
        "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "sk-test",
                 "model": "qwen3.8-max"}}


# ---------------------------------------------------------------- 造文件

def _png(w: int, h: int, color=(200, 60, 60)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def _jpeg(w: int, h: int, color=(30, 120, 200)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _outlined_pdf(path: Path, *, shapes: int = 50, points: int = 80, note: str = "batch 2026-11 ok") -> Path:
    """第 1 页的「字」是一块块填充的轮廓（约 4000 段），文字层只有一行批注——文字转曲线的单据就是这个样子。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for k in range(shapes):
        x0, y0 = 40 + (k % 10) * 50, 700 - (k // 10) * 60
        pth = c.beginPath()
        pth.moveTo(x0, y0)
        for j in range(points):
            pth.lineTo(x0 + (j % 9) * 4, y0 + (j % 7) * 5)
        pth.close()
        c.drawPath(pth, fill=1, stroke=0)
    c.setFont("Helvetica", 8)
    c.drawString(40, 40, note)
    c.showPage()
    c.save()
    return path


def _drawing_pdf(path: Path) -> Path:
    """真图纸的样子：几百条只描线的线 + 几个标注。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for k in range(400):
        c.line(20 + k, 100, 20 + k, 300)
    c.setFont("Helvetica", 8)
    c.drawString(40, 40, "B-1 1200x800 B-2 900x600")
    c.showPage()
    c.save()
    return path


def _partial_scan_pdf(path: Path, cover: float, mark: str = "CamScanner scan") -> Path:
    """一张图盖住页面的 `cover` 那么多 + 一行扫描 App 的水印。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(ImageReader(io.BytesIO(_png(600, 600, (200, 200, 200)))), 0, A4[1] * (1 - cover),
                width=A4[0], height=A4[1] * cover)
    c.setFont("Helvetica", 7)
    c.drawString(20, 10, mark)
    c.showPage()
    c.save()
    return path


def _scan_pdf(path: Path, pages: int) -> Path:
    """几页纯扫描（整页一张图，没有文字层）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for k in range(pages):
        c.drawImage(ImageReader(io.BytesIO(_png(300, 420, (230, 230 - k, 230)))), 0, 0, width=A4[0], height=A4[1])
        c.showPage()
    c.save()
    return path


def _docx(path: Path, pictures: list[bytes], text: str = "") -> Path:
    from docx import Document

    doc = Document()
    if text:
        doc.add_paragraph(text)
    for data in pictures:
        doc.add_picture(io.BytesIO(data))
    doc.save(str(path))
    return path


def _doc_with_data_stream(monkeypatch, text: str, data_stream: bytes) -> bytes:
    """老版 Word：在 `make_doc` 造的那份里再加一条 Data 流（贴进去的图都存在这条流里）。"""
    import tests.test_old_office_formats as old

    real = old.ole2
    monkeypatch.setattr(old, "ole2", lambda streams: real(list(streams) + [("Data", data_stream)]))
    try:
        return old.make_doc(text, None)
    finally:
        monkeypatch.setattr(old, "ole2", real)


@pytest.fixture
def parsex_on(monkeypatch):
    """这条用例里文档解析服务「能交」（断网旗摘掉、读过的忘掉）；交出去的一律落在用例自己的假服务器上。"""
    monkeypatch.setattr(parsex, "_BLOCKED", "")
    monkeypatch.setattr(parsex, "_nap", lambda seconds, should_stop: None)
    parsex.forget()
    yield
    parsex.forget()


# ---------------------------------------------------------------- 洞 2：字画成了线条的 PDF 页

def test_outlined_text_needs_all_three_conditions() -> None:
    from bll.dwg.pdf_classify import PageStats, outlined_text

    # 量过的那份加工单第 1 页：填充 12.5 万段、描线 576 段、文字层 64 字
    assert outlined_text(PageStats(filled=125547, stroked=576), 64)
    # 真图纸：描线为主
    assert not outlined_text(PageStats(filled=308, stroked=2272), 0)
    # 带一个复杂矢量 logo 的合同：填充不少，但文字层几百字（不到 20 倍）
    assert not outlined_text(PageStats(filled=4000, stroked=100), 600)
    # 填充太少
    assert not outlined_text(PageStats(filled=2999, stroked=0), 0)
    # 填充与描线一半一半（彩色示意图）
    assert not outlined_text(PageStats(filled=5000, stroked=5000), 10)
    # 一个路径都没有
    assert not outlined_text(PageStats(), 0)


def test_page_stats_counts_filled_and_stroked_paths(tmp_path) -> None:
    from bll.dwg.pdf_classify import image_cover_of_pages, page_stats

    outlined = page_stats(_outlined_pdf(tmp_path / "曲线.pdf"), [1])[1]
    assert outlined.filled >= 3000 and outlined.stroked == 0 and outlined.cover == 0.0
    drawing = page_stats(_drawing_pdf(tmp_path / "图纸.pdf"), [1])[1]
    assert drawing.stroked >= 500 and drawing.filled == 0
    scan = _partial_scan_pdf(tmp_path / "扫描.pdf", 0.6)
    assert abs(page_stats(scan, [1])[1].cover - 0.6) < 0.02
    # 老接口照旧只交覆盖率
    assert abs(image_cover_of_pages(scan, [1])[1] - 0.6) < 0.02
    # 读不了不抛
    assert page_stats(tmp_path / "没有这份.pdf", [1]) == {}


def test_outlined_pages_are_read_as_scans_not_drawings(tmp_path) -> None:
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    p = _outlined_pdf(tmp_path / "加工单.pdf")
    got = sniff(p)
    assert got.kind == "pdf_vector", "判档那道线照旧不动（格式页转 CAD 靠它）"
    assert legacy_kind(got, p) == "pdf_scan", "导入、对话卡片、核对框按扫描件走"
    c = read_content(p)
    assert c.ok and c.outlined == [1]
    assert not c.text.strip(), "那一行批注不是这一页的全部内容，不许当文字层用"
    assert c.raw_pdf is not None or c.images
    assert any("画成线条" in f for f in c.flags), c.flags
    assert not any("矢量图纸" in f for f in c.flags), "字画成线条的那种不是图纸，别再说被判成矢量图纸"


def test_a_real_vector_drawing_still_reads_as_a_drawing(tmp_path) -> None:
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    p = _drawing_pdf(tmp_path / "图纸.pdf")
    assert legacy_kind(sniff(p), p) == "pdf_vector"
    c = read_content(p)
    assert c.outlined == [] and "B-1 1200x800" in c.text and c.raw_pdf is None


# ---------------------------------------------------------------- 洞 3：图只盖住几成的扫描页

def test_a_watermark_page_whose_picture_covers_sixty_percent_is_a_scan(tmp_path) -> None:
    c = read_content(_partial_scan_pdf(tmp_path / "孔位图.pdf", 0.6))
    assert c.ok and not c.text.strip()
    assert c.raw_pdf is not None or c.images
    assert any("水印" in f and "内容是一张图" in f for f in c.flags), c.flags


def test_a_small_picture_beside_short_text_stays_a_text_page(tmp_path) -> None:
    c = read_content(_partial_scan_pdf(tmp_path / "小图.pdf", 0.2))
    assert "CamScanner scan" in c.text and c.raw_pdf is None
    assert not any("水印" in f for f in c.flags)


def test_the_watermark_cover_floor_is_read_from_config_and_shared_with_auto_orient(tmp_path, monkeypatch) -> None:
    from bll.formats import auto_orient, content

    assert content.watermark_cover_floor({}) == content.PDF_WATERMARK_COVER == 0.3
    assert content.watermark_cover_floor({"pdf": {"scan_watermark_cover": 0.8}}) == 0.8
    assert content.watermark_cover_floor({"pdf": {"scan_watermark_cover": "坏"}}) == 0.3
    assert content.watermark_cover_floor({"pdf": {"scan_watermark_cover": 7}}) == 1.0
    p = _partial_scan_pdf(tmp_path / "孔位图.pdf", 0.6)
    # 收件箱摆正方向判「这一页是扫描页」用的是同一个门槛：0.6 的那页要问方向
    assert auto_orient._scan_pages(p, {0: 15}) == [0]
    monkeypatch.setattr(content, "watermark_cover_floor", lambda cfg=None: 0.8)
    assert auto_orient._scan_pages(p, {0: 15}) == []


# ---------------------------------------------------------------- 洞 1：Word 里贴的图

def test_docx_pictures_are_taken_and_logos_are_not(tmp_path) -> None:
    from bll.parsers.docx_io import docx_images

    big, logo = _png(300, 200), _png(40, 40, (10, 200, 10))
    p = _docx(tmp_path / "底单.docx", [big, logo])
    got = docx_images(p)
    assert [name.rsplit(".", 1)[-1] for name, _d in got] == ["png", "png"] and got[0][1] == big
    c = read_content(p)
    assert c.ok, c.note
    assert len(c.images) == 1, "小于最小像素的 logo 不收"
    assert c.note == "这份 Word 里没有文字，只有 1 张图片" and "读文件里贴的图片" in c.method
    assert c.is_visual

    with_text = read_content(_docx(tmp_path / "说明.docx", [big], text="加工要求见下图"))
    assert with_text.ok and "加工要求见下图" in with_text.text and len(with_text.images) == 1
    assert with_text.note == "读出 1 段文字、0 张表格，还有 1 张图片"


def test_word_pictures_have_a_cap_and_vector_metafiles_are_said() -> None:
    from bll.formats.content import _take_word_images

    out = Content()
    blobs = [("word/media/image1.emf", b"not a bitmap"), _png(200, 200, (1, 2, 3)), _png(200, 200, (4, 5, 6)),
             ("word/media/image4.png", _png(200, 200, (7, 8, 9))), b"broken"]
    _take_word_images(out, blobs, {"word": {"max_images": 2, "min_image_pixels": 100}})
    assert len(out.images) == 2
    assert any("超过了一次读的上限（2 张）" in f for f in out.flags), out.flags
    assert any("EMF / WMF" in f for f in out.flags), out.flags
    # 照片照 EXIF 摆正、别的位图转 PNG：交出去的一律是解得开的图
    from PIL import Image

    for data in out.images:
        Image.open(io.BytesIO(data)).verify()
    # 配置写坏照缺省
    out2 = Content()
    _take_word_images(out2, [_png(300, 200)], {"word": {"max_images": "坏"}})
    assert len(out2.images) == 1


def test_old_word_pictures_are_found_in_the_data_stream(tmp_path, monkeypatch) -> None:
    from bll.parsers.doc_io import doc_images

    png, jpg = _png(320, 240), _jpeg(320, 240)
    stream = b"\x00" * 37 + png + b"\x11" * 23 + jpg + b"\x00" * 11 + png      # 同一张存了两遍只收一张
    p = tmp_path / "底单.doc"
    p.write_bytes(_doc_with_data_stream(monkeypatch, "标题\r图\x01片\r", stream))
    got = doc_images(p)
    assert got == [png, jpg], "PNG 截到 IEND、JPEG 截到能解出整张图的结尾；重复的不收"
    c = read_content(p)
    assert c.ok and "标题" in c.text and len(c.images) == 2
    assert c.note == "读出 2 段文字、0 张表格，还有 2 张图片"
    assert not any("图片或图形" in f for f in c.flags), "取到了图就不再说「图上的内容没有进来」"
    # 坏文件不抛
    bad = tmp_path / "坏.doc"
    bad.write_bytes(b"not ole2")
    assert doc_images(bad) == []


def test_old_word_without_pictures_keeps_its_own_flag(tmp_path, monkeypatch) -> None:
    p = tmp_path / "说明.doc"
    p.write_bytes(_doc_with_data_stream(monkeypatch, "标题\r图\x01片\r", b"\x00" * 64))
    c = read_content(p)
    assert c.ok and not c.images
    assert any("图片或图形" in f for f in c.flags), "一张图都没取到时照旧说 doc 那一句"


def test_check_box_transcribes_pictures_pasted_into_word(tmp_path, monkeypatch) -> None:
    from bll.check.from_files import Box, read_into

    p = _docx(tmp_path / "底单.docx", [_png(300, 200)])
    seen = []

    def fake_extract(content, **kw):
        seen.append(len(content.images))
        return ai_convert.AiText(ok=True, text="编号|宽|高\nB-1|1200|800\nB-2|900|600", method="读图上的字")

    monkeypatch.setattr(ai_convert, "extract_text", fake_extract)
    box = Box(label="核对框 1")
    read_into(box, p)
    bf = box.files[0]
    assert seen == [1] and bf.read and bf.by_model and not bf.retry
    assert any("B-1" in t and "1200" in t for t in box.texts)
    assert "1 张图片：" in bf.note

    monkeypatch.setattr(ai_convert, "extract_text",
                        lambda content, **kw: ai_convert.AiText(ok=False, note="连不上模型服务"))
    box2 = Box(label="核对框 2")
    read_into(box2, p)
    assert box2.files[0].note == "这份 Word 里只有 1 张图片，没读出内容：连不上模型服务"
    assert box2.files[0].retry and not box2.files[0].read


# ---------------------------------------------------------------- 洞 4：抄得太短、千问没成

def _vision_fake(monkeypatch, answers: dict, calls: list):
    """假的看图抄字：按模型名交字（"" = 配置里那个）。"""
    def fake(prompt, images, *, cfg, progress, should_stop=None, model=""):
        calls.append(model)
        got = answers.get(model, answers.get("*"))
        if isinstance(got, tuple):
            return got
        return {"text": got}, "", False

    monkeypatch.setattr(ai_convert, "_ask_vision_x", fake)


def _image_content() -> Content:
    return Content(path="草图.jpg", kind="image", fmt="image", ok=True, images=[_png(300, 300)], pages=1)


def test_a_short_transcript_is_retried_on_the_stronger_model_first(monkeypatch) -> None:
    calls: list = []
    _vision_fake(monkeypatch, {"": "1.2.TI", "strong": "B-1 1200×800 3片 精磨四边 钢化 打CCC标"}, calls)
    monkeypatch.setattr(ai_convert, "_strong_for", lambda model: "strong" if model != "strong" else "")
    monkeypatch.setattr(parsex, "transcribe_images",
                        lambda *a, **k: pytest.fail("强一档抄得够长就不交给文档解析服务"))
    got = ai_convert.extract_text(_image_content())
    assert calls == ["", "strong"]
    assert got.ok and got.text.startswith("B-1") and got.needs_review


def test_when_both_qwen_tries_are_short_parsex_gets_the_pictures(monkeypatch) -> None:
    calls: list = []
    _vision_fake(monkeypatch, {"": "1.2.TI", "strong": "1.2.T1 R"}, calls)
    monkeypatch.setattr(ai_convert, "_strong_for", lambda model: "strong" if model != "strong" else "")
    asked = []

    def fake_parse(images, **kw):
        asked.append((len(images), kw.get("why")))
        return parsex.ParseText(text="草图 B-1 宽 1200 高 800 数量 3 片", pages=1, ok=True)

    monkeypatch.setattr(parsex, "transcribe_images", fake_parse)
    got = ai_convert.extract_text(_image_content())
    assert got.ok and "1200" in got.text
    assert asked and asked[0][0] == 1 and "个字" in asked[0][1]

    # 它也没读成：照两次里长的那份
    monkeypatch.setattr(parsex, "transcribe_images", lambda *a, **k: parsex.ParseText(note="没开通"))
    got2 = ai_convert.extract_text(_image_content())
    assert got2.ok and got2.text == "1.2.T1 R"


def test_no_strong_retry_when_switched_off(monkeypatch) -> None:
    calls: list = []
    _vision_fake(monkeypatch, {"": "1.2.TI"}, calls)
    monkeypatch.setattr(ai_convert, "_strong_for", lambda model: "strong")
    monkeypatch.setattr(ai_convert, "_transcribe_opts", lambda: {"min_chars": 12, "retry_strong": False})
    monkeypatch.setattr(parsex, "transcribe_images", lambda *a, **k: parsex.ParseText(note="关着"))
    got = ai_convert.extract_text(_image_content())
    assert calls == [""] and got.ok and got.text == "1.2.TI"


def test_a_qwen_failure_on_pictures_falls_back_to_parsex(monkeypatch) -> None:
    calls: list = []
    _vision_fake(monkeypatch, {"*": (None, "连不上模型服务", True)}, calls)
    monkeypatch.setattr(parsex, "transcribe_images",
                        lambda images, **kw: parsex.ParseText(text="一整页的字" * 5, pages=1, ok=True))
    got = ai_convert.extract_text(_image_content())
    assert got.ok and got.text.startswith("一整页的字") and calls == [""], "千问报错不再换强一档，直接兜底"

    monkeypatch.setattr(parsex, "transcribe_images", lambda images, **kw: parsex.ParseText(note="没读成"))
    failed = ai_convert.extract_text(_image_content())
    assert not failed.ok and failed.note == "连不上模型服务" and failed.transient, "兜底也没成：照旧说千问那边的原因"


def test_a_format_error_is_retried_on_the_stronger_model_before_parsex(monkeypatch) -> None:
    calls: list = []
    _vision_fake(monkeypatch, {"": (None, "模型这次没有按格式回答。", False),
                               "strong": "B-1 1200×800 3片 精磨四边 钢化"}, calls)
    monkeypatch.setattr(ai_convert, "_strong_for", lambda model: "strong" if model != "strong" else "")
    monkeypatch.setattr(parsex, "transcribe_images", lambda *a, **k: pytest.fail("强一档抄成了就不交出去"))
    got = ai_convert.extract_text(_image_content())
    assert calls == ["", "strong"] and got.ok and got.text.startswith("B-1")


def test_a_list_of_lines_is_a_transcript_only_for_the_copy_prompts() -> None:
    salvage = ai_convert._salvage_text_reply                      # noqa: SLF001
    copy_prompt = "请把图上能看到的全部文字逐字抄录下来……只输出一个 JSON 对象：" + ai_convert._TEXT_REPLY  # noqa: SLF001
    assert salvage(copy_prompt, '[\n "1.2.TI",\n "10mm厚超白钢化", "470x2710-②"]') == {
        "text": "1.2.TI\n10mm厚超白钢化\n470x2710-②"}
    assert salvage(copy_prompt, '```json\n["甲", 12]\n```') == {"text": "甲\n12"}
    assert salvage(copy_prompt, '[{"text": "第一行"}, {"text": "第二行"}]') == {"text": "第一行\n第二行"}
    assert salvage(copy_prompt, '"整段字"') == {"text": "整段字"}
    for bad in ('[["嵌套"]]', "[]", "不是 JSON", "[true]", '""'):
        assert salvage(copy_prompt, bad) is None, bad
    assert salvage("请把图上的内容整理成一张表", '["甲", "乙"]') is None, "别的问法交回列表照旧算没按格式回答"


def test_the_vision_helper_keeps_a_list_reply_to_the_copy_prompt(monkeypatch) -> None:
    from types import SimpleNamespace

    from bll.ai import llm_client

    reply = '[\n  "1.2.TI",\n  "10mm厚超白钢化",\n  "470x2710-②",\n  "眼直径1cm"\n]'
    monkeypatch.setattr(llm_client, "chat",
                        lambda messages, **kw: SimpleNamespace(stopped=False, truncated=False, content=reply))
    monkeypatch.setattr(parsex, "transcribe_images", lambda *a, **k: pytest.fail("千问抄成了就不交出去"))
    got = ai_convert.extract_text(_image_content())
    assert got.ok and "10mm厚超白钢化" in got.text and "眼直径1cm" in got.text


def test_pages_that_came_back_as_pictures_only_are_said(monkeypatch) -> None:
    monkeypatch.setattr(ai_convert, "_ask_text_x",
                        lambda prompt, **kw: (None, "模型这一次没有按格式回答，请再试一次。", False))
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: parsex.ParseText(
        text="订单明细表 " * 10, pages=2, ok=True, picture_pages=(3, 4)))
    got = ai_convert.extract_text(_pdf_content())
    assert got.ok and "第 3、4 页只有图，上面的字没有进来" in got.flags
    rescued = ai_convert.rescue_raw_pdf(_pdf_content(), "出错了")
    assert rescued is not None and "第 3、4 页只有图，上面的字没有进来" in rescued.flags

    _vision_fake(monkeypatch, {"*": (None, "连不上模型服务", True)}, [])
    monkeypatch.setattr(parsex, "transcribe_images", lambda images, **kw: parsex.ParseText(
        text="一整页的字" * 5, pages=1, ok=True, picture_pages=(2,)))
    pics = ai_convert.extract_text(_image_content())
    assert pics.ok and "第 2 张图上的字没有读出来" in pics.flags


def test_picture_only_pages_ignore_page_numbers_and_count_from_one() -> None:
    layouts = [
        _para(0, "订单明细"),
        {"type": "figure", "pageNum": 1, "markdownContent": "![](http://x/a.png)"},
        {"type": "foot_pagenum", "pageNum": 1, "markdownContent": "2/4"},
        {"type": "stamp", "pageNum": [2], "markdownContent": "![](http://x/b.png)"},
        _para(3, ""),                                           # 空着的页不算「只有图」
        {"type": "head_image", "pageNum": 0, "markdownContent": "亚"},
    ]
    assert parsex.picture_only_pages(layouts) == (2, 3)
    assert parsex.picture_only_pages([]) == ()


def test_stopping_never_hands_anything_to_parsex(monkeypatch) -> None:
    _vision_fake(monkeypatch, {"*": (None, ai_convert._STOPPED, True)}, [])
    monkeypatch.setattr(parsex, "transcribe_images", lambda *a, **k: pytest.fail("按了停止不许再交出去"))
    got = ai_convert.extract_text(_image_content())
    assert got.note == ai_convert._STOPPED and got.transient


def _pdf_content() -> Content:
    return Content(path="回传合同.pdf", kind="pdf_scan", fmt="pdf_scan", ok=True, pages=2,
                   raw_pdf=("回传合同.pdf", b"%PDF-1.4 fake"))


def test_a_whole_pdf_qwen_could_not_read_goes_to_parsex(monkeypatch) -> None:
    monkeypatch.setattr(ai_convert, "_ask_text_x",
                        lambda prompt, **kw: (None, "模型这一次没有按格式回答，请再试一次。", False))
    seen = []

    def fake(name, data, **kw):
        seen.append((name, kw.get("why")))
        return parsex.ParseText(text="【第 1 页】\n合同号 20260814051-1\n【第 2 页】\n合计 622384.45", pages=2, ok=True)

    monkeypatch.setattr(parsex, "transcribe", fake)
    got = ai_convert.extract_text(_pdf_content())
    assert got.ok and "622384.45" in got.text and got.method == ai_convert._METHOD_WHOLE_PDF and got.needs_review
    assert seen == [("回传合同.pdf", "模型这一次没有按格式回答，请再试一次。")]

    # 千问读成了但只抄出几个字，也交给它
    monkeypatch.setattr(ai_convert, "_ask_text_x", lambda prompt, **kw: ({"text": "扫描全能王"}, "", False))
    seen.clear()
    short = ai_convert.extract_text(_pdf_content())
    assert short.ok and "622384.45" in short.text and seen and "个字" in seen[0][1]


def test_rescue_raw_pdf_only_when_qwen_failed_on_a_bare_pdf(monkeypatch) -> None:
    hit = []
    monkeypatch.setattr(parsex, "transcribe",
                        lambda name, data, **kw: hit.append(name) or parsex.ParseText(text="抄出来的全文", ok=True))
    assert ai_convert.rescue_raw_pdf(_pdf_content(), "") is None, "没出错不兜"
    assert ai_convert.rescue_raw_pdf(_pdf_content(), ai_convert._STOPPED) is None, "按了停止不兜"
    with_notes = _pdf_content()
    with_notes.text = "临时信息：交期 10 天"
    assert ai_convert.rescue_raw_pdf(with_notes, "出错了") is None, "正文另有字的那条路先抄后填，不在这里兜"
    assert hit == []
    got = ai_convert.rescue_raw_pdf(_pdf_content(), "出错了")
    assert got is not None and got.text == "抄出来的全文" and got.raw_pdf is None and hit == ["回传合同.pdf"]
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: parsex.ParseText(note="没读成"))
    assert ai_convert.rescue_raw_pdf(_pdf_content(), "出错了") is None


def test_to_table_retries_with_the_parsex_transcript_after_a_whole_pdf_failure(monkeypatch) -> None:
    calls = []

    def fake_ask_text(prompt, *, cfg, progress, pdf=None, should_stop=None, model=None):
        calls.append(pdf is not None)
        if pdf is not None:
            return None, "模型这一次没有按格式回答，请再试一次。"
        return {"headers": ["编号", "宽", "高"], "rows": [["B-1", "1200", "800"]]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake_ask_text)
    monkeypatch.setattr(parsex, "transcribe",
                        lambda name, data, **kw: parsex.ParseText(text="编号|宽|高\nB-1|1200|800", pages=1, ok=True))
    got = ai_convert.to_table(_pdf_content())
    assert calls == [True, False]
    assert got.ok and got.rows == [["B-1", "1200", "800"]]


# ---------------------------------------------------------------- 大扫描件整份交给它

def test_a_big_scan_goes_whole_to_parsex_and_the_missing_pages_line_goes_away(tmp_path, monkeypatch) -> None:
    from bll.formats import content as content_mod

    p = _scan_pdf(tmp_path / "订单.pdf", 7)
    monkeypatch.setattr(content_mod, "_fits_direct", lambda path: False)      # 当它大到整份直发不了
    monkeypatch.setattr(parsex, "available", lambda cfg=None: (True, ""))
    c = read_content(p)
    assert c.raw_pdf is None and c.remote_pdf is not None and len(c.images) == 5
    cut = [f for f in c.flags if "没有进来" in f]
    assert cut and c.remote_cut == cut, "那句照样写进 flags，原文另记一份"

    sent = []
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: sent.append(name)
                        or parsex.ParseText(text="七页的字" * 10, pages=7, ok=True))
    monkeypatch.setattr(ai_convert, "_ask_vision_x", lambda *a, **k: pytest.fail("整份读成了就不再看渲好的那几页"))
    got = ai_convert.extract_text(c)
    assert got.ok and sent == ["订单.pdf"] and not any("没有进来" in f for f in got.flags)

    # 它把后几页只认成图（加工图那种）：那几页照实说
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: parsex.ParseText(
        text="前五页的字" * 10, pages=5, ok=True, picture_pages=(6, 7)))
    part = ai_convert.extract_text(c)
    assert "第 6、7 页只有图，上面的字没有进来" in part.flags
    assert not any(f in part.flags for f in c.remote_cut)
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: sent.append(name)
                        or parsex.ParseText(text="七页的字" * 10, pages=7, ok=True))

    # 先抄后填那条路：说过一遍的话不说两遍，整份已经在正文里了就别再挂着
    shot, _said = ai_convert.transcribe_first(c)
    assert shot.text.count("七页的字") == 10 and shot.remote_pdf is None
    assert not any("没有进来" in f for f in shot.flags)
    assert len(shot.flags) == len(set(shot.flags))


def test_when_parsex_cannot_read_the_big_scan_the_missing_pages_line_stays(tmp_path, monkeypatch) -> None:
    from bll.formats import content as content_mod

    p = _scan_pdf(tmp_path / "订单.pdf", 7)
    monkeypatch.setattr(content_mod, "_fits_direct", lambda path: False)
    monkeypatch.setattr(parsex, "available", lambda cfg=None: (True, ""))
    c = read_content(p)
    monkeypatch.setattr(parsex, "transcribe", lambda name, data, **kw: parsex.ParseText(note="没读成", transient=True))
    monkeypatch.setattr(ai_convert, "_ask_vision_x",
                        lambda prompt, images, **kw: ({"text": "前五页的字" * 20}, "", False))
    got = ai_convert.extract_text(c)
    assert got.ok and got.text.startswith("前五页的字")
    assert [f for f in got.flags if "没有进来" in f] == c.remote_cut


def test_merged_files_never_carry_the_whole_scan_and_keep_saying_pages_are_missing(tmp_path, monkeypatch) -> None:
    from bll.formats import content as content_mod
    from bll.formats.content import read_contents

    p = _scan_pdf(tmp_path / "订单.pdf", 7)
    note = tmp_path / "说明.txt"
    note.write_text("交期 10 天", encoding="utf-8")
    monkeypatch.setattr(content_mod, "_fits_direct", lambda path: False)
    monkeypatch.setattr(parsex, "available", lambda cfg=None: (True, ""))
    merged = read_contents([p, note])
    assert merged.remote_pdf is None and all(part.remote_pdf is None for part in merged.parts)
    assert any(f.startswith("订单.pdf：") and "没有进来" in f for f in merged.flags), merged.flags


def test_a_big_scan_is_not_offered_when_parsex_is_off_or_the_file_is_too_big(tmp_path, monkeypatch) -> None:
    from bll.formats import content as content_mod

    p = _scan_pdf(tmp_path / "订单.pdf", 7)
    monkeypatch.setattr(content_mod, "_fits_direct", lambda path: False)
    off = read_content(p)                      # 测试里断网旗竖着：用不上
    assert off.remote_pdf is None and off.remote_cut == [] and any("没有进来" in f for f in off.flags)
    monkeypatch.setattr(parsex, "available", lambda cfg=None: (True, ""))
    monkeypatch.setattr(parsex, "max_bytes", lambda: 10)
    assert read_content(p).remote_pdf is None


# ---------------------------------------------------------------- 文档解析服务本身

class _FakeParseX:
    """照 2026-11-08 实测的回包形状演一个 ParseX：上传 → 提交 → 轮询（先不就绪两次）→ 翻页交结果 → 删上传的那份。"""

    def __init__(self, layouts: list, *, upload_status: int = 200, result_status: str = "success",
                 fail_body: dict | None = None):
        self.layouts = layouts
        self.upload_status = upload_status
        self.result_status = result_status
        self.fail_body = fail_body or {}
        self.uploads = 0
        self.deleted: list[str] = []
        self.polls: list[int] = []
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        assert request.url.scheme == "https" and request.url.host == "dashscope.aliyuncs.com"
        assert request.headers.get("authorization") == "Bearer sk-test"
        if request.method == "POST" and path == "/compatible-mode/v1/files":
            self.uploads += 1
            assert request.headers.get("x-dashscope-inner-include-url") == "true"
            if self.upload_status != 200:
                return httpx.Response(self.upload_status, json=self.fail_body)
            return httpx.Response(200, json={"id": "file-1"})
        if request.method == "DELETE":
            self.deleted.append(path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"deleted": True})
        assert request.headers.get("x-dashscope-ossresourceresolve") == "enable"
        body = json.loads(request.content.decode("utf-8"))
        if path.endswith("/parse/submit"):
            assert body["file_url"] == "oss://bailian/file-1"
            assert body["output"]["layout_table_format"] == "html"
            return httpx.Response(200, json={"data": {"biz_id": "biz-1"}})
        if path.endswith("/parse/result"):
            self.polls.append(int(body.get("step_start") or 0))
            if len(self.polls) == 1:
                return httpx.Response(409, json={"code": "ResultNotReady"})
            if len(self.polls) == 2:
                return httpx.Response(200, json={"code": "ResultNotReady"})
            if self.result_status != "success":
                return httpx.Response(200, json={"data": {"status": self.result_status}})
            start = int(body.get("step_start") or 0)
            size = int(body.get("step_size") or 100)
            return httpx.Response(200, json={"data": {"status": "success",
                                                      "layouts": self.layouts[start:start + size]}})
        raise AssertionError(f"没想到的请求：{request.method} {path}")


def _para(page: int, text: str, kind: str = "text") -> dict:
    return {"type": kind, "pageNum": page, "markdownContent": text}


def test_parsex_uploads_submits_polls_pages_through_and_deletes_the_upload(parsex_on, monkeypatch) -> None:
    from bll.ai import usage_log

    layouts = [_para(0, f"第 {i} 行") for i in range(100)] + [_para(1, "合计 622384.45"), _para(1, "", "figure")]
    fake = _FakeParseX(layouts)
    recorded = []
    monkeypatch.setattr(usage_log, "record", lambda **kw: recorded.append(kw))
    got = parsex.transcribe("回传合同.pdf", b"%PDF-1.4 fake", cfg=_CFG, why="测试",
                            transport=httpx.MockTransport(fake))
    assert got.ok and got.pages == 2 and not got.transient
    assert got.text.startswith("【第 1 页】\n第 0 行") and "【第 2 页】\n合计 622384.45" in got.text
    assert fake.polls[-2:] == [0, 100], "一次 100 块地往下翻"
    assert fake.deleted == ["file-1"], "上传的那份用完当场删"
    assert recorded and recorded[0]["profile"] == "parsex" and "测试" in recorded[0]["finish"]


def test_parsex_reads_the_same_bytes_only_once_per_run(parsex_on) -> None:
    fake = _FakeParseX([_para(0, "一行字")])
    transport = httpx.MockTransport(fake)
    first = parsex.transcribe("a.pdf", b"%PDF same", cfg=_CFG, transport=transport)
    again = parsex.transcribe("b.pdf", b"%PDF same", cfg=_CFG, transport=transport)
    assert first.ok and again.ok and again.text == first.text and fake.uploads == 1
    pics = [_png(120, 120)]
    fake2 = _FakeParseX([_para(0, "图上的字")])
    t2 = httpx.MockTransport(fake2)
    assert parsex.transcribe_images(pics, cfg=_CFG, transport=t2).ok
    assert parsex.transcribe_images(pics, cfg=_CFG, transport=t2).ok
    assert fake2.uploads == 1, "按图本身认，拼出来的 PDF 每次都不一样也认得出"


def test_parsex_failures_say_whether_they_are_temporary(parsex_on) -> None:
    denied = _FakeParseX([], upload_status=401, fail_body={"code": "InvalidApiKey", "message": "no"})
    got = parsex.transcribe("a.pdf", b"%PDF 1", cfg=_CFG, transport=httpx.MockTransport(denied))
    assert not got.ok and not got.transient and "密钥" in got.note and denied.deleted == []

    busy = _FakeParseX([], upload_status=429, fail_body={"code": "Throttling"})
    got = parsex.transcribe("a.pdf", b"%PDF 2", cfg=_CFG, transport=httpx.MockTransport(busy))
    assert not got.ok and got.transient

    overdue = _FakeParseX([], upload_status=400, fail_body={"code": "AccountOverdue"})
    assert parsex.transcribe("a.pdf", b"%PDF 3", cfg=_CFG, transport=httpx.MockTransport(overdue)).transient

    failed = _FakeParseX([], result_status="failed")
    got = parsex.transcribe("a.pdf", b"%PDF 4", cfg=_CFG, transport=httpx.MockTransport(failed))
    assert not got.ok and not got.transient and failed.deleted == ["file-1"]

    # 没成的不记住：下一次照样再交
    again = _FakeParseX([_para(0, "这回读成了")])
    assert parsex.transcribe("a.pdf", b"%PDF 4", cfg=_CFG, transport=httpx.MockTransport(again)).ok

    def broken(request):
        raise httpx.ConnectError("网断了")

    got = parsex.transcribe("a.pdf", b"%PDF 5", cfg=_CFG, transport=httpx.MockTransport(broken))
    assert not got.ok and got.transient


def test_parsex_stops_when_asked_and_does_not_bill_it(parsex_on, monkeypatch) -> None:
    from bll.ai import usage_log

    recorded = []
    monkeypatch.setattr(usage_log, "record", lambda **kw: recorded.append(kw))
    fake = _FakeParseX([_para(0, "字")])
    got = parsex.transcribe("a.pdf", b"%PDF stop", cfg=_CFG, should_stop=lambda: True,
                            transport=httpx.MockTransport(fake))
    assert got.note == parsex.STOPPED == ai_convert._STOPPED and got.transient
    assert fake.uploads == 0, "已经按了停止就不传上去"
    # 传上去之后才按的停止：不再等结果，上传的那份照样删掉
    answers = iter([False, True])
    late = _FakeParseX([_para(0, "字")])
    got = parsex.transcribe("a.pdf", b"%PDF stop late", cfg=_CFG, should_stop=lambda: next(answers, True),
                            transport=httpx.MockTransport(late))
    assert got.note == parsex.STOPPED and late.uploads == 1 and late.deleted == ["file-1"]
    assert recorded == [], "按了停止不记用量"


def test_parsex_always_talks_https_even_if_the_config_says_http(parsex_on) -> None:
    cfg = {"mock": False, "text": {"base_url": "http://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "sk-test"}}
    fake = _FakeParseX([_para(0, "字")])            # 假服务器里断言了 https
    assert parsex.transcribe("a.pdf", b"%PDF http", cfg=cfg, transport=httpx.MockTransport(fake)).ok


def test_parsex_availability_switches(parsex_on, monkeypatch) -> None:
    from bll import company

    assert parsex.available(_CFG) == (True, "")
    assert not parsex.available({**_CFG, "mock": True})[0]
    assert not parsex.available({"mock": False, "text": {"base_url": "https://api.deepseek.com", "api_key": "k"}})[0]
    assert not parsex.available({"mock": False, "text": {**_CFG["text"], "api_key": "TODO(plant)"}})[0]

    monkeypatch.setattr(company, "profile", lambda *a, **k: {"data_flows": {"parsex": False}})
    ok, why = parsex.available(_CFG)
    assert not ok and why == "本厂资料里关掉了文档解析服务"
    monkeypatch.setattr(company, "profile", lambda *a, **k: {"data_flows": {"parsex": "否"}})
    assert not parsex.available(_CFG)[0]
    monkeypatch.setattr(company, "profile", lambda *a, **k: {"name": "某厂"})
    assert parsex.available(_CFG)[0], "本厂资料没写 = 准"

    real = parsex.settings()
    monkeypatch.setattr(parsex, "settings", lambda: {**real, "enabled": False})
    assert parsex.available(_CFG) == (False, "本机关掉了文档解析服务")

    monkeypatch.setattr(parsex, "_BLOCKED", "测试不联网")
    assert parsex.available(_CFG) == (False, "测试不联网")
    assert parsex.transcribe("a.pdf", b"%PDF", cfg=_CFG).note == "测试不联网"


def test_parsex_settings_fall_back_to_the_defaults_and_clamp(monkeypatch) -> None:
    import bll.config as config

    monkeypatch.setattr(config, "load_formats_config",
                        lambda: {"parsex": {"enabled": "关", "max_wait_s": 99999, "poll_s": 0, "max_mb": "坏"}})
    got = parsex.settings()
    assert got["enabled"] is False and got["max_wait_s"] == 3600.0 and got["poll_s"] == 0.5
    assert got["max_mb"] == parsex.DEFAULTS["max_mb"]
    monkeypatch.setattr(config, "load_formats_config", lambda: {})
    assert parsex.settings() == {**parsex.DEFAULTS, "max_wait_s": 600.0, "poll_s": 2.0, "max_mb": 200.0}


def test_layouts_become_lines_like_a_qwen_transcript() -> None:
    table = ('<table><tr><td rowspan="2">产品</td><td colspan="2">尺寸</td></tr>'
             '<tr><td>1200</td><td>800</td></tr></table>')
    layouts = [
        _para(0, "## 加工承揽合同"),
        _para(0, "![印章](http://x/y.png)", "stamp"),
        {"type": "table", "pageNum": [0], "markdownContent": "| 产品 | 产品 |", "llmResult": table},
        _para(0, '{"rotate_rect": [1, 2, 3]}'),
        _para(0, "面积 $1.2\\times 0.8$ 平方米"),
        _para(0, "> 备注：精磨四边"),
    ]
    text, pages = parsex.layouts_text(layouts)
    assert pages == 1
    assert text.splitlines() == ["加工承揽合同", "产品|尺寸", "|1200|800", "面积 1.2× 0.8 平方米", "备注：精磨四边"]
    assert parsex.layouts_text([]) == ("", 0)


def test_html_tables_put_merged_text_in_the_first_cell_only() -> None:
    html = ('<table><tr><th>编号</th><th>宽</th><th>高</th><th>备注</th></tr>'
            '<tr><td>B-1</td><td>1200</td><td>800</td><td rowspan="2">同一批</td></tr>'
            '<tr><td>B-2</td><td>900</td><td>600</td></tr>'
            '<tr><td colspan="4">合计 2 片</td></tr>'
            '<tr><td></td><td></td><td></td><td></td></tr></table>')
    assert parsex.html_table_rows(html) == ["编号|宽|高|备注", "B-1|1200|800|同一批", "B-2|900|600", "合计 2 片"]
    assert parsex.html_table_rows("<table><tr><td>a<br/>b</td></tr></table>") == ["a b"]
    assert parsex.html_table_rows("not a table") == []


# ---------------------------------------------------------------- 洞 5：收件箱里读过的再读一遍

def test_inbox_rereads_pdf_and_word_read_before_the_gap_fixes(monkeypatch) -> None:
    from bll.inbox import ai_read

    # 2026-11-08 起（`_REV_QUALITY`，读文件时另抄质量要求原句）每一份读成了的老记录都要再读一遍——那是另一条原因，
    # 这里只看「读法补漏」那一条管哪几份，把那一条关掉
    monkeypatch.setattr(ai_read, "_REV_QUALITY", 0)
    # 2026-12-02 起（`_REV_CUSTOMER`，解析过的文件的抬头落款交给模型）解析过的老记录也要再读——同样是另一条原因，关掉
    monkeypatch.setattr(ai_read, "_REV_CUSTOMER", 0)
    # 2026-12-03 起（`_REV_INVOICE`，开票资料由程序认）一条客户那几项都没有的老记录也要再读——另一条原因，关掉
    monkeypatch.setattr(ai_read, "_REV_INVOICE", 0)
    old_ok = {"ok": True, "rev": 5}
    assert ai_read.stale(old_ok, {"src_path": "D:/x/回传合同.PDF"}, None) == ai_read.STALE_REV
    assert ai_read.stale(old_ok, {"name": "底单.docx"}, None) == ai_read.STALE_REV
    assert ai_read.stale(old_ok, {"src_path": "料单.xlsx"}, None) == ""
    assert ai_read.stale(old_ok, {"src_path": "回传合同.pdf"}, None, parsed=True) == "", "解析进表的不靠读后记录"
    assert ai_read.stale({"ok": True, "rev": 6}, {"src_path": "回传合同.pdf"}, None) == ""

    old_failed = {"ok": False, "final": True, "rev": 5, "note": "这份 Word 里没读出文字（可能整页是图片）。"}
    assert ai_read.stale(old_failed, {"src_path": "底单.doc"}, None) == ai_read.STALE_REV
    assert ai_read.stale(old_failed, {"src_path": "草图.jpg"}, None) == ai_read.STALE_REV
    assert ai_read.stale(old_failed, {"src_path": "料单.xlsx"}, None) == ""
    assert ai_read.stale({**old_failed, "rev": 6}, {"src_path": "底单.doc"}, None) == ""
    # 当初按图纸没读的：图纸开关关着照旧不读，开着就再读（字画成线条的那种原先也被判成过图纸）
    skipped = {"ok": False, "final": True, "rev": 5, "note": ai_read.NOT_READ_DRAWING_PDF}
    assert ai_read.stale(skipped, {"src_path": "图.pdf"}, {"ai": {"read_drawings": False}}) == ""
    assert ai_read.stale(skipped, {"src_path": "图.pdf"}, {}) == ai_read.STALE_REV


def test_inbox_logic_version_moved_with_the_reader() -> None:
    from bll.inbox import ai_read, service

    # 2026-11-08 又各加了一（读文件时另抄质量要求原句、客户加工要求对内控标准）；2026-11-16 再各加一（图纸上的形状、弯玻璃的宽、
    # 「R1143」不当编号——只有图纸再读）；2026-11-18 再各加一（压缩包能读了，记成「是压缩包」的失败记录重读）；
    # 2026-11-24 再各加一（异形片的宽1、宽2…、高1、高2…，只有图纸再读）；
    # 2026-11-29 再各加一（大公司的单据照「单据格式」读，只有当初丢过尺寸 / 产品明细的 Excel 再读）；
    # 2026-12-02 再各加一（解析过的文件的抬头落款交给模型、丢过客户那几项的再读）；
    # 2026-12-03 再各加一（开票资料由程序照标签认，丢过客户那几项、一条客户那几项都没有的再读）。
    # 读法的版本抬了，判法的版本要跟着抬，不然资料没变的单轮不到再读
    assert ai_read._REV_READ_GAPS == 6 and ai_read._REV_QUALITY == 7  # noqa: SLF001
    assert ai_read.READER_REV == 13 and service.LOGIC_VERSION >= 22


# ---------------------------------------------------------------- 明言AI 读文件：只有图的文件要指路

def test_chat_read_file_points_the_model_to_transcription_for_scans_and_word_pictures(tmp_path, monkeypatch) -> None:
    from bll.ai import file_tools

    def ask(path: Path) -> dict:
        monkeypatch.setattr(file_tools, "_fetch",
                            lambda conn, ids, **kw: (file_tools.Got([str(path)], [path.name], []), ""))
        return json.loads(file_tools.read_file(None, {"file_id": 7}, None))

    word = ask(_docx(tmp_path / "底单.docx", [_png(300, 200)]))
    assert word.get("读出来了吗") != "没有" and "convert_file" in word.get("怎么办", "")
    scan = ask(_scan_pdf(tmp_path / "扫描.pdf", 1))
    assert "convert_file" in scan.get("怎么办", ""), "整份直发的扫描件原先既没有正文也没有这一句"
