"""Excel 表格「哪一列、哪一行、哪一格是什么」只此一处：模型认、程序照它取数并自检，同一种表头只问一次（2026-12-15）。

由来
----
用户 2026-12-15：「宽和高的这些表头现在是为什么不让模型读？这些东西模型一定是读的明白语义的，就不用管词语对应了」。
原先程序读客户料单按一张词表找列，每碰上一种新写法就往词表里加一个词。第一笔（900fecce）换了解析入库与整理，第二笔（453896ec）
换了核对框、合同逐片、备注回填、报价、整理页料单表，客户料单的词表删了。同日第三笔，用户：「其实能让模型判的，就让模型判，
语义理解的部分模型绝对比程序优秀，只是算数方面要程序。」——厂里自己开的逐片表（`parsers/piece_table` 那套列名词表与合计 / 分组 /
附加计费 / 定金 / 没写宽高的行那几套词、`check_rules.yaml` 的 `unsized_rows` 一整段）、合同（`parsers/xls_contract` 的标签词）
也一并交给模型认，词表删了。用户拍板（问过，别再问）：**分步，先 Excel**（PDF、图片、图纸里读出的表是第二步）；**没见过的也问**：
合同逐片、按订单文件夹报价碰上没记过的表头也问一次、记下来（扫描件抄字照旧不叫模型）。

怎么读（`read_material`）
------------------------
-1. **自家导出的单据自带读法**（2026-12-16 用户选「导出时自带读法」）：合同 / 订单 / 对账单 / 外协单导出时把这两问的标准答案写进
   文件属性（`bll/formats/own_reading`），核得上就照它读（下面第 2～5 步照旧跑），不问模型、不记表头；核不上照旧往下走。
0. 知识库「单据格式」认得出的（`parsers/format_sheet`，厂里自己写的读法）照它读，过了自检就用（`_fixed`）。
1. **认表**（哪一列是什么，同一种表头只问一次）：每张表前 30 行里有一行（或上下两行合起来）逐字是记过的表头，照记下的列读
   （`_recall`）；没记过的问一次模型（`COLUMNS_PROMPT`：每张表前 30 行、一格最多 40 个字；模型只说表头在第几行、每一样那一列的
   表头原文，不抄数、不算，铁律 1）。早先拍过板的口径写进提示词当规矩：合同价与实际价 / 客户价并排取合同价（10-19 用户 5A）、
   写着玻璃类别的「部位」不当编号（组10）、只写长的长当高、半径只认弯钢的。缺省问法 `ask_model`（零联网的测试换成替身
   `tests/probes_column_map`）。
2. **照列定位**（`_locate`）：列名要逐字在表头里（去空白比，两行表头合成一行看）；宽、高可以是几列（「宽1」「宽2」，取最大的）。
   是数的那几列六成以上得是数（`_numeric`）：宽高不过这一张不照做，别的列不过当没认出这一列，整列空着的当没有。同一个表头在别的
   工作表上也有的一并读；自己没有表头、接在一张读成了的表后面的工作表照那张的列接着读、并进那一张（2026-12-07 用户第 10 条
   「多工作表的单据要读全」）。
3. **认行**（`bll/formats/table_rows`，每份问一次）：整张表交给模型，模型说哪几行不是一片玻璃、是什么（分组、小计、合计、附加计费、
   定金余款、备注、没写全宽高的玻璃、尺寸档、合同抬头……）、哪一格是什么；程序核它指的格子、照它取数。问不成只读宽高写成数的行，
   照实说有几行没认出是什么（`warnings`）。模型说「不做了」的行（划掉、作废）不收，编号进 `Reading.cancelled`、`warnings` 照实说一句
   （2026-12-17 第四笔 B4a；`row_guard.restore_rows` 补行改走这条路，不再按词认表头、合计、划掉）。
4.**程序照做**：只认出一列面积的，是单片的还是这一行合计的照算术定（`_settle_area`）；没有表头的单价列照公式认
   （`xls_material._price_by_formula`，组12）；逐行一样的工作表只留一张；序号按读出来的先后重排。
5. **过自检**（`material_problem`）：每一行宽高都有且不小于 20 毫米、数量是正整数；写着面积、单价、金额的行多数对不上「面积 × 单价」
   （`price_fill.amount_agrees`）——这几条不过是列读错了：记得的那一份不过再问一次模型，问来的过了才记下（`_remember`）。
   **逐行都读全了、只是合计（面积、片数、金额）对不上**是原件的事，问了模型也改不了：照用、照记下，那一句写进 `warnings`
   （2026-12-15 第三笔；原先只有固定版式这么判）。整理页接不接管另问 `missing_pieces`：客户的表面积 / 片数对不上合计、有没认出的行
   又没合计可对、有宽高没写全的片，都不接管（2026-12-16，12-03 用户拍板组12 那条）。
6. 都不成交回读得最全的那一份（`Reading.problem` 说哪儿没过，由调用方定用不用）或没读成的原因（`Reading.why`）。
   给人看的原因只放事实（`Reading.told`：没问成模型的原因、打不开、宽高全是没算好值的公式格），对列的细节只进日志。

不是 Excel 的表（`read_grids`，2026-12-16 第四笔 B「第二步」）：PDF 里按版面划出的表、Word 的表、抄字切出的「|」表、照原样摆成格子的
PDF 合同……调用方把格子交进来，同一路认表（记下的 / 问模型）、认行、照做、自检，只是不看单据格式与自带读法、不开文件（合并区由调用方给，
公式单价那一步跳过）；AI 核对那一问已经说了哪一列是什么的（`maps`），不再问认表。

单位（2026-12-18 第四笔 B7，图纸上画的表）：宽、高写的是米（表头或格子里写着「米」「m」「/M」）的，认表那一问在 `columns` 里说
`size_unit: "米"`（`SIZE_UNIT_METERS`，跟列名一起记下、`_recall` 照它），`Layout.meters` 带着，`table_rows._line` 读宽高时乘 1000
（保留到 0.1 毫米，面积不动）；毫米和没写单位的不说。图纸上的表（`bll/dwg/drawing_tables`）几何摆好格子交 `read_grids`，不再按表头词认。

合同（`tiers=True`，`parsers/xls_contract` 用）：表上只有尺寸档、没有一片片的玻璃也算读成；跳过第 0 步。每一张读出来的东西在
`Reading.reads`（`table_rows.SheetRead`：逐片、附加计费、合计、定金余款、抬头字段、尺寸档），与 `ml.sheets` 一一对应。

不问模型的地方（`without_model()` 里、或 `model=False`）：只走第 0 步与记下的表头，认行也不问（只读宽高写成数的行）——零联网的
探针工具（`tools/parser_probe.py`）、批量重解析（`tools/reparse_files.py`）。

同一份提示词这个进程里只问一次（认表、认行都记在 `_ASKED`，按问法 + 提示词指纹）：导入一份表先当合同读、
再当料单读，模型只问一遍。

记在哪
------
公司库 `form_drafts` 一种表头一行：`form_key = "colmap:<表头指纹>"`、`order_id` 空、`title` = 表头原文、
`values_json` = {"header": [表头那一两行], "columns": {样: 列名（宽高可以是一串）}, "sheet": 头一回见到它的工作表名}。零 DDL
（同 `chat-mode:`，前缀不许有下划线——MySQL 的 LIKE 当通配）。表头之外的字（工程名、日期）不进指纹：同一家客户的下一份表照样认得。
认错了删那一行就会重问。给了 `conn` 就记在它上面、**不替调用方提交**（随它那一笔落库）；没给自己开一条、自己提交。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

from bll.numfmt import fmt_num, mark_num

#: `form_drafts.form_key` 的前缀（不许有下划线）
FORM_PREFIX = "colmap:"
#: 模型可以说的那几样（2026-12-15 第三笔补齐了厂里逐片表、合同表体要的：标识、序号、金额、弯钢半径）
ROLES = ("glass_no", "mark", "seq", "width_mm", "height_mm", "size", "qty", "product_config", "piece_area_m2",
         "total_area_m2", "unit_price", "amount", "drawing_no", "frame_drawing_no", "radius_mm", "remark")
#: 宽高写在同一格的那一列（`size`）先写的是哪一边：模型照表头说（`columns` 里的 `size_order`，跟列名一起记下来）
SIZE_ORDERS = {"宽高": "size_wh", "高宽": "size_hw"}
#: 宽、高写的是米（表头或格子里写着「米」「m」「/M」）：模型在 `columns` 里写 `size_unit`: "米"，跟列名一起记下来，
#: 程序读宽高时乘 1000（`table_rows.Layout.meters`，保留到 0.1 毫米；2026-12-18 第四笔 B7，图纸上的表「宽度/M」「高度/M」）
SIZE_UNIT_METERS = "米"
#: 可以是几列的：「宽1」「宽2」分开写的异形片（几格里取最大的那个 = 外接框）；配置分在几列写的（「厚度 | 规格配置」
#: 「种类 | 厚度」，2026-12-16 第四笔 B2）照模型说的先后连起来（`table_rows._joined_config`）
MULTI_ROLES = ("width_mm", "height_mm", "product_config")
#: 是数的那几样：六成以上的格子读得出数才算认对了这一列（`_numeric`）
_NUMERIC_ROLES = ("width_mm", "height_mm", "qty", "piece_area_m2", "total_area_m2", "unit_price", "amount")
_MIN_NUMERIC_SHARE = 0.6
#: 交给模型看几行、几张表、一格最多几个字（只为认表头，用不着整张表）；记下的表头也只在前这么多行里找
_MAP_ROWS, _MAP_SHEETS, _MAP_CELL = 30, 8, 40
#: 照列名找表头最多往下找几行（模型说的那一行不对时）
_HEADER_SCAN = 40
#: 宽、高小于这么多毫米的不是一片玻璃——多半是把数量、序号读成了宽（外协单下面那张「单片」小表照上面主表的列位读，宽读成 1）
_MIN_SIDE_MM = 20
_WS_RE = re.compile(r"[\s　]+")
_NOT_FOUND = "这份表格里没认出逐片明细"
#: 一张工作表都打不开（`read_grids` 交回空的）：调用方拿它认「打不开」与「打开了没认出」
UNREADABLE = "这份表格打不开或读不了（文件损坏、加了密，或者不是表格）"
#: `without_model()` 里这一个线程上不问模型（同 `sheet_pick` 的写法：线程各管各的）
_LOCAL = threading.local()
#: 同一个问法、同一份提示词这个进程里只问一次：(问法, 提示词指纹) → 模型答的（最多留这么多份）
_ASKED: dict = {}
_ASKED_LOCK = threading.Lock()
_ASKED_MAX = 64

COLUMNS_PROMPT = """下面是一份文件（{name}）里每张表的前几行。每一行开头是行号，格子之间用「 | 」隔开。

