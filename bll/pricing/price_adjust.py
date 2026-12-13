"""联动调价台账与公式引擎（2026-12-10 订单处理 Agent P1；2026-12-12 台账从随包配置挪进各厂自己的公司库）。

定位
----
有的合同约定玻璃单价跟一个原片价格联动：基准价 A、每批下单当天的价 B，涨跌超过阈值就按公式调。第一份是中融（zr）
一份玻璃采购合同的台账（价格确认书 1~7 与各盖章调价书；种子 `docs/案例1-五局-正奇未来城/中融知识库种子/调价台账.yaml`）。
本模块把一份合同的调价台账（原合同单价表 + 一版一版的价格确认书）做成确定性计算，零联网。

台账存在哪（2026-12-12 拍板）
---------------------------
用户：台账挪进那一家自己的公司库（零 DDL）；以后的版本在明言AI 里加、过确认卡片；写进真库之前先把清单给用户看。
- 一份合同一行 `form_drafts`：`form_key = "price-adjust:" + 编号`（编号只许小写字母、数字、`_` `.` `-`，最多 64 个字；
  第一份种子用 `wl`）、`order_id` 空着、`title` = 合同名、`values_json` = 台账那一份 dict（形状同原先
  `config/pricing.example.yaml` 的 `wl_adjust` 段）。公司库按公司分，只有那一家看得到；老客户端只认自己的 form_key，碰不到这几行。
  `form_drafts` 的唯一索引是 `(form_key, COALESCE(order_id, -1))`，一份合同正好一行。
- 列全部台账按 `SUBSTR(form_key, 1, N) = ?`（同 `bll/store/file_shares.py`）；不用 LIKE（`dbapi` 对带参数的语句做
  `query % args`，`%` 当格式符；`_` 在 LIKE 里还是通配）。
- 读写只经这里：`list_ledgers` / `load_ledger` / `has_ledger` 读，`save_ledger` / `add_version` 写。写之前先拿
  `parse_adjust_config` 校**要存进去的那一份**（JSON 往返之后的样子），过不了一个字不写；`add_version` 是读了再写，
  写的那一下带上读到的原文做条件 UPDATE，中间被别处改过就不写、说一句（两台机器同时加版不会丢一版）。
  加的那一版生效日期不许早于台账里最新的一版（日期写错会悄悄改掉过去那段时间下的单的价）。
  加一版的校验全在 `plan_version`（不写库）：明言AI 在弹确认卡之前也调它，做不了的一版不让人确认（2026-12-12 复核）。
- 这份种子与 `tools/check_wl_price.py`（零联网试算，缺省读种子）都不随包发；随包的 `config/pricing.example.yaml`
  不再有这一段（一家厂的合同名、人名电话、合同条款号不许随包发给每一家）。写种子进真库的脚本缺省只列不写。

口径（全部来自盖章件，人工核对；与种子稿表述有出入处以盖章件为准）
------------------------------------------------------------------
- 基准 A = 80 元/重箱 = 1600 元/吨；每批下单当天的原片价为 B（元/重箱 × 20 = 元/吨，一吨 20 重箱是行业换算）。
  A 取那一版自己的公式参数（种子台账各版都是 1600），**不接上一版调出来的新价**。
- 涨跌 (B-A)/A 绝对值 ≤ 阈值（5%）→ 不调价（单价调回原合同价，不是上一版的单价；台账 (6)：调回原合同价 328，
  价格书 6 调差一栏写 0）；超过 → 新单价 = 原合同价 ± (B-A)/1000kg × 2.5kg ÷ 0.85 × 玻璃厚度（元/㎡）。
  A、阈值、2.5、0.85 都是台账里的数。
- 金额口径：一律 Decimal 算，单价 round half-up 保两位小数（分）；调差显示保 4 位小数。
- (1)(2)(7) 是单独定价条目（新增规格 / 特殊膜系 / 大小片加工费），不参与 (B-A) 公式；
  价格书 3/4/5/6 的公式只作用于 11 个原合同规格（价格书里就是这 11 行）。
- 价格书 3~6 里「8+1.52PVB+8」玻璃厚度一栏写 16（两片 8mm，胶片厚未计入调差），计算按 16；
  任务描述里写的 17.52 与盖章件不一致，这里以盖章件为准。
- 价格书 3~6 的 11 行调整单价写进台账各版的 `examples`：parse_adjust_config 每次解析都按公式重算比对，
  对不上当场 ValueError（铁律 1：数字不过确定性校验不放行；铁律 3：缺输入回缺省说明、绝不猜）。
- 草案备注里联动的是哪个价写在台账的 `index_name`（照合同原文；2026-12-12 起，原先写死在 `wl_draft.py`）。
- 纯 bll、零 Qt（铁律 9）；零联网——B 由人工在原片价格网站查得后传入
  （tools/check_wl_price.py --b-per-crate；对话里联网查走 web_search 工具）。

未验证
------
- 台账 (1)(2) 的新增规格在 (3)「全线下调」后是否仍按原单独价：盖章价格书 3~6 没有这几行，
  本模块按「单独定价条目不参与公式、价不变」处理（与价格书一致）。
"""

