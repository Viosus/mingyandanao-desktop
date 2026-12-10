"""AI 收件箱：一单里的每一种产品、每一行尺寸（2026-10-14）。

由来
----
用户原话：「产品明细、尺寸现在只显示一单里面的某一个产品，应该是要全部产品都读出来，然后在 ai 收件箱里可以详细展开查看。」
查下来是两半：
- **模型那一半**：提示词只问「这份资料写了清单上的哪几项」，模型对「产品明细」「尺寸」各交一条就算答过了——一份下单资料、
  一份扫描合同列了五种产品、三十行尺寸，收件箱里只有第一种。现在提示词要它逐一交（`config/prompt_inbox.md` 第 10 条），
  尺寸那一条多带数量、编号、产品三格，都过闸门（`ai_read.gate`）。
- **界面那一半**：页签上「产品明细」「尺寸」只有一行，值是「料单 75 行（1 份）」这种计数，看不到是哪几种、哪几行。
  现在这两行能展开：产品明细下面一种产品一行（行数、片数、面积），尺寸下面一行尺寸一行（编号、宽 × 高、数量、产品）。

来源（全部是读，一行不写；零模型——模型读到的取自读后记录，不在这里调模型）
------------------------------------------------------------------------------
- 料单逐行（`material_lines`，纯说明行不算，`evidence.note_row`）；没有料单时用任务单明细（产品名称在单头）；
- 合同价表（`contracts.price_rows_json`）：按产品与尺寸档汇总、不逐片，摆成「价档」（只摆产品、尺寸档、面积，**不摆单价金额**
  ——价格是敏感字段，低权限账号不显示）；
- 模型读到的（`ai_read.fact_rows`）：「产品明细」一条一种产品，「尺寸」一条一行；扫描件 / 图片抄来的、图纸上的打 `review`
  （2026-10-15 起出处只写文件名，不挂「（AI 读）」）；
- 图纸（DWG / DXF）上程序整理好的玻璃清单（`ai_read.drawing_items`）：不再交给模型逐行抄回来（2026-10-14 真跑：
  flash 把 72 行清单逐行抄成 72 条「尺寸」，40 秒、几千 token），程序照那一段读、存进读后记录。

每一份来源各算各的，不跨来源并（料单与合同说的是同一批货，并起来片数就算两遍）。
纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bll.inbox import evidence
from bll.inbox.checklist import norm_text

#: 页签上「尺寸」最多展开几行（再多照数据说「还有 N 行」）。产品一种一行，不设上限
MAX_SIZE_ROWS = 500
#: 模型 / 程序读到的这两项（`ai_read` 照它分出来另算）
PRODUCT_KEY = "product_detail"
SIZES_KEY = "sizes"
PRODUCT_KEYS = (PRODUCT_KEY, SIZES_KEY)

#: 「1200×800」「1200*800」「1200 X 800」：宽 × 高
#: 乘号的几种写法（U+2715 / U+2573 是两种叉形，写成转义：代码字面量里不放象形字符，`tests/test_no_arrow_literals.py`）
_TIMES = r"[×xX*＊\u2715\u2573Ｘ]"
_WH_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*" + _TIMES + r"\s*(\d+(?:\.\d+)?)")
#: 尺寸后面跟着的数量：「× 2」「2 片 / 块 / 樘 / 件 / 套 / pcs」
_QTY_TAIL_RE = re.compile(r"^\s*(?:mm)?\s*(?:" + _TIMES + r"\s*(\d+)(?!\.\d)|[，,、\s]*(\d+)\s*(?:片|块|樘|件|套|pcs))",
                          re.IGNORECASE)


@dataclass(frozen=True)
class Piece:
    """一行：一片（或一组同尺寸的几片）玻璃，或合同价表的一档（`tier`）。宽高数量面积都是**原样的字**，空 = 没写。"""

    name: str = ""            # 产品名称 / 玻璃配置（原文）
    no: str = ""              # 编号
    width: str = ""
    height: str = ""
    qty: str = ""
    area: str = ""            # ㎡（原件写着的，或库里那一行存的总面积）
    source: str = ""          # 「料单《…》」「《…》」
    file_id: int | None = None
    quote: str = ""           # 原文片段（模型 / 程序读到的才有）
    tier: str = ""            # 合同价档那一格（「6 米以内具体尺寸见料单」）；空 = 不是价档
    review: bool = False      # 模型抄录、图纸上读出：要人对着原件核
    row: bool = False         # 逐片的一行（料单 / 任务单的一行、「尺寸」那一条）；假 = 价档或只有产品名
    text: str = ""            # 「尺寸」那一条里认不出宽 × 高的原样写法（「宽1200 高800」），照原样摆
    #: 异形片几条贴外框的边（「宽 926 / 811 × 高 3332 / 3327」，图纸上程序读的，2026-11-24 用户：「异形玻璃的宽高不能只显示一个」）；
    #: 宽高两格照旧是外接框那一对（最大的那个）
    sides: str = ""

    @property
    def has_size(self) -> bool:
        return bool(self.width and self.height)


@dataclass
class Product:
    """一种产品（同一份来源里名字一样的几行收成一种）。片数、面积有一行没写就不加（铁律 3：不拿 0 顶）。"""

    name: str
    source: str
    file_id: int | None = None
    lines: int = 0             # 逐片的行数（价档与「只有产品名」的不算）
    qty: float | None = None
    area: float | None = None
    tiers: list = field(default_factory=list)   # 价档那几格
    review: bool = False


# ---------------------------------------------------------------- 小件

def _num_text(value) -> str:
    """库里的数 → 原样的字（1200.0 → 1200，空 → 空）。"""
    from bll.numfmt import cell_text

    if value is None or value == "":
        return ""
    return cell_text(value)


def _num(text) -> float | None:
    from bll.numfmt import parse_num

    return parse_num(text) if str(text or "").strip() else None


_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _qty_number(text: str) -> str:
    """模型交的数量常带着量词（「4片」「2块」「3 樘」，2026-10-15 真模型）：只留那个数，量词由页签统一写「片」。
    一个数都没有的照原样（「若干」不是数，也不当 0）。"""
    m = _NUMBER_RE.search(str(text or ""))
    return m.group(0) if m else str(text or "")


#: 「=2件」「＝1 块」这种跟在尺寸后面的数量
_EQ_QTY_RE = re.compile(r"[=＝]\s*\d+\s*(?:片|块|樘|件|套|pcs)?", re.IGNORECASE)
_NAME_EDGE = " *×xX＊:：,，、;；=＝|/-"


def name_without_size(name: str, no: str = "") -> str:
    """「尺寸」那一条带的 name 里夹着这一行的尺寸时（2026-10-20：AI 读图纸文字把整行「FX-39:2447*3334*15mm=1件」
    交成了 name，工艺审核照它读出 926mm 厚的玻璃、按产品判把每一行当成一种产品），去掉编号、宽 × 高、数量，剩下的才是规格
    （上例剩「15mm」）。name 里没有宽 × 高就原样交回；剩下的一个数字都没有就回空串（不拿碎字当产品名）。"""
    text = str(name or "").strip()
    m = _WH_RE.search(text)
    if not m:
        return text
    rest = text[:m.start()] + " " + text[m.end():]
    if no and str(no).strip():
        rest = rest.replace(str(no).strip(), " ", 1)
    rest = _EQ_QTY_RE.sub(" ", rest)
    rest = re.sub(r"\s+", " ", rest).strip(_NAME_EDGE).strip()
    return rest if re.search(r"\d", rest) else ""


#: 文件名的样子（2026-10-22：AI 读西安 miumiu 那一单把「西安miumiu客供玻璃尺寸_20260919.pdf」交成了一种产品，
#: 按产品判工厂能不能做时它成了一种「判断不了」的产品）
_FILE_NAME_RE = re.compile(r"\.(?:pdf|xlsx?|xlsm|csv|docx?|txt|dwg|dxf|jpe?g|png|bmp|gif|tiff?|webp|heic|zip|rar|7z)\s*$",
                           re.IGNORECASE)
#: 整行「FX-39:2447*3334*15mm=1件」打头的编号（冒号前那一截）
_LEAD_NO_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9\-_.#]*)\s*[:：]")


def product_name(value: str, file_name: str = "") -> str:
    """模型交的「产品明细」那一格 → 产品名（2026-10-22）。是文件名（带文件后缀、或正是这份文件的名字）的不算产品，回空串；
    整行带着宽 × 高的（「FX-39:2447*3334*15mm=1件」「926*3332*15mm=2件」）去掉编号、尺寸、数量，剩下的规格才是产品名
    （同 `name_without_size`，上两例都剩「15mm」）；剩下一个数都没有的回空串。别的原样交回。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if _FILE_NAME_RE.search(text):
        return ""
    fname = str(file_name or "").strip()
    if fname and (text == fname or text == re.sub(r"\.[^.]+$", "", fname)):
        return ""
    if _WH_RE.search(text):
        lead = _LEAD_NO_RE.match(text)
        return name_without_size(text, lead.group(1) if lead else "")
    return text


