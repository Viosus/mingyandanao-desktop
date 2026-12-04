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

from .layers import apply_words, parse_layers
from .prices import for_supplier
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


#: 价表上没有那个数（16A 中空、1.14 的胶片）时怎么靠档（2026-12-03 用户拍板缺省往上靠一档，每家在设置「成本模型系数」里改）
TIER_UP, TIER_DOWN, TIER_NONE = "up", "down", "none"
TIER_ROUND_DEFAULT = TIER_UP


def tier_policy(params: dict | None) -> str:
    v = str((params or {}).get("tier_round") or TIER_ROUND_DEFAULT).strip()
    return v if v in (TIER_UP, TIER_DOWN, TIER_NONE) else TIER_ROUND_DEFAULT


def find_tier_cell(cells: list[dict], charge: str, tier_key: str, value, policy: str,
                   **others) -> tuple[dict | None, float | None]:
    """按一个「数值档」找格子（间隔条宽度 `spacer_mm`、胶片厚度 `film_mm`）。回 (那一格, 用的是哪个数)。

    先找正好那个数；没有时照 `policy` 靠最近的一档：往上靠取比它大的里最小的、往下靠取比它小的里最大的，
    靠过去那一档在这个长度 / 宽度上也得有格子（没有就再往外靠）；`none` 或一档都靠不上回 (None, 原数)——算不出，不猜。"""
    exact = find_cell(cells, charge, **{tier_key: value}, **others)
    try:
        v = float(value)
    except (TypeError, ValueError):
        return exact, None
    if exact is not None or policy not in (TIER_UP, TIER_DOWN):
        return exact, v
    listed = set()
    for c in cells:
        if c.get("charge") != charge or c.get(tier_key) is None:
            continue
        try:
            listed.add(float(c[tier_key]))
        except (TypeError, ValueError):
            continue
    if policy == TIER_UP:
        order = sorted(x for x in listed if x > v + 1e-9)
    else:
        order = sorted((x for x in listed if x < v - 1e-9), reverse=True)
    for x in order:
        cell = find_cell(cells, charge, **{tier_key: x}, **others)
        if cell is not None:
            return cell, x
    return None, v


def _tier_said(asked, used, unit: str) -> str:
    """「价表没有 16A，按 18A 的价」（记在单价节点的 note 上，计算明细里看得见）。"""
    return f"价表没有 {text(D(asked))}{unit}，按 {text(D(used))}{unit} 的价"


def _clamp(value: Decimal, lo: Decimal | None, hi: Decimal | None) -> Decimal:
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return value


def profit_factor(params: dict, thickness_mm: float, length_mm: float) -> tuple[Decimal | None, int]:
    """(利润系数, 它是成本模型系数利润系数表里第几档)。没命中回 (None, -1)。"""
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
    #: 算出来了、但要说在明处的几句（2026-12-02）：价表里还没有这一类加价所以没算、三玻两腔按两道各算……
    #: 记在单价节点的 note 上，计算明细里看得见
    notes: list[str] = field(default_factory=list)


#: PVB 胶片一层多厚（2026-12-02 用户拍板「按 0.38mm 一层」：1.52PVB = 4 层、2.28 = 6 层；价表 `pvb` 那一格是元/㎡/层）
PVB_LAYER_MM = Decimal("0.38")
#: 厚度是不是 0.38 的整数倍，容差（mm）
_PVB_TOL = Decimal("0.011")


def has_charge(cells: list[dict] | None, charge: str) -> bool:
    """价表里有没有这一类格子（一格都没有 = 这家厂的价表还不认这一项：算的时候说一句、不算，不拦整行）。"""
    return any(c.get("charge") == charge for c in cells or [])


def pvb_layers(thickness_mm) -> int | None:
    """PVB 厚度折成几层 0.38；不是整数倍回 None。"""
    t = D(thickness_mm)
    if t is None or t <= 0:
        return None
    n = int((t / PVB_LAYER_MM).to_integral_value())
    if n <= 0 or abs(t - PVB_LAYER_MM * n) > _PVB_TOL:
        return None
    return n


def _cell_src(cell: dict, label: str) -> Source:
    return Source("cost_cell", f"price_rules#{cell.get('rule_id')}", f"成本表「{label}」")


