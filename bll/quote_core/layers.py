"""玻璃配置读法：拆层（玻璃 / 胶片 / 中空）与厚度指纹。

2026-10-21 从 `bll/pricing/cost_model.py`（拆层）与 `bll/pricing/config_match.py`（指纹）原样搬来，
那两个模块改成转引这里——报价算法要整包带到销售服务端，读配置的判据只能有这一份。
口径与踩坑留档仍在那两个文件头（2026-08-28 指纹、2026-09-08 成本模型），这里不重抄。

纯标准库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 指纹（原 config_match）

#: 厚度：层串接文法里每层开头的数字（mm 可省）。1.9PVB 这种小数也要认。
THICKNESS_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:mm)?")

#: 特征词：厚度序列相同时用来区分的实质差别（只放改变产品本身的词）。
FEATURE_WORDS = (
    "彩釉", "夹层", "中空", "双银", "单银", "Low-E", "超白", "白玻",
    "半钢", "弯钢", "均质", "镀膜", "丝印",
)

_SYNONYMS = (
    ("夹胶", "夹层"),
    ("LOW-E", "Low-E"),
    ("low-e", "Low-E"),
    ("彩釉玻璃", "彩釉"),
)

_INTERLAYER_RE = re.compile(r"PVB|SGP|胶片", re.IGNORECASE)


def thickness_sequence(config: str) -> tuple[float, ...]:
    """配置里的厚度序列（括号里的修饰先剔掉）。读不出返回空元组（不猜）。"""
    text = str(config or "")
    text = re.sub(r"[（(][^）)]*[）)]", "", text)
    text = re.sub(r"[【\[][^】\]]*[】\]]", "", text)
    return tuple(float(m.group(1)) for m in THICKNESS_RE.finditer(text))


def feature_words(config: str) -> frozenset[str]:
    text = str(config or "")
    for src, dst in _SYNONYMS:
        text = text.replace(src, dst)
    return frozenset(w for w in FEATURE_WORDS if w in text)


def fingerprint(config: str) -> tuple[tuple[float, ...], frozenset[str]]:
    return (thickness_sequence(config), feature_words(config))


def is_laminated(config: str) -> bool:
    """是不是夹层玻璃：看有没有胶片层（结构），不看「夹层」这个词。"""
    return _INTERLAYER_RE.search(str(config or "")) is not None


def same_product(a: str, b: str) -> bool:
    """两种写法是不是同一个产品：厚度序列完全一致，彩釉与夹层这两个硬特征一致。"""
    seq_a, feat_a = fingerprint(a)
    seq_b, feat_b = fingerprint(b)
    if not seq_a or seq_a != seq_b:
        return False
    if ("彩釉" in feat_a) != ("彩釉" in feat_b):
        return False
    return is_laminated(a) == is_laminated(b)


def match_by_fingerprint(items: list[dict], config: str) -> tuple[list[dict], str]:
    """按指纹找候选价目表行。返回 (候选列表, 说明)。多条命中照样全返回，由调用方拒绝、不替人挑。"""
    seq = thickness_sequence(config)
    if not seq:
        return [], "读不出这条配置的厚度序列，没法按指纹匹配"
    hits = [it for it in items if same_product(str(it.get("product_config") or ""), config)]
    if not hits:
        return [], ""
    if len(hits) == 1:
        return hits, ""
    names = "、".join(f"「{str(it.get('product_config') or '')[:36]}…」" for it in hits[:3])
    more = f"等 {len(hits)} 条" if len(hits) > 3 else ""
    return hits, (
        f"价目表里有 {len(hits)} 条都跟这个配置对得上（{names}{more}），"
        f"厚度与工艺都一样、只在合同上写的细节（如飞边与否）上有分别，"
        f"料单里看不出是哪一种")


def describe_fingerprint(config: str) -> str:
    seq, feats = fingerprint(config)
    if not seq:
        return "读不出厚度序列"
    seq_text = "+".join(str(int(v)) if v == int(v) else str(v) for v in seq)
    feat_text = "、".join(sorted(feats)) if feats else "无特征词"
    return f"厚度序列 {seq_text}；特征 {feat_text}"


# ---------------------------------------------------------------- 拆层（原 cost_model）

_SPACER_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:Ar|A|a)(?![a-z])")
_FILM_RE = re.compile(r"PVB|SGP", re.IGNORECASE)
_LOWE_RE = re.compile(r"low-?e|镀膜", re.IGNORECASE)


@dataclass
class Pane:
    thickness_mm: float
    glass: str = "白玻"          # 白玻 / 超白
    coat: str = ""               # "" / 单银 / 双银 / ?（写了 Low-E 但没写单双银）
    homogenized: bool = False
    fire: bool = False
    bend: str = ""               # "" / 正弯 / 反弯
    raw_text: str = ""


@dataclass
class Film:
    thickness_mm: float
    kind: str                    # PVB / SGP
    origin: str = "国产"
    raw_text: str = ""


@dataclass
class Spacer:
    mm: float
    raw_text: str = ""


@dataclass
class Layers:
    panes: list[Pane] = field(default_factory=list)
    films: list[Film] = field(default_factory=list)
    spacers: list[Spacer] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _leading_thickness(seg: str) -> float | None:
    m = THICKNESS_RE.search(seg)
    if not m:
        return None
    head = seg[: m.start()].strip(" （(【[")
    return float(m.group(1)) if head == "" else None


def parse_layers(config: str) -> Layers:
    """把配置拆成玻璃层 / 胶片层 / 间隔层。读不出的写进 problems，不猜。"""
    out = Layers()
    text = str(config or "").strip()
    if not text:
        out.problems.append("料单这一行没写玻璃配置")
        return out

    whole = text
    segs = [s.strip() for s in re.split(r"\s*\+\s*", text) if s.strip()]
    for seg in segs:
        thick = _leading_thickness(seg)
        if thick is None:
            if re.search(r"\d", seg):
                out.problems.append(f"读不出「{seg}」这一段的厚度")
            continue
        if _FILM_RE.search(seg):
            kind = "SGP" if "SGP" in seg.upper() else "PVB"
            origin = "进口" if "进口" in seg else "国产"
            out.films.append(Film(thick, kind, origin, seg))
            continue
        if _SPACER_RE.match(seg):
            out.spacers.append(Spacer(thick, seg))
            continue
        pane = Pane(thick, raw_text=seg)
        pane.glass = "超白" if "超白" in seg else "白玻"
        if "双银" in seg:
            pane.coat = "双银"
        elif "单银" in seg:
            pane.coat = "单银"
        elif _LOWE_RE.search(seg):
            pane.coat = "?"
        pane.homogenized = "均质" in seg
        pane.fire = "防火" in seg
        if "反弯" in seg:
            pane.bend = "反弯"
        elif "正弯" in seg or "弯钢" in seg:
            pane.bend = "正弯"
        if "彩釉" in seg:
            out.problems.append(f"「{seg}」是彩釉玻璃，彩釉费与网版费按实际另议，成本模型不算")
        if "半钢" in seg:
            out.problems.append(f"「{seg}」是半钢化，价格表只有钢化单片价，成本模型不算")
        out.panes.append(pane)

    if not out.panes:
        out.problems.append("这条配置里读不出任何一片玻璃")
        return out

    body = out.panes[:-1]
    for word, attr in (("均质", "homogenized"), ("防火", "fire")):
        if word in whole and not any(getattr(p, attr) for p in body):
            for p in out.panes:
                setattr(p, attr, True)
    if ("反弯" in whole or "正弯" in whole or "弯钢" in whole) and not any(p.bend for p in body):
        direction = "反弯" if "反弯" in whole else "正弯"
        for p in out.panes:
            p.bend = direction
    for p in out.panes:
        if p.coat == "?":
            out.problems.append(f"「{p.raw_text}」写了 Low-E/镀膜但没写单银还是双银，镀膜费差一档")
    return out
