"""资源页只读浏览（2026-10-26 网页版第 1 期），照电脑版 `activity/orders_activity.py` 的读那一半。

数与字一律从电脑版同一份判据取，路由只组装：
- 列订单文件夹：`order_filter.resolve_filters`（检索栏）→ `customer_overview.list_orders`（只看已确认的账号自动只列他看得见的）
  → `card_text.sort_orders` / `folder_cards` / `order_values`（卡片与表格同一份行、同一个顺序）；检索栏订单号框**精确**锁定一单时
  列表不按号缩成一行（同电脑版 `_list_filter_for`），页眉写「当前单」；
- 进一单的文件夹：那一行 + 文件（五路并集，`build_overview` 只认这一单）+ 订单概况（`order_summary` → `folder_text`）
  + 更改记录（`changelog.list_changes`）+ 已制合同（`final_contract_rows`）；
- 当前范围：照检索栏列文件、范围概况、更改记录（同电脑版「所有文件」视图）；
- 取一份文件：`blobs.materialize`（缓存 / 下载、核哈希）。

**只读**：电脑版进文件夹那一趟还会回传本会话打开过的文件——那是写，网页不做；
**没上云的文件网页上取不到**（`materialize` 对没有 `oss_key` 的行会先补传，那是写，而且本体在那台电脑的盘上、服务器上没有），
照实说。例外（2026-11-08）：知识库原件还没上云、种子就在这台服务器上（网页上拖进知识库的那一份，`originals.local_seed`）——
取件走 `materialize`（先补传，传不成交种子，种子核过内容才交），不再一律说取不到（`kb_seed_here`；预览窗那一路同一份判据）。
第 7 期（2026-10-27）：卡片上那枚 AI 收件箱状态片、检索栏「收件状态」那一格、「按收件状态」排（状态片的字与级别来自这一家厂那一份
`web/server/inbox.InboxHub`，颜色是 `card_text.INBOX_COLORS`）；列完订单把列着的单交给收件箱比指纹（同电脑版 `_inbox_scan`）；
文件夹里多一个「AI收件箱」页签（里面的东西在 `web/server/routers/inbox.py`，进那一页签时当场零模型核对、改写订单状态那一步是写，
在那边做）。
2026-11-05 网页版对齐：列订单文件夹多交换了排法 / 看法、出了文件夹之后那一句（`sort_said` / `views_said` / `back_said`）、网格正中那一句
（`empty_text`，`folder_text.grid_empty_text`）、「新建订单」能不能点（`can_new`）；岗位用不了收件箱时不摆状态片、没有「按收件状态」与
「收件状态」那一格；进文件夹多交「已打开…」（`opened`）；文件行带第一格的悬停（`tips`，云端状态）。字都是电脑版那一份。
"""

from __future__ import annotations

import mimetypes
from dataclasses import replace
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WebUser, current_user
from web.server import features as fx
from web.server.features import require_feature

router = APIRouter()

#: 岗位用不了「资源」这一页的人（2026-11-02，`bll/auth/features`）：列文件夹 / 进文件夹 / 当前范围这几条 403、照实说一句。
#: 不挂在整个 router 上：`/files/{fid}/content` 是取一份文件的本体，核对、整理、明言AI 的预览与下载也走它
ORDERS_PAGE = [Depends(require_feature("orders"))]
#: 「更多」里各项是哪个功能的门（2026-11-02）：岗位用不了就不摆；没在这里的项只看这一页
MORE_FEATURES = {"excel": "orders.excel", "deliver": "orders.deliver", "ledger": "orders.deliver",
                 "pricing": "pricing", "prices": "pricing.prices"}
#: 文件夹里的页签是哪个功能的门：「AI收件箱」「已制合同」「外协」「返利明细」岗位用不了就不摆
#: （外协人员只看得到「外协」，返利明细还要看价权限：都在 `_folder_tabs` 里判，2026-12-07）
TAB_FEATURES = {"inbox": "orders.inbox", "final": "orders.final", "outsource": "orders.outsource",
                "rebate": "orders.rebate"}


def _can_share_out() -> bool:
    from bll.auth import caps

    return caps.has(caps.SHARE_OUT)


