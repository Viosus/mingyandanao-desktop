"""PDF 表格转 Excel 那条路（2026-09-16 用户报「pdf表格转excel没法识别文字啊」之后的一整轮修）。

那句抱怨的真身是**路由病**，不是识别病：格式页按后缀分流，`.pdf` 在「料单照片」那一类里，
于是任何 PDF 一落进框就被自动送去打视觉模型（玻璃料单专用提示词、只看第 1 页），
文字版 PDF 的文字层整个被绕过，人等一分钟换来一句「照片太糊、太斜或者根本不是料单」。
`bll/dwg/pdf_classify.py` 的文件头 2026-09-14 就点名过这条，但格式页那行一直没改。

同一轮排查（五个维度实跑 + 逐条对抗式复核）还捞出几件，这里逐条锁住：
① 文字版 PDF **不进识别**，一次视觉调用都不许发；
② 发给视觉模型的图必须是**第 1 页**——原先走 `extract_jpeg_from_pdf`，那个函数在整份文件的
   字节流里找最大的 JPEG，于是合同发出去的是里面那枚倒着的公章、价格表发出去的是车间照片；
③ PDF **逐页**决定走文字还是走图，不由第 1 页替整份定性；混页要如实说哪几页是哪种；
④ 数字回查**证明不了行列对不对**，措辞不许越权，模型整理出来的表恒待核；
⑤ 界面上那几句话与产物里那几句话**一律纯文字**（铁律 5）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import planner  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SAMPLES = ROOT / "samples"
pytestmark = pytest.mark.skipif(not SAMPLES.is_dir(), reason="samples/ 不在（真实客户数据，不进 git）")

TEXT_PDF = "26.8.17金昌达合同带料钢均质夹胶.pdf"
SCAN_PDF = "26.8.17山东冠鲁回传合同.pdf"
MIXED_PDF = "2026年价格表.pdf"


def _s(name: str) -> Path:
    p = SAMPLES / name
    if not p.is_file():
        pytest.skip(f"没有这份样例：{name}")
    return p


def _stub(monkeypatch, payload: str, seen: dict) -> None:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    def fake_chat(messages, **kw):
        seen.setdefault("calls", []).append(dict(kw, messages=messages))
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")


# ---------------------------------------------------------------- ① 路由

def test_text_pdf_never_goes_to_vision_recognition(monkeypatch, tmp_path) -> None:
    """用户那份文件走的路。**连后缀都去掉**——用户同日说「不要让后缀影响功能」。"""
    import shutil

    from tests.test_format_rework_offscreen import _page

    page, _db = _page(monkeypatch, tmp_path)
    seen: dict = {}
    _stub(monkeypatch, '{"rows": []}', seen)

    src = tmp_path / "合同没有后缀"
    shutil.copy(_s(TEXT_PDF), src)
    said = page.open_path(str(src))
    wait_workers(page)

    assert not seen.get("calls"), "文字版 PDF 不许打视觉模型：它的字读得出来"
    assert "识别" not in said
    # 只说结果（判成了什么、收进了框），不接「选「转 Excel」…」的下一步（2026-09-28 铁律 12）
    assert "文字版 PDF" in said and "已收进" in said, said
    assert "转 Excel" not in said, said
    assert page._convert_blocked("xlsx") == ""            # noqa: SLF001 - 立刻就能转
    assert page._convert_blocked("text") == ""            # noqa: SLF001
    # 转 DXF：2026-12-10 起 PDF 也摆「对内绘图 / 对外绘图」（照本厂绘图标准重画，用户「转绘手画图、pdf图和cad图」）；
    # 这家没配绘图标准，选上那一条照实拦住、说为什么
    assert page.choose_target("dxf") == ""
    assert page._current_option() == planner.REDRAW                      # noqa: SLF001
    assert page._convert_blocked("dxf") == planner.NO_STANDARD_SAID       # noqa: SLF001


def test_scanned_pdf_waits_for_you_to_ask(monkeypatch, tmp_path) -> None:
    """扫描件**落框不再自动识别**（2026-09-16）。

    在此之前一落框就去打一次玻璃料单视觉识别：实测 196 秒，对一份扫描合同还注定认不出，
    而这期间「提取文字」被拦着、识别完闸门又没重算，按钮索性永远灰着——用户报的
    「pdf 没法提取文字，我怀疑图片也不能」就是它。后来改成点中栏那颗「按料单识别」才认；
    2026-10-26 用户「整理界面的『按料单识别』按键和功能都删掉弃用」：那颗键整个没了，扫描件放进来
    一次模型都不打，别的转换照常能用。
    """
    from tests.test_format_rework_offscreen import _page

    page, _db = _page(monkeypatch, tmp_path)
    seen: dict = {}
    _stub(monkeypatch, '{"rows": [], "note": "看不清"}', seen)
    said = page.open_path(str(_s(SCAN_PDF)))
    wait_workers(page)
    assert not seen.get("calls"), "落框不该自动去打模型"
    assert "扫描件 PDF" in said and "已收进" in said, said
    assert "按料单识别" not in said
    # 那颗键与它的入口都没了（2026-10-26）
    from PySide6.QtWidgets import QPushButton

    assert "按料单识别" not in [b.text() for b in page.findChildren(QPushButton)]
    for gone in ("_recognize_btn", "_on_recognize_clicked", "_recognize_path", "_on_recognized", "_worker"):
        assert not hasattr(page, gone), gone
    # 别的转换立刻可用
    for key in ("text", "xlsx", "pdf", "docx"):
        assert page._convert_blocked(key) == "", key       # noqa: SLF001
    assert not seen.get("calls"), "放进来、算闸门都不该打模型"


# ---------------------------------------------------------------- ② 发出去的是第 1 页

def _biggest_embedded_jpeg(pdf_path: Path) -> bytes | None:
    """原先那条错路的复刻，只当这条用例的反面基准：在**整份文件的字节流**里找最大的 JPEG。

    出处是 `bll/parsers/pdf_scan.extract_jpeg_from_pdf`；那个模块 2026-09-16 起应用里一处都不再
    import，2026-10-04 随 D4 删了，这条回归用例要的那十几行就地抄过来，逐字节同一个判法。
    """
    try:
        raw = pdf_path.read_bytes()
    except OSError:
        return None
    best = None
    pos = 0
    while True:
        start = raw.find(b"\xff\xd8\xff", pos)
        if start < 0:
            break
        end = raw.find(b"\xff\xd9", start)
        if end < 0:
            break
        blob = raw[start:end + 2]
        if best is None or len(blob) > len(best):
            best = blob
        pos = end + 2
    return best


def test_vision_gets_page_one_not_the_biggest_embedded_image() -> None:
    """原先 `extract_jpeg_from_pdf` 在整份字节流里取最大的 JPEG，发出去的是合同里那枚公章。

    现在一律渲染第 1 页：渲出来的图必须与 pdfium 自己渲的第 1 页一致，
    且明显不是文件里那张内嵌图。
    """
    import pypdfium2 as pdfium

    from bll.formats.content import first_page_png

    src = _s(TEXT_PDF)
    data, err = first_page_png(src)
    assert not err and data[:8] == b"\x89PNG\r\n\x1a\n"

    doc = pdfium.PdfDocument(str(src))
    try:
        w, h = doc[0].get_size()
    finally:
        doc.close()
    from PIL import Image
    import io

    with Image.open(io.BytesIO(data)) as im:
        got_ratio = im.width / im.height
    assert abs(got_ratio - w / h) < 0.02, "渲出来的不是这一页（宽高比对不上）"

    embedded = _biggest_embedded_jpeg(src)
    # 这份合同里确实嵌着一张图（公章，575×572）；基准取不到时这条比较就成了空过，所以先钉住它在
    assert embedded, "反面基准没找到那枚内嵌公章，这条用例比不出东西"
    with Image.open(io.BytesIO(embedded)) as stamp:
        assert (stamp.width, stamp.height) != (im.width, im.height), \
            "发出去的仍然是内嵌图，不是页面"


# ---------------------------------------------------------------- ③ 逐页判

def test_pdf_pages_are_judged_one_by_one() -> None:
    """32 页的价格表里混着一页没有文字层的：文字页走文字、那一页渲成图，并且**说出来**。"""
    from bll.formats.content import read_content

    c = read_content(_s(MIXED_PDF))
    assert c.ok and c.pages == 32
    assert c.text.strip() and c.images, "混页 PDF 两种页都要处理"
    assert "抽到了文字层" in c.note and "渲染成图" in c.note

    text_only = read_content(_s(TEXT_PDF))
    assert text_only.ok and not text_only.images and text_only.grids, \
        "文字版 PDF 要抽文字层，并把表格的列行划出来"

    # 2026-09-16 起真扫描件**整份交给模型自己 OCR**（比渲染成图 + 视觉准），所以没有 images
    scan_only = read_content(_s(SCAN_PDF))
    assert scan_only.ok and not scan_only.text.strip()
    assert scan_only.raw_pdf is not None and not scan_only.images


def _scan_like_pdf(path: Path, watermark: str) -> None:
    """造一份「整页就是一张图 + 一行文字」的 PDF（图铺满页面，cover ≈ 1）。"""
    from io import BytesIO

    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    Image.new("RGB", (600, 850), (235, 235, 235)).save(buf, format="PNG")
    buf.seek(0)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
    c.setFont("Helvetica", 7)
    c.drawString(20, 10, watermark)
    c.showPage()
    c.save()


def test_a_scanner_watermark_is_not_a_text_layer(tmp_path) -> None:
    """扫描 App 的水印顶穿 `min_page_chars`（默认 8），整页是图的扫描件就被当成文字版。

    2026-09-18 真踩到的：「扫描全能王 创建」正好 8 个字符，于是那一页既不整份直发、
    也不渲染成图，交给模型的全部内容就是那 8 个字的水印（`text` 一共 16 字），
    而单据上的 1 行明细与 7 条加工要求一个字都没进来。
    """
    from bll.formats.content import read_content

    p = tmp_path / "扫描件.pdf"
    _scan_like_pdf(p, "sao miao quan neng wang chuang jian")  # 34 字符，仍在水印量级
    c = read_content(p)
    assert c.ok, c.note
    assert not c.text.strip(), f"水印不许当文字层用：{c.text!r}"
    assert c.raw_pdf is not None or c.images, "改判之后要么整份直发、要么渲染成图"
    # **说在明处**：明明抽到了字却当它没有，不说一句人会以为文字层已经用上了
    # （2026-11-08 起图只要盖住三成就算，那句改说「内容是一张图」，不再说「整页」）
    assert any("水印" in f and "内容是一张图" in f for f in c.flags), c.flags


def test_a_real_ocr_text_layer_on_a_scan_is_still_used(tmp_path) -> None:
    """**别把「扫描件 + 完整 OCR 文字层」也当成图**——那种页的文字层有几百上千字，能直接用。

    改判只对「水印量级」的文字生效，这条守着阈值别被往上乱调。
    """
    from bll.formats.content import read_content

    p = tmp_path / "带OCR层的扫描件.pdf"
    _scan_like_pdf(p, "C001 6451 1782 2 pian 22.9914 ping fang mi 700 yuan 16093.98 yuan he ji")
    c = read_content(p)
    assert c.ok, c.note
    assert "16093.98" in c.text, "够长的文字层仍然当文字用，不白扔"
    assert c.raw_pdf is None


def test_pdf_tables_keep_row_boundaries() -> None:
    """只抽纯文字会把表格的行边界拼没——真实合同上「产品名称：」组头被拼到上一条明细的行尾。

    划出来的表里，那一行必须**自成一行**。
    """
    from bll.formats.content import read_content

    c = read_content(_s(TEXT_PDF))
    assert c.grids, "文字版 PDF 要用版面划出表格"
    _name, grid = c.grids[0]
    group_rows = [r for r in grid if str(r[0]).startswith("产品名称")]
    assert group_rows, "没找到产品分组行"
    for row in group_rows:
        # 分组行自己占一行：后面那几个尺寸格是空的
        assert not any(str(c).strip() for c in row[1:4]), f"分组行被拼进了明细行：{row[:4]}"


def _rotated_copy(src: Path, out: Path, deg: int) -> Path:
    """把一份 PDF 的 /Rotate 改成 deg 存一份副本（造「躺着 / 倒着的页」）。"""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(src))
    try:
        for i in range(len(doc)):
            # 页对象要拿住再改：原先写 `raw.FPDFPage_SetRotation(doc[i].raw, …)`，pypdfium2 5.14 起临时页对象
            # 当场释放，拿到的是悬空句柄——改了等于没改，单独跑时直接访问违规（2026-10-19 出差笔记本上撞到）
            page = doc[i]
            page.set_rotation(deg)
            page.close()
        doc.save(str(out))
    finally:
        doc.close()
    return out


def test_a_tilted_page_gets_no_table_and_says_why(tmp_path) -> None:
    """躺着 / 倒着的页**一张表都不划**——原先无条件说「以对齐好的那几张为准」。

    2026-09-18 erpf-55 实测报出、本会话用同一份真实合同造四向复验：
    正立 12×8 → 躺着（90/270）划出来的是 8×18（整张转置）；倒置（180）形状看着正常，
    但每一格逐字倒读（`93395.15` → `51.59339`）。`check_numbers` 拦不住——倒过来那串
    本来就在原文里，回查必然命中。模块把没校验过的东西标成权威交给 AI 就是铁律 1 的反面。
    """
    from bll.formats.content import read_content

    src = _s(TEXT_PDF)
    upright = read_content(_rotated_copy(src, tmp_path / "正立.pdf", 0))
    assert upright.grids, "正立那一路行为一个字不变：照划表"
    # 2026-10-11 铁律 12：给人看的那句只说事实（「以…为准」那句留在交给模型的正文里）；
    # 2026-10-15「整理按的是这几张」那半句（讲整理怎么干的活）也删了
    assert any("列与行已经按版面对齐" in f for f in upright.flags)
    assert not any("整理按的是" in f for f in upright.flags)

    for deg, word in ((90, "横躺"), (270, "横躺"), (180, "倒过来")):
        c = read_content(_rotated_copy(src, tmp_path / f"转{deg}.pdf", deg))
        assert c.ok, c.note
        assert not c.grids, f"/Rotate={deg}：不正的页不许划表"
        assert not any("按版面对齐" in f for f in c.flags), \
            f"/Rotate={deg}：一张表都没划，不许再说「按版面对齐」"
        assert any(word in f for f in c.flags), f"/Rotate={deg} 要说清为什么：{c.flags}"

    # 倒置那一页连纯文字都是倒的（pdfium 逐字倒着抽），这件事必须单独说
    flipped = read_content(_rotated_copy(src, tmp_path / "倒置说法.pdf", 180))
    assert any("连纯文字都是逐字倒着抽出来的" in f for f in flipped.flags), flipped.flags
    # 躺着那一路纯文字是好的（实测 pdfium 在 90/270 上抽得对），别连它一起否掉
    sideways = read_content(_rotated_copy(src, tmp_path / "横躺说法.pdf", 90))
    assert "93395.15" in sideways.text, "躺着的页纯文字仍然可用，不该被一并否掉"
    assert any("纯文字那一份是好的" in f for f in sideways.flags), sideways.flags


def test_truncation_is_reported_with_where_it_stopped() -> None:
    """380 页的报表只处理前几十页，要说清停在第几页（截断比静默丢尾巴好，但必须说）。"""
    from bll.formats.content import read_content

    p = SAMPLES / "ReportServer.pdf"
    if not p.is_file():
        pytest.skip("没有这份样例")
    c = read_content(p)
    assert c.ok and c.truncated
    assert any("只处理了前" in f and "往后没有进来" in f for f in c.flags), c.flags


# ---------------------------------------------------------------- ④ 回查不许越权

def test_model_tables_are_always_review_and_wording_is_honest(monkeypatch, tmp_path) -> None:
    """数字回查全过 **不等于** 这张表对了：它查不出行列错位。措辞与 needs_review 都照这个口径。"""
    import bll.exports as ex
    from bll.formats.any_export import export_content_as

    (tmp_path / "exports").mkdir()
    monkeypatch.setattr(ex, "export_root", lambda: tmp_path / "exports")
    seen: dict = {}
    # 每个数字都在原文里有，但整行左移了一格——回查零条发现
    _stub(monkeypatch, '{"headers":["编号","高度H（mm）","宽度W（mm）","数量/片",'
                       '"面积/㎡","单价元/㎡","金额/元"],'
                       '"rows":[["7920","2415","1","19.1268","610.00","11667.35",""]]}', seen)
    path, said = export_content_as(_s(TEXT_PDF), fmt="xlsx", layout_key="contract")
    assert path
    # 2026-10-15：结果那句不再讲回查怎么干的活（needs_review 照旧恒真）
    assert "回查" not in said and "没查它落在哪一列哪一行" not in said

    from openpyxl import load_workbook

    wb = load_workbook(path)
    notes = [str(r[1]) for r in wb["说明"].iter_rows(min_row=2, values_only=True) if r and r[1]]
    joined = "\n".join(notes)
    # 2026-10-15：产物「说明」页也不再写回查怎么干的活（「要人核对之后才能采信：数字回查只查了…」删了）
    assert "要人核对之后才能采信" not in joined and "数字回查" not in joined
    assert "来源：" in joined
    # 铁律 5：发出去的产物里不许有星号这类记号
    assert "**" not in joined and "**" not in said


def test_layout_pins_the_headers_even_if_the_model_drifts(monkeypatch, tmp_path) -> None:
    """选了「加工承揽合同」版式，表头就以模板那一份为准——模型改了列名也摆正，并如实说一句。"""
    import bll.exports as ex
    from bll.formats.any_export import export_content_as

    (tmp_path / "exports").mkdir()
    monkeypatch.setattr(ex, "export_root", lambda: tmp_path / "exports")
    seen: dict = {}
    _stub(monkeypatch, '{"headers":["编号","高","宽"],"rows":[["A1","100","50"]]}', seen)
    path, said = export_content_as(_s(TEXT_PDF), fmt="xlsx", layout_key="contract")
    from openpyxl import load_workbook

    heads = [c.value for c in load_workbook(path)["内容"][1]]
    assert heads[:3] == ["编号", "高度H（mm）", "宽度W（mm）"]
    notes = "\n".join(str(r[1]) for r in load_workbook(path)["说明"].iter_rows(min_row=2, values_only=True)
                      if r and r[1])
    # 2026-10-15：「模型回的表头与版式不一样，已经按版式那一份摆正」不再说（讲模型怎么干的活）
    assert "模型回的表头" not in notes and "已经按版式那一份摆正" not in notes
    prompt = seen["calls"][-1]["messages"][0]["content"]
    assert "「高度H（mm）」" in prompt and "绝不算、绝不补、绝不编" in prompt


# ---------------------------------------------------------------- 顺带修掉的两条

def test_reregistering_an_export_fills_in_the_order(tmp_path) -> None:
    """产物在转换那一刻已登记过（没挂单）；再点「存进本单」要真把单号补上，不能只报一句。"""
    from bll.store import db as db_mod, stores

    db_path = str(tmp_path / "t.db")
    conn = db_mod.connect(db_path)
    try:
        f = tmp_path / "产物.xlsx"
        f.write_bytes(b"PK\x03\x04 fake")
        first = stores.register_export(conn, f, doc_kind="converted")
        assert first is not None
        again = stores.register_export(conn, f, order_id=7, doc_kind="converted")
        assert again == first
        row = conn.execute("SELECT order_id FROM files WHERE id = ?", (first,)).fetchone()
        assert row["order_id"] == 7, "第二次登记要把空着的单号补上"
    finally:
        conn.close()


def test_password_protected_pdf_says_so(tmp_path) -> None:
    """有打开口令的 PDF 别说成「可能已损坏」，也别把异常类名印给用户（铁律 6）。"""
    from bll.dwg.pdf_classify import classify_pdf

    broken = tmp_path / "坏的.pdf"
    broken.write_bytes(b"%PDF-1.4\nnot a real pdf body")
    kind = classify_pdf(broken)
    assert kind.error and "Error" not in kind.error and "Traceback" not in kind.error
    assert "损坏" in kind.error or "口令" in kind.error
