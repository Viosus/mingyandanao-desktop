"""用一串加工动作加工一份 Word，另存一份新的（2026-12-16，拍板见 `bll/docedit/__init__.py`）。

- `read_structure(src)`：读出正文里的段落与表格（按文档顺序、带编号）、页眉页脚的字——模型据此点名「第几段」「表几第几行」。
- `process(src, ops, out_path)`：照 `ops` 加工，另存成 `out_path`（.docx）。

口径（别退回去的）：
1. **原件一个字节都不动**；从文件对象读（云端缓存可能没有后缀）。老版 .doc 照 `bll/parsers/doc_io.read_doc` 读出段落与表格
   另建一份 docx 再加工——字体格式带不过来，结果里照说。
2. **编号一律从 1 数、照这一次加工之前那份文件**（= `read_structure` 读到的那份）：一次交几步时，前面插了、删了段落，
   后面几步的编号不用跟着改。已经删掉的那一段再点它算错。
3. **要么整份出、要么一份都不出**；存完用 python-docx 再打开一遍核过。
4. 替换文字跨着几个 run 也换得上（同一段里一个词常被拆成几截），换上的字用那一截开头那个 run 的格式；
   正文、表格里（含套着的表）、页眉页脚都换。超链接里的字不在 run 里，换不到。
5. 改一段的字保留这一段第一个 run 的格式；新插的段落照参照的那一段的段落格式与字体。
6. 带着分节符的那一段、紧跟在表格后面的最后一段删不得（删了分节设置没了 / Word 打开要修复）：只清掉字，结果里照说。

零 Qt、不联网、不落库。
"""

from __future__ import annotations

import io
import re
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext

#: 一次最多几步
MAX_OPS = 200

OP_ZH = {
    "replace": "替换文字", "set_paragraph": "改一段", "insert_paragraph": "插一段", "delete_paragraphs": "删段落",
    "format": "改段落格式", "set_cell": "改表格格子", "add_row": "表格加行", "delete_rows": "表格删行",
    "delete_table": "删表格",
}

_ALIGN = {"left": "LEFT", "center": "CENTER", "right": "RIGHT", "justify": "JUSTIFY"}
_HEX = re.compile(r"^#?([0-9A-Fa-f]{6})$")


class StepError(Exception):
    """这一步做不了：`str(exc)` 是原因（给人看的）。"""


@dataclass
class Outcome:
    ok: bool
    said: str
    steps: list = field(default_factory=list)
    path: str = ""
    notes: list = field(default_factory=list)


# ================================================================ 打开

def open_doc(src: str | Path):
    """读成一个可以改的 python-docx 文档。返回 (doc, 说明那几句)；读不了抛 StepError。"""
    from docx import Document

    from bll.formats.sniff import sniff

    p = Path(str(src))
    kind = sniff(p).kind
    if kind == "docx":
        try:
            return Document(io.BytesIO(p.read_bytes())), []
        except Exception as exc:  # noqa: BLE001
            raise StepError(f"这份 Word 打不开（{errtext.said(exc)}）。") from exc
    if kind == "doc":
        from bll.parsers.doc_io import read_doc

        got = read_doc(p)
        if not got.ok:
            raise StepError(got.note or "这份老版 Word 读不出来。")
        doc = Document()
        for block_kind, block in got.blocks:
            if block_kind == "p":
                doc.add_paragraph(str(block))
            elif block_kind == "table" and block:
                width = max(len(r) for r in block) or 1
                table = doc.add_table(rows=len(block), cols=width)
                try:
                    table.style = "Table Grid"
                except Exception:  # noqa: BLE001 - 模板里没有这个样式就不带框线
                    pass
                for i, row in enumerate(block):
                    for j, text in enumerate(row):
                        table.cell(i, j).text = str(text)
        _drop_leading_empty(doc)
        return doc, ["老版 Word 加工出来是 docx，原件的字体格式没带过来"]
    if kind in ("sheet", "csv", "xls_html", "xml_sheet"):
        raise StepError("这是一份表格，不是 Word。")
    raise StepError("这份文件不是 Word。")


def _drop_leading_empty(doc) -> None:
    """`Document()` 的空模板开头没有空段，这里只防万一：开头一段是空的且后面还有东西就去掉。"""
    body = doc.element.body
    first = body[0] if len(body) else None
    if first is not None and first.tag.endswith("}p") and not "".join(first.itertext()).strip() and len(body) > 2:
        body.remove(first)