def _folder_tabs(ident) -> list[dict]:
    """这个人进文件夹看得到哪几个页签（同电脑版 `_set_order_only_tabs`）：外协人员只有「外协」；返利明细带价，没有看价权限不摆。"""
    from bll.auth import limits
    from bll.widgets import folder_text
    from web.server.routers.folder_tabs import rebate_open

    if limits.is_outsourcer(ident):
        return [{"key": "outsource", "label": folder_text.SECTION_TITLES["outsource"]}]
    out = []
    for k in folder_text.FOLDER_TABS:
        if k == "rebate":
            shown = rebate_open(ident)
        else:
            shown = fx.allowed(TAB_FEATURES.get(k, "orders"), ident)
        if shown:
            out.append({"key": k, "label": folder_text.SECTION_TITLES[k]})
    return out

#: 网页上能在浏览器里直接看的（其余一律下载）：PDF 交给浏览器自己的阅读器、图片直接摆。网页、脚本、SVG 一律不内联
INLINE_TYPES = {
    "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "gif": "image/gif", "bmp": "image/bmp", "webp": "image/webp",
}
#: 「文字预览」能直接摆的纯文本（`preview_kind` 不管它们，电脑版交给系统程序）
TEXT_TYPES = {"txt", "csv", "md", "log", "json"}
NOT_UPLOADED = "这份文件还没上云，网页上取不到。"


def _raw_filters(customer: str = "", order_no: str = "", project_name: str = "", salesman: str = "",
                 quality_grade: str = "", date_from: str = "", date_to: str = "") -> dict:
    return {"customer": customer, "order_no": order_no, "project_name": project_name, "salesman": salesman,
            "quality_grade": quality_grade, "date_from": date_from, "date_to": date_to}


def _resolve(conn, raw: dict):
    from bll.store.order_filter import resolve_filters

    try:
        return resolve_filters(conn, **raw)
    except ValueError as exc:
        from bll.errtext import said

        raise bad_request(said(exc)) from exc


def _locked_order(conn, text: str) -> dict | None:
    """检索栏订单号框**精确**等于某一单的订单号时那一单（他看得见的）；同电脑版 `_lookup_order_no`。"""
    from bll.store.order_ops import find_visible_order

    raw = str(text or "").strip()
    hit = find_visible_order(conn, raw) if raw else None
    # 只认订单号那一格真写着这个号的（电脑版的名册只收有号的单；过渡期老列里那一单不算锁定）
    return hit if hit is not None and str(hit.get("order_no") or "").strip() else None


def _customer_name(conn, filters) -> str:
    """检索栏认出的客户（标准名）——「XX 名下」那句话用。"""
    return filters.customer_names[0] if filters.customer_names else ""


def _cards_json(items) -> list[dict]:
    out = []
    for c in items:
        out.append({"kind": c.kind, "key": c.key if isinstance(c.key, int) else str(c.key), "title": c.title,
                    "title_missing": bool(c.title_missing), "lines": list(c.lines), "footer": c.footer,
                    "badge": c.badge, "tooltip": c.tooltip, "copy": "\t".join(str(v).strip() for v in c.copy_values),
                    # AI 收件箱那枚状态片（第 7 期）：字与级别，颜色由浏览器按 `chip_colors` 取 var(--…)
                    "status": c.status, "status_level": c.status_level,
                    # 2026-11-08 起状态片缩成角标挂在文件夹右上角（`card_text.inbox_badge`，三端同一张表）
                    "corner": c.corner})
    return out


def chip_colors() -> dict:
    """状态片的级别 → [字色变量, 底色变量, 底色透明度 0～255]（`card_text.INBOX_COLORS`，电脑版画卡片同一份）。
    变量名照 `tools/make_web_theme.py` 的写法：主题色名里的「.」换成「-」（`state.errorSoft` → `--state-errorSoft`）。"""
    from bll.widgets import card_text

    def var(token: str) -> str:
        return "--" + token.replace(".", "-")

    return {level: [var(fg), var(bg), int(alpha)] for level, (fg, bg, alpha) in card_text.INBOX_COLORS.items()}


def _inbox_hub(request):
    """这一家厂那一份收件箱（`web/server/inbox.InboxHub`）；应用没挂（老测试直接建路由）就是 None。"""
    return getattr(getattr(request.app.state, "brain", None), "inbox", None)


