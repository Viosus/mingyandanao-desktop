"""核对页的几样开销（2026-10-04 卡顿与瘦身 W11：F5-8 / F9-3 / F6-5 / F6-9 / F9-11）。

锁住四件事：
1. 双击报告里一条**库里那一单**的发现：整趟只开一条库连接（原先界面线程上 `db.connect()` 一次、
   `files_open.local_path_for` 里再开一次），而且取件用的就是查文件归属的那条连接；
   取不回来、连不上库时那句中文原因原样到提示条。按框核对的发现（没有主键）一条连接都不开。
2. 摆满 85 行（`presentation.report` 的上限）的报告：行高与逐行重量时逐像素相同，耗时（含 Qt 延后
   量行高那一趟）在 30 ms 以内且比逐行重量快三倍以上；
   平时竖表头仍是 `ResizeToContents`（眼睛浮层借表时靠它跟着宽度重量折行）；抬头那几行不跟着分区藏。
3. PDF 预览窗、「···」菜单、点框菜单、「从这一单的文件里选」那扇窗用完都交给 Qt 收，不在页面底下留。
4. 跑完的核对线程交给 Qt 收（光把引用置 None 收不掉，父对象一直攥着它）。
"""

from __future__ import annotations

import contextlib
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QHeaderView, QMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _flush_deletes() -> None:
    """把排队的 deleteLater 真的执行掉（离屏没有事件循环在转）。"""
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()


def _alive(obj) -> bool:
    try:
        import shiboken6 as shiboken
    except ImportError:          # Win7 版（PySide2）
        import shiboken2 as shiboken
    return bool(shiboken.isValid(obj))


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "costs.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    calls: list[int] = []

    def counted(p=None, *a, **k):
        calls.append(1)
        return real(db_path)

    monkeypatch.setattr(db_mod, "connect", counted)
    from activity.check_activity import CheckActivity

    pg = CheckActivity()
    pg._exec_dialogs = False                                         # noqa: SLF001
    pg.connects = calls
    yield pg
    pg.deleteLater()
    _flush_deletes()


# ================================================================ 1. 一次跳转一条连接

def _one_db_finding(page) -> None:
    page._show_findings([{                                           # noqa: SLF001
        "id": 7, "file_id": 3, "severity": "error", "rule_id": "area-formula",
        "message": "单件面积与宽×高不符", "where_text": "料单「a.xlsx」/1-玻璃单/玻璃编号 A-1",
        "expected": "1", "actual": "2"}])


def _finding_row(page) -> int:
    return next(r for r in range(page._table.rowCount()) if page._finding_at(r) == 0)  # noqa: SLF001


def test_a_report_jump_opens_one_connection_and_fetches_on_it(page, monkeypatch, tmp_path) -> None:
    from openpyxl import Workbook

    import bll.files_open as files_open
    from bll.store import blobs, links

    xlsx = tmp_path / "料单.xlsx"
    wb = Workbook()
    wb.active.title = "1-玻璃单"
    wb.active["A1"] = "玻璃编号"
    wb.active["A2"] = "A-1"
    wb.save(str(xlsx))

    seen: dict = {}

    def fake_resolve(conn, kind, row):
        seen["resolve_conn"] = conn
        return links.FileRef(file_id=3, kind=kind)

    def fake_materialize(conn, row, **kw):
        seen["materialize_conn"] = conn
        seen["row"] = dict(row)
        return str(xlsx), ""

    def refuse(*_a, **_k):
        raise AssertionError("跳转时又走了 local_path_for——那是第二条连接")

    monkeypatch.setattr(links, "resolve_file", fake_resolve)
    monkeypatch.setattr(blobs, "materialize", fake_materialize)
    monkeypatch.setattr(files_open, "local_path_for", refuse)
    opened: list = []
    monkeypatch.setattr(page, "_open_plan", lambda plan: opened.append(plan) or "")

    _one_db_finding(page)
    page.connects.clear()
    said = page._locate_row(page._table.item(_finding_row(page), 0))   # noqa: SLF001
    assert len(page.connects) == 1, f"一次跳转开了 {len(page.connects)} 条连接"
    assert seen["resolve_conn"] is seen["materialize_conn"], "取件没用查归属的那条连接"
    assert seen["row"] == {"id": 3}
    assert opened and opened[0].path == str(xlsx) and opened[0].row_no == 2
    assert "1-玻璃单" in said and "第 2 行" in said, said
    assert page._hint.text() == said                                  # noqa: SLF001


