# -*- coding: utf-8 -*-
"""回路账：一单从资料进来、标收齐、出已制合同、录进 ERP，各走到哪一步、花了多久、人碰了几次（2026-12-15）。

由来：2026-12-15 用户定方针「回路挪到服务器上自己转、人只处理对不上的」，路线（`docs/claude/路线.md`）第 0 段第 2 条：
第 1 段上线之前先拿现有记录算一份底数，不然后面每一段都说不清值不值。用户当天「可以开始了」。

只读：本模块只发 SELECT，一行不写；命令行入口 `tools/loop_ledger.py` 连库之后还把会话设成只读，写语句会被库拒掉。
零 DDL、不加新记录——全是现成的几样：

- 建单：`orders.created_at`。
- 客户资料：`files` 里 `doc_kind` 不在 `customer_overview._NOT_CUSTOMER_DOC_KINDS` 的（空的也算）；取最早登记的那一份。
- 标收齐：`form_drafts("order-status")` 的 `first_complete_at`（`bll/inbox/status_sync`）。
- 收件箱人工答：`form_drafts("inbox")` 里 mode 是 fill / confirm / waive / ask 的格数（`bll/inbox/answers`）。
- 已制合同：`files.doc_kind = contract_final`，取最早登记的那一份。**用的是登记时间**：先登记、后来才改成已制合同的会偏早。
- 合同来历：`form_drafts("final-origin")` 的 `{文件编号: {by: assist, edits}}`（`bll/order_assist/finalize`）；
  没有记录的 = 人自己放进已制合同的。
- 录进 ERP：`form_drafts("erp-entry")` 与 `erp-entry:<文件编号>` 那几行（`bll/erp_entry`）的 status / saved_at / done_at。
  订单号有了却没有一行录完的 = 号是人手填的（在 ERP 里人自己录的，或建文件夹时就带着 JX 号），算「没走程序录」。
- 人手动作：`change_log` 这一单的行数，不算 note「自动」的（`status_sync` 自动改状态记的那种）。
  actor 是「账号@机器」，分不出是人点的还是明言AI 替人做的，一起算。
- 整理产物：`files.doc_kind = converted`（`any_export.DOC_KIND`，整理转出来存进本单的）。同一单有整理产物、最早一份不晚于
  首份已制合同的，算「合同是用整理做的」。
- 整理转了几次（2026-12-15 用户：「现在的整理功能的使用率还要查明」）：规则效果账 `rule_usage`（`bll/rules/usage`，各台电脑
  把本机转换回执补传上来，一次转换里带了的每条规则一行）里 feature = format 的，**同一时刻、同一台电脑、同一个账号、同一种单据算一次**。
  只数得到带了规则的那几种单据（合同、订单、对账单）；PDF 转 Excel、图纸这些不在里面；网页版服务端不补传，网页上转的也不在里面；
  账号是补传那一刻登录着的人；开发机自己转的用 `skip_machines` 剔掉。2026-12-15 照数据看过：转换都落在早 8 点到晚 5 点，
  看不出每天定时的后台任务混在里面。

口径：时间一律北京时间（库里存的就是，`bll/clock`）；缺的里程碑空着不算 0（铁律 3）；用时只拿两头都有、后头不早于前头的单算，
摆出 n；走到哪一步按走得最远的那一样算。

绕路（2026-12-15 用户「可以计数绕路」）：人没走系统这一步、回到老办法的地方，**只认程序看得到的事实、按步骤数、不按人排**
（同日拍的：不给人打满意度分，问人为什么另做）。判据只在 `DETOURS` 一份，底数与逐单表都照它。看不到的：订单助手「这一题没过去」
只在内存里、不进库；整理页转了没存进本单的，对不到是哪一单。

当场记下的绕路（同日用户「用户绕路的那一刻目前你就记录就行了」）：放已制合同、人手填订单号那一刻由 `bll/loop_detours`
记进 `form_drafts`，连同当时的情形（本单有没有整理产物、有没有已制合同、待录入单走到哪）；这里只数，按记下的时间算、
开发机同样剔掉。装了带这几处的版本才开始有，之前的单没有。
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from bll import loop_detours
from bll.formats.any_export import _LAYOUT_ZH
from bll.formats.any_export import DOC_KIND as _CONVERTED_KIND
from bll.numfmt import fmt_num
from bll.rules.store import USAGE
from bll.store.customer_overview import _NOT_CUSTOMER_DOC_KINDS, FINAL_CONTRACT_KIND

#: 一句 IN 最多几个参数（Win7 那套 SQLite 上限 999，常设规矩 ≤ 900）
_CHUNK = 900

_STATUS_FORM = "order-status"
_INBOX_FORM = "inbox"
_ORIGIN_FORM = "final-origin"
_ERP_FORM = "erp-entry"
_ERP_PREFIX = "erp-entry:"
#: 收件箱里人动过的那几种格（`bll/inbox/answers` 的四种 mode）
_HUMAN_MODES = ("fill", "confirm", "waive", "ask")
#: `status_sync` 自动改状态时更改记录的备注
_AUTO_NOTE = "自动"

#: 走到哪一步：从远到近，一单按走得最远的那一样归
STAGE_PUSHED = "程序录进了 ERP"
STAGE_PUSHING = "程序录 ERP 到一半"
STAGE_MANUAL_NO = "订单号是人手填的"
STAGE_FINAL = "出了已制合同、没录 ERP"
STAGE_COMPLETE = "标了收齐、没出合同"
STAGE_COLLECTING = "在收资料"
STAGE_EMPTY = "没有客户资料"
STAGES = (STAGE_PUSHED, STAGE_PUSHING, STAGE_MANUAL_NO, STAGE_FINAL, STAGE_COMPLETE, STAGE_COLLECTING, STAGE_EMPTY)

#: 审单人手答了几项以上算「答得多」（绕路的第四样）
MANY_ANSWERS = 10

#: 绕路：(名字, 这一单算不算, 底数是哪些单)。名字就是底数与逐单表上的字
DETOURS = (
    ("已制合同是别处做的（单里没有整理产物、也不是助手放的）",
     lambda x: x.finals > 0 and not x.final_by_format and not (x.assist_untouched or x.assist_edited),
     lambda x: x.finals > 0),
    ("系统里有已制合同、ERP 却是人手录的",
     lambda x: x.finals > 0 and x.manual_no,
     lambda x: x.finals > 0),
    ("存了待录入单、没录完",
     lambda x: x.erp_state in ("pending", "filled"),
     lambda x: bool(x.erp_state)),
    (f"审单人手答了 {MANY_ANSWERS} 项以上",
     lambda x: x.answers >= MANY_ANSWERS,
     lambda x: x.files > 0),
)

#: 各段用时：(名字, 前头那一样, 后头那一样)
SPANS = (
    ("首份资料到标收齐", "first_file", "complete"),
    ("首份资料到首份已制合同", "first_file", "first_final"),
    ("首份已制合同到程序录完 ERP", "first_final", "erp_done"),
    ("首份资料到程序录完 ERP", "first_file", "erp_done"),
)


@dataclass
class OrderLoop:
    """一单的回路账（一个文件夹一行）。"""

    order_id: int
    order_no: str = ""
    status: str = ""
    created: datetime | None = None
    first_file: datetime | None = None
    files: int = 0
    complete: datetime | None = None
    answers: int = 0
    first_final: datetime | None = None
    finals: int = 0
    assist_untouched: int = 0
    assist_edited: int = 0
    assist_edits: int = 0
    erp_saved: datetime | None = None
    erp_done: datetime | None = None
    erp_state: str = ""
    log_rows: int = 0
    converted: int = 0
    first_converted: datetime | None = None

    @property
    def final_by_format(self) -> bool:
        """已制合同是用整理做的：同一单有整理产物，最早一份不晚于首份已制合同。"""
        return (self.first_converted is not None and self.first_final is not None
                and self.first_converted <= self.first_final)

    @property
    def manual_no(self) -> bool:
        """有订单号、却没有一行是程序录完的。"""
        return bool(self.order_no) and self.erp_state != "done"

    @property
    def stage(self) -> str:
        if self.erp_state == "done":
            return STAGE_PUSHED
        if self.erp_state == "filled":
            return STAGE_PUSHING
        if self.manual_no:
            return STAGE_MANUAL_NO
        if self.finals:
            return STAGE_FINAL
        if self.complete is not None:
            return STAGE_COMPLETE
        if self.files:
            return STAGE_COLLECTING
        return STAGE_EMPTY

    @property
    def detours(self) -> list[str]:
        """这一单占了哪几样绕路（`DETOURS` 的名字）。"""
        return [name for name, hit, _base in DETOURS if hit(self)]

    @property
    def untouched_to_contract(self) -> bool:
        """到已制合同之前人没改一格：每一份已制合同都是助手放的、一格没改，收件箱也没人答过。"""
        return self.finals > 0 and self.assist_untouched == self.finals and self.answers == 0


@dataclass
class FormatRuns:
    """整理转了几次（规则效果账折出来的，口径见文件头）。"""

    total: int = 0
    machines: int = 0
    by_week: list = field(default_factory=list)     # [(那周周一 YYYY-MM-DD, 次数)]，按时间
    by_layout: list = field(default_factory=list)   # [(单据中文名, 次数)]，多的在前
    by_actor: list = field(default_factory=list)    # [(账号, 次数)]，多的在前


@dataclass
class Summary:
    """整批的底数。"""

    since: str
    runs: FormatRuns | None = None
    detours: list = field(default_factory=list)     # [(名字, 占了的单数, 底数)]
    with_converted: int = 0
    final_by_format: int = 0
    orders: int = 0
    by_stage: dict = field(default_factory=dict)
    finals: int = 0
    assist_untouched: int = 0
    assist_edited: int = 0
    assist_edits: int = 0
    untouched_to_contract: int = 0
    with_final: int = 0
    answers_median: float | None = None
    log_median: float | None = None
    with_files: int = 0
    spans: list = field(default_factory=list)      # [(名字, n, 中位天数, 75% 天数)]
    moments: list | None = None    # 当场记下的：[(名字, 次数, 几单, [(情形, 次数)])]；None = 没读


def _moment(value) -> datetime | None:
    """库里的时间（字串或 datetime）→ datetime；读不出 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip().replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _earliest(*values) -> datetime | None:
    got = [v for v in values if v is not None]
    return min(got) if got else None


