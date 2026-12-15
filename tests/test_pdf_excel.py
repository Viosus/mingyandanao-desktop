"""PDF → 一模一样的 Excel（`bll/formats/pdf_excel.py`，2026-10-13 用户：「把pdf转成一模一样的excel，格式字体等等都一样」）。

两类用例：
- 拿 reportlab 现画的 PDF 端到端转（标题带下划线、假粗体表头、灰底、合并格、右对齐的钱、红字、扫描页、转过的页）；
- 直接喂 `PageGrab` 测排版：每一条都钉着一个真样例上踩出来的毛病（左对齐被摆到中间、字框压线、
  一条线画成双线、隔着格子线的两块互相压高）。
外加真样例（`samples/` 里那份金昌达合同，没有就跳过）。零联网、零模型。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from bll.formats import pdf_excel as pe
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf"


# ---------------------------------------------------------------- 画 PDF

def _cjk() -> str:
    from bll.formats.pdf_cn import register_cjk_font

    font, _note = register_cjk_font()
    if not font:
        pytest.skip("这台机器上没有能画中文的字体")
    return font


def _text(c, x, y, s, font, size, *, mode=0, color=None):
    t = c.beginText(x, y)
    t.setFont(font, size)
    t.setTextRenderMode(mode)
    if color:
        t.setFillColorRGB(*color)
    t.textOut(s)
    c.drawText(t)


def _contract_pdf(path: Path, *, pages: int = 1, sideways: bool = False) -> dict:
    """一页小合同：标题（下划线）、需方、3 列 3 行的表（灰底假粗体表头、合并格、右对齐的钱）、红字。
    回各列在 PDF 上的左右（pt）给用例比列宽。

    `sideways`：横版的合同**侧着画进竖版纸**、再用 `/Rotate 90` 摆正（扫描仪、横版打印常见的那种）——
    pdfium 给的是没转过的坐标，程序要自己搬到人看到的方向。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    font = _cjk()
    paper_w, paper_h = A4
    w, h = (paper_h, paper_w) if sideways else (paper_w, paper_h)   # 人看到的那一面
    draw_to = path.with_suffix(".raw.pdf") if sideways else path
    c = canvas.Canvas(str(draw_to), pagesize=A4)
    cols = [60.0, 200.0, 300.0, 480.0]           # 三列：140 / 100 / 180 宽
    rows = [h - 160.0, h - 190.0, h - 220.0, h - 250.0]
    for _ in range(pages):
        if sideways:
            # 人看到的 (X, Y) 画到纸上的 (纸宽 − Y, X)：/Rotate 90 顺时针转回来正好是横版
            c.transform(0, 1, -1, 0, paper_w, 0)
        _text(c, 230, h - 80, "测试加工合同", font, 16)
        c.setLineWidth(0.75)
        c.line(230, h - 84, 230 + 16 * 6, h - 84)                       # 标题下划线
        _text(c, 60, h - 120, "需方：甲公司", font, 12)
        _text(c, 400, h - 120, "注意", font, 12, color=(1, 0, 0))
        c.setFillGray(0.85)
        c.rect(cols[0], rows[1], cols[3] - cols[0], rows[0] - rows[1], fill=1, stroke=0)   # 表头灰底
        c.setFillGray(0)
        c.setLineWidth(0.75)
        for y in rows:
            c.line(cols[0], y, cols[3], y)
        for i, x in enumerate(cols):
            if i == 1:                                                  # 第三行「合计」跨前两列：这条竖线只画到第二行
                c.line(x, rows[0], x, rows[2])
            else:
                c.line(x, rows[0], x, rows[3])
        for (x0, x1), s in zip(zip(cols, cols[1:]), ("编号", "数量", "金额")):
            _text(c, (x0 + x1) / 2 - 12, rows[1] + 10, s, font, 12, mode=2)    # 假粗体（描边 + 填充）
        _text(c, cols[0] + 3, rows[2] + 10, "A-1", font, 12)
        _text(c, (cols[1] + cols[2]) / 2 - 3, rows[2] + 10, "2", font, 12)
        _text(c, cols[3] - 3 - 6 * 6, rows[2] + 10, "610.00", font, 12)
        _text(c, (cols[0] + cols[2]) / 2 - 12, rows[3] + 10, "合计", font, 12)
        _text(c, cols[3] - 3 - 7 * 6, rows[3] + 10, "1220.00", font, 12)
        c.showPage()
    c.save()
    if sideways:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(draw_to))
        for page in doc:
            page.set_rotation(90)
        doc.save(str(path))
        doc.close()
    return {"cols": cols, "height": h}


