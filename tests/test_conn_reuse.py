"""公司云库连接复用与断库快速失败（bll/store/conn_reuse.py，2026-10-04 卡顿排查）。

全程假连接：`dbapi.connect_mysql` 换成造假连接的工厂，登录闸门换成放行，一个网络字节都不发。
锁的是文件头那几条口径：只留界面线程的、跑过语句就回滚（客户端自己记账，不看 server_status）、
空借用不刷新空闲计时、嵌套借用拿新的、闲太久不探直接重连、闲了几秒以上先探活（探不通换新的）、
「连接坏了」只从 db.connect() 报出来、用过发号锁的不留、配置一变全作废、闸门每次照查、
慢失败之后窗口内直接报同一句原因、人点的重试清掉缓存、两个旋钮读不出用缺省。

假连接照 PyMySQL 的真脾气来（2026-10-04 复核用合成回包在 Win10 / Win7 两套驱动上实测过）：
SELECT 的结果集以 EOF 结尾、语句报错是 ERR 包，**都不更新 `server_status`**——所以这里的 SELECT
不动它；第一版的假件让 SELECT 也置位，正好把「只跑过 SELECT 的连接还回去不回滚」那个洞藏住了。
"""

from __future__ import annotations

import threading

import pytest

pymysql = pytest.importorskip("pymysql")

from bll.store import conn_reuse, db, dbapi  # noqa: E402
from tests.every_row import every_row

CFG = {"engine": "mysql", "host": "rds.example", "port": 3306, "user": "erpf_app",
       "password": "s3cret", "database": "jxq", "connect_timeout_s": 8}


class _Cur:
    def __init__(self, raw):
        self.raw = raw
        self.description = (("x",),)
        self.rowcount = 1
        self.lastrowid = 0

    def execute(self, sql, args=None):
        self.raw.run(sql)

    def executemany(self, sql, rows):
        self.raw.run(sql)

    def fetchone(self):
        return (1,)

    def fetchall(self):
        return [(1,)]

    def fetchmany(self, n=1):
        return [(1,)]

    def close(self):
        pass


class _Raw:
    """假的 PyMySQL 连接：记下语句、探活、提交 / 回滚 / 关闭，以及当时的读超时。"""

    def __init__(self, name, log):
        self.name = name
        self.log = log
        self._sock = object()
        self.server_status = 0           # 照真驱动：SELECT 与报错都不动它
        self._read_timeout = 30.0
        self._write_timeout = 30.0
        self.fail_next = None
        self.ping_fails = False
        self.rollback_fails = False

    @property
    def open(self):
        return self._sock is not None

    def run(self, sql):
        if self._sock is None:
            raise pymysql.err.InterfaceError(0, "")
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc
        self.log.append((self.name, sql, self._read_timeout))

    def ping(self, reconnect=False):
        self.log.append((self.name, "PING", self._read_timeout))
        if self.ping_fails or self._sock is None:
            raise pymysql.err.OperationalError(2013, "Lost connection to MySQL server during query (timed out)")

    def cursor(self):
        return _Cur(self)

    def commit(self):
        self.log.append((self.name, "COMMIT"))

    def rollback(self):
        self.log.append((self.name, "ROLLBACK", self._read_timeout))
        if self.rollback_fails:
            raise pymysql.err.OperationalError(2013, "Lost connection to MySQL server during query")

    def close(self):
        self.log.append((self.name, "CLOSE"))
        self._sock = None

    def _force_close(self):
        self.log.append((self.name, "FORCE_CLOSE"))
        self._sock = None


class _Env:
    def __init__(self, monkeypatch):
        self.log: list = []
        self.opened: list[_Raw] = []
        self.cfg = dict(CFG)
        self.gate = ""
        self.fail_open: Exception | None = None
        self.clock = [1000.0]
        self.knobs = (60.0, 10.0)
        monkeypatch.setattr(db, "load_db_config", lambda: dict(self.cfg))
        monkeypatch.setattr(db, "company_db_login_gate", lambda cfg=None: self.gate)
        monkeypatch.setattr(dbapi, "connect_mysql", self._connect)
        monkeypatch.setattr(conn_reuse, "_now", lambda: self.clock[0])
        monkeypatch.setattr(conn_reuse, "params", lambda: self.knobs)

    def _connect(self, cfg, *, tables, verify=None):
        if self.fail_open is not None:
            self.clock[0] += getattr(self.fail_open, "spent", 0.0)      # 「等了多久才失败」
            raise self.fail_open
        raw = _Raw(f"c{len(self.opened) + 1}", self.log)
        self.opened.append(raw)
        return dbapi.MySqlConn(raw, prefix="erpf_", tables=tuple(tables),
                               host=str(cfg.get("host") or ""), database=str(cfg.get("database") or ""))

    def has(self, name, what):
        return any(e[0] == name and e[1] == what for e in self.log)

    def statements(self):
        return [e for e in self.log if len(e) == 3 and e[1] not in ("PING", "ROLLBACK")]


