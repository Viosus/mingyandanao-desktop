"""Excel 料单读法里**不归模型认**的那几样（xls / xlsx，xlrd==1.2.0 读取）。

2026-12-15 第三笔起表格「哪一列、哪一行是什么」只在 `bll/formats/column_map` + `bll/formats/table_rows`（模型认、程序照它取数、
同一种表头记下来只问一次）：客户的料单（第二笔删了这里的客户词表 `_HEADER_KEYS`）、厂里自己开的逐片表体（第三笔删了
`piece_table.find_piece_table` 那条读法与分流用的 `_customer_sheet`、`_parse_piece_sheet`、`parse_material_list`）一律经它。
这里只剩：
- `read_by_formats`：知识库「单据格式」认得出的（`bll/parsers/format_sheet`，南玻生产加工单、旗滨……厂里自己写的读法）；
  `column_map.read_material` 第 0 步；
- 几样两边共用的：`_price_by_formula` 认没有表头的单价列（组12）、`_uncached_formula_warning` 公式没缓存值的提醒、
  `_cell_text` / `_cell_num`。

坑：xlrd>=2.0 不再支持 .xls，本工程锁定 xlrd==1.2.0；文件路径含中文，xlrd.open_workbook
接受 str 路径无碍（内部 open()），勿用 cv2 式字节流绕行。
"""

from __future__ import annotations

import re
from pathlib import Path

import xlrd

from bll.numfmt import cell_text
from schemas.order import MaterialLine, MaterialList


def _cell_text(sheet: xlrd.sheet.Sheet, r: int, c: int) -> str:
    """取单元格文本；数字单元格转字符串（整数去掉 .0），空/越界返回空串。

    数字格转文字走 `bll/numfmt.cell_text`（2026-10-04，这一波收成的那一份）：原先是 `str(浮点)`，
    公式算出来的格子带着浮点噪声（4653.799999999999）进了编号、备注这些文字列。
    """
    if c >= sheet.ncols or r >= sheet.nrows:
        return ""
    cell = sheet.cell(r, c)
    if cell.ctype == xlrd.XL_CELL_TEXT:
        return str(cell.value).strip()
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return cell_text(float(cell.value))
    return ""


def _cell_num(sheet: xlrd.sheet.Sheet, r: int, c: int) -> float | None:
    """取数字单元格的 float 原值；非数字返回 None（缺值如实留空，不编数）。"""
    if c >= sheet.ncols or r >= sheet.nrows:
        return None
    cell = sheet.cell(r, c)
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return float(cell.value)
    return None


#: 「=K3*H3」「=$K$3*H3」：两个格子相乘（金额 = 单价 × 面积）
_MUL_FORMULA_RE = re.compile(r"^=\s*\$?([A-Z]{1,3})\$?(\d+)\s*\*\s*\$?([A-Z]{1,3})\$?(\d+)\s*$")


def _price_by_formula(sheet: xlrd.sheet.Sheet, path: str, header_row: int, first_row: int, cols: dict[str, int],
                      lines: list[MaterialLine], line_rows: list[int]) -> int | None:
    """表头里没有「单价」，却有一列表头空着的数，而且每一行都有一格写明「金额 = 这一列 × 面积合计」：这一列就是单价
    （2026-12-03 比对组组12「玻璃明细」：K 列 550 / 490 没有表头，L 列每一行 `=K3*H3`、H 列是「面积合计」）。

    认法只有两种，**一样都不猜**：
    - xlsx 里有公式原文：每一行明细都有一格公式正好是「这一列这一行 × 面积合计那一列这一行」，而且每一行是同一列、同一个乘数；
    - 公式有算好的值（xls、Excel 存过的 xlsx）：两行以上、每一行「这一列 × 面积合计」都等于另一列写着的数（差不过两分），
      而且只有一列对得上。
    认出来就把每一行的单价填成那一格写着的数；按算好的值认的，写着积的那一列也是这一行原件写着的金额。认不出回 None，表照原样。
    """
    area_c = cols.get("total_area_m2")
    if area_c is None or not lines or len(lines) != len(line_rows):
        return None
    taken = set(cols.values())
    head_rows = [header_row] + ([first_row - 1] if first_row - 1 > header_row else [])
    cands = [c for c in range(sheet.ncols)
             if c not in taken and all(not _cell_text(sheet, hr, c) for hr in head_rows)
             and all((_cell_num(sheet, r, c) or 0) > 0 for r in line_rows)]
    if not cands:
        return None
    amounts: list[float] | None = None
    price_c = _price_col_from_formulas(path, sheet.name, area_c, cands, line_rows)
    if price_c is None:
        price_c, amounts = _price_col_from_values(sheet, area_c, cands, taken, line_rows)
    if price_c is None:
        return None
    for i, (ln, r) in enumerate(zip(lines, line_rows)):
        ln.unit_price = _cell_num(sheet, r, price_c)
        if amounts is not None:
            ln.amount = amounts[i]
    return price_c