def test_a_jump_that_cannot_fetch_says_why(page, monkeypatch) -> None:
    from bll.store import blobs, links

    monkeypatch.setattr(links, "resolve_file", lambda c, k, r: links.FileRef(file_id=3, kind=k))
    monkeypatch.setattr(blobs, "materialize", lambda c, r, **k: ("", "云端那份取不回来：网络断了"))
    monkeypatch.setattr(page, "_open_plan",
                        lambda plan: (_ for _ in ()).throw(AssertionError("取不回来还去打开")))
    _one_db_finding(page)
    said = page._locate_row(page._table.item(_finding_row(page), 0))   # noqa: SLF001
    assert "云端那份取不回来：网络断了" in said, said
    assert page._hint.text() == said                                  # noqa: SLF001


def test_a_jump_without_the_database_passes_the_reason_through(page, monkeypatch) -> None:
    from bll.store import db as db_mod
    from bll.store.dbapi import DbUnavailable

    _one_db_finding(page)

    def down(*_a, **_k):
        raise DbUnavailable("还没登录公司账号，公司云库连不上")

    monkeypatch.setattr(db_mod, "connect", down)
    said = page._locate_row(page._table.item(_finding_row(page), 0))   # noqa: SLF001
    assert "还没登录公司账号，公司云库连不上" in said, said
    assert "Error" not in said and "Unavailable" not in said, "异常类名上了屏（铁律 6）"


def test_a_jump_that_finishes_after_leaving_the_page_does_not_open(page, monkeypatch, tmp_path) -> None:
    """取件那几秒里人切去别的页：取回来不再 `go("excel")`、不弹 PDF 预览（2026-10-04 复核）。

    W11 之前整趟僵在界面线程上，人走不开；挪进线程之后本页必须在 on_leave 里 supersede，
    同交付页、接单页。"""
    import threading

    from openpyxl import Workbook

    from activity import file_fetch, upload_tasks
    from bll.store import blobs, links

    xlsx = tmp_path / "料单.xlsx"
    wb = Workbook()
    wb.active.title = "1-玻璃单"
    wb.active["A1"] = "玻璃编号"
    wb.active["A2"] = "A-1"
    wb.save(str(xlsx))

    gate = threading.Event()
    fetched = threading.Event()

    def slow_materialize(conn, row, **kw):
        gate.wait(5)
        fetched.set()
        return str(xlsx), ""

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    monkeypatch.setattr(links, "resolve_file", lambda c, k, r: links.FileRef(file_id=3, kind=k))
    monkeypatch.setattr(blobs, "materialize", slow_materialize)
    went: list = []
    monkeypatch.setattr(page, "go", lambda key, params=None: went.append(key))
    opened: list = []
    monkeypatch.setattr(page, "_open_plan", lambda plan: opened.append(plan) or "")

    _one_db_finding(page)
    page._locate_row(page._table.item(_finding_row(page), 0))         # noqa: SLF001
    page.on_leave()                                                   # 人切去别的页
    gate.set()
    assert fetched.wait(5), "后台那一趟没跑到取件"
    deadline = time.monotonic() + 5
    while file_fetch._IN_FLIGHT and time.monotonic() < deadline:     # noqa: SLF001
        QApplication.processEvents()
        time.sleep(0.01)
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)
    assert not file_fetch._IN_FLIGHT, "取件那一趟没收尾"             # noqa: SLF001
    assert opened == [] and went == [], "离开本页之后取回来照样去打开了"


