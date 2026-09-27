"""「其他」版式：人自己放一份空白表进来，让 qwen 按那张表的样子填。

2026-09-20 用户：「转excel功能里，导出格式加一个『其他』，选择『其他』时会出现文件框，
可以把其他格式的文件放进去，让 ai 填写放进去的格式。」

为什么不能走 `excel_layouts` 那一套
--------------------------------
厂里那六种版式能走「模板 + 渲染件」是因为**我们自己生成的模板**上有两样东西：
`{{占位符}}`，以及 `locate()` 认得的锚（「产品名称」那一行、「合计」那一行、
按表头文字认出来的高度 / 宽度 / 数量 / 面积 / 单价 / 金额六列）。
人随手放进来的一份表**两样都不会有**——`locate()` 第一句就会抛「找不到产品名称那一行」。
所以这一条另起一套：**不解析结构，只认格子**。

怎么填（三条，全是安全性质，别放宽）
----------------------------------
1. **空白表上原有的字一个都不动**：先把非空格记下来（`printed`），渲染时凡是落在
   非空格上的一律**拒填**并如实说。最坏的情形因此只是「值填错了位置」，
   不会变成「把人家表头改掉的一份废表」——那种废表从外观上看不出来。
2. **数字回原文查**（`check_numbers` 同一条口径）：模型给的每个数字都得能在交给它的
   原文里逐字找到，找不到的整格丢掉并点名丢了几格。图片来源没有原文可查，
   那时整份恒 `needs_review`（8-27 视觉实测口径不放宽）。
3. **恒 needs_review**：这条路没有任何一处能证明「值落在了对的格子里」
   ——回查只证明「这个数在原文里出现过」（CLAUDE.md 反复记的那条盲区）。

零 Qt、不落库。模型调用与 `ai_form._ask` 同一套（text 段、json_mode、关思考链）。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: 空白表最多看多少行 / 列（再大就不是「一张表」了，说清楚只看了前多少）
MAX_ROWS = 120
MAX_COLS = 40

#: 一格最多印多少字进「这张表长什么样」那份图
_CELL_CHARS = 40

#: 表体可以往**印着字的最后一行以下**再写多少行。空白表的 `max_row` 正好停在表头那一行
#: （下面本来就是空的，那才是要填的地方），所以写入的行界限不能用 `nrows`
#: ——第一版就是这么写的，结果每一条表体行都被当成「落在表外」拒掉，
#: 一张送货单只填得进抬头那两格。列不一样：表只有这么宽，写到第 N+1 列就是这张表没有的列。
MAX_WRITE_ROWS_BELOW = 500

_REF_RE = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$")


@dataclass
class BlankForm:
    """人放进来的那张空白表。`ok=False` 时 `why` 是中文原因，界面照实说。"""

    path: str = ""
    name: str = ""
    sheet: str = ""
    nrows: int = 0
    ncols: int = 0
    #: 这张表长什么样（逐格 `A1=文字`），交给模型
    picture: str = ""
    #: 已经印着字的格子（渲染时一律不覆盖）
    printed: set = field(default_factory=set)
    truncated: str = ""
    ok: bool = False
    why: str = ""


@dataclass
class CustomFill:
    """模型填出来的格子。`cells` 是 [(格子号, 值)]，已经过数字回查。"""

    cells: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    ok: bool = False
    note: str = ""
    raw: dict = field(default_factory=dict)


def col_letter(col: int) -> str:
    """1 → A、27 → AA。（openpyxl 有现成的，这里自己写一份省一次 import）"""
    out = ""
    while col > 0:
        col, rem = divmod(col - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def parse_ref(ref: str) -> tuple[int, int]:
    """`C5` → (5, 3)。认不出返回 (0, 0)——**调用方必须判**，别拿 0 去写格子。"""
    got = _REF_RE.match(str(ref or "").strip())
    if got is None:
        return 0, 0
    col = 0
    for ch in got.group(1).upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return int(got.group(2)), col


def _text(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def read_blank_form(path: str | Path) -> BlankForm:
    """把人放进来的那份表读成「长什么样 + 哪些格子已经有字」。

    只收 Excel（xlsx / xlsm）。**xls 老格式与别的格式如实拒绝**——openpyxl 写不了 xls，
    而这条路最后要往这份文件的副本里写格子；能读不能写的话，人会以为转成了
    （本仓反复记的「假成功」一族）。
    """
    p = Path(path)
    out = BlankForm(path=str(p), name=p.name)
    if not p.is_file():
        out.why = f"「{p.name}」找不到了，请重新放一次。"
        return out
    from bll.formats.sniff import sheet_format, sniff

    got = sniff(p)
    if got.kind != "sheet" or sheet_format(p, got) != "xlsx":
        what = got.zh or "这个格式"
        out.why = (f"「{p.name}」是{what}，这一条只认 xlsx 的空白表"
                   "（要往它的副本里逐格写字，xls 老格式与别的格式写不回去）。"
                   "用 Excel / WPS 另存成 .xlsx 再放进来。")
        return out
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[custom_form] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.why = f"「{p.name}」打不开（文件可能被改过或损坏）。"
        return out
    try:
        ws = wb.active
        out.sheet = str(ws.title)
        nrows = min(int(ws.max_row or 0), MAX_ROWS)
        ncols = min(int(ws.max_column or 0), MAX_COLS)
        if int(ws.max_row or 0) > MAX_ROWS or int(ws.max_column or 0) > MAX_COLS:
            out.truncated = (f"这张表很大（{ws.max_row} 行 × {ws.max_column} 列），"
                             f"只看了前 {nrows} 行 × {ncols} 列。")
        lines: list[str] = []
        for r in range(1, nrows + 1):
            for c in range(1, ncols + 1):
                text = _text(ws.cell(row=r, column=c).value)
                if not text:
                    continue
                out.printed.add((r, c))
                if len(text) > _CELL_CHARS:
                    text = text[:_CELL_CHARS] + "…"
                lines.append(f"{col_letter(c)}{r}={text}")
        out.nrows, out.ncols = nrows, ncols
        out.picture = "\n".join(lines)
    finally:
        wb.close()
    if not out.picture:
        out.why = (f"「{p.name}」第一张工作表上一个字都没有——"
                   "这一条要照着表上印好的抬头与表头来填，空表没法当版式。")
        return out
    out.ok = True
    return out


_PROMPT = """你要把一份原始资料填进一张**空白表**里。

