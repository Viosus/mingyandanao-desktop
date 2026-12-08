"""把**任意**一张表读成「表头 + 带行号的数据行」——不认识业务，只认表（2026-09-14）。

用户原话：「我想做的核对功能并不是和玻璃行业强绑定的，需要能核对任意两份文件」。

和 `bll/parsers/` 那几个读取器的分工
------------------------------------
`bll/parsers/` 里的读取器**认业务**：知道哪列是玻璃编号、哪列是高度、「产品名称：」
是分组行。认得出就该走它们——那条路能查面积公式、工序备注这些真在拦错的东西。
本模块是**认不出时的退路**：不问这是什么单据，只问「表头在哪一行、有哪些列、
每一行是什么」。两条路并存（`from_files` 先试业务读取器，读不出才落到这里）。

**白捡的一个好处：行号是准的。** 玻璃那条路的行号要靠 `locate.find_row_in_xls`
拿编号回头重扫（`material_lines` 没有行号列、共库又不让加列），而这里是直接读表，
物理行号当场就在手里，`GenericRow.row_no` 原样带着——定位反而比业务那条路更实。

口径
----
- **表头靠猜，但猜不准就说**：取「非空文本格子最多、且下面确实有数据行」的那一行。
  猜错了不该是个死结——`GenericTable.header_row` 与 `note` 都端出来，界面上可以换。
- **一个格子都不改**：数字、日期、前后空格原样留成字符串，归一与容差是比对那一步的事
  （`bll/check/semantics.py` / `generic_diff.py`）。这里只负责「把表摆平」。
  「原样」指**表上显示的样子**（2026-10-16）：xls 的日期格写成 `2026/10/27` 而不是序号 `46322`，
  显示格式里写死了说明字的数字格接上那几个字（`单价:1175`），见 `_xls_text`。
- **空行不算数据行，但行号照原样记**（跳过不等于重新编号）。
- 读不出来就返回空表 + 中文原因，**不抛**（铁律 6）；调用方照样把这份文件列出来。
- 纯 bll 零 Qt。
"""

from __future__ import annotations

import csv
import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path

from bll.numfmt import cell_text

#: 找表头时最多往下看几行（真实单据的抬头最多三五行）
_HEADER_SCAN_ROWS = 12
#: 一行至少有这么多个非空格子才可能是表头
_MIN_HEADER_CELLS = 2
#: 单张表最多读多少行 / 多少列。**超了如实说**，不静默截断（铁律 3）
MAX_ROWS = 20000
MAX_COLS = 200


@dataclass
class GenericRow:
    """一行数据。`row_no` 是**原件里的物理行号（1 起）**，定位就靠它。"""

    row_no: int
    cells: dict[str, str] = field(default_factory=dict)

    def get(self, header: str) -> str:
        return self.cells.get(header, "")


@dataclass
class GenericTable:
    """一张摆平了的表。读不出来时 `headers` 与 `rows` 为空，`note` 说为什么。"""

    source: str = ""            # 文件路径
    sheet_name: str = ""        # 工作表名（csv 为空）
    header_row: int = 0         # 表头在第几行（1 起；0 = 没认出来）
    headers: list[str] = field(default_factory=list)
    rows: list[GenericRow] = field(default_factory=list)
    note: str = ""              # 中文人话：哪里没读全、为什么没读出来

    @property
    def ok(self) -> bool:
        return bool(self.headers and self.rows)

    def column(self, header: str) -> list[str]:
        return [r.get(header) for r in self.rows]

    def describe(self) -> str:
        where = f"「{self.sheet_name}」" if self.sheet_name else ""
        return (f"{Path(self.source).name}{where}：表头在第 {self.header_row} 行，"
                f"{len(self.headers)} 列 {len(self.rows)} 行。{self.note}").strip()