def _files_json(files, folder_row=None) -> tuple[list[dict], list[dict]]:
    """(文件行, 文件卡片)。行带七格（`card_text.file_values`）+ 编号与看法。"""
    from bll.exports_flow import history_cloud
    from bll.widgets import card_text, folder_text

    shown = [folder_text.shown_file(f, folder_row) for f in files or []]
    rows = []
    for f in shown:
        rows.append({"id": int(f["id"]), "values": list(card_text.file_values(f)), "file_name": f.get("file_name") or "",
                     "preview": _preview_of(f), "on_cloud": bool(str(f.get("oss_key") or "").strip()),
                     "doc_kind": str(f.get("doc_kind") or ""),
                     # 第一格（文件名）的悬停：这份文件在云端的状态（数据；同电脑版 `_fill_files` / `_fill_final`）
                     "tips": [history_cloud(f)]})
    return rows, _cards_json(card_text.file_cards(shown))


def _preview_of(f: dict) -> str:
    """网页上怎么看这一份：pdf / image / text / excel / download。
    excel（第 2 期）= 去 Excel 编辑页（同电脑版资源页「预览」一份 Excel 就是去 Excel 编辑页，按 `preview_kind` 认）。"""
    from bll.store.customer_overview import preview_kind

    name = str(f.get("file_name") or "")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in ("pdf",):
        return "pdf"
    if ext in INLINE_TYPES:
        return "image"
    if ext in TEXT_TYPES:
        return "text"
    if preview_kind(name) == "excel":
        return "excel"
    if preview_kind(name) == "docx":
        # Word 看文字（2026-11-05 网页版对齐，同电脑版资源页「预览」一份 Word；preview.py 的 docx_text）
        return "docx"
    return "download"


def _logs_json(rows) -> list[list[str]]:
    from bll.widgets import folder_text

    return [list(folder_text.log_values(r)) for r in rows or []]


@router.get("/resources/choices", dependencies=ORDERS_PAGE)
def choices(user: WebUser = Depends(current_user)) -> dict:
    """检索栏两个下拉的选项 + 客户与订单号补全的名册（同电脑版，每次列文件夹时现取）。"""
    from bll.store import customer_overview
    from bll.store.order_filter import grade_choices, salesman_choices
    from bll.store.order_ops import extra_nos_by_order, orders_for_selector

    with open_conn() as conn:
        orders = orders_for_selector(conn, [])
        # 这个文件夹另记的号也进补全名册（2026-12-12 一个文件夹几个订单号；同电脑版 `_index_data`）
        extras = extra_nos_by_order(conn, [int(o["id"]) for o in orders]) if orders else {}
        numbers = []
        for o in orders:
            for raw in [o.get("order_no"), *(extras.get(int(o["id"])) or [])]:
                no = str(raw or "").strip()
                if no and no not in numbers:
                    numbers.append(no)
        from bll.auth import limits

        return {"grades": grade_choices(conn), "salesmen": salesman_choices(conn),
                "customers": customer_overview.customer_choices(conn), "order_numbers": numbers,
                # 「新建订单」那一扇摆不摆「不公开」（2026-12-08：登录了公司账号的人才有，同电脑版）
                "can_private": limits.private_applies(user.ctx.identity)}


