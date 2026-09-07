"""Excel 文件的读与改（openpyxl）。界面与 AI 工具共用，口径只有一份。

四条口径：

1. **保存前恒备份**：写回之前把原件复制成 `原名.时间戳.bak`（同目录），
   绝不静默覆盖——AI 改错了、人点错了，都还有原件可回。
2. **老 .xls 只读**：xlrd 只会读；要改就提示「另存为 xlsx 再改」，不硬转
   （硬转丢样式，用户还以为是改坏了）。
3. **.xlsm 拒收**：openpyxl 写回会把 VBA 宏丢掉，宁可不接。
4. 全部返回 (结果, 中文说明)，失败不 raise（铁律 6）；单元格地址用
   Excel 习惯（"D5"），行列号从 1 起。

公式口径：读时 `data_only=False` 保公式原文（"=A1*B2" 原样给出，**不算值**
——算值要打开过 Excel 存过缓存才有，没有就是没有，不编）。写值就是写字面量，
写 "=..." 开头的就是写公式。
"""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

#: 一次批量改格的上限（AI 工具用；防一句话铺满整张表）
MAX_CELLS_PER_WRITE = 20

_CELL_RE = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})$")


def inspect_book(path: str | Path) -> tuple[dict | None, str]:
    """看一份 Excel 能不能编辑。返回 (信息, 中文说明)；不能打开时信息为 None。

    信息：{"path", "editable": bool, "sheets": [名字…], "why_readonly": str}
    """
    p = Path(str(path or "").strip())
    if not str(p).strip():
        return None, "没有给出文件路径。"
    if not p.is_file():
        return None, f"找不到文件:{p}"
    suffix = p.suffix.lower()

    if suffix == ".xlsm":
        return None, ("这是带宏的工作簿（.xlsm），本应用改不了——openpyxl 写回"
                      "会把宏丢掉。请在 Excel 里把要改的表另存为 .xlsx 再来。")
    if suffix == ".xls":
        try:
            import xlrd

            book = xlrd.open_workbook(str(p))
            sheets = book.sheet_names()
        except Exception:  # noqa: BLE001
            return None, "这份 .xls 读不出来，可能已损坏。"
        return ({"path": str(p), "editable": False, "sheets": sheets,
                 "why_readonly": "老格式（.xls）只能看。要改的话先在 Excel/WPS 里"
                                 "另存为 .xlsx，再用这里打开。"}, "")
    if suffix != ".xlsx":
        return None, f"{suffix} 不是 Excel 文件（只认 .xlsx 与 .xls）。"

    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p), read_only=True)
        sheets = list(wb.sheetnames)
        wb.close()
    except Exception:  # noqa: BLE001
        return None, "这份 .xlsx 打不开，可能已损坏或被加密。"
    return {"path": str(p), "editable": True, "sheets": sheets,
            "why_readonly": ""}, ""