def test_a_box_finding_jump_never_touches_the_database(page, monkeypatch, tmp_path) -> None:
    """按框核对的发现没有主键：不开库（没登录的机器上也要跳得过去）。"""
    f = tmp_path / "图.dxf"
    f.write_text("0\nEOF\n", encoding="utf-8")
    monkeypatch.setattr(page, "_open_plan", lambda plan: "")
    page._show_findings([{"severity": "warning", "rule_id": "box-drawing-diff",   # noqa: SLF001
                          "message": "图号 BLJG-201 没有", "where": "图号 BLJG-201",
                          "source_file": str(f)}])
    page.connects.clear()
    said = page._locate_row(page._table.item(_finding_row(page), 0))   # noqa: SLF001
    assert page.connects == []
    assert "图.dxf" in said, said


# ================================================================ 2. 85 行报告

_RULES = ["material-dup", "contract-vs-material", "box-piece-diff", "box-total-diff", "box-head-diff",
          "area-formula", "perimeter-formula", "qty-reconcile", "drawing-ref", "drawing-crossref",
          "flow-remark-consistency", "config-flow-consistency", "packaging-consistency",
          "incoming-material", "box-text-diff", "box-config-diff", "box-drawing-diff"]
_LONG = ("料单BL-503与BL-504在「1-玻璃单」和「4-南立面玻璃」各一行，尺寸数量单价逐字相同，多出8片/85.94㎡。"
         "合同的370元/㎡那一档写的正是含重复的189.30㎡，两边都含着那份重复。") * 3   # 1600 宽也要折行


def _max_report(page) -> list[dict]:
    from schemas.order import CheckTally

    rows = []
    for i in range(20):
        rows.append({"rule_id": _RULES[i % 5], "severity": "error" if i % 3 == 0 else "warning",
                     "message": _LONG if i % 2 else f"BL-{500 + i} 在料单第 {i + 3} 行与合同价档对不上",
                     "expected": f"{1000 + i}×{2000 + i}", "actual": f"{1001 + i}×{2000 + i}",
                     "where": f"核对框 2 · 料单 第 {i + 3} 行", "source_file": "冠鲁料单.xls"})
    for g in range(12):
        rows.append({"rule_id": _RULES[g % len(_RULES)], "severity": "info",
                     "message": f"缺件{g}未提供，无法核对这一项", "where": "", "source_file": ""})
    page._report_rules = list(_RULES)                                 # noqa: SLF001
    page._report_tallies = [CheckTally(rule_id=r, compared=75, unit="行", skipped=i % 3)   # noqa: SLF001
                            for i, r in enumerate(_RULES)]
    page._report_scope = "核对框 1：合同 1 份；核对框 2：料单 1 份（75 行）"    # noqa: SLF001
    page._report_heading = "核对报告 · 按框核对"                       # noqa: SLF001
    return rows


def _fill(page, rows) -> tuple[float, list[int]]:
    table = page._table                                               # noqa: SLF001
    # 计时把 ResizeToContents 那一趟延后的量行高也算进去（批结束后 Qt 排到定时器上、或第一次有人
    # 问段位置时当场做）：只量 _show_findings 本身会把界面线程真正的开销少算一大截（2026-10-04 复核）
    t0 = time.perf_counter()
    page._show_findings(rows)                                         # noqa: SLF001
    QApplication.processEvents()
    if table.rowCount():
        table.rowViewportPosition(table.rowCount() - 1)
    ms = (time.perf_counter() - t0) * 1000
    return ms, [table.rowHeight(r) for r in range(table.rowCount())]