def _json(text) -> dict:
    try:
        got = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _chunks(ids: list[int]):
    for i in range(0, len(ids), _CHUNK):
        yield ids[i:i + _CHUNK]


def collect(conn, since: str) -> list[OrderLoop]:
    """`since`（YYYY-MM-DD）当天及以后建的单，一单一行。只读。"""
    rows = conn.execute("SELECT id, order_no, status, created_at FROM orders WHERE created_at >= ? ORDER BY id",
                        (since,)).fetchall()
    loops = {int(r["id"]): OrderLoop(order_id=int(r["id"]), order_no=str(r["order_no"] or "").strip(),
                                     status=str(r["status"] or ""), created=_moment(r["created_at"]))
             for r in rows}
    ids = list(loops)
    for part in _chunks(ids):
        marks = ",".join("?" * len(part))
        _read_files(conn, loops, part, marks)
        _read_drafts(conn, loops, part, marks)
        for r in conn.execute(f"SELECT order_id, COUNT(*) AS n FROM change_log WHERE order_id IN ({marks})"
                              " AND (note IS NULL OR note <> ?) GROUP BY order_id", (*part, _AUTO_NOTE)).fetchall():
            loops[int(r["order_id"])].log_rows = int(r["n"] or 0)
    return list(loops.values())


