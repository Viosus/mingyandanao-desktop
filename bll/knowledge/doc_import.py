"""把一份整的资料（国标 PDF、作业指导书 Word）读成一页「参考资料」（`kind = reference`）。

2026-09-30 用户：「首先要录入所有国标文档和深加工工艺。国标的录入和整理基本上是一次性的，因为行业通用」
「可以用最新版，以及原文可以每次都录入一遍，你加工好存在我 d 盘里面备份」。
所以这里只做**确定性的整理**——抽文字、去页眉页脚、按条款切、每条写上完整的条款路径——不调模型、不改写
一个字（铁律 1：整理错一条，后面每次检索都错）。产物是一页，正文里用 `### ` 标题行分条，
`retrieve.chunks_of` 照它切；存公司库或导出成 `.erpfkb.md` 都是这一份。

**国标原文不随安装包发**（GB/T 有版权）：每家公司用自己手里的文件在知识库页导入一次，存进自己公司的库。

三条踩出来的口径（同日拿 4 份 2025 版国标实跑）：
1. **条款号只认「往后走」的**：正文里「15mm 内」「2.5;对于」这种数字开头的行不是条款，判据是
   条号要比上一个大、且章号只许往下一章走一步（`_accept_heading`）；
2. **页码按页去**：每页最后一行是阿拉伯 / 罗马数字的才当页码丢掉，不在全文里删「单独一个数字」的行
   ——表格里一格一行的数值会被一起删掉；
3. **认不出条款结构就按段落存**（不是国标的 PDF、扫描件转出来的乱序文字），并在 `note` 里说清，
   别交一份切得乱七八糟的「条款」。

**切法（2026-10-10）**：国标照旧按条款；没有标题可切的文档按 `knowledge.yaml` 的 `import.strategy`——缺省 `auto`
（按段落存，检索时按段落攒到 `search.chunk_tokens` 一段）；`semantic` 时把相邻、说同一件事的段落按向量相似度并成一段，
写回正文成 `### 第 N 段：首句` 标题行（`chunking.semantic_groups` / `semantic_markup`，用户「以后有很多零碎的文档一个文档
就写一个主题，可能语义去切会更好」）。按意思并段要算向量（`vectors.embed_texts`，走模型服务）：算不了就按段落存并在
`warnings` 里说一句，**不静默**。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from bll.knowledge.model import REFERENCE_DOC_KIND, Page, auto_industry, slugify, tag_industry  # noqa: F401

REFERENCE_KIND = "reference"
#: 参考资料页的「单据」那一格（`REFERENCE_DOC_KIND`，定义挪进了 `model`）**恒填一个值**（2026-09-30）：0.11.0 及以前的
#: 客户端不认得 `reference` 这一类，会把它当普通知识页按标签整页带进每一次提示词（钻孔、钻铣那几份只有几百字，装得进预算）；
#: 而老客户端判「单据」那一格是「这一次认出的单据种类里有它才带」，从来没有哪种单据叫这个名字，
#: 于是老机器上自然跳过。新版本不看这一格（`assemble` 直接按类型跳过）。
#: 2026-10-26 起这一格有两个值：认出封面标准号的国标写「行业通识」（`model.INDUSTRY_DOC_KIND`，`tag_industry`），
#: 别的照旧写「参考资料」。

_STD_RE = re.compile(r"^(GB(?:\s*/\s*T)?)\s*(\d{4,5}(?:\.\d{1,2})?)\s*[—\-－–]+\s*(\d{4})$")
_REPLACE_RE = re.compile(r"^代替\s*(.+)$")
_DATES_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*发布\s*(\d{4}-\d{2}-\d{2})\s*实施")
_HEAD_RE = re.compile(r"^((?:\d{1,2}|[A-H])(?:\.\d{1,2}){0,4})\s*([一-鿿（(“\"].{0,80})$")
#: 附录的标题行：**整行**就是「附录 A」（后面至多跟「(资料性)」）。同日实测：正文注释折行成
#: 「…见\n附录 D。」，只认行首的写法把它当成了附录标题，第 6 章往后的条款全被吞进了附录 D
_APPENDIX_RE = re.compile(r"^附\s*录\s*([A-H])\s*(?:[（(]\s*(?:资料性|规范性)\s*[)）].*)?$")
_ROMAN = set("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX")
_TOC_RE = re.compile(r"…{2,}|\.{6,}")


@dataclass
class Imported:
    page: Page | None = None
    ok: bool = False
    note: str = ""
    clauses: int = 0
    chars: int = 0
    warnings: list[str] = field(default_factory=list)


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def import_strategy(cfg: dict | None = None) -> tuple[str, float, int]:
    """(切法 auto / semantic, 按意思并段的相似度门槛, 一段最多约几个 token)。认不得的切法当 auto。"""
    from bll.knowledge.config import settings

    got = settings(cfg)
    imp = got.get("import") or {}
    strategy = str(imp.get("strategy") or "auto").strip().lower()
    if strategy not in ("auto", "semantic"):
        strategy = "auto"
    try:
        threshold = float(imp.get("semantic_threshold") or 0.6)
    except (TypeError, ValueError):
        threshold = 0.6
    try:
        max_tokens = max(50, int((got.get("search") or {}).get("chunk_tokens") or 1000))
    except (TypeError, ValueError):
        max_tokens = 1000
    return strategy, threshold, max_tokens


def group_by_meaning(got: Imported, *, cfg: dict | None = None) -> None:
    """没有标题可切的一页：`import.strategy = semantic` 时按意思把相邻段落并成几段，写回 `got.page.body`。
    auto 不动；算不了向量就不动并在 `got.warnings` 里说一句。永不抛。"""
    if got.page is None:
        return
    strategy, threshold, max_tokens = import_strategy(cfg)
    if strategy != "semantic":
        return
    from bll.knowledge import chunking

    units = chunking.paragraphs(got.page.body)
    if len(units) < 2:
        return
    from bll.knowledge import vectors

    ok, why = vectors.usable(cfg)
    if not ok:
        got.warnings.append(f"没有按意思并段（{why}），按段落存了。")
        return
    try:
        vecs = vectors.embed_texts(units, cfg=cfg)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错已是人话
        got.warnings.append(f"没有按意思并段（{exc}），按段落存了。")
        return
    if len(vecs) != len(units):
        got.warnings.append("没有按意思并段（模型回的向量数对不上），按段落存了。")
        return
    groups = chunking.semantic_groups([chunking.approx_tokens(u) for u in units], vecs,
                                      max_tokens=max_tokens, threshold=threshold)
    got.page.body = chunking.semantic_markup(units, groups)
    got.clauses = len(groups)
    got.chars = len(got.page.body)
    got.note = f"{got.page.title}：按意思并成 {len(groups)} 段，{got.chars} 字。"


def _squash_cjk(text: str) -> str:
    """「中 空 玻 璃」→「中空玻璃」（封面上的大字常常一字一空格）。英文与数字之间的空格不动。"""
    return re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", text)


def _is_page_no(line: str) -> bool:
    s = line.strip()
    return bool(s) and (s.isdigit() and len(s) <= 3 or all(ch in _ROMAN for ch in s))


# ---------------------------------------------------------------- PDF（国标）

def _pdf_pages(path: Path) -> list[str]:
    """逐页抽文字层。**每一次碰 pdfium 都在 `pdfium_guard.held()` 里，一页一段、当场显式关**
    （2026-10-04 erpf-39 复核实测：PDFium 不是线程安全的，两个线程同时开 / 读 / 关 PDF 进程当场没了，
    日志一个字不留；知识库「从文件导入」在界面线程上调这里，同时收件箱 / 核对框后台在读 PDF 就会撞上）。
    一段里只做 pdfium 的事：不发信号、不调回调、不拿别的锁（见 `bll/pdfium_guard.py` 文件头）。
    行尾断字记号换回「-」（`content.page_text`，2026-12-14：原先 U+FFFE 照原样存进了库）。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard
    from bll.formats.content import page_text

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(path))
    try:
        out: list[str] = []
        with pdfium_guard.held():
            total = len(doc)
        for i in range(total):
            with pdfium_guard.held():
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    try:
                        out.append(page_text(tp))
                    finally:
                        tp.close()
                finally:
                    page.close()
        return out
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


