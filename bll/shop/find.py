"""按一串号找任务单：订单号、任务单号、流程卡号都认（2026-12-02）。

用户：「.1 是任务单，.001 是流程卡」——输入流程卡号要能找到它所在的任务单、并点亮那一行。
拆号只在 `model.split_no`；只在这个人看得见的任务单里找（`access.can_view`），看不见的当没有。纯 bll。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.shop import access, manifest as mf, model, store, text


@dataclass
class Found:
    ok: bool = False
    said: str = ""
    sheet_id: int = 0
    task_no: str = ""
    row_key: str = ""
    page: int = -1                  # 那一行在任务单第几页（清单 pages 的下标）；没有定位到行是 -1

    def to_dict(self) -> dict:
        return {"ok": self.ok, "said": self.said, "sheet_id": self.sheet_id, "task_no": self.task_no,
                "row_key": self.row_key, "page": self.page}


def find(conn, v, query: str) -> Found:
    """`JX260801004.001`（流程卡）→ 它所在的任务单与那一行；`JX260801004.1` → 那张任务单；
    `JX260801004` → 这一单排在最前的那张任务单。找不到、看不见都回一句「没找到」。"""
    order_no, task_no, card = model.split_no(query)
    if not order_no:
        return Found(said=text.CARD_BAD.format(text=str(query or "").strip()[:40]))
    sheets = [s for s in store.list_sheets(conn, order_no=order_no) if access.can_view(v, s)]
    sheets.sort(key=lambda s: (s.state == model.GONE, model.task_seq(s.task_no), -s.id))
    if task_no:
        sheets = [s for s in sheets if s.task_no == task_no]
    shown = (f"{order_no}.{card}" if card else (task_no or order_no))
    if not sheets:
        return Found(said=text.CARD_NOT_FOUND.format(card=shown))
    if not card:
        first = sheets[0]
        return Found(ok=True, sheet_id=first.id, task_no=first.task_no)
    for sheet in sheets:
        manifest = mf.for_viewer(store.manifest_of(conn, sheet.id), planner=v.planner)
        row = mf.find_card(manifest, card)
        if row is not None:
            seq = row.get("seq")
            return Found(ok=True, sheet_id=sheet.id, task_no=sheet.task_no, row_key=str(row.get("key") or ""),
                         page=int(row.get("page") if row.get("page") is not None else -1),
                         said=text.CARD_FOUND.format(card=shown, task_no=sheet.task_no,
                                                     seq=model.num_text(seq) or "?"))
    return Found(said=text.CARD_NOT_FOUND.format(card=shown))
