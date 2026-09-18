"""读内容：任意一份文件 → 「文字 + 已结构化的表 + 要给视觉模型看的图」（格式页 qwen 主线的第一层）。

定位（2026-09-16 用户：「格式功能需要可以提取所有文件格式里面的文字信息、可以把所有格式的图片
转化成 CAD、可以把 pdf、txt、word、图片内容转化成 excel 格式」；同日补充「必须是 AI（qwen）的
工作为主线，其他模块都是辅助——用于减少 token 消耗，或者用计算防幻觉」；
再补「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」）。

这一层是**省 token 的那种辅助**：凡是文件里本来就有电子文字的（文字版 PDF、Word、txt、
Excel、DWG/DXF），用代码把文字抽出来，只把文字发给模型；只有图片与扫描页才把图交给视觉模型。
它不做任何「理解」——不猜这是什么单据、不改一个字，理解是下一层（`ai_convert`）qwen 的活。

口径（前三条是 2026-09-16 那轮排查逐条实跑修出来的，别退回去）：
- **认文件一律走 `bll/formats/sniff.sniff`，不看后缀**（用户第三条）。
- **PDF 逐页决定，不由第 1 页替整份定性**。原先 `classify_pdf(p)` 只判第 1 页：首页是封面或
  扫描页，整份文字版就被丢给视觉模型；反过来首页有文字、后面几页是扫描图，那几页**一张都不发**
  而 note 还写「N 页都读了」。现在先把每页文字层抽一遍，有字的页走文字、没字的页渲染成图，
  两种页并进同一份 Content，并在 note 里点名哪几页是抽的、哪几页是模型认的、哪几页没处理。
- **文字版 PDF 要带版面**：只抽纯文字层会把**表格的行边界拼没**（真实合同上实测：右边那格的
  下一个「产品名称：」组头被拼到上一条明细的行尾，读的人与模型都会算在上一行头上）。
  所以 `pdf_text` 的页再用 pdfplumber 划一遍表，结果进 `grids`，并以对齐好的行摆进 `text`。
  **只对 `pdf_text` 做**——`pdf_vector`（矢量图纸）上 pdfplumber 有 89 秒的记录（CLAUDE.md）。
- 读不出就说人话，不抛（铁律 6）：`Content.ok=False` + `note` 写清为什么。
- **上限全在 `config/formats.yaml`**（铁律 4）。截了就 `truncated=True`，产物里要写明截到哪儿。
- 中文路径一律字节读（铁律 7）；txt 先按 utf-8-sig 解，解不了退 gbk。
- 纯 bll、零 Qt、零模型调用（模型在 ai_convert 里）。
"""

from __future__ import annotations

import io
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_formats_config
from bll.formats.sniff import KIND_ZH, Sniff, sheet_format, sniff

#: 整份 PDF 一次最多直发多少页。**平台的硬上限**，不是我们定的：2026-09-16 实测
#: 380 页那份直接 HTTP 400「Too many PDF pages ... cannot exceed the maximum number of
#: images allowed (256)」。页数是硬墙，token 不是（输入实测收下过 90 万 token）。
#: 要调小走 `config/formats.yaml` 的 `pdf.max_direct_pages`（铁律 4）。
PDF_DIRECT_MAX_PAGES = 256

#: 这一页认得的档（`sniff` 的 kind）。认不出的也收下，由 note 说清为什么转不了。
READABLE_KINDS = frozenset({
    "image", "pdf_text", "pdf_vector", "pdf_scan", "pdf_scan_marked",
    "sheet", "csv", "docx", "drawing", "text",
})