def split_size(value: str) -> tuple[str, str, str, str]:
    """模型交的「尺寸」那一格 → (宽, 高, 数量, 剩下的字)。认不出宽高回 ("", "", "", 原样)。"""
    text = str(value or "").strip()
    m = _WH_RE.search(text)
    if not m:
        return "", "", "", text
    qty = ""
    tail = _QTY_TAIL_RE.match(text[m.end():])
    end = m.end()
    if tail:
        qty = tail.group(1) or tail.group(2) or ""
        end += tail.end()
    rest = (text[:m.start()] + " " + text[end:]).strip(" ，,、;；|")
    return m.group(1), m.group(2), qty, rest


# ---------------------------------------------------------------- 从库里来的

def from_order(data) -> list[Piece]:
    """料单逐行（没有料单时用任务单明细）+ 合同价表。`data` = `evidence.OrderData`。"""
    out: list[Piece] = []
    names = {int(m["id"]): data.file_name(m.get("file_id")) for m in data.lists}
    files = {int(m["id"]): m.get("file_id") for m in data.lists}
    for ln in data.lines or []:
        if evidence.note_row(ln):
            continue
        lid = int(ln.get("material_list_id") or 0)
        name = names.get(lid, "")
        # 面积只取库里那一行存着的总面积：没存就空着，不拿单片面积 × 数量现算（这一格是给人对原件的）
        out.append(Piece(name=str(ln.get("product_config") or "").strip(), no=str(ln.get("glass_no") or "").strip(),
                         width=_num_text(ln.get("width_mm")), height=_num_text(ln.get("height_mm")),
                         qty=_num_text(ln.get("qty")), area=_num_text(ln.get("total_area_m2")),
                         source=f"料单《{name}》" if name else "料单", file_id=files.get(lid), row=True))
    if not data.lines:
        sheets = {int(s["id"]): s for s in data.sheets}
        for t in data.task_lines or []:
            if evidence.note_row(t):
                continue
            s = sheets.get(int(t.get("task_sheet_id") or 0)) or {}
            # 2026-10-23：出处写「生产任务单 <订单号>（第 N 页）」，任务单号不再当号上屏
            out.append(Piece(name=str(s.get("product_name") or "").strip(), no=str(t.get("glass_no") or "").strip(),
                             width=_num_text(t.get("width_mm")), height=_num_text(t.get("height_mm")),
                             qty=_num_text(t.get("qty")), area="",
                             source=evidence.sheet_source(s), file_id=s.get("file_id"), row=True))
    for c in data.contracts or []:
        try:
            rows = json.loads(c.get("price_rows_json") or "[]")
        except (TypeError, ValueError):
            rows = []
        fname = data.file_name(c.get("file_id"))
        src = f"合同《{fname}》价表" if fname else "合同价表"
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            # 只摆产品、尺寸档、面积：单价与金额是敏感字段，这里一格都不带
            out.append(Piece(name=str(r.get("product_config") or "").strip(),
                             tier=str(r.get("size_tier") or "").strip() or "价档",
                             area=_num_text(r.get("area_m2")), source=src, file_id=c.get("file_id")))
    return out


