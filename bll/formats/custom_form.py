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

2026-10-05（整理页「临时信息」复核）：先抄字的判据同 `ai_form`，换成 `ai_convert.needs_transcribe`
（「一份整页扫描的 PDF + 临时信息」那份 PDF 也要先抄，不然在有字那一支被静默丢掉）。

2026-10-05 用户拍板「临时信息与原件冲突时以临时信息为准，结果里说清哪几格按它填的」：临时信息旁边有文件的字时，
「怎么填」多一条 `_NOTES_RULE`（不写临时信息时提示词一个字节不变）；填完由程序回原文比
（`content.notes_filled_line`，不问模型），在 flags 里点名「这几格按临时信息填的：交货日期。」，
叫法取那一格同一行左边印着的字（`label_of`）——表体格子左边没有印着的字，于是只点名「标签：值」那种格子。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——flags 与拒填那几句里讲模型的说法改成
不提模型（「模型回了 N 个认不出的格子号」→「有 N 个认不出的格子号」），「先抄了一道」「表里每一格都要人逐个核对」
「这一条不让模型算数」这几句删了；闸门（拒填、数字回查丢格、占位话当没填）一道没松。

2026-10-23 只用订单号（用户：纸面合同上的合同号彻底不读，导出的合同上「合同号」那一格印这一单的订单号）：
表上印着「合同号：」「合同编号：」的那一格，模型填的不用（`_drop_contract_no`）；调用方知道这份表是给哪一单填的
（`fill_blank_form(order_no=)`）就由程序填那一单的订单号，不知道就空着。

2026-11-13 用户「整理功能只有转 excel-合同的工作流最完整」：
- `fill_blank_form(kind=)`：人放表后的小窗定的单据类型（版式 key）——知识装配按它挑那一类的 AI 规则与页
  （原来只带「都适用」的），提示词写明照《…》的写法与内容填；空 = 老行为一个字节不变。
- 跑两遍比一比（`twice`，开关与第二遍的模型照那一份）：两遍各抄一份字、各过一遍占位话 / 数字回查 / 合同号那三道闸
  （`_cells_of`），同一格里两遍一样才直接用；两遍不一样、只有一遍填了的格子空着、两遍的值交给缺漏确认窗问人
  （`CustomFill.twice`）。回执写进「转格式记录.log」。
- `BlankForm.slots`：表上标签右边空着的格子（[(格子号, 标签的字)]），给缺漏确认窗当「这张表上的空格」。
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
    #: 印着字的格子 → 那一格的字（整句，不截断）。说「哪几格按临时信息填的」时拿左边那一格当标签（2026-10-05）
    texts: dict = field(default_factory=dict)
    #: 合并区里不是左上角的那些格 → 左上角那一格（2026-10-14 真跑：模型往 B2:C2 里的 C2 写，openpyxl 当场抛、
    #: 整份一格都没写出来）。写到这些格的值改写到左上角（左上角空着时），不然拒填
    merged: dict = field(default_factory=dict)
    #: 印着「客户：」这类标签的格子右边、空着的那一格（合并格算左上角）→ [(格子号, 标签的字)]。
    #: 给缺漏确认窗当「这张表上的空格」（2026-11-13 用户：别的转 excel 与转 excel-合同的工作流一致）
    slots: list = field(default_factory=list)
    truncated: str = ""
    ok: bool = False
    why: str = ""


