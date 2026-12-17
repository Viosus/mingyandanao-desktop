"""用一串加工动作加工一份 Excel，另存一份新的（2026-12-16，拍板见 `bll/docedit/__init__.py`）。

入口 `process(src, ops, out_path, sheet="")`：原件只读，加工出来的落在 `out_path`（.xlsx）。

口径（别退回去的）：
1. **原件一个字节都不动**：.xlsx 从文件对象读（云端缓存按对象键命名、可能没有后缀，openpyxl 按后缀认档会拒）；
   老 .xls / 网页表格改名的假 xls 先经 `bll/excel/session.convert_xls_to_xlsx` 转成 xlsx 副本（转换说了没带过去的照说）；
   CSV / Excel 2003 XML 照 `bll/check/table_read.read_grids` 读成格子另建一份。
2. **要么整份出、要么一份都不出**：一步不成就停，说清第几步、为什么，不出半截的文件；存完再用 openpyxl 打开一遍核过，
   打不开删掉、如实说。
3. **一步一步照顺序做**：后一步的行号列号照前一步做完之后的表（插删行列之后地址会变，同在 Excel 里一步步点）。
4. **插删行列时跟着挪的**（openpyxl 自己不挪，铁律 8）：所有工作表里指到这张表的公式引用（指到删掉那几格的写成 #REF!，
   同 Excel）、合并格、行高 / 列宽。浮动的图、条件格式、数据有效性不跟着挪。
5. **数由程序算**（铁律 1）：「按列算」「算一格」只收一条式子（`bll/docedit/calc.py`），程序逐行代进去算；
   算不出的那一格不写（不拿 0 顶，铁律 3），说清哪几行、为什么。式子里点到的格是公式时用 Excel 存过的那个结果；
   本次加工里新写的公式没有结果，算不出。
6. 每一步做了什么由程序数出来（改了几格、删了哪几行），交回调用方上屏——不让模型自己报。
7. 原件里有 openpyxl 存不回去的东西（WPS 嵌入格的图、图形等，`session.lossy_parts`）：照样加工，结果里说一句哪几样没带过来。

零 Qt、不联网、不落库。
"""

from __future__ import annotations

import io
import re
import shutil
import tempfile
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
from bll.docedit.calc import CalcError, Expr, col_index, col_letters, plain, round_to

#: 一次最多几步
MAX_OPS = 200

#: 动作 → 中文名（出错时「第 N 步（插行）」那几个字；工具条逐件行也用）
OP_ZH = {
    "set": "改格", "calc": "按列算", "insert_rows": "插行", "delete_rows": "删行",
    "delete_rows_where": "按条件删行", "insert_cols": "插列", "delete_cols": "删列", "sort": "排序",
    "replace": "替换文字", "style": "改格式", "merge": "合并格", "unmerge": "拆开合并格",
    "col_width": "列宽", "row_height": "行高", "add_sheet": "加工作表", "delete_sheet": "删工作表",
    "rename_sheet": "工作表改名", "freeze": "冻结窗格", "copy_range": "复制", "clear": "清空",
}

#: 按条件删行认的几种条件 → 中文
RULE_ZH = {
    "empty": "是空的", "not_empty": "不是空的", "eq": "等于", "ne": "不等于", "contains": "含有",
    "not_contains": "不含", "gt": "大于", "ge": "大于等于", "lt": "小于", "le": "小于等于",
}

_HEX = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_REF_PART = r"\$?[A-Z]{1,3}\$?\d+|\$?[A-Z]{1,3}|\$?\d+"
_REF = re.compile(rf"^(?:(?P<sheet>'(?:[^']|'')+'|[^'!]+)!)?(?P<a>{_REF_PART})(?::(?P<b>{_REF_PART}))?$")
_PART = re.compile(r"^(\$?)([A-Z]{1,3})?(\$?)(\d+)?$")


class StepError(Exception):
    """这一步做不了：`str(exc)` 是原因（给人看的）。"""


@dataclass
class Outcome:
    ok: bool
    said: str
    steps: list = field(default_factory=list)
    path: str = ""
    notes: list = field(default_factory=list)


# ================================================================ 打开

def _sniff(path: Path) -> tuple[str, str]:
    """(kind, fmt)：kind 照 `formats.sniff`，fmt 照 `sheet_format`（xlsx / xls / html / csv / xmlss）。"""
    from bll.formats.sniff import sheet_format, sniff

    got = sniff(path)
    return got.kind, (sheet_format(path, got) if got.kind in ("sheet", "csv", "xls_html", "xml_sheet") else "")


def open_book(src: str | Path, work_dir: Path):
    """读成一个可以改的 openpyxl 工作簿。返回 (wb, 缓存值表, 说明那几句)；读不了抛 StepError。"""
    from openpyxl import Workbook, load_workbook

    p = Path(str(src))
    kind, fmt = _sniff(p)
    notes: list[str] = []
    if fmt == "xlsx":
        data = p.read_bytes()
        try:
            wb = load_workbook(io.BytesIO(data), data_only=False)
        except Exception as exc:  # noqa: BLE001 - 坏文件、加密的都归这一句
            raise StepError(f"这份表打不开（{errtext.said(exc)}）。") from exc
        cached = _cached_values(wb, data)
        try:
            from bll.excel.session import lossy_parts

            lost = lossy_parts(p)
        except Exception:  # noqa: BLE001 - 只是少说一句
            lost = []
        if lost:
            notes.append(f"原件里的{'、'.join(lost)}没带进加工出来的这份")
        return wb, cached, notes
    if fmt in ("xls", "html"):
        from bll.excel.session import convert_xls_to_xlsx

        tmp = work_dir / "原件.xls"
        shutil.copyfile(p, tmp)
        out, said = convert_xls_to_xlsx(tmp, out_dir=work_dir)
        if out is None:
            raise StepError(said or "这份老格式的表转不过来。")
        try:
            wb = load_workbook(str(out), data_only=False)
        except Exception as exc:  # noqa: BLE001
            raise StepError(f"这份表打不开（{errtext.said(exc)}）。") from exc
        notes.append("老格式的表加工出来是 xlsx")
        tail = _conversion_loss(said)
        if tail:
            notes.append(tail)
        return wb, {}, notes
    if fmt in ("csv", "xmlss"):
        from bll.check.table_read import read_grids

        grids = read_grids(p, fmt=fmt, max_rows=1_000_000, max_cols=16384)
        if not grids or not any(g[1] for g in grids):
            raise StepError("这份表里没读出格子。")
        wb = Workbook()
        wb.remove(wb.active)
        from bll.excel.session import num_or_text

        for name, rows, _n_rows, _n_cols in grids:
            ws = wb.create_sheet(title=_sheet_title(name or "Sheet1", wb))
            for row in rows:
                ws.append([num_or_text(v) if isinstance(v, str) else v for v in row])
        notes.append("加工出来是 xlsx")
        return wb, {}, notes
    if kind in ("docx", "doc"):
        raise StepError("这是一份 Word，不是表格。")
    raise StepError("这份文件不是 Excel 表格。")