# ---------------------------------------------------------------- 模型 / 程序读到的

def from_items(items, *, source: str, file_id=None, review: bool = False, file_name: str = "") -> list[Piece]:
    """一份文件读后记录里「产品明细」「尺寸」那几条 → 几行。「产品明细」一条 = 一种产品（只有名字，`product_name` 收拾过：
    文件名不算产品、整行带尺寸的只留规格）；「尺寸」一条 = 一行（宽高从值里认，数量 / 编号 / 产品取那一条带的几格，没带的从值里认）。
    `file_name`：这份文件叫什么（模型把文件名交成产品时认得出来）。"""
    out: list[Piece] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        key = str(it.get("key") or "")
        value = str(it.get("value") or "").strip()
        quote = str(it.get("quote") or "")
        if key == PRODUCT_KEY:
            name = product_name(value, file_name)
            if name:
                out.append(Piece(name=name, source=source, file_id=file_id, quote=quote, review=review))
        elif key == SIZES_KEY:
            w, h, qty, rest = split_size(value)
            qty = _qty_number(str(it.get("qty") or "").strip()) or qty
            no = str(it.get("no") or "").strip()
            name = name_without_size(str(it.get("name") or "").strip(), no)
            text = "" if (w and h) else value       # 认不出宽 × 高的一条：原样摆着，不丢，也不当成产品名
            sides = str(it.get("sides") or "").strip() if (w and h) else ""
            out.append(Piece(name=name, no=no, width=w, height=h, qty=qty, source=source, file_id=file_id,
                             quote=quote, review=review, row=True, text=text, sides=sides))
    return out


