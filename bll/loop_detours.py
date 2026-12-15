# -*- coding: utf-8 -*-
"""回路上人绕开系统的那一刻，当场记一笔（2026-12-15）。

由来：同日用户「可以计数绕路」之后又说「用户绕路的那一刻目前你就记录就行了，还没想好问用户的问题和形式」。
回路账（`bll/loop_ledger`）事后照库里的状态数绕路，看不到那一刻的情形——放已制合同的时候本单有没有整理产物、
填订单号的时候是不是存着没录完的待录入单。这里在那一刻把这些记下来。以后要在那一刻问人一句「为什么」，就接在这几处；
问什么、怎么问用户还没定，**界面上现在什么都不摆**（铁律 12），只记。

记哪几样（只认人做的那一下；程序自己做的不经这几处）：
- `FINAL_OUTSIDE` 已制合同是从外面放进来的：一份挂在单上的文件改成已制合同（`stores.set_doc_kind`——资源页「放入已制合同」、
  改单据类型、明言AI 改单据类型、网页版都经它），原来的类型不是程序出的（`SYSTEM_MADE_KINDS`：整理产物、导出的单据）。
  订单助手放的（合同预览先存成整理产物再改，`order_assist/finalize`）因此不算。
  记：原来是什么类型（`from`，码）、那一刻本单有几份整理产物（`converted`）。
- `NO_BY_HAND` 订单号是人手填的：`order_ops.set_order_no` 给一单填上第一个号、`set_order_numbers` 给这个文件夹添了一个原先没有的号
  （`via` = fill），或 `create_order` 建单时就带着号（`via` = create）。程序直连 ERP 录完填的号（`fill_order_no` / `add_order_no`）、
  导入生产任务单带来的号不经这几处；改号、清号、ERP 里删了单跟着拿掉号也不算。
  记：那一刻本单有几份已制合同（`finals`）、存着的待录入单走到哪（`erp`：done / filled / pending，没有是空）。

存法：零 DDL，`form_drafts`（form_key `DRAFT_KEY`，一单一行）`{"events": [{at, what, by, ...}]}`，一单只留最近 `_KEEP` 笔。
`at` 北京时间；`by` 是「账号@机器」（同更改记录，网页上是「账号@网页」），回路账照它剔掉开发机，**不按人排**（2026-12-15 拍的）。
旁路：都在业务那一笔提交之后才记；记不上只进运行记录，绝不拦业务、不改业务那一句结果。
删单时这一行随单删掉（`forget`，`deletes.delete_order` 调），不解绑：解绑成 order_id 空的一行，再删一单带同一个 form_key 的
就撞 `form_drafts` 的唯一索引（form_key + COALESCE(order_id, -1)）。
"""

from __future__ import annotations

import json
import logging

_log = logging.getLogger(__name__)

DRAFT_KEY = "loop-detours"
FINAL_OUTSIDE = "final_outside"
NO_BY_HAND = "no_by_hand"
#: 回路账上的叫法
WHAT_ZH = {FINAL_OUTSIDE: "已制合同是从外面放进来的", NO_BY_HAND: "订单号是人手填的"}
VIA_FILL = "fill"
VIA_CREATE = "create"
#: 一单最多留几笔
_KEEP = 50


def _system_made_kinds() -> tuple[str, ...]:
    """程序出的单据类型：整理产物（`any_export.DOC_KIND`）、导出的单据（`stores.register_export` 的缺省 export）。"""
    from bll.formats.any_export import DOC_KIND

    return (DOC_KIND, "export")


def final_placed(conn, order_id, old_kind: str) -> None:
    """一份文件刚改成已制合同（`stores.set_doc_kind` 提交之后调）。原来是程序出的、没挂单的不记。"""
    if order_id is None or str(old_kind or "") in _system_made_kinds():
        return

    def facts() -> dict:
        from bll.formats.any_export import DOC_KIND

        row = conn.execute("SELECT COUNT(*) AS n FROM files WHERE order_id = ? AND doc_kind = ?",
                           (int(order_id), DOC_KIND)).fetchone()
        return {"from": str(old_kind or ""), "converted": int(row["n"] or 0) if row is not None else 0}

    _note(conn, order_id, FINAL_OUTSIDE, facts)


