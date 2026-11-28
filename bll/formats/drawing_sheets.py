"""图纸清单：把一份或几份 DWG/DXF 读成「玻璃清单 + 每张小图 + 图号对照」的 xlsx（2026-09-21 重写）。

用户原话（2026-09-21）：「dwg 的文件并不能做到自动分页，且就算做到了自动分页之后也不能把
每一张图的编号和信息对应上，且对应上了也没有把信息以一个合适的格式导出。」这份文件管
最后那半句。切图在 `bll/dwg/sheets.py`、读玻璃在 `bll/dwg/pieces.py`、一次解析读全在
`bll/dwg/service.open_drawing_full`；本模块只管把几份图并起来、排表、登记档案、把说明拼成人话。

2026-09-14 那一版只出「每张小图一行」，玻璃编号、配置、加工图号全揉在「图上其它文字」一格里
用换行隔开——真实编号图那一格 120 条文字，人看不出哪片是哪片，这就是「没有合适的格式」。

与 `bll/formats/exporters.py` 同一口径：**返回 `(路径, 中文说明)`，失败路径为空串、不抛**。

工作表（有内容才出那一张，但玻璃清单、每张小图与最后两张恒在）
--------------------------------------------------
① **玻璃清单**——一片玻璃一行，**只摆七列**：玻璃编号 / 图上编号 / 宽 / 高 / 图上的标注值 / 数量 / 玻璃配置
   （2026-11-23 用户：「第一页上只需要玻璃编号、图上编号、宽、高、标注、数量、玻璃配置」）。这是料单的形状，
   人拿它去对料单。**只有编号没有轮廓的**也列进来（尺寸空着），不藏。
①之二 **玻璃其他信息**——同一份行、同一个先后，摆原先第一页上的其余各列：形状 / 形状尺寸 / 加工图号 / 备注 /
   在哪几张小图上 / 尺寸怎么来的 / 怎么读出来的 / 来源文件 / 要注意的（宽高为什么空着就写在这儿）。玻璃清单有行才出。
   插件出的「一片一张详图」（`bll/dwg/detail_frames`，编号在每片外框角上的小表里）也一片一行列进来，配置照「玻璃尺寸表（加工图）」
   那一份认法（2026-11-09 复核 critic-5：加工图原先在这里「读出 0 种玻璃编号共 0 片」，同一份文件的「孔与门夹」表却列着全部详图）。
② **每张小图**——一张小图一行：序号（= 按图框分页出 PDF 时的页码）/ 图号 / 图名 / 比例 /
   日期 / 材料 / 数量 / 项目 / **图上的玻璃编号** / **玻璃配置（图上原文）** / 技术要求 / 其它文字。
   前两个加粗的是这次补的「对应」：这张小图上有哪几片、图上写的配置那一句是什么。
③ **图号对照**——编号图上每个加工图号 → 指向它的玻璃编号 → 这张加工图在哪份文件第几张。
   把加工图 DWG 和编号图 DWG **一起放进框里**才对得上；只放一份就如实说对照不了。
④ **其他构件**——带编号属性但不像玻璃编号的（型材 / 隔热条），有才出。
⑤ **没归到小图的文字**——框外的那些，每条写明为什么归不上。**它必须存在**：真实加工图 79 条、
   编号图 323 条落在所有小图之外，藏起来这份清单就是「看着全的不全」。
   没切出小图的那份图，它**全部**文字都列在这里（不然人拿到的是一张什么都没有的表）。
⑥ **这份清单读了什么**——每份文件读出什么、没读出什么、为什么，全摆出来。
⑦ **孔与门夹**（2026-10-21）——程序按轮廓数出来的孔、门夹（`bll/dwg/features.py`），一片轮廓一行；有才出。
   `counted` 为假的（加工详图没对上正面那一圈、沿线走出来的那几片——`dwg_faces` 分格画的，2026-10-28）孔、孔径、门夹那几格写「-」，
   不写空（2026-11-09 复核 critic-5；第二轮复核把沿线走出来的那一种写明、补了用例）。
   加工图上认出了编号表、一片都没按详图读的（不在外框里、一框两张表…），那几句原因照样进「这份清单读了什么」与给「提取文字」/
   模型看的摘要（`digest_lines`，2026-11-09 第二轮复核：原先摘要只在读出了轮廓时才摆）。

编号对照图（2026-10-21，`bll/dwg/bubbles.py`）
--------------------------------------------
清单旁边另出一份《清单名_编号对照.pdf》：玻璃清单的每一片、孔与门夹那张表的每一片 / 每个孔 / 每个门夹，在图上
画一个编号圈；玻璃清单、玻璃其他信息（第二列，接在玻璃编号后面）与孔与门夹（第一列）的「图上编号」就是圈里的号
（编号只从 `bubbles.Plan` 取一份）。
**图真画成了才写那一列**——列里有号而图没出，人会去找一张不存在的图；画不出来只出 Excel，原因接在结果句后面。

四条别退回去的
--------------
- **只有什么都没读出来才不出文件**。没切出小图但读出了玻璃（本仓自己出的编号图、没有块的编号图）
  照出；切出了小图但一片玻璃都没有（加工图）照出；连一条文字都没有才说读不出。
  「切不出小图 → 整趟作废」是 2026-09-14 那版的写法，用户报的「不能自动分页」一半是它。
- **每一格都写「怎么来的」**。宽高怎么来的写在「玻璃其他信息」的「尺寸怎么来的」（块内矩形 / 轮廓矩形 /
  轮廓外接矩形（异形）/ 轮廓下方的文字），读者不该猜这个数可不可信。2026-11-23 起它不在第一页上，
  但不许删：第一页的宽高空着时，为什么空着只在这一张里。
- **技术要求有几套就写几套，分列不合并**（2026-09-14 口径不变）。
- **「图名」这一列不能省**（`(图号, 图名)` 才是 59/59 唯一的键，2026-09-14 口径不变）。

登记用 `doc_kind="drawing_sheets"`，**不能用缺省的 `export`**——`bll/workflow/stages`
的交付阶段数的就是 `export`，导一份清单就把交付判成 done。
"""

from __future__ import annotations

import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock, errtext

#: 给模型看的摘要里「具体形状与尺寸」那一列的列名（与 `features.SHAPE_COLUMN` 同一个字，用例钉着）
_SHAPE_COLUMN = "具体形状与尺寸（图上量的）"

#: 图纸清单那一段的标题开头。几份并在一起时别处靠它认「这份原文来自 CAD 图纸」（`ai_convert.from_drawing`、
#: `drawing_brief`），只此一份
LIST_TITLE = "【模块从图上读出的玻璃清单"

