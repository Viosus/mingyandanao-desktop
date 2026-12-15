"""客户 Excel 表里「哪一列是什么」只此一处：模型看表头认列、程序照它取数并自检，同一种表头只问一次（2026-12-15）。

由来
----
用户 2026-12-15：「宽和高的这些表头现在是为什么不让模型读？这些东西模型一定是读的明白语义的，就不用管词语对应了」。
原先程序读客户料单按一张词表找列（`bll/parsers/xls_material._HEADER_KEYS`：「宽度」打头的是宽……），每碰上一种新写法
就往词表里加一个词；12-03 比对组组12（「宽度(L)/mm」读不出）加了「接管前先自检、读歪了问模型对列」，却只做进了整理；
解析入库（资源页导入、明言AI 解析入库、助手自己跑）照旧按词表读、不自检——12-15 助手真跑一份表头写「宽(mm)」「高(mm)」的
下单表，宽高全空、丢一行照样入库。用户拍板（问过，别再问）：**分两笔，先换解析入库与整理**（第一笔 900fecce），
**第二笔换核对框、合同逐片、备注回填、报价、整理页料单表**，词表随之删了（用户「继续」，2026-12-15）；
**同一种表头对过一次记下来，只问一次**。

怎么读（`read_material`）
------------------------
0. **固定版式照列位读**：厂里自己开的逐片表体（`parsers/piece_table`）、知识库「单据格式」认得出的（`parsers/format_sheet`）
   ——`xls_material.parse_material_list`（有一张像客户料单的它整份交回空的）。读出来过了自检就用，不问模型。
   `with_unsized`（只有核对框这么传）：判自检照普通读法，交出去的是连宽高空着的行也收的那一份（同 `parse_material_list`）。
1. **记得的先用**：每张表前 30 行里有一行（或上下两行合起来）逐字是记过的表头，照记下的列读，不问模型（`_recall`）。
2. **没记过的问一次模型**（`COLUMNS_PROMPT`）：每张表前 30 行、一格最多 40 个字；模型只说表头在第几行、每一样那一列的
   表头原文，不抄数、不算（铁律 1）。缺省问法 `ask_model`（零联网的测试在 conftest 里换成替身 `tests/probes_column_map`）。
3. **程序照它读**：列名要逐字在表头里、宽高数量单价这些列六成以上是数，不过就不照做（`ai_review.build_material_list` /
   `locate_columns`，核对页 AI 核对同一套）；合计 / 小计行、「产品名称：」分组行、附加计费行不算一片；表尾末尾一个数都
   没有的行（「批准：」落在编号那一列）去掉；表头上面的「项目名称：」、表尾「备注」、合计行的片数与面积照读（`_tail`）；
   只认出一列面积的，是单片的还是这一行合计的照算术定（`_settle_area`：「面积」两个字分不出，宽 × 高 × 数量算得出）；
   没有表头的单价列照公式认（`xls_material._price_by_formula`，组12）。同一个表头在别的工作表上也有的一并读，
   逐行一样的只留一张；自己没有表头、接在一张读成了的表后面的工作表照那张的列接着读、并进那一张（2026-12-07 用户第 10 条
   「多工作表的单据要读全」）。序号按读出来的先后重排。
4. **过自检**（`material_problem`）：每一行宽高都有且不小于 20 毫米、数量是正整数；有面积合计逐行加起来对得上，没有看片数。
   记得的那一份读不成或没过 → 再问一次模型；问来的过了自检才记下（`_remember`）。
5. 都不成交回读得最全的那一份（`Reading.problem` 说哪儿没过，由调用方定用不用）或没读成的原因（`Reading.why`）：
   整理照旧由模型整份读；解析入库照实说。连不上模型、又没记过：照实说（`Reading.unasked`），**不退回词表**。
   给人看的原因只放事实（`Reading.told`：没问成模型的原因、打不开、宽高全是没算好值的公式格），对列的细节只进日志。

不许问模型的地方（`without_model()` 里、或 `model=False`）只走第 0、1 步：按订单文件夹报价（2026-12 拍板「文件夹里的文件
直接读、不叫模型」，客户的表导入那一下已经认过、记下了）、合同表体的逐片明细（厂里开的固定版式，不为每一份尺寸档合同问一次）、
零联网的探针工具。

记在哪
------
公司库 `form_drafts` 一种表头一行：`form_key = "colmap:<表头指纹>"`、`order_id` 空、`title` = 表头原文、
`values_json` = {"header": [表头那一两行], "columns": {样: 列名}, "sheet": 头一回见到它的工作表名}。零 DDL（同 `chat-mode:`，
前缀不许有下划线——MySQL 的 LIKE 当通配）。表头之外的字（工程名、日期）不进指纹：同一家客户的下一份表照样认得。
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

from bll.numfmt import fmt_num

#: `form_drafts.form_key` 的前缀（不许有下划线）
FORM_PREFIX = "colmap:"
#: 模型可以说的那几样（`ai_review.build_material_list` 认的列名，核对页 AI 核对同一套）
ROLES = ("glass_no", "width_mm", "height_mm", "qty", "product_config", "piece_area_m2", "total_area_m2",
         "unit_price", "drawing_no", "frame_drawing_no", "remark")
#: 交给模型看几行、几张表、一格最多几个字（只为认表头，用不着整张表）；记下的表头也只在前这么多行里找
_MAP_ROWS, _MAP_SHEETS, _MAP_CELL = 30, 8, 40
#: 宽、高小于这么多毫米的不是一片玻璃——多半是把数量、序号读成了宽（外协单下面那张「单片」小表照上面主表的列位读，宽读成 1）
_MIN_SIDE_MM = 20
_NOTE_CONT_RE = re.compile(r"^\d+、")
_WS_RE = re.compile(r"[\s　]+")
_NOT_FOUND = "这份表格里没认出逐片明细"
#: 一张工作表都打不开（`read_grids` 交回空的）：调用方拿它认「打不开」与「打开了没认出」
UNREADABLE = "这份表格打不开或读不了（文件损坏、加了密，或者不是表格）"
#: `without_model()` 里这一个线程上不问模型（同 `sheet_pick` 的写法：线程各管各的）
_LOCAL = threading.local()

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


def material_problem(ml) -> str:
    """读出来的这份料单能不能接管逐片：空串 = 能；不能回一句原因。

    每一行宽、高都要有、都不小于 `_MIN_SIDE_MM`，数量是正整数；表上有面积合计的、逐行面积加起来要对得上（每行留两位小数的尾差
    按行数放宽）；没有面积合计、有片数合计的，片数要对得上。**先看面积**：哈尔滨华腾那份员工合同表尾片数写 28、逐行加起来 34，
    面积逐分对得上——读得一行不差，按片数拦就是误伤。"""
    lines = [ln for s in ml.sheets for ln in s.lines]
    if not lines:
        return "一行逐片都没读出来"
    for i, ln in enumerate(lines, 1):
        if not _side_ok(ln.width_mm) or not _side_ok(ln.height_mm):
            return f"第 {i} 行没读出宽或高"
        if not _qty_ok(ln.qty):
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


def _whole_lines(ml) -> int:
    """宽、高、数量都读出来了的行数：几种读法都没过自检时挑读得最全的那一份。"""
    return sum(1 for s in ml.sheets for ln in s.lines
               if _side_ok(ln.width_mm) and _side_ok(ln.height_mm) and _qty_ok(ln.qty))


# ---------------------------------------------------------------- 问模型

def ask_model(prompt: str) -> dict:
    """问一次模型「哪一列是什么」（文字模型、要 JSON、不开思考链）。没问成抛 `AskFailed`。**会打网**，只在后台线程里调。"""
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
            name = names[0] if len(names) == 1 else ""
        if not name or any(m["sheet"] == name for m in out):
            continue
        raw = t.get("columns") if isinstance(t.get("columns"), dict) else {}
        cols = {k: str(v).strip() for k, v in raw.items() if k in ROLES and str(v or "").strip()}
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
        cols = data.get("columns") if isinstance(data, dict) else None
        if isinstance(cols, dict):
            cols = {k: str(v) for k, v in cols.items() if k in ROLES and str(v or "").strip()}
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


# ---------------------------------------------------------------- 照列读

def _num(text):
    from bll.check.ai_review import _num as num  # noqa: PLC2701 - 同一份「这一格是不是数」

    return num(text)


def _cell(row, ci) -> str:
    if ci is None or ci < 0 or ci >= len(row):
        return ""
    return str(row[ci] or "").strip()


def _settle_area(lines, col_at: dict) -> dict:
    """只认出一列面积时，它是单片的还是这一行合计的照算术定：宽 × 高（÷ 100 万）对得上的是单片，再乘数量对得上的是合计；
    数量都是 1 的分不出，照列名。改了就把那一列挪到对的那一样上，交回改过的列。"""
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
        for ln in lines:
            ln.total_area_m2, ln.piece_area_m2 = ln.piece_area_m2, None
        out["total_area_m2"] = out.pop("piece_area_m2")
    elif has_total and piece > total:
        for ln in lines:
            ln.piece_area_m2, ln.total_area_m2 = ln.total_area_m2, None
        out["piece_area_m2"] = out.pop("total_area_m2")
    return out


def _tail(sheet, body, col_at: dict) -> None:
    """表体里的合计行（片数、面积）与表尾「备注」（续行「2、…」）；见「技术要求」就停（原先客户料单那条读法的口径）。"""
    for row in body:
        texts = [str(c or "").strip() for c in row if str(c or "").strip()]
        if not texts:
            continue
        first = _compact(texts[0])
        if first.startswith("技术要求"):
            break
        if first.startswith(("合计", "总计")):
            q = _num(_cell(row, col_at.get("qty")))
            a = _num(_cell(row, col_at.get("total_area_m2")))
            if q is not None and float(q).is_integer():
                sheet.total_qty = int(q)
            if a is not None:
                sheet.total_area_m2 = a
            continue
        if first.startswith("备注") or (sheet.notes and _NOTE_CONT_RE.match(texts[0])):
            sheet.notes.append(texts[0])


def _project(rows) -> str:
    """表头上面「项目名称：…」那一格（折行的空白去掉）。"""
    for row in rows:
        for c in row:
            t = _compact(c)
            if t.startswith("项目名称"):
                return t.split("：", 1)[-1].split(":", 1)[-1]
    return ""


def _price_by_formula(path: Path, name: str, header_idx: int, span: int, col_at: dict, lines) -> None:
    """表头里没认出单价、却有一列表头空着的数每一行都写明「金额 = 这一列 × 面积合计」：照 `xls_material._price_by_formula`
    认（2026-12-03 组12），认出来每一行的单价就填上了。打不开就算了。"""
    if "unit_price" in col_at or "total_area_m2" not in col_at or not lines:
        return
    from bll.check.table_read import _xls_open  # noqa: PLC2701 - 同一个开表的办法
    from bll.parsers.xls_material import _price_by_formula as by_formula  # noqa: PLC2701 - 同一份认法

    try:
        sh = _xls_open(path).sheet_by_name(name)
        by_formula(sh, str(path), header_idx, header_idx + span, dict(col_at), list(lines),
                   [int(ln.seq) - 1 for ln in lines])
    except Exception as exc:  # noqa: BLE001 - 不是 xls / xlsx、打不开：单价照空
        print(f"[column_map] {path.name}「{name}」没认公式里的单价: {exc!r}", file=sys.stderr, flush=True)


def _read_one(path: Path, name: str, grid, mapping: dict, *, continued: bool = False):
    """照一张表的列读：(MaterialSheet, 表头那一两行) 或 (None, 为什么没读成)。`continued`：`grid` 前面接的是上一张的表头。"""
    from bll.check.ai_review import build_material_list, locate_columns

    cols = dict(mapping.get("columns") or {})
    preferred = int(mapping.get("header_row") or 0)
    part, why = build_material_list(grid, {"header_row": preferred, "columns": cols}, sheet=name, source=path.name)
    if part is None:
        return None, why
    sheet = part.sheets[0]
    # 表尾的「制表 / 审核 / 批准」那一行有一格落在编号那一列（卢旺达那份「批准：」），读成了一片一个数都没有的玻璃：
    # 只去掉**末尾**这种行；夹在中间的照留——留着就过不了自检，宁可不接管也不悄悄删一行
    while sheet.lines and all(getattr(sheet.lines[-1], k) is None for k in ("width_mm", "height_mm", "qty")):
        sheet.lines.pop()
    if not sheet.lines:
        return None, "按这个映射一行明细都读不出来"
    header_idx, span, col_at = locate_columns(grid, cols, preferred)
    col_at = _settle_area(sheet.lines, col_at)
    _tail(sheet, grid[header_idx + span:], col_at)
    if not continued:
        sheet.project_name = _project(grid[:header_idx])
        _price_by_formula(path, name, header_idx, span, col_at, sheet.lines)
    return sheet, _key_rows(grid, header_idx, span)


def _same_header_elsewhere(grids, maps: list[dict]) -> list[dict]:
    """模型（或记下的）说了的表头在别的工作表上逐字也有：那几张照同一套列一并读（与记下的表头那条路一样——
    同一份文件第一次问模型、第二次照记下的读，读出来的一样多）。"""
    from bll.check.ai_review import locate_columns

    by_name = dict(grids)
    local: dict[str, dict] = {}
    for m in maps:
        grid = by_name.get(m["sheet"])
        found = locate_columns(grid, m["columns"], int(m.get("header_row") or 0)) if grid is not None else None
        if found is not None:
            local.setdefault(_fingerprint(_key_rows(grid, found[0], found[1])), {"columns": dict(m["columns"])})
    done = {m["sheet"] for m in maps}
    return list(maps) + _recall(local, [(n, g) for n, g in grids if n not in done])


def _read(path: Path, grids, maps: list[dict]) -> Reading:
    from bll.check.ai_review import locate_columns
    from schemas.order import MaterialList

    maps = _same_header_elsewhere(grids, maps)
    by_sheet = {m["sheet"]: m for m in maps}
    sheets, seen, keys, whys = [], [], [], []
    last = None                          # (上一张读成的表, 它的表头那一两行, 它的映射)
    for name, grid in grids:
        m = by_sheet.get(name)
        sheet, info = _read_one(path, name, grid, m) if m is not None else (None, "")
        if sheet is not None:
            key = sorted((str(ln.glass_no), ln.width_mm, ln.height_mm, ln.qty) for ln in sheet.lines)
            if key in keys:
                last = None
                continue                 # 同一批玻璃在另一张表里又写了一遍
            keys.append(key)
            sheets.append(sheet)
            if not any(s[0] == info for s in seen):
                seen.append((info, dict(m["columns"]), name))
            found = locate_columns(grid, m["columns"], int(m.get("header_row") or 0))
            last = (sheet, grid[found[0]:found[0] + found[1]], m)
            continue
        if m is not None:
            whys.append(f"「{name}」{info}")
            print(f"[column_map] {path.name}「{name}」照列没读成：{info}", file=sys.stderr, flush=True)
        # 自己没有表头、接在一张读成了的表后面：照那张的列接着读，并进那一张（合计写在最后一张上时管的是整串）
        if last is not None and locate_columns(grid, last[2]["columns"]) is None:
            more, _rows = _read_one(path, name, last[1] + list(grid),
                                    {"header_row": 1, "columns": last[2]["columns"]}, continued=True)
            if more is not None and any(ln.width_mm is not None and ln.height_mm is not None for ln in more.lines):
                head = last[0]
                head.lines.extend(more.lines)
                head.notes.extend(more.notes)
                head.total_qty = more.total_qty if more.total_qty is not None else head.total_qty
                head.total_area_m2 = more.total_area_m2 if more.total_area_m2 is not None else head.total_area_m2
                continue
        last = None
    if not sheets:
        return Reading(why="；".join(whys) or _NOT_FOUND)
    for s in sheets:
        for i, ln in enumerate(s.lines, 1):
            ln.seq = i                   # 读的时候记的是表上第几行（认公式里的单价要它），交出去按先后
    ml = MaterialList(source_file=path.name, sheets=sheets,
                      project_name=next((s.project_name for s in sheets if s.project_name), ""),
                      has_price=any(ln.unit_price is not None for s in sheets for ln in s.lines))
    from bll.parsers.xls_material import _uncached_formula_warning  # noqa: PLC2701 - 同一句提醒

    warn = _uncached_formula_warning(str(path), ml)
    if warn:
        ml.warnings.append(warn)
    return Reading(ml=ml, problem=material_problem(ml), seen=seen)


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


def _fixed(path: Path, all_fees: bool, with_unsized: bool = False) -> Reading | None:
    """固定版式（厂里自己开的逐片表体、知识库「单据格式」认得出的）照列位读；不是这种版式交 None。
    `with_unsized`：自检照普通读法判，交出去的是连宽高空着的行也收的那一份（再读一遍，同原先核对框的做法）。
    每一行宽、高、数量都读出来了就算读对了：合计对不上是原件的事（`parse_material_list` 已经写进 `warnings`），不拿它去问模型——
    问了也改不了原件，模型那一份少认一列面积反倒「过了自检」（2026-12-15 第二笔，整理页那张订单表 8.90 那一格）。"""
    from bll.parsers.xls_material import parse_material_list

    try:
        ml = parse_material_list(str(path), all_fees=all_fees)
        if not any(s.lines for s in ml.sheets):
            return None
        problem = material_problem(ml)
        if problem and _whole_lines(ml) == sum(len(s.lines) for s in ml.sheets):
            problem = ""
        if with_unsized:
            again = parse_material_list(str(path), all_fees=all_fees, with_unsized=True)
            if any(s.lines for s in again.sheets):
                ml = again
    except Exception as exc:  # noqa: BLE001 - CSV、打不开：不是固定版式
        print(f"[column_map] {path.name} 不按固定版式读: {exc!r}", file=sys.stderr, flush=True)
        return None
    return Reading(ml=ml, problem=problem, fixed=True)


def _uncached_formulas(path: Path) -> int:
    """xlsx 里公式格没有算好的值（程序生成、没被 Excel 存过）的有几格；不是 xlsx、读不了交 0。
    一行都没读成时拿它说原因：宽高全是这种格子，读出来整列是空的（同 `xls_material._uncached_formula_warning` 那个坑）。"""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"PK\x03\x04":
                return 0
        from openpyxl import load_workbook

        from bll.formats.sheet_pick import keep

        wf = load_workbook(str(path), read_only=True, data_only=False)
        wv = load_workbook(str(path), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - 判不了就不说
        return 0
    n = 0
    try:
        for ws in wf.worksheets:
            if not keep(path, ws.title) or ws.title not in wv.sheetnames:
                continue
            for rf, rv in zip(ws.iter_rows(), wv[ws.title].iter_rows()):
                n += sum(1 for cf, cv in zip(rf, rv) if cf.data_type == "f" and cv.value is None)
    except Exception:  # noqa: BLE001
        return 0
    finally:
        wf.close()
        wv.close()
    return n


def _given_up(path: Path, tried: list[Reading], got: Reading) -> Reading:
    """几种读法都没过自检：交读得最全的那一份；一行都没读全的不交读出来的东西（`ml` 空着），公式格没有算好的值就照实说是它
    （`told`）。"""
    best = _best(tried)
    if best is not None:
        return best
    if got.ml is not None:
        got = Reading(why=got.problem or got.why or _NOT_FOUND, recalled=got.recalled, asked=got.asked,
                      unasked=got.unasked, told=got.told)
    n = _uncached_formulas(path)
    if n:
        got.why = got.told = f"这份表里有 {n} 个公式格没有算好的值，读出来是空的。"
    return got


def _best(tried: list[Reading]) -> Reading | None:
    """几种读法都没过自检：交宽高数量读全了的行最多的那一份（一样多的照先后：固定版式、记下的、问来的）。
    照列读的（记下的、问来的）一行读全了的都没有，不算读出来了（宽是 1、2 这种小表照列读出来的，2026-12-15 第二笔核对框
    那两张小表）；固定版式照列位读、照留（组2 那份合同两片玻璃原件上数量空着）。"""
    got = [r for r in tried if r.ml is not None and (r.fixed or _whole_lines(r.ml) > 0)]
    return max(got, key=lambda r: _whole_lines(r.ml)) if got else None


@contextlib.contextmanager
def without_model():
    """这一段里（这一个线程上）`read_material` 不问模型：只照固定版式与记下的表头读（见文件头「不许问模型的地方」）。"""
    before = getattr(_LOCAL, "off", False)
    _LOCAL.off = True
    try:
        yield
    finally:
        _LOCAL.off = before


def read_material(path, *, ask=None, conn=None, fmt: str = "", all_fees: bool = False, with_unsized: bool = False,
                  model: bool = True) -> Reading:
    """读一份 Excel 料单（见文件头「怎么读」）。`ask(提示词) -> dict`：问模型的办法，不给用 `ask_model`（会打网，
    只在后台线程里调）；`conn`：记下的表头在哪个库（不给就自己开一条）；`fmt`：按内容判出来的格式（云端取回的文件可能
    没有后缀）；`all_fees` / `with_unsized`：固定版式的读法（同 `parse_material_list`）；`model=False`（或在 `without_model()`
    里）：没记过的表头不问模型，照实说没读成（`Reading.unasked`）。永不抛。"""
    p = Path(path)
    tried: list[Reading] = []
    fixed = _fixed(p, all_fees, with_unsized)
    if fixed is not None:
        if fixed.ok:
            return fixed
        tried.append(fixed)
    grids = _grids(p, fmt)
    if not grids:
        return _best(tried) or (Reading(why=UNREADABLE, told=UNREADABLE) if grids is None
                                else Reading(why="这份表格里没有格子"))
    maps = _recall(_memory(conn), grids)
    if maps:
        got = _read(p, grids, maps)
        got.recalled = True
        if got.ok:
            return got
        tried.append(got)
    if not model or getattr(_LOCAL, "off", False):
        return _given_up(p, tried, Reading(why=_NOT_FOUND, unasked=True))
    try:
        answer = (ask if ask is not None else ask_model)(_prompt(p.name, grids))
    except Exception as exc:  # noqa: BLE001 - 没问成：有读出来的交读得最全的，没有照实说
        why = str(exc) if isinstance(exc, AskFailed) and str(exc) else "没问成模型"
        print(f"[column_map] {p.name} 对列没问成: {exc!r}", file=sys.stderr, flush=True)
        return _best(tried) or Reading(why=why, unasked=True, told=why)
    maps = _maps_from_answer(answer, grids)
    got = _read(p, grids, maps) if maps else Reading(why=_NOT_FOUND)
    got.asked = True
    if got.ok:
        _remember(conn, got.seen)
        return got
    tried.append(got)
    return _given_up(p, tried, got)


__all__ = ["FORM_PREFIX", "ROLES", "COLUMNS_PROMPT", "UNREADABLE", "AskFailed", "Reading", "material_problem",
           "ask_model", "read_material", "without_model"]
