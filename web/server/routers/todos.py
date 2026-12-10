"""待办（2026-10-26 网页版第 1 期；2026-11-05 三端互通），照电脑版 `activity/todo_feed.py`。

2026-11-05 用户：「网页版和客户端和手机版的待办事项/提醒没有互通」，拍板「服务器加个人待办」。从此三端同一张清单，
存在明言大脑服务器上，判据只认 bll（`bll/todos/server_todos` / `model`）：
- **服务器上的**：一次 `GET /api/todos` 取本人全部待办（记录上的「会后」与个人待办），按人缓存在进程内存里；节流照电脑版
  （成功之后 `todos.sync_minutes` 分钟内不再取、失败之后 60 秒内不再撞），换了账号（会话指纹变了）清空重取；取是后台任务，
  列表接口回它的任务号（`meeting_job`，名字是老的），前端跟着等。加、改、勾、删、改提醒都直接写服务器、以服务器回的为准，
  没成说「待办没改成：原因」；写之前发出去的那一趟取作废（`TodoCache.gen`），下一次列表接口再取；
- **网页版这边存着的**（`bll/todos/local_store`，`<data_root>/web/users/<人>/todos.json`）：原来的手写待办、在线时加不上
  （服务器还不认个人待办、连不上）的那几条。每次取之前先搬上去（`server_todos.push_local`），搬成了的从文件里删；
  `last_note()` 是模块级的，几个人同时操作会串，所以每次「操作 + 读那一句」拿同一把锁；
- 弹过提醒没有：本机的照旧记在文件里，服务器上的记在 `bll/todos/notified.py`（按人存）；
- `/todos/due` 顺带按节流对一次，`next` 最晚是「现在 + `todos.sync_minutes`」——手机上记的、改的提醒几分钟内在网页上弹。
话照电脑版逐字（「这台电脑上」换成「网页版里」）。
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
#: 取服务器上的待办时那一句（照电脑版 `activity/todo_feed.FETCHING_TEXT`）
FETCHING_TEXT = "正在跟明言大脑服务器对待办"
#: 服务器还不认个人待办之后，隔多久才再试着往上传（秒；同电脑版）
_UNSUPPORTED_RETRY_S = 30 * 60


@dataclass
class TodoCache:
    fingerprint: Optional[str] = None
    #: 服务器上的待办（`server_todos.fetch` 交回的 TodoItem）
    items: list = field(default_factory=list)
    note: str = ""
    #: 刚做的那一下之外的结果（搬上去了几条这类），下一次写清掉（同电脑版 `_said`）
    said: str = ""
    ok_at: float = 0.0
    fail_at: float = 0.0
    job_id: str = ""
    #: 每写一次加一：写之前发出去的那一趟取，交回来的是改之前的样子，不要（下一次列表接口再取）
    gen: int = 0
    #: 服务器认不认个人待办：None = 还不知道；False 时 `unsupported_at` 记下是什么时候知道的
    personal_ok: Optional[bool] = None
    unsupported_at: float = 0.0
    lock: threading.RLock = field(default_factory=threading.RLock)


_CACHES: dict[str, TodoCache] = {}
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


def _cache(user: WebUser) -> TodoCache:
    with _CACHE_LOCK:
        return _CACHES.setdefault(user.key, TodoCache())


def _store(fn, *args, **kwargs):
    """网页版这边存着的那几条的一次操作 + 那一句说明，拿同一把锁（`last_note` 是模块级的）。"""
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
            "can_toggle": bool(item.can_toggle()),
            # 能改内容、能删吗 / 能设提醒吗（2026-11-05 三端互通：AI 提的只能勾、设提醒，同电脑版 `can_edit` / `can_remind`）
            "can_edit": bool(item.can_edit()), "can_remind": bool(item.can_remind())}


def _sync_identity(cache: TodoCache) -> None:
    """换了账号（会话指纹变了）就把上一个人的清掉、节流归零（同电脑版 `_account_changed`）。"""
    from bll.brain.session import fingerprint

    fp = str(fingerprint() or "")
    with cache.lock:
        if fp == cache.fingerprint:
            return
        cache.fingerprint = fp
        cache.items, cache.note, cache.said = [], "", ""
        cache.ok_at = cache.fail_at = cache.unsupported_at = 0.0
        cache.personal_ok = None
        cache.job_id = ""
        cache.gen += 1


def _may_push(cache: TodoCache) -> bool:
    if cache.personal_ok is not False:
        return True
    return time.monotonic() - cache.unsupported_at >= _UNSUPPORTED_RETRY_S


def _job_running(state, user: WebUser, cache: TodoCache) -> bool:
    if not cache.job_id:
        return False
    job = state.jobs.get(cache.job_id, user.key)
    if job is not None and job.state not in ("done", "error", "stopped"):
        return True
    cache.job_id = ""
    return False


def _maybe_fetch(request: Request, user: WebUser, cache: TodoCache, *, force: bool) -> None:
    """该跟服务器对待办了就起一件后台任务：先把网页版这边存着的搬上去，再取全部（节流、换账号清空、在取就不再起）。"""
    from bll.brain.errors import BrainError
    from bll.brain.settings import load_settings
    from bll.todos import local_store, notified, server_todos
    from web.server import brain

    state = request.app.state.brain
    _sync_identity(cache)
    if _job_running(state, user, cache):
        return
    now = time.monotonic()
    settings = load_settings()
    if not force:
        if cache.ok_at and now - cache.ok_at < float(settings.todo_sync_minutes) * 60:
            return
        if cache.fail_at and now - cache.fail_at < _FAIL_BACKOFF_S:
            return
    try:
        client = brain.client(state)
    except BrainError as exc:
        cache.note = f"服务器上的待办没取：{exc.message}"
        cache.fail_at = now
        return
    fp = cache.fingerprint
    gen = cache.gen
    push = _may_push(cache)
    done_limit = int(settings.todo_done_limit)

    def failed(exc) -> None:
        with cache.lock:
            if fp == cache.fingerprint:
                cache.note = f"服务器上的待办没取到：{exc.message}"
                cache.fail_at = time.monotonic()

    def apply_pushed(pushed) -> None:
        """搬上去了的从文件里删（同电脑版 `_apply_pushed`）；服务器还不认个人待办就记下、半小时内不再试。"""
        if pushed.unsupported:
            with cache.lock:
                cache.personal_ok, cache.unsupported_at = False, time.monotonic()
            return
        if pushed.moved:
            _store(local_store.remove_many, set(pushed.moved))
            notified.mark(pushed.notified)
            with cache.lock:
                cache.personal_ok = True
        said = pushed.said().replace("原来存在这里的", "原来存在网页版里的").replace("这台电脑上", "网页版里")
        if said:
            with cache.lock:
                cache.said = said

    def work(job):
        try:
            if push:
                outbox, _note = _store(local_store.load)
                if outbox:
                    try:
                        pushed = server_todos.push_local(client, outbox, cancel=job.should_stop)
                    except BrainError as exc:
                        failed(exc)
                        return {"ok": False}
                    apply_pushed(pushed)
            try:
                got = server_todos.fetch(client, done_limit=done_limit, notified=notified.load(),
                                         cancel=job.should_stop)
            except BrainError as exc:
                failed(exc)
                return {"ok": False}
        finally:
            client.close()
        with cache.lock:
            if fp != cache.fingerprint:
                return {"ok": False}
            if gen != cache.gen:
                cache.ok_at = 0.0                 # 取的途中写过：这一份是写之前的样子，下一次列表接口再取
                return {"ok": False}
            cache.items, cache.note = got, ""
            cache.ok_at, cache.fail_at = time.monotonic(), 0.0
            if any(t.kind == "manual" for t in got):
                cache.personal_ok = True
        notified.prune(t.key for t in got)
        return {"ok": True}

    cache.job_id = state.jobs.submit(user.key, "todos_sync", work).id


def _all_items(cache: TodoCache):
    """网页版这边存着的 + 服务器上的，照电脑版 `TodoFeed.items` 合成一份。"""
    from bll.todos import local_store
    from bll.todos.model import KIND_MANUAL, aggregate

    local, store_note = _store(local_store.load)
    with cache.lock:
        remote = list(cache.items)
    mine = [t for t in remote if t.kind == KIND_MANUAL]
    meetings = [t for t in remote if t.kind != KIND_MANUAL]
    return aggregate(local + mine, meetings), store_note


def _payload(request: Request, user: WebUser, *, result: str = "", force: bool = False, fetch: bool = True) -> dict:
    from bll import clock
    from bll.todos.model import GROUPS, due_open, open_count

    cache = _cache(user)
    if fetch:
        _maybe_fetch(request, user, cache, force=force)
    items, store_note = _all_items(cache)
    now = clock.now()
    running = _job_running(request.app.state.brain, user, cache)
    notes = [FETCHING_TEXT if running else cache.note, cache.said, store_note]
    return {
        "groups": [{"key": k, "name": n} for k, n in GROUPS],
        "items": [_item_json(t, now) for t in items],
        "home": [t.key for t in due_open(items, now)],
        "open_count": open_count(items),
        "note": "　".join(dict.fromkeys(n for n in notes if n)),
        # 名字是老的（原先只取会后待办），前端跟着它等任务做完
        "meeting_job": cache.job_id if running else "",
        "result": result,
        "now": now.strftime("%Y-%m-%d %H:%M"),
    }


def home_count(request: Request, user: WebUser) -> int:
    """侧栏「待办」角标：到点了、没做完的条数（首页那一条同一份 `due_open`）；顺带按节流对一次待办。"""
    from bll import clock
    from bll.todos.model import due_open

    cache = _cache(user)
    _maybe_fetch(request, user, cache, force=False)
    items, _note = _all_items(cache)
    return len(due_open(items, clock.now()))


@router.get("/todos")
def list_todos(request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _payload(request, user)


@router.post("/todos/refresh")
def refresh(request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _payload(request, user, force=True)


def _client_or_reason(request: Request):
    """(客户端, 连不上的原因)：有会话就建一个客户端；建不成回 (None, 中文原因)。"""
    from bll.brain.errors import BrainError
    from web.server import brain

    try:
        return brain.client(request.app.state.brain), ""
    except BrainError as exc:
        return None, exc.message


def _wrote(cache: TodoCache) -> None:
    """一次写成了：在路上的那一趟取作废（`gen`），清掉上一次的一次性结果。"""
    with cache.lock:
        cache.gen += 1
        cache.said = ""


def _replace_remote(cache: TodoCache, key: str, new) -> None:
    with cache.lock:
        cache.items = [new if t.key == key else t for t in cache.items]


def _remote_item(cache: TodoCache, key: str):
    with cache.lock:
        return next((t for t in cache.items if t.key == key), None)


def _resync(request: Request, user: WebUser, cache: TodoCache) -> None:
    """可能改成了一半 / 不确定写上没有：以服务器为准马上再取一次。"""
    with cache.lock:
        cache.ok_at = 0.0
        cache.gen += 1
    _maybe_fetch(request, user, cache, force=True)


@router.post("/todos")
def add(body: AddBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """加一条。登录着明言大脑就加到服务器上（个人待办，三端都看得见）；加不上落网页版这边，连上之后自动搬上去
    （同电脑版 `TodoFeed.add_manual` 文件头口径 6）。"""
    from bll.brain.errors import BrainError
    from bll.todos import local_store, server_todos

    try:
        probe = local_store.new_item(body.title, body.remind_at or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    said = f"记下了，{probe.remind_at} 提醒。" if probe.remind_at else "记下了。"
    cache = _cache(user)
    _sync_identity(cache)
    extra = ""
    client = None
    if _may_push(cache):
        client, _why = _client_or_reason(request)
    if client is not None:
        try:
            item = server_todos.add(client, probe.title, probe.remind_at)
        except BrainError as err:
            if server_todos.unsupported(err):
                with cache.lock:
                    cache.personal_ok, cache.unsupported_at = False, time.monotonic()
                extra = "这条先存在网页版里：明言大脑服务器还不能存个人待办。"
            elif err.kind in ("invalid", "forbidden", "conflict", "cancelled"):
                raise HTTPException(status_code=400, detail=f"待办没加上：{err.message}") from err
            elif getattr(err, "maybe_sent", False):
                _resync(request, user, cache)      # 可能已经到了服务器：不落网页版（落了就是两条），再取一次
                return _payload(request, user, result=f"不确定这条待办加上没有：{err.message}", fetch=False)
            else:
                extra = f"这条先存在网页版里，连上明言大脑服务器之后自动传上去：{err.message}"
        else:
            with cache.lock:
                cache.items.append(item)
                cache.personal_ok = True
            _wrote(cache)
            return _payload(request, user, result=said, fetch=False)
        finally:
            client.close()
    _item, note = _store(local_store.add, body.title, body.remind_at or "")
    if note:
        raise HTTPException(status_code=500, detail=note)
    return _payload(request, user, result=extra or said, fetch=False)


def _local_item(key: str):
    from bll.todos import local_store

    items, _note = _store(local_store.load)
    return next((t for t in items if t.key == key), None)


def _edit_said(remind: str) -> str:
    return f"改好了，{remind} 提醒。" if remind else "改好了，不提醒。"


@router.put("/todos/{key}")
def edit(key: str, body: EditBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.todos import local_store, server_todos

    if server_todos.is_remote_key(key):
        return _edit_remote(request, user, key, body)
    item = _local_item(key)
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
    fresh = _local_item(key)
    return _payload(request, user, result=_edit_said(fresh.remind_at if fresh is not None else ""), fetch=False)


def _edit_remote(request: Request, user: WebUser, key: str, body: EditBody) -> dict:
    """服务器上的一条：勾 / 改内容 / 改提醒，写服务器、以它回的为准；AI 提的只能勾、改提醒（`can_edit`）。"""
    from bll.brain.errors import BrainError
    from bll.todos import local_store, model, server_todos

    cache = _cache(user)
    item = _remote_item(cache, key)
    if item is None:
        raise HTTPException(status_code=404, detail="这条待办没有了。")
    toggle = body.done is not None and body.title is None and body.remind_at is None
    title = None
    remind = None
    if not toggle:
        if body.title is not None and item.can_edit():
            title = " ".join(body.title.split())
            if not title:
                raise HTTPException(status_code=400, detail=local_store.EMPTY_TITLE_MSG)
            if title == item.title:
                title = None
        if body.remind_at is not None:
            try:
                remind = model.remind_text(body.remind_at)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if remind == item.remind_at:
                remind = None
        if title is None and remind is None:
            return _payload(request, user, result=_edit_said(item.remind_at), fetch=False)
    client, why = _client_or_reason(request)
    if client is None:
        return _payload(request, user, result=f"待办没改成：{why}", fetch=False)
    try:
        if toggle:
            new = server_todos.set_done(client, item, bool(body.done))
        else:
            new = server_todos.update(client, item, title=title, remind_at=remind)
    except BrainError as err:
        if not toggle:
            _resync(request, user, cache)          # 可能改成了一半（老服务器不认改内容、提醒时间却存上了）
        return _payload(request, user, result=f"待办没改成：{err.message}", fetch=False)
    finally:
        client.close()
    _replace_remote(cache, key, new)
    _wrote(cache)
    return _payload(request, user, result="" if toggle else _edit_said(new.remind_at), fetch=False)


@router.delete("/todos/{key}")
def delete(key: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain.errors import BrainError
    from bll.todos import local_store, server_todos

    if server_todos.is_remote_key(key):
        cache = _cache(user)
        item = _remote_item(cache, key)
        if item is None:
            raise HTTPException(status_code=404, detail="这条待办没有了。")
        if not item.can_edit():
            raise HTTPException(status_code=400, detail="AI 提的待办不能删，可以勾掉。")
        client, why = _client_or_reason(request)
        if client is None:
            return _payload(request, user, result=f"待办没删掉：{why}", fetch=False)
        try:
            server_todos.remove(client, item)
        except BrainError as err:
            if err.kind != "not_found":
                return _payload(request, user, result=f"待办没删掉：{err.message}", fetch=False)
        finally:
            client.close()
        with cache.lock:
            cache.items = [t for t in cache.items if t.key != key]
        _wrote(cache)
        return _payload(request, user, result=f"删掉了「{item.title}」。", fetch=False)
    item = _local_item(key)
    if item is None:
        raise HTTPException(status_code=404, detail="这条待办没有了。")
    ok, _note = _store(local_store.remove, key)
    if not ok:
        raise HTTPException(status_code=500, detail="这条待办没删掉。")
    return _payload(request, user, result=f"删掉了「{item.title}」。", fetch=False)


@router.post("/todos/clear_done")
def clear_done(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """删掉做完的：网页版这边存着的、服务器上能删的（AI 提的服务器不让删，留着；同电脑版 `TodoFeed.clear_done`）。"""
    from bll.brain.errors import BrainError
    from bll.todos import local_store, server_todos

    n, _note = _store(local_store.clear_done)
    cache = _cache(user)
    with cache.lock:
        remote = [t for t in cache.items if t.done and t.can_edit()]
    failed = ""
    gone = 0
    if remote:
        client, why = _client_or_reason(request)
        if client is None:
            failed = why
        else:
            try:
                for t in remote:
                    try:
                        server_todos.remove(client, t)
                    except BrainError as err:
                        if err.kind != "not_found":
                            failed = err.message
                            break
                    gone += 1
                    with cache.lock:
                        cache.items = [x for x in cache.items if x.key != t.key]
            finally:
                client.close()
            if gone:
                _wrote(cache)
    total = n + gone
    said = f"清掉了 {total} 条做完的。" if total else "没有能清掉的做完的待办。"
    if failed:
        said = f"{said[:-1]}；{len(remote) - gone} 条没删掉：{failed}"
    return _payload(request, user, result=said, fetch=False)


@router.get("/todos/due")
def due(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """到点了还没弹过提醒的那几条（网页版这边存着的、服务器上的都算；前端照 `next` 定下一次问的时间，弹了就回 notified）。

    顺带按节流跟服务器对一次（手机上记的、改的提醒几分钟内过来）：所以 `next` 最晚是「现在 + `todos.sync_minutes`」，
    前端照它醒来再问，取回来的清单里有已经到点的就在那时弹（同电脑版 `todo_reminder._rearm`）。
    """
    from datetime import timedelta

    from bll import clock
    from bll.brain.settings import load_settings
    from bll.todos.model import due_unnotified, next_remind

    cache = _cache(user)
    _maybe_fetch(request, user, cache, force=False)
    items, _note = _all_items(cache)
    now = clock.now()
    upcoming = next_remind(items, now)
    try:
        minutes = float(load_settings().todo_sync_minutes)
    except Exception:  # noqa: BLE001 - 读不出按缺省
        minutes = 2.0
    recheck = now + timedelta(minutes=max(0.5, minutes))
    if upcoming is None or upcoming > recheck:
        upcoming = recheck
    return {"items": [_item_json(t, now) for t in due_unnotified(items, now)],
            "next": upcoming.strftime("%Y-%m-%d %H:%M"),
            "now": now.strftime("%Y-%m-%d %H:%M:%S")}


@router.post("/todos/notified")
def mark_notified(body: KeysBody, user: WebUser = Depends(current_user)) -> dict:
    """这几条弹过了：网页版这边存着的记进文件，服务器上的记进 `bll/todos/notified`（按人存）。"""
    from bll.todos import local_store, notified

    keys = [str(k) for k in body.keys]
    n, _note = _store(local_store.mark_notified, keys)
    cache = _cache(user)
    pairs = {}
    with cache.lock:
        for t in cache.items:
            if t.key in keys and t.remind_at:
                t.notified = True
                pairs[t.key] = t.remind_at
    notified.mark(pairs)
    return {"ok": True, "count": n + len(pairs)}


@router.post("/todos/snooze")
def snooze(body: KeysBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「稍后再提醒」：挪到 `ui.yaml todos.snooze_minutes` 分钟以后。服务器上的改服务器上的提醒时间（手机也跟着挪）。"""
    from bll import clock
    from bll.brain.errors import BrainError
    from bll.config import load_ui_config
    from bll.todos import local_store, server_todos
    from bll.todos.model import snoozed

    raw = (load_ui_config().get("todos") or {}).get("snooze_minutes", 10)
    try:
        minutes = min(max(int(raw), 1), 1440)
    except (TypeError, ValueError):
        minutes = 10
    when = snoozed(clock.now(), minutes)
    keys = [str(k) for k in body.keys]
    n, _note = _store(local_store.snooze, keys, when)
    cache = _cache(user)
    with cache.lock:
        remote = [t for t in cache.items if t.key in keys]
    moved = 0
    if remote:
        client, _why = _client_or_reason(request)
        if client is not None:
            try:
                for t in remote:
                    try:
                        new = server_todos.update(client, t, remind_at=when)
                    except BrainError:
                        continue
                    _replace_remote(cache, t.key, new)
                    moved += 1
            finally:
                client.close()
            if moved:
                _wrote(cache)
    return {"ok": True, "count": n + moved, "remind_at": when}
