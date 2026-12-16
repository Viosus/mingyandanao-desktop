"""接单页「导出订单」的**取数**：把一个单号的明细、价格、加工要求收成文书要的形状。

演变
----
- 2026-09-04 用户第 8 条：订单文书照 docs/8-11兴耀飞.xls 的 Excel 版式出（该版式 2026-09-05 已废）。
- 2026-09-05 用户第 3 条：**出的订单要和大合同（docs/大合同模版.docx）的格式一模一样**——
  Excel 版式的画表代码删掉，文书由 bll/exports_contract.py 按 Word 模板渲染；本模块只管取数，
  两边共用同一份口径。
- 2026-09-05 用户第 2 条：**原信息里不含报价的，导出时先转报价页**——`price_status` 判有没有价，
  `collect_order_sheet` 在料单没单价时回落到最新一版报价（quote_lines 按 material_line_id 对上）。

口径
----
- **缺什么就空着并如实报**（铁律 3）：返回 (数据, 缺项中文列表)。绝不用 0 顶替金额、绝不编日期。
- 明细来源 = 归到这个单号的料单明细（material_lines）；单价优先料单自带的，没有就取最新一版报价里
  算得出的行（算不出的行仍算缺）；产品名称 = 明细里的玻璃配置去重；
  加工要求 = 合同的 requirements_text，没有就用料单表尾备注，再没有就用任务单备注。
- 价格是敏感字段：看价权限由调用方（exports_contract）在落文件前查。
- **有料单、又有一份签过字的合同时，钱以合同原件为准**（2026-09-28 用户「接单页那个也修」）：
  合同的价档 + 附加计费正好加出合同合计（`signed_contract_total`）才算签过字的数；这时合计、
  附加计费行都取合同原件。逐片金额（入库时按面积 × 单价算的）加上附加计费也正好等于合同合计，
  就照印；对不上（冠鲁那单：619914.57 + 2468.25 ≠ 622384.45，差在合同把每档面积先留两位再乘价），
  逐片就**不印金额**、合同那一页照签过字的价档印——自己算的钱不跟签过字的钱摆在同一份文书里打架。
  格式页那条路（`bll/formats/sheet_facts.py`）是同一个口径。
"""

from __future__ import annotations

import re
import sqlite3

from bll import exports as _exports
from bll.config import load_company_config

_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})")

#: 「加得平」允许的差（元）：只容浮点尾差，不容四舍五入的差
_MONEY_EPS = 0.005
#: 逐片面积加起来与合同合计面积之间允许的差（㎡）：合同按价档先留两位再加，少一片玻璃差得远比这多
_AREA_TOL_M2 = 0.1


# ---------------------------------------------------------------- 小工具

def _company_name() -> str:
    try:
        name = str((load_company_config() or {}).get("name") or "").strip()
    except Exception:  # noqa: BLE001
        name = ""
    return "" if (not name or name.startswith("TODO")) else name


def _preparer() -> str:
    try:
        agent = str((load_company_config() or {}).get("default_agent") or "").strip()
    except Exception:  # noqa: BLE001
        agent = ""
    return "" if agent.startswith("TODO") else agent


def zh_date(iso: str, *, blank: str = "    年    月    日") -> str:
    """2026-08-11 → 「2026 年 08 月 11 日」；缺值给空格模板（与手工模板一致）；
    有值但不是 YYYY-MM-DD 的**按原样印出**（不猜、不抹掉，缺项列表里会点名）。"""
    text = str(iso or "").strip()
    if not text:
        return blank
    m = _DATE_RE.match(text)
    if not m:
        return text
    y, mo, d = m.groups()
    return f"{y} 年 {int(mo):02d} 月 {int(d):02d} 日"


def _num(value):
    """数值原样（整数去掉 .0），None 保持 None。"""
    if value is None or value == "":
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    return int(f) if f.is_integer() else f


def safe_part(text: str, limit: int = 30) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in (text or "").strip()).strip(". ")
    return out[:limit]


# ---------------------------------------------------------------- 报价回落

