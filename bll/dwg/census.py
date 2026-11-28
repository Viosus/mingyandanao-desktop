"""一张图纸上「有什么」的普查：交给模型认这张图的约定之前，程序先把图上的东西摆成一份短的清单（2026-11-28）。

由来（读图回归网第四步）：用户「每次出现新的 dwg 都很有可能读不出来」。前三步把编号判据收成一份、按结构认了几种画法，
回归网 35 张全对上了；可下一家绘图室还会有新的写法——属性 tag 叫 `PANEL` / `W` / `H`，编号写成「幕1」，
一条字写成「W1200*H800」。程序认不出时让模型看一眼「这张图的约定」：**模型只看这份普查**（不看整张图——20MB 的编号图
摆不进去，也用不着），答哪一组块属性、哪一种字写着编号与尺寸；程序照答的去读、逐条核对（`bll/dwg/conventions.py`）。

摆什么（零模型、不读库、不写文件）：
- **带属性的块**：同一组属性名（tag）的块引用并成一组（动态块每种样子一个匿名块名，按块名分会拆成几十组），
  每个 tag 摆几种不同的值；块里画着闭合矩形的写出最大那一个的宽高（核对宽高谁是谁要它）。图框块不摆（`sheets.is_frame`）。
- **图上的文字**：按「样子」并成一组——一串数字写 `#`、一串字母写 `A`，汉字与符号照写——每组几条原文例子；
  只出现一次的长句（技术要求那种）只数个数、摆两三条。块属性不在这里（在上面那一节）。
- **程序已经读出来的**：玻璃清单几片、孔与门夹那一路几个轮廓、小图几张（模型别把已经读出的再说一遍）。

`values` / `texts` 两个集合留着全量（不摆给模型），核对模型答的「例子」是不是这张图上真有的字只认它们。
上限（几组、每组几条、整份多少字）在 `config/dwg.yaml` 的 `conventions` 段，代码层 `DEFAULTS` 同值。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field

#: 代码层缺省（与 config/dwg.yaml 的 conventions 段同名那几格同值；用例钉着）
DEFAULTS: dict = {
    "census_max_chars": 9000,      # 摆给模型的整份最多多少字
    "census_blocks": 10,           # 带属性的块最多摆几组
    "census_tags": 14,             # 一组块最多摆几个属性
    "census_values": 4,            # 一个属性最多摆几种值
    "census_shapes": 40,           # 文字最多摆几种样子
    "census_examples": 3,          # 一种样子摆几条例子
    "value_chars": 40,             # 一条值 / 例子最多摆多少字
}



def load_params(overrides: dict | None = None) -> dict:
    """`DEFAULTS` ← dwg.yaml 的 conventions 段里同名的那几格 ← 调用方 overrides。"""
    from bll.dwg.geom import dwg_params

    return dwg_params("conventions", DEFAULTS, overrides)


_LETTERS = re.compile(r"[A-Za-z]+")
_DIGITS = re.compile(r"\d+")
_CJK = re.compile(r"[一-鿿]")


def norm(text: str) -> str:
    """比较、归组用的写法：全角半角归一（NFKC）、空白收成一个、去两头。"""
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split())


def shape_of(text: str) -> str:
    """一条字的样子：一串数字写 `#`、一串字母写 `A`，汉字、符号、空格照写（「幕12」→「幕#」，「NL-04」→「A-#」）。"""
    s = _DIGITS.sub("#", norm(text))
    return _LETTERS.sub("A", s)


@dataclass
class BlockKind:
    """同一组属性名的块引用。"""

    tags: tuple[str, ...]
    count: int = 0
    names: list[str] = field(default_factory=list)
    #: tag → [(值, 次数)]，按次数排；全量（摆的时候截）
    values: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    #: 块里画着的最大闭合矩形（宽, 高），没有就是 None
    rect: tuple[float, float] | None = None


@dataclass
class TextKind:
    shape: str
    count: int = 0
    examples: list[str] = field(default_factory=list)


