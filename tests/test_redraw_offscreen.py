"""手画图转绘：整理页那一条、确认窗、读 → 等人确认 → 出图（2026-12-02）。离屏、零模型、零联网。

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
    assert opts(image)[0] == (planner.REDRAW, "手画图转绘", False)
    assert [o[0] for o in opts(image)] == ["redraw", "underlay", "sketch"]
    assert planner.pick_option(opts(image)) == "underlay"               # 没标准：灰着，缺省照旧是描图底
    image.draw_standard = True
    assert opts(image)[0] == (planner.REDRAW, "手画图转绘", True) and planner.pick_option(opts(image)) == "redraw"

    empty = planner.Box(draw_standard=True)
    assert opts(empty) == [(planner.REDRAW, "手画图转绘", True)]
    assert planner.convert_blocked(empty, "dxf", planner.REDRAW) == ""    # 空白起步
    assert planner.convert_blocked(planner.Box(), "dxf", planner.REDRAW) == planner.EMPTY_SAID
    assert planner.convert_blocked(planner.Box(notes="一句", draw_standard=True), "dxf", planner.REDRAW) == ""
    assert planner.convert_blocked(planner.Box(notes="一句"), "dxf", planner.REDRAW) == "框里只有临时信息，转不了 DXF。"

    assert planner.convert_blocked(image, "dxf", planner.REDRAW) == ""
    image.draw_standard = False
    assert planner.convert_blocked(image, "dxf", planner.REDRAW) == planner.NO_STANDARD_SAID
    sheet = planner.Box(primary="料单.xlsx", sniff=_Sniff("sheet", "Excel 表格"), kinds=("sheet",), table=True,
                        draw_standard=True)
    assert planner.REDRAW not in [o[0] for o in opts(sheet)]
    assert planner.route(image, "dxf", planner.REDRAW).kind == "dxf"


# ---------------------------------------------------------------- 读的那一半

def test_planning_needs_a_standard_and_a_blank_start_is_an_empty_sheet(monkeypatch):
    monkeypatch.setattr(company, "active", lambda **_k: None)
    plan = redraw.plan_redraw(None)
    assert not plan.ok and plan.note == redraw.NO_STANDARD_SAID
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    plan = redraw.plan_redraw(None)
    assert plan.ok and plan.kind == "redraw" and plan.image == b"" and plan.asks == []
    assert plan.spec.outline.width.v is None and plan.std["name"] == "测试用标准"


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


def test_rendering_writes_a_checked_dxf_named_after_the_source(tmp_path, with_standard):
    plan = redraw.RedrawPlan(spec=fx.spec("四角孔"), std=fx.standard(), name="客户草图.png")
    path, said = redraw.render_redraw(plan, plan.spec, out_path=tmp_path / "出图.dxf")
    assert Path(path).is_file() and said == "已画成 DXF：出图.dxf。"
    assert redraw.file_stem("客户草图.png").startswith("客户草图_转绘_") and redraw.file_stem("").startswith("手画图转绘_")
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

    def __init__(self, spec, std, parent=None, *, image=b"", note=""):
        type(self).seen.append({"spec": spec, "std": std, "image": image, "note": note})

    def exec(self):                                                         # noqa: A003
        return 1 if type(self).accept else 0

    def spec(self):
        return type(self).answer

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
        assert _FakeDialog.seen[0]["spec"].outline.width.v is None, "空白起步交进窗的是一张空表"
        rows = page._product_rows                                           # noqa: SLF001
        assert len(rows) == 1 and rows[0]["src_path"].endswith(".dxf") and Path(rows[0]["src_path"]).is_file()
        assert rows[0]["doc_kind"] == "export"
        assert page._hint.text().startswith("已画成 DXF：手画图转绘_")       # noqa: SLF001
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
        assert (planner.REDRAW, "手画图转绘", False) in planner.options_for(box, "dxf")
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
