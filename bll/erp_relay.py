"""ERP 中转库：只读查一家厂的「ERP 同步副本」（阿里云 RDS PostgreSQL，2026-12-17）。

由来：用户 2026-12-17「需要能用明言AI读取并调用任何这个库里的信息。」——别人把这家厂的 ERP 同步出来一份 PostgreSQL 副本，
明言AI 要能看有哪些表和列、自己写 SELECT 查、把查到的出成一张 xlsx。所以这一层是通用的：只管连、只读地跑一条查询、说人话报错，
哪张表什么意思不在这里（在公司知识里，模型自己查）。工具面在 `bll/ai/relay_tools.py`。

口径
----
- 连接配置来自公司库配置（`bll.config.load_db_config()`）里的可选段 `relay`（服务器按公司下发的 db.yaml 多一段；没有 = 这家厂没有中转库）。
  字段与代码层缺省见 `DEFAULTS`（铁律 4：新配置段代码层必须有同值缺省）。
- **判「配了没有」**（`_settings`）：段不是 dict、engine 不是 postgresql、host / database / user / password 任一为空或以 TODO 开头、
  host 不是阿里云 RDS 地址（`db_provision.host_allowed`）、账号是 root 一类或 postgres → 当没配；原因进运行记录，不抛。
- **只读三道**：每次查询 `SET statement_timeout` + `START TRANSACTION READ ONLY`，跑完 `ROLLBACK`；用户的 SQL 包成
  `SELECT * FROM (...) AS _q LIMIT n+1`——一次只能是一条查询，带写的 CTE 放在子查询里 PG 自己拒；多取一行判有没有截断。
  真正挡写的是这个库给的账号只有读权限，这里的几道是第二层。
- TLS：`ssl: true` 时照 `bll/store/rds_ca.py` 钉住的地区 CA 验证书、核主机名（`dbapi.rds_ssl_context`，与连公司 MySQL 库同一份判据）；
  `ssl: false` 不加密（眼下那台库拒 SSL，下发的配置写 false）。
- 驱动 pg8000（纯 Python）在函数里懒 import；Win7 那套钉 <1.31（1.31 起要 Python 3.11）。
- 出错说人话（铁律 6）：连不上 =「连不上 ERP 中转库」；SQL 错带 PG 原话（回给模型改 SQL 用）；57014 =「查询超过 N 秒被停了」。
  异常类名、堆栈只进运行记录。
- pg8000.native 把 `:字母` 当参数占位：`a[1:n]` 这种切片写法会撞上，写成 `a[1: n]` 或换写法。
"""

from __future__ import annotations

import socket
import sys
from typing import Callable, List, Optional, Tuple

#: 代码层缺省（`config/db.example.yaml` 的 `relay` 段同值；升级上来的机器下发的 db.yaml 可能没有这几格）
DEFAULTS = {"engine": "postgresql", "port": 5432, "ssl": True, "connect_timeout_s": 10,
            "statement_timeout_s": 30, "export_timeout_s": 120}
#: 比 statement_timeout 多留的 socket 等待（服务器自己停查询需要时间）
_SOCKET_SLACK_S = 15

_said_once: set = set()


class RelayError(Exception):
    """中转库没读成。`said` 是给人（与模型）看的一句中文；`code`：config / connect / sql / timeout。"""

    def __init__(self, said: str, code: str = "sql") -> None:
        super().__init__(said)
        self.said = said
        self.code = code


def _log(text: str) -> None:
    print(f"[erp_relay] {text}", file=sys.stderr, flush=True)


def _log_once(text: str) -> None:
    if text not in _said_once:
        _said_once.add(text)
        _log(text)


def _placeholder(value) -> bool:
    text = str(value or "").strip()
    return not text or text.startswith("TODO")


def _int(value, default: int, low: int = 1) -> int:
    try:
        return max(low, int(value))
    except (TypeError, ValueError):
        return default