def _convert(src: Path, **kw):
    path, said = pe.export_pdf_same_xlsx(src, **kw)
    assert path, said
    from openpyxl import load_workbook

    return load_workbook(path, rich_text=True), said, Path(path)


def _find(ws, text):
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None and str(cell.value) == text:
                return cell
    raise AssertionError(f"表里没有「{text}」")


def _merge_of(ws, cell):
    for rng in ws.merged_cells.ranges:
        if cell.coordinate in rng:
            return rng
    return None


# ---------------------------------------------------------------- 端到端

def test_a_small_contract_comes_out_with_the_same_layout_fonts_and_lines(tmp_path) -> None:
    src = tmp_path / "合同.pdf"
    _contract_pdf(src)
    wb, said, out = _convert(src)
    assert said.startswith("已照原样转成 Excel：1 页"), said
    assert wb.sheetnames == ["第1页"]
    ws = wb["第1页"]
    assert ws.sheet_view.showGridLines is False
    assert ws.page_setup.orientation == "portrait" and int(ws.page_setup.paperSize) == 9
    assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.fitToWidth == 1

    title = _find(ws, "测试加工合同")
    assert abs(title.font.size - 16) < 0.6 and title.font.underline == "single"
    assert "+" not in (title.font.name or "") and title.font.name

    who = _find(ws, "需方：甲公司")
    assert abs(who.font.size - 12) < 0.6 and not who.font.bold

    red = _find(ws, "注意")
    assert red.font.color is not None and red.font.color.rgb == "FFFF0000"

    head = _find(ws, "编号")
    assert head.font.bold, "描边 + 填充画的字是粗体"
    assert head.alignment.horizontal == "center"
    assert head.fill.fill_type == "solid" and head.fill.fgColor.rgb.upper().startswith("FFD")
    rng = _merge_of(ws, head)
    for c in ws[rng.coord][0] if rng else [head]:
        assert c.border.top.style == "thin"

    money = _find(ws, "610")
    assert money.value == 610 and money.number_format == "0.00", "纯数字存成数字、照原样的两位小数"
    assert money.alignment.horizontal == "right"

    total = _find(ws, "合计")
    merged = _merge_of(ws, total)
    assert merged is not None and merged.max_col - merged.min_col >= 1, "合计跨前两列，没有竖线隔着"
    assert total.alignment.horizontal == "center"
    assert _find(ws, "1220").number_format == "0.00"


def test_column_widths_follow_the_pdf_and_land_on_whole_pixels(tmp_path) -> None:
    src = tmp_path / "合同.pdf"
    info = _contract_pdf(src)
    params = pe.load_params()
    pages, _total, why, _stopped = pe.read_pdf(src, params)
    assert not why
    plan = pe.layout(pages[0], params)
    cols = info["cols"]
    # 表格的每条竖线都是一条列边界，误差不过一个像素
    for x in cols:
        assert min(abs(b - x) for b in plan.xs) <= 0.75 + 1e-6, (x, plan.xs)
    # 列宽写进 Excel：换回像素正好是 0.75pt 的整数倍（Excel 按整像素摆，攒多了整张表会变大）
    wb, _said, _out = _convert(src)
    ws = wb.active
    from openpyxl.utils import get_column_letter

    for k in range(len(plan.xs) - 1):
        width = ws.column_dimensions[get_column_letter(k + 1)].width
        px = int((256 * width + 16) / 256 * 8)
        assert abs(px * 0.75 - (plan.xs[k + 1] - plan.xs[k])) < 0.75 + 1e-6


