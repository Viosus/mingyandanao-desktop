"""PDF 方向确认窗逐页转（2026-10-14 用户：「pdf要求用户的旋转的时候要把所有页用一列的方式列在旁边，用户可以一眼看到
哪几页需要旋转，也可以选择全部页一起旋转」）。

盯四件事：
- **每一页写自己的 `/Rotate`**（`pdf_rotate.apply_turns` → `rotated_pages_copy`），全是 0 不生副本，副本名算进每页角度；
- 窗里「这一页…」只动选中的那一页、「全部…」一起动，`turns()` 交回的就是人看到的；
- **缩略图在后台渲**，窗关掉（`done`）时线程请停、等到停；超过上限的页不渲；
- 按字的方向判出来该转的页先替人转好（零模型），人动过的页不覆盖。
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

pytest.importorskip("pypdfium2")
pytest.importorskip("reportlab")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 样本

_LINES = ["ROTATED PAGE TEXT 12345", "ANOTHER LINE OF TEXT 678", "THIRD LINE HERE 90123"]


def _pages_pdf(path: Path, *, upside_down: tuple = ()) -> Path:
    """三页 A4，每页几行字；`upside_down` 里的页（从 0 起）整页字倒着写。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    for i in range(3):
        c.saveState()
        if i in upside_down:
            c.translate(w, h)
            c.rotate(180)
        for k, line in enumerate(_LINES):
            c.drawString(60, h - 100 - k * 30, f"{line} P{i + 1}")
        c.restoreState()
        c.showPage()
    c.save()
    return path


