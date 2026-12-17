"""表格里「这一行是什么、哪一格是什么」交给模型认，程序照它取数（2026-12-15 用户：「其实能让模型判的，就让模型判，
语义理解的部分模型绝对比程序优秀，只是算数方面要程序。」）。

与 `bll/formats/column_map` 分工：那边认「哪一列是什么」（每种表头问一次、记下来），这边认「哪一行是什么」（每份表问一次）——
分组行（「产品名称：…」）、小计、合计、附加计费、定金余款、备注、加工要求、条款、没写全宽高的玻璃、尺寸档、表头重写一遍、
表到这里完了，以及合同抬头上的供方、需方、订货与交货日期、提货方式、项目名称。原先这些全是程序按字认的
（`bll/parsers/piece_table` 的 `_LEAD_RE` / 定金词 / `_unsized_row` 与 `check_rules.yaml` 的 `unsized_rows` 一整段、
`bll/parsers/extra_rows` 在 Excel 这条路上的两套费用词、`bll/parsers/xls_contract` 的标签词、`check/ai_review` 的合计 /
产品名称 / 技术要求），碰上一种新写法就加一个词，第一步（Excel）换完一并删了。

怎么认（`ask_items`）
--------------------
每张认出了表头的表**整张**交给模型（每一行写成「列号=内容」、空格子不写，表头那一行旁边写着各列是什么；一张最多
`_ROWS_PER_SHEET` 行、整份最多 `_ROWS_TOTAL` 行；一片玻璃那种行一格最多 `_CELL_CHARS` 个字，别的行 `_NOTE_CHARS` 个——
「加工要求」那一大格里写着项目名称），模型只列出**不是一片玻璃**的那几行、
说清是哪一种、哪一格是什么（`ROWS_PROMPT`）。**模型只指格子、不抄数**：一格里只要一截的（「供方：XX公司」里的公司名、
「调弧共计3个」里的「3个」）照抄那一截原文，程序核它逐字在那一格里（去空白比），核不上那一项不用、只进日志。
同一份表同几行字在这个进程里只问一次（`column_map.ask_once`，与认表同一份）。问不成（没配模型、连不上、在 `column_map.without_model()`
里）：交 None，调用方只读宽高都写成数的那几行，别的行一行不认。不像一片玻璃、模型又没说它是什么的行（没问成、没交给模型看，
或者模型漏列了）一律照实数进 `SheetRead.unknown`（「表里有 N 行没认出是什么」，铁律 3）。

程序照做（`read_layout`）
-----------------------
- 一片玻璃 = 模型没列出、宽高那一（几）格都是纯数（数后面可以跟抄字写进括号里的记号「2684（画了三角）」，`numfmt.mark_num`，`piece_like`）、排在合计 / 表尾上面的行；宽 / 高分几列写的取最大的
  （`side_cols`）。宽高写在同一格的（「规格(宽×高)」那一列写着「1200×800」）由认表那一问说先写的是哪一边（`SIZE_KEYS`，
  没说的照本厂「照书写先后」那条规则，见 `column_map._size_key`），程序照 `numfmt.size_pair` 拆两个数。编号：表上有「标识」列、那一格是字母或数字开头的取它，不然取编号列（2026-10-16 组2 用户拍板，
  这是看那一格的样子，不是认字）。配置：这一格写了就是它，空着看是不是在合并格里（xlrd 给的合并区），再空着跟分组行；
  认表那一问说配置分在几列写的（「厚度 | 规格配置」「种类 | 厚度」），照它说的先后连起来（`_joined_config`：前一截是光秃秃的
  数、后一截不是数打头的，数后面补「mm」；已经包含在前面的那一截不重复），这一行记 `config_joined`（2026-12-16 第四笔 B2，
  原先报价 `grid_items` 按「厚度」「种类」两个词拼，核对框读出来的行没配置、报价另照表头补一遍）。
- 认表那一问说宽高写的是米（`Layout.meters`，`size_unit`）的，宽高读出来乘 1000 换成毫米（保留到 0.1 毫米，面积不动；
  2026-12-18 第四笔 B7，图纸上画的表「宽度/M」「高度/M」；`SheetRead.meters` 记着换过）。
- 模型说「没写全宽高的玻璃」的那一行照列读，宽高那一格认带字的数（「约1200」「1200mm」，`numfmt.num_and_unit`），
  还读不成数的那一格原文记在 `width_text` / `height_text`（「1555+1955」，报价挑大的当宽、标「程序推」）；排在合计
  下面的记着（`SheetRead.unsized` 第三格），只有核对框那一读收进料单（`with_unsized`）；宽高写全、排在合计下面（表头没再写一遍）
  的同样记成排在合计下面（组2 程序出的合同，第二张委外单接在第一个「总计」下面）。
- 小计行写着的单价补给这一组没写单价的行，这一组只有一行时金额也给它（2026-10-16 组2 委外单；面积 × 单价对得上才给，`_agrees`）；
  表分几段、合计之后表头又写一遍的接着读，后一个合计换掉前一个（组5）；合计行给片数、面积、金额；
  附加计费照指的格子读名目、数量、单价、金额，分三档（同 `extra_rows` 文件头的口径，只是不再按字分）：数量、单价都读得出的
  （原先「共计 N 个、单价写元/」那一档）缺省就收；只读得出金额的、金额也没有的两档只在 `all_fees`（导入、重解析、核对框）时收。
- 模型说「不做了」（`cancelled`：一道线划过去、抄字写着「（划掉）」、写着作废、表上写明不做了）的那一行不当一片玻璃，
  编号格原文记进 `SheetRead.cancelled`（2026-12-17 第四笔 B4a：原先 `row_guard` 补行那一道按「划掉 / 划去 / 作废……」一串词认；
  只有一道线穿过字才算划掉，字是红的、蓝的、加粗、底色不同都不算——2026-11-03 拍板，写在问法里）。每一行读成的料单行
  带着那一行的格子原文（`MaterialLine.source_cells`，只在内存里，补行认记号用）。
- 数一律由程序从指的那一格读（`numfmt.num_and_unit`：「单价:1175」「300元/个」「预付定金：19000」）；读不出就空着。

线程：问模型会打网，只在后台线程里调（调用方都在后台：导入、核对 worker、整理页、报价 job）。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field

from bll.numfmt import mark_num, num_and_unit, size_pair, size_rest

#: 交给模型的行数上限：一张表、整份；一格最多几个字（只为认是什么，原文由程序取）：一片玻璃那种行、别的行
_ROWS_PER_SHEET, _ROWS_TOTAL, _CELL_CHARS, _NOTE_CHARS = 400, 800, 60, 400
_WS_RE = re.compile(r"[\s　]+")
#: 宽高认带字的数时只认这几种单位（「1.2m」不当 1.2 毫米）
_SIZE_UNITS = ("", "mm", "MM", "Mm", "㎜", "毫米")

#: 每一种行带哪几格（模型说的）；第二格是少了它这一项就不用的那一格
KINDS: dict[str, tuple[tuple[str, ...], str]] = {
    "group": (("config",), "config"),
    "subtotal": (("unit_price", "amount"), ""),
    "total": (("qty", "area", "amount"), ""),
    "fee": (("name", "qty", "unit_price", "amount"), "name"),
    "deposit": (("cell",), "cell"),
    "balance": (("cell",), "cell"),
    "note": (("cell",), "cell"),
    "requirements": (("cell",), "cell"),
    "terms": (("cell",), "cell"),
    "tier": (("label",), ""),
    "unsized": ((), ""),
    "header": ((), ""),
    "end": ((), ""),
    "skip": ((), ""),
    "cancelled": ((), ""),
    "supplier": (("cell",), "cell"),
    "customer": (("cell",), "cell"),
    "order_date": (("cell",), "cell"),
    "delivery_date": (("cell",), "cell"),
    "pickup_method": (("cell",), "cell"),
    "project_name": (("cell",), "cell"),
}
#: 整份是什么单据（认行那一问顺带说的 "doc"）：合同那一读只在模型说是「合同」时才认供方、才把逐片并成价表
#: （`xls_contract.parse_contract`；导入靠「有价档或有供方」认合同）
DOC_KINDS = ("合同", "订单", "料单", "对账单", "报价单", "别的")
#: 抬头上的几样（合同那几格）：哪一行都可能有，不挡这一行当一片玻璃
FIELD_KINDS = ("supplier", "customer", "order_date", "delivery_date", "pickup_method", "project_name", "requirements")
#: 模型说了这几种的行不是一片玻璃
_NOT_PIECE = frozenset(KINDS) - frozenset(FIELD_KINDS)
#: 列名给模型看的叫法（表头那一行旁边写着）
ROLE_ZH = {"glass_no": "编号", "mark": "标识", "seq": "序号", "width_mm": "宽", "height_mm": "高", "qty": "数量",
           "product_config": "配置", "piece_area_m2": "单片面积", "total_area_m2": "面积", "unit_price": "单价",
           "amount": "金额", "drawing_no": "图号", "frame_drawing_no": "副框图号", "radius_mm": "半径", "remark": "备注",
           "size_wh": "宽×高", "size_hw": "高×宽"}
#: 宽高写在同一格的那一列在 `Layout.col_at` 里的键：先写宽的、先写高的（`column_map._locate` 照模型说的先后或本厂规则定）
SIZE_KEYS = {"size_wh": True, "size_hw": False}

ROWS_PROMPT = """下面是一份表格（{name}）里的几张表。每一行开头是行号，格子写成「列号=内容」（空格子不写）；
每张表的表头已经认出来了，各列是什么写在【】里。

