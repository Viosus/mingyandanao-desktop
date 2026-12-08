"""《返利审批表》（Excel）：订单文件夹「返利明细」页签「下载」出的那一份（2026-12-07 用户第 6 条）。

模板 `templates/返利审批表.xlsx` 由 `tools/make_rebate_template.py` 从空白原版生成（客户、项目两格占位，样例数字清空）。
这一份只管**版式**：带出什么、人改了存哪儿、几格怎么算在 `bll/rebate_form.py`；这里把一张 `Rebate` 渲成 xlsx，
不碰库、不登记（下载 = 另存为，不进这一单的档案）。

版式（照厂里填好的那两份）
------------------------
- 表头以上原样搬（标题、客户名称、项目名称）；
- 表体一行一片（或同尺寸的几片），行数随这一单变；**产品名称同一种、挨着的几行并成一格**；
- 结算面积、返利总计、合计**写成公式**：结算面积 `=ROUND(MAX(ROUND(高*宽/1000000,4),最低计费面积)*数量,4)`（没配最低计费面积就不套
  MAX），返利总计 `=IF(返利单价="","",结算面积*返利单价)`（不取整，显示两位）；宽高数量没写全那一行面积、总计都空着、不写公式
  （空格子在公式里当 0，会算出一个假面积）；有一行缺那一样，那一列的合计就空着（半真半假的合计比空着危险，铁律 3）。
  公式格的算好的值也写进文件（`bll/xlsx_cache`：手机 / 微信预览与 `data_only` 读不算公式）；
- 合计行与三行审批意见整体下移。
"""

from __future__ import annotations

import re
from pathlib import Path

from bll import exports_piece_sheet as sheet
from bll.exports_contract import find_template, require_price_permission
from bll.numfmt import fmt_num

TEMPLATE_NAME = "返利审批表.xlsx"
TITLE = "返利审批表"
_WHAT = "返利审批表"
#: 表体一行最矮多高（磅）、一行字大约是字号的几倍高（版式估算，不是业务参数）
_ROW_MIN = 20.0
_LINE_PT = 1.3
#: 列角色 → 表头文字（按表头文字认列）
_COL_WORDS = (("product", "产品名称"), ("height", "高度"), ("width", "宽度"), ("qty", "数量"),
              ("area", "结算面积"), ("contract_price", "合同单价"), ("rebate_price", "返利单价"),
              ("total", "返利总计"))
_HEAD_SCAN_ROWS = 10