def test_the_workbook_default_font_is_pinned_so_widths_mean_the_same_everywhere(tmp_path) -> None:
    """缺省字体钉成宋体 12：中文 Excel 打开 openpyxl 原样那份 Calibri 时按宋体量列宽（宽出 13%），
    宋体 11 屏幕与打印又差 6%——12 号的数字正好 8 像素（2026-10-13 用 Excel 量过）。"""
    src = tmp_path / "合同.pdf"
    _contract_pdf(src)
    _wb, _said, out = _convert(src)
    styles = zipfile.ZipFile(out).read("xl/styles.xml").decode("utf-8")
    first = styles.split("<font>", 1)[1].split("</font>", 1)[0]
    assert 'val="宋体"' in first and 'val="12"' in first


def test_every_page_becomes_its_own_sheet(tmp_path) -> None:
    src = tmp_path / "两页.pdf"
    _contract_pdf(src, pages=2)
    wb, said, _out = _convert(src)
    assert wb.sheetnames == ["第1页", "第2页"]
    assert "2 页" in said


def test_a_page_drawn_sideways_and_rotated_upright_comes_out_upright(tmp_path) -> None:
    """侧着画、`/Rotate 90` 摆正的横版页：出来是横版、字是横排的、标题在表格上面、表格还是三列。"""
    src = tmp_path / "转过的.pdf"
    _contract_pdf(src, sideways=True)
    wb, _said, _out = _convert(src)
    ws = wb.active
    assert ws.page_setup.orientation == "landscape"
    title = _find(ws, "测试加工合同")
    head = _find(ws, "编号")
    assert title.row < head.row
    assert title.alignment.text_rotation in (0, None)
    assert _find(ws, "610").number_format == "0.00"
    assert _merge_of(ws, _find(ws, "合计")) is not None


