"""「导出合同」的 Excel 版式：厂里的《加工承揽合同》（逐片明细）。

拍板（2026-09-14 用户，两轮）
----------------------------
1. 「docs 里有大合同模板和合同模板02.28，订单导出必须按照那两个格式来。」
   核对下来 Word 那一路（大合同，`bll/exports_contract.py`）本来就是对的，缺的是这一种。
2. 「**导出订单和导出合同是两回事，应该有两个键**。」于是：
   - 「导出合同」= 本模块（加工承揽合同，Excel）+ `bll/exports_contract.py`（大合同，Word）
   - 「导出订单」= `bll/exports_order_xls.py`（《锦绣前程玻璃有限责任公司订单》，Excel）

这张表正是厂里天天开出去、抬头写着「请核对规格、尺寸、数量等签字、盖章回传！」的那一份；
ERPF 一直**只会读不会出**（读在 `bll/parsers/piece_table.py`，两种载体 XLS 与 PDF 共用）。

口径
----
- 版式 = `templates/加工承揽合同.xlsx`（`tools/make_xls_templates.py` 从 `docs/合同.xls` 生成，
  **条款一字不动**，只把要填的格换成 `{{键}}`）。现场要改就把同名文件放到
  `<data_root>/templates/`，优先用现场那份（查找顺序同 Word 模板，`exports_contract.find_template`）。
  用 `合同.xls` 不用老的 `合同模板02.28.xls`：前者与真实开出去的那几份逐项吻合，理由见工具文件头。
- **取数只有一份**：`exports_order.collect_order_sheet`，与 Word 版、订单版共用；
  三种单据的数字不可能对不上。
- **缺值一律空着并如实报**（铁律 3）：模板生成时就把原版预印的 `0` / `0.00` 清掉了
  ——把「不知道」印成 0，在合同上就是「不收定金 / 金额为零」，比空着严重得多。
- 价格敏感：没有看价权限抛 PermissionError（与 Word 版共用同一道闸门
  `exports_contract.require_price_permission`）。
- 提货方式（代办运输 / 自提）按表单的「交货方式」打勾，**词表与 Word 版同一份**
  （`exports_contract._DELIVERY_MODES`）；认不得的写法两个框都空着并如实报，绝不替人猜
  运输责任归谁（2026-09-08 那次「代办运输被静默印成甲方自提」的教训）。
- 「预付定金」「提(送)货前应结算货款」**写在标签右边那一格**，不塞进标签文字里——
  真实开出去的合同就是这么排的（`samples/26.8.13 山东冠鲁` 实测）。
- **合同 + 明细（2026-09-14 用户「合同+明细是比较常见的形式，很多需要把明细的格式也做出来」）**：
  缺省出成**一个工作簿两张表**——合同那张按产品写汇总（编号列写「具体尺寸见明细」），
  逐片尺寸挂到第二张《订货明细》（`templates/明细.xlsx`，原版是 `docs/合同+明细.xls` 的第二页），
  明细上每个产品末尾还有一行**小计**。表单的「明细表」那一格可以改成「不附」，
  合同里就直接把每片列出来（真实单据两种都有，米兰之窗那份就是直接列的）。
  这一单只有合同价档、没有逐片料单时没有明细可挂，自动只出合同一张并如实说明。
  合同那张汇总行的「编号」列只写「具体尺寸见明细」——真实单据写的是「4米以内」这种**价格档**，
  档位的米数我们手里没有，不编（铁律 3）。
- 表体与「加工要求」栏的公共口径在 `bll/exports_piece_sheet.py`（写）；
  那一栏 = 项目名称 + 加工要求原文 + 下单信息表里答了的项。
- 生成后登记为交付物（doc_kind='export'，挂 order_id），与另外两种版式同一条路。
- 2026-10-11 铁律 12：缺项那几句只说哪一格空着、为什么（「请手工打勾」「请手工填」这类半句删了）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll import company
from bll import exports as _exports
from bll import exports_piece_sheet as sheet
from bll.formats import own_reading
from bll.exports_contract import (
    _DELIVERY_MODES,
    find_template,
    require_price_permission,
)
from bll.exports_order import collect_order_sheet, zh_date

TEMPLATE_NAME = "加工承揽合同.xlsx"
DETAIL_TEMPLATE_NAME = "明细.xlsx"
_WHAT = "加工承揽合同"
_DETAIL_TITLE = "明细"

#: 表单「明细表」那一格的选项 → 附不附。认不得的写法一律**附**：
#: 少一张明细，合同上那句「具体尺寸见明细」就指着一张不存在的纸。
_DETAIL_CHOICES = {"附（合同写汇总、明细挂逐片）": True, "附": True,
                   "不附（合同里直接逐片列）": False, "不附": False}


def template_name() -> str:
    """模板文件名（config/forms.yaml 的 `contract.xls_template`，没写就用自带的那份）。"""
    return str(sheet.contract_config().get("xls_template") or "").strip() or TEMPLATE_NAME


def detail_template_name() -> str:
    """明细表的模板文件名（config/forms.yaml 的 `contract.detail_template`）。"""
    return str(sheet.contract_config().get("detail_template") or "").strip() or DETAIL_TEMPLATE_NAME


#: 表单里没明确选过时，少于这么多行逐片明细就不另起一张表（可在
#: `config/forms.yaml` 的 `contract.min_detail_rows` 改；代码层有同样的缺省
#: ——厂里机器上的 forms.yaml 是装机那天铺出来的，新增的格子读不到）
_MIN_DETAIL_ROWS = 2


def min_detail_rows() -> int:
    got = sheet.contract_config().get("min_detail_rows")
    try:
        return max(0, int(got))
    except (TypeError, ValueError):
        return _MIN_DETAIL_ROWS


def wants_detail(values: dict, rows: int | None = None) -> bool:
    """表单选的是「附明细」还是「不附」。没选 / 认不得都按**附**。

    `rows` = 这一单有几行逐片明细。**表单里没明确选过**、行数又少于
    `min_detail_rows()` 时不附（2026-09-18 用户拍板「少于 N 行就不附」）：一两片玻璃
    另起一张表，合同正面反而看不见尺寸——人工开出去那份只有 1 行的合同，
    C001 的高宽就是直接写在合同上的。
    表单里**明确选了**「附」的照办，不替人改主意（接单页那条路表单有缺省值，
    走的就是这一支，行为逐字不变）。
    """
    said = sheet.text_of(values.get("detail_sheet"))
    if said in _DETAIL_CHOICES:
        return _DETAIL_CHOICES[said]
    if rows is not None and rows < min_detail_rows():
        return False
    return True


# ---------------------------------------------------------------- 值

def build_values(data: dict, values: dict, requirements: str) -> tuple[dict[str, str], list[str]]:
    """表单值 + 取数结果 → 模板占位符的值。返回 (值, 缺项中文列表)。"""
    v = {k: sheet.text_of(values.get(k)) for k in values or {}}
    missing: list[str] = []

    mode = v.get("delivery_mode", "")
    if mode in _DELIVERY_MODES:
        ship = _DELIVERY_MODES[mode]          # True = 乙方送货 = 代办运输
        pickup_ship, pickup_self = ("√", " ") if ship else (" ", "√")
    else:
        pickup_ship = pickup_self = " "
        if mode:
            missing.append(f"提货方式写的是「{mode}」，不是「" + "」「".join(_DELIVERY_MODES)
                           + "」中的一种，没替你打勾，「代办运输 / 自提」两个框都空着")
        else:
            missing.append("提货方式（「代办运输 / 自提」两个框都空着）")

    out = {
        # 「合同号」那一格印这一单的订单号（2026-10-23 只用订单号，用户拍板）：取数那一步放进 data 的，
        # 表单 / 模型给的同名键不采信；没有就空着
        "contract_no": sheet.text_of(data.get("contract_no")),
        "customer": v.get("customer") or sheet.text_of(data.get("customer")),
        "order_date": zh_date(v.get("sign_date") or data.get("order_date"),
                              blank="    年    月    日"),
        "delivery_date": sheet.delivery_text(v, data),
        "pickup_ship": pickup_ship, "pickup_self": pickup_self,
        "requirements": requirements,
        "customer_address": v.get("customer_address", ""),
        "customer_rep": v.get("customer_rep", ""),
        "customer_bank": v.get("customer_bank", ""),
        "customer_bank_account": v.get("customer_bank_account", ""),
        "customer_tax_no": v.get("customer_tax_no", ""),
        "customer_tel": v.get("customer_tel", ""),
    }
    # **模板上有、这里没写到的空格照样填得进去**（2026-09-16）：模板里的占位符由
    # `bll/formats/excel_layouts.template_blanks` 逐格扫出来交给模型，模型回什么这里就带什么。
    # 写死一份 key 表的代价是「模板加一格 = 那一格从此静默空着」，而没人会发现。
    # 上面那几项仍然优先（它们要过日期格式化、打勾、缺项如实报这些确定性处理）。
    for key, said in v.items():
        if key not in out and said:
            out[key] = said
    return out, missing


def money(data: dict, values: dict) -> tuple[float | None, float | None]:
    """(预付定金, 提(送)货前应结算货款)，单位元。算不出就 None，**绝不写 0**。

    定金优先用合同上入库的原值（`contracts.deposit`，元）；合同上没有就用表单那格
    （单位是万元，与大合同版同一格）。余款 = 合计金额 − 定金，两个都有才给。
    """
    deposit = data.get("deposit")
    if deposit is None and sheet.text_of(values.get("deposit_wan")):
        from bll.exports_contract import _wan

        try:
            deposit = float(_wan(values["deposit_wan"])) * 10000
        except (TypeError, ValueError):
            deposit = None
    total = data.get("total_amount")
    balance = data.get("balance")
    if balance is None and total is not None and deposit is not None:
        balance = float(total) - float(deposit)
    return (round(float(deposit), 2) if deposit is not None else None,
            round(float(balance), 2) if balance is not None else None)


#: 取整到多少元的说法（别的数照印「N 元」）
_UNIT_ZH = {1: "元", 10: "十元", 100: "百元", 1000: "千元", 10000: "万元"}


def default_deposit(total, data: dict | None = None) -> tuple[float | None, str]:
    """原件没写预付定金时按本厂资料补的那一笔：合计 × `contract_wording.deposit_percent`%，
    **原件里写着两个不一样的定金、缺漏确认窗里问过人的不补**（`data` 上记着 `ai_form.DEPOSIT_ASKED`，2026-12-04 用户
    「所有对不上的不确定的都要问人」：原先两个都不用之后就照本厂 30% 印上去了；人留空就空着）。
    四舍五入取整到 `deposit_round_to` 元（2026-10-20 用户「合同默认收30%定金，并取整」，追问拍板「取整到千元」
    ——锦绣前程那份本厂资料写 30 / 1000；代码缺省 0 / 1 = 不补，合同两格照 2026-09-18 拍板空着）。
    回 (定金, 说明)：percent 是 0、合计算不出一律 (None, "")；取整之后是 0 的小单也回 None 并说出来
    ——定金那一格空着不印 0（铁律 3：0 不是「有一笔 0 元的定金」）。
    **只给两种合同调**（加工承揽合同 `money_with_default`、Word 大合同 `exports_contract.render_contract_docx`）；
    订单 `exports_order_xls.money` 照 10-20 拍板只填应付余额 = 合计，对账单照 09-17 的口径，都仍调 `money`。
    """
    from decimal import ROUND_HALF_UP, Decimal

    from bll.formats.ai_form import DEPOSIT_ASKED, _wording
    from bll.numfmt import fmt_num

    if isinstance(data, dict) and data.get(DEPOSIT_ASKED):
        return None, ""
    w = _wording()
    try:
        percent = float(w.get("deposit_percent") or 0)
        unit = float(w.get("deposit_round_to") or 1)
    except (TypeError, ValueError):
        return None, ""
    if percent <= 0 or unit <= 0 or total is None:
        return None, ""
    q = Decimal(str(unit))
    raw = Decimal(str(total)) * Decimal(str(percent)) / Decimal(100)
    got = (raw / q).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * q
    unit_zh = _UNIT_ZH.get(int(unit), f"{fmt_num(unit)} 元") if float(unit).is_integer() else f"{fmt_num(unit)} 元"
    head = f"预付定金原件没写，按本厂缺省 {fmt_num(percent)}% 取整到{unit_zh}"
    if got <= 0:
        return None, head + "是 0，那一格空着没印。"
    value = float(got)
    return value, head + f"填的 {fmt_num(value)} 元，应结算货款 = 合计 − 定金。"


def money_with_default(data: dict, values: dict) -> tuple[float | None, float | None, str]:
    """`money` 再加本厂缺省定金，回 (预付定金, 应结算货款, 说明)。原件 / 表单写了定金的一个字不动、说明是空串；
    只给加工承揽合同调（Word 大合同自己调 `default_deposit`）。"""
    deposit, balance = money(data, values)
    if deposit is not None:
        return deposit, balance, ""
    total = data.get("total_amount")
    got, said = default_deposit(total, data)
    if got is None:
        return deposit, balance, said
    return got, round(float(total) - got, 2), said


# ---------------------------------------------------------------- 明细那一张

def _append_detail_sheet(wb, template: Path, pieces: list[dict], totals: dict,
                         filled: dict, requirements: str,
                         deposit, balance, missing: list[str],
                         company_filled: company.Filled | None = None, reading=None) -> None:
    """把《订货明细》做成同一个工作簿的第二张表（合同 + 明细，一份文件两张纸）。

    版式 = `templates/明细.xlsx`（原版是 `docs/合同+明细.xls` 的第二张表）。
    与合同那张最大的不同：**每个产品分组末尾有一行「小计」**，由
    `exports_piece_sheet.with_subtotals` 从这一组真正印出去的那几行加出来。

    openpyxl 不支持跨工作簿移表，所以先把模板那张整表复制进来（`copy_sheet_into`），
    再在**同一个工作簿里**重排——这样样式索引才是有效的。
    """
    from openpyxl import load_workbook

    src_wb = load_workbook(str(template))
    company.fill_workbook(src_wb, filled=company_filled)     # 抬头的厂名先填上再搬
    src = sheet.copy_sheet_into(wb, src_wb.active, _DETAIL_TITLE)
    layout = sheet.locate(src, what="明细")
    out_layout = sheet.render_sheet(wb, src, layout, pieces, totals, block_text=requirements, reading=reading)
    ws = wb[_DETAIL_TITLE]

    sum_row = sheet.row_of(ws, "合计金额", start=out_layout.total_row)
    if sum_row:
        for label, value in (("合计金额", totals.get("amount")),
                             ("预付定金", deposit), ("应付余额", balance)):
            if value is not None:
                sheet.write_after_label(ws, sum_row, label, value)
        sheet.mark_after_labels(reading, ws, sum_row, {"deposit": "预付定金", "balance": "应付余额"})
    blank = sheet.fill_placeholders(ws, filled, reading=reading)
    labels = {"customer": "需方", "order_date": "订货时间", "delivery_date": "交货时间"}
    names = [labels[k] for k in blank if k in labels]
    if names:
        missing.append("明细表上空着的：" + "、".join(dict.fromkeys(names)))


# ---------------------------------------------------------------- 入口

def render_contract_xlsx(conn: sqlite3.Connection, order_id: int, values: dict, *,
                         out_path: str | Path | None = None) -> tuple[Path, list[str], str]:
    """出加工承揽合同（Excel，逐片明细）。返回 (文件路径, 缺项中文列表, 说明)。

    带价文书：没有看价权限抛 PermissionError（中文）；数据问题抛 ValueError；写盘失败抛 OSError。

    这一层只做**取数与登记**；真正的渲染在 `render_contract_sheet`，那一半不碰库
    （2026-09-16 拆开：格式页要拿一份「从文件里读出来的」数据渲同一份版式，
    它手上根本没有库里的单。拆之前那条路只能自己另写一份，出来的是一张光秃秃的表，
    用户报「转化出的 excel 的合同格式完全不对」就是这么来的）。
    """
    require_price_permission()
    data, missing = collect_order_sheet(conn, order_id)
    out, missing, note = render_contract_sheet(data, values, out_path=out_path, missing=missing)

    from bll.store.stores import register_export

    register_export(conn, out, order_id=int(order_id))
    return out, missing, note


#: 「附 / 不附」这两个词的规范写法（`_DETAIL_CHOICES` 认得的那两个长的）
DETAIL_YES = "附（合同写汇总、明细挂逐片）"
DETAIL_NO = "不附（合同里直接逐片列）"


def render_contract_with_detail_sheet(data: dict, values: dict, **kw):
    """加工承揽合同 + 《订货明细》第二张表。

    2026-09-20 用户：「当填写合同的时候，需要有两个选项，一个是带明细一个是不带。」
    格式页那条路的 `values` 是 qwen 从原件里读出来的，里面**不会有**表单那一格
    `detail_sheet`，于是一直走「行数少就不附」那条**自动判**——人从来没得选。
    现在格式页摆两条版式，各自把那一格钉死；**判据仍然只有 `wants_detail` 一处**
    （不另写一套），接单页那条路一个字没动。
    """
    return render_contract_sheet(data, {**(values or {}), "detail_sheet": DETAIL_YES}, **kw)


def _write_formulas(ws, layout, pay_row: int, deposit, balance) -> dict:
    """合同那一张逐片列着的时候，面积、金额、合计、应结算货款写成 Excel 公式（2026-10-23 比对组组7，用户拍板
    「写公式，照员工的不足 0.5 按 0.5」）。员工开的合同：面积 `=MAX(B8*C8/1000000,0.5)*D8`、金额 `=E8*F8`、
    合计 `=SUM(E8:E18)` / `=SUM(G8:G18)`、应结算货款 `=G19-C20`。最低计费面积是本厂资料 `statement.min_area_m2`
    （程序算价用的是同一个数，`ai_form._contract_min_area`）。

    **公式算出来的必须就是程序已经写好的那个数**（`exports_piece_sheet.write_piece_formulas` 一格一格比），对不上的
    那一格照旧写数；合计只在每一片都成了公式时写 SUM，应结算货款只在合计成了公式、定金写着数时写减法。
    回 {公式格: 算好的值}，落盘之后写进文件（`bll/xlsx_cache`）。"""
    from openpyxl.utils import get_column_letter

    first, last = layout.group_row, layout.total_row - 1
    done = sheet.write_piece_formulas(ws, layout, first, last, min_area=company.statement_min_area())
    cached = dict(done.cached)
    totals = sheet.write_total_formulas(ws, layout, first, last, layout.total_row, done)
    cached.update(totals)
    amount_col = layout.cols.get("amount")
    total_ref = f"{get_column_letter(amount_col)}{layout.total_row}" if amount_col else ""
    if total_ref in totals and pay_row and deposit is not None and balance is not None:
        dep_cell = sheet.cell_after_label(ws, pay_row, "预付定金")
        bal_cell = sheet.cell_after_label(ws, pay_row, "应结算货款")
        if dep_cell is not None and bal_cell is not None and sheet.num_cell(dep_cell.value) is not None \
                and abs(float(dep_cell.value) - float(deposit)) < 0.005:
            value = totals[total_ref] - float(deposit)
            if abs(round(value, 2) - float(balance)) <= 0.01:
                bal_cell.value = f"={total_ref}-{dep_cell.coordinate}"
                bal_cell.number_format = sheet.NUMBER_FORMATS["amount"]
                cached[bal_cell.coordinate] = value
    return cached


def render_contract_flat_sheet(data: dict, values: dict, **kw):
    """加工承揽合同，**不附明细**——逐片尺寸直接列在合同这一张上（用户：「不带就等于
    所有信息写第一页上」）。真实单据两种都有，这一种是一两片玻璃时更常见的那种。"""
    return render_contract_sheet(data, {**(values or {}), "detail_sheet": DETAIL_NO}, **kw)


def render_contract_sheet(data: dict, values: dict, *,
                          out_path: str | Path | None = None,
                          missing: list[str] | None = None,
                          allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """把一份「取数结果」渲成加工承揽合同 xlsx。**不碰数据库、不登记档案。**

    `data` 的形状同 `bll/exports_order.collect_order_sheet` 的第一个返回值
    （customer / contract_no / order_date / delivery_date / items / total_* / …）；
    接单页那条路喂的是库里的单，格式页那条喂的是 qwen 从文件里读出来的字典
    （`bll/formats/ai_form.py`）——**两条路共用这一份渲染代码**，所以出来的是同一种版式。
    """
    require_price_permission()
    missing = list(missing or [])

    name = template_name()
    template = find_template(name)
    if template is None:
        raise ValueError(f"找不到合同模板「{name}」：仓库 templates/ 或数据盘 templates/ 里都没有。"
                         "（可以用 tools/make_xls_templates.py 从原版 Excel 重新生成。）")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了 Excel 版合同。") from exc

    values = dict(values or {})

    pieces = sheet.build_body_rows(data)
    if not pieces:
        # `allow_empty=True`：**没有明细也照样出，表体空着**（2026-09-18 用户「信息不全
        # 也需要能出一张填了一点但是没填完的表」）。缺省 False——接单页那条路没有明细
        # 就该当场拦住，那是「这一单还不能出单据」，不是「这份文件没读全」。
        if not allow_empty:
            raise ValueError("这一单名下既没有料单明细、也没有合同价档，"
                             "出不了逐片明细的加工承揽合同。")
        missing.append("没有逐片明细，表体整个是空的——这一份只填了抬头那几格，"
                       "空着的格子一个都没有补。")
    # 合同 + 明细（2026-09-14 用户「合同+明细是比较常见的形式」）：合同那张写
    # 「产品名称 + 具体尺寸见明细 + 汇总」，逐片尺寸挂到第二张「明细」上。
    # 只有料单明细才挂得出明细——手上只有合同价档（本来就是档位粒度）时没有逐片可挂。
    detail_template = find_template(detail_template_name())
    n_rows = sum(1 for r in pieces if r["kind"] == "piece")
    with_detail = wants_detail(values, rows=n_rows) and bool(data.get("items"))
    if with_detail and detail_template is None:
        with_detail = False
        missing.append(f"明细表（找不到模板「{detail_template_name()}」，这次只出了合同一张）")
    body = sheet.build_summary_rows(data) if with_detail else pieces

    requirements, has_req = sheet.build_requirements(data, values)
    if not has_req:
        missing.append("加工要求（合同上那一栏空着；下单信息也一项都没填）")

    filled, mode_missing = build_values(data, values, requirements)
    missing.extend(mode_missing)
    totals = {"qty": sheet.num_cell(data.get("total_qty")),
              "area": sheet.num_cell(data.get("total_area")),
              "amount": sheet.num_cell(data.get("total_amount"))}
    if totals["amount"] is None:
        missing.append("合计金额（有明细行没有价，合计不给）")

    wb = load_workbook(str(template))
    # 本厂那几格（厂名、地址、电话、收款账户、诉讼法院）**一打开就先填**：后面排版、按全文估
    # 「加工要求」栏行数看到的就是填好的字（2026-09-28，见 bll/company.py）
    company_filled = company.fill_workbook(wb)
    title = wb.active.title
    layout = sheet.locate(wb.active, what=_WHAT)
    reading = own_reading.Marks("合同")                 # 自带读法（2026-12-16，`bll/formats/own_reading`）
    out_layout = sheet.render_sheet(wb, wb.active, layout, body, totals, block_text=requirements, reading=reading)
    ws = wb[title]

    deposit, balance, deposit_said = money_with_default(data, values)
    pay_row = sheet.row_of(ws, "付款方式", start=out_layout.total_row)
    if pay_row:
        if deposit is None:
            missing.append("预付定金（合同上那一格空着）")
        elif not sheet.write_after_label(ws, pay_row, "预付定金", deposit):
            missing.append("预付定金（模板上找不到写数的格子）")
        if balance is None:
            missing.append("提(送)货前应结算货款（合计或定金缺一个，算不出来）")
        elif not sheet.write_after_label(ws, pay_row, "应结算货款", balance):
            missing.append("提(送)货前应结算货款（模板上找不到写数的格子）")
        sheet.mark_after_labels(reading, ws, pay_row, {"deposit": "预付定金", "balance": "应结算货款"})
        terms_row = sheet.row_of(ws, "备注", start=pay_row)
        if terms_row:
            reading.item(ws, terms_row, "terms", cell=1)

    formula_values = _write_formulas(ws, out_layout, pay_row, deposit, balance) if not with_detail else {}

    blank = sheet.fill_placeholders(ws, filled, reading=reading)
    reading.field_after_label(ws, "supplier", company.display_name(), before_row=sheet.header_rows(ws, out_layout)[0])
    labels = {
        "contract_no": "订单号", "customer": "需方", "order_date": "订货时间",
        "delivery_date": "交货时间", "customer_address": "需方地址", "customer_rep": "需方代表人",
        "customer_bank": "需方开户行", "customer_bank_account": "需方账号",
        "customer_tax_no": "需方税号", "customer_tel": "需方电话",
    }
    blank_labels: list[str] = []
    for key in blank:
        label = labels.get(key)
        if label and label not in blank_labels:
            blank_labels.append(label)
    if blank_labels:
        missing.append("合同上空着的：" + "、".join(blank_labels))

    if with_detail:
        _append_detail_sheet(wb, detail_template, pieces, totals, filled, requirements,
                             deposit, balance, missing, company_filled=company_filled, reading=reading)
    said = company_filled.note()
    if said:
        missing.append(said)

    if out_path is None:
        # 缺省产物名：日期 + 客户 + 项目 + 「合同」（`exports.doc_file_name`，2026-11-05 规则「输出文件命名规则」写进程序）
        out_path = _exports.doc_file_name("合同", sheet.text_of(data.get("customer")),
                                          sheet.text_of(data.get("project_name")),
                                          order_no=sheet.text_of(data.get("contract_no")))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    reading.write(wb)
    wb.save(str(out))
    if formula_values:
        # 公式格补上算好的值：手机 / 微信预览不算公式，不补那几格是空的（`bll/xlsx_cache` 文件头）
        from bll.xlsx_cache import fill_cached_values

        fill_cached_values(out, {title: formula_values})

    n_pieces = sum(1 for r in pieces if r["kind"] == "piece")
    groups = sum(1 for r in body if r["kind"] == "group")
    # 一行都没有的时候说「取自合同价档」是假话——那时哪儿都没取到（2026-09-18）
    source = "料单明细" if data.get("items") else "合同价档"
    where = f"（取自{source}）" if pieces else "（表体是空的：这份原件里没有可用的明细）"
    if with_detail and data.get("items") and data.get("contract_items"):
        # 汇总照合同原件的价档、逐片取自料单（2026-09-28，见 build_summary_rows）
        where = "（合同这一张照合同原件的价档，明细取自料单）"
    if with_detail:
        note = (f"已按模板「{template.name}」+「{detail_template.name}」生成一个工作簿两张表："
                f"合同写 {groups} 个产品的汇总（尺寸见明细），明细挂 {n_pieces} 行逐片"
                + where)
    else:
        note = (f"已按模板「{template.name}」生成，表体 {groups} 个产品 / {n_pieces} 行明细"
                + where)
    if data.get("priced_from_quote"):
        note += f"，其中 {data['priced_from_quote']} 片的价格取自最新一版报价"
    note += "。"
    if deposit_said:
        # 进 note 不进 missing：整理页那条路只摆 note（any_export.render_plan），单据上凭空多一笔钱必须说出来
        note += deposit_said
    return out, missing, note