def quote_price_map(conn: sqlite3.Connection, order_id: int) -> dict[int, dict]:
    """最新一版报价里**算得出**的行：material_line_id → {unit_price, amount, area}。
    算不出的行（needs_input）不进来——它们仍是缺项。"""
    head = conn.execute(
        "SELECT id FROM quotes WHERE order_id = ? ORDER BY version DESC LIMIT 1",
        (int(order_id),)).fetchone()
    if head is None:
        return {}
    out: dict[int, dict] = {}
    for r in conn.execute(
            "SELECT material_line_id, charge_area_m2, base_unit_price, amount, needs_input"
            " FROM quote_lines WHERE quote_id = ? AND material_line_id IS NOT NULL", (int(head["id"]),)):
        if r["needs_input"] or r["amount"] is None:
            continue
        area = r["charge_area_m2"]
        amount = float(r["amount"])
        unit = r["base_unit_price"]
        if area:
            # 含加价项时有效单价 = 金额 / 计价面积（合同表按「单价 × 数量 = 总价」核）
            unit = round(amount / float(area), 2)
        out[int(r["material_line_id"])] = {"unit_price": unit, "amount": amount, "area": area}
    return out


def price_status(conn: sqlite3.Connection, order_id: int) -> dict:
    """这一单有没有价：{"lines": 明细行数, "unpriced": 料单里没单价的行数,
    "quote_covers": 报价能补上的行数, "missing": 补完仍没价的行数, "has_quote": 有没有报价版本,
    "contract_rows": 没有料单时合同价档能出的产品表行数, "contract_unpriced": 其中没金额的行数}。

    `contract_rows` 是 2026-09-06 加的：没有料单但有合同时，合同里那张价表就是产品表
    （见 contract_price_items），界面据此放行，不再一律拦成「还没有料单明细」。
    """
    rows = conn.execute(
        "SELECT l.id, l.unit_price, l.amount FROM material_lines l"
        " JOIN material_lists ml ON ml.id = l.material_list_id WHERE ml.order_id = ?",
        (int(order_id),)).fetchall()
    quote = quote_price_map(conn, order_id)
    has_quote = conn.execute("SELECT 1 FROM quotes WHERE order_id = ? LIMIT 1",
                             (int(order_id),)).fetchone() is not None
    unpriced = [r for r in rows if r["unit_price"] is None and r["amount"] is None]
    covered = [r for r in unpriced if int(r["id"]) in quote]
    contract_items = contract_price_items(conn, order_id)[0] if not rows else []
    return {"lines": len(rows), "unpriced": len(unpriced), "quote_covers": len(covered),
            "missing": len(unpriced) - len(covered), "has_quote": has_quote,
            "contract_rows": len(contract_items),
            "contract_unpriced": sum(1 for r in contract_items if r["amount"] is None)}


# ---------------------------------------------------------------- 加工要求

# ---------------------------------------------------------------- 合同价档回落

def contract_price_items(conn: sqlite3.Connection, order_id: int) -> tuple[list[dict], list[dict], dict]:
    """合同里那张价表 → (价档行, 附加计费行, 合同上的合计原值)。

    2026-09-06 用户点出的口径：**导出订单要的明细，合同模板与大合同模板里本来就有**。
    真实签回的加工承揽合同（samples/26.8.13 山东冠鲁…xls）实测：表体是 8 行
    「产品名称：<配置>」+「<X> 米以内具体尺寸见料单」+ 面积 / 单价 / 金额——
    高度、宽度、数量三列全空，合同自己写着「具体尺寸见料单」。这个粒度**正好就是大合同
    产品表的粒度**（配置 / 尺寸范围 / 面积 / 单价 / 总价），所以有合同就能出订单文书，
    不必非等料单。逐片尺寸仍以料单为准，有料单时一律用料单（更细、能核对）。

    合计取**合同上的原值**（total_area_m2 / total_amount），不由价档行重算：合同上的
    622384.45 是双方签过字的数，重算出来的哪怕差一分也是改客户的合同（铁律 1 / 3）。
    """
    import json

    row = conn.execute(
        "SELECT price_rows_json, extra_rows_json, total_area_m2, total_amount, deposit,"
        " balance_due FROM contracts WHERE order_id = ? ORDER BY id DESC LIMIT 1",
        (int(order_id),)).fetchone()
    if row is None:
        return [], [], {}
    try:
        price_rows = json.loads(row["price_rows_json"] or "[]")
        extra_rows = json.loads(row["extra_rows_json"] or "[]")
    except (ValueError, TypeError):       # 一条脏 JSON 不该拖垮整次导出
        return [], [], {}
    items = [{
        "config": str(r.get("product_config") or "").strip(),
        "size_tier": str(r.get("size_tier") or "").strip(),
        "area_m2": _num(r.get("area_m2")),
        "unit_price": _num(r.get("unit_price")),
        "amount": _num(r.get("amount")),
    } for r in price_rows if isinstance(r, dict)]
    extras = [{
        "name": str(r.get("name") or "").strip(),
        "qty": _num(r.get("qty")), "unit": str(r.get("unit") or "").strip(),
        "unit_price": _num(r.get("unit_price")), "amount": _num(r.get("amount")),
    } for r in extra_rows if isinstance(r, dict)]
    totals = {
        "total_area": _num(row["total_area_m2"]), "total_amount": _num(row["total_amount"]),
        "deposit": _num(row["deposit"]), "balance_due": _num(row["balance_due"]),
    }
    return items, extras, totals


