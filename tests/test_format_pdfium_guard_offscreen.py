"""整理页与 pdfium 那把全进程锁（2026-10-04 卡顿排查 S-format 复核）。

复核实测：转 DXF / 找比例挪进后台线程之后，那 7～10 秒里往框里放一份 PDF，界面线程判档
（`classify_pdf`，pdfium）与后台的 pdfium 撞在一起，进程直接 abort（0x80000003），日志一个字不留。
锁的口径：
- （2026-10-04 第二轮）锁下沉到 bll 里每个调 pdfium 的地方、按段拿；整理页后台那几条活
  （矢量 PDF 转 DXF、描图底 / 自动描线渲 PNG、找比例、PDF 逐页出图、按料单识别渲第 1 页）
  **不在外面整段包**——第一轮那样包，转一次 DXF 就把锁攥上 7～10 秒；
- 界面线程只等一小会儿（`pdfium_guard.GUI_TRY_S`，复核第二轮：一点不等的话后台逐点读图时
  永远抢不到）：还拿不到时 PDF 先按「还没认」摆进框、不碰 pdfium，过一小会儿再试，
  那条活收尾时也再判一次；不是 PDF 的照常当场判；
- `can_convert_pdf` 的记忆只记「能转」，键里带 dwg.yaml 的判据（改完即生效）；
- 停不下来的转 DXF 还在跑时按「停止」，不说「这一次不会出文件」。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])
_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    yield
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in _MADE:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture()
def threaded(monkeypatch):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)


def _page():
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    _MADE.append(page)
    return page


def _pdf(path: Path, text: str = "合同 93395.15") -> Path:
    """一份真的文字版 PDF（reportlab），让 sniff 真的走到 pdfium 那一步。"""
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "contract 93395.15 " + text.encode("ascii", "ignore").decode())
    c.save()
    return path


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (16, 16), "white").save(path, format="PNG")
    return path


def _wait(page, timeout: float = 20.0) -> None:
    t0 = time.monotonic()
    while page._workers() and time.monotonic() - t0 < timeout:    # noqa: SLF001
        _app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        _app.processEvents()


def _held_elsewhere() -> bool:
    """从**另一个**线程试拿那把锁：拿不到 = 现在有人（调用方所在线程）正拿着。"""
    from bll import pdfium_guard

    out = {}

    def probe():
        got = pdfium_guard.LOCK.acquire(blocking=False)
        if got:
            pdfium_guard.LOCK.release()
        out["free"] = got

    t = threading.Thread(target=probe)
    t.start()
    t.join()
    return not out["free"]


class _HoldLock:
    """在后台线程里拿着那把锁，直到 release()。"""

    def __init__(self) -> None:
        from bll import pdfium_guard

        self._go = threading.Event()
        self._got = threading.Event()

        def run():
            with pdfium_guard.held():
                self._got.set()
                self._go.wait(30)

        self._t = threading.Thread(target=run)
        self._t.start()
        assert self._got.wait(5)

    def release(self) -> None:
        self._go.set()
        self._t.join()


def _count_classify(monkeypatch):
    from bll.dwg import pdf_classify

    orig = pdf_classify.classify_pdf
    calls = []

    def rec(*a, **k):
        calls.append(threading.get_ident())
        return orig(*a, **k)

    monkeypatch.setattr(pdf_classify, "classify_pdf", rec)
    return calls


# ---------------------------------------------------------------- 后台那几条都拿着锁

def test_format_page_jobs_leave_the_lock_to_bll(monkeypatch, tmp_path):
    """转接层不整段拿锁：锁由 bll 按段拿（见 tests/test_pdfium_guard_audit.py）。"""
    from activity import format_activity as fa
    import bll.formats.any_export as ax
    import bll.formats.exporters as ex
    from bll.dwg import pdf_scale

    seen = {}

    def note(name, ret):
        def fn(*a, **k):
            seen[name] = _held_elsewhere()
            return ret
        return fn

    out = str(tmp_path / "x.dxf")
    monkeypatch.setattr(ex, "export_pdf_dxf", note("pdf_dxf", (out, "好")))
    monkeypatch.setattr(ax, "image_for_cad", note("image_for_cad", (out, "")))
    monkeypatch.setattr(ex, "export_underlay_dxf", note("underlay_write", (out, "好")))
    monkeypatch.setattr(ex, "export_sketch_dxf", note("sketch_write", (out, "好")))
    monkeypatch.setattr(pdf_scale, "recover_scale", note("scale", None))
    monkeypatch.setattr(ax, "pdf_to_images", note("images", (out, "好")))

    fa._dxf_pdf("a.pdf")                                             # noqa: SLF001
    fa._dxf_underlay("a.pdf")                                        # noqa: SLF001
    fa._dxf_sketch("a.pdf")                                          # noqa: SLF001
    fa._find_scale("a.pdf")                                          # noqa: SLF001
    fa._images_pdf("a.pdf")                                          # noqa: SLF001
    assert seen == {"pdf_dxf": False, "image_for_cad": False, "underlay_write": False,
                    "sketch_write": False, "scale": False, "images": False}


def test_recognize_leaves_the_lock_to_bll_and_never_holds_it_for_the_model(monkeypatch, tmp_path):
    import bll.parsers.scan_material as sm
    from activity.format_activity import _RecognizeWorker

    seen = {}

    def read_image_bytes(path):
        seen["render"] = _held_elsewhere()
        return b"x", "读不出来"            # 出错就停在这里，不往模型那边走

    monkeypatch.setattr(sm, "read_image_bytes", read_image_bytes)
    w = _RecognizeWorker(str(tmp_path / "a.pdf"))
    got = []
    w.done.connect(lambda t, e: got.append(e))
    w.run()                                                          # 当场跑：只验锁的范围
    assert seen == {"render": False} and got == ["读不出来"]
    assert not _held_elsewhere(), "渲完就放手"


# ---------------------------------------------------------------- 界面线程只试不等

def test_a_pdf_dropped_while_pdfium_is_busy_waits_for_the_job(monkeypatch, tmp_path):
    calls = _count_classify(monkeypatch)
    page = _page()
    pdf = _pdf(tmp_path / "合同.pdf")
    holder = _HoldLock()
    try:
        t0 = time.monotonic()
        said = page._accept_source(str(pdf))                         # noqa: SLF001
        assert time.monotonic() - t0 < 2.0, "界面线程不许干等那把锁"
        assert calls == [], "后台拿着 pdfium 时界面线程不碰它"
        assert page._sniff_of(str(pdf)).kind == "unknown"            # noqa: SLF001
        assert page._SNIFF_LATER in said                             # noqa: SLF001
        assert str(pdf) in page._sniff_deferred                      # noqa: SLF001
        page._resniff_deferred()                                     # noqa: SLF001
        assert calls == [], "还拿不到锁就接着等"
    finally:
        holder.release()
    page._clear_export_worker()                                      # noqa: SLF001 - 那条活收尾
    assert calls == [threading.get_ident()]
    assert page._sniff_of(str(pdf)).kind == "pdf_text"               # noqa: SLF001
    assert not page._sniff_deferred                                  # noqa: SLF001


def test_a_non_pdf_is_sniffed_at_once_while_pdfium_is_busy(monkeypatch, tmp_path):
    calls = _count_classify(monkeypatch)
    page = _page()
    png = _png(tmp_path / "图.png")
    holder = _HoldLock()
    try:
        page._accept_source(str(png))                                # noqa: SLF001
        assert page._sniff_of(str(png)).kind == "image"              # noqa: SLF001
        assert not page._sniff_deferred                              # noqa: SLF001
    finally:
        holder.release()
    assert calls == []


def test_a_pdf_dropped_during_a_real_dxf_job_is_sniffed_when_it_ends(threaded, monkeypatch, tmp_path):
    """整条路：转 DXF 在线程里正拿着一段锁，这时放一份 PDF 进框，放手之后（收尾那一下）才判。"""
    import bll.formats.exporters as ex
    from bll import pdfium_guard

    calls = _count_classify(monkeypatch)
    go, started = threading.Event(), threading.Event()
    out = tmp_path / "a.dxf"

    def slow_export(src, conn=None, **kw):
        with pdfium_guard.held():          # bll 里那一段正拿着
            started.set()
            go.wait(20)
        out.write_bytes(b"0")
        return str(out), "已转成 DXF"

    monkeypatch.setattr(ex, "export_pdf_dxf", slow_export)
    page = _page()
    page._source_path = str(_png(tmp_path / "src.png"))              # noqa: SLF001
    page._export_pdf_dxf()                                           # noqa: SLF001
    assert started.wait(10)
    pdf = _pdf(tmp_path / "另一份.pdf")
    page._accept_source(str(pdf))                                    # noqa: SLF001
    assert calls == []
    go.set()
    _wait(page)
    assert calls and all(c == threading.get_ident() for c in calls)
    assert page._sniff_of(str(pdf)).kind == "pdf_text"               # noqa: SLF001
    assert page._hint.text() == "已转成 DXF", "补判不盖掉转换的结果"   # noqa: SLF001


# ---------------------------------------------------------------- can_convert_pdf 的记忆

def test_can_convert_memo_keeps_only_ok_and_follows_the_config(monkeypatch, tmp_path):
    import bll.formats.exporters as ex
    from bll.dwg import pdf_classify

    pdf = _pdf(tmp_path / "图.pdf")
    answers = [(False, "打不开")]
    seen = []

    def can_convert_pdf(src, **k):
        seen.append(src)
        return answers[0]

    monkeypatch.setattr(ex, "can_convert_pdf", can_convert_pdf)
    params = {"min_convertible_segs": 500}
    monkeypatch.setattr(pdf_classify, "load_params", lambda overrides=None: dict(params))
    page = _page()

    assert page._can_convert_pdf(str(pdf)) == (False, "打不开")      # noqa: SLF001
    answers[0] = (True, "可以转")
    assert page._can_convert_pdf(str(pdf)) == (True, "可以转"), "转不了的不记，下一次照判"  # noqa: SLF001
    assert page._can_convert_pdf(str(pdf)) == (True, "可以转")       # noqa: SLF001
    assert len(seen) == 2, "能转的记下了"
    params["min_convertible_segs"] = 2000                            # 管理员改了 dwg.yaml
    answers[0] = (False, "线太少")
    assert page._can_convert_pdf(str(pdf)) == (False, "线太少")      # noqa: SLF001
    assert len(seen) == 3


def test_can_convert_does_not_wait_for_the_lock(monkeypatch, tmp_path):
    import bll.formats.exporters as ex

    seen = []
    monkeypatch.setattr(ex, "can_convert_pdf", lambda src, **k: seen.append(src) or (True, ""))
    page = _page()
    pdf = _pdf(tmp_path / "图.pdf")
    holder = _HoldLock()
    try:
        ok, why = page._can_convert_pdf(str(pdf))                    # noqa: SLF001
    finally:
        holder.release()
    assert not ok and why and seen == []
    assert str(pdf) in page._sniff_deferred, "放手之后要重刷闸门"     # noqa: SLF001
    page._can_convert_pdf(str(pdf))                                  # noqa: SLF001
    assert seen == [str(pdf)]


# ---------------------------------------------------------------- 停止那句话

def test_stop_does_not_promise_no_file_while_a_dxf_job_keeps_running(monkeypatch):
    page = _page()
    stopped = []
    page._worker = SimpleNamespace(request_stop=lambda: stopped.append("识别"), stoppable=True)  # noqa: SLF001
    page._export_worker = SimpleNamespace(request_stop=lambda: stopped.append("DXF"),            # noqa: SLF001
                                          stoppable=False)
    try:
        page._on_stop_clicked()                                      # noqa: SLF001
        assert stopped == ["识别"]
        assert "不会出文件" not in page._hint.text()                  # noqa: SLF001
        assert page._hint.text().startswith("正在停")                 # noqa: SLF001
    finally:
        page._worker = None                                          # noqa: SLF001
        page._export_worker = None                                   # noqa: SLF001

    page._worker = SimpleNamespace(request_stop=lambda: stopped.append("识别"), stoppable=True)  # noqa: SLF001
    try:
        page._stop_btn.setEnabled(True)                              # noqa: SLF001
        page._on_stop_clicked()                                      # noqa: SLF001
        assert page._hint.text() == "正在停……这一次不会出文件。"       # noqa: SLF001
    finally:
        page._worker = None                                          # noqa: SLF001


def test_pdfium_guard_is_reentrant_and_try_hold_does_not_wait():
    from bll import pdfium_guard

    with pdfium_guard.held():
        with pdfium_guard.try_hold() as ok:
            assert ok, "同一线程里再拿不能自锁"
        assert _held_elsewhere()
    assert not _held_elsewhere()
    holder = _HoldLock()
    try:
        t0 = time.monotonic()
        with pdfium_guard.try_hold() as ok:
            assert not ok
        assert time.monotonic() - t0 < 0.5
    finally:
        holder.release()


def test_is_pdf_file_reads_only_the_magic(tmp_path):
    from bll import pdfium_guard

    a = tmp_path / "无后缀"
    a.write_bytes(b"%PDF-1.4 whatever")
    b = tmp_path / "假.pdf"
    b.write_bytes(b"not a pdf")
    assert pdfium_guard.is_pdf_file(a) and not pdfium_guard.is_pdf_file(b)
    assert not pdfium_guard.is_pdf_file(tmp_path / "没有这份")


def test_a_deferred_pdf_is_retried_soon_not_only_when_the_job_ends(monkeypatch, tmp_path):
    """锁一段只攥一小会儿：挪后的判档过 `_RESNIFF_RETRY_MS` 自己再试，不必等那条活整个跑完。"""
    calls = _count_classify(monkeypatch)
    page = _page()
    pdf = _pdf(tmp_path / "合同.pdf")
    holder = _HoldLock()
    try:
        page._accept_source(str(pdf))                                # noqa: SLF001
        assert calls == [] and str(pdf) in page._sniff_deferred      # noqa: SLF001
        t0 = time.monotonic()
        while time.monotonic() - t0 < 0.6:                           # 还拿着：重试也只是再挪后
            _app.processEvents()
            time.sleep(0.01)
        assert calls == [] and str(pdf) in page._sniff_deferred      # noqa: SLF001
    finally:
        holder.release()
    t0 = time.monotonic()
    while not calls and time.monotonic() - t0 < 3.0:                 # 没有任何活收尾，只靠重试
        _app.processEvents()
        time.sleep(0.01)
    assert calls == [threading.get_ident()]
    assert page._sniff_of(str(pdf)).kind == "pdf_text"               # noqa: SLF001
    assert not page._sniff_deferred                                  # noqa: SLF001


def test_resniff_does_not_refresh_the_page_while_holding_the_lock(monkeypatch, tmp_path):
    """补判时刷界面（`_show_source`）不在 pdfium 那把锁里做：锁里不发 Qt 信号、不攥长。"""
    from bll import pdfium_guard

    page = _page()
    pdf = _pdf(tmp_path / "合同.pdf")
    holder = _HoldLock()
    try:
        page._accept_source(str(pdf))                                # noqa: SLF001
    finally:
        holder.release()
    seen = []
    orig = page._show_source                                         # noqa: SLF001

    def spy(path):
        seen.append(pdfium_guard.LOCK._is_owned())                  # noqa: SLF001
        return orig(path)

    monkeypatch.setattr(page, "_show_source", spy)
    page._resniff_deferred()                                         # noqa: SLF001
    assert seen == [False]


def test_rotation_dialogs_are_released_after_use(monkeypatch, tmp_path):
    """方向确认窗读完 turns() 就拆掉（原先挂在主窗口下一直留到退出，每一扇还记着几张预览图）。"""
    from PySide6.QtWidgets import QDialog

    import ui.widgets.pdf_rotate_dialog as prd

    made = []

    class FakeDialog(QDialog):
        def __init__(self, path, **kwargs):
            super().__init__(kwargs.get("parent"))
            self.deleted = False
            made.append(self)

        def exec(self):                                              # noqa: A003
            return QDialog.DialogCode.Accepted if len(made) == 1 else QDialog.DialogCode.Rejected

        def turns(self):
            return {}

        def deleteLater(self):                                       # noqa: N802
            self.deleted = True
            super().deleteLater()

    monkeypatch.setattr(prd, "PdfRotateDialog", FakeDialog)
    page = _page()
    a, b = _pdf(tmp_path / "一.pdf"), _pdf(tmp_path / "二.pdf")
    monkeypatch.setattr(page, "_all_sources", lambda: [str(a), str(b)])
    monkeypatch.setattr(page, "_ask_rotation_on", lambda: True)
    page._exec_dialogs = True                                        # noqa: SLF001
    assert page._confirm_pdf_rotation("text") is False               # noqa: SLF001 - 第二扇点了取消
    assert len(made) == 2 and all(d.deleted for d in made), "确定与取消两条路都要拆"


def test_a_pdf_dropped_while_a_worker_reads_points_is_recognised_on_the_spot(tmp_path):
    """复核第二轮：后台逐点读稠密图纸时放一份 PDF，界面线程最多等 `GUI_TRY_S` 就认得出来。

    原先一点不等的 `try_hold()` 在 read_page 循环期间 20 次 0 次拿到（后台两段之间锁只空出
    几微秒），放进去的 PDF 要等整个取点阶段结束才认。现在等的时候后台攥满 5 毫秒就让。
    """
    from bll import pdfium_guard
    from bll.dwg import pdf_vector
    from tests import pdfium_samples as S

    dense = S.vector_pdf(tmp_path / "稠密.pdf", paths=20000, segs=10)
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            pdf_vector.read_page(dense)

    t = threading.Thread(target=worker)
    t.start()
    page = _page()
    try:
        time.sleep(0.2)
        kinds = []
        for k in range(8):
            pdf = _pdf(tmp_path / f"放进来的{k}.pdf")
            a = time.perf_counter()
            kinds.append(page._sniff_guarded(str(pdf)).kind)        # noqa: SLF001
            assert time.perf_counter() - a < 1.0, "界面线程等太久了"
            time.sleep(0.05)
    finally:
        stop.set()
        t.join(60)
    assert kinds.count("pdf_text") >= 6, kinds
    assert pdfium_guard.GUI_TRY_S <= 0.05, "界面线程只等一小会儿"
