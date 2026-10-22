"""成本模型（全自动算价）那一支：价目表对不上的配置，按层算出 元/㎡，每一层都是计算明细里的节点。

公式与口径照 2026-09-08 用户拍板的那份（原 `bll/pricing/cost_model.py` 文件头）：

    单片价 = 原片(元/吨) × 吨/㎡ ÷ 取材率 ÷ 破损率 ÷ 利润系数(按厚度 × 长边档)
    元/㎡  = Σ 各片单片价 + 镀膜(表价 ÷ 0.7) + 均质 / 弯钢(元/mm/㎡ × 厚度) + 防火 + 胶片 + 中空

这些节点的看法等级是 internal（只有内部核算看得到元/吨、取材率、利润系数）；挂在它们上面的
「单价」节点是 sales，销售只看到「成本模型算的 92.18 元/㎡」（2026-10-21 堵成本价外泄）。

任何一格价表缺、尺寸超限、彩釉 / 半钢、写了 Low-E 没写单双银 → 算不出，写清缺什么（铁律 3）。
缺什么的说法与老 `auto_unit_price` 逐字相同（老测试与界面都认这几句）。

纯标准库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .layers import parse_layers
from .model import Source
from .num import D, text
from .tree import Builder

COST_BOOK_NAME = "成本模型（自动算价）"


def _in_band(value: float | None, lo, hi) -> bool:
    """开下限、闭上限：lo < value ≤ hi。缺哪端就不按它筛。"""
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
                continue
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


def _clamp(value: Decimal, lo: Decimal | None, hi: Decimal | None) -> Decimal:
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return value


def profit_factor(params: dict, thickness_mm: float, length_mm: float) -> tuple[Decimal | None, int]:
    """(利润系数, 它是 pricing.yaml profit 表里第几档)。没命中回 (None, -1)。"""
    for idx, row in enumerate(params.get("profit") or []):
        try:
            lo_t, hi_t = row.get("thickness_min"), row.get("thickness_max")
            if lo_t is not None and thickness_mm < float(lo_t) - 1e-9:
                continue
            if hi_t is not None and thickness_mm > float(hi_t) + 1e-9:
                continue
            if not _in_band(length_mm, row.get("length_min_mm"), row.get("length_max_mm")):
                continue
            return D(row["factor"]), idx
        except (TypeError, ValueError, KeyError):
            continue
    return None, -1


def _band_text(params: dict, idx: int) -> str:
    row = (params.get("profit") or [])[idx]
    t = f"{row.get('thickness_min', '')}～{row.get('thickness_max', '')}mm"
    lo, hi = row.get("length_min_mm"), row.get("length_max_mm")
    if lo is not None and hi is not None:
        L = f"长边 {lo}～{hi} mm"
    elif hi is not None:
        L = f"长边 ≤ {hi} mm"
    elif lo is not None:
        L = f"长边 > {lo} mm"
    else:
        L = "长边不限"
    return f"{t}、{L}"


@dataclass
class CostOut:
    """成本模型算一行的结果。`steps` 是给老界面（报价页「计算过程」）的一步一句。"""

    key: str | None = None           # 单价节点 key；算不出时 None
    why: str = ""
    steps: list[tuple[str, str, str, Decimal | None]] = field(default_factory=list)  # (label, detail, source, value)


def _cell_src(cell: dict, label: str) -> Source:
    return Source("cost_cell", f"price_rules#{cell.get('rule_id')}", f"成本表「{label}」")


def build_unit_price(b: Builder, key: str, line: dict, cells: list[dict] | None, params: dict | None) -> CostOut:
    """在 builder 里搭「单价」那一支（key 是单价节点的 key）。算不出时不建单价节点，交回原因。"""
    out = CostOut()
    steps = out.steps
    if not params or not params.get("enabled", True):
        out.why = "成本模型未启用（pricing.yaml 的 cost_model.enabled）"
        return out
    if not cells:
        out.why = "成本模型价表还没导入云库（报价页「导入成本模型价表」）"
        return out

    layers = parse_layers(str(line.get("product_config") or ""))
    if layers.problems:
        out.why = "；".join(layers.problems)
        return out

    w, h = line.get("width_mm"), line.get("height_mm")
    try:
        w = float(w) if w is not None else None
        h = float(h) if h is not None else None
    except (TypeError, ValueError):
        w = h = None
    if w is None or h is None or w <= 0 or h <= 0:
        out.why = "这一行没有宽高，定不了长边档 / 短边档"
        return out
    length_mm, width_mm = max(w, h), min(w, h)
    length_m, width_m = length_mm / 1000.0, width_mm / 1000.0
    max_w, max_l = params.get("max_width_mm"), params.get("max_length_mm")
    if max_w is not None and width_mm > float(max_w) + 1e-9:
        out.why = f"短边 {text(D(width_mm))} mm 超过 {text(D(max_w))}，价格另议"
        return out
    if max_l is not None and length_mm > float(max_l) + 1e-9:
        out.why = f"长边 {text(D(length_mm))} mm 超过 {text(D(max_l))}，价格另议"
        return out

    coef = Source("coefficient", "pricing.yaml cost_model", "pricing.yaml 成本模型系数")
    density = b.param("coef:density", "玻璃密度", params.get("density_t_per_m3") or 2.5, "吨/m³",
                      source=coef, vis="internal", edit="admin")
    breakage = b.param("coef:breakage", "破损率", params.get("breakage_rate") or 0.97, "",
                       source=coef, vis="internal", edit="admin")
    y_raw = params.get("yield_rate_default")
    if y_raw is None and "coef:yield" not in b.over:
        out.why = "取材率没给，也没有缺省值（pricing.yaml cost_model.yield_rate_default）"
        return out
    yield_given = b.param("coef:yield", "取材率", y_raw, "", source=coef, vis="internal", edit="admin")
    y_min, y_max = D(params.get("yield_rate_min")), D(params.get("yield_rate_max"))
    yv = yield_given.value
    y_used = yv
    if y_min is not None and y_used < y_min:
        y_used = y_min
    if y_max is not None and y_used > y_max:
        y_used = y_max
    if y_used != yv:
        yield_node = b.calc("coef:yield_used", "取材率（按上下限）", ["coef:yield"], op="custom",
                            fn=lambda v: _clamp(v[0], y_min, y_max),
                            formula=f"取材率限在 {text(y_min)}～{text(y_max)}", vis="internal")
        steps.append(("取材率", f"给的 {text(yv)} 超出 {text(y_min)}~{text(y_max)}，按 {text(y_used)} 计",
                      "pricing.yaml cost_model", None))
        y_key = yield_node.key
    else:
        y_key = "coef:yield"
    steps.append(("尺寸档", f"长边 {text(D(length_mm))} mm（{text(D(length_m))} 米）、短边 {text(D(width_mm))} mm"
                  f"（{text(D(width_m))} 米）", "", None))

    parts: list[str] = []
    k0 = key
    for i, p in enumerate(layers.panes, 1):
        t = D(p.thickness_mm)
        tag = f"第 {i} 片 {text(t)}mm{p.glass}"
        raw = find_cell(cells, "raw_glass", glass=p.glass, thickness_mm=p.thickness_mm)
        if raw is None:
            out.why = f"价表里没有 {text(t)}mm {p.glass} 的原片价（raw_glass）"
            return out
        factor, band = profit_factor(params, p.thickness_mm, length_mm)
        if factor is None:
            out.why = (f"{tag} 在长边 {text(D(length_mm))} mm 这一档没有利润系数（pricing.yaml "
                       f"cost_model.profit），价格另议")
            return out
        pk = f"{k0}:pane{i}"
        thick = b.input(f"{pk}:t", "厚度", t, "mm", status="配置", vis="internal", edit="",
                        source=Source("derived", "", "配置里读出的厚度"))
        rawp = b.param(f"cell:{raw.get('rule_id')}", f"{text(t)}mm{p.glass}原片", raw.get("amount"), "元/吨",
                       source=_cell_src(raw, f"原片 {text(t)}mm{p.glass}"), vis="internal", edit="admin")
        tpm = b.calc(f"{pk}:tpm", "吨/㎡", [density.key, thick.key], op="custom",
                     fn=lambda v: v[0] * v[1] / 1000, formula="密度 × 厚度 ÷ 1000", unit="吨/㎡", vis="internal")
        rawm2 = b.calc(f"{pk}:raw", "原片 元/㎡", [rawp.key, tpm.key], op="mul", unit="元/㎡", places=4,
                       vis="internal")
        prof = b.param(f"coef:profit:{band}", "利润系数", factor, "",
                       source=Source("coefficient", f"pricing.yaml cost_model.profit[{band}]",
                                     f"pricing.yaml 利润系数（{_band_text(params, band)}）"),
                       vis="internal", edit="admin")
        pane = b.calc(pk, f"{tag} 单片价", [rawm2.key, y_key, breakage.key, prof.key], op="div",
                      unit="元/㎡", places=2, vis="internal")
        parts.append(pane.key)
        steps.append((f"{tag} 单片价",
                       f"{text(rawp.value)} 元/吨 × {text(tpm.value)} 吨/㎡ = {text(rawm2.value, 4)} 元/㎡，"
                       f"÷ 取材率 {text(b.nodes[y_key].value)} ÷ 破损率 {text(breakage.value)} ÷ 利润系数 "
                       f"{text(prof.value)} = {text(pane.value, 2)} 元/㎡",
                       rawp.source.ref, pane.display()))

        if p.coat in ("单银", "双银"):
            cell = find_cell(cells, "coating", coat=p.coat, thickness_mm=p.thickness_mm, length_mm=length_mm)
            if cell is None:
                out.why = (f"价表里没有 {text(t)}mm {p.coat} 在长边 {text(D(length_mm))} mm 这一档的镀膜费（coating）")
                return out
            cp = b.param(f"cell:{cell.get('rule_id')}", f"{p.coat}镀膜表价", cell.get("amount"), "元/㎡",
                         source=_cell_src(cell, f"镀膜 {p.coat}"), vis="internal", edit="admin")
            divisor = params.get("coating_markup_divisor")
            if divisor:
                dv = b.param("coef:coating_divisor", "镀膜系数", divisor, "", source=coef, vis="internal",
                             edit="admin")
                coat = b.calc(f"{pk}:coat", f"{tag} {p.coat}镀膜", [cp.key, dv.key], op="div", unit="元/㎡",
                              places=2, vis="internal")
                detail = f"表价 {text(cp.value)} 元/㎡ ÷ {text(dv.value)} = {text(coat.value, 2)} 元/㎡"
            else:
                coat = b.calc(f"{pk}:coat", f"{tag} {p.coat}镀膜", [cp.key], op="sum", unit="元/㎡", places=2,
                              vis="internal")
                detail = f"表价 {text(cp.value)} 元/㎡"
            parts.append(coat.key)
            steps.append((f"{tag} {p.coat}镀膜", detail, cp.source.ref, coat.display()))

        if p.homogenized:
            cell = find_cell(cells, "homogenize", length_m=length_m)
            if cell is None:
                out.why = f"价表里没有长边 {text(D(length_m))} 米这一档的均质费（homogenize）"
                return out
            cp = b.param(f"cell:{cell.get('rule_id')}", "均质费", cell.get("amount"), "元/mm/㎡",
                         source=_cell_src(cell, "均质"), vis="internal", edit="admin")
            hom = b.calc(f"{pk}:homo", f"{tag} 均质", [cp.key, thick.key], op="mul", unit="元/㎡", places=2,
                         vis="internal")
            parts.append(hom.key)
            steps.append((f"{tag} 均质", f"{text(cp.value)} 元/mm/㎡ × {text(t)} mm = {text(hom.value, 2)} 元/㎡",
                          cp.source.ref, hom.display()))

        if p.fire:
            cell = find_cell(cells, "fire", thickness_mm=p.thickness_mm, length_m=length_m)
            if cell is None:
                out.why = f"价表里没有 {text(t)}mm 在长边 {text(D(length_m))} 米这一档的防火费（fire）"
                return out
            cp = b.param(f"cell:{cell.get('rule_id')}", "防火费", cell.get("amount"), "元/㎡",
                         source=_cell_src(cell, "防火"), vis="internal", edit="admin")
            fire = b.calc(f"{pk}:fire", f"{tag} 防火", [cp.key], op="sum", unit="元/㎡", places=2, vis="internal")
            parts.append(fire.key)
            steps.append((f"{tag} 防火", f"{text(cp.value)} 元/㎡", cp.source.ref, fire.display()))

        if p.bend:
            glass_kind = "镀膜" if p.coat in ("单银", "双银") else p.glass
            cell = find_cell(cells, "bend", direction=p.bend, glass=glass_kind, length_m=length_m)
            if cell is None:
                out.why = (f"价表里没有 {p.bend} {glass_kind} 在长边 {text(D(length_m))} 米这一档的弯钢费（bend）")
                return out
            cp = b.param(f"cell:{cell.get('rule_id')}", f"{p.bend}费", cell.get("amount"), "元/mm/㎡",
                         source=_cell_src(cell, f"弯钢 {p.bend} {glass_kind}"), vis="internal", edit="admin")
            bend = b.calc(f"{pk}:bend", f"{tag} {p.bend}", [cp.key, thick.key], op="mul", unit="元/㎡", places=2,
                          vis="internal")
            parts.append(bend.key)
            steps.append((f"{tag} {p.bend}", f"{text(cp.value)} 元/mm/㎡ × {text(t)} mm = {text(bend.value, 2)} 元/㎡",
                          cp.source.ref, bend.display()))

    for i, f in enumerate(layers.films, 1):
        ft = D(f.thickness_mm)
        if f.kind == "PVB":
            cell = find_cell(cells, "pvb", length_m=length_m)
            if cell is None:
                out.why = f"价表里没有长边 {text(D(length_m))} 米这一档的 PVB 胶片价（pvb）"
                return out
            label = f"胶片 {i}：{text(ft)}PVB"
            detail_tail = " × 1 层"
            cp = b.param(f"cell:{cell.get('rule_id')}", "PVB 胶片", cell.get("amount"), "元/㎡/层",
                         source=_cell_src(cell, "PVB"), vis="internal", edit="admin")
            unit_word = "元/㎡/层"
        else:
            cell = find_cell(cells, "sgp", origin=f.origin, film_mm=f.thickness_mm, length_m=length_m, width_m=width_m)
            if cell is None:
                out.why = (f"价表里没有 {f.origin} {text(ft)}mm SGP 在长边 {text(D(length_m))} 米、短边 "
                           f"{text(D(width_m))} 米这一档的价（sgp）")
                return out
            label = f"胶片 {i}：{text(ft)}SGP（{f.origin}）"
            detail_tail = ""
            cp = b.param(f"cell:{cell.get('rule_id')}", f"SGP 胶片（{f.origin}）", cell.get("amount"), "元/㎡",
                         source=_cell_src(cell, f"SGP {f.origin}"), vis="internal", edit="admin")
            unit_word = "元/㎡"
        film = b.calc(f"{k0}:film{i}", label, [cp.key], op="sum", unit="元/㎡", places=2, vis="internal")
        parts.append(film.key)
        steps.append((label, f"{text(cp.value)} {unit_word}{detail_tail}", cp.source.ref, film.display()))

    for i, s in enumerate(layers.spacers, 1):
        sm = D(s.mm)
        cell = find_cell(cells, "insulate", spacer_mm=s.mm, length_m=length_m)
        if cell is None:
            out.why = f"价表里没有 {text(sm)}A 间隔条在长边 {text(D(length_m))} 米这一档的中空费（insulate）"
            return out
        cp = b.param(f"cell:{cell.get('rule_id')}", f"中空 {text(sm)}A", cell.get("amount"), "元/㎡",
                     source=_cell_src(cell, f"中空 {text(sm)}A"), vis="internal", edit="admin")
        ins = b.calc(f"{k0}:ins{i}", f"中空 {i}：{text(sm)}A", [cp.key], op="sum", unit="元/㎡", places=2,
                     vis="internal")
        parts.append(ins.key)
        steps.append((f"中空 {i}：{text(sm)}A", f"{text(cp.value)} 元/㎡", cp.source.ref, ins.display()))

    unit = b.calc(key, "单价", parts, op="sum", unit="元/㎡", places=2, quantize=True, vis="sales",
                  formula="成本模型各层相加", overridable=True, edit="sales",
                  source=Source("cost_model", COST_BOOK_NAME, "成本模型"))
    steps.append(("成本模型合价", f"以上各项相加 = {text(unit.default, 2)} 元/㎡", "", unit.default))
    out.key = key
    return out