@dataclass
class _Cover:
    code: str = ""          # GB/T 11944-2025
    title: str = ""         # 中空玻璃
    replaces: str = ""
    issued: str = ""
    effective: str = ""


def _cover(first_page: str) -> _Cover:
    got = _Cover()
    lines = [_nfkc(x).strip() for x in first_page.splitlines() if x.strip()]
    at = -1
    for i, line in enumerate(lines):
        m = _STD_RE.match(line.replace(" ", ""))
        if m:
            prefix = "GB/T" if "/" in m.group(1) else "GB"
            got.code = f"{prefix} {m.group(2)}-{m.group(3)}"
            at = i
            break
    if at < 0:
        return got
    title: list[str] = []
    for line in lines[at + 1:]:
        rep = _REPLACE_RE.match(line)
        if rep:
            got.replaces = re.sub(r"\s*[—\-－–]+\s*", "-", rep.group(1).replace(" ", ""))
            got.replaces = re.sub(r"^(GB/T|GB)", r"\1 ", got.replaces)
            continue
        dates = _DATES_RE.search(line.replace(" ", ""))
        if dates:
            got.issued, got.effective = dates.group(1), dates.group(2)
            break
        if re.search(r"[A-Za-z]{3,}", line):
            continue                        # 英文名
        if re.search(r"[一-鿿]", line):
            title.append(_squash_cjk(line))
    # 转成 Word 的国标封面上是「第 2 部分 :钢化玻璃」：数字与汉字之间、冒号两边的空格去掉（同 PDF 那几份的「第3部分：夹层玻璃」）
    got.title = re.sub(r"\s*：\s*", "：", " ".join(title).replace(":", "："))
    got.title = re.sub(r"(?<=[一-鿿])\s+(?=\d)|(?<=\d)\s+(?=[一-鿿])", "", got.title)
    return got


