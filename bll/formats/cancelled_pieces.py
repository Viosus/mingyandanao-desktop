# -*- coding: utf-8 -*-
"""客户说某几块玻璃不做了：模型交回哪几片、原话是哪句，程序核原话在资料里、对得上哪几片才拿掉（2026-11-24 起；2026-12-17 第四笔 B4b 改成模型认）。

由来（2026-11-24）：用户「比对组3的识别不出正确玻璃片数的问题依然存在」。组3 = 聊天截图 + 西安miumiu 客供 PDF；PDF 第 3 页
「FX-40:439*3334*15mm=2件」下面紧接一行「926*3332*15mm=2件」（右下角 115×5 的缺口，读图那一步认成 L形），
聊天里客户说「这两块开缺口的，你们不要做了」，员工合同只列 FX-40 439×2，一共 5 片。存档的 14 次真跑里 2 次出了 7 片：
模型把 FX-40 两种尺寸一起丢了，`row_guard.restore_rows` 把程序自己整理的图纸清单当原件表、**只按编号**补行，
连客户说不做的那两块一起补了回去。

2026-11-24 的做法是程序按一套词认（取消的说法、工序词、特征词、块数）：`cancel_said` / `_paragraphs` / `_asks_in` 与配置里的
词表。2026-12-17 用户定 B4「两半都交模型」（承 2026-12-15「能让模型判的，就让模型判，语义理解的部分模型绝对比程序优秀，
只是算数方面要程序」）：聊天里「缺口那两片不做了」这种，由填表那一问多交一样 `not_made`——
`[{"glass_no", "width", "height", "qty", "said"}]`，`said` 是说这几片不做的那一句原话（一字不改）；某道工序不做（不均质、不磨边）
不算，那是模型分的，程序不再有一套词。词表、`cancel_said` 等整套删了。

程序只核（铁律 1），`from_answer` 逐项：
1. `said` 去空白后逐字在资料全文里（`ai_form._said_in_source`，一份判据）；不在就不拿、记进 `unresolved`。
2. 指到哪几片：候选是图上读出的每一片（`ai_form._figures_of`，同编号同尺寸算一组），没有图纸时拿交回的逐片 / 程序读的逐片；
   照编号（`row_guard.norm_no` 比）和 / 或宽高（容差 `size_tol_mm`，宽高两个方向都试）筛，块数用来在几组里挑；
   **恰好对上一组**（或只给了编号、没给尺寸块数时，这个编号下的每一组）才成 `Cancel`；一组都对不上、对上几组拿不准的记进 `unresolved`，
   一块都不去，照实说、问人。
- 拿掉（`drop`）：交回的逐片里编号对得上（或那一行没写编号）、长短边差得少的那几行；补行（`row_guard.restore_rows(skip=)`）时跳过。
  程序直接从 Excel 读的逐片（`sheet_facts`）同样拿掉。

说出去的话（`Found.said`）只说结果：「原文里说不做了，没列：FX-40（926×3332，2 片）。」，对不上的那一句只说事实
（「原文说「…」，对不上是哪几块，没去掉。」）。开关与容差在 `config/formats.yaml` 的 `cancelled_pieces` 段，
代码层 `DEFAULTS` 同值（升级上来的机器读不到新增的段）。纯函数，零 Qt、不读库。
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: 开关与容差的缺省（`config/formats.yaml` 的 `cancelled_pieces` 段逐项同值，测试钉着）
DEFAULTS: dict = {
    "enabled": True,
    # 尺寸与图上对得上的容差（毫米）
    "size_tol_mm": 2.0,
}


def settings(cfg: dict | None = None) -> dict:
    """`config/formats.yaml` 的 `cancelled_pieces` 段，现读现用；没这一段、写坏的那一格按 `DEFAULTS`。"""
    out = dict(DEFAULTS)
    raw = cfg
    if raw is None:
        try:
            from bll.config import load_formats_config

            raw = (load_formats_config() or {}).get("cancelled_pieces") or {}
        except Exception:  # noqa: BLE001 - 配置读不出就按缺省
            raw = {}
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw.get("enabled")
    tol = raw.get("size_tol_mm")
    if isinstance(tol, (int, float)) and not isinstance(tol, bool) and 0 <= float(tol) <= 50:
        out["size_tol_mm"] = float(tol)
    return out


def norm_no(no) -> str:
    """比编号用的写法：同 `row_guard.norm_no`（「FX-40；异形」「FX-40\\nR1500」→「FX-40」，去空白、大写）。"""
    from bll.formats.row_guard import norm_no as _norm

    return _norm(no)


@dataclass
class Cancel:
    """认出来的一组「不做了」的玻璃。`no` 是比编号用的写法（空 = 没编号、只按尺寸认）；宽高 / 数量是图上（或交回的逐片里）那一组的。"""

    no: str = ""
    raw_no: str = ""
    w: float | None = None
    h: float | None = None
    qty: int | None = None
    said: str = ""                     # 原文那一句（数据）

    def label(self) -> str:
        size = f"{_fmt(self.w)}×{_fmt(self.h)}" if self.w and self.h else ""
        bits = [b for b in (size, f"{self.qty} 片" if self.qty else "") if b]
        head = self.raw_no or self.no or "没写编号的那一组"
        return f"{head}（{'，'.join(bits)}）" if bits else head


@dataclass
class Found:
    cancels: list[Cancel] = field(default_factory=list)
    #: 模型交回了「不做了」、原话在资料里、却对不上是哪几块的那几句（原话）
    unresolved: list[str] = field(default_factory=list)
    #: 模型交回的「不做了」那句原话资料里找不到（不拿掉，照实说）
    unsaid: list[str] = field(default_factory=list)
    #: 那几句原话说的是哪个编号（比编号用的写法）：另一遍认出了这个编号就不再说找不到（`merge`）
    unsaid_no: dict = field(default_factory=dict)

    def said(self) -> list[str]:
        out = []
        if self.cancels:
            out.append("原文里说不做了，没列：" + "、".join(c.label() for c in self.cancels) + "。")
        for s in self.unresolved:
            out.append(f"原文说「{s}」，对不上是哪几块，没去掉。")
        for s in self.unsaid:
            out.append(f"「{s}」这一句资料里找不到，那几片没去掉。")
        return out


def _fmt(v) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(v) if v is not None else "-"


# ---------------------------------------------------------------- 候选

@dataclass
class _Group:
    no: str
    raw_no: str
    w: float | None
    h: float | None
    qty: int | None


def _groups_from_figures(figures) -> list[_Group]:
    groups: dict = {}
    for f in figures or []:
        no = norm_no(getattr(f, "glass_no", "") or "")
        w, h = getattr(f, "width", None), getattr(f, "height", None)
        key = (no, round(float(w)) if w else None, round(float(h)) if h else None)
        q = getattr(f, "qty", None)
        if key in groups:
            g = groups[key]
            g.qty = (g.qty or 0) + q if (g.qty is not None and q is not None) else None
            continue
        groups[key] = _Group(no, str(getattr(f, "glass_no", "") or ""), float(w) if w else None,
                             float(h) if h else None, int(q) if q is not None else None)
    return list(groups.values())


def _groups_from_items(items) -> list[_Group]:
    from bll.numfmt import parse_num

    groups: dict = {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        raw_no = str(it.get("glass_no") or "").strip()
        no = norm_no(raw_no)
        h, w, q = parse_num(it.get("height_mm")), parse_num(it.get("width_mm")), parse_num(it.get("qty"))
        key = (no, round(w) if w else None, round(h) if h else None)
        if key in groups:
            g = groups[key]
            g.qty = (g.qty or 0) + int(q) if (g.qty is not None and q is not None) else None
            continue
        groups[key] = _Group(no, raw_no.partition("\n")[0], w, h, int(q) if q is not None else None)
    return list(groups.values())


def _size_hit(g: _Group, w, h, tol: float) -> bool:
    """交回的宽高与这一组对得上：两个都给了就两个方向都试；只给了一个就看这一组任一边。"""
    if w is not None and h is not None:
        if g.w is None or g.h is None:
            return False
        return ((abs(g.w - w) <= tol and abs(g.h - h) <= tol)
                or (abs(g.w - h) <= tol and abs(g.h - w) <= tol))
    one = w if w is not None else h
    if one is None:
        return True
    return any(d is not None and abs(d - one) <= tol for d in (g.w, g.h))


def _said_ok(said: str, source_text) -> bool:
    """原话（去空白）逐字在资料里。资料是空的核不了，当不在（模型凭空交回的不拿）。"""
    from bll.formats.ai_form import _said_in_source

    return bool(str(source_text or "").strip()) and _said_in_source(said, source_text)


def from_answer(answer, source_text, figures=None, items=None, cfg: dict | None = None) -> Found:
    """填表那一问交回的 `not_made`（`answer` 是整份 JSON 或那个列表）：核原话在 `source_text` 里、对得上哪几片才算。
    候选：`figures`（图上读出的每一片）优先，没有才用 `items`（交回的逐片 / 程序读的逐片）。"""
    from bll.numfmt import parse_num

    prm = settings(cfg)
    out = Found()
    if not prm.get("enabled"):
        return out
    entries = answer.get("not_made") if isinstance(answer, dict) else answer
    if not isinstance(entries, list):
        return out
    figures = list(figures or [])
    groups = _groups_from_figures(figures) if figures else _groups_from_items(items)
    tol = float(prm["size_tol_mm"])
    seen: set = set()

    def _bad(said: str) -> None:
        if said not in out.unresolved:
            out.unresolved.append(said)

    for ent in entries:
        if not isinstance(ent, dict):
            continue
        said = str(ent.get("said") or "").strip()
        if not said:
            continue
        if not _said_ok(said, source_text):
            if said not in out.unsaid:
                out.unsaid.append(said)
                out.unsaid_no[said] = norm_no(ent.get("glass_no") or "")
            continue
        no = norm_no(ent.get("glass_no") or "")
        w, h = parse_num(ent.get("width")), parse_num(ent.get("height"))
        q = parse_num(ent.get("qty"))
        if not no and w is None and h is None:
            _bad(said)
            continue
        hit = [g for g in groups if (not no or g.no == no) and _size_hit(g, w, h, tol)]
        if len(hit) > 1 and q is not None:
            by_qty = [g for g in hit if g.qty == int(q)]
            if by_qty:
                hit = by_qty
        whole_number = bool(no) and w is None and h is None and q is None
        if not hit or (len(hit) > 1 and not whole_number):
            _bad(said)
            continue
        for g in hit:
            key = (g.no, g.w, g.h)
            if key in seen:
                continue
            seen.add(key)
            out.cancels.append(Cancel(no=g.no, raw_no=g.raw_no, w=g.w, h=g.h, qty=g.qty, said=said))
    return out


def merge(*founds: Found) -> Found:
    """两遍各认一回（图片、扫描件两遍抄出来的字可能不一样）：并起来，两遍都按同一份拿掉，比两遍时不多出不一样的行。"""
    out = Found()
    seen: set = set()
    for f in founds:
        if f is None:
            continue
        for c in f.cancels:
            key = (c.no, c.w, c.h)
            if key not in seen:
                seen.add(key)
                out.cancels.append(c)
        for s in f.unresolved:
            if s not in out.unresolved:
                out.unresolved.append(s)
        for s in f.unsaid:
            if s not in out.unsaid:
                out.unsaid.append(s)
                out.unsaid_no[s] = f.unsaid_no.get(s, "")
    # 一遍认出了是哪几块、另一遍没对上的：以认出来的为准，不再说「对不上」
    if out.cancels:
        said = {c.said for c in out.cancels}
        out.unresolved = [s for s in out.unresolved if s not in said]
        # 另一遍把原话抄得不一字不差、说的又正是这一遍认出来的那个编号：不再说找不到
        nos = {c.no for c in out.cancels}
        out.unsaid = [s for s in out.unsaid if not (out.unsaid_no.get(s) and out.unsaid_no[s] in nos)]
    return out


def matches(cancels, no, h, w, cfg: dict | None = None) -> bool:
    """这一片（编号、高、宽）是不是「不做了」的那几块里的：编号对得上（或这一片 / 那一组没写编号），长短边都差得少。"""
    from bll.numfmt import parse_num

    tol = float(settings(cfg)["size_tol_mm"])
    n = norm_no(no)
    hv, wv = parse_num(h), parse_num(w)
    for c in cancels or []:
        if c.no and n and c.no != n:
            continue
        if c.w and c.h:
            if hv is None or wv is None:
                continue
            if abs(max(hv, wv) - max(c.w, c.h)) > tol or abs(min(hv, wv) - min(c.w, c.h)) > tol:
                continue
        elif not (c.no and n):
            continue
        return True
    return False


def drop(obj, cancels, cfg: dict | None = None) -> int:
    """交回的逐片里拿掉「不做了」的那几行（就地改）。回拿掉了几行。"""
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not cancels:
        return 0
    keep = [it for it in items if not (isinstance(it, dict)
                                       and matches(cancels, it.get("glass_no"), it.get("height_mm"), it.get("width_mm"), cfg))]
    n = len(items) - len(keep)
    if n:
        obj["items"] = keep
    return n
