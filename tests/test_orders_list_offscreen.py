"""订单页签「订单为主、任务单为详情」（离屏，2026-09-07 用户拍板）。

背景：共库后 RDS 里 347 个订单有 340 个来自 ERP 镜像、一张任务单都没有；此前订单页签只画任务单，
整页空着、底栏却写「订单 347 个」。锁五件事：
1. 订单主表列全所有订单，包括没有任务单的；「任务单数」那一列 2026-09-25 去掉了（改版），
   有没有任务单看「订单概况」那句「其中 N 个已有任务单」——数还是那份 `task_sheet_counts`；
2. 点一行 = 只选中它（2026-09-11 用户第 5 条：不再进入筛选；收窄改走右键；2026-09-28 起也不定当前单）；
3. 半截订单号按包含匹配筛订单列表，且不算锁定（2026-10-23 起一单只有订单号；没有号的单那一格写「未提供」）；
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
        ("", "山东冠鲁玻璃", "", "erpf"),          # 还没有 JX 号的单：空着（2026-10-23 起不再补 LS 临时号）
    ):
        conn.execute("INSERT INTO orders(order_no, customer, project_name, source)"
                     " VALUES(?,?,?,?)", (no, customer, project, source))
    oid = conn.execute("SELECT id FROM orders WHERE order_no='JX260801001'").fetchone()["id"]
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
    assert sorted(nos) == ["JX260801001", "JX260801002", "未提供"]
    assert page._orders_note.text() == ""  # noqa: SLF001 - 2026-09-08：没筛选就不念数目
    # 任务单照旧按检索条件数出来（台账那句「共 2 张任务单」；那张建着不挂的明细表 2026-10-04 删了）
    assert page._sheets_listed == 2  # noqa: SLF001
    assert "共 2 张任务单、3 个订单" in page.apply_params({})


def test_task_sheet_count_left_the_table_but_still_feeds_the_summary(monkeypatch, tmp_path) -> None:
    """2026-09-25 改版：订单表不再有「任务单数」那一列，表格里没有一格写着张数（2026-10-23 只用订单号：
    合同号、单据号两列并成「订单号」一列，七列）；
    「有没有任务单」这件事挪到「订单概况」——范围那一句「其中 N 个已有任务单」照旧按
    `task_sheet_counts` 数（3 单里 1 单挂着 2 张）。"""
    page = _page(monkeypatch, tmp_path)
    t = page._orders_table  # noqa: SLF001
    headers = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
    assert headers == ["订单号", "客户名称", "项目名称", "状态", "来源", "下单日期", "交货日期"]
    assert "任务单数" not in headers
    for r in range(t.rowCount()):
        assert len([c for c in range(t.columnCount()) if t.item(r, c) is not None]) == 7
    assert "订单：3 个（其中 1 个已有任务单）" in page._summary.text()  # noqa: SLF001


def _click_row(page, no: str) -> None:
    """真点一下订单表里那一行（不带修饰键）。"""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    t = page._orders_table  # noqa: SLF001
    page.set_view_mode("rows", remember=False)
    page.resize(1200, 800)
    page.show()
    _app.processEvents()
    r = _col_texts(t, _NO_COL).index(no)
    QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     t.visualItemRect(t.item(r, 1)).center())
    _app.processEvents()


def test_click_row_only_selects_it_and_changes_no_filter(monkeypatch, tmp_path) -> None:
    """点一行**只是选中它**：不往检索栏写字、不改变看到的范围（2026-09-11 用户第 5 条），
    2026-09-28 起也不再定当前单、不写任何一句话（用户「单击一个文件夹后台不应该有任何的计算和操作」）。"""
    page = _page(monkeypatch, tmp_path)
    try:
        t = page._orders_table  # noqa: SLF001
        stats, ledger = page._stats.text(), page._ledger_note.text()  # noqa: SLF001
        _click_row(page, "JX260801002")
        selected = t.selectionModel().selectedRows()
        assert len(selected) == 1
        assert t.item(selected[0].row(), _NO_COL).text() == "JX260801002"
        assert page.current_order_id() is None, "点一行不定当前单"
        assert t.rowCount() == 3
        # 检索栏一个字都没被写进去，范围原样；页眉与列表头那两句也一个字没变
        assert page._f_order_no.text() == ""    # noqa: SLF001
        assert page._f_customer.text() == ""    # noqa: SLF001
        assert page.scoped_order_id() is None
        assert page._sheets_listed == 2         # noqa: SLF001 - 任务单的范围没被缩掉
        assert page._stats.text() == stats and page._ledger_note.text() == ledger  # noqa: SLF001
        assert "名下" not in page._files_note.text()    # noqa: SLF001 - 范围照检索条件说，不照选中说
    finally:
        page.close()


def test_current_order_is_always_visible_in_the_header(monkeypatch, tmp_path) -> None:
    """当前单（点进去的那个文件夹）必须常显在页眉——否则「归到订单 / 导入资料 / 导出订单」打在哪一单
    上就看不出来（2026-09-11 审出的 high）。2026-09-28 起当前单只来自「点进去」与检索栏的完整订单号，
    原先那半句「未按它筛选」（单击选中而列表没缩）不再有。"""
    page = _page(monkeypatch, tmp_path)
    assert "当前单" not in page._stats.text()          # noqa: SLF001 - 没有就不说
    oid = page._order_index["JX260801002"]             # noqa: SLF001
    page.enter_folder(oid)
    head = page._stats.text()                          # noqa: SLF001
    assert "当前单：JX260801002" in head
    assert "未按它筛选" not in head
    assert "JX260801002" in page._summary.text()       # noqa: SLF001 - 概况讲的就是这一单
    page.leave_folder()
    assert "当前单" not in page._stats.text(), "出来就不是当前单了（同资源管理器「向上」）"  # noqa: SLF001


def test_a_clicked_row_does_not_beat_a_locked_search_box(monkeypatch, tmp_path) -> None:
    """检索栏锁着 A 单时点 B 行：高亮换到 B（点得动、不跳回 A），当前单仍是 A——那把锁是人明着填的；
    双击 B 才进 B 的文件夹、B 才成为当前单（2026-09-28 前是「点中的行比检索栏文本更硬」）。"""
    page = _page(monkeypatch, tmp_path)
    try:
        page._f_order_no.setText("JX260801001")            # noqa: SLF001 - 先锁 A
        page.refresh()
        assert page.current_order_no() == "JX260801001"
        _click_row(page, "JX260801002")
        sel = page._orders_table.selectionModel().selectedRows()  # noqa: SLF001
        assert [page._orders_table.item(i.row(), _NO_COL).text() for i in sel] == ["JX260801002"]  # noqa: SLF001
        assert page.current_order_no() == "JX260801001"
        r = _col_texts(page._orders_table, _NO_COL).index("JX260801002")  # noqa: SLF001
        page._orders_table.cellDoubleClicked.emit(r, 0)    # noqa: SLF001
        assert page.current_order_no() == "JX260801002"
    finally:
        page.close()


def test_only_this_customer_clears_the_order_no_box(monkeypatch, tmp_path) -> None:
    """「只看这个客户」说了只按客户看，就不能还叠着上一个订单号的筛选。"""
    page = _page(monkeypatch, tmp_path)
    page._f_order_no.setText("JX260801001")            # noqa: SLF001
    page.refresh()
    row = _col_texts(page._orders_table, _NO_COL).index("未提供")  # noqa: SLF001
    page._filter_by_order_row(row, by_customer=True)   # noqa: SLF001
    assert page._f_order_no.text() == ""               # noqa: SLF001
    assert page._f_customer.text() == "山东冠鲁玻璃"    # noqa: SLF001


def test_only_this_order_on_a_numberless_order_narrows_by_customer(monkeypatch, tmp_path) -> None:
    """没有订单号的单填不进订单号框：「只看这一单」退而按客户收窄，并照实说（2026-10-23）。"""
    page = _page(monkeypatch, tmp_path)
    row = _col_texts(page._orders_table, _NO_COL).index("未提供")  # noqa: SLF001
    said = page._filter_by_order_row(row)              # noqa: SLF001
    assert "订单号未提供" in said and "山东冠鲁玻璃" in said
    assert page._f_order_no.text() == "" and page._f_customer.text() == "山东冠鲁玻璃"  # noqa: SLF001


def test_filter_by_this_order_is_the_right_click_action(monkeypatch, tmp_path) -> None:
    """从前点击干的事（按这一单收窄）搬到了右键：「只看这一单」「只看这个客户」。"""
    page = _page(monkeypatch, tmp_path)
    t = page._orders_table  # noqa: SLF001
    row = _col_texts(t, _NO_COL).index("JX260801002")
    said = page._filter_by_order_row(row)   # noqa: SLF001
    assert "JX260801002" in said
    assert page._f_order_no.text() == "JX260801002"   # noqa: SLF001
    assert page.scoped_order_id() is not None
    assert page._sheets_listed == 0                   # noqa: SLF001 - 那一单没有任务单
    assert page._orders_table.rowCount() == 3         # noqa: SLF001 - 订单列表仍看得到全部

    page._clear_filters()                             # noqa: SLF001
    row = _col_texts(t, _NO_COL).index("JX260801001")
    said = page._filter_by_order_row(row, by_customer=True)   # noqa: SLF001
    assert "山东冠鲁玻璃" in said
    assert page._f_customer.text() == "山东冠鲁玻璃"   # noqa: SLF001
    assert sorted(_col_texts(page._orders_table, _NO_COL)) == ["JX260801001", "未提供"]  # noqa: SLF001


def test_right_click_menu_carries_the_two_filter_actions(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QMenu

    page = _page(monkeypatch, tmp_path)
    menu = QMenu()
    page._orders_menu_extra(menu, [page._order_rows[0]])   # noqa: SLF001
    texts = [a.text() for a in menu.actions()]
    assert "只看这一单" in texts
    assert any(t.startswith("只看客户") for t in texts)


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
    assert page._sheets_listed == 0  # noqa: SLF001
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
