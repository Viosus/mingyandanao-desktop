"""订单页签「订单为主、任务单为详情」（离屏，2026-09-07 用户拍板）。

背景：共库后 RDS 里 347 个订单有 340 个来自 ERP 镜像、一张任务单都没有；此前订单页签只画任务单，
整页空着、底栏却写「订单 347 个」。锁五件事：
1. 订单主表列全所有订单，包括没有任务单的；「任务单数」列如实；
2. 点一行 = 锁定当前单，且列表**不**缩成那一单（还能看到全部）；
3. 半截单号按包含匹配筛订单列表，且不算锁定；
4. 有订单没任务单时不再说「库里还没有单据」；
5. 空库仍是「库里还没有订单」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_NO_COL = 0
_SHEETS_COL = 8


def _use_temp_db(monkeypatch, tmp_path, name: str) -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def _seed(db_path: str) -> None:
    from bll.sources.store import upsert_customer
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    upsert_customer(conn, "山东冠鲁玻璃", aliases=["冠鲁玻璃"])
    for no, customer, project, source in (
        ("JX260801001", "山东冠鲁玻璃", "歇甲庄", "lkd"),
        ("JX260801002", "别家", "项目二", "lkd"),
        ("LS260907001", "山东冠鲁玻璃", "", "erpf"),
    ):
        conn.execute("INSERT INTO orders(contract_no, customer, project_name, source)"
                     " VALUES(?,?,?,?)", (no, customer, project, source))
    oid = conn.execute("SELECT id FROM orders WHERE contract_no='JX260801001'").fetchone()["id"]
    for task_no in ("JX260801001.1", "JX260801001.2"):
        conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, order_date)"
                     " VALUES(?,?,'山东冠鲁玻璃','歇甲庄','2026-08-01')", (oid, task_no))
    conn.commit()
    conn.close()


def _page(monkeypatch, tmp_path, *, seed=True):
    db_path = _use_temp_db(monkeypatch, tmp_path, "orders_list.db")
    if seed:
        _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001 - 离屏不能 exec 模态框
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    return page


def _col_texts(table, col: int) -> list[str]:
    return [table.item(r, col).text() if table.item(r, col) else "" for r in range(table.rowCount())]


def test_lists_every_order_even_without_task_sheets(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    t = page._orders_table  # noqa: SLF001
    nos = _col_texts(t, _NO_COL)
    assert sorted(nos) == ["JX260801001", "JX260801002", "LS260907001"]
    sheets = dict(zip(nos, _col_texts(t, _SHEETS_COL)))
    assert sheets == {"JX260801001": "2", "JX260801002": "0", "LS260907001": "0"}
    assert page._orders_note.text() == ""  # noqa: SLF001 - 2026-09-08：没筛选就不念数目
    # 下半部任务单表仍在、仍列着那 2 张
    assert page._table.rowCount() == 2  # noqa: SLF001
    assert "任务单 2 张" in page._sheets_note.text()  # noqa: SLF001


def test_click_row_locks_current_order_without_collapsing_list(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    t = page._orders_table  # noqa: SLF001
    row = _col_texts(t, _NO_COL).index("JX260801002")
    page._on_order_row_clicked(row, 0)  # noqa: SLF001
    assert page.current_order_no() == "JX260801002"
    # 列表没有缩成一行，且当前单那一行被选中
    assert t.rowCount() == 3
    selected = t.selectionModel().selectedRows()
    assert len(selected) == 1
    assert t.item(selected[0].row(), _NO_COL).text() == "JX260801002"
    # 任务单表随当前单同筛：那一单没有任务单
    assert page._table.rowCount() == 0  # noqa: SLF001


def test_partial_order_no_filters_list_but_does_not_lock(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    page._f_order_no.setText("JX2608")  # noqa: SLF001
    page.refresh()
    assert sorted(_col_texts(page._orders_table, _NO_COL)) == ["JX260801001", "JX260801002"]  # noqa: SLF001
    assert page.current_order_id() is None
    # 2026-09-08：不再报数目，但「这张表是筛过的」必须说
    assert "筛选" in page._orders_note.text()  # noqa: SLF001


def test_orders_without_sheets_do_not_claim_empty_library(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")  # noqa: SLF001 - 这个客户只有订单、没有任务单
    page.refresh()
    assert page._orders_table.rowCount() == 1  # noqa: SLF001
    assert page._table.rowCount() == 0  # noqa: SLF001
    assert page._hint.text() == ""  # noqa: SLF001 - 刷新不再往底栏写字


def test_empty_library_says_nothing_now(monkeypatch, tmp_path) -> None:
    """空库不再挂「库里还没有订单」「点导入资料…」那两句（2026-09-08 用户第 2 条）。

    空表本身就说明了「没有数据」；导入的入口是常驻的「导入资料」按钮，不必每次刷新再劝一遍。
    """
    page = _page(monkeypatch, tmp_path, seed=False)
    assert page._orders_table.rowCount() == 0  # noqa: SLF001
    assert page._orders_note.text() == ""      # noqa: SLF001
    assert page._hint.text() == ""             # noqa: SLF001
    assert page._bar.isHidden()                # noqa: SLF001


def test_on_enter_summary_counts_orders_and_sheets(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    said = page.on_enter({})
    assert "3 个订单" in said and "2 张任务单" in said
