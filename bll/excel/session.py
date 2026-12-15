"""Excel 文件的读与改（openpyxl）。界面与 AI 工具共用，口径只有一份。

四条口径：

1. **保存前恒备份**：写回之前把原件复制成 `原名.时间戳.bak`（同目录），
   绝不静默覆盖——AI 改错了、人点错了，都还有原件可回。
2. **老 .xls 只读**：xlrd 只会读，不硬转（硬转丢样式，用户还以为是改坏了）；
   界面上只说「只能看」（2026-09-28 铁律 12：「另存为 xlsx 再改」那句下一步删了，
   Excel 页对 .xls 另有「转成可编辑副本」键）。
3. **.xlsm 拒收**：openpyxl 写回会把 VBA 宏丢掉，宁可不接。
4. 全部返回 (结果, 中文说明)，失败不 raise（铁律 6）；单元格地址用
   Excel 习惯（"D5"），行列号从 1 起。

公式口径：读时 `data_only=False` 保公式原文（"=A1*B2" 原样给出，**不算值**
——算值要打开过 Excel 存过缓存才有，没有就是没有，不编）。写值就是写字面量，
写 "=..." 开头的就是写公式。2026-10-12 起有公式格时再用 `data_only=True` 只读加载一遍，
把 Excel 存过的缓存值交出来（`formulas`）给界面放进悬停；没缓存值就没有，不编。

2026-10-12（人性化改动第 5 条：在应用里能改、能看到图）加的几条：
5. **图片只读显示**：`read_sheet` 多出 `images`（openpyxl 加载进 `ws._images` 的浮动图：锚点那一格 +
   ≤512px 的 PNG 缩略，上限 `config/formats.yaml` 的 `excel.max_images`）与 `cell_images`
   （WPS「嵌入单元格」的图：`xl/cellimages.xml` + rels → `xl/media/*`，格子里写的是 `=DISPIMG("ID",1)`，
   `read_cell_images` 用 zipfile 读，openpyxl 不认它）；`sheet_image` 按需交原图字节。xlrd 不出 .xls 的图，不显示、不声称。
6. **保存会丢东西要先说**：`inspect_book` 用 zipfile 算 `lossy` 清单。查过 openpyxl 3.1.5 的源码：写回只写
   `ws._images`（`writer/excel.py` 的 `_write_images` / `_write_drawing`，图与图表），`xl/cellimages.xml`、
   `xl/richData/*`（Office 365 嵌入格的图）、表单控件（`xl/ctrlProps`）压根不读也不写；DrawingML 里的图形
   （`reader/drawings.py` 的 `find_images` 只取 blip，`sp` / `cxnSp` / `grpSp` 直接丢，连 warn 都写着
   「Shapes and drawings will be lost」）；WMF 在 `find_images` 里点名丢掉、EMF 没有解码器存不回去。
   界面那边遇到 `lossy` 先问人一句「照样保存？」，AI 工具直接不改（铁律 1）。
7. **数字按数字写**：`num_or_text`（原先只给网页假 xls 用的那个）升成公开的——界面格子里的 "1300" 写回去是
   数 1300，"007" 这种带前导零的照旧是文字，"=" 开头的是公式，空串写 None。
8. `write_cells` 一次备份一次保存、不设格数上限（界面的「保存」用）；`set_cells` 是给 AI 工具用的带上限封装。
"""

from __future__ import annotations

import io
import re
import shutil
import sys
import zipfile
from pathlib import Path

from bll import clock, errtext
from bll.parsers.html_table import HtmlTables as _HtmlTables, decode_html as _decode_html


#: 一次批量改格的上限（AI 工具用）。原先是 20（「防一句话铺满整张表」），2026-10-14 用户「可否脱离一次 30 行的
#: 更改限制，一次把用户要改的东西改完」：改一列 75 行就要 4 张确认卡、还会撞上一轮 8 次的上限。现在缺省 5000，
#: `config/formats.yaml` 的 `excel.max_cells_per_write` 可改；确认卡上逐格摆原值与新值（`peek_cells`），人一次看全再点。
MAX_CELLS_PER_WRITE = 5000
#: 一张表最多显示多少张浮动图片（`config/formats.yaml` 的 `excel.max_images` 读不到时的缺省）
MAX_IMAGES_DEFAULT = 60
#: 缩略图最长边（像素）
THUMB_MAX_PX = 512

_CELL_RE = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})$")
#: WPS 嵌入单元格的图：格子里的公式长这样 `=DISPIMG("ID_6B0C5D6F",1)`（也见过 `=_xlfn.DISPIMG(...)`）
_DISPIMG_RE = re.compile(r'DISPIMG\("([^"]+)"')


def _log(msg: str) -> None:
    print(f"[excel] {msg}", file=sys.stderr, flush=True)


def max_images() -> int:
    """`excel.max_images`（formats.yaml），读不到按 `MAX_IMAGES_DEFAULT`。"""
    try:
        from bll.config import load_formats_config

        raw = ((load_formats_config() or {}).get("excel") or {}).get("max_images")
        got = int(raw)
        if isinstance(raw, bool) or got < 0:
            return MAX_IMAGES_DEFAULT
        return min(got, 2000)
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        return MAX_IMAGES_DEFAULT


