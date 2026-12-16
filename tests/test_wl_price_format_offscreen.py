"""整理页「转 Excel」第二个框里的「价格确认书（联动调价）」（2026-12-15）：库里有台账的厂露出这一页时在后台查一次，
查到了才摆；没有台账的厂不摆。离屏、零联网，库是会话沙箱里那一份 SQLite。"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import yaml  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"


@pytest.fixture
def page(monkeypatch):
    from activity import upload_tasks
    from activity.format_activity import FormatActivity
    from bll.ai import company_data
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    monkeypatch.setattr(upload_tasks, "SYNC", True)
    monkeypatch.setattr(company_data, "_CACHE", {})
    _app = QApplication.instance() or QApplication([])
    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    yield p
    try:
        for t in p.findChildren(QThread):
            t.wait(30000)
        p.deleteLater()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _options(page) -> list:
    page.choose_target("xlsx")
    combo = page._layout_combo     # noqa: SLF001
    return [combo.itemData(i) for i in range(combo.count())]


def test_the_option_appears_once_the_ledger_is_found(page):
    from bll.ai import company_data
    from bll.formats import planner
    from bll.pricing import price_adjust
    from bll.store import db

    assert planner.WL_PRICE not in _options(page)
    page._check_company_data()     # noqa: SLF001 - 露出来时那一下（showEvent）
    assert planner.WL_PRICE not in _options(page), "库里没有台账：不摆"
    assert not company_data.due(), "查过了，十分钟之内不再查"

    conn = db.connect()
    try:
        price_adjust.save_ledger(conn, "wl", yaml.safe_load(FIXTURE.read_text(encoding="utf-8")))
        conn.commit()
    finally:
        conn.close()
    company_data._CACHE.clear()    # noqa: SLF001 - 过期了
    page._check_company_data()     # noqa: SLF001
    assert planner.WL_PRICE in _options(page)
    assert page._data_task is None  # noqa: SLF001 - 查完放下，下一次还能再查
