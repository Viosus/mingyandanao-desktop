"""读 ERP 里的订单：按客户、日期范围或订单号列订单表头，读一张单的明细与它挂的销售合同明细（2026-12-14，只读，零 Qt）。

由来
----
用户 2026-12-14：「很多erp里面的信息不知道能不能读到，今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，
没有成功。」明言AI 原先读不了 ERP（`bll/erp_api` 只有录单那条路与车间读任务单），这一份是明言AI「ERP」那一组工具
（`bll/ai/erp_tools.py`）与按 ERP 的单出返利审批表（`bll/erp_rebate.py`）共用的读法。

真 ERP 上探到的（2026-12-14，`tools/erp_order_probe.py` 只读探两趟，锦绣前程）
------------------------------------------------------------------------
- 订单清单 `/SellOrder/List`：按客户 `CTName` / `ctname` / `CTNo` 服务端能筛；按日期是前端检索栏那两格 `dstart` / `dend`
  （YYYY-MM-DD），`datetype` 取 ''（单据日期）/ 'jh'（交货日期）/ 'tg'（审核日期），原样照 ERP 前端 `List.js`；
  **带日期范围时一次交回全部行、不翻页**（limit 不认，11 月整月 334 行一次给全）；不带日期时 ERP 自己只给最近几天 30 行；
  新的在前，顶层只有 success / records，没有 total。客户 + 11 月一次 42 行、客户与日期全对得上。
- 订单表头的几格：`DJNo` `DJID` `DJDate` `JHDate` `TGDate` `CTNo` `CTName` `ProjectName` `Placed` `SumNum` `SumMJ` `ZJSMJ`
  `ZTaxAmt`（价）`BizOpName` `PackType` `TransNo` `QltyMem`。
- 订单明细 `/SellOrder/Line?djno=`：`Length` = 宽、`Width` = 高（同录单那条路）、`Num`、`ZMJ`、`ZJSMJ`、`Price`（订单单价）、
  `PFPrice`（挂上的销售合同价）、`FLPrice`（返利平方单价，订单行上就有）、`TransNo`（销售合同 S 号）/ `TransID`（= 合同明细的
  `LID`）、`ItemName` / `ItemFName`、`Item`（楼层编号）、`WorkCnt`（加工要求，图号写在这里）。探到的那一行：订单行 FLPrice
  与合同行（`/SaleSoCtrl/Line?djno=S…` 里 LID = TransID 那一行）一样；订单行 Price 与 PFPrice 不一样或一边空。
- `/SaleSoCtrl/List` 的 CTName 服务端筛不了（这里不用它）。

口径（别退回去）
--------------
- **客户先在 ERP 客户档案里认**（`catalog.customers` + `match.match_customer`，归一后恰好一家启用的才算）：几家、没有都交回
  相近的几家给模型问人，**不替人挑**；认定了按 `CTNo` 筛。
- **服务端筛过的照样在本地逐行再核一遍**：客户编号逐字相等（行上没编号时客户名逐字相等）、那一种日期落在范围里，
  对不上的丢掉并记个数（`dropped`）——服务端按名字筛可能是「包含」，别把名字相近的另一家的单算进来。日期读不出的一行也丢。
- **不给日期范围又不给订单号的不读**（不带日期 ERP 只给最近几天，拿它当「全部」就是编）；给了起始没给截止，截止算今天；
  范围超过 `MAX_SPAN_DAYS` 天不读（一次全交回，太大一份）。给了订单号就只读那几单（客户与日期不再筛）。
- 一个数不编：读不出是 None、字是空串；出错照抛 `ErpError`（读不出和「没有」是两回事）。
- 状态 `Placed` 翻成中文（`PLACED_ZH`），没见过的码不显示原码。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

ORDER_LIST_PATH = "/SellOrder/List"
ORDER_LINE_PATH = "/SellOrder/Line"
CONTRACT_LINE_PATH = "/SaleSoCtrl/Line"

#: 日期类型：给模型 / 人看的名字 → (ERP `datetype` 的值, 表头里那一格)
DATE_TYPES = {"单据日期": ("", "DJDate"), "交货日期": ("jh", "JHDate"), "审核日期": ("tg", "TGDate")}
#: 别的叫法照认
DATE_TYPE_ALIASES = {"下单日期": "单据日期", "制单日期": "单据日期", "开单日期": "单据日期", "订单日期": "单据日期",
                     "交期": "交货日期", "生效日期": "审核日期"}
DEFAULT_DATE_TYPE = "单据日期"
#: 一次最多读多少天（带日期 ERP 一次全交回，不翻页）
MAX_SPAN_DAYS = 366
#: 一次最多点名几单
MAX_ORDER_NOS = 50
#: 认不出客户时最多列几家相近的
MAX_NEAR = 8

#: 审核状态（`Placed`）：T 审到生效、F 制单；按流程审批走到一半的那几级是数字
PLACED_ZH = {"T": "已审核", "F": "未审核"}

NEED_RANGE = "没给日期范围，也没给订单号，没有读 ERP。"


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _n(value):
    from bll.numfmt import parse_num

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return parse_num(_s(value))


def _day(value) -> date | None:
    from bll import dates

    text = _s(value)
    return dates.parse(text[:10]) if text else None


def _iso(value) -> str:
    from bll import dates

    return dates.iso(_day(value))


def placed_zh(code) -> str:
    """审核状态的中文；数字（按流程审批走到第几级）是「审核中」；认不出写「状态认不出」（不显示原码）。"""
    text = _s(code)
    if text in PLACED_ZH:
        return PLACED_ZH[text]
    if text.isdigit():
        return "审核中"
    return "状态认不出" if text else "未提供"


def date_type_of(text) -> str:
    """模型 / 人给的日期类型 → `DATE_TYPES` 里的名字；空的、认不出的回缺省（单据日期）。"""
    want = _s(text)
    want = DATE_TYPE_ALIASES.get(want, want)
    if want in DATE_TYPES:
        return want
    for name, (code, _key) in DATE_TYPES.items():
        if code and want.lower() == code:
            return name
    return DEFAULT_DATE_TYPE


# ---------------------------------------------------------------- 客户

@dataclass
class CustomerPick:
    item: dict | None = None                         # 认定的那一家（`catalog.CUSTOMER_KEYS` 那几格）
    candidates: list = field(default_factory=list)   # 认不定时相近的几家
    said: str = ""                                   # 认不定时那一句


def near_said(candidates: list) -> list[str]:
    """相近的几家摆成「名字（ERP 编号 X）」。"""
    return [f"{_s(c.get('CTName'))}（ERP 编号 {_s(c.get('CTNo'))}）" for c in candidates if _s(c.get("CTName"))]


def find_customer(session, name: str, *, max_hours: float = 24) -> CustomerPick:
    """在 ERP 客户档案里认这一家（名字、简称、ERP 编号都认）。恰好一家启用的才算认定；几家 / 没有交回相近的几家。"""
    from difflib import SequenceMatcher

    from bll.erp_api import match

    want = _s(name)
    if not want:
        return CustomerPick(said="没给客户。")
    known = catalog.customers(session, max_hours=max_hours)
    got = match.match_customer(want, want if want.isdigit() else "", known)
    if got.get("item") is not None:
        return CustomerPick(item=got["item"])
    cands = list(got.get("candidates") or [])
    if not cands:
        key = match.norm(want)
        scored = []
        for c in known:
            ratio = SequenceMatcher(None, key, match.norm(c.get("CTName"))).ratio()
            if ratio >= 0.5:
                scored.append((ratio, c))
        scored.sort(key=lambda x: -x[0])
        cands = [c for _r, c in scored]
    cands = cands[:MAX_NEAR]
    if cands:
        return CustomerPick(candidates=cands, said=f"ERP 客户档案里认不定「{want}」是哪一家。")
    return CustomerPick(said=f"ERP 客户档案里没有「{want}」。")


# ---------------------------------------------------------------- 订单表头

def head_of(row: dict) -> dict:
    """订单表头（`/SellOrder/List` 的一行）归一。价那一格（金额）照读，交不交给人由调用方按看价权限定。"""
    return {
        "order_no": _s(row.get("DJNo")),
        "uid": row.get("DJID"),
        "date": _iso(row.get("DJDate")),
        "delivery_date": _iso(row.get("JHDate")),
        "approved_date": _iso(row.get("TGDate")),
        "customer": _s(row.get("CTName")),
        "customer_no": _s(row.get("CTNo")),
        "project": _s(row.get("ProjectName")),
        "state": placed_zh(row.get("Placed")),
        "pieces": _n(row.get("SumNum")),
        "area": _n(row.get("SumMJ")),
        "settle_area": _n(row.get("ZJSMJ")),
        "amount": _n(row.get("ZTaxAmt")),
        "salesman": _s(row.get("BizOpName")),
        "packaging": _s(row.get("PackType")),
        "contract_no": _s(row.get("TransNo")),
        "remark": _s(row.get("QltyMem")),
    }


@dataclass
class OrderList:
    orders: list = field(default_factory=list)        # head_of 的几行（照 ERP 交回的先后：新的在前）
    customer: dict | None = None                       # 认定的客户
    candidates: list = field(default_factory=list)     # 客户认不定时相近的几家
    since: str = ""
    until: str = ""
    date_type: str = DEFAULT_DATE_TYPE
    dropped: int = 0                                   # 服务端交回、本地再核对不上丢掉的
    said: str = ""                                     # 一单都没读时的原因；点名的几单里有认不出的也写在这里

    @property
    def span_said(self) -> str:
        return f"{self.date_type} {self.since} 到 {self.until}" if self.since else ""


def _range(since, until) -> tuple[str, str, str]:
    """(起, 止, 不读的原因)。起没给 = 不读；止没给 = 今天。"""
    from bll import clock, dates

    a = _day(since)
    if a is None:
        if _s(since):
            return "", "", f"认不出起始日期「{_s(since)}」，没有读 ERP。"
        return "", "", "没给起始日期，没有读 ERP。" if _s(until) else NEED_RANGE
    b = _day(until) if _s(until) else _day(clock.today_str())
    if b is None:
        return "", "", f"认不出截止日期「{_s(until)}」，没有读 ERP。"
    if b < a:
        return "", "", f"截止日期 {dates.iso(b)} 早于起始日期 {dates.iso(a)}，没有读 ERP。"
    if (b - a).days + 1 > MAX_SPAN_DAYS:
        return "", "", f"日期范围超过 {MAX_SPAN_DAYS} 天，没有读 ERP。"
    return dates.iso(a), dates.iso(b), ""


def list_orders(session, *, customer: str = "", order_nos=(), since: str = "", until: str = "",
                date_type: str = "", max_hours: float = 24) -> OrderList:
    """按客户 + 日期范围（或只按日期范围）、或按订单号读订单表头。见文件头口径。出错抛 ErpError。"""
    out = OrderList(date_type=date_type_of(date_type))
    nos = [n for n in dict.fromkeys(_s(x) for x in (order_nos or ())) if n]
    if nos:
        said = []
        if len(nos) > MAX_ORDER_NOS:
            said.append(f"一次最多读 {MAX_ORDER_NOS} 单，后面 {len(nos) - MAX_ORDER_NOS} 单没读")
            nos = nos[:MAX_ORDER_NOS]
        for no in nos:
            rows = catalog.records(session.get_json(ORDER_LIST_PATH, {"DJNo": no, "page": 1, "start": 0, "limit": 5}))
            hit = next((r for r in rows if _s(r.get("DJNo")) == no), None)
            if hit is None:
                said.append(f"ERP 里没有 {no}")
            else:
                out.orders.append(head_of(hit))
        out.said = "；".join(said) + ("。" if said else "")
        return out
    out.since, out.until, why = _range(since, until)
    if why:
        out.said = why
        return out
    code, key = DATE_TYPES[out.date_type]
    params = {"page": 1, "start": 0, "limit": -1, "dstart": out.since, "dend": out.until}
    if code:
        params["datetype"] = code
    if _s(customer):
        pick = find_customer(session, customer, max_hours=max_hours)
        if pick.item is None:
            out.candidates, out.said = pick.candidates, pick.said
            return out
        out.customer = pick.item
        params["CTNo"] = _s(pick.item.get("CTNo"))
    rows = catalog.records(session.get_json(ORDER_LIST_PATH, params))
    lo, hi = _day(out.since), _day(out.until)
    seen = set()
    for row in rows:
        no = _s(row.get("DJNo"))
        if not no or (no, row.get("DJID")) in seen:
            continue
        seen.add((no, row.get("DJID")))
        if out.customer is not None:
            ctno, name = _s(row.get("CTNo")), _s(row.get("CTName"))
            mine = ctno == _s(out.customer.get("CTNo")) if ctno else name == _s(out.customer.get("CTName"))
            if not mine:
                out.dropped += 1
                continue
        day = _day(row.get(key))
        if day is None or not (lo <= day <= hi):
            out.dropped += 1
            continue
        out.orders.append(head_of(row))
    if not out.orders:
        who = f"客户「{_s(out.customer.get('CTName'))}」" if out.customer else ""
        out.said = f"ERP 里{who}{out.span_said}之间没有订单。"
    return out


# ---------------------------------------------------------------- 明细与销售合同

def line_of(row: dict) -> dict:
    """订单明细一行归一（`Length` 是宽、`Width` 是高）。价那几格照读，交不交给人由调用方定。"""
    return {
        "seq": _s(row.get("FLine")),
        "glass_no": _s(row.get("Item")),
        "product": _s(row.get("ItemName")) or _s(row.get("ItemFName")),
        "width_mm": _n(row.get("Length")),
        "height_mm": _n(row.get("Width")),
        "qty": _n(row.get("Num")),
        "area": _n(row.get("ZMJ")),
        "settle_area": _n(row.get("ZJSMJ")),
        "price": _n(row.get("Price")),
        "contract_price": _n(row.get("PFPrice")),
        "rebate_price": _n(row.get("FLPrice")),
        "contract_no": _s(row.get("TransNo")),
        "contract_line": _s(row.get("TransID")),
        "process_req": _s(row.get("WorkCnt")),
    }


def order_lines(session, order_no: str) -> list[dict]:
    """这一张单的明细（`line_of` 的几行，照 ERP 交回的先后）。出错抛 ErpError。"""
    no = _s(order_no)
    if not no:
        return []
    return [line_of(r) for r in catalog.records(session.get_json(ORDER_LINE_PATH, {"djno": no}))]


def contract_lines(session, contract_no: str) -> dict:
    """销售合同明细：{LID（字）: {"product", "price", "rebate_price"}}。出错抛 ErpError。"""
    no = _s(contract_no)
    if not no:
        return {}
    out: dict = {}
    for row in catalog.records(session.get_json(CONTRACT_LINE_PATH, {"djno": no})):
        lid = _s(row.get("LID"))
        if lid:
            out[lid] = {"product": _s(row.get("ItemName")), "price": _n(row.get("Price")),
                        "rebate_price": _n(row.get("FLPrice"))}
    return out


__all__ = ["DATE_TYPES", "ErpError", "OrderList", "CustomerPick", "find_customer", "list_orders", "order_lines",
           "contract_lines", "head_of", "line_of", "placed_zh", "date_type_of", "near_said", "NEED_RANGE"]
