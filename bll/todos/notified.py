"""服务器上的待办在这台电脑上弹过提醒没有（2026-11-05 三端互通）。纯 bll，零 Qt。

提醒时间存在明言大脑服务器上（三端同一个），「这台电脑上弹过没有」是这台电脑自己的事——手机也是各排各的闹钟。
记在一份小文件里：`<data_root>/cache/todo_notified.json`（网页版绑了请求上下文时按人存：`web/users/<人>/todo_notified.json`），
内容是 `{键: 弹过的那个提醒时间}`。提醒时间改了就不算弹过（到新的那一刻再弹）。

读不出、写不进都不抛：最坏是同一条多弹一次 / 少弹一次，提醒不许把待办本身拖垮。写一律原子（先写临时文件再换名）。
`prune` 时只留眼前清单里还有的键，文件不会越攒越大。

2026-12-08 起按账号分（同 `local_store` 的「按账号分文件」）：`<data_root>/cache/todo_notified/<公司_账号_短哈希>.json`，
没登录 `…/未登录.json`，单机模式照旧 `<data_root>/cache/todo_notified.json`。原先整台电脑一份，`prune` 按这一个人的清单剪，
会把另一个人弹过的记录剪掉、让他的提醒再弹一遍。老的那一份不接（只是「弹过没有」，最坏多弹一次）。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict, Iterable

FILE_NAME = "todo_notified.json"


def _log(msg: str) -> None:
    print(f"[todos.notified] {msg}", file=sys.stderr, flush=True)


#: 按账号分的那一层目录（2026-12-08）
DIR_NAME = "todo_notified"


def path() -> Path:
    """文件在哪。判据只此一处（测试夹具打这里）。"""
    from bll.config import data_root
    from bll.context import current, user_dir
    from bll.todos.local_store import account_file

    if current() is not None:
        return user_dir(FILE_NAME)
    cache = data_root() / "cache"
    return account_file(cache / DIR_NAME, cache / FILE_NAME)


def load() -> Dict[str, str]:
    try:
        raw = path().read_text(encoding="utf-8-sig")
        data = json.loads(raw) if raw.strip() else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _log(f"读不出：{type(exc).__name__}")
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, dict):
        return {}
    return {str(k): str(v) for k, v in items.items() if isinstance(v, str)}


def _save(items: Dict[str, str]) -> None:
    try:
        p = path()
        if not p.parent.is_dir():
            from bll.config import data_root

            if not data_root().is_dir():
                return                       # 数据盘目录本身不在：不替它建（2026-09-11 那条事故）
            p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"version": 1, "items": items}, ensure_ascii=False), encoding="utf-8")
        os.replace(str(tmp), str(p))
    except OSError as exc:
        _log(f"写不进：{type(exc).__name__}")


def mark(pairs: Dict[str, str]) -> None:
    """这几条（键 → 弹过的提醒时间）弹过了。"""
    if not pairs:
        return
    items = load()
    items.update({str(k): str(v) for k, v in pairs.items() if v})
    _save(items)


def prune(alive: Iterable[str]) -> None:
    """只留 `alive` 里还有的键（取回一份完整清单之后调）。"""
    keep = set(alive)
    items = load()
    kept = {k: v for k, v in items.items() if k in keep}
    if len(kept) != len(items):
        _save(kept)
