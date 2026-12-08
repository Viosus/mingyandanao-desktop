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

from bll.formats.glass_no_marks import marks_from_text as gnm_marks
from bll.formats.glass_no_marks import tidy as gnm_tidy
from bll.numfmt import fmt_num
from bll.quote_core.layers import is_spacer_segment

#: 这一段是不是中空层（「16A」「12Ar」「9mm铝条氩气」「12mm暖边」「9mm中空」）：判据只在 `quote_core.layers.is_spacer_segment`
#: （2026-12-07，原先这里两份正则各认一半，「9mm铝条氩气」在数几片几腔、算膜面时被当成一片玻璃）
_is_spacer = is_spacer_segment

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

def _read_material(p: Path, facts: SheetFacts, ask=None):
    """程序读这一份料单；读出来的逐片**先过自检**（`material_problem`）才接管。

    2026-12-03 比对组组12：表头只有一行、宽高写在表头那一行，读法只认两行表头——宽高一列都没认出、第一行明细被跳过，
    程序照样「读出了 3 行」接管了逐片，模型那一遍被告知逐片留空，转出来的合同宽高全空。图纸组卢旺达那份（表头只写
    「宽」「高」「片数」）同病：54 行宽高数量全空照样接管。用户拍板两层：**接管之前先自检**——宽 / 高 / 数量缺了、
    读出的面积（没有面积合计时片数）对不上表上的合计，就不接管；**认不出的表头交给模型对列**（`ask` 给了才做）：
    模型只说哪一列是什么，程序照它读、再过同一道自检（`_read_by_columns`）。两样都不成就交回 None——逐片照旧由模型
    整份读（同 2026-09-28 之前，模型读的照旧过落地前那道核对）。

    一行都没读出来的表不问模型对列：那种表原先就由模型整份读（组4「玻璃幕墙」、组8 友玻料单），对得好好的，
    不为它多花一次调用、也不改它们的路子。为什么不接管只进日志（2026-10-15：不说 AI 怎么干的活）。
    """
    from bll.parsers.xls_material import parse_material_list

    try:
        ml = parse_material_list(str(p))
    except Exception as exc:  # noqa: BLE001 - CSV / 损坏的表：这一份不走程序读，照旧交给模型
        print(f"[sheet_facts] 这份不当料单读: {p.name}: {exc!r}", file=sys.stderr, flush=True)
        return None
    if not any(s.lines for s in ml.sheets):
        return None
    problem = material_problem(ml)
    if problem:
        print(f"[sheet_facts] {p.name}：程序读出的逐片不全（{problem}），不接管", file=sys.stderr, flush=True)
        ml = _read_by_columns(p, ask) if ask is not None else None
        if ml is None:
            return None
    ml.source_file = p.name
    facts.notes.extend(f"{p.name}：{w}" for w in ml.warnings)
    return ml


# ---------------------------------------------------------------- 接管之前的自检（2026-12-03）

#: 宽、高小于这么多毫米的不是一片玻璃——多半是把数量、序号读成了宽（外协单下面那张「单片」小表照上面主表的列位读，宽读成 1）
_MIN_SIDE_MM = 20


def _side_ok(value) -> bool:
    try:
        return value is not None and float(value) >= _MIN_SIDE_MM
    except (TypeError, ValueError):
        return False


def _line_area(line) -> float | None:
    if line.total_area_m2 is not None:
        return float(line.total_area_m2)
    if line.piece_area_m2 is not None and line.qty is not None:
        return float(line.piece_area_m2) * float(line.qty)
    return None


def material_problem(ml) -> str:
    """程序读出来的这份料单能不能接管逐片：空串 = 能；不能回一句原因（只进日志）。

    每一行宽、高都要有、都不小于 `_MIN_SIDE_MM`，数量是正整数；表上有面积合计的、逐行面积加起来要对得上（每行留两位小数的尾差
    按行数放宽）；没有面积合计、有片数合计的，片数要对得上。**先看面积**：哈尔滨华腾那份员工合同表尾片数写 28、逐行加起来 34，
    面积逐分对得上——读得一行不差，按片数拦就是误伤。"""
    lines = [ln for s in ml.sheets for ln in s.lines]
    if not lines:
        return "一行逐片都没读出来"
    for i, ln in enumerate(lines, 1):
        if not _side_ok(ln.width_mm) or not _side_ok(ln.height_mm):
            return f"第 {i} 行没读出宽或高"
        try:
            ok_qty = ln.qty is not None and int(ln.qty) >= 1
        except (TypeError, ValueError):
            ok_qty = False
        if not ok_qty:
            return f"第 {i} 行没读出数量"
    for s in ml.sheets:
        if not s.lines:
            continue
        areas = [_line_area(ln) for ln in s.lines]
        if s.total_area_m2 is not None and all(a is not None for a in areas):
            tol = max(0.01, 0.005 * len(areas))
            if abs(sum(areas) - float(s.total_area_m2)) > tol:
                return f"「{s.sheet_name}」逐行面积 {fmt_num(sum(areas), 4)} 对不上合计 {fmt_num(s.total_area_m2, 4)}"
        elif s.total_qty is not None and sum(int(ln.qty) for ln in s.lines) != int(s.total_qty):
            return f"「{s.sheet_name}」逐行 {sum(int(ln.qty) for ln in s.lines)} 片对不上合计 {s.total_qty} 片"
    return ""


# ---------------------------------------------------------------- 认不出的表头交给模型对列（2026-12-03）

#: 模型可以说的那几样（`ai_review.build_material_list` 认的列名，核对页 AI 核对同一套）
_MAP_ROLES = ("glass_no", "width_mm", "height_mm", "qty", "product_config", "piece_area_m2", "total_area_m2",
              "unit_price", "drawing_no", "frame_drawing_no", "remark")
#: 交给模型看几行、几张表、一格最多几个字（只为认表头，用不着整张表）
_MAP_ROWS, _MAP_SHEETS, _MAP_CELL = 30, 8, 40

COLUMNS_PROMPT = """下面是一份 Excel（{name}）每张工作表的前几行。每一行开头是行号，格子之间用「 | 」隔开。

找出逐片玻璃明细表（每一行是一种玻璃：编号、宽、高、数量……），说出表头在第几行、每一样在哪一列。
只输出一个 JSON 对象：
{{"tables": [{{"sheet": "工作表名", "header_row": 表头的行号,
  "columns": {{"glass_no": "编号那一列的表头", "width_mm": "宽", "height_mm": "高", "qty": "数量",
              "product_config": "玻璃配置 / 产品名称", "piece_area_m2": "单片面积", "total_area_m2": "面积合计",
              "unit_price": "单价", "drawing_no": "加工图号", "remark": "备注"}}}}]}}

规矩：
1. columns 里每一格写那一列表头的原文，一个字不改地照抄（两行表头的写下面那一行的字）；表上没有的那一样不写。
2. 表头写着宽的是宽，写着高的是高（括号里的字母不算）；只写「长」没写高的，长就是高。
3. 几张工作表写的是同一批玻璃的，只交一张。
4. 这份表里没有逐片明细（合同价表、报价、说明）就交 {{"tables": []}}。
5. 不要抄表里的数，不要算。

{body}
"""


def _trimmed(grid) -> list[list[str]]:
    rows = []
    for row in list(grid or [])[:_MAP_ROWS]:
        cells = [str(c if c is not None else "").replace("\n", " ").strip()[:_MAP_CELL] for c in row]
        while cells and not cells[-1]:
            cells.pop()
        rows.append(cells)
    return rows


def _read_by_columns(p: Path, ask):
    """程序自己读歪了的表交给模型对列：模型只交「表头在第几行、哪一列是编号 / 宽 / 高 / 数量……」，程序照它读
    （`ai_review.build_material_list`：列名要逐字在表头里、宽高数量单价这些列六成以上是数，过不了不照做），读出来再过同一道
    自检。几张表读出来逐行相同的只留一张。不成回 None（照旧由模型整份读）。永不抛。"""
    from bll.check.ai_review import build_material_list
    from bll.check.table_read import read_grids
    from schemas.order import MaterialList

    try:
        grids = [(str(g[0]), _trimmed(g[1])) for g in read_grids(p)]
    except Exception as exc:  # noqa: BLE001
        print(f"[sheet_facts] {p.name} 读不出格子: {exc!r}", file=sys.stderr, flush=True)
        return None
    grids = [(name, g) for name, g in grids if any(any(c for c in row) for row in g)][:_MAP_SHEETS]
    if not grids:
        return None
    body = "\n\n".join(f"【工作表 {name}】\n" + "\n".join(f"{i} | " + " | ".join(row) for i, row in enumerate(g, 1))
                       for name, g in grids)
    try:
        got = ask(COLUMNS_PROMPT.format(name=p.name, body=body))
    except Exception as exc:  # noqa: BLE001 - 模型没回来：照旧由模型整份读
        print(f"[sheet_facts] {p.name} 对列没问成: {exc!r}", file=sys.stderr, flush=True)
        return None
    tables = got.get("tables") if isinstance(got, dict) else None
    if not isinstance(tables, list) or not tables:
        return None
    by_name = dict(grids)
    full = {str(g[0]): g[1] for g in read_grids(p)}           # 照它读的是整张表，不是给模型看的前几行
    sheets, seen = [], []
    for t in tables[:_MAP_SHEETS]:
        if not isinstance(t, dict):
            continue
        name = str(t.get("sheet") or "").strip()
        if name not in by_name:
            name = grids[0][0] if len(grids) == 1 else ""
        if not name:
            continue
        cols_raw = t.get("columns") if isinstance(t.get("columns"), dict) else {}
        cols = {k: str(v).strip() for k, v in cols_raw.items() if k in _MAP_ROLES and str(v or "").strip()}
        try:
            header_row = int(t.get("header_row") or 0)
        except (TypeError, ValueError):
            header_row = 0
        part, why = build_material_list(full.get(name) or [], {"header_row": header_row, "columns": cols},
                                        sheet=name, source=p.name)
        if part is None:
            print(f"[sheet_facts] {p.name}「{name}」照模型的对列没读成：{why}", file=sys.stderr, flush=True)
            continue
        for sheet in part.sheets:
            # 表尾的「制表 / 审核 / 批准」那一行有一格落在编号那一列（卢旺达那份「批准：」），读成了一片一个数都没有的玻璃：
            # 只去掉**末尾**这种行；夹在中间的照留——留着就过不了下面的自检、不接管，宁可不接管也不悄悄删一行
            while sheet.lines and all(getattr(sheet.lines[-1], k) is None for k in ("width_mm", "height_mm", "qty")):
                sheet.lines.pop()
            if not sheet.lines:
                continue
            key = sorted((str(ln.glass_no), ln.width_mm, ln.height_mm, ln.qty) for ln in sheet.lines)
            if key in seen:
                continue                     # 同一批玻璃在另一张表里又写了一遍
            seen.append(key)
            sheets.append(sheet)
    if not sheets:
        return None
    ml = MaterialList(source_file=p.name, sheets=sheets,
                      has_price=any(ln.unit_price is not None for s in sheets for ln in s.lines))
    problem = material_problem(ml)
    if problem:
        print(f"[sheet_facts] {p.name}：照模型的对列读出的逐片也不全（{problem}），不接管", file=sys.stderr, flush=True)
        return None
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
    # 备注 / 加工要求那一格写着的异形、孔、门夹、飞边、副框接在编号后面「/异形/3孔」（2026-12-07 用户：「编号中要加异形、
    # 打孔等信息，用/放在编号后面」——程序读的料单原先不看备注，这几片一个记号都没有；判据在 `glass_no_marks`）
    marks = gnm_marks(getattr(line, "remark", "") or "")
    framed = _frame_marked(getattr(line, "frame_drawing_no", "")) or "粘附框" in marks
    marks = [m for m in marks if m != "粘附框"]          # 粘附框由 `_frame` 交给填表那一步接（同料单副框那一列）
    if marks and no:
        no = gnm_tidy(no, add=marks)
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
        #: 料单「副框加工图编号」那一列有图号 = 这一片带副框（2026-10-26，`ai_form._ensure_frame_extras` 按它算副框米数）；
        #: 备注里写着副框的也算（2026-12-07）
        "_frame": framed,
        #: 料单「加工图号」那一列（2026-12-07，录 ERP 时写进图号那一格；不接进编号——员工合同的编号里没有料单的加工图号）
        "_drawing_no": str(getattr(line, "drawing_no", "") or "").strip(),
    }