def _clean_pages(pages: list[str], code: str) -> list[str]:
    """去页眉（标准号）、页码（每页最后一行的数字）、目录行。返回整份的行。"""
    bare = code.replace(" ", "").replace("-", "") if code else ""
    out: list[str] = []
    for text in pages:
        lines = []
        for raw in text.replace("\f", "\n").splitlines():
            s = _nfkc(raw).strip()
            if not s or _TOC_RE.search(s):
                continue
            if bare and re.sub(r"[\s—\-－–]+", "", s) == bare:
                continue                    # 页眉上的标准号（先去掉它，页码才会落到最后一行）
            lines.append(s)
        while lines and _is_page_no(lines[-1]):
            lines.pop()                     # 页码
        out.extend(lines)
    return out


def _key(num: str) -> tuple:
    return tuple((0, int(p)) if p.isdigit() else (1, ord(p)) for p in num.split("."))


def _accept_heading(k: tuple, last: tuple) -> bool:
    """条号要比上一个大；正文章号只许原地或往下一章走一步；附录（字母）在正文之后。"""
    if k <= last:
        return False
    if k[0][0] == 0 and last[0][0] == 0:
        return k[0][1] in (last[0][1], last[0][1] + 1)
    return k[0][0] == 1


def _clause_body(lines: list[str]) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """按条款切。返回 ([(条款路径, 正文行)], 前言的行)。"""
    start = next((i for i, s in enumerate(lines) if re.match(r"^1\s*范\s*围$", s.replace(" ", " "))), -1)
    if start < 0:
        start = next((i for i, s in enumerate(lines) if re.match(r"^1\s*范\s*围", s)), -1)
    preface: list[str] = []
    if start > 0:
        head = lines[:start]
        at = next((i for i, s in enumerate(head) if re.sub(r"\s+", "", s) == "前言"), -1)
        if at >= 0:
            for s in head[at + 1:]:
                if s.startswith(("请注意本文件", "本文件由", "本文件起草单位", "本文件主要起草人")):
                    break
                preface.append(s)
    units: list[tuple[str, list[str]]] = []
    path: dict[int, str] = {}
    last: tuple = ((0, 0),)
    cur: list[str] | None = None
    for s in lines[max(start, 0):]:
        app = _APPENDIX_RE.match(s)
        if app:
            k = ((1, ord(app.group(1))),)
            if k > last:
                last = k
                path = {0: f"附录 {app.group(1)}"}
                cur = []
                units.append((path[0], cur))
                continue
        m = _HEAD_RE.match(s)
        if m:
            num, rest = m.group(1), m.group(2).strip()
            k = _key(num)
            # 章标题（不带点的号）里不会有数字与 √○ 这类记号：同日实测夹层玻璃那份的检验项目表
            # 一行一个序号（「8 耐热性能 5.9 6.8 √ ○」），一路 +1 被当成了第 8～13 章
            table_row = "." not in num and (re.search(r"[\d√○●×—]", rest) or len(rest) > 20)
            if not table_row and _accept_heading(k, last):
                last = k
                depth = num.count(".") + (1 if num[0].isalpha() else 0)
                short = len(rest) <= 30 and not re.search(r"[，。；,;]", rest)
                path = {d: v for d, v in path.items() if d < depth}
                path[depth] = f"{num} {rest}" if short else num
                cur = [] if short else [rest]
                units.append((" > ".join(path[d] for d in sorted(path)), cur))
                continue
        if cur is not None:
            cur.append(s)
    return units, preface


