"""这份文件到底是什么：**只看内容，不看后缀**（2026-09-16 用户「不要让后缀影响功能，
就算我没放『料单』的后缀，也要可以正常转格式」）。

为什么不直接用 `bll/parsers/registry.detect_format`（那份仍然是导入链路的判据；核对框
2026-09-17 也改成走本模块了，见 `bll/check/from_files.read_into`）：
- 它对 **OLE2 与 ZIP 两种容器仍然要看后缀**来分 xls / doc、xlsx / docx。实测把
  `26.8.13山东冠鲁歇甲城料单带单价.xls` 改名成 `表.txt`、把 `下单信息表.docx` 改名成 `东西.dat`，
  它一律返回 `unknown`——正是用户说的「后缀影响功能」。这里改成**往容器里看一眼**：
  ZIP 看有没有 `xl/workbook.xml` / `word/document.xml`，OLE2 看目录里有没有
  `Workbook` / `WordDocument` 这几个流名（UTF-16 存的，直接找字节串）。
- 它对 PDF 只有两档，判「有没有文字」用的是 pdfplumber——CLAUDE.md 记的真实矢量图纸上
  **89 秒**。这里 PDF 一律转交 `bll/dwg/pdf_classify.classify_pdf`（pdfium，实测 0.01~0.06 秒），
  顺带拿到四档（文字版 / 矢量图纸 / 扫描件 / 扫描图上描过线）。
- 它对 DXF、txt、csv 这类**纯文本格式**返回 `unknown`（它们没有魔数）。这里按内容认：
  DXF 看有没有 `SECTION` + `$ACADVER` / `ENTITIES` 这组标记，其余可解码的按文本算，
  分隔符由 `_pick_delimiter` 自己挑（不用 csv.Sniffer，它对「抬头独占一行」的表整份判不出），
  大多数行同宽且不止一列才细分成 csv。

**魔数常量从 registry 借**（`_OLE2_MAGIC` 那几个），不另抄一份——两份魔数表迟早走样。

判不出就返回 `unknown` 并在 `why` 里说人话，**绝不猜**（铁律 3/6）。零 Qt、不联网、不落库。
"""

from __future__ import annotations

import csv as _csv
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bll.parsers.registry import (  # noqa: PLC2701 - 同仓，共用同一张魔数表
    _DWG_MAGIC_PREFIX,
    _JPEG_MAGIC,
    _OLE2_MAGIC,
    _PDF_MAGIC,
    _PNG_MAGIC,
    _ZIP_MAGIC,
)

#: 各档的中文名（界面直接用；铁律 5：纯文字）
KIND_ZH = {
    "image": "图片",
    "pdf_text": "文字版 PDF",
    "pdf_vector": "矢量图纸 PDF",
    "pdf_scan": "扫描件 PDF",
    "pdf_scan_marked": "扫描件 PDF（上面描过线）",
    "sheet": "Excel 表格",
    "csv": "CSV 表格",
    "docx": "Word 文档",
    "doc": "老版 Word（.doc）",
    "drawing": "CAD 图纸",
    "text": "文本",
    "xls_html": "网页表格改名的假 Excel",
    "unknown": "认不出",
    "multi": "多份文件",
}

#: 会被当成「图片」的魔数
_GIF = b"GIF8"
_BMP = b"BM"
_RIFF = b"RIFF"
_WEBP = b"WEBP"
_TIFF = (b"II*\x00", b"MM\x00*")

#: OLE2 目录里的流名（UTF-16LE 存着，直接找字节串就够了）
_OLE_WORKBOOK = (b"W\x00o\x00r\x00k\x00b\x00o\x00o\x00k\x00",
                 b"B\x00o\x00o\x00k\x00")
_OLE_WORD = b"W\x00o\x00r\x00d\x00D\x00o\x00c\x00u\x00m\x00e\x00n\x00t\x00"
_OLE_PPT = b"P\x00o\x00w\x00e\x00r\x00P\x00o\x00i\x00n\x00t\x00"

#: OLE2 目录不一定在文件开头，往后多读一点再找流名
_OLE_SCAN_BYTES = 1 << 20
#: 文本判定与 DXF 判定看开头这么多字节
_TEXT_SCAN_BYTES = 8192


@dataclass
class Sniff:
    """判出来的结果。`kind` 见 KIND_ZH；判不出时 `why` 说清为什么。"""

    path: str = ""
    kind: str = "unknown"
    why: str = ""
    #: PDF 那一路带上 classify_pdf 的原始结果（页数、说明等），别的档是 None
    pdf: object = None

    @property
    def zh(self) -> str:
        return KIND_ZH.get(self.kind, self.kind)

    @property
    def is_pdf(self) -> bool:
        return self.kind.startswith("pdf_")

    @property
    def is_image_like(self) -> bool:
        """能当一张图交给视觉模型 / 铺成描图底的：图片本身，或扫描件 PDF（取一页渲染）。"""
        return self.kind == "image" or self.kind in ("pdf_scan", "pdf_scan_marked")

    @property
    def is_table_file(self) -> bool:
        """本来就是一张表（逐格读得出来，不用模型）。"""
        return self.kind in ("sheet", "csv")


