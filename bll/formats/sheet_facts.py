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

import re as _re
import sys
import unicodedata as _ud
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
    radius = getattr(line, "radius_mm", None)
    no = str(line.glass_no or "").strip()
    if radius is not None and no and not _R_LINE_RE.search(no):
        # 半径列有数的那一片：半径写在编号下一行「R1500」（2026-10-19 用户拍板 4A，同规则「弯钢玻璃的半径写在编号下面」）
        no = f"{no}\n{_r_text(radius)}"
    return {
        "product_config": repair_config_typos(str(line.product_config or "").strip()),
        "glass_no": no,
        "height_mm": line.height_mm,
        "width_mm": line.width_mm,
        "qty": line.qty,
        "area_m2": area,
        "unit_price": line.unit_price,
        "amount": getattr(line, "amount", None),                # 只取原件写着的
        #: 半径列有数 = 弯玻璃（给模型看配置时挂 `CURVED_MARK`，改写时每片许写「弯」；见 `apply_config_names`）
        "curved": radius is not None,
    }


#: 编号下面那一行的半径（「R1500」「R=900」）
_R_LINE_RE = _re.compile(r"(?:^|\n)\s*R\s*=?\s*\d+(?:\.\d+)?\s*$")


def _r_text(radius) -> str:
    r = float(radius)
    return f"R{int(r)}" if r.is_integer() else f"R{fmt_num(r, 1)}"


#: 「12Ar8+1.52PVB」：中空层和下一片的厚度之间漏了「+」（2026-10-19 比对组组5的报价单，整列都这么写）。
#: 只认「中空层记号紧跟一两位数字、后面就是 +」这一种，别的一个字不动
_GLUED_SPACER_RE = _re.compile(r"(\d+(?:\.\d+)?\s*A[rR]?)(\d{1,2})(?=\+)")


def repair_config_typos(config: str) -> str:
    """配置原文里机械的笔误修一处：「12Ar8+」→「12Ar+8+」（中空层后面漏了加号）。改不改都说得清，别的一个字不动。"""
    return _GLUED_SPACER_RE.sub(r"\1+\2", str(config or ""))


_CONFIG_NUM_SPLIT_RE = _re.compile(r"(\d+(?:\.\d+)?)")


def unify_autofill(rows: list[dict]) -> list[str]:
    """同一张表里连着几行的配置只差一个数字、而且逐行加一（8、9、10…25）：那是表格拖出来的，按第一行统一
    （2026-10-19 比对组组5，用户拍板 13A）。**就地改** `rows`，回说给人听的几句。

    判据故意窄：连着三行以上、去掉数字之后一字不差、只有一个数字的位置不一样、那个数从第一行起每行正好加 1。
    真正不同的配置（厚度 8 对 12、A 对 Ar）不会连着每行加一；两行的也不算（没法分清是拖的还是两种）。"""
    said: list[str] = []
    i = 0
    while i < len(rows):
        first = str(rows[i].get("product_config") or "")
        parts = _CONFIG_NUM_SPLIT_RE.split(first)
        j = i + 1
        while j < len(rows):
            other = _CONFIG_NUM_SPLIT_RE.split(str(rows[j].get("product_config") or ""))
            if len(other) != len(parts) or other[0::2] != parts[0::2]:
                break
            diff = [k for k in range(1, len(parts), 2) if other[k] != parts[k]]
            if len(diff) != 1:
                break
            k = diff[0]
            try:
                if float(other[k]) != float(parts[k]) + (j - i) or "." in parts[k] or "." in other[k]:
                    break
            except ValueError:
                break
            if j > i + 1:
                prev = _CONFIG_NUM_SPLIT_RE.split(str(rows[j - 1].get("product_config") or ""))
                if [x for x in range(1, len(parts), 2) if prev[x] != parts[x]] != [k]:
                    break
            j += 1
        run = j - i
        if run >= 3 and first:
            k = next((x for x in range(1, len(parts), 2)
                      if _CONFIG_NUM_SPLIT_RE.split(str(rows[i + 1].get("product_config") or ""))[x] != parts[x]), None)
            last = _CONFIG_NUM_SPLIT_RE.split(str(rows[j - 1].get("product_config") or ""))[k] if k is not None else ""
            for row in rows[i:j]:
                row["product_config"] = first
            said.append(f"第 {i + 1} 到 {j} 行的玻璃配置只有一个数字逐行加一（{parts[k]} 到 {last}），"
                        f"是表格拖出来的，按第 {i + 1} 行统一成「{first}」")
            i = j
        else:
            i += 1
    return said


