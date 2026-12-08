"""待录入单：整理页转出合同 / 订单之后，把填好的那一份存成「等人录进 ERP」的一条（2026-10-24）。

用户拍板（2026-10-24，问过，别再问）：录入 ERP **从电脑版转出合同后发起**；插件那一侧**先只填、人在 ERP 里点保存**；
录完 ERP 自己出的 JX 号由插件写回这一单的 `orders.order_no`。录进 ERP 时手上没有单据、没有 JX 号——
所以这一条存的是**转出来的那份单据里的值**（客户、项目、日期、加工要求、逐片），不是 ERP 的号。

存在哪
------
`form_drafts(form_key = "erp-entry", order_id)`——同 `bll/forms.py` 的草稿表，零 DDL（共库上 `erpf_app` 没有建表权）。
一单一条（同一单再存一次就换掉原来那一份）。`values_json` 里：

    status      pending（待录入）/ filled（开始录了：老扩展「填过表头」，1.4.0 起「开始自动录」，2026-11-17 起也是
                程序直连 ERP 录到一半）/ done（录完、JX 已写回）
    erp_state   程序直连 ERP 录到哪一步（{djno, djid, step}，`bll/erp_api/order_push`）：JX 号一拿到就记，接着录同一张
    layout      contract / contract_flat / order（哪一种单据转出来的）
    customer / customer_no / project_name / salesman / order_date / delivery_date / delivery_mode
    requirements  加工要求，一行一条（列表）
    items       逐片 [{glass_no, product_config, width_mm, height_mm, qty, area_m2, unit_price, amount}]
    contract_extras  附加计费 [{name, qty, unit, unit_price, amount}]（副框按米、孔按个……）
    total_qty / total_area / total_amount / deposit / balance  合计与定金余款（单据上印的那几个数）
    source_file 转出来的那份文件名；saved_by / saved_at；开始录 entering_by / entering_at；录完之后 order_no / done_by / done_at / erp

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

2026-11-02 自动制单（扩展 1.4.0 的 `erp.order.*`，用户拍板「扩展点保存、录完自动写回 JX」）：
- 存的是**人在缺漏确认窗里补过之后**、真印到单据上的那一份（`any_export.render_plan` 挂回 `plan.final_data / final_values`），
  原先存的是补值之前的 `form.data`，人补的客户、日期、加工要求都不在里面；
- 业务员取单据上「业务经理」那一格（`values["salesman"]`），提货方式取 `values["delivery_mode"]`；
- 数字一律 `numfmt.fmt_num`（`1200.0` 写成 `1200`）——插件那边照字填进 ERP，带「.0」会被 ERP 当成另一个数；
- **这一单已经有订单号就不存**：有号 = ERP 里已经有这一单，再录就是两张。
"""

from __future__ import annotations

import json
import sqlite3

from bll import clock
from bll.numfmt import fmt_num

#: `form_drafts.form_key`；插件那边 `lib/erp_entries.js` 的 `FORM_KEY` 要逐字相同
FORM_KEY = "erp-entry"
#: 哪几种单据转出来的能存成待录入单（订货明细、对账单上没有表头那几格）
LAYOUTS = ("contract", "contract_flat", "order")


def layout_ok(layout) -> bool:
    """这一种单据转出来的能不能存成待录入单：`LAYOUTS` 那几种，外加本厂换过 / 新建、照合同或订单填的出单格式
    （2026-12-03，表头那几格与逐片同一种样子）。"""
    key = str(layout or "")
    if key in LAYOUTS:
        return True
    from bll.knowledge.model import family

    return family(key) in ("contract", "order")
