"""客户 / 会话记录两页接进外壳（2026-09-25 改版 P8a）：注册、断网、退出、换账号。

两页本身的行为各有一份测试（`test_customers_page_offscreen.py` / `test_meetings_page_offscreen.py`），
这一份只锁**外壳这一侧**接得对不对——这几处漏一处，功能看着在、实际走不通：

1. 三张页面名册（`KNOWN_PAGES` / `PAGE_TITLES` / `_ACTION_PAGES`）同一次提交里都有这两个 key，
   AI 的 `open_page` 说明里也写了；少一处，AI 说「打开客户页」就被拒掉。
2. 侧栏点「客户」「会话记录」真的切到那一页；首页「添加客户信息」那张卡落地后出现、点了去客户页新建。
3. **验证动作不联网**：`main._isolate_db_for_selftest()`（自检、截图、两个 Win7 排查都走它）
   把明言大脑服务器屏蔽掉；两页进页时说的是屏蔽的原因，不是「还没有客户 / 记录」（列不出 ≠ 没有）。
4. 退出前等后台任务（`brain_tasks.wait_all`）；正往服务器写东西时退出确认要说出来——说哪句由
   `brain_tasks.busy_quit_note()` 给（2026-09-27 第二轮 S7：缺省一句、上传录音自带一句；2026-10-15 起两句都只说
   在做什么，「会等它做完 / 会被中断、要等多久」那半句删了：界面上不留提醒）。
5. 登录 / 登出之后 `refresh_identity` 转调各页的 `on_identity_changed`，一页出错不拦别的页。
6. 两页卡片的「···」菜单进了自检的菜单名单（自检与 Win7 点击排查共用那一份）。

第二轮复核（2026-09-25，C8 / C9 / C29 / C32–C38）补的外壳这一侧，文件末尾那一组：
7. 页面拎进单独窗口 / 窗口关掉放回栈里也算进门 / 离开（`on_enter(None)` / `on_leave()`）；
8. 标题栏 × / Alt+F4 也问没保存的草稿，与菜单「退出」共用一份问法、不问两遍；
   2026-09-27 第二轮 S7 复核起还问**退出前该问的任务**（`brain_tasks.asking_tasks()`：会被中断的上传录音；
   同日第二轮复核 #124 起还有要等很久而人看不见的重新生成复盘），
   人按过「停止」的上传与普通写任务照旧不问（用真后台任务验）；
9. 退出时「正在退出」开关挡住排队的 done 里新起的任务，`main.py` 在循环停了之后再等一次
   （两条都真跑 `app.exec()`，子进程）；等待期间眼睛的小窗与四个泡也藏起来；
10. Ctrl+K 的页面名册盖住侧栏上的每一项；确认小窗的正文按纯文字画。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

_app = QApplication.instance() or QApplication([])

import pytest  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

#: 槽里抛过异常就判红（conftest 的 no_slot_errors：Qt 会把槽里的异常吞掉、用例照样绿，
#: 2026-09-25 第二轮核验在客户页逮到过一次 NameError 这样漏过去）
pytestmark = pytest.mark.usefixtures("no_slot_errors")

_NEW = ("customers", "meetings")

#: 上传录音那句退出说明的同一句字面量（原文归会话记录页 `UPLOAD_QUIT_TEXT`；这里只管「自带的话原样说出来」）
_UPLOAD_NOTE = "正在上传录音，还没传完。"
#: 重新生成复盘那句退出说明的同一句字面量（原文归会话记录页 `rerun_quit_note`）
_RERUN_NOTE = "正在重新生成复盘，还没做完。"


def _window():
    from activity.main_window import MainWindow

    return MainWindow()


def _shown_text(page) -> str:
    """页面上此刻没藏起来的字（标签），拼成一段。"""
    bits = []
    for label in page.findChildren(QLabel):
        if label.isHidden() or not label.text():
            continue
        w, hidden = label.parentWidget(), False
        while w is not None and w is not page:
            if w.isHidden():
                hidden = True
                break
            w = w.parentWidget()
        if not hidden:
            bits.append(label.text())
    return "\n".join(bits)


# ---------------------------------------------------------------- 名册

def test_the_three_page_rosters_all_have_both_new_keys() -> None:
    from activity import nav_map, ui_actions
    from bll.ai import tools

    for key in _NEW:
        assert key in ui_actions.KNOWN_PAGES
        assert key in nav_map.SIDEBAR_KEYS
    assert ui_actions.PAGE_TITLES["customers"] == "客户"
    assert ui_actions.PAGE_TITLES["meetings"] == "会话记录"
    spec = tools.TOOLS["open_page"]
    desc = spec.parameters["properties"]["page"]["description"]
    assert "customers 客户" in desc and "meetings 会话记录" in desc


def test_ai_open_page_resolves_the_new_pages() -> None:
    from activity.ui_actions import resolve

    for key in _NEW:
        target, params, why = resolve("open_page", {"page": key})
        assert (target, why) == (key, ""), why


def test_the_window_builds_both_pages_and_the_sidebar_reaches_them() -> None:
    from activity.customers_activity import CustomersActivity
    from activity.meetings_activity import MeetingsActivity

    win = _window()
    assert isinstance(win._pages["customers"], CustomersActivity)   # noqa: SLF001
    assert isinstance(win._pages["meetings"], MeetingsActivity)     # noqa: SLF001
    for key in _NEW:
        win._on_nav(key)                                             # noqa: SLF001
        assert win.current_page_key() == key
        assert win._stack.currentWidget() is win._pages[key]         # noqa: SLF001


# ---------------------------------------------------------------- 断网：说原因，不说「没有」

def test_opening_either_page_offline_says_why_not_that_there_is_nothing() -> None:
    """conftest 把服务器屏蔽了（理由「测试不联网」）：两页进来显示的是这个原因。"""
    from bll.brain.client import network_blocked

    reason = network_blocked()
    assert reason, "conftest 没断网——这条测试会真的去连服务器"
    win = _window()
    for key in _NEW:
        said = win._go(key)                                          # noqa: SLF001
        assert isinstance(said, str) and said
        page = win._pages[key]                                       # noqa: SLF001
        pb.wait_idle(page, 3000)
        shown = _shown_text(page)
        assert reason in shown, f"{key} 页没把屏蔽原因说出来：\n{shown}"
        for wrong in ("还没有你名下的客户", "还没有客户档案", "还没有记录"):
            assert wrong not in shown, f"{key} 页把「列不出」说成了「没有」：{wrong}"


def test_selftest_isolation_blocks_the_brain_server(monkeypatch) -> None:
    """自检 / 截图 / 两个 Win7 排查都先调它：调完明言大脑服务器就连不上了。"""
    import bll.config as cfg
    import main
    from bll.brain import client
    from bll.store import db

    # 它会改这三处模块全局——先登记给 monkeypatch，测完原样放回，不漏到别的用例
    for mod, name in ((cfg, "user_config_dir"), (db, "default_db_path"), (db, "load_db_config")):
        monkeypatch.setattr(mod, name, getattr(mod, name))
    client.unblock_network()
    main._isolate_db_for_selftest()                                  # noqa: SLF001
    assert "自检" in client.network_blocked()


def test_home_add_customer_card_appears_and_opens_a_new_customer() -> None:
    win = _window()
    home = win._pages["home"]                                        # noqa: SLF001
    assert "add_customer" in [c.key for c in home._qa_row.cards], "客户页落地了，「添加客户信息」该出来了"  # noqa: SLF001
    home.run_quick_action("add_customer")
    assert win.current_page_key() == "customers"
    pb.wait_idle(win._pages["customers"], 3000)                          # noqa: SLF001


# ---------------------------------------------------------------- 退出与换账号

def test_closing_waits_for_brain_tasks(monkeypatch) -> None:
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks

    seen = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: seen.append(ms) or True)
    win = _window()
    win.closeEvent(QCloseEvent())
    # None = 等到全停：等几秒就放手，卡在网络上的那次请求会让进程退出时 qFatal（见下一条）
    assert seen == [None], f"退出时没等到明言大脑的后台任务全停：{seen}"


_EXIT_SCRIPT = r'''
import os, sys
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from main import _isolate_db_for_selftest
_isolate_db_for_selftest()
import time
from PySide6.QtWidgets import QApplication
app = QApplication([])
from activity.brain_tasks import BrainTask
from activity.main_window import MainWindow

class _Fake:
    def close(self):
        pass

win = MainWindow()
task = BrainTask(lambda c, cancel, progress: time.sleep(4), client_factory=_Fake, label="卡住的请求")
task.start()
time.sleep(0.2)
win.close()
sys.exit(0)
'''


def test_quitting_while_a_request_hangs_does_not_crash(tmp_path) -> None:
    """复核两路都实测到：退出时等 3 秒就放手，一次卡在网络上的请求让进程以 0xC0000409 退出
    （QThread 在跑的时候被析构 → qFatal）。现在等到全停，退出码是 0。"""
    import subprocess

    script = tmp_path / "exit_while_request.py"
    script.write_text(_EXIT_SCRIPT.format(root=str(ROOT)), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120, cwd=str(ROOT))
    assert proc.returncode == 0, f"退出码 {proc.returncode:#x}\n{proc.stderr[-2000:]}"


def test_exit_confirmation_names_an_unsaved_draft(monkeypatch) -> None:
    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._pages["customers"].unsaved_reason = lambda: "客户「甲」的改动还没保存"  # noqa: SLF001
    win._confirm_exit()                                              # noqa: SLF001
    assert bodies and "客户「甲」的改动还没保存" in bodies[0]


def test_exit_confirmation_names_a_running_write(monkeypatch) -> None:
    """C34：写请求不会被打断，而是等它做完。确认框说出在做的是什么。2026-09-28 铁律 12 起
    不再接「下次打开先刷新看看存上没有，别重复新建」那半句下一步（防重复建档的闸在客户页）；
    2026-10-15 起「退出会等它做完再关……只是这次看不到结果」那半句也删了（界面上不留提醒）。
    原先说「现在退出会把它打断」，对「正在新建客户」那是一句会引人再建一家的假话。
    2026-09-27 第二轮 S7 起那句由 `brain_tasks.default_quit_note` 给（没自带 `quit_note` 的写任务都用它）。"""
    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "busy_quit_note",
                        lambda: brain_tasks.default_quit_note("正在新建客户"))
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._confirm_exit()                                              # noqa: SLF001
    assert bodies and "正在新建客户，还没做完。" in bodies[0]
    assert "打断" not in bodies[0], bodies[0]
    assert "等它做完" not in bodies[0] and "看不到结果" not in bodies[0], bodies[0]
    assert "先刷新" not in bodies[0] and "别重复新建" not in bodies[0], bodies[0]
    assert "秒" not in bodies[0], bodies[0]

    bodies.clear()
    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    win._confirm_exit()                                              # noqa: SLF001
    assert bodies == ["是否确认退出软件？"]


def test_exit_confirmation_names_a_running_upload(monkeypatch) -> None:
    """2026-09-27 S4 #13b：文件正往云端传时退出，closeEvent 会等它传完（一次 PUT 打断不了），
    确认框说出在传的是什么。2026-10-15 起「退出会等它传完……结果不再显示」那半句删了（界面上不留提醒）。"""
    from activity import brain_tasks, upload_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "正在上传 料单.xls")
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._confirm_exit()                                              # noqa: SLF001
    assert bodies and "正在上传 料单.xls还没传完。" in bodies[0], bodies
    assert "等它传完" not in bodies[0] and "不再显示" not in bodies[0], bodies[0]
    assert "取消" not in bodies[0] and "打断" not in bodies[0], bodies[0]

    bodies.clear()
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "")
    win._confirm_exit()                                              # noqa: SLF001
    assert bodies == ["是否确认退出软件？"]


def test_exit_confirmation_says_an_upload_will_be_interrupted(monkeypatch) -> None:
    """2026-09-27 第二轮 S7：上传录音是「写请求不打断」的有意例外——退出会中断上传、把服务器上那场空记录
    删掉（见 `brain_tasks.wait_all`）。任务自带的 `quit_note` 原样进确认框，不拼缺省那句。
    2026-10-15 起那句只说在做什么（「会中断、删掉、最多等十几秒」那半句删了：界面上不留提醒）。
    这里起一条真的后台写任务、不换掉 `busy_quit_note`，外壳到 `brain_tasks` 那一段一起验。
    那句的原文归会话记录页；这里用同样意思的字面量，只管「自带的话原样说出来」。"""
    import threading
    import time

    from activity.brain_tasks import BrainTask
    from ui.widgets import confirm_dialog

    note = _UPLOAD_NOTE
    bodies = []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    release = threading.Event()

    def job(client, cancel, progress):
        while not cancel() and not release.is_set():
            time.sleep(0.01)

    class _Fake:
        def close(self):
            pass

    win = _window()
    task = BrainTask(job, client_factory=_Fake, label="正在上传录音", writes=True, quit_note=note)
    task.start()
    try:
        deadline = time.time() + 5
        while not task.isRunning() and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.01)
        assert task.isRunning()
        win._confirm_exit()                                          # noqa: SLF001
    finally:
        release.set()
        task.wait(5000)
        _app.processEvents()
    assert bodies, bodies
    body = bodies[0]
    assert note in body, body
    assert "中断" not in body and "删掉" not in body and "最多等十几秒" not in body, body
    assert "等它做完" not in body, body
    assert body == note + "\n\n是否确认退出软件？", body


def test_refresh_identity_tells_the_pages_and_one_failure_does_not_stop_the_rest() -> None:
    win = _window()
    calls = []

    def boom():
        calls.append("customers")
        raise RuntimeError("故意的")

    win._pages["customers"].on_identity_changed = boom               # noqa: SLF001
    win._pages["meetings"].on_identity_changed = lambda: calls.append("meetings")  # noqa: SLF001
    win.refresh_identity()
    assert sorted(calls) == ["customers", "meetings"]


def test_both_card_menus_are_in_the_selftest_menu_list() -> None:
    import main

    win = _window()
    labels = [label for label, _fn in main.selftest_menu_targets(win)]
    assert "客户页『卡片···』" in labels
    assert "会话记录『卡片···』" in labels


# ================================================================ 第二轮复核：外壳这一侧

def _recorders(page, calls: list, tag: str) -> None:
    """把页面的 on_enter / on_leave 换成只记账的（不去取数、不连服务器）。"""
    page.on_enter = lambda params=None: calls.append((tag, "enter", params)) or ""
    page.on_leave = lambda: calls.append((tag, "leave"))


def test_opening_a_page_in_a_window_from_elsewhere_enters_it() -> None:
    """C8 / C37：从别页把它拎进单独窗口（侧栏右键）时它从没进过门——补一次 on_enter(None)，
    客户、会话记录两页原先窗里只剩一个标题和空网格，读起来像「你名下没有客户」。"""
    win = _window()
    calls: list = []
    _recorders(win._pages["customers"], calls, "customers")          # noqa: SLF001
    assert win.current_page_key() != "customers"
    win.open_in_window("customers")
    try:
        assert calls == [("customers", "enter", None)], calls
    finally:
        for w in list(win._windows.values()):                        # noqa: SLF001
            w.close()


def test_opening_the_current_page_in_a_window_does_not_enter_it_again() -> None:
    """它本来就是当前页、进过门、一直露着：换个窗而已，再进一次就是白取一遍数。"""
    win = _window()
    calls: list = []
    _recorders(win._pages["customers"], calls, "customers")          # noqa: SLF001
    win._go("customers")                                             # noqa: SLF001
    assert calls == [("customers", "enter", None)]
    calls.clear()
    win.open_in_window("customers")
    try:
        assert ("customers", "enter", None) not in calls, calls
        assert win.current_page_key() != "customers"                 # 主窗口落到了别的页
    finally:
        for w in list(win._windows.values()):                        # noqa: SLF001
            w.close()


def test_closing_the_page_window_tells_the_page_it_left() -> None:
    """C8 / C38：窗关掉、页面放回栈里藏着——补一次 on_leave()，客户页 `_active` 不再一直是真
    （原先关窗之后「建档并关联」回来会把主窗口从首页拽去会话记录）。"""
    win = _window()
    calls: list = []
    _recorders(win._pages["customers"], calls, "customers")          # noqa: SLF001
    win.open_in_window("customers")
    calls.clear()
    win._windows["customers"].close()                                # noqa: SLF001
    assert "customers" not in win.windowed_pages()
    assert win._stack.indexOf(win._pages["customers"]) >= 0          # noqa: SLF001
    assert calls == [("customers", "leave")], calls


def test_closing_by_the_title_bar_asks_about_an_unsaved_draft(monkeypatch) -> None:
    """C9 / C35：标题栏 ×、Alt+F4 直接进 closeEvent。原先只有菜单「退出」问过草稿，这几条一声不响丢掉。
    人选取消：事件被 ignore，什么都不收（不等任务、不关眼睛）。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies, waited = [], []
    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: waited.append(ms) or True)
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    # × / Alt+F4 是窗口系统发来的（spontaneous）关窗事件；用例里造不出来，换掉判据模拟它
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    customers = win._pages["customers"]                              # noqa: SLF001
    customers.unsaved_reason = lambda: "客户「甲」的改动还没保存"
    try:
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert len(bodies) == 1 and "客户「甲」的改动还没保存。" in bodies[0], bodies
        assert "退出就丢了" not in bodies[0]                    # 2026-10-15 后果那半句删了
        assert not ev.isAccepted(), "人点了取消，窗还是关了"
        assert waited == [], "人点了取消，却已经开始收尾"
        assert not win._eye_ctl._disposed                              # noqa: SLF001

        # 人点「退出」：照常收尾
        monkeypatch.setattr(confirm_dialog, "ask",
                            lambda parent, title, body, **kw: bodies.append(body) or True)
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert ev.isAccepted() and waited == [None]
    finally:
        del customers.unsaved_reason