#: 「副框加工图编号」那一列里不算图号的写法
_NO_FRAME = {"", "-", "—", "－", "/", "／", "无", "没有", "不要", "0"}


def _frame_marked(value) -> bool:
    return str(value or "").strip() not in _NO_FRAME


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


def collect(content, *, ask=None) -> SheetFacts:
    """从这一批文件里把程序能直接读的都读出来。永不抛；读不了的那几份照旧交给模型。

    `ask(提示词) -> dict`：程序自己读歪了的表拿去问模型对列（`_read_by_columns`）；不给就不问，读歪了的照旧交给模型整份读。"""
    facts = SheetFacts()
    try:
        paths = _paths_of(content, ("sheet",))
        lists, contracts = [], []
        for p in paths:
            ml = _read_material(p, facts, ask=ask)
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


_NUM_RE = _re.compile(r"\d+(?:\.\d+)?")
_SEP_RE = _re.compile(r"[+/]")
_LETTERS_RE = _re.compile(r"[A-Z]+")
_PAREN_RE = _re.compile(r"[(]([^()]*)[)]")
_CJK_RUN_RE = _re.compile(r"[一-鿿]+")
#: 「厚度数字后面的 C」是超白（锦绣前程等厂的写法，`8C半钢弯钢`）——只有这时 C 可以写成「超白」
_C_SUPER_RE = _re.compile(r"\d(?:MM|厘)?C(?![A-Z])")
#: 一片玻璃上改了就是另一种玻璃的那几样（有没有要两边一样）
_KEEP_MARKS = ("弯", "均质", "暖边", "铝", "结", "夹层", "夹胶")
#: 「L0W-E」：客户把字母 O 敲成了数字 0（2026-10-27 比对组组8 料单，员工合同照原样写「L0W-E」），一样是 Low-E
_LOWE_MARKS = ("LOW-E", "LOWE", "LOW E", "L0W-E", "L0WE", "双银", "单银", "三银", "镀膜")
#: 比字母时把各种写法的 Low-E 并成一个词（`_config_safe`；两边都已 `_norm_config` 成大写）
_LOWE_WORD_RE = _re.compile(r"L[O0]W[\s\-*]*E")


def _norm_config(text: str) -> str:
    return _ud.normalize("NFKC", str(text or "")).upper().replace("＋", "+").replace("／", "/")


#: CAD 图纸上一片玻璃前面的钢化代号（2026-10-28 比对组组9 图纸「HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃」）：
#: HS = 半钢化（heat strengthened），TP / FT = 钢化（tempered / fully tempered）。只认紧跟着厚度数字的
_TEMPER_CODE_RE = _re.compile(r"(?<![A-Z])(HS|TP|FT)(?=\s*\d)")
#: 整个配置末尾「厚中空夹层超白玻璃」这类：说的是整块玻璃的品种（中空、夹层）与每一片的颜色，不是最后那一片的工艺
_ALL_SUFFIX_RE = _re.compile(r"厚?(?:中空|夹层|夹胶){1,3}(超白|白玻)?(?:玻璃)?$")


#: 一片玻璃以钢化代号开头（「HS8」「TP15mm厚」「FT 6」）：(前导空白, 代号, 厚度, 单位, 后面那一截)
_TEMPER_CODE_HEAD_RE = _re.compile(r"^(\s*)(HS|TP|FT|hs|tp|ft)\s*(\d+(?:\.\d+)?)\s*(mm|MM|㎜|毫米)?\s*厚?(.*)$")
_TEMPER_CODE_NAME = {"半钢化": "HS 是半钢化", "钢化": "TP / FT 是钢化"}
_FILM_CASE_RE = _re.compile(r"pvb|sgp|eva", _re.I)


def _temper(layer: str) -> str:
    if "钢" not in layer:
        m = _TEMPER_CODE_RE.search(_norm_config(layer))
        if m:
            return "半钢" if m.group(1) == "HS" else "钢化"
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
#: 括号里整个就是一个膜系号的（「镀膜(BJ42N9/TB)」「(XD68118-00-T)」「(TMSE174@)」「(WS86/TB@)」，2026-11-29 大公司单据上的
#: 产品代号与描述）：整对括号一起拿掉。原先只认开头那一截「字母 + 数字」，剩下的「N9/TB」「@」「-T」留在产品名称里
#: （「10mm超白镀膜弯钢化(N9/TB)」「Low-EN9/TB」）。括号里另套着括号的（「(QDE11-58(T))」）不归这里，照旧走下面那一条
_PAREN_FILM_CODE_RE = _re.compile(r"[(（]\s*([A-Z]{2,}\d[A-Z0-9/@\-]*)\s*[)）]")
#: 一整段都是代号的一片（「15Y0(CH)GM(XD68118-00-T)」「10(C)VM(BJ42N9/TB)」，2026-11-29 大公司单据上的产品代号）：一个汉字都没有、
#: 去掉膜系号与认得的那几个词之后还剩两个以上连着的字母——那些字母是这家自己的代号，程序不认得，这一片一个字不动
#: （原先照样拿掉括号里的膜系号、补一个「Low-E」，成了「15Y0(CH)GMLow-E」）。「6C」「5G」这种一个字母的缩写不归这里
_KNOWN_ASCII_RE = _re.compile(r"[(（][^()（）]*[)）]|l[o0]w-?e|pvb|sgp|eva|mm|ar|hs|tp|ft", _re.IGNORECASE)
_LETTER_RUN_RE = _re.compile(r"[A-Za-z]{2,}")
_CJK_RE = _re.compile(r"[\u4e00-\u9fff]")


def _opaque_code(piece: str) -> bool:
    if _CJK_RE.search(piece):
        return False
    rest = _FILM_CODE_RE.sub(" ", _PAREN_FILM_CODE_RE.sub(" ", piece))
    return bool(_LETTER_RUN_RE.search(_KNOWN_ASCII_RE.sub(" ", rest)))
#: 产品名称里不写的工艺字样（2026-11-14 用户拍板写死：彩釉、烤漆、烤黑油、丝印写在加工要求「彩釉：」那一行）
_GLAZE_IN_NAME_RE = _re.compile(r"(?:低温|高温)?(?:边部|满版|满板|半版)?(?:彩釉|烤漆|烤黑油|烤釉|丝网印刷|丝网印|丝印)")
#: 膜系号前面那几个字母是这几样的不是膜系号（钢化代号加厚度「TP15」、「AR16」这种）
_NOT_FILM_CODE_HEADS = ("HS", "TP", "FT", "AR", "PVB", "SGP", "EVA", "LOW", "L0W")
_EMPTY_PAREN_RE = _re.compile(r"[(（]\s*[)）]")


def _strip_all_extras(text: str, spell=None) -> str:
    """整串都过一遍 `_strip_name_extras`（认不出、整串不动的那一条路上也拿掉彩釉与膜系号），分隔符写回「+」。"""
    return "+".join(_strip_name_extras(p, spell) for p in _split_top(text))


def _strip_name_extras(piece: str, spell=None) -> str:
    """一片玻璃里不写进产品名称的那两样拿掉（2026-11-14 用户拍板写死，原先交给规则 8 与模型）：
    彩釉、烤漆、烤黑油、丝印那几个字；膜系号（「QDE11-58」「XETN0080」，写在加工要求「膜系」那一行）——拿掉之后这一片
    一个镀膜的字都没有了，写「Low-E」（随包规则「玻璃配置写全称」：只给了膜系号、没说几银的，只写「Low-E」）。
    只认以厚度开头的一片玻璃；胶片、中空层、认不出的那一截一个字不动。

    `spell`（2026-12-05 术语库，`bll/terms/library.Library.spell_coats`）：这一片里**术语库认得的**膜系号先写成它是
    哪一种镀膜（「8XETN0080-T钢化」→「8单银Low-E钢化」），不认得的照旧拿掉、只写「Low-E」。整段都是代号的那一片照旧不动。"""
    # 厚度后面直接接着膜系号的（「8QDE11-58(T)半钢弯钢」）也是一片玻璃：只要以数字开头
    if not _re.match(r"\s*\d", piece) or _is_film(_norm_config(piece)) or _is_spacer(piece):
        return piece
    if _opaque_code(piece):
        return piece
    if spell is not None:
        piece = spell(piece)
    text = _GLAZE_IN_NAME_RE.sub("", piece)
    hit = False

    def _whole(m):
        nonlocal hit
        if any(m.group(1).upper().startswith(h) for h in _NOT_FILM_CODE_HEADS):
            return m.group(0)
        hit = True
        return "\x00"

    text = _PAREN_FILM_CODE_RE.sub(_whole, text)
    for m in reversed(list(_FILM_CODE_RE.finditer(text))):
        code = m.group(0)
        if any(code.upper().startswith(h) for h in _NOT_FILM_CODE_HEADS):
            continue
        if m.start() > 0 and text[m.start() - 1].isalpha() and text[m.start() - 1].isascii():
            continue                      # 一串更长的字母里的一截，不是一个独立的号
        text = text[:m.start()] + "\x00" + text[m.end():]
        hit = True
    if not hit:
        return text
    # 号外面那对括号跟着拿掉（「6mm超白(QDE11-58)钢化」）；几处号只在第一处补「Low-E」
    text = _re.sub(r"[(（]\s*\x00\s*[)）]", "\x00", text)
    # 号和别的括号说明括在一起的（「8QDE11-58(T)」写成「(QDE11-58(T))」）：外面那对去掉，里面的「(T)」照留
    text = _re.sub(r"[(（]\s*\x00\s*([(（][^()（）]*[)）])\s*[)）]", "\x00\\1", text)
    text = _EMPTY_PAREN_RE.sub("", text)
    coated = _COATING_TOKEN_RE.search(text.replace("\x00", "")) or any(
        mk in _norm_config(text.replace("\x00", "")) for mk in _LOWE_MARKS)
    if not coated:
        text = text.replace("\x00", "Low-E", 1)
    return text.replace("\x00", "")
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

