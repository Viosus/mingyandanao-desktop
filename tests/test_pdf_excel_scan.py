"""扫描页照原样转 Excel：程序找线、找字的位置，视觉模型只认字（`bll/formats/pdf_excel_scan.py`，2026-10-13 用户：
「现在的照原样排版搞错了，只是把pdf的表格变成了图片粘贴到了excel上而已，其实是需要视觉模型参与，然后扒出上面的
所有文字和排版格式的。」）。

模型全打桩（零联网）：
- 端到端拿 PIL 现画的「扫描件」（标题、带灰底表头的 3 列表、蓝笔签名）嵌进 PDF 转一遍，假的认字按每一块的位置
  交回画上去的字——验的是程序那一半：线找得到、字落在对的格子里、粗体与底色、签名贴成图、躺着的页转得正；
- 模型那几步各自打桩测：问方向（四选一）、逐行认字缺了编号拆小再问、停下、模型用不了时的那句话；
- 程序那几步的纯函数：扶正、只留连着格子的线、没有线隔开的格子并成一格、一格里切出几行、字号、粗体。
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest

from bll.formats import pdf_excel as pe
from bll.formats import pdf_excel_scan as S

IMG_W, IMG_H = 1700, 1200          # 「扫描件」那张图（横版）


# ---------------------------------------------------------------- 画一页「扫描件」

def _font(size: int):
    from PIL import ImageFont

    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:                                    # 老版 Pillow 的点阵字不能调大小
        pytest.skip("这台机器上没有能画字的字体")


def _page(*, header_fill: int | None = 215, signature: bool = True):
    """标题一行（纯黑、加粗）、3 列 × 3 行的表（表头垫灰底、字深灰）、正文中灰、表下面一笔蓝色签名。
    回 (PIL 图, [(字, 画在哪儿 (x0, y0, x1, y1))])。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (IMG_W, IMG_H), "white")
    d = ImageDraw.Draw(img)
    items: list = []

    def put(xy, s, ink, size=30, bold=False):
        f = _font(size)
        sw = 2 if bold else 0
        d.text(xy, s, fill=(ink, ink, ink), font=f, stroke_width=sw, stroke_fill=(ink, ink, ink))
        items.append((s, d.textbbox(xy, s, font=f, stroke_width=sw)))

    put((620, 120), "ORDER SHEET", 0, size=40, bold=True)
    cols = [200, 600, 1000, 1500]
    rows = [260, 340, 420, 500]
    if header_fill is not None:
        d.rectangle((cols[0], rows[0], cols[3], rows[1]), fill=(header_fill,) * 3)
    for y in rows:
        d.line((cols[0], y, cols[3], y), fill="black", width=3)
    for x in cols:
        d.line((x, rows[0], x, rows[3]), fill="black", width=3)
    for x0, s in zip(cols, ("CODE", "QTY", "AMOUNT")):
        put((x0 + 20, rows[0] + 22), s, 60)
    for r, cells in ((1, ("A-1", "2", "610.00")), (2, ("B-7", "4", "1220.00"))):
        for x0, s in zip(cols, cells):
            put((x0 + 20, rows[r] + 22), s, 110)
    if signature:
        d.line([(1200, 700), (1260, 560), (1300, 760), (1350, 590), (1400, 720)], fill=(30, 30, 160), width=6)
    return img, items


def _pdf(path: Path, img, *, rotate: int = 0) -> Path:
    """把这张图铺满一页 A4（横图横放、竖图竖放）。`rotate`：页上再写一个 /Rotate。"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    size = landscape(A4) if img.width > img.height else A4
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    raw = path.with_suffix(".raw.pdf") if rotate else path
    c = canvas.Canvas(str(raw), pagesize=size)
    c.drawImage(ImageReader(buf), 0, 0, width=size[0], height=size[1])
    c.showPage()
    c.save()
    if rotate:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(raw))
        doc[0].set_rotation(rotate)
        doc.save(str(path))
        doc.close()
    return path


def _fake_reader(items, *, overrides=None, seen=None):
    """假的逐行认字：每一块按它在（转正、扶正之后的）图上的位置，交回画在那儿的字；对不上就交空串。
    `overrides`：{画上去的字: 要交回的字}（比如交「#」）；`seen`：收下每一次交来的框。"""
    overrides = overrides or {}

    def read_lines(rgb, boxes, batch, should_stop=None, **_kw):
        sx, sy = rgb.shape[1] / IMG_W, rgb.shape[0] / IMG_H
        out = {}
        for k, (x0, y0, x1, y1) in enumerate(boxes):
            if seen is not None:
                seen.append((x0, y0, x1, y1))
            cx, cy = (x0 + x1) / 2 / sx, (y0 + y1) / 2 / sy
            text = ""
            for s, (a, b, c, e) in items:
                if a - 6 <= cx <= c + 6 and b - 6 <= cy <= e + 6:
                    text = overrides.get(s, s)
                    break
            out[k] = text
        return out, ""

    return read_lines