def _rotations(path) -> list:
    """每一页在文件里写着的 `/Rotate`（直接问 pdfium，不经过被测模块）。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(path))
        try:
            out = []
            for i in range(len(doc)):
                page = doc[i]
                out.append(int(page.get_rotation()) % 360)
                page.close()
            return out
        finally:
            pdfium_guard.close_quietly(doc)


def _spin(cond, ms: int = 15000) -> bool:
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return bool(cond())


# ---------------------------------------------------------------- bll：逐页写副本

def test_each_page_gets_its_own_rotate(tmp_path) -> None:
    from bll.formats import pdf_rotate

    src = _pages_pdf(tmp_path / "三页.pdf")
    out, said = pdf_rotate.apply_turns(src, {0: 90, 2: 180}, out_dir=tmp_path / "cache")
    assert Path(out) != src and Path(out).is_file()
    assert _rotations(out) == [90, 0, 180]
    assert _rotations(src) == [0, 0, 0], "原件一个字节都不许动"
    assert said == "已按你选的方向转正：第 1 页顺时针转 90 度，第 3 页转 180 度。"


def test_all_zero_makes_no_copy(tmp_path) -> None:
    """一页都没转就不生副本（绝大多数单据本来就是正的）。"""
    from bll.formats import pdf_rotate

    src = _pages_pdf(tmp_path / "正的.pdf")
    for turns in ({}, {0: 0, 1: 0, 2: 360}):
        out, said = pdf_rotate.apply_turns(src, turns, out_dir=tmp_path / "cache")
        assert out == src and said == ""
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").rglob("*.pdf"))


def test_the_copy_name_counts_every_page_turn(tmp_path) -> None:
    """同一份文件换一种转法不许命中旧副本；同一种转法第二次直接命中。"""
    from bll.formats import pdf_rotate

    src = _pages_pdf(tmp_path / "a.pdf")
    a, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    b, _ = pdf_rotate.apply_turns(src, {1: 90}, out_dir=tmp_path / "cache")
    again, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    assert a != b and a == again
    assert _rotations(a) == [90, 0, 0] and _rotations(b) == [0, 90, 0]


def test_whole_document_turned_alike_is_said_as_whole(tmp_path) -> None:
    from bll.formats import pdf_rotate

    src = _pages_pdf(tmp_path / "整份.pdf")
    out, said = pdf_rotate.apply_turns(src, {0: 270, 1: 270, 2: 270}, out_dir=tmp_path / "cache")
    assert _rotations(out) == [270, 270, 270]
    assert said == "已按你选的方向转正：整份逆时针转 90 度。"
    assert pdf_rotate.turn_text(0) == "" and pdf_rotate.turn_text(-90) == "逆时针转 90 度"


def test_a_broken_pdf_falls_back_to_the_original(tmp_path) -> None:
    from bll.formats import pdf_rotate

    bad = tmp_path / "坏的.pdf"
    bad.write_bytes(b"%PDF-1.4 this is not a pdf")
    out, said = pdf_rotate.apply_turns(bad, {0: 90}, out_dir=tmp_path / "cache")
    assert out == bad and "没能" in said and said.endswith("按原方向转的。")
    assert "Error" not in said and "Traceback" not in said


def test_thumb_settings_default_in_code_and_template_agree(monkeypatch) -> None:
    """代码层缺省与模板同值（升级上来的机器读不到新增的格）；坏值退回缺省、越界夹住。"""
    import yaml

    import bll.config as cfg
    from bll.formats import pdf_rotate

    tpl = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))["pdf"]
    for key, value in pdf_rotate.THUMB_DEFAULTS.items():
        assert tpl[key] == value, key
    monkeypatch.setattr(cfg, "load_formats_config", lambda: {"pdf": {"min_page_chars": 8}})
    assert pdf_rotate.thumb_settings() == pdf_rotate.THUMB_DEFAULTS
    monkeypatch.setattr(cfg, "load_formats_config",
                        lambda: {"pdf": {"rotate_thumb_px": "很大", "rotate_thumb_max_pages": 10 ** 9}})
    got = pdf_rotate.thumb_settings()
    assert got["rotate_thumb_px"] == pdf_rotate.THUMB_DEFAULTS["rotate_thumb_px"]
    assert got["rotate_thumb_max_pages"] == 5000


# ---------------------------------------------------------------- 这扇窗

def _dialog(path, **kw):
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    return PdfRotateDialog(path, **kw)


def _close(dlg) -> None:
    dlg.reject()
    dlg.deleteLater()
    QCoreApplication.sendPostedEvents(None, 0)
    QCoreApplication.processEvents()


def test_one_column_lists_every_page(tmp_path) -> None:
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    try:
        assert dlg._list.count() == 3                                            # noqa: SLF001
        assert [dlg._list.item(i).text() for i in range(3)] == ["第 1 页", "第 2 页", "第 3 页"]  # noqa: SLF001
        assert not dlg._list.isHidden() and not dlg._all_row.isHidden()          # noqa: SLF001
        assert dlg.turns() == {}
    finally:
        _close(dlg)


def test_this_page_buttons_turn_only_the_selected_page(tmp_path) -> None:
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    try:
        dlg._list.setCurrentRow(1)                                               # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001
        assert dlg.turns() == {1: 90}
        dlg._left.click()                                                        # noqa: SLF001
        dlg._left.click()                                                        # noqa: SLF001
        assert dlg.turns() == {1: 270}
        dlg._flip.click()                                                        # noqa: SLF001
        assert dlg.turns() == {1: 90}
        assert dlg._list.item(1).text() == "第 2 页\n顺时针转 90 度"            # noqa: SLF001
        assert dlg._list.item(0).text() == "第 1 页"                            # noqa: SLF001
        assert "这一页顺时针转 90 度" in dlg._note.text()                       # noqa: SLF001
    finally:
        _close(dlg)


def test_all_pages_turn_together(tmp_path) -> None:
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    try:
        dlg._list.setCurrentRow(0)                                               # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001 - 先只转第 1 页
        dlg._all_right.click()                                                   # noqa: SLF001
        assert dlg.turns() == {0: 180, 1: 90, 2: 90}, "全部一起转是各页在自己的角度上再转"
        dlg._all_flip.click()                                                    # noqa: SLF001
        assert dlg.turns() == {1: 270, 2: 270}
        dlg._all_left.click()                                                    # noqa: SLF001
        assert dlg.turns() == {0: 270, 1: 180, 2: 180}
        dlg._all_reset.click()                                                   # noqa: SLF001
        assert dlg.turns() == {}
    finally:
        _close(dlg)


def test_a_one_page_pdf_has_no_column_and_no_all_row(tmp_path) -> None:
    from reportlab.pdfgen import canvas

    src = tmp_path / "一页.pdf"
    c = canvas.Canvas(str(src))
    c.drawString(60, 700, "ONE PAGE ONLY 12345")
    c.showPage()
    c.save()
    dlg = _dialog(src)
    try:
        assert dlg._list.isHidden() and dlg._all_row.isHidden()                  # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001
        assert dlg.turns() == {0: 90}
    finally:
        _close(dlg)


def test_turning_does_not_render_the_big_preview_again(tmp_path, monkeypatch) -> None:
    """大预览按页记着，转一下只在界面上转图（90 度的整数倍，一个像素都不丢）；换页才渲。"""
    from bll.formats import pdf_rotate

    calls = {"n": 0}
    real = pdf_rotate.preview_png

    def counting(*a, **k):
        calls["n"] += 1
        assert not k.get("turn"), "大预览不按角度渲"
        return real(*a, **k)

    monkeypatch.setattr(pdf_rotate, "preview_png", counting)
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    try:
        assert calls["n"] == 1
        w0, h0 = dlg._shown[0].width(), dlg._shown[0].height()                 # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001
        assert calls["n"] == 1
        w1, h1 = dlg._shown[0].width(), dlg._shown[0].height()                 # noqa: SLF001
        assert (w1, h1) == (h0, w0), "转 90 度之后横竖对调"
        dlg._list.setCurrentRow(2)                                               # noqa: SLF001
        assert calls["n"] == 2
        dlg._list.setCurrentRow(0)                                               # noqa: SLF001
        assert calls["n"] == 2, "翻回来用记着的那张"
    finally:
        _close(dlg)


def test_thumbnails_come_from_a_background_thread_and_stop_with_the_window(tmp_path) -> None:
    import threading

    from ui.widgets import pdf_rotate_dialog as mod

    seen_threads = []
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    real_on_thumb = dlg._on_thumb                                                # noqa: SLF001
    try:
        assert dlg._worker is None, "只建不显示的窗不起线程"                     # noqa: SLF001
        dlg.show()
        worker = dlg._worker                                                     # noqa: SLF001
        assert worker is not None and worker in mod._THUMB_WORKERS               # noqa: SLF001
        assert worker.parent() is None, "线程不挂在窗底下"
        seen_threads.append(threading.current_thread())
        assert _spin(lambda: len(dlg._thumb_raw) == 3 and dlg._worker is None)  # noqa: SLF001
        icon = dlg._list.item(0).icon()                                          # noqa: SLF001
        assert not icon.isNull()
        assert real_on_thumb is not None
    finally:
        _close(dlg)
    assert dlg._thumb_raw == {} and dlg._renders == {}                          # noqa: SLF001


def test_closing_while_thumbnails_render_waits_for_the_thread(tmp_path, monkeypatch) -> None:
    """窗关掉（确定 / 取消 / Esc 都走 done）时线程请停、等到停——窗 deleteLater 时线程还在跑就是 0xC0000409。"""
    import threading

    from bll.formats import pdf_render

    gate = threading.Event()
    real = pdf_render.PageRenderer.render

    def slow(self, index, scale, rotation=0):
        gate.wait(5)
        return real(self, index, scale, rotation)

    monkeypatch.setattr(pdf_render.PageRenderer, "render", slow)
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    dlg.show()
    worker = dlg._worker                                                         # noqa: SLF001
    assert worker is not None and worker.isRunning()
    threading.Timer(0.2, gate.set).start()
    dlg.reject()                                                                 # done() 里请停、等到停
    assert worker.isFinished() and not worker.isRunning()
    assert dlg._worker is None                                                   # noqa: SLF001
    dlg.deleteLater()
    QCoreApplication.processEvents()


def test_pages_beyond_the_cap_get_no_thumbnail(tmp_path, monkeypatch) -> None:
    from bll.formats import pdf_rotate

    monkeypatch.setattr(pdf_rotate, "thumb_settings",
                        lambda: {"rotate_thumb_px": 64, "rotate_thumb_max_pages": 1})
    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"))
    try:
        dlg.show()
        assert _spin(lambda: dlg._worker is None)                               # noqa: SLF001
        assert set(dlg._thumb_raw) == {0}                                       # noqa: SLF001
        assert dlg._list.iconSize().width() == 64                                # noqa: SLF001
        dlg._list.setCurrentRow(2)                                               # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001 - 没有缩略图的页照样能转
        assert dlg.turns() == {2: 90}
    finally:
        _close(dlg)


def test_upside_down_pages_are_turned_for_you(tmp_path) -> None:
    """按字的方向判出来倒着的那一页先替人转好（零模型）；`turns()` 交回的就是缩略图上看到的。"""
    dlg = _dialog(_pages_pdf(tmp_path / "倒着.pdf", upside_down=(1,)))
    try:
        dlg.show()
        assert _spin(lambda: dlg._worker is None)                               # noqa: SLF001
        assert dlg.turns() == {1: 180}
        assert dlg._list.item(1).text() == "第 2 页\n转 180 度"                 # noqa: SLF001
        assert "第 2 页按字的方向转好了" in dlg._note.text()                    # noqa: SLF001
    finally:
        _close(dlg)


def test_a_page_the_person_already_turned_is_not_overridden(tmp_path) -> None:
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    dlg = PdfRotateDialog(_pages_pdf(tmp_path / "倒着.pdf", upside_down=(1,)))
    try:
        dlg._list.setCurrentRow(1)                                               # noqa: SLF001
        dlg._right.click()                                                       # noqa: SLF001 - 人先动了第 2 页
        dlg._on_suggested({1: 180, 2: 90})                                       # noqa: SLF001
        assert dlg.turns() == {1: 90, 2: 90}, "人动过的页不覆盖，别的页照建议转"
        dlg._all_reset.click()                                                   # noqa: SLF001
        dlg._on_suggested({0: 90})                                               # noqa: SLF001
        assert dlg.turns() == {}, "「全部…」之后每一页都算人动过"
    finally:
        _close(dlg)


def test_the_window_carries_only_names_and_plain_text(tmp_path) -> None:
    """铁律 5 / 12：键上只有名字、文字里没有象形字符；判据借仓库自己那两份。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _pictograph_in      # noqa: PLC2701

    dlg = _dialog(_pages_pdf(tmp_path / "三页.pdf"), display_name="下单资料.pdf")
    try:
        dlg._right.click()                                                       # noqa: SLF001
        assert runtime_offenders(dlg, "PdfRotateDialog") == []
        texts = [dlg.windowTitle()] + [w.text() for w in dlg.findChildren(QLabel)] \
            + [b.text() for b in dlg.findChildren(QPushButton)] \
            + [dlg._list.item(i).text() for i in range(dlg._list.count())]    # noqa: SLF001
        assert _pictograph_in(" ".join(texts)) == ""
        names = {b.text() for b in dlg.findChildren(QPushButton)}
        assert {"这一页逆时针转", "这一页顺时针转", "这一页转 180 度", "全部逆时针转", "全部顺时针转",
                "全部转 180 度", "全部不转", "按这个方向转", "取消"} <= names
        assert "下单资料.pdf：方向对吗？" in texts
    finally:
        _close(dlg)


