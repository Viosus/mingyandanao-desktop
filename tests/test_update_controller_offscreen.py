"""应用内自动更新的编排（`activity/update_controller.py`，离屏，2026-10-11）。

用户原话：「写一个自动更新的功能，让客户不要每次都重新下我们的最新应用。」钉住的：

- `service.AUTO` 关着（conftest 会话级）`start()` 一个定时器都不排；开着、配置关着也不排；都开着才排；
- 后台查到更新的版本 → 问「有新版本 X，现在更新？」（「更新」/「稍后」）；「更新」→ 后台线程下载、底栏进度环写
  「下载新版本」→ 下载好了再问「安装新版本」→ 「安装」→ `_pending_update = (命令, 目录)`、窗口关掉；
  `take_pending_update` 取一次就清；
- 「稍后」→ `state.snooze(X)`，再自动查到同一版不再问（`snooze_hours` 之内；时间到了照问，见 test_update_core）；
- 2026-11-26（用户：「很多用户反映自动更新的提示不明显，或者根本就没有自动更新」）：启动后那一次不看到没到点、一律查；
  查到新版本标题栏右边一直摆着「更新到 X」（点了「稍后」也摆着），点它直接下载、不再问一遍；下载时写「正在下载 N%」；
  下好了没装写「安装 X」，点它再问；服务器说已是最新就收起来；该弹窗时主窗口最小化着就先不弹、窗口回来再弹；
  后台没查成写进运行记录；
- 头像菜单「检查更新」不看到没到点、不看「稍后」，结果（service 那句话）写底栏；记上一次查的时间与看到的版本；
- 源码运行（`can_install` 为假）从不提议安装，底栏只说一句；
- 没下载成底栏说「新版本没下载成：原因」，窗口不关、什么都不留；
- 关窗 `stop()` 把在跑的下载停下来（`should_stop` 看得见）、停了的结果不再上屏；
- 正在下载时退出确认多一句「新版本还在下载。」（2026-10-15 起「退出会先停掉这次下载」那半句删了）；
- 装的那一问走退出那道闸门（`_ask_to_exit(title=…, question=…, confirm_text="安装")`），缺省那一问逐字不变；
- 关于页「最新版本」那一行：没查过「未检查」，查到了「X（时间 查）」，查过没查到「没查到（时间 查）」；
- `main._run_event_loop` 等完线程之后才起安装器（`launcher.spawn` 全仓唯一起子进程的地方）。

两条线程都是假的 service 回出来的、不联网（conftest 还把 `client.block_network` 拉着）。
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

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from activity.update_controller import DOWNLOAD_QUIT_TEXT, DOWNLOAD_VERB  # noqa: E402
from bll.update import service, state  # noqa: E402
from bll.update.config import settings as _settings  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 槽里抛过异常就判红（Qt 会把槽里的异常吞掉、用例照样绿）
pytestmark = pytest.mark.usefixtures("no_slot_errors")

NEW = "0.16.0"


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


def _until(pred, ms: int = 5000) -> bool:
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        _app.processEvents()
        if pred():
            return True
        QTest.qWait(10)
    return bool(pred())


def _info(version: str = NEW) -> service.UpdateInfo:
    return service.UpdateInfo(version=version, file=f"ERPF-Setup-{version}.exe", size=100,
                              sha256="0" * 64, url="https://example.invalid/x.exe", variant="win10")


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _settle()
    yield w
    try:
        w._update_ctl.stop()                                   # noqa: SLF001 - 在跑的下载先停
        if w.isMinimized():
            w.showNormal()
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def fake_state(monkeypatch):
    """state 只记在这个 dict 里，不写 ui.yaml。"""
    rec = {"checked": [], "snoozed": set(), "due": True}
    monkeypatch.setattr(state, "mark_checked",
                        lambda now_str, latest_seen=None: rec["checked"].append((now_str, latest_seen)) or True)
    monkeypatch.setattr(state, "snooze", lambda v, now_str=None: rec["snoozed"].add(v) or True)
    monkeypatch.setattr(state, "is_snoozed", lambda v, cfg=None, **kw: v in rec["snoozed"])
    monkeypatch.setattr(state, "due", lambda now, hours, cfg=None: rec["due"])
    return rec


def _ctl(win, answers: dict | None = None):
    """控制器：不弹窗，按 `answers[标题]` 答，每一问记进 `.asked`。"""
    ctl = win._update_ctl                                      # noqa: SLF001
    ctl._exec_dialogs = False
    asked: list = []

    def hook(title, body, confirm):
        asked.append((title, body, confirm))
        return bool((answers or {}).get(title, False))

    ctl._dialog_hook = hook
    ctl.asked = asked
    return ctl


def _instant_download(tmp_path, calls=None):
    def fake(info, *, report=None, should_stop=None, transport=None, dir_=None):
        dest = tmp_path / info.file
        dest.write_bytes(b"x")
        if calls is not None:
            calls.append(info.version)
        report(50, 100, info.file)
        report(100, 100, info.file)
        return dest, ""
    return fake


def _slow_download(flags):
    """一直等到 `should_stop()` 为真才回。"""
    def fake(info, *, report=None, should_stop=None, transport=None, dir_=None):
        flags["started"] = True
        while not should_stop():
            time.sleep(0.01)
        flags["stopped"] = True
        return None, "已停下来了。"
    return fake


def _footer_progress(win, monkeypatch) -> list:
    calls: list = []
    real = win._footer.set_progress                            # noqa: SLF001
    monkeypatch.setattr(win._footer, "set_progress",            # noqa: SLF001
                        lambda done, total, label="", verb="": calls.append((done, total, label, verb))
                        or real(done, total, label, verb))
    return calls


# ---------------------------------------------------------------- 定时器

def test_start_arms_nothing_while_auto_is_off(win, monkeypatch) -> None:
    assert service.AUTO is False, "conftest 会话级把它关着"
    win._update_ctl.start()                                    # noqa: SLF001
    assert not ps.update_state(win)["timer_armed"]
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr("bll.update.config.settings", lambda cfg=None: dict(_settings(), enabled=False))
    win._update_ctl.start()                                    # noqa: SLF001
    assert not ps.update_state(win)["timer_armed"], "配置关着也不排"
    monkeypatch.setattr("bll.update.config.settings", lambda cfg=None: dict(_settings(), enabled=True))
    win._update_ctl.start()                                    # noqa: SLF001
    assert ps.update_state(win)["timer_armed"]
    win._update_ctl.stop()                                     # noqa: SLF001
    assert not ps.update_state(win)["timer_armed"]





# ---------------------------------------------------------------- 查 → 更新 → 装

def test_update_then_install_closes_the_window_and_leaves_the_command(win, monkeypatch, fake_state, tmp_path) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "download_update", _instant_download(tmp_path))
    monkeypatch.setattr(service, "plan_install", lambda p: (["cmd", "/c", str(p)], tmp_path))
    progress = _footer_progress(win, monkeypatch)
    ctl = _ctl(win, {"有新版本": True, "安装新版本": True})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: win.isHidden())
    assert ctl.asked == [
        ("有新版本", f"有新版本 {NEW}，现在更新？", "更新"),
        ("安装新版本", f"下载好了。关闭程序、安装 {NEW}？", "安装"),
    ]
    assert progress == [(50, 100, f"ERPF-Setup-{NEW}.exe", DOWNLOAD_VERB),
                        (100, 100, f"ERPF-Setup-{NEW}.exe", DOWNLOAD_VERB)]
    assert fake_state["checked"] and fake_state["checked"][0][1] == NEW, "查到的版本记进 state"
    assert fake_state["snoozed"] == set()
    pending = win.take_pending_update()
    assert pending == (["cmd", "/c", str(tmp_path / f"ERPF-Setup-{NEW}.exe")], tmp_path)
    assert win.take_pending_update() is None, "取一次就清"
    assert win._exit_confirmed is False                        # noqa: SLF001 - 关完放回去
    assert _until(lambda: not ps.update_state(win)["downloading"])
    assert not ps.progress_showing(win._footer)                # noqa: SLF001 - 下载完进度环收起


def test_declining_install_keeps_the_window_and_says_so(win, monkeypatch, fake_state, tmp_path) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "download_update", _instant_download(tmp_path))
    monkeypatch.setattr(service, "plan_install", lambda p: (["cmd"], tmp_path))
    ctl = _ctl(win, {"有新版本": True, "安装新版本": False})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(ctl.asked) == 2)
    assert _until(lambda: not ps.update_state(win)["downloading"])
    assert not win.isHidden()
    assert win.take_pending_update() is None
    assert ps.footer_text(win._footer) == f"新版本 {NEW} 已下载，没有安装。"   # noqa: SLF001


def test_later_snoozes_that_version_and_it_is_not_asked_again(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    downloads: list = []
    monkeypatch.setattr(service, "download_update", lambda *a, **k: downloads.append(1) or (None, "不该下载"))
    ctl = _ctl(win, {"有新版本": False})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(ctl.asked) == 1)
    assert fake_state["snoozed"] == {NEW}
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(fake_state["checked"]) == 2)
    _settle()
    assert len(ctl.asked) == 1, "点过「稍后」的那一版不再问"
    assert downloads == []
    # 更新的版本照问
    monkeypatch.setattr(service, "check", lambda **kw: (_info("0.17.0"), "有新版本 0.17.0。"))
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(ctl.asked) == 2)
    assert ctl.asked[-1][0] == "有新版本" and "0.17.0" in ctl.asked[-1][1]


# ---------------------------------------------------------------- 2026-11-26：启动必查、标题栏那颗键、最小化时先不弹

def _button(win):
    return win._update_ctl.button                              # noqa: SLF001


def test_the_first_auto_check_after_start_ignores_due(win, monkeypatch, fake_state) -> None:
    """原先查过一次 24 小时内重启也不再查（晚上发的版本，白天开着程序的人第二天傍晚才看得到）。"""
    monkeypatch.setattr(service, "AUTO", True)
    fake_state["due"] = False
    monkeypatch.setattr(service, "check", lambda **kw: (None, service.said_latest()))
    ctl = _ctl(win)
    ctl._auto_check()                                          # noqa: SLF001 - 启动后那一次
    assert _until(lambda: len(fake_state["checked"]) == 1), "启动后那一次不看到没到点"
    ctl._auto_check()                                          # noqa: SLF001 - 之后每小时那一眼
    assert not _until(lambda: ps.update_state(win)["checking"], ms=300)
    assert len(fake_state["checked"]) == 1, "之后照 check_hours 判到没到点"
    assert ps.update_state(win)["timer_armed"], "没到点也排下一次看一眼"


def test_the_button_sits_in_the_title_bar_left_of_the_caption_buttons(win) -> None:
    bar = win.title_bar()
    btn = _button(win)
    assert btn.parent() is bar and btn.isHidden(), "没有新版本就藏着"
    row = bar.layout()
    assert row.indexOf(btn) < row.indexOf(bar.caption)


def test_later_keeps_the_title_bar_button_and_clicking_it_downloads_without_asking_again(
        win, monkeypatch, fake_state, tmp_path) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    calls: list = []
    monkeypatch.setattr(service, "download_update", _instant_download(tmp_path, calls))
    monkeypatch.setattr(service, "plan_install", lambda p: (["cmd"], tmp_path))
    ctl = _ctl(win, {"有新版本": False, "安装新版本": False})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(ctl.asked) == 1)
    btn = _button(win)
    assert not btn.isHidden() and btn.text() == f"更新到 {NEW}", "点了「稍后」也一直摆着"
    ctl._auto_check()                                          # noqa: SLF001 - 又查到同一版：不弹，键照摆
    assert _until(lambda: len(fake_state["checked"]) == 2)
    _settle()
    assert len(ctl.asked) == 1 and btn.text() == f"更新到 {NEW}"
    btn.click()                                                # 点这一下就是人同意：不再问「现在更新？」
    assert _until(lambda: len(ctl.asked) == 2)
    assert calls == [NEW] and ctl.asked[-1][0] == "安装新版本"
    assert _until(lambda: btn.text() == f"安装 {NEW}"), "下好了没装：键写「安装 X」"
    ctl._dialog_hook = lambda title, body, confirm: ctl.asked.append((title, body, confirm)) or True
    btn.click()                                                # 再点：只问装不装，不再下载
    assert _until(lambda: win.isHidden())
    assert calls == [NEW] and ctl.asked[-1][0] == "安装新版本"
    assert win.take_pending_update() == (["cmd"], tmp_path)


def test_the_button_shows_download_progress(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    flags: dict = {}

    def slow(info, *, report=None, should_stop=None, transport=None, dir_=None):
        report(30, 100, info.file)
        flags["started"] = True
        while not should_stop():
            time.sleep(0.01)
        return None, "已停下来了。"

    monkeypatch.setattr(service, "download_update", slow)
    ctl = _ctl(win, {"有新版本": True})
    ctl.check_now()
    btn = _button(win)
    assert _until(lambda: btn.text() == "正在下载 30%")
    assert abs((btn.fraction() or 0) - 0.3) < 1e-6
    ctl.stop()


def test_a_failed_download_puts_the_button_back(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "download_update", lambda *a, **k: (None, "校验没过"))
    ctl = _ctl(win, {"有新版本": True})
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == "新版本没下载成：校验没过")   # noqa: SLF001
    assert _until(lambda: _button(win).text() == f"更新到 {NEW}" and _button(win).fraction() is None)


def test_server_saying_latest_hides_the_button(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    ctl = _ctl(win, {"有新版本": False})
    ctl.check_now()
    assert _until(lambda: not _button(win).isHidden())
    monkeypatch.setattr(service, "check", lambda **kw: (None, "连不上下载服务器。"))
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == "连不上下载服务器。")   # noqa: SLF001
    assert not _button(win).isHidden(), "连不上不等于没有新版本：键照摆"
    monkeypatch.setattr(service, "check", lambda **kw: (None, service.said_latest()))
    ctl.check_now()
    assert _until(lambda: _button(win).isHidden()), "服务器说已是最新：收起来"


def test_source_run_shows_no_button(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (False, service.SAID_SOURCE_RUN))
    ctl = _ctl(win)
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == f"有新版本 {NEW}。")   # noqa: SLF001
    assert _button(win).isHidden(), "装不了就不摆（点了也装不了）"


def test_the_prompt_waits_while_the_window_is_minimized(win, monkeypatch, fake_state) -> None:
    """弹窗在 Windows 上随最小化的主窗口一起看不见：先不弹，窗口回来再弹（真走 ask 那条路）。"""
    from ui.widgets import confirm_dialog

    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    seen: list = []
    monkeypatch.setattr(confirm_dialog, "ask", lambda parent, title, body, **kw: seen.append(title) or False)
    ctl = win._update_ctl                                      # noqa: SLF001
    assert ctl._exec_dialogs is True                           # noqa: SLF001
    win.showMinimized()
    _settle()
    if not win.isMinimized():
        pytest.skip("这个平台插件不认最小化")
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(fake_state["checked"]) == 1)
    _settle()
    QTest.qWait(500)
    assert seen == [], "最小化着不弹"
    assert not _button(win).isHidden()
    win.showNormal()
    assert _until(lambda: seen == ["有新版本"], ms=3000), "窗口回来再弹"
    assert fake_state["snoozed"] == {NEW}


def test_a_background_check_that_fails_goes_to_the_run_log(win, monkeypatch, fake_state, capsys) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (None, "连不上下载服务器。"))
    ctl = _ctl(win)
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: len(fake_state["checked"]) == 1)
    _settle()
    assert "[update] 自动检查更新：连不上下载服务器。" in capsys.readouterr().err
    assert ps.footer_text(win._footer) == "", "后台的不上屏"     # noqa: SLF001


# ---------------------------------------------------------------- 头像菜单「检查更新」

def test_manual_check_puts_the_service_sentence_on_the_footer(win, monkeypatch, fake_state) -> None:
    from bll.version import VERSION

    fake_state["due"] = False                                  # 人点的不看到没到点
    said = service.said_latest()
    monkeypatch.setattr(service, "check", lambda **kw: (None, said))
    ctl = _ctl(win)
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == said)   # noqa: SLF001
    assert fake_state["checked"][-1][1] == VERSION, "「已是最新版本」= 服务器上就是这一版"
    monkeypatch.setattr(service, "check", lambda **kw: (None, "连不上下载服务器。"))
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == "连不上下载服务器。")   # noqa: SLF001
    assert fake_state["checked"][-1][1] is None, "不知道服务器上是哪一版就不动上一次记的"
    assert ctl.asked == []


def test_manual_check_ignores_snooze(win, monkeypatch, fake_state) -> None:
    fake_state["snoozed"].add(NEW)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "download_update", lambda *a, **k: (None, "校验没过"))
    ctl = _ctl(win, {"有新版本": False})
    ctl.check_now()
    assert _until(lambda: len(ctl.asked) == 1)
    assert ctl.asked[0][0] == "有新版本"


def test_the_avatar_menu_has_check_update_and_it_checks(win, monkeypatch) -> None:
    menu = win._sidebar._build_account_menu()                   # noqa: SLF001
    names = [a.text() for a in menu.actions() if a.text()]
    assert "检查更新" in names and names.index("检查更新") < names.index("退出")
    calls: list = []
    monkeypatch.setattr(win._update_ctl, "check_now", lambda: calls.append(1))   # noqa: SLF001
    next(a for a in menu.actions() if a.text() == "检查更新").trigger()
    _settle()
    assert calls == [1]


# ---------------------------------------------------------------- 源码运行、没下载成、停

def test_source_run_never_offers_to_install(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (False, service.SAID_SOURCE_RUN))
    downloads: list = []
    monkeypatch.setattr(service, "download_update", lambda *a, **k: downloads.append(1) or (None, "不该下载"))
    ctl = _ctl(win, {"有新版本": True})
    ctl.check_now()
    assert _until(lambda: ps.footer_text(win._footer) == f"有新版本 {NEW}。")   # noqa: SLF001
    _settle()
    assert ctl.asked == [] and downloads == []
    assert fake_state["checked"][-1][1] == NEW, "关于页那一行照样有数"


def test_a_failed_download_goes_to_the_footer_and_leaves_nothing(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "download_update", lambda *a, **k: (None, "校验没过"))
    ctl = _ctl(win, {"有新版本": True, "安装新版本": True})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: ps.footer_text(win._footer) == "新版本没下载成：校验没过")   # noqa: SLF001
    assert len(ctl.asked) == 1
    assert not win.isHidden() and win.take_pending_update() is None


def test_stop_interrupts_a_running_download_and_its_result_stays_off_screen(win, monkeypatch, fake_state) -> None:
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    flags: dict = {}
    monkeypatch.setattr(service, "download_update", _slow_download(flags))
    ctl = _ctl(win, {"有新版本": True, "安装新版本": True})
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: ps.update_state(win)["downloading"] and flags.get("started"))
    ctl.stop()
    assert flags.get("stopped") and not ps.update_state(win)["downloading"]
    _settle()
    QTest.qWait(50)
    assert ps.footer_text(win._footer) == ""                    # noqa: SLF001 - 停了的结果不上屏
    assert not win.isHidden() and len(ctl.asked) == 1


def test_quit_notes_mention_the_download_while_it_runs(win, monkeypatch, fake_state) -> None:
    from ui.widgets import confirm_dialog

    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    flags: dict = {}
    monkeypatch.setattr(service, "download_update", _slow_download(flags))
    ctl = _ctl(win, {"有新版本": True})
    assert DOWNLOAD_QUIT_TEXT not in win._work_quit_notes()     # noqa: SLF001
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: ps.update_state(win)["downloading"])
    assert DOWNLOAD_QUIT_TEXT in win._work_quit_notes()         # noqa: SLF001
    bodies: list = []
    monkeypatch.setattr(confirm_dialog, "ask", lambda parent, title, body, **kw: bodies.append(body) or False)
    assert not win._ask_to_exit()                              # noqa: SLF001
    assert bodies and DOWNLOAD_QUIT_TEXT in bodies[0] and bodies[0].endswith("是否确认退出软件？")
    ctl.stop()
    assert DOWNLOAD_QUIT_TEXT not in win._work_quit_notes()     # noqa: SLF001


# ---------------------------------------------------------------- 装的那一问走退出那道闸门

def test_the_install_question_goes_through_the_quit_gate(win, monkeypatch, fake_state, tmp_path) -> None:
    from ui.widgets import confirm_dialog

    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr(service, "check", lambda **kw: (_info(), f"有新版本 {NEW}。"))
    monkeypatch.setattr(service, "can_install", lambda: (True, ""))
    monkeypatch.setattr(service, "download_update", _instant_download(tmp_path))
    monkeypatch.setattr(service, "plan_install", lambda p: (["cmd"], tmp_path))
    seen: list = []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: seen.append((title, body, kw)) or True)
    ctl = win._update_ctl                                      # noqa: SLF001
    assert ctl._exec_dialogs is True                           # noqa: SLF001 - 真走 ask 那条路
    ctl._auto_check()                                          # noqa: SLF001
    assert _until(lambda: win.isHidden())
    assert [s[0] for s in seen] == ["有新版本", "安装新版本"]
    assert seen[0][1] == f"有新版本 {NEW}，现在更新？"
    assert seen[0][2] == {"confirm_text": "更新", "cancel_text": "稍后"}
    assert seen[1][1].endswith(f"下载好了。关闭程序、安装 {NEW}？")
    assert seen[1][2] == {"confirm_text": "安装"}
    assert win.take_pending_update() == (["cmd"], tmp_path)


def test_ask_to_exit_keywords_and_the_default_question(win, monkeypatch) -> None:
    from ui.widgets import confirm_dialog

    seen: list = []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: seen.append((title, body, kw)) or True)
    assert win._ask_to_exit()                                  # noqa: SLF001
    assert seen[-1] == ("退出", "是否确认退出软件？", {"confirm_text": "退出"})
    assert win._ask_to_exit(title="安装新版本", question="问？", confirm_text="安装")   # noqa: SLF001
    assert seen[-1] == ("安装新版本", "问？", {"confirm_text": "安装"})


# ---------------------------------------------------------------- 关于页那一行

def _about_value(panel, label: str) -> str:
    grid = panel._grids["app"]                                 # noqa: SLF001
    for row in range(grid.rowCount()):
        item = grid.itemAtPosition(row, 0)
        if item is not None and isinstance(item.widget(), QLabel) and item.widget().text() == label:
            return grid.itemAtPosition(row, 1).widget().text()
    raise AssertionError(f"关于页「软件」一框里没有「{label}」这一行")


def test_about_row_shows_unchecked_then_the_version_seen(monkeypatch) -> None:
    from activity.about_activity import AboutPanel

    panel = AboutPanel()
    monkeypatch.setattr(state, "read", lambda cfg=None: dict(state.UPDATE_STATE_DEFAULT))
    panel.refresh()
    assert _about_value(panel, "最新版本") == "未检查"
    monkeypatch.setattr(state, "read", lambda cfg=None: {"last_check": "2026-10-11 10:00:00",
                                                         "snoozed_version": "", "latest_seen": NEW})
    panel.refresh()
    assert _about_value(panel, "最新版本") == f"{NEW}（2026-10-11 10:00:00 查）"
    monkeypatch.setattr(state, "read", lambda cfg=None: {"last_check": "2026-10-11 10:00:00",
                                                         "snoozed_version": "", "latest_seen": ""})
    panel.refresh()
    assert _about_value(panel, "最新版本") == "没查到（2026-10-11 10:00:00 查）"
    panel.deleteLater()


# ---------------------------------------------------------------- main：等完线程才起安装器

def test_run_event_loop_spawns_the_pending_update_after_the_waits(monkeypatch) -> None:
    import main
    from activity import brain_tasks, upload_tasks
    from bll.update import launcher

    order: list = []
    monkeypatch.setattr(brain_tasks, "wait_all", lambda ms=3000: order.append("brain") or True)
    monkeypatch.setattr(upload_tasks, "wait_all", lambda ms=3000: order.append("upload") or True)
    monkeypatch.setattr("activity.main_window.stop_child_threads", lambda w: order.append("threads"))
    monkeypatch.setattr(launcher, "spawn", lambda cmd, cwd: order.append(("spawn", cmd, cwd)))

    class _Win:
        def __init__(self, pending=None):
            self.pending = pending

        def take_pending_update(self):
            p, self.pending = self.pending, None
            return p

    class _App:
        def __init__(self, wins):
            self._wins = wins

        def exec(self):
            return 0

        def topLevelWidgets(self):                             # noqa: N802
            return list(self._wins)

    w = _Win((["cmd"], Path("D:/x")))
    assert main._run_event_loop(_App([w])) == 0               # noqa: SLF001
    assert order == ["brain", "upload", "threads", ("spawn", ["cmd"], Path("D:/x"))]
    assert w.pending is None
    order.clear()
    assert main._run_event_loop(_App([_Win()])) == 0           # noqa: SLF001 - 没留命令就不起
    assert order == ["brain", "upload", "threads"]
