"""侧栏「ERP」（离屏，2026-10-15）：本厂资料写了 ERP 地址才摆，点了交给 `bll/erp_web` 开 Edge 独立窗口。

它是「设置」上方的外部入口，**不是一页**：不进 `sidebar.buttons`（那一份是页面 key）、不可勾选、不亮、
没有右键菜单；露面 / 藏起会改侧栏的全高，紧凑档要重量。点了只在底栏说一句结果（铁律 12）。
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
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "https://erp.example.com/"


def _write_company(url: str | None) -> Path:
    """往（沙箱里的）数据盘 config 写一份本厂资料；None = 删掉那一份。"""
    from bll.config import user_config_dir

    path = user_config_dir() / "company.yaml"
    if url is None:
        path.unlink(missing_ok=True)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'name: "某某玻璃有限公司"\nerp:\n  url: "{url}"\n', encoding="utf-8")
    return path


@pytest.fixture
def launched(monkeypatch):
    from bll import erp_web

    got = []
    monkeypatch.setattr(erp_web, "LAUNCH_ENABLED", True)
    monkeypatch.setattr(erp_web, "find_edge", lambda: r"C:\Edge\msedge.exe")
    monkeypatch.setattr(erp_web, "_popen", lambda cmd: got.append(list(cmd)))
    monkeypatch.setattr(erp_web, "_startfile", lambda url: got.append(url))
    return got


def test_the_link_is_not_a_page_and_hides_by_default() -> None:
    from activity.nav_map import NAV_LINKS, SIDEBAR_KEYS
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    try:
        assert [k for k, _l, _i in NAV_LINKS] == ["erp"]
        assert "erp" not in SIDEBAR_KEYS and "erp" not in bar.buttons
        link = bar.links["erp"]
        assert link.isHidden() and not link.isCheckable()
        assert link.accessibleName() == "ERP"
        bar.set_link_visible("erp", True)
        assert not link.isHidden()
        bar.set_link_visible("erp", False)
        assert link.isHidden()
    finally:
        bar.deleteLater()


def test_clicking_the_link_only_asks_the_shell() -> None:
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    try:
        got, navs = [], []
        bar.link_requested.connect(got.append)
        bar.nav_requested.connect(navs.append)
        bar.set_current("home")
        bar.set_link_visible("erp", True)
        bar.links["erp"].click()
        assert got == ["erp"] and navs == []
        assert bar.current() == "home" and bar.buttons["home"].isChecked()
        assert not bar.links["erp"].isChecked()
    finally:
        bar.deleteLater()


def test_showing_the_link_remeasures_the_compact_size() -> None:
    """全高照「有没有 ERP 那一项」量：加了一项放不下就矮一档，拿掉了放得下就回来。"""
    from PySide6.QtWidgets import QWidget

    from ui.widgets.sidebar import Sidebar

    # 照壳层那样：侧栏挂在中央控件上、几何手摆（独立成窗的话，Qt 会把窗口撑到放得下，永远不进紧凑档）
    host = QWidget()
    host.resize(400, 2000)
    bar = Sidebar(parent=host)
    try:
        host.show()
        bar.setGeometry(0, 0, 200, 2000)
        _app.processEvents()
        full = bar.minimumSizeHint().height()
        bar.setGeometry(0, 0, 200, full + 4)                # 没有 ERP 时刚好放得下
        _app.processEvents()
        assert not getattr(bar, "_compact", False)
        bar.set_link_visible("erp", True)
        _app.processEvents()
        assert getattr(bar, "_compact", False)              # 多一项就放不下了
        assert all(b.property("compact") == "true" for b in bar._items())   # noqa: SLF001
        bar.set_link_visible("erp", False)
        _app.processEvents()
        assert not getattr(bar, "_compact", False)
    finally:
        host.hide()
        host.deleteLater()


def test_the_link_follows_the_rail_and_the_reveal_like_the_pages() -> None:
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    try:
        bar.set_link_visible("erp", True)
        bar.set_collapsed(True)
        assert bar.links["erp"].text() == ""                # 图标轨上字藏着、悬停是名字
        assert bar.links["erp"].toolTip() == "ERP"
        bar.set_collapsed(False)
        assert bar.links["erp"].text() == "ERP"
        assert bar.links["erp"].toolTip() == ""
    finally:
        bar.deleteLater()


def test_the_window_shows_the_link_only_when_the_company_profile_has_an_address(launched) -> None:
    from activity.main_window import MainWindow

    _write_company(None)
    win = MainWindow()
    try:
        assert win._sidebar.links["erp"].isHidden()          # noqa: SLF001
        _write_company(URL)
        win.refresh_identity()                               # 登录 / 刷新配置之后走这里
        assert not win._sidebar.links["erp"].isHidden()      # noqa: SLF001
        _write_company("")
        win.refresh_identity()
        assert win._sidebar.links["erp"].isHidden()          # noqa: SLF001
    finally:
        _write_company(None)
        win.close()


def test_clicking_erp_in_the_window_opens_edge_and_says_one_line(launched) -> None:
    from activity.main_window import MainWindow

    _write_company(URL)
    win = MainWindow()
    try:
        link = win._sidebar.links["erp"]                     # noqa: SLF001
        assert not link.isHidden()
        before = win.current_page_key()
        link.click()
        [cmd] = launched
        assert cmd[0] == r"C:\Edge\msedge.exe" and cmd[1] == f"--app={URL}"
        assert win._footer._alarm_text.text() == "已打开 ERP。"   # noqa: SLF001
        assert win.current_page_key() == before              # 不是一页：不切页
    finally:
        _write_company(None)
        win.close()


def test_a_bad_address_in_the_profile_says_why_and_starts_nothing(launched) -> None:
    from activity.main_window import MainWindow

    _write_company("file:///C:/Windows/notepad.exe")
    win = MainWindow()
    try:
        win._sidebar.links["erp"].click()                    # noqa: SLF001
        assert launched == []
        assert win._footer._alarm_text.text() == "本厂资料里的 ERP 地址不对：不是 http 或 https 开头。"  # noqa: SLF001
    finally:
        _write_company(None)
        win.close()
