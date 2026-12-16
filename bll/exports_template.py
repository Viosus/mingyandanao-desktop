"""出单格式的通用填写器：照一份公司模板（标记过、带占位的 xlsx）填出一张单据（2026-12-03，单据格式自助管理一期）。

原有那几个渲染器（合同、订单、对账单、外协单、报价单）各自写死要模板上有哪些标签、哪几列；公司自己的表长什么样都有，
所以公司的格式不进那几个渲染器，统一由这一份照占位填（占位的写法见 `bll/formats/doc_fields.py` 文件头）：

1. 打开模板 → `company.fill_workbook`（本厂那几格）；
2. 每一张表：表体那一行（`{{row.*}}`，上面可以挂一行组头 `{{group.product}}`）照逐片复制成 N 行、按产品汇总那一张（`{{sum.*}}`）
   照汇总行复制（`bll/xlsx_rows.replace_rows`：合并区、行高、打印区域跟着挪）；
3. 合计（`{{total.*}}`）、打勾格、整格只有一个数的占位照数字写；其余 `{{键}}` 照 `exports_piece_sheet.fill_placeholders` 换
   （空着的格子记下来，合同预览照它标红）。

值从哪来、钱怎么算一律照原渲染器那一份（`bll/formats/doc_values.py`，按这份格式「照哪种单据填」）。**不碰数据库、不登记档案**。
面积金额这一期写算好的数、不写公式。纯 bll、零 Qt。
"""

from __future__ import annotations

import re
from pathlib import Path

from bll import company
from bll import exports_piece_sheet as sheet
from bll.formats import doc_fields as df
from bll.numfmt import fmt_num
from bll.xlsx_rows import replace_rows, snapshot

_PH_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_PRICE_ROLES = ("unit_price", "amount")
_PRICE_KEYS = ("deposit", "balance", "total.amount", "total.amount_upper", "summary")
#: 打勾格写什么
TICK_ON, TICK_OFF = "☑", "□"


def placeholders(ws) -> list:
    """这一张表上每一个占位 [(行, 列, 键)]。"""
    out = []
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and "{{" in cell.value:
                for key in _PH_RE.findall(cell.value):
                    out.append((cell.row, cell.column, key))
    return out


def _rows_with(ws, prefix: str) -> list:
    return sorted({r for r, _c, key in placeholders(ws) if key.startswith(prefix)})


