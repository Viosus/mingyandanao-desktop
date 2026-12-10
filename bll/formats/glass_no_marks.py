"""编号一格里接在编号后面的记号（2026-12-07）。

用户原话：「有一条规则在整理功能里面失守了：编号中要加异形、打孔等信息，用/放在编号后面」；同日问过之后拍板
**全部改成「/」**：`BL-01/异形/3孔2夹/图4/飞边/粘附框`，弯钢半径照旧在编号下一行（规则「弯钢玻璃的半径写在编号下面」）。
取代 2026-10-27 起「异形 / 矩形 / 飞边 / 粘附框接「；」、孔夹图号接「/」」两套混着用的写法（比对组组7、组8、组9 员工合同写的「；」）。

一格编号 = 编号本身 + 记号。记号只认下面这张名单，拼的时候照「形状、孔夹、图号、飞边、粘附框」排：

- 形状：异形（异型）、矩形、圆形、圆D=3250；
- 孔与门夹：3孔2夹、3孔、2夹（孔夹个数由程序数，见 `ai_form._apply_drawing_features`）；
- 图号：图4、图BL-Z101；
- 飞边；粘附框（粘副框、副框、附框都写成粘附框；以「副框」「附框」打头的一截，如模型把料单「加工图」那一格
  「副框粘接加工图三」抄进了编号，也写成粘附框——2026-12-08 真跑比对组组8）。

**拆的时候只从末尾往前拆名单上的记号**：编号本身带斜杠的（报价单「位置」列「GS-03/MQ4-04」，规则「编号怎么认」原样抄）
不许拆开。老的「；」写法照认，拼回去一律「/」。写在第一行末尾的「R3340」挪到下一行（半径不是记号，规矩写在下一行）。

判据只此一处：整理填表（`ai_form`）、出玻璃尺寸表（`detail_takeoff`）、核对认编号（`check.rules.norm_glass_no`）、
按编号对行（`row_guard.norm_no`）、副框米数（`frame_text.glass_base`）都调它。纯标准库。
"""

from __future__ import annotations

import re

#: 拼的时候用的分隔
SEP = "/"
#: 拆的时候认的分隔：「/」「／」「；」「;」
_SEP_RE = re.compile(r"\s*[/／；;]\s*")

_SHAPES = {"异形": "异形", "异型": "异形", "矩形": "矩形", "圆形": "圆形"}
_ROUND_RE = re.compile(r"^圆\s*形?\s*[DdΦφØø]\s*[=＝]?\s*\d+(?:\.\d+)?(?:mm)?$")
_HOLES_RE = re.compile(r"^\d+\s*孔(?:\s*\d+\s*夹)?$|^\d+\s*夹$")
#: 没写个数的孔与门夹（料单备注只写了「打孔」「门夹」）：照写这两个字，个数不猜
_HOLE_WORDS = {"打孔": "打孔", "钻孔": "打孔", "开孔": "打孔", "门夹": "门夹", "开夹": "门夹"}
_DRAWING_RE = re.compile(r"^图\s*[0-9A-Za-z][0-9A-Za-z\-_.]*$")
_FRAMES = {"粘附框": "粘附框", "粘副框": "粘附框", "副框": "粘附框", "附框": "粘附框"}
#: 以「副框」「附框」打头的一截（「副框粘接加工图三」「附框见图七」）：说的是这一片粘副框，写成粘附框
_FRAME_NOTE_RE = re.compile(r"^粘?[副附]框[^/／；;\n]{0,14}$")
_RADIUS_RE = re.compile(r"^R\s*[=＝]?\s*(\d+(?:\.\d+)?)\s*(?:mm)?$", re.IGNORECASE)
#: 第一行末尾用空格或括号接着的半径（「Z2-FF-OC-GL01-040 R3256」「GS-05（R=1500）」）：三位数起（「R1」「R2」多半是版次）
_TRAILING_RADIUS_RE = re.compile(r"(?:\s+|\s*[(（]\s*)R\s*[=＝]?\s*(\d{3,}(?:\.\d+)?)\s*(?:mm)?\s*[)）]?\s*$", re.IGNORECASE)

#: 记号的种类与先后
ORDER = ("shape", "holes", "drawing", "fly", "frame")


