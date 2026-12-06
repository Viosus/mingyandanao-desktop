"""流动价格表的读写（2026-12-04）：材料类别 × 厂家品牌 → 价，报价页「价目表」→「流动价格」那一张表。

用户原话：「需要有一张和我给你的图片相似的表格，专门用来维护流动的价格。所有的『其他』虽然都算作一个价格，但是『其他』需要
可以展开，让用户可以写明其他里面具体包含什么品牌，未来如果有一个品牌价格变动，可以通过单独改动单列出来。」

存在哪、怎么认（零 DDL）：成本模型那本（`COST_BOOK_NAME`）里的 `price_rules`——类别行 `charge = mat_cat`、品牌行
`charge = mat_price`，格式与「这一单用哪家」的判据在 `bll/quote_core/brands.py`（报价算法那边只读不写）。这里只管写：

- 改价就地改那一行、历史记一笔（`price_updates._with_history`）；写了以后的生效日期就另加一份同样的（到那天起作数，`prices.in_force`）；
- 「其他」的成员在那一行的 `members` 里；在成员上改价 = **单列出来**（从 `members` 拿掉、另加一行带新价）；「并回其他」反过来；
- 改名、改成员、删一个品牌：同一 (类别, 品牌) 带日期的几份一起改；
- 每一行都记 `source`（1.27.0 及以前的客户端再导成本模型种子时，没有 `source` 的带 charge 行会被删掉）。

谁能改：有「维护价格」的人（管理员恒有，单机放行，`books.can_edit_prices`）；元/吨是成本价，表本身也只给他们看（调用方判）。
更改记录（change_log）不记价钱：它谁都看得到（同价表格子改价那条口径）。

调价单（`plan_notice` / `apply_notice`）：原先只改老的 `raw_glass` 格子，2026-12-04 起改投到这张表——同一类（如 8mm-12mm）
各厚度一样的价才改，不一样的不改、说原因；写的厂家是「其他」的成员就单列出来；表里没有的厂家新加一行。

纯 bll、零 Qt（铁律 9）；会上屏的话只说结果与原因（铁律 12）。电脑版、网页版、手机（经桥）同一份。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import secrets
from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.quote_core import brands as B
from bll.quote_core.prices import date_of, in_force

log = logging.getLogger(__name__)

#: 表上的列（电脑版、网页版、手机同一份）
COLUMNS = ("序号", "材料类别", "厂家品牌", "价格", "单位", "生效日期", "最近改动")
#: 几颗键与几格的名字（铁律 12：只有名字）
NAMES = {"add_brand": "加一个品牌", "add_category": "加一类", "split": "单列出来", "merge": "并回其他",
         "default": "设为缺省", "rename": "改名", "delete": "删除", "members": "其他里包含", "kind": "种类",
         "name": "名称", "glass": "颜色", "thickness_min": "厚度下限mm", "thickness_max": "厚度上限mm",
         "brand": "厂家品牌", "price": "价格", "valid_from": "生效日期", "same_as_other": "同其他",
         "default_mark": "缺省", "history": "改动记录", "up": "上移", "down": "下移"}
#: 能加的种类（照 `brands.KINDS` 的先后）
KIND_CHOICES = tuple((k, v[0]) for k, v in B.KINDS.items())
GLASS_CHOICES = ("超白", "白玻")

NOT_ALLOWED = "没有「维护价格」权限，流动价格表改不了。"
NO_ROW = "流动价格表里没有这一行。"
UNCHANGED = "和原来一样，没有改。"
#: 种子 / 程序加的行的来历
SOURCE_EDIT = "edit"
SOURCE_SEED = "seed"


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(str(value).replace(",", "").replace("，", "").strip())
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def _fmt(value) -> str:
    return fmt_num(value, 4) or "未提供"


def _cond(raw) -> dict:
    try:
        got = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _today() -> _dt.date:
    from bll import clock

    return clock.now().date()


def _allowed() -> bool:
    from bll.pricing.books import can_edit_prices

    return can_edit_prices()


# ---------------------------------------------------------------- 读

def _book(conn) -> int | None:
    from bll.pricing.price_updates import cost_book_id

    return cost_book_id(conn)


def rows(conn) -> list[dict]:
    """成本模型那本里流动价格表的全部行（类别行与品牌行，含带日期的几份）：条件 + amount + rule_id。"""
    book = _book(conn)
    if book is None:
        return []
    out = []
    for r in conn.execute("SELECT id, name, kind, amount, condition_json FROM price_rules"
                          " WHERE price_book_id = ? AND enabled = 1 ORDER BY id", (book,)):
        r = dict(r)
        cond = _cond(r.get("condition_json"))
        if cond.get("charge") not in (B.MAT_CAT, B.MAT_PRICE):
            continue
        cell = dict(cond)
        cell.update(amount=r.get("amount"), unit=r.get("kind"), rule_id=int(r["id"]))
        out.append(cell)
    return out


@dataclass
class BrandLine:
    rule_id: int
    brand: str
    amount: float | None = None
    members: list = field(default_factory=list)
    valid_from: str = ""
    later: list = field(default_factory=list)       # 以后生效的几份 [(日期, 价)]
    history: list = field(default_factory=list)     # 改动记录（新的在前）
    is_default: bool = False


@dataclass
class CategoryBlock:
    rule_id: int
    cat: str
    name: str
    kind: str
    glass: str = ""
    thickness_min: float | None = None
    thickness_max: float | None = None
    default: str = ""
    brands: list = field(default_factory=list)

    @property
    def unit(self) -> str:
        return B.KINDS.get(self.kind, ("", "", ""))[2]

    @property
    def kind_zh(self) -> str:
        return B.KINDS.get(self.kind, (self.kind,))[0]


def history_lines(cell: dict) -> list[str]:
    from bll.pricing.price_updates import history_lines as hl

    return hl(cell)


def table(conn, today: _dt.date | None = None) -> list[CategoryBlock]:
    """整张表：一类一块、块里一个品牌一行（今天作数的那一份；以后生效的几份挂在 `later`）。"""
    today = today or _today()
    all_rows = rows(conn)
    live = in_force(all_rows, today) or []
    live_ids = {c["rule_id"] for c in live}
    out = []
    for cat_row in B.categories(all_rows):
        cat = str(cat_row.get("cat") or "")
        blk = CategoryBlock(rule_id=cat_row["rule_id"], cat=cat, name=B.category_name(cat_row),
                            kind=str(cat_row.get("kind") or ""), glass=str(cat_row.get("glass") or ""),
                            thickness_min=_num(cat_row.get("thickness_min")),
                            thickness_max=_num(cat_row.get("thickness_max")),
                            default=str(cat_row.get("default") or "").strip())
        seen: set = set()
        for r in B.brand_rows(all_rows, cat):
            brand = str(r.get("brand") or "").strip()
            if brand in seen:
                continue
            copies = [c for c in B.brand_rows(all_rows, cat) if str(c.get("brand") or "").strip() == brand]
            cur = next((c for c in copies if c["rule_id"] in live_ids), None)
            if cur is None:                       # 只有以后生效的：先摆最早那一份
                cur = sorted(copies, key=date_of)[0]
            seen.add(brand)
            later = sorted((date_of(c), _num(c.get("amount"))) for c in copies
                           if date_of(c) and date_of(c) > today.isoformat())
            blk.brands.append(BrandLine(rule_id=cur["rule_id"], brand=brand, amount=_num(cur.get("amount")),
                                        members=B.members(cur), valid_from=date_of(cur), later=later,
                                        history=history_lines(cur), is_default=(brand == blk.default)))
        out.append(blk)
    return out


def flat_rows(blocks: list[CategoryBlock], *, expanded: set | None = None, query: str = "") -> list[dict]:
    """表上一行一行（电脑版、网页版、手机同一份）：{kind: cat|brand|member, cat, rule_id, brand, cells（照 COLUMNS）}。

    类别那一格只在每一类第一行写；「其他」展开时成员一行一行摆在它下面、价格写「同其他」。

    `query`（2026-12-06 搜条目，判据 `bll/pricing/find.py`）：只留搜得到的行。搜的是类别名、种类（原片 / 胶片PVB…）、
    品牌名、「其他」的成员名（不搜价：不然双击改完价那一行自己就消失了）；空格隔开的几个词都要有。
    - 品牌行摆不摆：看「类别名 + 品牌名」对不对得上，或者它有成员对得上；
    - **类别名写在摆出来的第一行**（那一类原来的第一行被筛掉了，名字不能跟着丢）；**序号照原表**，不重排；
    - 「其他」自己没对上、是成员被搜到的：那一行照摆，下面只摆搜到的那几个成员（行上带 `hit: True`），
      **不动 `expanded`**——清掉搜索词就回到原来收着 / 展开的样子；
    - 「其他」那一行自己对上的：成员照旧只在展开着时摆、摆全部；
    - 还没有品牌的空类别，类别名对上才摆。"""
    from bll.pricing import find

    expanded = set(expanded or ())
    want = find.terms(query)
    out = []
    n = 0
    for blk in blocks:
        first = True
        if not blk.brands:
            n += 1
            if not find.hit([blk.name, blk.kind_zh], want):
                continue
            out.append({"kind": "cat", "cat": blk.cat, "rule_id": blk.rule_id, "brand": "",
                        "cells": (str(n), blk.name, "", "", blk.unit, "", "")})
            continue
        for bl in blk.brands:
            n += 1
            own = find.hit([blk.name, blk.kind_zh, bl.brand], want)
            found = [] if own else [m for m in bl.members if find.hit([blk.name, blk.kind_zh, m], want)]
            if not own and not found:
                continue
            name = bl.brand + (f"（{NAMES['default_mark']}）" if bl.is_default else "")
            when = bl.valid_from or ""
            if bl.later:
                when = (when + "；" if when else "") + "、".join(f"{d} 起 {_fmt(v)}" for d, v in bl.later)
            out.append({"kind": "brand", "cat": blk.cat, "rule_id": bl.rule_id, "brand": bl.brand,
                        "members": list(bl.members), "is_other": bl.brand == B.OTHER,
                        "cells": (str(n), blk.name if first else "", name, _fmt(bl.amount) if bl.amount is not None
                                  else "未提供", blk.unit, when, bl.history[0] if bl.history else "")})
            first = False
            if found:
                for m in found:
                    out.append({"kind": "member", "cat": blk.cat, "rule_id": bl.rule_id, "brand": m, "hit": True,
                                "cells": ("", "", f"　{m}", NAMES["same_as_other"], blk.unit, "", "")})
            elif bl.members and bl.rule_id in expanded:
                for m in bl.members:
                    out.append({"kind": "member", "cat": blk.cat, "rule_id": bl.rule_id, "brand": m,
                                "cells": ("", "", f"　{m}", NAMES["same_as_other"], blk.unit, "", "")})
    return out


def choices(cells: list[dict] | None, cats: list[str] | None = None) -> list[dict]:
    """报价页「品牌」那一行：每一类 {cat, name, kind, brands（能选的名字，「其他」的成员写在后面）, default}。
    只有名字、没有价（看价权限不够的人也能选品牌）。`cats` 给了只摆那几类。"""
    out = []
    for cat_row in B.categories(cells):
        cat = str(cat_row.get("cat") or "")
        if cats is not None and cat not in cats:
            continue
        out.append({"cat": cat, "name": B.category_name(cat_row), "kind": str(cat_row.get("kind") or ""),
                    "kind_zh": B.KINDS.get(str(cat_row.get("kind") or ""), ("",))[0],
                    "brands": B.brand_names(cells, cat), "default": str(cat_row.get("default") or "").strip(),
                    "others": {m: B.OTHER for r in B.brand_rows(cells, cat) for m in B.members(r)}})
    return out


def used_categories(cells: list[dict] | None, cost_params: dict | None, configs: list[str]) -> list[dict]:
    """这几条配置用到流动价格表的哪几类（照表上的先后），每一类同 `choices` 那样一份。

    原片按颜色（没写按本厂参数「没写颜色按」）+ 计价厚度（薄于阀门的按阀门）落类；PVB、SGP、间隔条（铝条 / 不锈钢 / 暖边）、
    结构胶（有中空就要）按种类落那一种的第一类。配置读不出、厚于「交给人」那道阀门的那一条不算。"""
    from bll.quote_core.cost import THICK_MANUAL_DEFAULT, THIN_AS_DEFAULT, threshold, unnamed_glass
    from bll.quote_core.layers import parse_layers

    if not cells or not B.has_table(cells):
        return []
    thin = threshold(cost_params, "thin_as_mm", THIN_AS_DEFAULT)
    thick = threshold(cost_params, "thick_manual_above_mm", THICK_MANUAL_DEFAULT)
    unnamed = unnamed_glass(cost_params)
    want: set = set()
    for cfg in configs or []:
        layers = parse_layers(cfg)
        if layers.problems or layers.supplied:
            continue
        if thick is not None and any((_num(p.thickness_mm) or 0) > float(thick) for p in layers.panes):
            continue
        for p in layers.panes:
            t = _num(p.thickness_mm)
            if thin is not None and t is not None and t < float(thin):
                t = float(thin)
            row = B.category_for(cells, "raw_glass", glass=p.glass if p.glass_said else unnamed, thickness=t)
            if row is not None:
                want.add(str(row.get("cat")))
        for f in layers.films:
            row = B.category_for(cells, "sgp" if f.kind == "SGP" else "pvb")
            if row is not None:
                want.add(str(row.get("cat")))
        for sp in layers.spacers:
            for kind in (B.SPACER_KIND.get(sp.kind, "spacer_alu"), "sealant"):
                row = B.category_for(cells, kind)
                if row is not None:
                    want.add(str(row.get("cat")))
    return choices(cells, [c for c in (str(r.get("cat")) for r in B.categories(cells)) if c in want])


# ---------------------------------------------------------------- 写

def _insert(conn, book: int, name: str, kind: str, amount, cond: dict) -> int:
    cond.setdefault("source", SOURCE_EDIT)
    cur = conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                       " VALUES(?,?,?,?,?,1,0,?)",
                       (book, name, kind, amount, json.dumps(cond, ensure_ascii=False), "流动价格表"))
    return int(cur.lastrowid)


def _update(conn, rule_id: int, cond: dict, *, amount=..., name: str | None = None) -> None:
    sets, args = ["condition_json = ?"], [json.dumps(cond, ensure_ascii=False)]
    if amount is not ...:
        sets.append("amount = ?")
        args.append(amount)
    if name is not None:
        sets.append("name = ?")
        args.append(name)
    args.append(int(rule_id))
    conn.execute(f"UPDATE price_rules SET {', '.join(sets)} WHERE id = ?", args)


def _row_name(cat_row: dict, brand: str = "") -> str:
    head = f"流动价格表 · {B.category_name(cat_row)}"
    return f"{head} · {brand}" if brand else head


def _cat_row(all_rows: list[dict], cat: str) -> dict | None:
    return next((r for r in all_rows if r.get("charge") == B.MAT_CAT and str(r.get("cat")) == str(cat)), None)


def _copies(all_rows: list[dict], cat: str, brand: str) -> list[dict]:
    return [r for r in all_rows if r.get("charge") == B.MAT_PRICE and str(r.get("cat")) == str(cat)
            and str(r.get("brand") or "").strip() == brand]


def _next_seq(all_rows: list[dict], charge: str, cat: str = "") -> int:
    vals = [_num(r.get("seq")) or 0 for r in all_rows if r.get("charge") == charge
            and (not cat or str(r.get("cat")) == str(cat))]
    return int(max(vals or [0])) + 1


def _with_history(cond: dict, old, new, note: str = "") -> dict:
    from bll.pricing.price_updates import _with_history as wh  # noqa: PLC2701 - 同一份历史写法

    return wh(cond, old, new, note)


def _taken(all_rows: list[dict], cat: str, name: str, *, but: str = "") -> bool:
    want = B._fold(name)
    for r in all_rows:
        if r.get("charge") != B.MAT_PRICE or str(r.get("cat")) != str(cat):
            continue
        if str(r.get("brand") or "").strip() == but:
            continue
        if B._fold(r.get("brand")) == want or any(B._fold(m) == want for m in B.members(r)):
            return True
    return False


def category_problem(kind: str, name: str, *, glass: str = "", thickness_min=None, thickness_max=None) -> str:
    """加 / 改一类之前核（不连库）：空串 = 可以。"""
    if kind not in B.KINDS:
        return "没有这一种材料。"
    if not str(name or "").strip():
        return "名称不能空着。"
    if kind == "raw_glass":
        if glass not in GLASS_CHOICES:
            return "原片要选超白还是白玻。"
        lo, hi = _num(thickness_min), _num(thickness_max)
        if lo is None or hi is None:
            return "原片要写厚度下限和上限。"
        if lo <= 0 or hi <= 0:
            return "厚度要大于 0。"
        if lo > hi:
            return "厚度下限大于上限。"
    return ""


def add_category(conn, kind: str, name: str, *, glass: str = "", thickness_min=None, thickness_max=None,
                 source: str = SOURCE_EDIT) -> tuple[int | None, str]:
    """加一类。回 (编号, 一句)。"""
    if not _allowed():
        return None, NOT_ALLOWED
    why = category_problem(kind, name, glass=glass, thickness_min=thickness_min, thickness_max=thickness_max)
    if why:
        return None, why
    from bll.pricing.company_params import ensure_cost_book

    book = ensure_cost_book(conn)
    all_rows = rows(conn)
    if any(B.category_name(c) == str(name).strip() for c in B.categories(all_rows)):
        conn.rollback()
        return None, f"已经有「{str(name).strip()}」这一类了。"
    cond = {"charge": B.MAT_CAT, "cat": "c" + secrets.token_hex(4), "kind": kind, "name": str(name).strip(),
            "seq": _next_seq(all_rows, B.MAT_CAT), "source": source}
    if kind == "raw_glass":
        cond.update(glass=glass, thickness_min=_int_or(thickness_min), thickness_max=_int_or(thickness_max))
    cond = _with_history(cond, None, None, "新加这一类")
    rid = _insert(conn, book, _row_name(cond), B.MAT_CAT, None, cond)
    conn.commit()
    return rid, f"已加一类「{cond['name']}」。"


def _int_or(v):
    n = _num(v)
    if n is None:
        return None
    return int(n) if n == int(n) else n


def edit_category(conn, cat: str, *, name: str | None = None, glass: str | None = None, thickness_min=...,
                  thickness_max=...) -> tuple[bool, str]:
    """改一类的名称（原片还有颜色与厚度区间）。存下的报价按 `cat` 认，改名不影响。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _cat_row(all_rows, cat)
    if row is None:
        return False, NO_ROW
    cond = {k: v for k, v in row.items() if k not in ("amount", "unit", "rule_id")}
    new = dict(cond)
    if name is not None:
        new["name"] = str(name).strip()
    if glass is not None:
        new["glass"] = glass
    if thickness_min is not ...:
        new["thickness_min"] = _int_or(thickness_min)
    if thickness_max is not ...:
        new["thickness_max"] = _int_or(thickness_max)
    why = category_problem(str(new.get("kind") or ""), new.get("name") or "", glass=str(new.get("glass") or ""),
                           thickness_min=new.get("thickness_min"), thickness_max=new.get("thickness_max"))
    if why:
        return False, why
    if new == cond:
        return False, UNCHANGED
    if new.get("name") != cond.get("name") and any(B.category_name(c) == new["name"] for c in B.categories(all_rows)
                                                   if c["rule_id"] != row["rule_id"]):
        return False, f"已经有「{new['name']}」这一类了。"
    new = _with_history(new, None, None, "改了这一类")
    _update(conn, row["rule_id"], new, name=_row_name(new))
    conn.commit()
    return True, f"已改「{new['name']}」。"