def signed_contract_total(tiers: list[dict], extras: list[dict], totals: dict) -> float | None:
    """合同上签过字的合计。**只有价档金额 + 附加计费金额正好加出它**（差不过半分）才算数，否则 None。

    加不平说明合同解析缺了行或读错了格，那样的「原值」不能拿来顶掉别的数（铁律 1）。
    """
    total = totals.get("total_amount")
    if total is None or not tiers:
        return None
    parts = [r.get("amount") for r in tiers] + [e.get("amount") for e in extras]
    if any(p is None for p in parts):
        return None
    if abs(sum(float(p) for p in parts) - float(total)) > _MONEY_EPS:
        return None
    return float(total)


def requirements_text(conn: sqlite3.Connection, order_id: int) -> str:
    """加工要求：合同的 requirements_text → 料单表尾备注 → 任务单备注，第一个非空的。"""
    contract = conn.execute(
        "SELECT requirements_text FROM contracts WHERE order_id = ? ORDER BY id DESC LIMIT 1",
        (int(order_id),)).fetchone()
    text = str(contract["requirements_text"] or "").strip() if contract is not None else ""
    if text:
        return text
    notes: list[str] = []
    for r in conn.execute("SELECT id FROM material_lists WHERE order_id = ?", (int(order_id),)):
        for _sheet, texts in _exports.material_notes(conn, int(r[0])).items():
            for t in texts:
                if t not in notes:
                    notes.append(t)
    if notes:
        return "\n".join(notes)
    remarks = [str(r[0]) for r in conn.execute(
        "SELECT DISTINCT remark_raw FROM task_sheets WHERE order_id = ?"
        " AND TRIM(remark_raw) <> ''", (int(order_id),))]
    return "\n".join(remarks)


# ---------------------------------------------------------------- 取数