def test_a_full_report_fills_fast_with_the_same_row_heights(page) -> None:
    page.resize(1600, 900)
    page.show()
    QApplication.processEvents()
    rows = _max_report(page)
    _fill(page, rows)
    # 2026-11-04 报告换成只突出问题之后，满上限（问题 12 条、其余三行）只剩三十来行（原先 85 行）
    assert page._table.rowCount() >= 25, page._table.rowCount()       # noqa: SLF001

    fixed = [_fill(page, rows) for _ in range(5)]
    # 逐行重量的老写法（批不起作用）当对照：行高必须逐像素相同
    page._rows_batch = lambda: contextlib.nullcontext()               # noqa: SLF001
    naive = [_fill(page, rows) for _ in range(3)]
    del page._rows_batch                                              # noqa: SLF001
    assert fixed[-1][1] == naive[-1][1], "批量摆表之后行高变了"
    assert len(set(fixed[-1][1])) > 1, "没有折行的行，这条比的不是折行那一半"
    took = statistics.median(ms for ms, _h in fixed)
    slow = statistics.median(m for m, _ in naive)
    # 含延后那一趟量行高：复核实测约 12 ms 对 69 ms。绝对上限放宽到 30 ms（共用的机器上会抖），
    # 另要求比逐行重量快三倍以上——这一半不受机器快慢影响
    assert took < 30, f"85 行报告摆了 {took:.1f} ms（逐行重量时 {slow:.1f} ms）"
    assert took * 3 < slow, f"批量摆表 {took:.1f} ms，逐行重量 {slow:.1f} ms，没快出来"
    vh = page._table.verticalHeader()                                 # noqa: SLF001
    assert vh.sectionResizeMode(0) == QHeaderView.ResizeMode.ResizeToContents, "平时得是 ResizeToContents"
    page.hide()


def test_row_batches_nest_and_restore_resize_to_contents(page) -> None:
    page._show_findings(_max_report(page))                            # noqa: SLF001
    vh = page._table.verticalHeader()                                 # noqa: SLF001
    with page._rows_batch():                                          # noqa: SLF001
        assert vh.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
        with page._rows_batch():                                      # noqa: SLF001
            page._refresh_visibility()                                # noqa: SLF001
        assert vh.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive, "里层收尾把外层的批拆了"
    assert vh.sectionResizeMode(0) == QHeaderView.ResizeMode.ResizeToContents


def test_heading_rows_stay_visible_under_every_severity_filter(page) -> None:
    page._show_findings(_max_report(page))                            # noqa: SLF001
    table = page._table                                               # noqa: SLF001
    for sev in ("error", "warning", ""):
        page._filter = sev                                            # noqa: SLF001
        page._refresh_visibility()                                    # noqa: SLF001
        heads = [r for r in range(table.rowCount()) if page._finding_at(r) < 0]   # noqa: SLF001
        assert heads and not any(table.isRowHidden(r) for r in heads), sev
    # 只看「错误」时别的级别那几行藏起来——筛选还起作用
    page._filter = "error"                                            # noqa: SLF001
    page._refresh_visibility()                                        # noqa: SLF001
    assert any(table.isRowHidden(r) for r in range(table.rowCount())), "级别筛选没起作用"


# ================================================================ 3. 弹窗与菜单用完就收

def _close_popups_while(run) -> None:
    def close_it():
        w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        if w is not None:
            w.close()

    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(close_it)
    timer.start()
    try:
        run()
    finally:
        timer.stop()


def test_menus_are_freed_after_exec(page) -> None:
    page._exec_dialogs = True                                         # noqa: SLF001
    before = len(page.findChildren(QMenu))
    for _ in range(3):
        _close_popups_while(page.show_page_menu)
        _close_popups_while(lambda: page.show_box_menu(page._boxes[0]))   # noqa: SLF001
    _flush_deletes()
    assert len(page.findChildren(QMenu)) == before, "菜单 exec 完留在页面底下了"


def test_menus_built_without_exec_are_returned_intact(page) -> None:
    """不 exec 的那条路（自检、用例翻菜单项）返回的菜单不许被收掉。"""
    menu = page.show_page_menu()
    _flush_deletes()
    assert _alive(menu) and [a.text() for a in menu.actions()][:2] == ["导入文件到这一单…", "刷新库里的核对结果"]
    box_menu = page.show_box_menu()
    _flush_deletes()
    assert _alive(box_menu) and box_menu.actions()


