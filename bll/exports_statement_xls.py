"""「导出对账单」= 厂里那份《对账单》（Excel，逐片明细 + 一句结语）。

拍板（2026-09-17 用户）
----------------------
「还需要一个转化成对账单的功能，就像转化成合同或者订单一样。」
「对账单有 sheet1 和 2，要分两个选项。」原版四份放在 `samples/对账单.xlsx`。
追问之后用户拍板：**按列位分两个选项**，**照搬原版那条最小计费面积的公式**。

两种版式（模板由 `tools/make_statement_templates.py` 从原版生成）
----------------------------------------------------------------
    对账单.xlsx              带序号，8 列；抬头写**供方**，第二行另起「客户名称：」
    对账单（不带序号）.xlsx   不带序号，7 列；抬头直接就是**需方**加「对账单」

抬头两种写法是原版就有的，**不统一**（同「条款一字不动」的口径）。

与合同 / 订单那两种的三处真差别
------------------------------
1. **没有「加工要求 / 备注」那一栏**，金额就是最后一列——所以走
   `locate(..., block=False)`。那道护栏对合同是有用的，对账单是天生没有。
2. **面积与金额照搬原版的公式**（用户拍板）：
   `=IF(高*宽/1000000<0.5, 0.5*数量, 高*宽*数量/1000000)`，即**不足 0.5 ㎡ 的按 0.5 ㎡ 计**。
   这是原版那家厂真实的计费口径，四份原版里三份这么写。**2026-09-28 起这个 0.5 在本厂资料里配**
   （`statement.min_area_m2`，`min_area_m2()`）：它是那家厂的规矩，不是每家都这么算；没配就按
   高 × 宽 × 数量。两个后果要知道：
   · 公式**只在高 / 宽 / 数量三样都有的行才写**——空格子在 Excel 里当 0，
     照写就会算出「0.5 × 数量」这么一个**看着很像真的假面积**（铁律 3）；
   · 由此算出来的合计会**比 ERPF 别处的合计大**（那边按实际面积算）。两边对不上时
     如实说一句、并写出差多少，不偷偷改任何一边。
3. **结语那句话四份原版各不相同**（有的带「已付定金」有的不带），所以模板里只留一个
   `{{summary}}`，那句话由本模块按「有没有定金」拼——**没有定金就不印「已付定金 0 元」**。
   `summary` 在 `excel_layouts._MODULE_FILLS` 里，**不问模型**：那句话里全是钱（铁律 2）。

口径与合同 / 订单完全一致：取数只有一份、缺值空着并如实报、看价权限同一道闸门。
这一层不碰数据库（格式页那条路要拿「从文件里读出来的」数据渲同一份版式）。
"""

from __future__ import annotations

from pathlib import Path

from bll import clock, company
from bll import exports as _exports
from bll import exports_piece_sheet as sheet
from bll.formats import own_reading
from bll.exports_contract import find_template, require_price_permission
from bll.exports_order import safe_part
from bll.numfmt import fmt_num, parse_num

#: 版式 key → (模板文件名, 说人话的名字)
LAYOUTS = {
    "statement": ("对账单.xlsx", "对账单（带序号）"),
    "statement_plain": ("对账单（不带序号）.xlsx", "对账单（不带序号）"),
}

#: 表体空着时那一句（三份文书共用一个口径）。2026-09-18 用户：「转格式的时候信息不全
#: 也需要能出一张填了一点但是没填完的表，不要直接不出了。」
#: **`allow_empty` 缺省 False**：接单页那条路（从库里那一单取数）没有明细就该当场拦住
#: ——那是「这一单还不能出单据」，不是「这份文件没读全」。只有格式页那条路传 True。
_EMPTY_BODY = ("没有逐片明细，表体整个是空的——这一份只填了抬头那几格，"
               "空着的格子一个都没有补。")

