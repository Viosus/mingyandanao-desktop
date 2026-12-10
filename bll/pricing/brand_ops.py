"""流动价格表按名字改：对上是哪一类、哪个品牌，排成一步一步，再照着做（2026-12-06「价目表维护」模式）。

明言AI 的 `brand_table_edit`（`bll/ai/price_tools.py`）用它：模型交的是表上的名字（类别名、品牌名），不是行号——
行号人看不懂，也最容易抄错。这里把名字对成 `brand_table` 认的那一行，对不上、重名一律不猜，照实说原因。

- `plan(conn, ops)`：**不写库**。在整张表的一份副本上一步一步演（前一步新加、改名、删掉的名字后一步认得），
  每一步交一个 `Step`：读成的一句、逐项要点、做不了的原因。确认卡上摆的就是它。
- `run(conn, ops)`：一步一步做。每一步都**照库里此刻的表重新对一次名字**（同一份 `_resolve`），再调 `brand_table` 的
  写函数；各自提交、各报各的结果，前面没成不拦后面的。

句子与动作同源：`plan` 与 `run` 都经 `_resolve`，校验照 `brand_table` 那几个写函数的口径（重名、原片要颜色与厚度、
价是数且不为负、并回要有「其他」…），卡上不许诺做不成的事。权限不在这里判（`brand_table` 的写函数自己判「维护价格」）。
改价不在这里（`brand_table.edit_price`，AI 那边是 `cost_price_update`）。

纯 bll、零 Qt；会上屏的话只说结果与原因（铁律 12）。
"""

from __future__ import annotations

import copy
import unicodedata
from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.pricing import brand_table as bt
from bll.pricing import find
from bll.quote_core import brands as B

#: 能做的几样 → 这一步的名字
TITLES = {"add_category": "加一类", "edit_category": "改一类", "delete_category": "删一类",
          "add_brand": "加一个品牌", "set_members": "改包含的品牌", "split_out": "单列出来",
          "merge_back": "并回其他", "set_default": "设缺省品牌", "rename_brand": "品牌改名",
          "delete_brand": "删一个品牌", "move": "挪位置"}

NO_TABLE = "流动价格表还没建"
UNCHANGED = "和原来一样"


@dataclass
class Step:
    """要做的一步。"""
    op: str
    #: 这一步的名字（`TITLES`）
    title: str = ""
    #: 读成的一句（不带句号；对不上时也照参数拼得出来）
    said: str = ""
    #: 逐项要点 [(中文名, 值)]
    facts: list = field(default_factory=list)
    #: 做不了的原因；空 = 做得了
    why: str = ""


# ---------------------------------------------------------------- 小件

def _n(value) -> str:
    return fmt_num(value, 4) or "未提供"


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(str(value).replace(",", "").replace("，", "").strip())
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def _same(a, b) -> bool:
    """两个名字是不是同一个（`brand_table` 查重名的那一种比法：NFKC、去首尾空白、不分大小写）。"""
    def norm(s):
        return unicodedata.normalize("NFKC", str(s or "")).strip().casefold()
    return norm(a) == norm(b)


def _text(a: dict, key: str) -> str:
    v = a.get(key)
    if v is None or isinstance(v, (bool, list, dict)):
        return ""
    return str(v).strip()


def _names(raw) -> list:
    """成员名单：一串名字（写成一句的按顿号、逗号拆），去空、去重。"""
    if isinstance(raw, str):
        for sep in ("，", ",", ";", "；"):
            raw = raw.replace(sep, "、")
        raw = raw.split("、")
    if not isinstance(raw, (list, tuple)):
        return []
    out: list = []
    for m in raw:
        if isinstance(m, (dict, list, bool)) or m is None:
            continue
        s = str(m).strip()
        if s and s not in out:
            out.append(s)
    return out


def _amount(a: dict, key: str = "amount"):
    """(价, 原因)。没写 = (None, "")——价先空着。"""
    raw = a.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, ""
    value = _num(raw)
    if value is None:
        return None, "价格要是数"
    if value < 0:
        return None, "价格不能是负数"
    return value, ""


def price_text(amount, unit: str) -> str:
    """一个价在句子里的写法：「1720 元/吨」；没填写「价先空着」。"""
    if amount is None:
        return "价先空着"
    return f"{_n(amount)} {unit}".strip()


def _now(amount, unit: str) -> str:
    return "还没填价" if amount is None else f"现在 {_n(amount)} {unit}".strip()


# ---------------------------------------------------------------- 对名字

