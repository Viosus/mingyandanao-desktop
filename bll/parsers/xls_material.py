"""Excel 料单的**固定版式**读法（xls / xlsx，xlrd==1.2.0 读取）：厂里自己开的逐片表体、知识库「单据格式」认得出的。

2026-12-15 第二笔起这里**不读客户的料单**：客户的表头「哪一列是什么」只在 `bll/formats/column_map`（模型认表头、
程序照它读并自检、同一种表头记下来只问一次）。原先这里按一张词表（`_HEADER_KEYS`：「玻璃编号」「宽度」打头……）
找客户料单的列、碰上一种新写法就加一个词（组12 的「规格型号」「单块面积」、单行表头、多工作表接着写……），整套删了；
留下的只有分流（`_customer_sheet`：一张像客户料单就整份交回空的，交给 `column_map`）与几样两边共用的
（`_price_by_formula` 认没有表头的单价列、`_uncached_formula_warning` 公式没缓存值的提醒、`_cell_text` / `_cell_num`）。

读哪几种（`parse_material_list`）：
- 厂里逐片表体（`bll/parsers/piece_table.find_piece_table`）：锦绣前程订单、加工承揽合同表体、委外单、下单汇总……
  面积列是该行总面积，附加计费不进明细、记进表尾备注，钱进 `MaterialSheet` 那几格；
- 上面一行都没读出：照知识库「单据格式」读（`bll/parsers/format_sheet`，南玻生产加工单、旗滨……）。
- 逐行面积合不上表内「合计」、公式格没有缓存值，照实写进 `warnings`。

谁调：`column_map.read_material` 第 0 步（导入、整理、核对框、合同逐片、备注回填、报价都经它）。直接调这里的只剩
「本来就只认固定版式」的地方。

坑：xlrd>=2.0 不再支持 .xls，本工程锁定 xlrd==1.2.0；文件路径含中文，xlrd.open_workbook
接受 str 路径无碍（内部 open()），勿用 cv2 式字节流绕行。
"""

from __future__ import annotations

import re
from pathlib import Path

import xlrd

from bll.numfmt import cell_text, fmt_num
from schemas.order import ContractExtraRow, MaterialLine, MaterialList, MaterialSheet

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


def _customer_sheet(sheet: xlrd.sheet.Sheet) -> bool:
    """这一张像不像客户的料单（前 10 行里有一行写着「序号」、又有一格带「玻璃编号」）。**只分流、不认列**：
    像的整份交给 `bll/formats/column_map`（模型认表头、程序照它读），这里不读它——厂里逐片表体那一套（`piece_table`）
    的表头词表很宽，冠鲁那种客户料单照它也读得出几列，却把总面积、图号读丢，自检查不出来（2026-12-15）。"""
    for r in range(min(sheet.nrows, 10)):
        texts = [re.sub(r"\s+", "", _cell_text(sheet, r, c)) for c in range(sheet.ncols)]
        if "序号" in texts and any("玻璃编号" in t for t in texts):
            return True
    return False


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


