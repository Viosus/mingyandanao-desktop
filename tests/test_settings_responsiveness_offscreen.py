"""设置页不卡、不误改、进门不连库（2026-10-04 卡顿与瘦身第四波 W12）。

锁这几件事：
1. 外观那几个下拉：**没拿到焦点、弹出框也没开**时滚轮滚过去什么都不改（原先页面上随手一滚，
   字号 / 主题就换了，每换一格整个应用重抛光一遍）；
2. 连着选几下只重抛光**最后那一次**；ui.yaml 每选一格当场写（带 ui_version）——选完马上关程序也不丢；
3. 进设置页（含停在「账号」「关于」）**一条库连接都不开**——底栏那句库状态只在登录 / 登出 /
   刷新配置之后刷，不在每次进门时刷；
4. 停在「关于」再回到设置页：屏幕上不留一张没有主人的标签小窗（原先每次 24～48 张），
   「关于」那一组每次进门只读一遍；
5. 登录在后台跑：跑的时候登录、登出、刷新配置三颗键都灰着，结果回到界面线程上才摆；
   登录 / 同步在跑时点 × 壳层要先问一句（`asks_on_quit`）。
6. 停在「模型」那一组进门（第五波，2026-10-04）：「待上云」与本机缓存在后台数，界面线程 0 条连接；
   数回来之前那两格不写任何新字，回来的说法与原先逐字相同；数的过程中又刷过就作废重数；
   数的过程中点了「清理缓存」，清完的那一行不被旧数盖回去；缓存目录翻不下去不连累「待上云」那个数。
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QLabel  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _wait(ms: int) -> None:
    """转事件循环 ms 毫秒（PySide2 的 QTest 没有 qWait，两套绑定都用这一份）。"""
    import time

    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        _app.processEvents()
        time.sleep(0.005)
    _app.processEvents()


def _wheel(widget, steps: int = -1) -> bool:
    """往 `widget` 正中发一格滚轮（负数 = 往下滚）。返回事件最后是不是被收下了。"""
    centre = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(centre, QPointF(widget.mapToGlobal(centre.toPoint())), QPoint(0, 0),
                        QPoint(0, 120 * steps), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def _hooks(page, calls: list) -> None:
    page.shell_hooks = {
        "refresh_theme": lambda: calls.append(("theme", threading.current_thread() is threading.main_thread())),
        "refresh_identity": lambda: calls.append(("identity", True)),
        "refresh_footer_stats": lambda: calls.append(
            ("footer", threading.current_thread() is threading.main_thread())),
    }


@pytest.fixture
def counted(monkeypatch):
    """数外观真应用了几遍：重抛光几次、ui.yaml 写几次（写进的是什么）。"""
    import bll.config as cfg
    from ui.styles import loader

    seen = {"reload": 0, "writes": []}
    real_update = cfg.update_ui_config

    def update(**kw):
        seen["writes"].append(dict(kw))
        return real_update(**kw)

    monkeypatch.setattr(loader, "reload_app_styles", lambda *a, **k: seen.__setitem__("reload", seen["reload"] + 1))
    monkeypatch.setattr(cfg, "update_ui_config", update)
    return seen


# ---------------------------------------------------------------- 1 滚轮

def test_wheel_over_an_unfocused_appearance_combo_changes_nothing(counted) -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    page.resize(900, 600)
    page.show()
    _app.processEvents()
    for box in (page._theme_box, page._scale_box, page._font_box,          # noqa: SLF001
                page._eye_box, page._eye_corner_box):                     # noqa: SLF001
        assert box.focusPolicy() == Qt.FocusPolicy.StrongFocus, "滚轮不该把焦点给它"
        before = box.currentIndex()
        assert not box.hasFocus()
        _wheel(box, -1)
        _wheel(box, +1)
        _wheel(box, -1)
        assert box.currentIndex() == before, "没点它、滚轮滚过去就把设置改了"
    _wait(450)
    assert counted["reload"] == 0 and counted["writes"] == [], "滚轮误改了外观、重抛光了一遍"
    assert not [c for c in calls if c[0] == "theme"]
    page.close()


def test_the_same_wheel_event_does_change_an_unguarded_combo() -> None:
    """对照：同一个滚轮事件在没装那道闸门的下拉上确实会换一格——上一条不是空过。"""
    box = QComboBox()
    for i in range(4):
        box.addItem(str(i))
    box.resize(120, 24)
    box.show()
    _app.processEvents()
    _wheel(box, -1)
    assert box.currentIndex() == 1
    box.close()


def test_wheel_still_works_once_the_combo_has_focus(monkeypatch, counted) -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    _hooks(page, [])
    page.show()
    _app.processEvents()
    box = page._scale_box                                                  # noqa: SLF001
    monkeypatch.setattr(box, "hasFocus", lambda: True)                     # 人点过它
    before = box.currentIndex()
    _wheel(box, -1 if before < box.count() - 1 else +1)
    assert box.currentIndex() != before, "点过的下拉照样能用滚轮挑"
    page.close()


# ---------------------------------------------------------------- 2 连着选几下只应用一次

def test_three_quick_choices_apply_once_with_the_last_values(counted) -> None:
    import bll.config as cfg
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    page._theme_box.setCurrentIndex(page._theme_box.findData("dark"))     # noqa: SLF001
    page._scale_box.setCurrentIndex(page._scale_box.findData(1.15))       # noqa: SLF001
    page._font_box.setCurrentIndex(page._font_box.findData("SimHei"))     # noqa: SLF001
    assert counted["reload"] == 0, "每选一下就当场重抛光一遍"
    assert len(counted["writes"]) == 3, "ui.yaml 要每选一格当场写（几毫秒），不跟着重抛光延迟"
    _wait(450)
    assert counted["reload"] == 1, f"连选三下重抛光了 {counted['reload']} 遍"
    assert len(counted["writes"]) == 3, "到点重抛光时又写了一遍 ui.yaml"
    written = counted["writes"][-1]
    assert written["theme"] == "dark" and written["font_scale"] == 1.15 and written["font_family"] == "SimHei"
    assert written.get("ui_version") == cfg.UI_CONFIG_VERSION, "人选的主题要带版本号写"
    assert [c for c in calls if c[0] == "theme"] == [("theme", True)]
    assert page._hint.text() == "外观已更新。"                              # noqa: SLF001
    page.close()


def test_reloading_the_boxes_does_not_apply_anything(counted) -> None:
    """进门重摆那几格（`_load_appearance`）不算人选的，不写、不重抛光。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    _hooks(page, [])
    page.refresh()
    _wait(400)
    assert counted["reload"] == 0 and counted["writes"] == []
    page.close()