def test_a_scanned_page_is_pasted_as_a_picture_and_said_so(tmp_path) -> None:
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    img = Image.new("RGB", (600, 850), "white")
    for x in range(100, 500):
        img.putpixel((x, 200), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    src = tmp_path / "扫描.pdf"
    c = canvas.Canvas(str(src), pagesize=A4)
    c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    wb, said, _out = _convert(src)
    ws = wb.active
    assert "扫描件" not in said and "字改不了" not in said, said          # 2026-10-15：结果只说转成了什么
    assert len(ws._images) == 1                                    # noqa: SLF001
    assert not any(cell.value for row in ws.iter_rows() for cell in row)


def test_stopping_leaves_no_file(tmp_path) -> None:
    src = tmp_path / "合同.pdf"
    _contract_pdf(src, pages=2)
    path, said = pe.export_pdf_same_xlsx(src, should_stop=lambda: True)
    assert path == "" and said == "已停下，这一次没有出文件。"


def test_a_file_that_is_not_a_pdf_is_refused(tmp_path) -> None:
    src = tmp_path / "表.txt"
    src.write_text("编号\t数量\n1\t2\n", encoding="utf-8")
    path, said = pe.export_pdf_same_xlsx(src)
    assert path == "" and "照原样排版只转 PDF" in said


def test_the_product_is_registered_as_converted_not_export(tmp_path) -> None:
    """登记成 converted：交付阶段数的是 export，转一份就把交付判成做完是 2026-09-16 修过的毛病。"""
    from bll.formats.any_export import DOC_KIND
    from bll.store import db

    assert pe.DOC_KIND == DOC_KIND
    src = tmp_path / "合同.pdf"
    _contract_pdf(src)
    conn = db.connect()
    try:
        path, _said = pe.export_pdf_same_xlsx(src, conn=conn)
        kinds = [r[0] for r in conn.execute("SELECT doc_kind FROM files")]
    finally:
        conn.close()
    assert path and kinds == ["converted"]


# ---------------------------------------------------------------- 字体名、数字

@every_row("raw, want", [
    ("LNUHNF+SimSun", ("宋体", False, False)),
    ("ESHXQI+TimesNewRomanPS-BoldMT", ("Times New Roman", True, False)),
    ("WIZZPW+KaiTi_GB2312", ("楷体", False, False)),
    ("BCDFEE+MicrosoftYaHei-Bold", ("微软雅黑", True, False)),
    ("BCDEEE+Arial-Black", ("Arial Black", False, False)),
    ("Arial-ItalicMT", ("Arial", False, True)),
    ("SimSun,Bold", ("宋体", True, False)),
    ("#CB#CE#CC#E5", ("宋体", False, False)),                 # GBK 写的「宋体」
    ("ABCDEF+SourceHanSansCN", ("SourceHanSansCN", False, False)),
])
def test_pdf_font_names_become_excel_font_names(raw, want) -> None:
    assert pe.excel_font(raw, pe.load_params()["font_map"]) == want


def test_font_map_in_the_config_adds_and_overrides(monkeypatch) -> None:
    monkeypatch.setattr("bll.config.load_formats_config",
                        lambda: {"pdf_excel": {"font_map": {"SimSun": "新宋体", "FZXiaoBiaoSong": "方正小标宋"}}})
    fonts = pe.load_params()["font_map"]
    assert pe.excel_font("AAAAAA+SimSun", fonts)[0] == "新宋体"
    assert pe.excel_font("FZXiaoBiaoSong-B05S", fonts)[0] == "方正小标宋"


@every_row("text, want", [
    ("610.00", (610.0, "0.00")),
    ("7920", (7920, "General")),           # 整数照厂里 Excel 的样子用常规格式
    ("12.6852", (12.6852, "0.0000")),
    ("1,234.50", (1234.5, "#,##0.00")),
    ("-3", (-3, "General")),
    ("007", None),                       # 前导零会被 Excel 吃掉
    ("313143205386", None),              # 12 位：存成数字会变科学计数法
    ("0317-5281158", None),
    ("2026-08-17", None),
    ("0.5", (0.5, "0.0")),
])
def test_only_numbers_that_survive_unchanged_are_stored_as_numbers(text, want) -> None:
    assert pe.as_number(text) == want


def test_the_code_defaults_equal_the_config_template() -> None:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))
    section = data["pdf_excel"]
    for key, value in pe.DEFAULTS.items():
        assert section[key] == value, key


def test_bad_numbers_in_the_config_fall_back_to_defaults(monkeypatch) -> None:
    monkeypatch.setattr("bll.config.load_formats_config",
                        lambda: {"pdf_excel": {"max_pages": ".nan", "gap_em": -3, "picture_dpi": "abc"}})
    got = pe.load_params()
    assert got["max_pages"] == pe.DEFAULTS["max_pages"]
    assert got["gap_em"] == pe.DEFAULTS["gap_em"]
    assert got["picture_dpi"] == pe.DEFAULTS["picture_dpi"]


# ---------------------------------------------------------------- 排版（直接喂 PageGrab）

def _chars(text, x0, top, size=12.0, *, step=None, font="宋体", bold=False):
    step = size if step is None else step
    out = []
    for i, ch in enumerate(text):
        out.append(pe._Char(ch=ch, x0=x0 + i * step, x1=x0 + (i + 1) * step, top=top, bottom=top + size,  # noqa: SLF001
                            size=size, font=font, bold=bold, italic=False, color=""))
    return out


def _box(x0, top, x1, bottom, width=0.75):
    return [pe._Rule(True, top, x0, x1, width, ""), pe._Rule(True, bottom, x0, x1, width, ""),  # noqa: SLF001
            pe._Rule(False, x0, top, bottom, width, ""), pe._Rule(False, x1, top, bottom, width, "")]  # noqa: SLF001