@pytest.fixture
def env(monkeypatch):
    conn_reuse.reset()
    e = _Env(monkeypatch)
    yield e
    conn_reuse.reset()


def _use(conn, sql="SELECT 1 FROM orders"):
    return conn.execute(sql).fetchall()


def _slow(text="连不上公司数据库（主机 rds.example）。", spent=8.0):
    exc = dbapi.DbUnavailable(text)
    exc.spent = spent
    return exc


# ---------------------------------------------------------------- 借与还


def test_select_only_borrow_is_rolled_back_on_release_and_reused(env):
    c1 = db.connect()
    _use(c1)
    c1.close()
    assert env.has("c1", "ROLLBACK"), "只跑过 SELECT 也开着事务（拿着元数据锁），还回去必须回滚"
    assert not env.has("c1", "CLOSE") and conn_reuse.idle_count() == 1
    c2 = db.connect()
    _use(c2)
    c2.close()
    assert len(env.opened) == 1, "第二次借用接着用同一条，不新连"
    assert [e[0] for e in env.statements()] == ["c1", "c1"]


def test_failed_statement_then_close_is_rolled_back(env):
    c = db.connect()
    env.opened[0].fail_next = pymysql.err.IntegrityError(1062, "Duplicate entry")
    with pytest.raises(pymysql.err.IntegrityError):
        c.execute("INSERT INTO orders (contract_no) VALUES (?)", ("LS1",))
    c.close()
    assert env.has("c1", "ROLLBACK"), "报错的语句也可能拿了锁：照样回滚"


def test_release_after_commit_does_not_roll_back(env):
    c = db.connect()
    with c:
        c.execute("UPDATE orders SET status = ? WHERE id = ?", ("x", 1))
    c.close()
    assert env.has("c1", "COMMIT") and not env.has("c1", "ROLLBACK")


def test_release_rollback_uses_a_short_timeout_and_a_failed_rollback_drops_the_connection(env):
    c = db.connect()
    _use(c)
    c.close()
    rb = [e for e in env.log if e[1] == "ROLLBACK"]
    assert rb and rb[-1][2] == conn_reuse.RELEASE_TIMEOUT_S
    assert env.opened[0]._read_timeout == 30.0, "回滚完把超时还原"
    c2 = db.connect()
    _use(c2)
    env.opened[0].rollback_fails = True
    c2.close()
    assert env.has("c1", "FORCE_CLOSE") and conn_reuse.idle_count() == 0


def test_empty_borrow_neither_rolls_back_nor_refreshes_the_idle_clock(env):
    c = db.connect()
    _use(c)                                  # t=1000：最后一次真跑语句
    c.close()
    for t in (1030.0, 1055.0):               # 两次空借用：什么都没跑
        env.clock[0] = t
        e = db.connect()
        e.close()
    assert [x for x in env.log if x[1] == "ROLLBACK"] == [("c1", "ROLLBACK", conn_reuse.RELEASE_TIMEOUT_S)]
    env.clock[0] = 1065.0                    # 离最后一次真跑语句 65 秒：该换新的了
    c2 = db.connect()
    assert len(env.opened) == 2 and env.has("c1", "CLOSE")
    c2.close()


def test_released_wrapper_is_dead_and_double_close_is_harmless(env):
    c = db.connect()
    c.close()
    with pytest.raises(pymysql.err.InterfaceError):
        c.execute("SELECT 1")
    c.close()
    c2 = db.connect()
    assert c2 is not c
    _use(c2)
    c2.close()


def test_nested_checkout_gets_its_own_connection_and_pool_is_bounded(env):
    outer = db.connect()
    inner = db.connect()
    third = db.connect()
    assert len(env.opened) == 3, "借出去的那条在用时，嵌套的要拿新的（各自独立的事务）"
    for c in (third, inner, outer):
        _use(c)
        c.close()
    assert conn_reuse.idle_count() == conn_reuse.MAX_IDLE
    # 还回来的顺序是 c3、c2、c1：前两条留下，最后那条已经放不下了，真关、也不白回滚一次
    assert env.has("c1", "CLOSE") and not env.has("c1", "ROLLBACK")
    assert not env.has("c3", "CLOSE") and not env.has("c2", "CLOSE")


