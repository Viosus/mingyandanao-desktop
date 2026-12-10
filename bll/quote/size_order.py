"""报价照本厂「没标宽高的尺寸照书写先后」那一条程序规则摆宽高（2026-12-08）。

由来
----
用户：「报价也按照那条规则吧」。那一条是本厂「AI 规矩」里程序执行的规则（`bll/rules/program_more.size_order`，参数 `first`：
`height` 前高后宽 / `width` 前宽后高；锦绣前程是前高后宽），2026-11-24 起只管转合同（`ai_form` 里 `size_orient.orient_by_writing`）。
报价读手写单、聊天截图、规格小框里写的「1620×6810=7」原先一律照「前宽后高」摆，和员工开的单子反着（面积、按最长边落档不受影响，
只是显示不一样）。

判据就是转合同那一份 `size_orient.orient_by_writing`，这里只是把报价条目换成它认的样子再换回来：
- 只动「原文里只写了两个数、旁边没标宽高」的那几片（`writing_pairs`）；表头分开写着宽、高的表，一格里写明「宽×高」的，图纸上的不动；
- **同一批里别处标明了这两个数哪个是宽哪个是高的不动**（`labelled_pairs`：组7 手写「10402×3230=1」，下料单截图的表上标着宽 10402、
  高 3230——标了的照标的）。所以要等这一批文件都读完、几份的字和表一起交进来再摆（`orient`）；
- 没有这一条规则、几条说法相反时什么都不动（`program_more.size_order` 回空串）。

规则只读本机快照（`sources.load_pages(None)`），不连库——报价页进门只开一条库连接那条用例照守。纯 bll、零 Qt。
"""

from __future__ import annotations

import sys


def _log(msg: str) -> None:
    print(f"[quote.size_order] {msg}", file=sys.stderr, flush=True)


def written_first() -> str:
    """本厂这一条规则说前一个数是什么：`height` / `width`，没有（或取不到、几条说法相反）回空串。不抛。"""
    try:
        from bll.knowledge.assemble import Context, program_rules_for
        from bll.knowledge.sources import current_owner_name, load_pages
        from bll.rules import program_more

        owner = current_owner_name()
        pages, _status = load_pages(None, owner=owner)
        rules = program_rules_for(pages, Context(feature="format", layout="contract", owner=owner), owner)
        return program_more.size_order(rules)
    except Exception as exc:  # noqa: BLE001 - 取不到规则就照原样摆，不拖垮报价
        _log(f"规则取不到：{exc!r}")
        return ""


def grid_text(grids) -> str:
    """程序读出来的表 → 一行一行「格 | 格」的字（`writing_pairs` 认「|」表的表头，表头没标宽高的那几行才算书写先后）。"""
    lines: list[str] = []
    for entry in grids or ():
        grid = entry[1] if isinstance(entry, (list, tuple)) and len(entry) >= 2 else entry
        for row in grid or ():
            if isinstance(row, (list, tuple)):
                lines.append(" | ".join("" if c is None else str(c).strip() for c in row))
        lines.append("")
    return "\n".join(lines)


def orient(items, texts, grids=(), *, first: str | None = None) -> int:
    """`items` 里没标宽高、只写了两个数的那几片照书写先后摆宽高（就地改，宽高两格的出处跟着换）。
    `texts`：这一批文件的字（抄出来的、规格小框里写的、表摆成的字）；`grids`：程序读出来的表（认「别处标了宽高」用）。
    `first` 不给就现取本厂规则。回对调了几片。"""
    first = written_first() if first is None else first
    items = list(items or ())
    text = "\n".join(str(t) for t in (texts or ()) if t)
    if first not in ("height", "width") or not items or not text.strip():
        return 0
    from bll.formats import size_orient

    rows = [{"height_mm": float(it.height_mm) if it.height_mm is not None else None,
             "width_mm": float(it.width_mm) if it.width_mm is not None else None} for it in items]
    _sure, flipped = size_orient.orient_by_writing({"items": rows}, text, first=first, grids=list(grids or ()))
    if not flipped:
        return 0
    n = 0
    for it, row in zip(items, rows):
        if it.height_mm is None or row["height_mm"] is None or abs(float(it.height_mm) - row["height_mm"]) < 0.01:
            continue
        it.width_mm, it.height_mm = it.height_mm, it.width_mm
        st = it.status if isinstance(it.status, dict) else {}
        w_said, h_said = st.pop("width", None), st.pop("height", None)
        if h_said is not None:
            st["width"] = h_said
        if w_said is not None:
            st["height"] = w_said
        n += 1
    return n
