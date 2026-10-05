# -*- coding: utf-8 -*-
"""全自动算价（成本模型）：价目表里对不上的配置，按《产品报价说明》逐层算出 元/㎡ 基价。

定位（2026-09-08 用户拍板「做全自动算价」）
--------------------------------------------
报价引擎原本只会查表：料单行配置 → price_items 某行 → 单价。真实的定价（samples/2026年价格表.pdf、
samples/Copy of 报价.xlsx）不是一张成品价目表，而是**成本逐层加总**：

    单片钢化价 = 原片(元/吨) × 吨/㎡ ÷ 取材率 ÷ 破损率(0.97) ÷ 利润系数(按厚度×长边档)
    成品 元/㎡  = Σ 各玻璃层单片价 + Σ 胶片(PVB 按层 / SGP 按长宽档×胶片厚) + Σ 中空(按间隔条×长边档)
                 + 镀膜(单银/双银 按厚度×长边档 ÷0.7) + 均质(元/mm/㎡×厚度) + 防火 + 弯钢(元/mm/㎡×厚度)

本模块把这套公式做成**纯函数**：输入料单一行（配置 + 宽高）与价表格子，输出 (元/㎡, 留痕, 缺项原因)。

三条硬口径（与 engine.py 一致，一条不松）
------------------------------------------
1. **算不出就不猜**（铁律 3）：配置读不出层、某一格价表没有、尺寸超限「另议」、写了 Low-E 却没写
   单银还是双银、彩釉/半钢这类"另议"——任何一步缺参数，整行返回 None 并写清缺什么。绝不用 0 顶替。
2. **每一分钱可追溯**：每层、每项加工费各一条 TraceStep，指回价表哪一格（price_rules#id）。
3. **零 Qt、不碰权限**（铁律 9）。参数全从 config/pricing.yaml 的 cost_model 段与云库价表来，不写死。

价表在哪
--------
价表格子存云库 price_rules 的「成本模型（自动算价）」价目表（每格一条规则，condition_json 带
`charge` 与匹配键，amount 是价，kind 只是单位标注）。`load_cost_cells(conn)` 读出来；
`bll.pricing.engine.seed_cost_model_book` 把 config/cost_model.yaml 的种子写进去。
带 `charge` 的规则**不参加**引擎逐行加价循环（engine._rules 已排除），只由本模块消费。

配置文法（parse_layers）
------------------------
层串接文法：`8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃`
按 `+` 拆段，每段开头的数字是厚度：含 PVB/SGP → 胶片层；形如 `18Ar`/`12A` → 中空间隔层；其余 → 玻璃层。
玻璃层再认：超白/白玻、单银/双银（Low-E）、均质、防火、正弯/反弯、彩釉、半钢。尾段的「夹层双中空玻璃」
是描述词不是层。均质/防火/弯钢若只写在整条末尾，视为对每片玻璃都适用。
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.pricing.config_match import _THICKNESS_RE  # 同一套厚度文法，不重复造

#: 云库里成本模型价目表的名字（seed / load 两边共用；改名两边一起改）
COST_BOOK_NAME = "成本模型（自动算价）"

_SPACER_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:Ar|A|a)(?![a-z])")
_FILM_RE = re.compile(r"PVB|SGP", re.IGNORECASE)
_LOWE_RE = re.compile(r"low-?e|镀膜", re.IGNORECASE)


# ---------------------------------------------------------------- 层解析

@dataclass
class Pane:
    thickness_mm: float
    glass: str = "白玻"          # 白玻 / 超白
    coat: str = ""               # "" / 单银 / 双银 / ?（写了 Low-E 但没写单双银）
    homogenized: bool = False    # 均质
    fire: bool = False           # 防火
    bend: str = ""               # "" / 正弯 / 反弯
    raw_text: str = ""


@dataclass
class Film:
    thickness_mm: float
    kind: str                    # PVB / SGP
    origin: str = "国产"         # SGP 才分：国产 / 进口
    raw_text: str = ""


@dataclass
class Spacer:
    mm: float
    raw_text: str = ""


@dataclass
class Layers:
    panes: list[Pane] = field(default_factory=list)
    films: list[Film] = field(default_factory=list)
    spacers: list[Spacer] = field(default_factory=list)
    #: 解析阶段就能判定的"另议 / 读不出"，有一条就算不出
    problems: list[str] = field(default_factory=list)


def _leading_thickness(seg: str) -> float | None:
    m = _THICKNESS_RE.search(seg)
    if not m:
        return None
    # 必须是这一段开头的数字（层串接文法里厚度在最前）
    head = seg[: m.start()].strip(" （(【[")
    return float(m.group(1)) if head == "" else None


def parse_layers(config: str) -> Layers:
    """把配置拆成玻璃层 / 胶片层 / 间隔层。读不出的写进 problems，不猜。"""
    out = Layers()
    text = str(config or "").strip()
    if not text:
        out.problems.append("料单这一行没写玻璃配置")
        return out

    whole = text
    segs = [s.strip() for s in re.split(r"\s*\+\s*", text) if s.strip()]
    for seg in segs:
        thick = _leading_thickness(seg)
        if thick is None:
            # 纯描述段（如尾巴上的「钢化夹层双中空玻璃」若单独成段）不算层；但带数字却读不出开头厚度的要报
            if re.search(r"\d", seg):
                out.problems.append(f"读不出「{seg}」这一段的厚度")
            continue
        if _FILM_RE.search(seg):
            kind = "SGP" if "SGP" in seg.upper() else "PVB"
            origin = "进口" if "进口" in seg else "国产"
            out.films.append(Film(thick, kind, origin, seg))
            continue
        if _SPACER_RE.match(seg):
            out.spacers.append(Spacer(thick, seg))
            continue
        pane = Pane(thick, raw_text=seg)
        pane.glass = "超白" if "超白" in seg else "白玻"
        if "双银" in seg:
            pane.coat = "双银"
        elif "单银" in seg:
            pane.coat = "单银"
        elif _LOWE_RE.search(seg):
            pane.coat = "?"
        pane.homogenized = "均质" in seg
        pane.fire = "防火" in seg
        if "反弯" in seg:
            pane.bend = "反弯"
        elif "正弯" in seg or "弯钢" in seg:
            pane.bend = "正弯"
        if "彩釉" in seg:
            out.problems.append(f"「{seg}」是彩釉玻璃，彩釉费与网版费按实际另议，成本模型不算")
        if "半钢" in seg:
            out.problems.append(f"「{seg}」是半钢化，价格表只有钢化单片价，成本模型不算")
        out.panes.append(pane)

    if not out.panes:
        out.problems.append("这条配置里读不出任何一片玻璃")
        return out

    # 只写在整条末尾的工艺词，对每片玻璃都适用（料单文法：…12钢化 均质 夹层双中空玻璃）。
    # 判据：**最后一段之前**没有哪片单独写了它——最后一段自己带上的算"写在末尾"，不算逐片标注；
    # 若前面某片明确写了（8白玻均质+12A+8白玻），那就是逐片标注，只有写了的那片有。
    body = out.panes[:-1]
    for word, attr in (("均质", "homogenized"), ("防火", "fire")):
        if word in whole and not any(getattr(p, attr) for p in body):
            for p in out.panes:
                setattr(p, attr, True)
    if ("反弯" in whole or "正弯" in whole or "弯钢" in whole) and not any(p.bend for p in body):
        direction = "反弯" if "反弯" in whole else "正弯"
        for p in out.panes:
            p.bend = direction
    for p in out.panes:
        if p.coat == "?":
            out.problems.append(f"「{p.raw_text}」写了 Low-E/镀膜但没写单银还是双银，镀膜费差一档")
    return out


# ---------------------------------------------------------------- 价表格子

def _cond(rule: dict) -> dict:
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except (ValueError, TypeError):
        return {}
    return cond if isinstance(cond, dict) else {}


def is_cost_cell(rule: dict) -> bool:
    """这条规则是不是成本模型的价表格子（带 charge 键）。引擎逐行加价循环要跳过它们。"""
    return bool(_cond(rule).get("charge"))


def load_cost_cells(conn: sqlite3.Connection) -> list[dict]:
    """从云库读成本模型价目表的全部格子。没导入过返回空表（调用方如实说「未导入」）。"""
    book = conn.execute(
        "SELECT id FROM price_books WHERE name = ? AND enabled = 1 ORDER BY id DESC LIMIT 1",
        (COST_BOOK_NAME,)).fetchone()
    if book is None:
        return []
    cells: list[dict] = []
    for r in conn.execute(
            "SELECT id, kind, amount, condition_json FROM price_rules"
            " WHERE price_book_id = ? AND enabled = 1 ORDER BY seq, id", (int(book["id"]),)):
        cond = _cond(dict(r))
        if not cond.get("charge"):
            continue
        cell = dict(cond)
        cell["amount"] = r["amount"]
        cell["unit"] = r["kind"]
        cell["rule_id"] = int(r["id"])
        cells.append(cell)
    return cells


def _in_band(value: float | None, lo, hi) -> bool:
    """开下限、闭上限：lo < value ≤ hi（价格表写法 6<L≤9）。缺哪端就不按它筛。"""
    if lo is None and hi is None:
        return True
    if value is None:
        return False
    if lo is not None and not value > float(lo) + 1e-9:
        return False
    if hi is not None and not value <= float(hi) + 1e-9:
        return False
    return True


def _num_eq(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-6
    except (TypeError, ValueError):
        return False


def find_cell(cells: list[dict], charge: str, *, length_m: float | None = None,
              width_m: float | None = None, length_mm: float | None = None,
              thickness_mm: float | None = None, **exact) -> dict | None:
    """按 charge + 精确键 + 档位找一格。多格都对得上取最窄的档；对不上返回 None（不猜）。"""
    hits: list[dict] = []
    for c in cells:
        if c.get("charge") != charge:
            continue
        ok = True
        for k, v in exact.items():
            if v is None:
                continue
            cv = c.get(k)
            if cv is None:
                continue                      # 格子没限定这个键 = 通配
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if not _num_eq(cv, v):
                    ok = False
                    break
            elif str(cv) != str(v):
                ok = False
                break
        if not ok:
            continue
        if not _in_band(length_m, c.get("length_min_m"), c.get("length_max_m")):
            continue
        if not _in_band(width_m, c.get("width_min_m"), c.get("width_max_m")):
            continue
        if not _in_band(length_mm, c.get("length_min_mm"), c.get("length_max_mm")):
            continue
        if thickness_mm is not None:
            if c.get("thickness_mm") is not None and not _num_eq(c["thickness_mm"], thickness_mm):
                continue
            lo, hi = c.get("thickness_min"), c.get("thickness_max")
            if lo is not None and thickness_mm < float(lo) - 1e-9:
                continue
            if hi is not None and thickness_mm > float(hi) + 1e-9:
                continue
        hits.append(c)
    if not hits:
        return None

    def span(c: dict) -> float:
        total = 0.0
        for lo, hi in (("length_min_m", "length_max_m"), ("width_min_m", "width_max_m"),
                       ("length_min_mm", "length_max_mm")):
            a, b = c.get(lo), c.get(hi)
            total += (float(b) - float(a)) if (a is not None and b is not None) else 1e6
        return total
    hits.sort(key=span)
    return hits[0]


# ---------------------------------------------------------------- 算价

@dataclass
class Step:
    """一步算价。与 engine.TraceStep 同形（label/detail/source/value），engine 会原样接过去。"""

    label: str
    detail: str
    source: str = ""
    value: float | None = None


def _fmt(v) -> str:
    """算价留痕里的数：小数最多 4 位（同报价 engine 的口径）、整数不拖 `.0`，写法是 `bll/numfmt.fmt_num`。

    缺值说「未提供」（2026-10-04 起；原先 `float(None)` 落进 except、原样印出英文「None」——
    取材率只配了上限时那一步会写成「超出 None~0.9」；nan / inf 同样说「未提供」）。
    读不成数的字照原样印（空字串也照原样印空，同原先）。"""
    if isinstance(v, str) and not v:
        return v
    return fmt_num(v, 4) or "未提供"


def _profit_factor(params: dict, thickness_mm: float, length_mm: float) -> float | None:
    for row in params.get("profit") or []:
        try:
            lo_t, hi_t = row.get("thickness_min"), row.get("thickness_max")
            if lo_t is not None and thickness_mm < float(lo_t) - 1e-9:
                continue
            if hi_t is not None and thickness_mm > float(hi_t) + 1e-9:
                continue
            if not _in_band(length_mm, row.get("length_min_mm"), row.get("length_max_mm")):
                continue
            return float(row["factor"])
        except (TypeError, ValueError, KeyError):
            continue
    return None


def auto_unit_price(row: dict, cells: list[dict], params: dict, *,
                    yield_rate: float | None = None) -> tuple[float | None, list[Step], str]:
    """料单一行 → (元/㎡, 留痕, 缺项原因)。算不出时价为 None、原因非空。

    row 至少要有 product_config、width_mm、height_mm。params 是 pricing.yaml 的 cost_model 段。
    """
    steps: list[Step] = []
    if not params or not params.get("enabled", True):
        return None, steps, "成本模型未启用（pricing.yaml 的 cost_model.enabled）"
    if not cells:
        return None, steps, "成本模型价表还没导入云库（报价页「导入成本模型价表」）"

    layers = parse_layers(str(row.get("product_config") or ""))
    if layers.problems:
        return None, steps, "；".join(layers.problems)

    try:
        w = float(row.get("width_mm")) if row.get("width_mm") is not None else None
        h = float(row.get("height_mm")) if row.get("height_mm") is not None else None
    except (TypeError, ValueError):
        w = h = None
    if w is None or h is None or w <= 0 or h <= 0:
        return None, steps, "这一行没有宽高，定不了长边档 / 短边档"
    length_mm, width_mm = max(w, h), min(w, h)
    length_m, width_m = length_mm / 1000.0, width_mm / 1000.0
    max_w = params.get("max_width_mm")
    max_l = params.get("max_length_mm")
    if max_w is not None and width_mm > float(max_w) + 1e-9:
        return None, steps, f"短边 {_fmt(width_mm)} mm 超过 {_fmt(max_w)}，价格另议"
    if max_l is not None and length_mm > float(max_l) + 1e-9:
        return None, steps, f"长边 {_fmt(length_mm)} mm 超过 {_fmt(max_l)}，价格另议"

    density = float(params.get("density_t_per_m3") or 2.5)
    breakage = float(params.get("breakage_rate") or 0.97)
    y = yield_rate if yield_rate is not None else params.get("yield_rate_default")
    if y is None:
        return None, steps, "取材率没给，也没有缺省值（pricing.yaml cost_model.yield_rate_default）"
    y = float(y)
    y_min, y_max = params.get("yield_rate_min"), params.get("yield_rate_max")
    y_used = y
    if y_min is not None and y_used < float(y_min):
        y_used = float(y_min)
    if y_max is not None and y_used > float(y_max):
        y_used = float(y_max)
    if abs(y_used - y) > 1e-9:
        steps.append(Step("取材率", f"给的 {_fmt(y)} 超出 {_fmt(y_min)}~{_fmt(y_max)}，按 {_fmt(y_used)} 计",
                          source="pricing.yaml cost_model"))
    steps.append(Step("尺寸档", f"长边 {_fmt(length_mm)} mm（{_fmt(length_m)} 米）、短边 {_fmt(width_mm)} mm"
                      f"（{_fmt(width_m)} 米）", value=None))

    total = 0.0

    # ---- 玻璃层 ----
    for i, p in enumerate(layers.panes, 1):
        tag = f"第 {i} 片 {_fmt(p.thickness_mm)}mm{p.glass}"
        raw = find_cell(cells, "raw_glass", glass=p.glass, thickness_mm=p.thickness_mm)
        if raw is None:
            return None, steps, f"价表里没有 {_fmt(p.thickness_mm)}mm {p.glass} 的原片价（raw_glass）"
        factor = _profit_factor(params, p.thickness_mm, length_mm)
        if factor is None:
            return None, steps, (f"{tag} 在长边 {_fmt(length_mm)} mm 这一档没有利润系数（pricing.yaml "
                                 f"cost_model.profit），价格另议")
        ton_per_m2 = density * p.thickness_mm / 1000.0
        raw_m2 = float(raw["amount"]) * ton_per_m2
        pane_price = raw_m2 / y_used / breakage / factor
        total += pane_price
        steps.append(Step(
            f"{tag} 单片价",
            f"{_fmt(raw['amount'])} 元/吨 × {_fmt(ton_per_m2)} 吨/㎡ = {_fmt(round(raw_m2, 4))} 元/㎡，"
            f"÷ 取材率 {_fmt(y_used)} ÷ 破损率 {_fmt(breakage)} ÷ 利润系数 {_fmt(factor)} "
            f"= {_fmt(round(pane_price, 2))} 元/㎡",
            source=f"price_rules#{raw['rule_id']}", value=round(pane_price, 2)))

        if p.coat in ("单银", "双银"):
            cell = find_cell(cells, "coating", coat=p.coat, thickness_mm=p.thickness_mm, length_mm=length_mm)
            if cell is None:
                return None, steps, (f"价表里没有 {_fmt(p.thickness_mm)}mm {p.coat} 在长边 "
                                     f"{_fmt(length_mm)} mm 这一档的镀膜费（coating）")
            divisor = params.get("coating_markup_divisor")
            price = float(cell["amount"])
            detail = f"表价 {_fmt(price)} 元/㎡"
            if divisor:
                price = price / float(divisor)
                detail += f" ÷ {_fmt(divisor)} = {_fmt(round(price, 2))} 元/㎡"
            total += price
            steps.append(Step(f"{tag} {p.coat}镀膜", detail,
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

        if p.homogenized:
            cell = find_cell(cells, "homogenize", length_m=length_m)
            if cell is None:
                return None, steps, f"价表里没有长边 {_fmt(length_m)} 米这一档的均质费（homogenize）"
            price = float(cell["amount"]) * p.thickness_mm
            total += price
            steps.append(Step(f"{tag} 均质", f"{_fmt(cell['amount'])} 元/mm/㎡ × {_fmt(p.thickness_mm)} mm "
                              f"= {_fmt(round(price, 2))} 元/㎡",
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

        if p.fire:
            cell = find_cell(cells, "fire", thickness_mm=p.thickness_mm, length_m=length_m)
            if cell is None:
                return None, steps, (f"价表里没有 {_fmt(p.thickness_mm)}mm 在长边 {_fmt(length_m)} 米"
                                     f"这一档的防火费（fire）")
            price = float(cell["amount"])
            total += price
            steps.append(Step(f"{tag} 防火", f"{_fmt(price)} 元/㎡",
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

        if p.bend:
            glass_kind = "镀膜" if p.coat in ("单银", "双银") else p.glass
            cell = find_cell(cells, "bend", direction=p.bend, glass=glass_kind, length_m=length_m)
            if cell is None:
                return None, steps, (f"价表里没有 {p.bend} {glass_kind} 在长边 {_fmt(length_m)} 米"
                                     f"这一档的弯钢费（bend）")
            price = float(cell["amount"]) * p.thickness_mm
            total += price
            steps.append(Step(f"{tag} {p.bend}", f"{_fmt(cell['amount'])} 元/mm/㎡ × {_fmt(p.thickness_mm)} mm "
                              f"= {_fmt(round(price, 2))} 元/㎡",
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

    # ---- 胶片层 ----
    for i, f in enumerate(layers.films, 1):
        if f.kind == "PVB":
            cell = find_cell(cells, "pvb", length_m=length_m)
            if cell is None:
                return None, steps, f"价表里没有长边 {_fmt(length_m)} 米这一档的 PVB 胶片价（pvb）"
            price = float(cell["amount"])
            total += price
            steps.append(Step(f"胶片 {i}：{_fmt(f.thickness_mm)}PVB", f"{_fmt(price)} 元/㎡/层 × 1 层",
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))
        else:
            cell = find_cell(cells, "sgp", origin=f.origin, film_mm=f.thickness_mm,
                             length_m=length_m, width_m=width_m)
            if cell is None:
                return None, steps, (f"价表里没有 {f.origin} {_fmt(f.thickness_mm)}mm SGP 在长边 "
                                     f"{_fmt(length_m)} 米、短边 {_fmt(width_m)} 米这一档的价（sgp）")
            price = float(cell["amount"])
            total += price
            steps.append(Step(f"胶片 {i}：{_fmt(f.thickness_mm)}SGP（{f.origin}）", f"{_fmt(price)} 元/㎡",
                              source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

    # ---- 中空层 ----
    for i, s in enumerate(layers.spacers, 1):
        cell = find_cell(cells, "insulate", spacer_mm=s.mm, length_m=length_m)
        if cell is None:
            return None, steps, (f"价表里没有 {_fmt(s.mm)}A 间隔条在长边 {_fmt(length_m)} 米"
                                 f"这一档的中空费（insulate）")
        price = float(cell["amount"])
        total += price
        steps.append(Step(f"中空 {i}：{_fmt(s.mm)}A", f"{_fmt(price)} 元/㎡",
                          source=f"price_rules#{cell['rule_id']}", value=round(price, 2)))

    unit = round(total, 2)
    steps.append(Step("成本模型合价", f"以上各项相加 = {_fmt(unit)} 元/㎡", value=unit))
    return unit, steps, ""