@dataclass
class Census:
    name: str = ""
    found: str = ""                              # 程序已经读出来的，一句
    counts: dict[str, int] = field(default_factory=dict)
    blocks: list[BlockKind] = field(default_factory=list)
    shapes: list[TextKind] = field(default_factory=list)
    singles: list[str] = field(default_factory=list)     # 只出现一次的长句（技术要求那种）
    singles_count: int = 0
    #: 核对用的全量：图上每一条字（归一过的）、每组块每个属性的全部值（归一过的）
    texts: set[str] = field(default_factory=set)
    values: dict[tuple, dict[str, set[str]]] = field(default_factory=dict)
    #: 这张图上每一张小图的图号、图名（归一过的）：哪儿都不当玻璃编号（组框图上的 BL-Z101 是小图的图号）
    sheet_names: set[str] = field(default_factory=set)
    #: 摆的时候用的上限（`load_params`）
    params: dict = field(default_factory=lambda: dict(DEFAULTS))

    def worth_asking(self) -> bool:
        """值不值得问模型：有成组的带属性的块，或者有几条像编号 / 像尺寸的字。"""
        if any(b.count >= 1 and len(b.tags) >= 2 for b in self.blocks):
            return True
        idish = sum(k.count for k in self.shapes if _looks_coded(k.shape))
        return idish >= 2

    def render(self, max_chars: int | None = None) -> str:
        """摆给模型看的那一份（中文；块按「块1、块2…」编号，样子按「样子1…」编号，模型答的时候按编号说是哪一组）。"""
        p = self.params
        limit = int(max_chars or p["census_max_chars"])
        lines = [f"图纸：{self.name}" if self.name else "图纸"]
        if self.found:
            lines.append(f"程序已经读出来的：{self.found}")
        if self.counts:
            lines.append("实体：" + "、".join(f"{k} {v}" for k, v in sorted(self.counts.items(), key=lambda kv: -kv[1])[:10]))
        if self.blocks:
            lines.append("")
            lines.append("【带属性的块】（同一组属性名的块引用并成一组，一个块引用算一个）")
            for i, b in enumerate(self.blocks, start=1):
                head = f"块{i}：{b.count} 个，属性 " + "、".join(b.tags[: p["census_tags"]])
                if len(b.tags) > p["census_tags"]:
                    head += f" 等 {len(b.tags)} 个"
                if b.rect:
                    head += f"；块里画着的最大矩形 {_n(b.rect[0])}×{_n(b.rect[1])}"
                lines.append(head)
                for tag in b.tags[: p["census_tags"]]:
                    vals = b.values.get(tag) or []
                    if not vals:
                        lines.append(f"  {tag}：都是空的")
                        continue
                    shown = "、".join(_clip(v, p) for v, _n2 in vals[: p["census_values"]])
                    lines.append(f"  {tag}：{len(vals)} 种，如 {shown}")
        if self.shapes or self.singles_count:
            lines.append("")
            lines.append("【图上的文字】（同一个样子的并成一组：# 是一串数字，A 是一串字母，汉字与符号照写）")
            for i, k in enumerate(self.shapes, start=1):
                ex = "、".join(_clip(e, p) for e in k.examples[: p["census_examples"]])
                lines.append(f"样子{i}：「{_clip(k.shape, p)}」{k.count} 条，如 {ex}")
            if self.singles_count:
                ex = "、".join(_clip(e, p) for e in self.singles[:3])
                lines.append(f"另有 {self.singles_count} 条只出现一次的长句，如 {ex}")
        out = "\n".join(lines)
        if len(out) > limit:
            out = out[:limit].rsplit("\n", 1)[0] + "\n（后面还有，没摆完）"
        return out


def _n(v: float) -> str:
    from bll.numfmt import fmt_num

    return str(fmt_num(v, 2))


def _clip(s: str, p: dict) -> str:
    s = str(s or "")
    n = max(8, int(p["value_chars"]))
    return s if len(s) <= n else s[: n - 1] + "…"


def _looks_coded(shape: str) -> bool:
    """样子里既有字母 / 汉字又有数字（编号、尺寸写在一条字里那种），或者是「#x#」这种两个数。
    长句子里带个数的是说明（「第3条…」「玻璃厚度为…」），不算：编号、尺寸那种字短（样子不超过 20 个字、汉字不超过 8 个）。"""
    has_num = "#" in shape
    has_word = "A" in shape or bool(_CJK.search(shape))
    two_nums = bool(re.search(r"#\s*[xX×*]\s*#", shape))
    short = len(shape) <= 20 and len(_CJK.findall(shape)) <= 8
    return has_num and (has_word or two_nums) and short


def build(read, ezdoc=None, *, name: str = "", params: dict | None = None) -> Census:
    """`read` 是 `service.DrawingRead`（文字、块引用、程序读出来的）；`ezdoc` 给了就量块里的矩形。永不抛：读坏了交回空的普查。"""
    p = load_params(params)
    out = Census(name=name, params=p)
    doc = getattr(read, "doc", None)
    if doc is None:
        return out
    try:
        out.counts = {k: int(v) for k, v in (doc.entity_counts or {}).items()
                      if k in ("TEXT", "MTEXT", "INSERT", "LWPOLYLINE", "POLYLINE", "LINE", "DIMENSION", "CIRCLE",
                               "ARC", "ACAD_TABLE", "HATCH")}
    except Exception:  # noqa: BLE001
        out.counts = {}
    out.found = _found(read)
    out.sheet_names = sheet_names(read)
    _blocks(out, doc, ezdoc, p)
    _texts(out, doc, p)
    return out


