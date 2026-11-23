"""后台运行：主窗口收起来、只留小眼睛在桌面上（离屏，2026-11-23）。

用户原话：「并且加上后台运行选项，只让小眼睛在桌面上。」钉住：

- 头像菜单与眼睛右键「后台运行」把主窗口与单独开着的页面窗一起收起来（任务栏上也没有），眼睛照旧在；
  这时眼睛那一套照「主窗口不在桌面上」走；
- 眼睛右键「显示主窗口」、`restore_main_window`、提醒小窗「打开待办」都拉得回来，原先最大化的还是最大化，
  一起收起来的单独窗口摆回去；
- 眼睛设成不显示时不转（桌面上什么都不剩就找不回来），头像菜单那一项灰着；在后台时从右键关掉眼睛先把主窗口拉回来；
- 设置里「关闭主窗口时：后台运行」：× / Alt+F4 转后台不退出；缺省照旧退出；眼睛关着时照旧退出；
- 在后台时退出，主窗口是藏着的——Qt 关一扇藏着的窗不会自己让事件循环停（离屏实测进程留着），
  closeEvent 收尾后自己停（子进程跑真的事件循环钉着）；
- 右键菜单两项、模板与代码缺省同一格、应用图标设上了。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _settle()
    yield w
    try:
        if w.in_background():
            w.leave_background()
        if w.isMinimized():
            w.showNormal()
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _eye_menu_texts(eye) -> dict:
    def close_popup() -> None:
        w = QApplication.activePopupWidget()
        if w is not None:
            w.close()

    for ms in (120, 350, 800):
        QTimer.singleShot(ms, close_popup)
    menu = eye.show_menu()
    return {a.text(): a.isEnabled() for a in menu.actions() if not a.isSeparator()}


# ---------------------------------------------------------------- 转过去、回来

def test_going_to_background_hides_the_window_but_keeps_the_eye(win):
    eye = win._eye                                                     # noqa: SLF001
    assert not eye.isHidden(), "前提：主窗口露过面，眼睛出来了"
    assert win.go_background() == ""
    _settle()
    assert win.in_background()
    assert win.isHidden(), "主窗口要收起来（hide，任务栏上也没有）"
    assert not eye.isHidden(), "眼睛照旧在桌面上"
    assert not win._eye_ctl.main_window_is_up(), "眼睛那一套照「主窗口不在」走"   # noqa: SLF001
    assert _eye_menu_texts(eye)["后台运行"] is False, "已经在后台：右键那一项灰着"
    # 再转一次什么都不做
    assert win.go_background() == ""
    assert win.in_background()


def test_show_main_from_the_eye_brings_it_back_maximized(win):
    win.showMaximized()
    _settle()
    win.go_background()
    _settle()
    win._eye_ctl.on_eye_menu("show_main")                              # noqa: SLF001
    _settle()
    assert not win.in_background()
    assert not win.isHidden()
    assert win.isMaximized(), "原先最大化的回来还是最大化"
    assert win._eye_ctl.main_window_is_up()                            # noqa: SLF001
    assert _eye_menu_texts(win._eye)["后台运行"] is True                # noqa: SLF001


def test_a_plain_show_also_counts_as_coming_back(win):
    """眼睛右键原有那条路是直接 `show()`：哪条路把窗口显示出来都算回来了（记号在 showEvent 里清）。"""
    win.go_background()
    _settle()
    win.show()
    _settle()
    assert not win.in_background()
    assert _eye_menu_texts(win._eye)["后台运行"] is True                # noqa: SLF001


def test_page_windows_hide_with_it_and_come_back(win):
    win.open_in_window("format")
    _settle()
    page_win = win._windows["format"]                                  # noqa: SLF001
    assert not page_win.isHidden()
    win.go_background()
    _settle()
    assert page_win.isHidden(), "「只让小眼睛在桌面上」：单独开着的页面窗也收"
    assert win.leave_background()
    _settle()
    assert not page_win.isHidden(), "回来时照原样摆回去"
    assert not win.leave_background(), "不在后台时回来是空操作"


def test_restore_main_window_and_todo_reminder_bring_it_back(win):
    ctl = win._eye_ctl                                                 # noqa: SLF001
    win.go_background()
    _settle()
    assert ctl.restore_main_window(navigating=True)
    _settle()
    assert not win.in_background() and not win.isHidden()

    win.go_background()
    _settle()
    win.show_todos()
    _settle()
    assert not win.in_background() and not win.isHidden()
    assert win.current_page_key() == "todos"


def test_never_shown_window_is_left_alone():
    """还没露过面的主窗口（离屏自检、用例）不替谁藏、也不替谁弹出来。"""
    from activity.main_window import MainWindow

    w = MainWindow()
    try:
        w.go_background()
        assert not w.in_background()
    finally:
        w.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------- 眼睛关着

def test_no_background_when_the_eye_is_off(win):
    from bll.config import update_ui_config

    update_ui_config(eye={"enabled": False})
    win._load_eye_position()                                           # noqa: SLF001
    _settle()
    said = win.go_background()
    assert said == "眼睛助手设成了不显示，没有转到后台。"
    assert not win.in_background() and not win.isHidden()
    menu = win._sidebar._build_account_menu()                          # noqa: SLF001
    act = next(a for a in menu.actions() if a.text() == "后台运行")
    assert not act.isEnabled(), "眼睛关着：头像菜单「后台运行」灰着"
    menu.deleteLater()
    update_ui_config(eye={"enabled": True})
    win._load_eye_position()                                           # noqa: SLF001


def test_hiding_the_eye_while_in_background_brings_the_window_back(win):
    from bll.config import update_ui_config

    win.go_background()
    _settle()
    try:
        win._eye_ctl.on_eye_menu("hide")                               # noqa: SLF001
        _settle()
        assert win._eye.isHidden()                                     # noqa: SLF001
        assert not win.in_background() and not win.isHidden(), "桌面上不许什么都不剩"
    finally:
        update_ui_config(eye={"enabled": True})
        win._load_eye_position()                                       # noqa: SLF001


def test_avatar_menu_background_entry(win):
    menu = win._sidebar._build_account_menu()                          # noqa: SLF001
    names = [a.text() for a in menu.actions() if a.text()]
    assert names.index("后台运行") < names.index("退出") and names[-1] == "退出"
    next(a for a in menu.actions() if a.text() == "后台运行").trigger()
    menu.deleteLater()
    _settle()
    assert win.in_background() and win.isHidden()


# ---------------------------------------------------------------- 关主窗口时

def test_close_goes_to_background_when_chosen(win):
    from bll.config import update_ui_config

    update_ui_config(eye={"close_to_background": True})
    try:
        win._closing_from_window_system = lambda event: True           # noqa: SLF001 - 模拟 × / Alt+F4
        win.close()
        _settle()
        assert win.in_background(), "选了后台运行：× 转后台、不退出"
        assert not win._eye.isHidden()                                 # noqa: SLF001
        assert not win._eye_ctl._disposed, "没走退出那一套收尾"           # noqa: SLF001
    finally:
        update_ui_config(eye={"close_to_background": False})
        win._closing_from_window_system = lambda event: False          # noqa: SLF001


def test_close_still_quits_by_default_and_when_the_eye_is_off(win):
    from bll.config import update_ui_config

    assert not win._close_goes_background(), "缺省：关主窗口就退出"     # noqa: SLF001
    update_ui_config(eye={"close_to_background": True, "enabled": False})
    win._load_eye_position()                                           # noqa: SLF001
    try:
        assert not win._close_goes_background(), "眼睛关着：转过去就找不回来，照旧退出"   # noqa: SLF001
    finally:
        update_ui_config(eye={"close_to_background": False, "enabled": True})
        win._load_eye_position()                                       # noqa: SLF001


def test_menu_exit_from_the_eye_goes_through_the_exit_question(win, monkeypatch):
    asked = []
    monkeypatch.setattr(win, "_confirm_exit", lambda: asked.append(1))
    win._eye_ctl.on_eye_menu("quit")                                   # noqa: SLF001
    assert asked == [1]


def test_settings_row_saves_and_reloads(win):
    from bll.config import load_ui_config

    win._go("settings", {"focus": "appearance"})                       # noqa: SLF001
    _settle()
    page = win._pages["settings"]                                      # noqa: SLF001
    box = page._close_box                                              # noqa: SLF001
    assert box.currentData() is False
    box.setCurrentIndex(box.findData(True))
    _settle()
    assert (load_ui_config().get("eye") or {}).get("close_to_background") is True
    assert win._close_goes_background()                                # noqa: SLF001
    box.setCurrentIndex(box.findData(False))
    _settle()
    assert (load_ui_config().get("eye") or {}).get("close_to_background") is False


# ---------------------------------------------------------------- 模板、图标

def test_template_and_code_default_agree():
    import yaml

    from ui.widgets.eye_assistant import EYE_DEFAULTS

    tpl = yaml.safe_load((ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    assert tpl["eye"]["close_to_background"] is False
    assert EYE_DEFAULTS["close_to_background"] is False


def test_app_icon_file_has_every_size_and_is_the_eye():
    from PIL import Image

    from ui.assets import APP_ICON_PATH

    im = Image.open(APP_ICON_PATH)
    sizes = {s for s, _ in im.info["sizes"]}
    assert {16, 24, 32, 48, 256} <= sizes
    im.size = (256, 256)
    im.load()
    rgba = im.convert("RGBA")
    assert rgba.getpixel((0, 0))[3] == 0, "四角透明"
    center = rgba.getpixel((128, 140))
    assert center[:3] == (14, 79, 146), f"中间是瞳孔的深蓝：{center}"
    ring = rgba.getpixel((128, 12))
    assert abs(ring[0] - 72) < 6 and abs(ring[2] - 240) < 6, f"外圈是浅蓝：{ring}"


def test_the_package_and_installer_use_the_icon():
    spec = (ROOT / "ERPF.spec").read_text(encoding="utf-8")
    assert "icon=str(_APP_ICON)" in spec and '"app_icon.ico"' in spec
    iss = (ROOT / "installer" / "erpf.iss").read_text(encoding="utf-8")
    assert "\nSetupIconFile=..\\ui\\assets\\app_icon.ico" in iss
    assert "\nUninstallDisplayIcon={app}\\{#AppExe}" in iss


def test_main_sets_the_window_icon():
    import main

    probe = QApplication.instance()
    before = probe.windowIcon()
    try:
        assert main._set_app_icon(probe)                                # noqa: SLF001
        assert not probe.windowIcon().isNull()
    finally:
        probe.setWindowIcon(before)


# ---------------------------------------------------------------- 在后台时退出，进程要真的停

_QUIT_SCRIPT = r'''
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
import main
main._isolate_db_for_selftest()
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
from activity.main_window import MainWindow
w = MainWindow(); w.resize(1200, 800); w.show()
def go():
    print("bg:", repr(w.go_background()), w.isHidden(), flush=True)
    w._exit_confirmed = True     # 等于问过了、点了退出（`_confirm_exit` 那一条）
    w.close()
QTimer.singleShot(300, go)
QTimer.singleShot(15000, lambda: (print("STUCK", flush=True), app.exit(9)))
print("rc", app.exec(), flush=True)
'''


def test_exiting_from_background_really_ends_the_event_loop(tmp_path):
    script = tmp_path / "quit_from_background.py"
    script.write_text(_QUIT_SCRIPT, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, "-X", "utf8", str(script), str(ROOT)],
                          capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
    out = proc.stdout + proc.stderr
    assert "bg: '' True" in out, out[-2000:]
    assert "STUCK" not in out, "主窗口藏着时关掉，事件循环没停：进程会一直留着"
    assert "rc 0" in out, out[-2000:]