@router.get("/resources/orders", dependencies=ORDERS_PAGE)
def orders(request: Request, customer: str = "", order_no: str = "", project_name: str = "", salesman: str = "",
           quality_grade: str = "", date_from: str = "", date_to: str = "", sort: str = "", inbox: str = "",
           user: WebUser = Depends(current_user)) -> dict:
    """列订单文件夹。`inbox` = 检索栏「收件状态」那一格选的组（`card_text.INBOX_GROUPS` 的组键，第 7 期）：只在列出来的
    这一批里按状态片筛（同电脑版，不重查库）；筛掉的那些单照样交给收件箱接着核对（排在列着的那几张后面）。"""
    from bll.auth import limits
    from bll.store import customer_overview, order_ops, stores
    from bll.widgets import card_text, folder_text

    raw = _raw_filters(customer, order_no, project_name, salesman, quality_grade, date_from, date_to)
    ident = user.ctx.identity
    # 这个岗位用不了收件箱（`orders.inbox`）：不摆状态片、检索栏没有「收件状态」、排法里没有「按收件状态」、也不交给收件箱核对
    # （同电脑版 `_inbox.set_enabled` / `sort_choices` / `_apply_filter_collapse`，2026-11-05 网页版对齐）
    inbox_ok = fx.allowed("orders.inbox", ident)
    sort_keys = [k for k, _label in folder_text.SORT_CHOICES if k != "inbox" or inbox_ok]
    sort_key = sort if sort in card_text.SORT_KEYS and sort in sort_keys else card_text.DEFAULT_SORT
    group = inbox if inbox_ok and any(inbox == k for k, _n, _l in card_text.INBOX_GROUPS) else ""
    hub = _inbox_hub(request) if inbox_ok else None
    chip = hub.chip if hub is not None else None
    # 连不上库是 503、detail 是原因本身（`db.open_conn`）：首页与资源页把它摆进网格正中「列不出订单：打不开数据库——原因」
    with open_conn() as conn:
        filters = _resolve(conn, raw)
        locked = _locked_order(conn, order_no)
        listing = filters
        if filters.order_ids is not None and locked is not None:
            listing = replace(filters, order_ids=None)      # 精确锁定了一单：列表不缩成一行（同电脑版）
        every = customer_overview.list_orders(conn, listing)
        stats = stores.order_stats_text(conn)
        customer_name = _customer_name(conn, filters)

    def level_of(oid) -> str:
        return str(chip(oid)[1] or "") if chip is not None and oid is not None else ""

    shown = [o for o in every if not group or card_text.inbox_group(level_of(o.get("id"))) == group]
    rows = card_text.sort_orders(shown, sort_key, level_of=level_of)
    if hub is not None:
        # 卡片的顺序（屏幕上靠前的先核对），筛掉的那些接在后面（同电脑版 `_inbox_scan`）
        ids = [int(o["id"]) for o in rows]
        seen = set(ids)
        hub.scan(ids + [int(o["id"]) for o in every if int(o["id"]) not in seen])
    current = None
    if locked is not None:
        current = {"id": int(locked["id"]), "name": folder_text.current_name(locked)}
    note = folder_text.filter_note(filters.describe(), group)
    return {
        "columns": list(folder_text.ORDER_COLUMNS),
        "rows": [{"id": int(o["id"]), "values": list(card_text.order_values(o)), "customer": str(o.get("customer") or ""),
                  "order_no": str(o.get("order_no") or ""),
                  # 这一单记着的全部订单号（第一个是订单号，2026-12-12）：右键「改订单号」那一窗照它摆
                  "order_nos": order_ops.numbers_of(o),
                  "status": card_text.canonical_status(str(o.get("status") or "")),
                  # 「详细信息」那一行的悬停放收件那一句（数据；同电脑版 `_inbox_row_tip`，表格不加列）
                  "tip": chip(int(o["id"]))[2] if chip is not None else ""} for o in rows],
        "cards": _cards_json(card_text.folder_cards(rows, sort_key=sort_key, inbox=chip)),
        "sort": sort_key,
        "sorts": [{"key": k, "label": label} for k, label in folder_text.SORT_CHOICES if k in sort_keys],
        # 换了排法 / 看法、出了文件夹之后结果行那一句（电脑版 `set_sort` / `set_folder_view` / `leave_folder` 同一份字，
        # 句号同电脑版提示条的写法；2026-11-05 网页版对齐）
        "sort_said": {k: folder_text.sort_changed(k) + "。" for k in sort_keys},
        "views_said": {m: folder_text.view_switched(m) + "。" for m in folder_text.VIEW_LABELS},
        "back_said": folder_text.BACK_TO_LIST + "。",
        # 一张卡片都没有时网格正中那句（筛空了才说；库本来就空着一个字不说）
        "empty_text": folder_text.grid_empty_text(note) if not rows else "",
        # 「新建订单」那颗键：只看标过「信息收集完全」的文件夹的账号灰着（同电脑版 `_sync_new_order_btn`，闸门在 order_ops）
        "can_new": not limits.confirmed_only(ident),
        # 检索栏「收件状态」那一格（第 7 期）：选项、选着哪一组、状态片的颜色、后台那一份的版本（变了就再取一次）
        "inbox_groups": ([{"key": k, "label": name} for k, name in folder_text.inbox_group_choices()]
                         if inbox_ok else []),
        "inbox": group,
        # 「AI审单」页「云文件夹」那几颗组的键（2026-11-08）：列出来的全部订单（筛之前）各组几单，`card_text.inbox_group_counts`
        "inbox_counts": ([{"key": k, "label": name, "level": level, "count": n}
                          for k, name, level, n in card_text.inbox_group_counts([level_of(o.get("id")) for o in every])]
                         if inbox_ok else []),
        "chip_colors": chip_colors(),
        "inbox_version": int(getattr(hub, "version", 0) or 0),
        "inbox_busy": bool(hub.is_busy()) if hub is not None else False,
        "filter_note": note,
        # 写那一半要的名字（第 2 期）：「更多」「导入资料」两个菜单、右键「改状态」里能手改的那两种（电脑版同一份）
        # 岗位用不了的项不摆（2026-11-02，`MORE_FEATURES`；「导入资料」整个归 `orders.import`）
        "more_menu": [None if e is None else {"key": e[0], "label": e[1]} for e in folder_text.MORE_MENU
                      if e is None or fx.allowed(MORE_FEATURES.get(e[0], "orders"), ident)],
        "import_menu": [{"key": k, "label": label} for k, label in folder_text.IMPORT_MENU
                        if fx.allowed("orders.import", ident)],
        "statuses": [{"key": c, "label": card_text.STATUS_ZH[c]} for c in card_text.MANUAL_STATUSES],
        "stats": folder_text.stats_line(stats, current["name"] if current else ""),
        "current": current,
        "where": folder_text.where_text(order_no=str((locked or {}).get("order_no") or ""), customer=customer_name,
                                        describe=filters.describe()),
        "describe": filters.describe(),
        "selection": folder_text.selection_text(
            customer_name, str(locked.get("order_no") or "") if locked is not None else None),
    }