def _text(value) -> str:
    """格子转字符串。**不动内容**——整数别变成 `1.0`，日期保持原样。

    2026-10-04 起走 `bll/numfmt.cell_text`（这一波收成的那一份）。原先小数是 `str(浮点)`，于是公式算出来的
    格子带着浮点噪声原样出去：冠鲁那份合同的合计面积印成「1283.8600000000001」，格式页零 token 的
    「提取文字」与 AI 核对看的格子都是这一份（冠鲁那份带单价料单的格子里实数 25 处，廊坊顺捷 3 处）；
    极小 / 极大的数还会印成 `1e-05` 这种科学计数法，AI 核对按「纯数字」认格子时就认不出来了。
    现在照 Excel 的口径写 15 位有效数字（8.0789968 原样，不截成 6 位小数——数字闸门按子串比对原文）。
    """
    if isinstance(value, (_dt.datetime, _dt.date)):
        return _date_text(value)
    return cell_text(value)


def _date_text(value) -> str:
    """日期格写成表上显示的样子（`2026/10/27`），带时刻的才接时刻。

    2026-10-16 比对组第二组查出来的：委外单上的「订单交期」在 xls 里是日期格，原先交给模型的是
    它的序号 `46322`——模型不可能知道那是 10 月 27 日，交货时间就空着了，而人工那份照它写了。
    """
    if isinstance(value, _dt.datetime):
        if (value.hour, value.minute, value.second) == (0, 0, 0):
            return value.strftime("%Y/%m/%d")
        return value.strftime("%Y/%m/%d %H:%M")
    return value.strftime("%Y/%m/%d")


#: 数字格式里写死的说明字：`[$单价:-0804]0.00`、`"单价："0.00`。只认带汉字的那种——`[$¥-804]` 这类货币符号不算
_FMT_LABEL_RES = (re.compile(r"\[\$([^\]\-]*[一-鿿][^\]\-]*)-[0-9A-Fa-f]+\]"),
                  re.compile(r'"([^"]*[一-鿿][^"]*)"'))


def xls_format_label(book, cell) -> str:
    """一格数字的显示格式里写死的那几个字（「单价:」），没有返回空串。要 `formatting_info=True` 打开的簿。"""
    try:
        fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
    except Exception:  # noqa: BLE001 - 没带格式信息、索引越界，都当没有
        return ""
    first = str(fmt or "").split(";", 1)[0]
    for pattern in _FMT_LABEL_RES:
        got = pattern.search(first)
        if got:
            return got.group(1).strip()
    return ""


def _xls_open(p: Path):
    """打开 xls。**带格式信息**：日期格与「单价:」这类写在显示格式里的字要它；个别老文件读不了格式信息就退回不带的。"""
    import xlrd

    try:
        return xlrd.open_workbook(str(p), formatting_info=True)
    except Exception:  # noqa: BLE001 - 退回不带格式信息（日期照样认得出，只是没有显示格式里的字）
        return xlrd.open_workbook(str(p))