# ================================================================ 读结构

def _blocks(doc):
    """正文按文档顺序：[("p", Paragraph) / ("t", Table)]。"""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    out = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.append(("p", Paragraph(child, doc)))
        elif tag == "tbl":
            out.append(("t", Table(child, doc)))
    return out


def _cell_text(cell) -> str:
    return "\n".join(p.text for p in cell.paragraphs).strip()


def read_structure(src: str | Path, *, start: int = 1, max_chars: int = 6000) -> tuple[dict | None, str]:
    """读出段落与表格（带编号）。返回 (结果, 读不了时那句)。`start` 从第几块接着读（块 = 一段或一张表，从 1 数）。"""
    try:
        doc, notes = open_doc(src)
    except StepError as exc:
        return None, str(exc)
    except OSError as exc:
        return None, f"这份 Word 读不了（{errtext.said(exc)}）。"
    blocks = _blocks(doc)
    items, used, p_no, t_no = [], 0, 0, 0
    next_at = 0
    for i, (kind, obj) in enumerate(blocks, 1):
        if kind == "p":
            p_no += 1
            entry = {"段": p_no, "字": obj.text}
            style = getattr(obj.style, "name", "") if obj.style is not None else ""
            if style and style not in ("Normal", "正文"):
                entry["样式"] = style
        else:
            t_no += 1
            rows = [[_cell_text(c) for c in row.cells] for row in obj.rows]
            entry = {"表": t_no, "行数": len(rows), "列数": max((len(r) for r in rows), default=0), "格子": rows}
        if i < start:
            continue
        size = len(str(entry))
        if items and used + size > max_chars:
            next_at = i
            break
        items.append(entry)
        used += size
    total_p = sum(1 for k, _o in blocks if k == "p")
    total_t = len(blocks) - total_p
    out: dict = {"段落与表格": items, "一共": f"{total_p} 段、{total_t} 张表"}
    if next_at:
        out["没读完"] = f"接着读传 start={next_at}"
    heads = []
    for s_i, sec in enumerate(doc.sections, 1):
        for name, part in (("页眉", sec.header), ("页脚", sec.footer)):
            try:
                if part.is_linked_to_previous and s_i > 1:
                    continue
                text = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            except Exception:  # noqa: BLE001
                continue
            if text:
                heads.append({"哪里": name, "字": text})
    if heads:
        out["页眉页脚"] = heads
    if notes:
        out["说明"] = "；".join(notes)
    return out, ""


# ================================================================ 替换文字

def _replace_in_paragraph(p, find: str, new: str, case: bool) -> int:
    runs = list(p.runs)
    if not runs:
        return 0
    texts = [r.text for r in runs]
    full = "".join(texts)
    flags = 0 if case else re.IGNORECASE
    spans = [m.span() for m in re.finditer(re.escape(find), full, flags)]
    if not spans:
        return 0
    for start, end in reversed(spans):
        pos, first = 0, True
        for i, r in enumerate(runs):
            t = texts[i]
            rs, re_ = pos, pos + len(t)
            pos = re_
            if re_ <= start or rs >= end:
                continue
            a, b = max(start, rs) - rs, min(end, re_) - rs
            if first:
                texts[i] = t[:a] + new + t[b:]
                first = False
            else:
                texts[i] = t[:a] + t[b:]
        # 每换一处都按换过的重算位置：从后往前换，前面的位置不变
    for r, t in zip(runs, texts):
        if r.text != t:
            r.text = t
    return len(spans)


def _all_paragraphs(doc):
    """正文、表格（含套着的）、页眉页脚里的每一段。

    认「这一格走过没有」拿元素本身（`seen` 攥着它们）：不能拿 `id(元素)`——lxml 的元素对象是现取现建的代理，
    没人攥着就收掉，下一个代理会拿到同一个 id，没走过的格被当成走过（2026-12-16 写的时候逮到：表格里的字时换时不换）。
    合并格在 `row.cells` 里重复出现，要靠它只走一遍。"""
    seen: set = set()

    def walk_cells(table):
        for row in table.rows:
            for cell in row.cells:
                if cell._tc in seen:
                    continue
                seen.add(cell._tc)
                yield from cell.paragraphs
                for inner in cell.tables:
                    yield from walk_cells(inner)

    yield from doc.paragraphs
    for t in doc.tables:
        yield from walk_cells(t)
    done_parts: set = set()
    for sec in doc.sections:
        for part in (sec.header, sec.footer, sec.first_page_header, sec.first_page_footer,
                     sec.even_page_header, sec.even_page_footer):
            try:
                if part.is_linked_to_previous:
                    continue
                key = part._element                 # 攥着元素本身，同上
            except Exception:  # noqa: BLE001
                continue
            if key in done_parts:
                continue
            done_parts.add(key)
            yield from part.paragraphs
            for t in part.tables:
                yield from walk_cells(t)