def collect_order_sheet(conn: sqlite3.Connection, order_id: int) -> tuple[dict, list[str]]:
    """把一个单号的数据收成文书要的形状。返回 (数据, 缺项中文列表)。"""
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if order is None:
        raise ValueError(f"库里没有编号为 {order_id} 的这一单。")
    order = dict(order)
    missing: list[str] = []

    contract = conn.execute(
        "SELECT * FROM contracts WHERE order_id = ? ORDER BY id DESC LIMIT 1",
        (int(order_id),)).fetchone()
    contract = dict(contract) if contract is not None else {}

    customer = str(order.get("customer") or "").strip()
    if not customer:
        missing.append("客户名称")
    order_date = str(order.get("order_date") or contract.get("order_date") or "").strip()
    delivery_date = str(order.get("delivery_date") or contract.get("delivery_date") or "").strip()
    for label, value in (("订货日期", order_date), ("交货日期", delivery_date)):
        if not value:
            missing.append(label)
        elif not _DATE_RE.match(value):
            missing.append(f"{label}不是 YYYY-MM-DD（原值「{value}」，文书里按原样印出）")

    n_lists = int(conn.execute("SELECT COUNT(*) FROM material_lists WHERE order_id = ?",
                               (int(order_id),)).fetchone()[0])
    lines = [dict(r) for r in conn.execute(
        "SELECT l.id, l.seq, l.glass_no, l.product_config, l.width_mm, l.height_mm, l.qty,"
        " l.piece_area_m2, l.total_area_m2, l.unit_price, l.amount, l.remark, l.drawing_no"
        " FROM material_lines l JOIN material_lists ml ON ml.id = l.material_list_id"
        " WHERE ml.order_id = ? ORDER BY ml.id, l.id", (int(order_id),))]
    quote = quote_price_map(conn, order_id)
    items: list[dict] = []
    amount_missing = area_missing = qty_missing = from_quote = 0
    for i, ln in enumerate(lines, start=1):
        area = ln.get("total_area_m2")
        if area is None and ln.get("piece_area_m2") is not None and ln.get("qty") is not None:
            area = float(ln["piece_area_m2"]) * float(ln["qty"])
        unit_price = ln.get("unit_price")
        amount = ln.get("amount")
        if unit_price is None and amount is None and int(ln["id"]) in quote:
            q = quote[int(ln["id"])]
            unit_price, amount = q["unit_price"], q["amount"]
            if area is None:
                area = q["area"]
            from_quote += 1
        if amount is None and unit_price is not None and area is not None:
            amount = float(unit_price) * float(area)
        if ln.get("qty") is None:
            qty_missing += 1
        if area is None:
            area_missing += 1
        if amount is None:
            amount_missing += 1
        items.append({
            "seq": i, "line_id": int(ln["id"]), "glass_no": str(ln.get("glass_no") or ""),
            "product_config": str(ln.get("product_config") or ""),
            "height_mm": _num(ln.get("height_mm")), "width_mm": _num(ln.get("width_mm")),
            "qty": _num(ln.get("qty")), "area_m2": _num(area),
            "unit_price": _num(unit_price), "amount": _num(amount),
            "remark": str(ln.get("remark") or ""),
            # 料单上单独记着的图号（出单格式里有「图号」那一列的表照它写，2026-12-15）
            "drawing_no": str(ln.get("drawing_no") or ""),
        })
    # 没有料单明细时回落到合同价档（2026-09-06 用户：明细在合同模板与大合同模板里本来就有）
    contract_items, contract_extras, contract_totals = ([], [], {})
    if not items:
        contract_items, contract_extras, contract_totals = contract_price_items(conn, order_id)
        if contract_items:
            missing.append("提示：这一单名下还没有料单，产品表取自合同里的价档"
                           "（配置 / 尺寸档 / 面积 / 单价 / 金额），逐片尺寸以料单为准")
            qty_missing = area_missing = amount_missing = 0
            n_missing = sum(1 for r in contract_items if r["amount"] is None)
            if n_missing:
                missing.append(f"合同价档里 {n_missing} 行没有金额")
        else:
            missing.append("明细行（这一单名下既没有料单明细，也没有合同价档）")
    # 有料单、又有一份签过字的合同（2026-09-28 用户「接单页那个也修」）：钱以合同原件为准。
    # 原先这里只在「没有料单」时才看合同，于是冠鲁那单导出去合计印 619914.57（料单逐行算、
    # 不含合同上按米 / 按个的附加计费），而签过字的是 622384.45。
    use_signed = False
    signed_total = None
    if items:
        tiers, extras, totals = contract_price_items(conn, order_id)
        signed_total = signed_contract_total(tiers, extras, totals)
        if signed_total is not None:
            use_signed = True
            contract_extras, contract_totals = extras, totals
            piece_sum = (sum(float(i["amount"]) for i in items) if not amount_missing else None)
            extras_sum = sum(float(e["amount"]) for e in extras)
            if piece_sum is None or abs(piece_sum + extras_sum - signed_total) > _MONEY_EPS:
                # 逐片金额是入库时按面积 × 单价算的，和签过字的合同对不上：逐片不印金额，
                # 合同那一页照价档印（`exports_piece_sheet.build_summary_rows` / Word 的 product_rows）
                contract_items = tiers
                for it in items:
                    it["amount"] = None
                amount_missing = 0          # 故意不印的，不算「缺金额」
                got = ("有明细行没有价，逐片金额加不齐" if piece_sum is None else
                       f"逐片金额（按面积 × 单价算的）加上附加计费是 {piece_sum + extras_sum:.2f}")
                missing.append(f"提示：{got}，合同原件的合计是 {signed_total:.2f}，对不上"
                               "——这一次逐片不印金额，合同那一页照签过字的价档印，合计与定金取合同原件")
            elif extras:
                missing.append("提示：合同原件上的附加计费（粘附框按米、切边按个这类）已照原件补进文书，"
                               "合计取合同原件")
    if qty_missing:
        missing.append(f"{qty_missing} 行的数量")
    if area_missing:
        missing.append(f"{area_missing} 行的面积")
    if amount_missing:
        missing.append(f"{amount_missing} 行的金额（缺单价或面积）")
    if n_lists > 1:
        # 2026-09-28 铁律 12：只说做了什么、会有什么后果，「请先删掉重复的那份再导」删了
        missing.append(f"提示：这一单名下有 {n_lists} 份料单，明细已按导入顺序合并、合计一起算；"
                       "若其中有同一份料单的不同格式，明细会重复")

    products = []
    for ln in lines:
        p = str(ln.get("product_config") or "").strip()
        if p and p not in products:
            products.append(p)
    for r in contract_items:                      # 回落时产品名称也从合同价档来
        if r["config"] and r["config"] not in products:
            products.append(r["config"])
    if not products:
        for r in conn.execute("SELECT DISTINCT product_name FROM task_sheets WHERE order_id = ?"
                              " AND TRIM(product_name) <> ''", (int(order_id),)):
            products.append(str(r[0]))
    if not products:
        missing.append("产品名称")

    requirements = requirements_text(conn, order_id)
    if not requirements:
        missing.append("加工要求")
    # 逐行备注（料单 remark 列）也得进文书。
    # 这里**不要**把同种引号嵌进 f-string（`f"…{x['k'] or f'第 {y["n"]} 行'}…"`）——
    # 那是 PEP 701，只有 Python 3.12+ 认；Win7 版跑在 Python 3.8 上会直接 SyntaxError
    # （2026-09-09 打 Win7 包时全仓就撞到这一处）。拆成两句，两个版本都认。
    line_notes = []
    for it in items:
        if not it["remark"].strip():
            continue
        who = it["glass_no"] or "第 {} 行".format(it["seq"])
        line_notes.append(f"{who}：{it['remark']}")
    if line_notes:
        requirements = (requirements + "\n" if requirements else "") + "\n".join(line_notes)

    total_qty = (sum(float(i["qty"]) for i in items if i["qty"] is not None)
                 if items and not qty_missing else None)
    total_area = (sum(float(i["area_m2"]) for i in items if i["area_m2"] is not None)
                  if items and not area_missing else None)
    total_amount = (sum(float(i["amount"]) for i in items if i["amount"] is not None)
                    if items and not amount_missing else None)
    if contract_items or use_signed:
        # 合计用合同上签过字的原值，不由价档行 / 逐片重算（差一分也是改客户的合同）
        stated_area = contract_totals.get("total_area")
        if items and stated_area is not None and total_area is not None \
                and abs(float(total_area) - float(stated_area)) > _AREA_TOL_M2:
            # 铁律 12：「请核对料单有没有漏行或多行」改成原因（料单可能漏行或多行）
            missing.append(f"提示：料单逐片面积加起来是 {float(total_area):.4f}，合同原件写的合计面积是 "
                           f"{float(stated_area):.4f}，对不上（料单可能漏行或多行）——文书上印的是合同原件那个数")
        if stated_area is not None or not items:
            total_area = stated_area
        total_amount = contract_totals.get("total_amount")
    deposit = contract.get("deposit")
    balance = (float(total_amount) - float(deposit)
               if total_amount is not None and deposit is not None else None)

    salesmen = [str(r[0]) for r in conn.execute(
        "SELECT DISTINCT salesman FROM task_sheets WHERE order_id = ? AND TRIM(salesman) <> ''",
        (int(order_id),))]
    manager = salesmen[0] if len(salesmen) == 1 else ""
    preparer = _preparer()
    company = _company_name()

    data = {
        # 文书上「合同号」那一格印这一单的订单号（2026-10-23 只用订单号，用户拍板：没有就空着）；
        # 键名照旧叫 contract_no——那是模板上的 `{{contract_no}}` 那一格
        "company": company, "contract_no": str(order.get("order_no") or "").strip(),
        "customer": customer, "project_name": str(order.get("project_name") or ""),
        "order_date": order_date, "delivery_date": delivery_date,
        "products": products, "requirements": requirements, "items": items,
        "total_qty": _num(total_qty), "total_area": _num(round(total_area, 4)) if total_area is not None else None,
        "total_amount": _num(round(total_amount, 2)) if total_amount is not None else None,
        "deposit": _num(deposit), "balance": _num(round(balance, 2)) if balance is not None else None,
        "manager": manager, "preparer": preparer, "priced_from_quote": from_quote,
        # 回落来的产品表（已是「配置 / 尺寸档」粒度，不再过 group_items）
        "contract_items": contract_items, "contract_extras": contract_extras,
    }
    return data, missing
