"""AI 收件箱后台一轮的活（2026-10-27 网页版第 7 期从 `activity/inbox_board.InboxWorker` 挪过来，电脑版与网页版同一份）。

一轮：比指纹（`service.fingerprints`）、只重算变了的、一单先零模型算一遍马上交出去，再把这一单还没读过的文件逐份送 qwen
（`ai_read.read_order`），读到东西就再算一遍交出去；客户加工标准对国标、工厂能不能做（AI 照知识库判）也在这一轮里。
口径与由来逐条写在 `activity/inbox_board.py` 文件头（调度那一半——排队、接着排、冷却、让路、关窗——照旧在那边，
那是 Qt 定时器与线程）。这里**不碰 Qt**：交出东西走下面几个 `emit_*` 钩子（缺省什么都不做），
电脑版 `InboxWorker(QThread, Pass)` 把它们接到信号上，网页版 `web/server/inbox.py` 接到这一家厂的那一份状态上。

调度要的两样纯判断也在这里（`scan_number`、`cooling`）：电脑版 `InboxBoard` 与网页版的调度共用，读的是同一份 `scan` 段。

方法名与属性名（`_ids` `_known` `_force` `_old` `_cooling` `_stop` `_yield` `remaining` `leftover` `scan_cfg` `_pages`、
`_work` `_one` `_capability` …）照搬原来那一份：用例拿它们打桩、子类化，挪过来之后一个字没改。
"""

from __future__ import annotations

import dataclasses
import logging
import math
import sys
import time

from bll import errtext

#: `scan` 段两格的代码层缺省（与 `bll.inbox.config.INBOX_DEFAULTS` 同值；升级上来的机器读不到新加的配置段那个坑）
CONTINUE_AFTER_S = 5
RETRY_AFTER_MIN = 10

_log = logging.getLogger(__name__)


