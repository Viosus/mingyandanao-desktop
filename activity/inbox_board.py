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

import dataclasses
import logging
import math
import sys
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from bll import errtext

#: 测试缝：True = start() 当场跑完（不起线程）
SYNC = False
#: 测试缝：False = 资源页刷新之后不自动排（conftest 缺省关）
AUTO = True
#: `scan` 段两格的代码层缺省（与 `bll.inbox.config.INBOX_DEFAULTS` 同值；升级上来的机器读不到新加的配置段那个坑）
CONTINUE_AFTER_S = 5
RETRY_AFTER_MIN = 10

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


class InboxWorker(QThread):
    """跑一轮：比指纹、重算、读文件。"""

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
        super().__init__(parent)
        self._ids = [int(i) for i in order_ids]
        self._known = dict(known or {})
        self._force = {int(i) for i in force}
        self._old = {int(i) for i in include_old}
        self._stop = False
        self._yield = False
        #: 这一轮没跑到的单（让路 / 停止时交回调度重新排）
        self.remaining: list[int] = []
        #: 一时没读成、还在冷却期内的单（调度算好交来的）：指纹只差 `|retry` 时这一轮不排
        self._cooling = {int(i) for i in cooling}
        #: 变了但这一轮因 `max_orders` 没轮到的单（不含带 `|retry` 的）：调度停几秒接着排
        self.leftover: list[int] = []
        #: 这一轮读到的 `scan` 段（调度拿它定接着排要停几秒、冷却多久，不在界面线程上再读一遍配置）
        self.scan_cfg: dict = {}
        #: 这一轮读到的公司知识（工厂能不能做由 AI 照它判，2026-10-15）；None = 没读成，evaluate 读本机快照
        self._pages = None

    def request_stop(self) -> None:
        self._stop = True

    def request_yield(self) -> None:
        """人点了一单（进文件夹、重新核对、让 AI 读一遍）：这一轮尽快让路，没跑到的交回去重排。"""
        self._yield = True

    def stopping(self) -> bool:
        return self._stop or self._yield

    def start(self, *args) -> None:  # noqa: D102
        if SYNC:
            self._execute()
            self.finished.emit()
            return
        super().start(*args)

    def run(self) -> None:  # noqa: D102
        self._execute()

    def _execute(self) -> None:
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - 原因五花八门，一条都不许让线程带着异常死掉
            print(f"[inbox] 连库失败：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self.failed.emit(errtext.said(exc) if isinstance(exc, OSError) and errtext.said(exc) else "打不开数据库，这一轮没核对")
            return
        try:
            self._work(conn)
        except Exception:  # noqa: BLE001 - 堆栈只进日志
            _log.exception("收件箱后台核对出错")
            self.failed.emit("收件箱这一轮核对出错了，已记进日志")
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _work(self, conn) -> None:
        from bll.inbox import ai_read, evidence, policy, service
        from bll.inbox.config import inbox_settings

        from bll.ai import availability
        from bll.inbox.config import plant_settings

        # 收件规则与收件检查项（2026-10-04 / 2026-10-14）：一轮读一次，交给这一轮的每一次 evaluate（`policy.load` 永不抛；
        # 规则开关关着时规则是空的，检查项照读）。清单 = 模板 + 数据盘 + 这家公司加的 / 停的那一层（`rules.settings`）——
        # 指纹、判定、读文件都用这一份。读不到的那句话由 evaluate 放进每单的「说明」，这里不另说
        current = inbox_settings()          # 盖过上一次那一层也不要紧：policy.load 取回它记着的底重拼
        rules = policy.load(conn, settings=current)
        settings = rules.settings or current
        self.scan_cfg = dict(settings.get("scan") or {})
        # 工厂能不能做由 AI 照知识库判（2026-10-15）：公司知识一轮读一次（顺手刷本机快照），交给这一轮的每一次 evaluate；
        # plant.yaml 不再用来判，不再为它顺手去服务器取（`ensure_plant` 留着没人调）
        plant = plant_settings()
        knowledge = self._knowledge_pages(conn)
        ai_on = bool((settings.get("ai") or {}).get("enabled", True))
        try:
            ok, _why = availability.llm_available() if ai_on else (False, "")
            ai_ready = ai_on and bool(ok)
        except Exception:  # noqa: BLE001 - 判不出就当用不上（堆栈进日志）
            _log.exception("收件箱判断模型能不能用时出错")
            ai_ready = False
        # 工艺审核（2026-10-19，`bll/inbox/process_review`）：知识库变了就让模型重读一次参数表（公司共享、一库一份），
        # 这一轮的每一次 evaluate 零模型逐片判；参数表换了，指纹跟着变，列着的单整批重算（受 max_orders 限速）
        plant_tag = ""
        try:
            from bll.inbox import process_review

            plant_record, said = process_review.ensure(conn, settings, knowledge, ai_ready, should_stop=self.stopping)
            if said:
                print(f"[inbox] 工艺参数表：{said}", file=sys.stderr, flush=True)
            plant_tag = process_review.record_tag(plant_record)
        except Exception:  # noqa: BLE001 - 旁路：堆栈进日志，这一轮照旧按存着的那份判
            _log.exception("收件箱读工艺参数表出错")
        # 指纹带上全局那一截：配置改了、模型从用不上变成用得上（登录之后）、收件规则确认 / 改 / 关掉了，每一单都该重算、补读
        tag = service.global_tag(settings, plant, ai_ready, service.rules_tag(conn, rules),
                                 knowledge=service.knowledge_version(knowledge))
        if plant_tag:
            tag = f"{tag}|{plant_tag}"
        self._pages = knowledge
        fps, files = service.fingerprints(conn, self._ids, extra=tag)
        changed = [oid for oid in self._ids if oid not in self._force and fps.get(oid) != self._known.get(oid)]
        # 一时没读成的（指纹只差 `|retry` 记号：资料没变）在冷却期内不排；资料变了指纹就变了，照算（2026-10-05）
        changed = [oid for oid in changed
                   if not (oid in self._cooling and self._known.get(oid) == f"{fps.get(oid, '')}|retry")]
        # 带 retry 记号的（上一轮一时没成的）排在最后：模型断着的时候，它们不许每轮都占满 max_orders、
        # 把后面真有新文件的单饿死（2026-09-28 复核：max_orders=1 时 A 被重读 12 次，B 一次都没核对）
        changed.sort(key=lambda o: str(self._known.get(o) or "").endswith("|retry"))
        todo = [oid for oid in self._ids if oid in self._force] + changed
        # 至少一单：写成 0 / 负数时一轮一单都不排，「接着排」就会原地打转（每一轮交回的都是同一批）
        limit = max(1, int((settings.get("scan") or {}).get("max_orders") or 30))
        todo = todo[: max(limit, len(self._force))]
        # 没轮到的变动单交回调度接着排（只差 `|retry` 记号的不进这一串：它们照旧等下一次刷新、受冷却期管；
        # 带着记号但资料又变了的照进——新文件不该等到下一次刷新）
        picked = set(todo)
        self.leftover = [oid for oid in changed
                         if oid not in picked and self._known.get(oid) != f"{fps.get(oid, '')}|retry"]
        # 客户写法表这一轮一份（`evidence.CustomerNames`：客户表这一轮只扫一趟），**绝不跨轮**
        names = evidence.CustomerNames(conn)
        for n, oid in enumerate(todo):
            if self._stop:
                return
            if self._yield:
                self.remaining = todo[n:]
                return
            interrupted = False
            try:
                interrupted = self._one(conn, oid, fps, files, settings, plant, ai_on, rules, ai_ready, names)
            except Exception:  # noqa: BLE001 - 一单出错不许整轮作废（后面那些单的状态片永远空着）
                _log.exception("收件箱核对订单 %s 出错", oid)
                self.ai_said.emit(oid, "这一单这次没核对成")
            if self._yield:
                # 让路：读到一半的这一单（若有）连同没跑到的，交回调度排在人点的那一单后面
                self.remaining = ([oid] if interrupted else []) + todo[n + 1:]
                return

    def _one(self, conn, oid: int, fps: dict, files: dict, settings: dict, plant: dict, ai_on: bool,
             rules=None, ai_ready=None, names=None) -> bool:
        """跑一单。返回这一单的读文件是不是被「让路」打断了（打断了要交回去重排）。
        `rules`：这一轮读到的收件规则（`_work` 读一次），两次 evaluate 都用它。
        `ai_ready`：这一轮模型用不用得上（`_work` 问一次）；`names`：这一轮的客户写法表。

        2026-10-04 卡顿与瘦身（原先一单最多读四遍库里那一单、读后记录逐份查两遍）：这一单的行只 `evidence.load` 一次，
        两次 evaluate 与 `read_order` 共用；读完文件**存下了东西**（`stored_where` 非空：读到的、记成没读成的、
        改存本机的）才再算一遍，否则结论与第一次一字不差，只在要重来时给第一次那份的指纹打 `|retry` 记号再交一次。
        模型用不上时不进 `read_order`（2026-10-15 起不再说「AI 这次没读：原因」）。"""
        from bll.inbox import ai_read, evidence, service

        if ai_ready is None:
            ai_ready = ai_on
        data = evidence.load(conn, oid, files=files.get(oid), names=names)
        if data is None:
            return False
        res = service.evaluate(conn, oid, files=files.get(oid), settings=settings, plant=plant, rules=rules,
                               data=data, names=names)
        if res is None:
            return False
        res.fingerprint = fps.get(oid, "")
        res = self._without_knowledge(conn, oid, data, res, settings, ai_ready)
        self._deliver(conn, oid, data, res, settings)
        if not ai_on:
            return False
        # 读后记录用第一次 evaluate 取好的那一份（`data.facts`），不再查库
        pending, _old = ai_read.pending_files(conn, data, settings, include_old=oid in self._old)
        if not pending:
            std_said = self._standards(conn, oid, data, res, settings, plant, rules, names, files, ai_ready)
            said = self._capability(conn, oid, data, res, settings, plant, rules, names, files, ai_ready)
            self.ai_said.emit(oid, "；".join(x for x in (std_said, said) if x))
            return False
        if not ai_ready:
            # 模型用不上：不读（不存、不打记号：模型回来时全局那一截变了，整批重算）。上一回挂着的那句清掉
            self.ai_said.emit(oid, "")
            return False
        self.reading.emit(oid, len(pending))
        report = ai_read.read_order(conn, oid, files=files.get(oid), include_old=oid in self._old,
                                    should_stop=self.stopping, settings=settings, data=data)
        self.reading.emit(oid, 0)
        said: list = []
        if report.stopped and self._stop:
            said.append("已停下来了")
        if not report.stopped:
            # 客户加工标准对国标（2026-10-25，`bll/inbox/standards`）：文件读完之后比；存了记录就当「存下了东西」再算一遍
            std = self._standards_scan(conn, data, settings, ai_ready)
            report.stored_where |= set(std.stored_where)
            report.retry = report.retry or std.retry
            said.extend(std.said)
        # 有一时没成的、没轮到的：指纹打个记号，下一次扫到时照样重来（别让它就此「算过了」）
        again_fp = fps.get(oid, "")
        if report.retry or report.left or report.stopped:
            again_fp += "|retry"
        if report.retry and not report.left and not report.stopped:
            # 只有「一时没成」才进冷却期；每单 20 份没读完、按了停止的不算（那是还没轮到，下一次照常接着读）
            self.retried.emit(oid)
        # 读文件这段时间人可能在页签上填了 / 免了一项：交结论之前重读草稿（一条查询），别拿读之前的答案盖掉它
        drafts_moved = evidence.refresh_drafts(conn, data)
        if report.stored_where or drafts_moved:
            again = service.evaluate(conn, oid, files=files.get(oid), settings=settings, plant=plant, rules=rules,
                                     data=data, names=names)
        elif again_fp != res.fingerprint:
            again = dataclasses.replace(res, fingerprint=again_fp)      # 什么都没存：结论不变，只换记号
        else:
            again = None                                                 # 一字不差的那一份已经交过了
        if again is not None:
            again.fingerprint = again_fp
            again = self._without_knowledge(conn, oid, data, again, settings, ai_ready)
            if report.stored_where or drafts_moved:
                self._deliver(conn, oid, data, again, settings)        # 结论真算过第二遍：状态也跟着再判一次
            else:
                self.evaluated.emit(oid, again)                        # 只换了 |retry 记号：结论没变，状态不用再判
        if not report.stopped:
            # 还没读完的那几份（一时没读成、这一轮没轮到）：工厂能不能做先不按它们判，读完了照「新文件」再判
            unsettled = ()
            if report.retry or report.left:
                try:
                    still, _old2 = ai_read.pending_files(conn, data, settings, include_old=oid in self._old)
                    unsettled = tuple(int(f["id"]) for f in still)
                except Exception:  # noqa: BLE001 - 数不出来就当都没读完（宁可这一轮不判）
                    _log.exception("收件箱数还没读完的文件出错")
                    unsettled = tuple(int(f["id"]) for f in pending)
            said.append(self._capability(conn, oid, data, again if again is not None else res, settings, plant,
                                         rules, names, files, ai_ready, unsettled=unsettled))
        self.ai_said.emit(oid, "；".join(x for x in said if x))
        return bool(report.stopped and self._yield and not self._stop)

    def _standards_scan(self, conn, data, settings: dict, ai_ready: bool):
        """这一单里还没比过的客户加工标准逐份比（`standards.scan_order`）。模型用不上时不比。永不抛。"""
        from bll.inbox import standards

        if not ai_ready:
            return standards.ScanReport()
        try:
            return standards.scan_order(conn, data, settings, self._pages, should_stop=self.stopping)
        except Exception:  # noqa: BLE001 - 旁路：堆栈进日志，这一单别的结论照交
            _log.exception("收件箱比客户加工标准出错")
            return standards.ScanReport()

    def _standards(self, conn, oid: int, data, res, settings: dict, plant: dict, rules, names, files,
                   ai_ready: bool) -> str:
        """文件都读过了的那条路：比客户加工标准，存了就再算一遍交出去。返回要说的那一句。"""
        std = self._standards_scan(conn, data, settings, ai_ready)
        if std.stored_where:
            data.facts = {}
            self._emit_again(conn, oid, data, res, settings, plant, rules, names, files)
        return "；".join(x for x in std.said if x)

    def _knowledge_pages(self, conn):
        """这一轮的公司知识（顺手按刷新间隔刷本机快照）。读不成回 None：evaluate 照本机快照判，这一轮的指纹不带知识那一截。"""
        try:
            from bll.knowledge.sources import load_pages

            pages, _status = load_pages(conn, owner="")
            return pages
        except Exception:  # noqa: BLE001
            _log.exception("收件箱读公司知识出错")
            return None

    def _capability(self, conn, oid: int, data, res, settings: dict, plant: dict, rules, names, files,
                    ai_ready: bool, *, unsettled=()) -> str:
        """工厂能不能做（2026-10-15 由 AI 照知识库判，`bll/inbox/capability_ai`）。返回要说的那一句（空 = 没事）。

        **一单存一份、只在文件夹里有新文件时重判**（用户 2026-10-15「只有文件夹里新加了文件再重新判，已经判过的保存就行」）：
        `res.capability_pending`（`capability_ai.needs_judging`）为真才动——没判过、文件夹里有存着的那份没见过的文件、
        上一次知识库里一页都挑不出。人点「让 AI 读一遍」（`include_old`）整单重判。
        - 新文件还没读完（`unsettled`）而这一单已经判过：这一轮不判，读完了再判（判早了，读完那份就不会再判了）；
        - 交给模型的那一段跟存着的那份一个字没差（新文件里没有新东西）：不问模型，只记下见过这几份文件；
        - 知识库里一页都挑不出：不问模型（`_without_knowledge` 在交结论之前已经存好、照它摆了）；
        - 文件夹里没有新文件、存着的判断里有几种没判出来：只补判那几种（`_capability_partial`，2026-10-22）。"""
        from bll.inbox import capability_ai

        if getattr(res, "capability", None) is None:
            return ""                                   # 开关关着 / 清单上没有「加工」：不判
        force = oid in self._old
        if not getattr(res, "capability_pending", False) and not force:
            return ""
        if not getattr(res, "products", None):
            return ""
        record = getattr(res, "capability_record", None)
        if unsettled and record is not None and not force:
            return ""
        if not ai_ready or self._stop or self._yield:
            return ""
        job = capability_ai.prepare(data, res.items, res.products, settings, pages=self._pages,
                                    said=getattr(res, "requirements", None) or ())
        if job is None:
            return ""
        if not job.key:
            return ""                                   # 知识库里一页都挑不出：不问模型（`_without_knowledge` 已经存好、说了）
        if (record is not None and record.get("ok") and not force
                and not capability_ai.new_files(record, data)):
            # 文件夹里没有新文件：只补判存着的判断里没判出来的那几种（2026-10-22 用户「只重判没判出来的」）
            return self._capability_partial(conn, oid, data, res, settings, plant, rules, names, files, record, job,
                                            unsettled=unsettled)
        if (record is not None and record.get("ok") and not force
                and str(record.get("key") or "") == job.key):
            # 新文件读完了，交给模型的那一段一个字没变：判断照旧，只记下见过这几份（不花 token）
            kept = capability_ai.finish(record, job, data, unsettled=unsettled,
                                        judged_at=str(record.get("judged_at") or ""))
            if capability_ai.store(conn, oid, kept, settings):
                self._emit_again(conn, oid, data, res, settings, plant, rules, names, files)
            return ""
        self.reading.emit(oid, 1)
        try:
            got, _why, transient = capability_ai.judge(job, settings, should_stop=self.stopping)
        finally:
            self.reading.emit(oid, 0)
        if got is None:
            if transient:
                # 一时没成（连不上、限流、停了）：不存，指纹打 `|retry` 记号，下一次扫到时照样再判（同读文件那一条）
                fp = str(res.fingerprint or "")
                if not fp.endswith("|retry"):
                    self.evaluated.emit(oid, dataclasses.replace(res, fingerprint=f"{fp}|retry"))
                if not self._stop:
                    self.retried.emit(oid)
            # 没判成（一时的、或模型回的不能用）：页签上那一组照旧写「判断不了」，这里不另说为什么（2026-10-15，
            # 「工厂能不能做这次没判成：…」是讲 AI 那一步的，删了）
            return ""
        if not capability_ai.store(conn, oid, capability_ai.finish(got, job, data, unsettled=unsettled), settings):
            return "工厂能不能做判出来了，没存下来"
        self._emit_again(conn, oid, data, res, settings, plant, rules, names, files)
        return ""

    def _capability_partial(self, conn, oid: int, data, res, settings: dict, plant: dict, rules, names, files,
                            record: dict, job, *, unsettled=()) -> str:
        """只补判没判出来的那几种产品（`capability_ai.unsettled_names`）：只把这几种交给模型，结果并进存着的那一份
        （`merge_partial`），别的几种一个字不动、不重问。每种只补一次——没按格式回答的也记下补过，不来回问；
        一时没成（连不上、限流、停了）不记，下一轮再补。"""
        from bll.inbox import capability_ai

        todo = capability_ai.unsettled_names(record, capability_ai.current_names(res.products),
                                             capability_ai.sizes_of(res.products))
        if not todo:
            return ""
        sub = capability_ai.prepare(data, res.items, res.products, settings, pages=self._pages,
                                    said=getattr(res, "requirements", None) or (), only=todo)
        if sub is None or not sub.key:
            return ""
        self.reading.emit(oid, 1)
        try:
            got, _why, transient = capability_ai.judge(sub, settings, should_stop=self.stopping)
        finally:
            self.reading.emit(oid, 0)
        if got is None and transient:
            fp = str(res.fingerprint or "")
            if not fp.endswith("|retry"):
                self.evaluated.emit(oid, dataclasses.replace(res, fingerprint=f"{fp}|retry"))
            if not self._stop:
                self.retried.emit(oid)
            return ""
        merged = capability_ai.merge_partial(record, got, todo)
        if not capability_ai.store(conn, oid, capability_ai.finish(merged, job, data, unsettled=unsettled), settings):
            return "工厂能不能做判出来了，没存下来"
        self._emit_again(conn, oid, data, res, settings, plant, rules, names, files)
        return ""

    def _without_knowledge(self, conn, oid: int, data, res, settings: dict, ai_ready: bool):
        """该判的单、知识库里一页都挑不出时：在交出这一单的结论**之前**定下来——存一份「知识库里没有」（不问模型），
        结论照它摆，不另交一次结论、也不再算一遍；界面线程那条 evaluate 读的是同一份，两边说的一字不差。
        模型用不上的这一轮不动（照「还没判」摆，也不写库）；知识库里有东西、判过的、不该判的，原样交回 `res`。"""
        from bll.inbox import capability_ai

        if not ai_ready or getattr(res, "capability", None) is None or not getattr(res, "capability_pending", False):
            return res
        if not getattr(res, "products", None):
            return res
        record = getattr(res, "capability_record", None)
        if record is not None and not record.get("no_knowledge"):
            return res
        try:
            job = capability_ai.prepare(data, res.items, res.products, settings, pages=self._pages,
                                        said=getattr(res, "requirements", None) or ())
        except Exception:  # noqa: BLE001 - 整理不出来就照原样交，后面那一步再试
            _log.exception("收件箱整理工厂能力判断出错")
            return res
        if job is None or job.key:
            return res
        if record is None or capability_ai.new_files(record, data):
            fresh = capability_ai.no_knowledge_record(job, data)
            if not capability_ai.store(conn, oid, fresh, settings):
                return res
            record = fresh
        return dataclasses.replace(res, capability=capability_ai.verdict_of(record), capability_record=record,
                                   capability_pending=False)

    def _emit_again(self, conn, oid: int, data, res, settings: dict, plant: dict, rules, names, files) -> None:
        """存了这一单的判断之后零模型再算一遍、交出去（指纹照这一单原来那一份）。"""
        from bll.inbox import service

        again = service.evaluate(conn, oid, files=files.get(oid), settings=settings, plant=plant, rules=rules,
                                 data=data, names=names)
        if again is not None:
            again.fingerprint = res.fingerprint
            self._deliver(conn, oid, data, again, settings)

    def _deliver(self, conn, oid: int, data, res, settings: dict) -> None:
        """交出一份结论：先按它标订单状态（`status_sync.sync`，改了就发 `status_changed`），再发 `evaluated`
        ——先发状态，资源页重画那张卡片时行里的码已经是新的。标状态出错只进日志（sync 自己接住），结论照交。"""
        from bll.inbox import customer_link, status_sync

        change = status_sync.sync(conn, res, data=data, settings=settings)
        if change is not None:
            self.status_changed.emit(int(change.order_id), str(change.new))
        # 认出的客户名对不上档案就建档、是简写就记别名（2026-10-25，`bll/inbox/customer_link`）：与标状态一样只在交结论这一刻写
        customer_link.sync(conn, res)
        self.evaluated.emit(oid, res)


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
        if not AUTO or self._closing:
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
        if order_id is None or self._closing:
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
        """`scan` 段里的一个数（最近一轮读到的那份；读不出 / 不像数 / 负数用缺省，夹到 [0, top]）。"""
        try:
            value = float((self._scan_cfg or {}).get(key, default))
        except (TypeError, ValueError):
            value = float(default)
        if not math.isfinite(value):          # `.nan` 一路漏到 int() 抛在 `_on_finished` 里，转圈就停不下来
            value = float(default)
        return min(max(value, 0.0), float(top))

    def _cooling(self, ids, force) -> set:
        """这一批里还在冷却期的（一时没读成之后不满 `scan.retry_after_min` 分钟）；人点的那几单不受限。"""
        window = self._scan_number("retry_after_min", RETRY_AFTER_MIN, 24 * 60) * 60.0
        if window <= 0 or not self._retry_at:
            return set()
        now = time.monotonic()
        return {oid for oid in ids
                if oid not in force and oid in self._retry_at and now - self._retry_at[oid] < window}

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