def _standard_page(got: Imported, cover: _Cover, units, preface: list[str], name: str) -> Imported:
    """认出封面标准号、按条款切得开的一份国标 → 一页（标题「标准号 名称」、开头一句发布实施代替、条款标题行）。
    国标 PDF 与转成 Word 的国标共用这一份（2026-10-26）。认出来的就是国标：打上行业通识。"""
    title = f"{cover.code} {cover.title}".strip()
    meta = [f"{title}"]
    if cover.issued or cover.effective:
        meta.append(f"{cover.issued} 发布，{cover.effective} 实施" if cover.issued else f"{cover.effective} 实施")
    if cover.replaces:
        meta.append(f"代替 {cover.replaces}")
    body = ["；".join(meta) + "。"]
    if preface:
        body += ["### 前言", *preface]
    for heading, rows in units:
        if not rows:
            continue
        body += [f"### {heading}", *rows]
    page = Page(slug=slugify(cover.code.replace("/", "-")), title=title, body="\n".join(body),
                kind=REFERENCE_KIND, feature="any", doc_kind=REFERENCE_DOC_KIND,
                source_ref=f"从文件导入：{name}", match_terms=())
    tag_industry(page)              # 认出封面标准号、按条款切得开的就是国标：行业通识（2026-10-26）
    got.page, got.ok, got.clauses = page, True, len([u for u in units if u[1]])
    got.chars = len(page.body)
    got.note = f"{title}：按条款切成 {got.clauses} 条，{got.chars} 字。"
    return got


