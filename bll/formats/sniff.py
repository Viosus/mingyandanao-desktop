"""这份文件到底是什么：**只看内容，不看后缀**（2026-09-16 用户「不要让后缀影响功能，
就算我没放『料单』的后缀，也要可以正常转格式」）。

为什么当初不直接用 `bll/parsers/registry.detect_format`（2026-10-04 起它已经是本模块上面的
一层换名适配、不再自己判，见下面 W09 那段；下面几条记的是它原先的毛病）：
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

2026-10-04（卡顿与瘦身 W09）：`registry.detect_format` 改成本模块上面的一层换名适配，
导入、对话卡片、文件夹扫描从此都走这一份判据。为了能删掉各处的 `.dxf` 后缀补丁，这里补了三件：
- **二进制 DXF**（抬头 `AutoCAD Binary DXF` + CR LF SUB NUL）：它满是 NUL，按文本认的那条路认不出；
- **文本 DXF 认组码结构**（单独一行「0」紧跟单独一行「SECTION」），不再只认几个词——
  一份讲 CAD 的 md 里写着 SECTION / HEADER / ENTITIES，原先会被认成图纸；
- **OLE2 按目录认流名**：文件头 0x30 记着目录的第一个扇区，顺着 FAT 链读目录、只看根下面那一层
  （Word 里嵌了一张 Excel 时，嵌进去的 Workbook 在下一层，不该把整份认成表格）。
  读不出目录再退回老办法（开头 1MB 里找流名的字节串），还找不到才看后缀（.xls → 表格、.doc → 老 Word）
  ——目录落在 1MB 之后的大表格原先会掉进「认不出」。

判不出就返回 `unknown` 并在 `why` 里说人话，**绝不猜**（铁律 3/6）。零 Qt、不联网、不落库。

2026-10-25（用户：「解决 AI 对话界面读不了各种老格式的文件的问题，特别是 doc 和一些老 excel 文件」）：
- `doc` 从此是读得了的一档（`bll/parsers/doc_io`），`why` 不再带「读不了」那句；WPS 另存的 .wps 多半也是这一种；
- 新档 `rtf`（开头 `{\\rtf`，`bll/parsers/rtf_io`）与 `xml_sheet`（Excel 2003 XML 表格，`bll/parsers/xml_sheet`），
  原先一律按「文本」交给模型的是一整篇标记；
- `xls_html`（网页表格改名的假 Excel）照旧是它自己那一档，读的那一侧（`table_read`）2026-10-25 起认得；
- 两种**认得出但读不了**的说在明处：ZIP 里是 `xl/workbook.bin` 的 .xlsb、OLE2 里带 `EncryptedPackage` 的加了密的
  Office 文件，都判 `unknown` 并写明原因（原先前者说「没读出格子」、后者说「认不出是表格还是文档」，都是假话）。
"""

from __future__ import annotations

