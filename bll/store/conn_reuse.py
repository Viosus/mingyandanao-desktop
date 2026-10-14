"""公司云库（MySQL）的连接复用与断库快速失败（2026-10-04，瘦身与卡顿排查）。

为什么要有它
------------
排查实测（隔离沙箱、按云库延迟模拟：新连接 0.4 秒 + 每条语句 40 毫秒）：`db.connect()` 每次都新建一条
到阿里云 RDS 的连接（TCP + TLS + 认证 + 6 次会话初始化往返，约 0.6～0.75 秒），全仓 88 处调用里 74 处
在界面线程上：切一次页连 1～5 次，首页双击一张订单卡片连 3 次——光连库就是 1～2 秒的界面冻结。
断库时更糟：每次连接都要等满 8 秒超时，一次双击连等 2～4 次（16～32 秒），Windows 早把窗口标成
「未响应」，用户只好强关，看着就是闪退。

做法（两件事，都只在 MySQL 那条路上；SQLite 一个字没动）
------------------------------------------------------
一、**界面线程上的连接用完不关，留着下一次接着用**：
- 只留界面线程的（`threading.main_thread()`）。后台线程照旧现开现关——它们等多久都不冻结界面，
  而 PyMySQL 的连接不能跨线程用。
- `close()` 变成「还回来」：这一次借用跑过语句（`MySqlConn._dirty`，客户端自己记的账）就先 `ROLLBACK`
  ——今天真关连接时服务器做的正是这件事（没提交的改动作废），也把只读事务的元数据锁、报错语句留下的
  行锁一起放掉，不挡管理员改表、不挡别的机器。**不看 PyMySQL 的 `server_status`**：它只在 OK 包里更新，
  只跑过 SELECT 或语句报错时一位都不变（复核用合成回包在 Win10 / Win7 两套驱动上都实测过）。
  这一次回滚的读写超时收到 `RELEASE_TIMEOUT_S`：链路断了也别让界面等满 30 秒；回滚不成就真关、不留。
  还回来的那个包装从此不能再用（再用抛的与用一条关掉的 PyMySQL 连接一样），连接本身换一个新包装借给下一个人。
- 一次只借给一个人：留着的那条正借出去时，嵌套的 `db.connect()` 拿一条新的——与今天一样是两条
  独立连接、两个独立事务。留着的最多 `MAX_IDLE` 条。
- **空闲超过 `reuse_idle_s`（缺省 60 秒）就不再用、直接重连**：厂里路由器可能悄悄掐掉闲置的 TCP 连接。
  没超过但闲了 `PING_AFTER_S` 秒以上的，借出去之前先在 `db.connect()` 里探一下活（一次往返，读写超时收到
  `PING_TIMEOUT_S`）；探不通就扔掉这条、照常新连一条。**「连接坏了」只会从 `db.connect()` 报出来**
  ——全仓的写法都是「连库那一句外面 `except OSError` 说原因」，执行语句那一句外面没有；第一版把重连放在
  第一条语句上，于是 `DbUnavailable` 会从 `execute` 冒出来、穿过每一个调用方（复核逮到的）。
  没跑过任何语句的借用还回来时**不刷新空闲计时**，免得一串空借用把一条早就断了的连接一直养成「新的」。
- 用过 `GET_LOCK`（发号锁，`order_ops`）的那条不留：咨询锁跟着会话走，留着就可能把锁带给下一个人。
- 登录闸门**每次借用都照查**（`db.connect` 里，令牌过期照样拦）；被拦住时留着的连接一条不留。
  连接配置（主机、端口、账号、库、前缀、口令、SSL、连接超时）一变，留着的全部作废。

二、**断库快速失败**：一次**慢**的连接失败（花了 1 秒以上才失败，即等过超时的那种）之后
`fail_fast_s`（缺省 10 秒）之内，同一份连接配置上的 `db.connect()` 直接抛**同一句**中文原因，
不再去等超时；过了窗口再真试一次。诚实闸门不变——说的还是那句原因，只是不再每次重等 8 秒。
连上一次就清掉；换了连接配置（重新登录、刷新配置）不受上一份配置的失败牵连；设置页的「登录」
「刷新配置」这几个人点的动作先 `reset()`，不吃上一次失败的缓存（原先还有「同步综合管理系统」，2026-10-14 删了）。
瞬间就失败的（占位配置、缺驱动）本来就不等，不记——免得测试与工具之间串状态。

两个旋钮在 `config/app.yaml` 的 `database:` 段（铁律 4；`db.yaml` 由服务器整份下发覆盖，不放那里），
代码层有同样的缺省——装过老版本的机器上 app.yaml 里没有这两行，读不到就用缺省
（「升级机器读不到新增配置段」那个坑）。填 0 = 关掉这一项（`reuse_idle_s: 0` 不复用，`fail_fast_s: 0` 不快速失败）。

测试：`tests/test_conn_reuse.py`。
"""

from __future__ import annotations

import atexit
import hashlib
import math
import threading
import time
from typing import Callable