def delete_category(conn, cat: str) -> tuple[bool, str]:
    """删一类连同它的品牌。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _cat_row(all_rows, cat)
    if row is None:
        return False, NO_ROW
    ids = [row["rule_id"]] + [r["rule_id"] for r in all_rows if r.get("charge") == B.MAT_PRICE
                              and str(r.get("cat")) == str(cat)]
    conn.execute(f"DELETE FROM price_rules WHERE id IN ({','.join('?' * len(ids))})", ids)
    conn.commit()
    return True, f"已删「{B.category_name(row)}」。"


def add_brand(conn, cat: str, brand: str, amount=None, *, members: list | None = None,
              source: str = SOURCE_EDIT) -> tuple[int | None, str]:
    """往一类里加一个品牌（价可以先空着）。同一类里品牌名唯一（含「其他」的成员）。"""
    if not _allowed():
        return None, NOT_ALLOWED
    brand = str(brand or "").strip()
    if not brand:
        return None, "品牌名不能空着。"
    all_rows = rows(conn)
    row = _cat_row(all_rows, cat)
    if row is None:
        return None, NO_ROW
    if _taken(all_rows, cat, brand):
        return None, f"「{B.category_name(row)}」里已经有「{brand}」了。"
    clash = [str(m).strip() for m in members or [] if str(m).strip() and _taken(all_rows, cat, str(m).strip())]
    if clash:
        return None, f"「{'、'.join(clash)}」已经在「{B.category_name(row)}」里了，不能再算进「{brand}」。"
    value = None
    if amount is not None and str(amount).strip() != "":
        value = _num(amount)
        if value is None:
            return None, "价格要是数。"
        if value < 0:
            return None, "价格不能是负数。"
    book = _book(conn)
    cond = {"charge": B.MAT_PRICE, "cat": str(cat), "brand": brand, "seq": _next_seq(all_rows, B.MAT_PRICE, cat),
            "source": source}
    mems = [m for m in (members or []) if str(m).strip() and str(m).strip() != brand]
    if mems:
        cond["members"] = list(dict.fromkeys(str(m).strip() for m in mems))
    cond = _with_history(cond, None, value, "新加")
    rid = _insert(conn, book, _row_name(row, brand), B.KINDS[str(row.get("kind"))][1], value, cond)
    conn.commit()
    return rid, f"已在「{B.category_name(row)}」里加「{brand}」。"


def _brand_row(all_rows: list[dict], rule_id: int) -> dict | None:
    return next((r for r in all_rows if r.get("charge") == B.MAT_PRICE and r["rule_id"] == int(rule_id)), None)


def edit_price(conn, rule_id: int, amount, *, valid_from: str = "", note: str = "",
               today: _dt.date | None = None) -> tuple[bool, str]:
    """改一个品牌的价。没写日期或日期不晚于今天：就地改、历史记一笔；日期在以后：另加一份到那天起作数。
    `amount` 空着 = 清掉这一格的价（之后报价用到它就算不出）。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return False, NO_ROW
    cat_row = _cat_row(all_rows, row.get("cat")) or {}
    value = None
    if amount is not None and str(amount).strip() != "":
        value = _num(amount)
        if value is None:
            return False, "价格要是数。"
        if value < 0:
            return False, "价格不能是负数。"
    when = str(valid_from or "").strip()[:10]
    if when:
        try:
            when = _dt.date.fromisoformat(when).isoformat()
        except ValueError:
            return False, f"生效日期「{valid_from}」认不出（要写成 2026-12-10 这样）。"
    day = (today or _today()).isoformat()
    brand = str(row.get("brand") or "")
    label = f"{B.category_name(cat_row)} {brand}"
    old = _num(row.get("amount"))
    if when and when > day:
        if value is None:
            return False, "以后生效的价不能空着。"
        cond = {k: v for k, v in row.items() if k not in ("amount", "unit", "rule_id", "history", "valid_from")}
        cond["valid_from"] = when
        cond = _with_history(cond, old, value, note or "到日子生效")
        _insert(conn, _book(conn), _row_name(cat_row, brand), str(row.get("unit") or ""), value, cond)
        conn.commit()
        return True, f"已记下「{label}」{when} 起 {_fmt(value)}。"
    if (old is None and value is None) or (old is not None and value is not None and abs(old - value) < 1e-9):
        return False, UNCHANGED
    cond = {k: v for k, v in row.items() if k not in ("amount", "unit", "rule_id")}
    cond = _with_history(cond, old, value, "；".join(x for x in (note, f"{when} 起" if when else "") if x))
    cond.setdefault("source", SOURCE_EDIT)
    _update(conn, row["rule_id"], cond, amount=value)
    conn.commit()
    return True, f"已把「{label}」从 {_fmt(old)} 改成 {_fmt(value)}。"


