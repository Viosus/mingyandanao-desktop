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
- **宽高空着、写了编号和数量的行**（2026-11-09 武清员工尺寸表：S 弧那几片排在「合计」下面、宽高空着）只收进
  `PieceTable.unsized`，`rows` 不收——合同、价档、单据渲染读的是 `rows`，逐字不变。料单那条也只在核对框读表时
  （`xls_material.parse_material_list(with_unsized=True)`）才把它们收成料单行。**只空着宽、或只空着高的行**一样进 `unsized`，
  读到的那一格照留（2026-11-09 第二轮：原先整行丢掉，核对报告说「核对框 2 里没有这一号」，同一片两格都空着时却说「没写宽高」）。
  **排在「合计」「总计」下面、宽高写全了的行**也进 `unsized`、记着排在合计下面（2026-11-09 第三轮：原先两种读法都丢，
  写得越全反倒越像没写）；宽高写成「约1200」「1200mm」的那一格只在这一路认出数来（`_size_text`），`rows` 照旧只认纯数字。
  认法见 `_unsized_row`，可调的参数在 `config/check_rules.yaml` 的 `unsized_rows` 段（`UNSIZED_DEFAULTS` 同值）。
- 数字格转文字（编号、表头这些文字列里偶尔是数字格）走 `bll/numfmt.cell_text`（2026-10-04，
  这一波收成的那一份）：原先 `str(浮点)` 会把公式格子的浮点噪声原样写出来。

本模块只管**表体**：`PieceRow` / `ExtraRow` 两个数据类与并档函数 `merge_piece_rows` 与载体无关
（XLS 与打印成 PDF 的同一份合同都用），`find_piece_table` 是 XLS（xlrd）那一路的读取；
PDF 那一路在 `bll/parsers/pdf_contract.py`，读出来的也是 `PieceRow`。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

import xlrd

from bll.numfmt import cell_text, parse_num

# 附加计费行的认法（数量、单价那两条正则与 `ExtraRow`）2026-11-24 起只在 `bll/parsers/extra_rows.py` 一份
from bll.parsers.extra_rows import ExtraRow, read_fee_row  # noqa: E402,F401 - 原处再导出（老调用方按 piece_table.ExtraRow 取）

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
class PieceTable:
    """一张逐片明细表体的读取结果。`rows` 为空即「这张表不是逐片明细」。"""

    header_row: int = -1
    cols: dict[str, int] = field(default_factory=dict)
    rows: list[PieceRow] = field(default_factory=list)
    extras: list[ExtraRow] = field(default_factory=list)
    #: 新认的附加计费（2026-11-24，`extra_rows` 文件头）：写着金额的 / 没写金额的。只在 `find_piece_table(all_fees=True)` 时收，
    #: 缺省读法这两格恒空——ERP 直连录入、整理页取合同的钱读到的 `extras` 一行不多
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
    #: **不进 `rows`**——合同、价档、单据渲染读的是 `rows`，逐字不变。料单那条（`xls_material.parse_material_list`）
    #: 也只在 `with_unsized=True` 时收它们（2026-11-09 复核 sheets-1：只有核对框读 Excel 时这么传），
    #: 导入、整理、报价、收件箱照旧不收。怎么才算一片见 `_unsized_row`
    unsized: list[PieceRow] = field(default_factory=list)
    #: 与 `unsized` 一一对应：(收进来那一刻 `rows` 已有几行, 这一行是不是排在「合计」「总计」下面)。
    #: 前一格让 `xls_material` 按原来的先后插回去（2026-11-09 复核 sheets-5：原先一律追加在表尾，
    #: 转出来的单据上同一个产品名称印两遍）；后一格说「合计」管不管它（合计下面的不拿去跟合计对账）
    unsized_at: list[tuple[int, bool]] = field(default_factory=list)
    #: 「编号」那一列其实是「位置」「使用部位」这种代用列（`POSITION_HEADERS`）：这种表不收没写宽高的行（2026-11-09 复核 sheets-9）
    no_from_position: bool = False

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


