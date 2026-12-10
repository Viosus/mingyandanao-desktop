# -*- coding: utf-8 -*-
"""填表的模型漏了原件上的逐片行：程序照原件补回；抄字把红字抄成「划掉」的，两遍对一对（2026-11-03）。

接粘附框那一笔（`frame_text`）真跑出来的另一件事，用户：「你接着修」。井字峪S8 那一单的料单截图 8 行（S8-19-B01～B10），
填表的 qwen3.8-max / kimi-k3 三次交回 7 行、7 行、5 行，**B02 每一次都缺**，玻璃少 11 片、副框米数跟着少（153 → 115 / 108）。
查实：B02 那一行在截图上是**红字**，一道线都没有；看图抄字时却抄成「1727（划掉）|4263（划掉）|80.98（划掉）|11（划掉）」
（2026-10-16 起抄字要把手写记号照抄，`ai_convert.HANDWRITTEN_MARKS`），填表的模型照着把「划掉」的那一行整行去掉。
「跑两遍比一比」拦不住：图纸混在里面时两遍填的是同一份抄出来的字；只在一遍里有的行照旧只记回执。

三道，后两道是确定性的：
1. 抄字提示词说明白（`ai_convert.HANDWRITTEN_MARKS`）：字是红的、蓝的照常抄，不是记号；只有一道线穿过字才是划掉。
2. **两遍抄字对一对「划掉」**（`reconcile_marks`）：一遍说某一行划掉了、另一遍同一行一个「划掉」都没有，这一行的「划掉」不算
   （去掉那几个括号，数照留）。只对「划掉」这一种：它是唯一会让整行消失的记号；三角、圆圈、「改过」照旧（组4 的分组靠它们）。
   只抄了一遍的没得对，照原样。
3. **填完对着原件的表补行**（`restore_rows`）：原件里抄成「|」隔开的表、程序读出来的表（Excel、文字版 PDF），表头认得出编号、高、宽、
   数量（`piece_table._map_header_cell` 同一份认法）的，**编号在交回的逐片里一行都没有**的那几行照原件补回——编号、高、宽、数量，
   配置与单价（表里有那一列才取，没有就照表里紧挨着它、已经填进来的那一行），面积金额留给程序算。
   **不补的，说一句**：原件这一行抄着划掉（两遍都这么抄，或者只抄了一遍）；原文别处（聊天、临时信息）说这个编号不做了 / 取消了
   （「不做了」的说法与 `cancelled_pieces.cancel_said` 同一份：「不做均质」那种说的是工序，不算）。
   **客户说不做的那几块**（2026-11-24 比对组3，`cancelled_pieces`）：调用方先认出是哪几块（`skip`），同编号下这几种尺寸不补，
   别的尺寸照补——原先只按编号补，模型把 FX-40 两种尺寸一起丢了，客户说不做的 926×3332 ×2 跟着 439 那两块一起补了回来。
   **整个不查的**：交回的编号与表上的编号对上不到一半（模型取的是另一列编号，比不出哪几行缺）；几份委外单分开出单据（`scope`，
   共用的截图里有别的委外单的行）；整份扫描 PDF 直发（没有原文）。交回的逐片里有这个编号的不动（尺寸、数量改过的是照聊天改的）。
"""
from __future__ import annotations

import copy
import re
import unicodedata

from bll.formats.glass_no_marks import base_of as _no_base

#: 抄字时写的「划掉」那一类记号（「1727（划掉）」「（这一行被划掉）」「（已删）」）
DELETE_MARK_RE = re.compile(r"[（(][^（）()]{0,12}(?:划掉|划去|划线|删掉|删除|已删|涂掉|作废)[^（）()]{0,12}[)）]")
#: 表格里的合计 / 小计行
_TOTAL_RE = re.compile(r"合计|小计|总计|共计")
_PIPE_RE = re.compile(r"[|｜]")
_PAREN_RE = re.compile(r"[（(][^（）()]*[)）]")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 表头最多在前几行里找（同 `piece_table._SCAN_ROWS`）
_HEADER_ROWS = 12
#: 交回的编号至少要对上表上这么大一部分，才比得出哪几行缺
_MIN_OVERLAP = 0.5


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text if text is not None else ""))


def _compact(text) -> str:
    return re.sub(r"\s+", "", _nfkc(text))


def norm_no(no) -> str:
    """比编号用的写法：「S8-19-B01/粘附框」「S8-19-B01；粘附框」「S8-19-B01\\nR1500」→「S8-19-B01」，去空白、大写。
    编号后面的记号只认 `glass_no_marks` 那张名单（2026-12-07 起记号用「/」，编号本身带的斜杠不拆）。"""
    base = _no_base(_nfkc(no))
    return _PAREN_RE.sub("", re.sub(r"\s+", "", base)).upper()


# ── 两遍抄字对一对「划掉」 ─────────────────────────────────────────────────

