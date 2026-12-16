"""报价读表：读出来的料单 → 报价条目，Excel、PDF / Word / 抄出来的表、核对框那一套同一个口径（2026-12-07 起；
2026-12-16 第四笔 B2 改成只认 `column_map` 读出来的）。

由来
----
2026-12-07 用户：「有人反映报价功能里面有大量条目读不出来的情况」。当时报价自己写了一套按表头认列的读法（一张词表 `HEADS`：
「材料编号 / 规格型号 / 宽（W）」「玻璃编码 / 规格配置 + 厚度」「种类 + 厚度」「产品名称：」写在表头上面……），料单解析器、
核对框读不出的再按它认一遍。2026-12-15 起 Excel 的「哪一列、哪一行是什么」交给模型（`bll/formats/column_map`），12-16 第四笔 B
把 PDF、Word、抄出来的表也接过去（`column_map.read_grids`），报价这套词表就成了第二份判据（铁律 14 第 2 条），B2 换掉：
- **表格**（CSV、网页表格之外的：Word / PDF 上划出来的表、扫描件抄出来的「|」表）交 `column_map.read_grids`（`items_from_grids`）；
  Excel、CSV、网页表格走 `inputs.items_from_sheet`（`column_map.read_material`）；核对框那一套（`box_items`）读出的料单同样经这里。
- 原先按词认的几样，现在由认表 / 认行那两问说：配置分在几列写的（「厚度 | 规格配置」「种类 | 厚度」）模型说哪几列、照什么先后连，
  程序照连（`table_rows._joined_config`，数后面补「mm」）；「产品名称：」写在表头上面、表体里的分组行，合计、小计、落款，
  都是认行那一问说的；价目表那种「尺寸」写着「4米以内」的不是逐片明细，认表那一问不交它。

口径（`items_from_material`，2026-12-07 拍板「别退回去的」②，照留）
-----------------------------------------------------------------
- 每一格照抄读出来的料单行，出处是调用方给的（「原件」「扫描件」「图片」）。
- **拼出来的配置**（几列连起来的，`MaterialLine.config_joined`）、**宽写成「1555+1955」挑大的当宽**（梯形、异形的外接矩形；
  原文留在备注里，`MaterialLine.width_text`）、**合并格往下带的配置**（PDF、抄出来的表只有每组第一行有字，`carry`）
  标「程序推」，要人勾（`service.NEEDS_LOOK`）。
- 宽高没写全的那几片照样列上（缺的格空着），说一句是哪几行。
- 表上写着的单价、金额**不用**（价照价目表 / 成本模型算）；没写片数、只写了这一行面积的按面积报（`total_area_m2`）。
- 宽高写在同一格、两个数后面还写着字的（「3890×3270 R≥4000」）那截写进备注（`MaterialLine.size_rest`），加工图号也写进备注
  （「加工图 XX」）；备注、编号、配置里写着的孔、门夹、贴膜、弯弧半径照 `inputs.fill_processes` 认。

纯 bll、零 Qt；问模型只经 `column_map`（会打网，调用方都在后台：报价 job、按订单文件夹报价）。不写库、不写文件。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from bll.numfmt import SIZE_PAIR_RE
from bll.quote_core.model import QuoteItem, Source
from bll.quote_core.num import D

FROM_TEXT = "原件"
GUESSED = "程序推"

#: 「1555+1955」：一格里用加号连着的几个尺寸
_PLUS_RE = re.compile(r"^\s*\d+(?:\.\d+)?(?:\s*[+＋]\s*\d+(?:\.\d+)?)+\s*$")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _plus_max(text: str) -> Decimal | None:
    """「1555+1955」里大的那个；不是这种写法回 None。"""
    if not text or not _PLUS_RE.match(text):
        return None
    nums = [x for x in (D(n) for n in _NUM_RE.findall(text)) if x is not None]
    return max(nums) if nums else None


def _rows_text(rows: list, cap: int = 8) -> str:
    """「第 3、5 行」/「第 3、5、…、20 等 12 行」。"""
    shown = "、".join(str(r) for r in rows[:cap])
    return f"第 {shown} 等 {len(rows)} 行" if len(rows) > cap else f"第 {shown} 行"


def items_from_material(ml, *, name: str, key_prefix: str = "S", source_kind: str = "sheet",
                        status: str = FROM_TEXT, prefer_given_area: bool = False, carry: bool = False,
                        start: int = 0) -> tuple[list[QuoteItem], list[str]]:
    """读出来的料单（`MaterialList`）→ (条目, 要人看的那几句)。口径见文件头。
    `prefer_given_area`：area_first 口径（老算法）原件写了单片面积就用原件的；`carry`：配置那一格空着、上一行写着的往下带、
    标「程序推」（打成 PDF、抄出来的表合并格只有第一行有字；Excel 的合并区 `column_map` 已经照合并区读了，不带）；
    `start`：键从第几号往后接（一个框里几份料单）。"""
    from bll.quote.inputs import fill_processes, process_text

    items: list[QuoteItem] = []
    problems: list[str] = []
    for sheet in (ml.sheets if ml is not None else []):
        last_cfg = ""
        no_size: list[int] = []
        for ln in sheet.lines:
            n = start + len(items) + 1
            where = (f"「{name}」{sheet.sheet_name} 第 {ln.seq} 行" if ln.seq and sheet.sheet_name
                     else f"「{name}」第 {n} 行")
            st: dict[str, str] = {}
            notes: list[str] = []
            w, h = D(ln.width_mm), D(ln.height_mm)
            for side, text in (("宽", ln.width_text), ("高", ln.height_text)):
                got = _plus_max(text)
                if got is None:
                    continue
                if side == "宽" and w is None:
                    w, st["width"] = got, GUESSED
                elif side == "高" and h is None:
                    h, st["height"] = got, GUESSED
                notes.append(f"{side} {text}")
            cfg = str(ln.product_config or "").strip()
            carried = carry and not cfg and bool(last_cfg) and (w is not None or h is not None)
            if cfg:
                last_cfg = cfg
            config = cfg or (last_cfg if carried else "")
            qty = ln.qty if isinstance(ln.qty, int) and ln.qty > 0 else None
            piece, total = D(ln.piece_area_m2), D(ln.total_area_m2)
            use_total = qty is None and total is not None and total > 0
            use_given = (not use_total and piece is not None and piece > 0
                         and (prefer_given_area or w is None or h is None))
            for field_name, present in (("glass_no", bool(str(ln.glass_no or "").strip())), ("config", bool(config)),
                                        ("width", w is not None), ("height", h is not None), ("qty", qty is not None),
                                        ("area", use_total or use_given)):
                if present:
                    st.setdefault(field_name, status)
            if config and (carried or ln.config_joined):
                st["config"] = GUESSED
            remark = [*notes, str(ln.size_rest or "").strip(), str(ln.remark or "").strip()]
            if str(ln.drawing_no or "").strip():
                remark.append(f"加工图 {str(ln.drawing_no).strip()}")
            item = QuoteItem(
                key=f"{key_prefix}{n}", glass_no=str(ln.glass_no or "").strip(), config=config, width_mm=w,
                height_mm=h, qty=qty, piece_area_m2=piece if use_given else None,
                total_area_m2=total if use_total else None, remark="；".join(x for x in remark if x),
                source=Source(source_kind, f"{name}#{key_prefix}{n}", where), status=st)
            items.append(fill_processes(item, process_text(item)))
            if w is None or h is None:
                no_size.append(ln.seq or n)
        if no_size:
            problems.append(f"「{name}」{sheet.sheet_name + ' ' if sheet.sheet_name else ''}{_rows_text(no_size)}没读出尺寸")
    return items, problems


def items_from_grids(grids, *, name: str, key_prefix: str = "G", source_kind: str = "sheet",
                     status: str = FROM_TEXT) -> tuple[list[QuoteItem], list[str]]:
    """几张表（[(表名, 格子)] 或 `table_read.read_grids` 那种四元组：Word / PDF 上划出来的表、抄出来的表）→ (条目, 要人看的那几句)。
    交 `column_map.read_grids` 认表、认行（没写全宽高的也收），读出来的照 `items_from_material` 换成条目；合并格往下带。
    一张都没认成逐片的回 ([], [没问成模型的原因]) 或 ([], [])。"""
    from bll.check.box_content import _unique, usable_grids  # noqa: PLC2701 - 表名各不相同、空行不要，同核对框
    from bll.formats import column_map

    named = _unique(usable_grids([(t[0], t[1]) if isinstance(t, (tuple, list)) and len(t) >= 2 else ("", t)
                                  for t in grids or []]))
    if not named:
        return [], []
    got = column_map.read_grids(name, named, with_unsized=True)
    if got.ml is None:
        return [], ([f"「{name}」：{got.told.rstrip('。')}。"] if got.told else [])
    items, problems = items_from_material(got.ml, name=name, key_prefix=key_prefix, source_kind=source_kind,
                                          status=status, carry=True)
    if not items:
        return [], []
    said = [f"「{name}」：{w}" for w in got.ml.warnings or []]
    if got.problem:
        said.append(f"「{name}」：{got.problem.rstrip('。')}。")
    return items, said + problems


# ---------------------------------------------------------------- 合同读法还借着用的按表头认列（第四笔 B3 换掉时整段删）
# `bll/rules/contract_diff._pieces_from_any_table`（认不出版式的合同，2026-12-12）借这一段按词认表头；报价自己 12-16 起不用了。

#: 表头那一格（去掉括号单位、「/」后面、末尾字母之后）→ 哪一列。只写「规格」的看值，见 `_size_like`
HEADS: dict[str, frozenset] = {
    "no": frozenset({"编号", "玻璃编号", "材料编号", "玻璃编码", "编码", "标签", "标识", "位置", "楼层编号", "分格号",
                     "分格编号", "板块编号", "板块号", "代号", "安装位置", "部位编号", "玻璃代号"}),
    "config": frozenset({"产品名称", "玻璃配置", "产品配置", "配置", "品名", "规格型号", "规格配置", "玻璃规格", "玻璃名称",
                         "名称", "产品", "玻璃种类", "玻璃类型", "型号", "产品型号", "产品描述", "玻璃品种", "品种",
                         "配置名称", "玻璃结构", "结构"}),
    "kind": frozenset({"种类", "工艺", "加工方式", "类别"}),
    "thick": frozenset({"厚度", "玻璃厚度", "厚"}),
    "width": frozenset({"宽", "宽度", "成品宽度", "成品宽", "玻璃宽", "玻璃宽度", "规格宽", "下料宽", "净宽",
                        "弧长", "外弧长"}),       # 弯玻璃的宽 = 外面那一面的弧长（同读图那一层）
    "height": frozenset({"高", "高度", "成品高度", "成品高", "玻璃高", "玻璃高度", "规格高", "下料高", "净高",
                         "长", "长度", "玻璃长", "成品长度"}),
    "size": frozenset({"尺寸", "规格尺寸", "产品规格", "成品尺寸", "玻璃尺寸", "宽*高", "宽×高", "宽x高", "尺寸规格",
                       "高*宽", "高×宽", "高x宽", "规格(宽*高)"}),
    "qty": frozenset({"数量", "片数", "块数", "件数", "樘数", "块", "片", "数"}),
    "area": frozenset({"面积", "平方米", "平方", "总面积", "面积合计", "平方数"}),
    "remark": frozenset({"备注", "加工要求", "技术要求", "说明", "注意", "工艺要求", "加工说明", "要求"}),
    "drawing": frozenset({"加工图", "图号", "加工图号", "图纸编号", "图纸号", "加工图编号"}),
}
#: 只写这几个字的那一列：看值是不是「A×B」再定是尺寸还是配置
_AMBIGUOUS = frozenset({"规格"})
#: 单独一个字母的表头（「W」「H」）
_LETTER_HEADS = {"W": "width", "H": "height", "L": "height"}

#: 表头上面 / 表体里的分组行：「产品名称：15mm超白钢化」
_GROUP_RE = re.compile(r"^\s*(产品名称|玻璃配置|产品配置|配置|品名|产品)\s*[：:]\s*(.*)$")
_TOTAL_RE = re.compile(r"合\s*计|小\s*计|总\s*计")
_BRACKET_RE = re.compile(r"[（(\[【][^）)\]】]*[）)\]】]")
_TAIL_UNIT_RE = re.compile(r"(?:mm|MM|毫米|㎡|m2|M2|元|个)$")
_HAN_RE = re.compile(r"[一-鿿]")
#: 一格里第一个「A×B」（`numfmt.SIZE_PAIR_RE`，表格读法那一边同一个；不要求后面没东西：「1169*4044 R≥4000」）
_PAIR_RE = SIZE_PAIR_RE
#: 表头最多往下找几行
HEADER_SCAN = 40
#: 分组行冒号后面空着时，紧跟着那一格最多多长才当配置
_GROUP_VALUE_MAX = 80
#: 像编号：字母打头带数字（GL-01 / C1 / BL-503 / N-BL-06）、「1#-01」，或纯数字的序号以外带短横的（1-2）
_CODE_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9]*(?:[-_#.][A-Za-z0-9#]+)*|\d+#(?:-?[A-Za-z0-9]+)*|\d+(?:-\d+)+)$")
#: 一行不像数据的就跳过；连着这么多行都不像，表就算完了
_STOP_AFTER_BLANK = 30


def head_word(cell) -> str:
    """表头一格去掉括号里的单位、「/」后面那截、末尾的单位与字母（有汉字时），再去空白与冒号。"""
    s = str(cell or "")
    s = _BRACKET_RE.sub("", s)
    s = re.sub(r"\s+", "", s)
    s = s.split("/")[0]
    s = _TAIL_UNIT_RE.sub("", s)
    if _HAN_RE.search(s):
        s = re.sub(r"[A-Za-z]+$", "", s)
    return s.strip("：:")


def role_of(cell) -> str:
    """表头一格是哪一列（`HEADS` 的键、`width` / `height`、`ambiguous`，认不出回空串）。合同读法认价钱那几列时也用它挑掉数量列。"""
    w = head_word(cell)
    if not w:
        return ""
    if w in _LETTER_HEADS:
        return _LETTER_HEADS[w]
    if w in _AMBIGUOUS:
        return "ambiguous"
    for role, words in HEADS.items():
        if w in words:
            return role
    if w.startswith(("数量", "片数", "块数", "件数")):
        return "qty"
    if w.startswith(("面积", "平方")):
        return "area"
    # 词表里没有的长写法（「产品结构配置」「产品尺寸范围」「玻璃编号（楼层）」）：按里面那个词认；图号那一类先认
    if any(x in w for x in ("图号", "加工图", "图纸")):
        return "drawing"
    if "配置" in w or "结构" in w:
        return "config"
    if "尺寸" in w:
        return "size"
    if w.endswith("编号") or w.endswith("编码"):
        return "no"
    return ""


def _map_row(row: list[str]) -> dict[str, int]:
    """一行里每个角色第一次出现在第几列（「长」「高」都有时「高」是高、「长」不要）。"""
    cols: dict[str, int] = {}
    for c, cell in enumerate(row):
        role = role_of(cell)
        if not role:
            continue
        if role == "height" and head_word(cell) in ("长", "长度", "玻璃长", "成品长度"):
            cols.setdefault("_long", c)
            continue
        if role == "remark" and "remark" in cols:
            n = 2
            while f"remark_{n}" in cols:
                n += 1
            cols[f"remark_{n}"] = c              # 几列说明（「技术要求」「备注」「注意」）都收
            continue
        cols.setdefault(role, c)
    if "height" not in cols and "_long" in cols:
        cols["height"] = cols["_long"]
    cols.pop("_long", None)
    return cols


def _size_like(rows: list[list[str]], col: int, start: int) -> bool:
    vals = [str(r[col]).strip() for r in rows[start:start + 60] if col < len(r) and str(r[col]).strip()]
    if not vals:
        return False
    return sum(1 for v in vals if _PAIR_RE.search(v)) * 2 >= len(vals)


def _valid(cols: dict[str, int]) -> bool:
    has_size = "size" in cols or {"width", "height"} <= set(cols)
    return has_size and bool({"no", "config", "qty", "area"} & set(cols))


def find_header(rows: list[list[str]]) -> tuple[int, int, dict[str, int]] | None:
    """(表头第一行, 表头占几行, 列位)。认不出回 None。

    两行表头（上一行「编号 | 规格 | 数量」、下一行「高度 | 宽度」）只在下一行补上宽、高（或尺寸）时才并；
    认成「尺寸」的那一列要有一半以上的值写成「A×B」（价目表上「尺寸」那一列写的是「4米以内」）。"""
    for r in range(min(len(rows), HEADER_SCAN)):
        cols = _map_row(rows[r])
        span = 1
        sized = {"width", "height"} <= set(cols) or "size" in cols
        # 只有一格字的那一行不是两行表头的上一行：Word 里表格上面那句「一、产品配置、规格、数量、价款」摆成格子是一行一格，
        # 原先并进了表头，「产品配置」那一格压在「序号」那一列上，读出来的配置是 1、2、3（2026-12-12 Word 大合同）
        if (not sized and r + 1 < len(rows) and {"no", "config", "qty", "area"} & set(cols)
                and sum(1 for c in rows[r] if c) >= 2):
            below = _map_row(rows[r + 1])
            if {"width", "height"} <= set(below) or "size" in below:
                # 上一行的「规格」是管下面高、宽的大标题，不占列（不然下一行同一列的「高度」进不来）
                merged = {k: v for k, v in cols.items() if k != "ambiguous"}
                for role, c in below.items():
                    if role not in merged and c not in merged.values():
                        merged[role] = c
                cols, span = merged, 2
        if "ambiguous" in cols:
            c = cols.pop("ambiguous")
            if {"width", "height"} <= set(cols):
                pass                              # 两行表头上一行的「规格」管下面的高、宽，自己不是一列
            elif _size_like(rows, c, r + span):
                cols.setdefault("size", c)
            else:
                cols.setdefault("config", c)
        if "size" in cols and not _size_like(rows, cols["size"], r + span):
            cols.pop("size")
        if _valid(cols):
            return r, span, cols
        joined = _joined_header(rows, r)
        if joined is not None:
            return joined
    return None


#: 表头最多几行拼成一行认
_JOIN_MAX = 3


def _joined_header(rows: list[list[str]], r: int) -> tuple[int, int, dict[str, int]] | None:
    """表头被拆成几行（2026-12-12：PDF 照原样摆成格子，合并的表头格按字的上下拆开——「产品尺寸」/「序号 | 产品结构配置 | 总价」/
    「范围(mm)」三行）：从这一行起两到三行，**每一行都至少两格有字**（表上面的一句话不算），按列把字接起来再认一遍。
    上面那两条（一行、上一行「规格」管下面高宽）都认不出时才试。"""
    for span in range(2, _JOIN_MAX + 1):
        window = rows[r:r + span]
        if len(window) < span or any(sum(1 for c in row if c) < 2 for row in window):
            return None
        width = max(len(row) for row in window)
        line = [" ".join(row[c] for row in window if c < len(row) and row[c]) for c in range(width)]
        cols = _map_row(line)
        if "ambiguous" in cols:
            c = cols.pop("ambiguous")
            cols.setdefault("size" if _size_like(rows, c, r + span) else "config", c)
        if "size" in cols and not _size_like(rows, cols["size"], r + span):
            cols.pop("size")
        if _valid(cols):
            return r, span, cols
    return None


def _cell(row: list[str], cols: dict[str, int], role: str) -> str:
    c = cols.get(role)
    return str(row[c]).strip() if c is not None and c < len(row) and row[c] is not None else ""


def _num(text: str) -> Decimal | None:
    s = str(text or "").strip().replace("，", "").replace(",", "")
    got = D(s)
    if got is not None:
        return got
    m = _NUM_RE.search(s)
    return D(m.group(0)) if m else None


def _int(text: str) -> int | None:
    s = str(text or "").strip()
    if not s:
        return None
    m = _NUM_RE.match(s.replace(",", ""))
    if not m:
        return None
    try:
        v = float(m.group(0))
    except ValueError:
        return None
    return int(v) if v == int(v) and v > 0 else None


def _group_value(row: list[str]) -> str | None:
    """这一行是不是「产品名称：…」分组行：是就回配置（冒号后面那截，或同一行紧跟着的那一格），不是回 None。"""
    cells = [str(c or "").strip() for c in row]
    for i, cell in enumerate(cells):
        if not cell:
            continue
        m = _GROUP_RE.match(cell)
        if not m:
            return None
        value = m.group(2).strip()
        if not value:
            # 冒号后面空着：取同一行紧跟着的那一格，但那一格自己是一段带冒号 / 折行的话（合同上「加工要求：…」那一整栏）不算
            nxt = next((x for x in cells[i + 1:] if x), "")
            value = nxt if nxt and len(nxt) <= _GROUP_VALUE_MAX and not re.search(r"[：:\n]", nxt) else ""
        return value
    return None


def _label_config(rows: list[list[str]], top: int) -> str:
    """表头上面那几行里写着的「产品名称：…」（旗滨生产加工单）。没有回空串。"""
    for row in rows[:top]:
        got = _group_value(row)
        if got:
            return got
    return ""


def _total_row(row: list[str]) -> bool:
    lead = [str(c).strip() for c in row if str(c or "").strip()][:3]
    return any(_TOTAL_RE.search(c) for c in lead)


def _size_from(row: list[str], cols: dict[str, int], hdr: list[str]) -> tuple[Decimal | None, Decimal | None, str, bool]:
    """(宽, 高, 留进备注的原文, 宽是不是从「a+b」里挑的)。"""
    note = ""
    guessed = False
    if "size" in cols:
        text = _cell(row, cols, "size")
        m = _PAIR_RE.search(text.translate(str.maketrans("＊×", "**")))
        if m:
            a, b = D(m.group(1)), D(m.group(2))
            head = str(hdr[cols["size"]] if cols["size"] < len(hdr) else "")
            if re.search(r"高\s*[*×xX＊]\s*宽", head):
                a, b = b, a
            rest = (text[:m.start()] + " " + text[m.end():]).strip()
            return a, b, rest, False
        if "width" not in cols:
            return None, None, text, False
    wtext, htext = _cell(row, cols, "width"), _cell(row, cols, "height")
    w = _num(wtext) if wtext else None
    h = _num(htext) if htext else None
    for side, text in (("宽", wtext), ("高", htext)):
        if text and _PLUS_RE.match(text):
            nums = [D(x) for x in _NUM_RE.findall(text)]
            nums = [x for x in nums if x is not None]
            if nums:
                if side == "宽":
                    w = max(nums)
                else:
                    h = max(nums)
                note = (note + " " if note else "") + f"{side} {text}"
                guessed = True
    return w, h, note, guessed


def _config_of(row: list[str], cols: dict[str, int], group: str) -> tuple[str, bool]:
    """(配置, 是不是程序拼出来的)。"""
    base = _cell(row, cols, "config") or group
    thick = _cell(row, cols, "thick")
    kind = _cell(row, cols, "kind")
    composed = False
    if thick:
        if re.fullmatch(r"\d+(?:\.\d+)?", thick):
            if not re.match(r"\s*\d", base or ""):
                base = f"{thick}mm{base}" if base else f"{thick}mm"
                composed = True
        elif thick not in (base or ""):
            base = f"{thick}{base}" if base else thick
            composed = True
    if kind and kind not in (base or ""):
        base = f"{base}{kind}" if base else kind
        composed = True
    return (base or "").strip(), composed


@dataclass
class GridRow:
    """按表头认出来的一行（`read_table`）。宽高照本文件的口径摆（合在一格的前宽后高，表头写「高×宽」的反过来）。"""

    at: int                       # 第几行（从 0 数）
    cells: list[str]              # 这一行的格子（去过首尾空白）
    no: str
    config: str
    composed: bool                # 配置是程序拼出来的 / 从上一行往下带的
    width: Decimal | None
    height: Decimal | None
    size_note: str                # 留进备注的那截原文（「1555+1955」，合在一格时尺寸后面那截）
    w_guessed: bool               # 宽或高是从「a+b」里挑的
    from_size_cell: bool          # 宽高取自合在一格的那一列（「1600*9000」），不是分开的两列
    qty: int | None
    area: Decimal | None
    remarks: list[str] = field(default_factory=list)
    drawing: str = ""


@dataclass
class GridTable:
    """`read_table` 的结果：表头在第几行、占几行、各列在哪、表头那一行的字、读出来的行。"""

    top: int
    span: int
    cols: dict
    header: list[str]
    rows: list[GridRow] = field(default_factory=list)


def read_table(grid: list[list]) -> GridTable | None:
    """一张表（格子）按表头认列、一行一行读出来。认不出表头回 None。

    只剩合同读法（`bll/rules/contract_diff` 认不出版式时的那一道，2026-12-12）在用；报价 12-16 起经 `column_map`。"""
    rows = [["" if c is None else str(c).strip() for c in row] for row in grid or []]
    head = find_header(rows)
    if head is None:
        return None
    top, span, cols = head
    hdr = rows[top]
    table = GridTable(top=top, span=span, cols=cols, header=hdr)
    group = _label_config(rows, top)
    blank_run = 0
    last_cfg = ""
    for at in range(top + span, len(rows)):
        row = rows[at]
        if not any(row):
            blank_run += 1
            if blank_run > _STOP_AFTER_BLANK and table.rows:
                break
            continue
        blank_run = 0
        g = _group_value(row)
        if g is not None:
            group = g or group
            last_cfg = ""
            continue
        if _total_row(row):
            continue
        w, h, size_note, w_guessed = _size_from(row, cols, hdr)
        no = _cell(row, cols, "no")
        own_cfg = _cell(row, cols, "config")
        # 配置那一格空着而上面一行写着：多半是合并格（打成 PDF、抄出来的表只有每组第一行有字），往下带、标「程序推」
        carry = "config" in cols and not own_cfg and bool(last_cfg) and (w is not None or h is not None)
        config, composed = _config_of(row, cols, last_cfg if carry else group)
        composed = composed or carry
        if own_cfg:
            last_cfg = own_cfg
        qty = _int(_cell(row, cols, "qty"))
        if (w is None or h is None) and qty is None and not _CODE_RE.match(no.replace(" ", "")):
            continue                     # 宽高不全、没写片数、编号也不像编号的：抬头、落款（「批准人：」「付款方式」）、价档那一行
        area = _num(_cell(row, cols, "area")) if "area" in cols else None
        remarks = [_cell(row, cols, k) for k in sorted(cols) if k.startswith("remark")]
        from_cell = "size" in cols and bool(_PAIR_RE.search(_cell(row, cols, "size").translate(str.maketrans("＊×", "**"))))
        table.rows.append(GridRow(at=at, cells=row, no=no, config=config, composed=composed, width=w, height=h,
                                  size_note=size_note, w_guessed=w_guessed, from_size_cell=from_cell, qty=qty,
                                  area=area, remarks=[x for x in remarks if x], drawing=_cell(row, cols, "drawing")))
    return table


def with_headers(grids):
    """几张表 → [(表名, 格子)]，自己认不出表头、列数又和上一张认得出的表一样的那一张，前面接上上一张的表头
    （扫描件第 2 页起不再印表头，信义外协单 7 页就这样，2026-12-08 真跑；照列读那条路由 `column_map` 接续表）。
    「一样」比表头几格或上一张最宽一行几格（明细行末尾常多一格）。"""
    out: list[tuple[str, list]] = []
    last_head: list[list[str]] = []
    widths: set[int] = set()
    for t in grids or []:
        sheet, grid = (t[0], t[1]) if isinstance(t, (tuple, list)) and len(t) >= 2 else ("", t)
        rows = [["" if c is None else str(c).strip() for c in row] for row in grid or []]
        widest = max((len(r) for r in rows), default=0)
        head = find_header(rows)
        if head is not None:
            top, span, _cols = head
            last_head = rows[top:top + span]
            widths = {max(len(r) for r in last_head), widest}
        elif last_head and rows and widest in widths:
            grid = last_head + rows
        out.append((str(sheet or ""), grid))
    return out