#: 半径那一格写成字的样子（NFKC、去掉空白与千分位之后）：「R1578」「R=1578」「R:1578」「1578mm」「R1578mm」「约R1578」
#: （2026-11-09 武清员工尺寸表写「R1578」；复核 sheets-10 补了带 mm、千分位、全角、「约」开头的写法）
_RADIUS_TEXT_RE = re.compile(r"^约?(?:R[=:]?)?(\d+(?:\.\d+)?)(?:mm)?$", re.IGNORECASE)
#: 「Φ1578」「φ1578」「Ø1578」写的是直径，不是弯钢半径（2026-11-09 复核 sheets-10）
_DIAMETER_RE = re.compile(r"^约?[ΦφØø⌀]")


def _radius(sheet: xlrd.sheet.Sheet, r: int, c: int) -> float | None:
    """「半径」「弯钢半径」那一格：数字照取，写成「R1578」「R=1578」的也认（2026-11-09 武清员工尺寸表就这么写）。

    2026-11-09 复核 sheets-10：先 NFKC（全角「Ｒ１５７８」）、去千分位，结尾的「mm / ㎜」与开头的「约」照认；
    「Φ / φ」开头的是直径，不当半径；0 和负数当没写（原先读成 0 / -1578，编号下印「R0」「R-1578」、配置许写「弯」，
    核对时负数还会跟图上的正半径比出一条假的「弯钢半径对不上」）。"""
    got = _num(sheet, r, c)
    if got is None:
        text = re.sub(r"[,\s]", "", unicodedata.normalize("NFKC", _text(sheet, r, c)))
        if not text or _DIAMETER_RE.match(text):
            return None
        m = _RADIUS_TEXT_RE.match(text)
        got = float(m.group(1)) if m else None
    return got if got is not None and got > 0 else None


#: 宽、高那一格写成带字的数（NFKC、去掉空白与千分位之后）：「约1200」「1200mm」「1200毫米」「约1200mm」（2026-11-09 第三轮）
_SIZE_TEXT_RE = re.compile(r"^约?(\d+(?:\.\d+)?)(?:mm|毫米)?$", re.IGNORECASE)


def _size_text(sheet: xlrd.sheet.Sheet, r: int, c: int) -> float | None:
    """宽、高那一格 `_num` 读不出时再认一次带字的数：「约1200」「1200mm」「１２００」（2026-11-09 第三轮，照 `_radius` 那样）。
    **只在收没写全宽高的行那一路、`_num` 交回 None 时才调**（`find_piece_table` → `PieceTable.unsized`，只有核对框那一读收它们）：
    缺省读法照旧只认 `_num`，导入、整理、报价读出来的逐字不变。认不出数的（「见图」「具体尺寸见图纸」）、0 当没写。"""
    if r >= sheet.nrows or c >= sheet.ncols or c < 0 or sheet.cell(r, c).ctype != xlrd.XL_CELL_TEXT:
        return None
    text = re.sub(r"[,\s]", "", unicodedata.normalize("NFKC", str(sheet.cell(r, c).value)))
    m = _SIZE_TEXT_RE.match(text) if text else None
    got = float(m.group(1)) if m else None
    return got if got else None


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