def _rewrite_copies(conn, copies: list[dict], change) -> None:
    for c in copies:
        cond = {k: v for k, v in c.items() if k not in ("amount", "unit", "rule_id")}
        change(cond)
        _update(conn, c["rule_id"], cond)


def set_members(conn, rule_id: int, members: list) -> tuple[bool, str]:
    """改「其他」那一行包含哪些品牌（同一 (类别, 品牌) 带日期的几份一起改）。成员不许和这一类别的行重名。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return False, NO_ROW
    cat, brand = str(row.get("cat")), str(row.get("brand") or "").strip()
    mems = list(dict.fromkeys(str(m).strip() for m in members or [] if str(m).strip()))
    if brand in mems:
        return False, f"「{brand}」不能包含它自己。"
    others = {str(r.get("brand") or "").strip() for r in all_rows if r.get("charge") == B.MAT_PRICE
              and str(r.get("cat")) == cat and str(r.get("brand") or "").strip() != brand}
    clash = [m for m in mems if m in others]
    if clash:
        return False, f"「{'、'.join(clash)}」已经单列着，不能再算进「{brand}」。"
    if mems == B.members(row):
        return False, UNCHANGED

    def change(cond):
        if mems:
            cond["members"] = mems
        else:
            cond.pop("members", None)
    _rewrite_copies(conn, _copies(all_rows, cat, brand), change)
    conn.commit()
    return True, f"「{brand}」现在包含：{'、'.join(mems) or '（没有）'}。"


def split_out(conn, rule_id: int, member: str, amount=None) -> tuple[int | None, str]:
    """把「其他」里的一个品牌单列成自己的一行（价可以带上；不带就先空着）。回 (新那一行的编号, 一句)。"""
    if not _allowed():
        return None, NOT_ALLOWED
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return None, NO_ROW
    member = str(member or "").strip()
    if member not in B.members(row):
        return None, f"「{row.get('brand')}」里没有「{member}」。"
    value = None
    if amount is not None and str(amount).strip() != "":
        value = _num(amount)
        if value is None:
            return None, "价格要是数。"
        if value < 0:
            return None, "价格不能是负数。"
    cat, brand = str(row.get("cat")), str(row.get("brand") or "").strip()
    cat_row = _cat_row(all_rows, cat) or {}

    def change(cond):
        left = [m for m in B.members(cond) if m != member]
        if left:
            cond["members"] = left
        else:
            cond.pop("members", None)
        cond.update(_with_history(cond, None, None, f"拆出「{member}」"))
    _rewrite_copies(conn, _copies(all_rows, cat, brand), change)
    cond = {"charge": B.MAT_PRICE, "cat": cat, "brand": member, "seq": _next_seq(all_rows, B.MAT_PRICE, cat),
            "source": SOURCE_EDIT}
    cond = _with_history(cond, _num(row.get("amount")), value, f"从「{brand}」拆出")
    rid = _insert(conn, _book(conn), _row_name(cat_row, member), str(row.get("unit") or ""), value, cond)
    conn.commit()
    return rid, f"已把「{member}」从「{brand}」里单列出来。"


def merge_back(conn, rule_id: int) -> tuple[bool, str]:
    """把单列出来的一个品牌并回这一类的「其他」（它自己那一行连同带日期的几份删掉）。这一类没有「其他」就说一句。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return False, NO_ROW
    cat, brand = str(row.get("cat")), str(row.get("brand") or "").strip()
    if brand == B.OTHER:
        return False, "「其他」不能并回它自己。"
    others = _copies(all_rows, cat, B.OTHER)
    if not others:
        return False, "这一类没有「其他」。"

    def change(cond):
        cond["members"] = list(dict.fromkeys(B.members(cond) + [brand]))
        cond.update(_with_history(cond, None, None, f"并回「{brand}」"))
    _rewrite_copies(conn, others, change)
    ids = [c["rule_id"] for c in _copies(all_rows, cat, brand)]
    conn.execute(f"DELETE FROM price_rules WHERE id IN ({','.join('?' * len(ids))})", ids)
    cat_row = _cat_row(all_rows, cat)
    if cat_row is not None and str(cat_row.get("default") or "") == brand:
        cond = {k: v for k, v in cat_row.items() if k not in ("amount", "unit", "rule_id")}
        cond["default"] = brand            # 缺省照旧是这个名字：它现在算「其他」的成员，报价照样认得
        _update(conn, cat_row["rule_id"], cond)
    conn.commit()
    return True, f"已把「{brand}」并回「其他」。"