def test_closing_without_a_draft_does_not_ask(monkeypatch) -> None:
    """没有草稿时 × 照旧不问（历来不确认，别给每次关窗都加一道）。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: True)
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    ev = QCloseEvent()
    win.closeEvent(ev)
    assert bodies == [] and ev.isAccepted()


# ── 2026-09-27 第二轮 S7 复核：上传录音时点 × 也要问 ───────────────────────────────
# 上传是第一件「退出会毁掉」的活（中断上传、删掉服务器上那场空记录）。原先 × 只在有草稿时问，
# 上传到一半点 ×、Alt+F4、任务栏关闭，一声不响就把这次上传作废了。这里起**真的**后台任务
# （`interrupts_on_quit=True`，与会话记录页开始上传时一样），模拟窗口系统发来的关窗。

def _wait_until(cond, timeout_s: float = 5.0) -> bool:
    import time

    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    _app.processEvents()
    return cond()


def _running_task(cleaned: list, **kw):
    """起一条真 BrainTask：一直跑到被中断（或放行）；被中断时记一笔「删掉空记录」，同上传 job 的清理那一步。"""
    import threading
    import time

    from activity.brain_tasks import BrainTask

    release = threading.Event()

    def job(client, cancel, progress):
        while not release.is_set():
            if cancel():
                cleaned.append("删掉空记录")
                return None
            time.sleep(0.01)
        return "传完了"

    class _Fake:
        def close(self):
            pass

    task = BrainTask(job, client_factory=_Fake, **kw)
    task.start()
    assert _wait_until(task.isRunning)
    return task, release


def _finish(task, release) -> None:
    release.set()
    task.wait(5000)
    _wait_until(lambda: task.isFinished())


def test_closing_by_the_title_bar_mid_upload_asks_first(monkeypatch) -> None:
    """× 时正在上传录音：问一次，说的就是上传自带那句（不重复、不拼「退出就丢了」）。
    人点取消：窗不关、上传不被打断、服务器上那场不删；人点退出：照常收尾，上传被中断并清理。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies, cleaned = [], []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    task, release = _running_task(cleaned, label="正在上传录音", writes=True,
                                  quit_note=_UPLOAD_NOTE, interrupts_on_quit=True)
    try:
        assert win._unsaved_reasons() == []                          # noqa: SLF001 - 没有草稿，只有上传
        assert brain_tasks.interrupting_tasks() == [task]
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert len(bodies) == 1, bodies
        assert bodies[0] == _UPLOAD_NOTE + "\n\n是否确认退出软件？", bodies[0]
        assert bodies[0].count("正在上传录音") == 1 and "退出就丢了" not in bodies[0]
        assert not ev.isAccepted(), "人点了取消，窗还是关了"
        assert task.isRunning() and not task.isInterruptionRequested(), "人点了取消，上传却被打断了"
        _wait_until(lambda: False, 0.1)
        assert cleaned == [], "人点了取消，服务器上那场却被删了"
        assert not win._eye_ctl._disposed                              # noqa: SLF001

        # 人点「退出」：照常收尾——等到全停，上传被中断、那场空记录删掉
        monkeypatch.setattr(confirm_dialog, "ask",
                            lambda parent, title, body, **kw: bodies.append(body) or True)
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert ev.isAccepted() and len(bodies) == 2, bodies
        assert task.isFinished() and cleaned == ["删掉空记录"]
    finally:
        _finish(task, release)