def _read_files(conn, loops: dict, part: list[int], marks: str) -> None:
    for r in conn.execute(f"SELECT order_id, doc_kind, created_at FROM files WHERE order_id IN ({marks})",
                          tuple(part)).fetchall():
        loop = loops[int(r["order_id"])]
        kind = str(r["doc_kind"] or "")
        when = _moment(r["created_at"])
        if kind == FINAL_CONTRACT_KIND:
            loop.finals += 1
            loop.first_final = _earliest(loop.first_final, when)
        elif kind == _CONVERTED_KIND:
            loop.converted += 1
            loop.first_converted = _earliest(loop.first_converted, when)
        elif kind not in _NOT_CUSTOMER_DOC_KINDS:
            loop.files += 1
            loop.first_file = _earliest(loop.first_file, when)


def _read_drafts(conn, loops: dict, part: list[int], marks: str) -> None:
    keys = (_STATUS_FORM, _INBOX_FORM, _ORIGIN_FORM, _ERP_FORM)
    sql = (f"SELECT form_key, order_id, values_json FROM form_drafts WHERE order_id IN ({marks})"
           " AND (form_key IN (?, ?, ?, ?) OR SUBSTR(form_key, 1, 10) = ?)")
    erp_states: dict[int, list[str]] = {}
    for r in conn.execute(sql, (*part, *keys, _ERP_PREFIX)).fetchall():
        loop = loops[int(r["order_id"])]
        key = str(r["form_key"] or "")
        values = _json(r["values_json"])
        if key == _STATUS_FORM:
            loop.complete = _moment(values.get("first_complete_at") or values.get("complete_at"))
        elif key == _INBOX_FORM:
            loop.answers = sum(1 for cell in values.values()
                               if isinstance(cell, dict) and cell.get("mode") in _HUMAN_MODES)
        elif key == _ORIGIN_FORM:
            for origin in values.values():
                if not isinstance(origin, dict) or origin.get("by") != "assist":
                    continue
                edits = int(origin.get("edits") or 0)
                if edits:
                    loop.assist_edited += 1
                    loop.assist_edits += edits
                else:
                    loop.assist_untouched += 1
        else:
            erp_states.setdefault(loop.order_id, []).append(str(values.get("status") or "pending"))
            loop.erp_saved = _earliest(loop.erp_saved, _moment(values.get("saved_at")))
            if values.get("status") == "done":
                loop.erp_done = _earliest(loop.erp_done, _moment(values.get("done_at")))
    for order_id, states in erp_states.items():
        # 几份已制合同各一行：有一行录完就算这一单程序录过 ERP；不然有一行录到一半就算到一半
        loops[order_id].erp_state = "done" if "done" in states else ("filled" if "filled" in states else "pending")


