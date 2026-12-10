"""出单格式的标记：一张公司放进来的空白原件 → 带占位的模板（2026-12-03，单据格式自助管理一期第 3 步）。

每份格式只标记一次：程序先认（表体、合计、表头的标签格、打勾格），认不出的标签交给模型**只从字段目录里挑**（铁律 1，程序核键
在不在目录里），人在标记窗（`ui/widgets/template_mark_dialog.py`）里核对改正，最后照对照表写出带占位的模板
（占位写法见 `bll/formats/doc_fields.py` 文件头），交给 `company_templates.submit` 存。

认法：
- **表体**：前 60 行里认得出至少三种列（宽、高、数量、产品名称、编号、单价、金额…，叫法在 `doc_fields.ROLES`）的那一行是表头
  （两行表头的——「尺寸」下面分「高 / 宽」——两行并起来认）；表头下面第一行若写着「产品名称：」是组头、它下面是一片一行那一行；
  一直到「合计 / 小计 / 总计」那一行或下一个「标签：」行之前都是表体（原件上那几行样例收成一行）；
- **合计**：「合计」那一行里落在数量、面积、金额那几列的格子；
- **表头的格子**：「需方：」这类以冒号结尾的标签右边那一格（合并格算左上角，同 `custom_form._label_slots`）、
  「需方：____」同一格里标签后面那一截（留标签、换掉后面的，同 `tools/make_xls_templates._swap_after`）；
  不带冒号、正好是字段叫法的标签右边空着的那一格；
- **打勾格**：「□送货 □自提」里每个框后面跟着的那个词。
- **清掉原件上的样例值**：认成字段的格子里原来的字、表体样例行（2026-09-14 那次教训：原版那几格里带着上一单的合同号与 √）。

两边当事人都有的叫法（地址、电话、开户行、账号…）单看标签分不出是谁的，交给模型照整张表的样子判。纯 bll、零 Qt。
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from bll.formats import doc_fields as df

#: 认表头最多看前几行、一张表最多看几行几列
HEAD_SCAN_ROWS = 60
MAX_ROWS = 300
MAX_COLS = 40
#: 一个标签最多几个字（「需方（盖章）：」这种也算）
LABEL_MAX = 14
#: 标签后面那一截超过这么长就当是印好的条款，不当样例值清
TAIL_MAX = 30
_TOTAL_WORDS = ("合计", "小计", "总计", "合 计", "共计")
_BOX_CHARS = "□☐"
#: 标签后面那一截带着这些标点的，是印好的一句话，不是样例值
_SENTENCE_MARKS = "，。！？；!?"
#: 「代办运输 （ ）  自提 （√）」这种用括号当框的打勾格
#: 标签后面打头的那一截日期样例（「2026 年 0月 日」「____年__月__日」）
_DATE_SAMPLE_RE = re.compile(r"\s*[\d_＿\s]{0,6}年[\d_＿\s]{0,4}月[\d_＿\s]{0,4}日")
#: 「加工要求」那一整块里，样例要求后面印着的收款户头（「公司名称：」「开户行：」…）照留
_BLOCK_KEEP_RE = re.compile(r"^\s*(公司名称|户\s*名|开户行|开户银行|账\s*号|行\s*号|收款)")
_PAREN_TICK_RE = re.compile(r"([^\s（(）)，,；;：:]{1,6})\s*([（(])\s*√?\s*([)）])")
_UNDERLINE_RE = re.compile(r"^[_＿\s　.。…-]*$")
_LABEL_RE = re.compile(r"^(.{1,%d}?)\s*[：:]\s*(.*)$" % LABEL_MAX, re.S)
_PH_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_CELL_RE = re.compile(r"^([A-Z]{1,3})(\d+)$")

NO_TABLE = "没有认出逐片的表体（表头里要有宽、高、数量这几列中的几样）。"


@dataclass
class Slot:
    """表头的一格。`how`：cell = 这一整格写占位；tail = 标签那一格里标签后面那一截换成占位；tick = 打勾格里那一个框。"""

    sheet: str
    cell: str
    key: str = ""
    how: str = "cell"
    label: str = ""
    label_cell: str = ""
    sample: str = ""
    source: str = "program"
    #: 打勾格：框后面那个词（「送货」）
    word: str = ""


@dataclass
class Table:
    sheet: str
    header_row: int
    first_row: int
    group_row: int = 0
    last_row: int = 0
    #: {列号: 角色}
    columns: dict = field(default_factory=dict)
    #: {列号: 表头的字}
    headers: dict = field(default_factory=dict)
    totals_row: int = 0
    #: {列号: 合计的键（total.qty …）}
    totals: dict = field(default_factory=dict)
    #: 汇总表（`sum.`）还是逐片（`row.`）
    kind: str = "row"
    #: 「加工要求 / 备注」那一整块（表体右边竖着并起来的一栏）：(左上角那一行, 起列, 止列, 最下面那一行)；没有就是空元组
    block: tuple = ()


@dataclass
class Mapping:
    sheets: list = field(default_factory=list)
    slots: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    #: 认不出、还没对上字段的标签（交给模型那一批）
    unresolved: list = field(default_factory=list)
    #: 会丢、会清掉的东西（数据，标记窗里列出来）
    warnings: list = field(default_factory=list)
    cleared: list = field(default_factory=list)

    @property
    def table(self) -> Table | None:
        return next((t for t in self.tables if t.kind == "row"), None)


# ---------------------------------------------------------------- 打开

@dataclass
class Opened:
    workbook: object = None
    original: bytes = b""
    ext: str = ""
    name: str = ""
    warnings: list = field(default_factory=list)


def open_original(path) -> Opened:
    """放进来的空白原件 → openpyxl 的工作簿（.xls 先连样式边框底色一起搬成 xlsx）。打不开抛 ValueError（中文）。"""
    p = Path(path)
    ext = p.suffix.lower()
    data = p.read_bytes()
    out = Opened(original=data, ext=ext, name=p.name)
    from bll.formats.sniff import sheet_format

    kind = sheet_format(p)                  # 看内容不看后缀（同整理页判档）
    if kind == "xls":
        from bll.excel.xls_copy import workbook_from_xls

        out.workbook = workbook_from_xls(p)
        out.ext = ".xls"
        return out
    if kind != "xlsx":
        raise ValueError("出单格式这一期只收 Excel（.xlsx / .xls）。")
    from openpyxl import load_workbook

    try:
        out.workbook = load_workbook(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("这份 Excel 打不开，可能已损坏或被加密。") from exc
    out.ext = ".xlsx"
    from bll.excel.session import lossy_parts

    lost = lossy_parts(p)
    if lost:
        out.warnings.append("存成格式时会丢掉：" + "、".join(lost))
    return out


def to_bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- 认

def _ref(r: int, c: int) -> str:
    from openpyxl.utils import get_column_letter

    return f"{get_column_letter(c)}{r}"


def parse_ref(ref: str) -> tuple:
    from openpyxl.utils import column_index_from_string

    m = _CELL_RE.match(str(ref or "").upper())
    if not m:
        return 0, 0
    return int(m.group(2)), column_index_from_string(m.group(1))


def _merges(ws) -> tuple:
    """(非左上角那几格 → 左上角, 左上角 → 右下角)。"""
    under, span = {}, {}
    for rng in ws.merged_cells.ranges:
        span[(rng.min_row, rng.min_col)] = (rng.max_row, rng.max_col)
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    under[(r, c)] = (rng.min_row, rng.min_col)
    return under, span


def _texts(ws) -> dict:
    out = {}
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, MAX_ROWS),
                            max_col=min(ws.max_column or 1, MAX_COLS)):
        for cell in row:
            if cell.value is not None and str(cell.value).strip():
                out[(cell.row, cell.column)] = str(cell.value).strip()
    return out


def _squash(text) -> str:
    return "".join(str(text or "").split())


def _row_roles(texts: dict, under: dict, r: int, *, prefix_row: int = 0) -> tuple:
    """第 r 行（并上 `prefix_row` 那一行同一列的字）认出的角色 {列: 角色} 与表头字 {列: 字}。"""
    roles, heads = {}, {}
    cols = sorted({c for (rr, c) in texts if rr in (r, prefix_row)})
    for c in cols:
        own = texts.get((r, c), "")
        top = texts.get((prefix_row, c), "") if prefix_row else ""
        if not own and (r, c) in under:
            own = ""
        role = df.role_for_header(own) or (df.role_for_header(top + own) if top else "") \
            or (df.role_for_header(top) if top and not own else "")
        if role and role not in roles.values():
            roles[c] = role
            heads[c] = (top + own) if top and not df.role_for_header(own) else (own or top)
    return roles, heads


_PIECE_HINTS = {"width", "height", "qty", "product"}


def _find_header(ws, texts: dict, under: dict) -> tuple:
    """(表头最后一行, 角色, 表头字)；没认出回 (0, {}, {})。"""
    best = (0, {}, {})
    for r in range(1, min(ws.max_row or 1, HEAD_SCAN_ROWS) + 1):
        for prefix in (0, r - 1):
            roles, heads = _row_roles(texts, under, r, prefix_row=prefix if prefix else 0)
            if len(roles) >= 3 and _PIECE_HINTS & set(roles.values()) and len(roles) > len(best[1]):
                best = (r, roles, heads)
        if best[0]:
            # 往下一行还能认出更多（两行表头）的照下一行；否则就是这一行
            nxt, nroles, nheads = r + 1, *_row_roles(texts, under, r + 1, prefix_row=r)
            if len(nroles) > len(best[1]):
                best = (nxt, nroles, nheads)
            break
    return best


def _is_total_row(texts: dict, r: int, first_cols: int = 4) -> bool:
    for (rr, c), text in texts.items():
        if rr == r and c <= first_cols and any(_squash(text).startswith(_squash(w)) for w in _TOTAL_WORDS):
            return True
    return False


def _is_label_row(texts: dict, r: int) -> bool:
    for (rr, c), text in texts.items():
        if rr == r and c <= 2 and _LABEL_RE.match(text) and not _PH_RE.search(text):
            return True
    return False


def _find_table(ws, kind: str = "row", *, head_row: int = 0) -> Table | None:
    texts = _texts(ws)
    under, _span = _merges(ws)
    if head_row:
        # 人点名的表头那一行（标记窗「设为表体」）：并不并上一行（两行表头）取认出更多的那种
        head = head_row
        roles, heads = max((_row_roles(texts, under, head_row, prefix_row=p) for p in (0, head_row - 1) if p >= 0),
                           key=lambda rh: len(rh[0]))
        if len(roles) < 2:
            return None
    else:
        head, roles, heads = _find_header(ws, texts, under)
    if not head:
        return None
    t = Table(sheet=ws.title, header_row=head, first_row=head + 1, columns=roles, headers=heads, kind=kind)
    first_text = _squash(texts.get((t.first_row, min(roles) if roles else 1), "") or texts.get((t.first_row, 1), ""))
    if first_text.startswith("产品名称"):
        t.group_row, t.first_row = t.first_row, t.first_row + 1
    end = t.first_row
    last_used = max([rr for (rr, _c) in texts] or [t.first_row])
    for r in range(t.first_row, min(last_used, MAX_ROWS) + 1):
        if _is_total_row(texts, r):
            t.totals_row = r
            break
        if _squash(texts.get((r, 1), "")).startswith("产品名称"):
            end = r                         # 下一组的组头（「产品名称：」）：还在表体里
            continue
        if r > t.first_row and _is_label_row(texts, r):
            break
        end = r
    t.last_row = max(t.first_row, end if t.totals_row == 0 else t.totals_row - 1)
    top = t.group_row or t.first_row
    for (r, c), (r2, c2) in sorted(_span.items()):
        if r == top and r2 >= min(t.last_row, top + 1) and r2 > r and c >= min(roles):
            # 表体右边竖着并起来的一整块（「加工要求」「备注」写一大段的那一栏）：不是逐片的一列
            t.block = (r, c, c2, r2)
            for col in range(c, c2 + 1):
                t.columns.pop(col, None)
                t.headers.pop(col, None)
            break
    if t.totals_row:
        for c, role in roles.items():
            if role in ("qty", "area", "amount"):
                t.totals[c] = df.TOTAL + role
    return t


def table_at(ws, row: int, kind: str = "row") -> Table | None:
    """人在标记窗里点中表体那一行的任一格（程序没认出表体时）：上面那一行当表头，往下同程序那一遍认表体、合计、
    右边那一整块。点在组头（「产品名称：」）下面那一行也认。表头那一行认不出两列就交回 None。"""
    texts = _texts(ws)
    head = row - 1
    if head >= 1 and _squash(texts.get((head, 1), "")).startswith("产品名称"):
        head -= 1
    if head < 1:
        return None
    return _find_table(ws, kind, head_row=head)


def set_key(mp: Mapping, slot: Slot, key: str) -> None:
    """人在标记窗里给一格改了字段（就地改 `mp`）：对上了的从「认不出」挪进格子里；改成不填的留在原处（清样例照旧）。"""
    slot.key, slot.source = key or "", "person"
    if slot.key and slot in mp.unresolved:
        mp.unresolved.remove(slot)
        mp.slots.append(slot)


def assign(wb, mp: Mapping, sheet: str, row: int, col: int, key: str) -> Slot:
    """人点中一格、指派一个字段：这一格原先认过的就改它，没认过的新起一格（标签取左边那一格的字）。"""
    ref = _ref(row, col)
    slot = next((s for s in mp.slots + mp.unresolved if s.sheet == sheet and s.cell == ref and s.how == "cell"), None)
    if slot is None:
        ws = wb[sheet]
        left = ws.cell(row=row, column=max(1, col - 1)).value if col > 1 else None
        own = ws.cell(row=row, column=col).value
        slot = Slot(sheet=sheet, cell=ref, how="cell", label=str(left or "").strip().rstrip("：:"),
                    label_cell=_ref(row, max(1, col - 1)), sample="" if own is None else str(own).strip())
        mp.unresolved.append(slot)
    set_key(mp, slot, key)
    return slot


def set_table(wb, mp: Mapping, sheet: str, row: int) -> Table | None:
    """把人点中的那一行（所在的表）设成逐片的表体：换掉原先认的那一张，落在新表体里的表头格子拿掉（就地改 `mp`）。
    认不出交回 None、`mp` 不动。"""
    t = table_at(wb[sheet], row)
    if t is None:
        return None
    mp.tables = [x for x in mp.tables if x.kind != "row" and x.sheet != sheet] + [t]
    mp.slots = [s for s in mp.slots if not _in_table(t, s.sheet, *parse_ref(s.cell))]
    mp.unresolved = [s for s in mp.unresolved if not _in_table(t, s.sheet, *parse_ref(s.cell))]
    return t


def _right_target(ws, under: dict, span: dict, r: int, c: int):
    """标签那一格右边第一个自己的格（跳过标签所在的合并区）。"""
    stop = span.get((r, c), (r, c))[1]
    nc = stop + 1
    if nc > min(ws.max_column or nc, MAX_COLS):
        return None
    return under.get((r, nc), (r, nc))


def _tick_slots(ws, r: int, c: int, text: str) -> list:
    out = []
    for m in re.finditer("[%s]\\s*([^\\s%s□☐，,；;。]{1,6})" % (_BOX_CHARS, _BOX_CHARS), text):
        word = m.group(1)
        key = next((f.key for f in df.FIELDS if f.tick and any(word.startswith(w) for w in f.words)), "")
        out.append(Slot(sheet=ws.title, cell=_ref(r, c), key=key, how="tick", label=word, label_cell=_ref(r, c),
                        word=word, sample=text))
    return out


def _paren_tick_slots(ws, r: int, c: int, text: str) -> list:
    out = []
    for m in _PAREN_TICK_RE.finditer(text):
        word = m.group(1)
        key = next((f.key for f in df.FIELDS if f.tick and any(word.endswith(w) or w.startswith(word)
                                                              for w in f.words)), "")
        if key:
            out.append(Slot(sheet=ws.title, cell=_ref(r, c), key=key, how="paren", label=word, label_cell=_ref(r, c),
                            word=word, sample=text))
    return out


def propose(wb, *, warnings=()) -> Mapping:
    """程序这一遍：表体、合计、表头的格子、打勾格。认不出的标签进 `unresolved`。"""
    mp = Mapping(sheets=[ws.title for ws in wb.worksheets], warnings=list(warnings or []))
    found = [t for t in (_find_table(ws) for ws in wb.worksheets) if t is not None]
    sized = [t for t in found if {"width", "height"} & set(t.columns.values())]
    if sized:
        # 几张表都带宽高（「合同 + 明细」那种：合同那一张按产品写汇总、明细那一张逐片）：表名里写着「明细」的、
        # 否则最后那一张是逐片；别的当按产品汇总（人在标记窗里能改）
        piece = next((t for t in sized if "明细" in t.sheet), sized[-1])
    else:
        piece = found[0] if found else None     # 没有宽高列的表（只按产品写面积单价金额的）也当表体
    for t in found:
        if t is piece:
            mp.tables.append(t)
        elif piece is not None and t.sheet != piece.sheet and ({"amount", "area"} & set(t.columns.values())):
            t.kind = "sum"
            t.columns = {c: role for c, role in t.columns.items() if role in df.SUM_ROLES}
            mp.tables.append(t)
    for ws in wb.worksheets:
        texts = _texts(ws)
        under, span = _merges(ws)
        taken = set()
        for t in mp.tables:
            if t.sheet != ws.title:
                continue
            if t.totals_row:
                taken |= {(r, c) for (r, c) in texts if r == t.totals_row}
            if t.block:
                r, c = t.block[0], t.block[1]
                text = texts.get((r, c), "")
                m = _LABEL_RE.match(text)
                if m and df.field_for_label(m.group(1)) == "requirements":
                    mp.slots.append(Slot(sheet=ws.title, cell=_ref(r, c), key="requirements", how="tail",
                                         label=m.group(1).strip(), label_cell=_ref(r, c), sample=m.group(2).strip()))
                else:
                    mp.slots.append(Slot(sheet=ws.title, cell=_ref(r, c), key="requirements", how="cell",
                                         label=t.headers.get(c, "") or "加工要求", label_cell=_ref(r, c), sample=text))
        for (r, c), text in sorted(texts.items()):
            if (r, c) in under or (r, c) in taken or _PH_RE.search(text):
                continue
            if any(_in_table(t, ws.title, r, c) for t in mp.tables):
                continue
            if any(ch in text for ch in _BOX_CHARS):
                mp.slots += _tick_slots(ws, r, c, text)
                continue
            parens = _paren_tick_slots(ws, r, c, text)
            if parens:
                mp.slots += parens
                continue
            m = _LABEL_RE.match(text)
            label = m.group(1).strip() if m else text
            tail = m.group(2).strip() if m else ""
            key = df.field_for_label(label)
            if m is None and not key:
                continue                    # 不带冒号、又不是字段叫法的：印好的字，不碰
            date = _DATE_SAMPLE_RE.match(tail) if tail else None
            if key and date and date.end() < len(tail):
                # 「交货时间: 2026 年 0月 日 （自收到定金之日起）(说明：…）」：只换掉日期那一截，后面印好的说明照留
                mp.slots.append(Slot(sheet=ws.title, cell=_ref(r, c), key=key, how="date", label=label,
                                     label_cell=_ref(r, c), sample=tail[:date.end()].strip()))
                continue
            if tail and not _UNDERLINE_RE.match(tail):
                if len(tail) > TAIL_MAX or any(ch in tail for ch in _SENTENCE_MARKS):
                    continue                # 标签后面写着一大段 / 一句话：印好的条款
                if key:
                    mp.slots.append(Slot(sheet=ws.title, cell=_ref(r, c), key=key, how="tail", label=label,
                                         label_cell=_ref(r, c), sample=tail))
                else:
                    mp.unresolved.append(Slot(sheet=ws.title, cell=_ref(r, c), how="tail", label=label,
                                              label_cell=_ref(r, c), sample=tail))
                continue
            target = _right_target(ws, under, span, r, c)
            if target is not None and any(_in_table(t, ws.title, *target) or _in_block(t, ws.title, *target)
                                          for t in mp.tables):
                continue                    # 指进表体或右边那一整块的（表底下多留的空组头「产品名称：」）
            how, cell = ("cell", _ref(*target)) if target is not None else ("tail", _ref(r, c))
            sample = ""
            if target is not None:
                right_text = texts.get(target, "")
                if right_text and (_LABEL_RE.match(right_text) or df.field_for_label(right_text)):
                    how, cell = "tail", _ref(r, c)          # 右边那一格是下一个标签：写在标签这一格里（它自己另算）
                else:
                    sample = right_text
                    taken.add(target)
            slot = Slot(sheet=ws.title, cell=cell, key=key, how=how, label=label, label_cell=_ref(r, c),
                        sample=sample)
            (mp.slots if key else mp.unresolved).append(slot)
    _note_formulas_below(wb, mp)
    return mp


def _in_table(t: Table, sheet: str, r: int, c: int) -> bool:
    """这一格是不是表体（表头到最后一行、表里那几列与右边那一整块）里的。表头那一行右边多出来的格子（「提货方式：…」）不算。"""
    if t.sheet != sheet or not (t.header_row <= r <= t.last_row) or not (t.columns or t.headers):
        return False
    cols = set(t.columns) | set(t.headers)
    lo, hi = min(cols), max(cols)
    if t.block:
        hi = max(hi, t.block[2])
        if t.block[1] <= c <= t.block[2] and r < t.block[0]:
            return False
    return lo <= c <= hi


def _in_block(t: Table, sheet: str, r: int, c: int) -> bool:
    return bool(t.block) and t.sheet == sheet and t.block[1] <= c <= t.block[2] and t.block[0] <= r <= t.block[3]


def _note_formulas_below(wb, mp: Mapping) -> None:
    t = mp.table
    if t is None:
        return
    ws = wb[t.sheet]
    rows = sorted({cell.row for row in ws.iter_rows(min_row=t.last_row + 1) for cell in row
                   if isinstance(cell.value, str) and cell.value.startswith("=")})
    if rows:
        mp.warnings.append("表体下面这几行有公式，不会跟着表体挪：第 " + "、".join(str(r) for r in rows[:6]) + " 行")


# ---------------------------------------------------------------- 认不出的交给模型挑

def picture(wb, *, rows: int = 60) -> str:
    """整本表的样子（给模型看）：每一格一行「表名!A1=字」。"""
    lines = []
    for ws in wb.worksheets:
        for (r, c), text in sorted(_texts(ws).items()):
            if r > rows:
                break
            lines.append(f"{ws.title}!{_ref(r, c)}={text[:60]}")
    return "\n".join(lines[:900])


_PROMPT = """下面是一张空白单据（每一格一行「表名!格子=格子里的字」），和一张字段目录（键：名字）。
有几个标签程序认不出是哪个字段，请照整张表的样子判断每个标签后面那一格该填哪个字段：
- 只能从字段目录里挑键；哪个都不是、或者是印好的说明，就填空串 ""；
- 两边当事人都有的标签（地址、电话、开户行、账号…）看它挨着的是需方（甲方、定作方、客户）还是供方（乙方、承揽方、本厂），
  需方的填 customer_*，供方的填 company_*。