def test_closing_by_the_title_bar_does_not_ask_for_a_stopped_upload_or_a_plain_write(monkeypatch) -> None:
    """人已经按了「停止」的上传（页面把 `interrupts_on_quit` 放回 False，这趟反正要作废）、
    普通写任务（退出会等它做完，不丢东西）：× 照旧不问，别给每次关窗都加一道。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies, cleaned, saved = [], [], []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    upload, up_release = _running_task(cleaned, label="正在上传录音", writes=True,
                                       quit_note=_UPLOAD_NOTE, interrupts_on_quit=True)
    write, w_release = _running_task(saved, label="正在保存客户", writes=True)
    try:
        upload.interrupts_on_quit = False                           # 人按了「停止」
        assert brain_tasks.interrupting_tasks() == []
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert bodies == [] and ev.isAccepted()
    finally:
        _finish(upload, up_release)
        _finish(write, w_release)


def test_closing_by_the_title_bar_with_a_draft_and_an_upload_asks_once(monkeypatch) -> None:
    """草稿与上传同时在：只问一次，两件都说，上传那句只出现一遍。"""
    from PySide6.QtGui import QCloseEvent

    from ui.widgets import confirm_dialog

    bodies, cleaned = [], []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    customers = win._pages["customers"]                              # noqa: SLF001
    customers.unsaved_reason = lambda: "客户「甲」的改动还没保存"
    task, release = _running_task(cleaned, label="正在上传录音", writes=True,
                                  quit_note=_UPLOAD_NOTE, interrupts_on_quit=True)
    try:
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert len(bodies) == 1, bodies
        assert bodies[0].count(_UPLOAD_NOTE) == 1, bodies[0]
        assert "客户「甲」的改动还没保存。" in bodies[0] and "退出就丢了" not in bodies[0]
        assert not ev.isAccepted() and task.isRunning() and cleaned == []
    finally:
        del customers.unsaved_reason
        _finish(task, release)


# ── 2026-09-27 第二轮 S7 第二轮复核 #124：重新生成复盘时点 × 也要问 ──────────────────────────
# 它退出不会被中断（同步一次请求），而是等它做完——最多 `timeout.rerun_s`（缺省 180 秒）。原先 × 不问：
# 窗口一藏，进程在后台等上几分钟，人以为已经关了、马上重开（程序没有单实例闸门），新进程里没有
# 「这一场正在重新生成」的按住，那颗键亮着，再点一次就是同一场跑两轮。现在任务举 `asks_on_quit`，
# × 按 `brain_tasks.asking_tasks()` 问，确认框里就是它自带的那句。起**真的**后台任务、job 不看中断标志。

def _running_rerun(done: list):
    """起一条真 BrainTask，同重新生成复盘：**不看中断标志**（一次同步请求打断不了），放行了才做完。"""
    import threading
    import time

    from activity.brain_tasks import BrainTask

    release = threading.Event()

    def job(client, cancel, progress):
        while not release.is_set():
            time.sleep(0.01)
        done.append("做完了")
        return "做完了"

    class _Fake:
        def close(self):
            pass

    task = BrainTask(job, client_factory=_Fake, label="正在重新生成复盘", writes=True,
                     quit_note=_RERUN_NOTE, asks_on_quit=True)
    task.start()
    assert _wait_until(task.isRunning)
    return task, release


def test_closing_by_the_title_bar_mid_rerun_asks_first(monkeypatch) -> None:
    """× 时正在重新生成复盘：问一次，说的就是它自带那句（2026-10-15 起只说在做什么）。
    人点取消：窗不关、任务不被打断；人点退出：照常收尾，**等它做完**（不是打断），然后才关。"""
    import threading
    import time

    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies, done = [], []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    task, release = _running_rerun(done)
    # 兜底：× 不问（改之前的写法）就直接进 `wait_all(None)` 等它做完，而它不看中断标志——
    # 没有这一道，那种写法下这条用例会把整轮 pytest 挂住，而不是判红
    safety = threading.Timer(5.0, release.set)
    safety.start()
    try:
        assert win._unsaved_reasons() == []                          # noqa: SLF001 - 没有草稿
        assert brain_tasks.interrupting_tasks() == []                # 它不会被中断……
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert len(bodies) == 1, "× 时正在重新生成复盘，却一句没问就关了"
        assert bodies[0] == _RERUN_NOTE + "\n\n是否确认退出软件？", bodies[0]
        assert bodies[0].count("正在重新生成复盘") == 1 and "退出就丢了" not in bodies[0]
        assert not ev.isAccepted(), "人点了取消，窗还是关了"
        assert task.isRunning() and not task.isInterruptionRequested(), "人点了取消，却已经开始收尾"
        assert not win._eye_ctl._disposed                              # noqa: SLF001

        # 人点「退出」：照常收尾——等它做完再关（job 不看中断标志，放行之前 closeEvent 一直等着）
        monkeypatch.setattr(confirm_dialog, "ask",
                            lambda parent, title, body, **kw: bodies.append(body) or True)
        timer = threading.Timer(0.3, release.set)
        timer.start()
        started = time.monotonic()
        ev = QCloseEvent()
        win.closeEvent(ev)
        waited = time.monotonic() - started
        timer.join(5)
        assert ev.isAccepted() and len(bodies) == 2, bodies
        assert task.isFinished() and done == ["做完了"], "退出时没等重新生成做完"
        assert waited >= 0.2, f"没等它做完就关了（只等了 {waited:.2f} 秒）"
    finally:
        safety.cancel()
        _finish(task, release)


def test_menu_exit_mid_upload_still_asks_once(monkeypatch) -> None:
    """菜单「退出」问过了，关窗那一下不因为上传再问第二遍（`_exit_confirmed` 挡着）。"""
    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies, cleaned = [], []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: True)
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or True)
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    task, release = _running_task(cleaned, label="正在上传录音", writes=True,
                                  quit_note=_UPLOAD_NOTE, interrupts_on_quit=True)
    try:
        win._confirm_exit()                                          # noqa: SLF001
        assert len(bodies) == 1 and _UPLOAD_NOTE in bodies[0], bodies
    finally:
        _finish(task, release)


def test_a_close_from_our_own_code_never_pops_a_question(monkeypatch) -> None:
    """代码里调的 close()（用例、conftest 会话收尾挨个关窗、QApplication.quit）不许弹模态：
    没人点，进程就卡死在那儿（2026-09-25 实测：收尾关一扇带草稿的主窗口，整轮 pytest 挂住）。
    真的 × 走的是窗口系统那条（spontaneous），用例里造的 QCloseEvent 不是。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: True)
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    win = _window()
    customers = win._pages["customers"]                              # noqa: SLF001
    customers.unsaved_reason = lambda: "客户「甲」的改动还没保存"
    try:
        ev = QCloseEvent()
        assert not ev.spontaneous()
        assert not win._closing_from_window_system(ev)                # noqa: SLF001
        win.closeEvent(ev)
        assert bodies == [] and ev.isAccepted()
    finally:
        del customers.unsaved_reason


