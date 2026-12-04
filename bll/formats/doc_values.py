"""出单格式的值：一份公司模板上每一格填什么，口径照原有那几个渲染器（2026-12-03，单据格式自助管理一期）。

通用填写器（`bll/exports_template.py`）不另算一遍钱与字：照这一份格式「照哪种单据填」（`base`）调原渲染器那几个现成的函数——
- 加工承揽合同：`exports_contract_xls.build_values` / `money_with_default`（定金缺省、余款 = 合计 − 定金）；
- 订单：`exports_order_xls.build_values` / `money`（没写定金时应付余额印合计）；
- 对账单：逐片按本厂的最低计费面积算面积与金额（`exports_statement_xls.piece_area`，与它的公式同一个口径）、`statement_totals`、
  结语 `summary_text`、供方 = 本厂名称；
- 别的（订货明细、外协单、报价单、不照哪一种）：模型交回的字照原样、订单号取这一单的号。
表体的行一律 `exports_piece_sheet.build_body_rows` / `build_summary_rows`（同一份数据、同一种行）。

**一处判据**：原渲染器怎么算，这里就怎么调它；改钱的口径改原渲染器那一处，两条路一起变。纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll import exports_piece_sheet as sheet


@dataclass
class Computed:
    fields: dict = field(default_factory=dict)
    body: list = field(default_factory=list)
    summary: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def _num(value):
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def _passthrough(values: dict) -> dict:
    return {k: sheet.text_of(v) for k, v in (values or {}).items() if sheet.text_of(v)}


def _totals_from_data(data: dict) -> dict:
    return {"qty": sheet.num_cell(data.get("total_qty")), "area": sheet.num_cell(data.get("total_area")),
            "amount": sheet.num_cell(data.get("total_amount"))}


def summary_rows(data: dict) -> list:
    """按产品汇总那一张表的行：一个产品、一个单价一行（`build_summary_rows` 的组头并进每一行的产品名称），附加计费行接在后面。"""
    out: list = []
    config = ""
    for row in sheet.build_summary_rows(data):
        kind = row.get("kind")
        if kind == "group":
            config = sheet.text_of(row.get("config"))
            continue
        if kind == "extra":
            out.append({"kind": "extra", "product": row.get("glass_no") or "", "unit_price": row.get("price_text") or None,
                        "amount": row.get("amount")})
            continue
        if kind == "piece":
            out.append({"kind": "piece", "product": config, "qty": row.get("qty"), "area": row.get("area"),
                        "unit_price": row.get("unit_price"), "amount": row.get("amount")})
    return out


def _upper(totals: dict) -> None:
    from bll.exports_contract import cn_upper

    amount = totals.get("amount")
    totals["amount_upper"] = cn_upper(amount) if isinstance(amount, (int, float)) else ""


def _contract(data: dict, values: dict, out: Computed) -> None:
    from bll import exports_contract_xls as cx

    requirements, has_req = sheet.build_requirements(data, values)
    if not has_req:
        out.missing.append("加工要求（那一栏空着；下单信息也一项都没填）")
    fields, mode_missing = cx.build_values(data, values, requirements)
    out.missing.extend(mode_missing)
    deposit, balance, said = cx.money_with_default(data, values)
    fields.update(deposit=deposit, balance=balance)
    if said:
        out.notes.append(said)
    out.fields = fields


def _order(data: dict, values: dict, out: Computed) -> None:
    from bll import exports_order_xls as ox

    requirements, has_req = sheet.build_requirements(data, values)
    if requirements and ox._numbered_requirements():  # noqa: SLF001 - 同订单那一张的编号口径
        requirements = sheet.number_requirement_lines(requirements)
    if not has_req:
        out.missing.append("加工要求（那一栏空着；下单信息也一项都没填）")
    fields = {**_passthrough(values), **ox.build_values(data, values, requirements)}
    total, deposit, balance = ox.money(data, values)
    fields.update(deposit=deposit, balance=balance, contract_no=sheet.text_of(data.get("contract_no")))
    out.fields = fields
    if total is not None:
        out.totals["amount"] = total


def _statement(data: dict, values: dict, out: Computed) -> None:
    from bll import company
    from bll import exports_statement_xls as sx
    from bll.exports_contract_xls import money as contract_money

    min_area = sx.min_area_m2()
    body = []
    for row in out.body:
        if row.get("kind") == "piece":
            area = sx.piece_area(row.get("height"), row.get("width"), row.get("qty"), min_area=min_area)
            price = _num(row.get("unit_price"))
            row = {**row, "area": area if area is not None else row.get("area"),
                   "amount": round(area * price, 2) if area is not None and price is not None else row.get("amount")}
        body.append(row)
    out.body = body
    tally = sx.statement_totals(body, min_area=min_area)
    out.totals = {"qty": tally["qty"], "area": tally["area"], "amount": tally["amount"]}
    deposit, _balance = contract_money(data, values)
    if deposit is not None and abs(deposit) < 0.005:
        deposit = None                      # 0 不是「有一笔 0 元的定金」，是「没交过定金」（同对账单那一张）
    balance = None
    if tally["amount"] is not None and deposit is not None:
        balance = round(float(tally["amount"]) - float(deposit), 2)
    if tally["amount"] is None:
        out.missing.append("合计与结语那句话（有行缺尺寸或缺单价，合计不给）")
    out.fields = {**_passthrough(values),
                  "supplier": company.display_name() or sheet.text_of(values.get("supplier"))
                  or sheet.text_of(data.get("supplier")),
                  "customer": sheet.text_of(values.get("customer")) or sheet.text_of(data.get("customer")),
                  "statement_date": sx._statement_date(values, data),  # noqa: SLF001 - 对账日期只此一份
                  "summary": sx.summary_text(tally["amount"], deposit, balance),
                  "deposit": deposit, "balance": balance,
                  "contract_no": sheet.text_of(data.get("contract_no"))}


def _plain(data: dict, values: dict, out: Computed) -> None:
    fields = _passthrough(values)
    fields.setdefault("customer", sheet.text_of(data.get("customer")))
    fields["contract_no"] = sheet.text_of(data.get("contract_no"))
    if "requirements" not in fields:
        requirements, _has = sheet.build_requirements(data, values)
        fields["requirements"] = requirements
    out.fields = fields


def compute(base: str, data: dict, values: dict) -> Computed:
    """这一份格式（照 `base` 那种单据填）上每一格的值。`data` 的形状同 `exports_order.collect_order_sheet`。"""
    data = data or {}
    values = dict(values or {})
    out = Computed(body=sheet.build_body_rows(data), summary=summary_rows(data), totals=_totals_from_data(data))
    if base == "contract":
        _contract(data, values, out)
    elif base == "order":
        _order(data, values, out)
    elif base == "statement":
        _statement(data, values, out)
    else:
        _plain(data, values, out)
    _upper(out.totals)
    if out.totals.get("amount") is None and any(r.get("kind") == "piece" for r in out.body) \
            and base in ("contract", "order"):
        out.missing.append("合计金额（有明细行没有价，合计不给）")
    return out