from __future__ import annotations

import json
import re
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
    """联动调价公式参数（铁律 4：全是台账里的数，程序只读）。"""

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
    defaults: FormulaParams            # 台账顶层的公式参数缺省（版本没写时用）
    base_specs: tuple[BaseSpec, ...]
    versions: tuple[AdjustVersion, ...]     # 按（生效日期, 编号）排好
    draft_head: dict                    # 价格确认书草案抬头（甲方/乙方/合同编号/项目…）
    index_name: str = ""                # 联动的是哪个价（照合同原文，草案备注里照印；没写回空串）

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
    """价格确认书草案抬头六格（`bll/pricing/wl_draft.py` 生成草案时从这里取，读法只此一份）。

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
    未超阈值：(None, 0, False)——None 表示不调（台账口径：单价调回原合同价，见 price_for）。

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
    规格缺了那一句举的例子取这份台账的第一个规格（2026-12-12 起；原先写死一家合同里的规格）。
    """
    d = _as_date(order_date)
    if d is None:
        return PriceAnswer(None, "", f"订单日期读不出：给的是「{order_date}」，要 YYYY-MM-DD。")
    raw = str(spec_key or "").strip()
    if not raw:
        example = f"，如 {ledger.base_specs[0].key}" if ledger.base_specs else ""
        return PriceAnswer(None, "", f"参数缺失：spec（规格，照台账写法{example}）。")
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


# ---------------------------------------------------------------- 解析台账


def _ledger_dict(cfg) -> dict:
    """`{"wl_adjust": {...}}`（原先随包配置里那一段的样子，种子 YAML 照它写）或台账那一份 dict 本身 → 台账那一份。"""
    if isinstance(cfg, dict) and "wl_adjust" in cfg:
        w = cfg.get("wl_adjust")
        if not isinstance(w, dict) or not w:
            raise ValueError("调价台账是空的（wl_adjust 那一段没有内容）。")
        return w
    if isinstance(cfg, dict) and ("versions" in cfg or "base_prices" in cfg):
        return cfg
    raise ValueError("没有调价台账：既没有 wl_adjust 段，也不是台账本身（没有 base_prices / versions）。")


def _check_formula(f: FormulaParams, where: str) -> None:
    """公式参数要说得通：A、取材率大于 0，阈值不是负数（算出来的价才不会是除零或永远调价）。"""
    if f.a_price_per_ton <= 0:
        raise ValueError(f"{where}的基准 A 要大于 0。")
    if f.cut_rate <= 0:
        raise ValueError(f"{where}的取材率要大于 0。")
    if f.threshold_pct < 0:
        raise ValueError(f"{where}的不调价涨跌幅不能是负数。")


