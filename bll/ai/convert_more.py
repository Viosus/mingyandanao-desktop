"""对话里 `convert_file` 补上的几种出口：照原样排版 / 玻璃尺寸统计（立面图）/ 图纸清单（2026-10-14）/
玻璃尺寸表（加工图，2026-11-09）。

由来
----
用户 2026-10-14 要明言AI 能用应用里所有的功能。对话里的 `convert_file`（`bll/ai/file_tools.py`）
原先只有 text / excel / pdf / word / images 五种目标外加厂里那几种单据版式，整理页里有、对话里没有的
是这几条出口（2026-10-14 三条，2026-11-09 补成四种）。主会话在 `convert_file` 里按 `layout` 的值（`same` / `glass_takeoff` / `drawing_sheets` /
`detail_takeoff`）分派到这里的函数（或 `run`）。2026-11-09 复核 critic-5：用户「往后需要直接根据图纸出表」，
整理页新加的「玻璃尺寸表（加工图）」（`bll/formats/detail_takeoff`）对话里原先做不到，补成第四种。

定位
----
本模块**一行转换逻辑都不写**，只做三件事：前置条件（与整理页同一套口径）、产物命名、交回登记后的
file_id。转换本身调整理页那四条出口（照原样排版 / 玻璃尺寸统计 / 图纸清单 / 玻璃尺寸表 `detail_takeoff`）实际调用的 bll 函数：

- 照原样排版 → `bll.formats.pdf_excel.export_pdf_same_xlsx`（整理页 `_pdf_same`；扫描页交给视觉模型
  认字在它里面，`pdf_excel_scan`）；
- 玻璃尺寸统计 → `bll.formats.glass_takeoff.export_takeoff_xlsx`（整理页 `_TakeoffWorker`，含
  qwen 看部位与待确认那一步 `review_with_ai`）；
- 图纸清单 → `bll.formats.drawing_sheets.export_sheet_index_xlsx`（整理页 `_SheetIndexWorker`）；
- 玻璃尺寸表（加工图）→ `bll.formats.detail_takeoff.export_detail_takeoff_xlsx`（整理页 `_export_detail_takeoff`；
  零模型，收显示名 `names=`，由它自己登记 converted，同立面图统计）。

口径
----
1. **前置条件照整理页**：照原样排版一次只收一份 PDF（`_convert_blocked`：「照原样排版只转 PDF」
   「这一条一次只转一份」）；立面图统计与图纸清单收一份或几份，但**每一份都得是 CAD 图纸**
   （DWG / DXF，`sniff` 判出 drawing；矢量图纸 PDF 不算，整理页也不走这两条）——整理页上是
   「主文件是图纸，或框里全是图纸」才走，混着别的文件就不走。判档一律按内容（`formats.sniff`），
   后缀一个字都不看。不满足就回一句原因，不出文件。
2. **产物按库里的名字命名，不按缓存路径**（同 `file_tools.Got` 的口径：云端取回的缓存按内容寻址，
   照它命名产物就叫「841eccaf…_照原样_….xlsx」）。不只文件名：图纸清单的「来源文件」一列、几份立面图
   一起统计时立面名前面那截、说明页列的文件名、读不了时那句「X：原因」，bll 都是拿**传进去的路径的
   文件名**写的。所以图纸那两条先在 `<data_root>/cache/ai_convert/` 下给每份文件做一个**按库里名字
   起名的硬链接**（跨盘就复制一份），把它交给 bll，用完删掉。后缀按内容给（DWG 头 `AC1` 给 .dwg，
   否则 .dxf）——`resolve_dxf_path` 见后缀是 .dxf 就当 DXF 读，库里名字的后缀写错会让一张 DWG 读不了。
   DWG 转 DXF 的缓存按内容 sha 命名（2026-10-04），换个名字照样命中，不会多转一遍。
3. **登记照整理页那一码**：照原样排版 `pdf_excel.DOC_KIND`（= converted）、立面图统计 converted、
   图纸清单 drawing_sheets——都不是 export（交付阶段数的是 export，转一份就把交付判成 done 是
   2026-09-16 修过的毛病）。立面图统计与图纸清单由 bll 自己登记（同一份代码），这里按 src_path 回查
   file_id。照原样排版的出口**不认 out_path**（名字写死成 `<原件名>_照原样_<时间>.xlsx`），所以它
   不带库连接跑、跑完挪到要的位置、再用同一个 `register_export` 与同一个码登记——登记函数与码都是
   整理页那一份，只是先后挪了一下。
4. **能停**：`should_stop` 原样交给认它的出口（照原样排版、立面图统计：停下不写半截文件）。
   照原样排版跑完之后才按的停：文件那时还没登记，删掉、不出。**图纸清单的出口不认 should_stop**
   （整理页上它也停不下来），这里只在开跑之前看一次；跑起来之后按停，文件照样出来、也照样交回（已登记，
   是一份完整的清单，不是半截）。
5. **bll 回来的那句话原样交回**：立面图统计里「其中 N 块缺宽或高，没算面积」、图纸清单里那几句——
   一个字不吞。（2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒——照原样排版里「字是视觉模型认的，
   需人工核对」那句由 bll 那边不再说；这里 `PRECONDITIONS` 里同类的半句也删了。）
6. 铁律 6：异常类名与堆栈只进 stderr；铁律 9：不 import ui；铁律 12：交回的话只说结果与原因。
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

#: 对话里 `convert_file` 的 layout 值 → 说给人听的名字（与整理页第二个框里那一条同名）。
#: 「玻璃尺寸表（加工图）」2026-11-09 补进来（复核 critic-5：用户「往后需要直接根据图纸出表」，整理页有这一条、对话里原先没有）
LAYOUTS = {
    "same": "照原样排版",
    "glass_takeoff": "玻璃尺寸统计（立面图）",
    "drawing_sheets": "图纸清单（玻璃 / 小图 / 图号对照）",
    "detail_takeoff": "玻璃尺寸表（加工图）",
}

#: 每一种收什么（写进工具描述给模型看）。与下面 `_need_*` 那几道闸门说的是同一件事
PRECONDITIONS = {
    "same": "一份 PDF（文字版、扫描件都行）",
    "glass_takeoff": "一份或几份 DWG / DXF 幕墙立面图（几份一起出一份统计）",
    "drawing_sheets": "一份或几份 DWG / DXF 图纸（加工图与编号图一起给，图号对照才对得上）",
    "detail_takeoff": "一份或几份 DWG / DXF 加工图（插件出的一片一张详图，一份图纸一张工作表）",
}

#: 产物的名字。与几条出口自己的命名同一个样子（没给 out_path 时它们就这么起名），
#: 只是 {stem} 换成库里的名字
_PRODUCT_NAMES = {
    "same": "{stem}_照原样_{stamp}.xlsx",
    "glass_takeoff": "玻璃尺寸统计_{stem}_{stamp}.xlsx",
    "drawing_sheets": "图纸清单_{stem}_{stamp}.xlsx",
    "detail_takeoff": "玻璃尺寸表_{stem}_{stamp}.xlsx",
}

#: 开跑之前就按了停（图纸清单那条也用它：它自己没有停下这一说）
STOPPED = "已停下来了，这一次没有出文件。"
#: 照原样排版的停下那句（与 `pdf_excel.export_pdf_same_xlsx` 同一句）
_STOPPED_SAME = "已停下，这一次没有出文件。"
_NO_EXPORT_DIR = "导出目录建不出来，这一次没有转。"
_NOT_REGISTERED = "　这份产物没登记进档案。"
_NO_DB = "　这份产物没登记进档案（没有数据库连接）。"

#: Windows 文件名里不许出现的字符
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
#: 名字最长留这么多字（库里的名字偶尔很长，加上前后缀与时间戳别顶穿路径上限）
_STEM_MAX = 80


# ---------------------------------------------------------------- 命名

def _stem_of(name: str) -> str:
    stem = _BAD_CHARS.sub("_", Path(str(name or "")).stem).strip().rstrip(".")
    return stem[:_STEM_MAX] or "转换"


def _stem(names: list[str]) -> str:
    """产物文件名里那一截：一份用它的名字，几份用第一份加份数（同 `file_tools.Got.stem`）。"""
    first = _stem_of(names[0]) if names else "转换"
    return first if len(names) <= 1 else f"{first}等{len(names)}份"


def product_path(names: list[str], layout: str) -> Path | None:
    """这一种出口的产物落哪儿、叫什么：`<data_root>/exports/` 下，按库里的名字起名。

    名字的样子与四条出口自己起的一样（`<名>_照原样_<时间>.xlsx` / `玻璃尺寸统计_<名>_<时间>.xlsx` /
    `图纸清单_<名>_<时间>.xlsx` / `玻璃尺寸表_<名>_<时间>.xlsx`（`detail_takeoff`））。导出目录建不出来返回 None
    （同 `file_tools._product_path`）。`layout` 不是这四种（`same` / `glass_takeoff` / `drawing_sheets` / `detail_takeoff`）
    之一是调用方写错了，抛 ValueError。
    """
    if layout not in _PRODUCT_NAMES:
        raise ValueError(f"不认识的出口：{layout}")
    from bll import clock
    from bll.exports import export_root

    try:
        root = Path(export_root())
    except OSError:
        return None
    return root / _PRODUCT_NAMES[layout].format(stem=_stem(list(names)), stamp=clock.stamp())


def _pair(paths, names) -> tuple[list[str], list[str]]:
    """路径与名字一一对上；名字缺了用路径的文件名顶（总比没有强）。"""
    paths = [str(p) for p in (paths or []) if str(p).strip()]
    names = [str(n) for n in (names or [])]
    out = []
    for i, p in enumerate(paths):
        n = names[i].strip() if i < len(names) else ""
        out.append(n or Path(p).name)
    return paths, out


# ---------------------------------------------------------------- 前置条件

def _what(name: str, got) -> str:
    if got.kind == "unknown":
        return f"「{name}」认不出是什么文件"
    return f"「{name}」是{got.zh}"


def _missing(paths: list[str], names: list[str]) -> str:
    gone = [n for p, n in zip(paths, names) if not Path(p).is_file()]
    return ("找不到文件：" + "、".join(gone)) if gone else ""


def _need_one_pdf(paths: list[str], names: list[str]) -> str:
    """照原样排版的闸门（整理页 `_convert_blocked` 那两句）。返回空串 = 放行。"""
    from bll.formats.sniff import sniff

    if not paths:
        return "没有选中任何文件。"
    if len(paths) > 1:
        return f"给了 {len(paths)} 份文件，照原样排版一次只转一份。"
    why = _missing(paths, names)
    if why:
        return why
    got = sniff(paths[0])
    if not got.is_pdf:
        return f"{_what(names[0], got)}，照原样排版只转 PDF。"
    return ""


def _need_drawings(paths: list[str], names: list[str], what: str) -> str:
    """立面图统计 / 图纸清单的闸门：一份或几份，每一份都得是 CAD 图纸。返回空串 = 放行。"""
    from bll.formats.sniff import sniff

    if not paths:
        return "没有选中任何图纸文件。"
    why = _missing(paths, names)
    if why:
        return why
    bad = []
    for p, n in zip(paths, names):
        got = sniff(p)
        if got.kind != "drawing":
            bad.append(_what(n, got))
    if bad:
        return "、".join(bad) + f"，{what}只读 CAD 图纸（DWG / DXF）。"
    return ""


def _stopped(should_stop) -> bool:
    try:
        return bool(should_stop is not None and should_stop())
    except Exception:  # noqa: BLE001 - 停止回调本身坏了不该把转换弄崩，当没按
        return False


# ---------------------------------------------------------------- 按库里名字起名的替身

def _alias_root() -> Path:
    from bll.config import data_path

    try:
        root = data_path("cache", "ai_convert")
        root.mkdir(parents=True, exist_ok=True)
        return root
    except OSError:
        return Path(tempfile.gettempdir())


def _drawing_ext(path: str) -> str:
    """按内容给后缀：DWG 头是 `AC1`，别的（文本 / 二进制 DXF）给 .dxf。"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(6)
    except OSError:
        return Path(path).suffix or ".dxf"
    return ".dwg" if head.startswith(b"AC1") else ".dxf"


