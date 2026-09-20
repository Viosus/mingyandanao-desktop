"""核对跳转时在 PDF 上点亮出错处——**只是暂时的高亮，绝不改这份 PDF**。

2026-09-20 用户点名：「这个高亮不能修改 pdf，只能是暂时的高亮。」
走的是 Qt 自带的 `QPdfSearchModel`：匹配处由视图画成选中块，关掉窗口就没了。
**别改成往 PDF 里写注释**——那是在改人家的原始单据，而核对看的往往是客户回传的
签章件，改一下就说不清了（同 `custom_form` 那条「空白表上原有的字一个都不动」）。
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

_app = QApplication.instance() or QApplication([])

#: 有文字层的真合同（samples 是真实客户数据、不进 git，缺了就跳过那几条）
_REAL = ROOT / "samples" / "26.8.17金昌达合同带料钢均质夹胶.pdf"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_highlighting_never_touches_the_file(tmp_path) -> None:
    """**这条是用户点名的那一条**：开着高亮看一遍，文件字节必须一模一样。"""
    from ui.widgets.pdf_viewer import PdfPreviewDialog

    pdf = tmp_path / "一页.pdf"
    _minimal_pdf(pdf)
    before = _sha(pdf)
    dlg = PdfPreviewDialog(pdf, page=1, highlight="随便找点什么")
    dlg.wait_for_highlight(400)
    assert _sha(pdf) == before, "高亮把 PDF 改了——这正是用户点名不许的"


@pytest.mark.skipif(not _REAL.is_file(), reason="samples 里那份真合同不在（不进 git）")
def test_a_string_on_the_page_really_lights_up(tmp_path) -> None:
    """真合同上的合计金额要点得亮，且**说辞里写明没有改文件**。"""
    from ui.widgets.pdf_viewer import PdfPreviewDialog

    pdf = tmp_path / _REAL.name
    shutil.copy(_REAL, pdf)
    before = _sha(pdf)
    dlg = PdfPreviewDialog(pdf, page=1, highlight="93395.15")
    dlg.wait_for_highlight()
    assert dlg.hits >= 1, "页面上明摆着的合计金额没点亮"
    said = dlg.highlight_note()
    assert "点亮" in said and "没有改这份 PDF" in said
    assert _sha(pdf) == before


@pytest.mark.skipif(not _REAL.is_file(), reason="samples 里那份真合同不在（不进 git）")
def test_not_found_says_so_instead_of_pretending(tmp_path) -> None:
    """找不到不是错误，但**不许假装点亮过**（同本仓反复记的「假成功」那一族）。"""
    from ui.widgets.pdf_viewer import PdfPreviewDialog

    pdf = tmp_path / _REAL.name
    shutil.copy(_REAL, pdf)
    dlg = PdfPreviewDialog(pdf, page=1, highlight="这串字根本不在里面ZZZ")
    dlg.wait_for_highlight()
    assert dlg.hits == 0
    said = dlg.highlight_note()
    assert "没在这份 PDF 里找到" in said and "只停到了页" in said
    assert "点亮" not in said


def test_the_search_result_is_not_read_before_it_arrives(tmp_path) -> None:
    """**搜索是异步的**：`setSearchString` 之后当场 `count()` 恒为 0，
    连页面上明摆着的词也是 0（实测，它在工作线程里跑、结果靠排队的信号回来）。
    当场读那个 0 会变成一句「没在这份 PDF 里找到」的假话——所以 `hits` 由
    `countChanged` 更新，调用方在 exec() 之后（或 `wait_for_highlight` 之后）才问。
    """
    import inspect

    from ui.widgets import pdf_viewer

    src = inspect.getsource(pdf_viewer.PdfPreviewDialog._apply_highlight)  # noqa: SLF001
    assert "countChanged" in src, "不接信号就只能当场读，而当场读恒是 0"


def test_no_annotation_writing_api_is_used() -> None:
    """盯着别有人把它改成往 PDF 里写注释（那会改掉客户回传的签章件）。"""
    text = (ROOT / "ui" / "widgets" / "pdf_viewer.py").read_text(encoding="utf-8")
    for bad in ("addAnnot", "save(", "pypdf", "PdfWriter", "set_annot"):
        assert bad not in text, f"预览里出现了写文件的迹象：{bad}"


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

    row2 = {"where_text": "任务单 JX260801001.1", "source_file": str(pdf)}
    assert plan_for(row2).highlight == "JX260801001.1"

    # 出处里两样都没有：宁可空着，绝不拼一个出来
    row3 = {"where_text": "说不清在哪儿", "source_file": str(pdf)}
    assert plan_for(row3).highlight == ""