def parse_adjust_config(cfg) -> WlAdjustLedger:
    """把一份调价台账解析成台账对象。收两种写法：`{"wl_adjust": {...}}` 或台账那一份 dict 本身（公司库里存的就是它）。

    解析即校验：缺数、日期读不出、B 元/重箱×20 与元/吨对不上、公式参数说不通、examples 与公式重算对不上、
    哪一块写法不对（该是一组键值的是别的东西），一律抛 ValueError（中文说明）——数字不过确定性校验不放行（铁律 1）。
    数从明言AI 交来的参数也走这里，所以写法不对也要说成 ValueError，不许漏出 AttributeError。
    """
    w = _ledger_dict(cfg)

    def need(section, key, zh):
        got = D(section.get(key))
        if got is None:
            raise ValueError(f"调价台账的 {key}（{zh}）缺数或读不出。")
        return got

    defaults = FormulaParams(
        a_price_per_ton=need(w, "base_a_per_ton", "基准 A，元/吨"),
        threshold_pct=need(w, "threshold_pct", "不调价的涨跌幅，%"),
        kg_per_m2_per_ton=need(w, "kg_per_m2_per_ton", "公式折算系数，kg/㎡"),
        cut_rate=need(w, "cut_rate", "取材率"))
    _check_formula(defaults, "调价台账公式参数")

    raw_base = w.get("base_prices")
    if not isinstance(raw_base, dict) or not raw_base:
        raise ValueError("调价台账的 base_prices（原合同单价表）是空的。")
    base_specs: list[BaseSpec] = []
    for key, entry in raw_base.items():
        if isinstance(entry, (int, float, str)) or entry is None:
            entry = {"price": entry}
        if not isinstance(entry, dict):
            raise ValueError(f"原合同单价表里「{key}」写法不对。")
        price = D(entry.get("price"))
        if price is None:
            raise ValueError(f"原合同单价表里「{key}」的 price 缺数或读不出。")
        base_specs.append(BaseSpec(
            key=str(key).strip(), price=price, thickness_mm=D(entry.get("thickness_mm")),
            name=str(entry.get("name") or "").strip(), spec=str(entry.get("spec") or "").strip(),
            note=str(entry.get("note") or "").strip()))

    raw_versions = w.get("versions")
    if not isinstance(raw_versions, list) or not raw_versions:
        raise ValueError("调价台账的 versions（调价版本）是空的。")
    seen: set[int] = set()
    versions: list[AdjustVersion] = []
    for i, raw in enumerate(raw_versions, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"调价台账的第 {i} 个版本写法不对。")
        no = D(raw.get("no"))
        if no is None or no != no.to_integral_value() or no < 1:
            raise ValueError(f"调价台账的第 {i} 个版本的 no（版本编号）缺数或不是正整数。")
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
        if b_ton is not None and b_ton <= 0:
            raise ValueError(f"台账第{n}版的原片价 B 要大于 0。")
        fraw = raw.get("formula")
        if fraw and fraw is not True and not isinstance(fraw, dict):
            raise ValueError(f"台账第{n}版的 formula（联动公式参数）写法不对。")

        def pick(v, key, fallback):
            got = D(v.get(key)) if isinstance(v, dict) else None
            return fallback if got is None else got

        formula = FormulaParams(
            a_price_per_ton=pick(fraw, "a_price_per_ton", defaults.a_price_per_ton),
            threshold_pct=pick(fraw, "threshold_pct", defaults.threshold_pct),
            kg_per_m2_per_ton=pick(fraw, "kg_per_m2_per_ton", defaults.kg_per_m2_per_ton),
            cut_rate=pick(fraw, "cut_rate", defaults.cut_rate)) if fraw else None
        if formula is not None:
            _check_formula(formula, f"台账第{n}版联动公式")
        raw_items = raw.get("items") or {}
        if not isinstance(raw_items, dict):
            raise ValueError(f"台账第{n}版的 items（单独定价条目）写法不对。")
        items: list[LedgerItem] = []
        for skey, entry in raw_items.items():
            if isinstance(entry, (int, float, str)) or entry is None:
                entry = {"price": entry}
            if not isinstance(entry, dict):
                raise ValueError(f"台账第{n}版条目「{skey}」写法不对。")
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

    head = w.get("draft_head")
    if head and not isinstance(head, dict):
        raise ValueError("调价台账的 draft_head（草案抬头）写法不对。")
    ledger = WlAdjustLedger(
        contract=str(w.get("contract") or "").strip(),
        defaults=defaults,
        base_specs=tuple(base_specs),
        versions=tuple(sorted(versions, key=lambda v: (v.effective, v.no))),
        draft_head=dict(head or {}),
        index_name=str(w.get("index_name") or "").strip())

    # 台账核对示例（价格书 3~6 的盖章数字）重算比对
    for raw in raw_versions:
        ex = raw.get("examples")
        if not ex:
            continue
        n = int(D(raw.get("no")))
        if not isinstance(ex, dict):
            raise ValueError(f"台账第{n}版的 examples（核对价）写法不对。")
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


