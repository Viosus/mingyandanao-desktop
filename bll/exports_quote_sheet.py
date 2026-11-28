"""《报价单》渲染：Word（`templates/报价单.docx`）与 Excel（`templates/报价单.xlsx`）两种，同一份数（2026-11-28）。

取数在 `bll/formats/quote_sheet.py`（一种产品一行、单价从哪来、「注」那一句怎么拼）；这里只把一份 `Made` 渲成文件，
**不碰数据库、不登记档案**（登记在 `any_export._render_quote`）。两份模板由 `tools/make_quote_templates.py` 生成，
数据盘 `templates/` 下放同名文件优先（各家厂想换自己的样子换模板就行，占位格照留）：

- 本厂那几格 `{{company_*}}` 由 `bll/company.py` 按本厂资料填（缺了空着、结果里说一句）；
- 抬头 / 落款 `{{customer}}` `{{terms}}` `{{valid_days}}` `{{salesman}}` `{{salesman_tel}}` `{{quote_date}}`；
- 表体那一行写着 `{{row.name}}` / `{{row.size}}` / `{{row.area}}` / `{{row.unit_price}}` / `{{row.remark}}`，
  **照它一行一行复制**（Word 复制那一行的 `w:tr`；Excel 在那一行下面插行、下面几行与合并区跟着往下挪）；
- Word 页眉里的 logo 是 `company_logo` 那张占位图，按本厂资料换上或拿掉。

带价单据：没有看价权限抛 PermissionError（`exports_contract.require_price_permission`，同一道闸）。
空着的格子空着，一个数不补（铁律 3）；单价、面积写成两位小数。
"""

from __future__ import annotations

import copy
import math
import re
from pathlib import Path

from bll import company
from bll.exports_contract import find_template, require_price_permission

TEMPLATE_DOCX = "报价单.docx"
TEMPLATE_XLSX = "报价单.xlsx"
TITLE = "报价单"
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_ROW_PREFIX = "row."
#: 正文里空着的那几格印一段空白（看得出那儿该填东西）；别的空着就是空串
_BLANK = "　　"
_BLANK_KEYS = ("valid_days",)
#: 抬头那几格空着时结果里怎么叫
_HEAD_ZH = {"customer": "客户", "salesman": "联系人", "salesman_tel": "联系电话", "valid_days": "有效期"}


def _money(value) -> str:
    return "" if value is None else f"{float(value):.2f}"


def row_cells(row) -> dict:
    """一行报价 → 表体那一行几格的字（Word 用；Excel 写数，见 `_write_xlsx_row`）。"""
    from bll.numfmt import fmt_num

    return {"name": row.name, "size": row.size, "area": fmt_num(row.area, 2) if row.area is not None else "",
            "unit_price": _money(row.unit_price), "remark": row.remark}


def head_mapping(values: dict) -> dict:
    out = {}
    for key, value in (values or {}).items():
        text = str(value or "").strip()
        out[key] = text or (_BLANK if key in _BLANK_KEYS else "")
    return out


def _missing_head(values: dict) -> list[str]:
    return [zh for key, zh in _HEAD_ZH.items() if not str((values or {}).get(key) or "").strip()]


def default_path(values: dict, fmt: str, *, project: str = "") -> Path:
    """缺省的产物名：照缺省起名的样子写成「年月日 + 客户 + 项目 + 报价单」（`naming.DEFAULT_PATTERN`），撞名接「_2」。"""
    from bll import naming
    from bll.exports import export_root, fresh_path

    stem = naming.render(naming.DEFAULT_PATTERN, customer=values.get("customer") or "", project=project,
                         kind=TITLE) or TITLE
    return fresh_path(Path(export_root()) / f"{stem}.{fmt}")