def test_the_order_file_picker_is_freed(page, monkeypatch) -> None:
    page._exec_dialogs = True                                         # noqa: SLF001
    page.context_provider = lambda: {"order_id": 1, "order_no": "JX-1"}
    monkeypatch.setattr(page, "order_file_rows_or_why",
                        lambda: ([{"id": 1, "name": "合同.pdf", "kind_zh": "合同", "cached": True}], ""))
    before = len(page.findChildren(QDialog))
    said: list = []
    _close_popups_while(lambda: said.append(page._pick_from_order_files(page._boxes[0])))   # noqa: SLF001
    _flush_deletes()
    assert said == ["没有选择文件。"], said
    assert len(page.findChildren(QDialog)) == before, "选文件那扇窗关了还留着"


def _previews(page) -> list:
    """页面底下攒着的预览窗（2026-12-16 起预览是右半屏那扇不模态的窗，不挂成页面的对话框）。"""
    from ui.widgets.doc_viewer import DocPreviewDialog

    return [w for w in page.findChildren(QDialog) if isinstance(w, DocPreviewDialog)]


def test_pdf_preview_reuses_one_window_and_still_reports_the_highlight(page, tmp_path) -> None:
    from bll.check.locate import LocatePlan
    from tests.test_orders_workbench_offscreen import _minimal_pdf
    from ui.widgets import half_preview
    from ui.widgets.pdf_viewer import available

    if not available()[0]:
        pytest.skip("这台机器缺 PDF 渲染库")
    pdf = tmp_path / "一页.pdf"
    _minimal_pdf(pdf)
    plan = LocatePlan(kind="pdf", path=str(pdf), page=1, highlight="BL-503", depth="page", ok=True)
    seen = []
    for _ in range(2):
        note = page._open_plan(plan)                                  # noqa: SLF001
        assert "只停到了页" in note, note                             # 离屏：当场等找字跑完，找不到如实说
        seen.append(half_preview.current())
    assert seen[0] is not None and seen[0] is seen[1], "跳两次开了两扇预览窗"
    assert seen[0].isHidden()                                         # 离屏只建不露面
    assert seen[0].viewer._worker is None, "不露面的那一份渲染线程没停"  # noqa: SLF001
    _flush_deletes()
    assert _previews(page) == [], "页面底下留了模态预览窗"
    half_preview.close_all()


def test_pdf_highlight_note_reaches_the_hint_after_the_window_shows(page, tmp_path) -> None:
    """真露面（离屏平台上）：窗不模态，当场回的是空，找字跑完那半句补写进提示条。"""
    import time

    from bll.check.locate import LocatePlan
    from tests.test_orders_workbench_offscreen import _minimal_pdf
    from ui.widgets import half_preview
    from ui.widgets.pdf_viewer import available

    if not available()[0]:
        pytest.skip("这台机器缺 PDF 渲染库")
    pdf = tmp_path / "一页.pdf"
    _minimal_pdf(pdf)
    plan = LocatePlan(kind="pdf", path=str(pdf), page=1, highlight="BL-503", depth="page", ok=True,
                      said="跳到 BL-503。")
    page._exec_dialogs = True                                         # noqa: SLF001
    try:
        assert page._open_plan(plan) == ""                            # noqa: SLF001
        deadline = time.monotonic() + 5
        while "只停到了页" not in page._hint.text() and time.monotonic() < deadline:   # noqa: SLF001
            _app.processEvents()
            time.sleep(0.01)
        assert page._hint.text().startswith("跳到 BL-503。") and "只停到了页" in page._hint.text()  # noqa: SLF001
        assert not half_preview.current().isHidden()
    finally:
        page._exec_dialogs = False                                    # noqa: SLF001
        half_preview.close_all()