#: 没写宽高的行收不收：几格可调的缺省（2026-11-09 复核 sheets-3；同日第二轮加 `skip_patterns`、收窄 `skip_words` 比的范围；
#: 第三轮加 `remark_words` / `remark_prefixes` / `size_words`）。
#: **与 config/check_rules.example.yaml 的 `unsized_rows` 段逐项同值**（用例钉着）——装机那天铺出来的 check_rules.yaml
#: 之后覆盖安装原样保留，老机器上没有这一段，照这里查。
#: - `max_qty`：数量超过它的不收（落款里的电话、单号被读成数量）；
#: - `skip_words`：**编号、配置那两格**里有这几样字就不收（附加计费、合计、汇总、落款，大合同那种「3m以内具体尺寸见明细」
#:   价档行），NFKC、去空白之后按「包含」比。宽高、备注那几格不比（2026-11-09 第二轮：宽高写「见图」「具体尺寸见图纸」、
#:   备注写「尺寸以图纸标注为准」「公差2mm以内」的正是要收的那几片，原先拿整行去比，把它们挡成了「核对框 2 里没有这一号」）。
#:   单字「注」不在里面：编号以「注」开头的程序本来就不收（`_unsized_row` 第一道），配置里的「注胶」是一道工序；
#: - `skip_patterns`：编号那一格（NFKC、去空白之后）对得上其中一个正则（`re.search`）就不收——分组、楼层、批次、备片行
#:   （「2层 | 12」「1#楼 | 30」「1F | 12」「第1批 | 30」「备片2 | 2」，2026-11-09 第二轮：原先写死一条「数字 + 一两个字」，
#:   「2号」这种编号被它挡掉，「1F」「第1批」「备片2」又挡不住）。只比编号那一格：配置「12钢化」也是「数字 + 两个字」。
#:   2026-11-09 第三轮补了「第1批次」「B1层」「地下1层」「1-3层」「1~3层」「1F-2F」；「1上」「1下」「3左」「1东侧」这种
#:   方位写法是真编号，第一条不挡它（「F1」「1F-01」「2号A」「B1」本来就对不上哪一条）；
#: - `remark_words` / `remark_prefixes`（2026-11-09 第三轮）：序号、编号、配置、宽、高以外的文字格（备注、没有表头名的那几列、
#:   从这几列开头的合并格）里有 `remark_words`、或以 `remark_prefixes` 开头，这一行就不收——手编号的表编号那一格只是流水号
#:   （「3 | … | 注：另有备片3片」「4 | … | 运费另计」「12 | … | 合计」），第二轮只比编号、配置两格，把它们收成了玻璃。
#:   只放这一组「强词」：备注里写「尺寸以图纸标注为准」「公差2mm以内」「制单：张三」的照收（`skip_words` 里的「以内」「制单」不比）。
#:   序号那一格照旧比整张 `skip_words`（订单版式「汇总 | 12 | … | 12」）；
#: - `size_words`（2026-11-09 第三轮）：宽、高那一格**只写着**这几个字（结尾的冒号不算）也是汇总行（「 | 3 | | 小计 | | 3」）；
#:   宽高那两格别的字一律不比（「见图」「具体尺寸见图纸」的正是要收的那几片）。
UNSIZED_DEFAULTS: dict = {
    "max_qty": 9999,
    "skip_words": ["合计", "小计", "总计", "共计", "汇总", "总数", "总片数", "累计", "统计", "备注", "单价", "金额",
                   "定金", "订金", "余款", "运费", "电话", "地址", "日期", "签字", "盖章", "制单", "审核",
                   "联系人", "手机", "传真", "开户", "账号", "税号", "以内", "具体尺寸", "见明细", "见料单"],
    "skip_patterns": [r"^\d+(?:\.\d+)?(?!号$)(?!(?:[上下左右前后内外中]|[东南西北][侧边面]?)$)[一-龥]{1,2}$",
                      r"^\d+#(?:楼|栋|座|单元)$",
                      r"^-?(?:地下|[Bb])?\d+(?:[Ff]|层)$",
                      r"^第\d+(?:批次?|层次?|次|期|区|栋|座|组|段|排)$",
                      r"^(?:地下|[Bb])?\d+(?:[Ff]|层)?[-~〜—–至到](?:地下|[Bb])?\d+(?:[Ff]|层)$",
                      r"^(?:备片|备用|备品|样片|样品)"],
    "remark_words": ["合计", "小计", "总计", "共计", "汇总", "总数", "总片数", "累计", "统计", "运费", "单价", "金额",
                     "定金", "订金", "余款"],
    "remark_prefixes": ["注:", "注：", "备注"],
    "size_words": ["合计", "小计", "总计", "汇总"],
}
#: 编号那一格是「3个」「5块」「156.55米」这种量词写法：附加计费、片数，不是一片玻璃（2026-11-09 复核 sheets-3：
#: 合同表里「调弧3个 | 3 | 300元/个 | 900」原先被收成了玻璃）。这是读表的样子判据，不是可调的词表
_QTY_WORD_RE = re.compile(r"\d+(?:\.\d+)?(?:个|块|片|米|件|套|根|张)")


