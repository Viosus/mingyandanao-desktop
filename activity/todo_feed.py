# -*- coding: utf-8 -*-
"""待办的数据源：电脑版、网页版、手机同一张清单（2026-09-27 第二轮 S5 #5；2026-10-12 改；2026-11-05 三端互通）。

壳层养一份，侧栏「待办」页（`activity/todos_activity.py`，`items()` 全列）、首页那一条（`ui/widgets/todo_bar.py`，
`home_items()` 只要到点了、没做完的）、到点提醒（`activity/todo_reminder.py`）共用。界面只认这个对象的鸭子型：
`items()` / `home_items()` / `note()` / `changed` / `busy_changed` / 几个动作。判据全在 `bll/todos/`，
这里只做线程与信号那一层，不另写一份。

2026-11-05 用户：「网页版和客户端和手机版的待办事项/提醒没有互通」，拍板「服务器加个人待办」。从此：
----
- **服务器上的**（`_remote`）：`refresh_meetings()` 起一个 `BrainTask`，先把本机文件里的手写待办搬上去
  （`server_todos.push_local`，只发请求、不碰文件——搬成了的那几条回到主线程再从文件里删，人这时在界面上加的那一条不会被冲掉），
  再一次 `GET /api/todos` 取本人全部待办（`server_todos.fetch`）：记录上的（「会后」那一组）与个人待办（「到点了 / 以后」）。
  加、改、勾、删、改提醒都**先改本地、再写服务器**，写回来以服务器回的为准，没成翻回去并说原因；
- **本机文件里的**（`_manual`，`bll.todos.local_store`）：没登录 / 单机模式时就是全部；登录了它就是「还没传上去的」——
  在线时加不上（连不上、服务器还是老版本）的落在这儿，下一次取的时候自动搬上去。第一次要用到才读（构造零 IO）。
- 弹过提醒没有：本机的照旧记在文件里；服务器上的记在 `bll/todos/notified.py`（这台电脑自己的事，手机各排各的）。

几条口径
--------
1. **没会话 / 断网 / 地址没配，同步判、不起线程**：判据借 `brain_tasks.session_reason`，原因写进 `note()`。注入了 `client_factory`（测试）就不判。
2. **节流**：上一次取成功不到 `todos.sync_minutes`（缺省 2）分钟不再取，取失败不到 `_FAIL_BACKOFF_S` 也不再自动试；`force=True` 一定取；
   正在取的时候再叫不起第二条。**换账号走 `on_identity_changed()`**：账号真换了才清掉上一个人的、重取。
3. **取失败不清上一次的清单**——「列不出不等于没有」，原因写进 `note()`。
4. **写请求回来之后，在路上的那一趟读作废、跑完再取一次**（读是写之前发出去的，交回来的是改之前的样子）；
   读交回来时还没回来的写，以本地改过的为准（`_edits` / `_pending` / `_removing`）。
5. **勾选连点**：`_pending_before` 记第一下勾之前服务器上的值，写失败翻回它；最新那一次回来了才清账（`_toggle_seq`）。
6. **加的时候连不上**：确定没发出去的落进本机文件（连上之后自动传上去）；可能已经到了服务器的（超时）不落本机——
   落了就是两条——说「不确定加上没有」并强制再取一次；服务器还是老版本（没有 `POST /api/todos`）照样落本机，
   半小时之内不再试（`_UNSUPPORTED_RETRY_S`）。
7. **手写待办的落盘失败不抛、条目照样在清单里**，`note()` 说「没存进去、重启后会丢」；空白标题那种 ValueError 照抛。
8. **加了还没回来的那一条照样能改、能勾、能删**（2026-12-12 用户第 7 条「写了新的也不能修改」）：原先占位那一条
   `editable=False`、改它返回 False 而页面照样说「改好了」。现在占位能改（它就是这个人自己手写的），改、勾、删都先改在
   占位上、记进 `_pending_ops`；加的那一下回来了再照记下的补写服务器（改内容 / 提醒、勾、删），落本机的照记下的那几样存；
   回来的新键记在 `_moved`（`current_key` 问、`key_moved` 发），选中、焦点跟着换过去，之后拿老键来改也认得。
   加没加上不确定（超时）时记下的那几下没法补，照实说「加上之前改的那几下没存上」。

`changed` 在每次清单或说明变了之后发；`busy_changed(True/False)` 只跟取的那条线程；`key_moved(老键, 新键)` 在加的那一条
回来、换成真键时发（在 `changed` 之前）。
"""
from __future__ import annotations