#: 弯玻璃的配置给模型看时挂在后面的记号（半径列有数的那几片，2026-10-19 用户拍板 4A）：
#: 同一个配置原文有的片带半径、有的不带，是两种产品，要两条改写
CURVED_MARK = "〔带半径，弯玻璃〕"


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
            rows = [_row_of(line) for line in sheet.lines]
            facts.notes.extend(f"{ml.source_file}「{sheet.sheet_name}」：{s}" for s in unify_autofill(rows))
            facts.rows.extend(rows)
    for row in facts.rows:
        config = row["product_config"]
        key = config + (CURVED_MARK if row.get("curved") else "") if config else ""
        if key and key not in facts.configs:
            facts.configs.append(key)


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


#: 膜系号（「XDTN0080」「XETN0080」「QDE11-58」）：2026-10-19 用户拍板 2A——产品名称里只写「双银Low-E」「无银Low-e」，
#: 膜系号写在加工要求「膜系」那一行。改写时从配置里拿掉它不算丢字母，只要原件里有这个号
_FILM_CODE_RE = _re.compile(r"[A-Z]{2,}\d{2,}(?:-\d+)?")
#: 整个配置末尾的品种字样（「夹胶中空玻璃」「钢化中空玻璃」）：说的是整块玻璃，不是最后那一片的工艺，比对时去掉
_PRODUCT_SUFFIX_RE = _re.compile(r"(?:夹胶|夹层)?(?:中空)?(?:钢化)?玻璃$")
#: 夹胶的胶片：它两边那两片是同一组，一片写了钢化程度、另一片没写的，按写了的那一片（同规则 8 颜色那一条）
_FILM_LAYER_RE = _re.compile(r"PVB|SGP|EVA|胶片")
#: 配置末尾「双白玻」「双超白」这种说两片颜色的字样（「15+瓷白+15双白玻夹胶」，2026-10-19 比对组组7 聊天记录）：
#: 说的是两片玻璃都是这个颜色，不是最后那一片的工艺；后面跟着的「夹胶」「夹层」是整块玻璃的品种
_BOTH_COLOR_RE = _re.compile(r"双\s*(超白|白玻|白)\s*(?:夹胶|夹层|中空|玻璃)*$")
#: 整个配置末尾光秃秃的「夹胶」「夹层」（「15+瓷白+15夹胶」）：同 `_PRODUCT_SUFFIX_RE`，说的是品种不是最后一片
_LAMINATED_SUFFIX_RE = _re.compile(r"(?:夹胶|夹层)(?:中空)?(?:玻璃)?$")
#: 夹胶里只写了胶片颜色的一层（「15+瓷白+15」里的「瓷白」）：那是一层胶片，写全称时成「PVB（瓷白）」
_FILM_COLOR_ONLY_RE = _re.compile(r"^\s*(瓷白|乳白|彩色|透明|磨砂|灰色|茶色|蓝色|绿色|白色|黑色)\s*$")
_FILM_LETTERS = ("PVB", "SGP", "EVA")


def _is_film(layer: str) -> bool:
    """这一层是胶片（写了 PVB / SGP / EVA / 胶片，或只写了胶片的颜色）。"""
    return bool(_FILM_LAYER_RE.search(layer) or _FILM_COLOR_ONLY_RE.match(layer))


def _partner_temper(layers: list[str], i: int) -> str:
    """第 i 片隔着胶片的那一片写了什么钢化程度（夹胶的两片按写了的那一片；没有就空串）。"""
    for j in (i - 2, i + 2):
        if 0 <= j < len(layers) and 0 <= min(i, j) + 1 < len(layers) \
                and _is_film(layers[min(i, j) + 1]) and _temper(layers[j]):
            return _temper(layers[j])
    return ""