def set_default(conn, cat: str, brand: str) -> tuple[bool, str]:
    """这一类的缺省品牌（报价没选时用它）。空串 = 不设缺省。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _cat_row(all_rows, cat)
    if row is None:
        return False, NO_ROW
    brand = str(brand or "").strip()
    if brand and brand not in B.brand_names(all_rows, cat):
        return False, f"「{B.category_name(row)}」里没有「{brand}」。"
    if str(row.get("default") or "").strip() == brand:
        return False, UNCHANGED
    cond = {k: v for k, v in row.items() if k not in ("amount", "unit", "rule_id")}
    if brand:
        cond["default"] = brand
    else:
        cond.pop("default", None)
    _update(conn, row["rule_id"], cond)
    conn.commit()
    return True, (f"「{B.category_name(row)}」缺省用「{brand}」。" if brand else f"「{B.category_name(row)}」不设缺省。")


def rename_brand(conn, rule_id: int, name: str) -> tuple[bool, str]:
    """改一个品牌的名字（带日期的几份一起改；缺省是它时缺省跟着改）。"""
    if not _allowed():
        return False, NOT_ALLOWED
    name = str(name or "").strip()
    if not name:
        return False, "品牌名不能空着。"
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return False, NO_ROW
    cat, brand = str(row.get("cat")), str(row.get("brand") or "").strip()
    if name == brand:
        return False, UNCHANGED
    if _taken(all_rows, cat, name, but=brand):
        return False, f"这一类里已经有「{name}」了。"
    cat_row = _cat_row(all_rows, cat) or {}
    for c in _copies(all_rows, cat, brand):
        cond = {k: v for k, v in c.items() if k not in ("amount", "unit", "rule_id")}
        cond["brand"] = name
        _update(conn, c["rule_id"], cond, name=_row_name(cat_row, name))
    if cat_row and str(cat_row.get("default") or "") == brand:
        cond = {k: v for k, v in cat_row.items() if k not in ("amount", "unit", "rule_id")}
        cond["default"] = name
        _update(conn, cat_row["rule_id"], cond)
    conn.commit()
    return True, f"已把「{brand}」改名「{name}」。"


def delete_brand(conn, rule_id: int) -> tuple[bool, str]:
    """删一个品牌（带日期的几份一起删；缺省是它时这一类不再有缺省）。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = _brand_row(all_rows, rule_id)
    if row is None:
        return False, NO_ROW
    cat, brand = str(row.get("cat")), str(row.get("brand") or "").strip()
    ids = [c["rule_id"] for c in _copies(all_rows, cat, brand)]
    conn.execute(f"DELETE FROM price_rules WHERE id IN ({','.join('?' * len(ids))})", ids)
    cat_row = _cat_row(all_rows, cat)
    if cat_row is not None and str(cat_row.get("default") or "") == brand:
        cond = {k: v for k, v in cat_row.items() if k not in ("amount", "unit", "rule_id")}
        cond.pop("default", None)
        _update(conn, cat_row["rule_id"], cond)
    conn.commit()
    return True, f"已删「{brand}」。"