@dataclass
class Content:
    """一份文件读出来的内容。

    `text` 给模型看（或直接当产物）；`grids` 是不用模型也已经是表的东西
    （Excel / CSV / Word 里的表格 / PDF 上划出来的表）；`images` 是要交给视觉模型的图。
    """

    path: str = ""
    kind: str = "unknown"              # sniff 的 kind
    fmt: str = ""                      # 读法：txt / sheet / docx / pdf_text / pdf_scan / pdf_mixed / image / drawing
    text: str = ""
    grids: list[tuple[str, list[list[str]]]] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    pages: int = 0
    ok: bool = False
    truncated: bool = False
    note: str = ""
    #: 怎么读出来的（产物说明里要写：读者得知道这是文字层抽的还是模型认的）
    method: str = ""
    #: 逐页/逐项的如实交代，每条一句人话（产物「说明」页与提示条都用它）
    flags: list[str] = field(default_factory=list)
    #: 没有文字层、但可以**整份交给模型自己 OCR** 的 PDF：(文件名, 字节)。
    #: 2026-09-16 实测：同一份扫描合同，整份直发读对了合同号，而我们渲染成图 + 视觉模型
    #: 那条把年份抄错了一年。平台一次最多 256 页，超了才回落到逐页渲染。
    raw_pdf: tuple[str, bytes] | None = None

    @property
    def zh(self) -> str:
        return KIND_ZH.get(self.kind, self.kind)

    @property
    def is_visual(self) -> bool:
        """内容要靠视觉模型认（没有可用的电子文字）。"""
        return bool(self.images) and not self.text.strip()

    @property
    def has_visual_pages(self) -> bool:
        """有一部分内容只能靠视觉模型认（混页 PDF）。"""
        return bool(self.images)


def _cfg() -> dict:
    return load_formats_config() or {}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _clip_text(text: str, cfg: dict) -> tuple[str, bool]:
    limit = int((cfg.get("text") or {}).get("max_chars", 60000))
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def read_content(path: str | Path, *, known: Sniff | None = None,
                 allow_direct: bool = True) -> Content:
    """读一份文件。永不抛；读不出在 note 里说清。

    `known`：调用方（格式页）已经判过档就传进来，省一次判档。
    `allow_direct=False`：**不许走「整份 PDF 直发给模型」那条**。几份文件一起转的时候
    要这么传——直发是一次只挂得上一份的，若一份扫描件走了直发，它的内容就既不在
    `text` 里也不在 `images` 里，几份并起来时那一份等于凭空消失（而且不会报错）。
    关掉之后它回落到现成的「扫描页渲染成图」那条路，图能并、也说得清。
    """
    p = Path(str(path))
    got = known if known is not None and known.path == str(p) else sniff(p)
    out = Content(path=str(p), kind=got.kind)
    if got.kind not in READABLE_KINDS:
        out.note = got.why or f"「{p.name}」这种文件这一页还不会读。"
        return out
    cfg = _cfg()
    try:
        if got.kind == "text":
            _read_text(p, out, cfg)
        elif got.kind in ("sheet", "csv"):
            _read_sheet(p, out, cfg, got)
        elif got.kind == "docx":
            _read_docx(p, out, cfg)
        elif got.kind.startswith("pdf_"):
            _read_pdf(p, out, cfg, got, allow_direct=allow_direct)
        elif got.kind == "image":
            _read_image(p, out, cfg)
        elif got.kind == "drawing":
            _read_drawing(p, out, cfg)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.ok = False
        out.note = out.note or f"这份文件打不开或读不了（可能损坏或加了密）：{p.name}"
    return out


# ---------------------------------------------------------------- 各格式

