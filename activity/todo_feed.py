# -*- coding: utf-8 -*-
"""待办的数据源：两源合一、后台取会后待办、勾掉写回服务器（2026-09-27 第二轮 S5 #5；2026-10-12 改）。

壳层养一份，侧栏「待办」页（`activity/todos_activity.py`，`items()` 全列）、首页那一条（`ui/widgets/todo_bar.py`，
`home_items()` 只要到点了、没做完的）、到点提醒（`activity/todo_reminder.py`）共用。界面只认这个对象的鸭子型：
`items()` / `home_items()` / `note()` / `changed` / `busy_changed` / 几个动作。判据全在 `bll/todos/`，
这里只做线程与信号那一层，不另写一份。

两源（2026-10-12 拿掉了「单子卡在哪一步」：做完了还反复提醒，见 `bll/todos/model.py` 文件头）
----
- 会后待办：`refresh_meetings()` 起一个 `BrainTask` 跑 `meeting_todos.collect_open_todos`
  （读请求带代次，过期的丢；勾掉走 `set_card` 是写请求，结果永远交代）；
- 手写的：`bll.todos.local_store`（数据盘上一份 JSON），第一次要用到才读（构造零 IO——
  首页的离屏用例是单独建页的，建页那一下不许碰盘）。

五条口径
--------
1. **没会话 / 断网 / 地址没配，同步判、不起线程**：判据借 `BrainClient.from_login()` 那一份
   （`brain_tasks.session_reason`，与客户页同一份），原因写进 `note()`。注入了 `client_factory`（测试）就不判。
2. **节流**：上一次取成功不到 `todos.refresh_minutes` 分钟不再取（首页进出一次打 30 次网太贵），
   上一次取**失败**不到 `_FAIL_BACKOFF_S`（60 秒）也不再自动试（每次导单改单都会触发阶段刷新，服务器
   挂了不该每次都去撞）；`force=True` 一定取；正在取的时候再叫不起第二条。
   **换账号走 `on_identity_changed()`**（会话指纹，2026-09-27 复核补的）：账号真换了（含登出）才清掉
   上一个人的会后待办、节流归零、在取的那趟作废并跑完再取；没换什么都不做——这条每次进设置页都会走，
   原先一律 `force=True`，进一次设置页就打一轮 1 + 30 次请求。
3. **取失败不清上一次的清单**——「列不出不等于没有」，原因写进 `note()`。
4. **勾会后待办先改本地、再写服务器；写失败翻回服务器确认过的值**（`_pending_before` 记第一下勾之前的值、
   写成一次就更新成服务器回的；只按「最新那一次的 before」翻，连勾两下都失败会停在第一下勾出来的假值上）；
   最新那一次回来了才清账（`_toggle_seq`：先勾 A 再勾 B，A 回来时 B 还在路上，不拿 A 的结果定终局）。
5. **手写待办的落盘失败不抛、条目照样在清单里**，`note()` 说「没存进去、重启后会丢」
   （人刚敲的字不能因为磁盘满就当场消失）；空白标题那种 ValueError 照抛，调用方就地提示。

`changed` 在每次清单或说明变了之后发（含取会后待办的进度那几拍——30 家要十几秒，人得看见走到哪了）；
`busy_changed(True/False)` 只跟会后待办那条线程。
"""
from __future__ import annotations

import sys
import time
from typing import Any, Callable, Dict, List, Optional, Set

from PySide6.QtCore import QObject, Signal

from activity.brain_tasks import (
    BrainTask,
    ReadGeneration,
    discard_on_finish,
    session_reason,
    wait_tasks_idle,
)
from bll.todos import local_store
from bll.todos.meeting_todos import collect_open_todos
from bll.todos import model as todo_model
from bll.todos.model import KIND_MEETING, TodoItem, aggregate

#: 取会后待办时那一句（进度）；名字不叫 *_NOTE（铁律 12 的护栏按名字认「说明」）
FETCHING_TEXT = "正在取会后待办"


def _log(msg: str) -> None:
    print(f"[todo_feed] {msg}", file=sys.stderr, flush=True)


def _now():
    """北京时间现在（`bll.clock.now`，naive datetime）。"""
    from bll.clock import now

    return now()


def _parse_meeting_key(key: str):
    """`meeting:<mid>:<card_id>` → (mid, card_id)；认不出返回 None。"""
    parts = str(key or "").split(":")
    if len(parts) != 3 or parts[0] != KIND_MEETING:
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