def _plan(chars, rules, w=600.0, h=400.0):
    grab = pe.PageGrab(width=w, height=h, chars=chars, rules=rules)
    return pe.layout(grab, pe.load_params())


def _cell_with(plan, text):
    for c in plan.cells:
        if "".join(ch.ch for ch in c.seg.chars) == text:
            return c
    raise AssertionError(text)


def test_text_nearly_filling_a_wide_box_stays_left_aligned() -> None:
    """金昌达合同「产品名称：…」那一行：左边空 3pt、右边空 50pt。第一版按格宽一成算「居中」，被摆到了中间。"""
    text = "产品名称" + "玻" * 62                                  # 66 字 792pt：103 → 895
    chars = _chars(text, 103, 105)
    plan = _plan(chars, _box(100, 100, 945, 122), w=1000)           # 格子 845 宽：左空 3、右空 50
    c = _cell_with(plan, text)
    assert c.h == "left"
    # 旧判据「两边差不过格宽一成二」在这里是 47 ≤ 101，会判成居中
    assert abs(3 - 50) <= 0.12 * 845


def test_text_centered_in_its_box_is_centered_and_merged_across_it() -> None:
    chars = _chars("数量", 138, 105)                                # 盒 100 → 200，字 138 → 162
    plan = _plan(chars, _box(100, 100, 200, 122))
    c = _cell_with(plan, "数量")
    assert c.h == "center"
    assert plan.xs[c.c0] == pytest.approx(100, abs=0.8) and plan.xs[c.c1] == pytest.approx(200, abs=0.8)


def test_a_char_box_overlapping_a_line_does_not_glue_two_cells_together() -> None:
    """生产任务单左边「加工要求 / 备注」那一栏：「备」的宽松字框盖过格子线 1.6pt，第一版连成了「加求备样品室…」。"""
    rules = _box(13.5, 200, 41.25, 250) + _box(41.25, 200, 300, 250)
    chars = _chars("加求备", 12.0, 205, size=9.8, step=10.4) + _chars("样品室", 42.8, 203, size=12.0)
    plan = _plan(chars, rules)
    left = _cell_with(plan, "加求备")
    right = _cell_with(plan, "样品室")
    assert left.c1 <= right.c0, "两段各占一格，中间那条线还在"
    assert left.seg.box != right.seg.box


def test_cells_in_neighbouring_boxes_do_not_squeeze_each_others_height() -> None:
    """同一张单子上，左边窄栏的几行与右边正文的几行行距不一样——隔着格子线的两块各管各的高。"""
    rules = _box(13.5, 200, 41.25, 250) + _box(41.25, 200, 300, 250)
    chars = (_chars("加", 15, 208, size=9.8) + _chars("工", 15, 221, size=9.8) + _chars("要", 15, 233, size=9.8)
             + _chars("第一行", 45, 202) + _chars("第二行", 45, 216) + _chars("第三行", 45, 231))
    plan = _plan(chars, rules)
    for text in ("第一行", "第二行", "第三行"):
        c = _cell_with(plan, text)
        assert plan.ys[c.r1] - plan.ys[c.r0] >= 12.0, (text, plan.ys[c.r0], plan.ys[c.r1])


def test_one_pdf_line_becomes_one_border_not_two() -> None:
    """一条线只落在离它最近的那一条网格边上：第一版落两条，「以下为空白」下面画成了双线。"""
    rules = _box(100, 100, 300, 160)
    # 字留的空（下沿 + 2.66pt）落在线上方 1.2pt：会在线旁边再立一条行边界——那条边上不许再画一道
    chars = _chars("以下为空白", 150, 144.14, size=12.0)
    plan = _plan(chars, rules)
    edges = set()
    for (r, _k), sides in plan.borders.items():
        if "top" in sides:
            edges.add(round(plan.ys[r], 2))
        if "bottom" in sides:
            edges.add(round(plan.ys[r + 1], 2))
    assert sum(1 for y in edges if abs(y - 160) < 3) == 1, sorted(edges)