def sheet_format(path: str | Path, got: "Sniff | None" = None) -> str:
    """一份表是 csv / xls / xlsx 里的哪一种——**看内容，不看后缀**。返回 "" = 判不出。

    `sniff` 只分到「sheet / csv」两档，容器类型要再看一眼魔数：OLE2 = 老 xls，ZIP = xlsx。
    产物交给 `table_read.read_grids/read_tables` 的 `fmt=`，那边判不出就退回按后缀（老行为）。

    **这份判据只此一处**（2026-09-17 从 `bll/formats/content._sheet_fmt` 搬来，那边改为
    委托本函数）：核对框 2026-09-17 也改成按内容判档之后，同一句判据就会有三个抄本，
    而本仓的教训是「两处各写一份判据的下场就是修了一处、另一处还错着」
    （`pdf_scale.is_scale_pair` 与 `sheets` 那一对）。
    """
    p = Path(str(path))
    if got is not None and got.kind == "csv":
        return "csv"
    try:
        with p.open("rb") as fh:
            head = fh.read(8)
    except OSError:
        return ""
    if head.startswith(_OLE2_MAGIC):
        return "xls"
    if head.startswith(_ZIP_MAGIC):
        return "xlsx"
    return ""


def sniff(path: str | Path) -> Sniff:
    """判一份文件是什么。永不抛；判不出返回 kind='unknown' 并写明原因。"""
    p = Path(str(path))
    out = Sniff(path=str(p))
    if not p.is_file():
        out.why = f"找不到文件：{p.name}"
        return out
    try:
        with p.open("rb") as fh:
            head = fh.read(_OLE_SCAN_BYTES)
    except OSError as exc:
        out.why = f"这份文件读不了（{exc.strerror or '打不开'}）。"
        return out
    if not head:
        out.why = "这是一份空文件。"
        return out

    for probe in (_as_pdf, _as_zip, _as_ole2, _as_image, _as_dwg, _as_text):
        kind, why = probe(p, head)
        if kind:
            out.kind, out.why = kind, why
            if kind.startswith("pdf_"):
                out.pdf = _PDF_CACHE.pop(str(p), None)
            return out
    out.why = ("认不出这是什么文件（既不是 PDF / Word / Excel / 图片 / CAD 图纸，"
               "也不是能读的文本）。")
    return out


# ---------------------------------------------------------------- 各档探针
#
# 每个探针返回 (kind, why)；不是这一档就返回 ("", "")。

#: classify_pdf 的结果暂存一手，免得 sniff 里再判一次
_PDF_CACHE: dict = {}


def _as_pdf(p: Path, head: bytes) -> tuple[str, str]:
    if not head.startswith(_PDF_MAGIC):
        return "", ""
    from bll.dwg.pdf_classify import classify_pdf

    kind = classify_pdf(p)
    if kind.error:
        # 打不开的 PDF 仍然是 PDF，别退回 unknown 让人以为放错了文件
        return "pdf_scan", kind.error
    _PDF_CACHE[str(p)] = kind
    return kind.kind, kind.say or ""


def _as_zip(p: Path, head: bytes) -> tuple[str, str]:
    if not head.startswith(_ZIP_MAGIC):
        return "", ""
    try:
        with zipfile.ZipFile(io.BytesIO(head) if len(head) < _OLE_SCAN_BYTES else str(p)) as z:
            names = set(z.namelist())
    except Exception:  # noqa: BLE001 - 读不了就往下走，别当成别的格式
        return "unknown", "这份文件像个压缩包，但打不开（可能损坏或加了密）。"
    if any(n.startswith("xl/") for n in names):
        return "sheet", ""
    if any(n.startswith("word/") for n in names):
        return "docx", ""
    if any(n.startswith("ppt/") for n in names):
        return "unknown", "这是一份 PowerPoint，这一页还不会读。"
    return "unknown", "这是一个压缩包，不是单独的文件。请解压之后，把里面要转的那一份放进来。"


def _as_ole2(p: Path, head: bytes) -> tuple[str, str]:
    if not head.startswith(_OLE2_MAGIC):
        return "", ""
    if any(w in head for w in _OLE_WORKBOOK):
        return "sheet", ""
    if _OLE_WORD in head:
        return "doc", ("这是老版 Word（.doc），这一页读不了：用 Word 或 WPS 打开、"
                       "另存为 .docx 再放进来。不猜里面写的是什么。")
    if _OLE_PPT in head:
        return "unknown", "这是一份老版 PowerPoint，这一页还不会读。"
    return "unknown", "这是一份老版 Office 文件，但认不出是表格还是文档。"