def _nfkc_compact(text: str) -> str:
    return _compact(unicodedata.normalize("NFKC", str(text or "")))


def _compile_patterns(items) -> tuple[re.Pattern, ...]:
    """配置里写的正则一条条编译；写坏了的那一条不用、照旧读表（说进运行记录），别的照用。"""
    out = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            out.append(re.compile(item.strip()))
        except re.error as exc:
            import sys

            print(f"[piece_table] check_rules.yaml 的 unsized_rows.skip_patterns 有一条写坏了，没用它：{item!r}（{exc}）",
                  file=sys.stderr, flush=True)
    return tuple(out)


def _unsized_params(cfg: dict | None = None) -> dict:
    """没写宽高的行收不收的那几格（`UNSIZED_DEFAULTS`）：先读 check_rules.yaml 的 `unsized_rows` 段，缺什么、写坏了用缺省。
    `skip_patterns` 交回的是编译好的正则。一张表最多读一次，而且只在碰到编号那一格像个编号、宽高没写全的行时才读
    （`_unsized_row`），别的表一次都不读配置。"""
    if cfg is None:
        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:  # noqa: BLE001 - 配置读不出：按缺省收，不让读表整个抛异常
            cfg = {}
    section = cfg.get("unsized_rows") if isinstance(cfg, dict) else None
    if not isinstance(section, dict):
        section = {}
    out = {"max_qty": UNSIZED_DEFAULTS["max_qty"], "skip_patterns": _compile_patterns(UNSIZED_DEFAULTS["skip_patterns"])}
    got = parse_num(section.get("max_qty"))
    if got is not None and 1 <= got < 1e12:
        out["max_qty"] = int(got)
    # 四张词表：写成一张单子就照它（写空 = 这一道不挡），不是单子用缺省；比之前一律 NFKC、去空白（「注：」写全角半角都一样）
    for key, given in (("skip_words", section.get("skip_words")), ("remark_words", section.get("remark_words")),
                       ("remark_prefixes", section.get("remark_prefixes")), ("size_words", section.get("size_words"))):
        items = given if isinstance(given, (list, tuple)) else UNSIZED_DEFAULTS[key]
        out[key] = tuple(dict.fromkeys(w for w in (_nfkc_compact(x) for x in items) if w))
    patterns = section.get("skip_patterns")
    if isinstance(patterns, (list, tuple)):
        out["skip_patterns"] = _compile_patterns(patterns)
    return out


def _junk_text_cells(sheet: xlrd.sheet.Sheet, r: int, cols: dict[str, int], knobs: dict) -> bool:
    """这一行除编号、配置、序号以外的文字格像不像汇总 / 说明行（2026-11-09 第三轮，见 `UNSIZED_DEFAULTS` 的 `remark_words`）：
    - 宽、高那一格只写着 `size_words`（「小计」「合计：」）→ 像；那两格别的字一律不看（「见图」「具体尺寸见图纸」照收）；
    - 别的格子（备注、没有表头名的列、面积 / 单价 / 金额那几列写成字的、从这几列开头的合并格——xlrd 只在合并区左上角那一格给字）
      里有 `remark_words`，或以 `remark_prefixes` 开头（「注：另有备片3片」「备注：…」）→ 像。"""
    h_c, w_c = _col(cols, "height_mm"), _col(cols, "width_mm")
    for c in (h_c, w_c):
        if _nfkc_compact(_text(sheet, r, c)).rstrip(":") in knobs["size_words"]:
            return True
    own = {h_c, w_c, _col(cols, "glass_no"), _col(cols, "mark"), _col(cols, "config"), _col(cols, "seq")}
    for c in range(sheet.ncols):
        if c in own or sheet.cell(r, c).ctype != xlrd.XL_CELL_TEXT:
            continue
        text = _nfkc_compact(sheet.cell(r, c).value)
        if text and (any(w in text for w in knobs["remark_words"]) or text.startswith(knobs["remark_prefixes"])):
            return True
    return False