def _line_key(line: str) -> str:
    """比两遍抄的是不是同一行：去掉所有括号里的东西与空白。"""
    return _PAREN_RE.sub("", _compact(line))


def _first_cell(line: str) -> str:
    if len(_PIPE_RE.findall(line)) < 2:
        return ""
    cell = norm_no(_PIPE_RE.split(line)[0])
    return cell if re.search(r"\d", cell) and re.search(r"[0-9A-Z]", cell) else ""


def _drop_lonely_marks(lines: list[str], others: list[str]) -> int:
    by_key: dict[str, list[str]] = {}
    by_first: dict[str, list[str]] = {}
    for ln in others:
        by_key.setdefault(_line_key(ln), []).append(ln)
        first = _first_cell(ln)
        if first:
            by_first.setdefault(first, []).append(ln)
    changed = 0
    for i, ln in enumerate(lines):
        if not DELETE_MARK_RE.search(ln):
            continue
        twins = by_key.get(_line_key(ln)) or by_first.get(_first_cell(ln)) or []
        if len(twins) == 1 and not DELETE_MARK_RE.search(twins[0]):
            lines[i] = DELETE_MARK_RE.sub("", ln)
            changed += 1
    return changed


def reconcile_marks(text_a: str, text_b: str) -> tuple[str, str, int]:
    """两遍抄出来的字里，只有一遍说「划掉」的那几行把「划掉」去掉。回 (第一遍, 第二遍, 去掉了几行的)。"""
    a, b = str(text_a or "").split("\n"), str(text_b or "").split("\n")
    a0, b0 = list(a), list(b)
    n = _drop_lonely_marks(a, b0) + _drop_lonely_marks(b, a0)
    return "\n".join(a), "\n".join(b), n


def reconcile_contents(first, other):
    """`ai_form._transcribe_both` 那两份抄出来的内容对一对（回新的两份，原来的不动）；另一份没有就原样回。"""
    if first is None or other is None:
        return first, other
    a, b, n = reconcile_marks(getattr(first, "text", ""), getattr(other, "text", ""))
    if not n:
        return first, other
    first2, other2 = copy.copy(first), copy.copy(other)
    first2.text, other2.text = a, b
    return first2, other2


# ── 对着原件的表补行 ───────────────────────────────────────────────────────

def _text_tables(lines: list[str]) -> list[list[list[str]]]:
    """正文里一段段「|」隔开的行 → 一张张表。"""
    tables, cur = [], []
    for ln in lines:
        s = str(ln or "").strip()
        if len(_PIPE_RE.findall(s)) >= 2:
            cur.append([c.strip() for c in _PIPE_RE.split(s)])
        elif cur:
            tables.append(cur)
            cur = []
    if cur:
        tables.append(cur)
    return tables


def _header(rows: list[list]) -> tuple[int, int, dict] | None:
    """(表头那一行, 编号那一列, 列位)；要认得出编号、高、宽、数量。"""
    from bll.parsers.piece_table import POSITION_HEADERS, _map_header_cell

    for r, row in enumerate(rows[:_HEADER_ROWS]):
        texts = [_compact(c) for c in row]
        if not any(t.endswith("编号") or t in POSITION_HEADERS or t == "标识" for t in texts if t):
            continue
        cols: dict[str, int] = {}
        for c, t in enumerate(texts):
            if t:
                _map_header_cell(t, cols, c)
        no_col = cols.get("mark", cols.get("glass_no", cols.get("glass_no_alt")))
        if no_col is None or not {"height_mm", "width_mm", "qty"} <= set(cols):
            continue
        return r, no_col, cols
    return None


def _first_num(cell) -> float | None:
    m = _NUM_RE.search(_nfkc(cell).replace(",", ""))
    return float(m.group(0)) if m else None


def _cell(row: list, col) -> str:
    return str(row[col]).strip() if col is not None and col < len(row) else ""


def _source_rows(rows: list[list]) -> tuple[list[dict], set[str]]:
    """一张表里的逐片行：[{no, raw_no, h, w, q, config, price, cells}]，外加表上所有编号（比对上多少用）。"""
    head = _header(rows)
    if head is None:
        return [], set()
    r0, no_col, cols = head
    out, nos = [], set()
    for row in rows[r0 + 1:]:
        raw_no = DELETE_MARK_RE.sub("", _cell(row, no_col))
        if not raw_no or _TOTAL_RE.search("".join(str(c) for c in row[:2])):
            continue
        no = norm_no(raw_no)
        if not (re.search(r"\d", no) and re.search(r"[0-9A-Z]", no)):
            continue
        nos.add(no)
        h, w, q = (_first_num(_cell(row, cols.get(k))) for k in ("height_mm", "width_mm", "qty"))
        if h is None or w is None or q is None or q <= 0:
            continue
        out.append({"no": no, "raw_no": raw_no.strip(), "h": h, "w": w, "q": q,
                    "config": DELETE_MARK_RE.sub("", _cell(row, cols.get("config"))).strip(),
                    "price": _first_num(_cell(row, cols.get("unit_price"))) if "unit_price" in cols else None,
                    "cells": [str(c) for c in row]})
    return out, nos