@contextmanager
def _named_copies(paths: list[str], names: list[str]):
    """给每份图纸做一个按库里名字起名的硬链接（跨盘复制），交给 bll，用完删掉（见文件头口径 2）。"""
    tmp = Path(tempfile.mkdtemp(prefix="convert_", dir=str(_alias_root())))
    try:
        out: list[str] = []
        used: set[str] = set()
        for p, n in zip(paths, names):
            ext = _drawing_ext(p)
            stem = _stem_of(n)
            fn, k = stem + ext, 2
            while fn.casefold() in used:
                fn, k = f"{stem}({k}){ext}", k + 1
            used.add(fn.casefold())
            dst = tmp / fn
            try:
                os.link(p, dst)
            except OSError:
                shutil.copyfile(p, dst)
            out.append(str(dst))
        yield out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 登记

def _file_id_of(conn, path: str) -> int | None:
    """bll 登记过的产物在 files 里的编号（按 src_path 回查，同 `file_tools._registered_id`）。"""
    if conn is None or not path:
        return None
    try:
        row = conn.execute("SELECT id FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
                           (str(Path(path)),)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 查不着就当没登记，不把成功的转换说成失败
        print(f"[convert_more] 回查产物编号失败: {exc!r}", file=sys.stderr, flush=True)
        return None
    if row is None:
        return None
    try:
        return int(row["id"])
    except (TypeError, KeyError, IndexError):
        return int(row[0])


def _db_note(conn, fid: int | None) -> str:
    if conn is None:
        return _NO_DB
    return "" if fid else _NOT_REGISTERED


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- 四条出口（照原样排版 / 玻璃尺寸统计 / 图纸清单 / 玻璃尺寸表）

def same_layout(conn: sqlite3.Connection | None, paths: list[str], names: list[str], *,
                out_path: str | Path | None = None, should_stop=None,
                progress=None) -> tuple[str, str, int | None]:
    """一份 PDF → 版面、字体照原样的 Excel（整理页「转 Excel · 照原样排版」）。

    返回 (产物路径或空串, 一句结果, 登记后的 file_id 或 None)。不抛。
    """
    paths, names = _pair(paths, names)
    why = _need_one_pdf(paths, names)
    if why:
        return "", why, None
    if _stopped(should_stop):
        return "", _STOPPED_SAME, None
    dest = Path(out_path) if out_path else product_path(names, "same")
    if dest is None:
        return "", _NO_EXPORT_DIR, None
    try:
        from bll.formats import pdf_excel

        # 不带库连接：这条出口不认 out_path，产物先按它自己的名字落下，挪好了再登记（文件头口径 3）
        made, said = pdf_excel.export_pdf_same_xlsx(paths[0], conn=None, progress=progress,
                                                    should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进 stderr，交回人话（铁律 6）
        print(f"[convert_more] 照原样排版出错: {exc!r}", file=sys.stderr, flush=True)
        return "", "照原样排这份 PDF 时出错了。", None
    if not made:
        return "", said or "这一次没转出文件来。", None
    made_p = Path(made)
    if _stopped(should_stop):
        _unlink(made_p)          # 还没登记：删掉就等于没出
        return "", _STOPPED_SAME, None
    final = made_p
    try:
        if os.path.normcase(str(made_p.resolve())) != os.path.normcase(str(dest.resolve())):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(made_p), str(dest))
            final = dest
    except OSError as exc:
        _unlink(made_p)
        return "", f"存不下这份 Excel：{exc.strerror or '写不进去'}。", None
    said = (said or "").replace(made_p.name, final.name)
    fid = None
    if conn is not None:
        from bll.store.stores import register_export

        fid = register_export(conn, str(final), doc_kind=pdf_excel.DOC_KIND)
    return str(final), said + _db_note(conn, fid), fid


def glass_takeoff(conn: sqlite3.Connection | None, paths: list[str], names: list[str], *,
                  out_path: str | Path | None = None, should_stop=None,
                  progress=None) -> tuple[str, str, int | None]:
    """一份或几份 DWG / DXF 立面图 → 玻璃尺寸统计 Excel（程序读数，qwen 只看部位与待确认）。

    返回 (产物路径或空串, 一句结果, 登记后的 file_id 或 None)。不抛。
    """
    from bll.formats import glass_takeoff as G

    paths, names = _pair(paths, names)
    why = _need_drawings(paths, names, "玻璃尺寸统计")
    if why:
        return "", why, None
    if _stopped(should_stop):
        return "", G.STOPPED, None
    dest = Path(out_path) if out_path else product_path(names, "glass_takeoff")
    if dest is None:
        return "", _NO_EXPORT_DIR, None
    try:
        with _named_copies(paths, names) as alias:
            made, said = G.export_takeoff_xlsx(alias if len(alias) > 1 else alias[0], conn=conn,
                                               out_path=dest, progress=progress,
                                               should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进 stderr，交回人话（铁律 6）
        print(f"[convert_more] 玻璃尺寸统计出错: {exc!r}", file=sys.stderr, flush=True)
        return "", "这份图纸没统计出来。", None
    if not made:
        return "", said or "这份图纸没统计出来。", None
    fid = _file_id_of(conn, made)
    return made, said + _db_note(conn, fid), fid


def drawing_sheets(conn: sqlite3.Connection | None, paths: list[str], names: list[str], *,
                   out_path: str | Path | None = None, should_stop=None,
                   progress=None) -> tuple[str, str, int | None]:
    """一份或几份 DWG / DXF → 「玻璃清单 + 每张小图 + 图号对照」Excel（整理页图纸转 Excel 的缺省那条）。

    出口不认 should_stop：只在开跑之前看一次（文件头口径 4）。`progress` 收下不用（出口没有进度）。
    返回 (产物路径或空串, 一句结果, 登记后的 file_id 或 None)。不抛。
    """
    paths, names = _pair(paths, names)
    why = _need_drawings(paths, names, "图纸清单")
    if why:
        return "", why, None
    if _stopped(should_stop):
        return "", STOPPED, None
    dest = Path(out_path) if out_path else product_path(names, "drawing_sheets")
    if dest is None:
        return "", _NO_EXPORT_DIR, None
    try:
        from bll.formats.drawing_sheets import export_sheet_index_xlsx

        with _named_copies(paths, names) as alias:
            made, said = export_sheet_index_xlsx(alias if len(alias) > 1 else alias[0],
                                                 conn=conn, out_path=dest)
    except Exception as exc:  # noqa: BLE001 - 细节进 stderr，交回人话（铁律 6）
        print(f"[convert_more] 图纸清单出错: {exc!r}", file=sys.stderr, flush=True)
        return "", "这份图纸没整理出清单。", None
    if not made:
        return "", said or "这份图纸没整理出清单。", None
    fid = _file_id_of(conn, made)
    return made, said + _db_note(conn, fid), fid


def detail_takeoff(conn: sqlite3.Connection | None, paths: list[str], names: list[str], *,
                   out_path: str | Path | None = None, should_stop=None,
                   progress=None) -> tuple[str, str, int | None]:
    """一份或几份 DWG / DXF 加工图（一片一张的详图）→ 员工那张玻璃尺寸表 Excel（整理页「转 Excel · 玻璃尺寸表（加工图）」，零模型，
    2026-11-09 复核 critic-5）。出口 `bll.formats.detail_takeoff.export_detail_takeoff_xlsx` 收显示名（`names=`），工作表名、说明页、
    产物名照库里的名字写；替身照旧按内容给后缀（库里名字的后缀写错不至于让一张 DWG 读不了）。能停（出口认 should_stop，停下不写半截文件）。
    返回 (产物路径或空串, 一句结果, 登记后的 file_id 或 None)。不抛。
    """
    from bll.formats import detail_takeoff as DT

    paths, names = _pair(paths, names)
    why = _need_drawings(paths, names, "玻璃尺寸表")
    if why:
        return "", why, None
    if _stopped(should_stop):
        return "", DT.STOPPED, None
    # 没点名落在哪：交给出口自己起名——它收显示名，名字的样子同 `_PRODUCT_NAMES` 那一条，撞上已有的文件接「_2」
    # （`exports.fresh_path`，同名同秒转两次不盖掉前一份，2026-11-09 复核 takeoff-9）
    dest = Path(out_path) if out_path else None
    try:
        with _named_copies(paths, names) as alias:
            made, said = DT.export_detail_takeoff_xlsx(alias if len(alias) > 1 else alias[0], conn=conn,
                                                       out_path=dest, names=names, progress=progress,
                                                       should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进 stderr，交回人话（铁律 6）
        print(f"[convert_more] 玻璃尺寸表出错: {exc!r}", file=sys.stderr, flush=True)
        return "", "这份加工图没出成玻璃尺寸表。", None
    if not made:
        return "", said or "这份加工图没出成玻璃尺寸表。", None
    fid = _file_id_of(conn, made)
    return made, said + _db_note(conn, fid), fid


_HANDLERS = {"same": same_layout, "glass_takeoff": glass_takeoff, "drawing_sheets": drawing_sheets,
             "detail_takeoff": detail_takeoff}


def run(layout: str, conn, paths: list[str], names: list[str], *,
        out_path: str | Path | None = None, should_stop=None,
        progress=None) -> tuple[str, str, int | None]:
    """按 layout 分派到上面四种之一（`same` / `glass_takeoff` / `drawing_sheets` / `detail_takeoff`）。layout 不认识回一句话、
    不出文件（不抛）。"""
    fn = _HANDLERS.get(str(layout or "").strip())
    if fn is None:
        return "", ("这一条只认：" + "、".join(f"{k}（{v}）" for k, v in LAYOUTS.items())
                    + f"。收到的是「{layout}」。"), None
    return fn(conn, paths, names, out_path=out_path, should_stop=should_stop, progress=progress)