# ---------------------------------------------------------------- 存在公司库（form_drafts 一份合同一行，零 DDL）

#: form_key 的开头，后面接台账编号
LEDGER_HEAD = "price-adjust:"
_KEY_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]{0,63}\Z")
#: 说法（结果与原因一句话，铁律 12）
NO_LEDGER_SAID = "公司库里还没有调价台账。"
SEVERAL_SAID = "公司库里有 {n} 份调价台账（{names}），没说是哪一份。"
STALE_SAID = "调价台账刚被别处改过，这一版没有加上。"


def _clean_key(key) -> str:
    """台账编号归一（去首尾空白、小写）；写法不对回空串。"""
    text = str(key or "").strip().lower()
    return text if _KEY_RE.match(text) else ""


def _bad_key_said(key) -> str:
    return f"调价台账编号「{str(key or '').strip()}」写法不对（只许字母、数字、短横、下划线、点，最多 64 个字）。"


def _dumps(ledger_dict: dict) -> str:
    """要存的那一份写成 JSON：YAML 读出来的日期写成 YYYY-MM-DD，Decimal 写成数字串；别的读不出的值当场说。"""
    def default(value):
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value, "f")
        raise TypeError("unsupported")

    try:
        return json.dumps(ledger_dict, ensure_ascii=False, default=default, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("调价台账里有存不进去的值（只收数字、文字、日期）。") from exc


def _parse_stored(key: str, text) -> tuple[WlAdjustLedger | None, str]:
    try:
        raw = json.loads(text or "")
    except (TypeError, ValueError):
        return None, f"调价台账「{key}」存的内容读不出。"
    try:
        return parse_adjust_config(raw), ""
    except ValueError as exc:
        return None, f"调价台账「{key}」读不出：{exc}"


def _rows(conn) -> list:
    """公司库里全部台账行（按 id 先后）。"""
    return conn.execute(
        "SELECT id, form_key, title, values_json FROM form_drafts WHERE order_id IS NULL"
        f" AND SUBSTR(form_key, 1, {len(LEDGER_HEAD)}) = ? ORDER BY id", (LEDGER_HEAD,)).fetchall()


def _entries(conn) -> list[tuple[str, str, WlAdjustLedger | None, str]]:
    """(编号, 叫法, 台账或 None, 读不出的原因)。叫法 = 行上的 title，空着取合同名。"""
    out = []
    for row in _rows(conn):
        key = str(row["form_key"])[len(LEDGER_HEAD):]
        title = str(row["title"] or "").strip()
        if _clean_key(key) != key:
            out.append((key, title, None, _bad_key_said(key)))
            continue
        ledger, problem = _parse_stored(key, row["values_json"])
        out.append((key, title or (ledger.contract if ledger else ""), ledger, problem))
    return out


def _names(entries) -> str:
    return "、".join(f"{key}：{title}" if title and title != key else (key or "（没有编号）")
                    for key, title, _ledger, _problem in entries)


def list_ledgers(conn) -> list[tuple[str, WlAdjustLedger | None, str]]:
    """公司库里的全部调价台账：[(编号, 台账, 读不出的原因)]，按存进去的先后。

    读不出的那一行照列（台账给 None、原因写在第三格），不抛——坏了一份不许把别的几份一起藏掉。连不上库照常抛。
    """
    return [(key, ledger, problem) for key, _title, ledger, problem in _entries(conn)]


def load_ledger(conn, key: str = "") -> tuple[WlAdjustLedger | None, str]:
    """读一份台账：(台账, 读不成的原因)；读成了原因是空串。

    `key` 空着 = 公司库里唯一的那一份；一份都没有、有好几份、那一份读不出，台账给 None 并说原因（铁律 3，不猜）。
    编号不分大小写（存的一律小写）。连不上库照常抛。
    """
    raw = str(key or "").strip()
    if not raw:
        entries = _entries(conn)
        if not entries:
            return None, NO_LEDGER_SAID
        if len(entries) > 1:
            return None, SEVERAL_SAID.format(n=len(entries), names=_names(entries))
        _key, _title, ledger, problem = entries[0]
        return ledger, problem
    clean = _clean_key(raw)
    if not clean:
        return None, _bad_key_said(raw)
    row = conn.execute("SELECT values_json FROM form_drafts WHERE order_id IS NULL AND form_key = ?",
                       (LEDGER_HEAD + clean,)).fetchone()
    if row is None:
        entries = _entries(conn)
        tail = f"（有的是：{_names(entries)}）" if entries else ""
        return None, f"公司库里没有「{clean}」这份调价台账{tail}。"
    return _parse_stored(clean, row["values_json"])


def has_ledger(conn) -> bool:
    """公司库里有没有调价台账（一条查询；读不出的那一行也算有）。连不上库照常抛。"""
    row = conn.execute(
        "SELECT id FROM form_drafts WHERE order_id IS NULL"
        f" AND SUBSTR(form_key, 1, {len(LEDGER_HEAD)}) = ? LIMIT 1", (LEDGER_HEAD,)).fetchone()
    return row is not None


def _write(conn, key: str, payload: str, title: str, *, old: str | None = None) -> None:
    """写那一行。`old` 给了（读了再写那条路）：只在库里还是读到的那一份时才写，不是就 ValueError(STALE_SAID)。"""
    from bll import clock

    form_key = LEDGER_HEAD + key
    now = clock.now_str()
    row = conn.execute("SELECT id FROM form_drafts WHERE order_id IS NULL AND form_key = ?", (form_key,)).fetchone()
    if row is None:
        if old is not None:
            raise ValueError(STALE_SAID)
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                     (form_key, None, title, payload, now))
    elif old is None:
        conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                     (title, payload, now, int(row["id"])))
    else:
        cur = conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = ? WHERE id = ? AND values_json = ?",
                           (payload, now, int(row["id"]), old))
        if not int(cur.rowcount or 0):
            raise ValueError(STALE_SAID)
    conn.commit()


