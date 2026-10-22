"""配置对价目表、加价规则适不适用。

2026-10-21 从 `bll/pricing/engine.py` 原样搬来（match_price_item / _rule_applies / 孔数 / 周长），
外加价目表的生效日期。口径不变：**匹配不上就是匹配不上**，不退而求其次；字面对不上按厚度指纹
再试，多条命中一律拒绝并说清是哪几条（铁律 3）。

纯标准库。
"""

from __future__ import annotations

import datetime as _dt
import json
import re

from .layers import describe_fingerprint, match_by_fingerprint

_THICKNESS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:厚|mm)")
_HOLE_RE = re.compile(r"(?:打孔|钻孔|开孔)[^0-9]{0,6}(\d+)\s*(?:个|孔)?")


def thickness_of(config: str) -> float | None:
    """从配置文法里读厚度。读不出返回 None（不猜）。"""
    m = _THICKNESS_RE.search(config)
    if m:
        return float(m.group(1))
    m = re.match(r"\s*(\d+(?:\.\d+)?)", config)
    return float(m.group(1)) if m else None


def piece_area(line: dict) -> float | None:
    """单片面积（㎡）。优先用料单给的，没有就按宽高算；宽高也缺则 None。"""
    given = line.get("piece_area_m2")
    if given is not None:
        try:
            return float(given)
        except (TypeError, ValueError):
            pass
    w, h = line.get("width_mm"), line.get("height_mm")
    if w is None or h is None:
        return None
    try:
        return float(w) * float(h) / 1_000_000.0
    except (TypeError, ValueError):
        return None


def hole_count_from_remark(remark: str) -> int | None:
    """从备注里读孔数。读不出返回 None（孔数猜错，报价就错）。"""
    m = _HOLE_RE.search(str(remark or ""))
    return int(m.group(1)) if m else None


def _span(item: dict) -> float:
    lo, hi = item.get("area_min_m2"), item.get("area_max_m2")
    if lo is None or hi is None:
        return float("inf")
    return float(hi) - float(lo)


def _config_matches(item: dict, config: str) -> bool:
    pattern = str(item.get("config_pattern") or "").strip()
    if pattern:
        try:
            return re.search(pattern, config) is not None
        except re.error:
            return False
    exact = str(item.get("product_config") or "").strip()
    return bool(exact) and exact == config


def match_price_item(items: list[dict], line: dict) -> tuple[dict | None, str, list[dict]]:
    """给一行找价目表基价行。返回 (命中行, 没命中时的原因, 同样对得上的其余候选)。

    三条件全要满足：配置（精确或正则）、厚度、面积档。字面多条命中取最窄的档，其余候选交回去
    写进计算明细（原先注释说「在留痕里写明歧义」而实际没写，2026-10-21 补上）。
    """
    config = str(line.get("product_config") or "").strip()
    if not config:
        return None, "料单这一行没写玻璃配置，无法匹配价目表", []

    area = piece_area(line)
    thickness = thickness_of(config)
    candidates = []
    for item in items:
        if not _config_matches(item, config):
            continue
        if item.get("thickness_mm") is not None and thickness is not None:
            if abs(float(item["thickness_mm"]) - thickness) > 1e-6:
                continue
        if area is not None:
            lo, hi = item.get("area_min_m2"), item.get("area_max_m2")
            if lo is not None and area < float(lo) - 1e-9:
                continue
            if hi is not None and area > float(hi) + 1e-9:
                continue
        candidates.append(item)

    if not candidates:
        hits, note = match_by_fingerprint(items, config)
        if len(hits) == 1:
            return hits[0], "", []
        if len(hits) > 1:
            return None, note, hits
        return None, (f"价目表里没有「{config}」对应的价格"
                      f"（按{describe_fingerprint(config)}也没找到）"), []
    if len(candidates) > 1:
        candidates.sort(key=_span)
    return candidates[0], "", candidates[1:]


def _cond(rule: dict) -> dict:
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except (ValueError, TypeError):
        return {}
    return cond if isinstance(cond, dict) else {}


def has_condition(rule: dict) -> bool:
    return bool(_cond(rule))


def is_cost_cell(rule: dict) -> bool:
    """成本模型的价表格子（condition_json 带 charge）：不进逐行加价。"""
    return bool(_cond(rule).get("charge"))


def rule_applies(rule: dict, line: dict) -> bool:
    """规则的适用条件，全在 condition_json（不写死在代码里）。"""
    cond = _cond(rule)
    if not cond:
        try:
            json.loads(rule.get("condition_json") or "{}")
        except (ValueError, TypeError):
            return False
        return True

    remark = str(line.get("remark") or "")
    config = str(line.get("product_config") or "")
    haystack = f"{remark} {config}"
    words = cond.get("remark_contains") or []
    if words and not any(str(w) in haystack for w in words):
        return False

    pattern = cond.get("config_pattern")
    if pattern:
        try:
            if not re.search(str(pattern), config):
                return False
        except re.error:
            return False

    area = piece_area(line)
    if cond.get("area_min_m2") is not None:
        if area is None or area < float(cond["area_min_m2"]):
            return False
    if cond.get("area_max_m2") is not None:
        if area is None or area > float(cond["area_max_m2"]):
            return False

    if any(k in cond for k in ("length_min_m", "length_max_m", "width_min_m", "width_max_m")):
        try:
            w, h = float(line.get("width_mm")), float(line.get("height_mm"))
        except (TypeError, ValueError):
            return False
        length_m, width_m = max(w, h) / 1000.0, min(w, h) / 1000.0
        for value, lo_key, hi_key in ((length_m, "length_min_m", "length_max_m"),
                                      (width_m, "width_min_m", "width_max_m")):
            lo, hi = cond.get(lo_key), cond.get(hi_key)
            if lo is not None and not value > float(lo) + 1e-9:
                return False
            if hi is not None and not value <= float(hi) + 1e-9:
                return False
    return True


def _as_date(value) -> _dt.date | None:
    """价目表 valid_from / valid_to 只认 YYYY-MM-DD 这种日子；成本模型那本写的是版本号（「2026」），不当日期。"""
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
        return None
    try:
        y, m, d = (int(x) for x in text.split("-"))
        return _dt.date(y, m, d)
    except ValueError:
        return None


def book_in_force(book: dict, today: _dt.date) -> bool:
    """价目表在不在有效期里：还没生效的、已经过期的不用（2026-10-21 从销售服务端那套搬来的口径）。"""
    start, end = _as_date(book.get("valid_from")), _as_date(book.get("valid_to"))
    if start is not None and today < start:
        return False
    if end is not None and today > end:
        return False
    return True