def test_a_pending_choice_is_applied_before_the_boxes_are_reloaded(counted) -> None:
    """选完不到 300 毫秒就重进设置页：重摆之前先把这一下应用掉，不许被配置里的旧值冲回去。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    _hooks(page, [])
    page._scale_box.setCurrentIndex(page._scale_box.findData(1.3))        # noqa: SLF001
    assert counted["reload"] == 0
    page.refresh()
    assert page._scale_box.currentData() == 1.3                           # noqa: SLF001
    assert len(counted["writes"]) == 1 and counted["writes"][0]["font_scale"] == 1.3
    assert counted["reload"] == 1, "重摆之前排着的那一下要先重抛光掉"
    _wait(400)
    assert len(counted["writes"]) == 1, "已经应用过的那一下又写了一遍"
    assert counted["reload"] == 1, "已经重抛光过的那一下到点又来一遍"
    page.close()


def test_a_failed_write_still_says_so(monkeypatch) -> None:
    import bll.config as cfg
    from activity.settings_activity import SettingsActivity
    from ui.styles import loader

    def boom(**_kw):
        raise OSError("磁盘满了")

    monkeypatch.setattr(cfg, "update_ui_config", boom)
    reloads: list = []
    monkeypatch.setattr(loader, "reload_app_styles", lambda *a, **k: reloads.append(1))
    page = SettingsActivity()
    _hooks(page, [])
    page._theme_box.setCurrentIndex(page._theme_box.findData("dark"))     # noqa: SLF001
    assert page._hint.text().startswith("外观设置存不下来"), "写不下去要当场说"   # noqa: SLF001
    _wait(450)
    assert page._hint.text().startswith("外观设置存不下来")                   # noqa: SLF001
    assert reloads == [], "没存下来还照样重抛光（下次启动又回去了）"
    page.close()


def test_a_choice_survives_quitting_before_the_restyle(monkeypatch, counted) -> None:
    """复核同日：选完不到 300 毫秒就关程序（计时器跟着进程没了），ui.yaml 里也已经是人选的那个。

    原先写 ui.yaml 也跟着延迟：下拉上显示「深色」，ui.yaml 还是浅色，下次启动静默回到浅色。"""
    import bll.config as cfg
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    _hooks(page, [])
    target = "dark" if cfg.ui_theme() != "dark" else "light"
    page._theme_box.setCurrentIndex(page._theme_box.findData(target))     # noqa: SLF001
    page._scale_box.setCurrentIndex(page._scale_box.findData(1.3))        # noqa: SLF001
    assert page._appearance_timer.isActive(), "重抛光仍要延迟"              # noqa: SLF001
    page._appearance_timer.stop()          # noqa: SLF001 - 进程退出：排着的那一下永远不会到点
    page.close()
    page.deleteLater()
    _app.processEvents()
    assert cfg.ui_theme() == target, "选完马上关程序，主题静默丢了"
    assert float((cfg.load_ui_config() or {}).get("font_scale")) == 1.3
    assert (cfg.load_ui_config() or {}).get("ui_version") == cfg.UI_CONFIG_VERSION
    assert counted["reload"] == 0


# ---------------------------------------------------------------- 3 进门不连库

@pytest.fixture
def connects(monkeypatch):
    from bll.store import db

    seen: list = []
    real = db.connect

    def counted(*a, **k):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)

    monkeypatch.setattr(db, "connect", counted)
    return seen


@pytest.mark.parametrize("params", [None, {"focus": "account"}, {"focus": "appearance"}, {"focus": "about"}])
def test_entering_settings_opens_no_connection(connects, params) -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    page.show()
    _app.processEvents()
    page.on_enter(params)
    page.on_enter(params)                                   # 再进一次门
    _app.processEvents()
    assert connects == [], f"进设置页开了 {len(connects)} 条库连接"
    assert not [c for c in calls if c[0] == "footer"], "进门就去刷底栏（那一下要连库）"
    page.close()


def test_entering_settings_from_the_main_window_opens_no_gui_connection(connects) -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win._go("check")                                                   # noqa: SLF001
        connects.clear()
        win._go("settings")                                                # noqa: SLF001
        win._go("settings", {"focus": "account"})                          # noqa: SLF001
        _app.processEvents()
        assert [c for c in connects if c] == [], "进设置页在界面线程上连库了"
    finally:
        win.close()


# ---------------------------------------------------------------- 4 「关于」重进不留小窗、只读一遍

def _strays() -> list:
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, QLabel) and w.isVisible() and w.parent() is None]


def _drain() -> None:
    _app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app.processEvents()


def test_reentering_on_the_about_group_leaves_no_stray_windows(monkeypatch) -> None:
    from activity.about_activity import AboutPanel
    from activity.main_window import MainWindow

    reads: list = []
    real = AboutPanel.refresh

    def spy(self):
        reads.append(1)
        return real(self)

    monkeypatch.setattr(AboutPanel, "refresh", spy)
    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    try:
        win._go("settings", {"focus": "about"})                            # noqa: SLF001 头像菜单那条路
        _app.processEvents()
        assert _strays() == []
        assert len(reads) == 1, f"第一次进「关于」读了 {len(reads)} 遍"
        _drain()
        for params in (None, {"focus": "about"}, None):                    # 侧栏回来 / 头像菜单回来
            win._go("check")                                               # noqa: SLF001
            _drain()
            reads.clear()
            win._go("settings", params)                                    # noqa: SLF001
            _app.processEvents()
            _app.processEvents()
            strays = _strays()
            assert strays == [], f"重进设置页（{params}）冒出 {len(strays)} 张没有主人的标签小窗"
            assert len(reads) == 1, f"重进设置页（{params}）「关于」读了 {len(reads)} 遍"
            _drain()
    finally:
        win.close()


def test_the_standalone_about_page_reads_once_and_leaves_no_strays(monkeypatch) -> None:
    from activity.about_activity import AboutPanel
    from activity.main_window import MainWindow

    reads: list = []
    real = AboutPanel.refresh
    monkeypatch.setattr(AboutPanel, "refresh", lambda self: (reads.append(1), real(self))[1])
    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    try:
        for _ in range(2):
            win._go("check")                                               # noqa: SLF001
            _drain()
            reads.clear()
            win._go("about")                                               # noqa: SLF001
            _app.processEvents()
            _app.processEvents()
            assert _strays() == []
            assert len(reads) == 1, f"独立关于页进一次读了 {len(reads)} 遍"
            _drain()
    finally:
        win.close()


def test_settings_grid_refill_leaves_no_strays() -> None:
    """设置页自己那几张信息表（账号现状等）每次进门重填，旧的标签同样要先藏起来再拆。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    _hooks(page, [])
    page.show()
    page.show_section("account")
    _app.processEvents()
    page.on_enter(None)
    _app.processEvents()
    _app.processEvents()
    assert _strays() == []
    page.close()
    _drain()