def _settings() -> Optional[dict]:
    """整理好的连接参数（缺省已补）；没配 / 不合规交回 None（原因进运行记录）。"""
    from bll.auth import db_provision
    from bll.config import load_db_config

    try:
        section = (load_db_config() or {}).get("relay")
    except Exception as exc:  # noqa: BLE001 - 读不出配置 = 没配
        _log_once(f"读公司库配置失败，当没配中转库：{type(exc).__name__}")
        return None
    if section is None:
        return None
    if not isinstance(section, dict):
        _log_once("relay 段不是键值表，当没配中转库")
        return None
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in section.items() if v is not None})
    if str(cfg.get("engine") or "").strip().lower() != "postgresql":
        _log_once("relay 段的 engine 不是 postgresql，当没配中转库")
        return None
    host = str(cfg.get("host") or "").strip()
    user = str(cfg.get("user") or "").strip()
    for key in ("host", "database", "user", "password"):
        if _placeholder(cfg.get(key)):
            _log_once(f"relay 段的 {key} 没填，当没配中转库")
            return None
    if not db_provision.host_allowed(host):
        _log_once("relay 段的主机不是阿里云 RDS 地址，当没配中转库")
        return None
    if user.lower() in db_provision._ROOT_LIKE or user.lower().startswith("root") \
            or user.lower() == "postgres":  # noqa: SLF001
        _log_once("relay 段用的是超管一类账号，当没配中转库")
        return None
    return {"host": host, "port": _int(cfg.get("port"), 5432), "database": str(cfg["database"]).strip(),
            "user": user, "password": str(cfg["password"]),
            "ssl": str(cfg.get("ssl")).strip().lower() not in ("false", "0", "no", "off"),
            "connect_timeout_s": _int(cfg.get("connect_timeout_s"), 10),
            "statement_timeout_s": _int(cfg.get("statement_timeout_s"), 30),
            "export_timeout_s": _int(cfg.get("export_timeout_s"), 120)}


def configured() -> bool:
    return _settings() is not None


def _connect(cfg: dict, timeout_s: float):
    """开连接（测试把它换成假的）。`timeout_s` 是 socket 超时。"""
    import pg8000.native

    ctx = None
    if cfg.get("ssl", True):
        from bll.store import dbapi

        ctx = dbapi.rds_ssl_context(cfg["host"])
        if ctx is None:
            raise RelayError("连不上 ERP 中转库", "connect")
    return pg8000.native.Connection(
        user=cfg["user"], host=cfg["host"], database=cfg["database"], port=cfg["port"], password=cfg["password"],
        ssl_context=ctx, timeout=timeout_s, application_name="mingyan-brain")


def _pg_error(exc) -> Optional[dict]:
    """pg8000 的数据库错误：args[0] 是带 'C'（SQLSTATE）'M'（原话）的 dict。"""
    first = exc.args[0] if getattr(exc, "args", None) else None
    return first if isinstance(first, dict) and "C" in first else None


def _wrap(exc: BaseException, *, running: bool, limit_s: int) -> RelayError:
    if isinstance(exc, RelayError):
        return exc
    pg = _pg_error(exc)
    if pg is not None and running:
        code = str(pg.get("C") or "")
        if code == "57014":
            return RelayError(f"查询超过 {limit_s} 秒被停了", "timeout")
        said = str(pg.get("M") or "").strip() or "数据库没有说原因"
        hint = str(pg.get("H") or "").strip()
        _log(f"SQL 错 {code}: {said[:200]}")
        return RelayError(f"查询没有成功：{said[:300]}" + (f"（{hint[:150]}）" if hint else ""), "sql")
    if running and isinstance(exc, (socket.timeout, TimeoutError)):
        return RelayError(f"查询超过 {limit_s} 秒没有回应", "timeout")
    if running and isinstance(exc, KeyError):
        _log(f"查询里有 :字母 被当成参数占位 {exc!r}")
        return RelayError("查询没有成功：语句里冒号后面紧跟字母的写法被当成了参数占位（切片请写成 a[1: n]）", "sql")
    _log(f"连接失败：{type(exc).__name__}: {str(exc)[:200]}")
    return RelayError("连不上 ERP 中转库", "connect")


