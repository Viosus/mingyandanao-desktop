"""让 qwen **填表单**，不是让它「整理成一张表」（2026-09-16 用户两条拍出来的）。

用户原话：
  「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，模块理解不了内容。」
  「现在对于转 excel 的定义可能有歧义，我不仅仅需要数字内容，更需要加工要求等文字信息，
    这些 qwen3.8 的网页版也没有给我提取，想办法让它提取所有有用的信息。」

**为什么非改不可**：上一版给模型的结构是 `{headers, rows}`——一张平表。
一张平表**装不下**合同上那些东西：加工要求是一整段文字、合同号与订货时间是一格一值、
提货方式是两个勾、预付定金与应结算货款在表尾标签的右边。结构里没有它们的位置，
所以它们必然丢——**不是模型不会，是我们没问**。实测（qwen3.8-flash，真单据）换成这份
表单式结构之后，12 个字段 + 整段加工要求 + 备注条款 + 供方账户一次全抄出来了。

**分工（铁律 1：规则 > AI）**：
- qwen 只做它擅长的——**把原文读成一份字段字典**，逐字照抄，没有的填 null；
- 版式、算术、打勾、缺项如实报，一律归模块：出来的 `data` / `values` 直接喂给
  `bll/exports_contract_xls.render_contract_sheet`（与接单页「导出合同」**同一份渲染代码**），
  所以格式页出的合同和厂里天天开的那份是同一种版式。
- **合计不采信模型**：模型回的合计只当参考，模块拿明细自己加一遍；对不上就两个都不印，
  并在缺项里说清差在哪（铁律 2/3：数字不由 LLM 静默落地，算不出就空着，绝不写 0）。

零 Qt、不落库。模型调用一律流式 + JSON 模式（非流式会被 120 秒盖死）。
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_formats_config
from bll.formats.ai_convert import is_placeholder, transcribe_first
from bll.formats.content import Content

#: 版式 key → 这种单据在提示词里叫什么
#: **不写某一家厂的名字**（2026-09-28 用户：软件不只给一家厂用）：原先订单写的是
#: 「锦绣前程玻璃有限责任公司订单」，别的厂用也是这句。表上的抬头模型从空白原版里看得见。
_DOC_ZH = {
    "contract": "加工承揽合同",
    "contract_flat": "加工承揽合同",
    "order": "订单",
    "detail": "订货明细",
    "statement": "对账单",
    "statement_plain": "对账单",
}


@dataclass
class FormResult:
    """填出来的表单。`data` / `values` 直接喂渲染件；`flags` 是要如实说给人听的话。"""

    data: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    note: str = ""
    #: 模型原样回的那份 JSON（落档用，出问题时能回查）
    raw: dict = field(default_factory=dict)
    #: 逐片明细是谁读的：`program` 程序直接从 Excel 料单读 / `model` 模型读 / 空 = 没有明细
    #: （2026-09-28 起能直接读的料单不再经模型，见 `bll/formats/sheet_facts.py`）
    rows_from: str = ""


def _cfg() -> dict:
    return load_formats_config() or {}


def _text_model() -> str:
    return str((_cfg().get("model") or {}).get("text") or "").strip()


def _thinking() -> bool | None:
    """同 ai_convert._thinking：填表单是照抄原文，不需要思考链（实测快 20 倍以上）。"""
    model = _cfg().get("model") or {}
    if "thinking" not in model:
        return False        # 老配置里没有这一格：按关的算，别把 211 秒还给人
    got = model.get("thinking")
    return None if got is None else bool(got)


# ---------------------------------------------------------------- 格式细节知识库

#: 版式上的格式细节写在这份 md 里，不写在代码里（2026-09-18 用户：「预想的是给 ai 额外喂
#: 一个 prompt，里面都是关于格式的细节，这样可以通过知识库维护 prompt，通过 prompt 维护功能」）。
_RULES_PATH = Path(__file__).resolve().parents[2] / "config" / "prompt_doc_format.md"

#: 没有自己那一节的版式，用同族那一节
_RULES_ALIAS = {"statement_plain": "statement", "contract_flat": "contract"}


def _rules_text() -> str:
    """现在生效的那一份规矩：用户配置目录 → 仓库 config → 空串。

    **查找顺序只此一处**（`bll.config.load_prompt_text`）——格式页那扇「转换规则」窗
    改的必须正是这里读的那一份，两边各写一份判据的下场就是「改了没反应」。
    """
    try:
        from bll.config import load_prompt_text

        return load_prompt_text(_RULES_PATH.name)[0]
    except Exception:           # noqa: BLE001 - data_root 读不到也不该让转换崩
        try:
            return _RULES_PATH.read_text(encoding="utf-8") if _RULES_PATH.is_file() else ""
        except OSError:
            return ""


def _sections(text: str) -> dict[str, str]:
    """`## <键> 中文标题` 起一节，键只认第一个词。第一个 `## ` 之前的是文件头，丢掉。"""
    out: dict[str, str] = {}
    key = ""
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if key:
                out[key] = "\n".join(body).strip()
            key = line[3:].split()[0] if line[3:].split() else ""
            body = []
        elif key:
            body.append(line)
    if key:
        out[key] = "\n".join(body).strip()
    return out


def _section_titles(text: str) -> dict[str, str]:
    """`## <键> <中文标题>` 里的中文标题。给提示词里那行节名横幅用。"""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        if line.startswith("## "):
            bits = line[3:].split(None, 1)
            if bits:
                out[bits[0]] = (bits[1].strip() if len(bits) > 1 else "")
    return out


def _banner(key: str, title: str) -> str:
    """一节规矩前面那行横幅。

    2026-09-23 补：`format_rules` 原先只取每节的**正文**，`## common` / `## contract`
    的标题整个丢掉，于是模型看到的是两串各自从「一、」重新开始的序号焊在一起
    （实测一次提示词里「一、」出现三次）。正文里还有「按上面第四条排好」这种互指，
    在拼出来的文本里同时命中两条说相反事情的「四、」。横幅补不回互指的歧义
    （那要改厂里的人自己写的正文，归规则窗那道提醒），但至少让「哪条属于哪节」是清楚的。
    """
    return f"〔{key}{('　' + title) if title else ''}　以下每条的序号只在本节内有效〕"


#: 图纸那一节的 key（2026-09-23 用户「给图纸一个专门的规则区」）
DRAWING_SECTION = "drawing"


def drawing_rules() -> tuple[str, str]:
    """图纸规矩：`## drawing` 那一节。返回 (那一节的正文, 要说给人听的一句)。

    **只要原文来自 CAD 图纸就接这一节**，不管人选的是合同、订单还是「整理成 Excel」
    （2026-09-23 用户「只要是 CAD 格式的都要走图纸规则」）。
    用户机器上那份规矩文件是他自己攒的、不与模板合并，所以老机器上多半**没有**这一节
    ——那时退回随程序发的那份并说一句（规则窗打开会把这一节补进他的文件里）。
    """
    from bll.config import builtin_prompt_text

    got = _sections(_rules_text()).get(DRAWING_SECTION, "")
    if got.strip():
        return got, ""
    shipped = _sections(builtin_prompt_text(_RULES_PATH.name)).get(DRAWING_SECTION, "")
    if shipped.strip():
        return shipped, (f"这台机器的规矩文件里还没有「{DRAWING_SECTION}」（图纸）这一节，"
                         "这次图纸规矩用的是随程序发的那份；打开「转换规则」窗会把它补进来")
    return "", f"{_RULES_PATH.name} 里没有「{DRAWING_SECTION}」（图纸）这一节，这次图纸只按通用规则转"


def _rule_sections(layout_key: str, *, drawing: bool = False) -> list[str]:
    """这一次真正接进提示词的是哪几节（回执里记这个：带了几条规矩是可量的）。

    **judge 要和 `format_rules` 真正接进去的那几节一致**（2026-09-23 放行前审逮到的）：
    原先只看用户那份文件，而 `drawing_rules()` 在用户那份**没有** drawing 节时会退回
    随程序发的那一份——升级上来的机器正是这个形态，于是提示词里明明带着图纸规矩，
    回执却记成没带。回执记错比不记更糟：以后拿它比「带了规矩有没有用」会比出假结论。
    """
    got = _sections(_rules_text())
    want = ["common", _RULES_ALIAS.get(layout_key, layout_key)]
    out = [k for k in dict.fromkeys(want) if got.get(k, "").strip()]
    if drawing and drawing_rules()[0].strip():
        out.append(DRAWING_SECTION + ("" if got.get(DRAWING_SECTION, "").strip()
                                      else "（用的是随程序发的那一份）"))
    return out


def format_rules(layout_key: str, *, drawing: bool = False) -> tuple[str, str]:
    """这种单据在格式上的细节。返回 (接进提示词的那一段, 要说给人听的中文原因，没有就空串)。

    取 `common` 那一节 + 这一种单据自己那一节，原样接在提示词后面；`drawing=True`
    （原文来自 CAD 图纸）再接 `## drawing` 那一节。
    **取不到要如实说**（铁律 6）：静默少接一段，出来的单据和厂里开的那份差在哪，
    人是看不出来的——同 CLAUDE.md 反复记的「没跑过的活被说成跑完没问题」那一族。
    """
    text = _rules_text()
    if not text.strip():
        return "", (f"没找到格式规矩文件 {_RULES_PATH.name}，这一次按内置的通用规则转"
                    "——版式细节可能和厂里开出去的那份不一样。")
    got = _sections(text)
    titles = _section_titles(text)
    want = ("common", _RULES_ALIAS.get(layout_key, layout_key))
    # **每节前面补一行横幅**（2026-09-23）：不补的话两串各自从「一、」起的序号会焊在一起
    parts = [_banner(k, titles.get(k, "")) + "\n" + got[k] for k in want if got.get(k)]
    if drawing:
        section, why = drawing_rules()
        if section:
            parts.append(_banner(DRAWING_SECTION, titles.get(DRAWING_SECTION, "图纸（CAD）"))
                         + "\n" + section)
        if why:
            return "\n\n".join(parts), why
    if not parts:
        return "", (f"{_RULES_PATH.name} 里没有「{want[1]}」这一节，"
                    "这一次只按通用规则转。")
    return "\n\n".join(parts), ""


# ---------------------------------------------------------------- 固定话术与交期

#: 哪几种单据要贴加工要求栏尾部那段固定话术。**只有合同**——用户 2026-09-18 给的那份固定段说的是
#: 加工承揽合同；订单那张表最右栏虽然也装加工要求，但没有样本，不擅自贴。
_WORDING_LAYOUTS = ("contract",)

#: 固定话术与「中空玻璃默认交期」的**代码缺省是空的**（2026-09-28 用户：软件不只给一家厂用，
#: 写死的内容不能影响别的公司）。原先这里写着一家厂的那几句话与「12 天」，别的厂不改配置就照它
#: 出合同。现在按公司下发：本厂资料的 `contract_wording` > formats.yaml 里的老位置 > 这里
#: （`bll/company.contract_wording`）。只有「凭什么认中空」那几个词是行业通用的，留在代码里。
_WORDING_DEFAULTS = {
    "price_note": "",
    "tail": [],
    "drop_when_ship": [],
    "insulated_lead_days": 0,
    "insulated_marks": ["中空", "暖边", "空气层", "Ar", "氩"],
}


def _wording() -> dict:
    """逐项覆盖，不整段替换：本厂资料或配置里只写了一格，别的仍按缺省。"""
    from bll import company

    out = dict(_WORDING_DEFAULTS)
    for key, value in company.contract_wording(_cfg().get("contract_wording")).items():
        if key in out and value is not None:
            out[key] = value
    return out


def _apply_wording(text: str, mode: str) -> str:
    """加工要求栏尾部的固定段（2026-09-18 用户「此段为固定格式」）。

    **这几句由模块贴，不问模型**（铁律 1）：它是每份合同都一样的商务话术，
    交给模型每次都可能被改写一遍，而这是要签字盖章的文书。模型只管把原件上
    真写了的抄回来——写了「此单价含自爆。」就并成「此单价含税含自爆。」。

    `如需代办运输运费另计。` 在提货方式已经是代办运输时去掉（用户原话：
    「如订单为代办运输则删掉这句」）。
    """
    w = _wording()
    base = str(w.get("price_note") or "").strip()
    tail = [str(x).strip() for x in (w.get("tail") or []) if str(x).strip()]
    drop = {str(x).strip() for x in (w.get("drop_when_ship") or [])}

    kept: list[str] = []
    extras: list[str] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if s in tail:
            continue                    # 模型自己抄了一遍，别印两遍
        if base and s.startswith("此单价"):
            # 「此单价含自爆。」→ 记下「自爆」，「含税」由固定话术出
            extras.extend(x for x in re.findall(r"含([^含。；，、\s]+)", s) if x != "税")
            continue
        kept.append(line.rstrip())
    while kept and not kept[-1]:
        kept.pop()
    if base:
        kept.append(base + "".join(f"含{x}" for x in dict.fromkeys(extras)) + "。")
    for line in tail:
        if mode == "乙方送货" and line in drop:
            continue
        kept.append(line)
    return "\n".join(kept)


_DATE_RE = re.compile(r"(\d{2,4})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})\s*日?")


def _norm_date(text: str) -> str:
    """日期写成厂里那三种单据上的样子：`2026 年 09月 18日`。

    **只改写法，不改日期本身**；认不出来的原样返回（认不出就别动，乱改比不改糟）。
    """
    got = _DATE_RE.search(text or "")
    if not got:
        return text
    year, month, day = (int(x) for x in got.groups())
    if year < 100:
        year += 2000
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return text
    return f"{year} 年 {month:02d}月 {day:02d}日"


def _is_insulated(items: list[dict]) -> bool:
    marks = [str(x) for x in (_wording().get("insulated_marks") or []) if str(x).strip()]
    for it in items:
        config = str(it.get("product_config") or "")
        if any(m in config for m in marks):
            return True
    return False


def _lead_delivery(order_date: str, items: list[dict]) -> tuple[str, str]:
    """原件没写交货时间、这一单又是中空玻璃：按订货日期往后 N 天补。

    返回 (日期, 要说给人听的那句话)。补不出来就两个都是空串——**日子不许硬凑**：
    订货日期没读出来、或者看不出是不是中空，都如实空着（铁律 3）。

    依据：2026-09-18 用户「交期中空玻璃无要求默认12天」。真实那一单 09-18 订货、
    09-30 交货，正好 12 天。天数是那家厂的规矩，2026-09-28 起在本厂资料里配，代码缺省是 0（不补）。
    """
    days = _wording().get("insulated_lead_days")
    try:
        days = int(days)
    except (TypeError, ValueError):
        return "", ""
    if days <= 0 or not _is_insulated(items):
        return "", ""
    got = _DATE_RE.search(order_date or "")
    if not got:
        return "", ""
    from datetime import date, timedelta

    year, month, day = (int(x) for x in got.groups())
    if year < 100:
        year += 2000
    try:
        when = date(year, month, day) + timedelta(days=days)
    except ValueError:
        return "", ""
    text = f"{when.year} 年 {when.month:02d}月 {when.day:02d}日"
    return text, (f"原件没写交货时间，这一单是中空玻璃，按订货日期往后 {days} 天"
                  f"填的「{text}」——不对就在单据上改掉")


def _num(value):
    """读成数。读不出返回 None——**不猜、不用 0 顶替**（铁律 3）。"""
    s = str(value if value is not None else "").replace(",", "").replace("，", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


#: 模板读不出来时的兜底字段表（老写法，逐字保留）。**只在读不到空白原版时用**
_FALLBACK_FIELDS = (
    '  "customer": "需方（客户）公司全称",\n'
    '  "contract_no": "合同号 / 单号",\n'
    '  "order_date": "订货日期，原样照抄",\n'
    '  "delivery_date": "交货日期本身，只要日期；后面括号里的说明不要抄",\n'
    '  "requirements": "加工要求整段原文，一行一条，换行分隔",\n'
    '  "customer_address": "需方地址", "customer_rep": "需方代表人",\n'
    '  "customer_tel": "需方电话", "customer_bank": "需方开户行",\n'
    '  "customer_bank_account": "需方账号",\n'
)

#: 表体与钱那几项：**它们不是模板上的空格**（表体是逐行摆进去的，合计与定金余款由模块算），
#: 所以不随模板走，固定问。拆成「逐片那一项」与「其余」两段：逐片明细由程序直接读的时候
#: （2026-09-28，`sheet_facts`），前一段换成 `_program_items_field`，后一段照旧。
_ITEMS_FIELD = (
    '  "items": [{"product_config": "玻璃配置（产品名称那一行写的）",\n'
    '             "glass_no": "编号", "height_mm": "高", "width_mm": "宽",\n'
    '             "qty": "数量", "area_m2": "面积", "unit_price": "单价", "amount": "金额"}],\n'
)
_BODY_REST = (
    '  "extras": [{"name": "附加计费项（粘附框 / 切边 / 调弧这类）", "qty": "数量",\n'
    '              "unit": "米 或 个", "unit_price": "单价", "amount": "金额"}],\n'
    '  "total_qty": "合计数量", "total_area": "合计面积", "total_amount": "合计金额",\n'
    '  "deposit": "预付定金", "balance": "应结算货款 / 应付余额",\n'
    '  "texts": [{"title": "这段文字是什么", "body": "整段原文"}],\n'
    '  "note": "一句话说明这是什么单据"\n'
)
_BODY_FIELDS = _ITEMS_FIELD + _BODY_REST


def _program_items_field(facts) -> str:
    """逐片明细由程序直接从 Excel 读了的时候，问模型的那一项换成这个：
    items 留空，只要它把料单里出现的玻璃配置写成全称（规矩 common 三），程序再逐行换上。"""
    shown = facts.configs[:40]
    listed = "、".join(f"「{c}」" for c in shown)
    more = f" 等 {len(facts.configs)} 种" if len(facts.configs) > len(shown) else ""
    return (
        f'  "items": [] （留空：逐片明细共 {len(facts.rows)} 行，程序已经直接从 Excel 料单里'
        '读出来了，一行不删一行不改，你不用抄）,\n'
        '  "configs": [{"原文": "料单上的玻璃配置原文", "写成": "照下面格式规矩里写玻璃配置的那一条'
        '写成的全称；不用改就原样写"}] （料单上的玻璃配置原文就是这几种，逐种写一条：'
        f'{listed}{more}）,\n'
    )


#: 逐片明细由程序读了的时候替掉 `_MULTI_RULES` 的那一块（2026-09-28）：items 已经不用模型给，
#: 讲「items 该取哪一份」的那几条就不该再出现——留着只会让模型又去抄一遍明细。
_PROGRAM_RULES = (
    "这一次**逐片明细由程序直接从 Excel 料单读**，不用你抄。再加两条：",
    (
        "items 留空数组；configs 里把列出来的每一种玻璃配置都写一条，只许补格式规矩里说的那几个字，"
        "数字、层数、加号、括号一个都不许动，不用改就原样写；",
        "几份文件时，抬头、合同号、日期、定金这类一格一个值的，取合同 / 订单那一份。",
    ),
)


def _fields_block(layout) -> tuple[str, list[str]]:
    """要问模型的那几格，**由空白原版说了算**。返回 (JSON 片段, 空格 key 列表)。

    2026-09-16 用户：「没有把 samples 里的合同.xls 喂给 ai，让它用提取到的信息去填这个模板。」
    在此之前问的是一份**写死在代码里**的字段清单，模板长什么样、上面有几个空、
    每个空的标签写的是什么，模型从头到尾没见过。实测的代价：订单模板上的
    `salesman`（业务经理）与 `preparer`（制单人）两个空**从来没被问过**，出来的单子那两格恒空。
    现在逐格扫模板里的 `{{key}}`，把 key 与它在表上的那句话一起交给模型。
    """
    from bll.formats.excel_layouts import _ASK_EXTRA, template_blanks  # noqa: PLC2701

    blanks = template_blanks(layout) if layout is not None else []
    if not blanks:
        return _FALLBACK_FIELDS, []
    lines = [f'  "{b.key}": "{b.ask}",\n' for b in blanks]
    lines += [f'  "{k}": "{ask}",\n' for k, ask in _ASK_EXTRA.items()]
    return "".join(lines), [b.key for b in blanks]


#: 几份文件并在一起时补的那一段。**2026-09-18 真跑逼出来的**：把冠鲁那一单的
#: 「合同 + 带价料单」两份一起转成对账单，模型挑了**合同上那 8 档价表**当逐片明细
#: （一档一行、只有面积和单价，没有编号与高宽），于是公式写不了、合计给不出。
#: 不是模型不会，是我们没说该拿哪一份当明细。
#: 最后一句是钱上的要害：两份都列进去就是把同一批玻璃算两遍。
#: **序号不写死**（2026-09-23）：多份那组与图纸那组原先都从「7.」起编，两份图纸一起转时
#: 两块会同时进提示词，于是同一份提示词里真的有两条「7.」、两条「8.」、两条「9.」，
#: 讲的还都是 items 该怎么取——「第 7 条」这个最省 token 的引用手段就此失效。
#: 现在每块只写引子与条目本身，序号由 `_numbered` 在渲染时连号算。
_MULTI_RULES = (
    "这一次给了你**几份文件**，每份前面都有「第 N 份 / 共 M 份：文件名」。再加三条：",
    (
        "items 取**最细的那一份**——料单那种一片一行、带编号与高宽的才是逐片明细；",
        "合同上那种「一档一行、只有面积和单价」的价表**不要当成 items**，它是同一批货的汇总；",
        # 2026-09-28 改：原先写「同一片玻璃只列一次」，真跑三遍模型都把它用到了单份料单**内部**，
        # 删掉了料单里真写了两遍的 BL-503 / BL-504（合同的钱正是按两遍算的），合计因此印不出来。
        # 要说死的是「跨文件别重复列」，同一份料单里写了几行就是几行——重不重复由核对去查。
        "**同一批货不要从两份文件里各列一遍**：合同价表和料单说的是同一批货时，只列料单那一份；"
        "但**同一份料单里自己写了两行的（编号、尺寸都一样），照原样两行都列**，"
        "那是不是写重了由核对去查，不由你删。"
        "抬头、合同号、日期、定金这类一格一个值的，取合同 / 订单那一份。",
    ),
)


#: 原文来自 CAD 图纸时多给的几条（2026-09-22 用户「CAD 里面的信息很多是要写进合同的」）。
#: 图纸的正文是「模块整理的玻璃清单」+ 散着的标注文字，和一份单据长得完全不一样，
#: 不说清哪几行是逐片明细，模型会拿散文字去凑。
_DRAWING_RULES = (
    "这份原文来自 **CAD 图纸**（不是一份单据），再加三条：",
    (
        "逐片明细（items）优先从开头那段「模块从图上读出的玻璃清单」取：那几行是"
        "「玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | 加工图号 | 备注 | 在哪几张小图上 | 要注意的」，"
        "对应 glass_no / qty / width_mm / height_mm / product_config，加工图号与备注写进该行的备注；"
        "写着「-」的格子就是图上没有，填 null；",
        "「每张小图」里的技术要求、以及「图上的文字」里成段的说明（玻璃配置为…、加工要求、"
        "3C 标识、均质、磨边这类）进 texts，图签里的项目名称 / 图号填对应的格；",
        "需方只在图签里明确写着单位名称时才填（图签上的单位多半就是需方）；合同号、单价、金额、"
        "定金、提货方式一律 null——图纸上本来就没有这些，别从散文字里凑。",
    ),
)


#: 图纸先单独过了一层、这一层拿到的是「料单 + 图纸信息」时多给的几条（2026-09-23）。
#: 谁是明细、谁是补充要说死：图纸信息是模型整理的、料单是人开的，尺寸数量以料单为准。
_MIXED_RULES = (
    "原文末尾那段「图纸信息」是图纸**先单独按图纸规矩整理出来的**（模型认的，不是原件）。再加三条：",
    (
        "逐片明细、尺寸、数量、编号一律以料单 / 合同那几份为准；图纸信息里的逐片只用来"
        "对照，对不上的写进 texts 说明，**不要**拿图纸上的数顶掉料单上的数；",
        "图纸信息里的加工要求 / 技术要求、玻璃配置、项目名称，料单里没有的就补进 requirements / "
        "product_config / project_name，有的以料单为准；",
        "合同号、单价、金额、定金、提货方式仍然只取合同 / 订单那几份，图纸信息里不会有。",
    ),
)


#: 每次都发的那六条。**第 1 条与第 5 条是 md 规矩不许推翻的**（见 `_RULES_PREAMBLE`）。
_BASE_RULES = (
    "每一格都逐字照抄原文，不换算、不补全、不润色；",
    "**原文里没有的一律填 null**，绝不编、绝不算、也不要写「无」「未提供」这类占位话；",
    "表上印好的固定文字（供方的名称地址电话、条款、括号里的说明）**不要抄进来**，"
    "它们本来就在表上；",
    "items 里**每一行都要带 product_config**（「产品名称：」那一行管到下一个同类行为止，"
    "这中间的每一片都属于它）；",
    "合计、定金、余款、每一行的面积与金额**照抄原文，一个都不要自己算**——"
    "加法与面积由程序做，你算出来的数程序会当场查出来并把那一格清空；",
    "texts 放剩下那些成段的文字（付款方式、备注条款、账户信息…），别丢。",
)

#: 接 md 规矩之前那段话。**冲突时谁说了算，要逐条说死**（2026-09-23）：
#: 原先只写「和上面第 1 条冲突时以下面为准」，于是厂里的人在规则窗里写下
#: 「当提到了面积单价的信息的时候，如果信息充分，先计算好价格再填表」之后，
#: 它与第 5 条（合计不要自己算）正面打架而提示词没裁决——模型照哪条做都算守规矩。
#: 现在：第 5 条那一族（钱与面积）md 推不翻，并说明为什么（程序会算、会查、会清）。
_RULES_PREAMBLE = (
    "\n【这种单据在格式上的细节】\n"
    "下面这几条讲的是**写法**。它们和上面第 1 条「逐字照抄」冲突的时候以下面为准，"
    "但**只在下面点名的那几格上改写法**，别的一律仍然逐字照抄；"
    "下面提到过的东西，原文里没有的照样填 null。\n"
    "**例外：第 5 条（钱与面积不要自己算）下面这些规矩推不翻。**"
    "无论下面怎么说，合计、定金、余款、每一行的面积与金额都只照抄原文——"
    "程序会拿明细自己算一遍并逐格回原文核对，你算出来的数会被清空，于是那一格反而空着。\n"
)


#: **原文之后重述的那几条**（2026-09-23）。实测一次真单据（冠鲁合同 + 带价料单）整份输入
#: 20073 字，指令全在前 5617 字，之后 14456 字全是原文——模型开始生成之前读到的最后一行
#: 是「审核　日期　批准　日期」。这里在原文后面把**最硬的那几条**再说一遍。
#:
#: **只放 md 规矩推不翻的那几条**：原文没有的填 null（第 2 条）、表上印好的不抄（第 3 条）、
#: 钱与面积不要自己算（第 5 条，`_RULES_PREAMBLE` 里已声明 md 推不翻）。
#: **有意不放第 1 条「逐字照抄」**——那一条正是厂里的人在规则窗里写的写法规矩要覆盖的
#: （配置写全称、日期归一都是改写法），按近因摆在最后会把他维护的东西压掉而一句话不说。
#: 下标取自 `_BASE_RULES`，与前面同源——两处各写一份的下场是改了一处另一处还旧着。
_TAIL_RULES = (1, 2, 4)

#: 这一段与前面同源渲染。`prompt.restate_after_text` 关掉 = 回到只在前面说一遍。
_TAIL_HEAD = "\n【再说一遍，上面那份原文里没有的东西一个都不许填】\n"


def restate_tail(cfg: dict | None = None) -> str:
    """原文之后重述的那一小段。关掉或取不到就返回空串。"""
    section = ((cfg if cfg is not None else _cfg()) or {}).get("prompt")
    if isinstance(section, dict) and section.get("restate_after_text") is not None:
        if not section.get("restate_after_text"):
            return ""
    lines = [f"{i + 1}. {_BASE_RULES[i]}" for i in _TAIL_RULES]
    return (_TAIL_HEAD + "\n".join(lines)
            + "\n只输出那一个 JSON 对象，不要写别的话。\n")


def _numbered(*blocks) -> str:
    """把「引子 + 条目」的几块拼成**连号**的规则段。

    2026-09-23 立：序号写死在字符串里的下场是同一份提示词里出现两个「7.」
    （多份那组与图纸那组都从 7 起编，两份图纸一起转时同时在场）。
    序号在这里统一算，加一块规则不用再去数上一块编到几。
    """
    lines: list[str] = []
    n = 0
    for intro, rules in blocks:
        if intro:
            lines.append(intro)
        for rule in rules:
            n += 1
            lines.append(f"{n}. {rule}")
    return "\n".join(lines) + "\n"


def _from_drawing(content: Content) -> bool:
    """这份内容是不是从 CAD 图纸读出来的（几份并在一起时看有没有那段清单的标题）。"""
    return content.fmt == "drawing" or "【模块从图上读出的玻璃清单" in (content.text or "")


def _file_count(content: Content) -> int:
    """这份内容是几份文件并出来的。

    `read_contents` 并多份时把 kind 记成 `multi`，并在正文里给每份加一行
    「第 N 份 / 共 M 份：文件名」——份数就从那行里数，不另存一个字段
    （另存一个字段就会有「两处说法不一致」的那一天）。
    """
    if content.kind != "multi":
        return 1
    import re

    got = re.search(r"共 (\d+) 份", content.text or "")
    return int(got.group(1)) if got else 2


def _prompt(kind_zh: str, layout=None, *, files: int = 1, rules: str = "",
            drawing: bool = False, mixed: bool = False,
            knowledge: str = "", program=None) -> tuple[str, list[str]]:
    """问法。返回 (提示词, 这份模板上的空格 key)。

    `files`：这一次并了几份文件（>1 时多给三条「怎么合」的规矩，见 `_MULTI_RULES`）。
    `rules`：`config/prompt_doc_format.md` 里这种单据的格式细节，原样接在规则后面。
    `drawing`：原文来自 CAD 图纸（多给 `_DRAWING_RULES` 那三条）。
    `mixed`：图纸先单独过了一层，这一层拿到的是「料单 + 图纸信息」（多给 `_MIXED_RULES`）。
    `knowledge`：公司知识层按键挑出来的那几页（`bll/knowledge/assemble.py`，2026-09-26），
    接在规矩之后、原文之前；空串 = 这一次没有相关的页，提示词与以前逐字相同。
    `program`：程序直接从 Excel 料单读出的逐片明细（`sheet_facts.SheetFacts`，2026-09-28）。
    给了且有行时，items 那一项换成「留空 + 把玻璃配置写成全称」，讲 items 怎么取的
    `_MULTI_RULES` 换成 `_PROGRAM_RULES`；不给（或没有行）时提示词与以前逐字相同。
    """
    from bll.formats.excel_layouts import template_picture

    by_program = program is not None and program.has_rows
    fields, keys = _fields_block(layout)
    picture = template_picture(layout) if layout is not None else ""
    where = f"{files} 份单据" if files > 1 else "一份单据"
    head = f"下面是从{where}里读出来的全部内容。请把它填成厂里那份《{kind_zh}》。\n"
    if picture:
        # **把空白原版本身摆给模型看**：光给一串字段名，模型不知道这张表长什么样、
        # 自己抄回来的东西该是什么粒度。「＿＿」就是要它填的空。
        head += (f"\n【这份《{kind_zh}》的空白原版长这样，「＿＿」是要填的空】\n"
                 f"{picture}\n【原版到此为止】\n\n")
    if by_program:
        items_field, rule_blocks = _program_items_field(program), [_PROGRAM_RULES]
    else:
        items_field, rule_blocks = _ITEMS_FIELD, ([_MULTI_RULES] if files > 1 else [])
    return (
        head
        + "只输出一个 JSON 对象（每一项后面那句话是它在表上的位置与填法）：\n{\n"
        + fields
        + items_field
        + _BODY_REST
        + "}\n"
        "规则：\n"
        + _numbered(("", _BASE_RULES),
                    *rule_blocks,
                    *([_DRAWING_RULES] if drawing else []),
                    *([_MIXED_RULES] if mixed else []))
        + ((_RULES_PREAMBLE + f"{rules}\n") if rules.strip() else "")
        + (("\n" + knowledge.strip() + "\n") if knowledge.strip() else "")
        + "\n【原文开始】\n"
    ), keys


def fill_doc_form(content: Content, layout_key: str, *, cfg: dict | None = None,
                  progress: Callable[[int], None] | None = None,
                  should_stop=None) -> FormResult:
    """让 qwen 把一份文件的内容填成单据表单。返回可直接渲染的 data / values。"""
    out = FormResult()
    if not content.ok:
        out.note = content.note
        return out
    #: 原文是不是模型自己抄出来的（图片那条走过 transcribe_first）。
    #: 落地前那道回查要靠它说一句「查的是抄出来的字、不是原图」。
    transcribed = False
    if content.images:
        # **自己先抄一道，别让人去手动点「提取文字」**（2026-09-18 用户：「图片直接转化为
        # excel，中间没有自动提取文字」）。原先这里直接回一句「先用『提取文字』…」，
        # 于是一张料单照片想套厂里的版式，人得自己跑两趟——而那两趟我们完全做得了。
        # **判据是「有没有图」不是「有没有文字」**（2026-09-20 修）：几份并在一起时，
        # 一份文字版 PDF + 一张照片这种组合里，正文是 PDF 的、照片的内容一个字都没进来，
        # 而下面只看 `content.text` ——照片就此静默消失。
        content, said_first = transcribe_first(content, cfg=cfg, should_stop=should_stop,
                                               progress=(lambda n: progress(n))
                                               if progress is not None else None)
        if said_first:
            out.flags.append(said_first)
            transcribed = True
    if not content.text.strip() and content.raw_pdf is None:
        # 2026-09-28 铁律 12：只说结果，「换一张更清楚的照片，或者先用「提取文字」…」删了
        out.note = "这份文件没有可读的文字，视觉模型也没从图上抄出字来。"
        return out

    from bll.formats.drawing_brief import prepare_mixed
    from bll.formats.excel_layouts import load_layout, template_has

    # **图纸和别的文件一起转时，图纸先单独过一层图纸规矩**（2026-09-23 用户拍板）：
    # 第二层拿到的是「料单 + 一小段图纸信息」，不再是「料单 + 几百条散着的标注」。
    content, brief, said_mixed = prepare_mixed(content, cfg=cfg, progress=progress,
                                               should_stop=should_stop)
    out.flags.extend(said_mixed)
    mixed = brief is not None and brief.ok
    from_drawing = _from_drawing(content) and not mixed

    # **能直接读的 Excel 料单，逐片明细由程序读、不经模型**（2026-09-28 用户「都修，怎么稳妥怎么来」）。
    # 真跑量出来的：冠鲁那份料单里 BL-503 / BL-504 各写两遍，模型三遍都删掉一遍，合计因此印不出。
    # 合同原件（按价档签的 Excel）里的钱也一并由程序读，加得平才用（`sheet_facts` 文件头）。
    # 读不了的（PDF、扫描件、图片、Word）照旧交给模型；PDF 表体只读个行数给下面那道提醒当参照。
    from bll.formats import sheet_facts

    facts = sheet_facts.collect(content)
    row_reference = None if facts.has_rows else sheet_facts.pdf_row_reference(content)

    layout = load_layout(layout_key)
    # 只要原文来自 CAD 图纸，就把规矩文件里 `## drawing` 那一节也接上（2026-09-23）
    rules, why_no_rules = format_rules(layout_key, drawing=from_drawing)
    # 公司知识层（2026-09-26）：按版式 / 是否图纸 / 原文里出现的客户词挑出相关的页，接在规矩之后。
    # **只读本机快照、不连库**（转一份文书不走 RDS 往返，09-20 口径）；裁掉的页在 flags 里点名。
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout=layout_key,
                                                      drawing=from_drawing, text_probe=content.text))
    head, blank_keys = _prompt(_DOC_ZH.get(layout_key, "单据"), layout if layout.ok else None,
                               files=_file_count(content), rules=rules,
                               drawing=from_drawing, mixed=mixed, knowledge=knowledge.text,
                               program=facts)
    if content.text.strip():
        # **原文之后再说一遍最硬的那几条**（2026-09-23）：指令全在前面、原文一万多字在后面，
        # 模型动笔前读到的最后一行是原件的落款行。扫描件直发那一支不接（见下面那支的说明）。
        obj, err = _ask(head + content.text + "\n【原文结束】" + restate_tail(cfg),
                        cfg=cfg, progress=progress, should_stop=should_stop)
    else:
        # 扫描件：**整份 PDF 交给模型自己 OCR 再填**（2026-09-16 实测比渲染成图 + 视觉准：
        # 同一份扫描合同，直发读对了合同号，渲染那条把年份抄错了一年）。
        # **这一支不接 `restate_tail`**：`attach_pdf` 把 file 段插在这条消息的最前面，
        # 所以这条路上指令本来就在内容之后，近因已经在指令这一边，再重述一遍是白花 token。
        head = head.replace("下面是从一份单据里读出来的全部内容。", "这是一份单据的扫描件。")
        head = head.replace("\n【原文开始】\n", "")
        obj, err = _ask(head, cfg=cfg, progress=progress, pdf=content.raw_pdf,
                        should_stop=should_stop)
    if err:
        out.note = err
        return out
    out.raw = obj
    # **append，不是整份重新赋值**（2026-09-23 修）：原先这里写 `out.flags = list(...)`，
    # 把上面刚 append 的 `said_first`（视觉模型抄录那句）静默吞掉——干了的活说不出来。
    out.flags.extend(f for f in content.flags if f not in out.flags)
    out.flags.extend(f for f in said_mixed if f not in out.flags)
    if why_no_rules:
        out.flags.append(why_no_rules)
    if knowledge.note:
        out.flags.append(knowledge.note)
    if from_drawing and isinstance(obj, dict) and _s(obj.get("delivery_mode")):
        # **图纸上不会写提货方式，模型给的那一个没有依据**（2026-09-22 真跑：客户的窗型图填成合同，
        # 「自提」被打了勾，图上一个字都没提过）。正式合同上印错运输责任比空着严重得多——
        # 规则 > AI（铁律 1）：不采信，两个框都空着，签之前人手工勾。
        obj["delivery_mode"] = None
        out.flags.append("提货方式图纸上不会写，模型给的那一个没有依据、不采信——合同上两个框都空着")
    # **落地前逐格核对**（2026-09-23 用户「规则太多，qwen3.8 忘记规则」查出来的真问题）：
    # 这条出签章单据的路此前一道确定性校验都没有——`check_numbers` 的调用方在
    # ai_convert / custom_form / drawing_brief 都有，唯独这里零命中，而唯一的算术闸门
    # `_totals` 比的是「逐行之和 vs 模型给的合计」，两边出自同一次生成，自洽的编造必然放行。
    # 跑在 `_build` 之前、只看模型原样回的 obj：程序自己补的东西（固定话术、归一后的日期、
    # 中空默认交期）天然在射程之外，不用维护白名单。**只清格、不改数**（铁律 2）。
    if isinstance(obj, dict):
        from bll.formats.excel_layouts import template_picture
        from bll.formats.form_check import verify

        try:
            picture = template_picture(layout) if layout.ok else ""
        except Exception:      # noqa: BLE001 - 读不出空白原版只少一条检查，不该让转换崩
            picture = ""
        checked = verify(obj, content.text, layout_key=layout_key, template=picture,
                         cfg=cfg, from_model_text=transcribed,
                         rows_by_program=facts.has_rows, row_reference=row_reference)
        out.flags.extend(checked.flags)
        # 留一条回执（**只记长度与字段名，不记原文与值**）：「这一次忘了哪条」在此之前
        # 是量不出来的——`out.raw` 全仓没有一处读它，改动的收益只能凭感觉。
        from bll.formats.convert_log import record

        sections = _rule_sections(layout_key, drawing=from_drawing)
        said_rows = f"逐片明细 {len(facts.rows)} 行由程序直接从 Excel 读" if facts.has_rows else ""
        record(layout_key=layout_key, model=_text_model(),
               prompt_chars=len(head), source_chars=len(content.text),
               reply_chars=len(json.dumps(obj, ensure_ascii=False)) if obj else 0,
               obj=obj, sections=sections, verify=checked,
               note="；".join(x for x in (why_no_rules, said_rows) if x),
               pages=knowledge.included, omitted=knowledge.omitted)
        from bll.knowledge.knowledge_log import record as record_knowledge

        record_knowledge(feature="format", included=knowledge.included,
                         omitted=knowledge.omitted, chars=knowledge.chars,
                         budget=knowledge.budget, legacy=[f"rules:{s}" for s in sections],
                         note=knowledge.note, probe_hits=knowledge.probe_hits)
    if facts.has_rows and isinstance(obj, dict):
        # **跑在落地前核对之后**：那道闸门只查模型交回的东西；程序读的是原件原样，
        # 不该被当成模型的数去回查（误清一格比漏拦更糟）
        _use_program_rows(out, obj, facts)
    _build(out, obj, layout_key, blank_keys,
           needs_pickup=layout.ok and template_has(layout, "pickup_ship"), facts=facts)
    if not out.rows_from and out.data.get("items"):
        out.rows_from = "model"
    return out


def _use_program_rows(out: FormResult, obj: dict, facts) -> None:
    """把程序从 Excel 料单读出的逐片行换进模型那份 JSON，玻璃配置按模型给的全称改写（有护栏）。"""
    from bll.formats.sheet_facts import apply_config_names

    rows = [dict(r) for r in facts.rows]
    renamed, rejected = apply_config_names(rows, obj.get("configs"))
    obj["items"] = rows
    out.rows_from = "program"
    said = (f"逐片明细 {len(rows)} 行是程序直接从 Excel 料单读的（{'、'.join(facts.row_files)}），"
            "一行不删、一行不改，没经过模型")
    if renamed:
        said += f"；玻璃配置按格式规矩改写了 {renamed} 种写法"
    out.flags.append(said)
    out.flags.extend(rejected)
    out.flags.extend(n for n in facts.notes if n not in out.flags)
    if facts.money:
        # 合同原件上的附加计费（粘附框按米、切边按个）也由程序读——它们是合计的一部分
        obj["extras"] = [dict(e) for e in facts.extras]


def _build(out: FormResult, obj: dict, layout_key: str,
           blank_keys: list[str] | None = None, *, needs_pickup: bool = True,
           facts=None) -> None:
    items = []
    for raw in (obj.get("items") or []):
        if not isinstance(raw, dict):
            continue
        items.append({
            "product_config": _s(raw.get("product_config")),
            "glass_no": _s(raw.get("glass_no")),
            "height_mm": _num(raw.get("height_mm")),
            "width_mm": _num(raw.get("width_mm")),
            "qty": _num(raw.get("qty")),
            "area_m2": _num(raw.get("area_m2")),
            "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
        })
    extras = []
    for raw in (obj.get("extras") or []):
        if not isinstance(raw, dict):
            continue
        extras.append({
            "name": _s(raw.get("name")), "qty": _num(raw.get("qty")),
            "unit": _s(raw.get("unit")), "unit_price": _num(raw.get("unit_price")),
            "amount": _num(raw.get("amount")),
        })
    if not items:
        # **照样往下走，出一份表体空着的单据**（2026-09-18 用户「转格式的时候信息不全
        # 也需要能出一张填了一点但是没填完的表，不要直接不出了」）。在此之前这里直接
        # return，于是抬头、合同号、加工要求这些**模型已经抄回来的东西一并作废**，
        # 人手里什么都没有。空着的格子仍然空着——这里一个数都不补（铁律 3 禁的是编数，
        # 不是少填）。
        # 2026-09-28 铁律 12：只说结果与原因，「要一张通用的表，把「导出格式」改成…再转一次」删了
        out.flags.append("没从原文里读出逐片明细，这份单据的表体是空的"
                         "（可能它本来就不是一份带明细的单据）。")

    mode = _delivery_mode(_s(obj.get("delivery_mode")))
    data: dict = {
        "customer": _s(obj.get("customer")),
        "contract_no": _s(obj.get("contract_no")),
        "project_name": _s(obj.get("project_name")),
        "order_date": _date(obj.get("order_date")),
        "delivery_date": _date(obj.get("delivery_date")),
        "items": items,
        "contract_extras": extras,
        "requirements": _s(obj.get("requirements")),
    }
    if not data["delivery_date"]:
        # 中空玻璃、原件又没写交期：按厂里的缺省天数补，**并且说出来**
        when, said = _lead_delivery(data["order_date"], items)
        if when:
            data["delivery_date"] = when
            out.flags.append(said)
    if layout_key in _WORDING_LAYOUTS:
        data["requirements"] = _apply_wording(data["requirements"], mode)
    if facts is not None and facts.has_rows and facts.money:
        # 合同原件上的钱加得平（`sheet_facts._take_money`）：合计、定金取原件，不拿逐片重算
        _totals_from_contract(out, data, items, facts)
        if any(it.get("amount") is None for it in items):
            # 逐片没有金额（客户料单本来就不写）：合同那一张照合同原件的价档摆，
            # 逐片挂到明细那一张（`exports_piece_sheet.build_summary_rows`）
            data["contract_items"] = [dict(t) for t in facts.tiers]
    else:
        _totals(out, data, obj, items, extras)

    values = {
        "customer": data["customer"],
        "contract_no": data["contract_no"],
        "order_date": data["order_date"],
        "delivery_date": data["delivery_date"],
        "requirements": data["requirements"],
    }
    for key in ("customer_address", "customer_rep", "customer_tel",
                "customer_bank", "customer_bank_account", "customer_tax_no"):
        values[key] = _s(obj.get(key))
    # **空白原版上有几个空就收几个**（2026-09-16）：模板里新加一格、或者这一种单据本来就有
    # 我们没写进代码的格子（订单的「业务经理 / 制单人」就是），照样接得住——
    # 日期那两格仍走 `_date`（切掉模型顺手抄回来的那段表上印好的说明）。
    for key in blank_keys or ():
        if key in values:
            continue
        values[key] = _date(obj.get(key)) if key.endswith("_date") else _s(obj.get(key))
    if mode:
        values["delivery_mode"] = mode
    elif needs_pickup:
        # **这份单据上真有那两个框才说**：对账单上压根没有提货方式，照说一句
        # 「两个框都空着」是对着一份没有那两个框的单据说瞎话（铁律 6）
        # 铁律 12：只说结果（两个框都空着）与原因，「签之前手工勾一个」删了
        out.flags.append("提货方式认不出来（原文写的不是「代办运输」也不是「自提」），"
                         "合同上两个框都空着")

    out.data, out.values, out.ok = data, values, True
    texts = [t for t in (obj.get("texts") or []) if isinstance(t, dict) and t.get("body")]
    said = _s(obj.get("note"))
    bits = [f"qwen 读出 {len(items)} 行明细"]
    if extras:
        bits.append(f"{len(extras)} 行附加计费")
    if data["requirements"]:
        bits.append(f"加工要求 {len(data['requirements'].splitlines())} 条")
    if texts:
        bits.append(f"另有 {len(texts)} 段文字（付款方式 / 备注这类）随产物附出")
        out.flags.extend(f"{_s(t.get('title')) or '一段文字'}：{_s(t.get('body'))[:60]}" for t in texts[:5])
    if said:
        bits.append(f"模型说明：{said}")
    out.note = "。".join(bits)


#: 逐片面积加起来与合同上的合计面积之间允许的差（㎡）。合同是按价档先把面积留两位再加的，
#: 8 个档最多差 0.04；少一片玻璃至少差零点几平方米，这个数挡得住漏行
_AREA_TOL_M2 = 0.1


def _totals_from_contract(out: FormResult, data: dict, items: list, facts) -> None:
    """合计 / 定金 / 余款取**合同原件**（程序读的、价档加附加计费正好等于合计）。

    2026-09-28 由来：冠鲁那一单按价档签的合同写着 622384.45，料单逐行按单价算只到 619914.57
    ——差的是按米 / 按个的附加计费，外加合同把每档面积先留两位再乘价。拿逐片重算哪怕差一分，
    也是改了客户签过字的合同（同 `exports_order.contract_price_items` 的口径）。
    数量照逐片加（原件上的数）；面积印合同上的那个，逐片加出来差得多就说出来（多半是漏行或多行）。
    """
    money = facts.money
    qtys = [it.get("qty") for it in items]
    data["total_qty"] = (int(round(sum(qtys))) if qtys and all(q is not None for q in qtys)
                         else None)
    areas = [it.get("area_m2") for it in items]
    got_area = sum(areas) if areas and all(a is not None for a in areas) else None
    stated_area = money.get("total_area")
    if stated_area is not None and got_area is not None \
            and abs(stated_area - got_area) > _AREA_TOL_M2:
        out.flags.append(f"料单逐片面积加起来是 {_fmt(round(got_area, 4))}，合同上写的合计面积是 "
                         f"{_fmt(stated_area)}，差 {_fmt(round(abs(got_area - stated_area), 4))} ㎡"
                         "（明细可能漏行或多行）——单据上印的是合同原件那个数")
    data["total_area"] = (stated_area if stated_area is not None
                          else (round(got_area, 4) if got_area is not None else None))
    total = money["total_amount"]
    data["total_amount"] = total
    deposit = money.get("deposit")
    if deposit is None:
        data["deposit"] = data["balance"] = None
        out.flags.append("合同原件上没读出预付定金，定金与应结算货款两格空着")
    else:
        balance = round(total - float(deposit), 2)
        stated = money.get("balance_due")
        if stated is not None and abs(float(stated) - balance) > 0.005:
            out.flags.append(f"应结算货款对不上：合同原件写的是 {_fmt(stated)}，合计 {_fmt(total)} "
                             f"减去定金 {_fmt(deposit)} 是 {_fmt(balance)}"
                             "——单据上写的是算出来的那个")
        data["deposit"], data["balance"] = float(deposit), balance
    n_extra = len(facts.extras)
    out.flags.append(f"合计金额与预付定金取自合同原件「{facts.contract_file}」："
                     f"{len(facts.tiers)} 个价档" + (f"加 {n_extra} 项附加计费" if n_extra else "")
                     + f"正好加出合同上的合计 {_fmt(total)}，没有拿料单重算")


def _totals(out: FormResult, data: dict, obj: dict, items: list, extras: list) -> None:
    """合计**不采信模型**：拿明细自己加一遍，对不上就两个都不采用并说清差多少。

    铁律 2（数字不由 LLM 静默落地）+ 铁律 3（算不出就空着，绝不写 0）。

    **这里的话只说「原文那个数核没核出来」，不说「产物上那一格空不空」**
    （2026-09-18 真跑两份并一张对账单时看到的）：这一层不知道下游是哪种版式。
    合同 / 订单那两条确实会把格子留空，而对账单的合计是渲染那边按最低计费面积**自己算的**
    ——照旧说「这一格空着」，就会出现「提示说合计算不出来，而单据上合计印着 590584.14」
    这种自相矛盾。产物上哪一格空着，由渲染那边自己报（它们本来就报）。
    """
    for key, src_key, zh in (("total_qty", "total_qty", "数量"),
                             ("total_area", "total_area", "面积"),
                             ("total_amount", "total_amount", "金额")):
        field_name = {"total_qty": "qty", "total_area": "area_m2", "total_amount": "amount"}[key]
        parts = [it.get(field_name) for it in items]
        if key == "total_amount":
            parts += [e.get("amount") for e in extras]
        if not parts:
            # 一行明细都没有：说「有行没读出」是假的，本来就没有行（2026-09-18）
            data[key] = None
            continue
        if any(p is None for p in parts):
            data[key] = None
            out.flags.append(f"有行没读出{zh}：原文的合计{zh}核不出来，这一次不采用它")
            continue
        got = sum(parts)
        said = _num(obj.get(src_key))
        if said is not None and abs(said - got) > max(0.01, abs(said) * 0.001):
            data[key] = None
            out.flags.append(f"合计{zh}对不上：原文写的是 {_fmt(said)}，"
                             f"逐行加出来是 {_fmt(got)}"
                             "——两个都没采用")
        else:
            data[key] = round(got, 4) if key != "total_qty" else int(round(got))

    # 定金与余款：**这两格是客户照着付款的数，不能原样采信模型**
    # （2026-09-16 对抗式复核查出的洞：它们此前是 ai_form 里唯一不与合计对账的钱。
    #  真实合同上「预付定金: 0.00  提(送)货前应结算货款： 93395.15」并排写在一行，
    #  串格是最常见的一种读错；串了之后合同纸面上「合计 93395.15 / 定金 19000 /
    #  应结算 93395.15」当着客户的面加不平，而 flags 一个字都不说。
    #  库里那条路（exports_order.collect_order_sheet）恒 balance = 合计 − 定金，永远自洽。）
    deposit, balance = _num(obj.get("deposit")), _num(obj.get("balance"))
    total = data.get("total_amount")
    if total is None:
        # 合计都没写上去，这两个钱更不能单独印——合计空着而余款印着，
        # 比两格都空更容易被当成真数（铁律 3）
        if deposit is not None or balance is not None:
            out.flags.append("原文的合计金额没核出来，预付定金与应结算货款也一并不采用"
                             "——只采用其中一个更容易被当成对过的数")
        data["deposit"] = data["balance"] = None
        return
    if deposit is None:
        if balance is not None:
            out.flags.append("只读出应结算货款、没读出预付定金，两个都没往单据上写"
                             "——缺一个就对不了账")
        data["deposit"] = data["balance"] = None
        return
    got = round(total - deposit, 2)
    if balance is not None and abs(balance - got) > max(0.01, abs(balance) * 0.001):
        out.flags.append(f"应结算货款对不上：原文写的是 {_fmt(balance)}，"
                         f"合计 {_fmt(total)} 减去定金 {_fmt(deposit)} 是 {_fmt(got)}"
                         "——单据上写的是算出来的那个")
    data["deposit"], data["balance"] = deposit, got


def _delivery_mode(text: str) -> str:
    """模型回的提货方式 → `build_values` 认的那三个词。翻不出返回空串，**绝不猜**。

    2026-09-08 那条教训：合同上真有「代办运输」这种写法，静默当成自提，
    会把运输责任印错——正式合同上印错运输责任比空着严重得多。
    翻不出时 `build_values` 自己会把两个勾都留空并报缺项，这里只管别乱翻。
    """
    if not text:
        return ""
    from bll.exports_contract import _DELIVERY_MODES  # noqa: PLC2701 - 同仓，共用同一张表

    if text in _DELIVERY_MODES:
        return text
    # 合同 xls 上印的是「代办运输 / 自提」，而 _DELIVERY_MODES 是大合同那套词
    if "代办" in text or "送货" in text or "运输" in text:
        return "乙方送货"          # = 代办运输，build_values 会在「代办运输」上打勾
    if "自提" in text or "自取" in text:
        return "甲方自提"
    return ""


def _fmt(value) -> str:
    """把数印成人话。**别用 `f"{v:g}"`**——那是 6 位有效数字：99999.99 会印成「100000」、
    122 万会印成「1.23457e+06」（CLAUDE.md 2026-09-15 记过同一个坑）。
    小数最多留三位，整数不拖 `.0`。
    """
    if value is None:
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num == int(num) and abs(num) < 1e15:
        return str(int(num))
    return f"{num:.3f}".rstrip("0").rstrip(".")


def _s(value) -> str:
    """模型回的一格 → 干净字符串。**占位话当成没有**（铁律 3）。

    2026-09-23：词表与 `ai_convert._s` 收成一份（`ai_convert.PLACEHOLDERS`）。
    在此之前这里只剥 none/null/n/a，而这条路是往**要签字盖章的单据**上写字的那一条——
    实跑 `_build({"customer": "未提供", "contract_no": "无"})`，那两句占位话原样进了 values，
    `any_export._plan_asks` 看见非空就判「填过了」，缺漏确认窗不问、提示条不说，
    于是「需方：未提供」印上合同。两处各写一份判据，弱的那份在最要命的路上。
    """
    if value is None:
        return ""
    text = str(value).strip()
    return "" if is_placeholder(text) else text


def _date(value) -> str:
    """日期那两格：只留日期本身，把后面括号里的说明切掉。

    2026-09-16 实跑看到的：模板上「交货时间:」后面**本来就印着**
    「（自收到定金之日起）(说明：卸货过程中…)」，而模型把这一串也当成日期的一部分抄了回来，
    于是正式合同上那句话印了两遍。切的是模型多抄的那一份，模板自己那份一个字没动。
    """
    text = _s(value)
    for mark in ("（", "("):
        i = text.find(mark)
        if i > 0:
            text = text[:i]
    # 写法归一（2026-09-18）：原件写「2026.09.16」，厂里三种单据上都写「2026 年 09月 16日」。
    # 提示词里也说了这一条，这里再兜一道——模型偶尔会照抄原件那种写法。
    return _norm_date(text.strip())


def _ask(prompt: str, *, cfg: dict | None, progress,
         pdf: tuple[str, bytes] | None = None, should_stop=None) -> tuple[dict, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去让平台自己 OCR
    （走 text 段——vision 段实测拒收 PDF）。"""
    from bll.ai.llm_client import LlmError, attach_pdf, chat, extract_json_object

    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    messages = [{"role": "user", "content": prompt}]
    if pdf is not None:
        messages = attach_pdf(messages, pdf[0], pdf[1])
    try:
        result = chat(messages, cfg=cfg, json_mode=True,
                      temperature=0.0, stream_cb=_cb, model=_text_model(),
                      thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return {}, str(exc)
    if result.stopped:
        return {}, "已停下来了，这一次没有出文件。"
    if result.truncated:
        # **被平台按长度截断 ≠ 模型没按格式回答**（2026-09-23）：半截 JSON 解不出来，
        # 原先一律打「请再试一次」，而重试不可能好转——同一份原件在同一处断。
        print(f"[ai_form] 输出被截断: {len(result.content)} 字", file=sys.stderr, flush=True)
        return {}, result.truncated_note
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_form] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return {}, "模型这次没有按格式回答。"          # 铁律 12：不接「请再试一次」
    return obj, ""
