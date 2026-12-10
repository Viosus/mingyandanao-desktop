"""待录入单：一单要录进 ERP 的那一份值，以及程序直连 ERP 录到哪一步（2026-10-24 起，2026-12-09 改）。

由来：2026-10-24 起整理页转出合同 / 订单之后能存成「等人录进 ERP」的一条，由 ERP 助手插件（浏览器扩展）录；
2026-11-17 起电脑版直连 ERP 录（`bll/erp_api/`），2026-11-20 起只录这一单「已制合同」里的合同。**ERP 助手插件
2026-12-08 起全部电脑卸载弃用**，12-09 整理页给插件存待录入单那一路（右键 / 那颗「录入 ERP」）删了；现在这一条
只由资源页「录进 ERP」读已制合同时存（`activity/erp_push_flow.py`、`bll/erp_api/from_contract.py`）、直连录的时候记进度。
录进 ERP 时手上没有 JX 号——存的是**单据里的值**（客户、项目、日期、加工要求、逐片），不是 ERP 的号。

存在哪
------
`form_drafts(form_key = "erp-entry", order_id)`——同 `bll/forms.py` 的草稿表，零 DDL（共库上 `erpf_app` 没有建表权）。
一单一条（同一单再存一次就换掉原来那一份）。`values_json` 里：

    status      pending（待录入）/ filled（程序直连 ERP 录到一半；2026-12-08 之前也是插件「开始录了」）/ done（录完、JX 已写回）
    erp_state   程序直连 ERP 录到哪一步（{djno, djid, step}，`bll/erp_api/order_push`）：JX 号一拿到就记，接着录同一张
    layout      contract / contract_flat / order（哪一种单据转出来的）
    customer / customer_no / project_name / salesman / order_date / delivery_date / delivery_mode
    requirements  加工要求，一行一条（列表）
    items       逐片 [{glass_no, product_config, width_mm, height_mm, qty, area_m2, unit_price, amount}]
    contract_extras  附加计费 [{name, qty, unit, unit_price, amount}]（副框按米、孔按个……）
    total_qty / total_area / total_amount / deposit / balance  合计与定金余款（单据上印的那几个数）
    source_file 转出来的那份文件名；saved_by / saved_at；开始录 entering_by / entering_at；录完之后 order_no / done_by / done_at / erp

（原先读的另一头还有插件的云端服务 `erp-assistant-cloud-server/lib/erp_entries.js`，插件弃用之后没人读了；
服务器上 8791 那个实例还在跑，键名照旧别乱改，免得哪天有人重开插件读坏。）

口径
----
- **一个数都不编**（铁律 3）：值全部原样取自读出来的已制合同（`bll/erp_api/from_contract.py`），缺的就空着；
  `customer_no` 只从本机「客户资料」（`customers.customer_no`，ERP 客户编号）按客户名查（`customer_no_for`），查不到空着。
- **存之前要人确认**（铁律 2）：资源页「录进 ERP」那一窗就是确认（窗里摆着要录的每一格）。
- 存了只说结果（铁律 12）：「已存为待录入单：…」；没有当前单就不存、说原因。
- 纯 bll、零 Qt（铁律 9）。

- **这一单已经有订单号就不存**：有号 = ERP 里已经有这一单，再录就是两张。
"""

from __future__ import annotations

import json
import sqlite3

from bll import clock

#: `form_drafts.form_key`（同已弃用的插件服务 `lib/erp_entries.js` 那一份）
FORM_KEY = "erp-entry"
STATUS_ZH = {"pending": "待录入", "filled": "正在录 ERP", "done": "已录入"}
def _s(value) -> str:
    return str(value).strip() if value is not None else ""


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
    （{djno, djid, step}），中途断了再录是接着录同一张。状态记成 filled（2026-12-08 之前插件侧栏也认这个状态，
    不新造状态）。"""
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
    """库里的待录入单（给对话工具 / 自检看）。坏 JSON 的当 pending 摆出来。"""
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