def _config_safe(src: str, dst: str, context: str, *, curved: bool = False) -> str:
    """模型照本厂规则改写的配置名**会不会切错玻璃**。回「哪里不对」，空 = 收。

    2026-10-16 比对组第二组：Excel 料单（客户的委外单）由程序读逐片，配置名原先只许补「mm」「化」两个字，
    「15mm超白(半钢)/3.04PVB/15mm超白(半钢)」照规则 8 写成「15mm超白半钢化+3.04PVB（透明）+15mm超白半钢化」
    （人工合同就是这么写的）一律被拒、照原文印。改成只守「改了就是另一种玻璃」的那几样，写法交给规则：
    - 数字一个不改、先后不变（厚度、胶片厚度、中空层里的数）；
    - 几层几片不变（`+` 与 `/` 都算片与片之间的分隔）；
    - 每一片：钢化还是半钢化、超白还是白玻、弯、均质、Low-E、暖边 / 铝条、(结) 两边一样；
      原文这一片没写颜色的，只许写成别的片上写着的那种颜色（规则 8：照同一组夹层里另一片的颜色写）；
    - 字母（PVB、SGP、Ar、A、(T)）一个不丢、不添，只许多出 mm、「8C」的 C 写成超白；
    - 新加的括号里的字（「（透明）」）要在原件里找得到，否则不收。

    2026-10-19 比对组组5之后放开的几样（都是用户拍板或原件写明了的，不是猜）：
    - `curved`（半径列有数）：每一片许写「弯」（4A）；
    - 膜系号许从配置里拿掉——只要原件里有这个号（2A，它写在加工要求「膜系」行）；
    - 原件说明里写了「超级节能膜」是无银膜的，配置里的「超级节能膜」按「无银Low-e」比（3A）；
    - 原件说明里写了用结构胶合片的，中空层许添「(结)」；
    - 夹胶两片一片写了钢化程度、另一片没写的，按写了的那一片（同颜色那一条的理）；
    - 整个配置末尾的「夹胶中空玻璃」这类品种字样不算最后一片的工艺。

    2026-10-19 比对组组7（聊天记录「15+瓷白+15双白玻夹胶」，员工写「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」）
    放开的夹胶简写：末尾「双白玻」「双超白」是两片玻璃的颜色、不算最后一片的工艺；末尾光秃秃的「夹胶」是品种；
    只写了颜色的一层（「瓷白」）是一层胶片，许写成「PVB（瓷白）」（字母 PVB 这时许添）；写成全称时许多出**没有厚度数字**的
    胶片层（瓷白胶片外再配一层「PVB（透明）」，那是厂里的规则写的），玻璃片数与原件写了的那几层胶片一个不变。
    """
    s, d = _norm_config(src), _norm_config(dst)
    ctx = _norm_config(context)
    for code in set(_FILM_CODE_RE.findall(s)):
        if code not in d and code in ctx:
            s = s.replace(code, "")
    if "无银" in ctx and "超级节能膜" in s:
        s = s.replace("超级节能膜", "无银LOW-E")
    s, d = _PRODUCT_SUFFIX_RE.sub("", s), _PRODUCT_SUFFIX_RE.sub("", d)
    lam_words = any(w in s for w in ("夹胶", "夹层", "胶片"))
    both_color = ""
    m = _BOTH_COLOR_RE.search(s)
    if m:
        both_color = "超白" if m.group(1) == "超白" else "白玻"
        s = s[:m.start()]
    s, d = _LAMINATED_SUFFIX_RE.sub("", s), _LAMINATED_SUFFIX_RE.sub("", d)
    if _NUM_RE.findall(s) != _NUM_RE.findall(d):
        return "改了数字"
    s_layers, d_layers = _SEP_RE.split(s), _SEP_RE.split(d)
    s_film_i = [i for i, x in enumerate(s_layers) if _is_film(x)]
    shorthand = lam_words or any(_FILM_COLOR_ONLY_RE.match(s_layers[i]) for i in s_film_i)
    extra_films: list[str] = []
    if len(s_layers) == len(d_layers):
        pairs = [(i, a, b) for i, (a, b) in enumerate(zip(s_layers, d_layers))]
    else:
        # 夹胶的简写写成全称时多出的胶片层（「PVB（透明）」，没有厚度数字）：玻璃片数与写了的那几层胶片都不变才收
        d_film_i = [i for i, x in enumerate(d_layers) if _is_film(x)]
        s_glass = [(i, x) for i, x in enumerate(s_layers) if i not in s_film_i]
        d_glass = [x for i, x in enumerate(d_layers) if i not in d_film_i]
        s_films = [(i, s_layers[i]) for i in s_film_i]
        d_films = [d_layers[i] for i in d_film_i]
        if not shorthand or len(s_glass) != len(d_glass) or not len(s_films) <= len(d_films) <= len(s_films) + 1:
            return "改了层数"          # 多出的胶片层最多一层（瓷白胶片外配一层透明胶片）
        extra_films = [f for f in d_films[len(s_films):] if not _NUM_RE.search(f) and _FILM_LAYER_RE.search(f)]
        if len(extra_films) != len(d_films) - len(s_films):
            return "改了层数"
        pairs = [(i, a, b) for (i, a), b in zip(s_glass, d_glass)] + [(i, a, b) for (i, a), b in zip(s_films, d_films)]
    s_colors = {c for c in (_color(x) for x in s_layers) if c}
    if both_color:
        s_colors.add(both_color)
    for i, a, b in pairs:
        if _temper(a) != _temper(b) and not (not _temper(a) and _temper(b) == _partner_temper(s_layers, i)):
            return "改了钢化程度"
        ca, cb = _color(a), _color(b)
        if ca and ca != cb:
            return "改了玻璃颜色"
        if not ca and cb and cb not in s_colors:
            return "添了原文里没有的玻璃颜色"
        if _FILM_COLOR_ONLY_RE.match(a) and a.strip() not in b:
            return "改了胶片颜色"
        for mark in _KEEP_MARKS:
            if (mark in a) == (mark in b):
                continue
            if mark == "弯" and curved and mark in b:
                continue
            if mark == "结" and mark in b and "结构胶" in ctx:
                continue
            return "改了弯、均质、间隔条这类工艺"
        if any(mark in a for mark in _LOWE_MARKS) != any(mark in b for mark in _LOWE_MARKS):
            return "改了镀膜"
    s_letters = set(_LETTERS_RE.findall(s.replace("MM", " ")))
    d_letters = set(_LETTERS_RE.findall(d.replace("MM", " ")))
    if _C_SUPER_RE.search(s):
        s_letters.discard("C")
    allowed = set(_FILM_LETTERS) if shorthand and not (s_letters & set(_FILM_LETTERS)) else set()
    if not d_letters <= s_letters | {"C"} | allowed or not s_letters - {"C"} <= d_letters:
        return "改了字母（胶片、膜系、中空层）"
    old_parens = set(_PAREN_RE.findall(s))
    for layer in d_layers:
        for inner in _PAREN_RE.findall(layer):
            if inner in old_parens:
                continue
            if layer in extra_films and inner == "透明":
                continue                # 多出的那层透明胶片：厂里的规则写的，不是原件上的字
            for run in _CJK_RUN_RE.findall(inner):
                if run not in ctx and run not in s:
                    return f"括号里添了原件里没有的「{run}」"
    return ""