#: 国标 PDF 转出来的 Word：条号里夹着空格（「5. 1」「6. 8.2. 1」）、小数也是（「63. 5 mm」）
_SPACED_DOT_RE = re.compile(r"(?<=\d)\s*\.\s+(?=\d)|(?<=\d)\s+\.\s*(?=\d)")
#: 封面上标准号后面紧接着「代替 …」写在同一行（「GB/T 15763.2—2025代替 GB 15763.2—2005」）
_REPLACES_SAME_LINE_RE = re.compile(r"(\d{4})\s*(代替\s*\S)")


def _word_standard(blocks, name: str) -> Imported | None:
    """一份 Word 是不是转成 Word 的国标（2026-10-26，厂里给的 GB/T 15763.2-2025 就是这样）：封面认得出标准号、
    按条款切得开 10 条以上，就照国标 PDF 那条路存（`_standard_page`）。认不出回 None，照 Word 那条路走。"""
    lines: list[str] = []
    for _style, text in blocks:
        text = _nfkc(text).strip()
        if not text:
            continue
        text = _SPACED_DOT_RE.sub(".", text)
        lines += [x.strip() for x in _REPLACES_SAME_LINE_RE.sub(r"\1\n\2", text).split("\n") if x.strip()]
    cover = _cover("\n".join(lines[:40]))
    if not cover.code:
        return None
    units, preface = _clause_body(lines)
    if len(units) < 10:
        return None
    return _standard_page(Imported(), cover, units, preface, name)


def from_standard_pdf(path: str | Path, *, cfg: dict | None = None) -> Imported:
    """一份国标 PDF → 一页参考资料。封面认不出标准号就按普通 PDF 资料存（`import.strategy` 管那一支怎么切）。"""
    p = Path(path)
    got = Imported()
    try:
        pages = _pdf_pages(p)
    except Exception as exc:  # noqa: BLE001 - 坏文件说人话
        got.note = f"这份 PDF 打不开（{exc.__class__.__name__}）。"
        return got
    text_chars = sum(len(x.strip()) for x in pages)
    if text_chars < 200:
        got.note = "这份 PDF 没有文字层（像是扫描件），程序抽不出字，没有导入。"
        return got
    cover = _cover(pages[0] if pages else "")
    lines = _clean_pages(pages, cover.code)
    units, preface = _clause_body(lines) if cover.code else ([], [])
    if cover.code and len(units) >= 10:
        return _standard_page(got, cover, units, preface, p.name)
    # 认不出条款结构：按段落存（`retrieve.chunks_of` 没有标题行时按空行分段）
    body = "\n".join(lines)
    title = p.stem
    page = Page(slug=slugify(title), title=title, body=body, kind=REFERENCE_KIND, feature="any",
                doc_kind=REFERENCE_DOC_KIND, source_ref=f"从文件导入：{p.name}")
    got.page, got.ok, got.chars = page, True, len(body)
    got.note = f"{title}：认不出国标那种条款结构，按段落存了 {got.chars} 字。"
    if cover.code:
        tag_industry(page)
        got.warnings.append(f"封面认出是 {cover.code}，但只认出 {len(units)} 个条款，没有按条款切")
    group_by_meaning(got, cfg=cfg)
    return got


# ---------------------------------------------------------------- Word（作业指导书 / 工艺资料）

_CN_NO = "一二三四五六七八九十"
_L1_RE = re.compile(rf"^[{_CN_NO}]{{1,3}}[、.．]")
_L2_RE = re.compile(rf"^[（(][{_CN_NO}]{{1,3}}[)）]")
#: 「1、接受任务及审单」「2、进炉」这种短的编号小标题（带逗号句号的是一步操作，不是标题）
_L3_RE = re.compile(r"^\d{1,2}[、.．](?!\d)\s*[^，。；,;：:]{1,18}$")


_PAGE_NO_RE = re.compile(r"^第\s*\d+\s*页\s*共\s*\d+\s*页$")