def _conversion_loss(said: str) -> str:
    """`convert_xls_to_xlsx` 那句里「没带过去」的那半句（有才回）。"""
    for part in re.split(r"[。；]", str(said or "")):
        if "没带" in part or "带不过" in part:
            return part.strip("，, ")
    return ""


def _sheet_title(name: str, wb) -> str:
    base = re.sub(r"[\\/*?:\[\]]", "_", str(name))[:31] or "Sheet1"
    title, n = base, 1
    while title in wb.sheetnames:
        n += 1
        title = f"{base[:28]}_{n}"
    return title


def _cached_values(wb, data: bytes) -> dict:
    """公式格上 Excel 存过的那个结果，按格子对象记（插删行列时格子对象跟着挪，记的不会错位）。
    记成 {id(格子): (格子, 结果)}：攥着格子本身，取的时候核 `is` ——格子删掉之后 id 会被新格子拿去，光凭 id 会认错。"""
    from openpyxl import load_workbook

    try:
        vals = load_workbook(io.BytesIO(data), data_only=True)
    except Exception:  # noqa: BLE001 - 读不出结果只是公式格算不了
        return {}
    out: dict = {}
    try:
        for ws in wb.worksheets:
            if ws.title not in vals.sheetnames:
                continue
            vs = vals[ws.title]
            for row in ws.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        v = vs.cell(row=cell.row, column=cell.column).value
                        if v is not None:
                            out[id(cell)] = (cell, v)
    finally:
        vals.close()
    return out


# ================================================================ 地址

def parse_rows(spec, *, limit: int) -> list[int]:
    """「5」「5-8」「5,7,9-12」或 [5, 6] → 排好、去重的行号。超出 1..limit 或认不出抛 StepError。"""
    return _parse_span(spec, limit=limit, what="行", conv=lambda s: int(s))


def parse_cols(spec, *, limit: int = 16384) -> list[int]:
    """「C」「C-E」「C,E」或 ["C", "E"] → 排好、去重的列号（A = 1）。"""
    def conv(s: str) -> int:
        s = s.strip().upper()
        if not re.fullmatch(r"[A-Z]{1,3}", s):
            raise ValueError(s)
        return col_index(s)

    return _parse_span(spec, limit=limit, what="列", conv=conv)


def _parse_span(spec, *, limit: int, what: str, conv) -> list[int]:
    if spec in (None, "", []):
        raise StepError(f"没给是哪几{what}。")
    parts = spec if isinstance(spec, list) else re.split(r"[,，、\s]+", str(spec).strip())
    out: set[int] = set()
    for part in parts:
        text = str(part).strip()
        if not text:
            continue
        bits = re.split(r"\s*(?:-|－|~|～|到|至|:)\s*", text)
        try:
            if len(bits) == 1:
                lo = hi = conv(bits[0])
            elif len(bits) == 2:
                lo, hi = conv(bits[0]), conv(bits[1])
            else:
                raise ValueError(text)
        except (ValueError, TypeError) as exc:
            raise StepError(f"「{text}」认不出是哪几{what}。") from exc
        if lo > hi:
            lo, hi = hi, lo
        if lo < 1 or hi > limit:
            raise StepError(f"第 {hi if hi > limit else lo} {what}不在表里（表到第 {limit} {what}）。")
        if hi - lo > 1_048_576:
            raise StepError(f"「{text}」太大了。")
        out.update(range(lo, hi + 1))
    if not out:
        raise StepError(f"没给是哪几{what}。")
    return sorted(out)


def _cell_pos(addr) -> tuple[int, int]:
    from bll.excel.session import parse_cell

    pos = parse_cell(str(addr or "").replace("$", ""))
    if pos is None:
        raise StepError(f"「{addr}」不是格子的地址（要像 D5 这样写）。")
    return pos


def _bounds(ws, rng) -> tuple[int, int, int, int]:
    """「A1:F1」「A1」「D:D」「2:5」→ (最小列, 最小行, 最大列, 最大行)。整列 / 整行按这张表用到的范围。"""
    from openpyxl.utils.cell import range_boundaries

    text = str(rng or "").replace("$", "").strip().upper()
    if not text:
        raise StepError("没给是哪一块格子。")
    if ":" not in text:
        text = f"{text}:{text}"
    try:
        c1, r1, c2, r2 = range_boundaries(text)
    except (ValueError, TypeError) as exc:
        raise StepError(f"「{rng}」不是一块格子的写法（要像 A1:F1 这样写）。") from exc
    c1 = c1 or 1
    r1 = r1 or 1
    c2 = c2 or max(1, ws.max_column)
    r2 = r2 or max(1, ws.max_row)
    return c1, r1, c2, r2


# ================================================================ 公式引用跟着挪

def _part(text: str) -> tuple[str, int | None, str, int | None]:
    m = _PART.match(text)
    if not m:
        return "", None, "", None
    return m.group(1), (col_index(m.group(2)) if m.group(2) else None), m.group(3), (int(m.group(4)) if m.group(4) else None)


def _part_text(cabs: str, col: int | None, rabs: str, row: int | None) -> str:
    return f"{cabs}{col_letters(col) if col else ''}{rabs if row else ''}{row if row else ''}"


def _shift_index(lo: int | None, hi: int | None, at: int, delta: int) -> tuple[int | None, int | None, bool]:
    """一段（lo..hi，单格时两头一样）在 `at` 插（delta > 0）/ 删（delta < 0，删的是 at..at-delta-1）之后的样子。
    返回 (新 lo, 新 hi, 整段都删没了)。没有这一维（整行 / 整列的引用）原样。"""
    if lo is None or hi is None:
        return lo, hi, False
    if delta > 0:
        return (lo + delta if lo >= at else lo), (hi + delta if hi >= at else hi), False
    n = -delta
    end = at + n - 1
    if lo >= at and hi <= end:
        return lo, hi, True
    new_lo = lo if lo < at else (at if lo <= end else lo - n)
    new_hi = hi if hi < at else (at - 1 if hi <= end else hi - n)
    return new_lo, new_hi, False