def test_menu_exit_asks_once_not_twice(monkeypatch) -> None:
    """菜单「退出」已经问过了：关窗时 closeEvent 不再问第二遍。"""
    from activity import brain_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: True)
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or True)
    win = _window()
    # 当成 × 那一类：只剩 `_exit_confirmed` 这一道挡着第二问
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    customers = win._pages["customers"]                              # noqa: SLF001
    customers.unsaved_reason = lambda: "客户「甲」的改动还没保存"
    try:
        win._confirm_exit()                                          # noqa: SLF001
        assert len(bodies) == 1, bodies
        assert win._exit_confirmed is False                          # noqa: SLF001 - 用完放下
    finally:
        del customers.unsaved_reason


def test_confirm_dialog_body_is_plain_text() -> None:
    """C29：正文里夹着服务器来的名字「<b>重点</b>」时原样显示，换行也在（缺省 AutoText 会把它画成粗体）。"""
    from PySide6.QtCore import Qt

    from ui.widgets.confirm_dialog import ConfirmDialog

    body = "客户「<b>重点</b>」的改动还没保存，退出就丢了。\n\n是否确认退出软件？"
    dlg = ConfirmDialog(None, "提示", body, confirm_text="退出")
    try:
        label = dlg.findChild(QLabel, "confirmBody")
        assert label is not None
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert label.text() == body and ps.body_text(dlg) == body
    finally:
        dlg.deleteLater()


