"""从一行原文（粘贴的规格、料单备注、Word 询价单那一格）读出逐片加工费要的那几样（2026-12-02，`fees.py`）。

只认写得明明白白的说法，认不出就空着（铁律 3）：
- 孔径：「孔径 20」「孔径 20、30mm」「开孔直径20mm」「Φ20 孔」；内抛光：「内抛光」「抛光孔」；
- 门夹种类：「双孔门夹 / 双孔夹」→ 双孔，「合页夹 / 合页」→ 合页，「地锁」「门夹」→ 常规；只写了个数（「3孔2夹」）没写种类的，
  `status["clamp_kind"] = 程序推`（按常规收、要人勾一下）；
- 门夹个数（2026-12-03）：「3孔2夹」「门夹 3 个」「3个门夹」——锦绣前程员工把它写在料单编号那一列，所以调用方把编号也交进来；
- 倒圆角：「倒圆角 R30」「R30 圆角」半径，「4 个圆角」「四角倒圆角」个数，「抛光」跟着圆角说的算抛光；
- 异形边：「八字边」→ 八字边，「角度切边」「45°切边 / 45度切边」「斜切边」→ 角度切边；「八字边 3.2 米」延米；
- 飞边涂黑：「飞边涂黑」「飞边…涂黑」；「不除膜」「除膜」；「3 公分 / 3cm / 30mm 宽」宽度；「飞边 4.5 米 / 延米」延米；
- 粘副框：「粘副框 / 粘附框 / 附框 / 副框」只记「说了」（几延米由调用方照写明的边算，`bll/quote/inputs`）；
- 覆膜：「双面贴膜 / 双面覆膜」→ 2，「单面贴膜 / 单面覆膜」→ 1，只写「贴膜 / 覆膜 / 贴保护膜」→ 说了、没说单双面；
- 形状：「圆形」「平行四边形」「直梯 / 直角梯形」「梯形」「三角形」「异形」（`fees.shape_word` 定加不加量）；
- 弯弧半径：配置里有弯钢时「R1500」「R≥4000」（300 以上才算，倒圆角那种几十的不算）。

只往空着的字段里填，原件（料单那一列、图纸数的）给了的不覆盖；填了的字段 `status` 记「原件」。
孔数写了几个不一样的（「打孔2个 3孔」）不挑、空着。纯标准库（`unicodedata` 也是标准库）。
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from .model import QuoteItem
from .num import D

FROM_TEXT = "原件"
GUESSED = "程序推"

_NUM = r"\d+(?:\.\d+)?"
_HOLE_DIA_LIST_RE = re.compile(rf"(?:孔径|开孔直径|孔直径|孔的直径)\s*[:：]?\s*((?:{_NUM}\s*(?:mm)?\s*[、,，/和]\s*)*{_NUM})")
_HOLE_PHI_RE = re.compile(rf"[ΦφØø]\s*({_NUM})")
_HOLE_COUNT_RES = (
    re.compile(r"(?:打孔|钻孔|开孔)\s*[:：]?\s*(\d+)(?![\d.])\s*(?:个|孔)?"),
    re.compile(r"(?<![\d.])(\d+)\s*个?\s*孔(?![径距位边洞])"),
)
_HOLE_WORD_RE = re.compile(r"打孔|钻孔|开孔")
_CLAMP_WORD_RE = re.compile(r"门夹|地锁|合页夹|双孔夹|开夹")
#: 「3孔2夹」（员工合同、料单编号那一列的写法，2026-12-03）：孔与门夹一起；同 `bll/quote/inputs` 粘贴那一份
_HOLE_CLAMP_RE = re.compile(r"(?<![\d.])(\d+)\s*孔\s*(\d+)\s*夹(?![胶层丝])")
_CLAMP_COUNT_RES = (
    re.compile(r"(?:门夹|开夹|地锁)\s*[:：]?\s*(\d+)(?![\d.])\s*个?"),
    re.compile(r"(?<![\d.])(\d+)\s*个?\s*(?:门夹|地锁)"),
)
_CORNER_R_RES = (re.compile(rf"(?:倒圆角|圆角)\s*[:：]?\s*R\s*({_NUM})", re.IGNORECASE),
                 re.compile(rf"R\s*({_NUM})\s*(?:mm)?\s*(?:的)?(?:倒)?圆角", re.IGNORECASE))
_CORNER_N_RES = (re.compile(r"(\d+)\s*个\s*(?:倒)?圆角"), re.compile(r"(?:倒)?圆角\s*(\d+)\s*个"))
_CORNER_FOUR_RE = re.compile(r"四(?:个)?角(?:都)?(?:倒)?圆角|四角倒圆")
_EDGE_M_RE = re.compile(rf"(?:八字边|切边|斜边)[^0-9]{{0,6}}?({_NUM})\s*(?:延米|米|m)(?![m²2])")
_FLY_WORD_RE = re.compile(r"飞边[^，,；;。]{0,8}涂黑")
_FLY_CM_RES = (re.compile(rf"({_NUM})\s*(?:公分|cm|CM)"),)
_FLY_MM_RE = re.compile(rf"飞边[^，,；;。0-9]{{0,4}}({_NUM})\s*(?:mm|毫米)")
_FLY_M_RE = re.compile(rf"飞边[^，,；;。]{{0,10}}?({_NUM})\s*(?:延米|米)(?![m²2])")
_FRAME_WORD_RE = re.compile(r"粘副框|粘附框|附框|副框")
_FILM_RES = ((re.compile(r"双面(?:贴|覆)(?:保护)?膜"), 2), (re.compile(r"单面(?:贴|覆)(?:保护)?膜"), 1))
_FILM_WORD_RE = re.compile(r"贴膜|覆膜|贴保护膜")
_SHAPES = (("平行四边形", "平行四边形"), ("直角梯形", "直梯"), ("直梯", "直梯"), ("梯形", "梯形"),
           ("三角形", "三角形"), ("圆形", "圆形"), ("异形", "异形"))
_RADIUS_RE = re.compile(rf"R\s*[≥>=＞]?\s*({_NUM})(?!\s*(?:mm)?\s*(?:的)?(?:倒)?圆角)", re.IGNORECASE)
_BEND_RE = re.compile(r"弯")


#: 孔径那一截（粘贴规格时先拿开，免得「孔径20、30mm」里的「30mm」被当成玻璃厚度，`bll/quote/inputs`）
HOLE_DIA_RE = _HOLE_DIA_LIST_RE


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def _first(res, text: str) -> str | None:
    for pat in res:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None


def hole_dias(text: str) -> list[Decimal]:
    """原文里写的孔径（mm），照写的先后；「孔径 20、30mm」两个。"""
    s = _norm(text)
    out: list[Decimal] = []
    for m in _HOLE_DIA_LIST_RE.finditer(s):
        out.extend(v for v in (D(x) for x in re.findall(_NUM, m.group(1))) if v is not None)
    if not out and "孔" in s:
        out.extend(v for v in (D(x) for x in _HOLE_PHI_RE.findall(s)) if v is not None)
    return out


def fill_item(item: QuoteItem, text: str) -> QuoteItem:
    """照这一行原文把空着的那几格填上（见文件头）。返回同一个 item。"""
    s = _norm(text)
    if not s.strip():
        return item
    said = list(item.processes or [])

    def mark(word: str) -> None:
        if word not in said:
            said.append(word)

    def put(field: str, value) -> None:
        if value is None or value == "" or value == []:
            return
        if getattr(item, field) in (None, "", []):
            setattr(item, field, value)
            item.status.setdefault(field, FROM_TEXT)

    # ---- 打孔 ----
    if item.holes is None:
        counts = {int(m.group(1)) for pat in _HOLE_COUNT_RES for m in pat.finditer(s)}
        counts.discard(0)
        if len(counts) == 1:                               # 写了几个不一样的孔数不挑（同 `parse_pasted`）
            item.holes = counts.pop()
            item.status.setdefault("holes", FROM_TEXT)
    if _HOLE_WORD_RE.search(s) or item.holes:
        put("hole_dias", hole_dias(s))
        if _HOLE_WORD_RE.search(s):
            mark("打孔")
    if re.search(r"内抛光|抛光孔|孔.{0,4}抛光", s):
        item.hole_polished = True

    # ---- 门夹 ----
    if item.clamps is None:
        counts = {int(m.group(2)) for m in _HOLE_CLAMP_RE.finditer(s)}
        counts |= {int(m.group(1)) for pat in _CLAMP_COUNT_RES for m in pat.finditer(s)}
        counts.discard(0)
        if len(counts) == 1:                               # 写了几个不一样的门夹数不挑
            item.clamps = counts.pop()
            item.status.setdefault("clamps", FROM_TEXT)
    if re.search(r"双孔(?:门)?夹", s):
        put("clamp_kind", "双孔")
    elif "合页" in s:
        put("clamp_kind", "合页")
    elif re.search(r"地锁|门夹", s) and not item.clamp_kind and _CLAMP_WORD_RE.search(s):
        put("clamp_kind", "常规")
    if _CLAMP_WORD_RE.search(s):
        mark("开夹")
    if (item.clamps or 0) > 0 and not item.clamp_kind:
        item.status.setdefault("clamp_kind", GUESSED)      # 只写了几个夹、没写种类：按常规收，要人勾一下

    # ---- 倒圆角 ----
    if "圆角" in s:
        mark("倒圆角")
        put("corner_r", D(_first(_CORNER_R_RES, s)))
        n = _first(_CORNER_N_RES, s)
        if n is not None:
            put("corners", int(n))
        elif _CORNER_FOUR_RE.search(s):
            put("corners", 4)
        if re.search(r"圆角.{0,6}抛光|抛光.{0,6}圆角", s):
            item.corner_polished = True

    # ---- 异形边 ----
    if "八字边" in s:
        put("edge_kind", "八字边")
    elif re.search(r"角度切边|45\s*[°度]\s*切边|斜切边", s):
        put("edge_kind", "角度切边")
    if item.edge_kind:
        mark(item.edge_kind)
        put("edge_m", D(_first((_EDGE_M_RE,), s)))

    # ---- 飞边涂黑 ----
    if _FLY_WORD_RE.search(s):
        mark("飞边涂黑")
        if "不除膜" in s:
            put("fly_removed", "不除膜")
        elif "除膜" in s:
            put("fly_removed", "除膜")
        cm = D(_first(_FLY_CM_RES, s))
        if cm is None:
            mm = D(_first((_FLY_MM_RE,), s))
            cm = None if mm is None else mm / 10
        put("fly_cm", cm)
        put("fly_m", D(_first((_FLY_M_RE,), s)))

    # ---- 粘副框（延米由调用方照写明的边算）----
    if _FRAME_WORD_RE.search(s):
        mark("粘副框")

    # ---- 覆膜 ----
    for pat, sides in _FILM_RES:
        if pat.search(s):
            put("film_sides", sides)
            break
    if _FILM_WORD_RE.search(s):
        mark("覆膜")

    # ---- 形状 ----
    for word, shape in _SHAPES:
        if word in s:
            put("shape", shape)
            break

    # ---- 弯弧半径 ----
    if item.bend_radius is None and (_BEND_RE.search(item.config or "") or _BEND_RE.search(s)):
        for m in _RADIUS_RE.finditer(s):
            r = D(m.group(1))
            if r is not None and r >= 300:
                put("bend_radius", r)
                break

    item.processes = said
    return item