把**不是一片玻璃**的那几行找出来，说清是什么、哪一格是什么。是一片玻璃、宽高数量都写成数的行不用列。
只输出一个 JSON 对象：{{"doc": 这份是什么单据, "items": [ ... ]}}。
"doc" 写「合同」（加工承揽合同、购销合同这类写明供需双方、要签字盖章的合同）、「订单」（客户的订货单、委外单、下单汇总、
生产加工单）、「料单」、「对账单」、「报价单」或「别的」，照这份单据自己是什么写，不照它里面提到了什么。
"items" 每一项写成 {{"sheet": 工作表名, "row": 行号, "kind": 哪一种, 这一种带的几格}}，
例如 {{"sheet": "Sheet1", "row": 18, "kind": "total", "qty": "D", "amount": "G"}}；一行可以有几项。"kind" 是下面一种：
- "group"：分组行（「产品名称：…」，下面几行玻璃的配置是它），带 "config"：写着配置的那一格；
- "subtotal"：小计行（表分成几段、每段末尾各有一行合计，后面还有共计或者表头又写一遍接着列的，每一段的那一行也算），
  可带 "unit_price"、"amount"（写着这一组单价、金额的那一格）；
- "total"：整张表的合计 / 总计 / 共计行，可带 "qty"、"area"、"amount"（片数、面积、金额那几格；写着几个金额的，"amount" 指连附加计费在内的那个总数）；
- "fee"：附加计费（打孔、调弧、副框、切边、木箱、包装、运费、安装……，不按平方算的钱），带 "name"：名目那一格，
  可带 "qty"（数量，如「3个」）、"unit_price"（单价，如「300元/个」）、"amount"（金额）；列在名目写在的那一行（行号照那一行开头的数）。
  小计行、合计行上只写着一个附费数（「附费:900」）、没写名目的，同一笔钱只列一次（列在合计那一行）；
