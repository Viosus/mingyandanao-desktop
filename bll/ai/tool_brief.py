"""确认卡与工具条上「要做的事」那一句：数据结构、唯一出口、存档形状（2026-12-06）。

用户 2026-12-06：「现在的ai助手会问用户是否执行某个指令，这没问题，问题在于每次都不用自然语言告诉用户执行的指令和
代码是什么意思，这让用户有了使用门槛」。拍板：**程序写人话**——每张确认卡第一行由程序写一句「要做的事」（编号换成名字、
码换成中文），下面逐项「中文名：值」，原始参数（那块 JSON）收进「展开原始参数」；直接执行不弹卡的写操作，工具条上也摆
同一句。不让模型自己写解释。

这一份是两端（电脑版对话页、网页版）共用的数据层，零 Qt：

- `Brief` / `Row`：一个写工具对「这一次调用」的说法。工具在 `ToolSpec.brief(conn, args, ctx) -> Brief` 里交
  （`bll/ai/tools.py`）；契约见下。
- `payload(brief, tool, args, conn)`：**唯一出口**，交给界面与存档的那个字典。工具没交、抛了、句子是空的，
  退成通用渲染（`bll/ai/arg_labels.py`：逐项「中文名：值」+ 工具中文名当标题）。**永不抛**——说不出这一句
  绝不许拦住弹卡与执行。
- `archived(payload)` / `read(raw)`：随 `chat_turns.tool_calls_json` 存下来的那一格与读回时的校验。逐件那几行
  只存前 `LINES_SHOWN` 条 + `more`（还剩几条）；老记录没有这一格、形状不对的一律当没有，**不现场重算**
  （对象可能已经改了、删了，重算出来的「从 A 改成 B」是假话）。
- `from_card_lines(lines)`：**过渡件**——唯一还没写 `brief` 的写工具（`normalize_add`），把它老的 `ToolSpec.preview`
  那几行（「动的是：…」）读成一个 `Brief`。等术语库那批落库后迁成 brief 再删，连同 `ToolSpec.preview`。

`Brief` 的契约（写 `brief_x` 的人照这几条）：

1. **只读不写**：只读库或读服务器；`needs_db=False` 的工具 `conn` 是 None。
2. **可以抛**（调用方兜住），但参数认得出时 `said` 不许空；对象查不到照写「（编号 N，没查到）」，参数缺了写「（没给）」。
3. **看得见才点名**：读对象走 handler 同一套可见性判据，看不见的不摆名字。
4. **金额过同一道闸**：先过 handler 开头那几道（岗位、看价、维护价格），过不了只说「改 N 处价」，不带数。
5. **`said` 是事实陈述**：做什么、动的是谁、从什么改成什么；句号结尾。不带「请确认」「点确认后」这类下一步，
   不说后果，不提 AI；不出现英文参数名、工具英文名、`rule:12` 这类内部写法；改动写「A 改成 B」，不用箭头。
6. **句子与实际动作同源**：handler 有「计划」函数的，`brief` 调同一个，不另写一遍判法。
7. `rows` 是少量有名字的要点（中文名像个名字：12 字以内、不带句读）；`lines` 是同构的一长串（每格 / 每条 / 每份一句），
   `unit` 是它的量词（格 / 条 / 份 / 页 / 单 / 处）。
8. 动作随参数变的工具交 `title`（「给规矩交改法」「新建客户资料」）；不交就是工具的中文名。

统一写法：有名字的对象 `「名字」（编号 12）`；文件 `《文件名》（料单，编号 37）`（`file_said`）；
查不到或看不见一律「（编号 N，没查到）」——不说「库里没有」（看不见不等于没有）。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

from bll.widgets.chat_text import LINES_SHOWN, ROW_FULL_LIMIT, ROW_VALUE_LIMIT

#: 逐件那几行没说量词时用的
DEFAULT_UNIT = "项"


@dataclass(frozen=True)
class Row:
    """逐项的一行：中文名 + 值。"""

    name: str
    #: 已人话化的值（太长由 `payload` 截短）
    value: str
    #: 截短时的全文（悬停用）；没截就空
    full: str = ""


@dataclass(frozen=True)
class Brief:
    """一个写工具对「这一次调用」的说法。"""

    #: 那一句「要做的事」
    said: str
    #: 逐项「中文名  值」
    rows: Tuple[Row, ...] = ()
    #: 逐件那几行（每格 / 每条 / 每份一句）
    lines: Tuple[str, ...] = ()
    #: `lines` 的量词
    unit: str = DEFAULT_UNIT
    #: 这一次动作的名字；空 = 工具中文名
    title: str = ""


def _log(text: str) -> None:
    print(f"[tool_brief] {text}", file=sys.stderr, flush=True)


def _title_of(tool: str) -> str:
    from bll.ai.tool_names import tool_name_zh

    return tool_name_zh(str(tool or ""))


def _flat(text) -> str:
    """行里的值：换行收成空格（一行一行摆）。"""
    return " ".join(str(text if text is not None else "").split())


def _row_dict(row) -> Optional[dict]:
    """一行 → 交出去的字典；名字或值是空的不要。太长的值截到 `ROW_VALUE_LIMIT`，全文另给（最多 `ROW_FULL_LIMIT`）。"""
    if isinstance(row, Row):
        name, value, full = row.name, row.value, row.full
    elif isinstance(row, dict):
        name, value, full = row.get("name"), row.get("value"), row.get("full")
    else:
        return None
    name = _flat(name)
    value = _flat(value)
    whole = str(full or "").strip()
    if not name or not value:
        return None
    if len(value) > ROW_VALUE_LIMIT:
        whole = whole or value
        value = value[:ROW_VALUE_LIMIT] + "…"
    out = {"name": name, "value": value}
    if whole and whole != value:
        out["full"] = whole[:ROW_FULL_LIMIT]
    return out


def _shape(title, said, rows, lines, unit) -> dict:
    """交出去的那个字典：`{title, said, rows:[{name, value, full?}], lines:[…], unit}`。"""
    out_rows = [r for r in (_row_dict(one) for one in (rows or ())) if r is not None]
    out_lines = [_flat(ln) for ln in (lines or ()) if _flat(ln)]
    return {"title": _flat(title), "said": _flat(said), "rows": out_rows, "lines": out_lines,
            "unit": _flat(unit) or DEFAULT_UNIT}


def payload(brief, tool: str, args, conn=None) -> dict:
    """唯一出口：这一次调用交给界面与存档的那个字典。**永不抛**。

    `brief` 交了句子：照它（标题没交用工具中文名）。没交 / 句子是空的：退成通用渲染——句子空着（界面就不摆那一行），
    逐项行是 `arg_labels.arg_rows`（`brief` 自己带的行排在前面、同名的不重复），逐件行是 `arg_labels.arg_lines`。"""
    args = args if isinstance(args, dict) else {}
    title = ""
    own_rows: tuple = ()
    own_lines: tuple = ()
    unit = DEFAULT_UNIT
    try:
        title = _title_of(tool)
    except Exception as exc:  # noqa: BLE001 - 标题取不出只是少一个名字，那一句照说
        _log(f"{tool} 的中文名没取成: {exc!r}")
        title = str(tool or "")
    try:
        if isinstance(brief, Brief):
            title = _flat(brief.title) or title
            own_rows, own_lines, unit = tuple(brief.rows or ()), tuple(brief.lines or ()), brief.unit
            if _flat(brief.said):
                return _shape(title, brief.said, own_rows, own_lines, unit)
    except Exception as exc:  # noqa: BLE001 - 说不出这一句不许拦弹卡与执行
        _log(f"{tool} 的那一句没摆成，退成通用渲染: {exc!r}")
    try:
        from bll.ai import arg_labels

        have = {_flat(getattr(r, "name", "")) for r in own_rows}
        rows = list(own_rows) + [r for r in arg_labels.arg_rows(tool, args, conn) if r.name not in have]
        lines = own_lines or tuple(arg_labels.arg_lines(tool, args))
        return _shape(title, "", rows, lines, unit)
    except Exception as exc:  # noqa: BLE001
        _log(f"{tool} 的参数没摆成中文名: {exc!r}")
        return {"title": _flat(title) or str(tool or ""), "said": "", "rows": [], "lines": [], "unit": DEFAULT_UNIT}


def archived(data) -> Optional[dict]:
    """随对话存档的那一格：逐件那几行只留前 `LINES_SHOWN` 条，剩几条记在 `more`。没有可存的回 None。"""
    got = read(data)
    if got is None:
        return None
    lines = got["lines"]
    more = got["more"] + max(0, len(lines) - LINES_SHOWN)
    out = dict(got, lines=lines[:LINES_SHOWN])
    if more:
        out["more"] = more
    else:
        out.pop("more", None)
    return out


def read(raw) -> Optional[dict]:
    """读回一格（存档里的、事件里的）：形状对就交 `{title, said, rows, lines, unit, more}`，不对回 None。

    认的形状：字典；`title` / `said` / `unit` 是字；`rows` 是一列 `{name, value, full?}`（都是字）；`lines` 是一列字；
    `more` 是不小于 0 的整数。句子、行、逐件行三样都是空的当没有。"""
    if not isinstance(raw, dict):
        return None
    try:
        title, said, unit = raw.get("title", ""), raw.get("said", ""), raw.get("unit", DEFAULT_UNIT)
        rows, lines, more = raw.get("rows", []), raw.get("lines", []), raw.get("more", 0)
        if not all(isinstance(x, str) for x in (title, said, unit)):
            return None
        if not isinstance(rows, list) or not isinstance(lines, list):
            return None
        if isinstance(more, bool) or not isinstance(more, int) or more < 0:
            return None
        out_rows = []
        for row in rows:
            if not isinstance(row, dict):
                return None
            name, value, full = row.get("name"), row.get("value"), row.get("full", "")
            if not isinstance(name, str) or not isinstance(value, str) or not isinstance(full, str):
                return None
            one = {"name": name, "value": value}
            if full:
                one["full"] = full
            out_rows.append(one)
        if not all(isinstance(ln, str) for ln in lines):
            return None
    except Exception:  # noqa: BLE001 - 存档里的东西什么样都可能，读不出就当没有
        return None
    if not said.strip() and not out_rows and not lines:
        return None
    return {"title": title, "said": said, "rows": out_rows, "lines": list(lines),
            "unit": unit or DEFAULT_UNIT, "more": more}


def file_said(conn, file_id) -> str:
    """一份文件在句子里的写法：`《T6-01 玻璃提料单.xls》（料单，编号 37）`。

    查不到、这个人看不见（`bll/ai/tools._shown_row`，同确认卡原先那句的判据）、没有连接：
    `文件（编号 37，没查到）`——不摆名字，也不说「库里没有」（看不见不等于没有）。"""
    try:
        fid = int(file_id)
    except (TypeError, ValueError):
        return f"文件（编号 {_flat(file_id) or '没给'}，没查到）"
    row = None
    if conn is not None:
        try:
            from bll.ai.tools import _shown_row

            row = _shown_row(conn, fid)
        except Exception as exc:  # noqa: BLE001 - 查不出就照没查到写
            _log(f"文件 {fid} 的名字没查成: {exc!r}")
            row = None
    if row is None:
        return f"文件（编号 {fid}，没查到）"
    from bll.ai.tools import name_of
    from bll.store.customer_overview import doc_kind_zh

    return f"《{name_of(row) or '无文件名'}》（{doc_kind_zh(row.get('doc_kind'))}，编号 {fid}）"


#: 句子里最多点名几个对象；再多写「等 N 条」，全量由调用方放进 `lines`
SHOWN_IN_SAID = 3


def listed(names, unit: str = "条", shown: int = SHOWN_IN_SAID, sep: str = "、") -> str:
    """几个对象在句子里的写法：不超过 `shown` 个用顿号连起来；再多写前 `shown` 个加「等 N 条」。一个都没有回空串。
    每个对象自己带着逗号时（「X」（编号 1），单价 128 元/㎡）`sep` 换成分号。"""
    got = [_flat(n) for n in (names or ()) if _flat(n)]
    if len(got) <= shown:
        return sep.join(got)
    return sep.join(got[:shown]) + f"等 {len(got)} {unit}"


def changed(old, new, unit: str = "") -> str:
    """一格改动的写法：`A 改成 B`（带单位就各接在数后面）；原值读不到只写新值。"""
    tail = f" {unit}" if unit else ""
    new_text = _flat(new)
    old_text = _flat(old)
    if not old_text:
        return f"{new_text}{tail}"
    return f"{old_text} 改成 {new_text}{tail}"


def as_list(raw) -> list:
    """工具参数里「一个或几个」的那一格 → 列表：单个整数 / 字串算一个，列表照原样；别的样子（交错了类型）当没给。"""
    if isinstance(raw, bool):
        return []
    if isinstance(raw, (int, str)):
        return [raw]
    return list(raw) if isinstance(raw, (list, tuple)) else []


def int_list(raw) -> List[int]:
    """`as_list` 里认得出是整数的那几个（数字写成字串的也认），照给的先后、去重。"""
    out: List[int] = []
    for one in as_list(raw):
        if isinstance(one, bool):
            continue
        try:
            number = int(one)
        except (TypeError, ValueError):
            continue
        if number not in out:
            out.append(number)
    return out


def order_arg(conn, args) -> Tuple[Optional[dict], str]:
    """参数里指的那一单（订单号 `order_no` / 订单 id `order_id`）→ (订单那一行, 句子里的叫法)。

    两格都没给：`(None, "")`。找到了：叫法是 `order_ops.order_said`（不带内部编号）。查不到、这个账号看不见
    （判据就是 handler 那一份 `tools.find_order_arg`）：`订单号「JX…」（没查到这一单）` / `订单（编号 N，没查到）`，不点名。"""
    from bll.store.order_ops import NO_ORDER_NO, order_said

    args = args if isinstance(args, dict) else {}
    no = _flat(args.get("order_no"))
    if no == NO_ORDER_NO:
        no = ""
    oid = args.get("order_id")
    if not no and oid in (None, ""):
        return None, ""
    order = None
    if conn is not None:
        from bll.ai.tools import find_order_arg

        order, _why = find_order_arg(conn, {"order_no": no, "order_id": oid})
    if order is not None:
        return order, order_said(order)
    if no:
        return None, f"订单号「{no}」（没查到这一单）"
    return None, f"订单（编号 {_flat(oid)}，没查到）"


# ---------------------------------------------------------------- 过渡件：老的确认卡几行 → Brief

#: 「动的是：」第一行是那一句；「改的是：」与再出现的「动的是：」是逐件的一行
_SAID_PREFIX = "动的是："
_LINE_PREFIX = "改的是："
_SENTENCE_END = "。！？"


def from_card_lines(lines) -> Optional[Brief]:
    """**过渡件**：等术语库那批落库后迁成 brief 再删（连同 `ToolSpec.preview`、`chat_service._preview_lines`）。

    唯一还没写 `brief` 的写工具是 `normalize_add`（它的登记行夹着术语库那批没提交的改动，2026-12-06 那一轮没迁）；
    它老的 `preview` 交的几行在这里读成一个 `Brief`：第一行「动的是：X」→ 那一句（没有句号补一个）；其余每一行
    （「动的是：」「改的是：」的开头去掉）→ 逐件行；一句「动的是：」都没有时第一条顶上来当那一句。一行都没有回 None。"""
    said = ""
    rest = []
    for raw in lines or ():
        text = str(raw or "").strip()
        if not text:
            continue
        if text.startswith(_SAID_PREFIX):
            body = text[len(_SAID_PREFIX):].strip()
            if body and not said:
                said = body
            elif body:
                rest.append(body)
            continue
        if text.startswith(_LINE_PREFIX):
            text = text[len(_LINE_PREFIX):].strip()
        if text:
            rest.append(text)
    if not said and rest:
        said = rest.pop(0)
    if not said:
        return None
    if said[-1] not in _SENTENCE_END:
        said += "。"
    return Brief(said=said, lines=tuple(rest))