def find_category(blocks, text):
    """按名字找一类：(CategoryBlock | None, 原因)。折一下再比（全角半角、大小写、空白）；对不上、重名都不猜。"""
    want = find.fold(text)
    if not want:
        return None, "没说是哪一类"
    if not blocks:
        return None, NO_TABLE
    hits = [b for b in blocks if find.fold(b.name) == want]
    if not hits:
        hits = [b for b in blocks if str(b.cat) == str(text).strip()]
    if not hits:
        hits = [b for b in blocks if find.fold(b.kind_zh) == want]
    if len(hits) == 1:
        return hits[0], ""
    if hits:
        return None, f"有 {len(hits)} 类都对得上「{text}」（{'、'.join(b.name for b in hits)}），分不清是哪一类"
    return None, f"流动价格表里没有「{text}」这一类（有：{'、'.join(b.name for b in blocks)}）"


def find_brand(block, text):
    """在一类里按名字找品牌：(BrandLine | None, "row" | "member" | "", 原因)。
    "row" = 单列着的一行；"member" = 在某一行（多半是「其他」）包含的品牌里，交回的是那一行。"""
    want = find.fold(text)
    if not want:
        return None, "", "没说是哪个品牌"
    rows = [bl for bl in block.brands if find.fold(bl.brand) == want]
    if len(rows) == 1:
        return rows[0], "row", ""
    if rows:
        return None, "", f"「{block.name}」里有 {len(rows)} 行都对得上「{text}」，分不清是哪一行"
    holders = [bl for bl in block.brands if any(find.fold(m) == want for m in bl.members)]
    if holders:
        return holders[0], "member", ""
    have = "、".join(bl.brand for bl in block.brands) or "还没有品牌"
    return None, "", f"「{block.name}」里没有「{text}」（有：{have}）"


def _member_of(line, text) -> str:
    want = find.fold(text)
    return next((m for m in line.members if find.fold(m) == want), str(text).strip())


def _taken(block, name: str, *, but: str = "") -> bool:
    for bl in block.brands:
        if bl.brand == but:
            continue
        if _same(bl.brand, name) or any(_same(m, name) for m in bl.members):
            return True
    return False


def _row_only(block, text):
    """要的是单列着的一行：(BrandLine | None, 原因)。在「其他」里的不算。"""
    line, how, why = find_brand(block, text)
    if line is None:
        return None, why
    if how == "member":
        return None, f"「{_member_of(line, text)}」在「{line.brand}」里，没有单列"
    return line, ""


def _kind_of(text: str):
    """种类：认码或中文名。(码, 原因)。"""
    text = str(text or "").strip()
    if text in B.KINDS:
        return text, ""
    for code, got in B.KINDS.items():
        if find.fold(got[0]) == find.fold(text) and text:
            return code, ""
    have = "、".join(v[0] for v in B.KINDS.values())
    return "", (f"没有「{text}」这一种材料（有：{have}）" if text else f"没说是哪一种材料（有：{have}）")


def _thick_text(lo, hi) -> str:
    lo, hi = _num(lo), _num(hi)
    if lo is None or hi is None:
        return ""
    return f"厚度 {_n(lo)}mm" if lo == hi else f"厚度 {_n(lo)} 到 {_n(hi)}mm"


# ---------------------------------------------------------------- 每一种怎么对、怎么做、演的时候怎么改那份副本
# 每个 `_op_x(blocks, a, step)`：填好 `step.said / facts`，做不了写 `step.why`；做得了交回 (do, sim)——
# `do(conn) -> (成没成, 一句)` 真做，`sim()` 在那份副本上照样改一下。