def read_sheet(path: str | Path, sheet: str = "", *,
               max_rows: int = 500, max_cols: int = 50) -> tuple[dict | None, str]:
    """读一张表。返回 ({"sheet", "rows": [[…]], "truncated": str}, 说明)。

    截断**如实报**：超出上限只给前面这些并写清共多少（铁律 3）。
    """
    info, said = inspect_book(path)
    if info is None:
        return None, said
    sheet = (sheet or "").strip() or info["sheets"][0]
    if sheet not in info["sheets"]:
        return None, (f"这份文件里没有叫「{sheet}」的工作表，"
                      f"有的是:{'、'.join(info['sheets'])}")

    p = Path(str(path))
    rows: list[list] = []
    total_rows = total_cols = 0
    # 格式（2026-09-07 用户「app 内的 excel 不能如桌面端显示色彩和格式」）：底色 / 字色 / 粗斜体 / 字号 /
    # 对齐 / 合并格 / 列宽 / 行高。拿不到具体值（主题色、自动色）就不给，界面用缺省，不猜。
    styles: dict[tuple[int, int], dict] = {}
    merges: list[tuple[int, int, int, int]] = []          # (行0, 列0, 跨行数, 跨列数)，0 起算
    col_widths: dict[int, float] = {}                     # 列 → Excel 字符宽
    row_heights: dict[int, float] = {}                    # 行 → 磅
    if p.suffix.lower() == ".xls":
        import xlrd

        try:
            book = xlrd.open_workbook(str(p), formatting_info=True)
            has_fmt = True
        except Exception:  # noqa: BLE001 - 个别老版本 BIFF 不带格式记录：退回只读值
            book = xlrd.open_workbook(str(p))
            has_fmt = False
        ws = book.sheet_by_name(sheet)
        total_rows, total_cols = ws.nrows, ws.ncols
        shown_r, shown_c = min(ws.nrows, max_rows), min(ws.ncols, max_cols)
        for r in range(shown_r):
            rows.append([ws.cell_value(r, c) for c in range(shown_c)])
        if has_fmt:
            styles, merges, col_widths, row_heights = _xls_styles(book, ws, shown_r, shown_c)
    else:
        from openpyxl import load_workbook

        # 不用 read_only：只读模式拿不到合并格与列宽（值仍按 data_only=False 保公式原文）
        wb = load_workbook(str(p), read_only=False, data_only=False)
        try:
            ws = wb[sheet]
            total_rows = int(ws.max_row or 0)
            total_cols = int(ws.max_column or 0)
            shown_r, shown_c = min(total_rows, max_rows), min(total_cols, max_cols)
            if shown_r and shown_c:
                for r_i, row in enumerate(ws.iter_rows(max_row=shown_r, max_col=shown_c)):
                    rows.append(["" if cell.value is None else cell.value for cell in row])
                    for c_i, cell in enumerate(row):
                        st = _xlsx_cell_style(cell)
                        if st:
                            styles[(r_i, c_i)] = st
                    if r_i + 1 >= max_rows:
                        break
                merges, col_widths, row_heights = _xlsx_layout(ws, shown_r, shown_c)
        finally:
            wb.close()

    truncated = ""
    if total_rows > max_rows or total_cols > max_cols:
        truncated = (f"这张表共 {total_rows} 行 {total_cols} 列，"
                     f"只显示前 {min(total_rows, max_rows)} 行"
                     f" {min(total_cols, max_cols)} 列。")
    return {"sheet": sheet, "rows": rows, "truncated": truncated,
            "editable": info["editable"],
            "why_readonly": info["why_readonly"],
            "styles": styles, "merges": merges,
            "col_widths": col_widths, "row_heights": row_heights}, ""


# ---------------------------------------------------------------- 格式提取（只读；拿不到就不给）

_XLS_HALIGN = {1: "left", 2: "center", 3: "right"}
_XLSX_DEFAULT_SZ = 11          # openpyxl / Excel 的缺省字号（磅）


def _xls_colour(book, idx) -> str:
    """xlrd 颜色索引 → '#RRGGBB'；自动色 / 系统色（0x7FFF、64、65）返回空串。"""
    if idx is None or idx in (0x7FFF, 64, 65):
        return ""
    try:
        rgb = book.colour_map.get(idx)
    except Exception:  # noqa: BLE001
        return ""
    if not rgb:
        return ""
    return "#%02X%02X%02X" % tuple(rgb)


def _xls_styles(book, ws, n_rows: int, n_cols: int):
    styles: dict[tuple[int, int], dict] = {}
    merges: list[tuple[int, int, int, int]] = []
    widths: dict[int, float] = {}
    heights: dict[int, float] = {}
    try:
        default_height = int(book.font_list[0].height or 0)     # .xls 的缺省字体（缇）
    except Exception:  # noqa: BLE001
        default_height = 0
    for r in range(n_rows):
        for c in range(n_cols):
            try:
                xf = book.xf_list[ws.cell_xf_index(r, c)]
            except Exception:  # noqa: BLE001
                continue
            st: dict = {}
            bg = getattr(xf, "background", None)
            if bg is not None and getattr(bg, "fill_pattern", 0) == 1:
                col = _xls_colour(book, bg.pattern_colour_index)
                if col:
                    st["bg"] = col
            try:
                font = book.font_list[xf.font_index]
                if font.bold:
                    st["bold"] = True
                if font.italic:
                    st["italic"] = True
                col = _xls_colour(book, font.colour_index)
                if col and col != "#000000":
                    st["fg"] = col
                if font.height and int(font.height) != default_height:
                    st["size"] = max(6, round(font.height / 20))       # 缇 → 磅，只记偏离缺省的
            except Exception:  # noqa: BLE001
                pass
            ha = _XLS_HALIGN.get(getattr(getattr(xf, "alignment", None), "hor_align", 0))
            if ha:
                st["align"] = ha
            if st:
                styles[(r, c)] = st
    for r1, r2, c1, c2 in getattr(ws, "merged_cells", []) or []:
        if r1 < n_rows and c1 < n_cols:
            merges.append((r1, c1, min(r2, n_rows) - r1, min(c2, n_cols) - c1))
    for c, info in (getattr(ws, "colinfo_map", {}) or {}).items():
        if c < n_cols and getattr(info, "width", 0):
            widths[c] = info.width / 256.0
    for r, info in (getattr(ws, "rowinfo_map", {}) or {}).items():
        if r < n_rows and getattr(info, "height", 0):
            heights[r] = info.height / 20.0
    return styles, merges, widths, heights


