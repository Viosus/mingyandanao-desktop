"""半屏（与会话五五分）宽度下接单页按钮不许被裁（2026-09-07 用户反馈 3：图纸与合同界面按钮文字被遮挡）。"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

HALF_WIDTH = 640


def _use_temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "half.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))


def _settle():
    for _ in range(3):
        QApplication.processEvents()


def test_files_tab_buttons_not_clipped_at_half_width(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page.resize(HALF_WIDTH, 900)
    page.show()
    page._tabs.setCurrentIndex(1)  # noqa: SLF001
    _settle()
    for b in page._files_buttons:  # noqa: SLF001
        assert b.isVisible(), b.text()
        assert b.width() >= b.sizeHint().width() - 2, f"「{b.text()}」被压窄：{b.width()} < {b.sizeHint().width()}"
    page.close()


def test_search_bar_action_buttons_not_clipped_at_half_width(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page.resize(HALF_WIDTH, 900)
    page.show()
    _settle()
    for b in (page._customer_btn, page._new_order_btn, page._rename_order_btn,  # noqa: SLF001
              page._doc_no_btn, page._del_order_btn):  # noqa: SLF001
        assert b.width() >= b.sizeHint().width() - 2, f"「{b.text()}」被压窄：{b.width()} < {b.sizeHint().width()}"
    page.close()
