"""切页卡顿那一轮的六道护栏（2026-09-25，#13a）。

每一条锁的都是「切一次页要白做的活」：
1. 建窗口不连库（第一次算阶段由 main.py 在首页进门之后发起）；某页报「阶段变了」时阶段与底栏统计
   共用一条连接；
2. SQLite 上 `ensure_schema` 不再每次 connect 都跑：库上盖了这一版 DDL 的章（`PRAGMA user_version`）
   就跳过，章变了 / 老库（0）照旧全跑；
3. 资源页 refresh 不再填那两张建着不挂的表（任务单明细、沟通记录），要用到表里的行时才当场填一次；
   台账那句「共 N 张任务单」照旧按筛选条件数出来；
4. 回到首页不重列，除非从没列过、库里的东西变了（某页报「阶段变了」）、或超过 `home.stale_after_s`；
5. 设置页进门只读账号、外观与当前那一组，模型 / CAD 切过去才读各自的；`showEvent` 不再整页 refresh；
6. YAML 配置按 `(mtime, size, inode)` 缓存：文件没变就不再开文件，改了就重读，程序自己写的立刻生效。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path, name: str = "lag.db") -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def _seed_orders(db_path: str) -> None:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name, source) "
                 "VALUES('JX260801001', '山东冠鲁玻璃', '歇甲庄', 'lkd')")
    oid = conn.execute("SELECT id FROM orders").fetchone()["id"]
    for task_no in ("JX260801001.1", "JX260801001.2"):
        conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, order_date)"
                     " VALUES(?,?,'山东冠鲁玻璃','歇甲庄','2026-08-01')", (oid, task_no))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- 1. 建窗口不连库

def test_building_the_window_opens_no_db_connection(monkeypatch) -> None:
    """`MainWindow()` 一次库都不连：连不上（抛）也照样建得出来，而且压根没试过。"""
    from bll.store import db

    tried = []

    def boom(*_a, **_k):
        tried.append(1)
        raise OSError("建窗口不许连库")

    monkeypatch.setattr(db, "connect", boom)
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        assert win._pages, "窗口没建出来"                                     # noqa: SLF001
        assert tried == [], "建窗口时连了库（原先是 __init__ 末尾那句 _refresh_stages）"
    finally:
        win.close()


def test_stage_change_uses_one_connection_for_stages_and_footer(monkeypatch) -> None:
    from bll.store import db

    real = db.connect
    opened = []

    def counted(*a, **k):
        opened.append(1)
        return real(*a, **k)

    monkeypatch.setattr(db, "connect", counted)
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        opened.clear()
        win._on_stage_changed()                                             # noqa: SLF001
        assert opened == [1], f"阶段与底栏统计应共用一条连接，实际开了 {len(opened)} 条"
        # 两个方法各自单独调时仍会自己开、自己关（老调用方不动）
        opened.clear()
        win._refresh_stages()                                               # noqa: SLF001
        win.refresh_footer_stats()
        assert opened == [1, 1]
    finally:
        win.close()


def test_stage_change_when_the_db_is_down_says_so_on_the_footer(monkeypatch) -> None:
    """连不上时两边各按自己的说法说：角标那句进底栏提示，统计那句写在底栏上并指去登录。"""
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    reason = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"

    def refuse(*_a, **_k):
        raise DbUnavailable(reason)

    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        monkeypatch.setattr(db, "connect", refuse)
        win._on_stage_changed()                                             # noqa: SLF001
        assert "公司数据库未连接" in win._footer._stats.text()               # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------- 2. schema 只建一次

def _trace_creates(monkeypatch) -> list:
    import sqlite3

    from bll.store import db

    creates: list = []
    real = sqlite3.connect

    def traced(*a, **k):
        conn = real(*a, **k)
        conn.set_trace_callback(
            lambda s: creates.append(s) if s.lstrip().upper().startswith("CREATE") else None)
        return conn

    monkeypatch.setattr(db.sqlite3, "connect", traced)
    return creates


def test_second_connect_on_the_same_file_runs_no_ddl(monkeypatch, tmp_path) -> None:
    from bll.store import db

    path = tmp_path / "stamp.db"
    creates = _trace_creates(monkeypatch)
    db.connect(path).close()
    assert creates, "第一次开库要建表"
    creates.clear()

    conn = db.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_STAMP
        assert 0 < db.SCHEMA_STAMP <= 0x7FFFFFFF
    finally:
        conn.close()
    assert creates == [], f"第二次开同一份库仍跑了 {len(creates)} 条 CREATE"

    # DDL 变了（章变了）就得再跑一遍——升级之后新表新索引要补上
    monkeypatch.setattr(db, "SCHEMA_STAMP", ((db.SCHEMA_STAMP + 1) & 0x7FFFFFFF) or 1)
    conn = db.connect(path)
    try:
        assert creates, "章变了却没重跑 DDL"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_STAMP
    finally:
        conn.close()


def test_an_old_db_without_a_stamp_still_gets_its_columns(tmp_path, capsys) -> None:
    """老库（user_version 0）照旧全跑、照旧「已为老库补列」，跑完盖章。"""
    import sqlite3

    from bll.store import db

    path = tmp_path / "old.db"
    old = sqlite3.connect(str(path))
    old.execute("""CREATE TABLE files (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER,
        sha256 TEXT NOT NULL DEFAULT '', src_path TEXT NOT NULL DEFAULT '',
        archive_path TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
        parse_status TEXT NOT NULL DEFAULT 'pending',
        parsed_json TEXT NOT NULL DEFAULT '{}',
        thumbnail_path TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now', '+8 hours')))""")
    old.commit()
    old.close()

    conn = db.connect(str(path))
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(files)")}
        assert {"source_id", "doc_kind", "mtime", "size_bytes", "review_status"} <= cols
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_STAMP
    finally:
        conn.close()
    assert "已为老库补列" in capsys.readouterr().err


def test_the_stamp_follows_the_ddl_text() -> None:
    import zlib

    from bll.store import db

    text = db._schema_stamp_text()                                          # noqa: SLF001
    assert db.SCHEMA_STAMP == ((zlib.crc32(text.encode("utf-8")) & 0x7FFFFFFF) or 1)
    for name in db._TABLES:                                                 # noqa: SLF001
        assert name in text
    for idx in db._INDEXES:                                                 # noqa: SLF001
        assert idx in text


# ---------------------------------------------------------------- 3. 建着不挂的表不填

def _orders_page(monkeypatch, tmp_path):
    db_path = _use_temp_db(monkeypatch, tmp_path)
    _seed_orders(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    page._confirm_dialogs = False                                           # noqa: SLF001
    return page


def test_plain_refresh_does_not_fill_the_hidden_tables(monkeypatch, tmp_path) -> None:
    from bll.store import order_filter

    page = _orders_page(monkeypatch, tmp_path)
    spy = []
    real = order_filter.filter_task_sheets

    def counted(conn, **kw):
        spy.append(1)
        return real(conn, **kw)

    monkeypatch.setattr(order_filter, "filter_task_sheets", counted)
    page.refresh()
    assert spy == [], "缺省 refresh 仍在查任务单明细（那张表不在布局里，人看不见）"
    assert page._table.rowCount() == 0 and page._chat_table.rowCount() == 0   # noqa: SLF001
    assert page._orders_table.rowCount() == 1, "订单本身照列"                 # noqa: SLF001
    # 台账那句话的数照旧是按筛选条件数出来的，不因为表没填就说 0
    said = page.apply_params({})
    assert "共 2 张任务单" in said and "1 个订单" in said, said


def test_keyword_locating_fills_the_table_on_demand(monkeypatch, tmp_path) -> None:
    from bll.store import order_filter

    page = _orders_page(monkeypatch, tmp_path)
    spy = []
    real = order_filter.filter_task_sheets
    monkeypatch.setattr(order_filter, "filter_task_sheets",
                        lambda conn, **kw: (spy.append(1) or real(conn, **kw)))
    page.refresh()
    said = page.apply_params({"keyword": "JX260801001.2"})
    assert spy == [1], "按关键词定位要翻表里的格子，得当场填一次"
    assert "JX260801001.2" in said and page._table.currentRow() >= 0        # noqa: SLF001


def test_want_hidden_tables_restores_the_old_behaviour(monkeypatch, tmp_path) -> None:
    page = _orders_page(monkeypatch, tmp_path)
    page.want_hidden_tables(True)
    page.refresh()
    assert page._table.rowCount() == 2                                      # noqa: SLF001
    assert "任务单 2 张" in page._sheets_note.text()                         # noqa: SLF001
    assert len(page._rows) == 2 and "page_no" in page._rows[0]              # noqa: SLF001
    # 已经列过再打开：当场补填，不用再 refresh
    page.want_hidden_tables(False)
    page.refresh()
    assert page._table.rowCount() == 2, "关掉只是不再随 refresh 填，已填的不清"   # noqa: SLF001
    page._table.setRowCount(0)                                              # noqa: SLF001
    page.want_hidden_tables(True)
    assert page._table.rowCount() == 2                                      # noqa: SLF001


# ---------------------------------------------------------------- 4. 首页回来不重列

def _window_with_folder_spy(monkeypatch):
    from activity.main_window import MainWindow
    from activity.orders_activity import OrdersActivity

    calls = []
    real = OrdersActivity.refresh_folders

    def spy(self, *a, **k):
        calls.append(1)
        return real(self, *a, **k)

    monkeypatch.setattr(OrdersActivity, "refresh_folders", spy)
    return MainWindow(), calls


def test_home_reentry_relists_only_when_stale_or_dirty(monkeypatch) -> None:
    win, calls = _window_with_folder_spy(monkeypatch)
    try:
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1], "第一次进首页要列"
        win._go("check")                                                    # noqa: SLF001
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1], "刚列过、库里也没变，回到首页不该重列"
        orders = win._pages["orders"]                                       # noqa: SLF001
        orders.stage_changed.emit()          # 某页报「阶段变了」（导入 / 删单 / 换号都走它）
        win._go("check")                                                    # noqa: SLF001
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1, 1], "库里的东西变了，回到首页要重列"
        # 别的页报「阶段变了」也算（壳层收到就标）
        win._pages["check"].stage_changed.emit()                            # noqa: SLF001
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1, 1, 1]
        # 首页那颗「刷新」键不看过没过期，一定列
        win._pages["home"]._refresh_btn.click()                             # noqa: SLF001
        assert calls == [1, 1, 1, 1]
    finally:
        win.close()


