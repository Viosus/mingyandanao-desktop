"""每批算价（2026-12-13）：提料单逐行 × 联动调价台账，外加项目里写的附加计费。

一行：
- **规格**：人定过的（`overrides[行键]["spec"]`）> `match.match` 恰好对上一个；对不上 / 对上几个 → 没有单价，列进待定事项。
- **单价**：`bll/pricing/price_adjust.price_for(台账, 下单日期, 规格)`——那一天生效的那一版（原合同规格走联动公式，
  单独定价条目取那一版的价）。只在单独定价条目里有、而下单日期早于它第一次定价的（新增规格先下单、后签价格确认书，
  台账第 1 版就是给这种定的价）→ 按它第一次定的价算，依据里写明「下单之后才定的价」。别的算不出一律空着（铁律 3）。
- **计费面积**：提料单「合计面积」（没写就 单块面积 × 片数）。**备料**（项目设一次，2026-12-13 拍板）：算 → 照总数；
  不算 → 单块面积 × 理论数量；没定且这一行有备料 → 面积空着、列进待定事项。
- **金额** = 没取整的面积 × 单价；合计加没取整的金额，摆出来才到分（同 2026-10-16「乘没取整的面积、合计加没取整的金额」）。
- **附加计费**（项目 `extras`）：数量来源 u_total（U 槽总数）/ area（面积）/ area_mm（面积 × 台账里这个规格的玻璃厚度）/
  pieces（片数）；记号 `when` 空 = 每一行，写了 = 备注或配置里有这个词的行，技术要求里写着「所有 / 全部 …这个词」时整批每一行。
  人可以逐行开关（`overrides[行键]["extras"]`）。
- **补单 / 送检**（每批让人定，2026-12-13 拍板）：类别照人定的、再照订单包规则（`bll/parsers/wl_settle.classify_takeoff`），
  没配规则当常规；常规照收；补单 / 送检看这一批的 `charge`——收 / 不收（金额记 0、数量照列）/ 待定（缺省；不进金额、单列）。

纯函数：读不出就空着、说缺什么，不查库、不联网。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from bll.projects import match as mt
from bll.projects.model import D

CENT = Decimal("0.01")

#: 待定事项的几类（项目页「待定」页签、明言AI 一条条问人）
P_SPEC = "规格对不上"
P_MANY = "要挑规格"
P_PRICE = "算不出单价"
P_DATE = "没有下单日期"
P_SPARE = "备料算不算钱"
P_CHARGE = "补单送检收不收"
P_AREA = "没读出面积"
P_EXTRA = "附加计费算不出"
#: 这几类没定时，附加计费算不出是跟着来的，不另列一条
_ROOT_PENDING = frozenset({P_SPEC, P_MANY, P_SPARE, P_AREA})


def money(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class ExtraCharge:
    name: str
    unit: str
    price: Decimal
    qty: Decimal | None
    amount: Decimal | None


@dataclass
class LinePrice:
    key: str                         # 行键：归一后的提料单编号 | 玻璃编号（同号第二行接 #2）——人定的按它挂
    takeoff_no: str
    seq: object
    glass_no: str
    config: str
    width: object = None
    height: object = None
    pieces: int | None = None        # 计费片数
    qty_spare: int = 0
    area: Decimal | None = None      # 计费面积
    dispatch: str = ""
    remark: str = ""
    spec: str = ""                   # 按哪个台账规格算
    spec_from: str = ""              # 人定 / 程序对上
    match_status: str = ""
    candidates: tuple[str, ...] = ()
    sig_said: str = ""               # 结构写成一串（新规格归组用）
    unit_price: Decimal | None = None
    version: str = ""
    basis: str = ""
    amount: Decimal | None = None    # 没取整
    extras: list[ExtraCharge] = field(default_factory=list)
    skipped: bool = False
    category: str = "常规"
    pending: list[str] = field(default_factory=list)   # 这一行缺的（待定事项的类）

    @property
    def total(self) -> Decimal | None:
        """玻璃 + 附加计费（有一样算不出就 None）。"""
        if self.skipped:
            return Decimal(0)
        if self.amount is None or any(x.amount is None for x in self.extras):
            return None
        return self.amount + sum((x.amount for x in self.extras), Decimal(0))


@dataclass
class BatchPrice:
    batch: object                     # batches.Batch
    state: object                     # model.BatchState | None
    category: str = "常规"
    category_from: str = ""           # 人定 / 订单包规则 / 没配规则
    charge: str = "收"                # 收 / 不收 / 待定（常规恒收）
    lines: list[LinePrice] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def counted_lines(self) -> list[LinePrice]:
        return [ln for ln in self.lines if not ln.skipped]

    @property
    def area(self) -> Decimal:
        return sum((ln.area for ln in self.counted_lines() if ln.area is not None), Decimal(0))

    @property
    def amount(self) -> Decimal | None:
        """这一批算进金额的数（没取整）：收 = 每行玻璃 + 附加计费之和（有一行算不出就 None）；不收 = 0；待定 = None。"""
        if self.charge == "不收":
            return Decimal(0)
        if self.charge != "收":
            return None
        totals = [ln.total for ln in self.counted_lines()]
        if any(t is None for t in totals):
            return None
        return sum(totals, Decimal(0))

    @property
    def partial_amount(self) -> Decimal:
        """算得出的那几行加起来（有行算不出时给人看「至少」多少）。"""
        return sum((t for t in (ln.total for ln in self.counted_lines()) if t is not None), Decimal(0))

    @property
    def pending(self) -> list[str]:
        """这一批的待定事项（一句一条，去重、照先后）。"""
        out: list[str] = []
        if self.charge == "待定":
            out.append(f"{P_CHARGE}：这一批是{self.category}，收不收钱还没定")
        if not getattr(self.batch, "order_date", None):
            out.append(f"{P_DATE}：包名与导入日子都读不出，单价取不了版")
        groups: dict[str, list[str]] = {}
        for ln in self.counted_lines():
            for p in ln.pending:
                groups.setdefault(p, []).append(ln.glass_no or str(ln.seq))
        for kind, nos in groups.items():
            if kind == P_DATE:
                continue
            shown = "、".join(nos[:6]) + (f" 等 {len(nos)} 行" if len(nos) > 6 else "")
            out.append(f"{kind}：{shown}")
        return out




def line_key(takeoff_key: str, glass_no: str, seen: dict) -> str:
    base = f"{takeoff_key}|{str(glass_no or '').strip()}"
    seen[base] = seen.get(base, 0) + 1
    return base if seen[base] == 1 else f"{base}#{seen[base]}"


def _num(value) -> Decimal | None:
    return D(value) if isinstance(value, (int, float, str, Decimal)) and not isinstance(value, bool) else None


def _is_glass_row(ln: dict) -> bool:
    """提料单里真有玻璃的那一行：有编号或配置，而且有面积或片数（空行、续行不算）。"""
    has_id = bool(str(ln.get("glass_no") or "").strip() or str(ln.get("product_config") or "").strip())
    has_qty = any(_num(ln.get(k)) for k in ("total_area_m2", "qty_total", "qty_theory"))
    return has_id and has_qty


def _all_lines_marker(tech_notes: list[str], word: str) -> bool:
    """技术要求里写着「所有 / 全部 / 均需 …word」：整张提料单每一行都算。"""
    for note in tech_notes:
        for piece in note.replace("；", "\n").replace("。", "\n").splitlines():
            if word in piece and any(w in piece for w in ("所有", "全部", "均需", "一律")):
                return True
    return False


def _first_item_price(ledger, spec_key: str):
    """单独定价条目里第一次给这个规格定的价：(版, 条目)；没有回 None。"""
    from bll.pricing.price_adjust import canon

    k = canon(spec_key)
    for v in sorted(ledger.versions, key=lambda v: (v.effective, v.no)):
        for it in v.items:
            if canon(it.spec) == k:
                return v, it
    return None


def _price(ledger, order_date: date | None, spec_key: str) -> tuple[Decimal | None, str, str]:
    """(单价, 版次, 依据)。"""
    from bll.pricing.price_adjust import price_for

    if order_date is None:
        return None, "", "没有下单日期，取不了版。"
    ans = price_for(ledger, order_date, spec_key)
    if ans.price is not None:
        return ans.price, ans.version, ans.basis
    first = _first_item_price(ledger, spec_key)
    if first is not None and first[0].effective > order_date:
        v, it = first
        return (it.price, f"第{v.no}版（下单之后定的价）",
                f"下单 {order_date.isoformat()} 时台账里还没有这个规格；台账第{v.no}版（确认 {v.confirmed.isoformat()}）"
                f"给它定的价 {it.price} 元/㎡，按它算。")
    return None, "", ans.basis


def price_batch(batch, state, project, ledger, ledger_why: str = "", rules=None,
                specs: list | None = None) -> BatchPrice:
    """算一批。`specs` 是 `match.ledger_specs(ledger)`（一个项目算几十批时先算好一次传进来）。"""
    from bll.parsers.wl_settle import classify_takeoff

    out = BatchPrice(batch=batch, state=state)
    out.problems.extend(getattr(batch, "problems", []) or [])
    specs = specs if specs is not None else (mt.ledger_specs(ledger) if ledger is not None else [])
    overrides = dict(getattr(state, "overrides", {}) or {})
    # 类别：人定 > 订单包规则 > 常规
    cats = []
    for t in batch.takeoffs:
        remarks = " ".join(str(ln.get("remark") or "") for ln in t.current.lines)
        dispatch = " ".join(str(ln.get("dispatch") or "") for ln in t.current.lines)
        cats.append(classify_takeoff(rules, t.no, t.application, dispatch, remarks) if rules is not None else "")
    if state is not None and getattr(state, "category", ""):
        out.category, out.category_from = state.category, "人定"
    elif any(c in ("补单", "送检") for c in cats):
        out.category = "补单" if "补单" in cats else "送检"
        out.category_from = "订单包规则"
    else:
        out.category = "常规"
        out.category_from = "订单包规则" if rules is not None else "没配规则"
    if out.category == "常规":
        out.charge = "收"
    else:
        charge = getattr(state, "charge", "") if state is not None else ""
        out.charge = charge if charge in ("收", "不收") else "待定"
    bill_spare = getattr(state, "bill_spare", None) if state is not None else None
    if bill_spare is None:
        bill_spare = project.settings.bill_spare if project is not None else None
    extras = list(project.extras) if project is not None else []
    order_date = getattr(batch, "order_date", None)
    seen: dict = {}
    for t in batch.takeoffs:
        app = t.application
        for raw in t.current.lines:
            if not _is_glass_row(raw):
                continue
            glass_no = str(raw.get("glass_no") or "").strip()
            key = line_key(t.key, glass_no, seen)
            ov = overrides.get(key, {})
            config = str(raw.get("product_config") or "").strip()
            remark = str(raw.get("remark") or "").strip()
            ln = LinePrice(key=key, takeoff_no=t.no, seq=raw.get("seq"), glass_no=glass_no, config=config,
                           width=raw.get("width_mm"), height=raw.get("height_mm"),
                           dispatch=str(raw.get("dispatch") or "").strip(), remark=remark, category=out.category)
            if ov.get("skip"):
                ln.skipped = True
                out.lines.append(ln)
                continue
            # 面积与片数（备料）
            total_area = _num(raw.get("total_area_m2"))
            piece = _num(raw.get("piece_area_m2"))
            total_qty = _num(raw.get("qty_total"))
            theory = _num(raw.get("qty_theory"))
            spare = int(_num(raw.get("qty_spare")) or 0)
            ln.qty_spare = spare
            if total_area is None and piece is not None and total_qty is not None:
                total_area = piece * total_qty
            if spare and bill_spare is False:
                ln.pieces = int(theory) if theory is not None else None
                ln.area = piece * theory if (piece is not None and theory is not None) else None
                if ln.area is None:
                    ln.pending.append(P_AREA)
            elif spare and bill_spare is None:
                ln.pieces = int(total_qty) if total_qty is not None else None
                ln.area = None
                ln.pending.append(P_SPARE)
            else:
                ln.pieces = int(total_qty) if total_qty is not None else (int(theory) if theory is not None else None)
                ln.area = total_area
                if ln.area is None:
                    ln.pending.append(P_AREA)
            # 规格
            u = _num(raw.get("u_total")) or _num(raw.get("u_qty_per"))
            sig = mt.sig_of(config, context=f"{app} {remark}", grooved=bool(u))
            ln.sig_said = sig.said
            chosen = None
            if ov.get("spec"):
                chosen = mt.spec_by_key(specs, ov["spec"])
                ln.spec, ln.spec_from = (chosen.key if chosen else str(ov["spec"])), "人定"
                ln.match_status = mt.MATCHED
            elif ledger is None:
                ln.pending.append(P_PRICE)
                ln.basis = ledger_why or "没有联动调价台账。"
            else:
                m = mt.match(sig, specs)
                ln.match_status = m.status
                ln.candidates = tuple(c.key for c in m.candidates)
                if m.status == mt.MATCHED:
                    chosen = m.spec
                    ln.spec, ln.spec_from = m.spec.key, "程序对上"
                elif m.status == mt.MANY:
                    ln.pending.append(P_MANY)
                    ln.basis = m.said
                else:
                    ln.pending.append(P_SPEC)
                    ln.basis = m.said
            if ln.spec and ledger is not None:
                ln.unit_price, ln.version, ln.basis = _price(ledger, order_date, ln.spec)
                if ln.unit_price is None:
                    ln.pending.append(P_DATE if order_date is None else P_PRICE)
            if ln.unit_price is not None and ln.area is not None:
                ln.amount = ln.area * ln.unit_price
            # 附加计费
            switches = ov.get("extras", {}) if isinstance(ov.get("extras"), dict) else {}
            for x in extras:
                on = switches.get(x.name)
                if on is None:
                    hit = (not x.when) or (x.when in remark) or (x.when in config) or \
                          _all_lines_marker(t.current.tech_notes, x.when)
                    if x.qty == "u_total":
                        hit = hit and bool(u)
                    on = hit
                if not on:
                    continue
                qty: Decimal | None
                if x.qty == "u_total":
                    qty = _num(raw.get("u_total"))
                    if qty is None and _num(raw.get("u_qty_per")) is not None and ln.pieces is not None:
                        qty = _num(raw.get("u_qty_per")) * ln.pieces
                elif x.qty == "area":
                    qty = ln.area
                elif x.qty == "area_mm":
                    thick = chosen.thickness if chosen is not None else None
                    qty = ln.area * thick if (ln.area is not None and thick is not None) else None
                else:
                    qty = Decimal(ln.pieces) if ln.pieces is not None else None
                # 规格、面积还没定的行，附加计费跟着算不出：只说根上那一条（定了它这一条自己就算出来了）
                if qty is None and P_EXTRA not in ln.pending and not (set(ln.pending) & _ROOT_PENDING):
                    ln.pending.append(P_EXTRA)
                ln.extras.append(ExtraCharge(x.name, x.unit, x.price, qty, None if qty is None else qty * x.price))
            out.lines.append(ln)
    return out
