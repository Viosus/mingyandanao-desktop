# -*- coding: utf-8 -*-
"""明言AI 看得见另外半边屏幕：壳层这一半（2026-12-12 用户第 8 条，离屏）。

要钉住的：
- `activity/env_screen.py`：口令框一个字不取、藏着的不摘、表格照看得见的行摘；
- 设置、权限管理、关于只交组名；没有看价权限的报价页只交段名；
- `MainWindow.agent_env`：明言AI 在右半边时左边那一页（标正在用）、分屏两格、单独窗口、明言AI 占满时底下那一页、
  主窗口最小化前停的那一页都交；明言AI 页自己不交；整理页的文件名只在整理页摆在屏幕上时交；
- 点卡回程之前对话页现拼一份快照交给回程（`ChatResumeWorker(env=)`）。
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
from PySide6.QtWidgets import (QApplication, QLabel, QLineEdit, QTableWidget, QTableWidgetItem,  # noqa: E402
                               QVBoxLayout, QWidget)

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


# ---------------------------------------------------------------- 公共件

def test_walk_skips_password_fields_hidden_widgets_and_hidden_rows():
    from activity import env_screen as es

    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(QLabel("客户：冠鲁"))
    secret = QLineEdit("abc123")
    secret.setEchoMode(QLineEdit.EchoMode.Password)
    lay.addWidget(secret)
    hidden = QLabel("藏着的字")
    hidden.setVisible(False)
    lay.addWidget(hidden)
    table = QTableWidget(3, 2)
    table.setHorizontalHeaderLabels(["编号", "宽"])
    for r in range(3):
        table.setItem(r, 0, QTableWidgetItem(f"BL-{r}"))
        table.setItem(r, 1, QTableWidgetItem(str(1000 + r)))
    table.setRowHidden(1, True)
    lay.addWidget(table)
    got = es.walk(page)
    assert "客户：冠鲁" in got and "编号 · 宽" in got
    assert "BL-0 · 1000" in got and "BL-2 · 1002" in got and "BL-1 · 1001" not in got
    assert not any("abc123" in x for x in got), "口令框一个字不取"
    assert "藏着的字" not in got
    assert es.text_of(secret) == ""
    packed = es.pack(["a", "", "b"])
    assert packed == {"lines": ["a", "b"], "detail": "a\nb"}
    # 本机路径只留最后那一截名字，网址、时间、比例不碰
    assert es.flat("导出到:D:\\数据\\exports") == "导出到:exports"
    assert es.flat("网址 https://x.com/a 时间 10:30 比例 1:5") == "网址 https://x.com/a 时间 10:30 比例 1:5"
    page.deleteLater()


# ---------------------------------------------------------------- 主窗口

@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1600, 900)
    w.show()
    w._sidebar.set_timing(10_000_000, 0, 0)                          # noqa: SLF001
    w._sidebar.set_collapsed(True)                                     # noqa: SLF001
    _settle()
    yield w
    try:
        if w.isMinimized():
            w.showNormal()
        for holder in list(w._windows.values()):                       # noqa: SLF001
            holder.close()
        w.close()
    except RuntimeError:
        pass
    _settle()


def _screens(env: dict) -> dict:
    return {s["key"]: s for s in env.get("screens") or []}


def test_the_page_beside_the_ai_panel_is_on_screen_and_marked_active(win):
    win._go("format")                                                  # noqa: SLF001
    win.open_ai_panel(focus=False)
    _settle()
    env = win.agent_env()
    screens = _screens(env)
    assert env["host"] == "panel" and env["minimized"] is False
    assert screens["format"]["role"] == "work" and screens["format"]["active"]
    assert any(x.startswith("转成什么格式：") for x in screens["format"]["lines"])
    assert "chat" not in screens, "明言AI 页自己不交"
    assert "format_files" in env, "整理页摆在屏幕上：框里的文件照旧交"
    win._go("check")                                                   # noqa: SLF001
    _settle()
    env = win.agent_env()
    assert "format_files" not in env, "整理页不在屏幕上就不交它框里的文件"
    assert any(x.startswith("核对框 1") for x in _screens(env)["check"]["lines"])


def test_split_panes_windows_and_the_page_under_a_full_width_ai(win):
    win._go("format")                                                  # noqa: SLF001
    win._go("check")                                                   # noqa: SLF001
    _settle()
    if win.split_with("format", "left"):
        _settle()
        screens = _screens(win.agent_env())
        assert {screens["format"]["role"], screens["check"]["role"]} == {"left", "right"}
        win.unsplit()
        _settle()
    win._go("home")                                                    # noqa: SLF001
    win.open_in_window("format")
    _settle()
    screens = _screens(win.agent_env())
    assert screens["format"]["role"] == "window" and not screens["format"]["active"]
    assert screens["home"]["role"] == "work"
    win.show_chat_page(focus=False)
    _settle()
    env = win.agent_env()
    assert env["host"] == "page" and env["page"] == "chat"
    assert _screens(env)["home"]["role"] == "under" and not _screens(env)["home"]["active"], \
        "看不见的那一页不标正在用（复核 2026-12-12）"


def test_a_minimized_main_window_still_says_the_page_it_stopped_on(win):
    win._go("check")                                                   # noqa: SLF001
    _settle()
    win.showMinimized()
    _settle()
    if not win.isMinimized():
        pytest.skip("这个离屏平台不认最小化")
    screens = _screens(win.agent_env())
    assert screens["check"]["role"] == "minimized" and not screens["check"]["active"]


def test_settings_and_access_give_group_names_only(win):
    win._go("settings")                                                # noqa: SLF001
    _settle()
    page = win._pages["settings"]                                      # noqa: SLF001
    got = page.env_screen()
    assert len(got["lines"]) <= 1 and all(x.startswith("眼前是这一组：") for x in got["lines"])
    assert got["detail"] == "\n".join(got["lines"]), "设置页不交格子里的值"
    about = win._pages.get("about")                                    # noqa: SLF001
    if about is not None:
        assert about.env_screen() == {"lines": [], "detail": ""}


def test_the_quote_page_without_price_permission_gives_the_section_name_only(win, monkeypatch):
    import activity.pricing_activity as pa

    win._go("pricing")                                                 # noqa: SLF001
    _settle()
    monkeypatch.setattr(pa, "can_see_price", lambda: False)
    got = win._pages["pricing"].env_screen()                           # noqa: SLF001
    assert all(x.startswith("眼前是这一段：") for x in got["lines"])
    assert got["detail"] == "\n".join(got["lines"])


def test_a_page_that_throws_only_gives_its_title(win, monkeypatch):
    win._go("check")                                                   # noqa: SLF001
    win.open_ai_panel(focus=False)
    _settle()
    monkeypatch.setattr(win._pages["check"], "env_screen",            # noqa: SLF001
                        lambda: (_ for _ in ()).throw(RuntimeError("坏了")))
    screens = _screens(win.agent_env())
    assert screens["check"]["title"] and screens["check"]["lines"] == []


def test_a_resume_takes_a_fresh_snapshot_on_the_ui_thread(win, monkeypatch):
    import activity.chat_activity as ca

    chat = win._chat                                                   # noqa: SLF001
    seen: dict = {}

    class FakeWorker:
        def __init__(self, service, state, approved, parent, **kw):
            seen.update(kw)

        def start(self):
            seen["started"] = True

    monkeypatch.setattr(ca, "ChatResumeWorker", FakeWorker)
    monkeypatch.setattr(chat, "_wire_worker", lambda worker: None)
    monkeypatch.setattr(chat, "_set_busy", lambda *a, **k: None)
    monkeypatch.setattr(chat, "_service", object())
    chat.env_provider = lambda: {"screens": [{"key": "format", "title": "整理"}]}
    chat._start_resume(object(), True, None)                          # noqa: SLF001
    assert seen["started"] and seen["env"] == {"screens": [{"key": "format", "title": "整理"}]}
    chat.env_provider = lambda: {}
    chat._start_resume(object(), True, None)                          # noqa: SLF001
    assert seen["env"] is None, "拼不出就照用这一轮开头那一份"


def test_walk_says_what_is_selected_and_starts_from_the_rows_in_view():
    """复核（2026-12-12）：原先表格恒从第一行摘、不说选中的是哪一格，人滚到第 40 行点一格问「这一格」，模型拿不准。"""
    from PySide6.QtWidgets import QAbstractItemView

    from activity import env_screen as es

    page = QWidget()
    lay = QVBoxLayout(page)
    table = QTableWidget(60, 2)
    table.setHorizontalHeaderLabels(["编号", "宽"])
    for r in range(60):
        table.setItem(r, 0, QTableWidgetItem(f"BL-{r + 1}"))
        table.setItem(r, 1, QTableWidgetItem(str(1000 + r)))
    lay.addWidget(table)
    page.resize(400, 300)
    page.show()
    _settle()
    table.scrollToItem(table.item(40, 0), QAbstractItemView.ScrollHint.PositionAtTop)
    table.setCurrentCell(41, 1)
    _settle()
    start = es.first_shown_row(table)
    assert start >= 30, "视口最上面那一行"
    got = es.walk(page)
    assert "选中的一格：第 42 行「宽」：1041" in got
    assert any(x.startswith("（滚到了第") for x in got)
    assert f"BL-{start + 1} · {1000 + start}" in got and "BL-1 · 1000" not in got, "从眼前那几行摘"
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.selectRow(44)
    assert es.picked(table) == ["选中：BL-45 · 1044"]
    page.deleteLater()


def test_the_resource_page_summary_follows_the_scope_view(win):
    """复核（2026-12-12）：「当前范围的全部文件」那一层原先落到列表层那一支，说的是检索栏与「列着 N 个订单文件夹」。"""
    win._go("orders")                                                  # noqa: SLF001
    _settle()
    page = win._pages["orders"]                                        # noqa: SLF001
    page.enter_scope_view()
    _settle()
    got = page.env_screen()
    assert got["lines"] and got["lines"][0].startswith("看的是：当前范围")
    assert not any("个订单文件夹" in x for x in got["lines"])
    page.handle_back()
    _settle()
    assert any("个订单文件夹" in x for x in page.env_screen()["lines"]), "回到列表层照旧说列着几个"


def test_env_note_off_captures_nothing_from_the_screen(win, monkeypatch):
    """复核（2026-12-12）：`agent.env_note` 关着时壳层不摘屏幕上的字（原先照摘、交下去，模型调工具就拿得到）。"""
    from bll.agent import env as env_mod

    win._go("format")                                                  # noqa: SLF001
    win.open_ai_panel(focus=False)
    _settle()
    monkeypatch.setattr(env_mod, "enabled", lambda: False)
    called = []
    monkeypatch.setattr(win._pages["format"], "env_screen",            # noqa: SLF001
                        lambda: called.append(1) or {"lines": ["x"]})
    assert win.agent_env()["screens"] == [] and not called


def test_excel_and_todos_pages_say_what_is_selected(win):
    from bll.todos.model import TodoItem

    excel = win._pages.get("excel")                                    # noqa: SLF001
    if excel is not None:
        t = excel._table                                               # noqa: SLF001
        t.setRowCount(5)
        t.setColumnCount(4)
        t.setItem(4, 3, QTableWidgetItem("620"))
        excel._sheet = "Sheet1"                                        # noqa: SLF001
        t.setCurrentCell(4, 3)
        got = excel.env_screen()
        assert "选中的格：D5：620" in got["lines"] and "分表：Sheet1" in got["lines"]
    todos = win._pages["todos"]                                        # noqa: SLF001
    feed = todos._feed                                                 # noqa: SLF001
    if feed is not None:
        feed._remote = [TodoItem("manual", "meeting:900:3", "给冠鲁回电话", remind_at="2099-01-02 09:00",  # noqa: SLF001
                                 remote=True, editable=True)]
        feed.changed.emit()
        todos.select_key("meeting:900:3")
        got = todos.env_screen()
        assert any(x.startswith("选中：给冠鲁回电话") and "2099-01-02 09:00" in x for x in got["lines"])
