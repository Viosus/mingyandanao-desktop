"""填完一份要签字盖章的单据之后：AI 逐条复查规则 → 没守住的让填表的模型改 → 改完再查一遍。

2026-09-30 用户两问：「怎么查验 qwen 是否漏读？用户怎么知道？」「既然能查出 qwen 漏了什么规则，
为什么不查出之后直接让他补上呢？」拍板「复查默认按照你推荐的来」= 合同 / 订单 / 对账单默认开，
其余默认关。

为什么要这一步（同日真 qwen 量过，脚本与结果在会话临时目录，没进仓库）：
- 一份结果故意埋 5 处违规（日期写法、项目名称写进加工要求、编号跳号、配置写简称、编造代办运输），
  qwen3.8-max 与 qwen3.8-flash 各复查 6 遍，**60 处全部点名**；
- 没埋违规的真转换里，max 三遍都抓到一处**真漏**：金昌达合同原件加工要求第一行「客户提供已切磨
  打孔好的原片和胶片；破损自负」，转出来的合同里没有——那是一条免责条款，逐格回查
  （`form_check`）对「漏抄」的覆盖率是结构性的零，这一步是唯一抓得到它的地方；
- **复查必须看到同一份原件**：第一轮没把扫描件交给它，max 就把干净的结果冤枉成「需方是编的」。

四条别退回去的：
1. **复查的结论是 AI 看出来的，不是程序判的**（铁律 1）。它说没守住要给出引文与键名；
   引文逐字回查，找不到的照样摆给人看并点明「引文找不到」。
2. **收不收一处改动，看改出来的结果，不看复查说得对不对**（`accept_change`）。同日第二遍真跑：
   复查把「国产1.52SGP」的「国产」当成供应商品牌，填表的模型照做删了——原件上的口径被改掉，
   而复查的引文是逐字找得到的。所以只收程序核得了的：补回原件里逐字有的句子、调不编号那几句的
   顺序、删掉原件里没有的句子、清空、一格改成原件里写的值；删改原件里有的内容、打乱编号条目的
   先后、改出原件里没有的话，一律不收，留给确认窗让人定。扫描件整份直发时手里没有原文，除了清空
   一处都不收。只看复查点名的键；合计 / 定金 / 余款永远不取（程序自己算，铁律 2）；逐片明细只许
   动文字格，尺寸数量单价金额一格不动（`form_check` 逐格回原文查）；由程序从 Excel 读的明细整片不碰。
   不上单据的键（note / texts / supplier）不交给复查、也不收改动。
3. **改完再查一遍**；还没守住的记在 `left` 里（回执按规则数账，`bll/knowledge/rule_stats.py`），程序不替人改。
4. **复查没跑成记在 `error` 里**（模型没配 / 回的不是 JSON / 被截断），「没查」和「查了没问题」在回执里分得出来。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字，比如……"复查多处没守住"，这些提醒文字系统性的全删」
——复查照跑、改法照收，**界面上与产物里一句都不说**：进度（「AI 正在逐条复查…」）、结果（`summary_lines`）、
确认窗上那几处（`open_items`）、`ReviewResult.flags` 整个删了；跑没跑成、查出哪几条只进回执。

参数在 `config/formats.yaml` 的 `review` 段，代码层同样一份缺省（`DEFAULTS`）——升级上来的机器
读不到新增的配置段，这个坑本仓踩过多次。
"""

from __future__ import annotations

import copy
import json
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

#: 代码层缺省。layouts = 复查默认开的版式（要签字盖章的那几种）
DEFAULTS: dict = {
    "layouts": ["contract", "contract_flat", "order", "statement", "statement_plain", "big_contract"],
    "model": "",          # 复查用哪个模型；空 = llm.yaml 的 text 段（强模型）
    "thinking": False,
    "fix": True,          # 查出没守住的，让填表的模型改一次
    "recheck": True,      # 改完再查一遍
    # 交给复查的原文最多多少字（填表那一步看到多少，这里就给多少）。2026-10-06 由 30000 改 60000：
    # 填表那一步（content 的 text.max_chars）缺省是 60000，原先这里只给一半——长单据复查看不全，
    # 而临时信息排在最后、正好被截掉，复查于是把按临时信息填的格判成「没守住」
    "source_chars": 60000,
}

