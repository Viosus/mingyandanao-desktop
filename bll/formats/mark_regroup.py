"""底单上的手写记号说明了意思、填表那一步却照底单上印的分组抄了：程序认出来，单拎出来交给模型只改这一处。

由来（2026-10-17，比对组组4，用户拍板 1A「放开护栏」之后）：底单是改之前开出去的订货明细，客户在上面几行画了三角，
聊天里说「画三角是15厘，其余是10厘」「再给改一下单子」。1A 把「原文里后来写明了改动的，受影响的格子照改后的说法填」
写进了护栏第 1 条，公司库的规则也写了按记号重新分组——强模型照样两遍都照底单上印的分组抄（同一批里还有一份客户的
玻璃清单，每片印着改之前的厚度；拿掉那份清单它也只改对一半）。填表那一步的活是「逐字照抄」，几十行里要改二十几行的
产品名称与单价，它做不动；单拎出来只做这一件，它做得动。

分工（铁律 1）：
- **程序认**：原文里有没有「画〈记号〉的是〈A〉，其余是〈B〉」这种说明、A 与 B 像不像玻璃的种类（`explain`），
  哪几行抄到了那种记号（`marked_rows`），填出来的分组有没有照它分（`follows`）——照了就不问模型；
- **模型只交**每一行是哪一种，外加把原文里那几种玻璃的报价**摘**出来（哪一档、多少钱，原话照抄）；
- **程序收**（`apply`）：行数、编号一行不许变；产品名称只许是原文里写过的那几种；有记号的几行与没记号的几行改完必须各是
  一种、两种不一样，做不到就整份不收、照填表那一步的结果出；按临时信息填的那几格不动（临时信息 > 原件）。
- **单价由程序取档**（`price_for`）：只给换了种类的那几行重取（规则：改了厚度或配置的那几片按改后那一种的报价取，
  别的照底单）。程序按这一行的高宽算最长边，落在哪一档取哪一档；落在两档中间的空档取上面那一档（比下面那一档长，
  就不在下面那一档里）；比最高一档的上限长出 5% 以内的取最高那一档（员工把 7013、7079 毫米的两片照「4-7米」算），
  再长、比最低一档还短、这一种没有报价、报价的档认不出的，单价空着、不编。报价里的每一个数都要在原文里找得到。
  **为什么不让模型逐行挑档**（2026-10-17 真跑四遍）：它会拿同一批里另一份文件上的尺寸去落档、空档里有时填空有时取下档、
  比最高一档长一点的说成「没有这一档」——同一份原件四遍四个样；落档是比大小，程序做是确定的（铁律 1）。
- 改了种类或单价的那几行金额清掉，由程序按面积 × 单价重算；面积、合计一格不碰。改完同一种产品的几行挨在一起
  （员工开的那份就是这么排的：先「其余」那一种、再记号那一种，按改完之后各自第一次出现的先后，组内照原来的先后）。
- 没认出说明、没认出记号、照了分组、编号像「1」「2」这种认不准是哪一行的——一个模型都不叫。
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

#: 记号的说法 → 认它时看的那个字（「实心三角」「三角形」都认「三角」，「圆圈」「圈圈」都认「圈」）
_MARK_CORES = (("三角形", "三角"), ("三角", "三角"), ("圆圈", "圈"), ("圈圈", "圈"), ("圈", "圈"),
               ("五角星", "星"), ("星号", "星"), ("星星", "星"), ("星", "星"), ("叉叉", "叉"), ("叉", "叉"),
               ("对勾", "勾"), ("勾", "勾"), ("方框", "框"), ("框", "框"))
_MARK_ALT = "|".join(sorted({m for m, _ in _MARK_CORES}, key=len, reverse=True))
_SAY = r"(?:是|为|都是|改成|改为|做成|换成|用)"
_OTHERS = r"(?:其余|其他|别的|剩下|剩余|没画的|没有画的|没标的)"
#: 「画三角是15厘，其余是10厘」「画了圈的改成夹胶，其他的是钢化」……
_EXPLAIN = re.compile(
    r"(?:画|圈|标|打)(?:了|上|着|有|个)?(?:实心|空心|红色|红|蓝色|蓝)?(?P<mark>" + _MARK_ALT + r")"
    r"(?:的|号|标记|记号)?(?:那几块|那几片|那些|的玻璃|玻璃)?\s*" + _SAY + r"\s*"
    r"(?P<a>[^，,。；;！!？?\n]{1,16}?)\s*[，,；;。\s]\s*" + _OTHERS + r"(?:的)?(?:都|全|全部)?\s*" + _SAY + r"\s*"
    r"(?P<b>[^，,。；;！!？?\n]{1,16})")
#: 说明里的那两种得像玻璃的种类（厚度、颜色、工艺），「画叉的不要了，其余照做」这种不归这里管
_KIND_HINT = re.compile(r"\d|超白|白玻|钢化|半钢|夹胶|夹层|中空|镀膜|low-?e|厘|毫米|mm|彩釉|磨砂|压花|防火", re.I)
#: 抄字时记号写成括号跟在那一格后面（`ai_convert.HANDWRITTEN_MARKS`）
_ANNOTATION = re.compile(r"[（(]([^（）()]{0,16})[）)]")
_ANNOTATION_VERBS = ("画", "圈", "标", "打", "记号")
_PRODUCT_LINE = re.compile(r"产品名称\s*[:：]\s*([^\s|｜，,；;。]{2,30})")
_HEAD = """你是填单员。原文是一张**改过的**单子：底单上有几行手写了记号，聊天记录 / 临时信息里说明了记号的意思——
「{explain}」
程序从抄出来的底单上认出下表「记号」一列写着「有」的那几行带着这种记号。下表「现在的产品名称」「现在的单价」是另一步照底单上印的分组抄的，那是改之前的。

