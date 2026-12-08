"""把厂里空白的《返利审批表》（Excel）变成带占位符的模板（2026-12-07 用户第 6 条）。

用法：
    .venv\\Scripts\\python.exe tools\\make_rebate_template.py                 # 原版 docs/返利审批表/返利审批表.xls
    .venv\\Scripts\\python.exe tools\\make_rebate_template.py 别的原版.xls 输出.xlsx

用户：「在云文件夹的已制合同旁边加一个『返利明细』页签，里面是返利审批表（docs 里有空白的和填好的），可编辑、可下载、可打印」。
空白原版只有一张表：标题、客户名称、项目名称；产品名称 | 高度 | 宽度 | 数量 | 结算面积 | 合同单价 | 返利单价 | 返利总计；
21 行空表体；合计；销售总监 / 副总经理 / 总经理三行审批意见与签字。

口径（同 `tools/make_xls_templates.py`，搬运那几步就是借它的）：
- **版式照搬**：列宽、行高、合并、字体、字号、对齐、边框逐格从原版读出来再写进 xlsx；
- **只把要填的两格换成 `{{键}}`**：客户名称、项目名称右边那一格（`{{customer}}` / `{{project}}`）；
- **预印的样例数字一律清空**：表体返利总计那一列与合计行那几个 0（空白表上公式算出来的；留着就成了「这一单不返利」，铁律 3）；
- 数字格照厂里填好的那两份设显示格式：数量整数、结算面积四位小数、两个单价与返利总计千分位两位小数；
- 打印：A4 竖着、宽度缩到一页、表头那一行每页都印。
表体怎么摆（行数随这一单变、产品名称同一种的几行并格、公式）在 `bll/exports_rebate_xls.py`。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.make_xls_templates import Spec, _copy_sheet, used_extent  # noqa: E402

SOURCE = ROOT / "docs" / "返利审批表" / "返利审批表.xls"
DST = ROOT / "templates" / "返利审批表.xlsx"
TITLE = "返利审批表"
#: 两格占位：(行, 列)（从 0 起，原版上标签在左边一格）→ 键
PLACEHOLDERS = {(1, 1): "{{customer}}", (2, 1): "{{project}}"}
#: 合计行（第 26 行，从 0 起是 25）那三个预印的 0：数量 / 结算面积 / 返利总计
_TOTAL_CLEAR = ((25, 3), (25, 4), (25, 7))
#: 表体与合计行的显示格式（列从 1 起）：照厂里填好的那两份
NUMBER_FORMATS = {4: "0", 5: "0.0000", 6: "#,##0.00", 7: "#,##0.00", 8: "#,##0.00"}

SPEC = Spec(name=TITLE, sources=[SOURCE], dst=DST, substitutions=(), clear_cells=_TOTAL_CLEAR)


def make_template(src: Path | None = None, dst: Path | None = None) -> dict:
    import xlrd
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    src = Path(src) if src else SOURCE
    dst = Path(dst) if dst else DST
    if not src.is_file():
        return {"error": f"找不到原版：{src}"}
    book = xlrd.open_workbook(str(src), formatting_info=True)
    sheet = book.sheet_by_index(0)
    nrows, ncols = used_extent(sheet)
    head = body = total = -1
    for r in range(nrows):
        first = str(sheet.cell_value(r, 0) or "").strip()
        if first == "产品名称":
            head = r
        elif first.replace(" ", "") == "合计":
            total = r
    if head < 0 or total <= head + 1:
        return {"error": f"{src.name} 里认不出「产品名称」表头或「合计」行（原版换版了？）"}
    body = head + 1

    wb = Workbook()
    ws = wb.active
    ws.title = TITLE
    _copy_sheet(book, sheet, SPEC, ws)
    placed = []
    for (r, c), key in PLACEHOLDERS.items():
        label = str(sheet.cell_value(r, c - 1) or "")
        if not label.strip():
            return {"error": f"{src.name} 第 {r + 1} 行左边那一格是空的，不像「客户名称 / 项目名称」"}
        ws.cell(row=r + 1, column=c + 1).value = key
        placed.append(key)
    for r in range(body, total + 1):
        for col, fmt in NUMBER_FORMATS.items():
            ws.cell(row=r + 1, column=col).number_format = fmt

    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{head + 1}:{head + 1}"
    ws.print_area = f"A1:{get_column_letter(ncols)}{nrows}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dst))
    return {"src": src, "dst": dst, "placed": placed, "rows": nrows, "cols": ncols,
            "head": head + 1, "body": body + 1, "total": total + 1}


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else None
    dst = Path(argv[2]) if len(argv) > 2 else None
    info = make_template(src, dst)
    if info.get("error"):
        print(info["error"])
        return 2
    print(f"[{TITLE}] {info['src'].name} -> {info['dst']}（{info['rows']} 行 × {info['cols']} 列；"
          f"表头第 {info['head']} 行、表体从第 {info['body']} 行、合计第 {info['total']} 行）")
    for key in info["placed"]:
        print(f"    {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