#: 代码层缺省（与 config/app.example.yaml 同值；老机器的 app.yaml 里没有这两行）
DEFAULT_REUSE_IDLE_S = 60.0
DEFAULT_FAIL_FAST_S = 10.0
#: 界面线程上最多留几条空闲连接（嵌套借用时会有第二条）
MAX_IDLE = 2
#: 连接失败花了这么久以上才记进「快速失败」：瞬间就失败的（占位配置、缺驱动）本来就不等
SLOW_FAILURE_S = 1.0
#: 闲了这么久以上，借出去之前先探一下活（刚用过的不探：几秒之内悄悄断掉的概率可以不计）
PING_AFTER_S = 5.0
#: 探活那一下的读写超时（一次往返正常是几十毫秒）
PING_TIMEOUT_S = 3.0
#: 还回来时回滚那一下的读写超时（链路断了也别让界面等满 30 秒）
RELEASE_TIMEOUT_S = 3.0

_LOCK = threading.Lock()
#: 留着的连接：((raw, prefix, tables, host, database), 上一次跑语句的时刻)
_IDLE: list[tuple[tuple, float]] = []
#: 留着的那些连接是按哪一份连接配置连的
_KEY: list[str | None] = [None]
#: 最近一次慢失败：哪一份配置、到什么时候为止、原话
_FAIL: dict = {"key": None, "until": 0.0, "why": ""}
#: 单调时钟（测试换掉它来快进）
_now = time.monotonic


def _num(value, default: float) -> float:
    """配置里的秒数：读不出、负数、NaN、无穷、布尔一律退回缺省；最多一小时。"""
    if isinstance(value, bool):
        return default
    try:
        x = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(x) or math.isinf(x) or x < 0:
        return default
    return min(x, 3600.0)


def params() -> tuple[float, float]:
    """(reuse_idle_s, fail_fast_s)。现读 `config/app.yaml` 的 `database:` 段（mtime 缓存，不贵）。"""
    try:
        from bll.config import load_app_config

        section = load_app_config().get("database")
    except Exception:  # noqa: BLE001 - 配置读坏了就按缺省走，不拦连库
        section = None
    if not isinstance(section, dict):
        section = {}
    return (_num(section.get("reuse_idle_s"), DEFAULT_REUSE_IDLE_S),
            _num(section.get("fail_fast_s"), DEFAULT_FAIL_FAST_S))


def config_key(cfg: dict) -> str:
    """一份连接配置的指纹：哪一格变了，留着的连接都不能再用。口令只进哈希。"""
    names = ("host", "port", "user", "database", "table_prefix", "ssl", "ssl_ca", "connect_timeout_s")
    parts = [str(cfg.get(n) if cfg.get(n) is not None else "") for n in names]
    parts.append(hashlib.sha256(str(cfg.get("password") or "").encode("utf-8")).hexdigest())
    return "\x1f".join(parts)


def _on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _force_close(raw) -> None:
    """不发 QUIT 直接断（连接已经坏了、或者就是不要了）。"""
    try:
        raw._force_close()  # noqa: SLF001 - PyMySQL 自己的「不发 QUIT 直接断」
    except Exception:  # noqa: BLE001
        try:
            raw.close()
        except Exception:  # noqa: BLE001
            pass


def _quiet_close(raw) -> None:
    """关一条留着的连接：先礼貌地 close（发 QUIT），不行就直接断 socket。"""
    try:
        raw.close()
    except Exception:  # noqa: BLE001 - 已经断了 / 关过了
        _force_close(raw)


def _with_short_timeouts(raw, seconds: float, fn: Callable[[], object]) -> object:
    """在收短了的读写超时里跑一次 `fn()`（探活 / 回滚），跑完还原。"""
    from bll.store.dbapi import _shorten_timeouts  # noqa: PLC2701 - 同包，共用一份改超时的写法

    restore = _shorten_timeouts(raw, seconds)
    try:
        return fn()
    finally:
        restore()


# ---------------------------------------------------------------- 断库快速失败

def raise_if_failing(key: str) -> None:
    """同一份连接配置上刚慢失败过、还在窗口里：直接抛同一句原因。"""
    window = params()[1]
    if window <= 0:
        return
    with _LOCK:
        snap = dict(_FAIL)
    if snap["key"] == key and snap["why"] and _now() < snap["until"]:
        from bll.store.dbapi import DbUnavailable

        raise DbUnavailable(snap["why"])


def note_failure(key: str, why: str) -> None:
    window = params()[1]
    if window <= 0:
        return
    with _LOCK:
        _FAIL.update(key=key, until=_now() + window, why=str(why or "连不上公司数据库。"))


def note_success(key: str) -> None:
    with _LOCK:
        if _FAIL["key"] == key:
            _FAIL.update(key=None, until=0.0, why="")


def clear_failure() -> None:
    """人点的「再试一次」类动作：不吃上一次失败的缓存。"""
    with _LOCK:
        _FAIL.update(key=None, until=0.0, why="")