def build_unit_price(b: Builder, key: str, line: dict, cells: list[dict] | None, params: dict | None, *,
                     supplier: str = "") -> CostOut:
    """在 builder 里搭「单价」那一支（key 是单价节点的 key）。算不出时不建单价节点，交回原因。

    `supplier`：这一份报价选用哪家的原片价（2026-12-02，`prices.for_supplier`；空 = 没写厂家的那几格）。"""
    out = CostOut()
    steps = out.steps
    if not params or not params.get("enabled", True):
        out.why = "成本模型未启用（成本模型系数里关着）"
        return out
    if not cells:
        out.why = "成本模型价表还没导入云库（报价页「导入成本模型价表」）"
        return out

    config = str(line.get("product_config") or "")
    layers = parse_layers(config)
    if layers.problems:
        out.why = "；".join(layers.problems)
        return out
    apply_words(layers, str(line.get("remark") or ""))   # 备注里写的「充氩气」「暖边」「抽真空」「带料」（2026-12-02）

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

    coef = Source("coefficient", str(params.get("_where") or "pricing.yaml cost_model"), "成本模型系数")
    density = b.param("coef:density", "玻璃密度", params.get("density_t_per_m3") or 2.5, "吨/m³",
                      source=coef, vis="internal", edit="admin")
    # 破损率不再缺省成 0.97（2026-12-03）：那是某一家价格表上的数，各厂在「成本模型系数」里自己填
    if params.get("breakage_rate") in (None, "") and "coef:breakage" not in b.over:
        out.why = "成本模型系数里没填破损率"
        return out
    breakage = b.param("coef:breakage", "破损率", params.get("breakage_rate"), "",
                       source=coef, vis="internal", edit="admin")
    y_raw = params.get("yield_rate_default")
    if y_raw is None and "coef:yield" not in b.over:
        out.why = "成本模型系数里没填取材率"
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
                      coef.ref, None))
        y_key = yield_node.key
    else:
        y_key = "coef:yield"
    steps.append(("尺寸档", f"长边 {text(D(length_mm))} mm（{text(D(length_m))} 米）、短边 {text(D(width_mm))} mm"
                  f"（{text(D(width_m))} 米）", "", None))

    parts: list[str] = []
    k0 = key
    floats = has_charge(cells, "raw_float")
    supplier = str(supplier or "").strip()
    raw_cells = for_supplier(cells, "raw_glass", supplier)
    float_cells = for_supplier(cells, "raw_float", supplier, fallback=True)
    by = f"（{supplier}）" if supplier else ""
    for i, p in enumerate(layers.panes, 1):
        t = D(p.thickness_mm)
        tag = f"第 {i} 片 {text(t)}mm{p.glass}"
        pk = f"{k0}:pane{i}"
        thick = b.input(f"{pk}:t", "厚度", t, "mm", status="配置", vis="internal", edit="",
                        source=Source("derived", "", "配置里读出的厚度"))
        if layers.supplied:
            # 带料 / 来料加工（2026-12-02，2025 价格表第 22 页）：玻璃是客户的，不算原片与利润系数；
            # 要钢化的片按「带料钢化」收（表里只有 15 / 19mm 白玻、超白），只夹胶不钢化的片不收这一项
            if "钢" in p.raw_text or "钢化" in config:
                cell = find_cell(cells, "supplied_temper", glass=p.glass, thickness_mm=p.thickness_mm)
                if cell is None:
                    out.why = f"价表里没有 {text(t)}mm {p.glass} 的带料钢化价（supplied_temper）"
                    return out
                cp = b.param(f"cell:{cell.get('rule_id')}", f"{text(t)}mm{p.glass}带料钢化", cell.get("amount"),
                             "元/㎡", source=_cell_src(cell, f"带料钢化 {text(t)}mm{p.glass}"), vis="internal",
                             edit="admin")
                pane = b.calc(pk, f"{tag} 带料钢化", [cp.key], op="sum", unit="元/㎡", places=2, vis="internal")
                parts.append(pane.key)
                steps.append((f"{tag} 带料钢化", f"{text(cp.value)} 元/㎡", cp.source.ref, pane.display()))
        else:
            raw = find_cell(raw_cells, "raw_glass", glass=p.glass, thickness_mm=p.thickness_mm)
            if raw is None:
                out.why = (f"价表里没有{supplier or ''} {text(t)}mm {p.glass} 的原片价（raw_glass）" if supplier
                           else f"价表里没有 {text(t)}mm {p.glass} 的原片价（raw_glass）")
                return out
            factor, band = profit_factor(params, p.thickness_mm, length_mm)
            if factor is None:
                out.why = f"{tag} 在长边 {text(D(length_mm))} mm 这一档没有利润系数（成本模型系数），价格另议"
                return out
            rawp = b.param(f"cell:{raw.get('rule_id')}", f"{text(t)}mm{p.glass}原片{by}", raw.get("amount"), "元/吨",
                           source=_cell_src(raw, f"原片 {text(t)}mm{p.glass}{by}"), vis="internal", edit="admin")
            raw_key, float_said = rawp.key, ""
            if floats:
                # 原片按长度上浮（2026-12-02，孙从广《报价相关的知识》第 8 页：原片价是 4 米以内的基价，长了按档加百分比）
                fc = find_cell(float_cells, "raw_float", glass=p.glass, thickness_mm=p.thickness_mm, length_m=length_m)
                if fc is None:
                    out.why = (f"原片上浮表里没有 {text(t)}mm {p.glass} 长边 {text(D(length_m))} 米这一档"
                               f"（raw_float），原片价定不了")
                    return out
                fp = b.param(f"cell:{fc.get('rule_id')}", "原片长度上浮", fc.get("amount"), "%",
                             source=_cell_src(fc, f"原片上浮 长边 {text(D(length_m))} 米"), vis="internal",
                             edit="admin")
                # 10 米以上另有「每多 1 米再加多少元/吨」（锦绣前程《报价.xlsx》：河北南玻在 10 米的基础上每增加 1 米上浮 300 元），
                # 写在那一档的 add_ton 里：原片 × (1 + 上浮%) + add_ton
                add = D(fc.get("add_ton"))
                if add:
                    ap = b.param(f"cell:{fc.get('rule_id')}:add", "原片长度加价", add, "元/吨",
                                 source=_cell_src(fc, f"原片加价 长边 {text(D(length_m))} 米"), vis="internal",
                                 edit="admin")
                    adj = b.calc(f"{pk}:rawf", f"{text(t)}mm{p.glass}原片（按长度上浮）", [rawp.key, fp.key, ap.key],
                                 op="custom", fn=lambda v: v[0] * (1 + v[1] / 100) + v[2],
                                 formula="原片 × (1 + 上浮 ÷ 100) + 加价", unit="元/吨", places=2, vis="internal")
                    raw_key = adj.key
                    float_said = (f"（长边上浮 {text(fp.value)}% 再加 {text(ap.value)} 元/吨后 "
                                  f"{text(adj.value, 2)} 元/吨）")
                elif fp.value:
                    adj = b.calc(f"{pk}:rawf", f"{text(t)}mm{p.glass}原片（按长度上浮）", [rawp.key, fp.key],
                                 op="custom", fn=lambda v: v[0] * (1 + v[1] / 100), formula="原片 × (1 + 上浮 ÷ 100)",
                                 unit="元/吨", places=2, vis="internal")
                    raw_key = adj.key
                    float_said = f"（长边上浮 {text(fp.value)}% 后 {text(adj.value, 2)} 元/吨）"
            tpm = b.calc(f"{pk}:tpm", "吨/㎡", [density.key, thick.key], op="custom",
                         fn=lambda v: v[0] * v[1] / 1000, formula="密度 × 厚度 ÷ 1000", unit="吨/㎡", vis="internal")
            rawm2 = b.calc(f"{pk}:raw", "原片 元/㎡", [raw_key, tpm.key], op="mul", unit="元/㎡", places=4,
                           vis="internal")
            prof = b.param(f"coef:profit:{band}", "利润系数", factor, "",
                           source=Source("coefficient", f"{coef.ref}.profit[{band}]",
                                         f"利润系数（{_band_text(params, band)}）"),
                           vis="internal", edit="admin")
            pane = b.calc(pk, f"{tag} 单片价", [rawm2.key, y_key, breakage.key, prof.key], op="div",
                          unit="元/㎡", places=2, vis="internal")
            parts.append(pane.key)
            steps.append((f"{tag} 单片价",
                           f"{text(rawp.value)} 元/吨{float_said} × {text(tpm.value)} 吨/㎡ = {text(rawm2.value, 4)} 元/㎡，"
                           f"÷ 取材率 {text(b.nodes[y_key].value)} ÷ 破损率 {text(breakage.value)} ÷ 利润系数 "
                           f"{text(prof.value)} = {text(pane.value, 2)} 元/㎡",
                           rawp.source.ref, pane.display()))

        if p.coat in ("单银", "双银") and not layers.supplied:
            cell = find_cell(cells, "coating", coat=p.coat, thickness_mm=p.thickness_mm, length_mm=length_mm)
            where = ""
            if cell is None:
                # 青岛那条线（7500×2440）没有这一档时找另一家（2025 价格表第 16 页河南安彩：6–15mm、到 12 米，2026-12-02）
                cell = find_cell(cells, "coating_far", coat=p.coat, thickness_mm=p.thickness_mm, length_mm=length_mm)
                where = str((cell or {}).get("supplier") or "")
            if cell is None:
                out.why = (f"价表里没有 {text(t)}mm {p.coat} 在长边 {text(D(length_mm))} mm 这一档的镀膜费（coating）")
                return out
            cp = b.param(f"cell:{cell.get('rule_id')}", f"{p.coat}镀膜表价" + (f"（{where}）" if where else ""),
                         cell.get("amount"), "元/㎡",
                         source=_cell_src(cell, f"镀膜 {p.coat}" + (f" {where}" if where else "")),
                         vis="internal", edit="admin")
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
            # 按 0.38mm 一层收（2026-12-02 用户拍板；原先不论多厚都收一层，1.52 与 2.28 一个价）
            n = pvb_layers(f.thickness_mm)
            if n is None:
                out.why = f"PVB 胶片 {text(ft)}mm 不是 0.38mm 的整数倍，定不了按几层收"
                return out
            charge, what = ("supplied_laminate", "带料夹胶") if layers.supplied else ("pvb", "PVB 胶片")
            cell = find_cell(cells, charge, length_m=length_m)
            if cell is None:
                out.why = f"价表里没有长边 {text(D(length_m))} 米这一档的{what}价（{charge}）"
                return out
            label = f"胶片 {i}：{text(ft)}PVB"
            cp = b.param(f"cell:{cell.get('rule_id')}", what, cell.get("amount"), "元/㎡/层",
                         source=_cell_src(cell, what), vis="internal", edit="admin")
            nl = b.param(f"{k0}:film{i}:layers", "层数", n, "层",
                         source=Source("derived", "", f"{text(ft)}mm ÷ 0.38mm 一层"), vis="internal")
            film = b.calc(f"{k0}:film{i}", label, [cp.key, nl.key], op="mul", unit="元/㎡", places=2, vis="internal")
            parts.append(film.key)
            steps.append((label, f"{text(cp.value)} 元/㎡/层 × {n} 层", cp.source.ref, film.display()))
            continue
        # 带料（客户出玻璃）的 SGP 认价表里「带料 SGP」那一类（supplied_sgp，2026-12-03）；这家厂的价表里没有就另议、算不出
        charge, what = ("supplied_sgp", "带料 SGP") if layers.supplied else ("sgp", "SGP")
        if layers.supplied and not has_charge(cells, charge):
            out.why = f"价表里没有带料 SGP 的价（{charge}），价格另议"
            return out
        cell, used = find_tier_cell(cells, charge, "film_mm", f.thickness_mm, tier_policy(params),
                                    origin=f.origin, length_m=length_m, width_m=width_m)
        if cell is None:
            out.why = (f"价表里没有 {f.origin} {text(ft)}mm {what} 在长边 {text(D(length_m))} 米、短边 "
                       f"{text(D(width_m))} 米这一档的价（{charge}）")
            return out
        label = f"胶片 {i}：{text(ft)}{what}（{f.origin}）"
        if used is not None and abs(used - float(ft)) > 1e-9:
            out.notes.append(_tier_said(ft, used, "mm 胶片"))
            label += f"（按 {text(D(used))}mm）"
        cp = b.param(f"cell:{cell.get('rule_id')}", f"{what} 胶片（{f.origin}）", cell.get("amount"), "元/㎡",
                     source=_cell_src(cell, f"{what} {f.origin}"), vis="internal", edit="admin")
        film = b.calc(f"{k0}:film{i}", label, [cp.key], op="sum", unit="元/㎡", places=2, vis="internal")
        parts.append(film.key)
        steps.append((label, f"{text(cp.value)} 元/㎡", cp.source.ref, film.display()))

    if layers.vacuum and layers.films:
        # 抽真空（2025 价格表第 8 页：需抽真空另加 50 元/㎡）
        vac = _surcharge(b, out, cells, "vacuum", f"{k0}:vacuum", "抽真空", "抽真空", {})
        if vac is False:
            return out
        if vac:
            parts.append(vac)

    for i, s in enumerate(layers.spacers, 1):
        sm = D(s.mm)
        cell, used = find_tier_cell(cells, "insulate", "spacer_mm", s.mm, tier_policy(params), length_m=length_m)
        if cell is None:
            out.why = f"价表里没有 {text(sm)}A 间隔条在长边 {text(D(length_m))} 米这一档的中空费（insulate）"
            return out
        ins_label = f"中空 {i}：{text(sm)}A"
        cell_word = f"中空 {text(sm)}A"
        if used is not None and abs(used - float(sm)) > 1e-9:
            out.notes.append(_tier_said(sm, used, "A"))
            ins_label += f"（按 {text(D(used))}A）"
            cell_word = f"中空 {text(D(used))}A"
        cp = b.param(f"cell:{cell.get('rule_id')}", cell_word, cell.get("amount"), "元/㎡",
                     source=_cell_src(cell, cell_word), vis="internal", edit="admin")
        ins = b.calc(f"{k0}:ins{i}", ins_label, [cp.key], op="sum", unit="元/㎡", places=2,
                     vis="internal")
        parts.append(ins.key)
        steps.append((ins_label, f"{text(cp.value)} 元/㎡", cp.source.ref, ins.display()))
        # 中空附加（2026-12-02，2025 价格表第 14 页）：充氩气、暖边（国产 / 进口，各种宽度都照 12A 那个价，用户拍板）、
        # 弯钢中空在平钢基础上上浮（按长边档，9 米以上另议）、进口结构胶
        adds = []
        if s.gas:
            adds.append(("insulate_gas", "gas", f"中空 {i} 充氩气", "充氩气", {"gas": s.gas}))
        if s.warm:
            adds.append(("insulate_warm", "warm", f"中空 {i} {s.warm}暖边", f"{s.warm}暖边", {"origin": s.warm}))
        if any(pp.bend for pp in layers.panes):
            adds.append(("insulate_bent", "bent", f"中空 {i} 弯钢中空上浮", "弯钢中空上浮", {"length_m": length_m}))
        if layers.sealant_import:
            adds.append(("sealant_import", "sealant", f"中空 {i} 进口结构胶", "进口结构胶", {}))
        for charge, suffix, label, word, keys in adds:
            got = _surcharge(b, out, cells, charge, f"{k0}:ins{i}:{suffix}", label, word, keys)
            if got is False:
                return out
            if got:
                parts.append(got)
    if len(layers.spacers) >= 2:
        out.notes.append("价格表写三玻两腔另议，这里两道中空各算一次")

    unit = b.calc(key, "单价", parts, op="sum", unit="元/㎡", places=2, quantize=True, vis="sales",
                  formula="成本模型各层相加", overridable=True, edit="sales",
                  source=Source("cost_model", COST_BOOK_NAME, "成本模型"), note="；".join(dict.fromkeys(out.notes)))
    steps.append(("成本模型合价", f"以上各项相加 = {text(unit.default, 2)} 元/㎡", "", unit.default))
    out.key = key
    return out


