"""待录入单：整理页转出合同 / 订单之后，把填好的那一份存成「等人录进 ERP」的一条（2026-10-24）。

用户拍板（2026-10-24，问过，别再问）：录入 ERP **从电脑版转出合同后发起**；插件那一侧**先只填、人在 ERP 里点保存**；
录完 ERP 自己出的 JX 号由插件写回这一单的 `orders.order_no`。录进 ERP 时手上没有单据、没有 JX 号——
所以这一条存的是**转出来的那份单据里的值**（客户、项目、日期、加工要求、逐片），不是 ERP 的号。

存在哪
------
`form_drafts(form_key = "erp-entry", order_id)`——同 `bll/forms.py` 的草稿表，零 DDL（共库上 `erpf_app` 没有建表权）。
一单一条（同一单再存一次就换掉原来那一份）。`values_json` 里：

    status      pending（待录入）/ filled（插件填过表头）/ done（录完、JX 已写回）
    layout      contract / contract_flat / order（哪一种单据转出来的）
    customer / customer_no / project_name / salesman / order_date / delivery_date
    requirements  加工要求，一行一条（列表）
    items       逐片 [{glass_no, product_config, width_mm, height_mm, qty, unit_price, amount}]
    source_file 转出来的那份文件名；saved_by / saved_at；录完之后 order_no / done_by / done_at

读的另一头是插件的云端服务 `D:\\ERP拓展\\erp-assistant-cloud-server\\lib\\erp_entries.js`（列 pending / filled、
录完写回订单号——查重、镜像 `contract_no`、记更改记录，与 `bll/store/order_ops.fill_order_no` 同一口径，
那边用 SQL 写了一遍）。**两边的键名要一样**，改这里的键名要一起改那边。

口径
----
- **一个数都不编**（铁律 3）：值全部原样取自填好的 `FormResult.data`，缺的就空着；`customer_no` 只从本机
  「客户资料」（`customers.customer_no`，ERP 客户编号）按客户名查，查不到空着。
- **存之前要人确认**（铁律 2）：这是写操作，整理页弹 `ConfirmDialog` 把这几格原值回显（`summary_lines`），点了才存。
- 存了只说结果（铁律 12）：「已存为待录入单：…」；没有当前单就不存、说原因。
- 纯 bll、零 Qt（铁律 9）。
"""

from __future__ import annotations

import json
import sqlite3

from bll import clock