def test_worker_threads_never_reuse(env):
    seen = []

    def work():
        for _ in range(2):
            c = db.connect()
            _use(c)
            c.close()
        seen.append(True)

    t = threading.Thread(target=work)
    t.start()
    t.join(10)
    assert seen and len(env.opened) == 2
    assert env.has("c1", "CLOSE") and env.has("c2", "CLOSE")
    assert conn_reuse.idle_count() == 0


# ---------------------------------------------------------------- 探活：坏了只从 connect() 报


def test_recently_used_connection_is_lent_without_a_ping(env):
    c = db.connect()
    _use(c)
    c.close()
    env.clock[0] += conn_reuse.PING_AFTER_S - 1
    c2 = db.connect()
    assert not env.has("c1", "PING")
    c2.close()


def test_idle_a_while_is_pinged_with_a_short_timeout_then_lent(env):
    c = db.connect()
    _use(c)
    c.close()
    env.clock[0] += 20
    c2 = db.connect()
    pings = [e for e in env.log if e[1] == "PING"]
    assert pings and pings[-1][2] == conn_reuse.PING_TIMEOUT_S
    assert env.opened[0]._read_timeout == 30.0, "探完把超时还原"
    _use(c2)
    assert env.statements()[-1][2] == 30.0, "借出去的连接上，人的查询用正常超时"
    c2.close()
    assert len(env.opened) == 1


def test_dead_kept_connection_is_replaced_inside_connect(env):
    c = db.connect()
    _use(c)
    c.close()
    env.opened[0].ping_fails = True
    env.clock[0] += 20
    c2 = db.connect()                        # 探不通：在 connect 里就换成新的
    assert len(env.opened) == 2 and env.has("c1", "FORCE_CLOSE")
    _use(c2)
    assert env.statements()[-1][0] == "c2"
    c2.close()


def test_when_the_network_is_down_the_reason_comes_from_connect_not_from_execute(env):
    c = db.connect()
    _use(c)
    c.close()
    env.opened[0].ping_fails = True
    env.clock[0] += 20
    env.fail_open = _slow()
    with pytest.raises(dbapi.DbUnavailable, match="连不上公司数据库（主机 rds.example）"):
        db.connect()                         # 全仓都是在连库那一句外面 except OSError 说原因


def test_idle_too_long_reconnects_without_ping(env):
    c = db.connect()
    c.close()
    env.clock[0] += 61
    c2 = db.connect()
    assert len(env.opened) == 2 and env.has("c1", "CLOSE") and not env.has("c1", "PING")
    _use(c2)
    c2.close()


# ---------------------------------------------------------------- 作废与闸门


def test_config_change_invalidates_kept_connections(env):
    c = db.connect()
    c.close()
    env.cfg["password"] = "new-secret"                # 重新登录取回了新口令
    c2 = db.connect()
    assert len(env.opened) == 2 and env.has("c1", "CLOSE")
    c2.close()


def test_login_gate_checked_on_every_checkout_and_drops_kept_connections(env):
    c = db.connect()
    c.close()
    env.gate = "这台机器还没登录过公司账号，公司数据库要登录之后才能连。"
    with pytest.raises(dbapi.DbUnavailable, match="还没登录过公司账号"):
        db.connect()
    assert env.has("c1", "CLOSE") and conn_reuse.idle_count() == 0


def test_session_that_took_the_number_lock_is_not_kept(env):
    c = db.connect()
    c.execute("SELECT GET_LOCK(?, ?) AS g", ("erpf_order_no", 5))
    c.execute("SELECT RELEASE_LOCK(?)", ("erpf_order_no",))
    c.close()
    assert env.has("c1", "CLOSE") and conn_reuse.idle_count() == 0


# ---------------------------------------------------------------- 断库快速失败


def test_slow_failure_opens_a_fail_fast_window_then_retries(env):
    env.fail_open = _slow()
    with pytest.raises(dbapi.DbUnavailable, match="主机 rds.example") as first:
        db.connect()
    env.fail_open = None
    with pytest.raises(dbapi.DbUnavailable) as second:
        db.connect()
    assert str(second.value) == str(first.value) and not env.opened
    env.clock[0] += 11                                # 过了窗口：真试一次，连上就清掉
    c = db.connect()
    assert len(env.opened) == 1
    c.close()


def test_instant_failure_is_not_remembered(env):
    env.fail_open = dbapi.DbUnavailable("还没有取到公司数据库的连接配置。")
    with pytest.raises(dbapi.DbUnavailable):
        db.connect()
    env.fail_open = None
    c = db.connect()                                  # 瞬间失败的不记：下一次照常去连
    assert len(env.opened) == 1
    c.close()