#: 玻璃清单（第一张）只摆这几列，照这个先后（2026-11-23 用户：「整理功能的转excel里的图纸清单里面的第一页上只需要
#: 玻璃编号、图上编号、宽、高、标注、数量、玻璃配置」）。「图上编号」接在玻璃编号后面、编号对照图画成了才有（`_with_bubble`）
_GLASS_COLUMNS = (
    ("glass_no", "玻璃编号"),
    ("width", "宽（mm）"),
    ("height", "高（mm）"),
    ("dims", "图上的标注值"),
    ("qty", "数量（片）"),
    ("config", "玻璃配置"),
)

#: 玻璃清单原先的其余各列挪到这一张，一行对一行（同一份行、同一个先后）：宽高为什么空着、尺寸怎么来的、要注意的，一格不少
GLASS_MORE_SHEET = "玻璃其他信息"
_GLASS_MORE_COLUMNS = (
    ("glass_no", "玻璃编号"),
    # 2026-11-16：轮廓具体是什么形（圆形 / 梯形 / 平行四边形 / 拱形…）与它的关键尺寸（`bll/dwg/shapes`，图上量的）
    ("shape", "形状"),
    ("shape_dims", "形状尺寸（图上量的）"),
    ("drawing_no", "加工图号"),
    ("note", "备注"),
    ("sheets", "在哪几张小图上"),
    ("size_from", "尺寸怎么来的"),
    ("method", "怎么读出来的"),
    ("file", "来源文件"),
    ("flags", "要注意的"),
)

#: 玻璃清单 / 玻璃其他信息 / 孔与门夹几张表里的「图上编号」那一列（编号对照图画成了才有，见文件头）
_BUBBLE_COLUMN = ("bubble", "图上编号")


def _with_bubble(columns: tuple, marks) -> tuple:
    """「图上编号」接在玻璃编号后面（编号对照图没画成就不摆这一列）。"""
    return (columns[:1] + (_BUBBLE_COLUMN,) + columns[1:]) if marks else columns


def _sided(columns: tuple, rows: list[dict]) -> tuple:
    """异形玻璃宽1、宽2…、高1、高2…分列（2026-11-24 用户：「异形玻璃的宽高不能只显示一个，而是宽1宽2...高1高2...这样分好几列」）：
    这一张表里**有一片要两个宽**，「宽（mm）」才换成「宽1（mm）」「宽2（mm）」…，高同理；矩形只填第一格。
    每一行的 `_sides` 是 `features.side_lists` 给的 (宽们, 高们)。一片都不用分的表，列与行逐字不变。"""
    nw = max((len((r.get("_sides") or ([], []))[0]) for r in rows), default=0)
    nh = max((len((r.get("_sides") or ([], []))[1]) for r in rows), default=0)
    if nw <= 1 and nh <= 1:
        return columns
    out: list[tuple[str, str]] = []
    for key, zh in columns:
        if key == "width" and nw > 1:
            out.extend((f"width{i}", f"宽{i}（mm）") for i in range(1, nw + 1))
        elif key == "height" and nh > 1:
            out.extend((f"height{i}", f"高{i}（mm）") for i in range(1, nh + 1))
        else:
            out.append((key, zh))
    for r in rows:
        widths, heights = r.get("_sides") or ([], [])
        if nw > 1:
            for i in range(nw):
                r[f"width{i + 1}"] = _fmt_num(widths[i]) if i < len(widths) else None
        if nh > 1:
            for i in range(nh):
                r[f"height{i + 1}"] = _fmt_num(heights[i]) if i < len(heights) else None
    return tuple(out)


def _any_sided(rows: list[dict]) -> bool:
    return any(len(side) > 1 for r in rows for side in (r.get("_sides") or ([], [])))

_FEATURE_COLUMNS = (
    ("glass_no", "玻璃编号"),
    ("drawing_no", "图号"),
    ("qty", "数量（块）"),
    ("width", "宽（mm）"),
    ("height", "高（mm）"),
    # 2026-11-16：矩形 / 异形、具体形状与尺寸（图上量的）、图上给这一片标的半径直径弧长（标注印的字与写成字的「R3340」）
    ("shape", "形状"),
    ("kind", "具体形状与尺寸（图上量的）"),
    ("curves", "半径直径弧长（图上标的）"),
    ("holes", "孔（个/片）"),
    ("hole_marks", "孔的图上编号"),
    ("dias", "孔径"),
    ("clamps", "门夹（个/片）"),
    ("clamp_marks", "门夹的图上编号"),
    ("texts", "轮廓里的文字"),
    ("file", "来源文件"),
    ("flags", "要注意的"),
)
#: 编号对照图没出时孔与门夹那张表不摆的两列
_FEATURE_MARK_KEYS = ("hole_marks", "clamp_marks")

#: 分了列（`_sided`）时「这份清单读了什么」那一行；玻璃尺寸表（加工图）的说明页同一句（`detail_takeoff`）
SIDES_NOTE = ("异形玻璃贴着外接框的边各写一列：宽1、宽2…是上边、下边（从左到右），高1、高2…是左边、右边（从上到下），"
              "一样长的并成一个；缺口、切角、斜边、弧边不算，在形状尺寸里。最大的宽、最大的高就是外接框的宽高（面积按它算）。"
              "数取图上的标注，没标注的是图上量的；矩形只填宽1、高1。")

_OTHER_COLUMNS = (
    ("glass_no", "编号"),
    ("qty", "数量"),
    ("width", "宽"),
    ("height", "高"),
    ("note", "备注"),
    ("file", "来源文件"),
    ("flags", "说明"),
)

_SHEET_COLUMNS = (
    ("idx", "序号（= 按图框分页出 PDF 时的页码）"),
    ("file", "来源文件"),
    ("space", "所在布局"),
    ("how", "怎么切出来的"),
    ("no", "图号"),
    ("name", "图名"),
    ("scale", "比例"),
    ("date", "日期"),
    ("material", "材料"),
    ("qty", "数量"),
    ("version", "版本"),
    ("project", "项目"),
    ("glass", "图上的玻璃编号"),
    ("config", "玻璃配置（图上原文）"),
    ("notes", "技术要求（图上原文）"),
    ("others", "图上其它文字"),
    ("dims", "标注条数"),
    ("conflict", "图上说不清的地方"),
)

_XREF_COLUMNS = (
    ("drawing_no", "加工图号"),
    ("glass", "指向它的玻璃编号（编号图上）"),
    ("qty", "片数合计"),
    ("where", "这张加工图在哪"),
    ("note", "说明"),
)

