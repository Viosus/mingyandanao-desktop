"""明言AI 这一轮回答的「依据」：把这一轮只读工具查库得来的成列记录原样摆成一份 xlsx（2026-10-21）。

定位：用户让调研黑湖科技的数据 Agent（「通过自然语言查询和分析报工记录，生成**可检查的**生产报表与筛选视图」），
拍板「可以全做」。明言AI 能调一大批只读工具查库，但工具结果只交给模型，人只看得到模型最后说的那句话——
「冠鲁这个月 3 单、合计 1283.86 ㎡」这种数，人没法自己核。所以这一轮回答用到了查库得来的成列记录时，
对话服务在回答下面附一张文件卡（`file_ready` 那条路，同 `convert_file` 交产物），点开就是这一份。

口径（每一条都有用例，`tests/test_chat_evidence_table.py`）：
1. **只收只读、碰库的工具**（`readonly=True` 且 `surface="data"`），**只收交回了「一串记录」的结果**：
   结果本身是一串 dict，或结果是 dict、其中某一格是一串 dict（判据只此一处：`records_of`，纯函数）。
   单个数、一句话、单独一条记录都不进表。另有几种工具交回的不是库里的记录（`NOT_RECORDS`）：
   联网查到的网上文字、软件用法说明、文件里的内容（读文件 / 读 Excel / 读图纸——那份文件人手里本来就有，
   而且 read_file 交回的「表格」是一串「表名 + 一大格行」，摆出来不是记录）。
2. **行 = 工具原样交给模型的那些记录，一行不多一行不少**。读的是这一轮 `messages` 里的 tool 消息——就是交给模型的
   那一份字，不另查库、不补字段，所以**价格照原样受门控**：工具交给模型的东西本来就过了 `can_see_price` /
   `price_allowed`，没权限时工具连那几格都不交，这里也就一格都多不出来。
   表头是记录里的字段（`FIELD_ZH` 能翻就翻，翻不了照原名）；单据类型码照 `customer_overview.doc_kind_zh` 翻，
   订单状态 / 来源码照 `card_text` 那两张表翻（只翻认得的码，已经是中文的原样）；null 写「未提供」（铁律 3）。
   数还是数（Excel 里能求和），套着的 list / dict 写成一格 JSON。
3. 文件落 `<data_root>/cache/chat_evidence/依据_<北京时间>.xlsx`（`bll.config.data_path`），**不登记进 files 表、不上云**
   ——它是这一轮回答的附件，不是业务文件。每张表最多 `MAX_ROWS_PER_TABLE` 行，截了在「说明」里写交回几行、放了几行
   （数据，不是提示）；一格超过 Excel 能放的字数也照实写截了几格。openpyxl 色值 8 位、不做列分组（铁律 8）；
   以「=」开头的字照字写（不当公式）；Excel 不认的控制字符去掉。
4. **什么时候附**（`should_attach`）：这一轮至少有一张表，且（各表合起来不少于 2 行，或模型最后的回答里有数字）。
5. 卡片上只有文件名（铁律 12）；**模型那一侧什么都不知道**——不改它看到的工具结果、不加一句「附了表」，
   前缀缓存与行为都不动（这份是收尾之后才从 messages 里读出来写的）。
6. 维护模式不附；联网查（`web_search`，网上的文字不是库里的记录）不进表。
7. 开关 `config/ai_routing.yaml` 的 `evidence_table`（`enabled()`），代码层缺省开（升级机器装机那天铺的
   ai_routing.yaml 没有这一格，读不到也要是开着的）；只认写明了关（false / no / off / 0 / 关）才关。

「说明」那张表（最前面）：这一轮的问题原话、北京时间（`bll.clock`），每张表一行——表名、工具的中文名（对话页
工具条那一份 `ToolStrip._NAME_ZH`，由界面层交进来：bll 不许 import ui，铁律 9）、调用参数、取自结果的哪一组、
工具交回几行、表里放了几行、同一结果里的数（「一共 120」「条数 20」这类，只收数，不收字——字那几格多半是
写给模型看的指路话，铁律 12「只给模型看的字不许再写到页面上」）。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

#: 每张表最多放几行（工具自己大多已经封顶在几十到两千行，这里是最后一道兜底）
MAX_ROWS_PER_TABLE = 5000
#: Excel 一格最多放多少个字
EXCEL_CELL_MAX = 32767
#: 开关的代码层缺省（`ai_routing.yaml` 的 `evidence_table`，老机器上的 yaml 没有这一格）
DEFAULT_ON = True
#: 落在数据盘的哪一格
FOLDER = ("cache", "chat_evidence")

#: 交回的不是库里记录的只读工具（口径 1）：网上的文字、用法说明、文件里的内容
NOT_RECORDS = frozenset({
    "web_search",          # 联网查到的网上文字（口径 6）
    "app_guide",           # 软件自带的用法说明
    "open_tools",          # 打开工具组，回的是组的用法
    "read_file",           # 文件里的内容：那份文件人手里有；「表格」是一串「表名 + 一大格行」，不是记录
    "excel_read",          # 同上
    "read_drawing_text",   # 同上（图上的文字与模块读出的玻璃）
    # 对文件 / 草稿算出来的分析，不是库里的记录（2026-10-21 主会话判的：依据表给人核的是「库里查回来的数」）
    "contract_diff",       # 员工合同与转出来的那份逐格对照
    "skill_check",         # 一条规则草稿和已生效规则之间的冲突
})

#: 字段名 → 中文（CONVENTIONS.md 的叫法）。翻不了照原名
FIELD_ZH = {
    "id": "编号", "file_id": "文件编号", "session_id": "对话编号", "key": "编号",
    # 2026-10-23 只用订单号：老结果里的 task_no / contract_no / doc_no（回放老对话）也一律叫订单号
    "task_no": "订单号", "contract_no": "订单号", "doc_no": "订单号", "order_no": "订单号", "order_id": "订单 id",
    "quality_grade": "质量等级", "customer": "客户名称", "project_name": "项目名称", "salesman": "业务员",
    "supplier": "供方", "order_date": "制单日期", "delivery_date": "交货日期", "packaging": "包装方式",
    "product_name": "产品名称", "total_qty": "总数量", "total_area_m2": "总面积", "total_perimeter_m": "总周长",
    "page_no": "页码", "seq": "序号", "glass_no": "玻璃编号", "product_config": "玻璃配置",
    "width_mm": "宽", "height_mm": "高", "qty": "数量", "area_m2": "面积", "piece_area_m2": "单件面积",
    "perimeter_m": "周长", "process_req": "加工要求", "flow_card": "流程卡号", "sheet_name": "工作表",
    "drawing_no": "玻璃加工图编号", "frame_drawing_no": "副框加工图编号", "remark": "备注",
    "remark_raw": "备注原文", "requirements_text": "加工要求", "unit_price": "单价", "amount": "金额",
    "doc_kind": "单据类型", "status": "状态", "source": "来源", "severity": "要紧程度", "rule_id": "规则",
    "where_text": "在哪儿", "message": "怎么回事", "expected": "应为", "actual": "实际",
    "created_at": "创建时间", "updated_at": "修改时间", "started_at": "开始时间", "summary": "摘要",
    "title": "标题", "name": "名称", "kind": "类型", "feature": "用在", "owner": "归属", "body": "正文",
    "level": "级别", "layout": "版式", "stage": "阶段", "count": "条数", "total_findings": "发现总数",
    "passed": "通过了没有", "note": "备注", "query": "查的是", "keyword": "关键词", "limit": "最多几条",
    "offset": "跳过几条", "top_k": "最多几段", "date_from": "起始日期", "date_to": "截止日期",
    "book_id": "价目表编号", "include_done": "连做完的", "drawing_nos": "图号",
    "material_lines": "料单行", "task_lines": "任务单行", "lines": "明细行",
    # 结果里那一串记录在哪一格（「说明」页的「哪一组」）
    "task_sheets": "任务单", "findings": "发现", "pages": "页", "rules": "规则", "hits": "条文",
    "links": "图号关联",
}

#: 单据类型以外认得的码（只翻认得的；已经是中文的原样）。要紧程度同 `bll/check/dismiss._SEVERITY_ZH`
_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "说明"}

_DIGIT = re.compile(r"[0-9０-９]")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
#: 结果里分组那一格的名字后面常带着写给模型看的括号话（「最近那一批（用户说「这几份」…指的就是它们）」），
#: 摆进表名与「说明」时只留括号前那一截
_PAREN_TAIL = re.compile(r"[（(].*$", re.S)
_FALSE_WORDS = ("false", "no", "off", "0", "关", "否")


@dataclass
class Table:
    """一张依据表：哪个工具、什么参数、取自结果的哪一组、那一串记录。"""

    tool: str
    arguments: str
    #: 结果是 dict 时那一串记录在哪一格；结果本身就是一串时为空
    group: str
    records: list
    #: 同一结果里与这串记录并排的数（「一共」「条数」这类），[(键, 数)]
    numbers: list = field(default_factory=list)
    #: 这一轮第几次工具调用（同一次调用的结果里有几组时，表名要带上组名才分得开）
    call: int = 0


# ---------------------------------------------------------------- 判据（纯函数）

def _is_records(value) -> bool:
    return (isinstance(value, list) and bool(value)
            and all(isinstance(x, dict) for x in value) and any(x for x in value))


def _parse(result):
    if isinstance(result, (list, dict)):
        return result
    text = str(result or "").strip()
    if not text or text[0] not in "[{":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def records_of(result) -> list[tuple[str, list, list]]:
    """一个工具结果里的成列记录：[(哪一组, 那一串 dict, 同一结果里的数)]。没有就是空列表。

    结果本身是一串 dict → 一组（组名空）；结果是 dict → 其中每一格是一串 dict 的各成一组（只看最外一层），
    同一 dict 里值是数的那几格（不含是 / 否）一并交出来；单个数、一句话、单独一条记录、空列表都不算。"""
    obj = _parse(result)
    if isinstance(obj, list):
        return [("", obj, [])] if _is_records(obj) else []
    if not isinstance(obj, dict):
        return []
    groups = [(str(k), v) for k, v in obj.items() if _is_records(v)]
    if not groups:
        return []
    numbers = [(str(k), v) for k, v in obj.items() if _is_number(v)]
    return [(k, v, list(numbers)) for k, v in groups]


def counts_as_records(name: str) -> bool:
    """这个工具交回的东西算不算库里的记录：只读、碰库（不是界面动作）、不在 `NOT_RECORDS` 里。"""
    if not name or name in NOT_RECORDS:
        return False
    from bll.ai.tools import TOOLS

    spec = TOOLS.get(name)
    return spec is not None and bool(spec.readonly) and getattr(spec, "surface", "data") == "data"


def collect(messages: list[dict]) -> list[Table]:
    """从这一轮的消息里读出依据表：assistant 发的工具调用与紧跟着的 tool 结果按调用编号配对。

    读的是**交给模型的那一份**（tool 消息的 content），一个字不改。历史里的 assistant 消息只有 role 与 content、
    没有 tool_calls（`chat_service._model_history`），所以读到的恒是这一轮的。编号在不同几次调用里重用也不会配错：
    只在上一条 assistant 发出的那几个里找。"""
    tables: list[Table] = []
    pending: list[tuple[str, str, str]] = []
    calls = 0
    for m in messages or []:
        role = m.get("role")
        if role == "assistant":
            pending = []
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                pending.append((str(c.get("id") or ""), str(fn.get("name") or ""),
                                str(fn.get("arguments") or "")))
        elif role == "tool":
            cid = str(m.get("tool_call_id") or "")
            hit = next((i for i, p in enumerate(pending) if p[0] == cid), None)
            if hit is None:
                continue
            _cid, name, arguments = pending.pop(hit)
            calls += 1
            if not counts_as_records(name):
                continue
            for group, records, numbers in records_of(m.get("content")):
                tables.append(Table(tool=name, arguments=arguments, group=group,
                                    records=records, numbers=numbers, call=calls))
    return tables


def should_attach(tables: list[Table], final: str) -> bool:
    """附不附（口径 4）：至少一张表，且各表合起来不少于 2 行、或回答里有数字。"""
    if not tables:
        return False
    rows = sum(len(t.records) for t in tables)
    return rows >= 2 or bool(_DIGIT.search(str(final or "")))


def enabled() -> bool:
    """`ai_routing.yaml` 的 `evidence_table`：没这一格、读不出都按开着；只认写明了关的才关。"""
    try:
        from bll.config import load_ai_routing_config

        raw = (load_ai_routing_config() or {}).get("evidence_table", DEFAULT_ON)
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        return DEFAULT_ON
    if raw is None:
        return DEFAULT_ON
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in _FALSE_WORDS


# ---------------------------------------------------------------- 写 xlsx

def _label(key: str) -> str:
    return FIELD_ZH.get(key, key)


def _group_label(key: str) -> str:
    head = _PAREN_TAIL.sub("", str(key or "")).strip()
    return _label(head) if head else ""


def _translate(key: str, value):
    """码 → 中文：单据类型一律走 `doc_kind_zh`；状态、来源、要紧程度只翻认得的码。"""
    if not isinstance(value, str):
        return value
    if key == "doc_kind":
        from bll.store.customer_overview import doc_kind_zh

        return doc_kind_zh(value)
    if key == "status":
        from bll.widgets.card_text import STATUS_ZH

        return STATUS_ZH.get(value, value)
    if key == "source":
        from bll.widgets.card_text import SOURCE_ZH

        return SOURCE_ZH.get(value, value)
    if key == "severity":
        return _SEVERITY_ZH.get(value, value)
    if key == "在哪儿":
        # order_files 那一格写给模型的括号话（「云端（读的时候自动取回）」）不进表：人要的是在哪儿（2026-10-21 复核，铁律 12）
        return _PAREN_TAIL.sub("", value).strip() or value
    return value


class _Writer:
    """往格子里写值：数照数写、是 / 否写成字、null 写「未提供」、套着的写成 JSON、超长的截掉并记个数。"""

    def __init__(self) -> None:
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        self._bad = ILLEGAL_CHARACTERS_RE
        self.clipped = 0

    def text(self, value) -> str:
        text = self._bad.sub("", str(value))
        if len(text) > EXCEL_CELL_MAX:
            self.clipped += 1
            text = text[:EXCEL_CELL_MAX]
        return text

    def put(self, ws, row: int, col: int, value) -> None:
        if value is None:
            value = "未提供"
        elif isinstance(value, bool):
            value = "是" if value else "否"
        elif isinstance(value, float) and not math.isfinite(value):
            value = str(value)
        elif isinstance(value, int) and abs(value) >= 10 ** 15:
            value = str(value)          # Excel 只认 15 位有效数字，再长就写错了
        elif isinstance(value, (list, dict)):
            value = json.dumps(value, ensure_ascii=False, default=str)
        if isinstance(value, (int, float)):
            ws.cell(row=row, column=col, value=value)
            return
        cell = ws.cell(row=row, column=col)
        cell.value = self.text(value)
        cell.data_type = "s"            # 「=」开头的照字写，不当公式


def _sheet_title(base: str, used: set) -> str:
    title = _SHEET_BAD.sub("", str(base or "")).strip().strip("'") or "表"
    title = title[:28]
    name, n = title, 2
    while name.casefold() in used or name.casefold() in ("说明", "history"):
        name = f"{title[:26]} {n}"
        n += 1
    used.add(name.casefold())
    return name


def _columns(records: list) -> list[str]:
    keys: list[str] = []
    for r in records:
        for k in r:
            if k not in keys:
                keys.append(k)
    return keys


def _headers(keys: list[str]) -> list[str]:
    out: list[str] = []
    for k in keys:
        label = _label(str(k))
        if label in out:
            label = f"{label}（{k}）"
        out.append(label)
    return out


def _args_text(arguments: str) -> str:
    text = str(arguments or "").strip()
    if not text or text == "{}":
        return "无"
    try:
        obj = json.loads(text)
    except ValueError:
        return text
    if not isinstance(obj, dict):
        return json.dumps(obj, ensure_ascii=False)
    if not obj:
        return "无"
    parts = []
    for k, v in obj.items():
        if isinstance(v, bool):
            v = "是" if v else "否"
        elif isinstance(v, list):
            v = "、".join(str(x) for x in v)
        elif isinstance(v, dict):
            v = json.dumps(v, ensure_ascii=False)
        parts.append(f"{_label(str(k))}：{v}")
    return "；".join(parts)


def _numbers_text(numbers: list) -> str:
    return "；".join(f"{_label(k)}：{v}" for k, v in numbers)


def _width(values) -> float:
    longest = 0
    for v in values:
        s = str(v if v is not None else "")
        n = sum(2 if ord(ch) > 0x2E7F else 1 for ch in s[:200])
        longest = max(longest, n)
    return float(max(6, min(longest + 2, 60)))


def _head_style(ws, row: int, ncols: int) -> None:
    from openpyxl.styles import Font, PatternFill

    fill = PatternFill(fill_type="solid", start_color="FFF0F0F3", end_color="FFF0F0F3")
    bold = Font(bold=True)
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = bold
        cell.fill = fill


def write_workbook(tables: list[Table], path: Path, *, question: str, when: str,
                   tool_names: dict | None = None) -> Path:
    """把这几张表写成一份 xlsx：最前面一张「说明」，之后每张表一页。"""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    names = tool_names or {}
    writer = _Writer()
    wb = Workbook()
    info = wb.active
    info.title = "说明"
    writer.put(info, 1, 1, "问题")
    writer.put(info, 1, 2, question or "")
    writer.put(info, 2, 1, "时间")
    writer.put(info, 2, 2, f"{when}（北京时间）")
    head = ["表", "工具", "调用参数", "哪一组", "工具交回几行", "表里放了几行", "同一结果里的数"]
    for c, h in enumerate(head, start=1):
        writer.put(info, 4, c, h)
    _head_style(info, 4, len(head))

    used: set = set()
    per_call: dict[int, int] = {}
    for t in tables:
        per_call[t.call] = per_call.get(t.call, 0) + 1
    info_rows: list[list] = []
    for t in tables:
        tool_zh = names.get(t.tool) or t.tool
        group = _group_label(t.group)
        # 同一次调用的结果里有几组（文件分两组列这种）：表名带上组名才分得开
        base = f"{tool_zh}·{group}" if group and per_call.get(t.call, 0) > 1 else tool_zh
        title = _sheet_title(base, used)
        ws = wb.create_sheet(title)
        records = t.records[:MAX_ROWS_PER_TABLE]
        keys = _columns(records)
        heads = _headers([str(k) for k in keys])
        for c, h in enumerate(heads, start=1):
            writer.put(ws, 1, c, h)
        _head_style(ws, 1, len(heads))
        for r, rec in enumerate(records, start=2):
            for c, k in enumerate(keys, start=1):
                if k in rec:
                    writer.put(ws, r, c, _translate(str(k), rec[k]))
        for c, k in enumerate(keys, start=1):
            sample = [heads[c - 1]] + [rec.get(k) for rec in records[:200]]
            ws.column_dimensions[get_column_letter(c)].width = _width(sample)
        ws.freeze_panes = "A2"
        info_rows.append([title, tool_zh, _args_text(t.arguments), group or "",
                          len(t.records), len(records), _numbers_text(t.numbers)])
    for r, row in enumerate(info_rows, start=5):
        for c, v in enumerate(row, start=1):
            writer.put(info, r, c, v)
    if writer.clipped:
        last = 5 + len(info_rows) + 1
        writer.put(info, last, 1, "截过字的格子")
        writer.put(info, last, 2, f"{writer.clipped} 格超过 Excel 一格能放的 {EXCEL_CELL_MAX} 个字，只放了前 "
                                  f"{EXCEL_CELL_MAX} 个字")
    widths = {1: 14, 2: 18, 3: 36, 4: 14, 5: 12, 6: 12, 7: 30}
    for c, w in widths.items():
        info.column_dimensions[get_column_letter(c)].width = w
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path


def target_path(stamp: str) -> Path:
    """`<data_root>/cache/chat_evidence/依据_<北京时间>.xlsx`；同一秒里已经有了就接 _2、_3。"""
    from bll.config import data_path

    folder = data_path(*FOLDER)
    path = folder / f"依据_{stamp}.xlsx"
    n = 2
    while path.exists():
        path = folder / f"依据_{stamp}_{n}.xlsx"
        n += 1
    return path


def offer(messages: list[dict], *, user_text: str, final: str, mode: str = "normal",
          tool_names: dict | None = None) -> dict | None:
    """这一轮该附依据就写出来，回 `file_ready` 的那一份 {file_id, name, path, note}；不附回 None。

    维护模式不附、开关关了不附、一张表都没有不附、行数与回答都够不上不附（口径 4、6、7）。"""
    if mode == "maintenance" or not enabled():
        return None
    tables = collect(messages)
    if not should_attach(tables, final):
        return None
    from bll import clock

    path = write_workbook(tables, target_path(clock.stamp()), question=user_text,
                          when=clock.now_str(), tool_names=tool_names)
    return {"file_id": None, "name": path.name, "path": str(path), "note": ""}