def test_fail_fast_does_not_leak_to_another_config(env):
    env.fail_open = _slow()
    with pytest.raises(dbapi.DbUnavailable):
        db.connect()
    env.fail_open = None
    env.cfg["host"] = "rds2.example"                  # 换了一份连接配置（重新登录 / 刷新配置）
    c = db.connect()
    assert len(env.opened) == 1
    c.close()


def test_a_user_initiated_retry_clears_the_cached_failure(env):
    env.fail_open = _slow()
    with pytest.raises(dbapi.DbUnavailable):
        db.connect()
    env.fail_open = None
    db.reset_connection_pool()                        # 设置页「登录 / 刷新配置 / 同步」先调它
    c = db.connect()
    assert len(env.opened) == 1, "网刚恢复、人马上点一下：要真去连，不是 10 秒内那句旧原因"
    c.close()


def test_knobs_at_zero_switch_both_features_off(env):
    env.knobs = (0.0, 0.0)
    c = db.connect()
    c.close()
    c2 = db.connect()
    c2.close()
    assert len(env.opened) == 2 and env.has("c1", "CLOSE")
    env.fail_open = _slow()
    with pytest.raises(dbapi.DbUnavailable):
        db.connect()
    env.fail_open = None
    c3 = db.connect()                                 # 快速失败关了：照常去连
    c3.close()
    assert len(env.opened) == 3


@every_row("raw, want", [
    (None, (60.0, 10.0)),
    ({}, (60.0, 10.0)),
    ({"reuse_idle_s": "abc", "fail_fast_s": -1}, (60.0, 10.0)),
    ({"reuse_idle_s": True, "fail_fast_s": float("nan")}, (60.0, 10.0)),
    ({"reuse_idle_s": float("inf"), "fail_fast_s": "5"}, (60.0, 5.0)),
    ({"reuse_idle_s": 0, "fail_fast_s": 0}, (0.0, 0.0)),
    ({"reuse_idle_s": 99999, "fail_fast_s": 30}, (3600.0, 30.0)),
])
def test_knobs_fall_back_to_code_defaults(monkeypatch, raw, want):
    """老机器的 app.yaml 里没有这两行（装机那天冻住的），读不出一律用代码层缺省。"""
    import bll.config as cfg

    monkeypatch.setattr(cfg, "load_app_config", lambda: {"database": raw} if raw is not None else {})
    assert conn_reuse.params() == want


def test_template_carries_the_same_defaults():
    from pathlib import Path

    import yaml

    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "app.example.yaml")
                         .read_text(encoding="utf-8"))
    section = tpl["database"]
    assert float(section["reuse_idle_s"]) == conn_reuse.DEFAULT_REUSE_IDLE_S
    assert float(section["fail_fast_s"]) == conn_reuse.DEFAULT_FAIL_FAST_S


# ---------------------------------------------------------------- 握手超时 / SQLite


def test_handshake_is_bounded_by_connect_timeout_then_queries_get_the_long_one(monkeypatch):
    """PyMySQL 等服务器问候包用的是 read_timeout：原先 30 秒，链路「半通」时一次连接干等 30 秒。
    现在握手与会话初始化用连接超时（8 秒）兜住，初始化完再放回 30 秒给正常查询。"""
    seen = {}

    class _InitCur:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, args=None):
            seen.setdefault("sql", []).append((sql, raw._read_timeout))

        def fetchone(self):
            return ("8.0.36",)

    class _InitRaw:
        def __init__(self, **kw):
            self._read_timeout = kw["read_timeout"]
            self._write_timeout = kw["write_timeout"]

        def cursor(self):
            return _InitCur()

        def commit(self):
            pass

        def close(self):
            pass

    raw = None

    def fake_connect(**kw):
        nonlocal raw
        seen["kw"] = kw
        raw = _InitRaw(**kw)
        return raw

    monkeypatch.setattr(dbapi.pymysql, "connect", fake_connect)
    conn = dbapi.connect_mysql({"host": "rds.example", "user": "erpf_app", "password": "s3cret",
                                "database": "jxq", "connect_timeout_s": 8}, tables=("orders",))
    assert seen["kw"]["read_timeout"] == 8 and seen["kw"]["write_timeout"] == 8
    assert all(t == 8 for _sql, t in seen["sql"]), "会话初始化那几句也在短超时里"
    assert raw._read_timeout == 30.0 and raw._write_timeout == 30.0
    conn.close()


def test_sqlite_path_is_untouched(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    conn.close()
    assert conn_reuse.idle_count() == 0
