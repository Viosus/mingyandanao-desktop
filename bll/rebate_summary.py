"""同一客户几单的返利汇总（2026-12-13，明言AI 的 `rebate_summary` / `rebate_summary_file`）。

由来
----
用户 2026-12-13：「用户要求能在明言AI里面汇总几个订单的返利，逻辑在于同一客户多订单。」订单文件夹「返利明细」页签那张返利审批表
（`bll/rebate_form.py`，2026-12-07）一张只管一单；同一家客户几单的返利要一单一单点开再自己加。这里把几单的那几张表照同一份算法
（**不另写一份**）合起来：每一单的返利审批表就是页签上那一张（`rebate_form.build`：人改过存过的照存的，没改过的照最新那份已制合同、
再照库里的明细带出；返利单价照录 ERP 时人填的「返利平方单价」带），按单一行、按产品（产品名称 + 合同单价 + 返利单价）并一行。

认哪几单
--------
- 给了客户：这一家的全部写法（标准名、简称、别名，`customer_overview.match_names`，同资源页按客户筛，只认精确相等）下的订单；
  认不出这家时列出订单上客户名里含这几个字的几家（交给模型问人是哪一家，不替人挑）；
- 给了订单号 / 订单编号：就那几单（几家客户的混在一起照实说）；
- 可按下单日期筛（`since` / `until`，订单上没写下单日期的按录入那天）；最多 `MAX_ORDERS` 单（最近的在前），多出来的照实说几单没算；
- 这个账号看不见的单一律不算（`limits.orders_where` / `can_see`，同资源页）。

口径
----
- **一个数不编**（铁律 3）：一单里有一行缺高、宽、数量或返利单价，这一单的返利总计就空着、**不算进合计**，照实点名几行没填；
  合计只加算得出的那几单（同返利审批表「缺一样就空着」）。结算面积、返利总计的算法只在 `rebate_form.area` / `rebate_total`。
- 带价（合同单价、返利单价）：没有看价权限一行不读（`rebate_form.price_ok`），岗位用不了「返利明细」的也不读（`orders.rebate`）。
- 汇总表（xlsx）落 `<data_root>/exports/`、**不登记进库**（带价，登记成没挂单的文件全公司都读得到；同价格确认书草案）。
- 纯 bll、零 Qt、零模型。已制合同只在云上的要取回（`rebate_form.build` 里），调用方放后台（明言AI 的工具本来就在后台线程上）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

#: 一次最多汇总几单（每一单可能要从云上取回已制合同再读）
MAX_ORDERS = 50
#: 认不出客户时最多列几家相近的
MAX_NEAR = 8

NO_CUSTOMER_OR_ORDERS = "没给客户，也没给订单号，没有汇总。"


def _s(value) -> str:
    return str(value or "").strip()


@dataclass
class OrderRebate:
    """一单的返利（就是那一单「返利明细」页签上那张表合起来的数）。"""
    order_id: int
    order_no: str
    customer: str
    project: str
    order_date: str
    source: str = ""
    rows: list = field(default_factory=list)       # rebate_form.Row
    qty: Decimal | None = None
    area: Decimal | None = None
    total: Decimal | None = None
    missing: int = 0                               # 返利单价没填的几行
    incomplete: int = 0                            # 高宽数量缺一样的几行
    min_area: float | None = None
    said: str = ""                                 # 一行都没有时的原因（「这一单没有已制合同，也没有明细。」）

    def why_not_counted(self) -> str:
        """这一单没算进合计的原因（算进了回空串）。"""
        if self.total is not None:
            return ""
        if self.said:
            return self.said.rstrip("。")
        bits = []
        if self.missing:
            bits.append(f"{self.missing} 行没填返利单价")
        if self.incomplete:
            bits.append(f"{self.incomplete} 行高度、宽度或数量没写全")
        return "，".join(bits) or "返利总计算不出"


@dataclass
class Summary:
    customer: str = ""
    orders: list = field(default_factory=list)     # OrderRebate
    products: list = field(default_factory=list)   # [{product, contract_price, rebate_price, qty, area, total}]
    total: Decimal = Decimal(0)                     # 算得出的那几单加起来
    area: Decimal = Decimal(0)
    counted: int = 0                                # 算进合计的几单
    more: int = 0                                   # 超过 MAX_ORDERS 没算的几单
    customers: list = field(default_factory=list)   # 这几单是哪几家（不止一家时照实说）
    near: list = field(default_factory=list)        # 客户名认不出时相近的几家
    said: str = ""                                  # 一单都没汇总时的原因

    @property
    def skipped(self) -> list:
        return [o for o in self.orders if o.total is None]


# ---------------------------------------------------------------- 认哪几单

def _gate() -> str:
    """看价与岗位那两道闸：过不了回原因（一行都不读）。"""
    from bll import rebate_form

    try:
        from bll.auth import features

        if not features.allowed("orders.rebate"):
            return features.hidden_said("orders.rebate") + "，没有汇总返利。"
    except Exception:  # noqa: BLE001 - 判不出岗位按能用（看价那一道照样判）
        pass
    if not rebate_form.price_ok():
        return rebate_form.NO_PRICE_SAID
    return ""


def _date_of(row: dict) -> str:
    """一单的下单日期（订单上写的；没写按录入那天）：YYYY-MM-DD。"""
    for key in ("order_date", "created_at"):
        got = _day(_s(row.get(key))[:10])
        if got:
            return got
    return ""


def _day(text: str) -> str:
    """一个日子写成 YYYY-MM-DD；认不出回空串（`bll/dates` 一份认法）。"""
    from bll import dates

    return dates.iso(dates.parse(text)) if _s(text) else ""


def _in_range(day: str, since: str, until: str) -> bool:
    if since and (not day or day < since):
        return False
    if until and (not day or day > until):
        return False
    return True


def _visible_rows(conn, where: str, params: list) -> list[dict]:
    from bll.auth import limits

    cond = limits.orders_where()
    sql = ("SELECT id, order_no, customer, project_name, order_date, created_at FROM orders WHERE "
           + where + (f" AND {cond}" if cond else ""))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _near_customers(conn, text: str) -> list[str]:
    """订单上客户名里含这几个字的几家（认不出客户时摆给模型问人；只看这个账号看得见的单）。"""
    want = _s(text)
    if not want:
        return []
    rows = _visible_rows(conn, "customer LIKE ?", [f"%{want}%"])
    return list(dict.fromkeys(_s(r.get("customer")) for r in rows if _s(r.get("customer"))))[:MAX_NEAR]


def pick_orders(conn, *, customer: str = "", order_ids=(), order_nos=(), since: str = "",
                until: str = "") -> tuple[list[dict], int, list[str], str]:
    """(要汇总的那几单（最近的在前、最多 `MAX_ORDERS`）, 多出来没算的几单, 认不出客户时相近的几家, 一单都没有时的原因)。"""
    from bll.auth import limits
    from bll.store import order_ops
    from bll.store.customer_overview import match_names

    since, until = _day(since), _day(until)
    picked: list[dict] = []
    said: list[str] = []
    ids = []
    for raw in order_ids or ():
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            said.append(f"订单编号「{raw}」不是一个数")
    for no in order_nos or ():
        hit = order_ops.find_visible_order(conn, _s(no))
        if hit is None:
            said.append(order_ops.missing_order_said(conn, _s(no)).rstrip("。"))
        else:
            ids.append(int(hit["id"]))
    if ids:
        holes = ",".join("?" * len(set(ids)))
        rows = _visible_rows(conn, f"id IN ({holes})", sorted(set(ids)))
        seen = {int(r["id"]) for r in rows}
        for oid in dict.fromkeys(ids):
            if oid not in seen:
                exists = conn.execute("SELECT id FROM orders WHERE id = ?", (oid,)).fetchone()
                said.append(f"编号 {oid} 那一单{limits.hidden_tail_for(conn, oid)}" if exists is not None
                            else f"没有编号 {oid} 那一单")
        picked = rows
    near: list[str] = []
    if _s(customer) and not ids and not order_nos:
        names = match_names(conn, _s(customer))
        holes = ",".join("?" * len(names))
        picked = _visible_rows(conn, f"customer IN ({holes})", names) if names else []
        if not picked:
            near = [n for n in _near_customers(conn, customer) if n not in names]
            said.append(f"没有找到客户「{_s(customer)}」的订单")
    elif not ids and not order_nos:
        return [], 0, [], NO_CUSTOMER_OR_ORDERS
    picked = [r for r in picked if _in_range(_date_of(r), since, until)]
    if not picked and (since or until) and not said:
        said.append(f"{since or '最早'} 到 {until or '现在'} 之间没有这几单")
    picked.sort(key=lambda r: (_date_of(r), int(r["id"])), reverse=True)
    more = max(0, len(picked) - MAX_ORDERS)
    return picked[:MAX_ORDERS], more, near, "；".join(said) + ("。" if said else "")


# ---------------------------------------------------------------- 每一单、合起来

def _one(conn, row: dict, should_stop=None) -> OrderRebate:
    from bll import rebate_form

    got = rebate_form.build(conn, int(row["id"]), should_stop=should_stop)
    out = OrderRebate(order_id=int(row["id"]), order_no=_s(row.get("order_no")),
                      customer=got.customer or _s(row.get("customer")), project=got.project or _s(row.get("project_name")),
                      order_date=_date_of(row), source=got.source, min_area=got.min_area, said=got.said)
    out.rows = [r for r in got.rows if any(getattr(r, k) for k in rebate_form.EDITABLE)]
    if not out.rows:
        out.said = out.said or rebate_form.NOTHING
        return out
    out.qty, out.area, out.total = rebate_form.totals(got)
    out.missing = sum(1 for r in out.rows if rebate_form.area(r, got.min_area) is not None
                      and rebate_form._num(r.rebate_price) is None)                  # noqa: SLF001 - 同一份读数
    out.incomplete = sum(1 for r in out.rows if rebate_form.area(r, got.min_area) is None)
    return out


def _price_key(text) -> str:
    from bll import rebate_form

    got = rebate_form._num(text)                                                       # noqa: SLF001 - 同一份读数
    return format(got.normalize(), "f") if got is not None else _s(text)


def _products(orders: list) -> list[dict]:
    """按产品名称 + 合同单价 + 返利单价并一行（几单都有同一种的加在一起）；有一行算不出，那一格的合计空着。"""
    from bll import rebate_form

    groups: dict = {}
    for o in orders:
        for r in o.rows:
            key = (r.product, _price_key(r.contract_price), _price_key(r.rebate_price))
            g = groups.setdefault(key, {"product": r.product, "contract_price": key[1], "rebate_price": key[2],
                                        "qty": Decimal(0), "area": Decimal(0), "total": Decimal(0), "orders": []})
            n, a, t = rebate_form._num(r.qty), rebate_form.area(r, o.min_area), rebate_form.rebate_total(r, o.min_area)  # noqa: SLF001
            g["qty"] = g["qty"] + n if g["qty"] is not None and n is not None else None
            g["area"] = g["area"] + a if g["area"] is not None and a is not None else None
            g["total"] = g["total"] + t if g["total"] is not None and t is not None else None
            if o.order_no not in g["orders"]:
                g["orders"].append(o.order_no)
    return list(groups.values())


def summarize(conn, *, customer: str = "", order_ids=(), order_nos=(), since: str = "", until: str = "",
              should_stop=None) -> Summary:
    """汇总这几单的返利（见文件头）。闸过不了、一单都认不出时 `said` 说原因、别的空着。"""
    out = Summary(customer=_s(customer))
    out.said = _gate()
    if out.said:
        return out
    rows, more, near, said = pick_orders(conn, customer=customer, order_ids=order_ids, order_nos=order_nos,
                                         since=since, until=until)
    out.more, out.near = more, near
    if not rows:
        out.said = said or "没有要汇总的订单。"
        return out
    if said:
        out.said = said                                # 点名的几单里有认不出的：照实说，认得出的照汇总
    for row in rows:
        if should_stop is not None and should_stop():
            break
        out.orders.append(_one(conn, row, should_stop))
    out.customers = list(dict.fromkeys(o.customer for o in out.orders if o.customer))
    if not out.customer and len(out.customers) == 1:
        out.customer = out.customers[0]
    for o in out.orders:
        if o.total is not None:
            out.counted += 1
            out.total += o.total
            out.area += o.area or Decimal(0)
    out.products = _products(out.orders)
    return out


# ---------------------------------------------------------------- 给模型看的、汇总表

def _money(value) -> str:
    from bll import rebate_form

    return rebate_form.fmt(value, 2) if value is not None else "未提供"


def _area(value) -> str:
    from bll import rebate_form

    return rebate_form.fmt(value, 4) if value is not None else "未提供"


def _count(value) -> str:
    from bll import rebate_form

    return rebate_form.fmt(value) if value is not None else "未提供"


def to_json(summary: Summary) -> dict:
    """明言AI `rebate_summary` 交回给模型的那一份（数照返利审批表的写法：钱两位、面积四位，缺的写「未提供」）。"""
    out: dict = {}
    if summary.said:
        out["说明"] = summary.said
    if summary.near:
        out["客户名对不上，订单上相近的客户"] = summary.near
    if not summary.orders:
        return out
    out["客户"] = summary.customer or "未提供"
    if len(summary.customers) > 1:
        out["这几单的客户"] = summary.customers
    out["汇总了几单"] = len(summary.orders)
    if summary.more:
        out["超过上限没汇总的单数"] = summary.more
    out["返利总计（算得出的几单相加）"] = _money(summary.total)
    out["结算面积（算得出的几单相加）"] = _area(summary.area)
    out["算进合计的单数"] = summary.counted
    out["每一单"] = [{"订单号": o.order_no or "未提供", "编号": o.order_id, "项目": o.project or "未提供",
                    "下单日期": o.order_date or "未提供", "取自": o.source or "未提供", "行数": len(o.rows),
                    "数量": _count(o.qty),
                    "结算面积": _area(o.area), "返利总计": _money(o.total),
                    **({"没算进合计": o.why_not_counted()} if o.total is None else {})}
                   for o in summary.orders]
    out["按产品"] = [{"产品名称": p["product"] or "未提供", "合同单价": p["contract_price"] or "未提供",
                    "返利单价": p["rebate_price"] or "未提供", "结算面积": _area(p["area"]),
                    "返利总计": _money(p["total"]), "订单号": [n or "未提供" for n in p["orders"]]}
                   for p in summary.products]
    return out


def said_of(summary: Summary) -> str:
    """一句结果（汇总表放进对话时工具条上那一句；只说事实）。"""
    if not summary.orders:
        return summary.said or "没有要汇总的订单。"
    head = f"{summary.customer or '这几单'}共 {len(summary.orders)} 单，返利总计 {_money(summary.total)} 元"
    left = summary.skipped
    tail = f"（另 {len(left)} 单算不出，没算进去）" if left else ""
    more = f"；超过 {MAX_ORDERS} 单的 {summary.more} 单没汇总" if summary.more else ""
    return f"{head}{tail}{more}。"


def _safe(text: str) -> str:
    bad = '<>:"/\\|?*\r\n\t'
    return "".join("_" if ch in bad else ch for ch in _s(text)).strip(". ")[:40] or "返利"


#: 汇总表三张工作表的表头
SUMMARY_HEAD = ("订单号", "项目名称", "下单日期", "取自", "数量", "结算面积", "返利总计", "没算进合计的原因")
PRODUCT_HEAD = ("产品名称", "合同单价", "返利单价", "数量", "结算面积", "返利总计", "订单号")
DETAIL_HEAD = ("订单号", "项目名称", "产品名称", "高度", "宽度", "数量", "结算面积", "合同单价", "返利单价", "返利总计")


def write_xlsx(summary: Summary, path: Path) -> Path:
    """汇总表：「汇总」一单一行 + 合计、「按产品」、「明细」逐行（返利审批表那几列加订单号与项目）。数写成数（钱两位、面积四位）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    from bll import rebate_form

    def num(value):
        return float(value) if value is not None else None

    wb = Workbook()
    ws = wb.active
    ws.title = "汇总"
    bold = Font(bold=True)
    ws.append([f"{summary.customer or '这几单'}返利汇总"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(list(SUMMARY_HEAD))
    for c in ws[2]:
        c.font = bold
    for o in summary.orders:
        ws.append([o.order_no or "未提供", o.project, o.order_date, o.source, num(o.qty), num(o.area), num(o.total),
                   o.why_not_counted()])
    ws.append(["合计（算得出的几单）", "", "", "", None, num(summary.area), num(summary.total),
               f"另 {len(summary.skipped)} 单算不出" if summary.skipped else ""])
    for c in ws[ws.max_row]:
        c.font = bold
    for row in ws.iter_rows(min_row=3, max_row=ws.max_row):
        row[5].number_format = "0.0000"
        row[6].number_format = "#,##0.00"
    for col, width in zip("ABCDEFGH", (16, 28, 12, 26, 10, 12, 14, 30)):
        ws.column_dimensions[col].width = width

    wp = wb.create_sheet("按产品")
    wp.append(list(PRODUCT_HEAD))
    for c in wp[1]:
        c.font = bold
    for p in summary.products:
        wp.append([p["product"], num(rebate_form._num(p["contract_price"])) if p["contract_price"] else None,   # noqa: SLF001
                   num(rebate_form._num(p["rebate_price"])) if p["rebate_price"] else None,                     # noqa: SLF001
                   num(p["qty"]), num(p["area"]), num(p["total"]), "、".join(n or "未提供" for n in p["orders"])])
    for row in wp.iter_rows(min_row=2, max_row=wp.max_row):
        row[4].number_format = "0.0000"
        row[5].number_format = "#,##0.00"
    for col, width in zip("ABCDEFG", (40, 10, 10, 10, 12, 14, 30)):
        wp.column_dimensions[col].width = width

    wd = wb.create_sheet("明细")
    wd.append(list(DETAIL_HEAD))
    for c in wd[1]:
        c.font = bold
    for o in summary.orders:
        for r in o.rows:
            wd.append([o.order_no or "未提供", o.project, r.product, num(rebate_form._num(r.height)),           # noqa: SLF001
                       num(rebate_form._num(r.width)), num(rebate_form._num(r.qty)),                            # noqa: SLF001
                       num(rebate_form.area(r, o.min_area)), num(rebate_form._num(r.contract_price)),           # noqa: SLF001
                       num(rebate_form._num(r.rebate_price)), num(rebate_form.rebate_total(r, o.min_area))])    # noqa: SLF001
    for row in wd.iter_rows(min_row=2, max_row=wd.max_row):
        row[6].number_format = "0.0000"
        row[9].number_format = "#,##0.00"
    for col, width in zip("ABCDEFGHIJ", (16, 24, 40, 9, 9, 7, 11, 10, 10, 12)):
        wd.column_dimensions[col].width = width
    for sheet in (ws, wp, wd):
        sheet.sheet_view.zoomScale = 100
        for row in sheet.iter_rows():
            for c in row:
                c.alignment = Alignment(vertical="center")
    wb.save(str(path))
    return path


def export(summary: Summary) -> Path:
    """汇总表落 `<data_root>/exports/`（撞名接「_2」，不登记进库），回路径。"""
    from bll import clock
    from bll.exports import export_root, fresh_path

    name = f"{_safe(summary.customer or '几单')}返利汇总_{clock.today_str().replace('-', '')}.xlsx"
    path = fresh_path(export_root() / name)
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_xlsx(summary, path)