def parse_material_list(path: str, *, with_unsized: bool = False, all_fees: bool = False) -> MaterialList:
    """照**固定版式**读一份 Excel 料单（可能多表）为 MaterialList：厂里自己开的逐片表体（`_parse_piece_sheet`）、
    知识库「单据格式」认得出的（`format_sheet`）。解析不出的字段留契约默认值，绝不编数。

    **客户的料单这里不读**（2026-12-15 第二笔）：有一张像客户料单的（`_customer_sheet`）整份交回空的。客户的表头一律经
    `bll/formats/column_map.read_material`（固定版式照这里读 → 记下的表头 → 问一次模型 → 程序照列读、自检）；导入、整理、
    核对框、合同逐片、备注回填、报价都走它。原先这里按一张词表（`_HEADER_KEYS`）找客户的列，碰上一种新写法就加一个词，删了。

    `with_unsized`（2026-11-09 复核 sheets-1，**只有核对框读 Excel 时传 True**，经 `column_map.read_material(with_unsized=True)`）：
    厂里逐片表体版式里「有玻璃编号、数量是正整数、宽高都空着」的行（武清员工尺寸表把 11 片
    S 弧排在「合计」下面、宽高空着）也收成料单行，按它在表里原来的位置，同一行写着的面积 / 单价 / 金额照读——
    不收的话图纸上这几片在核对报告里就成了「料单里没有」。只写了宽、或只写了高的行同样收，读到的那一格照留
    （2026-11-09 第二轮）。排在「合计」「总计」下面、宽高写全了的行也收（宽高照留，不拿去跟合计对账），宽高写成
    「约1200」「1200mm」的那一格认出数来（2026-11-09 第三轮，`piece_table._size_text`）。缺省 False：
    导入、整理页转合同 / 订单 / 对账单、报价、收件箱读的料单不多出这几种行，合计面积、件数、收件箱缺项照旧。

    `all_fees`（2026-11-24，导入、重解析与核对框这么传）：厂里开的订单 / 对账单那种逐片表体上、
    今天那一条认不出的附加计费（「运费 | | 7500」「木箱 | 300元/个 | 600」，`bll/parsers/extra_rows`）也收进
    `MaterialSheet.extras`；表尾的合计金额、预付订金、应付余额缺省读法本来就读，照旧进 `MaterialSheet` 那几格。
    `lines`、表尾备注（含「附加计费：…」那几句）两种读法逐字一样。
    """
    # 带格式信息打开（2026-10-16）：新华强委外单把单价写在「小计」行、名字只在显示格式里（`[$单价:-0804]0.00`），
    # `piece_table._read_subtotal_row` 靠它认；个别老文件读不了格式信息就退回不带的（照旧读，只是认不出那几格）
    from bll.check.table_read import _xls_open
    from bll.formats.sheet_pick import keep

    book = _xls_open(path)
    result = MaterialList(source_file=str(path))
    #: 这一次收进来的没写宽高的行：id(料单行) → 它是不是排在「合计」下面（2026-11-09 复核 sheets-8：两条提醒只排除这几行，
    #: 不按「宽高面积都空」判——客户料单里宽高面积全是没缓存值的公式那几行也是全空，原先提醒被一起关掉了）
    unsized: dict[int, bool] = {}
    sheets = [s for s in book.sheets() if keep(path, s.name)]    # 文件框里没勾的那几张不读（2026-10-21，`sheet_pick`）
    if any(_customer_sheet(s) for s in sheets):
        return result
    for sheet in sheets:
        parsed = _parse_piece_sheet(sheet, unsized=unsized if with_unsized else None, all_fees=all_fees)
        if parsed is None:
            continue
        ms, sheet_has_price = parsed
        result.sheets.append(ms)
        if sheet_has_price:
            result.has_price = True
        if not result.project_name and ms.project_name:
            result.project_name = ms.project_name

    if not any(s.lines for s in result.sheets):
        # 逐片表体一行都没读出来：照知识库「单据格式」里这家单据的读法读（2026-11-29，南玻的生产加工单：编号在「标签」、
        # 尺寸在「产品规格」一格里写成「宽*高」、一张工作表里摞着好几张加工单，`bll/parsers/format_sheet.py`）。
        # 认不上哪一页、读不出一行就照旧交回空的
        from bll.parsers import format_sheet

        got = format_sheet.read_book(book, path)
        if got.blocks:
            result.sheets = got.sheets()
            result.project_name = result.project_name or got.first("project")
            # 逐行读出了单价就是带价版（旗滨「汇总」那一列补进来的，2026-12-07）
            result.has_price = result.has_price or any(ln.unit_price is not None for ln in got.lines)
            result.warnings.extend(got.notes)

    warn = _uncached_formula_warning(path, result, unsized)
    if warn:
        result.warnings.append(warn)
    result.warnings.extend(_total_mismatch_warnings(result, unsized))
    return result