def test_exit_confirmation_shows_a_tagged_customer_name_literally(monkeypatch) -> None:
    """退出确认那条路（B10 新接出来的）：客户名带 <b> 时正文照字面摆，空行还在。"""
    from PySide6.QtCore import Qt

    from activity import brain_tasks
    from ui.widgets.confirm_dialog import ConfirmDialog

    seen = []

    def fake_exec(self):
        label = self.findChild(QLabel, "confirmBody")
        seen.append((label.textFormat(), label.text()))
        return 0

    monkeypatch.setattr(brain_tasks, "busy_quit_note", lambda: "")
    monkeypatch.setattr(ConfirmDialog, "exec", fake_exec)
    win = _window()
    win._pages["customers"].unsaved_reason = lambda: "客户「<b>重点</b>」的改动还没保存"  # noqa: SLF001
    win._confirm_exit()                                              # noqa: SLF001
    assert seen and seen[0][0] == Qt.TextFormat.PlainText
    assert "「<b>重点</b>」" in seen[0][1] and "\n\n是否确认退出软件？" in seen[0][1]


def test_close_event_leaves_every_page_and_hides_the_eye_windows_while_waiting(monkeypatch) -> None:
    """C32 / C33：等明言大脑任务之前各页都 on_leave 过了（写完不再重取）；等的时候主窗口、眼睛、
    眼睛头上的小窗、四个泡都已经藏起来（原先小窗和泡要等 dispose 才藏，等待期间挂在桌面上点不动）。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks

    win = _window()
    calls: list = []
    for key in _NEW:
        _recorders(win._pages[key], calls, key)                      # noqa: SLF001
    win._dock.show()                                                 # noqa: SLF001
    win._bubbles.show()                                              # noqa: SLF001
    at_wait = {}

    def fake_wait(ms=3000):
        at_wait["left"] = [c for c in calls if c[1] == "leave"]
        at_wait["dock"] = win._dock.isHidden()                       # noqa: SLF001
        at_wait["bubbles"] = win._bubbles.isHidden()                 # noqa: SLF001
        at_wait["eye"] = win._eye.isHidden()                         # noqa: SLF001
        return True

    monkeypatch.setattr(brain_tasks, "live_tasks", lambda: [object()])
    monkeypatch.setattr(brain_tasks, "wait_all", fake_wait)
    win.closeEvent(QCloseEvent())
    assert sorted(at_wait["left"]) == [("customers", "leave"), ("meetings", "leave")], at_wait
    assert at_wait["dock"], "等任务的时候眼睛的小窗还挂在桌面上"
    assert at_wait["bubbles"], "等任务的时候四个泡还挂在桌面上"
    assert at_wait["eye"]


def test_closing_outside_an_event_loop_does_not_leave_the_quit_switch_on(monkeypatch) -> None:
    """「正在退出」开关只在事件循环转着时打开：用例里直接关窗不许把它留着，
    否则同一进程里后面的用例一个任务都起不了。新建主窗口也把它关掉。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks

    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: True)
    win = _window()
    win.closeEvent(QCloseEvent())
    assert not brain_tasks.quitting()
    brain_tasks.begin_quit()
    try:
        _window()
        assert not brain_tasks.quitting(), "新建主窗口没把「正在退出」关掉"
    finally:
        brain_tasks.end_quit()