def _argb_to_hex(color) -> str:
    """openpyxl Color → '#RRGGBB'；主题色 / 自动色拿不到具体值就返回空串（不猜）。"""
    if color is None:
        return ""
    try:
        if color.type == "rgb" and isinstance(color.rgb, str) and len(color.rgb) in (6, 8):
            return "#" + color.rgb[-6:].upper()
        if color.type == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX

            idx = int(color.indexed)
            if 0 <= idx < min(len(COLOR_INDEX), 64):
                return "#" + str(COLOR_INDEX[idx])[-6:].upper()
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _xlsx_cell_style(cell) -> dict:
    st: dict = {}
    try:
        fill = cell.fill
        if fill is not None and fill.fill_type == "solid":
            col = _argb_to_hex(fill.fgColor)
            if col and col != "#000000":
                st["bg"] = col
        font = cell.font
        if font is not None:
            if font.b:
                st["bold"] = True
            if font.i:
                st["italic"] = True
            col = _argb_to_hex(font.color)
            if col and col != "#000000":
                st["fg"] = col
            # 字号只在偏离工作簿缺省时才算「有格式」（缺省 11 磅每个格子都带着，不是格式）
            if font.sz and round(float(font.sz)) != _XLSX_DEFAULT_SZ:
                st["size"] = max(6, round(float(font.sz)))
        al = cell.alignment
        if al is not None:
            if al.horizontal in ("left", "center", "right"):
                st["align"] = al.horizontal
            if al.wrap_text:
                st["wrap"] = True
    except Exception:  # noqa: BLE001
        return st
    return st


def _xlsx_layout(ws, n_rows: int, n_cols: int):
    merges: list[tuple[int, int, int, int]] = []
    widths: dict[int, float] = {}
    heights: dict[int, float] = {}
    try:
        for rng in ws.merged_cells.ranges:
            r0, c0 = rng.min_row - 1, rng.min_col - 1
            if r0 < n_rows and c0 < n_cols:
                merges.append((r0, c0, min(rng.max_row, n_rows) - r0, min(rng.max_col, n_cols) - c0))
    except Exception:  # noqa: BLE001
        pass
    try:
        from openpyxl.utils import column_index_from_string

        for letter, dim in ws.column_dimensions.items():
            if dim.width:
                c = column_index_from_string(letter) - 1
                if c < n_cols:
                    widths[c] = float(dim.width)
    except Exception:  # noqa: BLE001
        pass
    try:
        for r, dim in ws.row_dimensions.items():
            if dim.height and r - 1 < n_rows:
                heights[r - 1] = float(dim.height)
    except Exception:  # noqa: BLE001
        pass
    return merges, widths, heights


def parse_cell(addr: str) -> tuple[int, int] | None:
    """"D5" → (行 5, 列 4)。认不出返回 None。"""
    m = _CELL_RE.match(str(addr or "").strip())
    if not m:
        return None
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return int(m.group(2)), col


def backup_path_of(path: str | Path) -> Path:
    p = Path(str(path))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return p.with_name(f"{p.stem}.{stamp}.bak{p.suffix}")