STATUS_ZH = {"pending": "待录入", "filled": "正在录 ERP", "done": "已录入"}
#: 逐片一行里带过去的键（与 `FormResult.data["items"]` 同名）；插件 `iframe-web/app.js` 的 `LINE_ZH` 认的就是这几个
ITEM_KEYS = ("glass_no", "product_config", "width_mm", "height_mm", "qty", "area_m2", "unit_price", "amount")
#: 其中是数的那几格（写成给人看的数：去浮点噪声、不拖「.0」）
_ITEM_NUMBERS = frozenset({"width_mm", "height_mm", "qty", "area_m2", "unit_price", "amount"})
_HEAD_KEYS = ("customer", "project_name", "salesman", "order_date", "delivery_date")
#: 附加计费一行里带过去的键（与 `FormResult.data["contract_extras"]` 同名）
EXTRA_KEYS = ("name", "qty", "unit", "unit_price", "amount")
_EXTRA_NUMBERS = frozenset({"qty", "unit_price", "amount"})
#: 合计与定金余款（单据上印的那几个数）
TOTAL_KEYS = ("total_qty", "total_area", "total_amount", "deposit", "balance")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _n(value) -> str:
    """一个数照给人看的写法（`fmt_num`）：1200.0 → 1200、None → 空串；读不成数的原样（去首尾空白）。"""
    return _s(fmt_num(value)) if value is not None else ""


