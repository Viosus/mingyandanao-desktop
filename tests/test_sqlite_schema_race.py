"""单机 SQLite：几条线程同时第一次开一份没盖这一版章的库，不许撞出「database is locked」（2026-10-04 第四波）。

首页列文件夹挪进后台线程之后，开机就是它与阶段角标那一趟两条线程同时 `db.connect()`；单机版升级后的第一次启动
那份库还没盖这一版的章，两条线程都会去跑 `ensure_schema`。WAL 下两个事务都想从读升成写，后到的那个直接 BUSY
（不走等待），第四波复核量到 4 条线程 30 轮撞 18 轮。`db.connect` 的建表那一段现在同一进程里排队（`_SCHEMA_LOCK`）。
"""

from __future__ import annotations

import threading

from bll.store import db


def _race(path, n: int) -> list:
    errors: list = []
    go = threading.Event()

    def worker() -> None:
        go.wait(5)
        try:
            conn = db.connect(path)
            try:
                conn.execute("SELECT COUNT(*) FROM orders").fetchone()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - 收集起来断言
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    go.set()
    for t in threads:
        t.join(30)
    return errors


def test_concurrent_first_connects_to_a_fresh_database_do_not_lock(tmp_path) -> None:
    for round_no in range(8):
        path = tmp_path / f"fresh_{round_no}.db"
        errors = _race(path, 4)
        assert not errors, (round_no, errors)
        conn = db.connect(path)
        try:
            assert db._schema_stamp_of(conn) == db.SCHEMA_STAMP       # noqa: SLF001 - 章盖上了
        finally:
            conn.close()


def test_a_stamped_database_skips_the_schema_lock(tmp_path, monkeypatch) -> None:
    """盖过章的库走快路：不排队、不重跑建表（开机之后每一次连库都是这条路）。"""
    path = tmp_path / "stamped.db"
    db.connect(path).close()
    calls: list = []
    monkeypatch.setattr(db, "ensure_schema", lambda conn: calls.append(1))

    class _Spy:
        def __enter__(self):
            calls.append("lock")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(db, "_SCHEMA_LOCK", _Spy())
    conn = db.connect(path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()
    assert calls == [], calls
