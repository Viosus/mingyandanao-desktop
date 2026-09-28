"""工厂能不能做、哪些要外协（2026-09-28，参数在 `config/plant.example.yaml`）。

来源是《玻璃深加工厂标准加工工艺》：文档里写明的规矩照判——**没有自有镀膜线、先钢化后镀膜的除特殊说明外
作为外协**；最大可加工尺寸按钢化炉判；有 CNC 与水刀就默认有异形能力。设备的最大 / 最小尺寸文档里是空白，
模板里一律 `TODO(plant)`（用户 2026-09-28：「先做框架」，以后在会话窗口里由 AI 引导内勤回答）。

判法（逐行，全部确定性，铁律 1）：先由这一行的玻璃配置（加上整单的异形 / 钻铣）推出要走哪几道工序，
再逐道查设备有没有、尺寸在不在范围里。每一行落在四种之一：
- ok        能做
- outsource 外协：设备没有、尺寸超了、能力开关是「不能」，或加工要求写了先钢化后镀膜
- unknown   判断不了：用到的参数还是 TODO(plant)，或这一行没写宽高 / 配置读不出——**不当成能做，也不当成不能做**
- confirm   要确认：原片厚度、胶片厚度组合、中空层厚度不在工艺清单里（文档没说它一定外协，就不判外协）
优先级 outsource > unknown > confirm > ok。一单汇总成：工厂能做 / 部分外协（N 行）/ 需外协 / 判断不了 / 要确认。

`missing_params(plant)` 列出还没填的参数（带 label / unit / ask）——以后「AI 在会话里引导回答」就吃它。
报价那边 `pricing.yaml` 的 3300 / 13000 是**报价上限**，不在这里用，两份不混。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.inbox import glass_spec

OK = "ok"
OUTSOURCE = "outsource"
UNKNOWN = "unknown"
CONFIRM = "confirm"
_RANK = {OUTSOURCE: 3, UNKNOWN: 2, CONFIRM: 1, OK: 0}


# ---------------------------------------------------------------- 参数

@dataclass(frozen=True)
class Param:
    equipment: str          # 设备键（temper_flat）；原片那一段是 raw_glass
    name: str               # 设备名（平钢化炉）
    key: str                # 参数键（max_long）；设备有没有 = present
    label: str
    unit: str = ""
    ask: str = ""

    @property
    def title(self) -> str:
        return f"{self.name}{self.label}"


def is_todo(value) -> bool:
    return value is None or str(value).strip().upper().startswith("TODO")


def _num(value) -> float | None:
    if is_todo(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _yes(value) -> bool | None:
    """能力开关：True 能 / False 不能 / None 还没填。"""
    if is_todo(value):
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("能", "是", "有", "yes", "true", "y", "1"):
        return True
    if text in ("不能", "否", "没有", "无", "no", "false", "n", "0"):
        return False
    return None


def _equipment(plant: dict) -> dict:
    eq = (plant or {}).get("equipment") or {}
    return eq if isinstance(eq, dict) else {}


def _param(plant: dict, eq_key: str, key: str) -> tuple[object, Param]:
    eq = _equipment(plant).get(eq_key) or {}
    name = str(eq.get("name") or eq_key)
    if key == "present":
        return eq.get("present"), Param(eq_key, name, "present", "有没有这台设备", "", f"厂里有没有{name}（有 / 没有）？")
    raw = ((eq.get("params") or {}).get(key)) if isinstance(eq.get("params"), dict) else None
    if isinstance(raw, dict):
        return raw.get("value"), Param(eq_key, name, key, str(raw.get("label") or key),
                                       str(raw.get("unit") or ""), str(raw.get("ask") or ""))
    return raw, Param(eq_key, name, key, key)


def missing_params(plant: dict) -> list[Param]:
    """还没填的参数（按设备、参数在配置里的顺序）。以后会话引导就按这张表一项一项问。"""
    out: list[Param] = []
    brands = ((plant or {}).get("raw_glass") or {}).get("brands")
    if is_todo(brands):
        out.append(Param("raw_glass", "原片", "brands", "品牌", "", "厂里常用哪几家的原片（品牌 / 生产线）？"))
    for eq_key, eq in _equipment(plant).items():
        if not isinstance(eq, dict):
            continue
        value, p = _param(plant, eq_key, "present")
        if is_todo(value):
            out.append(p)
        if value is False:
            continue                        # 没有这台设备，它的参数就不用问了
        for key in (eq.get("params") or {}):
            value, p = _param(plant, eq_key, str(key))
            if is_todo(value):
                out.append(p)
    return out


# ---------------------------------------------------------------- 判一行

@dataclass
class _Line:
    status: str = OK
    reasons: list = field(default_factory=list)
    needs: list = field(default_factory=list)       # 判到但没填的 Param

    def mark(self, status: str, reason: str = "", need: Param | None = None) -> None:
        if _RANK[status] > _RANK[self.status]:
            self.status = status
        if reason and reason not in self.reasons:
            self.reasons.append(reason)
        if need is not None and need not in self.needs:
            self.needs.append(need)


def _fmt(v: float) -> str:
    return glass_spec.fmt_mm(v)


def _machine(line: _Line, plant: dict, eq_key: str, long_: float | None, short: float | None) -> bool:
    """查一台设备：有没有、尺寸在不在范围里。返回这台设备能不能用（判断不了也算「不能确定」→ False）。"""
    present, p = _param(plant, eq_key, "present")
    name = p.name
    if present is False:
        line.mark(OUTSOURCE, f"{name}：厂里没有这台设备")
        return False
    if is_todo(present):
        line.mark(UNKNOWN, f"{name}：有没有这台设备还没填", p)
        return False
    fine = True
    checks = (("max_long", long_, "长边", ">"), ("max_short", short, "短边", ">"),
              ("min_long", long_, "长边", "<"), ("min_short", short, "短边", "<"))
    for key, got, side, op in checks:
        eq = _equipment(plant).get(eq_key) or {}
        if key not in (eq.get("params") or {}):
            continue
        value, prm = _param(plant, eq_key, key)
        limit = _num(value)
        if got is None:
            continue
        if limit is None:
            line.mark(UNKNOWN, f"{name}：{prm.label}还没填", prm)
            fine = False
            continue
        if (op == ">" and got > limit) or (op == "<" and got < limit):
            word = "超过最大" if op == ">" else "小于最小"
            line.mark(OUTSOURCE, f"{name}：{side} {_fmt(got)} {word} {_fmt(limit)}")
            fine = False
    return fine


def _switch(line: _Line, plant: dict, eq_key: str, key: str, what: str) -> None:
    value, p = _param(plant, eq_key, key)
    got = _yes(value)
    if got is False:
        line.mark(OUTSOURCE, f"{p.name}：{what}做不了")
    elif got is None:
        line.mark(UNKNOWN, f"{p.name}：{p.label}还没填", p)


def _stackable(total: float, sheets: list[float], max_stack: int) -> bool:
    """总厚度能不能由几张（≤ max_stack）单张叠出来。"""
    sheets = sorted({round(float(s), 2) for s in sheets if s})
    target = round(float(total), 2)
    reach = {0.0}
    for _ in range(max(1, max_stack)):
        reach |= {round(a + s, 2) for a in reach for s in sheets}
        if target in reach:
            return True
    return target in reach


def judge_line(spec: glass_spec.GlassSpec, width, height, plant: dict, *,
               shape: bool = False, drill: bool = False, coat_after_temper: bool = False) -> _Line:
    """判一行。`shape` / `drill`：整单写了异形 / 钻铣；`coat_after_temper`：加工要求写了先钢化后镀膜。"""
    line = _Line()
    if spec.unreadable:
        line.mark(UNKNOWN, f"玻璃配置读不出（{spec.unreadable}）")
        return line
    w, h = _num(width), _num(height)
    if not w or not h:
        line.mark(UNKNOWN, "没写宽高")
        long_ = short = None
    else:
        long_, short = max(w, h), min(w, h)

    raw = (plant or {}).get("raw_glass") or {}
    known = [float(t) for t in (raw.get("thicknesses_mm") or []) if _num(t) is not None]
    for p in spec.panes:
        if known and float(p.thickness_mm) not in known:
            line.mark(CONFIRM, f"原片厚度 {_fmt(p.thickness_mm)}mm 不在工厂常用厚度里")

    # 切割、磨边：每一行都走
    _machine(line, plant, "cutting", long_, short)
    cut_min, _ = _param(plant, "cutting", "thickness_min")
    cut_max, _ = _param(plant, "cutting", "thickness_max")
    for p in spec.panes:
        lo, hi = _num(cut_min), _num(cut_max)
        if (lo is not None and p.thickness_mm < lo) or (hi is not None and p.thickness_mm > hi):
            line.mark(OUTSOURCE, f"自动切割机：{_fmt(p.thickness_mm)}mm 超出能切的厚度")
    _machine(line, plant, "edging", long_, short)

    bent = any(p.bend for p in spec.panes)
    tempered = any(p.temper in (glass_spec.TEMPER_FULL, glass_spec.TEMPER_HALF) for p in spec.panes)
    if tempered:
        _machine(line, plant, "temper_bent" if bent else "temper_flat", long_, short)
    elif bent:
        _machine(line, plant, "hot_bend", long_, short)
    if any(p.homogenized for p in spec.panes):
        _machine(line, plant, "heat_soak", long_, short)

    if spec.films:
        _machine(line, plant, "laminating", long_, short)
        plies, prm = _param(plant, "laminating", "max_plies")
        n = _num(plies)
        if n is None:
            line.mark(UNKNOWN, f"夹胶线：{prm.label}还没填", prm)
        elif len(spec.panes) > n:
            line.mark(OUTSOURCE, f"夹胶线：{len(spec.panes)} 片合片超过最多 {_fmt(n)} 片")
        if any(f.kind == "SGP" for f in spec.films):
            _switch(line, plant, "laminating", "sgp_ok", "SGP 夹胶")
        if bent:
            _switch(line, plant, "laminating", "bent_ok", "弯玻璃夹胶")
        inter = (plant or {}).get("interlayer") or {}
        stack = int(_num(inter.get("max_stack")) or 4)
        for f in spec.films:
            sheets = inter.get("sgp_mm" if f.kind == "SGP" else "pvb_mm") or []
            if sheets and not _stackable(f.thickness_mm, [float(s) for s in sheets], stack):
                line.mark(CONFIRM, f"{f.kind} {_fmt(f.thickness_mm)}mm 叠不出来（工艺清单里的单张厚度凑不成）")

    if spec.spacers:
        _machine(line, plant, "insulating_line", long_, short)
        widths = [float(x) for x in (((plant or {}).get("insulating") or {}).get("spacer_mm") or [])]
        for s in spec.spacers:
            if widths and float(s.mm) not in widths:
                line.mark(CONFIRM, f"中空层 {_fmt(s.mm)}mm 不在工艺清单里")
        if any(s.argon for s in spec.spacers):
            _switch(line, plant, "insulating_line", "argon", "充氩气")
        if len(spec.spacers) >= 2:
            _switch(line, plant, "insulating_line", "three_pane", "三玻两腔")
        if bent:
            _switch(line, plant, "insulating_line", "bent_ok", "弯玻璃中空")

    if shape:
        ok_cnc = _machine(_Line(), plant, "cnc", long_, short)
        ok_jet = _machine(_Line(), plant, "waterjet", long_, short)
        if not (ok_cnc or ok_jet):
            probe = _Line()
            _machine(probe, plant, "cnc", long_, short)
            _machine(probe, plant, "waterjet", long_, short)
            for r in probe.reasons:
                line.mark(probe.status, f"异形：{r}")
            for need in probe.needs:
                line.mark(UNKNOWN, "", need)
    if drill:
        ok_cnc = _machine(_Line(), plant, "cnc", long_, short)
        ok_drill = _machine(_Line(), plant, "drilling", long_, short)
        if not (ok_cnc or ok_drill):
            probe = _Line()
            _machine(probe, plant, "cnc", long_, short)
            _machine(probe, plant, "drilling", long_, short)
            for r in probe.reasons:
                line.mark(probe.status, f"钻铣：{r}")
            for need in probe.needs:
                line.mark(UNKNOWN, "", need)

    if coat_after_temper and spec.has_coating:
        coating = (plant or {}).get("coating") or {}
        if coating.get("temper_after_coat_outsource", True) and not coating.get("own_line", False):
            line.mark(OUTSOURCE, "先钢化后镀膜：工厂没有镀膜线，按工艺标准外协")
    return line


# ---------------------------------------------------------------- 一单

@dataclass
class GroupVerdict:
    config: str
    status: str
    lines: int
    reasons: list = field(default_factory=list)


@dataclass
class Verdict:
    status: str = UNKNOWN          # ok / partial / outsource / unknown / confirm / none
    summary: str = ""
    chip: str = ""                 # 卡片上那枚：只有要外协时才有
    groups: list = field(default_factory=list)
    missing: list = field(default_factory=list)      # 判到但还没填的 Param
    total: int = 0


STATUS_ZH = {OK: "能做", OUTSOURCE: "外协", UNKNOWN: "判断不了", CONFIRM: "要确认"}


def judge(lines: list[dict], plant: dict, *, shape: bool = False, drill: bool = False,
          coat_after_temper: bool = False) -> Verdict:
    """一单的结论。`lines` = 料单逐行（没有料单就是空表）。"""
    v = Verdict(total=len(lines))
    if not lines:
        v.status = "none"
        v.summary = "没收到料单明细，判断不了"
        return v
    buckets: dict[tuple, GroupVerdict] = {}
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    needs: list[Param] = []
    specs: dict[str, glass_spec.GlassSpec] = {}
    for ln in lines:
        config = str(ln.get("product_config") or "").strip()
        spec = specs.get(config) or specs.setdefault(config, glass_spec.read(config))
        res = judge_line(spec, ln.get("width_mm"), ln.get("height_mm"), plant, shape=shape, drill=drill,
                         coat_after_temper=coat_after_temper)
        counts[res.status] += 1
        for n in res.needs:
            if n not in needs:
                needs.append(n)
        key = (config, res.status, tuple(res.reasons))
        g = buckets.get(key)
        if g is None:
            buckets[key] = GroupVerdict(config or "（没写配置）", res.status, 1, list(res.reasons))
        else:
            g.lines += 1
    v.groups = sorted(buckets.values(), key=lambda g: (-_RANK[g.status], g.config))
    v.missing = needs
    total = len(lines)
    if counts[OUTSOURCE]:
        v.status = OUTSOURCE if counts[OUTSOURCE] == total else "partial"
        v.summary = "需外协" if counts[OUTSOURCE] == total else f"部分外协（{counts[OUTSOURCE]} 行）"
        v.chip = "需外协" if counts[OUTSOURCE] == total else f"外协 {counts[OUTSOURCE]} 行"
        if counts[UNKNOWN]:
            v.summary += f"，另有 {counts[UNKNOWN]} 行判断不了"
    elif counts[UNKNOWN]:
        v.status = UNKNOWN
        tail = f"，设备参数还没填 {len(needs)} 个" if needs else ""
        v.summary = f"判断不了（{counts[UNKNOWN]} 行{tail}）"
    elif counts[CONFIRM]:
        v.status = CONFIRM
        v.summary = f"要确认（{counts[CONFIRM]} 行）"
    else:
        v.status = OK
        v.summary = "工厂能做"
    return v


def coat_after_temper_in(texts: list[str], plant: dict) -> bool:
    words = ((plant or {}).get("coating") or {}).get("temper_after_coat_words") or []
    return any(str(w) and str(w) in str(t or "") for t in texts for w in words)