#: 程序自己算 / 自己定的格子：复查让改也不取模型改的值
LOCKED_KEYS = frozenset({"total_qty", "total_area", "total_amount", "deposit", "balance"})
#: 逐片明细里允许按复查改的格子（文字），尺寸数量单价金额一格不动
ITEM_TEXT_KEYS = ("product_config", "glass_no")
#: **不印在单据上的键不交给复查**（2026-09-30 真跑：金昌达那份复查挑了 note「把供方抄进了模型说明」、
#: texts「把备注条款抄了进来」、supplier——三处都不上单据，供方与条款是模板上印好的。挑这些只会
#: 让改的那一步白改、让确认窗上多出几条人看了也没法处理的「没守住」）
HIDDEN_KEYS = frozenset({"note", "texts", "supplier"})


def review_view(obj: dict) -> dict:
    """交给复查看的那一份：去掉不上单据的键。"""
    return {k: v for k, v in (obj or {}).items() if k not in HIDDEN_KEYS}

VERDICT_BAD = "没守住"


@dataclass
class Breach:
    """一处没守住。`rule` 是规则标题；`field` 是复查点名的键（可能为空）。"""

    rule: str
    field: str = ""
    evidence: str = ""
    why: str = ""
    #: 引文在结果或原文里逐字找得到。找不到的只报、不改
    grounded: bool = True


@dataclass
class ReviewResult:
    ran: bool = False                 # 复查真的跑完了（至少第一遍）
    rules: int = 0                    # 这一次交给它查了几条规则
    model: str = ""
    found: list[Breach] = field(default_factory=list)     # 第一遍查出的
    changed: list[str] = field(default_factory=list)      # 收下了哪几处改动（带一句怎么改的）
    refused: list[str] = field(default_factory=list)      # 模型改了、程序没收的（带原因）
    left: list[Breach] = field(default_factory=list)      # 改完（或不改）之后还剩的
    rechecked: bool = False
    seconds: float = 0.0
    error: str = ""


def settings(cfg: dict | None = None) -> dict:
    """现在生效的一份（`formats.yaml` 的 review 段逐项覆盖缺省）。"""
    if cfg is None:
        try:
            from bll.formats.content import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省走
            cfg = {}
    got = (cfg or {}).get("review") if isinstance(cfg, dict) else None
    out = copy.deepcopy(DEFAULTS)
    if isinstance(got, dict):
        for key, value in got.items():
            if value is not None:
                out[key] = value
    return out


def enabled_for(layout_key: str, cfg: dict | None = None) -> bool:
    from bll.knowledge.model import layout_listed

    return layout_listed(layout_key, settings(cfg).get("layouts") or [])


def _fold(text) -> str:
    """比对引文用：NFKC + 去空白。模型摘引文时常把全角半角、空格换掉。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


# ---------------------------------------------------------------- 问法

_REVIEW_HEAD = """你是复查员。另一个 AI 刚把原始单据填成了厂里的《{kind}》，交回了一份 JSON。
下面给你：它当时必须遵守的规则（R1、R2……）{extra}、原始单据、它交回的 JSON。
请逐条检查每一条规则在这份 JSON 上守住没有：
- 守住：JSON 里和这条规则有关的地方都照规则写了；
- 没守住：JSON 里有地方违反了这条规则（包括规则要求写进去、而 JSON 里漏掉了的内容）。必须给出：
  field：出问题的那个键，如 requirements、customer、order_date、items[0].product_config；
  evidence：原样摘一小段证据——是写错了就摘 JSON 里写错的那一处，是漏掉了就摘原始单据里被漏掉的那一句，不要改写；
  why：一句话说清违反了规则里的哪一句、应该怎样；
