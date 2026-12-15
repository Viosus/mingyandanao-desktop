"""报价的输入从哪来：粘贴的规格、图纸、Excel 料单 → `QuoteItem`（2026-10-21 独立报价功能；订单料单那一条在
`service.new_from_order`）。

三条路，**全部零模型**（铁律 1：读数是程序的事）：
- `parse_pasted(text)`        销售粘进来的几行规格（微信、Excel、手打的都算）→ (items, problems)
- `items_from_drawing(path)`  DWG / DXF 图纸 → (items, problems)，读图走 `bll.dwg.service.open_drawing_full`
- `items_from_sheet(path)`    一份 Excel 料单 → (items, problems)，读法同导入（`bll/formats/column_map.read_material`）

报价页「要报价的文件」框里放的几份 + 「规格」那几行一起交给 `items_from_sources`（2026-10-22 报价页收成两块，
用户：「把图纸和规格放进去然后直出价格和价格明细」），判法见那个函数的文档串。

不猜（铁律 3，这一条压过一切）
------------------------------
- 读不出的格子留 None，**绝不填 0、绝不填一个看着像的数**；同时在 problems 里说一句是哪一行缺了什么。
- 两个数对不上（数量写了两个、孔数写了两个、同一个编号几个轮廓尺寸不一样、一行里有两段都像配置）
  ——**两个都不用**，那一格空着，problems 里把两个数都摆出来。人来定。
- 粘贴的一行读不全也照样交回这一行（缺的格空着），不丢行；只有表头那种「全是编号 / 配置 / 尺寸 / 数量这类字、
  一个数字都没有」的行不算一行规格，悄悄跳过。

粘贴的规格怎么读（`parse_pasted`）
--------------------------------
- 一个非空行 = 一行规格。先把全角数字、字母与「＊＋－．＃」换成半角（一个字换一个字，位置不变）。
- **尺寸 = 这一行第一个「A×B」**（×、x、X、*、＊ 都算乘号）。**前一个数是宽、后一个数是高**（2026-10-21 定：
  厂里的料单、合同、手写清单都是「宽×高」照写，程序不按大小去换，换错了磨边延米、超宽加价全错；
  真写反了由人在报价单上改）。紧跟着的第三个整数（`1200*1800*20`）是数量；后面写着 mm / 厘的是厚度，不当数量、
  也不当配置，原文留在备注里。
  没有 × 的「宽1200 高1800」也认。一行里还有第二个 A×B，不用、留在备注里、说一句。
- **数量**：第三个数、「20片 / 块 / 件 / 樘」、「数量 20」，都没有时取**尺寸后面唯一的那个单独的整数，
  而且它得是这一行最后一段**（`C1  5G+24A+6G  1500X2400  4`）。单独的整数不止一个就不取。
- **编号**：行首那一段像编号（字母打头带数字：GL-01、C1、BL-503、py-7A；或「1#-01」这种）。
- **配置**：剩下的段里带厚度（`quote_core.layers.thickness_sequence` 读得出）又带玻璃字样（钢、白、玻、中空、
  夹胶、Low-E、PVB、12A……或用「+」连着几层；只写「6mm」「8厘」的要数字打头，「开孔直径20mm」不算）的那一段；
  紧挨着它、只隔空白的「钢化」「超白」这类字并进来（隔着逗号、隔着尺寸的不并）。两段以上都像配置就不挑。
  读不出厚度的就不是配置（「钢化玻璃 1200×1800」——没写几厘，不替人补），说一句。
- **孔 / 缺口 / 门夹**（都是**每片**的个数）：「打孔2个」「3孔」「钻孔4」「缺口1个」「2个缺口」「门夹2个」「3孔2夹」。
  读出的数进 holes / notches / clamps，**原文照样留在备注里**——加价规则按备注里有没有「打孔」「异形」这类字
  判适不适用（`quote_core.match.rule_applies`），摘掉了规则就不加价了。
- 其余认不出的一律原样进 `remark`（取原文，不取换过半角的那份）。
- 每一格的出处都是「原件」，`source = Source("paste", "paste#行号", "粘贴第 N 行")`，key 是 `P<行号>`。
- 词表与正则写在本文件顶上（铁律 4 的例外，说在明处：本模块是这一笔新写的、配置模板不在这一笔的文件里；
  要让各厂自己改词表时挪进 config，代码层留同样的缺省）。

图纸怎么读（`items_from_drawing`）
--------------------------------
- 两份读法并起来：`pieces`（编号、数量、宽高、配置、加工图号：块属性 / 闭合多段线 / 散线围成的环 / 窗型表格）
  与 `features`（LINE 与 ARC 围成的轮廓上数的孔与门夹，外形按标注）。按 `features.norm_no` 归一后的编号对上。
- 宽高、数量、配置取 pieces；孔、门夹取 features（状态「图纸」）。**两边说的不一样时**：
  · 数量：features 是轮廓里写着的「2块」，pieces 对没写数量的轮廓是数出来几处（画了 1 处就是 1）——
    pieces 的数正好等于对上的轮廓个数、又不是块属性件时，取轮廓里写着的那个；别的不一样一律空着、说清。
  · 尺寸：一样（差不到 1mm）就用；features 那边是「按标注」改过的（人写明的尺寸，2026-10-20 电动门那条拍板）就用标注的；
    别的不一样一律空着、说清。pieces 自己把一个编号画成几种尺寸而留空的，不拿 features 的数去填。
  · 异形：pieces 说「轮廓外接矩形（异形）」的，宽高就是外接矩形，备注写「外接矩形（异形）」（按「异形」加价的规则
    靠这几个字），problems 里也说。**features 不报轮廓是不是正放的矩形**，只有 features 读到的那一片，
    宽高是它量的包围盒（或标注），程序判不出它是不是异形——说在明处，没法替它标。
- 只有 features 读到的一片（pieces 认不得 py-7A 这种编号）也成一行；**没写编号的闭合轮廓不成行**（可能是图框、
  详图的方框），只报一句有几个。pieces 归到「其他构件」的（型材之类）不进报价，报一句。
- 加工图不读尺寸那条（2026-09-14）由 pieces 自己守着：占位矩形里没有编号，不会被认成玻璃；
  落在加工图图框里的那几片 pieces 会带一句「宽高以料单为准」，原样进 problems。
- 读不了（文件不在、DWG 通道不通、DXF 坏了）→ `([], [原因])`，原因用 `open_drawing_full` 给的那一句，
  DWG 转不出来时再接 `service.channel_hint()` 那句（已经说过的不说两遍）；转换器报告的「几处实体转换失败」也交出去。
- 来源 `Source("drawing", "文件名#编号", "图纸「文件名」编号")`，key 是 `D1`、`D2`……

纯 bll、零 Qt（铁律 9），不写库、不写文件。
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal
from pathlib import Path

from bll.quote_core.layers import thickness_sequence
from bll.quote_core.model import QuoteItem, Source
from bll.quote_core.num import D
from bll.quote_core.process_words import HOLE_DIA_RE, fill_item


def process_text(item: QuoteItem) -> str:
    """交给 `fill_processes` 认加工的那一段：编号 + 备注 + 配置。

    编号也算（2026-12-03）：锦绣前程员工把孔夹「2孔3夹」、弯钢半径「R10767.44」写在料单编号那一列（编号下面一行），
    原先只看备注与配置，从订单料单、Excel 料单报价时孔费、门夹费、调弧费都漏了。"""
    return " ".join(x for x in (str(item.glass_no or ""), str(item.remark or ""), str(item.config or "")) if x)


def fill_processes(item: QuoteItem, text: str) -> QuoteItem:
    """这一行原文里写的加工（孔径、门夹种类、倒圆角、异形边、飞边涂黑、粘副框、覆膜、形状、弯弧半径，2026-12-02）
    填进条目空着的那几格（`quote_core.process_words`）；粘副框写明了粘哪几条边的，照宽高算出每片几延米
    （认边与算米同转合同那一份：`frame_text.edges_in_line` / `price_fill.frame_meters`）。"""
    fill_item(item, text)
    if "粘副框" in (item.processes or []) and item.frame_m is None and item.width_mm and item.height_mm:
        try:
            from bll.formats import frame_text, price_fill

            key = frame_text.edges_in_line(text)
            if key and key != "mixed":
                meters, _miss = price_fill.frame_meters(
                    [{"width_mm": item.width_mm, "height_mm": item.height_mm, "qty": 1}], key)
                if meters is not None:
                    item.frame_m = D(meters)
                    item.status.setdefault("frame_m", "程序推")
        except Exception:  # noqa: BLE001 - 认边出错就当没写，副框那一项照「缺几延米」说
            log.exception("报价认副框粘法出错")
    return item

log = logging.getLogger(__name__)

#: 每一格的出处
FROM_TEXT = "原件"
FROM_DRAWING = "图纸"

# ---------------------------------------------------------------- 粘贴：词表与正则

#: 全角 → 半角（一个字换一个字，原文与换过的那份逐字对得上，备注从原文取）
_FULLWIDTH = {0xFF10 + i: chr(0x30 + i) for i in range(10)}
_FULLWIDTH.update({0xFF21 + i: chr(0x41 + i) for i in range(26)})
_FULLWIDTH.update({0xFF41 + i: chr(0x61 + i) for i in range(26)})
_FULLWIDTH.update({0xFF0A: "*", 0xFF0B: "+", 0xFF0D: "-", 0xFF0E: ".", 0xFF03: "#", 0xFF0F: "/",
                   0xFF3F: "_", 0x3000: " ", 0x2014: "-", 0x2013: "-", 0x2212: "-",
                   0x2715: "×", 0x2716: "×"})
_FW = str.maketrans(_FULLWIDTH)

#: 分隔：空白之外，中英文的逗号、顿号、分号、竖线、冒号
_SEP = "，、；,;|:："
_CHUNK_RE = re.compile(rf"[^\s\x00{_SEP}]+(?:[ \t]*\+[ \t]*[^\s\x00{_SEP}]+)*")

_NUM = r"\d+(?:\.\d+)?"
_MM = r"(?:\s*(?:mm|MM|毫米))?"
_TIMES = r"\s*[×xX*]\s*"
_UNIT = r"(?:片|块|件|樘)"
#: 第一个 A×B（可带第三个整数当数量）。前面不许紧挨字母数字小数点（GL01x… 不是尺寸），后面不许紧跟字母数字「+」
#: （「2×1.52PVB+6」那种是配置里的层，不是尺寸）
_SIZE_RE = re.compile(
    rf"(?<![0-9A-Za-z.])({_NUM}){_MM}{_TIMES}({_NUM}){_MM}"
    rf"(?:{_TIMES}(?:(\d+)(?![\d.])(?!\s*(?:mm|MM|毫米|厘))(?:\s*{_UNIT})?|({_NUM})\s*(?:mm|MM|毫米|厘)))?"
    r"(?![0-9A-Za-z.+])")
_WIDTH_RE = re.compile(rf"宽(?:度)?\s*[:：]?\s*({_NUM}){_MM}")
_HEIGHT_RE = re.compile(rf"高(?:度)?\s*[:：]?\s*({_NUM}){_MM}")

_QTY_RES = (
    re.compile(rf"(?:数量|片数|块数)\s*[:：]?\s*(\d+)(?![\d.])\s*{_UNIT}?"),
    re.compile(rf"(?<![\d.])(\d+)\s*{_UNIT}"),
)
#: 「3孔2夹」（员工合同上的写法）：孔与门夹一起
_HOLE_CLAMP_RE = re.compile(r"(?<![\d.])(\d+)\s*孔\s*(\d+)\s*夹(?![胶层丝])")
_HOLE_RES = (
    re.compile(r"(?:打孔|钻孔|开孔)\s*[:：]?\s*(\d+)(?![\d.])\s*(?:个|孔)?"),
    re.compile(r"(?<![\d.])(\d+)\s*个?\s*孔(?![径距位边洞])"),
)
_NOTCH_RES = (
    re.compile(r"缺口\s*[:：]?\s*(\d+)(?![\d.])\s*个?"),
    re.compile(r"(?<![\d.])(\d+)\s*个?\s*缺口"),
)
_CLAMP_RES = (
    re.compile(r"门夹\s*[:：]?\s*(\d+)(?![\d.])\s*个?"),
    re.compile(r"(?<![\d.])(\d+)\s*个?\s*门夹"),
)

#: 像编号：字母打头带数字（GL-01 / C1 / BL-503 / py-7A / B-XY-01），或「1#-01」这种数字加井号
_CODE_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9]*(?:[-_#][A-Za-z0-9]+)*|\d+#(?:-?[A-Za-z0-9]+)*)$")

#: 玻璃字样：一段里带厚度又带这些字之一（或用「+」连着几层）才算配置
_GLASS_RE = re.compile(
    r"钢|玻|白|中空|夹胶|夹层|胶片|镀膜|彩釉|釉|均质|浮法|透明|超白|"
    r"(?i:low-?e|pvb|sgp)|\d\s*(?:A|Ar|G)(?![A-Za-z])")
#: 只写了「6mm」「8厘」的也算配置，但得是**数字打头**的那一段——「开孔直径20mm」里的 mm 不是玻璃厚度
_THICK_ONLY_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:mm|MM|毫米|厘)")
#: 没有数字、紧挨着配置那一段也并进配置的字（「6mm 钢化」）
_GLASS_WORD_RE = re.compile(r"钢化|半钢|钢|超白|白玻|中空|夹胶|夹层|镀膜|彩釉|均质|浮法|玻璃|(?i:low-?e|pvb|sgp)")

#: 表头里的字：一行全是这些、一个数字都没有，就是表头
_HEADER_WORDS = ("编号", "序号", "配置", "规格", "尺寸", "宽", "高", "数量", "片数", "块数", "备注", "名称", "产品",
                 "面积", "单价", "金额", "加工", "型号", "楼层", "位置", "单位", "玻璃", "厚度", "mm", "MM")

_FREE, _KEEP, _USED = 0, 1, 2


class _Line:
    """一行粘贴文字：原文、换过半角的那份、每个字的去向（没用 / 用了但留在备注里 / 用掉了）。"""

    def __init__(self, raw: str):
        self.raw = raw
        self.norm = raw.translate(_FW)
        self.state = [_FREE] * len(self.norm)

    def work(self) -> str:
        """还没用掉的字原样、用过的换成 \\x00（挡住后面的正则，也挡住「挨着」的判断）。"""
        return "".join(c if s == _FREE else "\x00" for c, s in zip(self.norm, self.state))

    def take(self, start: int, end: int, *, keep: bool = False) -> None:
        mark = _KEEP if keep else _USED
        for i in range(start, end):
            if self.state[i] == _FREE:
                self.state[i] = mark

    def use(self, start: int, end: int) -> None:
        """先前标成「留在备注里」的那几个字改成用掉（数量采用了，就不再在备注里重复）。"""
        for i in range(start, end):
            if self.state[i] == _KEEP:
                self.state[i] = _USED

    def remark(self) -> str:
        """没用掉的字 + 孔缺口门夹那几句，取**原文**，按空白与分隔符拆开再用一个空格接起来。"""
        kept = "".join(c if s != _USED else " " for c, s in zip(self.raw, self.state))
        parts = [p for p in re.split(rf"[\s{_SEP}]+", kept) if p]
        return " ".join(parts)


def _int(text: str) -> int | None:
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _is_header(norm: str) -> bool:
    if re.search(r"\d", norm):
        return False
    tokens = [t for t in re.split(rf"[\s{_SEP}()（）]+", norm) if t]
    return bool(tokens) and all(any(w in t for w in _HEADER_WORDS) for t in tokens)


def _counts(line: _Line, regexes) -> list[tuple[int, int, int]]:
    """几条正则依次在还没用掉的字上找，找到的都记下 (个数, 起, 止)，那几个字先标成「留在备注里」
    （后面的正则就碰不到它们了；数量那一种采用了才改成用掉）。"""
    found: list[tuple[int, int, int]] = []
    for rx in regexes:
        for m in list(rx.finditer(line.work())):
            n = _int(m.group(1))
            if n is None:
                continue
            found.append((n, m.start(), m.end()))
            line.take(m.start(), m.end(), keep=True)
    return found


def _one(values: list[int]) -> tuple[int | None, bool]:
    """(唯一的那个数, 是不是写了几个不一样的)。"""
    uniq = list(dict.fromkeys(values))
    if not uniq:
        return None, False
    if len(uniq) == 1:
        return uniq[0], False
    return None, True


def _fmt_dec(v: Decimal | None) -> str:
    if v is None:
        return ""
    v = v.normalize()
    if v == v.to_integral_value():
        v = v.quantize(Decimal(1))
    return format(v, "f")


def parse_pasted(text: str) -> tuple[list[QuoteItem], list[str]]:
    """粘贴的几行规格 → (每行一个 QuoteItem, 读不全 / 说不清的那几句)。零模型、不抛。"""
    items: list[QuoteItem] = []
    problems: list[str] = []
    for idx, raw in enumerate(str(text or "").splitlines()):
        no = idx + 1
        if not raw.strip():
            continue
        line = _Line(raw)
        if _is_header(line.norm):
            continue
        item, said = _parse_line(line, no)
        items.append(item)
        problems.extend(said)
    return items, problems


def _parse_line(line: _Line, no: int) -> tuple[QuoteItem, list[str]]:
    said: list[str] = []
    missing: list[str] = []
    details: list[str] = []
    status: dict[str, str] = {}
    width = height = None
    qty_values: list[int] = []
    size_end = -1

    # —— 尺寸：第一个 A×B（第三个整数是数量）——
    sizes = list(_SIZE_RE.finditer(line.work()))
    if sizes:
        m = sizes[0]
        width, height = D(m.group(1)), D(m.group(2))
        if m.group(3) is not None:
            n = _int(m.group(3))
            if n is not None:
                qty_values.append(n)
        if m.group(4) is not None:      # 「1200×1800×6mm」：第三个是厚度，原文留在备注里，不当数量也不当配置
            line.take(m.start(), m.start(4))
            line.take(m.start(4), m.end(), keep=True)
        else:
            line.take(m.start(), m.end())
        size_end = m.end()
        for extra in sizes[1:]:
            said.append(f"第 {no} 行另有一个尺寸「{line.raw[extra.start():extra.end()].strip()}」，"
                        "用的是第一个，这一个留在备注里")
    else:
        mw, mh = _WIDTH_RE.search(line.work()), _HEIGHT_RE.search(line.work())
        if mw and mh:
            width, height = D(mw.group(1)), D(mh.group(1))
            line.take(mw.start(), mw.end())
            line.take(mh.start(), mh.end())
            size_end = max(mw.end(), mh.end())
    if width is not None and height is not None and (width <= 0 or height <= 0):
        details.append(f"尺寸写的是 {_fmt_dec(width)}×{_fmt_dec(height)}")
        width = height = None
    if width is not None and height is not None:
        status["width"] = status["height"] = FROM_TEXT
    else:
        width = height = None
        missing.append("尺寸")

    # —— 孔 / 缺口 / 门夹（每片的个数）：原文留在备注里 ——
    holes_found: list[int] = []
    clamps_found: list[int] = []
    for m in list(_HOLE_CLAMP_RE.finditer(line.work())):
        holes_found.append(int(m.group(1)))
        clamps_found.append(int(m.group(2)))
        line.take(m.start(), m.end(), keep=True)
    holes_found += [n for n, _s, _e in _counts(line, _HOLE_RES)]
    notches_found = [n for n, _s, _e in _counts(line, _NOTCH_RES)]
    clamps_found += [n for n, _s, _e in _counts(line, _CLAMP_RES)]
    counts: dict[str, int | None] = {}
    for field, word, values in (("holes", "孔数", holes_found), ("notches", "缺口数", notches_found),
                                ("clamps", "门夹数", clamps_found)):
        value, clash = _one(values)
        counts[field] = value
        if clash:
            said.append(f"第 {no} 行{word}写了 {'、'.join(str(v) for v in dict.fromkeys(values))} 几个不一样的数，"
                        "没取")
        elif value is not None:
            status[field] = FROM_TEXT

    # —— 孔径那一截留在备注里、不参与挑配置（2026-12-02：「孔径20、30mm」里的「30mm」原先像一段厚度）——
    for m in list(HOLE_DIA_RE.finditer(line.work())):
        line.take(m.start(), m.end(), keep=True)

    # —— 数量：「20片」「数量 20」（采用了才从备注里拿掉；几个数对不上就都留在备注里）——
    qty_spans = _counts(line, _QTY_RES)
    qty_values += [n for n, _s, _e in qty_spans]

    # —— 编号：行首那一段 ——
    work = line.work()
    chunks = [(m.start(), m.end(), m.group(0)) for m in _CHUNK_RE.finditer(work)]
    glass_no = ""
    if chunks:
        s, e, tok = chunks[0]
        lead = line.norm[:s]
        if not lead.strip(f" \t{_SEP}") and _CODE_RE.match(tok) and re.search(r"\d", tok) and len(tok) <= 24:
            glass_no = tok
            line.take(s, e)
            chunks = chunks[1:]
            status["glass_no"] = FROM_TEXT

    # —— 配置：带厚度又带玻璃字样的那一段（紧挨着的「钢化」这类并进来）——
    config, config_note, chunks = _pick_config(line, chunks)
    if config:
        status["config"] = FROM_TEXT
    else:
        missing.append("玻璃配置")
        if config_note:
            details.append(config_note)

    # —— 数量还没有：尺寸后面唯一的单独整数，而且是最后一段 ——
    if not qty_values:
        lone = [c for c in chunks if re.fullmatch(r"\d+", c[2]) and c[0] >= size_end]
        if len(lone) == 1 and chunks and lone[0] is chunks[-1]:
            n = _int(lone[0][2])
            if n is not None:
                qty_values.append(n)
                line.take(lone[0][0], lone[0][1], keep=True)
                qty_spans.append((n, lone[0][0], lone[0][1]))
        elif len(lone) > 1:
            details.append(f"{'、'.join(c[2] for c in lone)} 分不清哪个是数量")
    qty, clash = _one(qty_values)
    if clash:
        details.append(f"数量写了 {'、'.join(str(v) for v in dict.fromkeys(qty_values))} 几个不一样的数")
    elif qty == 0:
        details.append("数量写的是 0")
        qty = None
    elif qty is not None:
        for _n, s, e in qty_spans:
            line.use(s, e)
    if qty is None:
        missing.append("数量")
    else:
        status["qty"] = FROM_TEXT

    if missing:
        said.insert(0, f"第 {no} 行没读出{'、'.join(missing)}" + (f"（{'；'.join(details)}）" if details else ""))
    item = QuoteItem(
        key=f"P{no}", glass_no=glass_no, config=config, width_mm=width, height_mm=height, qty=qty,
        holes=counts["holes"], notches=counts["notches"], clamps=counts["clamps"], remark=line.remark(),
        source=Source("paste", f"paste#{no}", f"粘贴第 {no} 行"), status=status)
    fill_processes(item, line.norm)
    return item, said


def _pick_config(line: _Line, chunks: list[tuple[int, int, str]]
                 ) -> tuple[str, str, list[tuple[int, int, str]]]:
    """从剩下的段里挑配置。返回 (配置, 读不出时的那半句, 没被挑走的段)。

    一段带厚度又带玻璃字样 = 候选；只隔空白的相邻段（候选，或「钢化」这种没数字的玻璃字）并成一组。
    恰好一组带候选才是配置；两组以上不替人挑。"""
    work = line.work()

    def candidate(tok: str) -> bool:
        return bool(thickness_sequence(tok)) and (
            "+" in tok or bool(_GLASS_RE.search(tok)) or bool(_THICK_ONLY_RE.match(tok)))

    def glassy(tok: str) -> bool:
        return not re.search(r"\d", tok) and bool(_GLASS_WORD_RE.search(tok))

    groups: list[list[int]] = []
    cur: list[int] = []
    for i, (s, e, tok) in enumerate(chunks):
        if candidate(tok) or glassy(tok):
            if cur:
                gap = work[chunks[cur[-1]][1]:s]
                if gap.strip(" \t") == "":
                    cur.append(i)
                    continue
                groups.append(cur)
            cur = [i]
        else:
            if cur:
                groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    real = [g for g in groups if any(candidate(chunks[i][2]) for i in g)]
    if len(real) == 1:
        g = real[0]
        s, e = chunks[g[0]][0], chunks[g[-1]][1]
        config = line.norm[s:e].strip()
        line.take(s, e)
        rest = [c for i, c in enumerate(chunks) if i not in g]
        return config, "", rest
    if len(real) > 1:
        texts = "」「".join(line.norm[chunks[g[0]][0]:chunks[g[-1]][1]].strip() for g in real)
        return "", f"有 {len(real)} 段都像配置：「{texts}」", chunks
    words = [chunks[i][2] for g in groups for i in g]
    if words:
        return "", f"「{' '.join(words)}」里没写厚度", chunks
    return "", "", chunks


# ---------------------------------------------------------------- 图纸

def _is_dwg(path: Path) -> bool:
    if path.suffix.lower() == ".dwg":
        return True
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"AC10"
    except OSError:
        return False


def _f(value) -> Decimal | None:
    """图纸上的数（float，已按 2 位取过）→ Decimal；读不出 None。"""
    v = D(value)
    return None if v is None or v <= 0 else v


def _same(a: tuple[Decimal, Decimal], b: tuple[Decimal, Decimal], tol: Decimal = Decimal(1)) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def _size_text(size: tuple[Decimal, Decimal]) -> str:
    return f"{_fmt_dec(size[0])}×{_fmt_dec(size[1])}"


def _uniq_sizes(sizes: list[tuple[Decimal, Decimal]]) -> list[tuple[Decimal, Decimal]]:
    out: list[tuple[Decimal, Decimal]] = []
    for s in sizes:
        if not any(_same(s, o) for o in out):
            out.append(s)
    return out


def _qty_of(piece, figs) -> tuple[int | None, str]:
    """(数量, 对不上时的那一句)。判据见文件头「数量」那条。"""
    p_qty = getattr(piece, "qty", None) if piece is not None else None
    p_qty = p_qty if isinstance(p_qty, int) and p_qty > 0 else None
    f_qtys = [f.qty for f in figs]
    f_qty = sum(f_qtys) if figs and all(isinstance(q, int) and q > 0 for q in f_qtys) else None
    if f_qty is None:
        return p_qty, ""
    if p_qty is None or p_qty == f_qty:
        return f_qty, ""
    if getattr(piece, "method", "") != "block" and p_qty == len(figs):
        return f_qty, ""        # pieces 数的是画了几处轮廓，轮廓里写着块数，取写着的
    return None, f"数量对不上：编号清单是 {p_qty} 片，轮廓里写着 {f_qty} 块"


def _size_of(piece, figs) -> tuple[tuple[Decimal, Decimal] | None, str]:
    """(宽高, 对不上时的那一句)。判据见文件头「尺寸」那条。"""
    p_size = None
    if piece is not None:
        w, h = _f(piece.width), _f(piece.height)
        if w is not None and h is not None:
            p_size = (w, h)
    f_sizes = [(w, h) for w, h in ((_f(f.width), _f(f.height)) for f in figs) if w is not None and h is not None]
    f_uniq = _uniq_sizes(f_sizes)
    by_dim = any("按标注" in s for f in figs for s in (f.flags or []))
    if p_size is not None:
        if not f_uniq or all(_same(p_size, s) for s in f_uniq):
            return p_size, ""
        if len(f_uniq) == 1 and by_dim:
            return f_uniq[0], ""    # 轮廓量出来的与标注对不上时按标注（features 的拍板），那一句在 features 的 flags 里
        return None, ("尺寸对不上：编号清单是 " + _size_text(p_size) + "，轮廓量出来是 "
                      + " / ".join(_size_text(s) for s in f_uniq))
    if piece is not None and any("种尺寸" in s for s in (piece.flags or [])):
        return None, ""             # pieces 自己说了画成几种尺寸、宽高留空，不拿轮廓的数去填
    if len(f_uniq) == 1:
        return f_uniq[0], ""
    if len(f_uniq) > 1:
        return None, "这个编号的几个轮廓尺寸不一样：" + " / ".join(_size_text(s) for s in f_uniq)
    return None, ""


def _count_of(figs, attr: str, word: str) -> tuple[int | None, str]:
    figs = [f for f in figs if getattr(f, "counted", True)]      # 沿线走出来的那几片没数孔与门夹（2026-10-28）：不当 0
    if not figs:
        return None, ""
    values = list(dict.fromkeys(int(getattr(f, attr) or 0) for f in figs))
    if len(values) == 1:
        return values[0], ""
    return None, f"这个编号的几个轮廓{word}不一样（{'、'.join(str(v) for v in values)}）"


def _drawing_item(key: str, name: str, piece, figs) -> tuple[QuoteItem, str]:
    """一片（一个编号）→ (QuoteItem, problems 里那一句或空串)。"""
    glass_no = str(piece.glass_no if piece is not None else figs[0].glass_no or "")
    reasons: list[str] = []
    flags: list[str] = []
    status: dict[str, str] = {"glass_no": FROM_DRAWING} if glass_no else {}

    config = ""
    if piece is not None and str(piece.config or "").strip():
        if any("处配置写得不一样" in s for s in (piece.flags or [])):
            config = ""              # 同一个编号几处配置写得不一样：那一句在 pieces 的 flags 里，不替人挑
        else:
            config = str(piece.config).strip()
    size, size_note = _size_of(piece, figs)
    qty, qty_note = _qty_of(piece, figs)
    holes, holes_note = _count_of(figs, "holes", "孔数")
    clamps, clamps_note = _count_of(figs, "clamps", "门夹数")

    if piece is not None:
        flags.extend(str(s) for s in (piece.flags or []))
    for f in figs:
        flags.extend(str(s) for s in (f.flags or []))
    flags = list(dict.fromkeys(flags))
    size_said = any(("尺寸读不出" in s or "宽高列留空" in s) for s in flags)

    missing = []
    if size is None and not size_said and not size_note:
        missing.append("尺寸")
    if qty is None and not qty_note:
        missing.append("数量")
    if not config:
        missing.append("玻璃配置")
    if missing:
        reasons.append("没读出" + "、".join(missing))
    for note in (size_note, qty_note, holes_note, clamps_note):
        if note:
            reasons.append(note)
    if config and not thickness_sequence(config):
        reasons.append(f"配置「{config}」读不出厚度")
    reasons.extend(flags)

    irregular = piece is not None and "异形" in str(getattr(piece, "size_from", "") or "") and size is not None
    remark_bits: list[str] = []
    if piece is not None and str(getattr(piece, "note", "") or "").strip():
        remark_bits.append(str(piece.note).strip())
    if holes:
        dias = list(dict.fromkeys(d for f in figs for d in (f.hole_dias or [])))
        remark_bits.append(f"打孔{holes}个" + (f"（孔径 {'、'.join(_fmt_dec(D(d)) for d in dias)}mm）" if dias else ""))
    if clamps:
        remark_bits.append(f"门夹{clamps}个")
    if irregular:
        remark_bits.append("外接矩形（异形）")
    drawing_nos = []
    if piece is not None and str(getattr(piece, "drawing_no", "") or "").strip():
        drawing_nos.append(f"加工图 {str(piece.drawing_no).strip()}")
    drawing_nos.extend(f"图{f.drawing_no}" for f in figs if f.drawing_no)
    remark_bits.extend(dict.fromkeys(drawing_nos))
    remark_bits.extend(dict.fromkeys(t for f in figs for t in (f.texts or []) if str(t).strip()))

    width = height = None
    if size is not None:
        width, height = size
        status["width"] = status["height"] = FROM_DRAWING
    if qty is not None:
        status["qty"] = FROM_DRAWING
    if config:
        status["config"] = FROM_DRAWING
    if holes is not None:
        status["holes"] = FROM_DRAWING
    if clamps is not None:
        status["clamps"] = FROM_DRAWING

    label = glass_no or "没写编号的一片"
    item = QuoteItem(
        key=key, glass_no=glass_no, config=config, width_mm=width, height_mm=height, qty=qty,
        holes=holes, notches=None, clamps=clamps, remark="；".join(dict.fromkeys(remark_bits)),
        source=Source("drawing", f"{name}#{glass_no}", f"图纸「{name}」{glass_no}"), status=status)
    # 逐片加工费要的几样（2026-12-02）：每个孔多大、什么形（计费加量）、弯弧半径（调弧费）都是图上程序量的
    if holes:
        # 同一个编号画了几处：几处量的孔径一样、个数也对得上才用（不一样就空着，打孔费那一项说缺孔径）
        sets = {tuple(D(x) for x in f.hole_dias) for f in figs if f.hole_dias}
        if len(sets) == 1:
            dias = list(next(iter(sets)))
            if len(dias) == holes and all(d is not None for d in dias):
                item.hole_dias = dias
                status["hole_dias"] = FROM_DRAWING
    kinds = [str(getattr(f, "kind", "") or "") for f in figs if getattr(f, "kind", "")]
    if kinds and len(set(kinds)) == 1:
        item.shape = kinds[0]
        status["shape"] = FROM_DRAWING
    elif irregular:
        item.shape = "异形"
        status["shape"] = FROM_DRAWING
    radii = {D(getattr(f, "radius", None)) for f in figs if getattr(f, "radius", None)}
    if len(radii) == 1:
        item.bend_radius = radii.pop()
        status["bend_radius"] = FROM_DRAWING
    fill_processes(item, item.remark)
    said = f"图纸「{name}」{label}：{'；'.join(reasons)}" if reasons else ""
    return item, said


def items_from_drawing(path) -> tuple[list[QuoteItem], list[str]]:
    """一份 DWG / DXF → (每个编号一行 QuoteItem, 要人看的那几句)。读不了回 ([], [原因])。零模型、不抛。"""
    from bll import errtext
    from bll.dwg import service
    from bll.dwg.features import norm_no

    src = Path(str(path))
    name = src.name
    try:
        read = service.open_drawing_full(src)
    except Exception as exc:  # noqa: BLE001 - open_drawing_full 说好不抛；真抛了也只说人话
        log.exception("报价读图纸失败：%s", src)
        return [], [f"图纸「{name}」读不出来：{errtext.said(exc)}"]
    if read is None or getattr(read, "doc", None) is None:
        why = str(getattr(read, "why", "") or "").strip() or "这份图纸读不出来。"
        if src.is_file() and not getattr(read, "dxf_path", "") and _is_dwg(src):
            try:
                hint = service.channel_hint()
            except Exception:  # noqa: BLE001 - 通道现状都查不了就不接那一句
                hint = ""
            if hint and hint.rstrip("。") not in why:
                why = why.rstrip("。") + "。" + hint
        return [], [f"图纸「{name}」读不出来：{why}"]

    problems: list[str] = []
    dxf_path = str(getattr(read, "dxf_path", "") or "")
    if dxf_path and Path(dxf_path) != src:
        try:
            problems.extend(f"图纸「{name}」：{s}" for s in service.conversion_notes(dxf_path))
        except Exception:  # noqa: BLE001
            pass
    px = getattr(read, "pieces", None)
    fx = getattr(read, "features", None)
    pieces = list(getattr(px, "pieces", None) or []) + list(getattr(px, "labels_only", None) or [])
    figures = list(getattr(fx, "figures", None) or [])

    by_no: dict[str, list] = {}
    unlabeled = 0
    for f in figures:
        k = norm_no(f.glass_no)
        if not k:
            unlabeled += 1
            continue
        by_no.setdefault(k, []).append(f)

    items: list[QuoteItem] = []
    for p in pieces:
        figs = by_no.pop(norm_no(p.glass_no), [])
        item, said = _drawing_item(f"D{len(items) + 1}", name, p, figs)
        items.append(item)
        if said:
            problems.append(said)
    for figs in by_no.values():
        item, said = _drawing_item(f"D{len(items) + 1}", name, None, figs)
        items.append(item)
        if said:
            problems.append(said)

    if unlabeled:
        problems.append(f"图纸「{name}」上还有 {unlabeled} 个没写编号的闭合轮廓，没列进报价")
    others = list(getattr(px, "others", None) or [])
    if others:
        problems.append(f"图纸「{name}」上有 {len(others)} 种带编号的构件不像玻璃编号（型材之类），没列进报价")
    for t in list(getattr(px, "config_texts", None) or []):
        problems.append(f"图纸「{name}」上写着配置「{t}」，没归到具体哪一片")
    problems.extend(f"图纸「{name}」：{s}" for s in (getattr(px, "unreadable", None) or []))
    if fx is None:
        problems.append(f"图纸「{name}」上的孔与门夹没数成，孔数、门夹数空着")
    else:
        problems.extend(f"图纸「{name}」：{s}" for s in (getattr(fx, "flags", None) or []))
    if not items:
        note = str(getattr(px, "note", "") or "").strip()
        problems.insert(0, f"图纸「{name}」上没读出玻璃" + (f"：{note}" if note else "。"))
    return items, problems


# ---------------------------------------------------------------- Excel 料单（2026-10-22）

def items_from_sheet(path, *, prefer_given_area: bool = False, conn=None) -> tuple[list[QuoteItem], list[str]]:
    """一份 Excel 料单 → (每一行一条 QuoteItem, 要人看的那几句)。不抛。

    读法与导入、核对同一个（`bll/formats/column_map.read_material`，2026-12-15：固定版式照列位读，客户的表头照记下的读、
    没记过的问一次模型认列——数照样逐格取自原件；`column_map.without_model()` 里不问，按订单文件夹报价那条路），文件框里勾了哪几张工作表照
    `bll/formats/sheet_pick` 读（调用方在 `sheet_pick.only` 里调）。每一格都写在原件上，出处「原件」。
    `conn`：记下的表头在哪个库（不给就自己开一条）。
    `prefer_given_area`：area_first 口径（老算法）时传 True，原件写了单片面积就用原件的（同 `engine.items_from_lines`）。
    原件写着的单价与金额不用——价由价目表 / 成本模型算（这里只取规格）。
    """
    from bll.formats import column_map

    src = Path(str(path))
    name = src.name
    got = column_map.read_material(src, conn=conn)     # 永不抛
    ml = got.ml
    problems = [f"「{name}」：{w}" for w in ((ml.warnings if ml is not None else None) or [])]
    if ml is not None and got.problem and not got.fixed:
        problems.append(f"「{name}」：{got.problem.rstrip('。')}。")
    items: list[QuoteItem] = []
    for sheet in (ml.sheets if ml is not None else []):
        for ln in sheet.lines:
            n = len(items) + 1
            w, h = D(ln.width_mm), D(ln.height_mm)
            given = D(ln.piece_area_m2)
            use_given = given is not None and (prefer_given_area or w is None or h is None)
            qty = ln.qty if isinstance(ln.qty, int) and ln.qty > 0 else None
            status = {}
            for field_name, present in (("glass_no", bool(ln.glass_no)), ("config", bool(ln.product_config)),
                                         ("width", w is not None), ("height", h is not None),
                                         ("qty", qty is not None), ("area", use_given)):
                if present:
                    status[field_name] = FROM_TEXT
            where = f"「{name}」{sheet.sheet_name} 第 {ln.seq} 行" if ln.seq else f"「{name}」第 {n} 行"
            item = QuoteItem(
                key=f"S{n}", glass_no=str(ln.glass_no or "").strip(), config=str(ln.product_config or "").strip(),
                width_mm=w, height_mm=h, qty=qty, piece_area_m2=given if use_given else None,
                remark=str(ln.remark or "").strip(),
                source=Source("sheet", f"{name}#{n}", where), status=status)
            items.append(fill_processes(item, process_text(item)))
    if not items:
        problems.insert(0, f"「{name}」里没读出逐片明细。")
    return items, problems


# ---------------------------------------------------------------- Word 表格（2026-12-02）

#: 认 Word 表的表头（去空白、去括号里的单位之后）：配置那一列、合在一格的尺寸、编号、数量、面积、备注
_WORD_CONFIG_HEADS = ("产品名称", "玻璃配置", "产品配置", "配置", "品名", "规格型号", "产品规格", "名称", "产品")
_WORD_SIZE_HEADS = ("尺寸", "规格尺寸", "规格")
_WORD_NO_HEADS = ("编号", "玻璃编号", "位置", "标识", "序号")
_WORD_QTY_HEADS = ("数量", "片数", "块数", "件数")
_WORD_AREA_HEADS = ("面积", "平方米", "平方数", "平方")
_WORD_REMARK_HEADS = ("备注", "加工要求", "说明")
_WORD_TOTAL_RE = re.compile(r"合\s*计|总\s*计|小\s*计")


def _head_word(cell) -> str:
    s = re.sub(r"[\s（(][^）)]*[）)]", "", str(cell or "")).strip()
    return re.sub(r"\s+", "", s)


def _word_header(rows: list[list[str]]) -> tuple[int, dict] | None:
    """(表头那一行, 列位)：要认得出配置那一列，外加合在一格的尺寸、或分开的宽与高。"""
    from bll.parsers.piece_table import _map_header_cell

    for r, row in enumerate(rows[:5]):
        cols: dict[str, int] = {}
        for c, cell in enumerate(row):
            w = _head_word(cell)
            if not w:
                continue
            if w in _WORD_CONFIG_HEADS and "config" not in cols:
                cols["config"] = c
            elif w in _WORD_SIZE_HEADS and "size" not in cols:
                cols["size"] = c
            elif w in _WORD_NO_HEADS and "no" not in cols:
                cols["no"] = c
            elif w.startswith(_WORD_QTY_HEADS) and "qty" not in cols:
                cols["qty"] = c
            elif w.startswith(_WORD_AREA_HEADS) and "area" not in cols:
                cols["area"] = c
            elif w in _WORD_REMARK_HEADS and "remark" not in cols:
                cols["remark"] = c
            else:
                got: dict[str, int] = {}
                _map_header_cell(w, got, c)
                for name in ("width_mm", "height_mm"):
                    if name in got and name not in cols:
                        cols[name] = c
        if "config" in cols and ("size" in cols or {"width_mm", "height_mm"} <= set(cols)):
            return r, cols
    return None


def items_from_word(path, *, name: str = "") -> tuple[list[QuoteItem], list[str]]:
    """一份 Word（.docx / 老版 .doc）里的表 → 条目（2026-12-02 用户拍板「收 Word 表格」：询价单、旧报价单）。零模型、不抛。

    表头要认得出产品名称（配置）那一列和尺寸（合在一格的「3890×3270 R≥4000」，或分开的宽、高）；
    **写着的单价、金额不采用**（同 Excel 料单：价由价目表 / 成本模型算）；有片数时面积照宽 × 高算，
    没写片数、只写了这一行的总面积（信义报价单那种）就按总面积算（`total_area_m2`）。尺寸那一格的「R≥4000」、
    备注里的孔径、门夹、贴膜这类照 `fill_processes` 认。"""
    from bll import errtext
    from bll.formats import content as content_mod

    src = Path(str(path))
    shown = name or src.name
    try:
        c = content_mod.read_content(src)
    except Exception as exc:  # noqa: BLE001 - read_content 说好不抛；真抛了只说人话
        log.exception("报价读 Word 失败：%s", src)
        return [], [f"「{shown}」读不出来：{errtext.said(exc)}"]
    if not c.ok:
        return [], [f"「{shown}」读不出来：{c.note or '没读出内容'}"]
    items: list[QuoteItem] = []
    problems: list[str] = []
    seen_table = False
    for tname, rows in c.grids:
        head = _word_header([[str(x) for x in row] for row in rows])
        if head is None:
            continue
        seen_table = True
        r0, cols = head

        def cell(row, key):
            i = cols.get(key)
            return str(row[i]).strip() if i is not None and i < len(row) else ""

        for at, row in enumerate(rows[r0 + 1:], start=r0 + 2):
            row = [str(x) for x in row]
            config = cell(row, "config")
            if not config or _WORD_TOTAL_RE.search(config) or _WORD_TOTAL_RE.search(" ".join(row[:2])):
                continue
            n = len(items) + 1
            size_text = cell(row, "size").translate(_FW)
            w = h = None
            rest = ""
            if size_text:
                m = _SIZE_RE.search(size_text)
                if m:
                    w, h = D(m.group(1)), D(m.group(2))
                    rest = (size_text[:m.start()] + " " + size_text[m.end():]).strip()   # 「R≥4000」这类留进备注
                else:
                    rest = size_text
            else:
                w, h = _f(cell(row, "width_mm")), _f(cell(row, "height_mm"))
            qty = _int(cell(row, "qty")) if cell(row, "qty") else None
            qty = qty if qty and qty > 0 else None
            area = _f(cell(row, "area"))
            status = {"config": FROM_TEXT}
            if w is not None and h is not None:
                status["width"] = status["height"] = FROM_TEXT
            if qty is not None:
                status["qty"] = FROM_TEXT
            no = cell(row, "no")
            item = QuoteItem(
                key=f"W{n}", glass_no=no if no and _CODE_RE.match(no) else "", config=config,
                width_mm=w, height_mm=h, qty=qty,
                total_area_m2=area if (qty is None and area is not None and area > 0) else None,
                remark=" ".join(x for x in (rest, cell(row, "remark")) if x),
                source=Source("word", f"{shown}#{n}", f"「{shown}」{tname} 第 {at} 行"), status=status)
            if item.total_area_m2 is not None:
                item.status["area"] = FROM_TEXT
            fill_processes(item, " ".join(x for x in (no, size_text, cell(row, "remark"), config) if x))
            missing = [word for word, ok in (("尺寸", w is not None and h is not None),
                                             ("片数或面积", item.qty is not None or item.total_area_m2 is not None)) if not ok]
            if missing:
                problems.append(f"「{shown}」第 {n} 条没读出{'、'.join(missing)}")
            items.append(item)
    if not seen_table:
        problems.insert(0, f"「{shown}」里没认出带产品名称和尺寸的表。")
    elif not items:
        problems.insert(0, f"「{shown}」的表里没读出一条玻璃。")
    return items, problems


# ---------------------------------------------------------------- 几份来源并成一份（2026-10-22）

#: 认不得时那一句（只说原因，铁律 12）。2026-12-07 起 PDF、图片、扫描件、CSV、网页表格都读，剩下的只有
#: PowerPoint、压缩包没解开的、认不出是什么的文件
UNSUPPORTED = "报不了价：这种文件里读不出玻璃明细"
#: 扫描件、图片这一次没读（明说不叫模型的那条路：按订单文件夹报价时审单没读过这一份）
NOT_READ_VISUAL = "是扫描件或图片，审单还没读过，这一次没有读"

#: `sniff` 的档 → 报价怎么读
_KIND_OF = {"drawing": "drawing", "sheet": "sheet", "text": "text", "docx": "word", "doc": "word",
            "csv": "grid", "xls_html": "grid", "xml_sheet": "grid", "rtf": "rtf",
            "pdf_text": "pdf", "pdf_vector": "pdf", "pdf_scan": "visual", "pdf_scan_marked": "visual",
            "image": "visual"}
_GRID_FMT = {"csv": "csv", "xls_html": "html", "xml_sheet": "xmlss"}


def _read_text_file(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def source_prefix(name: str) -> str:
    """一份文件的键前缀：按文件名算，同一份文件每次读出来的键一样（本单改过的数按键认，拿掉别的文件也不串）。"""
    import hashlib

    return "F" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:6] + "-"


def _rows_signature(items: list[QuoteItem]) -> tuple:
    return tuple(sorted((i.glass_no, str(i.width_mm), str(i.height_mm), str(i.qty), i.config) for i in items))


def _read_one(p: Path, shown: str, got, *, prefer_given_area: bool, conn=None, allow_model: bool = True,
              should_stop=None, ctx: list | None = None) -> tuple[list[QuoteItem], list[QuoteItem], list[str]]:
    """一份文件 → (料单 / 规格那一类条目, 图纸上读出的条目, 要人看的那几句)。读法按 `sniff` 的档，读不出就往下退：

    1. 原来那几样：图纸 `items_from_drawing`、Excel `items_from_sheet`、Word `items_from_word`、文本 `parse_pasted`；
    2. 核对框那一套（`box_items.items_from_read_box`，`bll/check/from_files.read_box`）：合同 PDF 的逐片 / 价档、生产任务单 PDF、
       打成 PDF 的料单、Word 的表、矢量图纸 PDF 上的玻璃、合同 Excel 的价档；扫描件与图片在这一步抄字（要模型）；
    3. 通用表格（`grid_items`）：表头料单解析器不认的 Excel、CSV、网页表格，Word / PDF 上划出来的表；
    4. 整段文字当规格读（`parse_pasted`）：Word、PDF 上一行一行写着的「1200×1800 6+12A+6 20片」，只收尺寸、片数都读出的那几行。
    扫描件、图片先看审单读过没有（`box_items.items_from_inbox_cache`，不花模型）；`allow_model=False` 时审单没读过就不读，
    PDF 也不走第 2 步（PDF 里夹着的扫描页那一步会抄字）。
    `ctx`：给一个 list 就往里记 (宽高可能只照书写先后写的那几条, 这份文件的字, 读出来的表)，读完一批由
    `size_order.orient` 照本厂规则摆宽高（Excel 料单宽高分列写着，不记条目、只记表给「别处标了宽高」用；Word 表格不记）。"""
    from bll.quote import box_items, grid_items

    def note(items_, text_="", grids_=()) -> None:
        if ctx is not None:
            ctx.append((list(items_ or ()), str(text_ or ""), list(grids_ or ())))

    kind = _KIND_OF.get(got.kind, "")
    if not kind:
        return [], [], [f"「{shown}」{UNSUPPORTED}。"]
    if kind == "text":
        try:
            raw_text = _read_text_file(p)
            items, said = parse_pasted(raw_text)
        except OSError as exc:
            return [], [], [f"「{shown}」读不出来：{exc.strerror or exc}"]
        note(items, raw_text)
        return items, [], [f"「{shown}」{s}" for s in said]
    if kind == "drawing":
        items, said = items_from_drawing(p)
        return [], items, said
    if kind == "visual":
        items, said = box_items.items_from_inbox_cache(conn, p, shown, ctx=ctx)
        if items:
            return items, [], said
        if not allow_model:
            return [], [], [f"「{shown}」{NOT_READ_VISUAL}。"]
        items, said = box_items.items_from_read_box(p, shown, should_stop=should_stop, ctx=ctx)
        return items, [], said
    said: list[str] = []
    items: list[QuoteItem] = []
    if kind == "sheet":
        items, said = items_from_sheet(p, prefer_given_area=prefer_given_area, conn=conn)
        if items and ctx is not None:
            from bll.check.table_read import read_grids

            note((), "", read_grids(str(p), fmt=_GRID_FMT.get(got.kind, "")))   # 宽高分列写着：只拿表认「标了宽高」
    elif kind == "word":
        items, said = items_from_word(p, name=shown)
    if items:
        return items, [], said
    first_said = list(said)
    # 2. 核对框那一套
    if kind in ("sheet", "word", "pdf") and (allow_model or kind == "sheet"):
        import contextlib

        from bll.formats import column_map

        # Excel 的表头第 1 步已经问过（`items_from_sheet`），这一步不再问一遍
        with column_map.without_model() if kind == "sheet" else contextlib.nullcontext():
            items, said = box_items.items_from_read_box(p, shown, should_stop=should_stop, ctx=ctx)
        if items:
            if any(i.source is not None and i.source.kind == "drawing" for i in items):
                return [], items, said
            return items, [], said
    # 3. 通用表格
    grids: list = []
    text = ""
    if kind in ("sheet", "grid"):
        from bll.check.table_read import read_grids

        grids = read_grids(str(p), fmt=_GRID_FMT.get(got.kind, ""))
    else:
        try:
            from bll.formats import content as content_mod

            c = content_mod.read_content(p, known=got, automatic=True)
        except Exception as exc:  # noqa: BLE001 - read_content 说好不抛；真抛了只说人话
            from bll import errtext

            log.exception("报价读内容失败：%s", p)
            return [], [], [f"「{shown}」读不出来：{errtext.said(exc)}"]
        if c.ok:
            grids, text = list(c.grids or []), str(c.text or "")
    items, said = grid_items.items_from_grids(grids, name=shown)
    if items:
        from bll.quote import size_order

        note(items, size_order.grid_text(grids) + "\n" + text, grids)
        return items, [], said
    # 4. 整段文字当规格（只收读得全的那几行：尺寸、片数都有的才算一条，别的段落不当规格）
    if text.strip() and kind in ("word", "pdf", "rtf"):
        got_items, _said = parse_pasted(text)
        full = [i for i in got_items if i.width_mm is not None and i.height_mm is not None and i.qty]
        if full:
            for n, it in enumerate(full, start=1):
                it.key = f"T{n}"
                it.source = Source("paste", f"{shown}#T{n}", f"「{shown}」里写着的第 {n} 条")
            note(full, text, grids)
            return full, [], []
    head = next((x for x in first_said if "没读出" in x or "没认出" in x), "")
    return [], [], [head or f"「{shown}」里没读出逐片明细。"]


def items_from_sources(paths, text: str = "", *, names: dict | None = None, prefer_given_area: bool = False,
                       counts: dict | None = None, conn=None, allow_model: bool = True,
                       should_stop=None) -> tuple[list[QuoteItem], list[str]]:
    """「要报价的文件」框里那几份 + 「规格」那几行 → (条目, 要人看的那几句)。不抛。

    - 每份按**内容**判是什么（`sniff`），读法与往下退的先后见 `_read_one`（2026-12-07 用户「报价功能里面有大量条目读不出来」：
      PDF、图片、扫描件、CSV、网页表格原先一律「报不了价」，料单解析器不认的表头读不出）。
      要模型的只有扫描件、图片抄字那一步（审单读过的先拿审单的，不花模型）；抄出来的条目出处写「扫描件」/「图片」，要人勾。
      `conn`：拿来查审单读过没有（不给就不查）；`allow_model=False`：审单没读过的扫描件、图片不读（按订单文件夹报价那条路）；
      `should_stop`：读到一半停下（框里又变了）。
    - 键：规格那几行是 `P<行号>`；每份文件的键前面接一个按文件名算的前缀，几份之间不撞。
    - 两份 Excel 逐行一样（同一批货的两种写法，带价版与分单版）只算一份，说一句。
    - **图纸和料单 / 规格写着同一个编号的并成一行**（`merge_drawings`）：宽高数量配置取料单 / 规格，
      孔、缺口、门夹料单那一行没写才取图纸的（出处「图纸」）；不并的话同一片玻璃算两遍钱。
      图纸上编号在料单里找不到的，单列一行并说一句（可能就是料单漏了，也可能是两边编号写法不一样，人来看）。
    `names`：路径 → 给人看的名字（云端取回的文件本机叫哈希名）。
    `counts`：给一个 dict 就往里填「路径 → 这一份读出了几条」（并进料单的图纸条目也算它读出的；框里那一份旁边摆这个数）。
    并进料单的那几片，图纸那一句里「没读出尺寸 / 数量 / 配置」那半截删掉（料单上写着），别的原因照留。
    """
    import contextlib

    from bll.formats import column_map
    from bll.formats.sniff import sniff

    from bll import archive

    names = dict(names or {})
    primary: list[QuoteItem] = []
    drawings: list[QuoteItem] = []
    problems: list[str] = []
    seen_sheets: list[tuple[tuple, str]] = []
    ctx: list = []          # (宽高可能照书写先后写的条目, 字, 表)：读完一批照本厂规则摆宽高（`size_order.orient`）

    # 压缩包换成里面的文件（2026-11-18）：电脑版的框放进来时已经拆过；网页版框里是整包，在这里拆。
    # 里面那几份读出的条目照数进压缩包那一格（框里那一行旁边摆的数）
    exp = archive.expand_paths(list(paths or ()), names=names)
    member_of: dict[str, str] = {}
    if exp.any_archive:
        problems.append(exp.said)
        for un in exp.unpacked:
            for f in un.files:
                member_of.setdefault(f, un.path)
        top = {str(Path(str(p))) for p in (paths or ())}

        def root(f: str) -> str:
            while f in member_of and f not in top:
                f = member_of[f]
            return f

        member_of = {f: root(f) for f in member_of}
        paths = [f for f in exp.files if f not in exp.failed]

    for raw in paths or ():
        if should_stop is not None and should_stop():
            break
        p = Path(str(raw))
        shown = str(names.get(str(raw)) or p.name)
        got = sniff(p)
        # 不许叫模型的那条路（按订单文件夹报价）：客户 Excel 的表头也只照记下的读（`column_map.without_model`），
        # 核对框那一套读 Excel 时同样不问
        with contextlib.nullcontext() if allow_model else column_map.without_model():
            got_items, got_drawings, said = _read_one(p, shown, got, prefer_given_area=prefer_given_area, conn=conn,
                                                      allow_model=allow_model, should_stop=should_stop, ctx=ctx)
        if got_items and _KIND_OF.get(got.kind) in ("sheet", "grid"):
            sig = _rows_signature(got_items)
            twin = next((n for s, n in seen_sheets if s == sig), "")
            if twin:
                problems.append(f"「{shown}」与「{twin}」逐行一样，只算一份。")
                continue
            seen_sheets.append((sig, shown))
        pre = source_prefix(shown)
        for it in got_items + got_drawings:
            it.key = pre + it.key
            if it.source is not None and shown != p.name:
                it.source = Source(it.source.kind, it.source.ref, it.source.label.replace(p.name, shown))
        problems.extend(s.replace(p.name, shown) for s in said)
        primary.extend(got_items)
        drawings.extend(got_drawings)
        if counts is not None:
            n = len(got_items) + len(got_drawings)
            counts[str(raw)] = n
            if str(raw) in member_of:
                top_key = member_of[str(raw)]
                counts[top_key] = counts.get(top_key, 0) + n

    if str(text or "").strip():
        got_items, said = parse_pasted(text)
        primary.extend(got_items)
        problems.extend(f"规格：{s}" for s in said)
        ctx.append((got_items, str(text), []))

    # 没标宽高、只写了两个数的尺寸照本厂「AI 规矩」那一条摆（2026-12-08 用户「报价也按照那条规则吧」，`size_order`）：
    # 等这一批都读完、几份的字和表一起交进去——别处标了宽高的那几对数不动（组7 手写单 + 下料单截图）
    if ctx:
        from bll.quote import size_order

        kept = {id(it) for it in primary}
        size_order.orient([it for its, _t, _g in ctx for it in its if id(it) in kept],
                          [t for _i, t, _g in ctx], [g for _i, _t, gs in ctx for g in gs])

    return primary + merge_drawings(primary, drawings, problems), problems


def merge_drawings(primary: list[QuoteItem], drawings: list[QuoteItem], problems: list[str], *,
                   keep_alone: bool = True) -> list[QuoteItem]:
    """图纸上读出的条目并进料单 / 规格那几行（同一个编号的：孔、缺口、门夹、孔径、形状、弯弧半径料单没写才取图纸的）。
    回**要另外列上的**那几条图纸条目（料单里找不到编号的；`keep_alone=False` 时一条不列、只说个数——按订单文件夹报价时，
    文件夹里的立面图常常画着整栋楼，料单那一批以外的玻璃不该算进这一单）。没有料单那一类条目时图纸上的全列上。
    就地改 `primary`、往 `problems` 里写话。"""
    from bll.dwg.features import norm_no

    if not drawings:
        return []
    if not primary:
        return list(drawings)

    by_no: dict[str, list[QuoteItem]] = {}
    for it in primary:
        k = norm_no(it.glass_no)
        if k:
            by_no.setdefault(k, []).append(it)
    merged = 0
    alone: list[QuoteItem] = []
    for d in drawings:
        hits = by_no.get(norm_no(d.glass_no)) if d.glass_no else None
        if not hits:
            alone.append(d)
            continue
        merged += 1
        _drop_missing_said(problems, d)
        for it in hits:
            status = dict(it.status or {})
            for attr in ("holes", "notches", "clamps"):
                if getattr(it, attr) is None and getattr(d, attr) is not None:
                    setattr(it, attr, getattr(d, attr))
                    status[attr] = FROM_DRAWING
            # 图上量的孔径、形状、弯弧半径（2026-12-02）：料单没写才取图纸的
            for attr in ("hole_dias", "shape", "bend_radius"):
                if getattr(it, attr) in (None, "", []) and getattr(d, attr) not in (None, "", []):
                    setattr(it, attr, getattr(d, attr))
                    status[attr] = FROM_DRAWING
            it.processes = list(dict.fromkeys(list(it.processes or []) + list(d.processes or [])))
            extra = [b for b in str(d.remark or "").split("；") if b and b not in str(it.remark or "")]
            if extra:
                it.remark = "；".join([b for b in [str(it.remark or "").strip()] if b] + extra)
            it.status = status
    if merged:
        problems.append(f"图纸上 {merged} 个编号和料单对上了，孔、门夹并进料单那几行。")
    if alone and keep_alone:
        problems.append(f"图纸上 {len(alone)} 个编号在料单里找不到，单列了：" + "、".join(
            d.glass_no or "没写编号" for d in alone[:5]) + ("……" if len(alone) > 5 else "") + "。")
    elif alone:
        problems.append(f"图纸上另有 {len(alone)} 个编号料单里没有，没算进来：" + "、".join(
            d.glass_no or "没写编号" for d in alone[:5]) + ("……" if len(alone) > 5 else "") + "。")
        return []
    return alone


def _drop_missing_said(problems: list[str], d: QuoteItem) -> None:
    """图纸上这一片并进了料单那一行：它那一句里「没读出…」那半截删掉（料单上写着），别的原因照留，删光了整句拿掉。"""
    label = getattr(d.source, "label", "") if d.source is not None else ""
    if not label:
        return
    head = f"{label}："
    for i, said in enumerate(list(problems)):
        if not said.startswith(head):
            continue
        rest = [part for part in said[len(head):].split("；") if part and not part.startswith("没读出")]
        if rest:
            problems[i] = head + "；".join(rest)
        else:
            problems.pop(i)
        return


# ---------------------------------------------------------------- 手机的订单明细（2026-12-04 手机报价换成本仓算法，`bll/quote/mobile.py`）

#: 手机 `order_item.process_notes` 那几道（契约 order_item：切割 / 磨边 / 打孔 / 彩釉 / 钢化 / 中空 / 夹层 / 包装）
_MOBILE_NOTE_KEYS = ("切割", "磨边", "打孔", "彩釉", "钢化", "中空", "夹层", "包装")


def _mobile_int(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        try:
            f = float(str(value).strip())
        except (TypeError, ValueError):
            return None
        n = int(f) if f == int(f) else None
    return n if n is not None and n > 0 else None


def items_from_order_items(rows) -> tuple[list[QuoteItem], list[str]]:
    """手机交来的订单明细（契约 order_item：`seq`、`item_no`、`spec_text_raw`、`width_mm`、`height_mm`、`qty`、
    `remark`、`process_list`、`process_notes`）→ (条目, 说明)。

    - 编号 = item_no，配置 = spec_text_raw，宽高数量照原样（读不出留空，不补 0）；备注 = remark + 工艺说明那几道（「打孔：4-Φ10」）；
      孔、门夹、半径这类从编号 + 备注 + 配置里认（`fill_processes`，同料单）。
    - **单价、金额不用**：手机上写着的那个价是老算法的结果，这里重算；整行的面积（area_m2）也不用（宽高在就按宽高算）。
    - 每一格的出处都是「原件」，`source = Source("paste", "mobile#<seq>", "手机明细第 N 行")`，key 是 `M<seq>`。"""
    items: list[QuoteItem] = []
    problems: list[str] = []
    for n, row in enumerate(r for r in (rows or []) if isinstance(r, dict)):
        seq = _mobile_int(row.get("seq")) or (n + 1)
        key = f"M{seq}"
        while any(i.key == key for i in items):
            key += "_"
        notes = row.get("process_notes") if isinstance(row.get("process_notes"), dict) else {}
        said = [f"{k}：{str(notes.get(k)).strip()}" for k in _MOBILE_NOTE_KEYS if str(notes.get(k) or "").strip()]
        remark = "；".join([x for x in [str(row.get("remark") or "").strip()] if x] + said)
        item = QuoteItem(key=key, glass_no=str(row.get("item_no") or "").strip(),
                         config=str(row.get("spec_text_raw") or "").strip(),
                         width_mm=D(row.get("width_mm")), height_mm=D(row.get("height_mm")),
                         qty=_mobile_int(row.get("qty")), remark=remark,
                         source=Source("paste", f"mobile#{seq}", f"手机明细第 {seq} 行"),
                         status={k: FROM_TEXT for k in ("qty", "width", "height", "config")})
        procs = [str(p).strip() for p in (row.get("process_list") or []) if str(p or "").strip()]
        fill_processes(item, " ".join([process_text(item)] + procs))
        lacks = [name for name, v in (("配置", item.config), ("宽高", item.width_mm is not None and item.height_mm is not None),
                                      ("数量", item.qty)) if not v]
        if lacks:
            problems.append(f"手机明细第 {seq} 行没写{'、'.join(lacks)}。")
        items.append(item)
    return items, problems