def _lines(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [x for x in (_s(v) for v in value) if x]
    return [x for x in (_s(v) for v in _s(value).splitlines()) if x]


def draft_from_form(data: dict, *, layout_key: str, source_file: str = "", customer_no: str = "",
                    salesman: str = "", values: dict | None = None) -> dict:
    """把填好的单据（`data` 表体与合计、`values` 模板上那几格）收成一份待录入单（纯函数）。值原样取、缺的空着，一个数不补。
    `customer_no` / `salesman` 是调用方另查来的（客户资料 / 本机登录人）；`data` 里有同名格时 `data` 的优先，
    业务员先看单据上「业务经理」那一格（`values["salesman"]`）。数字写成给人看的样子（`fmt_num`）。"""
    data = dict(data or {})
    values = dict(values or {})
    draft: dict = {"status": "pending", "layout": _s(layout_key), "source_file": _s(source_file)}
    for key in _HEAD_KEYS:
        draft[key] = _s(data.get(key)) or (_s(values.get(key)) if key != "salesman" else "")
    if not draft["salesman"]:
        draft["salesman"] = _s(values.get("salesman")) or _s(salesman)
    draft["delivery_mode"] = _s(values.get("delivery_mode"))
    draft["customer_no"] = _s(data.get("customer_no")) or _s(customer_no)
    for key in ("customer_rep", "customer_tel"):        # 需方代表人、电话：ERP 里新建客户时预填（2026-11-18）
        value = _s(data.get(key)) or _s(values.get(key))
        if value:
            draft[key] = value
    draft["requirements"] = _lines(data.get("requirements") or values.get("requirements"))
    items = []
    for row in data.get("items") or []:
        if not isinstance(row, dict):
            continue
        item = {key: (_n(row.get(key)) if key in _ITEM_NUMBERS else _s(row.get(key))) for key in ITEM_KEYS}
        if any(item.values()):
            items.append(item)
    draft["items"] = items
    extras = []
    for row in data.get("contract_extras") or []:
        if not isinstance(row, dict):
            continue
        extra = {key: (_n(row.get(key)) if key in _EXTRA_NUMBERS else _s(row.get(key))) for key in EXTRA_KEYS}
        if any(extra.values()):
            extras.append(extra)
    draft["contract_extras"] = extras
    for key in TOTAL_KEYS:
        draft[key] = _n(data.get(key))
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
    total = [x for x in (f"{_s(draft.get('total_qty'))} 片" if _s(draft.get("total_qty")) else "",
                         f"{_s(draft.get('total_area'))} ㎡" if _s(draft.get("total_area")) else "",
                         f"{_s(draft.get('total_amount'))} 元" if _s(draft.get("total_amount")) else "") if x]
    if total:
        lines.append("合计：" + "　".join(total))
    extras = [r for r in (draft.get("contract_extras") or []) if isinstance(r, dict)]
    if extras:
        lines.append(f"附加计费：{len(extras)} 行")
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
    from bll.store.order_ops import order_no_of

    # 这一单已经有订单号 = ERP 里已经有这一单：再录就是 ERP 里两张单（2026-11-02 自动制单之后这一条要紧）
    has_no = order_no_of(conn, oid)
    if has_no:
        raise ValueError(f"这一单已经有订单号 {has_no}，没有存待录入单。")
    before, _when = load_draft(conn, FORM_KEY, order_id=oid)
    payload = dict(draft or {})
    payload["status"] = "pending"
    # 上一次直连 ERP 录到一半（拿到了 JX 号、也许建了销售合同）：号照留、状态照旧是「正在录」——
    # 不然再存一次就把号丢了，再录就是 ERP 里两张单（2026-11-18）
    if isinstance(before, dict) and before.get("status") == "filled" and isinstance(before.get("erp_state"), dict):
        payload["erp_state"] = dict(before["erp_state"])
        payload["status"] = "filled"
    payload["saved_by"] = _actor()
    payload["saved_at"] = clock.now_str()
    for key in ("order_no", "done_by", "done_at", "filled_by", "filled_at", "entering_by", "entering_at", "erp"):
        payload.pop(key, None)
    name = title or " ".join(x for x in (payload.get("customer"), payload.get("project_name")) if x) or "待录入单"
    did = save_draft(conn, FORM_KEY, payload, order_id=oid, title=name)
    said = f"已存为待录入单：{name}，{len(payload.get('items') or [])} 行明细。"
    if before:
        said += "这一单原来那份待录入单已换成这一份。"
    return did, said


def final_contract_ids(conn: sqlite3.Connection, order_id) -> list[int]:
    """这一单「已制合同」里放着的那几份的文件编号（新的在前；同 `customer_overview.final_contract_rows` 那条判据：
    挂在这一单上、单据类型是已制合同）。"""
    if order_id is None:
        return []
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    rows = conn.execute("SELECT id FROM files WHERE order_id = ? AND doc_kind = ? ORDER BY id DESC",
                        (int(order_id), FINAL_CONTRACT_KIND)).fetchall()
    return [int(r["id"]) for r in rows]


def final_problem(conn: sqlite3.Connection, order_id, file_id) -> str:
    """录进 ERP 只认这一单「已制合同」里放着的合同（2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp
    就行了」）：要录的那一份（`file_id`）得是这一单已制合同里的一份。能录回空串，不能回一句（带句号）。
    `activity/erp_push_flow.py` 读 ERP 之前、真录之前各问一次；资源页、明言AI 那几个入口也只交已制合同来。"""
    from bll.widgets import erp_text

    if order_id is None:
        return "没有当前单，没有录进 ERP。"
    ids = final_contract_ids(conn, order_id)
    if not ids:
        return erp_text.NO_FINAL
    try:
        fid = int(file_id) if file_id not in (None, "") and not isinstance(file_id, bool) else None
    except (TypeError, ValueError):
        fid = None
    return "" if fid in ids else erp_text.NOT_FINAL


def load(conn: sqlite3.Connection, order_id) -> dict:
    """这一单的待录入单（值）；没有回 {}。"""
    if order_id is None:
        return {}
    from bll.forms import load_draft

    values, _when = load_draft(conn, FORM_KEY, order_id=int(order_id))
    return values if isinstance(values, dict) else {}


def _title(values: dict) -> str:
    return " ".join(x for x in (values.get("customer"), values.get("project_name")) if x) or "待录入单"


def set_erp_state(conn: sqlite3.Connection, order_id, state: dict) -> None:
    """程序直连 ERP 录到哪一步了（2026-11-17，`bll/erp_api/order_push`）：JX 号一拿到就记进 `erp_state`
    （{djno, djid, step}），中途断了再录是接着录同一张。状态记成 filled（插件那边就是「已开始录进 ERP」，
    侧栏不会再拿它去录第二张——插件认不出的状态一律当 pending 摆，所以不新造状态）。"""
    from bll.forms import save_draft

    values = load(conn, order_id)
    if not values:
        raise ValueError("这一单没有待录入单。")
    if values.get("status") == "done":
        raise ValueError(f"这一单已经录进 ERP 了（{values.get('order_no') or ''}）。")
    values["status"] = "filled"
    values["erp_state"] = dict(state or {})
    values["entering_by"] = _actor()
    values["entering_at"] = clock.now_str()
    save_draft(conn, FORM_KEY, values, order_id=int(order_id), title=_title(values))


def mark_done(conn: sqlite3.Connection, order_id, order_no: str, erp: dict | None = None) -> str:
    """录成、回读对上之后：把 ERP 出的 JX 号写回这一单（`order_ops.fill_order_no`，同插件那条口径），待录入单记成 done。
    返回一句结果。号写不回去（已有别的号、号在别的单上）照实说，待录入单照样记 done（ERP 里确实有这张单了）。"""
    from bll.forms import save_draft
    from bll.store.order_ops import fill_order_no

    values = load(conn, order_id)
    filled = fill_order_no(conn, int(order_id), order_no, note="明言大脑直连 ERP 录入")
    values.update({"status": "done", "order_no": order_no, "done_by": _actor(), "done_at": clock.now_str(),
                   "erp": dict(erp or {})})
    save_draft(conn, FORM_KEY, values, order_id=int(order_id), title=_title(values))   # save_draft 会提交
    if filled:
        return f"订单号 {order_no} 已写回这一单。"
    return f"订单号 {order_no} 没写回这一单：这一单已经有号，或这个号在别的单上。"


def note_tasks(conn: sqlite3.Connection, order_id, tasks: list) -> None:
    """ERP 审到生效之后生成的生产任务单（JX….1、JX….2，`approve.tasks_of`）记进这一单录完的那一份（`erp.tasks`）。
    分几单录的（2026-12-07 第 2 条）每一单审到生效各交一批：按任务单号并进去（同一个号后来的替掉先前的），不盖掉别的单的。
    状态不动；这一单没有待录入单、还没录完就不记。"""
    from bll.forms import save_draft

    values = load(conn, order_id)
    if not values or values.get("status") != "done":
        return
    erp = dict(values.get("erp") or {})
    merged = {_s(t.get("djno")): dict(t) for t in erp.get("tasks") or [] if isinstance(t, dict)}
    merged.update({_s(t.get("djno")): dict(t) for t in tasks or [] if isinstance(t, dict)})
    erp["tasks"] = list(merged.values())
    values["erp"] = erp
    save_draft(conn, FORM_KEY, values, order_id=int(order_id), title=_title(values))


def note_approval(conn: sqlite3.Connection, order_id, approval: dict, *, djno: str = "") -> None:
    """审核那一步走到哪儿记进录完的那一份（`erp.approved` / `erp.placed`，2026-12-04 复核）：没审完（ERP 拦了、有提醒人没点
    「照样审核」、出错）的，下次点「录进 ERP」问要不要接着审——原先录完就记 done，审核没成之后哪儿都审不了，逐片要加的工序
    （记在 `erp.routes`）也就丢了。分几单录的（`erp.parts`）记在 `djno` 那一张上，最外层的 `approved` 是几张都审到了没有。
    这一单没录完不记。"""
    from bll.forms import save_draft

    values = load(conn, order_id)
    if not values or values.get("status") != "done" or not isinstance(approval, dict):
        return
    erp = dict(values.get("erp") or {})
    parts = [dict(p) for p in erp.get("parts") or [] if isinstance(p, dict)]
    no = _s(djno)
    hit = next((p for p in parts if _s(p.get("djno")) == no), None) if no else None
    if hit is not None:
        hit["approved"] = bool(approval.get("done"))
        hit["placed"] = str(approval.get("placed") or "")
        erp["parts"] = parts
        erp["approved"] = all(p.get("approved") is True for p in parts)
        erp["placed"] = _s(parts[0].get("placed"))
    else:
        erp["approved"] = bool(approval.get("done"))
        erp["placed"] = str(approval.get("placed") or "")
    values["erp"] = erp
    save_draft(conn, FORM_KEY, values, order_id=int(order_id), title=_title(values))


def approval_pending(values: dict | None) -> dict:
    """录完了、审核没走完的那一份的 `erp` 段（{djno, routes, approve_until, placed…}），`pending` 是还没审完的那几张 JX 号
    （分几单录的照先后：审过一张起，没审到的都算；`djno` 是其中第一张）；不是这种回 {}。
    老的（2026-12-04 之前录完的，没记过审没审完）不算。"""
    values = values or {}
    erp = values.get("erp") if isinstance(values.get("erp"), dict) else {}
    if values.get("status") != "done":
        return {}
    parts = [p for p in erp.get("parts") or [] if isinstance(p, dict) and _s(p.get("djno"))]
    if parts:
        if not any("approved" in p for p in parts):
            return {}
        pending = [_s(p["djno"]) for p in parts if p.get("approved") is not True]
        return {**erp, "pending": pending, "djno": pending[0]} if pending else {}
    if erp.get("approved") is False and str(erp.get("djno") or "").strip():
        return {**erp, "pending": [str(erp["djno"]).strip()]}
    return {}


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
