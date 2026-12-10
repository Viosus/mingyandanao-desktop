"""从 `samples/对账单.xlsx` 生成两份对账单模板（`templates/对账单*.xlsx`）。

2026-09-17 用户：「还需要一个转化成对账单的功能，就像转化成合同或者订单一样」，
并把四份真实对账单放进 `samples/对账单.xlsx`（一个工作簿四张表）。用户拍板
**按列位分两个选项**（「分两个选项」那句的所指），以及**照搬原版那条最小计费面积的公式**。

四张表其实只有两种列位（逐格比出来的）
--------------------------------------
    带序号（Sheet1、Sheet1 (2)）
        序号 | 编号 | 高度H（mm） | 宽度W（mm） | 数量（片） | 面积(㎡) | 单价（元/㎡） | 金额（元）
    不带序号（Sheet1 (3)、Sheet1 (4)）
        编号 | 高度H（mm） | 宽度W（mm） | 数 量/片 | 面积/㎡ | 单价 元/㎡ | 金  额/元

抬头也是两种，**照搬、不统一**（同「条款一字不动」的口径）：带序号那种把**供方**
（锦绣前程）写在第一行、第二行另起「客户名称：」；不带序号那种第一行直接就是
**需方**加「对账单」三个字，没有客户名称行也没有日期。四份真实单据就是这么开的，
把它们捏成一个样子等于我们替厂里改单据。

与合同 / 订单 / 明细那三种模板的三处真差别
------------------------------------------
1. **金额就是最后一列，右边没有「加工要求 / 备注」那一栏**。所以取列位要走
   `locate(..., block=False)`——那道「金额右边必须有栏位」的护栏对合同是有用的
   （它真要有地方放加工要求），对账单是天生没有。
2. **面积与金额在原版里是公式不是值**：
   `=IF(高*宽/1000000<0.5, 0.5*数量, 高*宽*数量/1000000)`，即**不足 0.5 ㎡ 的按 0.5 ㎡ 计**
   ——这是厂里真实的计费口径，照搬才和真开出去的对账单对得上（用户拍板）。
   模板里不预置公式（表体是逐行摆进去的），公式由 `bll/exports_statement_xls` 写。
3. **结语那句话四张表各不相同**（有的带「已付定金」有的不带），所以模板里只留一个
   `{{summary}}`，那句话由模块按「有没有定金」拼——没有定金就不印「已付定金 0 元」（铁律 3）。

生成时要清掉的（同 2026-09-14 那条教训）
----------------------------------------
原版每一格里都带着**上一单留下的真实数据**：客户名（天津保建、成都海兴、北京江河…）、
对账日期 2025.12.23、每一片的尺寸单价、合计 17377.21、「已付定金 200000 元」。
留着任何一格，出来的对账单上就印着别人家的钱。所以表体只留样式、值全清，
抬头与结语换成占位符。

用法：
    .venv\\Scripts\\python.exe tools/make_statement_templates.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SRC = ROOT / "samples" / "对账单.xlsx"
OUT_DIR = ROOT / "templates"

#: 表体留几行。**照 `templates/订单.xlsx` 的做法**：空白表画太少显得缺一块，
#: 画太多又会让一张三片玻璃的对账单拖着一堆空格子（`render_sheet` 会按实际行数重排）。
BODY_ROWS = 10


class Spec:
    """一种版式：从哪张表来、抬头写什么、叫什么名字。"""

    def __init__(self, *, sheet: str, out: str, title: str, head: dict[int, str]):
        self.sheet = sheet
        self.out = out
        self.title = title
        #: 行号 → 那一行首格要换成的文字（其余格子原样搬）
        self.head = head


SPECS = (
    Spec(
        sheet="Sheet1",
        out="对账单.xlsx",
        title="对账单",
        # 原版：「   锦绣前程玻璃有限责任公司\n对账单（2025.12.23）」+「客户名称：天津保建…」
        head={1: "   {{supplier}}\n对账单（{{statement_date}}）",
              2: "客户名称：{{customer}}"},
    ),
    Spec(
        sheet="Sheet1 (4)",
        out="对账单（不带序号）.xlsx",
        title="对账单",
        # 原版：「   北京江河幕墙系统工程有限公司 对账单」——需方写在抬头里，没有客户名称行
        head={1: "   {{customer}} 对账单"},
    ),
)


def _rows_of(ws) -> tuple[int, int, int]:
    """(产品名称行, 合计行, 结语行)。全按锚文本找，不写死行号。"""
    from bll.exports_piece_sheet import squash

    group = total = 0
    for r in range(1, ws.max_row + 1):
        first = squash(ws.cell(row=r, column=1).value)
        if not group and first.startswith("产品名称"):
            group = r
        if group and not total and first == "合计":
            total = r
    if not group or not total:
        raise SystemExit(f"{ws.title}：找不到「产品名称」行或「合计」行，原版是不是改过了？")
    summary = total + 1 if total < ws.max_row else 0
    return group, total, summary


def build(spec: Spec, src_wb, out_dir: Path) -> Path:
    """按一份 Spec 生成一份模板。"""
    from copy import copy

    from openpyxl import Workbook

    src = src_wb[spec.sheet]
    group, total, summary = _rows_of(src)
    ncols = src.max_column
    detail = group + 1                                  # 明细行的样式取这一行

    #: 目标行 → 源行。**逐行搬而不是「整表复制再删行」**：openpyxl 的 delete_rows
    #: 不挪合并区（CLAUDE.md 记过），而这几张表从抬头到结语都是整行合并的。
    plan: list[tuple[int, int]] = []
    for r in range(1, group):                           # 抬头
        plan.append((r, r))
    plan.append((group, group))                         # 产品名称那一行
    for i in range(BODY_ROWS - 1):                      # 明细行（照第一行的样式复制几份）
        plan.append((group + 1 + i, detail))
    new_total = group + BODY_ROWS
    plan.append((new_total, total))
    if summary:
        plan.append((new_total + 1, summary))

    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet(spec.title)

    for dst_r, src_r in plan:
        for c in range(1, ncols + 1):
            s = src.cell(row=src_r, column=c)
            d = ws.cell(row=dst_r, column=c)
            d.font, d.border = copy(s.font), copy(s.border)
            d.fill, d.alignment = copy(s.fill), copy(s.alignment)
            d.number_format = s.number_format
            # **值一律不搬**：原版每一格都是上一单的真实数据（客户名、尺寸、单价、
            # 合计、已付定金 200000 元），留一格就是在别人的对账单上署自己的名。
            d.value = None
        if src.row_dimensions[src_r].height:
            ws.row_dimensions[dst_r].height = src.row_dimensions[src_r].height

    for r, text in spec.head.items():                   # 抬头换成占位符
        ws.cell(row=r, column=1).value = text
    for r in range(1, group):                           # 抬头里没被点名的那几行原样留着
        if r in spec.head:
            continue
        for c in range(1, ncols + 1):
            ws.cell(row=r, column=c).value = src.cell(row=r, column=c).value
    ws.cell(row=group, column=1).value = "产品名称："    # 表体的锚（`locate` 认它）
    ws.cell(row=new_total, column=1).value = src.cell(row=total, column=1).value
    if summary:
        ws.cell(row=new_total + 1, column=1).value = "{{summary}}"

    # 合并区：这几张表的合并全是单行的，按同一份行映射搬过去
    moved = {src_r: dst_r for dst_r, src_r in plan if src_r not in (detail,)}
    moved[group] = group
    for rng in src.merged_cells.ranges:
        if rng.min_row != rng.max_row:
            continue
        dst_r = moved.get(rng.min_row)
        if dst_r is None:
            continue
        ws.merge_cells(start_row=dst_r, start_column=rng.min_col,
                       end_row=dst_r, end_column=rng.max_col)
    # 明细行一格都不合并：表体是逐列写值的，合并了值就落不进去

    for key, dim in src.column_dimensions.items():
        if dim.width:
            ws.column_dimensions[key].width = dim.width
    ws.page_setup.orientation = src.page_setup.orientation
    ws.page_setup.paperSize = src.page_setup.paperSize
    # 打印设置照厂里真开出去的那几份：竖向 A4、一页宽（对账单只有七八列，竖着就够）
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    for attr in ("left", "right", "top", "bottom", "header", "footer"):
        setattr(ws.page_margins, attr, getattr(src.page_margins, attr))
    from openpyxl.utils import get_column_letter

    last = new_total + (1 if summary else 0)
    ws.print_area = f"A1:{get_column_letter(ncols)}{last}"

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / spec.out
    wb.save(str(out))
    return out


def main(argv: list[str]) -> int:
    if not SRC.is_file():
        print(f"找不到原版：{SRC}（samples 是真实客户数据，不进 git——"
              "在没有 samples 的机器上跳过就行，模板本身是进 git 的）")
        return 1
    from openpyxl import load_workbook

    wb = load_workbook(str(SRC))
    try:
        for spec in SPECS:
            if spec.sheet not in wb.sheetnames:
                print(f"原版里没有「{spec.sheet}」这张表，跳过 {spec.out}")
                continue
            out = build(spec, wb, OUT_DIR)
            print(f"已生成 {out.relative_to(ROOT)}")
    finally:
        wb.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