【这张空白表长什么样】
下面每行是「格子号=格子里印着的字」，没列出来的格子就是空的。
{picture}
这张表一共 {nrows} 行 × {ncols} 列。{truncated}

【怎么填】
1. 看懂这张表的抬头、表头与表体，把下面那份原始资料里**对应的内容**填进**空着的格子**。
2. 只回空格子。**表上已经印着字的格子一个都不要回**（那是这张表本来的样子，改了就废了）。
3. 表体一行一行往下填，列要对准表头的含义。
4. **原始资料里没有的，就不要填那一格**。绝不要算、不要估、不要编——
   数字必须是原文里逐字出现过的，我们会逐个回查，查不到的会被丢掉。
5. 日期照原文的样子抄。

【回什么】
只回 JSON，不要任何别的字：
{{"cells": [{{"ref": "C5", "value": "河北金昌达玻璃制品有限公司"}}, ...],
  "note": "一句话说明你是怎么理解这张表的"}}
ref 用 A1 这样的格子号，value 一律是字符串。

【原始资料开始】
"""


def build_prompt(form: BlankForm, knowledge: str = "") -> str:
    """问法。`knowledge` 是公司知识层挑出来的页（2026-09-26），接在原始资料之前；空串 = 与以前逐字相同。"""
    head = _PROMPT.format(picture=form.picture, nrows=form.nrows, ncols=form.ncols,
                          truncated=(" " + form.truncated) if form.truncated else "")
    if knowledge.strip():
        head = head.replace("\n【原始资料开始】", "\n" + knowledge.strip() + "\n\n【原始资料开始】", 1)
    return head


def fill_blank_form(content, form: BlankForm, *, cfg: dict | None = None,
                    progress=None, should_stop=None) -> CustomFill:
    """让 qwen 把 `content` 填进 `form` 那张空白表。返回逐格的值（已过数字回查）。"""
    from bll.formats.ai_convert import check_numbers, is_placeholder, transcribe_first
    from bll.formats.ai_form import _ask  # noqa: PLC2701 - 同一套模型调用，别写第二份

    out = CustomFill()
    if not form.ok:
        out.note = form.why
        return out
    if not content.ok:
        out.note = content.note
        return out
    if content.images:
        # 只有图的那几份先让视觉模型抄一道（同 ai_form：判据是「有没有图」不是「有没有文字」）
        content, said = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                         progress=progress)
        if said:
            out.flags.append(said)
    if not content.text.strip() and content.raw_pdf is None:
        out.note = ("这份原始资料没有可读的文字，视觉模型也没从图上抄出字来"
                    "——换一份更清楚的，或者先用「提取文字」看看抄不抄得出来。")
        return out

    # 公司知识层（2026-09-26）：「其他」版式没有版式 key，只带「都适用」的页
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout="",
                                                      text_probe=content.text))
    if knowledge.note:
        out.flags.append(knowledge.note)
    head = build_prompt(form, knowledge.text)
    if content.text.strip():
        obj, err = _ask(head + content.text + "\n【原始资料结束】",
                        cfg=cfg, progress=progress, should_stop=should_stop)
    else:
        obj, err = _ask(head.replace("【原始资料开始】", "原始资料是一份扫描件，附在后面。"),
                        cfg=cfg, progress=progress, pdf=content.raw_pdf,
                        should_stop=should_stop)
    if err:
        out.note = err
        return out
    out.raw = obj
    out.flags.extend(content.flags)

    cells: list[tuple[str, str]] = []
    bad_ref = 0
    placeholders = 0
    for raw in (obj.get("cells") or []):
        if not isinstance(raw, dict):
            continue
        ref = str(raw.get("ref") or "").strip().upper()
        value = _text(raw.get("value"))
        if is_placeholder(value):
            # **占位话当没填**（2026-09-23 复核抓出来的，铁律 3）：这条路上此前**一道判据都没有**
            # ——`check_numbers` 那道闸门只查数字，「未提供」「无」「/」里没有数字，一律放行，
            # 于是原样写进人放进来的那张空白表。同一份输入在合同那条路被 `ai_form._s` 剥成空，
            # 在这条路却印出去，而 flags 一个字不说。
            # **判据用 `ai_convert.is_placeholder` 那一份**，不另写；
            # **绝不在 `_text` 里剥**——`_text` 同时给 `read_blank_form` 读「空白模板上原本印着
            # 的字」用，在那儿剥掉，模板里内容是 `/` `—` 的格子会从 `form.printed` 里掉出去，
            # 「不覆盖原有文字」那道闸门当场失效，出来的是一份改坏了人家表头、外观上看不出来的废表。
            placeholders += 1
            continue
        if not value:
            continue
        row, col = parse_ref(ref)
        if not row or not col:
            bad_ref += 1
            continue
        cells.append((ref, value))
    if bad_ref:
        out.flags.append(f"模型回了 {bad_ref} 个认不出的格子号，已丢掉。")
    if placeholders:
        out.flags.append(f"有 {placeholders} 格模型填的是「无」「未提供」这类占位话，按没填处理"
                         "——那几格空着，不往表上写（原文里没有的一个字都不补）。")

    # **数字回原文查**（铁律 1 那道闸门：提示词里禁算只是第一道）。
    # **一格一次调用**：`check_numbers` 按「第 N 行」回报，一次全送进去就得从那句中文里
    # 把行号抠回来——那是把判据的**措辞**当接口用，改一个字这里就悄悄失灵。
    # 每格一次的代价只是对原文多跑几次正则（实测一份一万多字的原文、几十格，几毫秒）。
    if content.text.strip():
        kept = [(ref, value) for ref, value in cells
                if not check_numbers([[value]], content.text)]
        if len(kept) != len(cells):
            out.flags.append(f"有 {len(cells) - len(kept)} 格里的数字在原文里查不到，已整格丢掉"
                             "（这一条不让模型算数，只让它照抄）。")
        cells = kept
    else:
        out.flags.append("原始资料是扫描件 / 图片，没有可逐字回查的原文"
                         "——表里每一格都要人逐个核对。")

    out.cells = cells
    out.ok = True
    if not cells:
        out.note = "模型没从这份原始资料里填出任何一格。"
        out.ok = False
    return out


def render_blank_form(form: BlankForm, cells, out_path: str | Path) -> tuple[str, list[str]]:
    """把填好的格子写进空白表的**副本**。返回 (产物路径, 要如实说的话)。

    **落在非空格上的一律不写**——那是这张表本来印着的字（抬头、表头、条款），
    覆盖掉之后出来的是一份看着像样、其实已经被改坏的表，比不填严重得多。
    """
    from openpyxl import load_workbook

    said: list[str] = []
    wb = load_workbook(form.path)
    try:
        ws = wb.active
        wrote = on_printed = outside = 0
        last_row = form.nrows + MAX_WRITE_ROWS_BELOW
        for ref, value in cells:
            row, col = parse_ref(ref)
            if not row or not col:
                continue
            if (row, col) in form.printed:
                on_printed += 1
                continue
            if row > last_row or col > form.ncols:
                outside += 1
                continue
            ws.cell(row=row, column=col).value = value
            wrote += 1
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        wb.save(str(out))
    finally:
        wb.close()
    # 两种拒填**分开说**：一种是「差点把人家的表头改掉」，一种是「这张表没有那一格」，
    # 对读的人是两件事
    if on_printed:
        said.append(f"有 {on_printed} 格模型想写到表上原本就印着字的位置，已拒填"
                    "——那几格是这张表本来的样子，覆盖掉就成了一份改坏的表。")
    if outside:
        said.append(f"有 {outside} 格落在这张表以外（列数超了、或者太靠下），已拒填。")
    said.append(f"按「{form.name}」的样子填了 {wrote} 格。")
    return str(out), said