def test_quick_switcher_lists_every_sidebar_page() -> None:
    """C36：Ctrl+K 的「页面」名册盖住侧栏上的每一项（原先漏了客户、会话记录，搜不出来）。"""
    from activity import nav_map
    from activity.main_window import _SWITCHER_PAGES
    from bll.search.quick import match_pages

    keys = {k for k, _t, _a, _w in _SWITCHER_PAGES}
    missing = [k for k in nav_map.SIDEBAR_KEYS if k not in keys]
    assert not missing, f"侧栏上有、快速跳转里搜不到：{missing}"
    for text, key in (("客户", "customers"), ("会话记录", "meetings"), ("拜访", "meetings"),
                      ("纪要", "meetings"), ("客户档案", "customers")):
        pages = [h.page for h in match_pages(text, _SWITCHER_PAGES)]
        assert key in pages, f"搜「{text}」出不来 {key}：{pages}"
    win = _window()
    assert {"customers", "meetings"} <= {k for k, *_ in win._switcher_pages()}  # noqa: SLF001


_QUIT_SCRIPT = r'''
import os, sys
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from main import _isolate_db_for_selftest
_isolate_db_for_selftest()
import time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main
from activity import brain_tasks
from activity.brain_tasks import BrainTask
from activity.main_window import MainWindow

if {disable_switch!r}:
    # 只留 main.py 那一道：看它单独兜不兜得住（「正在退出」开关打不开）
    brain_tasks.begin_quit = lambda: None


class _Fake:
    def close(self):
        pass


def second(c, cancel, progress):
    print("SECOND-STARTED", flush=True)
    time.sleep(3)
    return "done"


keep = []


def on_first_done(result, err):
    # 页面收尾的样子：写完照常重取（客户页 _finish_detail → _load、会话记录页 _after_write）
    print("FIRST-DONE", flush=True)
    t = BrainTask(second, client_factory=_Fake, label="收尾时又起的任务")
    keep.append(t)
    t.start()


win = MainWindow()
win.show()
first = BrainTask(lambda c, cancel, progress: time.sleep(2), client_factory=_Fake, label="卡住的请求")
first.done.connect(on_first_done)
first.start()
QTimer.singleShot(300, win.close)
sys.exit(main._run_event_loop(app))
'''