def test_home_relists_after_stale_after_s(monkeypatch) -> None:
    from activity import home_actions

    win, calls = _window_with_folder_spy(monkeypatch)
    try:
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1]
        # 0 秒 = 每次进首页都重列（改版前的行为）
        monkeypatch.setattr(home_actions, "home_int",
                            lambda key: 0 if key == "stale_after_s" else home_actions.HOME_DEFAULT[key])
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1, 1]
    finally:
        win.close()


def test_a_finished_write_tool_in_the_chat_marks_the_home_folders_dirty(monkeypatch) -> None:
    """AI 的写操作（建单、换号、改客户资料…）干完之后首页要重列：首页回来不重列这条立起来
    之后，不报这一声，AI 刚建的单在首页上要等到 `stale_after_s` 才看得见。
    确认卡片那条路（写工具没有工具条）与工具条那条路（会改数据的界面动作过了确认卡之后
    走工具条）都要报；只读工具、人点了「取消」的那一趟不报。"""
    from types import SimpleNamespace

    win, calls = _window_with_folder_spy(monkeypatch)
    try:
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1]
        orders = win._pages["orders"]                                       # noqa: SLF001
        chat = win._chat                                                    # noqa: SLF001
        assert not orders.folders_stale(), "刚列过，此刻不该是过期的"

        done: list = []
        chat._last_confirm_card = SimpleNamespace(mark_done=lambda r: done.append(r))   # noqa: SLF001
        chat._on_tool_result({"name": "create_order", "result": "已新建合同号 LS260925001"})  # noqa: SLF001
        assert done == ["已新建合同号 LS260925001"] and chat._last_confirm_card is None  # noqa: SLF001
        assert orders._folders_dirty and orders.folders_stale()             # noqa: SLF001
        win._go("check")                                                    # noqa: SLF001
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1, 1], "写操作干完了，回到首页要重列"

        # 只读工具的结果落在工具条上：库里没变，不报
        chat._live_tools["get_order"] = SimpleNamespace(set_result=lambda r: None)   # noqa: SLF001
        chat._on_tool_result({"name": "get_order", "result": "合同号 LS260925001，山东冠鲁玻璃"})  # noqa: SLF001
        assert not orders.folders_stale()

        # 会改数据的工具结果落在工具条上（界面动作过了确认卡之后那条路）：同样要报
        chat._live_tools["set_doc_no"] = SimpleNamespace(set_result=lambda r: None)  # noqa: SLF001
        chat._on_tool_result({"name": "set_doc_no", "result": "已换号"})     # noqa: SLF001
        assert orders.folders_stale()
        win._go("check")                                                    # noqa: SLF001
        win._go("home")                                                     # noqa: SLF001
        assert calls == [1, 1, 1]

        # 人点了「取消」：什么都没改，不报
        chat._last_confirm_card = SimpleNamespace(mark_done=lambda r: done.append(r))   # noqa: SLF001
        chat._on_tool_result({"name": "create_order", "result": "用户取消了该操作，未执行。",  # noqa: SLF001
                              "cancelled": True})
        assert not orders.folders_stale()
    finally:
        win.close()


