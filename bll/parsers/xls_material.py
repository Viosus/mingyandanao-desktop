"""客户料单 XLS 解析器（采购订单-玻璃，OLE2+BIFF8 老格式，WPS 生成，xlrd==1.2.0 读取）。

口径（来自 samples/26.8.13山东冠鲁歇甲城料单带单价.xls 与 T6-01 玻璃提料单-分单-0804.xls
逐格实测，2026-08-26）：
- 每个工作表结构一致：r1 标题「采购订单(玻璃)」，r2「项目名称：…」（长名折行，内嵌换行+缩进空格），
  r3/r4 两行表头（r3 列名、r4 只有「宽度 W/高度 H」），r5 起明细行；
- 带价版 13 列（含「单价」列），下车间分单版 12 列（删掉单价列，其余逐格相同）——
  列位置不能写死，一律按表头文字动态定位；has_price = 表头含「单价」；
- 表尾依次为：「备注：…」行（可多行，续行形如「2、…」，落在玻璃配置列）→「总计」行
  （数量 + 总面积）→「技术要求：」→「加工要求详见玻璃加工图；」→ 设计/校对/审核/批准行，
  各表明细行数不同，表尾行号浮动，靠内容判别；
- 明细行判据：序号列为数字单元格（xlrd ctype==2）；序号列非数字且玻璃编号列为空的行
  即进入表尾区（备注/总计按内容归位，见到「技术要求」即停）；
- xlrd 数字单元格一律 float：seq/qty 转 int，面积/尺寸保留源值不四舍五入（铁律 3）；
- 项目名称因单元格折行含换行+空白，去除全部空白后存入 project_name（口径：中文全称无有义空格）。

坑：xlrd>=2.0 不再支持 .xls，本工程锁定 xlrd==1.2.0；文件路径含中文，xlrd.open_workbook
接受 str 路径无碍（内部 open()），勿用 cv2 式字节流绕行。
"""

from __future__ import annotations

import re
from pathlib import Path

import xlrd

from bll.numfmt import cell_text, fmt_num
from schemas.order import ContractExtraRow, MaterialLine, MaterialList, MaterialSheet

# 表头关键词 -> 逻辑列名（按「包含」匹配，表头文字含换行，先去空白再比对）
_HEADER_KEYS = [
    ("序号", "seq"),
    ("玻璃编号", "glass_no"),
    ("玻璃配置", "product_config"),
    ("色号", "color_no"),
    ("数量", "qty"),
    ("单件面积", "piece_area_m2"),
    ("总面积", "total_area_m2"),
    ("单价", "unit_price"),
    ("玻璃加工", "drawing_no"),
    ("副框加工", "frame_drawing_no"),
    ("备注", "remark"),
]

_NOTE_CONT_RE = re.compile(r"^\d+、")  # 备注续行形如「2、此单为…」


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


def _find_header(sheet: xlrd.sheet.Sheet) -> tuple[int, dict[str, int]] | None:
    """定位表头行并按文字建立 逻辑列名->列号 映射；找不到返回 None。

    宽/高列在表头次行（「宽度 W」「高度 H」），单独扫描。
    """
    for r in range(min(sheet.nrows, 10)):
        texts = {c: re.sub(r"\s+", "", _cell_text(sheet, r, c)) for c in range(sheet.ncols)}
        if "序号" not in texts.values() or not any("玻璃编号" in t for t in texts.values()):
            continue
        cols: dict[str, int] = {}
        for c, t in texts.items():
            if not t:
                continue
            for key, name in _HEADER_KEYS:
                if key in t and name not in cols:
                    cols[name] = c
                    break
        # 次行子表头：宽度 W / 高度 H
        for c in range(sheet.ncols):
            sub = re.sub(r"\s+", "", _cell_text(sheet, r + 1, c))
            if sub.startswith("宽度"):
                cols["width_mm"] = c
            elif sub.startswith("高度"):
                cols["height_mm"] = c
        return r, cols
    return None