def format_runs(conn, since: str, *, skip_machines=()) -> FormatRuns:
    """`since` 当天及以后整理转了几次（规则效果账折算，口径见文件头）。只读。"""
    skip = {str(m) for m in skip_machines}
    runs = [r for r in conn.execute(f"SELECT DISTINCT at, machine, actor, layout FROM {USAGE}"
                                    " WHERE feature = ? AND at >= ?", ("format", since)).fetchall()
            if str(r["machine"] or "") not in skip]
    weeks: Counter = Counter()
    for r in runs:
        when = _moment(r["at"])
        if when is not None:
            weeks[(when - timedelta(days=when.weekday())).strftime("%Y-%m-%d")] += 1
    layouts = Counter(_LAYOUT_ZH.get(str(r["layout"] or ""), str(r["layout"] or "")) for r in runs)
    return FormatRuns(total=len(runs), machines=len({str(r["machine"] or "") for r in runs}),
                      by_week=sorted(weeks.items()), by_layout=layouts.most_common(),
                      by_actor=Counter(str(r["actor"] or "") for r in runs).most_common())


def _quantile(values: list[float], q: float) -> float | None:
    """最近秩分位数（q = 0.5 中位、0.75 四分之三）；空的回 None。"""
    if not values:
        return None
    got = sorted(values)
    return got[max(0, math.ceil(q * len(got)) - 1)]