def sheet_names(read) -> set[str]:
    """这张图上每一张小图的图号、图名（归一过的）。"""
    out: set[str] = set()
    sh = getattr(read, "sheets", None)
    for s in getattr(sh, "sheets", None) or []:
        for key in ("图号", "图名"):
            v = norm((getattr(s, "fields", None) or {}).get(key, ""))
            if v:
                out.add(v)
    return out


def _found(read) -> str:
    bits = []
    px = getattr(read, "pieces", None)
    n = len(getattr(px, "pieces", []) or []) + len(getattr(px, "labels_only", []) or [])
    bits.append(f"玻璃清单 {n} 个编号")
    fx = getattr(read, "features", None)
    figs = list(getattr(fx, "figures", []) or [])
    if figs:
        numbered = sum(1 for f in figs if str(getattr(f, "glass_no", "") or "").strip())
        bits.append(f"孔与门夹那一路 {len(figs)} 个轮廓（{numbered} 个有编号）")
    sh = getattr(read, "sheets", None)
    if sh is not None and getattr(sh, "sheets", None):
        bits.append(f"小图 {len(sh.sheets)} 张")
    return "；".join(bits)


def _blocks(out: Census, doc, ezdoc, p: dict) -> None:
    from bll.dwg import sheets

    sp = sheets.load_params()
    groups: dict[tuple, BlockKind] = {}
    counters: dict[tuple, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    first_name: dict[tuple, str] = {}
    for b in doc.blocks or []:
        attrs = getattr(b, "attributes", None) or {}
        if not attrs:
            continue
        tags = tuple(sorted({str(t).strip() for t in attrs if str(t).strip()}))
        if not tags:
            continue
        try:
            if sheets.frame_tags(tags, str(getattr(b, "name", "") or ""), sp):
                continue                     # 图框：图号、比例那几格不是玻璃
        except Exception:  # noqa: BLE001
            pass
        kind = groups.get(tags)
        if kind is None:
            kind = groups[tags] = BlockKind(tags=tags)
            first_name[tags] = str(getattr(b, "name", "") or "")
        kind.count += 1
        nm = str(getattr(b, "name", "") or "")
        if nm and nm not in kind.names and len(kind.names) < 3:
            kind.names.append(nm)
        for tag, val in attrs.items():
            tag = str(tag).strip()
            if tag:
                counters[tags][tag][norm(val)] += 1
    for tags, kind in groups.items():
        values = {}
        full: dict[str, set[str]] = {}
        for tag in tags:
            c = counters[tags].get(tag) or Counter()
            values[tag] = [(v, n) for v, n in c.most_common() if v]
            full[tag] = {v for v in c if v}
        kind.values = values
        out.values[tags] = full
        if ezdoc is not None:
            kind.rect = _block_rect(ezdoc, first_name.get(tags, ""))
    ordered = sorted(groups.values(), key=lambda k: (-k.count, k.tags))
    out.blocks = ordered[: int(p["census_blocks"])]


def _block_rect(ezdoc, name: str) -> tuple[float, float] | None:
    if not name:
        return None
    try:
        from bll.dwg.geom import bbox, is_axis_rect, poly_points

        block = ezdoc.blocks.get(name)
        if block is None:
            return None
        best = None
        for e in block:
            if e.dxftype() not in ("LWPOLYLINE", "POLYLINE"):
                continue
            pts = poly_points(e)
            if not pts or not is_axis_rect(pts):
                continue
            x0, y0, x1, y1 = bbox(pts)
            w, h = x1 - x0, y1 - y0
            if best is None or w * h > best[0] * best[1]:
                best = (w, h)
        return (round(best[0], 2), round(best[1], 2)) if best else None
    except Exception:  # noqa: BLE001 - 量不出就不摆
        return None


def _texts(out: Census, doc, p: dict) -> None:
    groups: dict[str, TextKind] = {}
    singles: list[str] = []
    for t in doc.texts or []:
        if str(getattr(t, "kind", "") or "") == "ATTRIB":
            continue
        s = norm(getattr(t, "text", ""))
        if not s:
            continue
        out.texts.add(s)
        k = shape_of(s)
        g = groups.get(k)
        if g is None:
            g = groups[k] = TextKind(shape=k)
        g.count += 1
        if len(g.examples) < int(p["census_examples"]) and s not in g.examples:
            g.examples.append(s)
    kinds = sorted(groups.values(), key=lambda g: (-g.count, g.shape))
    shown: list[TextKind] = []
    for g in kinds:
        if g.count == 1 and len(g.shape) > 24 and not _looks_coded(g.shape):
            singles.extend(g.examples)
            continue
        shown.append(g)
    # 像编号 / 像尺寸的样子排前面（摆不下时先丢说明类的字）
    shown.sort(key=lambda g: (0 if _looks_coded(g.shape) else 1, -g.count, g.shape))
    out.shapes = shown[: int(p["census_shapes"])]
    out.singles = singles[:5]
    out.singles_count = len(singles)
