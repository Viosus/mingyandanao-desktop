"""把员工开出来的那张「最终表」的版式做成随包模板：`templates/最终表.xlsx`。

用法：
    .venv\\Scripts\\python.exe tools\\make_final_sheet_template.py                         # 从比对组样本生成
    .venv\\Scripts\\python.exe tools\\make_final_sheet_template.py 原版.xls 最终表 输出.xlsx   # 换一份原版

为什么要这一步（2026-10-25 用户：「读是读出来了，也整理了，但是表的设计完全没有延用。你去看订单明细组1，固定产出文件的设计」）
----------------------------------------------------------------------------------------------------------------
「原始表 → 最终表」（`bll/formats/final_sheet.py`）原先两条路都丢了版式：最终表留着表头时，xls 转 xlsx 那一步
（`excel/session.convert_xls_to_xlsx`）**不带边框、字体名、换行、数字格式**；最终表空着时只写一行加粗表头、列用随包订货明细的 9 列。
员工那张最终表长什么样（订货明细组1，xlrd 逐格读的）：13 列（项目名称 / 销售订单号 / 产品名称 / 订单编号： / 箱号 / 序号 / 标签 /
宽度 / 高度 / 片数 / 图号 / 分组 / 要求）、宋体 10、每格细边框、居中换行、「订单编号：」整列加粗、箱号与片数「0」格式、
序号「@」文字格式、表头行 18 磅、数据行约 34.5 磅、列宽 9～49 个字。现在整张表照这份模板排，两条路一样。

口径
----
- **只搬版式，不搬内容**：模板里只有表头那一行的字（都是通用列名，没有厂名、单号、客户）；第二行是「样式行」——每一格空着，
  只带数据行的字体 / 边框 / 对齐 / 数字格式，`final_sheet` 写数据时按列把它抄到每一行。
- **字体统一用表头多数那一种**（员工那张「要求」列是 Arial、没换行，那是粘贴留下的），每一格都换行、细边框；别的（加粗、对齐、
  数字格式、列宽、行高）逐格照原版。
- 列宽：xls 的 1/256 字符 → 字符；行高：缇 → 磅（同 `excel/session._xls_styles`）。
- 现场要换版式：把自己那份 `最终表.xlsx` 放进 `<data_root>/templates/`，同名优先（`exports_contract.find_template`）。
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_SOURCE = ROOT / "docs" / "比对组" / "订货明细组1" / "原始表转最终表真实案例.xls"
DEFAULT_SHEET = "最终表"
DEFAULT_OUT = ROOT / "templates" / "最终表.xlsx"

_H_ALIGN = {0: None, 1: "left", 2: "center", 3: "right", 4: "fill", 5: "justify",
            6: "centerContinuous", 7: "distributed"}
_V_ALIGN = {0: "top", 1: "center", 2: "bottom", 3: "justify", 4: "distributed"}


def _font_name(book, xf) -> str:
    try:
        return str(book.font_list[xf.font_index].name or "")
    except Exception:  # noqa: BLE001
        return ""


def build(source: Path, sheet_name: str, out: Path) -> list[str]:
    import xlrd
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    book = xlrd.open_workbook(str(source), formatting_info=True)
    sh = book.sheet_by_name(sheet_name)
    if sh.nrows < 2:
        raise SystemExit(f"「{sheet_name}」不到两行，没有数据行可以当样式行")
    ncols = sh.ncols
    headers = [str(sh.cell_value(0, c)).strip() for c in range(ncols)]
    if not all(headers):
        raise SystemExit(f"表头有空格：{headers}")
    # 字体名：表头那一行多数用的那一种（粘贴留下的 Arial 不算）
    names = Counter(_font_name(book, book.xf_list[sh.cell_xf_index(0, c)]) for c in range(ncols))
    face = names.most_common(1)[0][0] or "宋体"
    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def style_of(r: int, c: int) -> tuple[Font, Alignment, str]:
        xf = book.xf_list[sh.cell_xf_index(r, c)]
        f = book.font_list[xf.font_index]
        size = max(6, round(f.height / 20)) if f.height else 10
        font = Font(name=face, size=size, bold=bool(f.weight and f.weight >= 600), italic=bool(f.italic))
        al = xf.alignment
        align = Alignment(horizontal=_H_ALIGN.get(al.hor_align), vertical=_V_ALIGN.get(al.vert_align, "center"),
                          wrap_text=True)
        fmt = book.format_map[xf.format_key].format_str if xf.format_key in book.format_map else "General"
        return font, align, fmt

    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    for c in range(ncols):
        font, align, fmt = style_of(0, c)
        cell = ws.cell(row=1, column=c + 1, value=headers[c])
        cell.font, cell.alignment, cell.border, cell.number_format = font, align, border, fmt
        font, align, fmt = style_of(1, c)
        cell = ws.cell(row=2, column=c + 1)          # 样式行：空着，只带样式
        cell.font, cell.alignment, cell.border, cell.number_format = font, align, border, fmt
        info = sh.colinfo_map.get(c)
        if info is not None and info.width:
            ws.column_dimensions[get_column_letter(c + 1)].width = round(info.width / 256.0, 2)
    for r, target in ((0, 1), (1, 2)):
        info = sh.rowinfo_map.get(r)
        if info is not None and info.height:
            ws.row_dimensions[target].height = round(info.height / 20.0, 2)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return headers


def main(argv: list[str]) -> None:
    source = Path(argv[1]) if len(argv) > 1 else DEFAULT_SOURCE
    sheet = argv[2] if len(argv) > 2 else DEFAULT_SHEET
    out = Path(argv[3]) if len(argv) > 3 else DEFAULT_OUT
    if not source.is_file():
        raise SystemExit(f"原版不在：{source}")
    headers = build(source, sheet, out)
    print(f"已写 {out}：{len(headers)} 列 {' / '.join(headers)}")


if __name__ == "__main__":
    main(sys.argv)