- "deposit"：定金 / 订金那个数在哪一格（"cell"）；"balance"：余款 / 应结算货款那个数在哪一格（"cell"）；
- "note"：备注、说明、注（"cell"）；"requirements"：加工要求那一段（"cell"）；"terms"：合同条款（「备注：1.… 2.…」，"cell"）；
- "unsized"：是一片玻璃，可宽高没写全、写成了字（「约1200」「见图」），或者排在合计下面；
- "tier"：一档价（「3米以内」这种按尺寸分档、没有宽高的行），可带 "label"：写着这一档的那一格；
- "cancelled"：这一片不做了——一道线从字上划过去（抄出来的字写着「（划掉）」「（这一行被划掉）」）、写着作废，或者表上写明这一片不做了；
  字是红色、蓝色、加粗、底色不一样都不算；
- "header"：表头又写了一遍（下面接着列这张表的玻璃）；"end"：表到这里就完了（「技术要求」、落款，下面不是这张表的）；"skip"：别的，不是一片玻璃；
- 合同抬头上写明了的（没写的不要猜）："supplier" 供方（写着「供方」「卖方」的那一方）、"customer" 需方、
  "order_date" 订货日期、"delivery_date" 交货日期、"pickup_method" 提货方式（打了勾的那一项）、"project_name" 项目名称，带 "cell"。
"sheet" 照【工作表 …】里的名字一个字不改地抄，连前面的编号。「格」写列号（"A"）。那一格里只要一截的（「供方：XX公司」里的公司名、「调弧共计3个」里的「3个」、「代办运输（ ）自提（√）」里的
「自提」），写成 {{"cell": "A", "text": "那一截原文"}}，一个字不改地照抄。不要算，不要改数。