- 不适用：这份单据里根本没有这条规则管的情况。
要求：只凭给你的东西判断，不要猜；拿不准就判「不适用」；每一条规则都要回，一条不漏。
JSON 里没有的键就是这张单据上没有那一格（比如对账单上没有订货时间、交货时间）：管那一格的规则判「不适用」，别要它加进去。
只输出一个 JSON 对象：{{"checks": [{{"rule": "R1", "verdict": "守住|没守住|不适用", "field": "", "evidence": "", "why": ""}}]}}
"""

_PROGRAM_ROWS_NOTE = ("（逐片明细 items 是程序直接从 Excel 料单读的，不归填表的 AI 管，"
                      "items 里的尺寸、数量、编号不用查）")

_FIX_HEAD = """复查员逐条核对了你刚交回的那份 JSON，指出下面几处没守住规则：
{items}
请只改这几处，别的键和值一个字都不要动；原文里没有提供信息的仍然填 null，钱和面积不要自己算。
改完输出完整的那一个 JSON 对象（和刚才同样的结构），不要写别的话。"""


#: 复查提示词里那一节「程序定的先后」的标题（2026-10-06）
PRECEDENCE_HEAD = ("【程序定的先后（填表的 AI 也是照这几条填的；按这几条填的不算没守住，"
                   "也不要让它改回去）】")


def build_review_prompt(kind_zh: str, rules, *, source_text: str, obj: dict,
                        knowledge_text: str = "", rows_by_program: bool = False,
                        scanned: bool = False, precedence: str = "") -> str:
    """`precedence`（2026-10-06）：程序给填表那一步定的先后（以临时信息为准、以料单为准、图纸那几条），
    `conversion_context.ConversionContext.precedence_lines()` 同源渲染。原先复查只看得到规则库的条目，
    把按临时信息填的格判成「没守住」、改那一步再改回原件。空串时提示词与以前逐字节相同。"""
    extra = "、公司知识（填表的 AI 也看到了）" if knowledge_text.strip() else ""
    parts = [_REVIEW_HEAD.format(kind=kind_zh, extra=extra), "【规则】"]
    for i, page in enumerate(rules, start=1):
        parts.append(f"R{i}【{page.title}】\n{str(page.body or '').strip()}")
    if str(precedence or "").strip():
        parts.append(PRECEDENCE_HEAD + "\n" + str(precedence).strip())
    if knowledge_text.strip():
        parts.append("【公司知识】\n" + knowledge_text.strip())
    if scanned:
        parts.append("【原始单据】是附在最前面的那份 PDF（扫描件），请直接看它。")
    else:
        parts.append("【原始单据】\n" + source_text)
    parts.append("【它交回的 JSON】" + (_PROGRAM_ROWS_NOTE if rows_by_program else "") + "\n"
                 + json.dumps(obj, ensure_ascii=False, indent=1))
    return "\n\n".join(parts)


def parse_review(obj: dict | None, rules, *, haystacks: tuple[str, ...]) -> tuple[list[Breach], int]:
    """复查交回的 JSON → (没守住的, 回了几条)。规则编号对不上的整条丢掉（编号是程序发的）。

    引文逐字回查（NFKC + 去空白）：结果 JSON 或原文里找得到才算有依据；找不到的标 `grounded=False`
    ——照样报给人看，但不照它改（铁律 1：AI 的结论要有程序能核的依据才落地）。
    """
    if not isinstance(obj, dict):
        return [], 0
    folded = [_fold(h) for h in haystacks if h]
    out: list[Breach] = []
    seen: set[str] = set()
    for item in obj.get("checks") or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("rule") or "").strip().upper()
        if not (code.startswith("R") and code[1:].isdigit() and 1 <= int(code[1:]) <= len(rules)):
            continue
        seen.add(code)
        if str(item.get("verdict") or "").strip() != VERDICT_BAD:
            continue
        page = rules[int(code[1:]) - 1]
        evidence = str(item.get("evidence") or "").strip().strip("「」\"'")
        ev = _fold(evidence)
        grounded = bool(ev) and any(ev in h for h in folded)
        out.append(Breach(rule=page.title, field=str(item.get("field") or "").strip(),
                          evidence=evidence, why=str(item.get("why") or "").strip(),
                          grounded=grounded))
    return out, len(seen)


_FIELD_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\[\s*(\d+)\s*\]\s*(?:\.\s*([A-Za-z_]+))?)?")


def _targets(breaches: list[Breach]) -> tuple[set[str], dict[int | None, set[str]]]:
    """被点名的键：(顶层键, {逐片行号或 None: 那一行的哪几格})。"""
    top: set[str] = set()
    items: dict[int | None, set[str]] = {}
    for b in breaches:
        for piece in re.split(r"[、,，;；\s]+", b.field or ""):
            got = _FIELD_RE.match(piece)
            if not got:
                continue
            key, idx, sub = got.group(1), got.group(2), got.group(3)
            if key == "items":
                cell = sub or ""
                items.setdefault(int(idx) if idx is not None else None, set()).add(cell)
            else:
                top.add(key)
    return top, items


def _top(field_text: str) -> str:
    got = _FIELD_RE.match(str(field_text or ""))
    return got.group(1) if got else ""


#: 条目前面的序号（「1、」「2.」「三、」）。判「内容变没变」时剥掉——补回一条之后后面几条顺延改号是正当的
_NO_RE = re.compile(r"^(?:\d{1,2}|[一二三四五六七八九十]{1,3})[、.．)）]")


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value in ([], {})


def _lines(text) -> list[str]:
    out = []
    for raw in str(text or "").splitlines():
        line = _NO_RE.sub("", _fold(raw))
        if line:
            out.append(line)
    return out


def _numbered(text) -> list[str]:
    """编过号的那几条（去掉序号之后的内容），按出现的先后。"""
    out = []
    for raw in str(text or "").splitlines():
        line = _fold(raw)
        if _NO_RE.match(line):
            out.append(_NO_RE.sub("", line))
    return out


#: 加工要求里「〈包装〉，〈提货〉。」那一行用的固定说法（2026-10-16 比对组第二轮）：这一行是厂里规则规定的写法
#: （「裸片，送至天津。」），原件上本来就不会逐字有——原件写的是「含运送至天津」。复查照规则把漏掉的这一行补回来，
#: 原先一律当「原件里找不到」不收，规则要求每一份都写的那一行就这么丢了（真跑三遍里一遍）
#: 每个固定说法要原件里有哪几个字撑着才收（「裸片」是规则里「原件没写包装」时的写法，不要求原件有）
_PACK_WORDS = {"裸片": (), "木箱": ("木箱",), "标准木箱": ("木箱",), "铁架": ("铁架",), "珍珠棉": ("珍珠棉",),
               "纸箱": ("纸箱",), "自提": ("自提", "出厂", "自取"), "送货": ("送", "运"), "工厂装柜": ("装柜",),
               "回厂": ("回厂",), "送至客户工厂": ("回厂",)}
_SHIP_TO = re.compile(r"^(?:与前面订单一起)?送至(.+)$")
_FILM_PIECE = re.compile(r"^(?:双面|单面|室内面|室外面)?贴膜$")


def _pack_piece_need(piece: str, src: str = ""):
    """写法整理定型的那两种（2026-10-26）：「〈箱〉包装」要原件说了那种箱子（只说箱子、没说材质的算木箱，
    `wording_pass.box_kinds_of`），「双面贴膜」这类要原件提到贴膜或保护膜。认得出又有依据回 ()，认得出没依据回
    那几个词（照旧核不过），不是这两种回 None。"""
    if _FILM_PIECE.match(piece):
        return ("贴膜", "保护膜")
    if piece.endswith("包装") and len(piece) > 2:
        from bll.formats.wording_pass import box_kinds_of, box_words

        kind = piece[:-2]
        if kind in box_kinds_of(src):
            return ()
        words = box_words().get(kind)
        if words:
            return tuple(words)
    return None


def _pack_line_ok(line: str, src: str) -> bool:
    """补回来的这一行是不是只用了包装、提货的固定说法（原件里有撑着它的字）加原件里有的地点——每一截都得对得上。"""
    pieces = [x for x in re.split(r"[，,、。；;+]", str(line or "")) if x]
    if not pieces:
        return False
    for piece in pieces:
        if piece in src:
            continue
        need = _PACK_WORDS[piece] if piece in _PACK_WORDS else _pack_piece_need(piece, src)
        if need is not None and (not need or any(w in src for w in need)):
            continue
        got = _SHIP_TO.match(piece)
        if got and len(got.group(1)) >= 2 and got.group(1) in src:
            continue
        return False
    return True


def accept_change(old, new, source: str) -> tuple[bool, str]:
    """**程序核得了的改法才收**（2026-09-30 真跑逼出来的）。返回 (收不收, 一句话)。

    同一天第二遍真跑：复查把「国产1.52SGP」里的「国产」当成供应商品牌，填表的模型照做删掉了——
    原件上的加工口径被改了，而复查给的引文是逐字找得到的（「国产1.52SGP」就在原件里）。
    所以不能拿「复查有没有依据」当闸门，要看**改出来的结果**：
    - 清空 → 收（空着的格子出单前确认窗会问人，铁律 3）；
    - 多行文字（加工要求）→ 只收「补回原件里逐字有的句子 / 调顺序 / 删掉原件里没有的句子」，
      删掉或改写原件里有的句子一律不收；包装与提货那一行只用了固定说法加原件里有的地点的也收（`_pack_line_ok`）；
    - 一格一值 → 改成的值在原件里逐字找得到才收；
    - 别的形态（列表、对象）不收。
    """
    if _empty(new):
        return True, "清空了"
    if isinstance(new, (int, float)) and not isinstance(new, bool):
        new = str(new)
    if not isinstance(new, str) or (old is not None and not isinstance(old, (str, int, float))):
        return False, "这一格的形态程序核不了"
    src = _fold(source)
    if not src:
        return False, "没有原文可以对照"
    if "\n" in new or "\n" in str(old or ""):
        old_l, new_l = _lines(old), _lines(new)
        removed = [x for x in old_l if x not in new_l]
        added = [x for x in new_l if x not in old_l]
        cut = [x for x in removed if x in src]
        if cut:
            return False, "改法会删掉或改写原件里有的内容"
        # 编号条目之间的先后不许打乱（同日冠鲁那份真跑：让它把一句说明挪到编号条目后面，
        # 它顺手把「磨边 / 彩釉 / 钢化 / 夹层 / 中空」重排成了别的顺序）。不编号的那几句可以挪
        old_n, new_n = _numbered(old), _numbered(new)
        common = [x for x in new_n if x in old_n]
        if common != [x for x in old_n if x in common]:
            return False, "改法打乱了原有编号条目的先后"
        alien = [x for x in added if x not in src and not _pack_line_ok(x, src)]
        if alien:
            return False, "改出来的话在原件里找不到"
        if added:
            return True, f"补回原件里的 {len(added)} 句"
        return True, "调了顺序" if not removed else f"删掉原件里没有的 {len(removed)} 句"
    if _fold(new) in src:
        return True, "改成了原件里写的"
    return False, "改成的值在原件里找不到"


#: 按临时信息填的格被要求改时说的那句（2026-10-06）
PROTECTED_SAID = "这一格是按临时信息填的，临时信息与原件冲突时以它为准，不改回"


def merge_fix(original: dict, fixed: dict, breaches: list[Breach], *, source_text: str = "",
              rows_by_program: bool = False, locked=(),
              protected=()) -> tuple[dict, list[str], list[str]]:
    """把填表模型改过的那份并回去：**只看被点名的键，且每一处都要过 `accept_change`**。

    `protected`（2026-10-06）：能证明是按临时信息填的那几格（顶层键名或 `items[行].键`，
    `ConversionContext.notes_cells`）。改它们一律不收并说清为什么——原件里逐字有那个旧值，
    `accept_change` 本身会放行「改回原件」，人这一次写下的更正就被抹掉了。
    返回 (并好的, 改了哪几格, 没收的那几格与原因)。"""
    if not isinstance(fixed, dict):
        return original, [], []
    out = copy.deepcopy(original)
    changed: list[str] = []
    refused: list[str] = []
    top, items = _targets(breaches)
    lock = set(LOCKED_KEYS) | set(HIDDEN_KEYS) | set(locked or ())
    guard = set(protected or ())

    def take(label: str, old, new, put) -> None:
        if new == old:
            return
        if label in guard:
            refused.append(f"{label}：{PROTECTED_SAID}")
            return
        ok, why = accept_change(old, new, source_text)
        if ok:
            put(copy.deepcopy(new))
            changed.append(f"{label}（{why}）")
        else:
            refused.append(f"{label}：{why}")

    for key in sorted(top):
        if key in lock or key == "items" or key not in fixed:
            continue
        take(key, original.get(key), fixed.get(key), lambda v, k=key: out.__setitem__(k, v))
    if items and not rows_by_program:
        old_rows = original.get("items") or []
        new_rows = fixed.get("items") or []
        # 行数变了就一格都不取：行对不上，按位置并就会把甲行的配置写到乙行头上
        if isinstance(old_rows, list) and isinstance(new_rows, list) and len(old_rows) == len(new_rows):
            for idx, cells in items.items():
                rows = range(len(old_rows)) if idx is None else [idx]
                wanted = [c for c in cells if c in ITEM_TEXT_KEYS] or (
                    list(ITEM_TEXT_KEYS) if "" in cells else [])
                swap_asked = bool({"height_mm", "width_mm", ""} & set(cells))
                if swap_asked and idx is not None and _all_swapped(old_rows, new_rows):
                    # 复查多半只点名第一行（「items[0].height_mm 填反了」），改的那一步把每一行都对调了：
                    # 只收点名那一行，表里就一半对调一半没调——每一行都正好对调时一起收
                    rows = range(len(old_rows))
                for r in rows:
                    if not (0 <= r < len(old_rows)) or not isinstance(new_rows[r], dict) \
                            or not isinstance(out["items"][r], dict):
                        continue
                    if swap_asked and _swapped(old_rows[r], new_rows[r]):
                        # 高宽对调（2026-10-16 比对组第二轮：复查指出「A×B=N块」前一个该填高度、JSON 填反了，改的那一步
                        # 也对调对了，而数字格不交给复查改，于是没收）。对调不出新数——两个数原样、只换了格——所以收
                        out["items"][r]["height_mm"], out["items"][r]["width_mm"] = \
                            new_rows[r].get("height_mm"), new_rows[r].get("width_mm")
                        changed.append(f"items[{r}] 高宽（对调）")
                    for cell in wanted:
                        take(f"items[{r}].{cell}", old_rows[r].get(cell), new_rows[r].get(cell),
                             lambda v, rr=r, cc=cell: out["items"][rr].__setitem__(cc, v))
        else:
            refused.append("items：改完行数变了，按位置对不上")
    _drop_cleared_project_line(original, out, changed)
    return out, changed, refused


def _swapped(old_row: dict, new_row: dict) -> bool:
    """这一行的高和宽是不是正好对调了（两格都有数、新高 = 旧宽、新宽 = 旧高、两个数不一样）。"""
    def num(v):
        try:
            return float(str(v).strip())
        except (TypeError, ValueError):
            return None
    oh, ow = num(old_row.get("height_mm")), num(old_row.get("width_mm"))
    nh, nw = num(new_row.get("height_mm")), num(new_row.get("width_mm"))
    if None in (oh, ow, nh, nw) or oh == ow:
        return False
    return nh == ow and nw == oh


def _all_swapped(old_rows: list, new_rows: list) -> bool:
    """每一行的高宽都正好对调了（高宽一样的那一行不算数、也不拦）。"""
    hit = False
    for old, new in zip(old_rows, new_rows):
        if not isinstance(old, dict) or not isinstance(new, dict):
            return False
        if _swapped(old, new):
            hit = True
        elif not (str(old.get("height_mm")) == str(new.get("height_mm"))
                  and str(old.get("width_mm")) == str(new.get("width_mm"))
                  and str(old.get("height_mm")) == str(old.get("width_mm"))):
            return False
    return hit


def _drop_cleared_project_line(original: dict, out: dict, changed: list[str]) -> None:
    """复查判定「这不是项目名」、项目名称那一格清空了：模型在加工要求里自己写的那一行「项目名称：X」一并拿掉
    （2026-10-16 比对组：委外单上括号里的品牌被当成项目名，复查清掉了 project_name，加工要求第一行的「项目名称：某品牌」
    还印着——那一行本来就该由程序按 project_name 摆，见 `exports_piece_sheet.build_requirements`）。只拿掉写的正是那个旧名字的行。"""
    old = _fold(original.get("project_name"))
    if not old or _fold(out.get("project_name")):
        return
    req = out.get("requirements")
    if not isinstance(req, str) or not req:
        return
    wanted = {_fold(f"项目名称：{original.get('project_name')}"), _fold(f"项目：{original.get('project_name')}")}
    kept = [line for line in req.splitlines() if _fold(line).rstrip("。；;") not in wanted]
    if len(kept) != len(req.splitlines()):
        out["requirements"] = "\n".join(kept)
        changed.append("requirements（项目名称清空了，加工要求里那一行「项目名称」一并拿掉）")


# ---------------------------------------------------------------- 跑

def _breach_line(b: Breach) -> str:
    """一处没守住说成一行，给「让填表的模型改」那一步用：说明与引文一个字不截
    （2026-10-06：原先截到 60 / 40 字，改的那一方只看得到半句问题）。
    2026-10-15 起界面上不再摆复查的结论，短的那种摘要随之删了。"""
    where = f"（{b.field}）" if b.field else ""
    ev = f"——引文「{b.evidence}」" if b.evidence else ""
    return f"【{b.rule}】{where}{b.why}{ev}"


def _fill_limit() -> int:
    """填表那一步给模型的原文上限（`content` 的 `text.max_chars`，缺省 60000）。读不到按 0（不抬）。"""
    try:
        from bll.formats.content import _cfg as _content_cfg

        return int((_content_cfg().get("text") or {}).get("max_chars", 60000))
    except Exception:  # noqa: BLE001 - 配置坏了就只按复查自己那一格
        return 0


def clip_keep_notes(text: str, limit: int) -> str:
    """原文超过上限时截文件那一段的尾巴，**临时信息那一段留着**（2026-10-06）。

    临时信息永远是最后一段（`content.read_contents`）；照原样截前 N 字，最先被截掉的正是它——
    而它是人这一次明确交代、冲突时以它为准的那一段。认不出临时信息时照原样截。"""
    text = str(text or "")
    if len(text) <= limit:
        return text
    import re

    from bll.formats.content import NOTES_NAME

    hits = list(re.finditer(rf"【第 \d+ 份 / 共 \d+ 份：{NOTES_NAME}】\n", text))
    if not hits:
        return text[:limit]
    tail = text[hits[-1].start():]
    if len(tail) + 2 >= limit:
        return tail[:limit]
    return text[:limit - len(tail) - 2].rstrip() + "\n\n" + tail


def _model_label(model: str, llm_cfg: dict | None) -> str:
    if model:
        return model
    try:
        from bll.ai.llm_client import load_llm_config

        cfg = llm_cfg if llm_cfg is not None else load_llm_config()
        return str(((cfg or {}).get("text") or {}).get("model") or "")
    except Exception:  # noqa: BLE001
        return ""


def _call(messages: list[dict], *, model: str, thinking, llm_cfg, chat_fn, should_stop):
    """问一次模型，回 (JSON 对象, 说给人听的原因)。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    ask = chat_fn or chat
    try:
        # 走流式（回调什么都不做）：非流式时 `request.timeout_s`（缺省 120 秒）管的是整次生成——2026-10-16 真千问跑
        # 「总结规则」，ALA 那一单（11 片弯钢夹胶中空、规则十几条）复查一次 114～117 秒，规则再长一点就 ReadTimeout、
        # 复查白跑还让人干等两分钟；流式时那 120 秒只管两段回传之间（同 09-16 看图那条）。`should_stop` 也只在流式时管用
        result = ask(messages, cfg=llm_cfg, temperature=0.0, model=model, thinking=thinking,
                     should_stop=should_stop, stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc)
    if getattr(result, "stopped", False):
        return None, "已停下来了"
    if getattr(result, "truncated", False):
        return None, getattr(result, "truncated_note", "") or "模型的回答被截断了"
    obj = extract_json_object(getattr(result, "content", "") or "")
    if not isinstance(obj, dict):
        print(f"[rule_review] 回的不是 JSON: {str(getattr(result, 'content', ''))[:300]!r}",
              file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答"
    return obj, ""


def _with_pdf(messages: list[dict], pdf) -> list[dict]:
    if pdf is None:
        return messages
    from bll.ai.llm_client import attach_pdf

    return attach_pdf(messages, pdf[0], pdf[1])


def run(obj: dict, rules, *, kind_zh: str, source_text: str, pdf=None,
        knowledge_text: str = "", rows_by_program: bool = False,
        fill_messages: list[dict] | None = None, fill_model: str = "", fill_thinking=None,
        locked=(), cfg: dict | None = None, llm_cfg: dict | None = None,
        chat_fn: Callable | None = None, should_stop=None,
        precedence: str = "", protected=()) -> tuple[dict, ReviewResult]:
    """查 → 改 → 再查。返回 (可能改过的 obj, 结果)。永不抛；没跑成记在 `error` 里（只进回执，不上屏）。

    `precedence` / `protected`（2026-10-06）：程序定的先后（交给复查看）与按临时信息填的那几格（改不回），
    都由 `conversion_context.ConversionContext` 给，见 `build_review_prompt` 与 `merge_fix`。

    `fill_messages`：填表那一次发出去的消息（user 一条，扫描件已挂好 PDF）。给了才能让它接着改；
    不给就只查不改。
    """
    conf = settings(cfg)
    res = ReviewResult(rules=len(rules or []))
    model = str(conf.get("model") or "").strip()
    res.model = _model_label(model, llm_cfg)
    thinking = conf.get("thinking")
    thinking = None if thinking is None else bool(thinking)
    if not rules:
        return obj, res
    started = time.perf_counter()
    try:
        limit = int(conf.get("source_chars") or DEFAULTS["source_chars"])
    except (TypeError, ValueError):
        limit = DEFAULTS["source_chars"]
    # **复查看到的不少于填表看到的**（2026-10-06）：升级上来的机器上，装机那天铺的 formats.yaml 里
    # 还写着老的 30000（覆盖安装不改它），光改缺省救不了那些机器
    limit = max(limit, _fill_limit())
    scanned = pdf is not None and not str(source_text or "").strip()
    # 给复查看的那一份按上限截（留住临时信息）；**核改法、核引文用不截的全文**——
    # 补回 / 改回的那句在上限之外时，原先会被判成「原件里找不到」而不收
    full_source = str(source_text or "")
    source = clip_keep_notes(full_source, limit)

    def review(current: dict) -> tuple[list[Breach] | None, str]:
        current = review_view(current)
        prompt = build_review_prompt(kind_zh, rules, source_text=source, obj=current,
                                     knowledge_text=knowledge_text,
                                     rows_by_program=rows_by_program, scanned=scanned,
                                     precedence=precedence)
        got, err = _call(_with_pdf([{"role": "user", "content": prompt}], pdf if scanned else None),
                         model=model, thinking=thinking, llm_cfg=llm_cfg, chat_fn=chat_fn,
                         should_stop=should_stop)
        if err:
            return None, err
        hay = (json.dumps(current, ensure_ascii=False), full_source)
        found, answered = parse_review(got, rules, haystacks=hay)
        if answered == 0:
            return None, "一条规则都没有回"
        return found, ""

    found, err = review(obj)
    if found is None:
        res.error = err
        res.seconds = round(time.perf_counter() - started, 1)
        return obj, res
    res.ran = True
    res.found = found
    current = obj
    # 引文找不到的也交给它改：收不收由 `accept_change` 看改出来的结果定，不看复查引得准不准
    fixable = [b for b in found if b.field]
    if fixable and conf.get("fix") and fill_messages:
        ask_fix = list(fill_messages) + [
            {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)},
            {"role": "user", "content": _FIX_HEAD.format(
                items="\n".join(f"{i + 1}. {_breach_line(b)}"
                                for i, b in enumerate(fixable)))}]
        fixed, _err = _call(ask_fix, model=fill_model, thinking=fill_thinking, llm_cfg=llm_cfg,
                           chat_fn=chat_fn, should_stop=should_stop)
        if fixed is not None:
            current, res.changed, res.refused = merge_fix(
                obj, fixed, fixable, source_text=full_source, rows_by_program=rows_by_program,
                locked=locked, protected=protected)
    left = found
    if res.changed and conf.get("recheck"):
        again, _err = review(current)
        if again is not None:
            res.rechecked = True
            left = again
    elif res.changed:
        # 改了但没再查：被改过的那几处算「改过了」，**不算守住了**
        tops = {_top(c) for c in res.changed}
        left = [b for b in found if _top(b.field) not in tops]
    res.left = left
    res.seconds = round(time.perf_counter() - started, 1)
    return current, res