这一步只做两件事：
1. 按记号的意思重新定每一行是哪一种：「记号」写「有」的那几行一律是说明里的那一种（{a}），写「无」的一律是「其余」那一种（{b}）；
   产品名称只从这几种里挑，照原样写，不要另造：{names}；
2. 把原文里这几种玻璃的**报价**摘出来写进 quote：每一种一项；报价按尺寸分档的，每一档一项（tier 写那一档在报价里的原话，
   如「4米以内」「4-7米」，unit_price 只写那一档的单价那个数，不带「元」「一平方」）；只报了一个价、不分档的，tier 写 null；
   原文里没有这一种的报价就不写它。
   **只摘原文里写着的**，不要自己算、不要补档、不要合并档。每一行落在哪一档、取多少钱由程序算，你不用管。
行号、编号、行数和下表一样，一行一项；只输出这个 JSON，不要写别的话：
{{"quote": [{{"product_config": "产品名称", "tiers": [{{"tier": "那一档的原话", "unit_price": "单价"}}]}}],
 "rows": [{{"no": 行号, "glass_no": "编号", "product_config": "产品名称"}}]}}

下表（行号 | 编号 | 高 | 宽 | 数量 | 记号 | 现在的产品名称）：
{table}
"""


@dataclass
class Explain:
    """原文里那一句说明。"""

    said: str               # 原文里那一句（「画三角是15厘，其余是10厘」）
    core: str               # 认记号时看的那个字（「三角」）
    marked: str             # 带记号的是哪一种（「15厘」）
    others: str             # 其余的是哪一种（「10厘」）


@dataclass
class Regroup:
    """这一步做了什么（只进回执，不上屏）。"""

    ran: bool = False       # 问没问模型
    done: bool = False      # 改没改
    said: str = ""          # 原文里那一句说明
    marked: list[str] = field(default_factory=list)     # 带记号的那几行的编号
    why: str = ""           # 没改的原因 / 没问的原因
    no_price: list[str] = field(default_factory=list)   # 换了种类、单价取不出来、空着的那几行
    quote: dict = field(default_factory=dict)            # 摘出来、核过的报价（种类 → [(下限, 上限, 单价)]）
    flags: list[str] = field(default_factory=list)      # 要接进 FormResult.flags 的话（结果，不说怎么干的）


def _fold(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _core(mark: str) -> str:
    for word, core in _MARK_CORES:
        if mark == word:
            return core
    return mark


def explain(text: str) -> Explain | None:
    """原文里「画〈记号〉的是〈A〉，其余是〈B〉」那一句；两种都得像玻璃的种类、还不能一样。认不出回 None。"""
    for m in _EXPLAIN.finditer(str(text or "")):
        a, b = m.group("a").strip(), m.group("b").strip()
        if _KIND_HINT.search(a) and _KIND_HINT.search(b) and _fold(a) != _fold(b):
            return Explain(said=m.group(0).strip(), core=_core(m.group("mark")), marked=a, others=b)
    return None


def _no_ok(no: str) -> bool:
    """编号认不认得准是哪一行：太短、纯数字三位以内（「1」「12」）的认不准——那种编号在原文里到处都是。"""
    no = str(no or "").strip()
    if len(no) < 3:
        return False
    return not (no.isdigit() and len(no) <= 4)


def _carries(text: str, core: str) -> bool:
    """这一段字里有没有那种记号的括号（「（画了实心三角）」）。"""
    for ann in _ANNOTATION.findall(str(text or "")):
        if core in ann and any(v in ann for v in _ANNOTATION_VERBS):
            return True
    return False


def marked_rows(items: list, text: str, core: str) -> set[int] | None:
    """哪几行带着那种记号：原文里写着这一行编号的那几行字带着记号的括号，或者这一行的格子里抄进了记号。
    有一行编号认不准就回 None（宁可不改，不要改错行）。"""
    lines = str(text or "").splitlines()
    out: set[int] = set()
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            return None
        no = str(item.get("glass_no") or "").strip()
        if not _no_ok(no):
            return None
        if any(_carries(v, core) for v in item.values() if isinstance(v, str)):
            out.add(i)
            continue
        pat = re.compile(r"(?<![0-9A-Za-z])" + re.escape(no) + r"(?![0-9A-Za-z])")
        if any(pat.search(line) and _carries(line, core) for line in lines):
            out.add(i)
    return out


def follows(items: list, marked: set[int]) -> bool:
    """填出来的分组照没照记号分：带记号的几行是一种、其余的是另一种、两种不一样。"""
    if not marked or len(marked) >= len(items):
        return True              # 一行都没认出、或者全都带着——没得分
    m = {_fold(items[i].get("product_config")) for i in marked}
    u = {_fold(items[i].get("product_config")) for i in range(len(items)) if i not in marked}
    return len(m) == 1 and len(u) == 1 and m != u


def product_names(items: list, text: str) -> dict[str, str]:
    """原文与填出来的明细里写过的产品名称（比对用的写法 → 原样）。"""
    names: dict[str, str] = {}
    for item in items:
        name = str((item or {}).get("product_config") or "").strip()
        if name:
            names.setdefault(_fold(name), name)
    for m in _PRODUCT_LINE.finditer(str(text or "")):
        name = m.group(1).strip()
        names.setdefault(_fold(name), name)
    return names


def _cell(value) -> str:
    text = str(value if value is not None else "").strip()
    return text or "-"


def longest_edge(item: dict):
    """这一行最长的那条边（高、宽里大的那个，毫米）；有一边读不成数就 None。"""
    h, w = _num(item.get("height_mm")), _num(item.get("width_mm"))
    if h is None or w is None:
        return None
    return max(h, w)


_TIER_WITHIN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:米|m)\s*(?:以内|以下|之内|内)", re.I)
_TIER_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:米|m)?\s*[-~～—至到]\s*(\d+(?:\.\d+)?)\s*(?:米|m)", re.I)
_TIER_ABOVE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:米|m)\s*(?:以上|之外|外)", re.I)


def tier_bounds(label) -> tuple[float, float] | None:
    """报价档的原话 → (下限, 上限) 毫米。「4米以内」→ (0, 4000)，「4-7米」→ (4000, 7000)，「7米以上」→ (7000, ∞)；认不出 None。"""
    text = unicodedata.normalize("NFKC", str(label or ""))
    m = _TIER_RANGE.search(text)
    if m:
        lo, hi = float(m.group(1)) * 1000, float(m.group(2)) * 1000
        return (lo, hi) if lo < hi else None
    m = _TIER_WITHIN.search(text)
    if m:
        return 0.0, float(m.group(1)) * 1000
    m = _TIER_ABOVE.search(text)
    if m:
        return float(m.group(1)) * 1000, float("inf")
    return None


#: 比最高一档的上限长出多少以内还算最高那一档：员工把 7013、7079 毫米的两片照「4-7米」那一档算
#: （2026-10-17 比对组组4）。再长的不算——报价没报到那么长，单价空着
TOP_SLACK = 0.05

#: 档边上量出来差一两毫米不算出档
_EDGE_MM = 1.0


def price_for(tiers: list, longest):
    """这一行落在哪一档、取多少钱（单价原样的字，取不出来回 None）。`tiers` 是 [(下限, 上限, 单价)]，
    只有一档且不分尺寸时那一档的上下限是 (0, ∞)。

    - 落在某一档里（边上差一毫米也算）→ 那一档，同时落在两档的取下面那一档（「4米以内」含 4 米整）；
    - 落在两档中间的空档 → 上面那一档（比下面那一档长，就不在下面那一档里）；
    - 比最高一档的上限长出 `TOP_SLACK` 以内 → 最高那一档；再长、或比最低一档的下限还短 → None。"""
    if not tiers or longest is None:
        return None
    ordered = sorted(tiers, key=lambda t: (t[0], t[1]))
    for lo, hi, price in ordered:
        if lo - _EDGE_MM <= longest <= hi + _EDGE_MM:
            return price
    if longest < ordered[0][0]:
        return None
    for lo, _hi, price in ordered:
        if lo > longest:
            return price
    top = max(ordered, key=lambda t: t[1])
    if top[1] != float("inf") and longest <= top[1] * (1 + TOP_SLACK):
        return top[2]
    return None


#: 「130」「130元一平方」「170 元/㎡」：开头那个数，后面只许跟单位（真跑模型照原话连单位抄）
_PRICE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(?:元)?\s*(?:/|每|一)?\s*(?:平方米|平方|平米|㎡|m2|m²|米²)?\s*$", re.I)


def quoted_price(value) -> str | None:
    """报价里那一档的单价：数本身，或者数后面跟着单位；别的样子（两个数、带字的说明）一律 None。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    m = _PRICE.match(str(value or ""))
    return m.group(1) if m else None