def _op_add_category(blocks, a, step):
    name = _text(a, "category")
    kind, why = _kind_of(_text(a, "kind"))
    kind_zh = B.KINDS[kind][0] if kind else _text(a, "kind")
    glass = _text(a, "glass")
    lo, hi = a.get("thickness_min"), a.get("thickness_max")
    unit = B.KINDS[kind][2] if kind else ""
    brands = []
    for one in a.get("brands") if isinstance(a.get("brands"), list) else []:
        if isinstance(one, str):
            one = {"brand": one}
        if not isinstance(one, dict):
            continue
        value, bad = _amount(one)
        brands.append({"brand": _text(one, "brand"), "amount": value, "members": _names(one.get("members")),
                       "why": bad})
    bits = [x for x in (kind_zh, glass if kind == "raw_glass" else "",
                        _thick_text(lo, hi) if kind == "raw_glass" else "") if x]
    step.said = f"给流动价格表加一类「{name or '（没给名字）'}」" + (f"（{'，'.join(bits)}）" if bits else "")
    step.facts = [("哪一类", name or "（没给）"), ("种类", kind_zh or "（没给）")]
    if kind == "raw_glass":
        step.facts += [("颜色", glass or "（没给）"), ("厚度", _thick_text(lo, hi).replace("厚度 ", "") or "（没给）")]
    if brands:
        with_price = [f"{b['brand'] or '（没给名字）'}（{price_text(b['amount'], unit)}）" for b in brands]
        step.said += "，带品牌：" + "、".join(with_price)
        step.facts.append(("带的品牌", "、".join(with_price)))
    if why:
        step.why = why
        return None
    bad = bt.category_problem(kind, name, glass=glass, thickness_min=lo, thickness_max=hi)
    if bad:
        step.why = bad.rstrip("。")
        return None
    if any(b.name == name for b in blocks):
        step.why = f"已经有「{name}」这一类了"
        return None
    seen: list = []
    for b in brands:
        if b["why"]:
            step.why = f"「{b['brand']}」的{b['why']}"
            return None
        if not b["brand"]:
            step.why = "带的品牌里有一个没给名字"
            return None
        for one in [b["brand"]] + [m for m in b["members"] if m != b["brand"]]:
            if any(_same(one, s) for s in seen):
                step.why = f"带的品牌里「{one}」写了两遍"
                return None
            seen.append(one)

    def do(conn):
        rid, said = bt.add_category(conn, kind, name, glass=glass, thickness_min=lo, thickness_max=hi)
        if rid is None:
            return False, said
        cat = next((str(r.get("cat")) for r in bt.rows(conn) if r.get("rule_id") == rid), "")
        out = [said]
        for b in brands:
            _rid, line = bt.add_brand(conn, cat, b["brand"], b["amount"], members=b["members"])
            out.append(line)
        return True, "".join(out)

    def sim():
        blk = bt.CategoryBlock(rule_id=0, cat=f"new:{name}", name=name, kind=kind, glass=glass,
                               thickness_min=_num(lo), thickness_max=_num(hi))
        for b in brands:
            blk.brands.append(bt.BrandLine(rule_id=0, brand=b["brand"], amount=b["amount"],
                                           members=[m for m in b["members"] if m != b["brand"]]))
        blocks.append(blk)
    return do, sim