import copy
import sys
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Set

from PySide6.QtCore import QObject, Signal

from activity.brain_tasks import (
    BrainTask,
    ReadGeneration,
    discard_on_finish,
    session_reason,
)
from bll.todos import local_store, notified, server_todos
from bll.todos import model as todo_model
from bll.todos.model import KIND_MANUAL, TodoItem, aggregate

#: 取服务器上的待办时那一句（进度）；名字不叫 *_NOTE（铁律 12 的护栏按名字认「说明」）
FETCHING_TEXT = "正在跟明言大脑服务器对待办"
#: 加的时候还没回来的那一条的键前缀
_PENDING = "pending:"
#: 加的那一条回来之后老键对新键记几条（选中、焦点跟着换过去用；再早的没人拿着了）
_MOVED_KEEP = 50
#: 加没加上不确定、而人在它回来之前改过它：那几下补不上（接在「不确定这条待办加上没有」后面）
PENDING_EDITS_LOST = "加上之前改的那几下没存上"


def _log(msg: str) -> None:
    print(f"[todo_feed] {msg}", file=sys.stderr, flush=True)


def _now():
    """北京时间现在（`bll.clock.now`，naive datetime）。"""
    from bll.clock import now

    return now()


def _parse_meeting_key(key: str):
    """`meeting:<mid>:<card_id>` → (mid, card_id)；认不出返回 None。"""
    return server_todos.parse_key(key)


def _msg(err: Any) -> str:
    return str(getattr(err, "message", err) or "")


