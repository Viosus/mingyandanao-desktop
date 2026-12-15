# -*- coding: utf-8 -*-
"""天津武清区示范区那一批（2026-11-09）复核修掉的几处界面与判档（uiweb 组）。零联网、零模型。

- checkui-6：核对页藏着时框里的文件变了（眼睛「核对」小窗里清空 / 放进几份），回到核对页那一排框要按现在的文件重排高度；
- checkui-7：「增加核对框」让那一排横着滚之后，框区把滚动条那一截让出来，最后一行不被压住；
- checkui-3：网页版文件夹（拖进来的、「整个文件夹都放进来…」）一份一份传：服务端 meta 交出上传上限、那一句原因、
  扫文件夹跳过的文件名模式；浏览器先不传超大的与对得上模式的，传不上的点名，传成的交给 check/folder；
- critic-7：员工尺寸表从 Excel 打成的 PDF（表格线把路径分段推过了「图纸」那道线）认成文字版单据，不再当矢量图纸读；
  判档那道线（`pdf_classify.classify_pdf`，格式页转 CAD 靠它）不动，图纸与图上一张小明细表照旧是图纸。
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_pdfium_guard_audit import _check as _check_audit, audit  # noqa: E402,F401  （运行时守门：pdfium 每一句都在锁里）
from tests.every_row import every_row

WUQING = ROOT / "docs" / "比对组" / "天津武清区示范区"
WUQING_PDF = WUQING / "武清区示范区第一批东立面，下沉庭院.pdf"


# ================================================================ critic-7：打印出来的尺寸表不是图纸

_HEAD = ("配置", "编号", "宽（弧长）", "高", "数量", "面积", "位置")
_WIDTHS = (150, 110, 70, 60, 50, 60, 70)


def _font() -> str:
    from bll.formats.pdf_cn import register_cjk_font

    name, _said = register_cjk_font()
    if not name:
        pytest.skip("这台机器上没有能画中文的字体")
    return name


def _table_pdf(path: Path, *, rows: int = 40, total: bool = True, split_qty: bool = False) -> Path:
    """一张从 Excel 打出来的逐片明细表：每一格画一个框（表格线把路径分段推过 500），合计在最后一页末尾（同员工那份）。
    `split_qty`：表头「数量」写成「数」「量」两段（两个文字对象，中间空一点），要并起来认。"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    font = _font()
    w, h = landscape(A4)
    c = canvas.Canvas(str(path), pagesize=(w, h))

    def line(y: float, cells) -> None:
        x = 20.0
        for width, text in zip(_WIDTHS, cells):
            c.rect(x, y - 4, width, 14)
            if text:
                c.setFont(font, 9)
                c.drawCentredString(x + width / 2, y, text)
            x += width

    y = h - 30
    head = list(_HEAD)
    if split_qty:
        head[4] = ""
    line(y, head)
    if split_qty:
        x4 = 20 + sum(_WIDTHS[:4])
        c.setFont(font, 9)
        c.drawString(x4 + 12, y, "数")
        c.drawString(x4 + 12 + 9 + 4, y, "量")
    for i in range(rows):
        y -= 14
        if y < 30:
            c.showPage()
            y = h - 30
        line(y, ("12钢化+12Ar+12钢化" if i % 10 == 0 else "", f"玻璃-{i + 1:02d}", str(1000 + i), "2400", "1", "2.4", ""))
    if total:
        y -= 14
        line(y, ("合计", "", "", "", str(rows), "", ""))
    c.save()
    return path


