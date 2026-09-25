"""P4 改版对抗式复核（2026-09-24）逮到的、落在快速跳转 / 侧栏 / 查询层的那几条，逐条钉住。

- #22 / #33：快速跳转在结果回来之前就说「没有找到」——没查过的列表不许说没有（同「列不出 ≠ 没有」）；
  「X 列不出来」那行提示要一直摆到下一次结果回来。
- #23：上一个词（或打开窗口时那次空词查询）晚到的结果摆在新词下面、回车还能选中；
  清空输入框摆出来的是上一个词的结果而不是常用功能。
- #27：查询层把驱动 / SQLite 的英文原文（`database is locked`）摆给人看（铁律 6）。
- #28：Python 这边逐字比、SQL 的 LIKE 不分大小写，小写找不到；目录名命中把文件名命中挤没。
- #29：收养的查询线程挂到主窗口下面，主窗口析构时删一个还在跑的 QThread，进程 qFatal。
- #30：无边框模态窗，鼠标关不掉。
- #18：从明言AI 页出来、AI 开了 Excel，侧栏还亮着明言AI。
- #26 / #39：读不出账号模块 / 配置时头像块画成「本机 · 单机模式」（= 全权）。
- #32：窗口太窄自动收起时「展开侧栏」点了没反应，还把「人手收起」写进了配置。
- #35：单机 + 配着公司云库时，悬停还说「全功能可用」（公司库其实被登录闸挡着）。
- #40：「明言AI 不单独开窗」那句悬停说了一个当时没有的「双击桌面上的小眼睛」。P7 起眼睛上了桌面、
  双击真能开明言AI，泡也改叫「明言AI」，P9 按今天的真实行为把那句改回来（判据仍是「只说真有的入口」）。
"""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QWidget  # noqa: E402

import bll.search.quick as quick_mod  # noqa: E402
import ui.widgets.quick_switcher as qs_mod  # noqa: E402
from activity.nav_map import owner_of  # noqa: E402
from bll.search.quick import GENERIC_REASON, Hit, match_pages, search_local  # noqa: E402
from bll.store import db  # noqa: E402
from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in  # noqa: E402
from ui.widgets.quick_switcher import QuickSwitcher, _LocalSearchWorker  # noqa: E402
from ui.widgets.sidebar import Sidebar  # noqa: E402

_app = QApplication.instance() or QApplication([])

_ALL = ["home", "orders", "chat", "format", "check", "kb", "customers", "meetings", "settings"]