def _docx_blocks(path: Path) -> list[tuple[str, str]]:
    """按文档顺序给出 (样式名, 文字)。

    表格：一行只有一格（作业指导书常把整段「程序」装在一个大格子里）就按格子里的段落一段一块、
    照样参与认标题；一行好几格就用「 | 」连成一块（合并格只写一次）。
    同日实测：原先把格子里的换行一律压成空格，「一、制定目的」「1、接受任务及审单」这些小标题
    全被挤进一长行，整份作业指导书只切得出一两段。
    页眉在每一页重复一遍（「锦绣前程…管理体系文件 | 文件编号…」）：同一块文字第二次出现就不再收；
    「第 1 页 共 4 页」不收。"""
    import docx
    from docx.table import Table, _Cell
    from docx.text.paragraph import Paragraph

    doc = docx.Document(str(path))
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def put(style: str, text: str) -> None:
        text = text.strip()
        if not text or _PAGE_NO_RE.match(re.sub(r"\s+", " ", text)):
            return
        key = re.sub(r"\s+", "", text)
        if style.startswith("__") and key in seen:
            return
        seen.add(key)
        out.append((style, text))

    def walk(table) -> None:
        """一张表按行读。**格子里套着的表也读**（2026-10-14 真跑查出）：作业指导书常把整页排进一个大格子、
        表套在格子里，而 `_Cell.text` 只拼格子自己的段落——钢化那份 68% 的内容、磨边那份的「磨轮配置明细表」
        「常见故障与处理」就这么整张没了，一句话都没说。只有一格的行（排版用的大格子）按格子里的先后读段落与表；
        几格的行照旧拼成一行，格子里套着的表接在这一行后面。"""
        for row in table.rows:
            cells = []
            owners = []
            for cell in row.cells:
                if not cells or cells[-1] is not cell._tc:      # noqa: SLF001 - 合并格同一个 tc
                    cells.append(cell._tc)                      # noqa: SLF001
                    owners.append(cell)
            if len(cells) == 1:
                for sub in cells[0].iterchildren():
                    sub_tag = sub.tag.rsplit("}", 1)[-1]
                    if sub_tag == "p":
                        for line in Paragraph(sub, owners[0]).text.splitlines():
                            put("__cell__", line)
                    elif sub_tag == "tbl":
                        walk(Table(sub, owners[0]))
                continue
            texts = []
            for tc in cells:
                lines = [x.strip() for x in _Cell(tc, table).text.splitlines() if x.strip()]
                if lines and (not texts or texts[-1] != lines):
                    texts.append(lines)
            if len(texts) == 1:
                for line in texts[0]:
                    put("__cell__", line)
            elif texts:
                put("__table__", " | ".join(" ".join(t) for t in texts))
            for cell in owners:
                for inner in cell.tables:
                    walk(inner)

    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            style = getattr(para.style, "name", "") or ""
            put(style, para.text)
        elif tag == "tbl":
            walk(Table(child, doc))
    return out


def _heading_level(style: str, text: str) -> int:
    name = style.lower()
    got = re.search(r"(?:heading|标题)\s*(\d)", name)
    if got:
        return int(got.group(1))
    if style == "__table__":
        return 0
    s = text.strip()
    if len(s) <= 30 and _L1_RE.match(s):
        return 1
    if len(s) <= 30 and _L2_RE.match(s):
        return 2
    if _L3_RE.match(s):
        return 3
    return 0


def _doc_title(path: Path) -> str:
    stem = re.sub(r"^\d+[.、．]\s*", "", path.stem)
    return stem.strip() or path.stem


class DocUnreadable(Exception):
    """老版 .doc 读不出来：`str(exc)` 就是给人看的那一句（`doc_io` 写的）。"""


def _is_ole2(p: Path) -> bool:
    try:
        with p.open("rb") as fh:
            return fh.read(4) == b"\xd0\xcf\x11\xe0"       # 同 from_file 那一句，4 字节就够
    except OSError:
        return False


