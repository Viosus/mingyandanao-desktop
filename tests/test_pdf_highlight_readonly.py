"""核对跳转时在 PDF 上点亮出错处——**只是暂时的高亮，绝不改这份 PDF**。

2026-09-20 用户点名：「这个高亮不能修改 pdf，只能是暂时的高亮。」
2026-10-12 起不走 QtPdf：pdfium（`bll/formats/pdf_render`）把那串字找成矩形，画在 `ui/widgets/doc_viewer`
的视图上，关掉窗口就没了。**别改成往 PDF 里写注释**——那是在改人家的原始单据，而核对看的往往是客户回传的
签章件，改一下就说不清了（同 `custom_form` 那条「空白表上原有的字一个都不动」）。
四份文件（预览窗、查看器、渲染器、2026-12-16 的右半屏预览窗）全文扫禁词，预览前后 sha256 相同。
2026-12-16 起各处 PDF 预览进右半屏那扇不模态的预览窗（`ui/widgets/half_preview.py`），那扇最大化的 `PdfPreviewDialog` 删了。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_orders_workbench_offscreen import _minimal_pdf  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

#: 有文字层的真合同（samples 是真实客户数据、不进 git，缺了就跳过那几条）
_REAL = ROOT / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf"

#: 预览窗与查看器里一个字都不许出现的（含注释）：往 PDF 里写注释、存盘、拿 pypdf 改文件
_VIEWER_BANS = ("addAnnot", "save(", "pypdf", "PdfWriter", "set_annot")
#: 渲染器合法地 import pypdfium2，禁的是存盘与改角度那几个名字
_RENDER_BANS = ("save", "set_rotation", "set_annot", "FPDF_SaveAsCopy", "PdfWriter")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pdf_window(pdf, *, page=None, highlight: str = ""):
    """装着一份 PDF 的半屏预览窗（各处 PDF 预览进的就是它）；`done(0)` 照老用例的说法收窗。"""
    from ui.widgets import half_preview

    half_preview.close_all()
    win = half_preview.preview_window(None)
    win.show_pdf(pdf, page=page, highlight=highlight)
    win.done = lambda _r: win.close()
    return win


def test_highlighting_never_touches_the_file(tmp_path) -> None:
    """**这条是用户点名的那一条**：开着高亮看一遍，文件字节必须一模一样。"""
    pdf = tmp_path / "一页.pdf"
    _minimal_pdf(pdf)
    before = _sha(pdf)
    dlg = _pdf_window(pdf, page=1, highlight="随便找点什么")
    try:
        dlg.wait_for_highlight(2000)
        assert _sha(pdf) == before, "高亮把 PDF 改了——这正是用户点名不许的"
    finally:
        dlg.done(0)


@pytest.mark.skipif(not _REAL.is_file(), reason="samples 里那份真合同不在（不进 git）")
def test_a_string_on_the_page_really_lights_up(tmp_path) -> None:
    """真合同上的合计金额要点得亮，文件一个字节不动（2026-10-15 起说辞里不再写「没有改这份 PDF」：界面上不留提醒）。"""
    pdf = tmp_path / _REAL.name
    shutil.copy(_REAL, pdf)
    before = _sha(pdf)
    dlg = _pdf_window(pdf, page=1, highlight="93395.15")
    try:
        dlg.wait_for_highlight(5000)
        assert dlg.hits >= 1, "页面上明摆着的合计金额没点亮"
        said = dlg.highlight_note()
        assert "点亮" in said and "没有改这份 PDF" not in said
        assert _sha(pdf) == before
    finally:
        dlg.done(0)


@pytest.mark.skipif(not _REAL.is_file(), reason="samples 里那份真合同不在（不进 git）")
def test_not_found_says_so_instead_of_pretending(tmp_path) -> None:
    """找不到不是错误，但**不许假装点亮过**（同本仓反复记的「假成功」那一族）。"""
    pdf = tmp_path / _REAL.name
    shutil.copy(_REAL, pdf)
    dlg = _pdf_window(pdf, page=1, highlight="这串字根本不在里面ZZZ")
    try:
        dlg.wait_for_highlight(5000)
        assert dlg.hits == 0
        said = dlg.highlight_note()
        assert "没在这份 PDF 里找到" in said and "只停到了页" in said
        assert "点亮" not in said
    finally:
        dlg.done(0)


def test_the_hit_count_is_only_trusted_after_the_search_finished(tmp_path) -> None:
    """**找字在线程里跑**：窗刚建出来那一刻 `hits` 恒为 0，连页面上明摆着的词也是 0。
    当场读那个 0 会变成一句「没在这份 PDF 里找到」的假话——所以调用方在 exec() 之后
    （或 `wait_for_highlight` 之后）才问；没找完之前 `highlight_note()` 只说「还没找完」。"""
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "一页.pdf"
    c = canvas.Canvas(str(pdf))
    for k in range(40):
        c.drawString(72, 780 - 18 * k, "BL-503 1654 x 2200")
    c.showPage()
    c.save()
    dlg = _pdf_window(pdf, page=1, highlight="BL-503")
    try:
        if not dlg.viewer.highlight_done():
            assert "还没找完" in dlg.highlight_note() and "点亮" not in dlg.highlight_note()
        assert dlg.wait_for_highlight(5000) == 40
        assert dlg.viewer.highlight_done() and dlg.hits == 40
        assert "点亮" in dlg.highlight_note()
    finally:
        dlg.done(0)


@every_row("rel", ["ui/widgets/pdf_viewer.py", "ui/widgets/doc_viewer.py", "ui/widgets/half_preview.py"])
def test_no_annotation_writing_api_is_used(rel: str) -> None:
    """盯着别有人把它改成往 PDF 里写注释（那会改掉客户回传的签章件）。查看器同样一份禁词。"""
    text = (ROOT / rel).read_text(encoding="utf-8")
    for bad in _VIEWER_BANS:
        assert bad not in text, f"{rel} 里出现了写文件的迹象：{bad}"


def test_the_renderer_only_reads() -> None:
    text = (ROOT / "bll" / "formats" / "pdf_render.py").read_text(encoding="utf-8")
    for bad in _RENDER_BANS:
        assert bad not in text, f"渲染器里出现了写文件的迹象：{bad}"


def test_locate_picks_what_to_light_up_without_guessing(tmp_path) -> None:
    """点亮哪一串由出处原文说了算：优先玻璃编号（页面上逐片印着、最好找），
    没有就退回单号。**两样都取自原文，不拼不猜**——算不出就给空，
    预览那边会如实说「只停到了页」（铁律 3）。"""
    from bll.check.locate import plan_for

    pdf = tmp_path / "任务单.pdf"
    _minimal_pdf(pdf)
    row = {"where_text": "任务单 JX260801001.1/玻璃编号 BL-503", "source_file": str(pdf)}
    plan = plan_for(row)
    assert plan.kind == "pdf"
    assert plan.highlight == "BL-503"

    # 2026-10-23 只用订单号：任务单那一类点亮订单号（老行里写的 JX….1 也照订单号点亮）
    row2 = {"where_text": "任务单 JX260801001.1", "source_file": str(pdf)}
    assert plan_for(row2).highlight == "JX260801001"
    row2b = {"where_text": "生产任务单 JX260801001（第 1 页）", "source_file": str(pdf)}
    assert plan_for(row2b).highlight == "JX260801001"

    # 出处里两样都没有：宁可空着，绝不拼一个出来
    row3 = {"where_text": "说不清在哪儿", "source_file": str(pdf)}
    assert plan_for(row3).highlight == ""