@dataclass
class CustomFill:
    """模型填出来的格子。`cells` 是 [(格子号, 值)]，已经过数字回查；跑两遍时只留两遍一样的。

    `twice`（2026-11-13 跑两遍比一比）：两遍不一样 / 只有一遍填了的格子 → `cells`（[(格子号, 第一遍, 第二遍)]，
    交给缺漏确认窗问人），以及回执要记的几格；没跑两遍是 None。"""

    cells: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    ok: bool = False
    note: str = ""
    raw: dict = field(default_factory=dict)
    twice: dict | None = None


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
        from bll.formats.sheet_pick import first_kept

        # 「当版式的空白表」框里勾了哪一张就用哪一张（2026-10-21），没勾照旧用打开时那一张
        picked = first_kept(p, wb.sheetnames)
        ws = wb[picked] if picked else wb.active
        out.sheet = str(ws.title)
        nrows = min(int(ws.max_row or 0), MAX_ROWS)
        ncols = min(int(ws.max_column or 0), MAX_COLS)
        if int(ws.max_row or 0) > MAX_ROWS or int(ws.max_column or 0) > MAX_COLS:
            out.truncated = (f"这张表很大（{ws.max_row} 行 × {ws.max_column} 列），"
                             f"只看了前 {nrows} 行 × {ncols} 列。")
        lines: list[str] = []
        for rng in ws.merged_cells.ranges:
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    if (r, c) != (rng.min_row, rng.min_col):
                        out.merged[(r, c)] = (rng.min_row, rng.min_col)
        for r in range(1, nrows + 1):
            for c in range(1, ncols + 1):
                text = _text(ws.cell(row=r, column=c).value)
                if not text:
                    continue
                out.printed.add((r, c))
                out.texts[(r, c)] = text
                if len(text) > _CELL_CHARS:
                    text = text[:_CELL_CHARS] + "…"
                lines.append(f"{col_letter(c)}{r}={text}")
        out.nrows, out.ncols = nrows, ncols
        slots = _label_slots(out)
        if slots:
            # 标签右边空着的那一格点出来（2026-10-14 真跑：模型把客户 / 日期 / 单号写进了标签那一格，全被拒填）
            out.slots = list(slots)
            lines.append("")
            lines.append("标签后面空着、等着填的格子："
                         + "、".join(f"{ref}（{label}）" for ref, label in slots))
        out.picture = "\n".join(lines)
    finally:
        wb.close()
    if not out.picture:
        out.why = (f"「{p.name}」第一张工作表上一个字都没有——"
                   "这一条要照着表上印好的抬头与表头来填，空表没法当版式。")
        return out
    out.ok = True
    return out


_LABEL_END = ("：", ":")


def _label_slots(form: BlankForm) -> list[tuple[str, str]]:
    """印着「客户：」「日期：」这类标签的格子右边、空着的那一格（合并格算左上角）。只点名，不替模型决定填什么。
    回 [(格子号, 标签的字)]——标签的字给缺漏确认窗当这一格的叫法（2026-11-13）。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for (r, c), text in sorted(form.texts.items()):
        if not text.endswith(_LABEL_END):
            continue
        nc = c + 1
        while form.merged.get((r, nc)) == (r, c):
            nc += 1                     # 标签自己横着合并了几格：跳过
        target = form.merged.get((r, nc), (r, nc))
        if nc <= form.ncols and target not in form.printed:
            ref = f"{col_letter(target[1])}{target[0]}"
            if ref not in seen:
                seen.add(ref)
                out.append((ref, text))
    return out[:40]


#: 「合同号 / 合同编号」那一格的标签（去掉空白与冒号之后整串比，2026-10-23）
_CONTRACT_NO_LABEL = re.compile(r"^(?:合同号|合同编号|合同编码|合同号码)$")


def _contract_no_slots(form: BlankForm) -> list[str]:
    """印着「合同号：」这类标签的格子右边、空着的那一格（认法同 `_label_slots`）。"""
    out: list[str] = []
    for (r, c), text in sorted(form.texts.items()):
        label = "".join(str(text).split())
        if not label.endswith(_LABEL_END) or not _CONTRACT_NO_LABEL.match(label.rstrip("：:")):
            continue
        nc = c + 1
        while form.merged.get((r, nc)) == (r, c):
            nc += 1
        target = form.merged.get((r, nc), (r, nc))
        if nc <= form.ncols and target not in form.printed:
            ref = f"{col_letter(target[1])}{target[0]}"
            if ref not in out:
                out.append(ref)
    return out


def _drop_contract_no(form: BlankForm, cells: list, order_no: str = "") -> list:
    """模型填进「合同号」那一格的不用（纸面合同上的合同号不读，2026-10-23）；给了订单号就由程序填进那一格。"""
    slots = _contract_no_slots(form)
    kept = [(ref, value) for ref, value in cells
            if ref not in slots and not _CONTRACT_NO_LABEL.match(label_of(form, ref))]
    no = str(order_no or "").strip()
    if no:
        have = {ref for ref, _value in kept}
        kept.extend((ref, no) for ref in slots if ref not in have)
    return kept


#: 一格写成数而不是字：只认不带前导零、整数部分不超过 9 位的十进制数（金额、面积、数量、单价）。
#: 手机号（11 位）、合同号、编号「007」照字写——写成数 Excel 会显示成 1.38E+10 或把前导零吃掉
_PLAIN_NUMBER_RE = re.compile(r"^-?(?:0|[1-9]\d{0,8})(?:\.\d+)?$")


def _cell_value(value):
    """模型回的一律是字符串（提示词要它这样）；像金额、数量的写成数，Excel 里才算得起来（2026-10-14 真跑：
    整张表的数都是「以文本形式存储的数字」）。"""
    text = str(value or "").strip()
    if _PLAIN_NUMBER_RE.match(text):
        try:
            return float(text) if "." in text else int(text)
        except ValueError:
            return value
    return value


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
{{"cells": [{{"ref": "C5", "value": "某某玻璃制品有限公司"}}, ...],
  "note": "一句话说明你是怎么理解这张表的"}}
ref 用 A1 这样的格子号，value 一律是字符串。

【原始资料开始】
"""


