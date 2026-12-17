"""明言AI 用一句话加工一份 Excel / Word：`excel_process`、`word_read`、`word_process`（2026-12-16）。

用户 2026-12-16：「需要能在明言ai里面直接用自然语言对某一个excel或者word文件进行加工，且提出要求以后不需要确认，直接实行」。
同日拍板四条里管这一半的两条：**另出一份、原件不动**；**一套固定的加工动作**（模型挑着组合，程序执行并核）。

- 加工的本事在 `bll/docedit/`（零 Qt、不落库）；这里只管取件、命名、登记上云、摆进对话、工具条那一句。
- **不弹卡**（`asks=False`）：原件一个字节不动、只产一份新文件，照铁律 2「只产一份文件的直接做」——同 `convert_file`。
  人要改的是原件本身时，Excel 那条照旧是 `excel_set_cells`（改已有的，弹卡；用户这一句要求了的照 12-14 例外直接做）。
- 产物与 `convert_file` 同一条路：落导出目录、`register_export(doc_kind="converted")` 登记并上云、`ctx.outputs` 摆成对话里一张
  能打开、能「存进文件夹」的卡片（`file_tools._offer`）。名字按库里那份文件的名字（`file_tools.Got` 那条口径：缓存按对象键命名，
  照它起名人看不出是哪份），后面接「_加工_时间」。
- 知识库原件不加工（同 `file_tools._kb_convert_refusal`：产物登记成谁都找得到的业务文件，看不到知识库的人就读到了原件的内容）。
- 没给 file_id = 本会话刚放进来的最近那一份（`file_tools._default_ids`，同读文件）。

结果那一句上屏（工具条），只说做成了什么、没做成的原因（铁律 12）；怎么再调一次的话写在工具描述里，只给模型。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll.ai.tool_brief import Brief, Row, file_said

#: 结果末尾那一句（同 `file_tools._OFFERED` 的口径：写操作的结果上屏，只说结果）
_OFFERED = "加工出来的文件已经放进对话里了{}，原件没动。"

KB_NOT_PROCESSED_SAID = "这一份是知识库里的原件，不加工。"

#: Excel 加工动作的参数（`ops` 每一项）
EXCEL_OP_PROPS = {
    "op": {"type": "string", "enum": ["set", "calc", "insert_rows", "delete_rows", "delete_rows_where", "insert_cols",
                                      "delete_cols", "sort", "replace", "style", "merge", "unmerge", "col_width",
                                      "row_height", "add_sheet", "delete_sheet", "rename_sheet", "freeze",
                                      "copy_range", "clear"],
           "description": "这一步做什么"},
    "sheet": {"type": "string", "description": "在哪张工作表做（不填 = 顶层 sheet，再不填 = 第一张）"},
    "cells": {"type": "array", "description": "set：要改的格 [{cell: \"D5\", value: …}]，value 以 = 开头是公式",
              "items": {"type": "object", "properties": {"cell": {"type": "string"}, "value": {}}}},
    "column": {"type": "string", "description": "calc：算出来写进哪一列；delete_rows_where：按哪一列判（列字母）"},
    "cell": {"type": "string", "description": "calc：只算一格时写进哪一格；freeze：冻结在哪一格（空 = 取消冻结）"},
    "expr": {"type": "string",
             "description": "calc 的式子，同 Excel 公式写法：按列算时光写列字母 = 这一行的那一格（D*E、ROUND(D*1.1,2)）；"
                            "算一格时写带行号的格（SUM(F2:F50)）。认 + - * / % 括号与 SUM MIN MAX AVERAGE ROUND ROUNDUP ROUNDDOWN ABS"},
    "digits": {"type": "integer", "description": "calc：留几位小数（逢五进一）"},
    "as_formula": {"type": "boolean", "description": "calc：true = 写成 Excel 公式，不写算好的数"},
    "rows": {"type": "string", "description": "哪几行：「5」「2-50」「3,7,9-12」（calc / delete_rows / sort / row_height；"
                                              "delete_rows_where 只在这几行里判，不填 = 整张表）"},
    "at": {"type": "string", "description": "insert_rows：插在第几行前面（行号）；insert_cols：插在哪一列前面（列字母）"},
    "count": {"type": "integer", "description": "插几行 / 几列，缺省 1"},
    "values": {"type": "array", "description": "insert_rows：新行里填的字，一行一个列表（[[\"BL-9\", 2]]），从 from_col 那一列起",
               "items": {}},
    "from_col": {"type": "string", "description": "insert_rows：values 从哪一列起填，缺省 A"},
    "rule": {"type": "string", "enum": ["empty", "not_empty", "eq", "ne", "contains", "not_contains", "gt", "ge", "lt", "le"],
             "description": "delete_rows_where 的条件：是空的 / 不是空的 / 等于 / 不等于 / 含有 / 不含 / 大于 / 大于等于 / 小于 / 小于等于"},
    "value": {"type": "string", "description": "delete_rows_where：拿什么比"},
    "cols": {"type": "string", "description": "delete_cols / col_width：哪几列「C」「C-E」「C,E」"},
    "by": {"type": "array", "description": "sort：按哪几列排，先按第一列 [{column: \"C\", desc: false}]",
           "items": {"type": "object", "properties": {"column": {"type": "string"}, "desc": {"type": "boolean"}}}},
    "find": {"type": "string", "description": "replace：要换掉的字"},
    "replace": {"type": "string", "description": "replace：换成什么（空串 = 删掉这几个字）"},
    "whole_cell": {"type": "boolean", "description": "replace：true = 整格的字一模一样才换"},
    "match_case": {"type": "boolean", "description": "replace：分不分大小写，缺省分"},
    "range": {"type": "string", "description": "一块格子「A1:F1」「D:D」（style / merge / unmerge / clear / copy_range；replace 只换这一块）"},
    "bold": {"type": "boolean", "description": "style：加粗"},
    "italic": {"type": "boolean", "description": "style：斜体"},
    "underline": {"type": "boolean", "description": "style：下划线"},
    "font_size": {"type": "number", "description": "style：字号"},
    "font_name": {"type": "string", "description": "style：字体"},
    "font_color": {"type": "string", "description": "style：字的颜色 #RRGGBB"},
    "fill_color": {"type": "string", "description": "style：底色 #RRGGBB（none = 去掉底色）"},
    "align": {"type": "string", "enum": ["left", "center", "right"], "description": "style：左右对齐"},
    "valign": {"type": "string", "enum": ["top", "center", "bottom"], "description": "style：上下对齐"},
    "wrap": {"type": "boolean", "description": "style：自动换行"},
    "border": {"type": "string", "enum": ["thin", "medium", "thick", "none"], "description": "style：四边框线"},
    "number_format": {"type": "string", "description": "style：数字格式（0.00、#,##0.00、0%、yyyy-mm-dd）"},
    "width": {"type": "number", "description": "col_width：列宽（字符数）"},
    "height": {"type": "number", "description": "row_height：行高（磅）"},
    "name": {"type": "string", "description": "add_sheet / delete_sheet / rename_sheet：工作表名"},
    "new_name": {"type": "string", "description": "rename_sheet：新名字"},
    "copy_of": {"type": "string", "description": "add_sheet：照哪一张复制（不填 = 空表）"},
    "to": {"type": "string", "description": "copy_range：复制到哪一格起（左上角）"},
    "to_sheet": {"type": "string", "description": "copy_range：复制到哪张工作表（不填 = 同一张）"},
}

#: Word 加工动作的参数（`ops` 每一项）
WORD_OP_PROPS = {
    "op": {"type": "string", "enum": ["replace", "set_paragraph", "insert_paragraph", "delete_paragraphs", "format",
                                      "set_cell", "add_row", "delete_rows", "delete_table"],
           "description": "这一步做什么"},
    "find": {"type": "string", "description": "replace：要换掉的字（正文、表格、页眉页脚里的都换）"},
    "replace": {"type": "string", "description": "replace：换成什么（空串 = 删掉这几个字）"},
    "match_case": {"type": "boolean", "description": "replace：分不分大小写，缺省分"},
    "index": {"type": "integer", "description": "set_paragraph：第几段（word_read 里的「段」）"},
    "text": {"description": "set_paragraph / set_cell：改成的字；insert_paragraph：插进去的字（几段就给一个列表）"},
    "after": {"type": "integer", "description": "insert_paragraph：插在第几段后面；add_row：加在第几行后面（不填 = 最后）"},
    "before": {"type": "integer", "description": "insert_paragraph：插在第几段前面"},
    "style": {"type": "string", "description": "insert_paragraph：新段落用哪个样式名（不填 = 照参照的那一段）"},
    "indexes": {"type": "string", "description": "delete_paragraphs / format：哪几段「3」「2-5」「1,4」"},
    "bold": {"type": "boolean", "description": "format：加粗"},
    "italic": {"type": "boolean", "description": "format：斜体"},
    "underline": {"type": "boolean", "description": "format：下划线"},
    "font_size": {"type": "number", "description": "format：字号（磅）"},
    "font_name": {"type": "string", "description": "format：字体（中西文一起换）"},
    "color": {"type": "string", "description": "format：字的颜色 #RRGGBB"},
    "align": {"type": "string", "enum": ["left", "center", "right", "justify"], "description": "format：对齐"},
    "table": {"type": "integer", "description": "第几张表（word_read 里的「表」）"},
    "row": {"type": "integer", "description": "set_cell：第几行"},
    "col": {"type": "integer", "description": "set_cell：第几格（从左数）"},
    "values": {"type": "array", "description": "add_row：新行每一格的字（加几行就给几个列表）", "items": {}},
    "rows": {"type": "string", "description": "delete_rows：表格里哪几行「2」「3-5」"},
}

EXCEL_DESCRIPTION = (
    "照用户的要求加工一份 Excel 表，**另出一份新的 xlsx，原件不动**；不弹确认卡，直接做。产物自动摆进对话。"
    "先用 excel_read 把要动的那几张表读全（表长就接着读），再把要做的事拆成 ops 一次交上来，按顺序一步步做："
    "set 改格、calc 按列算（式子交程序算，别自己算好再填数）或算一格、insert_rows / delete_rows 插删行、"
    "delete_rows_where 按条件删行（「数量是 0 的删掉」交条件，别自己挑行号）、insert_cols / delete_cols、sort 排序、"
    "replace 替换文字、style 改格式、merge / unmerge、col_width / row_height、add_sheet / delete_sheet / rename_sheet、"
    "freeze 冻结、copy_range 复制一块、clear 清空。插删行列后公式与合并格程序跟着挪；"
    "**后一步的行号照前一步做完之后的表写**（要省事就把插删行放在最后几步）。任何一步做不了整份不出，结果里说是第几步、为什么，"
    "照它改了再交。老 .xls、CSV 也能加工，出来是 xlsx。用户明说要改原件本身时才用 excel_set_cells"
)

WORD_DESCRIPTION = (
    "照用户的要求加工一份 Word，**另出一份新的 docx，原件不动**；不弹确认卡，直接做。产物自动摆进对话。"
    "按编号改之前先用 word_read 读出段落与表格的编号；只换字（客户名、日期、规格）可以直接 replace，正文、表格、页眉页脚里的一起换。"
    "ops 里的编号一律从 1 数、**照这一次加工之前那份**（前面插了删了，后面几步的编号不用跟着改）："
    "replace 替换文字、set_paragraph 改一段、insert_paragraph 插段落（after / before 二选一，text 给列表就插几段）、"
    "delete_paragraphs 删段落、format 改段落格式、set_cell 改表格格子、add_row 表格加行（照那一行的格式）、"
    "delete_rows 表格删行、delete_table 删表格。任何一步做不了整份不出，结果里说是第几步、为什么。"
    "老版 .doc 也能加工，出来是 docx（字体格式带不过来）"
)

WORD_READ_DESCRIPTION = (
    "读出一份 Word（docx / doc）的段落与表格，按文档顺序、带编号（「段」几、「表」几，从 1 数），还有页眉页脚的字。"
    "要按编号加工 Word（word_process）之前先读这个；只看内容用 read_file 就够"
)


# ================================================================ 取件与命名

def _target(conn: sqlite3.Connection, args: dict, ctx):
    """要加工的那一份：(file_id, 本机路径, 库里的名字, 取件说明那几句, 做不了时那句)。"""
    from bll.ai import file_tools
    from bll.ai.tools import _library_file, file_name                      # noqa: PLC2701 - 同 file_tools._fetch

    fid, defaulted = file_tools._default_ids(args, "file_id", ctx, first_only=True)    # noqa: SLF001
    if isinstance(fid, list):
        fid = fid[0] if fid else None
    if fid in (None, ""):
        return None, "", "", [], "没给是哪一份文件，对话里也没有刚放进来的。"
    if file_tools._kb_convert_refusal(conn, [fid]):                         # noqa: SLF001
        return None, "", "", [], KB_NOT_PROCESSED_SAID
    path, note, real = _library_file(conn, {"file_id": fid})
    if not path:
        return None, "", "", [], note
    name = file_name(conn, real) or Path(path).name
    notes = [n for n in (defaulted, note) if n]
    return real, path, name, notes, ""


def _out_path(name: str, wanted: str, ext: str) -> Path:
    from bll import clock
    from bll.exports import export_root
    from bll.exports_order import safe_part

    stem = safe_part(str(wanted or "").strip(), 80) if str(wanted or "").strip() else ""
    if stem.lower().endswith(f".{ext}"):
        stem = stem[: -len(ext) - 1]
    if not stem:
        stem = f"{safe_part(Path(name).stem or '文件', 60)}_加工_{clock.stamp()}"
    out = Path(export_root()) / f"{stem}.{ext}"
    if out.exists():
        out = out.with_name(f"{stem}_{clock.stamp()}.{ext}")
    return out


def _deliver(conn: sqlite3.Connection, ctx, got, notes: list[str]) -> str:
    """加工出来了：登记上云、摆进对话；回上屏的那一句。"""
    from bll.ai.file_tools import _offer
    from bll.formats.any_export import DOC_KIND
    from bll.store.stores import register_export

    fid = register_export(conn, got.path, doc_kind=DOC_KIND)
    said = got.said
    tail = "；".join(n for n in list(got.notes) if n)
    if tail:
        said += f"{tail}。"
    _offer(ctx, file_id=fid, name=Path(got.path).name, path=got.path, note=got.said)
    said += _OFFERED.format(f"（文件 #{fid}）" if fid else "")
    if notes:
        said += "　取件说明：" + "；".join(notes)
    return said


# ================================================================ 三个工具

def excel_process(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    from bll.docedit import excel_ops

    fid, path, name, notes, why = _target(conn, args, ctx)
    if why:
        return why
    out = _out_path(name, str(args.get("name") or ""), "xlsx")
    got = excel_ops.process(path, args.get("ops"), out, sheet=str(args.get("sheet") or ""))
    if not got.ok:
        return got.said
    return _deliver(conn, ctx, got, notes)


def word_process(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    from bll.docedit import word_ops

    fid, path, name, notes, why = _target(conn, args, ctx)
    if why:
        return why
    out = _out_path(name, str(args.get("name") or ""), "docx")
    got = word_ops.process(path, args.get("ops"), out)
    if not got.ok:
        return got.said
    return _deliver(conn, ctx, got, notes)


def word_read(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    import json

    from bll.ai.file_tools import _TEXT_CAP, _TEXT_DEFAULT, _clamp
    from bll.docedit import word_ops

    fid, path, name, notes, why = _target(conn, args, ctx)
    if why:
        return why
    try:
        start = max(1, int(args.get("start") or 1))
    except (TypeError, ValueError):
        start = 1
    cap = _clamp(args.get("max_chars"), _TEXT_DEFAULT, _TEXT_CAP)
    got, said = word_ops.read_structure(path, start=start, max_chars=cap)
    if got is None:
        return said
    out = {"文件": f"#{fid}《{name}》", **got}
    if notes:
        out["取件说明"] = "；".join(notes)
    return json.dumps(out, ensure_ascii=False, default=str)


# ================================================================ 工具条那一句（`ToolSpec.brief`）

def _brief(conn, args, ctx, *, what: str, describe) -> Brief:
    from bll.ai import file_tools

    args = args if isinstance(args, dict) else {}
    fid, _note = file_tools._default_ids(args, "file_id", ctx, first_only=True)        # noqa: SLF001
    if isinstance(fid, list):
        fid = fid[0] if fid else None
    who = file_said(conn, fid) if fid not in (None, "") else "一份文件（没给是哪一份）"
    ops = args.get("ops") if isinstance(args.get("ops"), list) else []
    lines = tuple(f"第 {i} 步 {describe(op)}" for i, op in enumerate(ops, 1))
    name = str(args.get("name") or "").strip()
    said = f"把{who}加工成一份新的 {what}" + (f"「{name}」" if name else "") + (f"，{len(ops)} 步" if ops else "，没给要做哪几步")
    rows = (Row("哪份文件", who), Row("几步", f"{len(ops)} 步" if ops else ""), Row("新文件名", name))
    return Brief(said + "。", rows=rows, lines=lines, unit="步")


def brief_excel_process(conn, args, ctx=None) -> Brief:
    from bll.docedit.excel_ops import describe

    return _brief(conn, args, ctx, what="Excel", describe=describe)


def brief_word_process(conn, args, ctx=None) -> Brief:
    from bll.docedit.word_ops import describe

    return _brief(conn, args, ctx, what="Word", describe=describe)
