"""卡片状态片的本机缓存（2026-09-28）：打开资源页时卡片立刻有状态，不必等后台重算完。

存在 `<data_root>/cache/inbox/orders.json`（目录与 `facts_store.cache_dir()` 同一个，测试里一起被隔离）。
**只是缓存**：每一条带着算它时的指纹，后台按指纹比，变了就重算、覆盖；删掉整个文件只是卡片要多等几秒。
按「连的是哪个库」分开存——两个库里的订单 id 会撞号，混在一起卡片上就挂着另一个库那一单的「缺 3 项」。
"""

from __future__ import annotations

import json
import sys

from bll.inbox import facts_store

FILE_NAME = "orders.json"


def _path():
    return facts_store.cache_dir() / FILE_NAME


def load(db_key: str) -> dict[int, dict]:
    """这个库的那一份：{订单 id: {"fp", "chip", "level", "tooltip"}}。读不出返回 {}。"""
    try:
        path = _path()
        if not path.is_file():
            return {}
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    part = got.get(str(db_key)) if isinstance(got, dict) else None
    out: dict[int, dict] = {}
    if not isinstance(part, dict):
        return out                                  # 手改坏了 / 老格式：当没有，别崩
    for k, v in part.items():
        try:
            out[int(k)] = dict(v)
        except (TypeError, ValueError):
            continue
    return out


def save(db_key: str, states: dict[int, dict]) -> None:
    """整份换掉这个库的那一份（别的库的不动）。写不下去就算了——缓存绝不能成为故障点。"""
    try:
        path = _path()
        try:
            whole = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            whole = {}
        if not isinstance(whole, dict):
            whole = {}
        whole[str(db_key)] = {str(k): v for k, v in states.items()}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(whole, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        print(f"[inbox] 卡片状态缓存没写成：{exc!r}", file=sys.stderr, flush=True)