#: 「怎么填」里最后一条后面接的那一条（2026-10-05 用户拍板：临时信息与原件冲突时以临时信息为准）。
#: 只有原始资料里临时信息旁边有文件的字时才接；不写临时信息时提示词一个字节不变。
#: 同 `ai_form._NOTES_RULES` 一个意思；哪几格最后是按它填的由程序回原文比（`fill_blank_form` 末尾），不问模型。
_NOTES_ANCHOR = "5. 日期照原文的样子抄。\n"
_NOTES_RULE = (
    "6. 原始资料里标着「第 N 份 / 共 M 份：临时信息」的那一份不是单据原件，是用户自己在整理页上手写的"
    "更正或补充：它和别的文件对不上时以临时信息为准——一格一个值的（交货时间、需方、电话这类）"
    "填临时信息里写的那个，它明确改了哪一行（点名了编号，或者说清了是哪一行），那一行就按它填；"
    "它没提到的，照文件填。\n"
)
#: 临时信息里另有「审单详情里人定的」那一段时接在 `_NOTES_RULE` 后面的那一条（2026-12-12 复核，同 `ai_form._DECIDED_RULE`
#: 一个意思）：那几行是程序照审单详情接上的「项：定下的（文件上另写着：…）」。只在那一段在场时接，没有时提示词逐字节不变
_DECIDED_RULE = (
    "7. 临时信息里「审单详情里人定的」那几行，是人看过几份文件的不同说法之后定下的：这一项照它填；"
    "文件里写着括号里那种说法的格子不照抄；定的是「否」「无」的那一项不填，也不写「否」「无」。\n"
)


def build_prompt(form: BlankForm, knowledge: str = "", *, notes: bool = False,
                 kind: str = "", decided: bool = False) -> str:
    """问法。`knowledge` 是公司知识层挑出来的页（2026-09-26），接在原始资料之前；空串 = 与以前逐字相同。

    `notes`（2026-10-05）：原始资料里有整理页的「临时信息」、旁边还有文件的字（`content.notes_beside_files`），
    「怎么填」里多一条 `_NOTES_RULE`；缺省 False，与以前逐字相同。
    `kind`（2026-11-13）：人放表后的小窗定的单据类型（「加工承揽合同」这类），写一句这张表照《kind》填；
    空串 = 与以前逐字相同。
    `decided`（2026-12-12 复核）：临时信息里另有「审单详情里人定的」那一段（`content.notes_decided`）；`notes` 也为真时
    `_NOTES_RULE` 后面再接 `_DECIDED_RULE`。缺省 False，与以前逐字相同。"""
    # 接在模板上、再填空白表那几格：表上碰巧印着同一句话也不会被接错地方
    rule = _NOTES_RULE + (_DECIDED_RULE if decided else "")
    template = _PROMPT.replace(_NOTES_ANCHOR, _NOTES_ANCHOR + rule, 1) if notes else _PROMPT
    if kind:
        template = template.replace(
            "这张表一共 {nrows} 行 × {ncols} 列。{truncated}\n",
            "这张表一共 {nrows} 行 × {ncols} 列。{truncated}\n"
            f"这张空白表是一份《{kind}》单据：抬头、表体照《{kind}》的写法与内容填。\n",
            1)
    head = template.format(picture=form.picture, nrows=form.nrows, ncols=form.ncols,
                           truncated=(" " + form.truncated) if form.truncated else "")
    if knowledge.strip():
        head = head.replace("\n【原始资料开始】", "\n" + knowledge.strip() + "\n\n【原始资料开始】", 1)
    return head


