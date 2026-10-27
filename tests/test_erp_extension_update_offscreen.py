"""ERP 助手扩展由电脑版代为更新——壳层那一半（`activity/update_controller.py` 的 `_ExtWorker`，离屏，2026-10-27）。

钉住的：
- `service.AUTO` 关着时扩展那一路的定时器也不排；开着才排；关窗停掉；
- 自动那一路不问人：装成了底栏写「ERP 助手扩展已更新到 X。」，没装成写原因；没新版 / 本厂没用 ERP / 连不上一句不说；
- 别的电脑版进程先装好了同一版、关窗时停下来了，不算没装成；
- 「检查更新」两路一起查，扩展那句「已是最新」不盖掉电脑版的结果；
- 关于页「软件」框：本厂用 ERP 时多一行「ERP 助手扩展」，不用就没有这一行。

全是假的 `erp_extension.check` / `install`，不联网。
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

from bll.update import erp_extension as ext  # noqa: E402
from bll.update import service  # noqa: E402
from bll.update.config import settings as _settings  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


def _until(pred, ms: int = 5000) -> bool:
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        _app.processEvents()
        if pred():
            return True
        QTest.qWait(10)
    return bool(pred())


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    for _ in range(3):
        _app.processEvents()
    yield w
    try:
        w._update_ctl.stop()                                   # noqa: SLF001
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _info(version: str = "1.3.0") -> ext.ExtensionInfo:
    return ext.ExtensionInfo(version=version, file=f"ERP-extension-{version}.zip", size=10, sha256="0" * 64,
                             url="http://x/erpf/y.zip", erp_hosts=("bjjxqc.lkderp.com",))


def _fake(monkeypatch, *, check, install=None) -> list:
    calls: list = []

    def fake_check(**kw):
        calls.append("check")
        return check

    def fake_install(info, **kw):
        calls.append(("install", info.version))
        return install

    monkeypatch.setattr(ext, "check", fake_check)
    monkeypatch.setattr(ext, "install", fake_install)
    return calls


def test_the_extension_timer_follows_auto_and_stop(win, monkeypatch) -> None:
    ctl = win._update_ctl                                      # noqa: SLF001
    ctl.start()
    assert not ps.update_state(win)["ext_armed"], "AUTO 关着（conftest 会话级）不排"
    monkeypatch.setattr(service, "AUTO", True)
    monkeypatch.setattr("bll.update.config.settings", lambda cfg=None: dict(_settings(), enabled=True))
    ctl.start()
    assert ps.update_state(win)["ext_armed"]
    ctl.stop()
    assert not ps.update_state(win)["ext_armed"]


def test_an_installed_extension_goes_to_the_footer_without_asking(win, monkeypatch) -> None:
    calls = _fake(monkeypatch, check=(_info(), "有新版本"), install=("1.3.0", ext.said_updated("1.3.0")))
    ctl = win._update_ctl                                      # noqa: SLF001
    asked: list = []
    ctl._exec_dialogs = False                                  # noqa: SLF001
    ctl._dialog_hook = lambda *a: asked.append(a) or False     # noqa: SLF001
    ctl._begin_ext()                                           # noqa: SLF001
    assert _until(lambda: ps.footer_text(win._footer) == ext.said_updated("1.3.0"))   # noqa: SLF001
    assert calls == ["check", ("install", "1.3.0")]
    assert asked == [], "签过名的扩展包不问人"


def test_a_failed_install_says_why(win, monkeypatch) -> None:
    _fake(monkeypatch, check=(_info(), "有新版本"), install=(None, "ERP 助手扩展没下载成：连不上下载服务器。"))
    win._update_ctl._begin_ext()                               # noqa: SLF001
    assert _until(lambda: ps.footer_text(win._footer) == "ERP 助手扩展没下载成：连不上下载服务器。")   # noqa: SLF001


@pytest.mark.parametrize("check,install", [
    ((None, ext.SAID_NO_ERP), None),
    ((None, ext.said_latest("1.3.0")), None),
    ((None, "连不上下载服务器。"), None),
    ((_info(), "有新版本"), (None, ext.said_latest("1.3.0"))),          # 别的电脑版进程先装好了
    ((_info(), "有新版本"), (None, ext.client.SAID_STOPPED)),           # 关窗时停下来了
])
def test_quiet_outcomes_say_nothing(win, monkeypatch, check, install) -> None:
    _fake(monkeypatch, check=check, install=install)
    before = ps.footer_text(win._footer)                       # noqa: SLF001
    win._update_ctl._begin_ext()                               # noqa: SLF001
    assert _until(lambda: not ps.update_state(win)["ext_running"])
    for _ in range(5):
        _app.processEvents()
    assert ps.footer_text(win._footer) == before               # noqa: SLF001


def test_manual_check_runs_both_and_keeps_the_desktop_sentence(win, monkeypatch) -> None:
    calls = _fake(monkeypatch, check=(None, ext.said_latest("1.3.0")))
    monkeypatch.setattr("bll.update.state.mark_checked", lambda *a, **k: True)
    said = service.said_latest()
    monkeypatch.setattr(service, "check", lambda **kw: (None, said))
    win._update_ctl.check_now()                                # noqa: SLF001
    assert _until(lambda: ps.footer_text(win._footer) == said and calls == ["check"]   # noqa: SLF001
                  and not ps.update_state(win)["ext_running"])
    for _ in range(5):
        _app.processEvents()
    assert ps.footer_text(win._footer) == said                 # noqa: SLF001


def test_about_shows_the_extension_row_only_for_a_factory_with_erp(monkeypatch) -> None:
    from activity.about_activity import AboutPanel

    panel = AboutPanel()
    panel.refresh()
    labels = [w.text() for w in panel.findChildren(QLabel)]
    assert "ERP 助手扩展" not in labels, "测试里本厂资料没写 ERP 地址"
    monkeypatch.setattr(ext, "status", lambda prof=None: "1.3.0（D:\\数据\\erp_extension）")
    panel.refresh()
    from ui.widgets.flow_label import FlowLabel

    values = [w.text() for w in panel.findChildren(FlowLabel)]
    labels = [w.text() for w in panel.findChildren(QLabel)]
    assert "ERP 助手扩展" in labels
    assert "1.3.0（D:\\数据\\erp_extension）" in values