只输出一个 JSON：{"labels": [{"cell": "表名!格子", "key": "键"}]}

【字段目录】
%s

【要判的标签】
%s

【整张表】
%s
"""


def model_picks(picture_text: str, asked: list, *, cfg=None, should_stop=None) -> tuple:
    """问模型：`asked` 是 [(「表名!格子」, 标签)]。交回 ({「表名!格子」: 键}, 没成的原因)。只收字段目录里的键（铁律 1）。
    标记窗在后台线程上调它（只交字，不碰工作簿）。"""
    if not asked:
        return {}, ""
    from bll.formats.ai_convert import _ask_text

    lines = "\n".join(f"{where}：{label}" for where, label in asked)
    prompt = _PROMPT % ("\n".join(df.catalog_lines()), lines, picture_text)
    obj, err = _ask_text(prompt, cfg=cfg, progress=None, should_stop=should_stop)
    if not isinstance(obj, dict):
        return {}, err or "模型这次没有按格式回答。"
    keys = {f.key for f in (*df.FIELDS, *df.TOTALS)}
    wanted = {where for where, _label in asked}
    picked = {}
    for item in obj.get("labels") or []:
        if not isinstance(item, dict):
            continue
        cell = str(item.get("cell") or "").strip()
        key = str(item.get("key") or "").strip()
        if key in keys and cell in wanted:
            picked[cell] = key
    return picked, ""


def asked_of(mp: Mapping) -> list:
    return [(f"{s.sheet}!{s.label_cell}", s.label) for s in mp.unresolved]


def take_picks(mp: Mapping, picked: dict) -> None:
    """模型挑中的挪进 `slots`（`source="model"`）。"""
    rest = []
    for s in mp.unresolved:
        key = picked.get(f"{s.sheet}!{s.label_cell}")
        if key:
            s.key, s.source = key, "model"
            mp.slots.append(s)
        else:
            rest.append(s)
    mp.unresolved = rest


def ask_model(wb, mp: Mapping, *, cfg=None, should_stop=None) -> str:
    """把 `unresolved` 交给模型挑字段；挑中的挪进 `slots`。回没成的原因（成了是空串）。"""
    if not mp.unresolved:
        return ""
    picked, err = model_picks(picture(wb), asked_of(mp), cfg=cfg, should_stop=should_stop)
    if err:
        return err
    take_picks(mp, picked)
    return ""


# ---------------------------------------------------------------- 写出带占位的模板

def _merged(cell) -> bool:
    """合并区里不是左上角的那几格（写不进字）。"""
    return type(cell).__name__ == "MergedCell"


def _set_tail(cell, label: str, placeholder: str, *, keep_tail: bool = False) -> None:
    """标签那一格：留标签（与冒号、冒号后面的换行），后面那一截换成占位。`keep_tail`（「加工要求」那一整块）：
    样例要求后面印着的收款户头那几行照留（`_BLOCK_KEEP_RE`）。"""
    text = str(cell.value or "")
    m = _LABEL_RE.match(text)
    colon, gap, kept = "：", "", ""
    if m:
        after = text[len(m.group(1)):]
        colon = after.lstrip()[:1] if after.lstrip()[:1] in "：:" else "："
        rest = after.lstrip()[1:] if after.lstrip()[:1] in "：:" else after
        gap = "\n" if rest.startswith(("\n", "\r")) else ""
        if keep_tail:
            lines = rest.splitlines()
            at = next((i for i, line in enumerate(lines) if _BLOCK_KEEP_RE.match(line)), None)
            if at is not None:
                kept = "\n\n" + "\n".join(lines[at:]).rstrip()
    cell.value = (f"{label}{colon}{gap}{placeholder}{kept}" if placeholder else f"{label}{colon}{kept}")


def apply(wb, mp: Mapping):
    """照对照表把占位写进工作簿（就地改、也交回它）。原件上的样例值清掉，表体样例行收成一行。

    对一份已经带着占位的模板再标一遍也成立（标记窗打开一份现有的格式就是这么改的）。"""
    from bll.xlsx_rows import replace_rows, snapshot

    mp.cleared = []
    for s in mp.slots + mp.unresolved:
        ws = wb[s.sheet]
        r, c = parse_ref(s.cell)
        if not r:
            continue
        cell = ws.cell(row=r, column=c)
        if s.how == "paren":
            if not s.key:
                continue
            text = str(cell.value or "")
            m = re.search(re.escape(s.word) + r"\s*([（(])\s*√?\s*([)）])", text)
            if m:
                cell.value = text[:m.start(1)] + m.group(1) + "{{%s}}" % s.key + m.group(2) + text[m.end(2):]
            continue
        if s.how == "tick":
            if not s.key:
                continue
            text = str(cell.value or "")
            m = re.search("[%s]\\s*%s" % (_BOX_CHARS, re.escape(s.word)), text)
            if m:                           # 框换成占位；已经是占位的（打开现有的格式再标一遍）不动
                cell.value = text[:m.start()] + "{{%s}}" % s.key + text[m.start() + 1:]
            continue
        placeholder = "{{%s}}" % s.key if s.key else ""
        if _merged(cell):
            continue
        if not s.key:
            # 没对上字段的格子：原件上预印的数（「0.00」「0」）清掉，别当成这一单的数印出去（2026-09-14 那次教训）
            if s.how == "cell" and s.sample and re.fullmatch(r"[-+]?[\d,，.]+", s.sample):
                mp.cleared.append(f"{s.sheet}!{s.cell}")
                cell.value = None
            continue
        if s.how == "date":
            text = str(cell.value or "")
            m = _LABEL_RE.match(text)
            if m:
                rest = m.group(2)
                d = _DATE_SAMPLE_RE.match(rest)
                if d:
                    head = text[:len(text) - len(rest)]
                    cell.value = head + placeholder + rest[d.end():]
            continue
        if s.how == "tail":
            _set_tail(cell, s.label, placeholder, keep_tail=s.key == "requirements")
        else:
            if cell.value not in (None, "") and not _PH_RE.fullmatch(str(cell.value).strip()):
                mp.cleared.append(f"{s.sheet}!{s.cell}")
            cell.value = placeholder or None
    for t in sorted(mp.tables, key=lambda t: (t.sheet, -t.first_row)):
        ws = wb[t.sheet]
        prefix = df.SUM if t.kind == "sum" else df.ROW
        block = set(range(t.block[1], t.block[2] + 1)) if t.block else set()
        for c in range(1, (ws.max_column or 1) + 1):
            cell = ws.cell(row=t.first_row, column=c)
            if c in block or _merged(cell):
                continue
            role = t.columns.get(c)
            if role:
                cell.value = "{{%s%s}}" % (prefix, role)
            elif cell.value not in (None, "") and not str(cell.value).startswith("="):
                cell.value = None
        if t.group_row and t.kind == "row":
            first = True
            for c in range(1, (ws.max_column or 1) + 1):
                cell = ws.cell(row=t.group_row, column=c)
                if c in block or _merged(cell):
                    continue
                if first and (cell.value not in (None, "") or c == 1):
                    m = _LABEL_RE.match(str(cell.value or ""))
                    # 组头印着「产品名称：」的照留这几个字（同原有的合同、订单：「产品名称：6mm钢化…」）
                    lead = (m.group(1).strip() + str(cell.value)[len(m.group(1)):].lstrip()[:1]) if m else ""
                    cell.value = lead + "{{%sproduct}}" % df.GROUP
                    first = False
                elif cell.value not in (None, ""):
                    cell.value = None
        for c, key in t.totals.items():
            ws.cell(row=t.totals_row, column=c).value = "{{%s}}" % key
        n = t.last_row - t.first_row + 1
        if n > 1:
            mp.cleared.append(f"{t.sheet}!第 {t.first_row + 1}～{t.last_row} 行（表体样例）")
            replace_rows(ws, t.first_row, n, [snapshot(ws, t.first_row)])
            shift = n - 1
            t.last_row = t.first_row
            if t.totals_row:
                t.totals_row -= shift
            for s in mp.slots + mp.unresolved:
                if s.sheet == t.sheet:
                    for attr in ("cell", "label_cell"):
                        r, c = parse_ref(getattr(s, attr))
                        if r > t.first_row + shift:
                            setattr(s, attr, _ref(r - shift, c))
    return wb


# ---------------------------------------------------------------- 从一份带占位的模板读回对照表（打开现有的格式）

def read_marked(wb) -> Mapping:
    mp = Mapping(sheets=[ws.title for ws in wb.worksheets])
    for ws in wb.worksheets:
        row_t: dict = {}
        for row in ws.iter_rows():
            for cell in row:
                text = cell.value
                if not isinstance(text, str) or "{{" not in text:
                    continue
                keys = _PH_RE.findall(text)
                for key in keys:
                    for prefix, kind in ((df.ROW, "row"), (df.SUM, "sum")):
                        if key.startswith(prefix):
                            t = row_t.setdefault(kind, Table(sheet=ws.title, header_row=max(1, cell.row - 1),
                                                             first_row=cell.row, last_row=cell.row, kind=kind))
                            t.columns[cell.column] = key[len(prefix):]
                            head = ws.cell(row=t.header_row, column=cell.column).value
                            t.headers[cell.column] = str(head or "").strip()
                    if key.startswith(df.GROUP):
                        row_t.setdefault("_group", cell.row)
                    elif key.startswith(df.TOTAL):
                        row_t.setdefault("_totals", []).append((cell.row, cell.column, key))
                    elif df.field(key) is not None or not key.startswith((df.ROW, df.SUM)):
                        if key in df.tick_keys() and not _PH_RE.fullmatch(text.strip()):
                            after = text.split("{{%s}}" % key, 1)[1] if "{{%s}}" % key in text else ""
                            word = (re.split(r"[\s{]", after.strip(), maxsplit=1) or [""])[0][:6]
                            mp.slots.append(Slot(sheet=ws.title, cell=_ref(cell.row, cell.column), key=key,
                                                 how="tick", label=word, word=word, source="person"))
                            continue
                        whole = _PH_RE.fullmatch(text.strip())
                        if whole:
                            left = ws.cell(row=cell.row, column=max(1, cell.column - 1)).value
                            label = _LABEL_RE.match(str(left or "")).group(1) if _LABEL_RE.match(str(left or "")) else ""
                            mp.slots.append(Slot(sheet=ws.title, cell=_ref(cell.row, cell.column), key=key, how="cell",
                                                 label=label, label_cell=_ref(cell.row, max(1, cell.column - 1)),
                                                 source="person"))
                        else:
                            label = text.split("{{", 1)[0].rstrip("：: ")
                            mp.slots.append(Slot(sheet=ws.title, cell=_ref(cell.row, cell.column), key=key, how="tail",
                                                 label=label, label_cell=_ref(cell.row, cell.column), source="person"))
        for kind in ("row", "sum"):
            t = row_t.get(kind)
            if t is None:
                continue
            if kind == "row" and row_t.get("_group") == t.first_row - 1:
                t.group_row = t.first_row - 1
                t.header_row = max(1, t.group_row - 1)
            below = sorted(r for r, _c, _k in (row_t.get("_totals") or []) if r > t.first_row)
            if below and kind == "row":
                # 表体下面第一行带合计的是「合计」那一行；别的行里的合计（「合计金额：」那一格）当表头的格子
                t.totals_row = below[0]
            for r, c, key in row_t.get("_totals") or []:
                if r == t.totals_row and kind == "row":
                    t.totals[c] = key
                elif kind == "row":
                    mp.slots.append(Slot(sheet=ws.title, cell=_ref(r, c), key=key, how="cell", source="person"))
            mp.tables.append(t)
    return mp


# ---------------------------------------------------------------- 核

def problems(mp: Mapping, base: str) -> list:
    """存之前的确定性检查。空列表 = 能存。"""
    bad = []
    keys = {f.key for f in (*df.FIELDS, *df.TOTALS)}
    if base and mp.table is None:
        bad.append(NO_TABLE)
    t = mp.table
    if t is not None:
        roles = set(t.columns.values())
        if len(roles) < 2:
            bad.append("表体至少要认出两列。")
        if base in ("contract", "order", "statement", "outsource", "quote") and "qty" not in roles and "area" not in roles:
            bad.append("表体里没有数量也没有面积那一列。")
    for s in mp.slots:
        if s.key and s.key not in keys:
            bad.append(f"「{s.label or s.cell}」对的字段认不得。")
    if not any(s.key for s in mp.slots) and t is None:
        bad.append("一格要填的都没有。")
    return bad


# ---------------------------------------------------------------- 试填一份用的样例数据

def sample_data() -> dict:
    """标记窗「试填一份」用的一份样例数据（只摆在试填出来的那张表上，不存）。"""
    items = [
        {"product_config": "6mm钢化+12A+6mm钢化", "glass_no": "C1", "height_mm": 1500, "width_mm": 1000,
         "qty": 2, "area_m2": 3.0, "unit_price": 200, "amount": 600.0, "_ref": "s1"},
        {"product_config": "6mm钢化+12A+6mm钢化", "glass_no": "C2", "height_mm": 1200, "width_mm": 800,
         "qty": 1, "area_m2": 0.96, "unit_price": 200, "amount": 192.0, "_ref": "s2"},
        {"product_config": "8mm钢化", "glass_no": "D1", "height_mm": 2000, "width_mm": 1000,
         "qty": 1, "area_m2": 2.0, "unit_price": 150, "amount": 300.0, "_ref": "s3"},
    ]
    return {"customer": "样例客户", "contract_no": "样例单号", "project_name": "样例项目", "items": items,
            "total_qty": 4, "total_area": 5.96, "total_amount": 1092.0, "order_date": "2026-12-01",
            "delivery_date": "2026-12-15"}