def read_quote(reply: dict, names: dict[str, str], source_text: str) -> dict[str, list]:
    """模型摘的报价 → {产品名称的比对写法: [(下限, 上限, 单价)]}。核：种类是原文写过的那几种、每个单价在原文里找得到、
    分档的每一档原话都认得出上下限；有一档认不出这一种就整个不用（落档会落错）。"""
    from bll.formats.ai_convert import num_in_text

    out: dict[str, list] = {}
    for entry in (reply.get("quote") or []) if isinstance(reply, dict) else []:
        if not isinstance(entry, dict):
            continue
        key = _fold(entry.get("product_config"))
        if key not in names:
            continue
        raw = [t for t in (entry.get("tiers") or []) if isinstance(t, dict)]
        tiers = []
        for t in raw:
            price = quoted_price(t.get("unit_price"))
            if price is None or not num_in_text(price, source_text):
                tiers = []
                break
            label = t.get("tier")
            bounds = tier_bounds(label) if label not in (None, "") else None
            if bounds is None:
                if len(raw) != 1:
                    tiers = []
                    break
                bounds = (0.0, float("inf"))
            tiers.append((bounds[0], bounds[1], price))
        if tiers:
            out[key] = tiers
    return out


def build_prompt(found: Explain, items: list, marked: set[int], names: dict[str, str], *,
                 rules_text: str, source_text: str) -> str:
    rows = [f"{i + 1} | {_cell(it.get('glass_no'))} | {_cell(it.get('height_mm'))} | {_cell(it.get('width_mm'))} | "
            f"{_cell(it.get('qty'))} | {'有' if i in marked else '无'} | {_cell(it.get('product_config'))}"
            for i, it in enumerate(items)]
    head = _HEAD.format(explain=found.said, a=found.marked, b=found.others,
                        names="、".join(names.values()), table="\n".join(rows))
    parts = [head]
    if rules_text.strip():
        parts.append("本厂的规则（讲产品名称怎么定的那几条照它做）：\n" + rules_text.strip())
    parts.append("【原文开始】\n" + str(source_text or "") + "\n【原文结束】\n只输出那一个 JSON 对象。")
    return "\n\n".join(parts)