# ================================================================ 执行

class _Editor:
    def __init__(self, doc) -> None:
        self.doc = doc
        self.paras = list(doc.paragraphs)
        self.tables = list(doc.tables)
        self.rows: dict[int, list] = {}
        self.gone_p: set[int] = set()
        self.gone_t: set[int] = set()
        self.gone_r: dict[int, set] = {}

    # ---- 编号 ----

    def para(self, n) -> object:
        i = _index(n, "第几段")
        if i < 1 or i > len(self.paras):
            raise StepError(f"没有第 {i} 段（正文一共 {len(self.paras)} 段）。")
        if i in self.gone_p:
            raise StepError(f"第 {i} 段这一次里已经删了。")
        return self.paras[i - 1]

    def table(self, n) -> object:
        i = _index(n, "第几张表")
        if i < 1 or i > len(self.tables):
            raise StepError(f"没有第 {i} 张表（一共 {len(self.tables)} 张）。")
        if i in self.gone_t:
            raise StepError(f"第 {i} 张表这一次里已经删了。")
        return self.tables[i - 1]

    def row(self, t_no: int, n) -> object:
        table = self.table(t_no)
        rows = self.rows.setdefault(t_no, list(table.rows))
        i = _index(n, "第几行")
        if i < 1 or i > len(rows):
            raise StepError(f"表 {t_no} 没有第 {i} 行（一共 {len(rows)} 行）。")
        if i in self.gone_r.get(t_no, set()):
            raise StepError(f"表 {t_no} 第 {i} 行这一次里已经删了。")
        return rows[i - 1]

    # ---- 动作 ----

    def op_replace(self, op: dict) -> str:
        find = op.get("find")
        if find in (None, ""):
            raise StepError("没给要换掉的字。")
        find = str(find)
        new = "" if op.get("replace") is None else str(op.get("replace"))
        case = op.get("match_case")
        case = True if case is None else bool(case)
        n = sum(_replace_in_paragraph(p, find, new, case) for p in _all_paragraphs(self.doc))
        if not n:
            return f"文中没有「{find}」，没换"
        return f"把 {n} 处「{find}」换成了「{new}」"

    def op_set_paragraph(self, op: dict) -> str:
        p = self.para(op.get("index"))
        text = op.get("text")
        if text is None:
            raise StepError("没给这一段改成什么。")
        _set_text(p, str(text))
        return f"第 {_index(op.get('index'), '')} 段改了"

    def op_insert_paragraph(self, op: dict) -> str:
        from docx.text.paragraph import Paragraph

        after, before = op.get("after"), op.get("before")
        if (after in (None, "")) == (before in (None, "")):
            raise StepError("插在哪一段后面（after）或前面（before），给一个。")
        texts = op.get("text")
        texts = texts if isinstance(texts, list) else [texts]
        texts = [str(t) for t in texts if t is not None]
        if not texts:
            raise StepError("没给插进去的字。")
        ref_no = after if after not in (None, "") else before
        ref = self.para(ref_no)
        anchor = ref._p
        for k, text in enumerate(texts):
            new_p = _clone_paragraph(ref._p)
            if after not in (None, ""):
                anchor.addnext(new_p)
                anchor = new_p
            else:
                ref._p.addprevious(new_p)
            para = Paragraph(new_p, ref._parent)
            _set_text(para, text)
            style = str(op.get("style") or "").strip()
            if style:
                try:
                    para.style = self.doc.styles[style]
                except KeyError as exc:
                    raise StepError(f"这份 Word 里没有叫「{style}」的样式。") from exc
        where = f"第 {_index(ref_no, '')} 段{'后面' if after not in (None, '') else '前面'}"
        return f"在{where}插了 {len(texts)} 段"

    def op_delete_paragraphs(self, op: dict) -> str:
        nums = _numbers(op.get("indexes"), "哪几段")
        kept = []
        for n in nums:
            p = self.para(n)
            el = p._p
            nxt, prev = el.getnext(), el.getprevious()
            last = nxt is None or nxt.tag.endswith("}sectPr")
            pinned = (el.pPr is not None and el.pPr.sectPr is not None) or \
                (last and prev is not None and prev.tag.endswith("}tbl"))
            if pinned:
                _set_text(p, "")
                kept.append(n)
            else:
                el.getparent().remove(el)
            self.gone_p.add(n)
        said = f"删了 {len(nums)} 段（第 {_nums_said(nums)} 段）"
        if kept:
            said += f"；第 {_nums_said(kept)} 段带着分节或排在表格后面收尾，只清了字"
        return said

    def op_format(self, op: dict) -> str:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt, RGBColor

        nums = _numbers(op.get("indexes"), "哪几段")
        paras = [self.para(n) for n in nums]
        kw = {}
        for key in ("bold", "italic", "underline"):
            if op.get(key) is not None:
                kw[key] = bool(op.get(key))
        size = op.get("font_size")
        if size not in (None, ""):
            try:
                kw["size"] = Pt(float(size))
            except (TypeError, ValueError) as exc:
                raise StepError("字号要写成数。") from exc
        color = op.get("color")
        if color:
            m = _HEX.match(str(color).strip())
            if not m:
                raise StepError(f"颜色「{color}」要写成 #FF0000 这样的六位色值。")
            kw["color"] = RGBColor.from_string(m.group(1).upper())
        name = str(op.get("font_name") or "").strip()
        align = op.get("align")
        if align and align not in _ALIGN:
            raise StepError("对齐只认 left / center / right / justify。")
        if not (kw or name or align):
            raise StepError("没给要改成什么格式。")
        for p in paras:
            if align:
                p.alignment = getattr(WD_ALIGN_PARAGRAPH, _ALIGN[align])
            for r in p.runs:
                for k, v in kw.items():
                    if k == "size":
                        r.font.size = v
                    elif k == "color":
                        r.font.color.rgb = v
                    else:
                        setattr(r.font, k, v)
                if name:
                    _set_font_name(r, name)
        return f"第 {_nums_said(nums)} 段改了格式"

    def op_set_cell(self, op: dict) -> str:
        t_no = _index(op.get("table"), "第几张表")
        row = self.row(t_no, op.get("row"))
        c = _index(op.get("col"), "第几格")
        cells = row.cells
        if c < 1 or c > len(cells):
            raise StepError(f"表 {t_no} 这一行没有第 {c} 格（一共 {len(cells)} 格）。")
        text = op.get("text")
        _set_cell_text(cells[c - 1], "" if text is None else str(text))
        return f"表 {t_no} 第 {_index(op.get('row'), '')} 行第 {c} 格改了"

    def op_add_row(self, op: dict) -> str:
        from docx.table import _Row

        t_no = _index(op.get("table"), "第几张表")
        table = self.table(t_no)
        rows = self.rows.setdefault(t_no, list(table.rows))
        after = op.get("after")
        ref = self.row(t_no, after) if after not in (None, "") else rows[-1]
        values = op.get("values")
        lines = values if isinstance(values, list) and values and isinstance(values[0], list) else [values or []]
        anchor = ref._tr
        for vals in lines:
            new_tr = deepcopy(ref._tr)
            anchor.addnext(new_tr)
            anchor = new_tr
            new_row = _Row(new_tr, table)
            vals = vals if isinstance(vals, list) else [vals]
            cells = new_row.cells
            if len(vals) > len(cells):
                raise StepError(f"表 {t_no} 一行只有 {len(cells)} 格，给了 {len(vals)} 个值。")
            for i, cell in enumerate(cells):
                _set_cell_text(cell, str(vals[i]) if i < len(vals) and vals[i] is not None else "")
        where = f"第 {_index(after, '')} 行后面" if after not in (None, "") else "最后"
        return f"表 {t_no} {where}加了 {len(lines)} 行"

    def op_delete_rows(self, op: dict) -> str:
        t_no = _index(op.get("table"), "第几张表")
        table = self.table(t_no)
        nums = _numbers(op.get("rows"), "哪几行")
        rows = self.rows.setdefault(t_no, list(table.rows))
        gone = self.gone_r.setdefault(t_no, set())
        if len(set(nums) | gone) >= len(rows):
            raise StepError(f"表 {t_no} 的行全删了就没有这张表了。")
        for n in nums:
            tr = self.row(t_no, n)._tr
            tr.getparent().remove(tr)
            gone.add(n)
        return f"表 {t_no} 删了 {len(nums)} 行（第 {_nums_said(nums)} 行）"

    def op_delete_table(self, op: dict) -> str:
        t_no = _index(op.get("table"), "第几张表")
        table = self.table(t_no)
        el = table._tbl
        nxt = el.getnext()
        parent = el.getparent()
        parent.remove(el)
        self.gone_t.add(t_no)
        # 表格后面紧跟着分节（文件最后）时补一段空的：body 最后一个块是表格 Word 打开要修复
        if nxt is not None and nxt.tag.endswith("}sectPr"):
            prev = nxt.getprevious()
            if prev is not None and prev.tag.endswith("}tbl"):
                from docx.oxml import OxmlElement

                nxt.addprevious(OxmlElement("w:p"))
        return f"删了表 {t_no}"