def read_contents(paths, *, known: Sniff | None = None) -> Content:
    """几份文件读成**一份**内容（2026-09-18 用户「那就改成接受多份转」）。

    合并的口径，四条：
    1. **每一份都标明出处**：正文里每份前面加一行「第 N 份 / 共 M 份：文件名」，
       表名也贴上文件名。产物里要分得出哪一段来自哪份单据——几份并成一张对账单时，
       人回头核对靠的就是这个。
    2. **读不出来的那几份要点名**，不是少读一份就算了。几份一起转最容易出的事故就是
       「少了一份而没人发现」（同本仓反复记的那类假成功）。全部读不出才 `ok=False`。
    3. **扫描件不走整份直发**（`allow_direct=False`）：直发一次只挂得上一份，走了直发
       的那一份内容既不在 `text` 里也不在 `images` 里，几份并起来时它等于凭空消失，
       而且一句话都不会说。关掉之后回落到现成的「扫描页渲染成图」，图能并、也说得清。
    4. 只有一份时**原样退回单份那条路**（含直发），行为逐字不变。
    """
    items = [Path(str(p)) for p in paths]
    if not items:
        return Content(note="一份文件都没有。")
    if len(items) == 1:
        return read_content(items[0], known=known)

    out = Content(path=str(items[0]), kind="multi", fmt="multi")
    cfg = _cfg()
    chunks: list[str] = []
    methods: list[str] = []
    ok_names: list[str] = []
    bad: list[str] = []
    for i, p in enumerate(items, start=1):
        got = read_content(p, allow_direct=False)
        head = f"【第 {i} 份 / 共 {len(items)} 份：{p.name}】"
        if not got.ok:
            bad.append(p.name)
            out.flags.append(f"{p.name}：没读出内容——{got.note or '这一份没能读'}")
            continue
        ok_names.append(p.name)
        out.pages += got.pages
        out.images.extend(got.images)
        out.truncated = out.truncated or got.truncated
        if got.method and got.method not in methods:
            methods.append(got.method)
        for name, grid in got.grids:
            out.grids.append((f"{p.name}·{name}" if name else p.name, grid))
        if got.text.strip():
            chunks.append(head + "\n" + got.text)
        else:
            chunks.append(head + "\n（这一份没有可读的电子文字："
                          + (got.note or "只有图") + "）")
        out.flags.extend(f"{p.name}：{flag}" for flag in got.flags)

    if not ok_names:
        out.note = f"{len(items)} 份文件一份都没读出来：" + "、".join(bad)
        return out
    text, clipped = _clip_text("\n\n".join(chunks), cfg)
    out.text = text
    out.truncated = out.truncated or clipped
    if clipped:
        out.flags.append("几份文件加起来太长，超出上限的那部分没有进来"
                         "（上限在 config/formats.yaml 的 text.max_chars）")
    out.method = "；".join(methods) or "逐份读出"
    out.ok = True
    bits = [f"{len(items)} 份文件", f"{len(ok_names)} 份读出了内容"]
    if bad:
        bits.append(f"{len(bad)} 份没读出来（" + "、".join(bad) + "）")
    if out.images:
        bits.append(f"{len(out.images)} 页只能靠视觉模型认")
    out.note = "；".join(bits)
    return out


def _read_text(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "txt"
    text = _decode(p.read_bytes())
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.text.strip())
    out.method = "文本文件直接读取"
    out.note = (f"读出 {len(text)} 字" + ("（超过上限，只取前面一段）" if out.truncated else "")
                if out.ok else "这份文本文件是空的。")


def _trim_grid(grid) -> list[list[str]]:
    """把 read_grids 补齐到列上限的空格子裁掉，按真正有值的最宽一行算。"""
    rows = [[("" if c is None else str(c)) for c in row] for row in grid]
    rows = [r for r in rows if any(c.strip() for c in r)]
    width = 0
    for r in rows:
        last = 0
        for i, c in enumerate(r):
            if c.strip():
                last = i + 1
        width = max(width, last)
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows]


def _read_sheet(p: Path, out: Content, cfg: dict, got: Sniff | None = None) -> None:
    """Excel / CSV：本来就是表，逐格读出来摆着，不需要模型。

    **按内容判出来的格式要一路交到读的那一步**（2026-09-16 对抗式复核查出）：
    `read_grids` 原先只看 `p.suffix`，于是一份改名成「料单.txt」或从云端取回来
    （按 oss_key 命名、没有后缀）的 xls，判档判对了、读出来是 0 张表，
    note 还说它「是不是网页伪装的假 Excel」——对一份完好的 BIFF8 说假话（铁律 3/6），
    人照着那句去「另存为真 .xlsx」也救不了。
    """
    from bll.check.table_read import read_grids

    out.fmt = "sheet"
    lines: list[str] = []
    for name, grid, _n_rows, _n_cols in read_grids(p, fmt=_sheet_fmt(p, got)):
        cells = _trim_grid(grid)
        if not cells:
            continue
        out.grids.append((name or p.stem, cells))
        if name:
            lines.append(f"【工作表 {name}】")
        lines.extend("\t".join(row) for row in cells)
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.ok = bool(out.grids)
    out.method = "逐格读取（xlrd / openpyxl / csv）"
    out.note = (f"读出 {len(out.grids)} 张表、共 {sum(len(g) for _n, g in out.grids)} 行"
                if out.ok else _sheet_why(p, got))