#: 模型加在括号里、原件里没有的字（「（透明）」）：只去掉那一截，别的照收（2026-10-19）
_ANY_PAREN_RE = _re.compile(r"[(（]([^()（）]*)[)）]")

#: 规则 8 里两条原件写明了就该补、模型却常漏的括号说明，改由程序按原件补（2026-10-19 比对组组5、组6）：
#: 中空层「(结)」——原件写了用结构胶（「用结构胶合片」「结构胶深8mm」）；胶片「(透明)」——原件写了「透明PVB」「PVB透明」
_SPACER_LAYER_RE = _re.compile(r"^(\s*\d+(?:\.\d+)?\s*(?:Ar|AR|A)(?![A-Za-z])[^()（）]*?)(\s*)$")
_FILM_PLAIN_RE = _re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:PVB|SGP|EVA)\s*$", _re.I)
_STRUCT_NEG_RE = _re.compile(r"(?:不用|不打|没有|无|不加|不要)\s*结构胶")
_CLEAR_FILM_RE = _re.compile(r"透明\s*(?:PVB|SGP|EVA)|(?:PVB|SGP|EVA)\s*透明|透明胶片", _re.I)


def source_marks(config: str, context: str) -> tuple[str, list[str]]:
    """按原件补「(结)」「(透明)」。回 (补过的配置, 补了什么)。原件没写、或写明了不用的一个字不加。"""
    text = str(config or "")
    ctx = str(context or "")
    if not text or not ctx:
        return text, []
    notes: list[str] = []
    layers = _re.split(r"([+/])", text)
    want_struct = "结构胶" in ctx and not _STRUCT_NEG_RE.search(ctx)
    want_clear = bool(_CLEAR_FILM_RE.search(ctx))
    for i, layer in enumerate(layers):
        if layer in ("+", "/"):
            continue
        if want_struct and "结" not in layer and _SPACER_LAYER_RE.match(layer):
            layers[i] = layer.rstrip() + "(结)" + layer[len(layer.rstrip()):]
            notes.append("(结)")
        elif want_clear and _FILM_PLAIN_RE.match(layer):
            layers[i] = layer.rstrip() + "(透明)" + layer[len(layer.rstrip()):]
            notes.append("(透明)")
    return "".join(layers), notes


