"""进文件夹 / 回列表的往返预算（2026-10-04 卡顿与瘦身，W03）。

用户报「双击以后卡」：共库一次往返 40～60 毫秒，而首页双击一张卡片原先整页列两遍再算收件箱
（三次连库、七十来条往返），资源页双击一张卡片两次连库、五十来条，回列表十九条。这里锁的是：
1. 点名订单编号进文件夹（首页双击交过来的 `{order_id, focus: folder}`）不再先整页刷一遍，
   列表那一层刚列好时只列文件夹那一层（`_open_folder_async`：一趟后台读，文件夹与收件箱当场核对同一条连接；
   这里 `upload_tasks.SYNC` 当场跑完，数到的就是那一趟的账）；
2. 按关键词定位**照旧先刷**（「列不出不等于没有」，2026-09-15）；
3. 列表那一层不是新的（从没列过 / 检索栏改过没回车 / 别处删了 / 别处改了号）时行为不变；
4. 整页刷新里重复的那几条收掉之后，读隐藏数据的地方（台账、补传）照旧拿得到，沟通记录一条不取
   （那张建着不挂的表 2026-10-04 D2 删了）；
5. `customer_overview` 的几处省往返：文件只取用得着的列（输出逐格不变）、订单概况一句取齐（数不变）。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 搭一个小库 + 数往返

class _Count:
    """界面线程上的 db.connect 次数与 SQL 语句条数（sqlite trace）。"""

    def __init__(self) -> None:
        self.connects = 0
        self.statements: list[str] = []
        self.on = False

    def reset(self) -> None:
        self.connects = 0
        self.statements = []
        self.on = True

    def stmt(self, sql: str) -> None:
        if self.on and threading.current_thread() is threading.main_thread():
            self.statements.append(" ".join(str(sql).split()))


def _seed(db_path: str) -> dict:
    from bll.sources.store import upsert_customer
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    upsert_customer(conn, "山东冠鲁玻璃")
    ids: dict = {}
    for key, no, customer, project, od in (
            ("A", "JX-A", "山东冠鲁玻璃", "歇甲庄", "2026-09-10"),
            ("B", "JX-B", "别家", "项目二", "2026-08-05"),
            ("C", "JX-C", "山东冠鲁玻璃", "", "")):
        ids[key] = conn.execute(
            "INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
            (no, customer, project, od)).lastrowid
    for key, name, order_key, kind in (("f_own", "A自己的合同.pdf", "A", "contract"),
                                       ("f_sheet", "只经任务单挂的.pdf", None, "task_sheet"),
                                       ("f_loose", "散着的图.dxf", None, "drawing"),
                                       ("f_b", "B的料单.xls", "B", "material_list")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, parsed_json, size_bytes)"
            " VALUES(?,?,?,?,?,?,?)",
            (ids[order_key] if order_key else None, key, f"D:/客户/{name}", kind,
             "山东冠鲁玻璃" if order_key != "B" else "别家", '{"rows": [1, 2, 3]}', 2048)).lastrowid
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, file_id, order_date)"
                 " VALUES(?,?,?,?,?,?)",
                 (ids["A"], "T1", "山东冠鲁玻璃", "歇甲庄", ids["f_sheet"], "2026-09-10"))
    conn.execute("INSERT INTO chat_messages(order_id, customer, sender, content, sent_at)"
                 " VALUES(?,?,?,?,?)", (ids["A"], "山东冠鲁玻璃", "张三", "玻璃什么时候到", "2026-09-10 10:00"))
    conn.commit()
    conn.close()
    return ids


def _page(monkeypatch, tmp_path, *, listed: bool = True):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "budget.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    count = _Count()

    def counted(p=None):
        conn = real(db_path)
        if count.on and threading.current_thread() is threading.main_thread():
            count.connects += 1
        conn.set_trace_callback(count.stmt)
        return conn

    monkeypatch.setattr(db_mod, "connect", counted)
    ids = _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    # 收件箱那一轮在真机上是后台线程；测试里 SYNC 会让它当场在界面线程上跑完，数进来就不是界面线程的账
    monkeypatch.setattr(page.inbox_board, "recheck", lambda *a, **k: None)
    if listed:
        page.refresh()
    return page, ids, count, db_path


def _spy_refresh(monkeypatch, page) -> list:
    calls: list = []
    real = page.refresh

    def spy(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(page, "refresh", spy)
    return calls


# ---------------------------------------------------------------- 1. 点名订单编号进文件夹

def test_named_order_entry_lists_only_the_folder(monkeypatch, tmp_path) -> None:
    page, ids, count, _ = _page(monkeypatch, tmp_path)
    refreshes = _spy_refresh(monkeypatch, page)
    count.reset()
    said = page.on_enter({"order_id": ids["A"], "focus": "folder"})
    assert page.folder_key() == ids["A"] and page.current_section() == "files"
    assert "已打开订单号「JX-A」的文件夹，2 份文件" in said, said
    assert refreshes == [], "列表那一层刚列好：进文件夹不再整页重列"
    # 文件夹那一层 + 收件箱当场核对（erpf-24 那边）：2026-10-04 W13 起同一趟、同一条连接
    assert count.connects == 1, count.connects
    assert len(count.statements) <= 45, count.statements
    folder_only = [s for s in count.statements if "inbox" not in s and "form_drafts" not in s]
    assert not any("UNION SELECT DISTINCT customer" in s for s in folder_only), "文件夹里看不见客户名册"
    assert not any(s.startswith("SELECT DISTINCT quality_grade") for s in folder_only)
    assert {int(f["id"]) for f in page._files} == {ids["f_own"], ids["f_sheet"]}   # noqa: SLF001
    assert "当前单「JX-A」" in page._summary_title.text()                         # noqa: SLF001


def test_first_visit_with_nothing_listed_stays_within_budget(monkeypatch, tmp_path) -> None:
    page, ids, count, _ = _page(monkeypatch, tmp_path, listed=False)
    count.reset()
    said = page.on_enter({"order_id": ids["A"], "focus": "folder"})
    assert page.folder_key() == ids["A"]
    assert "已打开订单号「JX-A」的文件夹，2 份文件" in said, said
    assert ids["A"] in [int(o["id"]) for o in page._order_rows]                   # noqa: SLF001
    # 定位那一单一次、整页列一次（列表那一层还没列过）、收件箱一次；原先四次、九十来条
    assert count.connects <= 3, count.connects
    # 复核实测：新写法 33 条、改之前 68 条——上限放在 40，旧写法会被这一条逮住
    assert len(count.statements) <= 40, len(count.statements)


def test_resources_double_click_then_back_is_one_lean_load_each(monkeypatch, tmp_path) -> None:
    page, ids, count, _ = _page(monkeypatch, tmp_path)
    count.reset()
    page.enter_folder(ids["A"])
    entry = len(count.statements)
    assert count.connects <= 2 and entry <= 45, (count.connects, entry)
    count.reset()
    assert page.leave_folder() == "已回到资源列表"
    assert count.connects == 1, count.connects
    assert len(count.statements) <= 15, count.statements
    # 回到列表：订单与文件按列表那一层重列（不是刚才那一单的两份）
    assert {int(o["id"]) for o in page._order_rows} == {ids["A"], ids["B"], ids["C"]}  # noqa: SLF001
    assert {int(f["id"]) for f in page._files} == {                                    # noqa: SLF001
        ids["f_own"], ids["f_sheet"], ids["f_loose"], ids["f_b"]}
    listed = [s for s in count.statements if s.startswith("SELECT id, order_no, customer")]
    assert len(listed) == 1, "列表那一层只列一遍订单（名册与文件列表都用这一份）"
    assert sum("UNION SELECT DISTINCT customer" in s for s in count.statements) == 1
    assert not any("chat_messages" in s and "UNION" not in s for s in count.statements), \
        "资源页不摆沟通记录，不查（客户名册那条 UNION 里带着它，那是另一回事）"


# ---------------------------------------------------------------- 2. 关键词照旧先刷

def test_keyword_navigation_keeps_its_first_refresh(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import OrdersActivity

    relists = OrdersActivity._apply_params_relists                                 # noqa: SLF001
    assert relists({"keyword": "T1"}) is False
    assert relists({"keyword": "T1", "order_id": 3}) is False
    assert relists({"order_id": 3, "focus": "folder"}) is True
    assert relists({"order_id": "3"}) is True
    assert relists({"order_id": "abc"}) is False, "认不出的编号 apply_params 不列，进页要先刷"
    assert relists({"order_id": True}) is False
    assert relists({"customer": "山东冠鲁玻璃"}) is True
    assert relists({"order_no": "JX-A", "focus": "export"}) is True
    assert relists({"focus": "scope"}) is True
    assert relists({}) is False and relists({"focus": "files"}) is False

    page, ids, _count, _ = _page(monkeypatch, tmp_path, listed=False)
    refreshes = _spy_refresh(monkeypatch, page)
    said = page.on_enter({"keyword": "T1"})
    assert refreshes, "按关键词定位先刷一遍：不刷就不知道库打不打得开，会把列不出说成没找到"
    assert "含「T1」的生产任务单有 1 张" in said and page.folder_key() == ids["A"]


# ---------------------------------------------------------------- 3. 列表那一层不是新的就照旧

def test_unsubmitted_filter_text_falls_back_to_a_full_refresh(monkeypatch, tmp_path) -> None:
    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")                         # noqa: SLF001 - 填了没回车
    said = page.enter_folder(ids["A"])
    assert page.folder_key() is None
    assert "已不在当前范围里" in said


def test_lean_entry_of_an_order_deleted_elsewhere_goes_back_and_says_so(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    conn = db_mod.connect()
    conn.execute("DELETE FROM orders WHERE id = ?", (ids["C"],))
    conn.commit()
    conn.close()
    said = page.enter_folder(ids["C"])
    assert page.folder_key() is None
    assert "已不在当前范围里" in said
    assert ids["C"] not in [int(o["id"]) for o in page._order_rows]               # noqa: SLF001


def test_lean_entry_follows_a_rename_made_elsewhere(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    conn = db_mod.connect()
    conn.execute("UPDATE orders SET order_no = 'JX-A2' WHERE id = ?", (ids["A"],))
    conn.commit()
    conn.close()
    said = page.enter_folder(ids["A"])
    assert "已打开订单号「JX-A2」的文件夹" in said, said
    assert page.current_order_no() == "JX-A2"
    assert "当前单：JX-A2" in page._stats.text()                                   # noqa: SLF001


def test_filtered_away_order_is_located_with_one_targeted_query(monkeypatch, tmp_path) -> None:
    page, ids, count, _ = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")                                               # noqa: SLF001
    page.refresh()
    refreshes = _spy_refresh(monkeypatch, page)
    count.reset()
    said = page.apply_params({"order_id": ids["A"]})
    assert "筛掉了" in said and "为了看到它" in said and "JX-A" in said, said
    assert page.folder_key() == ids["A"] and page._f_customer.text() == ""        # noqa: SLF001
    assert len(refreshes) == 1, "清了检索栏之后整页列一遍（原先最多三遍）"


def test_order_missing_everywhere_restores_the_filters_without_relisting(monkeypatch, tmp_path) -> None:
    page, _ids, _count, _ = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")                                               # noqa: SLF001
    page.refresh()
    before = [int(o["id"]) for o in page._order_rows]                              # noqa: SLF001
    refreshes = _spy_refresh(monkeypatch, page)
    said = page.enter_folder(99999)
    assert "库里已经找不到这一单了" in said
    assert page._f_customer.text() == "别家", "人原先的检索条件原样放回去"        # noqa: SLF001
    assert refreshes == [] and [int(o["id"]) for o in page._order_rows] == before  # noqa: SLF001


def test_db_down_while_locating_says_it_could_not_open(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod
    from bll.store.dbapi import DbUnavailable

    page, ids, _count, _ = _page(monkeypatch, tmp_path)

    def down(p=None):
        raise DbUnavailable("连不上公司云库（测试）")

    monkeypatch.setattr(db_mod, "connect", down)
    said = page.enter_folder(99999)
    assert said.startswith("没能定位这一单：打不开数据库——") and "测试" in said, said
    said = page.enter_folder(ids["A"])
    assert "列不出文件：打不开数据库——" in said and "测试" in said, said


# ---------------------------------------------------------------- 4. 读隐藏数据的地方照旧拿得到

def test_refresh_never_fetches_chat_records(monkeypatch, tmp_path) -> None:
    """资源页不摆沟通记录（2026-10-04 D2 连那张建着不挂的表也删了）：刷新、进文件夹都不取它。"""
    page, ids, count, _ = _page(monkeypatch, tmp_path)
    assert page._overview.get("chat") is None, "刷新不取沟通记录"                     # noqa: SLF001
    count.reset()
    page.refresh()
    page.enter_folder(ids["A"])
    page.leave_folder()
    assert not any("chat_messages" in s and "UNION" not in s for s in count.statements), count.statements
    assert not hasattr(page, "want_hidden_tables") and not hasattr(page, "_chat_table")


def test_readers_after_a_lean_entry_and_back(monkeypatch, tmp_path) -> None:
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    page.leave_folder()
    said = page.sync_files_to_cloud()
    assert "检查了 4 份文件" in said, said
    said = page.export_ledger()
    assert "已导出" in said, said
    out = page._last_export                                                        # noqa: SLF001
    if out.suffix == ".xlsx":
        from openpyxl import load_workbook

        rows = list(load_workbook(out)["任务单"].iter_rows(values_only=True))
        # 2026-10-23 任务单号不当号用：那一行写的是挂着的那一单的订单号（T1 挂在 JX-A 上）
        assert any("JX-A" in [str(v) for v in r] for r in rows[1:]), rows
    assert "共 1 张任务单" in page.apply_params({}), "台账那句话的数照旧按筛选条件数"


def test_selector_labels_from_the_list_rows_keep_the_selector_order(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod
    from bll.store.order_ops import order_label, orders_for_selector

    page, _ids, _count, _ = _page(monkeypatch, tmp_path)
    conn = db_mod.connect()
    try:
        want = [(int(o["id"]), order_label(o)) for o in orders_for_selector(conn, [])]
    finally:
        conn.close()
    assert page._order_picker_labels == want                                       # noqa: SLF001
    assert page._order_index["JX-C"] and page._order_contract                     # noqa: SLF001


# ---------------------------------------------------------------- 5. customer_overview 省往返，输出不变

def test_files_with_explicit_columns_match_select_star(monkeypatch, tmp_path) -> None:
    from bll.store import customer_overview as co
    from bll.store import db as db_mod
    from bll.store.order_filter import LedgerFilter

    _page(monkeypatch, tmp_path, listed=False)
    conn = db_mod.connect()
    try:
        orders = co.list_orders(conn, LedgerFilter())
        lean = co._files(conn, LedgerFilter(), orders, 500)                          # noqa: SLF001
        monkeypatch.setattr(co, "_FILE_COLS", "*")
        full = co._files(conn, LedgerFilter(), orders, 500)                          # noqa: SLF001
    finally:
        conn.close()
    assert lean == full and len(lean) == 4


def test_order_summary_is_one_statement_with_the_same_numbers(monkeypatch, tmp_path) -> None:
    from bll.store import customer_overview as co
    from bll.store import db as db_mod

    _page_, ids, count, _ = _page(monkeypatch, tmp_path, listed=False)
    conn = db_mod.connect()
    try:
        conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                     (ids["A"], "exp", "D:/导出/订单.xlsx", "export"))
        conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                     (ids["A"], "nul", "D:/客户/无类型.pdf", ""))
        count.reset()
        got = co.order_summary(conn, ids["A"])
        assert len(count.statements) == 1, count.statements
        want = {}
        for key, sql in co._SUMMARY_COUNTS:                                          # noqa: SLF001
            want[key] = int(conn.execute(sql, (ids["A"],)).fetchone()[0] or 0)
        # 文件三格照「一单有哪些文件」那一份判据数（2026-10-04 第五波 W21）：files + outputs = AI 的
        # order_files；exports 只数导出文书（资源页概况那句「导出的订单文书」）
        mine = co.order_file_rows(conn, ids["A"])
        every = co.order_file_rows(conn, ids["A"], include_outputs=True)
        want["files"] = len(mine)
        want["exports"] = sum(1 for r in every if r["doc_kind"] == "export")
        want["outputs"] = len(every) - len(mine)
    finally:
        conn.close()
    assert got == want
    assert list(got) == ["task_sheets", "material_lists", "contracts", "files", "quotes", "exports", "outputs"]
    # A 自己的合同、只经任务单挂上的 PDF、没写单据类型的那份 = 3；导出的订单 = 1
    assert got["task_sheets"] == 1 and got["files"] == 3 and got["exports"] == 1 and got["outputs"] == 1
    assert {int(r["id"]) for r in mine} >= {ids["f_own"], ids["f_sheet"]}


def test_build_overview_defaults_keep_the_old_shape(monkeypatch, tmp_path) -> None:
    from bll.store import customer_overview as co
    from bll.store import db as db_mod
    from bll.store.order_filter import LedgerFilter

    _page(monkeypatch, tmp_path, listed=False)
    conn = db_mod.connect()
    try:
        full = co.build_overview(conn, filters=LedgerFilter())
        lean = co.build_overview(conn, filters=LedgerFilter(), orders=co.list_orders(conn, LedgerFilter()))
    finally:
        conn.close()
    # 沟通记录那一段 2026-10-04 删了（第五波 B5）：两种写法返回的都没有它
    assert "chat" not in full and "message_count" not in full["stats"]
    for key in ("orders", "files", "customer", "order", "stats"):
        assert lean[key] == full[key], key


def test_customer_name_index_takes_the_choices_it_was_given(monkeypatch, tmp_path) -> None:
    from bll.store import customer_overview as co
    from bll.store import db as db_mod

    _page_, _ids, count, _ = _page(monkeypatch, tmp_path, listed=False)
    conn = db_mod.connect()
    try:
        choices = co.customer_choices(conn)
        count.reset()
        given = co.customer_name_index(conn, choices)
        assert not any("UNION" in s for s in count.statements)
        assert given == co.customer_name_index(conn)
    finally:
        conn.close()