_LOOSE_COLUMNS = (
    ("file", "来源文件"),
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

#: 图签属性里已经单独成列的那几个 tag，不再重复挤进「图上其它文字」。按 `geom.tag_key` 比
#: （「图号:」= 图号；「工程名」2026-11-28 补，同 `sheets._FIELD_SYNONYMS`）
_FIELD_TAGS = frozenset({"图号", "图纸编号", "图别", "图名", "图纸名称", "名称",
                         "比例", "日期", "制图日期", "原材料", "材料",
                         "项目名称", "工程名称", "工程编号", "项目", "工程名", "数量", "SL", "版本号", "版本"})

_METHOD_ZH = {"block": "块属性", "outline": "轮廓 + 编号文字", "label": "只有编号文字",
              "form": "图上的表格", "detail": "加工详图（编号表 + 外框）",
              "sized": "图上写的「宽x高(编号)」", "feature": "沿线拼出的轮廓 + 编号文字",
              "table": "图上画的横排表格（表头 + 数据行）", "convention": "这家图纸的读法（「AI 规矩」里「读图纸」那一类）"}
_CONFIG_STOPS = "；;。\n"
#: 孔与门夹那张表里程序没数过的那一格：`Figure.counted` 为假的（加工详图没对上正面那一圈、沿线走出来的那几片——`dwg_faces`
#: 分格画的，2026-10-28），2026-11-09 复核 critic-5 / 第二轮复核：写「-」，不写空——空着读着像「数过了、没有孔」
_NOT_COUNTED = "-"


@dataclass
class _One:
    """一份图纸读出来的东西。"""

    path: Path
    name: str
    read: object                     # bll.dwg.service.DrawingRead
    all_texts: list[dict] = field(default_factory=list)   # 没切出小图时用：全部文字
    #: 按编号表读出的加工详图那几片（`_details` 算一次记在这里）
    details_cache: list | None = None


def _read_all(paths: list[Path], *, doc=None) -> list[_One]:
    from bll.dwg.service import open_drawing_full

    out: list[_One] = []
    for i, p in enumerate(paths):
        # keep_doc：解析好的文档留着，接着画编号对照图（省一次解析，2026-10-21）
        read = open_drawing_full(p, ezdoc=doc if (doc is not None and i == 0 and len(paths) == 1) else None,
                                 keep_doc=True)
        one = _One(path=p, name=p.name, read=read)
        if read.doc is not None and read.sheets is not None and not read.sheets.sheets:
            one.all_texts = [{
                "kind": t.kind, "layer": t.layer, "owner": t.block_name, "tag": t.tag,
                "text": t.text, "x": None if t.x is None else round(t.x, 2),
                "y": None if t.y is None else round(t.y, 2),
            } for t in read.doc.texts if str(t.text or "").strip()]
        out.append(one)
    return out


def export_sheet_index_xlsx(drawing_path, *,
                            conn: sqlite3.Connection | None = None,
                            out_path: str | Path | None = None,
                            order_id: int | None = None,
                            doc=None, should_stop=None, progress=None,
                            learn: bool = False) -> tuple[str, str]:
    """一份或几份 DWG/DXF → 一份「玻璃清单 + 每张小图 + 图号对照」的 xlsx（+ 旁边一份编号对照图 PDF）。

    `drawing_path` 传一条路径或一串路径（加工图 + 编号图一起放，图号对照才对得上）。
    DWG 先走 `bll.dwg.service.convert_dwg_to_dxf`（有缓存）。
    **只有什么都没读出来才返回空路径 + 说清为什么**（铁律 6）；读出一半也出，说明页写清。
    返回的路径恒是清单那份 xlsx；编号对照图在它旁边（`bubbles.companion_path`），名字写在结果句里。
    `should_stop` / `progress` 只管画编号对照图那一段（停了照出清单、不出那份图）。
    `learn=True`（人自己点的：整理页「图纸清单」、明言AI 转图纸清单）：程序什么都没读出来的那几份，让模型读这张图的约定、
    程序核过照着读，读出了玻璃的那几条交进「AI 规矩」（`bll/dwg/convention_learn`，2026-11-28 第四步）。
    """
    from bll.exports import _write_tables, export_root

    if isinstance(drawing_path, (str, Path)):
        paths = [Path(str(drawing_path))]
    else:
        paths = [Path(str(p)) for p in drawing_path]
    paths = [p for p in paths if str(p).strip()]
    if not paths:
        return "", "没有选中任何图纸文件。"
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        return "", "找不到文件：" + "、".join(missing)

    ones = _read_all(paths, doc=doc)
    readable = [o for o in ones if o.read.doc is not None]
    if not readable:
        whys = "；".join(f"{o.name}：{o.read.why}" for o in ones if o.read.why)
        return "", whys or "这几份图纸一份都读不了。"
    saved = _learn(readable, conn=conn, should_stop=should_stop) if learn else []
    if not any(_has_anything(o) for o in readable):
        return "", ("这几份图纸里一条文字、一张小图、一片玻璃都没读出来（可能是纯线条图，"
                    "或者文字全在天正代理实体里）。" + _unreadable_line(readable))

    stem = paths[0].stem if len(paths) == 1 else f"{paths[0].stem}等{len(paths)}份"
    out = (Path(out_path) if out_path
           else export_root() / f"图纸清单_{stem}_{clock.stamp()}.xlsx")

    # 编号对照图先画到临时文件：画成了清单才写「图上编号」那一列（见文件头）
    from bll.dwg import bubbles

    plan = bubbles.for_sheet_list([o.read for o in readable])
    tmp, why_not = bubbles.make([o.path for o in readable], plan,
                                docs=[getattr(o.read, "ezdoc", None) for o in readable],
                                names=[o.name for o in readable],
                                indexes=[o.read.sheets for o in readable],
                                should_stop=should_stop, progress=progress)
    for o in readable:
        o.read.ezdoc = None              # 文档用完就放：一份大图纸解析出来几百 MB
    marks = plan if tmp else None

    glass = _glass_rows(readable, marks)
    tables: list[tuple[str, tuple, list[dict]]] = [("玻璃清单", _sided(_with_bubble(_GLASS_COLUMNS, marks), glass), glass)]
    if glass:
        tables.append((GLASS_MORE_SHEET, _with_bubble(_GLASS_MORE_COLUMNS, marks), glass))
    sheet_rows = _sheet_rows(readable)
    if not glass and sheet_rows:
        # 只有加工图、一片玻璃编号都没有（2026-11-28 高铁沿线那份）：「每张小图」排第一张，
        # 别让人一打开就看见一张只有表头的玻璃清单、以为什么都没读出来
        tables.insert(0, ("每张小图", _SHEET_COLUMNS, sheet_rows))
    else:
        tables.append(("每张小图", _SHEET_COLUMNS, sheet_rows))
    xref = _xref_rows(readable)
    if xref:
        tables.append(("图号对照", _XREF_COLUMNS, xref))
    figures = _feature_rows(readable, marks)
    if figures:
        cols = ((_BUBBLE_COLUMN,) + _FEATURE_COLUMNS if marks
                else tuple(c for c in _FEATURE_COLUMNS if c[0] not in _FEATURE_MARK_KEYS))
        tables.append(("孔与门夹", _sided(cols, figures), figures))
    others = _other_rows(readable)
    if others:
        tables.append(("其他构件", _OTHER_COLUMNS, others))
    tables.append(("没归到小图的文字", _LOOSE_COLUMNS, _loose_rows(readable)))
    tables.append(("这份清单读了什么", _ABOUT_COLUMNS,
                   _about_rows(ones, bubbles.companion_path(out).name if marks else "",
                               sided=_any_sided(glass) or _any_sided(figures))))

    try:
        written = _write_tables(tables, out)
    except OSError as exc:
        if tmp:
            try:
                Path(tmp).unlink()
            except OSError:
                pass
        return "", f"清单写不出去（{errtext.said(exc)}）。"

    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, written, order_id=order_id, doc_kind="drawing_sheets")
        except Exception:                    # noqa: BLE001 - 登记失败不动摇导出本身
            pass

    said = _said(written, ones, readable, xref) + "".join(saved)
    return str(written), said + bubbles.attach(tmp, why_not, written, conn=conn, order_id=order_id)