def move(conn, rule_id: int, delta: int) -> tuple[bool, str]:
    """上移 / 下移一行（类别行在类别之间挪，品牌行在这一类里挪）。"""
    if not _allowed():
        return False, NOT_ALLOWED
    all_rows = rows(conn)
    row = next((r for r in all_rows if r["rule_id"] == int(rule_id)), None)
    if row is None:
        return False, NO_ROW
    if row.get("charge") == B.MAT_CAT:
        peers = B.categories(all_rows)
    else:
        seen, peers = set(), []
        for r in B.brand_rows(all_rows, row.get("cat")):
            b = str(r.get("brand") or "").strip()
            if b not in seen:
                seen.add(b)
                peers.append(r)
    keys = [p["rule_id"] for p in peers]
    i = keys.index(row["rule_id"]) if row["rule_id"] in keys else -1
    j = i + int(delta)
    if i < 0 or j < 0 or j >= len(peers):
        return False, UNCHANGED
    peers[i], peers[j] = peers[j], peers[i]
    for n, p in enumerate(peers, 1):
        targets = ([p] if p.get("charge") == B.MAT_CAT
                   else _copies(all_rows, p.get("cat"), str(p.get("brand") or "").strip()))
        _rewrite_copies(conn, targets, lambda cond, n=n: cond.__setitem__("seq", n))
    conn.commit()
    return True, ""


