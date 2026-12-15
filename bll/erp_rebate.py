"""照 ERP 里的单子汇总返利、出一张返利审批表（2026-12-14，明言AI「ERP」那一组的 `erp_rebate` / `erp_rebate_file`）。

由来
----
用户 2026-12-14：「今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，没有成功。」原先的返利汇总
（`bll/rebate_summary.py`，2026-12-13）只读明言大脑里有文件夹的那几单（「返利明细」页签那一张），ERP 里直接录的单一单都读不到。
这一份照 ERP 读：订单清单、每一单的明细、明细挂的销售合同那一行（`bll/erp_api/orders_read.py`）。
用户同日拍板：**一家客户一个月的订单出返利审批表 = 所有单并成一张表**（项目名称那格写几个项目，用「、」连）。

每一行怎么带（`row_of`，零模型）
------------------------------
- 产品名称 = 订单行 `ItemName`；高 = `Width`、宽 = `Length`（ERP 的叫法反着，同录单那条路）；数量 = `Num`；
- 合同单价 = 订单行 `Price`，空着 / 是 0 用 `PFPrice`（挂上的销售合同价）；两个都有又不一样的照用 `Price`、在结果里点名
  （返利总计不看合同单价，这一格只是给人看的）；
- 返利单价 = 销售合同那一行（`TransNo` 那张合同里 `LID` = `TransID`）的「返利平方单价」`FLPrice`（0 也是一个答案：合同审核时
  人填的）；合同那一行读不到时用订单行自己的 `FLPrice`；**两边都有又不一样的那一行返利单价空着**，结果里两边都摆、点名是哪单
  第几行（用户原则「对不上就问人」，一个都不预选）；没挂销售合同的行，订单行上大于 0 的才算（没挂合同时那一格的 0 多半是缺省，
  不当成「返利 0」），否则空着、点名「没挂销售合同」。
- 结算面积、返利总计只用 `rebate_form.area` / `rebate_total`（判据只此一份；最低计费面积照本厂资料，同订单文件夹那张表）。

合起来
------
- 每一单照 `rebate_form.totals` 算：有一行缺高宽数量或返利单价，这一单的返利总计空着、**不算进合计**，照实点名几行；
  合计只加算得出的那几单（同 `rebate_summary`）。
- 出表（`export`）：返利审批表原样（`exports_rebate_xls.render_rebate`，模板、公式、并格、三行审批都是那一份），所有单的行并成一张；
  客户写 ERP 档案上的名字，项目名称几个项目用「、」连；行按产品第一次出现的先后排（同一种产品挨着、并成一格），同一种里照
  订单先后与明细先后。落 `<data_root>/exports/`、**不登记进库**（带价，同 `rebate_summary.export`）。
- 带价：看价与岗位两道闸同 `rebate_summary._gate`（`orders.rebate` + 看价权限），过不了一行都不读（调用方先问）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

#: 结果里点名的行最多列几条（多出来写个数）
MAX_NAMED = 60


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _txt(value) -> str:
    from bll.numfmt import fmt_num

    return "" if value is None else fmt_num(float(value))


@dataclass
class Named:
    """结果里点名的一行：哪一单第几行、什么产品、为什么。"""
    order_no: str
    seq: str
    product: str
    why: str = ""
    on_order: str = ""            # 订单行上写的（返利单价 / 单价对不上时）
    on_contract: str = ""         # 销售合同上写的
    contract_no: str = ""


@dataclass
class OrderPart:
    order_no: str
    date: str
    project: str
    customer: str
    rows: list = field(default_factory=list)          # rebate_form.Row（照明细先后）
    qty: Decimal | None = None
    area: Decimal | None = None
    total: Decimal | None = None
    missing: int = 0                                   # 返利单价空着的几行
    incomplete: int = 0                                # 高宽数量缺一样的几行
    said: str = ""                                     # 明细没读成 / 一行都没有

    def why_not_counted(self) -> str:
        if self.total is not None:
            return ""
        if self.said:
            return self.said.rstrip("。")
        bits = []
        if self.missing:
            bits.append(f"{self.missing} 行返利单价空着")
        if self.incomplete:
            bits.append(f"{self.incomplete} 行高度、宽度或数量没写全")
        return "，".join(bits) or "返利总计算不出"


@dataclass
class ErpRebate:
    customer: str = ""
    customer_no: str = ""
    since: str = ""
    until: str = ""
    date_type: str = ""
    orders: list = field(default_factory=list)          # OrderPart，照 ERP 交回的先后（新的在前）
    candidates: list = field(default_factory=list)      # 客户认不定时相近的几家
    conflicts: list = field(default_factory=list)       # 返利单价两边不一样的行（Named）
    no_rebate: list = field(default_factory=list)       # 返利单价空着的行（Named，why 写原因）
    price_differs: list = field(default_factory=list)   # 订单单价与销售合同单价不一样的行（Named）
    dropped: int = 0
    total: Decimal = Decimal(0)
    area: Decimal = Decimal(0)
    counted: int = 0
    min_area: float | None = None
    said: str = ""

    @property
    def projects(self) -> list[str]:
        """这几单的项目（照时间先后，早的在前：`orders` 是 ERP 交回的新的在前）。"""
        return list(dict.fromkeys(o.project for o in reversed(self.orders) if o.project))

    @property
    def skipped(self) -> list:
        return [o for o in self.orders if o.total is None]


def gate() -> str:
    """看价与岗位那两道闸（同 `rebate_summary._gate`）：过不了回原因。"""
    from bll import rebate_summary

    return rebate_summary._gate()                                     # noqa: SLF001 - 判据只此一份


def _contract_price(line: dict) -> str:
    for key in ("price", "contract_price"):
        got = line.get(key)
        if got:
            return _txt(got)
    return ""


def row_of(order_no: str, line: dict, contract: dict | None, out: ErpRebate):
    """一行明细 → `rebate_form.Row`；返利单价对不上 / 空着、单价两边不一样的行记进 `out`。"""
    from bll import rebate_form

    seq, product = _s(line.get("seq")), _s(line.get("product"))
    linked = bool(_s(line.get("contract_no")))
    on_order = line.get("rebate_price")
    on_contract = contract.get("rebate_price") if contract else None
    rebate = ""
    if on_order is not None and on_contract is not None and abs(float(on_order) - float(on_contract)) > 1e-6:
        out.conflicts.append(Named(order_no, seq, product, on_order=_txt(on_order), on_contract=_txt(on_contract),
                                   contract_no=_s(line.get("contract_no"))))
    elif on_contract is not None:
        rebate = _txt(on_contract)
    elif linked and on_order is not None:
        rebate = _txt(on_order)
    elif not linked and on_order:
        rebate = _txt(on_order)
    else:
        why = ("没挂销售合同，订单行上也没写返利单价" if not linked
               else "销售合同上那一行没找到，订单行上也没写返利单价")
        out.no_rebate.append(Named(order_no, seq, product, why=why, contract_no=_s(line.get("contract_no"))))
    price, sale = line.get("price"), line.get("contract_price")
    if price and sale and abs(float(price) - float(sale)) > 1e-6:
        out.price_differs.append(Named(order_no, seq, product, on_order=_txt(price), on_contract=_txt(sale),
                                       contract_no=_s(line.get("contract_no"))))
    return rebate_form.Row(product=product, height=_txt(line.get("height_mm")), width=_txt(line.get("width_mm")),
                           qty=_txt(line.get("qty")), contract_price=_contract_price(line), rebate_price=rebate)


def collect(session, *, customer: str = "", order_nos=(), since: str = "", until: str = "", date_type: str = "",
            should_stop=None, min_area=None, max_hours: float = 24) -> ErpRebate:
    """读 ERP、一单一单带出返利（见文件头）。闸由调用方先问（`gate`）。出错抛 ErpError（连不上、没登上…）。"""
    from bll import rebate_form
    from bll.erp_api import orders_read as rd
    from bll.erp_api.session import ErpError

    listed = rd.list_orders(session, customer=customer, order_nos=order_nos, since=since, until=until,
                            date_type=date_type, max_hours=max_hours)
    out = ErpRebate(since=listed.since, until=listed.until, date_type=listed.date_type, candidates=listed.candidates,
                    dropped=listed.dropped, said=listed.said,
                    min_area=rebate_form._min_area() if min_area is None else min_area)   # noqa: SLF001 - 同一份最低计费面积
    if listed.customer is not None:
        out.customer, out.customer_no = _s(listed.customer.get("CTName")), _s(listed.customer.get("CTNo"))
    contracts: dict = {}
    for head in listed.orders:
        if should_stop is not None and should_stop():
            break
        part = OrderPart(order_no=head["order_no"], date=head["date"], project=head["project"],
                         customer=head["customer"])
        out.orders.append(part)
        try:
            lines = rd.order_lines(session, part.order_no)
        except ErpError as exc:
            if exc.code in ("blocked", "config", "login", "network"):
                raise
            part.said = f"明细没读成：{exc.said}"
            continue
        for line in lines:
            sno, lid = _s(line.get("contract_no")), _s(line.get("contract_line"))
            if sno and sno not in contracts:
                try:
                    contracts[sno] = rd.contract_lines(session, sno)
                except ErpError as exc:
                    if exc.code in ("blocked", "config", "login", "network"):
                        raise
                    contracts[sno] = {}
            contract = contracts.get(sno, {}).get(lid) if sno and lid else None
            row = row_of(part.order_no, line, contract, out)
            if any(getattr(row, k) for k in rebate_form.EDITABLE):
                part.rows.append(row)
        if not part.rows:
            part.said = part.said or "这一单 ERP 里没有明细。"
            continue
        one = rebate_form.Rebate(order_id=0, rows=part.rows, min_area=out.min_area)
        part.qty, part.area, part.total = rebate_form.totals(one)
        part.incomplete = sum(1 for r in part.rows if rebate_form.area(r, out.min_area) is None)
        part.missing = sum(1 for r in part.rows if rebate_form.area(r, out.min_area) is not None
                           and rebate_form._num(r.rebate_price) is None)                 # noqa: SLF001 - 同一份读数
    if not out.customer:
        names = list(dict.fromkeys(o.customer for o in out.orders if o.customer))
        if len(names) == 1:
            out.customer = names[0]
    for part in out.orders:
        if part.total is not None:
            out.counted += 1
            out.total += part.total
            out.area += part.area or Decimal(0)
    return out


# ---------------------------------------------------------------- 并成一张表

def merged_form(er: ErpRebate):
    """所有单的行并成一张返利审批表（`rebate_form.Rebate`）：行按产品第一次出现的先后排，同一种里照订单与明细先后。"""
    from bll import rebate_form

    order: dict = {}
    for part in reversed(er.orders):                 # ERP 新的在前：表上照时间先后，早的在前
        for row in part.rows:
            order.setdefault(row.product, []).append(row)
    rows = [r for rs in order.values() for r in rs]
    return rebate_form.Rebate(order_id=0, customer=er.customer, project="、".join(er.projects), rows=rows,
                              source="ERP", min_area=er.min_area)


def _span_label(er: ErpRebate) -> str:
    """文件名里的那一段：整一个月写「2026年11月」，别的写「1101-1130」；按订单号读的不写。"""
    import calendar

    from bll import dates

    a, b = dates.parse(er.since), dates.parse(er.until)
    if a is None or b is None:
        return ""
    if a.day == 1 and a.year == b.year and a.month == b.month and b.day == calendar.monthrange(b.year, b.month)[1]:
        return f"{a.year}年{a.month}月"
    return f"{a:%m%d}-{b:%m%d}" if a.year == b.year else f"{a:%Y%m%d}-{b:%Y%m%d}"


def export(er: ErpRebate) -> Path:
    """返利审批表落 `<data_root>/exports/`（撞名接「_2」，不登记进库），回路径。没有看价权限抛 PermissionError。"""
    import re

    from bll import clock
    from bll.exports import export_root, fresh_path
    from bll.exports_rebate_xls import TITLE, render_rebate

    who = re.sub(r'[\\/:*?"<>|\s]+', "", er.customer or "ERP")[:40]
    name = f"{clock.now().strftime('%y%m%d')}{who}{_span_label(er)}{TITLE}.xlsx"
    path, _said = render_rebate(merged_form(er), out_path=fresh_path(export_root() / name))
    return path


# ---------------------------------------------------------------- 给模型看的、一句结果

def _money(value) -> str:
    from bll import rebate_form

    return rebate_form.fmt(value, 2) if value is not None else "未提供"


def _area(value) -> str:
    from bll import rebate_form

    return rebate_form.fmt(value, 4) if value is not None else "未提供"


def _named(rows: list, keys: tuple) -> list:
    out = []
    for n in rows[:MAX_NAMED]:
        one = {"订单号": n.order_no or "未提供", "第几行": n.seq or "未提供", "产品": n.product or "未提供"}
        for key, zh in keys:
            got = getattr(n, key)
            if got:
                one[zh] = got
        out.append(one)
    if len(rows) > MAX_NAMED:
        out.append({"另有": f"{len(rows) - MAX_NAMED} 行没列出来"})
    return out


def to_json(er: ErpRebate) -> dict:
    """`erp_rebate` 交回给模型的那一份（钱两位、面积四位，缺的写「未提供」）。"""
    from bll.erp_api.orders_read import near_said

    out: dict = {}
    if er.said:
        out["说明"] = er.said
    if er.candidates:
        out["客户名对不上，ERP 客户档案里相近的客户"] = near_said(er.candidates)
    if not er.orders:
        return out
    out["客户"] = (f"{er.customer}（ERP 编号 {er.customer_no}）" if er.customer_no else er.customer) or "未提供"
    if er.since:
        out["日期"] = f"{er.date_type} {er.since} 到 {er.until}"
    out["项目"] = er.projects or ["未提供"]
    out["订单数"] = len(er.orders)
    out["返利总计（算得出的几单相加）"] = _money(er.total)
    out["结算面积（算得出的几单相加）"] = _area(er.area)
    out["算进合计的单数"] = er.counted
    out["每一单"] = [{"订单号": o.order_no or "未提供", "日期": o.date or "未提供", "项目": o.project or "未提供",
                    "行数": len(o.rows), "结算面积": _area(o.area), "返利总计": _money(o.total),
                    **({"没算进合计": o.why_not_counted()} if o.total is None else {})} for o in er.orders]
    if er.conflicts:
        out["返利单价对不上的行（订单行与销售合同写的不一样，表上空着）"] = _named(
            er.conflicts, (("on_order", "订单行上写的"), ("on_contract", "销售合同上写的"), ("contract_no", "销售合同")))
    if er.no_rebate:
        out["返利单价空着的行"] = _named(er.no_rebate, (("why", "原因"), ("contract_no", "销售合同")))
    if er.price_differs:
        out["订单单价与销售合同单价不一样的行（表上照订单单价）"] = _named(
            er.price_differs, (("on_order", "订单单价"), ("on_contract", "销售合同单价"), ("contract_no", "销售合同")))
    if er.dropped:
        out["ERP 交回而客户或日期对不上、没算的单"] = er.dropped
    return out


def said_of(er: ErpRebate) -> str:
    """一句结果（出表时工具条上那一句；只说事实）。"""
    if not er.orders:
        return er.said or "ERP 里没有要汇总的订单。"
    head = f"{er.customer or '这几单'}共 {len(er.orders)} 单，返利总计 {_money(er.total)} 元"
    left = er.skipped
    tail = f"（另 {len(left)} 单算不出，没算进去）" if left else ""
    odd = f"；{len(er.conflicts)} 行返利单价订单与销售合同不一样，表上空着" if er.conflicts else ""
    return f"{head}{tail}{odd}。"


__all__ = ["ErpRebate", "OrderPart", "Named", "gate", "collect", "merged_form", "export", "to_json", "said_of",
           "row_of"]