def max_cells_per_write() -> int:
    """`excel.max_cells_per_write`（formats.yaml），读不到按 `MAX_CELLS_PER_WRITE`；写坏了（负数、不是数）也按缺省。"""
    try:
        from bll.config import load_formats_config

        raw = ((load_formats_config() or {}).get("excel") or {}).get("max_cells_per_write")
        if raw is None or isinstance(raw, bool):
            return MAX_CELLS_PER_WRITE
        got = int(raw)
        return got if got > 0 else MAX_CELLS_PER_WRITE
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        return MAX_CELLS_PER_WRITE


def peek_cells(path: str | Path, sheet: str, addrs: list[str]) -> tuple[str, dict]:
    """几格现在是什么（确认卡上摆「原值 → 新值」用，2026-10-14）。返回 (工作表名, {地址: 原值})。
    只读、不改文件；读不出来返回 ("", {})。地址写错的那一格不在结果里（写的那一步会整批拒收并说清）。"""
    try:
        info, _said = inspect_book(path)
        if info is None:
            return "", {}
        name = (sheet or "").strip() or info["sheets"][0]
        if name not in info["sheets"]:
            return "", {}
        if Path(str(path)).suffix.lower() == ".xls":
            return name, {}
        from openpyxl import load_workbook

        wb = load_workbook(str(path), read_only=True, data_only=False)
        try:
            ws = wb[name]
            out: dict = {}
            for a in addrs:
                pos = parse_cell(str(a or ""))
                if pos is None:
                    continue
                out[str(a).strip().upper()] = ws.cell(row=pos[0], column=pos[1]).value
            return name, out
        finally:
            wb.close()
    except Exception as exc:  # noqa: BLE001 - 只是给确认卡补几行，读不出就不摆
        _log(f"读原值没成: {exc!r}")
        return "", {}


def inspect_book(path: str | Path) -> tuple[dict | None, str]:
    """看一份 Excel 能不能编辑。返回 (信息, 中文说明)；不能打开时信息为 None。

    信息：{"path", "editable": bool, "sheets": [名字…], "why_readonly": str,
          "lossy": [保存会丢掉的东西…（中文）]}
    """
    p = Path(str(path or "").strip())
    if not str(p).strip():
        return None, "没有给出文件路径。"
    if not p.is_file():
        return None, f"找不到文件:{p}"
    suffix = p.suffix.lower()

    if suffix == ".xlsm":
        return None, ("这是带宏的工作簿（.xlsm），本应用改不了——openpyxl 写回"
                      "会把宏丢掉。")
    if suffix == ".xls":
        try:
            import xlrd

            book = xlrd.open_workbook(str(p))
            sheets = book.sheet_names()
        except Exception:  # noqa: BLE001
            return None, "这份 .xls 读不出来，可能已损坏。"
        return ({"path": str(p), "editable": False, "sheets": sheets,
                 "why_readonly": "老格式（.xls）只能看。", "lossy": []}, "")
    if suffix != ".xlsx":
        return None, f"{suffix} 不是 Excel 文件（只认 .xlsx 与 .xls）。"

    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p), read_only=True)
        sheets = list(wb.sheetnames)
        wb.close()
    except Exception:  # noqa: BLE001
        return None, "这份 .xlsx 打不开，可能已损坏或被加密。"
    return {"path": str(p), "editable": True, "sheets": sheets,
            "why_readonly": "", "lossy": lossy_parts(p)}, ""


def _zip_names(p: Path) -> list:
    try:
        with zipfile.ZipFile(str(p)) as z:
            return list(z.namelist())
    except (OSError, zipfile.BadZipFile):
        return []


def _count_tags(data: bytes, *locals_: str) -> int:
    """XML 里本地名叫这几个的元素有几个（不管命名空间前缀；解析不了就按文本粗数）。"""
    try:
        from xml.etree import ElementTree as ET

        root = ET.fromstring(data)
    except Exception:  # noqa: BLE001
        text = data.decode("utf-8", "ignore")
        return sum(text.count(f":{name} ") + text.count(f":{name}>") + text.count(f"<{name} ")
                   for name in locals_)
    wanted = set(locals_)
    return sum(1 for el in root.iter() if str(el.tag).rsplit("}", 1)[-1] in wanted)


def lossy_parts(path: str | Path) -> list:
    """这份 xlsx 里 openpyxl 写回时会丢掉的东西（中文短语，空列表 = 没发现）。只看包里有什么，不加载工作簿。

    判据逐条对着 openpyxl 3.1.5 的源码（见文件头第 6 条）：
    - `xl/cellimages.xml`：WPS 嵌入单元格的图（openpyxl 不认这个部件）；
    - `xl/richData/`：Office 365 嵌入单元格的图（同上）；
    - 绘图层里的 `sp` / `cxnSp` / `grpSp`：图形、连接线、组合（`find_images` 只取图片与图表）；
    - `xl/media/*.wmf|emf`：WMF 在 `find_images` 里点名丢，EMF 没有解码器、存回时转不成 PNG；
    - `xl/ctrlProps/`：表单控件（按钮、下拉这类），openpyxl 不读不写。
    图表、批注、数据有效性这些 openpyxl 能存回（有损不算丢），不列。
    """
    p = Path(str(path))
    names = _zip_names(p)
    if not names:
        return []
    out: list = []
    try:
        with zipfile.ZipFile(str(p)) as z:
            if "xl/cellimages.xml" in names:
                n = _count_tags(z.read("xl/cellimages.xml"), "cellImage")
                out.append(f"格子里的 {n} 张图片（WPS 嵌入）" if n else "格子里的图片（WPS 嵌入）")
            rich = [n for n in names if n.startswith("xl/richData/")]
            if rich:
                n = 0
                for name in rich:
                    if name.endswith("rdrichvalue.xml"):
                        n = _count_tags(z.read(name), "rv")
                out.append(f"格子里的 {n} 张图片（Office 365 嵌入）" if n else "格子里的图片（Office 365 嵌入）")
            shapes = 0
            for name in names:
                if name.startswith("xl/drawings/") and name.endswith(".xml") and "/_rels/" not in name:
                    shapes += _count_tags(z.read(name), "sp", "cxnSp", "grpSp")
            if shapes:
                out.append(f"{shapes} 个图形")
            meta = [n for n in names if n.startswith("xl/media/") and n.lower().endswith((".wmf", ".emf"))]
            if meta:
                out.append(f"{len(meta)} 张 WMF / EMF 格式的图")
            ctrls = [n for n in names if n.startswith("xl/ctrlProps/")]
            if ctrls:
                out.append(f"{len(ctrls)} 个表单控件")
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        _log(f"算不出 {p.name} 保存会丢什么: {exc!r}")
    return out