def _as_image(p: Path, head: bytes) -> tuple[str, str]:
    if head.startswith(_PNG_MAGIC) or head.startswith(_JPEG_MAGIC) or head.startswith(_GIF):
        return "image", ""
    if any(head.startswith(m) for m in _TIFF):
        return "image", ""
    if head.startswith(_RIFF) and head[8:12] == _WEBP:
        return "image", ""
    if head.startswith(_BMP) and len(head) > 6:
        # `BM` 只有两个字节，光看它会把以 BM 开头的文本认成图片；
        # 再核一次文件头里记的大小对不对得上
        size = int.from_bytes(head[2:6], "little")
        try:
            if size and abs(size - p.stat().st_size) <= 2:
                return "image", ""
        except OSError:
            return "", ""
    return "", ""


def _as_dwg(p: Path, head: bytes) -> tuple[str, str]:
    if head.startswith(_DWG_MAGIC_PREFIX):
        return "drawing", ""
    return "", ""


def _decode(head: bytes, *, truncated: bool = False) -> str:
    """把开头这段字节解成文字。解不出返回空串。

    `truncated`：这段是从一份更长的文件里**切**出来的。切点会落在一个汉字中间
    （UTF-8 一个汉字三字节、GBK 两字节），末尾那半个字会让 `decode` 整份抛
    UnicodeDecodeError——2026-09-16 对抗式复核实测：同一份中文 CSV 造 24 份，
    UTF-8 有 14 份、GBK 有 6 份因此判成「认不出」，格式页五条转换全部拦住，
    而提示条对着一份普普通通的 csv 说「不是能读的文本」（假话，铁律 3/6）。
    **只在真的切过时才容忍末尾的残字**——没切过还解不出，那就真不是文本
    （4 字节的 OLE2 残片一容忍就会被当成文本，测试锁着这一条）。
    """
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return head.decode(enc)
        except UnicodeDecodeError:
            if truncated:
                got = head.decode(enc, errors="ignore")
                if got.strip():
                    return got
            continue
    return ""


def _as_text(p: Path, head: bytes) -> tuple[str, str]:
    chunk = head[:_TEXT_SCAN_BYTES]
    cut = len(head) > _TEXT_SCAN_BYTES
    if b"\x00" in chunk:
        return "", ""                       # 有 NUL 就不是文本
    text = _decode(chunk, truncated=cut)
    if not text.strip():
        return "", ""
    lowered = text.lstrip()[:512].lower()
    if lowered.startswith(("<html", "<!doctype", "<?xml", "<table")):
        # 不少 ERP 的「导出 Excel」其实是 HTML 表格改了名字（registry 也单列这一档）
        return ("xls_html" if "<table" in lowered or "<tr" in text[:4096].lower() else "text"), ""
    if _looks_like_dxf(text):
        return "drawing", ""
    if _looks_like_csv(text):
        return "csv", ""
    return "text", ""


def _looks_like_dxf(text: str) -> bool:
    """DXF 是纯文本、没有魔数。认它的组码结构，不认后缀。"""
    head = text[:4096]
    if "SECTION" not in head:
        return False
    return any(w in head for w in ("$ACADVER", "HEADER", "ENTITIES", "AutoCAD"))


def _pick_delimiter(lines: list[str]) -> str:
    """这堆行是用哪个分隔符分列的。认不出返回空串。

    **不用 `csv.Sniffer`**（2026-09-17 换掉）：它要求各行的分隔符个数一致，而真实表格
    第一行常常是独占一格的抬头（「某某项目玻璃清单」），它当场 `Could not determine
    delimiter` 整份判成纯文本——核对框改成按内容判档之后，这种文件会被当文字读，
    明细一行都进不了比对（`tests/test_check_ai_review.py` 造的那份 odd.csv 就是）。
    这里改成看**哪个分隔符在大多数行里出现同样多次**，抬头与末行的「合计」不作数。
    """
    best, best_score = "", ()
    for delim in (",", ";", "\t"):
        counts = [ln.count(delim) for ln in lines]
        nonzero = [c for c in counts if c]
        if len(nonzero) < 2:
            continue
        common = max(set(nonzero), key=nonzero.count)
        hits = nonzero.count(common)
        if hits < 2 or hits < len(lines) * 0.6:
            continue
        score = (hits, common)
        if score > best_score:
            best, best_score = delim, score
    return best


def _looks_like_csv(text: str) -> bool:
    lines = [ln for ln in text.splitlines()[:20] if ln.strip()]
    if len(lines) < 2:
        return False
    delim = _pick_delimiter(lines)
    if not delim:
        return False
    rows = [r for r in _csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
            if any(c.strip() for c in r)]
    if len(rows) < 2:
        return False
    # **不要求每一行都一样宽**：抬头一行、末尾「合计」一行都可以不同宽，
    # 但一份没有表格结构的散文照样过不了（大多数行必须同宽且不止一列）。
    widths: dict[int, int] = {}
    for r in rows:
        widths[len(r)] = widths.get(len(r), 0) + 1
    width, n = max(widths.items(), key=lambda kv: (kv[1], kv[0]))
    return width >= 2 and n >= 2 and n >= len(rows) * 0.6
