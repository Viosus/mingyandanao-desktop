"""照原样排版：认不出来的字自己换法子再认，不报数（2026-10-15 用户：「这种情况不需要模型报告，既然它自己意识到
没识别出来，就再自己想办法识别。报告出来没有任何用。」）。`bll/formats/pdf_excel_scan.py` 文件头第 5、6、8 条。

模型全打桩（零联网）。端到端拿 PIL 现画的「扫描件」：
- 红章压在字上：章底下的字照常认出来，章单独透明贴回去，章的边不当表格线；
- 图纸上贴着图形的标签、竖着写的字：第一遍整块当图，第二道（`find_words`）找出来认，竖排的写成转了方向的格子；
- 第一遍漏了的、认出来对不上的：第二道再认，还不行换强一档（`strong_model`）放大了再认；
- 结果那句话与「说明」页不报「没认出几块」；剩下的图透明、超过上限就并，一块不丢。
有文字层的页上字码抽不出来的字（`read_blind`）：左右带几个已知的字一起裁，程序对上已知的字才收；外加
`samples/ReportServer.pdf` 那几页（真文件，没有就跳过）。
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest

from bll.formats import pdf_excel as pe
from bll.formats import pdf_excel_scan as S
from tests.test_pdf_excel_scan import (
    _convert,
    _fake_reader,
    _find,
    _font,
    _grid,
    _page,
    _pdf,
)

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "samples" / "ReportServer.pdf"


@pytest.fixture()
def vision_on(monkeypatch):
    """视觉模型「能用」、方向是正的（同 `test_pdf_excel_scan` 那个夹具）。"""
    monkeypatch.setattr(S, "vision_unready", lambda: "")
    monkeypatch.setattr(S, "vision_model_name", lambda: "qwen-vl-test")
    monkeypatch.setattr(S, "ask_turn", lambda rgb, should_stop=None, **_kw: (0, ""))


def _put(img, items, xy, text, *, size=30, fill=(110, 110, 110), turn=0):
    """往图上写一段字并记进 items（假的认字按位置交回它）；`turn`：逆时针转几度再贴（90 = 从下往上读）。"""
    from PIL import Image, ImageDraw

    font = _font(size)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    _x0, _y0, x1, y1 = probe.textbbox((0, 0), text, font=font)
    tile = Image.new("RGB", (x1 + 4, y1 + 4), "white")
    ImageDraw.Draw(tile).text((2, 2), text, fill=fill, font=font)
    if turn:
        tile = tile.rotate(turn, expand=True, fillcolor="white")
    img.paste(tile, xy)
    items.append((text, (xy[0], xy[1], xy[0] + tile.width, xy[1] + tile.height)))


def _cells(ws) -> dict:
    return {str(c.value): c for row in ws.iter_rows() for c in row if c.value is not None}


def _rgba(ws) -> list:
    from PIL import Image

    return [Image.open(io.BytesIO(im._data())) for im in ws._images]   # noqa: SLF001


# ---------------------------------------------------------------- 红章压字

def test_text_under_a_red_stamp_is_read_and_the_stamp_is_pasted_see_through(tmp_path, vision_on,
                                                                             monkeypatch) -> None:
    """2026-10-15 用户那份下单资料：图号、箱号与两个图号压在「订单专用章」底下，跟章连成一块整块当了图。
    方框章四条边又长又直，也不许当成表格线把格子切开。"""
    from PIL import ImageDraw

    img, items = _page(signature=False)
    d = ImageDraw.Draw(img)
    d.rectangle((170, 300, 470, 432), outline=(215, 30, 30), width=6)          # 章横穿表头与两条格子线
    d.text((236, 372), "SEAL OK", fill=(215, 30, 30), font=_font(44))          # 章上的字压着「A-1」
    monkeypatch.setattr(S, "read_lines", _fake_reader(items))
    wb, said = _convert(_pdf(tmp_path / "章.pdf", img))
    ws = wb["第1页"]
    a1, code = _find(ws, "A-1"), _find(ws, "CODE")
    assert a1.column == code.column and a1.row > code.row, said           # 章底下的字照常认、落在原来那一格
    assert "SEAL OK" not in _cells(ws)                                     # 章上的字不当字认
    pics = _rgba(ws)
    assert len(pics) == 1 and pics[0].mode == "RGBA"
    alpha = np.array(pics[0])[..., 3]
    assert (alpha == 0).mean() > 0.5                                       # 透明底：底下的字看得见
    red = np.array(pics[0].convert("RGB"))[alpha > 0]
    assert ((red[:, 0].astype(int) - red[:, 1:].max(axis=1)) > 60).mean() > 0.6   # 留下的是章的红墨
    hs, vs = _grid(ws)
    assert len(hs) == 4 and len(vs) == 4, (hs, vs)                         # 章的边没当成表格线


def test_the_stamp_mask_takes_big_red_patches_only() -> None:
    rgb = np.full((400, 600, 3), 255, np.uint8)
    rgb[50:200, 50:250] = (210, 40, 40)                                    # 一大片红：章
    rgb[300:320, 50:400] = (210, 40, 40)                                   # 一行红字：扁长，不是章
    rgb[100:120, 400:500] = (20, 20, 20)                                   # 黑字
    ink = (rgb.mean(axis=2) < 200).astype(np.uint8) * 255
    got = S.stamp_mask(rgb, ink, 20.0)
    assert got[120, 150] == 255 and got[310, 200] == 0 and got[110, 450] == 0
    assert not S.stamp_mask(rgb, ink, 0.0).any()


# ---------------------------------------------------------------- 图纸上的字

def _drawing_page():
    """`_page` 的表 + 下面一张「图」：一个大圆，右边紧贴着横排的「R=3256」，左边紧贴着竖排的「GLASS HEIGHT」
    （从下往上读）。圆与这两段字在第一遍里连成一块、比一行字高出三倍，整块不送模型。"""
    from PIL import ImageDraw

    img, items = _page(signature=False)
    d = ImageDraw.Draw(img)
    d.ellipse((700, 600, 960, 860), outline=(20, 20, 20), width=4)
    _put(img, items, (972, 712), "R=3256", fill=(40, 40, 40))
    _put(img, items, (640, 620), "GLASS HEIGHT", fill=(40, 40, 40), turn=90)
    return img, items


def test_labels_glued_to_a_drawing_are_found_and_read_in_the_second_pass(tmp_path, vision_on,
                                                                         monkeypatch) -> None:
    img, items = _drawing_page()
    calls: list = []
    reader = _fake_reader(items)

    def read_lines(rgb, boxes, batch, should_stop=None, **kw):
        calls.append(kw)
        return reader(rgb, boxes, batch, should_stop)

    monkeypatch.setattr(S, "read_lines", read_lines)
    wb, said = _convert(_pdf(tmp_path / "图.pdf", img))
    ws = wb["第1页"]
    cells = _cells(ws)
    assert "R=3256" in cells, said
    assert cells["R=3256"].alignment.text_rotation in (0, None)
    assert "GLASS HEIGHT" in cells and cells["GLASS HEIGHT"].alignment.text_rotation == 90
    assert any(kw.get("words") and 90 in (kw.get("turns") or []) for kw in calls)   # 竖排的转正了交给模型
    pics = _rgba(ws)
    assert len(pics) == 1 and pics[0].mode == "RGBA"                       # 圆照原样贴、透明底
    assert "没认出" not in said and "贴成了图片" not in said


def test_a_column_marked_upside_down_reads_top_to_bottom(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _drawing_page()
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, overrides={"GLASS HEIGHT": "^GLASS HEIGHT"}))
    wb, _said = _convert(_pdf(tmp_path / "倒.pdf", img))
    cell = _cells(wb["第1页"])["GLASS HEIGHT"]
    assert cell.alignment.text_rotation == 180                             # 从上往下读


# ---------------------------------------------------------------- 认不出来的再认

def test_a_line_the_first_pass_skipped_is_read_again_and_not_reported(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page(signature=False)
    first = _fake_reader(items, overrides={"B-7": ""})
    again = _fake_reader(items)
    seen: list = []

    def read_lines(rgb, boxes, batch, should_stop=None, **kw):
        if kw.get("words"):
            seen.append(len(boxes))
            return again(rgb, boxes, batch, should_stop)
        got, why = first(rgb, boxes, batch, should_stop)
        return {k: v for k, v in got.items() if v}, why             # 第一遍：「B-7」那一行模型漏了编号

    monkeypatch.setattr(S, "read_lines", read_lines)
    wb, said = _convert(_pdf(tmp_path / "漏.pdf", img))
    ws = wb["第1页"]
    assert _find(ws, "B-7").column == _find(ws, "A-1").column
    assert seen and len(ws._images) == 0                                   # noqa: SLF001
    assert "没认出" not in said
    head = [c.value for c in wb["说明"][3]]
    assert "没认出字的块" not in head and head[-1] == "按原样贴成图片的块"


def test_what_does_not_fit_is_asked_again_by_the_stronger_model(tmp_path, vision_on, monkeypatch) -> None:
    img, items = _page(signature=False)
    monkeypatch.setattr(S, "strong_model", lambda: "qwen-max-test")
    calls: list = []
    wrong = _fake_reader(items, overrides={"AMOUNT": "0"})
    right = _fake_reader(items)

    def read_lines(rgb, boxes, batch, should_stop=None, **kw):
        calls.append((kw.get("model", ""), kw.get("line_h"), bool(kw.get("words"))))
        if kw.get("model") == "qwen-max-test" and kw.get("words"):
            return right(rgb, boxes, batch, should_stop)
        return wrong(rgb, boxes, batch, should_stop)

    monkeypatch.setattr(S, "read_lines", read_lines)
    wb, _said = _convert(_pdf(tmp_path / "强.pdf", img))
    ws = wb["第1页"]
    assert _find(ws, "AMOUNT").row == _find(ws, "CODE").row
    assert ("qwen-max-test", S.RETRY_LINE_H, True) in calls
    assert not any(str(c.value) == "0" for row in ws.iter_rows() for c in row if c.value is not None)


def test_the_stronger_model_is_only_the_text_name_at_the_same_home(monkeypatch) -> None:
    def cfg(v_url, v_model, t_url, t_model, mock=False):
        out = {"vision": {"base_url": v_url, "model": v_model}, "text": {"base_url": t_url, "model": t_model}}
        if mock:
            out["mock"] = True
        return out

    home = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    for got, want in ((cfg(home, "qwen3.8-flash", home + "/", "qwen3.8-max"), "qwen3.8-max"),
                      (cfg(home, "qwen3.8-flash", "https://api.deepseek.com", "deepseek-chat"), ""),
                      (cfg(home, "qwen3.8-max", home, "qwen3.8-max"), ""),
                      (cfg(home, "qwen3.8-flash", home, "qwen3.8-max", mock=True), "")):
        monkeypatch.setattr("bll.ai.llm_client.load_llm_config", lambda got=got: got)
        assert S.strong_model() == want


def test_marks_from_the_model_are_read_per_line_and_an_upright_stack_stays_upright() -> None:
    assert S._marked("^GLASS\n^HEIGHT") == ("GLASS\nHEIGHT", "^")               # noqa: SLF001
    assert S._marked("1. ALL\n^2. NO") == ("1. ALL\n2. NO", "")                # noqa: SLF001
    assert S._marked("|备注") == ("备注", "|")                                  # noqa: SLF001
    col = S.Word(box=(100, 100, 130, 160), vertical=True, labels=())
    rows, deg = S._take("|备注", col)                                           # noqa: SLF001
    assert deg == 0 and [t for t, _b in rows] == ["备", "注"]                   # 一个字一行，从上往下
    assert rows[0][1][1] < rows[1][1][1]
    two = S.Word(box=(100, 100, 140, 260), vertical=True, labels=())
    rows, deg = S._take("GLASS\nHEIGHT", two)                                   # noqa: SLF001
    assert deg == 90 and rows[0][0] == "GLASS" and rows[0][1][0] < rows[1][1][0]   # 第一行在最左边一列
    rows, deg = S._take("^GLASS\nHEIGHT", two)                                  # noqa: SLF001
    assert deg == 270 and rows[0][0] == "GLASS" and rows[0][1][0] > rows[1][1][0]  # 倒着的：第一行在最右边
    assert S._take("#", col) is None and S._take("", col) is None              # noqa: SLF001


# ---------------------------------------------------------------- 找字（纯函数）

def test_find_words_tells_rows_from_columns_and_leaves_lines_alone() -> None:
    from PIL import Image, ImageDraw

    img = Image.new("L", (900, 500), 255)
    d = ImageDraw.Draw(img)
    d.line((20, 250, 880, 250), fill=0, width=3)                               # 一条长线
    for x in range(40, 860, 40):                                               # 一条虚线
        d.line((x, 420, x + 18, 420), fill=0, width=4)
    d.text((100, 120), "OUTSIDE VIEW", fill=0, font=_font(30))
    tile = Image.new("L", (260, 40), 255)
    ImageDraw.Draw(tile).text((2, 2), "GLASS HEIGHT", fill=0, font=_font(30))
    img.paste(tile.rotate(90, expand=True, fillcolor=255), (700, 20))
    mask = (np.array(img) < 128).astype(np.uint8) * 255
    words, lab = S.find_words(mask, 22.0)
    assert len(words) == 2, [(w.box, w.vertical) for w in words]
    horiz = [w for w in words if not w.vertical]
    vert = [w for w in words if w.vertical]
    assert len(horiz) == 1 and len(vert) == 1
    assert horiz[0].box[0] < 110 and horiz[0].box[2] > 300                     # 「OUTSIDE VIEW」一行
    assert vert[0].box[3] - vert[0].box[1] > 3 * (vert[0].box[2] - vert[0].box[0])
    assert lab[250, 400] == 0                                                  # 长线不算字（贴图时不抠）
    dash = int(lab[420, 50])
    assert all(dash not in w.labels for w in words)                            # 虚线不归到哪一块字里


def test_a_column_of_letters_is_handed_to_the_second_pass_but_rows_of_digits_are_not() -> None:
    label = np.ones((600, 600), np.int32)
    letters = [(100, 50 + 26 * k, 124, 70 + 26 * k) for k in range(6)]        # 转过来的字母：扁的，上下紧挨
    digits = [(300, 50 + 26 * k, 312, 70 + 26 * k) for k in range(6)]         # 正着的数字：瘦高的
    row = [(400 + 30 * k, 300, 424 + 30 * k, 320) for k in range(4)]          # 一行横排的字
    found = letters + digits + row
    cols = S.vertical_stacks(found, 20.0, label)
    assert cols == [list(range(6))]


def test_vertical_blocks_that_overlap_or_touch_become_one() -> None:
    a = S.Word(box=(100, 100, 130, 300), vertical=True, labels=(1,))
    b = S.Word(box=(102, 180, 128, 420), vertical=True, labels=(2,))           # 叠着
    c = S.Word(box=(101, 430, 129, 500), vertical=True, labels=(3,))           # 首尾挨着
    d = S.Word(box=(300, 100, 330, 300), vertical=True, labels=(4,))           # 另一列
    e = S.Word(box=(100, 100, 200, 120), vertical=False, labels=(5,))          # 横排的不并
    got = S._merge_columns([a, b, c, d, e])                                    # noqa: SLF001
    vert = sorted((w for w in got if w.vertical), key=lambda w: w.box[0])
    assert [w.box for w in vert] == [(100, 100, 130, 500), (300, 100, 330, 300)]
    assert set(vert[0].labels) == {1, 2, 3} and sum(not w.vertical for w in got) == 1


# ---------------------------------------------------------------- 剩下的图

def test_leftover_pictures_are_see_through_and_merged_instead_of_dropped() -> None:
    rgb = np.full((600, 800, 3), 255, np.uint8)
    ink = np.zeros((600, 800), np.uint8)
    spots = [(60 + 120 * (k % 6), 60 + 150 * (k // 6)) for k in range(18)]
    for x, y in spots:
        rgb[y:y + 30, x:x + 30] = (30, 30, 160)
        ink[y:y + 30, x:x + 30] = 255
    pics, big, extra = S.leftover_pics(rgb, ink, 1.0, 4)
    assert len(pics) <= 4 and big == 0 and extra == 0
    for x, y in spots:                                                          # 每一块都还在某一张图里
        assert any(p.x0 <= x + 15 <= p.x1 and p.top <= y + 15 <= p.bottom for p in pics), (x, y)
    from PIL import Image

    im = Image.open(io.BytesIO(pics[0].png))
    assert im.mode == "RGBA" and (np.array(im)[..., 3] == 0).any()
    none, _big, extra = S.leftover_pics(rgb, ink, 1.0, 0)                       # 配置写了一页一张都不贴
    assert none == [] and extra > 0
    one, _b, _e = S.leftover_pics(rgb, ink, 1.0, 100)                           # 不超上限：一块一张
    assert len(one) == 18


# ---------------------------------------------------------------- 文字层里字码抽不出来的字

@pytest.mark.parametrize("answer, before, after, n, want", [
    ("SQZS-LW", "SQZS", "LW", 1, "-"),
    ("′SQZS-", "SQZS", "", 1, "-"),               # 框边带进来半个邻字，模型头上多抄一个
    ("HNMK-客户", "HNMK", "客户", 1, "-"),
    ("xx-客户", "", "客户", 1, "-"),
    ("SQ2S-", "SQZS", "", 1, "-"),                # 已知字抄错一个：字数正好，按位置取
    ("SQZS", "SQZS", "", 1, ""),                  # 少了那一个：不收
    ("；-", "", "", 1, ""),                       # 没有已知的字可对、字数又不对：不收
    ("-", "", "", 1, "-"),
    ("#", "", "", 1, ""),
])
def test_the_unknown_chars_are_taken_from_between_the_known_ones(answer, before, after, n, want) -> None:
    assert S._middle(answer, before, after, n) == want                         # noqa: SLF001


def _text_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(400, 200))
    c.setFont("Courier", 14)
    c.drawString(40, 120, "SQZS-001")
    c.showPage()
    c.save()
    return path


def _blind_of(path: Path):
    """读那一页，把「-」当成字码抽不出来的那个字（ch 空着）拿出来，其余的是已知的字。"""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    grab = pe._read_page(doc, 0, pe.load_params())                             # noqa: SLF001
    doc.close()
    blind = [c for c in grab.chars if c.ch == "-"]
    known = [c for c in grab.chars if c.ch != "-"]
    from dataclasses import replace

    return [replace(c, ch="") for c in blind], known


def test_a_char_without_a_code_is_read_from_the_picture_with_its_neighbours(tmp_path, monkeypatch) -> None:
    src = _text_pdf(tmp_path / "t.pdf")
    blind, known = _blind_of(src)
    assert len(blind) == 1
    monkeypatch.setattr(S, "vision_unready", lambda: "")
    asked: list = []

    def read_lines(rgb, boxes, batch, should_stop=None, **kw):
        asked.append(boxes)
        return {k: "′SQZS-001" for k in range(len(boxes))}, ""

    monkeypatch.setattr(S, "read_lines", read_lines)
    got, stopped = S.read_blind(src, {0: (blind, known)}, pe.load_params())
    assert not stopped and got[0].read == 1 and [c.ch for c in got[0].chars] == ["-"] and not got[0].pics
    box = asked[0][0]
    assert box[2] - box[0] > 4 * (blind[0].x1 - blind[0].x0)                    # 左右带着已知的字一起裁


def test_without_the_model_the_char_is_pasted_as_a_picture_and_not_reported(tmp_path) -> None:
    """测试全程是演示模式：不调模型，那个字按原位置贴成透明小图；一点墨迹都没有的不贴。"""
    src = _text_pdf(tmp_path / "t.pdf")
    blind, known = _blind_of(src)
    got, _stopped = S.read_blind(src, {0: (blind, known)}, pe.load_params())
    assert got[0].read == 0 and got[0].chars == [] and len(got[0].pics) == 1
    from dataclasses import replace

    ghost = [replace(blind[0], x0=300.0, x1=306.0)]                            # 空白处：本来就看不见
    got, _stopped = S.read_blind(src, {0: (ghost, known)}, pe.load_params())
    assert got[0].pics == []


@pytest.mark.skipif(not REPORT.is_file(), reason="samples/ 里没有 ReportServer.pdf（真实客户单据不进 git）")
def test_the_hyphens_in_the_production_order_pdf_come_back(monkeypatch) -> None:
    """生产任务单 PDF 第 105 页「HNMK-HDMLC20…」折行处那个「-」字码是 \\x02：原先丢掉，编号拼成「HNMKHDMLC20」。"""
    import pypdfium2 as pdfium

    params = pe.load_params()
    doc = pdfium.PdfDocument(str(REPORT))
    grab = pe._read_page(doc, 104, params)                                     # noqa: SLF001
    doc.close()
    assert len(grab.blind) == 1 and "".join(c.ch for c in grab.chars).count("HNMK") == 1
    monkeypatch.setattr(S, "vision_unready", lambda: "")
    monkeypatch.setattr(S, "read_lines", lambda rgb, boxes, batch, should_stop=None, **kw:
                        ({k: "HNMK-" for k in range(len(boxes))}, ""))
    pages = [pe.PageGrab() for _ in range(104)] + [grab]
    assert pe._read_blind(REPORT, pages, params) is False                      # noqa: SLF001
    assert grab.blind == [] and grab.blind_read == 1
    wb, _stats = pe.build_workbook([grab], params)
    values = [str(c.value) for row in wb.active.iter_rows() for c in row if c.value is not None]
    assert any(v.startswith("HNMK-") for v in values), values