def _drawing_pdf(path: Path, *, schedule_rows: int = 4, note: str = "") -> Path:
    """一张矢量图纸：几百段线、满页散着的尺寸标注，右上角一张带「合计」的小明细表（或一句像表头的说明）。"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    font = _font()
    w, h = landscape(A4)
    c = canvas.Canvas(str(path), pagesize=(w, h))
    for i in range(700):
        x = 20 + (i % 50) * 10
        yy = 60 + (i // 50) * 30
        c.line(x, yy, x + 8, yy + 25)
    rnd = random.Random(7)
    c.setFont(font, 7)
    for _ in range(45):
        c.drawString(rnd.uniform(30, 500), rnd.uniform(40, 560), str(rnd.choice([1200, 2400, 3592, 600, 450])))
    if note:
        c.drawString(40, 30, note)
    if schedule_rows:
        cells = ([("编号", "宽", "高", "数量")] + [(f"B-{k}", "1200", "2400", "2") for k in range(schedule_rows)]
                 + [("合计", "", "", str(2 * schedule_rows))])
        for r, row in enumerate(cells):
            x = 600.0
            for width, text in zip((50, 40, 40, 40), row):
                c.rect(x, 560 - r * 12 - 3, width, 12)
                c.drawCentredString(x + width / 2, 560 - r * 12, text)
                x += width
    c.save()
    return path


def _no_pdfplumber(monkeypatch) -> None:
    import pdfplumber

    def boom(*_a, **_k):
        raise AssertionError("判档又开了 pdfplumber（真实矢量图纸上它有 89 秒的记录）")

    monkeypatch.setattr(pdfplumber, "open", boom)


@every_row("split_qty", [False, True])
def test_a_size_table_printed_to_pdf_reads_as_a_document_not_a_drawing(tmp_path, monkeypatch, split_qty) -> None:
    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats.sniff import sniff
    from bll.parsers.registry import (  # noqa: PLC2701
        _pdf_page_one_is_a_document,
        _pdf_page_one_is_a_piece_list,
        detect_format,
        legacy_kind,
    )

    pdf = _table_pdf(tmp_path / "尺寸表", split_qty=split_qty)          # 没有后缀也一样（云端取回的按对象键命名）
    _no_pdfplumber(monkeypatch)
    assert classify_pdf(pdf).kind == "pdf_vector"            # 判档那道线没动：格式页照旧能转 CAD
    assert sniff(pdf).kind == "pdf_vector"
    assert legacy_kind(sniff(pdf), pdf) == "pdf_text"        # 核对框、对话卡片、收件箱
    assert detect_format(pdf) == "pdf_text"                  # 导入
    assert _pdf_page_one_is_a_document(pdf) is True          # 整理页 / 读图不再按轮廓在表格线里找玻璃
    assert _pdf_page_one_is_a_piece_list(pdf) is True        # 读内容那一侧照文字版划表（只问这一种）


def test_a_titled_task_sheet_is_a_document_but_not_a_piece_list(tmp_path) -> None:
    """写着生产任务单抬头的画线单据照旧改判文字版（老规矩），但它不是「打印出来的明细表」那一种——
    读内容那一侧别为它多划几十页表（任务单由任务单解析器读）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from bll.formats.sniff import sniff
    from bll.parsers.registry import _pdf_page_one_is_a_document, _pdf_page_one_is_a_piece_list, legacy_kind  # noqa: PLC2701

    pdf = tmp_path / "任务单.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    for i in range(700):
        c.line(20 + (i % 50) * 10, 20 + (i // 50) * 40, 28 + (i % 50) * 10, 50 + (i // 50) * 40)
    c.setFont(_font(), 12)
    c.drawString(72, 800, "生产任务单 JX260801001.1")
    c.save()
    assert sniff(pdf).kind == "pdf_vector"
    assert legacy_kind(sniff(pdf), pdf) == "pdf_text"
    assert _pdf_page_one_is_a_document(pdf) is True
    assert _pdf_page_one_is_a_piece_list(pdf) is False


def test_without_a_total_anywhere_it_stays_a_drawing(tmp_path) -> None:
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    pdf = _table_pdf(tmp_path / "没合计.pdf", total=False)
    assert legacy_kind(sniff(pdf), pdf) == "pdf_vector"


@every_row("rows", [4, 20])
def test_a_drawing_with_a_schedule_in_the_corner_stays_a_drawing(tmp_path, rows) -> None:
    """图纸角上一张带合计的小明细表：图上别的标注占了大半行，这一页主要不是那张表——照旧是图纸。"""
    from bll.formats.sniff import sniff
    from bll.parsers.registry import _pdf_page_one_is_a_document, _pdf_page_one_is_a_piece_list, legacy_kind  # noqa: PLC2701

    pdf = _drawing_pdf(tmp_path / "图.pdf", schedule_rows=rows)
    assert sniff(pdf).kind == "pdf_vector"
    assert legacy_kind(sniff(pdf), pdf) == "pdf_vector"
    assert _pdf_page_one_is_a_document(pdf) is False
    assert _pdf_page_one_is_a_piece_list(pdf) is False


def test_a_header_like_sentence_on_a_drawing_is_not_a_header(tmp_path) -> None:
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    pdf = _drawing_pdf(tmp_path / "图.pdf", schedule_rows=0, note="说明：玻璃编号、宽、高、数量以料单为准，合计见料单")
    assert legacy_kind(sniff(pdf), pdf) == "pdf_vector"


def test_the_real_printed_size_table_from_wuqing(monkeypatch) -> None:
    if not WUQING_PDF.is_file():
        pytest.skip("docs/比对组/天津武清区示范区 不在（真实客户数据，不进 git）")
    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats.sniff import sniff
    from bll.parsers.registry import detect_format, legacy_kind

    _no_pdfplumber(monkeypatch)
    assert classify_pdf(WUQING_PDF).kind == "pdf_vector"     # 1625 段，格式页转 CAD 的判档照旧
    assert legacy_kind(sniff(WUQING_PDF), WUQING_PDF) == "pdf_text"
    assert detect_format(WUQING_PDF) == "pdf_text"


def test_the_piece_list_check_holds_the_pdfium_lock(audit, tmp_path) -> None:
    """逐字取位置那一段每一句 pdfium 都在锁里（`bll/pdfium_guard`：两个线程同时碰 pdfium 进程直接没了）。"""
    from bll.formats.sniff import sniff
    from bll.parsers import registry

    pdf = _table_pdf(tmp_path / "尺寸表.pdf")
    assert registry.legacy_kind(sniff(pdf), pdf) == "pdf_text"
    _check_audit(audit)


def test_real_drawing_pdfs_stay_drawings() -> None:
    """手上的矢量图纸 PDF（组3 西安miumiu 客供尺寸、组9 两份大样图）一份都不许被认成表。"""
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    paths = [ROOT / "docs" / "比对组" / "组3" / "西安miumiu客供玻璃尺寸_20260919.pdf",
             ROOT / "docs" / "比对组" / "组9" / "长沙大板玻璃-1.pdf",
             ROOT / "docs" / "比对组" / "组9" / "长沙大板玻璃-2.pdf"]
    have = [p for p in paths if p.is_file()]
    if not have:
        pytest.skip("docs/比对组 下的图纸不在（真实客户数据，不进 git）")
    for p in have:
        assert legacy_kind(sniff(p), p) == "pdf_vector", p.name


# ================================================================ checkui-6 / checkui-7：核对页那一排框的高度


def _check_page(monkeypatch, tmp_path):
    from tests.test_check_boxes_offscreen import _CTX, _page

    return _page(monkeypatch, tmp_path, ctx=_CTX)


def _files(tmp_path: Path, n: int, tag: str) -> list[str]:
    out = []
    for i in range(n):
        p = tmp_path / f"{tag}_{i}.txt"
        p.write_text("编号 宽 高\n", encoding="utf-8")
        out.append(str(p))
    return out


def _pump(seconds: float = 0.3) -> None:
    from PySide6.QtWidgets import QApplication

    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()


def _pump_until(cond, timeout: float = 5.0) -> None:
    """转事件循环直到 cond() 成立（最多 timeout 秒）。框区长高、复原挂在排队的计时器上，
    全套并行跑时 0.5～0.8 秒常常轮不到（2026-11-10 发 1.14.0 前全套里红过一次），等到为止，断言照旧在后面。"""
    end = time.time() + timeout
    while not cond() and time.time() < end:
        _pump(0.05)


def test_the_box_row_refits_when_the_page_shows_again(monkeypatch, tmp_path) -> None:
    """页面藏着时框里的文件变了（眼睛小窗就是这样借走框的）：露出来那一下按现在的文件重排，不停在旧高度。"""
    pytest.importorskip("PySide6")
    from activity import check_activity as ca
    from bll.widgets import theme as T

    page = _check_page(monkeypatch, tmp_path)
    try:
        page.set_auto_box_check(False)
        page.resize(1400, 1000)
        page.show()
        _pump()
        area, box = page._box_area, page._boxes[0]                              # noqa: SLF001
        base = T.px(ca._BOX_AREA_MIN_PX)                                        # noqa: SLF001
        box.add_paths(_files(tmp_path, 10, "a"))
        _pump_until(lambda: area.height() > base)
        grown = area.height()
        assert grown > base

        page.hide()                                                             # 去了别的页
        box.clear_files()                                                       # 藏着时清空
        _pump()
        page.show()                                                             # 回来：尺寸没变、空框行高也没变
        _pump_until(lambda: area.height() == base)
        assert area.height() == base, f"清空之后回来框区还停在 {area.height()}（原先 {grown}）"

        page.hide()
        box.add_paths(_files(tmp_path, 10, "b"))                                # 藏着时放进十份
        _pump()
        assert area.height() == base
        page.show()
        _pump_until(lambda: area.height() > base)
        assert area.height() > base, "放进十份回来框区还是最矮那一档，只露出一行半"
        assert not box._list.verticalScrollBar().isVisible()                    # noqa: SLF001
    finally:
        page.close()


def test_a_box_lent_out_and_returned_while_the_page_stays_up_refits_the_row(monkeypatch, tmp_path) -> None:
    """页面一直摆着时框借出去又还回来（主窗口从最小化还原、眼睛小窗还开着，人点侧栏「核对」：本页本来就是当前页，
    没有 showEvent）：照 `eye_dock._Loan` 那样从那一排拿走、在外面放进八份、原位插回去，框区要按八份长高。"""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from activity import check_activity as ca
    from bll.widgets import theme as T

    page = _check_page(monkeypatch, tmp_path)
    holder = QWidget()
    try:
        page.set_auto_box_check(False)
        page.resize(1400, 1000)
        page.show()
        _pump()
        area, box, row = page._box_area, page._boxes[0], page._box_row        # noqa: SLF001
        base = T.px(ca._BOX_AREA_MIN_PX)                                        # noqa: SLF001
        assert area.height() == base
        index = row.indexOf(box)
        row.removeWidget(box)                                                   # 借走（同 `_borrow`）
        QVBoxLayout(holder).addWidget(box)
        holder.resize(420, 600)
        holder.show()
        box.show()
        box.add_paths(_files(tmp_path, 8, "lent"))
        _pump()
        holder.layout().removeWidget(box)                                       # 还回来（同 `_Loan.give_back`）
        row.insertWidget(index, box)
        box.setVisible(True)
        _pump_until(lambda: area.height() > base)
        assert area.height() > base, "框还回来、八份都在，框区还是最矮那一档"
        assert not box._list.verticalScrollBar().isVisible()                    # noqa: SLF001
    finally:
        page.close()
        holder.close()


def test_adding_boxes_that_scroll_sideways_keeps_the_last_row_visible(monkeypatch, tmp_path) -> None:
    """框多到那一排要横着滚：滚动条占掉框区下沿十几像素，框区要跟着让出来，框 1 最后一行不压在滚动条底下。"""
    pytest.importorskip("PySide6")
    page = _check_page(monkeypatch, tmp_path)
    try:
        page.set_auto_box_check(False)
        page.resize(1300, 1010)
        page.show()
        _pump()
        area, box = page._box_area, page._boxes[0]                              # noqa: SLF001
        box.add_paths(_files(tmp_path, 5, "h"))
        _pump(0.5)
        assert not box._list.verticalScrollBar().isVisible()                    # noqa: SLF001
        for _ in range(3):
            page.add_box()
            _pump(0.2)
        _pump(0.5)
        bar = area.horizontalScrollBar()
        assert bar.isVisible(), "这一条要在框多到横着滚时才有意义"
        assert not box._list.verticalScrollBar().isVisible(), "加框之后最后一份被滚动条压住、清单里冒出竖向滚动条"   # noqa: SLF001
        assert area.height() >= box.wanted_height() + bar.height() - 1
    finally:
        page.close()


_OPEN: list = []


@pytest.fixture
def _main_window():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication, QEvent

    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 1050)
    win.show()
    _pump(0.5)
    _OPEN.append(win)
    yield win
    page = win._pages["check"]                                                  # noqa: SLF001
    deadline = time.time() + 20
    while page.is_box_check_running() and time.time() < deadline:
        _pump(0.1)
    while _OPEN:
        try:
            _OPEN.pop().close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clearing_a_box_in_the_eye_dock_and_coming_back_refits_the_row(_main_window, tmp_path) -> None:
    """复核那一条原样：核对页框 1 放八份、框区长高 → 去首页、开眼睛「核对」小窗、在小窗里把框 1 清空、关小窗、回核对页。
    原先框区还停在长高之后那么高，两个空框撑满、报告被挤到下限；拉一下窗口才恢复。"""
    from activity import check_activity as ca
    from bll.widgets import theme as T

    win = _main_window
    win._go("check")                                                            # noqa: SLF001
    _pump(0.5)
    page = win._pages["check"]                                                  # noqa: SLF001
    area, box = page._box_area, page._boxes[0]                                  # noqa: SLF001
    base = T.px(ca._BOX_AREA_MIN_PX)                                            # noqa: SLF001
    page.set_auto_box_check(False)
    box.add_paths(_files(tmp_path, 8, "a"))
    _pump_until(lambda: area.height() > base)
    assert area.height() > base

    win._go("home")                                                             # noqa: SLF001
    _pump(0.3)
    win._dock.open_for("check", win._eye)                                       # noqa: SLF001
    _pump(0.3)
    box.clear_files()
    _pump(0.3)
    win._dock.close_dock()                                                      # noqa: SLF001
    _pump(0.3)
    win._go("check")                                                            # noqa: SLF001
    _pump_until(lambda: area.height() == base)
    assert area.height() == base, area.height()

    # 另一向：页面藏着时在小窗里放进八份，回来框区要长高、每一份都露出来
    win._go("home")                                                             # noqa: SLF001
    _pump(0.3)
    win._dock.open_for("check", win._eye)                                       # noqa: SLF001
    _pump(0.3)
    box.add_paths(_files(tmp_path, 8, "b"))
    _pump(0.3)
    win._dock.close_dock()                                                      # noqa: SLF001
    _pump(0.3)
    win._go("check")                                                            # noqa: SLF001
    deadline = time.time() + 20
    while page.is_box_check_running() and time.time() < deadline:
        _pump(0.1)
    _pump_until(lambda: area.height() > base)
    assert area.height() > base, area.height()
    assert not box._list.verticalScrollBar().isVisible()                        # noqa: SLF001


# ================================================================ checkui-3：网页版文件夹一份一份传

HTTPS = "https://testserver"


def _web(settings: dict | None = None):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from web.server import testing

    app, _fake = testing.make_app(settings=settings)
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client)
    assert resp.status_code == 200, resp.text
    return app, client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_check_meta_hands_the_browser_the_upload_limit_its_sentence_and_the_folder_skips() -> None:
    from bll.check import orchestrate as orc
    from bll.sources.scanner import skip_patterns
    from web.server import staging

    _app, client, _h = _web({"uploads": {"max_mb": 3}})
    with client:
        got = client.get("/api/check/meta").json()
    assert got["upload_max_bytes"] == 3 * 1024 * 1024
    assert got["said"]["too_large"] == staging.TOO_LARGE.format(mb=3)
    assert got["folder_skip"] == list(skip_patterns()) and "*.bak" in got["folder_skip"]
    # 「X」没传上去：原因——浏览器只填空、不拼字
    assert got["said"]["upload_failed"].replace("{name}", "a.3dm").replace("{why}", "太大") == \
        orc.box_upload_failed("a.3dm", "太大")