def save_ledger(conn, key: str, cfg: dict, *, title: str = "") -> None:
    """存（没有就新建、有就整份换掉）一份台账，自己提交。

    `cfg` 收 `{"wl_adjust": {...}}` 或台账那一份 dict；存进去的是台账那一份。先按 `parse_adjust_config` 校
    **要存进去的那一份**，过不了抛 ValueError（中文原因）、一个字不写。`title` 空着取合同名，再空取编号。
    整份换掉就是整份换掉：库里那一份后来经 `add_version` 加的版本一起没了——写种子的脚本先 `load_ledger(conn, key)`
    看那一份在不在，在就只列出来、不重写。
    """
    clean = _clean_key(key)
    if not clean:
        raise ValueError(_bad_key_said(key))
    payload = _dumps(_ledger_dict(cfg))
    ledger = parse_adjust_config(json.loads(payload))     # 校的就是要存进去的那一份
    _write(conn, clean, payload, str(title or "").strip() or ledger.contract or clean)


def _target(conn, key) -> tuple[str, object]:
    """加一版要写的那一行：(编号, 行)。`key` 空着 = 唯一的那一份。"""
    raw = str(key or "").strip()
    if raw:
        clean = _clean_key(raw)
        if not clean:
            raise ValueError(_bad_key_said(raw))
        row = conn.execute("SELECT id, form_key, title, values_json FROM form_drafts"
                           " WHERE order_id IS NULL AND form_key = ?", (LEDGER_HEAD + clean,)).fetchone()
        if row is None:
            raise ValueError(f"公司库里没有「{clean}」这份调价台账。")
        return clean, row
    rows = _rows(conn)
    if not rows:
        raise ValueError(NO_LEDGER_SAID)
    if len(rows) > 1:
        raise ValueError(SEVERAL_SAID.format(n=len(rows), names=_names(_entries(conn))))
    return str(rows[0]["form_key"])[len(LEDGER_HEAD):], rows[0]