def _wait_until(cond, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    _app.processEvents()
    return bool(cond())


def _texts(dlg: QuickSwitcher) -> list[str]:
    return dlg.all_texts()


def _said_nothing_found(dlg: QuickSwitcher) -> bool:
    return any("没有找到" in t for t in _texts(dlg))


def _is_plain(text: str) -> bool:
    return not _pictograph_in(text) and not any(m in text for m in _MARKDOWN_MARKERS)


# ================================================================ #22 / #33 / #23 快速跳转


class _FakeConn:
    def close(self) -> None:
        pass


def test_nothing_found_waits_for_the_search_of_exactly_this_text(monkeypatch) -> None:
    """真走工作线程：打开窗口那次空词查询还没回来就打了「冠鲁」。

    期间一直是「正在查」，不说「没有找到」；空词那次晚到的常用功能不许摆在「冠鲁」下面、
    回车也选不中它；「冠鲁」那一次查成了、一条都没有，才说「没有找到」。
    """
    gates = {"": threading.Event(), "冠鲁": threading.Event()}
    results = {"": ([Hit("常用功能", "动作-空", page="check")], []), "冠鲁": ([], [])}
    calls: list[str] = []

    def fake_search(conn, text, *, per_group=6):  # noqa: ARG001
        calls.append(text)
        gates[text].wait(5)
        return results[text]

    monkeypatch.setattr(quick_mod, "search_local", fake_search)
    monkeypatch.setattr(db, "connect", lambda *a, **k: _FakeConn())
    monkeypatch.setattr(qs_mod, "search_setting",
                        lambda key: 30 if key == "debounce_ms" else 6)

    dlg = QuickSwitcher(pages=[], run_search=True)
    dlg.show()
    try:
        assert _wait_until(lambda: calls == [""]), calls
        dlg._input.setText("冠鲁")                                     # noqa: SLF001
        assert not _said_nothing_found(dlg), _texts(dlg)
        assert any("正在查「冠鲁」" in t for t in _texts(dlg)), _texts(dlg)

        # 防抖到点：上一次还在跑，排队
        assert _wait_until(lambda: dlg._pending == "冠鲁")              # noqa: SLF001
        assert not _said_nothing_found(dlg), _texts(dlg)

        # 空词那次晚到：存着，不摆、不许回车选中
        gates[""].set()
        assert _wait_until(lambda: calls == ["", "冠鲁"]), calls
        assert "动作-空" not in dlg.visible_titles(), dlg.visible_titles()
        dlg._accept_current()                                          # noqa: SLF001
        assert dlg.choice() is None, "上一个词的结果被回车选中了"
        assert not _said_nothing_found(dlg), _texts(dlg)
        assert any("正在查「冠鲁」" in t for t in _texts(dlg)), _texts(dlg)

        # 「冠鲁」那一次查成了、一条都没有：这时才说没有
        gates["冠鲁"].set()
        assert _wait_until(lambda: dlg._worker is None)                # noqa: SLF001
        assert any("没有找到和「冠鲁」相关的东西" in t for t in _texts(dlg)), _texts(dlg)
        assert not any("正在查" in t for t in _texts(dlg)), _texts(dlg)

        # 清空：摆的是空词那次的常用功能
        dlg._input.setText("")                                         # noqa: SLF001
        assert dlg.visible_titles() == ["动作-空"], dlg.visible_titles()
    finally:
        for g in gates.values():
            g.set()
        _wait_until(lambda: dlg._worker is None)                       # noqa: SLF001
        dlg.reject()
        dlg.deleteLater()
        _app.processEvents()


def test_a_late_result_for_an_older_text_is_not_shown_under_the_new_text() -> None:
    """序号对得上、查的词却不是框里这个词（防抖还没到点又打了字）：不摆、不许选中。"""
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg._seq = 1                                                       # noqa: SLF001
    dlg._texts = {1: ""}                                               # noqa: SLF001
    dlg._input.setText("米兰")                                         # noqa: SLF001
    dlg._on_done(1, [Hit("常用功能", "动作-空", page="check")], [])     # noqa: SLF001
    assert dlg.visible_titles() == [], dlg.visible_titles()
    dlg._accept_current()                                              # noqa: SLF001
    assert dlg.choice() is None
    dlg.deleteLater()


def test_clearing_the_box_shows_the_common_actions_not_the_last_hits() -> None:
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg.set_results([Hit("常用功能", "看冠鲁的单", page="orders")])      # 空词：常用功能
    dlg._input.setText("冠鲁")                                         # noqa: SLF001
    dlg.set_results([Hit("资源", "歇甲庄村", page="orders", params={"order_no": "HT-1"})])
    assert dlg.visible_titles() == ["歇甲庄村"]
    dlg._input.setText("")                                             # noqa: SLF001
    assert dlg.visible_titles() == ["看冠鲁的单"], "清空之后摆的是上一个词的结果"
    dlg.deleteLater()


def test_nothing_found_only_after_this_text_was_searched() -> None:
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg._input.setText("冠鲁")                                         # noqa: SLF001
    assert not _said_nothing_found(dlg), "这个词一次都没查过，不许说没有"
    dlg.set_results([], [])
    assert _said_nothing_found(dlg), _texts(dlg)
    dlg._input.setText("冠鲁x")                                        # noqa: SLF001
    assert not _said_nothing_found(dlg), "「冠鲁」查过不等于「冠鲁x」查过"
    dlg.deleteLater()


def test_the_problems_note_stays_until_a_newer_result_replaces_it() -> None:
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg._input.setText("冠鲁")                                         # noqa: SLF001
    dlg.set_results([], ["订单列不出来：公司数据库要登录之后才能连"])
    note = dlg._note                                                   # noqa: SLF001
    assert not note.isHidden() and "列不出来" in note.text()
    assert not _said_nothing_found(dlg)
    dlg._input.setText("冠鲁鲁")                                       # noqa: SLF001
    assert not note.isHidden(), "打一个字就把「列不出来」藏了，库连不上看着像没有"
    assert not _said_nothing_found(dlg), _texts(dlg)
    dlg.set_results([], [])                                            # 新的一次查成了
    assert note.isHidden()
    assert _said_nothing_found(dlg)
    dlg.deleteLater()


def test_status_rows_are_plain_text() -> None:
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg._run_search = True                                             # noqa: SLF001 - 只为画出「正在查」
    dlg._inflight_text = "冠鲁"                                        # noqa: SLF001
    dlg._input.setText("冠鲁")                                         # noqa: SLF001
    texts = _texts(dlg) + [dlg._close_btn.toolTip()]                   # noqa: SLF001
    assert any("正在查" in t for t in texts)
    assert all(_is_plain(t) for t in texts if t), texts
    dlg._debounce.stop()                                               # noqa: SLF001
    dlg.deleteLater()


# ================================================================ #30 鼠标关得掉


def test_the_switcher_can_be_closed_with_the_mouse_and_esc_still_works() -> None:
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg.show()
    _app.processEvents()
    # 回车在输入框里、列表里什么都没有：不许替人点「关闭」（对话框的默认按钮那个坑）
    QTest.keyClick(dlg._input, Qt.Key.Key_Return)                       # noqa: SLF001
    _app.processEvents()
    assert not dlg.isHidden(), "输入框里回车把窗口关了"
    btn = dlg._close_btn                                               # noqa: SLF001
    assert not btn.isHidden() and btn.toolTip()
    btn.click()
    _app.processEvents()
    assert dlg.isHidden() and dlg.result() == QDialog.DialogCode.Rejected
    assert dlg.choice() is None
    dlg.deleteLater()

    esc = QuickSwitcher(pages=[], run_search=False)
    esc.show()
    _app.processEvents()
    QTest.keyClick(esc._input, Qt.Key.Key_Escape)                      # noqa: SLF001
    _app.processEvents()
    assert esc.isHidden() and esc.result() == QDialog.DialogCode.Rejected
    esc.deleteLater()
    _app.processEvents()


# ================================================================ #29 收养的线程不挂在任何父对象下面


def test_adopted_workers_are_unparented_and_delete_themselves() -> None:
    gate = threading.Event()

    class _Blocking(_LocalSearchWorker):
        def run(self) -> None:  # noqa: D102
            gate.wait(5)

    host = QWidget()
    dlg = QuickSwitcher(host, pages=[], run_search=False)
    worker = _Blocking(1, "冠鲁", 6, dlg)
    worker.done.connect(dlg._on_done)                                  # noqa: SLF001
    worker.finished.connect(dlg._on_finished)                          # noqa: SLF001
    dlg._worker = worker                                               # noqa: SLF001
    worker.start()
    try:
        assert _wait_until(worker.isRunning)
        adopted = dlg.adopt_workers(host)
        assert adopted == [worker]
        assert worker.parent() is None, "收养的线程挂在主窗口下面：主窗口析构会删掉一个还在跑的线程"
        assert dlg._worker is None                                     # noqa: SLF001
        # 对话框与「主窗口」都拆掉：线程没有父对象，照样跑着、进程不崩
        dlg.deleteLater()
        host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert worker.isRunning()
    finally:
        gate.set()
    assert worker.wait(5000)
    try:
        from shiboken6 import isValid
    except ImportError:                                               # Win7 的 PySide2
        from shiboken2 import isValid
    # 跑完自己 deleteLater（finished 是跨线程排队送来的）

    def _gone() -> bool:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return not isValid(worker)

    assert _wait_until(_gone, timeout=3)


def test_closing_the_switcher_cancels_a_debounce_that_has_not_fired(monkeypatch) -> None:
    """打了字、防抖还没到点就回车 / Esc：窗口收起之后不许再起一个挂在它下面的查询线程
    （紧接着对话框就拆了——拆一个还在跑的线程就是 #29 那个 qFatal）。"""
    started: list = []

    class _Sig:
        def connect(self, *_a) -> None:
            pass

    class _NoThread:                                                   # 记下「起了一次查询」，不真起线程
        done = _Sig()
        finished = _Sig()

        def __init__(self, _seq, text, *_a) -> None:
            started.append(text)

        def start(self) -> None:
            pass

        def isRunning(self) -> bool:
            return False

    monkeypatch.setattr(qs_mod, "_LocalSearchWorker", _NoThread)
    monkeypatch.setattr(qs_mod, "search_setting",
                        lambda key: 30 if key == "debounce_ms" else 6)
    dlg = QuickSwitcher(pages=[], run_search=False)
    dlg._run_search = True                                             # noqa: SLF001
    dlg.show()
    _app.processEvents()
    dlg._input.setText("冠鲁")                                         # noqa: SLF001
    assert dlg._debounce.isActive()                                    # noqa: SLF001
    dlg.reject()
    time.sleep(0.08)
    _app.processEvents()
    assert started == [], "窗口收起之后防抖到点，又起了一次查询"
    dlg.deleteLater()
    _app.processEvents()


# ================================================================ #27 原因只说中文人话


def test_driver_errors_become_a_fixed_chinese_reason(capsys) -> None:
    class _Locked:
        def execute(self, *_a, **_k):
            raise sqlite3.OperationalError("database is locked")

    hits, problems = search_local(_Locked(), "冠鲁")
    assert hits == [] and problems
    assert all("列不出来" in p and GENERIC_REASON in p for p in problems), problems
    assert not any("database is locked" in p for p in problems), problems
    assert "database is locked" in capsys.readouterr().err, "原文要进 stderr，排查时查得到"


def test_db_unavailable_keeps_its_chinese_reason_and_english_oserror_does_not() -> None:
    from bll.store.dbapi import DbUnavailable

    class _Down:
        def execute(self, *_a, **_k):
            raise DbUnavailable("公司数据库要登录之后才能连")

    _hits, problems = search_local(_Down(), "冠鲁")
    assert problems and all("公司数据库要登录之后才能连" in p for p in problems), problems

    class _Io:
        def execute(self, *_a, **_k):
            raise PermissionError(13, "Permission denied")

    _hits, problems = search_local(_Io(), "冠鲁")
    assert problems and all(GENERIC_REASON in p and "Permission" not in p for p in problems)


def test_worker_connect_error_in_english_is_not_shown(monkeypatch) -> None:
    def boom(*_a, **_k):
        raise PermissionError(13, "Permission denied: 'D:\\data\\erpf.db'")

    monkeypatch.setattr(db, "connect", boom)
    got = []
    worker = _LocalSearchWorker(1, "冠鲁", 6)
    worker.done.connect(lambda seq, hits, problems: got.append(problems))
    worker.run()
    assert got and all("列不出来" in p and "Permission" not in p for p in got[-1]), got


def test_a_system_error_carrying_the_chinese_data_path_is_not_shown(monkeypatch) -> None:
    """数据盘路径本身就是中文：「带中文就照说」会把系统原文连路径一起摆给人（复核 #27 补）。"""
    def boom(*_a, **_k):
        raise PermissionError(13, "Permission denied", "D:\\明之言ERPF系统_data\\erpf.db")

    monkeypatch.setattr(db, "connect", boom)
    got = []
    worker = _LocalSearchWorker(1, "冠鲁", 6)
    worker.done.connect(lambda seq, hits, problems: got.append(problems))
    worker.run()
    assert got and all(GENERIC_REASON in p and "Errno" not in p and "erpf.db" not in p
                       for p in got[-1]), got


def test_an_unexpected_worker_error_still_says_it_could_not_list(monkeypatch) -> None:
    """线程里别的异常也说「列不出来」+ 固定原因，不说「换个词再试试」（那会让人以为是词不对）。"""
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: object())   # 没有 close / execute
    got = []
    worker = _LocalSearchWorker(1, "冠鲁", 6)
    worker.done.connect(lambda seq, hits, problems: got.append(problems))
    worker.run()
    assert got and all("列不出来" in p and GENERIC_REASON in p for p in got[-1]), got