def _cells_of(form: BlankForm, obj: dict, source_text: str, order_no: str) -> tuple[list, list[str]]:
    """一份模型交回的 JSON → (逐格的值, 要如实说的几句)。占位话当没填（2026-09-23 复核抓出来的，铁律 3）、
    认不出的格子号丢掉、数字回原文查（铁律 1）、合同号那一格换成程序给的订单号（2026-10-23）——
    两道闸门，跑两遍时两遍各走一遍（2026-11-13）。"""
    from bll.formats.ai_convert import check_numbers, is_placeholder

    cells: list[tuple[str, str]] = []
    flags: list[str] = []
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
        flags.append(f"有 {bad_ref} 个认不出的格子号，已丢掉。")
    if placeholders:
        flags.append(f"有 {placeholders} 格填的是「无」「未提供」这类占位话，按没填处理，"
                     "那几格空着。")
    # **数字回原文查**（铁律 1 那道闸门：提示词里禁算只是第一道）。
    # **一格一次调用**：`check_numbers` 按「第 N 行」回报，一次全送进去就得从那句中文里
    # 把行号抠回来——那是把判据的**措辞**当接口用，改一个字这里就悄悄失灵。
    # 每格一次的代价只是对原文多跑几次正则（实测一份一万多字的原文、几十格，几毫秒）。
    if source_text.strip():
        kept = [(ref, value) for ref, value in cells
                if not check_numbers([[value]], source_text)]
        if len(kept) != len(cells):
            flags.append(f"有 {len(cells) - len(kept)} 格里的数字在原文里查不到，已整格丢掉。")
        cells = kept
    # 数字回查之后：订单号是程序填的，不在原文里
    cells = _drop_contract_no(form, cells, order_no)
    return cells, flags