def _parse_piece_sheet(sheet: xlrd.sheet.Sheet, *,
                       unsized: dict[int, bool] | None = None,
                       all_fees: bool = False) -> tuple[MaterialSheet, bool] | None:
    """兜底：按「逐片明细表体」读一张表（厂里自己开的订单 / 加工承揽合同版式）。

    2026-09-07 补：原先客户料单那条读法认的表头必须有「玻璃编号」（2026-12-15 起客户料单归 `column_map`）。
    厂里自己开给客户的「锦绣前程玻璃有限责任公司订单」表头只写「编号」、明细行连序号
    都不填，整张表因此被判「不是料单」，真实单据 `26.8.17廊坊顺捷.xls` 一行都读不出来。
    版式细节与判据见 `bll/parsers/xls_piece_table.py` 文件头。

    面积列在这种版式里是**该行总面积**（数量已乘进去），故落 total_area_m2；
    单片面积源表没有，留空不算（铁律 3）。附加计费行（调弧/成品孔/成品夹按个计价）
    不是玻璃明细，不进 lines——它们按个/按米算钱，混进按平方的明细里会算错账；
    这里如实记进表尾备注，钱的部分由合同那条路收。

    `unsized` 给了（`parse_material_list(with_unsized=True)`，只有核对框这么传）：表上写了编号和数量、宽高空着
    （或只写了一格，2026-11-09 第二轮；或排在合计下面、宽高写全了，2026-11-09 第三轮）的那几行（`PieceTable.unsized`）
    也收成料单行，插回它在表里原来的位置（2026-11-09 复核 sheets-5），收了哪几行记进 `unsized`。
    """
    from bll.parsers.piece_table import PieceRow, find_piece_table

    table = find_piece_table(sheet, all_fees=all_fees)
    if table is None or not table.rows:
        return None

    def line_of(row: PieceRow) -> MaterialLine:
        return MaterialLine(
            seq=row.seq,
            glass_no=row.glass_no,
            product_config=row.product_config,
            width_mm=row.width_mm,
            height_mm=row.height_mm,
            qty=row.qty,
            total_area_m2=row.total_area_m2,
            unit_price=row.unit_price,
            # 原件这一行写着的金额（2026-09-28）：格式页直接读表出单据时要用原件的数，
            # 不能拿面积 × 单价重算（四舍五入差几分也是改了客户的单据）
            amount=row.amount,
            remark=row.remark,
            radius_mm=row.radius_mm,
        )

    ms = MaterialSheet(sheet_name=sheet.name)
    # 写了编号和数量、宽高空着的那几行（2026-11-09 武清：11 片 S 弧排在「合计」下面、尺寸空着）：核对时照样是这一单的玻璃，
    # 收成没写宽高的料单行——不收的话图纸上这 11 片就成了「料单里没有」。只写了一格的照收、那一格照留（同日第二轮）。
    # 按收进来那一刻前面有几行插回原处
    pending = list(zip(table.unsized, table.unsized_at)) if unsized is not None else []
    k = 0

    def take_unsized(upto: int) -> None:
        nonlocal k
        while k < len(pending) and pending[k][1][0] <= upto:
            row, (_at, after_total) = pending[k]
            line = line_of(row)
            ms.lines.append(line)
            unsized[id(line)] = after_total     # pending 非空时 unsized 一定给了
            k += 1

    for i, row in enumerate(table.rows):
        take_unsized(i)
        ms.lines.append(line_of(row))
    take_unsized(len(table.rows))
    ms.total_qty = table.total_qty
    ms.total_area_m2 = table.total_area_m2
    ms.notes = list(table.notes)
    for extra in table.extras:
        # 照原样写全，不用 %g（6 位有效数字：1234.567 米会说成 1234.57）——numfmt 那一份
        qty = "未提供" if extra.qty is None else f"{fmt_num(extra.qty)}{extra.unit}"
        price = "未提供" if extra.unit_price is None else f"{fmt_num(extra.unit_price)}元/{extra.unit or '单位未提供'}"
        ms.notes.append(f"附加计费：{extra.name}（{qty}，{price}）")
    # 这张表上的钱（2026-11-24 核对两框金额对账）：只在内存里，`save_material_list` 照旧只写固定那几列。
    # 新认的那两档只在 `all_fees=True` 时才有（`find_piece_table` 缺省不收）
    ms.extras = [ContractExtraRow(name=e.name, qty=e.qty, unit=e.unit, unit_price=e.unit_price, amount=e.amount)
                 for e in table.extras + table.more_extras + table.unpriced_extras]
    ms.total_amount, ms.deposit, ms.balance_due = table.total_amount, table.deposit, table.balance_due
    return ms, table.has_price


