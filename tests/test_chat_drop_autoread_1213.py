"""放进对话的文件放进来就读；一次放进来的那一批能「新建文件夹放入」（2026-12-13 用户）。

用户原话：「再做一个改动，往AI对话框里面放文件的逻辑要和claude code类似，放进去就默认让ai读了，不需要用户去确认，
也不需要确认要不要存进哪一个库，后续agent来存就行。一次性放入的文件不管有多少个都要提供新建文件夹然后放入的快捷功能」。

锁这几件：
① 放进来就登记上云拿编号（原先卡片上「让 AI 读 / 解析入库… / 取消」三颗键撤了），不解析、不挂单；
② 一份接一份地放（`_register_queue`），不一份一条线程同时起；登记的结果记在放文件时那个会话名下；
③ 正在退出时排着的不再起；
④ （2026-12-14 改）放进来的先挂在输入框上面那一格：分几次放的攒在一起，叉能拿掉（排着的不传、放进对话的从名单拿掉），
   一颗「收入文件夹」（追加进已有 / 新建文件夹）都放完了才点得动、一起放进一个文件夹（压缩包是里面每一份），放进去照留在格里；
   发出那一句时随话摆进消息列，下面一行同一颗键；岗位用不了导入资料的不摆那颗键；
⑤ 卡片判档照旧按内容（sniff）。
原先这里的「解析入库之后自动核对」那几条（`test_chat_parse_relay_offscreen.py`）随「解析入库…」一起撤了。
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

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.sources import importer  # noqa: E402
from bll.sources.importer import ImportResult  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])

_XLS = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
        + "Workbook".encode("utf-16-le"))      # 目录里有 Workbook 流名 = 老版 Excel


@pytest.fixture
def app():
    return _app


@pytest.fixture(autouse=True)
def _flush_events_while_pages_live():
    """收尾时把排着的事件送完（页面还活着的时候）：「滚到底」排着 0 毫秒的定时器，留到下一条用例就碰到删掉的滚动条。"""
    yield
    for _ in range(3):
        _app.processEvents()


def _temp_db(monkeypatch, tmp_path) -> str:
    db_path = str(tmp_path / "drop.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    return db_path


def _file(tmp_path, name: str, data: bytes = _XLS) -> str:
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


_KEEP: list = []


def _page():
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._session_id = 3                                         # noqa: SLF001
    _KEEP.append(page)
    return page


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


def _counter_import(start: int = 31):
    ids = iter(range(start, start + 100))
    seen: list = []

    def fake(conn, path, **kw):
        seen.append((Path(path).name, kw.get("parse"), kw.get("order_id")))
        return ImportResult(True, next(ids), "登记了。")
    return fake, seen


def _bars(page) -> list:
    from ui.widgets.file_drop import FileBatchBar

    return page.findChildren(FileBatchBar)


def _bar_button(bar) -> QPushButton:
    return bar.findChild(QPushButton, "fileBatchNewFolder")


# ---------------------------------------------------------------- ① ② 放进来就读、一份接一份

def test_every_dropped_file_is_registered_at_once_without_parsing(tmp_path, monkeypatch):
    _temp_db(monkeypatch, tmp_path)
    fake, seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls"), _file(tmp_path, "乙.xls")])

    assert seen == [("甲.xls", False, None), ("乙.xls", False, None)]
    assert [r["file_id"] for r in page.context_files()] == [32, 31]
    assert all(r["batch"] for r in page.context_files())


def test_files_are_put_in_one_after_another_on_a_worker_thread(app, monkeypatch, tmp_path, no_slot_errors):
    """一次拖几份：一份接一份地登记（同时只跑一份），都跑在后台线程上；排着的卡片写「等着放进对话」。"""
    import time

    from activity import upload_tasks
    from ui.widgets.chat_attach_tray import TrayChip

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    lock = threading.Lock()
    state = {"now": 0, "max": 0}
    gui = threading.current_thread()
    threads: list = []
    ids = iter(range(41, 60))

    def slow(conn, path, **kw):
        threads.append(threading.current_thread() is gui)
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.08)
        with lock:
            state["now"] -= 1
        return ImportResult(True, next(ids), "登记了。")

    monkeypatch.setattr(importer, "import_file", slow)
    page = _page()
    paths = [_file(tmp_path, f"{i}.xls") for i in range(4)]
    page.offer_files(paths)
    chips = [c for c in page._tray.findChildren(TrayChip)]        # noqa: SLF001 - 2026-12-14 起先挂在输入框上面那一格
    assert [c._status.text() for c in chips][1:] == ["等着放进对话"] * 3   # noqa: SLF001
    _wait_idle(app, lambda: not page._register_queue and not page._register_busy   # noqa: SLF001
               and not upload_tasks.live_tasks())

    assert state["max"] == 1, f"同时登记了 {state['max']} 份"
    assert threads == [False] * 4, "登记跑在界面线程上了"
    assert sorted(r["file_id"] for r in page.context_files()) == [41, 42, 43, 44]
    assert page._imports_in_flight.get(3) == 0                   # noqa: SLF001


def test_results_follow_the_session_the_file_was_dropped_in(app, monkeypatch, tmp_path, no_slot_errors):
    """还在传时人换了会话：文件编号记在放文件的那个会话名下。"""
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()

    def slow(conn, path, **kw):
        gate.wait(5)
        return ImportResult(True, 31, "登记了。")

    monkeypatch.setattr(importer, "import_file", slow)
    page = _page()                                   # 会话 3
    src = _file(tmp_path, "料单.xls")
    page.offer_files([src])
    page._session_id = 4                             # 传的这一阵换到了会话 4   # noqa: SLF001
    gate.set()
    _wait_idle(app, lambda: not page._register_busy and not upload_tasks.live_tasks())   # noqa: SLF001

    assert page._session_files.get(3) == [{"file_id": 31, "name": "料单.xls", "seq": 0}]   # noqa: SLF001
    assert not page._session_files.get(4), "文件记到了换过去的那个会话名下"          # noqa: SLF001


# ---------------------------------------------------------------- ③ 退出

def test_queued_files_do_not_start_once_the_window_is_quitting(app, monkeypatch, tmp_path, no_slot_errors):
    """关窗那一刻壳层打开「正在退出」开关：前一份跑完时排着的那几份不再起。"""
    from activity import brain_tasks, upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()
    ran: list = []

    def gated(conn, path, **kw):
        gate.wait(5)
        ran.append(Path(path).name)
        return ImportResult(True, 31, "登记了。")

    monkeypatch.setattr(importer, "import_file", gated)
    page = _page()
    page.offer_files([_file(tmp_path, "a.xls"), _file(tmp_path, "b.xls"), _file(tmp_path, "c.xls")])
    monkeypatch.setattr(brain_tasks, "_QUITTING", True)
    gate.set()
    _wait_idle(app, lambda: not page._register_busy and not upload_tasks.live_tasks())   # noqa: SLF001
    _wait_idle(app, lambda: False, ms=200)

    assert ran == ["a.xls"], ran
    assert not page._register_queue                              # noqa: SLF001
    assert page._imports_in_flight.get(3) == 0                   # noqa: SLF001


# ---------------------------------------------------------------- ④ 先挂在输入框上面、能拿掉、一起收入文件夹（2026-12-14）
#
# 用户 2026-12-14：「放进会话的文件没法删除，也没法一起放进文件夹，默认应该是一次性放很多，然后一起放入。」
# 原先每放一次一批、一批下面一颗「新建文件夹放入」；现在放进来的先挂在输入框上面那一格（`AttachTray`），分几次放的都攒在一起，
# 一颗「收入文件夹」（追加进已有 / 新建文件夹）把这几份一起放进一个文件夹；发出那一句时随话摆进消息列，下面一行同一颗键。

def _fake_put(monkeypatch, calls: list, *, ok: bool = True):
    from bll.formats import to_folder

    def put(conn, files, made, *, order_id=None, new_order=None, progress=None, **_kw):
        calls.append({"ids": [f.file_id for f in files], "names": [f.shown() for f in files],
                      "made": list(made), "new_order": new_order, "order_id": order_id})
        return to_folder.Packed(ok, "已新建订单「JX1」，放进 2 份文件。" if ok else "新建没成：库里出错。")

    monkeypatch.setattr(to_folder, "put_all_into_folder", put)


def _answer_new_folder(monkeypatch, fields: dict | None):
    from activity import save_to_folder

    monkeypatch.setattr(save_to_folder, "_ask_new_folder", lambda page, customers: fields)


def _tray_button(page) -> QPushButton:
    return page._tray.findChild(QPushButton, "trayIntoFolder")    # noqa: SLF001


def _chips(page) -> list:
    from ui.widgets.chat_attach_tray import TrayChip

    return [c for c in page._tray.findChildren(TrayChip) if c.parent() is not None]   # noqa: SLF001


def test_drops_in_several_goes_wait_together_above_the_input(tmp_path, monkeypatch):
    """分两次放的三份都挂在输入框上面那一格里，一颗「收入文件夹」；还没发出去，消息列里没有卡片、也没有那一行。"""
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    page.offer_files([_file(tmp_path, "乙.xls"), _file(tmp_path, "丙.xls")])

    assert [c.name() for c in _chips(page)] == ["甲.xls", "乙.xls", "丙.xls"]
    assert not page._tray.isHidden()                             # noqa: SLF001
    btn = _tray_button(page)
    assert btn.text() == "收入文件夹" and btn.isEnabled() and not btn.isHidden()
    assert _bars(page) == [], "还没发出去就摆了那一行"
    assert all(r["batch"] for r in page.context_files()), "分几次放的不是同一批"


def test_the_folder_button_waits_until_every_file_is_in(app, monkeypatch, tmp_path, no_slot_errors):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()
    ids = iter([51, 52])

    def gated(conn, path, **kw):
        gate.wait(5)
        return ImportResult(True, next(ids), "登记了。")

    monkeypatch.setattr(importer, "import_file", gated)
    page = _page()
    page.offer_files([_file(tmp_path, "a.xls"), _file(tmp_path, "b.xls")])
    assert not _tray_button(page).isEnabled(), "还在传就点得动了"
    gate.set()
    _wait_idle(app, lambda: not page._register_busy and not page._register_queue   # noqa: SLF001
               and not upload_tasks.live_tasks())
    assert _tray_button(page).isEnabled()


def test_new_folder_puts_every_waiting_file_into_one_new_order(tmp_path, monkeypatch):
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import(61)
    monkeypatch.setattr(importer, "import_file", fake)
    calls: list = []
    _fake_put(monkeypatch, calls)
    fields = {"customer": "山东冠鲁", "order_no": "", "project_name": "一期", "order_date": "", "delivery_date": ""}
    _answer_new_folder(monkeypatch, fields)
    page = _page()
    page.offer_files([_file(tmp_path, "合同.xls")])
    page.offer_files([_file(tmp_path, "料单.xls")])

    said = page._tray_into_folder("new")                         # noqa: SLF001

    assert calls == [{"ids": [61, 62], "names": ["合同.xls", "料单.xls"], "made": [],
                      "new_order": fields, "order_id": None}]
    assert "放进 2 份文件" in said and page._tray._said.text() == said   # noqa: SLF001
    assert len(_chips(page)) == 2, "放进文件夹之后照留在格里（人可能接着问这几份）"


def test_into_an_existing_folder_puts_them_into_the_picked_order(tmp_path, monkeypatch):
    from activity import save_to_folder

    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import(61)
    monkeypatch.setattr(importer, "import_file", fake)
    calls: list = []
    _fake_put(monkeypatch, calls)
    monkeypatch.setattr(save_to_folder, "_ask_folder", lambda page, orders: 9)
    page = _page()
    page.offer_files([_file(tmp_path, "合同.xls"), _file(tmp_path, "料单.xls")])
    page._tray_into_folder("existing")                           # noqa: SLF001
    assert calls and calls[0]["order_id"] == 9 and calls[0]["ids"] == [61, 62]


def test_the_menu_has_existing_and_new_and_new_only_when_allowed(tmp_path, monkeypatch):
    from bll.formats import to_folder

    _temp_db(monkeypatch, tmp_path)
    page = _page()
    names = [a.text() for a in page.show_tray_folder_menu().actions()]
    assert names == ["追加进已有", "新建文件夹"]
    monkeypatch.setattr(to_folder, "can_new_folder", lambda ident=None: False)
    assert [a.text() for a in page.show_tray_folder_menu().actions()] == ["追加进已有"]


def test_cancelling_puts_nothing_and_the_button_comes_back(tmp_path, monkeypatch):
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    calls: list = []
    _fake_put(monkeypatch, calls)
    _answer_new_folder(monkeypatch, None)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    page._tray_into_folder("new")                                # noqa: SLF001

    assert calls == []
    assert page._tray._said.text() == "没有存进文件夹。"          # noqa: SLF001
    assert _tray_button(page).isEnabled()


def test_a_failed_put_leaves_the_button_usable(tmp_path, monkeypatch):
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    calls: list = []
    _fake_put(monkeypatch, calls, ok=False)
    _answer_new_folder(monkeypatch, {"customer": "甲"})
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    page._tray_into_folder("new")                                # noqa: SLF001

    assert len(calls) == 1 and "新建没成" in page._tray._said.text()   # noqa: SLF001
    assert _tray_button(page).isEnabled()


def test_an_archive_puts_every_member(tmp_path, monkeypatch):
    """压缩包登记时拆成里面每一份（`importer._import_archive`）：收入文件夹放进去的是里面每一份。"""
    _temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "import_file",
                        lambda conn, path, **kw: ImportResult(True, 71, "拆开登记了 2 份。",
                                                              file_ids=[71, 72], file_names=["甲.xls", "乙.pdf"]))
    calls: list = []
    _fake_put(monkeypatch, calls)
    _answer_new_folder(monkeypatch, {"customer": "甲"})
    page = _page()
    page.offer_files([_file(tmp_path, "下单资料.zip", b"PK\x03\x04")])
    page._tray_into_folder("new")                                # noqa: SLF001

    assert calls[0]["ids"] == [71, 72] and calls[0]["names"] == ["甲.xls", "乙.pdf"]


def test_nothing_put_in_means_nothing_to_file(tmp_path, monkeypatch):
    """一份都没放成（没有编号）：那颗键点不动，那一块写原因。"""
    _temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(importer, "import_file", lambda conn, path, **kw: ImportResult(False, None, "坏了。"))
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    assert not _tray_button(page).isEnabled()
    assert _chips(page)[0]._status.text()                        # noqa: SLF001


def test_the_cross_takes_a_file_back_out_of_the_conversation(tmp_path, monkeypatch):
    """叉：放进对话的从这个对话的文件名单里拿掉（模型看不见它了），那张藏着的卡片一起扔掉；库里那一行不删。"""
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import(81)
    monkeypatch.setattr(importer, "import_file", fake)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls"), _file(tmp_path, "乙.xls")])
    first = page._tray_items[3][0]                               # noqa: SLF001

    page._on_tray_remove(first.key)                              # noqa: SLF001

    assert [c.name() for c in _chips(page)] == ["乙.xls"]
    assert [r["file_id"] for r in page.context_files()] == [82]
    assert first.card is None


def test_the_cross_on_a_queued_file_means_it_is_never_put_in(app, monkeypatch, tmp_path, no_slot_errors):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    _temp_db(monkeypatch, tmp_path)
    gate = threading.Event()
    ran: list = []

    def gated(conn, path, **kw):
        gate.wait(5)
        ran.append(Path(path).name)
        return ImportResult(True, 91 + len(ran), "登记了。")

    monkeypatch.setattr(importer, "import_file", gated)
    page = _page()
    page.offer_files([_file(tmp_path, "a.xls"), _file(tmp_path, "b.xls")])
    page._on_tray_remove(page._tray_items[3][1].key)             # noqa: SLF001 - b 还排着
    gate.set()
    _wait_idle(app, lambda: not page._register_busy and not page._register_queue   # noqa: SLF001
               and not upload_tasks.live_tasks())
    assert ran == ["a.xls"]
    assert page._imports_in_flight.get(3) == 0                   # noqa: SLF001


def test_sending_moves_the_waiting_files_into_the_conversation(tmp_path, monkeypatch):
    """发出那一句：那一格里的几份摆进消息列（本机文件一份一张卡片、库里的文件一行），下面一行「收入文件夹」，那一格清空。
    消息列里卡片上的叉同样从对话里拿掉这一份。"""
    from ui.widgets.file_drop import FileDropCard

    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import(31)
    monkeypatch.setattr(importer, "import_file", fake)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls"), _file(tmp_path, "乙.xls")])
    page.on_library_files_dropped([{"id": 7, "name": "老合同.pdf"}])
    assert len(_chips(page)) == 3

    page._attach_tray(3)                                         # noqa: SLF001

    assert page._tray.isHidden() and _chips(page) == []          # noqa: SLF001
    shown = [page._messages.itemAt(i).widget() for i in range(page._messages.count())]   # noqa: SLF001
    cards = [w for w in shown if isinstance(w, FileDropCard)]
    assert [c.path().rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for c in cards] == ["甲.xls", "乙.xls"]
    bars = _bars(page)
    assert len(bars) == 1 and len(bars[0].entries) == 3
    assert bars[0].findChild(QPushButton, "fileBatchNewFolder").text() == "收入文件夹"
    assert {r["file_id"] for r in page.context_files()} == {31, 32, 7}

    cards[0].remove_requested.emit()
    assert {r["file_id"] for r in page.context_files()} == {32, 7}


def test_waiting_files_belong_to_the_conversation_they_were_dropped_in(tmp_path, monkeypatch):
    """换个对话：那一格照那个对话重摆（这一个的不摆到那一个里）；回来还在。挂着没发的文件时不算「对话闲着」。"""
    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    assert not page.assist_idle()
    page._session_id = 4                                         # noqa: SLF001
    page._render_tray()                                          # noqa: SLF001
    assert _chips(page) == [] and page._tray.isHidden()          # noqa: SLF001
    page._session_id = 3                                         # noqa: SLF001
    page._render_tray()                                          # noqa: SLF001
    assert [c.name() for c in _chips(page)] == ["甲.xls"]


def test_no_folder_button_for_someone_who_cannot_import(tmp_path, monkeypatch):
    from bll.auth import features

    _temp_db(monkeypatch, tmp_path)
    fake, _seen = _counter_import()
    monkeypatch.setattr(importer, "import_file", fake)
    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key, *a, **k: False if key == "orders.import" else real(key, *a, **k))
    page = _page()
    page.offer_files([_file(tmp_path, "甲.xls")])
    assert _tray_button(page).isHidden()
    assert page.context_files(), "收不了文件夹也照样放进对话"


# ---------------------------------------------------------------- ⑤ 判档

def test_card_sniffs_by_content(monkeypatch, tmp_path):
    """卡片判档走 sniff（不再 pdfplumber）；没有后缀的图纸按魔数分 dwg / dxf。"""
    import bll.parsers.registry as registry
    from bll.widgets.chat_text import sniff_fmt
    from ui.widgets.file_drop import FileDropCard, describe_file

    def boom(*_a, **_k):
        raise AssertionError("卡片又走了 registry.detect_format（pdfplumber）")

    monkeypatch.setattr(registry, "detect_format", boom)
    src = _file(tmp_path, "26.8.13山东冠鲁料单.xls")
    assert sniff_fmt(src) == "xls"
    card = FileDropCard(src)
    assert card.fmt == "xls" and "老版 Excel" in card.detail

    dwg = tmp_path / "图纸_无后缀"
    dwg.write_bytes(b"AC1032" + b"\x00" * 64)
    assert sniff_fmt(dwg) == "dwg"
    assert describe_file(dwg)[2].startswith("DWG 图纸")


def test_vector_drawing_pdf_cannot_be_parsed_into_an_empty_task_sheet():
    """矢量图纸 PDF 有中文名、不能解析入库（判成 pdf_text 会被当任务单解析，存出空壳；网页版「解析入库」照它灰着）。"""
    from bll.widgets.chat_text import FMT_ZH, can_parse

    for fmt in ("pdf_vector", "pdf_scan_marked"):
        assert fmt in FMT_ZH
        assert can_parse(fmt) is False


def test_a_text_file_that_talks_about_dxf_is_not_called_a_drawing(tmp_path):
    """sniff 认 DXF 只看几个词：讲 CAD 的 md 会被认成图纸。卡片要见到组码结构才叫 DXF。"""
    from bll.widgets.chat_text import FMT_ZH, can_parse, sniff_fmt

    md = tmp_path / "CAD通道装机指引.md"
    md.write_text("# CAD 通道\n\nDXF 的 SECTION 里有 HEADER 与 ENTITIES 两段，AutoCAD 会写 $ACADVER。\n",
                  encoding="utf-8")
    assert sniff_fmt(md) == "text"
    assert "text" in FMT_ZH and can_parse("text") is False

    dxf = tmp_path / "图纸_无后缀"
    dxf.write_text("  0\nSECTION\n  2\nHEADER\n  9\n$ACADVER\n  1\nAC1032\n  0\nENDSEC\n  0\nEOF\n",
                   encoding="utf-8")
    assert sniff_fmt(dxf) == "dxf"
    crlf = tmp_path / "图纸_crlf.dxf"
    crlf.write_bytes(b"0\r\nSECTION\r\n2\r\nENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n")
    assert sniff_fmt(crlf) == "dxf"