def scan_number(cfg, key: str, default: float, top: float) -> float:
    """`scan` 段里的一个数（最近一轮读到的那份；读不出 / 不像数 / 负数用缺省，夹到 [0, top]）。"""
    try:
        value = float((cfg or {}).get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    if not math.isfinite(value):          # `.nan` 一路漏到 int() 抛在调度收尾里，转圈就停不下来
        value = float(default)
    return min(max(value, 0.0), float(top))


def cooling(ids, force, retry_at: dict, window_s: float, now: float | None = None) -> set:
    """这一批里还在冷却期的（一时没读成之后不满 `window_s` 秒）；人点的那几单（`force`）不受限。"""
    if window_s <= 0 or not retry_at:
        return set()
    now = time.monotonic() if now is None else now
    return {oid for oid in ids
            if oid not in force and oid in retry_at and now - retry_at[oid] < window_s}


@dataclasses.dataclass
class Round:
    """一轮读一次的那几样（`Pass._round`）。"""

    settings: dict
    rules: object
    plant: dict
    ai_on: bool
    ai_ready: bool
    tag: str


class Pass:
    """跑一轮：比指纹、重算、读文件。不碰 Qt；交出东西走 `emit_*`。"""

    def __init__(self, order_ids=(), *, known: dict | None = None, force=(), include_old=(), cooling=()) -> None:
        # 参数都有缺省：电脑版 `InboxWorker(QThread, Pass)` 里 PySide6 的 QThread.__init__ 会顺着 MRO 不带参数先调一次这里，
        # 之后 InboxWorker 再带着真参数调一次（第二次的为准）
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

    # ---- 交出东西的钩子（缺省什么都不做）

    def emit_evaluated(self, oid: int, res) -> None:
        """(订单 id, InboxResult)"""

    def emit_status(self, oid: int, code: str) -> None:
        """某一单的订单状态按结论改了（`bll/inbox/status_sync`）：先于同一次的 `emit_evaluated`"""

    def emit_reading(self, oid: int, count: int) -> None:
        """(订单 id, 正在读的文件份数；0 = 这一单读完了)"""

    def emit_ai_said(self, oid: int, text: str) -> None:
        """后台那一轮这一单的一句结果：没核对成 / 停下来了 / 判出来没存下来；空 = 没事"""

    def emit_failed(self, text: str) -> None:
        """连不上库之类，整轮没跑成（中文原因）"""

    def emit_retried(self, oid: int) -> None:
        """这一单读文件一时没成：调度记下时刻，冷却期内不自动重读"""

    # ---- 停与让路

    def request_stop(self) -> None:
        self._stop = True

    def request_yield(self) -> None:
        """人点了一单（进文件夹、重新核对、让 AI 读一遍）：这一轮尽快让路，没跑到的交回去重排。"""
        self._yield = True

    def stopping(self) -> bool:
        return self._stop or self._yield

    # ---- 一轮

    def _execute(self) -> None:
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - 原因五花八门，一条都不许让线程带着异常死掉
            print(f"[inbox] 连库失败：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self.emit_failed(errtext.said(exc) if isinstance(exc, OSError) and errtext.said(exc) else "打不开数据库，这一轮没核对")
            return
        try:
            self._work(conn)
        except Exception:  # noqa: BLE001 - 堆栈只进日志
            _log.exception("收件箱后台核对出错")
            self.emit_failed("收件箱这一轮核对出错了，已记进日志")
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _round(self, conn) -> "Round":
        """一轮读一次的那几样（收件规则与清单、工厂配置、公司知识、模型用不用得上、工艺参数表、指纹里全局那一截）。
        2026-11-08 从 `_work` 开头抽出来（散件审单 `bll/inbox/loose.LoosePass` 照用同一段），一条语句没多、没少。"""
        from bll.inbox import policy, service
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
        return Round(settings=settings, rules=rules, plant=plant, ai_on=ai_on, ai_ready=ai_ready, tag=tag)

    def _work(self, conn) -> None:
        from bll.inbox import evidence, service

        rnd = self._round(conn)
        settings, rules, plant, ai_on, ai_ready, tag = (rnd.settings, rnd.rules, rnd.plant, rnd.ai_on, rnd.ai_ready,
                                                        rnd.tag)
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
                self.emit_ai_said(oid, "这一单这次没核对成")
            if self._yield:
                # 让路：读到一半的这一单（若有）连同没跑到的，交回调度排在人点的那一单后面
                self.remaining = ([oid] if interrupted else []) + todo[n + 1:]
                return

    # ---- 散件审单换掉的那几处（2026-11-08，`bll/inbox/loose.LoosePass`；缺省就是一单一单的老样子）

    def _load(self, conn, oid: int, files: dict, names):
        """这一单要看的行（`evidence.load`）。"""
        from bll.inbox import evidence

        return evidence.load(conn, oid, files=files.get(oid), names=names)

    def _cap_store(self, conn, oid: int, record: dict, settings: dict) -> str:
        """存这一单的工厂能力判断（`capability_ai.store`，键 `cap-order-…`）。"""
        from bll.inbox import capability_ai

        return capability_ai.store(conn, oid, record, settings)

    def _cap_force(self, oid: int) -> bool:
        """这一单的工厂能不能做要不要整单重判（人点了「让 AI 读一遍」）。"""
        return oid in self._old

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
        data = self._load(conn, oid, files, names)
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
            self.emit_ai_said(oid, "；".join(x for x in (std_said, said) if x))
            return False
        if not ai_ready:
            # 模型用不上：不读（不存、不打记号：模型回来时全局那一截变了，整批重算）。上一回挂着的那句清掉
            self.emit_ai_said(oid, "")
            return False
        self.emit_reading(oid, len(pending))
        report = ai_read.read_order(conn, oid, files=files.get(oid), include_old=oid in self._old,
                                    should_stop=self.stopping, settings=settings, data=data)
        self.emit_reading(oid, 0)
        said: list = []
        if report.stopped and self._stop:
            said.append("已停下来了")
        if not report.stopped:
            # 客户加工标准对国标（2026-10-25，`bll/inbox/standards`）、客户加工要求对内控标准（2026-11-08，`internal_std`）：
            # 文件读完之后比；存了记录就当「存下了东西」再算一遍
            std = self._standards_scan(conn, data, settings, ai_ready, include_old=oid in self._old)
            report.stored_where |= set(std.stored_where)
            report.retry = report.retry or std.retry
            said.extend(std.said)
        # 有一时没成的、没轮到的：指纹打个记号，下一次扫到时照样重来（别让它就此「算过了」）
        again_fp = fps.get(oid, "")
        if report.retry or report.left or report.stopped:
            again_fp += "|retry"
        if report.retry and not report.left and not report.stopped:
            # 只有「一时没成」才进冷却期；每单 20 份没读完、按了停止的不算（那是还没轮到，下一次照常接着读）
            self.emit_retried(oid)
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
                self.emit_evaluated(oid, again)                        # 只换了 |retry 记号：结论没变，状态不用再判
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
        self.emit_ai_said(oid, "；".join(x for x in said if x))
        return bool(report.stopped and self._yield and not self._stop)

    def _standards_scan(self, conn, data, settings: dict, ai_ready: bool, *, include_old: bool = False):
        """这一单里还没比过的客户加工标准逐份比国标（`standards.scan_order`），再把客户的加工要求逐份比内控标准
        （`internal_std.scan_order`，2026-11-08；排在后面：客户标准摘出的条款它也要比）。两份报告并成一份。
        模型用不上时不比。永不抛。"""
        from bll.inbox import internal_std, standards

        report = standards.ScanReport()
        if not ai_ready:
            return report
        try:
            report = standards.scan_order(conn, data, settings, self._pages, should_stop=self.stopping)
        except Exception:  # noqa: BLE001 - 旁路：堆栈进日志，这一单别的结论照交
            _log.exception("收件箱比客户加工标准出错")
        if report.stopped:
            return report
        try:
            ics = internal_std.scan_order(conn, data, settings, self._pages, should_stop=self.stopping,
                                          include_old=include_old)
        except Exception:  # noqa: BLE001 - 旁路：堆栈进日志，这一单别的结论照交
            _log.exception("收件箱比内控标准出错")
            return report
        report.stored_where |= set(ics.stored_where)
        report.retry = report.retry or ics.retry
        report.stopped = report.stopped or ics.stopped
        report.read += ics.read
        report.said.extend(ics.said)
        return report

    def _standards(self, conn, oid: int, data, res, settings: dict, plant: dict, rules, names, files,
                   ai_ready: bool) -> str:
        """文件都读过了的那条路：比客户加工标准与内控标准，存了就再算一遍交出去。返回要说的那一句。"""
        std = self._standards_scan(conn, data, settings, ai_ready, include_old=oid in self._old)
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
        force = self._cap_force(oid)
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
            if self._cap_store(conn, oid, kept, settings):
                self._emit_again(conn, oid, data, res, settings, plant, rules, names, files)
            return ""
        self.emit_reading(oid, 1)
        try:
            got, _why, transient = capability_ai.judge(job, settings, should_stop=self.stopping)
        finally:
            self.emit_reading(oid, 0)
        if got is None:
            if transient:
                # 一时没成（连不上、限流、停了）：不存，指纹打 `|retry` 记号，下一次扫到时照样再判（同读文件那一条）
                fp = str(res.fingerprint or "")
                if not fp.endswith("|retry"):
                    self.emit_evaluated(oid, dataclasses.replace(res, fingerprint=f"{fp}|retry"))
                if not self._stop:
                    self.emit_retried(oid)
            # 没判成（一时的、或模型回的不能用）：页签上那一组照旧写「判断不了」，这里不另说为什么（2026-10-15，
            # 「工厂能不能做这次没判成：…」是讲 AI 那一步的，删了）
            return ""
        if not self._cap_store(conn, oid, capability_ai.finish(got, job, data, unsettled=unsettled), settings):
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
        self.emit_reading(oid, 1)
        try:
            got, _why, transient = capability_ai.judge(sub, settings, should_stop=self.stopping)
        finally:
            self.emit_reading(oid, 0)
        if got is None and transient:
            fp = str(res.fingerprint or "")
            if not fp.endswith("|retry"):
                self.emit_evaluated(oid, dataclasses.replace(res, fingerprint=f"{fp}|retry"))
            if not self._stop:
                self.emit_retried(oid)
            return ""
        merged = capability_ai.merge_partial(record, got, todo)
        if not self._cap_store(conn, oid, capability_ai.finish(merged, job, data, unsettled=unsettled), settings):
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
            if not self._cap_store(conn, oid, fresh, settings):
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
        """交出一份结论：先按它标订单状态（`status_sync.sync`，改了就 `emit_status`），再 `emit_evaluated`
        ——先发状态，资源页重画那张卡片时行里的码已经是新的。标状态出错只进日志（sync 自己接住），结论照交。"""
        from bll.inbox import customer_link, status_sync

        change = status_sync.sync(conn, res, data=data, settings=settings)
        if change is not None:
            self.emit_status(int(change.order_id), str(change.new))
        # 认出的客户名对不上档案就建档、是简写就记别名（2026-10-25，`bll/inbox/customer_link`）：与标状态一样只在交结论这一刻写
        customer_link.sync(conn, res)
        self.emit_evaluated(oid, res)
