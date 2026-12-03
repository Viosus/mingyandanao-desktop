"""外协单：从合同那一份里挑出要外协的那几片，拼成《外协加工单》的数（2026-11-22；2026-11-23 能手工挑、先确认）。

用户：「现在有了外协单的格式，于是ai审单完成以后可以根据工艺审查的结果直接分合同和外协单各填一份。至于外协单具体怎么填，
可以蒸馏 docs/外协单 以及外协单xlsx文件里面的内容。」
2026-11-23：「需要能手工点外协的几张，起码要有调整的办法。外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查
出问题。整理功能的转excel里面要加上外协单选项。」

定位
----
纯 bll、零 Qt、**零模型**。合同预览（`bll/inbox/doc_preview.build`）版式选「外协单」、整理页「转 Excel → 外协单」
（`bll/formats/any_export`）都调 `collect`；版式在 `bll/exports_outsource_xls.py`。合同照旧是整单（卖给客户的那一份，一片不少）。

**外协单不另问模型，是合同那一份的另一张**：产品名称、编号、宽高、数量取自合同那一份（整理功能填出来、人在合同预览上改过的；
没填过就是库里的料单）——同一片玻璃在两张单据上是同一份数。合同的底子重填了、人在合同上改了一格，这里跟着变。

哪几片外协：工艺审核给缺省，人说了算（2026-11-23）
------------------------------------------------
- **能挑的行**（`candidates`）= 合同上的每一行 + 审单读到、合同上对不上的行（排在后面，标「合同上没有」）。每一行带着工艺审核
  对它的结论与理由（`match`：先编号与尺寸都对上，再只对编号，一边没编号的只对尺寸）；没有结论的行照样能挑——设备参数没填全、
  工艺审核「判断不了」的厂，由人自己勾。
- **缺省勾的** = 工艺审核判「外协」的那几行。人在确认窗里勾上 / 去掉的记成相对缺省的改动（`picks = {"on": […], "off": […]}`，
  行键 `Candidate.key`）：之后工艺审核又多判出一片外协，那一片照样进来；人去掉的那一片不再回来。
- **先确认**：外协单生成的时候弹确认窗（界面那一层：资源页换到「外协单」、点「存进本单」、整理页「确认转换」）。人确认的那一刻
  记下当时工艺审核判外协的是哪几行（`confirm.sig`）；之后那几行变了（文件夹里加了文件、参数表改了）= 没确认过，再问一次。
- 行键：合同上的行 `c:<编号>#<第几个同编号>`（没编号的按尺寸 `c:@高x宽#n`，都没有按第几行），合同上没有的 `r:…`。
  外协单表体那一行认谁（`_ref`）就是它——合同的底子重填之后，人勾的、填过的单价还落在同一片上。

厂里填好的那十几份（`docs/外协单/`）逐格看下来的填法
------------------------------------------------
1. **产品名称、编号、规格、数量**：与卖给客户的合同同一种写法（全称、编号带着「R=1500」「3孔2夹」这类记号），同一种产品
   挨着的几行并成一格；弯玻璃的宽那一格是弧长。
2. **面积**：高 × 宽 × 数量 ÷ 1e6，不套最低计费面积。
3. **单价、总价**：外协厂家给本厂的价，和客户那一份上的价无关——**合同上的价钱一格不带**（单价、金额、合计、定金都不拿过来）。
   确认窗里按产品填一个价（`prices = {产品原名: 单价}`，那一种的每一片都用它），某一片不一样的在表上单改那一格；没填的空着标红。
   附加计费（调弧、木箱、粘附框）的个数与价是和外协厂家谈的，程序不算，表上留着能填的行。
4. **外协厂家、外协工序、交货日期**：人定的，空着等人填。工序厂里写的是「外协成品」「外协切磨钢」「外协钢化」「外协中空」
   「粘附框」这类。**委托日期**是这张单子哪天开的：没填过就是今天（北京时间；同对账日期那一格的口径），确认那一刻定下来。
5. **备注** = 合同上的加工要求里说工艺的那几行（膜系膜面、磨边、钢化、均质、夹层、中空、打孔……）：
   - 给客户看的不要：项目名称、成品质量与价格那几句固定话术、「此单价…」、包装与提货那一行、带价钱的行；
   - 钢化标：合同上「打CCC标+代码」是打本厂的标，对外协厂家要说清是谁的——写成「打我司CCC标+代码」（十几份逐份如此）；
   - 「我司提供膜玻」「此单价含税含运费到本厂」这类只有开单的人知道的，人在备注那一格里自己添（整栏能改）。
   几种玻璃只外协其中一种时，备注照旧是整单的工艺那几行（哪一句只管哪一种，合同上已经写着是哪一种玻璃）。

人填的字存公司库 `form_drafts(form_key="doc-preview-outsource")` 一单一行（零 DDL），**不和合同那一份共用**：
外协单上的单价是进价、合同上的是售价，共用一份就会互相串。那一行里比合同那一份多三格：`picks` / `prices` / `confirm`。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

from bll.exports_outsource_xls import EXTRA_PARTS, MAX_EXTRAS, TITLE, extra_key

#: 表单草稿里这一份的键（这一种版式在合同预览里的键是 `doc_preview.OUTSOURCE`）
FORM_KEY = "doc-preview-outsource"

#: 版式下拉里那一项带着判外协的片数时的样子（数据；片数同审单详情「工艺审核」那一组）
TITLE_COUNT_SHAPE = TITLE + "（{n} 片）"
#: 没得摆时那一格写的（数据 / 结果）
NO_ROWS = "还没有逐片的玻璃。"
NONE_PICKED = "还没有勾要外协的玻璃。"
UNMATCHED_SHAPE = "有 {n} 行在合同上没对上，照审单读到的摆"
#: 还没确认过（或确认之后工艺审核判外协的那几片变了）时预览那一格数据里多的一截
UNCONFIRMED = "还没确认"
#: 确认窗的名字、那颗能再打开它的键、那几格的名字（铁律 12：只有名字）
CONFIRM_TITLE = "确认外协单"
ADJUST_LABEL = "调整外协单"
CONFIRM_LABEL = "确认"
HEAD_LABELS = {"outsourcer": "外协厂家", "outsource_process": "外协工序", "order_date": "委托日期",
               "delivery_date": "交货日期", "requirements": "备注"}
#: 确认窗那张表的列名（网页版与电脑版同一份）
COLUMNS = {"glass_no": "编号", "height": "高度", "width": "宽度", "qty": "数量", "review": "工艺审核",
           "price": "单价（元/㎡）"}
#: 合同上没有、只在审单读到的那一份里的行，工艺审核那一格后面接的一截（数据）
NOT_IN_CONTRACT = "合同上没有"
#: 产品名称空着的那一组写什么（铁律 3：缺值如实说）
NO_NAME = "产品名称未提供"
PICKED_SHAPE = "已勾 {n} 行"
PRICE_NOT_A_NUMBER = "「{text}」不是数，这一种的单价没有改。"
#: 整理页那一条没确认就不出文件时的那一句（结果）
NOT_CONFIRMED_SAID = "这一次没有出文件：外协单没有确认。"
#: 整理页队里那一条等人确认时状态那一格（名字 / 数据）
WAITING_TEXT = "待确认"

#: 人能在外协单上填的那几格（模板键）；日期那两格填的是约定就原样印
_HEAD_KEYS = ("outsourcer", "outsource_process", "order_date", "delivery_date")
#: 尺寸对得上的容差（毫米）：料单带小数、合同取整（同核对 `size_tol_mm` 的口径）
_SIZE_TOL = 1.0

#: 编号那一格里不是编号的记号：形状、飞边、副框、弯钢半径、孔与门夹、图号（合同的编号带着这些，审单读到的多半不带）
_DECOR_WORDS = {"异形", "矩形", "飞边", "粘附框", "副框", "附框"}
_DECOR_RE = re.compile(r"^(?:r=?\d+(?:\.\d+)?|\d+孔(?:\d+夹)?|\d+夹|图\d+)$")
_NO_SPLIT_RE = re.compile(r"[；;/／，,\s]+")


def _norm(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def no_tokens(text) -> set[str]:
    """编号那一格里真正的编号（去掉形状、飞边、半径、孔数这些记号）。"""
    out = set()
    for part in _NO_SPLIT_RE.split(unicodedata.normalize("NFKC", str(text or ""))):
        tok = _norm(part)
        if tok and tok not in _DECOR_WORDS and not _DECOR_RE.match(tok):
            out.add(tok)
    return out


def _f(value) -> float | None:
    from bll.numfmt import parse_num

    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return parse_num(str(value))


def _pair(a, b) -> tuple[float, float] | None:
    x, y = _f(a), _f(b)
    if x is None or y is None:
        return None
    return (x, y) if x <= y else (y, x)


def _size_hit(p, q) -> bool:
    return (p is not None and q is not None
            and abs(p[0] - q[0]) <= _SIZE_TOL and abs(p[1] - q[1]) <= _SIZE_TOL)


def match(rows, items) -> dict[int, int]:
    """工艺审核的每一行对合同上的哪一行：{审核行下标: 合同行下标}，一行只对一行。

    三轮，前一轮对上的后面不再动：① 编号与尺寸都对上；② 编号对上（有一边尺寸没写全，或两边写的不一样——合同上人改过尺寸）；
    ③ 有一边没有编号的，只按尺寸对。两边都有编号而编号不一样的，尺寸一样也不是同一片。
    **拿全部审核行来对**（不只外协的那几行）：只拿外协的去对，同编号同尺寸、判「能做」的那一片的合同行会被它占掉。"""
    row_no = [no_tokens(getattr(r, "glass_no", "")) for r in rows]
    row_size = [_pair(getattr(r, "width", ""), getattr(r, "height", "")) for r in rows]
    item_no = [no_tokens(it.get("glass_no")) for it in items]
    item_size = [_pair(it.get("width_mm"), it.get("height_mm")) for it in items]
    got: dict[int, int] = {}
    used: set[int] = set()

    def sweep(ok) -> None:
        for ri in range(len(rows)):
            if ri in got:
                continue
            for ii in range(len(items)):
                if ii not in used and ok(ri, ii):
                    got[ri] = ii
                    used.add(ii)
                    break

    sweep(lambda ri, ii: bool(row_no[ri] & item_no[ii]) and _size_hit(row_size[ri], item_size[ii]))
    sweep(lambda ri, ii: bool(row_no[ri] & item_no[ii]))
    sweep(lambda ri, ii: (not row_no[ri] or not item_no[ii]) and _size_hit(row_size[ri], item_size[ii]))
    return got


# ---------------------------------------------------------------- 备注

_NUMBER_HEAD_RE = re.compile(r"^\s*\d{1,2}\s*[、.．]\s*")
#: 带价钱的行不进外协单（卖给客户的价不能印给外协厂家）
_PRICE_RE = re.compile(r"\d\s*元|元\s*/|单价|金额|定金|货款|余款")
#: 「打CCC标」「打“CCC”」「打3C标」：打的是本厂的标，对外协厂家写「我司」
_CCC_RE = re.compile(r"打(?!我司)(\s*[“\"']?\s*(?:CCC|3C))", re.IGNORECASE)
_DROP_HEADS = ("项目名称", "下单信息", "送货至", "此单价")


def _fixed_cores() -> set[str]:
    """本厂合同上那几句固定话术（成品质量、付款、代办运输……）：外协单上不印。读不出本厂资料就一句都不认。"""
    try:
        from bll.formats.ai_form import _wording, _wording_core  # noqa: PLC2701 - 固定话术的判法只此一份

        w = _wording()
        lines = [str(w.get("price_note") or "")]
        for key in ("before_price", "tail", "drop_when_ship"):
            lines += [str(x) for x in (w.get(key) or [])]
        return {_wording_core(x) for x in lines if x.strip()}
    except Exception:  # noqa: BLE001 - 认不出固定话术只是多留几行，人能在备注里删
        return set()


def _is_pack(line: str) -> bool:
    try:
        from bll.formats.wording_pass import _is_pack_line  # noqa: PLC2701 - 包装与提货那一行的认法只此一份

        return bool(_is_pack_line(line))
    except Exception:  # noqa: BLE001
        return False


def remark_from(requirements: str) -> str:
    """合同上的加工要求 → 外协单的备注（文件头「填法」第 5 条）。只删行、只把钢化标写成「我司」的，别的字一个不动。"""
    fixed = _fixed_cores()
    try:
        from bll.formats.ai_form import _wording_core  # noqa: PLC2701
    except Exception:  # noqa: BLE001
        def _wording_core(text):  # type: ignore[misc]
            return _norm(text)
    out: list[str] = []
    seen: set[str] = set()
    for raw in str(requirements or "").splitlines():
        line = _NUMBER_HEAD_RE.sub("", raw.strip())
        if not line or line.startswith(_DROP_HEADS):
            continue
        if _wording_core(line) in fixed or _PRICE_RE.search(line) or _is_pack(line):
            continue
        line = _CCC_RE.sub(r"打我司\1", line)
        key = _norm(line)
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------- 能挑的行

@dataclass
class Candidate:
    """确认窗里一行：合同上的一行（或审单读到、合同上没有的一行），工艺审核对它的结论，现在勾没勾。"""

    key: str
    glass_no: str = ""
    config: str = ""
    height: str = ""
    width: str = ""
    qty: str = ""
    status: str = ""             # 工艺审核的结论码（`capability`）；空 = 这一行没有结论
    reasons: tuple = ()
    default: bool = False        # 工艺审核判外协（缺省勾）
    picked: bool = False         # 现在勾没勾（缺省 + 人改过的）
    in_contract: bool = True
    item: dict = field(default_factory=dict, repr=False)   # 交给外协单的那一行（不带价）

    @property
    def status_zh(self) -> str:
        from bll.inbox.capability import STATUS_ZH

        return STATUS_ZH.get(self.status, self.status) if self.status else ""

    def review_text(self) -> str:
        """「工艺审核」那一格：结论 + 第一条理由（同审单详情那一格的收短：不带依据原文与重复的结论，`view.short_reasons`）；
        合同上没有的行后面接一截。没有结论是空的。"""
        from bll.inbox.view import short_reasons

        text = self.status_zh
        first = short_reasons(self.reasons, text).split("；")[0] if self.reasons else ""
        if text and first:
            text += "：" + first
        if not self.in_contract:
            text = f"{text}（{NOT_IN_CONTRACT}）" if text else NOT_IN_CONTRACT
        return text

    def review_full(self) -> str:
        """那一格的全文（几条理由都在；悬停 / 抽屉里摆的数据）。"""
        text = self.status_zh
        if text and self.reasons:
            text += "：" + "；".join(str(r) for r in self.reasons)
        if not self.in_contract:
            text = f"{text}（{NOT_IN_CONTRACT}）" if text else NOT_IN_CONTRACT
        return text


@dataclass
class Choice:
    """确认窗要摆的那一份：能挑的行、抬头那几格现在的值、按产品定的单价、确认过没有。"""

    rows: list = field(default_factory=list)
    head: dict = field(default_factory=dict)      # outsourcer / outsource_process / order_date / delivery_date / requirements
    prices: dict = field(default_factory=dict)    # 产品原名 → 人定的单价（字）
    confirmed: bool = False
    priced: bool = True

    @property
    def defaults(self) -> list[str]:
        return [c.key for c in self.rows if c.default]

    @property
    def picked(self) -> list[str]:
        return [c.key for c in self.rows if c.picked]


def _head_no(text) -> str:
    return str(text or "").strip().splitlines()[0].strip() if str(text or "").strip() else ""


def _num(text):
    got = _f(text)
    if got is None:
        return None
    return int(got) if float(got).is_integer() else got


def _shown(value) -> str:
    from bll.numfmt import fmt_num

    got = _f(value)
    return "" if got is None else fmt_num(got, 4)


def _row_keys(nos: list, sizes: list, prefix: str) -> list[str]:
    """一批行各自的键：按编号（同编号的按第几个），没编号的按尺寸，都没有按第几行。"""
    seen: dict = {}
    out: list[str] = []
    for i, (no, size) in enumerate(zip(nos, sizes)):
        base = _head_no(no)
        if not base and size is not None:
            base = "@" + "x".join(_shown(v) for v in size)
        if not base:
            out.append(f"{prefix}:#{i}")
            continue
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(f"{prefix}:{base}#{n}")
    return out


def _norm_picks(picks) -> tuple[set, set]:
    if not isinstance(picks, dict):
        return set(), set()
    return ({str(k) for k in picks.get("on") or []}, {str(k) for k in picks.get("off") or []})


def candidates(review, base_items: list[dict], picks=None) -> list[Candidate]:
    """能挑的行：合同上的每一行（照合同的先后），后面接审单读到、合同上对不上的行。`picks` = 人相对缺省改过的那几行。"""
    from bll.inbox.capability import OUTSOURCE

    rows = list(getattr(review, "rows", None) or [])
    items = [it for it in base_items or [] if isinstance(it, dict)]
    hit = match(rows, items)
    by_item = {ii: ri for ri, ii in hit.items()}
    on, off = _norm_picks(picks)
    out: list[Candidate] = []

    def add(key, *, no, config, height, width, qty, row, in_contract) -> None:
        status = str(getattr(row, "status", "") or "") if row is not None else ""
        default = status == OUTSOURCE
        item = {"glass_no": str(no or ""), "product_config": str(config or ""), "height_mm": _num(height),
                "width_mm": _num(width), "qty": _num(qty), "unit_price": None, "_ref": key}
        out.append(Candidate(
            key=key, glass_no=str(no or ""), config=str(config or ""), height=_shown(height), width=_shown(width),
            qty=_shown(qty), status=status, reasons=tuple(str(r) for r in (getattr(row, "reasons", None) or ())),
            default=default, picked=(key in on) or (default and key not in off), in_contract=in_contract, item=item))

    keys = _row_keys([it.get("glass_no") for it in items],
                     [_pair_hw(it.get("height_mm"), it.get("width_mm")) for it in items], "c")
    for ii, it in enumerate(items):
        add(keys[ii], no=it.get("glass_no"), config=it.get("product_config"), height=it.get("height_mm"),
            width=it.get("width_mm"), qty=it.get("qty"), row=rows[by_item[ii]] if ii in by_item else None,
            in_contract=True)
    loose = [ri for ri in range(len(rows)) if ri not in hit]
    keys = _row_keys([getattr(rows[ri], "glass_no", "") for ri in loose],
                     [_pair_hw(getattr(rows[ri], "height", ""), getattr(rows[ri], "width", "")) for ri in loose], "r")
    for n, ri in enumerate(loose):
        row = rows[ri]
        add(keys[n], no=getattr(row, "glass_no", ""), config=getattr(row, "name", ""),
            height=getattr(row, "height", ""), width=getattr(row, "width", ""), qty=getattr(row, "qty", ""),
            row=row, in_contract=False)
    return out


def _pair_hw(height, width):
    """键里的尺寸：高在前、宽在后（不排序——键要认得出是哪一行，不是比大小）。有一边没写回 None。"""
    h, w = _f(height), _f(width)
    return None if h is None or w is None else (h, w)


def signature(keys) -> str:
    """工艺审核判外协的是哪几行——人确认那一刻记下它，之后变了就再问一次。一行都没有是空串。"""
    keys = sorted({str(k) for k in keys or []})
    if not keys:
        return ""
    return hashlib.sha1("\n".join(keys).encode("utf-8")).hexdigest()[:16]


def outsourced_count(review) -> int:
    """工艺审核判「外协」的有几行（没有结论是 0）。"""
    from bll.inbox.capability import OUTSOURCE

    return sum(1 for r in (getattr(review, "rows", None) or []) if getattr(r, "status", "") == OUTSOURCE)


def review_for(items, *, said=(), record=None):
    """手上没有收件结论时（整理页那一条）：照合同那几行现判一遍工艺审核（`process_review.review`，零模型；
    `record` = 存着的那份参数表，没有就按骨架判——每一行「判断不了」，等人自己勾）。没有带尺寸的行、判不了回 None。"""
    try:
        from bll.inbox import process_review
        from bll.inbox.products import Piece

        pieces = [Piece(name=str(it.get("product_config") or ""), no=str(it.get("glass_no") or ""),
                        width=_shown(it.get("width_mm")), height=_shown(it.get("height_mm")),
                        qty=_shown(it.get("qty")), source="", row=True)
                  for it in items or [] if isinstance(it, dict)]
        return process_review.review(None, [], pieces, record, None, said=[str(x) for x in said or () if str(x).strip()])
    except Exception:  # noqa: BLE001 - 判不了就没有缺省勾的，人自己勾
        import logging

        logging.getLogger(__name__).exception("照合同那几行判工艺审核出错")
        return None


# ---------------------------------------------------------------- 拼

@dataclass
class Made:
    """拼出来的那一份。`ok` 假时 `said` 是没得摆的原因；`note` 是摆出来之后要说的一句事实（没对上的行）；
    `choice` 是确认窗要摆的那一份（没拼成也有：一行都没勾时人要靠它去勾）。"""

    ok: bool
    said: str = ""
    data: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    note: str = ""
    choice: Choice | None = None


def _apply_edits(items: list[dict], edits: dict, *, priced: bool) -> None:
    configs = edits.get("configs") or {}
    prices = edits.get("prices") or {}
    for it in items:
        orig = str(it.get("product_config") or "")
        it["_orig_config"] = orig
        if orig in configs:
            it["product_config"] = configs[orig]
        if priced and str(prices.get(orig) or "").strip():
            value = _num(prices.get(orig))
            if value is not None:
                it["unit_price"] = value            # 这一种产品的价；某一片单改过的在下面盖掉它
        cells = (edits.get("items") or {}).get(str(it.get("_ref") or "")) or {}
        for role, text in cells.items():
            if role == "glass_no":
                it["glass_no"] = text
            elif role in ("height", "width", "qty"):
                value = _num(text)
                if value is not None or not str(text).strip():
                    it[{"height": "height_mm", "width": "width_mm", "qty": "qty"}[role]] = value
            elif role == "unit_price" and priced:
                value = _num(text)
                if value is not None:
                    it["unit_price"] = value
                elif not str(text).strip() and not str(prices.get(orig) or "").strip():
                    it["unit_price"] = None


def _extras(keys: dict, *, priced: bool) -> list[dict]:
    """人填过的附加计费行（到填过的最后一行为止；中间空着的那一行照空行摆，行号不挪）。"""
    slots = []
    for slot in range(1, MAX_EXTRAS + 1):
        got = {part: str(keys.get(extra_key(slot, part)) or "").strip() for part in EXTRA_PARTS}
        if not priced:
            got["price"] = got["amount"] = ""
        slots.append(got)
    while slots and not any(slots[-1].values()):
        slots.pop()
    return [{"name": s["name"], "price": s["price"], "amount": _num(s["amount"])} for s in slots]


def collect(base_data: dict, base_values: dict, base_keys: dict | None = None, *, review=None,
            edits: dict | None = None, priced: bool = True, today: str = "") -> Made:
    """合同那一份（`doc_preview.collect` 拼好的取数结果、表单值、人在合同上填的模板键）+ 工艺审核 + 人勾的 → 外协单的数。

    `edits` = 人在外协单上定过的（`form_drafts(doc-preview-outsource)`：填的字、勾的行 `picks`、按产品的价 `prices`、
    确认过的记号 `confirm`）。一行能挑的都没有、一行都没勾回 `ok=False` 与原因；`choice` 两种情形都带着。"""
    from bll.exports_piece_sheet import build_requirements

    edits = edits if isinstance(edits, dict) else {}
    keys = {str(k): str(v) for k, v in (edits.get("keys") or {}).items()}
    rows = candidates(review, [it for it in (base_data.get("items") or []) if isinstance(it, dict)], edits.get("picks"))

    if not today:
        from bll import clock

        today = clock.today_str()
    values = {k: keys.get(k, "").strip() for k in _HEAD_KEYS}
    values["order_date"] = values["order_date"] or today
    if "requirements" in keys:
        values["requirements"] = keys["requirements"].rstrip()
    else:
        said = (base_keys or {}).get("requirements")
        text = str(said) if said is not None else build_requirements(base_data, base_values)[0]
        values["requirements"] = remark_from(text)
    confirm = edits.get("confirm") if isinstance(edits.get("confirm"), dict) else None
    choice = Choice(rows=rows, head={k: values[k] for k in (*_HEAD_KEYS, "requirements")},
                    prices={str(k): str(v) for k, v in (edits.get("prices") or {}).items()},
                    confirmed=bool(confirm is not None
                                   and str(confirm.get("sig") or "") == signature(c.key for c in rows if c.default)),
                    priced=bool(priced))
    if not rows:
        return Made(False, NO_ROWS, choice=choice)
    picked = [c for c in rows if c.picked]
    if not picked:
        return Made(False, NONE_PICKED, choice=choice)
    picked.sort(key=lambda c: 0 if c.in_contract else 1)        # 对上的照合同的先后，合同上没有的排在后面（排序是稳的）
    items = [dict(c.item) for c in picked]
    _apply_edits(items, edits, priced=priced)

    extras = _extras(keys, priced=priced)
    for slot in range(1, MAX_EXTRAS + 1):
        got = extras[slot - 1] if slot <= len(extras) else {}
        values[extra_key(slot, "name")] = str(got.get("name") or "")
        values[extra_key(slot, "price")] = str(got.get("price") or "")
        amount = got.get("amount")
        values[extra_key(slot, "amount")] = "" if amount is None else str(amount)
    data = {"items": items, "extras": extras}
    unmatched = sum(1 for c in picked if not c.in_contract)
    note = UNMATCHED_SHAPE.format(n=unmatched) if unmatched else ""
    return Made(True, "", data=data, values=values, note=note, choice=choice)


# ---------------------------------------------------------------- 确认窗交回来的

def apply_answer(edits: dict | None, answer: dict | None, *, priced: bool = True, at: str = "") -> tuple[dict, str]:
    """确认窗里人定的那几样并进外协单那一行（返回 (并好的那一份, 一句结果——没有要说的是空串)）。

    `answer` = {"picked": [行键…], "defaults": [行键…], "head": {格: 字}, "prices": {产品原名: 字}}：
    - `picked` 人勾的全部行；`defaults` 确认窗摆出来那一刻工艺审核判外协的行——两者之差记成 `picks`（相对缺省的改动），
      `defaults` 的指纹记进 `confirm`（之后工艺审核判外协的那几行变了就算没确认过）；
    - `head` 只带人动过的那几格（备注没动就不带：没存过的备注跟着合同上的加工要求走）；委托日期确认那一刻定下来；
    - `prices` 按产品定的单价：要是数，空串 = 清掉；没有看价权限的账号交来的不收。"""
    out = dict(edits) if isinstance(edits, dict) else {}
    answer = answer if isinstance(answer, dict) else {}
    picked = {str(k) for k in answer.get("picked") or []}
    defaults = {str(k) for k in answer.get("defaults") or []}
    out["picks"] = {"on": sorted(picked - defaults), "off": sorted(defaults - picked)}
    keys = dict(out.get("keys") or {})
    for key, text in (answer.get("head") or {}).items():
        key = str(key)
        if key in _HEAD_KEYS:
            keys[key] = str(text if text is not None else "").strip()
        elif key == "requirements":
            keys[key] = str(text if text is not None else "").rstrip()
    out["keys"] = keys
    said = ""
    if priced:
        prices = {str(k): str(v) for k, v in (out.get("prices") or {}).items()}
        for product, text in (answer.get("prices") or {}).items():
            product, text = str(product), str(text if text is not None else "").strip()
            if not text:
                prices.pop(product, None)
            elif _num(text) is None:
                said = said or PRICE_NOT_A_NUMBER.format(text=text)
            else:
                prices[product] = text
        out["prices"] = prices
    out["confirm"] = {"sig": signature(defaults), "at": str(at or "")}
    return out, said


def choice_payload(choice: Choice | None) -> dict | None:
    """确认窗要摆的那一份交给浏览器（名字跟着交，浏览器不抄字）。"""
    if choice is None:
        return None
    return {
        "title": CONFIRM_TITLE, "confirm_label": CONFIRM_LABEL, "labels": dict(HEAD_LABELS), "columns": dict(COLUMNS),
        "picked_shape": PICKED_SHAPE, "no_name": NO_NAME, "confirmed": bool(choice.confirmed),
        "priced": bool(choice.priced),
        "head": {k: str(v or "") for k, v in choice.head.items()},
        "prices": {str(k): str(v) for k, v in choice.prices.items()} if choice.priced else {},
        "rows": [{"key": c.key, "glass_no": c.glass_no, "config": c.config, "height": c.height, "width": c.width,
                  "qty": c.qty, "review": c.review_text(), "review_full": c.review_full(), "status": c.status,
                  "default": bool(c.default), "picked": bool(c.picked)} for c in choice.rows],
    }


def saved_stem(edits: dict | None) -> str:
    """「存进本单」时的文件名（不带后缀）：两位年月日 + 外协厂家 + 外协单。"""
    from bll.exports_outsource_xls import file_stem

    keys = (edits or {}).get("keys") or {}
    return file_stem(str(keys.get("outsourcer") or ""))


__all__ = ["FORM_KEY", "TITLE", "TITLE_COUNT_SHAPE", "NO_ROWS", "NONE_PICKED", "UNCONFIRMED", "CONFIRM_TITLE",
           "ADJUST_LABEL", "CONFIRM_LABEL", "HEAD_LABELS", "COLUMNS", "NO_NAME", "NOT_CONFIRMED_SAID", "WAITING_TEXT",
           "Candidate", "Choice", "Made", "match", "no_tokens", "remark_from", "candidates", "signature",
           "outsourced_count", "review_for", "collect", "apply_answer", "choice_payload", "saved_stem"]