@pytest.fixture()
def vision_on(monkeypatch):
    """视觉模型「能用」：不问配置、模型名写死；方向缺省是正的（各用例要别的方向自己再换）。"""
    monkeypatch.setattr(S, "vision_unready", lambda: "")
    monkeypatch.setattr(S, "vision_model_name", lambda: "qwen-vl-test")
    monkeypatch.setattr(S, "ask_turn", lambda rgb, should_stop=None: (0, ""))


def _convert(src: Path, **kw):
    path, said = pe.export_pdf_same_xlsx(src, **kw)
    assert path, said
    from openpyxl import load_workbook

    return load_workbook(path), said


def _grid(ws) -> tuple[list, list]:
    """表上画了边框的横线、竖线落在第几行 / 第几列的边上（一条线可能记在上一格的下边或下一格的上边）。"""
    hs, vs = set(), set()
    for row in ws.iter_rows():
        for cell in row:
            b = cell.border
            if b.top is not None and b.top.style:
                hs.add(cell.row)
            if b.bottom is not None and b.bottom.style:
                hs.add(cell.row + 1)
            if b.left is not None and b.left.style:
                vs.add(cell.column)
            if b.right is not None and b.right.style:
                vs.add(cell.column + 1)
    return sorted(hs), sorted(vs)


def _find(ws, text):
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None and str(cell.value) == text:
                return cell
    raise AssertionError(f"表里没有「{text}」")


# ---------------------------------------------------------------- 端到端

