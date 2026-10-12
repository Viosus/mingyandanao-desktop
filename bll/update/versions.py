"""版本号怎么比（2026-10-11 自动更新）。

`"0.16.0"` 比 `"0.15.1"` 新、`"1.0"` 比 `"0.16.0"` 新、`"0.15.1"` 不比自己新；缺的位补 0、不是数字的段当 0，永不抛。
**严格大于才算新**：服务器上的版本比本机低或相等一律不更新（发错了、回滚了都不会把客户端往旧版带）。
与 `tools/publish_release._version_key` 不合并：那边给清理旧包排序用，口径不一样。
"""

from __future__ import annotations

import re

_NUM = re.compile(r"\d+")


def parse(text) -> tuple:
    """`"0.16.0" -> (0, 16, 0)`；`"1.0" -> (1, 0)`；非数字段当 0；空串 `(0,)`。"""
    parts = []
    for seg in str(text or "").strip().split("."):
        got = _NUM.match(seg.strip())
        parts.append(int(got.group(0)) if got else 0)
    return tuple(parts) if parts else (0,)


def _pad(a: tuple, b: tuple) -> tuple:
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)), b + (0,) * (n - len(b))


def is_newer(remote, local) -> bool:
    """`remote` 比 `local` 新（严格大于）。"""
    a, b = _pad(parse(remote), parse(local))
    return a > b