def _unsized_row(sheet: xlrd.sheet.Sheet, r: int, cols: dict[str, int], config: str,
                 merged_config: dict[int, int], remark_c: int, price_c: int, amount_c: int,
                 params: Callable[[], dict], *, height: float | None = None,
                 width: float | None = None) -> PieceRow | None:
    """宽高没写全、编号那一格有字、数量是正整数的一行 → 一片没写（全）尺寸的玻璃（见 `PieceTable.unsized`）；不像就回 None。
    调用方只在表上有明写的「编号」列时才调（不认「位置」那种代用列，`PieceTable.no_from_position`）。
    `height` / `width` 是调用方读到的那两格：只写了一格的（2026-11-09 第二轮）那一格照留，判据与两格都空着的一样。
    两格都给了的（2026-11-09 第三轮：排在「合计」下面、宽高写全了的一片，或宽高写成「约1200」「1200mm」认出了数的一片）
    数量那一格可以空着（同合计上面写全了宽高的行一样，空着就记空）；写了就照下面那条核。

    2026-11-09 复核 sheets-3 收紧（原先只有一张十个词的黑名单，没写「共计」的附加计费、「汇总」「总片数」合计行、
    分组行「二层 | 12」、落款「电话： | 13812345678」都被收成了玻璃，还继承上面那组的产品名称）：
    - 编号要带数字、不带冒号、不以「注」开头、不是「3个」「5块」这种量词写法，也对不上 `skip_patterns`（分组、楼层、批次、备片）；
    - 编号、配置、序号那几格里没有 `skip_words`（同日第二轮：宽高、备注不比，见 `UNSIZED_DEFAULTS`）；
    - 宽、高那一格不是只写着 `size_words`（「小计」，2026-11-09 第三轮）；别的文字格（备注、没有表头名的列、从这几列开头的合并格）
      里没有 `remark_words`、也不以 `remark_prefixes` 开头（2026-11-09 第三轮：手编号的表编号那一格只是流水号，「运费另计」「合计」
      「注：另有备片3片」写在备注里，第二轮把这几行收成了玻璃）；
    - 数量是 1～`max_qty` 的整数（宽高两格都给了的可以空着）；
    - 单价那一格不是「300元/个」这种字（那是附加计费）；写了金额就要有面积（只有金额的是一笔费用）。
    这一行自己写着的面积、单价、金额照读（2026-11-09 复核 sheets-5：原先只取编号、数量、备注，原件写着的数丢了）。
    `params` 交回那几格（`_unsized_params`），编号那几道过了才调——空行不为它读配置。"""
    no = _glass_no(sheet, r, cols).strip()
    norm_no = _nfkc_compact(no)
    if (not norm_no or not re.search(r"\d", norm_no) or ":" in norm_no
            or norm_no.startswith("注") or _QTY_WORD_RE.search(norm_no)):
        return None
    knobs = params()
    if any(p.search(norm_no) for p in knobs["skip_patterns"]):
        return None
    own_config = ""
    if "config" in cols:
        own_config = _text(sheet, r, cols["config"])
        if not own_config and r in merged_config:
            own_config = _text(sheet, merged_config[r], cols["config"])
    norm_config = _nfkc_compact(own_config)
    norm_seq = _nfkc_compact(_text(sheet, r, _col(cols, "seq")))
    if any(w in norm_no or w in norm_config or w in norm_seq for w in knobs["skip_words"]):
        return None
    if _junk_text_cells(sheet, r, cols, knobs):
        return None
    qty = _num(sheet, r, _col(cols, "qty"))
    if qty is None and height is not None and width is not None:
        pass                                     # 宽高写全了的一片：数量空着就记空（同合计上面写全了宽高的行）
    elif qty is None or qty < 1 or qty != int(qty) or qty > knobs["max_qty"]:
        return None
    if 0 <= price_c < sheet.ncols and sheet.cell(r, price_c).ctype == xlrd.XL_CELL_TEXT:
        price_text = _nfkc_compact(sheet.cell(r, price_c).value)
        if "元" in price_text and "/" in price_text:
            return None
    area = _num(sheet, r, _col(cols, "total_area_m2"))
    amount = _num(sheet, r, amount_c)
    if amount is not None and area is None:
        return None
    seq = _num(sheet, r, _col(cols, "seq"))
    return PieceRow(
        product_config=own_config or config, glass_no=no, seq=int(seq) if seq is not None else None,
        width_mm=width, height_mm=height,
        qty=int(qty) if qty is not None else None, total_area_m2=area, unit_price=_num(sheet, r, price_c), amount=amount,
        remark=_text(sheet, r, remark_c) if remark_c >= 0 else "",
        radius_mm=_radius(sheet, r, _col(cols, "radius")) if "radius" in cols else None)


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
#: 我们自己出的图纸清单 / 玻璃尺寸表里异形片分了列（「宽1（mm）」「宽2」「高1」…，2026-11-24）：第一个当宽 / 高那一列，
#: 后面几个记成 `width_mm+<列号>` / `height_mm+<列号>`，读的时候取几格里最大的那一个（= 外接框的宽 / 高，同出表那一边
#: `features.side_lists`）。不认的话那两份产物再放进核对框、整理框，一片都读不回来
_NUMBERED_SIDE_RE = re.compile(r"^(宽|高)([1-9]\d?)(?:[（(].*)?$")


