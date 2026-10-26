"""侧栏角标（2026-10-26 网页版第 1 期），照电脑版 `ui/widgets/sidebar.Sidebar.set_states` + `set_todo_count`。

- **阶段角标**：`bll/workflow/stages.stage_states(conn)`（整个库、与人无关）按 `activity/nav_map.STAGE_TO_NAV` 挂到侧栏项上：
  卡住的那一步最要紧（`blocked`，字是它的角标、没有就写「卡住了」），其次是正在做、带角标的那一步（`normal`）。
  算一次要十来条语句，电脑版是库里一有变动就在后台重算；网页这边按进程记 `STAGE_CACHE_S` 秒（几个人同时开着也只算一份），
  写库的接口写完调 `invalidate_stages()` 作废。连不上库就不挂阶段角标（算不出不等于没卡住，同电脑版不挂），待办照挂。
- **「待办」**：这个人到点了、没做完的条数（首页那一条摆的同一份 `due_open`），`tone=due`；顺带让会后待办按节流取一次
  （同电脑版 `_apply_stage_states` 每次算完阶段都叫 `feed.refresh_meetings()`）。
角标上的字是算出来的数据；为什么卡住不挂悬停（铁律 12）。
"""

from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Depends, Request

from web.server.deps import WebUser, current_user

router = APIRouter()
_LOG = logging.getLogger(__name__)

#: 阶段角标按进程记多久（秒）
STAGE_CACHE_S = 60.0
_LOCK = threading.Lock()
_STAGES: dict = {"at": 0.0, "items": None}


def invalidate_stages() -> None:
    """库里的东西变了（写库的接口写完调）：下一次问角标时重算。"""
    with _LOCK:
        _STAGES["items"] = None


def stage_badges(states) -> dict:
    """阶段状态 → {侧栏项: {"text", "tone"}}（判法照电脑版 `set_states`）。"""
    from activity.nav_map import STAGE_TO_NAV

    per_nav: dict = {}
    for st in states or []:
        nav = STAGE_TO_NAV.get(getattr(st, "key", ""))
        if nav:
            per_nav.setdefault(nav, []).append(st)
    out = {}
    for nav in sorted(set(STAGE_TO_NAV.values())):
        stages = per_nav.get(nav) or []
        blocked = next((s for s in stages if s.state == "blocked"), None)
        active = next((s for s in stages if s.state == "active" and s.badge), None)
        if blocked is not None:
            out[nav] = {"text": blocked.badge or "卡住了", "tone": "blocked"}
        elif active is not None:
            out[nav] = {"text": active.badge, "tone": "normal"}
    return out


def _cached_stage_badges() -> dict:
    now = time.monotonic()
    with _LOCK:
        if _STAGES["items"] is not None and now - _STAGES["at"] < STAGE_CACHE_S:
            return dict(_STAGES["items"])
    from bll.store import db
    from bll.workflow.stages import stage_states

    try:
        conn = db.connect()
    except OSError:
        return {}
    try:
        items = stage_badges(stage_states(conn))
    except Exception:  # noqa: BLE001 - 角标算不出不拦外壳，原因进日志
        _LOG.exception("网页版算阶段角标出错")
        return {}
    finally:
        conn.close()
    with _LOCK:
        _STAGES["at"], _STAGES["items"] = now, items
    return dict(items)


@router.get("/badges")
def badges(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from web.server.routers import todos

    items = _cached_stage_badges()
    n = todos.home_count(request, user)
    if n > 0:
        items["todos"] = {"text": str(n), "tone": "due"}
    return {"items": items}
