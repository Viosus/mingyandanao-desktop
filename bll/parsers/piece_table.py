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
- 表头词（原先的 `_map_header_cell`、`POSITION_HEADERS`）2026-12-18 第四笔 B6 删了：图纸上的表（B7）、核对框（B1）都换成
  `column_map.read_grids` 交模型认；只剩 `parsers/registry` 判档（放文件时在界面线程上判、不许问模型）要认「这一行像不像逐片表头」，
  那几个词挪进了 `registry.py` 自己（私有，别处别借）。
"""

from __future__ import annotations

import re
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