def _learn(readable: list[_One], *, conn=None, should_stop=None) -> list[str]:
    """程序什么都没读出来的那几份：读这张图的约定（`convention_learn.learn`）。回交进「AI 规矩」的那几句结果。"""
    from bll.dwg import conventions

    out: list[str] = []
    for o in readable:
        if should_stop is not None and should_stop():
            break
        if not conventions.blank(o.read):
            continue
        try:
            from bll.dwg import convention_learn

            got = convention_learn.learn(o.read, getattr(o.read, "ezdoc", None), name=o.name, src=str(o.path),
                                         conn=conn, should_stop=should_stop)
            out.extend(got.saved)
        except Exception:  # noqa: BLE001 - 学不成：这一份照旧
            import logging

            logging.getLogger(__name__).exception("读 %s 的约定出错", o.name)
    return out


# ---------------------------------------------------------------- 排表

def _has_anything(o: _One) -> bool:
    r = o.read
    fx = getattr(r, "features", None)
    return bool((r.sheets is not None and r.sheets.sheets)
                or (r.pieces is not None and r.pieces.ok)
                or (r.doc is not None and any(str(t.text or "").strip() for t in r.doc.texts))
                # 不写编号、也没有一个字的加工图（多段线画外形 + 圆孔 + 标注，2026-11-16）：按轮廓认出了玻璃也算
                or (fx is not None and (any(_listed(f) for f in fx.figures) or getattr(fx, "loose_dims", None))))


def _listed(f) -> bool:
    """`features` 认出的一个轮廓进不进「孔与门夹」那张表（判据在 `bubbles.worth_marking`）。"""
    from bll.dwg.bubbles import worth_marking

    return worth_marking(f)


def _fmt_num(v) -> object:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return int(f) if abs(f - round(f)) < 1e-9 else round(f, 2)


@dataclass
class _Detail:
    """按编号表读出的加工详图一片（`bll/dwg/detail_frames`），在玻璃清单里摆成一行要用的东西。"""

    piece: object                    # detail_frames.DetailPiece
    figure: object | None            # 并进 features 的那个 Figure（编号对照图上的圈按它编号）
    config: str                      # 配置原文（弯玻璃写「弯钢化」），没认上是空串
    why: str                         # 配置没认上的原因
    sheets: list[str] = field(default_factory=list)   # 落在哪几张小图里（外框中心在小图框里）


def _details(o: _One) -> list[_Detail]:
    """这份图纸按每一片外框里的编号表读出的加工详图（2026-11-09 武清；复核 critic-5：加工图原先在这份清单里「读出 0 种玻璃编号
    共 0 片」，同一份文件的「孔与门夹」表却列着全部详图）。`pieces` 那一路已经读出同一个编号的不再列一遍。
    配置照「玻璃尺寸表（加工图）」那一份认法（`detail_takeoff.assign_configs`），两份产物上同一片的配置不会两样。"""
    if o.details_cache is not None:
        return o.details_cache
    det = getattr(o.read, "details", None)
    items = list(getattr(det, "pieces", None) or [])
    out: list[_Detail] = []
    if items:
        from bll.dwg.features import norm_no
        from bll.formats.detail_takeoff import assign_configs, curved_config

        px = o.read.pieces
        seen = ({norm_no(p.glass_no) for p in list(px.pieces) + list(px.labels_only)} if px is not None else set())
        fx = getattr(o.read, "features", None)
        figs = {id(f.detail): f for f in (getattr(fx, "figures", None) or []) if getattr(f, "detail", None) is not None}
        configs = assign_configs(o.read)
        idx = o.read.sheets
        for d in items:
            if norm_no(d.glass_no) in seen:
                continue
            cfg, why = configs.get(id(d), ("", ""))
            if cfg and d.curved:
                cfg = curved_config(cfg)
            cx, cy = (d.frame[0] + d.frame[2]) / 2.0, (d.frame[1] + d.frame[3]) / 2.0
            on = [s.title for s in (idx.sheets if idx is not None else [])
                  if s.space == d.space and s.rect[0] <= cx <= s.rect[2] and s.rect[1] <= cy <= s.rect[3]]
            out.append(_Detail(piece=d, figure=figs.get(id(d)), config=cfg, why=why, sheets=on))
        from bll.dwg.pieces import _natural

        out.sort(key=lambda x: _natural(x.piece.glass_no))      # 照编号排（编号对照图上的圈也是按编号先后编的号）
    o.details_cache = out
    return out


def _detail_qty(ones: list[_One]) -> tuple[int, int | None]:
    """几片加工详图、合起来几块（有一片数量没读出来就是 None：不把读不出的当 0）。"""
    items = [x.piece for o in ones for x in _details(o)]
    if any(getattr(d, "qty", None) is None for d in items):
        return len(items), None
    return len(items), sum(int(d.qty) for d in items)