# ---------------------------------------------------------------- 5 登录 / 登出 / 刷新配置在后台

@pytest.fixture
def threaded(monkeypatch):
    """这几条要真线程：把唯一的测试缝（`upload_tasks.SYNC`）放回 False。"""
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    yield
    from activity import brain_tasks

    brain_tasks.wait_all(5000)
    _app.processEvents()


def _settle_tasks() -> None:
    from activity import brain_tasks

    assert brain_tasks.wait_all(5000)
    for _ in range(5):
        _app.processEvents()
        _wait(20)


def test_login_runs_off_the_gui_thread_and_greys_its_buttons(monkeypatch, threaded) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision

    gate = threading.Event()
    ran_on: list = []

    def slow_login(user, password):
        ran_on.append(threading.current_thread() is threading.main_thread())
        assert gate.wait(5)
        return True, ["auth.yaml：已取回。", "db.yaml：已取回。"], "jxqc"

    monkeypatch.setattr(provision, "login_and_provision", slow_login)
    warmed: list = []
    monkeypatch.setattr(SettingsActivity, "_warm_after_login", lambda self: warmed.append(1))
    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    page._login_user.setText("czzhy")                                       # noqa: SLF001
    page._login_pass.setText("pw")                                          # noqa: SLF001
    page._do_login()                                                        # noqa: SLF001
    try:
        assert not page._login_btn.isEnabled() and not page._logout_btn.isEnabled()   # noqa: SLF001
        assert not page._provision_btn.isEnabled(), "登录还没回来就能点刷新配置（两边都写配置）"   # noqa: SLF001
        assert page._account_hint.text() == "正在登录并取回配置…"                  # noqa: SLF001
        assert not [c for c in calls if c[0] == "footer"]
        from activity import brain_tasks

        asking = brain_tasks.asking_tasks()
        assert [t.label for t in asking] == ["正在登录并取回配置"], "登录在跑时点 × 不问一句"
        assert "还没做完" in brain_tasks.busy_quit_note()
    finally:
        gate.set()
    _settle_tasks()
    assert ran_on == [False], "登录还在界面线程上跑"
    assert page._login_btn.isEnabled() and page._logout_btn.isEnabled()   # noqa: SLF001
    assert page._provision_btn.isEnabled()                                 # noqa: SLF001
    assert page._account_hint.text() == "auth.yaml：已取回。\ndb.yaml：已取回。"   # noqa: SLF001
    assert page._login_pass.text() == ""                                   # noqa: SLF001
    assert ("footer", True) in calls, "登录回来要在界面线程上刷底栏"
    assert warmed == [1]
    page.close()


