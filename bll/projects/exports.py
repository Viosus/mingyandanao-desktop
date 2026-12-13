"""项目文件夹出的几份表（2026-12-13）：月份对账单、供货明细表、结算审定单草稿、新增规格价格确认书草案。

- **版式是程序自己的**（openpyxl 直接写值）：随包的对账单渲染器会按最低计费面积重算面积，跟项目台账算出来的对不上
  ——同一个项目两张表两个数最糟。数一律取 `ledger` 算好的那一份，表上金额到分。
- 落 `<data_root>/exports/`（`bll/exports.export_root`，同名接「_2」），**不登记进库**：表上是这一份合同的单价与金额，
  登记成没挂单的文件全公司都列得出（同 `bll/pricing/wl_draft` 那条，2026-12-12 复核）。交进对话或在项目页上打开。
- 缺的格子写「未提供」，算不出的金额空着（铁律 3），不补数。
- 新增规格价格确认书草案：单价只填人给的，没给空着；数量是这几批里这个规格的面积合计（照台账价格书的样子，写的是暂定数量）。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from bll.projects import ledger as lg
from bll.projects.pricing import money

MISSING = "未提供"


def _supplier(view) -> str:
    from bll import company

    name = company.value_of("name")
    if not name and view.ledger is not None:
        name = str((view.ledger.draft_head or {}).get("party_b") or "")
    return name or MISSING


def _num(d: Decimal | None, places: int = 2):
    if d is None:
        return None
    q = Decimal(1).scaleb(-places)
    return float(d.quantize(q))


def _out_path(view, what: str) -> Path:
    from bll import clock, exports

    safe = "".join(ch for ch in view.project.name if ch not in '\\/:*?"<>|').strip() or view.project.key
    return exports.fresh_path(exports.export_root() / f"{safe}_{what}_{clock.stamp()}.xlsx")


def _sheet(title: str):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    return wb, ws


def _header(ws, cols: list[str], widths: list[int]) -> None:
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    ws.append(cols)
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _extras_amount(ln) -> Decimal | None:
    if any(x.amount is None for x in ln.extras):
        return None
    return sum((x.amount for x in ln.extras), Decimal(0))


def statement_xlsx(view, month: str, out_path: Path | None = None) -> tuple[Path, lg.Statement]:
    """月份对账单（这个月发出去的、收钱那几批的每一行）。"""
    st = lg.statement(view, month)
    p = view.project
    wb, ws = _sheet("月份对账单")
    ws.append(["项目", p.project_name or p.name, "需方", p.customer or MISSING])
    ws.append(["供货单位", _supplier(view), "结算月", month])
    ws.append([])
    cols = ["序号", "发货日期", "提料单编号", "玻璃编号", "规格", "玻璃配置", "宽", "高", "数量（块）", "面积（㎡）",
            "单价（元/㎡）", "金额（元）", "附加计费（元）", "小计（元）", "单价出处"]
    _header(ws, cols, [6, 11, 16, 14, 18, 30, 8, 8, 9, 11, 11, 12, 12, 12, 22])
    for i, r in enumerate(st.rows, 1):
        ln = r.line
        ws.append([i, r.delivered_on.isoformat(), ln.takeoff_no, ln.glass_no, ln.spec or MISSING, ln.config,
                   ln.width, ln.height, ln.pieces, _num(ln.area, 4), _num(ln.unit_price), _num(ln.amount),
                   _num(_extras_amount(ln)), _num(ln.total), ln.version or MISSING])
    total = st.amount
    ws.append(["合计", "", "", "", "", "", "", "", sum(r.line.pieces or 0 for r in st.rows), _num(st.area, 4),
               "", "", "", _num(total)])
    if total is None:
        ws.append(["有几行算不出金额，合计空着。"])
    for s in st.skipped:
        ws.append([s])
    out = out_path or _out_path(view, f"{month}月份对账单")
    wb.save(out)
    return out, st


def supply_detail_xlsx(view, months: list[str] | None = None, out_path: Path | None = None) -> tuple[Path, int]:
    """供货明细表（结算要附的那一份）：发出去的每一行；`months` 给了只列那几个月。回 (路径, 行数)。"""
    p = view.project
    wb, ws = _sheet("供货明细表")
    ws.append(["项目", p.project_name or p.name, "需方", p.customer or MISSING, "供货单位", _supplier(view)])
    ws.append([])
    cols = ["序号", "发货日期", "提料单编号", "应用部位", "玻璃编号", "规格", "宽", "高", "数量（块）", "面积（㎡）",
            "单价（元/㎡）", "金额（元）", "附加计费（元）", "发运地", "收不收"]
    _header(ws, cols, [6, 11, 16, 18, 14, 18, 8, 8, 9, 11, 11, 12, 12, 8, 8])
    n = 0
    for b in view.batches:
        app = {t.no: t.application for t in b.batch.takeoffs}
        for d, ln in lg.delivered(b):
            if d is None or (months and d.strftime("%Y-%m") not in months):
                continue
            n += 1
            ws.append([n, d.isoformat(), ln.takeoff_no, app.get(ln.takeoff_no, ""), ln.glass_no, ln.spec or MISSING,
                       ln.width, ln.height, ln.pieces, _num(ln.area, 4),
                       _num(ln.unit_price) if b.charge == "收" else None,
                       _num(ln.amount) if b.charge == "收" else None,
                       _num(_extras_amount(ln)) if b.charge == "收" else None, ln.dispatch, b.charge])
    out = out_path or _out_path(view, "供货明细表")
    wb.save(out)
    return out, n


def settlement_xlsx(view, until: date | None = None, out_path: Path | None = None) -> tuple[Path, list, list]:
    """结算审定单草稿（照合同附件里那张的格子）：按（规格, 单价, 版次）与附加计费归。"""
    rows, notes = lg.settlement(view, until)
    p = view.project
    tax = p.tax_rate
    wb, ws = _sheet("材料结算审定单（草稿）")
    ws.append(["项目名称", p.project_name or p.name, "供货单位名称", _supplier(view),
               "截止日期", until.isoformat() if until else MISSING])
    ws.append([])
    cols = ["序号", "材料名称", "规格型号", "单位", "实收数量", "单价", "金额（含税）", "金额（不含税）", "税金", "税率", "备注"]
    _header(ws, cols, [6, 20, 30, 6, 12, 10, 14, 14, 12, 8, 24])
    total = Decimal(0)
    total_ok = True
    for i, r in enumerate(rows, 1):
        ex, t = r.split(tax)
        ws.append([i, r.name, r.name if r.unit == "㎡" else "", r.unit, _num(r.qty, 4), _num(r.unit_price),
                   _num(money(r.amount)), _num(ex), _num(t), f"{tax}%" if tax is not None else MISSING,
                   r.version])
        if r.amount is None:
            total_ok = False
        else:
            total += r.amount
    ws.append(["合计", "", "", "", "", "", _num(money(total)) if total_ok else None])
    for s in notes:
        ws.append([s])
    out = out_path or _out_path(view, "结算审定单草稿")
    wb.save(out)
    return out, rows, notes


def new_spec_draft_xlsx(view, picks: list[lg.NewSpec], prices: dict[str, Decimal] | None = None,
                        out_path: Path | None = None) -> Path:
    """新增规格的价格确认书草案：每个新规格一行，单价只填人给的（`prices` 按结构一串或原样写法认），没给空着。"""
    from bll.pricing.price_adjust import draft_header

    head = draft_header(view.ledger) if view.ledger is not None else {}
    prices = prices or {}
    wb, ws = _sheet("价格确认书（新增规格，草案）")
    ws.append(["甲方", head.get("party_a") or view.project.customer or MISSING,
               "合同编号", head.get("contract_no") or view.project.contract_no or MISSING])
    ws.append(["乙方", head.get("party_b") or _supplier(view), "项目", head.get("project") or view.project.project_name
               or view.project.name])
    ws.append([])
    cols = ["物资名称", "规格型号", "计量单位", "暂定数量", "合同含税单价", "新增单价（元/㎡）", "备注"]
    _header(ws, cols, [34, 22, 8, 12, 12, 16, 40])
    for ns in picks:
        price = prices.get(ns.said, prices.get(ns.config))
        ws.append([ns.config, ns.said, "㎡", _num(ns.area, 2), "新增", _num(price) if price is not None else None,
                   "见：" + "、".join(ns.batches[:6])])
    ws.append([])
    ws.append(["甲方（确认签字或盖章）：", "", "", "乙方（确认签字、盖章）："])
    ws.append(["确认时间：", "", "", "确认时间："])
    out = out_path or _out_path(view, "新增规格价格确认书草案")
    wb.save(out)
    return out