#: 层与层之间写成「-」的（「8low*e+8夹胶-12Ar-12钢化夹胶中空」，比对组订单组1 聊天截图；「6-12A-6」）。2026-10-24 用户：
#: 「所有产品名的格式都是...+...+...，一定是单数个项的相加，所有单数项都要加mm，比如第一项第三项第五项」——层与层之间一律「+」。
#: 只认「后面紧跟着下一层的厚度」的那一种；「-」前面是膜系号（「QDE11-58」「XETN-0080」）的不归这里（`layer_text`）
_LAYER_DASH_RE = _re.compile(
    r"(?<=[^\s.(（+＋/／\-－])\s*[-－]\s*"
    r"(?=\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米|厘)?\s*"
    r"(?:Ar|AR|ar|PVB|SGP|EVA|[Ll][Oo][Ww]|[A-Za-z](?![A-Za-z])|[一-鿿]|$|[+＋/／]))")
#: 「-」前面那一截：膜系号这种「几个字母 + 数字」的、或结尾是一串字母而不是一层结尾（Ar、PVB…）的，不当分隔
_CODE_BEFORE_RE = _re.compile(r"[A-Za-z]{2,}\d+(?:\.\d+)?\s*$")
_LETTERS_BEFORE_RE = _re.compile(r"([A-Za-z]{2,})\s*$")
_LAYER_END_LETTERS = {"AR", "PVB", "SGP", "EVA", "LOWE"}
#: 抄字时「low-e」的横抄成了「*」（订单组1 的单据图片抄回来是「8low*e」）
_LOW_STAR_RE = _re.compile(r"([Ll][Oo][Ww])\s*[*＊]\s*([Ee])(?![A-Za-z])")
#: 整个配置末尾的品种字样前面那个钢化程度（「12钢化夹胶中空」「6+12A+6钢化中空」）：说的是整块玻璃、每一片的钢化程度
#: 「夹中空」是「夹胶中空」的简写（订单组1 那张图有一次抄成「12钢化夹中空」）
_CATEGORY_TEMPER_RE = _re.compile(r"(弯?半?钢化)(?=(?:(?:夹胶|夹层)(?:中空)?|夹中空|中空)(?:玻璃)?$)")
#: 原件说明里写着的胶片厚度（「夹胶用2.28胶片」「2.28PVB」「PVB 1.52」）
_FILM_WORDS = r"(?:胶片|PVB|SGP|EVA)"


#: 层与层之间写成「/」的（「12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.贴膜)」，2026-10-16 比对组新华强委外单）：
#: 后面紧跟着下一层的厚度才算（「PVB/SGP」这种不动）
_LAYER_SLASH_RE = _re.compile(r"\s*[/／]\s*(?=\d)")


def _unwrap_groups(text: str) -> str:
    """括号外面那一层、把几层括在一起的括号去掉（「(6+1.52PVB+6)+12A+6」写「6+1.52PVB+6+12A+6」，2026-11-14 用户拍板
    写死：原先这种括号整组当一片，只有括号外最后一片补上了 mm）。只认里面有「+」「/」、以厚度开头的那一种；
    「(结)」「(透明)」「(半钢)」这种括号说明一个不动。"""
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "(（":
            depth, j = 0, i
            while j < n:
                if text[j] in "(（":
                    depth += 1
                elif text[j] in ")）":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                out.append(text[i:])
                break
            inner = text[i + 1:j]
            if _re.match(r"\s*\d", inner) and (len(_split_top(inner)) > 1 or _LAYER_DASH_RE.search(inner)):
                out.append(_unwrap_groups(inner.strip()))
            else:
                out.append(text[i:j + 1])
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _slash_to_plus(text: str) -> str:
    """括号外、层与层之间的「/」写成「+」（括号里的「/」不动）。"""
    depth, out, last = 0, [], 0
    at = []
    for ch in text:
        at.append(depth)
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
    for m in _LAYER_SLASH_RE.finditer(text):
        slash = m.start() + next(k for k, ch in enumerate(m.group()) if ch in "/／")
        if at[slash] or not text[:m.start()].strip():
            continue
        out.append(text[last:m.start()] + "+")
        last = m.end()
    return "".join(out) + text[last:]


def layer_text(config: str) -> str:
    """层与层之间的「-」「/」写成「+」、「low*e」写回「low-e」、把几层括在一起的括号去掉（括号里的说明不动）。
    别的一个字不动。「/」与括号那两样是 2026-11-14 用户拍板写死的（原先交给规则与模型，随包规则却写着「程序已经照着做」）。"""
    text = _LOW_STAR_RE.sub(r"\1-\2", str(config or ""))
    text = _slash_to_plus(_unwrap_groups(text))
    depth, at = 0, []
    for ch in text:
        at.append(depth)
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
    out, last = [], 0
    for m in _LAYER_DASH_RE.finditer(text):
        dash = m.start() + next(k for k, ch in enumerate(m.group()) if ch in "-－")
        if at[dash]:
            continue
        before = text[:m.start()]
        run = _LETTERS_BEFORE_RE.search(before)
        if _CODE_BEFORE_RE.search(before) or (run and run.group(1).upper() not in _LAYER_END_LETTERS):
            continue
        out.append(text[last:m.start()] + "+")
        last = m.end()
    return "".join(out) + text[last:]


def _film_said(layer: str, context: str) -> bool:
    """补上的这一层胶片的厚度，原件说明里写着（数紧挨着「胶片」「PVB」这类字）。"""
    nums = _NUM_RE.findall(layer)
    if not nums:
        return False
    for n in nums:
        num = _re.escape(n)
        said = _re.search(rf"(?<![\d.]){num}(?![\d.])\s*(?:MM|毫米)?\s*厚?\s*的?\s*{_FILM_WORDS}"
                          rf"|{_FILM_WORDS}\s*(?:厚度?|厚)?\s*[:：]?\s*(?<![\d.]){num}(?![\d.])", context)
        if not said:
            return False
    return True


def _is_pane(layer: str) -> bool:
    return bool(layer.strip()) and not _is_film(layer) and not _is_spacer(layer)


def _added_films(s_layers: list[str], d_layers: list[str], context: str) -> list[int] | None:
    """改写比原件多出来的那几层：每一层都是原件里两片玻璃挨着、中间没写胶片的地方补上的胶片（「8low-e+8夹胶」两片夹胶），
    厚度是原件说明里写着的（「夹胶用2.28胶片」）。回改写里这几层的下标；对不上回 None。

    2026-10-24 用户：产品名称「一定是单数个项的相加」——单数项是玻璃、双数项是胶片或中空层，两片玻璃之间缺的那一层
    只能是胶片。补的那一层要原件写了厚度，程序才收（不编数）。
    """
    extra = len(d_layers) - len(s_layers)
    if extra <= 0:
        return None
    out, i, j = [], 0, 0
    while i < len(s_layers) and j < len(d_layers):
        if (len(out) < extra and i + 1 < len(s_layers) and _is_pane(s_layers[i]) and _is_pane(s_layers[i + 1])
                and j + 1 < len(d_layers) and _is_film(d_layers[j + 1]) and _film_said(d_layers[j + 1], context)):
            out.append(j + 1)
            i, j = i + 1, j + 2
            continue
        i, j = i + 1, j + 1
    if len(out) != extra or i != len(s_layers) or j != len(d_layers):
        return None
    return out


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