def _sheet_why(p: Path, got: "Sniff | None") -> str:
    """一张表读不出格子时说什么。

    **「是不是网页伪装的假 Excel」只在真判成那一档时才成立**（2026-09-16 对抗式复核）：
    在此之前它是通用说辞，于是一份完好的 BIFF8（只是没带后缀）、一份 utf-8-sig 的 csv
    都被这么说，还把人往「另存为真 .xlsx」这个解决不了问题的方向指（铁律 3/6）。
    """
    if got is not None and got.kind == "xls_html":
        return ("这其实是一张网页表格改了名字（不少 ERP 的「导出 Excel」就是这样），"
                "用 Excel 或 WPS 打开、另存为真 .xlsx 再放进来。")
    return ("这份表格里没读出任何有内容的格子——它可能是空的，"
            "也可能整张表都是图片或公式截图。用 Excel 打开看一眼里面有没有字。")


def _sheet_fmt(p: Path, got: "Sniff | None") -> str:
    """这份表是 csv / xls / xlsx 里的哪一种——**看内容，不看后缀**。

    2026-09-17 判据搬去 `bll/formats/sniff.sheet_format`（核对框那边也要用同一句），
    这里只剩委托。名字留着：本模块内几处调用与测试都按这个名字写着。
    """
    return sheet_format(p, got)


def _read_docx(p: Path, out: Content, cfg: dict) -> None:
    from bll.parsers.docx_io import read_docx

    out.fmt = "docx"
    data = read_docx(p)
    paragraphs = list(data.get("paragraphs") or [])
    tables = list(data.get("tables") or [])
    lines = list(paragraphs)
    for i, table in enumerate(tables, start=1):
        rows = [list(row) for row in table if any(str(c).strip() for c in row)]
        if not rows:
            continue
        out.grids.append((f"表格{i}", rows))
        lines.append(f"【表格{i}】")
        lines.extend("\t".join(row) for row in rows)
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.ok = bool(out.text.strip())
    out.method = "python-docx 读段落与表格"
    out.note = (f"读出 {len(paragraphs)} 段文字、{len(out.grids)} 张表格" if out.ok
                else "这份 Word 里没读出文字（可能整页是图片）。"
                     "整页是图片的 Word 请先另存为 PDF 或截图再放进来。")


# ---------------------------------------------------------------- PDF

