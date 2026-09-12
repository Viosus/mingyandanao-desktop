"""发号的并发保护（2026-09-12）。

起因：查「erp-assistant 送来的无号单怎么处理」时，顺手核了一遍真库，发现
**用户要的「一号一单 one-to-one」在云库上根本没有强制**——
`erpf_orders` 上只有 `idx_orders_contract`（`non_unique=1`），CLAUDE.md 里写的那条
`idx_orders_contract_uniq` 没建；而 `erpf_app` 只有 `erpf_*` 的 DML、没有 INDEX 权限
（当天 SHOW GRANTS 实查），客户端自己建不了。

而 `generate_order_no` 是**先读后写**：读今天已有的流水 → 取下一个 → UPDATE。
两台机器同时刷接单页，两边都读到「今天还没有 001」，就会给两张不同的单写下同一个号。
函数末尾那句「写完再自查有没有撞号」在 REPEATABLE READ 下看不见对方未提交的行，挡不住。

对策是 MySQL 的命名咨询锁 `GET_LOCK`（任何账号都能用、不要 DDL、断连自动释放）。
这里锁四条：
- MySQL 上**真的**去取锁，并且用完要还；
- 取不到锁**不许拦着发号**——接单页刷不出来比偶发重号严重得多；
- SQLite 上是空操作（没有 GET_LOCK，而单机单文件的写事务本身串行）；
- 等待秒数来自 `config/app.yaml`（铁律 4），不写死在 Python 里。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import db as db_mod  # noqa: E402
from bll.store import dbapi, order_ops  # noqa: E402


@pytest.fixture()
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "no.db"))
    c.execute("INSERT INTO orders(contract_no, customer) VALUES('', '金昌达')")
    c.commit()
    yield c
    c.close()


class _Row(dict):
    """够用的行对象：本模块只按列名取值。"""


class _FakeMySql:
    """把 GET_LOCK / RELEASE_LOCK 截下来记账，其余照常发给真 sqlite 连接。"""

    def __init__(self, real, *, granted: bool = True) -> None:
        self._real = real
        self._granted = granted
        self.locks: list[str] = []

    def execute(self, sql, params=()):
        if "GET_LOCK" in sql:
            self.locks.append(f"get:{params[0]}:{params[1]}")
            return _Cursor(_Row(g=1 if self._granted else 0))
        if "RELEASE_LOCK" in sql:
            self.locks.append(f"release:{params[0]}")
            return _Cursor(_Row(r=1))
        return self._real.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._real, name)


class _Cursor:
    def __init__(self, row) -> None:
        self._row = row

    def fetchone(self):
        return self._row


def _as_mysql(monkeypatch, real, *, granted: bool = True) -> _FakeMySql:
    fake = _FakeMySql(real, granted=granted)
    monkeypatch.setattr(dbapi, "is_mysql", lambda c: c is fake)
    return fake


# ---------------------------------------------------------------- 锁本身

def test_mysql_takes_and_releases_the_lock(conn, monkeypatch) -> None:
    """出号那一段在 MySQL 上要真的加锁，而且用完要还——不还就占着不放到连接断开。"""
    fake = _as_mysql(monkeypatch, conn)
    no = order_ops.assign_order_no(fake, 1)
    assert no.startswith("LS"), no
    assert fake.locks[0].startswith("get:erpf_assign_order_no:"), fake.locks
    assert fake.locks[-1] == "release:erpf_assign_order_no", fake.locks


def test_lock_is_released_even_when_numbering_blows_up(conn, monkeypatch) -> None:
    """发号中途抛异常也要把锁还回去（不还的话下一台机器要等到这条连接断）。"""
    fake = _as_mysql(monkeypatch, conn)
    monkeypatch.setattr(order_ops, "generate_order_no",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("炸了")))
    with pytest.raises(RuntimeError):
        order_ops.assign_order_no(fake, 1)
    assert fake.locks[-1] == "release:erpf_assign_order_no", fake.locks


def test_failing_to_get_the_lock_still_assigns(conn, monkeypatch) -> None:
    """**等不到锁不许拦着发号**：退回原先的「重试 + 自查」兜底，接单页照常刷得出来。"""
    fake = _as_mysql(monkeypatch, conn, granted=False)
    no = order_ops.assign_order_no(fake, 1)
    assert no.startswith("LS"), "没拿到锁就不发号了，接单页会卡住"
    assert not [c for c in fake.locks if c.startswith("release:")], "没拿到的锁不该去还"


def test_sqlite_does_not_pretend_to_lock(conn) -> None:
    """SQLite 上没有 GET_LOCK，直接放行——硬发过去只会报语法错。"""
    with order_ops._number_lock(conn) as got:      # noqa: SLF001
        assert got is False
    assert order_ops.assign_order_no(conn, 1).startswith("LS")


# ---------------------------------------------------------------- 配置

def test_wait_seconds_come_from_config_not_from_python(monkeypatch) -> None:
    """铁律 4：等几秒是配置项，不写死在代码里。"""
    monkeypatch.setattr(order_ops, "order_no_rule",
                        lambda: dict(order_ops._DEFAULT_RULE, lock_timeout_s=11))  # noqa: SLF001
    assert order_ops._lock_timeout() == 11          # noqa: SLF001


def test_broken_config_falls_back_instead_of_crashing(monkeypatch) -> None:
    """配置写坏了不该把接单页带崩——回落缺省值。"""
    monkeypatch.setattr(order_ops, "order_no_rule",
                        lambda: dict(order_ops._DEFAULT_RULE, lock_timeout_s="五秒"))  # noqa: SLF001
    assert order_ops._lock_timeout() == order_ops._DEFAULT_RULE["lock_timeout_s"]  # noqa: SLF001


def test_config_template_documents_the_timeout() -> None:
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "app.example.yaml").read_text(encoding="utf-8"))
    assert "lock_timeout_s" in (cfg.get("order_no") or {})


# ---------------------------------------------------------------- 行为没被锁改坏

def test_numbering_is_still_idempotent(conn) -> None:
    """补过号的单再补一次原样返回，一个字不动（锁不该改变这条老行为）。"""
    first = order_ops.assign_order_no(conn, 1)
    assert order_ops.assign_order_no(conn, 1) == first


def test_batch_fills_every_blank_and_leaves_numbered_ones_alone(conn) -> None:
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('JX260101001', '别动我')")
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('', '补我')")
    conn.commit()
    done = order_ops.assign_missing_order_nos(conn)
    assert {oid for oid, _no in done} == {1, 3}
    row = conn.execute("SELECT contract_no FROM orders WHERE id = 2").fetchone()
    assert row["contract_no"] == "JX260101001", "已经有号的被改了"
