"""PowerPoint（.pptx）读取器：按放映顺序读每一页的文字、表格与贴的图（2026-12-02）。

用户 2026-12-02 往 docs/报价文件 放了两份报价培训讲义（.pptx），程序原先任何地方都读不了
（`sniff` 判 unknown：「这是一份 PowerPoint，这一页还不会读。」）。

- **零新依赖**：.pptx 就是一个 zip，里面每页一份 `ppt/slides/slideN.xml`（DrawingML），用 zipfile + 标准库 XML 读。
  页的先后照 `ppt/presentation.xml` 的 `p:sldIdLst`（文件名里的数字不一定是放映顺序）。
- **文字**：每个文本框一段一行（`a:p`，`a:br` 换行）；标题占位（`p:ph type="title" / "ctrTitle"`）单记成这一页的标题。
- **表格**（`a:tbl`）：逐行逐格；横向合并（`gridSpan` 后面那几格 `hMerge`）、纵向合并（`vMerge`）的那几格照写左上角那一格的字
  ——价格表里「L≤6」往往纵向跨四行，照写每一行都看得懂（同 python-docx 展开合并格的口径）。
- **图**：这一页引用的位图（`a:blip r:embed`，含组合里的、形状里填的图）按出现先后交回 (媒体文件名, 字节)，
  同一张图跨页引用只交一次；视频只报个数。图上的字交给调用方（`bll/formats/content` 照 Word 里贴的图那样抄字）。
- 演讲者备注、母版、版式不读。老版二进制 .ppt 不在这里（`sniff` 照旧说读不了）。

永不抛：读不出就交回空的（`ok=False` + `note` 一句人话）。
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from posixpath import dirname, join, normpath
from xml.etree import ElementTree as ET

_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_A = "{%s}" % _NS["a"]
_P = "{%s}" % _NS["p"]
_R = "{%s}" % _NS["r"]
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_TITLE_TYPES = {"title", "ctrTitle"}
_IMAGE_REL = "/image"
_VIDEO_RELS = ("/video", "/media")


@dataclass
class Slide:
    """一页。`texts` 是文本框里的段落（不含标题），`tables` 是这一页的表（行 × 格），`images` 是引用的媒体文件名。"""

    index: int
    title: str = ""
    texts: list[str] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    #: 与 `tables` 一一对应：每张表里横向合并的后面几格的 (行, 列)——那几格照写了左上角的字，给人看的正文里只摆一次
    spans: list[set[tuple[int, int]]] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    videos: int = 0
    hidden: bool = False


@dataclass
class PptxDoc:
    slides: list[Slide] = field(default_factory=list)
    ok: bool = False
    note: str = ""
    #: 解不开的那几页（放映顺序里第几页）：照实说，不悄悄跳过
    broken: list[int] = field(default_factory=list)


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """一份部件的关系表：rId → (规整后的目标路径, 类型尾巴)。外部链接不收。"""
    rel_path = join(dirname(part), "_rels", part.rsplit("/", 1)[-1] + ".rels")
    try:
        root = ET.fromstring(z.read(rel_path))
    except (KeyError, ET.ParseError):
        return {}
    out: dict[str, tuple[str, str]] = {}
    for rel in root.iter(_REL_NS + "Relationship"):
        if rel.get("TargetMode") == "External":
            continue
        rid, target, rtype = rel.get("Id"), rel.get("Target"), rel.get("Type") or ""
        if not rid or not target:
            continue
        full = normpath(target.lstrip("/")) if target.startswith("/") else normpath(join(dirname(part), target))
        out[rid] = (full, "/" + rtype.rsplit("/", 1)[-1])
    return out


def _slide_order(z: zipfile.ZipFile) -> list[tuple[str, bool]]:
    """放映顺序：[(slide 部件路径, 隐藏没有)]。presentation.xml 读不出就按文件名里的数字排。"""
    names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    try:
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        rels = _rels(z, "ppt/presentation.xml")
        ordered: list[tuple[str, bool]] = []
        for sid in pres.iter(_P + "sldId"):
            rid = sid.get(_R + "id")
            target = rels.get(rid or "", ("", ""))[0]
            if target in names:
                ordered.append((target, False))
        if ordered:
            seen = {t for t, _h in ordered}
            ordered.extend((n, False) for n in sorted(names, key=_num) if n not in seen)
            return ordered
    except (KeyError, ET.ParseError):
        pass
    return [(n, False) for n in sorted(names, key=_num)]


def _num(name: str) -> int:
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _para_text(p: ET.Element) -> str:
    bits: list[str] = []
    for el in p.iter():
        if el.tag == _A + "t" and el.text:
            bits.append(el.text)
        elif el.tag == _A + "br":
            bits.append("\n")
    return "".join(bits).strip()


def _body_paras(el: ET.Element) -> list[str]:
    out: list[str] = []
    for p in el.iter(_A + "p"):
        t = _para_text(p)
        if t:
            out.extend(s.strip() for s in t.split("\n") if s.strip())
    return out


def _table(tbl: ET.Element) -> tuple[list[list[str]], set[tuple[int, int]]]:
    """一张表 → (行 × 格, 横向合并的后面几格)。合并的那几格照写左上角那一格的字。"""
    rows: list[list[str]] = []
    spans: set[tuple[int, int]] = set()
    for tr in tbl.findall(_A + "tr"):
        row: list[str] = []
        for tc in tr.findall(_A + "tc"):
            text = " ".join(_body_paras(tc)).strip()
            if tc.get("hMerge") == "1" and row:
                text = row[-1]
                spans.add((len(rows), len(row)))
            elif tc.get("vMerge") == "1" and rows and len(rows[-1]) > len(row):
                text = rows[-1][len(row)]
            row.append(text)
        rows.append(row)
    return rows, spans


def _is_title(sp: ET.Element) -> bool:
    ph = sp.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
    return ph is not None and (ph.get("type") or "") in _TITLE_TYPES


def _walk(node: ET.Element, slide: Slide, embeds: list[str]) -> None:
    """照形状在页上的先后走一遍：文本框、表格、组合里的再往下走；图的 rId 记进 embeds。"""
    for child in list(node):
        tag = child.tag
        if tag == _P + "sp":
            body = child.find(_P + "txBody")
            if body is not None:
                paras = _body_paras(body)
                if paras and _is_title(child) and not slide.title:
                    slide.title = " ".join(paras)
                else:
                    slide.texts.extend(paras)
            for blip in child.iter(_A + "blip"):
                rid = blip.get(_R + "embed")
                if rid:
                    embeds.append(rid)
        elif tag == _P + "graphicFrame":
            for tbl in child.iter(_A + "tbl"):
                rows, spans = _table(tbl)
                if any(any(c for c in r) for r in rows):
                    slide.tables.append(rows)
                    slide.spans.append(spans)
        elif tag == _P + "pic":
            for blip in child.iter(_A + "blip"):
                rid = blip.get(_R + "embed")
                if rid:
                    embeds.append(rid)
        elif tag == _P + "grpSp":
            _walk(child, slide, embeds)


def read_pptx(path: str | Path) -> PptxDoc:
    """读一份 .pptx。永不抛。"""
    doc = PptxDoc()
    try:
        with zipfile.ZipFile(str(path)) as z:
            order = _slide_order(z)
            if not order:
                doc.note = "这份 PowerPoint 里一页都没有。"
                return doc
            for i, (part, _hidden) in enumerate(order, start=1):
                try:
                    root = ET.fromstring(z.read(part))
                except (KeyError, ET.ParseError):
                    doc.broken.append(i)
                    continue
                slide = Slide(index=i, hidden=root.get("show") == "0")
                tree = root.find(f"{_P}cSld/{_P}spTree")
                embeds: list[str] = []
                if tree is not None:
                    _walk(tree, slide, embeds)
                rels = _rels(z, part)
                seen: set[str] = set()
                for rid in embeds:
                    target, rtype = rels.get(rid, ("", ""))
                    if target.startswith("ppt/media/") and rtype == _IMAGE_REL and target not in seen:
                        seen.add(target)
                        slide.images.append(target)
                slide.videos = len({t for t, rt in rels.values() if rt in _VIDEO_RELS})
                doc.slides.append(slide)
    except (zipfile.BadZipFile, OSError):
        doc.note = "这份 PowerPoint 打不开（可能损坏）。"
        return doc
    doc.ok = bool(doc.slides)
    if not doc.ok:
        doc.note = "这份 PowerPoint 里没读出任何一页。"
    return doc


def pptx_images(path: str | Path, doc: PptxDoc | None = None) -> list[tuple[str, bytes]]:
    """各页引用的位图，按放映顺序交回 [(媒体文件名, 原样字节)]，同一张图只交一次。永不抛。"""
    doc = doc if doc is not None else read_pptx(path)
    out: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    try:
        with zipfile.ZipFile(str(path)) as z:
            for slide in doc.slides:
                for target in slide.images:
                    if target in seen:
                        continue
                    seen.add(target)
                    try:
                        out.append((target.rsplit("/", 1)[-1], z.read(target)))
                    except KeyError:
                        continue
    except (zipfile.BadZipFile, OSError):
        return []
    return out


def pptx_full_text(path: str | Path) -> str:
    """全文（标题、文字、表格按行拼），给检索 / 摘要用。"""
    doc = read_pptx(path)
    lines: list[str] = []
    for s in doc.slides:
        lines.append(f"第 {s.index} 页" + (f"：{s.title}" if s.title else ""))
        lines.extend(s.texts)
        for t in s.tables:
            lines.extend(" | ".join(c for c in row) for row in t)
    return "\n".join(lines)
