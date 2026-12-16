"""「导出订单」= 《锦绣前程玻璃有限责任公司订单》（Excel，逐片明细）。

拍板（2026-09-14 用户第二轮）
----------------------------
「**导出订单和导出合同是两回事，应该有两个键**。」并放进来空白原版 `订单.xls`。
在这之前 ERPF 的「导出订单」出的其实是**合同**（大合同 Word / 加工承揽合同 Excel），
名字和产物对不上。现在分开：

    导出订单 → 本模块（订单.xlsx）
    导出合同 → bll/exports_contract_xls.py（加工承揽合同）+ bll/exports_contract.py（大合同）

订单和合同差在哪（对 `docs/订单.xls` 与 `docs/合同.xls` 逐格比出来的）
--------------------------------------------------------------------
- 抬头：「锦绣前程玻璃有限责任公司订单」，**没有合同条款**（只有一句质量说明），
  也没有「请签字盖章回传」「供方 / 需方」落款——它是下给车间与客户确认的**订货单**，
  不是要双方盖章的合同。
- 表体多一个「序号」列，尺寸是两行表头（「规格」下面才是「高度（mm）/ 宽度（mm）」），
  面积那一列叫「平方米」不叫「面积/㎡」。**所以列位一律按表头文字认**，
  公共件在 `bll/exports_piece_sheet.py`。
- 表尾是「合计金额 / 预付订金 / 应付余额」一行 + 「业务经理 / 客户确认 / 制单人」一行。
  原件没写定金时预付订金空着、应付余额印合计（2026-10-20 拍板，只管订单，见 `money`）。
  数字写在标签**右边那一格**，不塞进标签文字里（原版就是这么排的）。
- 「制单人」原版里预印着一个真人姓名，模板生成时已清掉——改由表单 / `company.yaml` 的
  `default_agent` / 当前登录账号来填，都取不到就空着，**绝不留着别人的名字**（铁律 3）。

口径与合同那两种完全一致：取数只有一份（`exports_order.collect_order_sheet`）、
缺值空着并如实报、看价权限同一道闸门、生成后登记为交付物。
2026-10-11 铁律 12：缺项那一句只说模板上找不到写数的格子，「请手工填」那半句删了（同 exports_contract_xls）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll import company
from bll import exports as _exports
from bll import exports_piece_sheet as sheet
from bll.formats import own_reading
from bll.exports_contract import find_template, require_price_permission
from bll.exports_order import collect_order_sheet, zh_date

TEMPLATE_NAME = "订单.xlsx"
_WHAT = "订单"


def template_name() -> str:
    """模板文件名（config/forms.yaml 的 `order.template`，没写就用自带的那份）。"""
    from bll.config import load_forms_config

    try:
        cfg = (load_forms_config() or {}).get("order") or {}
    except Exception:                                   # noqa: BLE001
        cfg = {}
    return str(cfg.get("template") or "").strip() or TEMPLATE_NAME


def _preparer(values: dict, data: dict) -> str:
    """制单人：表单填的 → `config/company.yaml` 的 `default_agent`（经取数结果 `data` 带进来）
    → 登录公司账号时记下的中文姓名 → 空着。

    **绝不留原版里预印的那个人名**——那是别人的名字，印在自己开的单据上是编数（铁律 3）。
    **也不印登录名**（2026-10-14 真跑查出）：原先退到 `current_identity().username`，单机模式下那是「本机」，
    订单上印出「制单人：本机」；登录公司账号时是一串登录账号，也不是人名。只认 `display_name`
    （账号服务记下的中文姓名，单机与对不上号的一律空串），没有就空着。
    """
    text = sheet.text_of(values.get("preparer")) or sheet.text_of(data.get("preparer"))
    if text:
        return text
    try:
        from bll.auth.service import display_name

        return sheet.text_of(display_name())
    except Exception:                                   # noqa: BLE001 - 取不到就空着
        return ""


def build_values(data: dict, values: dict, requirements: str) -> dict[str, str]:
    """表单值 + 取数结果 → 模板占位符的值。"""
    v = {k: sheet.text_of(values.get(k)) for k in values or {}}
    return {
        "customer": v.get("customer") or sheet.text_of(data.get("customer")),
        "order_date": zh_date(v.get("order_date") or data.get("order_date"),
                              blank="    年    月    日"),
        "delivery_date": sheet.delivery_text(v, data),       # 与合同同一句（exports_piece_sheet）
        "requirements": requirements,
        "salesman": v.get("salesman") or sheet.text_of(data.get("manager")),
        "preparer": _preparer(values, data),
    }


def _numbered_requirements() -> bool:
    """本厂资料 `contract_wording.order_numbered`：订单上的加工要求编号写（`exports_piece_sheet.number_requirement_lines`）。
    读不出本厂资料就不编。"""
    try:
        from bll.formats.ai_form import _wording

        return _wording().get("order_numbered") is True
    except Exception:  # noqa: BLE001
        return False


def money(data: dict, values: dict) -> tuple[float | None, float | None, float | None]:
    """(合计金额, 预付订金, 应付余额)，单位元。算不出的那个就是 None，**绝不写 0**。

    原件没写预付定金时：预付订金那一格空着，**应付余额印合计**（没交定金就是全额应付）——
    2026-10-20 用户照比对组组7 员工开的订单拍板（员工那张印「¥0.00」与合计；四个选项里选的是
    「订单只填应付余额 = 合计，预付订金空着」）。**只管订单**；合同那两格照 2026-09-18 拍板都空着
    （`exports_contract_xls.money` 一个字没动）。合计本身算不出时三格照旧都空着——合计空着而
    余额印着，比两格都空更像一个真数（同 ai_form._totals 的口径）；原件写了定金的照旧 合计 − 定金。
    """
    from bll.exports_contract_xls import money as contract_money

    deposit, balance = contract_money(data, values)
    total = data.get("total_amount")
    total_f = round(float(total), 2) if total is not None else None
    if deposit is None and balance is None and total_f is not None:
        balance = total_f
    return (total_f, deposit, balance)


# ---------------------------------------------------------------- 入口

def render_order_xlsx(conn: sqlite3.Connection, order_id: int, values: dict, *,
                      out_path: str | Path | None = None) -> tuple[Path, list[str], str]:
    """出订单（Excel，逐片明细）。返回 (文件路径, 缺项中文列表, 说明)。

    带价单据：没有看价权限抛 PermissionError（中文）；数据问题抛 ValueError；写盘失败抛 OSError。

    这一层只做**取数与登记**；渲染在 `render_order_sheet`，那一半不碰库
    （2026-09-16 拆开，理由同 exports_contract_xls：格式页要拿一份「从文件里读出来的」
    数据渲同一份版式）。
    """
    require_price_permission()
    data, missing = collect_order_sheet(conn, order_id)
    out, missing, note = render_order_sheet(data, values, out_path=out_path, missing=missing)

    from bll.store.stores import register_export

    register_export(conn, out, order_id=int(order_id))
    return out, missing, note


def render_order_sheet(data: dict, values: dict, *,
                       out_path: str | Path | None = None,
                       missing: list[str] | None = None,
                       allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """把一份「取数结果」渲成订单 xlsx。**不碰数据库、不登记档案。**

    `allow_empty=True`：**没有明细也照样出，表体空着**（2026-09-18 用户「转格式的时候
    信息不全也需要能出一张填了一点但是没填完的表，不要直接不出了」）。
    缺省 False——接单页那条路（从库里那一单取数）没有明细就该当场拦住，
    那是「这一单还不能出单据」，不是「这份文件没读全」。空格子仍然空着，一个数都不补。
    """
    require_price_permission()
    missing = list(missing or [])

    name = template_name()
    template = find_template(name)
    if template is None:
        raise ValueError(f"找不到订单模板「{name}」：仓库 templates/ 或数据盘 templates/ 里都没有。"
                         "（可以用 tools/make_xls_templates.py 从原版 Excel 重新生成。）")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了 Excel 版订单。") from exc
    values = dict(values or {})

    body = sheet.build_body_rows(data)
    if not body:
        if not allow_empty:
            raise ValueError("这一单名下既没有料单明细、也没有合同价档，"
                             "出不了逐片明细的订单。")
        missing.append("没有逐片明细，表体整个是空的——这一份只填了抬头那几格，"
                       "空着的格子一个都没有补。")
    requirements, has_req = sheet.build_requirements(data, values)
    if _numbered_requirements():
        requirements = sheet.number_requirement_lines(requirements)
    if not has_req:
        missing.append("加工要求（订单上那一栏空着；下单信息也一项都没填）")

    filled = build_values(data, values, requirements)
    totals = {"qty": sheet.num_cell(data.get("total_qty")),
              "area": sheet.num_cell(data.get("total_area")),
              "amount": sheet.num_cell(data.get("total_amount"))}
    if totals["amount"] is None:
        missing.append("合计金额（有明细行没有价，合计不给）")

    wb = load_workbook(str(template))
    # 抬头的厂名**一打开就先填**（2026-09-28，见 bll/company.py）
    company_filled = company.fill_workbook(wb)
    layout = sheet.locate(wb.active, what=_WHAT)
    reading = own_reading.Marks("订单")                 # 自带读法（2026-12-16，`bll/formats/own_reading`）
    out_layout = sheet.render_sheet(wb, wb.active, layout, body, totals, block_text=requirements, reading=reading)
    ws = wb.active

    total_amount, deposit, balance = money(data, values)
    sum_row = sheet.row_of(ws, "合计金额", start=out_layout.total_row)
    if sum_row:
        for label, value, zh in (("合计金额", total_amount, "合计金额"),
                                 ("预付订金", deposit, "预付订金"),
                                 ("应付余额", balance, "应付余额")):
            if value is None:
                missing.append(f"{zh}（订单上那一格空着）")
            elif not sheet.write_after_label(ws, sum_row, label, value):
                missing.append(f"{zh}（模板上找不到写数的格子）")
        sheet.mark_after_labels(reading, ws, sum_row, {"deposit": "预付订金", "balance": "应付余额"})

    blank = sheet.fill_placeholders(ws, filled, reading=reading)
    labels = {"customer": "客户名称", "order_date": "订货日期", "delivery_date": "交货日期",
              "salesman": "业务经理", "preparer": "制单人"}
    blank_labels: list[str] = []
    for key in blank:
        label = labels.get(key)
        if label and label not in blank_labels:
            blank_labels.append(label)
    if blank_labels:
        missing.append("订单上空着的：" + "、".join(blank_labels))
    said = company_filled.note()
    if said:
        missing.append(said)

    if out_path is None:
        # 缺省产物名：日期 + 客户 + 项目 + 「订单」（`exports.doc_file_name`，2026-11-05 规则「输出文件命名规则」写进程序）
        out_path = _exports.doc_file_name("订单", sheet.text_of(data.get("customer")),
                                          sheet.text_of(data.get("project_name")),
                                          order_no=sheet.text_of(data.get("contract_no")))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    reading.write(wb)
    wb.save(str(out))

    pieces = sum(1 for r in body if r["kind"] == "piece")
    groups = sum(1 for r in body if r["kind"] == "group")
    # 一行都没有的时候说「取自合同价档」是假话——那时哪儿都没取到（2026-09-18）
    source = "料单明细" if data.get("items") else "合同价档"
    where = f"（取自{source}）" if body else "（表体是空的：这份原件里没有可用的明细）"
    note = (f"已按模板「{template.name}」生成，表体 {groups} 个产品 / {pieces} 行明细"
            + where)
    if data.get("priced_from_quote"):
        note += f"，其中 {data['priced_from_quote']} 片的价格取自最新一版报价"
    note += "。"
    return out, missing, note