# ================================================================ 小帮手

def _index(value, what: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise StepError(f"{what or '编号'}要写成整数。") from exc


def _numbers(spec, what: str) -> list[int]:
    if spec in (None, "", []):
        raise StepError(f"没给{what}。")
    parts = spec if isinstance(spec, list) else re.split(r"[,，、\s]+", str(spec).strip())
    out: set[int] = set()
    for part in parts:
        text = str(part).strip()
        if not text:
            continue
        bits = re.split(r"\s*(?:-|－|~|～|到|至)\s*", text)
        try:
            lo = int(bits[0])
            hi = int(bits[1]) if len(bits) == 2 else lo
        except (ValueError, IndexError) as exc:
            raise StepError(f"「{text}」认不出是{what}。") from exc
        if lo > hi:
            lo, hi = hi, lo
        if hi - lo > 100_000:
            raise StepError(f"「{text}」太大了。")
        out.update(range(lo, hi + 1))
    if not out:
        raise StepError(f"没给{what}。")
    return sorted(out)


def _nums_said(nums: list[int]) -> str:
    blocks: list[list[int]] = []
    for n in sorted(set(nums)):
        if blocks and n == blocks[-1][1] + 1:
            blocks[-1][1] = n
        else:
            blocks.append([n, n])
    parts = [f"{a}" if a == b else f"{a}～{b}" for a, b in blocks]
    return "、".join(parts[:6]) + ("等" if len(parts) > 6 else "")


def _set_text(p, text: str) -> None:
    """改一段的字，留下第一个 run 的格式；没有 run 就加一个。"""
    runs = list(p.runs)
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)


