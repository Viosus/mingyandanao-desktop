"""照原件表头摆正逐片的高和宽（2026-10-24）。

起因：转合同「跑两遍比一比」第二遍换 kimi-k3 真跑（比对组电动门、组4），宽高填反是两遍不一样里最大的一类，
而原件上明明有表头：电动门那份玻璃加工单写「长（L）」「宽（w）」（员工的合同把长写成高；用户 2026-10-24：「长是指高」），
组4 那份玻璃幕墙表写「成品宽度(mm)」「成品高度(mm)」——两个模型在组4 上一起写反了，跑两遍拦不住。
表头写明了哪一列是高、哪一列是宽，这一格就不该由模型定（铁律 1）：程序按编号找到原件上那一行，看两个数各在哪一列，
写反了就对调。只在认得准的时候动：

- 表头：前几行里恰好一列写着高（`height_words` / `height_letters`）、恰好一列写着宽，同一行；一格里高宽都写着的
  （「规格（W×H）」）不算，带数字的格不算表头；
- 编号：这一片的编号在那一行的某一格里逐字对得上（不分大小写、去空白）；纯数字的编号不认（会撞上序号、数量）；
  同一个编号写了几行时，第 N 片对第 N 行；
- 两个数：高那一列里有这一片的高、宽那一列里有这一片的宽就是对的；正好反过来就对调；两样都说得通（高宽一样）、
  两样都说不通（尺寸照图纸改过、表上没有）都不动。几张表说法不一致也不动。

**一格表头里高宽都写着、中间隔着乘号的也认**（2026-11-24，`_combo` / `orient_by_combo`）：订单组1 的下单表是截图，抄出来是
「序号 | 楼层编号 | 宽(弧长)*高 | 数量 | …」「1 | 一层客厅南 | 2957*2655 | 1 | …」——表头明说了先宽后高，10 遍里仍有 1 遍模型填反。
这种表头说的是那一格里两个数的先后：按编号找到那一行、那一格的头两个数照表头的先后认，写反了对调。截图抄出来的「|」表
（不在 `content.grids` 里）只认这一种表头——分两列写高、宽的抄出来的表不认（组4 那份改之前的订货明细扫描件就是那样，
和客户表头说的相反，认了反倒把摆正的四片矩形搅成「几张表说法不一致」）；程序读出来的表已经认准的那几行不再动。

「长」算高：玻璃的表上「长」总是和「宽」配着写，宽是横的那一边，长就是另一边。
对调不动面积和金额（宽乘高不变）。认准了的那几行（对调的与本来就对的）交回去，复查那一步改不回它们的高宽。
参数在 `formats.yaml` 的 `size_orient` 段，代码层同缺省（升级机器读不到新增段那个坑）。
"""

from __future__ import annotations

import re
import unicodedata

DEFAULTS = {
    "enabled": True,
    "height_words": ["高", "长"],
    "height_letters": ["H", "L"],
    "width_words": ["宽"],
    "width_letters": ["W"],
    # 表头最多在前几行里找
    "header_rows": 8,
}

_NUM = re.compile(r"\d+(?:\.\d+)?")
_LETTER = re.compile(r"(?<![A-Za-z])([A-Za-z])(?![A-Za-z])")


def settings(cfg: dict | None = None) -> dict:
    """`formats.yaml` 的 `size_orient` 段逐项覆盖缺省（铁律 4）。"""
    if cfg is None or "size_orient" not in (cfg or {}):
        try:
            from bll.config import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    got = (cfg or {}).get("size_orient") if isinstance(cfg, dict) else None
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if isinstance(got, dict):
        for key, value in got.items():
            if key in out and value is not None:
                out[key] = value
    return out


def _text(cell) -> str:
    return unicodedata.normalize("NFKC", str(cell if cell is not None else "")).strip()


def _label(cell, conf: dict) -> str:
    """一格表头说的是高（"h"）、宽（"w"），还是都不是 / 两样都写着（""）。"""
    text = _text(cell)
    if not text or len(text) > 12 or re.search(r"\d", text):
        return ""
    letters = {m.upper() for m in _LETTER.findall(text)}

    def says(words, marks) -> bool:
        return (any(str(w) and str(w) in text for w in words or ())
                or any(str(m).upper() in letters for m in marks or ()))

    high = says(conf.get("height_words"), conf.get("height_letters"))
    wide = says(conf.get("width_words"), conf.get("width_letters"))
    if high == wide:
        return ""
    return "h" if high else "w"


_COMBO_SEP = re.compile(r"[*×xX]")


