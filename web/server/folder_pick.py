"""挑云文件夹（= 一单）那一扇要摆的东西（2026-10-27 起写在 `routers/format.folders` 里，2026-11-05 挪出来共用）。

三处同一份：
- 首页「导出合同」「图纸信息提取」「导出订单」三张卡先挑云文件夹（`GET format/folders`，第三颗键「不选文件夹」）；
- 整理页「放进云文件夹」（`GET format/folders?mode=pack`，第三颗键「新建文件夹」，另交回新建那一扇的几格与客户名册）；
- 首页会话框「收入文件夹」（`GET resources/into_folder`，2026-11-05，同电脑版 `home_activity._into_folder`）：
  「追加进已有」不摆第三颗键，「新建文件夹」只要新建那一扇的几格。

字与每一行的写法全是电脑版 `bll/widgets/format_text`；订单列表是 `order_ops.orders_for_selector`（这个账号看不见的单不列，
同电脑版 `OrderPickerDialog`）。列不出来不等于没有单：交回 `why`（真原因）。
"""

from __future__ import annotations


def new_folder_form(conn=None) -> dict:
    """新建那一扇：标题、确认键、几格（日期那两格点选）、客户名册、今天（北京时间）。`conn` 给了就列客户名册。"""
    from bll import clock
    from bll.store import customer_overview
    from bll.widgets import format_text as ft

    from bll.auth import limits
    from bll.widgets import folder_text

    customers = [str(c) for c in customer_overview.customer_choices(conn)] if conn is not None else []
    fields = [{"key": k, "label": label, "date": k.endswith("_date")} for k, label in ft.NEW_FOLDER_FIELDS]
    # 「不公开」（2026-12-08，`bll/store/order_private.py`）：登录了公司账号的人才摆（同电脑版 `NewOrderDialog`），勾上交 "1"
    if limits.private_applies():
        fields.append({"key": "private", "label": folder_text.PRIVATE_CHECK, "date": False, "check": True})
    return {"title": ft.NEW_FOLDER_TITLE, "ok": ft.NEW_FOLDER_CREATE, "customers": customers,
            "today": clock.today_str(), "fields": fields}


def payload(*, what: str = "", current: int | None = None, pack: bool = False, can_new: bool = True,
            rows: bool = True, new_form: bool | None = None) -> dict:
    """那一扇要摆的。`pack` = 放进云文件夹那一套字（第三颗键是「新建文件夹」，`can_new` 为假时不摆）；
    `rows` 为假时不列订单（只要新建那一扇时）；`new_form` 不给就跟着 `pack`。"""
    from bll import errtext
    from bll.store import db, order_ops
    from bll.widgets import format_text as ft

    if pack:
        words = {"title": ft.TO_FOLDER_TITLE, "confirm": ft.TO_FOLDER_CONFIRM,
                 "skip": ft.TO_FOLDER_NEW if can_new else "", "cancel": ft.CANCEL, "empty": ft.FOLDER_EMPTY,
                 "no_match": ft.folder_no_match("{key}"), "cancelled": ft.TO_FOLDER_CANCELLED}
    else:
        words = {"title": ft.folder_pick_title(what), "confirm": ft.FOLDER_CONFIRM, "skip": ft.FOLDER_SKIP,
                 "cancel": ft.CANCEL, "empty": ft.FOLDER_EMPTY, "no_match": ft.folder_no_match("{key}"),
                 "cancelled": ft.folder_cancelled(what)}
    want_new = pack if new_form is None else bool(new_form)
    try:
        conn = db.connect()
    except OSError as exc:
        why = ft.to_folder_list_failed(errtext.said(exc)) if pack else ft.folder_list_failed(what, errtext.said(exc))
        return {**words, "rows": [], "why": why}
    try:
        orders = order_ops.orders_for_selector(conn, []) if rows else []
        form = new_folder_form(conn) if want_new and can_new else None
    finally:
        conn.close()
    out = {**words, "current": current,
           "rows": [{"id": int(o["id"]), "label": ft.folder_label(o),
                     "hay": " ".join(str(o.get(k) or "") for k in ("order_no", "project_name", "customer"))}
                    for o in orders]}
    if form is not None:
        out["new"] = form
    return out


__all__ = ["payload", "new_folder_form"]