def test_an_image_finding_opens_in_app_and_leaves_no_dialog(page, monkeypatch, tmp_path) -> None:
    """`kind="image"` 的发现 2026-10-12 起在应用内预览，不交给系统程序；2026-12-16 起进右半屏那扇窗、跳两次是同一扇。"""
    from PySide6.QtGui import QImage

    import bll.files_open as files_open
    from bll.check.locate import LocatePlan
    from ui.widgets import half_preview

    monkeypatch.setattr(files_open, "open_file",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("图片走到了系统程序那条路")))
    png = tmp_path / "照片.png"
    QImage(64, 48, QImage.Format.Format_RGB32).save(str(png))
    plan = LocatePlan(kind="image", path=str(png), depth="file", ok=True)
    seen = []
    for _ in range(2):
        assert page._open_plan(plan) == ""                               # noqa: SLF001
        seen.append(half_preview.current())
    assert seen[0] is not None and seen[0] is seen[1] and seen[0].kind() == "image"
    _flush_deletes()
    assert _previews(page) == []
    missing = LocatePlan(kind="image", path=str(tmp_path / "没有.png"), depth="file", ok=True)
    assert "文件已经不在了" in page._open_plan(missing)                  # noqa: SLF001
    half_preview.close_all()


def test_a_pdf_finding_without_a_page_still_previews_in_app(page, monkeypatch, tmp_path) -> None:
    """不带页码的 PDF 发现 2026-10-12 起也进应用内预览（原先只有带页码的才进，其余交给系统程序）。"""
    import bll.files_open as files_open
    from bll.check.locate import LocatePlan
    from tests.test_orders_workbench_offscreen import _minimal_pdf
    from ui.widgets import half_preview
    from ui.widgets.pdf_viewer import available

    if not available()[0]:
        pytest.skip("这台机器缺 PDF 渲染库")
    monkeypatch.setattr(files_open, "open_file",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("PDF 走到了系统程序那条路")))
    pdf = tmp_path / "一页.pdf"
    _minimal_pdf(pdf)
    plan = LocatePlan(kind="pdf", path=str(pdf), page=None, depth="file", ok=True)
    assert page._open_plan(plan) == ""                                   # noqa: SLF001
    assert half_preview.current() is not None and half_preview.current().kind() == "pdf"
    _flush_deletes()
    assert _previews(page) == []
    half_preview.close_all()


def test_pdf_preview_is_freed_when_it_could_not_open(page, monkeypatch, tmp_path) -> None:
    import bll.files_open as files_open
    from bll.check.locate import LocatePlan

    monkeypatch.setattr(files_open, "open_at_page", lambda p, n: (True, ""))
    plan = LocatePlan(kind="pdf", path=str(tmp_path / "不在了.pdf"), page=2, depth="page", ok=True)
    assert page._open_plan(plan) == ""                                # noqa: SLF001
    _flush_deletes()
    assert _previews(page) == []


# ================================================================ 4. 跑完的线程交给 Qt 收

def _wait_gone(worker, ms: int = 5000) -> bool:
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        QApplication.processEvents()
        _flush_deletes()
        if not _alive(worker):
            return True
        time.sleep(0.01)
    return False


def test_finished_box_worker_is_freed(page, monkeypatch) -> None:
    from activity import check_activity

    monkeypatch.setattr(check_activity._BoxCheckWorker, "run", lambda self: None)
    page._start_box_worker([("核对框 1", ["x"])], use_ai=False)       # noqa: SLF001
    worker = page._box_worker                                         # noqa: SLF001
    assert worker is not None
    assert _wait_gone(worker), "跑完的按框核对线程还挂在页面底下"
    assert page._box_worker is None                                   # noqa: SLF001 - 收尾槽照旧跑过


def test_finished_run_worker_is_freed(page, monkeypatch) -> None:
    from activity import check_activity

    monkeypatch.setattr(check_activity._RunCheckWorker, "run", lambda self: None)
    assert page.run_check(1) == "已开始重新核对。"
    worker = page._run_worker                                         # noqa: SLF001
    assert worker is not None
    assert _wait_gone(worker), "跑完的按库核对线程还挂在页面底下"
    assert page._run_worker is None                                   # noqa: SLF001
