"""核对框读文件，借整理页与收件箱那一套读法（2026-11-04）。

用户原话：「关于核对功能，有很多读文件和图方面的问题，可以系统性的借鉴整理功能里面的读取方法」。
拿 samples 与比对组里的真文件两边各读一遍，核对框原先差在这几处（`from_files` 那一侧逐条接上）：

- **Word 里的表一张都不读**：`_read_docx` 只抽全文（「Word 里的表格结构读不出明细」），整理页
  `content._read_docx` / `_read_doc` 早就段落与表格分开读。现在 Word 的表照样能比：认得出编号、宽、高、数量的读成料单行，
  认不出的当普通表格（`split_grids`）。
- **扫描件、图片抄出来的表只看第 1 页、还要再问一次模型**：抄字（整理页「提取文字」那一步）本来就把表按「|」隔开交回来，
  原先再交给视觉模型按料单认一遍（只看第 1 页，一次几十秒）。现在先拿抄出来的表由程序认
  （`text_grids` + `split_grids`，表头的认法同整理页补行那一道 `row_guard`），程序认不出、字又像逐片明细的才照旧再问一次。
- **文字版 PDF 不是合同 / 任务单时，表格只当散文字**：整理页按版面划出来的表（`content._fill_pdf_text`）这里也用上。
- **AI 核对看不到 .doc / txt / json / RTF 的字、看不到 Word 与 PDF 上的表、看不到图纸上整理好的玻璃清单**：
  每份文件给 AI 看的正文与表从此就是整理页读出来的那一份（`BoxFile.text` / `BoxFile.grids`，`ai_review._fill_view` 取用）。
- 表格右边整列空着的几列裁掉（`table_read._trim_empty_columns`）、PDF 读之前先摆正、图纸上的玻璃参与逐片比对，在各自的模块里。
- **同一张表的下一页没有表头**（2026-11-09 武清员工尺寸表打成的 PDF：第 1 页 44 行有表头，第 2 页那 26 行没有）：
  `split_grids` 把紧跟着、列数一样、自己没有表头的那张接着用上一张的表头读，原先那一页落进普通表格、70 片只读出 44 片。
  「弯钢半径」那一列也照读（认法同读 Excel 料单那一份）。

本模块零模型、只读、不碰库（同 `from_files` 的口径）；模型那几步（抄字、问方向、认图上描出来的尺寸）在 `from_files`
的函数体里，源码扫描测试钉着。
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
#: 一格里写着「宽 × 高」两个数（抄字时两格并成了一格）
_PAIR_IN_CELL_RE = re.compile(r"\d\s*[×xX*＊]\s*\d")


def text_grids(text: str, *, prefix: str = "抄出的表") -> list[tuple[str, list[list[str]]]]:
    """抄出来的字里一段段「|」隔开的行 → 一张张表（读法同整理页补行那一道 `row_guard._text_tables`，多认一样分组行）。

    分组行（「产品名称：…」，见 `_GROUP_LINE_RE`）留在表里、当一格一行，不把表切断；空行跳过。别的不带竖线的行照旧是表的结束。"""
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    lead: list[str] = []            # 表前面紧挨着的分组行（「玻璃配置：…」写在表头上面，组7 下料单截图）
    for ln in str(text or "").splitlines():
        line = ln.strip()
        if len(_PIPE_RE.findall(line)) >= 2:
            if not cur and lead:
                cur.extend([g] for g in lead)
            lead = []
            cur.append([c.strip() for c in _PIPE_RE.split(line)])
        elif not line:
            continue
        elif _GROUP_LINE_RE.match(line):
            if cur:
                cur.append([line])
            else:
                lead = [line]
        elif cur:
            tables.append(cur)
            cur = []
            lead = []
        else:
            lead = []
    if cur:
        tables.append(cur)
    return usable_grids((f"{prefix}{i}", t) for i, t in enumerate(tables, start=1))


def _compact(text) -> str:
    import unicodedata

    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text if text is not None else "")))


#: 表头前面常带的修饰字（「玻璃宽」「成品宽度(mm)」「下料高」），去掉之后再认（2026-11-05 真跑组7 下料单截图撞到）
_HEAD_PREFIX_RE = re.compile(r"^(?:玻璃|成品|实际|下料)")


def _map_cell(text: str, cols: dict, c: int) -> None:
    """一格表头归到哪一列：先照整理页那一份认（`piece_table._map_header_cell`，那一份给整理页读 Excel 用、故意收得紧，这里不改它）；
    认不出再去掉「玻璃 / 成品 / 实际 / 下料」这几个字认一次；「玻璃编码」「编码」当编号。只在核对框读抄出来的、Word / PDF 上的表时用。"""
    from bll.parsers.piece_table import _map_header_cell  # noqa: PLC2701

    before = len(cols)
    _map_header_cell(text, cols, c)
    if len(cols) != before:
        return
    bare = _HEAD_PREFIX_RE.sub("", text)
    if bare and bare != text:
        _map_header_cell(bare, cols, c)
        if len(cols) != before:
            return
    if text.endswith("编码") and len(text) <= 6:
        cols.setdefault("glass_no", c)


def _header_of(grid: list[list[str]]):
    """(明细从哪一行起, 编号那一列, 列位, 表头有几格)；认不出编号、高、宽、数量就 None。

    认法同整理页补行那一道（`row_guard._header`，`piece_table._map_header_cell`），**多认一种两行的表头**：高度、宽度写在
    下一行（压在合并的「规格」底下，厂里订货明细就这样——`piece_table._locate_header` 读 Excel 时也认这一种）。"""
    from bll.parsers.piece_table import POSITION_HEADERS  # noqa: PLC2701

    for r, row in enumerate(grid[:12]):
        texts = [_compact(c) for c in row]
        if not any(t.endswith(("编号", "编码")) or t in POSITION_HEADERS or t == "标识" for t in texts if t):
            continue
        cols: dict[str, int] = {}
        for c, t in enumerate(texts):
            if t:
                _map_cell(t, cols, c)
        width = len(row)
        start = r + 1
        if ("height_mm" not in cols or "width_mm" not in cols) and r + 1 < len(grid):
            sub: dict[str, int] = {}
            for c, t in enumerate(_compact(x) for x in grid[r + 1]):
                if t:
                    _map_cell(t, sub, c)
            took = False
            for key in ("height_mm", "width_mm"):
                if key not in cols and key in sub:
                    cols[key] = sub[key]
                    took = True
            if took:
                start = r + 2
                width = max(width, len(grid[r + 1]))
        no_col = cols.get("mark", cols.get("glass_no", cols.get("glass_no_alt")))
        if no_col is None or not {"height_mm", "width_mm", "qty"} <= set(cols):
            continue
        return start, no_col, cols, width
    return None


def _read_pieces(grid: list[list[str]], *, sheet: str, head=None, group: str = ""):
    """一张表里的逐片明细 → (MaterialSheet | None, 没读全的行数, 表尾那一组的配置)。

    **一个格子不猜**：要用的那几格（编号、宽、高、数量、单价）有一格这一行里没有，或者宽、高那一格写着两个数
    （抄字时两格并成了一格：「1200 × 1800」），这一行宽高数量一概不填、只留编号——照填就是把数量当高度；
    读不出数的格子也空着（铁律 3）。行尾少几格（最后的「备注」空着没抄）不算对不上。
    分组行「产品名称：…」给它下面那几行当配置（表上没有配置那一列时）。编号照原样留，比对时再归一。
    表上有「弯钢半径」那一列的照读（「R1578」「R=1578」，认法同读 Excel 料单那一份，2026-11-09 武清员工尺寸表打成的 PDF）。

    `head` 给了就照它读（同一张表的下一页：自己没有表头，接着用上一页的表头，见 `split_grids`），这时表从第 0 行起；
    `group` 是上一页最后那一组的分组配置（「产品名称：…」写在上一页、这一页接着是那一组的明细）。"""
    from bll.formats.row_guard import DELETE_MARK_RE, _TOTAL_RE, _first_num  # noqa: PLC2701
    from bll.parsers.extra_rows import fee_like
    from bll.parsers.piece_table import side_cols
    from schemas.order import MaterialLine, MaterialSheet

    if head is None:
        head = _header_of(grid)
        if head is None:
            return None, 0, group
    start, no_col, cols, _width = head
    need = [cols[k] for k in ("height_mm", "width_mm", "qty", "unit_price") if k in cols] + [no_col]
    lines: list[MaterialLine] = []
    partial = 0
    for row in grid[:start]:
        if len(row) == 1 and _GROUP_LINE_RE.match(str(row[0])):
            group = re.split(r"[：:]", str(row[0]), maxsplit=1)[-1].strip()

    def cell(row, key):
        col = cols.get(key)
        return str(row[col]).strip() if col is not None and col < len(row) else ""

    def side(row, key):
        """宽 / 高：表头写着「宽1、宽2…」时取几格里最大的（`piece_table.side_cols`，2026-11-24），别的就是那一格。"""
        nums = [v for c in side_cols(cols, key) if c < len(row) and (v := _first_num(str(row[c]).strip())) is not None]
        return max(nums) if nums else None

    for row in grid[start:]:
        if len(row) == 1 and _GROUP_LINE_RE.match(str(row[0])):
            group = re.split(r"[：:]", str(row[0]), maxsplit=1)[-1].strip()
            continue
        raw_no = DELETE_MARK_RE.sub("", str(row[no_col]) if no_col < len(row) else "").strip()
        if not raw_no or _TOTAL_RE.search("".join(str(c) for c in row[:2])):
            continue
        if not re.search(r"\d", raw_no):
            continue
        aligned = max(need) < len(row) and not any(
            _PAIR_IN_CELL_RE.search(cell(row, k)) for k in ("height_mm", "width_mm"))
        w = side(row, "width_mm") if aligned else None
        h = side(row, "height_mm") if aligned else None
        if w is None and h is None and fee_like(raw_no):
            continue            # 「木箱2个」「成品打孔共计36个」是附加计费，不是一片玻璃（2026-11-24，`extra_rows.fee_like`）
        q = _first_num(cell(row, "qty")) if aligned else None
        price = _first_num(cell(row, "unit_price")) if aligned and "unit_price" in cols else None
        if w is None or h is None or q is None:
            partial += 1
        config = DELETE_MARK_RE.sub("", cell(row, "config")).strip() if aligned and "config" in cols else ""
        radius = _radius_text(cell(row, "radius")) if aligned and "radius" in cols else None
        lines.append(MaterialLine(
            seq=len(lines) + 1, glass_no=raw_no, product_config=config or group,
            width_mm=w, height_mm=h, qty=int(q) if q is not None and float(q).is_integer() else None,
            unit_price=price, radius_mm=radius))
    if not lines:
        return None, 0, group
    return MaterialSheet(sheet_name=sheet, lines=lines), partial, group


def _radius_text(text: str) -> float | None:
    """「弯钢半径」那一格的字 → 半径（同读 Excel 料单的 `piece_table._radius`：「R1578」「R=1578」「1578mm」照认，
    「Φ1578」是直径不认，0 和负数当没写）。"""
    import unicodedata

    from bll.parsers.piece_table import _DIAMETER_RE, _RADIUS_TEXT_RE  # noqa: PLC2701 - 认法只此一份

    compact = re.sub(r"[,\s]", "", unicodedata.normalize("NFKC", str(text or "")))
    if not compact or _DIAMETER_RE.match(compact):
        return None
    m = _RADIUS_TEXT_RE.match(compact)
    got = float(m.group(1)) if m else None
    return got if got is not None and got > 0 else None


def split_grids(grids, *, source: str):
    """几张表分成两种：认得出逐片明细的读成一份料单，认不出的当普通表格（按某一列对齐逐列比）。

    返回 (MaterialList | None, [GenericTable], 一句中文)。同一张表只走一条路（同 AI 核对那一道「读成料单的那张表从普通表格里摘掉」）。

    **同一张表的下一页**（2026-11-09 武清员工尺寸表打成的 PDF，第 2 页那 26 行没有表头）：紧跟在一张认出了逐片明细的表后面、
    列数与它的表头一样、自己又认不出表头的那一张，接着用上一张的表头读（上一页最后那一组的「产品名称：…」也接着管）；
    这样读出来一行宽高都没有的不算（只是恰好一样宽的另一张表），照旧当普通表格。原先这一页落进普通表格，70 片只读出 44 片。
    「一样宽」比的是上一张表里最宽的那一行，不只是表头（2026-12-08 信义 7 页外协单：表头抄成 10 格、明细行末尾多一格「BT11A」
    是 11 格，后几页 11 格接不上，328 片只读出第 1 页 43 片；同一份文件另一遍表头抄成 11 格就全接上了）。
    """
    from bll.check.table_read import _from_grid  # noqa: PLC2701 - 同仓，表头认法只此一份
    from schemas.order import MaterialList

    sheets = []
    partial = 0
    tables = []
    prev = None          # 上一张读成逐片明细的表：(表头, 表尾那一组的配置, 那张表最宽一行几格)；中间隔了别的表就作废
    for name, grid in usable_grids(grids):
        head = _header_of(grid)
        sheet = None
        widest = max(len(r) for r in grid)
        if head is not None:
            sheet, short, group = _read_pieces(grid, sheet=name, head=head)
        elif prev is not None and widest in (prev[0][3], prev[2]):
            _start, no_col, cols, width = prev[0]
            sheet, short, group = _read_pieces(grid, sheet=name, head=(0, no_col, cols, width), group=prev[1])
            if sheet is not None and not any(ln.width_mm is not None and ln.height_mm is not None
                                             for ln in sheet.lines):
                sheet = None
            head = prev[0]
        if sheet is not None:
            sheets.append(sheet)
            partial += short
            prev = (head, group, max(widest, prev[2] if prev is not None and head is prev[0] else 0))
            continue
        prev = None
        table = _from_grid(grid, source=source, sheet_name=name)
        if table.ok:
            tables.append(table)
    ml = None
    bits = []
    if sheets:
        ml = MaterialList(source_file=source, sheets=sheets,
                          has_price=any(ln.unit_price is not None for s in sheets for ln in s.lines))
        n = sum(len(s.lines) for s in sheets)
        bits.append(f"料单 {n} 行" + (f"（其中 {partial} 行的宽高数量没读全）" if partial else ""))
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