def _run_quit_script(tmp_path, *, disable_switch: bool):
    import subprocess

    script = tmp_path / "quit_while_done_starts_another.py"
    script.write_text(_QUIT_SCRIPT.format(root=str(ROOT), disable_switch=disable_switch),
                      encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180, cwd=str(ROOT), env=env)


def test_a_task_started_from_a_late_done_is_not_started_while_quitting(tmp_path) -> None:
    """C32 ①：真跑 `app.exec()`。关窗时等到全停之后，排队的 done 在 closeEvent 返回后送到，
    收尾里又起一个任务——「正在退出」开关打开之后它不再起线程，退出码 0。"""
    proc = _run_quit_script(tmp_path, disable_switch=False)
    out = proc.stdout
    assert proc.returncode == 0, f"退出码 {proc.returncode:#x}\n{proc.stderr[-2000:]}"
    assert "FIRST-DONE" in out, f"排队的 done 没送到——这条用例没照见要防的情形：\n{out}\n{proc.stderr[-1500:]}"
    assert "SECOND-STARTED" not in out, "正在退出了，收尾里又起了一个任务"


def test_main_waits_again_after_the_event_loop_stops(tmp_path) -> None:
    """C32 ②：「正在退出」开关打不开（只剩 main.py 那一道）时，收尾里新起的任务真跑起来了——
    `main._run_event_loop` 在循环停了之后再等一次，进程不在它还跑着的时候退出（否则 qFatal）。"""
    proc = _run_quit_script(tmp_path, disable_switch=True)
    out = proc.stdout
    assert "FIRST-DONE" in out and "SECOND-STARTED" in out, f"{out}\n{proc.stderr[-1500:]}"
    assert proc.returncode == 0, f"退出码 {proc.returncode:#x}\n{proc.stderr[-2000:]}"


