"""核对框读文件，借整理页与收件箱那一套读法（2026-11-04）。

用户原话：「关于核对功能，有很多读文件和图方面的问题，可以系统性的借鉴整理功能里面的读取方法」。
拿 samples 与比对组里的真文件两边各读一遍，核对框原先差在这几处（`from_files` 那一侧逐条接上）：

- **Word 里的表一张都不读**：`_read_docx` 只抽全文（「Word 里的表格结构读不出明细」），整理页
  `content._read_docx` / `_read_doc` 早就段落与表格分开读。现在 Word 的表照样能比：认得出编号、宽、高、数量的读成料单行，
  认不出的当普通表格（`split_grids`）。
- **扫描件、图片抄出来的表只看第 1 页、还要再问一次模型**：抄字（整理页「提取文字」那一步）本来就把表按「|」隔开交回来，
  原先再交给视觉模型按料单认一遍（只看第 1 页，一次几十秒）。现在先拿抄出来的表切成格子（`text_grids`）照列读
  （`split_grids`），读不出、字又像逐片明细的才照旧再按料单认一遍。
- **文字版 PDF 不是合同 / 任务单时，表格只当散文字**：整理页按版面划出来的表（`content._fill_pdf_text`）这里也用上。
- **AI 核对看不到 .doc / txt / json / RTF 的字、看不到 Word 与 PDF 上的表、看不到图纸上整理好的玻璃清单**：
  每份文件给 AI 看的正文与表从此就是整理页读出来的那一份（`BoxFile.text` / `BoxFile.grids`，`ai_review._fill_view` 取用）。
- 表格右边整列空着的几列裁掉（`table_read._trim_empty_columns`）、PDF 读之前先摆正、图纸上的玻璃参与逐片比对，在各自的模块里。
- **同一张表的下一页没有表头**（2026-11-09 武清员工尺寸表打成的 PDF：第 1 页 44 行有表头，第 2 页那 26 行没有）：
  接着上一张的列读（`column_map` 的续表），原先那一页落进普通表格、70 片只读出 44 片。

**哪一列、哪一行是什么交给 `column_map.read_grids`（2026-12-16 第四笔 B1）**：与核对框读 Excel 同一份——记下的表头照用、
没见过的问一次模型认表，每一行是一片玻璃、分组、小计、合计、附加计费还是别的问一次认行，程序照答案取数、算数、核；
附加计费与宽高没写全的玻璃一并收（同核对框读 Excel）。原先这里照表头词（编号、宽、高、数量、「玻璃宽」去掉修饰字）认列、
照「合计」「木箱」这些字认行（用户 2026-12-15「能让模型判的，就让模型判」）。

本模块只读、不碰库；问模型只经 `column_map`（函数体里 import），模型另外那几步（抄字、问方向、认图上描出来的尺寸）在
`from_files` 的函数体里，源码扫描测试钉着。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

#: 一张表至少几行几列才交出去（同 `content._pdf_tables`：两行两列以下的多半是抬头或一句话被划成了格）
_MIN_ROWS = 2
_MIN_COLS = 2


def read_content(path, got=None):
    """整理页读一份文件那一步（`bll.formats.content.read_content`，零模型、自动那条路的上限）。不抛，读不出返回 None。"""
    try:
        from bll.formats import content

        return content.read_content(Path(str(path)), known=got, automatic=True)
    except Exception as exc:  # noqa: BLE001 - 读不出就当没有，核对框照旧按原来那一份读法说
        print(f"[check.box_content] 读不了 {path}: {exc!r}", file=sys.stderr, flush=True)
        return None


def usable_grids(grids) -> list[tuple[str, list[list[str]]]]:
    """[(表名, 格子)] 里留下够大的那几张，格子一律写成字串。"""
    out: list[tuple[str, list[list[str]]]] = []
    for name, grid in grids or []:
        rows = [[("" if c is None else str(c)).strip() for c in row] for row in grid or []]
        rows = [r for r in rows if any(r)]
        if len(rows) >= _MIN_ROWS and max((len(r) for r in rows), default=0) >= _MIN_COLS:
            out.append((str(name or ""), rows))
    return out


#: 抄出来的表里不带「|」、却属于这张表的分组行：「产品名称：15mm超白钢化」（厂里订货明细、加工承揽合同的表体就这么分组）。
#: 2026-11-05 真模型跑组4 那份扫描订货明细撞到的：照「不带竖线就是表结束」切，表头一块、每一组明细各一块，一张都认不出表头
_GROUP_LINE_RE = re.compile(r"^\s*(?:产品名称|玻璃配置|产品配置|配置|品名)\s*[：:]\s*\S")
_PIPE_RE = re.compile(r"[|｜]")


def text_grids(text: str, *, prefix: str = "抄出的表") -> list[tuple[str, list[list[str]]]]:
    """抄出来的字里一段段「|」隔开的行 → 一张张表（读法同整理页补行那一道 `row_guard._text_tables`，多认一样分组行）。

    分组行（「产品名称：…」，见 `_GROUP_LINE_RE`）留在表里、不把表切断，带竖线的照竖线切成几格（「产品名称：… | 加工要求：」
    原先整行一格，配置后面拖着「| 加工要求：」，组9 截图）；空行跳过。别的不带竖线的行照旧是表的结束。"""
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    lead: list[str] = []            # 表前面紧挨着的分组行（「玻璃配置：…」写在表头上面，组7 下料单截图）
    for ln in str(text or "").splitlines():
        line = ln.strip()
        if len(_PIPE_RE.findall(line)) >= 2:
            if not cur and lead:
                cur.append(lead)
            lead = []
            cur.append([c.strip() for c in _PIPE_RE.split(line)])
        elif not line:
            continue
        elif _GROUP_LINE_RE.match(line):
            cells = [c.strip() for c in _PIPE_RE.split(line)]
            if cur:
                cur.append(cells)
            else:
                lead = cells
        elif cur:
            tables.append(cur)
            cur = []
            lead = []
        else:
            lead = []
    if cur:
        tables.append(cur)
    return usable_grids((f"{prefix}{i}", t) for i, t in enumerate(tables, start=1))


def _unique(grids) -> list[tuple[str, list[list[str]]]]:
    """表名各不相同（Word 的表与抄出来的表各自从 1 数，`column_map` 按表名认表）。"""
    out, seen = [], set()
    for name, grid in grids:
        base, n = name or "表", 1
        while name in seen or not name:
            n += 1
            name = f"{base}（{n}）"
        seen.add(name)
        out.append((name, grid))
    return out


def split_grids(grids, *, source: str, unread: list | None = None):
    """几张表分成两种：读得出逐片明细的读成一份料单，读不出的当普通表格（按某一列对齐逐列比）。

    返回 (MaterialList | None, [GenericTable], 一句中文)。同一张表只走一条路（同 AI 核对那一道「读成料单的那张表从普通表格里摘掉」）。
    照列读交 `column_map.read_grids`（文件头）：同一张表的下一页自己没有表头的接着上一张的列读（上一页最后那一组的配置也接着管），
    把同一批玻璃又写了一遍的那张不重收。`unread` 给了：想问模型认表、没问成（连不上、没配）时把原因放进去——这一趟照普通表格比，
    调用方标 `BoxFile.retry`（读取备忘不记，下一次重读；同核对框读 Excel）。
    """
    from bll.check.table_read import _from_grid  # noqa: PLC2701 - 同仓，普通表格的读法只此一份
    from bll.formats import column_map

    named = _unique(usable_grids(grids))
    if not named:
        return None, [], ""
    got = column_map.read_grids(source, named, all_fees=True, with_unsized=True)
    ml = got.ml
    if ml is None and got.unasked and unread is not None:
        unread.append(got.told or got.why)
    used = set(got.sheets) if ml is not None else set()
    tables = []
    for name, grid in named:
        if name in used:
            continue
        table = _from_grid(grid, source=source, sheet_name=name)
        if table.ok:
            tables.append(table)
    bits = []
    if ml is not None:
        ml.source_file = source
        lines = [ln for s in ml.sheets for ln in s.lines]
        partial = sum(1 for ln in lines if ln.width_mm is None or ln.height_mm is None or ln.qty is None)
        bits.append(f"料单 {len(lines)} 行" + (f"（其中 {partial} 行的宽高数量没读全）" if partial else ""))
    if tables:
        bits.append(f"普通表格 {len(tables)} 张")
    return ml, tables, "，".join(bits)


# ---------------------------------------------------------------- 图纸上的玻璃

#: 落在加工图图框里的那一片：轮廓多半是示意（`dwg/pieces._FRAME_CAVEAT`），宽高数量都不拿去比
_FRAME_HINT = "宽高以料单为准"


def _drawing_numbers_among(drawing, numbers: set[str]) -> set[str]:
    """图上读出的「玻璃编号」里哪几个其实是这张图自己的图号（2026-11-05 真跑组4 北立面撞到：加工图号 JG-BL-001…
    在图上也是一串像编号的字，有两个还落在轮廓里，被当成 25 片玻璃，跟料单一比全成了「图纸有、料单没有」）。

    **只在这张图上图号与玻璃编号混着的时候才剔**：编号图上找出来的「图号」就是玻璃编号本身（样例编号图 73 个 73 个都重），
    一律剔会把整张图剔空。混着 = 读出的编号里有的在图号单里、有的不在。
    加工详图那几片（按编号表读的，`Figure.detail` 不空）的编号**不交进来**（调用方 `drawing_pieces` 管，2026-11-09 复核 reader-13）：
    它们一进来，框外几片像图号的编号（BL-101 这种）就成了「混着」被当图号剔掉，核对里整片没了。"""
    own = {str(n).strip() for n in (getattr(drawing, "drawing_nos", None) or []) if str(n).strip()}
    numbers = {n for n in numbers if n}
    hit = numbers & own
    return hit if hit and (numbers - own) else set()


def _size(obj) -> tuple[float | None, float | None]:
    w, h = getattr(obj, "width", None), getattr(obj, "height", None)
    return (float(w), float(h)) if w is not None and h is not None else (None, None)


def drawing_pieces(drawing) -> list[dict]:
    """一张图纸上程序读出的玻璃 → [{no, width, height, qty, config}]（加工详图读出的另有 `radius` 弯钢半径、
    `alt_sizes` 异形片另几条竖边的尺寸，2026-11-09），给跨框逐片比对用。**同一个编号可以有几条**
    （图上同一个编号画了两种尺寸——组3 西安 miumiu「FX-40」926×3332 与 439×3334，比对时两种都摆出来）。

    来源两样（`bll.drawings.open_any_drawing(full=True)` 挂在图纸上的）：
    - `pieces`（`bll.dwg.pieces.PieceIndex`）：编号图的块属性、闭合轮廓里写着编号的那几片；数量 = 图上画了几次；
    - `features`（`bll.dwg.features.FeatureIndex` / 矢量图纸 PDF 的 `pdf_figures`）：按轮廓、标注读出的每一片的宽高。
    一个编号 `features` 里有就用它那几片（2026-10-28 组4 北立面：分格画的、双线的那几片它量得准）；它没写数量、
    又只有一片时，数量取 `pieces` 的。`features` 里没有的编号照 `pieces`。
    落在加工图图框里的不拿（2026-09-14：加工图上的轮廓是占位矩形，硬比会给出几十条假的尺寸差）。
    """
    from_pieces: dict[str, list[dict]] = {}
    order: list[str] = []
    px = getattr(drawing, "pieces", None)
    fx = getattr(drawing, "features", None)
    # 判「图号与玻璃编号混着」不算加工详图那几片（编号表里读的就是玻璃编号，2026-11-09 复核 reader-13），它们也恒不剔
    raw = (list(getattr(px, "pieces", None) or []) + list(getattr(px, "labels_only", None) or [])
           + [f for f in (getattr(fx, "figures", None) or []) if getattr(f, "detail", None) is None])
    skip = _drawing_numbers_among(drawing, {str(getattr(p, "glass_no", "") or "").strip() for p in raw})
    for p in list(getattr(px, "pieces", None) or []) + list(getattr(px, "labels_only", None) or []):
        no = str(getattr(p, "glass_no", "") or "").strip()
        if not getattr(p, "is_glass", True) or not no or no in skip:
            continue
        if any(_FRAME_HINT in str(f) for f in (getattr(p, "flags", None) or [])):
            continue
        w, h = _size(p)
        qty = getattr(p, "qty", None)
        if no not in from_pieces and no not in order:
            order.append(no)
        from_pieces.setdefault(no, []).append({"no": no, "width": w, "height": h,
                                               "qty": int(qty) if qty is not None else None,
                                               "config": str(getattr(p, "config", "") or "")})
    from_figures: dict[str, list[dict]] = {}
    for f in getattr(fx, "figures", None) or []:
        no = str(getattr(f, "glass_no", "") or "").strip()
        if not no or (no in skip and getattr(f, "detail", None) is None):
            continue
        if no not in order:
            order.append(no)
        w, h = _size(f)
        qty = getattr(f, "qty", None)
        item = {"no": no, "width": w, "height": h, "qty": int(qty) if qty is not None else None, "config": ""}
        radius = getattr(f, "radius", None)
        if radius:
            item["radius"] = float(radius)       # 加工详图上的弯钢半径（2026-11-09 武清），料单写了半径就比
        detail = getattr(f, "detail", None)
        if detail is not None and w is not None and getattr(f, "shape", "") == "异形":
            # 异形片几条竖边长短不一（平行四边形的栏板 1141.2 / 1142.9）：员工取哪条的都有，几条都认
            item["alt_sizes"] = [(w, float(v)) for v in (getattr(detail, "heights", None) or [])
                                 if h is None or abs(float(v) - h) > 1e-6]
        from_figures.setdefault(no, []).append(item)
    out: list[dict] = []
    for no in order:
        figs = from_figures.get(no)
        pcs = from_pieces.get(no) or []
        if not figs:
            out.extend(pcs)
            continue
        if len(figs) == 1 and figs[0]["qty"] is None and pcs:
            counted = [p["qty"] for p in pcs if p["qty"] is not None]
            figs[0]["qty"] = sum(counted) if counted else None
        for f in figs:
            if not f["config"] and pcs:
                f["config"] = pcs[0]["config"]
        out.extend(figs)
    return out
