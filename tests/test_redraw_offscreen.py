"""对内 / 对外绘图：整理页那两条、确认窗、读 → 等人确认 → 出图（2026-12-02 手画图转绘，2026-12-10 分两份）。离屏、零模型、零联网。

绘图标准用自造的中性夹具；「这家公司配了标准」靠把 `company.active` 换成交回那一份。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("ezdxf")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.dwg import redraw_review as rv  # noqa: E402
from bll.dwg.draw import company  # noqa: E402
from bll.formats import planner, redraw  # noqa: E402
from schemas.sketch import Num  # noqa: E402
from tests import draw_fixtures as fx  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])
STD = fx.standard()


@pytest.fixture
def with_standard(monkeypatch):
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())


def _png(tmp_path: Path, name: str = "草图.png") -> Path:
    from PIL import Image

    path = tmp_path / name
    Image.new("RGB", (320, 240), "white").save(path)
    return path


class _Sniff:
    def __init__(self, kind: str, zh: str = "图片") -> None:
        self.kind, self.zh, self.why = kind, zh, ""
        self.is_pdf = kind.startswith("pdf")
        self.is_image_like = kind in ("image", "pdf_scan", "pdf_scan_marked")


# ---------------------------------------------------------------- 判据：摆不摆、亮不亮、拦不拦

def test_the_option_shows_for_pictures_and_for_an_empty_box_and_lights_up_only_with_a_standard():
    def opts(box):
        return planner.options_for(box, "dxf")

    image = planner.Box(primary="草图.png", sniff=_Sniff("image"), kinds=("image",))
    assert opts(image)[0] == (planner.REDRAW, "对内绘图", False)
    assert opts(image)[1] == (planner.REDRAW_OUT, "对外绘图", False)
    assert [o[0] for o in opts(image)] == ["redraw", "redraw_out", "underlay", "sketch"]
    assert planner.pick_option(opts(image)) == "underlay"               # 没标准：灰着，缺省照旧是描图底
    image.draw_standards = frozenset({"in"})
    assert opts(image)[0] == (planner.REDRAW, "对内绘图", True) and planner.pick_option(opts(image)) == "redraw"
    assert opts(image)[1] == (planner.REDRAW_OUT, "对外绘图", False)    # 只配了对内：对外仍灰着
    image.draw_standards = frozenset({"in", "out"})
    assert opts(image)[1] == (planner.REDRAW_OUT, "对外绘图", True)

    empty = planner.Box(draw_standards=frozenset({"in", "out"}))
    assert opts(empty) == [(planner.REDRAW, "对内绘图", True), (planner.REDRAW_OUT, "对外绘图", True)]
    assert planner.convert_blocked(empty, "dxf", planner.REDRAW) == ""    # 空白起步
    assert planner.convert_blocked(empty, "dxf", planner.REDRAW_OUT) == ""
    assert planner.convert_blocked(planner.Box(), "dxf", planner.REDRAW) == planner.EMPTY_SAID
    assert planner.convert_blocked(planner.Box(notes="一句", draw_standards=frozenset({"in"})), "dxf", planner.REDRAW) == ""
    assert planner.convert_blocked(planner.Box(notes="一句"), "dxf", planner.REDRAW) == "框里只有临时信息，转不了 DXF。"
    assert planner.convert_blocked(planner.Box(notes="一句"), "dxf", planner.REDRAW_OUT) == "框里只有临时信息，转不了 DXF。"

    image.draw_standards = frozenset({"in"})
    assert planner.convert_blocked(image, "dxf", planner.REDRAW) == ""
    assert planner.convert_blocked(image, "dxf", planner.REDRAW_OUT) == planner.NO_OUT_STANDARD_SAID
    image.draw_standards = frozenset()
    assert planner.convert_blocked(image, "dxf", planner.REDRAW) == planner.NO_STANDARD_SAID
    sheet = planner.Box(primary="料单.xlsx", sniff=_Sniff("sheet", "Excel 表格"), kinds=("sheet",), table=True,
                        draw_standards=frozenset({"in"}))
    assert planner.REDRAW not in [o[0] for o in opts(sheet)]
    assert planner.REDRAW_OUT not in [o[0] for o in opts(sheet)]
    assert planner.route(image, "dxf", planner.REDRAW).kind == "dxf"
    assert planner.route(image, "dxf", planner.REDRAW_OUT).kind == "dxf"

    # 2026-12-10 输入扩到 PDF 图纸与 CAD 图纸
    pdf = planner.Box(primary="图.pdf", sniff=_Sniff("pdf_vector", "PDF 图纸"), kinds=("pdf_vector",),
                      draw_standards=frozenset({"in", "out"}))
    assert [o[0] for o in opts(pdf)] == ["redraw", "redraw_out", "pdf_scaled", "pdf_raw"]
    cad = planner.Box(primary="图.dwg", sniff=_Sniff("drawing", "CAD 图纸"), kinds=("drawing",),
                      draw_standards=frozenset({"in", "out"}))
    assert [o[0] for o in opts(cad)] == ["redraw", "redraw_out"]
    assert planner.convert_blocked(cad, "dxf", planner.REDRAW) == ""
    assert planner.convert_blocked(pdf, "dxf", planner.REDRAW_OUT) == ""


# ---------------------------------------------------------------- 读的那一半

def test_planning_needs_a_standard_and_a_blank_start_is_an_empty_sheet(monkeypatch):
    monkeypatch.setattr(company, "active", lambda **_k: None)
    plan = redraw.plan_redraw(None)
    assert not plan.ok and plan.note == redraw.NO_STANDARD_SAID and plan.which == "in"
    plan = redraw.plan_redraw(None, which="out")
    assert not plan.ok and plan.note == redraw.NO_OUT_STANDARD_SAID and plan.which == "out"
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    plan = redraw.plan_redraw(None)
    assert plan.ok and plan.kind == "redraw" and plan.image == b"" and plan.asks == []
    assert plan.spec.outline.width.v is None and plan.std["name"] == "测试用标准"
    assert plan.title == "对内绘图"
    assert redraw.plan_redraw(None, which="out").title == "对外绘图"


def test_planning_reads_the_picture_and_keeps_it_for_the_window(tmp_path, with_standard, monkeypatch):
    from bll.dwg import sketch_read

    seen = {}

    def fake(images, std, **kw):
        seen["images"], seen["std"] = images, std
        spec = fx.spec("光板")
        spec.outline.width = Num(v=1200, src="sketch", review=True, ref="n1")
        return sketch_read.SketchRead(spec=spec, ok=True, flags=["一条"])

    monkeypatch.setattr(sketch_read, "read_sketch", fake)
    said = []
    plan = redraw.plan_redraw(_png(tmp_path), name="客户草图.png", progress=said.append)
    assert plan.ok and plan.image[:4] == b"\x89PNG" and plan.name == "客户草图.png" and plan.flags == ["一条"]
    assert len(seen["images"]) == 1 and seen["std"]["name"] == "测试用标准" and said == [redraw.READING_SAID]
    assert rv.pending(plan.spec) == 1

    # 没读成不挡路：一张空表、那一句原因带进确认窗
    monkeypatch.setattr(sketch_read, "read_sketch",
                        lambda images, std, **kw: sketch_read.SketchRead(spec=rv.blank(), said="没认出图上的尺寸。"))
    plan = redraw.plan_redraw(_png(tmp_path), name="x.png")
    assert plan.ok and plan.note == "没认出图上的尺寸。" and plan.spec.outline.width.v is None
    # 按了停止：这一条作废
    monkeypatch.setattr(sketch_read, "read_sketch",
                        lambda images, std, **kw: sketch_read.SketchRead(spec=rv.blank(), stopped=True))
    plan = redraw.plan_redraw(_png(tmp_path))
    assert not plan.ok and plan.note == redraw.STOPPED_SAID


def test_a_cad_drawing_is_rasterized_per_page_and_the_first_page_is_read(tmp_path, with_standard, monkeypatch):
    from bll.dwg import sketch_read

    p1 = _png(tmp_path, "p1.png")
    p2 = _png(tmp_path, "p2.png")
    monkeypatch.setattr("bll.formats.sniff.sniff", lambda p: _Sniff("drawing", "CAD 图纸"))
    monkeypatch.setattr("bll.formats.redraw._drawing_pages",
                        lambda src, **kw: ([{"title": "甲", "png": p1.read_bytes()},
                                            {"title": "乙", "png": p2.read_bytes()}], ""))
    seen = {}

    def fake(images, std, **kw):
        seen["images"] = images
        spec = fx.spec("光板")
        spec.outline.width = Num(v=1000, src="sketch", review=True, ref="n1")
        return sketch_read.SketchRead(spec=spec, ok=True)

    monkeypatch.setattr(sketch_read, "read_sketch", fake)
    plan = redraw.plan_redraw(tmp_path / "图.dwg", name="图.dwg")
    assert plan.ok and len(plan.pages) == 2
    assert plan.pages[0]["title"] == "甲" and plan.pages[1]["title"] == "乙"
    assert plan.image == p1.read_bytes() and seen["images"][0] == p1.read_bytes()


def test_a_multi_page_plan_lists_the_pages_and_rereads_on_switch(tmp_path, with_standard, monkeypatch):
    """多张图（2026-12-10）：CAD 图纸每一页都摆出来，换一页就重读那一页的数、参数表整个重摆。"""
    from bll.dwg import sketch_read
    from ui.widgets.redraw_dialog import RedrawDialog

    monkeypatch.setattr("activity.upload_tasks.SYNC", True)      # 换页重读当场跑完，不另起线程
    p1 = _png(tmp_path, "p1.png")
    p2 = _png(tmp_path, "p2.png")
    pages = [{"title": "甲", "png": p1.read_bytes()}, {"title": "乙", "png": p2.read_bytes()}]
    calls = []

    def fake(images, std, **kw):
        calls.append(images)
        spec = fx.spec("光板")
        spec.outline.width = Num(v=1000 + 100 * len(calls), src="sketch", review=True, ref="n1")
        return sketch_read.SketchRead(spec=spec, ok=True)

    monkeypatch.setattr(sketch_read, "read_sketch", fake)
    spec = fx.spec("光板")
    dlg = RedrawDialog(spec, fx.standard(), pages=pages)
    try:
        assert dlg._page_box is not None and dlg._page_box.count() == 2          # noqa: SLF001
        assert dlg._page_box.itemText(0) == "第 1 / 2 页 · 甲" and dlg._page_box.itemText(1) == "第 2 / 2 页 · 乙"   # noqa: SLF001
        dlg._page_box.setCurrentIndex(1)                                         # noqa: SLF001
        dlg._page_box.activated.emit(1)                                          # noqa: SLF001
        assert len(calls) == 1 and calls[0][0] == p2.read_bytes()                # 只重读换过去那一页
        assert dlg._edits["outline.width"].text() == "1100"                      # noqa: SLF001 - 新页的数重摆了
        assert dlg._items["outline.width"].text(3) == "待核"                      # noqa: SLF001
        dlg._items["outline.width"].setCheckState(3, Qt.CheckState.Checked)       # noqa: SLF001
        assert dlg.spec().outline.width.v == 1100
    finally:
        dlg.deleteLater()


def test_cad_pieces_keep_their_own_numbers_when_switching_and_all_come_back(monkeypatch):
    """客户 CAD 上直接读的几片（2026-12-12）：每一页带着自己那一片的参数，换页不重读、改过的留着，「出图」交回每一片。"""
    from bll.dwg import sketch_read
    from ui.widgets.redraw_dialog import RedrawDialog

    monkeypatch.setattr(sketch_read, "read_sketch", lambda *a, **k: pytest.fail("CAD 读出来的片换页不该再读图"))
    one, two = fx.spec("光板"), fx.spec("光板")
    one.outline.width.v, two.outline.width.v = 1500, 2500
    pages = [{"title": "BL-01", "png": b"", "spec": one}, {"title": "BL-02", "png": b"", "spec": two}]
    out = fx.standard()
    dlg = RedrawDialog(one, fx.standard(), pages=pages, std_out=out)
    try:
        assert dlg._std_preview is out                                        # noqa: SLF001 - 预览照公共格式那一份
        dlg._edits["outline.height"].setText("1777")                          # noqa: SLF001
        dlg._on_edit("outline.height", dlg._edits["outline.height"])          # noqa: SLF001
        dlg._page_box.setCurrentIndex(1)                                      # noqa: SLF001
        dlg._page_box.activated.emit(1)                                       # noqa: SLF001
        assert dlg._edits["outline.width"].text() == "2500"                   # noqa: SLF001 - 第二片照它自己的
        got = dlg.specs()
        assert [t for t, _s in got] == ["BL-01", "BL-02"]
        assert got[0][1].outline.height.v == 1777 and got[0][1].outline.width.v == 1500
        assert got[1][1].outline.width.v == 2500
        assert pages[0]["spec"].outline.height.v != 1777, "交进来的那一份不被窗里的改动改掉"
    finally:
        dlg.deleteLater()


def test_rendering_writes_a_checked_dxf_named_after_the_source(tmp_path, with_standard):
    plan = redraw.RedrawPlan(spec=fx.spec("四角孔"), std=fx.standard(), name="客户草图.png")
    path, said = redraw.render_redraw(plan, plan.spec, out_path=tmp_path / "出图.dxf")
    assert Path(path).is_file() and said == "已画成 DXF：出图.dxf。"
    assert redraw.file_stem("客户草图.png").startswith("客户草图_转绘_")
    assert redraw.file_stem("").startswith("对内绘图_")
    assert redraw.file_stem("客户草图.png", which="out").startswith("客户草图_对外_")
    assert redraw.file_stem("", which="out").startswith("对外绘图_")
    bad = fx.spec("四角孔")
    bad.outline.width.v = None
    assert redraw.render_redraw(plan, bad, out_path=tmp_path / "不出.dxf") == ("", "宽未提供。")
    assert not (tmp_path / "不出.dxf").exists()


# ---------------------------------------------------------------- 确认窗

def _dialog(spec, **kw):
    from ui.widgets.redraw_dialog import RedrawDialog

    dlg = RedrawDialog(spec, STD, **kw)
    dlg.resize(1200, 720)
    dlg.show()
    QCoreApplication.processEvents()
    return dlg


def _type(dlg, path: str, text: str) -> None:
    edit = dlg._edits[path]                                                 # noqa: SLF001
    edit.setText(text)
    edit.editingFinished.emit()


def _settle(dlg) -> None:
    dlg._timer.stop()                                                       # noqa: SLF001
    dlg._refresh()                                                          # noqa: SLF001
    QCoreApplication.processEvents()


def test_the_window_draws_what_is_typed_and_says_what_is_missing():
    dlg = _dialog(rv.blank())
    try:
        assert dlg._viewer is None, "空白起步没有原图那一栏"                # noqa: SLF001
        assert dlg._result.text() == "宽未提供。" and not dlg._preview.has_picture()   # noqa: SLF001
        assert dlg._edits["outline.width"].placeholderText() == "未提供"     # noqa: SLF001
        _type(dlg, "outline.width", "1200")
        _type(dlg, "outline.height", "一米")
        assert dlg._result.text() == "「一米」不是一个数。"                  # noqa: SLF001
        assert dlg._edits["outline.height"].text() == ""                    # noqa: SLF001
        _type(dlg, "outline.height", "2000")
        _settle(dlg)
        assert dlg._result.text() == "" and dlg._preview.has_picture()      # noqa: SLF001
        assert dlg._items["outline.width"].text(2) == "人填的"              # noqa: SLF001

        dlg.findChild(QPushButton, "redrawAdd_holes").click()
        QCoreApplication.processEvents()
        assert "holes[0].dia" in dlg._edits                                 # noqa: SLF001
        _settle(dlg)
        assert dlg._result.text().startswith("第 1 个孔") and not dlg._preview.has_picture()   # noqa: SLF001
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 0, "画不了的时候点「出图」不关窗"
        dlg._tree.setCurrentItem(dlg._items["holes[0].dia"])                # noqa: SLF001
        assert dlg.findChild(QPushButton, "redrawDrop").isEnabled()
        dlg.findChild(QPushButton, "redrawDrop").click()
        _settle(dlg)
        assert dlg.spec().holes == [] and dlg._preview.has_picture()        # noqa: SLF001
        dlg._tree.setCurrentItem(dlg._items["outline.width"])               # noqa: SLF001
        assert not dlg.findChild(QPushButton, "redrawDrop").isEnabled(), "外形那一组删不得"
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 1 and dlg.spec().outline.width.v == 1200
    finally:
        dlg.deleteLater()


def test_numbers_read_from_the_sketch_must_be_ticked_before_the_drawing_goes_out(tmp_path):
    spec = fx.spec("四角孔")
    spec.outline.width = Num(v=1200, src="sketch", review=True)
    spec.holes[0].dia = Num(v=36, src="sketch", review=True)
    spec.holes[1].dia = Num(v=36, src="sketch", review=True)
    dlg = _dialog(spec, image=_png(tmp_path).read_bytes(), note="")
    try:
        assert dlg._viewer is not None and dlg._viewer.has_image()          # noqa: SLF001
        assert dlg._result.text() == "还有 3 格待核。"                      # noqa: SLF001
        row = dlg._items["outline.width"]                                   # noqa: SLF001
        assert row.text(2) == "图上写的" and row.text(3) == "待核"
        assert dlg._items["holes[0]"].text(3) == "待核", "组头也摆着"       # noqa: SLF001
        dlg.findChild(QPushButton, "redrawOk").click()
        assert dlg.result() == 0

        row.setCheckState(3, Qt.CheckState.Checked)                         # 勾一行
        _settle(dlg)
        assert dlg._result.text() == "还有 2 格待核。" and dlg._items["outline.width"].text(3) == ""   # noqa: SLF001
        _type(dlg, "holes[0].dia", "38")                                    # 改过的那一格自己就清了
        _settle(dlg)
        assert dlg._items["holes[0]"].text(3) == ""                         # noqa: SLF001
        dlg._items["holes[1]"].setCheckState(3, Qt.CheckState.Checked)      # 勾组头清一整组  # noqa: SLF001
        _settle(dlg)
        assert dlg._result.text() == ""                                     # noqa: SLF001
        dlg.findChild(QPushButton, "redrawOk").click()
        got = dlg.spec()
        assert dlg.result() == 1 and got.holes[0].dia.v == 38 and rv.pending(got) == 0
    finally:
        dlg.deleteLater()


def test_switching_a_choice_rebuilds_the_rows_under_it():
    from PySide6.QtWidgets import QComboBox

    dlg = _dialog(fx.spec("四角孔"))
    try:
        combo = dlg._tree.itemWidget(dlg._items["holes[0].shape"], 1)       # noqa: SLF001
        assert isinstance(combo, QComboBox)
        combo.setCurrentIndex(combo.findData("rect"))
        combo.activated.emit(combo.currentIndex())
        QCoreApplication.processEvents()
        assert "holes[0].w" in dlg._edits and "holes[0].dia" not in dlg._edits   # noqa: SLF001
        basis = dlg._tree.itemWidget(dlg._items["holes[0].at[0].dist"], 0)  # noqa: SLF001
        assert basis.currentText() == "离左边"
        basis.setCurrentIndex(basis.findData("R"))
        basis.activated.emit(basis.currentIndex())
        QCoreApplication.processEvents()
        assert dlg.spec().holes[0].at[0].to == "R"
    finally:
        dlg.deleteLater()


# ---------------------------------------------------------------- 整理页

def _page(paths=(), option=planner.REDRAW):
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    page.show()                     # 人就在这一页上：等人确认的那一条当场弹窗（不在眼前就停在队里「待确认」）
    page.refresh()
    if paths:
        page.on_files_dropped([str(p) for p in paths])
        QCoreApplication.processEvents()
    page.choose_target("dxf", option)
    return page


class _FakeDialog:
    """顶替确认窗：不真弹，`spec()` 交回预先定好的那一份；`accept=False` = 人点了取消。"""

    answer = None
    accept = True
    seen: list = []

    def __init__(self, spec, std, parent=None, *, image=b"", note="", title="", pages=None, std_out=None):
        type(self).seen.append({"spec": spec, "std": std, "image": image, "note": note, "title": title,
                                "pages": pages, "std_out": std_out})

    def exec(self):                                                         # noqa: A003
        return 1 if type(self).accept else 0

    def spec(self):
        return type(self).answer

    def specs(self):
        return []

    def deleteLater(self):                                                  # noqa: N802
        pass


def test_a_blank_start_goes_through_the_window_and_lands_a_dxf(tmp_path, with_standard, monkeypatch):
    import ui.widgets.redraw_dialog as dialog_mod
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(dialog_mod, "RedrawDialog", _FakeDialog)
    _FakeDialog.answer, _FakeDialog.accept, _FakeDialog.seen = fx.spec("四角孔"), True, []
    page = _page()
    try:
        assert page._current_option() == planner.REDRAW                     # noqa: SLF001
        assert page._convert_blocked("dxf") == ""                           # noqa: SLF001
        page._exec_dialogs = True                                           # noqa: SLF001
        page._on_confirm()                                                  # noqa: SLF001
        wait_workers(page, 30000)
        QCoreApplication.processEvents()
        assert len(_FakeDialog.seen) == 1 and _FakeDialog.seen[0]["image"] == b""
        assert _FakeDialog.seen[0]["title"] == "对内绘图"
        assert _FakeDialog.seen[0]["spec"].outline.width.v is None, "空白起步交进窗的是一张空表"
        rows = page._product_rows                                           # noqa: SLF001
        assert len(rows) == 1 and rows[0]["src_path"].endswith(".dxf") and Path(rows[0]["src_path"]).is_file()
        assert rows[0]["doc_kind"] == "export"
        assert page._hint.text().startswith("已画成 DXF：对内绘图_")         # noqa: SLF001
    finally:
        page.deleteLater()


def test_outward_drawing_uses_its_own_standard_and_names_the_file(tmp_path, with_standard, monkeypatch):
    import ui.widgets.redraw_dialog as dialog_mod
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(dialog_mod, "RedrawDialog", _FakeDialog)
    _FakeDialog.answer, _FakeDialog.accept, _FakeDialog.seen = fx.spec("四角孔"), True, []
    page = _page(option=planner.REDRAW_OUT)
    try:
        assert page._current_option() == planner.REDRAW_OUT                 # noqa: SLF001
        page._exec_dialogs = True                                           # noqa: SLF001
        page._on_confirm()                                                  # noqa: SLF001
        wait_workers(page, 30000)
        QCoreApplication.processEvents()
        assert len(_FakeDialog.seen) == 1 and _FakeDialog.seen[0]["title"] == "对外绘图"
        rows = page._product_rows                                           # noqa: SLF001
        assert len(rows) == 1 and rows[0]["src_path"].endswith(".dxf") and Path(rows[0]["src_path"]).is_file()
        assert Path(rows[0]["src_path"]).name.startswith("对外绘图_")
        assert page._hint.text().startswith("已画成 DXF：对外绘图_")         # noqa: SLF001
    finally:
        page.deleteLater()


def test_confirming_redraw_works_even_when_the_option_was_never_touched(tmp_path, with_standard, monkeypatch):
    """2026-12-10 实机撞出来的修：人改了「转成什么格式」、没动过第二个框（`_option_wanted` 从没被写过）就点
    「确认转换」，出口只认眼下选着的那一条（`_current_option`），不再崩 AttributeError。"""
    import ui.widgets.redraw_dialog as dialog_mod
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(dialog_mod, "RedrawDialog", _FakeDialog)
    _FakeDialog.answer, _FakeDialog.accept, _FakeDialog.seen = fx.spec("四角孔"), True, []
    page = _page([_png(tmp_path)], option=planner.REDRAW)
    try:
        assert page._current_option() == planner.REDRAW                     # noqa: SLF001
        del page._option_wanted                                             # noqa: SLF001 - 真用户那一路从没写过它
        page._exec_dialogs = True                                           # noqa: SLF001
        page._on_confirm()                                                  # noqa: SLF001
        wait_workers(page, 30000)
        QCoreApplication.processEvents()
        assert len(_FakeDialog.seen) == 1 and _FakeDialog.seen[0]["title"] == "对内绘图"
        assert _FakeDialog.seen[0]["std_out"] is not None, "对内绘图的手画图一并出公共格式那一份"
        names = sorted(Path(r["src_path"]).name for r in page._product_rows)  # noqa: SLF001
        assert len(names) == 2 and names[0].startswith("草图_对外_") and names[1].startswith("草图_转绘_")
    finally:
        page.deleteLater()


def test_cancelling_the_window_writes_nothing(tmp_path, with_standard, monkeypatch):
    import ui.widgets.redraw_dialog as dialog_mod
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(dialog_mod, "RedrawDialog", _FakeDialog)
    _FakeDialog.answer, _FakeDialog.accept, _FakeDialog.seen = fx.spec("四角孔"), False, []
    page = _page()
    try:
        page._exec_dialogs = True                                           # noqa: SLF001
        page._on_confirm()                                                  # noqa: SLF001
        wait_workers(page, 30000)
        QCoreApplication.processEvents()
        assert page._product_rows == [] and page._hint.text() == redraw.CANCELLED_SAID   # noqa: SLF001
        assert not list(tmp_path.glob("*.dxf"))
    finally:
        page.deleteLater()


def test_a_picture_is_read_first_and_unreviewed_numbers_never_draw_without_the_window(tmp_path, with_standard,
                                                                                    monkeypatch):
    from bll import exports
    from bll.dwg import sketch_read

    def fake(images, std, **kw):
        spec = fx.spec("四角孔")
        spec.outline.width = Num(v=1200, src="sketch", review=True, ref="n1")
        return sketch_read.SketchRead(spec=spec, ok=True)

    monkeypatch.setattr(sketch_read, "read_sketch", fake)
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    page = _page([_png(tmp_path)])
    try:
        assert page._current_option() == planner.REDRAW                     # noqa: SLF001
        page._on_confirm()                                                  # noqa: SLF001  离屏：不弹窗
        wait_workers(page, 30000)
        QCoreApplication.processEvents()
        assert page._product_rows == [] and page._hint.text() == "还有 1 格待核。"   # noqa: SLF001
        assert not list(tmp_path.glob("*.dxf"))
    finally:
        page.deleteLater()


def test_without_a_standard_the_option_is_grey_and_nothing_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(company, "active", lambda **_k: None)
    page = _page([_png(tmp_path)], option="")
    try:
        assert page._current_option() == "underlay", "灰着的那一条不当缺省"   # noqa: SLF001
        box = page._plan_box()                                              # noqa: SLF001
        assert (planner.REDRAW, "对内绘图", False) in planner.options_for(box, "dxf")
        assert (planner.REDRAW_OUT, "对外绘图", False) in planner.options_for(box, "dxf")
        # 硬点名这一条（明言AI、首页交接那条路）：拦下、说原因，一条活都不起
        page.choose_target("dxf", planner.REDRAW)
        if page._current_option() == planner.REDRAW:                        # noqa: SLF001
            assert page._convert_blocked("dxf") == planner.NO_STANDARD_SAID   # noqa: SLF001
            page._on_confirm()                                              # noqa: SLF001
            assert page._jobs == [] and page._hint.text() == planner.NO_STANDARD_SAID   # noqa: SLF001
    finally:
        page.deleteLater()
    empty = _page()
    try:
        assert empty._convert_blocked("dxf") == planner.EMPTY_SAID          # noqa: SLF001
    finally:
        empty.deleteLater()