#: `form_drafts.form_key`；插件那边 `lib/erp_entries.js` 的 `FORM_KEY` 要逐字相同
FORM_KEY = "erp-entry"
#: 哪几种单据转出来的能存成待录入单（订货明细、对账单上没有表头那几格）
LAYOUTS = ("contract", "contract_flat", "order")
STATUS_ZH = {"pending": "待录入", "filled": "已填表头", "done": "已录入"}
#: 逐片一行里带过去的键（与 `FormResult.data["items"]` 同名）
ITEM_KEYS = ("glass_no", "product_config", "width_mm", "height_mm", "qty", "unit_price", "amount")
_HEAD_KEYS = ("customer", "project_name", "salesman", "order_date", "delivery_date")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _lines(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [x for x in (_s(v) for v in value) if x]
    return [x for x in (_s(v) for v in _s(value).splitlines()) if x]


def draft_from_form(data: dict, *, layout_key: str, source_file: str = "", customer_no: str = "",
                    salesman: str = "") -> dict:
    """把填好的 `FormResult.data` 收成一份待录入单（纯函数）。值原样取、缺的空着，一个数不补。
    `customer_no` / `salesman` 是调用方另查来的（客户资料 / 本机登录人），`data` 里有同名格时 `data` 的优先。"""
    data = dict(data or {})
    draft: dict = {"status": "pending", "layout": _s(layout_key), "source_file": _s(source_file)}
    for key in _HEAD_KEYS:
        draft[key] = _s(data.get(key))
    if not draft["salesman"]:
        draft["salesman"] = _s(salesman)
    draft["customer_no"] = _s(data.get("customer_no")) or _s(customer_no)
    draft["requirements"] = _lines(data.get("requirements"))
    items = []
    for row in data.get("items") or []:
        if not isinstance(row, dict):
            continue
        item = {key: _s(row.get(key)) for key in ITEM_KEYS}
        if any(item.values()):
            items.append(item)
    draft["items"] = items
    return draft


def summary_lines(draft: dict) -> list[str]:
    """确认窗里回显的那几行（铁律 2：参数原值回显）。缺的写「未提供」，逐片只摆前三行与总行数。"""
    draft = dict(draft or {})

    def cell(key: str) -> str:
        return _s(draft.get(key)) or "未提供"

    lines = [f"客户：{cell('customer')}", f"客户编号：{cell('customer_no')}", f"项目：{cell('project_name')}",
             f"订货：{cell('order_date')}", f"交货：{cell('delivery_date')}"]
    items = [r for r in (draft.get("items") or []) if isinstance(r, dict)]
    lines.append(f"明细：{len(items)} 行")
    for row in items[:3]:
        size = "×".join(x for x in (_s(row.get("width_mm")), _s(row.get("height_mm"))) if x)
        bits = [x for x in (_s(row.get("glass_no")), _s(row.get("product_config")), size,
                            f"{_s(row.get('qty'))} 片" if _s(row.get("qty")) else "") if x]
        lines.append("　" + "　".join(bits))
    if len(items) > 3:
        lines.append(f"　…还有 {len(items) - 3} 行")
    reqs = _lines(draft.get("requirements"))
    lines.append(f"加工要求：{len(reqs)} 条")
    return lines


def customer_no_for(conn: sqlite3.Connection, customer: str) -> str:
    """本机「客户资料」里这家的 ERP 客户编号；没录过、名字对不上就空串（不猜）。"""
    name = _s(customer)
    if not name or conn is None:
        return ""
    from bll.store.customers import get_customer

    row = get_customer(conn, name)
    return _s((row or {}).get("customer_no"))


def _actor() -> str:
    from bll.store.changelog import actor_name

    return actor_name()


def save(conn: sqlite3.Connection, order_id, draft: dict, *, title: str = "") -> tuple[int, str]:
    """存成这一单的待录入单（同一单原来那一份换掉）。返回 (草稿 id, 一句结果)。没有当前单抛 ValueError（调用方照实说）。"""
    if order_id is None:
        raise ValueError("没有当前单，没有存待录入单。")
    from bll.forms import load_draft, save_draft

    oid = int(order_id)
    before, _when = load_draft(conn, FORM_KEY, order_id=oid)
    payload = dict(draft or {})
    payload["status"] = "pending"
    payload["saved_by"] = _actor()
    payload["saved_at"] = clock.now_str()
    for key in ("order_no", "done_by", "done_at", "filled_by", "filled_at"):
        payload.pop(key, None)
    name = title or " ".join(x for x in (payload.get("customer"), payload.get("project_name")) if x) or "待录入单"
    did = save_draft(conn, FORM_KEY, payload, order_id=oid, title=name)
    said = f"已存为待录入单：{name}，{len(payload.get('items') or [])} 行明细。"
    if before:
        said += "这一单原来那份待录入单已换成这一份。"
    return did, said


def status_of(conn: sqlite3.Connection, order_id) -> str:
    """这一单的待录入单处在哪一步（pending / filled / done），没有是空串。"""
    if order_id is None:
        return ""
    from bll.forms import load_draft

    values, _when = load_draft(conn, FORM_KEY, order_id=int(order_id))
    return _s(values.get("status")) if values else ""


def list_entries(conn: sqlite3.Connection, statuses=("pending", "filled")) -> list[dict]:
    """库里的待录入单（给对话工具 / 自检看；插件那边自己读同一张表）。坏 JSON 的当 pending 摆出来。"""
    rows = conn.execute("SELECT id, order_id, title, values_json, updated_at FROM form_drafts WHERE form_key = ?"
                        " ORDER BY updated_at DESC, id DESC", (FORM_KEY,)).fetchall()
    out = []
    for row in rows:
        row = dict(row)
        try:
            values = json.loads(row.get("values_json") or "{}")
        except ValueError:
            values = {}
        values = values if isinstance(values, dict) else {}
        status = _s(values.get("status")) or "pending"
        if statuses and status not in statuses:
            continue
        out.append({"id": int(row["id"]), "order_id": row.get("order_id"), "title": _s(row.get("title")),
                    "status": status, "status_zh": STATUS_ZH.get(status, status), "draft": values,
                    "updated_at": _s(row.get("updated_at"))})
    return out