def _visible_order(conn, oid: int) -> dict:
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    rows = customer_overview.list_orders(conn, LedgerFilter(order_ids=(int(oid),)))
    if not rows:
        raise not_found("这一单已不在当前范围里（被筛掉或删了）。")
    return dict(rows[0])


@router.get("/resources/folder/{oid}", dependencies=ORDERS_PAGE)
def folder(oid: int, user: WebUser = Depends(current_user)) -> dict:
    from bll.auth import limits
    from bll.store import changelog, customer_overview, order_ops, outsource_tab, stores
    from bll.store.order_filter import LedgerFilter
    from bll.store.order_ops import order_said
    from bll.widgets import card_text, folder_text

    ident = user.ctx.identity
    # 外协人员（2026-12-07 用户第 8 条：「外协人员只能看到这一个页签」）：文件、概况、更改记录、已制合同一样都不给——
    # 更改记录里写着这一单发给了别的哪几位外协；他自己那几份在「外协」页签里（`folder_tabs.outsource_state`）
    outsourcer = limits.is_outsourcer(ident)
    with open_conn() as conn:
        row = _visible_order(conn, oid)
        stats = stores.order_stats_text(conn)
        if outsourcer:
            overview, counts, logs, final = {}, {}, [], []
            shown_count = len(outsource_tab.file_ids(conn, int(oid), ident))
        else:
            overview = customer_overview.build_overview(
                conn, filters=LedgerFilter(order_ids=(int(oid),), order_no=str(row.get("order_no") or "")),
                orders=[row], skip_kinds=customer_overview.FOLDER_SKIP_KINDS)
            counts = customer_overview.order_summary(conn, int(oid))
            logs = changelog.list_changes(conn, order_id=int(oid))
            final = customer_overview.final_contract_rows(conn, int(oid))
            shown_count = -1
        # 「改成不公开 / 改成公开」那一颗（2026-12-08，`order_private.state`）：能改的人才摆，字照现在公开不公开
        from bll.store import order_private

        privacy = ({} if outsourcer else
                   order_private.state(conn, int(oid), limits.username_of(ident)))
    where = folder_text.where_text(order_no=str(row.get("order_no") or ""), in_folder=True)
    files, cards = _files_json(overview.get("files"), row)
    final_rows, _ = _files_json(final, row)
    title, missing = card_text.folder_title(row)
    order_no = str(row.get("order_no") or "").strip()
    n_files = shown_count if shown_count >= 0 else len(files)
    return {
        "id": int(oid),
        # 进了这个文件夹之后结果行那一句（同电脑版 `_folder_opened_sentence`：只在这一单的文件真摆上了才这么说）
        "opened": folder_text.folder_opened(order_no, "" if order_no else order_said(row), n_files) + "。",
        "title": title,
        "title_missing": bool(missing),
        "meta": folder_text.folder_meta(row),
        "current_name": folder_text.current_name(row),
        # 页眉那行：文件夹里当前单就是这一单（同电脑版 `_update_stats_text`）
        "stats": folder_text.stats_line(stats, folder_text.current_name(row)),
        "order": {"values": list(card_text.order_values(row)), "customer": str(row.get("customer") or ""),
                  "order_no": str(row.get("order_no") or "").strip(),
                  "order_nos": order_ops.numbers_of(row),
                  "status": card_text.canonical_status(str(row.get("status") or ""))},
        "file_columns": list(folder_text.FILE_COLUMNS),
        "files": files,
        "file_cards": cards,
        "files_note": folder_text.files_note(where, len(files)),
        "summary_title": "" if outsourcer else folder_text.order_summary_title(row),
        "summary": [] if outsourcer else folder_text.order_summary_lines(row, counts),
        "log_columns": list(folder_text.LOG_COLUMNS),
        "logs": _logs_json(logs),
        "log_note": "" if outsourcer else folder_text.log_note(where, len(logs)),
        "final_columns": list(folder_text.FINAL_COLUMNS),
        "final": [{**r, "values": [r["values"][i] for i in folder_text.FINAL_VALUE_INDEXES]} for r in final_rows],
        "final_note": "" if outsourcer else folder_text.final_note(len(final_rows)),
        # 页签（「AI收件箱」第 7 期接上，页签里的东西由 `web/server/routers/inbox.py` 给；「外协」「返利明细」2026-12-07，
        # 由 `web/server/routers/folder_tabs.py` 给）；岗位用不了的那几签不摆，外协人员只有「外协」
        "tabs": _folder_tabs(ident),
        # 能不能往「外协」里放、给外协看（2026-12-07）：岗位那把钥匙 + 「外发给外协」能力（闸门在 bll，这里只为摆不摆那几项）
        "can_share_out": (not outsourcer) and fx.allowed("orders.outsource", ident) and _can_share_out(),
        "privacy": {"private": bool(privacy.get("private")), "can_toggle": bool(privacy.get("can_toggle"))},
    }