def _parse_sheet(sheet: xlrd.sheet.Sheet) -> tuple[MaterialSheet, bool] | None:
    """解析单个工作表，返回 (MaterialSheet, 表头是否含单价列)；非料单表返回 None。"""
    found = _find_header(sheet)
    if found is None:
        return None
    header_row, cols = found

    ms = MaterialSheet(sheet_name=sheet.name)

    # 项目名称：表头之前形如「项目名称：…」的行；折行产生的空白全部去除
    for r in range(header_row):
        t = _cell_text(sheet, r, 0)
        if t.startswith("项目名称"):
            ms.project_name = re.sub(r"\s+", "", t.split("：", 1)[-1].split(":", 1)[-1])
            break

    seq_c = cols.get("seq", 0)
    glass_c = cols.get("glass_no", 1)
    config_c = cols.get("product_config", 2)

    for r in range(header_row + 2, sheet.nrows):
        seq_v = _cell_num(sheet, r, seq_c)
        glass_v = _cell_text(sheet, r, glass_c)
        if seq_v is not None and glass_v:
            qty_v = _cell_num(sheet, r, cols["qty"]) if "qty" in cols else None
            line = MaterialLine(
                seq=int(seq_v),
                glass_no=glass_v,
                product_config=_cell_text(sheet, r, config_c),
                color_no=_cell_text(sheet, r, cols["color_no"]) if "color_no" in cols else "",
                width_mm=_cell_num(sheet, r, cols["width_mm"]) if "width_mm" in cols else None,
                height_mm=_cell_num(sheet, r, cols["height_mm"]) if "height_mm" in cols else None,
                qty=int(qty_v) if qty_v is not None else None,
                piece_area_m2=_cell_num(sheet, r, cols["piece_area_m2"]) if "piece_area_m2" in cols else None,
                total_area_m2=_cell_num(sheet, r, cols["total_area_m2"]) if "total_area_m2" in cols else None,
                unit_price=_cell_num(sheet, r, cols["unit_price"]) if "unit_price" in cols else None,
                drawing_no=_cell_text(sheet, r, cols["drawing_no"]) if "drawing_no" in cols else "",
                frame_drawing_no=_cell_text(sheet, r, cols["frame_drawing_no"]) if "frame_drawing_no" in cols else "",
                remark=_cell_text(sheet, r, cols["remark"]) if "remark" in cols else "",
            )
            ms.lines.append(line)
            continue

        # 表尾区：按内容归位（备注/总计），见「技术要求」即停
        texts = [t for t in (_cell_text(sheet, r, c) for c in range(sheet.ncols)) if t]
        if not texts:
            continue  # 空行跳过
        first = texts[0]
        if first.startswith("技术要求"):
            break
        if first.startswith("总计"):
            if "qty" in cols:
                tq = _cell_num(sheet, r, cols["qty"])
                ms.total_qty = int(tq) if tq is not None else None
            if "total_area_m2" in cols:
                ms.total_area_m2 = _cell_num(sheet, r, cols["total_area_m2"])
            continue
        if first.startswith("备注"):
            ms.notes.append(first)
            continue
        if ms.notes and _NOTE_CONT_RE.match(first):
            ms.notes.append(first)
            continue
        # 其余表尾行（设计/校对/日期等）不属于契约字段，跳过

    return ms, "unit_price" in cols


def parse_material_list(path: str, *, with_unsized: bool = False, all_fees: bool = False) -> MaterialList:
    """解析一份料单文件（可能多表）为 MaterialList。

    has_price 以任一表表头含「单价」为准（同一文件各表格式一致）。
    解析不出的字段留契约默认值，绝不编数。

    `with_unsized`（2026-11-09 复核 sheets-1，**只有核对框读 Excel 时传 True**，`bll/check/from_files`）：
    厂里逐片表体版式（`_parse_piece_sheet`）里「有玻璃编号、数量是正整数、宽高都空着」的行（武清员工尺寸表把 11 片
    S 弧排在「合计」下面、宽高空着）也收成料单行，按它在表里原来的位置，同一行写着的面积 / 单价 / 金额照读——
    不收的话图纸上这几片在核对报告里就成了「料单里没有」。只写了宽、或只写了高的行同样收，读到的那一格照留
    （2026-11-09 第二轮）。排在「合计」「总计」下面、宽高写全了的行也收（宽高照留，不拿去跟合计对账），宽高写成
    「约1200」「1200mm」的那一格认出数来（2026-11-09 第三轮，`piece_table._size_text`）。缺省 False 与改动之前逐字一样：
    导入、整理页转合同 / 订单 / 对账单、报价、收件箱读的料单不多出这几种行，合计面积、件数、收件箱缺项照旧。

    `all_fees`（2026-11-24，只有核对框读文件这么传，`bll/check/from_files`）：厂里开的订单 / 对账单那种逐片表体上、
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
    for sheet in book.sheets():
        if not keep(path, sheet.name):
            continue            # 文件框里没勾这一张（2026-10-21，`bll/formats/sheet_pick`）
        parsed = _parse_sheet(sheet)
        if parsed is None:
            parsed = _parse_piece_sheet(sheet, unsized=unsized if with_unsized else None,   # 厂里自己开的订单版式，见下
                                        all_fees=all_fees)
        if parsed is None:
            continue
        ms, sheet_has_price = parsed
        result.sheets.append(ms)
        if sheet_has_price:
            result.has_price = True
        if not result.project_name and ms.project_name:
            result.project_name = ms.project_name

    if not any(s.lines for s in result.sheets):
        # 上面两种读法一行都没读出来：照知识库「单据格式」里这家单据的读法读（2026-11-29，南玻的生产加工单：编号在「标签」、
        # 尺寸在「产品规格」一格里写成「宽*高」、一张工作表里摞着好几张加工单，`bll/parsers/format_sheet.py`）。
        # 认不上哪一页、读不出一行就照旧交回空的；原来读得出的单据走不到这里，逐字不变
        from bll.parsers import format_sheet

        got = format_sheet.read_book(book, path)
        if got.blocks:
            result.sheets = got.sheets()
            result.project_name = result.project_name or got.first("project")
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

    2026-09-07 补：`_find_header` 认的是**客户料单**版式（表头必须有「玻璃编号」）。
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
    """
    unsized = unsized or {}
    out: list[str] = []
    for s in ml.sheets:
        if s.total_area_m2 is None:
            continue
        lines = [ln for ln in s.lines
                 if not (id(ln) in unsized and (unsized[id(ln)] or ln.total_area_m2 is None))]
        got = [ln.total_area_m2 for ln in lines if ln.total_area_m2 is not None]
        if len(got) != len(lines) or not got:
            continue
        if abs(sum(got) - s.total_area_m2) > 0.01:
            out.append(f"「{s.sheet_name}」逐行面积合计 {sum(got):.4f} ㎡，"
                       f"与表内「合计」{s.total_area_m2:.4f} ㎡ 对不上。")   # 2026-10-15「请人工核对…」删了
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