# ---------------------------------------------------------------- 种子（`tools/seed_brand_table.py`）

def seed(conn, spec: list[dict]) -> tuple[int, str]:
    """照一份表建流动价格表（价格全空、不设缺省）。已经有同名的类别不重复建。只在用户点头后由工具跑。

    `spec` 每一类：{kind, name, glass?, thickness_min?, thickness_max?, brands: [名字…], other_members?: [...]}。"""
    if not _allowed():
        return 0, NOT_ALLOWED
    made = 0
    for blk in spec:
        all_rows = rows(conn)
        have = next((c for c in B.categories(all_rows) if B.category_name(c) == blk["name"]), None)
        if have is None:
            rid, said = add_category(conn, blk["kind"], blk["name"], glass=blk.get("glass", ""),
                                     thickness_min=blk.get("thickness_min"), thickness_max=blk.get("thickness_max"),
                                     source=SOURCE_SEED)
            if rid is None:
                return made, said
            made += 1
            all_rows = rows(conn)
            have = _cat_row(all_rows, next(c for c in B.categories(all_rows) if c["rule_id"] == rid)["cat"])
        for brand in blk.get("brands") or []:
            if _taken(rows(conn), have["cat"], brand):
                continue
            mems = blk.get("other_members") if brand == B.OTHER else None
            add_brand(conn, have["cat"], brand, None, members=mems, source=SOURCE_SEED)
    return made, f"建了 {made} 类。"