#: 公式参数四格：(键, 叫法, 单位)。确认卡上「哪一格从什么改成什么」照它摆（`formula_changes`）
FORMULA_FIELDS = (("a_price_per_ton", "基准A", "元/吨"), ("threshold_pct", "不调价的涨跌幅", "%"),
                  ("kg_per_m2_per_ton", "折算系数", "kg/㎡"), ("cut_rate", "取材率", ""))


def formula_in_effect(ledger: WlAdjustLedger) -> FormulaParams:
    """台账里眼下生效的公式参数：排在最后的那个公式版的（版本按生效日期、编号排好），一个公式版都没有取台账顶层的缺省。
    取价（`price_for`）与草案（`wl_draft._params_for`）用的都是那一版自己的参数，不接上一版的新价。"""
    for v in reversed(ledger.versions):
        if v.formula is not None:
            return v.formula
    return ledger.defaults


def formula_changes(before: WlAdjustLedger, added: AdjustVersion) -> list[tuple[str, Decimal, Decimal, str]]:
    """要加的这一版的公式参数与台账里眼下生效的那一份（`formula_in_effect`）哪几格不一样：[(叫法, 原来的, 这一版的, 单位)]。
    这一版不按公式调价回空表。两个方向都算：这一版另给了参数的，和这一版照台账缺省、而眼下那一版另给过参数的。"""
    if added.formula is None:
        return []
    now = formula_in_effect(before)
    return [(label, getattr(now, key), getattr(added.formula, key), unit)
            for key, label, unit in FORMULA_FIELDS if getattr(now, key) != getattr(added.formula, key)]


@dataclass(frozen=True)
class VersionPlan:
    """`plan_version` 算好的「要加的这一版」：写之前的台账、这一版解析好的样子、要存进去的那一份与读到的原文。"""

    key: str                   # 台账编号
    label: str                 # 说到这份台账时的叫法（行上的 title，空着取合同名，再空取编号）
    old: str                   # 读到的原文（写的时候拿它做条件，中间被别处改过就不写）
    payload: str               # 要存进去的那一份（JSON）
    before: WlAdjustLedger     # 加这一版之前的台账
    added: AdjustVersion       # 这一版解析好的样子（编号补齐了）
    checked: int               # 带了几个核对价（照公式重算都对上了才走得到这里）