def _num_or_none(value):
    from bll.numfmt import parse_num

    return parse_num(value)


def restore_rows(obj: dict, content, skip=None) -> list[str]:
    """填表交回的 `obj["items"]` 里缺的原件逐片行照原件补回（就地改，文件头第 3 道）。回要说的那几句。
    `skip`：客户说不做的那几块（`cancelled_pieces.Cancel`），对得上的不补、也不另说（认出来的那一步已经说过）。"""
    from bll.formats.cancelled_pieces import cancel_said, matches
    from bll.formats.frame_text import plain_grids, plain_text_lines

    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not items:
        return []
    text_lines = plain_text_lines(content)
    tables = _text_tables(text_lines) + plain_grids(content)
    have = [norm_no(it.get("glass_no")) if isinstance(it, dict) else "" for it in items]
    have_set = {n for n in have if n}
    best: tuple[float, list[dict]] | None = None
    for rows in tables:
        src, nos = _source_rows(rows)
        if not src or not nos:
            continue
        overlap = len(nos & have_set) / len(nos)
        if best is None or overlap > best[0] or (overlap == best[0] and len(src) > len(best[1])):
            best = (overlap, src)
    if best is None or best[0] < _MIN_OVERLAP:
        return []
    src = best[1]
    missing = [r for r in src if r["no"] not in have_set and not matches(skip, r["raw_no"], r["h"], r["w"])]
    if not missing:
        return []
    prose = [_compact(ln) for ln in text_lines if len(_PIPE_RE.findall(ln)) < 2]
    restored, crossed, cancelled = [], [], []
    for row in missing:
        if any(DELETE_MARK_RE.search(c) for c in row["cells"]):
            crossed.append(row)
            continue
        if any(row["no"] in ln.upper() and cancel_said(ln) for ln in prose):
            cancelled.append(row)
            continue
        restored.append(row)
    said: list[str] = []
    order = [r["no"] for r in src]
    for row in restored:
        item = _restored_item(row, src, items, have)
        at = _insert_at(row["no"], order, have)
        items.insert(at, item)
        have.insert(at, row["no"])
    if restored:
        said.append(f"照原件补上了 {len(restored)} 行逐片：{'、'.join(dict.fromkeys(r['raw_no'] for r in restored))}。")
    if crossed:
        said.append(f"{'、'.join(dict.fromkeys(r['raw_no'] for r in crossed))} 原件上那一行是划掉的，没列。")
    if cancelled:
        said.append(f"{'、'.join(dict.fromkeys(r['raw_no'] for r in cancelled))} 原文里说不做了，没列。")
    return said


def _restored_item(row: dict, src: list[dict], items: list, have: list[str]) -> dict:
    """照原件那一行做一片。配置：表里紧挨着它、配置一样（表上没有配置那一列就不比）、已经填进来的那一行写成什么就写什么
    （填表时配置可能已经改写过，照原件抄会另成一组）；单价：表上有就取，没有就照同一种配置那几行都一样的单价。"""
    k = src.index(row)
    for r in list(reversed(src[:k])) + src[k + 1:]:
        if r["no"] in have and r["config"] == row["config"]:
            near = items[have.index(r["no"])]
            config = str(near.get("product_config") or "") if isinstance(near, dict) else ""
            break
    else:
        config = ""
    config = config or row["config"]
    price = row["price"]
    if price is None and config:
        prices = {_num_or_none(it.get("unit_price")) for it in items
                  if isinstance(it, dict) and str(it.get("product_config") or "") == config}
        prices.discard(None)
        price = prices.pop() if len(prices) == 1 else None
    # 那一行别的格子里写着的记号（异形、孔、门夹、飞边、副框）照规矩接在编号后面「/异形/2孔」（2026-12-07，`glass_no_marks`）
    from bll.formats.glass_no_marks import marks_from_text, tidy

    marks = marks_from_text(" ".join(row["cells"]))
    frame = "粘附框" in marks
    no = tidy(row["raw_no"], add=[m for m in marks if m != "粘附框"], frame=frame)
    return {"product_config": config, "glass_no": no,
            "height_mm": row["h"], "width_mm": row["w"], "qty": row["q"],
            "area_m2": None, "unit_price": price, "amount": None}


def _insert_at(no: str, order: list[str], have: list[str]) -> int:
    """补回的那一行插在表上它前面那一行后面（没有就插在它后面那一行前面，都没有就放最后）。"""
    k = order.index(no)
    for prev in reversed(order[:k]):
        if prev in have:
            return len(have) - have[::-1].index(prev)
    for nxt in order[k + 1:]:
        if nxt in have:
            return have.index(nxt)
    return len(have)