import csv as _csv
import io
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bll.parsers.registry import (  # noqa: PLC2701 - 同仓，共用同一张魔数表
    _BINARY_DXF_MAGIC,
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
    "pptx": "PowerPoint",
    "doc": "老版 Word（.doc）",
    "drawing": "CAD 图纸",
    "text": "文本",
    "xls_html": "网页表格改名的假 Excel",
    "rtf": "RTF 文档",
    "xml_sheet": "Excel 2003 XML 表格",
    "archive": "压缩包",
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

#: OLE2 目录不一定在文件开头，往后多读一点再找流名（只在顺着目录读不出名字时才读这么多）
_OLE_SCAN_BYTES = 1 << 20
#: 判档先读开头这么多字节（2026-10-04 复核：原先一律先读 1MB——文件夹扫描每份都付一次，
#: 共享盘上几百张图纸 / 照片就是几百 MB 的同步读；判档用得上的只有开头几 KB）
_HEAD_BYTES = 64 * 1024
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
    if got is not None and got.kind == "xls_html":
        return "html"                       # 2026-10-25：网页表格也是表，读法在 table_read
    if got is not None and got.kind == "xml_sheet":
        return "xmlss"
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
            head = fh.read(_HEAD_BYTES)
    except OSError as exc:
        out.why = f"这份文件读不了（{exc.strerror or '打不开'}）。"
        return out
    if not head:
        out.why = "这是一份空文件。"
        return out

    for probe in (_as_pdf, _as_zip, _as_ole2, _as_archive, _as_image, _as_dwg, _as_binary_dxf, _as_text):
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
        with zipfile.ZipFile(io.BytesIO(head) if len(head) < _HEAD_BYTES else str(p)) as z:
            names = set(z.namelist())
    except Exception:  # noqa: BLE001 - 读不了就往下走，别当成别的格式
        # 打不开的压缩包如实判 unknown（格式页、核对框要这句原因）。导入 / 文件夹扫描那套老词表
        # 要按后缀兜底的，兜在 `registry.detect_format` 里，不在这里猜
        return "unknown", "这份文件像个压缩包，但打不开（可能损坏或加了密）。"
    if "xl/workbook.bin" in names:
        # 二进制工作簿：openpyxl 不认（原先按 xlsx 读、回「没读出格子」——假话）
        return "unknown", "这是 Excel 二进制工作簿（.xlsb），程序读不了。"
    if any(n.startswith("xl/") for n in names):
        return "sheet", ""
    if any(n.startswith("word/") for n in names):
        return "docx", ""
    if any(n.startswith("ppt/") for n in names):
        # 2026-12-02 起读得了（`bll/parsers/pptx_io`）：用户往 docs/报价文件 放了两份报价培训讲义，原先哪儿都读不了
        return "pptx", ""
    # 2026-11-18 起压缩包是读得了的一档（`bll/archive.py`：入口处换成里面的文件）。
    # OpenDocument / epub 也是 zip，那几种照旧说读不了
    from bll.archive import zip_is_archive

    archive_like, why = zip_is_archive(names)
    if not archive_like:
        return "unknown", why
    return "archive", ""


def _as_archive(p: Path, head: bytes) -> tuple[str, str]:
    """rar / 7z / tar / gz / bz2 / xz（2026-11-18）。只看魔数（`bll.archive.kind_of_head`）；zip 在 `_as_zip`。"""
    from bll.archive import kind_of_head

    return ("archive", "") if kind_of_head(head) else ("", "")


def _as_ole2(p: Path, head: bytes) -> tuple[str, str]:
    if not head.startswith(_OLE2_MAGIC):
        return "", ""
    names = _ole_top_names(p, head)
    if names:
        # 目录读出来了：只看根下面那一层（见文件头）。Word 排在表格前面——嵌了表格的 Word
        # 根下有 WordDocument，嵌进去的 Workbook 在下一层，根本到不了这里
        if "encryptedpackage" in names:
            # 加了打开密码的 docx / xlsx 外面套的是 OLE2（原先掉到下面按后缀分、说「认不出是表格还是文档」）
            return "unknown", _LOCKED_WHY
        if "worddocument" in names:
            return "doc", ""
        if names & {"workbook", "book"}:
            return "sheet", ""
        if "powerpoint document" in names:
            return "unknown", _PPT_WHY
    else:
        # 目录读不出来（截断的文件、手造的样本）：老办法，开头 1MB 里找流名的字节串
        head = _read_head(p, _OLE_SCAN_BYTES) or head
        if any(w in head for w in _OLE_WORKBOOK):
            return "sheet", ""
        if _OLE_WORD in head:
            return "doc", ""
        if _OLE_PPT in head:
            return "unknown", _PPT_WHY
    # 内容上认不出是哪一种：最后才看后缀（老 detect_format 就是这么分的）
    ext = p.suffix.lower()
    if ext in _OLE_SHEET_SUFFIXES:
        return "sheet", ""
    if ext in _OLE_DOC_SUFFIXES:
        return "doc", ""
    return "unknown", "这是一份老版 Office 文件，但认不出是表格还是文档。"


def _read_head(p: Path, n: int) -> bytes:
    try:
        with p.open("rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


_LOCKED_WHY = "这份 Office 文件加了打开密码，程序读不了。"
_PPT_WHY = "这是一份老版 PowerPoint，这一页还不会读。"
#: OLE2 内容认不出时按后缀兜底（.et 是 WPS 表格）
_OLE_SHEET_SUFFIXES = (".xls", ".xlt", ".et")
_OLE_DOC_SUFFIXES = (".doc", ".dot", ".wps")
#: 顺着 FAT 链最多读这么多个目录扇区（一份正常的表格 / 文档目录只有几个扇区）
_OLE_MAX_DIR_SECTORS = 256
_OLE_END = 0xFFFFFFFA            # 大于等于它的扇区号都是「链结束 / 空闲 / 特殊」


def _ole_top_names(p: Path, head: bytes) -> set:
    """OLE2 复合文档根下面那一层的流 / 存储名（小写）。读不出返回空集合，绝不抛。

    文件头（512 字节）：0x1E 扇区大小的幂，0x30 目录第一个扇区，0x4C 起 109 个 FAT 扇区号。
    目录项 128 字节：名字 UTF-16LE（0x40 记长度，含结尾的 0）、0x44/0x48 左右兄弟、0x4C 孩子。
    """
    try:
        if len(head) < 512:
            return set()
        shift = struct.unpack_from("<H", head, 0x1E)[0]
        if shift not in (9, 12):
            return set()
        ssize = 1 << shift
        dir_start = struct.unpack_from("<I", head, 0x30)[0]
        difat = struct.unpack_from("<109I", head, 0x4C)
        entries = bytearray()
        with p.open("rb") as fh:
            size = fh.seek(0, 2)

            def sector(n: int) -> bytes:
                off = (n + 1) * ssize
                if off + ssize > size:
                    return b""
                fh.seek(off)
                return fh.read(ssize)

            per_fat = ssize // 4
            fat_cache: dict = {}
            sect, seen = dir_start, set()
            while sect < _OLE_END and sect not in seen and len(seen) < _OLE_MAX_DIR_SECTORS:
                seen.add(sect)
                data = sector(sect)
                if not data:
                    break
                entries += data
                idx = sect // per_fat
                if idx >= len(difat) or difat[idx] >= _OLE_END:
                    break                    # FAT 在扩展 DIFAT 里：不追了，读到的这些先用着
                if idx not in fat_cache:
                    fat_cache[idx] = sector(difat[idx])
                fat = fat_cache[idx]
                if len(fat) < ssize:
                    break
                sect = struct.unpack_from("<I", fat, (sect % per_fat) * 4)[0]
        n = len(entries) // 128
        if n < 1:
            return set()

        def entry(i: int):
            raw = entries[i * 128:(i + 1) * 128]
            nlen = struct.unpack_from("<H", raw, 0x40)[0]
            name = bytes(raw[:max(0, min(nlen, 64) - 2)]).decode("utf-16-le", errors="ignore")
            left, right, child = struct.unpack_from("<III", raw, 0x44)
            return name, left, right, child, raw[0x42]

        _root, _l, _r, child, root_type = entry(0)
        if root_type != 5:               # 第 0 项必须是根存储，不是就当没读出来
            return set()
        names, stack, visited = set(), [child], set()
        while stack:
            i = stack.pop()
            if i >= n or i in visited or len(visited) > n:
                continue
            visited.add(i)
            name, left, right, _c, _t = entry(i)
            if name:
                names.add(name.lower())
            stack.extend((left, right))
        return names
    except (OSError, struct.error, ValueError):
        return set()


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


def _as_binary_dxf(p: Path, head: bytes) -> tuple[str, str]:
    """二进制 DXF：抬头是固定的 22 字节（文字 + CR LF SUB NUL），后面满是 NUL，文本那条路认不出它。"""
    if head.startswith(_BINARY_DXF_MAGIC):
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
    if lowered.startswith("{\\rtf"):
        return "rtf", ""                    # 2026-10-25：RTF 是纯文本，但交给模型的得是解出来的字
    from bll.parsers.xml_sheet import looks_like_xml_sheet

    if looks_like_xml_sheet(text):
        # Excel 2003 XML 表格：也以 <?xml 开头、里面也有 <Table>，要排在网页那条判据前面
        return "xml_sheet", ""
    if lowered.startswith(("<html", "<!doctype", "<?xml", "<table")):
        # 不少 ERP 的「导出 Excel」其实是 HTML 表格改了名字（registry 也单列这一档）
        return ("xls_html" if "<table" in lowered or "<tr" in text[:4096].lower() else "text"), ""
    if _looks_like_dxf(text):
        return "drawing", ""
    if _looks_like_csv(text):
        return "csv", ""
    return "text", ""


#: 文本 DXF 的组码结构：组码 0 独占一行、下一行是 SECTION（前后可带空白与回车）
_DXF_SECTION_RE = re.compile(r"(?m)^[ \t]*0[ \t]*\r?\n[ \t]*SECTION[ \t]*\r?$")


def _looks_like_dxf(text: str) -> bool:
    """DXF 是纯文本、没有魔数。认它的组码结构（「0」一行、「SECTION」一行），不认后缀，也不认词。

    2026-10-04 W09：原先只要开头 4KB 里有 SECTION 再加 HEADER / ENTITIES / $ACADVER / AutoCAD
    其中一个词就算图纸——一份讲 CAD 的 md 就会被认成 DXF（复核实见 docs/CAD通道装机指引.md）。
    对话卡片那边当时自己补了一道结构判据，现在收回到这里，判据只此一份。
    """
    return _DXF_SECTION_RE.search(text[:4096]) is not None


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