# ---------------------------------------------------------------- 借与还

def _arm(conn, key: str, since: float) -> None:
    """让这个包装 close() 时还回来。`since` = 这条连接上一次跑语句的时刻（空借用还回来时照旧用它）。"""
    conn._release = lambda c, _key=key: _give_back(c, _key)  # noqa: SLF001
    conn._owner = threading.get_ident()  # noqa: SLF001
    conn._since = since  # noqa: SLF001
    conn._used = False  # noqa: SLF001
    conn._dirty = False  # noqa: SLF001


def _give_back(conn, key: str) -> None:
    raw = conn.detach()
    if raw is None:
        return
    keep = (not conn._no_reuse  # noqa: SLF001 - 用过发号锁的会话不留
            and conn._owner == threading.get_ident()  # noqa: SLF001
            and _on_main_thread()
            and params()[0] > 0
            and bool(getattr(raw, "open", False)))
    if keep:
        with _LOCK:                     # 留不下（满了 / 配置换了）就别白回滚一次，直接关
            keep = _KEY[0] == key and len(_IDLE) < MAX_IDLE
    if not keep:
        _quiet_close(raw)
        return
    if conn._dirty:  # noqa: SLF001 - 客户端自己记的账：跑过语句就回滚（见文件头）
        try:
            _with_short_timeouts(raw, RELEASE_TIMEOUT_S, raw.rollback)
        except Exception:  # noqa: BLE001 - 回滚都不行就是坏了：真关，不留
            _force_close(raw)
            return
    since = _now() if conn._used else conn._since  # noqa: SLF001 - 空借用不刷新空闲计时
    item = (raw, conn.prefix, conn.tables, conn.host, conn.database)
    with _LOCK:
        if _KEY[0] == key and len(_IDLE) < MAX_IDLE:
            _IDLE.append((item, since))
            return
    _quiet_close(raw)


def _alive(raw) -> bool:
    """探一下活：一次 COM_PING，读写超时收到 `PING_TIMEOUT_S`。"""
    try:
        _with_short_timeouts(raw, PING_TIMEOUT_S, lambda: raw.ping(reconnect=False))
        return True
    except Exception:  # noqa: BLE001 - 探不通 / 已经断了：这条不要了
        return False


def _checkout(key: str):
    """界面线程上借一条留着的、还活着的连接；没有可借的返回 None（调用方去新连）。"""
    if not _on_main_thread():
        return None
    idle_s = params()[0]
    if idle_s <= 0:
        reset_idle()
        return None
    stale: list = []
    picked = None
    with _LOCK:
        if _KEY[0] != key:
            stale.extend(item for item, _since in _IDLE)
            _IDLE.clear()
            _KEY[0] = key
    for raw, *_rest in stale:
        _quiet_close(raw)
    while picked is None:
        with _LOCK:
            if not _IDLE:
                break
            item, since = _IDLE.pop()             # 后进先出：最近还回来的最可能还活着
        idle_for = _now() - since
        raw = item[0]
        if idle_for > idle_s:
            _quiet_close(raw)                      # 闲太久：不探，直接换新的（见文件头）
            continue
        if idle_for > PING_AFTER_S and not _alive(raw):
            _force_close(raw)
            continue
        picked = (item, since)
    if picked is None:
        return None
    from bll.store.dbapi import MySqlConn

    (raw, prefix, tables, host, database), since = picked
    conn = MySqlConn(raw, prefix=prefix, tables=tables, host=host, database=database)
    _arm(conn, key, since)
    return conn


def open_company_db(cfg: dict, opener: Callable):
    """`db.connect()` 的 MySQL 那一半（登录闸门已经过了）：先借留着的，没有再新连。

    `opener()` 新连一条（`dbapi.connect_mysql`，连不上抛 DbUnavailable）。连接坏了只会从这里报出来。"""
    from bll.store.dbapi import DbUnavailable

    key = config_key(cfg)
    raise_if_failing(key)
    conn = _checkout(key)
    if conn is not None:
        return conn
    started = _now()
    try:
        conn = opener()
    except DbUnavailable as exc:
        if _now() - started >= SLOW_FAILURE_S:
            note_failure(key, str(exc))
        raise
    note_success(key)
    if _on_main_thread() and params()[0] > 0:
        _arm(conn, key, _now())
    return conn


def reset_idle() -> None:
    """把留着的连接全关掉（不动快速失败的记录）。"""
    with _LOCK:
        items = list(_IDLE)
        _IDLE.clear()
        _KEY[0] = None
    for (raw, *_rest), _since in items:
        _quiet_close(raw)


def reset() -> None:
    """全部清零：留着的连接一条不留、快速失败的记录也清掉（登录被拦、人点的重试、退出程序、测试收尾用）。"""
    reset_idle()
    clear_failure()


def idle_count() -> int:
    """留着几条（给测试与诊断用）。"""
    with _LOCK:
        return len(_IDLE)


atexit.register(reset)