def test_stale_after_s_has_a_code_default_equal_to_the_template() -> None:
    from activity.home_actions import HOME_DEFAULT, HOME_INT_LIMITS, home_int
    from bll.config import load_ui_template

    assert HOME_DEFAULT["stale_after_s"] == 60
    assert HOME_INT_LIMITS["stale_after_s"] == (0, 3600)
    assert load_ui_template()["home"]["stale_after_s"] == HOME_DEFAULT["stale_after_s"]
    assert home_int("stale_after_s") == 60


# ---------------------------------------------------------------- 5. 设置页按组懒读

def _spy_settings_readers(monkeypatch) -> list:
    import bll.dwg.service as svc
    from activity.settings_activity import SettingsActivity

    calls: list = []
    monkeypatch.setattr(svc, "channel_status",
                        lambda: (calls.append("cad") or {"ok": False, "why": "没装", "exe": ""}))
    real_cache = SettingsActivity._cache_usage                               # noqa: SLF001

    def cache_spy(self):
        calls.append("cache")
        return real_cache(self)

    monkeypatch.setattr(SettingsActivity, "_cache_usage", cache_spy)
    return calls


def test_entering_settings_reads_only_the_shown_section(monkeypatch) -> None:
    calls = _spy_settings_readers(monkeypatch)
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win._go("settings")                                                 # noqa: SLF001
        assert calls == [], f"进设置页（停在「外观」）就去探 CAD 通道 / 数缓存了：{calls}"
        page = win._pages["settings"]                                       # noqa: SLF001
        page.show_section("cad")
        assert calls == ["cad"]
        page.show_section("model")
        assert calls == ["cad", "cache"], "模型那一组露出来才数缓存"
        # 再进一次门：只读当前这一组（模型），CAD 不再探
        win._go("check")                                                    # noqa: SLF001
        win._go("settings")                                                 # noqa: SLF001
        assert calls == ["cad", "cache", "cache"]
    finally:
        win.close()