def _price_col_from_formulas(path: str, sheet_name: str, area_c: int, cands: list[int],
                             line_rows: list[int]) -> int | None:
    """xlsx 里每一行明细都有同一列的一格公式「=候选列 × 面积合计」：回那一个候选列（0 起）；不是 xlsx、读不了、对不齐回 None。"""
    p = Path(str(path))
    try:
        with open(p, "rb") as f:
            if f.read(4) != b"PK\x03\x04":
                return None
        from openpyxl import load_workbook
        from openpyxl.utils import column_index_from_string

        wb = load_workbook(str(p), data_only=False)
    except Exception:  # noqa: BLE001 - 读不了公式就不认，表照原样
        return None
    try:
        if sheet_name not in wb.sheetnames:
            return None
        ws = wb[sheet_name]
        pairs: set[tuple[int, int]] = set()
        for r in line_rows:
            row_pairs: set[tuple[int, int]] = set()
            for c in range(1, (ws.max_column or 0) + 1):
                value = ws.cell(r + 1, c).value
                m = _MUL_FORMULA_RE.match(value) if isinstance(value, str) else None
                if m is None or int(m.group(2)) != r + 1 or int(m.group(4)) != r + 1:
                    continue
                a, b = column_index_from_string(m.group(1)) - 1, column_index_from_string(m.group(3)) - 1
                for x, y in ((a, b), (b, a)):
                    if y == area_c and x in cands:
                        row_pairs.add((x, c - 1))
            if not row_pairs:
                return None
            pairs = row_pairs if not pairs else pairs & row_pairs
            if not pairs:
                return None
        prices = {x for x, _amount_c in pairs}
        return prices.pop() if len(prices) == 1 else None
    finally:
        wb.close()


def _price_col_from_values(sheet: xlrd.sheet.Sheet, area_c: int, cands: list[int], taken: set[int],
                           line_rows: list[int]) -> tuple[int | None, list[float] | None]:
    """两行以上、每一行「候选列 × 面积合计」都等于另一列写着的数：回 (那一个候选列, 每一行写着的金额)；不止一种对得上、对不上回 (None, None)。"""
    if len(line_rows) < 2:
        return None, None
    found: list[tuple[int, int]] = []
    for x in cands:
        for y in range(sheet.ncols):
            if y in (x, area_c) or y in taken:
                continue
            ok = True
            for r in line_rows:
                price, area, amount = _cell_num(sheet, r, x), _cell_num(sheet, r, area_c), _cell_num(sheet, r, y)
                if price is None or area is None or amount is None or abs(price * area - amount) > max(0.02, 0.0005 * abs(amount)):
                    ok = False
                    break
            if ok:
                found.append((x, y))
    if len({x for x, _y in found}) != 1 or len(found) != 1:
        return None, None
    x, y = found[0]
    return x, [float(_cell_num(sheet, r, y)) for r in line_rows]