def read_sheet(path: str | Path, sheet: str = "", *,
               max_rows: int = 500, max_cols: int = 50) -> tuple[dict | None, str]:
    """读一张表。返回 ({"sheet", "rows": [[…]], "truncated": str, …}, 说明)。

    截断**如实报**：超出上限只给前面这些并写清共多少（铁律 3）。
    2026-10-12 起还有：`images`（浮动图 [{"row", "col", "thumb", "ref", "width", "height"}]，0 起算的格、PNG 缩略）、
    `cell_images`（{(行, 列): "cell:<ID>"}，WPS 嵌入格的图）、`image_thumbs`（{"cell:<ID>": PNG 缩略}）、
    `formulas`（{(行, 列): Excel 存过的缓存值}，只有公式格、只有有缓存值的）、`lossy`、`image_count`。
    """
    info, said = inspect_book(path)
    if info is None:
        return None, said
    sheet = (sheet or "").strip() or info["sheets"][0]
    if sheet not in info["sheets"]:
        return None, (f"这份文件里没有叫「{sheet}」的工作表，"
                      f"有的是:{'、'.join(info['sheets'])}")

    p = Path(str(path))
    rows: list[list] = []
    total_rows = total_cols = 0
    # 格式（2026-09-07 用户「app 内的 excel 不能如桌面端显示色彩和格式」）：底色 / 字色 / 粗斜体 / 字号 /
    # 对齐 / 合并格 / 列宽 / 行高。拿不到具体值（主题色、自动色）就不给，界面用缺省，不猜。
    styles: dict[tuple[int, int], dict] = {}
    merges: list[tuple[int, int, int, int]] = []          # (行0, 列0, 跨行数, 跨列数)，0 起算
    col_widths: dict[int, float] = {}                     # 列 → Excel 字符宽
    row_heights: dict[int, float] = {}                    # 行 → 磅
    images: list = []                                     # 浮动图（见文件头第 5 条）
    cell_images: dict = {}                                # {(行0, 列0): "cell:<ID>"}
    image_thumbs: dict = {}                               # {"cell:<ID>": PNG 缩略}
    formulas: dict = {}                                   # {(行0, 列0): 缓存值}
    if p.suffix.lower() == ".xls":
        import xlrd

        try:
            book = xlrd.open_workbook(str(p), formatting_info=True)
            has_fmt = True
        except Exception:  # noqa: BLE001 - 个别老版本 BIFF 不带格式记录：退回只读值
            book = xlrd.open_workbook(str(p))
            has_fmt = False
        ws = book.sheet_by_name(sheet)
        total_rows, total_cols = ws.nrows, ws.ncols
        shown_r, shown_c = min(ws.nrows, max_rows), min(ws.ncols, max_cols)
        for r in range(shown_r):
            rows.append([ws.cell_value(r, c) for c in range(shown_c)])
        if has_fmt:
            styles, merges, col_widths, row_heights = _xls_styles(book, ws, shown_r, shown_c)
    else:
        from openpyxl import load_workbook

        # 不用 read_only：只读模式拿不到合并格与列宽（值仍按 data_only=False 保公式原文）
        wb = load_workbook(str(p), read_only=False, data_only=False)
        try:
            ws = wb[sheet]
            total_rows = int(ws.max_row or 0)
            total_cols = int(ws.max_column or 0)
            shown_r, shown_c = min(total_rows, max_rows), min(total_cols, max_cols)
            if shown_r and shown_c:
                for r_i, row in enumerate(ws.iter_rows(max_row=shown_r, max_col=shown_c)):
                    rows.append(["" if cell.value is None else cell.value for cell in row])
                    for c_i, cell in enumerate(row):
                        st = _xlsx_cell_style(cell)
                        if st:
                            styles[(r_i, c_i)] = st
                    if r_i + 1 >= max_rows:
                        break
                merges, col_widths, row_heights = _xlsx_layout(ws, shown_r, shown_c)
                images = _xlsx_images(ws, shown_r, shown_c, max_images())
        finally:
            wb.close()
        # WPS 嵌入格的图：格子里写的是 =DISPIMG("ID",1)，图在包里的 xl/cellimages.xml 那一侧
        wanted: dict = {}
        for r_i, row in enumerate(rows):
            for c_i, value in enumerate(row):
                if isinstance(value, str) and "DISPIMG" in value:
                    m = _DISPIMG_RE.search(value)
                    if m:
                        wanted[(r_i, c_i)] = m.group(1)
        if wanted:
            originals = read_cell_images(p)
            for pos, image_id in wanted.items():
                data = originals.get(image_id)
                if data is None:
                    continue
                key = f"cell:{image_id}"
                if key not in image_thumbs:
                    thumb = _thumb_png(data)
                    if not thumb:
                        continue
                    image_thumbs[key] = thumb
                cell_images[pos] = key
        formulas = _cached_values(p, sheet, rows, cell_images)

    truncated = ""
    if total_rows > max_rows or total_cols > max_cols:
        truncated = (f"这张表共 {total_rows} 行 {total_cols} 列，"
                     f"只显示前 {min(total_rows, max_rows)} 行"
                     f" {min(total_cols, max_cols)} 列。")
    return {"sheet": sheet, "rows": rows, "truncated": truncated,
            "editable": info["editable"],
            "why_readonly": info["why_readonly"],
            "styles": styles, "merges": merges,
            "col_widths": col_widths, "row_heights": row_heights,
            "images": images, "cell_images": cell_images, "image_thumbs": image_thumbs,
            "image_count": len(images) + len(cell_images),
            "formulas": formulas, "lossy": list(info.get("lossy") or [])}, ""


