"""工厂能不能做、哪些要外协（2026-09-28，参数在 `config/plant.example.yaml`）。

来源是《玻璃深加工厂标准加工工艺》：文档里写明的规矩照判——**没有自有镀膜线、先钢化后镀膜的除特殊说明外
作为外协**；最大可加工尺寸按钢化炉判；有 CNC 与水刀就默认有异形能力。设备的最大 / 最小尺寸文档里是空白，
模板里一律 `TODO(plant)`（用户 2026-09-28：「先做框架」，以后在会话窗口里由 AI 引导内勤回答）。

判法（逐行，全部确定性，铁律 1）：先由这一行的玻璃配置（加上整单的异形 / 钻铣）推出要走哪几道工序，
再逐道查设备有没有、尺寸在不在范围里。每一行落在四种之一：
- ok        能做
- outsource 外协：设备没有、超过最大尺寸、能力开关是「不能」，或加工要求写了先钢化后镀膜
- unknown   判断不了：用到的参数还是 TODO(plant)，或这一行没写宽高 / 配置读不出——**不当成能做，也不当成不能做**
- confirm   要确认：原片厚度、胶片厚度组合、中空层厚度不在工艺清单里（文档没说它一定外协，就不判外协）；
            比设备的最小尺寸还小（2026-09-29 用户拍板：厂里真接过比设备表最小值还小的片，得问车间）
参数写「不限」= 填过了、这台设备不单独限这一项（`is_unlimited`），不算没填。
优先级 outsource > unknown > confirm > ok。一单汇总成：都能做 / 外协 N 行（、判断不了 M 行）/ 需外协 / 判断不了 N 行 / 要确认 N 行（2026-12-02 收短）。

`missing_params(plant)` 列出还没填的参数（带 label / unit / ask）。
报价那边 `pricing.yaml` 的 3300 / 13000 是**报价上限**，不在这里用，两份不混。

2026-11-15 补的几样（设备参数调研 + 用户拍板：估计值照常判、软上限每台设备都有、超出 3C 证书范围判要确认）
-------------------------------------------------------------------------------------------------
调研时查出骨架里有五格程序一次都不比（弯钢最小半径、弯钢 Low-E、最小孔径、高压釜长度、四边精磨），这次都接上；
另加几样今天就能算的：
- **软上限**（`confirm_long` / `confirm_short`）每台带尺寸的设备都有：超过它、没超过最大值的判「要确认」；
- 钢化 / 弯钢 / 均质的**厚度范围**、**薄玻璃**做不到满炉那么大、**镀膜玻璃**的最大尺寸、**半钢化**、钢化炉能钢化**哪几银 Low-E**；
- 夹胶：**高压釜**长宽、**成品最厚**、**整片最重**；中空：**成品最厚**、**整片最重**；全厂：**单片最重**（`handling`，
  重量 = 面积 × 各片玻璃厚度之和 × 每平方米每毫米 2.5 公斤，胶片与空气层不算）；
- 弯钢**半径**（料单编号 / 规格里写的「R1500」）、**孔径**（加工要求里写的「Φ6」「孔径 6」）、**四边精磨**（磨边那一项）；
- **3C 证书范围**（`ccc`）：钢化按公称厚度 t≤6、6<t≤12、t>12 三档比最大展开面积，夹层比最小总公称厚度；
  订单写了不打标 / 打客户自带标的不查；没有 3C 证书而订单要打 3C 标的判要确认。
这些「次要」的格**没填就不查**（不判判断不了：一格没填就让整单卡住，正是调研说的「把能力表读死」），填了才比；
超过最大的判外协、小于最小的判要确认，同原来的尺寸口径（弯钢最小半径、弯 Low-E 例外：前者弯不出来判外协，
后者同另几个「弯玻璃能不能…」的开关，没填判判断不了）。夹胶中空（又有胶片又有空气层）不知道哪几片夹在一起，
夹胶那一段的成品厚度与重量不查，中空那一段照整片查。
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


def is_unlimited(value) -> bool:
    """「不限」：这台设备不单独限这一项（2026-09-29）。

    两种来源：厂里的工艺表上写的就是「不限」（夹胶线最多合几片）；表上只给了一个最大值、没给宽，
    宽由每一行都要走的切割 / 磨边 / 钢化管着（工艺文档原话：「工厂可加工玻璃的最大尺寸，按照钢化炉
    可加工最大尺寸判断」）。与 `TODO(plant)` 不一样——那是「还没填、判断不了」，这是「填过了、不设限」。
    词表与下发时的校验同一份（`bll/auth/plant_provision.UNLIMITED_WORDS`）。"""
    from bll.auth.plant_provision import UNLIMITED_WORDS

    return isinstance(value, str) and value.strip() in UNLIMITED_WORDS


def _num(value) -> float | None:
    if is_todo(value) or is_unlimited(value):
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
        if _yes(value) is False:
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
    has = _yes(present)                 # 「没有」「否」这类中文写法与 false 同义（下发校验放行的就是这几种）
    if has is False:
        line.mark(OUTSOURCE, f"{name}：没有这台设备")
        return False
    if has is None:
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
        if got is None or is_unlimited(value):
            continue
        limit = _num(value)
        if limit is None:
            line.mark(UNKNOWN, f"{name}：{prm.label}还没填", prm)
            fine = False
            continue
        if op == ">" and got > limit:
            line.mark(OUTSOURCE, f"{name}：{side} {_fmt(got)} 超过 {_fmt(limit)}")
            fine = False
        elif op == "<" and got < limit:
            # 小于最小值只判「要确认」、不判外协（2026-09-29 用户拍板）：厂里真接过比设备表上写的最小值
            # 还小的片（一份真合同里 254×2639 的钢化夹胶中空，设备表写钢化炉最小 400），小片多半另有办法，
            # 能不能做得问车间。超过最大值照旧判外协——炉子放不进去就是放不进去。
            line.mark(CONFIRM, f"{name}：{side} {_fmt(got)} 小于 {_fmt(limit)}")
            fine = False
    # 「超过多长 / 多宽要跟车间确认」（软上限；2026-10-19 平钢化炉长边起头，2026-11-15 用户拍板每台设备的长短边都有）：
    # 设备表与作业指导书对不上时两个数都收得进去——最大值照设备表，这一格照知识页「超过 N 的单子要跟车间确认」；
    # 超过它、没超过最大值的判要确认；没填不算判断不了
    for key, got, side, top_key in (("confirm_long", long_, "长边", "max_long"),
                                    ("confirm_short", short, "短边", "max_short")):
        limit = _opt(plant, eq_key, key)
        if limit is None or got is None or got <= limit:
            continue
        top_n = _num(_param(plant, eq_key, top_key)[0])
        if top_n is None or got <= top_n:
            line.mark(CONFIRM, f"{name}：{side} {_fmt(got)} 超过 {_fmt(limit)}")
            fine = False
    return fine


def _either(line: _Line, plant: dict, eq_keys, long_, short, what: str) -> None:
    """几台设备任一台能做就行（异形：CNC 或水刀；钻铣：CNC 或钻孔机）。

    都做不了时：**只要有一台还判断不了，整体就是判断不了**，不是外协（2026-09-28 复核：CNC 超了、水刀的参数
    还没填，原先整行判「需外协」，连「水刀：最大长边还没填」都被当成外协的理由）；否则**有一台只是「要确认」**
    （比最小值小，2026-09-29），整体就是要确认；几台都是外协才外协。"""
    probes = [_Line() for _ in eq_keys]
    if any(_machine(p, plant, k, long_, short) for p, k in zip(probes, eq_keys)):
        return
    got = {p.status for p in probes}
    status = UNKNOWN if UNKNOWN in got else CONFIRM if CONFIRM in got else OUTSOURCE
    for p in probes:
        for r in p.reasons:
            line.mark(status, f"{what}：{r}")
        for need in p.needs:
            line.mark(UNKNOWN, "", need)


def _switch(line: _Line, plant: dict, eq_key: str, key: str, what: str) -> None:
    value, p = _param(plant, eq_key, key)
    got = _yes(value)
    if got is False:
        line.mark(OUTSOURCE, f"{p.name}：{what}做不了")
    elif got is None:
        line.mark(UNKNOWN, f"{p.name}：{p.label}还没填", p)


def _opt(plant: dict, eq_key: str, key: str) -> float | None:
    """次要的一格（2026-11-15）：填了数才查。没这一格、TODO(plant)、「不限」一律回 None（= 不查）。"""
    eq = _equipment(plant).get(eq_key) or {}
    if key not in (eq.get("params") or {}):
        return None
    return _num(_param(plant, eq_key, key)[0])


def _opt_switch(line: _Line, plant: dict, eq_key: str, key: str, what: str) -> None:
    """次要的开关：写明了「不能」才判外协；没填不查（不像 `_switch` 那样判判断不了）。"""
    eq = _equipment(plant).get(eq_key) or {}
    if key not in (eq.get("params") or {}):
        return
    value, p = _param(plant, eq_key, key)
    if _yes(value) is False:
        line.mark(OUTSOURCE, f"{p.name}：{what}做不了")


def _section_num(plant: dict, section: str, key: str) -> float | None:
    node = (plant or {}).get(section) or {}
    return _num(node.get(key)) if isinstance(node, dict) else None


def _thickness_range(line: _Line, plant: dict, eq_key: str, panes) -> None:
    """这台设备的厚度范围（次要，没填不查）：比最厚还厚判外协、比最薄还薄判要确认（同尺寸的口径）。"""
    lo, hi = _opt(plant, eq_key, "thickness_min"), _opt(plant, eq_key, "thickness_max")
    if lo is None and hi is None:
        return
    name = _param(plant, eq_key, "present")[1].name
    for p in panes:
        t = float(p.thickness_mm)
        if hi is not None and t > hi:
            line.mark(OUTSOURCE, f"{name}：{_fmt(t)}mm 超过最厚 {_fmt(hi)}mm")
        elif lo is not None and t < lo:
            line.mark(CONFIRM, f"{name}：{_fmt(t)}mm 小于最薄 {_fmt(lo)}mm")


#: 写了 Low-E 时每一种几银对应平钢化炉的哪一格（2026-11-15）
_LOWE_KEYS = {"单银": "lowe_single", "双银": "lowe_double", "三银": "lowe_triple"}


def _lowe_coat(pane, plant: dict) -> str:
    """这一片是哪一种 Low-E：写了几银照写的；写了 Low-E 没写几银按 `raw_glass.lowe_default_coat`；不是 Low-E 回空串。"""
    coat = str(getattr(pane, "coat", "") or "")
    if coat == "?":
        coat = str(((plant or {}).get("raw_glass") or {}).get("lowe_default_coat") or "单银")
    return coat if coat in _LOWE_KEYS else ""


def weight_kg(spec: glass_spec.GlassSpec, long_: float, short: float, plant: dict) -> float:
    """一片成品大约多重（公斤）：面积 × 各片玻璃厚度之和 × 每平方米每毫米多少公斤（`handling.kg_per_m2_mm`，缺省 2.5）。
    胶片与空气层不算。估出来的数——用户 2026-11-15：「估计值就是估计值，说明精确数字没那么重要」。"""
    per = _section_num(plant, "handling", "kg_per_m2_mm") or 2.5
    return long_ * short / 1e6 * sum(float(p.thickness_mm) for p in spec.panes) * per


def total_mm(spec: glass_spec.GlassSpec, *, spacers: bool = True) -> float | None:
    """成品公称总厚：各片玻璃 + 胶片（+ 空气层）。有一层没写厚度（「15+pvb+15」）回 None：总厚不知道，不拿少算的数去比。"""
    layers = [p.thickness_mm for p in spec.panes] + [f.thickness_mm for f in spec.films]
    if spacers:
        layers += [s.mm for s in spec.spacers]
    if any(v is None for v in layers):
        return None
    return sum(float(v) for v in layers)


def _weight(line: _Line, plant: dict, eq_key: str | None, kg: float) -> None:
    """单片最重：`eq_key` 为 None 比全厂那一格（`handling.max_weight_kg`），否则比那台设备的 `max_weight_kg`。没填不查。"""
    if eq_key is None:
        limit, who = _section_num(plant, "handling", "max_weight_kg"), "单片"
    else:
        limit, who = _opt(plant, eq_key, "max_weight_kg"), _param(plant, eq_key, "present")[1].name
    if limit is not None and kg > limit:
        line.mark(OUTSOURCE, f"{who}：约 {_fmt(round(kg))} 公斤，超过 {_fmt(limit)} 公斤")


#: 3C 证书按公称厚度划的三档（CNCA-C13-01:2026 附件 1）：(这一档最厚, 那一格)
_CCC_BANDS = ((6.0, "tempered_t6_max_area_m2"), (12.0, "tempered_t12_max_area_m2"),
              (float("inf"), "tempered_over12_max_area_m2"))


def _ccc(line: _Line, plant: dict, spec: glass_spec.GlassSpec, long_, short, mark: str) -> None:
    """3C 证书范围（2026-11-15；超出判要确认，不判外协——用户：3C 是国家通用标准，外协的厂也要看）。

    `mark`：订单「马克」那一项的值。写了不打标 / 打客户自带标的不查（不打本厂的 3C 标）；空着（没提）照查。"""
    mark = str(mark or "").strip()
    if mark.startswith("不打") or "客户" in mark:
        return
    tempered = [p for p in spec.panes if p.temper in (glass_spec.TEMPER_FULL, glass_spec.TEMPER_HALF)]
    if not tempered and not spec.films:
        return
    has = _yes(((plant or {}).get("ccc") or {}).get("has_cert"))
    if has is False:
        if mark.startswith(("打CCC", "打3C")):
            line.mark(CONFIRM, "3C：没有证书")
        return
    if long_ is not None and short is not None:
        area = long_ * short / 1e6
        for p in tempered:
            t = float(p.thickness_mm)
            band = next(b for b in _CCC_BANDS if t <= b[0])
            limit = _section_num(plant, "ccc", band[1])
            if limit is not None and area > limit:
                line.mark(CONFIRM, f"3C：{_fmt(t)}mm 钢化 {_fmt(round(area, 2))}㎡ 超过证书上限 {_fmt(limit)}㎡")
    least = _section_num(plant, "ccc", "laminated_min_total_mm")
    if spec.films and not spec.spacers and least is not None:
        total = total_mm(spec, spacers=False)
        if total is not None and total < least:
            line.mark(CONFIRM, f"3C：夹层总厚 {_fmt(total)}mm 小于证书下限 {_fmt(least)}mm")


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


def _flat_furnace(line: _Line, plant: dict, panes, long_, short) -> None:
    """平钢化炉：尺寸（`_machine`）+ 次要的几格——厚度范围、半钢化、哪几银 Low-E、薄玻璃与镀膜玻璃的最大尺寸。"""
    _machine(line, plant, "temper_flat", long_, short)
    _thickness_range(line, plant, "temper_flat", panes)
    if any(p.temper == glass_spec.TEMPER_HALF for p in panes):
        _opt_switch(line, plant, "temper_flat", "hs_ok", "半钢化")
    for coat in dict.fromkeys(_lowe_coat(p, plant) for p in panes):
        if coat:
            _opt_switch(line, plant, "temper_flat", _LOWE_KEYS[coat], f"钢化{coat} Low-E")
    if long_ is None:
        return
    thin = _opt(plant, "temper_flat", "thin_below_mm")
    if thin is not None and any(float(p.thickness_mm) <= thin for p in panes):
        for key, got, side in (("thin_max_long", long_, "长边"), ("thin_max_short", short, "短边")):
            limit = _opt(plant, "temper_flat", key)
            if limit is not None and got > limit:
                line.mark(OUTSOURCE, f"平钢化炉：{_fmt(thin)}mm 以下薄玻璃{side} {_fmt(got)} 超过 {_fmt(limit)}")
    if any(p.coat for p in panes):
        for key, got, side in (("coated_max_long", long_, "长边"), ("coated_max_short", short, "短边")):
            limit = _opt(plant, "temper_flat", key)
            if limit is not None and got > limit:
                line.mark(OUTSOURCE, f"平钢化炉：镀膜玻璃{side} {_fmt(got)} 超过 {_fmt(limit)}")


def judge_line(spec: glass_spec.GlassSpec, width, height, plant: dict, *,
               shape: bool = False, drill: bool = False, coat_after_temper: bool = False,
               fine_edge: bool = False, mark: str = "", holes=(), radius: float | None = None) -> _Line:
    """判一行。`shape` / `drill`：整单写了异形 / 钻铣；`coat_after_temper`：加工要求写了先钢化后镀膜；
    `fine_edge`：磨边写了精磨四边；`mark`：马克那一项的值（3C 证书范围用）；`holes`：加工要求里写的孔径（毫米）；
    `radius`：这一片的弯钢半径（料单编号 / 规格里写的 R 几）。后四样 2026-11-15 加的，不给就不查。"""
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
            line.mark(CONFIRM, f"原片 {_fmt(p.thickness_mm)}mm 不是常用厚度")

    # 切割、磨边：每一行都走
    _machine(line, plant, "cutting", long_, short)
    cut_min, _ = _param(plant, "cutting", "thickness_min")
    cut_max, _ = _param(plant, "cutting", "thickness_max")
    for p in spec.panes:
        lo, hi = _num(cut_min), _num(cut_max)
        if (lo is not None and p.thickness_mm < lo) or (hi is not None and p.thickness_mm > hi):
            # 要确认、不判外协：工艺文档写的是切割机「一般 3-22mm」，又把 22、25 列为在用的原片厚度
            line.mark(CONFIRM, f"自动切割机：{_fmt(p.thickness_mm)}mm 超出 "
                               f"{_fmt(lo) if lo is not None else '?'}–{_fmt(hi) if hi is not None else '?'}mm")
    _machine(line, plant, "edging", long_, short)
    if fine_edge:
        _opt_switch(line, plant, "edging", "four_edge_fine", "四边精磨")

    bent = any(p.bend for p in spec.panes)
    tempered_panes = [p for p in spec.panes if p.temper in (glass_spec.TEMPER_FULL, glass_spec.TEMPER_HALF)]
    if tempered_panes and bent:
        _machine(line, plant, "temper_bent", long_, short)
        bent_panes = [p for p in tempered_panes if p.bend] or tempered_panes
        _thickness_range(line, plant, "temper_bent", bent_panes)
        if any(_lowe_coat(p, plant) for p in bent_panes):
            _switch(line, plant, "temper_bent", "lowe_ok", "弯 Low-E")
        if radius is not None:
            lo, hi = _opt(plant, "temper_bent", "radius_min"), _opt(plant, "temper_bent", "radius_max")
            if lo is not None and radius < lo:
                line.mark(OUTSOURCE, f"弯钢化炉：半径 R{_fmt(radius)} 小于 {_fmt(lo)}")
            elif hi is not None and radius > hi:
                line.mark(CONFIRM, f"弯钢化炉：半径 R{_fmt(radius)} 大于 {_fmt(hi)}")
    elif tempered_panes:
        _flat_furnace(line, plant, tempered_panes, long_, short)
    elif bent:
        _machine(line, plant, "hot_bend", long_, short)
    if any(p.homogenized for p in spec.panes):
        _machine(line, plant, "heat_soak", long_, short)
        _thickness_range(line, plant, "heat_soak", [p for p in spec.panes if p.homogenized])

    if spec.films:
        _machine(line, plant, "laminating", long_, short)
        for key, got, side in (("autoclave_long", long_, "长"), ("autoclave_short", short, "宽")):
            limit = _opt(plant, "laminating", key)
            if limit is not None and got is not None and got > limit:
                line.mark(OUTSOURCE, f"高压釜：{side} {_fmt(got)} 超过 {_fmt(limit)}")
        if not spec.spacers:            # 夹胶中空不知道哪几片夹在一起：夹胶这一段的厚度与重量不查
            most = _opt(plant, "laminating", "max_total_mm")
            total = total_mm(spec, spacers=False)
            if most is not None and total is not None and total > most:
                line.mark(OUTSOURCE, f"夹胶线：成品总厚 {_fmt(total)}mm 超过最厚 {_fmt(most)}mm")
            if long_ is not None:
                _weight(line, plant, "laminating", weight_kg(spec, long_, short, plant))
        plies, prm = _param(plant, "laminating", "max_plies")
        n = _num(plies)
        if is_unlimited(plies):
            pass
        elif n is None:
            line.mark(UNKNOWN, f"夹胶线：{prm.label}还没填", prm)
        elif len(spec.panes) > n:
            line.mark(OUTSOURCE, f"夹胶线：{len(spec.panes)} 片合片超过 {_fmt(n)} 片")
        if any(f.kind == "SGP" for f in spec.films):
            _switch(line, plant, "laminating", "sgp_ok", "SGP 夹胶")
        if bent:
            _switch(line, plant, "laminating", "bent_ok", "弯玻璃夹胶")
        inter = (plant or {}).get("interlayer") or {}
        stack = int(_num(inter.get("max_stack")) or 4)
        for f in spec.films:
            sheets = inter.get("sgp_mm" if f.kind == "SGP" else "pvb_mm") or []
            if sheets and f.thickness_mm is not None and not _stackable(f.thickness_mm, [float(s) for s in sheets], stack):
                line.mark(CONFIRM, f"{f.kind} {_fmt(f.thickness_mm)}mm 叠不出来")

    if spec.spacers:
        _machine(line, plant, "insulating_line", long_, short)
        insulating = (plant or {}).get("insulating") or {}
        widths = [float(x) for x in (insulating.get("spacer_mm") or []) if _num(x) is not None]
        spacer_max = _num(insulating.get("spacer_max_mm"))    # 「中空层厚度小于 30」这种只给上限的写法（2026-10-19）
        for s in spec.spacers:
            if s.mm is None:
                continue                # 中空层没写多宽：不比
            if spacer_max is not None and float(s.mm) > spacer_max:
                line.mark(CONFIRM, f"中空层 {_fmt(s.mm)}mm 超过 {_fmt(spacer_max)}mm")
            elif widths and float(s.mm) not in widths:
                line.mark(CONFIRM, f"中空层 {_fmt(s.mm)}mm 不在工艺清单里")
        if any(s.argon for s in spec.spacers):
            _switch(line, plant, "insulating_line", "argon", "充氩气")
        if len(spec.spacers) >= 2:
            _switch(line, plant, "insulating_line", "three_pane", "三玻两腔")
        if bent:
            _switch(line, plant, "insulating_line", "bent_ok", "弯玻璃中空")
        most = _opt(plant, "insulating_line", "unit_max_mm")
        unit = total_mm(spec)
        if most is not None and unit is not None and unit > most:
            line.mark(OUTSOURCE, f"中空生产线：成品总厚 {_fmt(unit)}mm 超过最厚 {_fmt(most)}mm")
        if long_ is not None:
            _weight(line, plant, "insulating_line", weight_kg(spec, long_, short, plant))

    if long_ is not None:
        _weight(line, plant, None, weight_kg(spec, long_, short, plant))
    _ccc(line, plant, spec, long_, short, mark)

    if shape:
        _either(line, plant, ("cnc", "waterjet"), long_, short, "异形")
    if drill:
        _either(line, plant, ("cnc", "drilling"), long_, short, "钻铣")
        smallest = _opt(plant, "drilling", "hole_min")
        dias = [float(d) for d in holes or () if d]
        if smallest is not None and dias and min(dias) < smallest:
            line.mark(CONFIRM, f"钻孔：孔径 {_fmt(min(dias))} 小于 {_fmt(smallest)}")

    if coat_after_temper and spec.has_coating:
        coating = (plant or {}).get("coating") or {}
        if coating.get("temper_after_coat_outsource", True) and not coating.get("own_line", False):
            line.mark(OUTSOURCE, "先钢化后镀膜：没有镀膜线")
    return line


# ---------------------------------------------------------------- 一单

@dataclass
class GroupVerdict:
    config: str
    status: str
    lines: int
    reasons: list = field(default_factory=list)
    #: 每条理由自己的结论：[(结论码, 摆出来的那句), …]（AI 照知识库按产品判的那一段才有，`capability_ai.verdict_of`；
    #: 工艺审核逐片并它时按条认，2026-10-20）。空 = 每条的结论都是 `status`
    items: list = field(default_factory=list)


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
    """一单的结论。`lines` = 料单逐行（没有料单就是空表）。不是玻璃的那几行（铝单板、副框…）不判（2026-12-08）。"""
    specs: dict[str, glass_spec.GlassSpec] = {}
    for ln in lines:
        config = str(ln.get("product_config") or "").strip()
        if config not in specs:
            specs[config] = glass_spec.read(config)
    lines = [ln for ln in lines if not specs[str(ln.get("product_config") or "").strip()].not_glass]
    v = Verdict(total=len(lines))
    if not lines:
        v.status = "none"
        v.summary = "没收到料单明细，判断不了"
        return v
    buckets: dict[tuple, GroupVerdict] = {}
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    needs: list[Param] = []
    for ln in lines:
        config = str(ln.get("product_config") or "").strip()
        spec = specs[config]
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
        v.summary = "需外协" if counts[OUTSOURCE] == total else f"外协 {counts[OUTSOURCE]} 行"
        v.chip = "需外协" if counts[OUTSOURCE] == total else f"外协 {counts[OUTSOURCE]} 行"
        if counts[UNKNOWN]:
            v.summary += f"、判断不了 {counts[UNKNOWN]} 行"
    elif counts[UNKNOWN]:
        v.status = UNKNOWN
        v.summary = f"判断不了 {counts[UNKNOWN]} 行"
    elif counts[CONFIRM]:
        v.status = CONFIRM
        v.summary = f"要确认 {counts[CONFIRM]} 行"
    else:
        v.status = OK
        v.summary = "都能做"
    return v


def coat_after_temper_in(texts: list[str], plant: dict) -> bool:
    words = ((plant or {}).get("coating") or {}).get("temper_after_coat_words") or []
    return any(str(w) and str(w) in str(t or "") for t in texts for w in words)