def test_a_crashed_login_says_so_in_plain_words(monkeypatch, threaded) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision

    def boom(user, password):
        raise RuntimeError("bad")

    monkeypatch.setattr(provision, "login_and_provision", boom)
    page = SettingsActivity()
    _hooks(page, [])
    page._login_user.setText("u")                                           # noqa: SLF001
    page._login_pass.setText("p")                                           # noqa: SLF001
    page._do_login()                                                        # noqa: SLF001
    _settle_tasks()
    assert page._account_hint.text() == "登录时出了内部错误。"                 # noqa: SLF001
    assert "RuntimeError" not in page._account_hint.text()                 # noqa: SLF001
    assert page._login_pass.text() == "" and page._login_btn.isEnabled()  # noqa: SLF001
    page.close()


def test_logout_and_refresh_refresh_the_footer_afterwards(monkeypatch) -> None:
    """登出 / 刷新配置做完都刷一次底栏（测试里走唯一的同步缝，当场跑完）。"""
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision, service

    monkeypatch.setattr(service, "logout", lambda cfg=None: None)
    monkeypatch.setattr(provision, "refresh_provision", lambda: (True, ["llm.yaml：已更新。"]))
    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    page._do_logout()                                                       # noqa: SLF001
    assert page._account_hint.text() == "已登出。"                            # noqa: SLF001
    assert [c for c in calls if c[0] == "footer"] == [("footer", True)]
    said = page._do_refresh_provision()                                     # noqa: SLF001
    assert said == "llm.yaml：已更新。" and page._provision_hint.text() == said   # noqa: SLF001
    assert len([c for c in calls if c[0] == "footer"]) == 2
    page.close()