def _session(work: Callable, timeout_s: int):
    """开连接、只读事务里跑 `work(conn)`、回滚、关。出错一律抛 RelayError。"""
    cfg = _settings()
    if cfg is None:
        raise RelayError("这家厂没有配 ERP 中转库", "config")
    try:
        conn = _connect(cfg, timeout_s + _SOCKET_SLACK_S)
    except Exception as exc:  # noqa: BLE001
        raise _wrap(exc, running=False, limit_s=timeout_s) from None
    try:
        conn.run("SET statement_timeout = %d" % (int(timeout_s) * 1000))
        conn.run("START TRANSACTION READ ONLY")
        try:
            return work(conn)
        finally:
            try:
                conn.run("ROLLBACK")
            except Exception:  # noqa: BLE001 - 事务已断就算了，连接马上关
                pass
    except Exception as exc:  # noqa: BLE001
        raise _wrap(exc, running=True, limit_s=timeout_s) from None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _col_names(conn) -> List[str]:
    out = []
    for c in (getattr(conn, "columns", None) or []):
        out.append(str(c.get("name") if isinstance(c, dict) else c))
    return out


def run_select(sql: str, max_rows: int = 200, timeout_s: Optional[int] = None) -> Tuple[List[str], List[list], bool]:
    """只读地跑一条查询，交回 (列名, 行, 是否被行数上限截断)。"""
    text = str(sql or "").strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise RelayError("没有给查询语句", "sql")
    cfg = _settings()
    if cfg is None:
        raise RelayError("这家厂没有配 ERP 中转库", "config")
    limit = max(1, int(max_rows))
    wrapped = f"SELECT * FROM (\n{text}\n) AS _q LIMIT {limit + 1}"

    def work(conn):
        rows = [list(r) for r in (conn.run(wrapped) or [])]
        return _col_names(conn), rows

    names, rows = _session(work, int(timeout_s or cfg["statement_timeout_s"]))
    return names, rows[:limit], len(rows) > limit


_TABLES_SQL = """
SELECT n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_total_relation_size(c.oid),
       (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
       obj_description(c.oid, 'pg_class')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname !~ '^pg_'
ORDER BY n.nspname, c.relname
"""

_COLUMNS_SQL = """
SELECT n.nspname, c.relname, a.attname, format_type(a.atttypid, a.atttypmod), col_description(c.oid, a.attnum)
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname !~ '^pg_'
  AND lower(c.relname) = ANY(:names)
ORDER BY n.nspname, c.relname, a.attnum
"""

_KINDS = {"r": "表", "p": "表", "v": "视图", "m": "物化视图", "f": "外部表"}


def tables() -> List[dict]:
    """用户 schema 里的表与视图：schema、name、kind、rows_est（估计行数，没统计过是 None）、size_bytes、columns、comment。"""
    def work(conn):
        return [list(r) for r in (conn.run(_TABLES_SQL) or [])]

    out = []
    for schema, name, kind, est, size, ncols, comment in _session(work, _settings_timeout()):
        out.append({"schema": schema, "name": name, "kind": _KINDS.get(str(kind), "表"),
                    "rows_est": int(est) if est is not None and int(est) >= 0 else None,
                    "size_bytes": int(size or 0), "columns": int(ncols or 0), "comment": str(comment or "")})
    return out


def columns(names) -> List[dict]:
    """几张表的列：schema、table、name、type、comment。表名不分大小写，可带「schema.」前缀。"""
    wanted = [str(n).strip() for n in (names or []) if str(n).strip()]
    bare = sorted({n.split(".")[-1].strip('"').lower() for n in wanted})
    if not bare:
        return []

    def work(conn):
        return [list(r) for r in (conn.run(_COLUMNS_SQL, names=bare) or [])]

    out = []
    for schema, table, name, typ, comment in _session(work, _settings_timeout()):
        out.append({"schema": schema, "table": table, "name": name, "type": typ, "comment": str(comment or "")})
    given = {n.replace('"', "").lower() for n in wanted}
    out = [c for c in out if c["table"].lower() in given or f"{c['schema']}.{c['table']}".lower() in given]
    return out


def _settings_timeout() -> int:
    cfg = _settings()
    return cfg["statement_timeout_s"] if cfg else int(DEFAULTS["statement_timeout_s"])


def export_timeout_s() -> int:
    cfg = _settings()
    return cfg["export_timeout_s"] if cfg else int(DEFAULTS["export_timeout_s"])


__all__ = ["RelayError", "configured", "tables", "columns", "run_select", "export_timeout_s"]