class TodoFeed(QObject):
    """首页待办栏的数据源。见文件头。"""

    changed = Signal()
    busy_changed = Signal(bool)

    #: 建 client 的工厂（测试注入假的；None = `BrainClient.from_login`）。交给每一个 BrainTask
    client_factory: Optional[Callable[[], Any]] = None

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._manual: List[TodoItem] = []
        self._meeting: List[TodoItem] = []
        self._manual_loaded = False
        self._store_note = ""
        self._meeting_note = ""
        self._progress = ""
        self._fetching = False
        #: 上一次成功取回会后待办的时刻（`time.monotonic()`）；None = 还没成功过
        self._last_ok: Optional[float] = None
        self._reads = ReadGeneration()
        self._tasks: Set[BrainTask] = set()
        #: 每张卡最新那一次勾的序号（写失败只翻最新那一次）
        self._toggle_seq: Dict[str, int] = {}
        self._seq = 0
        #: 每张卡「开始改之前服务器上是什么」（复核抓到：连勾两下都失败，只按最新那一次的 before 翻，
        #: 会停在第一次勾出来的假值上）。写成功时更新成服务器确认的值，全部回来了才清
        self._pending_before: Dict[str, bool] = {}
        #: 会后待办是在哪个账号下取的（`bll.brain.session.fingerprint()`）；None = 还没取过。
        #: 换了账号要清掉上一个人的、重取（复核抓到：登出之后上一个账号的会后待办还挂在首页上）
        self._fp_seen: Optional[str] = None
        #: 换账号那一刻正有一趟在取：旧那趟作废（代次已翻），跑完之后按新账号再取一次
        self._refetch_after = False
        #: 上一次取失败的时刻：失败后 `_FAIL_BACKOFF_S` 内不再自动重试（每次导单、改单都会触发阶段刷新，
        #: 服务器挂了不该每次都去撞一下）；强制（换账号）不受它限
        self._last_fail: Optional[float] = None

    #: 取失败之后隔多久才再自动试（秒）
    _FAIL_BACKOFF_S = 60.0

    # ================================================================ 读

    def items(self) -> List[TodoItem]:
        """两源合成的全部清单，含没到点的、做完的（侧栏「待办」页摆它；顺序见 `bll.todos.model.aggregate`）。"""
        self._ensure_manual_loaded()
        return aggregate(self._manual, self._meeting)

    def home_items(self, now=None) -> List[TodoItem]:
        """首页那一条摆的：到点了、没做完的（`model.due_open`）。`now` 缺省北京时间现在。"""
        return todo_model.due_open(self.items(), now or _now())

    def due_unnotified(self, now=None) -> List[TodoItem]:
        """该弹提醒的那几条（`model.due_unnotified`）。"""
        self._ensure_manual_loaded()
        return todo_model.due_unnotified(self._manual, now or _now())

    def next_remind(self, now=None):
        """下一个还没到的提醒时间（datetime）；没有回 None。"""
        self._ensure_manual_loaded()
        return todo_model.next_remind(self._manual, now or _now())

    def note(self) -> str:
        """一句说明：会后待办取的结果 / 为什么没取，外加手写待办那边的说明（有才带）。"""
        parts = []
        if self._fetching:
            parts.append(self._progress or FETCHING_TEXT)
        elif self._meeting_note:
            parts.append(self._meeting_note)
        if self._store_note:
            parts.append(self._store_note)
        return "　".join(parts)

    def is_busy(self) -> bool:
        return self._fetching

    # ================================================================ 会后待办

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
        """账号换了没有（含登出）。换了就把上一个人的会后待办清掉、节流归零、在取的那趟作废。"""
        fp = self._fingerprint()
        if self._fp_seen is not None and fp == self._fp_seen:
            return False
        first = self._fp_seen is None
        self._fp_seen = fp
        if first:
            return True
        self._meeting = []
        self._meeting_note = ""
        self._last_ok = None
        self._last_fail = None
        self._pending_before.clear()
        self._toggle_seq.clear()
        self._reads.next()                       # 在取的那趟交回来也不要
        if self._fetching:
            self._refetch_after = True
        self.changed.emit()
        return True

    def refresh_meetings(self, force: bool = False) -> bool:
        """去服务器收会后待办。起了线程返回 True；没起（节流、正在取、没会话、断网）返回 False，
        原因在 `note()`。

        `force=True` = 现在就取（绕过节流与失败退避）。换账号那条路**不是**它——走 `on_identity_changed()`，
        账号真换了才清掉重取，没换照节流走：原先壳层每次进设置页都 force 一次，一进设置页就打
        一轮 1 + 30 次请求（复核抓到，同 C1 那条教训）。
        """
        changed = self._account_changed()
        if self._fetching:
            return False
        from bll.brain import settings as brain_settings

        s = brain_settings.load_settings()
        now = time.monotonic()
        if not changed and not force:
            if self._last_ok is not None and now - self._last_ok < float(s.todo_refresh_minutes) * 60:
                return False
            if self._last_fail is not None and now - self._last_fail < self._FAIL_BACKOFF_S:
                return False
        why = self._session_reason()
        if why:
            self._meeting_note = f"会后待办没取：{why}"
            self.changed.emit()
            return False
        limit = int(s.todo_max_customers)
        gen = self._reads.next()
        self._fetching = True
        self._progress = ""

        def job(client, cancel, progress):
            return collect_open_todos(
                client, max_customers=limit, cancel=cancel,
                progress=lambda d, t: progress(f"{FETCHING_TEXT}（{d}/{t} 个客户）"))

        task = self._start(job, "取会后待办", lambda r, e, g=gen: self._on_fetched(g, r, e),
                           finished=self._on_fetch_finished)
        task.progress.connect(self._on_progress)
        self.busy_changed.emit(True)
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

    def _on_progress(self, text: str) -> None:
        self._progress = str(text or "")
        self.changed.emit()

    def _on_fetched(self, gen: int, result: Any, err: Any) -> None:
        if not self._reads.is_current(gen):
            return
        if err is not None:
            self._meeting_note = f"会后待办没取到：{getattr(err, 'message', err)}"
            self._last_fail = time.monotonic()
            return
        items, note = result
        self._meeting = list(items)
        self._meeting_note = str(note or "")
        self._last_ok = time.monotonic()
        self._last_fail = None

    def _on_fetch_finished(self) -> None:
        self._fetching = False
        self._progress = ""
        self.busy_changed.emit(False)
        self.changed.emit()
        if self._refetch_after:
            self._refetch_after = False
            self.refresh_meetings()

    def set_meeting_done(self, key: str, done: bool) -> bool:
        """勾 / 取消勾一条会后待办：先改本地、再写服务器，写失败放回去。清单里没有这一条返回 False。"""
        parsed = _parse_meeting_key(key)
        item = next((t for t in self._meeting if t.key == key), None)
        if parsed is None or item is None:
            return False
        mid, card_id = parsed
        # 记「开始改之前服务器上是什么」：连勾几下只记第一下之前的（后面那几下的 before 是本地的假值）
        self._pending_before.setdefault(key, bool(item.done))
        item.done = bool(done)
        self._seq += 1
        seq = self._seq
        self._toggle_seq[key] = seq
        self.changed.emit()
        self._start(lambda c, _cancel, _progress: c.set_card(mid, card_id, resolved=bool(done)),
                    "正在改待办",
                    lambda r, e, k=key, s=seq: self._on_toggled(k, s, r, e),
                    writes=True)
        return True

    def _on_toggled(self, key: str, seq: int, result: Any, err: Any) -> None:
        latest = self._toggle_seq.get(key) == seq
        item = next((t for t in self._meeting if t.key == key), None)
        if err is not None:
            self._meeting_note = f"待办没改成：{getattr(err, 'message', err)}"
            # 翻回服务器上确认过的那个值（不是这一下之前的本地值）：连勾两下都失败，
            # 服务器什么都没存，本地也得回到最初那个
            if item is not None and key in self._pending_before:
                item.done = self._pending_before[key]
            if latest:
                self._toggle_seq.pop(key, None)
                self._pending_before.pop(key, None)
            self.changed.emit()
            return
        resolved = getattr(result, "resolved", None)
        if isinstance(resolved, bool):
            if latest and item is not None:
                item.done = resolved
            if key in self._pending_before:
                self._pending_before[key] = resolved      # 服务器确认到这一步了：之后失败翻回这里
        if latest:
            self._toggle_seq.pop(key, None)
            self._pending_before.pop(key, None)
        self.changed.emit()

    # ================================================================ 手写的

    def _ensure_manual_loaded(self) -> None:
        if self._manual_loaded:
            return
        # 读成了才记「读过」：先置位的话，读失败一次之后手写待办就静默变成空清单、再也不重读
        self._manual = local_store.load()
        self._manual_loaded = True
        self._store_note = local_store.last_note()

    def reload_manual(self) -> None:
        """别处改过 todos.json（明言AI 的待办工具，2026-10-14）：内存里那份作废、下次用到时重读，并通知界面。
        不重读的话，人之后在界面上勾一下就把内存里那份整份写回去——AI 刚加的被冲掉、刚删的被写回来。"""
        self._manual_loaded = False
        self.changed.emit()

    def add_manual(self, title: str, remind_at="") -> TodoItem:
        """加一条手写待办（可带提醒时间）。空白标题、认不出的提醒时间抛 ValueError（中文）；
        落盘失败不抛，条目照样在清单里、原因在 `note()`。"""
        self._ensure_manual_loaded()
        item = local_store.add(title, remind_at)
        self._manual.append(item)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return item

    def set_manual_done(self, key: str, done: bool) -> bool:
        self._ensure_manual_loaded()
        item = next((t for t in self._manual if t.key == key), None)
        if item is None:
            return False
        item.done = bool(done)
        if not local_store.set_done(key, bool(done)):
            local_store.save(self._manual)          # 文件里没有它（上一次没存上）：整份写回
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    def update_manual(self, key: str, *, title=None, remind_at=None) -> bool:
        """改一条手写待办的内容 / 提醒时间。空白标题、认不出的提醒时间抛 ValueError；清单里没有返回 False。"""
        self._ensure_manual_loaded()
        item = next((t for t in self._manual if t.key == key), None)
        if item is None:
            return False
        new_title = None if title is None else str(title).strip()
        if new_title is not None and not new_title:
            raise ValueError(local_store.EMPTY_TITLE_MSG)
        new_remind = None if remind_at is None else todo_model.remind_text(remind_at)
        if new_title is not None:
            item.title = new_title
        if new_remind is not None and new_remind != item.remind_at:
            item.remind_at, item.notified = new_remind, False
        if not local_store.update(key, title=new_title, remind_at=new_remind):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    def mark_notified(self, keys) -> None:
        """这几条的提醒弹过了（到点提醒那边调）。"""
        self._ensure_manual_loaded()
        wanted = {str(k) for k in (keys or [])}
        hit = [t for t in self._manual if t.key in wanted]
        if not hit:
            return
        for t in hit:
            t.notified = True
        if local_store.mark_notified(wanted) < len(hit):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()

    def snooze(self, keys, minutes: int, now=None) -> int:
        """「稍后再提醒」：这几条挪到 `minutes` 分钟以后再提醒。返回挪了几条。"""
        self._ensure_manual_loaded()
        when = todo_model.snoozed(now or _now(), minutes)
        wanted = {str(k) for k in (keys or [])}
        hit = [t for t in self._manual if t.key in wanted]
        for t in hit:
            t.remind_at, t.notified = when, False
        if hit and local_store.snooze(wanted, when) < len(hit):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return len(hit)

    def clear_done(self) -> int:
        """删掉做完的手写待办。返回删了几条。"""
        self._ensure_manual_loaded()
        kept = [t for t in self._manual if not t.done]
        gone = len(self._manual) - len(kept)
        if not gone:
            return 0
        self._manual = kept
        if local_store.clear_done() < gone:
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return gone

    def remove_manual(self, key: str) -> bool:
        self._ensure_manual_loaded()
        kept = [t for t in self._manual if t.key != key]
        if len(kept) == len(self._manual):
            return False
        self._manual = kept
        if not local_store.remove(key):
            local_store.save(self._manual)
        self._store_note = local_store.last_note()
        self.changed.emit()
        return True

    # ================================================================ 任务

    def _session_reason(self) -> str:
        """现在连不连得上明言大脑（不发请求）：连得上空串，连不上中文原因。注入了工厂就不判。
        判据只此一份：`brain_tasks.session_reason`（2026-10-04 第五波合并，原先这里与客户页各抄一份）。"""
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

    def wait_idle(self, ms: int = 3000) -> bool:
        """等这里发出去的任务都回来（回来之后又发的也等），再 processEvents 三次。都回来了返回 True。
        写法只此一份：`brain_tasks.wait_tasks_idle`（2026-10-04 第五波合并）。"""
        return wait_tasks_idle(self._tasks, ms)
