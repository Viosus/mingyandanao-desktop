"""提料单一行 → 联动调价台账里哪个规格（2026-12-13）。

判据：
- **结构**只经统一拆层器 `bll/quote_core/glass_name`（CLAUDE.md 铁律 14 第 2 条）：几片玻璃各多厚、中间是中空层还是胶片、各多厚。
  片的先后反过来写（10+14A+8 与 8+14A+10）算同一个结构。颜色、钢化程度、膜系几银不比（台账规格不按这些分）。
- **弯弧**：配置、应用部位、备注里写着「弯弧 / 弧线 / 弧形」或「R>数」；台账规格那头看规格文字里的「弯弧」。
- **卡槽**：提料单 U 槽那几列有数，或配置写着「卡槽」；台账那头看规格文字里的「卡槽」。
- **膜系号**（BJTD156、XETN0180 这种两个以上大写字母接三位以上数字）：台账规格写了膜系号的，这一行也要写着同一个号才算；
  台账规格没写膜系号的不看（提料单里的色号照写不碍事）。都对得上时，写了膜系号的那个规格比没写的更准、取它。
- **恰好一个规格对上才算**（`MATCHED`）；一个都对不上 = 新规格（`NONE`，要走另定价）；对上几个 = 要人挑（`MANY`）；
  配置读不全 = `UNREAD`。**不挑最接近的**（铁律 3）。人定过的那一行（`overrides` 的 spec）不经这里。

纯函数，不查库。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from bll.quote_core import glass_name as gn

MATCHED, NONE, MANY, UNREAD = "matched", "none", "many", "unread"
STATUS_ZH = {MATCHED: "对上了", NONE: "台账里没有这个规格", MANY: "对上了几个规格", UNREAD: "配置读不全"}

_BENT_RE = re.compile(r"弯弧|弧线|弧形|R\s*[＞>≥]\s*\d{3,}")
_GROOVE_RE = re.compile(r"卡槽")
#: 大小写照原样比：「8mmBJTD156」先转大写会粘成「MMBJTD156」
_CODE_RE = re.compile(r"(?<![A-Z])([A-Z]{2,}\d{3,})")


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def codes_in(text) -> frozenset[str]:
    """膜系号 / 色号（两个以上大写字母接三位以上数字）。"""
    return frozenset(_CODE_RE.findall(_nfkc(text)))


@dataclass(frozen=True)
class Sig:
    panes: tuple[float, ...]
    gaps: tuple[tuple[str, float], ...]      # 片与片之间的一层：(spacer / film, 厚度)
    bent: bool
    groove: bool
    codes: frozenset[str]
    readable: bool

    def same_structure(self, other: "Sig") -> bool:
        if not (self.readable and other.readable):
            return False
        if (self.panes, self.gaps) == (other.panes, other.gaps):
            return True
        return (self.panes, self.gaps) == (tuple(reversed(other.panes)), tuple(reversed(other.gaps)))

    @property
    def said(self) -> str:
        """结构写成一串（新规格清单里给人看、按它归组）：「10+12A+10」「8+1.52PVB+8」，后面接弯弧 / 卡槽。"""
        if not self.readable:
            return ""

        def n(x: float) -> str:
            from bll.numfmt import fmt_num

            return fmt_num(x, 3)

        parts = []
        for i, p in enumerate(self.panes):
            parts.append(n(p))
            if i < len(self.gaps):
                kind, t = self.gaps[i]
                parts.append(f"{n(t)}A" if kind == "spacer" else f"{n(t)}PVB")
        tail = ("弯弧" if self.bent else "") + ("卡槽" if self.groove else "")
        return "+".join(parts) + tail


def sig_of(config: str, *, context: str = "", grooved: bool = False) -> Sig:
    """一条配置的指纹。`context` 是应用部位、备注这类认弯弧用的字；`grooved` 是 U 槽那几列有数。"""
    name = gn.parse(config)
    readable = name.readable and not name.problems
    layers = [x for x in name.layers if x.kind in ("pane", "spacer", "film")]
    panes = tuple(float(x.thickness) for x in layers if x.kind == "pane" and x.thickness is not None)
    gaps = tuple((x.kind, float(x.thickness)) for x in layers
                 if x.kind in ("spacer", "film") and x.thickness is not None)
    # 片与层要一片隔一层地排着才算读得全（「6+12A」这种半截的不算）
    if readable and (len(panes) != len(gaps) + 1 or
                     any(x.kind == "pane" and x.thickness is None for x in layers)):
        readable = False
    text = _nfkc(config) + " " + _nfkc(context)
    return Sig(panes=panes, gaps=gaps, bent=bool(_BENT_RE.search(text)),
               groove=bool(grooved or _GROOVE_RE.search(_nfkc(config))), codes=codes_in(config),
               readable=readable)


@dataclass(frozen=True)
class LedgerSpec:
    key: str                     # 台账规格键（price_for 认的那个）
    text: str                    # 规格写法（认结构用）
    thickness: Decimal | None    # 台账里的玻璃厚度（附加计费「面积 × 厚度」用）
    sig: Sig
    first_version: int | None    # 单独定价条目最早出现在第几版；原合同规格是 None


def ledger_specs(ledger) -> list[LedgerSpec]:
    """台账里能对的规格：原合同单价表的每一条 + 各版单独定价条目（同一个规格只算一次，记最早那一版）。
    没有玻璃结构的条目（「大小片加工费」）不当规格。"""
    from bll.pricing.price_adjust import canon

    out: list[LedgerSpec] = []
    seen: set[str] = set()
    for s in ledger.base_specs:
        text = s.spec or s.key
        sig = sig_of(text, context=s.name)
        if sig.readable:
            out.append(LedgerSpec(s.key, text, s.thickness_mm, sig, None))
            seen.add(canon(s.key))
    for v in sorted(ledger.versions, key=lambda v: v.no):
        for it in v.items:
            k = canon(it.spec)
            if k in seen:
                continue
            sig = sig_of(it.spec)
            if not sig.readable:
                continue
            seen.add(k)
            out.append(LedgerSpec(it.spec, it.spec, it.thickness_mm, sig, v.no))
    return out


@dataclass(frozen=True)
class Match:
    status: str
    spec: LedgerSpec | None
    candidates: tuple[LedgerSpec, ...] = ()

    @property
    def said(self) -> str:
        if self.status == MATCHED and self.spec:
            return self.spec.key
        if self.status == MANY:
            return "对上了几个规格：" + "、".join(c.key for c in self.candidates)
        return STATUS_ZH.get(self.status, "")


def match(sig: Sig, specs: list[LedgerSpec]) -> Match:
    if not sig.readable:
        return Match(UNREAD, None)
    hits = [s for s in specs if s.sig.same_structure(sig) and s.sig.bent == sig.bent and s.sig.groove == sig.groove
            and s.sig.codes <= sig.codes]
    if len(hits) > 1:
        most = max(len(s.sig.codes) for s in hits)
        if most:
            hits = [s for s in hits if len(s.sig.codes) == most]
    if len(hits) == 1:
        return Match(MATCHED, hits[0], tuple(hits))
    if not hits:
        return Match(NONE, None)
    return Match(MANY, None, tuple(hits))


def spec_by_key(specs: list[LedgerSpec], key: str) -> LedgerSpec | None:
    from bll.pricing.price_adjust import canon

    k = canon(key)
    for s in specs:
        if canon(s.key) == k:
            return s
    return None
