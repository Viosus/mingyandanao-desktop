"""框里几份图纸转 PDF：问一句分开转还是并成一份（2026-10-14 用户「放几份图纸转pdf的时候就问用户是分开转还是并成一份」）。

原先整理页这里没拦：几份 DWG / DXF 选「转 PDF」掉进 qwen 整理那条路，第二个框里的分页那一条（自动分页 / 按 A4 平铺…）
还被当成版式交了过去（写手册的人实测报的）。现在：
- 几份**都是**图纸：「确认转换」先弹一扇小窗（「分开转」「并成一份」「取消」），两种都走后台线程、能停、停了不出文件；
- 并成一份：按框里的顺序画进同一份 PDF，书签两层（每份图纸的名字 → 它的每一张小图）；
- 混着别的文件：照「一次只转一份」那句拦；
- bll 那一侧 `any_export.export_drawings_pdf` 给对话那一路用（主会话接）。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("ezdxf")
pytest.importorskip("reportlab")
pytest.importorskip("pypdfium2")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.probes_pages import wait_workers  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 样本

def _framed_dxf(path: Path, numbers: tuple) -> Path:
    """一张 DXF：模型空间里摆几个带「图号 / 图名 / 比例」属性的 A4 图框，每个框里画一条线（同 test_dwg_to_pdf 那份）。"""
    import ezdxf

    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_lwpolyline([(0, 0), (297, 0), (297, 210), (0, 210), (0, 0)])
    for tag in ("图号", "图名", "比例"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    msp = doc.modelspace()
    for i, no in enumerate(numbers):
        ins = msp.add_blockref("JGTK-A4", (i * 1485.0, 0), dxfattribs={"xscale": 5.0, "yscale": 5.0})
        ins.add_auto_attribs({"图号": no, "图名": "幕墙玻璃加工图", "比例": "1:5"})
        msp.add_line((i * 1485.0 + 100, 100), (i * 1485.0 + 900, 800))
    doc.saveas(str(path))
    return path


def _two_drawings(tmp_path: Path) -> list:
    return [_framed_dxf(tmp_path / "加工图.dxf", ("BLJG-101", "BLJG-102")),
            _framed_dxf(tmp_path / "编号图.dxf", ("BLJG-201", "BLJG-202", "BLJG-203"))]


def _toc(path) -> list:
    """(层级, 标题, 页序号)。"""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        out = []
        for b in pdf.get_toc():
            title = b.get_title() if hasattr(b, "get_title") else b.title
            page = b.get_dest().get_index() if hasattr(b, "get_dest") else b.page_index
            out.append((int(b.level), title, page))
        return out
    finally:
        pdf.close()


def _pages(path) -> int:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        return len(pdf)
    finally:
        pdf.close()


# ---------------------------------------------------------------- bll：export_drawings_pdf

def test_merge_draws_every_drawing_into_one_pdf_with_two_level_bookmarks(tmp_path) -> None:
    from bll.formats import any_export

    a, b = _two_drawings(tmp_path)
    paths, said = any_export.export_drawings_pdf([a, b], merge=True, names=["加工图.dwg", "编号图.dwg"],
                                                 out_path=tmp_path / "out" / "并起来.pdf")
    assert len(paths) == 1 and Path(paths[0]).is_file(), said
    assert _pages(paths[0]) == 5
    assert _toc(paths[0]) == [
        (0, "加工图.dwg", 0),
        (1, "1. BLJG-101 幕墙玻璃加工图", 0), (1, "2. BLJG-102 幕墙玻璃加工图", 1),
        (0, "编号图.dwg", 2),
        (1, "1. BLJG-201 幕墙玻璃加工图", 2), (1, "2. BLJG-202 幕墙玻璃加工图", 3),
        (1, "3. BLJG-203 幕墙玻璃加工图", 4),
    ]
    assert said.startswith("已把 2 份图纸并成一份 PDF：共 5 页")


def test_split_makes_one_pdf_per_drawing_named_after_the_shown_name(tmp_path, monkeypatch) -> None:
    import bll.formats.any_export as mod

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    a, b = _two_drawings(tmp_path)
    paths, said = mod.export_drawings_pdf([a, b], merge=False, names=["甲.dwg", "乙.dwg"])
    assert len(paths) == 2 and all(Path(p).is_file() for p in paths)
    assert [Path(p).name.split("_图纸_")[0] for p in paths] == ["甲", "乙"]
    assert [_pages(p) for p in paths] == [2, 3]
    assert said.startswith("已转成 2 份 PDF：")
    assert [t[0] for t in _toc(paths[0])] == [0, 0], "单份的书签照旧是一层"


def test_the_page_mode_applies_to_every_drawing(tmp_path, monkeypatch) -> None:
    """分页那一条对每一份都管用：选「整张图挤成一页」就每份一页。"""
    import bll.formats.any_export as mod

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    a, b = _two_drawings(tmp_path)
    paths, said = mod.export_drawings_pdf([a, b], merge=True, page_mode="whole")
    assert len(paths) == 1 and _pages(paths[0]) == 2, said
    assert [t[:2] for t in _toc(paths[0])] == [(0, "加工图.dxf"), (1, "1. 整张图"),
                                                (0, "编号图.dxf"), (1, "1. 整张图")]


def test_merge_refuses_when_one_drawing_cannot_be_read_and_names_it(tmp_path, monkeypatch) -> None:
    """几份并在一起最凶的失败是「少了一份而没人发现」：一份画不出来就整份不出，点名是哪一份。"""
    import bll.formats.any_export as mod

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    a, _b = _two_drawings(tmp_path)
    bad = tmp_path / "坏图.dxf"
    bad.write_text("0\nSECTION\n2\nENTITIES\n0\nLINE\n", encoding="utf-8")
    paths, said = mod.export_drawings_pdf([a, bad], merge=True, names=["加工图.dwg", "坏图.dwg"])
    assert paths == [] and "「坏图.dwg」没转出来" in said and "没有并成一份" in said
    assert not list((tmp_path / "exports").glob("*.pdf")), "没成就一个字节都不写"


def test_split_keeps_the_good_ones_and_names_the_bad_one(tmp_path, monkeypatch) -> None:
    import bll.formats.any_export as mod

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    a, _b = _two_drawings(tmp_path)
    bad = tmp_path / "坏图.dxf"
    bad.write_text("0\nSECTION\n2\nENTITIES\n0\nLINE\n", encoding="utf-8")
    paths, said = mod.export_drawings_pdf([a, bad], merge=False)
    assert len(paths) == 1 and Path(paths[0]).is_file()
    assert "没转出来的：坏图.dxf：" in said


def test_stopping_leaves_no_file_either_way(tmp_path, monkeypatch) -> None:
    """按了停止就一份都不留——分开转时已经出的那几份也删掉（半套和整套从外观上分不出缺了哪几份）。"""
    import bll.formats.any_export as mod
    from bll.dwg.to_pdf import STOPPED_NOTE

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    a, b = _two_drawings(tmp_path)
    def stop_after_first():
        # 第一份画完（落了盘）、第二份开头那一下按停止
        return len(list((tmp_path / "exports").glob("*.pdf"))) >= 1

    for merge in (False, True):
        paths, said = mod.export_drawings_pdf([a, b], merge=merge, should_stop=lambda: True)
        assert paths == [] and said == STOPPED_NOTE
        assert not list((tmp_path / "exports").glob("*.pdf"))
        if not merge:
            paths, said = mod.export_drawings_pdf([a, b], merge=False, should_stop=stop_after_first)
            assert paths == [] and said == STOPPED_NOTE
            assert not list((tmp_path / "exports").glob("*.pdf")), "已经出的那一份也要删掉"


def test_merge_respects_the_total_page_limit(tmp_path, monkeypatch) -> None:
    """页数上限管的是并起来的整份：超了拒绝、不截断。"""
    import bll.dwg.to_pdf as to_pdf
    import bll.formats.any_export as mod

    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    monkeypatch.setattr(to_pdf, "_limit", lambda name, fallback: 4 if name == "max_pages" else fallback)
    a, b = _two_drawings(tmp_path)
    paths, said = mod.export_drawings_pdf([a, b], merge=True)
    assert paths == [] and "超过上限 4 页" in said
    paths, said = mod.export_drawings_pdf([a, b], merge=False)
    assert len(paths) == 2, "分开转每份照单份的上限"


def test_products_are_registered_as_converted(tmp_path, monkeypatch) -> None:
    import bll.formats.any_export as mod

    seen = []
    monkeypatch.setattr(mod, "_out_dir", lambda: tmp_path / "exports")
    monkeypatch.setattr(mod, "_register", lambda conn, path: seen.append(str(path)))
    a, b = _two_drawings(tmp_path)
    paths, _said = mod.export_drawings_pdf([a, b], merge=False, conn=object())
    assert seen == paths
    seen.clear()
    paths, _said = mod.export_drawings_pdf([a, b], merge=True, conn=object())
    assert seen == paths and len(seen) == 1


# ---------------------------------------------------------------- 整理页

def _page(paths):
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    page.refresh()
    page.on_files_dropped([str(p) for p in paths])
    QCoreApplication.processEvents()
    page.choose_target("pdf")
    return page


class _FakeChoice:
    """顶替那扇小窗：exec 不真弹，`choice()` 回预先定好的那一种。"""

    pick = ""
    made = 0

    def __init__(self, parent, count):
        type(self).made += 1
        self.count = count

    def exec(self):                                                         # noqa: A003
        return 1 if type(self).pick else 0

    def choice(self):
        return type(self).pick

    def deleteLater(self):                                                  # noqa: N802
        pass


@every_row(("pick", "products"), (("split", 2), ("merge", 1)))
def test_the_page_asks_then_converts_in_the_background(tmp_path, monkeypatch, pick, products) -> None:
    import activity.format_activity as fa

    monkeypatch.setattr(fa, "_DrawingsPdfModeDialog", _FakeChoice)
    _FakeChoice.pick, _FakeChoice.made = pick, 0
    page = _page(_two_drawings(tmp_path))
    try:
        assert len(page._all_sources()) == 2                                 # noqa: SLF001
        assert page._convert_blocked("pdf") == ""                            # noqa: SLF001
        sent = []
        real = page._run_export                                              # noqa: SLF001
        monkeypatch.setattr(page, "_export_content", lambda *a, **k: sent.append("content"))

        def spy(fn, label, **kw):
            sent.append((fn, label, kw))
            return real(fn, label, **kw)

        monkeypatch.setattr(page, "_run_export", spy)
        page._exec_dialogs = True                                            # noqa: SLF001
        page._on_confirm()                                                   # noqa: SLF001
        assert _FakeChoice.made == 1 and "content" not in sent, "不许掉进模型那条路"
        fn, _label, kw = sent[0]
        assert fn is fa._drawings_pdf                                        # noqa: SLF001
        assert kw["merge"] == (pick == "merge") and kw["page_mode"] == "auto"
        assert kw["names"] == ["加工图.dxf", "编号图.dxf"]
        assert page._export_worker is not None, "走后台线程"                 # noqa: SLF001
        wait_workers(page, 60000)
        assert len(page._product_rows) == products                           # noqa: SLF001
        assert all(Path(r["src_path"]).is_file() for r in page._product_rows)  # noqa: SLF001
        assert all(r["doc_kind"] == "converted" for r in page._product_rows)  # noqa: SLF001
    finally:
        page.deleteLater()


def test_cancel_converts_nothing(tmp_path, monkeypatch) -> None:
    import activity.format_activity as fa

    monkeypatch.setattr(fa, "_DrawingsPdfModeDialog", _FakeChoice)
    _FakeChoice.pick, _FakeChoice.made = "", 0
    page = _page(_two_drawings(tmp_path))
    try:
        page._exec_dialogs = True                                            # noqa: SLF001
        page._on_confirm()                                                   # noqa: SLF001
        assert _FakeChoice.made == 1
        assert page._export_worker is None                                   # noqa: SLF001
        assert page._hint.text() == "取消了，没有转。"                       # noqa: SLF001
        assert page._product_rows == []                                      # noqa: SLF001
    finally:
        page.deleteLater()


def test_offscreen_does_not_pop_and_splits(tmp_path, monkeypatch) -> None:
    """离屏用例（`_exec_dialogs=False`）不真弹：按「分开转」走。"""
    page = _page(_two_drawings(tmp_path))
    try:
        assert page._ask_drawings_pdf_mode(2) == "split"                    # noqa: SLF001
    finally:
        page.deleteLater()


def test_mixed_with_other_files_is_blocked_with_the_one_at_a_time_reason(tmp_path, monkeypatch) -> None:
    """主文件是图纸、框里还混着别的文件：照「一次只转一份」那句拦，不许掉进模型那条路。"""
    from reportlab.pdfgen import canvas

    other = tmp_path / "合同.pdf"
    c = canvas.Canvas(str(other))
    c.drawString(60, 700, "CONTRACT 12345 ABCDEFG")
    c.showPage()
    c.save()
    drawing = _framed_dxf(tmp_path / "图.dxf", ("BLJG-101",))
    page = _page([other, drawing])
    try:
        assert page._sniff_of(page._source_path).kind == "drawing"            # noqa: SLF001
        assert page._convert_blocked("pdf") == "框里放着 2 份文件，这一条一次只转一份。"  # noqa: SLF001
        sent = []
        monkeypatch.setattr(page, "_export_content", lambda *a, **k: sent.append("content"))
        monkeypatch.setattr(page, "_run_export", lambda *a, **k: sent.append("run"))
        monkeypatch.setattr(page, "_convert_blocked", lambda _t: "")
        page._on_confirm()                                                   # noqa: SLF001
        assert sent == [] and "一次只转一份" in page._hint.text()            # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_rules_window_says_no_model_for_several_drawings(tmp_path) -> None:
    """「转换规则」小窗照 `_on_confirm` 的分路：几份图纸转 PDF 不经过模型、不带规则。"""
    from activity.format_activity import _NO_MODEL_SAID

    page = _page(_two_drawings(tmp_path))
    try:
        _title, ctx, said = page._rules_scope()                              # noqa: SLF001
        assert ctx is None and said == _NO_MODEL_SAID
    finally:
        page.deleteLater()


def test_the_choice_window_has_only_the_question_and_three_names() -> None:
    """铁律 12：窗上只写问题 + 几份，三颗键的名字就是做法；QDialog 不是 QMessageBox。"""
    from PySide6.QtWidgets import QDialog, QLabel, QPushButton

    from activity.format_activity import _DrawingsPdfModeDialog
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _pictograph_in      # noqa: PLC2701

    dlg = _DrawingsPdfModeDialog(None, 3)
    try:
        assert isinstance(dlg, QDialog)
        texts = [w.text() for w in dlg.findChildren(QLabel) if w.text()]
        assert texts == ["把这 3 份图纸转成 PDF：分开转，还是并成一份？"]
        assert [b.text() for b in dlg.findChildren(QPushButton)] == ["取消", "分开转", "并成一份"]
        assert runtime_offenders(dlg, "_DrawingsPdfModeDialog") == []
        assert _pictograph_in(" ".join(texts + [dlg.windowTitle()])) == ""
        dlg._merge.click()                                                   # noqa: SLF001
        assert dlg.choice() == "merge"
    finally:
        dlg.deleteLater()
    dlg = _DrawingsPdfModeDialog(None, 2)
    try:
        dlg._split.click()                                                   # noqa: SLF001
        assert dlg.choice() == "split"
        dlg.reject()
        assert dlg.choice() == ""
    finally:
        dlg.deleteLater()
    QCoreApplication.processEvents()
    time.sleep(0)


def test_the_win7_sweep_case_really_pops_the_choice_window() -> None:
    """`tools/win7_dialog_sweep.py` 那一条走真入口、真 exec 到、点了「并成一份」入口回 merge（这里在 PySide6 上跑一遍，
    Win7 那一关在 PySide2 上跑同一段）；跑完整理页的开关复位。"""
    from tools import win7_dialog_sweep as sweep

    page = _page([])
    try:
        before = page._exec_dialogs                                          # noqa: SLF001
        label, run = sweep.drawings_pdf_choice_case(page)
        assert "并成一份" in label
        run()
        assert page._exec_dialogs == before                                  # noqa: SLF001
    finally:
        page.deleteLater()
