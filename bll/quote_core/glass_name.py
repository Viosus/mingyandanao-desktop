"""读产品名称（玻璃配置）：切层、认层、读每一片——**判据只此一份**（2026-12-08，CLAUDE.md 铁律 14 第 2 条）。

由来：用户「我担心的是现在的工作流弱化了大模型语义理解的能力……有些低级的错误，比如不是玻璃的识别成玻璃，产品名称换个
顺序就读不懂了」。`tools/parser_probe.py` 量出来，同一件事原先有五六份各写各的判法：报价 `layers.parse_layers` 只认「+」、
要求每段厚度打头；审单 `glass_spec.read` 在它前面补了 NFKC、「/」、中空层写成字三样；转合同 `sheet_facts` 另有一套
（认「-」「/」「（全超白）」「L0W-E」，不认「12mmA」「12mm氩气」）……换个写法出错 20%～40%，最凶的几种一个毛病都不报
（报价把 `6＋12A＋6` 读成一片 6mm 白玻）；也没有一处判过「这一段是不是玻璃」（`3mm铝单板` 按 3mm 白玻算价）。
现在报价、审单、转合同、工艺审核、录 ERP 都从这里读，各自只把结果换成自己要的样子。

一、切层（`layer_text` / `split_top`，原 `sheet_facts` 那一套原样搬来）
- 层与层之间「+ ＋ / ／ - －」都是分隔；括号里的不切；膜系号里的「-」（`QDE11-58`）不切；「10*2」不切。
- 把几层括在一起的括号去掉（`(6+1.52PVB+6)+12A+6`）；抄成「low*e」的写回「low-e」。

二、认层（`segment_kind`）：一段是哪一种，先后固定
1. 中空层（`is_spacer_segment`，原 `layers.is_spacer_segment` 搬来）：开头厚度紧跟 A / Ar（`12A` `12Ar` `12ar` `12mmA`）、
   括号外写着间隔条 / 气体的字（铝条、暖边、氩气、空气…）、「厚度 + 中空」。胶片那一段不算。
2. 胶片：写着 PVB / SGP / EVA / 胶片（在哪个位置都算：`1.52PVB` `PVB1.52`），或只写了胶片颜色（`15+瓷白+15` 的「瓷白」），
   或没写名字、厚度是 0.38 / 0.89 的整数倍又不是整数、没有玻璃字样（`/3.04mm透明/`）。
3. **不是玻璃**：写着铝单板、石材、亚克力、副框、木箱这类材料或东西（`NON_GLASS_RE`），哪怕前面有厚度。
4. 玻璃：有一个厚度（带 mm / 厘 / 毫米的数，没单位就取那个数），厚度前面只许是认得的玻璃字样（`超白12mm钢化` 也是一片），
   厚度不超过 60mm；`HS8` `TP15` 这种钢化代号打头的也是。
5. 别的：有数字的记成「认不出」（`125R`），没数字的当闲字（不当一层）。

三、读每一片（`read_pane`）**按属性取，不按位置取**：颜色、镀膜（单 / 双 / 三 / 无银、Low-E、镀膜）、钢化程度
（钢化 / 半钢化 / 不钢化，`HS` `TP` 代号）、弯、均质、防火、彩釉在这一段任何位置出现都认。

四、整块的字样（`parse`）：开头的「中空玻璃：」、末尾的「…钢化中空玻璃」「（全超白）」「双超白」、另起一截的「三玻两腔
中空钢化超白玻璃」、最后一片后面的「(暖边)」作用到每一片 / 每一个中空层，不当成一片。两片玻璃中间认不出的那一层，在没有
胶片的中空玻璃里数腔数时当中空层（`cavities`，11-02 拍过：那一层写的是什么照旧不猜）。

**拆不出就说拆不出**：认不出的、不是玻璃的、一片玻璃都没有的，都记进 `problems`，调用方照实说，不许整串当一片。
各家自己的代号（「5G」「6C」「12Er」）这里不猜，由术语库（`bll/terms`）先展开、或本厂写法规则先换。

纯标准库（这个包要原样带到销售服务端）。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 一、切层

#: 层与层之间写成「-」的（「8low*e+8夹胶-12Ar-12钢化夹胶中空」，比对组订单组1；「6-12A-6」）。只认「后面紧跟着下一层的
#: 厚度」的那一种；「-」前面是膜系号（「QDE11-58」「XETN-0080」）的不归这里（`layer_text`）
_LAYER_DASH_RE = re.compile(
    r"(?<=[^\s.(（+＋/／\-－])\s*[-－]\s*"
    r"(?=\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米|厘)?\s*"
    r"(?:[Aa][Rr]|[Pp][Vv][Bb]|[Ss][Gg][Pp]|[Ee][Vv][Aa]|[Ll][Oo0][Ww]|[A-Za-z](?![A-Za-z])|[一-鿿]|[(（]|[-－]|$|[+＋/／]))")
#: 「-」前面那一截：膜系号这种「几个字母 + 数字」的、或结尾是一串字母而不是一层结尾（Ar、PVB…）的，不当分隔
_CODE_BEFORE_RE = re.compile(r"[A-Za-z]{2,}\d+(?:\.\d+)?\s*$")
_LETTERS_BEFORE_RE = re.compile(r"([A-Za-z]{2,})\s*$")
_LAYER_END_LETTERS = {"AR", "PVB", "SGP", "EVA", "LOWE"}
#: 抄字时「low-e」的横抄成了「*」（订单组1 的单据图片抄回来是「8low*e」）
_LOW_STAR_RE = re.compile(r"([Ll][Oo][Ww])\s*[*＊]\s*([Ee])(?![A-Za-z])")
#: 层与层之间写成「/」的：后面紧跟着下一层的厚度才算（「PVB/SGP」这种不动）
_LAYER_SLASH_RE = re.compile(r"\s*[/／]\s*(?=\d)")


def split_top(text: str) -> list[str]:
    """按括号外的「+」「/」切成一层一层（括号里的「/」不算分隔）。分隔符写回什么由调用方定，这里只切。"""
    parts, depth, cur = [], 0, []
    for ch in str(text or ""):
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in "+＋/／" and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return parts


def seps_top(text: str) -> list[str]:
    """`split_top` 切开的那几处原来是哪个分隔符（写回原样时用）。"""
    out, depth = [], 0
    for ch in str(text or ""):
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in "+＋/／" and depth == 0:
            out.append("+" if ch in "+＋" else "/")
    return out


def _unwrap_groups(text: str) -> str:
    """括号外面那一层、把几层括在一起的括号去掉（「(6+1.52PVB+6)+12A+6」写「6+1.52PVB+6+12A+6」，2026-11-14 用户拍板）。
    只认里面有「+」「/」「-」分层、以厚度开头的那一种；「(结)」「(透明)」「(半钢)」这种括号说明一个不动。"""
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "(（":
            depth, j = 0, i
            while j < n:
                if text[j] in "(（":
                    depth += 1
                elif text[j] in ")）":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                out.append(text[i:])
                break
            inner = text[i + 1:j]
            if re.match(r"\s*\d", inner) and (len(split_top(inner)) > 1 or _LAYER_DASH_RE.search(inner)):
                out.append(_unwrap_groups(inner.strip()))
            else:
                out.append(text[i:j + 1])
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _slash_to_plus(text: str) -> str:
    """括号外、层与层之间的「/」写成「+」（括号里的「/」不动）。"""
    depth, at = 0, []
    for ch in text:
        at.append(depth)
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
    out, last = [], 0
    for m in _LAYER_SLASH_RE.finditer(text):
        slash = m.start() + next(k for k, ch in enumerate(m.group()) if ch in "/／")
        if at[slash] or not text[:m.start()].strip():
            continue
        out.append(text[last:m.start()] + "+")
        last = m.end()
    return "".join(out) + text[last:]


def layer_text(config: str) -> str:
    """层与层之间的「-」「/」写成「+」、「low*e」写回「low-e」、把几层括在一起的括号去掉（括号里的说明不动）。
    别的一个字不动（写产品名称的那一侧要照原样写回）。"""
    text = _LOW_STAR_RE.sub(r"\1-\2", str(config or ""))
    text = _slash_to_plus(_unwrap_groups(text))
    depth, at = 0, []
    for ch in text:
        at.append(depth)
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
    out, last = [], 0
    for m in _LAYER_DASH_RE.finditer(text):
        dash = m.start() + next(k for k, ch in enumerate(m.group()) if ch in "-－")
        if at[dash]:
            continue
        before = text[:m.start()]
        run = _LETTERS_BEFORE_RE.search(before)
        if _CODE_BEFORE_RE.search(before) or (run and run.group(1).upper() not in _LAYER_END_LETTERS):
            continue
        out.append(text[last:m.start()] + "+")
        last = m.end()
    return "".join(out) + text[last:]


def split_prefix(config: str) -> tuple[str, str, str]:
    """开头说整块玻璃品种的字样（「中空玻璃：6+12A+6」「超白钢化夹胶玻璃 8+1.52PVB+8」）：回 (去掉之后的那一串, 颜色, 钢化程度)；
    没有回 (原样, "", "")。别的一个字不动。"""
    text = str(config or "")
    m = _PREFIX_RE.match(_nfkc(text))
    if not m or m.end() >= len(text):
        return text, "", ""
    word = m.group(1)
    color = _color_word("超白" if "超白" in word else "白玻") if ("超白" in word or "白玻" in word) else ""
    temper = _temper_word(word) if "钢化" in word else ""
    return text[m.end():], color, temper  # 品种字样里只有汉字、字母、冒号、空格，NFKC 前后一样长


def body(config: str) -> str:
    """去掉开头说整块玻璃品种的字样之后的那一串（`split_prefix`）。"""
    return split_prefix(config)[0]


def lead_thickness(seg: str) -> str:
    """一片玻璃的厚度写在颜色 / 钢化程度后面的（「超白12mm钢化」「Low-E6mm超白钢化」）：把厚度连同单位挪到最前面
    （「12mm超白钢化」），别的字照原先后；厚度本来就打头、或这一段不是一片玻璃的，原样回。"""
    text = _nfkc(seg)
    if _TEMPER_CODE_HEAD_RE.match(text):
        return str(seg or "")
    t = thickness_of(text)
    if t is None or not text[:t[2]].strip():
        return str(seg or "")
    lead = re.match(r"\s*", text).group(0)
    return lead + text[t[2]:t[3]] + text[len(lead):t[2]] + text[t[3]:]


def layers_of(config: str) -> list[str]:
    """切好的一层一层（`layer_text` 之后按括号外的「+」切，各项去掉首尾空白，空项不要）。"""
    return [p.strip() for p in split_top(layer_text(config)) if p.strip()]


# ---------------------------------------------------------------- 二、认层

def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


#: 开头是厚度、后面紧跟 A / Ar（「12A」「16Ar」「9ar」「12 mm A」）
_SPACER_HEAD_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米)?\s*(?:Ar|AR|aR|ar|A|a)(?![A-Za-z])")
#: 这一段里写着间隔条或气体（括号外面的字）：「9mm铝条氩气」「12mm暖边」「16中空层」
_SPACER_WORD_RE = re.compile(r"铝条|铝隔条|隔条|间隔条|暖边|铝框|中空层|氩气|氪气|空气|充气|惰性气")
#: 「9mm中空」：厚度后面接「中空」（「中空玻璃」是整块玻璃的品种，不是一层）
_CAVITY_WORD_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米)?\s*中空(?!玻璃)")
#: 胶片
_FILM_WORD_RE = re.compile(r"PVB|SGP|EVA|胶片", re.IGNORECASE)
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")


def is_spacer_segment(seg: str) -> bool:
    """一层是不是中空层（2026-12-07 用户：「9mm的铝条氩气被识别成了单片玻璃，要知道不是所有带mm的都是玻璃」）。

    认：开头是厚度、紧跟 A / Ar；或括号外面写着间隔条与气体的字样（铝条、铝隔条、隔条、间隔条、暖边、铝框、中空层、氩气、
    氪气、空气、充气）；或「厚度 + 中空」（「9mm中空」，「中空玻璃」不算）。胶片那一段（PVB / SGP / EVA / 胶片）不算。
    写在括号里的「（充氩气）」常挂在最后一片玻璃后面说整块玻璃，括号里的字不当这一段是中空层。"""
    text = _nfkc(seg)
    if not text.strip() or _FILM_WORD_RE.search(text):
        return False
    if _SPACER_HEAD_RE.match(text) or _CAVITY_WORD_RE.match(text):
        return True
    return bool(_SPACER_WORD_RE.search(_PAREN_RE.sub("", text)))


#: 夹胶里只写了胶片颜色的一层（「15+瓷白+15」里的「瓷白」）
_FILM_COLOR_ONLY_RE = re.compile(r"^\s*(瓷白|乳白|彩色|透明|磨砂|灰色|茶色|蓝色|绿色|白色|黑色)\s*$")
#: 胶片的两种规格（毫米）：PVB 一层 0.38、SGP 一层 0.89
_FILM_STEPS = (0.38, 0.89)
_FILM_MAX_MM = 6.0
#: 一段里有这些字就是一片玻璃，不当没写名字的胶片
_PANE_WORD_RE = re.compile(r"玻|钢|超白|浮法|原片|镀膜|low|l0w", re.IGNORECASE)


def is_film_segment(seg: str) -> bool:
    """一层是胶片：写了 PVB / SGP / EVA / 胶片，或只写了胶片的颜色。没写名字的胶片另由 `unnamed_film` 认。"""
    text = _nfkc(seg)
    return bool(_FILM_WORD_RE.search(text) or _FILM_COLOR_ONLY_RE.match(text))


def unnamed_film(seg: str) -> bool:
    """没写名字的胶片（「3.04mm透明」）：厚度是胶片规格的整数倍、不是整数、没有玻璃的字。"""
    text = _nfkc(seg)
    if _PANE_WORD_RE.search(text):
        return False
    t = thickness_of(text)
    if t is None:
        return False
    value = t[0]
    if value <= 0 or value > _FILM_MAX_MM or float(value).is_integer():
        return False
    return any(abs(value / step - round(value / step)) < 0.02 and round(value / step) >= 1 for step in _FILM_STEPS)


#: 不是玻璃的材料与东西（2026-12-08，`tools/parser_probe.py` 量出来「数字 + mm + 材料」原先一律当成一片玻璃）。
#: 行业通用的叫法；「不锈钢间隔条」是中空层（中空层先认），「防火玻璃」「玻璃门」照旧是玻璃（这里只收不是玻璃的）
NON_GLASS_RE = re.compile(
    r"铝单板|铝板|铝塑板|蜂窝铝|蜂窝板|铝型材|型材|铝合金|铝方通|不锈钢(?!间隔|条)|镀锌|钢板|钢管|方管|角钢|槽钢|"
    r"石材|花岗岩|大理石|岩板|瓷砖|亚克力|有机玻璃|耐力板|阳光板|PC板|防火板|木工板|木板|胶合板|密度板|岩棉|保温板|"
    r"副框|附框|门夹|地弹簧|拉手|合页|五金|胶条|密封胶|木箱|铁架|运费|安装费|包装费")


def non_glass_word(seg: str) -> str:
    """一层里写着的「不是玻璃」的字（铝单板、石材、副框…）；没有回空串。"""
    m = NON_GLASS_RE.search(_PAREN_RE.sub("", _nfkc(seg)))
    return m.group(0) if m else ""


#: 厚度：数 + 可有可无的单位。前面不许紧挨字母或数字（「L0W-E」里的 0、「QDE11」里的 11 不是厚度）
_THICK_RE = re.compile(r"(?<![\dA-Za-z.])(\d+(?:\.\d+)?)(?![\d.])\s*(mm|MM|㎜|毫米|厘)?")
#: 一段里的每一个数（找厚度时逐个看它前面是不是只有认得的玻璃字样）
_ANY_NUM_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])\s*(mm|MM|㎜|毫米|厘)?")
#: 数前面紧挨着的是「Low-E」的 E（「Low-E6mm」）
_LOWE_END_RE = re.compile(r"[Ll][Oo0][Ww]\s*-?\s*[Ee]\s*$")
#: 紧跟在钢化代号后面的厚度
_NUM_AT_RE = re.compile(r"(\d+(?:\.\d+)?)(?![\d.])\s*(mm|MM|㎜|毫米|厘)?")
#: 钢化代号打头（「HS8」「TP15mm厚」「FT 6」）
_TEMPER_CODE_HEAD_RE = re.compile(r"^\s*(HS|TP|FT|hs|tp|ft)\s*(?=\d)")
#: 厚度前面只许出现的字（「超白12mm钢化」「钢化12mm超白」「Low-E 6mm」）
_PANE_PREFIX_RE = re.compile(
    r"^(?:\s|超白|白玻|普白|浮法白|浮法|普通白|[茶灰蓝绿欧金黑]{1,2}色?|(?:半弯|弯半|弯|半|全)?钢化|弯钢|半钢|钢|不钢化?|"
    r"(?:双银|单银|三银|无银)|[Ll][Oo0][Ww]\s*-?\s*[Ee]|镀膜|均质|防火|夹层|夹胶|中空)*$")
#: 一片玻璃最厚也到不了这个数（毫米）；读出来超过它，读的就不是一片玻璃（多半是尺寸或型号）
MAX_PANE_MM = 60.0


def thickness_of(seg: str):
    """一层的厚度：(数, 原文, 起, 止)；读不出回 None。钢化代号打头的跳过代号；厚度前面有认不得的字也回 None。"""
    text = _nfkc(seg)
    code = _TEMPER_CODE_HEAD_RE.match(text)
    if code:
        m = _NUM_AT_RE.match(text, code.end())
        return (float(m.group(1)), m.group(1), m.start(1), m.end()) if m else None
    for m in _ANY_NUM_RE.finditer(text):
        before = text[:m.start()]
        if before and before[-1].isascii() and before[-1].isalpha() and not _LOWE_END_RE.search(before):
            continue                    # 「L0W-E」里的 0、「QDE11」里的 11：紧挨字母的数不是厚度
        return (float(m.group(1)), m.group(1), m.start(1), m.end()) if _PANE_PREFIX_RE.match(before) else None
    return None


#: 一层里几片连着写的（「10*2」「6×2」）；膜系号里的「11-58」不算（前面紧挨字母）
_JOINED_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?\s*[-－*×xX]\s*\d")


def segment_kind(seg: str) -> str:
    """一层是哪一种：spacer / film / other（不是玻璃）/ pane / unknown（有数字、认不出）/ noise（没数字的闲字）。"""
    text = _nfkc(seg).strip()
    if not text:
        return "noise"
    if is_spacer_segment(text):
        return "spacer"
    if is_film_segment(text):
        return "film"
    if non_glass_word(text):
        return "other"
    if _JOINED_RE.search(text):
        return "unknown"                          # 「10*2」：几片连着写，认不出是哪一片
    t = thickness_of(text)
    if t is not None and 0 < t[0] <= MAX_PANE_MM:
        return "film" if unnamed_film(text) else "pane"
    return "unknown" if re.search(r"\d", text) else "noise"


# ---------------------------------------------------------------- 三、读每一片

_COAT_RE = re.compile(r"三银|双银|单银|无银")
_LOWE_RE = re.compile(r"[Ll][Oo0][Ww]\s*-?\s*[Ee]")
_COLOR_RE = re.compile(r"超白|白玻|普白|浮法白|普通白|浮法|([茶灰蓝绿欧金黑])色?")
_NOT_TEMPERED_RE = re.compile(r"(?:不|非|未|无需|免)\s*钢")
_FILM_COLOR_RE = re.compile(r"(透明|白色|黑色|茶色|瓷白|浅灰|灰色|蓝色|绿色|乳白)")
_ORIGIN_RE = re.compile(r"进口|国产")


@dataclass
class Layer:
    kind: str                     # pane / film / spacer / other / unknown
    raw: str                      # 这一层原样（`layer_text` 切出来的那一截，去掉首尾空白）
    thickness: float | None = None
    thick_text: str = ""          # 厚度原文（「12」「1.52」）
    # 玻璃
    color: str = ""               # 超白 / 白玻 / 茶色… ；没写是空串
    coat: str = ""                # 三银 / 双银 / 单银 / 无银 / Low-E（没写几银）/ 镀膜（不是 Low-E 的镀膜）/ ""
    temper: str = ""              # 钢化 / 半钢化 / 不钢化 / ""
    temper_code: str = ""         # HS / TP / FT（图纸上的钢化代号）
    #: 厚度后面紧跟的字母代号（「6C」的 C、「5G」的 G、「8XETN0080」的 XETN）：各家自己的记法，这里不猜是什么意思
    #: （术语库或本厂写法规则先展开）；写产品名称的那一侧见到它就不改写这一片
    code: str = ""
    bend: str = ""                # 正弯 / 反弯 / ""
    soak: bool = False
    fire: bool = False
    glaze: bool = False
    # 胶片
    film: str = ""                # PVB / SGP / EVA / ""（没写名字）
    film_color: str = ""
    origin: str = ""              # 进口 / 国产 / ""（没写）
    # 中空层
    gas: str = ""                 # Ar / ""
    # 不是玻璃
    material: str = ""


def read_pane(seg: str) -> Layer:
    """读一片玻璃：厚度与各样工艺，**在这一段任何位置出现都认**。"""
    text = _nfkc(seg).strip()
    out = Layer("pane", str(seg or "").strip())
    t = thickness_of(text)
    if t is not None:
        out.thickness, out.thick_text = t[0], t[1]
        letters = re.match(r"\s*([A-Za-z]+)", text[t[3]:])
        if letters and not re.match(r"\s*[Ll][Oo0][Ww]", text[t[3]:]):
            out.code = letters.group(1)
    code = _TEMPER_CODE_HEAD_RE.match(text)
    if code:
        out.temper_code = code.group(1).upper()
    m = _COLOR_RE.search(text)
    if m:
        word = m.group(0)
        out.color = "超白" if word == "超白" else ("白玻" if word in ("白玻", "普白", "浮法白", "普通白", "浮法")
                                                 else word)
    c = _COAT_RE.search(text)
    if c:
        out.coat = c.group(0)
    elif _LOWE_RE.search(text):
        out.coat = "Low-E"
    elif "镀膜" in text:
        out.coat = "镀膜"
    if "半钢" in text or "半弯钢" in text or "弯半钢" in text:
        out.temper = "半钢化"
    elif _NOT_TEMPERED_RE.search(text):
        out.temper = "不钢化"
    elif "钢" in text:
        out.temper = "钢化"
    elif out.temper_code:
        out.temper = "半钢化" if out.temper_code == "HS" else "钢化"
    if "反弯" in text:
        out.bend = "反弯"
    elif "正弯" in text or "弯钢" in text or "弯半钢" in text:
        out.bend = "正弯"
    out.soak = "均质" in text
    out.fire = "防火" in text
    out.glaze = "彩釉" in text
    return out


def read_film(seg: str) -> Layer:
    text = _nfkc(seg).strip()
    out = Layer("film", str(seg or "").strip())
    t = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])", text)
    if t:
        out.thickness, out.thick_text = float(t.group(1)), t.group(1)
    m = re.search(r"PVB|SGP|EVA", text, re.IGNORECASE)
    out.film = m.group(0).upper() if m else ""
    fc = _FILM_COLOR_RE.search(text)
    out.film_color = fc.group(1) if fc else ""
    o = _ORIGIN_RE.search(text)
    out.origin = o.group(0) if o else ""
    return out


def read_spacer(seg: str) -> Layer:
    text = _nfkc(seg).strip()
    out = Layer("spacer", str(seg or "").strip())
    t = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])", text)
    if t:
        out.thickness, out.thick_text = float(t.group(1)), t.group(1)
    if re.search(r"^\s*\d+(?:\.\d+)?\s*(?:mm)?\s*Ar", text, re.IGNORECASE) or "氩" in text:
        out.gas = "Ar"
    o = _ORIGIN_RE.search(text)
    out.origin = o.group(0) if o else ""
    return out


def read_parts(parts: list[str]) -> list[Layer]:
    """切好的几层各读一遍（照先后，一层对一层，不丢闲字——写回原样的那一侧要按下标对得上）。"""
    return [read_layer(p) for p in parts]


def read_layer(seg: str) -> Layer:
    kind = segment_kind(seg)
    if kind == "pane":
        return read_pane(seg)
    if kind == "film":
        return read_film(seg)
    if kind == "spacer":
        return read_spacer(seg)
    out = Layer(kind, str(seg or "").strip())
    if kind == "other":
        out.material = non_glass_word(seg)
    return out


# ---------------------------------------------------------------- 四、整块的字样

#: 开头的品种字样（「中空玻璃：6+12A+6」「钢化夹胶玻璃:」）
_PREFIX_RE = re.compile(r"^\s*((?:[单双三四]玻)?(?:[单一双两二三]腔)?(?:半?钢化|超白|白玻|中空|夹胶|夹层|Low-?E|low-?e)*玻璃)"
                        r"(?:\s*[:：]\s*|\s+(?=\d))")
#: 整个配置末尾说每一片颜色的「（全超白）」「全白玻」
ALL_COLOR_RE = re.compile(r"\s*[(（]?\s*全\s*(超白|白玻|普白|白)\s*[)）]?\s*$")
#: 另起一截说整块玻璃的品种（「…\n三玻两腔中空钢化超白玻璃」，2026-10-27 比对组组8）
_DESC_TAIL_RE = re.compile(r"(\s*)((?:[单双三四]玻)?(?:[单一双两二三]腔)?(?:中空|夹胶|夹层|半?钢化|超白|白玻|普白)+玻璃)\s*$")
#: 最后一片后面括着的「(暖边)」：说的是中空层用暖边
_WARM_TAIL_RE = re.compile(r"\s*[(（]\s*暖边\s*[)）]\s*$")
#: 最后一片后面的品种字样（「6+12A+6钢化中空玻璃」「…+12钢化夹胶中空」）：钢化程度说的是每一片
CATEGORY_TAIL_RE = re.compile(r"(弯?半?钢化)((?:(?:夹胶|夹层)(?:中空)?|夹中空|中空)(?:玻璃)?)\s*$")
#: 品种字样写在钢化程度前面（「6Low-E+12A+6中空钢化玻璃」，2026-12-13 一份总包提料单的窗玻璃写法）：钢化程度同上说的是每一片。
#: 原先没有这一条，「6中空钢化玻璃」被 `_CAVITY_WORD_RE` 当成 6mm 的中空层，整块读成一片玻璃两个中空层
#: 后面还括着一句说明的（同一格下一行「(色号：…)」）一起认，那句说明说的是整块玻璃、不是这一片
CATEGORY_TAIL_REV_RE = re.compile(r"((?:(?:夹胶|夹层)(?:中空)?|夹中空|中空))(弯?半?钢化)(?:玻璃)?\s*(?:[（(][^()（）]*[)）]\s*)?$")
#: 最后一片后面的「双超白」「全超白（钢化）」：说的是每一片的颜色
SPREAD_COLOR_RE = re.compile(r"(双|全)\s*(超白|白玻|普白)\s*(半?钢化?)?\s*(?:夹胶|夹层|中空|玻璃)*\s*$")
#: 品种字样前面那一片只写了厚度、颜色、钢化程度（「12超白钢化」）
_COLOR_ONLY_TAIL_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米|厘)?\s*(超白|白玻)\s*(?:弯?半?钢化)?\s*$")
#: 末尾只是整块玻璃的品种字样（没有钢化程度、颜色）
_CATEGORY_ONLY_TAIL_RE = re.compile(r"(?<=[)）\d\w])(?<!钢化)(?<!钢)\s*(?:夹层|夹胶|中空){1,3}玻璃\s*$")
#: 末尾括号里说整块玻璃的字样（括号里有「玻璃」）
_DESC_PAREN_RE = re.compile(r"[(（]\s*([^()（）]*玻璃)\s*[)）]\s*$")
#: 带料 / 来料开头那几个字不是层
_SUPPLIED_HEAD_RE = re.compile(r"^\s*(?:带料|来料)(?:加工)?\s*[:：]?\s*")


def _color_word(word: str) -> str:
    return "超白" if word == "超白" else "白玻"


def _temper_word(word: str) -> str:
    return "半钢化" if "半" in word else "钢化"


@dataclass
class GlassName:
    text: str                                   # 交进来的原样
    layers: list[Layer] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: 整块的字样读出来的（作用到每一片 / 每一个中空层）
    all_color: str = ""
    all_temper: str = ""
    warm_all: bool = False
    #: 两片玻璃中间认不出、在中空玻璃里当中空层数的那几层（`layers` 里的下标）
    cavities: set[int] = field(default_factory=set)

    def of(self, kind: str) -> list[Layer]:
        return [x for x in self.layers if x.kind == kind]

    @property
    def panes(self) -> list[Layer]:
        return self.of("pane")

    @property
    def films(self) -> list[Layer]:
        return self.of("film")

    @property
    def spacers(self) -> list[Layer]:
        return self.of("spacer")

    @property
    def not_glass(self) -> str:
        """这一行不是玻璃时，写着的那个东西（「铝单板」）；是玻璃回空串。"""
        other = self.of("other")
        return other[0].material if other else ""

    @property
    def unknown(self) -> list[Layer]:
        return [x for i, x in enumerate(self.layers) if x.kind == "unknown" and i not in self.cavities]

    @property
    def readable(self) -> bool:
        """读得全：至少一片玻璃、没有不是玻璃的、没有认不出的（中空玻璃里当中空层数的那一层不算认不出）。"""
        return bool(self.panes) and not self.not_glass and not self.unknown

    @property
    def gap_count(self) -> int:
        return len(self.spacers) + len(self.cavities)

    @property
    def insulated(self) -> bool:
        return self.gap_count > 0

    @property
    def laminated(self) -> bool:
        return bool(self.films)


def cavities_of(layers: list[Layer], whole: str) -> set[int]:
    """两片玻璃中间认不出的那一层，在数「几玻几腔」时当中空层的那几个下标（2026-11-02 比对组组10「…+125R+…」）。三样都成立才当：
    一片玻璃隔一层的样子、认不出的那一层夹在两片中间；整块一个胶片、夹胶的字样都没有；另有一层认得出的中空层。"""
    if len(layers) % 2 != 1 or len(layers) < 3:
        return set()
    if any(x.kind == "film" for x in layers) or re.search(r"夹胶|夹层|胶片|PVB|SGP|EVA", whole, re.IGNORECASE):
        return set()
    if not all(x.kind == "pane" for x in layers[0::2]):
        return set()
    gaps = [i for i in range(1, len(layers), 2) if layers[i].kind == "spacer"]
    unknown = [i for i in range(1, len(layers), 2) if layers[i].kind == "unknown"]
    if any(layers[i].kind not in ("spacer", "unknown") for i in range(1, len(layers), 2)):
        return set()
    if not gaps or not unknown or any(re.search(r"\d\s*[*×xX]\s*\d", layers[i].raw) for i in unknown):
        return set()
    return set(unknown)


def parse(config: str) -> GlassName:
    """读一条产品名称（玻璃配置）。读不全的记进 `problems`，不猜。"""
    raw = str(config or "")
    out = GlassName(text=raw)
    text = _nfkc(raw).strip()
    text = _LOW_STAR_RE.sub(r"\1-\2", text)
    text = _SUPPLIED_HEAD_RE.sub("", text)
    if not text:
        out.problems.append("没写玻璃配置")
        return out
    whole = text
    text, out.all_color, out.all_temper = split_prefix(text)
    # 末尾只是整块玻璃的品种（「…（全超白）夹层中空玻璃」）：不是哪一片的，拿掉
    sfx = _CATEGORY_ONLY_TAIL_RE.search(text)
    if sfx and sfx.start() > 0 and len(split_top(layer_text(text[:sfx.start()]))) >= 2:
        text = text[:sfx.start()].rstrip()
    # 末尾括号里说整块玻璃的（「8钢化+1.52PVB+8钢化（全超白夹层玻璃）」）：颜色、钢化程度说的是每一片
    dp = _DESC_PAREN_RE.search(text)
    if dp and dp.start() > 0 and len(split_top(layer_text(text[:dp.start()]))) >= 2:
        words = dp.group(1)
        if "超白" in words or "白玻" in words:
            out.all_color = _color_word("超白" if "超白" in words else "白玻")
        if "钢化" in words:
            out.all_temper = _temper_word(words)
    m = ALL_COLOR_RE.search(text)
    if m and m.start() > 0:
        out.all_color = _color_word(m.group(1))
        text = text[:m.start()].rstrip()
    d = _DESC_TAIL_RE.search(text)
    if d and d.start(2) > 0 and (d.group(1) or re.match(r"[单双三四]玻", d.group(2))) \
            and len(split_top(text[:d.start()])) >= 2:
        tail = d.group(2)
        if "钢化" in tail:
            out.all_temper = out.all_temper or _temper_word(tail)
        if "超白" in tail or "白玻" in tail or "普白" in tail:
            out.all_color = out.all_color or _color_word("超白" if "超白" in tail else "白玻")
        text = text[:d.start()].rstrip()
    w = _WARM_TAIL_RE.search(text)
    if w and len(split_top(text[:w.start()])) >= 3:
        out.warm_all = True
        text = text[:w.start()]
    parts = layers_of(text)
    if parts:
        last = parts[-1]
        cat = CATEGORY_TAIL_RE.search(last)
        rev = None if cat else CATEGORY_TAIL_REV_RE.search(last)
        if rev and len(parts) > 1 and rev.start() > 0:
            out.all_temper = out.all_temper or _temper_word(rev.group(2))
            parts[-1] = last[:rev.start()].rstrip()
        if cat and len(parts) > 1 and cat.start() > 0:
            out.all_temper = out.all_temper or _temper_word(cat.group(1))
            parts[-1] = last[:cat.start(2)].rstrip()
            # 「12+12AR+12超白钢化中空玻璃」：品种字样前面那一片只写了颜色与钢化程度、别的玻璃一片都没写颜色的，
            # 那个颜色说的是整块玻璃（2026-11-01 比对组组10，员工每一片都写超白）
            lm = _COLOR_ONLY_TAIL_RE.match(_nfkc(parts[-1]))
            if lm and not out.all_color and not any(
                    _COLOR_RE.search(_nfkc(p)) for p in parts[:-1] if segment_kind(p) == "pane"):
                out.all_color = _color_word(lm.group(1))
        sm = SPREAD_COLOR_RE.search(parts[-1])
        if sm and sm.start() > 0 and len(parts) > 1:
            out.all_color = out.all_color or _color_word(sm.group(2))
            if sm.group(3):
                out.all_temper = out.all_temper or _temper_word(sm.group(3))
            parts[-1] = parts[-1][:sm.start()].rstrip()
        # 只剩品种字样的最后一截（「6+12A+6 中空玻璃」）不是一层
        if len(parts) > 1 and re.fullmatch(r"\s*(?:半?钢化)?(?:中空|夹胶|夹层)*玻璃\s*", parts[-1]):
            parts = parts[:-1]
    out.layers = [read_layer(p) for p in parts]
    out.layers = [x for x in out.layers if x.kind != "noise"]
    # 没写名字的胶片只在玻璃还剩两片以上时才算（不然整串只是一片玻璃）
    if sum(1 for x in out.layers if x.kind == "pane") < 2:
        out.layers = [read_pane(x.raw) if x.kind == "film" and not _FILM_WORD_RE.search(_nfkc(x.raw))
                      and not _FILM_COLOR_ONLY_RE.match(_nfkc(x.raw)) else x for x in out.layers]
    for x in out.panes:
        if not x.color and out.all_color:
            x.color = out.all_color
    body = out.panes[:-1]
    if out.all_temper and not any(p.temper for p in body):
        for p in out.panes:
            if not p.temper:
                p.temper = out.all_temper
    for word, attr in (("均质", "soak"), ("防火", "fire")):
        if word in whole and not any(getattr(p, attr) for p in body):
            for p in out.panes:
                setattr(p, attr, True)
    if ("反弯" in whole or "正弯" in whole or "弯钢" in whole) and not any(p.bend for p in body):
        direction = "反弯" if "反弯" in whole else "正弯"
        for p in out.panes:
            p.bend = p.bend or direction
    if "氩" in whole:
        for s in out.spacers:
            s.gas = "Ar"
    out.cavities = cavities_of(out.layers, whole)
    for x in out.layers:
        if x.kind == "other":
            out.problems.append(f"「{x.raw}」不是玻璃（{x.material}）")
    for i, x in enumerate(out.layers):
        if x.kind == "unknown" and i not in out.cavities:
            out.problems.append(f"认不出「{x.raw}」是哪一层")
    if not out.panes and not out.of("other"):
        out.problems.append("读不出任何一片玻璃")
    return out


# ---------------------------------------------------------------- 结构

_CN_COUNT = {2: "两", 3: "三", 4: "四", 5: "五"}


def structure_label(name: GlassName) -> str:
    """几片几腔的叫法：三片玻璃两个中空层、中间没有胶片的写「三玻两腔」（四片三腔同理）；两片的、带夹胶的回空串。"""
    if not name.readable or name.films:
        return ""
    panes, gaps = len(name.panes), name.gap_count
    if panes < 3 or gaps != panes - 1 or panes not in _CN_COUNT or gaps not in _CN_COUNT:
        return ""
    return f"{_CN_COUNT[panes]}玻{_CN_COUNT[gaps]}腔"


def kind_label(name: GlassName) -> str:
    """这一种玻璃叫什么（只看几片、几层胶片、几个中空层）：夹层中空玻璃 / 三玻两腔中空玻璃 / 中空玻璃 / 夹胶玻璃 / 单片玻璃；
    没有一片玻璃、或不是玻璃回空串。"""
    if not name.panes or name.not_glass:
        return ""
    if name.insulated and name.films:
        return "夹层中空玻璃"
    if name.insulated:
        label = structure_label(name)
        return f"{label}中空玻璃" if label else "中空玻璃"
    if name.films:
        return "夹胶玻璃"
    return "单片玻璃"


__all__ = ["GlassName", "Layer", "MAX_PANE_MM", "NON_GLASS_RE", "body", "cavities_of", "is_film_segment", "lead_thickness",
           "read_parts", "split_prefix", "is_spacer_segment", "kind_label",
           "layer_text", "layers_of", "non_glass_word", "parse", "read_layer", "read_pane", "segment_kind", "seps_top",
           "split_top", "structure_label", "thickness_of", "unnamed_film"]