def min_area_m2() -> float:
    """最低计费面积（㎡）：不足这么多的按这么多算。

    **是那家厂自己的计费规矩**，2026-09-28 起在本厂资料 `statement.min_area_m2` 里配
    （`bll/company.statement_min_area`）；没配就是 0 = 按实际面积算。原先这里是写死的 0.5
    ——那是原版那家厂的规矩，别的厂装上，对账单上的面积与金额就照它的口径多算
    （用户 2026-09-28：软件不只给一家厂用，写死的内容不能影响别的公司）。
    """
    from bll import company

    return company.statement_min_area()


def _area_text(m: float) -> str:
    """最低计费面积写进公式与说明里的样子：照原值写全（`bll/numfmt.fmt_num`，不截小数）。

    原先是 `f"{m:g}"`（6 位有效数字，2026-10-04 换掉）：0.5 这种值看不出差别，配成 0.5555555 就会在
    公式里悄悄变成 0.555556——Excel 按公式算的面积与 `piece_area` / `statement_totals` 按原值算的对不上。"""
    return fmt_num(m)


def _num(value):
    """能当数用就返回 float，否则 None。判据是 `bll/numfmt.parse_num`（2026-10-04 收成一份）：
    带千分位逗号的「1,234.50」原先读成 None（那一行就算成「缺东西」），nan / inf 原先当成数。"""
    return parse_num(value)


def piece_area(height, width, qty, min_area: float | None = None):
    """一行的计费面积，**和对账单上的公式逐字同一个口径**。算不出返回 None（不猜、不当 0）。

    `min_area` 不给就按本厂资料配的最低计费面积（`min_area_m2()`）；0 = 按实际面积。"""
    h, w, q = _num(height), _num(width), _num(qty)
    if h is None or w is None or q is None:
        return None
    m = min_area_m2() if min_area is None else float(min_area)
    one = h * w / 1_000_000.0
    return round(m * q if (m > 0 and one < m) else one * q, 4)


def statement_totals(body: list[dict], min_area: float | None = None) -> dict:
    """按对账单自己的口径把表体加一遍。

    返回 `{"qty", "area", "amount", "complete"}`。`complete=False` = **有行缺东西**
    （缺尺寸或缺单价），这时合计一个都不给——「有一行缺就整列留空」（同明细小计那条）。
    """
    m = min_area_m2() if min_area is None else float(min_area)
    qty = area = amount = 0.0
    complete = True
    counted = 0
    for row in body:
        kind = row.get("kind")
        if kind == "extra":                             # 附加计费行（运费、粘附框…）
            got = _num(row.get("amount"))
            if got is None:
                complete = False
            else:
                amount += got
                counted += 1
            continue
        if kind != "piece":
            continue
        a = piece_area(row.get("height"), row.get("width"), row.get("qty"), min_area=m)
        price = _num(row.get("unit_price"))
        q = _num(row.get("qty"))
        if a is None or price is None or q is None:
            complete = False
            continue
        qty += q
        area += a
        amount += a * price
        counted += 1
    if not counted:
        # **一行都没有 ≠ 合计是 0**（2026-09-18 表体空着那条用例当场抓到的）：
        # 循环一次没跑，三个累加器还停在 0.0，照原样返回就会把 0 写进合计行、
        # 把「本次对账单玻璃款共计0元。」印在结语上——那是编数，正是铁律 3 禁的事。
        return {"qty": None, "area": None, "amount": None, "complete": False}
    if not complete:
        return {"qty": None, "area": None, "amount": None, "complete": False}
    return {"qty": sheet.num_cell(qty), "area": round(area, 4),
            "amount": round(amount, 2), "complete": True}


def yuan(value) -> str:
    """钱写成人看的样子：整数不拖小数（200000），带角分的留两位（17377.21）。"""
    got = _num(value)
    if got is None:
        return ""
    got = round(got, 2)
    return str(int(got)) if float(got).is_integer() else f"{got:.2f}"