def render_quote(made, *, fmt: str = "xlsx", out_path: str | Path | None = None,
                 project: str = "") -> tuple[Path, list[str], str]:
    """把一份报价单的数（`quote_sheet.Made`）渲成 `fmt`（"docx" / "xlsx"）。返回 (文件路径, 缺项中文列表, 说明)。"""
    require_price_permission()
    fmt = "docx" if fmt == "docx" else "xlsx"
    template = find_template(TEMPLATE_DOCX if fmt == "docx" else TEMPLATE_XLSX)
    if template is None:
        name = TEMPLATE_DOCX if fmt == "docx" else TEMPLATE_XLSX
        raise ValueError(f"找不到报价单模板「{name}」：仓库 templates/ 或数据盘 templates/ 里都没有。")
    values = dict(getattr(made, "values", {}) or {})
    rows = list(getattr(made, "rows", []) or [])
    out = Path(out_path) if out_path else default_path(values, fmt, project=project)
    out.parent.mkdir(parents=True, exist_ok=True)
    filled = company.Filled()
    if fmt == "docx":
        _render_docx(template, rows, values, out, filled)
    else:
        _render_xlsx(template, rows, values, out, filled)
    missing = _missing_head(values)
    bits = [n.strip().rstrip("。") for n in (str(getattr(made, "note", "") or ""), filled.note()) if n.strip()]
    if missing:
        bits.append("、".join(missing) + "空着")
    return out, missing, "，".join(bits)


# ---------------------------------------------------------------- Word

def _fill_runs(paragraph, mapping: dict, prof: dict, filled) -> None:
    """一段里的占位格换成值：本厂那几格交给 `company.fill_text`，别的照 `mapping`。占位格整个落在一个 run 里时逐 run 换
    （字体照原样）；被拆在几个 run 里时整段并进第一个 run 再换。认不出的占位格换成空串。"""
    text = paragraph.text
    if "{{" not in text:
        return

    def sub(s: str) -> str:
        s = company.fill_text(s, prof, filled)
        return _PLACEHOLDER_RE.sub(lambda m: str(mapping.get(m.group(1), "")), s)

    runs = list(paragraph.runs)
    whole = sum(len(_PLACEHOLDER_RE.findall(r.text)) for r in runs)
    if whole == len(_PLACEHOLDER_RE.findall(text)):
        for r in runs:
            if "{{" in r.text:
                r.text = sub(r.text)
        return
    if runs:
        runs[0].text = sub(text)
        for r in runs[1:]:
            r.text = ""


def _paragraphs(doc):
    """正文、表格（不含表体那一行，另填）、每一节页眉页脚里的每一段。"""
    for p in doc.paragraphs:
        yield p
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p
    seen = set()
    for section in doc.sections:
        for story in (section.header, section.footer, section.first_page_header, section.first_page_footer,
                      section.even_page_header, section.even_page_footer):
            try:
                if story.is_linked_to_previous or id(story.part) in seen:
                    continue
                seen.add(id(story.part))
            except Exception:  # noqa: BLE001 - 这一节没有这一种
                continue
            for p in story.paragraphs:
                yield p
            for table in story.tables:
                for row in table.rows:
                    for cell in row.cells:
                        yield from cell.paragraphs


def _row_template(doc):
    """表体那一行（写着 `{{row.…}}` 的那一行）：(表, 那一行)；模板里没有回 (None, None)。"""
    for table in doc.tables:
        for row in table.rows:
            if any(_ROW_PREFIX in c.text and "{{" in c.text for c in row.cells):
                return table, row
    return None, None


def _render_docx(template: Path, rows: list, values: dict, out: Path, filled) -> None:
    try:
        from docx import Document
    except ImportError as exc:
        raise ValueError("这台机器缺少 python-docx，出不了 Word 报价单。") from exc
    from bll import company_logo

    doc = Document(str(template))
    prof = company.ensure_profile()
    table, tpl = _row_template(doc)
    if table is not None:
        tr = tpl._tr
        for row in rows or [None]:
            new = copy.deepcopy(tr)
            tr.addprevious(new)
            mapping = {f"{_ROW_PREFIX}{k}": v for k, v in (row_cells(row) if row is not None else {}).items()}
            from docx.table import _Row

            for cell in _Row(new, table).cells:
                for p in cell.paragraphs:
                    _fill_runs(p, mapping, prof, filled)
        tr.getparent().remove(tr)
    mapping = head_mapping(values)
    for p in list(_paragraphs(doc)):
        _fill_runs(p, mapping, prof, filled)
    company_logo.apply(doc, prof)
    doc.save(str(out))