#: 当场记下的每一样，回路账上数哪几种情形：(那一样, [(情形, 这一笔算不算)])
MOMENT_FACTS = (
    (loop_detours.FINAL_OUTSIDE, (
        ("放的时候本单已有整理产物", lambda e: int(e.get("converted") or 0) > 0),
    )),
    (loop_detours.NO_BY_HAND, (
        ("建单时就带着号", lambda e: e.get("via") == loop_detours.VIA_CREATE),
        ("填号时已有已制合同", lambda e: int(e.get("finals") or 0) > 0),
        ("填号时存着没录完的待录入单", lambda e: e.get("erp") in ("pending", "filled")),
    )),
)


def summarize_moments(events: list[dict]) -> list:
    """`loop_detours.events_since` 那几笔按样数：[(名字, 次数, 几单, [(情形, 次数)])]。"""
    out = []
    for what, facts in MOMENT_FACTS:
        mine = [e for e in events if e.get("what") == what]
        out.append((loop_detours.WHAT_ZH[what], len(mine), len({e.get("order_id") for e in mine}),
                    [(label, sum(1 for e in mine if hit(e))) for label, hit in facts]))
    return out


def summarize(loops: list[OrderLoop], since: str, runs: FormatRuns | None = None,
              moments: list[dict] | None = None) -> Summary:
    out = Summary(since=since, orders=len(loops), runs=runs)
    if moments is not None:
        out.moments = summarize_moments(moments)
    out.with_converted = sum(1 for x in loops if x.files and x.converted)
    out.final_by_format = sum(1 for x in loops if x.final_by_format)
    out.detours = [(name, sum(1 for x in loops if base(x) and hit(x)), sum(1 for x in loops if base(x)))
                   for name, hit, base in DETOURS]
    out.by_stage = {s: 0 for s in STAGES}
    for loop in loops:
        out.by_stage[loop.stage] += 1
    out.finals = sum(x.finals for x in loops)
    out.assist_untouched = sum(x.assist_untouched for x in loops)
    out.assist_edited = sum(x.assist_edited for x in loops)
    out.assist_edits = sum(x.assist_edits for x in loops)
    out.with_final = sum(1 for x in loops if x.finals)
    out.untouched_to_contract = sum(1 for x in loops if x.untouched_to_contract)
    with_files = [x for x in loops if x.files]
    out.with_files = len(with_files)
    out.answers_median = _quantile([float(x.answers) for x in with_files], 0.5)
    out.log_median = _quantile([float(x.log_rows) for x in with_files], 0.5)
    for name, start, end in SPANS:
        days = []
        for loop in loops:
            a, b = getattr(loop, start), getattr(loop, end)
            if a is not None and b is not None and b >= a:
                days.append((b - a).total_seconds() / 86400)
        out.spans.append((name, len(days), _quantile(days, 0.5), _quantile(days, 0.75)))
    return out


def _days(value: float | None) -> str:
    return "未提供" if value is None else f"{fmt_num(value, 1)} 天"