# ---------------------------------------------------------------- 调价单（2026-12-04 起改投到这张表）

@dataclass
class NoticeLine:
    """调价单读出来的一行 → 改流动价格表哪一行。"""
    text: str = ""
    label: str = ""
    action: str = ""           # update / dated / new / split / ""（做不了，见 why）
    rule_id: int | None = None
    cat: str = ""
    brand: str = ""
    old: float | None = None
    new: float | None = None
    valid_from: str = ""
    why: str = ""

    def line(self) -> str:
        if not self.action:
            return f"{self.label or self.text or '这一行'}：{self.why}"
        when = f"（{self.valid_from} 起）" if self.valid_from else ""
        if self.action == "new":
            return f"{self.label}：新加 {_fmt(self.new)}{when}"
        if self.action == "split":
            return f"{self.label}：从「其他」单列出来，{_fmt(self.new)}{when}"
        return f"{self.label}：{_fmt(self.old)} 改成 {_fmt(self.new)}{when}"


def _match_brand(all_rows: list[dict], cat: str, supplier: str) -> tuple[str, str]:
    """调价单写的厂家（「山东金晶」）对上这一类里的哪一个品牌名（「金晶」）：(名字, 行 / 成员 / "")。"""
    sup = str(supplier or "").strip()
    if not sup:
        return "", ""
    names = B.brand_names(all_rows, cat)
    rows_ = [str(r.get("brand") or "").strip() for r in B.brand_rows(all_rows, cat)]
    exact = [n for n in names if B._fold(n) == B._fold(sup)]
    hits = exact or [n for n in names if n != B.OTHER and (B._fold(n) in B._fold(sup) or B._fold(sup) in B._fold(n))]
    if len(hits) != 1:
        return "", ""
    return hits[0], ("row" if hits[0] in rows_ else "member")