def test_a_short_line_right_under_free_text_is_an_underline_not_a_border() -> None:
    chars = _chars("合同标题", 200, 40, size=16)
    rules = [pe._Rule(True, 56.5, 200, 264, 0.75, "")]             # noqa: SLF001
    plan = _plan(chars, rules)
    c = _cell_with(plan, "合同标题")
    assert c.seg.underline
    assert not plan.borders


def test_text_too_close_to_place_is_merged_into_its_neighbour_not_lost() -> None:
    """两段字压在同一个地方（PDF 里叠着印的），摆不下的那段并进旁边那一格，一个字不丢。"""
    chars = _chars("甲乙", 100, 100) + _chars("丙丁", 100.2, 100.1)
    plan = _plan(chars, [])
    texts = []
    for c in plan.cells:
        texts.append("".join(ch.ch for ch in c.seg.chars) + "".join(ch.ch for e in c.extra for ch in e.chars))
    assert "".join(sorted("".join(texts))) == "".join(sorted("甲乙丙丁"))


# ---------------------------------------------------------------- 真样例

@pytest.mark.skipif(not SAMPLE.is_file(), reason="samples/ 里没有那份金昌达合同（真实客户单据不进 git）")
def test_the_real_contract_keeps_its_fonts_numbers_stamp_and_grid() -> None:
    wb, said, _out = _convert(SAMPLE)
    ws = wb.active
    assert said.startswith("已照原样转成 Excel：1 页"), said
    assert ws.page_setup.orientation == "landscape"
    assert len(ws._images) == 1, "那枚红章"                         # noqa: SLF001
    names = {cell.font.name for row in ws.iter_rows() for cell in row if cell.value is not None}
    assert {"宋体", "Times New Roman", "楷体"} <= names
    total = _find(ws, "93395.15")
    assert total.number_format == "0.00" and total.font.bold
    head = _find(ws, "编号")
    assert head.font.bold and head.alignment.horizontal == "center"
    assert len(ws.merged_cells.ranges) > 30
    title = next(cell for row in ws.iter_rows() for cell in row if str(cell.value or "").endswith("加工承揽合同"))
    assert title.font.underline == "single"


def test_text_running_up_the_page_becomes_a_rotated_cell() -> None:
    """竖着从下往上排的字（表格侧边的栏名常见）：一格，字转 90 度，照从下往上的顺序拼。"""
    chars = []
    for i, ch in enumerate("备注栏"):
        top = 200 - (i + 1) * 12                    # 第一个字在最下面
        chars.append(pe._Char(ch=ch, x0=50, x1=62, top=top, bottom=top + 12, size=12.0,  # noqa: SLF001
                              font="宋体", bold=False, italic=False, color="", deg=90))
    plan = _plan(chars, [])
    assert len(plan.cells) == 1
    cell = plan.cells[0]
    assert cell.rot == 90
    assert "".join(t for t, _s in pe._runs(cell.seg)) == "备注栏"   # noqa: SLF001


def test_control_characters_never_make_the_whole_file_unsavable(tmp_path) -> None:
    """字体没有字码对照表时抽出来的是控制字符（生产任务单 PDF 实见 chr(2)）：openpyxl 遇到就整份存不下。
    读的那一步把它们挡在外面并数出来；写的那一步再兜一道，万一漏进来也只剥掉那一个字。"""
    bad = chr(2)
    chars = _chars("HNMK" + bad, 100, 100)
    grab = pe.PageGrab(width=600, height=400, chars=chars, rules=[])
    wb, _stats = pe.build_workbook([grab], pe.load_params())
    out = tmp_path / "x.xlsx"
    wb.save(str(out))
    from openpyxl import load_workbook

    values = [c.value for row in load_workbook(out).active.iter_rows() for c in row if c.value]
    assert values == ["HNMK"]