def test_a_rejected_refresh_does_not_touch_the_footer(monkeypatch) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision

    monkeypatch.setattr(provision, "refresh_provision",
                        lambda: (False, ["auth.yaml：公司对不上，没换；其余几份也没动。"]))
    page = SettingsActivity()
    calls: list = []
    _hooks(page, calls)
    said = page._do_refresh_provision()                                     # noqa: SLF001
    assert said.startswith("auth.yaml")
    assert not [c for c in calls if c[0] == "footer"]
    page.close()


def test_crm_sync_runs_off_the_gui_thread(monkeypatch, threaded) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.erp_link import sync

    gate = threading.Event()
    ran_on: list = []

    def slow_sync(conn):
        ran_on.append(threading.current_thread() is threading.main_thread())
        assert gate.wait(5)
        return "客户：新增 0 家。\n订单：新增 0 单。\n跟进记录：新增 0 条。"

    monkeypatch.setattr(sync, "sync_all", slow_sync)
    page = SettingsActivity()
    _hooks(page, [])
    page._do_sync_crm()                                                     # noqa: SLF001
    try:
        assert not page._sync_btn.isEnabled()                              # noqa: SLF001
        from activity import brain_tasks

        asking = [t.label for t in brain_tasks.asking_tasks()]
        assert asking == ["正在同步综合管理系统"], f"同步在跑时点 × 不问一句：{asking}"
    finally:
        gate.set()
    _settle_tasks()
    assert ran_on == [False]
    assert page._sync_btn.isEnabled()                                      # noqa: SLF001
    assert page._hint.text().startswith("客户：新增 0 家。")                   # noqa: SLF001
    page.close()