def _op_edit_category(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    new_name = _text(a, "new_name")
    glass = _text(a, "glass")
    has_lo, has_hi = a.get("thickness_min") not in (None, ""), a.get("thickness_max") not in (None, "")
    changes = []
    if new_name and (blk is None or new_name != blk.name):
        changes.append(f"改名「{new_name}」")
    if glass and (blk is None or glass != blk.glass):
        changes.append(f"颜色改成{glass}")
    lo = a.get("thickness_min") if has_lo else (blk.thickness_min if blk else None)
    hi = a.get("thickness_max") if has_hi else (blk.thickness_max if blk else None)
    if (has_lo or has_hi) and (blk is None or _num(lo) != blk.thickness_min or _num(hi) != blk.thickness_max):
        changes.append(f"{_thick_text(lo, hi) or '厚度'}".replace("厚度 ", "厚度改成 "))
    step.said = f"把流动价格表「{shown}」这一类" + ("、".join(changes) if changes else "改一下（没说改什么）")
    step.facts = [("哪一类", shown)] + ([("改成", "、".join(changes))] if changes else [])
    if blk is None:
        step.why = why
        return None
    if not (new_name or glass or has_lo or has_hi):
        step.why = "没说要改什么"
        return None
    if not changes:
        step.why = UNCHANGED
        return None
    bad = bt.category_problem(blk.kind, new_name or blk.name, glass=glass or blk.glass, thickness_min=lo,
                              thickness_max=hi)
    if bad:
        step.why = bad.rstrip("。")
        return None
    if new_name and new_name != blk.name and any(b.name == new_name for b in blocks if b is not blk):
        step.why = f"已经有「{new_name}」这一类了"
        return None

    def do(conn):
        return bt.edit_category(conn, blk.cat, name=new_name or None, glass=glass or None,
                                thickness_min=lo if has_lo else ..., thickness_max=hi if has_hi else ...)

    def sim():
        if new_name:
            blk.name = new_name
        if glass:
            blk.glass = glass
        if has_lo:
            blk.thickness_min = _num(lo)
        if has_hi:
            blk.thickness_max = _num(hi)
    return do, sim


def _op_delete_category(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    step.said = f"删掉流动价格表「{shown}」这一类"
    step.facts = [("哪一类", shown)]
    if blk is None:
        step.why = why
        return None
    if blk.brands:
        each = [f"{bl.brand} {_n(bl.amount)}" if bl.amount is not None else f"{bl.brand}（没填价）"
                for bl in blk.brands]
        head = "、".join(each[:5]) + (f"等 {len(each)} 个" if len(each) > 5 else "")
        step.said += f"，连同它的 {len(each)} 个品牌：{head}"
        step.facts.append(("连同的品牌", "、".join(each)))
        if blk.unit:
            step.facts.append(("单位", blk.unit))

    def do(conn):
        return bt.delete_category(conn, blk.cat)

    def sim():
        blocks.remove(blk)
    return do, sim


def _op_add_brand(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    value, bad = _amount(a)
    members = [m for m in _names(a.get("members")) if m != brand]
    unit = blk.unit if blk else ""
    step.said = (f"给流动价格表「{shown}」这一类加一个品牌「{brand or '（没给名字）'}」，"
                 + ("价（没认出来）" if bad else ("价 " + price_text(value, unit) if value is not None else "价先空着")))
    step.facts = [("哪一类", shown), ("品牌", brand or "（没给）"), ("价格", price_text(value, unit))]
    if members:
        step.said += f"，包含：{'、'.join(members)}"
        step.facts.append(("包含", "、".join(members)))
    if blk is None:
        step.why = why
        return None
    if not brand:
        step.why = "品牌名不能空着"
        return None
    if bad:
        step.why = bad
        return None
    if _taken(blk, brand):
        step.why = f"「{blk.name}」里已经有「{brand}」了"
        return None
    clash = [m for m in members if _taken(blk, m)]
    if clash:
        step.why = f"「{'、'.join(clash)}」已经在「{blk.name}」里了，不能再算进「{brand}」"
        return None

    def do(conn):
        rid, said = bt.add_brand(conn, blk.cat, brand, value, members=members)
        return rid is not None, said

    def sim():
        blk.brands.append(bt.BrandLine(rule_id=0, brand=brand, amount=value, members=list(members)))
    return do, sim


def _op_set_members(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand") or B.OTHER
    members = _names(a.get("members"))
    line = None
    if blk is not None:
        line, why = _row_only(blk, brand)
    old = list(line.members) if line else []
    name = line.brand if line else brand
    step.said = (f"把「{shown}」里「{name}」包含的品牌改成：{'、'.join(members) or '（没有）'}"
                 + (f"（原先：{'、'.join(old) or '没有'}）" if line else ""))
    step.facts = [("哪一类", shown), ("哪一行", name), ("包含", "、".join(members) or "（没有）")]
    if line:
        step.facts.append(("原先包含", "、".join(old) or "（没有）"))
    if line is None:
        step.why = why
        return None
    if not isinstance(a.get("members"), (list, tuple, str)):
        step.why = "没给包含哪些品牌"
        return None
    if any(m == line.brand for m in members):
        step.why = f"「{line.brand}」不能包含它自己"
        return None
    clash = [m for m in members if any(bl.brand == m for bl in blk.brands if bl is not line)]
    if clash:
        step.why = f"「{'、'.join(clash)}」已经单列着，不能再算进「{line.brand}」"
        return None
    if members == old:
        step.why = UNCHANGED
        return None

    def do(conn):
        return bt.set_members(conn, line.rule_id, members)

    def sim():
        line.members = list(members)
    return do, sim


def _op_split_out(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    value, bad = _amount(a)
    line, how = None, ""
    if blk is not None:
        line, how, why = find_brand(blk, brand)
    member = _member_of(line, brand) if line is not None and how == "member" else brand
    unit = blk.unit if blk else ""
    step.said = (f"把「{member or '（没给名字）'}」从「{shown}」的「{line.brand if line and how == 'member' else B.OTHER}」"
                 f"里单列出来，" + ("价（没认出来）" if bad else ("价 " + price_text(value, unit) if value is not None
                                                             else "价先空着")))
    step.facts = [("哪一类", shown), ("单列的品牌", member or "（没给）"), ("价格", price_text(value, unit))]
    if line is not None and how == "member":
        step.said += f"（「{line.brand}」{_now(line.amount, unit)}）"
        step.facts.append((f"「{line.brand}」的价", price_text(line.amount, unit) if line.amount is not None else "未提供"))
    if line is None:
        step.why = why
        return None
    if how == "row":
        step.why = f"「{line.brand}」已经单列着"
        return None
    if bad:
        step.why = bad
        return None

    def do(conn):
        rid, said = bt.split_out(conn, line.rule_id, member, value)
        return rid is not None, said

    def sim():
        line.members = [m for m in line.members if m != member]
        blk.brands.append(bt.BrandLine(rule_id=0, brand=member, amount=value))
    return do, sim


def _op_merge_back(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    line = None
    if blk is not None:
        line, why = _row_only(blk, brand)
    name = line.brand if line else (brand or "（没给）")
    unit = blk.unit if blk else ""
    other = next((bl for bl in blk.brands if bl.brand == B.OTHER), None) if blk else None
    step.said = (f"把「{shown}」里单列的「{name}」" + (f"（{_now(line.amount, unit)}）" if line else "")
                 + f"并回「{B.OTHER}」" + (f"（{_now(other.amount, unit)}）" if other else ""))
    step.facts = [("哪一类", shown), ("并回的品牌", name)]
    if line:
        step.facts.append(("它的价", price_text(line.amount, unit) if line.amount is not None else "未提供"))
    if other:
        step.facts.append((f"「{B.OTHER}」的价", price_text(other.amount, unit) if other.amount is not None else "未提供"))
    if line is None:
        step.why = why
        return None
    if line.brand == B.OTHER:
        step.why = f"「{B.OTHER}」不能并回它自己"
        return None
    if other is None:
        step.why = f"这一类没有「{B.OTHER}」"
        return None

    def do(conn):
        return bt.merge_back(conn, line.rule_id)

    def sim():
        blk.brands.remove(line)
        if line.brand not in other.members:
            other.members.append(line.brand)
    return do, sim


def _op_set_default(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    old = blk.default if blk else ""
    picked = brand
    if blk is not None and brand:
        line, how, why = find_brand(blk, brand)
        if line is None:
            picked = ""
        else:
            picked = line.brand if how == "row" else _member_of(line, brand)
            why = ""
    if brand:
        step.said = (f"把「{shown}」的缺省品牌从「{old}」改成「{picked or brand}」" if old
                     else f"把「{shown}」的缺省品牌设成「{picked or brand}」（原先没设）")
    else:
        step.said = f"取消「{shown}」的缺省品牌" + (f"（原先是「{old}」）" if old else "")
    step.facts = [("哪一类", shown), ("缺省品牌", picked or brand or "不设"), ("原先", old or "没设")]
    if blk is None or (brand and not picked):
        step.why = why
        return None
    if picked == old:
        step.why = UNCHANGED
        return None

    def do(conn):
        return bt.set_default(conn, blk.cat, picked)

    def sim():
        blk.default = picked
        for bl in blk.brands:
            bl.is_default = bl.brand == picked
    return do, sim


def _op_rename_brand(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand, new_name = _text(a, "brand"), _text(a, "new_name")
    line = None
    if blk is not None:
        line, why = _row_only(blk, brand)
    name = line.brand if line else (brand or "（没给）")
    step.said = f"把「{shown}」里的「{name}」改名「{new_name or '（没给新名字）'}」"
    step.facts = [("哪一类", shown), ("品牌", name), ("新名字", new_name or "（没给）")]
    if line is None:
        step.why = why
        return None
    if not new_name:
        step.why = "品牌名不能空着"
        return None
    if new_name == line.brand:
        step.why = UNCHANGED
        return None
    if _taken(blk, new_name, but=line.brand):
        step.why = f"这一类里已经有「{new_name}」了"
        return None

    def do(conn):
        return bt.rename_brand(conn, line.rule_id, new_name)

    def sim():
        if blk.default == line.brand:
            blk.default = new_name
        line.brand = new_name
    return do, sim


def _op_delete_brand(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    line = None
    if blk is not None:
        line, why = _row_only(blk, brand)
    name = line.brand if line else (brand or "（没给）")
    unit = blk.unit if blk else ""
    step.said = f"删掉流动价格表「{shown}」里的品牌「{name}」" + (f"（{_now(line.amount, unit)}）" if line else "")
    step.facts = [("哪一类", shown), ("品牌", name)]
    if line:
        step.facts.append(("现在的价", price_text(line.amount, unit) if line.amount is not None else "未提供"))
        if line.members:
            step.said += f"，连同它包含的：{'、'.join(line.members)}"
            step.facts.append(("它包含", "、".join(line.members)))
    if line is None:
        step.why = why
        return None

    def do(conn):
        return bt.delete_brand(conn, line.rule_id)

    def sim():
        blk.brands.remove(line)
        if blk.default == line.brand:
            blk.default = ""
    return do, sim


def _op_move(blocks, a, step):
    blk, why = find_category(blocks, _text(a, "category"))
    shown = blk.name if blk else (_text(a, "category") or "（没给）")
    brand = _text(a, "brand")
    raw = a.get("delta")
    try:
        delta = 0 if isinstance(raw, bool) or raw in (None, "") else int(raw)
    except (TypeError, ValueError):
        delta = 0
    way = f"{'上移' if delta < 0 else '下移'} {abs(delta)} 位" if delta else "挪一下（没说挪几位）"
    line = None
    if blk is not None and brand:
        line, why = _row_only(blk, brand)
    name = line.brand if line else brand
    step.said = (f"把「{shown}」里的「{name}」{way}" if brand else f"把流动价格表「{shown}」这一类{way}")
    step.facts = [("哪一类", shown)] + ([("品牌", name)] if brand else []) + [("挪到", way)]
    if blk is None or (brand and line is None):
        step.why = why
        return None
    if not delta:
        step.why = "没说往上还是往下挪几位"
        return None
    peers = blk.brands if brand else blocks
    i = peers.index(line if brand else blk)
    j = i + delta
    if j < 0 or j >= len(peers):
        step.why = "已经到头了，挪不了这么多"
        return None
    rule_id = line.rule_id if brand else blk.rule_id

    def do(conn):
        ok, said = bt.move(conn, rule_id, delta)
        return ok, (said or (f"已把「{name}」{way}。" if brand else f"已把「{shown}」这一类{way}。")) if ok else (
            said or bt.UNCHANGED)

    def sim():
        peers[i], peers[j] = peers[j], peers[i]
    return do, sim


_OPS = {"add_category": _op_add_category, "edit_category": _op_edit_category,
        "delete_category": _op_delete_category, "add_brand": _op_add_brand, "set_members": _op_set_members,
        "split_out": _op_split_out, "merge_back": _op_merge_back, "set_default": _op_set_default,
        "rename_brand": _op_rename_brand, "delete_brand": _op_delete_brand, "move": _op_move}
#: 这一步的名字也认（模型照卡上的叫法写的）
_BY_TITLE = {title: op for op, title in TITLES.items()}


def _resolve(blocks, raw):
    """一步 → (Step, do, sim)。做不了时 do / sim 是 None。"""
    if not isinstance(raw, dict):
        return Step(op="", said="这一处认不出要做什么", why="不是一步改动"), None, None
    name = str(raw.get("op") or "").strip()
    op = name if name in _OPS else _BY_TITLE.get(name, "")
    if not op:
        have = "、".join(TITLES.values())
        return Step(op=name, said=f"「{name}」" if name else "这一处没说要做什么",
                    why=f"认不出要做哪一样（能做的：{have}）"), None, None
    step = Step(op=op, title=TITLES[op])
    got = _OPS[op](blocks, raw, step)
    if got is None or step.why:
        return step, None, None
    return step, got[0], got[1]


# ---------------------------------------------------------------- 排计划、照着做

def plan(conn, ops, *, today=None) -> list:
    """一串改动 → 每一步读成什么、做不做得了（**不写库**）。在整张表的副本上一步一步演。"""
    blocks = copy.deepcopy(bt.table(conn, today))
    out = []
    for raw in ops if isinstance(ops, (list, tuple)) else []:
        step, _do, sim = _resolve(blocks, raw)
        if sim is not None:
            sim()
        out.append(step)
    return out


def run(conn, ops, *, today=None) -> list:
    """一步一步做：[(成没成, 那一句)]。每一步照库里此刻的表重新对一次名字；做不了的写「X：没有做，原因。」。"""
    out = []
    for raw in ops if isinstance(ops, (list, tuple)) else []:
        step, do, _sim = _resolve(bt.table(conn, today), raw)
        if do is None:
            out.append((False, f"{step.said}：没有做，{step.why}。"))
            continue
        ok, said = do(conn)
        out.append((bool(ok), said if ok else f"{step.said}：没有做，{str(said or '').rstrip('。')}。"))
    return out


__all__ = ["Step", "TITLES", "find_category", "find_brand", "price_text", "plan", "run"]