找出玻璃明细表：每一行是一片（一种）玻璃（编号、宽、高、数量……），或者一档价（「3米以内」这种按尺寸分档、写着面积单价
金额的行）。说出表头在第几行、每一样在哪一列。只输出一个 JSON 对象：
{{"tables": [{{"sheet": "表名", "header_row": 表头的行号,
  "columns": {{"glass_no": "编号", "mark": "标识", "seq": "序号", "width_mm": "宽", "height_mm": "高",
              "size": "宽高写在同一格的那一列", "size_order": "宽高 或 高宽", "size_unit": "米", "qty": "数量",
              "product_config": "玻璃配置 / 产品名称", "piece_area_m2": "单片面积", "total_area_m2": "这一行的面积合计",
              "unit_price": "单价", "amount": "金额", "drawing_no": "加工图号", "frame_drawing_no": "副框图号",
              "radius_mm": "弯钢半径", "remark": "备注"}}}}]}}

规矩：
1. columns 里每一格写那一列表头的原文，一个字不改地照抄（两行表头的写下面那一行的字）；表上没有的那一样不写。
   "sheet" 照【工作表 …】里的名字一个字不改地抄，连前面的编号（「1-玻璃单」不写成「玻璃单」）。
2. 表头写着宽的是宽，写着高的是高（括号里的字母不算）；只写「长」没写高的，长就是高。宽、高分成几列写的（「宽1」「宽2」）
   写成一串：["宽1", "宽2"]。宽、高写在同一格里的（那一列写着「1200×800」）写进 "size"，表头说了先写宽的 "size_order"
   写 "宽高"、先写高的写 "高宽"，没说的不写 "size_order"。宽、高（或宽高写在同一格的那一列）写的是米的（表头或格子里写着「米」
   「m」「/M」）"size_unit" 写 "米"；毫米的、没写单位的不写 "size_unit"。
   玻璃配置分在几列写的（厚度一列、品种一列、工艺一列），照连起来读的先后写成一串：["厚度", "玻璃品种", "工艺"]。
3. 编号写这一片玻璃编号的那一列；表上没有编号、有「位置」「使用部位」这种写着装在哪儿的列，拿它当编号；这两样都没有的，
   序号那一列就是编号（写进 glass_no，不写 seq）。写着玻璃类别的「部位」（栏板玻璃、窗玻璃）不当编号。表上另有「标识」列的写进 mark。
4. 单价有几列并排的（合同价、实际价、客户价），写合同价那一列；没有合同价写单价那一列。
5. 半径只认弯钢的（弯钢半径、弯弧半径、曲率半径、半径）；圆角、倒角、孔的半径不算。
6. 几张表把同一批玻璃一片片又写了一遍的，只交一张；一张按尺寸档写价（合同那一张）、另一张写一片片明细的，两张都交。
7. 这份表里没有玻璃明细（说明、条款）就交 {{"tables": []}}。
8. 不要抄表里的数，不要算。

