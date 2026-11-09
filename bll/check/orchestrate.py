# -*- coding: utf-8 -*-
"""核对页的那一层安排：读框、装词表、选走 AI 还是模块、补行号、报告怎么摆、库里那一次核对怎么读、那几句话
（2026-10-26 网页版第 3 期从 `activity/check_activity.py` 挪出来；电脑版核对页转调，网页版核对页同一份）。

判据与字一律不变，只是挪了地方：
- **读框 + 跑**：`read_boxes` / `run_boxes`——模型用得上就走 AI（`ai_review.run_ai_check`，模块先算数、AI 读语义），
  用不上是纯模块（`from_files.run_box_check`）；判「用不用得上」只此一处 `bll/ai/availability.llm_available`（调用方问）。
  **只读文件，一个字节都不写**（不落库、不归档、不上云）。
- **词表**在这里装、**行号**在这里补，而不在 `from_files` 里：那个模块有「按框核对一个字节都不写」的源码扫描测试，
  连 `db.connect` 这个字样都不许出现（`tests/test_check_boxes.py`）。装不上 / 补不上都不让整次核对崩，原因说出来。
- **报告**：行由 `report_text.build_lines` 排（一行记着自己是第几条发现）；每一条的悬停全文 `finding_tip`、分区 `bucket_of` /
  `count_buckets`、缺省停在哪个分区 `default_bucket`、分区键上的字 `bucket_label`——电脑版那张一列的表与网页那一列同一份。
- **库里那一次**（按库里那一单核对，`from_db`）：`latest_run` 读最近一次、`describe_run_inputs` 翻输入清单。
  **按库里那一单核对没有计数**（`CheckTally` 不落库），报告第一节只会说「跑完没报问题」——如实，不许反推成「都对」。
- 那几句话（`EMPTY_BOXES`、`stale_note`、`result_sentence`……）原样照电脑版，2026-10-15 删掉的「AI 怎么干的活」一句都没加回来。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from bll import errtext

#: info 叫「没核成」——它表示这一项**根本没查**（缺任务单、缺图纸、没得比）
SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "没核成"}
#: 报告那一列的名字
REPORT_COLUMN = "核对报告"
#: 开页时摆几个框，也是最少留几个（少于两个就没有「框对框」这回事了）
MIN_BOXES = 2
#: 连续拖入合并成一次核对的等待毫秒数：纯模块那一档 / 模型用得上那一档（AI 一趟十几秒到一分钟）。手感参数，不是业务限值
DEBOUNCE_MS = 250
AI_DEBOUNCE_MS = 1500
#: 分区：键 → 名字（「要处理的 / 没核成的 / 全部」）
BUCKETS = (("todo", "要处理的"), ("cannot_check", "没核成的"), ("all", "全部"))

# ---- 那几句话（原样照电脑版核对页） ----
EMPTY_BOXES = "核对框都是空的。"
STILL_RUNNING = "上一次按框核对还在跑，等它跑完会自动再对一遍。"
STARTED = "已开始核对。"
PROGRESS = "正在读这些文件并逐项比对……"
NO_RESULT = "按框核对没有出结果。"
READ_FAILED = "读这些文件时出错了。"
CHECK_FAILED = "核对时出错了。"
#: 框上那一行：这一趟没出结果 / 作废时，「N 份文件，<这一句>」
BOX_NOT_DONE = "这一次没核成"
BOX_STALE = "还没核"
BOX_HEADING = "核对报告 · 按框核对"
SCOPE_PREFIX = "这一次用的是："
NO_FINDINGS = "这一次没有发现问题。"
NO_DISMISSED = "没有被忽略的发现。"
HEADER_LINE = "这一行是报告的抬头或小结，没有对应的出处。"
NO_FILE_TO_OPEN = "这一条没法定位到文件。"
NO_REPORT = "还没有核对结果，出不了报告。"
NO_CLIPBOARD = "这台机器上取不到剪贴板，报告没能复制。"
NO_IDS = "这些行没有带出主键，忽略不了。"
RERUN_EXITING = "程序正在退出，这一次没有重新核对。"
RERUN_BUSY = "上一次核对还在跑。"
RERUN_PROGRESS = "正在重新核对这一单……"
RERUN_STARTED = "已开始重新核对。"
RUN_FAILED = "跑核对时出错了。"
NO_ORDER_IMPORT = "没有当前单，没有导入。"
NO_ORDER = "没有当前单。"
NO_FILE_PICKED = "没有选择文件。"
ONLY_REGISTERED = "　这批文件没有解析出可核对的内容，只登记了档案。"
NO_INPUTS = "这条记录没有留下输入清单（v0.3 之前跑的）。"
#: 「···」与点框那两个菜单的项（名字）
PAGE_MENU = (("import", "导入文件到这一单…"), ("refresh", "刷新库里的核对结果"), ("dismissed", "看已忽略的发现"))
BOX_MENU = (("order_files", "从这一单的文件里选（含云端）"), ("disk", "从电脑上选文件…"),
            ("folder", "整个文件夹都放进来…"), ("paste", "粘贴"), ("clear", "清空这个框"), ("remove", "去掉这个框"))
#: 「从这一单的文件里选」那一扇的确定键
PICK_OK = "放进核对框"


def box_role_text(index: int) -> str:
    """第 index 个核对框在比对里是什么角色（1 起数）：范本 / 被查 / 也参与（标题上「核对框 1 · 范本」那个词）。

    说的是代码本来就在做的事：`cross_box._piece_diff` 里 `expected` 取前一个框、`actual` 与 `spot` 取后一个框；
    第三个框起是**两两都比**，编号小的那一框当范本，所以第三个起说「也参与」，不说「只跟框 1 比」。"""
    if index <= 1:
        return "范本"
    if index == 2:
        return "被查"
    return "也参与"


def box_title(index: int) -> str:
    """框的标题（1 起数）：「核对框 1」。角色另由 `box_role_text` 给（框上两样拼着摆）。"""
    return f"核对框 {int(index)}"


def stale_note(auto: bool = True) -> str:
    """跑着的那趟看的已经不是框里现在这几份、作废时说的话——按模式说：自动模式会补跑，手动模式不补。"""
    if auto:
        return "框里的文件在核对的时候变了，这一趟作废，马上按现在框里的文件再对一遍。"
    return "框里的文件在核对的时候变了，这一趟作废。"


def box_files_said(n: int, why: str) -> str:
    """框上那一行：「N 份文件，<why>」（这一趟没出结果 / 作废时，或正在读时）。"""
    return f"{int(n)} 份文件，{why}"


#: 框上「正在读」那一截（放进来还没读完、读着的时候）
BOX_READING = "正在读…"
#: 放进来的几份框里都已经有了
BOX_ALREADY = "这些文件框里已经有了。"


def box_upload_failed(name: str, why: str) -> str:
    """网页版一次往框里放几份、其中一份没传上去时那一句（2026-11-09：原先一份传不上整批都不进框）。"""
    return f"「{name}」没传上去：{why}"
#: 放进来的东西里一份能核对的文件都没有
BOX_NOTHING = "没有可以核对的文件。"


def box_reading(n: int) -> str:
    """框上那一行：「N 份文件，正在读…」（文件框 `CheckDropBox` 与网页版核对框同一句）。"""
    return box_files_said(n, BOX_READING)


def box_added(title: str, n: int) -> str:
    """放进框之后那一句：「「核对框 1」收进 N 份文件。」"""
    return f"「{title}」收进 {int(n)} 份文件。"


#: 文件名下面那一格（工作簿多于一张表才有，2026-10-21）：勾了哪几张（数据）
SHEETS_ALL = "工作表：全部（{n} 张）"
SHEETS_SOME = "工作表：{names}（共 {n} 张）"


def sheets_text(want, names) -> str:
    """那一格上写的字：没勾过 / 勾全了写「全部（N 张）」，否则写勾了的那几张（用「、」接）。少于两张表回空串。"""
    names = list(names or [])
    if len(names) <= 1:
        return ""
    want = [n for n in names if n in set(want or [])]
    if not want:
        return SHEETS_ALL.format(n=len(names))
    return SHEETS_SOME.format(names="、".join(want), n=len(names))


def order_files_title(box_label: str) -> str:
    return f"从这一单的文件里选（放进「{box_label}」）"


def order_files_head(who: str, n: int) -> str:
    return f"{who}名下 {int(n)} 份"


def order_files_none(who: str) -> str:
    return f"{who}名下没有单据文件。"


# ================================================================ 读框、跑

def job_sheets(rest) -> dict | None:
    """一个框的那一份活里第三格：这一框里每份 Excel 勾了哪几张表（`CheckDropBox.sheet_picks`）。
    老写法只有 (框名, 路径) 两格的照全读。"""
    return rest[0] if rest and isinstance(rest[0], dict) else None


def vocabulary():
    """语义词表（同义 + 上下位），从知识库「归一词典」那张 `normalize_dict` 装。回 (词表, 没装上时的那一句)。

    装不上就退回纯字面比对——词表读不到不该让整次核对崩掉（铁律 6）；**要说出来**：没登录时 db.connect() 抛
    DbUnavailable，静默退回空词表的话语义规则会对每个不相等的格说「词典里也查不到这两个词的关系」——词典根本没打开却宣称查过。"""
    from bll.check.semantics import Vocabulary

    conn = None
    try:
        from bll.store import db

        conn = db.connect()
        return Vocabulary.from_db(conn), ""
    except Exception as exc:    # noqa: BLE001 - 词表是锦上添花，读不到就比字面
        print(f"[check] 语义词表读不到，本次按字面比: {exc!r}", file=sys.stderr, flush=True)
        return Vocabulary(), f"这一次没用上知识库「归一词典」：{errtext.said(exc)}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:   # noqa: BLE001 - 关不掉也不该让核对崩
                pass


def add_row_hints(report) -> str:
    """把位置精确到行号（`rowhint.annotate`），回那一句（「有 N 条查不到行号」这类）。补不上就不补，核对结果照出。"""
    try:
        from bll.check.rowhint import annotate, say
        from bll.config import load_check_rules

        return say(annotate(getattr(report, "findings", None) or [], cfg=load_check_rules() or {}))
    except Exception as exc:    # noqa: BLE001 - 补不上行号就不补
        print(f"[check] 补行号失败: {exc!r}", file=sys.stderr, flush=True)
        return ""


def read_boxes(jobs) -> list:
    """`jobs` = [(框名, [路径…], {路径: [工作表…]}?)…] → 读成的 `Box`（只读文件，一个字节都不写）。"""
    from bll.check.from_files import read_box

    return [read_box(paths, label=label, sheets=job_sheets(rest)) for label, paths, *rest in jobs]


@dataclass
class BoxRun:
    """一趟按框核对的结果。`report` 为 None = 没出结果（`error` 是那一句）。

    `report` 是**按核对要求筛过的**那一份（`bll/check/focus.apply`）；`focus_lines` 是报告抬头下面那几行
    （这一次只核什么、点名的编号哪个框里没有、另有几处不在要求里）；`catalog` 是各框读出来的、可以挑的东西
    （核对框里每份文件那一格「核对项」点开摆的就是它）。"""

    boxes: list = field(default_factory=list)
    report: Any = None
    vocab_note: str = ""
    row_note: str = ""
    error: str = ""
    focus: Any = None
    focus_lines: list = field(default_factory=list)
    catalog: Any = None


def focus_of(text: str, picks, boxes, *, cfg: dict | None = None, key_column: str = "", use_model: bool = False,
             should_stop: Optional[Callable[[], bool]] = None):
    """这一趟的核对要求：打的字（按词表认，一样都认不出、模型又用得上时问一次模型翻译）+ 文件里勾的。
    回 (核对要求, 各框读出来的清单)。"""
    from bll.check import focus as focus_mod

    catalog = focus_mod.catalog_of(boxes, key_column=key_column)
    typed = focus_mod.parse(text, catalog, cfg)
    if use_model and focus_mod.wants_model(typed, text, cfg):
        typed = focus_mod.translate(text, catalog, cfg=cfg, should_stop=should_stop)
    return focus_mod.merge(typed, picks), catalog


def run_boxes(jobs, *, use_ai: bool, key_column: str = "",
              should_stop: Optional[Callable[[], bool]] = None, focus_text: str = "", picks=None) -> BoxRun:
    """按框核对一趟：读框、装词表、跑（AI 或模块）、补行号、按核对要求筛。出错时 `error` 是那一句人话（细节进日志）。

    `use_ai` 由调用方问 `availability.llm_available()` 定（判据只此一处）。`should_stop` 只交给 AI 那条（流式收到下一片就停）。
    `focus_text`：「核对要求」那一格打的字；`picks`：{路径: {"items": [...], "aspects": [...], "columns": [...]}}，
    核对框里每份文件那一格「核对项」勾的（`bll/check/focus`，判据都在那里）。"""
    try:
        from bll.check import focus as focus_mod
        from bll.check.engine import summarize
        from bll.config import load_check_rules

        boxes = read_boxes(jobs)
        vocab, vocab_note = vocabulary()
        cfg = load_check_rules() or {}
        want, _pre = focus_of(focus_text, picks, boxes, cfg=cfg, key_column=key_column, use_model=use_ai,
                              should_stop=should_stop)
        # 只核几个编号时把「最多列几条」的上限放开（先截再筛，选中那几片的差异会被截掉，见 focus 文件头第 2 条）
        run_cfg = focus_mod.cfg_for(cfg, want, focus_text)
        if use_ai:
            from bll.check.ai_review import run_ai_check
            from bll.formats import sheet_pick

            # AI 看文件时还要再读一遍表（摊成文字给模型），照样只读框里勾上的那几张
            sheet_picks: dict = {}
            for _label, _paths, *rest in jobs:
                sheet_picks.update(job_sheets(rest) or {})
            with sheet_pick.only(sheet_picks):
                result = run_ai_check(boxes, rules_cfg=run_cfg, vocab=vocab, key_column=key_column,
                                      should_stop=should_stop)
            report = getattr(result, "report", None)
        else:
            from bll.check.from_files import run_box_check

            report = run_box_check(boxes, run_cfg, vocab=vocab, key_column=key_column)
        # 行号只给模块那一种补（电脑版 AI 那条线程从来没补过，照旧）
        row_note = add_row_hints(report) if (report is not None and not use_ai) else ""
        catalog = focus_mod.catalog_of(boxes, key_column=key_column)    # AI 补认了表之后再收一遍
        lines: list = []
        if report is not None:
            if want.text and not want.by_model:
                # 按最后那份清单再认一遍打的字（AI 补认出的表上的编号这时才有）
                want = focus_mod.merge(focus_mod.parse(focus_text, catalog, cfg), picks)
            got = focus_mod.apply(report.findings, getattr(report, "tallies", []) or [], want, catalog, cfg)
            if want.active:
                rules = focus_mod.checked_rules(got, report.checked_rules)
                summary, passed = summarize(got.findings, rules)
                report = report.model_copy(update={"findings": got.findings, "tallies": got.tallies,
                                                   "checked_rules": rules, "summary": summary, "passed": passed})
            lines = got.lines
        return BoxRun(boxes=boxes, report=report, vocab_note=vocab_note, row_note=row_note,
                      error="" if report is not None else NO_RESULT, focus=want, focus_lines=lines, catalog=catalog)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[check] {'AI 核对' if use_ai else '按框核对'}异常: {exc!r}", file=sys.stderr, flush=True)
        return BoxRun(error=CHECK_FAILED if use_ai else READ_FAILED)


def summary_line(boxes) -> str:
    """右上角那一句：「按框核对 · N 个框」（只说这是谁跑的，结论归报告一处说）。"""
    filled = [b for b in boxes or [] if getattr(b, "files", None)]
    return f"按框核对 · {len(filled)} 个框"


def result_sentence(boxes, row_note: str = "", vocab_note: str = "") -> str:
    """一趟按框核对跑完时提示条上那一句：这一次读了哪几份（数据）+ 行号与词表两个子步骤的结果。"""
    from bll.check.from_files import describe_boxes

    return (f"{SCOPE_PREFIX}{describe_boxes(boxes)}"
            + (f"　{row_note}" if row_note else "")
            + (f"　{vocab_note}" if vocab_note else ""))


def scope_of(boxes) -> str:
    """报告里「比的是：」后面那一段（`describe_boxes`）。"""
    from bll.check.from_files import describe_boxes

    return describe_boxes(boxes)


# ================================================================ 「按哪一列对」

@dataclass
class KeyChoices:
    """「按哪一列对」那一格：只有**通用表格比对**才摆（认得出是料单 / 合同 / 任务单时对齐键由业务规则定死）。"""

    visible: bool = False
    #: [(名字, 值)…]；第一项恒为「自动（猜出的那一列）」，值是空串
    items: list = field(default_factory=list)
    #: 这一次选着的值（选过的那一列这次没有了 → 退回自动，空串）
    selected: str = ""
    #: 猜的依据（数据，悬停里那一句）
    why: str = ""


def key_choices(boxes, chosen: str = "") -> KeyChoices:
    with_tables = [b for b in (boxes or []) if getattr(b, "tables", None)]
    if len(with_tables) < 2:
        return KeyChoices()
    from bll.check.generic_diff import guess_key_column, shared_columns

    left, right = with_tables[0].tables[0], with_tables[1].tables[0]
    guessed, _r, why = guess_key_column(left, right)
    options = shared_columns(left, right)
    items = [(f"自动（{guessed}）" if guessed else "自动（猜不出）", "")] + [(name, name) for name in options]
    selected = chosen if chosen and chosen in options else ""
    return KeyChoices(visible=True, items=items, selected=selected, why=why or "")


def key_changed_said(chosen: str) -> str:
    return f"改成按《{chosen}》列对，正在重比……" if chosen else "改回自动挑对齐列，正在重比……"


# ================================================================ 报告

def report_cfg() -> dict:
    """现读核对配置。**分区判定几处必须用同一份**；配置坏了用缺省，不让页面白屏。"""
    try:
        from bll.config import load_check_rules

        return load_check_rules() or {}
    except Exception:       # noqa: BLE001
        return {}


def report_lines(rows, *, rules=(), tallies=(), scope: str = "", heading: str = "", cfg: dict | None = None,
                 focus_lines=()) -> list:
    """这一次的报告有哪几行（`report_text.build_lines`；每一行 `.text`、`.finding`（-1 = 抬头 / 小结）、`.tip`）。
    `focus_lines`：核对要求读成了什么（`BoxRun.focus_lines`），摆在抬头下面。"""
    from bll.check.report_text import build_lines

    return build_lines(rows, checked_rules=list(rules), tallies=list(tallies), scope=scope,
                       heading=heading or "核对报告", cfg=report_cfg() if cfg is None else cfg,
                       focus_lines=list(focus_lines or ()))


def report_text(rows, *, rules=(), tallies=(), scope: str = "", heading: str = "", cfg: dict | None = None,
                focus_lines=()) -> str:
    """「复制核对报告」那一份纯文字（同 `report_lines`，`report_text.build`）。"""
    from bll.check.report_text import build

    return build(rows, checked_rules=list(rules), tallies=list(tallies), scope=scope,
                 heading=heading or "核对报告", cfg=report_cfg() if cfg is None else cfg,
                 focus_lines=list(focus_lines or ()))


def copied_said(text: str) -> str:
    return f"核对报告已复制（{len(text.splitlines())} 行）。"


def finding_tip(row: dict) -> str:
    """报告里一条发现那一行的悬停全文（报告内容本身，数据）：规则名、说明、应该是 / 实际是 / 在哪儿、出处原文与完整路径。"""
    from bll.check.present import location_cells, where_tooltip
    from bll.check.rules import rule_title

    rid = str(row.get("rule_id") or "")
    where = str(row.get("where_text", row.get("where", "")) or "")
    src = str(row.get("source_ref", row.get("source_file", "")) or "")
    at_file, at = location_cells(where, source_file=src, severity=str(row.get("severity") or ""),
                                 at_hint=str(row.get("at_hint") or ""), at_where=str(row.get("at_where") or ""))
    at_line = "　".join(x for x in (at_file, at) if x)
    actual = str(row.get("actual") or "")
    return "\n".join(x for x in (
        rule_title(rid),
        str(row.get("message") or ""),
        f"应该是：{row['expected']}" if row.get("expected") else "",
        f"实际是：{actual}" if actual and actual != "未提供" else "",
        f"在哪儿：{at_line}" if at_line else "",
        where_tooltip(where, source_file=src),
    ) if x)


def sorted_findings(rows) -> list:
    """行序按要紧程度（按框那条路的原序是规则注册表顺序，一条错误能排在九条「任务单未提供」下面）。"""
    from bll.check.present import sort_findings

    return sort_findings(list(rows or []))


def empty_said(show_dismissed: bool) -> str:
    """一条发现都没有时那一句——**不许两种处境共用一句**（在「看已忽略的发现」里看到「没有发现问题」会被当成核对本身没问题）。"""
    return NO_DISMISSED if show_dismissed else NO_FINDINGS


def bucket_rows(rows) -> list:
    return [{"severity": str(r.get("severity") or ""), "rule_id": str(r.get("rule_id") or "")} for r in rows or []]


def bucket_counts(rows, cfg: dict | None = None) -> dict:
    """三个分区各几条（数出来的，不估）：{"todo": n, "cannot_check": n, "all": n}。"""
    from bll.check.present import count_buckets

    n = dict(count_buckets(bucket_rows(rows), cfg=report_cfg() if cfg is None else cfg))
    n["all"] = len(list(rows or []))
    return n


def bucket_of_row(row: dict, cfg: dict | None = None) -> str:
    from bll.check.present import bucket_of

    return bucket_of(str(row.get("severity") or ""), cfg=report_cfg() if cfg is None else cfg,
                     rule_id=str(row.get("rule_id") or ""))


def default_bucket(rows, cfg: dict | None = None) -> str:
    """人没点过分区键时替他挑一个表里有东西的分区：有要处理的就停在要处理的，一条都没有退到「全部」。
    一条发现都没有时回空串（不动分区）。"""
    if not rows:
        return ""
    return "todo" if bucket_counts(rows, cfg)["todo"] else "all"


def bucket_label(label: str, total: int, current: bool) -> str:
    """分区键上的字：「要处理的（3）」，当前那个后面接「／当前」。"""
    return f"{label}（{int(total)}）" + ("／当前" if current else "")


def filter_label(severity: str) -> str:
    """此刻按哪一级筛着（状态）：「只看错误」。没筛回空串。"""
    return f"只看{SEVERITY_ZH.get(severity, severity)}" if severity else ""


#: 右键「忽略 / 恢复」那一项里的级别叫法（这里 info 叫「说明」，与报告里「没核成」不是一回事）
DISMISS_KINDS = {"error": "错误", "warning": "提醒", "info": "说明"}
DISMISS_KIND_OTHER = "发现"
#: 那一项的几种写法（{n} 几条、{kinds} 级别叫法用「、」接）；网页版照这几句填空
DISMISS_ONE = "忽略这条{kinds}"
DISMISS_MANY = "忽略这 {n} 条{kinds}"
RESTORE_ONE = "恢复显示"
RESTORE_MANY = "恢复这 {n} 条的显示"


def dismiss_label(rows, *, show_dismissed: bool) -> str:
    """右键「忽略 / 恢复」那一项的名字；按框比对的发现（没有库里的主键）回空串（不摆这一项）。"""
    if not rows or not any(r.get("id") is not None for r in rows):
        return ""
    n = len(rows)
    if show_dismissed:
        return RESTORE_MANY.format(n=n) if n > 1 else RESTORE_ONE
    kinds = "、".join(sorted({DISMISS_KINDS.get(str(r.get("severity")), DISMISS_KIND_OTHER) for r in rows}))
    return DISMISS_MANY.format(n=n, kinds=kinds) if n > 1 else DISMISS_ONE.format(kinds=kinds)


def view_payload(rows, *, rules=(), tallies=(), scope: str = "", heading: str = "", cfg: dict | None = None,
                 focus_lines=()) -> dict:
    """报告整份交给界面（网页版）：排好的行（合成的那几行带悬停 `tip`）、每一条的悬停与分区、三个分区各几条、
    缺省停在哪个分区。电脑版核对页用的是同几个函数，摆法一样。"""
    cfg = report_cfg() if cfg is None else cfg
    rows = sorted_findings(rows)
    lines = report_lines(rows, rules=rules, tallies=tallies, scope=scope, heading=heading, cfg=cfg,
                         focus_lines=focus_lines)
    return {
        "lines": [{"text": ln.text, "finding": int(getattr(ln, "finding", -1)),
                   "tip": str(getattr(ln, "tip", "") or "")} for ln in lines],
        "findings": [{"id": r.get("id"), "severity": str(r.get("severity") or ""),
                      "rule_id": str(r.get("rule_id") or ""), "tip": finding_tip(r),
                      "where": str(r.get("where_text") or r.get("where") or ""),
                      "bucket": bucket_of_row(r, cfg)} for r in rows],
        "counts": bucket_counts(rows, cfg),
        "default_bucket": default_bucket(rows, cfg),
        "copy": report_text(rows, rules=rules, tallies=tallies, scope=scope, heading=heading, cfg=cfg,
                            focus_lines=focus_lines)
        if (rows or rules) else "",
        "rows": rows,
    }


# ================================================================ 库里那一次（按库里那一单核对）

def describe_run_inputs(run, *, prefix: bool = False) -> str:
    """把这次核对的输入清单翻成中文（「没查出问题」很可能只是没喂进去）。`prefix=True` 在前面接「这一次用的是：」。"""
    from bll.check.from_db import describe_inputs

    try:
        inputs = json.loads(run["inputs_json"] or "[]")
    except (ValueError, TypeError, KeyError, IndexError):
        return ""
    if not isinstance(inputs, dict) or not inputs:
        return NO_INPUTS
    text = describe_inputs(inputs)
    return f"{SCOPE_PREFIX}{text}" if prefix else text


@dataclass
class DbRun:
    """库里最近一次核对（按库里那一单核对）。`found=False` = 库里一次核对记录都没有（清成空白）。"""

    found: bool = False
    rules: list = field(default_factory=list)
    scope: str = ""
    heading: str = ""
    summary: str = ""
    tip: str = ""
    rows: list = field(default_factory=list)
    said: str = ""


def latest_run(conn, *, show_dismissed: bool = False) -> DbRun:
    """读库里最近一次核对的结果（只看已确认的账号只看他看得见的单的核对）。"""
    from bll.auth import limits
    from bll.check.rules import rule_title

    run = conn.execute(
        "SELECT id, started_at, passed, summary, checked_rules_json, inputs_json FROM check_runs WHERE 1 = 1"
        + limits.order_id_clause("order_id") + " ORDER BY id DESC LIMIT 1").fetchone()
    if run is None:
        return DbRun()
    wanted = 1 if show_dismissed else 0
    findings = conn.execute(
        "SELECT id, file_id, severity, rule_id, where_text, message, expected, actual"
        " FROM check_findings WHERE check_run_id = ? AND dismissed = ?"
        " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id",
        (run["id"], wanted)).fetchall()
    n_dismissed = conn.execute("SELECT COUNT(*) FROM check_findings WHERE check_run_id = ? AND dismissed = 1",
                               (run["id"],)).fetchone()[0]
    rules = json.loads(run["checked_rules_json"] or "[]")
    names = "、".join(rule_title(r) for r in rules[:6])
    more = f" 等 {len(rules)} 条" if len(rules) > 6 else ""
    tip = f"这一次查了：{names}{more}" if names else ""
    tip_inputs = describe_run_inputs(run, prefix=True)
    if tip_inputs:
        tip = f"{tip}{chr(10)}{tip_inputs}" if tip else tip_inputs
    rows = [dict(f) for f in findings]
    if show_dismissed:
        said = f"已忽略的发现 {len(rows)} 条。" if rows else NO_DISMISSED
    else:
        said = run["summary"] or (f"共 {len(rows)} 条发现。" if rows else "查过的规则都没挑出毛病。")
        if n_dismissed:
            said += f"　另有 {n_dismissed} 条已忽略。"
    return DbRun(found=True, rules=list(rules), scope=describe_run_inputs(run) or "",
                 heading=f"核对报告 · 按库里这一单核对 · {run['started_at']}",
                 summary=f"{run['started_at']} · 按库里这一单核对 · 查了 {len(rules)} 条规则",
                 tip=tip, rows=rows, said=said)


def rerun_target(order_id: int, results) -> int:
    """补件之后重跑哪一单：只跑收到了单据的那一单；合同另落一单时跑的是它落到的那一单。"""
    from bll.sources.importer import landed_orders

    landed = landed_orders(results or [])
    return order_id if order_id in landed else (landed[0] if landed else order_id)


def run_check_now(order_id: int | None) -> tuple:
    """按库里那一单核对一次（工作线程里调）：回 (check_run_id | None, 那一句)。"""
    try:
        from bll.check.from_db import run_check_from_db
        from bll.store import db

        conn = db.connect()
        try:
            return run_check_from_db(conn, order_id)
        finally:
            conn.close()
    except OSError as exc:
        return None, f"打不开数据库：{errtext.said(exc)}"
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[check] 跑核对异常: {exc!r}", file=sys.stderr, flush=True)
        return None, RUN_FAILED


def ask_about(rows: list[dict]) -> str:
    """核对报告右键「问 AI」的问句：用中文规则名，别把英文 id 甩给用户看（电脑版与网页版同一份）。"""
    from bll.check.rules import rule_title

    rows = list(rows or [])
    if not rows:
        return ""
    names = []
    for row in rows[:3]:
        name = rule_title(str(row.get("rule_id") or ""))
        if name and name not in names:
            names.append(name)
    where = str(rows[0].get("where_text") or rows[0].get("where") or "").strip()
    head = "、".join(names) or "这几条核对发现"
    tail = f"（位置：{where}）" if where else ""
    return f"核对里的「{head}」{tail}是什么意思？我该怎么处理？"


def focus_name() -> str:
    """「核对要求」那一格的名字（电脑版与网页版同一个；占位与读屏名都是它）。"""
    from bll.check.focus import FOCUS_NAME

    return FOCUS_NAME