def _xls_text(book, sheet, r: int, c: int) -> str:
    """xls 的一格按表上显示的样子写成字（2026-10-16 比对组第二组）。

    - 日期格（xlrd 的 `XL_CELL_DATE`）→ `2026/10/27`，原先是序号 `46322`；
    - 数字格的显示格式里写死了说明字的（比对组里一家客户的委外单，「小计」行：`[$单价:-0804]0.00`，屏幕上是「单价: 1175.00」），
      前面接上那几个字：`单价:1175`。原先交给模型的只是一串没有名字的数，模型认不出哪个是单价。
    数字本身照旧 15 位有效数字、不按显示格式截（数字闸门按子串回查原文）。
    """
    import xlrd

    cell = sheet.cell(r, c)
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return _date_text(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
        except Exception:  # noqa: BLE001 - 不像日期的序号，原样
            return _text(cell.value)
    text = _text(cell.value)
    if cell.ctype == xlrd.XL_CELL_NUMBER and text:
        label = xls_format_label(book, cell)
        if label:
            return f"{label}{text}"
    return text


def _blank_merged_repeats(sheet, grid: list[list[str]]) -> list[list[str]]:
    """合并格里**藏着的那几格**照表上的样子空着（2026-10-21 订货明细组1 查出来的）。

    Excel 里一块合并格只显示左上那一格；可有的 ERP 导出的 xls 把同一个值写进了合并区的每一格——客户那份
    「生产加工单」里，一段七百字的订单说明在合并区里写了 9 列 × 5 行，一张表读下来三十多万字，交给模型的正文
    在上限处被截掉了大半，后面那几张加工单一行都没进来。这里只把**和左上那一格逐字相同**的藏着的格子清掉
    （那就是导出时的重复填写）；藏着的格子写着别的字的，照旧留着（不替表决定哪个值作数）。
    **只清横跨两列以上的合并区**（2026-10-21 复核）：只占一列、往下合并了几行的（料单上「产品名称」一格管下面九行），
    每一行重复写着那个值正是这一行属于哪一组的依据，清了模型与解析都对不上组。
    `formatting_info` 没打开时 xlrd 不给合并区，原样返回。"""
    try:
        merged = list(getattr(sheet, "merged_cells", None) or ())
    except Exception:  # noqa: BLE001
        return grid
    for r0, r1, c0, c1 in merged:
        if c1 - c0 <= 1 or r0 >= len(grid):
            continue
        row0 = grid[r0]
        if c0 >= len(row0):
            continue
        top = row0[c0]
        if not top:
            continue
        for r in range(r0, min(r1, len(grid))):
            row = grid[r]
            for c in range(c0, min(c1, len(row))):
                if (r, c) != (r0, c0) and row[c] == top:
                    row[c] = ""
    return grid


def _looks_numeric(text: str) -> bool:
    try:
        float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return False
    return True


def _pick_header(grid: list[list[str]]) -> tuple[int, str]:
    """猜表头在第几行（返回 0 起的下标）。猜不出返回 (-1, 中文原因)。

    判据刻意简单、可解释：**非空格子最多的那一行，且它下面还有数据行**；
    一行里数字越多越不像表头（真实单据前几行是抬头，非空格子少）。
    猜错了不是死结——调用方把 `header_row` 端到界面上让人改。
    """
    best, best_score = -1, 0
    limit = min(len(grid), _HEADER_SCAN_ROWS)
    # 「至少两个非空格子」是为了挡掉抬头行（「XX公司订单」独占一行）。
    # 但**单列表本来就只有一列**，一刀切会把它整张判成读不出——所以先看看
    # 这张表最宽的一行有几格，通篇只有一格时把门槛放到 1。
    widest = max((sum(1 for c in grid[i] if c) for i in range(limit)), default=0)
    need = min(_MIN_HEADER_CELLS, widest) or 1
    for i in range(limit):
        filled = [c for c in grid[i] if c]
        if len(filled) < need:
            continue
        if not any(any(c for c in later) for later in grid[i + 1:i + 4]):
            continue                            # 下面没数据，这不是表头
        numeric = sum(1 for c in filled if _looks_numeric(c))
        score = len(filled) - numeric * 2
        if score > best_score:
            best, best_score = i, score
    if best < 0:
        return -1, "这份表里没找到像表头的一行（每行非空格子都太少，或者下面没有数据）。"
    return best, ""


def _dedupe_headers(names: list[str]) -> list[str]:
    """重名列加后缀；**空列名补成「第N列」**——不能让两个空列名撞在一起。"""
    out: list[str] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(names, 1):
        name = raw.strip() or f"第{i}列"
        if name in seen:
            seen[name] += 1
            name = f"{name}({seen[name]})"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _is_second_header(head: list[str], row: list[str], nxt: list[str]) -> bool:
    """`row` 是不是接着 `head` 的**第二行表头**。

    真实单据的表头常常占两行：上一行写合并了的「规    格」，这一行才写
    「宽度（mm）/ 高度（mm）」；料单也是「规格尺寸（mm）」下面接「宽度 W / 高度 H」
    （同 `bll/parsers/piece_table.py` 文件头记的那个版式）。不认这一行的话，
    第一条「数据」读出来全是表头文字，键列还会对错。

    判据三条，缺一不可：
    1. 这一行**一个数字都没有**（有数字就是数据行）；
    2. 非空格子**比第一行少**——第二行表头只补合并格底下那几列，不会更宽；
    3. 至少有一格**填在第一行空着的位置上**——那正是「合并表头下面细分」的形状。

    第 2、3 条是 2026-09-14 补的：原先只有第 1 条，于是一张纯文字的单列表
    （编号 / A0 / A1…）的第一条数据被当成了第二行表头吞掉，
    表头变成「编号 A0」，两张表就再也对不上列了（测试一跑就红）。
    **宁可漏认（当成一条怪数据，看得见）也不误认（把真数据吞掉）。**
    """
    filled = [i for i, c in enumerate(row) if c]
    if not filled or any(_looks_numeric(row[i]) for i in filled):
        return False
    head_filled = {i for i, c in enumerate(head) if c}
    if len(filled) >= len(head_filled):
        return False
    if not any(i not in head_filled for i in filled):
        return False
    return any(c for c in nxt)


def _merge_headers(first: list[str], second: list[str]) -> list[str]:
    """两行表头并成一行：两边都有就用空格接，只有一边就用那一边。"""
    width = max(len(first), len(second))
    out = []
    for i in range(width):
        a = first[i].strip() if i < len(first) else ""
        b = second[i].strip() if i < len(second) else ""
        out.append(f"{a} {b}".strip() if a and b else (a or b))
    return out


def _trim_empty_columns(grid: list[list[str]]) -> list[list[str]]:
    """右边整列都空着的那几列裁掉（2026-11-04）。

    openpyxl 的 `max_column` 跟着「设过格式的格子」走：一张 10 列的料单常被说成 200 列（组4「玻璃幕墙.xlsx」、
    组8「1026友玻.xlsx」实见），核对框那一行就写「200 列 30 行」，表头里多出 190 个「第N列」，比对时一列列比空格子。
    只裁**整列从上到下都空**的右边那一截，中间的空列不动（列位对不上原件就没法定位）。同整理页 `content._trim_grid`。"""
    width = 0
    for row in grid:
        for i in range(len(row) - 1, -1, -1):
            if str(row[i] or "").strip():
                width = max(width, i + 1)
                break
    return [list(row[:width]) for row in grid]


def _from_grid(grid: list[list[str]], *, source: str, sheet_name: str,
               truncated: str = "") -> GenericTable:
    grid = _trim_empty_columns(grid)
    head, why = _pick_header(grid)
    if head < 0:
        return GenericTable(source=source, sheet_name=sheet_name,
                            note=(why + truncated).strip())
    raw_headers = grid[head]
    if head + 2 < len(grid) and _is_second_header(raw_headers, grid[head + 1], grid[head + 2]):
        raw_headers = _merge_headers(raw_headers, grid[head + 1])
        head += 1                               # 数据从第二行表头的下一行起
    headers = _dedupe_headers(raw_headers)
    rows: list[GenericRow] = []
    for i in range(head + 1, len(grid)):
        line = grid[i]
        if not any(line):
            continue                            # 空行跳过，行号不重编
        cells = {h: (line[c] if c < len(line) else "") for c, h in enumerate(headers)}
        rows.append(GenericRow(row_no=i + 1, cells=cells))
    return GenericTable(source=source, sheet_name=sheet_name, header_row=head + 1,
                        headers=headers, rows=rows, note=truncated)


def _truncated_note(n_rows: int, n_cols: int, max_rows: int, max_cols: int) -> str:
    bits = []
    if n_rows > max_rows:
        bits.append(f"这张表有 {n_rows} 行，只读了前 {max_rows} 行")
    if n_cols > max_cols:
        bits.append(f"有 {n_cols} 列，只读了前 {max_cols} 列")
    return ("；".join(bits) + "。") if bits else ""


def join_sheets(grids) -> list[tuple[list[str], list[list[str]]]]:
    """几张工作表接成几张表（2026-12-07 用户第 10 条：多工作表的单据要读全）：后一张的第一行（表头）与前一张的表头逐格一样，
    就接在前一张后面（重复的表头去掉）；不一样的另起一张。`grids` 是 [(工作表名, 格子)]，回 [(工作表名们, 格子)]，照原先后。

    只认「表头逐格一样」这一种：一张表跨了几张工作表、每一张都抄了一遍表头，是整理时最常见的样子；
    没有表头的那几张认不准是不是同一张表（核对框那边的认法在 `box_content.split_grids`，按逐片明细的表头认）。"""
    out: list[tuple[list[str], list[list[str]]]] = []
    for name, grid in grids or ():
        rows = [list(r) for r in grid or ()]
        if out and rows and out[-1][1] and _same_head(rows[0], out[-1][1][0]):
            out[-1][0].append(str(name))
            out[-1][1].extend(rows[1:])
            continue
        out.append(([str(name)], rows))
    return out


def _same_head(a, b) -> bool:
    left = [str(x or "").strip() for x in a]
    right = [str(x or "").strip() for x in b]
    while left and not left[-1]:
        left.pop()
    while right and not right[-1]:
        right.pop()
    return bool(left) and left == right and sum(1 for x in left if x) >= 2


def read_tables(path: str | Path, *, max_rows: int = MAX_ROWS,
                max_cols: int = MAX_COLS, fmt: str = "") -> list[GenericTable]:
    """读一份表格文件里的所有工作表。**不抛**：读不出就回一张带 note 的空表。

    `fmt`：调用方**按内容**判出来的格式（"csv" / "xls" / "xlsx"，2026-10-25 起还有
    "html" = 网页表格改名的假 xls、"xmlss" = Excel 2003 XML 表格），口径与说辞同
    `read_grids`——2026-09-17 核对框也改成按内容判档，这一侧不跟着改就又是
    「判得出、读不了」（云端取回的文件按 oss_key 命名，天然可能没有原后缀）。
    留空 = 仍按后缀，老调用方一个字不用改。
    """
    p = Path(path)
    suffix = (f".{fmt.lstrip('.')}" if fmt else p.suffix).lower()
    try:
        if suffix == ".csv":
            return [_read_csv(p, max_rows, max_cols)]
        if suffix == ".xls":
            return _read_xls(p, max_rows, max_cols)
        if suffix in (".xlsx", ".xlsm"):
            return _read_xlsx(p, max_rows, max_cols)
        if suffix in (".html", ".htm"):
            return _read_html(p, max_rows, max_cols)
        if suffix in (".xml", ".xmlss"):
            return _read_xmlss(p, max_rows, max_cols)
    except Exception as exc:        # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）
        import sys

        print(f"[table_read] 读 {p.name} 失败: {exc!r}", file=sys.stderr, flush=True)
        # 2026-09-28 铁律 12：只说出错与可能的原因，「请确认…」删
        return [GenericTable(source=str(p), note="读这份表格时出错了"
                                                 "（可能被别的程序占着，或者文件已损坏）。")]
    return [GenericTable(source=str(p), note=f"「{suffix or '没有后缀'}」这种文件不是表格。")]


def read_grids(path: str | Path, *, max_rows: int = MAX_ROWS,
               max_cols: int = MAX_COLS,
               fmt: str = "") -> list[tuple[str, list[list[str]], int, int]]:
    """原始格子，**不认表头**：[(工作表名, 格子, 原表总行数, 原表总列数)]。

    给「AI 先看文件」那条路用（`bll/check/ai_review.py`，2026-09-16）：模型要看的是
    抬头、表头、前若干行原样的格子，而 `read_tables` 已经把表头猜掉、抬头几行丢掉了。
    格子里的值与 `read_tables` 过同一个 `_text`（数字不带尾零、日期不改），所以模型
    引用的一格原文能在这里逐字找到——AI 意见的数字闸门靠的就是这一点。
    读不出返回 []（原因进日志），**不抛**。

    `fmt`：调用方已经**按内容**判出来的格式（"csv" / "xls" / "xlsx"，2026-10-25 起还有 "html" / "xmlss"）。
    给了就按它走，不看后缀——2026-09-16 对抗式复核查出：格式页判档早就改成看内容，
    读的这一侧还在 `p.suffix.lower()`，于是一份去掉后缀或改名的 xls
    「判得出、读不了」，还对着一份完好的 BIFF8 说它是「网页伪装的假 Excel」（假话）。
    云端取回的文件按 oss_key 命名，天然可能没有原后缀，不是只有手工改名才撞得上。
    留空 = 仍按后缀（老调用方一个字不用改）。
    """
    p = Path(path)
    suffix = (f".{fmt.lstrip('.')}" if fmt else p.suffix).lower()
    try:
        if suffix == ".csv":
            grid = _csv_grid(p, max_cols)
            if grid is None:
                return []
            n_rows, n_cols = len(grid), max((len(r) for r in grid), default=0)
            return [("", grid[:max_rows], n_rows, n_cols)]
        if suffix == ".xls":
            from bll.formats.sheet_pick import keep

            book = _xls_open(p)
            return [(s.name, _blank_merged_repeats(s,
                     [[_xls_text(book, s, r, c) for c in range(min(s.ncols, max_cols))]
                      for r in range(min(s.nrows, max_rows))]),
                     s.nrows, s.ncols) for s in book.sheets() if keep(p, s.name)]
        if suffix in (".xlsx", ".xlsm"):
            import io as _io

            from openpyxl import load_workbook

            # **openpyxl 自己也按后缀拦**（InvalidFileException: does not support .dat）。
            # 这一份是按内容判出来的 xlsx，名字叫什么不作数——交给它一个文件对象就不拦了。
            src = str(p)
            if p.suffix.lower() not in (".xlsx", ".xlsm"):
                src = _io.BytesIO(p.read_bytes())
            from bll.formats.sheet_pick import keep

            book = load_workbook(src, read_only=True, data_only=True)
            out = []
            for s in book.worksheets:
                if not keep(p, s.title):
                    continue                    # 文件框里没勾这一张（2026-10-21，`bll/formats/sheet_pick`）
                n_rows, n_cols = int(s.max_row or 0), int(s.max_column or 0)
                grid = [[_text(v) for v in line]
                        for line in s.iter_rows(max_row=min(max_rows, n_rows or max_rows),
                                                max_col=max_cols, values_only=True)]
                out.append((s.title, grid, n_rows, n_cols))
            return out
        if suffix in (".html", ".htm", ".xml", ".xmlss"):
            # 网页表格改名的假 xls / Excel 2003 XML 表格（2026-10-25）：格子本来就是字，照样补齐到同宽
            out = []
            for name, grid in _text_sheets(p, suffix):
                n_rows, n_cols = len(grid), max((len(r) for r in grid), default=0)
                out.append((name, [r[:max_cols] + [""] * (min(n_cols, max_cols) - len(r[:max_cols]))
                                   for r in grid[:max_rows]], n_rows, n_cols))
            return out
    except Exception as exc:        # noqa: BLE001 - 细节进日志，调用方如实说读不出
        import sys

        print(f"[table_read] 读 {p.name} 的格子失败: {exc!r}", file=sys.stderr, flush=True)
        return []
    return []


def _text_sheets(p: Path, suffix: str) -> list[tuple[str, list[list[str]]]]:
    """网页里的几张表 / XML 表格里的几张工作表：[(名字, [行][格])]。几张网页表才编号，一张不起名。"""
    if suffix in (".html", ".htm"):
        from bll.parsers.html_table import read_html_tables

        tables = read_html_tables(p)
        if len(tables) == 1:
            return [("", tables[0])]
        return [(f"表格{i}", rows) for i, rows in enumerate(tables, start=1)]
    from bll.parsers.xml_sheet import read_xml_sheets

    return read_xml_sheets(p)


def _read_html(p: Path, max_rows: int, max_cols: int) -> list[GenericTable]:
    out = []
    for name, grid in _text_sheets(p, ".html"):
        note = _truncated_note(len(grid), max((len(r) for r in grid), default=0), max_rows, max_cols)
        out.append(_from_grid([r[:max_cols] for r in grid[:max_rows]], source=str(p),
                              sheet_name=name, truncated=note))
    return out or [GenericTable(source=str(p), note="这份网页里没有表格。")]


def _read_xmlss(p: Path, max_rows: int, max_cols: int) -> list[GenericTable]:
    out = []
    for name, grid in _text_sheets(p, ".xml"):
        note = _truncated_note(len(grid), max((len(r) for r in grid), default=0), max_rows, max_cols)
        out.append(_from_grid([r[:max_cols] for r in grid[:max_rows]], source=str(p),
                              sheet_name=name, truncated=note))
    return out or [GenericTable(source=str(p), note="这份 XML 表格里一张工作表都没有。")]


def _csv_grid(p: Path, max_cols: int) -> list[list[str]] | None:
    """CSV 的格子；编码认不出返回 None。utf-8-sig 在前：Excel 存出来的 CSV 带 BOM（铁律 7）。"""
    for encoding in ("utf-8-sig", "gbk"):
        try:
            with open(p, encoding=encoding, newline="") as f:
                return [[_text(c) for c in line[:max_cols]] for line in csv.reader(f)]
        except UnicodeDecodeError:
            continue
    return None


def _read_csv(p: Path, max_rows: int, max_cols: int) -> GenericTable:
    # utf-8-sig：Excel 存出来的 CSV 带 BOM（铁律 7）
    grid: list[list[str]] = []
    for encoding in ("utf-8-sig", "gbk"):
        try:
            with open(p, encoding=encoding, newline="") as f:
                grid = [[_text(c) for c in line[:max_cols]] for line in csv.reader(f)]
            break
        except UnicodeDecodeError:
            continue
    else:
        return GenericTable(source=str(p),
                            note="这份 CSV 的编码认不出来（试过 UTF-8 与 GBK）。")
    note = _truncated_note(len(grid), max((len(r) for r in grid), default=0),
                           max_rows, max_cols)
    return _from_grid(grid[:max_rows], source=str(p), sheet_name="", truncated=note)


def _read_xls(p: Path, max_rows: int, max_cols: int) -> list[GenericTable]:
    from bll.formats.sheet_pick import keep

    book = _xls_open(p)
    out = []
    for sheet in book.sheets():
        if not keep(p, sheet.name):
            continue                            # 文件框里没勾这一张（2026-10-21）
        grid = [[_xls_text(book, sheet, r, c) for c in range(min(sheet.ncols, max_cols))]
                for r in range(min(sheet.nrows, max_rows))]
        note = _truncated_note(sheet.nrows, sheet.ncols, max_rows, max_cols)
        out.append(_from_grid(grid, source=str(p), sheet_name=sheet.name, truncated=note))
    return out or [GenericTable(source=str(p), note="这份表里一张工作表都没有。")]


def _read_xlsx(p: Path, max_rows: int, max_cols: int) -> list[GenericTable]:
    import io as _io

    from openpyxl import load_workbook

    # **openpyxl 自己也按后缀拦**（InvalidFileException: does not support .dat）。
    # 按内容判出来的 xlsx，名字叫什么不作数——交给它一个文件对象就不拦了
    # （同 `read_grids` 里那一处，2026-09-17 补到这一条路上）。
    src = str(p)
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        src = _io.BytesIO(p.read_bytes())
    from bll.formats.sheet_pick import keep

    book = load_workbook(src, read_only=True, data_only=True)
    out = []
    for sheet in book.worksheets:
        if not keep(p, sheet.title):
            continue                            # 文件框里没勾这一张（2026-10-21）
        grid = [[_text(v) for v in line]
                for line in sheet.iter_rows(max_row=max_rows, max_col=max_cols,
                                            values_only=True)]
        note = _truncated_note(sheet.max_row or 0, sheet.max_column or 0, max_rows, max_cols)
        out.append(_from_grid(grid, source=str(p), sheet_name=sheet.title, truncated=note))
    return out or [GenericTable(source=str(p), note="这份表里一张工作表都没有。")]