def _shift_ref(value: str, own_sheet: str, target: str, axis: str, at: int, delta: int) -> str:
    m = _REF.match(value)
    if not m:
        return value
    sheet = m.group("sheet")
    name = sheet[1:-1].replace("''", "'") if sheet and sheet.startswith("'") else sheet
    if (name or own_sheet) != target:
        return value
    a = _part(m.group("a"))
    b = _part(m.group("b")) if m.group("b") else None
    if a[1] is None and a[3] is None:
        return value                                     # 认不出（像个名称）
    idx = 1 if axis == "col" else 3
    lo, hi = a[idx], (b[idx] if b else a[idx])
    new_lo, new_hi, gone = _shift_index(lo, hi, at, delta)
    if gone:
        return "#REF!"
    a = list(a)
    a[idx] = new_lo
    out = _part_text(*a)
    if b:
        b = list(b)
        b[idx] = new_hi
        out += ":" + _part_text(*b)
    return (f"{sheet}!" if sheet else "") + out


def _rewrite_formulas(wb, fn) -> int:
    """每张表里每个公式格过一遍 `fn(token 的字, 公式所在的表名) -> 新字`。回改了几格。"""
    from openpyxl.formula.tokenizer import Tokenizer

    changed = 0
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                val = cell.value
                if cell.data_type != "f" or not isinstance(val, str) or not val.startswith("="):
                    continue
                try:
                    tok = Tokenizer(val)
                except Exception:  # noqa: BLE001 - 认不出的公式不碰
                    continue
                touched = False
                for item in tok.items:
                    if item.type == "OPERAND" and item.subtype == "RANGE":
                        new = fn(item.value, ws.title)
                        if new != item.value:
                            item.value = new
                            touched = True
                if touched:
                    cell.value = tok.render()
                    changed += 1
    return changed


def _shift_formulas(wb, title: str, axis: str, at: int, delta: int) -> None:
    _rewrite_formulas(wb, lambda v, own: _shift_ref(v, own, title, axis, at, delta))


def _affected_merges(ws, axis: str, at: int) -> list:
    out = []
    for rng in list(ws.merged_cells.ranges):
        hi = rng.max_col if axis == "col" else rng.max_row
        if hi >= at:
            out.append((rng.min_col, rng.min_row, rng.max_col, rng.max_row))
    return out


def _structural(editor: "_Editor", ws, axis: str, at: int, delta: int) -> None:
    """在 `at` 插 delta 行 / 列（delta < 0 = 删 at 起的 -delta 行 / 列），连同合并格、公式、行高列宽一起挪。"""
    merges = _affected_merges(ws, axis, at)
    for c1, r1, c2, r2 in merges:
        ws.unmerge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    if axis == "row":
        if delta > 0:
            ws.insert_rows(at, delta)
        else:
            ws.delete_rows(at, -delta)
    else:
        if delta > 0:
            ws.insert_cols(at, delta)
        else:
            ws.delete_cols(at, -delta)
    for c1, r1, c2, r2 in merges:
        if axis == "row":
            r1, r2, gone = _shift_index(r1, r2, at, delta)
        else:
            c1, c2, gone = _shift_index(c1, c2, at, delta)
        if gone or (r1 == r2 and c1 == c2) or r1 > r2 or c1 > c2:
            continue
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    _shift_formulas(editor.wb, ws.title, axis, at, delta)
    _shift_dims(ws, axis, at, delta)


def _shift_dims(ws, axis: str, at: int, delta: int) -> None:
    if axis == "row":
        dims = ws.row_dimensions
        items = sorted(((int(k), v) for k, v in list(dims.items())), key=lambda kv: kv[0])
        for k, _v in items:
            del dims[k]
        for k, v in items:
            new, _hi, gone = _shift_index(k, k, at, delta)
            if gone:
                continue
            v.index = new
            dims[new] = v
        return
    dims = ws.column_dimensions
    items = []
    for key, v in list(dims.items()):
        lo = v.min or col_index(key)
        hi = v.max or lo
        items.append((lo, hi, v))
        del dims[key]
    for lo, hi, v in sorted(items, key=lambda t: t[0]):
        new_lo, new_hi, gone = _shift_index(lo, hi, at, delta)
        if gone or new_lo is None or new_hi is None or new_lo > new_hi:
            continue
        letter = col_letters(new_lo)
        v.index = letter
        v.min, v.max = new_lo, new_hi
        dims[letter] = v


# ================================================================ 执行

