"""AI 收件箱的调度（2026-09-28）：资源页卡片上的状态片、文件夹里「AI收件箱」页签的数据都从这里来。

- **什么时候算**：资源页 `refresh()` 列完订单后交来列着的那些单（`scan`）——后台线程按指纹
  （`service.fingerprints`：五路并集下的文件 + 订单改动时间 + 人工答案改动时间）只重算变了的。
  资源页导入完本来就会 `refresh()`；别的页（对话页拖放、核对页导入、AI 写库）发 `stage_changed`
  → 资源页 `mark_folders_dirty` → 下次列的时候重算；**插件直写 `erpf_files`、别的机器导入的文件
  也是靠指纹变了被发现的**（应用里没有文件监视，也不新加）。进文件夹、点「重新核对」直接排这一单（`recheck`）。
- **线程里做什么**：自己 `db.connect()`；每一单先跑零模型那一遍、马上交出结论，再把这一单还没读过的
  文件逐份送 qwen（`ai_read.read_order`），读到东西就再算一遍交出去。停下来不存半截（`ai_read` 那边管）。
  2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——读不了、没读成、模型用不上、没判成这几句
  不再交给页签（`ai_said` 只剩没核对成 / 停下来了 / 判出来没存下来）。
- **一单读一遍库**（2026-10-04 卡顿与瘦身）：`evidence.load` 一次，两次 evaluate 与 `read_order` 共用；读后记录一次
  evaluate 一条 `IN` 查询；三种表单草稿一条查询；客户写法表一轮一份（`evidence.CustomerNames`，绝不跨轮，
  `scan` / `recheck` 时作废）；读完文件存下了东西才再算一遍；模型用不上时不进 `read_order`。
  一单七份文件实测（隔离库）：后台一轮 53～111 条语句 → 19～32 条，界面线程那条 evaluate 28 → 13 条
  （`tests/test_inbox_perf_round.py` 锁着上限）。
- **收件规则**（2026-10-04）：一轮读一次（`policy.load`，开关关着是一份空的），版本并进指纹的全局那一截
  （`service.rules_tag`：规则一确认 / 改 / 关掉，列着的单下一轮整批重算），交给这一轮的两处 evaluate。
  界面线程那条（资源页 `_inbox_evaluate_now`）不传，由 evaluate 自己现读——同一个函数，结论一样。
- **全查并补漏**（2026-10-05，用户 10-04 在「照旧全查 / 全查并补漏 / 只查看得见的 / 点开才查」里选的）：什么时候查、
  查哪些单不变（列着的都比指纹，只重算变了的，一轮最多 `scan.max_orders` 单）；补三处——交来的顺序是卡片的顺序
  （资源页 `_inbox_scan(self._order_rows)`，屏幕上靠前的先核对）；一轮没轮到的变动单，这一轮跑完停
  `scan.continue_after_s` 秒自己接着排、直到排完（`_on_finished` → `_continue`；按了停止、关窗、换库、`AUTO` 关着
  都不排，计时器带代号 `_chain_gen`，作废的到点什么都不做）；一时没读成（指纹只差 `|retry`）的单在
  `scan.retry_after_min` 分钟内不自动重读（`_retry_at`，只记在内存里：重开程序第一次刷新照旧重读一次），
  资料变了照算、人点「重新核对」不受限。
- **订单状态跟着结论标**（2026-10-24，`bll/inbox/status_sync`）：每交出一份结论之前先 `sync`（`_deliver`）——标完之前按缺项数写
  「信息收集中 / 信息补充中」，标完之后基线里没有的文件 / 人工答案出现写「信息N次补充完成」；改了码先发 `status_changed(oid, code)`
  再发 `evaluated`，资源页据此改行里的码、重画卡片。自动改写不碰 `updated_at`（指纹那一截），不会自己触发下一轮。
- **建窗口时不跑、不碰库**：第一次 `scan` 在资源页第一次 `refresh` 之后。
- **收尾接 `finished` 不接 `done`**：线程怎么结束都要把「忙」撤掉，转圈必停。

两个测试缝（同 `upload_tasks.SYNC` 的写法）：`SYNC = True` 时 `start()` 当场在调用线程上跑完；
`AUTO = False` 时资源页刷新不自动排——conftest 缺省关掉，免得几十条既有的资源页用例平白多起一条线程。
"""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal

# 一轮的活、调度那两样纯判断、`scan` 段两格的代码层缺省（CONTINUE_AFTER_S / RETRY_AFTER_MIN，与
# `bll.inbox.config.INBOX_DEFAULTS` 同值）2026-10-27 挪进 `bll/inbox/board.py`（网页版同一份），这里转引
from bll.inbox.board import CONTINUE_AFTER_S, RETRY_AFTER_MIN, Pass, cooling as _cooling_of, scan_number  # noqa: F401

#: 测试缝：True = start() 当场跑完（不起线程）
SYNC = False
#: 测试缝：False = 资源页刷新之后不自动排（conftest 缺省关）
AUTO = True
#: `scan` 段两格的代码层缺省（与 `bll.inbox.config.INBOX_DEFAULTS` 同值）：2026-10-27 起定义在 `bll/inbox/board.py`，这里转引

_log = logging.getLogger(__name__)


def db_key() -> str:
    """「连的是哪个库」的一个短名：卡片状态缓存按它分开存（两个库的订单 id 会撞号）。不含口令。
    判据 2026-10-14 挪到 `bll/store/db_identity.db_key`（明言AI 的对话文件名单也按它分库存），这里转调。"""
    from bll.store.db_identity import db_key as _key

    return _key()


def _forget_customers() -> None:
    """资源页刷新（别的页改了客户资料也走这里：`stage_changed` → 下次列的时候 `scan`）、人点一单时：
    正在跑的那一轮手上的客户写法表下一次用时重读（`evidence.CustomerNames` 只活一轮，这里再收一道）。"""
    try:
        from bll.inbox import evidence

        evidence.forget_customer_names()
    except Exception:  # noqa: BLE001 - 收不了最坏是这一轮用的还是轮开头那份
        pass


class InboxWorker(QThread, Pass):
    """跑一轮：比指纹、重算、读文件（活在 `bll/inbox/board.Pass`，这里只把它交出的东西接到信号上、放进线程）。"""

    #: (订单 id, InboxResult)
    evaluated = Signal(int, object)
    #: 某一单的订单状态按结论改了（`bll/inbox/status_sync`，2026-10-24）：(订单 id, 新的码)。先于同一次的 `evaluated` 发
    status_changed = Signal(int, str)
    #: (订单 id, 正在读的文件份数；0 = 这一单读完了)
    reading = Signal(int, int)
    #: (订单 id, 后台那一轮这一单的一句结果：没核对成 / 停下来了 / 工厂能不能做判出来了没存下来；空 = 没事)。
    #: 2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——「AI 这次没读」「《X》这次没读成」「模型这会儿用不上」
    #: 「工厂能不能做这次没判成」不再从这里说
    ai_said = Signal(int, str)
    #: 连不上库之类，整轮没跑成（中文原因）
    failed = Signal(str)
    #: (订单 id) 这一单读文件一时没成（连不上模型、原件一时取不回）：调度记下时刻，冷却期内不自动重读
    retried = Signal(int)

    def __init__(self, order_ids, *, known: dict, force=(), include_old=(), cooling=(), parent=None) -> None:
        QThread.__init__(self, parent)
        # 一轮的活与它记着的那几格（`_ids` `_known` `_force` `_old` `_cooling` `remaining` `leftover` `scan_cfg` `_pages`）
        # 2026-10-27 挪进 `bll/inbox/board.Pass`（网页版同一份）
        Pass.__init__(self, order_ids, known=known, force=force, include_old=include_old, cooling=cooling)

    def start(self, *args) -> None:  # noqa: D102
        if SYNC:
            self._execute()
            self.finished.emit()
            return
        super().start(*args)

    def run(self) -> None:  # noqa: D102
        self._execute()

    def emit_evaluated(self, oid: int, res) -> None:  # noqa: D102 - 钩子接到信号上
        self.evaluated.emit(oid, res)

    def emit_status(self, oid: int, code: str) -> None:  # noqa: D102
        self.status_changed.emit(oid, code)

    def emit_reading(self, oid: int, count: int) -> None:  # noqa: D102
        self.reading.emit(oid, count)

    def emit_ai_said(self, oid: int, text: str) -> None:  # noqa: D102
        self.ai_said.emit(oid, text)

    def emit_failed(self, text: str) -> None:  # noqa: D102
        self.failed.emit(text)

    def emit_retried(self, oid: int) -> None:  # noqa: D102
        self.retried.emit(oid)