# ---------------------------------------------------------------- D4 叫法：AI 对话不叫「会话」

#: 明言AI 对话页上摆字的那几份（显示文字里指 AI 对话的「会话」一律改叫「对话」）
_CHAT_UI_FILES = ("activity/chat_activity.py", "ui/widgets/arrow_marks.py",
                  "ui/widgets/ai_panel_header.py")


def _display_strings(rel: str) -> list:
    """一份源文件里的字符串字面量（不含 docstring、不含 `[chat]` 这类只进日志的）。"""
    import ast

    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(getattr(body[0], "value", None), ast.Constant):
            docs.add(id(body[0].value))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            if node.value.lstrip().startswith("["):
                continue                       # 日志前缀（[chat] …），不上界面
            out.append((node.lineno, node.value))
    return out


def test_the_chat_page_calls_ai_conversations_dui_hua_not_hui_hua() -> None:
    """D4：侧栏的「会话记录」是拜访录音那一页；明言AI 那边指 AI 对话的「会话」一律叫「对话」
    （开始新对话、对话历史、右键对话可重命名或删除、维护模式对话……），两个词不许撞在一块。"""
    offenders = []
    for rel in _CHAT_UI_FILES:
        for line, text in _display_strings(rel):
            if "会话" in text.replace("会话记录", ""):
                offenders.append(f"{rel}:{line}: {text!r}")
    assert not offenders, "明言AI 对话页上还有叫「会话」的字：\n" + "\n".join(offenders)

    # 真建出来看一眼：按钮、标签、提示里都没有
    from PySide6.QtWidgets import QAbstractButton

    win = _window()
    chat = win._pages["chat"]                                        # noqa: SLF001
    seen = []
    for w in chat.findChildren(QLabel) + chat.findChildren(QAbstractButton):
        for text in (w.text(), w.toolTip()):
            if text and "会话" in text.replace("会话记录", ""):
                seen.append(f"{type(w).__name__}: {text!r}")
    assert not seen, "\n".join(seen)
    # 开关是面板头上那枚图标键（2026-09-26 起列表开在右边那一列，左边缘浮出的那颗按钮删了），
    # 读屏名就是它原来写的字
    assert chat._header._history_btn.accessibleName() == "对话历史"   # noqa: SLF001


def test_closing_by_the_title_bar_mid_import_upload_asks_first(monkeypatch) -> None:
    """0.9.0 放行审：× 时只有导入 / 上传在跑，原先一句不问就把窗口藏起来、在后台等它传完（没有总上限），
    人以为关了就重开或去杀进程——那句「退出前会等它传完」只在菜单「退出」那条路上说得出来。"""
    from PySide6.QtGui import QCloseEvent

    from activity import brain_tasks, upload_tasks
    from ui.widgets import confirm_dialog

    bodies = []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: bodies.append(body) or False)
    monkeypatch.setattr(brain_tasks, "asking_tasks", lambda: [])
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "正在导入")
    win = _window()
    win._closing_from_window_system = lambda event: True             # noqa: SLF001
    ev = QCloseEvent()
    win.closeEvent(ev)
    assert len(bodies) == 1 and "正在导入还没传完" in bodies[0], bodies
    assert not ev.isAccepted(), "人点了取消，窗还是关了"
    assert not win._eye_ctl._disposed                                  # noqa: SLF001

    bodies.clear()
    monkeypatch.setattr(upload_tasks, "busy_reason", lambda: "")
    win.closeEvent(QCloseEvent())                                      # 什么都没在跑：× 照旧不问
    assert bodies == []