def summary_text(total, deposit, balance) -> str:
    """结语那一句。算不出合计就返回空串（那一行空着，**绝不编一句**）。

    四份原版的写法（照抄其中最全的那一种，缺定金时退回不带定金那一种）：
        本次对账单玻璃款共计 17377.21 元。
        本次对账单玻璃款共计 986911.72 元。已付定金 200000 元，还需支付货款 786911.72 元。
    """
    if total is None:
        return ""
    said = f"本次对账单玻璃款共计{yuan(total)}元。"
    if deposit is None or balance is None:
        return said
    return said + f"已付定金{yuan(deposit)}元，还需支付货款{yuan(balance)}元。"


# ---------------------------------------------------------------- 写公式

def _write_formulas(ws, layout, first_row: int, last_row: int,
                    min_area: float = 0.0) -> tuple[int, int]:
    """把表体里**三样都齐全**的那些行的面积与金额换成公式。

    配了最低计费面积就是原版那条 `IF(单片<最低, 最低×数量, 实际)`；没配就是 高×宽×数量。
    返回 (写了公式的行数, 缺东西没写的行数)。按格子里的值认行——`render_sheet` 会
    补空行、会插分组行，照它的返回值反推行号不如直接看格子里有没有数。
    """
    from openpyxl.utils import get_column_letter

    cols = layout.cols
    need = ("height", "width", "qty", "area", "unit_price", "amount")
    if any(role not in cols for role in need):
        return 0, 0
    h, w, q = (get_column_letter(cols[r]) for r in ("height", "width", "qty"))
    a, p = get_column_letter(cols["area"]), get_column_letter(cols["unit_price"])
    done = skipped = 0
    for r in range(first_row, last_row + 1):
        hv = _num(ws.cell(row=r, column=cols["height"]).value)
        wv = _num(ws.cell(row=r, column=cols["width"]).value)
        qv = _num(ws.cell(row=r, column=cols["qty"]).value)
        if hv is None or wv is None or qv is None:
            # 分组行、空行、附加计费行都走这儿——它们本来就没有尺寸，不算「缺」
            if hv is not None or wv is not None or qv is not None:
                skipped += 1
            continue
        if min_area > 0:
            m = _area_text(min_area)
            ws.cell(row=r, column=cols["area"]).value = (
                f"=IF({h}{r}*{w}{r}/1000000<{m},{m}*{q}{r},"
                f"{h}{r}*{w}{r}*{q}{r}/1000000)")
        else:
            ws.cell(row=r, column=cols["area"]).value = f"={h}{r}*{w}{r}*{q}{r}/1000000"
        if _num(ws.cell(row=r, column=cols["unit_price"]).value) is None:
            # 面积照算（尺寸是真的），但金额没有单价就空着——绝不写 0（铁律 3）
            ws.cell(row=r, column=cols["amount"]).value = None
            skipped += 1
            continue
        ws.cell(row=r, column=cols["amount"]).value = f"={a}{r}*{p}{r}"
        done += 1
    return done, skipped


def _write_total_formulas(ws, layout, first_row: int, last_row: int, total_row: int) -> None:
    """合计行写 `=SUM(...)`，和原版一样整段框住表体（分组行是文字，SUM 会跳过）。"""
    from openpyxl.utils import get_column_letter

    for role in ("qty", "area", "amount"):
        col = layout.cols.get(role)
        if not col:
            continue
        letter = get_column_letter(col)
        ws.cell(row=total_row, column=col).value = f"=SUM({letter}{first_row}:{letter}{last_row})"


# ---------------------------------------------------------------- 入口