def fill_blank_form(content, form: BlankForm, *, cfg: dict | None = None,
                    progress=None, should_stop=None, order_no: str = "",
                    kind: str = "") -> CustomFill:
    """让 qwen 把 `content` 填进 `form` 那张空白表。返回逐格的值（已过数字回查；跑两遍时只留两遍一样的）。

    `order_no`（2026-10-23）：这份表是给哪一单填的那一单的订单号，填进表上「合同号」那一格（`_drop_contract_no`）。
    `kind`（2026-11-13）：人放表后的小窗定的单据类型（版式 key：contract / order / statement / detail；空 = 没定）——
    按它挑那一类的 AI 规则与知识页（原先只带「都适用」的），提示词里说清这张表照《…》的写法与内容填。
    跑两遍比一比照 `twice` 那一段（开关、第二遍的模型），与转 excel-合同同一条口径。"""
    from bll.formats.ai_convert import (from_drawing, needs_transcribe,
                                        transcribe_first)
    from bll.formats.ai_form import _ask_both, _model_name  # noqa: PLC2701 - 同一套模型调用，别写第二份
    from bll.formats.content import recap

    out = CustomFill()
    if not form.ok:
        out.note = form.why
        return out
    if not content.ok:
        out.note = content.note
        return out
    from bll.formats import twice

    twice_on = twice.enabled_for(kind or "other", cfg)
    content_b = None
    if needs_transcribe(content):
        # 只有图的那几份先让视觉模型抄一道（同 ai_form：判据是「有没有图」不是「有没有文字」）；
        # 2026-10-05 起也含「整份扫描 PDF + 临时信息」里挂着的那份 PDF（判据见 `needs_transcribe`）。
        # 跑两遍时两遍各抄一份（2026-11-13，同合同那条：两遍共用一份抄错的字就比不出来）
        if twice_on:
            from bll.formats.ai_form import _transcribe_both

            content, content_b = _transcribe_both(content, cfg=cfg, progress=progress,
                                                  should_stop=should_stop)
        else:
            content, _said = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                              progress=(lambda n: progress(n))
                                              if progress is not None else None)
        content = recap(content)    # 抄出来的字接进来之后再控一次字数（2026-10-06）
        if content_b is not None:
            content_b = recap(content_b) if str(getattr(content_b, "text", "") or "").strip() else None
    if not content.text.strip() and content.raw_pdf is None:
        out.note = "这份原始资料里没读出文字。"
        return out

    # 公司知识层与 AI 规则（2026-09-26 知识层；2026-11-13 起按 `kind` 挑那一类的规则——此前只带「都适用」的页；
    # 原文来自 CAD 图纸时图纸那一族也带，同填单据那条）
    from bll.formats.conversion_context import probe_text as _probe_text
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout=kind,
                                                      drawing=bool(kind) and from_drawing(content),
                                                      text_probe=_probe_text(content)))
    if knowledge.note:
        out.flags.append(knowledge.note)
    from bll.formats.content import notes_beside_files, notes_decided, notes_filled_line

    beside_notes = notes_beside_files(content)
    kind_zh = ""
    if kind:
        from bll.formats.ai_form import _DOC_ZH

        kind_zh = _DOC_ZH.get(kind, kind)
    head = build_prompt(form, knowledge.text, notes=beside_notes, kind=kind_zh,
                        decided=beside_notes and notes_decided(content))
    if content.text.strip():
        asked = head + content.text + "\n【原始资料结束】"
        asked_b = (head + content_b.text + "\n【原始资料结束】") if content_b is not None else None
        obj, err, second, used = _ask_both(asked, twice_on, cfg=cfg, progress=progress,
                                           should_stop=should_stop, prompt_b=asked_b)
    else:
        asked = head.replace("【原始资料开始】", "原始资料是一份扫描件，附在后面。")
        obj, err, second, used = _ask_both(asked, twice_on, cfg=cfg, progress=progress,
                                           pdf=content.raw_pdf, should_stop=should_stop)
    model_b, why_b = used
    if err and second is not None and not second[1] and not (should_stop is not None and should_stop()):
        (obj, err), second = second, None       # 第一遍没成、另一遍成了：照另一遍（没得比）
    if err:
        out.note = err
        return out
    out.raw = obj
    out.flags.extend(content.flags)

    cells, flags = _cells_of(form, obj, content.text, order_no)
    out.flags.extend(f for f in flags if f not in out.flags)
    if second is not None:
        # **跑两遍比一比**（2026-11-13 用户：与转 excel-合同的工作流一致）：同一格里两遍一样才直接用；
        # 两遍不一样、只有一遍填了的，那一格空着、两遍的值摆成下拉交给缺漏确认窗问人（铁律 3：不替人挑一个印上去）
        if second[1] or not isinstance(second[0], dict):
            out.twice = {"compared": 0, "differ": 0, "cells": [], "model_b": model_b,
                         "why": "第二遍没成：" + str(second[1] or "没交回 JSON")}
        else:
            cells_b, _flags_b = _cells_of(form, second[0],
                                          content_b.text if content_b is not None else content.text,
                                          order_no)
            by_b = {ref: value for ref, value in cells_b}
            kept: list[tuple[str, str]] = []
            differ: list[tuple[str, str, str]] = []
            for ref, value in cells:
                other = by_b.get(ref)
                if other is not None and other == value:
                    kept.append((ref, value))
                else:
                    differ.append((ref, value, other or ""))
            extra = [(ref, "", other) for ref, other in by_b.items()
                     if ref not in {ref for ref, _v in cells}]
            cells = kept
            out.twice = {"compared": len(cells) + len(differ) + len(extra),
                         "differ": len(differ) + len(extra), "cells": differ + extra,
                         "model_b": model_b, "why": ""}
    out.cells = cells
    out.ok = True
    if not cells and not (out.twice and out.twice.get("cells")):
        out.note = "没从这份原始资料里填出任何一格。"
        out.ok = False
    if beside_notes and cells:
        # 哪几格是按临时信息填的（2026-10-05）：程序回原文比，不问模型；值一个字不改
        said = notes_filled_line(content, [(label_of(form, ref), value) for ref, value in cells])
        if said:
            out.flags.append(said)
    # 回执（只记格子数与模型名，不记值）：跑两遍的几格写进「转格式记录.log」（`twice=` 那一列）
    try:
        import json

        from bll.formats.convert_log import record

        t = out.twice or {}
        twice_rec = ({"比了几格": t.get("compared"), "不一样的格": t.get("differ"),
                      "第二遍的模型": t.get("model_b") or "（同第一遍）", "第二个模型没成": t.get("why") or ""}
                     if out.twice is not None else None)
        record(layout_key=kind or "other", model=_model_name(), prompt_chars=len(head),
               source_chars=len(content.text), reply_chars=len(json.dumps(obj, ensure_ascii=False)),
               obj=obj, rules=knowledge.rules, twice=twice_rec)
    except Exception:  # noqa: BLE001 - 回执写不进不该拦住转换
        pass
    return out