def _read_pdf(p: Path, out: Content, cfg: dict, got: Sniff, *,
              allow_direct: bool = True) -> None:
    """PDF：**逐页**决定走文字还是走图，两种页并进同一份 Content。"""
    pdf_cfg = cfg.get("pdf") or {}
    max_text_pages = int(pdf_cfg.get("max_text_pages", 60))
    max_scan_pages = int(pdf_cfg.get("max_scan_pages", 5))
    min_chars = int(pdf_cfg.get("min_page_chars", 8))

    pages, total, why = _pdf_text_pages(p, max_text_pages)
    out.pages = total
    if why and not pages:
        # 判档那边已经说过原因；仍然试过文字层了，抽不出就按扫描件走图
        out.flags.append(why)
    text_pages = [(i, t) for i, t in pages if len(t.strip()) >= min_chars]
    blank_pages = [i for i, t in pages if len(t.strip()) < min_chars]
    beyond = [i for i in range(len(pages) + 1, total + 1)]

    if text_pages:
        _fill_pdf_text(p, out, cfg, text_pages, got)
    if blank_pages:
        if allow_direct and _wants_direct(cfg) and not text_pages and total <= _direct_cap(cfg):
            # 整份没有文字层（真扫描件）：**整份交给模型自己 OCR**，比我们渲染成图再打视觉准
            try:
                out.raw_pdf = (p.name, p.read_bytes())
            except OSError as exc:
                print(f"[content] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        if out.raw_pdf is None:
            _fill_pdf_images(p, out, cfg, blank_pages, max_scan_pages)

    if not out.text.strip() and not out.images and out.raw_pdf is None:
        out.note = (why or "这份 PDF 里既抽不出文字层，也渲染不出页面。")
        return
    out.ok = True
    out.fmt = ("pdf_text" if text_pages and not out.images and out.raw_pdf is None
               else "pdf_scan" if (out.images or out.raw_pdf) and not text_pages else "pdf_mixed")
    bits = [f"{got.zh}，共 {total} 页"]
    if text_pages:
        bits.append(f"其中 {len(text_pages)} 页抽到了文字层")
    if out.raw_pdf is not None:
        bits.append("没有文字层，整份交给 qwen 自己认（它会 OCR，比渲染成图再看更准）")
    if out.images:
        bits.append(f"{len(out.images)} 页没有文字层，渲染成图交给视觉模型认")
    out.note = "；".join(bits)
    # **走了整份直发就不该再说这句**：那几页不是「没进来」，是整份交给模型自己认了
    if out.raw_pdf is None and blank_pages and len(out.images) < len(blank_pages):
        missed = blank_pages[len(out.images):]
        out.truncated = True
        out.flags.append(f"第 {_page_list(missed)} 页没有文字层，也超过了这一次渲染的页数上限"
                         f"（{max_scan_pages} 页），这几页的内容没有进来")
    if beyond and out.raw_pdf is None:
        # **走了整份直发就不该说这句**（2026-09-16 对抗式复核查出的第二处，
        # f7ea661 只给上面那一支加了守卫）：整份 70 页都挂给模型了，
        # 而产物上一行刚说完「整份交给 qwen 自己认」，下一行说「第 61 页往后没有进来」
        # ——两行自相矛盾，后一句是假话，人会照着去拆 PDF 重跑或手工补录已经在里面的那几页。
        out.truncated = True
        out.flags.append(f"这份 PDF 共 {total} 页，这一次只处理了前 {len(pages)} 页，"
                         f"第 {len(pages) + 1} 页往后没有进来")
    out.method = ("pdfium 读 PDF 文字层" + ("（表格另用 pdfplumber 划过行列）" if out.grids else "")
                  if text_pages else "扫描页渲染成图，交给视觉模型")
    if got.kind == "pdf_vector":
        out.flags.append("这份被判成矢量图纸，下面的文字是图上散着的标注，本来就不是一张表；"
                         "要把它转成 CAD，选「PDF 矢量图纸转 DXF」那一条")


def _wants_direct(cfg: dict) -> bool:
    """扫描件要不要整份直发给模型（`config/formats.yaml` 的 `pdf.direct`，铁律 4）。"""
    return bool((cfg.get("pdf") or {}).get("direct", True))


def _direct_cap(cfg: dict) -> int:
    """一次最多直发多少页。缺省取平台实测的硬上限。"""
    return int((cfg.get("pdf") or {}).get("max_direct_pages", PDF_DIRECT_MAX_PAGES))


def _page_list(nums: list[int]) -> str:
    """[3,4,5,9] → 「3、4、5、9」；太多就收成前几个 + 总数（收成一条也要给总数，
    同 CLAUDE.md 核对那条「一边有一边没有的编号收成一条也要给总数与例子」）。"""
    if len(nums) <= 8:
        return "、".join(str(n) for n in nums)
    return "、".join(str(n) for n in nums[:8]) + f" 等共 {len(nums)}"


def _pdf_text_pages(p: Path, max_pages: int) -> tuple[list[tuple[int, str]], int, str]:
    """逐页抽文字层。返回 ([(页码, 文字)], 总页数, 读不了的中文原因)。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return [], 0, "这台机器缺少 pypdfium2，读不了 PDF。"
    try:
        doc = pdfium.PdfDocument(str(p))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] PDF 打不开 {p}: {exc!r}", file=sys.stderr, flush=True)
        return [], 0, _pdf_open_error(exc)
    try:
        total = len(doc)
        out: list[tuple[int, str]] = []
        for i in range(min(total, max_pages)):
            page = doc[i]
            try:
                tp = page.get_textpage()
                try:
                    out.append((i + 1, tp.get_text_range() or ""))
                finally:
                    tp.close()
            finally:
                page.close()
        return out, total, ""
    finally:
        doc.close()


def _pdf_open_error(exc: Exception) -> str:
    """打不开 PDF 的中文原因。异常类名只进日志（铁律 6）。"""
    text = str(exc).lower()
    if "password" in text or "encrypt" in text:
        return "这份 PDF 有打开口令，先用 Acrobat / WPS 去掉口令再放进来。"
    return "这份 PDF 打不开——可能没传完、已损坏，或者加了打开口令。"


def _fill_pdf_text(p: Path, out: Content, cfg: dict, pages: list[tuple[int, str]],
                   got: Sniff) -> None:
    """有文字层的页：文字 + （只对 pdf_text）pdfplumber 划出来的表。"""
    from bll.dwg.pdf_vector import _looks_cid_broken  # noqa: PLC2701 - 同仓，共用同一套判据

    broken = [i for i, t in pages if t.strip() and _looks_cid_broken(t)]
    if broken:
        out.flags.append(f"第 {_page_list(broken)} 页的字体缺编码表，抽出来是乱码，"
                         "这几页的文字不可信——要这几页的内容，把它们截图之后单独放进来")

    # **划不划表看这几页有没有文字层，不看整份判成了什么**（2026-09-16 对抗式复核查出）：
    # 整份的 `got.kind` 由 `classify_pdf` **只看第 1 页**定下来，于是第 1 页是扫描页 /
    # 空白页 / 整页底图时，后面真正的合同正文页一张表都不划——而这条划表正是为了
    # 挡住「只抽纯文字层会把表格的行边界拼没」（本文件头有留档，真实合同上实测过）。
    # 实测：同一页单独放进来划出 12×8，拼在一张扫描页后面就是 0 张。
    # 要挡的只有矢量图纸（pdfplumber 在那上面有 89 秒的记录）。
    tables = _pdf_tables(p, cfg, [i for i, _t in pages]) if got.kind != "pdf_vector" else {}
    chunks: list[str] = []
    for i, text in pages:
        if not text.strip():
            continue
        chunks.append(f"【第 {i} 页】\n{text.rstrip()}")
        for k, grid in enumerate(tables.get(i, []), start=1):
            out.grids.append((f"第{i}页表{k}", grid))
            body = "\n".join("\t".join(cell for cell in row) for row in grid)
            chunks.append(f"【第 {i} 页 · 表 {k}（列已经按版面对齐，以这一份为准）】\n{body}")
    text, clipped = _clip_text("\n".join(chunks), cfg)
    out.text = text
    out.truncated = out.truncated or clipped
    if clipped:
        out.flags.append("文字超过了一次能发出去的上限，后面的内容没有进来")
    if out.grids:
        out.flags.append(f"这份 PDF 上划出了 {len(out.grids)} 张表，列与行已经按版面对齐——"
                         "整理的时候以对齐好的那几张为准")


def _pdf_tables(p: Path, cfg: dict, page_nos: list[int]) -> dict[int, list[list[list[str]]]]:
    """用 pdfplumber 逐页划表。**只给 pdf_text 用**（矢量图纸上它有 89 秒的记录）。

    划不出来就返回空——那不是错，很多 PDF 本来就没有表格线。
    """
    pdf_cfg = cfg.get("pdf") or {}
    if not bool(pdf_cfg.get("tables", True)):
        return {}
    cap = int(pdf_cfg.get("max_table_pages", 20))
    wanted = set(page_nos[:cap])
    out: dict[int, list[list[list[str]]]] = {}
    try:
        import pdfplumber
    except ImportError:
        return {}
    try:
        with pdfplumber.open(str(p)) as pdf:
            for i, page in enumerate(pdf.pages, start=1):
                if i not in wanted:
                    continue
                for raw in page.extract_tables() or []:
                    grid = [[("" if c is None else str(c).replace("\n", " ").strip())
                             for c in row] for row in raw]
                    grid = [r for r in grid if any(c for c in r)]
                    if len(grid) >= 2 and len(grid[0]) >= 2:
                        out.setdefault(i, []).append(grid)
    except Exception as exc:  # noqa: BLE001 - 划不出表不该让整份读取失败
        print(f"[content] pdfplumber 划表失败 {p}: {exc!r}", file=sys.stderr, flush=True)
        return {}
    return out


def _fill_pdf_images(p: Path, out: Content, cfg: dict, page_nos: list[int],
                     max_pages: int) -> None:
    """没有文字层的页：渲染成 PNG 交给视觉模型。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return
    pdf_cfg = cfg.get("pdf") or {}
    dpi = float(pdf_cfg.get("render_dpi", 200))
    max_px = int(pdf_cfg.get("max_render_pixels", 40_000_000))
    try:
        doc = pdfium.PdfDocument(str(p))
    except Exception:  # noqa: BLE001 - 上面抽文字层时已经说过原因
        return
    try:
        for no in page_nos[:max_pages]:
            page = doc[no - 1]
            try:
                data = _render_one(page, dpi, max_px)
            finally:
                page.close()
            if data:
                out.images.append(data)
    finally:
        doc.close()


def _render_one(page, dpi: float, max_px: int) -> bytes:
    """渲一页成 PNG。页框特别大时自动降倍数，别渲出一张谁也打不开的巨图。"""
    scale = dpi / 72.0
    width, height = page.get_size()
    px = (width * scale) * (height * scale)
    if max_px and px > max_px:
        scale *= (max_px / px) ** 0.5
    try:
        image = page.render(scale=scale).to_pil()
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 细节进日志
        print(f"[content] 渲染这一页失败: {exc!r}", file=sys.stderr, flush=True)
        return b""


# ---------------------------------------------------------------- 图片 / 图纸

def _read_image(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "image"
    data = p.read_bytes()
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("JPEG", "PNG"):
                # 视觉接口只收 jpeg/png；多帧的取第一帧
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="PNG")
                data = buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] 图片读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.note = "这张图片打不开（格式损坏，或者根本不是图片）。"
        return
    out.images.append(data)
    out.pages = 1
    out.ok = True
    out.method = "图片交给视觉模型"
    out.note = "一张图片，内容要由视觉模型认"


