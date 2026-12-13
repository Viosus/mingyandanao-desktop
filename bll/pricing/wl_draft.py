"""《价格确认书（草案）》生成（中融 zr 联动调价，2026-12-10）。

从 tools/check_wl_price.py 迁进来（2026-12-10 补：bll 才是程序代码，`test_config_templates_all_read`
闸门只扫 activity/bll/ui；草案生成也要给明言AI 工具 `wl_price_draft` 用，两份入口一份实现）。

口径（价格书 3 版式，真样《五局-未来城价格确认书》逐格核对）：
- 抬头六格从台账 draft_head 取（`price_adjust.draft_header`，读法只此一份）；
- 表体 11 行原合同规格：原合同价 / 价差(B-A) / 厚度 / 调差 / 新单价，全数字无公式；
- 备注句自动接两种：触发调价 = 公式版原句；未触发 = 「由于本次调价原片浮动未超过5%，故价格调回原合同价格」；
- 全确定性、零联网；**价格数字需人工在卓创资讯网核对确认后生效**（文件头与返回句都写）。
"""

from __future__ import annotations

from datetime import date as _date
from datetime import datetime as _datetime
from decimal import Decimal
from pathlib import Path

from bll.pricing.price_adjust import WlAdjustLedger, adjust_unit_price, draft_header, price_for
from bll.quote_core.num import D


def zh_date(d) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def _int_said(v: Decimal) -> str:
    if v == v.to_integral_value():
        return str(int(v))
    text = format(v.quantize(Decimal("0.01")), "f").rstrip("0").rstrip(".")
    return text