def number_by_hand(conn, order_id, via: str) -> None:
    """人给这一单添了一个原先没有的订单号（`order_ops` 那几处提交之后调）。"""
    if order_id is None:
        return

    def facts() -> dict:
        if via == VIA_CREATE:
            return {"via": via, "finals": 0, "erp": ""}        # 刚建的单：还什么都没有，不再查
        from bll.store.customer_overview import FINAL_CONTRACT_KIND

        row = conn.execute("SELECT COUNT(*) AS n FROM files WHERE order_id = ? AND doc_kind = ?",
                           (int(order_id), FINAL_CONTRACT_KIND)).fetchone()
        return {"via": via, "finals": int(row["n"] or 0) if row is not None else 0,
                "erp": _erp_state(conn, int(order_id))}

    _note(conn, order_id, NO_BY_HAND, facts)


def _erp_state(conn, order_id: int) -> str:
    """这一单存着的待录入单走到哪：有一行录完是 done，不然有一行录到一半是 filled，不然有就是 pending，没有是空（同回路账）。"""
    from bll.erp_entry import FILE_KEY_PREFIX, FORM_KEY

    states = set()
    for r in conn.execute("SELECT values_json FROM form_drafts WHERE order_id = ?"
                          " AND (form_key = ? OR SUBSTR(form_key, 1, ?) = ?)",
                          (order_id, FORM_KEY, len(FILE_KEY_PREFIX), FILE_KEY_PREFIX)).fetchall():
        states.add(str(_json(r["values_json"]).get("status") or "pending"))
    for state in ("done", "filled", "pending"):
        if state in states:
            return state
    return ""


def _note(conn, order_id, what: str, facts) -> None:
    from bll import clock
    from bll.forms import load_draft, save_draft
    from bll.store.changelog import actor_name

    try:
        oid = int(order_id)
        event = {"at": clock.now_str(), "what": what, "by": actor_name(), **facts()}
        values, _when = load_draft(conn, DRAFT_KEY, order_id=oid)
        events = [e for e in (values.get("events") or []) if isinstance(e, dict)]
        events.append(event)
        save_draft(conn, DRAFT_KEY, {"events": events[-_KEEP:]}, order_id=oid)
    except Exception as exc:  # noqa: BLE001 - 旁路：记不上不拦业务
        _log.warning("绕路没记上 %s/%s: %r", what, order_id, exc)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass


def forget(conn, order_id: int) -> None:
    """删单时顺手删这一单的当场记录（在调用方的事务里，不提交；同 `projects.store.forget_batch`）。"""
    conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id = ?", (DRAFT_KEY, int(order_id)))


def _json(text) -> dict:
    try:
        got = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def machine_of(by) -> str:
    """「账号@机器」里的机器名。"""
    return str(by or "").rpartition("@")[2]


def events_since(conn, since: str, *, skip_machines=()) -> list[dict]:
    """`since`（YYYY-MM-DD）当天及以后记下的每一笔，带上 `order_id`；`skip_machines` 里的电脑记的剔掉。只读。"""
    skip = {str(m) for m in skip_machines}
    out = []
    for r in conn.execute("SELECT order_id, values_json FROM form_drafts WHERE form_key = ? AND updated_at >= ?",
                          (DRAFT_KEY, since)).fetchall():
        for event in _json(r["values_json"]).get("events") or []:
            if (isinstance(event, dict) and str(event.get("at") or "") >= since
                    and machine_of(event.get("by")) not in skip):
                out.append({**event, "order_id": r["order_id"]})
    return out
