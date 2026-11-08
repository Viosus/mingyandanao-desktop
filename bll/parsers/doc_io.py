"""老版 Word 二进制（.doc，Word 97-2003；WPS 另存的 .wps 多半也是这一种）读成文字与表格（2026-10-25）。

用户：「解决 AI 对话界面读不了各种老格式的文件的问题，特别是 doc 和一些老 excel 文件」。在此之前 .doc 哪儿都读不了：
判档认得出（`sniff` 看 OLE2 目录里的 `WordDocument` 流），读的那一侧一律回「老版 Word 读不了」——
厂里的作业指导书、客户发来的下单资料里 .doc 并不少（`docs/锦绣前程加工工艺/` 六份全是）。

**不加新依赖**：OLE2 复合文档用 xlrd 1.2.0 自带的 `xlrd.compdoc.CompDoc` 读（它本来就是给老 .xls 拆流用的，
Win7 那套环境同样是 1.2.0）；Word 的二进制结构照 [MS-DOC] 自己解，只取文字：
- `WordDocument` 流开头是 FIB：`wIdent`（0xA5EC = Word 97 及以后，0xA5DC = Word 6 / 95）、0x0A 的标志位
  （bit 8 加了密、bit 9 用的是 `1Table` 还是 `0Table`）、0x4C 起各段的字数（正文 / 脚注 / 页眉 / 批注 / 尾注 / 文本框）、
  **0x1A2 的 `fcClx` / `lcbClx`**——表流里那一段 Clx 装着分片表（piece table）；
- 分片表每一片记着「这一片在 `WordDocument` 流的第几个字节、是 8 位还是 16 位存的」：16 位是 UTF-16LE，
  8 位是 cp1252（汉字从来不走 8 位那一路，Word 只把纯西文片存成 8 位）；
- 字里的控制符：0x0D 段落结束、0x07 格子 / 行结束、0x13 / 0x14 / 0x15 域（只留域结果、丢掉域代码——
  超链接的网址、页码域这些）、0x01 / 0x08 图片与图形（只数个数，图上的内容进不来）、0x0B 软回车。

**表格按段落属性认**（`_table_marks`）：每个段落结束符（0x0D / 0x07）的属性在 PAPX 里——`0x102` 的
`fcPlcfBtePapx` 指到表流里的一张「字节位置 → FKP 页」表，FKP 是 `WordDocument` 流里 512 字节一页的段落属性，
里面的 sprm 0x2416（fInTable：这一段在表格里）、0x2417（fTtp：这一段是一行的结束）、0x244B / 0x244C（套着的表）
说了算。于是格子里按过回车的几段也归得进那一格、几张表之间的段落不会被并进下一张表。
**PAPX 读不出时退回只看字的启发式**：每个格子以 0x07 结尾、一行再以一个 0x07 结尾，连着两个 0x07 当一行的末尾
——格子里多段的字会被当成表前的段落（内容一个字不丢，只是表格结构少几段），`flags` 里说一句。

读不出的说人话、不抛（`DocText.ok=False` + `note`，铁律 6）；每一句以「老版 Word（.doc）读不出来」起头，知识库导入那边按它认。
只读、零 Qt、不联网、不落库。Word 6 / 95 只按 fcMin..fcMac 整段解（GBK），分片表那一套它没有，标在 `flags` 里。
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from pathlib import Path

#: Word 97 及以后 / Word 6 与 95 的 FIB 标记
_IDENT_97 = 0xA5EC
_IDENT_95 = 0xA5DC
#: 0x1A2：FibRgFcLcb97 里 fcClx 的位置（FibBase 32 字节 + csw 2 + FibRgW97 28 + cslw 2 + FibRgLw97 88 + cbRgFcLcb 2 = 0x9A，
#: fcClx 是第 34 对，0x9A + 33 * 8）。nFib 不同时前面那几段长度不变，所以这个偏移对 Word 97～2003 都成立
_FC_CLX_AT = 0x1A2
#: 0x102：同一张表里 fcPlcfBtePapx（第 14 对）——段落属性 FKP 的索引
_FC_PAPX_AT = 0x102
#: FibRgLw97 里各段的字数（0x4C 起，每段 4 字节）：正文、脚注、页眉页脚、宏（恒 0）、批注、尾注、文本框、页眉里的文本框
_CCP_AT = 0x4C
_CCP_NAMES = ("main", "footnotes", "headers", "macros", "annotations", "endnotes", "textboxes", "header_textboxes")
#: 整份文件交给模型之前本来就有上限（content 那一层），这里只防一份坏文件把几百 MB 当文字解
_MAX_CHARS = 5_000_000
#: FKP 一页 512 字节
_FKP = 512

#: 8 位片的字里 Word 用 cp1252；解不出的那几个码位（0x81 0x8D 0x8F 0x90 0x9D）丢掉
_REPLACEMENT = "�"

#: 段落属性里要看的几个 sprm
_SPRM_IN_TABLE = 0x2416
_SPRM_TTP = 0x2417
_SPRM_INNER_CELL = 0x244B
_SPRM_INNER_TTP = 0x244C
#: 变长 sprm 里长度占两个字节的那几个（表格定义，会出现在行结束那一段的属性里）
_TWO_BYTE_LEN = {0xD608, 0xD606, 0xD609, 0xD60C}


@dataclass
class DocText:
    """一份老 Word 读出来的东西。`blocks` 按文档顺序：("p", 一段文字) / ("table", [[格]])。"""

    paragraphs: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    blocks: list = field(default_factory=list)
    #: 正文之外的几段：[(名字, 文字)]——脚注 / 尾注 / 文本框，有字才有
    extra: list = field(default_factory=list)
    ok: bool = False
    note: str = ""
    flags: list = field(default_factory=list)
    pictures: int = 0
    encrypted: bool = False


class DocReadError(Exception):
    """读不出来：`str(exc)` 就是给人看的那一句。"""


def read_doc(path: str | Path) -> DocText:
    """读一份 .doc / .wps。永不抛；读不出 `ok=False` 并在 `note` 里说清。"""
    out = DocText()
    p = Path(str(path))
    try:
        data = p.read_bytes()
    except OSError as exc:
        out.note = f"老版 Word（.doc）读不出来：文件打不开（{exc.strerror or '读取失败'}）。"
        return out
    try:
        got = _extract(data)
    except DocReadError as exc:
        out.note = str(exc)
        out.encrypted = "密码" in out.note
        return out
    except Exception as exc:  # noqa: BLE001 - 坏文件的各种样子都归这一句，细节进日志
        import sys

        print(f"[doc_io] 读不了 {p.name}: {exc!r}", file=sys.stderr, flush=True)
        out.note = "老版 Word（.doc）读不出来：文件结构损坏，或者不是 Word 文档。"
        return out
    parts, marks, flags, pictures = got
    out.flags = flags
    out.pictures = pictures
    out.blocks = _blocks(parts.get("main", ""), marks)
    out.paragraphs = [b for kind, b in out.blocks if kind == "p"]
    out.tables = [b for kind, b in out.blocks if kind == "table"]
    for key, title in (("footnotes", "脚注"), ("endnotes", "尾注"), ("textboxes", "文本框"),
                       ("header_textboxes", "页眉里的文本框")):
        text = _plain(parts.get(key, ""))
        if text.strip():
            out.extra.append((title, text))
    out.ok = bool(out.paragraphs or out.tables or out.extra)
    if out.ok:
        out.note = f"读出 {len(out.paragraphs)} 段文字、{len(out.tables)} 张表格"
        if out.pictures:
            out.flags.append(f"里面还有 {out.pictures} 张图片或图形，图上的内容没有进来")
    else:
        out.note = "这份 Word 里没读出文字（可能整页是图片）。"
        if out.pictures:
            out.flags.append(f"里面有 {out.pictures} 张图片或图形")
    return out


#: 图片在 OLE 流里的开头：PNG 与 JPEG 是原样存的（OfficeArt 的 BLIP 只压缩 EMF / WMF / PICT）
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
#: 一份文件里最多取几张（坏文件里一串假魔数不至于把几百张「图」都交出去）
_MAX_PICTURES = 60


def doc_images(path: str | Path) -> list[bytes]:
    """老版 Word 里贴的图（2026-11-08）：按文件里出现的先后，每张交回原样的 PNG / JPEG 字节。永不抛，读不出就是空的。

    锦绣前程桶里 4 份底单（截图贴进 Word）原先一个字都读不出（「这份 Word 里没读出文字（可能整页是图片）」），
    图就在 Data 流里：嵌在正文里的图（PICFAndOfficeArtData）与浮动图（OfficeArt 的 BStore）里的 PNG / JPEG
    都是原样存的。这里不解 OfficeArt 的结构，按文件头在 Data 与两个表流里找，用 PIL 验得出是图才收；
    同一张存了两遍的只收一张。EMF / WMF（压缩过的矢量图元）不在这里取（程序画不了它）。"""
    try:
        from xlrd.compdoc import CompDoc

        book = CompDoc(Path(str(path)).read_bytes(), logfile=io.StringIO())
    except Exception:  # noqa: BLE001 - 读不出就当没有图（正文那边会如实说读不出）
        return []
    out: list[bytes] = []
    seen: set[bytes] = set()
    for name in ("Data", "1Table", "0Table", "WordDocument"):
        try:
            stream = book.get_named_stream(name)
        except Exception:  # noqa: BLE001
            stream = None
        for blob in _embedded_pictures(stream or b""):
            key = blob[:64] + len(blob).to_bytes(8, "little")
            if key in seen:
                continue
            seen.add(key)
            out.append(blob)
            if len(out) >= _MAX_PICTURES:
                return out
    return out


def _embedded_pictures(stream: bytes) -> list[bytes]:
    """一段字节里嵌着的 PNG / JPEG（按出现的先后）。PNG 截到 IEND，JPEG 截到能解出整张图的那个结尾。"""
    found: list[bytes] = []
    at = 0
    while True:
        hits = [k for k in (stream.find(_PNG_MAGIC, at), stream.find(_JPEG_MAGIC, at)) if k >= 0]
        if not hits:
            return found
        k = min(hits)
        blob = _png_at(stream, k) if stream.startswith(_PNG_MAGIC, k) else _jpeg_at(stream, k)
        if blob:
            found.append(blob)
            at = k + len(blob)
        else:
            at = k + 3


def _png_at(stream: bytes, k: int) -> bytes:
    end = stream.find(b"IEND", k)
    if end < 0:
        return b""
    blob = stream[k:end + 8]          # IEND 块：4 字节类型 + 4 字节 CRC
    return blob if _decodes(blob) else b""


def _jpeg_at(stream: bytes, k: int) -> bytes:
    """JPEG 没有长度字段：从每一个结尾标记（FF D9）往后试，第一个能整张解出来的就是它（照片里嵌的缩略图也带 FF D8，
    外层那张解出来之前不会先在缩略图的结尾处停下——那时外层还缺一截，解不出）。"""
    at = k + 3
    for _ in range(64):
        end = stream.find(b"\xff\xd9", at)
        if end < 0:
            return b""
        blob = stream[k:end + 2]
        if _decodes(blob):
            return blob
        at = end + 2
    return b""


def _decodes(blob: bytes) -> bool:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(blob)) as im:
            im.load()
        return True
    except Exception:  # noqa: BLE001 - 解不出就不是一张完整的图
        return False


def doc_full_text(path: str | Path) -> str:
    """全文（段落 + 表格每行用「 | 」连）。读不出返回空串——与 `docx_io.docx_full_text` 同一个形状。"""
    got = read_doc(path)
    if not got.ok:
        return ""
    parts: list[str] = []
    for kind, block in got.blocks:
        if kind == "p":
            parts.append(block)
        else:
            for row in block:
                line = " | ".join(" ".join(c.split()) for c in row if c.strip())
                if line:
                    parts.append(line)
    for title, text in got.extra:
        parts.append(f"【{title}】")
        parts.extend(ln for ln in text.splitlines() if ln.strip())
    return "\n".join(parts)


# ---------------------------------------------------------------- 拆流、解 FIB、按分片表取字

def _extract(data: bytes):
    """→ (各段的字, 段落标记, 说明, 图片数)。读不出抛 `DocReadError`（人话）。

    段落标记：{正文里的第几个字: "cell" / "row" / "para"}，只对正文（main）那一段、只对 0x0D / 0x07 给；
    PAPX 读不出时是 None（`_blocks` 退回只看字的认法）。"""
    try:
        from xlrd.compdoc import CompDoc
    except ImportError as exc:  # noqa: BLE001 - 没装 xlrd 的环境本来也读不了老 .xls
        raise DocReadError("老版 Word（.doc）读不出来：这台机器缺少读 OLE2 文件的库。") from exc

    try:
        book = CompDoc(data, logfile=io.StringIO())
        word = book.get_named_stream("WordDocument")
        table0 = book.get_named_stream("0Table")
        table1 = book.get_named_stream("1Table")
    except Exception as exc:  # noqa: BLE001 - xlrd 对坏目录抛的是它自己的 CompDocError 或 struct 错
        raise DocReadError("老版 Word（.doc）读不出来：文件结构损坏，目录读不出。") from exc
    if not word:
        raise DocReadError("老版 Word（.doc）读不出来：里面没有 Word 的正文流（不是 Word 文档，或者文件损坏）。")
    if len(word) < 0x20:
        raise DocReadError("老版 Word（.doc）读不出来：正文流太短，不是完整的 Word 文档。")
    ident, nfib = struct.unpack_from("<HH", word, 0)
    if ident not in (_IDENT_97, _IDENT_95):
        raise DocReadError("老版 Word（.doc）读不出来：正文流的开头不是 Word 的标记。")
    flags = struct.unpack_from("<H", word, 0x0A)[0]
    if flags & 0x0100:
        raise DocReadError("老版 Word（.doc）读不出来：这份 Word 加了打开密码。")
    fc_min, fc_mac = struct.unpack_from("<II", word, 0x18)
    notes: list[str] = []

    if ident == _IDENT_95 or nfib < 0x65 or len(word) < _FC_CLX_AT + 8:
        # Word 6 / 95：没有 97 那套分片表，正文就在 fcMin..fcMac，按 GBK 解（中文机器上存的就是它）
        raw = word[fc_min:fc_mac]
        text = raw.decode("gb18030", errors="replace").replace(_REPLACEMENT, "")
        notes.append("这是 Word 6 / 95 的老格式，正文按 GBK 整段解的，表格只按字认")
        pictures = text.count("\x01") + text.count("\x08")
        return {"main": text}, None, notes, pictures

    ccp = struct.unpack_from("<8I", word, _CCP_AT) if len(word) >= _CCP_AT + 32 else (0,) * 8
    table = table1 if flags & 0x0200 else table0
    if not table:
        table = table0 or table1
    fc_clx, lcb_clx = struct.unpack_from("<II", word, _FC_CLX_AT)
    pieces = _pieces(table, fc_clx, lcb_clx) if table else []
    marks = None
    if pieces:
        text, fcs = _text_from_pieces(word, pieces)
        try:
            marks = _table_marks(word, table, fcs)
        except Exception:  # noqa: BLE001 - 段落属性读不出就按字认
            marks = None
        if marks is None:
            notes.append("这份的段落属性读不出，表格是按格子结束符认的，格子里多段的字可能排在表前")
    else:
        # 分片表读不出（表流缺了、Clx 坏了）：退回 fcMin..fcMac，按字节的样子判 8 位还是 16 位
        raw = word[fc_min:fc_mac]
        text = _guess_decode(raw)
        notes.append("这份的分片表读不出，正文是按开头到结尾整段解的，顺序可能和原文有出入")
    text = text[:_MAX_CHARS]
    parts: dict[str, str] = {}
    at = 0
    for name, n in zip(_CCP_NAMES, ccp):
        if n <= 0:
            continue
        parts[name] = text[at:at + n]
        at += n
    if not parts:
        parts["main"] = text
    main = parts.get("main", "")
    if marks is not None:
        marks = {cp: kind for cp, kind in marks.items() if cp < len(main)}
    pictures = main.count("\x01") + main.count("\x08")
    return parts, marks, notes, pictures


def _pieces(table: bytes, fc_clx: int, lcb_clx: int) -> list[tuple[int, int, int, bool]]:
    """分片表：[(起始 CP, 结束 CP, 在 WordDocument 流里的字节偏移, 是不是 8 位)]。读不出返回 []。"""
    if lcb_clx <= 0 or fc_clx < 0 or fc_clx + lcb_clx > len(table):
        return []
    clx = table[fc_clx:fc_clx + lcb_clx]
    pos = 0
    plc = b""
    while pos < len(clx):
        clxt = clx[pos]
        if clxt == 0x01:                      # Prc：一段属性，跳过
            if pos + 3 > len(clx):
                return []
            cb = struct.unpack_from("<H", clx, pos + 1)[0]
            pos += 3 + cb
        elif clxt == 0x02:                    # Pcdt：lcb + PlcPcd
            if pos + 5 > len(clx):
                return []
            lcb = struct.unpack_from("<I", clx, pos + 1)[0]
            plc = clx[pos + 5:pos + 5 + lcb]
            break
        else:
            return []
    if len(plc) < 4 + 8:
        return []
    n = (len(plc) - 4) // 12
    if n <= 0:
        return []
    cps = struct.unpack_from("<%dI" % (n + 1), plc, 0)
    out: list[tuple[int, int, int, bool]] = []
    base = 4 * (n + 1)
    for i in range(n):
        fc = struct.unpack_from("<I", plc, base + i * 8 + 2)[0]
        compressed = bool(fc & 0x40000000)
        fc &= 0x3FFFFFFF
        if compressed:
            fc //= 2
        if cps[i + 1] < cps[i]:
            return []
        out.append((cps[i], cps[i + 1], fc, compressed))
    return out


def _text_from_pieces(word: bytes, pieces) -> tuple[str, list[tuple[int, int]]]:
    """→ (全文, [(正文里第几个字, 它在 WordDocument 流里的字节位置)] 只记段落 / 格子结束符那几个字)。"""
    chunks: list[str] = []
    fcs: list[tuple[int, int]] = []
    total = 0
    for cp0, cp1, fc, compressed in pieces:
        n = cp1 - cp0
        if n <= 0:
            continue
        if total + n > _MAX_CHARS:
            break
        if compressed:
            raw = word[fc:fc + n]
            piece = raw.decode("cp1252", errors="replace")
            width = 1
        else:
            raw = word[fc:fc + 2 * n]
            piece = raw.decode("utf-16-le", errors="replace")
            width = 2
        for i, ch in enumerate(piece):
            if ch == "\r" or ch == "\x07":
                fcs.append((total + i, fc + i * width))
        if compressed:
            piece = piece.replace(_REPLACEMENT, "")
        chunks.append(piece)
        total += len(piece)
    return "".join(chunks), fcs


def _guess_decode(raw: bytes) -> str:
    """没有分片表时猜一把：奇数位上 0 多的是 UTF-16LE，否则按 cp1252。"""
    if len(raw) >= 4:
        zeros = sum(1 for i in range(1, len(raw), 2) if raw[i] == 0)
        if zeros * 3 >= len(raw):          # 奇数位里六成以上是 0
            return raw.decode("utf-16-le", errors="replace")
    return raw.decode("cp1252", errors="replace").replace(_REPLACEMENT, "")


# ---------------------------------------------------------------- 段落属性：哪些结束符在表格里

def _table_marks(word: bytes, table: bytes, fcs: list[tuple[int, int]]) -> dict | None:
    """每个段落 / 格子结束符是什么：{cp: "row" / "cell" / "para"}。读不出返回 None。

    "row" = 这一段是一行的结束（fTtp 或 fInnerTtp）；"cell" = 在表格里、以 0x07 结尾的格子；
    "para" = 在表格里、以 0x0D 结尾的一段（格子里按过回车）；不在表格里的不记。"""
    if len(word) < _FC_PAPX_AT + 8:
        return None
    fc_plc, lcb_plc = struct.unpack_from("<II", word, _FC_PAPX_AT)
    if lcb_plc < 12 or fc_plc + lcb_plc > len(table):
        return None
    plc = table[fc_plc:fc_plc + lcb_plc]
    n = (len(plc) - 4) // 8
    if n <= 0:
        return None
    afc = struct.unpack_from("<%dI" % (n + 1), plc, 0)
    apn = struct.unpack_from("<%dI" % n, plc, 4 * (n + 1))
    import bisect

    marks: dict[int, str] = {}
    fkp_cache: dict[int, bytes] = {}
    for cp, fc in fcs:
        i = bisect.bisect_right(afc, fc) - 1
        if i < 0 or i >= n:
            continue
        pn = apn[i] & 0x3FFFFF
        fkp = fkp_cache.get(pn)
        if fkp is None:
            fkp = word[pn * _FKP:(pn + 1) * _FKP]
            fkp_cache[pn] = fkp
        if len(fkp) < _FKP:
            continue
        kind = _para_kind(fkp, fc)
        if kind:
            marks[cp] = kind
    return marks


def _para_kind(fkp: bytes, fc: int) -> str:
    """FKP 这一页里 fc 所在那一段的表格属性："row" / "cell" / "para" / ""（不在表格里或读不出）。"""
    cpara = fkp[_FKP - 1]
    if cpara == 0 or 4 * (cpara + 1) + 13 * cpara > _FKP - 1:
        return ""
    rgfc = struct.unpack_from("<%dI" % (cpara + 1), fkp, 0)
    j = -1
    for k in range(cpara):
        if rgfc[k] <= fc < rgfc[k + 1]:
            j = k
            break
    if j < 0:
        return ""
    boff = fkp[4 * (cpara + 1) + j * 13]
    if boff == 0:
        return ""
    o = boff * 2
    if o >= _FKP:
        return ""
    cb = fkp[o]
    if cb == 0:
        if o + 1 >= _FKP:
            return ""
        length = 2 * fkp[o + 1]
        start = o + 2
    else:
        length = 2 * cb - 1
        start = o + 1
    grpprl = fkp[start + 2:start + length]          # 跳过 istd 两个字节
    in_table = ttp = False
    pos = 0
    while pos + 2 <= len(grpprl):
        sprm = struct.unpack_from("<H", grpprl, pos)[0]
        pos += 2
        spra = sprm >> 13
        if spra in (0, 1):
            size = 1
        elif spra in (2, 4, 5):
            size = 2
        elif spra == 3:
            size = 4
        elif spra == 7:
            size = 3
        else:                                        # 6：变长，第一个字节（个别两个字节）是长度
            if sprm in _TWO_BYTE_LEN:
                if pos + 2 > len(grpprl):
                    break
                size = 2 + struct.unpack_from("<H", grpprl, pos)[0]
            else:
                if pos >= len(grpprl):
                    break
                size = 1 + grpprl[pos]
        if pos + size > len(grpprl):
            break
        if sprm in (_SPRM_IN_TABLE, _SPRM_INNER_CELL) and grpprl[pos]:
            in_table = True
        elif sprm in (_SPRM_TTP, _SPRM_INNER_TTP) and grpprl[pos]:
            ttp = True
        pos += size
    if ttp:
        return "row"
    if in_table:
        return "cell"
    return ""


# ---------------------------------------------------------------- 字 → 段落与表格

#: 一个字换成什么：段落 / 软回车 / 分页 / 分栏当换行；不换行连字符当「-」；图片、脚注引用这些丢掉
_SINGLE = {
    "\x0b": "\n", "\x0c": "\n", "\x0e": "\n",
    "\x01": "", "\x02": "", "\x03": "", "\x04": "", "\x05": "", "\x06": "", "\x08": "",
    "\x1e": "-", "\x1f": "", "\xa0": " ", " ": " ", " ": " ",
}


def _field_mask(text: str) -> list[bool]:
    """每个字要不要留：域代码（0x13 与 0x14 之间）不留，域结果（0x14 与 0x15 之间）留；套着的域照样算。
    三个域记号本身也不留。"""
    if "\x13" not in text:
        return [True] * len(text)
    keep: list[bool] = []
    stack: list[str] = []
    for ch in text:
        if ch == "\x13":
            stack.append("code")
            keep.append(False)
        elif ch == "\x14":
            if stack:
                stack[-1] = "result"
            keep.append(False)
        elif ch == "\x15":
            if stack:
                stack.pop()
            keep.append(False)
        else:
            keep.append(all(s == "result" for s in stack))
    return keep


def _clean(ch: str) -> str:
    if ch in _SINGLE:
        return _SINGLE[ch]
    if "" <= ch <= "":            # Symbol / Wingdings 的私用区码位（项目符号）
        return ""
    return ch


def _plain(text: str) -> str:
    """正文之外的那几段（脚注、文本框）：丢掉控制符，格子当制表符，行当换行。"""
    keep = _field_mask(text)
    out: list[str] = []
    for ch, ok in zip(text, keep):
        if not ok:
            continue
        if ch == "\r":
            out.append("\n")
        elif ch == "\x07":
            out.append("\t")
        else:
            out.append(_clean(ch))
    lines = [ln.strip("\t ").rstrip() for ln in "".join(out).split("\n")]
    return "\n".join(ln for ln in lines if ln.strip())


def _blocks(text: str, marks: dict | None) -> list:
    """正文按文档顺序拆成 ("p", 段) 与 ("table", 行)。

    `marks` 给了就按段落属性认（见文件头）；None 退回只看字：每个 0x07 结束一格，连着的第二个 0x07 结束一行。"""
    keep = _field_mask(text)
    blocks: list = []
    rows: list[list[str]] = []          # 正在攒的一张表
    cells: list[str] = []               # 正在攒的一行
    buf: list[str] = []                 # 正在攒的一格 / 一段
    prev_cell_mark = False              # 上一个字是不是 0x07（只看字那条路用）

    def flush_table() -> None:
        nonlocal rows
        if rows:
            width = max(len(r) for r in rows)
            blocks.append(("table", [r + [""] * (width - len(r)) for r in rows]))
            rows = []

    def para(piece: str) -> None:
        line = piece.replace("\t", " ").strip()
        if line:
            flush_table()
            blocks.append(("p", line))

    def end_row() -> None:
        nonlocal cells
        if cells:
            rows.append(cells)
        cells = []

    for i, ch in enumerate(text):
        if not keep[i]:
            continue
        if marks is not None:
            kind = marks.get(i, "") if ch in ("\r", "\x07") else ""
            if ch == "\x07" or ch == "\r":
                if kind == "row":
                    # 行结束符自己那一段没有字；0x07 结尾的格子前面已经收进 cells
                    if buf and "".join(buf).strip():
                        cells.append("".join(buf).strip())
                    buf = []
                    end_row()
                elif kind == "cell" and ch == "\x07":
                    cells.append("".join(buf).strip())
                    buf = []
                elif kind == "cell" or kind == "para":
                    buf.append("\n")           # 格子里按过回车：这一段仍归这一格
                elif ch == "\x07":
                    # 属性说不在表格里的 0x07（极少见）：当格子结尾
                    cells.append("".join(buf).strip())
                    buf = []
                else:
                    if cells:
                        end_row()               # 表后面紧跟的段落：上一行收尾
                    para("".join(buf))
                    buf = []
                continue
            buf.append(_clean(ch))
            continue
        # 没有段落属性：只看字
        if ch == "\x07":
            if prev_cell_mark and not buf:
                end_row()                       # 连着的第二个 0x07：这一行结束
            else:
                cells.append("".join(buf).strip())
                buf = []
            prev_cell_mark = True
            continue
        prev_cell_mark = False
        if ch == "\r":
            if cells:
                buf.append("\n")                # 已经在攒一行：这一段归这一格
            else:
                para("".join(buf))
                buf = []
            continue
        buf.append(_clean(ch))
    if cells:
        if buf and "".join(buf).strip():
            cells.append("".join(buf).strip())
        buf = []
        end_row()
    if buf:
        para("".join(buf))
    flush_table()
    return blocks
