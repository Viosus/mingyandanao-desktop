"""中融五局联动调价台账与公式引擎（2026-12-10，订单处理 Agent P1）。

定位
----
中融（zr，佛山市中融昊特玻璃有限公司）与五局装饰的合同约定：玻璃单价与卓创资讯网
「江门信义浮法普通白玻 5-8mm 出厂价」联动（合同 5.5 条）。本模块把 7 版调价台账
（《五局-未来城价格确认书.xlsx》价格书 1~7 与各盖章调价书，种子稿
docs/案例1-五局-正奇未来城/中融知识库种子/公司知识-调价台账.md）做成确定性计算，零联网。

口径（全部来自盖章件，人工核对；与种子稿表述有出入处以盖章件为准）
------------------------------------------------------------------
- 台账在 config/pricing.yaml（随包模板 config/pricing.example.yaml）的 `wl_adjust` 段，7 版结构化。
- 基准 A = 80 元/重箱 = 1600 元/吨；每批下单当天卓创价为 B（元/重箱 × 20 = 元/吨）。
- 涨跌 (B-A)/A 绝对值 ≤5% → 不调价（单价调回基准价；台账 (6)：调回原合同价 328，价格书 6 调差一栏写 0）；
  超过 5% → 新单价 = 基准价 ± (B-A)/1000kg × 2.5kg ÷ 0.85 × 玻璃厚度（元/㎡）。
- 金额口径：一律 Decimal 算，单价 round half-up 保两位小数（分）；调差显示保 4 位小数。
- (1)(2)(7) 是单独定价条目（新增规格 / 特殊膜系 / 大小片加工费），不参与 (B-A) 公式；
  价格书 3/4/5/6 的公式只作用于 11 个原合同规格（价格书里就是这 11 行）。
- 价格书 3~6 里「8+1.52PVB+8」玻璃厚度一栏写 16（两片 8mm，胶片厚未计入调差），计算按 16；
  任务描述里写的 17.52 与盖章件不一致，这里以盖章件为准。
- 价格书 3~6 的 11 行调整单价写进配置的 `examples`：parse_adjust_config 每次解析都按公式重算比对，
  对不上当场 ValueError（铁律 1：数字不过确定性校验不放行；铁律 3：缺输入回缺省说明、绝不猜）。
- 纯 bll、零 Qt（铁律 9）；零联网——B 由人工在卓创资讯网查得后传入
  （tools/check_wl_price.py --b-per-crate；对话里联网查走 web_search 工具）。

未验证
------
- 台账 (1)(2) 的新增规格在 (3)「全线下调」后是否仍按原单独价：盖章价格书 3~6 没有这几行，
  本模块按「单独定价条目不参与公式、价不变」处理（与价格书一致）。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from bll.quote_core.num import D, ONE, ZERO, q

# ---------------------------------------------------------------- 台账结构（dataclass）


@dataclass(frozen=True)
class BaseSpec:
    """原合同含税单价表里的一条（价格书 3~6 的一行）。"""

    key: str                 # 台账规格键（如 10L+14A+8弯弧卡槽）
    price: Decimal           # 原合同含税单价（元/㎡）
    thickness_mm: Decimal | None   # 玻璃厚度 mm（价格书 F 列口径；缺 = 算不出调差）
    name: str                # 物资名称（价格书 A 列）
    spec: str                # 规格型号（价格书 B 列）
    note: str                # 备注（价格书 I 列）


@dataclass(frozen=True)
class LedgerItem:
    """单独定价条目（(1)(2)(7) 版里的一条），不参与 (B-A) 公式。"""

    spec: str
    price: Decimal
    thickness_mm: Decimal | None
    note: str


@dataclass(frozen=True)
class FormulaParams:
    """联动调价公式参数（铁律 4：全放配置，程序只读）。"""

    a_price_per_ton: Decimal     # 基准 A（元/吨）
    threshold_pct: Decimal       # 涨跌阈值（%，≤它不调价）
    kg_per_m2_per_ton: Decimal   # 每吨原片折算系数（kg/㎡）
    cut_rate: Decimal            # 取材率


@dataclass(frozen=True)
class AdjustVersion:
    """台账里的一版。公式版有 b_per_ton / formula；单独定价版有 items；两者可同时有。"""

    no: int
    confirmed: date             # 确认日期
    effective: date             # 生效日期（对「自 X 起下单」）
    note: str
    b_per_crate: Decimal | None
    b_per_ton: Decimal | None
    formula: FormulaParams | None
    items: tuple[LedgerItem, ...]


@dataclass(frozen=True)
class WlAdjustLedger:
    """解析好的台账对象。"""

    contract: str
    defaults: FormulaParams            # wl_adjust 顶层的公式参数缺省（版本没写时用）
    base_specs: tuple[BaseSpec, ...]
    versions: tuple[AdjustVersion, ...]     # 按（生效日期, 编号）排好
    draft_head: dict                    # 价格确认书草案抬头（甲方/乙方/合同编号/项目…）

    def base_of(self, key: str) -> BaseSpec | None:
        key = canon(key)
        for s in self.base_specs:
            if canon(s.key) == key:
                return s
        return None

    def version_of(self, no: int) -> AdjustVersion | None:
        for v in self.versions:
            if v.no == no:
                return v
        return None


def draft_header(ledger: WlAdjustLedger) -> dict[str, str]:
    """价格确认书草案抬头六格（tools/check_wl_price.py 生成草案时从这里取）。

    键名必须写在这里而不是只写在 tools/：`tests/test_config_templates_all_read.py` 的闸门
    只扫 activity/bll/ui（tools/ 不算程序代码），配置里每一格都要有 bll 代码读。
    没配的格回空串，照原样留白（铁律 3）。
    """
    head = dict(ledger.draft_head or {})
    return {
        "party_a": str(head.get("party_a", "") or ""),
        "party_b": str(head.get("party_b", "") or ""),
        "rep_a": str(head.get("rep_a", "") or ""),
        "rep_b": str(head.get("rep_b", "") or ""),
        "contract_no": str(head.get("contract_no", "") or ""),
        "project": str(head.get("project", "") or ""),
    }


# ---------------------------------------------------------------- 规格写法归一化
# 只做机械归一（NFKC、大小写、空白、Low-E→L），不做猜匹配；对不上就照缺省说明如实报。


def canon(text) -> str:
    """规格写法归一化：NFKC → 去首尾空白 → 小写 → Low-E 写成 L → 折连续空白。"""
    s = unicodedata.normalize("NFKC", str(text or "")).strip().casefold()
    s = s.replace("low-e", "l")
    return " ".join(s.split())


# ---------------------------------------------------------------- 数字显示（给人看的字）


def _num_said(value: Decimal | None, dec: int = 2) -> str:
    if value is None:
        return "未提供"
    v = value.quantize(ONE.scaleb(-int(dec)), rounding=ROUND_HALF_UP) if dec >= 0 else value
    text = format(v, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _pct_said(pct: Decimal) -> str:
    v = (pct * 100).quantize(Decimal("0.01"))
    text = format(v, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text + "%"


def _as_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- 公式


def adjust_unit_price(base_price, thickness_mm, b_per_ton, a_per_ton, threshold_pct=5, *,
                      kg_per_m2_per_ton=2.5, cut_rate=0.85) -> tuple[Decimal | None, Decimal, bool]:
    """联动调价公式：(新单价, 调差, 是否调整)。

    涨跌 (B-A)/A 绝对值超过阈值：新单价 = 原单价 ± (B-A)/1000kg × kg_per_m2_per_ton ÷ cut_rate × 厚度，
    round half-up 保两位小数（分）；调差保 4 位小数。
    未超阈值：(None, 0, False)——None 表示沿用（台账口径：单价调回基准价，见 price_for）。

    参数缺了 / 读不出 / 取材率 ≤0 / A=0：抛 ValueError（中文说明缺什么），绝不拿缺省数顶上（铁律 3）。
    """
    base = D(base_price)
    thick = D(thickness_mm)
    b = D(b_per_ton)
    a = D(a_per_ton)
    t = D(threshold_pct)
    kg = D(kg_per_m2_per_ton)
    cut = D(cut_rate)
    missing = [name for name, got in (
        ("原单价 base_price", base), ("玻璃厚度 thickness_mm", thick), ("B（元/吨）b_per_ton", b),
        ("基准 A（元/吨）a_per_ton", a), ("阈值 threshold_pct", t),
        ("折算系数 kg_per_m2_per_ton", kg), ("取材率 cut_rate", cut)) if got is None]
    if missing:
        raise ValueError("参数缺失：" + "、".join(missing) + "，算不出调价。")
    if a == 0:
        raise ValueError("基准 A（a_per_ton）不能是 0。")
    if cut <= 0:
        raise ValueError("取材率 cut_rate 要大于 0。")
    pct = (b - a) / a
    if abs(pct) <= t / 100:
        return None, ZERO, False
    delta = (b - a) * kg / cut / 1000 * thick
    return q(base + delta, 2), q(delta, 4), True


# ---------------------------------------------------------------- 按日期取价


@dataclass(frozen=True)
class PriceAnswer:
    """price_for 的结果。price 是 None 时 basis 是缺省说明（缺什么、为什么算不出）。"""

    price: Decimal | None
    version: str
    basis: str


def _spec_keys_said(ledger: WlAdjustLedger) -> str:
    keys = [s.key for s in ledger.base_specs]
    for v in ledger.versions:
        for it in v.items:
            if it.spec not in keys:
                keys.append(it.spec)
    return "、".join(keys)


def price_for(ledger: WlAdjustLedger, order_date, spec_key, base_price_map=None) -> PriceAnswer:
    """某下单日期某规格的适用单价：(单价, 版次, 依据说明)。

    生效区间取最新版：单独定价条目（(1)(2)(7)）优先、只认它自己列的规格；
    原合同规格走最新一个已生效的公式版（(3)~(6)），没到日子回原合同价。
    base_price_map：{规格: 原合同单价}，给了就压过台账里的原合同价（厚度仍从台账取）。
    任何输入缺了 / 对不上 → price=None + 缺省说明（铁律 3），不猜。
    """
    d = _as_date(order_date)
    if d is None:
        return PriceAnswer(None, "", f"订单日期读不出：给的是「{order_date}」，要 YYYY-MM-DD。")
    raw = str(spec_key or "").strip()
    if not raw:
        return PriceAnswer(None, "", "参数缺失：spec（规格，照台账写法，如 10L+14A+8弯弧卡槽）。")
    key = canon(raw)
    base = ledger.base_of(key)
    map_price = None
    if base_price_map:
        for k, v in base_price_map.items():
            if canon(k) == key:
                map_price = D(v)
                if map_price is not None:
                    break
    # 单独定价条目（生效区间取最新版）
    item_hit: tuple[AdjustVersion, LedgerItem] | None = None
    for v in ledger.versions:
        if v.effective > d:
            continue
        for it in v.items:
            if canon(it.spec) == key:
                item_hit = (v, it)
    if item_hit is not None:
        v, it = item_hit
        tail = f"（{it.note}）" if it.note else ""
        return PriceAnswer(it.price, f"第{v.no}版",
                           f"台账第{v.no}版（确认 {v.confirmed.isoformat()}，生效 {v.effective.isoformat()}）"
                           f"单独定价条目：{it.spec} = {_num_said(it.price)} 元/㎡{tail}，不参与联动公式。{v.note}")
    if base is None and map_price is None:
        return PriceAnswer(None, "",
                           f"台账与原合同价里没有这个规格、或它的定价在该下单日期还没生效：「{spec_key}」。"
                           f"台账有的规格：{_spec_keys_said(ledger)}。")
    if base is None:
        return PriceAnswer(None, "",
                           f"台账里没有规格「{spec_key}」的玻璃厚度，算不出调价；只给了原合同价 "
                           f"{_num_said(map_price)} 元/㎡。")
    price = map_price if map_price is not None else base.price
    # 联动公式版（生效区间取最新版）
    fv: AdjustVersion | None = None
    for v in ledger.versions:
        if v.effective <= d and v.formula is not None and v.b_per_ton is not None:
            fv = v
    if fv is None:
        return PriceAnswer(price, "原合同价",
                           f"下单日期 {d.isoformat()} 时台账里没有已生效的联动调价版，"
                           f"按原合同价 {_num_said(price)} 元/㎡。")
    f = fv.formula
    try:
        new, delta, triggered = adjust_unit_price(
            price, base.thickness_mm, fv.b_per_ton, f.a_price_per_ton, f.threshold_pct,
            kg_per_m2_per_ton=f.kg_per_m2_per_ton, cut_rate=f.cut_rate)
    except ValueError as exc:
        return PriceAnswer(None, "", f"算不出：{exc}")
    pct = (fv.b_per_ton - f.a_price_per_ton) / f.a_price_per_ton
    where = f"台账第{fv.no}版（确认 {fv.confirmed.isoformat()}，生效 {fv.effective.isoformat()}）联动调价："
    if triggered:
        return PriceAnswer(new, f"第{fv.no}版",
                           where + f"B={_num_said(fv.b_per_ton)} 元/吨，(B-A)/A={_pct_said(pct)} "
                           f"超过 {_num_said(f.threshold_pct)}%，调差 {_num_said(delta, 4)} 元/㎡，"
                           f"原合同价 {_num_said(price)} 调整为 {_num_said(new)} 元/㎡"
                           f"（公式 (B-A)/1000kg×{_num_said(f.kg_per_m2_per_ton)}kg÷{_num_said(f.cut_rate)}"
                           f"×厚度{_num_said(base.thickness_mm)}mm）。")
    return PriceAnswer(price, f"第{fv.no}版",
                       where + f"B={_num_said(fv.b_per_ton)} 元/吨，(B-A)/A={_pct_said(pct)} "
                       f"未超 {_num_said(f.threshold_pct)}%，单价调回原合同价 {_num_said(price)} 元/㎡。")


# ---------------------------------------------------------------- 解析配置


def parse_adjust_config(cfg: dict) -> WlAdjustLedger:
    """把 config/pricing.yaml（或模板）的 `wl_adjust` 段解析成台账对象。

    解析即校验：缺段、缺数、日期读不出、B 元/重箱×20 与元/吨对不上、examples 与公式重算对不上，
    一律抛 ValueError（中文说明）——数字不过确定性校验不放行（铁律 1）。
    """
    if not isinstance(cfg, dict) or not cfg.get("wl_adjust"):
        raise ValueError("config/pricing.yaml 里没有 wl_adjust 段（中融五局联动调价台账没配）。")
    w = cfg["wl_adjust"]

    def need(section, key, where=""):
        got = D(section.get(key))
        if got is None:
            raise ValueError(f"wl_adjust{where} 的 {key} 缺数或读不出。")
        return got

    defaults = FormulaParams(
        a_price_per_ton=need(w, "base_a_per_ton"),
        threshold_pct=need(w, "threshold_pct"),
        kg_per_m2_per_ton=need(w, "kg_per_m2_per_ton"),
        cut_rate=need(w, "cut_rate"))

    raw_base = w.get("base_prices")
    if not isinstance(raw_base, dict) or not raw_base:
        raise ValueError("wl_adjust.base_prices 缺原合同单价表。")
    base_specs: list[BaseSpec] = []
    for key, entry in raw_base.items():
        if isinstance(entry, (int, float, str)) or entry is None:
            entry = {"price": entry}
        price = D(entry.get("price"))
        if price is None:
            raise ValueError(f"原合同单价表里「{key}」的 price 缺数或读不出。")
        base_specs.append(BaseSpec(
            key=str(key).strip(), price=price, thickness_mm=D(entry.get("thickness_mm")),
            name=str(entry.get("name") or "").strip(), spec=str(entry.get("spec") or "").strip(),
            note=str(entry.get("note") or "").strip()))

    raw_versions = w.get("versions")
    if not isinstance(raw_versions, list) or not raw_versions:
        raise ValueError("wl_adjust.versions 缺调价台账版本。")
    seen: set[int] = set()
    versions: list[AdjustVersion] = []
    for raw in raw_versions:
        no = D(raw.get("no"))
        if no is None or no != no.to_integral_value():
            raise ValueError(f"台账版本 no 缺数或不是整数：{raw.get('no')!r}")
        n = int(no)
        if n in seen:
            raise ValueError(f"台账版本编号重复：{n}")
        seen.add(n)
        confirmed = _as_date(raw.get("confirm_date"))
        effective = _as_date(raw.get("effective_date"))
        if confirmed is None:
            raise ValueError(f"台账第{n}版 confirm_date（确认日期）缺数或读不出，要 YYYY-MM-DD。")
        if effective is None:
            raise ValueError(f"台账第{n}版 effective_date（生效日期）缺数或读不出，要 YYYY-MM-DD。")
        b_crate = D(raw.get("b_per_crate"))
        b_ton = D(raw.get("b_per_ton"))
        if b_ton is None and b_crate is not None:
            b_ton = q(b_crate * 20, 2)
        if b_crate is None and b_ton is not None:
            b_crate = q(b_ton / 20, 2)
        if b_ton is not None and b_crate is not None and q(b_crate * 20, 2) != q(b_ton, 2):
            raise ValueError(f"台账第{n}版 B 元/重箱×20 与元/吨对不上：{_num_said(b_crate)}×20="
                             f"{_num_said(b_crate * 20)}，写的元/吨是 {_num_said(b_ton)}。")
        fraw = raw.get("formula")

        def pick(v, key, fallback):
            got = D(v.get(key)) if isinstance(v, dict) else None
            return fallback if got is None else got

        formula = FormulaParams(
            a_price_per_ton=pick(fraw, "a_price_per_ton", defaults.a_price_per_ton),
            threshold_pct=pick(fraw, "threshold_pct", defaults.threshold_pct),
            kg_per_m2_per_ton=pick(fraw, "kg_per_m2_per_ton", defaults.kg_per_m2_per_ton),
            cut_rate=pick(fraw, "cut_rate", defaults.cut_rate)) if fraw else None
        items: list[LedgerItem] = []
        for skey, entry in (raw.get("items") or {}).items():
            if isinstance(entry, (int, float, str)) or entry is None:
                entry = {"price": entry}
            p = D(entry.get("price"))
            if p is None:
                raise ValueError(f"台账第{n}版条目「{skey}」的 price 缺数或读不出。")
            items.append(LedgerItem(spec=str(skey).strip(), price=p,
                                    thickness_mm=D(entry.get("thickness_mm")),
                                    note=str(entry.get("note") or "").strip()))
        versions.append(AdjustVersion(no=n, confirmed=confirmed, effective=effective,
                                      note=str(raw.get("note") or "").strip(),
                                      b_per_crate=b_crate, b_per_ton=b_ton, formula=formula,
                                      items=tuple(items)))

    ledger = WlAdjustLedger(
        contract=str(w.get("contract") or "").strip(),
        defaults=defaults,
        base_specs=tuple(base_specs),
        versions=tuple(sorted(versions, key=lambda v: (v.effective, v.no))),
        draft_head=dict(w.get("draft_head") or {}))

    # 台账核对示例（价格书 3~6 的盖章数字）重算比对
    for raw in raw_versions:
        ex = raw.get("examples")
        if not ex:
            continue
        n = int(D(raw.get("no")))
        v = ledger.version_of(n)
        if v is None or v.formula is None or v.b_per_ton is None:
            raise ValueError(f"台账第{n}版写了 examples 就要有 formula 与 B（b_per_ton / b_per_crate）。")
        for skey, expected_raw in ex.items():
            base = ledger.base_of(str(skey))
            if base is None:
                raise ValueError(f"台账第{n}版 examples 里的规格「{skey}」不在原合同单价表里。")
            expected = D(expected_raw)
            if expected is None:
                raise ValueError(f"台账第{n}版 examples 里「{skey}」的核对价缺数或读不出。")
            try:
                new, _delta, triggered = adjust_unit_price(
                    base.price, base.thickness_mm, v.b_per_ton, v.formula.a_price_per_ton,
                    v.formula.threshold_pct, kg_per_m2_per_ton=v.formula.kg_per_m2_per_ton,
                    cut_rate=v.formula.cut_rate)
            except ValueError as exc:
                raise ValueError(f"台账第{n}版「{skey}」核对算不出：{exc}") from exc
            got = base.price if not triggered else new
            if q(got, 2) != q(expected, 2):
                raise ValueError(f"台账第{n}版「{skey}」核对价对不上：按公式算 {_num_said(got)}，"
                                 f"examples 里写 {_num_said(expected)}。")
    return ledger
