"""流动价格表（2026-12-04）：材料类别 × 厂家品牌 → 价，报价时这一单 / 这一条用哪家的价，判据只此一处。

用户原话：「需要有一张和我给你的图片相似的表格，专门用来维护流动的价格。所有的『其他』虽然都算作一个价格，但是『其他』
需要可以展开，让用户可以写明其他里面具体包含什么品牌，未来如果有一个品牌价格变动，可以通过单独改动单列出来。」
「在计算价格的时候需要能选择所用材料的品牌。」拍板：一单每种材料选一次，某一条可单换。

**两种行**，都是成本模型那本（`cost.COST_BOOK_NAME`）里的 `price_rules`，零 DDL：

- 类别行 `charge = "mat_cat"`：`cat`（一次生成的稳定键，改名只改 `name`，存下的选择照样对得上）、`name`（「8mm-12mm」「19超白」）、
  `kind`（下面 `KINDS` 那几种，计价方式由代码定）、原片另有 `glass`（超白 / 白玻）与 `thickness_min` / `thickness_max`、
  `default`（缺省品牌）、`seq`。
- 品牌行 `charge = "mat_price"`：`cat`、`brand`、`amount`（空 = 没填）、「其他」那一行有 `members`（包含哪些品牌）、`seq`；
  照旧的 `valid_from` / `history` / `source`（同一 (cat, brand) 几份时按生效日期挑，`prices.in_force`）。

**定用哪家**（`resolve`）：这一条单换的 > 原件这一段写明的品牌或产地（「进口暖边」「1.52PVB（杜邦）」，对得上表里才算）
> 这一单选的 > 这一类缺省 > 这一类只有一个品牌。选的是「其他」的成员 → 用「其他」那一行的价，明细写「其他（奥华）」。
一个都定不下、选的那家表里已经没有、那一行没填价 → 交回原因，这一行算不出（铁律 3），**不拿老价表顶**（用户拍板）。

纯标准库。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .num import D, text

MAT_CAT = "mat_cat"
MAT_PRICE = "mat_price"
#: 「其他」那一行的品牌名
OTHER = "其他"

#: 类别的种类（计价方式由代码定）→ (中文名, 单位码, 单位中文)
KINDS = {
    "raw_glass": ("原片", "per_ton", "元/吨"),
    "spacer_alu": ("铝条", "per_m2", "元/㎡"),
    "spacer_steel": ("不锈钢条", "per_m2", "元/㎡"),
    "spacer_warm": ("暖边条", "per_m2", "元/㎡"),
    "sealant": ("结构胶", "per_m2", "元/㎡"),
    "pvb": ("胶片PVB", "per_sheet_m2", "元/㎡/张"),
    "sgp": ("胶片SGP", "per_076_m2", "元/㎡/0.76mm"),
}
#: 间隔条认出来是哪一种 → 类别种类
SPACER_KIND = {"铝条": "spacer_alu", "不锈钢": "spacer_steel", "暖边": "spacer_warm"}
#: 产地字样
ORIGINS = ("进口", "国产")


def _fold(s) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip().casefold()


def _num(v) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def _seq(row: dict) -> float:
    v = _num(row.get("seq"))
    return v if v is not None else 1e9


def categories(cells: list[dict] | None, kind: str = "") -> list[dict]:
    """类别行（照 seq 排）；给了 kind 只要那一种。"""
    rows = [c for c in cells or [] if c.get("charge") == MAT_CAT and (not kind or c.get("kind") == kind)]
    return sorted(rows, key=_seq)


def has_table(cells: list[dict] | None) -> bool:
    """这家厂有没有流动价格表（一类都没有 = 还没建）。"""
    return any(c.get("charge") == MAT_CAT for c in cells or [])


def category_name(cat_row: dict | None) -> str:
    if not cat_row:
        return ""
    name = str(cat_row.get("name") or "").strip()
    kind_zh = KINDS.get(str(cat_row.get("kind") or ""), ("",))[0]
    if cat_row.get("kind") == "raw_glass":
        return name or kind_zh
    return name or kind_zh


def brand_rows(cells: list[dict] | None, cat: str) -> list[dict]:
    """这一类的品牌行（照 seq 排）。同一品牌按生效日期有几份时都在（调用方给的是今天作数的那几份就只有一份）。"""
    rows = [c for c in cells or [] if c.get("charge") == MAT_PRICE and str(c.get("cat") or "") == str(cat)]
    return sorted(rows, key=_seq)


def members(row: dict) -> list[str]:
    out: list[str] = []
    for m in row.get("members") or []:
        s = str(m or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def brand_names(cells: list[dict] | None, cat: str) -> list[str]:
    """这一类能选的品牌名：每一行的品牌，「其他」后面接它的成员（照表上的先后）。"""
    out: list[str] = []
    for r in brand_rows(cells, cat):
        b = str(r.get("brand") or "").strip()
        if b and b not in out:
            out.append(b)
        for m in members(r):
            if m not in out:
                out.append(m)
    return out


def category_for(cells: list[dict] | None, kind: str, *, glass: str = "", thickness=None) -> dict | None:
    """这一种材料落进哪一类。原片按颜色 + 厚度区间（几类都对得上取区间最窄的）；别的取那一种的第一类。"""
    rows = categories(cells, kind)
    if kind != "raw_glass":
        return rows[0] if rows else None
    t = _num(thickness)
    hits = []
    for r in rows:
        if glass and str(r.get("glass") or "").strip() not in ("", glass):
            continue
        lo, hi = _num(r.get("thickness_min")), _num(r.get("thickness_max"))
        if t is None:
            continue
        if lo is not None and t < lo - 1e-9:
            continue
        if hi is not None and t > hi + 1e-9:
            continue
        span = (hi if hi is not None else 1e6) - (lo if lo is not None else -1e6)
        hits.append((span, _seq(r), r))
    if not hits:
        return None
    hits.sort(key=lambda h: (h[0], h[1]))
    return hits[0][2]


def row_for_brand(cells: list[dict] | None, cat: str, brand: str) -> tuple[dict | None, str]:
    """一个品牌名在这一类里对应哪一行：自己那一行，或者它是「其他」的成员 → 「其他」那一行。回 (行, 给人看的名字)。"""
    want = _fold(brand)
    if not want:
        return None, ""
    rows = brand_rows(cells, cat)
    for r in rows:
        if _fold(r.get("brand")) == want:
            return r, str(r.get("brand") or "").strip()
    for r in rows:
        for m in members(r):
            if _fold(m) == want:
                return r, f"{str(r.get('brand') or OTHER).strip()}（{m}）"
    return None, ""


def _core(name: str) -> str:
    """品牌名去掉产地字样（「进口杜邦」→「杜邦」），拿去和原文比。"""
    s = str(name or "").strip()
    for o in ORIGINS:
        if s.startswith(o):
            s = s[len(o):]
    return s.strip()


def said_in_text(cells: list[dict] | None, cat: str, text_: str, *, origin: str = "") -> tuple[list[str], str]:
    """原文这一段说了哪家：(对得上的品牌名, 怎么对上的)。

    先认写全了的品牌名（「金晶」「进口杜邦」），再认去掉产地的那一截（「杜邦」→「进口杜邦」，至少两个字）；
    都没有时认产地字样：原文写「进口」（或 `origin` 交来「进口」）就是名字里带「进口」的那几家，名字只写「进口」的也算。"""
    t = _fold(text_)
    names = brand_names(cells, cat)
    if t:
        full = [n for n in names if n and n != OTHER and _fold(n) in t]
        if full:
            return full, "名字"
        core = [n for n in names if n != OTHER and len(_core(n)) >= 2 and _fold(_core(n)) in t]
        if core:
            return core, "名字"
    said_origin = origin or next((o for o in ORIGINS if o in str(text_ or "")), "")
    if said_origin:
        hits = [n for n in names if said_origin in n]
        if hits:
            return hits, "产地"
    return [], ""


@dataclass
class Resolved:
    row: dict | None = None      # 用哪一行的价（「其他」的成员 → 「其他」那一行）
    shown: str = ""              # 给人看的品牌名（「其他（奥华）」）
    brand: str = ""              # 定下来的品牌名（成员就是成员名，按品牌找上浮那类格子用）
    how: str = ""                # 这一条 / 原件 / 这一单 / 缺省 / 只有一家
    why: str = ""                # 定不下、没填价时的原因

    @property
    def amount(self):
        return None if self.row is None else D(self.row.get("amount"))


def resolve(cells: list[dict] | None, cat_row: dict, *, item_choice: str = "", text_: str = "", origin: str = "",
            quote_choice: str = "") -> Resolved:
    """这一类这一回用哪家（见文件头）。"""
    cat = str(cat_row.get("cat") or "")
    cname = category_name(cat_row)
    rows = brand_rows(cells, cat)
    if not rows:
        return Resolved(why=f"流动价格表里「{cname}」一家都没有")

    def take(name: str, how: str) -> Resolved:
        row, shown = row_for_brand(cells, cat, name)
        if row is None:
            return Resolved(why=f"「{cname}」里已经没有「{name}」")
        if D(row.get("amount")) is None:
            return Resolved(row=row, shown=shown, brand=name, how=how,
                            why=f"流动价格表里「{cname} {str(row.get('brand') or '').strip()}」没填价")
        return Resolved(row=row, shown=shown, brand=name, how=how)

    if str(item_choice or "").strip():
        return take(str(item_choice).strip(), "这一条")
    said, by = said_in_text(cells, cat, text_, origin=origin)
    if said:
        if len(said) == 1:
            return take(said[0], "原件")
        if quote_choice and quote_choice in said:
            return take(quote_choice, "原件")
        return Resolved(why=f"原件写的「{cname}」对得上 {len(said)} 家（{'、'.join(said)}），没定用哪一家")
    if str(quote_choice or "").strip():
        return take(str(quote_choice).strip(), "这一单")
    default = str(cat_row.get("default") or "").strip()
    if default:
        return take(default, "缺省")
    names = brand_names(cells, cat)
    if len(rows) == 1 and len(names) == 1:
        return take(names[0], "只有一家")
    return Resolved(why=f"没定「{cname}」用哪一家")


def kind_of_spacer(raw: str) -> str:
    """间隔条那一段写的是哪一种：暖边 / 不锈钢 / 铝条（都没写就是铝条）。"""
    s = str(raw or "")
    if "暖边" in s:
        return "暖边"
    if re.search(r"不锈钢|钢条|钢间隔", s):
        return "不锈钢"
    return "铝条"


def price_text(row: dict | None, kind: str) -> str:
    unit = KINDS.get(kind, ("", "", ""))[2]
    if row is None or D(row.get("amount")) is None:
        return "未提供"
    return f"{text(D(row.get('amount')))} {unit}".strip()


__all__ = ["MAT_CAT", "MAT_PRICE", "OTHER", "KINDS", "SPACER_KIND", "Resolved", "brand_names", "brand_rows",
           "categories", "category_for", "category_name", "has_table", "kind_of_spacer", "members", "price_text",
           "resolve", "row_for_brand", "said_in_text"]
