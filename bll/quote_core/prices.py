"""价表格子的「哪一格现在作数」：生效日期与原片厂家（2026-12-02）。

用户 2026-12-02：「我担心的是原片的价格和玻璃辅材的价格是浮动的，需要有办法去实时更新。」拍板四样都做（设置页直接改一格并留历史、
调价单整列导入、按厂家分并带生效日期、明言AI 读调价通知），只有管理员能改。这里只管**算的时候挑哪一格**，改价在 `bll/pricing/price_updates.py`。

两条口径：
- **生效日期**（格子上的 `valid_from`，YYYY-MM-DD）：同一格（charge 与各个匹配键都一样、只差金额与日期）有好几份时，
  取**今天已经生效的里头最新的那一份**；还没到日子的不用；没写日期的当「一直有效」（老价表、种子导进来的那几格）。
  `today` 不给（金标准、老调用方）就一格都不筛，行为与 2026-12-02 之前逐字一样。
- **原片厂家**（格子上的 `supplier`）：原片价（`raw_glass`）与长度上浮（`raw_float`）可以按厂家各记一份（河北南玻、信义、金晶……到岸价不一样，
  上浮梯度也不一样）。一份报价选了用哪家（`QuoteParams.raw_supplier`）就只用那家的原片价，那家没有这一种就**算不出**、写清（不拿别家的顶）；
  上浮梯度那家没单独记的用没写厂家的那一份。没选厂家用没写厂家的那几格（老价表就是这样）。
  远厂镀膜（`coating_far`）上也写着 supplier，那只是给人看的，不归这里挑。

纯标准库。
"""

from __future__ import annotations

import datetime as _dt
import json

#: 不算「是哪一格」的那几个键：金额一类的值、日期、记账用的
VALUE_KEYS = frozenset({"amount", "add_ton", "long_add_mm", "short_add_mm", "unit", "rule_id", "valid_from",
                        "history", "note", "source", "by", "name",
                        # 流动价格表（2026-12-04，`brands.py`）：品牌行的身份只是 (类别, 品牌)，「其他」的成员、表上的先后、缺省、空着不算
                        "members", "seq", "default", "blank"})


def identity(cell: dict) -> str:
    """一格「是哪一格」：除了金额、日期、记账那几个键之外全部的键与值。"""
    return json.dumps({k: cell[k] for k in sorted(cell) if k not in VALUE_KEYS}, ensure_ascii=False, sort_keys=True,
                      default=str)


def date_of(cell: dict) -> str:
    """格子的生效日期（YYYY-MM-DD）；没写是空串。写得不像日期的也当没写。"""
    text = str(cell.get("valid_from") or "").strip()[:10]
    try:
        _dt.date.fromisoformat(text)
    except ValueError:
        return ""
    return text


def in_force(cells: list[dict] | None, today: _dt.date | None) -> list[dict] | None:
    """今天作数的那几格（见文件头）。`today` 为 None 原样交回。"""
    if cells is None or today is None:
        return cells
    day = today.isoformat()
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for c in cells:
        key = identity(c)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(c)
    out: list[dict] = []
    for key in order:
        group = groups[key]
        if all(not date_of(c) for c in group):
            out.extend(group)                      # 一份日期都没写：照旧（同 2026-12-02 之前）
            continue
        live = [c for c in group if date_of(c) <= day]
        if not live:
            continue
        newest = max(date_of(c) for c in live)
        out.extend(c for c in live if date_of(c) == newest)
    return out


def suppliers(cells: list[dict] | None) -> list[str]:
    """价表里原片价分了哪几家（照价表里出现的先后）。"""
    seen: list[str] = []
    for c in cells or []:
        if c.get("charge") == "raw_glass":
            s = str(c.get("supplier") or "").strip()
            if s and s not in seen:
                seen.append(s)
    return seen


def for_supplier(cells: list[dict] | None, charge: str, supplier: str, *, fallback: bool = False) -> list[dict]:
    """这一类里归这家厂的那几格。`supplier` 空 = 没写厂家的那几格；`fallback` 时那家这一类一格都没有就用没写厂家的。"""
    supplier = str(supplier or "").strip()
    mine = [c for c in cells or [] if c.get("charge") == charge]
    if not supplier:
        return [c for c in mine if not str(c.get("supplier") or "").strip()]
    hit = [c for c in mine if str(c.get("supplier") or "").strip() == supplier]
    if hit or not fallback:
        return hit
    return [c for c in mine if not str(c.get("supplier") or "").strip()]