def _shown(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "√" if value else ""
    if isinstance(value, (int, float)):
        return fmt_num(value, 4)
    return str(value)


def _put(cell, template_text: str, values: dict, prefix: str) -> None:
    """一格：模板上那一句里的 `{{前缀.角色}}` 换成值；整格就是一个占位而值是数时照数字写（带那一列的显示格式）。"""
    keys = _PH_RE.findall(template_text)
    whole = _PH_RE.fullmatch(template_text.strip())
    if whole and whole.group(1).startswith(prefix):
        role = whole.group(1)[len(prefix):]
        value = values.get(role)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            sheet._put_number(cell, role, value)  # noqa: SLF001 - 同原渲染器的显示格式
            return
        cell.value = _shown(value) or None
        return
    if not any(k.startswith(prefix) for k in keys):
        return

    def repl(m):
        key = m.group(1)
        return _shown(values.get(key[len(prefix):])) if key.startswith(prefix) else m.group(0)

    cell.value = _PH_RE.sub(repl, template_text) or None


def _drawing_off(no) -> tuple:
    """编号那一格里的图号挪出来：(去掉「/图4」之后的编号, 图号「4」)。没写图号的原样交回 (编号, None)。
    记号的认法只此一处（`glass_no_marks`）；只拿掉图号那一样，别的记号（异形、孔夹…）照留在编号里。"""
    from bll.formats import glass_no_marks as gnm

    text = sheet.text_of(no)
    drawings = [v for cat, v in gnm.split(text)[1] if cat == "drawing"]
    if not drawings:
        return no, None
    number = drawings[0][1:].strip() if drawings[0].startswith("图") else drawings[0]
    return gnm.tidy(text, drop=("drawing",)) or None, number or None


def _body_rows(source: list, has_group: bool, *, drawing_col: bool = False) -> list:
    """表体要摆的行 [(种类, 值)]：种类 group / piece / extra。没有组头那一行时，产品名称写进每一片的「产品名称」那一列。
    `source` 是 `build_body_rows`（逐片）或 `build_summary_rows`（按产品汇总）交回的那几行。
    `drawing_col`：这张表有「图号」那一列——编号后面的「/图4」挪进那一列，不在编号里再写一遍（2026-12-15 中融派尔 ERP 导入表）；
    料单上单独记着的图号优先。"""
    out = []
    config = ""
    orig = None
    seq = 0
    for row in source:
        kind = row.get("kind")
        if kind == "group":
            config = sheet.text_of(row.get("config"))
            orig = row.get("orig", config)
            if has_group:
                out.append(("group", {"product": config, "_orig": orig}))
            continue
        if kind == "extra":
            out.append(("extra", {"glass_no": row.get("glass_no"), "product": row.get("glass_no"),
                                  "unit_price": row.get("price_text") or None, "amount": row.get("amount")}))
            continue
        if kind == "piece":
            seq += 1
            no = row.get("glass_no") or None
            drawing = sheet.text_of(row.get("drawing_no")) or None
            if drawing_col and not row.get("tier"):
                no, mark = _drawing_off(no)
                drawing = drawing or mark
            out.append(("piece", {"seq": seq, "glass_no": no, "product": config,
                                  "width": row.get("width"), "height": row.get("height"), "qty": row.get("qty"),
                                  "area": row.get("area"), "unit_price": row.get("unit_price"),
                                  "amount": row.get("amount"), "drawing_no": drawing,
                                  "remark": sheet.text_of(row.get("remark")) or None,
                                  "_ref": row.get("ref"), "_orig": orig}))
    return out


def _block_cols(*shapes) -> list:
    """表体那一行（或组头）上写着表头字段占位的格子（「{{requirements}}」那一整块）：(起列, 止列)。"""
    out = []
    for shape in shapes:
        if shape is None:
            continue
        spans = {c1: c2 for c1, c2 in shape.merges}
        for c, value, _s in shape.cells:
            keys = _PH_RE.findall(value) if isinstance(value, str) else []
            if keys and not any(k.startswith((df.ROW, df.GROUP, df.SUM)) for k in keys):
                out.append((c, spans.get(c, c)))
    return out


def _merge_block(ws, start: int, n: int, blocks: list) -> None:
    """右边那一整块（加工要求）照表体伸到多少行就竖着并多少行。"""
    end = start + n - 1
    for c1, c2 in blocks:
        for rng in list(ws.merged_cells.ranges):
            if rng.max_row >= start and rng.min_row <= end and rng.max_col >= c1 and rng.min_col <= c2:
                ws.unmerge_cells(str(rng))
        if end > start or c2 > c1:
            ws.merge_cells(start_row=start, start_column=c1, end_row=end, end_column=c2)


def _fill_table(ws, first: int, group_row: int, source: list, *, prefix: str, priced: bool, marks) -> int:
    """表体那一块：`group_row`（组头那一行，没有就是 0）+ `first`（一片一行那一行）换成 `source` 那几行。回写了几行。"""
    row_shape = snapshot(ws, first)
    group_shape = snapshot(ws, group_row) if group_row else None
    blocks = _block_cols(group_shape, row_shape)
    start = group_row or first
    drawing_col = any(isinstance(v, str) and f"{prefix}drawing_no" in v for _c, v, _s in row_shape.cells)
    rows = _body_rows(source, group_shape is not None, drawing_col=drawing_col)
    if not rows:
        rows = [("piece", {})]
    shapes = [group_shape if kind == "group" else row_shape for kind, _v in rows]
    replace_rows(ws, start, 2 if group_row else 1, shapes)
    for i, (kind, values) in enumerate(rows):
        r = start + i
        shape = shapes[i]
        if kind == "extra":
            # 附加计费行：名字写在编号那一列（没有就写产品名称那一列），另一列空着
            target = "glass_no" if any(f"{prefix}glass_no" in str(v) for _c, v, _s in shape.cells) else "product"
            values = {**values, ("product" if target == "glass_no" else "glass_no"): None}
        if not priced:
            values = {k: (None if k in _PRICE_ROLES else v) for k, v in values.items()}
        cols = {}
        for c, template_value, _style in shape.cells:
            if isinstance(template_value, str) and "{{" in template_value:
                head = df.GROUP if kind == "group" else prefix
                _put(ws.cell(row=r, column=c), template_value, values, head)
                whole = _PH_RE.fullmatch(template_value.strip())
                if whole and whole.group(1).startswith(head):
                    cols[whole.group(1)[len(head):]] = c
        if marks is None or prefix != df.ROW:
            continue
        if kind == "group" and "product" in cols:
            marks.body.append((ws, r, "group", values.get("_orig"), {"config": cols["product"]},
                               {"config": values.get("product") or ""}))
        elif kind == "piece" and values:
            roles = ("glass_no", "height", "width", "qty", "area", "unit_price", "amount")
            marks.body.append((ws, r, "piece", values.get("_ref"), {k: cols[k] for k in roles if k in cols},
                               {k: values.get(k) for k in roles}))
            if "product" in cols and values.get("_orig") is not None:
                marks.body.append((ws, r, "group", values.get("_orig"), {"config": cols["product"]},
                                   {"config": values.get("product") or ""}))
    for i, (kind, values) in enumerate(rows):
        text = values.get("product") if kind == "group" else None
        if text:
            r = start + i
            c = next((c for c, v, _s in shapes[i].cells if isinstance(v, str) and f"{df.GROUP}product" in v), 1)
            sheet.fit_row_height(ws, r, str(text), sheet.merged_width(ws, c, ws.max_column or c),
                                 shapes[i].height, ws.cell(row=r, column=c).font.size)
    if blocks:
        _merge_block(ws, start, len(rows), blocks)
    return len(rows)


def _fill_rest(ws, comp, *, priced: bool, marks) -> list:
    """合计、打勾格、整格一个数的占位；剩下的交给 `fill_placeholders`。回空着的键。"""
    blank: list = []
    fields = dict(comp.fields)
    totals = dict(comp.totals)
    ticks = set(df.tick_keys())
    for row in ws.iter_rows():
        for cell in row:
            text = cell.value
            if not isinstance(text, str) or "{{" not in text:
                continue
            tick_here = [k for k in _PH_RE.findall(text) if k in ticks]
            if tick_here:
                # 打勾格（「□送货 □自提」标记成「{{pickup_ship}}送货 {{pickup_self}}自提」）：选中的写「☑」，别的写「□」
                chosen = [k for k in ticks if sheet.text_of(fields.get(k)) == "√"]

                def mark(m, chosen=chosen, text=text):
                    if m.group(1) not in ticks:
                        return m.group(0)
                    paren = text[max(0, m.start() - 1):m.start()] in ("（", "(")
                    if paren:                       # 「代办运输（ ）」那种拿括号当框的：勾写「√」、不勾留空
                        return "√" if m.group(1) in chosen else " "
                    return TICK_ON if m.group(1) in chosen else TICK_OFF

                text = _PH_RE.sub(mark, text)
                cell.value = text
                if marks is not None:
                    marks.placeholders.append((ws, cell.row, cell.column, tick_here, [] if chosen else tick_here))
                if "{{" not in text:
                    continue
            whole = _PH_RE.fullmatch(text.strip())
            key = whole.group(1) if whole else ""
            if key.startswith(df.TOTAL):
                value = totals.get(key[len(df.TOTAL):])
                if not priced and key in _PRICE_KEYS:
                    value = None
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    sheet._put_number(cell, key[len(df.TOTAL):], value)  # noqa: SLF001
                else:
                    cell.value = _shown(value) or None
                if value in (None, ""):
                    blank.append(key)
                continue
            if key and df.number_key(key):
                value = None if (not priced and key in _PRICE_KEYS) else fields.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    cell.value = round(float(value), 2)
                    cell.number_format = sheet.NUMBER_FORMATS["amount"]
                    if marks is not None:
                        marks.placeholders.append((ws, cell.row, cell.column, [key], []))
                    continue
            # 一句里夹着几样：合计照样换成字
            if df.TOTAL in text:
                cell.value = _PH_RE.sub(lambda m: _shown(totals.get(m.group(1)[len(df.TOTAL):]))
                                        if m.group(1).startswith(df.TOTAL) else m.group(0), text) or None
    text_fields = {k: ("" if (not priced and k in _PRICE_KEYS) else _shown(v)) for k, v in fields.items()}
    blank += sheet.fill_placeholders(ws, text_fields)
    return blank


def _needs_price(wb) -> bool:
    for ws in wb.worksheets:
        for _r, _c, key in placeholders(ws):
            role = key.split(".", 1)[-1]
            if role in _PRICE_ROLES or key in _PRICE_KEYS:
                return True
    return False


def render(template: str | Path, *, base: str, data: dict, values: dict, title: str = "",
           out_path: str | Path | None = None, layout: str = "", kind_zh: str = "单据",
           allow_empty: bool = True) -> tuple:
    """照这一份公司模板填出一张单据。回 (文件路径, 缺项中文列表, 说明)。见文件头。"""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了 Excel 单据。") from exc
    from bll.formats import doc_values

    template = Path(template)
    wb = load_workbook(str(template))
    priced = True
    if _needs_price(wb):
        from bll.exports_contract import require_price_permission

        require_price_permission()
    comp = doc_values.compute(base, data or {}, values or {})
    missing = list(comp.missing)
    pieces = sum(1 for r in comp.body if r.get("kind") == "piece")
    if not pieces and not allow_empty:
        raise ValueError("这一单没有逐片明细，出不了这张单据。")
    if not pieces:
        missing.append("没有逐片明细，表体整个是空的。")
    company_filled = company.fill_workbook(wb)
    marks = sheet.preview_now()
    blank: list = []
    tables = 0
    for ws in wb.worksheets:
        jobs = []
        group_rows = _rows_with(ws, df.GROUP)
        for prefix, source in ((df.ROW, comp.body), (df.SUM, comp.summary)):
            rows = _rows_with(ws, prefix)
            if rows:
                first = rows[0]
                group = first - 1 if (first - 1) in group_rows else 0
                jobs.append((group or first, prefix, first, group, source))
        for _start, prefix, row, group_row, source in sorted(jobs, key=lambda j: -j[0]):   # 从下往上摆：上面的行号不变
            _fill_table(ws, row, group_row, source, prefix=prefix, priced=priced, marks=marks)
            tables += 1
        blank += _fill_rest(ws, comp, priced=priced, marks=marks)
    names = []
    for key in blank:
        f = df.field(key)
        if f is None or key.startswith("company_") or f.tick or f.computed:
            continue
        if f.name not in names:
            names.append(f.name)
    if names:
        missing.append("单据上空着的：" + "、".join(names))
    said = company_filled.note()
    if said:
        missing.append(said)

    if out_path is None:
        from bll import exports as _exports

        out_path = _exports.doc_file_name(kind_zh, sheet.text_of((data or {}).get("customer")),
                                          sheet.text_of((data or {}).get("project_name")),
                                          layout=layout, order_no=sheet.text_of((data or {}).get("contract_no")))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    note = f"已按本厂的格式「{title or template.stem}」生成"
    note += f"，表体 {pieces} 行逐片。" if tables else "。"
    for extra in comp.notes:
        note += extra
    return out, missing, note
