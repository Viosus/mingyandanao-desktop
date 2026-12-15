"""逐片明细表体的数据类与并档（订单与加工承揽合同共用一张表；XLS 与 PDF 两种载体）。

2026-12-15 第三笔起 **Excel 这一路不在这里读**：哪一列、哪一行是什么交给模型认、程序照它取数（`bll/formats/column_map` +
`bll/formats/table_rows`，用户：「其实能让模型判的，就让模型判，语义理解的部分模型绝对比程序优秀，只是算数方面要程序。」）。
原先这里的 `find_piece_table`（表头词表 `_locate_header`、「产品名称 / 小计 / 合计 / 共计 / 注」打头的行、定金余额词、没写宽高的行
`_unsized_row` 与 `check_rules.yaml` 的 `unsized_rows` 一整段）整条删了；它读出来的 `PieceTable` 现在由
`table_rows.piece_table` 照模型认的行与列交出来，字段一个没改。

留在这里的：
- `PieceRow` / `PieceTable` / `MergedRow` 与 `merge_piece_rows`（按「产品名称 + 单价」并成配置行）：XLS 与打印成 PDF 的同一份合同
  都用（PDF 那一路在 `bll/parsers/pdf_contract.py`）；
- `_text` / `_num`：知识库「单据格式」那条读法（`format_sheet`）按格读数；
- **第二步换完删**：PDF、图片、图纸里读出的表还按字认列的那几家（`check/box_content`、`formats/row_guard`、`dwg/drawing_tables`、
  `parsers/registry`、`quote/inputs` 的 Word 表）还在 import 的 `_map_header_cell`、`POSITION_HEADERS`、半径那两条正则。
  别再往里加词：第二步一并交给模型（同 `column_map`）。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import xlrd

from bll.numfmt import cell_text

# 附加计费那一行的样子（`ExtraRow`）只在 `bll/parsers/extra_rows.py` 一份
from bll.parsers.extra_rows import ExtraRow  # noqa: E402,F401 - 原处再导出（老调用方按 piece_table.ExtraRow 取）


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
class PieceTable:
    """一张逐片明细表体的读取结果。`rows` 为空即「这张表不是逐片明细」。"""

    header_row: int = -1
    cols: dict[str, int] = field(default_factory=dict)
    rows: list[PieceRow] = field(default_factory=list)
    extras: list[ExtraRow] = field(default_factory=list)
    #: 新认的附加计费（2026-11-24，`extra_rows` 文件头）：写着金额的 / 没写金额的。只在 `all_fees=True` 时收
    #: （`table_rows.piece_table`，档见 `table_rows.Fee.bucket`），缺省读法这两格恒空——ERP 直连录入、整理页取合同的钱读到的
    #: `extras` 一行不多
    more_extras: list[ExtraRow] = field(default_factory=list)
    unpriced_extras: list[ExtraRow] = field(default_factory=list)
    total_qty: int | None = None
    total_area_m2: float | None = None
    total_amount: float | None = None
    deposit: float | None = None
    balance_due: float | None = None
    notes: list[str] = field(default_factory=list)
    #: 写了编号和数量、宽高空着的那几行（2026-11-09 武清员工尺寸表：11 片 S 弧排在「合计」下面、尺寸空着）。
    #: 只空着宽或只空着高的行也在这里，读到的那一格照留（2026-11-09 第二轮）；排在「合计」下面、宽高写全了的行也在这里
    #: （2026-11-09 第三轮，`unsized_at` 记着它在合计下面）。
    #: **不进 `rows`**——合同、价档、单据渲染读的是 `rows`，逐字不变。料单那条（`column_map.read_material`）
    #: 也只在 `with_unsized=True` 时收它们（2026-11-09 复核 sheets-1：只有核对框读 Excel 时这么传），
    #: 导入、整理、报价、收件箱照旧不收。哪一行是这种由模型认（2026-12-15 第三笔，`table_rows` 的 "unsized"）
    unsized: list[PieceRow] = field(default_factory=list)
    #: 与 `unsized` 一一对应：(收进来那一刻 `rows` 已有几行, 这一行是不是排在「合计」「总计」下面)。
    #: 前一格让料单按原来的先后插回去（2026-11-09 复核 sheets-5：原先一律追加在表尾，
    #: 转出来的单据上同一个产品名称印两遍）；后一格说「合计」管不管它（合计下面的不拿去跟合计对账）
    unsized_at: list[tuple[int, bool]] = field(default_factory=list)

    @property
    def has_price(self) -> bool:
        # 委外单没有单价列、单价写在小计行（`table_rows` 的 "subtotal"），读出来了也算带价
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


#: 半径那一格写成字的样子（NFKC、去掉空白与千分位之后）：「R1578」「R=1578」「R:1578」「1578mm」「R1578mm」「约R1578」
#: （2026-11-09 武清员工尺寸表写「R1578」；复核 sheets-10 补了带 mm、千分位、全角、「约」开头的写法）
_RADIUS_TEXT_RE = re.compile(r"^约?(?:R[=:]?)?(\d+(?:\.\d+)?)(?:mm)?$", re.IGNORECASE)
#: 「Φ1578」「φ1578」「Ø1578」写的是直径，不是弯钢半径（2026-11-09 复核 sheets-10）
_DIAMETER_RE = re.compile(r"^约?[ΦφØø⌀]")


#: 没有「编号」列时当编号的那一列（2026-10-19 比对组组5 客户报价单的「位置」；2026-11-01 比对组组10 下单汇总的「使用部位」，
#: 员工合同编号列写的正是「一区一层东侧」这些）。表上另有「编号」列时让它。
#: **光秃秃的「部位」不认**：程序自己出的「玻璃尺寸统计」表头就是「部位」（「栏板玻璃」这种是哪一类，不是用在哪儿），
#: 而且宽高写「缺数据」的那几行程序读表只收数字、会悄悄丢掉——那张表照旧交给模型
POSITION_HEADERS = ("位置", "使用部位", "安装部位", "使用位置", "安装位置")
#: 只写一个「高」「宽」字、后面直接是单位或字母的表头（「高（mm）」「宽(mm)」「高H」，2026-11-01 比对组组10）；
#: 「高度」「宽度」开头的照旧另认。「宽边」「高差」这类不算
_HEIGHT_RE = re.compile(r"^高(?:[（(]|[Hh](?![A-Za-z])|$)")
_WIDTH_RE = re.compile(r"^宽(?:[（(]|[Ww](?![A-Za-z])|$)")
#: 我们自己出的图纸清单 / 玻璃尺寸表里异形片分了列（「宽1（mm）」「宽2」「高1」…，2026-11-24）：第一个当宽 / 高那一列，
#: 后面几个记成 `width_mm+<列号>` / `height_mm+<列号>`，读的时候取几格里最大的那一个（= 外接框的宽 / 高，同出表那一边
#: `features.side_lists`）。不认的话那两份产物再放进核对框、整理框，一片都读不回来
_NUMBERED_SIDE_RE = re.compile(r"^(宽|高)([1-9]\d?)(?:[（(].*)?$")


#: 弯钢半径那一列认这几种表头——括号里的单位、结尾的「mm」「R」去掉之后整格等于其中一个（2026-11-09 复核 sheets-10 / checkui-8）。
#: 原先「以『半径』开头或结尾」都算，「圆角半径」「倒角半径」「孔半径」「R角半径」被读成弯钢半径，平的淋浴房玻璃转合同时
#: 编号下写「R50」、配置许写「弯」；表头带单位的「弯钢半径(mm)」又整列不认。
#: 「半径」开头的（「半径值」「半径大小」「半径(mm)」）照旧认，同改动之前（2026-11-09 第二轮：第一轮收成整格相等，这几种被漏掉了）
RADIUS_HEADERS = ("半径", "弯钢半径", "弯弧半径", "弯曲半径", "曲率半径")
#: 表头里带这两样字的是圆角、倒角、R角、转角、孔的半径，不是弯钢半径（「半径（圆角）」也不算）
_NOT_BENDING_RADIUS_RE = re.compile(r"[角孔]")


def _is_radius_header(compact: str) -> bool:
    name = unicodedata.normalize("NFKC", compact)
    if _NOT_BENDING_RADIUS_RE.search(name):
        return False
    if name.startswith("半径"):
        return True
    name = re.sub(r"\([^()]*\)", "", name)                    # 「(mm)」「(R)」（NFKC 之后全角括号已是半角）
    name = re.sub(r"(?:/?mm|/?毫米)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"[Rr]$", "", name)                          # 「半径R」「曲率半径R」
    return name in RADIUS_HEADERS


def _map_header_cell(compact: str, cols: dict[str, int], c: int) -> None:
    """把一格表头文字归到逻辑列名上（已去空白）。先到先得，不覆盖。"""
    def put(name: str) -> None:
        cols.setdefault(name, c)

    if compact == "序号":
        put("seq")
    elif compact == "标识":                 # 委外单的「标识」：编号优先取它（2026-10-16 比对组，`table_rows._line`）
        put("mark")
    elif compact.endswith("编号"):          # 「编号」/「玻璃编号」
        put("glass_no")
    elif compact in POSITION_HEADERS:       # 客户报价单的「位置」（「GS-03/MQ4-04」）就是编号，照原样抄（2026-10-19 比对组组5，
        put("glass_no_alt")                 # 员工合同编号列写的正是它）；表上另有「编号」列时让它
    elif compact in ("配置", "玻璃配置", "产品配置"):   # 一行一个配置的表（报价单）；「规格」不算：订货明细上它是压在高度宽度上面的合并表头
        put("config")
    elif _is_radius_header(compact):        # 「半径」「弯钢半径」（2026-11-09 武清员工尺寸表）「弯钢半径(mm)」；圆角半径不算
        put("radius")
    elif (m := _NUMBERED_SIDE_RE.match(compact)):   # 「宽1（mm）」「高2」：见 `_NUMBERED_SIDE_RE`
        base = "height_mm" if m.group(1) == "高" else "width_mm"
        if base in cols:
            cols.setdefault(f"{base}+{c}", c)
        else:
            put(base)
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
        # 表上没有合同价 / 单价那一列时才用它
        put("unit_price_alt")
    elif compact.startswith(("单价", "合同单价", "合同价")):
        put("unit_price")
    elif compact.startswith("金额"):
        put("amount")
    elif compact.startswith("备注"):
        put("remark")