def _combo(cell, conf: dict) -> str:
    """一格表头里高、宽都写着、中间隔着乘号（「宽(弧长)*高」「规格（W×H）」「高*宽」）：回 "hw"（先高后宽）/ "wh"；不是回空。
    先看括号外面的字（「宽(弧长)*高」里的「长」是说明，不是高），括号外面认不出再看括号里的（「规格（W×H）」）。"""
    whole = _text(cell)
    if not whole or len(whole) > 16 or re.search(r"\d", whole):
        return ""
    for text in [re.sub(r"\([^()]*\)", "", whole)] + re.findall(r"\(([^()]*)\)", whole):
        got = _combo_of(text, conf)
        if got:
            return got
    return ""


def _combo_of(text: str, conf: dict) -> str:
    if not text or not _COMBO_SEP.search(text):
        return ""

    def first(words, marks) -> int:
        spots = [text.find(str(w)) for w in words or () if str(w) and str(w) in text]
        spots += [m.start(1) for m in _LETTER.finditer(text)
                  if m.group(1).upper() in {str(x).upper() for x in marks or ()}]
        return min(spots) if spots else -1

    h = first(conf.get("height_words"), conf.get("height_letters"))
    w = first(conf.get("width_words"), conf.get("width_letters"))
    if h < 0 or w < 0 or h == w:
        return ""
    lo, hi = min(h, w), max(h, w)
    if not _COMBO_SEP.search(text[lo:hi + 1]):
        return ""                                   # 乘号不在两个词中间（「高宽(mm)」不算）
    return "hw" if h < w else "wh"


def _combo_header(grid, conf: dict):
    """回 (表头那一行, 那一格在第几列, "hw" / "wh")；整张表恰好一格这样的表头才认。"""
    try:
        limit = max(1, int(conf.get("header_rows") or 8))
    except (TypeError, ValueError):
        limit = 8
    for r, row in enumerate(list(grid or [])[:limit]):
        if not isinstance(row, (list, tuple)):
            continue
        hits = [(c, _combo(v, conf)) for c, v in enumerate(row)]
        hits = [(c, o) for c, o in hits if o]
        if len(hits) == 1:
            return r, hits[0][0], hits[0][1]
    return None


def _combo_verdicts(items: list, grid, conf: dict) -> dict:
    """一格里写两个数的表（`_combo_header`）对每一片怎么说：{第几片: "keep" / "flip"}，说不准的不写。"""
    head = _combo_header(grid, conf)
    if head is None:
        return {}
    r0, col, order = head
    rows: dict[str, list] = {}
    for row in list(grid)[r0 + 1:]:
        if not isinstance(row, (list, tuple)) or col >= len(row):
            continue
        seen_here = set()
        for c, cell in enumerate(row):
            if c == col:
                continue
            key = _norm_no(cell)
            if key and key not in seen_here:
                seen_here.add(key)
                rows.setdefault(key, []).append(row)
    out: dict[int, str] = {}
    taken: dict[str, int] = {}
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        no = _norm_no(item.get("glass_no"))
        if not no or no.replace(".", "").isdigit():
            continue
        k = taken.get(no, 0)
        taken[no] = k + 1
        got = rows.get(no) or []
        if k >= len(got):
            continue
        pair = _nums(got[k][col])[:2]
        h, w = _number(item.get("height_mm")), _number(item.get("width_mm"))
        if len(pair) != 2 or h is None or w is None:
            continue
        said_h, said_w = (pair[0], pair[1]) if order == "hw" else (pair[1], pair[0])
        straight = _near(float(h), [said_h]) and _near(float(w), [said_w])
        flipped = _near(float(h), [said_w]) and _near(float(w), [said_h])
        if straight != flipped:
            out[idx] = "keep" if straight else "flip"
    return out


#: 抄出来的表中间夹着几行不带竖线的字（「产品名称：…」「送货地址：」这种分组行）还算同一张表；隔得更远、或者换了一份文件 / 一页就另算
_TEXT_GRID_GAP = 3
_TEXT_PART_RE = re.compile(r"^\s*【第\s*\d+\s*[份页]")


def text_grids(text: str) -> list[list[list[str]]]:
    """抄出来的字里一行行「a | b | c」拼成的表（中间夹着 `_TEXT_GRID_GAP` 行以内别的字的算同一张）。"""
    grids: list[list[list[str]]] = []
    cur: list[list[str]] = []
    gap = 0
    for line in str(text or "").splitlines():
        if line.count("|") >= 2:
            cur.append([c.strip() for c in line.split("|")])
            gap = 0
            continue
        gap += 1
        if cur and (gap > _TEXT_GRID_GAP or _TEXT_PART_RE.match(line)):
            grids.append(cur)
            cur = []
    if cur:
        grids.append(cur)
    return grids


