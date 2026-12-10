"""订单助手：合同预览放进已制合同（2026-12-09 拍板「助手填好、人点了才放」）。

人在卡上点「放进已制合同」、确认框里点了才走到这里：
1. `doc_preview.save_into_order`：眼前这一份预览存成这一单的一份文件（落导出目录、登记、上云，同预览上「存进本单」）；
2. `stores.set_doc_kind(..., FINAL_CONTRACT_KIND)`：把这一份改成「已制合同」（录 ERP 只认它，2026-11-20 那条一字不松）；
3. 记一笔来历：`form_drafts(form_key="final-origin", order_id)`，`{文件编号: {"by": "assist", "edits": 人在预览上改过几格}}`
   （零 DDL）。每日合同分析（`bll/rules/contract_learn.candidates`）认它：**来历是助手、人一格没改过的不当样本**——
   那一份就是整理功能自己填的，拿它当「人工的标准答案」会把 AI 的错锁成对的；人改过格子的照收（改的那几格正是要学的）。

外协单不收（不是卖给客户的合同）；看不了价的人放不了（预览上没有「存进本单」，同一条闸）。永不抛：出错回原因。
"""

from __future__ import annotations

import logging

_log = logging.getLogger(__name__)

ORIGIN_FORM = "final-origin"
BY_ASSIST = "assist"


def edits_count(conn, order_id: int) -> int:
    """人在这一单的合同预览上改过几格（`doc-preview` 那一行；读不出算 0）。"""
    try:
        from bll.inbox import doc_preview

        got = doc_preview.load_edits(conn, int(order_id))
    except Exception:  # noqa: BLE001
        return 0
    n = 0
    for part, cells in (got or {}).items():
        if not isinstance(cells, dict):
            continue
        if part == "items":
            n += sum(len(v) for v in cells.values() if isinstance(v, dict))
        else:
            n += len(cells)
    return n


def record_origin(conn, order_id: int, file_id: int, *, edits: int) -> None:
    """记下这一份已制合同是助手放进来的、人在预览上改过几格。写不了就算了（最多被当成人工样本收进去）。"""
    from bll import clock
    from bll.forms import load_draft, save_draft

    try:
        values, _when = load_draft(conn, ORIGIN_FORM, order_id=int(order_id))
        values = dict(values or {})
        values[str(int(file_id))] = {"by": BY_ASSIST, "edits": int(edits), "at": clock.now_str()}
        save_draft(conn, ORIGIN_FORM, values, order_id=int(order_id), title="已制合同来历")
    except Exception:  # noqa: BLE001
        _log.exception("订单助手记已制合同来历出错")


def unedited_assist_ids(conn, order_ids) -> set[int]:
    """这几单里「助手放进来、人一格没改过」的已制合同编号（每日合同分析跳过它们）。读不出回空集。"""
    from bll.forms import load_draft

    out: set[int] = set()
    for oid in {int(x) for x in order_ids if x is not None}:
        try:
            values, _when = load_draft(conn, ORIGIN_FORM, order_id=oid)
        except Exception:  # noqa: BLE001
            continue
        for fid, cell in (values or {}).items():
            if (isinstance(cell, dict) and cell.get("by") == BY_ASSIST and int(cell.get("edits") or 0) == 0
                    and str(fid).isdigit()):
                out.add(int(fid))
    return out


def finalize_preview(conn, order_id: int, path, *, name: str, layout: str, extra: str = "",
                     progress=None) -> tuple[bool, str, dict | None]:
    """眼前这一份合同预览放进已制合同。回 (成没成, 那一句结果, {"id": 已制合同的文件编号, "name": 文件名} 或 None)。"""
    from bll.inbox import doc_preview
    from bll.order_assist import text as T
    from bll.store import stores
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    if str(layout or "") == doc_preview.OUTSOURCE:
        return False, T.FINAL_FAILED.format(why="外协单不是给客户的合同。"), None
    edits = edits_count(conn, order_id)
    out: dict = {}
    kwargs = {"name": name, "layout": str(layout or ""), "extra": extra, "out": out}
    if progress is not None:
        kwargs["progress"] = progress
    ok, said = doc_preview.save_into_order(conn, int(order_id), path, **kwargs)
    fid = out.get("file_id")
    if not ok or fid is None:
        return False, said, None
    stores.set_doc_kind(conn, int(fid), FINAL_CONTRACT_KIND)
    try:
        row = conn.execute("SELECT doc_kind FROM files WHERE id = ?", (int(fid),)).fetchone()
        kind = str(row["doc_kind"] or "") if row is not None else ""
    except Exception:  # noqa: BLE001
        kind = ""
    if kind != FINAL_CONTRACT_KIND:
        return False, T.FINAL_FAILED.format(why=f"「{out.get('name') or fid}」存进本单了，没改成已制合同。"), None
    record_origin(conn, int(order_id), int(fid), edits=edits)
    return True, T.FINAL_DONE.format(name=out.get("name") or ""), {"id": int(fid), "name": str(out.get("name") or "")}