# ================================================================ #28 不分大小写、目录名不挤掉文件名


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def test_lower_case_finds_file_names_pages_and_actions(conn) -> None:
    import json

    conn.execute("INSERT INTO files(src_path, doc_kind) VALUES(?,?)",
                 (r"D:\客户\JX260801合同.xls", "contract"))
    conn.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
                 ("action", "看JX单", "", json.dumps({"page": "orders", "params": {}})))
    conn.commit()
    hits, problems = search_local(conn, "jx260801")
    assert not problems
    assert [h.title for h in hits if h.group == "文件"] == ["JX260801合同.xls"]
    hits, _ = search_local(conn, "jx")
    assert "看JX单" in [h.title for h in hits if h.group == "常用功能"]

    entries = [("excel", "Excel 编辑", ("表格",), ""), ("chat", "明言AI", ("AI", "对话"), "")]
    assert [h.page for h in match_pages("excel", entries)] == ["excel"]
    assert [h.page for h in match_pages("ai", entries)] == ["chat"]
    assert [h.page for h in match_pages("ＥＸＣＥＬ", entries)] == ["excel"], "全角也认"


def test_directory_matches_do_not_crowd_out_file_name_hits(conn) -> None:
    # 最早的那一份文件名里带「冠鲁」；之后 40 份都放在「冠鲁资料」目录下、文件名不带
    conn.execute("INSERT INTO files(src_path, doc_kind) VALUES(?,?)",
                 (r"D:\其他\冠鲁合同.xls", "contract"))
    for i in range(40):
        conn.execute("INSERT INTO files(src_path, doc_kind) VALUES(?,?)",
                     (rf"D:\冠鲁资料\料单{i:02d}.xls", "material_list"))
    conn.commit()
    hits, problems = search_local(conn, "冠鲁", per_group=6)
    assert not problems
    assert [h.title for h in hits if h.group == "文件"] == ["冠鲁合同.xls"]