def test_caps_list_runs_off_the_gui_thread(monkeypatch, threaded) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.auth import caps_admin

    ran_on: list = []

    def members(**_kw):
        ran_on.append(threading.current_thread() is threading.main_thread())
        return [{"username": "a", "name": "甲", "membership_label": "普通", "caps": (), "fixed": False}], ""

    monkeypatch.setattr(caps_admin, "list_members", members)
    page = SettingsActivity()
    _hooks(page, [])
    page._load_caps_members()                                               # noqa: SLF001
    assert not page._caps_load_btn.isEnabled() and not page._caps_save_btn.isEnabled()   # noqa: SLF001
    _settle_tasks()
    assert ran_on == [False]
    assert page._caps_table.rowCount() == 1                                # noqa: SLF001
    assert page._caps_load_btn.isEnabled() and page._caps_save_btn.isEnabled()   # noqa: SLF001
    assert page._caps_hint.text() == "共 1 人。"                              # noqa: SLF001
    page.close()


# ---------------------------------------------------------------- 6 停在「模型」那一组进门：待上云在后台数（第五波）


def _model_texts(page) -> list:
    grid = page._model_grid                                                # noqa: SLF001
    return [grid.itemAt(i).widget().text() for i in range(grid.count())
            if isinstance(grid.itemAt(i).widget(), QLabel)]


def test_entering_on_the_model_group_opens_no_gui_connection(connects, threaded, monkeypatch) -> None:
    """2026-10-04 第五波：停在「模型」那一组进设置页，界面线程上原先要连一次库数「待上云」、翻一遍缓存目录。
    现在两样都在后台：进门那一下界面线程 0 条连接，数回来才接到「云存储」那一格后面（说法同原先）。"""
    from activity.settings_activity import SettingsActivity
    from bll.store import blobs

    gate = threading.Event()
    counted_on: list = []

    def slow_count(conn):
        counted_on.append(threading.current_thread() is threading.main_thread())
        assert gate.wait(5)
        return 3

    monkeypatch.setattr(blobs, "pending_count", slow_count)
    page = SettingsActivity()
    _hooks(page, [])
    page.show()
    _app.processEvents()
    page.show_section("model")
    gate.set()
    _settle_tasks()
    connects.clear()
    counted_on.clear()
    gate.clear()
    try:
        page.on_enter(None)                                  # 停在「模型」进门
        _app.processEvents()
        assert [c for c in connects if c] == [], "停在「模型」进设置页，界面线程上连库了"
        status = page._oss_status                                          # noqa: SLF001
        assert status and page._oss_value.text() == status, "数还没回来，「云存储」那一格不该多出任何字"   # noqa: SLF001
        assert not any("没上云" in t or "待上云" in t for t in _model_texts(page))
    finally:
        gate.set()
    _settle_tasks()
    assert counted_on == [False], "待上云要在后台数"
    assert connects and not any(connects), f"连库只该在后台线程上：{connects}"
    assert page._oss_value.text() == status + "　库里还有 3 份没上云。"      # noqa: SLF001 - 说法与原先逐字相同
    assert page._cache_state.text().startswith(("还没有缓存文件。目录：", "云存储还没配好"))   # noqa: SLF001
    page.close()


def test_a_refresh_while_counting_recounts_for_the_new_grid(monkeypatch, threaded) -> None:
    """数的过程中又刷过一次（登录 / 刷新配置之后、又切回这一组）：旧的那一趟作废、再数一遍，
    数出来的接到**新摆的那一格**上。"""
    from activity.settings_activity import SettingsActivity
    from bll.store import blobs

    gates = [threading.Event(), threading.Event()]
    answers = iter([1, 2])
    calls: list = []

    def count(conn):
        i = len(calls)
        calls.append(i)
        assert gates[min(i, 1)].wait(5)
        return next(answers)

    monkeypatch.setattr(blobs, "pending_count", count)
    page = SettingsActivity()
    _hooks(page, [])
    page.show_section("model")                        # 第一趟开始数，卡在 gates[0]
    first_label = page._oss_value                                         # noqa: SLF001
    page._refresh_model()                             # noqa: SLF001 - 刷一次：格子重摆，代数变了
    second_label = page._oss_value                                        # noqa: SLF001
    assert second_label is not first_label
    gates[0].set()
    gates[1].set()
    _settle_tasks()
    assert calls == [0, 1], "旧的那一趟回来之后要再数一遍"
    assert second_label.text().endswith("　库里还有 2 份没上云。"), second_label.text()
    page.close()