def _drop_unsupported_parens(dst: str, src: str, context: str) -> tuple[str, list[str]]:
    """去掉改写里原件、原文里都找不到的括号说明。回 (去掉之后的写法, 去掉了哪几截)。"""
    s, ctx = _norm_config(src), _norm_config(context)
    dropped: list[str] = []

    def keep(m: _re.Match) -> str:
        inner = m.group(1)
        if _norm_config(inner) in set(_PAREN_RE.findall(s)):
            return m.group(0)
        for run in _CJK_RUN_RE.findall(_norm_config(inner)):
            if run not in ctx and run not in s:
                dropped.append(inner)
                return ""
        return m.group(0)

    return _ANY_PAREN_RE.sub(keep, dst), dropped


def apply_config_names(rows: list[dict], answer, *, cfg: dict | None = None,
                       context: str = "") -> tuple[int, list[str]]:
    """把模型交回的「原文 → 写成」用到逐片行上（**就地改** `rows`）。返回 (改了几种写法, 没采用的说明)。

    两道闸任一道过了就收：只多出 `allowed_inserts` 那几个字（老的那道，两边去掉那几个字后逐字相同）；
    或者 `_config_safe`——数字、层数、每一片的钢化程度 / 颜色 / 弯 / 均质 / 镀膜 / 间隔条、字母都没动
    （2026-10-16，见 `_config_safe`）。两道都过不了就不采用、照原文印：配置印错就是切错玻璃。
    `context`：原件的全文，新加的括号说明（「（透明）」）要在里面找得到。模型没交回、交回的不是列表，一律照原文。
    """
    inserts = allowed_inserts(cfg)
    mapping: dict[tuple[str, bool], str] = {}
    rejected: list[str] = []
    for item in answer if isinstance(answer, list) else []:
        if not isinstance(item, dict):
            continue
        src = str(item.get("原文") or item.get("from") or item.get("original") or "").strip()
        dst = str(item.get("写成") or item.get("to") or item.get("written") or "").strip()
        curved = src.endswith(CURVED_MARK)
        src = src[:-len(CURVED_MARK)].strip() if curved else src
        dst = dst.replace(CURVED_MARK, "").strip()
        if not src or not dst or src == dst:
            continue
        if _skeleton(src, inserts) != _skeleton(dst, inserts):
            why = _config_safe(src, dst, context, curved=curved)
            if why.startswith("括号里添了"):
                dst2, dropped = _drop_unsupported_parens(dst, src, context)
                if dropped and not _config_safe(src, dst2, context, curved=curved):
                    rejected.append(f"玻璃配置「{dst2}」：括号里原件没有的「{'、'.join(dropped)}」去掉了")
                    dst, why = dst2, ""
            if why:
                rejected.append(f"玻璃配置「{src}」写成「{dst}」{why}，没采用、照原文印")
                continue
        mapping[(src, curved)] = dst
    used: set[str] = set()
    marked: dict[str, str] = {}
    for row in rows:
        key = (row.get("product_config", ""), bool(row.get("curved")))
        new = mapping.get(key)
        if new:
            used.add(key[0] + (CURVED_MARK if key[1] else ""))
            row["product_config"] = new
        # 原件写了结构胶 / 透明胶片的，(结) / (透明) 由程序补（规则 8 那两条模型常漏，2026-10-19 比对组组5、组6）
        fixed, added = source_marks(str(row.get("product_config") or ""), context)
        if added:
            marked[fixed] = "、".join(dict.fromkeys(added))
            row["product_config"] = fixed
    for fixed, what in marked.items():
        rejected.append(f"玻璃配置「{fixed}」：原件写了结构胶 / 透明胶片，{what} 由程序补的")
    return len(used), rejected
