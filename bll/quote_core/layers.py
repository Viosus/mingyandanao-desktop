"""玻璃配置读法：拆层（玻璃 / 胶片 / 中空）与厚度指纹。

2026-10-21 从 `bll/pricing/cost_model.py`（拆层）与 `bll/pricing/config_match.py`（指纹）原样搬来，
那两个模块改成转引这里——报价算法要整包带到销售服务端，读配置的判据只能有这一份。
口径与踩坑留档仍在那两个文件头（2026-08-28 指纹、2026-09-08 成本模型），这里不重抄。

纯标准库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .brands import kind_of_spacer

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


# ---------------------------------------------------------------- 一段是不是中空层（2026-12-07）

#: 开头是厚度、后面紧跟 A / Ar（「12A」「16Ar」「9ar」「12 mm A」）
_SPACER_HEAD_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米)?\s*(?:Ar|AR|aR|ar|A|a)(?![A-Za-z])")
#: 这一段里写着间隔条或气体（括号外面的字）：「9mm铝条氩气」「12mm暖边」「16中空层」
_SPACER_WORD_RE = re.compile(r"铝条|铝隔条|隔条|间隔条|暖边|铝框|中空层|氩气|氪气|空气|充气|惰性气")
#: 「9mm中空」：厚度后面接「中空」（「中空玻璃」是整块玻璃的品种，不是一层）
_CAVITY_WORD_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米)?\s*中空(?!玻璃)")
#: 胶片那一段不是中空层
_FILM_WORD_RE = re.compile(r"PVB|SGP|EVA|胶片", re.IGNORECASE)
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")


def is_spacer_segment(seg: str) -> bool:
    """配置按「+」切开之后的一段是不是中空层（2026-12-07 用户：「9mm的铝条氩气被识别成了单片玻璃，要知道不是所有带mm的
    都是玻璃」）。**判据只此一份**：报价拆层（`parse_layers`）、整理写产品名称（`sheet_facts`）、加工要求的叫法
    （`req_assemble`）、审单读配置（`glass_spec`）、录 ERP 认产品的层（`erp_api.match` / `new_product`）都调它。

    认：开头是厚度、紧跟 A / Ar；或括号外面写着间隔条与气体的字样（铝条、铝隔条、隔条、间隔条、暖边、铝框、中空层、氩气、
    氪气、空气、充气）；或「厚度 + 中空」（「9mm中空」，「中空玻璃」不算）。胶片那一段（PVB / SGP / EVA / 胶片）不算。
    写在括号里的「（充氩气）」常挂在最后一片玻璃后面说整块玻璃，括号里的字不当这一段是中空层。各家自己的代号
    （旗滨的「12Er」）由术语库先展开，这里不认。"""
    text = str(seg or "")
    if not text.strip() or _FILM_WORD_RE.search(text):
        return False
    if _SPACER_HEAD_RE.match(text) or _CAVITY_WORD_RE.match(text):
        return True
    return bool(_SPACER_WORD_RE.search(_PAREN_RE.sub("", text)))


# ---------------------------------------------------------------- 拆层（原 cost_model）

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
    #: 这一段写没写颜色（2026-12-04：没写的按本厂参数「没写颜色按」找原片那一类，缺省超白——用户 2026-10-25 说的行业缺省）
    glass_said: bool = False


@dataclass
class Film:
    thickness_mm: float
    kind: str                    # PVB / SGP
    origin: str = "国产"
    raw_text: str = ""
    #: 原件这一段写明的产地（「进口」「国产」；没写是空串）——流动价格表按它挑品牌（2026-12-04）
    origin_said: str = ""


@dataclass
class Spacer:
    mm: float
    raw_text: str = ""
    #: 充的气（2026-12-02）：「12Ar」「充氩气」→ "Ar"；没写是空串（2025 价格表第 14 页：充氩气另加）
    gas: str = ""
    #: 暖边间隔条（2026-12-02）：「暖边」→ "国产"，「进口暖边」→ "进口"；没写是空串
    warm: str = ""
    #: 哪一种间隔条（2026-12-04 流动价格表）：铝条 / 不锈钢 / 暖边，都没写是铝条
    kind: str = "铝条"
    #: 原件写明的间隔条产地（「进口暖边」→ 进口；没写是空串）
    origin: str = ""


@dataclass
class Layers:
    panes: list[Pane] = field(default_factory=list)
    films: list[Film] = field(default_factory=list)
    spacers: list[Spacer] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: 整条配置（与备注）里写着的几样（2026-12-02，2025 价格表）：进口结构胶、要抽真空、带料 / 来料加工
    sealant_import: bool = False
    vacuum: bool = False
    supplied: bool = False
    #: 原件写明的结构胶产地（2026-12-04）：「进口结构胶」→ 进口、「国产结构胶」→ 国产，没写是空串
    sealant_origin: str = ""


#: 充氩气、暖边、半弯钢这几样的认法（2026-12-02）
_GAS_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm)?\s*Ar|氩", re.IGNORECASE)
_SUPPLIED_HEAD_RE = re.compile(r"^\s*(?:带料|来料)(?:加工)?\s*[:：]?\s*")
_SEMI_RE = re.compile(r"半钢|半弯")


def spacer_extras(text: str) -> tuple[str, str]:
    """一段文字里写没写充氩、暖边：(gas, warm)。"""
    gas = "Ar" if _GAS_RE.search(text or "") else ""
    warm = ("进口" if "进口暖边" in text or "暖边（进口" in text or "暖边(进口" in text else "国产") \
        if "暖边" in (text or "") else ""
    return gas, warm


def _warm_origin(text: str) -> str:
    """暖边写明的产地：「进口暖边」「暖边（进口）」→ 进口，「国产暖边」→ 国产，没写是空串。"""
    t = str(text or "")
    if "进口暖边" in t or "暖边（进口" in t or "暖边(进口" in t:
        return "进口"
    if "国产暖边" in t or "暖边（国产" in t or "暖边(国产" in t:
        return "国产"
    return ""


def apply_words(layers: Layers, text: str) -> None:
    """整条配置或备注里写着的、管整块玻璃的几样，补到层上（只补，不撤）。

    - 「充氩气」「暖边」写在整条末尾或备注里（不在哪一道中空那一段里）：每一道中空都算（同均质写在末尾那条）；
    - 「进口结构胶」「抽真空」「带料 / 来料」：整块玻璃的事。
    """
    text = str(text or "")
    gas, warm = spacer_extras(text)
    # 哪一道中空自己那一段已经写了的，就是逐道写的（「12Ar暖边+12A铝条」），别把它推给另一道
    if gas and not any(s.gas for s in layers.spacers):
        for s in layers.spacers:
            s.gas = gas
    if warm and not any(s.warm for s in layers.spacers):
        for s in layers.spacers:
            s.warm = warm
            s.kind = "暖边"
            if not s.origin:
                s.origin = _warm_origin(text)
    # 整条或备注里写的「不锈钢间隔条」：每一道都算（同暖边那条）
    if re.search(r"不锈钢|钢间隔", text) and all(s.kind == "铝条" for s in layers.spacers):
        for s in layers.spacers:
            s.kind = "不锈钢"
    if "进口结构胶" in text:
        layers.sealant_import = True
        layers.sealant_origin = "进口"
    elif "国产结构胶" in text and not layers.sealant_origin:
        layers.sealant_origin = "国产"
    if "抽真空" in text:
        layers.vacuum = True
    if re.search(r"带料|来料", text):
        layers.supplied = True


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
    # 「带料15超白钢化」「来料加工：…」：开头那几个字不是层，拿掉再拆（是不是来料由 `apply_words` 照整条认，2026-12-02）
    text = _SUPPLIED_HEAD_RE.sub("", text)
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
            said = next((o for o in ("进口", "国产") if o in seg), "")
            out.films.append(Film(thick, kind, origin, seg, origin_said=said))
            continue
        if is_spacer_segment(seg):
            gas, warm = spacer_extras(seg)
            out.spacers.append(Spacer(thick, seg, gas=gas, warm=warm, kind=kind_of_spacer(seg),
                                      origin=_warm_origin(seg) or next((o for o in ("进口", "国产") if o in seg), "")))
            continue
        pane = Pane(thick, raw_text=seg)
        pane.glass = "超白" if "超白" in seg else "白玻"
        pane.glass_said = bool(re.search(r"超白|白玻|普白|普通白|浮法", seg))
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
        if _SEMI_RE.search(seg):
            # 「半弯钢」（半钢化的弯钢）2026-12-02 前只认连写的「半钢」，被静默当成全钢化弯钢算了价（信义报价单第 4 行）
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
    apply_words(out, whole)
    for p in out.panes:
        if p.coat == "?":
            out.problems.append(f"「{p.raw_text}」写了 Low-E/镀膜但没写单银还是双银，镀膜费差一档")
    return out