def set_cells(path: str | Path, sheet: str,
              cells: list[dict]) -> tuple[bool, str]:
    """批量改格并保存。cells = [{"cell": "D5", "value": …}, …]。

    **先备份后写**；任何一格地址/表名不对就整批不动（要么全改要么全不改，
    不留半截）。返回 (成败, 中文说明——含备份文件名)。
    """
    info, said = inspect_book(path)
    if info is None:
        return False, said
    if not info["editable"]:
        return False, info["why_readonly"]
    sheet = (sheet or "").strip() or info["sheets"][0]
    if sheet not in info["sheets"]:
        return False, (f"没有叫「{sheet}」的工作表，"
                       f"有的是:{'、'.join(info['sheets'])}")
    if not isinstance(cells, list) or not cells:
        return False, "没有给出要改的单元格。"
    if len(cells) > MAX_CELLS_PER_WRITE:
        return False, (f"一次最多改 {MAX_CELLS_PER_WRITE} 格（这次给了 {len(cells)} 格）。"
                       "拆成几批来，每批都会弹确认。")

    parsed: list[tuple[int, int, object]] = []
    for c in cells:
        if not isinstance(c, dict):
            return False, "cells 里有一项不是对象。"
        pos = parse_cell(str(c.get("cell") or ""))
        if pos is None:
            return False, f"「{c.get('cell')}」不是有效的单元格地址（要像 D5 这样写）。"
        parsed.append((pos[0], pos[1], c.get("value")))

    p = Path(str(path))
    backup = backup_path_of(p)
    try:
        shutil.copy2(p, backup)
    except OSError as exc:
        return False, f"备份不了原件（{exc}），为安全起见没有动它。"

    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p), data_only=False)
        ws = wb[sheet]
        for row, col, value in parsed:
            ws.cell(row=row, column=col, value=value)
        wb.save(str(p))
        wb.close()
    except Exception as exc:  # noqa: BLE001 - 写坏了如实报，备份还在
        return False, (f"写入失败（{exc}）。原件的备份在 {backup.name}，"
                       "文件可能处于半截状态，请用备份恢复。")
    return True, (f"已改 {len(parsed)} 格并保存。改动前的原件备份为 {backup.name}"
                  "（与文件同目录）。")


# ---------------------------------------------------------------- 假 xls（网页表格）转换
#
# 不少 ERP 的「导出 Excel」其实是 HTML 表格改名成 .xls（registry.detect_format 判成 xls_html）。
# 老路子只会拒收、让用户去 Excel 另存;2026-09-07 用户「要有 xls 转 xlsx / 无法识别 xls」——
# 这里用标准库 html.parser 把表读出来、openpyxl 写成真 .xlsx，零新依赖。真正的 OLE2 老 .xls
# 仍走下面 xlrd 那条路，两者由 detect_format 分流。


def _decode_html(data: bytes) -> str:
    """按声明的 charset 解码;ERP 导出常是 gb2312/gbk，兜底 gb18030（铁律 7 中文编码坑）。"""
    m = re.search(rb'charset=["\']?\s*([\w-]+)', data[:4096], re.I)
    if m:
        try:
            return data.decode(m.group(1).decode("ascii", "ignore"), "replace")
        except (LookupError, UnicodeDecodeError):
            pass
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("gb18030", "replace")


def _num_or_text(s: str):
    """纯数字转数值,但**前导零的（像编号 007）保持文本**,不改内容（铁律 3）。"""
    t = s.replace(",", "").strip()
    if not re.fullmatch(r"-?\d+(\.\d+)?", t) or re.match(r"-?0\d", t):
        return s
    f = float(t)
    return int(f) if f.is_integer() else f


