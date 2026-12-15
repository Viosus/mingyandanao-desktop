"""照「单据格式」读一份表格单据的逐片明细（2026-11-29，知识库里那一类页，`bll/knowledge/doc_formats.py`）。

由来
----
南玻的「生产加工单」（`docs/大公司/`，不进 git）程序的两种料单读法一行都读不出：没有「编号 / 宽度 / 高度」这几列
——编号在「标签」、尺寸在「产品规格」一格里写成 `1169*4044`、数量是「片数」，产品写在表头上面那一段；而且一张工作表里
一张接一张摞着好几张加工单，表头在第二十几行（原来的读法只在开头十二行里找表头）。审单于是全靠模型，模型读到了尺寸，
却因为那一行太长、引用的片段里没有片数，被核对闸门整条丢掉——用户报的「南玻的单子尺寸识别不到」就是它。

做法：知识库「单据格式」那一页的「读法」写明这家单据哪一格是什么，程序照着读——

- **认法**：整个工作簿的字对得上这一页的「认这种单据」才读（几组词都要在）。
- **表头行**：一行里同时找得到「编号」那一格和尺寸那一格（`宽×高` 一格，或 `宽` `高` 两格）。整张表从头找到尾，
  一张工作表里有几张加工单就有几个表头行。
- **表头上面那一段**（「公司名称：| … | 天津某某」这种标签在左、值在右的）：标签对得上「需方 / 项目名称 / 客户单号 /
  下单日期 / 交货日期 / 产品名称」哪一条的叫法，右边第一格有字、又不是另一个标签的就是它的值，管它下面那一张表。
  这几条要是表头上的一列（平铺的那种表），就每行各读各的。
- **明细行**：表头行往下，编号或尺寸有一样读得出就是一行；整行空着的跳过；有字而编号、尺寸都读不出（或者编号那一格
  写的是「合计」「小计」、又没有尺寸），这张表到头。
- **同一批货的两张工作表只算一张**：后一张工作表每一行的「编号 + 宽 + 高 + 数量」前面都见过，就不再算
  （南玻那份工作簿第二张工作表是同一张加工单的平铺版）；**它有、前面那几行空着的格（单价、金额、图号……）照编号 + 宽 + 高 + 数量
  补进前面那几行**（2026-12-07 旗滨：十六张加工单没有价，最后那张「汇总」逐行写着单价、总价）。
- **没有表头的工作表接着上一张的表读**（2026-12-07 用户第 10 条：多工作表的单据要读全）：上一张工作表读出了逐片明细、这一张
  从头到尾找不到表头，就照上一张最后那张加工单的表头接着读（那一张的产品名称、项目名称也接着管）；读出来没有一行写全了宽高的不算。
- **编号那一格写的是一个标签（以冒号结尾，「批准人：」）、又没有尺寸的一行是表尾的落款**，这张表到头（旗滨的落款行
  「制单人：…批准人：…」那一格正好落在「标签」那一列）。

口径
----
1. 读出来的是单据上那一格的**原值**：宽、高只认数字（一格两个数的按读法写的先后拆），数量只认整数，读不出的留空，
   一个数不猜、不算。面积那一列有才读（记成这一行的总面积）。
2. ~~只在原来两种读法都没读出一行时才走到这里~~（`xls_material.parse_material_list` 的最后一步）。2026-12-15 第三笔起
   原来那两种按词认的读法删了，这里成了 `column_map.read_material` 的第 0 步（`xls_material.read_by_formats`）：
   厂里写进知识库的单据格式认上了就照它读、不问模型；没认上的交给模型认表头。
3. 文件框里没勾的工作表不读（`bll/formats/sheet_pick.keep`）。
4. 「弯钢半径」那一格写成字的（「层一R：2550；弓高：67」）认 R 后面那个数；那一格的原话、箱号一起记进这一行的备注。
5. **箱号记在备注里的样子只此一处**（`BOX_MARK` 写、`box_of` 读，2026-11-29 用户拍板「箱号不同就不提醒」）：这种单据一箱一行，
   同一个编号、同一个尺寸在几个箱里各有一行是常态，不是写重了。核对的「同一个编号写了两遍」（`check/rules.check_material_dup`）
   与整理页的自检（`scan_selfcheck._check_unique_glass_no`）都问 `box_of`：箱号不一样的不提醒，箱号也一样、或有一行没写箱号的照旧提醒。
   料单行没有箱号这一格、库里也没有这一列（共库加不了列），备注是它唯一走得到库里、又读得回来的地方。
   **箱号那一格空着的一行，和上一行装在同一箱**（同一张加工单里往下带；新的一张加工单从头算）：一箱里装了两种规格时
   对方只在第一行写箱号。真样本（订货明细组1 的南玻原始表第 137 行）就是这样，员工整理的「最终表」填的正是上一行的箱号；
   照这样带下来，79 行的（标签、宽、高、片数、箱号）与员工那张表逐行相同。不带的话那一行算「没写箱号」，
   同一个标签别的箱里的行跟着全被提醒。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from bll.knowledge.doc_formats import BLOCK_KEYS, ROW_KEYS, Format, fold, label_key
from schemas.order import MaterialLine, MaterialSheet

#: 认这是哪家的单据时每张工作表最多看多少行（加工单的抬头在每一张的开头，摞得再多前面这些行里也有）
MATCH_ROWS = 400
_PAIR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[*＊×xX]\s*(\d+(?:\.\d+)?)")
_RADIUS_RE = re.compile(r"R\s*[：:=]?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
#: 编号那一格写着这几个字、又没有尺寸的一行是合计行，不是一片玻璃（这张表到头了）
_TOTAL_WORDS = ("合计", "小计", "总计", "共计", "汇总")
#: 箱号记进备注里的样子（文件头口径 5）：备注的几截用「；」接，这一截以它开头
BOX_MARK = "箱号 "
_BOX_RE = re.compile(r"(?:^|；)" + BOX_MARK + r"([^；]+)")


def box_of(remark) -> str:
    """一行备注里记着的箱号；没记回空串。全角折成半角、去掉空白，拿来比（比的时候再折大小写）。"""
    m = _BOX_RE.search(str(remark or ""))
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", m.group(1))) if m else ""


@dataclass
class Block:
    """一张加工单（或平铺表的一整张）：表头上面那一段读到的几格 + 它下面的逐片行。"""

    sheet: str = ""
    header_row: int = -1
    #: 表头上面那一段：键（`doc_formats.BLOCK_KEYS`）→ 值
    fields: dict = field(default_factory=dict)
    lines: list = field(default_factory=list)
    #: 与 `lines` 一一对应：这一行在工作表里的行号（从 0 数）、尺寸那一格的原话（跳回原件、摆出处用）
    rows: list = field(default_factory=list)
    quotes: list = field(default_factory=list)
    #: 这张表的表头：键 → 列号（下一张没有表头的工作表接着用它读）
    cols: dict = field(default_factory=dict)


@dataclass
class FormatRead:
    """照一页单据格式读一个工作簿的结果。`blocks` 空 = 没读出来（调用方照旧走原来的路）。"""

    fmt: Format | None = None
    blocks: list = field(default_factory=list)
    #: 说在明处的话（哪张工作表是同一批货的另一种摆法、没算）
    notes: list = field(default_factory=list)

    @property
    def lines(self) -> list:
        return [ln for b in self.blocks for ln in b.lines]

    def first(self, key: str) -> str:
        """第一张写了这一格的加工单上的值（需方、项目名称这种整份单据多半只有一个）。"""
        for b in self.blocks:
            got = str(b.fields.get(key) or "").strip()
            if got:
                return got
        return ""

    def sheets(self) -> list[MaterialSheet]:
        """收成料单的样子：一张工作表一份（几张加工单的行接在一起，各行带着自己的产品名称）。"""
        out: dict[str, MaterialSheet] = {}
        for b in self.blocks:
            ms = out.get(b.sheet)
            if ms is None:
                ms = out[b.sheet] = MaterialSheet(sheet_name=b.sheet, project_name=str(b.fields.get("project") or ""))
            ms.lines.extend(b.lines)
        return list(out.values())


def _text(sheet, r: int, c: int) -> str:
    from bll.parsers.piece_table import _text as cell_text

    return cell_text(sheet, r, c)


def _num(sheet, r: int, c: int) -> float | None:
    from bll.parsers.piece_table import _num as cell_num

    return cell_num(sheet, r, c)


def book_text(book, path=None) -> str:
    """整个工作簿前面那些行的字（`fold` 过，认是哪家的单据用）。没勾的工作表不看。"""
    from bll.formats.sheet_pick import keep

    parts: list[str] = []
    for sheet in book.sheets():
        if path is not None and not keep(path, sheet.name):
            continue
        for r in range(min(sheet.nrows, MATCH_ROWS)):
            seen = ""
            for c in range(sheet.ncols):
                t = _text(sheet, r, c)
                if t and t != seen:              # 合并格里重复写的同一个值只算一次
                    parts.append(t)
                    seen = t
    return fold(" ".join(parts))


def _names_in_row(sheet, r: int) -> dict[str, int]:
    """这一行每一格的字（归一过）→ 最左边那一格的列号。"""
    out: dict[str, int] = {}
    for c in range(sheet.ncols):
        key = label_key(_text(sheet, r, c))
        if key and key not in out:
            out[key] = c
    return out


def _header_cols(sheet, r: int, fmt: Format) -> dict[str, int] | None:
    """这一行是不是逐片那张表的表头：是就回 键 → 列号（读法里每一条按先后找，先找到的算），不是回 None。"""
    names = _names_in_row(sheet, r)
    if not names:
        return None
    cols: dict[str, int] = {}
    for key in dict.fromkeys(ROW_KEYS + BLOCK_KEYS):
        for label in fmt.of(key):
            if label in names:
                cols[key] = names[label]
                break
    sized = "width_height" in cols or "height_width" in cols or ("width" in cols and "height" in cols)
    return cols if ("glass_no" in cols and sized) else None


def _all_labels(fmt: Format) -> set:
    return {label for names in fmt.labels.values() for label in names}


def _collect_fields(sheet, r: int, fmt: Format, seen: dict, known: set) -> None:
    """表头上面那一段的一行：标签对得上读法里哪一条的叫法，右边有字、又不是另一个标签的那几格依次是它的值
    （`seen[标签]` 是一串：第 1 格、第 2 格……；读法写「右边第N格」的取第 N 个，见 `_resolve`）。碰到下一个标签就停。"""
    wanted = {label for key in BLOCK_KEYS for label in fmt.of(key)}
    want_n = max([n for (key, _label), n in fmt.nth.items() if key in BLOCK_KEYS] + [1])
    for c in range(sheet.ncols):
        raw = _text(sheet, r, c)
        name = label_key(raw)
        if not name or name not in wanted or name in seen:
            continue
        values: list[str] = []
        for c2 in range(c + 1, sheet.ncols):
            value = _text(sheet, r, c2).strip()
            if not value or label_key(value) == name:
                continue                          # 空格子，或合并格里重复写的同一个标签
            if values and value == values[-1]:
                continue                          # 合并格：打开时一片格子都写着同一个值，只算一格
            if label_key(value) in known or value.endswith(("：", ":")):
                break                             # 右边紧跟的是另一个标签：这一格没填
            values.append(value)
            if len(values) >= want_n:
                break
        if values:
            seen[name] = values


def _resolve(fmt: Format, seen: dict) -> dict:
    """标签 → 值 收成 键 → 值：一条读法写了几种叫法的，按先后取第一个有值的；写了「右边第N格」的取那一格。"""
    out: dict = {}
    for key in BLOCK_KEYS:
        for label in fmt.of(key):
            values = seen.get(label) or []
            n = fmt.nth_of(key, label)
            if len(values) >= n and values[n - 1]:
                out[key] = values[n - 1]
                break
    return out


def _pair(text: str) -> tuple[float | None, float | None]:
    m = _PAIR_RE.search(unicodedata.normalize("NFKC", str(text or "")))
    if not m:
        return None, None
    return float(m.group(1)), float(m.group(2))


def _size(sheet, r: int, cols: dict) -> tuple[float | None, float | None, str]:
    """这一行的 (宽, 高, 尺寸那一格的原话)。分开的两格先认；没有或读不全再认一格两个数的那一种。"""
    w = h = None
    quote = ""
    if "width" in cols and "height" in cols:
        w, h = _num(sheet, r, cols["width"]), _num(sheet, r, cols["height"])
        if w is not None and h is not None:
            return w, h, f"{_text(sheet, r, cols['width'])}*{_text(sheet, r, cols['height'])}"
    for key, wide_first in (("width_height", True), ("height_width", False)):
        if key not in cols:
            continue
        quote = _text(sheet, r, cols[key]).strip()
        a, b = _pair(quote)
        if a is not None and b is not None:
            return (a, b, quote) if wide_first else (b, a, quote)
    return w, h, quote


def _radius(sheet, r: int, cols: dict) -> tuple[float | None, str]:
    if "radius" not in cols:
        return None, ""
    got = _num(sheet, r, cols["radius"])
    text = _text(sheet, r, cols["radius"]).strip()
    if got is not None:
        return (got if got > 0 else None), ""
    m = _RADIUS_RE.search(unicodedata.normalize("NFKC", text))
    value = float(m.group(1)) if m else None
    return (value if value else None), text


def _row_blank(sheet, r: int) -> bool:
    return not any(_text(sheet, r, c).strip() for c in range(sheet.ncols))


def _row_line(sheet, r: int, cols: dict, fields: dict, box_above: str = ""):
    """一行明细 → (MaterialLine, 尺寸那一格的原话)；编号、尺寸都读不出回 None（这张表到头了）。

    `box_above`：同一张加工单里上一行的箱号——这一行箱号那一格空着就用它（文件头口径 5）。"""
    no = _text(sheet, r, cols["glass_no"]).strip()
    width, height, quote = _size(sheet, r, cols)
    if width is None and height is None and (not no or no.endswith(("：", ":"))
                                             or fold(no).rstrip(":：").startswith(_TOTAL_WORDS)):
        return None
    qty = _num(sheet, r, cols["qty"]) if "qty" in cols else None
    radius, radius_said = _radius(sheet, r, cols)
    config = _text(sheet, r, cols["config"]).strip() if "config" in cols else ""
    remark = [_text(sheet, r, cols["remark"]).strip() if "remark" in cols else "", radius_said]
    box = (_text(sheet, r, cols["box_no"]).strip() if "box_no" in cols else "") or box_above
    if box:
        remark.append(f"{BOX_MARK}{box}")
    line = MaterialLine(
        glass_no=no,
        product_config=config or str(fields.get("config") or ""),
        width_mm=width,
        height_mm=height,
        qty=int(qty) if qty is not None and float(qty).is_integer() and qty >= 0 else None,
        total_area_m2=_num(sheet, r, cols["area"]) if "area" in cols else None,
        drawing_no=_text(sheet, r, cols["drawing_no"]).strip() if "drawing_no" in cols else "",
        remark="；".join(x for x in remark if x),
        radius_mm=radius,
        unit_price=_num(sheet, r, cols["unit_price"]) if "unit_price" in cols else None,
        amount=_num(sheet, r, cols["amount"]) if "amount" in cols else None,
    )
    return line, quote


def _read_rows(sheet, r: int, fmt: Format, block: Block, box: str = "") -> int:
    """从第 r 行起把逐片的行读进 `block`（照 `block.cols`），读到下一个表头、或一行编号尺寸都读不出为止。回停在哪一行。
    `box`：上一行的箱号（空着的一行往下带）。"""
    cols = block.cols
    while r < sheet.nrows:
        if _row_blank(sheet, r):
            r += 1
            continue
        if _header_cols(sheet, r, fmt) is not None:
            break
        got = _row_line(sheet, r, cols, block.fields, box)
        if got is None:
            break
        line, quote = got
        box = box_of(line.remark)
        # 平铺的那种表：需方、项目名称这几格是表头上的一列，取这张表第一行写着的
        for key in BLOCK_KEYS:
            if key in cols and not block.fields.get(key):
                value = _text(sheet, r, cols[key]).strip()
                if value:
                    block.fields[key] = value
        block.lines.append(line)
        block.rows.append(r)
        block.quotes.append(quote)
        r += 1
    return r


def _has_header(sheet, fmt: Format) -> bool:
    return any(_header_cols(sheet, r, fmt) is not None for r in range(sheet.nrows))


def read_sheet(sheet, fmt: Format, *, carry: Block | None = None) -> list[Block]:
    """一张工作表里照这一页读法读得出的每一张加工单。

    `carry`：上一张工作表最后那张加工单。这一张从头到尾找不到表头，就照它的表头接着读（产品名称、项目名称也接着管）；
    读出来没有一行写全了宽高的不算（只是恰好对得上列的另一张表）。"""
    if carry is not None and carry.cols and not _has_header(sheet, fmt):
        # 编号那一列得在这一张表里（右边几列空着的，Excel 存的时候本来就不算进列数，越界的格读成空）
        if sheet.ncols <= carry.cols.get("glass_no", 0):
            return []
        block = Block(sheet=sheet.name, header_row=-1, fields=dict(carry.fields), cols=dict(carry.cols))
        _read_rows(sheet, 0, fmt, block, box_of(carry.lines[-1].remark) if carry.lines else "")
        if any(ln.width_mm is not None and ln.height_mm is not None for ln in block.lines):
            return [block]
        return []
    known = _all_labels(fmt)
    blocks: list[Block] = []
    seen: dict = {}
    r = 0
    while r < sheet.nrows:
        cols = _header_cols(sheet, r, fmt)
        if cols is None:
            _collect_fields(sheet, r, fmt, seen, known)
            r += 1
            continue
        block = Block(sheet=sheet.name, header_row=r, fields=_resolve(fmt, seen), cols=cols)
        r = _read_rows(sheet, r + 1, fmt, block)
        if block.lines:
            blocks.append(block)
        seen = {}                   # 下一张加工单的那一段从头攒
    return blocks


def _key(ln) -> tuple:
    return fold(ln.glass_no), ln.width_mm, ln.height_mm, ln.qty


def _signature(lines) -> Counter:
    return Counter(_key(ln) for ln in lines)


#: 同一批货的另一张工作表补进前面那几行的格（前面那一行空着才补）
_FILL_FIELDS = ("unit_price", "amount", "drawing_no", "total_area_m2", "radius_mm", "product_config")


def _fill_from(blocks: list, lines: list) -> None:
    """同一批货的另一张工作表（`lines`）有、前面已经算过的那几行（`blocks`）空着的格，照编号 + 宽 + 高 + 数量补上；
    同一个键有几行的照先后一一对上。前面写了的一格不动。"""
    earlier: dict = {}
    for b in blocks:
        for ln in b.lines:
            earlier.setdefault(_key(ln), []).append(ln)
    for ln in lines:
        bucket = earlier.get(_key(ln))
        if not bucket:
            continue
        target = bucket.pop(0)
        for name in _FILL_FIELDS:
            mine, theirs = getattr(target, name), getattr(ln, name)
            if (mine is None or mine == "") and theirs not in (None, ""):
                setattr(target, name, theirs)


def read_book(book, path=None, formats=None) -> FormatRead:
    """照知识库里的单据格式读一个工作簿（xlrd 的 book）。没有哪一页认得上、或认上了读不出一行，`blocks` 是空的。"""
    from bll.formats.sheet_pick import keep
    from bll.knowledge import doc_formats

    usable = [f for f in (doc_formats.load() if formats is None else formats) if f.reads_rows]
    if not usable:
        return FormatRead()
    text = book_text(book, path)
    for fmt in usable:
        if not fmt.matches(text):
            continue
        out = FormatRead(fmt=fmt)
        counted: Counter = Counter()
        last: Block | None = None          # 上一张工作表最后那张加工单（下一张没有表头时接着它读）
        for sheet in book.sheets():
            if path is not None and not keep(path, sheet.name):
                continue
            blocks = read_sheet(sheet, fmt, carry=last)
            lines = [ln for b in blocks for ln in b.lines]
            if not lines:
                last = None
                continue
            last = blocks[-1]
            sig = _signature(lines)
            if counted and not (sig - counted):
                _fill_from(out.blocks, lines)
                out.notes.append(f"「{sheet.name}」和前面的工作表是同一批货，只算一份。")
                continue
            counted += sig
            out.blocks.extend(blocks)
        if out.blocks:
            return out
    return FormatRead()


def read_file(path, formats=None) -> FormatRead:
    """读一份 xls / xlsx。打不开、不是工作簿回空结果（永不抛：调用方照旧走原来的路）。"""
    from bll.check.table_read import _xls_open

    try:
        book = _xls_open(path)
    except Exception:  # noqa: BLE001 - 不是 Excel、坏文件、加了密码
        return FormatRead()
    try:
        return read_book(book, path, formats)
    except Exception as exc:  # noqa: BLE001 - 读法出任何岔子都不拦原来的路
        import sys

        print(f"[format_sheet] 照单据格式读表没成: {exc!r}", file=sys.stderr, flush=True)
        return FormatRead()


__all__ = ["Block", "FormatRead", "book_text", "read_sheet", "read_book", "read_file", "MATCH_ROWS"]