def _glass_rows(ones: list[_One], marks=None) -> list[dict]:
    """`marks` 是画成了的编号对照图那份 `bubbles.Plan`（没画成是 None，「图上编号」那一列不写）。"""
    from bll.dwg.features import side_lists

    rows: list[dict] = []
    for o in ones:
        px = o.read.pieces
        if px is not None:
            for p in list(px.pieces) + list(px.labels_only):
                rows.append({
                    "_sides": side_lists(p),
                    "bubble": marks.label_of(p) if marks is not None else "",
                    "glass_no": p.glass_no,
                    "qty": p.qty,
                    "width": _fmt_num(p.width),
                    "height": _fmt_num(p.height),
                    "shape": getattr(p, "shape", ""),
                    "shape_dims": getattr(p, "shape_dims", ""),
                    "config": p.config,
                    "drawing_no": p.drawing_no,
                    "note": p.note,
                    "sheets": "、".join(p.sheets),
                    "size_from": p.size_from,
                    "dims": "、".join(f"{_fmt_num(d)}" for d in p.dims),
                    "method": _METHOD_ZH.get(p.method, p.method),
                    "file": o.name,
                    "flags": "\n".join(p.flags),
                })
        for x in _details(o):
            d = x.piece
            dims = [d.radius_text] if getattr(d, "radius_text", "") else []
            if not dims and getattr(d, "radius", None):
                # 半径是按 ARC_DIMENSION 自带的圆心量出来的、图上没印（2026-11-09 第二轮复核口径 4）：照玻璃尺寸表写「R」+ 数
                # （同 `detail_takeoff.Row.radius_cell` 的写法），标明是量的（「要注意的」那一列另有读图那一层那句）
                from bll.numfmt import fmt_num

                dims = [f"R{fmt_num(d.radius)}" + ("（按圆心量的）" if getattr(d, "radius_from_center", False) else "")]
            if len(d.heights) > 1:
                dims.append("竖边 " + " / ".join(f"{_fmt_num(h)}" for h in d.heights))
            rows.append({
                "_sides": side_lists(d),
                # 圈画在并进 features 的那个 Figure 上（`bubbles.for_sheet_list`），这一行跟它同一个号
                "bubble": marks.label_of(x.figure) if (marks is not None and x.figure is not None) else "",
                "glass_no": d.glass_no,
                "qty": d.qty,
                "width": _fmt_num(d.width),
                "height": _fmt_num(d.height),
                "shape": "异形" if d.shape == "异形" else "",
                "shape_dims": "",
                "config": x.config,
                "drawing_no": "",
                "note": d.remark,
                "sheets": "、".join(x.sheets),
                "size_from": ("加工详图框里的尺寸标注（弯玻璃的宽是外面那一面的弧长）" if d.curved
                              else "加工详图框里的尺寸标注") + ("；异形" if d.shape == "异形" else ""),
                "dims": "、".join(dims),
                "method": _METHOD_ZH["detail"],
                "file": o.name,
                "flags": "\n".join(([f"配置没认上：{x.why}"] if x.why else []) + list(d.flags)),
            })
    return rows


def _feature_rows(ones: list[_One], marks=None) -> list[dict]:
    """孔与门夹（`bll/dwg/features.py` 按轮廓数的）：一片轮廓一行；孔、门夹的图上编号在编号对照图画成了才写。
    没编号也没孔没夹的轮廓不列（多半是画出来的图框，`bubbles.worth_marking`）。"""
    from bll.dwg.bubbles import worth_marking
    from bll.dwg.features import side_lists

    rows: list[dict] = []
    for o in ones:
        fx = getattr(o.read, "features", None)
        for f in [f for f in (getattr(fx, "figures", None) or []) if worth_marking(f)]:
            counted = getattr(f, "counted", True)
            rows.append({
                "_sides": side_lists(f),
                "bubble": marks.label_of(f) if marks is not None else "",
                "glass_no": f.glass_no,
                "drawing_no": f"图{f.drawing_no}" if f.drawing_no else "",
                "qty": f.qty,
                "width": _fmt_num(f.width),
                "height": _fmt_num(f.height),
                "shape": f.shape,
                "kind": getattr(f, "shape_cell", ""),
                "curves": "、".join(getattr(f, "curve_dims", None) or []),
                # 没数过的（详图那一片没对上正面那一圈、沿线走出来的那几片）写「-」：空着读着像「数过了、没有」
                # （2026-11-09 复核 critic-5 / 第二轮复核）
                "holes": f.holes if counted else _NOT_COUNTED,
                "hole_marks": "、".join(marks.hole_labels.get(id(f), [])) if marks is not None else "",
                "dias": "、".join(f"Ø{_fmt_num(d)}" for d in f.hole_dias) if counted else _NOT_COUNTED,
                "clamps": f.clamps if counted else _NOT_COUNTED,
                "clamp_marks": "、".join(marks.clamp_labels.get(id(f), [])) if marks is not None else "",
                "texts": "\n".join(f.texts),
                "file": o.name,
                "flags": "\n".join(f.flags),
            })
    return rows


def _other_rows(ones: list[_One]) -> list[dict]:
    rows: list[dict] = []
    for o in ones:
        px = o.read.pieces
        if px is None:
            continue
        for p in px.others:
            rows.append({
                "glass_no": p.glass_no, "qty": p.qty,
                "width": _fmt_num(p.width), "height": _fmt_num(p.height),
                "note": p.note, "file": o.name,
                "flags": "\n".join(["编号不像玻璃编号，按型材 / 附件列在这里"] + p.flags),
            })
    return rows


def _config_lines(sheet, prefixes: list[str]) -> list[str]:
    """小图上「玻璃配置为 / 玻璃规格为 / 玻璃选用 …」那一句，**照原文截到分号**。"""
    got: list[str] = []
    sources = [t.text for t in sheet.texts] + list(sheet.note_blocks)
    for text in sources:
        s = str(text or "")
        for pre in prefixes:
            k = s.find(pre)
            if k < 0:
                continue
            seg = s[k:]
            cut = len(seg)
            for stop in _CONFIG_STOPS:
                j = seg.find(stop)
                if 0 < j < cut:
                    cut = j
            got.append(seg[:cut].strip())
            break
    got = list(dict.fromkeys(g for g in got if g))
    if not got:
        # 没有「玻璃配置为…」那一句时，看剖面上一层一层的引出标注（2026-11-28 高铁沿线那份：G8 与 G9 两组
        # 只在剖面标注上不一样——1.52SGP + 16mm 空气层对 1.52PVB + 12mm 空气层）
        layers = _section_layers(sheet)
        if layers:
            got = [layers]
    return got


#: 剖面上一层的引出标注：数字（厚度）开头、紧跟着是玻璃 / 中空层 / 胶片（「10mm厚超白钢化玻璃(外片）」
#: 「16mm空气层」「1.52SGP透明胶片」）。整条要短，只认 TEXT / MTEXT（标注值、图签属性不算）
_LAYER_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:mm|MM|毫米|厘)?\s*厚?[^\d+＋]{0,14}?"
                       r"(玻璃|空气层|氩气层|中空层|空气|氩气|胶片|SGP|PVB|EVA)")
_LAYER_MAX_CHARS = 40


def _section_layers(sheet) -> str:
    """剖面标注照图上的先后接成一串（照原文，层与层之间用「 + 」接）；认不全就给空。

    只在**一摞**标注上认：几条层标注要么竖着排（按从上到下）、要么横着排（按从左到右）；
    玻璃层少于 2 条不认（单独一条「10mm钢化玻璃」可能只是说明，不是一套配置）。
    这一串是图上原文的先后，没核对过（同这一列别的内容，恒要人核）。
    """
    hits: list[tuple[float, float, str, bool]] = []
    for t in sheet.texts:
        if t.kind not in ("TEXT", "MTEXT") or t.x is None or t.y is None:
            continue
        s = " ".join(str(t.text or "").split())
        if not s or len(s) > _LAYER_MAX_CHARS:
            continue
        m = _LAYER_RE.match(s)
        if m:
            hits.append((float(t.x), float(t.y), s, m.group(1) == "玻璃"))
    if sum(1 for h in hits if h[3]) < 2:
        return ""
    xs = [h[0] for h in hits]
    ys = [h[1] for h in hits]
    if max(ys) - min(ys) >= max(xs) - min(xs):
        hits.sort(key=lambda h: (-h[1], h[0]))      # 竖着一摞：从上到下
    else:
        hits.sort(key=lambda h: (h[0], -h[1]))      # 横着一排：从左到右
    return " + ".join(h[2] for h in hits)


