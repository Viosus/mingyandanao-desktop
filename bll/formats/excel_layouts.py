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
    """一种可选的导出版式。`ok=False` 时 `why` 是中文原因，界面照实说。"""

    key: str = ""
    title: str = ""
    template: str = ""
    columns: list[str] = field(default_factory=list)
    ok: bool = False
    why: str = ""


def _declared() -> list[dict]:
    """配置里声明的版式清单（铁律 4）。没配就是空——这时界面上只有「不指定」。"""
    from bll.config import load_formats_config

    rows = (load_formats_config() or {}).get("excel_layouts") or []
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


def _columns_of(ws, what: str) -> list[str]:
    from bll.exports_piece_sheet import locate, squash

    layout = locate(ws, what=what)
    head_rows = range(max(1, layout.group_row - 3), layout.group_row)
    by_col = {col: role for role, col in layout.cols.items()}
    cols = [_header_text(ws, head_rows, col, by_col[col]) for col in sorted(by_col)]

    block_col = getattr(layout, "block_col", 0)
    if block_col:
        label = _header_text(ws, head_rows, block_col, "remark")
        # 干净的短标签才算一列；合同那格是整块文书（带 {{占位符}}），不算
        if label and "{{" not in label and len(label) <= _BLOCK_LABEL_MAX:
            cols.append(label)
    return cols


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
            out.columns = _columns_of(wb.active, row["title"])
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