# ================================================================ #18 过路页不挂在明言AI 上


def test_transient_page_after_chat_keeps_the_last_work_owner() -> None:
    assert owner_of("excel", "chat") == "orders", "明言AI 不当过路页的来处"
    assert owner_of("excel", "check") == "check"

    bar = Sidebar(pages=_ALL)
    bar.set_current("check")
    bar.set_current("chat")
    assert bar.current() == "chat"
    bar.set_current("excel")
    assert bar.current() == "check", "从明言AI 页出来开了 Excel，侧栏还亮着明言AI"
    assert bar.buttons["check"].isChecked() and not bar.buttons["chat"].isChecked()

    fresh = Sidebar(pages=_ALL)
    fresh.set_current("chat")
    fresh.set_current("form")
    assert fresh.current() == "orders", "没有来处时落在资源"


# ================================================================ #26 / #39 / #35 头像块


def test_identity_that_cannot_be_read_is_not_standalone(monkeypatch, capsys) -> None:
    import bll.auth.service as svc

    def broken():
        raise ValueError("auth.yaml 模板坏了")

    monkeypatch.setattr(svc, "load_auth_config", broken)
    bar = Sidebar(pages=_ALL)
    bar.refresh_identity()
    assert bar.account_text() != "本机" and "单机" not in bar.account_detail()
    assert "未登录" in bar.account_detail()
    assert not bar._account._signed_in, "读不出身份却画成已登录（单机 = 全权）"     # noqa: SLF001
    tip = bar._account.toolTip()                                                 # noqa: SLF001
    assert "账号与权限" in tip and "全功能可用" not in tip
    assert "ValueError" not in tip and _is_plain(tip)
    assert "ValueError" in capsys.readouterr().err