def _total_mismatch_warnings(ml: MaterialList, unsized: dict[int, bool] | None = None) -> list[str]:
    """逐行面积/数量合不上表内「合计」时如实提醒——静默丢行的最后一道岗。

    2026-09-07 踩到：`26.8.19北京米兰之窗…xls` 有一行的尺寸格是**文本**而不是数字，
    按格式判明细行时整行被丢掉，面积当场差 10.788012 ㎡，导入却还报「已入库」。
    读取那边已经改成文本数字也认，这里再加一道对账：合不上就说出来，不猜也不改数。

    `unsized`（`parse_material_list(with_unsized=True)` 收进来的宽高没写全、或排在合计下面的行，id → 排没排在「合计」下面）：
    排在合计下面的（合计不管它们）与没写面积的不拿来对账；合计上面写了面积的照算（2026-11-09 复核 sheets-8：
    只排除这几行，不再按「宽高面积都空」判）。缺省没有这种行，判法与改动之前逐字一样。

    一张表接着几张工作表写、合计只写在最后一张上的（2026-12-07），是客户料单的写法，归 `column_map` 读（读成一张、合计管整串）；
    这里一张一张对（2026-12-15 客户料单那条路搬走，原先的 `chains` 随之删了）。
    """
    unsized = unsized or {}
    out: list[str] = []
    for sheet in ml.sheets:
        if sheet.total_area_m2 is None:
            continue
        lines = [ln for ln in sheet.lines
                 if not (id(ln) in unsized and (unsized[id(ln)] or ln.total_area_m2 is None))]
        got = [ln.total_area_m2 for ln in lines if ln.total_area_m2 is not None]
        if len(got) != len(lines) or not got:
            continue
        if abs(sum(got) - sheet.total_area_m2) > 0.01:
            out.append(f"「{sheet.sheet_name}」逐行面积合计 {sum(got):.4f} ㎡，"
                       f"与表内「合计」{sheet.total_area_m2:.4f} ㎡ 对不上。")   # 2026-10-15「请人工核对…」删了
    return out


def _uncached_formula_warning(path: str, ml: MaterialList, unsized: dict[int, bool] | None = None) -> str:
    """公式格没有缓存值时提醒用户（2026-08-30 实测抓到的静默失真）。

    有些程序生成的 xlsx 里公式格只有公式没有算好的值（`<f>` 有、`<v>` 没有）。
    xlrd 对这种格返回空（ctype=0），于是单件面积/总面积悄悄读成 None，
    导入却报「已入库」——数字丢了还不知道。openpyxl(data_only=True) 同样读不出，
    **两个库都救不了没缓存值的文件**，唯一的办法是用 Excel/WPS 重新保存一次。

    所以这里只做两件事：确认文件里真有公式格、确认解析结果真缺了数，
    两个都成立才提醒。判不了（不是 zip 格式、openpyxl 读不了）就不提醒，不吓人。
    """
    p = Path(str(path))
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        try:
            with open(p, "rb") as f:
                if f.read(4) != b"PK\x03\x04":
                    return ""       # 老 BIFF 的公式恒带缓存值，不存在这个问题
        except OSError:
            return ""

    # 单件面积、总面积**两个都没有**才算缺（2026-10-19：厂里逐片表体那种版式本来就只有总面积一列，
    # 原先把每一行都数成缺、只要工作簿别的页上有公式格就冒这句假话）
    # `unsized` 里那几行（核对框读表时收的宽高没写全的玻璃，表上本来就空着，不是公式没缓存值）不算；
    # 只排除它们，不按「宽高面积都空」判（2026-11-09 复核 sheets-8：客户料单宽高面积全是没缓存值的公式时，那几行也是全空）
    unsized = unsized or {}
    missing = sum(
        1 for sheet in ml.sheets for ln in sheet.lines
        if id(ln) not in unsized and ((ln.piece_area_m2 is None and ln.total_area_m2 is None)
                                      or ln.width_mm is None or ln.height_mm is None))
    if not missing:
        return ""

    try:
        from openpyxl import load_workbook

        from bll.formats.sheet_pick import keep

        wb = load_workbook(str(p), read_only=True, data_only=False)
        n_formula = 0
        for ws in wb.worksheets:
            if not keep(p, ws.title):
                continue
            for row in ws.iter_rows():
                n_formula += sum(1 for cell in row if cell.data_type == "f")
        wb.close()
    except Exception:  # noqa: BLE001 - 判不了就不提醒
        return ""
    if not n_formula:
        return ""
    # 只说原因（2026-11-09 复核 sheets-11，铁律 12）：原先句尾还接了一句教人怎么重存再导的下一步，删了
    return (f"这份表里有 {n_formula} 个公式格没有算好的值，读出来是空的"
            f"（{missing} 行的宽/高/面积因此缺失）。")