def plan_notice(all_rows: list[dict], changes, *, today: _dt.date) -> list[NoticeLine]:
    """调价单的改动（`price_updates.Change`：原片颜色 + 厚度 + 厂家 + 新价 / 涨跌 + 日期）→ 流动价格表怎么改（不写库）。"""
    live = in_force(all_rows, today) or []
    day = today.isoformat()
    groups: dict = {}
    out: list[NoticeLine] = []
    for ch in changes:
        t = _num(ch.thickness_mm)
        cat_row = B.category_for(all_rows, "raw_glass", glass=ch.glass, thickness=t) if t is not None else None
        if cat_row is None:
            out.append(NoticeLine(text=ch.text, label=f"{fmt_num(t, 1) if t else ''}mm{ch.glass}原片",
                                  why="流动价格表里没有这一类原片"))
            continue
        key = (str(cat_row.get("cat")), str(ch.supplier or "").strip(), str(ch.valid_from or ""))
        groups.setdefault(key, (cat_row, []))[1].append(ch)
    for (cat, sup, when), (cat_row, chs) in groups.items():
        cname = B.category_name(cat_row)
        text = "；".join(dict.fromkeys(c.text for c in chs if c.text))
        when = str(when or "").strip()[:10]
        if when:
            try:
                when = _dt.date.fromisoformat(when).isoformat()
            except ValueError:
                out.append(NoticeLine(text=text, label=cname, why=f"生效日期「{when}」认不出"))
                continue
        brand, how = _match_brand(all_rows, cat, sup)
        if not sup:
            names = B.brand_names(all_rows, cat)
            if len(names) == 1:
                brand, how = names[0], "row"
            else:
                out.append(NoticeLine(text=text, label=cname, why="没写是哪一家，这一类有好几家"))
                continue
        label = f"{cname} {brand or sup}"
        live_row = None
        if how == "row":
            live_row = next((r for r in live if r.get("charge") == B.MAT_PRICE and str(r.get("cat")) == cat
                             and str(r.get("brand") or "").strip() == brand), None)
        elif how == "member":
            live_row = next((r for r in live if r.get("charge") == B.MAT_PRICE and str(r.get("cat")) == cat
                             and brand in B.members(r)), None)
        old = _num(live_row.get("amount")) if live_row is not None else None
        news = set()
        for c in chs:
            if c.amount is not None:
                news.add(round(float(c.amount), 4))
            elif c.delta is not None and old is not None:
                news.add(round(old + float(c.delta), 4))
        if not news:
            out.append(NoticeLine(text=text, label=label, why="现在没有价，涨跌多少算不出新价"))
            continue
        if len(news) > 1:
            out.append(NoticeLine(text=text, label=label,
                                  why=f"表里「{cname}」是一个价，通知里分了 {len(news)} 个价"))
            continue
        new = news.pop()
        if new <= 0:
            out.append(NoticeLine(text=text, label=label, why="原片价要大于 0"))
            continue
        line = NoticeLine(text=text, label=label, cat=cat, brand=brand or sup, old=old, new=new, valid_from=when)
        if how == "row" and live_row is not None:
            line.rule_id = int(live_row["rule_id"])
            if when and when > day:
                line.action = "dated"
            elif old is not None and abs(old - new) < 1e-9:
                line.why = "和现在的价一样"
            else:
                line.action = "update"
        elif how == "member" and live_row is not None:
            line.rule_id, line.action = int(live_row["rule_id"]), "split"
        else:
            line.action = "new"
        out.append(line)
    return out


def apply_notice(conn, planned: list[NoticeLine], *, note: str = "调价单") -> tuple[int, str]:
    """照 `plan_notice` 的结果写库（只写有 action 的）。回 (改了几行, 一句)。"""
    if not _allowed():
        return 0, NOT_ALLOWED
    todo = [p for p in planned if p.action]
    if not todo:
        return 0, "没有要改的。"
    n = 0
    for p in todo:
        if p.action in ("update", "dated"):
            ok, _said = edit_price(conn, int(p.rule_id), p.new, valid_from=p.valid_from, note=note)
        elif p.action == "split":
            # 通知写了以后才生效的：先照它在「其他」里现在的价单列出来，再记那一天起的新价（2026-12-06 真模型试跑照出：
            # 原先当场按新价单列、日期丢了，卡上写着「12-15 起」、今天报价就按新价算了）
            later = bool(p.valid_from and p.valid_from > _today().isoformat())
            rid, _said = split_out(conn, int(p.rule_id), p.brand, p.old if later else p.new)
            ok = rid is not None
            if ok and later:
                ok, _said = edit_price(conn, int(rid), p.new, valid_from=p.valid_from, note=note)
        else:
            # 新的一家：通知写了以后才生效的，先加一行不带价、再记那一天起的价（今天报价不会用上它）
            later = bool(p.valid_from and p.valid_from > _today().isoformat())
            rid, _said = add_brand(conn, p.cat, p.brand, None if later else p.new)
            ok = rid is not None
            if ok and later:
                ok, _said = edit_price(conn, int(rid), p.new, valid_from=p.valid_from, note=note)
        n += 1 if ok else 0
    return n, f"已改流动价格表 {n} 行。"


def notice_rows(planned: list[NoticeLine]) -> list[dict]:
    """调价单那张表（照 `books.NOTICE_COLUMNS`）。"""
    out = []
    for p in planned:
        old = "新加" if p.action in ("new", "split") else ("" if p.old is None else _fmt(p.old))
        new = _fmt(p.new) if p.action else p.why
        out.append({"cells": (p.label or p.text or "", old, new, p.valid_from or "", p.text or ""),
                    "ok": bool(p.action), "why": p.why})
    return out


def known_thicknesses(all_rows: list[dict]) -> list[float]:
    """表里原片几类的厚度（调价单里「8-12mm」按表里有的厚度展开用）：区间两头与常见厚度。"""
    out: set = set()
    std = (2, 3, 4, 5, 6, 8, 10, 12, 15, 19, 22, 25)
    for c in B.categories(all_rows, "raw_glass"):
        lo, hi = _num(c.get("thickness_min")), _num(c.get("thickness_max"))
        if lo is None or hi is None:
            continue
        out.update(t for t in std if lo - 1e-9 <= t <= hi + 1e-9)
        out.update((lo, hi))
    return sorted(out)


def suppliers(all_rows: list[dict]) -> list[str]:
    """表里原片那几类有哪些品牌名（调价单那扇窗的厂家下拉）。"""
    out: list[str] = []
    for c in B.categories(all_rows, "raw_glass"):
        for n in B.brand_names(all_rows, c.get("cat")):
            if n != B.OTHER and n not in out:
                out.append(n)
    return out


__all__ = ["COLUMNS", "NAMES", "KIND_CHOICES", "GLASS_CHOICES", "BrandLine", "CategoryBlock", "NoticeLine",
           "add_brand", "add_category", "apply_notice", "choices", "delete_brand", "delete_category", "edit_category",
           "edit_price", "flat_rows", "known_thicknesses", "merge_back", "move", "notice_rows", "plan_notice",
           "rename_brand", "rows", "seed", "set_default", "set_members", "split_out", "suppliers", "table",
           "used_categories"]
