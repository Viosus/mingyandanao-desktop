"""玻璃配置的指纹匹配：认出「同一个产品的两种写法」。

真问题（2026-08-28 用真实样例实测发现）：料单与合同对**同一个产品**的写法不同。

    合同：8mm超白钢化+1.9PVB（透明）+8mm超白双银Low-E钢化+18Ar（结）+
          12mm超白Low-E钢化+18Ar（结）+12mm超白钢化【无飞边】
    料单：8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+
          12钢化夹层双中空玻璃

字面一个字都对不上，但**厚度序列一模一样**：8, 1.9, 8, 18, 12, 18, 12。
这不是巧合——层串接文法里厚度是每一层的第一个数，两边都必须写全，否则车间没法做。
所以厚度序列是个可靠的确定性指纹，比模糊匹配靠谱得多。

指纹 = 厚度序列 + 特征词集合。特征词用来分开「厚度一样但不是同一个东西」的情况
（彩釉与不彩釉、夹层与非夹层）。

**歧义一律不猜**（铁律 3）：一条料单行同时对上多条价目表行时，返回全部候选并
如实说说不准用哪条——真实样例里合同把「飞边/无飞边」分成两个价档，而料单
根本没写飞边，这时候只能让人来定。

纯确定性，零 LLM——这是「规则 > AI」的直接落点。
"""

from __future__ import annotations

import re

#: 厚度：层串接文法里每层开头的数字（mm 可省）。1.9PVB 这种小数也要认。
_THICKNESS_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:mm)?")

#: 特征词：厚度序列相同时用来区分的实质差别。
#: 只放**改变产品本身**的词——工序修饰（精磨、倒棱）不进指纹，那不改变是什么玻璃。
FEATURE_WORDS = (
    "彩釉", "夹层", "中空", "双银", "单银", "Low-E", "超白", "白玻",
    "半钢", "弯钢", "均质", "镀膜", "丝印",
)

#: 这些词在两种写法里指同一件事，归一之后再比
_SYNONYMS = (
    ("夹胶", "夹层"),
    ("LOW-E", "Low-E"),
    ("low-e", "Low-E"),
    ("彩釉玻璃", "彩釉"),
)


def thickness_sequence(config: str) -> tuple[float, ...]:
    """读出配置里的厚度序列。读不出返回空元组（**不猜**）。

    括号里的内容先剔掉——「（双银Low-E）」「（结）」里没有厚度，但可能有别的
    数字混进来（如「16Ar（结）」的 16 在括号外，是空气层厚度，要保留）。
    """
    text = str(config or "")
    # 剔掉圆括号与方括号里的内容（那里是修饰不是层）
    text = re.sub(r"[（(][^）)]*[）)]", "", text)
    text = re.sub(r"[【\[][^】\]]*[】\]]", "", text)
    return tuple(float(m.group(1)) for m in _THICKNESS_RE.finditer(text))


def feature_words(config: str) -> frozenset[str]:
    """配置里出现了哪些特征词。"""
    text = str(config or "")
    for src, dst in _SYNONYMS:
        text = text.replace(src, dst)
    return frozenset(w for w in FEATURE_WORDS if w in text)


def fingerprint(config: str) -> tuple[tuple[float, ...], frozenset[str]]:
    """(厚度序列, 特征词集合)。两条配置指纹相同即视为同一产品的不同写法。"""
    return (thickness_sequence(config), feature_words(config))


#: 胶片层的写法（有胶片层 = 夹层玻璃）。两种文法都会写出胶片本身。
_INTERLAYER_RE = re.compile(r"PVB|SGP|胶片", re.IGNORECASE)


def is_laminated(config: str) -> bool:
    """是不是夹层玻璃。**看结构不看词**（2026-08-28 实测踩到的坑）：

    合同从头到尾不写「夹层」二字，它把胶片层写进串接里（`+1.9PVB（透明）+`）；
    料单则写成「…夹层双中空玻璃」。拿「夹层」这个词去比，两边永远对不上——
    82 行真实料单就是这么被判成「价目表里没有」的。有没有胶片层是结构事实，
    两种写法都必须写出来，所以按它判才靠谱。
    """
    return _INTERLAYER_RE.search(str(config or "")) is not None


def same_product(a: str, b: str) -> bool:
    """两种写法是不是同一个产品。

    判据两条：
    1. **厚度序列完全一致**——层串接文法里每层的厚度两边都必须写全，是硬事实；
    2. **硬特征一致**——彩釉（两种文法都写这个词）与夹层（按有没有胶片层判，
       见 `is_laminated`）。

    刻意**不比**「飞边/无飞边」这类只有合同写、料单不写的细节：一方没写不代表
    它没有。那种情况会命中多条候选，由 `match_by_fingerprint` 如实报歧义让人来定，
    而不是在这里替人猜。
    """
    seq_a, feat_a = fingerprint(a)
    seq_b, feat_b = fingerprint(b)
    if not seq_a or seq_a != seq_b:
        return False
    if ("彩釉" in feat_a) != ("彩釉" in feat_b):
        return False
    return is_laminated(a) == is_laminated(b)


def match_by_fingerprint(items: list[dict], config: str) -> tuple[list[dict], str]:
    """按指纹找候选价目表行。返回 (候选列表, 说明)。

    **返回全部候选，不替调用方挑**——挑不出来的时候要让人来定，不是随便取第一条。
    """
    seq = thickness_sequence(config)
    if not seq:
        return [], "读不出这条配置的厚度序列，没法按指纹匹配"

    hits = [it for it in items
            if same_product(str(it.get("product_config") or ""), config)]
    if not hits:
        return [], ""
    if len(hits) == 1:
        return hits, ""

    names = "、".join(
        f"「{str(it.get('product_config') or '')[:36]}…」" for it in hits[:3])
    more = f"等 {len(hits)} 条" if len(hits) > 3 else ""
    return hits, (
        f"价目表里有 {len(hits)} 条都跟这个配置对得上（{names}{more}），"
        f"厚度与工艺都一样、只在合同上写的细节（如飞边与否）上有分别，"
        f"料单里看不出是哪一种——请人工指定用哪条价")


def describe_fingerprint(config: str) -> str:
    """把指纹说成人话（报价留痕里显示，让人能核对匹配对不对）。"""
    seq, feats = fingerprint(config)
    if not seq:
        return "读不出厚度序列"
    seq_text = "+".join(
        str(int(v)) if v == int(v) else str(v) for v in seq)
    feat_text = "、".join(sorted(feats)) if feats else "无特征词"
    return f"厚度序列 {seq_text}；特征 {feat_text}"