def _doc_blocks(path: Path) -> list[tuple[str, str]]:
    """老版 .doc 按文档顺序给出 (样式名, 文字)，形状同 `_docx_blocks`（2026-10-25，`bll/parsers/doc_io`）。

    老 Word 的样式名这一版不读、段落样式空着——标题按「一、」「（一）」「1、」这些写法认（`_heading_level`
    对空样式名只看字）。表格一行几格用「 | 」连成一块，一格的行按格子里的段落一段一块（同 docx 那边）。"""
    from bll.parsers.doc_io import read_doc

    got = read_doc(path)
    if not got.ok:
        raise DocUnreadable(got.note or "老版 Word（.doc）读不出来。")
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def put(style: str, text: str) -> None:
        text = text.strip()
        if not text or _PAGE_NO_RE.match(re.sub(r"\s+", " ", text)):
            return
        key = re.sub(r"\s+", "", text)
        if style.startswith("__") and key in seen:
            return
        seen.add(key)
        out.append((style, text))

    for kind, block in got.blocks:
        if kind == "p":
            for line in str(block).splitlines():
                put("", line)
            continue
        for row in block:
            cells = [str(c) for c in row if str(c).strip()]
            if len(cells) == 1:
                for line in cells[0].splitlines():
                    put("__cell__", line)
            elif cells:
                put("__table__", " | ".join(" ".join(c.split()) for c in cells))
    for _title, text in got.extra:
        for line in str(text).splitlines():
            put("", line)
    return out


def from_word(path: str | Path, *, title: str = "", cfg: dict | None = None) -> Imported:
    """一份 Word（.docx，2026-10-25 起老版 .doc 也收）→ 一页参考资料（标题样式或「一、」「（一）」当条目标题）。
    一个标题都没有的文档按 `import.strategy` 切（`group_by_meaning`）。读不出说清，不抛。"""
    p = Path(path)
    got = Imported()
    try:
        blocks = _doc_blocks(p) if _is_ole2(p) else _docx_blocks(p)
    except DocUnreadable as exc:
        got.note = str(exc)
        return got
    except Exception:  # noqa: BLE001 - 异常类名不上屏（铁律 6；原先印「（ValueError）」）
        got.note = "这份 Word 打不开（可能损坏或加了密）。"
        return got
    std = _word_standard(blocks, p.name)
    if std is not None:
        return std
    title = title or _doc_title(p)
    body: list[str] = []
    path_: dict[int, str] = {}
    heads = 0
    for style, text in blocks:
        text = _nfkc(text).strip()
        if not text:
            continue
        level = 0 if style == "__table__" else _heading_level(style, text)
        if level:
            path_ = {d: v for d, v in path_.items() if d < level}
            path_[level] = text
            body.append("### " + " > ".join(path_[d] for d in sorted(path_)))
            heads += 1
            continue
        body.append(text)
    if not body:
        got.note = "这份 Word 里没有文字。"
        return got
    page = Page(slug=slugify(title), title=title, body="\n".join(body), kind=REFERENCE_KIND,
                feature="any", doc_kind=REFERENCE_DOC_KIND, source_ref=f"从文件导入：{p.name}")
    got.page, got.ok, got.clauses, got.chars = page, True, heads, len(page.body)
    got.note = (f"{title}：按标题切成 {heads} 节，{got.chars} 字。" if heads
                else f"{title}：没有标题可切，按段落存了 {got.chars} 字。")
    if not heads:
        group_by_meaning(got, cfg=cfg)
    return got