def report_lines(s: Summary) -> list[str]:
    """给人看的底数，一行一句。"""
    lines = [f"回路账：{s.since} 及以后建的单，共 {s.orders} 单", "", "走到哪一步："]
    lines += [f"  {name}：{s.by_stage.get(name, 0)}" for name in STAGES]
    lines += ["", "绕路（按单数 / 底数；哪几单看逐单表「绕路」那一列）："]
    lines += [f"  {name}：{n} / {base}" for name, n, base in s.detours]
    if s.moments is not None:
        lines += ["", f"当场记下的绕路（{s.since} 及以后记的，装了带这一项的版本才有）："]
        for name, times, orders, facts in s.moments:
            tail = "".join(f"；{label} {n}" for label, n in facts)
            lines.append(f"  {name}：{times} 次（{orders} 单）{tail}")
    lines += ["", f"已制合同 {s.finals} 份（{s.with_final} 单）："]
    by_people = s.finals - s.assist_untouched - s.assist_edited
    lines.append(f"  助手放的、人一格没改：{s.assist_untouched}")
    lines.append(f"  助手放的、人改过：{s.assist_edited}（一共改了 {s.assist_edits} 格）")
    lines.append(f"  人自己放的：{by_people}")
    lines.append(f"  到合同之前人没改一格的单：{s.untouched_to_contract} / {s.with_final}")
    lines += ["", f"有客户资料的 {s.with_files} 单："]
    answers = "未提供" if s.answers_median is None else fmt_num(s.answers_median, 1)
    logs = "未提供" if s.log_median is None else fmt_num(s.log_median, 1)
    lines.append(f"  收件箱人工答的格数，中位：{answers}")
    lines.append(f"  更改记录条数（不含自动），中位：{logs}")
    lines += ["", "各段用时（中位 / 四分之三的单在这之内）："]
    lines += [f"  {name}：{_days(mid)} / {_days(p75)}（{n} 单）" for name, n, mid, p75 in s.spans]
    lines += ["", "整理：",
              f"  有客户资料的单里，存了整理产物的：{s.with_converted} / {s.with_files}",
              f"  有已制合同的单里，合同是用整理做的（同一单有整理产物、不晚于合同）：{s.final_by_format} / {s.with_final}"]
    if s.runs is not None:
        r = s.runs
        lines.append(f"  转了几次（合同、订单、对账单，按规则效果账；网页版转的不在里面）：{r.total} 次，{r.machines} 台电脑")
        lines.append("  按周（那周周一）：" + "、".join(f"{w[5:]} {n}" for w, n in r.by_week))
        lines.append("  按单据：" + "、".join(f"{name} {n}" for name, n in r.by_layout))
        lines.append("  按账号：" + "、".join(f"{name or '未提供'} {n}" for name, n in r.by_actor))
    return lines


#: 逐单表的表头与取值（不放客户名：这份表落在开发机的 build/ 里）
COLUMNS = (
    ("文件夹编号", lambda x: x.order_id),
    ("订单号", lambda x: x.order_no),
    ("状态", lambda x: x.status),
    ("走到哪一步", lambda x: x.stage),
    ("建单", lambda x: x.created),
    ("首份资料", lambda x: x.first_file),
    ("资料份数", lambda x: x.files),
    ("标收齐", lambda x: x.complete),
    ("收件箱人工答", lambda x: x.answers),
    ("首份已制合同", lambda x: x.first_final),
    ("已制合同份数", lambda x: x.finals),
    ("助手放没改", lambda x: x.assist_untouched),
    ("助手放改过", lambda x: x.assist_edited),
    ("助手合同改了几格", lambda x: x.assist_edits),
    ("存待录入单", lambda x: x.erp_saved),
    ("程序录完ERP", lambda x: x.erp_done),
    ("录ERP进度", lambda x: x.erp_state),
    ("订单号人手填", lambda x: "是" if x.manual_no else ""),
    ("更改记录条数", lambda x: x.log_rows),
    ("整理产物份数", lambda x: x.converted),
    ("合同是整理做的", lambda x: "是" if x.final_by_format else ""),
    ("绕路", lambda x: "；".join(x.detours)),
)


def table_rows(loops: list[OrderLoop]) -> list[list[str]]:
    """逐单表：第一行表头，时间写到分钟，缺的空着。"""
    def cell(v) -> str:
        if v is None:
            return ""
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d %H:%M")
        return str(v)

    return [[name for name, _ in COLUMNS]] + [[cell(get(x)) for _, get in COLUMNS] for x in loops]
