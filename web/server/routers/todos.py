"""待办（2026-10-26 网页版第 1 期），照电脑版 `activity/todos_activity.py` + `activity/todo_feed.py`。

两个来源，合成顺序与分组只认 bll（`bll/todos/model.aggregate` / `group_of` / `due_open`）：
- **手写的**：`bll/todos/local_store`，网页版按人存（`<data_root>/web/users/<人>/todos.json`，Phase 0 那个钩子）。
  它把「上一次怎么样」放在模块级的 `last_note()` 里——几个人同时操作会串，所以每次「操作 + 读那一句」拿同一把锁；
- **会后的**：明言大脑服务器上每家客户的 `todos_open`（`bll/todos/meeting_todos.collect_open_todos`，最多 `todos.max_customers` 家、
  一家一个请求），按人缓存在进程内存里。节流照电脑版 todo_feed：成功之后 `todos.refresh_minutes` 分钟内不再取、失败之后 60 秒内不再撞；
  换了账号（会话指纹变了）清空重取；取没成照旧摆上一回那份、说一句原因。取是后台任务（几十个请求），列表接口回它的任务号，前端跟着等。
勾会后待办走 `set_card`，没成说「待办没改成：原因」，以服务器回的为准。话照电脑版逐字。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from web.server.deps import WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「待办」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句
router = APIRouter(dependencies=[Depends(require_feature("todos"))])

_STORE_LOCK = threading.Lock()
_FAIL_BACKOFF_S = 60
FETCHING_TEXT = "正在取会后待办"


@dataclass
class MeetingCache:
    fingerprint: str = ""
    items: list = field(default_factory=list)
    note: str = ""
    ok_at: float = 0.0
    fail_at: float = 0.0
    job_id: str = ""
    progress: str = ""


_CACHES: dict[str, MeetingCache] = {}
_CACHE_LOCK = threading.Lock()


class AddBody(BaseModel):
    title: str = ""
    remind_at: str = ""


class EditBody(BaseModel):
    title: Optional[str] = None
    remind_at: Optional[str] = None
    done: Optional[bool] = None


class KeysBody(BaseModel):
    keys: list[str] = []


def _cache(user: WebUser) -> MeetingCache:
    with _CACHE_LOCK:
        return _CACHES.setdefault(user.key, MeetingCache())


def _store(fn, *args, **kwargs):
    """手写待办的一次操作 + 那一句说明，拿同一把锁（`last_note` 是模块级的）。"""
    from bll.todos import local_store

    with _STORE_LOCK:
        result = fn(*args, **kwargs)
        return result, local_store.last_note()


def _item_json(item, now) -> dict:
    from bll.todos.model import group_of, is_due, kind_zh

    target = None
    if item.target:
        page, params = item.target
        target = {"page": page, "params": dict(params or {})}
    return {"key": item.key, "kind": item.kind, "kind_zh": kind_zh(item.kind), "title": item.title,
            "detail": item.detail, "done": bool(item.done), "remind_at": item.remind_at, "when": item.when,
            "created_at": item.created_at, "notified": bool(item.notified), "target": target,
            "group": group_of(item, now), "due": (not item.done) and is_due(item, now),
            # 勾得掉吗（会后与手写，`TodoItem.can_toggle`；首页待办栏照它摆不摆勾选框，同电脑版 _TodoRow）
            "can_toggle": bool(item.can_toggle())}


def _maybe_fetch(request: Request, user: WebUser, cache: MeetingCache, *, force: bool) -> None:
    """该取会后待办就起一件后台任务（节流、换账号清空、在取就不再起）。"""
    from bll.brain.errors import BrainError
    from bll.brain.session import fingerprint
    from bll.brain.settings import load_settings
    from web.server import brain

    state = request.app.state.brain
    fp = fingerprint()
    if fp != cache.fingerprint:
        cache.fingerprint, cache.items, cache.note = fp, [], ""
        cache.ok_at = cache.fail_at = 0.0
        cache.job_id = ""
    if cache.job_id:
        job = state.jobs.get(cache.job_id, user.key)
        if job is not None and job.state not in ("done", "error", "stopped"):
            return
        cache.job_id = ""
    now = time.monotonic()
    settings = load_settings()
    if not force:
        if cache.ok_at and now - cache.ok_at < settings.todo_refresh_minutes * 60:
            return
        if cache.fail_at and now - cache.fail_at < _FAIL_BACKOFF_S:
            return
    try:
        client = brain.client(state)
    except BrainError as exc:
        cache.note = f"会后待办没取：{exc.message}"
        cache.fail_at = now
        return

    def work(job):
        from bll.todos.meeting_todos import collect_open_todos

        def progress(done, total):
            cache.progress = f"{FETCHING_TEXT}（{done}/{total} 个客户）"
            job.progress(done=done, total=total, text=cache.progress)

        try:
            items, note = collect_open_todos(client, max_customers=settings.todo_max_customers,
                                             cancel=job.should_stop, progress=progress)
        except BrainError as exc:
            if fp == cache.fingerprint:
                cache.note = f"会后待办没取到：{exc.message}"
                cache.fail_at = time.monotonic()
            return {"ok": False}
        finally:
            cache.progress = ""
            client.close()
        if fp == cache.fingerprint:
            cache.items, cache.note, cache.ok_at = items, note, time.monotonic()
        return {"ok": True}

    cache.job_id = state.jobs.submit(user.key, "meeting_todos", work).id


def _payload(request: Request, user: WebUser, *, result: str = "", force: bool = False, fetch: bool = True) -> dict:
    from bll import clock
    from bll.todos import local_store
    from bll.todos.model import GROUPS, aggregate, due_open, open_count

    cache = _cache(user)
    if fetch:
        _maybe_fetch(request, user, cache, force=force)
    manual, store_note = _store(local_store.load)
    items = aggregate(manual, list(cache.items))
    now = clock.now()
    notes = [cache.progress or (FETCHING_TEXT if cache.job_id else cache.note), store_note]
    return {
        "groups": [{"key": k, "name": n} for k, n in GROUPS],
        "items": [_item_json(t, now) for t in items],
        "home": [t.key for t in due_open(items, now)],
        "open_count": open_count(items),
        "note": "　".join(n for n in notes if n),
        "meeting_job": cache.job_id,
        "result": result,
        "now": now.strftime("%Y-%m-%d %H:%M"),
    }


def home_count(request: Request, user: WebUser) -> int:
    """侧栏「待办」角标：到点了、没做完的条数（首页那一条同一份 `due_open`）；顺带按节流取一次会后待办。"""
    from bll import clock
    from bll.todos import local_store
    from bll.todos.model import aggregate, due_open

    cache = _cache(user)
    _maybe_fetch(request, user, cache, force=False)
    manual, _note = _store(local_store.load)
    return len(due_open(aggregate(manual, list(cache.items)), clock.now()))


@router.get("/todos")
def list_todos(request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _payload(request, user)


@router.post("/todos/refresh")
def refresh(request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _payload(request, user, force=True)


@router.post("/todos")
def add(body: AddBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store

    try:
        item, note = _store(local_store.add, body.title, body.remind_at or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if note:
        raise HTTPException(status_code=500, detail=note)
    said = f"记下了，{item.remind_at} 提醒。" if item.remind_at else "记下了。"
    return _payload(request, user, result=said, fetch=False)


def _manual_item(key: str):
    from bll.todos import local_store

    items, _note = _store(local_store.load)
    return next((t for t in items if t.key == key), None)


@router.put("/todos/{key}")
def edit(key: str, body: EditBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store
    from bll.todos.model import KIND_MEETING

    if key.startswith(KIND_MEETING + ":"):
        return _toggle_meeting(request, user, key, bool(body.done))
    item = _manual_item(key)
    if item is None:
        raise HTTPException(status_code=404, detail="这条待办没有了。")
    if body.done is not None and body.title is None and body.remind_at is None:
        ok, _note = _store(local_store.set_done, key, bool(body.done))
        if not ok:
            raise HTTPException(status_code=500, detail="这条待办的勾没记住。")
        return _payload(request, user, fetch=False)
    try:
        ok, _note = _store(local_store.update, key, title=body.title, remind_at=body.remind_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=500, detail="这条待办没改成。")
    fresh = _manual_item(key)
    remind = fresh.remind_at if fresh is not None else ""
    return _payload(request, user, result=f"改好了，{remind} 提醒。" if remind else "改好了，不提醒。", fetch=False)


def _toggle_meeting(request: Request, user: WebUser, key: str, done: bool) -> dict:
    from bll.brain.errors import BrainError
    from web.server import brain

    cache = _cache(user)
    try:
        _kind, mid, card_id = key.split(":", 2)
        mid_i, card_i = int(mid), int(card_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="认不出这条会后待办。") from exc
    try:
        client = brain.client(request.app.state.brain)
        try:
            card = client.set_card(mid_i, card_i, resolved=done)
        finally:
            client.close()
    except BrainError as exc:
        return _payload(request, user, result=f"待办没改成：{exc.message}", fetch=False)
    resolved = bool(getattr(card, "resolved", done))
    for item in cache.items:
        if item.key == key:
            item.done = resolved
    return _payload(request, user, fetch=False)


@router.delete("/todos/{key}")
def delete(key: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store

    item = _manual_item(key)
    if item is None:
        raise HTTPException(status_code=404, detail="这条待办没有了。")
    ok, _note = _store(local_store.remove, key)
    if not ok:
        raise HTTPException(status_code=500, detail="这条待办没删掉。")
    return _payload(request, user, result=f"删掉了「{item.title}」。", fetch=False)


@router.post("/todos/clear_done")
def clear_done(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store

    n, _note = _store(local_store.clear_done)
    return _payload(request, user, result=f"清掉了 {n} 条做完的。" if n else "没有做完的手写待办。", fetch=False)


@router.get("/todos/due")
def due(user: WebUser = Depends(current_user)) -> dict:
    """到点了还没弹过提醒的手写待办（前端每分钟问一次；弹了就回 notified）。"""
    from bll import clock
    from bll.todos import local_store
    from bll.todos.model import due_unnotified, next_remind

    manual, _note = _store(local_store.load)
    now = clock.now()
    upcoming = next_remind(manual, now)
    return {"items": [_item_json(t, now) for t in due_unnotified(manual, now)],
            "next": upcoming.strftime("%Y-%m-%d %H:%M") if upcoming else "",
            "now": now.strftime("%Y-%m-%d %H:%M:%S")}


@router.post("/todos/notified")
def notified(body: KeysBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store

    n, _note = _store(local_store.mark_notified, list(body.keys))
    return {"ok": True, "count": n}


@router.post("/todos/snooze")
def snooze(body: KeysBody, user: WebUser = Depends(current_user)) -> dict:
    from bll import clock
    from bll.config import load_ui_config
    from bll.todos import local_store
    from bll.todos.model import snoozed

    raw = (load_ui_config().get("todos") or {}).get("snooze_minutes", 10)
    try:
        minutes = min(max(int(raw), 1), 1440)
    except (TypeError, ValueError):
        minutes = 10
    when = snoozed(clock.now(), minutes)
    n, _note = _store(local_store.snooze, list(body.keys), when)
    return {"ok": True, "count": n, "remind_at": when}