class TodoFeed(QObject):
    """待办的数据源。见文件头。"""

    changed = Signal()
    busy_changed = Signal(bool)
    #: (老键, 新键)：加的那一条回来了、换成服务器上（或本机文件里）的真键
    key_moved = Signal(str, str)

    #: 建 client 的工厂（测试注入假的；None = `BrainClient.from_login`）。交给每一个 BrainTask
    client_factory: Optional[Callable[[], Any]] = None

    #: 取失败之后隔多久才再自动试（秒）
    _FAIL_BACKOFF_S = 60.0
    #: 服务器还不认个人待办（老版本）之后，隔多久才再试着往上传（秒）
    _UNSUPPORTED_RETRY_S = 30 * 60.0

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._manual: List[TodoItem] = []
        self._remote: List[TodoItem] = []
        self._manual_loaded = False
        self._store_note = ""
        self._remote_note = ""
        #: 刚做的那一下的结果（没成的原因、搬上去了几条）；下一次动作清掉
        self._said = ""
        self._progress = ""
        self._fetching = False
        self._last_ok: Optional[float] = None
        self._last_fail: Optional[float] = None
        self._reads = ReadGeneration()
        self._tasks: Set[BrainTask] = set()
        self._toggle_seq: Dict[str, int] = {}
        self._seq = 0
        self._pending_before: Dict[str, bool] = {}
        self._fp_seen: Optional[str] = None
        self._refetch_after = False
        #: 服务器认不认个人待办：None = 还不知道；False 时记下是什么时候知道的
        self._personal_ok: Optional[bool] = None
        self._unsupported_at: Optional[float] = None
        #: 加的时候还没回来的（键 `pending:<uuid>`）
        self._pending: Dict[str, TodoItem] = {}
        #: 改了、写还没回来的（键 → 本地改过的那一条）
        self._edits: Dict[str, TodoItem] = {}
        self._edit_seq: Dict[str, int] = {}
        self._edit_base: Dict[str, TodoItem] = {}
        #: 删了、写还没回来的
        self._removing: Dict[str, TodoItem] = {}
        #: 加的那一条还没回来时人对它做的（键 `pending:` 对 {"title", "remind_at", "done", "remove"}，见文件头口径 8）
        self._pending_ops: Dict[str, dict] = {}
        #: 加的那一条回来之后：老键 → 新键
        self._moved: "OrderedDict[str, str]" = OrderedDict()

    # ================================================================ 读

    def current_key(self, key: str) -> str:
        """这个键此刻叫什么：加的那一条回来之后换成了真键，拿老键来问回新键；别的原样回。"""
        key = str(key or "")
        return self._moved.get(key, key)

    def items(self) -> List[TodoItem]:
        """全部清单，含没到点的、做完的（侧栏「待办」页摆它；顺序见 `bll.todos.model.aggregate`）。"""
        self._ensure_manual_loaded()
        remote = [t for t in self._remote if t.key not in self._removing] + list(self._pending.values())
        mine = [t for t in remote if t.kind == KIND_MANUAL]
        meetings = [t for t in remote if t.kind != KIND_MANUAL]
        return aggregate(self._manual + mine, meetings)

    def home_items(self, now=None) -> List[TodoItem]:
        """首页那一条摆的：到点了、没做完的（`model.due_open`）。`now` 缺省北京时间现在。"""
        return todo_model.due_open(self.items(), now or _now())

    def due_unnotified(self, now=None) -> List[TodoItem]:
        """该弹提醒的那几条（`model.due_unnotified`：本机的、服务器上的都算）。"""
        return todo_model.due_unnotified(self.items(), now or _now())

    def next_remind(self, now=None):
        """下一个还没到的提醒时间（datetime）；没有回 None。"""
        return todo_model.next_remind(self.items(), now or _now())

    def note(self) -> str:
        """一句说明：取的进度 / 为什么没取、刚做的那一下的结果、本机文件那边的说明（有才带）。"""
        parts = []
        if self._fetching:
            parts.append(self._progress or FETCHING_TEXT)
        elif self._remote_note:
            parts.append(self._remote_note)
        for extra in (self._said, self._store_note):
            if extra and extra not in parts:
                parts.append(extra)
        return "　".join(parts)

    def is_busy(self) -> bool:
        return self._fetching

    # ================================================================ 账号

    def _fingerprint(self) -> str:
        """当前账号的指纹（令牌 + 账号名，本地算、不发请求）。注入了工厂（测试）就按空指纹算。"""
        if self.client_factory is not None:
            return ""
        try:
            from bll.brain.session import fingerprint

            return str(fingerprint() or "")
        except Exception as exc:  # noqa: BLE001 - 判不出来当没换
            _log(f"算会话指纹出错：{type(exc).__name__}")
            return self._fp_seen or ""

    def _account_changed(self) -> bool:
        """账号换了没有（含登出）。换了就把上一个人的清掉、节流归零、在取的那趟作废。"""
        fp = self._fingerprint()
        if self._fp_seen is not None and fp == self._fp_seen:
            return False
        first = self._fp_seen is None
        self._fp_seen = fp
        if first:
            return True
        self._remote = []
        self._remote_note = ""
        # 本机那份也是按账号分的（2026-12-08，`local_store` 的「按账号分文件」）：上一个人的手写待办不留在内存里，
        # 下次用到时按现在这个人的那一份重读
        self._manual = []
        self._manual_loaded = False
        self._store_note = ""
        self._said = ""
        self._last_ok = None
        self._last_fail = None
        self._personal_ok = None
        self._unsupported_at = None
        self._pending_before.clear()
        self._toggle_seq.clear()
        self._pending.clear()
        self._edits.clear()
        self._edit_seq.clear()
        self._edit_base.clear()
        self._removing.clear()
        self._pending_ops.clear()
        self._moved.clear()
        self._reads.next()                       # 在取的那趟交回来也不要
        if self._fetching:
            self._refetch_after = True
        self.changed.emit()
        return True

    def on_identity_changed(self) -> bool:
        """壳层 `refresh_identity` 调（登录 / 登出 / 每次进设置页）：账号真换了才清掉上一个人的、
        按新账号取（在取的那趟作废、跑完再取）；没换什么都不做。返回起没起线程。"""
        if not self._account_changed():
            return False
        if self._fetching:
            return False                          # `_refetch_after` 已置，跑完就取
        return self.refresh_meetings()

    # ================================================================ 取

    def _may_push(self) -> bool:
        if self._personal_ok is not False:
            return True
        at = self._unsupported_at
        return at is None or time.monotonic() - at >= self._UNSUPPORTED_RETRY_S

    def refresh_meetings(self, force: bool = False) -> bool:
        """去服务器对一遍待办（先把本机文件里的搬上去，再取全部）。起了线程返回 True；没起（节流、正在取、
        没会话、断网）返回 False，原因在 `note()`。名字是老的（原先只取会后待办），调用方多，不改。"""
        changed = self._account_changed()
        if self._fetching:
            return False
        from bll.brain import settings as brain_settings

        s = brain_settings.load_settings()
        now = time.monotonic()
        if not changed and not force:
            if self._last_ok is not None and now - self._last_ok < float(s.todo_sync_minutes) * 60:
                return False
            if self._last_fail is not None and now - self._last_fail < self._FAIL_BACKOFF_S:
                return False
        why = self._session_reason()
        if why:
            self._remote_note = f"服务器上的待办没取：{why}"
            self.changed.emit()
            return False
        self._ensure_manual_loaded()
        outbox = [copy.copy(t) for t in self._manual] if self._may_push() else []
        done_limit = int(s.todo_done_limit)
        gen = self._reads.next()
        self._fetching = True
        self._progress = ""

        def job(client, cancel, _progress):
            pushed = server_todos.push_local(client, outbox, cancel=cancel) if outbox else None
            try:
                got = server_todos.fetch(client, done_limit=done_limit, notified=notified.load(), cancel=cancel)
            except Exception as exc:  # noqa: BLE001 - 搬上去的那几条要交代：取没成也把它们带回去
                if pushed is None or not pushed.moved:
                    raise
                return None, pushed, exc
            return got, pushed, None

        self._start(job, "取待办", lambda r, e, g=gen: self._on_fetched(g, r, e),
                    finished=self._on_fetch_finished)
        self.busy_changed.emit(True)
        self.changed.emit()
        return True

    def _on_fetched(self, gen: int, result: Any, err: Any) -> None:
        got, pushed, fetch_err = (result if result is not None else (None, None, err))
        self._apply_pushed(pushed)
        if not self._reads.is_current(gen):
            return
        if fetch_err is not None:
            self._remote_note = f"服务器上的待办没取到：{_msg(fetch_err)}"
            self._last_fail = time.monotonic()
            return
        self._remote = self._overlay(list(got or []))
        if any(t.kind == KIND_MANUAL for t in self._remote):
            self._personal_ok = True
        self._remote_note = ""
        self._last_ok = time.monotonic()
        self._last_fail = None
        notified.prune(t.key for t in self._remote)

    def _apply_pushed(self, pushed) -> None:
        """本机文件里的那几条搬上去了：从文件里删掉（只在主线程碰文件），弹过的记进 notified。"""
        if pushed is None:
            return
        if pushed.unsupported:
            self._personal_ok = False
            self._unsupported_at = time.monotonic()
            return
        if pushed.moved:
            self._personal_ok = True
            keys = set(pushed.moved)
            self._ensure_manual_loaded()
            self._manual = [t for t in self._manual if t.key not in keys]
            local_store.remove_many(keys)
            self._store_note = local_store.last_note()
            notified.mark(pushed.notified)
        said = pushed.said()
        if said:
            self._said = said

    def _overlay(self, got: List[TodoItem]) -> List[TodoItem]:
        """读交回来时还没回来的写：以本地改过的为准（见文件头口径 4）。"""
        out = []
        for t in got:
            if t.key in self._edits:
                out.append(self._edits[t.key])
                continue
            if t.key in self._pending_before:
                current = next((x for x in self._remote if x.key == t.key), None)
                if current is not None:
                    t.done = current.done
            out.append(t)
        return out

    def _on_fetch_finished(self) -> None:
        self._fetching = False
        self._progress = ""
        self.busy_changed.emit(False)
        self.changed.emit()
        if self._refetch_after:
            self._refetch_after = False
            self.refresh_meetings(force=True)

    def _after_write(self) -> None:
        """一次写回来了：在路上的那趟读作废、跑完再取（它是写之前发出去的）。"""
        if self._fetching:
            self._reads.next()
            self._refetch_after = True

    # ================================================================ 勾

    def set_meeting_done(self, key: str, done: bool) -> bool:
        """勾 / 取消勾服务器上的一条：先改本地、再写服务器，写失败放回去。清单里没有这一条返回 False。"""
        key = self.current_key(key)
        parsed = _parse_meeting_key(key)
        item = self._remote_item(key)
        if parsed is None or item is None:
            return False
        self._said = ""
        self._pending_before.setdefault(key, bool(item.done))
        item.done = bool(done)
        self._seq += 1
        seq = self._seq
        self._toggle_seq[key] = seq
        self.changed.emit()
        snapshot = copy.copy(item)
        self._start(lambda c, _cancel, _progress: server_todos.set_done(c, snapshot, bool(done)),
                    "正在改待办",
                    lambda r, e, k=key, s=seq: self._on_toggled(k, s, r, e),
                    writes=True)
        return True

    def _on_toggled(self, key: str, seq: int, result: Any, err: Any) -> None:
        latest = self._toggle_seq.get(key) == seq
        item = self._remote_item(key)
        if err is not None:
            self._said = f"待办没改成：{_msg(err)}"
            if item is not None and key in self._pending_before:
                item.done = self._pending_before[key]
            if latest:
                self._toggle_seq.pop(key, None)
                self._pending_before.pop(key, None)
            self.changed.emit()
            return
        resolved = getattr(result, "done", None)
        if isinstance(resolved, bool):
            if latest and item is not None:
                item.done = resolved
            if key in self._pending_before:
                self._pending_before[key] = resolved
        if latest:
            self._toggle_seq.pop(key, None)
            self._pending_before.pop(key, None)
        self._after_write()
        self.changed.emit()

    def set_manual_done(self, key: str, done: bool) -> bool:
        key = self.current_key(key)
        if server_todos.is_remote_key(key):
            return self.set_meeting_done(key, done)
        if key.startswith(_PENDING):
            # 加了还没回来的那一条：先勾在占位上，回来了再补写（文件头口径 8）
            item = self._pending.get(key)
            if item is None:
                return False
            self._said = ""
            item.done = bool(done)
            self._pending_ops.setdefault(key, {})["done"] = bool(done)
            self.changed.emit()
            return True
        self._ensure_manual_loaded()
        item = next((t for t in self._manual if t.key == key), None)
        if item is None:
            return False
        self._said = ""
        item.done = bool(done)
        if not local_store.set_done(key, bool(done)):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    # ================================================================ 本机文件

    def _ensure_manual_loaded(self) -> None:
        if self._manual_loaded:
            return
        # 读成了才记「读过」：先置位的话，读失败一次之后手写待办就静默变成空清单、再也不重读
        self._manual = local_store.load()
        self._manual_loaded = True
        self._store_note = local_store.last_note()

    def reload_manual(self) -> None:
        """别处改过待办（明言AI 的待办工具，2026-10-14）：本机那份作废、下次用到时重读，服务器上的强制再取一次。
        不重读的话，人之后在界面上勾一下就把内存里那份整份写回去——AI 刚加的被冲掉、刚删的被写回来。"""
        self._manual_loaded = False
        self.changed.emit()
        self.refresh_meetings(force=True)

    def _add_local(self, title: str, remind_at="") -> TodoItem:
        self._ensure_manual_loaded()
        item = local_store.add(title, remind_at)
        self._manual.append(item)
        self._store_note = local_store.last_note()
        return item

    # ================================================================ 加 / 改 / 删

    def _online(self) -> bool:
        """现在往服务器上加：有会话、服务器没说过不认（或说过但已经过了半小时）。"""
        return self._may_push() and not self._session_reason()

    def add_manual(self, title: str, remind_at="") -> TodoItem:
        """加一条（可带提醒时间）。空白标题、认不出的提醒时间抛 ValueError（中文）。登录着就加到服务器上
        （先摆一条占位、回来换成服务器那条）；没登录或加不上落本机文件（见文件头口径 6）。"""
        probe = local_store.new_item(title, remind_at)
        self._said = ""
        if not self._online():
            item = self._add_local(title, remind_at)
            self.changed.emit()
            return item
        key = f"{_PENDING}{uuid.uuid4().hex}"
        # 占位那一条能改能勾能删：它就是这个人自己手写的（文件头口径 8；原先 editable=False，写了新的改不了）
        placeholder = TodoItem(kind=KIND_MANUAL, key=key, title=probe.title, created_at=probe.created_at,
                               remind_at=probe.remind_at, remote=True, editable=True)
        self._pending[key] = placeholder
        self.changed.emit()
        self._start(lambda c, _cancel, _progress: server_todos.add(c, probe.title, probe.remind_at),
                    "正在加待办",
                    lambda r, e, k=key, p=probe: self._on_added(k, p, r, e),
                    writes=True)
        return placeholder

    def _on_added(self, key: str, probe: TodoItem, result: Any, err: Any) -> None:
        self._pending.pop(key, None)
        ops = self._pending_ops.pop(key, None) or {}
        if err is None:
            self._personal_ok = True
            self._remote.append(result)
            self._remember_moved(key, result.key)
            self.key_moved.emit(key, result.key)
            self._replay_remote(result, ops)
            self._after_write()
        elif server_todos.unsupported(err):
            self._personal_ok = False
            self._unsupported_at = time.monotonic()
            if self._add_local_with_ops(key, probe, ops) is not None:
                self._said = "这条先记在这台电脑上：明言大脑服务器还不能存个人待办。"
        elif getattr(err, "kind", "") in ("invalid", "forbidden", "conflict", "cancelled"):
            self._said = f"待办没加上：{_msg(err)}"
        elif getattr(err, "maybe_sent", False):
            self._said = f"不确定这条待办加上没有：{_msg(err)}"
            if ops:
                self._said += f"；{PENDING_EDITS_LOST}"
            if self._fetching:
                self._refetch_after = True
            else:
                self.refresh_meetings(force=True)
        else:
            if self._add_local_with_ops(key, probe, ops) is not None:
                self._said = f"这条先记在这台电脑上，连上明言大脑服务器之后自动传上去：{_msg(err)}"
        self.changed.emit()

    def _remember_moved(self, old: str, new: str) -> None:
        self._moved[old] = new
        while len(self._moved) > _MOVED_KEEP:
            self._moved.popitem(last=False)

    def _replay_remote(self, item: TodoItem, ops: dict) -> None:
        """加的那一条回来了：人在它回来之前做的那几下照记下的补写服务器（删 / 改内容与提醒 / 勾）。"""
        if not ops:
            return
        if ops.get("remove"):
            self._remove_remote(item.key, emit=False)
            return
        title = ops.get("title")
        remind = ops.get("remind_at")
        if title is not None or remind is not None:
            self._update_remote(item.key, title, remind)
        done = ops.get("done")
        if done is not None and bool(done) != bool(item.done):
            self.set_meeting_done(item.key, bool(done))

    def _add_local_with_ops(self, key: str, probe: TodoItem, ops: dict) -> Optional[TodoItem]:
        """加不上、落本机文件：照人在它回来之前改过的样子存（删掉了就不存，回 None）。"""
        if ops.get("remove"):
            return None
        title = ops.get("title") if ops.get("title") is not None else probe.title
        remind = ops.get("remind_at") if ops.get("remind_at") is not None else probe.remind_at
        item = self._add_local(title, remind)
        if ops.get("done"):
            item.done = True
            if not local_store.set_done(item.key, True):
                local_store.save(self._manual)
            self._store_note = local_store.last_note()
        self._remember_moved(key, item.key)
        self.key_moved.emit(key, item.key)
        return item

    def _remote_item(self, key: str) -> Optional[TodoItem]:
        return next((t for t in self._remote if t.key == key), None)

    def update_manual(self, key: str, *, title=None, remind_at=None) -> bool:
        """改一条的内容 / 提醒时间。空白标题、认不出的提醒时间抛 ValueError；清单里没有（或不让改）返回 False。
        服务器上 AI 提的只能改提醒时间（`TodoItem.can_edit`）。"""
        new_title = None if title is None else str(title).strip()
        if new_title is not None and not new_title:
            raise ValueError(local_store.EMPTY_TITLE_MSG)
        new_remind = None if remind_at is None else todo_model.remind_text(remind_at)
        key = self.current_key(key)
        if server_todos.is_remote_key(key):
            return self._update_remote(key, new_title, new_remind)
        if key.startswith(_PENDING):
            return self._update_pending(key, new_title, new_remind)
        self._ensure_manual_loaded()
        item = next((t for t in self._manual if t.key == key), None)
        if item is None:
            return False
        self._said = ""
        if new_title is not None:
            item.title = new_title
        if new_remind is not None and new_remind != item.remind_at:
            item.remind_at, item.notified = new_remind, False
        if not local_store.update(key, title=new_title, remind_at=new_remind):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    def _update_pending(self, key: str, new_title: Optional[str], new_remind: Optional[str]) -> bool:
        """加了还没回来的那一条：先改在占位上、记下来，回来了再补写（文件头口径 8）。"""
        item = self._pending.get(key)
        if item is None:
            return False
        self._said = ""
        ops = self._pending_ops.setdefault(key, {})
        if new_title is not None:
            item.title = new_title
            ops["title"] = new_title
        if new_remind is not None:
            item.remind_at, item.notified = new_remind, False
            ops["remind_at"] = new_remind
        self.changed.emit()
        return True

    def _update_remote(self, key: str, new_title: Optional[str], new_remind: Optional[str]) -> bool:
        item = self._remote_item(key)
        if item is None:
            return False
        if new_title is not None and new_title == item.title:
            new_title = None
        if new_title is not None and not item.can_edit():
            return False
        if new_remind is not None and new_remind == item.remind_at:
            new_remind = None
        if new_title is None and new_remind is None:
            return True
        self._said = ""
        # 第一下改之前服务器上是什么：连改几下都失败，翻回这里（同勾选那条 `_pending_before`）
        self._edit_base.setdefault(key, copy.copy(item))
        if new_title is not None:
            item.title = new_title
        if new_remind is not None:
            item.remind_at, item.notified = new_remind, False
        self._edits[key] = item
        self._seq += 1
        seq = self._seq
        self._edit_seq[key] = seq
        self.changed.emit()
        snapshot = copy.copy(item)
        self._start(lambda c, _cancel, _progress: server_todos.update(c, snapshot, title=new_title,
                                                                      remind_at=new_remind),
                    "正在改待办",
                    lambda r, e, k=key, s=seq: self._on_edited(k, s, r, e),
                    writes=True)
        return True

    def _on_edited(self, key: str, seq: int, result: Any, err: Any) -> None:
        latest = self._edit_seq.get(key) == seq
        idx = next((i for i, t in enumerate(self._remote) if t.key == key), None)
        if err is not None:
            self._said = f"待办没改成：{_msg(err)}"
            if latest:
                base = self._edit_base.pop(key, None)
                self._edits.pop(key, None)
                self._edit_seq.pop(key, None)
                if idx is not None and base is not None:
                    self._remote[idx] = base
                # 可能改成了一半（老服务器不认改内容、提醒时间却存上了）：以服务器为准再取一次
                if self._fetching:
                    self._reads.next()
                    self._refetch_after = True
                else:
                    self.refresh_meetings(force=True)
        elif isinstance(result, TodoItem):
            if latest:
                self._edit_base.pop(key, None)
                self._edits.pop(key, None)
                self._edit_seq.pop(key, None)
                if idx is not None:
                    self._remote[idx] = result
            else:
                self._edit_base[key] = copy.copy(result)
            self._after_write()
        self.changed.emit()

    def mark_notified(self, keys) -> None:
        """这几条的提醒弹过了（到点提醒那边调）。本机的记进文件，服务器上的记进 notified。"""
        self._ensure_manual_loaded()
        wanted = {str(k) for k in (keys or [])}
        local_hit = [t for t in self._manual if t.key in wanted]
        remote_hit = [t for t in self._remote if t.key in wanted and t.remind_at]
        for t in self._pending.values():          # 还没加回来的那条也算弹过（不然半秒一次地弹）
            if t.key in wanted:
                t.notified = True
        if not local_hit and not remote_hit:
            return
        for t in local_hit + remote_hit:
            t.notified = True
        if local_hit and local_store.mark_notified({t.key for t in local_hit}) < len(local_hit):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        if remote_hit:
            notified.mark({t.key: t.remind_at for t in remote_hit})
        self.changed.emit()

    def snooze(self, keys, minutes: int, now=None) -> int:
        """「稍后再提醒」：这几条挪到 `minutes` 分钟以后再提醒。返回挪了几条。服务器上的改的是服务器上的提醒时间（手机也跟着挪）。"""
        self._ensure_manual_loaded()
        when = todo_model.snoozed(now or _now(), minutes)
        wanted = {str(k) for k in (keys or [])}
        hit = [t for t in self._manual if t.key in wanted]
        for t in hit:
            t.remind_at, t.notified = when, False
        if hit and local_store.snooze({t.key for t in hit}, when) < len(hit):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        moved = 0
        for t in list(self._remote):
            if t.key in wanted and self._update_remote(t.key, None, when):
                moved += 1
        self.changed.emit()
        return len(hit) + moved

    def clear_done(self) -> int:
        """删掉做完的（本机的、服务器上能删的）。返回删了几条；AI 提的服务器不让删，留着。"""
        self._ensure_manual_loaded()
        self._said = ""
        kept = [t for t in self._manual if not t.done]
        gone = len(self._manual) - len(kept)
        if gone:
            self._manual = kept
            if local_store.clear_done() < gone:
                local_store.save(self._manual)
            self._store_note = local_store.last_note()
        remote = [t.key for t in self._remote if t.done and t.can_edit() and t.key not in self._removing]
        for key in remote:
            self._remove_remote(key, emit=False)
        if gone or remote:
            self.changed.emit()
        return gone + len(remote)

    def remove_manual(self, key: str) -> bool:
        key = self.current_key(key)
        if server_todos.is_remote_key(key):
            return self._remove_remote(key)
        if key.startswith(_PENDING):
            # 加了还没回来的那一条：先从清单上拿掉，回来了再删服务器上的（文件头口径 8）
            if self._pending.pop(key, None) is None:
                return False
            self._said = ""
            self._pending_ops.setdefault(key, {})["remove"] = True
            self.changed.emit()
            return True
        self._ensure_manual_loaded()
        kept = [t for t in self._manual if t.key != key]
        if len(kept) == len(self._manual):
            return False
        self._said = ""
        self._manual = kept
        if not local_store.remove(key):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    def _remove_remote(self, key: str, emit: bool = True) -> bool:
        item = self._remote_item(key)
        if item is None or not item.can_edit() or key in self._removing:
            return False
        self._said = ""
        self._removing[key] = item
        if emit:
            self.changed.emit()
        snapshot = copy.copy(item)
        self._start(lambda c, _cancel, _progress: server_todos.remove(c, snapshot), "正在删待办",
                    lambda r, e, k=key: self._on_removed(k, r, e), writes=True)
        return True

    def _on_removed(self, key: str, _result: Any, err: Any) -> None:
        self._removing.pop(key, None)
        if err is not None and getattr(err, "kind", "") != "not_found":
            self._said = f"待办没删掉：{_msg(err)}"
        else:
            self._remote = [t for t in self._remote if t.key != key]
            self._after_write()
        self.changed.emit()

    # ================================================================ 任务

    def _session_reason(self) -> str:
        """现在连不连得上明言大脑（不发请求）：连得上空串，连不上中文原因。注入了工厂就不判。
        判据只此一份：`brain_tasks.session_reason`。"""
        return session_reason(self.client_factory)

    def _start(self, job: Callable, label: str, on_done: Callable[[Any, Any], None], *,
               finished: Optional[Callable[[], None]] = None, writes: bool = False) -> BrainTask:
        task = BrainTask(job, client_factory=self.client_factory, label=label, writes=writes)
        self._tasks.add(task)
        task.done.connect(on_done)
        if finished is not None:
            task.finished.connect(finished)
        # 弱引用摘（brain_tasks.discard_on_finish）：lambda 握着任务本身，任务就永远放不掉
        discard_on_finish(task, self._tasks)
        task.start()
        return task
