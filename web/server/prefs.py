"""按人存的偏好（2026-10-26 网页版第 0 期起；2026-11-01 从 `routers/account.py` 挪出来）：
`<data_root>/web/users/<人>/prefs.json` 一份，好几样东西各占几格：

- 外观（`routers/account.py`）：`theme`、`font_scale`、`font_family`（2026-11-05，空串 = 跟随系统）；
- 首页「你还可以」那一排（`routers/home.py`，2026-11-01）：`quick_actions`（摆的那几张，按先后）、
  `quick_actions_hidden`（这个人关掉的那几张）——同电脑版 ui.yaml 的 `home.quick_actions` / `home.quick_actions_hidden`，
  判据在 `bll/widgets/quick_actions.py`；没存过就照本厂 ui.yaml（`activity/home_actions.home_setting`）。

写的时候**只改给的那几格、别的照原样留着**（原先外观那一处整份重写，存一次主题就把别的格子冲掉了）；
先写同目录的临时文件再换成正式名字。同一个进程里两个请求同时写，按一把锁排队。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from bll import context

FILE_NAME = "prefs.json"
_LOCK = threading.Lock()


def path() -> Path:
    return context.user_dir(FILE_NAME)


def read() -> dict:
    """这个人那一份（原样，没收拾过）；没有、读不出、不是一个对象都当空的。"""
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def update(changes: dict) -> dict:
    """只改 `changes` 里那几格（值是 None 的那一格拿掉），别的照原样；交回写下去的那一份。"""
    with _LOCK:
        data = read()
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
        return data