def pct_said(pct: Decimal) -> str:
    v = (pct * 100).quantize(Decimal("0.01"))
    text = format(v, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text + "%"


def as_date(value):
    if isinstance(value, _datetime):
        return value.date()
    if isinstance(value, _date):
        return value
    if isinstance(value, str):
        try:
            return _date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _params_for(ledger: WlAdjustLedger, order_date):
    """按台账到下单日期为止最新公式版的参数（没有公式版就用台账顶层缺省）。"""
    d = as_date(order_date)
    if d is None:
        raise ValueError(f"订单日期读不出：{order_date}，要 YYYY-MM-DD。")
    for v in reversed(ledger.versions):
        if v.effective <= d and v.formula is not None:
            return v.formula
    return ledger.defaults


def new_price_rows(ledger: WlAdjustLedger, b_per_crate, order_date):
    """按新 B 算全部原合同规格：(触发与否, 涨跌幅, B 元/吨, 行清单)。行：key/name/spec/note/原合同价/现单价/厚度/价差/调差/新单价。"""
    b = D(b_per_crate)
    if b is None:
        raise ValueError(f"B 读不出：{b_per_crate}，要元/重箱的数。")
    b_per_ton = b * 20
    f = _params_for(ledger, order_date)
    a = f.a_price_per_ton
    if a == 0:
        raise ValueError("台账基准 A（a_price_per_ton）是 0，算不出涨跌。")
    pct = (b_per_ton - a) / a
    triggered = abs(pct) > f.threshold_pct / 100
    rows = []
    for s in ledger.base_specs:
        current = price_for(ledger, order_date, s.key)
        try:
            new, delta, hit = adjust_unit_price(
                s.price, s.thickness_mm, b_per_ton, a, f.threshold_pct,
                kg_per_m2_per_ton=f.kg_per_m2_per_ton, cut_rate=f.cut_rate)
        except ValueError as exc:
            raise ValueError(f"规格「{s.key}」算不出新价：{exc}") from exc
        if not hit:
            new, delta = s.price, Decimal(0)
        rows.append({"key": s.key, "name": s.name, "spec": s.spec, "note": s.note,
                     "base": s.price, "current": current.price,
                     "thickness": s.thickness_mm, "diff": b_per_ton - a,
                     "delta": delta, "new": new})
    return triggered, pct, b_per_ton, rows


def note_sentence(order_date, b_per_crate, b_per_ton, triggered: bool) -> str:
    zh = zh_date(as_date(order_date))
    head = ("备注：原合同单价以“卓创咨询网”发布的江门信义浮法普通白玻 5-8mm 出厂价80元/重箱（1600元/吨）核算为基准A，"
            f"以上调整单价是根据{zh}“卓创咨询网”发布的江门信义浮法普通白玻 5-8mm 出厂价"
            f"{_int_said(b_per_crate)}元/重箱（{_int_said(b_per_ton)}元/吨）为基准B调整，")
    mid = "" if triggered else "由于本次调价原片浮动未超过5%，故价格调回原合同价格，"
    tail = f"以上调整单价自{zh}起下单的订单开始执行。"
    return head + mid + tail


def build_draft_xlsx(ledger: WlAdjustLedger, order_date, b_per_crate, out_path,
                     rows=None, triggered=None, b_per_ton=None) -> dict:
    """生成《价格确认书（草案）》xlsx（价格书 3 版式），返回写进去的关键内容（测试重读比对用）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side

    if rows is None or triggered is None or b_per_ton is None:
        triggered, _pct, b_per_ton, rows = new_price_rows(ledger, b_per_crate, order_date)
    head = draft_header(ledger)  # 抬头六格读法只此一份（bll/pricing/price_adjust.py）
    d = as_date(order_date)
    zh = zh_date(d)
    note = note_sentence(order_date, D(b_per_crate), b_per_ton, triggered)

    wb = Workbook()
    ws = wb.active
    ws.title = "价格确认书（草案）"
    thin = Side(style="thin", color="FF000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="center")
    center = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A1:I1")
    ws["A1"] = "价格确认书（草案）"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = center
    ws.merge_cells("A2:D2")
    ws["A2"] = f"甲方：{head['party_a']}"
    ws.merge_cells("E2:I2")
    ws["E2"] = f"合同编号：{head['contract_no']}"
    ws.merge_cells("A3:D3")
    ws["A3"] = f"乙方：{head['party_b']}"
    ws.merge_cells("E3:I3")
    ws["E3"] = f"甲方负责代表：{head['rep_a']}"
    ws.merge_cells("A4:D4")
    ws["A4"] = f"项目：{head['project']}"
    ws.merge_cells("E4:I4")
    ws["E4"] = f"乙方负责代表：{head['rep_b']}"

    heads = [("A", "物资名称"), ("B", "规格型号"), ("C", "计量单位"), ("D", "原合同含税单价"),
             ("E", "调价计算"), ("H", "调整单价\n（元/㎡）"), ("I", "备注")]
    for col, text in heads:
        ws[f"{col}5"] = text
        ws[f"{col}5"].alignment = wrap
        ws[f"{col}5"].font = Font(bold=True)
    ws["E6"], ws["F6"], ws["G6"] = "原片价差（B-A）", "玻璃厚度", "调差"
    for cell in ("E6", "F6", "G6"):
        ws[cell].alignment = wrap
    for rng in ("A5:A6", "B5:B6", "C5:C6", "D5:D6", "E5:G5", "H5:H6", "I5:I6"):
        ws.merge_cells(rng)

    start = 7
    for i, row in enumerate(rows):
        r = start + i
        vals = [row["name"], row["spec"], "㎡", float(row["base"]), float(row["diff"]),
                float(row["thickness"]), float(row["delta"]), float(row["new"]), row["note"]]
        for j, v in enumerate(vals):
            cell = ws.cell(row=r, column=j + 1, value=v)
            cell.border = border
            cell.alignment = wrap if j in (0, 1, 8) else center
        ws.cell(row=r, column=4).number_format = "0.00"
        ws.cell(row=r, column=7).number_format = "0.0000"
        ws.cell(row=r, column=8).number_format = "0.00"
    last = start + len(rows) - 1
    for col in "ABCDEFGHI":
        ws[f"{col}5"].border = border
        ws[f"{col}6"].border = border

    note_row = last + 2
    ws.merge_cells(f"A{note_row}:I{note_row}")
    note_cell = ws[f"A{note_row}"]
    note_cell.value = note
    note_cell.alignment = wrap
    note_cell.font = Font(size=9)
    ws.row_dimensions[note_row].height = 78

    sign_row = note_row + 2
    ws.merge_cells(f"A{sign_row}:B{sign_row}")
    ws[f"A{sign_row}"] = "甲方（确认签字或盖章）："
    ws[f"G{sign_row}"] = "乙方（确认签字、盖章）："
    ws[f"A{sign_row + 1}"] = f"确认时间：{zh}"
    ws[f"G{sign_row + 1}"] = f"确认时间：{zh}"

    for col, width in (("A", 52), ("B", 46), ("C", 8), ("D", 14), ("E", 14),
                       ("F", 10), ("G", 14), ("H", 14), ("I", 38)):
        ws.column_dimensions[col].width = width

    out = Path(out_path)
    wb.save(out)
    return {"title": "价格确认书（草案）", "path": str(out), "note": note,
            "rows": [{"key": r["key"], "base": float(r["base"]), "diff": float(r["diff"]),
                      "thickness": float(r["thickness"]), "delta": float(r["delta"]),
                      "new": float(r["new"])} for r in rows]}


def draft_xlsx_to_exports(ledger: WlAdjustLedger, order_date, b_per_crate,
                          *, triggered=None, pct=None, b_per_ton=None, rows=None) -> Path:
    """生成草案到 `<data_root>/exports/`（导出目录真值源 bll/exports.export_root，只此一处）。"""
    from bll.exports import export_root

    if rows is None or triggered is None or b_per_ton is None:
        triggered, pct, b_per_ton, rows = new_price_rows(ledger, b_per_crate, order_date)
    out_dir = export_root()
    d = as_date(order_date)
    path = out_dir / f"价格确认书草案_{d.isoformat() if d else order_date}.xlsx"
    build_draft_xlsx(ledger, order_date, b_per_crate, path,
                     rows=rows, triggered=triggered, b_per_ton=b_per_ton)
    return path
