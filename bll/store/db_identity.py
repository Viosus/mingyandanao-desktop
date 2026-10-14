"""「现在连的是哪个库」的一个短名（2026-10-14 从 activity/inbox_board.db_key 挪来，判据只此一份）。

本机缓存里按库分开存的东西都用它当键：收件箱卡片状态（两个库的订单 id 会撞号）、明言AI 每个对话里放过哪些文件
（`bll/ai/session_files.py`，两个库的对话编号也会撞）。只拿库的配置算摘要，**不含口令**。
"""

from __future__ import annotations

import hashlib
import json


def db_key() -> str:
    """连的是哪个库：配置摘要的前 16 位。认不出就用一个固定名（最坏是换库后先挂一会儿旧状态）。"""
    try:
        from bll.config import load_db_config
        from bll.store import db

        cfg = dict(load_db_config() or {})
        if str(cfg.get("engine") or "") != "mysql":
            cfg = {"engine": "sqlite", "path": str(db.default_db_path())}
        safe = {k: v for k, v in cfg.items() if not any(w in str(k).lower() for w in ("pass", "secret", "key"))}
        return hashlib.sha1(json.dumps(safe, ensure_ascii=False, sort_keys=True, default=str)
                            .encode("utf-8")).hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return "default"