def _form_configs(o: _One, title: str) -> list[str]:
    """窗型图表格里读出的「玻璃规格」那一格（2026-09-22），按小图归到配置那一列。"""
    px = o.read.pieces
    if px is None:
        return []
    return [f"{p.glass_no}：{p.config}" for p in px.pieces
            if p.method == "form" and p.config and title in p.sheets]


def _glass_on_sheet(o: _One, title: str) -> list[str]:
    from bll.dwg.pieces import _natural

    px = o.read.pieces
    hits = ([p.glass_no for p in list(px.pieces) + list(px.labels_only) if title in p.sheets]
            if px is not None else [])
    hits += [x.piece.glass_no for x in _details(o) if title in x.sheets]     # 加工详图那几片（2026-11-09 复核 critic-5）
    return sorted(dict.fromkeys(hits), key=_natural)


def _sheet_rows(ones: list[_One]) -> list[dict]:
    from bll.dwg.geom import tag_key
    from bll.dwg.pieces import load_params

    prefixes = list(load_params()["config_hint_prefixes"])
    rows: list[dict] = []
    for o in ones:
        idx = o.read.sheets
        if idx is None:
            continue
        for s in idx.sheets:
            others = [t.text for t in s.texts if not (t.tier == "own" and tag_key(t.tag) in _FIELD_TAGS)]
            rows.append({
                "idx": s.idx,
                "file": o.name,
                "space": s.space,
                "how": ("图框块 " + s.block_name if s.kind == "frame" and not s.block_name.startswith("画出来")
                        else s.block_name),
                "no": s.fields.get("图号", ""),
                "name": s.fields.get("图名", ""),
                "scale": s.fields.get("比例", ""),
                "date": s.fields.get("日期", ""),
                "material": s.fields.get("原材料", ""),
                "qty": s.fields.get("数量", ""),
                "version": s.fields.get("版本", ""),
                "project": s.fields.get("项目", ""),
                "glass": "、".join(_glass_on_sheet(o, s.title)),
                "config": "\n".join(dict.fromkeys(_config_lines(s, prefixes) + _form_configs(o, s.title))),
                # 有几套写几套，逐套换行，**不合并**
                "notes": "\n\n".join(
                    (f"【第 {i} 套】{t}" if len(s.note_blocks) > 1 else t)
                    for i, t in enumerate(s.note_blocks, 1)),
                "others": "\n".join(dict.fromkeys(others)),
                "dims": s.dim_count,
                "conflict": "\n".join(s.conflicts),
            })
    return rows


def _xref_rows(ones: list[_One]) -> list[dict]:
    """加工图号 ↔ 玻璃编号 ↔ 哪份文件第几张。没有编号图（没有一片带加工图号）就不出这张表。"""
    from bll.dwg.pieces import _natural

    refs: dict[str, dict] = {}
    for o in ones:
        px = o.read.pieces
        if px is None:
            continue
        for p in px.pieces:
            for dn in (d.strip() for d in str(p.drawing_no or "").split("/") if d.strip()):
                slot = refs.setdefault(dn, {"glass": [], "qty": 0})
                slot["glass"].append(p.glass_no)
                slot["qty"] += p.qty
    if not refs:
        return []
    where: dict[str, list[str]] = {}
    for o in ones:
        idx = o.read.sheets
        if idx is None:
            continue
        for s in idx.sheets:
            no = s.fields.get("图号", "")
            if no:
                where.setdefault(no, []).append(f"{o.name} 第 {s.idx} 张（{s.title}）")
    rows: list[dict] = []
    for dn in sorted(refs, key=_natural):
        slot = refs[dn]
        found = where.get(dn, [])
        rows.append({
            "drawing_no": dn,
            "glass": "、".join(sorted(dict.fromkeys(slot["glass"]), key=_natural)),
            "qty": slot["qty"],
            "where": "\n".join(found),
            "note": ("找到了" if found else
                     "放进来的这几份图纸里没有这个图号的小图——要么加工图没一起放进来，要么图号写得不一样"),
        })
    # 反过来：有小图、却没有任何编号指向它的加工图
    referenced = set(refs)
    for no, places in sorted(where.items(), key=lambda kv: _natural(kv[0])):
        if no in referenced:
            continue
        rows.append({
            "drawing_no": no, "glass": "", "qty": "",
            "where": "\n".join(places),
            "note": "这张小图的图号没有任何一片玻璃指向它（编号图上没人用它，或它不是加工图）",
        })
    return rows


def _loose_rows(ones: list[_One]) -> list[dict]:
    rows: list[dict] = []
    for o in ones:
        idx = o.read.sheets
        if idx is not None and idx.sheets:
            for t in idx.unassigned:
                rows.append({
                    "file": o.name, "kind": t.kind, "layer": t.layer, "owner": t.owner,
                    "tag": t.tag, "text": t.text,
                    "x": None if t.x is None else round(t.x, 2),
                    "y": None if t.y is None else round(t.y, 2),
                    "why": t.why_out,
                })
        else:
            for t in o.all_texts:
                rows.append({"file": o.name, **t, "why": "这份图没切出小图，图上全部文字都列在这里"})
    return rows