def test_count_failure_says_so_in_the_old_words(monkeypatch) -> None:
    """数不出来照原先那句说（测试缝 SYNC 下当场跑完）；库打不开的原因原样接上。"""
    from activity.settings_activity import SettingsActivity
    from bll.store import blobs, db, dbapi

    def boom(conn):
        raise RuntimeError("坏了")

    monkeypatch.setattr(blobs, "pending_count", boom)
    page = SettingsActivity()
    _hooks(page, [])
    page.show_section("model")
    assert page._oss_value.text().endswith("　待上云数量数不出来。")          # noqa: SLF001

    def no_db(*a, **k):
        raise dbapi.DbUnavailable("还没登录公司账号")

    monkeypatch.setattr(db, "connect", no_db)
    page._refresh_model()                                                  # noqa: SLF001
    assert page._oss_value.text().endswith("　待上云数量读不出来：打不开数据库——还没登录公司账号")   # noqa: SLF001
    page.close()


def test_clearing_the_cache_while_counting_keeps_the_cleared_line(monkeypatch, threaded, tmp_path) -> None:
    """后台在数的时候人点了「清理缓存」：那一行当场摆的是清完的数，数回来的清之前的旧数不许盖回去。"""
    from activity.settings_activity import SettingsActivity
    from bll.store import blobs

    root = tmp_path / "blobs"
    root.mkdir()
    (root / "a.bin").write_bytes(b"x" * 10)
    monkeypatch.setattr(blobs, "cache_root", lambda cfg=None: root)
    gate, entered = threading.Event(), threading.Event()

    def slow_count(conn):
        entered.set()                                 # 走到这里时缓存已经量完了（1 份）
        assert gate.wait(5)
        return 0

    monkeypatch.setattr(blobs, "pending_count", slow_count)
    page = SettingsActivity()
    _hooks(page, [])
    page.show_section("model")
    assert entered.wait(5)
    said = page._do_clear_cache()                                          # noqa: SLF001
    assert said == "已清掉 1 份缓存。"
    cleared_line = page._cache_state.text()                                # noqa: SLF001
    gate.set()
    _settle_tasks()
    assert page._cache_state.text() == cleared_line, "清之前数的旧数把清完的那一行盖回去了"   # noqa: SLF001
    assert page._oss_value.text().endswith("　库里的文件全都在云端了。")      # noqa: SLF001
    page.close()


def test_an_unreadable_cache_folder_does_not_hide_the_pending_count(monkeypatch) -> None:
    """缓存目录翻不下去（权限、被占着）：「待上云」那个数照样摆出来，本机缓存那一行不动。
    原先两样串在界面线程上，翻目录一抛异常，整组「模型」连同云存储那一格都画不出来。"""
    from activity.settings_activity import SettingsActivity
    from bll.store import blobs

    def no_walk(self):
        raise PermissionError("拒绝访问")

    monkeypatch.setattr(SettingsActivity, "_cache_usage", no_walk)
    monkeypatch.setattr(blobs, "pending_count", lambda conn: 2)
    page = SettingsActivity()
    _hooks(page, [])
    page.show_section("model")
    assert page._oss_value.text().endswith("　库里还有 2 份没上云。")          # noqa: SLF001
    assert page._cache_state.text() == ""                                  # noqa: SLF001
    page.close()