def side_cols(cols: dict, base: str) -> list[int]:
    """宽（`width_mm`）或高（`height_mm`）那几列：表头写着「宽1、宽2…」时是几列（从左到右），别的就是那一列；没有回空列表。"""
    out = [cols[base]] if base in cols else []
    out += [c for k, c in sorted(cols.items(), key=lambda kv: kv[1]) if k.startswith(base + "+")]
    return out


def _side_num(sheet: xlrd.sheet.Sheet, r: int, cols: dict, base: str) -> float | None:
    """这一行的宽 / 高：几列里写着数的取最大那一个（只有一列时就是 `_num` 那一格）。"""
    vals = [v for c in side_cols(cols, base) if (v := _num(sheet, r, c)) is not None]
    return max(vals) if vals else None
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
        # 表上没有合同价 / 单价那一列时才用它（`_locate_header`）
        put("unit_price_alt")
    elif compact.startswith(("单价", "合同单价", "合同价")):
        put("unit_price")
    elif compact.startswith("金额"):
        put("amount")
    elif compact.startswith("备注"):
        put("remark")


def _locate_header(sheet: xlrd.sheet.Sheet) -> tuple[int, int, dict[str, int], bool] | None:
    """找表头。返回 (表头行, 明细起始行, 列位映射, 编号列是不是「位置」那种代用列)；不是这种表体返回 None。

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
        position_no = False
        if alt is not None and "glass_no" not in cols:
            cols["glass_no"] = alt
            loose = texts.get(alt) != "位置"
            position_no = True      # 2026-11-09 复核 sheets-9：记下来，这种表不收没写宽高的行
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
        return r, r + (2 if used_sub_row else 1), cols, position_no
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
    """附加计费行（今天那一条）：单价列是「300元/个」这类文本才算，否则不是。认法在 `extra_rows.read_fee_row(strict=True)`。"""
    if price_c < 0:
        return None
    price_cell = sheet.cell(r, price_c) if price_c < sheet.ncols else None
    if price_cell is None or price_cell.ctype != xlrd.XL_CELL_TEXT:
        return None
    got = read_fee_row(text, price_text=str(price_cell.value), amount=_num(sheet, r, amount_c), strict=True)
    return got[1] if got is not None else None


def _read_fee_candidate(sheet: xlrd.sheet.Sheet, r: int, cols: dict, first_text: str,
                        price_c: int, amount_c: int):
    """新认法（`all_fees=True`）：这一行的名目可能在第一列、编号列或配置列（对账单「3 | 运费 | … | 60000」名目在编号那一列），
    纯数字的格子（序号）不当名目。回 (档, ExtraRow) 或 None；今天那一条认出来的也算新认的（它不在第一列，原来那条没认到）。"""
    names = [first_text]
    for key in ("glass_no", "config"):
        if key in cols:
            names.append(_text(sheet, r, cols[key]))
    price_text, unit_price = "", None
    if 0 <= price_c < sheet.ncols:
        cell = sheet.cell(r, price_c)
        if cell.ctype == xlrd.XL_CELL_TEXT:
            price_text = str(cell.value)
        else:
            unit_price = _num(sheet, r, price_c)
    amount = _num(sheet, r, amount_c)
    qty = _num(sheet, r, _col(cols, "qty"))
    area = _num(sheet, r, _col(cols, "total_area_m2"))
    for name in names:
        if not name or parse_num(name) is not None:
            continue
        got = read_fee_row(name, price_text=price_text, amount=amount, qty=qty, area=area, unit_price=unit_price,
                           strict=False)
        if got is not None:
            bucket, row = got
            return ("more" if bucket == "strict" else bucket), row
    return None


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


def _read_grand_total_row(sheet: xlrd.sheet.Sheet, r: int, table: PieceTable) -> None:
    """「总计」行里**显示格式写着名字**的钱（2026-11-24 比对组组2 委外单：`金额: 18492.07 | 附费: 900 | 总额: 19392.07`）：
    「总额」「合计」当这张表的合计金额，「附费」「附加费」记一行附加计费（名目就叫它，表上没写是什么费）。
    只在 `all_fees=True` 时读（核对框、导入），格子不跟表头对齐，同 `_read_subtotal_row` 只认名字写在格式里的那几格。"""
    from bll.check.table_read import xls_format_label

    book = getattr(sheet, "book", None)
    for c in range(sheet.ncols):
        cell = sheet.cell(r, c)
        if cell.ctype != xlrd.XL_CELL_NUMBER:
            continue
        label = _compact(xls_format_label(book, cell)).rstrip("：:")
        if label.startswith(("总额", "合计", "总金额")) and table.total_amount is None:
            table.total_amount = float(cell.value)
        elif label.startswith(("附费", "附加费")):
            table.more_extras.append(ExtraRow(name=label, amount=float(cell.value)))


#: 表体那一行打头的几种说法（「产品名称：」分组、小计 / 总计 / 合计、附加计费「…共计」、注 / 备注），`_lead_label` 只认这几种
_LEAD_RE = re.compile(r"^(?:产品名称|小计|总计|合计|注|备注)|共计")


def _lead_label(sheet: xlrd.sheet.Sheet, r: int, lead: int) -> str:
    """表不是从第一列起的（2026-12-12 照片实见：照原样排出来的表左边多出几列页边，「编号」那一列落在 D 列）：A 列空着时，
    在 A 列到表的第一列之间找打头的那一格——只认 `_LEAD_RE` 那几种说法，别的照旧当 A 列是空的（数据行一个字不动）。"""
    for c in range(1, lead + 1):
        text = _text(sheet, r, c)
        if text:
            return text if _LEAD_RE.search(_compact(text)) else ""
    return ""


def find_piece_table(sheet: xlrd.sheet.Sheet, *, all_fees: bool = False) -> PieceTable | None:
    """读一张工作表的逐片明细表体；不是这种版式返回 None（`rows` 可能为空）。
    `all_fees`（2026-11-24，只有导入、重解析与核对框读文件这么传）：今天那一条认不出的附加计费（不带「共计」的整笔运费、木箱…）
    也收进 `more_extras` / `unpriced_extras`；缺省 False 与改动之前逐字一样。"""
    found = _locate_header(sheet)
    if found is None:
        return None
    header_row, data_row, cols, position_no = found
    table = PieceTable(header_row=header_row, cols=cols, no_from_position=position_no)
    knobs: list[dict] = []                        # 没写宽高的行收不收那两格：要用时才读、一张表读一次

    def unsized_knobs() -> dict:
        if not knobs:
            knobs.append(_unsized_params())
        return knobs[0]

    h_c, w_c = cols["height_mm"], cols["width_mm"]
    price_c, amount_c, remark_c = (_col(cols, "unit_price"), _col(cols, "amount"),
                                   _col(cols, "remark"))
    config = ""
    table_done = False
    group_start = 0                               # 这一组（「产品名称」管到的那几行）从 rows 的第几行起
    merged_config = _merged_lookup(sheet, _col(cols, "config"))

    lead = min(cols.values()) if cols else 0
    for r in range(data_row, sheet.nrows):
        first_text = _text(sheet, r, 0)
        if not first_text and lead > 0:
            first_text = _lead_label(sheet, r, lead)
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
                if all_fees:
                    _read_grand_total_row(sheet, r, table)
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

        height, width = _side_num(sheet, r, cols, "height_mm"), _side_num(sheet, r, cols, "width_mm")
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
                radius_mm=_radius(sheet, r, _col(cols, "radius")) if "radius" in cols else None,
            ))
            continue

        if "共计" in first and not table_done:
            extra = _read_extra_row(sheet, r, first_text, price_c, amount_c)
            if extra is not None:
                table.extras.append(extra)
                continue

        if all_fees and not table_done:
            fee = _read_fee_candidate(sheet, r, cols, first_text, price_c, amount_c)
            if fee is not None:
                bucket, extra = fee
                (table.more_extras if bucket == "more" else table.unpriced_extras).append(extra)
                continue

        if first.startswith("注") or first.startswith("备注"):
            table.notes.append(first_text)
            continue

        # 宽高没写全、写了编号和数量的一行（2026-11-09 武清 S 弧；同日第二轮：只空着宽或只空着高的也算，读到的那一格照留）：
        # 只记进 `unsized`，`rows`、附加计费、备注一行不动。排在附加计费与备注两道之后（2026-11-09 复核 sheets-3：原先排在前面，
        # 「注：本单另有备片 | 3」进不了 notes）；「合计」下面的不继承上面那组的产品名称（合计把那几组收了口，这一格空着就是没写）。
        # 2026-11-09 第三轮：「合计」「总计」下面宽高写全了的一行也进 `unsized`（宽高照留、记着排在合计下面，不拿去跟合计对账）——
        # 原先整行丢掉，核对报告说「核对框 2 里没有这一号」，只写了一格的却说「没写高」；宽高写成「约1200」「1200mm」的那一格
        # 在这一路照 `_size_text` 认出数来（缺省读法不收 `unsized`，`rows` 照旧只认 `_num`，逐字不变）
        if "glass_no" in cols and not position_no and (height is None or width is None or table_done):
            loose = _unsized_row(sheet, r, cols, "" if table_done else config, merged_config, remark_c,
                                 price_c, amount_c, unsized_knobs,
                                 height=height if height is not None else _size_text(sheet, r, h_c),
                                 width=width if width is not None else _size_text(sheet, r, w_c))
            if loose is not None:
                table.unsized.append(loose)
                table.unsized_at.append((len(table.rows), table_done))

    return table
