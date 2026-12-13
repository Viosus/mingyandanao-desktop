"""订单助手的开关与「今天自动开过没有」（2026-12-09）。

- `AUTO`：测试 / 自检 / 截图关（conftest 会话级、`main._isolate_db_for_selftest`），关着时绝不自动打开 AI 栏；
- `enabled()`：`ai_routing.yaml` 的 `agent.order_assist`，没写、读不出都算开，只认写明了关的（同 `agent.env_note`）；
- `auto_open()`：ui.yaml 的 `order_assist.auto_open`（设置页「模型」那一组「订单助手」那一格，这台电脑），代码缺省开；
- 「每人每单每天最多自动打开一次」记在本机 `<data_root>/cache/order_assist_seen.json`，按账号分
  （判法同 `bll/todos/local_store.account`：单机 / 没登录 / 各账号各一份），只留最近 `KEEP_DAYS` 天。
- 2026-12-12 用户第 2 条「出现新的冲突时明言助手要自己弹出来」：那一份从「单 → 日子」改成「单 → {日子, 见过的冲突}」
  （`conflicts` 是 `flow.conflict_marks` 的那几个记号：项的键 + 几份资料各写的什么）。今天开过了、而又冒出一个没见过的冲突，
  照样自动打开一次（`should_auto_open`），新冒出来的那几题排到最前面（`new_conflicts`）。老格式（只记了日子）照读，
  当那一天的冲突都见过——升级那天不为老冲突多弹一次。
- 2026-12-12 复核：卡片摆在人眼前（AI 栏本来就开着）也记一笔「摆过」与那一刻的冲突（`mark_seen(opened=False)`：只记 `shown`
  那一天与冲突，不改「自动开过」的那一天）——不记的话 AI 栏一直开着、这一单头一回摆出来时没有冲突，这一单永远没有记录，
  之后放进一份写着别的说法的文件、冲突冒出来也排不到最前面（`has_record` 是假的）。
- `usable()`：这个人用不用得了订单助手（不是外协人员、`enabled()`、岗位用得了明言AI 与「订单助手」）。卡片、自动打开、
  模式切换里的「订单助手」同一个判据（`bll/ai/work_modes`、`activity/order_assist_controller.py`）。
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


def usable() -> bool:
    """这个人用不用得了订单助手：不是外协人员（外协没有明言AI）、`agent.order_assist` 没关、岗位用得了明言AI 与「订单助手」。
    判不出来按用不了（卡片不摆、不自动打开——少一样提示比弹一个用不了的窗好）。"""
    try:
        from bll.auth import features, limits

        if limits.is_outsourcer():
            return False
        return enabled() and features.allowed("chat") and features.allowed("chat.assist")
    except Exception:  # noqa: BLE001
        return False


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


def _last(value) -> str:
    """这一条最近一次记的日子（自动开过的那一天与摆过的那一天取晚的）：只留最近 `KEEP_DAYS` 天按它算。"""
    day, _marks = _entry(value)
    shown = str(value.get("shown") or "") if isinstance(value, dict) else ""
    return max(day, shown)


def _entry(value) -> tuple[str, set | None]:
    """记下的一条 → (日子, 见过的冲突)。老格式只记了日子：见过的冲突是 None（那一天的都算见过）。"""
    if isinstance(value, str):
        return value, None
    if isinstance(value, dict):
        marks = value.get("conflicts")
        return str(value.get("day") or ""), ({str(x) for x in marks} if isinstance(marks, (list, tuple)) else set())
    return "", set()


def _mine(order_id) -> tuple[str, set | None]:
    try:
        return _entry((_read().get(_who()) or {}).get(str(int(order_id))))
    except (TypeError, ValueError, AttributeError):
        return "", set()


def has_record(order_id) -> bool:
    """这个人给这一单记过「开过 / 摆过」没有（最近 `KEEP_DAYS` 天里）。第一次摆这一单时冲突都算「新的」，
    但没有「冒出来」可言——新冒出来的冲突排到最前面只在记过之后才算（调用方判）。"""
    try:
        raw = (_read().get(_who()) or {}).get(str(int(order_id)))
    except (TypeError, ValueError, AttributeError):
        return False
    return bool(_last(raw))


def seen_today(order_id) -> bool:
    """这个人今天已经自动给这一单打开过 AI 栏了吗。"""
    day, _marks = _mine(order_id)
    return day == _today()


def new_conflicts(order_id, marks) -> set:
    """`marks`（这一单此刻的冲突记号）里哪几个没见过。老格式（只记了日子）当都见过。"""
    marks = {str(m) for m in (marks or ()) if str(m or "")}
    if not marks:
        return set()
    _day, seen = _mine(order_id)
    if seen is None:
        return set()
    return marks - seen


def should_auto_open(order_id, marks=()) -> bool:
    """该不该自动打开 AI 栏（别的条件——设置、对话闲着、窗口在前面——调用方判）：今天还没给这一单开过，
    或者冒出了没见过的冲突（2026-12-12）。"""
    return not seen_today(order_id) or bool(new_conflicts(order_id, marks))


def mark_seen(order_id, conflicts=(), *, opened: bool = True) -> None:
    """记下今天给这一单自动开过 / 摆过，连同这一次见过的冲突（并进原来那几个）。写不了就算了。
    `opened`：这一下是自动打开了 AI 栏（记成今天开过，「每人每单每天最多自动打开一次」按它算）；False = 只是卡片摆在人眼前
    （AI 栏本来就开着），只记「摆过」那一天与冲突，不改开过的那一天。"""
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
    kept = {}
    for k, v in mine.items():
        last = _last(v)
        if last and last >= floor:
            kept[k] = v
    old_day, old_marks = _entry(kept.get(oid))
    marks = set(old_marks or ()) | {str(m) for m in (conflicts or ()) if str(m or "")}
    kept[oid] = {"day": today if opened else old_day, "shown": today, "conflicts": sorted(marks)}
    data[_who()] = kept
    path = _seen_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        _log.exception("订单助手记「今天开过」出错")