@router.get("/resources/scope", dependencies=ORDERS_PAGE)
def scope(customer: str = "", order_no: str = "", project_name: str = "", salesman: str = "",
          quality_grade: str = "", date_from: str = "", date_to: str = "",
          user: WebUser = Depends(current_user)) -> dict:
    """「当前范围的全部文件、概况与更改记录」（电脑版的「所有文件」视图）：照检索栏。"""
    from bll.auth import limits
    from bll.store import changelog, customer_overview, order_filter
    from bll.widgets import folder_text

    raw = _raw_filters(customer, order_no, project_name, salesman, quality_grade, date_from, date_to)
    with open_conn() as conn:
        filters = _resolve(conn, raw)
        order_rows = customer_overview.list_orders(conn, filters)
        overview = customer_overview.build_overview(conn, filters=filters, orders=order_rows)
        sheet_counts = order_filter.task_sheet_counts(conn)
        if not filters.is_empty() or limits.restricted():
            logs = changelog.list_changes(conn, order_ids=[int(o["id"]) for o in order_rows if o.get("id") is not None])
        else:
            logs = changelog.list_changes(conn, hidden_orders=limits.private_hidden_sub())
        customer_name = _customer_name(conn, filters)
    where = folder_text.where_text(customer=customer_name, describe=filters.describe())
    files, cards = _files_json(overview.get("files"))
    head = (overview.get("customer") or {}).get("name") or ""
    return {
        "title": folder_text.SCOPE_TITLE,
        "meta": folder_text.scope_meta(where),
        # 「所有文件」视图只有前三个页签（AI收件箱与已制合同只按一单看）
        "tabs": [{"key": k, "label": folder_text.SECTION_TITLES[k]} for k in ("files", "summary", "log")],
        "file_columns": list(folder_text.FILE_COLUMNS),
        "files": files,
        "file_cards": cards,
        "files_note": folder_text.files_note(where, len(files)),
        "summary_title": folder_text.scope_summary_title(head),
        "summary": folder_text.scope_summary_lines(where, order_rows, sheet_counts, overview.get("stats") or {}),
        "log_columns": list(folder_text.LOG_COLUMNS),
        "logs": _logs_json(logs),
        "log_note": folder_text.log_note(where, len(logs)),
    }


