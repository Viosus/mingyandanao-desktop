"""导出 Excel 时可选的「厂里单据版式」：把真实模板的表头交给 qwen，让它照这张表整理。

2026-09-16 用户：「此选择框下面再加一个框，用来选择导出 excel 的格式，
目前我们有合同和订单的格式，可以选择性的喂给 ai。」

为什么**列名从模板现读、不写进 YAML**：厂里三种单据的表头本来就不一样，而且不是「差不多」——
    加工承揽合同  编号 | 高度H（mm） | 宽度W（mm） | 数量/片 | 面积/㎡  | 单价元/㎡   | 金额/元
    订单          序号 | 编号 | 高度（mm） | 宽度（mm） | 数量（块） | 平方米 | 单价（元/㎡） | 金额（元） | 备注
    订货明细      序号 | 编号 | 高度(mm) | 宽度W(mm)  | 数量(片)  | 面积(㎡) | 单价(元/㎡)  | 金额(元)  | 备注
（明细那张的宽度列真就多一个「W」，全角半角括号三张各不相同——这些都是原版里的样子，照抄不改。）
在配置里另抄一份，迟早与 `templates/` 那几份走样；而走样的表头喂给模型，出来的 Excel
就和厂里真开出去的单据对不上。所以：**版式清单**在 `config/formats.yaml`（铁律 4，可以加减），
**列名**一律现读原版模板，读不出就如实说、退回「不指定」——不猜一套表头（铁律 3）。

列位判据与写那边、读那边**同一套**（`bll/exports_piece_sheet._COL_RULES` / `locate`）：
按表头文字认角色，绝不写死列号。订单与明细是两行表头（「规格」压着「高度/宽度」），
`locate` 已经处理过，这里直接用它给的 role→列号。

最右那一栏（合同叫「加工要求」、订单与明细叫「备注」）**只在它是个干干净净的短标签时才当一列**：
合同那一格里装的是「提货方式：代办运输（{{…}}）自提（{{…}}）」，是整块合并区不是逐行的列，
当成列喂给模型，模型就会逐行去填提货方式——那是编数。

零 Qt、不联网、不落库。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 角色 → 兜底列名。**只在模板那一格是空的时候用**（两行表头的上半行可能没字）。
#: 不是「标准列名」，别拿它当真值源——真值是模板里那一格的原文。
_ROLE_FALLBACK = {
    "seq": "序号",
    "glass_no": "编号",
    "height": "高度",
    "width": "宽度",
    "qty": "数量",
    "area": "面积",
    "unit_price": "单价",
    "amount": "金额",
}

#: 最右那栏被当成一列的条件：短、且不含占位符（`{{…}}` 说明那是整块文书不是列）
_BLOCK_LABEL_MAX = 8


@dataclass
class ExcelLayout:
    """一种可选的导出版式。`ok=False` 时 `why` 是中文原因，界面照实说。

    `roles` 与 `columns` 一一对应（seq / glass_no / height / width / qty / area /
    unit_price / amount / remark），是**把已经核对过的料单表直接摆进这套版式**用的
    ——那条路一个模型都不叫（铁律 1），也不会出现「同一份文件问两遍得到两个答案」。
    """

    key: str = ""
    title: str = ""
    template: str = ""
    columns: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    ok: bool = False
    why: str = ""


#: 代码层缺省的版式清单。**别指望 YAML 里有这一段**（2026-09-16 对抗式复核查出，
#: 与 CLAUDE.md 记的 `material-dup` 缺省严重度是同一个坑的第二次）：
#: 厂里机器上的 `config/formats.yaml` 是**装机那天**铺出来的，之后覆盖安装一律原样保留，
#: 而 `bll/config` 是「命中第一份就整份返回、不与模板合并」——新版里新增的段，
#: 在装过 0.6.12 的机器上一行都读不到，于是「导出 Excel 的格式」那个框整个消失、
#: 合同版式那条路点不到，**而且一句话都不说**。仓库里没有真配置，测试永远回落到新模板，
#: 所以这件事只在升级态发生、全套测试都是绿的。
_BUILTIN_LAYOUTS = (
    {"key": "order", "title": "订单", "template": "订单.xlsx"},
    {"key": "contract", "title": "加工承揽合同", "template": "加工承揽合同.xlsx"},
    {"key": "detail", "title": "订货明细", "template": "明细.xlsx"},
)


def _declared() -> list[dict]:
    """版式清单。配置里写了就按配置（铁律 4），**没这一段就用代码层缺省**。"""
    from bll.config import load_formats_config

    rows = (load_formats_config() or {}).get("excel_layouts")
    if not rows:
        rows = [dict(row) for row in _BUILTIN_LAYOUTS]
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()
        template = str(row.get("template") or "").strip()
        if not key or not template:
            continue
        out.append({"key": key, "title": str(row.get("title") or key).strip(),
                    "template": template})
    return out


def _header_text(ws, rows: range, col: int, role: str) -> str:
    """一列的表头文字：在表头那几行里**取最靠下的那一格非空文字**。

    两行表头的下半行才是真正的列名（订单第 3 行写「规格」、第 4 行才是「高度（mm）/宽度（mm）」），
    取最靠下的那一格正好拿到「高度（mm）」而不是「规格」。
    """
    from bll.exports_piece_sheet import squash

    text = ""
    for r in rows:
        got = squash(ws.cell(row=r, column=col).value)
        if got:
            text = got
    return text or _ROLE_FALLBACK.get(role, role)


def _columns_of(ws, what: str) -> tuple[list[str], list[str]]:
    """返回 (列名, 列角色)，两者一一对应。"""
    from bll.exports_piece_sheet import locate

    layout = locate(ws, what=what)
    head_rows = range(max(1, layout.group_row - 3), layout.group_row)
    by_col = {col: role for role, col in layout.cols.items()}
    order = sorted(by_col)
    cols = [_header_text(ws, head_rows, col, by_col[col]) for col in order]
    roles = [by_col[col] for col in order]

    block_col = getattr(layout, "block_col", 0)
    if block_col:
        label = _header_text(ws, head_rows, block_col, "remark")
        # 干净的短标签才算一列；合同那格是整块文书（带 {{占位符}}），不算
        if label and "{{" not in label and len(label) <= _BLOCK_LABEL_MAX:
            cols.append(label)
            roles.append("remark")
    return cols, roles


def load_layout(key: str) -> ExcelLayout:
    """按 key 取一种版式（含列名）。取不到时 `ok=False`、`why` 说人话。"""
    row = next((d for d in _declared() if d["key"] == key), None)
    if row is None:
        return ExcelLayout(key=key, ok=False,
                           why=f"配置里没有「{key}」这种版式（config/formats.yaml 的 excel_layouts）。")
    out = ExcelLayout(key=row["key"], title=row["title"], template=row["template"])
    from bll.exports_contract import find_template

    path = find_template(row["template"])
    if path is None:
        out.why = (f"找不到版式模板「{row['template']}」——它应该在安装目录的 templates 里，"
                   f"或者放一份到数据盘的 templates 目录。这一次按「不指定」整理。")
        return out
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
        try:
            out.columns, out.roles = _columns_of(wb.active, row["title"])
        finally:
            wb.close()
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[excel_layouts] 读不了模板 {path}: {exc!r}", file=sys.stderr, flush=True)
        out.why = (f"版式模板「{row['template']}」读不出表头（文件可能被改过或损坏）。"
                   "这一次按「不指定」整理。")
        return out
    if not out.columns:
        out.why = f"版式模板「{row['template']}」里没认出表体的列。这一次按「不指定」整理。"
        return out
    out.ok = True
    return out


def available() -> list[ExcelLayout]:
    """界面上可选的全部版式（含读不出来的那些——如实摆出来并写明为什么）。"""
    return [load_layout(d["key"]) for d in _declared()]


#: 版式列角色 ← 料单表（ScanTable）的哪一格。厂里那三张表的「面积」列写的是**该行总面积**
#: （CLAUDE.md 2026-09-07 逐格实测：3130×1415×2 = 8.8579 ㎡），所以取 total_area_m2 不是单片。
#: 单价与金额料单上没有，一律留空——缺值如实说，绝不算一个出来（铁律 3）。
_ROLE_FROM_SCAN = {
    "glass_no": "glass_no",
    "height": "height_mm",
    "width": "width_mm",
    "qty": "qty",
    "area": "total_area_m2",
    "remark": "remark",
}


def rows_from_scan(scan_table, layout: ExcelLayout) -> tuple[list[str], list[list[str]], list[str]]:
    """把**已经人工核对、勾选过**的料单表按版式摆成行。返回 (列名, 行, 要说的话)。

    这条路**一个模型都不叫**（铁律 1）：料单表里每一格都是人核过的原值，再让 qwen 抄一遍
    只会多一次出错机会；更要命的是同一份文件会得到两个不一样的答案，谁也不知道该信哪个。
    版式里料单没有的列（单价、金额）一律留空，不算不补（铁律 3）。
    """
    said: list[str] = []
    rows: list[list[str]] = []
    picked = [r for r in scan_table.detail_rows if r.selected]
    for i, row in enumerate(picked, start=1):
        line: list[str] = []
        for role in layout.roles:
            if role == "seq":
                line.append(str(i))
                continue
            key = _ROLE_FROM_SCAN.get(role, "")
            line.append(row.get(key) if key else "")
        rows.append(line)
    missing = [c for c, r in zip(layout.columns, layout.roles)
               if r not in _ROLE_FROM_SCAN and r != "seq"]
    if missing:
        said.append("料单上没有" + "、".join(f"「{m}」" for m in missing) + "，这几列留空没有填")
    configs = {r.get("product_config") for r in picked if r.get("product_config")}
    if configs:
        said.append("玻璃配置（" + "、".join(sorted(configs)[:3])
                    + ("…" if len(configs) > 3 else "")
                    + "）在这种单据上是「产品名称」分组行、不是一列，这张表里没有它")
    return list(layout.columns), rows, said


def prompt_block(layout: ExcelLayout) -> str:
    """喂给模型的那一段：把列钉死，并说清没有的列怎么办（铁律 3：不编数）。"""
    if not layout.ok or not layout.columns:
        return ""
    cols = "、".join(f"「{c}」" for c in layout.columns)
    return (
        f"这张表要整理成厂里《{layout.title}》的表体版式，表头**必须**恰好是这几列，"
        f"顺序也一样：{cols}。\n"
        "规则：1. 原文里有哪一列就填哪一列，**原文里没有的列一律留 null，绝不算、绝不补、绝不编**；\n"
        "2. 不要增加列、不要改列名、不要合并或拆分列；\n"
        "3. 原文里多出来的信息，放进最后一列；最后一列也没有的，就丢掉不要硬塞进别的列。"
    )
