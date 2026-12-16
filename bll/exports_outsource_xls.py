"""《外协加工单》（Excel）：本厂把自己做不了的那几片委托给外协厂家的单子（2026-11-22）。

用户：「现在有了外协单的格式，于是ai审单完成以后可以根据工艺审查的结果直接分合同和外协单各填一份。至于外协单具体怎么填，
可以蒸馏 docs/外协单 以及外协单xlsx文件里面的内容。」空白原版 `docs/外协单.xls`，厂里填好的十几份在 `docs/外协单/`（真实单据，不进 git）。
模板 `templates/外协单.xlsx` 由 `tools/make_xls_templates.py` 从原版生成（厂名换成本厂占位格，值一格不留）。

这一份只管**版式**：取哪几片、备注怎么来在 `bll/inbox/outsource_doc.py`；这里把一份「取数结果」渲成 xlsx，不碰库、不登记。

这张表和合同 / 订单 / 明细那三种不一样的地方（所以不用 `exports_piece_sheet.locate` / `render_sheet`，行列照表头文字自己认）
----------------------------------------------------------------------------------------------------------------
    产品名称 | 编号 | 规格（高度H / 宽度/弧长W） | 数量（片） | 面积（㎡） | 单价（元/㎡） | 总价（元） | 备注
- **产品名称是第一列**：同一种产品挨着的几行并成一格（厂里填好的那十几份逐份如此），没有「产品名称：」分组行；
- 「合计」写在编号那一列（合并到宽度那一列），数量、面积、总价各一格；
- 最右一栏「备注」从表体第一行并到最后一行，写这一批活的加工要求；
- **附加计费行**（「调弧共计1个 | 300元/个 | 300」「粘附框共计6.676米 | 15元/延米 | 100.14」「木箱共计1个 | 500元/个」，
  十七份里十份有）：名字从第一列并到面积那一列，单价那一格是「300元/个」的字，总价是数。个数与价都是和外协厂家谈的，
  程序不替人算、不替人添（调弧按几个算每家不一样）——填了的照印，**表体末尾恒留一行空的**给下一笔（在总价的求和范围里）；
- 表尾「委托单位：<本厂>　加工单位：<外协厂家>」与两个「确认：」。

口径（照厂里填好的那十几份）
--------------------------
- **面积按实际面积**：高 × 宽（弯玻璃是弧长）× 数量 ÷ 1e6，不套最低计费面积（100×100 的 4 片就是 0.04 ㎡）；
- **面积、总价、合计写成公式**（原版就是公式：空白表上那几个 0 是公式算出来的）。单价空着时总价与合计空着、不印 0
  （`=IF(单价="","",面积*单价)`、`=IF(COUNTBLANK(单价那几格)>0,"",SUM(总价…))`；铁律 3）——人在 Excel 里补上单价，
  总价与合计自己出来；求和的范围连末尾那一行空的一起框住，人在那一行（或在它上面插一行）写附加计费，合计照样加得到
  （厂里自己那份 2026-10-25 的单子调弧 200 元就没加进合计）；
- 单价是**外协厂家给本厂的价**，从不取这一单卖给客户的价（那是另一份单据上的数，印到外协单上等于把售价交给外协厂家）；
- 空着的格子空着，一个数不补（铁律 3）；本厂那几格由本厂资料填（`bll/company.py`）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bll import company
from bll import exports_piece_sheet as sheet
from bll.formats import own_reading
from bll.exports_contract import find_template, require_price_permission
from bll.exports_order import zh_date

TEMPLATE_NAME = "外协单.xlsx"
TITLE = "外协单"
_WHAT = "外协单"

#: 列角色 → 表头关键词（按表头文字认列）
_COL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("name", ("产品名称",)),
    ("glass_no", ("编号",)),
    ("height", ("高度",)),
    ("width", ("宽度", "弧长")),
    ("qty", ("数量",)),
    ("area", ("面积",)),
    ("unit_price", ("单价",)),
    ("amount", ("总价", "金额")),
    ("remark", ("备注",)),
)
_NEEDED = tuple(role for role, _words in _COL_RULES)
#: 列角色 → 读法里的列（`column_map.ROLES`）：「产品名称」那一列是一片片的配置（同一种挨着的并成一格），「面积」是这一行的面积合计
_READ_ROLES = {"name": "product_config", "glass_no": "glass_no", "height": "height_mm", "width": "width_mm", "qty": "qty",
               "area": "total_area_m2", "unit_price": "unit_price", "amount": "amount", "remark": "remark"}
_HEAD_SCAN_ROWS = 12
_TOTAL_ANCHOR = "合计"

#: 附加计费最多几行（填了的 + 末尾那一行空的）；每一行三格：名字 / 单价那一格的字 / 总价
MAX_EXTRAS = 3
EXTRA_PARTS = ("name", "price", "amount")

#: 表体一行最矮多高（磅）、一行字大约是字号的几倍高（版式估算，不是业务参数）
_ROW_MIN = 24.0
_LINE_PT = 1.3


def extra_key(slot: int, part: str) -> str:
    """附加计费第 `slot` 行（从 1 起）那一格在表单值里的键：`extra1_name` / `extra1_price` / `extra1_amount`。"""
    return f"extra{int(slot)}_{part}"


@dataclass
class Layout:
    """模板这张表的行列角色（全按表头文字与「合计」找出来，行列号从 1 起）。"""

    head_row: int
    head_end: int
    body_row: int
    total_row: int
    ncols: int
    cols: dict = field(default_factory=dict)

    @property
    def body_rows(self) -> int:
        return self.total_row - self.body_row


def locate(ws) -> Layout:
    """找出模板的行列角色；模板被改坏了抛 ValueError（中文）。"""
    head_row = 0
    for r in range(1, min(ws.max_row, _HEAD_SCAN_ROWS) + 1):
        if sheet.squash(ws.cell(row=r, column=1).value) == "产品名称":
            head_row = r
            break
    if not head_row:
        raise ValueError(f"{_WHAT}的模板里找不到表头「产品名称」那一行。")
    head_end = head_row
    for rng in ws.merged_cells.ranges:
        if rng.min_row == head_row:
            head_end = max(head_end, rng.max_row)
    ncols = ws.max_column
    cols: dict[str, int] = {}
    for r in range(head_row, head_end + 1):
        for c in range(1, ncols + 1):
            text = sheet.squash(ws.cell(row=r, column=c).value)
            if not text:
                continue
            for role, words in _COL_RULES:
                if role not in cols and any(w in text for w in words):
                    cols[role] = c
                    break
    for role in _NEEDED:
        if role not in cols:
            raise ValueError(f"{_WHAT}的模板表头里找不到「{role}」那一列（按表头文字认列）。")
    total_row = 0
    for r in range(head_end + 1, ws.max_row + 1):
        if any(sheet.squash(ws.cell(row=r, column=c).value) == _TOTAL_ANCHOR for c in range(1, min(ncols, 4) + 1)):
            total_row = r
            break
    if total_row <= head_end + 1:
        raise ValueError(f"{_WHAT}的模板里找不到「合计」行。")
    return Layout(head_row=head_row, head_end=head_end, body_row=head_end + 1, total_row=total_row,
                  ncols=ncols, cols=cols)


# ---------------------------------------------------------------- 表体的行

def build_rows(data: dict) -> list[dict]:
    """取数结果 → 表体的行：`piece`（一行一片 / 一组同尺寸的几片）、`extra`（附加计费：填了的几行 + 末尾一行空的）。"""
    rows: list[dict] = []
    for it in data.get("items") or []:
        config = sheet.text_of(it.get("product_config"))
        rows.append({
            "kind": "piece", "ref": it.get("_ref"), "config": config, "orig": it.get("_orig_config", config),
            "glass_no": sheet.text_of(it.get("glass_no")),
            "height": sheet.num_cell(it.get("height_mm")), "width": sheet.num_cell(it.get("width_mm")),
            "qty": sheet.num_cell(it.get("qty")), "unit_price": sheet.num_cell(it.get("unit_price")),
        })
    extras = [e for e in (data.get("extras") or []) if isinstance(e, dict)][:MAX_EXTRAS]
    for slot, ex in enumerate(extras, 1):
        rows.append({"kind": "extra", "slot": slot, "name": sheet.text_of(ex.get("name")),
                     "price": sheet.text_of(ex.get("price")), "amount": sheet.num_cell(ex.get("amount"))})
    if len(extras) < MAX_EXTRAS:
        rows.append({"kind": "extra", "slot": len(extras) + 1, "name": "", "price": "", "amount": None})
    return rows


def _groups(rows: list[dict]) -> list[tuple[int, int]]:
    """同一种产品挨着的几行 → [(第一行下标, 最后一行下标)]（附加计费行不算）。"""
    out: list[tuple[int, int]] = []
    start = None
    for i, row in enumerate(rows + [{"kind": "end"}]):
        if start is not None and (row["kind"] != "piece" or row["config"] != rows[start]["config"]):
            out.append((start, i - 1))
            start = None
        if start is None and row["kind"] == "piece":
            start = i
    return out


def _col_chars(ws, first: int, last: int, keep: float = 0.9) -> float:
    """这几列并起来一行大约装得下几个汉字（`keep`：留多少边。产品名称与备注是加粗的大字，按八成估——
    宁可高一点：高了只是白一条，矮了就是把字裁掉）。"""
    return max(4.0, sheet.merged_width(ws, first, last) * keep / 2.0)


def _heights(src, layout: Layout, rows: list[dict], groups: list[tuple[int, int]], remark: str) -> list[float]:
    """表体每一行多高：编号折了行的加高；同一种产品那几行合起来要装得下产品名称；整个表体合起来要装得下备注
    （合并格在 Excel 里不会自己撑高，装不下就把字裁掉——`exports_piece_sheet` 文件头第 3 条）。"""
    cols = layout.cols
    body_font = float(src.cell(row=layout.body_row, column=cols["name"]).font.size or 11.0)
    line = max(14.0, body_font * _LINE_PT)
    no_chars = _col_chars(src, cols["glass_no"], cols["glass_no"])
    heights: list[float] = []
    for row in rows:
        lines = sheet.block_lines(row.get("glass_no") or "", no_chars) if row["kind"] == "piece" else 1
        heights.append(max(_ROW_MIN, lines * line + 6.0))
    name_chars = _col_chars(src, cols["name"], cols["name"], 0.8)
    for first, last in groups:
        need = sheet.block_lines(rows[first]["config"], name_chars) * line + 8.0
        have = sum(heights[first:last + 1])
        if have < need:
            add = (need - have) / (last - first + 1)
            for i in range(first, last + 1):
                heights[i] += add
    remark_font = float(src.cell(row=layout.body_row, column=cols["remark"]).font.size or 12.0)
    need = (sheet.block_lines(remark, _col_chars(src, cols["remark"], layout.ncols, 0.8))
            * max(14.0, remark_font * _LINE_PT) + 10.0) if remark.strip() else 0.0
    have = sum(heights)
    if heights and have < need:
        add = (need - have) / len(heights)
        heights = [h + add for h in heights]
    return [round(h, 1) for h in heights]


# ---------------------------------------------------------------- 填值

def build_values(values: dict) -> dict[str, str]:
    """表单值 → 模板占位符的值。日期按「2026 年 11 月 22 日」印，空着印空格模板（不编日子）；填的不是日期照原样印。"""
    v = {k: sheet.text_of((values or {}).get(k)) for k in (values or {})}
    return {
        "outsourcer": v.get("outsourcer", ""),
        "outsource_process": v.get("outsource_process", ""),
        "order_date": zh_date(v.get("order_date", ""), blank="    年    月    日"),
        "delivery_date": zh_date(v.get("delivery_date", ""), blank="    年    月    日"),
        "requirements": v.get("requirements", ""),
    }


def _letter(col: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(col)


def render_outsource_sheet(data: dict, values: dict, *, out_path: str | Path | None = None,
                           missing: list[str] | None = None,
                           allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """把一份「取数结果」渲成外协单 xlsx。**不碰数据库、不登记档案。** 返回 (文件路径, 缺项中文列表, 说明)。

    带价单据：没有看价权限抛 PermissionError（预览给没有看价权限的账号摆时，调用方先把单价拿掉、再进 `price_free`）。
    `allow_empty=True`：一片都没有也照样出（表体空着）；缺省没有玻璃抛 ValueError。"""
    require_price_permission()
    missing = list(missing or [])
    template = find_template(TEMPLATE_NAME)
    if template is None:
        raise ValueError(f"找不到外协单模板「{TEMPLATE_NAME}」：仓库 templates/ 或数据盘 templates/ 里都没有。")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("这台机器缺少 openpyxl，出不了外协单。") from exc

    rows = build_rows(data)
    pieces = [r for r in rows if r["kind"] == "piece"]
    if not pieces:
        if not allow_empty:
            raise ValueError("没有要外协的玻璃，出不了外协单。")
        missing.append("没有要外协的玻璃，表体是空的")
    filled = build_values(values)

    wb = load_workbook(str(template))
    company_filled = company.fill_workbook(wb)       # 本厂那几格一打开就先填
    src = wb.active
    layout = locate(src)
    cols, ncols = layout.cols, layout.ncols
    n_body = len(rows)
    offset = n_body - layout.body_rows
    groups = _groups(rows)
    heights = _heights(src, layout, rows, groups, filled["requirements"])

    dst = wb.create_sheet("__out__")
    for r in range(1, layout.body_row):                  # 表头以上原样搬
        for c in range(1, ncols + 1):
            sheet._copy_cell(src.cell(row=r, column=c), dst.cell(row=r, column=c))  # noqa: SLF001 - 同一份搬法
        if src.row_dimensions[r].height:
            dst.row_dimensions[r].height = src.row_dimensions[r].height

    marks = sheet.preview_now()
    # 自带读法（2026-12-16，`bll/formats/own_reading`）：认行提示词里委外单归「订单」
    reading = own_reading.Marks("订单")
    reading.table(dst, layout.head_row, layout.head_end - layout.head_row + 1,
                  {own: cols[role] for role, own in _READ_ROLES.items() if role in cols})
    first_row = layout.body_row
    last_row = first_row + n_body - 1
    a_col, p_col, m_col = _letter(cols["area"]), _letter(cols["unit_price"]), _letter(cols["amount"])
    h_col, w_col, q_col = _letter(cols["height"]), _letter(cols["width"]), _letter(cols["qty"])
    cached: dict[str, float] = {}
    sized = bool(pieces)                 # 每一片的宽高数量都在（面积合计才写得成公式）
    priced = bool(pieces)                # 每一片都有单价（合计总价才算得出）
    area_sum = amount_sum = 0.0
    for i, row in enumerate(rows):
        r = first_row + i
        for c in range(1, ncols + 1):
            if c == cols["remark"] and i == 0:
                sheet._copy_cell(src.cell(row=layout.body_row, column=c), dst.cell(row=r, column=c))  # noqa: SLF001
            else:
                sheet._blank_like(src.cell(row=layout.body_row, column=c), dst.cell(row=r, column=c))  # noqa: SLF001
        dst.row_dimensions[r].height = heights[i]
        if row["kind"] == "extra":
            slot = row["slot"]
            dst.cell(row=r, column=cols["name"]).value = row["name"] or None
            dst.cell(row=r, column=cols["unit_price"]).value = row["price"] or None
            sheet._put_number(dst.cell(row=r, column=cols["amount"]), "amount", row["amount"])  # noqa: SLF001
            if cols["area"] > cols["name"]:
                dst.merge_cells(start_row=r, start_column=cols["name"], end_row=r, end_column=cols["area"])
            if row["amount"] is not None:
                amount_sum += float(row["amount"])
            if row["name"]:
                reading.item(dst, r, "fee", name=cols["name"],
                             **({"unit_price": cols["unit_price"]} if row["price"] else {}),
                             **({"amount": cols["amount"]} if row["amount"] is not None else {}))
            if marks is not None:
                for part, role in zip(EXTRA_PARTS, ("name", "unit_price", "amount")):
                    marks.placeholders.append((dst, r, cols[role], [extra_key(slot, part)], []))
            continue
        dst.cell(row=r, column=cols["glass_no"]).value = row["glass_no"] or None
        for role in ("height", "width", "qty", "unit_price"):
            sheet._put_number(dst.cell(row=r, column=cols[role]), role, row[role])  # noqa: SLF001
        if all(row[k] is not None for k in ("height", "width", "qty")):
            exact = float(row["height"]) * float(row["width"]) * float(row["qty"]) / 1_000_000.0
            area_cell = dst.cell(row=r, column=cols["area"])
            area_cell.value = f"={h_col}{r}*{w_col}{r}*{q_col}{r}/1000000"
            area_cell.number_format = sheet.NUMBER_FORMATS["area"]
            cached[f"{a_col}{r}"] = exact
            area_sum += exact
            # 单价空着时总价空着（不印 0）；人在 Excel 里补上单价，总价自己出来
            amount_cell = dst.cell(row=r, column=cols["amount"])
            amount_cell.value = f'=IF({p_col}{r}="","",{a_col}{r}*{p_col}{r})'
            amount_cell.number_format = sheet.NUMBER_FORMATS["amount"]
            if row["unit_price"] is not None:
                money = exact * float(row["unit_price"])
                cached[f"{m_col}{r}"] = money
                amount_sum += money
            else:
                priced = False
        else:
            # 宽高数量没写全：面积、总价空着，不写公式——空格子在公式里当 0，会算出一个假面积
            sized = priced = False
        if not (isinstance(row["height"], (int, float)) and isinstance(row["width"], (int, float))):
            reading.item(dst, r, "unsized")
        if marks is not None:
            roles = ("glass_no", "height", "width", "qty", "unit_price")
            marks.body.append((dst, r, "piece", row["ref"], {role: cols[role] for role in roles},
                               {role: row[role] for role in roles}))
    for first, last in groups:                              # 同一种产品挨着的几行：产品名称并成一格
        r0, r1 = first_row + first, first_row + last
        dst.cell(row=r0, column=cols["name"]).value = rows[first]["config"] or None
        if r1 > r0:
            dst.merge_cells(start_row=r0, start_column=cols["name"], end_row=r1, end_column=cols["name"])
        if marks is not None:
            marks.body.append((dst, r0, "group", rows[first]["orig"], {"config": cols["name"]},
                               {"config": rows[first]["config"]}))
    if last_row > first_row or ncols > cols["remark"]:      # 备注从表体第一行并到最后一行
        dst.merge_cells(start_row=first_row, start_column=cols["remark"], end_row=last_row, end_column=ncols)

    for r in range(layout.total_row, src.max_row + 1):      # 合计行及以下整体下移
        for c in range(1, ncols + 1):
            sheet._copy_cell(src.cell(row=r, column=c), dst.cell(row=r + offset, column=c))  # noqa: SLF001
        if src.row_dimensions[r].height:
            dst.row_dimensions[r + offset].height = src.row_dimensions[r].height
    total_row = layout.total_row + offset
    reading.item(dst, total_row, "total", qty=cols["qty"], area=cols["area"], amount=cols["amount"])
    qtys = [p["qty"] for p in pieces]
    total_qty = sheet.num_cell(sum(float(q) for q in qtys)) if qtys and all(q is not None for q in qtys) else None
    sheet._put_number(dst.cell(row=total_row, column=cols["qty"]), "qty", total_qty)  # noqa: SLF001
    last_piece = first_row + len(pieces) - 1
    if sized:
        area_total = dst.cell(row=total_row, column=cols["area"])
        area_total.value = f"=SUM({a_col}{first_row}:{a_col}{last_piece})"
        area_total.number_format = sheet.NUMBER_FORMATS["area"]
        cached[f"{a_col}{total_row}"] = area_sum
        # 有一片没有单价合计就空着（半真半假的合计比空着危险）；求和连末尾那一行空的一起框住（见文件头）
        amount_total = dst.cell(row=total_row, column=cols["amount"])
        amount_total.value = (f'=IF(COUNTBLANK({p_col}{first_row}:{p_col}{last_piece})>0,"",'
                              f"SUM({m_col}{first_row}:{m_col}{last_row}))")
        amount_total.number_format = sheet.NUMBER_FORMATS["amount"]
        if priced:
            cached[f"{m_col}{total_row}"] = amount_sum

    def shift(row: int) -> int:
        return row + offset if row >= layout.total_row else row

    for rng in list(src.merged_cells.ranges):
        if layout.body_row <= rng.min_row < layout.total_row:
            continue                                         # 表体里的已经照行重建
        dst.merge_cells(start_row=shift(rng.min_row), start_column=rng.min_col,
                        end_row=shift(rng.max_row), end_column=rng.max_col)
    for c in range(1, ncols + 1):
        dim = src.column_dimensions.get(_letter(c))
        if dim is not None and dim.width:
            dst.column_dimensions[_letter(c)].width = dim.width
    dst.page_setup.orientation = src.page_setup.orientation
    dst.page_setup.paperSize = src.page_setup.paperSize
    dst.page_setup.fitToWidth = src.page_setup.fitToWidth
    dst.page_setup.fitToHeight = src.page_setup.fitToHeight
    if src.sheet_properties.pageSetUpPr is not None:
        dst.sheet_properties.pageSetUpPr.fitToPage = src.sheet_properties.pageSetUpPr.fitToPage
    for attr in ("left", "right", "top", "bottom", "header", "footer"):
        setattr(dst.page_margins, attr, getattr(src.page_margins, attr))
    dst.print_area = f"A1:{_letter(ncols)}{src.max_row + offset}"
    title = src.title
    wb.remove(src)
    dst.title = title

    blank = sheet.fill_placeholders(dst, filled, reading=reading)
    labels = {"outsourcer": "外协厂家", "outsource_process": "外协工序", "requirements": "备注"}
    blank_labels = [labels[k] for k in dict.fromkeys(blank) if k in labels]
    blank_labels += [label for key, label in (("order_date", "委托日期"), ("delivery_date", "交货日期"))
                     if not sheet.text_of((values or {}).get(key))]
    if blank_labels:
        missing.append("外协单上空着的：" + "、".join(blank_labels))
    if pieces and not priced:
        missing.append("单价（外协厂家的价没填全，总价与合计空着）")
    said = company_filled.note()
    if said:
        missing.append(said)

    if out_path is None:
        from bll.exports import export_root, fresh_path

        out_path = fresh_path(Path(export_root()) / f"{file_stem(filled['outsourcer'])}.xlsx")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    reading.write(wb)
    wb.save(str(out))
    if cached:
        from bll.xlsx_cache import fill_cached_values

        fill_cached_values(out, {title: cached})
    note = f"已按模板「{template.name}」生成，{len(groups)} 种产品 / {len(pieces)} 行。"
    return out, missing, note


def file_stem(outsourcer: str = "") -> str:
    """外协单的文件名（不带后缀）：两位年月日 + 外协厂家 + 「外协单」（厂里那十几份就这么起：`261121…外协单`）；
    外协厂家还没填就只有日期与「外协单」。"""
    from bll import clock

    who = re.sub(r'[\\/:*?"<>|\s]+', "", str(outsourcer or ""))[:40]
    return f"{clock.now().strftime('%y%m%d')}{who}{TITLE}"


__all__ = ["TEMPLATE_NAME", "TITLE", "MAX_EXTRAS", "EXTRA_PARTS", "Layout", "locate", "build_rows", "build_values",
           "extra_key", "file_stem", "render_outsource_sheet"]