@router.get("/resources/narrow/{oid}", dependencies=ORDERS_PAGE)
def narrow(oid: int, by_customer: bool = False, user: WebUser = Depends(current_user)) -> dict:
    """右键「只看这一单 / 只看这个客户」：检索栏两格填什么、那一句结果（`folder_text.narrow_plan`，电脑版同一份）。
    `customer` / `order_no` 为 null = 那一格不动；两格都是 null = 没法收窄、什么都不动。"""
    from bll.widgets import folder_text

    with open_conn() as conn:
        row = _visible_order(conn, oid)
    customer, order_no, said = folder_text.narrow_plan(row, by_customer=by_customer)
    return {"customer": customer, "order_no": order_no, "result": said}


def _file_row(conn, fid: int) -> dict:
    from bll.store.customer_overview import hidden_file_ids, hidden_file_said

    row = conn.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone()
    if row is None:
        raise not_found("要找的文件不存在，可能已经被删掉了。")
    row = dict(row)
    # 知识库原件按它自己那几条判、按原因说（2026-11-08）；这一行带着 doc_kind 交进去，不是原件就不多查
    if int(fid) in hidden_file_ids(conn, [int(fid)], rows=[row]):
        raise not_found(hidden_file_said(conn, int(fid)) + "。")
    return row


def kb_seed_here(row: dict) -> bool:
    """这一行是知识库原件、还没上云、种子就在这台服务器上（2026-11-08，`originals.local_seed`：只认数据盘 `cache/` 下那一份）。
    这种取件走 `blobs.materialize`（先补传，传不成交种子；种子和登记时的内容对不上不交）；别的机器登记、种子不在这里的照旧取不到。"""
    from bll.store.customer_overview import is_kb_original

    if not is_kb_original(row) or str(row.get("oss_key") or "").strip():
        return False
    from bll.knowledge import originals

    return bool(originals.local_seed(row))


@router.get("/files/{fid}/content")
def file_content(fid: int, inline: bool = Query(False), user: WebUser = Depends(current_user)):
    """取一份文件：PDF 与图片在 `inline=1` 时交给浏览器直接看，其余一律下载（附件）。只读：没上云的照实说取不到——
    例外是这台服务器自己导出的产物（交付页、台账、表单出的单据）上云没成的：本体就在这个进程的导出目录里，照给
    （`exports._local_product`：只认导出那几种、只认导出目录里的，第 2 期）；还有种子在这台服务器上的知识库原件
    （`kb_seed_here`，2026-11-08）。"""
    from bll.ai.tools import name_of
    from bll.store import blobs

    with open_conn() as conn:
        row = _file_row(conn, fid)
        if not str(row.get("oss_key") or "").strip():
            from web.server.routers.exports import _local_product

            local = _local_product(row)
            if local is not None:
                path, said = str(local), ""
            elif kb_seed_here(row):
                path, said = blobs.materialize(conn, {"id": int(fid)})
            else:
                raise not_found(NOT_UPLOADED)
        else:
            path, said = blobs.materialize(conn, {"id": int(fid)})
    if not path:
        raise HTTPException(status_code=502, detail=said or NOT_UPLOADED)
    name = name_of(row) or f"文件{fid}"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    show_inline = bool(inline) and ext in INLINE_TYPES
    media = INLINE_TYPES[ext] if show_inline else (
        "text/plain; charset=utf-8" if (inline and ext in TEXT_TYPES)
        else (mimetypes.guess_type(name)[0] or "application/octet-stream"))
    if inline and ext in TEXT_TYPES:
        show_inline = True
    disposition = "inline" if show_inline else "attachment"
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    headers = {
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return FileResponse(path, media_type=media, headers=headers)
