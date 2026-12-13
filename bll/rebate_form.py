"""订单文件夹「返利明细」页签那张返利审批表：带出什么、人改了存哪儿、几格怎么算（2026-12-07 用户第 6 条）。

由来
----
用户 2026-12-07：「在云文件夹的已制合同旁边加一个『返利明细』页签，里面是返利审批表（docs 里有空白的和填好的），可编辑、
可下载、可打印」。空白原版只有一张表：客户名称、项目名称；产品名称 | 高度 | 宽度 | 数量 | 结算面积 | 合同单价 | 返利单价 | 返利总计；
合计；销售总监 / 副总经理 / 总经理三行审批意见与签字。厂里填好的那两份：产品名称同一种的几行竖着并成一格，
结算面积 = 高 × 宽 ÷ 1000000（留 4 位）× 数量，返利总计 = 结算面积 × 返利单价。

带出什么（`build`，零模型）
--------------------------
- 人改过（存过）的：照存着的那一份摆（`form_drafts(form_key="rebate-form", order_id)`，整张存）——「照合同重新带出」才扔掉它；
- 没改过的：照这一单最新的那一份「已制合同」（`customer_overview.final_contract_rows`，读法 `contract_diff.read_contract`，
  同录进 ERP 那一份）带出客户、项目、逐片产品高宽数量、合同单价；没有已制合同、或读不出逐片的，照这一单库里的明细与价
  （`exports_order.collect_order_sheet`，同「按库里这一单出订单」）；
- 返利单价：录进 ERP 时新建销售合同那一窗里人填过的「返利平方单价」（录完记在待录入单 `erp.rebates`，按产品名称与单价对上）照带；
  别的空着人填，**不编数**（铁律 3）。

几格怎么算（`area` / `rebate_total`，纯函数）
-------------------------------------------
结算面积 = round(高 × 宽 ÷ 1000000, 4)，不足本厂最低计费面积（本厂资料 `statement.min_area_m2`，同对账单与合同）的按它计，再 × 数量；
返利总计 = 结算面积 × 返利单价，**不取整**（厂里那两份就是 E×G 的原值、显示两位：406.782 摆成 406.78，合计加原值）。
缺一样就空着（不当 0）。下载出去的 Excel 里这两列与合计写公式（`exports_rebate_xls`）。

带价单据：合同单价、返利单价都是价，没有看价权限一律不给看（`price_ok`，判不出按没有；页签藏起来、`build` 一行不读）。
取件（已制合同只在云上时）在 `build` 里，调用方放后台。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

#: 存人改过的那一张
FORM_KEY = "rebate-form"
TAB_NAME = "返利明细"
COLUMNS = ("产品名称", "高度", "宽度", "数量", "结算面积", "合同单价", "返利单价", "返利总计")
#: 人能改的几列（结算面积、返利总计是算出来的）
EDITABLE = ("product", "height", "width", "qty", "contract_price", "rebate_price")
APPROVALS = ("销售总监审批意见：", "副总经理审批意见：", "总经理审批意见：")
SIGN = "签字："
DOWNLOAD_LABEL = "下载"
PRINT_LABEL = "打印"
REBUILD_LABEL = "照合同重新带出"
ADD_ROW_LABEL = "加一行"
DROP_ROW_LABEL = "删掉选中的行"
#: 数据那一格（带出的来历）
FROM_FINAL = "取自已制合同「{name}」"
FROM_ORDER = "取自这一单的明细"
FROM_EDITED = "改过的那一张"
NOTHING = "这一单没有已制合同，也没有明细。"
SAVED = "已存。"
REBUILT = "已照合同重新带出。"
NO_PRICE_SAID = "当前账号没有查看价格的权限，看不了返利审批表。"
NO_ROWS_PICKED = "没有选中行。"
DOWNLOAD_TITLE = "下载返利审批表"


def price_ok() -> bool:
    """这个账号看不看得了这张表（带价）：有看价权限才行；判不出按没有（同 `exports_contract.require_price_permission`）。"""
    try:
        from bll.auth.service import can_see_price

        return bool(can_see_price())
    except Exception:  # noqa: BLE001 - 判不出权限一律按没有权限
        return False


@dataclass
class Row:
    product: str = ""
    height: str = ""
    width: str = ""
    qty: str = ""
    contract_price: str = ""
    rebate_price: str = ""

    def to_json(self) -> dict:
        return {k: getattr(self, k) for k in EDITABLE}

    @classmethod
    def of(cls, data) -> Row:
        data = data if isinstance(data, dict) else {}
        return cls(**{k: _text(data.get(k)) for k in EDITABLE})


@dataclass
class Rebate:
    order_id: int
    customer: str = ""
    project: str = ""
    rows: list = field(default_factory=list)
    source: str = ""
    edited: bool = False
    min_area: float | None = None
    said: str = ""

    def to_json(self) -> dict:
        return {"customer": self.customer, "project": self.project, "rows": [r.to_json() for r in self.rows]}


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        from bll.numfmt import fmt_num

        return fmt_num(value)
    return str(value).strip()


def _num(text) -> Decimal | None:
    s = str(text or "").strip().replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except ArithmeticError:
        return None


def _q(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def area(row: Row, min_area: float | None = None) -> Decimal | None:
    """结算面积：round(高 × 宽 ÷ 1e6, 4)，不足最低计费面积的按它计，× 数量。缺一样回 None。"""
    h, w, n = _num(row.height), _num(row.width), _num(row.qty)
    if h is None or w is None or n is None or h <= 0 or w <= 0 or n <= 0:
        return None
    one = _q(h * w / Decimal(1000000), "0.0001")
    if min_area:
        one = max(one, Decimal(str(min_area)))
    return _q(one * n, "0.0001")


def rebate_total(row: Row, min_area: float | None = None) -> Decimal | None:
    """返利总计 = 结算面积 × 返利单价（不取整，见文件头）。缺一样回 None。"""
    a, p = area(row, min_area), _num(row.rebate_price)
    if a is None or p is None:
        return None
    return a * p


def totals(rebate: Rebate) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """合计：数量、结算面积、返利总计。有一行缺那一样，那一列的合计就空着（同明细小计）。"""
    rows = [r for r in rebate.rows if any(getattr(r, k) for k in EDITABLE)]
    if not rows:
        return None, None, None
    qty = [_num(r.qty) for r in rows]
    areas = [area(r, rebate.min_area) for r in rows]
    tots = [rebate_total(r, rebate.min_area) for r in rows]
    s = (lambda xs: None if any(x is None for x in xs) else sum(xs, Decimal(0)))
    return s(qty), s(areas), s(tots)


def totals_line(rebate: Rebate) -> str:
    """表下面那一行合计（数据；电脑版与网页版同一句）：「合计：数量 N，结算面积 X，返利总计 Y」，缺的写「未提供」。没有行是空串。"""
    if not [r for r in rebate.rows if any(getattr(r, k) for k in EDITABLE)]:
        return ""
    qty, area_sum, total = totals(rebate)
    return (f"合计：数量 {fmt(qty) or '未提供'}，结算面积 {fmt(area_sum, 4) or '未提供'}，"
            f"返利总计 {fmt(total, 2) or '未提供'}")


def fmt(value: Decimal | None, places: int | None = None) -> str:
    """摆出来的字：`places` 给了照它留几位（钱两位、面积四位，同下载那一份的显示格式），没给照数本身。"""
    if value is None:
        return ""
    if places is not None:
        return f"{_q(Decimal(value), '1.' + '0' * int(places) if places else '1'):,}"
    from bll.numfmt import fmt_num

    return fmt_num(float(value))


def _min_area() -> float | None:
    try:
        from bll.company import statement_min_area

        got = statement_min_area()
    except Exception:  # noqa: BLE001 - 本厂资料读不出不拦这张表，按实际面积算
        return None
    return float(got) if got else None


# ---------------------------------------------------------------- 带出

def load_edited(conn, order_id: int) -> dict | None:
    from bll.forms import load_draft

    got, _at = load_draft(conn, FORM_KEY, order_id=int(order_id))
    return got if isinstance(got, dict) and isinstance(got.get("rows"), list) else None


def save(conn, order_id: int, rebate: Rebate) -> str:
    """存人改过的那一张（整张）。之后进这个页签就照它摆，「照合同重新带出」才扔掉。"""
    from bll.forms import save_draft

    if not price_ok():
        return NO_PRICE_SAID
    save_draft(conn, FORM_KEY, rebate.to_json(), order_id=int(order_id),
               title=" ".join(x for x in (rebate.customer, rebate.project) if x) or TAB_NAME)
    return SAVED


def forget(conn, order_id: int) -> str:
    """「照合同重新带出」：扔掉人改过的那一张。"""
    conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (FORM_KEY, int(order_id)))
    conn.commit()
    return REBUILT


def _erp_rebates(conn, order_id: int) -> list[dict]:
    """录进 ERP 时新建销售合同那一窗里人填过的返利平方单价（`erp.rebates`：[{product, price, rebate}]）。
    这个文件夹里几份已制合同各录过一次的（2026-12-12，`erp_entry` 一份一行）几份的并在一起（对不上的由 `_fill_rebates` 不填）。"""
    try:
        from bll import erp_entry

        rows = erp_entry.entries(conn, order_id)
    except Exception:  # noqa: BLE001 - 读不出就当没填过
        return []
    out: list[dict] = []
    for values in rows:
        got = values.get("erp") if isinstance(values, dict) else None
        given = got.get("rebates") if isinstance(got, dict) else None
        out += [r for r in given or () if isinstance(r, dict) and _text(r.get("rebate"))]
    return out


def _fill_rebates(rows: list[Row], given: list[dict]) -> None:
    """按产品名称（与单价）对上 ERP 那一窗里填过的返利平方单价；对上几个不一样的不填（不猜）。"""
    if not given:
        return
    for row in rows:
        if row.rebate_price:
            continue
        hits = {_text(g.get("rebate")) for g in given
                if _text(g.get("product")) == row.product
                and (_num(g.get("price")) is None or _num(row.contract_price) is None
                     or _num(g.get("price")) == _num(row.contract_price))}
        if len(hits) == 1:
            row.rebate_price = hits.pop()


def _from_final(conn, order_id: int, should_stop=None) -> tuple[list[Row], str, str, str] | None:
    from bll.rules.contract_diff import read_contract
    from bll.store import blobs
    from bll.store.customer_overview import final_contract_rows

    finals = final_contract_rows(conn, int(order_id))
    for f in finals:
        path, _note = blobs.materialize(conn, {"id": f["id"]})
        if not path or not Path(str(path)).is_file():
            continue
        doc = read_contract(str(path), f["file_name"])
        if not doc.ok or not doc.pieces:
            continue
        rows = [Row(product=_text(p.product), height=_text(p.height), width=_text(p.width), qty=_text(p.qty),
                    contract_price=_text(p.unit_price)) for p in doc.pieces]
        head = doc.head or {}
        return rows, _text(head.get("customer")), _text(head.get("project_name")), FROM_FINAL.format(name=f["file_name"])
    return None


def _from_order(conn, order_id: int) -> tuple[list[Row], str, str, str] | None:
    from bll import exports_order

    try:
        data, _missing = exports_order.collect_order_sheet(conn, int(order_id))
    except (ValueError, OSError):
        return None
    rows = []
    for it in (data or {}).get("items") or ():
        if not isinstance(it, dict):
            continue
        rows.append(Row(product=_text(it.get("product_config")), height=_text(it.get("height_mm")),
                        width=_text(it.get("width_mm")), qty=_text(it.get("qty")),
                        contract_price=_text(it.get("unit_price"))))
    rows = [r for r in rows if r.height or r.width or r.product]
    if not rows:
        return None
    order = conn.execute("SELECT customer, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    customer = _text(order["customer"]) if order is not None else ""
    project = _text(order["project_name"]) if order is not None else ""
    return rows, customer, project, FROM_ORDER


def build(conn, order_id: int, *, should_stop=None) -> Rebate:
    """这一单那张返利审批表。人改过的照存着的；没改过的照已制合同（只在云上的先取回）、再照库里的明细带出。
    没有看价权限一行不读（`said` 说原因）。"""
    out = Rebate(order_id=int(order_id), min_area=_min_area())
    if not price_ok():
        out.said = NO_PRICE_SAID
        return out
    stored = load_edited(conn, order_id)
    if stored is not None:
        out.customer, out.project = _text(stored.get("customer")), _text(stored.get("project"))
        out.rows = [Row.of(r) for r in stored.get("rows") or ()]
        out.source, out.edited = FROM_EDITED, True
        return out
    got = _from_final(conn, order_id, should_stop) or _from_order(conn, order_id)
    if got is None:
        order = conn.execute("SELECT customer, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
        if order is not None:
            out.customer, out.project = _text(order["customer"]), _text(order["project_name"])
        out.said = NOTHING
        return out
    rows, customer, project, source = got
    if not customer or not project:
        order = conn.execute("SELECT customer, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
        if order is not None:
            customer = customer or _text(order["customer"])
            project = project or _text(order["project_name"])
    _fill_rebates(rows, _erp_rebates(conn, order_id))
    out.customer, out.project, out.rows, out.source = customer, project, rows, source
    return out


def from_json(order_id: int, data: dict, *, min_area: float | None = None) -> Rebate:
    """界面交回来的那一张（人改过的格子都在里面）。"""
    data = data if isinstance(data, dict) else {}
    return Rebate(order_id=int(order_id), customer=_text(data.get("customer")), project=_text(data.get("project")),
                  rows=[Row.of(r) for r in data.get("rows") or ()], source=FROM_EDITED, edited=True,
                  min_area=_min_area() if min_area is None else min_area)


def groups(rows: list[Row]) -> list[tuple[int, int]]:
    """产品名称一样、挨着的几行并成一格：[(第一行下标, 几行)]（同厂里那两份）。名称空着的不并。"""
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(rows):
        j = i + 1
        while j < len(rows) and rows[i].product and rows[j].product == rows[i].product:
            j += 1
        out.append((i, j - i))
        i = j
    return out


def printable_html(rebate: Rebate) -> str:
    """打印那一份（`QTextDocument` 摆的 HTML）：同下载那一张的样子——标题、客户、项目、八列的表（产品名称并格）、合计、
    三行审批意见。字一律转义。"""
    from html import escape

    def cell(text, attrs: str = "") -> str:
        return f"<td{attrs}>{escape(str(text or ''))}</td>"

    qty, area_sum, total = totals(rebate)
    lines = ["<html><body style='font-family: SimSun, \"宋体\"; font-size: 10pt;'>",
             f"<h2 align='center'>{escape('返利审批表')}</h2>",
             "<table border='1' cellspacing='0' cellpadding='4' width='100%' style='border-collapse: collapse;'>",
             f"<tr>{cell('客户名称：')}{cell(rebate.customer, ' colspan=7')}</tr>",
             f"<tr>{cell('项目名称：')}{cell(rebate.project, ' colspan=7')}</tr>",
             "<tr>" + "".join(f"<th>{escape(c)}</th>" for c in COLUMNS) + "</tr>"]
    spans = {start: n for start, n in groups(rebate.rows)}
    covered = set()
    for start, n in spans.items():
        covered.update(range(start + 1, start + n))
    for i, row in enumerate(rebate.rows):
        tds = []
        if i not in covered:
            tds.append(cell(row.product, f" rowspan={spans.get(i, 1)}" if spans.get(i, 1) > 1 else ""))
        tds += [cell(row.height, " align='right'"), cell(row.width, " align='right'"), cell(row.qty, " align='right'"),
                cell(fmt(area(row, rebate.min_area), 4), " align='right'"),
                cell(fmt(_num(row.contract_price), 2) or row.contract_price, " align='right'"),
                cell(fmt(_num(row.rebate_price), 2) or row.rebate_price, " align='right'"),
                cell(fmt(rebate_total(row, rebate.min_area), 2), " align='right'")]
        lines.append("<tr>" + "".join(tds) + "</tr>")
    lines.append(f"<tr>{cell('合计')}{cell('')}{cell('')}{cell(fmt(qty), ' align=right')}"
                 f"{cell(fmt(area_sum, 4), ' align=right')}{cell('')}{cell('')}{cell(fmt(total, 2), ' align=right')}</tr>")
    for label in APPROVALS:
        lines.append(f"<tr>{cell(label)}{cell(' ' * 15 + SIGN, ' colspan=7')}</tr>")
    lines.append("</table></body></html>")
    return "".join(lines)