def _header(grid, conf: dict):
    """回 (表头那一行, 高那一列, 宽那一列)；认不准回 None。"""
    try:
        limit = max(1, int(conf.get("header_rows") or 8))
    except (TypeError, ValueError):
        limit = 8
    for r, row in enumerate(list(grid or [])[:limit]):
        if not isinstance(row, (list, tuple)):
            continue
        marks = [_label(v, conf) for v in row]
        highs = [c for c, m in enumerate(marks) if m == "h"]
        wides = [c for c, m in enumerate(marks) if m == "w"]
        if len(highs) == 1 and len(wides) == 1:
            return r, highs[0], wides[0]
    return None


def _norm_no(value) -> str:
    from bll.dwg.features import norm_no

    text = _text(value)
    return norm_no(text.split("/")[0].split("\n")[0]) if text else ""


def _number(value):
    from bll.numfmt import parse_num

    return parse_num(value)


def _nums(cell) -> list[float]:
    return [float(n) for n in _NUM.findall(_text(cell).replace(",", ""))]


def _near(a: float, values) -> bool:
    return any(abs(a - v) < 0.5 for v in values)


def _verdicts(items: list, grid, conf: dict) -> dict:
    """这一张表对每一片怎么说：{第几片: "keep" / "flip"}，说不准的不写。"""
    head = _header(grid, conf)
    if head is None:
        return {}
    r0, hc, wc = head
    rows: dict[str, list] = {}
    for row in list(grid)[r0 + 1:]:
        if not isinstance(row, (list, tuple)):
            continue
        seen_here = set()
        for c, cell in enumerate(row):
            if c in (hc, wc):
                continue
            key = _norm_no(cell)
            if key and key not in seen_here:
                seen_here.add(key)
                rows.setdefault(key, []).append(row)
    out: dict[int, str] = {}
    taken: dict[str, int] = {}
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        no = _norm_no(item.get("glass_no"))
        if not no or no.replace(".", "").isdigit():
            continue
        k = taken.get(no, 0)
        taken[no] = k + 1
        got = rows.get(no) or []
        if k >= len(got):
            continue
        row = got[k]
        h, w = _number(item.get("height_mm")), _number(item.get("width_mm"))
        if h is None or w is None:
            continue
        highs = _nums(row[hc]) if hc < len(row) else []
        wides = _nums(row[wc]) if wc < len(row) else []
        straight = _near(float(h), highs) and _near(float(w), wides)
        flipped = _near(float(h), wides) and _near(float(w), highs)
        if straight != flipped:
            out[idx] = "keep" if straight else "flip"
    return out


def orient(obj: dict, grids, cfg: dict | None = None, *, text: str = "") -> set[int]:
    """照原件表头摆正 `obj["items"]` 里的高宽（就地改）。回认准了的那几行的行号（对调的与本来就对的）。
    `text`：交给模型的那份原文——里面抄出来的「|」表只认「一格里高宽都写着」那种表头，而且只管程序读出来的表没认准的行。"""
    conf = settings(cfg)
    items = obj.get("items") if isinstance(obj, dict) else None
    if conf.get("enabled") is False or not isinstance(items, list) or not (grids or text):
        return set()
    said: dict[int, set] = {}
    for entry in grids or ():
        grid = entry[1] if isinstance(entry, (list, tuple)) and len(entry) >= 2 else entry
        for idx, verdict in _verdicts(items, grid, conf).items():
            said.setdefault(idx, set()).add(verdict)
        for idx, verdict in _combo_verdicts(items, grid, conf).items():
            said.setdefault(idx, set()).add(verdict)
    from_text: dict[int, set] = {}
    for grid in text_grids(text):
        for idx, verdict in _combo_verdicts(items, grid, conf).items():
            if idx not in said:
                from_text.setdefault(idx, set()).add(verdict)
    said.update(from_text)
    sure: set[int] = set()
    for idx, verdicts in said.items():
        if len(verdicts) != 1:
            continue
        sure.add(idx)
        if verdicts == {"flip"}:
            row = items[idx]
            row["height_mm"], row["width_mm"] = row.get("width_mm"), row.get("height_mm")
    return sure


def guard(rows) -> set[str]:
    """认准了的那几行：复查那一步改不回的格（同 `twice.Result.protected` 的写法）。"""
    out: set[str] = set()
    for idx in rows or ():
        out.update({f"items[{idx}].height_mm", f"items[{idx}].width_mm"})
    return out