def test_settings_show_event_no_longer_refreshes_everything(monkeypatch) -> None:
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    calls = []
    monkeypatch.setattr(SettingsActivity, "refresh", lambda self: calls.append(1))
    page.show()
    _app.processEvents()
    assert calls == [], "露出来又整页 refresh 了一遍（进门时 on_enter 已经读过）"
    page.close()


# ---------------------------------------------------------------- 6. YAML 按改动时间缓存

def _settle(path: Path) -> None:
    """把改动时间往回拨一秒：刚写过 20 毫秒以内的文件不信缓存（`bll.config._just_written`），
    要证明「文件没变就不再开文件」，得先让它「不是刚写的」。"""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns - 1_000_000_000))


def test_yaml_reads_are_cached_until_the_file_changes(monkeypatch) -> None:
    import builtins

    import bll.config as cfg

    path = cfg.user_config_dir() / "ui.yaml"           # conftest 已把它指到沙盒
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theme: dark\nui_version: 2\n", encoding="utf-8")
    _settle(path)

    opens = []
    real_open = builtins.open

    def spy(file, *a, **k):
        if str(file).endswith(".yaml"):
            opens.append(str(file))
        return real_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    assert cfg.load_ui_config()["theme"] == "dark"
    assert cfg.load_ui_config()["theme"] == "dark"
    assert len(opens) == 1, f"连着读两遍开了 {len(opens)} 次文件"

    # 人手改了文件（内容与改动时间都变）→ 下一次读到的是新的
    path.write_text("theme: light\nui_version: 2\n", encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 50_000_000))
    assert cfg.load_ui_config()["theme"] == "light"
    assert len(opens) == 2

    # 程序自己写的立刻生效（_save_yaml 写完主动丢缓存，不指望时间戳）
    cfg.update_ui_config(theme="dark")
    assert cfg.load_ui_config()["theme"] == "dark"

    # 交出去的是拷贝：调用方改它不污染缓存
    got = cfg.load_ui_config()
    got["theme"] = "改坏了"
    assert cfg.load_ui_config()["theme"] == "dark"


