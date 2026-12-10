"""订单助手的开关与「今天自动开过没有」（2026-12-09）。

- `AUTO`：测试 / 自检 / 截图关（conftest 会话级、`main._isolate_db_for_selftest`），关着时绝不自动打开 AI 栏；
- `enabled()`：`ai_routing.yaml` 的 `agent.order_assist`，没写、读不出都算开，只认写明了关的（同 `agent.env_note`）；
- `auto_open()`：ui.yaml 的 `order_assist.auto_open`（设置页「模型」那一组「订单助手」那一格，这台电脑），代码缺省开；
- 「每人每单每天最多自动打开一次」记在本机 `<data_root>/cache/order_assist_seen.json`，按账号分
  （判法同 `bll/todos/local_store.account`：单机 / 没登录 / 各账号各一份），只留最近 `KEEP_DAYS` 天。
永不抛：读写不了就当今天没开过（最多多弹一次，不拦活）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

_log = logging.getLogger(__name__)

AUTO = True
#: ui.yaml 那一段的缺省（模板 `config/ui.example.yaml` 同值，用例钉着）
UI_DEFAULT = {"auto_open": True}
#: 「今天开过」只留几天
KEEP_DAYS = 7
SEEN_FILE = "order_assist_seen.json"


def _off(value) -> bool:
    return value is False or str(value).strip().lower() in ("false", "no", "off", "0", "关")


def enabled() -> bool:
    try:
        from bll.config import load_ai_routing_config

        agent = (load_ai_routing_config() or {}).get("agent") or {}
    except Exception:  # noqa: BLE001
        return True
    if not isinstance(agent, dict):
        return True
    return not _off(agent.get("order_assist", True))


def auto_open() -> bool:
    try:
        from bll.config import load_ui_config

        got = (load_ui_config() or {}).get("order_assist") or {}
    except Exception:  # noqa: BLE001
        return bool(UI_DEFAULT["auto_open"])
    if not isinstance(got, dict):
        return bool(UI_DEFAULT["auto_open"])
    return not _off(got.get("auto_open", UI_DEFAULT["auto_open"]))


def save_auto_open(on: bool) -> None:
    from bll.config import update_ui_config

    update_ui_config(order_assist={"auto_open": bool(on)})


def _seen_path() -> Path:
    from bll.config import data_path

    return data_path("cache", SEEN_FILE)


def _who() -> str:
    from bll.todos.local_store import account

    kind, name, sid = account()
    return f"{kind}:{sid}:{name}"


def _today() -> str:
    from bll import clock

    return clock.today_str()


def _read() -> dict:
    try:
        got = json.loads(_seen_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def seen_today(order_id) -> bool:
    """这个人今天已经自动给这一单打开过 AI 栏了吗。"""
    try:
        day = (_read().get(_who()) or {}).get(str(int(order_id)))
    except (TypeError, ValueError):
        return False
    return day == _today()


def mark_seen(order_id) -> None:
    """记下今天自动给这一单开过（写不了就算了）。"""
    try:
        oid = str(int(order_id))
    except (TypeError, ValueError):
        return
    from datetime import date, timedelta

    data = _read()
    mine = data.get(_who()) if isinstance(data.get(_who()), dict) else {}
    today = _today()
    try:
        floor = (date.fromisoformat(today) - timedelta(days=KEEP_DAYS)).isoformat()
    except ValueError:
        floor = ""
    mine = {k: v for k, v in mine.items() if isinstance(v, str) and v >= floor}
    mine[oid] = today
    data[_who()] = mine
    path = _seen_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        _log.exception("订单助手记「今天开过」出错")
