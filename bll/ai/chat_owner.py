"""网页版里明言AI 的对话按人分（2026-10-27 网页版第 4 期）。

由来：对话存在公司库的 `chat_sessions` / `chat_turns`，表里没有「谁的」那一列。电脑版一台机器一个人，列全部对话
没毛病（CLAUDE.md「对话会话列表仍不分人」是已知的缺口）；网页版一个进程同时服务一家厂的好几个人，照全部列
就是张三看得见、删得掉李四的对话。给 `chat_sessions` 加一列要先求管理员 ALTER（`erpf_app` 没有 ALTER 权，
往 `_ADDED_COLUMNS` 加列会让所有客户端在补列之前连不上库——2026-09-08 那条），所以**不动库**：
网页版里谁建的对话，编号记在这个人自己的目录里（`<data_root>/web/users/<人>/chat_sessions.json`，按库分开存，
同 `bll/ai/session_files.py`）。

口径（同 `bll/context.py` 那一条判据）：
- `bll.context.current()` 是 None（电脑版恒是这样）= **不筛**：`visible_ids()` 回 None，`allows()` 恒真，`claim` / `forget` 什么都不做；
- 绑了上下文：只认这个人在网页上建的那些对话。电脑版建的对话在网页上看不见（那些对话不知道是谁的），
  网页上建的对话在电脑版上照旧看得见（电脑版本来就列全部）。
- 读坏了当没有（列表空着，不拦对话）；写用临时文件 + 替换，同一个进程里一把锁（同一个人开两个页签同时建对话）。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional

_LOCK = threading.Lock()


def _path() -> Optional[Path]:
    from bll.context import current, user_dir

    if current() is None:
        return None
    return user_dir("chat_sessions.json")


def _db() -> str:
    from bll.store.db_identity import db_key

    return db_key()


def _read(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _ids(raw: dict, db: str) -> set[int]:
    out: set[int] = set()
    for v in raw.get(db) or ():
        if isinstance(v, bool):
            continue
        try:
            out.add(int(v))
        except (TypeError, ValueError):
            continue
    return out


def _write(path: Path, raw: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def visible_ids() -> Optional[set[int]]:
    """这个人看得见的对话编号；没绑上下文回 None（= 不筛）。"""
    path = _path()
    if path is None:
        return None
    return _ids(_read(path), _db())


def allows(session_id) -> bool:
    """这个对话是不是这个人的（没绑上下文恒真）。"""
    ids = visible_ids()
    if ids is None:
        return True
    try:
        return int(session_id) in ids
    except (TypeError, ValueError):
        return False


def _change(session_id, add: bool) -> None:
    path = _path()
    if path is None:
        return
    try:
        sid = int(session_id)
    except (TypeError, ValueError):
        return
    db = _db()
    with _LOCK:
        raw = _read(path)
        ids = _ids(raw, db)
        if add:
            ids.add(sid)
        else:
            ids.discard(sid)
        raw[db] = sorted(ids)
        try:
            _write(path, raw)
        except OSError:
            pass   # 记不下来：这个对话在列表上看不见，库里的记录照旧在；不拦对话


def claim(session_id) -> None:
    """记下「这个对话是这个人的」（网页上建对话时调；没绑上下文什么都不做）。"""
    _change(session_id, True)


def forget(session_id) -> None:
    """删掉对话之后把编号拿掉（没绑上下文什么都不做）。"""
    _change(session_id, False)


def filter_rows(rows: list) -> list:
    """一列带 `id` 的对话行，只留这个人看得见的（没绑上下文原样交回）。"""
    ids = visible_ids()
    if ids is None:
        return rows
    out = []
    for r in rows:
        try:
            if int(r["id"]) in ids:
                out.append(r)
        except (KeyError, TypeError, ValueError):
            continue
    return out
