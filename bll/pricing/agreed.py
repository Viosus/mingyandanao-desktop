"""约定价：给某个客户（或其余客户）约定好的价——那一页的列、每一条读成的那一句、小窗的格子与存法（零 Qt）。

2026-12-06 用户：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑。」那一页整页重排、改叫「约定价」
（页签 key 仍是 `books`），两张表叫「单价」（原基价，`price_items`）与「另加的费用」（原加价规则，`price_rules`）。
电脑版 `activity/agreed_prices_panel.py`、网页版 `web/server/routers/prices.py`、明言AI 的查价目表工具都读这一份，
句子与判据只此一处。

算钱时它们怎么用（`bll/quote_core/build.py`，这里只照它的实际行为把话说出来，不另起判据）：
- 报价时**每个客户只挑一本**（`engine.pick_price_book`）：先挑这家客户专属的，没有才挑不挂客户的那种（「其余客户」），
  各取编号最大、挑得上的那一本。所以左边那张表要写清每一本「现在」怎么样——在用 / 被哪一本顶掉 / 空的 / 停用……
  判据是 `engine.book_standings`，与挑表同一份。
- 这一本里对得上配置的**单价**照它算；对不上的才按成本模型（流动价格 + 加工费 + 利润系数）算。
- **另加的费用**在单价算完之后逐行另加；不带条件的一口价是整单只收一次。

每条读成一句话（`item_sentence` / `rule_sentence`）是**数据**不是提示（铁律 12）：照字段拼，空 = 不限就不写，金额带单位，
条件的每一个键都读得出；原先表上空值写「未提供」其实是「不限」，只按配置 / 面积 / 边长设条件的规则与整单一次的一口价
都显示成「每一行都加」。读不懂的写法照引擎的实际行为说（读不懂的正则对不上任何玻璃；条件读不出来的那一条不加，
一口价却照样整单收一次）。

「配置正则」不直接摆给人：小窗里是「配置怎么对」——一模一样 / 配置里包含；这一条已经是复杂正则时才多一项「高级写法」。
老数据里「配置」与「配置正则」都写了的行，算钱只看正则（`match._config_matches`），句子也只照正则读。

权限（用户 2026-12-06 拍板）：新增照旧（能看价的人都能加，`books.add_item` / `add_rule`）；修改、改价目表本身要「维护价格」
（`books.update_item` / `update_rule` / `update_book` 自己判）；删除照旧在 `engine.delete_price_rows`。看价闸门是调用方的事。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.pricing import books, find

#: 三张表的表头
BOOK_COLUMNS = ("价目表", "给谁用", "现在")
ITEM_COLUMNS = ("编号", "配置", "单价")
RULE_COLUMNS = ("编号", "名字", "怎么收")
#: 不挂客户的那种价目表给谁用（用户 2026-12-06 拍板：有专属价目表的客户不用它，所以不写「所有客户」）
REST = "其余客户"
#: 每一本现在怎么样（`engine.book_standings` 的 state → 给人看的；beaten 要填顶掉它的那一本的名字）
STATE_ZH = {"used": "在用", "beaten": "被「{name}」顶掉", "out": "不在有效期", "empty": "空的", "off": "停用",
            "orphan": "客户档案里没有了"}
NAMES = {"tab": "约定价", "books": "价目表", "items": "单价", "rules": "另加的费用",
         "add": "新增…", "edit": "修改…", "delete": "删除", "edit_book": "改这一本…",
         "trial": "试算", "spec": "规格",
         "from_contract": books.NAMES["from_contract"], "from_material": books.NAMES["from_material"],
         "new_book": books.NAMES["new_book"]}

#: `quote_core.match.rule_applies` 认的条件键（别的键程序不认得，等于没写）
COND_KEYS = ("remark_contains", "config_pattern", "area_min_m2", "area_max_m2",
             "length_min_m", "length_max_m", "width_min_m", "width_max_m")
#: 另加的费用八种算法各读成什么（{a} = 金额）；键与 `engine.RULE_KINDS` 一一对应（测试钉着）
RULE_HOW = {"per_m2": "每㎡加 {a} 元", "per_piece": "每片加 {a} 元", "per_hole": "每孔加 {a} 元",
            "per_notch": "每个缺口加 {a} 元", "per_clamp": "每个门夹加 {a} 元", "per_meter": "按周长每米加 {a} 元",
            "percent_of_base": "加基价的 {a}%", "fixed": "这一行加 {a} 元"}
#: 小窗「怎么算」下拉里每一项带的单位
_KIND_UNIT = {"per_m2": "元/㎡", "per_piece": "元/片", "per_hole": "元/孔", "per_notch": "元/个", "per_clamp": "元/个",
              "per_meter": "元/米", "percent_of_base": "%", "fixed": "元"}

_REGEX_META = set(".^$*+?{}[]|()")


def _n(value) -> str:
    """句子里的数：去掉没用的尾零，最多 4 位小数。"""
    return fmt_num(value, 4) or "0"


# ---------------------------------------------------------------- 每条读成一句话

def contains_word(pattern) -> str | None:
    """这一个正则其实只是「包含这几个字」时，交回那几个字；带真正的正则写法（或是空的）交回 None。

    `re.escape` 写出来的（小窗选「配置里包含」存的就是它）一定读得回原字：反斜杠后面跟的不是字母数字，就是被转义的那个字本身。"""
    text = str(pattern or "")
    if not text:
        return None
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if i + 1 >= len(text):
                return None
            nxt = text[i + 1]
            if nxt.isalnum() or nxt == "_":
                return None                    # \d \w \s \b 这一类是正则写法
            out.append(nxt)
            i += 2
            continue
        if ch in _REGEX_META:
            return None
        out.append(ch)
        i += 1
    return "".join(out)


def _compiles(pattern: str) -> bool:
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _span(lo, hi, unit: str, *, word: str) -> str:
    """面积档那一截：都有 / 只有下限 / 只有上限；都没有回空串。"""
    if lo is not None and hi is not None:
        return f"{word} {_n(lo)}～{_n(hi)} {unit}"
    if lo is not None:
        return f"{word} {_n(lo)} {unit}以上"
    if hi is not None:
        return f"{word} {_n(hi)} {unit}以内"
    return ""


def item_what(row: dict) -> str:
    """一条单价管的是哪种玻璃（冒号前面那一截）。"""
    config = str(row.get("product_config") or "").strip()
    pattern = str(row.get("config_pattern") or "").strip()
    if pattern:
        word = contains_word(pattern)
        if word is not None:
            what = f"配置里有「{word}」的"
        elif _compiles(pattern):
            what = f"配置符合「{pattern}」的"
        else:
            what = f"配置符合「{pattern}」的（这个写法程序读不懂，对不上任何玻璃）"
    elif config:
        what = config
    else:
        what = "配置未提供（对不上任何玻璃）"
    if row.get("thickness_mm") is not None:
        what += f"，厚 {_n(row.get('thickness_mm'))}mm"
    area = _span(row.get("area_min_m2"), row.get("area_max_m2"), "㎡", word="单片")
    if area:
        what += "，" + area
    return what


def item_price(row: dict) -> str:
    """一条单价的价（冒号后面那一截）。"""
    price = row.get("unit_price")
    said = "单价未提供" if price is None else f"{_n(price)} 元/㎡"
    floor = row.get("min_charge_m2")
    if floor is not None:
        said += f"，单片不足 {_n(floor)} ㎡按 {_n(floor)} ㎡算"
    return said


def item_sentence(row: dict) -> str:
    """一条单价读成一句话：「6超白钢化+12A+6超白钢化：380 元/㎡」。"""
    return f"{item_what(row)}：{item_price(row)}"


def _cond_state(row: dict) -> tuple[dict, bool]:
    """(条件, 读不读得出来)。读不出来（不是合法的 JSON）时条件按空的算——引擎也是这么算的。"""
    try:
        cond = json.loads(row.get("condition_json") or "{}")
    except (ValueError, TypeError):
        return {}, False
    return (cond if isinstance(cond, dict) else {}), True


def _edge(cond: dict, lo_key: str, hi_key: str, word: str) -> str:
    """长边 / 短边那一截（下限不含、上限含，同 `match.rule_applies`）。"""
    lo, hi = cond.get(lo_key), cond.get(hi_key)
    if lo is not None and hi is not None:
        return f"{word}超过 {_n(lo)} 米、不超过 {_n(hi)} 米"
    if lo is not None:
        return f"{word}超过 {_n(lo)} 米"
    if hi is not None:
        return f"{word}不超过 {_n(hi)} 米"
    return ""


def _words(cond: dict) -> list:
    raw = cond.get("remark_contains") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(w).strip() for w in raw if str(w).strip()] if isinstance(raw, (list, tuple)) else []


def _cond_parts(cond: dict) -> list:
    """条件里程序认得的那几样，各读成一截。"""
    parts = []
    words = _words(cond)
    if words:
        parts.append("备注或配置里有" + "或".join(f"「{w}」" for w in words))
    pattern = str(cond.get("config_pattern") or "").strip()
    if pattern:
        word = contains_word(pattern)
        if word is not None:
            parts.append(f"配置里有「{word}」")
        elif _compiles(pattern):
            parts.append(f"配置符合「{pattern}」")
        else:
            parts.append(f"配置符合「{pattern}」（这个写法程序读不懂，这一条不加）")
    area = _span(cond.get("area_min_m2"), cond.get("area_max_m2"), "㎡", word="单片")
    if area:
        parts.append(area)
    for lo_key, hi_key, word in (("length_min_m", "length_max_m", "长边"), ("width_min_m", "width_max_m", "短边")):
        got = _edge(cond, lo_key, hi_key, word)
        if got:
            parts.append(got)
    return parts


def _whole_order(row: dict) -> bool:
    """这一条是不是整单只收一次：一口价而且没有条件（条件读不出来的一口价引擎也照整单一次收）。"""
    cond, _readable = _cond_state(row)
    return str(row.get("kind") or "") == "fixed" and not cond


def rule_when(row: dict) -> str:
    """一条另加的费用什么时候加：「每一行」「整单一次」「备注或配置里有「打孔」，单片 3 ㎡以上」「条件读不出来」。"""
    cond, readable = _cond_state(row)
    if _whole_order(row):
        return "整单一次"
    if not readable:
        return "条件读不出来"
    return "，".join(_cond_parts(cond)) or "每一行"


def rule_how(row: dict) -> str:
    """一条另加的费用怎么算、加多少：「每孔加 5 元」「加基价的 3%」；整单一次的是「加 200 元（只收一次）」。"""
    kind = str(row.get("kind") or "")
    amount = row.get("amount")
    if kind not in RULE_HOW:
        return f"计价方式「{kind}」程序不认得"
    if amount is None:
        return "金额未提供"
    if _whole_order(row):
        return f"加 {_n(amount)} 元（只收一次）"
    return RULE_HOW[kind].format(a=_n(amount))


def rule_sentence(row: dict) -> str:
    """一条另加的费用读成一句话：「备注或配置里有「打孔」：每孔加 5 元」「整单加 200 元（只收一次）」。停用的句首写「停用：」。"""
    _cond, readable = _cond_state(row)
    enabled = row.get("enabled")
    off = "停用：" if enabled is not None and not int(enabled or 0) else ""
    if _whole_order(row):
        how = rule_how(row)
        body = "整单" + how if how.startswith("加 ") else f"整单一次：{how}"
    elif not readable:
        body = "条件读不出来，这一条不加"
    else:
        body = f"{rule_when(row)}：{rule_how(row)}"
    return off + body


# ---------------------------------------------------------------- 读：一次读完，换本、搜索都不再连库

@dataclass
class Snapshot:
    """约定价那一页要的全部数据。`books` 是 `engine.book_standings` 那几行（编号大的在前）。"""

    books: list = field(default_factory=list)
    items: dict = field(default_factory=dict)        # 价目表编号 → 这一本的单价（照编号）
    rules: dict = field(default_factory=dict)        # 价目表编号 → 这一本另加的费用（照 seq、编号；停用的也在）


#: IN 每块几个（Win7 那套 SQLite 上限 999）
_IN_CHUNK = 900


def snapshot(conn) -> Snapshot:
    """读全部价目表与它们的条目（成本模型那本不在里面）。三句查询，不逐本连库。"""
    from bll.pricing import engine
    from bll.pricing.company_params import is_params_row
    from bll.pricing.cost_model import is_cost_cell

    snap = Snapshot(books=engine.book_standings(conn))
    ids = [int(b["id"]) for b in snap.books]
    for start in range(0, len(ids), _IN_CHUNK):
        chunk = ids[start:start + _IN_CHUNK]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
                "SELECT id, price_book_id, product_config, config_pattern, thickness_mm, area_min_m2, area_max_m2,"
                f" unit_price, min_charge_m2 FROM price_items WHERE price_book_id IN ({marks}) ORDER BY id", chunk):
            r = dict(r)
            snap.items.setdefault(int(r["price_book_id"]), []).append(r)
        for r in conn.execute(
                "SELECT id, price_book_id, name, kind, amount, condition_json, enabled, seq FROM price_rules"
                f" WHERE price_book_id IN ({marks}) ORDER BY seq, id", chunk):
            r = dict(r)
            if is_cost_cell(r) or is_params_row(r):
                continue                         # 不是另加的费用（同 `engine._rules`）
            snap.rules.setdefault(int(r["price_book_id"]), []).append(r)
    return snap


def book_who(book: dict) -> str:
    """这一本给谁用：客户名 /「其余客户」；挂着的客户档案里没有了写「未提供」（状态那一格说原因）。"""
    if book.get("customer"):
        return str(book["customer"])
    if book.get("customer_id") is not None:
        return "未提供"
    return REST


def state_text(book: dict, names: dict | None = None) -> str:
    """这一本现在怎么样（`STATE_ZH`）。`names`：价目表编号 → 名字（写「被哪一本顶掉」用）。"""
    state = str(book.get("state") or "")
    said = STATE_ZH.get(state, "")
    if state == "beaten":
        by = book.get("by")
        return said.format(name=str((names or {}).get(by) or f"编号 {by}"))
    return said


def book_head(book: dict, names: dict | None = None) -> str:
    """右边那一栏的抬头：「冠鲁·合同（冠鲁玻璃，在用）」。"""
    name = str(book.get("name") or "")
    if book.get("state") == "orphan":
        return f"{name}（{state_text(book, names)}）"
    return f"{name}（{book_who(book)}，{state_text(book, names)}）"


def _item_row(row: dict) -> dict:
    return {"id": int(row["id"]), "cells": (str(row["id"]), item_what(row), item_price(row)),
            "text": item_sentence(row)}


def _rule_row(row: dict) -> dict:
    name = str(row.get("name") or "")
    said = rule_sentence(row)
    return {"id": int(row["id"]), "name": name, "cells": (str(row["id"]), name or "未提供", said), "text": said}


def hit_row(book: dict, row_texts, want: tuple) -> bool:
    """一条单价 / 另加的费用对不对得上搜索词：这一条自己的字，连着它所在价目表的名字与给谁用一起看（「恒大 6+12A+6」
    搜得到恒大那本里的那一条）；但**至少一个词要落在这一条自己身上**——只对上价目表名的算价目表对上，不算这一条对上
    （不然只搜「恒大」就把那一本整本当成搜到的条目倒出来）。`want` 是 `find.terms()` 交的；空的恒算对上。"""
    if not want:
        return True
    own = list(row_texts or ())
    if not find.hit([book.get("name"), book_who(book), *own], want):
        return False
    return any(find.hit(own, (w,)) for w in want)


def page(snap: Snapshot, book_id=None, query: str = "") -> dict:
    """约定价那一页摆什么（不连库）：
    {"books": [{"id","cells"（照 BOOK_COLUMNS）,"state"}], "book_id", "head",
     "items": [{"id","cells"（照 ITEM_COLUMNS）,"text"}], "rules": [{"id","name","cells"（照 RULE_COLUMNS）,"text"}]}

    `book_id`：眼前选着的那一本；不在（或被搜索筛掉了）就换成摆出来的第一本。没有价目表时 `book_id` 是 None。
    `query`（`bll/pricing/find.py`）：左边只留名字或给谁用对得上的、或里面有条目对得上的那几本；右边摆对得上的条目，
    这一本是靠名字对上而条目一条都没对上时摆全部。"""
    want = find.terms(query)
    names = {int(b["id"]): str(b.get("name") or "") for b in snap.books}

    def rows_of(bid: int) -> tuple[list, list]:
        return ([_item_row(r) for r in snap.items.get(bid, [])], [_rule_row(r) for r in snap.rules.get(bid, [])])

    shown = []
    hits: dict = {}                    # 搜索时：价目表编号 → 右边该摆的 (单价, 另加的费用)
    for book in snap.books:
        bid = int(book["id"])
        if want:
            items, rules = rows_of(bid)
            hit_items = [r for r in items if hit_row(book, [r["text"]], want)]
            hit_rules = [r for r in rules if hit_row(book, [r["name"], r["text"]], want)]
            by_name = find.hit([book.get("name"), book_who(book)], want)
            if not (by_name or hit_items or hit_rules):
                continue
            hits[bid] = (hit_items, hit_rules) if (hit_items or hit_rules) else (items, rules)
        shown.append({"id": bid, "state": str(book.get("state") or ""),
                      "cells": (str(book.get("name") or ""), book_who(book), state_text(book, names))})
    kept = {b["id"] for b in shown}
    try:
        chosen = int(book_id) if book_id is not None else None
    except (TypeError, ValueError):
        chosen = None
    if chosen not in kept:
        chosen = shown[0]["id"] if shown else None
    out = {"books": shown, "book_id": chosen, "head": "", "items": [], "rules": []}
    if chosen is not None:
        book = next(b for b in snap.books if int(b["id"]) == chosen)
        out["head"] = book_head(book, names)
        out["items"], out["rules"] = hits[chosen] if want else rows_of(chosen)
    return out


# ---------------------------------------------------------------- 小窗的格子（电脑版转成 `brand_row_dialog.Field`，网页照样摆）

#: 「配置怎么对」三种（高级写法只在这一条已经是复杂正则时才摆）
MODE_EXACT, MODE_CONTAINS, MODE_REGEX = "exact", "contains", "regex"
_MODES = ((MODE_EXACT, "一模一样"), (MODE_CONTAINS, "配置里包含"))
_MODE_REGEX = (MODE_REGEX, "高级写法")
#: 「什么时候加」三种
WHEN_EVERY, WHEN_ONCE, WHEN_COND = "every", "once", "cond"
_WHENS = ((WHEN_EVERY, "每一行"), (WHEN_ONCE, "整单一次"), (WHEN_COND, "符合条件的行"))
_ONLY_COND = ("when", (WHEN_COND,))


def _field(key: str, name: str, kind: str = "text", value="", options=(), shown_when=()) -> dict:
    return {"key": key, "name": name, "kind": kind, "value": value, "options": tuple(options),
            "shown_when": tuple(shown_when)}


def _num_text(value) -> str:
    """小窗里数字格的现值：没有（不限）就空着。"""
    return "" if value is None else _n(value)


def _item_mode(row: dict) -> tuple[str, str]:
    """(配置怎么对, 那一格里摆的字)。"""
    pattern = str(row.get("config_pattern") or "").strip()
    if pattern:
        word = contains_word(pattern)
        if word is not None:
            return MODE_CONTAINS, word
        return MODE_REGEX, pattern
    return MODE_EXACT, str(row.get("product_config") or "").strip()


def item_form(row: dict | None = None) -> dict:
    """「新增单价」/「修改单价」那扇小窗：{"title", "ok", "fields": [...]}。"""
    row = dict(row or {})
    mode, config = _item_mode(row) if row else (MODE_EXACT, "")
    modes = _MODES + ((_MODE_REGEX,) if mode == MODE_REGEX else ())
    fields = [
        _field("mode", "配置怎么对", "choice", mode, modes),
        _field("config", "配置", "text", config),
        _field("thickness_mm", "厚度mm", "num", _num_text(row.get("thickness_mm"))),
        _field("area_min_m2", "单片面积下限㎡", "num", _num_text(row.get("area_min_m2"))),
        _field("area_max_m2", "单片面积上限㎡", "num", _num_text(row.get("area_max_m2"))),
        _field("unit_price", "单价（元/㎡）", "num", _num_text(row.get("unit_price"))),
        _field("min_charge_m2", "最小计费面积㎡", "num", _num_text(row.get("min_charge_m2"))),
    ]
    return {"title": "修改单价" if row else "新增单价", "ok": "修改" if row else "新增", "fields": fields}


def _kind_options() -> tuple:
    from bll.pricing.engine import RULE_KINDS, rule_kind_zh

    return tuple((k, f"{rule_kind_zh(k)}（{_KIND_UNIT.get(k, '')}）") for k in RULE_KINDS)


def rule_form(row: dict | None = None) -> dict:
    """「新增另加的费用」/「修改另加的费用」那扇小窗。条件那几格只在「符合条件的行」时摆。"""
    from bll.pricing.engine import RULE_KINDS

    row = dict(row or {})
    cond, _readable = _cond_state(row) if row else ({}, True)
    kind = str(row.get("kind") or "") if row else RULE_KINDS[0]
    if not row:
        when = WHEN_EVERY
    elif cond:
        when = WHEN_COND
    else:
        when = WHEN_ONCE if kind == "fixed" else WHEN_EVERY
    pattern = str(cond.get("config_pattern") or "").strip()
    word = contains_word(pattern) if pattern else ""
    config_field = (_field("config_regex", "配置高级写法", "text", pattern, shown_when=_ONLY_COND)
                    if pattern and word is None
                    else _field("config_has", "配置里包含", "text", word or "", shown_when=_ONLY_COND))
    fields = [
        _field("name", "名字", "text", str(row.get("name") or "")),
        _field("when", "什么时候加", "choice", when, _WHENS),
        _field("words", "备注或配置里有", "list", _words(cond), shown_when=_ONLY_COND),
        config_field,
        _field("area_min_m2", "单片面积下限㎡", "num", _num_text(cond.get("area_min_m2")), shown_when=_ONLY_COND),
        _field("area_max_m2", "单片面积上限㎡", "num", _num_text(cond.get("area_max_m2")), shown_when=_ONLY_COND),
        _field("length_min_m", "长边超过m", "num", _num_text(cond.get("length_min_m")), shown_when=_ONLY_COND),
        _field("length_max_m", "长边不超过m", "num", _num_text(cond.get("length_max_m")), shown_when=_ONLY_COND),
        _field("width_min_m", "短边超过m", "num", _num_text(cond.get("width_min_m")), shown_when=_ONLY_COND),
        _field("width_max_m", "短边不超过m", "num", _num_text(cond.get("width_max_m")), shown_when=_ONLY_COND),
        _field("kind", "怎么算", "choice", kind, _kind_options()),
        _field("amount", "金额", "num", _num_text(row.get("amount"))),
    ]
    return {"title": "修改另加的费用" if row else "新增另加的费用", "ok": "修改" if row else "新增", "fields": fields}


def customer_names(conn) -> list:
    """客户档案里的名字（「给谁用」下拉）。"""
    return [str(r[0]) for r in conn.execute("SELECT name FROM customers ORDER BY name") if str(r[0] or "").strip()]


#: 「给谁用」里「照旧挂着那家已经不在客户档案里的客户」那一项的码（存的时候 = 不动这一格）
KEEP_CUSTOMER = "__keep__"


def book_form(book: dict, customers) -> dict:
    """「改这一本」那扇小窗：名字 / 给谁用 / 用不用。

    挂着的客户在客户档案里没有了的那种，下拉里多一项照实写的「客户档案里没有了」并选着它——不然只改个名字一存，
    它就悄悄变成「其余客户」都在用的表。"""
    who = str(book.get("customer") or "")
    options = [("", REST)] + [(str(c), str(c)) for c in customers or ()]
    if not who and book.get("customer_id") is not None:
        who = KEEP_CUSTOMER
        options.append((KEEP_CUSTOMER, STATE_ZH["orphan"]))
    fields = [
        _field("name", "名字", "text", str(book.get("name") or "")),
        _field("customer", "给谁用", "choice", who, options),
        _field("enabled", "用不用", "choice", "1" if int(book.get("enabled") or 0) else "0",
               (("1", "用着"), ("0", "停用"))),
    ]
    return {"title": "改这一本", "ok": "修改", "fields": fields}


# ---------------------------------------------------------------- 存（小窗交来的几格 → books 的读写）

def _number(values: dict, key: str, name: str) -> tuple[float, str]:
    """小窗里一格数：(值, 原因)。空着 = 0（不限）；不是数回原因。"""
    raw = values.get(key)
    if raw is None or isinstance(raw, bool):
        return 0.0, ""
    if isinstance(raw, (int, float)):
        return float(raw), ""
    text = str(raw).strip().replace(",", "").replace("，", "")
    if not text:
        return 0.0, ""
    try:
        value = float(text)
    except ValueError:
        return 0.0, f"「{name}」要是数。"
    if value < 0:
        return 0.0, f"「{name}」不能是负数。"
    return value, ""


def save_item(conn, book_id, values: dict, item_id=None) -> tuple[bool, str]:
    """小窗里的一条单价存进库：`item_id` 给了是修改（要「维护价格」），没给是新增。回 (成没成, 一句)。"""
    values = dict(values or {})
    config = str(values.get("config") or "").strip()
    mode = str(values.get("mode") or MODE_EXACT)
    if not config:
        return False, "配置没填。"
    if mode == MODE_REGEX:
        if not _compiles(config):
            return False, "高级写法程序读不懂。"
        exact, pattern = "", config
    elif mode == MODE_CONTAINS:
        exact, pattern = "", re.escape(config)
    else:
        exact, pattern = config, ""
    nums = {}
    for key, name in (("thickness_mm", "厚度mm"), ("area_min_m2", "单片面积下限㎡"), ("area_max_m2", "单片面积上限㎡"),
                      ("unit_price", "单价"), ("min_charge_m2", "最小计费面积㎡")):
        nums[key], why = _number(values, key, name)
        if why:
            return False, why
    if item_id is None:
        return books.add_item(conn, book_id, product_config=exact, config_pattern=pattern, **nums)
    return books.update_item(conn, item_id, product_config=exact, config_pattern=pattern, **nums)


def _old_condition(conn, rule_id) -> dict:
    try:
        row = conn.execute("SELECT condition_json FROM price_rules WHERE id = ?", (int(rule_id),)).fetchone()
    except (TypeError, ValueError):
        return {}
    if row is None:
        return {}
    return _cond_state({"condition_json": row[0]})[0]


def save_rule(conn, book_id, values: dict, rule_id=None) -> tuple[bool, str]:
    """小窗里的一条另加的费用存进库：`rule_id` 给了是修改（要「维护价格」），没给是新增。回 (成没成, 一句)。

    条件照「什么时候加」拼：每一行 / 整单一次 = 没有条件；符合条件的行 = 填了的那几格。
    老数据里程序不认得的条件键：选「符合条件的行」时原样带着，选另两种时清掉。"""
    values = dict(values or {})
    when = str(values.get("when") or WHEN_EVERY)
    kind = str(values.get("kind") or "")
    if when == WHEN_ONCE and kind != "fixed":
        return False, "整单一次只能选一口价。"
    if when == WHEN_EVERY and kind == "fixed":
        return False, "一口价不带条件就是整单一次。"
    amount, why = _number(values, "amount", "金额")
    if why:
        return False, why
    cond: dict = {}
    if when == WHEN_COND:
        if rule_id is not None:
            cond = {k: v for k, v in _old_condition(conn, rule_id).items() if k not in COND_KEYS}
        raw = values.get("words") or []
        if isinstance(raw, str):
            raw = raw.replace("，", "、").replace(",", "、").split("、")
        words = [str(w).strip() for w in raw if str(w).strip()]
        if words:
            cond["remark_contains"] = words
        regex = str(values.get("config_regex") or "").strip()
        has = str(values.get("config_has") or "").strip()
        if regex:
            if not _compiles(regex):
                return False, "配置高级写法程序读不懂。"
            cond["config_pattern"] = regex
        elif has:
            cond["config_pattern"] = re.escape(has)
        for key, name in (("area_min_m2", "单片面积下限㎡"), ("area_max_m2", "单片面积上限㎡"),
                          ("length_min_m", "长边超过m"), ("length_max_m", "长边不超过m"),
                          ("width_min_m", "短边超过m"), ("width_max_m", "短边不超过m")):
            value, why = _number(values, key, name)
            if why:
                return False, why
            if value > 0:
                cond[key] = value
        if not cond:
            return False, "条件一格都没填。"
    name = str(values.get("name") or "").strip()
    if rule_id is None:
        return books.add_rule(conn, book_id, name=name, kind=kind, amount=amount, condition=cond)
    return books.update_rule(conn, rule_id, name=name, kind=kind, amount=amount, condition=cond)


def save_book(conn, book_id, values: dict) -> tuple[bool, str]:
    """「改这一本」那扇小窗存进库（要「维护价格」，`books.update_book` 判）。"""
    values = dict(values or {})
    enabled = values.get("enabled")
    who = str(values.get("customer") or "")
    return books.update_book(conn, book_id, name=str(values.get("name") or ""),
                             customer=None if who == KEEP_CUSTOMER else who,
                             enabled=None if enabled is None else str(enabled) not in ("0", "", "False", "false"))


__all__ = ["BOOK_COLUMNS", "ITEM_COLUMNS", "RULE_COLUMNS", "REST", "STATE_ZH", "NAMES", "COND_KEYS", "RULE_HOW",
           "Snapshot", "snapshot", "page", "book_who", "state_text", "book_head", "contains_word",
           "item_what", "item_price", "item_sentence", "rule_when", "rule_how", "rule_sentence",
           "item_form", "rule_form", "book_form", "customer_names", "save_item", "save_rule", "save_book",
           "MODE_EXACT", "MODE_CONTAINS", "MODE_REGEX", "WHEN_EVERY", "WHEN_ONCE", "WHEN_COND", "KEEP_CUSTOMER"]