def _set_cell_text(cell, text: str) -> None:
    paras = list(cell.paragraphs)
    for extra in paras[1:]:
        extra._p.getparent().remove(extra._p)
    _set_text(paras[0], text)


def _clone_paragraph(p_el):
    """照参照的那一段做一段空的：段落格式整个带上、字体照第一个 run。"""
    from docx.oxml.ns import qn

    new = deepcopy(p_el)
    first_rpr = None
    for r in p_el.iter(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        if rpr is not None:
            first_rpr = deepcopy(rpr)
        break
    for child in list(new):
        if child.tag != qn("w:pPr"):
            new.remove(child)
    ppr = new.find(qn("w:pPr"))
    if ppr is not None:
        sect = ppr.find(qn("w:sectPr"))
        if sect is not None:
            ppr.remove(sect)                       # 分节只留在原来那一段
    if first_rpr is not None:
        from docx.oxml import OxmlElement

        r = OxmlElement("w:r")
        r.append(first_rpr)
        new.append(r)
    return new


def _set_font_name(run, name: str) -> None:
    """西文与中文字体一起换（只设 `font.name` 中文照旧是原来那一种）。"""
    from docx.oxml.ns import qn

    run.font.name = name
    rpr = run._r.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        from docx.oxml import OxmlElement

        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    fonts.set(qn("w:eastAsia"), name)


# ================================================================ 这一步要做什么（工具条逐件那几行）

def describe(op) -> str:
    """一步要做什么，照参数说（还没做）。认不出也说得出一句。"""
    if not isinstance(op, dict):
        return "（这一步写错了）"
    name = str(op.get("op") or "").strip()
    zh = OP_ZH.get(name, name or "（没写做什么）")
    g = lambda k: str(op.get(k) if op.get(k) is not None else "").strip()       # noqa: E731

    def nums(k: str) -> str:
        v = op.get(k)
        return "、".join(str(x) for x in v) if isinstance(v, list) else g(k)

    if name == "replace":
        return f"{zh}：「{g('find')}」换成「{g('replace')}」"
    if name == "set_paragraph":
        return f"{zh}：第 {g('index')} 段改成「{_cut(g('text'))}」"
    if name == "insert_paragraph":
        where = f"第 {g('after')} 段后面" if g("after") else f"第 {g('before')} 段前面"
        texts = op.get("text") if isinstance(op.get("text"), list) else [op.get("text")]
        return f"{zh}：{where}插「{_cut('／'.join(str(t) for t in texts if t is not None))}」"
    if name == "delete_paragraphs":
        return f"{zh}：第 {nums('indexes')} 段"
    if name == "format":
        return f"{zh}：第 {nums('indexes')} 段"
    if name == "set_cell":
        return f"{zh}：表 {g('table')} 第 {g('row')} 行第 {g('col')} 格改成「{_cut(g('text'))}」"
    if name == "add_row":
        where = f"第 {g('after')} 行后面" if g("after") else "最后"
        return f"{zh}：表 {g('table')} {where}"
    if name == "delete_rows":
        return f"{zh}：表 {g('table')} 第 {nums('rows')} 行"
    if name == "delete_table":
        return f"{zh}：表 {g('table')}"
    return zh


def _cut(text: str, limit: int = 40) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


# ================================================================ 入口

def process(src: str | Path, ops, out_path: str | Path) -> Outcome:
    """照 `ops` 加工 `src`，另存成 `out_path`（.docx）。原件不动；一步不成整份不出。"""
    if not isinstance(ops, list) or not ops:
        return Outcome(False, "没给要做哪几步。")
    if len(ops) > MAX_OPS:
        return Outcome(False, f"一次最多 {MAX_OPS} 步，这次给了 {len(ops)} 步。")
    try:
        doc, notes = open_doc(src)
    except StepError as exc:
        return Outcome(False, str(exc))
    except OSError as exc:
        return Outcome(False, f"这份 Word 读不了（{errtext.said(exc)}）。")
    editor = _Editor(doc)
    steps: list[str] = []
    for i, op in enumerate(ops, 1):
        name = str(op.get("op") or "").strip() if isinstance(op, dict) else ""
        handler = getattr(editor, f"op_{name}", None) if name in OP_ZH else None
        if handler is None:
            return Outcome(False, f"第 {i} 步「{name or '（没写做什么）'}」不认得，一步都没做，没出文件。", steps=steps)
        try:
            steps.append(handler(op))
        except StepError as exc:
            return Outcome(False, f"第 {i} 步（{OP_ZH[name]}）：{exc} 一步都没做，没出文件。", steps=steps)
        except Exception as exc:  # noqa: BLE001
            _log(f"第 {i} 步 {name} 出错: {exc!r}")
            return Outcome(False, f"第 {i} 步（{OP_ZH[name]}）没做成（{errtext.said(exc)}），一步都没做，没出文件。",
                           steps=steps)
    out = Path(str(out_path))
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(out))
    except Exception as exc:  # noqa: BLE001
        _log(f"存盘出错 {out}: {exc!r}")
        _unlink(out)
        return Outcome(False, f"加工完了但存不下来（{errtext.said(exc)}），没出文件。", steps=steps)
    try:
        from docx import Document

        Document(str(out))
    except Exception as exc:  # noqa: BLE001
        _unlink(out)
        return Outcome(False, f"加工出来的那份打不开（{errtext.said(exc)}），没出文件。", steps=steps)
    return Outcome(True, "；".join(steps) + "。", steps=steps, path=str(out), notes=notes)


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _log(msg: str) -> None:
    """细节只进运行记录（stderr 由 `bll/runlog.install` 接到 运行记录.log，铁律 6）。"""
    import sys

    print(f"[docedit.word] {msg}", file=sys.stderr, flush=True)