def test_a_too_large_upload_is_refused_with_the_same_sentence_the_meta_hands_out() -> None:
    _app, client, h = _web({"uploads": {"max_mb": 1}})
    with client:
        meta = client.get("/api/check/meta").json()
        got = client.post("/api/uploads", params={"name": "大模型.3dm"}, content=b"x" * (1024 * 1024 + 10), headers=h)
    assert got.status_code == 400
    assert got.json()["detail"] == meta["said"]["too_large"]


def test_the_folder_route_keeps_the_drawing_and_drops_its_backup() -> None:
    """服务端照旧是挑哪几份算单据的那一个（浏览器先不传只是省流量）：CAD 的 .bak、锁文件当场从暂存里删掉。"""
    from bll.config import data_root

    _app, client, h = _web()
    dwg = b"AC1032" + b"\x00" * 64
    with client:
        tokens = {}
        for name, data in (("加工图.dwg", dwg), ("加工图.bak", dwg), ("~$尺寸表.xlsx", b"lock")):
            got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
            assert got.status_code == 200, got.text
            tokens[name] = got.json()["token"]
        got = client.post("/api/check/folder", headers=h, json={"folder": "图纸", "entries": [
            {"token": tokens[n], "rel": f"图纸子目录/{n}"} for n in tokens]}).json()
    assert [k["name"] for k in got["keep"]] == ["加工图.dwg"]
    assert got["note"] == "文件夹「图纸」里收进 1 份单据"
    # 暂存里一个号一个目录：收下的那一份还在，不收的当场删掉（服务器上不留没人用的 .bak）
    assert list(data_root().rglob(tokens["加工图.dwg"]))
    assert not list(data_root().rglob(tokens["加工图.bak"]))
    assert not list(data_root().rglob(tokens["~$尺寸表.xlsx"]))


