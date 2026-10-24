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


def orient(obj: dict, grids, cfg: dict | None = None) -> set[int]:
    """照原件表头摆正 `obj["items"]` 里的高宽（就地改）。回认准了的那几行的行号（对调的与本来就对的）。"""
    conf = settings(cfg)
    items = obj.get("items") if isinstance(obj, dict) else None
    if conf.get("enabled") is False or not isinstance(items, list) or not grids:
        return set()
    said: dict[int, set] = {}
    for entry in grids or ():
        grid = entry[1] if isinstance(entry, (list, tuple)) and len(entry) >= 2 else entry
        for idx, verdict in _verdicts(items, grid, conf).items():
            said.setdefault(idx, set()).add(verdict)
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