def _num(value):
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def apply(obj: dict, reply: dict | None, marked: set[int], names: dict[str, str], *,
          source_text: str, protected=()) -> tuple[dict | None, str, list[str], dict]:
    """把模型交回的那份并进去。回 (并好的 obj 或 None, 不收的原因, 单价取不出来的那几行编号, 核过的报价)。"""
    items = obj.get("items") or []
    rows = (reply or {}).get("rows") if isinstance(reply, dict) else None
    if not isinstance(rows, list) or len(rows) != len(items):
        return None, "交回的行数和明细对不上", [], {}
    if "items" in set(protected or ()):
        return None, "明细是按临时信息填的", [], {}
    guard = set(protected or ())
    picked: list[str] = []
    for i, (item, row) in enumerate(zip(items, rows)):
        if not isinstance(row, dict) or _fold(row.get("glass_no")) != _fold(item.get("glass_no")):
            return None, f"第 {i + 1} 行的编号对不上", [], {}
        name = names.get(_fold(row.get("product_config")))
        if name is None:
            return None, f"第 {i + 1} 行的产品名称原文里没有：{row.get('product_config')}", [], {}
        picked.append(name)

    def kind(i: int) -> str:
        if f"items[{i}].product_config" in guard:
            return _fold(items[i].get("product_config"))
        return _fold(picked[i])

    m = {kind(i) for i in marked}
    u = {kind(i) for i in range(len(items)) if i not in marked}
    if not (len(m) == 1 and len(u) == 1 and m != u):
        return None, "改完带记号的几行和其余几行没有分成两种", [], {}
    quote = read_quote(reply, names, source_text)
    new_items: list[dict] = []
    no_price: list[str] = []
    for i, item in enumerate(items):
        row = dict(item)
        if f"items[{i}].product_config" in guard or _fold(picked[i]) == _fold(row.get("product_config")):
            new_items.append(row)       # 种类没换：单价照底单（规则只让换了种类的那几片重取）
            continue
        row["product_config"] = picked[i]
        if f"items[{i}].unit_price" not in guard:
            price = price_for(quote.get(_fold(picked[i])) or [], longest_edge(row))
            if price is None:
                no_price.append(str(row.get("glass_no") or i + 1))
            row["unit_price"] = price
        row["amount"] = None            # 由程序按面积 × 单价重算（price_fill）
        new_items.append(row)
    # 同一种产品的几行挨在一起，按改完之后各自第一次出现的先后、组内照原来的先后
    order: list[str] = []
    for row in new_items:
        key = _fold(row.get("product_config"))
        if key not in order:
            order.append(key)
    gathered = sorted(enumerate(new_items), key=lambda p: (order.index(_fold(p[1].get("product_config"))), p[0]))
    out = dict(obj)
    out["items"] = [row for _i, row in gathered]
    return out, "", no_price, quote


