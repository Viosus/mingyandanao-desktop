"""第二轮 S4 提交前对抗式复核（2026-09-27，三个镜头 + 逐条实跑）逮到的那些，逐条锁定。

每一条都是「S4 那批用例全绿、而真跑坏着」的那一类：
- 核对页：程序退出时页面的子 QThread 还在跑（自动走 AI 之后一趟几十秒是常态）→ 0xC0000409；
  手动模式（框被浮层借走）下核对时按 × 拿掉一份，跑完那份又回来、× 点不动；
  AI 那条路出错之后框上一直挂着「正在读…」；
- 上传：`db.connect` 抛的不是 OSError（SQLite 那条路是 `sqlite3.OperationalError`）时线程带着异常死掉、
  页面上再没有一句话；取回云端文件时底栏写着「正在上传」；几条上传共用一枚圈、先完的把后完的灭掉；
  整批进度会倒退；
- 对话页：导入挪到线程上之后切会话，那张卡片已被 deleteLater，再碰就是 RuntimeError；
- 整理页：拿掉最后一份 / 拿掉空白表之后提示条还挂着上一份的话；
- 退出确认不提正在传的文件；`main._run_event_loop` 只等明言大脑那一份；
- `llm_available` 把「配置读不出」说成「缺 base_url / model」；`get_object` 流式那句没有用例钉；
- 两份同名文件在框里分不出来。
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 这一条用例建的主窗口，跑完就关（眼睛、泡、小窗是桌面上的顶层窗，关主窗口才收干净；照 test_eye_dock）
_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _window():
    from activity.main_window import MainWindow

    win = MainWindow()
    _OPEN.append(win)
    return win


# ---------------------------------------------------------------- 帮手

def _check_page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "s4_check.db")
    conn = db_mod.connect(db_path)
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def _csv(tmp_path, name: str) -> str:
    f = tmp_path / name
    f.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    return str(f)


def _no_threads(monkeypatch):
    from activity import check_activity as ca

    monkeypatch.setattr(ca._AiCheckWorker, "start", lambda self: None)     # noqa: SLF001
    monkeypatch.setattr(ca._BoxCheckWorker, "start", lambda self: None)    # noqa: SLF001


def _model(monkeypatch, ok: bool, why: str = "") -> None:
    from bll.ai import availability

    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (ok, why))


def _box_of(*paths: str):
    from bll.check.from_files import Box, BoxFile

    return Box(label="核对框 1", files=[BoxFile(path=p, fmt="csv", doc_kind="table", read=True, note="普通表格")
                                        for p in paths])


# ================================================================ 核对页：退出时收工人

def test_stop_workers_waits_for_a_running_worker_and_blocks_new_ones(monkeypatch, tmp_path) -> None:
    """页面的子 QThread 还在跑就析构页面 = 0xC0000409。`stop_workers` 请它停、等到停，之后不再起新的。"""
    import time

    from activity import check_activity as ca

    page = _check_page(monkeypatch, tmp_path)
    _model(monkeypatch, True)

    class _Slow(ca._AiCheckWorker):                                # noqa: SLF001
        def run(self):
            while not self.isInterruptionRequested():
                time.sleep(0.01)

    monkeypatch.setattr(ca, "_AiCheckWorker", _Slow)
    page._boxes[0].add_paths([_csv(tmp_path, "a.csv")])           # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001
    page.run_box_check()
    assert page.workers_running() is True
    page.stop_workers()
    assert page.workers_running() is False
    old = page._box_worker                                         # noqa: SLF001
    assert old is None or not old.isRunning()
    # 之后 `done` 排队回来想再起一个：不起（`finished` → `_clear_box_worker` 是排队送的，
    # 这里不转事件循环，槽位上可能还挂着刚停下的那条——看的是「没起新的」）
    assert "退出" in page.run_check(1)
    page._run_worker = None                                        # noqa: SLF001
    page._box_worker = None                                        # noqa: SLF001
    page._start_box_worker([], use_ai=False)                       # noqa: SLF001
    assert page._box_worker is None                                # noqa: SLF001
    assert page._run_worker is None                                # noqa: SLF001
    assert not page._debounce.isActive()                           # noqa: SLF001
    _app.processEvents()


def test_current_hint_is_the_hint_bar_text(monkeypatch, tmp_path) -> None:
    page = _check_page(monkeypatch, tmp_path)
    page._hint.setText("AI 正在看这些文件……")                     # noqa: SLF001
    assert page.current_hint() == "AI 正在看这些文件……"


# ================================================================ 核对页：手动模式下的作废与幽灵行

def test_manual_mode_voids_a_running_check_when_a_box_changes_and_asks_to_click_again(monkeypatch, tmp_path) -> None:
    """框被浮层借走（手动模式）：跑着的时候按 × 拿掉一份 → 那趟作废、AI 那种请它停、**不补跑**，
    话里不许承诺「再对一遍」；框从「正在读…」放下来。原先手动模式在这一步直接 return，跑完那份又回到框里。
    （2026-09-28 铁律 12：原先那句还接「改好之后再点一次「核对」」，是下一步，删了——只说作废。）"""
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckReport

    page = _check_page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    a, b = _csv(tmp_path, "a.csv"), _csv(tmp_path, "b.csv")
    page._boxes[0].add_paths([a, b])                               # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001
    page.set_auto_box_check(False)
    page.run_box_check()
    worker = page._box_worker                                      # noqa: SLF001
    asked: list[int] = []
    monkeypatch.setattr(worker, "requestInterruption", lambda: asked.append(1))

    ok, _said = page._boxes[0].remove_path(b)                      # noqa: SLF001
    assert ok
    assert page._box_worker_stale is True                          # noqa: SLF001
    assert asked == [1]
    assert page._box_rerun_pending is False, "手动模式不补跑"      # noqa: SLF001

    shown: list[bool] = []
    page.box_check_shown.connect(shown.append)
    res = AiCheckResult(boxes=[_box_of(a, b)], report=CheckReport(), ok=True)
    page._on_ai_checked([_box_of(a, b)], res, "")                  # noqa: SLF001
    assert shown == [False]
    hint = page._hint.text()                                       # noqa: SLF001
    assert "作废" in hint and "再对一遍" not in hint, hint
    assert "再点一次" not in hint, "不接下一步（铁律 12）"
    assert "正在读" not in page._boxes[0]._state.text()             # noqa: SLF001
    assert [r.path for r in page._boxes[0].rows()] == [a]          # noqa: SLF001
    page._clear_box_worker()                                       # noqa: SLF001
    assert not page._debounce.isActive()                           # noqa: SLF001


def test_a_result_only_lists_files_still_in_the_box(monkeypatch, tmp_path) -> None:
    """自动模式下模块那趟跑着时拿掉一份：结果回来只摆框里此刻还在的，不摆幽灵行。"""
    from schemas.order import CheckReport

    page = _check_page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, False, "没配密钥")
    a, b = _csv(tmp_path, "a.csv"), _csv(tmp_path, "b.csv")
    page._boxes[0].add_paths([a, b])                               # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001
    page.run_box_check()
    page._boxes[0].remove_path(b)                                  # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001
    page._on_box_checked([_box_of(a, b)], CheckReport(), "")       # noqa: SLF001
    assert [r.path for r in page._boxes[0].rows()] == [a]          # noqa: SLF001


def test_an_ai_failure_takes_the_boxes_out_of_reading(monkeypatch, tmp_path) -> None:
    page = _check_page(monkeypatch, tmp_path)
    _no_threads(monkeypatch)
    _model(monkeypatch, True)
    a = _csv(tmp_path, "a.csv")
    page._boxes[0].add_paths([a])                                  # noqa: SLF001
    page._debounce.stop()                                          # noqa: SLF001
    page.run_box_check()
    assert "正在读" in page._boxes[0]._state.text()                 # noqa: SLF001
    page._on_ai_checked([_box_of(a)], None, "AI 核对时出错了。")         # noqa: SLF001
    state = page._boxes[0]._state.text()                            # noqa: SLF001
    assert "正在读" not in state and "没核成" in state, state
    assert [r.path for r in page._boxes[0].rows()] == [a]          # noqa: SLF001
    page._on_box_checked([_box_of(a)], None, "读不出来")           # noqa: SLF001
    assert "正在读" not in page._boxes[0]._state.text()             # noqa: SLF001


# ================================================================ 框：幽灵行的 ×、同名文件

def test_clicking_the_close_on_a_ghost_row_drops_that_row(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    a, b = _csv(tmp_path, "a.csv"), _csv(tmp_path, "b.csv")
    box = CheckDropBox("核对框 1")
    box.add_paths([a])
    box.set_result("2 份文件", [(a, ""), (b, "")])                  # 结果摆了一份不在 _paths 里的
    assert len(box.rows()) == 2
    changed: list[int] = []
    box.changed.connect(lambda: changed.append(1))
    box._on_row_remove(b)                                          # noqa: SLF001
    assert [r.path for r in box.rows()] == [a]
    assert box._state.text() == "1 份文件"
    assert changed == [], "_paths 没变，不发 changed"
    box._on_row_remove(a)                                          # noqa: SLF001
    assert box.paths() == [] and changed == [1]


def test_rows_with_the_same_name_carry_the_path_in_the_tooltip(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    (tmp_path / "甲").mkdir()
    (tmp_path / "乙").mkdir()
    a, b = _csv(tmp_path / "甲", "料单.csv"), _csv(tmp_path / "乙", "料单.csv")
    c = _csv(tmp_path, "别的.csv")
    box = CheckDropBox("核对框 1")
    box.add_paths([a, b, c])
    box.set_result("3 份文件", [(a, ""), (b, ""), (c, "")])
    tips = {r.path: r._name.toolTip() for r in box.rows()}         # noqa: SLF001
    assert a in tips[a] and b in tips[b]
    assert c not in tips[c], "没撞名的不带路径"


# ================================================================ 上传：连库失败要说话、动词、共用一枚圈、不倒退

def test_a_non_oserror_from_db_connect_still_reaches_the_page(monkeypatch) -> None:
    from activity import upload_tasks
    from bll.store import db as db_mod

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db_mod, "connect", boom)
    failed: list[str] = []
    done: list = []
    task = upload_tasks.UploadTask(lambda conn, report: 1, label="正在导入")
    task.failed.connect(failed.append)
    task.done.connect(lambda *a: done.append(a))
    task.start()
    assert done == [] and len(failed) == 1
    assert "正在导入没做成" in failed[0] and "OperationalError" not in failed[0], failed


def test_the_footer_uses_the_task_label_as_the_verb(monkeypatch) -> None:
    """取回云端文件时圈旁边不许写「正在上传」：动词是任务的 label，走真信号、真底栏。"""
    from activity import upload_tasks
    from bll.store import db as db_mod
    from ui.widgets.footer_bar import FooterBar

    monkeypatch.setattr(db_mod, "connect", lambda *a, **k: _FakeConn())
    footer = FooterBar()
    task = upload_tasks.UploadTask(lambda conn, report: report(1, 4, "云端图纸.dwg") or 0, label="正在取回文件")
    task.progress.connect(footer.set_progress)
    task.start()
    assert ps.progress_text(footer).startswith("正在取回文件 云端图纸.dwg"), ps.progress_text(footer)
    assert footer._ring_text.toolTip().startswith("正在取回文件 云端图纸.dwg（")   # noqa: SLF001
    footer.set_progress(1, 4, "料单.xls")
    assert ps.progress_text(footer).startswith("正在上传 料单.xls"), "没给动词时仍是上传"


class _FakeConn:
    def close(self):
        pass


def test_the_shared_ring_is_not_cleared_while_another_upload_runs(monkeypatch) -> None:
    from activity import upload_tasks

    win = _window()
    win._footer.set_progress(1, 4, "a.xls")                        # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "正在上传")
    win._clear_progress_if_idle()                                  # noqa: SLF001
    assert ps.progress_showing(win._footer) is True                # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "")
    win._clear_progress_if_idle()                                  # noqa: SLF001
    assert ps.progress_showing(win._footer) is False               # noqa: SLF001
    page = win._pages["orders"]                                    # noqa: SLF001
    assert page.progress_done == win._clear_progress_if_idle       # noqa: SLF001


def test_import_paths_progress_never_goes_backwards_when_a_file_over_reports(tmp_path, monkeypatch) -> None:
    from bll.sources import importer

    a = tmp_path / "a.png"
    a.write_bytes(b"\x89PNG" + b"a" * 96)
    b = tmp_path / "b.png"
    b.write_bytes(b"\x89PNG" + b"b" * 96)

    class _Res:
        ok, parsed, message, cloud_note, order_id = True, False, "登记了", "", None

    def fake_import_file(conn, p, *, parse, customer, order_id, progress=None):
        if progress is not None:
            progress(150, 150)            # 真发出去的比开头 stat 到的 100 字节多
        return _Res()

    monkeypatch.setattr(importer, "import_file", fake_import_file)
    reports: list = []
    importer.import_paths(None, [str(a), str(b)], progress=lambda d, t, n: reports.append((d, t, n)))
    values = [d for d, _t, _n in reports]
    assert all(x <= y for x, y in zip(values, values[1:])), reports
    assert reports[-1] == (200, 200, "b.png")


# ================================================================ 对话页 / 整理页

def test_chat_after_import_survives_a_deleted_card(monkeypatch, tmp_path) -> None:
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001

    class _Gone:
        def set_result(self, said):
            raise RuntimeError("Internal C++ object already deleted")

    from activity.chat_activity import _TrayEntry

    remembered: list = []
    monkeypatch.setattr(page, "_remember_file_in",
                        lambda session, result, path, **kw: remembered.append((session, path)) or [])
    monkeypatch.setattr(page, "notify_stage_changed", lambda: None)
    monkeypatch.setattr(page, "_scroll_to_bottom", lambda: None)

    class _Res:
        parsed = False
        ok = True

    page._session_id = 7                                            # noqa: SLF001
    entry = _TrayEntry(key=1, path=str(tmp_path / "x.png"), name="x.png", session=7, card=_Gone(), sent=True)
    page._after_file_import(entry, _Res(), "已登记")                # noqa: SLF001
    assert remembered == [(7, str(tmp_path / "x.png"))], "卡片没了也要把文件记下来"
    assert entry.card is None and entry.state == "done"


def test_format_hint_returns_to_idle_after_the_last_file_is_removed(tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    p = tmp_path / "下单资料.txt"
    p.write_text("编号 C001 6451x1782 2 片\n", encoding="utf-8")
    page.open_path(str(p))
    page._hint.setText("库里的下单资料.txt 是文本，已收进「要转的文件」那个框")   # noqa: SLF001
    ok, _ = page._src_box.remove_path(str(p))                      # noqa: SLF001
    assert ok
    # 回到闲着的样子。2026-09-28 铁律 12 起闲着就是空的（原先回到 `_IDLE_HINT` 那句闲话，它删了）
    assert page._hint.text() == ""                                 # noqa: SLF001
    page.deleteLater()
    _app.processEvents()


def test_format_hint_says_the_blank_form_was_removed(tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    page._hint.setText("这张表读出来 2 行 × 4 列")                  # noqa: SLF001
    page._on_custom_template_changed()                             # noqa: SLF001
    # 意图：上一张表的那句结果不许还挂着（那句话此刻是假的），而「拿掉了」这件事本身
    # 是结果，要说出来（2026-09-28 起只说到这儿，不接「再放一张…」那半句）
    assert "空白表" in page._hint.text()                             # noqa: SLF001
    assert "2 行" not in page._hint.text()                          # noqa: SLF001
    page.deleteLater()
    _app.processEvents()


# ================================================================ 壳层：退出顺序、退出确认、main 收尾

def test_close_event_stops_the_check_workers_after_the_uploads_and_hides_first(monkeypatch) -> None:
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks, upload_tasks

    order: list[str] = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: order.append(f"brain:{ms}") or True)
    monkeypatch.setattr(upload_tasks, "wait_all", lambda ms=3000: order.append(f"upload:{ms}") or True)
    win = _window()
    check = win._pages["check"]                                    # noqa: SLF001
    monkeypatch.setattr(check, "workers_running", lambda: True)
    monkeypatch.setattr(check, "stop_workers", lambda: order.append("check"))
    win.show()
    win.closeEvent(QCloseEvent())
    assert order == ["brain:None", "upload:None", "check"], order
    assert win.isHidden(), "核对工人还在跑时先把窗口藏起来，人看到的是「已经关了」"


def test_run_event_loop_waits_for_uploads_too(monkeypatch) -> None:
    import main
    from activity import brain_tasks, upload_tasks

    order: list[str] = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: order.append(f"brain:{ms}") or True)
    monkeypatch.setattr(upload_tasks, "wait_all", lambda ms=3000: order.append(f"upload:{ms}") or True)

    class _App:
        def exec(self):
            return 7

    assert main._run_event_loop(_App()) == 7                       # noqa: SLF001
    assert order == ["brain:None", "upload:None"]


# ================================================================ 模型可用性 / OSS 流式

def test_llm_available_says_the_config_is_unreadable_not_missing_fields(monkeypatch) -> None:
    import importlib

    from bll.ai import availability, llm_client

    # conftest 把 `availability.llm_available` 钉成了 lambda；要测的是真函数（照 test_ai_availability 的做法）
    fn = availability.llm_available
    if getattr(fn, "__name__", "") != "llm_available":
        fn = importlib.reload(availability).llm_available

    def boom():
        raise ValueError("bad yaml")

    monkeypatch.setattr(llm_client, "load_llm_config", boom)
    ok, why = fn(rules_cfg={})
    assert ok is False
    assert "读不出来" in why and "缺 base_url" not in why, why


def test_get_object_reports_once_per_chunk() -> None:
    """`get_object` 真是流式收的：三块就报三次以上（一次性 `.content` 只会报一次）。"""
    import httpx

    from bll.store import oss

    class _Chunks(httpx.SyncByteStream):
        def __iter__(self):
            for part in (b"a" * 100, b"b" * 100, b"c" * 100):
                yield part

    def handler(request):
        return httpx.Response(200, headers={"Content-Length": "300"}, stream=_Chunks())

    cfg = {"enabled": True, "endpoint": "oss-cn-test.aliyuncs.com", "bucket": "b", "access_key_id": "AK",
           "access_key_secret": "SK_TEST", "key_prefix": "erpf/blobs/"}
    cli = oss.OssClient(oss.OssConfig.from_dict(cfg), transport=httpx.MockTransport(handler))
    reports: list = []
    got = cli.get_object("erpf/blobs/aa/x.bin", progress=lambda g, t: reports.append((g, t)))
    assert got == b"a" * 100 + b"b" * 100 + b"c" * 100
    assert len(reports) >= 3 and reports[-1] == (300, 300), reports


# ================================================================ 眼睛小窗：AI 一趟几十秒里说明行不许空着

def _dock_with_check(monkeypatch):
    win = _window()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    page = win._pages["check"]                                     # noqa: SLF001
    win._dock.open_for("check", win._eye)                          # noqa: SLF001
    assert win._dock.current_key() == "check"                      # noqa: SLF001
    return win, page


def test_the_dock_shows_the_page_hint_while_a_check_runs(monkeypatch) -> None:
    win, page = _dock_with_check(monkeypatch)
    page._hint.setText("AI 正在看这些文件……")                      # noqa: SLF001
    monkeypatch.setattr(page, "run_box_check", lambda: "")
    monkeypatch.setattr(page, "is_box_check_running", lambda: True)
    win._dock._on_run_check()                                      # noqa: SLF001
    assert win._dock._note.text() == page._hint.text()             # noqa: SLF001
    assert not win._dock._note.isHidden()                          # noqa: SLF001


def test_the_dock_says_why_when_a_check_gives_no_result(monkeypatch) -> None:
    win, page = _dock_with_check(monkeypatch)
    page._hint.setText("AI 核对时出错了。")                          # noqa: SLF001
    win._dock._on_check_done(False)                                # noqa: SLF001
    note = win._dock._note.text()                                  # noqa: SLF001
    assert note.startswith("这一次没有出结果：") and "AI 核对时出错了" in note, note
    assert "下面那行" not in note


def test_the_exit_note_for_uploads_promises_no_upper_bound(monkeypatch) -> None:
    """0.9.0 放行审：原先写「最多约 60 秒」，而 60 秒超时只管单次读写停顿，整批没有总上限。
    2026-10-15 界面上不留提醒：那句只说在做什么，「退出会等它传完、好几分钟、在后台传完」那半句也删了。"""
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "正在导入")
    note = upload_tasks.busy_quit_note()
    assert note == "正在导入还没传完。" and "60 秒" not in note and "最多" not in note
    assert "好几分钟" not in note and "后台" not in note
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "")
    assert upload_tasks.busy_quit_note() == ""


def test_the_exit_dialog_uses_the_upload_note_not_its_own_copy() -> None:
    """退出确认框那句只由 upload_tasks 说一次；壳层不另写一份（两处各写一份，改一处另一处还错着）。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "activity" / "main_window.py").read_text(encoding="utf-8")
    assert "upload_tasks.busy_quit_note()" in src and "最多约 60 秒" not in src