def read_by_formats(path: str) -> MaterialList:
    """照知识库「单据格式」读一份 Excel 单据的逐片明细（`bll/parsers/format_sheet`，2026-11-29 南玻的生产加工单：编号在「标签」、
    尺寸在「产品规格」一格里写成「宽*高」、一张工作表里摞着好几张加工单）。认不上哪一页、读不出一行就交回空的。
    公式格没有缓存值照实写进 `warnings`；合计对不上由 `column_map` 判（同照列读的那条路）。解析不出的字段留契约默认值，绝不编数。"""
    from bll.check.table_read import _xls_open
    from bll.parsers import format_sheet

    book = _xls_open(path)
    result = MaterialList(source_file=str(path))
    got = format_sheet.read_book(book, path)
    if got.blocks:
        result.sheets = got.sheets()
        result.project_name = got.first("project")
        # 逐行读出了单价就是带价版（旗滨「汇总」那一列补进来的，2026-12-07）
        result.has_price = any(ln.unit_price is not None for ln in got.lines)
        result.warnings.extend(got.notes)
    warn = _uncached_formula_warning(path, result)
    if warn:
        result.warnings.append(warn)
    return result


def _uncached_formula_warning(path: str, ml: MaterialList, unsized: dict[int, bool] | None = None, *,
                              rows_of=None) -> str:
    """公式格没有缓存值时提醒用户（2026-08-30 实测抓到的静默失真）。

    有些程序生成的 xlsx 里公式格只有公式没有算好的值（`<f>` 有、`<v>` 没有）。
    xlrd 对这种格返回空（ctype=0），于是单件面积/总面积悄悄读成 None，
    导入却报「已入库」——数字丢了还不知道。openpyxl(data_only=True) 同样读不出，
    **两个库都救不了没缓存值的文件**，唯一的办法是用 Excel/WPS 重新保存一次。

    所以这里只做两件事：确认文件里真有没算好值的公式格（`column_map._uncached_cells`，只此一份数法）、确认解析结果
    真缺了数，两个都成立才提醒。判不了（不是 zip 格式、openpyxl 读不了）就不提醒，不吓人。

    `rows_of(料单行)`：这一行在表上的位置 [(工作表名, 行)]（0 起）。给了就逐行核——缺数的那一行上有没算好值的公式格
    才数它（「因此缺失」得是真的；按行不按列：整列没值的面积列在核列那一步就被剔掉了，列号拿不到）；不给（单据格式那条路，
    不知道行在哪）照整份文件判。
    """
    # 单件面积、总面积**两个都没有**才算缺（2026-10-19：厂里逐片表体那种版式本来就只有总面积一列，
    # 原先把每一行都数成缺、只要工作簿别的页上有公式格就冒这句假话）
    # `unsized` 里那几行（核对框那一读收的、排在合计下面的玻璃，表上本来就空着，不是公式没缓存值）不算。
    # 2026-12-15 第三笔起公式格只数**没有算好的值**的，照表的那条路逐行核到格（原先有值的公式格也数，于是没写宽高的行
    # 只好整个排除；认行交给模型之后，宽高格因公式没值而空着的行也被模型说成「没写全宽高的玻璃」，整个排除会把真该说的
    # 吞掉；不排除、只按整份判，又会把真空着的格子说成公式没值——组4 玻璃幕墙那 25 个公式格其实全有值）
    unsized = unsized or {}
    short = [ln for sheet in ml.sheets for ln in sheet.lines
             if id(ln) not in unsized and ((ln.piece_area_m2 is None and ln.total_area_m2 is None)
                                           or ln.width_mm is None or ln.height_mm is None)]
    if not short:
        return ""
    from bll.formats.column_map import _uncached_cells  # noqa: PLC2701 - 同一个数法

    cells = _uncached_cells(Path(str(path)))
    n_formula = sum(len(v) for v in cells.values())
    if not n_formula:
        return ""
    rows = {name: {r for r, _c in got} for name, got in cells.items()}
    missing = len(short) if rows_of is None else sum(
        1 for ln in short if any(r in rows.get(name, ()) for name, r in rows_of(ln)))
    if not missing:
        return ""
    # 只说原因（2026-11-09 复核 sheets-11，铁律 12）：原先句尾还接了一句教人怎么重存再导的下一步，删了
    return (f"这份表里有 {n_formula} 个公式格没有算好的值，读出来是空的"
            f"（{missing} 行的宽/高/面积因此缺失）。")
