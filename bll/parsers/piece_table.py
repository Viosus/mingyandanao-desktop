"""锦绣前程自家单据的「逐片明细表体」（订单与加工承揽合同共用一张表；XLS 与 PDF 两种载体）。

为什么要单抽一个模块（2026-09-07 用户报「合同和料单的功能没有正常的运作」后查明）
--------------------------------------------------------------------------
厂里自己开出去的两种单据——「锦绣前程玻璃有限责任公司订单」与「加工承揽合同」——
表体是同一张表，一行一片玻璃：

    编号 | 高度H（mm） | 宽度W（mm） | 数 量/片 | 面积/㎡ | 单价 元/㎡ | 金 额/元 | 备注
    产品名称：19mm超白钢化                 <- 分组行，管到下一个「产品名称」行为止
    （空）| 3130       | 1415       | 2    | 8.8579  | 165       | 1461.55
    调弧共计3个 | … | 300元/个 | 900        <- 附加计费行，按个/按米算
    合    计    |    |    | 8 | 34.9545161 | | 10416.623935

原先两个解析器各自写死了**别的**版式，两份真实单据一份都读不出来：

- `xls_material._find_header` 要求表头里有「**玻璃编号**」四个字，而这里只写「编号」
  → 整张表被判「不是料单」，`26.8.17廊坊顺捷.xls` 一行明细都没读出来；
- `xls_contract` 认价档行的判据是「**首列有文字**」（大合同那种「3米以内」尺寸档），
  而逐片明细行首列常常是空的 → `26.8.19北京米兰之窗节能建材有限公司.xls` 读出了
  合同号却是 **0 行价档**，入库就是个空壳。

两份都是天天在开的正常单据，不是异常件。故把表体读取抽到这里，两个解析器共用；
大合同那种「产品名称 + X米以内具体尺寸见料单」的尺寸档版式**原样保留**，两条路并存
（同一份合同不可能既是尺寸档又是逐片明细，按读到的实际内容分流）。

口径（对 `26.8.17廊坊顺捷.xls`、`26.8.19北京米兰之窗节能建材有限公司.xls` 逐格实测）
- **表头判据**：同一行里有以「编号」结尾的列，且本行或次行能找到「高度」「宽度」两列。
  列位一律按表头文字定位、不写死行号列号：订单版多一个「序号」列、尺寸压在合并的
  「规    格」表头下面（次行才是「高度（mm）/宽度（mm）」）；合同版没有序号列、
  尺寸直接写在表头行（「高度H（mm）」）。
- **明细行判据**：高度列与宽度列**都是数字单元格**。序号列与编号列都可能整列为空
  （订单版的明细行首列就是空的），拿它们当判据正是原先漏掉整张表的原因。
- **面积列**（「面积/㎡」或「平方米」）是**该行的总面积**，不是单片面积
  （实测 3130×1415×2 = 8.8579 ㎡）→ 存 `total_area_m2`；单片面积源表没有，
  留空不算（铁律 3：缺值如实说，不编数）。
- 「产品名称：…」只出现在首列，管到下一个同类行为止；分组行本身不是明细行。
- **附加计费行**：首列含「共计」且单价列是「300元/个」这类**文本**——这类单价按个/按米，
  与「元/M2」不是一回事，分开收在 `extras` 里（导出时不许并进单价列，见 CLAUDE.md 数据口径）。
- 「合    计」行（合计二字中间夹空格，去空白后判等）给数量/面积/金额；
  「合计金额 … 预付订金 … 应付余额」与「付款方式 预付定金: … 应结算货款：…」两种写法
  都按「标签在左、数字在右」顺序配对取定金与余款。
- 读不出的一律留 None / 空串，绝不用 0 顶替。
- 数字格转文字（编号、表头这些文字列里偶尔是数字格）走 `bll/numfmt.cell_text`（2026-10-04，
  这一波收成的那一份）：原先 `str(浮点)` 会把公式格子的浮点噪声原样写出来。

本模块只管**表体**：`PieceRow` / `ExtraRow` 两个数据类与并档函数 `merge_piece_rows` 与载体无关
（XLS 与打印成 PDF 的同一份合同都用），`find_piece_table` 是 XLS（xlrd）那一路的读取；
PDF 那一路在 `bll/parsers/pdf_contract.py`，读出来的也是 `PieceRow`。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import xlrd

from bll.numfmt import cell_text

#: 附加计费行：「调弧共计3个」「粘附框共计156.55米」→ 数量与单位
EXTRA_QTY_RE = re.compile(r"共计\s*([\d.]+)\s*([一-龥]?)")
#: 附加计费行的单价文本：「300元/个」「15元/米」
EXTRA_PRICE_RE = re.compile(r"([\d.]+)\s*元\s*/\s*([一-龥]+)")

_SCAN_ROWS = 12          # 表头只可能在开头这些行里
_DEPOSIT_WORDS = ("定金", "订金")
_BALANCE_WORDS = ("余额", "结算", "余款")


@dataclass
class PieceRow:
    """一行逐片明细。面积是**该行总面积**（数量已乘进去）。"""

    product_config: str = ""
    glass_no: str = ""
    seq: int | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None
    total_area_m2: float | None = None
    unit_price: float | None = None
    amount: float | None = None
    remark: str = ""
    #: 「半径」列写着的数（2026-10-19 比对组组5：客户报价单一列「半径」，有数的那几片是弯玻璃；
    #: 用户拍板 4A——每片写「弯」、和没半径的分成两种产品、半径写进编号下一行）。没有这一列或空着恒 None
    radius_mm: float | None = None
    #: 这一行来自原件的第几页（PDF 那一路填；xls 没有页的概念，恒 None）。
    #: 2026-09-14 多页合同支持时加的——在此之前合同 PDF 只读第 1 页，
    #: 续页的明细根本没读出来过，也就无所谓「来自第几页」。
    #: **不落库**：`material_lines` 没有这一列，共库上也不能加（erpf_app 无 ALTER）。
    #:
    #: 为什么**没有** `row_index`（xls 的物理行号）：那会是一个没人填、没人读的空壳，
    #: 正是 `bll/parsers/scan_table.ScanCell.bbox` 那个教训（声明了是给高亮用的，
    #: 全仓零读写）。核对发现回查行号走的是 `bll/check/locate.find_row_in_xls`
    #: ——拿工作表名 + 玻璃编号现场重扫，**对既有数据也管用**，不需要重新导入。
    page_no: int | None = None


@dataclass
class ExtraRow:
    """附加计费行（调弧/成品孔/成品夹/粘附框/切边…）：按个或按米，不按平方。"""

    name: str = ""
    qty: float | None = None
    unit: str = ""
    unit_price: float | None = None
    amount: float | None = None


@dataclass
class PieceTable:
    """一张逐片明细表体的读取结果。`rows` 为空即「这张表不是逐片明细」。"""

    header_row: int = -1
    cols: dict[str, int] = field(default_factory=dict)
    rows: list[PieceRow] = field(default_factory=list)
    extras: list[ExtraRow] = field(default_factory=list)
    total_qty: int | None = None
    total_area_m2: float | None = None
    total_amount: float | None = None
    deposit: float | None = None
    balance_due: float | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def has_price(self) -> bool:
        # 委外单没有单价列、单价写在小计行（`_read_subtotal_row`），读出来了也算带价
        return "unit_price" in self.cols or any(r.unit_price is not None for r in self.rows)


@dataclass
class MergedRow:
    """把逐片明细并成的一个配置行（合同价表要的粒度）。"""

    product_config: str = ""
    unit_price: float | None = None
    area_m2: float | None = None
    amount: float | None = None


def merge_piece_rows(rows: list[PieceRow]) -> list[MergedRow]:
    """按「产品名称 + 单价」把逐片明细并成配置行，面积与金额逐行相加。

    口径照 CLAUDE.md 数据口径那条「有料单就把逐片明细并成配置行」。同一产品名称下
    单价不同就分成两档（真实合同里同一配置分不同尺寸档报不同价是常事）。
    **有一行缺数就整档留空**——半截和数比没有更害人（铁律 3）；合计不由这里算，
    仍取单据「合计」行的原值。
    """
    order: list[tuple[str, float | None]] = []
    areas: dict[tuple[str, float | None], list[float | None]] = {}
    amounts: dict[tuple[str, float | None], list[float | None]] = {}
    for row in rows:
        key = (row.product_config, row.unit_price)
        if key not in areas:
            order.append(key)
            areas[key], amounts[key] = [], []
        areas[key].append(row.total_area_m2)
        amounts[key].append(row.amount)
    out = []
    for config, price in order:
        key = (config, price)
        out.append(MergedRow(
            product_config=config,
            unit_price=price,
            area_m2=round(sum(areas[key]), 6) if all(v is not None for v in areas[key]) else None,
            amount=round(sum(amounts[key]), 2) if all(v is not None for v in amounts[key]) else None,
        ))
    return out


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _text(sheet: xlrd.sheet.Sheet, r: int, c: int) -> str:
    if r >= sheet.nrows or c >= sheet.ncols or c < 0:
        return ""
    cell = sheet.cell(r, c)
    if cell.ctype == xlrd.XL_CELL_TEXT:
        return str(cell.value).strip()
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return cell_text(float(cell.value))
    return ""


_NUMERIC_TEXT_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _num(sheet: xlrd.sheet.Sheet, r: int, c: int) -> float | None:
    """取数字原值。数字单元格直接取；**文本格式的纯数字也认**；其余返回 None。

    为什么文本也要认（2026-09-07 实测踩到）：`26.8.19北京米兰之窗节能建材有限公司.xls`
    第 8 行的「1161 / 4646 / 2」三格是**文本单元格**（人手打进去的，同一列其它行是数字），
    只认数字单元格的话这一行会被静默丢掉——面积合计当场差 10.788012 ㎡。
    单据是人排的，同一列混着数字格与文本格是常态，不能拿格式当判据。

    只认「纯数字」文本（去掉千分位与空白后整串是数）：像「3米以内」「300元/个」这类
    带单位的文本仍然不算数，尺寸档合同与附加计费行的判别照旧不受影响。
    """
    if r >= sheet.nrows or c >= sheet.ncols or c < 0:
        return None
    cell = sheet.cell(r, c)
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return float(cell.value)
    if cell.ctype == xlrd.XL_CELL_TEXT:
        text = re.sub(r"[,\s]", "", str(cell.value))
        if _NUMERIC_TEXT_RE.match(text):
            return float(text)
    return None


def _col(cols: dict[str, int], name: str) -> int:
    return cols.get(name, -1)


#: 「标识」那一格像编号：字母或数字开头（委外单上见过「/261007-J013-C2F1」这种斜杠开头的，不当编号）
_MARK_ID_RE = re.compile(r"[0-9A-Za-z]")


def _glass_no(sheet: xlrd.sheet.Sheet, r: int, cols: dict[str, int]) -> str:
    """这一片的编号（2026-10-16 比对组组2、用户拍板）：表上有「标识」列且这一格像编号就取它，
    否则取「编号」那一列（委外单上就是「分架编号」）。两份委外单员工各用了一种：一份的标识是
    一长串数字、员工写的就是它；另一份的标识是斜杠开头的一串（「/…-…」），员工写的是分架编号。"""
    mark = _text(sheet, r, _col(cols, "mark")).strip() if "mark" in cols else ""
    if mark and _MARK_ID_RE.match(mark):
        return mark
    return _text(sheet, r, _col(cols, "glass_no"))


def _after_colon(text: str) -> str:
    return re.split(r"[：:]", text, maxsplit=1)[-1].strip()


#: 没有「编号」列时当编号的那一列（2026-10-19 比对组组5 客户报价单的「位置」；2026-11-01 比对组组10 下单汇总的「使用部位」，
#: 员工合同编号列写的正是「一区一层东侧」这些）。表上另有「编号」列时让它。
#: **光秃秃的「部位」不认**：程序自己出的「玻璃尺寸统计」表头就是「部位」（「栏板玻璃」这种是哪一类，不是用在哪儿），
#: 而且宽高写「缺数据」的那几行程序读表只收数字、会悄悄丢掉——那张表照旧交给模型
POSITION_HEADERS = ("位置", "使用部位", "安装部位", "使用位置", "安装位置")
#: 只写一个「高」「宽」字、后面直接是单位或字母的表头（「高（mm）」「宽(mm)」「高H」，2026-11-01 比对组组10）；
#: 「高度」「宽度」开头的照旧另认。「宽边」「高差」这类不算
_HEIGHT_RE = re.compile(r"^高(?:[（(]|[Hh](?![A-Za-z])|$)")
_WIDTH_RE = re.compile(r"^宽(?:[（(]|[Ww](?![A-Za-z])|$)")


def _merged_lookup(sheet: xlrd.sheet.Sheet, col: int) -> dict[int, int]:
    """这一列里被合并的格子 → 合并区左上角那一行（行号 → 行号）。xls / xlsx 两种 xlrd 都给 `merged_cells`。"""
    out: dict[int, int] = {}
    if col < 0:
        return out
    for rlo, rhi, clo, chi in getattr(sheet, "merged_cells", None) or []:
        if clo <= col < chi and rhi - rlo > 1:
            for r in range(rlo + 1, rhi):
                out[r] = rlo
    return out


def _map_header_cell(compact: str, cols: dict[str, int], c: int) -> None:
    """把一格表头文字归到逻辑列名上（已去空白）。先到先得，不覆盖。"""
    def put(name: str) -> None:
        cols.setdefault(name, c)

    if compact == "序号":
        put("seq")
    elif compact == "标识":                 # 委外单的「标识」：编号优先取它，见 `_glass_no`（2026-10-16 比对组）
        put("mark")
    elif compact.endswith("编号"):          # 「编号」/「玻璃编号」
        put("glass_no")
    elif compact in POSITION_HEADERS:       # 客户报价单的「位置」（「GS-03/MQ4-04」）就是编号，照原样抄（2026-10-19 比对组组5，
        put("glass_no_alt")                 # 员工合同编号列写的正是它）；表上另有「编号」列时让它（见 `_locate_header`）
    elif compact in ("配置", "玻璃配置", "产品配置"):   # 一行一个配置的表（报价单）；「规格」不算：订货明细上它是压在高度宽度上面的合并表头
        put("config")
    elif compact.startswith("半径"):
        put("radius")
    elif compact.startswith("高度") or _HEIGHT_RE.match(compact):
        put("height_mm")
    elif compact.startswith("宽度") or _WIDTH_RE.match(compact):
        put("width_mm")
    elif compact.startswith(("数量", "片数", "块数", "件数")):   # 「数 量/片」「数量（块）」；委外单写「片数」
        put("qty")
    elif compact.startswith(("面积", "平方米", "平方数", "平方")):   # 报价单写「平方数/㎡」
        put("total_area_m2")
    elif compact.startswith(("客户价", "客户单价")):
        # 报价单上「合同单价」「客户价格」两列并排：单价取合同单价那一列（2026-10-19 用户拍板 5A），这一列不收
        return
    elif compact.startswith(("实际价", "实际单价")):
        # 下单汇总上「合同价」「实际价」两列并排（2026-11-01 比对组组10）：员工合同的单价是合同价那一列；
        # 表上没有合同价 / 单价那一列时才用它（`_locate_header`）
        put("unit_price_alt")
    elif compact.startswith(("单价", "合同单价", "合同价")):
        put("unit_price")
    elif compact.startswith("金额"):
        put("amount")
    elif compact.startswith("备注"):
        put("remark")


def _locate_header(sheet: xlrd.sheet.Sheet) -> tuple[int, int, dict[str, int]] | None:
    """找表头。返回 (表头行, 明细起始行, 列位映射)；不是这种表体返回 None。

    尺寸列可能在表头行本身（合同版），也可能在次行（订单版，压在合并的「规格」下面），
    两处都扫；用了次行的话明细就从表头行 +2 开始。
    """
    for r in range(min(sheet.nrows, _SCAN_ROWS)):
        texts = {c: _compact(_text(sheet, r, c)) for c in range(sheet.ncols)}
        if not any(t.endswith("编号") or t in POSITION_HEADERS for t in texts.values() if t):
            continue
        cols: dict[str, int] = {}
        for c, t in texts.items():
            if t:
                _map_header_cell(t, cols, c)
        alt = cols.pop("glass_no_alt", None)
        loose = False
        if alt is not None and "glass_no" not in cols:
            cols["glass_no"] = alt
            loose = texts.get(alt) != "位置"
        alt = cols.pop("unit_price_alt", None)
        if alt is not None and "unit_price" not in cols:
            cols["unit_price"] = alt
        loose = loose or (not texts.get(cols.get("height_mm", -1), "高度").startswith("高度")
                          or not texts.get(cols.get("width_mm", -1), "宽度").startswith("宽度"))
        if loose and "config" not in cols:
            # 新认的几种表头（「使用部位」当编号、单字「宽」「高」，2026-11-01 比对组组10）只认带「玻璃配置」那一列的表：
            # 原先这几种表程序一份都不读、交给模型；没有配置列的（组8 料单「材料编号 | 规格型号 | 宽（W）| 高（H）」）
            # 读出来的逐片一行都没有产品名称，照旧交给模型
            continue
        used_sub_row = False
        if "height_mm" not in cols or "width_mm" not in cols:
            for c in range(sheet.ncols):
                sub = _compact(_text(sheet, r + 1, c))
                if sub.startswith("高度") and "height_mm" not in cols:
                    cols["height_mm"], used_sub_row = c, True
                elif sub.startswith("宽度") and "width_mm" not in cols:
                    cols["width_mm"], used_sub_row = c, True
        if "height_mm" not in cols or "width_mm" not in cols:
            continue                      # 有「编号」但没尺寸列：不是这种表体
        if "qty" not in cols and "total_area_m2" not in cols:
            continue                      # 连数量和面积都没有，认不得
        return r, r + (2 if used_sub_row else 1), cols
    return None


def _read_payment_row(sheet: xlrd.sheet.Sheet, r: int, table: PieceTable) -> None:
    """从「预付定金: 0.00 … 应结算货款： 93395.15」这类行里按左标签右数字取定金/余款。"""
    want_deposit = want_balance = False
    for c in range(sheet.ncols):
        value = _num(sheet, r, c)          # 文本格式的金额也认，理由见 _num
        if value is not None:
            if want_deposit and table.deposit is None:
                table.deposit = value
            elif want_balance and table.balance_due is None:
                table.balance_due = value
            continue
        t = _compact(_text(sheet, r, c))
        if any(w in t for w in _DEPOSIT_WORDS):
            want_deposit, want_balance = True, False
        elif any(w in t for w in _BALANCE_WORDS):
            want_deposit, want_balance = False, True


def _read_extra_row(sheet: xlrd.sheet.Sheet, r: int, text: str,
                    price_c: int, amount_c: int) -> ExtraRow | None:
    """附加计费行：单价列是「300元/个」这类文本才算，否则不是。"""
    if price_c < 0:
        return None
    price_cell = sheet.cell(r, price_c) if price_c < sheet.ncols else None
    if price_cell is None or price_cell.ctype != xlrd.XL_CELL_TEXT:
        return None
    price_text = str(price_cell.value)
    if "元" not in price_text or "/" not in _compact(price_text):
        return None
    extra = ExtraRow(name=text)
    m = EXTRA_QTY_RE.search(_compact(text))
    if m:
        extra.qty = float(m.group(1))
        extra.unit = m.group(2)
    m = EXTRA_PRICE_RE.search(price_text)
    if m:
        extra.unit_price = float(m.group(1))
        if not extra.unit:
            extra.unit = m.group(2)
    extra.amount = _num(sheet, r, amount_c)
    return extra


def _read_subtotal_row(sheet: xlrd.sheet.Sheet, r: int, group: list) -> None:
    """小计行里**显示格式写着名字**的数（`[$单价:-0804]0.00`）：单价补给这一组没写单价的行；
    这一组只有一行、那一行又没写金额时，金额也给它（一行的小计金额就是这一行的金额，不是算出来的）。

    只认名字写在格式里的那几格——小计行的格子不跟表头对齐（委外单：「单价」落在「高度」那一列下面），
    按列位读必错。工作簿要用 `formatting_info=True` 打开（`xls_material.parse_material_list`），否则一格都认不出、什么都不补。
    """
    if not group:
        return
    from bll.check.table_read import xls_format_label

    book = getattr(sheet, "book", None)
    for c in range(sheet.ncols):
        cell = sheet.cell(r, c)
        if cell.ctype != xlrd.XL_CELL_NUMBER:
            continue
        label = _compact(xls_format_label(book, cell))
        if label.startswith("单价"):
            for row in group:
                if row.unit_price is None:
                    row.unit_price = float(cell.value)
        elif label.startswith("金额") and len(group) == 1 and group[0].amount is None:
            group[0].amount = float(cell.value)


def find_piece_table(sheet: xlrd.sheet.Sheet) -> PieceTable | None:
    """读一张工作表的逐片明细表体；不是这种版式返回 None（`rows` 可能为空）。"""
    found = _locate_header(sheet)
    if found is None:
        return None
    header_row, data_row, cols = found
    table = PieceTable(header_row=header_row, cols=cols)

    h_c, w_c = cols["height_mm"], cols["width_mm"]
    price_c, amount_c, remark_c = (_col(cols, "unit_price"), _col(cols, "amount"),
                                   _col(cols, "remark"))
    config = ""
    table_done = False
    group_start = 0                               # 这一组（「产品名称」管到的那几行）从 rows 的第几行起
    merged_config = _merged_lookup(sheet, _col(cols, "config"))

    for r in range(data_row, sheet.nrows):
        first_text = _text(sheet, r, 0)
        first = _compact(first_text)

        if first.startswith("产品名称"):
            config = _after_colon(first_text)
            if not config or config == first:
                # 标签与配置分在两格（新华强委外单：「产品名称 | 15mm超白(半钢)/3.04PVB/…」）：取右边第一格有字的。
                # 原先把「产品名称」四个字本身当成了配置（2026-10-16 比对组第二组）
                config = next((t for c in range(1, sheet.ncols) if (t := _text(sheet, r, c))), "")
            note = _text(sheet, r, remark_c) if remark_c >= 0 else ""
            if note.startswith("加工要求"):
                table.notes.append(note)
            group_start = len(table.rows)
            continue

        if first.startswith("小计") or first == "总计":
            # 小计 / 总计行不是一片玻璃（2026-10-16 比对组第二组：委外单这两行的格子正好落在高度、宽度两列上，
            # 原先被当成两片玻璃读了进去）。委外单把单价写在小计行、名字在显示格式里（「单价: 1175.00」），
            # 读得出就补给这一组没写单价的行；这一组只有一行时，金额也是它的
            _read_subtotal_row(sheet, r, table.rows[group_start:])
            group_start = len(table.rows)
            if first == "总计":
                table_done = True
            continue

        if first == "合计":                       # 「合    计」去空白后
            table_done = True
            table.total_qty = (int(v) if (v := _num(sheet, r, _col(cols, "qty"))) is not None
                               else None)
            table.total_area_m2 = _num(sheet, r, _col(cols, "total_area_m2"))
            table.total_amount = _num(sheet, r, amount_c)
            continue

        row_text = _compact(" ".join(_text(sheet, r, c) for c in range(sheet.ncols)))
        if any(w in row_text for w in _DEPOSIT_WORDS):
            _read_payment_row(sheet, r, table)
            continue

        height, width = _num(sheet, r, h_c), _num(sheet, r, w_c)
        if height is not None and width is not None and not table_done:
            qty = _num(sheet, r, _col(cols, "qty"))
            seq = _num(sheet, r, _col(cols, "seq"))
            # 一行一个配置的表（客户报价单的「配置」列，2026-10-19 比对组组5）：那一格写了就是这一片的配置，
            # 空着才跟着上面的「产品名称」行。配置那一格是几行合并成的一格（2026-11-01 比对组组10 下单汇总：
            # 「19超白+15AR+19超白钢化中空」合并了 8 行）：合并区里的每一行都是左上角那一格的配置
            own_config = ""
            if "config" in cols:
                own_config = _text(sheet, r, cols["config"])
                if not own_config and r in merged_config:
                    own_config = _text(sheet, merged_config[r], cols["config"])
            table.rows.append(PieceRow(
                product_config=own_config or config,
                glass_no=_glass_no(sheet, r, cols),
                seq=int(seq) if seq is not None else None,
                width_mm=width,
                height_mm=height,
                qty=int(qty) if qty is not None else None,
                total_area_m2=_num(sheet, r, _col(cols, "total_area_m2")),
                unit_price=_num(sheet, r, price_c),
                amount=_num(sheet, r, amount_c),
                remark=_text(sheet, r, remark_c) if remark_c >= 0 else "",
                radius_mm=_num(sheet, r, _col(cols, "radius")) if "radius" in cols else None,
            ))
            continue

        if "共计" in first and not table_done:
            extra = _read_extra_row(sheet, r, first_text, price_c, amount_c)
            if extra is not None:
                table.extras.append(extra)
                continue

        if first.startswith("注") or first.startswith("备注"):
            table.notes.append(first_text)

    return table