def _letter(col: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(col)


def _locate(ws) -> tuple[int, int, dict]:
    """(表头行, 合计行, {列角色: 列号})；模板被改坏了抛 ValueError（中文）。"""
    head = 0
    for r in range(1, min(ws.max_row, _HEAD_SCAN_ROWS) + 1):
        if sheet.squash(ws.cell(row=r, column=1).value) == "产品名称":
            head = r
            break
    if not head:
        raise ValueError(f"{_WHAT}的模板里找不到表头「产品名称」那一行。")
    cols: dict[str, int] = {}
    for c in range(1, ws.max_column + 1):
        text = sheet.squash(ws.cell(row=head, column=c).value)
        for role, word in _COL_WORDS:
            if role not in cols and text == word:
                cols[role] = c
    for role, word in _COL_WORDS:
        if role not in cols:
            raise ValueError(f"{_WHAT}的模板表头里找不到「{word}」那一列。")
    total = 0
    for r in range(head + 1, ws.max_row + 1):
        if sheet.squash(ws.cell(row=r, column=1).value) == "合计":
            total = r
            break
    if total <= head + 1:
        raise ValueError(f"{_WHAT}的模板里找不到「合计」行。")
    return head, total, cols


def _num(text):
    """格子里的字 → 写进 Excel 的数（认不出照原样写字；空着 None）。"""
    s = str(text or "").strip().replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        return str(text).strip()
    return int(f) if f.is_integer() else f


def _area_formula(r: int, cols: dict, min_area) -> str:
    h, w, q = (f"{_letter(cols[k])}{r}" for k in ("height", "width", "qty"))
    one = f"ROUND({h}*{w}/1000000,4)"
    if min_area:
        one = f"MAX({one},{fmt_num(float(min_area), 4)})"
    return f"=ROUND({one}*{q},4)"


def render_rebate(rebate, *, out_path: str | Path | None = None) -> tuple[Path, str]:
    """把一张返利审批表（`rebate_form.Rebate`）渲成 xlsx。返回 (文件路径, 说明)。

    带价单据：没有看价权限抛 PermissionError；模板找不到 / 被改坏抛 ValueError；写盘失败抛 OSError。"""
    from bll import rebate_form

    require_price_permission()
    template = find_template(TEMPLATE_NAME)
    if template is None:
        raise ValueError(f"找不到返利审批表模板「{TEMPLATE_NAME}」：仓库 templates/ 或数据盘 templates/ 里都没有。")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了返利审批表。") from exc

    rows = [r for r in rebate.rows if any(getattr(r, k) for k in rebate_form.EDITABLE)]
    wb = load_workbook(str(template))
    src = wb.active
    head, total, cols = _locate(src)
    ncols = src.max_column
    body0 = head + 1
    n_body = max(1, len(rows))                       # 一行都没有也留一行空的（同空白原版）
    offset = n_body - (total - body0)

    dst = wb.create_sheet("__out__")
    for r in range(1, body0):                        # 表头以上原样搬
        for c in range(1, ncols + 1):
            sheet._copy_cell(src.cell(row=r, column=c), dst.cell(row=r, column=c))  # noqa: SLF001 - 同一份搬法
        if src.row_dimensions[r].height:
            dst.row_dimensions[r].height = src.row_dimensions[r].height

    body_font = float(src.cell(row=body0, column=cols["product"]).font.size or 11.0)
    line = max(13.0, body_font * _LINE_PT)
    name_chars = max(4.0, sheet.merged_width(src, cols["product"], cols["product"]) * 0.85 / 2.0)
    cached: dict[str, float] = {}
    a_col, t_col, g_col = _letter(cols["area"]), _letter(cols["total"]), _letter(cols["rebate_price"])
    sized = priced = bool(rows)
    # 合计照 `rebate_form.totals` 那一份（Decimal 加，别拿浮点一格格累加：7.7259 会成 7.725899999999999）
    qty_total, area_total, money_total = rebate_form.totals(rebate)
    for i in range(n_body):
        r = body0 + i
        for c in range(1, ncols + 1):
            sheet._blank_like(src.cell(row=body0, column=c), dst.cell(row=r, column=c))  # noqa: SLF001
        dst.row_dimensions[r].height = _ROW_MIN
        if i >= len(rows):
            continue
        row = rows[i]
        for role in ("height", "width", "qty", "contract_price", "rebate_price"):
            dst.cell(row=r, column=cols[role]).value = _num(getattr(row, role))
        exact_area = rebate_form.area(row, rebate.min_area)
        if exact_area is None:
            sized = priced = False
            continue
        dst.cell(row=r, column=cols["area"]).value = _area_formula(r, cols, rebate.min_area)
        cached[f"{a_col}{r}"] = float(exact_area)
        dst.cell(row=r, column=cols["total"]).value = f'=IF({g_col}{r}="","",{a_col}{r}*{g_col}{r})'
        money = rebate_form.rebate_total(row, rebate.min_area)
        if money is None:
            priced = False
        else:
            cached[f"{t_col}{r}"] = float(money)

    groups = rebate_form.groups(rows)
    for start, n in groups:                          # 产品名称同一种、挨着的几行并成一格
        r0 = body0 + start
        dst.cell(row=r0, column=cols["product"]).value = rows[start].product or None
        need = sheet.block_lines(rows[start].product, name_chars) * line + 6.0
        have = n * _ROW_MIN
        if have < need:
            add = (need - have) / n
            for k in range(n):
                dst.row_dimensions[r0 + k].height = round(_ROW_MIN + add, 1)
        if n > 1:
            dst.merge_cells(start_row=r0, start_column=cols["product"], end_row=r0 + n - 1,
                            end_column=cols["product"])

    for r in range(total, src.max_row + 1):          # 合计行与审批意见整体下移
        for c in range(1, ncols + 1):
            sheet._copy_cell(src.cell(row=r, column=c), dst.cell(row=r + offset, column=c))  # noqa: SLF001
        if src.row_dimensions[r].height:
            dst.row_dimensions[r + offset].height = src.row_dimensions[r].height
    total_row = total + offset
    last_body = body0 + n_body - 1
    if qty_total is not None:
        dst.cell(row=total_row, column=cols["qty"]).value = _num(str(qty_total))
    if sized and area_total is not None:
        dst.cell(row=total_row, column=cols["area"]).value = f"=SUM({a_col}{body0}:{a_col}{last_body})"
        cached[f"{a_col}{total_row}"] = float(area_total)
        dst.cell(row=total_row, column=cols["total"]).value = (
            f'=IF(COUNTBLANK({g_col}{body0}:{g_col}{last_body})>0,"",SUM({t_col}{body0}:{t_col}{last_body}))')
        if priced and money_total is not None:
            cached[f"{t_col}{total_row}"] = float(money_total)

    def shift(row: int) -> int:
        return row + offset if row >= total else row

    for rng in list(src.merged_cells.ranges):
        if body0 <= rng.min_row < total:
            continue
        dst.merge_cells(start_row=shift(rng.min_row), start_column=rng.min_col,
                        end_row=shift(rng.max_row), end_column=rng.max_col)
    for c in range(1, ncols + 1):
        dim = src.column_dimensions.get(_letter(c))
        if dim is not None and dim.width:
            dst.column_dimensions[_letter(c)].width = dim.width
    dst.page_setup.orientation = src.page_setup.orientation
    dst.page_setup.paperSize = src.page_setup.paperSize
    dst.page_setup.fitToWidth = src.page_setup.fitToWidth
    dst.page_setup.fitToHeight = src.page_setup.fitToHeight
    if src.sheet_properties.pageSetUpPr is not None:
        dst.sheet_properties.pageSetUpPr.fitToPage = src.sheet_properties.pageSetUpPr.fitToPage
    for attr in ("left", "right", "top", "bottom", "header", "footer"):
        setattr(dst.page_margins, attr, getattr(src.page_margins, attr))
    dst.print_title_rows = f"{head}:{head}"
    dst.print_area = f"A1:{_letter(ncols)}{src.max_row + offset}"
    title = src.title
    wb.remove(src)
    dst.title = title

    sheet.fill_placeholders(dst, {"customer": rebate.customer, "project": rebate.project})
    if out_path is None:
        from bll.exports import export_root, fresh_path

        out_path = fresh_path(Path(export_root()) / f"{file_stem(rebate.customer, rebate.project)}.xlsx")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    if cached:
        from bll.xlsx_cache import fill_cached_values

        fill_cached_values(out, {title: cached})
    return out, f"已出返利审批表：{len(groups)} 种产品 / {len(rows)} 行。"


def file_stem(customer: str = "", project: str = "") -> str:
    """文件名（不带后缀）：两位年月日 + 项目（没有项目写客户）+ 「返利审批表」（厂里那两份就这么起：`261128武清示范区返利审批表`）。"""
    from bll import clock

    who = re.sub(r'[\\/:*?"<>|\s]+', "", str(project or customer or ""))[:40]
    return f"{clock.now().strftime('%y%m%d')}{who}{TITLE}"


__all__ = ["TEMPLATE_NAME", "TITLE", "render_rebate", "file_stem"]
