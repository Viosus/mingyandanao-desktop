"""上游大厂自己的产品结构代号写成 ERP 产品名（2026-12-08，2026-12-07 第 5 条「旗滨的单子要能直入 ERP」的后一半）。

旗滨的生产加工单上「产品名称」写的是它自己 ERP 的产品结构代号（「10(C)WM(KNG178W)#2+12E(国结)+10(C)W-YK》18.0」），
锦绣前程 ERP 里的产品名是另一套写法（「10mm超白镀膜(KNG178W)弯钢化+12A暖边(结)+10mm超白弯钢化」），照原样拿去对，
一个都对不上。这里照旗滨的《ERP系统产品结构编码规则》（`docs/大公司/旗滨/`，真实资料不进 git）一段一段读，写成 ERP 那套：

- 基片：厚度、颜色（「(C)」超白、空着白玻、「(A)」茶色）、强化（G 钢化、H 半钢化、W 弯钢化、V 半弯钢化、R 热弯、空着退火）、
  F 防火、J 热浸（= 均质）、表面处理（「M(膜代号)#面」镀膜、「Y(彩釉代号)#面」彩釉）；
- 夹层「/」：胶片厚度后面空着是透明 PVB、「SG」是 SGP；
- 中空「+」：间隔条（A 铝条、E 暖边条、HB 黑色铝条）、后面「r」充氩气、括号里「国结 / 进结 / 结构」是结构胶；
- 最后「-」后面是产品特征（Y 异形、Z 钻孔、D 大小片、Q 切槽、K 装 U 槽；「》」外凹、「《」外凸）与胶深（毫米）。

写成的样子照锦绣前程 ERP 里现成产品的写法（2026-12-08 只读查过 3422 个启用的产品）：「10mm超白弯钢化」「8mm白玻弯半钢化」
「12mm超白防火弯钢化」「15mm超白弯钢化均质」「2.28SGP(透明)」「1.52PVB(透明)」「12Ar暖边(结)」「19Ar黑铝(结)」、夹层中空的夹层那一组
外面套括号；旗滨的膜照 ERP 里唯一一个旗滨膜产品的写法写「镀膜(KNG90)」。结构胶 ERP 产品名里只写「(结)」（国产、进口不分，
那一句留在加工要求里）。胶深不写进名字（ERP 记在产品编号末尾「-18」），单独交回给对产品用。

**只认整串都读得懂的**（铁律 3）：有一段不在上面那几样里（别的颜色、不锈钢条、装饰条、充氮气、喷砂蒙砂贴膜、彩色胶片、几张胶片叠着），
整串不写、交回 None——照原样拿去对 ERP，对不上摆候选人挑，不猜。纯函数、只用标准库。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: 旗滨的颜色代码 → ERP 产品名里的写法（只收 ERP 里有现成写法的；别的颜色整串不写）
_COLORS = {"": "白玻", "C": "超白", "A": "茶色"}
#: 强化代码 → 写法（只能多选一；空着 = 退火，名字里不写）
_TEMPERS = {"G": "钢化", "H": "半钢化", "W": "弯钢化", "V": "弯半钢化", "R": "热弯"}
#: 间隔条代码 → 中空层里的写法（铝条什么都不写：「12A(结)」）
_SPACERS = {"A": "", "E": "暖边", "HB": "黑铝"}
#: 结构胶的写法（括号里这几个字都是结构胶）
_GLUES = ("国结", "进结", "结构", "结构胶")
#: 产品特征代码 → 中文（只摆给人看，不进 ERP 产品名）
FEATURES = {"Y": "异形", "Z": "钻孔", "D": "大小片", "Q": "切槽", "K": "装U槽", "》": "外凹", "《": "外凸"}

_NUM = r"\d+(?:\.\d+)?"
_GLASS = re.compile(rf"^(?P<t>{_NUM})(?:\((?P<c>[A-Z])\))?(?P<rest>.*)$")
_TREAT = re.compile(r"^([MY])\(([^()]+)\)#\d+")
_LAYER = re.compile(rf"^(?P<t>{_NUM})(?P<c>[A-Za-z]*)$")
_SPACER = re.compile(rf"^(?P<t>{_NUM})(?P<m>HB|TA|TB|TE|A|B|E)(?P<g>[rd]?)(?:\((?P<glue>[^()]*)\))?$")
_TAIL = re.compile(rf"^(?P<f>[YZDQK]*)(?P<dir>[》《]?)(?P<hj>{_NUM})?$")


@dataclass
class Expanded:
    """一串代号写成的 ERP 产品名、胶深（毫米，空 = 没写）、产品特征（中文）。"""
    name: str
    glue: str = ""
    features: tuple = field(default_factory=tuple)


def _num(text: str) -> str:
    """「18.0」写成「18」，「2.28」照写（数的写法只此一份：`bll/numfmt.fmt_num`，标准库写的）。"""
    from bll.numfmt import fmt_num

    return fmt_num(float(text))


def _split_top(text: str, seps: str) -> list[str] | None:
    """按括号外面的分隔符切开（膜代号里常带「-」「/」：「M(CES51-80T/B)」）；括号对不上回 None。"""
    out, depth, cur = [], 0, []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return None
        if ch in seps and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    if depth:
        return None
    out.append("".join(cur))
    return out


def _glass(text: str) -> str | None:
    """一片基片 → 「10mm超白镀膜(KNG178W)弯钢化」；读不懂回 None。"""
    m = _GLASS.match(text)
    if not m or (m.group("c") or "") not in _COLORS:
        return None
    rest = m.group("rest")
    temper = fire = soak = ""
    while rest and rest[0] in "GHWVRFJ" and not rest.startswith(("M(", "Y(")):
        ch, rest = rest[0], rest[1:]
        if ch == "F":
            if fire:
                return None
            fire = "防火"
        elif ch == "J":
            if soak:
                return None
            soak = "均质"
        else:
            if temper:
                return None                      # 强化只能多选一（规则原话）
            temper = _TEMPERS[ch]
    coat = paint = ""
    while rest:
        t = _TREAT.match(rest)
        if not t:
            return None                          # 喷砂、蒙砂、贴膜这几样 ERP 里没有现成写法：整串不写
        if t.group(1) == "M":
            if coat:
                return None
            coat = f"镀膜({t.group(2).strip()})"
        else:
            if paint:
                return None
            paint = "彩釉"
        rest = rest[t.end():]
    return f"{_num(m.group('t'))}mm{_COLORS[m.group('c') or '']}{coat}{paint}{fire}{temper}{soak}"


def _interlayer(text: str) -> str | None:
    """夹层的胶片 → 「1.52PVB(透明)」「2.28SGP(透明)」；彩色胶片、几张叠着的回 None。"""
    m = _LAYER.match(text)
    if not m:
        return None
    kind = {"": "PVB", "SG": "SGP"}.get(m.group("c"))
    return f"{_num(m.group('t'))}{kind}(透明)" if kind else None


def _spacer(text: str) -> str | None:
    """中空层 → 「12Ar暖边(结)」；不锈钢条、装饰条、充氮气、认不得的胶回 None。"""
    m = _SPACER.match(text)
    if not m or m.group("m") not in _SPACERS or m.group("g") == "d":
        return None
    glue = m.group("glue")
    if glue is not None and glue.strip() not in _GLUES:
        return None
    gas = "Ar" if m.group("g") == "r" else "A"
    return f"{_num(m.group('t'))}{gas}{_SPACERS[m.group('m')]}{'(结)' if glue is not None else ''}"


def _unit(text: str, *, grouped: bool) -> str | None:
    """中空两边那一块：一片基片，或「/」隔开的夹层（片 / 胶 / 片…）；夹层在中空里外面套括号（ERP 的写法）。"""
    parts = _split_top(text, "/")
    if parts is None or len(parts) % 2 == 0:
        return None
    out = []
    for i, part in enumerate(parts):
        got = _glass(part) if i % 2 == 0 else _interlayer(part)
        if got is None:
            return None
        out.append(got)
    joined = "+".join(out)
    return f"({joined})" if grouped and len(out) > 1 else joined


def qibin(code) -> Expanded | None:
    """旗滨的产品结构代号 → ERP 产品名（读不懂回 None，见文件头）。"""
    text = unicodedata.normalize("NFKC", str(code or "")).strip().replace("—", "-").replace(" ", "")
    if not text or not text[0].isdigit():
        return None
    pieces = _split_top(text, "-")
    if pieces is None:
        return None
    body, glue, features = pieces[0], "", ()
    if len(pieces) > 2:
        return None
    if len(pieces) == 2:
        tail = _TAIL.match(pieces[1])
        if not tail or not (tail.group("f") or tail.group("dir") or tail.group("hj")):
            return None
        features = tuple(FEATURES[ch] for ch in tail.group("f") + tail.group("dir"))
        glue = _num(tail.group("hj")) if tail.group("hj") else ""
    units = _split_top(body, "+")
    if units is None or len(units) % 2 == 0:
        return None
    grouped = len(units) > 1
    out = []
    for i, unit in enumerate(units):
        got = _unit(unit, grouped=grouped) if i % 2 == 0 else _spacer(unit)
        if got is None:
            return None
        out.append(got)
    if glue and not grouped:
        glue = ""                                # 不是中空的没有胶深可言
    return Expanded(name="+".join(out), glue=glue, features=features)


#: 各家的写法规则（`config/terms.example.yaml` 那一家的 `structure` 写它的键）
GRAMMARS = {"qibin": qibin}

__all__ = ["Expanded", "FEATURES", "GRAMMARS", "qibin"]
