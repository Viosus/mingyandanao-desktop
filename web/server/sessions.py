"""网页版的登录会话（2026-10-26 网页版第 0 期）：`<data_root>/web/sessions.sqlite`。

- 浏览器里只有一个随机串（HttpOnly cookie）；表里存的是它的 sha256，表漏了也拿不去冒充。
- 一行一个会话：账号、公司、gls1、账号服务的会话令牌、中文姓名、CSRF 串、建的时刻、最近一次动静、最近一次换令牌，
  外加「现在的密码是不是统一的初始密码」（`password_initial`，2026-11-26；老表开库时补这一列，`_migrate`）。
- 过期两条：多久没动静（`idle_hours`）、登录之后最长多久（`absolute_days`）；过期的读到就删。
- 时间用 `time.time()`（秒）：这是本进程自己跟自己比的时长，不是业务时间戳（同 `bll/auth/` 比令牌过期那一类）。
- 每次操作开一条连接、WAL、`timeout=5`：网页服务端多线程，连接不跨线程。
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

_DDL = """
CREATE TABLE IF NOT EXISTS web_sessions (
    sid_hash TEXT PRIMARY KEY,
    csrf TEXT NOT NULL,
    username TEXT NOT NULL,
    server_id TEXT NOT NULL,
    gls1 TEXT NOT NULL,
    session_token TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    last_seen REAL NOT NULL,
    refreshed_at REAL NOT NULL,
    password_initial INTEGER NOT NULL DEFAULT 0
)
"""


@dataclass
class Session:
    sid_hash: str
    csrf: str
    username: str
    server_id: str
    gls1: str
    session_token: str
    display_name: str
    created_at: float
    last_seen: float
    refreshed_at: float
    #: 现在的密码是不是统一的初始密码（2026-11-26；只给「告诉人」用，不参与判权）
    password_initial: bool = False


def hash_sid(sid: str) -> str:
    return hashlib.sha256(str(sid or "").encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, path: Path, *, idle_s: float, absolute_s: float) -> None:
        self.path = Path(path)
        self.idle_s = float(idle_s)
        self.absolute_s = float(absolute_s)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(_DDL)
            self._migrate(conn)

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """老表补列（2026-11-26 `password_initial`）：上线前登录的会话读出来是 0（不是初始密码），下次换令牌照账号服务改。"""
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(web_sessions)")}
        if "password_initial" not in cols:
            conn.execute("ALTER TABLE web_sessions ADD COLUMN password_initial INTEGER NOT NULL DEFAULT 0")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, *, username: str, server_id: str, gls1: str, session_token: str,
               display_name: str, password_initial: bool = False) -> tuple[str, Session]:
        """新建一个会话：返回 (交给浏览器的随机串, 会话)。"""
        sid = secrets.token_urlsafe(32)
        now = time.time()
        row = Session(hash_sid(sid), secrets.token_urlsafe(24), username, server_id, gls1,
                      session_token, display_name, now, now, now, bool(password_initial))
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO web_sessions(sid_hash, csrf, username, server_id, gls1, session_token,"
                " display_name, created_at, last_seen, refreshed_at, password_initial) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (row.sid_hash, row.csrf, row.username, row.server_id, row.gls1, row.session_token,
                 row.display_name, row.created_at, row.last_seen, row.refreshed_at, 1 if row.password_initial else 0))
        return sid, row

    def get(self, sid: str) -> Session | None:
        """按浏览器给的随机串取会话；过期了删掉、回 None。取到了顺手记一次动静。"""
        if not sid:
            return None
        key = hash_sid(sid)
        now = time.time()
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM web_sessions WHERE sid_hash = ?", (key,)).fetchone()
            if r is None:
                return None
            if now - float(r["last_seen"]) > self.idle_s or now - float(r["created_at"]) > self.absolute_s:
                conn.execute("DELETE FROM web_sessions WHERE sid_hash = ?", (key,))
                return None
            conn.execute("UPDATE web_sessions SET last_seen = ? WHERE sid_hash = ?", (now, key))
        data = dict(r)
        data["last_seen"] = now
        data["password_initial"] = bool(data.get("password_initial") or 0)
        return Session(**data)

    def update_token(self, sid_hash: str, *, gls1: str, display_name: str | None = None,
                     refreshed_at: float | None = None, password_initial: bool | None = None) -> None:
        """换过令牌：记新令牌（与姓名、初始密码那一位，给了才改）。"""
        stamp = time.time() if refreshed_at is None else refreshed_at
        with self._conn() as conn:
            if display_name is None:
                conn.execute("UPDATE web_sessions SET gls1 = ?, refreshed_at = ? WHERE sid_hash = ?",
                             (gls1, stamp, sid_hash))
            else:
                conn.execute("UPDATE web_sessions SET gls1 = ?, display_name = ?, refreshed_at = ?"
                             " WHERE sid_hash = ?", (gls1, display_name, stamp, sid_hash))
            if password_initial is not None:
                conn.execute("UPDATE web_sessions SET password_initial = ? WHERE sid_hash = ?",
                             (1 if password_initial else 0, sid_hash))

    def set_password_initial(self, sid_hash: str, on: bool) -> None:
        """本人在网页上改好了密码（2026-11-26）：清掉这个会话上「现在是初始密码」那一位。"""
        with self._conn() as conn:
            conn.execute("UPDATE web_sessions SET password_initial = ? WHERE sid_hash = ?", (1 if on else 0, sid_hash))

    def mark_refreshed(self, sid_hash: str, when: float | None = None) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE web_sessions SET refreshed_at = ? WHERE sid_hash = ?",
                         (time.time() if when is None else when, sid_hash))

    def delete(self, sid_hash: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM web_sessions WHERE sid_hash = ?", (sid_hash,))

    def purge(self) -> int:
        """删掉所有过期的会话，回删了几个。"""
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM web_sessions WHERE ? - last_seen > ? OR ? - created_at > ?",
                               (now, self.idle_s, now, self.absolute_s))
            return int(cur.rowcount or 0)