def test_standalone_tooltip_is_honest_about_the_company_database(monkeypatch) -> None:
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "load_auth_config", lambda: {"enabled": False})

    def no_network(*_a, **_k):
        raise AssertionError("侧栏刷身份不许去连库")

    monkeypatch.setattr(db, "connect", no_network)
    monkeypatch.setattr(db, "load_db_config", lambda: {"engine": "mysql", "host": "rds"})
    monkeypatch.setattr(db, "company_db_login_gate",
                        lambda cfg=None: "公司数据库要登录之后才能连。")
    bar = Sidebar(pages=_ALL)
    bar.refresh_identity()
    assert bar.account_text() == "本机" and bar.account_detail() == "单机模式"
    tip = bar._account.toolTip()                                                 # noqa: SLF001
    assert "全功能可用" not in tip, tip
    assert "公司数据库" in tip and "账号与权限" in tip and _is_plain(tip)

    # 单机 SQLite：本来就是全功能，那句话照说
    monkeypatch.setattr(db, "load_db_config", lambda: {"engine": "sqlite"})
    bar.refresh_identity()
    assert "全功能可用" in bar._account.toolTip()                                 # noqa: SLF001


# ================================================================ #32 窄窗自动收起时的那颗键


def test_expand_button_is_disabled_while_auto_folded_and_never_persists() -> None:
    bar = Sidebar(pages=_ALL)
    got: list = []
    bar.collapse_toggled.connect(got.append)
    bar.set_auto_folded(True)
    btn = bar._collapse_btn                                                      # noqa: SLF001
    assert bar.is_rail()
    assert not btn.isEnabled(), "窗口太窄时这颗键点了也展不开，不该亮着"
    assert "窗口太窄" in btn.toolTip() and _is_plain(btn.toolTip())
    btn.click()
    bar._on_collapse_clicked()                                                   # noqa: SLF001 - 程序化点也不许写
    assert got == [] and not bar.is_collapsed(), "自动收起时点一下，把「人手收起」存进了配置"
    bar.set_auto_folded(False)
    assert not bar.is_rail() and btn.isEnabled() and btn.toolTip() == "收起侧栏"
    btn.click()
    assert got == [True] and bar.is_collapsed(), "正常宽度下人手收起照旧存"