def from_fact_rows(rows) -> list[Piece]:
    """`ai_read.fact_rows` 那几份 → 几行（读成了的才有）。"""
    from bll.inbox import ai_read

    out: list[Piece] = []
    for f, facts, name, _old in rows or []:
        if not facts.ok:
            continue
        items = [it for it in facts.items if isinstance(it, dict) and it.get("key") in PRODUCT_KEYS]
        if not items:
            continue
        drawing = facts.origin == ai_read.ORIGIN_DRAWING
        review = bool(facts.transcribed) or drawing
        prog = [it for it in items if it.get("program")]
        said = [it for it in items if not it.get("program")]
        # 出处只写文件名（2026-10-15 用户：界面上不说 AI 怎么干的活——原先挂「（AI 读）」「（AI 读图纸）」「（图纸，程序读）」）。
        # 同一份文件里程序读的与模型读的不会同时有（图纸上程序读了清单，这两项就不问模型，`ai_read.read_one`），按出处并不会并错
        if prog:
            # 图纸上程序整理的要人核；照单据格式从表格里读的是原值（2026-11-29，`ai_read.ORIGIN_FORMAT`）
            out += from_items(prog, source=f"《{name}》", file_id=f.get("id"),
                              review=facts.origin != ai_read.ORIGIN_FORMAT, file_name=name)
        if said:
            out += from_items(said, source=f"《{name}》", file_id=f.get("id"), review=review, file_name=name)
    return out


# ---------------------------------------------------------------- 收成产品

def products(pieces) -> list[Product]:
    """按「来源 + 产品名」收成一种一种（保持第一次出现的顺序）。"""
    got: dict = {}
    qtys: dict = {}
    areas: dict = {}
    for p in pieces or []:
        key = (p.source, p.file_id, norm_text(p.name))
        prod = got.get(key)
        if prod is None:
            prod = got[key] = Product(name=p.name, source=p.source, file_id=p.file_id, review=p.review)
            qtys[key], areas[key] = [], []
        if p.tier:
            prod.tiers.append(p.tier if not p.area else f"{p.tier} {p.area}㎡")
            continue
        if not p.row:
            continue                     # 只有名字的那一条（模型交的「产品明细」）：不算行
        prod.lines += 1
        qtys[key].append(_num(p.qty))
        areas[key].append(_num(p.area))
    for key, prod in got.items():
        # 有一行没写就整格不加：加出来的数比实际少，比空着糟（铁律 3）
        if qtys[key] and all(q is not None for q in qtys[key]):
            prod.qty = sum(qtys[key])
        if areas[key] and all(a is not None for a in areas[key]):
            prod.area = sum(areas[key])
    return list(got.values())


def sized(pieces) -> list[Piece]:
    """「尺寸」下面摆的那几行：逐片的（价档与只有产品名的不算）。"""
    return [p for p in pieces or [] if p.row]


# ---------------------------------------------------------------- 给页签的字（数据，铁律 12）

def _fmt(v: float | None, dec: int) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(v, dec) if v is not None else ""


def product_cells(prod: Product) -> tuple[str, str, str]:
    """产品明细展开的一行：(产品, 行数 · 片数 · 面积 / 价档, 从哪来)。"""
    bits = []
    if prod.lines:
        bits.append(f"{prod.lines} 行")
    if prod.qty is not None:
        bits.append(f"{_fmt(prod.qty, 2)} 片")
    if prod.area is not None:
        bits.append(f"{_fmt(prod.area, 4)}㎡")
    bits += list(prod.tiers)
    return prod.name or "未提供", " · ".join(bits), prod.source


def size_cells(i: int, p: Piece) -> tuple[str, str, str]:
    """尺寸展开的一行：(编号 / 第几行, 宽 × 高 · 数量 · 产品, 从哪来)。异形片有几条贴外框的边时摆「宽 926 / 811 × 高 3332 / 3327」。"""
    size = (p.sides or f"{p.width} × {p.height}") if p.has_size else (p.text or "宽高未提供")
    bits = [size]
    if p.qty:
        bits.append(f"{p.qty} 片")
    if p.name:
        bits.append(p.name)
    return p.no or f"第 {i} 行", " · ".join(bits), p.source


def summary(pieces) -> str:
    """一单产品的那一句（数据）：「3 种产品，75 行，共 194 片」。没有回空串。"""
    prods = [p for p in products(pieces) if p.lines or p.tiers or p.name]
    if not prods:
        return ""
    rows = sized(pieces)
    bits = [f"{len(prods)} 种产品"]
    if rows:
        bits.append(f"{len(rows)} 行")
        qtys = [_num(p.qty) for p in rows]
        if all(q is not None for q in qtys):
            bits.append(f"共 {_fmt(sum(qtys), 2)} 片")
    return "，".join(bits)


__all__ = ["Piece", "Product", "MAX_SIZE_ROWS", "PRODUCT_KEYS", "from_order", "from_items", "from_fact_rows",
           "products", "sized", "product_cells", "size_cells", "summary", "split_size"]
