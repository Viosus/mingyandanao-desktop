"""图纸文字清单：把一张大图切成的小图，写成一份人能看的 xlsx（2026-09-14）。

用户原话：「提取以后可以把文字信息整合成能看的格式，并且对应大图纸里的每一张小图吗？」
切图与归属在 `bll/dwg/sheets.py`；本模块只管挑目录、排表、登记档案、把说明拼成人话。

与 `bll/formats/exporters.py` 同一口径：**返回 `(路径, 中文说明)`，失败路径为空串、不抛**。

三张工作表，缺一不可
--------------------
① **每张小图一行**——正表。
② **没归到小图的文字**——框外那些。**它必须存在**：真实加工图有 79 条、编号图有 323 条
   落在所有小图之外，藏起来这份清单就是「看着全的不全」。每条都写明为什么归不上。
③ **这份清单读了什么、没读什么**——把 `unreadable` / `conflicts` / `note` 摆出来。
   天正 proxy 读不出、整图没有块、图框不是正放的，都在这张表上说人话。

两条排表上的口径
----------------
- **「图名」这一列不能省**。真实加工图 59 个图框的图号只去重出 46 个，撞号 13 次
  （副框图沿用了玻璃编号）；`(图号, 图名)` 才 59/59 唯一。只印图号，两张不同的图
  在清单上就成了同一行。
- **技术要求有几套就写几套，分列不合并**。7 张 A4 上压着两套互相矛盾的配置，
  合并成一格就等于替图做了它自己没做的决定（铁律 1/3）。

登记用 `doc_kind="drawing_sheets"`，**不能用缺省的 `export`**——`bll/workflow/stages`
的交付阶段数的就是 `export`，导一份清单就把交付判成 done。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll import clock

#: 正表列。key 与 `_write_tables` 的约定一致：(取值键, 表头中文)
_MAIN_COLUMNS = (
    ("idx", "序号"),
    ("space", "所在布局"),
    ("how", "怎么切出来的"),
    ("no", "图号"),
    ("name", "图名"),
    ("scale", "比例"),
    ("date", "日期"),
    ("material", "原材料"),
    ("project", "项目"),
    ("notes", "技术要求（图上原文）"),
    ("others", "图上其它文字"),
    ("dims", "标注条数"),
    ("conflict", "图上说不清的地方"),
)

_LOOSE_COLUMNS = (
    ("kind", "类型"),
    ("layer", "图层"),
    ("owner", "所属块"),
    ("tag", "属性名"),
    ("text", "文字"),
    ("x", "X"),
    ("y", "Y"),
    ("why", "为什么归不上"),
)

_ABOUT_COLUMNS = (
    ("item", "项"),
    ("value", "说明"),
)

#: 图签属性里已经单独成列的那几个 tag，不再重复挤进「图上其它文字」
_FIELD_TAGS = frozenset({"图号", "图纸编号", "图别", "图名", "图纸名称", "名称",
                         "比例", "比 例", "日期", "制图日期", "原材料", "材料",
                         "项目名称", "工程名称", "工程编号", "项目"})


def export_sheet_index_xlsx(drawing_path: str | Path, *,
                            conn: sqlite3.Connection | None = None,
                            out_path: str | Path | None = None,
                            order_id: int | None = None,
                            doc=None) -> tuple[str, str]:
    """一份 DWG/DXF → 一份「每张小图一行」的 xlsx。

    DWG 会先走 `bll.dwg.service.convert_dwg_to_dxf`（有缓存）。
    切不出小图时**返回空路径 + 说清为什么**，界面照着置灰并显示原因（铁律 6）——
    绝不导出一张空表让人以为图上就是没有东西。
    """
    from bll.dwg.sheets import read_sheet_index
    from bll.exports import _write_tables, export_root

    src = Path(str(drawing_path))
    if not src.is_file():
        return "", f"找不到文件：{src.name}"

    dxf_path = src
    if src.suffix.lower() == ".dwg":
        try:
            from bll.dwg.service import convert_dwg_to_dxf

            dxf_path = Path(str(convert_dwg_to_dxf(src)))
        except Exception as exc:             # noqa: BLE001 - 转换失败说人话
            return "", f"这份 DWG 转不成 DXF，读不了：{exc}"

    index = read_sheet_index(dxf_path, doc=doc)
    if not index.ok:
        return "", index.note

    tables = [
        ("每张小图一行", _MAIN_COLUMNS, _main_rows(index)),
        ("没归到小图的文字", _LOOSE_COLUMNS, _loose_rows(index)),
        ("这份清单读了什么", _ABOUT_COLUMNS, _about_rows(index, src)),
    ]
    out = (Path(out_path) if out_path
           else export_root() / f"图纸文字清单_{src.stem}_{clock.stamp()}.xlsx")
    try:
        written = _write_tables(tables, out)
    except OSError as exc:
        return "", f"清单写不出去（{exc}）。换个导出目录再试。"

    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, written, order_id=order_id,
                            doc_kind="drawing_sheets")
        except Exception:                    # noqa: BLE001 - 登记失败不动摇导出本身
            pass

    said = (f"已按小图整理成清单：{written.name}。{index.note}"
            "（这份清单是给人看的，数字未经核对，不入库、不进报价。）")
    if index.unreadable:
        said += "另外：" + " ".join(index.unreadable)
    return str(written), said


def _main_rows(index) -> list[dict]:
    rows = []
    for s in index.sheets:
        others = [t.text for t in s.texts
                  if not (t.tier == "own" and t.tag in _FIELD_TAGS)]
        rows.append({
            "idx": s.idx,
            "space": s.space,
            "how": "图框块 " + s.block_name if s.kind == "frame" else s.block_name,
            "no": s.fields.get("图号", ""),
            "name": s.fields.get("图名", ""),
            "scale": s.fields.get("比例", ""),
            "date": s.fields.get("日期", ""),
            "material": s.fields.get("原材料", ""),
            "project": s.fields.get("项目", ""),
            # 有几套写几套，逐套换行，**不合并**
            "notes": "\n\n".join(
                (f"【第 {i} 套】{t}" if len(s.note_blocks) > 1 else t)
                for i, t in enumerate(s.note_blocks, 1)),
            "others": "\n".join(dict.fromkeys(others)),
            "dims": s.dim_count,
            "conflict": "\n".join(s.conflicts),
        })
    return rows


def _loose_rows(index) -> list[dict]:
    return [{
        "kind": t.kind, "layer": t.layer, "owner": t.owner, "tag": t.tag,
        "text": t.text,
        "x": None if t.x is None else round(t.x, 2),
        "y": None if t.y is None else round(t.y, 2),
        "why": t.why_out,
    } for t in index.unassigned]


def _about_rows(index, src: Path) -> list[dict]:
    rows = [
        {"item": "源文件", "value": src.name},
        {"item": "布局", "value": "、".join(index.spaces)},
        {"item": "切出小图", "value": f"{len(index.sheets)} 张"},
        {"item": "归不上的文字", "value": f"{len(index.unassigned)} 条"},
        {"item": "怎么读的", "value": index.note},
    ]
    rows += [{"item": "读不出来的", "value": u} for u in index.unreadable]
    rows += [{"item": "图上说不清的", "value": c} for c in index.conflicts]
    rows.append({"item": "尺寸", "value":
                 "本清单不出玻璃尺寸。参数化加工图上的玻璃轮廓是同一个占位矩形，"
                 "宽高标注写的是字面「宽度（W）」「高度（H）」，图里没有真实宽高——"
                 "尺寸以料单为准。"})
    rows.append({"item": "可信度", "value":
                 "图签字段与文字归属都是照图原样抄的，未经核对；版式样本只有几家绘图室，"
                 "换一家可能认不出图框。请人工过一遍再用。"})
    return rows