def _about_rows(ones: list[_One], bubbles_name: str = "", *, sided: bool = False) -> list[dict]:
    rows: list[dict] = [{"item": "图纸份数", "value": f"{len(ones)} 份"}]
    if bubbles_name:
        rows.append({"item": "图上编号", "value": f"对应《{bubbles_name}》上的编号圈"})
    for o in ones:
        r = o.read
        rows.append({"item": f"【{o.name}】", "value": "读不了：" + r.why if r.doc is None else
                     ("布局：" + "、".join(r.doc.layouts) if r.doc.layouts else "")})
        if r.doc is None:
            continue
        if r.sheets is not None:
            rows.append({"item": "小图", "value": r.sheets.note})
            rows += [{"item": "小图 · 读不出来的", "value": u} for u in r.sheets.unreadable]
            rows += [{"item": "小图 · 要注意的", "value": c} for c in r.sheets.caveats]
            rows += [{"item": "小图 · 图上说不清的", "value": c} for c in r.sheets.conflicts]
        fx = getattr(r, "features", None)
        if fx is not None and any(f.holes or f.clamps for f in (getattr(fx, "figures", None) or [])):
            rows.append({"item": "孔与门夹", "value": fx.note})
            rows += [{"item": "孔与门夹 · 要注意的", "value": f} for f in fx.flags]
        figs = [f for f in (getattr(fx, "figures", None) or []) if _listed(f)] if fx is not None else []
        if any(getattr(f, "shape_cell", "") or getattr(f, "curve_dims", None) for f in figs):
            rows.append({"item": "形状与半径直径弧长", "value":
                         "「具体形状与尺寸」是程序按轮廓量的（圆的直径、梯形的上下底与高、每条弧边的半径弧长弦长拱高）；"
                         "「半径直径弧长」是图上标注印的字与图上写的字（R3340 就是半径 3340），按圆心半径配到那一片，"
                         "配不上的挂给最近的那一片。量的与标的两样都摆，对不上以标的为准、对着图纸核。"})
        loose = getattr(fx, "_loose_lines", None)
        if loose is not None and getattr(fx, "loose_dims", None):
            rows.append({"item": "没挂到哪一片上的半径、直径、弧长", "value": (loose() or ["", ""])[1]})
        det = getattr(r, "details", None)
        n_det = len(_details(o))
        if n_det:
            rows.append({"item": "加工详图", "value": f"按每一片外框里的编号表读出 {n_det} 片加工详图，"
                                                     "宽高照框里的尺寸标注（图上印的数）"})
        rows += [{"item": "加工详图 · 要注意的", "value": n} for n in (getattr(det, "notes", None) or [])]
        if r.pieces is not None:
            rows.append({"item": "玻璃", "value": r.pieces.note})
            if getattr(r, "conventions", None):
                rows.append({"item": "玻璃 · 这家图纸的读法", "value": "；".join(r.conventions)})
            rows += [{"item": "玻璃 · 读不出来的", "value": u} for u in r.pieces.unreadable
                     if u not in (r.sheets.unreadable if r.sheets is not None else [])]
            rows += [{"item": "玻璃 · 图上说不清的", "value": c} for c in r.pieces.conflicts]
            if r.pieces.config_texts:
                rows.append({"item": "玻璃 · 图上写的配置",
                             "value": "\n".join(r.pieces.config_texts[:20])})
        for w in (r.doc.warnings or []):
            rows.append({"item": "文字 · 读不出来的", "value": w})
    if any(_details(o) for o in ones if o.read.doc is not None):
        # 加工详图的宽高是框里的尺寸标注（2026-11-09）：「本清单不从加工图上读尺寸」那句对它不成立
        rows.append({"item": "尺寸", "value":
                     "宽高只在图上有块内矩形、闭合轮廓，或加工详图框里有尺寸标注时才给，「玻璃其他信息」那张表的「尺寸怎么来的」写着它是怎么来的；"
                     "加工详图的宽高照框里的尺寸标注、按图上印的数写，弯玻璃的宽是外面那一面的弧长。"})
    else:
        rows.append({"item": "尺寸", "value":
                     "宽高只在图上有块内矩形或闭合轮廓时才给，「玻璃其他信息」那张表的「尺寸怎么来的」写着它是怎么来的；"
                     "加工图上的玻璃轮廓多半是参数化占位图形（标注写的是字面 W / H），本清单不从加工图上读尺寸，"
                     "尺寸以料单为准。"})
    if sided:
        rows.append({"item": "宽1、宽2…、高1、高2…", "value": SIDES_NOTE})
    rows.append({"item": "可信度", "value":
                 "图签字段、玻璃编号与配置都是照图原样抄的，未经核对、不入库、不进报价；"
                 "版式样本只有几家绘图室，换一家可能认不出图框或块属性——请人工过一遍再用。"})
    return rows


def _unreadable_line(ones: list[_One]) -> str:
    bits: list[str] = []
    for o in ones:
        r = o.read
        if r.sheets is not None:
            bits += r.sheets.unreadable
        if r.doc is not None:
            # 代理实体那一句 sheets 与 dxf_reader 各报一遍、措辞略有不同，提示条上只说一次
            bits += [w for w in r.doc.warnings
                     if not ("代理实体" in w and any("代理实体" in b for b in bits))]
    return " ".join(dict.fromkeys(bits))


def _said(written: Path, ones: list[_One], readable: list[_One], xref: list[dict]) -> str:
    n_sheets = sum(len(o.read.sheets.sheets) for o in readable if o.read.sheets is not None)
    kinds = sum(len(o.read.pieces.pieces) for o in readable if o.read.pieces is not None)
    qty = sum(o.read.pieces.total_qty for o in readable if o.read.pieces is not None)
    labels = sum(len(o.read.pieces.labels_only) for o in readable if o.read.pieces is not None)
    # 按编号表读出的加工详图也算进来（2026-11-09 复核 critic-5：原先对加工图说「读出 0 种玻璃编号共 0 片」）；
    # 有一片数量没读出来就不说「共 M 片」（读不出的不当 0）
    n_det, det_qty = _detail_qty(readable)
    kinds += n_det
    parts = [f"已整理成清单：{written.name}。"]
    if len(ones) > 1:
        parts.append(f"{len(ones)} 份图纸一起：")
    total = f"共 {qty + det_qty} 片" if det_qty is not None else ""
    parts.append(f"切出 {n_sheets} 张小图，读出 {kinds} 种玻璃编号{total}"
                 + (f"（另有 {labels} 种只有编号没有轮廓）" if labels else "") + "。")
    counted = [o.read.features.note for o in readable
               if getattr(o.read, "features", None) is not None
               and any(f.holes or f.clamps for f in o.read.features.figures)]
    if counted:
        parts.append("；".join(counted) + "。")
    shaped = sum(1 for o in readable if getattr(o.read, "features", None) is not None
                 for f in o.read.features.figures
                 if _listed(f) and (getattr(f, "shape_cell", "") or getattr(f, "curve_dims", None)))
    if shaped:
        parts.append(f"{shaped} 片轮廓读出了具体形状或半径、直径、弧长。")
    if xref:
        found = sum(1 for r in xref if r["glass"] and r["where"])
        missing = sum(1 for r in xref if r["glass"] and not r["where"])
        parts.append(f"图号对照：{found} 个加工图号找到了对应的小图"
                     + (f"，{missing} 个没找到" if missing else "") + "。")
    elif n_sheets and kinds:
        parts.append("图上没有一片玻璃带加工图号，图号对照那张表没出。")
    elif n_sheets:
        parts.append("图上没读出带加工图号的玻璃，图号对照那张表没出。")
    no_sheet = [o.name for o in readable if o.read.sheets is not None and not o.read.sheets.sheets]
    if no_sheet:
        parts.append("没切出小图的：" + "、".join(no_sheet) + "。")
    failed = [f"{o.name}（{o.read.why}）" for o in ones if o.read.doc is None]
    if failed:
        parts.append("读不了的：" + "、".join(failed) + "。")
    # 「（这份清单是给人看的，数字未经核对，不入库、不进报价。）」2026-10-15 删了（界面上不留提醒；
    # 产物「这份清单读了什么」那一页照旧写着可信度）
    extra = _unreadable_line(readable)
    if extra:
        parts.append("另外：" + extra)
    return "".join(parts)


