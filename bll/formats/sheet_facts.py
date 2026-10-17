"""原件里**程序能直接读的**那几份 Excel：逐片明细与合同上的钱，不经模型。

由来（2026-09-28）：第一次用真模型量「转格式到底忘了哪条」，冠鲁那一单（按价档签的
加工承揽合同 + 带价料单，两份都是 xls）三遍都只交回 73 行——料单里 BL-503 / BL-504
各写了两遍，模型照「同一片玻璃只列一次」把重复的那一行删了，面积对不上，合计 / 定金 /
余款一个都不印。用户拍板「都修，怎么稳妥怎么来」：**能直接读的表，逐片那几行由程序读，
模型只填抬头与加工要求**。

两件事，都只取原件上写着的：

1. **逐片明细**：`xls_material.parse_material_list`（导入与核对框用的同一个解析器，
   客户料单与厂里自己开的逐片表体都认）。几份料单是同一批货的两种写法（带价版 + 下车间分单）
   就只留一份（`check.from_db.dedupe_material_views`，判据是逐行编号 + 宽 + 高 + 数量）；
   写的不是同一批就按文件顺序并起来并说一声，**一行都不替人删**。
   每行金额只取原件写着的（厂里开的逐片表体才有「金额」列）；客户料单没有这一列就空着，
   这里不拿面积 × 单价顶上。（2026-10-12 起转合同 / 订单时由 `ai_form._build` 交给 `price_fill` 按面积 × 单价算
   ——用户「给了价格就自动计算」；合同原件那条路上算出来加不出原件合计的照旧不印。这里读的仍只是原件写着的。）
   唯一的算术是「只写了单件面积的行，
   总面积 = 单件面积 × 数量」：两个都是原件上的数，落地前那道闸门也认「算得平」。
2. **合同上的钱**：`xls_contract.parse_contract`。只有「价档金额 + 附加计费金额」加起来
   **正好等于**合同上写的合计（差不过半分）才采用；采用时合计、预付定金就是合同原件上那两个数，
   应结算货款 = 合计 − 定金（原件写的那个对不上就说出来）。
   为什么不拿料单重算：冠鲁那份料单按单价逐行算只到 619914.57，而签过字的是 622384.45
   ——差的是合同上按米 / 按个的附加计费，外加合同把每档面积先留两位再乘价。
   重算出来的哪怕差一分，也是改客户的合同（`exports_order.contract_price_items` 同一口径）。

**只认 Excel**：PDF 表体也有解析器（`pdf_contract`），但这一次用户点的是「程序能直接读的
Excel」；PDF 那边只拿它读出的行数给落地前那道行数提醒当参照（`pdf_row_reference`），
不拿它的数当数据。

玻璃配置名是唯一还要模型动的地方（规矩 common 三「写全称，不照抄简写」）：模型交回
「原文 → 写成」，**只许比原文多出 `config_names.allowed_inserts` 那几个字**（缺省 mm、化），
数字、层数、加号、括号、别的字一个都不许动，多出别的就不采用、照原文印（`apply_config_names`）。

纯 bll、零 Qt、零模型、不落库。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——notes 里「没有让模型再读一遍」
「模型想写成」这种讲模型的说法、「请对着原件…」的半句删了；说的事实一个不少。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.numfmt import fmt_num

#: 合同上「价档 + 附加计费」与合计之间允许的差（元）。只容浮点尾差，不容四舍五入的差
_MONEY_EPS = 0.005

#: 模型改写玻璃配置名时只许多出来的字（规矩 common 三：厚度补 mm、单字「钢」写成「钢化」）。
#: **代码层有同样一份缺省**：厂里机器上的 formats.yaml 是装机那天铺的，新增的段读不到
_DEFAULT_INSERTS = ("mm", "化")


@dataclass
class SheetFacts:
    """这一批文件里程序直接读出来的东西。`rows` 空 = 没有能直接读的料单，照旧由模型读。"""

    rows: list[dict] = field(default_factory=list)      # 逐片明细，items 的形状
    configs: list[str] = field(default_factory=list)    # rows 里出现过的玻璃配置原文（去重保序）
    row_files: list[str] = field(default_factory=list)  # 逐片取自哪几份文件
    tiers: list[dict] = field(default_factory=list)     # 合同价档，contract_items 的形状
    extras: list[dict] = field(default_factory=list)    # 合同附加计费，contract_extras 的形状
    money: dict = field(default_factory=dict)           # 核过的合同金额；空 = 没有或没核过
    contract_file: str = ""
    notes: list[str] = field(default_factory=list)      # 要说给人听的

    @property
    def has_rows(self) -> bool:
        return bool(self.rows)

    @property
    def rows_missing_amount(self) -> bool:
        return any(r.get("amount") is None for r in self.rows)


def _fmt(value) -> str:
    """说给人听的钱数：小数最多三位、整数不拖 `.0`（写法是 `bll/numfmt.fmt_num` 那一份，2026-10-04）。

    None 与 nan / inf 印空串（2026-10-04 起；原先 `float(None)` 落进 except、原样印出英文「None」）。
    两个调用点给的都是合同上读出来的数或算出来的和，到不了这一支。"""
    return fmt_num(value, 3)


def _paths_of(content, fmts: tuple[str, ...]) -> list[Path]:
    """这一批里读法属于 `fmts` 的那几份文件。单份时 `parts` 是空的，看它自己。"""
    parts = list(getattr(content, "parts", None) or []) or [content]
    out: list[Path] = []
    for part in parts:
        path = str(getattr(part, "path", "") or "")
        if str(getattr(part, "fmt", "")) in fmts and path:
            p = Path(path)
            if p.is_file() and p not in out:
                out.append(p)
    return out


# ---------------------------------------------------------------- 逐片明细

def _read_material(p: Path, facts: SheetFacts):
    from bll.parsers.xls_material import parse_material_list

    try:
        ml = parse_material_list(str(p))
    except Exception as exc:  # noqa: BLE001 - CSV / 损坏的表：这一份不走程序读，照旧交给模型
        print(f"[sheet_facts] 这份不当料单读: {p.name}: {exc!r}", file=sys.stderr, flush=True)
        return None
    if not any(s.lines for s in ml.sheets):
        return None
    ml.source_file = p.name
    facts.notes.extend(f"{p.name}：{w}" for w in ml.warnings)
    return ml


def _row_of(line) -> dict:
    area = line.total_area_m2
    if area is None and line.piece_area_m2 is not None and line.qty is not None:
        area = float(line.piece_area_m2) * float(line.qty)      # 原件两个数相乘，不是估的
    return {
        "product_config": str(line.product_config or "").strip(),
        "glass_no": str(line.glass_no or "").strip(),
        "height_mm": line.height_mm,
        "width_mm": line.width_mm,
        "qty": line.qty,
        "area_m2": area,
        "unit_price": line.unit_price,
        "amount": getattr(line, "amount", None),                # 只取原件写着的
    }


def from_scan_table(table, *, name: str = "") -> SheetFacts:
    """人在逐格核对窗里核过、勾上的那几行 → 逐片明细（2026-10-06，整理链路上下文遗忘整改）。

    原先选合同 / 订单 / 对账单时一律回原件重读：人刚在核对窗里逐格改过的那张表不用，同一张照片
    让模型再读一遍，两次答案可能不一样——人改过的东西就这么被丢了（铁律 1：同一份文件两个答案最糟）。
    只收勾上的明细行；单价与金额识别表里本来就没有，留空（不算、不补，铁律 3）。"""
    facts = SheetFacts()
    if table is None:
        return facts
    for row in getattr(table, "detail_rows", []) or []:
        if not getattr(row, "selected", False):
            continue
        qty = row.number("qty")
        area = row.number("total_area_m2")
        piece = row.number("piece_area_m2")
        if area is None and piece is not None and qty is not None:
            area = piece * qty                          # 表上两个数相乘，不是估的
        facts.rows.append({
            "product_config": row.get("product_config"),
            "glass_no": row.get("glass_no"),
            "height_mm": row.number("height_mm"),
            "width_mm": row.number("width_mm"),
            "qty": qty,
            "area_m2": area,
            "unit_price": None,
            "amount": None,
        })
    facts.configs = list(dict.fromkeys(r["product_config"] for r in facts.rows if r["product_config"]))
    if facts.rows:
        facts.row_files = [name or "核对过的料单表"]
        facts.notes.append(f"逐片明细用的是你在核对窗里核过、勾上的那 {len(facts.rows)} 行")
    return facts


def _take_rows(lists: list, facts: SheetFacts) -> None:
    if not lists:
        return
    from bll.check.from_db import dedupe_material_views

    kept, dropped = dedupe_material_views(lists)
    if dropped:
        facts.notes.append(f"有 {dropped} 份料单与别的料单逐行相同（同一批货的另一种写法，"
                           "比如带价版与下车间分单），只算了一份")
    if len(kept) > 1:
        facts.notes.append(f"{len(kept)} 份料单写的不是同一批玻璃，逐片明细按文件顺序并在一起、"
                           "一行都没删")
    kept_ids = {id(ml) for ml in kept}
    for ml in (m for m in lists if id(m) in kept_ids):      # 照放进来的顺序，去重函数会重排
        facts.row_files.append(str(ml.source_file))
        for sheet in ml.sheets:
            facts.rows.extend(_row_of(line) for line in sheet.lines)
    for row in facts.rows:
        config = row["product_config"]
        if config and config not in facts.configs:
            facts.configs.append(config)


# ---------------------------------------------------------------- 合同上的钱

def _read_contract(p: Path):
    from bll.parsers.xls_contract import parse_contract

    try:
        c = parse_contract(str(p))
    except Exception:  # noqa: BLE001 - 料单、别的表：不是合同，本来就读不出
        return None
    if not (c.price_rows or c.total_amount is not None):
        return None
    return c


def _take_money(found: list, facts: SheetFacts) -> None:
    if not found:
        return
    if len(found) > 1:
        facts.notes.append(f"{len(found)} 份 Excel 都像是合同，合同上的钱这一次不从哪一份取")
        return
    name, c = found[0]
    tiers = [{"config": str(r.product_config or "").strip(),
              "size_tier": str(r.size_tier or "").strip(),
              "area_m2": r.area_m2, "unit_price": r.unit_price, "amount": r.amount}
             for r in c.price_rows]
    extras = [{"name": str(e.name or "").strip(), "qty": e.qty, "unit": str(e.unit or "").strip(),
               "unit_price": e.unit_price, "amount": e.amount}
              for e in c.extra_rows]
    if c.total_amount is None:
        facts.notes.append(f"{name}：合同上没读出合计金额，合同上的钱这一次没采用")
        return
    parts = [t["amount"] for t in tiers] + [e["amount"] for e in extras]
    if not tiers or any(v is None for v in parts):
        facts.notes.append(f"{name}：合同价档或附加计费里有一行没写金额，核不出合计，"
                           "合同上的钱这一次没采用")
        return
    got = sum(float(v) for v in parts)
    if abs(got - float(c.total_amount)) > _MONEY_EPS:
        facts.notes.append(f"{name}：合同价档加附加计费是 {_fmt(round(got, 2))}，合同上写的合计是 "
                           f"{_fmt(c.total_amount)}，对不上——合同上的钱这一次没采用")
        return
    facts.tiers, facts.extras, facts.contract_file = tiers, extras, name
    area = round(float(c.total_area_m2), 4) if c.total_area_m2 is not None else None
    facts.money = {"total_amount": round(float(c.total_amount), 2), "total_area": area,
                   "deposit": c.deposit, "balance_due": c.balance_due}


def collect(content) -> SheetFacts:
    """从这一批文件里把程序能直接读的都读出来。永不抛；读不了的那几份照旧交给模型。"""
    facts = SheetFacts()
    try:
        paths = _paths_of(content, ("sheet",))
        lists, contracts = [], []
        for p in paths:
            ml = _read_material(p, facts)
            if ml is not None:
                lists.append(ml)
            c = _read_contract(p)
            if c is not None:
                contracts.append((p.name, c))
        _take_rows(lists, facts)
        if facts.has_rows:
            _take_money(contracts, facts)
    except Exception as exc:  # noqa: BLE001 - 程序读表出任何岔子都退回模型那条路，别拦住转换
        print(f"[sheet_facts] 读表没成，这一次照旧由模型读: {exc!r}", file=sys.stderr, flush=True)
        return SheetFacts()
    return facts


# ---------------------------------------------------------------- 行数参照（PDF）

def pdf_row_reference(content) -> int | None:
    """这一批里厂里合同 PDF 的表体一共几行逐片明细（程序按表头读的）。没有就 None。

    **只当落地前那道行数提醒的参照**，不当数据。只数 `is_contract_pdf` 认得出的那种
    （厂里自己开的合同打印成的 PDF）——别的 PDF 上硬数，数出来的又是一个假数。
    """
    paths = _paths_of(content, ("pdf_text",))
    if not paths:
        return None
    total = 0
    try:
        from bll.parsers.pdf_contract import is_contract_pdf, parse_material_list_pdf

        for p in paths:
            if not is_contract_pdf(p):
                continue
            ml = parse_material_list_pdf(p)
            total += sum(len(s.lines) for s in ml.sheets)
    except Exception as exc:  # noqa: BLE001 - 数不出来就不给参照，退回粗数
        print(f"[sheet_facts] PDF 表体行数没数成: {exc!r}", file=sys.stderr, flush=True)
        return None
    return total or None


# ---------------------------------------------------------------- 配置名

def allowed_inserts(cfg: dict | None = None) -> tuple[str, ...]:
    """模型改写配置名时只许多出来的字。`formats.yaml` 的 `config_names.allowed_inserts`，读不到用缺省。"""
    if cfg is None:
        try:
            from bll.config import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    got = ((cfg or {}).get("config_names") or {}).get("allowed_inserts")
    if isinstance(got, list) and all(isinstance(x, str) and x for x in got):
        return tuple(got)
    return _DEFAULT_INSERTS


def _skeleton(text: str, inserts: tuple[str, ...]) -> str:
    out = str(text or "")
    for word in sorted(inserts, key=len, reverse=True):
        out = out.replace(word, "")
    return out


import re as _re
import unicodedata as _ud

_NUM_RE = _re.compile(r"\d+(?:\.\d+)?")
_SEP_RE = _re.compile(r"[+/]")
_LETTERS_RE = _re.compile(r"[A-Z]+")
_PAREN_RE = _re.compile(r"[(]([^()]*)[)]")
_CJK_RUN_RE = _re.compile(r"[一-鿿]+")
#: 「厚度数字后面的 C」是超白（锦绣前程等厂的写法，`8C半钢弯钢`）——只有这时 C 可以写成「超白」
_C_SUPER_RE = _re.compile(r"\d(?:MM|厘)?C(?![A-Z])")
#: 一片玻璃上改了就是另一种玻璃的那几样（有没有要两边一样）
_KEEP_MARKS = ("弯", "均质", "暖边", "铝", "结", "夹层", "夹胶")
_LOWE_MARKS = ("LOW-E", "LOWE", "LOW E", "双银", "单银", "三银", "镀膜")


def _norm_config(text: str) -> str:
    return _ud.normalize("NFKC", str(text or "")).upper().replace("＋", "+").replace("／", "/")


def _temper(layer: str) -> str:
    if "钢" not in layer:
        return ""
    return "半钢" if "半" in layer else "钢化"


def _color(layer: str) -> str:
    if "超白" in layer or _C_SUPER_RE.search(layer):
        return "超白"
    if "白玻" in layer:
        return "白玻"
    return ""


def _config_safe(src: str, dst: str, context: str) -> str:
    """模型照本厂规则改写的配置名**会不会切错玻璃**。回「哪里不对」，空 = 收。

    2026-10-16 比对组第二组：Excel 料单（新华强委外单）由程序读逐片，配置名原先只许补「mm」「化」两个字，
    「15mm超白(半钢)/3.04PVB/15mm超白(半钢)」照规则 8 写成「15mm超白半钢化+3.04PVB（透明）+15mm超白半钢化」
    （人工合同就是这么写的）一律被拒、照原文印。改成只守「改了就是另一种玻璃」的那几样，写法交给规则：
    - 数字一个不改、先后不变（厚度、胶片厚度、中空层、膜系号里的数）；
    - 几层几片不变（`+` 与 `/` 都算片与片之间的分隔）；
    - 每一片：钢化还是半钢化、超白还是白玻、弯、均质、Low-E、暖边 / 铝条、(结) 两边一样；
      原文这一片没写颜色的，只许写成别的片上写着的那种颜色（规则 8：照同一组夹层里另一片的颜色写）；
    - 字母（PVB、SGP、Ar、A、膜系号、(T)）一个不丢、不添，只许多出 mm、「8C」的 C 写成超白；
    - 新加的括号里的字（「（透明）」）要在原件里找得到，否则不收。
    """
    s, d = _norm_config(src), _norm_config(dst)
    if _NUM_RE.findall(s) != _NUM_RE.findall(d):
        return "改了数字"
    s_layers, d_layers = _SEP_RE.split(s), _SEP_RE.split(d)
    if len(s_layers) != len(d_layers):
        return "改了层数"
    s_colors = {c for c in (_color(x) for x in s_layers) if c}
    for a, b in zip(s_layers, d_layers):
        if _temper(a) != _temper(b):
            return "改了钢化程度"
        ca, cb = _color(a), _color(b)
        if ca and ca != cb:
            return "改了玻璃颜色"
        if not ca and cb and cb not in s_colors:
            return "添了原文里没有的玻璃颜色"
        if any((m in a) != (m in b) for m in _KEEP_MARKS):
            return "改了弯、均质、间隔条这类工艺"
        if any(m in a for m in _LOWE_MARKS) != any(m in b for m in _LOWE_MARKS):
            return "改了镀膜"
    s_letters = set(_LETTERS_RE.findall(s.replace("MM", " ")))
    d_letters = set(_LETTERS_RE.findall(d.replace("MM", " ")))
    if _C_SUPER_RE.search(s):
        s_letters.discard("C")
    if not d_letters <= s_letters | {"C"} or not s_letters - {"C"} <= d_letters:
        return "改了字母（胶片、膜系、中空层）"
    old_parens = set(_PAREN_RE.findall(s))
    ctx = _norm_config(context)
    for inner in _PAREN_RE.findall(d):
        if inner in old_parens:
            continue
        for run in _CJK_RUN_RE.findall(inner):
            if run not in ctx and run not in s:
                return f"括号里添了原件里没有的「{run}」"
    return ""


def apply_config_names(rows: list[dict], answer, *, cfg: dict | None = None,
                       context: str = "") -> tuple[int, list[str]]:
    """把模型交回的「原文 → 写成」用到逐片行上（**就地改** `rows`）。返回 (改了几种写法, 没采用的说明)。

    两道闸任一道过了就收：只多出 `allowed_inserts` 那几个字（老的那道，两边去掉那几个字后逐字相同）；
    或者 `_config_safe`——数字、层数、每一片的钢化程度 / 颜色 / 弯 / 均质 / 镀膜 / 间隔条、字母都没动
    （2026-10-16，见 `_config_safe`）。两道都过不了就不采用、照原文印：配置印错就是切错玻璃。
    `context`：原件的全文，新加的括号说明（「（透明）」）要在里面找得到。模型没交回、交回的不是列表，一律照原文。
    """
    if not isinstance(answer, list):
        return 0, []
    inserts = allowed_inserts(cfg)
    mapping: dict[str, str] = {}
    rejected: list[str] = []
    for item in answer:
        if not isinstance(item, dict):
            continue
        src = str(item.get("原文") or item.get("from") or item.get("original") or "").strip()
        dst = str(item.get("写成") or item.get("to") or item.get("written") or "").strip()
        if not src or not dst or src == dst:
            continue
        if _skeleton(src, inserts) != _skeleton(dst, inserts):
            why = _config_safe(src, dst, context)
            if why:
                rejected.append(f"玻璃配置「{src}」写成「{dst}」{why}，没采用、照原文印")
                continue
        mapping[src] = dst
    used: set[str] = set()
    for row in rows:
        new = mapping.get(row.get("product_config", ""))
        if new:
            used.add(row["product_config"])
            row["product_config"] = new
    return len(used), rejected
