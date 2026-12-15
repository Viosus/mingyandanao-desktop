"""车间草稿本：一份图纸文件出成页之后有哪几页、每一页是什么（2026-12-02）。

定位
----
「图纸对到任务单行」分三步：这里把订单云文件夹里的**一份文件**读成 `DrawingIndex`（它有几页、每页的图框图号、
页上有哪几片玻璃、PDF 页的文字里有哪些像图号的词）→ `match.py` 拿全订单的索引照判定表对到每张任务单的每一行
（纯函数）→ `drawing_pages.py` 只把对上的那几页出成页图。读图是最慢的一步（大图十几秒到几分钟），所以**按文件的
指纹缓存**：`<data_root>/cache/shop/index/<sha 前 24 位>-v<INDEX_VERSION>.json`，命中就不再读图。

一份文件怎么成页
----
- **DWG / DXF**（`kind="dwg"`）：读图走现成的 `bll/dwg/service.open_drawing_full`（小图 + 玻璃一次读全），**不另写读图**。
  页序**就是** `bll/dwg/to_pdf` 出 PDF 时的页序：照同一个 `to_pdf._pages_of` 定页（按小图切 → 一张小图一页；切不出
  → 一个布局一页；都没有 → 整张一页），`mode` 记下用的是哪一种。出页图时 `drawing_pages` 再拿 `to_pdf` 那一次
  真用的分页（哪一种、一共几页、每页的名字）和这里记的核一遍，对不上不出图、把这份缓存丢掉。
  每页：`ref` = 图框图号（`refs.norm`），`glass_nos` = 落在这一页上的玻璃编号（`pieces` 读出的玻璃与只有编号的），
  `glass_refs` = 这几片各自的加工图号。整份图上读出的「玻璃编号对加工图号」另记在 `DrawingIndex.glass_refs`
  ——编号图上有的玻璃一张小图都不落（真图 194 片里 13 片），它的加工图号照样要能拿去对图框。
- **PDF**：矢量图纸与文字版（`kind="pdf"`）一页一页照原页序，`tokens` = 这一页文字层里像图号的整词；
  扫描件当图片（`kind="image"`，页数照旧、没有文字——扫描件上那点文字层多半是水印或 OCR，不拿来对图）。
- **图片**（`kind="image"`）：一页，没有文字，只能由排单的人指定。
- 别的文件、读不出的：`ok=False`，`said` 是那一句原因。**不抛**。

口径
----
- **只缓存读成了的**：读不出多半是一时的（这台电脑没配 CAD 通道、按了停止），记下来就成了「永远读不出」。
- 同一份内容登记成两个文件编号、两个名字时共用一份缓存：命中之后 `file_id` / `name` 换成这一次给的，
  照名字起的页名（PDF、图片、整张一页的图纸）跟着重起。
- 图上「像不像玻璃编号」由读图那一层判（`bll/dwg/glass_no`），这里不再筛；编号照关联匹配的口径归一（`norm_glass_no`）。
- 玻璃落在哪一页：`Piece.sheets` 记的是小图的**标题**（不是序号），标题重了（两个视口同名）再拿这一片在图上的
  位置（`Piece.marks`）去分；分不出就几页都算——挂上去的都还等排单的人点过，多摆一页比悄悄挑一页稳。
- PDF 页的词：NFKC、大写之后取「字母数字、中间可带 - _ .」的整串，**要同时有字母和数字**、3 到 40 个字——
  纯数字（尺寸、页码）不收，不然一个图号「101」能对上半份图纸。

纯 bll、零 Qt、不落库。读图那几样（ezdxf、pdfium）都在函数里现 import。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from bll.shop import model, refs

#: 索引的格式与读法的版本：读法改了（多读一样东西、页怎么分变了）就加一，老缓存自然作废
INDEX_VERSION = 1

KIND_DWG = "dwg"
KIND_PDF = "pdf"
KIND_IMAGE = "image"
KIND_OTHER = "other"

#: 整张图排成一页（`to_pdf` 的 whole）：页名照文件名起
MODE_WHOLE = "whole"
#: 按小图切（`to_pdf` 的 sheet）
MODE_SHEET = "sheet"

NOT_A_DRAWING = "这份文件不是图纸、PDF 或图片，对不了图。"
STOPPED = "已停下，这份图纸没有读完。"
BROKEN = "这份图纸读不出来。"
PDF_BROKEN = "这份 PDF 打不开——可能没传完、已损坏，或者加了打开口令。"
NO_PDFIUM = "这台电脑缺少 PDF 渲染库，读不了 PDF。"

_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
_SPLIT_REF_RE = re.compile(r"[/／]")
_TOKEN_RE = re.compile(r"[A-Z0-9]+(?:[-_.][A-Z0-9]+)*")
_HAS_LETTER_RE = re.compile(r"[A-Z]")
_HAS_DIGIT_RE = re.compile(r"[0-9]")
#: 一页最多记这么多个词（稠密的表格页；超了的不记——那一页只能由排单的人指定）
_MAX_TOKENS = 4000
_TOKEN_LEN = (3, 40)

log = logging.getLogger(__name__)


@dataclass
class DrawingPage:
    """一份文件出成页之后的一页。"""

    page_no: int = 0            # 第几页（从 1 数）：DWG = to_pdf 按小图分页的页序，PDF = 原页序，图片恒 1
    title: str = ""             # 「图号 图名」或页签上摆的名字
    ref: str = ""               # 图框图号（refs.norm 之后）；没有是空串
    name: str = ""              # 图名
    glass_nos: list = field(default_factory=list)     # 这一页上程序读出的玻璃编号（norm_glass_no 之后）
    glass_refs: dict = field(default_factory=dict)    # 玻璃编号 -> 它的加工图号（refs.norm，几张用「/」接；没有的不进）
    tokens: list = field(default_factory=list)        # PDF 页：文字里像图号的整词（大写、去空白），给「图纸上找到」那条用
    #: 图片 / 扫描页：图签上认出来的图号（`scan_refs.attach` 每次同步现挂，**不进这份缓存**——它另有一份按页记的缓存）
    scan_ref: str = ""

    def to_dict(self) -> dict:
        return {"page_no": self.page_no, "title": self.title, "ref": self.ref, "name": self.name,
                "glass_nos": list(self.glass_nos), "glass_refs": dict(self.glass_refs), "tokens": list(self.tokens)}

    @classmethod
    def from_dict(cls, d) -> "DrawingPage":
        d = d if isinstance(d, dict) else {}
        refs_of = d.get("glass_refs")
        return cls(page_no=_int(d.get("page_no")), title=str(d.get("title") or ""), ref=str(d.get("ref") or ""),
                   name=str(d.get("name") or ""), glass_nos=[str(g) for g in (d.get("glass_nos") or [])],
                   glass_refs={str(k): str(v) for k, v in refs_of.items()} if isinstance(refs_of, dict) else {},
                   tokens=[str(t) for t in (d.get("tokens") or [])])


@dataclass
class DrawingIndex:
    """一份图纸文件的页索引。`ok=False` 时 `said` 是读不出的那一句原因、`pages` 是空的。"""

    file_id: int = 0
    sha: str = ""
    name: str = ""
    kind: str = KIND_OTHER      # dwg / pdf / image / other
    ok: bool = False
    said: str = ""
    pages: list = field(default_factory=list)          # list[DrawingPage]
    #: DWG / DXF：`to_pdf` 照哪一种分页出的这几页（sheet / layout / whole）；出页图时拿它核页序还是不是这一份
    mode: str = ""
    #: 整份图上读出的 玻璃编号 -> 加工图号（含一张小图都不落的那几片）
    glass_refs: dict = field(default_factory=dict)

    def page_key(self, page_no) -> str:
        """这一页的页键（文件指纹 + 第几页）：同一页图被几张任务单用到，挂的是同一个键。"""
        return model.drawing_page_key(self.sha, page_no)

    def to_dict(self) -> dict:
        return {"v": INDEX_VERSION, "file_id": self.file_id, "sha": self.sha, "name": self.name, "kind": self.kind,
                "ok": self.ok, "said": self.said, "mode": self.mode, "glass_refs": dict(self.glass_refs),
                "pages": [p.to_dict() for p in self.pages]}

    @classmethod
    def from_dict(cls, d) -> "DrawingIndex":
        d = d if isinstance(d, dict) else {}
        refs_of = d.get("glass_refs")
        return cls(file_id=_int(d.get("file_id")), sha=str(d.get("sha") or ""), name=str(d.get("name") or ""),
                   kind=str(d.get("kind") or KIND_OTHER), ok=bool(d.get("ok")), said=str(d.get("said") or ""),
                   pages=[DrawingPage.from_dict(p) for p in (d.get("pages") or [])], mode=str(d.get("mode") or ""),
                   glass_refs={str(k): str(v) for k, v in refs_of.items()} if isinstance(refs_of, dict) else {})


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def stop_requested(should_stop) -> bool:
    """人按了停止没有（判据自己出错当没按）。"""
    if should_stop is None:
        return False
    try:
        return bool(should_stop())
    except Exception:  # noqa: BLE001
        return False


def say(progress, text: str) -> None:
    """报一句进度（报不出去不拦活）。"""
    if progress is None:
        return
    try:
        progress(text)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 缓存

def _cache_file(sha: str) -> Path:
    from bll.config import data_path

    return data_path("cache", "shop", "index") / f"{sha[:24]}-v{INDEX_VERSION}.json"


def _load(sha: str):
    path = _cache_file(sha)
    try:
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("v") != INDEX_VERSION:
        return None
    got = DrawingIndex.from_dict(raw)
    return got if got.ok and got.sha == sha and got.pages else None


def _save(index: DrawingIndex) -> None:
    path = _cache_file(index.sha)
    # 临时名带进程号与一截随机数：两条线程同时读同一份图纸时各写各的，最后换名的那一份算数（内容一样）
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(index.to_dict(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("车间：图纸索引存不进缓存 %s：%s", path, exc)
        try:
            tmp.unlink()
        except OSError:
            pass


def forget(sha: str) -> None:
    """丢掉这份文件的缓存（出页图时发现页序对不上了：下一次重读）。"""
    try:
        _cache_file(str(sha or "").lower()).unlink()
    except OSError:
        pass


def _file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 入口

def index_file(path, *, file_id, sha, name, should_stop=None, progress=None, max_dxf_mb: float = 0) -> DrawingIndex:
    """把一份文件读成页索引。`sha` 是这份文件的指纹（缓存与页键都按它；没给就按内容现算），`name` 是登记的原名
    （云上取回来的缓存按内容命名，页名照原名起）。命中缓存不再读图。永不抛：读不出 `ok=False`、`said` 说原因。

    `should_stop`：DWG 转换时杀转换器、PDF 逐页之间看一眼；解析一份大 DXF 那十几秒停不下来，读完才看。停了不存缓存。
    `progress(str)`：报一句「正在读图纸」。`max_dxf_mb > 0`：DXF（DWG 转出来的那份）超过这么大就不读、说清（给自动
    同步那条路用，同 `open_drawing_full`）。
    """
    p = Path(str(path))
    name = str(name or p.name)
    out = DrawingIndex(file_id=_int(file_id), sha=str(sha or "").strip().lower(), name=name)
    if not p.is_file():
        out.said = f"找不到文件：{name}"
        return out
    try:
        if not _SHA_RE.match(out.sha):
            out.sha = _file_sha(p)
        cached = _load(out.sha)
        if cached is not None:
            cached.file_id, cached.name = out.file_id, name
            _retitle(cached)
            return cached
        _fill(p, out, should_stop, progress, max_dxf_mb)
    except Exception:  # noqa: BLE001 - 读图那几层自己不抛；真漏出来的细节进日志，界面只有那一句
        log.exception("车间：读图纸 %s 失败", p)
        out.ok, out.said = False, BROKEN
    if not out.ok:
        out.pages, out.glass_refs = [], {}
        out.said = out.said or BROKEN
        return out
    _retitle(out)
    _save(out)
    return out


def _fill(p: Path, out: DrawingIndex, should_stop, progress, max_dxf_mb: float) -> None:
    from bll.formats.sniff import sniff

    got = sniff(p)
    if got.kind == "drawing":
        _fill_drawing(p, out, should_stop, progress, max_dxf_mb)
    elif got.is_pdf:
        _fill_pdf(p, out, got.kind in ("pdf_scan", "pdf_scan_marked"), should_stop, progress)
    elif got.kind == "image":
        out.kind, out.ok = KIND_IMAGE, True
        out.pages = [DrawingPage(page_no=1)]
    else:
        out.kind = KIND_OTHER
        out.said = (got.why if got.kind == "unknown" and got.why else NOT_A_DRAWING)


def _stem(name: str) -> str:
    return Path(str(name or "")).stem or str(name or "")


def _retitle(index: DrawingIndex) -> None:
    """照文件名起的页名：PDF 与图片的每一页、整张排成一页的图纸。按小图 / 布局分页的图纸页名是图上的，不动。"""
    if index.kind == KIND_DWG and index.mode != MODE_WHOLE:
        return
    stem = _stem(index.name)
    many = len(index.pages) > 1
    for page in index.pages:
        page.title = f"{stem} 第 {page.page_no} 页" if many else stem


# ---------------------------------------------------------------- DWG / DXF

def _glass(text) -> str:
    from bll.check.rules import norm_glass_no

    return norm_glass_no(str(text or "")).strip()


def _piece_ref(piece) -> str:
    """一片玻璃的加工图号：`refs.norm`，写了几张的用「/」接。"""
    parts: list = []
    for part in _SPLIT_REF_RE.split(str(getattr(piece, "drawing_no", "") or "")):
        ref = refs.norm(part)
        if ref and ref not in parts:
            parts.append(ref)
    return "/".join(parts)


def _sheets_of_piece(piece, sheets: list, by_title: dict) -> list:
    """这一片落在哪几张小图上（`sheets` 里的下标）。`Piece.sheets` 是标题；标题重了拿它在图上的位置去分。"""
    from bll.dwg.sheets import _contains  # noqa: PLC2701 - 同仓，图框共边的边界判据只此一份

    hits: list = []
    for title in getattr(piece, "sheets", None) or ():
        same = by_title.get(str(title), [])
        if len(same) > 1:
            marks = list(getattr(piece, "marks", None) or ())
            near = [i for i in same
                    if any(sp == sheets[i].space and _contains(sheets[i].rect, x, y) for sp, x, y in marks)]
            same = near or same
        hits.extend(i for i in same if i not in hits)
    return hits


def _put(page: DrawingPage, glass: str, ref: str) -> None:
    if glass not in page.glass_nos:
        page.glass_nos.append(glass)
    if ref and glass not in page.glass_refs:
        page.glass_refs[glass] = ref


def _fill_drawing(p: Path, out: DrawingIndex, should_stop, progress, max_dxf_mb: float) -> None:
    from bll.dwg import to_pdf
    from bll.dwg.service import open_drawing_full

    out.kind = KIND_DWG
    say(progress, "正在读图纸……")
    read = open_drawing_full(p, should_stop=should_stop, max_dxf_mb=max_dxf_mb, keep_doc=True)
    if stop_requested(should_stop):
        out.said = STOPPED
        return
    if read.doc is None or read.ezdoc is None:
        out.said = read.why or BROKEN
        return
    # 页序照 `to_pdf` 出 PDF 时的那一份定：同一个 `_pages_of`、同一份小图索引；它定页之前先去掉了白色遮罩
    # （只剩遮罩的布局不算一页），这里照做。
    to_pdf._drop_wipeouts(read.ezdoc)                                     # noqa: SLF001
    used, plan = to_pdf._pages_of(read.ezdoc, p, "auto", index=read.sheets)  # noqa: SLF001
    sheets = list(getattr(read.sheets, "sheets", None) or [])
    if not plan or (used == MODE_SHEET and len(plan) != len(sheets)):
        out.said = BROKEN
        return
    out.mode = used
    pages = [DrawingPage(page_no=n, title=str(title)) for n, (title, _space, _rect) in enumerate(plan, start=1)]
    if used == MODE_SHEET:
        for page, sheet in zip(pages, sheets):
            page.ref = refs.norm(sheet.fields.get("图号", ""))
            page.name = str(sheet.fields.get("图名", "") or "")

    px = read.pieces
    pieces = (list(getattr(px, "pieces", None) or []) + list(getattr(px, "labels_only", None) or [])) if px else []
    by_title: dict = {}
    for i, sheet in enumerate(sheets):
        by_title.setdefault(sheet.title, []).append(i)
    for piece in pieces:
        glass = _glass(getattr(piece, "glass_no", ""))
        if not glass:
            continue
        ref = _piece_ref(piece)
        if ref and glass not in out.glass_refs:
            out.glass_refs[glass] = ref
        if used == MODE_SHEET:
            where = _sheets_of_piece(piece, sheets, by_title)
        elif used == MODE_WHOLE:
            where = [0]
        else:       # 一个布局一页：这一片画在哪个布局上
            spaces = {str(sp) for sp, _x, _y in (getattr(piece, "marks", None) or ())}
            spaces.add(str(getattr(piece, "space", "") or ""))
            where = [i for i, page in enumerate(pages) if page.title in spaces]
        for i in where:
            _put(pages[i], glass, ref)
    out.pages, out.ok = pages, True


# ---------------------------------------------------------------- PDF

def page_tokens(text) -> list:
    """一页文字里像图号的整词（NFKC、大写；同时有字母和数字，3 到 40 个字），照出现的先后、不重。"""
    out: list = []
    seen = set()
    for m in _TOKEN_RE.finditer(unicodedata.normalize("NFKC", str(text or "")).upper()):
        token = m.group(0)
        if token in seen or not _TOKEN_LEN[0] <= len(token) <= _TOKEN_LEN[1]:
            continue
        if not (_HAS_LETTER_RE.search(token) and _HAS_DIGIT_RE.search(token)):
            continue
        seen.add(token)
        out.append(token)
        if len(out) >= _MAX_TOKENS:
            break
    return out


def _pdf_texts(p: Path, with_text: bool, should_stop) -> tuple:
    """逐页抽文字层：([每一页的文字…], 读不了的那一句)。`with_text=False` 只数页数（每页一个空串）。
    读不了、停了：第一格是 None。pdfium 不是线程安全的（`bll/pdfium_guard`）：开、每一页、关各在锁里一段。
    行尾断字记号换回「-」（`content.page_text`，2026-12-14：折到下一行的编号原先读成「BLJG」+ 记号 +「201」）。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None, NO_PDFIUM
    from bll import pdfium_guard
    from bll.formats.content import page_text

    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面只有那一句
            doc, open_exc = None, exc
    if doc is None:
        log.warning("车间：PDF 打不开 %s：%r", p, open_exc)
        return None, PDF_BROKEN
    try:
        with pdfium_guard.held():
            total = len(doc)
        texts: list = []
        for i in range(total):
            if not with_text:
                texts.append("")
                continue
            if stop_requested(should_stop):
                return None, STOPPED
            text = ""
            with pdfium_guard.held():     # 一页一段
                try:
                    page = doc[i]
                    try:
                        tp = page.get_textpage()
                        try:
                            text = page_text(tp)
                        finally:
                            tp.close()
                    finally:
                        page.close()
                except Exception as exc:  # noqa: BLE001 - 这一页抽不出字就当它没有字
                    log.warning("车间：PDF %s 第 %d 页抽不出文字：%r", p, i + 1, exc)
            texts.append(text)
        return texts, ""
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


def _fill_pdf(p: Path, out: DrawingIndex, scanned: bool, should_stop, progress) -> None:
    out.kind = KIND_IMAGE if scanned else KIND_PDF
    say(progress, "正在读图纸……")
    texts, why = _pdf_texts(p, not scanned, should_stop)
    if texts is None:
        out.said = why
        return
    if not texts:
        out.said = "这份 PDF 一页都没有。"
        return
    out.pages = [DrawingPage(page_no=n, tokens=page_tokens(text)) for n, text in enumerate(texts, start=1)]
    out.ok = True