# ---------------------------------------------------------------- Excel

def _locate_xlsx(ws) -> tuple[int, dict]:
    """表体那一行（写着 `{{row.…}}` 的那一行）与每个键在哪一列。找不到抛 ValueError（中文）。"""
    for r in range(1, ws.max_row + 1):
        cols = {}
        for c in range(1, ws.max_column + 1):
            m = _PLACEHOLDER_RE.fullmatch(str(ws.cell(row=r, column=c).value or "").strip())
            if m and m.group(1).startswith(_ROW_PREFIX):
                cols[m.group(1)[len(_ROW_PREFIX):]] = c
        if cols:
            return r, cols
    raise ValueError("报价单模板里找不到表体那一行（写着 {{row.name}} 的那一行）。")


def _row_height(row, widths: dict, cols: dict, base: float) -> float:
    """这一行要多高：产品名称、尺寸、备注里最长的那一格按列宽估几行（一个汉字约占两个字符宽）。"""
    lines = 1
    for key in ("name", "size", "remark"):
        col = cols.get(key)
        text = str(getattr(row, key, "") or "")
        if not col or not text:
            continue
        width = max(4.0, float(widths.get(col) or 10))
        per = max(1, int(width / 2.1))
        n = sum(max(1, math.ceil(len(part) / per)) for part in text.split("\n"))
        lines = max(lines, n)
    return max(base, 16.0 * lines + 8)


def _render_xlsx(template: Path, rows: list, values: dict, out: Path, filled) -> None:
    try:
        from openpyxl import load_workbook
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了 Excel 报价单。") from exc
    from bll import exports_piece_sheet as sheet

    wb = load_workbook(str(template))
    company.fill_workbook(wb, filled=filled)
    ws = wb.active
    body_row, cols = _locate_xlsx(ws)
    n = max(1, len(rows))
    base_height = ws.row_dimensions[body_row].height or 30.0
    if n > 1:
        below = [rng for rng in list(ws.merged_cells.ranges) if rng.min_row > body_row]
        for rng in below:
            ws.unmerge_cells(str(rng))
        heights = {r: ws.row_dimensions[r].height for r in range(body_row + 1, ws.max_row + 1)}
        ws.insert_rows(body_row + 1, amount=n - 1)
        for r, h in heights.items():
            ws.row_dimensions[r + n - 1].height = h
        for rng in below:
            ws.merge_cells(start_row=rng.min_row + n - 1, start_column=rng.min_col,
                           end_row=rng.max_row + n - 1, end_column=rng.max_col)
        for i in range(1, n):
            for c in range(1, ws.max_column + 1):
                sheet._copy_cell(ws.cell(row=body_row, column=c), ws.cell(row=body_row + i, column=c))  # noqa: SLF001
    widths = {c: ws.column_dimensions[get_column_letter(c)].width for c in range(1, ws.max_column + 1)}
    for i in range(n):
        r = body_row + i
        row = rows[i] if i < len(rows) else None
        for key, c in cols.items():
            cell = ws.cell(row=r, column=c)
            if row is None:
                cell.value = None
            elif key in ("area", "unit_price"):
                value = getattr(row, key, None)
                cell.value = None if value is None else round(float(value), 2)
                cell.number_format = "0.00" if key == "unit_price" else "General"
            else:
                cell.value = str(getattr(row, key, "") or "") or None
        ws.row_dimensions[r].height = _row_height(row, widths, cols, base_height) if row is not None else base_height
    mapping = head_mapping(values)
    for line in ws.iter_rows():
        for cell in line:
            if isinstance(cell.value, str) and "{{" in cell.value:
                text = _PLACEHOLDER_RE.sub(lambda m: str(mapping.get(m.group(1), "")), cell.value)
                cell.value = text if text.strip() else None
    wb.save(str(out))
