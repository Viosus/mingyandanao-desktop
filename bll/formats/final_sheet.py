"""订货明细的「原始表 → 最终表」（2026-10-21）。

用户原话：「明细功能里面如果在输入的excel文件里面检测到名为“原始表”的sheet，则将明细整理完后放进名为“最终表”的sheet
（新开或用现成的sheet），然后将此文件作为输出，详情见订货明细组1。」
样本在 `docs/比对组/订货明细组1/原始表转最终表真实案例.xls`（真实客户单据，不进 git）：工作表「原始表」是客户 ERP 导出的
几张《生产加工单》首尾相接，「最终表」是员工整理出的逐箱明细（项目名称、销售订单号、产品名称、订单编号、箱号、序号、标签、
宽度、高度、片数、图号、分组、要求）。

**什么时候走这一条**（判据只此一处：`detect`）：转 Excel、选「订货明细」，框里只有一份工作簿、里面有一张名字就叫「原始表」
（名字在 `config/formats.yaml` 的 `detail_workbook` 段，代码层 `DEFAULTS` 同值）。整理页 `_on_confirm` / `_rules_scope` 先问它，
`any_export.export_content_as` 里再问一遍——对话里的 `convert_file` 也走得到。

**分工（铁律 1）**：
- 读：只读「原始表」（还有人在文件框里勾上的别的表），**「最终表」永远不当原文读**——它里面要是已经有一份整理好的，
  拿给模型就等于把答案递过去；合并格里藏着的重复值由 `table_read.read_grids` 清掉（同一段订单说明在合并区里写了 45 遍，
  不清的话正文三十多万字、在上限处被截掉一大半）。
- 列：「最终表」里已经有表头 → 就照这一行的列（员工自己定的版式）；没有这张表或它是空的 → 新开一张，列用随包版式
  `templates/最终表.xlsx` 的 13 列（2026-10-25，见下一段；没有这份模板才退回订货明细版式 `templates/明细.xlsx` 的列）。
  列钉死交给 `ai_convert.to_table`（订货明细那条路：带「订货明细」的规则、数字回查、本厂账号去掉、给了单价就算钱，一样不少）。
- 写：程序写。xlsx 原样打开、xls 先转成 xlsx（`excel.session.convert_xls_to_xlsx`：值、合并格、列宽、字体底色都带，边框不带），
  「最终表」里表头那一行**一个字不动**，表头下面原有的内容整片清掉再从下一行写起；纯数字写成数（前导零的编号照旧是文字）。
  **原件一个字节不动**：产物是一份新文件 `<原名>_最终表_<时间>.xlsx`，落导出目录、登记成转换产物。
- **版式照 `templates/最终表.xlsx`**（2026-10-25 用户：「读是读出来了，也整理了，但是表的设计完全没有延用。你去看订单明细组1，
  固定产出文件的设计」）。那份模板由 `tools/make_final_sheet_template.py` 从员工开出来的那张最终表生成：第一行表头、第二行是
  只带样式的「样式行」（宋体 10、细边框、居中换行、「订单编号：」整列加粗、箱号与片数「0」格式、序号「@」文字、列宽、
  表头 18 磅 / 数据行 34.55 磅）。`design()` 读它（现场 `<data_root>/templates/` 同名优先，`exports_contract.find_template`），
  `_fill_final` 照它排：新开 / 空着的最终表整张照它（表头、每列样式、列宽、行高）；留着表头的最终表，表头的字不动，**自己带着
  边框的格照它自己的**（xlsx 原版有版式），没有边框的（xls 转过来的一律没有）按列名对上模板补字体 / 边框 / 对齐（加粗与字色
  照它自己的），数据行同样按列名取模板样式、模板里没有的列用通用样式（宋体 10、细边框、居中换行），列宽只补没设过的。
  为什么能随包发：模板里只有通用列名与样式，没有厂名、单号、客户（`tests/test_packaging.py` 那条护栏扫着）。

2026-10-21 复核修的（`tests/test_final_sheet.py` 末段）：
- **读哪几张**：文件框里没勾过 = 只读「原始表」（别的表可能是上一次的答案副本「最终表(2)」、辅助表）；勾过 = 勾上的去掉最终表。
- **表头是哪一行**：前 `_HEAD_SCAN_ROWS` 行里**不一样的字**最多的那一行（数不算、合并区只算一次；至少两样；一样多取靠上的）
  ——数成「非空格最多」的话，表头里「尺寸」横着盖了两列只算一格，下面带着几个数的旧数据行反倒比它多。最终表常有一行标题
  「某某工程订货明细」在上面，原先取「第一行有字的」，标题被当成表头、真表头被当数据清掉、只出一列；
  表头那一行有横着合并的格（「尺寸」盖在宽、高上面）时，下一行也是表头（列名取下一行的、空着的取上一行的）。
  表头以上的行原样留着。
- **表头以下的合并格先拆开**再清、再写：不拆的话合并区里藏着的格子写不进去，新的几行静默少几格、看着挂在上一行名下。
- **数字只认干净的写法**（`_cell_value`）：「1,2」（分组 1、2）不当千分位、超过 15 位的纯数字留成文字（Excel 存不下那么多位），
  前导零的编号照旧是文字、等号开头的字不当公式。
- **提醒进「整理说明」那张表，不上提示条**（铁律 12 / 2026-10-15）：结果句只说整理了几行、写进哪张、出到哪儿；数字回查那几句
  照别的产物进说明页（这里是工作簿末尾新开的一张「整理说明」，没有提醒就不开）。原件里 openpyxl 存不回去的图形、嵌入格子的图
  （`excel.session.lossy_parts`）在结果句里点名一句——那是产物上少了的东西。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock, errtext

#: 工作表的名字（铁律 4：进 `config/formats.yaml` 的 `detail_workbook` 段；代码层同值——升级机器读不到新增段那个坑）
DEFAULTS = {"raw_sheet": "原始表", "final_sheet": "最终表"}
#: 产物名里那一截
_STEM_TAIL = "最终表"
#: 「最终表」的表头在前几行里找（再往下的当它没有表头）
_HEAD_SCAN_ROWS = 20
#: 提醒写进工作簿末尾这一张（同别的产物的「说明」页；名字撞了接 2、3）
_NOTES_SHEET = "整理说明"


def settings() -> dict:
    out = dict(DEFAULTS)
    try:
        from bll.config import load_formats_config

        raw = (load_formats_config() or {}).get("detail_workbook") or {}
    except Exception:  # noqa: BLE001 - 配置读不出就按缺省
        raw = {}
    if isinstance(raw, dict):
        for key in ("raw_sheet", "final_sheet"):
            got = str(raw.get(key) or "").strip()
            if got:
                out[key] = got
    return out


@dataclass
class Plan:
    """一份带「原始表」的工作簿要怎么出。"""

    path: str
    names: list[str] = field(default_factory=list)      # 工作簿里的表，照表里的次序
    raw: str = ""                                       # 「原始表」那一张的名字
    final: str = ""                                     # 「最终表」那一张（没有就是空串）
    headers: list[str] = field(default_factory=list)    # 最终表里已有的表头（没有就是空）
    head_row: int = 0                                   # 那一行在第几行（从 1 数；没有就是 0）
    head_cols: list[int] = field(default_factory=list)  # 每一列表头在第几列（从 1 数）


def _same(a: str, b: str) -> bool:
    return str(a or "").strip() == str(b or "").strip()


def detect(path) -> Plan | None:
    """这份文件是不是带「原始表」的工作簿。不是工作簿、没有这张表 → None。只看表名，不读整份。"""
    from bll.formats.sheet_pick import sheet_names

    if not path:
        return None
    names = sheet_names(path)
    if not names:
        return None
    conf = settings()
    raw = next((n for n in names if _same(n, conf["raw_sheet"])), "")
    if not raw:
        return None
    final = next((n for n in names if _same(n, conf["final_sheet"])), "")
    return Plan(path=str(path), names=names, raw=raw, final=final)


def detect_single(src) -> Plan | None:
    """`src` 是一份（或一串里只有一份）带「原始表」的工作簿时给出 Plan。"""
    if isinstance(src, (str, Path)):
        items = [src]
    else:
        items = [p for p in (src or [])]
    if len(items) != 1:
        return None
    return detect(items[0])


# ---------------------------------------------------------------- 读最终表的表头

def _final_headers(book_path: Path, sheet: str) -> tuple[int, list[int], list[str]]:
    """xlsx 里「最终表」的表头（见文件头「表头是哪一行」）。返回 (表头最后一行, [列], [名])；没有 → (0, [], [])。"""
    from openpyxl import load_workbook

    wb = load_workbook(str(book_path), data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return 0, [], []
        ws = wb[sheet]
        width = int(ws.max_column or 0)
        rows = []
        for r in range(1, min(int(ws.max_row or 0), _HEAD_SCAN_ROWS) + 1):
            rows.append([("" if ws.cell(row=r, column=c).value is None else str(ws.cell(row=r, column=c).value).strip())
                         for c in range(1, width + 1)])
        best, best_n = 0, 1
        for i, cells in enumerate(rows, start=1):
            n = len({v for v in cells if v and not _is_number(v)})
            if n > best_n:
                best, best_n = i, n
        if not best:
            return 0, [], []
        top = list(rows[best - 1])
        spans = [rng for rng in ws.merged_cells.ranges
                 if rng.min_row == best and rng.max_row == best and rng.max_col > rng.min_col]
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= best <= rng.max_row and rng.max_col > rng.min_col:
                for c in range(rng.min_col, rng.max_col + 1):      # 横着合并的表头：盖住的几列都叫它
                    if c - 1 < len(top) and not top[c - 1]:
                        top[c - 1] = top[rng.min_col - 1]
        last = best
        names = top
        if spans and best < len(rows):
            sub = rows[best]                                     # 下一行是子表头（「尺寸」下面的「宽」「高」）
            names = [sub[c] or top[c] for c in range(len(top))]
            last = best + 1
        cols = [c + 1 for c, v in enumerate(names) if v]
        return last, cols, [names[c - 1] for c in cols]
    finally:
        wb.close()


# ---------------------------------------------------------------- 列的角色（只给算价用）

_ROLE_WORDS = (
    ("unit_price", ("单价",)),
    ("amount", ("金额",)),
    ("area", ("面积", "平方")),
    ("height", ("高度", "高")),
    ("width", ("宽度", "宽")),
    ("qty", ("数量", "片数", "块数", "件数")),
)


def guess_roles(headers: list[str]) -> list[str]:
    """表头 → 列角色（`price_fill` 要的 height / width / qty / area / unit_price / amount），认不出的留空。
    一个角色只给第一列；「宽高」这种两样都有的不认（宁可不算价）。"""
    taken: set[str] = set()
    out: list[str] = []
    for head in headers:
        text = re.sub(r"\s+", "", str(head or ""))
        role = ""
        for name, words in _ROLE_WORDS:
            if name in taken:
                continue
            if any(w in text for w in words):
                if name in ("height", "width") and "宽" in text and "高" in text:
                    continue
                role = name
                break
        if role:
            taken.add(role)
        out.append(role)
    return out


# ---------------------------------------------------------------- 程序直接摆（2026-12-08 规则 64 写死）

#: 「要求」那一列由程序拼的样子：「〈分组那一格的原文〉、图号：〈图号〉」
_REQUIRE_HEAD = "要求"
_GROUP_HEAD = "分组"
_PROJECT_HEAD = "项目名称"
_BOX_HEAD = "箱号"


def _labels_above(sheet, start: int, stop: int, wanted: set[str]) -> dict[str, str]:
    """表头上面那一段（第 start 行到第 stop - 1 行）里「标签在左、值在右」的那几格：标签（`label_key` 过）在 `wanted` 里的，
    右边第一格有字、又和标签不一样的就是它的值（合并格里重复写的标签跳过）。同一个标签写了几次的取第一次。"""
    from bll.knowledge.doc_formats import label_key
    from bll.parsers.format_sheet import _text

    out: dict[str, str] = {}
    for r in range(max(0, start), max(0, stop)):
        for c in range(sheet.ncols):
            key = label_key(_text(sheet, r, c))
            if not key or key not in wanted or key in out:
                continue
            for c2 in range(c + 1, sheet.ncols):
                value = _text(sheet, r, c2).strip()
                if value and label_key(value) != key:
                    out[key] = value
                    break
    return out


def program_rows(path, readable: list[str], headers: list[str]) -> tuple[list[list[str]], list[str]] | None:
    """原始表认得出是哪家的生产加工单（知识库「单据格式」读得出逐片，`parsers/format_sheet`）时，**程序照最终表的列名直接摆**，
    不交给模型（2026-12-08 规则 64 写死；原是锦绣前程规则「生产加工单整理成订货明细：要求、项目名称、箱号（本厂）」，
    2026-10-21 比对组订货明细组1）。最终表的每一列照名字找，先后：
    - 原始表表头那一行里同名的那一列（箱号、序号、标签、图号、片数、分组…），照原文抄（产品名称、单号、标签、图号不改写）；
      箱号那一格空着的一行和上一行是同一箱，照写上一行的箱号（`format_sheet.box_of`）；
    - 宽度 / 高度：程序从「产品规格」那一格拆出的两个数（`guess_roles` 认的 width / height）；
    - 「要求」：「〈分组〉、图号：〈图号〉」；
    - 这张加工单表头上面那一段里同名的标签（订单编号、项目名称、销售订单号、产品名称）——项目名称只写在每一张加工单的第一行。
    有一列照名字哪儿都找不到，整份交回给模型（回 None）；读不出逐片、认不出是哪家的单据也回 None。
    回 (行, 说给人听的几句)。"""
    from bll.formats import sheet_pick
    from bll.check.table_read import _xls_open
    from bll.knowledge.doc_formats import label_key
    from bll.numfmt import fmt_num
    from bll.parsers import format_sheet

    p = Path(path)
    try:
        book = _xls_open(p)
    except Exception:  # noqa: BLE001 - 打不开就照旧交给模型
        return None
    try:
        with sheet_pick.only({str(p): list(readable)}):
            read = format_sheet.read_book(book, p)
    except Exception as exc:  # noqa: BLE001 - 读法出任何岔子都照旧交给模型
        print(f"[final_sheet] 照单据格式读原始表没成: {exc!r}", file=sys.stderr, flush=True)
        return None
    if not read.blocks:
        return None
    keys = [label_key(h) for h in headers]
    roles = guess_roles(headers)
    sheets = {s.name: s for s in book.sheets()}
    rows: list[list[str]] = []
    names: dict[str, int] = {}
    above: dict[str, str] = {}
    last_end: dict[str, int] = {}
    for block in read.blocks:
        sheet = sheets.get(block.sheet)
        if sheet is None:
            return None
        if block.header_row >= 0:
            names = format_sheet._names_in_row(sheet, block.header_row)
            above = _labels_above(sheet, last_end.get(block.sheet, 0), block.header_row, set(keys))
        elif not names:
            return None
        # 接着上一张工作表的表头读的（`header_row` 是 -1）：表头那一行的列与上面那一段的值照它接着的那一张
        if block.rows:
            last_end[block.sheet] = block.rows[-1] + 1
        for n, (line, r) in enumerate(zip(block.lines, block.rows)):
            row: list[str] = []
            for key, role in zip(keys, roles):
                col = names.get(key)
                value = format_sheet._text(sheet, r, col).strip() if col is not None else ""
                if key == label_key(_BOX_HEAD):
                    value = value or format_sheet.box_of(line.remark)
                elif col is not None:
                    pass
                elif key == label_key(_REQUIRE_HEAD):
                    group_col = names.get(label_key(_GROUP_HEAD))
                    group = format_sheet._text(sheet, r, group_col).strip() if group_col is not None else ""
                    drawing = str(line.drawing_no or "").strip()
                    value = "、".join(x for x in (group, f"图号：{drawing}" if drawing else "") if x)
                elif role == "width":
                    value = fmt_num(line.width_mm) if line.width_mm is not None else ""
                elif role == "height":
                    value = fmt_num(line.height_mm) if line.height_mm is not None else ""
                elif key in above:
                    value = above[key] if (key != label_key(_PROJECT_HEAD) or n == 0) else ""
                else:
                    return None              # 这一列照名字哪儿都找不到：照旧交给模型
                row.append(value)
            rows.append(row)
    return rows, list(read.notes)


# ---------------------------------------------------------------- 出文件

def _as_xlsx(plan: Plan, work: Path) -> tuple[Path | None, str]:
    """把这份工作簿弄成一份能写的 xlsx 副本（落在 `work` 里）。xls 先转；xlsx 直接复制。"""
    src = Path(plan.path)
    with open(src, "rb") as f:
        head = f.read(4)
    work.mkdir(parents=True, exist_ok=True)
    if head == b"PK\x03\x04":
        out = work / "book.xlsx"
        shutil.copyfile(src, out)
        return out, ""
    from bll.excel.session import convert_xls_to_xlsx

    feed = src
    if src.suffix.lower() != ".xls":
        # 云端取回的件按内容寻址命名、未必带 .xls 后缀：转换器只认后缀，复制一份带后缀的给它
        feed = work / "book.xls"
        shutil.copyfile(src, feed)
    out, said = convert_xls_to_xlsx(feed, out_dir=work)
    if out is None:
        return None, said or "这份 .xls 转不成 xlsx。"
    return Path(out), ""


_PLAIN_NUM_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?")
_THOUSANDS_RE = re.compile(r"-?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?")
#: Excel 一格数字只存得下 15 位有效数字，再长的（长单号、箱号）写成数会把末几位变成 0
_MAX_DIGITS = 15


def _is_number(text: str) -> bool:
    t = str(text).strip()
    return bool(_PLAIN_NUM_RE.fullmatch(t) or _THOUSANDS_RE.fullmatch(t))


def _cell_value(text: str):
    """一格字 → 写进最终表的值：干净的数（不带前导零、千分位只认标准写法、不超过 15 位）写成数，别的一律照原样是文字。
    「1,2」（分组 1、2）不当千分位，「0001」是文字（见文件头）。"""
    t = str(text).strip()
    plain = t
    if _THOUSANDS_RE.fullmatch(t):
        plain = t.replace(",", "")
    elif not _PLAIN_NUM_RE.fullmatch(t):
        return t
    digits = len(plain.replace("-", "").replace(".", "").lstrip("0") or "0")
    if digits > _MAX_DIGITS:
        return t
    f = float(plain)
    return int(f) if "." not in plain and f.is_integer() else f


def _write_value(cell, value: str) -> None:
    got = _cell_value(value)
    cell.value = got
    if isinstance(got, str) and got.startswith("="):
        cell.data_type = "s"            # 模型给的字以等号开头也不当公式


# ---------------------------------------------------------------- 版式（templates/最终表.xlsx，2026-10-25）

#: 随包的「最终表」版式（`tools/make_final_sheet_template.py` 从员工开出来的那张生成）：第一行表头、第二行只带样式的样式行。
#: 现场要换：把自己那份放进 `<data_root>/templates/`，同名优先（`exports_contract.find_template`）
FINAL_TEMPLATE = "最终表.xlsx"


@dataclass
class Design:
    """最终表的版式：表头、每一列的表头样式与数据行样式、列宽、行高。样式元组 = (font, border, fill, alignment, number_format)。"""

    headers: list[str] = field(default_factory=list)
    head: dict[int, tuple] = field(default_factory=dict)
    body: dict[int, tuple] = field(default_factory=dict)
    widths: dict[int, float] = field(default_factory=dict)
    head_height: float | None = None
    row_height: float | None = None
    path: str = ""

    def index_of(self, header: str) -> int:
        """这个列名在模板里是第几列（从 0 起；全角半角、空白、末尾的冒号不算），没有回 -1。"""
        key = _norm_head(header)
        for i, h in enumerate(self.headers):
            if _norm_head(h) == key:
                return i
        return -1


def _norm_head(text) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text or "")).split()).rstrip(":")


def template_path() -> Path | None:
    from bll.exports_contract import find_template

    return find_template(FINAL_TEMPLATE)


_DESIGN_CACHE: dict[tuple, Design] = {}


def design() -> Design | None:
    """读随包 / 现场的「最终表」版式；没有模板回 None（那时照旧只写加粗表头）。按文件改动时间记着，改了模板不用重启。"""
    p = template_path()
    if p is None:
        return None
    try:
        key = (str(p), p.stat().st_mtime_ns)
    except OSError:
        return None
    got = _DESIGN_CACHE.get(key)
    if got is not None:
        return got
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    try:
        wb = load_workbook(str(p))
    except Exception as exc:  # noqa: BLE001 - 模板坏了就当没有（细节进日志）
        print(f"[final_sheet] 版式模板读不出来 {p}: {exc!r}", file=sys.stderr, flush=True)
        return None
    try:
        ws = wb.worksheets[0]
        d = Design(path=str(p))
        for c in range(1, int(ws.max_column or 0) + 1):
            head = ws.cell(row=1, column=c)
            if head.value is None or not str(head.value).strip():
                break
            d.headers.append(str(head.value).strip())
            d.head[c - 1] = _style_of(head)
            d.body[c - 1] = _style_of(ws.cell(row=2, column=c))
            dim = ws.column_dimensions.get(get_column_letter(c))
            if dim is not None and dim.width:
                d.widths[c - 1] = float(dim.width)
        d.head_height = ws.row_dimensions[1].height if 1 in ws.row_dimensions else None
        d.row_height = ws.row_dimensions[2].height if 2 in ws.row_dimensions else None
    finally:
        wb.close()
    if not d.headers:
        return None
    _DESIGN_CACHE.clear()
    _DESIGN_CACHE[key] = d
    return d


def _style_of(cell) -> tuple:
    from copy import copy

    return (copy(cell.font), copy(cell.border), copy(cell.fill), copy(cell.alignment), cell.number_format)


def _generic_style(*, bold: bool = False) -> tuple:
    """模板里没有的列用这一套：宋体 10、细边框、居中换行。"""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin")
    return (Font(name="宋体", size=10, bold=bold), Border(left=thin, right=thin, top=thin, bottom=thin),
            PatternFill(), Alignment(horizontal="center", vertical="center", wrap_text=True), "General")


def _has_border(cell) -> bool:
    b = cell.border
    return bool(b is not None and any(getattr(getattr(b, side, None), "style", None)
                                      for side in ("left", "right", "top", "bottom")))


def _width_set(ws, col: int) -> bool:
    """这一列的宽度原件里设过没有（openpyxl 的 `customWidth` 只要有宽度就恒为真，不能拿来判；看 `<cols>` 里有没有盖住它的那一条）。"""
    for dim in list(ws.column_dimensions.values()):
        lo = int(dim.min or 0) or None
        hi = int(dim.max or 0) or None
        if lo is None or hi is None:
            continue
        if lo <= col <= hi and dim.width:
            return True
    return False


def _apply(cell, style: tuple) -> None:
    from copy import copy

    font, border, fill, align, fmt = style
    cell.font, cell.border, cell.fill, cell.alignment = copy(font), copy(border), copy(fill), copy(align)
    cell.number_format = fmt


def _dress_header(cell, style: tuple) -> None:
    """留着表头的最终表里没有边框的表头格：字不动，按模板补字体 / 边框 / 对齐；它自己的加粗与字色照留。"""
    from copy import copy

    font, border, fill, align, _fmt = style
    font = copy(font)
    own = cell.font
    if own is not None and own.bold:
        font.bold = True
    try:
        if own is not None and own.color is not None and own.color.type == "rgb" and isinstance(own.color.rgb, str) \
                and own.color.rgb[-6:].upper() != "000000":
            font.color = copy(own.color)
    except Exception:  # noqa: BLE001 - 字色读不出就按模板的
        pass
    _apply(cell, (font, border, fill, align, cell.number_format))


def _fill_final(book: Path, out: Path, plan: Plan, headers: list[str], rows: list[list[str]],
                notes: list[str] | None = None, design: Design | None = None) -> int:
    """把整理好的行写进「最终表」（没有就新开一张），有提醒就在末尾开一张「整理说明」，另存到 `out`。返回写了几行。

    版式照 `design`（`templates/最终表.xlsx`，见文件头）：新开 / 空着的最终表整张照它排；留着表头的最终表，表头的字不动，
    自己带着边框的格照它自己的，没有边框的按列名对上模板补；数据行按列名取模板样式，模板里没有的列用通用样式。"""
    from openpyxl import load_workbook
    from openpyxl.cell.cell import MergedCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    conf = settings()
    wb = load_workbook(str(book))
    name = plan.final or conf["final_sheet"]
    styles: dict[int, tuple] = {}
    row_height: float | None = None
    if plan.final and plan.final in wb.sheetnames and plan.head_row:
        ws = wb[plan.final]
        head_row, cols = plan.head_row, list(plan.head_cols)
        for rng in list(ws.merged_cells.ranges):
            if rng.min_row > head_row:
                ws.unmerge_cells(str(rng))         # 表头以下的合并格先拆开（见文件头）
        for c, head in zip(cols, headers):
            own = ws.cell(row=head_row + 1, column=c)
            if own.has_style and (_has_border(own) or design is None):
                styles[c] = _style_of(own)         # 这张表自己带着版式（xlsx 原版）：照它自己的
                continue
            if design is None:
                continue
            i = design.index_of(head)
            styles[c] = design.body.get(i, _generic_style()) if i >= 0 else _generic_style()
            hc = ws.cell(row=head_row, column=c)
            if not _has_border(hc):
                _dress_header(hc, design.head.get(i, _generic_style()) if i >= 0 else _generic_style())
            if i >= 0 and i in design.widths and not _width_set(ws, c):
                ws.column_dimensions[get_column_letter(c)].width = design.widths[i]
        if design is not None:
            row_height = design.row_height
        for r in range(head_row + 1, (ws.max_row or head_row) + 1):
            for c in range(1, (ws.max_column or 1) + 1):
                cell = ws.cell(row=r, column=c)
                if not isinstance(cell, MergedCell):
                    cell.value = None
    else:
        if plan.final and plan.final in wb.sheetnames:
            ws = wb[plan.final]                    # 有这张表、但一个字都没有：从第一行写表头
        else:
            ws = wb.create_sheet(name[:31])
        head_row, cols = 1, list(range(1, len(headers) + 1))
        for c, head in zip(cols, headers):
            cell = ws.cell(row=1, column=c, value=head)
            letter = get_column_letter(c)
            i = design.index_of(head) if design is not None else -1
            if design is not None:
                _apply(cell, design.head.get(i, _generic_style(bold=True)) if i >= 0 else _generic_style(bold=True))
                styles[c] = design.body.get(i, _generic_style()) if i >= 0 else _generic_style()
            else:
                cell.font = Font(bold=True)
            if i >= 0 and i in design.widths:
                ws.column_dimensions[letter].width = design.widths[i]
            else:
                longest = max([len(str(head))] + [len(str(r[cols.index(c)])) for r in rows if cols.index(c) < len(r)])
                ws.column_dimensions[letter].width = max(8, min(60, longest * 1.6 + 2))
        if design is not None:
            if design.head_height:
                ws.row_dimensions[1].height = design.head_height
            row_height = design.row_height
    for i, row in enumerate(rows, start=1):
        for j, c in enumerate(cols):
            value = row[j] if j < len(row) else ""
            cell = ws.cell(row=head_row + i, column=c)
            if isinstance(cell, MergedCell):
                continue                       # 合并区里藏着的格子写不进去，照表上的样子留着
            if not str(value or "").strip():
                cell.value = None
            else:
                _write_value(cell, str(value))
            if c in styles:
                _apply(cell, styles[c])
        if row_height:
            ws.row_dimensions[head_row + i].height = row_height
    if notes:
        title = _NOTES_SHEET
        n = 2
        while title in wb.sheetnames:
            title = f"{_NOTES_SHEET}{n}"
            n += 1
        sheet = wb.create_sheet(title)
        for i, line in enumerate(notes, start=1):
            sheet.cell(row=i, column=1, value=str(line))
        sheet.column_dimensions["A"].width = 100
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return len(rows)


def export_detail_workbook(src, *, conn: sqlite3.Connection | None = None, cfg: dict | None = None,
                           out_path: str | Path | None = None, progress=None, should_stop=None,
                           notes: str | None = None, plan: Plan | None = None,
                           display_name: str = "", **_ignored) -> tuple[str, str]:
    """带「原始表」的工作簿 → 整理好的明细写进「最终表」，出一份新工作簿。返回 (产物路径, 一句结果)；没成路径是空串。"""
    from bll.formats import sheet_pick
    from bll.formats.ai_convert import to_table
    from bll.formats.content import read_contents
    from bll.formats.excel_layouts import ExcelLayout, load_layout

    plan = plan or detect_single(src)
    if plan is None:
        return "", "这份文件里没有「原始表」。"
    path = Path(plan.path)
    shown = display_name or path.name
    # 读哪几张（见文件头）：没勾过 = 只读「原始表」；勾过 = 勾上的去掉「最终表」
    picked = sheet_pick.picked(path)
    if picked is None:
        readable = [plan.raw]
    else:
        readable = [n for n in plan.names if n in picked and not _same(n, plan.final or "\0")]
    if not readable:
        return "", f"「{shown}」里除了「{plan.final}」没有勾上别的表，没有可读的。"

    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="erpf_final_") as tmp:
        work = Path(tmp)
        book, why = _as_xlsx(plan, work)
        if book is None:
            return "", f"「{shown}」打不开：{why}"
        if plan.final:
            plan.head_row, plan.head_cols, plan.headers = _final_headers(book, plan.final)
        look = design()
        if plan.headers:
            headers = list(plan.headers)
            title = f"订货明细（{plan.final}）"
        elif look is not None:
            # 没有这张表、或它是空的：列照随包版式 `templates/最终表.xlsx`（2026-10-25，见文件头）
            headers = list(look.headers)
            title = f"订货明细（{settings()['final_sheet']}）"
        else:
            base = load_layout("detail")
            if not base.ok or not base.columns:
                return "", base.why or "订货明细的版式读不出来。"
            headers = list(base.columns)
            title = base.title or "订货明细"
        layout = ExcelLayout(key="detail", title=title, columns=headers, roles=guess_roles(headers),
                             block=False, ok=True)
        # 认得出是哪家的生产加工单：程序照最终表的列名直接摆，不交给模型（2026-12-08 规则 64 写死，`program_rows`）。
        # 写了临时信息的照旧交给模型——临时信息说的改动程序照不了
        direct = None if str(notes or "").strip() else program_rows(path, readable, headers)
        if direct is not None and direct[0]:
            table_rows, table_flags = direct
            if progress is not None:
                progress(f"已读出「{'、'.join(readable)}」：{len(table_rows)} 行")
        else:
            with sheet_pick.only({str(path): readable}):
                content = read_contents([path], notes=notes)
            if progress is not None:
                progress(f"已读出「{'、'.join(readable)}」：{content.note or ''}")
            if should_stop is not None and should_stop():
                return "", "已停下来了，这一次没有出文件。"
            # 进度不交给 to_table：那一头流式交回来的是整数（字数），页面那条进度只收一句话（复核 2026-10-21）
            table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop)
            if should_stop is not None and should_stop():
                return "", "已停下来了，这一次没有出文件。"
            if not table.ok or not table.rows:
                return "", table.note or "没整理出明细。"
            table_rows, table_flags = [list(r) for r in table.rows], list(table.flags)
        if out_path:
            out = Path(out_path)
        else:
            from bll.formats.any_export import _out_dir

            out = _out_dir() / f"{Path(shown).stem}_{_STEM_TAIL}_{clock.stamp()}.xlsx"
        notes_lines = [f"来源：{shown}（读的是「{'、'.join(readable)}」）"]
        flags = [str(f) for f in table_flags if str(f).strip()]
        lost: list[str] = []
        try:
            from bll.excel.session import lossy_parts

            lost = lossy_parts(book)
        except Exception:  # noqa: BLE001 - 算不出就不说
            lost = []
        try:
            n = _fill_final(book, out, plan, headers, [list(r) for r in table_rows],
                            notes=(notes_lines + flags) if flags else None, design=look)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            print(f"[final_sheet] 写不进最终表 {path}: {exc!r}", file=sys.stderr, flush=True)
            return "", f"「{plan.final or settings()['final_sheet']}」写不进去：{errtext.said(exc)}"
    if conn is not None:
        from bll.formats.any_export import _register

        _register(conn, out)
    where = f"「{plan.final}」" if plan.final else f"新开的「{settings()['final_sheet']}」"
    said = f"已整理出订货明细：{n} 行，写进{where}（{len(headers)} 列），出到 {out.name}。"
    if lost:
        said += f"原件里的{'、'.join(lost)}存不进这份产物，没带过来。"
    return str(out), said