def test_a_scanned_table_comes_out_as_text_in_its_own_cells(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page()
    seen: list = []
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, seen=seen))
    src = _pdf(tmp_path / "扫描.pdf", img)
    wb, said = _convert(src)
    # 2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」：「说明」页整张删了，结果只说转成了什么
    assert wb.sheetnames == ["第1页"]
    ws = wb["第1页"]
    assert said.startswith("已照原样转成 Excel：1 页"), said
    for gone in ("视觉模型", "需人工核对", "没认出", "贴成了图片", "字改不了"):
        assert gone not in said, said
    code, qty, amount = _find(ws, "CODE"), _find(ws, "QTY"), _find(ws, "AMOUNT")
    assert code.row == qty.row == amount.row
    assert code.column < qty.column < amount.column
    a1, b7 = _find(ws, "A-1"), _find(ws, "B-7")
    assert a1.column == b7.column == code.column and code.row < a1.row < b7.row
    assert _find(ws, "2").column == qty.column and _find(ws, "4").column == qty.column
    money = _find(ws, "610")                    # 纯数字存成数字、照原样两位小数
    assert money.column == amount.column and money.number_format == "0.00"
    assert _find(ws, "1220").number_format == "0.00"
    for cell in (code, a1, money):
        assert cell.font.name == "宋体"
    hs, vs = _grid(ws)                                          # 4 横 4 竖的格子线都找到了，字都在各自的格子里
    assert len(hs) == 4 and len(vs) == 4, (hs, vs)
    assert hs[0] <= code.row < hs[1] <= a1.row < hs[2] <= b7.row < hs[3]
    assert vs[0] <= code.column < vs[1] <= qty.column < vs[2] <= amount.column < vs[3]
    assert _find(ws, "ORDER SHEET").font.b                      # 纯黑加粗的标题
    assert not code.font.b and not a1.font.b                    # 灰底上的深灰表头不是粗体，正文也不是
    rgb = code.fill.fgColor.rgb                                 # 表头那排的灰底
    assert code.fill.fill_type == "solid" and rgb[2:4] == rgb[4:6] == rgb[6:8] and int(rgb[2:4], 16) < 235
    assert a1.fill.fill_type in (None, "none")
    assert len(ws._images) == 1                                 # 签名贴成图   # noqa: SLF001
    heights = sorted(b[3] - b[1] for b in seen)
    assert heights and heights[-1] < 3 * heights[len(heights) // 2]   # 签名那么高的块不送去认
    pages, _total, _why, _stopped = pe.read_pdf(src, pe.load_params())   # 每页怎么认的照记在页上
    st = pages[0].vision_stats
    assert pages[0].vision == "qwen-vl-test"
    assert st["turn"] == 0 and st["lines"] == 10 and st["leftover"] == 1


def test_a_page_lying_on_its_side_is_turned_upright_before_it_is_read(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page()
    asked: list = []

    def ask_turn(rgb, should_stop=None):
        asked.append(rgb.shape)
        return 270, ""                                          # 顺时针躺着的，逆时针转回来 = 顺时针 270

    monkeypatch.setattr(S, "ask_turn", ask_turn)
    monkeypatch.setattr(S, "read_lines", _fake_reader(items))
    src = _pdf(tmp_path / "躺着.pdf", img.rotate(-90, expand=True))
    wb, said = _convert(src)
    assert asked and asked[0][0] > asked[0][1]                  # 问方向时交的是躺着（竖长）的那张
    ws = wb["第1页"]
    code, a1 = _find(ws, "CODE"), _find(ws, "A-1")
    assert a1.column == code.column and a1.row > code.row
    pages, _total, _why, _stopped = pe.read_pdf(src, pe.load_params())
    assert pages[0].vision_stats["turn"] == 270


def test_the_rotate_written_on_the_page_is_honoured_when_rendering(tmp_path) -> None:
    """pdfium 渲染不自己应用 /Rotate：页上写着转 90（人在方向确认窗里选过的）就照着转好再交下去。"""
    img, _items = _page()
    upright = img.rotate(90, expand=True)                       # 竖着画进纸里
    src = _pdf(tmp_path / "写着转.pdf", upright, rotate=90)
    rgb, scale = S._render(src, 0, 2400)                         # noqa: SLF001
    assert rgb.shape[1] > rgb.shape[0] and scale > 1.5


def test_the_scan_is_rendered_at_its_own_resolution(tmp_path) -> None:
    """读页那一遍量出扫描件那张图每 pt 几像素，交给视觉模型时照它渲：不放大（白费内存与模型的图），也不糊。"""
    img, _items = _page()
    src = _pdf(tmp_path / "扫描.pdf", img)
    pages, _total, _why, _stopped = pe.read_pdf(src, pe.load_params())
    assert pages[0].picture_why == "scan"
    assert pages[0].scan_ppt == pytest.approx(IMG_W / 842.0, rel=0.01)
    rgb, scale = S._render(src, 0, 2400, pages[0].scan_ppt)     # noqa: SLF001
    assert abs(rgb.shape[1] - IMG_W) <= 2 and scale == pytest.approx(pages[0].scan_ppt)
    rgb, _scale = S._render(src, 0, 900, pages[0].scan_ppt)     # noqa: SLF001
    assert max(rgb.shape[:2]) <= 901                            # 最长边不超过上限


def test_a_mark_the_model_calls_a_graphic_is_pasted_as_a_picture(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page(signature=False)
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, overrides={"B-7": "#"}))
    wb, said = _convert(_pdf(tmp_path / "盖章.pdf", img))
    ws = wb["第1页"]
    assert not any(str(c.value) == "B-7" for row in ws.iter_rows() for c in row if c.value is not None)
    assert len(ws._images) == 1                                 # noqa: SLF001
    assert "贴成了图片" not in said


def test_when_the_model_cannot_read_the_page_it_stays_a_picture(tmp_path, vision_on, monkeypatch, capsys) -> None:
    img, _items = _page()
    monkeypatch.setattr(S, "read_lines", lambda rgb, boxes, batch, should_stop=None: ({}, "连不上模型服务。"))
    wb, said = _convert(_pdf(tmp_path / "扫描.pdf", img))
    # 2026-10-15：没认成的原因不上屏、不进产物，只进运行记录
    assert "连不上模型服务" not in said and "贴成了图片" not in said, said
    assert "连不上模型服务" in capsys.readouterr().err
    ws = wb["第1页"]
    assert len(ws._images) == 1 and not any(c.value for row in ws.iter_rows() for c in row)   # noqa: SLF001
    assert wb.sheetnames == ["第1页"]


def test_when_the_turn_cannot_be_told_twice_the_page_stays_a_picture(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page()
    calls = []

    def ask_turn(rgb, should_stop=None):
        calls.append(1)
        return None, "模型没说哪一张是正的。"

    monkeypatch.setattr(S, "ask_turn", ask_turn)
    monkeypatch.setattr(S, "read_lines", _fake_reader(items))
    wb, said = _convert(_pdf(tmp_path / "扫描.pdf", img))
    assert len(calls) == 2
    assert "没有认出字" not in said and len(wb["第1页"]._images) == 1, said   # noqa: SLF001


def test_in_demo_mode_the_scanned_page_stays_a_picture(tmp_path) -> None:
    """测试全程是演示模式（conftest 把模型钉成 mock）：不调模型，照旧整页贴图（原因只进运行记录，2026-10-15）。"""
    img, _items = _page()
    wb, said = _convert(_pdf(tmp_path / "扫描.pdf", img))
    assert "演示模式" not in said and "字改不了" not in said, said
    assert len(wb["第1页"]._images) == 1                        # noqa: SLF001


def test_turning_the_vision_model_off_keeps_the_old_whole_page_picture(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("bll.config.load_formats_config", lambda: {"pdf_excel": {"scan_vision": False}})
    monkeypatch.setattr(S, "vision_unready", lambda: pytest.fail("关着就不该去问模型能不能用"))
    img, _items = _page()
    wb, said = _convert(_pdf(tmp_path / "扫描.pdf", img))
    assert said.startswith("已照原样转成 Excel：1 页") and "扫描件" not in said, said
    assert wb.sheetnames == ["第1页"] and len(wb["第1页"]._images) == 1   # noqa: SLF001


def test_stopping_while_the_model_reads_leaves_no_file(tmp_path, vision_on, monkeypatch) -> None:
    img, _items = _page()
    state = {"stop": False}

    def ask_turn(rgb, should_stop=None):
        state["stop"] = True
        return None, "已停下"

    monkeypatch.setattr(S, "ask_turn", ask_turn)
    path, said = pe.export_pdf_same_xlsx(_pdf(tmp_path / "扫描.pdf", img), should_stop=lambda: state["stop"])
    assert path == "" and said == "已停下，这一次没有出文件。"


# ---------------------------------------------------------------- 模型那几步

def test_the_turn_is_asked_as_a_choice_among_four_pictures(monkeypatch) -> None:
    got: list = []

    def ask(prompt, images, max_edge, should_stop, model=""):
        got.append(images)
        return answers.pop(0), ""

    answers = [{"upright": 2}, {"upright": "4"}, {"upright": 9}, {"upright": "正的"}]
    monkeypatch.setattr(S, "_ask", ask)
    rgb = np.full((300, 500, 3), 255, np.uint8)
    assert S.ask_turn(rgb) == (90, "")
    assert S.ask_turn(rgb) == (270, "")
    assert S.ask_turn(rgb) == (None, "模型没说哪一张是正的。")
    assert S.ask_turn(rgb) == (None, "模型没说哪一张是正的。")
    assert len(got[0]) == 4 and all(b[:2] == b"\xff\xd8" for b in got[0])   # 四张 JPEG 小图


def test_a_passing_hiccup_is_asked_again_once_and_a_bad_picture_is_not(monkeypatch) -> None:
    from bll.ai import llm_client

    calls: list = []
    script: list = []

    def chat(messages, **kw):
        calls.append(1)
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return llm_client.ChatResult(content=step, finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", chat)
    monkeypatch.setattr(S, "RETRY_WAIT_S", 0.01)
    from PIL import Image

    png = S._encode(Image.new("RGB", (40, 20), "white"))                                         # noqa: SLF001
    script[:] = [llm_client.LlmError("模型服务限流了", retryable=True), '{"upright": 1}']
    assert S._ask("p", [png], 640, None) == ({"upright": 1}, "")                                  # noqa: SLF001
    assert len(calls) == 2
    calls.clear()
    script[:] = [llm_client.LlmError("图片数据无法解析", retryable=False)]
    assert S._ask("p", [png], 640, None) == (None, "图片数据无法解析")                             # noqa: SLF001
    assert len(calls) == 1
    calls.clear()
    script[:] = [llm_client.LlmError("连不上模型服务", retryable=True)]
    assert S._ask("p", [png], 640, lambda: True) == (None, "已停下")                               # noqa: SLF001
    assert len(calls) == 1                                       # 等着再问的时候按了停止：不再问
    script[:] = ['["甲", "乙"]']                                  # 交成一串：照收，条数由 _texts_of 核
    assert S._ask("p", [png], 640, None) == ({"t": ["甲", "乙"]}, "")                             # noqa: SLF001
    script[:] = ["好的"]
    assert S._ask("p", [png], 640, None) == (None, "模型这次没有按格式回答。")                     # noqa: SLF001


def test_lines_the_model_skipped_are_asked_again_in_smaller_sheets(monkeypatch) -> None:
    prompts: list = []
    replies = [{"t": {"1": "a", "3": "c"}}, {"t": {"1": "b", "2": "d"}}, {"t": {"1": "e"}}]

    def ask(prompt, images, max_edge, should_stop, model=""):
        prompts.append(prompt.split("排着 ")[1].split(" 行")[0])
        return replies.pop(0), ""

    monkeypatch.setattr(S, "_ask", ask)
    rgb = np.full((400, 600, 3), 255, np.uint8)
    boxes = [(10, 10 + 60 * k, 200, 40 + 60 * k) for k in range(5)]
    texts, why = S.read_lines(rgb, boxes, 30)
    assert texts == {0: "a", 1: "b", 2: "c", 3: "d", 4: "e"} and why == ""
    assert prompts == ["5", "2", "1"]


def test_lines_the_model_never_reads_are_left_out_not_made_up(monkeypatch) -> None:
    monkeypatch.setattr(S, "_ask", lambda prompt, images, max_edge, should_stop, model="": (None, "模型这次没有按格式回答。"))
    rgb = np.full((200, 300, 3), 255, np.uint8)
    texts, why = S.read_lines(rgb, [(10, 10, 100, 30), (10, 50, 100, 70)], 30)
    assert texts == {} and why == "模型这次没有按格式回答。"


def test_reading_lines_stops_when_asked() -> None:
    rgb = np.full((200, 300, 3), 255, np.uint8)
    texts, why = S.read_lines(rgb, [(10, 10, 100, 30)], 30, should_stop=lambda: True)
    assert texts == {} and why == "已停下"


@pytest.mark.parametrize("obj, want", [
    ({"t": {"1": "甲", "2": "乙"}}, {0: "甲", 1: "乙"}),
    ({"t": ["甲", "乙"]}, {0: "甲", 1: "乙"}),
    ({"t": ["甲", "乙", "丙"]}, {}),                            # 条数对不上：不知道漏的是哪一行，一行都不认
    ({"1": "甲", "x": "乱", "9": "超"}, {0: "甲"}),
    ({"t": {"1": 3}}, {}),
])
def test_the_texts_are_taken_by_number_and_nothing_else(obj, want) -> None:
    assert S._texts_of(obj, 2) == want                        # noqa: SLF001


@pytest.mark.parametrize("cfg, want", [
    ({"mock": True, "vision": {"base_url": "x", "model": "m", "api_key": "k"}}, "现在是演示模式，不调视觉模型。"),
    ({"vision": {"base_url": "", "model": "m", "api_key": "k"}}, "视觉模型没有配置。"),
    ({"vision": {"base_url": "https://x", "model": "m", "api_key": "TODO(plant)"}}, "视觉模型没有配密钥。"),
    ({"vision": {"base_url": "https://x", "model": "m", "api_key": "sk-1"}}, ""),
])
def test_whether_the_vision_model_can_be_used_is_said_plainly(monkeypatch, cfg, want) -> None:
    monkeypatch.setattr("bll.ai.llm_client.load_llm_config", lambda: cfg)
    assert S.vision_unready() == want


# ---------------------------------------------------------------- 程序那几步

def test_a_skewed_page_is_straightened_by_its_long_lines() -> None:
    import cv2

    rgb = np.full((800, 1600, 3), 255, np.uint8)
    for y in (200, 400, 600):
        dy = int(round(1400 * np.tan(np.radians(1.5))))
        cv2.line(rgb, (100, y), (1500, y + dy), (0, 0, 0), 3)
    angle = S._skew(S._line_masks(S._binary(rgb))[0])          # noqa: SLF001
    assert abs(angle - 1.5) < 0.2
    fixed = S._deskewed(rgb, angle)                             # noqa: SLF001
    assert abs(S._skew(S._line_masks(S._binary(fixed))[0])) < 0.2   # noqa: SLF001


def test_only_lines_joined_to_the_grid_are_kept() -> None:
    w, h = 1000, 800
    table = [(True, 100.0, 100.0, 900.0, 3.0), (True, 200.0, 100.0, 900.0, 3.0),
             (False, 100.0, 100.0, 200.0, 3.0), (False, 900.0, 100.0, 200.0, 3.0)]
    short_v = (False, 500.0, 100.0, 140.0, 3.0)                # 碰着表头那条横线的短竖线：留
    stroke = (True, 600.0, 300.0, 420.0, 3.0)                  # logo 里一笔长横：不碰别的线、不够长，丢
    tee = [(True, 600.0, 700.0, 760.0, 3.0), (False, 730.0, 600.0, 650.0, 3.0)]   # 大字「T」的一横一竖：互相碰着也丢
    small = [(True, 400.0, 100.0, 180.0, 3.0), (True, 460.0, 100.0, 180.0, 3.0),     # 一张小表：线都不长，
             (False, 100.0, 400.0, 540.0, 3.0), (False, 180.0, 400.0, 540.0, 3.0),   # 连成一片够大，留
             (True, 540.0, 100.0, 180.0, 3.0)]
    kept = S.grid_only(table + [short_v, stroke] + tee + small, w, h)
    assert short_v in kept and stroke not in kept and all(s in kept for s in table)
    assert not any(s in kept for s in tee)
    assert all(s in kept for s in small)


def test_cells_without_a_line_between_them_become_one_cell() -> None:
    """2 行 2 列：中间那条竖线只画到第一行，第二行左右两格之间没有线 = 合并单元格。"""
    w, h = 400, 300
    segs = [(True, 50.0, 50.0, 350.0, 3.0), (True, 150.0, 50.0, 350.0, 3.0), (True, 250.0, 50.0, 350.0, 3.0),
            (False, 50.0, 50.0, 250.0, 3.0), (False, 350.0, 50.0, 250.0, 3.0), (False, 200.0, 50.0, 150.0, 3.0)]
    label, boxes = S.regions(segs, w, h)
    assert label[100, 100] != label[100, 300]                 # 第一行：两格
    assert label[200, 100] == label[200, 300]                 # 第二行：一格
    assert label[200, 100] != label[100, 100]


def test_a_cell_with_two_lines_of_text_gives_two_units() -> None:
    mask = np.zeros((200, 300), np.uint8)
    mask[40:60, 30:200] = 255                                  # 第一行字
    mask[90:110, 30:150] = 255                                 # 第二行字
    label = np.ones((200, 300), np.int32)
    got = S.units(mask, label, [[0, 0, 300, 200]])
    assert sorted(got) == [(30, 40, 200, 60), (30, 90, 150, 110)]


def test_a_paragraph_beside_a_drawing_is_not_glued_to_it() -> None:
    """图纸页：左边一个大图形把行带撑到三百像素高，右边二百像素外三行说明——按字高封顶，说明照样切成三行。"""
    import cv2

    mask = np.zeros((360, 900), np.uint8)
    cv2.rectangle(mask, (40, 20), (300, 330), 255, 2)           # 图形（外框）
    cv2.line(mask, (40, 20), (300, 330), 255, 2)                # 对角线
    for k in range(3):
        y = 120 + 30 * k
        for x in range(500, 860, 12):                          # 一行字：一个个 8×18 的「字」
            mask[y:y + 18, x:x + 8] = 255
    label = np.ones(mask.shape, np.int32)
    glued = S.units(mask, label, [[0, 0, 900, 360]])
    assert len(glued) == 1                                      # 不封顶：跟图形并成一大块
    got = S.units(mask, label, [[0, 0, 900, 360]], gap_cap=S.GAP_CHARS * S.char_height(mask))
    lines = [b for b in got if b[0] >= 480]
    assert len(lines) == 3 and all(b[3] - b[1] == 18 for b in lines)
    assert S.char_height(mask) == pytest.approx(18.0)


def test_lines_of_a_paragraph_that_touch_are_cut_apart() -> None:
    """一段话三行字上下挨着（下伸笔画碰着下一行），按墨迹空行切不开；按行缝切成三行。"""
    mask = np.zeros((200, 600), np.uint8)
    for k in range(3):
        y = 40 + 22 * k
        mask[y:y + 18, 50:550:4] = 255                         # 一行字（一道道竖笔画）
        if k < 2:
            mask[y + 18:y + 22, 300:302] = 255                 # 碰着下一行的那一笔
    found = S.units(mask, np.ones(mask.shape, np.int32), [[0, 0, 600, 200]])
    assert len(found) == 1                                     # 墨迹空行切不开：一整块
    got = S.split_paragraphs(mask, found, 18.0)
    assert len(got) == 3 and all(b[3] - b[1] <= 22 for b in got)


def test_a_signature_is_not_cut_into_lines() -> None:
    import cv2

    mask = np.zeros((300, 400), np.uint8)
    cv2.polylines(mask, [np.array([(50, 200), (120, 40), (180, 260), (260, 60), (330, 220)], np.int32)],
                  False, 255, 5)
    box = (45, 35, 336, 266)
    assert S.split_paragraphs(mask, [box], 18.0) == [box]


def test_vertical_text_and_tall_narrow_marks_stay_pictures() -> None:
    found = [(10, 10, 30, 28), (100, 10, 118, 60), (200, 10, 300, 28)]   # 一个字、竖着的「L1」、一行字
    assert S.graphic_blocks(found, 18.0) == {1}


def test_specks_hardly_darker_than_the_paper_are_neither_read_nor_pasted(tmp_path, vision_on, monkeypatch) -> None:
    """灰底格子里扫出来的浅花纹：不送模型、不贴成补丁（2026-10-13 那份扫描件上实见一块块颜色不一样的补丁）。"""
    from PIL import ImageDraw

    img, items = _page(signature=False)
    d = ImageDraw.Draw(img)
    rnd = np.random.default_rng(3)
    for _ in range(60):                                        # 表头灰底（215）里撒一片浅点（195）
        x, y = int(rnd.integers(1250, 1480)), int(rnd.integers(270, 330))
        d.rectangle((x, y, x + 3, y + 3), fill=(195, 195, 195))
    seen: list = []
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, seen=seen))
    wb, said = _convert(_pdf(tmp_path / "花纹.pdf", img))
    assert len(wb["第1页"]._images) == 0, said                  # noqa: SLF001
    assert len(seen) == 10                                     # 只有那十行字送去认


@pytest.mark.parametrize("text, w, h, want", [
    ("GL01a:8HS+20A+8HS+1.52PVB+8HS", 205.0, 10.0, True),     # 一长串西文：宽配得上
    ("安徽三麒建设有限公司", 120.0, 10.0, True),
    ("1", 4.0, 12.0, True),                                   # 窄字
    ("0", 60.0, 12.0, False),                                 # 图纸上一段圆弧认成「0」
    ("CODE", 8.0, 12.0, False),                               # 只有这么窄，装不下四个字母
    ("-", 30.0, 2.0, True),                                   # 只有标点不判
])
def test_text_that_cannot_be_what_the_ink_shows_is_kept_as_a_picture(text, w, h, want) -> None:
    assert S.fits_box(text, w, h) is want


def test_a_reading_that_does_not_fit_its_block_is_pasted_instead(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page(signature=False)
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, overrides={"AMOUNT": "0"}))
    wb, said = _convert(_pdf(tmp_path / "对不上.pdf", img))
    ws = wb["第1页"]
    assert not any(str(c.value) == "0" for row in ws.iter_rows() for c in row if c.value is not None)
    assert len(ws._images) == 1                                 # noqa: SLF001
    assert "没认出" not in said


def test_the_font_size_also_fits_the_width_the_line_took_on_the_page() -> None:
    long = "GL01a:8HS+20A+8HS+1.52PVB+8HS"
    by_height = S.font_size("编号", 200.0, 10.0)
    assert by_height == pytest.approx(11.5)                    # 两个字 200pt 宽，按高
    assert S.font_size(long, 90.0, 10.0) < 7                   # 长串西文装进原来那么宽
    assert S.font_size("x", 1.0, 1.0) == 5.0 and S.font_size("字", 999.0, 999.0) == 48.0


def test_bold_is_told_by_the_ink_against_its_own_paper() -> None:
    """标题纯黑；表头深灰但垫着灰底（只看灰度会判成粗体，2026-10-13 真扫描件上实见）；正文中灰。"""
    gray = np.full((300, 900), 255, np.uint8)
    gray[100:160, 300:900] = 190                               # 表头那排灰底
    text = np.zeros_like(gray)
    boxes = {"title": (20, 20, 200, 50), "head": (320, 115, 500, 145), "b1": (20, 200, 200, 230),
             "b2": (320, 200, 500, 230), "b3": (620, 200, 800, 230)}
    ink = {"title": 10, "head": 70, "b1": 110, "b2": 105, "b3": 115}
    for key, (x0, y0, x1, y1) in boxes.items():
        gray[y0 + 5:y1 - 5, x0 + 5:x1 - 5:3] = ink[key]        # 一道道竖笔画
        text[y0 + 5:y1 - 5, x0 + 5:x1 - 5:3] = 255
    inked = text.copy()
    darks = {k: S.core_dark(gray, text, inked, b) for k, b in boxes.items()}
    assert darks["head"] == pytest.approx(70 / 190, abs=0.01)  # 按它自己那块灰底比
    marks = dict(zip(darks, S.bold_marks(list(darks.values()))))
    assert marks == {"title": True, "head": False, "b1": False, "b2": False, "b3": False}
    assert S.bold_marks([0.0, 0.0, 0.01]) == [False, False, False]   # 黑白二值的扫描：分不出粗细，一行都不判粗
    assert S.bold_marks([]) == [] and S.bold_marks([-1.0]) == [False]


def test_a_centred_number_measured_by_its_ink_stays_centred() -> None:
    """扫描页的一行按墨迹量：「1」左边空得多，居中的「12」量出来偏右——不能因此摆成右对齐（真扫描件实见）。
    PDF 文字层的字照旧按 2.5pt 判（那边量的是字框，左右对称）。"""
    def grab(ink: bool):
        chars = S.line_chars("12", (63.4, 100.0, 67.7, 107.0), 7.5, False, "")
        g = pe.PageGrab(width=200.0, height=200.0)
        g.rules = [pe._Rule(horiz=True, pos=98.0, a=53.6, b=74.7, width=0.75, color=""),
                   pe._Rule(horiz=True, pos=109.0, a=53.6, b=74.7, width=0.75, color=""),
                   pe._Rule(horiz=False, pos=53.6, a=98.0, b=109.0, width=0.75, color=""),
                   pe._Rule(horiz=False, pos=74.7, a=98.0, b=109.0, width=0.75, color="")]
        if ink:
            g.lines = [chars]
        else:
            g.chars = chars
        return g

    def align(g):
        plan = pe.layout(g, pe.load_params())
        return [c.h for c in plan.cells if "".join(ch.ch for ch in c.seg.chars) == "12"]

    assert align(grab(True)) == ["center"]
    assert align(grab(False)) == ["right"]


def test_a_column_of_scanned_numbers_follows_its_majority() -> None:
    """一列序号四格：三格量出来居中，一格（「16」）墨迹偏右多一点——跟着这一列居中。PDF 文字层的照旧逐格判。"""
    def grab(ink: bool):
        g = pe.PageGrab(width=200.0, height=200.0)
        tops = [100.0, 111.0, 122.0, 133.0, 144.0]
        g.rules = [pe._Rule(horiz=True, pos=y, a=53.6, b=74.7, width=0.75, color="") for y in tops]
        g.rules += [pe._Rule(horiz=False, pos=x, a=100.0, b=144.0, width=0.75, color="") for x in (53.6, 74.7)]
        rows = [("13", 62.0, 66.3), ("14", 62.2, 66.6), ("15", 62.1, 66.4), ("16", 64.4, 68.0)]
        lines = [S.line_chars(t, (x0, y + 2.0, x1, y + 9.0), 7.5, False, "") for (t, x0, x1), y in zip(rows, tops)]
        if ink:
            g.lines = lines
        else:
            g.chars = [c for line in lines for c in line]
        return g

    def aligns(g):
        plan = pe.layout(g, pe.load_params())
        return {"".join(ch.ch for ch in c.seg.chars): c.h for c in plan.cells}

    assert aligns(grab(True)) == {"13": "center", "14": "center", "15": "center", "16": "center"}
    assert aligns(grab(False))["16"] == "right"


def test_the_scan_defaults_are_the_one_copy_in_pdf_excel() -> None:
    assert S.SCAN_DEFAULTS == {k: pe.DEFAULTS[k] for k in ("scan_vision", "scan_max_edge", "scan_workers",
                                                              "scan_batch")}
    got = S.scan_params({"scan_batch": 12})
    assert got["scan_batch"] == 12 and got["scan_workers"] == pe.DEFAULTS["scan_workers"]


def test_scan_settings_that_make_no_sense_fall_back_to_defaults(monkeypatch) -> None:
    monkeypatch.setattr("bll.config.load_formats_config",
                        lambda: {"pdf_excel": {"scan_vision": "yes", "scan_max_edge": 99999, "scan_workers": 0,
                                               "scan_batch": ".nan"}})
    got = pe.load_params()
    assert got["scan_vision"] is True                          # 不是 true / false 照缺省
    for key in ("scan_max_edge", "scan_workers", "scan_batch"):
        assert got[key] == pe.DEFAULTS[key], key