def _client_src(rel: str) -> str:
    return (ROOT / "web" / "client" / "src" / rel).read_text(encoding="utf-8")


def _function_body(src: str, head: str) -> str:
    start = src.index(head)
    end = src.index("\n}\n", start)
    return src[start:end]


def test_both_folder_paths_upload_one_by_one_and_go_through_check_folder() -> None:
    """菜单「整个文件夹都放进来…」与拖进来的文件夹走同一条：一份一份传（`uploadEach`）、先不传对得上跳过模式的、
    传不上的点名（`upload_failed` 那一句）、传成的交给 check/folder；那一条没成把传成的删掉。原先两条都是整批一起传。"""
    page = _client_src("pages/CheckPage.vue")
    folder = _function_body(page, "async function uploadFolder(")
    dropped = _function_body(page, "async function uploadDroppedFolder(")
    items = _function_body(page, "async function uploadFolderItems(")
    for body in (folder, dropped):
        assert "uploadFolderItems(" in body and "uploadFiles(" not in body
    for needle in ("uploadEach(", "skippedByName(", "folder_skip", "'check/folder'", "uploadFailed(", "dropStaged("):
        assert needle in items, needle
    loose = _function_body(page, "async function uploadInto(")
    assert "uploadEach(" in loose and "uploadFiles(" not in loose
    limit = _function_body(page, "function uploadLimit(")
    assert "upload_max_bytes" in limit and "too_large" in limit
    # 字从服务端来：这几条路上不拼中文（只拿空格把几句接起来）——注释以外一个汉字都没有
    for body in (folder, dropped, items, loose, limit, _function_body(page, "function uploadFailed(")):
        code = "\n".join(line.split("//", 1)[0] for line in body.splitlines())
        assert not any("一" <= ch <= "鿿" for ch in code), code