def test_a_same_size_rewrite_in_the_same_mtime_tick_is_not_served_from_cache(monkeypatch) -> None:
    """别的进程**原地改写**（登录下发、人在编辑器里存）：大小没变、又落在同一个改动时间刻度里，
    `(mtime, size, inode)` 三样一样都不变——刚写过 20 毫秒以内的文件不信缓存、重读；
    过了这一段才信。时钟钉死（`cfg._now_ns`），靠真时钟跑不出确定的结果。"""
    import builtins

    import bll.config as cfg

    path = cfg.user_config_dir() / "ui.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theme: dark\nui_version: 2\nfont_scale: 1.3\n", encoding="utf-8")
    first = path.stat()

    opens = []
    real_open = builtins.open

    def spy(file, *a, **k):
        if str(file).endswith(".yaml"):
            opens.append(str(file))
        return real_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(cfg, "_now_ns", lambda: first.st_mtime_ns + 30_000_000)   # 写完 30 毫秒：信缓存
    assert cfg.load_ui_config()["font_scale"] == 1.3
    assert cfg.load_ui_config()["font_scale"] == 1.3
    assert len(opens) == 1

    # 原地改写成同样大小，改动时间钉回同一个刻度（真机上就是这么撞上的：三样键一个都没变）
    path.write_text("theme: dark\nui_version: 2\nfont_scale: 1.7\n", encoding="utf-8")
    os.utime(path, ns=(first.st_atime_ns, first.st_mtime_ns))
    st = path.stat()
    assert (st.st_mtime_ns, st.st_size, st.st_ino) == (first.st_mtime_ns, first.st_size, first.st_ino)
    monkeypatch.setattr(cfg, "_now_ns", lambda: first.st_mtime_ns + 1_000_000)    # 写完 1 毫秒
    assert cfg.load_ui_config()["font_scale"] == 1.7, "同一个刻度里的原地改写，读到的还是旧内容"
    assert len(opens) == 2
    # 过了那 20 毫秒又信缓存：内容是新的，也不再开文件
    monkeypatch.setattr(cfg, "_now_ns", lambda: first.st_mtime_ns + 30_000_000)
    assert cfg.load_ui_config()["font_scale"] == 1.7
    assert len(opens) == 2
    assert cfg._FRESH_WINDOW_NS == 20_000_000                                    # noqa: SLF001


def test_a_missing_yaml_is_not_cached(monkeypatch) -> None:
    import bll.config as cfg

    path = cfg.user_config_dir() / "ui.yaml"
    assert not path.exists()
    before = cfg.load_ui_config()                       # 落到仓库那一份 / 模板
    assert isinstance(before, dict)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theme: dark\nui_version: 2\nfont_scale: 1.3\n", encoding="utf-8")
    assert cfg.load_ui_config()["font_scale"] == 1.3, "用户那份一出现就该读到"
    path.unlink()
    assert cfg.load_ui_config().get("font_scale") != 1.3, "文件删了还在交上一份"


def test_a_broken_yaml_is_not_cached_and_falls_back(monkeypatch) -> None:
    import bll.config as cfg

    path = cfg.user_config_dir() / "ui.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theme: [这不是\n", encoding="utf-8")          # 解析不了
    fallback = cfg.load_ui_config()
    assert isinstance(fallback, dict) and fallback.get("theme") != "[这不是"
    path.write_text("theme: dark\nui_version: 2\n", encoding="utf-8")
    assert cfg.load_ui_config()["theme"] == "dark"