#: 左边那一格的字长过这么多就不当标签（多半是一句说明或一个抬头，不是「交货日期：」这种）
_LABEL_MAX = 20


def label_of(form: BlankForm, ref: str) -> str:
    """一格在表上的叫法：**同一行左边最近那一格印着的字**（「交货日期：」→「交货日期」）（2026-10-05）。

    只认左边：表体那几行在空白表上是空的，表体格子左边没有印着字的格子，于是天然回空串
    ——「哪几格按临时信息填的」只点名一格一个值的那种（标签：值），不点名表体里的某一格。
    左边那一格太长（不像标签）也回空串。空串的那一格不点名。
    """
    row, col = parse_ref(ref)
    for c in range(col - 1, 0, -1):
        text = form.texts.get((row, c))
        if text is None:
            continue
        label = "".join(str(text).split()).rstrip("：:")
        return label if 0 < len(label) <= _LABEL_MAX else ""
    return ""


def render_blank_form(form: BlankForm, cells, out_path: str | Path) -> tuple[str, list[str]]:
    """把填好的格子写进空白表的**副本**。返回 (产物路径, 要如实说的话)。

    **落在非空格上的一律不写**——那是这张表本来印着的字（抬头、表头、条款），
    覆盖掉之后出来的是一份看着像样、其实已经被改坏的表，比不填严重得多。
    """
    from openpyxl import load_workbook

    said: list[str] = []
    wb = load_workbook(form.path)
    try:
        ws = wb[form.sheet] if form.sheet and form.sheet in wb.sheetnames else wb.active
        wrote = on_printed = outside = in_merged = 0
        last_row = form.nrows + MAX_WRITE_ROWS_BELOW
        taken: set = set()
        for ref, value in cells:
            row, col = parse_ref(ref)
            if not row or not col:
                continue
            if (row, col) in form.merged:
                # 合并区中间那一格写不进去（openpyxl 当场抛）：改写到左上角；左上角印着字或已经填过就拒填
                anchor = form.merged[(row, col)]
                if anchor in form.printed or anchor in taken:
                    in_merged += 1
                    continue
                row, col = anchor
            if (row, col) in form.printed:
                on_printed += 1
                continue
            if row > last_row or col > form.ncols:
                outside += 1
                continue
            ws.cell(row=row, column=col).value = _cell_value(value)
            taken.add((row, col))
            wrote += 1
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        wb.save(str(out))
    finally:
        wb.close()
    # 两种拒填**分开说**：一种是「差点把人家的表头改掉」，一种是「这张表没有那一格」，
    # 对读的人是两件事
    if on_printed:
        said.append(f"有 {on_printed} 格落在表上原本就印着字的位置，已拒填。")
    if outside:
        said.append(f"有 {outside} 格落在这张表以外（列数超了、或者太靠下），已拒填。")
    if in_merged:
        said.append(f"有 {in_merged} 格落在合并格的中间、而那一块已经印着字或填过了，已拒填。")
    # 最后一句恒是填了几格：`any_export._render_custom` 只说这一句（2026-10-15）
    said.append(f"填了 {wrote} 格。")
    return str(out), said