class _HtmlTables(HTMLParser):
    """把 HTML 里的 <table> 抽成 [表][行][格文本];colspan 按补空格处理,<br> 记为换行。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._rows: list | None = None
        self._row: list | None = None
        self._cell: list | None = None
        self._colspan = 1

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "table":
            self._rows = []
        elif t == "tr" and self._rows is not None:
            self._row = []
        elif t in ("td", "th") and self._row is not None:
            self._cell = []
            span = dict(attrs).get("colspan")
            self._colspan = int(span) if span and span.isdigit() else 1
        elif t == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            for _ in range(self._colspan - 1):
                self._row.append("")
            self._cell = None
        elif t == "tr" and self._row is not None:
            self._rows.append(self._row)
            self._row = None
        elif t == "table" and self._rows is not None:
            if any(self._rows):
                self.tables.append(self._rows)
            self._rows = None


def _html_xls_to_xlsx(p: Path, out_dir) -> tuple[Path | None, str]:
    """网页表格式的假 xls → 真 xlsx。返回 (路径, 中文说明);读不出表返回 (None, 说明)。"""
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        return None, f"缺少转换需要的库（{exc}）。"
    try:
        text = _decode_html(p.read_bytes())
    except OSError as exc:
        return None, f"读不了这份文件（{exc}）。"
    parser = _HtmlTables()
    parser.feed(text)
    if not parser.tables:
        return None, f"{p.name} 里没找到表格,转不了（可能不是网页表格式的 xls）。"
    wb = Workbook()
    wb.remove(wb.active)
    multi = len(parser.tables) > 1
    for i, rows in enumerate(parser.tables, 1):
        ws = wb.create_sheet(f"Sheet{i}" if multi else "Sheet1")
        for r, row in enumerate(rows, 1):
            for c, val in enumerate(row, 1):
                if val:
                    ws.cell(row=r, column=c, value=_num_or_text(val))
    if out_dir is None:
        from bll.exports import export_root

        out_dir = export_root()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = out_dir / f"{p.stem}_{stamp}.xlsx"
    try:
        wb.save(str(out))
    except OSError as exc:
        return None, f"副本写不出去（{exc}）。"
    n = sum(len(t) for t in parser.tables)
    note = f"{len(parser.tables)} 张表共 {n} 行" if multi else f"{n} 行"
    return out, (f"已把网页表格式的 {p.name} 转成真 Excel 副本 {out.name}（在 {out_dir},{note}）。"
                 "数字和文字都在（编号类的前导零保留）;原件没有动。")


def convert_xls_to_xlsx(path: str | Path, out_dir: str | Path | None = None,
                        ) -> tuple[Path | None, str]:
    """把老 .xls 转成可编辑的 .xlsx **副本**（2026-09-04 用户第 7 条：Excel 要能编辑）。

    保值、保合并格、保列宽；字体 / 边框 / 底色这些样式**不保**，返回文案里会说明。
    副本落在 out_dir（缺省 = 数据盘 exports 目录）——客户目录只读，不往里写。
    原件一个字节不动。
    """
    p = Path(str(path or "").strip())
    if not p.is_file():
        return None, f"找不到文件:{p}"
    from bll.parsers.registry import detect_format

    if detect_format(p) == "xls_html":
        # 网页伪装的假 xls（很多 ERP「导出 Excel」是 HTML 表格改名 .xls）：解表另存真 xlsx
        return _html_xls_to_xlsx(p, out_dir)
    if p.suffix.lower() != ".xls":
        return None, f"{p.name} 不是老格式 .xls，不需要转换。"
    try:
        import xlrd
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        return None, f"缺少转换需要的库（{exc}）。"
    try:
        book = xlrd.open_workbook(str(p), formatting_info=True)
    except Exception:  # noqa: BLE001
        try:
            book = xlrd.open_workbook(str(p))
        except Exception:  # noqa: BLE001
            return None, "这份 .xls 读不出来，可能已损坏或是网页伪装的假 xls。"

    wb = Workbook()
    wb.remove(wb.active)
    for sh in book.sheets():
        ws = wb.create_sheet(sh.name[:31] or "Sheet")
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                ctype = sh.cell_type(r, c)
                if ctype == xlrd.XL_CELL_EMPTY or ctype == xlrd.XL_CELL_BLANK:
                    continue
                value = sh.cell_value(r, c)
                if ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    except Exception:  # noqa: BLE001
                        pass
                elif ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                ws.cell(row=r + 1, column=c + 1, value=value)
        for r1, r2, c1, c2 in getattr(sh, "merged_cells", []) or []:
            if (r2 - r1, c2 - c1) != (1, 1):
                ws.merge_cells(start_row=r1 + 1, start_column=c1 + 1,
                               end_row=r2, end_column=c2)
        for c, info in (getattr(sh, "colinfo_map", None) or {}).items():
            if c < 256 and info.width:
                ws.column_dimensions[get_column_letter(c + 1)].width = round(info.width / 256, 2)

    if out_dir is None:
        from bll.exports import export_root

        out_dir = export_root()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = out_dir / f"{p.stem}_{stamp}.xlsx"
    try:
        wb.save(str(out))
    except OSError as exc:
        return None, f"副本写不出去（{exc}）。"
    return out, (f"已把 {p.name} 转成可编辑副本 {out.name}（在 {out_dir}）。"
                 "数字和文字都在，合并格与列宽保留了；字体、边框、底色没有带过来。"
                 "原件没有动。")
