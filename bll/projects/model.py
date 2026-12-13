"""项目文件夹的两种记录：项目（一份框架合同）与批次（挂进项目的一个订单文件夹）——长什么样、怎么校。

存进公司库之前一律先过 `parse_project` / `parse_batch`（**校的就是要存进去的那一份**，同 `price_adjust.save_ledger`）；
认不得的写法抛 ValueError（中文原因，一个字不写）。读的时候批次记录宽松：认不出的那一格当没写，不让一条坏记录把整个项目打不开。

项目（`values_json`）：
- customer / project_name / contract_no：合同上的需方、项目名称、合同编号（给人看、出单抬头用）；
- contract_amount：合同暂定总额（含税）；supplements：补充协议 [{name, amount}]——累计货款超过两者之和要加保函；
- tax_rate：税率（%，结算拆不含税用；没写就不拆）；
- quantities：{台账规格键: 暂估量（㎡）}——每个规格累计对它；
- extras：附加计费 [{name, unit, price, qty, when}]：qty 是数量从哪来（`QTY_SOURCES`），when 是认哪几行的记号
  （空 = 每一行；写了就是备注 / 配置里有这个词的行，技术要求里写着「所有 / 全部 …这个词」时整批都算）；
- ledger：联动调价台账的编号（`bll/pricing/price_adjust`，空 = 公司库里唯一的那一份）；
- match：{takeoff_prefixes, project_names}——导入的提料单编号前缀、表头项目名称对上哪个项目就挂哪个；
- settings：lead_days（下单后几天到货）、pay_months（提货当月起几个月账期）、remind_before_days（提前几天提醒）、
  bill_spare（备料算不算钱：true / false / null = 没定，有备料的那几行空着等人定）、guarantee_pct（保函占合同额的百分比）；
- statements：{YYYY-MM: {date, amount}}——哪几个月的对账单出过（改价影响要说哪几个月要重出）。

批次（`values_json`）：只存人定过的与第一次挂进来时记下的——
- project：挂在哪个项目；order_date：人填的下单日期（空 = 程序照包名认）；
- category：人定的类别（常规 / 补单 / 送检；空 = 按订单包规则）；charge：补单 / 送检收不收钱（收 / 不收 / 待定；空 = 待定）；
- deliveries：发货记录 [{date, glass_nos, note}]（glass_nos 空 = 这一批剩下的全部）；
- overrides：{行键: {spec | skip | extras}}——这几行按哪个规格算 / 不算 / 附加计费开关；
- bill_spare：这一批另定的备料算不算（空 = 照项目）；note；linked_at / linked_by。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

#: 编号写法（同 `price_adjust._KEY_RE`）：小写字母数字打头，只许小写字母、数字、`_` `.` `-`，最多 64 个字
KEY_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]{0,63}\Z")

#: 附加计费的数量从哪来：键 → 叫法
QTY_SOURCES = {
    "u_total": "U 槽总数",
    "area": "面积",
    "area_mm": "面积 × 玻璃厚度",
    "pieces": "片数",
}
#: 批次类别（订单包规则判出来的同这三样）
CATEGORIES = ("常规", "补单", "送检")
#: 补单 / 送检收不收钱
CHARGES = ("收", "不收", "待定")

_PROJECT_KEYS = {"customer", "project_name", "contract_no", "contract_amount", "supplements", "tax_rate",
                 "quantities", "extras", "ledger", "match", "settings", "statements"}
_SETTING_KEYS = {"lead_days", "pay_months", "remind_before_days", "bill_spare", "guarantee_pct"}
_EXTRA_KEYS = {"name", "unit", "price", "qty", "when"}


def D(value) -> Decimal | None:
    """数 → Decimal；空 / 读不出回 None。布尔不当数（YAML 里 yes 会读成 True）。"""
    if value is None or isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def iso_date(value) -> date | None:
    """YYYY-MM-DD（也收 date）→ date；读不出回 None。"""
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


@dataclass(frozen=True)
class Extra:
    """一样附加计费（合同附件里另列单价的：卡槽按个、均质按 ㎡·mm、彩釉 / 磨砂按 ㎡…）。"""

    name: str
    unit: str
    price: Decimal
    qty: str            # QTY_SOURCES 的键
    when: str = ""      # 认哪几行的记号；空 = 每一行


@dataclass(frozen=True)
class Settings:
    lead_days: int | None = None
    pay_months: int | None = None
    remind_before_days: int = 3
    bill_spare: bool | None = None
    guarantee_pct: Decimal | None = None


@dataclass(frozen=True)
class Project:
    key: str
    name: str                                    # 项目叫法（行上的 title）
    customer: str = ""
    project_name: str = ""
    contract_no: str = ""
    contract_amount: Decimal | None = None
    supplements: tuple[tuple[str, Decimal], ...] = ()
    tax_rate: Decimal | None = None
    quantities: tuple[tuple[str, Decimal], ...] = ()
    extras: tuple[Extra, ...] = ()
    ledger: str = ""
    takeoff_prefixes: tuple[str, ...] = ()
    project_names: tuple[str, ...] = ()
    settings: Settings = field(default_factory=Settings)
    statements: tuple[tuple[str, str, Decimal | None], ...] = ()   # (YYYY-MM, 出过的日子, 合计)

    @property
    def contract_total(self) -> Decimal | None:
        """合同额 + 补充协议；合同额没写回 None（不拿补充协议单独当合同额）。"""
        if self.contract_amount is None:
            return None
        return self.contract_amount + sum((a for _n, a in self.supplements), Decimal(0))

    def quantity_of(self, spec: str) -> Decimal | None:
        from bll.pricing.price_adjust import canon

        key = canon(spec)
        for k, q in self.quantities:
            if canon(k) == key:
                return q
        return None


def _text(raw, name: str, limit: int = 200) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (dict, list, bool)):
        raise ValueError(f"「{name}」要写一段字。")
    text = str(raw).strip()
    if len(text) > limit:
        raise ValueError(f"「{name}」太长了（最多 {limit} 个字）。")
    return text


def _money(raw, name: str) -> Decimal | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = D(raw)
    if value is None or value < 0:
        raise ValueError(f"「{name}」要写一个不小于 0 的数，写的是「{raw}」。")
    return value


def _int(raw, name: str, lo: int, hi: int) -> int | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = D(raw)
    if value is None or value != value.to_integral_value() or not lo <= int(value) <= hi:
        raise ValueError(f"「{name}」要写 {lo}～{hi} 的整数，写的是「{raw}」。")
    return int(value)


def _texts(raw, name: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out = []
    for it in items:
        if isinstance(it, (dict, list, bool)) or it is None:
            raise ValueError(f"「{name}」要写成几段字。")
        text = str(it).strip()
        if text and text not in out:
            out.append(text)
    return tuple(out)


def _bool_or_none(raw, name: str) -> bool | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip()
    if text in ("算", "是", "true", "True", "收"):
        return True
    if text in ("不算", "否", "false", "False", "不收"):
        return False
    raise ValueError(f"「{name}」只认 算 / 不算 / 空着，写的是「{raw}」。")


def parse_extra(raw, where: str = "附加计费") -> Extra:
    if not isinstance(raw, dict):
        raise ValueError(f"{where}要写成 {{name, unit, price, qty}}。")
    extra = set(raw) - _EXTRA_KEYS
    if extra:
        raise ValueError(f"{where}里认不得「{'、'.join(sorted(map(str, extra)))}」。")
    name = _text(raw.get("name"), f"{where}的名字", 40)
    if not name:
        raise ValueError(f"{where}没写名字。")
    price = _money(raw.get("price"), f"{where}「{name}」的单价")
    if price is None:
        raise ValueError(f"{where}「{name}」没写单价。")
    qty = str(raw.get("qty") or "").strip()
    if qty not in QTY_SOURCES:
        raise ValueError(f"{where}「{name}」的数量从哪来只认：" +
                         "、".join(f"{k}（{v}）" for k, v in QTY_SOURCES.items()) + f"，写的是「{qty}」。")
    return Extra(name=name, unit=_text(raw.get("unit"), f"{where}「{name}」的单位", 10), price=price,
                 qty=qty, when=_text(raw.get("when"), f"{where}「{name}」的记号", 20))


def parse_project(key: str, raw, *, title: str = "") -> Project:
    """校一份项目记录（存之前、读出来都过这里）。认不得的写法抛 ValueError（中文原因）。"""
    if not KEY_RE.fullmatch(str(key or "")):
        raise ValueError(f"项目编号「{key}」只许小写字母、数字、_ . -，最多 64 个字。")
    if not isinstance(raw, dict):
        raise ValueError("项目要写成一份字典。")
    extra = set(raw) - _PROJECT_KEYS
    if extra:
        raise ValueError(f"项目里认不得「{'、'.join(sorted(map(str, extra)))}」。")
    supplements = []
    for i, it in enumerate(raw.get("supplements") or [], 1):
        if not isinstance(it, dict):
            raise ValueError(f"补充协议第 {i} 条要写成 {{name, amount}}。")
        amount = _money(it.get("amount"), f"补充协议第 {i} 条的金额")
        if amount is None:
            raise ValueError(f"补充协议第 {i} 条没写金额。")
        supplements.append((_text(it.get("name"), f"补充协议第 {i} 条的名字", 60) or f"补充协议 {i}", amount))
    quantities = []
    q_raw = raw.get("quantities") or {}
    if not isinstance(q_raw, dict):
        raise ValueError("暂估量要写成 {规格: 数量}。")
    for spec, qty in q_raw.items():
        value = _money(qty, f"规格「{spec}」的暂估量")
        if value is not None:
            quantities.append((str(spec).strip(), value))
    extras = tuple(parse_extra(it, f"附加计费第 {i} 条") for i, it in enumerate(raw.get("extras") or [], 1))
    names = [x.name for x in extras]
    if len(set(names)) != len(names):
        raise ValueError("附加计费里有两条同名的。")
    match = raw.get("match") or {}
    if not isinstance(match, dict) or set(match) - {"takeoff_prefixes", "project_names"}:
        raise ValueError("「match」只认 takeoff_prefixes、project_names。")
    s_raw = raw.get("settings") or {}
    if not isinstance(s_raw, dict) or set(s_raw) - _SETTING_KEYS:
        bad = set(s_raw) - _SETTING_KEYS if isinstance(s_raw, dict) else {"settings"}
        raise ValueError(f"设置里认不得「{'、'.join(sorted(map(str, bad)))}」。")
    remind = _int(s_raw.get("remind_before_days"), "提前几天提醒", 0, 60)
    settings = Settings(
        lead_days=_int(s_raw.get("lead_days"), "下单后几天到货", 1, 365),
        pay_months=_int(s_raw.get("pay_months"), "账期几个月", 1, 60),
        remind_before_days=3 if remind is None else remind,
        bill_spare=_bool_or_none(s_raw.get("bill_spare"), "备料算不算钱"),
        guarantee_pct=_money(s_raw.get("guarantee_pct"), "保函百分比"),
    )
    tax = _money(raw.get("tax_rate"), "税率")
    if tax is not None and tax >= 100:
        raise ValueError("税率按百分比写（13 就是 13%）。")
    statements = []
    st_raw = raw.get("statements") or {}
    if isinstance(st_raw, dict):
        for month, it in st_raw.items():
            if re.fullmatch(r"\d{4}-\d{2}", str(month)) and isinstance(it, dict):
                statements.append((str(month), str(it.get("date") or ""), D(it.get("amount"))))
    return Project(
        key=str(key), name=str(title or "").strip() or _text(raw.get("project_name"), "项目名称") or str(key),
        customer=_text(raw.get("customer"), "需方"),
        project_name=_text(raw.get("project_name"), "项目名称"),
        contract_no=_text(raw.get("contract_no"), "合同编号", 80),
        contract_amount=_money(raw.get("contract_amount"), "合同额"),
        supplements=tuple(supplements), tax_rate=tax, quantities=tuple(quantities), extras=extras,
        ledger=_text(raw.get("ledger"), "台账编号", 64),
        takeoff_prefixes=_texts(match.get("takeoff_prefixes"), "提料单编号前缀"),
        project_names=_texts(match.get("project_names"), "项目名称的写法"),
        settings=settings, statements=tuple(sorted(statements)),
    )


def project_dict(p: Project) -> dict:
    """项目 → 存进库的那一份（与 `parse_project` 往返）。"""
    def num(x):
        return None if x is None else (int(x) if x == x.to_integral_value() else float(x))

    return {
        "customer": p.customer, "project_name": p.project_name, "contract_no": p.contract_no,
        "contract_amount": num(p.contract_amount),
        "supplements": [{"name": n, "amount": num(a)} for n, a in p.supplements],
        "tax_rate": num(p.tax_rate),
        "quantities": {k: num(q) for k, q in p.quantities},
        "extras": [{"name": x.name, "unit": x.unit, "price": num(x.price), "qty": x.qty, "when": x.when}
                   for x in p.extras],
        "ledger": p.ledger,
        "match": {"takeoff_prefixes": list(p.takeoff_prefixes), "project_names": list(p.project_names)},
        "settings": {"lead_days": p.settings.lead_days, "pay_months": p.settings.pay_months,
                     "remind_before_days": p.settings.remind_before_days, "bill_spare": p.settings.bill_spare,
                     "guarantee_pct": num(p.settings.guarantee_pct)},
        "statements": {m: {"date": d, "amount": num(a)} for m, d, a in p.statements},
    }


# ---------------------------------------------------------------- 批次


@dataclass
class Delivery:
    date: date
    glass_nos: tuple[str, ...] = ()      # 空 = 这一批剩下的全部
    note: str = ""


@dataclass
class BatchState:
    """一批挂在项目里的记录（人定过的那几样）。"""

    order_id: int
    project: str
    order_date: date | None = None          # 人填的下单日期
    category: str = ""                       # 人定的类别
    charge: str = ""                         # 补单 / 送检收不收钱
    deliveries: list[Delivery] = field(default_factory=list)
    overrides: dict = field(default_factory=dict)   # 行键 → {spec | skip | extras}
    bill_spare: bool | None = None
    separate: list[str] = field(default_factory=list)  # 提料单编号：人说「不是重发、单算」的（不和别的文件夹并）
    note: str = ""
    linked_at: str = ""
    linked_by: str = ""


_OVERRIDE_KEYS = {"spec", "skip", "extras"}


def clean_override(raw) -> dict:
    """一行的人定：{spec: 台账规格键} / {skip: true} / {extras: {名字: true/false}}；空的那几格去掉。认不得抛 ValueError。"""
    if not isinstance(raw, dict) or set(raw) - _OVERRIDE_KEYS:
        raise ValueError("一行只能定：按哪个规格算（spec）、不算（skip）、附加计费开关（extras）。")
    out: dict = {}
    spec = str(raw.get("spec") or "").strip()
    if spec:
        out["spec"] = spec
    if raw.get("skip") is True:
        out["skip"] = True
    ex = raw.get("extras") or {}
    if not isinstance(ex, dict) or any(not isinstance(v, bool) for v in ex.values()):
        raise ValueError("附加计费开关要写成 {名字: 算 / 不算}。")
    if ex:
        out["extras"] = {str(k).strip(): v for k, v in ex.items() if str(k).strip()}
    return out


def parse_batch(order_id: int, raw, *, strict: bool = False) -> BatchState:
    """批次记录：读的时候宽松（认不出的那一格当没写），存之前 `strict=True` 认不得就抛。"""
    raw = raw if isinstance(raw, dict) else {}
    state = BatchState(order_id=int(order_id), project=str(raw.get("project") or "").strip())

    def bad(what: str) -> None:
        if strict:
            raise ValueError(what)

    if raw.get("order_date"):
        d = iso_date(raw.get("order_date"))
        state.order_date = d if d else None
        if d is None:
            bad(f"下单日期要写 YYYY-MM-DD，写的是「{raw.get('order_date')}」。")
    cat = str(raw.get("category") or "").strip()
    if cat in CATEGORIES:
        state.category = cat
    elif cat:
        bad(f"类别只认：{'、'.join(CATEGORIES)}，写的是「{cat}」。")
    charge = str(raw.get("charge") or "").strip()
    if charge in CHARGES:
        state.charge = charge
    elif charge:
        bad(f"收不收钱只认：{'、'.join(CHARGES)}，写的是「{charge}」。")
    for i, it in enumerate(raw.get("deliveries") or [], 1):
        d = iso_date(it.get("date")) if isinstance(it, dict) else None
        if d is None:
            bad(f"发货记录第 {i} 条的日子要写 YYYY-MM-DD。")
            continue
        nos = it.get("glass_nos") or []
        nos = tuple(str(x).strip() for x in (nos if isinstance(nos, (list, tuple)) else [nos]) if str(x).strip())
        state.deliveries.append(Delivery(d, nos, str(it.get("note") or "").strip()[:200]))
    ov = raw.get("overrides") or {}
    if isinstance(ov, dict):
        for k, v in ov.items():
            try:
                cleaned = clean_override(v)
            except ValueError as exc:
                bad(f"行「{k}」：{exc}")
                continue
            if cleaned:
                state.overrides[str(k)] = cleaned
    try:
        state.bill_spare = _bool_or_none(raw.get("bill_spare"), "备料算不算钱")
    except ValueError as exc:
        bad(str(exc))
    sep = raw.get("separate") or []
    if isinstance(sep, (list, tuple)):
        state.separate = [str(x).strip()[:80] for x in sep if str(x).strip()]
    elif sep:
        bad("「单算的提料单」要写成一串编号。")
    state.note = str(raw.get("note") or "").strip()[:500]
    state.linked_at = str(raw.get("linked_at") or "")
    state.linked_by = str(raw.get("linked_by") or "")
    return state


def batch_dict(state: BatchState) -> dict:
    out: dict = {"project": state.project}
    if state.order_date:
        out["order_date"] = state.order_date.isoformat()
    if state.category:
        out["category"] = state.category
    if state.charge:
        out["charge"] = state.charge
    if state.deliveries:
        out["deliveries"] = [{"date": d.date.isoformat(), "glass_nos": list(d.glass_nos), "note": d.note}
                             for d in state.deliveries]
    if state.overrides:
        out["overrides"] = state.overrides
    if state.bill_spare is not None:
        out["bill_spare"] = state.bill_spare
    if state.separate:
        out["separate"] = list(state.separate)
    if state.note:
        out["note"] = state.note
    if state.linked_at:
        out["linked_at"] = state.linked_at
    if state.linked_by:
        out["linked_by"] = state.linked_by
    return out