def _esbuild() -> list[str] | None:
    node = shutil.which("node")
    script = ROOT / "web" / "client" / "node_modules" / "esbuild" / "bin" / "esbuild"
    if not node or not script.is_file():
        return None
    return [node, str(script)]


def test_the_browser_skips_exactly_the_names_the_scanner_skips(tmp_path) -> None:
    """浏览器先不传的那几份，得正是服务端扫文件夹会跳过的那几份（`uploads.skippedByName` 对 `scanner._should_skip_file`）：
    浏览器多跳一份就是一份单据悄悄没进框。拿 node 跑一遍 uploads.ts 里那两个函数。"""
    from bll.sources import scanner

    cmd = _esbuild()
    if cmd is None:
        pytest.skip("没有 node / esbuild（web/client 没装依赖）")
    src = _client_src("uploads.ts")
    code = (_function_body(src, "export function skippedByName(") + "\n}\n"
            + _function_body(src, "function globRegExp(") + "\n}\n")
    patterns = list(scanner.skip_patterns()) + ["[!a]*.x", "data?.csv", "*[0-9].old", "[abc", "a[]]b"]
    names = ["示范区平立面_0930.bak", "A.BAK", "x.Sv$", "x.dwl", "x.DWL2", "x.dwl3", "bak.dwg", "Thumbs.db", "thumbs.DB",
             "~$天津武清区示范区.xlsx", ".~lock.合同.xlsx#", "x.tmp", "x.tmpx", "b.x", "a.x", "data1.csv", "data12.csv",
             "v1.old", "v.old", "[abc", "a]b", "ab", ".DS_Store", "加工图.dwg", "第一批东立面，下沉庭院加工图.bak"]
    harness = (code.replace("export function", "function")
               + f"\nconst P = {json.dumps(patterns, ensure_ascii=False)};\nconst N = {json.dumps(names, ensure_ascii=False)};\n"
               + "const out = {};\nfor (const n of N) out[n] = P.map((p) => skippedByName(n, [p]));\n"
               + "console.log(JSON.stringify(out));\n")
    ts = tmp_path / "glob.ts"
    ts.write_text(harness, encoding="utf-8")
    js = tmp_path / "glob.mjs"
    subprocess.run(cmd + [str(ts), "--loader:.ts=ts", f"--outfile={js}"], check=True, capture_output=True, timeout=60)
    got = json.loads(subprocess.run([cmd[0], str(js)], check=True, capture_output=True, timeout=60,
                                    encoding="utf-8").stdout)
    for name in names:
        want = [scanner._should_skip_file(name, [p]) for p in patterns]                  # noqa: SLF001
        assert got[name] == want, (name, list(zip(patterns, got[name], want)))