class _Editor:
    def __init__(self, wb, cached: dict, default_sheet: str) -> None:
        self.wb = wb
        self.cached = cached                    # {id(格子): (格子, Excel 存过的结果)}
        self.default_sheet = (default_sheet or "").strip()
        self.dirty: dict = {}                   # 本次写过的格 {id(格子): 格子}（攥着格子本身，同上）

    def is_dirty(self, cell) -> bool:
        return self.dirty.get(id(cell)) is cell

    def cached_of(self, cell):
        got = self.cached.get(id(cell))
        return got[1] if got is not None and got[0] is cell else None

    def mark(self, cell) -> None:
        self.dirty[id(cell)] = cell

    # ---- 共用 ----

    def ws(self, op: dict):
        name = str(op.get("sheet") or "").strip() or self.default_sheet
        if not name:
            return self.wb.worksheets[0]
        if name not in self.wb.sheetnames:
            raise StepError(f"没有叫「{name}」的工作表，有的是：{'、'.join(self.wb.sheetnames)}。")
        return self.wb[name]

    def value_of(self, ws, row: int, col: int):
        """算数时一格的值：公式格用 Excel 存过的结果（本次加工里写过的没有结果）。"""
        cell = ws.cell(row=row, column=col)
        val = cell.value
        if cell.data_type == "f":
            if self.is_dirty(cell):
                return None
            return self.cached_of(cell)
        return val

    def write(self, ws, row: int, col: int, value) -> None:
        from openpyxl.cell.cell import MergedCell

        cell = ws.cell(row=row, column=col)
        if isinstance(cell, MergedCell):
            raise StepError(f"{col_letters(col)}{row} 在合并格里（只有合并格左上角那一格写得进去）。")
        cell.value = value
        self.mark(cell)

    @staticmethod
    def as_cell_value(value):
        from bll.excel.session import num_or_text

        if isinstance(value, str):
            return num_or_text(value)
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return str(value)

    # ---- 动作 ----

    def op_set(self, op: dict) -> str:
        from bll.excel.session import max_cells_per_write

        ws = self.ws(op)
        cells = op.get("cells")
        if not isinstance(cells, list) or not cells:
            raise StepError("没给要改的格。")
        cap = max_cells_per_write()
        if len(cells) > cap:
            raise StepError(f"一步最多改 {cap} 格，这一步给了 {len(cells)} 格。")
        plan = []
        for c in cells:
            if not isinstance(c, dict):
                raise StepError("要改的格里有一项写错了。")
            row, col = _cell_pos(c.get("cell"))
            plan.append((row, col, self.as_cell_value(c.get("value"))))
        for row, col, value in plan:
            self.write(ws, row, col, value)
        return f"「{ws.title}」改了 {len(plan)} 格"

    def op_calc(self, op: dict) -> str:
        ws = self.ws(op)
        expr_text = str(op.get("expr") or "").strip()
        digits = op.get("digits")
        try:
            digits = None if digits in (None, "") else int(digits)
        except (TypeError, ValueError) as exc:
            raise StepError("留几位小数要写成整数。") from exc
        as_formula = bool(op.get("as_formula"))
        target = str(op.get("cell") or "").strip()
        try:
            if target:
                expr = Expr(expr_text, row_mode=False)
            else:
                expr = Expr(expr_text, row_mode=True)
        except CalcError as exc:
            raise StepError(str(exc)) from exc
        get = lambda r, c: self.value_of(ws, r, c)          # noqa: E731
        if target:
            row, col = _cell_pos(target)
            if as_formula:
                text = expr.formula()
                self.write(ws, row, col, f"=ROUND({text[1:]},{digits})" if digits is not None else text)
                return f"「{ws.title}」{col_letters(col)}{row} 写了公式"
            try:
                val = expr.eval(get)
            except CalcError as exc:
                raise StepError(f"{col_letters(col)}{row} 算不出：{exc}。") from exc
            if digits is not None:
                val = round_to(val, digits)
            self.write(ws, row, col, plain(val))
            return f"「{ws.title}」{col_letters(col)}{row} 算出 {plain(val)}"
        column = str(op.get("column") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{1,3}", column):
            raise StepError("没给算出来写进哪一列（像 F 这样写），也没给写进哪一格。")
        col = col_index(column)
        rows = parse_rows(op.get("rows"), limit=max(ws.max_row, 1))
        done, missed = 0, []
        for r in rows:
            if as_formula:
                text = expr.formula(r)
                self.write(ws, r, col, f"=ROUND({text[1:]},{digits})" if digits is not None else text)
                done += 1
                continue
            try:
                val = expr.eval(get, r)
            except CalcError as exc:
                missed.append(f"第 {r} 行{exc}")
                continue
            if digits is not None:
                val = round_to(val, digits)
            self.write(ws, r, col, plain(val))
            done += 1
        what = "写了公式" if as_formula else "算了"
        said = f"「{ws.title}」{column} 列按「{expr_text}」{what} {done} 行"
        if missed:
            said += f"；{len(missed)} 行算不出、空着没写（{'；'.join(missed[:5])}{'等' if len(missed) > 5 else ''}）"
        return said

    def op_insert_rows(self, op: dict) -> str:
        ws = self.ws(op)
        at, count = _int(op.get("at"), "从第几行插"), _int(op.get("count") or 1, "插几行")
        if at < 1 or count < 1 or count > 100_000:
            raise StepError("插在第几行、插几行要是正整数。")
        last = max(ws.max_row, 1)
        if at > last + 1:
            raise StepError(f"「{ws.title}」只有 {last} 行，插不到第 {at} 行前面。")
        style_row = at if at <= ws.max_row else at - 1
        styles = {c: copy(ws.cell(row=style_row, column=c)._style) for c in range(1, ws.max_column + 1)} \
            if style_row >= 1 else {}
        height = ws.row_dimensions[style_row].height if style_row >= 1 and style_row in ws.row_dimensions else None
        _structural(self, ws, "row", at, count)
        for r in range(at, at + count):
            for c, st in styles.items():
                ws.cell(row=r, column=c)._style = copy(st)
            if height:
                ws.row_dimensions[r].height = height
        values = op.get("values")
        filled = 0
        if isinstance(values, list) and values:
            start_col = col_index(str(op.get("from_col") or "A").strip().upper() or "A")
            rows_vals = values if isinstance(values[0], list) else [values]
            if len(rows_vals) > count:
                raise StepError(f"插 {count} 行，却给了 {len(rows_vals)} 行的字。")
            for i, vals in enumerate(rows_vals):
                for j, v in enumerate(vals if isinstance(vals, list) else [vals]):
                    self.write(ws, at + i, start_col + j, self.as_cell_value(v))
                    filled += 1
        said = f"「{ws.title}」在第 {at} 行前插了 {count} 行"
        return said + (f"，填了 {filled} 格" if filled else "")

    def op_delete_rows(self, op: dict) -> str:
        ws = self.ws(op)
        rows = parse_rows(op.get("rows"), limit=max(ws.max_row, 1))
        self._delete_rows(ws, rows)
        return f"「{ws.title}」删了 {len(rows)} 行（{_span_said(rows, '行')}）"

    def _delete_rows(self, ws, rows: list[int]) -> None:
        for lo, hi in reversed(_blocks(rows)):
            _structural(self, ws, "row", lo, -(hi - lo + 1))

    def op_delete_rows_where(self, op: dict) -> str:
        ws = self.ws(op)
        column = str(op.get("column") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{1,3}", column):
            raise StepError("没给按哪一列判（像 E 这样写）。")
        rule = str(op.get("rule") or "").strip()
        if rule not in RULE_ZH:
            raise StepError(f"条件只认：{'、'.join(f'{k}（{v}）' for k, v in RULE_ZH.items())}。")
        want = op.get("value")
        if rule not in ("empty", "not_empty") and want in (None, ""):
            raise StepError(f"「{RULE_ZH[rule]}」要给比的是什么。")
        col = col_index(column)
        span = op.get("rows")
        rows = parse_rows(span, limit=max(ws.max_row, 1)) if span not in (None, "", []) else list(range(1, ws.max_row + 1))
        hits = [r for r in rows if _matches(self.value_of(ws, r, col), rule, want)]
        if not hits:
            return f"「{ws.title}」{column} 列{RULE_ZH[rule]}{'' if want in (None, '') else f'「{want}」'}的行一行都没有，没删"
        self._delete_rows(ws, hits)
        cond = f"{column} 列{RULE_ZH[rule]}{'' if want in (None, '') else f'「{want}」'}"
        return f"「{ws.title}」按 {cond}删了 {len(hits)} 行（原来的{_span_said(hits, '行')}）"

    def op_insert_cols(self, op: dict) -> str:
        ws = self.ws(op)
        at_txt = str(op.get("at") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{1,3}", at_txt):
            raise StepError("没给插在哪一列前面（像 C 这样写）。")
        at, count = col_index(at_txt), _int(op.get("count") or 1, "插几列")
        if count < 1 or count > 1000:
            raise StepError("插几列要是正整数。")
        style_col = at if at <= ws.max_column else at - 1
        styles = {r: copy(ws.cell(row=r, column=style_col)._style) for r in range(1, ws.max_row + 1)} \
            if style_col >= 1 else {}
        _structural(self, ws, "col", at, count)
        for c in range(at, at + count):
            for r, st in styles.items():
                ws.cell(row=r, column=c)._style = copy(st)
        return f"「{ws.title}」在 {at_txt} 列前插了 {count} 列"

    def op_delete_cols(self, op: dict) -> str:
        ws = self.ws(op)
        cols = parse_cols(op.get("cols"), limit=max(ws.max_column, 1))
        for lo, hi in reversed(_blocks(cols)):
            _structural(self, ws, "col", lo, -(hi - lo + 1))
        return f"「{ws.title}」删了 {len(cols)} 列（{'、'.join(col_letters(c) for c in cols[:8])}{'等' if len(cols) > 8 else ''}）"

    def op_sort(self, op: dict) -> str:
        from openpyxl.formula.translate import Translator

        ws = self.ws(op)
        rows = parse_rows(op.get("rows"), limit=max(ws.max_row, 1))
        lo, hi = rows[0], rows[-1]
        if len(rows) != hi - lo + 1:
            raise StepError("排序的行要连成一片。")
        by = op.get("by")
        if isinstance(by, (str, dict)):
            by = [by]
        keys = []
        for k in by if isinstance(by, list) else []:
            if isinstance(k, str):
                k = {"column": k}
            if not isinstance(k, dict):
                continue
            c = str(k.get("column") or "").strip().upper()
            if not re.fullmatch(r"[A-Z]{1,3}", c):
                raise StepError(f"按哪一列排「{k.get('column')}」认不出（像 C 这样写）。")
            keys.append((col_index(c), bool(k.get("desc"))))
        if not keys:
            raise StepError("没给按哪一列排。")
        for rng in ws.merged_cells.ranges:
            if rng.max_row >= lo and rng.min_row <= hi:
                raise StepError(f"第 {lo} 到 {hi} 行里有合并格 {rng.coord}，排不了序。")
        width = max(ws.max_column, 1)
        snap = []
        for r in range(lo, hi + 1):
            cells = []
            for c in range(1, width + 1):
                cell = ws.cell(row=r, column=c)
                dirty = self.is_dirty(cell)
                cells.append((cell.value, copy(cell._style), cell.data_type, None if dirty else self.cached_of(cell),
                              dirty))
            height = ws.row_dimensions[r].height if r in ws.row_dimensions else None
            snap.append((r, cells, height))

        def keyval(entry, col):
            raw = entry[1][col - 1]
            v = raw[3] if raw[2] == "f" else raw[0]
            from bll.numfmt import parse_num

            if v in (None, ""):
                return None
            n = parse_num(v)
            return (0, n, "") if n is not None else (1, 0, str(v).strip())

        order = list(snap)
        for col, desc in reversed(keys):
            filled = [e for e in order if keyval(e, col) is not None]
            empty = [e for e in order if keyval(e, col) is None]
            filled.sort(key=lambda e: keyval(e, col), reverse=desc)
            order = filled + empty                          # 空的恒排在最后（同 Excel）
        for new_r, (old_r, cells, height) in zip(range(lo, hi + 1), order):
            for c, (value, style, dtype, cached, dirty) in enumerate(cells, 1):
                target = ws.cell(row=new_r, column=c)
                if dtype == "f" and isinstance(value, str) and new_r != old_r:
                    try:
                        value = Translator(value, origin=f"{col_letters(c)}{old_r}").translate_formula(
                            f"{col_letters(c)}{new_r}")
                    except Exception:  # noqa: BLE001 - 认不出的公式原样
                        pass
                target.value = value
                target._style = style
                self.dirty.pop(id(target), None)
                self.cached.pop(id(target), None)
                if dirty:
                    self.mark(target)
                elif cached is not None:
                    self.cached[id(target)] = (target, cached)
            if height:
                ws.row_dimensions[new_r].height = height
            elif new_r in ws.row_dimensions:
                ws.row_dimensions[new_r].height = None
        said = "、".join(f"{col_letters(c)} 列{'从大到小' if d else '从小到大'}" for c, d in keys)
        return f"「{ws.title}」第 {lo} 到 {hi} 行按 {said}排了"

    def op_replace(self, op: dict) -> str:
        ws_list = [self.ws(op)] if (op.get("sheet") or self.default_sheet) else list(self.wb.worksheets)
        find = op.get("find")
        if find in (None, ""):
            raise StepError("没给要换掉的字。")
        find = str(find)
        new = "" if op.get("replace") is None else str(op.get("replace"))
        whole = bool(op.get("whole_cell"))
        case = op.get("match_case")
        case = True if case is None else bool(case)
        rng = op.get("range")
        n_cells = 0
        for ws in ws_list:
            c1, r1, c2, r2 = _bounds(ws, rng) if rng else (1, 1, max(ws.max_column, 1), max(ws.max_row, 1))
            for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
                for cell in row:
                    val = cell.value
                    if not isinstance(val, str) or cell.data_type == "f":
                        continue
                    got = _replace_text(val, find, new, whole=whole, case=case)
                    if got != val:
                        self.write(ws, cell.row, cell.column, self.as_cell_value(got) if whole else got)
                        n_cells += 1
        where = f"「{ws_list[0].title}」" if len(ws_list) == 1 else "每张工作表"
        if not n_cells:
            return f"{where}里没有「{find}」，没换"
        return f"{where}把 {n_cells} 格里的「{find}」换成了「{new}」"

    def op_style(self, op: dict) -> str:
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

        ws = self.ws(op)
        c1, r1, c2, r2 = _bounds(ws, op.get("range"))
        if (c2 - c1 + 1) * (r2 - r1 + 1) > 2_000_000:
            raise StepError("一次改格式的格子太多了。")
        font_kw = {}
        for key, attr in (("bold", "bold"), ("italic", "italic")):
            if op.get(key) is not None:
                font_kw[attr] = bool(op.get(key))
        if op.get("underline") is not None:
            font_kw["underline"] = "single" if op.get("underline") else None
        if op.get("font_size") not in (None, ""):
            try:
                font_kw["size"] = float(op.get("font_size"))
            except (TypeError, ValueError) as exc:
                raise StepError("字号要写成数。") from exc
        if op.get("font_name"):
            font_kw["name"] = str(op.get("font_name"))
        if op.get("font_color"):
            font_kw["color"] = _argb(op.get("font_color"))
        fill = None
        if op.get("fill_color") is not None:
            fill = PatternFill() if op.get("fill_color") in ("", "none") else \
                PatternFill("solid", start_color=_argb(op.get("fill_color")), end_color=_argb(op.get("fill_color")))
        align_kw = {}
        h = op.get("align")
        if h:
            if h not in ("left", "center", "right"):
                raise StepError("左右对齐只认 left / center / right。")
            align_kw["horizontal"] = h
        v = op.get("valign")
        if v:
            if v not in ("top", "center", "bottom"):
                raise StepError("上下对齐只认 top / center / bottom。")
            align_kw["vertical"] = v
        if op.get("wrap") is not None:
            align_kw["wrap_text"] = bool(op.get("wrap"))
        border = None
        if op.get("border"):
            kind = str(op.get("border"))
            if kind == "none":
                border = Border()
            elif kind in ("thin", "medium", "thick"):
                side = Side(style=kind)
                border = Border(left=side, right=side, top=side, bottom=side)
            else:
                raise StepError("边框只认 thin / medium / thick / none。")
        fmt = op.get("number_format")
        if not (font_kw or fill is not None or align_kw or border is not None or fmt):
            raise StepError("没给要改成什么格式。")
        n = 0
        for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
            for cell in row:
                if font_kw:
                    f = copy(cell.font)
                    for k, val in font_kw.items():
                        if k == "color":
                            f.color = val
                        else:
                            setattr(f, k, val)
                    cell.font = f
                if fill is not None:
                    cell.fill = copy(fill)
                if align_kw:
                    a = copy(cell.alignment)
                    for k, val in align_kw.items():
                        setattr(a, k, val)
                    cell.alignment = a
                if border is not None:
                    cell.border = copy(border)
                if fmt:
                    cell.number_format = str(fmt)
                n += 1
        return f"「{ws.title}」{_range_said(c1, r1, c2, r2)} 改了格式（{n} 格）"

    def op_merge(self, op: dict) -> str:
        ws = self.ws(op)
        c1, r1, c2, r2 = _bounds(ws, op.get("range"))
        if c1 == c2 and r1 == r2:
            raise StepError("一格用不着合并。")
        for rng in ws.merged_cells.ranges:
            if not (rng.max_row < r1 or rng.min_row > r2 or rng.max_col < c1 or rng.min_col > c2):
                raise StepError(f"{_range_said(c1, r1, c2, r2)} 和已有的合并格 {rng.coord} 叠在一起。")
        dropped = [f"{col_letters(c)}{r}" for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)
                   if (r, c) != (r1, c1) and ws.cell(row=r, column=c).value not in (None, "")]
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        said = f"「{ws.title}」合并了 {_range_said(c1, r1, c2, r2)}"
        if dropped:
            said += f"（{'、'.join(dropped[:5])}{'等' if len(dropped) > 5 else ''}原有的字随合并去掉了）"
        return said

    def op_unmerge(self, op: dict) -> str:
        ws = self.ws(op)
        c1, r1, c2, r2 = _bounds(ws, op.get("range"))
        hits = [rng for rng in list(ws.merged_cells.ranges)
                if not (rng.max_row < r1 or rng.min_row > r2 or rng.max_col < c1 or rng.min_col > c2)]
        if not hits:
            raise StepError(f"{_range_said(c1, r1, c2, r2)} 里没有合并格。")
        for rng in hits:
            ws.unmerge_cells(rng.coord)
        return f"「{ws.title}」拆开了 {len(hits)} 块合并格（{'、'.join(r.coord for r in hits[:5])}）"

    def op_col_width(self, op: dict) -> str:
        ws = self.ws(op)
        cols = parse_cols(op.get("cols"))
        width = _num(op.get("width"), "列宽")
        for c in cols:
            ws.column_dimensions[col_letters(c)].width = width
        return f"「{ws.title}」{len(cols)} 列的列宽改成 {plain_num(width)}"

    def op_row_height(self, op: dict) -> str:
        ws = self.ws(op)
        rows = parse_rows(op.get("rows"), limit=max(ws.max_row, 1))
        height = _num(op.get("height"), "行高")
        for r in rows:
            ws.row_dimensions[r].height = height
        return f"「{ws.title}」{len(rows)} 行的行高改成 {plain_num(height)}"

    def op_add_sheet(self, op: dict) -> str:
        name = str(op.get("name") or "").strip()
        if not name:
            raise StepError("没给新工作表的名字。")
        _check_title(name, self.wb)
        src = str(op.get("copy_of") or "").strip()
        if src:
            if src not in self.wb.sheetnames:
                raise StepError(f"没有叫「{src}」的工作表。")
            ws = self.wb.copy_worksheet(self.wb[src])
            ws.title = name
            return f"照「{src}」复制了一张工作表「{name}」"
        self.wb.create_sheet(title=name)
        return f"加了一张空工作表「{name}」"

    def op_delete_sheet(self, op: dict) -> str:
        name = str(op.get("name") or op.get("sheet") or "").strip()
        if name not in self.wb.sheetnames:
            raise StepError(f"没有叫「{name}」的工作表。")
        if len(self.wb.sheetnames) == 1:
            raise StepError("只剩这一张工作表，删不了。")
        self.wb.remove(self.wb[name])
        broken = _rewrite_formulas(self.wb, lambda v, own: "#REF!" if _ref_sheet(v, own) == name else v)
        if self.default_sheet == name:
            self.default_sheet = ""
        said = f"删了工作表「{name}」"
        return said + (f"（别的表里 {broken} 格公式指着它，成了 #REF!）" if broken else "")

    def op_rename_sheet(self, op: dict) -> str:
        name = str(op.get("name") or op.get("sheet") or "").strip()
        new = str(op.get("new_name") or "").strip()
        if name not in self.wb.sheetnames:
            raise StepError(f"没有叫「{name}」的工作表。")
        if not new:
            raise StepError("没给新名字。")
        if new == name:
            return f"「{name}」名字没变"
        _check_title(new, self.wb)
        self.wb[name].title = new
        quoted = f"'{new}'" if re.search(r"[^A-Za-z0-9_一-鿿]", new) else new

        def fix(v: str, own: str) -> str:
            m = _REF.match(v)
            if not m or not m.group("sheet") or _ref_sheet(v, own) != name:
                return v
            return f"{quoted}!{v.split('!', 1)[1]}"

        _rewrite_formulas(self.wb, fix)
        if self.default_sheet == name:
            self.default_sheet = new
        return f"工作表「{name}」改名「{new}」"

    def op_freeze(self, op: dict) -> str:
        ws = self.ws(op)
        cell = str(op.get("cell") or "").strip().upper()
        if not cell:
            ws.freeze_panes = None
            return f"「{ws.title}」取消了冻结"
        _cell_pos(cell)
        ws.freeze_panes = cell
        return f"「{ws.title}」冻结在 {cell}"

    def op_copy_range(self, op: dict) -> str:
        from openpyxl.formula.translate import Translator

        src_ws = self.ws(op)
        c1, r1, c2, r2 = _bounds(src_ws, op.get("range"))
        to_name = str(op.get("to_sheet") or "").strip()
        if to_name and to_name not in self.wb.sheetnames:
            raise StepError(f"没有叫「{to_name}」的工作表。")
        dst_ws = self.wb[to_name] if to_name else src_ws
        tr, tc = _cell_pos(op.get("to"))
        if (c2 - c1 + 1) * (r2 - r1 + 1) > 1_000_000:
            raise StepError("一次复制的格子太多了。")
        snap = [[(src_ws.cell(row=r, column=c).value, copy(src_ws.cell(row=r, column=c)._style),
                  src_ws.cell(row=r, column=c).data_type) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        merges = [(m.min_col, m.min_row, m.max_col, m.max_row) for m in src_ws.merged_cells.ranges
                  if m.min_col >= c1 and m.max_col <= c2 and m.min_row >= r1 and m.max_row <= r2]
        for i, row in enumerate(snap):
            for j, (value, style, dtype) in enumerate(row):
                r, c = tr + i, tc + j
                if dtype == "f" and isinstance(value, str):
                    try:
                        value = Translator(value, origin=f"{col_letters(c1 + j)}{r1 + i}").translate_formula(
                            f"{col_letters(c)}{r}")
                    except Exception:  # noqa: BLE001
                        pass
                self.write(dst_ws, r, c, value)
                dst_ws.cell(row=r, column=c)._style = style
        for m1, n1, m2, n2 in merges:
            dst_ws.merge_cells(start_row=tr + n1 - r1, start_column=tc + m1 - c1,
                               end_row=tr + n2 - r1, end_column=tc + m2 - c1)
        return (f"把「{src_ws.title}」{_range_said(c1, r1, c2, r2)} 复制到"
                f"「{dst_ws.title}」{col_letters(tc)}{tr} 起")

    def op_clear(self, op: dict) -> str:
        from openpyxl.cell.cell import MergedCell

        ws = self.ws(op)
        c1, r1, c2, r2 = _bounds(ws, op.get("range"))
        n = 0
        for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
            for cell in row:
                if isinstance(cell, MergedCell) or cell.value in (None, ""):
                    continue
                cell.value = None
                self.mark(cell)
                n += 1
        return f"「{ws.title}」{_range_said(c1, r1, c2, r2)} 清空了 {n} 格"


# ================================================================ 小帮手

def _int(value, what: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise StepError(f"{what}要写成整数。") from exc


def _num(value, what: str) -> float:
    from bll.numfmt import parse_num

    n = parse_num(value)
    if n is None or n <= 0 or n > 500:
        raise StepError(f"{what}要写成 0 到 500 之间的数。")
    return n


def plain_num(n: float) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(n, 2)


def _argb(color) -> str:
    m = _HEX.match(str(color or "").strip())
    if not m:
        raise StepError(f"颜色「{color}」要写成 #FF0000 这样的六位色值。")
    return "FF" + m.group(1).upper()                          # 铁律 8：色值 8 位


def _blocks(nums: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for n in sorted(set(nums)):
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def _span_said(nums: list[int], unit: str) -> str:
    parts = [f"{a}" if a == b else f"{a}～{b}" for a, b in _blocks(nums)]
    shown = "、".join(parts[:6]) + ("等" if len(parts) > 6 else "")
    return f"第 {shown} {unit}"


def _range_said(c1: int, r1: int, c2: int, r2: int) -> str:
    a = f"{col_letters(c1)}{r1}"
    b = f"{col_letters(c2)}{r2}"
    return a if a == b else f"{a}:{b}"


def _matches(value, rule: str, want) -> bool:
    from bll.numfmt import parse_num

    empty = value is None or (isinstance(value, str) and not value.strip())
    if rule == "empty":
        return empty
    if rule == "not_empty":
        return not empty
    text = "" if value is None else str(value).strip()
    want_text = "" if want is None else str(want).strip()
    if rule in ("contains", "not_contains"):
        hit = want_text in text
        return hit if rule == "contains" else not hit
    a, b = parse_num(value), parse_num(want)
    if rule in ("eq", "ne"):
        same = (a == b) if (a is not None and b is not None) else (text == want_text)
        return same if rule == "eq" else not same
    if a is None or b is None:
        return False
    return {"gt": a > b, "ge": a >= b, "lt": a < b, "le": a <= b}[rule]


def _replace_text(text: str, find: str, new: str, *, whole: bool, case: bool) -> str:
    if whole:
        same = text.strip() == find.strip() if case else text.strip().lower() == find.strip().lower()
        return new if same else text
    if case:
        return text.replace(find, new)
    return re.sub(re.escape(find), lambda _m: new, text, flags=re.IGNORECASE)


def _ref_sheet(value: str, own: str) -> str:
    m = _REF.match(value)
    if not m:
        return ""
    sheet = m.group("sheet")
    if not sheet:
        return own
    return sheet[1:-1].replace("''", "'") if sheet.startswith("'") else sheet


def _check_title(name: str, wb) -> None:
    if len(name) > 31 or re.search(r"[\\/*?:\[\]]", name):
        raise StepError(f"工作表名「{name}」不行（最多 31 个字，不能有 \\ / * ? : [ ]）。")
    if name in wb.sheetnames:
        raise StepError(f"已经有叫「{name}」的工作表了。")


# ================================================================ 这一步要做什么（工具条逐件那几行）

def describe(op) -> str:
    """一步要做什么，照参数说（还没做；工具条与确认卡逐件那几行，同 `process` 认的同一套参数）。认不出也说得出一句。"""
    if not isinstance(op, dict):
        return "（这一步写错了）"
    name = str(op.get("op") or "").strip()
    zh = OP_ZH.get(name, name or "（没写做什么）")
    sheet = str(op.get("sheet") or "").strip()
    at = f"「{sheet}」" if sheet else ""
    g = lambda k: str(op.get(k) if op.get(k) is not None else "").strip()       # noqa: E731
    if name == "set":
        cells = [c for c in (op.get("cells") or []) if isinstance(c, dict)] if isinstance(op.get("cells"), list) else []
        shown = "、".join(f"{c.get('cell')} 改成「{c.get('value')}」" for c in cells[:3])
        return f"{zh}：{at}{shown}{f' 等 {len(cells)} 格' if len(cells) > 3 else ''}"
    if name == "calc":
        if g("cell"):
            return f"{zh}：{at}{g('cell')} = {g('expr')}" + (f"，留 {g('digits')} 位小数" if g("digits") else "")
        tail = "，写成公式" if op.get("as_formula") else (f"，留 {g('digits')} 位小数" if g("digits") else "")
        return f"{zh}：{at}{g('column')} 列 = {g('expr')}（第 {g('rows')} 行）{tail}"
    if name == "insert_rows":
        return f"{zh}：{at}第 {g('at')} 行前插 {g('count') or '1'} 行"
    if name == "delete_rows":
        return f"{zh}：{at}第 {g('rows')} 行"
    if name == "delete_rows_where":
        rule = RULE_ZH.get(g("rule"), g("rule"))
        val = f"「{g('value')}」" if g("value") else ""
        return f"{zh}：{at}{g('column')} 列{rule}{val}的行" + (f"（第 {g('rows')} 行里）" if g("rows") else "")
    if name == "insert_cols":
        return f"{zh}：{at}{g('at')} 列前插 {g('count') or '1'} 列"
    if name == "delete_cols":
        return f"{zh}：{at}{g('cols')} 列"
    if name == "sort":
        by = op.get("by")
        by = by if isinstance(by, list) else [by]
        keys = []
        for k in by:
            if isinstance(k, dict):
                keys.append(f"{k.get('column')} 列{'从大到小' if k.get('desc') else '从小到大'}")
            elif k:
                keys.append(f"{k} 列从小到大")
        return f"{zh}：{at}第 {g('rows')} 行按 {'、'.join(keys) or '（没给哪一列）'}"
    if name == "replace":
        return f"{zh}：{at or '每张表'}「{g('find')}」换成「{g('replace')}」"
    if name == "style":
        return f"{zh}：{at}{g('range')}"
    if name in ("merge", "unmerge", "clear"):
        return f"{zh}：{at}{g('range')}"
    if name == "col_width":
        return f"{zh}：{at}{g('cols')} 列宽 {g('width')}"
    if name == "row_height":
        return f"{zh}：{at}第 {g('rows')} 行高 {g('height')}"
    if name == "add_sheet":
        return f"{zh}：「{g('name')}」" + (f"（照「{g('copy_of')}」复制）" if g("copy_of") else "")
    if name == "delete_sheet":
        return f"{zh}：「{g('name') or sheet}」"
    if name == "rename_sheet":
        return f"{zh}：「{g('name') or sheet}」改成「{g('new_name')}」"
    if name == "freeze":
        return f"{zh}：{at}{g('cell') or '取消冻结'}"
    if name == "copy_range":
        to = f"「{g('to_sheet')}」" if g("to_sheet") else at
        return f"{zh}：{at}{g('range')} 到 {to}{g('to')}"
    return zh


# ================================================================ 入口

def process(src: str | Path, ops, out_path: str | Path, *, sheet: str = "") -> Outcome:
    """照 `ops` 一步步加工 `src`，另存成 `out_path`（.xlsx）。原件不动；一步不成整份不出。"""
    if not isinstance(ops, list) or not ops:
        return Outcome(False, "没给要做哪几步。")
    if len(ops) > MAX_OPS:
        return Outcome(False, f"一次最多 {MAX_OPS} 步，这次给了 {len(ops)} 步。")
    out = Path(str(out_path))
    from bll.config import data_path

    try:
        root = data_path("cache", "docedit")
        root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="xl_", dir=str(root)))
    except OSError:
        work = Path(tempfile.mkdtemp(prefix="docedit_xl_"))
    try:
        try:
            wb, cached, notes = open_book(src, work)
        except StepError as exc:
            return Outcome(False, str(exc))
        except OSError as exc:
            return Outcome(False, f"这份表读不了（{errtext.said(exc)}）。")
        editor = _Editor(wb, cached, sheet)
        if editor.default_sheet and editor.default_sheet not in wb.sheetnames:
            return Outcome(False, f"没有叫「{editor.default_sheet}」的工作表，有的是：{'、'.join(wb.sheetnames)}。")
        steps: list[str] = []
        for i, op in enumerate(ops, 1):
            name = str(op.get("op") or "").strip() if isinstance(op, dict) else ""
            handler = getattr(editor, f"op_{name}", None) if name in OP_ZH else None
            if handler is None:
                return Outcome(False, f"第 {i} 步「{name or '（没写做什么）'}」不认得，一步都没做，没出文件。", steps=steps)
            try:
                steps.append(handler(op))
            except StepError as exc:
                return Outcome(False, f"第 {i} 步（{OP_ZH[name]}）：{exc} 一步都没做，没出文件。", steps=steps)
            except Exception as exc:  # noqa: BLE001 - 出了意外：照人话说，细节进日志
                _log(f"第 {i} 步 {name} 出错: {exc!r}")
                return Outcome(False, f"第 {i} 步（{OP_ZH[name]}）没做成（{errtext.said(exc)}），一步都没做，没出文件。",
                               steps=steps)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            wb.save(str(out))
        except Exception as exc:  # noqa: BLE001
            _log(f"存盘出错 {out}: {exc!r}")
            _unlink(out)
            return Outcome(False, f"加工完了但存不下来（{errtext.said(exc)}），没出文件。", steps=steps)
        finally:
            wb.close()
        ok, why = _verify(out)
        if not ok:
            _unlink(out)
            return Outcome(False, f"加工出来的那份打不开（{why}），没出文件。", steps=steps)
        return Outcome(True, "；".join(steps) + "。", steps=steps, path=str(out), notes=notes)
    finally:
        from bll.tempdirs import remove_tree

        remove_tree(str(work))


def _verify(path: Path) -> tuple[bool, str]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(str(path), data_only=False)
        wb.close()
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, errtext.said(exc)


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _log(msg: str) -> None:
    """细节只进运行记录（stderr 由 `bll/runlog.install` 接到 运行记录.log，铁律 6）。"""
    import sys

    print(f"[docedit.excel] {msg}", file=sys.stderr, flush=True)
