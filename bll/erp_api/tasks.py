"""ERP 里的生产任务单：读一张订单的任务单、明细行、流程进度（2026-12-02，车间草稿本的 ERP 来源）。只读，零 Qt。

定位
----
排单的人用他自己的 ERP 账号（`session.ErpSession`）读生产任务单，交回**归一的 dict**——键名就是
`bll/shop/model.py` 里 `ShopTask` / `TaskRow` 的字段名，`bll/shop/sources.from_erp` 照着填。这里不 import `bll.shop`
（ERP 这一层在下面），所以任务单号只去空白、不改写，规范成「订单号.序」是 `sources` 的事。

ERP 的规矩（代码地图 31 号，2026-11-18 / 11-19 在真 ERP 上看到的）
--------------------------------------------------------------
- 订单号 JX + 9 位；订单**审到生效**（表头 `Placed` = T）那一刻 ERP 按「产品 + 工艺流程」拆成任务单 `JX….1`、`.2`；
  反审到制单时 ERP 把任务单删掉；人还能在 ERP「任务单管理」里再拆。
- **ERP 会把删掉的单号再发给别的新单**，所以读回来一律带订单内码（表头 `DJID` → `order_uid`）：号一样、内码不一样 = 另一张单。
- `Length` 是宽、`Width` 是高（订单明细上核过：ERP 编辑表格的列头 Length =「宽(弧长)」、Width =「高」）。

真 ERP 上探到的（2026-12-02 用一位营运的 ERP 账号只读探过，`tools/erp_task_probe.py` 加几次手工看值；锦绣前程）
------------------------------------------------------------------------------------------------
- 任务单清单 `/ProduceTask/List?sodjno=订单号`：`Id` 是任务单内码；`DJNo` 任务单号、`SoDJNo` 订单号、`ItemName`、`ZNum` 片数、
  `Wip`（第一片玻璃的工艺流程）、`SumWips`（夹层 / 中空的几片玻璃各自的流程，用「|」连）、`WGNum` / `WWGNum`（完工 / 未完工
  片数）、`CardNum`（流程卡张数）、`JHDate`、`PackType`、`QltyMem`、`CTName`、`ProjectName`。**行上没有所属订单内码**（照订单
  表头的 `DJID`）。顶层只有 success / records，**不回总条数**；不带订单号时只列最近几天没完工的。
  `IsFinished` **不是「走完了流程」**：一张流程全走完、已经发了货的任务单它照旧是 F（像入库标志），不拿它判。
- 任务单明细 `/SellOrder/TaskLine?djno=订单号`：每行 `DJNo` 是任务单号、`ID` 行内码（与 `/ProduceTask/Line` 同一个）、
  `SoLineId` 订单明细第几行（= 打印出来的「序」，照字串排：1、10、11…2）、`FLine` 只是这张任务单里的第几行、`Item` 玻璃编号
  （后面可能接「，10孔」）、`Length` 宽 `Width` 高 `Num` `ZMJ`、`WorkCnt`（这一行的加工要求，**图号写在这里**，例如
  「第四批、BT29、中空，图号BJG12」）、`Wip`；`FMemo` 见过都是空的，`DrawingNo` 那几格只在 `/ProduceTask/Line` 上有、见过都空着。
- 流程卡 `/StepCard/List?sodjno=订单号`：一张卡一行（一片一张；夹层 / 中空那种每片玻璃另有子卡 `….001P01`），`DJNo` 卡号
  （订单号.三位序），`PtDJNo` 所属任务单，`IsFinish`（T 走完 / B 做了一半 / F 没开始），`Wiping` 逐道工序的状态
  `切割|T|||,钢化|T|||11.29-兰迪雷霆,夹层合片|F|||,…`（T 做完、F 轮到了还没做、B 前面的还没做完）。**同一张卡会出好几行**
  （只差某一道后面的备注），按卡号并起来。**卡号的先后与明细行的先后对不上**（.001 可能是第 3 行）。
- 卡在哪一行：`/StepCard/Line?djno=卡号` 交回一行，`SoLineId` 对上明细行的 `SoLineId`。一张卡一次请求（约 0.04 秒），
  按「订单内码 + 卡号」记在进程里（`_CARD_LINES`），同步下一轮不再问。
- 订单表头 `/SellOrder/List?DJNo=` 的 `DJID`、`Placed`、`CTName`、`ProjectName`、`JHDate`、`PackType`、`QltyMem`、`DJDate`
  照旧；质量等级那一格三家候选键一个都不在（锦绣前程的单子没有），读不出就空着。
- 同一个账号再登一次**不会**把先登的那一处踢下线（两个会话都还能用）。
- 还没见过的：走完流程的任务单过多久从清单里消失（10 月的老单还在，`WWGNum` 是 0）；人在 ERP 里手工再拆任务单之后
  明细行与卡的样子（按任务单号认，应当照样分得开）。
- 改映射只改 `FIELD_MAP` 与几个路径常量；假 ERP（`tests/erp_fake.py`）照真 ERP 的样子出数据。

口径（别退回去）
--------------
- **出错照抛 `ErpError`，不交回空**：读不出和「没有」是两回事——车间那边拿「没有」当任务单被撤了。
  「ERP 明确说没有这张订单」「订单在、没审到生效」是 `read_order` 的 `state`，不是异常。
- **认不出每一行是哪张任务单的，整张订单不交**（抛）：按行上的任务单号认，认不出按任务单内码认，都没有而这张订单
  只有一张任务单才全归它；不照「产品 + 工艺流程」自己分（人在 ERP 里能再拆，分出来的未必是 ERP 那样）。
  有任务单而一行明细都没读到，同样抛——空白的任务单不许下到车间。
- **一个数都不编**：数字读不出是 None、字是空串；面积取 ERP 行上的合计，不拿宽高数量算。
- **单价金额读回来就丢**（`PRICE_KEYS` / `is_price_key`）：下车间的东西不带价，价不进任何返回值、日志、探查结果。
- `finished`：ERP 里这张任务单走完流程没有。**未完工片数 `WWGNum` 是 0 而完工片数 `WGNum` 大于 0** 才是走完；清单上没这两格时
  看它的流程卡是不是张张 `IsFinish` = T；都读不出是 None（不许当成没走完）。`IsFinished` 不用（见上）。
- `step_progress`：各道工序做完几张卡（`Wiping` 里这一道是 T 的卡 / 这张任务单流程里有这一道的卡），只是给排单的人看的数。
- 行的先后照 ERP 交回的先后，不重排。
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import timedelta

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

STATE_OK = "ok"                    # 订单在，任务单读到了（也可能一张都没有：`tasks` 是空的）
STATE_MISSING = "missing"          # ERP 明确说没有这张订单
STATE_NOT_PLACED = "not_placed"    # 订单在，没审到生效，任务单不存在

ORDER_LIST_PATH = "/SellOrder/List"
ORDER_LINE_PATH = "/SellOrder/Line"
TASK_LIST_PATH = "/ProduceTask/List"
#: 任务单明细：按**订单号**取这张订单全部任务单的明细行（行上 `DJNo` 是任务单号）
TASK_LINE_PATH = "/SellOrder/TaskLine"
WIP_DICT_PATH = "/BaseItem/ProDict"
#: 流程卡：按订单号列全部卡（一张卡可能出几行）；一张卡在哪一行要另问 `CARD_LINE_PATH`
CARD_LIST_PATH = "/StepCard/List"
CARD_LINE_PATH = "/StepCard/Line"

#: 订单表头（`/SellOrder/List` 的一行）：归一字段 → ERP 候选键（先到先得）
ORDER_FIELDS = {
    "order_no": ("DJNo",),
    "order_uid": ("DJID",),
    "placed": ("Placed",),
    "order_date": ("DJDate",),
    "customer": ("CTName",),
    "project": ("ProjectName",),
    "delivery_date": ("JHDate",),
    "packaging": ("PackType",),
    "quality": ("QltyLevel", "QltyGrade", "ZLDJ"),
    "remark": ("QltyMem",),
}
#: 任务单表头（`/ProduceTask/List` 的一行）。行上没有所属订单内码，`read_order` 照订单表头的 `DJID` 填
TASK_FIELDS = {
    "task_no": ("DJNo",),
    "order_no": ("SoDJNo",),
    "erp_uid": ("Id",),
    "product": ("ItemName",),
    "flow": ("Wip",),                # 第一片玻璃的流程（审核那条路 `approve.tasks_of` 照旧用它）
    "flows": ("SumWips",),           # 几片玻璃各自的流程，用「|」连；车间的图层照它合起来
    "pieces": ("ZNum",),
    "done_pieces": ("WGNum",),       # 完工片数
    "left_pieces": ("WWGNum",),      # 未完工片数（0 而完工片数 > 0 = 走完了流程）
    "delivery_date": ("JHDate",),
    "packaging": ("PackType",),
    "quality": ("QltyLevel", "QltyGrade", "ZLDJ"),   # 锦绣前程的单子上一个都没有，读不出就空着
    "remark": ("QltyMem",),
    "customer": ("CTName",),
    "project": ("ProjectName",),
}
#: 任务单明细的一行（`TASK_LINE_PATH` 的一行）
LINE_FIELDS = {
    "task_no": ("DJNo",),
    "task_uid": ("PtID", "TaskID"),  # 退路：行上没写任务单号时按任务单内码认（真 ERP 的行上写着任务单号，没见过这两格）
    "line_uid": ("ID",),
    "so_line": ("SoLineId",),        # 订单明细第几行；流程卡按它对到行
    "seq": ("SoLineId", "FLine"),    # 打印出来的「序」就是订单明细第几行
    "glass_no": ("Item",),
    "width_mm": ("Length",),         # ERP 的 Length 是宽
    "height_mm": ("Width",),         # ERP 的 Width 是高
    "qty": ("Num",),
    "area_m2": ("ZMJ",),
    "process_req": ("WorkCnt", "FMemo"),
    "drawing_no": ("DrawingNo",),
}
#: 流程卡（`CARD_LIST_PATH` 的一行；`CARD_LINE_PATH` 那一行只用 `so_line`）
CARD_FIELDS = {
    "card_no": ("DJNo",),
    "task_no": ("PtDJNo",),
    "order_no": ("SoDJNo",),
    "state": ("IsFinish",),
    "steps": ("Wiping",),
    "so_line": ("SoLineId",),
}
#: 字段映射只此一处：改映射只改这里（与上面几个路径常量）
FIELD_MAP = {"order": ORDER_FIELDS, "task": TASK_FIELDS, "line": LINE_FIELDS, "card": CARD_FIELDS}

#: 在真 ERP 上见过、核过意思的键（2026-12-02 探查，见文件头）；`FIELD_MAP` 里别的候选键是退路或别家 ERP 的写法
SEEN = {
    "order": frozenset({"DJNo", "DJID", "Placed", "DJDate", "CTName", "ProjectName", "JHDate", "PackType", "QltyMem"}),
    "task": frozenset({"DJNo", "SoDJNo", "Id", "ItemName", "Wip", "SumWips", "ZNum", "WGNum", "WWGNum", "JHDate",
                       "PackType", "QltyMem", "CTName", "ProjectName"}),
    "line": frozenset({"DJNo", "ID", "SoLineId", "FLine", "Item", "Length", "Width", "Num", "ZMJ", "WorkCnt", "FMemo",
                       "DrawingNo"}),
    "card": frozenset({"DJNo", "PtDJNo", "SoDJNo", "IsFinish", "Wiping", "SoLineId"}),
}

#: 单价金额类的键：读回来就丢
PRICE_KEYS = frozenset({
    "Price", "PFPrice", "PriceRMB", "UnitPrice", "FLPrice", "Amt", "ZAmt", "ZAmtRMB", "ZTaxAmt", "TaxAmt", "Tax",
    "SumAmt", "Amount", "Deposit", "Commission1", "YSAmt", "SKAmt",
})
_PRICE_KEY_RE = re.compile(r"price|amt|amount|money|deposit|commission|tax|cost", re.IGNORECASE)

NO_ORDER = "ERP 里没有 {no}。"
NOT_PLACED = "{no} 在 ERP 里还没审到生效，没有生产任务单。"
NO_TASKS = "{no} 在 ERP 里没有生产任务单。"
HAS_TASKS = "{no} 有 {n} 张生产任务单。"
NO_LINES = "ERP 没交回 {no} 的任务单明细。"
LINES_FAILED = "读不出 {no} 的任务单明细：{why}"
LINES_LOST = "{no} 的任务单明细里有 {n} 行认不出是哪张任务单的。"
TASK_EMPTY = "{task} 在 ERP 的任务单明细里一行都没有。"
CARDS_FAILED = "读不出 {no} 的流程卡：{why}"
CARD_LINE_FAILED = "读不出流程卡 {card} 在哪一行：{why}"

#: 一页要多少条；最多翻多少页（写坏的翻页不许转不出来）
PAGE_SIZE = 200
MAX_PAGES = 50
#: `recent_orders` 一页多少张订单、最多翻多少页
RECENT_PAGE = 100
RECENT_MAX_PAGES = 30

_SPACE_RE = re.compile(r"\s+")
_TASK_TAIL_RE = re.compile(r"^(.+)\.(\d{1,2})$")
_FLOW_SPLIT_RE = re.compile(r"[,，、;；|\s]+")
_CARD_LIKE_RE = re.compile(r"^\d{3,4}(\s*[,，、\-~]\s*\d{3,4})*$")
#: 卡号末尾的子卡记号（夹层 / 中空每片玻璃一张子卡：`….001P01`）
_CARD_TAIL_RE = re.compile(r"^(\d{3,})(P\d+)?$")
#: 这几种错整个探查都做不下去（没登上、没配、不许联网、连不上），不当成「这个接口不认」
_FATAL_CODES = ("login", "config", "blocked", "network", "stopped")


def is_price_key(key) -> bool:
    """这个键是不是单价金额类的（读回来就丢）。"""
    name = str(key)
    return name in PRICE_KEYS or bool(_PRICE_KEY_RE.search(name))


def _scrub(row: dict) -> dict:
    return {k: v for k, v in row.items() if not is_price_key(k)}


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _pick(row: dict, keys):
    """候选键里第一个有值的（None、空串不算有值；0 与 False 算）。都没有回 None。"""
    for key in keys:
        value = row.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        return value
    return None


def _first(row: dict, keys):
    """候选键里第一个**在行里**的那一格的原值（空着也照交）；都不在回 None。"""
    for key in keys:
        if key in row:
            return row[key]
    return None


def _num(value):
    from bll.numfmt import parse_num

    return parse_num(value)


def _int(value):
    number = _num(value)
    return int(number) if number is not None and float(number).is_integer() else None


def _no_key(text) -> str:
    """单号怎么比：全角折半角、去空白、大写；末尾一到两位的分单序去掉前导零（`.01` 与 `.1` 是同一张）。"""
    no = _SPACE_RE.sub("", unicodedata.normalize("NFKC", str(text or ""))).upper()
    tail = _TASK_TAIL_RE.match(no)
    return f"{tail.group(1)}.{int(tail.group(2))}" if tail else no


def _date(value) -> str:
    """日期写成 ISO；认不出照原文留着（不编）。"""
    from bll import dates

    got = dates.parse(value)
    return dates.iso(got) if got is not None else _text(value)


def _flow(text) -> list:
    """`切割,磨边,钢化` → 一道一项，照先后、去重。"""
    out: list = []
    for step in _FLOW_SPLIT_RE.split(_text(text)):
        if step and step not in out:
            out.append(step)
    return out


def _join_char(prof=None) -> str:
    """ERP「加工要求」一格里段与段之间用什么连（本厂资料 `erp.requirements_join`，缺省 `&`）。"""
    try:
        from bll.erp_api.settings import order_settings

        return str(order_settings(prof).get("requirements_join") or "&")
    except Exception:  # noqa: BLE001 - 本厂资料读不出按缺省
        return "&"


def _remark(text, join: str) -> str:
    """ERP 那一格 → 一段一行。"""
    parts = [part.strip() for part in _text(text).split(join)] if join else [_text(text)]
    return "\n".join(part for part in parts if part)


def _flows(text) -> list:
    """`SumWips`（几片玻璃各自的流程，用「|」连）→ 合起来的一串：第一片照原样，后面几片多出来的工序插在它在那一片里
    紧挨着的前一道后面（`钢化,中空` 与 `钢化,外协镀膜,中空` → `钢化,外协镀膜,中空`）。"""
    out: list = []
    for layer in _text(text).split("|"):
        prev = None
        for step in _flow(layer):
            if step in out:
                prev = step
                continue
            at = out.index(prev) + 1 if prev in out else (0 if prev is None and out else len(out))
            out.insert(at, step)
            prev = step
    return out


def _finished(row: dict):
    """这张任务单走完流程没有（只看任务单清单那一行）：未完工片数是 0 而完工片数大于 0。两格缺一格回 None
    （`read_order` 再看流程卡）。"""
    left = _num(_pick(row, TASK_FIELDS["left_pieces"]))
    done = _num(_pick(row, TASK_FIELDS["done_pieces"]))
    if left is None or done is None:
        return None
    return left <= 0 < done


def _task_head(row: dict) -> dict:
    """任务单清单的一行 → 归一的抬头（`rows` 还空着，表头几格缺的由 `read_order` 回订单表头取）。"""
    pieces = _int(_pick(row, TASK_FIELDS["pieces"]))
    wip = _text(_first(row, TASK_FIELDS["flow"]))
    flows = _flows(_pick(row, TASK_FIELDS["flows"])) or _flow(wip)
    return {
        "task_no": _text(_pick(row, TASK_FIELDS["task_no"])),
        "order_no": _text(_pick(row, TASK_FIELDS["order_no"])),
        "erp_uid": _text(_pick(row, TASK_FIELDS["erp_uid"])),
        "order_uid": "",
        "product": _text(_pick(row, TASK_FIELDS["product"])),
        "wip": wip,
        "flow": flows,
        "pieces": pieces,
        "pieces_raw": _first(row, TASK_FIELDS["pieces"]),
        "finished": _finished(row),
        "step_progress": {},
        "delivery_date": _date(_pick(row, TASK_FIELDS["delivery_date"])),
        "packaging": _text(_pick(row, TASK_FIELDS["packaging"])),
        "quality": _text(_pick(row, TASK_FIELDS["quality"])),
        "remark": _text(_pick(row, TASK_FIELDS["remark"])),
        "customer": _text(_pick(row, TASK_FIELDS["customer"])),
        "project": _text(_pick(row, TASK_FIELDS["project"])),
        "rows": [],
    }


def _task_seq(task: dict) -> int:
    tail = _no_key(task.get("task_no")).rpartition(".")[2]
    return int(tail) if tail.isdigit() else 0


def _total(data):
    """清单回的总条数（有才信）。"""
    if not isinstance(data, dict):
        return None
    for key in ("total", "totalCount", "Total", "results"):
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            return int(value)
    return None


def _all_pages(session, path: str, params: dict) -> list:
    """一份清单翻页取全。翻页参数没在真 ERP 上探过，所以不信「一页多少条」：下一页从已经拿到的条数起（`start`），
    一直翻到空页、翻到这一页没有一条新的（服务器不认翻页、每次交回同一批）、或拿够了它说的总数为止。"""
    out: list = []
    seen = set()
    for page in range(1, MAX_PAGES + 1):
        data = session.get_json(path, dict(params, page=page, start=len(out), limit=PAGE_SIZE))
        rows = catalog.records(data)
        fresh = 0
        for row in rows:
            mark = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
            if mark not in seen:
                seen.add(mark)
                out.append(row)
                fresh += 1
        total = _total(data)
        if not fresh or (total is not None and len(out) >= total):
            break
    return out


def order_head(session, order_no):
    """ERP 里这张订单的表头（去掉了单价金额那几格）；ERP 说没有回 None。读不出照抛。"""
    want = _no_key(order_no)
    if not want:
        return None
    rows = catalog.records(session.get_json(ORDER_LIST_PATH, {"DJNo": _text(order_no), "page": 1, "start": 0,
                                                              "limit": 5}))
    for row in rows:
        if _no_key(_pick(row, ORDER_FIELDS["order_no"])) == want:
            return _scrub(row)
    return None


def list_tasks(session, order_no) -> list:
    """这张订单在 ERP 里的生产任务单（归一的抬头，照分单序排；`rows` 空着）。翻页取全；只留所属订单正是这一张的。
    **读不出照抛 `ErpError`**——没有任务单才是 []。"""
    want = _no_key(order_no)
    if not want:
        return []
    out: list = []
    seen = set()
    for raw in _all_pages(session, TASK_LIST_PATH, {"sodjno": _text(order_no)}):
        row = _scrub(raw)
        if _no_key(_pick(row, TASK_FIELDS["order_no"])) != want:
            continue
        head = _task_head(row)
        key = _no_key(head["task_no"])
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(head)
    return sorted(out, key=_task_seq)


def order_task_rows(session, order_no) -> list:
    """这张订单全部任务单的明细行（ERP 原样的行，去掉了单价金额）。接口不认、回来的不是数据：抛带原因的 `ErpError`。"""
    no = _text(order_no)
    try:
        data = session.get_json(TASK_LINE_PATH, {"djno": no})
    except ErpError as exc:
        if exc.code in ("http", "data", "refused"):
            raise ErpError(LINES_FAILED.format(no=no, why=exc.said), code=exc.code) from exc
        raise
    return [_scrub(row) for row in catalog.records(data)]


def _owners(raw: list, tasks: list, order_no: str) -> dict:
    """每一行明细归哪张任务单：{任务单号（比较用的写法）: [行…]}。先按行上的任务单号认；一行都认不出再按任务单内码认；
    还认不出而这张订单只有一张任务单，全归它。有一行归不了就抛（不照产品与工艺流程自己分）。"""
    by_no = {_no_key(t.get("task_no")): t for t in tasks}
    by_uid = {_text(t.get("erp_uid")): key for key, t in by_no.items() if _text(t.get("erp_uid"))}
    if not raw:
        raise ErpError(NO_LINES.format(no=order_no), code="data")

    def by_number(row):
        for key in LINE_FIELDS["task_no"]:
            got = _no_key(row.get(key))
            if got in by_no:
                return got
        return ""

    def by_inner(row):
        for key in LINE_FIELDS["task_uid"]:
            got = by_uid.get(_text(row.get(key)))
            if got:
                return got
        return ""

    owner = [by_number(row) for row in raw]
    if not any(owner):
        owner = [by_inner(row) for row in raw]
    if not any(owner) and len(by_no) == 1:
        owner = [next(iter(by_no))] * len(raw)
    lost = owner.count("")
    if lost:
        raise ErpError(LINES_LOST.format(no=order_no, n=lost), code="data")
    out: dict = {key: [] for key in by_no}
    for key, row in zip(owner, raw):
        out[key].append(row)
    return out


def _line(row: dict) -> dict:
    """明细的一行 → 归一的一行（键名同 `TaskRow`）。图号另有一格而加工要求里没写它时，照任务单上印的样子接在后面。"""
    req = _text(_pick(row, LINE_FIELDS["process_req"]))
    drawing = _text(_pick(row, LINE_FIELDS["drawing_no"]))
    if drawing and drawing not in req:
        req = f"{req} 图号：{drawing}".strip()
    return {
        "line_uid": _text(_pick(row, LINE_FIELDS["line_uid"])),
        "seq": _int(_pick(row, LINE_FIELDS["seq"])),
        "glass_no": _text(_pick(row, LINE_FIELDS["glass_no"])),
        "width_mm": _num(_pick(row, LINE_FIELDS["width_mm"])),
        "height_mm": _num(_pick(row, LINE_FIELDS["height_mm"])),
        "qty": _int(_pick(row, LINE_FIELDS["qty"])),
        "area_m2": _num(_pick(row, LINE_FIELDS["area_m2"])),
        "process_req": req,
        "so_line": _text(_pick(row, LINE_FIELDS["so_line"])),
        "flow_cards": [],                # 这一行的流程卡号（去掉订单号的三位序），`read_order` 照流程卡填
    }


def task_lines(session, task: dict, *, rows=None, tasks=None) -> list:
    """一张任务单的明细行（归一的 dict，照 ERP 交回的先后）。`task` 是 `list_tasks` 交回的一项。
    `rows`（`order_task_rows` 取回的整张订单的行）与 `tasks`（这张订单全部任务单）给了就不再向 ERP 要。
    认不出哪几行是它的、它一行都没有：抛 `ErpError`。"""
    order_no = _text(task.get("order_no"))
    raw = order_task_rows(session, order_no) if rows is None else rows
    peers = list_tasks(session, order_no) if tasks is None else tasks
    mine = _owners(raw, peers, order_no).get(_no_key(task.get("task_no"))) or []
    if not mine:
        raise ErpError(TASK_EMPTY.format(task=_text(task.get("task_no"))), code="data")
    return [_line(row) for row in mine]


@dataclass
class OrderRead:
    """一张订单在 ERP 里读到的样子。`state`：`ok` / `missing`（ERP 说没有这张订单）/ `not_placed`（没审到生效）。
    `tasks` 每一项是归一的任务单 dict：task_no、erp_uid、product、flow、pieces、finished（True / False / None = 读不出）、
    step_progress、delivery_date、packaging、quality、remark、customer、project、rows（每行的键同 `TaskRow`）。"""

    order_no: str = ""
    state: str = STATE_OK
    order_uid: str = ""
    placed: bool = False
    tasks: list = field(default_factory=list)
    said: str = ""


def read_order(session, order_no, *, prof=None) -> OrderRead:
    """读一张订单的全部生产任务单。订单不在、没审到生效是结果（`state`）；读不出一律抛 `ErpError`。
    任务单上没有的那几格（客户、项目、交货日期、包装、质量等级、加工要求）回订单表头取。"""
    asked = _text(order_no)
    head = order_head(session, asked)
    if head is None:
        return OrderRead(order_no=asked, state=STATE_MISSING, said=NO_ORDER.format(no=asked))
    no = _text(_pick(head, ORDER_FIELDS["order_no"])) or asked
    uid = _text(_pick(head, ORDER_FIELDS["order_uid"]))
    placed = _text(_pick(head, ORDER_FIELDS["placed"])) == "T"
    tasks = list_tasks(session, no)
    if not tasks:
        if not placed:
            return OrderRead(order_no=no, state=STATE_NOT_PLACED, order_uid=uid, said=NOT_PLACED.format(no=no))
        return OrderRead(order_no=no, order_uid=uid, placed=True, said=NO_TASKS.format(no=no))
    raw = order_task_rows(session, no)
    join = _join_char(prof)
    for task in tasks:
        task["rows"] = task_lines(session, task, rows=raw, tasks=tasks)
        task["order_uid"] = uid                                   # 任务单行上没有所属订单内码，照订单表头
        task["remark"] = _remark(task["remark"] or _pick(head, ORDER_FIELDS["remark"]), join)
        task["delivery_date"] = task["delivery_date"] or _date(_pick(head, ORDER_FIELDS["delivery_date"]))
        for key in ("customer", "project", "packaging", "quality"):
            task[key] = task[key] or _text(_pick(head, ORDER_FIELDS[key]))
    _attach_cards(session, no, uid, tasks)
    return OrderRead(order_no=no, order_uid=uid, placed=placed, tasks=tasks, said=HAS_TASKS.format(no=no, n=len(tasks)))


# ---------------------------------------------------------------- 流程卡

def _clean(text) -> str:
    return _SPACE_RE.sub("", unicodedata.normalize("NFKC", str(text or ""))).upper()


def card_tail(card_no, order_no) -> str:
    """卡号去掉前面的订单号：`JX261130015.001` → `001`、`JX261113007.082P01` → `082P01`；不是这张订单的卡回空串。"""
    card, prefix = _clean(card_no), _clean(order_no) + "."
    if not card.startswith(prefix):
        return ""
    tail = card[len(prefix):]
    return tail if _CARD_TAIL_RE.match(tail) else ""


def card_base(tail) -> str:
    """子卡记号去掉：`082P01` → `082`（夹层 / 中空每片玻璃一张子卡，同一片的几张卡在同一行）。"""
    got = _CARD_TAIL_RE.match(_clean(tail))
    return got.group(1) if got else ""


def _wiping(text) -> list:
    """`切割|T|||,钢化|T|||11.29-兰迪雷霆,夹层合片|F|||` → [(工序, 状态)]，照先后；状态 T 做完、F 轮到了没做、B 前面的还没完。
    没有「|」的那一截（备注里的逗号）不算一道。"""
    out: list = []
    for part in _text(text).split(","):
        if "|" not in part:
            continue
        name, _bar, rest = part.partition("|")
        name = name.strip()
        if name:
            out.append((name, rest.split("|", 1)[0].strip().upper()))
    return out


#: 同一张卡出了几行时取哪个：卡上 `IsFinish` 做得最多的那个；一道工序上 T 压过 F、F 压过 B
_CARD_RANK = {"T": 3, "B": 2, "F": 1}
_STEP_RANK = {"T": 3, "F": 2, "B": 1}


def flow_cards(session, order_no) -> list:
    """这张订单的流程卡（照卡号排）：[{"card_no", "tail", "task_no", "state", "steps": [(工序, 状态)]}]。
    同一张卡出了几行并成一张。还没开卡回 []；读不出照抛 `ErpError`（带原因）。"""
    no = _text(order_no)
    want = _no_key(no)
    try:
        raw = _all_pages(session, CARD_LIST_PATH, {"sodjno": no})
    except ErpError as exc:
        if exc.code in ("http", "data", "refused"):
            raise ErpError(CARDS_FAILED.format(no=no, why=exc.said), code=exc.code) from exc
        raise
    merged: dict = {}
    for row in raw:
        owner = _no_key(_pick(row, CARD_FIELDS["order_no"]))
        card = _clean(_pick(row, CARD_FIELDS["card_no"]))
        tail = card_tail(card, no)
        if (owner and owner != want) or not tail:
            continue
        entry = merged.setdefault(card, {"card_no": card, "tail": tail, "task_no": "", "state": "", "steps": {}})
        entry["task_no"] = entry["task_no"] or _text(_pick(row, CARD_FIELDS["task_no"]))
        state = _text(_pick(row, CARD_FIELDS["state"])).upper()
        if _CARD_RANK.get(state, 0) > _CARD_RANK.get(entry["state"], 0):
            entry["state"] = state
        steps = entry["steps"]
        for name, step_state in _wiping(_pick(row, CARD_FIELDS["steps"])):
            if name not in steps or _STEP_RANK.get(step_state, 0) > _STEP_RANK.get(steps[name], 0):
                steps[name] = step_state
    out = []
    for entry in sorted(merged.values(), key=lambda e: (int(card_base(e["tail"]) or 0), e["tail"])):
        entry["steps"] = list(entry["steps"].items())
        out.append(entry)
    return out


#: 一张卡在哪一行：{(订单内码 或 订单号, 卡号): 订单明细第几行}。卡开出来之后不换行，进程里记着；太多了整个清掉重来
_CARD_LINES: dict = {}
_CARD_LINES_MAX = 200000
#: 一次 `card_lines` 最多新问几片（一片问一张卡就够：同一片的几张子卡在同一行）。三百多片的大单约十几秒
CARD_LOOKUP_MAX = 3000


def card_lines(session, cards: list, *, order_key: str) -> dict:
    """{卡号: 订单明细第几行（字串）}。一片只问一张卡（`CARD_LINE_PATH`），同一片的子卡跟着它；问过的记在 `_CARD_LINES`。
    这一次新问的超过 `CARD_LOOKUP_MAX` 片就不再问，剩下那几张卡不在结果里。读不出照抛 `ErpError`（带原因）。"""
    pieces: dict = {}
    for card in cards:
        pieces.setdefault((_no_key(card["task_no"]), card_base(card["tail"])), []).append(card["card_no"])
    out: dict = {}
    asked = 0
    for numbers in pieces.values():
        line = next((_CARD_LINES[(order_key, n)] for n in numbers if (order_key, n) in _CARD_LINES), None)
        if line is None:
            if asked >= CARD_LOOKUP_MAX:
                continue
            asked += 1
            first = numbers[0]
            try:
                rows = catalog.records(session.get_json(CARD_LINE_PATH, {"djno": first}))
            except ErpError as exc:
                if exc.code in ("http", "data", "refused"):
                    raise ErpError(CARD_LINE_FAILED.format(card=first, why=exc.said), code=exc.code) from exc
                raise
            line = next((_text(_pick(r, CARD_FIELDS["so_line"])) for r in rows if _text(_pick(r, CARD_FIELDS["so_line"]))),
                        "")
            if not line:
                continue
            if len(_CARD_LINES) >= _CARD_LINES_MAX:
                _CARD_LINES.clear()
            _CARD_LINES[(order_key, first)] = line
        for n in numbers:
            out[n] = line
    return out


def _piece_progress(cards: list) -> dict:
    """{任务单号（比较用的写法）: {"steps": {工序: {"done", "total"}}, "finished": True / False}}。按片算：同一片的几张卡里
    有这一道的都是 T，这一片这一道才算做完；`finished` = 这张任务单的卡张张 `IsFinish` = T。"""
    by_task: dict = {}
    for card in cards:
        task = by_task.setdefault(_no_key(card["task_no"]), {"pieces": {}, "states": []})
        task["pieces"].setdefault(card_base(card["tail"]), []).append(card)
        task["states"].append(card["state"])
    out: dict = {}
    for key, task in by_task.items():
        steps: dict = {}
        for piece in task["pieces"].values():
            seen: dict = {}
            for card in piece:
                for name, state in card["steps"]:
                    seen[name] = seen.get(name, True) and state == "T"
            for name, done in seen.items():
                cell = steps.setdefault(name, {"done": 0, "total": 0})
                cell["total"] += 1
                cell["done"] += 1 if done else 0
        out[key] = {"steps": steps, "finished": bool(task["states"]) and all(s == "T" for s in task["states"])}
    return out


def _attach_cards(session, order_no: str, order_uid: str, tasks: list) -> None:
    """读这张订单的流程卡：每一行挂上它的卡号，每张任务单挂上各道工序做完几片；任务单清单上读不出走没走完时照卡判。"""
    cards = flow_cards(session, order_no)
    if not cards:
        return
    lines = card_lines(session, cards, order_key=order_uid or _no_key(order_no))
    on_row: dict = {}
    for card in cards:
        line = lines.get(card["card_no"])
        if not line:
            continue
        bases = on_row.setdefault((_no_key(card["task_no"]), line), [])
        base = card_base(card["tail"])
        if base not in bases:
            bases.append(base)
    progress = _piece_progress(cards)
    for task in tasks:
        key = _no_key(task["task_no"])
        for row in task["rows"]:
            row["flow_cards"] = sorted(on_row.get((key, row["so_line"]), []), key=int)
        got = progress.get(key)
        if got:
            task["step_progress"] = got["steps"]
            if task["finished"] is None:
                task["finished"] = got["finished"]


def step_names(session) -> list:
    """ERP 工序字典里的工序名，照先后（同 `processes.wip_order`：按 `FLine`）；字典里先后是 0 的那几道
    （防火、几道外协）没有先后，照字典里的顺序排在最后。"""
    got = session.post_form(WIP_DICT_PATH, {"KindNo": ""})
    items = (got.get("BaseWip") or []) if isinstance(got, dict) else []
    ordered, loose = [], []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        name, line = _text(item.get("WipName")), _num(item.get("FLine"))
        if not name:
            continue
        if line is not None and line > 0:
            ordered.append((line, index, name))
        else:
            loose.append(name)
    out: list = []
    for name in [n for _line_no, _i, n in sorted(ordered)] + loose:
        if name not in out:
            out.append(name)
    return out


def recent_orders(session, days, *, placed_only: bool = False) -> list:
    """近 `days` 天开的订单号（按制单日期 `DJDate`，北京时间；照 ERP 交回的先后）。`placed_only`：只要审到生效的。
    **没在真 ERP 上探过**：`/SellOrder/List` 不带条件时的先后、翻页都是照别处的用法推的。一整页都比这几天早时，
    前面已经见过这几天里的单、或这一页自己看得出是新的在前，就停；清单要是旧的在前，一直翻到 `RECENT_MAX_PAGES` 页
    （订单比这多就拿不到最近的，交回的可能是 []）。日期读不出的那一张不算。读不出照抛 `ErpError`。"""
    from bll import clock, dates

    try:
        span = int(days)
    except (TypeError, ValueError):
        return []
    if span <= 0:
        return []
    since = clock.now().date() - timedelta(days=span)
    out: list = []
    seen = set()
    fetched = 0
    in_span = False                  # 见过这几天里的单没有（不管它审没审）
    for page in range(1, RECENT_MAX_PAGES + 1):
        data = session.get_json(ORDER_LIST_PATH, {"page": page, "start": fetched, "limit": RECENT_PAGE})
        rows = catalog.records(data)
        fetched += len(rows)
        fresh = old = 0
        page_days: list = []
        for raw in rows:
            no = _text(_pick(raw, ORDER_FIELDS["order_no"]))
            key = _no_key(no)
            if not key or key in seen:
                continue
            seen.add(key)
            fresh += 1
            day = dates.parse(_pick(raw, ORDER_FIELDS["order_date"]))
            if day is None:
                continue
            page_days.append(day)
            if day < since:
                old += 1
                continue
            in_span = True
            if placed_only and _text(_pick(raw, ORDER_FIELDS["placed"])) != "T":
                continue
            out.append(no)
        newest_first = len(page_days) >= 2 and page_days[0] > page_days[-1]
        total = _total(data)
        if not fresh or (old == fresh and (in_span or newest_first)) or (total is not None and fetched >= total):
            break
    return out


# ---------------------------------------------------------------- 只读探查（`tools/erp_task_probe.py`）

def _type_of(value) -> str:
    if isinstance(value, list):
        inner = sorted({key for item in value if isinstance(item, dict) for key in item})
        return f"list[dict({', '.join(inner)})]" if inner else "list"
    return type(value).__name__


def _hint(value, order_key: str) -> str:
    """一格的值长什么样（**不带值本身**）：订单号 / 任务单号 / 像流程卡号 / 像日期 / 带图号 / 像工艺流程。"""
    from bll import dates

    if not isinstance(value, str) or not value.strip():
        return ""
    key = _no_key(value)
    if key == order_key:
        return "订单号"
    if key.startswith(order_key + "."):
        return "任务单号" if _TASK_TAIL_RE.match(key) else "像流程卡号"
    if _CARD_LIKE_RE.match(value.strip()):
        return "像流程卡号"
    if "图号" in value:
        return "带图号"
    if dates.parse(value) is not None:
        return "像日期"
    steps = _flow(value)
    if len(steps) >= 2 and all(len(step) <= 8 for step in steps) and any(
            step in ("切割", "磨边", "钢化", "包装") for step in steps):
        return "像工艺流程"
    return ""


def _shape(rows: list, order_key: str) -> tuple:
    """这些行里每个键的类型与样子：({键: 类型}, {键: 样子})。单价金额类的键类型写成 `***`。"""
    types: dict = {}
    hints: dict = {}
    for row in rows[:200]:
        for key, value in row.items():
            if is_price_key(key):
                types[key] = "***"
                continue
            seen = types.setdefault(key, [])
            name = _type_of(value)
            if name not in seen:
                seen.append(name)
            hint = _hint(value, order_key)
            if hint and hint not in hints.setdefault(key, []):
                hints[key].append(hint)
    return ({k: v if isinstance(v, str) else "|".join(v) for k, v in types.items()},
            {k: "、".join(v) for k, v in hints.items() if v})


def _mapped(rows: list, fields: dict) -> dict:
    """归一字段 → 这些行里真有的那个候选键（没有是空串）。"""
    have = {key for row in rows for key in row}
    return {name: next((key for key in keys if key in have), "") for name, keys in fields.items()}


def probe(session, order_no) -> dict:
    """只读探查（全是 GET）：各接口交回的**键名与值的类型**，不带值；单价金额类的键打码。给 `tools/erp_task_probe.py` 用。
    交回 {"order_no", "calls": [{"name", "path", "params", "ok", "error", "count", "top", "keys", "hints"}],
    "mapping": {"order" / "task" / "line" / "card": {归一字段: 真有的候选键}}, "guessed": {…: [没在真 ERP 上见过的候选键]}}。
    哪个接口不认记在那一项的 `error` 里、接着探下一个；没登上、没配、连不上照抛。"""
    no = _text(order_no)
    order_key = _no_key(no)
    out: dict = {"order_no": no, "calls": [], "mapping": {},
                 "guessed": {part: sorted({key for keys in FIELD_MAP[part].values() for key in keys} - SEEN[part])
                             for part in FIELD_MAP}}

    def look(name: str, path: str, params: dict) -> list:
        entry = {"name": name, "path": path, "params": sorted(params), "ok": False, "error": "", "count": 0,
                 "top": {}, "keys": {}, "hints": {}}
        out["calls"].append(entry)
        try:
            data = session.get_json(path, params)
        except ErpError as exc:
            if exc.code in _FATAL_CODES:
                raise
            entry["error"] = exc.said
            return []
        rows = catalog.records(data)
        entry["ok"] = True
        entry["count"] = len(rows)
        if isinstance(data, dict):           # 顶层只看有哪几格（success / records / total…），行里的键在下面
            entry["top"] = {key: type(value).__name__ for key, value in data.items() if not is_price_key(key)}
        entry["keys"], entry["hints"] = _shape(rows, order_key)
        return rows

    heads = look("订单抬头", ORDER_LIST_PATH, {"DJNo": no, "page": 1, "start": 0, "limit": 5})
    tasks = look("任务单", TASK_LIST_PATH, {"sodjno": no, "page": 1, "start": 0, "limit": PAGE_SIZE})
    lines = look("任务单明细（按订单号）", TASK_LINE_PATH, {"djno": no})
    look("订单明细", ORDER_LINE_PATH, {"djno": no})
    look("任务单（不带订单号）", TASK_LIST_PATH, {"page": 1, "start": 0, "limit": 5})
    first = next((_text(_pick(row, TASK_FIELDS["task_no"])) for row in tasks
                  if _text(_pick(row, TASK_FIELDS["task_no"]))), "")
    if first:
        look("任务单明细（按任务单号）", TASK_LINE_PATH, {"djno": first})
        look("任务单自己的明细", "/ProduceTask/Line", {"djno": first})
    cards = look("流程卡", CARD_LIST_PATH, {"sodjno": no, "page": 1, "start": 0, "limit": PAGE_SIZE})
    card = next((_text(_pick(row, CARD_FIELDS["card_no"])) for row in cards
                 if _text(_pick(row, CARD_FIELDS["card_no"]))), "")
    card_rows = look("流程卡在哪一行", CARD_LINE_PATH, {"djno": card}) if card else []
    out["mapping"] = {"order": _mapped(heads, ORDER_FIELDS), "task": _mapped(tasks, TASK_FIELDS),
                      "line": _mapped(lines, LINE_FIELDS), "card": _mapped(cards + card_rows, CARD_FIELDS)}
    return out
