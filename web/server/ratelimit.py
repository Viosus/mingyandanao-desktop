"""登录限速（2026-10-26 网页版第 0 期）：同一个地址、同一个账号，在 `login_window_s` 秒里最多试 `login_max_attempts` 次。

只在内存里记（一家厂一个进程）；登录成功就把这一对清掉。挡的是对着公网登录口一遍遍试口令。
"""

from __future__ import annotations

import threading
import time
from collections import deque

TOO_MANY = "登录试得太频繁了。"


class LoginLimiter:
    def __init__(self, *, window_s: float, max_attempts: int) -> None:
        self.window_s = float(window_s)
        self.max_attempts = int(max_attempts)
        self._seen: dict[tuple[str, str], deque] = {}
        self._lock = threading.Lock()

    def allow(self, addr: str, username: str) -> bool:
        """这一次能不能试；能就记一次。"""
        key = (str(addr or ""), str(username or "").strip().lower())
        now = time.time()
        with self._lock:
            q = self._seen.setdefault(key, deque())
            while q and now - q[0] > self.window_s:
                q.popleft()
            if len(q) >= self.max_attempts:
                return False
            q.append(now)
            return True

    def clear(self, addr: str, username: str) -> None:
        key = (str(addr or ""), str(username or "").strip().lower())
        with self._lock:
            self._seen.pop(key, None)