def radius_text(number: str) -> str:
    """半径的写法：「R」接原件的数（「R=3256」「r 3256mm」都写「R3256」；「R1578.0」照原样，规则「照原件的数」）。"""
    return f"R{str(number).strip()}"


def kind_of(token: str) -> tuple[str, str] | None:
    """一截字是哪一种记号：(种类, 写法)；不是记号回 None。半径（「R3340」）回 ("radius", 原样去空白)。"""
    t = str(token or "").strip()
    if not t:
        return None
    if t in _SHAPES:
        return "shape", _SHAPES[t]
    if _ROUND_RE.match(t):
        return "shape", re.sub(r"\s+", "", t)
    if _HOLES_RE.match(t):
        return "holes", re.sub(r"\s+", "", t)
    if t in _HOLE_WORDS:
        return "holes", _HOLE_WORDS[t]
    if _DRAWING_RE.match(t):
        return "drawing", re.sub(r"\s+", "", t)
    if t == "飞边":
        return "fly", "飞边"
    if t in _FRAMES:
        return "frame", _FRAMES[t]
    if _FRAME_NOTE_RE.match(t):
        return "frame", "粘附框"
    m = _RADIUS_RE.match(t)
    if m:
        return "radius", radius_text(m.group(1))
    return None


#: 写在编号前面也认的几种（哈尔滨华腾那单把「粘附框；BL-02」写在前面）。图号、半径不从前面拆：「图4-1/…」「R1/…」可能就是编号
_FRONT_KINDS = ("shape", "holes", "fly", "frame")


def split(no) -> tuple[str, list[tuple[str, str]], str]:
    """(编号本身, 记号 [(种类, 写法)…], 第一行之后的那几行（带开头的换行）)。

    从第一行末尾往前拆名单上的记号，碰到第一截不是记号的就停；再从开头往后拆写在前面的几种（`_FRONT_KINDS`），
    后面得还剩一截才拆。中间那一段原样当编号（编号里的斜杠照留）。第一行末尾用空格、括号接着的半径（「GS-05 R1500」
    「GS-05（R=1500）」）也拆下来（2026-12-08 规则 33 写死：半径写在编号下一行）。"""
    text = str(no or "")
    first, nl, rest = text.partition("\n")
    tail = nl + rest
    marks: list[tuple[str, str]] = []
    trailing = _TRAILING_RADIUS_RE.search(first)
    if trailing and first[:trailing.start()].strip():
        marks.append(("radius", radius_text(trailing.group(1))))
        first = first[:trailing.start()]
    seps = list(_SEP_RE.finditer(first))
    end = len(first)
    for m in reversed(seps):
        token = first[m.end():end]
        if not token.strip():
            end = m.start()                  # 末尾多出来的分隔
            continue
        k = kind_of(token)
        if k is None:
            break
        marks.insert(0, k)                   # 排在拆下来的半径前面
        end = m.start()
    start = 0
    front: list[tuple[str, str]] = []
    for m in _SEP_RE.finditer(first[:end]):
        token = first[start:m.start()]
        if not token.strip():
            start = m.end()                  # 开头多出来的分隔
            continue
        k = kind_of(token)
        if k is None or k[0] not in _FRONT_KINDS or not first[m.end():end].strip():
            break
        front.append(k)
        start = m.end()
    return first[start:end].strip(), front + marks, tail


def base_of(no) -> str:
    """编号本身（「BL-01/异形/3孔2夹」「B-1；飞边」「GS-03/MQ4-04\\nR1500」→「BL-01」「B-1」「GS-03/MQ4-04」）。"""
    return split(no)[0]


def has(no, name: str) -> bool:
    """编号这一格带没带某一样记号（写法或种类都认：「飞边」「holes」）。"""
    return any(name in (cat, val) for cat, val in split(no)[1])