# ---------------------------------------------------------------- 接到整理页上

def _page():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    return p


def test_the_page_writes_each_pages_turn_into_the_copy(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    import ui.widgets.pdf_rotate_dialog as prd

    class Fake(QDialog):
        def __init__(self, path, **kwargs):
            super().__init__(kwargs.get("parent"))

        def exec(self):                                                          # noqa: A003
            return QDialog.DialogCode.Accepted

        def turns(self):
            return {1: 90, 2: 180}

    monkeypatch.setattr(prd, "PdfRotateDialog", Fake)
    page = _page()
    try:
        src = _pages_pdf(tmp_path / "三页.pdf")
        monkeypatch.setattr(page, "_all_sources", lambda: [str(src)])
        monkeypatch.setattr(page, "_ask_rotation_on", lambda: True)
        page._exec_dialogs = True                                                # noqa: SLF001
        assert page._confirm_pdf_rotation("xlsx") is True                        # noqa: SLF001
        copy = page._rotated[str(src)]                                           # noqa: SLF001
        assert _rotations(copy) == [0, 90, 180]
        assert "第 2 页顺时针转 90 度" in page._hint.text()                     # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_page_makes_no_copy_when_nothing_is_turned(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    import ui.widgets.pdf_rotate_dialog as prd

    class Fake(QDialog):
        def __init__(self, path, **kwargs):
            super().__init__(kwargs.get("parent"))

        def exec(self):                                                          # noqa: A003
            return QDialog.DialogCode.Accepted

        def turns(self):
            return {}

    monkeypatch.setattr(prd, "PdfRotateDialog", Fake)
    page = _page()
    try:
        src = _pages_pdf(tmp_path / "正的.pdf")
        monkeypatch.setattr(page, "_all_sources", lambda: [str(src)])
        monkeypatch.setattr(page, "_ask_rotation_on", lambda: True)
        page._exec_dialogs = True                                                # noqa: SLF001
        assert page._confirm_pdf_rotation("xlsx") is True                        # noqa: SLF001
        assert page._rotated == {}                                               # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_win7_sweep_case_renders_thumbnails_and_really_pops(tmp_path) -> None:
    """`tools/win7_dialog_sweep.py` 那一条：现造三页、等后台线程渲完缩略图并判出倒着的那一页、逐页 / 全部转一遍、
    再真 exec 一次（这里在 PySide6 上跑一遍，Win7 那一关在 PySide2 上跑同一段）。"""
    from tools import win7_dialog_sweep as sweep

    page = _page()
    try:
        label, run = sweep.rotate_dialog_case(page, tmp_path)
        assert "方向确认窗" in label
        run()
    finally:
        page.deleteLater()


from tests.test_pdfium_guard_audit import _check, audit, pdfs  # noqa: E402,F401 - 借守门那一份的夹具


def test_the_thumbnail_worker_and_the_copy_hold_the_pdfium_lock(audit, pdfs, tmp_path) -> None:  # noqa: F811
    """缩略图线程那一路（按字的方向判 + 逐页渲）与逐页写副本，每一句 pdfium 都在锁里（bll/pdfium_guard）。
    线程的 `run` 在这里当场跑（同一段代码），锁的判据看的是「这个线程拿没拿着锁」，不看是哪条线程。"""
    from PySide6.QtWidgets import QWidget

    from bll.formats import pdf_rotate
    from ui.widgets.pdf_rotate_dialog import _ThumbWorker

    owner = QWidget()
    got: list = []
    worker = _ThumbWorker(pdfs["text"], [0, 1, 2], 80, True, owner)
    worker.thumb.connect(lambda i, img: got.append(i))
    worker.run()
    QCoreApplication.processEvents()
    assert got == [0, 1, 2]
    out, said = pdf_rotate.apply_turns(pdfs["text"], {0: 90, 2: 270}, out_dir=tmp_path / "rot")
    assert Path(out) != Path(pdfs["text"]), said
    _check(audit)
    worker.deleteLater()
    owner.deleteLater()