class InboxBoard(QObject):
    """资源页手里的那一份：每单的状态片、最近一次的结论、后台那一轮的一句结果；排队起线程。"""

    #: 某一单的状态变了（界面重画那张卡片 / 页签）
    changed = Signal(int)
    #: 某一单的**订单状态**（`orders.status`）按结论改了：(订单 id, 新的码)。后台那一轮的转发自 `InboxWorker.status_changed`，
    #: 界面线程上算的那两条路由资源页 `put_status` 交进来；资源页据此改行里的码、重画卡片与文件夹那一行
    status_changed = Signal(int, str)
    #: 有没有线程在跑
    busy_changed = Signal(bool)
    #: 整轮没跑成（中文原因）
    failed = Signal(str)
    #: 换了库，缓存整份换了：界面把已经摆好的卡片全部重摆（旧库的状态片不许挂在新库同号的单上）
    all_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        #: 关窗口收尾之后：不再起任何线程（排在队里的导入回调还会 refresh → scan，C32 那一族）
        self._closing = False
        self._key = ""
        self._states: dict[int, dict] = {}
        self._loaded = False
        self._results: dict = {}
        self._reading: set[int] = set()
        self._ai_said: dict[int, str] = {}
        self._worker: InboxWorker | None = None
        self._queue: list[int] = []
        self._queue_force: set[int] = set()
        self._queue_old: set[int] = set()
        self._stopped = False
        #: 一时没读成的单：最近一次的时刻（`time.monotonic()`）。冷却期内后台不自动重读（只在内存里）
        self._retry_at: dict[int, float] = {}
        #: 「接着排」计时器的代号：停止、关窗、换库时加一，到点的计时器认不出代号就什么都不做
        self._chain_gen = 0
        #: 最近一轮读到的 `scan` 段（定冷却多久用；还没跑过一轮就用代码缺省）
        self._scan_cfg: dict = {}
        #: 这个岗位用不用得了 AI收件箱（`bll/auth/features.py` 的 `orders.inbox`，2026-11-02；资源页按身份设）：
        #: 关着时不起线程、不排队，卡片状态片回空串——用不了的功能界面上根本不摆
        self._enabled = True

    def set_enabled(self, on: bool) -> None:
        """资源页按岗位开关（建页一次、换身份再设一次）：关掉时停下正在跑的、清掉排着的。"""
        on = bool(on)
        if on == self._enabled:
            return
        self._enabled = on
        if not on:
            self.stop()
            self._reading.clear()
        self.all_changed.emit()

    @property
    def enabled(self) -> bool:
        return self._enabled

    # ------------------------------------------------------------ 读

    def _ensure_loaded(self) -> None:
        """按「现在连的是哪个库」取卡片状态缓存。**每次扫之前都认一遍**：在设置页登录 / 换公司之后库就换了，
        不重启程序的话，原先那一份会把 A 库的「缺 12 项」挂在 B 库同号的那一单上（2026-09-28 复核）。"""
        from bll.inbox import chip_cache

        key = db_key()
        if self._loaded and key == self._key:
            return
        switched = self._loaded
        if self._loaded and self._key:
            chip_cache.save(self._key, self._states)
        self._key = key
        self._states = chip_cache.load(self._key)
        self._results.clear()
        self._ai_said.clear()
        self._retry_at.clear()            # 两个库的订单 id 会撞号
        self._chain_gen += 1              # 排着的「接着排」是上一个库的单，作废
        self._loaded = True
        if switched:
            self.all_changed.emit()

    def chip(self, order_id) -> tuple[str, str, str]:
        """(状态片的字, 级别, 悬停那一行)。还没算过返回三个空串。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return "", "", ""
        if not self._enabled:
            return "", "", ""           # 这个岗位用不了收件箱：卡片上不摆状态片
        if not self._loaded:
            # 第一次摆卡片时就把本机缓存读进来（只读配置与一个小文件，不连库）：卡片是先摆、后扫的，
            # 等到扫的时候才读，指纹没变的那些单就一直空着——缓存等于白存
            self._ensure_loaded()
        st = self._states.get(oid)
        if oid in self._reading and str((st or {}).get("level") or "") != "done":
            # 完单的单照旧写「完单」（2026-10-19）：合同开出去了，后台在读文件不是这张卡片要说的事
            return "正在读", "busy", str((st or {}).get("tooltip") or "")
        if not st:
            return "", "", ""
        return str(st.get("chip") or ""), str(st.get("level") or ""), str(st.get("tooltip") or "")

    def result(self, order_id):
        return self._results.get(int(order_id)) if order_id is not None else None

    def ai_said(self, order_id) -> str:
        return self._ai_said.get(int(order_id), "") if order_id is not None else ""

    def is_busy(self) -> bool:
        return self._worker is not None

    # ------------------------------------------------------------ 排

    def scan(self, order_ids) -> None:
        """资源页列完订单后交来列着的那些单：指纹变了的才重算。"""
        if not AUTO or self._closing or not self._enabled:
            return
        self._ensure_loaded()
        _forget_customers()
        # 新列的这一批会把该核对的都交进来：上一批没轮到、正等着「接着排」的那一串作废，不重复排
        self._chain_gen += 1
        self._enqueue(order_ids)

    def recheck(self, order_id, *, include_old: bool = False) -> None:
        """这一单立刻重算（进文件夹、「重新核对」、「让 AI 读一遍」）。

        后台正跑着一整轮时，**叫它让路**：人点的这一单排到最前，那一轮没跑到的（连同读到一半的）交回来排在后面
        （2026-09-28 复核：原先要等整轮跑完——最多 30 单、每单 20 份、每份十几秒——人点了等于没点）。"""
        if order_id is None or self._closing or not self._enabled:
            return
        self._ensure_loaded()
        _forget_customers()
        oid = int(order_id)
        self._stopped = False
        self._queue_force.add(oid)
        if include_old:
            self._queue_old.add(oid)
        if self._worker is not None:
            self._worker.request_yield()
        self._enqueue([oid], front=True)

    def put_result(self, order_id, res) -> None:
        """页面当场算好的一份（补答写完就在界面线程上零模型算一遍，不排队——人刚填的那一格要立刻看得见）。"""
        if order_id is None or res is None:
            return
        self._ensure_loaded()
        self._on_evaluated(int(order_id), res)

    def stop(self) -> None:
        """「停止」：这一轮停下来，排着的也不跑了。"""
        self._stopped = True
        self._chain_gen += 1                  # 排着的「接着排」作废
        self._queue.clear()
        self._queue_force.clear()
        self._queue_old.clear()
        if self._worker is not None:
            self._worker.request_stop()

    def _enqueue(self, order_ids, *, front: bool = False) -> None:
        ids = [int(i) for i in order_ids or [] if i is not None]
        if front:
            self._queue = ids + [i for i in self._queue if i not in ids]
        else:
            self._queue += [i for i in ids if i not in self._queue]
        if self._worker is None:
            self._start_next()

    def _start_next(self) -> None:
        if not self._queue:
            return
        ids, self._queue = self._queue, []
        force, self._queue_force = {i for i in self._queue_force if i in ids}, set()
        old, self._queue_old = {i for i in self._queue_old if i in ids}, set()
        known = {oid: str((self._states.get(oid) or {}).get("fp") or "") for oid in ids}
        cooling = self._cooling(ids, force)
        worker = InboxWorker(ids, known=known, force=force, include_old=old, cooling=cooling, parent=self)
        worker.chain_gen = self._chain_gen  # 交回「接着排」那一串时认这个：停止 / 新列一批 / 换库之后就作废
        worker.evaluated.connect(self._on_evaluated)
        worker.status_changed.connect(self.status_changed)
        worker.retried.connect(self._on_retried)
        worker.reading.connect(self._on_reading)
        worker.ai_said.connect(self._on_ai_said)
        worker.failed.connect(self.failed)
        worker.finished.connect(self._on_finished)       # 收尾接 finished（怎么结束都撤「忙」）
        self._worker = worker
        self._stopped = False
        self.busy_changed.emit(True)
        worker.start()

    # ------------------------------------------------------------ 收

    def put_status(self, order_id, code: str) -> None:
        """界面线程上算的那一份（进文件夹、补答之后）把订单状态改了：发同一个信号，资源页同一条路接。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return
        self.status_changed.emit(oid, str(code or ""))

    def _on_evaluated(self, oid: int, res) -> None:
        self._results[oid] = res
        if not str(getattr(res, "fingerprint", "") or "").endswith("|retry"):
            self._retry_at.pop(oid, None)  # 读成了 / 资料变了重算过了：出冷却期
        text, level = res.chip()
        self._states[oid] = {"fp": res.fingerprint, "chip": text, "level": level, "tooltip": res.tooltip()}
        self.changed.emit(oid)

    def _on_reading(self, oid: int, count: int) -> None:
        if count:
            self._reading.add(oid)
        else:
            self._reading.discard(oid)
        self.changed.emit(oid)

    def _on_ai_said(self, oid: int, text: str) -> None:
        self._ai_said[oid] = text
        self.changed.emit(oid)

    def _on_retried(self, oid: int) -> None:
        self._retry_at[int(oid)] = time.monotonic()

    def _scan_number(self, key: str, default: float, top: float) -> float:
        """`scan` 段里的一个数（最近一轮读到的那份；判据在 `bll/inbox/board.scan_number`，网页版同一份）。"""
        return scan_number(self._scan_cfg, key, default, top)

    def _cooling(self, ids, force) -> set:
        """这一批里还在冷却期的（一时没读成之后不满 `scan.retry_after_min` 分钟）；人点的那几单不受限
        （判据在 `bll/inbox/board.cooling`）。"""
        window = self._scan_number("retry_after_min", RETRY_AFTER_MIN, 24 * 60) * 60.0
        return _cooling_of(ids, force, self._retry_at, window, time.monotonic())

    def _schedule_rest(self, leftover) -> None:
        """一轮因 `max_orders` 没轮到的变动单：停 `scan.continue_after_s` 秒自己接着排（2026-10-05「全查并补漏」）。
        按了停止、关窗、`AUTO` 关着都不排；计时器带代号，停止 / 关窗 / 换库之后到点也不排。"""
        rest = [int(i) for i in leftover or [] if int(i) not in self._queue]
        if not rest or not AUTO or self._stopped or self._closing:
            return
        self._chain_gen += 1
        gen, key = self._chain_gen, self._key
        delay_ms = int(self._scan_number("continue_after_s", CONTINUE_AFTER_S, 600) * 1000)
        # 两个参数的写法（Win7 那套 PySide2 不认带上下文对象的三参数写法）；关窗之后到点由 `_closing` 挡住
        QTimer.singleShot(delay_ms, lambda: self._continue(gen, key, rest))

    def _continue(self, gen: int, key: str, ids) -> None:
        """「接着排」到点：代号没变、没停、没关窗、`AUTO` 开着、连的还是那个库，才排。"""
        if gen != self._chain_gen or self._closing or self._stopped or not AUTO:
            return
        if db_key() != key:
            return
        self._enqueue(ids)

    def _on_finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            # 同 upload_tasks._forget：先等线程真退出再松手，别让排队的信号送给一个没了的发送者
            if not SYNC and worker.isRunning():
                worker.wait(2000)
            # 让过路的那一轮：没跑到的交回来、排在人点的那几单后面，强制重算（指纹可能已被前半截更新过）
            back = [i for i in worker.remaining if i not in self._queue]
            if back and not self._stopped and not self._closing:
                self._queue += back
                self._queue_force.update(back)
                self._queue_old.update(i for i in back if i in worker._old)    # noqa: SLF001
            # 只读写自己设过的两格（测试里替身 worker 没有它们）
            self._scan_cfg = dict(getattr(worker, "scan_cfg", None) or self._scan_cfg)
            # 起跑之后按过停止（哪怕随后又点了一单、`_stopped` 已复位）、新列过一批、换过库：代号对不上，不接着排
            if getattr(worker, "chain_gen", None) == self._chain_gen and not getattr(worker, "_stop", False):
                self._schedule_rest(getattr(worker, "leftover", ()))
            worker.deleteLater()
        stuck = list(self._reading)
        self._reading.clear()
        for oid in stuck:
            self.changed.emit(oid)
        from bll.inbox import chip_cache

        chip_cache.save(self._key or db_key(), self._states)
        if self._queue and not self._stopped and not self._closing:
            self._start_next()
        else:
            self.busy_changed.emit(False)

    def shutdown(self) -> None:
        """关窗口时：停下、**等到线程退出**（进程退出时析构一条还在跑的 QThread 就是 qFatal）。

        之后再也不起线程（`_closing`）：closeEvent 返回之后，排在事件队列里的导入回调还会 refresh → scan，
        没有这道闸门就会在进程退出前起一条新线程——正是 main.py 注释里 C32 那一族（2026-09-28 复核）。
        不设短时限（同主窗口等 brain_tasks 那条）：模型调用走流式、每收一段就看停止标志，
        连库卡住时由连库超时兜着，不会等到天荒。"""
        self._closing = True
        self.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait()
