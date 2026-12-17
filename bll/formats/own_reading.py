"""自家导出的单据自带读法（2026-12-16 用户选「导出时自带读法」）：写进文件属性、读的时候核得上就照它读、不问模型。

为什么
------
合同 / 订单 / 对账单 / 外协单是程序自己摆的：哪一行是表头、哪一行是分组 / 合计 / 附加计费 / 定金、抬头哪一格是需方，
渲染那一刻全知道。原先读回来（比对组读回自家输出、录进 ERP、核对框、导入）还要问模型「哪一列、哪一行是什么」，
花钱不说，模型还会指错（2026-12-16 真跑：组7、组11 把「项目名称」指到加工要求整格）。

做法
----
- **写**（`Marks`）：渲染器边摆边记——表头在哪一行、每一列是什么、每一个不是一片玻璃的行是哪一种、哪一格是什么；
  `wb.save` 之前 `Marks.write(wb)` 写进自定义文档属性 `PROP`（表上看不见）。记的东西与模型答「认表」「认行」两问的
  **同一个形状**（`column_map.COLUMNS_PROMPT` / `table_rows.ROWS_PROMPT`），读的时候直接交给现有读法，核格子那一套照旧跑。
- **属性里不放内容**（文件要发给客户，属性看得见）：只有工作表名、行号、列号、种类、截哪一段（起止位置），以及「锚」——
  那一格原文的 sha1 前 12 位。客户名、价、项目名一个字都不进属性。
- **读**（`answers`）：读属性、逐项核，一条不过整份不用（进日志），照旧问模型：
  1. 表头那一（两）行的锚对得上；
  2. 每个记了的行，记的那一格（锚）原文对得上；要截一段的格子，整格原文对得上；
  3. **没记的行只许是一片玻璃**：不空、又不像一片玻璃（`table_rows.piece_like`）的行，每一行都得记过。
  插了行、改了合计那一行的字、换了一张表、属性版本认不得——都核不上。玻璃那几行不记：宽高数量改了照样读
  （读的是格子里的数，不是属性）；改出来合计对不上，由 `column_map` 的自检照旧说。
- 文字的写法两头同一个函数（`check.table_read._text`，读格子那一份）；锚去空白后比，截段按原文比。
- **Word 大合同**（2026-12-16 第四笔 B3，用户选「大合同也自带读法」）：读回时 Word 照 `any_grid` 摆成一张「正文」表再读
  （`contract_diff.as_workbook`），写的那一头照同一个摆法先摆一遍（`laid_out`）、照写进去的字找到产品表那几行记
  （`exports_big_contract._stamp_reading`），读法写进 docx 自己的 `docProps/custom.xml`（`write_docx`）；读回摆临时工作簿时
  把它带过去（`carry`）。尺寸「1600*9000」写在同一格、先高后宽，记成 `size_hw` 那一列，交认表答案时写成 `size` + `size_order`
  （原先 `contract_diff` 按大合同表头那两个词写死高×宽，没定「照书写先后」规则的厂读不出尺寸）。

线程：读一次 zip 里一个小部件，不连库、不问模型。永不抛（读不了当没有）。
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

#: 自定义文档属性的名字；值是一段 JSON（`v` 是版本：认不得的版本当没有）
PROP = "mingyan.reading"
VERSION = 1
_CUSTOM_PART = "docProps/custom.xml"


def _text(value) -> str:
    from bll.check.table_read import _text as cell_text  # noqa: PLC2701 - 读格子那一份写法，两头一致

    return cell_text(value)


def _compact(text) -> str:
    return "".join(str(text or "").split())


def _h(text: str) -> str:
    return hashlib.sha1(str(text).encode("utf-8")).hexdigest()[:12]


def _rows_hash(rows) -> str:
    """几行格子的指纹：只算有字的格子（连同第几列），表右边多几格空的不算（读回来的宽度与写的时候不一定一样）。"""
    return _h("|".join(f"{i}:{_compact(c)}" for row in rows for i, c in enumerate(row) if _compact(c)))


def _letter(col: int) -> str:
    from bll.formats.table_rows import col_letter

    return col_letter(int(col) - 1)


def _index(letter) -> int | None:
    from bll.formats.table_rows import col_index

    return col_index(letter)


# ---------------------------------------------------------------- 写

class Marks:
    """一份单据导出时记下的读法。行列号从 1 起（openpyxl 的写法）。工作表记对象：渲染器最后才把新表改回模板那张的名字。"""

    def __init__(self, doc: str):
        self.doc = doc
        self._sheets: list[dict] = []

    def _sheet(self, ws) -> dict | None:
        return next((s for s in self._sheets if s["ws"] is ws), None)

    def table(self, ws, header_row: int, span: int, cols: dict) -> None:
        """这张表的表头在第几行、占几行，每一样在第几列（`column_map.ROLES` 的名字；宽高写在同一格的那一列写
        `size_hw`（先高后宽）/ `size_wh`，`table_rows.SIZE_KEYS`）。"""
        if self._sheet(ws) is None:
            self._sheets.append({"ws": ws, "header": (int(header_row), max(1, int(span))),
                                 "cols": {k: int(v) for k, v in cols.items() if v}, "rows": {}})

    def item(self, ws, row: int, kind: str, **refs) -> None:
        """第 `row` 行是 `kind`（`table_rows.KINDS`）；`refs` 每一格写列号（整格），或 (列号, 那一截原文[, 紧挨着它前面的字])。
        这张表没记过表头的不记。"""
        sheet = self._sheet(ws)
        if sheet is None:
            return
        sheet["rows"].setdefault(int(row), []).append((kind, refs))

    def has(self, ws, kind: str) -> bool:
        sheet = self._sheet(ws)
        return sheet is not None and any(k == kind for its in sheet["rows"].values() for k, _r in its)

    def field_after_label(self, ws, kind: str, value: str, *, before_row: int) -> None:
        """抬头上「标签：值」那一格（本厂那几格模板一打开就填了，填的时候不知道落在哪一行）：表头上面第一格写着
        「…：<值>」的就是它。这张表已经记过这一种的不再记。"""
        value = str(value or "").strip()
        if not value or self.has(ws, kind):
            return
        for r in range(1, max(1, before_row)):
            for c in range(1, ws.max_column + 1):
                text = _text(ws.cell(row=r, column=c).value)
                for colon in ("：", ":"):
                    at = text.find(colon)
                    if at >= 0 and text[at + 1:].strip().startswith(value):
                        self.item(ws, r, kind, cell=(c, value))
                        return

    def write(self, wb) -> bool:
        """记下的写进 `wb` 的自定义文档属性（`wb.save` 之前调）。写成了交 True；没记表头、写不进去交 False（照旧能读，只是要问模型）。"""
        try:
            value = self.payload(wb)
            return bool(value) and _set_prop(wb, value)
        except Exception as exc:  # noqa: BLE001 - 写不进去：照旧出单，读的时候问模型
            print(f"[own_reading] 读法没写进去: {exc!r}", file=sys.stderr, flush=True)
            return False

    def payload(self, wb) -> str:
        """记下的读法（属性的值，一段 JSON）；`wb` 里一张记过表头的都没有交空串。"""
        sheets = [self._dump(s) for s in self._sheets if s["ws"] in wb.worksheets]
        if not sheets:
            return ""
        return json.dumps({"v": VERSION, "doc": self.doc, "sheets": sheets}, ensure_ascii=False, separators=(",", ":"))

    def _dump(self, sheet: dict) -> dict:
        from bll.formats.table_rows import piece_like

        ws = sheet["ws"]
        hr, span = sheet["header"]
        width = ws.max_column
        texts = {r: [_text(ws.cell(row=r, column=c).value) for c in range(1, width + 1)]
                 for r in range(1, ws.max_row + 1)}
        col_at = {k: v - 1 for k, v in sheet["cols"].items()}
        rows = dict(sheet["rows"])
        heads = set(range(hr, hr + span))
        for r, line in texts.items():
            # 没记的、不空、又不像一片玻璃的行（标题、条款、落款……）记成「别的」：读的时候没记的行只许是一片玻璃
            if r in rows or r in heads or not any(line) or piece_like(line, col_at):
                continue
            rows[r] = [("skip", {})]
        out_rows = []
        for r in sorted(rows):
            line = texts.get(r, [])
            entry: dict = {"r": r, "k": []}
            anchor = self._anchor(ws, r, width)
            if anchor:
                entry["a"] = [_letter(anchor), _h(_compact(line[anchor - 1]))]
            for kind, refs in rows[r]:
                got = {}
                for key, ref in refs.items():
                    dumped = self._ref(line, ref)
                    if dumped is not None:
                        got[key] = dumped
                entry["k"].append([kind, got])
            out_rows.append(entry)
        head_hash = _rows_hash(texts.get(r, []) for r in sorted(heads))
        return {"s": ws.title, "h": [hr, span], "hh": head_hash,
                "c": {k: _letter(v) for k, v in sheet["cols"].items()}, "rows": out_rows}

    @staticmethod
    def _anchor(ws, r: int, width: int) -> int:
        """这一行认它的那一格：第一格写着字（不是数、不是公式）的；没有交 0（那一行读的时候只看在不在）。"""
        for c in range(1, width + 1):
            value = ws.cell(row=r, column=c).value
            if isinstance(value, str) and not value.startswith("=") and _compact(value):
                return c
        return 0

    @staticmethod
    def _ref(line: list, ref):
        """一格 → 列号字母（整格）或 [列号, 起, 止, 整格原文的指纹]（截一段）。那一截在格子里找不到的不记。"""
        if isinstance(ref, int):
            return _letter(ref)
        col, part = int(ref[0]), str(ref[1] or "")
        before = str(ref[2]) if len(ref) > 2 and ref[2] else ""
        raw = line[col - 1] if 0 < col <= len(line) else ""
        if not part:
            return None
        at = raw.find(before + part) if before else raw.find(part)
        if at < 0:
            return None
        start = at + len(before)
        return [_letter(col), start, start + len(part), _h(raw)]


def _set_prop(wb, value: str) -> bool:
    from openpyxl.packaging.custom import StringProperty

    props = wb.custom_doc_props
    if PROP in props.names:
        del props[PROP]
    props.append(StringProperty(name=PROP, value=value))
    return True


# ---------------------------------------------------------------- Word：照读回那一头的摆法记、写进 docx

def laid_out(path):
    """一份 Word 照读回那一头同一个摆法（`any_grid.grids_of` → `book_of`）摆成的工作簿；读不出交 None。不抛。"""
    try:
        from bll.parsers import any_grid

        sheets, _why = any_grid.grids_of(path, "docx")
        return any_grid.book_of(sheets) if sheets else None
    except Exception as exc:  # noqa: BLE001 - 摆不成：不记读法，读的时候问模型
        print(f"[own_reading] Word 摆不成格子: {exc!r}", file=sys.stderr, flush=True)
        return None


_CUSTOM_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"


def write_docx(path, marks: "Marks", wb) -> bool:
    """`marks` 记的读法（照 `laid_out(path)` 那个工作簿记的）写进 docx 的 `docProps/custom.xml`。写成了交 True。不抛。"""
    try:
        value = marks.payload(wb)
        if not value:
            return False
        from docx import Document
        from docx.opc.packuri import PackURI
        from docx.opc.part import Part
        from xml.sax.saxutils import escape

        doc = Document(str(path))
        package = doc.part.package
        for rel in list(package.rels.values()):
            if rel.reltype == _CUSTOM_RT:
                del package.rels[rel.rId]
        blob = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
                'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
                '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="' + PROP + '">'
                '<vt:lpwstr>' + escape(value) + '</vt:lpwstr></property></Properties>').encode("utf-8")
        part = Part(PackURI("/" + _CUSTOM_PART), _CUSTOM_CT, blob, package)
        package.relate_to(part, _CUSTOM_RT)
        doc.save(str(path))
        return True
    except Exception as exc:  # noqa: BLE001 - 写不进去：照旧出单，读的时候问模型
        print(f"[own_reading] 读法没写进 Word: {exc!r}", file=sys.stderr, flush=True)
        return False


def carry(src, wb) -> bool:
    """`src`（Word 等摆成格子读的原件）记着读法的，带进摆出来的临时工作簿 `wb`（`contract_diff.as_workbook`）。不抛。"""
    try:
        value = _prop(Path(str(src)))
        return bool(value) and _set_prop(wb, value)
    except Exception as exc:  # noqa: BLE001 - 带不过去：照旧问模型
        print(f"[own_reading] 读法没带进临时工作簿: {exc!r}", file=sys.stderr, flush=True)
        return False


# ---------------------------------------------------------------- 读

def _prop(path: Path) -> str:
    """文件里 `PROP` 那一项的值；不是 xlsx、没有这一项交空串。"""
    try:
        with zipfile.ZipFile(path) as z:
            if _CUSTOM_PART not in z.namelist():
                return ""
            xml = z.read(_CUSTOM_PART)
    except (OSError, zipfile.BadZipFile, KeyError):
        return ""
    from xml.etree import ElementTree as ET

    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    for prop in root:
        if prop.get("name") == PROP:
            return "".join(child.text or "" for child in prop)
    return ""


def _cell(row, ci) -> str:
    if ci is None or ci < 0 or ci >= len(row):
        return ""
    return str(row[ci] if row[ci] is not None else "")


def answers(path, grids) -> tuple[dict, dict] | None:
    """这份是自家导出、记着读法、核得上：交 (认表答案, 认行答案)，与模型答的同一个形状；不然交 None（照旧问模型）。
    `grids` 是 `column_map._grids` 读出来的格子（文件框里没勾的工作表不在里面：那几张不读）。"""
    p = Path(path)
    raw = _prop(p)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return _no(p, "属性不是 JSON")
    if not isinstance(data, dict) or data.get("v") != VERSION or not isinstance(data.get("sheets"), list):
        return _no(p, "版本认不得")
    by_name = dict(grids)
    tables, items = [], []
    for sh in data["sheets"]:
        try:
            got = _sheet_answers(sh, by_name)
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            return _no(p, f"读法写得不对: {exc!r}")
        if isinstance(got, str):
            return _no(p, got)
        if got is None:
            continue                     # 这一张没读（文件框里没勾）
        tables.append(got[0])
        items.extend(got[1])
    if not tables:
        return None
    return {"tables": tables}, {"doc": str(data.get("doc") or ""), "items": items}


def _no(p: Path, why: str) -> None:
    print(f"[own_reading] {p.name} 记着的读法对不上（{why}），照旧问模型", file=sys.stderr, flush=True)
    return None


def _sheet_answers(sh: dict, by_name: dict):
    """一张表：(认表那一项, [认行的几项])；这张不在格子里交 None；核不上交原因（字符串）。"""
    from bll.check.ai_review import _header_cells  # noqa: PLC2701 - 两行表头合成一行的同一个办法
    from bll.formats.table_rows import piece_like

    name = str(sh["s"])
    grid = by_name.get(name)
    if grid is None:
        return None
    hr, span = int(sh["h"][0]), int(sh["h"][1])
    heads = list(range(hr - 1, hr - 1 + span))
    if heads[-1] >= len(grid):
        return f"「{name}」表头那几行不在了"
    if _rows_hash(grid[r] for r in heads) != sh["hh"]:
        return f"「{name}」表头改过"
    cols = {}
    for role, letter in sh["c"].items():
        ci = _index(letter)
        if ci is None:
            return f"「{name}」列号认不得"
        cols[role] = ci
    from bll.formats.column_map import SIZE_ORDERS

    order_of = {key: order for order, key in SIZE_ORDERS.items()}
    header = _header_cells(grid, hr - 1, span)
    columns = {}
    for role, ci in cols.items():
        text = header[ci] if ci < len(header) else ""
        if not text:
            return f"「{name}」{role} 那一列表头是空的"
        if role in order_of:
            # 宽高写在同一格的那一列：交认表答案的写法（「size」+ 先后）
            columns["size"], columns["size_order"] = text, order_of[role]
        else:
            columns[role] = text
    marked: set[int] = set()
    items = []
    for entry in sh["rows"]:
        r = int(entry["r"]) - 1
        if not 0 <= r < len(grid):
            # 表尾那几行空着时读格子那一步不交（openpyxl 的 max_row 只到有字的那一行）：记的是「别的」就不碍事
            if all(kind == "skip" for kind, _refs in entry["k"]):
                continue
            return f"「{name}」第 {r + 1} 行不在了"
        row = grid[r]
        marked.add(r)
        anchor = entry.get("a")
        if anchor:
            ci = _index(anchor[0])
            if ci is None or _h(_compact(_cell(row, ci))) != anchor[1]:
                return f"「{name}」第 {r + 1} 行改过"
        for kind, refs in entry["k"]:
            item = {"sheet": name, "row": r + 1, "kind": kind}
            for key, ref in refs.items():
                if isinstance(ref, str):
                    item[key] = ref
                    continue
                letter, start, end, digest = ref
                text = _cell(row, _index(letter))
                if _h(text) != digest:
                    return f"「{name}」第 {r + 1} 行 {letter} 那一格改过"
                item[key] = {"cell": letter, "text": text[int(start):int(end)]}
            if kind != "skip":
                items.append(item)
    for r, row in enumerate(grid):
        if r in marked or r in heads or not any(str(c or "").strip() for c in row):
            continue
        if not piece_like(row, cols):
            return f"「{name}」第 {r + 1} 行是后来添的"
    return {"sheet": name, "header_row": hr, "columns": columns}, items


__all__ = ["PROP", "VERSION", "Marks", "answers", "carry", "laid_out", "write_docx"]