# ---------------------------------------------------------------- 图片（只读显示；拿不到就不给）

def _thumb_png(data: bytes, max_px: int = THUMB_MAX_PX) -> bytes:
    """原图字节 → 最长边不超过 `max_px` 的 PNG 缩略。PIL 打不开（WMF / EMF、坏图）回空字节。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img.load()
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.mode or img.mode == "P" else "RGB")
            img.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
    except Exception:  # noqa: BLE001 - 认不出的图就不画，不报错
        return b""


def _xlsx_images(ws, n_rows: int, n_cols: int, limit: int) -> list:
    """openpyxl 加载进 `ws._images` 的浮动图：锚点那一格 + 缩略。超出显示区域、没有锚点的（绝对定位）不算。"""
    out: list = []
    try:
        pictures = list(getattr(ws, "_images", None) or [])
    except Exception:  # noqa: BLE001
        return out
    for i, img in enumerate(pictures):
        if len(out) >= max(0, int(limit)):
            break
        anchor = getattr(img, "anchor", None)
        frm = getattr(anchor, "_from", None)
        if frm is None:
            continue
        try:
            r, c = int(frm.row), int(frm.col)
        except (TypeError, ValueError, AttributeError):
            continue
        if r < 0 or c < 0 or r >= n_rows or c >= n_cols:
            continue
        try:
            data = img._data()                       # noqa: SLF001 - openpyxl 的接口就叫这个
        except Exception:  # noqa: BLE001
            continue
        thumb = _thumb_png(data)
        if not thumb:
            continue
        out.append({"row": r, "col": c, "thumb": thumb, "ref": f"float:{i}",
                    "width": int(getattr(img, "width", 0) or 0), "height": int(getattr(img, "height", 0) or 0)})
    return out


def read_cell_images(path: str | Path) -> dict:
    """WPS 嵌入单元格的图：{图片 ID: 原图字节}。没有 `xl/cellimages.xml` 回空字典。

    用 zipfile 读（openpyxl 不认这个部件）：`xl/cellimages.xml` 里每个 cellImage 的 `cNvPr name` 是格子里
    `DISPIMG("…")` 引用的 ID、`blip r:embed` 是 rels 里的 Id，`xl/_rels/cellimages.xml.rels` 把 Id 对到
    `media/imageN.png`。解析不了就当没有，不猜。
    """
    p = Path(str(path))
    out: dict = {}
    try:
        with zipfile.ZipFile(str(p)) as z:
            names = set(z.namelist())
            if "xl/cellimages.xml" not in names:
                return out
            from xml.etree import ElementTree as ET

            root = ET.fromstring(z.read("xl/cellimages.xml"))
            rels: dict = {}
            if "xl/_rels/cellimages.xml.rels" in names:
                rel_root = ET.fromstring(z.read("xl/_rels/cellimages.xml.rels"))
                for el in rel_root.iter():
                    if str(el.tag).rsplit("}", 1)[-1] == "Relationship":
                        rels[el.attrib.get("Id", "")] = el.attrib.get("Target", "")
            for el in root.iter():
                if str(el.tag).rsplit("}", 1)[-1] != "cellImage":
                    continue
                image_id, embed = "", ""
                for sub in el.iter():
                    local = str(sub.tag).rsplit("}", 1)[-1]
                    if local == "cNvPr" and not image_id:
                        image_id = sub.attrib.get("name", "")
                    elif local == "blip" and not embed:
                        for k, v in sub.attrib.items():
                            if k.rsplit("}", 1)[-1] == "embed":
                                embed = v
                target = rels.get(embed, "")
                if not image_id or not target:
                    continue
                member = target.lstrip("/") if target.startswith("/") else "xl/" + target
                if member in names:
                    out[image_id] = z.read(member)
    except Exception as exc:  # noqa: BLE001 - 读不出就没有图
        _log(f"读不出 {p.name} 里格子的图片: {exc!r}")
        return {}
    return out


def sheet_image(path: str | Path, sheet: str, ref: str) -> tuple:
    """按 `read_sheet` 给的 `ref` 取原图字节：`float:<序号>` 是浮动图，`cell:<ID>` 是 WPS 嵌入格的图。
    返回 (字节, 中文说明)；取不到字节为 None。"""
    ref = str(ref or "")
    p = Path(str(path))
    if ref.startswith("cell:"):
        data = read_cell_images(p).get(ref[len("cell:"):])
        return (data, "") if data else (None, "这张图在文件里找不到了。")
    if ref.startswith("float:"):
        try:
            index = int(ref[len("float:"):])
        except ValueError:
            return None, "这张图的编号认不出。"
        try:
            from openpyxl import load_workbook

            wb = load_workbook(str(p), read_only=False, data_only=True)
            try:
                ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb[wb.sheetnames[0]]
                pictures = list(getattr(ws, "_images", None) or [])
                if not 0 <= index < len(pictures):
                    return None, "这张图在文件里找不到了。"
                return pictures[index]._data(), ""          # noqa: SLF001
            finally:
                wb.close()
        except Exception as exc:  # noqa: BLE001
            _log(f"取不出 {p.name} 的第 {index} 张图: {exc!r}")
            return None, "这张图读不出来。"
    return None, "这张图的编号认不出。"


def _cached_values(p: Path, sheet: str, rows: list, skip: dict) -> dict:
    """公式格 Excel 存过的缓存值（`data_only=True` 只读再加载一遍）。没有公式格就不加载；没缓存值就没有。"""
    cells = [(r, c) for r, row in enumerate(rows) for c, v in enumerate(row)
             if isinstance(v, str) and v.startswith("=") and (r, c) not in skip]
    if not cells:
        return {}
    out: dict = {}
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p), read_only=True, data_only=True)
        try:
            ws = wb[sheet]
            max_r = max(r for r, _c in cells) + 1
            max_c = max(c for _r, c in cells) + 1
            grid = [list(row) for row in ws.iter_rows(min_row=1, max_row=max_r, max_col=max_c, values_only=True)]
        finally:
            wb.close()
    except Exception as exc:  # noqa: BLE001 - 读不出缓存值就不给
        _log(f"读不出 {p.name} 公式的缓存值: {exc!r}")
        return {}
    for r, c in cells:
        if r < len(grid) and c < len(grid[r]) and grid[r][c] is not None:
            out[(r, c)] = grid[r][c]
    return out


# ---------------------------------------------------------------- 格式提取（只读；拿不到就不给）

_XLS_HALIGN = {1: "left", 2: "center", 3: "right"}
_XLSX_DEFAULT_SZ = 11          # openpyxl / Excel 的缺省字号（磅）


def _xls_colour(book, idx) -> str:
    """xlrd 颜色索引 → '#RRGGBB'；自动色 / 系统色（0x7FFF、64、65）返回空串。"""
    if idx is None or idx in (0x7FFF, 64, 65):
        return ""
    try:
        rgb = book.colour_map.get(idx)
    except Exception:  # noqa: BLE001
        return ""
    if not rgb:
        return ""
    return "#%02X%02X%02X" % tuple(rgb)


def _xls_styles(book, ws, n_rows: int, n_cols: int):
    styles: dict[tuple[int, int], dict] = {}
    merges: list[tuple[int, int, int, int]] = []
    widths: dict[int, float] = {}
    heights: dict[int, float] = {}
    try:
        default_height = int(book.font_list[0].height or 0)     # .xls 的缺省字体（缇）
    except Exception:  # noqa: BLE001
        default_height = 0
    for r in range(n_rows):
        for c in range(n_cols):
            try:
                xf = book.xf_list[ws.cell_xf_index(r, c)]
            except Exception:  # noqa: BLE001
                continue
            st: dict = {}
            bg = getattr(xf, "background", None)
            if bg is not None and getattr(bg, "fill_pattern", 0) == 1:
                col = _xls_colour(book, bg.pattern_colour_index)
                if col:
                    st["bg"] = col
            try:
                font = book.font_list[xf.font_index]
                if font.bold:
                    st["bold"] = True
                if font.italic:
                    st["italic"] = True
                col = _xls_colour(book, font.colour_index)
                if col and col != "#000000":
                    st["fg"] = col
                if font.height and int(font.height) != default_height:
                    st["size"] = max(6, round(font.height / 20))       # 缇 → 磅，只记偏离缺省的
            except Exception:  # noqa: BLE001
                pass
            ha = _XLS_HALIGN.get(getattr(getattr(xf, "alignment", None), "hor_align", 0))
            if ha:
                st["align"] = ha
            if st:
                styles[(r, c)] = st
    for r1, r2, c1, c2 in getattr(ws, "merged_cells", []) or []:
        if r1 < n_rows and c1 < n_cols:
            merges.append((r1, c1, min(r2, n_rows) - r1, min(c2, n_cols) - c1))
    for c, info in (getattr(ws, "colinfo_map", {}) or {}).items():
        if c < n_cols and getattr(info, "width", 0):
            widths[c] = info.width / 256.0
    for r, info in (getattr(ws, "rowinfo_map", {}) or {}).items():
        if r < n_rows and getattr(info, "height", 0):
            heights[r] = info.height / 20.0
    return styles, merges, widths, heights


def _argb_to_hex(color) -> str:
    """openpyxl Color → '#RRGGBB'；主题色 / 自动色拿不到具体值就返回空串（不猜）。"""
    if color is None:
        return ""
    try:
        if color.type == "rgb" and isinstance(color.rgb, str) and len(color.rgb) in (6, 8):
            return "#" + color.rgb[-6:].upper()
        if color.type == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX

            idx = int(color.indexed)
            if 0 <= idx < min(len(COLOR_INDEX), 64):
                return "#" + str(COLOR_INDEX[idx])[-6:].upper()
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _xlsx_cell_style(cell) -> dict:
    st: dict = {}
    try:
        fill = cell.fill
        if fill is not None and fill.fill_type == "solid":
            col = _argb_to_hex(fill.fgColor)
            if col and col != "#000000":
                st["bg"] = col
        font = cell.font
        if font is not None:
            if font.b:
                st["bold"] = True
            if font.i:
                st["italic"] = True
            col = _argb_to_hex(font.color)
            if col and col != "#000000":
                st["fg"] = col
            # 字号只在偏离工作簿缺省时才算「有格式」（缺省 11 磅每个格子都带着，不是格式）
            if font.sz and round(float(font.sz)) != _XLSX_DEFAULT_SZ:
                st["size"] = max(6, round(float(font.sz)))
        al = cell.alignment
        if al is not None:
            if al.horizontal in ("left", "center", "right"):
                st["align"] = al.horizontal
            if al.wrap_text:
                st["wrap"] = True
    except Exception:  # noqa: BLE001
        return st
    return st


def _xlsx_layout(ws, n_rows: int, n_cols: int):
    merges: list[tuple[int, int, int, int]] = []
    widths: dict[int, float] = {}
    heights: dict[int, float] = {}
    try:
        for rng in ws.merged_cells.ranges:
            r0, c0 = rng.min_row - 1, rng.min_col - 1
            if r0 < n_rows and c0 < n_cols:
                merges.append((r0, c0, min(rng.max_row, n_rows) - r0, min(rng.max_col, n_cols) - c0))
    except Exception:  # noqa: BLE001
        pass
    try:
        from openpyxl.utils import column_index_from_string

        for letter, dim in ws.column_dimensions.items():
            if dim.width:
                c = column_index_from_string(letter) - 1
                if c < n_cols:
                    widths[c] = float(dim.width)
    except Exception:  # noqa: BLE001
        pass
    try:
        for r, dim in ws.row_dimensions.items():
            if dim.height and r - 1 < n_rows:
                heights[r - 1] = float(dim.height)
    except Exception:  # noqa: BLE001
        pass
    return merges, widths, heights


def parse_cell(addr: str) -> tuple[int, int] | None:
    """"D5" → (行 5, 列 4)。认不出返回 None。"""
    m = _CELL_RE.match(str(addr or "").strip())
    if not m:
        return None
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return int(m.group(2)), col


def backup_path_of(path: str | Path) -> Path:
    p = Path(str(path))
    stamp = clock.stamp()
    return p.with_name(f"{p.stem}.{stamp}.bak{p.suffix}")


def _merged_said(ws, targets) -> str:
    """要写的格落在合并格里、又不是合并区左上角那一格时说的那一句；都写得进去回空串。

    合并格只有左上角那一格存得住值，别的格是 openpyxl 的 `MergedCell`，一赋值就抛 AttributeError——
    `errtext.said` 认不出，人看到的是「出了意外错误」。2026-12-15 锦绣前程：订单模板表尾「合计金额」占着
    A:B 两格（A27:B27），AI 把合计写进 B27，两张确认卡都这么失败；该写的是右边的 C27。
    **不替人挪到左上角**：左上角那一格多半是标签（「合计金额」），挪过去就把标签盖掉了。"""
    merged = getattr(ws, "merged_cells", None)
    spans = list(merged.ranges) if merged is not None else []
    if not spans:
        return ""
    from openpyxl.utils import get_column_letter

    hits: list[str] = []
    for row, col in targets:
        for rng in spans:
            if (rng.min_row <= row <= rng.max_row and rng.min_col <= col <= rng.max_col
                    and (row, col) != (rng.min_row, rng.min_col)):
                hits.append(f"{get_column_letter(col)}{row} 在合并格 {rng.coord} 里")
                break
    if not hits:
        return ""
    return f"{'、'.join(hits[:5])}{'等' if len(hits) > 5 else ''}，写不进去，一格都没改。"


def merged_refusal(path: str | Path, sheet: str, cells) -> str:
    """弹确认卡之前看一眼：这一批里有落在合并格中间的格，回 `_merged_said` 那一句；读不出、地址不对都回空串
    （交给 `write_cells` 照它自己的判据说）。AI 工具 `excel_set_cells` 的 precheck 用（2026-12-15）。"""
    targets = [pos for c in (cells if isinstance(cells, list) else [])
               if isinstance(c, dict) and (pos := parse_cell(str(c.get("cell") or "")))]
    if not targets or Path(str(path)).suffix.lower() == ".xls":
        return ""
    try:
        info, _said = inspect_book(path)
        if info is None:
            return ""
        name = (sheet or "").strip() or info["sheets"][0]
        if name not in info["sheets"]:
            return ""
        from openpyxl import load_workbook

        wb = load_workbook(str(path), data_only=False)      # 只读模式下没有合并区
        try:
            return _merged_said(wb[name], targets)
        finally:
            wb.close()
    except Exception as exc:  # noqa: BLE001 - 只是弹卡前多看一眼，看不了交给写的那一步
        _log(f"弹卡前看合并格没成: {exc!r}")
        return ""


def set_cells(path: str | Path, sheet: str,
              cells: list[dict]) -> tuple[bool, str]:
    """AI 工具用的批量改格：一次最多 `max_cells_per_write()` 格（缺省 5000），其余同 `write_cells`。"""
    cap = max_cells_per_write()
    if isinstance(cells, list) and len(cells) > cap:
        return False, f"一次最多改 {cap} 格，这次给了 {len(cells)} 格，一格都没改。"
    return write_cells(path, sheet, cells)


def write_cells(path: str | Path, sheet: str,
                cells: list[dict]) -> tuple[bool, str]:
    """批量改格并保存。cells = [{"cell": "D5", "value": …}, …]。

    **先备份后写**，一次备份、一次保存；任何一格地址/表名不对就整批不动（要么全改要么全不改，
    不留半截）。返回 (成败, 中文说明——含备份文件名)。不设格数上限（界面的「保存」用；
    AI 工具走 `set_cells`）。保存会丢掉的东西（`inspect_book` 的 `lossy`）这里**不拦**：
    界面先问过人、AI 工具先拒了，这里只管写。
    """
    info, said = inspect_book(path)
    if info is None:
        return False, said
    if not info["editable"]:
        return False, info["why_readonly"]
    sheet = (sheet or "").strip() or info["sheets"][0]
    if sheet not in info["sheets"]:
        return False, (f"没有叫「{sheet}」的工作表，"
                       f"有的是:{'、'.join(info['sheets'])}")
    if not isinstance(cells, list) or not cells:
        return False, "没有给出要改的单元格。"

    parsed: list[tuple[int, int, object]] = []
    for c in cells:
        if not isinstance(c, dict):
            return False, "cells 里有一项不是对象。"
        pos = parse_cell(str(c.get("cell") or ""))
        if pos is None:
            return False, f"「{c.get('cell')}」不是有效的单元格地址（要像 D5 这样写）。"
        parsed.append((pos[0], pos[1], c.get("value")))

    # 先在内存里改完，**全改得进去才备份、才存盘**（2026-12-15）：原先先备份、再一格一格赋值、再存，
    # 赋值那一步抛的（合并格中间那一格）也报「写入失败……文件可能处于半截状态」，其实文件一个字节没动，
    # 还白留一份 .bak。现在只有存盘那一步出的错才说「可能半截」。
    p = Path(str(path))
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(p), data_only=False)
        ws = wb[sheet]
        refused = _merged_said(ws, [(row, col) for row, col, _value in parsed])
        if refused:
            wb.close()
            return False, refused
        for row, col, value in parsed:
            # 不走 `ws.cell(..., value=None)`：openpyxl 对 None 什么都不设，清空一格得显式赋 None
            ws.cell(row=row, column=col).value = value
    except Exception as exc:  # noqa: BLE001 - 还没碰文件
        return False, f"没写成（{errtext.said(exc)}），一格都没改。"

    backup = backup_path_of(p)
    try:
        shutil.copy2(p, backup)
    except OSError as exc:
        return False, f"备份不了原件（{errtext.said(exc)}），为安全起见没有动它。"

    try:
        wb.save(str(p))
        wb.close()
    except Exception as exc:  # noqa: BLE001 - 写坏了如实报，备份还在
        return False, (f"写入失败（{errtext.said(exc)}）。原件的备份在 {backup.name}，"
                       "文件可能处于半截状态。")
    return True, (f"已改 {len(parsed)} 格并保存。改动前的原件备份为 {backup.name}"
                  "（与文件同目录）。")


# ---------------------------------------------------------------- 假 xls（网页表格）转换
#
# 不少 ERP 的「导出 Excel」其实是 HTML 表格改名成 .xls（registry.detect_format 判成 xls_html）。
# 老路子只会拒收、让用户去 Excel 另存;2026-09-07 用户「要有 xls 转 xlsx / 无法识别 xls」——
# 表的读法在 `bll/parsers/html_table.py`（2026-10-25 搬过去的：核对框、整理页、明言AI 读文件同一份），
# 这里只管 openpyxl 写成真 .xlsx，零新依赖。真正的 OLE2 老 .xls 仍走下面 xlrd 那条路，两者由 detect_format 分流。


def num_or_text(value):
    """界面 / 网页表格里的一格文字 → 写进 Excel 的值（2026-10-12 升成公开的，原先只给网页假 xls 用）。

    纯数字转数值（去千分位：`1,300` 与全角 `1，300` 都认），但**前导零的（像编号 007）保持文本**、
    `=` 开头的仍是公式、空串写 None（Excel 里的空格），其余原样——不改内容（铁律 3）。
    不是字符串的原样返回（已经是数的就不动）。
    """
    if not isinstance(value, str):
        return value
    if value == "":
        return None
    if value.startswith("="):
        return value
    t = value.replace(",", "").replace("，", "").strip()
    if not re.fullmatch(r"-?\d+(\.\d+)?", t) or re.match(r"-?0\d", t):
        return value
    f = float(t)
    return int(f) if f.is_integer() else f


#: 老名字（网页假 xls 那条路一直这么调）
_num_or_text = num_or_text


def _html_xls_to_xlsx(p: Path, out_dir) -> tuple[Path | None, str]:
    """网页表格式的假 xls → 真 xlsx。返回 (路径, 中文说明);读不出表返回 (None, 说明)。"""
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        return None, f"缺少转换需要的库（{errtext.said(exc)}）。"
    try:
        text = _decode_html(p.read_bytes())
    except OSError as exc:
        return None, f"读不了这份文件（{errtext.said(exc)}）。"
    parser = _HtmlTables()
    parser.feed(text)
    if not parser.tables:
        return None, f"{p.name} 里没找到表格,转不了（可能不是网页表格式的 xls）。"
    wb = Workbook()
    wb.remove(wb.active)
    multi = len(parser.tables) > 1
    for i, rows in enumerate(parser.tables, 1):
        ws = wb.create_sheet(f"Sheet{i}" if multi else "Sheet1")
        for r, row in enumerate(rows, 1):
            for c, val in enumerate(row, 1):
                if val:
                    ws.cell(row=r, column=c, value=_num_or_text(val))
    if out_dir is None:
        from bll.exports import export_root

        out_dir = export_root()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = clock.stamp()
    out = out_dir / f"{p.stem}_{stamp}.xlsx"
    try:
        wb.save(str(out))
    except OSError as exc:
        return None, f"副本写不出去（{errtext.said(exc)}）。"
    n = sum(len(t) for t in parser.tables)
    note = f"{len(parser.tables)} 张表共 {n} 行" if multi else f"{n} 行"
    return out, (f"已把网页表格式的 {p.name} 转成真 Excel 副本 {out.name}（在 {out_dir},{note}）。"
                 "数字和文字都在（编号类的前导零保留）;原件没有动。")


def convert_xls_to_xlsx(path: str | Path, out_dir: str | Path | None = None,
                        ) -> tuple[Path | None, str]:
    """把老 .xls 转成可编辑的 .xlsx **副本**（2026-09-04 用户第 7 条：Excel 要能编辑）。

    保值、保合并格、保列宽；2026-10-12 起粗斜 / 字号 / 字色 / 底色 / 对齐 / 行高也带过去
    （拿 `_xls_styles` 读出来的那一份——与界面显示 .xls 时画的是同一套）；**边框不带**（xlrd 那边
    读得出但对不齐 openpyxl 的样式，宁可不带也不带错），返回文案里只说真没带过去的。
    副本落在 out_dir（缺省 = 数据盘 exports 目录）——客户目录只读，不往里写。
    原件一个字节不动。
    """
    p = Path(str(path or "").strip())
    if not p.is_file():
        return None, f"找不到文件:{p}"
    from bll.parsers.registry import detect_format

    if detect_format(p) == "xls_html":
        # 网页伪装的假 xls（很多 ERP「导出 Excel」是 HTML 表格改名 .xls）：解表另存真 xlsx
        return _html_xls_to_xlsx(p, out_dir)
    if p.suffix.lower() != ".xls":
        return None, f"{p.name} 不是老格式 .xls，不需要转换。"
    try:
        import xlrd
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        return None, f"缺少转换需要的库（{errtext.said(exc)}）。"
    has_fmt = True
    try:
        book = xlrd.open_workbook(str(p), formatting_info=True)
    except Exception:  # noqa: BLE001
        has_fmt = False
        try:
            book = xlrd.open_workbook(str(p))
        except Exception:  # noqa: BLE001
            return None, "这份 .xls 读不出来，可能已损坏或是网页伪装的假 xls。"

    wb = Workbook()
    wb.remove(wb.active)
    styled = 0
    for sh in book.sheets():
        ws = wb.create_sheet(sh.name[:31] or "Sheet")
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                ctype = sh.cell_type(r, c)
                if ctype == xlrd.XL_CELL_EMPTY or ctype == xlrd.XL_CELL_BLANK:
                    continue
                value = sh.cell_value(r, c)
                if ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    except Exception:  # noqa: BLE001
                        pass
                elif ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                ws.cell(row=r + 1, column=c + 1, value=value)
        for r1, r2, c1, c2 in getattr(sh, "merged_cells", []) or []:
            if (r2 - r1, c2 - c1) != (1, 1):
                ws.merge_cells(start_row=r1 + 1, start_column=c1 + 1,
                               end_row=r2, end_column=c2)
        for c, info in (getattr(sh, "colinfo_map", None) or {}).items():
            if c < 256 and info.width:
                ws.column_dimensions[get_column_letter(c + 1)].width = round(info.width / 256, 2)
        if has_fmt:
            # 样式照界面显示 .xls 时读的那一份搬过去（粗斜 / 字号 / 字色 / 底色 / 对齐 / 行高）；边框不搬
            styles, _merges, _widths, heights = _xls_styles(book, sh, sh.nrows, sh.ncols)
            for (r, c), st in styles.items():
                cell = ws.cell(row=r + 1, column=c + 1)
                if st.get("bold") or st.get("italic") or st.get("size") or st.get("fg"):
                    cell.font = Font(bold=bool(st.get("bold")), italic=bool(st.get("italic")),
                                     size=st.get("size") or None,
                                     color=("FF" + st["fg"][1:]) if st.get("fg") else None)
                if st.get("bg"):
                    cell.fill = PatternFill(fill_type="solid", fgColor="FF" + st["bg"][1:])
                if st.get("align"):
                    cell.alignment = Alignment(horizontal=st["align"])
                styled += 1
            for r, h in heights.items():
                ws.row_dimensions[r + 1].height = h

    if out_dir is None:
        from bll.exports import export_root

        out_dir = export_root()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = clock.stamp()
    out = out_dir / f"{p.stem}_{stamp}.xlsx"
    try:
        wb.save(str(out))
    except OSError as exc:
        return None, f"副本写不出去（{errtext.said(exc)}）。"
    kept = "合并格、列宽、粗斜、字号、字色、底色、对齐、行高都带过来了；边框没有带" if styled or has_fmt \
        else "合并格与列宽保留了；这份 .xls 不带格式记录，字体、底色没有带过来"
    return out, (f"已把 {p.name} 转成 {out.name}（在 {out_dir}）。"
                 f"数字和文字都在，{kept}。原件没有动。")
