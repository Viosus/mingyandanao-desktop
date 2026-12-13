"""项目汇总（2026-12-13）：一个项目里看得见的每一批算一遍，再串起来——对合同、按月对账、结算汇总、改价影响、待定事项。

- **看得见**：批次照 `limits.visible_order_ids` 筛，看不见的那几批不进任何数（只报几批看不见）。钱由调用方照看价门控决定摆不摆。
- **对合同**：累计算进金额的（`BatchPrice.amount`，补单 / 送检不收的记 0、待定的不算）对 合同额 + 补充协议；超了说超多少、
  保函按项目里写的百分比要加多少（没写百分比只说超了）。每个规格的累计面积（只数常规批次）对合同里的暂估量。
- **按月对账**：按发货记录（`BatchState.deliveries`）——一次发货写了玻璃编号的只算那几行，没写的算这一批剩下的全部；
  没记发货的行不进任何一个月（单列「没记发货」）。只摆收钱的那几批；不收、待定的点个数。
- **结算汇总**：截到某一天发出去的，按（规格, 单价, 版次）归面积与金额，附加计费按（名字, 单价）归；有税率时拆不含税与税金。
- **改价影响**：同一个项目换一份台账（加了一版、或假设某天起原片价是 B）再算一遍，逐批比金额，点名哪几个月的对账单出过要重出。
- **补单反查**：在全项目每一批的提料单里找这几块玻璃（原先只在点名的那一个文件夹里找）。

纯读：查库只读，不写。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from bll.projects import batches as bt
from bll.projects import match as mt
from bll.projects import pricing as pr
from bll.projects.pricing import money


@dataclass
class SpecTotal:
    spec: str
    area: Decimal
    pieces: int
    estimate: Decimal | None


@dataclass
class NewSpec:
    said: str                   # 结构一串（「10+12A+10卡槽」）
    config: str                 # 第一次见到的原样写法
    area: Decimal
    pieces: int
    batches: list[str] = field(default_factory=list)
    lines: int = 0


@dataclass
class ProjectView:
    project: object                 # model.Project
    ledger: object                  # WlAdjustLedger | None
    ledger_why: str
    rules: object
    specs: list
    batches: list[pr.BatchPrice] = field(default_factory=list)
    hidden: int = 0
    conflicts: list[str] = field(default_factory=list)   # 编号撞了（要人定）；重发程序自己并了，写在各批 notes 里

    # ------------------------------------------------ 合计
    @property
    def counted(self) -> Decimal:
        """算进金额的（没取整）：每一批 amount 不是 None 的加起来。"""
        return sum((b.amount for b in self.batches if b.amount is not None), Decimal(0))

    @property
    def unpriced(self) -> list[pr.BatchPrice]:
        """收钱、但有行算不出的那几批（金额不全）。"""
        return [b for b in self.batches if b.charge == "收" and b.amount is None]

    @property
    def undecided(self) -> list[pr.BatchPrice]:
        return [b for b in self.batches if b.charge == "待定"]

    def over_contract(self) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
        """(合同额 + 补充协议, 超出多少（没超是 None）, 保函要加多少（没写百分比是 None）)。"""
        total = self.project.contract_total
        if total is None:
            return None, None, None
        over = self.counted - total
        if over <= 0:
            return total, None, None
        pct = self.project.settings.guarantee_pct
        return total, over, (over * pct / Decimal(100) if pct is not None else None)

    def spec_totals(self) -> list[SpecTotal]:
        """每个规格累计（只数常规批次）对合同暂估量；台账规格先后照台账。"""
        acc: dict[str, list] = {}
        for b in self.batches:
            if b.category != "常规":
                continue
            for ln in b.counted_lines():
                if not ln.spec:
                    continue
                a = acc.setdefault(ln.spec, [Decimal(0), 0])
                a[0] += ln.area or Decimal(0)
                a[1] += ln.pieces or 0
        order = [s.key for s in self.specs] + sorted(k for k in acc if k not in {s.key for s in self.specs})
        return [SpecTotal(k, acc[k][0], acc[k][1], self.project.quantity_of(k)) for k in order if k in acc]

    def new_specs(self) -> list[NewSpec]:
        """台账里没有的规格（按结构归组）。"""
        out: dict[str, NewSpec] = {}
        for b in self.batches:
            for ln in b.counted_lines():
                if ln.match_status != mt.NONE or ln.spec:
                    continue
                key = ln.sig_said or ln.config
                ns = out.setdefault(key, NewSpec(key, ln.config, Decimal(0), 0))
                ns.area += ln.area or Decimal(0)
                ns.pieces += ln.pieces or 0
                ns.lines += 1
                if b.batch.label not in ns.batches:
                    ns.batches.append(b.batch.label)
        return sorted(out.values(), key=lambda n: -n.area)

    def pending(self) -> list[tuple[int, str, str]]:
        """待定事项：[(订单 id, 这一批叫什么, 一句)]；项目层面的（没有台账、编号撞了、备料没定）订单 id 记 0。"""
        out: list[tuple[int, str, str]] = []
        if self.ledger is None:
            out.append((0, "项目", f"没有联动调价台账：{self.ledger_why}"))
        for c in self.conflicts:
            out.append((0, "项目", c))
        for b in self.batches:
            for p in b.pending:
                out.append((b.batch.order_id, b.batch.label, p))
            for p in b.problems:
                out.append((b.batch.order_id, b.batch.label, p))
            if b.batch.pdf_only and not b.batch.takeoffs and not b.batch.merged_out:
                out.append((b.batch.order_id, b.batch.label,
                            f"玻璃提料单只有 PDF 版，没读明细：{'、'.join(b.batch.pdf_only[:3])}"))
        return out

    def batch_of(self, order_id: int) -> pr.BatchPrice | None:
        for b in self.batches:
            if b.batch.order_id == int(order_id):
                return b
        return None


def build(conn, key: str = "", *, ledger=None) -> tuple[ProjectView | None, str]:
    """把一个项目算一遍：(汇总, 读不成的原因)。`ledger` 给了就用它（改价影响拿另一份台账再算）。"""
    from bll.auth import limits
    from bll.parsers.wl_settle import load_rules
    from bll.pricing import price_adjust
    from bll.projects import store

    project, why = store.load_project(conn, key)
    if project is None:
        return None, why
    ledger_why = ""
    if ledger is None:
        ledger, ledger_why = price_adjust.load_ledger(conn, project.ledger)
    try:
        rules = load_rules(conn)
    except Exception:  # noqa: BLE001 - 订单包规则读不出就当没配（分不了类，照常规算），不拦整个项目
        rules = None
    members = store.members(conn, project.key)
    visible = limits.visible_order_ids(conn, members.keys())
    specs = mt.ledger_specs(ledger) if ledger is not None else []
    view = ProjectView(project=project, ledger=ledger, ledger_why=ledger_why, rules=rules, specs=specs,
                       hidden=len(set(members) - set(visible)))
    loaded = [bt.load_batch(conn, oid, members[oid]) for oid in sorted(visible)]
    separate = {x for oid in visible for x in (members[oid].separate or [])}
    view.conflicts = bt.merge_resends(loaded, separate)
    for b in loaded:
        view.batches.append(pr.price_batch(b, members[b.order_id], project, ledger, ledger_why, rules, specs))
    view.batches.sort(key=lambda bp: (bp.batch.order_date or date.max, bp.batch.label))
    return view, ""


# ---------------------------------------------------------------- 发货与按月


def delivered(bp: pr.BatchPrice) -> list[tuple[date | None, pr.LinePrice]]:
    """一批每一行发在哪一天（没记发货的是 None）。几次发货按日子先后分：写了玻璃编号的只拿那几行，没写的拿剩下的全部。"""
    state = bp.state
    rows = bp.counted_lines()
    left = list(range(len(rows)))
    when: dict[int, date] = {}
    for d in sorted(getattr(state, "deliveries", []) or [], key=lambda x: x.date):
        if d.glass_nos:
            wanted = {bt.norm_no(n) for n in d.glass_nos}
            take = [i for i in left if bt.norm_no(rows[i].glass_no) in wanted]
        else:
            take = list(left)
        for i in take:
            when[i] = d.date
        left = [i for i in left if i not in when]
    return [(when.get(i), rows[i]) for i in range(len(rows))]


def months(view: ProjectView) -> list[str]:
    """有发货的月份（YYYY-MM），先后排好。"""
    out = set()
    for b in view.batches:
        for d, _ln in delivered(b):
            if d is not None:
                out.add(d.strftime("%Y-%m"))
    return sorted(out)


@dataclass
class StatementRow:
    batch: pr.BatchPrice
    line: pr.LinePrice
    delivered_on: date


@dataclass
class Statement:
    month: str
    rows: list[StatementRow] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)   # 这个月发了、但不收 / 待定 / 算不出的几批（一句一条）

    @property
    def amount(self) -> Decimal | None:
        totals = [r.line.total for r in self.rows]
        if any(t is None for t in totals):
            return None
        return sum(totals, Decimal(0))

    @property
    def area(self) -> Decimal:
        return sum((r.line.area or Decimal(0) for r in self.rows), Decimal(0))


def statement(view: ProjectView, month: str) -> Statement:
    """某个月的对账明细：这个月发出去的、收钱那几批的每一行。"""
    st = Statement(month=month)
    for b in view.batches:
        hits = [(d, ln) for d, ln in delivered(b) if d is not None and d.strftime("%Y-%m") == month]
        if not hits:
            continue
        if b.charge != "收":
            st.skipped.append(f"{b.batch.label}（{b.category}，{'不收钱' if b.charge == '不收' else '收不收还没定'}）"
                              f"这个月发了 {len(hits)} 行，没算进来")
            continue
        for d, ln in hits:
            st.rows.append(StatementRow(b, ln, d))
    return st


def undelivered(view: ProjectView) -> list[tuple[pr.BatchPrice, int]]:
    """还有行没记发货的批次：[(批次, 几行)]。"""
    out = []
    for b in view.batches:
        n = sum(1 for d, _ln in delivered(b) if d is None)
        if n:
            out.append((b, n))
    return out


# ---------------------------------------------------------------- 结算


@dataclass
class SettleRow:
    name: str            # 规格或附加计费名
    unit: str
    unit_price: Decimal | None
    version: str
    qty: Decimal
    amount: Decimal | None

    def split(self, tax_rate: Decimal | None) -> tuple[Decimal | None, Decimal | None]:
        """(不含税, 税金)，到分；没税率或金额算不出回 (None, None)。"""
        if tax_rate is None or self.amount is None:
            return None, None
        ex = money(self.amount / (Decimal(1) + tax_rate / Decimal(100)))
        return ex, money(self.amount) - ex


def settlement(view: ProjectView, until: date | None = None) -> tuple[list[SettleRow], list[str]]:
    """截到 `until`（含；None = 全部）发出去的、收钱那几批：按（规格, 单价, 版次）与（附加计费, 单价）归。
    第二格是没算进来的几句（没记发货、待定、算不出）。"""
    glass: dict[tuple, SettleRow] = {}
    extra: dict[tuple, SettleRow] = {}
    notes: list[str] = []
    for b in view.batches:
        rows = [(d, ln) for d, ln in delivered(b) if d is not None and (until is None or d <= until)]
        if not rows:
            continue
        if b.charge != "收":
            notes.append(f"{b.batch.label}：{b.category}，{'不收钱' if b.charge == '不收' else '收不收还没定'}，没算进来")
            continue
        for _d, ln in rows:
            k = (ln.spec or f"（{ln.sig_said or ln.config}）", ln.unit_price, ln.version)
            g = glass.setdefault(k, SettleRow(k[0], "㎡", ln.unit_price, ln.version, Decimal(0), Decimal(0)))
            g.qty += ln.area or Decimal(0)
            g.amount = None if (g.amount is None or ln.amount is None) else g.amount + ln.amount
            for x in ln.extras:
                ek = (x.name, x.price)
                e = extra.setdefault(ek, SettleRow(x.name, x.unit, x.price, "", Decimal(0), Decimal(0)))
                e.qty += x.qty or Decimal(0)
                e.amount = None if (e.amount is None or x.amount is None) else e.amount + x.amount
    for b, n in undelivered(view):
        notes.append(f"{b.batch.label}：{n} 行没记发货，没算进来")
    return list(glass.values()) + list(extra.values()), notes


# ---------------------------------------------------------------- 改价影响


@dataclass
class ImpactRow:
    batch: pr.BatchPrice
    before: Decimal | None
    after: Decimal | None

    @property
    def diff(self) -> Decimal | None:
        if self.before is None or self.after is None:
            return None
        return self.after - self.before


def impact(conn, view: ProjectView, ledger_after) -> tuple[list[ImpactRow], list[str]]:
    """换一份台账再算：[(批次, 改前, 改后)]（只列有变化的），第二格是要重出的对账单月份。"""
    after, _why = build(conn, view.project.key, ledger=ledger_after)
    if after is None:
        return [], []
    rows: list[ImpactRow] = []
    changed_months: set[str] = set()
    from bll.projects import store

    issued = {m for m, _d, _a in view.project.statements} | store.issued_months(conn, view.project.key)
    for b in view.batches:
        a = after.batch_of(b.batch.order_id)
        if a is None:
            continue
        before_amt = b.amount if b.amount is not None else b.partial_amount
        after_amt = a.amount if a.amount is not None else a.partial_amount
        before_prices = [ln.unit_price for ln in b.counted_lines()]
        after_prices = [ln.unit_price for ln in a.counted_lines()]
        if before_prices == after_prices:
            continue
        rows.append(ImpactRow(b, before_amt, after_amt))
        for d, _ln in delivered(b):
            if d is not None and d.strftime("%Y-%m") in issued:
                changed_months.add(d.strftime("%Y-%m"))
    return rows, sorted(changed_months)


def ledger_with(ledger, version: dict):
    """台账加上一版之后的样子（不写库；假设的一版也走这里）。认不得抛 ValueError。"""
    import json

    from bll.pricing import price_adjust

    raw = json.loads(json.dumps(_ledger_raw(ledger), default=str))
    versions = raw.setdefault("versions", [])
    version = dict(version)
    if version.get("no") in (None, ""):          # 假设的一版没写编号：排在最后一版后面
        version["no"] = max((int(v.get("no") or 0) for v in versions), default=0) + 1
    versions.append(version)
    return price_adjust.parse_adjust_config(raw)


def _ledger_raw(ledger) -> dict:
    """解析好的台账 → 原样字典（`ledger_with` 往上加一版用）。"""
    def num(d):
        return None if d is None else str(d)

    return {
        "contract": ledger.contract,
        "index_name": ledger.index_name,
        "base_a_per_ton": num(ledger.defaults.a_price_per_ton),
        "threshold_pct": num(ledger.defaults.threshold_pct),
        "kg_per_m2_per_ton": num(ledger.defaults.kg_per_m2_per_ton),
        "cut_rate": num(ledger.defaults.cut_rate),
        "draft_head": dict(ledger.draft_head or {}),
        "base_prices": {s.key: {"price": num(s.price), "thickness_mm": num(s.thickness_mm), "name": s.name,
                                "spec": s.spec, "note": s.note} for s in ledger.base_specs},
        "versions": [{
            "no": v.no, "confirm_date": v.confirmed.isoformat(), "effective_date": v.effective.isoformat(),
            "note": v.note,
            **({"b_per_crate": num(v.b_per_crate)} if v.b_per_crate is not None else {}),
            **({"b_per_ton": num(v.b_per_ton)} if v.b_per_ton is not None else {}),
            **({"formula": {"a_price_per_ton": num(v.formula.a_price_per_ton),
                            "threshold_pct": num(v.formula.threshold_pct),
                            "kg_per_m2_per_ton": num(v.formula.kg_per_m2_per_ton),
                            "cut_rate": num(v.formula.cut_rate)}} if v.formula is not None else {}),
            **({"items": {it.spec: {"price": num(it.price), "thickness_mm": num(it.thickness_mm), "note": it.note}
                          for it in v.items}} if v.items else {}),
        } for v in ledger.versions],
    }


# ---------------------------------------------------------------- 补单反查


@dataclass
class GlassHit:
    batch: pr.BatchPrice
    line: pr.LinePrice


def find_glass(view: ProjectView, glass_nos) -> list[GlassHit]:
    """全项目每一批的提料单里找这几块玻璃（编号归一后比）。"""
    wanted = {bt.norm_no(n) for n in glass_nos if str(n).strip()}
    out = []
    for b in view.batches:
        for ln in b.lines:
            if ln.glass_no and bt.norm_no(ln.glass_no) in wanted:
                out.append(GlassHit(b, ln))
    return out
