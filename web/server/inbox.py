"""网页版 AI 收件箱的后台核对（2026-10-27 网页版第 7 期），照电脑版 `activity/inbox_board.InboxBoard`。

一家厂一个进程，所以**整个进程一份**（`InboxHub`，挂在 `AppState.inbox`），不是每个请求一份、也不是每个人一份——
卡片上那枚状态片、文件夹里「AI收件箱」页签的结论是这一家厂的事实，谁看都一样。

- **一轮的活就是电脑版那一份**：`bll/inbox/board.Pass`（比指纹、只重算变了的、一单先零模型算一遍、再把还没读过的文件
  逐份送 qwen、客户加工标准对国标、工厂能不能做）。这里只把它交出的东西记进内存（`_WebPass` 的几个 `emit_*`）。
- **调度照电脑版**：资源页列完订单交来列着的那些单（`scan`，指纹变了的才重算、一轮最多 `scan.max_orders` 单、没轮到的停
  `scan.continue_after_s` 秒接着排）；人进一单的文件夹 / 点「重新核对」/「让 AI 读一遍」排这一单（`recheck`，正跑着的那一轮让路）；
  一时没读成的单在 `scan.retry_after_min` 分钟内不自动重读（只记在内存里）；「停止」这一轮停下、排着的也不跑。
  两样纯判断（`scan_number` / `cooling`）与电脑版共用 `bll/inbox/board.py`。电脑版的 Qt 定时器在这里是 `threading.Timer`。
- **一条后台线程**（不是每个请求一条）：同一时间最多一轮在跑。线程里绑一份「这一家厂的后台」的请求上下文
  （`bll/context.py`：没有登录账号、没有维护权限、不受「只看已确认」限制，更改记录写「AI收件箱@网页」）——
  没绑的线程会去读服务器数据盘上那份进程凭证，谁登录过那台机器就算谁的。身份的 `via` 是 `cloud`，不然过不了连公司库那道闸门
  （2026-11-23 修，见 `_system_context`）。
- **卡片状态片的缓存**照电脑版存 `<data_root>/cache/inbox/orders.json`、按「连的是哪个库」分开（`bll/inbox/chip_cache`）。
- `auto`（`web.yaml` 的 `inbox.auto`，测试缺省关）关着时一条线程都不起：列订单不排、进文件夹不补读文件，
  页签上摆的照旧是请求里当场零模型算的那一份（`bll/inbox/actions.evaluate`）。`sync` 只给测试：一轮在调用线程上当场跑完。
- `version`：哪一单的状态变了就加一；浏览器拿它判「要不要再取一次」（页签开着、后台在读时隔几秒问一次）。
- **散件审单**（2026-11-08「AI审单」页「审几个文件」、手机经 `routers/mobile_bridge` 叫的那一路，`bll/inbox/loose.py`）：
  照旧**同一条线程**（MemoryMax 700M）——散件一批（`loose.chunk_files` 份）与订单一轮轮流；散件来了而订单那一轮在跑，请它让路
  （`request_yield`，没跑到的照电脑版交回队首）。每人最多排一组（新的顶掉排着的旧的）；读完一批还剩、这一批又读掉了几份才接着排。
  散件的结论只记在内存（最近 `_LOOSE_KEEP` 组），**不进**订单那几样（状态片、`_results`、卡片缓存）。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

from bll.inbox.board import CONTINUE_AFTER_S, RETRY_AFTER_MIN, Pass, cooling, scan_number

_LOG = logging.getLogger(__name__)

#: 后台那一轮在更改记录里写谁
ACTOR = "AI收件箱@网页"


def _db_key() -> str:
    from bll.store.db_identity import db_key

    return db_key()


def _forget_customers() -> None:
    try:
        from bll.inbox import evidence

        evidence.forget_customer_names()
    except Exception:  # noqa: BLE001 - 收不了最坏是这一轮用的还是轮开头那份
        pass


class _WebPass(Pass):
    """一轮：交出来的东西记进 `InboxHub`（在后台线程上调；hub 那边加锁）。"""

    def __init__(self, hub: "InboxHub", *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._hub = hub
        self.failed_said = ""

    def emit_evaluated(self, oid: int, res) -> None:
        self._hub._on_evaluated(int(oid), res)

    def emit_reading(self, oid: int, count: int) -> None:
        self._hub._on_reading(int(oid), int(count))

    def emit_ai_said(self, oid: int, text: str) -> None:
        self._hub._on_ai_said(int(oid), str(text or ""))

    def emit_failed(self, text: str) -> None:
        self.failed_said = str(text or "")
        self._hub._on_failed(self.failed_said)

    def emit_retried(self, oid: int) -> None:
        self._hub._on_retried(int(oid))


#: 散件审单的结论在内存里留最近几组（几个人各审几组；进程重启就没了——再审一次读过的不再读，几秒就出）
_LOOSE_KEEP = 50


def _loose_pass_type():
    """散件那一轮（`bll/inbox/loose.pass_class`）的网页版：交出来的东西记进 `InboxHub`。建一次。"""
    if _LOOSE_TYPE:
        return _LOOSE_TYPE[0]
    from bll.inbox import loose

    base = loose.pass_class()

    class _WebLoosePass(base):
        def __init__(self, hub: "InboxHub", key: tuple, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self._hub = hub
            self._key = key

        def emit_evaluated(self, oid: int, res) -> None:
            self._hub._on_loose_evaluated(self._key, res)

        def emit_reading(self, oid: int, count: int) -> None:
            self._hub._on_loose_reading(self._key, int(count))

        def emit_ai_said(self, oid: int, text: str) -> None:
            self._hub._on_loose_said(self._key, str(text or ""))

        def emit_failed(self, text: str) -> None:
            self._hub._on_loose_said(self._key, str(text or ""))

    _LOOSE_TYPE.append(_WebLoosePass)
    return _WebLoosePass


_LOOSE_TYPE: list = []


class InboxHub:
    """这一家厂的那一份：每单的状态片、最近一次的结论、后台那一轮的一句结果；排队起线程。"""

    def __init__(self, *, company: str = "", auto: bool = True, sync: bool = False) -> None:
        self.company = str(company or "")
        self.auto = bool(auto)
        #: 测试缝：True = 一轮在调用线程上当场跑完（不起线程）
        self.sync = bool(sync)
        self._lock = threading.RLock()
        self._closing = False
        self._key = ""
        self._loaded = False
        self._states: dict[int, dict] = {}
        self._results: dict = {}
        self._reading: set[int] = set()
        self._ai_said: dict[int, str] = {}
        self._queue: list[int] = []
        self._queue_force: set[int] = set()
        self._queue_old: set[int] = set()
        self._stopped = False
        self._retry_at: dict[int, float] = {}
        self._chain_gen = 0
        self._scan_cfg: dict = {}
        self._pass: _WebPass | None = None
        self._thread: threading.Thread | None = None
        self._timer: threading.Timer | None = None
        self.failed_said = ""
        self.version = 0
        #: 散件审单（文件头末条）：排着的组 {(谁, 审单键): {ids, username, reread}}、在跑的那一组、结论 {(谁, 审单键): {...}}
        self._loose_jobs: OrderedDict = OrderedDict()
        self._loose_running: tuple | None = None
        #: 同一个人换了一组之后，还在跑的旧的那一组：跑完不再接着排
        self._loose_superseded: set = set()
        self._loose: OrderedDict = OrderedDict()
        #: 下一轮先跑散件还是订单（轮流）
        self._loose_turn = True

    # ------------------------------------------------------------ 读

    def _ensure_loaded(self) -> None:
        """按「现在连的是哪个库」取卡片状态缓存（同电脑版 `_ensure_loaded`：换了库，原先那一份不许挂在新库同号的单上）。"""
        from bll.inbox import chip_cache

        key = _db_key()
        with self._lock:
            if self._loaded and key == self._key:
                return
            if self._loaded and self._key:
                chip_cache.save(self._key, self._states)
            self._key = key
            self._states = chip_cache.load(self._key)
            self._results.clear()
            self._ai_said.clear()
            self._retry_at.clear()
            self._chain_gen += 1
            self._loaded = True
            self.version += 1

    def chip(self, order_id) -> tuple[str, str, str]:
        """(状态片的字, 级别, 悬停那一行)。还没算过返回三个空串（同电脑版 `InboxBoard.chip`）。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return "", "", ""
        if not self._loaded:
            self._ensure_loaded()
        with self._lock:
            st = self._states.get(oid)
            if oid in self._reading and str((st or {}).get("level") or "") != "done":
                return "正在读", "busy", str((st or {}).get("tooltip") or "")
            if not st:
                return "", "", ""
            return str(st.get("chip") or ""), str(st.get("level") or ""), str(st.get("tooltip") or "")

    def level(self, order_id) -> str:
        return self.chip(order_id)[1]

    def result(self, order_id):
        with self._lock:
            return self._results.get(int(order_id)) if order_id is not None else None

    def ai_said(self, order_id) -> str:
        with self._lock:
            return self._ai_said.get(int(order_id), "") if order_id is not None else ""

    def is_busy(self) -> bool:
        with self._lock:
            return self._pass is not None

    def results(self, ids) -> list:
        """这几单最近一次的结论（「不算缺」小窗试跑、一句话写规则要用；没算过的不在里面）。"""
        with self._lock:
            return [self._results[int(i)] for i in ids or () if int(i) in self._results]

    # ------------------------------------------------------------ 排

    def scan(self, order_ids) -> None:
        """资源页列完订单交来列着的那些单：指纹变了的才重算。`auto` 关着什么都不做。"""
        if not self.auto or self._closing:
            return
        self._ensure_loaded()
        _forget_customers()
        with self._lock:
            self._chain_gen += 1          # 新列的这一批会把该核对的都交进来：等着「接着排」的那一串作废
        self._enqueue(order_ids)

    def recheck(self, order_id, *, include_old: bool = False) -> None:
        """这一单立刻重算（进文件夹、「重新核对」、「让 AI 读一遍」）。后台正跑着一整轮时叫它让路。"""
        if order_id is None or self._closing or not self.auto:
            return
        self._ensure_loaded()
        _forget_customers()
        oid = int(order_id)
        with self._lock:
            self._stopped = False
            self._queue_force.add(oid)
            if include_old:
                self._queue_old.add(oid)
            if self._pass is not None and isinstance(self._pass, _WebPass):
                self._pass.request_yield()        # 散件那一轮一批只几份，让它读完（2026-11-08 复审）
        self._enqueue([oid], front=True)

    def put_result(self, order_id, res) -> None:
        """请求里当场算好的一份（进文件夹、补答之后零模型算的）：记下，卡片与页签照它摆。"""
        if order_id is None or res is None:
            return
        self._ensure_loaded()
        self._on_evaluated(int(order_id), res)

    def stop(self) -> None:
        """「停止」：这一轮停下来，排着的也不跑了。"""
        with self._lock:
            self._stopped = True
            self._chain_gen += 1
            self._queue.clear()
            self._queue_force.clear()
            self._queue_old.clear()
            if self._pass is not None and isinstance(self._pass, _WebPass):
                self._pass.request_stop()
            elif self._pass is not None and self._closing:
                self._pass.request_stop()        # 进程退出：散件那一轮也停
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self.version += 1

    def _enqueue(self, order_ids, *, front: bool = False) -> None:
        ids = [int(i) for i in order_ids or [] if i is not None]
        with self._lock:
            if front:
                self._queue = ids + [i for i in self._queue if i not in ids]
            else:
                self._queue += [i for i in ids if i not in self._queue]
            idle = self._pass is None
        if idle:
            self._start_next()

    def _start_next(self) -> None:
        with self._lock:
            if self._closing or self._pass is not None:
                return
            if self._loose_jobs and (self._loose_turn or not self._queue):
                self._start_loose_locked()
                work = self._pass
            else:
                work = None
        if work is not None:
            self._launch(work)
            return
        with self._lock:
            if not self._queue or self._closing or self._pass is not None:
                return
            ids, self._queue = self._queue, []
            force, self._queue_force = {i for i in self._queue_force if i in ids}, set()
            old, self._queue_old = {i for i in self._queue_old if i in ids}, set()
            known = {oid: str((self._states.get(oid) or {}).get("fp") or "") for oid in ids}
            window = scan_number(self._scan_cfg, "retry_after_min", RETRY_AFTER_MIN, 24 * 60) * 60.0
            cool = cooling(ids, force, self._retry_at, window, time.monotonic())
            work = _WebPass(self, ids, known=known, force=force, include_old=old, cooling=cool)
            work.chain_gen = self._chain_gen
            self._pass = work
            self._stopped = False
            self._loose_turn = True                 # 这一轮跑订单，下一轮先让散件
            self.version += 1
        self._launch(work)

    def _launch(self, work) -> None:
        if self.sync:
            self._run(work)
            return
        thread = threading.Thread(target=self._run, args=(work,), name="web-inbox", daemon=True)
        with self._lock:
            self._thread = thread
        thread.start()

    def _run(self, work: _WebPass) -> None:
        """线程里跑一轮：绑这一家厂后台的那一份上下文（见文件头）。怎么结束都收尾。"""
        try:
            from bll import context

            with context.bind(self._system_context()):
                work._execute()                                   # noqa: SLF001 - 电脑版 InboxWorker 也是这么跑的
        except Exception:  # noqa: BLE001 - 一条都不许让线程带着异常死掉
            _LOG.exception("网页版收件箱后台核对出错")
        finally:
            self._finished(work)

    def _system_context(self):
        """这一家厂后台的身份：没有账号名、没有维护权限（`caps` 空）、不受限制（`limits` / `scope` / `features` 都是缺省）。

        **`via` 必须是 `cloud`**（2026-11-23 手机「审几个文件」读完只回一句「这台机器还没登录过公司账号，公司数据库要登录之后
        才能连」）：原先写的是 `cache`——那正是「未登录」的那个身份（`service._ANONYMOUS`），连公司库那道闸门
        （`bll/store/db.company_db_login_gate`）只认 `cloud`，于是线上（MySQL）每一轮一开库就被拦下，散件、订单都一份没读成；
        测试与本机连的是 SQLite、不过那道闸，所以一直没露出来。这个身份是本进程自己绑的（一家厂一个进程，连的是本厂下发的
        `db.yaml`），不是谁的令牌验出来的——闸门要的「公司库 = 公司账号」在这里就是「本厂的后台」。"""
        from bll.auth.service import Identity
        from bll.context import RequestContext

        ident = Identity(username="", membership="basic", via="cloud", server_id=self.company)
        return RequestContext(identity=ident, actor=ACTOR)

    # ------------------------------------------------------------ 收

    def _on_evaluated(self, oid: int, res) -> None:
        with self._lock:
            self._results[oid] = res
            if not str(getattr(res, "fingerprint", "") or "").endswith("|retry"):
                self._retry_at.pop(oid, None)
            text, level = res.chip()
            self._states[oid] = {"fp": res.fingerprint, "chip": text, "level": level, "tooltip": res.tooltip()}
            self.version += 1

    def _on_reading(self, oid: int, count: int) -> None:
        with self._lock:
            if count:
                self._reading.add(oid)
            else:
                self._reading.discard(oid)
            self.version += 1

    def _on_ai_said(self, oid: int, text: str) -> None:
        with self._lock:
            self._ai_said[oid] = text
            self.version += 1

    def _on_failed(self, text: str) -> None:
        with self._lock:
            self.failed_said = text
            self.version += 1

    def _on_retried(self, oid: int) -> None:
        with self._lock:
            self._retry_at[int(oid)] = time.monotonic()

    def _finished(self, work) -> None:
        from bll.inbox import chip_cache

        if not isinstance(work, _WebPass):
            self._loose_finished(work)
            return
        with self._lock:
            if self._pass is work:
                self._pass = None
                self._thread = None
            back = [i for i in work.remaining if i not in self._queue]
            if back and not self._stopped and not self._closing:
                self._queue += back
                self._queue_force.update(back)
                self._queue_old.update(i for i in back if i in work._old)    # noqa: SLF001
            self._scan_cfg = dict(work.scan_cfg or self._scan_cfg)
            rest = []
            if getattr(work, "chain_gen", None) == self._chain_gen and not work._stop:    # noqa: SLF001
                rest = [int(i) for i in work.leftover or () if int(i) not in self._queue]
            self._reading.clear()
            self.version += 1
            states, key = dict(self._states), self._key or _db_key()
        chip_cache.save(key, states)
        if rest:
            self._schedule_rest(rest)
        with self._lock:
            # 散件排着的（文件头末条）不受订单那一轮的「停止」管：照样接着跑
            more = (bool(self._queue) and not self._stopped or bool(self._loose_jobs)) and not self._closing
        if more:
            self._start_next()

    def _schedule_rest(self, rest) -> None:
        """一轮因 `max_orders` 没轮到的变动单：停 `scan.continue_after_s` 秒自己接着排（同电脑版 `_schedule_rest`）。"""
        with self._lock:
            if not self.auto or self._stopped or self._closing:
                return
            self._chain_gen += 1
            gen, key = self._chain_gen, self._key
            delay = scan_number(self._scan_cfg, "continue_after_s", CONTINUE_AFTER_S, 600)
        if self.sync:
            return                      # 测试里不排定时器（同电脑版：接着排的那一串由用例自己点）

        def go() -> None:
            with self._lock:
                ok = gen == self._chain_gen and not self._closing and not self._stopped and self.auto
            if ok and _db_key() == key:
                self._enqueue(rest)

        timer = threading.Timer(delay, go)
        timer.daemon = True
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = timer
        timer.start()

    # ------------------------------------------------------------ 散件审单（文件头末条）

    def read_loose(self, owner: str, username: str, file_ids, audit_key: str, *, reread: bool = False) -> dict:
        """排一组散件（调用方已按这个人收过一遍文件、算好审单键）：同一个人排着的旧的那一组顶掉；订单那一轮在跑就请它让路。
        回这一组此刻的样子（`loose_state`）。"""
        key = (str(owner or ""), str(audit_key or ""))
        ids = [int(i) for i in file_ids or () if i is not None]
        if not key[1] or not ids or not self.auto or self._closing:
            # `auto` 关着（测试、没开收件箱后台的厂）同订单那一路：不起线程，页上摆的照旧是请求里零模型现算的那一份
            return self.loose_state(owner, audit_key)
        with self._lock:
            for k in [k for k in self._loose_jobs if k[0] == key[0] and k != key]:
                self._loose_jobs.pop(k, None)
            running = self._loose_running
            if running is not None and running[0] == key[0] and running != key:
                self._loose_superseded.add(running)
            self._loose_superseded.discard(key)
            self._loose_jobs.pop(key, None)
            self._loose_jobs[key] = {"ids": ids, "username": str(username or ""), "reread": bool(reread)}
            entry = self._loose_entry_locked(key)
            entry["queued"] = True
            entry["said"] = ""
            self.version += 1
            busy = self._pass is not None
            if busy and isinstance(self._pass, _WebPass):
                self._pass.request_yield()
        if not busy:
            self._start_next()
        return self.loose_state(owner, audit_key)

    def loose_state(self, owner: str, audit_key: str) -> dict:
        """一组散件在这一份里的样子：{audit_key, reading, queued, said, left, busy, version}。"""
        key = (str(owner or ""), str(audit_key or ""))
        with self._lock:
            e = self._loose.get(key) or {}
            return {"audit_key": key[1], "reading": bool(e.get("reading")) or self._loose_running == key,
                    "queued": key in self._loose_jobs, "said": str(e.get("said") or ""), "left": int(e.get("left") or 0),
                    "busy": self._pass is not None, "version": self.version}

    def stop_loose(self, owner: str, audit_key: str) -> dict:
        """「停止」这一组：排着的不跑了，正在读的请它停。"""
        key = (str(owner or ""), str(audit_key or ""))
        with self._lock:
            self._loose_jobs.pop(key, None)
            if self._loose_running == key and self._pass is not None:
                self._pass.request_stop()
            self.version += 1
        return self.loose_state(owner, audit_key)

    def _loose_entry_locked(self, key: tuple) -> dict:
        entry = self._loose.pop(key, None) or {}
        self._loose[key] = entry
        while len(self._loose) > _LOOSE_KEEP:
            self._loose.popitem(last=False)
        return entry

    def _start_loose_locked(self) -> None:
        from bll.inbox import loose

        key, job = self._loose_jobs.popitem(last=False)
        work = _loose_pass_type()(self, key, job["ids"], username=job["username"], reread=job["reread"],
                                  chunk=loose.chunk_files(), force_judge=job.get("force_judge"))
        work.job = job
        self._pass = work
        self._loose_running = key
        self._loose_turn = False                 # 这一轮跑散件，下一轮先让订单
        entry = self._loose_entry_locked(key)
        entry["queued"] = False
        self.version += 1

    def _on_loose_evaluated(self, key: tuple, res) -> None:
        with self._lock:
            self._loose_entry_locked(key)["result"] = res
            self.version += 1

    def _on_loose_reading(self, key: tuple, count: int) -> None:
        with self._lock:
            self._loose_entry_locked(key)["reading"] = bool(count)
            self.version += 1

    def _on_loose_said(self, key: tuple, text: str) -> None:
        with self._lock:
            if text:
                self._loose_entry_locked(key)["said"] = text
                self.version += 1

    def _loose_finished(self, work) -> None:
        """散件那一轮收尾：还剩没读的、这一批又读掉了几份 → 排回队尾（让订单那边先走一轮）。"""
        with self._lock:
            key = getattr(work, "_key", None)
            if self._pass is work:
                self._pass = None
                self._thread = None
            if self._loose_running == key:
                self._loose_running = None
            if key is not None:
                entry = self._loose_entry_locked(key)
                entry["reading"] = False
                entry["left"] = int(getattr(work, "left", 0) or 0)
                job = dict(getattr(work, "job", None) or {})
                superseded = key in self._loose_superseded
                self._loose_superseded.discard(key)
                alive = not work._stop and not self._closing and not superseded and key not in self._loose_jobs  # noqa: SLF001
                if alive and getattr(work, "yielded", False):
                    # 让路了（没做完）：原样排回散件队首，「让 AI 读一遍」那一下的旗子照带
                    self._loose_jobs[key] = job
                    self._loose_jobs.move_to_end(key, last=False)
                    entry["queued"] = True
                elif alive and entry["left"] > 0 and int(getattr(work, "progressed", 0) or 0) > 0:
                    # 读了一批、还剩：排回队尾（让订单那边先走一轮）；读失败过的不再一批批重读，整份重判那一下等最后一批
                    force = job.get("force_judge", job.get("reread", False))
                    self._loose_jobs[key] = dict(job, reread=False, force_judge=force)
                    entry["queued"] = True
            self.version += 1
            more = (bool(self._queue) or bool(self._loose_jobs)) and not self._closing
        if more:
            self._start_next()

    def shutdown(self) -> None:
        """进程退出时：停下、等那条线程退出（模型调用走流式，每收一段就看停止标志）。"""
        self._closing = True
        self.stop()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=60)


__all__ = ["ACTOR", "InboxHub"]