# ================================================================ #40 明言AI 不单独开窗那句悬停


def test_chat_window_tooltip_only_describes_what_exists() -> None:
    """意图一直是「只说今天真有的入口」，判据跟着真实行为走（P9 改）。

    P4 复核那会儿眼睛还在主窗口里、没有双击，所以删掉了「双击桌面上的小眼睛」；
    P7 起眼睛是桌面顶层窗，双击开明言AI（`EyeAssistant.double_clicked`），单击冒出来的泡
    也改叫「明言AI」——原先那句「选『对话』」反倒指向一个已经没有的泡了。
    """
    import re

    from ui.widgets.content_header import ContentHeader
    from ui.widgets.eye_assistant import EyeAssistant
    from ui.widgets.eye_bubbles import BUBBLES

    bar = Sidebar(pages=_ALL)
    menu = bar._build_nav_menu("chat")                                           # noqa: SLF001
    act = next(a for a in menu.actions() if "单独的窗口" in a.text())
    tip = act.toolTip()
    assert not act.isEnabled()
    assert "明言AI" in tip and _is_plain(tip), tip
    # 说到的每一条入口今天都真有：内容区顶上的开关、双击桌面上的眼睛、眼睛冒出来的泡
    assert "「明言AI」开关" in tip and hasattr(ContentHeader, "chat_toggled"), tip
    assert "双击桌面上的小眼睛" in tip and hasattr(EyeAssistant, "double_clicked"), tip
    named = re.findall(r"「([^」]+)」那个泡", tip)
    real = {label for _key, label, _why in BUBBLES}
    assert named and set(named) <= real, (named, real)
    assert "「对话」" not in tip, "眼睛的泡早就不叫「对话」了"