def _read_drawing(p: Path, out: Content, cfg: dict) -> None:
    from bll.drawings import open_any_drawing

    out.fmt = "drawing"
    drawing = open_any_drawing(p)
    texts = [t for t in (drawing.texts or []) if str(t).strip()]
    text = "\n".join(str(t) for t in texts)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(texts)
    out.method = "读图纸里的文字实体（TEXT / MTEXT / 块属性）"
    out.note = (f"图纸里读出 {len(texts)} 条文字" if out.ok
                else (drawing.note or "这份图纸里没读出文字（天正代理实体或纯线条图）。"))
    if out.ok:
        out.flags.append("图纸上的文字是散着的标注，本来就不是一张表；整理出来的行列要人核对")


def first_page_png(path: str | Path) -> tuple[bytes, str]:
    """一份文件 → 第一页（张）PNG 字节。给「图片转 CAD」那两条吃 PDF 用。

    **一律渲染第 1 页**，不再去 PDF 里抠最大的那张内嵌图——2026-09-16 实测那样会把
    合同里那枚倒着的公章、价格表里的车间照片当成「第一页」发出去。
    """
    p = Path(str(path))
    got = sniff(p)
    if got.kind == "image":
        c = Content(path=str(p))
        _read_image(p, c, _cfg())
        if not c.images:
            return b"", c.note or "这张图片打不开。"
        return c.images[0], ""
    if not got.is_pdf:
        return b"", got.why or f"「{p.name}」不是图片，也不是 PDF。"
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return b"", "这台机器缺少 pypdfium2，读不了 PDF。"
    try:
        doc = pdfium.PdfDocument(str(p))
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] PDF 打不开 {p}: {exc!r}", file=sys.stderr, flush=True)
        return b"", _pdf_open_error(exc)
    try:
        if not len(doc):
            return b"", "这份 PDF 没有页面。"
        pdf_cfg = _cfg().get("pdf") or {}
        page = doc[0]
        try:
            data = _render_one(page, float(pdf_cfg.get("render_dpi", 200)),
                               int(pdf_cfg.get("max_render_pixels", 40_000_000)))
        finally:
            page.close()
    finally:
        doc.close()
    if not data:
        return b"", "这份 PDF 的第一页渲染不出来。"
    return data, ""