{body}
"""


class AskFailed(Exception):
    """没问成模型（没配、连不上、答的不是那份 JSON）：`str(exc)` 是给人看的那一句原因。"""


@dataclass
class Reading:
    """读一份表的结果。`ml` 有行 = 读出来了；`problem` 非空 = 没过自检（哪儿没过）；`why` = 一行都没读成的原因。"""

    ml: object = None
    problem: str = ""
    why: str = ""
    #: 照固定版式读的 / 用的是记下的表头 / 这一次问了模型 / 想问模型没问成（`why` 是没问成的原因）
    fixed: bool = False
    recalled: bool = False
    asked: bool = False
    unasked: bool = False
    #: 没读成时给人看的那一句原因，只放事实（没问成模型的原因、打不开、公式格没有算好的值）；空 = 没什么可说的
    #: （`why` 里还有「某一列整列是空的」这类对列的细节，只进日志）。调用方照说
    told: str = ""
    #: 读成的那几种表头（记下来用）：[(表头那一两行, 列名, 工作表名)]
    seen: list = field(default_factory=list, repr=False)
    #: 照列、照行读出来的每一张（`table_rows.SheetRead`，与 `ml.sheets` 一一对应）；照单据格式读的没有
    reads: list = field(default_factory=list, repr=False)
    #: 模型说这份是什么单据（认行那一问顺带说的，`table_rows.DOC_KINDS`）；没问、没说的空
    doc: str = ""
    #: 照自家导出时记下的读法读的（`own_reading`，没问模型）
    own: bool = False
    #: 读成逐片的那几张的表名（接在后面的续表、把同一批玻璃又写了一遍的那张也算）；调用方拿剩下的当普通表格（核对框）
    sheets: list = field(default_factory=list, repr=False)
    #: 模型说不做了（划掉、作废、写明不做了）的那几行的编号原文（各张表的，去重保序）；这几行没收进料单（2026-12-17 第四笔 B4a）
    cancelled: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.ml is not None and not self.problem


# ---------------------------------------------------------------- 自检（2026-12-03，整理与解析入库共用）

def _side_ok(value) -> bool:
    try:
        return value is not None and float(value) >= _MIN_SIDE_MM
    except (TypeError, ValueError):
        return False


def _qty_ok(value) -> bool:
    try:
        return value is not None and int(value) >= 1
    except (TypeError, ValueError):
        return False


def _line_area(line) -> float | None:
    if line.total_area_m2 is not None:
        return float(line.total_area_m2)
    if line.piece_area_m2 is not None and line.qty is not None:
        return float(line.piece_area_m2) * float(line.qty)
    return None


def _line_problem(ml) -> str:
    """列读错了的样子：哪一行宽、高没读出来或小于 `_MIN_SIDE_MM`、数量不是正整数（一张表每一行数量都空着的是原件没写，
    不算读错：组2 那份合同数量一格都没填、只写面积）；一张表里写着面积（或宽高）、单价、金额的行
    多数对不上「面积 × 单价」（`price_fill.amount_agrees`，取整、起算面积的几种算法都认）——多半是单价或金额认错了列。"""
    from bll.formats.price_fill import amount_agrees

    lines = [(ln, all(x.qty is None for x in s.lines)) for s in ml.sheets for ln in s.lines]
    if not lines:
        return "一行逐片都没读出来"
    for i, (ln, no_qty_at_all) in enumerate(lines, 1):
        if not _side_ok(ln.width_mm) or not _side_ok(ln.height_mm):
            return f"第 {i} 行没读出宽或高"
        if not _qty_ok(ln.qty) and not (ln.qty is None and no_qty_at_all):
            return f"第 {i} 行没读出数量"
    for s in ml.sheets:
        said = [amount_agrees(ln.amount, _line_area(ln), ln.unit_price, ln.height_mm, ln.width_mm, ln.qty)
                for ln in s.lines]
        said = [x for x in said if x is not None]
        bad = said.count(False)
        if said and bad * 2 > len(said):
            return f"「{s.sheet_name}」{bad} 行面积 × 单价对不上金额"
    return ""


def _total_problems(ml) -> list[str]:
    """逐行加起来对不上表上合计的那几句：面积（每行留两位小数的尾差按行数放宽）、没有面积合计时的片数、金额（逐行金额，
    或逐行金额加附加计费，对得上一种就算）。**先看面积**：哈尔滨华腾那份员工合同表尾片数写 28、逐行加起来 34，面积逐分对得上。"""
    out = []
    for s in ml.sheets:
        if not s.lines:
            continue
        off = _count_off(s)
        if off:
            out.append(off)
        amounts = [ln.amount for ln in s.lines]
        if s.total_amount is not None and all(a is not None for a in amounts):
            glass = sum(float(a) for a in amounts)
            fees = sum(float(e.amount) for e in (s.extras or []) if e.amount is not None)
            tol = max(0.02, 0.005 * len(amounts))
            if all(abs(t - float(s.total_amount)) > tol for t in (glass, glass + fees)):
                out.append(f"「{s.sheet_name}」逐行金额 {fmt_num(glass + fees, 2)} 对不上合计金额 {fmt_num(s.total_amount, 2)}")
    return out


def _count_off(s) -> str | None:
    """一张表逐行的面积（没有面积合计看片数）对不对得上表上的合计：对得上交空串，对不上交那一句，表上没有能对的合计交 None。
    **先看面积**（同 `_total_problems`）。"""
    if not s.lines:
        return None
    areas = [_line_area(ln) for ln in s.lines]
    if s.total_area_m2 is not None and all(a is not None for a in areas):
        tol = max(0.01, 0.005 * len(areas))
        if abs(sum(areas) - float(s.total_area_m2)) > tol:
            return f"「{s.sheet_name}」逐行面积 {fmt_num(sum(areas), 4)} 对不上合计 {fmt_num(s.total_area_m2, 4)}"
        return ""
    if s.total_qty is not None and all(_qty_ok(ln.qty) for ln in s.lines):
        n = sum(int(ln.qty) for ln in s.lines)
        return f"「{s.sheet_name}」逐行 {n} 片对不上合计 {s.total_qty} 片" if n != int(s.total_qty) else ""
    return None


def material_problem(ml) -> str:
    """读出来的这份料单哪儿没过自检：空串 = 都过了；不然回第一句（先看每一行，再看合计）。
    读表那条路只拿每一行那几条判列读没读错（`_line_problem`），合计对不上写进 `warnings`（文件头第 5 步）。"""
    return _line_problem(ml) or next(iter(_total_problems(ml)), "")


def _whole_lines(ml) -> int:
    """宽、高、数量都读出来了的行数：几种读法都没过自检时挑读得最全的那一份。"""
    return sum(1 for s in ml.sheets for ln in s.lines
               if _side_ok(ln.width_mm) and _side_ok(ln.height_mm) and _qty_ok(ln.qty))


# ---------------------------------------------------------------- 问模型

def ask_model(prompt: str) -> dict:
    """问一次模型（认表、认行两问都走它：文字模型、要 JSON、不开思考链）。没问成抛 `AskFailed`。**会打网**，只在后台线程里调。"""
    from bll.ai import llm_client
    from bll.knowledge.rule_keys import model_ready

    ok, why = model_ready()
    if not ok:
        raise AskFailed(why)
    try:
        result = llm_client.chat([{"role": "user", "content": prompt}], json_mode=True, temperature=0.0,
                                 thinking=False)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错：说人话，细节进日志
        from bll import errtext

        print(f"[column_map] 问模型没成: {exc!r}", file=sys.stderr, flush=True)
        raise AskFailed(errtext.said(exc)) from exc
    if result.truncated:
        raise AskFailed(result.truncated_note)
    obj = llm_client.extract_json_object(str(result.content or ""))
    if not isinstance(obj, dict):
        print(f"[column_map] 模型答的不是 JSON: {str(result.content or '')[:300]!r}", file=sys.stderr, flush=True)
        raise AskFailed("模型这次没有按格式回答。")
    return obj


_REAL_ASK = ask_model


def _ask_cache_key(prompt: str) -> str:
    """认表、认行答案缓存的键：实际用的文本模型名 + 提示词全文（`bll/ai/answer_cache`）。"""
    from bll.ai import answer_cache, llm_client

    try:
        model = str(((llm_client.load_llm_config() or {}).get("text") or {}).get("model") or "")
    except Exception:  # noqa: BLE001
        model = ""
    return answer_cache.digest(model, prompt)


@contextlib.contextmanager
def _asked_scope():
    """这一读（这一个线程上）问到的认表、认行回答先放进「待记」，读成了（`_commit_asks`）才记进公司库（照「过了自检才记」）。"""
    before = getattr(_LOCAL, "pending", None)
    _LOCAL.pending = []
    try:
        yield
    finally:
        _LOCAL.pending = before


def _commit_asks(reading) -> None:
    """这一读认成了：把它用到的那几问记进公司库；没认成的不记（下次照样重问）。待记的清空。"""
    pending = getattr(_LOCAL, "pending", None)
    if not pending:
        return
    todo = list(pending)
    pending.clear()
    if not getattr(reading, "ok", False):
        return
    from bll.ai import answer_cache

    for key, got in todo:
        answer_cache.put("ask", key, got)


def ask_once(ask, prompt: str) -> dict:
    """同一个问法、同一份提示词这个进程里只问一次（导入先当合同读、再当料单读；整理页、比对工具反复读同一份）。
    没问成照抛（不记）；答的不是一个对象抛 `AskFailed`。问法认不得（不能当键）就每次都问。
    问法是真的 `ask_model` 时进程里没有再看公司库的答案缓存（跨电脑、跨进程；读读成了才记，见 `_commit_asks`）。"""
    try:
        key = (ask, hashlib.sha1(prompt.encode("utf-8")).hexdigest())
        hash(key)
    except TypeError:
        key = None
    if key is not None:
        with _ASKED_LOCK:
            got = _ASKED.get(key)
        if got is not None:
            pending = getattr(_LOCAL, "pending", None)
            if ask is _REAL_ASK and pending is not None:
                # 进程里已有、先前那一读没认成没记上：这一读认成了照样记
                one = (_ask_cache_key(prompt), got)
                if one not in pending:
                    pending.append(one)
            return got
    shared = ask is _REAL_ASK
    cache_key = _ask_cache_key(prompt) if shared else ""
    if shared:
        from bll.ai import answer_cache

        got = answer_cache.get("ask", cache_key)
    else:
        got = None
    asked_now = got is None
    if asked_now:
        got = ask(prompt)
    if not isinstance(got, dict):
        raise AskFailed("模型这次没有按格式回答。")
    if key is not None:
        with _ASKED_LOCK:
            if len(_ASKED) >= _ASKED_MAX:
                _ASKED.pop(next(iter(_ASKED)))
            _ASKED[key] = got
    pending = getattr(_LOCAL, "pending", None)
    if shared and asked_now and pending is not None:
        pending.append((cache_key, got))
    return got


def _trimmed(grid) -> list[list[str]]:
    rows = []
    for row in list(grid or [])[:_MAP_ROWS]:
        cells = [str(c if c is not None else "").replace("\n", " ").strip()[:_MAP_CELL] for c in row]
        while cells and not cells[-1]:
            cells.pop()
        rows.append(cells)
    return rows


def _prompt(name: str, grids) -> str:
    shown = [(n, _trimmed(g)) for n, g in grids][:_MAP_SHEETS]
    body = "\n\n".join(f"【工作表 {n}】\n" + "\n".join(f"{i} | " + " | ".join(row) for i, row in enumerate(g, 1))
                       for n, g in shown)
    return COLUMNS_PROMPT.format(name=name, body=body)


def _clean_cols(raw) -> dict:
    """列名映射只留认得的样、有字的列名；宽、高可以是一串（「宽1」「宽2」），别的只认一个。模型答的、记下的同一个洗法。"""
    out: dict = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if k == "size_order":
            if str(v or "").strip() in SIZE_ORDERS:
                out[k] = str(v).strip()
            continue
        if k == "size_unit":
            if str(v or "").strip() == SIZE_UNIT_METERS:
                out[k] = SIZE_UNIT_METERS
            continue
        if k not in ROLES:
            continue
        if isinstance(v, (list, tuple)):
            names = [str(x).strip() for x in v if str(x or "").strip()]
            if names:
                out[k] = names if k in MULTI_ROLES and len(names) > 1 else names[0]
        elif str(v or "").strip():
            out[k] = str(v).strip()
    return out


def _maps_from_answer(answer, grids) -> list[dict]:
    """模型交回的 → [{"sheet", "header_row", "columns"}]：认不得的工作表名（只有一张表时就是那一张）、不在 `ROLES` 里的样、
    空的列名一律不要。"""
    tables = answer.get("tables") if isinstance(answer, dict) else None
    if not isinstance(tables, list):
        return []
    names = [n for n, _g in grids]
    out = []
    for t in tables[:_MAP_SHEETS]:
        if not isinstance(t, dict):
            continue
        name = str(t.get("sheet") or "").strip()
        if name not in names:
            name = names[0] if len(names) == 1 else None
        # CSV、网页表格那一张没有表名（空串）：只有它一张时照样认（2026-12-16 第四笔 B2，报价的 CSV 改走这里时撞到）
        if name is None or any(m["sheet"] == name for m in out):
            continue
        cols = _clean_cols(t.get("columns"))
        try:
            header_row = int(t.get("header_row") or 0)
        except (TypeError, ValueError):
            header_row = 0
        out.append({"sheet": name, "header_row": header_row, "columns": cols})
    return out


# ---------------------------------------------------------------- 记下的表头

def _compact(text) -> str:
    return _WS_RE.sub("", str(text or ""))


def _key_rows(grid, r: int, span: int) -> list[str]:
    """表头那一两行写成几串字（去空白、去掉行尾空格）：指纹与 `title` 都照它。"""
    out = []
    for row in grid[r:r + span]:
        cells = [_compact(c) for c in row]
        while cells and not cells[-1]:
            cells.pop()
        out.append("|".join(cells))
    return out


def _fingerprint(rows: list[str]) -> str:
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()[:20]


@contextlib.contextmanager
def _borrowed(conn):
    """借一条库连接：(连接, 是不是自己开的)。给了就用（不关、不提交）；没给自己开一条、用完关；连不上交 (None, False)。"""
    if conn is not None:
        yield conn, False
        return
    try:
        from bll.store import db

        own = db.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"[column_map] 连不上库，这一次不看记下的表头: {exc!r}", file=sys.stderr, flush=True)
        yield None, False
        return
    try:
        yield own, True
    finally:
        own.close()


def _memory(conn) -> dict[str, dict]:
    """记下的表头：{指纹: {"columns": {...}}}。读不出当没有。"""
    out: dict[str, dict] = {}
    with _borrowed(conn) as (c, _own):
        if c is None:
            return out
        try:
            rows = c.execute("SELECT form_key, values_json FROM form_drafts WHERE form_key LIKE ?",
                             (FORM_PREFIX + "%",)).fetchall()
        except Exception as exc:  # noqa: BLE001
            print(f"[column_map] 记下的表头读不出: {exc!r}", file=sys.stderr, flush=True)
            return out
    for row in rows:
        try:
            data = json.loads(row["values_json"] or "{}")
        except (TypeError, ValueError):
            continue
        cols = _clean_cols(data.get("columns") if isinstance(data, dict) else None)
        if cols:
            out[str(row["form_key"])[len(FORM_PREFIX):]] = {"columns": cols}
    return out


def _recall(memory: dict, grids) -> list[dict]:
    """每张表前 `_MAP_ROWS` 行里找逐字是 `memory` 里那种表头的那一（两）行：[{"sheet", "header_row", "columns"}]。"""
    if not memory:
        return []
    out = []
    for name, grid in grids:
        hit = None
        for r in range(min(len(grid), _MAP_ROWS)):
            for span in (2, 1):
                if r + span > len(grid):
                    continue
                got = memory.get(_fingerprint(_key_rows(grid, r, span)))
                if got:
                    hit = {"sheet": name, "header_row": r + 1, "columns": dict(got["columns"])}
                    break
            if hit:
                break
        if hit:
            out.append(hit)
    return out


def _remember(conn, seen) -> None:
    """读成、过了自检的那几种表头记下来（同一种表头只留一行，再记就改那一行）。记不下只进日志。"""
    if not seen:
        return
    from bll import clock

    with _borrowed(conn) as (c, own):
        if c is None:
            return
        try:
            for rows, cols, sheet in seen:
                key = FORM_PREFIX + _fingerprint(rows)
                values = json.dumps({"header": rows, "columns": cols, "sheet": sheet}, ensure_ascii=False)
                title = " / ".join(rows)[:200]
                now = clock.now_str()
                hit = c.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (key,)).fetchone()
                if hit is None:
                    c.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at)"
                              " VALUES(?,?,?,?,?)", (key, None, title, values, now))
                else:
                    c.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                              (title, values, now, int(hit["id"])))
            if own:
                c.commit()
        except Exception as exc:  # noqa: BLE001
            print(f"[column_map] 表头没记下: {exc!r}", file=sys.stderr, flush=True)
            if own:
                with contextlib.suppress(Exception):
                    c.rollback()


# ---------------------------------------------------------------- 照列定位

def _cell(row, ci) -> str:
    if ci is None or ci < 0 or ci >= len(row):
        return ""
    return str(row[ci] if row[ci] is not None else "").strip()


def _names(value) -> list[str]:
    return [str(x) for x in value] if isinstance(value, (list, tuple)) else [str(value)]


def _locate(grid, cols: dict, preferred: int = 0) -> tuple[int, int, dict[str, int]] | None:
    """照列名定表头：(表头在第几行（0 起）, 占几行, {样: 第几列})。说了的编号、宽、高的列名都得逐字在那一（两）行里
    （去空白比；一样都没说的看全部列名），凑不齐回 None。模型说的那一行先看，不对就往下扫。一行就凑齐了、下一行在这几列上
    又写了一遍表头的也是两行表头（「宽度W」下面一行「宽度 W」）。宽、高说了几列的，第一列记在 `width_mm`，后面的记成
    `width_mm+<列号>`（`table_rows.side_cols`）；一列只归一样。"""
    from bll.check.ai_review import _header_cells  # noqa: PLC2701 - 两行表头合成一行的同一个办法

    keys = [r for r in ("glass_no", "width_mm", "height_mm", "size") if cols.get(r)]
    named = [r for r in cols if r not in ("size_order", "size_unit")]
    wanted = [w for r in (keys or named) for w in (_compact(n) for n in _names(cols[r])) if w]
    if not wanted:
        return None

    def ok(r: int, span: int) -> bool:
        cells = _header_cells(grid, r, span)
        return all(w in cells for w in wanted)

    def repeated_below(r: int) -> bool:
        top = _header_cells(grid, r, 1)
        below = grid[r + 1] if r + 1 < len(grid) else []
        return ok(r, 2) and any(_cell(below, top.index(w)) for w in wanted)

    order = [preferred - 1] if 1 <= preferred <= len(grid) else []
    order += [r for r in range(min(len(grid), _HEADER_SCAN)) if r not in order]
    found = None
    for span in (1, 2):
        for r in order:
            if span == 2 and r + 1 >= len(grid):
                continue
            if ok(r, span):
                found = (r, 2) if span == 1 and repeated_below(r) else (r, span)
                break
        if found:
            break
    if found is None:
        return None
    r, span = found
    header = _header_cells(grid, r, span)
    col_at: dict[str, int] = {}
    taken: set[int] = set()
    for role in named:
        for name in _names(cols[role]):
            want = _compact(name)
            ci = next((i for i, h in enumerate(header) if want and h == want and i not in taken), None)
            if ci is None:
                continue            # 选填的列名对不上就当没说，不算错
            taken.add(ci)
            col_at[role if role not in col_at else f"{role}+{ci}"] = ci
    if "size" in col_at:
        key = _size_key(cols.get("size_order", ""))
        ci = col_at.pop("size")
        if key:
            col_at[key] = ci
    return r, span, col_at


def _size_key(order: str) -> str:
    """宽高写在同一格的那一列记成哪一个键（`table_rows.SIZE_KEYS`）：模型照表头说了先后的照它；没说的照本厂「没标宽高的尺寸
    照书写先后」那条规则（`quote/size_order.written_first`，报价、转合同、ERP 草稿同一条）；本厂也没定的不读这一列（不猜）。"""
    if order in SIZE_ORDERS:
        return SIZE_ORDERS[order]
    from bll.quote.size_order import written_first

    first = written_first()
    got = {"width": "size_wh", "height": "size_hw"}.get(first, "")
    guess = getattr(_LOCAL, "guess_size", None)
    if not got and guess is not None:
        # 录进 ERP 读合同那一读（`guessing_size_order`）：照书写先后摆成前宽后高、记下猜过（2026-12-12 拍板，12-16 用户
        # 「录 ERP 照 12-12 先摆再核」）——录之前人逐行核对；整理、核对、报价照旧不猜
        guess["used"] = True
        return "size_wh"
    return got


def _numeric(name: str, grid, header_idx: int, span: int, col_at: dict) -> tuple[dict | None, str]:
    """是数的那几列六成以上的格子得读得出数：宽、高看表头到最后一片玻璃那一行里像数据的行（是数的那几列至少两格读得出数：
    表尾落款的日期、委外单每组前面「生产单号 | 订单交期」那种行不算），不过交 (None, 原因)；
    别的列只看一片片玻璃那几行，数量不过也交 (None, 原因)（每一行数量都空着算原件没写、自检放过，写了字却不是数就是认错了列），
    其余的不过当没认出这一列（进日志）；整列空着的当没有。一片玻璃都没有的表（尺寸档合同）没什么可核，
    照原样交回（读不出一片的事由读的那一步说）。"""
    from bll.check.ai_review import _header_cells  # noqa: PLC2701
    from bll.formats.table_rows import piece_like

    body = grid[header_idx + span:]
    at = [i for i, row in enumerate(body) if piece_like(row, col_at)]
    if not at:
        return dict(col_at), ""
    numeric_cols = [ci for role, ci in col_at.items() if role.split("+", 1)[0] in _NUMERIC_ROLES]
    block = [row for row in body[:at[-1] + 1]
             if sum(1 for ci in numeric_cols if mark_num(_cell(row, ci)) is not None) >= 2]
    pieces = [body[i] for i in at]
    header = _header_cells(grid, header_idx, span)
    out = dict(col_at)
    for role, ci in col_at.items():
        base = role.split("+", 1)[0]
        if base not in _NUMERIC_ROLES:
            continue
        rows = block if base in MULTI_ROLES else pieces
        filled = [x for x in (_cell(row, ci) for row in rows) if x]
        if not filled:
            out.pop(role)
            continue
        nums = sum(1 for x in filled if mark_num(x) is not None)
        if nums >= _MIN_NUMERIC_SHARE * len(filled):
            continue
        why = f"「{_cell(header, ci)}」列 {len(filled)} 格里只有 {nums} 格是数"
        if base in MULTI_ROLES or base == "qty":
            return None, why
        print(f"[column_map] 「{name}」{why}，不当 {base}", file=sys.stderr, flush=True)
        out.pop(role)
    return out, ""


class _Book:
    """xlrd 打开的那一份（合并区、公式里的单价要它）：要用时才开、一份表只开一次；打不开（CSV、网页表）就没有。
    `merged` 给了 = 不是文件、是调用方交来的格子（`read_grids`）：不开文件，合并区照它 {表名: [(起行, 止行, 起列, 止列)]}。"""

    def __init__(self, path: Path, merged: dict | None = None):
        self.path, self._book, self._tried = path, None, merged is not None
        self._merged = merged

    @property
    def is_file(self) -> bool:
        return self._merged is None

    def merged(self, name: str) -> list:
        if self._merged is not None:
            return list(self._merged.get(name) or [])
        sh = self.sheet(name)
        try:
            return list(getattr(sh, "merged_cells", None) or []) if sh is not None else []
        except Exception:  # noqa: BLE001
            return []

    def sheet(self, name: str):
        if not self._tried:
            self._tried = True
            try:
                from bll.check.table_read import _xls_open  # noqa: PLC2701 - 同一个开表的办法

                self._book = _xls_open(self.path)
            except Exception as exc:  # noqa: BLE001 - CSV、网页表：没有合并区，单价不认公式
                print(f"[column_map] {self.path.name} 不按 xls / xlsx 打开: {exc!r}", file=sys.stderr, flush=True)
        if self._book is None:
            return None
        try:
            return self._book.sheet_by_name(name)
        except Exception:  # noqa: BLE001
            return None


def _merged(book: _Book, lay) -> list:
    """配置那一列有合并格时它的合并区（「19超白+15AR+19超白钢化中空」合并了 8 行，组10）：只在有一片玻璃那一格空着时才开表。"""
    from bll.formats.table_rows import piece_like

    ci = lay.col_at.get("product_config")
    if ci is None or not any(piece_like(row, lay.col_at) and not _cell(row, ci) for row in lay.grid):
        return []
    return book.merged(lay.name)


def _same_header_elsewhere(grids, maps: list[dict]) -> list[dict]:
    """模型（或记下的）说了的表头在别的工作表上逐字也有：那几张照同一套列一并读（与记下的表头那条路一样——
    同一份文件第一次问模型、第二次照记下的读，读出来的一样多）。"""
    by_name = dict(grids)
    local: dict[str, dict] = {}
    for m in maps:
        grid = by_name.get(m["sheet"])
        found = _locate(grid, m["columns"], int(m.get("header_row") or 0)) if grid is not None else None
        if found is not None:
            local.setdefault(_fingerprint(_key_rows(grid, found[0], found[1])), {"columns": dict(m["columns"])})
    done = {m["sheet"] for m in maps}
    return list(maps) + _recall(local, [(n, g) for n, g in grids if n not in done])


def _layouts(path: Path, grids, maps: list[dict], book: _Book) -> tuple[list[list], list[str], dict]:
    """[[有表头的一张, 接在它后面的几张…]]、没照做的原因、{表名: 映射}。"""
    from bll.formats.table_rows import Layout, piece_like

    maps = _same_header_elsewhere(grids, maps)
    by_sheet = {m["sheet"]: m for m in maps}
    chains: list[list] = []
    whys: list[str] = []
    last = None                          # 上一张读成了的那一串
    for name, grid in grids:
        m = by_sheet.get(name)
        if m is not None:
            found = _locate(grid, m["columns"], int(m.get("header_row") or 0))
            why = "表头里找不到说的那几个列名"
            if found is not None:
                header_idx, span, col_at = found
                col_at, why = _numeric(name, grid, header_idx, span, col_at)
                if col_at is not None:
                    lay = Layout(name, grid, header_idx, span, col_at,
                                 meters=m["columns"].get("size_unit") == SIZE_UNIT_METERS)
                    lay.merged = _merged(book, lay)
                    last = [lay]
                    chains.append(last)
                    continue
            whys.append(f"「{name}」{why}")
            print(f"[column_map] {path.name}「{name}」照列没读成：{why}", file=sys.stderr, flush=True)
        # 自己没有表头、接在一张读成了的表后面：照那张的列接着读（合计写在最后一张上时管的是整串）
        if last is not None:
            head = last[0]
            if (_locate(grid, by_sheet[head.name]["columns"]) is None
                    and any(piece_like(row, head.col_at) for row in grid)):
                lay = Layout(name, grid, -1, 0, dict(head.col_at), follows=head.name, meters=head.meters)
                lay.merged = _merged(book, lay)
                last.append(lay)
                continue
        last = None
    return chains, whys, by_sheet


# ---------------------------------------------------------------- 照列、照行读

def _settle_area(lines, col_at: dict, also=()) -> dict:
    """只认出一列面积时，它是单片的还是这一行合计的照算术定：宽 × 高（÷ 100 万）对得上的是单片，再乘数量对得上的是合计；
    数量都是 1 的分不出，照列名。改了就把那一列挪到对的那一样上（`also` 里没写全宽高的那几片跟着挪），交回改过的列。"""
    has_piece, has_total = "piece_area_m2" in col_at, "total_area_m2" in col_at
    if has_piece == has_total:
        return col_at
    piece = total = 0
    for ln in lines:
        a = ln.piece_area_m2 if has_piece else ln.total_area_m2
        if a is None or not _side_ok(ln.width_mm) or not _side_ok(ln.height_mm) or not _qty_ok(ln.qty) \
                or int(ln.qty) <= 1:
            continue
        one = float(ln.width_mm) * float(ln.height_mm) / 1e6
        tol = 0.01 + 0.01 * float(a)
        if abs(float(a) - one) <= tol:
            piece += 1
        elif abs(float(a) - one * int(ln.qty)) <= tol:
            total += 1
    out = dict(col_at)
    if has_piece and total > piece:
        for ln in [*lines, *also]:
            ln.total_area_m2, ln.piece_area_m2 = ln.piece_area_m2, None
        out["total_area_m2"] = out.pop("piece_area_m2")
    elif has_total and piece > total:
        for ln in [*lines, *also]:
            ln.piece_area_m2, ln.total_area_m2 = ln.total_area_m2, None
        out["piece_area_m2"] = out.pop("total_area_m2")
    return out


def _price_by_formula(book: _Book, lay, col_at: dict, lines) -> None:
    """表头里没认出单价、却有一列表头空着的数每一行都写明「金额 = 这一列 × 面积合计」：照 `xls_material._price_by_formula`
    认（2026-12-03 组12），认出来每一行的单价就填上了。`lines` 的 `seq` 还是它在表里第几行。打不开就算了。"""
    if "unit_price" in col_at or "total_area_m2" not in col_at or not lines or lay.header_idx < 0:
        return
    sh = book.sheet(lay.name)
    if sh is None:
        return
    from bll.parsers.xls_material import _price_by_formula as by_formula  # noqa: PLC2701 - 同一份认法

    try:
        by_formula(sh, str(book.path), lay.header_idx, lay.header_idx + lay.span, dict(col_at), list(lines),
                   [int(ln.seq) - 1 for ln in lines])
    except Exception as exc:  # noqa: BLE001 - 单价照空
        print(f"[column_map] {book.path.name}「{lay.name}」没认公式里的单价: {exc!r}", file=sys.stderr, flush=True)


def _join(head, more) -> None:
    """接着写的那一张并进前面那一张：逐片、没写全宽高的、附加计费、备注、尺寸档接在后面，合计写在后面那张上的以它为准。"""
    n = len(head.lines)
    head.unsized.extend((ln, at + n, after) for ln, at, after in more.unsized)
    head.lines.extend(more.lines)
    head.fees.extend(more.fees)
    head.notes.extend(more.notes)
    head.tiers.extend(more.tiers)
    for key in ("total_qty", "total_area_m2", "total_amount", "deposit", "balance_due"):
        if getattr(more, key) is not None:
            setattr(head, key, getattr(more, key))
    for key, value in more.fields.items():
        head.fields.setdefault(key, value)
    head.unknown += more.unknown
    head.cancelled.extend(more.cancelled)


def _read(path: Path, grids, maps: list[dict], *, rows_ask=None, rows_answer=None, all_fees: bool = False,
          with_unsized: bool = False, tiers: bool = False, book: _Book | None = None) -> Reading:
    """照列、照行读（见文件头第 2～5 步）。认行：`rows_answer` 给了就照它（自家导出时记下的读法），不然 `rows_ask` 问模型，
    两样都没有只读宽高写成数的行。"""
    from bll.formats import table_rows as tr
    from schemas.order import MaterialList

    book = book if book is not None else _Book(path)
    chains, whys, by_sheet = _layouts(path, grids, maps, book)
    if not chains:
        return Reading(why="；".join(whys) or _NOT_FOUND)
    lays = [lay for chain in chains for lay in chain]
    items, doc = None, ""
    if rows_answer is not None:
        items, doc = tr.parse_items(rows_answer, lays), tr.doc_of(rows_answer)
    elif rows_ask is not None:
        items, _why, doc = tr.ask_items(path.name, lays, rows_ask)
    shown = tr.shown_rows(lays)
    reads, seen, keys, used = [], [], [], []
    at: dict[int, list] = {}             # id(料单行) → 在表上哪一行（公式没算好值那句提醒逐行核）
    for chain in chains:
        lay = chain[0]
        got: list = []
        for one in chain:                # 续表接着上一张最后那一组的配置（「产品名称：…」写在上一页最后，B1 抄出的表）
            got.append(tr.read_layout(one, items, shown=shown.get(one.name),
                                      group=got[-1].last_group if got else ""))
        for one, sr in zip(chain, got):
            for ln in [*sr.lines, *(u[0] for u in sr.unsized)]:
                at[id(ln)] = [(one.name, ln.seq - 1)]          # 这时 seq 还是表上第几行
        col_at = _settle_area([ln for sr in got for ln in sr.lines], lay.col_at,
                              also=[u[0] for sr in got for u in sr.unsized])
        head = got[0]
        _price_by_formula(book, lay, col_at, head.lines)
        names = [lay.name]
        for one, more in zip(chain[1:], got[1:]):
            if not any(ln.width_mm is not None and ln.height_mm is not None for ln in more.lines):
                break
            _join(head, more)
            names.append(one.name)
        # 宽高整列空着、一片都没写全的表（客户回传的合同没填尺寸，组9 截图）：核对框那一读（`with_unsized`）照收编号与数量
        if not head.lines and not (tiers and (head.tiers or head.fields)) and not (with_unsized and head.unsized):
            whys.append(f"「{head.name}」照这几列一行明细都读不出来")
            continue
        used += names
        key = sorted((str(ln.glass_no), ln.width_mm, ln.height_mm, ln.qty) for ln in head.lines)
        if head.lines and key in keys:
            continue                     # 同一批玻璃在另一张表里又写了一遍
        keys.append(key)
        reads.append(head)
        rows = _key_rows(lay.grid, lay.header_idx, lay.span)
        # 合同那一读里只读出抬头、一行没有的（空着的合同模板）照样交，表头不记：没有一行证明这几列认对了
        if (head.lines or head.tiers) and not any(s[0] == rows for s in seen):
            seen.append((rows, dict(by_sheet[head.name]["columns"]), head.name))
    if not reads:
        return Reading(why="；".join(whys) or _NOT_FOUND)
    from bll.parsers.xls_material import _uncached_formula_warning  # noqa: PLC2701 - 同一句提醒

    plain = MaterialList(source_file=path.name, sheets=[tr.material_sheet(sr, all_fees=True) for sr in reads])
    has_lines = any(sr.lines for sr in reads)
    problem = _line_problem(plain) if has_lines else ""
    sheets = [tr.material_sheet(sr, with_unsized=with_unsized, all_fees=all_fees) for sr in reads]
    for ms in sheets:
        for i, ln in enumerate(ms.lines, 1):
            ln.seq = i                   # 读的时候记的是表上第几行（认公式里的单价要它），交出去按先后
    ml = MaterialList(source_file=path.name, sheets=sheets,
                      project_name=next((s.project_name for s in sheets if s.project_name), ""),
                      has_price=any(sr.has_price_col for sr in reads)
                      or any(ln.unit_price is not None for s in sheets for ln in s.lines))
    # 公式格没算好值的那句提醒：几种读法一样数——宽高没写成数、排在合计上面的玻璃（缺省读法不收）也数，排在合计下面的不数
    counted = MaterialList(sheets=[tr.material_sheet(sr, with_unsized=True, all_fees=True) for sr in reads])
    warn = _uncached_formula_warning(str(path), counted, {id(u[0]): True for sr in reads for u in sr.unsized if u[2]},
                                     rows_of=lambda ln: at.get(id(ln), [])) if book.is_file else ""
    if warn:
        ml.warnings.append(warn)
    if has_lines and not problem:
        ml.warnings.extend(f"{t}。" for t in _total_problems(
            MaterialList(sheets=[_sheet_for_totals(sr) for sr in reads])))
    unknown = sum(sr.unknown for sr in reads)
    if unknown:
        ml.warnings.append(f"表里有 {unknown} 行没认出是什么。")
    left = 0 if with_unsized else dropped_pieces(reads)
    if left:
        ml.warnings.append(f"表里有 {left} 片玻璃宽高没写成数，没收进来。")
    cancelled = list(dict.fromkeys(no for sr in reads for _r, no in sr.cancelled if no))
    if any(sr.cancelled for sr in reads):
        n = sum(len(sr.cancelled) for sr in reads)
        ml.warnings.append(f"表上 {n} 片不做了（划掉 / 作废），没收" + (f"：{'、'.join(cancelled)}。" if cancelled else "。"))
    return Reading(ml=ml, problem=problem, seen=seen, reads=reads, doc=doc, sheets=used, cancelled=cancelled)


def _sheet_for_totals(sr):
    """拿去跟表上合计对账的那一张：宽高写全的每一片，加上排在合计上面、宽高没写成数却写着自己面积的那几片（面积照算进合计，
    2026-11-09 复核 sheets-5）；没写面积的、排在合计下面的不算。读法收不收它们都这么对（缺省读法另说少收了几片）。"""
    from bll.formats import table_rows as tr

    ms = tr.material_sheet(sr, with_unsized=True, all_fees=True)
    taken = tr.unsized_ids(sr, ms)
    ms.lines = [ln for ln in ms.lines if id(ln) not in taken or (not taken[id(ln)] and _line_area(ln) is not None)]
    return ms


def missing_pieces(got: Reading) -> str:
    """照列读出来的逐片可能少了几片的原因（空串 = 收全了）；整理页接管逐片之前问它（`sheet_facts._read_material`）。
    - 宽高没写成数、排在合计上面的玻璃（`dropped_pieces`：缺省读法不收它们，2026-11-01 比对组组10）；
    - 客户的表（不是固定版式）逐行面积（没有面积合计看片数）对不上表上的合计（2026-12-03 用户拍板组12：「面积或片数对不上合计
      就不接管」；第三笔把合计对不上挪进 `warnings` 时漏了这一头，12-16 补回）；
    - 有几行没认出是什么（认行没问成、模型漏列了），表上又没有能对的合计——少没少收看不出来。对得上合计的，没认出的那几行
      就不是玻璃（组2 委外单「生产单号 / 订单交期」那几行）。2026-12-16 比对组组4 第二遍：10 片宽写成「1555+1955」的梯形
      模型没列，程序接管了剩下 19 行。
    固定版式（厂里自己的单据）只看第一条：合计对不上是原件的事（2026-12-15 第二笔 ①）。"""
    left = dropped_pieces(got.reads)
    if left:
        return f"有 {left} 片玻璃宽高没写全"
    if got.fixed or got.ml is None:
        return ""
    for s, sr in zip(got.ml.sheets, got.reads):
        off = _count_off(s)
        if off:
            return off
        if off is None and sr.unknown:
            return f"「{s.sheet_name}」有 {sr.unknown} 行没认出是什么，表上没有合计可对"
    return ""


def dropped_pieces(reads) -> int:
    """缺省读法没收的玻璃：排在合计上面、宽高没写成数（写成字、空着）的那几片（`table_rows.SheetRead.unsized`）。
    排在合计下面的不算（组2 那份合同把第二份委外单的玻璃排在第一个「总计」下面，缺省读法本来就不收，2026-11-09）。"""
    return sum(1 for sr in reads for u in sr.unsized if not u[2])


def _grids(path: Path, fmt: str = "") -> list | None:
    """这份表每张工作表的格子（文件框里没勾的那几张不要、整张空的不要）。打不开交 None。
    `fmt` 没给就按内容判（`sniff.sheet_format`：云端取回的文件没有后缀、改过名的表照读）。"""
    from bll.check.table_read import read_grids

    if not fmt:
        from bll.formats.sniff import sheet_format

        try:
            fmt = sheet_format(path)
        except Exception:  # noqa: BLE001 - 判不出照后缀读
            fmt = ""
    got = read_grids(path, fmt=fmt)          # 不抛：读不出交 []
    if not got:
        return None
    return [(str(g[0]), g[1]) for g in got if any(any(str(c or "").strip() for c in row) for row in g[1])]


def _fixed(path: Path) -> Reading | None:
    """知识库「单据格式」认得出的（`parsers/format_sheet`，厂里自己写的读法）照它读；认不出交 None。
    每一行宽、高、数量都读出来了就算读对了：合计对不上是原件的事，写进 `warnings`、不拿它去问模型——问了也改不了原件
    （2026-12-15 第二笔，整理页那张订单表 8.90 那一格；第三笔起照列读的那条路同一个判法）。"""
    from bll.parsers.xls_material import read_by_formats

    try:
        ml = read_by_formats(str(path))
    except Exception as exc:  # noqa: BLE001 - CSV、打不开：不是这种单据
        print(f"[column_map] {path.name} 不按单据格式读: {exc!r}", file=sys.stderr, flush=True)
        return None
    if not any(s.lines for s in ml.sheets):
        return None
    problem = _line_problem(ml)
    if not problem:
        ml.warnings.extend(f"{t}。" for t in _total_problems(ml))
    return Reading(ml=ml, problem=problem, fixed=True)


def _uncached_cells(path: Path) -> dict[str, set]:
    """xlsx 里公式格没有算好的值（程序生成、没被 Excel 存过）的那几格：{工作表名: {(行, 列)}}（0 起，与 `_grids` 的格子
    同一个下标）；不是 xlsx（老 BIFF 的公式恒带值）、读不了交空。一行都没读成时拿它说原因：宽高全是这种格子，读出来整列
    是空的；读成了的拿它逐行核那句「因此缺失」（`xls_material._uncached_formula_warning`）。"""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"PK\x03\x04":
                return {}
        from openpyxl import load_workbook

        from bll.formats.sheet_pick import keep

        wf = load_workbook(str(path), read_only=True, data_only=False)
        wv = load_workbook(str(path), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - 判不了就不说
        return {}
    out: dict[str, set] = {}
    try:
        for ws in wf.worksheets:
            if not keep(path, ws.title) or ws.title not in wv.sheetnames:
                continue
            for r, (rf, rv) in enumerate(zip(ws.iter_rows(), wv[ws.title].iter_rows())):
                for c, (cf, cv) in enumerate(zip(rf, rv)):
                    if cf.data_type == "f" and cv.value is None:
                        out.setdefault(ws.title, set()).add((r, c))
    except Exception:  # noqa: BLE001
        return {}
    finally:
        wf.close()
        wv.close()
    return out


def _given_up(path: Path, tried: list[Reading], got: Reading) -> Reading:
    """几种读法都没过自检：交读得最全的那一份；一行都没读全的不交读出来的东西（`ml` 空着），公式格没有算好的值就照实说是它
    （`told`）。"""
    best = _best(tried)
    if best is not None:
        return best
    if got.ml is not None:
        got = Reading(why=got.problem or got.why or _NOT_FOUND, recalled=got.recalled, asked=got.asked,
                      unasked=got.unasked, told=got.told)
    n = sum(len(v) for v in _uncached_cells(path).values())
    if n:
        got.why = got.told = f"这份表里有 {n} 个公式格没有算好的值，读出来是空的。"
    return got


def _best(tried: list[Reading]) -> Reading | None:
    """几种读法都没过自检：交宽高数量读全了的行最多的那一份（一样多的照先后：固定版式、记下的、问来的）。
    照列读的（记下的、问来的）一行读全了的都没有，不算读出来了（宽是 1、2 这种小表照列读出来的，2026-12-15 第二笔核对框
    那两张小表）；固定版式照列位读、照留（组2 那份合同两片玻璃原件上数量空着）。"""
    got = [r for r in tried if r.ml is not None and (r.fixed or _whole_lines(r.ml) > 0)]
    return max(got, key=lambda r: _whole_lines(r.ml)) if got else None


def _own(path: Path, grids, **how) -> Reading | None:
    """自家导出时记下的读法（`own_reading`）核得上就照它读（第 2～5 步照旧）；没记、核不上交 None。不记表头：表头是自家模板的。"""
    from bll.formats import own_reading

    got = own_reading.answers(path, grids)
    if got is None:
        return None
    maps = _maps_from_answer(got[0], grids)
    if not maps:
        return None
    read = _read(path, grids, maps, rows_answer=got[1], **how)
    read.own = True
    if not read.ok:
        print(f"[column_map] {path.name} 照记着的读法读了没过自检：{read.problem or read.why}", file=sys.stderr, flush=True)
    return read


@contextlib.contextmanager
def without_model():
    """这一段里（这一个线程上）`read_material` 不问模型：只照单据格式与记下的表头读，认行也不问（见文件头「不问模型的地方」）。"""
    before = getattr(_LOCAL, "off", False)
    _LOCAL.off = True
    try:
        yield
    finally:
        _LOCAL.off = before


@contextlib.contextmanager
def guessing_size_order():
    """这一段里（这一个线程上）宽高写在同一格、表头没说先后、本厂也没定规则的那一列不扔：照书写先后摆成前宽后高，
    交回的字典里 `used` 记着猜没猜过（调用方记成程序替人定的、录之前人逐行核对）。只有录进 ERP 读合同这么用。"""
    before = getattr(_LOCAL, "guess_size", None)
    holder = {"used": False}
    _LOCAL.guess_size = holder
    try:
        yield holder
    finally:
        _LOCAL.guess_size = before


def read_material(path, *, ask=None, ask_rows=None, conn=None, fmt: str = "", all_fees: bool = False,
                  with_unsized: bool = False, model: bool = True, tiers: bool = False) -> Reading:
    """读一份 Excel 表（见文件头「怎么读」）。`ask(提示词) -> dict`：认表问模型的办法、`ask_rows`：认行的，不给都用 `ask_model`
    （会打网，只在后台线程里调）；`conn`：记下的表头在哪个库（不给就自己开一条）；`fmt`：按内容判出来的格式（云端取回的文件可能
    没有后缀）；`all_fees`：只读得出金额、金额也没有的附加计费也收（导入、重解析、核对框，`table_rows.Fee.bucket`）；
    `with_unsized`：没写全宽高的玻璃也收成料单行（只有核对框）；`tiers`：合同那一读（只有尺寸档也算读成，不看单据格式）；
    `model=False`（或在 `without_model()` 里）：没记过的表头不问模型，照实说没读成（`Reading.unasked`），认行也不问。永不抛。"""
    p = Path(path)
    tried: list[Reading] = []
    grids = _grids(p, fmt)
    if grids:
        own = _own(p, grids, all_fees=all_fees, with_unsized=with_unsized, tiers=tiers)
        if own is not None:
            if own.ok:
                return own
            tried.append(own)
    if not tiers:
        fixed = _fixed(p)
        if fixed is not None:
            if fixed.ok:
                return fixed
            tried.append(fixed)
    if not grids:
        return _best(tried) or (Reading(why=UNREADABLE, told=UNREADABLE) if grids is None
                                else Reading(why="这份表格里没有格子"))
    with _asked_scope():
        return _by_columns(p, grids, tried, _Book(p), ask=ask, ask_rows=ask_rows, conn=conn, all_fees=all_fees,
                           with_unsized=with_unsized, model=model, tiers=tiers)


def read_grids(name, grids, *, maps: list[dict] | None = None, merged: dict | None = None, ask=None, ask_rows=None,
               conn=None, all_fees: bool = False, with_unsized: bool = False, model: bool = True,
               tiers: bool = False) -> Reading:
    """读调用方交来的格子（不是 Excel 的表，见文件头）：`name` 是这份文件（日志、问模型时说的名字，结果的 `source_file` 取它的
    文件名）；`grids` = [(表名, 格子)]，表名要各不相同；`maps` 给了就照它认列（[{"sheet", "header_row", "columns"}]，
    `columns` 同 `COLUMNS_PROMPT` 的写法），不问认表、不记；`merged` = {表名: 合并区}。其余同 `read_material`。永不抛。"""
    p = Path(str(name or "") or "表格")
    grids = [(str(n), g) for n, g in grids or [] if any(any(str(c or "").strip() for c in row) for row in g or [])]
    if not grids:
        return Reading(why="这份表格里没有格子")
    book = _Book(p, merged=merged or {})
    if maps is not None:
        asking = model and not getattr(_LOCAL, "off", False)
        with _asked_scope():
            got = _read(p, grids, [m for m in maps if isinstance(m, dict) and m.get("sheet") in dict(grids)],
                        rows_ask=(ask_rows if ask_rows is not None else ask_model) if asking else None,
                        all_fees=all_fees, with_unsized=with_unsized, tiers=tiers, book=book)
            _commit_asks(got)
            return got
    with _asked_scope():
        return _by_columns(p, grids, [], book, ask=ask, ask_rows=ask_rows, conn=conn, all_fees=all_fees,
                           with_unsized=with_unsized, model=model, tiers=tiers)


def _heads_only(p: Path, grids, rows_ask) -> Reading:
    """合同那一读（`tiers`）认表说没有玻璃明细表：整份交认行那一问，只收抬头（需方、日期、提货方式、加工要求……），逐片没有、
    `why` 照旧是没认出明细。合同一份只有抬头、明细另一份（2026-12-14 录进 ERP 两份并成一张录）原先靠 `contract_diff._fill_from_cells`
    按标签词补读，2026-12-16 第四笔 B3 那一道删了，挪到定义处。没问成、一样都没读出就是没认出。"""
    from bll.formats import table_rows as tr

    if rows_ask is None:
        return Reading(why=_NOT_FOUND)
    lays = [tr.Layout(name, grid, -1, 0, {}) for name, grid in grids]
    items, _why, doc = tr.ask_items(p.name, lays, rows_ask)
    reads = [sr for sr in (tr.read_layout(lay, items) for lay in lays) if sr.fields] if items else []
    return Reading(why=_NOT_FOUND, reads=reads, doc=doc if reads else "")


def _bare_followers(p: Path, grids, maps: list[dict], book: _Book) -> set[str]:
    """接在记下的那张后面、头一个不空的行就是一片玻璃的续表（PDF 第 2 页起不再印表头）：照那张的列读，不算没见过的表头
    （2026-12-16 第四笔 B0）。自己有表头、只是写法不一样的那张不算（它头上那一行不是一片玻璃），照样问。"""
    from bll.formats.table_rows import piece_like

    out = set()
    for chain in _layouts(p, grids, maps, book)[0]:
        for lay in chain[1:]:
            first = next((row for row in lay.grid if any(str(c or "").strip() for c in row)), None)
            if first is not None and piece_like(first, lay.col_at):
                out.add(lay.name)
    return out


def _by_columns(p: Path, grids, tried: list, book: _Book, *, ask, ask_rows, conn, all_fees: bool, with_unsized: bool,
                model: bool, tiers: bool) -> Reading:
    """照列读（文件头第 1～6 步）：记下的表头 → 没记过的问模型认表 → 认行、照做、自检。"""
    asking = model and not getattr(_LOCAL, "off", False)
    how = dict(rows_ask=(ask_rows if ask_rows is not None else ask_model) if asking else None,
               all_fees=all_fees, with_unsized=with_unsized, tiers=tiers, book=book)
    maps = _recall(_memory(conn), grids)
    if maps:
        # 记下的表头只盖住了几张、别的工作表的表头没见过：那几张照样问一次（用户「没见过的也问」；2026-12-15 真跑：
        # 百泰「合同+明细」的明细表头先从另一份记下了，合同那张尺寸档没问，整份不算合同了）。问的时候整本交给模型、只取
        # 没盖住的那几张：只交那几张，模型看不见明细那张，「同一批玻璃又写了一遍的只交一张」就判不了（S1 的「按配置尺寸
        # 汇总」被当成又一张明细）；整本问跟没记过时那一问是同一份提示词，同一个进程里不重复花钱
        covered = {m["sheet"] for m in maps}
        covered |= _bare_followers(p, grids, maps, book)
        rest = [(n, g) for n, g in grids if n not in covered]
        more: list[dict] = []
        if rest and asking:
            try:
                answer = ask_once(ask if ask is not None else ask_model, _prompt(p.name, grids))
                more = [m for m in _maps_from_answer(answer, grids) if m["sheet"] not in covered]
            except Exception as exc:  # noqa: BLE001 - 没问成：照记下的那几张读
                print(f"[column_map] {p.name} 没记过的几张对列没问成: {exc!r}", file=sys.stderr, flush=True)
        got = _read(p, grids, maps + more, **how)
        got.recalled, got.asked = True, bool(rest and asking)
        if got.ok:
            if more:
                _remember(conn, got.seen)
            _commit_asks(got)
            return got
        tried.append(got)
    if not asking:
        return _given_up(p, tried, Reading(why=_NOT_FOUND, unasked=True))
    try:
        answer = ask_once(ask if ask is not None else ask_model, _prompt(p.name, grids))
    except Exception as exc:  # noqa: BLE001 - 没问成：有读出来的交读得最全的，没有照实说
        why = str(exc) if isinstance(exc, AskFailed) and str(exc) else "没问成模型"
        print(f"[column_map] {p.name} 对列没问成: {exc!r}", file=sys.stderr, flush=True)
        return _best(tried) or Reading(why=why, unasked=True, told=why)
    maps = _maps_from_answer(answer, grids)
    if maps:
        got = _read(p, grids, maps, **how)
    elif tiers:
        got = _heads_only(p, grids, how["rows_ask"])
    else:
        got = Reading(why=_NOT_FOUND)
    got.asked = True
    if got.ok:
        _remember(conn, got.seen)
        _commit_asks(got)
        return got
    tried.append(got)
    return _given_up(p, tried, got)


__all__ = ["read_grids", "FORM_PREFIX", "ROLES", "MULTI_ROLES", "SIZE_ORDERS", "SIZE_UNIT_METERS", "COLUMNS_PROMPT", "UNREADABLE", "AskFailed", "Reading",
           "material_problem", "ask_model", "ask_once", "read_material", "without_model", "dropped_pieces",
           "missing_pieces"]