def _config_safe(src: str, dst: str, context: str, *, curved: bool = False, original: str = "") -> str:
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

    2026-10-24 用户：「所有产品名的格式都是...+...+...，一定是单数个项的相加，所有单数项都要加mm」（比对组订单组1
    「8low*e+8夹胶-12Ar-12钢化夹胶中空」，员工写「8mm超白Low-e钢化+2.28PVB+8mm超白钢化+12Ar暖边+12mm超白钢化」）放开的：
    - 层与层之间的「-」当「+」、「low*e」当「low-e」（`layer_text`，两边都先过一遍）；
    - 原件两片玻璃挨着、中间没写胶片的（夹胶简写），许补一层胶片，**厚度要原件说明里写着**（「夹胶用2.28胶片」，
      `_added_films` / `_film_said`），补了这一层，那一片上的「夹胶」二字许不写；
    - 末尾「钢化夹胶中空」「钢化中空」这类品种字样前面的钢化程度说的是每一片：没写的那几片许写成它，一片都不写不收；
    - 原件说明写了暖边（「暖边条」），中空层许添「暖边」。
    """
    s, d = _norm_config(layer_text(src)), _norm_config(layer_text(dst))
    # 膜面记号「#2」不写进产品名称（2026-11-01 比对组组10，`_FACE_MARK_RE`）：模型拿掉它不算改了数字
    s, d = _FACE_MARK_RE.sub("", s), _FACE_MARK_RE.sub("", d)
    ctx = _norm_config(context)
    # 末尾「钢化夹胶中空」这类品种字样前面的钢化程度说的是每一片（2026-10-24 订单组1「8low*e+8夹胶-12Ar-12钢化夹胶中空」，
    # 员工三片都写钢化）：没写钢化程度的那几片许写成它
    cat_temper = ""
    m = _CATEGORY_TEMPER_RE.search(s)
    if m:
        cat_temper = _temper(m.group(1))
        s = s[:m.start()] + s[m.end():]
    # 括号里新添的字要在原件里找得到：`src` 是程序写好的那一份时（`canonical_config`），它里头的「钢化」是程序按本厂缺省
    # 补的，不算原件上的字——认字看调用方给的原文（`original`）
    s_said = _norm_config(original) if original else s
    for code in set(_FILM_CODE_RE.findall(s)):
        if _TEMPER_CODE_RE.match(code):
            continue                # 「TP15」是钢化代号加厚度，不是膜系号（2026-10-28 比对组组9）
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
    m = _ALL_SUFFIX_RE.search(s)
    if m and _SEP_RE.search(s[:m.start()]):
        # 「TP15mm厚中空夹层超白玻璃」：品种字样不算最后一片的工艺，颜色说的是每一片（同「双白玻」那一条）
        if m.group(1):
            both_color = both_color or m.group(1)
        lam_words = lam_words or any(w in m.group(0) for w in ("夹层", "夹胶"))
        s = s[:m.start()]
    s, d = _LAMINATED_SUFFIX_RE.sub("", s), _LAMINATED_SUFFIX_RE.sub("", d)
    s_layers, d_layers = _SEP_RE.split(s), _SEP_RE.split(d)
    d_has_film = any(_is_film(x) for x in d_layers)
    extra_films: list[str] = []
    # 两片夹胶中间补的那一层胶片（厚度原件写着）不算改了数字、改了层数（2026-10-24，`_added_films`）
    added = _added_films(s_layers, d_layers, ctx) if lam_words else None
    if added:
        extra_films = [d_layers[k] for k in added]
        d_layers = [x for k, x in enumerate(d_layers) if k not in added]
    if _NUM_RE.findall(s) != _NUM_RE.findall("+".join(d_layers)):
        return "改了数字"
    s_film_i = [i for i, x in enumerate(s_layers) if _is_film(x)]
    shorthand = lam_words or any(_FILM_COLOR_ONLY_RE.match(s_layers[i]) for i in s_film_i)
    if cat_temper and not any(_temper(x) for x in d_layers):
        return "改了钢化程度"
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
        if _temper(a) != _temper(b) and not (not _temper(a) and _temper(b) in (_partner_temper(s_layers, i), cat_temper)
                                              and _temper(b)):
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
            if mark == "结" and mark in b and structural_said(ctx):
                continue
            if mark == "暖边" and mark in b and "暖边" in ctx:
                continue                # 原件说明里写了暖边条（订单组1「暖边条 Lowe台玻80」），员工写进中空层
            if mark in ("夹胶", "夹层") and mark in a and mark not in b and (d_has_film or extra_films):
                continue                # 「8夹胶」写成全称时补了胶片层，「夹胶」二字不再写
            return "改了弯、均质、间隔条这类工艺"
        if any(mark in a for mark in _LOWE_MARKS) != any(mark in b for mark in _LOWE_MARKS):
            return "改了镀膜"
    # 「lowe」「LOWE」「Low-E」「L0W-E」是同一种镀膜，比字母时当一个（2026-11-14 武清：单价表写「12lowe」，模型写成全称
    # 「12mm超白Low-E钢化」被当成改了字母拒掉、照原样印成「12mm超白lowe钢化」）
    s_letters = set(_LETTERS_RE.findall(_LOWE_WORD_RE.sub("LOWE", _TEMPER_CODE_RE.sub(" ", s).replace("MM", " "))))
    d_letters = set(_LETTERS_RE.findall(_LOWE_WORD_RE.sub("LOWE", d.replace("MM", " "))))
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
            if inner.strip() == "结" and structural_said(ctx):
                continue                # 中空层「(结)」：原件写了结构胶或胶深（2026-11-01 比对组组10 只写了「胶深18mm」）
            for run in _CJK_RUN_RE.findall(inner):
                if run not in ctx and run not in s_said:
                    return f"括号里添了原件里没有的「{run}」"
    return ""


#: 模型加在括号里、原件里没有的字（「（透明）」）：只去掉那一截，别的照收（2026-10-19）
_ANY_PAREN_RE = _re.compile(r"[(（]([^()（）]*)[)）]")

#: 规则 8 里两条原件写明了就该补、模型却常漏的括号说明，改由程序按原件补（2026-10-19 比对组组5、组6）：
#: 中空层「(结)」——原件写了用结构胶（「用结构胶合片」「结构胶深8mm」）；胶片「(透明)」——原件写了「透明PVB」「PVB透明」
_SPACER_LAYER_RE = _re.compile(r"^(\s*\d+(?:\.\d+)?\s*(?:Ar|AR|A)(?![A-Za-z])[^()（）]*?)(\s*)$")
#: 一层只写了胶片种类（「2.28PVB」「PVB」）、没写颜色。2026-11-05 比对组组11：聊天截图写「15+pvb+15」，胶片没写厚度，
#: 原先只认带厚度的，「胶片没写颜色写透明」那条本厂缺省一次都没补上（员工写「PVB（透明）」）
_FILM_PLAIN_RE = _re.compile(r"^\s*(?:\d+(?:\.\d+)?\s*)?(?:PVB|SGP|EVA)\s*$", _re.I)
_STRUCT_NEG_RE = _re.compile(r"(?:不用|不打|没有|无|不加|不要)\s*结构胶")
#: 写了胶深（「胶深18mm（不包含铝隔条）」「结构胶深8mm」）：胶深说的就是结构胶打多深——2026-11-01 比对组组10 底单只写
#: 「胶深18mm」、一个「结构胶」都没有，员工合同四种中空玻璃的中空层都写「（结）」；规则「玻璃配置写全称」那一条本来就把
#: 「胶深」算作底单写了用结构胶，程序原先只认「结构胶」三个字
_GLUE_DEPTH_RE = _re.compile(r"胶深\s*[:：]?\s*\d")


def mark_structural(config: str) -> str:
    """中空层后面写「(结)」（每一个中空层；已经写了「结」的不动）：中空那一行写了结构胶时用（`ai_form._struct_mark_items`）。"""
    layers = _re.split(r"([+/])", str(config or ""))
    for i, layer in enumerate(layers):
        if layer in ("+", "/") or "结" in layer:
            continue
        if _SPACER_LAYER_RE.match(layer):
            layers[i] = layer.rstrip() + "(结)" + layer[len(layer.rstrip()):]
    return "".join(layers)


def structural_said(context: str) -> bool:
    """原件写了用结构胶合片：写了「结构胶」，或写了胶深；写明了不用结构胶的不算。"""
    ctx = str(context or "")
    if _STRUCT_NEG_RE.search(ctx):
        return False
    return "结构胶" in ctx or bool(_GLUE_DEPTH_RE.search(ctx))
_CLEAR_FILM_RE = _re.compile(r"透明\s*(?:PVB|SGP|EVA)|(?:PVB|SGP|EVA)\s*透明|透明胶片", _re.I)


#: 中空层开头（「12Ar」「16A」，后面可以已经带着「(结)」）；原件说明写了暖边条的，「暖边」接在它后面、「(结)」前面
#: （规则「玻璃配置写全称」的格式「24Ar暖边(结)」；2026-10-24 订单组1 原件「暖边条」，员工写「12Ar暖边」）
_SPACER_HEAD_RE = _re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:Ar|AR|ar|A)(?![A-Za-z])")
_WARM_NEG_RE = _re.compile(r"(?:不用|不要|不做|没有|无)\s*暖边")


def source_marks(config: str, context: str) -> tuple[str, list[str]]:
    """按原件补「(结)」「(透明)」「暖边」。回 (补过的配置, 补了什么)。原件没写、或写明了不用的一个字不加。
    「(结)」：原件写了结构胶或胶深（`structural_said`，2026-11-01 比对组组10）。"""
    text = str(config or "")
    ctx = str(context or "")
    if not text or not ctx:
        return text, []
    notes: list[str] = []
    layers = _re.split(r"([+/])", text)
    want_struct = structural_said(ctx)
    want_clear = bool(_CLEAR_FILM_RE.search(ctx))
    want_warm = "暖边" in ctx and not _WARM_NEG_RE.search(ctx)
    for i, layer in enumerate(layers):
        if layer in ("+", "/"):
            continue
        head = _SPACER_HEAD_RE.match(layer)
        if want_warm and head and not any(w in layer for w in ("暖边", "铝", "间隔条")):
            layer = layers[i] = layer[:head.end()] + "暖边" + layer[head.end():]
            notes.append("暖边")
        if want_struct and "结" not in layer and _SPACER_LAYER_RE.match(layer):
            layers[i] = layer.rstrip() + "(结)" + layer[len(layer.rstrip()):]
            notes.append("(结)")
        elif want_clear and _FILM_PLAIN_RE.match(layer):
            layers[i] = layer.rstrip() + "(透明)" + layer[len(layer.rstrip()):]
            notes.append("(透明)")
    return "".join(layers), notes


# ---------------------------------------------------------------- 程序写得准的那几样（2026-10-23）

#: 整个配置末尾说每一片颜色的「（全超白）」「全白玻」：每一片都是这个颜色（2026-10-23 比对组组7 下料单
#: 「15+2.28PVB+15+16Ar+15+2.28PVB+15（全超白）」，员工每一片写「15mm超白钢化」）
_ALL_COLOR_RE = _re.compile(r"\s*[(（]?\s*全\s*(超白|白玻|普白|白)\s*[)）]?\s*$")
#: 玻璃那一片开头的厚度：数字 + 可有可无的单位。后面紧跟字母的（「5G」「6C」这类各家自己的记法）不归程序改。
#: 数字后面不许还是数字（`(?![\d.])`）：原先「12L0W-E」（字母 O 敲成了 0）认不出 Low-E，正则退一位、把「1」当厚度、
#: 「2L0W-E」当剩下的，印成「1mm2L0W-E」（2026-10-27 比对组组8）
_GLASS_HEAD_RE = _re.compile(r"^(\s*)(\d+(?:\.\d+)?)(?![\d.])\s*(mm|MM|㎜|毫米|厘)?(?=$|[^A-Za-z]|[Ll][Oo0][Ww])")
_GLASS_COLOR_RE = _re.compile(r"超白|白玻|普白|浮法白|茶|灰|蓝|绿|欧|金|黑|C(?![A-Za-z])")
#: 原件（配置或说明）明说是普白的：本厂缺省的玻璃颜色（「超白」）不补——补了就和原件对着干，不是查缺补漏
_PLAIN_GLASS_SAID_RE = _re.compile(r"普白|白玻|浮法白|普通白")
#: 膜面记号（「12超白钢化均质#2」「8C镀膜(TMSE174@)#2」：膜在第几面）：说的是膜面，写在加工要求「膜面」那一行，不写进
#: 产品名称（同膜系号，规则「玻璃配置写全称」）。2026-11-01 比对组组10：那一片根本没镀膜、记号是客户表上留下的，员工合同不写
_FACE_MARK_RE = _re.compile(r"\s*[#＃]\s*\d{1,2}(?![\d.])")
#: 品种字样前面那一片只写了厚度、颜色、钢化程度（「12超白钢化」）
#: 最后一片后面写的「双超白」「全超白（钢化）」：说的是每一片的颜色（`canonical_config`）
_SPREAD_COLOR_RE = _re.compile(r"(双|全)\s*(超白|白玻|普白)\s*(半?钢化?)?\s*(?:夹胶|夹层|中空|玻璃)*\s*$")
_COLOR_ONLY_TAIL_RE = _re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米|厘)?\s*(超白|白玻)\s*(?:弯?半?钢化)?\s*$")
#: 中空层的氩气写成「AR」「ar」的（「15AR」）：写「Ar」（员工合同「15Ar」，2026-11-01 比对组组10）
_AR_CASE_RE = _re.compile(r"(\d)\s*(?:AR|ar|aR)(?![A-Za-z])")
#: 一片里另用「-」「*」「×」连着写的、`layer_text` 没换成「+」的（「10*2」这类；2026-10-24 起层与层之间的「-」先换成「+」）
_OTHER_SEP_RE = _re.compile(r"\d\s*[-－*×xX]\s*\d|[-－]\s*\d+(?:\.\d+)?\s*(?:Ar|AR|A)(?![A-Za-z])")
#: 原件明说不钢化的（「不钢化」「浮法」「退火」）：本厂缺省的钢化程度不补
_TEMPER_NEG_RE = _re.compile(r"不\s*钢|非\s*钢|无需\s*钢|免\s*钢|浮法|退火")
#: 原件说了胶片是什么颜色（「灰色PVB」「PVB乳白」）：本厂缺省的胶片颜色不补
_FILM_COLOR_SAID_RE = _re.compile(
    r"(?:瓷白|乳白|彩色|磨砂|灰色?|茶色?|蓝色?|绿色?|黑色?|白色|透明)\s*的?\s*(?:PVB|SGP|EVA|胶片)"
    r"|(?:PVB|SGP|EVA)\s*(?:瓷白|乳白|彩色|磨砂|灰|茶|蓝|绿|黑|白色|透明)", _re.I)


#: 一片玻璃里膜系紧跟在钢化程度后面的（「8mm超白半钢化双银Low-E」）：随包规则「玻璃配置写全称」的格式是
#: 〈厚〉〈颜色〉〈膜系〉〈钢化程度〉，挪到钢化程度前面（2026-10-23 比对组烟台国晶真跑：模型写成「…半钢化双银Low-E」、
#: 「…弯半钢化无银Low-e」，用户拍板「程序拦两样写错的」）。只挪紧挨着的那一截，括号里的「钢化(双银…Low-E)」不动
#: 「半弯钢化」（半在弯前面，2026-11-29 南玻的产品描述）也是一个整的钢化程度：原先只认「弯半钢化」，
#: 「10mm超白半弯钢化镀膜」里的镀膜被挪到「半」和「弯钢化」中间（「半镀膜弯钢化」）
_TEMPER_TOKEN_RE = _re.compile(r"(?:半弯|弯半|弯|半)?钢化|弯钢|半钢")
_COATING_TOKEN_RE = _re.compile(r"(?:双银|单银|三银|无银)?\s*[Ll][Oo0][Ww]\s*-?\s*[Ee]|双银|单银|三银|无银|镀膜")


#: 一片玻璃里写在厚度后面的几样（2026-12-08 规则 73 写死，锦绣前程「玻璃配置（产品名称）的本厂写法」：「厚度mm + 颜色 + 镀膜 +
#: 弯 + 钢化程度 + 均质」连着写）。颜色只认已经写成中文的（「6C」这类记法由「产品名称的本厂写法」那条规则先换成「6超白」）
_PANE_COLOR_RE = _re.compile(r"超白|白玻|普白|浮法白|[茶灰蓝绿欧金黑]{1,2}色?")
_PANE_PARTS = (
    ("color", _PANE_COLOR_RE),
    ("coat", _COATING_TOKEN_RE),
    ("temper", _TEMPER_TOKEN_RE),            # 「弯钢化」「弯半钢化」「半弯钢化」连着写的弯算在钢化程度里
    ("bend", _re.compile(r"弯")),
    ("soak", _re.compile(r"均质")),
)


def pane_order(layer: str) -> str:
    """一片玻璃照「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」排（2026-12-08，规则 73 写死）：「8mm超白弯半钢化双银Low-E」→
    「8mm超白双银Low-E弯半钢化」、「10mm超白均质钢化」→「10mm超白钢化均质」、「6mm双银Low-E超白钢化」→「6mm超白双银Low-E钢化」、
    隔开写的「弯…钢化」并成「弯钢化」。**厚度后面只有这几样、每样至多一次时才排**；有一个字认不出（防火、热弯、括号、各家代号）
    或哪样写了两次，只做原先那一种挪法（膜系紧跟在钢化程度后面的挪到前面，`_coating_before_temper`）。字一个不改，只换先后。"""
    g = _GLASS_HEAD_RE.match(layer)
    if not g:
        return _coating_before_temper(layer)
    head, rest = layer[:g.end()], layer[g.end():]
    toks: list[tuple[str, str]] = []
    i = 0
    while i < len(rest):
        if rest[i].isspace():
            i += 1
            continue
        for kind, rx in _PANE_PARTS:
            m = rx.match(rest, i)
            if m and m.end() > i:
                toks.append((kind, m.group(0)))
                i = m.end()
                break
        else:
            return _coating_before_temper(layer)
    kinds = [k for k, _t in toks]
    if not toks or any(kinds.count(k) > 1 for k in set(kinds)):
        return _coating_before_temper(layer)
    got = dict(toks)
    temper = got.get("temper", "")
    if got.get("bend"):
        if "弯" in temper:
            return _coating_before_temper(layer)
        temper = f"弯{temper}" if temper else "弯"
    return head + got.get("color", "") + got.get("coat", "") + temper + got.get("soak", "")


def _coating_before_temper(layer: str) -> str:
    """一片玻璃里紧跟在钢化程度后面的膜系挪到它前面；没有这种情形原样回。"""
    t = _TEMPER_TOKEN_RE.search(layer)
    if not t:
        return layer
    c = _COATING_TOKEN_RE.match(layer, t.end())
    if not c:
        return layer
    return layer[:t.start()] + layer[t.end():c.end()] + layer[t.start():t.end()] + layer[c.end():]


def _split_top(text: str) -> list[str]:
    """按括号外的「+」「/」切成一片一片（括号里的「/」不算分隔）。分隔符一律写回「+」由调用方决定，这里只切。"""
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in "+＋/／" and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return parts


def _seps_top(text: str) -> list[str]:
    """`_split_top` 切开的那几处原来是哪个分隔符（照原样写回：「/」换不换是规则的事，程序不动）。"""
    out, depth = [], 0
    for ch in text:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in "+＋/／" and depth == 0:
            out.append("+" if ch in "+＋" else "/")
    return out


#: 整个配置末尾「〈钢化程度〉〈夹胶 / 中空〉」这种品种字样（「12钢化夹胶中空」）：钢化程度说的是每一片，品种字样不另成一项
_CATEGORY_TAIL_RE = _re.compile(r"(弯?半?钢化)((?:(?:夹胶|夹层)(?:中空)?|夹中空|中空)(?:玻璃)?)\s*$")


#: 配置后面另起一截说整块玻璃的品种（2026-10-27 比对组组8 料单「规格型号」那一格：
#: 「12+12Ar+12L0W-E+12Ar+12L0W-E(暖边)\n三玻两腔中空钢化超白玻璃」，员工写「12mm超白L0W-E钢化+12Ar暖边(结)+…+12mm超白钢化」）：
#: 里面的钢化程度与颜色说的是每一片，写进每一片；品种字样本身不进产品名称。**只认这几个字拼成的一截**——里面有别的字
#: （均质、Low-E、弯…）就整截不动、交给规则与模型的改写；还得是另起一截（前面有空白 / 换行）或「三玻两腔」这种开头，
#: 紧贴在最后一片后面的「12钢化中空」归 `_CATEGORY_TAIL_RE` 那一份
_DESC_TAIL_RE = _re.compile(r"(\s*)((?:[单双三四]玻)?(?:[单一双两二三]腔)?(?:中空|夹胶|夹层|半?钢化|超白|白玻|普白)+玻璃)\s*$")
#: 最后一片后面括着的「(暖边)」（同一份料单）：说的是中空层用暖边，不是最后那一片的工艺——写进每一个中空层
_WARM_TAIL_RE = _re.compile(r"\s*[(（]\s*暖边\s*[)）]\s*$")


def _desc_tail(text: str) -> tuple[str, str, str]:
    """拆出配置后面那截品种字样（`_DESC_TAIL_RE`）：回 (去掉之后的配置, 钢化程度, 颜色)；没有回 (原样, "", "")。"""
    m = _DESC_TAIL_RE.search(text)
    if not m or m.start(2) == 0:
        return text, "", ""
    tail = m.group(2)
    if not (m.group(1) or _re.match(r"[单双三四]玻", tail)):
        return text, "", ""
    head = text[:m.start()]
    if len(_split_top(head)) < 2:
        return text, "", ""            # 只有一片的「15mm超白钢化玻璃」不归这里
    temper = "半钢化" if "半钢" in tail else ("钢化" if "钢化" in tail else "")
    color = "超白" if "超白" in tail else ("白玻" if ("白玻" in tail or "普白" in tail) else "")
    return head.rstrip(), temper, color


def _warm_tail(text: str) -> tuple[str, bool]:
    """最后一片后面括着「(暖边)」、而配置里有中空层：拿掉它，回 (去掉之后的配置, True)；不是这样回 (原样, False)。"""
    m = _WARM_TAIL_RE.search(text)
    if not m:
        return text, False
    head = text[:m.start()]
    parts = _split_top(head)
    if len(parts) < 3 or not _GLASS_HEAD_RE.match(parts[-1]) or not any(_SPACER_HEAD_RE.match(p) for p in parts):
        return text, False
    return head, True


#: 膜面那一句里的面号（「膜面在室外看第二面和第四面」）
_FACE_NO = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8}
_FACE_IN_LINE_RE = _re.compile(r"第\s*([一二三四五六七八]|\d)\s*面")


def faces_from_outside(requirements: str) -> list[int]:
    """加工要求「膜面」那一行写明了从室外数第几面（「膜面在室外看第二面和第四面」）：回那几个面号；没写、或写的是
    「每个单片的外视第2面」（多层 Low-E 的缺省写法，说的是每一片自己的面、不是整块从外往里数）回空列表。"""
    for line in str(requirements or "").splitlines():
        if "膜面" not in line or "室外" not in line:
            continue
        if "单片" in line or "每片" in line or "每一片" in line:
            return []
        got = sorted({_FACE_NO.get(x) or int(x) for x in _FACE_IN_LINE_RE.findall(line.split("膜面", 1)[1])})
        return [f for f in got if f > 0]
    return []


def orient_by_faces(config: str, faces) -> tuple[str, bool]:
    """产品名称从室外往室内写（2026-10-27 用户拍板「程序按膜面倒」，比对组组8：料单写「12+12Ar+12L0W-E+12Ar+12L0W-E」，
    聊天说膜面在室外看第 2、4 面、超白片是室内片，员工写成镀膜片在前）。

    **只在一种情形动**：膜面写明了从室外数的面号（`faces_from_outside`）、镀膜片照原件的先后对不上这几个面、整串倒过来
    正好对上——第 N 面在从外往里数的第 (N+1)//2 片上。对得上、倒过来也对不上、认不出哪几片是玻璃、一片镀膜都没有的，一律照原样。
    数字、每一片写了什么一个字不动，只换先后。回 (配置, 倒没倒)。"""
    text = str(config or "")
    want = {(int(f) + 1) // 2 for f in faces or [] if int(f) > 0}
    if not want or not text:
        return text, False
    parts, seps = _split_top(text), _seps_top(text)
    panes = [i for i, p in enumerate(parts) if _GLASS_HEAD_RE.match(p) and not _is_film(p)]
    n = len(panes)
    coated = {k + 1 for k, i in enumerate(panes) if _COATING_TOKEN_RE.search(parts[i])}
    if n < 2 or not coated or max(want) > n or len(coated) != len(want) or coated == want:
        return text, False
    if {n + 1 - c for c in coated} != want:
        return text, False
    parts = [p.strip() for p in reversed(parts)]
    seps = list(reversed(seps))
    joined = parts[0]
    for sep, part in zip(seps, parts[1:]):
        joined += sep + part
    return joined, True


def lowe_face(config: str) -> int | None:
    """产品名称里只有一片镀膜（Low-E）时，膜朝中空层的那一面从室外数是第几面（每片玻璃两个面，产品名称从室外往室内写）。
    算不出（没有镀膜、几片都镀膜、镀膜那一片两边都是 / 都不是中空层、认不出哪几层是玻璃）回 None。

    2026-10-28 比对组组9：「8超白+1.9PVB+8超白双银Low-E+16A+15超白」，Low-E 在夹胶的里片、朝着中空层，员工合同写
    「膜面在室外看第四面」；规则里的缺省「单层 Low-E 在室外看第二面」只对镀膜在最外那一片的成立
    （双银膜是软膜，只能朝中空层，夹进胶片里那一面不行）。"""
    parts = [_norm_config(p).strip() for p in _split_top(layer_text(str(config or "")))]
    if len(parts) < 3:
        return None
    kinds = []
    for part in parts:
        if _is_spacer(part):
            kinds.append("gap")
        elif _is_film(part):
            kinds.append("film")
        elif _NUM_RE.search(part):
            kinds.append("pane")
        else:
            return None
    panes = [i for i, k in enumerate(kinds) if k == "pane"]
    coated = [i for i in panes if _COATING_TOKEN_RE.search(parts[i])]
    if len(coated) != 1:
        return None
    i = coated[0]
    k = panes.index(i) + 1
    inner = i + 1 < len(kinds) and kinds[i + 1] == "gap"
    outer = i > 0 and kinds[i - 1] == "gap"
    if inner and not outer:
        return 2 * k
    if outer and not inner:
        return 2 * k - 1
    return None


def category_temper(config: str) -> str:
    """配置末尾品种字样前面的钢化程度（「…+12钢化夹胶中空」回「钢化」）；没有回空串。"""
    m = _CATEGORY_TAIL_RE.search(layer_text(str(config or "")))
    if not m:
        return ""
    parts = _split_top(layer_text(str(config or "")))
    last = parts[-1] if parts else ""
    # 只认「最后一项是一片玻璃 + 这串字样」：「6+12A+6钢化中空」「…+12钢化夹胶中空」；整串只有品种字样的不算
    return m.group(1) if len(parts) > 1 and _GLASS_HEAD_RE.match(last) else ""


def canonical_config(config: str, context: str = "", *, temper: str = "", film_color: str = "",
                     pane_temper: str = "", glass_color: str = "", unread: list | None = None,
                     words=None, spell=None) -> tuple[str, list[str]]:
    """产品名称（玻璃配置）里**程序写得准**的那几样，由程序写（2026-10-23 用户：「为什么过了这么久还是做不到
    每次在产品名字里补上 mm」）。回 (写好的配置, 按本厂缺省补了什么)。

    真跑查出来的病根：补「mm」原先全靠模型的改写，而模型的改写要过 `_config_safe` 那道闸——它顺手多写了原件
    没有的「钢化」（规则 8 的格式里有「钢化程度」），整条被拒、**照原文印**，「mm」跟着一起丢了（组7 真跑 9 遍 9 遍如此）。
    这里写的都是不用猜的：
    - 玻璃那一片的厚度后面补「mm」（「厘」「毫米」写成「mm」）——随包规则「玻璃配置写全称」第一条，每家厂都一样；
      厚度后面紧跟字母的（「5G」「6C」）是各家自己的记法，不动、交给规则；
    - 结尾的单字「钢」写成「钢化」（同一条随包规则；一片里有两个「钢」的「半钢弯钢」这类交给规则）；
    - 整个配置末尾的「（全超白）」= 每一片都是超白，写进每一片（没写颜色的那几片）；
    - 一片里膜系紧跟在钢化程度后面的（「半钢化双银Low-E」）挪到钢化程度前面（`_coating_before_temper`）；
    - 本厂「AI 规矩」里「产品名称没写时」那两条程序规则（`program.config_defaults`，每家厂自己能看、能改、能关）：
      夹胶 / 中空玻璃**一片都没写**钢化程度、原件也没说不钢化的，每一片写 `temper`；胶片没写颜色、原件也没说是什么颜色的，
      括号里写 `film_color`。2026-10-23 用户：放在本厂资料里「换了一个厂规则换了但这个没法换了」，所以放进规则库。
    - 第三样 `glass_color`（2026-10-25 用户：「当产品名称里面没有提到普白和超白的时候，行业默认是超白，“超白”写在mm后面，
      这条规则优先级很高，不算瞎编而是查缺补漏」）：玻璃那几片**一片都没写**颜色（超白 / 白玻 / 茶 / 灰…这些字一个都没有、
      末尾也没有「（全超白）」「双白玻」）、原件说明里也没说是普白的，每一片的「mm」后面写它（「8mm超白Low-E钢化」）。
      有一片写了颜色就一片都不补（另一片照写了的那一片写，那是规则 8 交给模型的事）。
    - 层与层之间写成「-」的写成「+」、抄成「low*e」的写回「low-e」（`layer_text`）。2026-10-24 用户：「所有产品名的
      格式都是...+...+...，一定是单数个项的相加，所有单数项都要加mm，比如第一项第三项第五项」——单数项是玻璃、
      双数项是胶片或中空层；下面补 mm 的正是认成玻璃的那几项。两片玻璃挨着、缺了中间那层胶片的（「8low*e+8夹胶」），
      程序不补（胶片厚度、种类不由程序猜），交给规则与模型的改写，那道闸收得下原件写了厚度的那一层（`_added_films`）。
    - 膜面记号「#2」不写进产品名称（`_FACE_MARK_RE`）、中空层的「AR」写「Ar」（2026-11-01 比对组组10）。
    - 2026-11-14 用户拍板写死的两样：层与层之间的「/」写「+」、把夹层几片括在一起的括号去掉（都在 `layer_text`，
      原先括号整组当一片、只有括号外最后一片补上 mm）；产品名称里不写彩釉、烤漆、丝印和膜系号（`_strip_name_extras`）。
    - `words`：本厂「AI 规矩」里「产品名称的本厂写法」那几条（`program_more.config_words`，锦绣前程：厚度后面的「C」写「超白」、
      「黑色铝条」写「黑铝」），在别的几样之前换（换成「6超白」之后照常补 mm）。
    - `spell`：术语库认得的膜系号写成它是哪一种镀膜（见 `_strip_name_extras`；`_defaults` 给，没有就照旧只写「Low-E」）。
    数字、层数、片与片的先后、括号里原有的字一个不动。认不出是哪一片的（不以数字开头）原样留着；
    `unread` 给了列表的，认不出的那几截记进去（`unreadable_layers`）。
    """
    text = layer_text(str(config or "").strip())
    if words:
        from bll.rules.program_more import apply_words

        text = apply_words(text, words)
    start = text                      # 认不出、整串不动的那一条路照它交回（只再拿掉彩釉与膜系号）
    if not text:
        return text, []
    notes: list[str] = []
    all_color = ""
    m = _ALL_COLOR_RE.search(text)
    if m and m.start() > 0:
        all_color = "超白" if m.group(1) == "超白" else "白玻"
        text = text[:m.start()].rstrip()
    # 另起一截的品种字样（「…(暖边)\n三玻两腔中空钢化超白玻璃」，2026-10-27 比对组组8）：钢化程度、颜色写进每一片，字样拿掉
    text, desc_temper, desc_color = _desc_tail(text)
    pane_temper = pane_temper or desc_temper
    all_color = all_color or desc_color
    # 最后一片后面的「(暖边)」写进每一个中空层（同一份料单，员工写「12Ar暖边(结)」两层都有）
    text, warm_all = _warm_tail(text)
    # 末尾「钢化夹胶中空」这种品种字样：钢化程度写进没写的每一片，品种字样拿掉（2026-10-24 订单组1，员工三片都写钢化）
    cat = category_temper(text)
    if cat:
        text = text[:_CATEGORY_TAIL_RE.search(text).start(2)].rstrip()
        pane_temper = pane_temper or cat
    parts, seps = _split_top(text), _seps_top(text)
    if cat and not all_color and len(parts) > 1:
        # 「12+12AR+12超白钢化中空玻璃」：末尾品种字样前面那一片只写了颜色和钢化程度、别的玻璃一片都没写颜色的，
        # 那个颜色说的是整块玻璃（2026-11-01 比对组组10，员工合同「12mm超白钢化+12Ar(结）+12mm超白钢化」），写进每一片
        lm = _COLOR_ONLY_TAIL_RE.match(parts[-1])
        others = [p for p in parts[:-1] if _GLASS_HEAD_RE.match(p) and not _is_film(p) and not _is_spacer(p)]
        if lm and others and not any(_GLASS_COLOR_RE.search(p[_GLASS_HEAD_RE.match(p).end():]) for p in others):
            all_color = lm.group(1)
    if not all_color and len(parts) > 1:
        # 「15+pvb+15双超白钢化夹胶」「8+pvb+8+16A黑铝+12全超白钢化夹胶中空」（2026-11-05 比对组组11，员工合同每一片都写超白）：
        # 写在最后一片后面的「双超白」「全超白」说的是每一片的颜色（行业通用的写法：双 = 两片都是，全 = 每一片都是），
        # 写进每一片、最后那一片后面不留；跟着它的钢化程度照「品种字样」那样写进每一片（夹胶两片一片写了、另一片照写）
        sm = _SPREAD_COLOR_RE.search(parts[-1])
        glass_n = sum(1 for p in parts if _GLASS_HEAD_RE.match(p) and not _is_film(p) and not _is_spacer(p))
        if sm and _GLASS_HEAD_RE.match(parts[-1]) and glass_n >= 2 and (sm.group(1) == "全" or glass_n == 2):
            all_color = "超白" if sm.group(2) == "超白" else "白玻"
            tail_temper = sm.group(3) or ""
            parts[-1] = parts[-1][:sm.start()].rstrip()
            if tail_temper:
                pane_temper = pane_temper or ("半钢化" if "半" in tail_temper else "钢化")
    # CAD 图纸上的钢化代号（「HS8」「TP15mm厚」，2026-10-28 比对组组9）：HS = 半钢化、TP / FT = 钢化，代号拿掉、
    # 厚度照常补 mm、钢化程度写在这一片末尾；最后一片后面的「中空夹层超白玻璃」是整块玻璃的品种与颜色（同「（全超白）」）
    code_temper: dict[int, str] = {}
    if len(parts) > 1:
        for i, p in enumerate(parts):
            cm = _TEMPER_CODE_HEAD_RE.match(p)
            if cm:
                code_temper[i] = "半钢化" if cm.group(2).upper() == "HS" else "钢化"
                parts[i] = cm.group(1) + cm.group(3) + (cm.group(4) or "") + cm.group(5)
        if code_temper:
            last = parts[-1]
            sm = _ALL_SUFFIX_RE.search(last)
            if sm and sm.start() > 0 and _GLASS_HEAD_RE.match(last):
                if sm.group(1):
                    all_color = all_color or sm.group(1)
                parts[-1] = last[:sm.start()].rstrip()
            notes.append("图纸上的钢化代号照写成钢化程度：" + "、".join(
                f"{_TEMPER_CODE_NAME.get(t, t)}" for t in dict.fromkeys(code_temper.values())))
    # 胶片写成小写的（图纸上「1.9pvb」，2026-10-28 比对组组9）：字母写大写，认成胶片（原先认不出、整串不动）
    parts = [_FILM_CASE_RE.sub(lambda fm: fm.group(0).upper(), p) if _is_film(_norm_config(p)) else p for p in parts]
    parts = [_strip_name_extras(_FACE_MARK_RE.sub("", p), spell) for p in parts]
    kinds = []
    for p in parts:
        if _OTHER_SEP_RE.search(p):
            kinds.append("other")         # 「10*2」这种用「*」「×」连着写的一整串：程序认不出哪一片，不动
        elif _is_film(p):
            kinds.append("film")
        elif _is_spacer(p):
            kinds.append("spacer")
        elif _GLASS_HEAD_RE.match(p):
            kinds.append("glass")
        else:
            kinds.append("other")
    # 认不出的只是两片玻璃中间那一层（「…+8超白钢化均质+125R+12超白钢化均质」，2026-11-01 比对组组10）：单数项全是
    # 认得出的玻璃，每一片照常补 mm、写钢化颜色，认不出的那一层原样留着（`unread` 照记、缺漏确认窗照问）。
    # 2026-11-01 用户：「为什么12后面的mm依然加不上？」——原先这种也整串不动，三片玻璃一片都没补
    between = (len(parts) % 2 == 1
               and all(k == "glass" for k in kinds[0::2])
               and any(k == "other" for k in kinds[1::2]))
    if unread is not None:
        unread.extend(p.strip() for p, k in zip(parts, kinds) if k == "other" and p.strip())
    if "other" in kinds and not between:
        # 有一片是程序认不出的写法（「6C双银Low-E钢」「5G」「10*2」）：整串不动——只改一半，一组里一片写了 mm、
        # 一片没写，比不改还难看。这种交给规则与模型的改写（`apply_config_names` 那道闸照旧）
        return _strip_all_extras(start, spell), []
    out = [_AR_CASE_RE.sub(r"\1Ar", p) if k == "spacer" else p for p, k in zip(parts, kinds)]
    if warm_all:
        for i, (p, kind) in enumerate(zip(parts, kinds)):
            head = _SPACER_HEAD_RE.match(p) if kind == "spacer" else None
            if head and not any(w in p for w in ("暖边", "铝", "间隔条")):
                out[i] = p[:head.end()] + "暖边" + p[head.end():]
    said = f"{context}\n{config}"
    # 本厂缺省的玻璃颜色只在「一片都没写颜色」时补：有一片写了（含末尾「（全超白）」「双白玻」这种一次说几片的）就一片都不补，
    # 原件说明里明说普白的也不补（`_PLAIN_GLASS_SAID_RE`）——那不是缺，是写了
    color_said = bool(all_color) or bool(_BOTH_COLOR_RE.search(_norm_config(text))) or any(
        _GLASS_COLOR_RE.search(p[_GLASS_HEAD_RE.match(p).end():])
        for p, kind in zip(parts, kinds) if kind == "glass")
    fill_color = glass_color if (glass_color and not color_said and not _PLAIN_GLASS_SAID_RE.search(said)) else ""
    for i, (p, kind) in enumerate(zip(parts, kinds)):
        if kind != "glass":
            continue
        g = _GLASS_HEAD_RE.match(p)
        lead, num, rest = g.group(1), g.group(2), p[g.end():]
        color = all_color if all_color and not _GLASS_COLOR_RE.search(rest) else fill_color
        layer = f"{lead}{num}mm{color}{rest}"
        if layer.endswith("钢") and layer.count("钢") == 1:
            layer += "化"
        if i in code_temper and "钢" not in layer:
            at = layer.find("均质")
            layer = layer[:at] + code_temper[i] + layer[at:] if at >= 0 else layer + code_temper[i]
        if pane_temper and "钢" not in layer:
            at = layer.find("均质")
            layer = layer[:at] + pane_temper + layer[at:] if at >= 0 else layer + pane_temper
        out[i] = pane_order(layer)
    glass_i = [i for i, k in enumerate(kinds) if k == "glass"]
    # 认不出的那一层夹在两片玻璃中间（`between`）：它不是一片玻璃，但这块玻璃照样是夹胶 / 中空
    panes = [i for i, k in enumerate(kinds) if k == "glass" or (k == "other" and not between)]
    built = any(k in ("film", "spacer") or (k == "other" and between) for k in kinds)
    if fill_color and glass_i:
        notes.append(f"玻璃颜色原件没写，每一片按本厂缺省写「{fill_color}」")
    # 「一片都没写」看的是每一片（「6C双银Low-E钢」这种程序不改写的也算一片），有一片写了就不补
    # 有一片是程序认不出的写法（「6C…」「10*2」）时不补：补不全，一组里一片写了钢化、一片没写，比不补还糟
    if (temper and built and glass_i and len(glass_i) == len(panes) and not any("钢" in out[i] for i in panes)
            and not _TEMPER_NEG_RE.search(said)):
        for i in glass_i:
            layer = out[i]
            at = layer.find("均质")
            out[i] = layer[:at] + temper + layer[at:] if at >= 0 else layer + temper
        notes.append(f"钢化程度原件没写，每一片按本厂缺省写「{temper}」")
    if film_color and not _FILM_COLOR_SAID_RE.search(said):
        added = False
        for i, kind in enumerate(kinds):
            if kind == "film" and _FILM_PLAIN_RE.match(out[i]):
                out[i] = out[i].rstrip() + f"({film_color})" + out[i][len(out[i].rstrip()):]
                added = True
        if added:
            notes.append(f"胶片颜色原件没写，按本厂缺省写「{film_color}」")
    joined = out[0]
    for sep, part in zip(seps, out[1:]):
        joined += sep + part
    return joined, notes


def unreadable_layers(config: str) -> list[str]:
    """产品名称里程序认不出是哪一层的那几截（2026-11-01 比对组组10「…+125R+…」：中空层写成了「125R」，
    不是「数字 + A / Ar」，也不是一片玻璃）。全认得出回空列表。只看写法，不猜它本来想写什么。"""
    got: list[str] = []
    canonical_config(config, unread=got)
    return got


def has_gap_layer(config: str) -> bool:
    """产品名称里有一层是中空层（「16A」「12Ar」「16A黑铝(结)」）。只看片与片之间切开的那几层，「8A级」这种不算。"""
    return any(_is_spacer(_norm_config(p)) for p in _split_top(layer_text(str(config or ""))))


#: 三玻两腔、四玻三腔这类叫法（片数 → 字）
_CN_COUNT = {2: "两", 3: "三", 4: "四", 5: "五"}


#: 夹胶 / 夹层的字样：整块玻璃里只要有一处写着，两片玻璃中间认不出的那一层就可能是胶片，不当中空层数
_LAMINATE_WORD_RE = _re.compile(r"夹胶|夹层|胶片|PVB|SGP|EVA")


def _cavity_like(parts: list[str]) -> set[int]:
    """两片玻璃中间认不出的那一层，在数「几玻几腔」时当中空层的那几个下标（2026-11-02 比对组组10「…+8超白钢化均质+125R+
    12超白钢化均质」：员工合同写「12Ar（结）」，加工要求写「三玻两腔的玻璃均质处理」）。三样都成立才当：
    - 单数项全是认得出的玻璃、认不出的那一层夹在两片中间，而且不是「10*2」这种几片连着写的；
    - 整块玻璃一个胶片、夹胶的字样都没有（有的话那一层可能是胶片，两片就成了一组）；
    - 另有一层认得出的中空层（「15AR」）——这是一块中空玻璃，两片玻璃中间不是胶片就只能是中空层。
    只为数片数与腔数；那一层写的是什么照旧不猜（产品名称照原样印、缺漏确认窗照旧问）。"""
    if len(parts) % 2 != 1 or len(parts) < 3:
        return set()
    if any(_LAMINATE_WORD_RE.search(p) or _FILM_COLOR_ONLY_RE.match(p) for p in parts):
        return set()
    if not all(_GLASS_HEAD_RE.match(p) for p in parts[0::2]):
        return set()
    known_gap, unknown = [], []
    for i in range(1, len(parts), 2):
        p = parts[i]
        if _is_spacer(p):
            known_gap.append(i)
        elif _GLASS_HEAD_RE.match(p) or _is_film(p) or _OTHER_SEP_RE.search(p):
            # 两片中间那一层写得像一片玻璃（「6+0.76+6+12A+6」里只写了胶片厚度的「0.76」）、像胶片、几片连写：
            # 「玻璃、夹层、玻璃」一片隔一层的样子不成立，不数
            return set()
        else:
            unknown.append(i)
    if not known_gap or not unknown:
        return set()
    return set(unknown)


def split_panes(config: str) -> tuple[list[str], list[int]] | None:
    """产品名称（程序写好的那一份）按括号外的「+」切开（`layer_text` 之后，各项原样），与其中是一片玻璃的那几项的下标
    （从室外往室内）；有一层认不出、没有一片玻璃回 None。两片玻璃中间认不出的那一层在中空玻璃里当中空层（`_cavity_like`）。
    `glass_layers` 与录 ERP 时插工序字样（`bll/erp_api/processes.py`）同用这一份判法。"""
    raw = _split_top(layer_text(str(config or "")))
    parts = [_norm_config(p).strip() for p in raw]
    cavities = _cavity_like(parts)
    panes: list[int] = []
    for i, part in enumerate(parts):
        if not part:
            return None
        if i in cavities or _is_film(part) or _is_spacer(part):
            continue
        if not _GLASS_HEAD_RE.match(part):
            return None
        panes.append(i)
    return (raw, panes) if panes else None


def glass_layers(config: str) -> list[dict] | None:
    """产品名称（程序写好的那一份）里每一片玻璃：{"thick": 厚度原文, "soaked": 做不做均质, "temper": 钢化 / 半钢化 / 空,
    "coated": 这一片写着 Low-E / 镀膜 / 几银}；另回不了的（有一层认不出、没有一片玻璃）回 None。只读写法，不改。
    两片玻璃中间认不出的那一层在中空玻璃里当中空层（`_cavity_like`），不算认不出。"""
    got = split_panes(config)
    if got is None:
        return None
    raw, panes = got
    out: list[dict] = []
    for i in panes:
        part = _norm_config(raw[i]).strip()
        g = _GLASS_HEAD_RE.match(part)
        temper = "半钢化" if "半钢" in part else ("钢化" if "钢" in part else "")
        out.append({"thick": g.group(2), "soaked": "均质" in part, "temper": temper,
                    "coated": bool(_COATING_TOKEN_RE.search(part))})
    return out


def structure_label(config: str) -> str:
    """几片几腔的叫法：三片玻璃两个中空层、中间没有胶片的写「三玻两腔」（四片三腔同理）；两片的、带夹胶的回空串
    （没有样本，不替人起名）。认不出回空串。"""
    parts = [_norm_config(p).strip() for p in _split_top(layer_text(str(config or "")))]
    if not parts or any(not p for p in parts):
        return ""
    gaps = sum(1 for p in parts if _is_spacer(p)) + len(_cavity_like(parts))
    films = sum(1 for p in parts if _is_film(p))
    panes = glass_layers(config)
    if panes is None or films or len(panes) < 3 or gaps != len(panes) - 1:
        return ""
    if len(panes) not in _CN_COUNT or gaps not in _CN_COUNT:
        return ""
    return f"{_CN_COUNT[len(panes)]}玻{_CN_COUNT[gaps]}腔"


def heat_soak_text(configs) -> str:
    """加工要求「均质：」那一行冒号后面写什么（2026-11-01 比对组组10），按产品名称（程序写好的那一份）算：
    - 几种产品里只有一种做均质、而且它每一片都做：写这一种是什么玻璃——「三玻两腔的玻璃均质处理」（几片几腔的叫法
      在这一单里只有它一种才用；员工合同就这么写）；
    - 别的：做均质的那几片的厚度——「10mm全钢化做均质处理」（2026-10-13 ALA 一单员工合同的写法）。
    一种都没做、有一种认不出、做均质的有一片不是全钢化（半钢化均质这种）回空串：照模型写的，不由程序写。"""
    infos = []
    for cfg in dict.fromkeys(str(c or "").strip() for c in configs if str(c or "").strip()):
        panes = glass_layers(cfg)
        if panes is None:
            return ""
        infos.append((cfg, panes))
    soaked = [(c, p) for c, p in infos if any(x["soaked"] for x in p)]
    if not soaked:
        return ""
    if any(x["soaked"] and x["temper"] != "钢化" for _c, p in soaked for x in p):
        return ""
    if len(soaked) == 1 and len(infos) > 1 and all(x["soaked"] for x in soaked[0][1]):
        label = structure_label(soaked[0][0])
        if label and sum(1 for c, _p in infos if structure_label(c) == label) == 1:
            return f"{label}的玻璃均质处理"
    thick = list(dict.fromkeys(f"{x['thick']}mm" for _c, p in soaked for x in p if x["soaked"]))
    return "、".join(thick) + "全钢化做均质处理"


def _defaults(program_rules=None, context: str = "") -> dict:
    """这一次挑上的程序规则里产品名称的那几样缺省（钢化程度 / 胶片颜色 / 玻璃颜色；没有就是都不补）。

    `context`（整份原文）给了的，另带术语库的两样（2026-12-05，`bll/terms/library.py`，用户拍板「程序把代号写成全称」）：
    `term_words(配置)` = 这一串配置里厚度后面的代号怎么写（认得出是哪家的写法才有：「6CH」→「6超白」）；
    `spell(一片)` = 认得的膜系号写成它是哪一种镀膜。术语库读不出、原文没给就是没有这两样，照旧。"""
    from bll.rules.program import config_defaults

    out = config_defaults(program_rules)
    if str(context or "").strip():
        try:
            from bll.terms.library import library

            lib = library()
            out["term_words"] = lambda config: lib.config_words(context, config)
            out["spell"] = lambda piece: lib.spell_coats(piece, context)
        except Exception:  # noqa: BLE001 - 术语库出错只是少认几个代号
            pass
    return out


def _words_for(defaults: dict, config: str) -> list:
    """这一串配置用的「厚度后面的代号怎么写」：术语库认得出是那家写法的那几条在前（那份单据自己的写法），
    本厂「产品名称的本厂写法」那几条在后——前面换过了（「6白玻」），后面那条（厚度后面的 C）就不再对得上。"""
    fn = defaults.get("term_words")
    try:
        mine = list(fn(config)) if fn else []
    except Exception:  # noqa: BLE001
        mine = []
    return mine + list(defaults.get("words") or [])


def _drop_unsupported_parens(dst: str, src: str, context: str) -> tuple[str, list[str]]:
    """去掉改写里原件、原文里都找不到的括号说明。回 (去掉之后的写法, 去掉了哪几截)。"""
    s, ctx = _norm_config(src), _norm_config(context)
    dropped: list[str] = []

    def keep(m: _re.Match) -> str:
        inner = m.group(1)
        if _norm_config(inner) in set(_PAREN_RE.findall(s)):
            return m.group(0)
        if _norm_config(inner).strip() == "结" and not structural_said(ctx):
            dropped.append(inner)       # 中空层的「(结)」是用结构胶合片：原文里有个「结」字（「结算面积」）不算说了
            return ""
        for run in _CJK_RUN_RE.findall(_norm_config(inner)):
            if run not in ctx and run not in s:
                dropped.append(inner)
                return ""
        return m.group(0)

    return _ANY_PAREN_RE.sub(keep, dst), dropped


def _drop_unsupported_colors(dst: str, src: str) -> tuple[str, list[str]]:
    """去掉改写里原件配置一片都没写过的玻璃颜色（「超白」「白玻」）。回 (去掉之后的写法, 去掉了哪几个)。"""
    s = _norm_config(src)
    said = {c for c in (_color(x) for x in _SEP_RE.split(s)) if c}
    m = _BOTH_COLOR_RE.search(s)
    if m:
        said.add("超白" if m.group(1) == "超白" else "白玻")
    if _ALL_COLOR_RE.search(str(src or "")):
        said.add("超白" if "超白" in str(src) else "白玻")
    dropped: list[str] = []
    out = str(dst or "")
    for word in ("超白", "白玻"):
        if word in out and word not in said:
            out = out.replace(word, "")
            dropped.append(word)
    return out, dropped


#: 镀膜是几银：只认原配置那一串自己写着的（下面 `_drop_unsaid_silver`）。「无银」不在里面——「超级节能膜」照拍板写成「无银Low-e」
_SILVER_WORDS = ("单银", "双银", "三银")


def _drop_unsaid_silver(dst: str, src: str) -> tuple[str, list[str]]:
    """去掉改写里原配置那一串没写过的「单银 / 双银 / 三银」。回 (去掉之后的写法, 去掉了哪几个)。

    2026-11-24 翻存档：订单组1 原件的配置是「8low*e+8夹胶-12Ar-12钢化夹胶中空」，另一句聊天说「用信义单银80」（那是膜系，
    写在加工要求里）。10 遍里 2 遍模型把「单银」带进了产品名称（「8mm超白单银Low-E钢化…」），员工那份是「Low-e」；
    组9 的配置那一串自己写着「8双银高透」，员工也写「双银Low-E」——几银进不进产品名称，看的是配置那一串自己写没写。
    模型带不带看运气，所以由程序定：配置里没写的去掉（随包规则「只给了膜系号、没说几银的，只写 Low-E」同一个意思）。"""
    dropped: list[str] = []
    out = str(dst or "")
    for word in _SILVER_WORDS:
        if word in out and word not in str(src or ""):
            out = out.replace(word, "")
            dropped.append(word)
    return out, dropped


def apply_config_names(rows: list[dict], answer, *, cfg: dict | None = None,
                       context: str = "", defaults: dict | None = None) -> tuple[int, list[str]]:
    """把模型交回的「原文 → 写成」用到逐片行上（**就地改** `rows`）。返回 (改了几种写法, 要说给人听的那几句)。

    两道闸任一道过了就收：只多出 `allowed_inserts` 那几个字（老的那道，两边去掉那几个字后逐字相同）；
    或者 `_config_safe`——数字、层数、每一片的钢化程度 / 颜色 / 弯 / 均质 / 镀膜 / 间隔条、字母都没动
    （2026-10-16，见 `_config_safe`）。`context`：原件的全文，新加的括号说明（「（透明）」）要在里面找得到。

    **比的是程序写好的那一份**（`canonical_config`，2026-10-23）：补「mm」、「（全超白）」写进每一片、本厂规则
    里配了的钢化程度与胶片颜色由程序先写好，模型的改写拿去和它比；过不了闸、没交回、交回的不是列表，**印的也是
    程序写好的那一份**，不再是一个字没动的原文——原先过不了闸就照原文印，「mm」跟着整条改写一起丢了。
    `defaults`：本厂那几样缺省（`program.config_defaults` 给的；不给就是不补）。
    """
    inserts = allowed_inserts(cfg)
    defaults = _defaults(context=context) if defaults is None else defaults
    temper, film = str(defaults.get("temper") or ""), str(defaults.get("film_color") or "")
    glass = str(defaults.get("glass_color") or "")
    said_defaults: list[str] = []

    def canon(text: str) -> str:
        got, notes = canonical_config(text, context, temper=temper, film_color=film, glass_color=glass,
                                      words=_words_for(defaults, text), spell=defaults.get("spell"))
        said_defaults.extend(n for n in notes if n not in said_defaults)
        return got

    # 本厂缺省补的那一截括号（「(透明)」）算原文说过的：模型照本厂规则自己写了，括号那道闸不该拦
    said_by_default = f"\n({film})" if film else ""

    def vet(src: str, dst: str, base: str, curved: bool) -> str:
        """模型没写本厂缺省（由程序补）：跟不带缺省的那一份比；写了：跟带缺省的那一份比。"""
        bare = canonical_config(src, context)[0]
        # 本厂缺省的胶片颜色（「(透明)」）模型自己写了，括号那道闸不拦——程序写不出全称的原件（「HS8+1.9pvb+…」，
        # 2026-10-28 比对组组9）`bare` 与 `base` 一样、下面那一次比不到，所以这一次就带上
        why = _config_safe(bare, dst, context + said_by_default, curved=curved, original=src)
        if why and bare != base and not _config_safe(base, dst, context + said_by_default,
                                                     curved=curved, original=src):
            return ""
        return why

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
        # 几银只认原配置那一串自己写着的：另一句膜系里的「单银」模型带进来的去掉（2026-11-24，`_drop_unsaid_silver`）
        # 术语库认得的膜系号由程序写成了几银（`canon`，2026-12-05）：那也算配置自己说了的，不当成模型带进来的去掉
        dst, unsaid = _drop_unsaid_silver(dst, f"{src}\n{canon(src)}" if src else src)
        if unsaid:
            rejected.append(f"玻璃配置「{dst}」：原配置里没写的「{'、'.join(unsaid)}」去掉了")
        if not src or not dst or src == dst:
            continue
        # 原件末尾「钢化夹胶中空」这种品种字样的钢化程度说的是每一片：模型的改写里没写的那几片由程序补上再比
        # （2026-10-24 订单组1：模型写成「…+8mm+12Ar+12mm钢化」，只有最后一片写了钢化）
        cat = category_temper(src)
        if cat:
            dst = canonical_config(dst, context, pane_temper=cat)[0]
        base = canon(src)
        if _skeleton(src, inserts) != _skeleton(dst, inserts) and dst != base:
            why = vet(src, dst, base, curved)
            # 括号里添了原件没有的（「(透明)」「(结)」）：只去掉那一截再比一次（2026-10-24 订单组1：模型照规则补了 mm、
            # 胶片层、钢化，又在中空层添了原件没提结构胶的「(结)」，原先整条改写跟着那一截一起丢了）
            if why.startswith("括号里添了") or why == "改了弯、均质、间隔条这类工艺":
                dst2, dropped = _drop_unsupported_parens(dst, src, context + said_by_default)
                if dropped and not vet(src, dst2, base, curved):
                    rejected.append(f"玻璃配置「{dst2}」：括号里原件没有的「{'、'.join(dropped)}」去掉了")
                    dst, why = dst2, ""
            elif why == "添了原文里没有的玻璃颜色":
                # 只去掉原件配置里没有的那个颜色再比一次（2026-10-24 订单组1：模型照规则补对了 mm、胶片层、钢化，
                # 又给原件没写颜色的两片写了「白玻」）
                dst2, dropped = _drop_unsupported_colors(dst, layer_text(src))
                if dropped and not vet(src, dst2, base, curved):
                    rejected.append(f"玻璃配置「{dst2}」：原件没写的颜色「{'、'.join(dropped)}」去掉了")
                    dst, why = dst2, ""
            if why:
                rejected.append(f"玻璃配置「{src}」写成「{dst}」{why}，没采用，照原件写成「{base}」")
                continue
        mapping[(src, curved)] = canon(dst)
    used: set[str] = set()
    marked: dict[str, str] = {}
    for row in rows:
        cur = str(row.get("product_config") or "")
        key = (cur, bool(row.get("curved")))
        new = mapping.get(key)
        if new:
            used.add(key[0] + (CURVED_MARK if key[1] else ""))
            row["product_config"] = new
        elif cur:
            row["product_config"] = canon(cur)
        # 原件写了结构胶 / 透明胶片的，(结) / (透明) 由程序补（规则 8 那两条模型常漏，2026-10-19 比对组组5、组6）
        fixed, added = source_marks(str(row.get("product_config") or ""), context)
        if added:
            marked[fixed] = "、".join(dict.fromkeys(added))
            row["product_config"] = fixed
    for fixed, what in marked.items():
        rejected.append(f"玻璃配置「{fixed}」：原件写了结构胶 / 透明胶片 / 暖边，{what} 由程序补的")
    rejected.extend(said_defaults)
    return len(used), rejected
