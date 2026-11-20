"""设置页「更换存储位置」的界面那一半（2026-11-19）。

锁这几件事：
1. 「高级」那一组有一颗「更换存储位置…」；
2. 挑了文件夹：先判（不能做的只在底下那一行说原因、不问）、再过壳层的退出那道闸门（问句就是 `plan.question`）、
   点了才拷，拷完底下那一行说结果、壳层关程序重新打开；没点就什么都不做；
3. 换过还没重新打开时「高级」那一组多一行「重新打开之后」；
4. 壳层把两个回调注进设置页；装出来的程序关窗时留下重新打开的命令（源码运行只关）；
5. 换过去之后第一次打开，底栏说那一句结果。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from bll import data_location, storage_move  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def place(tmp_path, monkeypatch):
    """ProgramData 那一份、程序目录、现在的数据盘根都换成临时目录。交回 (现在的数据盘根, 新文件夹)。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(data_location, "DIR_OVERRIDE", tmp_path / "programdata")
    monkeypatch.setattr(data_location, "_FROZEN", {})
    program = tmp_path / "程序"
    program.mkdir()
    monkeypatch.setattr(storage_move, "_program_dir", lambda: program)
    old = tmp_path / "旧" / "明之言ERPF系统_data"
    (old / "config").mkdir(parents=True)
    (old / "config" / "ui.yaml").write_text("theme: light\n", encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: old)
    new = tmp_path / "新" / "数据"
    new.mkdir(parents=True)
    return old, new


def _page(calls: list, answer: bool = True):
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()

    def ask(**kw):
        calls.append(("ask", kw))
        return answer

    page.shell_hooks = {"ask_to_exit": ask,
                        "close_for_relaunch": lambda: calls.append(("relaunch",)) or True}
    page.show()
    page.show_section("advanced")
    _app.processEvents()
    return page


def _labels(page) -> str:
    return " ".join(w.text() for w in page.findChildren(QLabel) if w.text())


def test_the_advanced_group_has_the_button(place) -> None:
    page = _page([])
    try:
        btn = page.findChild(QPushButton, "storageMoveBtn")
        assert btn is not None and btn.text() == "更换存储位置…"
        assert btn.isEnabled()
    finally:
        page.close()


def test_choosing_a_folder_asks_then_copies_then_relaunches(place) -> None:
    old, new = place
    calls: list = []
    page = _page(calls)
    try:
        said = page._change_storage(str(new))                                  # noqa: SLF001
        assert calls[0] == ("ask", {"title": "更换存储位置",
                                    "question": f"把数据拷到「{new}」，重新打开程序？",
                                    "confirm_text": "拷过去"})
        assert calls[-1] == ("relaunch",)
        assert said.startswith(f"数据拷到了「{new}」，重新打开程序之后用它。")
        assert (new / "config" / "ui.yaml").is_file()
        assert data_location.read()["data_root"] == str(new)
        texts = _labels(page)
        assert "重新打开之后" in texts and str(new) in texts
    finally:
        page.close()


def test_saying_no_does_nothing(place) -> None:
    _old, new = place
    calls: list = []
    page = _page(calls, answer=False)
    try:
        assert page._change_storage(str(new)) == ""                             # noqa: SLF001
        assert [c[0] for c in calls] == ["ask"]
        assert data_location.read() == {}
        assert list(new.iterdir()) == []
    finally:
        page.close()


def test_a_refused_folder_is_said_without_asking(place) -> None:
    old, _new = place
    calls: list = []
    page = _page(calls)
    try:
        assert page._change_storage(str(old)) == "现在用的就是这个文件夹。"        # noqa: SLF001
        assert calls == []
    finally:
        page.close()


def test_the_shell_hands_the_settings_page_both_hooks() -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        hooks = win._pages["settings"].shell_hooks                              # noqa: SLF001
        assert hooks["ask_to_exit"] == win._ask_to_exit                         # noqa: SLF001
        assert hooks["close_for_relaunch"] == win.close_for_relaunch
    finally:
        win.close()


def test_a_frozen_app_leaves_a_relaunch_behind(tmp_path, monkeypatch) -> None:
    from activity.main_window import MainWindow
    from bll.update import launcher, variant

    monkeypatch.setattr(variant, "is_frozen", lambda: True)
    monkeypatch.setattr(launcher, "plan_restart", lambda: (["cmd.exe", "/d", "/c", "x.cmd", "1", "ERPF.exe"],
                                                           tmp_path))
    win = MainWindow()
    win.show()
    _app.processEvents()
    assert win.close_for_relaunch() is True
    assert win.take_pending_update() == (["cmd.exe", "/d", "/c", "x.cmd", "1", "ERPF.exe"], tmp_path)


def test_source_runs_only_close(monkeypatch) -> None:
    from activity.main_window import MainWindow
    from bll.update import variant

    monkeypatch.setattr(variant, "is_frozen", lambda: False)
    win = MainWindow()
    win.show()
    _app.processEvents()
    assert win.close_for_relaunch() is False
    assert win.take_pending_update() is None
    assert not win.isVisible()


def test_the_first_start_after_switching_says_where(place) -> None:
    from activity.main_window import MainWindow

    old, new = place
    data_location.chosen_root()
    assert storage_move.execute(storage_move.plan(new, old)).ok
    data_location._FROZEN.clear()                                               # noqa: SLF001 - 重新打开程序
    win = MainWindow()
    try:
        note = win.say_storage_moved()
        assert note.startswith(f"存储位置换成了「{new}」。")
        assert win.say_storage_moved() == ""
    finally:
        win.close()
