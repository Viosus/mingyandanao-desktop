"""对话页「解析入库」之后的自动接力（2026-10-04 卡顿与瘦身 W06，实测 F7-2 / F6-3）。

原先 `_after_file_import`（界面线程）→ `_run_pipeline` 在界面线程上连库、`after_import(conn)` 不带单号：
一份 20 MB 的 DWG 落在最新那一单里时界面卡 27.5 秒（+968 MB），核对的还是**库里最新的那一单**；
连不上库时 `except OSError: return` 一个字不说。锁五件事：
① 核对的是这份文件**真正落到的那一单**（`result.order_id`），库里有更新的单也不去碰它；
② 先不挂单（`order_id` 为空）就不核对，如实说一句，绝不退回「最新那一单」；
③ 连不上库的原因写进对话；
④ `SYNC` 关掉（真线程）时，接力这一段在界面线程上一次库都不连，`after_import` 跑在后台线程上，
   结果回到界面线程才摆；
⑤ 卡片判档换成按内容判（sniff），「挂到哪一单」那扇窗直接用卡片判好的那一行，不再判第二遍。
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from bll.sources import importer  # noqa: E402
from bll.sources.importer import ImportResult  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.workflow import pipeline  # noqa: E402
from bll.workflow.pipeline import PipelineOutcome  # noqa: E402

_app = QApplication.instance() or QApplication([])

_XLS = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
        + "Workbook".encode("utf-16-le"))      # 目录里有 Workbook 流名 = 老版 Excel


@pytest.fixture
def app():
    return _app


def _temp_db(monkeypatch, tmp_path) -> str:
    db_path = str(tmp_path / "relay.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    return db_path


def _xls(tmp_path, name: str = "26.8.13山东冠鲁料单.xls") -> str:
    p = tmp_path / name
    p.write_bytes(_XLS)
    return str(p)


def _fake_import(order_id):
    def fake(conn, path, *, parse=True, order_id_=None, progress=None, **kw):
        return ImportResult(True, 31, "料单：已入库 3 行。", fmt="xls", doc_kind="material_list",
                            order_id=order_id, parsed=True)
    return fake


def _notices(page) -> list:
    return [w.text() for w in page.findChildren(QLabel) if w.objectName() == "noticeLine"]


@pytest.fixture(autouse=True)
def _flush_events_while_pages_live():
    """每条用例收尾时把排着的事件送完（页面还活着的时候）。

    对话页的「滚到底」排了一个 0 毫秒的定时器；conftest 收尾会把这条用例新冒出来的顶层窗
    deleteLater 掉，那个定时器要是留到下一条用例才触发，碰到的就是已经释放的滚动条——
    槽里抛异常，被下一条用例的 `no_slot_errors` 算成它的错（与本文件要验的事无关）。
    """
    yield
    for _ in range(3):
        _app.processEvents()


_KEEP: list = []


def _page():
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._session_id = 3                                         # noqa: SLF001
    _KEEP.append(page)
    return page


def test_relay_checks_the_order_the_file_landed_in(monkeypatch, tmp_path):
    _temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "import_file", _fake_import(7))
    checked: list = []

    def fake_after_import(conn, order_id=None):
        checked.append(order_id)
        return PipelineOutcome(steps=["已自动核对:这一单没有问题。"], suggestion="open_contract_form")

    monkeypatch.setattr(pipeline, "after_import", fake_after_import)
    # 「最新那一单」是 99：接力绝不许去碰它
    monkeypatch.setattr("bll.check.from_db.pick_order_id", lambda conn: 99)
    page = _page()
    src = _xls(tmp_path)
    page.offer_files([src])
    page._on_file_decided("parse", src)                          # noqa: SLF001

    assert checked == [7], checked
    assert "已自动核对:这一单没有问题。" in _notices(page)
    assert any(b.text() == "打开合同表单" for b in page.findChildren(QPushButton))


def test_not_attached_to_any_order_runs_no_check_and_says_so(monkeypatch, tmp_path):
    _temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "import_file", _fake_import(None))
    checked: list = []
    monkeypatch.setattr(pipeline, "after_import",
                        lambda conn, order_id=None: checked.append(order_id) or PipelineOutcome())
    page = _page()
    src = _xls(tmp_path)
    page.offer_files([src])
    page._on_file_decided("parse", src)                          # noqa: SLF001

    assert checked == [], "没挂单还去核对了（会退回到库里最新的那一单）"
    assert "这份文件没挂到任何一单，没有自动核对。" in _notices(page)


def test_db_down_reason_reaches_the_conversation(monkeypatch, tmp_path):
    """问「挂到哪一单」与导入那两趟连得上、接力那一趟连不上：原因原样写进对话（原先一个字不说）。"""
    from bll.store.dbapi import DbUnavailable

    db_path = str(tmp_path / "relay.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    calls = {"n": 0}

    def flaky(p=None):
        calls["n"] += 1
        if calls["n"] >= 3:
            raise DbUnavailable("连不上公司云库：网络不通")
        return real(db_path)

    monkeypatch.setattr(db_mod, "connect", flaky)
    monkeypatch.setattr(importer, "import_file", _fake_import(7))
    page = _page()
    src = _xls(tmp_path)
    page.offer_files([src])
    page._on_file_decided("parse", src)                          # noqa: SLF001

    said = [t for t in _notices(page) if "连不上公司云库：网络不通" in t]
    assert said and said[0].startswith("自动核对没做成"), _notices(page)
    assert "DbUnavailable" not in said[0]


def test_relay_runs_off_the_gui_thread_with_no_gui_connects(app, monkeypatch, tmp_path, no_slot_errors):
    import time

    from PySide6.QtCore import QElapsedTimer, QThread

    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    db_path = str(tmp_path / "relay.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    gui = threading.main_thread()
    connects: list = []

    def counted(p=None):
        connects.append(threading.current_thread() is gui)
        return real(db_path)

    monkeypatch.setattr(db_mod, "connect", counted)
    monkeypatch.setattr(importer, "import_file", _fake_import(7))
    ran_on: list = []

    def slow_after_import(conn, order_id=None):
        ran_on.append(threading.current_thread() is gui)
        time.sleep(0.2)
        return PipelineOutcome(steps=["已自动核对:这一单没有问题。"])

    monkeypatch.setattr(pipeline, "after_import", slow_after_import)
    page = _page()
    shown_on: list = []
    real_show = page._show_pipeline                              # noqa: SLF001
    monkeypatch.setattr(page, "_show_pipeline",
                        lambda outcome: (shown_on.append(QThread.currentThread() is app.thread()),
                                         real_show(outcome)))
    src = _xls(tmp_path)
    page.offer_files([src])
    page._on_file_decided("parse", src)                          # noqa: SLF001
    # 界面线程上只有问「挂到哪一单」之前列订单那一次（主线程连接复用池里拿，不是这次改动的射程）
    assert connects == [True], connects

    timer = QElapsedTimer()
    timer.start()
    while (upload_tasks.live_tasks() or not shown_on) and timer.elapsed() < 8000:
        app.processEvents()
        time.sleep(0.01)
    assert upload_tasks.wait_all(3000) is True
    for _ in range(5):
        app.processEvents()

    assert ran_on == [False], "after_import 跑在了界面线程上"
    assert connects == [True, False, False], f"导入与接力各连一次库、都不在界面线程上：{connects}"
    assert shown_on == [True], "结果没回到界面线程上摆"
    assert "已自动核对:这一单没有问题。" in _notices(page)


def test_card_sniffs_by_content_and_the_dialog_reuses_its_detail(monkeypatch, tmp_path):
    """卡片判档走 sniff（不再 pdfplumber）；「挂到哪一单」那扇窗拿卡片判好的那一行，不再判第二遍。"""
    from ui.widgets import file_drop
    from bll.widgets.chat_text import sniff_fmt
    from ui.widgets.file_drop import FileDropCard, describe_file

    import bll.parsers.registry as registry

    def boom(*_a, **_k):
        raise AssertionError("卡片又走了 registry.detect_format（pdfplumber）")

    monkeypatch.setattr(registry, "detect_format", boom)
    src = _xls(tmp_path)
    assert sniff_fmt(src) == "xls"
    card = FileDropCard(src)
    assert card.fmt == "xls" and card._parse_btn.isEnabled()     # noqa: SLF001
    assert "老版 Excel" in card.detail

    # 没有后缀的图纸：按魔数分 dwg / dxf
    dwg = tmp_path / "图纸_无后缀"
    dwg.write_bytes(b"AC1032" + b"\x00" * 64)
    assert sniff_fmt(dwg) == "dwg"
    assert describe_file(dwg)[2].startswith("DWG 图纸")

    page = _page()
    page.offer_files([src])
    calls: list = []
    real_describe = file_drop.describe_file
    monkeypatch.setattr(file_drop, "describe_file",
                        lambda p: calls.append(p) or real_describe(p))
    seen: dict = {}

    class _Dlg:
        def __init__(self, name, detail, **_kw):
            seen["detail"] = detail

        def exec(self):
            return 0                                 # 取消

    monkeypatch.setattr("ui.widgets.parse_target_dialog.ParseTargetDialog", _Dlg)
    page._exec_dialogs = True                                    # noqa: SLF001
    _temp_db(monkeypatch, tmp_path)
    page._on_file_decided("parse", src)                          # noqa: SLF001
    assert calls == [], "问「挂到哪一单」时又判了一遍"
    assert seen["detail"] == page.findChildren(FileDropCard)[-1].detail
    assert src not in page._drop_cards                           # noqa: SLF001


def test_vector_drawing_pdf_cannot_be_parsed_into_an_empty_task_sheet(tmp_path):
    """矢量图纸 PDF 有中文名、「解析入库」灰着（原先判成 pdf_text 会被当任务单解析，存出空壳）。"""
    from bll.widgets.chat_text import FMT_ZH as _FMT_ZH
    from ui.widgets.file_drop import _can_parse

    for fmt in ("pdf_vector", "pdf_scan_marked"):
        assert fmt in _FMT_ZH
        assert _can_parse(fmt) is False


# ---------------------------------------------------------------- 2026-10-04 复核补的三条

def _wait_idle(app, until, ms: int = 8000) -> None:
    import time

    from PySide6.QtCore import QElapsedTimer

    timer = QElapsedTimer()
    timer.start()
    while not until() and timer.elapsed() < ms:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        app.processEvents()


def test_results_follow_the_session_the_file_was_dropped_in(app, monkeypatch, tmp_path, no_slot_errors):
    """导入还在传时人换了会话：文件编号记在放文件的那个会话名下，核对结果不摆进新会话。"""
    import time

    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()
    fake = _fake_import(7)

    def slow_import(conn, path, **kw):
        gate.wait(5)
        return fake(conn, path, **kw)

    monkeypatch.setattr(importer, "import_file", slow_import)
    checked: list = []
    monkeypatch.setattr(pipeline, "after_import",
                        lambda conn, order_id=None: checked.append(order_id)
                        or PipelineOutcome(steps=["已自动核对:这一单没有问题。"]))
    page = _page()                                   # 会话 3
    src = _xls(tmp_path)
    page.offer_files([src])
    page._on_file_decided("parse", src)                          # noqa: SLF001
    page._session_id = 4                             # 传的这一阵换到了会话 4   # noqa: SLF001
    gate.set()
    _wait_idle(app, lambda: bool(checked) and not upload_tasks.live_tasks())
    time.sleep(0.05)
    _wait_idle(app, lambda: not upload_tasks.live_tasks())

    assert checked == [7], "核对照样跑（记录落库，核对页看得到）"
    assert page._session_files.get(3) == [{"file_id": 31, "name": Path(src).name, "seq": 0}]   # noqa: SLF001
    assert not page._session_files.get(4), "文件记到了换过去的那个会话名下"          # noqa: SLF001
    assert "已自动核对:这一单没有问题。" not in _notices(page), "核对结果摆进了别的会话"


def test_relays_run_one_at_a_time_and_one_per_order(app, monkeypatch, tmp_path, no_slot_errors):
    """连着几次解析入库：自动核对一次只跑一份（大图纸各吃近 1 GB），同一单排着的只留一份。"""
    import time

    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    lock = threading.Lock()
    state = {"now": 0, "max": 0}
    ran: list = []

    def slow_after_import(conn, order_id=None):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.15)
        with lock:
            state["now"] -= 1
        ran.append(order_id)
        return PipelineOutcome(steps=[f"已自动核对:第 {order_id} 单。"])

    monkeypatch.setattr(pipeline, "after_import", slow_after_import)
    page = _page()
    page._run_pipeline(7, "a.xls")                               # noqa: SLF001
    page._run_pipeline(7, "b.xls")                               # noqa: SLF001
    page._run_pipeline(8, "c.xls")                               # noqa: SLF001
    page._run_pipeline(7, "d.xls")                               # noqa: SLF001
    _wait_idle(app, lambda: len(ran) >= 3 and not page._relay_busy   # noqa: SLF001
               and not upload_tasks.live_tasks())

    assert state["max"] == 1, f"同时跑了 {state['max']} 份自动核对"
    assert ran == [7, 8, 7], ran
    assert not page._relay_queue                                 # noqa: SLF001
    assert _notices(page).count("已自动核对:第 7 单。") == 2


def test_quitting_drops_the_queued_relays(app, monkeypatch, tmp_path, no_slot_errors):
    """退出时任务被请停：排着的自动核对不再起（退出那一步等不到后来起的线程）。"""
    import time

    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    ran: list = []

    def slow_after_import(conn, order_id=None):
        time.sleep(0.2)
        ran.append(order_id)
        return PipelineOutcome(steps=["已自动核对:好。"])

    monkeypatch.setattr(pipeline, "after_import", slow_after_import)
    page = _page()
    page._run_pipeline(7, "a.xls")                               # noqa: SLF001
    page._run_pipeline(8, "b.xls")                               # noqa: SLF001
    assert upload_tasks.wait_all(None) is True       # 退出：请停全部并等到停
    _wait_idle(app, lambda: not page._relay_busy)                # noqa: SLF001
    time.sleep(0.3)
    _wait_idle(app, lambda: False, ms=200)

    assert ran == [7], ran
    assert not page._relay_queue and not upload_tasks.live_tasks()   # noqa: SLF001


def test_a_text_file_that_talks_about_dxf_is_not_called_a_drawing(tmp_path):
    """sniff 认 DXF 只看几个词：讲 CAD 的 md 会被认成图纸。卡片要见到组码结构才叫 DXF。"""
    from bll.widgets.chat_text import FMT_ZH as _FMT_ZH, sniff_fmt
    from ui.widgets.file_drop import _can_parse

    md = tmp_path / "CAD通道装机指引.md"
    md.write_text("# CAD 通道\n\nDXF 的 SECTION 里有 HEADER 与 ENTITIES 两段，AutoCAD 会写 $ACADVER。\n",
                  encoding="utf-8")
    assert sniff_fmt(md) == "text"
    assert "text" in _FMT_ZH and _can_parse("text") is False

    dxf = tmp_path / "图纸_无后缀"
    dxf.write_text("  0\nSECTION\n  2\nHEADER\n  9\n$ACADVER\n  1\nAC1032\n  0\nENDSEC\n  0\nEOF\n",
                   encoding="utf-8")
    assert sniff_fmt(dxf) == "dxf"
    crlf = tmp_path / "图纸_crlf.dxf"
    crlf.write_bytes(b"0\r\nSECTION\r\n2\r\nENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n")
    assert sniff_fmt(crlf) == "dxf"


def test_queued_relays_do_not_start_once_the_window_is_quitting(app, monkeypatch, tmp_path, no_slot_errors):
    """关窗那一刻壳层打开「正在退出」开关：前一份跑完时排着的那份也不再起。"""
    from activity import brain_tasks, upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()
    ran: list = []

    def gated_after_import(conn, order_id=None):
        gate.wait(5)
        ran.append(order_id)
        return PipelineOutcome(steps=["已自动核对:好。"])

    monkeypatch.setattr(pipeline, "after_import", gated_after_import)
    page = _page()
    page._run_pipeline(7, "a.xls")                               # noqa: SLF001
    page._run_pipeline(8, "b.xls")                               # noqa: SLF001
    monkeypatch.setattr(brain_tasks, "_QUITTING", True)
    gate.set()
    _wait_idle(app, lambda: not page._relay_busy and not upload_tasks.live_tasks())   # noqa: SLF001
    _wait_idle(app, lambda: False, ms=200)

    assert ran == [7], ran
    assert not page._relay_queue                                 # noqa: SLF001