# ---------------------------------------------------------------- 给「提取文字」与模型看的摘要

def tag_detail_configs(read) -> None:
    """详图那几片（`features` 里带 `detail` 的）每一片的玻璃配置写到 `Figure.config` 上：照「玻璃尺寸表（加工图）」那一份认法
    （`detail_takeoff.assign_configs`，弯的照它写成弯钢化），三份产物（尺寸表、图纸清单、转合同交给模型的清单）上同一片的配置不会两样。
    2026-11-14 武清合同：转合同那条路交给模型的清单原先没有配置这一列，模型照图上散着的字自己猜，下沉电梯那批夹胶玻璃配成了中空。
    写过一次就不再认（同一份 `read` 摘要会出几遍）；认不出的那一片空着。"""
    fx = getattr(read, "features", None)
    figs = [f for f in (getattr(fx, "figures", None) or []) if getattr(f, "detail", None) is not None]
    if not figs or getattr(fx, "_configs_tagged", False):
        return
    try:
        from bll.formats.detail_takeoff import assign_configs, curved_config

        configs = assign_configs(read)
    except Exception as exc:  # noqa: BLE001 - 认不出配置只少一列，不该让读图崩
        print(f"[drawing_sheets] 详图配置没认成: {exc!r}", file=sys.stderr, flush=True)
        return
    for f in figs:
        cfg = (configs.get(id(f.detail)) or ("", ""))[0]
        if cfg and getattr(f.detail, "curved", False):
            cfg = curved_config(cfg)
        f.config = cfg
    fx._configs_tagged = True          # noqa: SLF001 - 同一份 read 只认一次


def digest_lines(read, *, max_pieces: int = 400, max_sheets: int = 200) -> list[str]:
    """一份 `DrawingRead` → 几段纯文字（玻璃清单 + 每张小图），接在图上文字后面给人 / 给模型看。

    格式是「竖线分隔的行」，不是表——模型与人都读得懂，而且一眼看得出这是模块整理的、
    不是图上原文（第一行就写着「模块从图上读出」）。
    """
    lines: list[str] = []
    px = getattr(read, "pieces", None)
    if px is not None and (px.pieces or px.labels_only):
        # 有一片认出了具体形状（圆形 / 梯形 / 平行四边形…）才多一列（2026-11-16）；没有的图逐字照旧
        shaped = any(getattr(p, "shape", "") for p in px.pieces)
        # 审单读图纸时异形片多两列「各边宽 | 各边高」（2026-11-24，`features.listing_sides`）；转合同、提取文字逐字照旧
        from bll.dwg.features import SIDES_COLUMNS, has_sides, sides_on, sides_text

        sided = sides_on() and has_sides(px.pieces)
        lines.append(LIST_TITLE + "（未经核对，宽高只在图上有块内矩形或闭合轮廓时才有"
                     + ("；具体形状与尺寸是程序按轮廓量的，宽高是外接矩形" if shaped else "") + "）】")
        lines.append(px.note)
        lines.append("玻璃编号 | 数量 | 宽 | 高 | " + (f"{_SHAPE_COLUMN} | " if shaped else "")
                     + "玻璃配置 | 加工图号 | 备注 | 在哪几张小图上 | "
                     + (" | ".join(SIDES_COLUMNS) + " | " if sided else "") + "要注意的")
        for p in list(px.pieces)[:max_pieces]:
            cell = ((p.shape + ("：" + p.shape_dims if p.shape_dims else "")) if getattr(p, "shape", "") else "")
            lines.append(" | ".join(str(v) if v not in (None, "") else "-" for v in (
                (p.glass_no, p.qty, _fmt_num(p.width), _fmt_num(p.height)) + ((cell,) if shaped else ())
                + (p.config, p.drawing_no, p.note, "、".join(p.sheets))
                + (sides_text(p) if sided else ()) + ("；".join(p.flags),))))
        if len(px.pieces) > max_pieces:
            lines.append(f"（还有 {len(px.pieces) - max_pieces} 种没列）")
        for p in px.labels_only[:60]:
            lines.append(f"{p.glass_no} | {p.qty} | - | - | " + ("- | " if shaped else "")
                         + f"- | - | - | {'、'.join(p.sheets)} | " + ("- | - | " if sided else "")
                         + "只有编号文字，没找到轮廓")
        if px.drawing_refs:
            lines.append("【加工图号 → 玻璃编号】")
            for dn, nos in list(px.drawing_refs.items())[:120]:
                lines.append(f"{dn}：{'、'.join(nos)}")
    fx = getattr(read, "features", None)
    det = getattr(read, "details", None)
    det_notes = list(getattr(det, "notes", None) or [])
    if fx is not None and (getattr(fx, "figures", None) or getattr(getattr(fx, "details", None), "notes", None)
                           or getattr(fx, "loose_dims", None)):
        # 程序按几何数出来的孔与门夹（2026-10-20 电动门）：也在散文字之前，第二层转换的骨架带着它。
        # 认出了编号表、一片都没按详图读（不在外框里、一框两张表…）时 `fx.digest_lines()` 只交那几句原因——轮廓一圈都没读出来
        # 也要摆（2026-11-09 第二轮复核：原先只在读出了轮廓时才调它，「提取文字」和给模型看的摘要里看不到没按详图读的原因）
        tag_detail_configs(read)
        lines.extend(fx.digest_lines())
    elif det_notes and not getattr(det, "pieces", None):
        # 数孔数夹那一步读坏了（`read.features` 是 None）、编号表那一层却有话要说：照 `FeatureIndex._detail_lines` 的写法摆那几句
        lines.extend("要注意：" + s for s in det_notes)
    idx = getattr(read, "sheets", None)
    if idx is not None and idx.sheets:
        from bll.dwg.pieces import load_params

        prefixes = list(load_params()["config_hint_prefixes"])
        lines.append("【每张小图】" + idx.note)
        lines.append("序号 | 图号 | 图名 | 比例 | 日期 | 项目 | 玻璃配置（图上原文） | 技术要求（图上原文）")
        for s in idx.sheets[:max_sheets]:
            lines.append(" | ".join(str(v) if v else "-" for v in (
                s.idx, s.fields.get("图号", ""), s.fields.get("图名", ""), s.fields.get("比例", ""),
                s.fields.get("日期", ""), s.fields.get("项目", ""),
                "；".join(_config_lines(s, prefixes)), " ‖ ".join(s.note_blocks))))
        if len(idx.sheets) > max_sheets:
            lines.append(f"（还有 {len(idx.sheets) - max_sheets} 张没列）")
        for c in idx.caveats:
            lines.append("要注意：" + c)
    return lines