#: 前面带否定的不算：「无异形」「不带飞边」「不粘副框」（否定字可能隔着一个「带」「粘」）
_NEG = r"(?<![无不没免非未])(?<![无不没免非未][带粘])"
_SHAPE_SAID_RE = re.compile(_NEG + r"异[形型]")
_FLY_SAID_RE = re.compile(_NEG + r"飞边")
_FRAME_SAID_RE = re.compile(_NEG + r"[副附]框")
#: 孔的个数：「打孔3个」「钻孔×2」「2个孔」「3孔」（「φ20孔」「孔径20」「孔距」的数不是个数）
_HOLE_COUNT_RES = (
    re.compile(r"(?:打|钻|开)孔\s*[×xX*]?\s*(\d+)\s*个"),
    re.compile(r"(?:打|钻|开)孔\s*[×xX*]\s*(\d+)"),
    re.compile(r"(\d+)\s*个\s*(?:孔|眼)"),
    re.compile(r"(?<![φΦØø径\d.])(\d+)\s*孔(?![径距位])"),
)
_HOLE_SAID_RE = re.compile(_NEG + r"(?:打孔|钻孔|开孔|孔位|孔洞|孔径)")
#: 门夹的个数：「门夹2个」「2个门夹」「开夹×2」（光秃秃的「2夹」在备注里可能是夹胶、夹层，不认）
_CLAMP_COUNT_RES = (
    re.compile(r"(?:门夹|开夹)\s*[×xX*]?\s*(\d+)\s*个?"),
    re.compile(r"(\d+)\s*个?\s*(?:门夹|开夹)"),
)
_CLAMP_SAID_RE = re.compile(_NEG + r"(?:门夹|开夹)")


def _count(text: str, patterns) -> int | None:
    for pat in patterns:
        m = pat.search(text)
        if m:
            try:
                n = int(m.group(1))
            except ValueError:
                continue
            if 0 < n < 100:
                return n
    return None


def marks_from_text(text) -> list[str]:
    """料单备注、加工要求那一格里写着的这一片的记号（程序认，不问模型；2026-12-07 用户：程序自己读的料单原先一个记号都不接）：
    异形、几个孔、几个门夹（没写个数的只写「打孔」「门夹」）、飞边、粘附框。前面带否定的（「无异形」「不带飞边」「无副框」）不算。"""
    t = str(text or "")
    if not t.strip():
        return []
    out: list[str] = []
    if _SHAPE_SAID_RE.search(t):
        out.append("异形")
    holes = _count(t, _HOLE_COUNT_RES)
    clamps = _count(t, _CLAMP_COUNT_RES)
    if holes and clamps:
        out.append(f"{holes}孔{clamps}夹")
    else:
        if holes:
            out.append(f"{holes}孔")
        elif _HOLE_SAID_RE.search(t):
            out.append("打孔")
        if clamps:
            out.append(f"{clamps}夹")
        elif _CLAMP_SAID_RE.search(t):
            out.append("门夹")
    if _FLY_SAID_RE.search(t):
        out.append("飞边")
    if _FRAME_SAID_RE.search(t):
        out.append("粘附框")
    return out


def tidy(no, *, add=(), drop=(), frame: bool = False) -> str:
    """照规矩重拼：「编号/形状/孔夹/图号/飞边/粘附框」，第一行末尾的半径挪到下一行。

    `add`：要接上的记号（名单外的不接）；`drop`：要拿掉的（写法或种类）；`frame`：这一片带副框，接「粘附框」。
    一样记号都没有、也不用加的，原样交回（不碰编号本身的写法）。编号本身是空的（整格都是记号）也原样交回。"""
    text = str(no or "")
    base, marks, tail = split(text)
    want = list(marks)
    for t in add or ():
        k = kind_of(t)
        if k is not None and k not in want:
            want.append(k)
    if frame and ("frame", "粘附框") not in want:
        want.append(("frame", "粘附框"))
    drops = set(drop or ())
    want = [k for k in want if k[0] not in drops and k[1] not in drops]
    lines = [ln for ln in tail.split("\n") if ln.strip()] if tail else []
    # 下一行的半径写成「R3256」（「R=3256」「r 3256mm」照规则写，2026-12-08）
    fixed = [radius_text(m.group(1)) if (m := _RADIUS_RE.match(ln.strip())) else ln for ln in lines]
    if not base or (not want and not marks and fixed == lines):
        return text
    lines = fixed
    radius = [v for c, v in want if c == "radius"]
    seen: list[tuple[str, str]] = []
    for k in want:
        if k[0] != "radius" and k not in seen:
            seen.append(k)
    seen.sort(key=lambda k: ORDER.index(k[0]))
    head = SEP.join([base] + [v for _c, v in seen])
    have = {re.sub(r"\s+", "", ln).upper() for ln in lines}
    for r in radius:
        if r.upper() not in have:
            lines.insert(0, r)
    return head + ("\n" + "\n".join(lines) if lines else "")
