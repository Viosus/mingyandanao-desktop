"""两版报价比：哪一格变了、原值、新值、差多少（版本差异表，借 magic-made 那张「对比项 · 上一版 · 本版 · 差异」，
但数是程序逐格比出来的，不是模型写的）。

比的是：总报价、每一行小计、每个参数 / 输入叶子；某一行这一版没有了 / 新加的也列出来。

纯标准库。
"""

from __future__ import annotations

from .model import Ledger
from .num import text


def _row(name: str, old, new, unit: str, places) -> dict:
    delta = None
    if old is not None and new is not None:
        delta = new - old
    return {
        "name": name, "unit": unit,
        "old": None if old is None else str(old), "new": None if new is None else str(new),
        "old_text": text(old, places, group=True) if old is not None else "未提供",
        "new_text": text(new, places, group=True) if new is not None else "未提供",
        "delta": None if delta is None else str(delta),
        "delta_text": "" if delta is None else (("+" if delta > 0 else "") + text(delta, places, group=True)),
    }


def diff_ledgers(old: Ledger, new: Ledger) -> list[dict]:
    """返回变化的那几格（没变的不列）。顺序：总报价 → 各行小计 → 参数与输入。"""
    out: list[dict] = []
    ot, nt = old.total, new.total
    if ot != nt:
        out.append(dict(_row("总报价", ot, nt, "元", 2), key="total", what="total"))

    old_items, new_items = set(old.items), set(new.items)
    for k in new.items:
        n = new.nodes[k]
        if k not in old_items:
            out.append(dict(_row(n.name, None, n.display(), n.unit, n.places), key=k, what="item_added"))
            continue
        o = old.nodes[k]
        if o.display() != n.display():
            out.append(dict(_row(n.name, o.display(), n.display(), n.unit, n.places), key=k, what="item"))
    for k in old.items:
        if k not in new_items:
            o = old.nodes[k]
            out.append(dict(_row(o.name, o.display(), None, o.unit, o.places), key=k, what="item_removed"))

    for k, n in new.nodes.items():
        if n.kind not in ("param", "input"):
            continue
        o = old.nodes.get(k)
        if o is None:
            continue
        if o.value != n.value:
            parent = k.rsplit(":", 1)[0] if k.startswith("item:") else ""
            label = n.name
            if parent and parent in new.nodes:
                label = f"{new.nodes[parent].name.replace(' 小计', '')} {n.name}"
            out.append(dict(_row(label, o.value, n.value, n.unit, n.places), key=k, what=n.kind))
    return out