def from_pptx(path: str | Path, *, title: str = "") -> Imported:
    """一份 PowerPoint（2026-12-02，`bll/parsers/pptx_io`）→ 一页参考资料：一页讲义一节「### 第 N 页 标题」，
    表格逐行写成「格 | 格」。页上贴的图这里不认字（`warnings` 里点名几页只有图）；拖进公司知识那条路会让视觉模型认
    （`doc_digest.read_full`）。不调模型、不改写一个字，读不出说清、不抛。"""
    from bll.parsers.pptx_io import read_pptx

    p = Path(path)
    got = Imported()
    doc = read_pptx(p)
    if not doc.ok:
        got.note = doc.note or "这份 PowerPoint 里没读出任何一页。"
        return got
    title = title or _doc_title(p)
    body: list[str] = []
    picture_only: list[int] = []
    for s in doc.slides:
        lines = [_nfkc(t).strip() for t in s.texts if _nfkc(t).strip()]
        rows: list[str] = []
        for t, spans in zip(s.tables, s.spans):
            for r, row in enumerate(t):
                cells = [_nfkc(c).strip() for k, c in enumerate(row) if (r, k) not in spans]
                if any(cells):
                    rows.append(" | ".join(cells))
        head = _nfkc(s.title).strip() or (lines[0] if lines else "")
        if not lines and not rows:
            if s.images:
                picture_only.append(s.index)
            continue
        body.append(f"### 第 {s.index} 页" + (f" {head}" if head else ""))
        body.extend(ln for ln in lines if ln != head or s.title)
        body.extend(rows)
    if not body:
        got.note = "这份 PowerPoint 里没有文字" + ("，只有图片。" if picture_only else "。")
        return got
    page = Page(slug=slugify(title), title=title, body="\n".join(body), kind=REFERENCE_KIND,
                feature="any", doc_kind=REFERENCE_DOC_KIND, source_ref=f"从文件导入：{p.name}")
    got.page, got.ok, got.chars = page, True, len(page.body)
    got.clauses = sum(1 for ln in body if ln.startswith("### "))
    if picture_only:
        got.warnings.append("第 " + "、".join(str(i) for i in picture_only) + " 页只有图片，图上的字没有进来")
    if doc.broken:
        got.warnings.append("第 " + "、".join(str(i) for i in doc.broken) + " 页读不出来，没有进来")
    got.note = f"{title}：按页切成 {got.clauses} 节，{got.chars} 字。"
    return got


def from_file(path: str | Path, *, cfg: dict | None = None) -> Imported:
    """按内容判档：PDF 走国标那条、Word 走 Word 那条、PowerPoint 按页存（2026-12-02），别的说清读不了。"""
    from bll import errtext

    p = Path(path)
    try:
        head = p.read_bytes()[:8]
    except OSError as exc:
        return Imported(note=f"读不出这份文件：{errtext.said(exc)}")
    if head.startswith(b"%PDF"):
        return from_standard_pdf(p, cfg=cfg)
    if head.startswith(b"PK") or head.startswith(b"\xd0\xcf\x11\xe0"):
        from bll.formats.sniff import sniff

        if sniff(p).kind == "pptx":
            # 原先 zip 一律交给 Word 那条，PowerPoint 被说成「这份 Word 打不开（ValueError）」（2026-12-02 查出）
            return from_pptx(p)
        # 老版 .doc 2026-10-25 起读得了（读不出 doc_io 会说清）。Word 没有封面可认：标题开头像标准编号的算行业通识
        got = from_word(p, cfg=cfg)
        if got.page is not None:
            auto_industry(got.page)
        return got
    if is_picture(p):
        return Imported(note=PICTURE_SAID)
    return Imported(note="只收 PDF、Word 与 PowerPoint 三种资料文件。")


#: 「从文件导入」碰上一张图片时那一句（2026-12-02：原先当知识文件读，只说「存进 0 页」）。只说原因（铁律 12）
PICTURE_SAID = "这是一张图片，从文件导入不认图上的字，没有导入。"


def is_picture(path: str | Path) -> bool:
    """按内容判是不是一张图片（`sniff` 的 image 档）。判不了当不是。"""
    try:
        from bll.formats.sniff import sniff

        return sniff(Path(path)).kind == "image"
    except Exception:  # noqa: BLE001 - 判档出错就当不是图片，往下照原来那样读
        return False