def render_statement_sheet(data: dict, values: dict, *, out_path: str | Path | None = None,
                           missing: list[str] | None = None,
                           allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """出对账单（带序号那种版式）。**不碰数据库、不登记档案。**"""
    return _render("statement", data, values, out_path=out_path, missing=missing,
                   allow_empty=allow_empty)


def render_statement_plain_sheet(data: dict, values: dict, *,
                                 out_path: str | Path | None = None,
                                 missing: list[str] | None = None,
                                 allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """出对账单（不带序号那种版式）。**不碰数据库、不登记档案。**"""
    return _render("statement_plain", data, values, out_path=out_path, missing=missing,
                   allow_empty=allow_empty)


def _render(layout_key: str, data: dict, values: dict, *,
            out_path: str | Path | None = None,
            missing: list[str] | None = None,
            allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """把一份「取数结果」渲成对账单 xlsx。返回 (文件路径, 缺项中文列表, 说明)。"""
    require_price_permission()
    missing = list(missing or [])
    name, zh = LAYOUTS.get(layout_key, LAYOUTS["statement"])

    template = find_template(name)
    if template is None:
        raise ValueError(f"找不到对账单模板「{name}」：仓库 templates/ 或数据盘 templates/ 里都没有。"
                         "（可以用 tools/make_statement_templates.py 从原版 Excel 重新生成。）")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了 Excel 版对账单。") from exc

    values = dict(values or {})
    body = sheet.build_body_rows(data)
    if not body:
        if not allow_empty:
            raise ValueError("这份单据里既没有逐片明细、也没有价档，出不了对账单。")
        missing.append(_EMPTY_BODY)

    min_area = min_area_m2()                  # 本厂的计费规矩，这一张只取一次
    tally = statement_totals(body, min_area=min_area)
    total_amount = tally["amount"]
    from bll.exports_contract_xls import money as contract_money

    deposit, _ = contract_money(data, values)
    was_zero = deposit is not None and abs(deposit) < 0.005
    if was_zero:
        # **0 不是「有一笔 0 元的定金」，是「没交过定金」**（2026-09-17 真跑金昌达那份
        # 合同看到的：原文预付定金写着 0.00，结语于是印出「已付定金0元，还需支付货款…」）。
        # 四份原版里没有定金的那两份，是整句不提的——照它。
        deposit = None
        missing.append("原文的已付定金写的是 0，按「没交过定金」处理，结语里那半句不印")
    balance = None
    if total_amount is not None and deposit is not None:
        # 余款一律自己减，**不采信原文写的那个**（同 2026-09-16 复核修的那条：
        # 定金与应结算并排写在一行，串格是最常见的一种读错）
        balance = round(float(total_amount) - float(deposit), 2)

    wb = load_workbook(str(template))
    company_filled = company.fill_workbook(wb)          # 本厂那几格（有的话）一打开就先填
    layout = sheet.locate(wb.active, what=zh, block=False)
    totals = {"qty": tally["qty"], "area": tally["area"], "amount": total_amount}
    reading = own_reading.Marks("对账单")               # 自带读法（2026-12-16，`bll/formats/own_reading`）
    out_layout = sheet.render_sheet(wb, wb.active, layout, body, totals, reading=reading)
    ws = wb.active

    first, last = out_layout.group_row, out_layout.total_row - 1
    done, skipped = _write_formulas(ws, out_layout, first, last, min_area=min_area)
    if tally["complete"] and done:
        _write_total_formulas(ws, out_layout, first, last, out_layout.total_row)
    if skipped:
        missing.append(f"有 {skipped} 行缺尺寸或缺单价，那几格的面积 / 金额空着（没有按 0 算）")
    if total_amount is None:
        missing.append("合计与结语那句话（有行缺尺寸或缺单价，合计不给）")
    elif deposit is None and not was_zero:
        # `was_zero` 那条已经说过「原文写的是 0」了，别再补一句「原文没写」——
        # 两句话摆在一起自相矛盾（2026-09-17 真跑看到的）
        missing.append("已付定金（原文没写，结语里那半句不印）")

    said = summary_text(total_amount, deposit, balance)
    summary_at = next(((cell.row, cell.column) for line in ws.iter_rows() for cell in line
                       if isinstance(cell.value, str) and "{{summary}}" in cell.value), None)
    blank = sheet.fill_placeholders(ws, {
        # 供方就是本厂：本厂资料有厂名就用它；没有才用原件 / 库里读出来的那个（2026-09-28）
        "supplier": (company.display_name() or sheet.text_of(values.get("supplier"))
                     or sheet.text_of(data.get("supplier"))),
        "customer": sheet.text_of(values.get("customer")) or sheet.text_of(data.get("customer")),
        "statement_date": _statement_date(values, data),
        "summary": said,
    }, reading=reading)
    if summary_at and said:
        # 结语里的合计、定金、余款（「本次对账单玻璃款共计986911.72元。已付定金200000元，还需支付货款786911.72元。」）：
        # 记那一截。合计行是公式、文件里没存算好的值，读回来那几格是空的，合计就认结语里这一句
        reading.item(ws, summary_at[0], "total", amount=(summary_at[1], yuan(total_amount), "共计"))
        if deposit is not None and balance is not None:
            reading.item(ws, summary_at[0], "deposit", cell=(summary_at[1], yuan(deposit), "已付定金"))
            reading.item(ws, summary_at[0], "balance", cell=(summary_at[1], yuan(balance), "还需支付货款"))
    labels = {"supplier": "供方名称", "customer": "客户名称", "statement_date": "对账日期"}
    blank_labels = [labels[k] for k in blank if k in labels]
    if blank_labels:
        missing.append("对账单上空着的：" + "、".join(dict.fromkeys(blank_labels)))
    company_said = company_filled.note()
    if company_said:
        missing.append(company_said)

    if out_path is None:
        # 「AI 规矩」里有管对账单的「文件起名」规则（2026-11-14，`bll/naming.py`）就照它起；没有照原来的名字
        from bll import naming

        stem = naming.rule_stem("对账单", sheet.text_of(data.get("customer")), "",
                                order_no=sheet.text_of(data.get("contract_no")))
        if stem:
            out_path = _exports.fresh_path(_exports.export_root() / f"{stem}.xlsx")
        else:
            tag = safe_part(sheet.text_of(data.get("customer"))) or "未提供客户"
            no = safe_part(sheet.text_of(data.get("contract_no"))) or "无订单号"
            out_path = _exports.fresh_path(_exports.export_root() / f"对账单_{tag}_{no}_{clock.stamp()}.xlsx")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    reading.write(wb)
    wb.save(str(out))

    pieces = sum(1 for r in body if r.get("kind") == "piece")
    groups = sum(1 for r in body if r.get("kind") == "group")
    how = (f"面积与金额是公式算的（不足 {_area_text(min_area)} ㎡ 的按 {_area_text(min_area)} ㎡ 计）"
           if min_area > 0 else "面积与金额是公式算的（按 高 × 宽 × 数量，本厂资料没配最低计费面积）")
    note = (f"已按模板「{template.name}」生成，表体 {groups} 个产品 / {pieces} 行明细，{how}"
            if body else
            f"已按模板「{template.name}」生成，"
            "但表体是空的：这份原件里没有可用的逐片明细")
    said_total = data.get("total_amount")
    if total_amount is not None and said_total is not None and \
            abs(float(said_total) - float(total_amount)) > 0.01:
        # 配了最低计费面积时差额是**预期内**的，但不说一句人就会以为哪边抄错了
        way = (f"按最低计费面积 {_area_text(min_area)} ㎡ 算出来是" if min_area > 0
               else "按 高 × 宽 × 数量 算出来是")
        missing.append(
            f"合计与原文写的不一样：原文 {yuan(said_total)} 元，{way} {yuan(total_amount)} 元"
            "——对账单上印的是算出来的那个")
    note += "。"
    return out, missing, note


def _statement_date(values: dict, data: dict) -> str:
    """对账日期：表单 / 模型读出来的那个 → 今天（北京时间）。

    **只有这一格可以用今天顶上**：对账日期就是「这份对账单是哪天开的」，
    不是从原始单据上抄来的业务日期。客户名、金额那些一格都不许这么补。
    """
    text = sheet.text_of(values.get("statement_date")) or sheet.text_of(data.get("statement_date"))
    return text or clock.today_str()