{body}
"""


@dataclass
class Layout:
    """一张认出了表头的表：格子、表头在第几行（0 起；-1 = 这张没有自己的表头、照上一张的列读）、占几行、每一样在第几列。"""

    name: str
    grid: list
    header_idx: int
    span: int
    col_at: dict
    #: 合并区 [(起行, 止行, 起列, 止列)]（xlrd 的写法，止不含）；没有给空
    merged: list = field(default_factory=list)
    #: 没有自己的表头时，照的是哪一张的列
    follows: str = ""
    #: 宽、高写的是米（认表那一问说的 `size_unit`）：读宽高时乘 1000（2026-12-18 第四笔 B7）
    meters: bool = False

    @property
    def body_start(self) -> int:
        return self.header_idx + self.span if self.header_idx >= 0 else 0


@dataclass
class Item:
    """模型说的一项：第几行（0 起）、哪一种、几格指的是什么（已核过、交的是那一格或那一截的原文）。"""

    row: int
    kind: str
    refs: dict = field(default_factory=dict)
    #: 那一格是整格交的（没截一段）：取名字、日期时要去掉冒号前面的标签
    whole: set = field(default_factory=set)


@dataclass
class Fee:
    name: str = ""
    qty: float | None = None
    unit: str = ""
    unit_price: float | None = None
    amount: float | None = None

    @property
    def bucket(self) -> str:
        """缺省就收的（数量、单价都读得出）/ 只有金额的 / 金额也没有的。"""
        if self.qty is not None and self.unit_price is not None:
            return "priced"
        return "more" if self.amount is not None else "unpriced"


@dataclass
class SheetRead:
    """一张表照列、照行读出来的东西。`lines` 只有一片片的玻璃（不含没写全宽高的）。"""

    name: str
    lines: list = field(default_factory=list)
    #: 没写全宽高的玻璃、排在合计下面的玻璃：(料单行, 它前面有几片, 是不是排在合计下面)
    unsized: list = field(default_factory=list)
    fees: list = field(default_factory=list)
    total_qty: int | None = None
    total_area_m2: float | None = None
    total_amount: float | None = None
    deposit: float | None = None
    balance_due: float | None = None
    notes: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)
    #: 尺寸档 [(配置, 档, 面积, 单价, 金额)]
    tiers: list = field(default_factory=list)
    #: 认行没问成时，宽高没都写成数、又不是空着的行有几行（没认出是什么）
    unknown: int = 0
    has_price_col: bool = False
    #: 这一张宽高是从米换成毫米读的（`Layout.meters`；图纸上的表要说「表头写的单位是米」）
    meters: bool = False
    #: 读到表尾时还管着的那一组配置（续表接着用：「产品名称：…」写在上一页最后、下一页接着是那一组的明细）
    last_group: str = ""
    #: 模型说不做了（划掉、作废、写明不做了）的那几行：(表上第几行 0 起, 那一行编号格原文)；不当一片玻璃、不进 `lines`
    cancelled: list = field(default_factory=list)


# ---------------------------------------------------------------- 列号

def col_letter(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        out = chr(65 + rem) + out
    return out


def col_index(text) -> int | None:
    s = str(text or "").strip().upper()
    if not s or not s.isascii() or not s.isalpha() or len(s) > 3:
        return None
    n = 0
    for ch in s:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _compact(text) -> str:
    return _WS_RE.sub("", str(text or ""))


def _cell(row, ci) -> str:
    if ci is None or ci < 0 or ci >= len(row):
        return ""
    return str(row[ci] if row[ci] is not None else "").strip()


# ---------------------------------------------------------------- 问模型

def _legend(col_at: dict) -> str:
    parts = []
    for role, ci in sorted(col_at.items(), key=lambda kv: kv[1]):
        base = role.split("+", 1)[0]
        parts.append(f"{ROLE_ZH.get(base, base)}={col_letter(ci)}")
    return "，".join(parts)


def _row_text(row, limit: int) -> str:
    cells = [(i, str(c if c is not None else "").replace("\n", " ").strip()) for i, c in enumerate(row)]
    return " | ".join(f"{col_letter(i)}={t[:limit]}" for i, t in cells if t)


def rows_prompt(name: str, layouts: list[Layout]) -> str:
    parts, budget = [], _ROWS_TOTAL
    for lay in layouts:
        if budget <= 0:
            break
        if lay.header_idx >= 0:
            head = f"【工作表 {lay.name}】表头在第 {lay.header_idx + 1} 行（{_legend(lay.col_at)}）"
        elif lay.follows:
            head = f"【工作表 {lay.name}】这张没有表头，各列同「{lay.follows}」（{_legend(lay.col_at)}）"
        else:
            # 合同那一读认表说没有玻璃明细表（只有抬头的合同，`column_map._heads_only`）：只要抬头那几样
            head = f"【工作表 {lay.name}】这张没有玻璃明细表（只认抬头：供方、需方、日期、提货方式、项目名称、加工要求）"
        lines = [head]
        for r, row in enumerate(lay.grid[:min(_ROWS_PER_SHEET, budget)]):
            text = _row_text(row, _CELL_CHARS if piece_like(row, lay.col_at) else _NOTE_CHARS)
            if text:
                lines.append(f"{r + 1} | {text}")
        budget -= min(len(lay.grid), _ROWS_PER_SHEET)
        parts.append("\n".join(lines))
    return ROWS_PROMPT.format(name=name, body="\n\n".join(parts))


def shown_rows(layouts: list[Layout]) -> dict[str, int]:
    """每张表交给模型看了前几行（`rows_prompt` 同一个算法）：后面的行模型没看见，没认出是什么照实数。"""
    out, budget = {}, _ROWS_TOTAL
    for lay in layouts:
        n = max(0, min(len(lay.grid), _ROWS_PER_SHEET, budget))
        out[lay.name] = n
        budget -= min(len(lay.grid), _ROWS_PER_SHEET)
    return out


def _ref(raw, cells) -> tuple[str, bool] | None:
    """模型指的一格 → (那一格或那一截的原文, 是不是整格)。列号认不出、那一格是空的、说的那一截不在格子里：None。"""
    if isinstance(raw, dict):
        col, text = raw.get("cell"), raw.get("text")
    elif isinstance(raw, (str, int)):
        col, text = raw, None
    else:
        return None
    ci = col_index(col)
    got = _cell(cells, ci)
    if not got:
        return None
    if text is None or not str(text).strip():
        return got, True
    part = str(text).strip()
    return (part, False) if _compact(part) and _compact(part) in _compact(got) else None


def parse_items(answer, layouts: list[Layout]) -> dict[tuple[str, int], list[Item]]:
    """模型答的 → {(工作表名, 行 0 起): [Item]}。认不得的表名（只有一张时就是那一张）、行号越界、不认得的种类、
    少了要紧那一格的、指的格子核不上的，一律不要（进日志）。"""
    items = answer.get("items") if isinstance(answer, dict) else None
    out: dict[tuple[str, int], list[Item]] = {}
    if not isinstance(items, list):
        return out
    by_name = {lay.name: lay for lay in layouts}
    for raw in items:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip()
        if kind not in KINDS:
            continue
        name = str(raw.get("sheet") or "").strip()
        lay = by_name.get(name) or (layouts[0] if len(layouts) == 1 else None)
        if lay is None:
            continue
        try:
            r = int(raw.get("row")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= r < len(lay.grid):
            continue
        keys, must = KINDS[kind]
        item = Item(row=r, kind=kind)
        for key in keys:
            if raw.get(key) in (None, ""):
                continue
            got = _ref(raw.get(key), lay.grid[r])
            if got is None:
                print(f"[table_rows] 「{lay.name}」第 {r + 1} 行 {kind}.{key} 指的格子对不上：{raw.get(key)!r}",
                      file=sys.stderr, flush=True)
                continue
            item.refs[key] = got[0]
            if got[1]:
                item.whole.add(key)
        if must and must not in item.refs:
            continue
        out.setdefault((lay.name, r), []).append(item)
    return out


def doc_of(answer) -> str:
    """模型说这份是什么单据（`DOC_KINDS` 里的一种）；没说、说的不在里面交空串。"""
    got = str((answer.get("doc") if isinstance(answer, dict) else "") or "").strip()
    return got if got in DOC_KINDS else ""


def ask_items(name: str, layouts: list[Layout], ask) -> tuple[dict | None, str, str]:
    """问模型这几张表里哪几行是什么：({(表名, 行): [Item]}, "", 这份是什么单据) 或 (None, 没问成的原因, "")。`ask(提示词) -> dict` 没问成抛异常
    （`column_map.AskFailed` 说的是给人看的原因）。同一个问法、同一份提示词这个进程里只问一次（`column_map.ask_once`）。"""
    from bll.formats.column_map import ask_once

    if not layouts:
        return {}, "", ""
    try:
        answer = ask_once(ask, rows_prompt(name, layouts))
    except Exception as exc:  # noqa: BLE001 - 没问成：调用方只读宽高写成数的行
        print(f"[table_rows] {name} 认行没问成: {exc!r}", file=sys.stderr, flush=True)
        return None, str(exc) or "没问成模型", ""
    return parse_items(answer, layouts), "", doc_of(answer)


# ---------------------------------------------------------------- 照列、照行读

def _after_label(text: str) -> str:
    """整格交的「供方：XX公司」「产品名称：19mm超白」：冒号前面那几个字是标签，取后面的；冒号后面空着的（「需方：」）
    就是没写，交空（铁律 3）；没有冒号的照原样。"""
    parts = re.split(r"[：:]", text, maxsplit=1)
    return parts[1].strip() if len(parts) == 2 else text.strip()


def _val(item: Item, key: str) -> str:
    text = item.refs.get(key, "")
    return _after_label(text) if text and key in item.whole else text


def _num_of(item: Item, key: str) -> float | None:
    text = item.refs.get(key, "")
    return num_and_unit(text)[0] if text else None


def _merged_top(merged: list, ci: int | None) -> dict[int, int]:
    """这一列里被合并的格子 → 合并区左上角那一行（只看往下合并了几行的）。"""
    out: dict[int, int] = {}
    if ci is None:
        return out
    for rlo, rhi, clo, chi in merged or []:
        if clo <= ci < chi and rhi - rlo > 1:
            for r in range(rlo + 1, rhi):
                out[r] = rlo
    return out


def _side(row, cols: list[int], *, lenient: bool) -> float | None:
    """宽或高：几列里读得出数的取最大的。`lenient`：认「约1200」「1200mm」（只在模型说是没写全宽高的玻璃那一行）。"""
    vals = []
    for ci in cols:
        text = _cell(row, ci)
        if not text:
            continue
        got = mark_num(text)
        if got is None and lenient:
            n, unit = num_and_unit(text)
            got = n if unit in _SIZE_UNITS else None
        if got is not None and got > 0:
            vals.append(got)
    return max(vals) if vals else None


def _sides(row, col_at: dict, *, lenient: bool) -> tuple[float | None, float | None, str]:
    """(宽, 高, 同一格里两个数以外写着的字)：分开的几列照读；宽高写在同一格的（「1200×800」，`SIZE_KEYS`）补上没读出来的那一边。"""
    w = _side(row, side_cols(col_at, "width_mm"), lenient=lenient)
    h = _side(row, side_cols(col_at, "height_mm"), lenient=lenient)
    rest = ""
    for key, width_first in SIZE_KEYS.items():
        if key in col_at and (w is None or h is None):
            text = _cell(row, col_at[key])
            pair = size_pair(text)
            if pair is not None:
                pw, ph = pair if width_first else pair[::-1]
                w, h = (pw if w is None else w), (ph if h is None else h)
                rest = size_rest(text)
    return w, h, rest


def side_cols(col_at: dict, base: str) -> list[int]:
    out = [col_at[base]] if base in col_at else []
    out += [c for k, c in sorted(col_at.items(), key=lambda kv: kv[1]) if k.startswith(base + "+")]
    return out


def config_cols(col_at: dict) -> list[int]:
    """配置那几列，照认表那一问说的先后（`column_map._locate` 照说的先后记进 `col_at`；不按列号排：「厚度」写在「规格配置」
    右边，读起来却是「15mm超白玻璃」）。"""
    return [c for k, c in col_at.items() if k == "product_config" or k.startswith("product_config+")]


#: 光秃秃的数（配置那几列里单写着厚度的那一格：「15」）
_BARE_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _joined_config(parts: list[str]) -> tuple[str, bool]:
    """配置那几格照先后连起来 → (配置, 是不是连了两截以上)。前一截是光秃秃的数、后一截不是数打头的，数后面补「mm」
    （「15」「超白玻璃」→「15mm超白玻璃」，同 2026-12-07 报价 `grid_items` 那一条）；已经在前面那一截里的不重复。"""
    taken: list[str] = []
    for part in parts:
        if part and part not in "".join(taken):
            taken.append(part)
    if len(taken) > 1 and _BARE_NUM_RE.fullmatch(taken[0]) and not re.match(r"\s*\d", taken[1]):
        taken[0] += "mm"
    return "".join(taken), len(taken) > 1


#: 「标识」那一格像编号：字母或数字开头（委外单上见过「/261007-J013-C2F1」这种斜杠开头的，不当编号）
_MARK_ID_RE = re.compile(r"[0-9A-Za-z]")


def _shifted(row, col_at: dict) -> bool:
    """这一行的格子跟表头错了位（抄字时两格并成了一格：「BL-102 | 1200 × 1800 | 1」）：分开写的宽 / 高那一格里写着两个数，
    或者宽、高、数量、单价那几列这一行根本没有那么多格（行尾少几格备注不算）。"""
    sides = [*side_cols(col_at, "width_mm"), *side_cols(col_at, "height_mm")]
    if any(size_pair(_cell(row, c)) is not None for c in sides):
        return True
    need = sides + [col_at[k] for k in ("qty", "unit_price") if k in col_at]
    return bool(need) and max(need) >= len(row)


def _line(lay: Layout, r: int, row, config: str, merged_cfg: dict, *, lenient: bool):
    """一行 → 料单行。`lenient`（模型说是没写全宽高的玻璃那一行）：格子错了位的（`_shifted`）宽高数量单价一概不填、只留编号——
    照填就是把数量当高度（铁律 3，同 2026-11-04 核对框读抄出来的表那一条）。"""
    from schemas.order import MaterialLine

    col_at = lay.col_at
    shifted = lenient and _shifted(row, col_at)

    def num(role):
        return mark_num(_cell(row, col_at.get(role))) if role in col_at and not shifted else None

    mark = _cell(row, col_at.get("mark"))
    glass_no = mark if mark and _MARK_ID_RE.match(mark) else _cell(row, col_at.get("glass_no"))
    parts = []
    for ci in config_cols(col_at):
        got = _cell(row, ci)
        if not got and r in merged_cfg.get(ci, {}):
            got = _cell(lay.grid[merged_cfg[ci][r]], ci)
        parts.append(got)
    own, joined = _joined_config(parts)
    qty = num("qty")
    radius = None
    if "radius_mm" in col_at:
        n, unit = num_and_unit(_cell(row, col_at["radius_mm"]))
        radius = n if n is not None and n > 0 and unit in _SIZE_UNITS else None
    width, height, rest = (None, None, "") if shifted else _sides(row, col_at, lenient=lenient)
    if lay.meters:
        # 表头写的是米：宽高换成毫米（保留到 0.1 毫米；面积那几列不动，原来就是平方米）
        width = round(width * 1000, 1) if width is not None else None
        height = round(height * 1000, 1) if height is not None else None

    def raw(value, base) -> str:
        # 没写全宽高的那一片：宽 / 高没读成数、那一格却写着字的，原文记下（报价挑「1555+1955」里大的那个）
        if not lenient or shifted or value is not None:
            return ""
        return " ".join(t for t in (_cell(row, ci) for ci in side_cols(col_at, base)) if t)

    return MaterialLine(
        seq=r + 1, glass_no=glass_no, product_config=own or config, width_mm=width, height_mm=height,
        qty=int(qty) if qty is not None and float(qty).is_integer() and qty > 0 else None,
        piece_area_m2=num("piece_area_m2"), total_area_m2=num("total_area_m2"), unit_price=num("unit_price"),
        amount=num("amount"), drawing_no=_cell(row, col_at.get("drawing_no")),
        frame_drawing_no=_cell(row, col_at.get("frame_drawing_no")), remark=_cell(row, col_at.get("remark")),
        radius_mm=radius, config_joined=bool(own) and joined,
        width_text=raw(width, "width_mm"), height_text=raw(height, "height_mm"), size_rest=rest,
        source_cells=[str(c if c is not None else "") for c in row])


def _take_total(out: "SheetRead", item: Item, *, replace: bool) -> None:
    """合计那一行的片数、面积、金额：`replace` 时写着的那几样换掉先前的，不然只补还空着的。"""
    q = _num_of(item, "qty")
    if q is not None and float(q).is_integer() and (replace or out.total_qty is None):
        out.total_qty = int(q)
    for attr, key in (("total_area_m2", "area"), ("total_amount", "amount")):
        got = _num_of(item, key)
        if got is not None and (replace or getattr(out, attr) is None):
            setattr(out, attr, got)


def _agrees(ln, amount) -> bool | None:
    """这一行的面积 × 单价对不对得上 `amount`（`price_fill.amount_agrees`；面积那一列这时还没定是单片还是合计，两样都试）。
    没得比回 None。"""
    from bll.formats.price_fill import amount_agrees

    areas = [ln.total_area_m2, ln.piece_area_m2]
    if ln.piece_area_m2 is not None and ln.qty:
        areas.append(float(ln.piece_area_m2) * float(ln.qty))
    said = [amount_agrees(amount, a, ln.unit_price, ln.height_mm, ln.width_mm, ln.qty) for a in areas if a is not None]
    said = [x for x in said if x is not None]
    return any(said) if said else None


def piece_like(row, col_at: dict) -> bool:
    """宽、高那几格都写成纯数（数后面可以跟括号里的记号，`numfmt.mark_num`），或者宽高写在同一格的那一列写着「A×B」
    （一片玻璃的样子；是不是一片还看模型说没说它是别的）。"""
    if (any(mark_num(_cell(row, c)) is not None for c in side_cols(col_at, "width_mm"))
            and any(mark_num(_cell(row, c)) is not None for c in side_cols(col_at, "height_mm"))):
        return True
    return any(size_pair(_cell(row, col_at[k])) is not None for k in SIZE_KEYS if k in col_at)


def _fee(item: Item) -> Fee:
    q, qu = num_and_unit(item.refs.get("qty", "")) if "qty" in item.refs else (None, "")
    p, pu = num_and_unit(item.refs.get("unit_price", "")) if "unit_price" in item.refs else (None, "")
    a = _num_of(item, "amount")
    return Fee(name=item.refs.get("name", "").strip(), qty=q, unit=qu or pu, unit_price=p, amount=a)


def read_layout(lay: Layout, items: dict | None, *, shown: int | None = None, group: str = "") -> SheetRead:
    """照列、照行读一张表（见文件头「程序照做」）。`items` 是 `ask_items` 交的（None = 没问成：只读宽高写成数的行）；
    `shown`：交给模型看了前几行（后面的行没认出是什么的照实数）；`group`：开头就管着的配置（续表接上一张的 `last_group`）。"""
    out = SheetRead(name=lay.name, has_price_col="unit_price" in lay.col_at, meters=lay.meters)
    merged_cfg = {ci: _merged_top(lay.merged, ci) for ci in config_cols(lay.col_at)}
    group_start, done, ended = 0, False, False
    # 合计之后表头又写了一遍（表分几段、每段各有合计，组5 那份报价单）：后面那一段接着读，下一个合计换掉这一个；合计紧跟着
    # 合计、中间没有一片玻璃的（「合计」下面「共计」）也是后面那个算。中间隔着玻璃、表头没重写的不换（组2 程序出的合同
    # 第二份委外单排在第一个「总计」下面，这一读本来就不收那几片，合计也就不换成它们的）
    took_total, replace_total, piece_after = False, False, False
    limit = len(lay.grid) if shown is None else shown
    for r, row in enumerate(lay.grid):
        its = (items or {}).get((lay.name, r), [])
        kinds = {it.kind for it in its}
        for it in its:
            if it.kind in FIELD_KINDS or it.kind == "terms":
                if it.kind in ("requirements", "terms"):
                    # 整段照原文（合同存的就是那一大格，连「加工要求：」那几个字）；料单那一张照旧记进表尾备注。那一格只写着
                    # 「加工要求：」、后面空着的就是没写（铁律 3；海智和那几份）
                    if "cell" in it.whole and not _after_label(it.refs["cell"]):
                        continue
                    out.notes.append(it.refs["cell"])
                    out.fields.setdefault(it.kind, it.refs["cell"])
                else:
                    got = _val(it, "cell")
                    if "\n" in got.strip():
                        # 抬头字段只有一个值：指到一整格、标签后面却是好几行字的，那一格不是这一个值（组11 程序出的合同把
                        # 「项目名称：…」写在加工要求那一大格的第二行，2026-12-16 真跑有一遍指到了整格）。不用，空着问人
                        print(f"[table_rows] 「{lay.name}」第 {r + 1} 行 {it.kind} 指的整格有几行字，不用：{got[:80]!r}",
                              file=sys.stderr, flush=True)
                        continue
                    out.fields.setdefault(it.kind, got)
            elif it.kind == "note":
                out.notes.append(it.refs["cell"])
            elif it.kind == "deposit" and out.deposit is None:
                out.deposit = _num_of(it, "cell")
            elif it.kind == "balance" and out.balance_due is None:
                out.balance_due = _num_of(it, "cell")
            elif it.kind == "fee":
                out.fees.append(_fee(it))
        if r < lay.body_start:
            # 写在表头上面的分组行（「玻璃配置：…」在表头上面一行，组7 下料单截图、旗滨生产加工单）管下面的玻璃
            group = next((_val(it, "config") for it in reversed(its) if it.kind == "group"), group)
            continue
        for it in its:
            if it.kind == "group":
                group = _val(it, "config")
                group_start = len(out.lines)
            elif it.kind == "subtotal":
                price, amount = _num_of(it, "unit_price"), _num_of(it, "amount")
                part = out.lines[group_start:]
                if price is not None:
                    for ln in part:
                        if ln.unit_price is None:
                            ln.unit_price = price
                if amount is not None and len(part) == 1 and part[0].amount is None:
                    if _agrees(part[0], amount) is not False:
                        part[0].amount = amount
                    else:
                        # 这一组只一行、金额那一格就是它的——是程序推的，面积 × 单价对不上就不推（组2 程序出的合同那一张
                        # 小计行「小计 | 1175 | 15.7379 | | 900」，模型指的金额是附费那个 900）
                        print(f"[table_rows] 「{lay.name}」第 {r + 1} 行小计金额 {amount} 对不上那一行的面积 × 单价，不给它",
                              file=sys.stderr, flush=True)
                group_start = len(out.lines)
            elif it.kind == "total":
                _take_total(out, it, replace=not took_total or replace_total or not piece_after)
                took_total, replace_total, piece_after, done = True, False, False, True
            elif it.kind == "header" and done and not ended:
                done, replace_total = False, True
            elif it.kind == "end":
                done = ended = True
            elif it.kind == "tier" and not done:
                ln = _line(lay, r, row, group, {}, lenient=False)
                out.tiers.append((group, _val(it, "label"), ln.total_area_m2 if ln.total_area_m2 is not None
                                  else ln.piece_area_m2, ln.unit_price, ln.amount))
            elif it.kind == "cancelled":
                no = _line(lay, r, row, "", {}, lenient=True).glass_no
                out.cancelled.append((r, no))
            elif it.kind == "unsized":
                # 排在合计下面的不跟上面那组的配置（合计把那几组收了口，这一格空着就是没写）
                ln = _line(lay, r, row, "" if done else group, merged_cfg, lenient=True)
                out.unsized.append((ln, len(out.lines), done))
        if done and not kinds & _NOT_PIECE and piece_like(row, lay.col_at):
            piece_after = True
            if not ended:
                # 排在合计下面、宽高写全的玻璃（组2 程序出的合同，第二份委外单接在第一个「总计」下面）：同模型说的「排在
                # 合计下面」那种一样记着，只有核对框那一读收（HEAD 的 `piece_table` 也这么收）；模型不列它，是因为宽高写全了
                out.unsized.append((_line(lay, r, row, "", merged_cfg, lenient=False), len(out.lines), True))
        if kinds & _NOT_PIECE or done:
            continue
        if piece_like(row, lay.col_at):
            ln = _line(lay, r, row, group, merged_cfg, lenient=False)
            out.lines.append(ln)
            if group and ln.product_config and ln.product_config != group:
                # 这一行自己写着别的配置：分组行管到这里为止，下面那一格空着的不吃它（武清示范区 PDF 跨页切开的合并格，
                # 2026-12-16 第四笔 B2 真跑）。空着就是空着，PDF、抄出来的表由报价往下带、标「程序推」
                group = ""
        elif any(str(c or "").strip() for c in row):
            out.unknown += 1             # 没问模型、没交给模型看，或者模型没列（说它是一片玻璃）程序却读不出宽高的
    out.last_group = "" if done else group
    return out


# ---------------------------------------------------------------- 交给调用方的样子

def material_sheet(sr: SheetRead, *, with_unsized: bool = False, all_fees: bool = False):
    """一张表 → 料单的一张（`MaterialSheet`）。附加计费不进逐片、写进表尾备注（钱的那几格另放 `extras`，只在内存里）；
    `with_unsized`（只有核对框这么传）：没写全宽高的玻璃按它在表里的先后插回去。缺省读法（不是 `all_fees`）不收的附加计费
    算进去才对得上的合计金额，这一读也不带（委外单「总额 19392.07」= 玻璃 18492.07 + 附费 900，同 2026-11-24 起缺省读法
    不读那一格）：不然拿它对账的地方差的正好是没收的那几行。"""
    from bll.numfmt import fmt_num
    from schemas.order import ContractExtraRow, MaterialSheet

    ms = MaterialSheet(sheet_name=sr.name, project_name=sr.fields.get("project_name", ""))
    pending = list(sr.unsized) if with_unsized else []
    k = 0
    for i, ln in enumerate(sr.lines):
        while k < len(pending) and pending[k][1] <= i:
            ms.lines.append(pending[k][0])
            k += 1
        ms.lines.append(ln)
    ms.lines.extend(p[0] for p in pending[k:])
    ms.total_qty, ms.total_area_m2 = sr.total_qty, sr.total_area_m2
    ms.notes = list(sr.notes)
    fees = [f for f in sr.fees if all_fees or f.bucket == "priced"]
    for f in (f for f in fees if f.bucket == "priced"):
        qty = "未提供" if f.qty is None else f"{fmt_num(f.qty)}{f.unit}"
        price = "未提供" if f.unit_price is None else f"{fmt_num(f.unit_price)}元/{f.unit or '单位未提供'}"
        ms.notes.append(f"附加计费：{f.name}（{qty}，{price}）")
    ms.extras = [ContractExtraRow(name=f.name, qty=f.qty, unit=f.unit, unit_price=f.unit_price, amount=f.amount)
                 for f in fees]
    ms.total_amount, ms.deposit, ms.balance_due = sr.total_amount, sr.deposit, sr.balance_due
    if not all_fees and _needs_left_out_fees(sr, fees):
        ms.total_amount = None
    return ms


def _needs_left_out_fees(sr: SheetRead, kept: list) -> bool:
    """合计金额只有加上没收的附加计费才对得上：逐行金额都读得出时照算术判，判不了当不是。"""
    amounts = [ln.amount for ln in sr.lines]
    left = [f.amount for f in sr.fees if f not in kept and f.amount is not None]
    if sr.total_amount is None or not left or not amounts or any(a is None for a in amounts):
        return False
    tol = max(0.02, 0.005 * len(amounts))
    carried = sum(float(a) for a in amounts) + sum(float(f.amount) for f in kept if f.amount is not None)
    whole = carried + sum(float(a) for a in left)
    total = float(sr.total_amount)
    return abs(carried - total) > tol and abs(whole - total) <= tol


def unsized_ids(sr: SheetRead, ms) -> dict[int, bool]:
    """`material_sheet(with_unsized=True)` 收进来的那几行：id(料单行) → 是不是排在合计下面（公式提醒、合计对账不算它们）。"""
    taken = {id(p[0]): p[2] for p in sr.unsized}
    return {id(ln): taken[id(ln)] for ln in ms.lines if id(ln) in taken}


def piece_table(sr: SheetRead, *, all_fees: bool = False):
    """一张表 → `piece_table.PieceTable`（合同、合同读法、比对工具要的样子；面积是这一行的合计）。"""
    from bll.parsers.extra_rows import ExtraRow
    from bll.parsers.piece_table import PieceRow, PieceTable

    def row_of(ln) -> PieceRow:
        # 逐片表的面积是这一行的合计；表上那一列是单片的、只有一片时就是它（两片以上不乘：原件没写的数不替它算）
        area = ln.total_area_m2
        if area is None and ln.piece_area_m2 is not None and ln.qty == 1:
            area = ln.piece_area_m2
        return PieceRow(product_config=ln.product_config, glass_no=ln.glass_no, seq=None, width_mm=ln.width_mm,
                        height_mm=ln.height_mm, qty=ln.qty, total_area_m2=area, unit_price=ln.unit_price,
                        amount=ln.amount, remark=ln.remark, radius_mm=ln.radius_mm)

    def extra(f: Fee) -> ExtraRow:
        return ExtraRow(name=f.name, qty=f.qty, unit=f.unit, unit_price=f.unit_price, amount=f.amount)

    table = PieceTable(rows=[row_of(ln) for ln in sr.lines], total_qty=sr.total_qty, total_area_m2=sr.total_area_m2,
                       total_amount=sr.total_amount, deposit=sr.deposit, balance_due=sr.balance_due,
                       notes=list(sr.notes))
    table.cols = {"unit_price": 0} if sr.has_price_col else {}
    table.extras = [extra(f) for f in sr.fees if f.bucket == "priced"]
    if all_fees:
        table.more_extras = [extra(f) for f in sr.fees if f.bucket == "more"]
        table.unpriced_extras = [extra(f) for f in sr.fees if f.bucket == "unpriced"]
    table.unsized = [row_of(p[0]) for p in sr.unsized]
    table.unsized_at = [(p[1], p[2]) for p in sr.unsized]
    return table


__all__ = ["KINDS", "FIELD_KINDS", "DOC_KINDS", "ROWS_PROMPT", "Layout", "Item", "Fee", "SheetRead", "col_letter",
           "col_index", "rows_prompt", "shown_rows", "parse_items", "doc_of", "ask_items", "read_layout", "material_sheet",
           "unsized_ids", "piece_table", "piece_like", "side_cols"]
