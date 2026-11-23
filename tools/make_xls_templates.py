"""把厂里的空白单据（Excel）变成带占位符的模板：加工承揽合同、订单。

用法：
    .venv\\Scripts\\python.exe tools\\make_xls_templates.py            # 两份都生成
    .venv\\Scripts\\python.exe tools\\make_xls_templates.py 合同        # 只生成其中一份
    .venv\\Scripts\\python.exe tools\\make_xls_templates.py 合同 别的原版.xls 输出.xlsx

为什么要这一步
--------------
- 2026-09-14 用户第一轮：「docs 里有大合同模板和合同模板02.28，订单导出必须按照那两个格式来」
  → 补上《加工承揽合同》（Excel 逐片明细），大合同那一路（Word）早已有，见
  `tools/make_contract_template.py`。
- 2026-09-14 用户第二轮：「导出订单和导出合同是两回事，应该有两个键」，并放进来两份空白原版
  `合同.xls` 与 `订单.xls` → **《订单》是第三种单据**，抬头写「锦绣前程玻璃有限责任公司订单」，
  表体多一个「序号」列、尾部是「合计金额 / 预付订金 / 应付余额」与「业务经理 / 客户确认 / 制单人」，
  **没有合同条款**（只有一句质量说明）。合同是合同，订单是订单，两份模板、两个按钮。

口径（两份一样，也与 Word 那一路一致）
--------------------------------------
- **条款一字不动**：抬头、备注、落款、加工要求栏尾部的收款账户，全部按原版搬；只把要填的格换成 `{{键}}`。
- **本厂的东西不留在模板里**（2026-09-28 用户：软件不只给一家厂用，写死的内容不能影响别的公司）：
  抬头与落款里的厂名、地址、电话，加工要求栏尾部的收款户头（公司名称 / 开户行 / 账号 / 行号），
  备注里「协商不成，可向……起诉」的法院，一律换成 `{{company_*}}`，出单据时由本厂资料
  （`config/company.yaml`，按公司下发，见 `bll/company.py`）填。**按位置认，不按字认**：
  这里一个字都不写原版那家厂的名字，换一家厂的原版照样认得出。
- **版式照搬**：列宽、行高、合并、字体、字号、对齐、边框逐格从原版读出来再写进 xlsx。
- **预印的样例数字一律清空**：合计行的 0、预付定金的 0.00、「合计金额 / 预付订金 / 应付余额」那三个 0。
  留着就会被当成「这一单不收定金、金额为零」（铁律 3：缺值如实说，绝不用 0 顶替）。
- **加工要求栏只留抬头 + `{{requirements}}` + 原版的收款账户尾巴**：原版预印的
  「精磨四边 / 钢化打CCC标 / 裸片自提…」是空白表上的样例，没人答过就印上去等于编数。

为什么用 `合同.xls` 而不是 `合同模板02.28.xls`（2026-09-14 核对）
----------------------------------------------------------------
两份是同一种单据的两个年份。`合同.xls` 与厂里**真开出去的那几份**
（`samples/26.8.13 山东冠鲁`、`26.8.19 米兰之窗`）在列宽、合并、付款方式行的排法、
落款行数上**逐项吻合**；02.28 那份是 2022 年的老版（列宽不同、落款多一行「税号」、
付款方式把标签和数字挤在一格）。故默认用 `合同.xls`，02.28 留作找不到时的兜底。

为什么输出是 .xlsx：openpyxl 只能写 xlsx；本工程也早就是「老 .xls 只读」。
xlrd 1.2 两种都能开，所以自己出的单据自己还能再导进来
（往返锁在 `tests/test_exports_contract_xls.py` / `tests/test_exports_order_xls.py`）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: xlrd 的边框线型 → openpyxl 的 style 名
_BORDER_STYLES = {0: None, 1: "thin", 2: "medium", 3: "dashed", 4: "dotted",
                  5: "thick", 6: "double", 7: "hair"}
#: xlrd 的水平对齐 → openpyxl（0 = 常规，openpyxl 用 None 表示）
_H_ALIGN = {0: None, 1: "left", 2: "center", 3: "right", 4: "fill", 5: "justify",
            6: "centerContinuous", 7: "distributed"}
_V_ALIGN = {0: "top", 1: "center", 2: "bottom", 3: "justify", 4: "distributed"}

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_REQUIREMENT_HEAD = "加工要求："
_REQUIREMENT_TAIL_ANCHOR = "公司名称："
#: 加工要求栏尾巴上的收款户头：标签 → 换成的本厂占位格（标签留着，后面那家厂自己的值换掉）
_TAIL_COMPANY = ((r"公司名称：", "{{company_name}}"),
                 (r"开户行：", "{{company_bank_name}}"),
                 (r"账\s*号：", "{{company_bank_account}}"),
                 (r"行\s*号：", "{{company_bank_code}}"))

#: 打印设置：照抄厂里**真开出去的那几份**（2026-09-14 用 Excel 读 PageSetup 实测）。
#: A4 横向、页边距很窄、整表缩放到一页（Zoom=False + FitToPagesWide/Tall=1）——
#: samples/26.8.13 山东冠鲁（34 行）与 26.8.19 米兰之窗（28 行）都是这个设置，各自印成一页。
#: 空白模板 02.28 那份是 Zoom=100，那只是它从没被填过。xlrd 读不到这些，写成常量并注明出处。
_PAGE = {"orientation": "landscape", "fit_width": 1, "fit_height": 1,
         "margins": {"left": 22.32 / 72, "right": 13.68 / 72, "top": 14.15 / 72,
                     "bottom": 11.52 / 72, "header": 11.52 / 72, "footer": 11.52 / 72}}


class Spec:
    """一份模板怎么做：原版在哪、输出到哪、哪几格换成占位符、哪几格清空。"""

    def __init__(self, name, sources, dst, substitutions, clear_cells,
                 skip_merges=(), requirement_cell=None, optional_keys=(), sheet_index=0,
                 blank_requirement=False):
        self.name = name
        #: 原版上「加工要求 / 备注」那一栏本来就是空的（外协单：空白表上那一格什么都没印）——
        #: 空着不算认错了格，直接放 `{{requirements}}`
        self.blank_requirement = bool(blank_requirement)
        #: 原版工作簿里的第几张表（`合同+明细.xls` 是两张：0 合同、1 明细）
        self.sheet_index = sheet_index
        #: 随原版年份有无的键：没放进去只是提一句，不算出错（比如老版落款才有的「税号」）
        self.optional_keys = set(optional_keys)
        self.sources = [Path(s) for s in sources]
        self.dst = Path(dst)
        self.substitutions = substitutions
        self.clear_cells = set(clear_cells)
        self.skip_merges = set(skip_merges)
        #: 加工要求栏的 (行, 列)；None = 自己找（首个以「加工要求」开头的格）
        self.requirement_cell = requirement_cell

    def source(self) -> Path | None:
        for p in self.sources:
            if p.is_file():
                return p
        return None


#: 日期空格：「2026 年 0月 日」「2022 年   月 10 日」都算。**整段换掉**，不是往后面贴一个占位符
#: ——贴的后果是印出「交货日期：2026 年 09 月 30 日2026 年 月 日」（2026-09-14 实测踩到）。
_DATE_BLANK = r"\d{0,4}\s*年\s*\d{0,2}\s*月\s*\d{0,2}\s*日"

#: 《加工承揽合同》。合同号在需方那一行的最右格（`合同.xls` 的排法，与真实开出去的一致）。
#: 每条写成 (行, 列, 标签正则, 标签后面要丢掉的那段, 换成什么)：**留标签、丢标签后面的东西**。
#: 为什么不是「往标签后面贴一个占位符」：原版那几格带着**上一单留下的样例值**——合同号
#: 20260720051-1、提货方式上已经打好的 √、制单人的真人姓名、「2026 年 0月 日」。只贴不丢，
#: 就会把别人的单号和勾原样印到新合同上（2026-09-14 实测踩到），比空着严重得多（铁律 3）。
CONTRACT = Spec(
    name="加工承揽合同",
    sources=[ROOT / "docs" / "合同.xls", ROOT / "docs" / "合同模板02.28.xls"],
    dst=ROOT / "templates" / "加工承揽合同.xlsx",
    substitutions=(
        # 本厂那几格（2026-09-28）：抬头「<厂名>加工承揽合同」、「供方：<厂名>」、
        # 备注里的诉讼法院、左边落款的单位 / 地址 / 电话
        (1, 0, r"^", r".+?(?=加工承揽合同)", "{{company_name}}"),
        (2, 0, r"供方：\s*", r"[^\s]+", "{{company_name}}"),
        (20, 0, r"可向", r"[^，。,；;]+?(?=起诉)", "{{company_court}}"),
        (22, 0, r"供方：\s*单\s*位：", r".*", "{{company_name}}"),
        (23, 0, r"地\s*址：", r".*", "{{company_address}}"),
        (27, 0, r"电\s*话：", r".*", "{{company_phone}}"),
        (3, 0, r"需方：", r".*", "{{customer}}"),
        (3, 7, r"合同号：", r".*", "{{contract_no}}"),
        (2, 0, r"合同号：", r".*", "{{contract_no}}"),      # 02.28 老版把合同号挤在供方那一行
        (4, 0, r"订货时间：\s*", _DATE_BLANK, "{{order_date}}"),
        (4, 3, r"交货时间[:：]\s*", _DATE_BLANK, "{{delivery_date}}"),
        (5, 7, r"代办运输\s*（", r"[^）]*", "{{pickup_ship}}"),
        (5, 7, r"自提\s*（", r"[^）]*", "{{pickup_self}}"),
        # 预付定金 / 应结算货款的**数字写在标签右边那一格**（真实合同就是这么排的），
        # 这里只把老版预印在标签里的 0.00 去掉，不放占位符。
        (19, 1, r"预付定金[:：]", r".*", ""),
        (19, 3, r"提[(（]送[)）]货前应结算货款：", r".*", ""),
        (22, 5, r"需方：\s*单\s*位：", r".*", "{{customer}}"),
        (22, 6, r"需方：\s*单\s*位：", r".*", "{{customer}}"),
        (23, 5, r"地\s*址：", r".*", "{{customer_address}}"),
        (23, 6, r"地\s*址：", r".*", "{{customer_address}}"),
        (24, 5, r"代表人：", r".*", "{{customer_rep}}"),
        (24, 6, r"代表人：", r".*", "{{customer_rep}}"),
        (25, 5, r"开户行：", r".*", "{{customer_bank}}"),
        (25, 6, r"开户行：", r".*", "{{customer_bank}}"),
        (26, 5, r"账\s*号：", r".*", "{{customer_bank_account}}"),
        (26, 6, r"账\s*号：", r".*", "{{customer_bank_account}}"),
        (27, 5, r"电\s*话：", r".*", "{{customer_tel}}"),
        (27, 6, r"税\s*号：", r".*", "{{customer_tax_no}}"),
        (28, 6, r"电\s*话：", r".*", "{{customer_tel}}"),
    ),
    # 合计行的三个 0，以及付款方式行右边那两个数字格
    clear_cells=((18, 3), (18, 4), (18, 6), (19, 2), (19, 5), (19, 6)),
    # 02.28 老版最后一行明细的 B:E 是有人临时并过的残留，照搬会让那行没法逐格写
    skip_merges=((17, 18, 1, 5),),
    requirement_cell=(6, 7),
    # 落款的「税  号」只有 02.28 老版有；`合同.xls` 与真实开出去的那几份都没有这一行
    optional_keys=("customer_tax_no",),
)

#: 《<厂名>订单》。没有合同条款，尾部是合计金额 / 预付订金 / 应付余额与签字栏。
ORDER = Spec(
    name="订单",
    sources=[ROOT / "docs" / "订单.xls"],
    dst=ROOT / "templates" / "订单.xlsx",
    substitutions=(
        (0, 0, r"^", r".+?(?=订单\s*$)", "{{company_name}}"),     # 抬头「<厂名>订单」
        (1, 0, r"客户名称：", r".*", "{{customer}}"),
        (1, 4, r"订货日期：\s*", _DATE_BLANK, "{{order_date}}"),
        (1, 7, r"交货日期：\s*", _DATE_BLANK, "{{delivery_date}}"),
        (18, 0, r"业务经理：", r".*", "{{salesman}}"),
        # 原版这一格预印着一个真人姓名，整段丢掉——别人的名字印在自己开的单据上是编数
        (18, 7, r"制单人：", r".*", "{{preparer}}"),
    ),
    # 合计行的三个 0 与「合计金额 0 / 预付订金 0 / 应付余额 0」
    clear_cells=((14, 4), (14, 5), (14, 7), (16, 2), (16, 5), (16, 8)),
    requirement_cell=(4, 8),
)

#: 《订货明细》——《合同+明细》那种形式的第二张表（2026-09-14 用户「合同+明细是比较常见的
#: 形式，很多需要把明细的格式也做出来」）。合同那张写「产品名称 + 具体尺寸见明细 + 汇总」，
#: 逐片尺寸挂在这一张上。与订单最大的不同：**每个产品分组末尾有一行「小计」**。
DETAIL = Spec(
    name="明细",
    sources=[ROOT / "docs" / "合同+明细.xls"],
    dst=ROOT / "templates" / "明细.xlsx",
    sheet_index=1,
    substitutions=(
        (0, 0, r"^", r"[^\n]+(?=\n)", "{{company_name}}"),        # 抬头「<厂名>\n订货明细」
        (1, 0, r"客户名称：", r".*", "{{customer}}"),
        (1, 4, r"订货时间：\s*", _DATE_BLANK, "{{order_date}}"),
        (1, 7, r"交货时间[:：]\s*", _DATE_BLANK, "{{delivery_date}}"),
    ),
    # 合计行的三个数与「合计金额：/ 预付定金：/ 应付余额：」那三个（表体里的样例数字
    # 由 clear_body_numbers 统一清掉）
    clear_cells=((34, 4), (34, 5), (34, 7), (36, 2), (36, 5), (36, 7)),
    # 这一栏原版没有「加工要求：」抬头，正文直接写在格子里
    requirement_cell=(4, 8),
)

#: 《<厂名>外协加工单》（2026-11-22 用户：「现在有了外协单的格式」，空白原版 `docs/外协单.xls`）——本厂把自己做不了的
#: 那几片委托给外协厂家的单子。与上面三种的差别：产品名称是**第一列**（同一种产品的几行并成一格），没有「产品名称：」
#: 分组行；「合计」写在编号那一列；最右一栏叫「备注」、空白表上什么都没印；表尾是「委托单位 / 加工单位」与两个「确认：」。
#: 表体怎么摆在 `bll/exports_outsource_xls.py`（按表头文字认列，不用 `exports_piece_sheet.locate`）。
OUTSOURCE = Spec(
    name="外协单",
    sources=[ROOT / "docs" / "外协单.xls"],
    dst=ROOT / "templates" / "外协单.xlsx",
    substitutions=(
        (0, 0, r"^", r"[^\n]+(?=\n)", "{{company_name}}"),        # 抬头「<厂名>\n外协加工单」
        (2, 0, r"外协厂家：", r".*", "{{outsourcer}}"),
        (2, 6, r"外协工序：", r".*", "{{outsource_process}}"),
        (3, 0, r"委托日期：\s*", _DATE_BLANK, "{{order_date}}"),
        (3, 6, r"交货日期：\s*", _DATE_BLANK, "{{delivery_date}}"),
        # 表尾同一格里两样：委托单位是本厂、加工单位就是外协厂家（厂里填好的那十几份逐份如此）
        (9, 0, r"委托单位：", r"\S+", "{{company_name}}"),
        (9, 0, r"加工单位：", r".*", "{{outsourcer}}"),
    ),
    # 表体两行的总价与合计行的三个数：空白表上公式算出来的 0（留着就成了「这一单不要钱」，铁律 3）
    clear_cells=((6, 7), (7, 7), (8, 4), (8, 5), (8, 7)),
    requirement_cell=(6, 8),
    blank_requirement=True,
)

SPECS = (CONTRACT, ORDER, DETAIL, OUTSOURCE)


# ---------------------------------------------------------------- 搬运

def _cell_text(sheet, row: int, col: int) -> str:
    value = sheet.cell_value(row, col)
    if isinstance(value, float) and value == int(value):
        value = int(value)
    return "" if value is None else str(value)


def _requirement_text(original: str) -> str:
    """加工要求栏的模板文本：抬头 + `{{requirements}}` + 原版的收款账户尾巴（有就留）。

    原版预印的那几条加工口径（精磨四边 / 打CCC标 / 裸片自提…）是空白表上的样例，不照搬：
    没人答过的加工口径印到正式单据上就是编数（铁律 3）。这一栏怎么拼见
    `bll/exports_piece_sheet.build_requirements`。
    """
    idx = original.find(_REQUIREMENT_TAIL_ANCHOR)
    tail = ""
    if idx > 0:
        line_start = original.rfind("\n", 0, idx) + 1
        tail = _company_tail(original[line_start:])
    head = (_REQUIREMENT_HEAD + "\n{{requirements}}"
            if _REQUIREMENT_HEAD in original else "{{requirements}}")
    return f"{head}\n\n{tail}" if tail else head


def _company_tail(tail: str) -> str:
    """收款户头那几行：标签留着，标签后面那家厂自己的值换成本厂占位格（2026-09-28）。"""
    out: list[str] = []
    for line in tail.split("\n"):
        for label, repl in _TAIL_COMPANY:
            if re.search(label, line):
                new = _swap_after(line, label, r".*", repl)
                if new is not None:
                    line = new
                break
        out.append(line)
    return "\n".join(out)


def _swap_after(text: str, label: str, tail: str, repl: str) -> str | None:
    """把 `text` 里 `label` 后面紧跟的那段 `tail` 换成 `repl`，**标签与再后面的内容原样留着**。
    找不到标签、或标签后面不是 `tail` 就返回 None（这一条不适用，跳过）。

    不用 `re.sub` 的反向引用（`\\1`）：这份表要经常手改，反向引用写错一个反斜杠
    就会静默变成控制字符落进 xlsx（2026-09-14 真踩到，openpyxl 直接 IllegalCharacterError）。
    """
    m = re.search(label, text)
    if m is None:
        return None
    rest = text[m.end():]
    t = re.match(tail, rest)
    if t is None:
        return None
    return text[:m.end()] + repl + rest[t.end():]


def used_extent(sheet) -> tuple[int, int]:
    """这张表真正用到的 (行数, 列数)。

    `订单.xls` 的 `sheet.ncols` 是 **251**、nrows 89——后面全是空格子，只是被谁选中过、
    留下了列宽记录。照 ncols 搬过去，模板就成了 251 列宽、print_area 拉到 IQ89，
    打出来是一堆空白页。所以按「有值的格 + 合并区」算真实范围。
    """
    rows = cols = 0
    for r in range(sheet.nrows):
        for c in range(sheet.ncols):
            # 只有空格的格子算空：`合同+明细.xls` 的明细表在 K34 留了一个空格，
            # 当真就会多出一整列
            if str(sheet.cell_value(r, c) or "").strip():
                rows = max(rows, r + 1)
                cols = max(cols, c + 1)
    # 合并区**只用来定列数**（「备注 / 加工要求」那一栏常常横跨两列、格子本身是空的）；
    # 行数只按有值的格算——原版尾巴上常留着几行合并过的空行，跟过来就是几页空白
    for _rlo, _rhi, _clo, chi in sheet.merged_cells:
        cols = max(cols, chi)
    return rows, cols


def _copy_sheet(book, sheet, spec: "Spec", ws) -> None:
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    nrows, ncols = used_extent(sheet)
    for r in range(nrows):
        for c in range(ncols):
            text = "" if (r, c) in spec.clear_cells else _cell_text(sheet, r, c)
            cell = ws.cell(row=r + 1, column=c + 1)
            cell.value = text or None
            xf = book.xf_list[sheet.cell_xf_index(r, c)]
            src_font = book.font_list[xf.font_index]
            # **加粗看 weight，不能只看 `bold`**（2026-09-18 比对人工开出去的那份查出来的）：
            # xlrd 的 `font.bold` 是 BIFF 里那个早就不写的老标志位，厂里这几份空白原版上
            # 它逐格都是 0，真正带加粗的是 `weight`（正常 400 / 加粗 700）。只看 bold 的
            # 结果是**整张单据一格不加粗**——模板照搬版式这件事，字重是其中一格。
            cell.font = Font(name=src_font.name, size=src_font.height / 20.0,
                             bold=bool(src_font.bold) or src_font.weight >= 600,
                             italic=bool(src_font.italic),
                             underline="single" if src_font.underline_type else None)
            al = xf.alignment
            cell.alignment = Alignment(horizontal=_H_ALIGN.get(al.hor_align),
                                       vertical=_V_ALIGN.get(al.vert_align, "center"),
                                       wrap_text=bool(al.text_wrapped))
            bd = xf.border
            cell.border = Border(
                top=Side(style=_BORDER_STYLES.get(bd.top_line_style)),
                bottom=Side(style=_BORDER_STYLES.get(bd.bottom_line_style)),
                left=Side(style=_BORDER_STYLES.get(bd.left_line_style)),
                right=Side(style=_BORDER_STYLES.get(bd.right_line_style)))

    _clear_body_numbers(sheet, spec, ws, nrows, ncols)

    for c in range(ncols):
        info = sheet.colinfo_map.get(c)
        if info is not None:
            ws.column_dimensions[get_column_letter(c + 1)].width = info.width / 256.0
    for r in range(nrows):
        info = sheet.rowinfo_map.get(r)
        if info is not None and info.height:
            ws.row_dimensions[r + 1].height = info.height / 20.0

    for rlo, rhi, clo, chi in sorted(sheet.merged_cells):
        if (rlo, rhi, clo, chi) in spec.skip_merges or rlo >= nrows or clo >= ncols:
            continue
        ws.merge_cells(start_row=rlo + 1, start_column=clo + 1,
                       end_row=min(rhi, nrows), end_column=min(chi, ncols))


def _clear_body_numbers(sheet, spec: "Spec", ws, nrows: int, ncols: int) -> None:
    """把表体（「产品名称」那一行到「合计」行之间）里预印的数字全清掉。

    明细那张空白表预印着序号 1..24 和一堆 0（是给人手填、带公式的）。表体本来就会被
    `bll/exports_piece_sheet.render_sheet` 整个重排，留着不影响产物；但**提交进 git 的
    模板不该带着别人的样例数字**——谁打开一看还以为这单有 24 片玻璃。
    """
    first = last = 0
    for r in range(nrows):
        text = str(sheet.cell_value(r, 0) or "").strip()
        if not first and text.startswith("产品名称"):
            first = r
        elif first and text.replace(" ", "") == "合计":
            last = r
            break
    if not first or not last:
        return
    import xlrd as _xlrd

    for r in range(first, last):
        for c in range(ncols):
            if sheet.cell_type(r, c) == _xlrd.XL_CELL_NUMBER:
                ws.cell(row=r + 1, column=c + 1).value = None


def _apply_page_setup(ws, ncols: int, nrows: int) -> None:
    from openpyxl.utils import get_column_letter

    ws.page_setup.orientation = _PAGE["orientation"]
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = _PAGE["fit_width"]
    ws.page_setup.fitToHeight = _PAGE["fit_height"]
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    for key, value in _PAGE["margins"].items():
        setattr(ws.page_margins, key, value)
    ws.print_area = f"A1:{get_column_letter(ncols)}{nrows}"


def make_template(spec: Spec, src: Path | None = None, dst: Path | None = None) -> dict:
    import xlrd
    from openpyxl import Workbook

    src = Path(src) if src else spec.source()
    dst = Path(dst) if dst else spec.dst
    if src is None or not src.is_file():
        return {"error": "找不到原版：" + "、".join(str(p) for p in spec.sources)}

    book = xlrd.open_workbook(str(src), formatting_info=True)
    if spec.sheet_index >= book.nsheets:
        return {"error": f"{src.name} 里没有第 {spec.sheet_index + 1} 张表"}
    sheet = book.sheet_by_index(spec.sheet_index)
    nrows, ncols = used_extent(sheet)
    wb = Workbook()
    ws = wb.active
    ws.title = spec.name
    _copy_sheet(book, sheet, spec, ws)

    placed: dict[str, int] = {}
    #: 同一个键在新老两版里落在不同格：**只要有一处换成了就算数**（下面按键统计，
    #: 一个键一次都没落地才报出来）。不这么写，换一版原版就会满屏假告警。
    for r, c, label, tail, repl in spec.substitutions:
        if r >= nrows or c >= ncols:
            continue
        cell = ws.cell(row=r + 1, column=c + 1)
        text = str(cell.value or "")
        keys = _PLACEHOLDER_RE.findall(repl)
        if keys and all("{{" + k + "}}" in text for k in keys):
            continue                       # 这一格已经换过了（同一格放两个勾时会走到）
        new_text = _swap_after(text, label, tail, repl)
        if new_text is None:
            continue
        cell.value = new_text or None
        for key in keys:
            placed[key] = placed.get(key, 0) + 1

    rr, rc = spec.requirement_cell
    req_cell = ws.cell(row=rr + 1, column=rc + 1)
    original_req = str(req_cell.value or "")
    missed: list[str] = []
    if not original_req.strip() and spec.blank_requirement:
        req_cell.value = "{{requirements}}"
        placed["requirements"] = 1
    elif not original_req.strip():
        missed.append(f"({rr},{rc}) 是空的，不像加工要求栏")
    else:
        # 合同那张有「加工要求：」抬头，明细那张没有（正文直接写在格子里）——
        # 有抬头就留抬头，没有就整格换成占位符，不替原版添一个它没有的标题
        req_cell.value = _requirement_text(original_req)
        for key in _PLACEHOLDER_RE.findall(req_cell.value):
            placed[key] = 1 if key == "requirements" else placed.get(key, 0) + 1

    wanted = {k for *_x, repl in spec.substitutions for k in _PLACEHOLDER_RE.findall(repl)}
    absent = sorted(wanted - set(placed))
    for key in absent:
        if key in spec.optional_keys:
            continue                       # 这一版原版本来就没有那一行（如落款的「税号」）
        missed.append(f"{{{{{key}}}}} 一处都没放进去（原版换版了？）")

    _apply_page_setup(ws, ncols, nrows)
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dst))
    return {"src": src, "dst": dst, "placed": placed, "missed": missed,
            "rows": nrows, "cols": ncols}


def main(argv: list[str]) -> int:
    specs = SPECS
    src = dst = None
    if len(argv) > 1:
        specs = tuple(s for s in SPECS if s.name.startswith(argv[1]) or argv[1] in s.name)
        if not specs:
            print("认不得的模板名：" + argv[1] + "（可选：" + "、".join(s.name for s in SPECS) + "）")
            return 2
        src = Path(argv[2]) if len(argv) > 2 else None
        dst = Path(argv[3]) if len(argv) > 3 else None

    rc = 0
    for spec in specs:
        info = make_template(spec, src, dst)
        if info.get("error"):
            print(f"[{spec.name}] {info['error']}")
            rc = 2
            continue
        print(f"[{spec.name}] {info['src'].name} → {info['dst']}"
              f"（{info['rows']} 行 × {info['cols']} 列）")
        for key, n in sorted(info["placed"].items()):
            print(f"    {{{{{key}}}}} × {n}")
        for line in info["missed"]:
            print("    !! " + line)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
