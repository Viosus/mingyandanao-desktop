"""老版 .xls 照原样搬进 openpyxl 的工作簿：字、字体、对齐、边框、底色、列宽行高、合并（2026-12-03，照 `tools/make_xls_templates._copy_sheet` 写的）。

给出单格式的标记用（`bll/formats/template_mark.py`：公司放进来的空白原件是 .xls 时先转成 xlsx 再标记，要连底色一起搬）。
工具那一份照旧不动：它要逐格复现随程序发的那几份模板（不带底色、线型只认到 hair），改它就是改随包模板。
`bll/excel/session.convert_xls_to_xlsx`（Excel 页「转成 xlsx」）不带边框，所以单据模板不用它。

两条踩过的坑原样留着：**加粗看 weight 不能只看 bold**（2026-09-18：xlrd 的 `font.bold` 是 BIFF 里早就不写的老标志位）；
**真实范围按「有值的格 + 合并区的列」算**（`订单.xls` 的 ncols 是 251，照它搬打出来一堆空白页）。纯 bll、零 Qt。
"""

from __future__ import annotations

BORDER_STYLES = {0: None, 1: "thin", 2: "medium", 3: "dashed", 4: "dotted",
                 5: "thick", 6: "double", 7: "hair", 8: "mediumDashed", 9: "dashDot",
                 10: "mediumDashDot", 11: "dashDotDot", 12: "mediumDashDotDot", 13: "slantDashDot"}
H_ALIGN = {0: None, 1: "left", 2: "center", 3: "right", 4: "fill", 5: "justify",
           6: "centerContinuous", 7: "distributed"}
V_ALIGN = {0: "top", 1: "center", 2: "bottom", 3: "justify", 4: "distributed"}


def cell_text(sheet, row: int, col: int) -> str:
    value = sheet.cell_value(row, col)
    if isinstance(value, float) and value == int(value):
        value = int(value)
    return "" if value is None else str(value)


def used_extent(sheet) -> tuple:
    """这张表真正用到的 (行数, 列数)：有值的格 + 合并区的列（见文件头）。"""
    rows = cols = 0
    for r in range(sheet.nrows):
        for c in range(sheet.ncols):
            # 只有空格的格子算空：`合同+明细.xls` 的明细表在 K34 留了一个空格，当真就会多出一整列
            if str(sheet.cell_value(r, c) or "").strip():
                rows = max(rows, r + 1)
                cols = max(cols, c + 1)
    # 合并区**只用来定列数**（「备注 / 加工要求」那一栏常常横跨两列、格子本身是空的）
    for _rlo, _rhi, _clo, chi in sheet.merged_cells:
        cols = max(cols, chi)
    return rows, cols


def _colour(book, idx) -> str:
    if idx is None or idx in (0x7FFF, 64, 65):
        return ""
    try:
        rgb = book.colour_map.get(idx)
    except Exception:  # noqa: BLE001
        return ""
    return "FF%02X%02X%02X" % tuple(rgb) if rgb else ""


def copy_cells(book, sheet, ws, nrows: int, ncols: int, *, clear=(), fills: bool = False) -> None:
    """格子：字（`clear` 里那几格留空）、字体、对齐、边框；`fills=True` 时连底色一起。"""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    clear = set(clear or ())
    for r in range(nrows):
        for c in range(ncols):
            text = "" if (r, c) in clear else cell_text(sheet, r, c)
            cell = ws.cell(row=r + 1, column=c + 1)
            cell.value = text or None
            xf = book.xf_list[sheet.cell_xf_index(r, c)]
            src_font = book.font_list[xf.font_index]
            cell.font = Font(name=src_font.name, size=src_font.height / 20.0,
                             bold=bool(src_font.bold) or src_font.weight >= 600,
                             italic=bool(src_font.italic),
                             underline="single" if src_font.underline_type else None)
            al = xf.alignment
            cell.alignment = Alignment(horizontal=H_ALIGN.get(al.hor_align),
                                       vertical=V_ALIGN.get(al.vert_align, "center"),
                                       wrap_text=bool(al.text_wrapped))
            bd = xf.border
            cell.border = Border(
                top=Side(style=BORDER_STYLES.get(bd.top_line_style)),
                bottom=Side(style=BORDER_STYLES.get(bd.bottom_line_style)),
                left=Side(style=BORDER_STYLES.get(bd.left_line_style)),
                right=Side(style=BORDER_STYLES.get(bd.right_line_style)))
            if fills:
                bg = getattr(xf, "background", None)
                if bg is not None and getattr(bg, "fill_pattern", 0) == 1:
                    rgb = _colour(book, bg.pattern_colour_index)
                    if rgb:
                        cell.fill = PatternFill(fill_type="solid", fgColor=rgb)


def copy_dims(sheet, ws, nrows: int, ncols: int) -> None:
    from openpyxl.utils import get_column_letter

    for c in range(ncols):
        info = sheet.colinfo_map.get(c)
        if info is not None:
            ws.column_dimensions[get_column_letter(c + 1)].width = info.width / 256.0
    for r in range(nrows):
        info = sheet.rowinfo_map.get(r)
        if info is not None and info.height:
            ws.row_dimensions[r + 1].height = info.height / 20.0


def copy_merges(sheet, ws, nrows: int, ncols: int, *, skip=()) -> None:
    skip = set(skip or ())
    for rlo, rhi, clo, chi in sorted(sheet.merged_cells):
        if (rlo, rhi, clo, chi) in skip or rlo >= nrows or clo >= ncols:
            continue
        ws.merge_cells(start_row=rlo + 1, start_column=clo + 1,
                       end_row=min(rhi, nrows), end_column=min(chi, ncols))


def workbook_from_xls(path) -> "object":
    """一份 .xls 整本搬成 openpyxl 的工作簿（每一张表、连底色）。读不了抛 ValueError（中文）。"""
    try:
        import xlrd
        from openpyxl import Workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少读写 Excel 的组件，转不了 .xls。") from exc
    try:
        book = xlrd.open_workbook(str(path), formatting_info=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("这份 .xls 读不出来，可能已损坏，或者其实不是 Excel 文件。") from exc
    wb = Workbook()
    wb.remove(wb.active)
    for sheet in book.sheets():
        ws = wb.create_sheet(title=sheet.name[:31] or "Sheet")
        nrows, ncols = used_extent(sheet)
        copy_cells(book, sheet, ws, nrows, ncols, fills=True)
        copy_dims(sheet, ws, nrows, ncols)
        copy_merges(sheet, ws, nrows, ncols)
    if not wb.worksheets:
        wb.create_sheet("Sheet")
    return wb