def _surcharge(b: Builder, out: CostOut, cells: list[dict], charge: str, node_key: str, label: str, word: str,
               keys: dict):
    """一项每平方米的加价（充氩、暖边、弯钢中空上浮、进口结构胶、抽真空，2026-12-02）。

    返回节点 key；价表里**这一类一格都没有**（这家厂的价表还不认这一项）回 ""，单价照算、note 里说一句没算；
    有这一类、却没有对得上的那一格回 False（`out.why` 写清），整行算不出——不猜。"""
    if not has_charge(cells, charge):
        out.notes.append(f"成本模型价表里还没有「{word}」这一项，没算")
        return ""
    keys = dict(keys)
    length_m = keys.pop("length_m", None)
    cell = find_cell(cells, charge, length_m=length_m, **keys)
    if cell is None:
        where = f"长边 {text(D(length_m))} 米这一档" if length_m is not None else ""
        out.why = f"价表里没有{where}「{word}」的价（{charge}），价格另议"
        return False
    cp = b.param(f"cell:{cell.get('rule_id')}", word, cell.get("amount"), "元/㎡",
                 source=_cell_src(cell, word), vis="internal", edit="admin")
    node = b.calc(node_key, label, [cp.key], op="sum", unit="元/㎡", places=2, vis="internal")
    out.steps.append((label, f"{text(cp.value)} 元/㎡", cp.source.ref, node.display()))
    return node.key