def plan_version(conn, key: str, version: dict) -> VersionPlan:
    """给一份台账加一版之前的全部校验，**一个字不写**：读那一行、把这一版并进去、照 `parse_adjust_config` 校要存进去的那一份
    （编号不重复、日期读得出、B 两栏对得上、examples 照公式重算对得上、规格在原合同单价表里）、编号补齐、生效日期不早于最新一版。
    有问题抛 ValueError（中文原因）。`add_version` 先调它再写；明言AI 那个工具在弹确认卡之前也调它（做不了的不让人确认）。
    「中间被别处改过」只在写的那一下判（`_write` 带着 `old` 做条件）。"""
    if not isinstance(version, dict) or not version:
        raise ValueError("要加的这一版是空的。")
    clean, row = _target(conn, key)
    old = str(row["values_json"] or "")
    try:
        stored = json.loads(old)
    except ValueError as exc:
        raise ValueError(f"调价台账「{clean}」存的内容读不出。") from exc
    try:
        before = parse_adjust_config(stored)
    except ValueError as exc:
        raise ValueError(f"调价台账「{clean}」读不出：{exc}") from exc
    stored = _ledger_dict(stored)
    new = dict(version)                                       # 不改调用方那一份
    no_raw = new.get("no")
    if no_raw is None or (isinstance(no_raw, str) and not no_raw.strip()):
        new["no"] = max(v.no for v in before.versions) + 1
    if not new.get("formula") and not new.get("items"):
        raise ValueError("这一版既没有联动公式（formula）也没有单独定价条目（items）。")
    if new.get("formula") and D(new.get("b_per_crate")) is None and D(new.get("b_per_ton")) is None:
        raise ValueError("这一版写了联动公式，却没有原片价 B（b_per_crate 元/重箱，或 b_per_ton 元/吨）。")
    merged = dict(stored)
    merged["versions"] = list(stored.get("versions") or []) + [new]
    payload = _dumps(merged)
    after = parse_adjust_config(json.loads(payload))          # 校的就是要存进去的那一份
    added = after.version_of(int(D(new["no"])))
    latest = max(v.effective for v in before.versions)
    if added.effective < latest:
        raise ValueError(f"第{added.no}版的生效日期 {added.effective.isoformat()} 比台账里最新的一版"
                         f"（{latest.isoformat()}）早。")
    checked = len(new.get("examples") or {}) if isinstance(new.get("examples"), dict) else 0
    label = str(row["title"] or "").strip() or after.contract or clean
    return VersionPlan(key=clean, label=label, old=old, payload=payload, before=before, added=added,
                       checked=checked)


def _added_said(label: str, v: AdjustVersion, checked: int) -> str:
    parts = []
    if v.b_per_crate is not None:
        said = f"B {_num_said(v.b_per_crate)} 元/重箱（{_num_said(v.b_per_ton)} 元/吨）"
        if v.formula is not None:
            f = v.formula
            pct = (v.b_per_ton - f.a_price_per_ton) / f.a_price_per_ton
            said += f"，涨跌 {_pct_said(pct)}，" + (
                "按公式调价" if abs(pct) > f.threshold_pct / 100
                else f"没超 {_num_said(f.threshold_pct)}%，单价调回原合同价")
        parts.append(said)
    if v.items:
        parts.append(f"单独定价 {len(v.items)} 条")
    if checked:
        parts.append(f"核对价 {checked} 个都对上了")
    head = f"已给调价台账「{label}」加上第{v.no}版（生效 {v.effective.isoformat()}）"
    return head + ("：" + "；".join(parts) if parts else "") + "。"


def add_version(conn, key: str, version: dict) -> str:
    """给一份台账加一版（一份新的价格确认书），自己提交；回一句结果。有问题抛 ValueError（中文原因），一个字不写。

    `key` 空着 = 唯一的那一份。`version` 同台账里一版的写法：no（不写 = 现有最大号 + 1）、confirm_date、effective_date、
    b_per_crate / b_per_ton、formula（一组参数，或 true = 照台账顶层的缺省）、items、examples、note。校验全在 `plan_version`
    （不写库，明言AI 在弹确认卡之前也调它）：整份台账连同这一版再过一遍 `parse_adjust_config`（编号不重复、日期读得出、
    B 两栏对得上、examples 照公式重算对得上）；这一版要么有联动公式、要么有单独定价条目；写了公式就要有 B；
    生效日期不早于台账里最新的一版。写的时候带着读到的原文做条件 UPDATE，中间被别处改过就 ValueError(STALE_SAID)。
    """
    plan = plan_version(conn, key, version)
    _write(conn, plan.key, plan.payload, "", old=plan.old)
    return _added_said(plan.label, plan.added, plan.checked)