def run(obj, *, source_text: str, rules_text: str = "", protected=(), model: str = "", thinking=None,
        llm_cfg: dict | None = None, chat_fn: Callable | None = None,
        should_stop=None) -> tuple[object, Regroup]:
    """认 → 问 → 收。回 (可能改过的 obj, 做了什么)。永不抛；没改成就原样交回。"""
    res = Regroup()
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list) or len(items) < 2 or not all(isinstance(x, dict) for x in items):
        res.why = "没有逐片明细"
        return obj, res
    found = explain(source_text)
    if found is None:
        res.why = "原文里没有记号的说明"
        return obj, res
    res.said = found.said
    marked = marked_rows(items, source_text, found.core)
    if marked is None:
        res.why = "有的编号认不准是哪一行"
        return obj, res
    res.marked = [str(items[i].get("glass_no")) for i in sorted(marked)]
    if follows(items, marked):
        res.why = "一行都没认出记号" if not marked else "填出来的分组已经照记号分了"
        return obj, res
    names = product_names(items, source_text)
    if len(names) < 2:
        res.why = "原文里写过的产品名称不到两种"
        return obj, res
    prompt = build_prompt(found, items, marked, names, rules_text=rules_text, source_text=source_text)
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    res.ran = True
    ask = chat_fn or chat
    try:
        result = ask([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0, model=model,
                     thinking=thinking, should_stop=should_stop, stream_cb=lambda _piece: None)
    except LlmError as exc:
        res.why = str(exc)
        return obj, res
    if getattr(result, "stopped", False):
        res.why = "已停下来了"
        return obj, res
    if getattr(result, "truncated", False):
        res.why = getattr(result, "truncated_note", "") or "回答被截断了"
        return obj, res
    reply = extract_json_object(getattr(result, "content", "") or "")
    if not isinstance(reply, dict):
        print(f"[mark_regroup] 回的不是 JSON: {str(getattr(result, 'content', ''))[:300]!r}",
              file=sys.stderr, flush=True)
        res.why = "模型这次没有按格式回答"
        return obj, res
    merged, why, no_price, quote = apply(obj, reply, marked, names, source_text=source_text,
                                         protected=protected)
    if merged is None:
        res.why = why
        return obj, res
    res.done, res.no_price, res.quote = True, no_price, quote
    kept = merged["items"]
    marked_name = next(r.get("product_config") for r in kept if str(r.get("glass_no")) in res.marked)
    other_name = next(r.get("product_config") for r in kept if str(r.get("glass_no")) not in res.marked)
    res.flags.append(f"按底单上的记号重新分了组：带记号的 {len(res.marked)} 行是「{marked_name}」、"
                     f"其余 {len(items) - len(res.marked)} 行是「{other_name}」。")
    if no_price:
        res.flags.append(f"这几行换了种类，原文的报价里取不出单价，空着：{'、'.join(no_price)}。")
    return merged, res


def record_line(res: Regroup) -> str:
    """一行回执（给真跑脚本与运行记录看）。"""
    return json.dumps({"ran": res.ran, "done": res.done, "said": res.said, "marked": res.marked,
                       "why": res.why, "no_price": res.no_price}, ensure_ascii=False)
