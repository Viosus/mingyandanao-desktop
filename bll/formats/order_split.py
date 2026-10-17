"""几份委外单一起转：一份委外单出一份单据（2026-10-16 用户拍板）。

由来：比对组组2 两份委外加工单（W2610-0072 皇派、W2610-0073 派雅）一起放进整理页，员工开了两份合同
（20261014051-2、20261014051-3），而明言大脑把两份并成了一份。用户：「一次放几份委外单就出几份合同，
交期照各自委外单上的」。

口径（别改松）：
- **只认「委外单号」**：表上有一格写着「委外单号」、右边那一格有值的表格才算一份委外单。别的单据（料单、合同、
  订单、图纸、聊天截图）一律不拆——一份下单资料配几张图纸，本来就是一份合同。
- **两份以上、委外单号各不相同才拆**；一份或同一个号的几份（同一张单的两个副本）照旧并成一份。
- **不是委外单的那几份每一份单据都带上**（扫描件、图纸、聊天截图多半是这几张委外单共用的说明）。
  逐片明细由程序从各自那张委外单里读（`sheet_facts`），带上的扫描件不会让玻璃多出一份。
- 读不出的表当不是委外单（不拆），绝不抛。

纯 bll、零 Qt、不碰库。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

#: 往下看几行找「委外单号」（委外单上它在第二行）
_SCAN_ROWS = 12


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def outsourcing_no(path: str | Path) -> str:
    """这份文件是委外单的话交回委外单号，不是（或读不出）交回 ""。"""
    p = Path(str(path))
    try:
        from bll.check.table_read import read_grids
        from bll.formats.sniff import sheet_format

        fmt = sheet_format(p)
        if not fmt:
            return ""
        grids = read_grids(p, max_rows=_SCAN_ROWS, fmt=fmt)
    except Exception as exc:  # noqa: BLE001 - 读不出就当不是委外单，照旧并成一份
        print(f"[order_split] 读不出 {p.name}: {exc!r}", file=sys.stderr, flush=True)
        return ""
    for _name, grid, _rows, _cols in grids:
        for row in grid[:_SCAN_ROWS]:
            for i, cell in enumerate(row):
                head = _compact(cell)
                if not head.startswith("委外单号"):
                    continue
                rest = re.split(r"[：:]", head, maxsplit=1)[-1] if re.search(r"[：:]", head) else ""
                if rest:
                    return rest
                for nxt in row[i + 1:]:
                    value = _compact(nxt)
                    if value:
                        return value
    return ""


def split_by_order(paths) -> list[tuple[str, list[Path]]]:
    """按委外单分组：[(委外单号, [这一份委外单, 共用的几份…]), …]。
    不该拆的（不到两份委外单、委外单号相同）交回一组 ("", 原样的顺序)。"""
    files = [Path(str(p)) for p in paths or []]
    numbered = [(p, outsourcing_no(p)) for p in files]
    by_no: dict[str, list[Path]] = {}
    for p, no in numbered:
        if no:
            by_no.setdefault(no, []).append(p)       # 同一个号的几份（副本）归在同一份单据里
    if len(by_no) < 2:
        return [("", files)]
    shared = [p for p, no in numbered if not no]
    return [(no, [*same, *shared]) for no, same in by_no.items()]
