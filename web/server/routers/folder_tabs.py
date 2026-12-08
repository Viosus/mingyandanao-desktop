"""资源页文件夹「外协」「返利明细」两个页签（2026-12-07 用户第 8、6 条），照电脑版 `activity/orders_activity.py` 的外协那一段
与 `activity/rebate_tab.py`。

判据、写法、字全在 bll 一份，路由只组装：
- 外协：哪几份在这个页签里、放进 / 移出 / 给哪几位看、缺省给谁都在 `bll/store/outsource_tab.py`（哪份文件发给了谁只在
  `bll/store/file_shares.py`）；外协人员的名单走这个进程连账号服务的那个口（`bll/auth/outsource_admin.list_outsourcers`，
  同侧栏「外协管理」那一页）。外协人员自己进文件夹只看得到这个页签、只看发给他自己的那几份（`outsource_tab.rows` 按账号筛，
  资源页 `folder` 那一条同时不给他文件 / 概况 / 更改记录 / 已制合同）；写那几样要「外发给外协」能力（闸门在 bll，这里先一步 403）。
- 返利明细：带出什么、存与扔、看价闸门在 `bll/rebate_form.py`；下载那一份的版式在 `bll/exports_rebate_xls.py`。
  没有看价权限这一页签整个不给（403），判不出按没有。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature
from web.server.routers.resources import ORDERS_PAGE, _files_json, _visible_order

router = APIRouter()


# ── 外协 ─────────────────────────────────────────────────────────────────


def _outsource_open(ident) -> bool:
    """这个人进文件夹看不看得到「外协」页签：外协人员恒看得到（他只有这一个页签），别人照岗位那把钥匙。"""
    from bll.auth import features, limits

    return limits.is_outsourcer(ident) or features.allowed("orders.outsource", ident)


def _require_outsource(user) -> None:
    from bll.auth import features

    if not _outsource_open(user.ctx.identity):
        raise forbidden(features.hidden_said("orders.outsource"))


def _can_share_out() -> bool:
    from bll.auth import caps

    return caps.has(caps.SHARE_OUT)


def _require_share_out(user) -> None:
    from bll.auth import features
    from bll.store import outsource_tab

    if not features.allowed("orders.outsource", user.ctx.identity):
        raise forbidden(features.hidden_said("orders.outsource"))
    if not _can_share_out():
        raise forbidden(outsource_tab.NOT_ALLOWED_SAID)


def _people(request: Request) -> tuple[list | None, str]:
    """本公司的外协人员（能外发的人才去取；取不到是 None + 那一句）。"""
    if not _can_share_out():
        return None, ""
    from bll.auth import outsource_admin as oa

    glass = request.app.state.brain.glass
    return oa.list_outsourcers(transport=getattr(glass, "_transport", None), base_url=glass.base_url)


def _outsource_view(conn, request: Request, oid: int, user, people=None, why: str = "") -> dict:
    from bll.auth.outsource_admin import labels_of
    from bll.store import outsource_tab
    from bll.widgets import card_text, folder_text

    row = _visible_order(conn, oid)
    ident = user.ctx.identity
    rows = outsource_tab.rows(conn, oid, ident, people or [])
    shown = [folder_text.shown_file(f, row) for f in rows]
    files, _cards = _files_json(rows, row)
    for item, f in zip(files, shown):
        users = list(f.get("shared_to") or ())
        values = card_text.file_values(f)
        item["values"] = [values[0], values[3], values[5],
                          "、".join(labels_of(users, people or [])) if users else outsource_tab.NOBODY_SAID]
        item["shared_to"] = users
    can_write = _can_share_out() and _outsource_open(ident) and not _is_outsourcer(ident)
    return {
        "columns": list(outsource_tab.COLUMNS),
        "files": files,
        "note": outsource_tab.note(len(files)),
        "can_write": can_write,
        "people": [{"username": p.username, "name": p.name, "label": p.label} for p in people or []],
        "people_note": why,
        "last": outsource_tab.last_people(conn, oid) if can_write else [],
        "texts": {"put": outsource_tab.PUT_LABEL, "share": outsource_tab.SHARE_LABEL,
                  "remove": outsource_tab.REMOVE_LABEL, "pick_title": outsource_tab.PICK_TITLE,
                  "no_files_picked": outsource_tab.NO_FILES_PICKED, "no_outsourcers": outsource_tab.NO_OUTSOURCERS},
    }


def _is_outsourcer(ident) -> bool:
    from bll.auth import limits

    return limits.is_outsourcer(ident)


@router.get("/resources/folder/{oid}/outsource", dependencies=ORDERS_PAGE)
def outsource_state(oid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """进「外协」页签 / 刷新：这一单发给外协的与放进来的那几份、每份给谁看；能外发的人另带外协名单与缺省勾谁。"""
    _require_outsource(user)
    people, why = _people(request)
    with open_conn() as conn:
        return _outsource_view(conn, request, int(oid), user, people, why)


class OutsourcePutBody(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    usernames: list[str] = Field(default_factory=list)


@router.post("/resources/folder/{oid}/outsource/put", dependencies=WRITABLE)
def outsource_put(oid: int, body: OutsourcePutBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「放入外协」/ 停在这个页签上拖进来：登记档案（不解析）+ 上云 + 单据类型外协资料 + 发给挑的那几位（任务器里跑）。"""
    from bll.auth.outsource_admin import labels_of
    from bll.store import outsource_tab
    from web.server.routers.resources_write import _reporter, _settle_staged

    _require_share_out(user)
    paths = staging.take(user, body.tokens)
    people, _why = _people(request)
    with open_conn() as conn:
        row = _visible_order(conn, int(oid))
    customer = str(row.get("customer") or "").strip()
    users = list(body.usernames or [])
    names = "、".join(labels_of(users, people or []))

    def work(job):
        from bll.store import db

        conn = db.connect()
        try:
            ok, said = outsource_tab.put_files(conn, [str(p) for p in paths], int(oid), customer, users,
                                               _reporter(job, outsource_tab.PUT_LABEL), said_people=names)
            _settle_staged(conn, paths)
            if ok and not users and people is not None and not people:
                said = f"{said} {outsource_tab.NO_OUTSOURCERS}"
            return {"result": said, "ok": bool(ok), "order_id": int(oid)}
        finally:
            conn.close()

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "outsource_put", work, heavy=True).id}


class OutsourceFilesBody(BaseModel):
    file_ids: list[int] = Field(default_factory=list)
    usernames: list[str] = Field(default_factory=list)


def _outsource_write(oid: int, body: OutsourceFilesBody, request: Request, user, action: str) -> dict:
    from bll.auth.outsource_admin import labels_of
    from bll.store import outsource_tab

    _require_share_out(user)
    people, why = _people(request)
    names = "、".join(labels_of(body.usernames, people or []))
    with open_conn() as conn:
        _visible_order(conn, int(oid))
        if action == "share":
            ok, said = outsource_tab.share(conn, int(oid), body.file_ids, body.usernames, said_people=names)
        elif action == "move_in":
            ok, said = outsource_tab.move_in(conn, int(oid), body.file_ids, body.usernames, said_people=names)
        else:
            ok, said = outsource_tab.move_out(conn, int(oid), body.file_ids)
        view = _outsource_view(conn, request, int(oid), user, people, why)
    return {"ok": bool(ok), "said": said, **view}


@router.post("/resources/folder/{oid}/outsource/share", dependencies=WRITABLE)
def outsource_share(oid: int, body: OutsourceFilesBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「给哪几位看」：这几份整份换成这几位（一个都不给 = 收回）。"""
    return _outsource_write(oid, body, request, user, "share")


@router.post("/resources/folder/{oid}/outsource/move_in", dependencies=WRITABLE)
def outsource_move_in(oid: int, body: OutsourceFilesBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「文件」页签右键「移到 ▸ 外协」：挪进来（已制合同不挪）、发给这几位。"""
    return _outsource_write(oid, body, request, user, "move_in")


@router.post("/resources/folder/{oid}/outsource/remove", dependencies=WRITABLE)
def outsource_remove(oid: int, body: OutsourceFilesBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「移出外协」：收回外协可见、外协资料改回未分类（回到「文件」页签）。"""
    return _outsource_write(oid, body, request, user, "remove")


# ── 返利明细 ─────────────────────────────────────────────────────────────


def _require_rebate(user) -> None:
    from bll import rebate_form
    from bll.auth import features

    if not features.allowed("orders.rebate", user.ctx.identity):
        raise forbidden(features.hidden_said("orders.rebate"))
    if not rebate_form.price_ok():
        raise forbidden(rebate_form.NO_PRICE_SAID)


def rebate_open(ident) -> bool:
    """「返利明细」页签摆不摆（资源页 `folder` 那一条问它）：岗位那把钥匙 + 看价权限。"""
    from bll import rebate_form
    from bll.auth import features

    return features.allowed("orders.rebate", ident) and rebate_form.price_ok()


def _rebate_view(rebate, *, said: str = "") -> dict:
    from bll import rebate_form as rf

    qty, area, total = rf.totals(rebate)
    rows = []
    for r in rebate.rows:
        rows.append({**r.to_json(), "area": rf.fmt(rf.area(r, rebate.min_area), 4),
                     "total": rf.fmt(rf.rebate_total(r, rebate.min_area), 2)})
    return {
        "customer": rebate.customer, "project": rebate.project, "rows": rows,
        "edited": bool(rebate.edited),
        "note": rebate.said or rebate.source,
        "said": said,
        "totals": {"qty": rf.fmt(qty), "area": rf.fmt(area, 4), "total": rf.fmt(total, 2)},
        "totals_line": rf.totals_line(rebate),
        "columns": list(rf.COLUMNS), "editable": list(rf.EDITABLE),
        "texts": {"rebuild": rf.REBUILD_LABEL, "add": rf.ADD_ROW_LABEL, "drop": rf.DROP_ROW_LABEL,
                  "download": rf.DOWNLOAD_LABEL, "print": rf.PRINT_LABEL, "no_rows_picked": rf.NO_ROWS_PICKED,
                  "rebuild_question": "照合同重新带出这一单的返利审批表？"},
        "printable": rf.printable_html(rebate) if rebate.rows else "",
    }


@router.get("/resources/folder/{oid}/rebate", dependencies=ORDERS_PAGE)
def rebate_state(oid: int, user: WebUser = Depends(current_user)) -> dict:
    """进「返利明细」页签：人改过的照存着的，没改过的照已制合同 / 明细带出（只在云上的已制合同先取回）。"""
    from bll import rebate_form as rf

    _require_rebate(user)
    with open_conn() as conn:
        _visible_order(conn, int(oid))
        return _rebate_view(rf.build(conn, int(oid)))


class RebateBody(BaseModel):
    customer: str = ""
    project: str = ""
    rows: list[dict] = Field(default_factory=list)


@router.post("/resources/folder/{oid}/rebate", dependencies=[Depends(require_feature("orders.rebate")), *WRITABLE])
def rebate_save(oid: int, body: RebateBody, user: WebUser = Depends(current_user)) -> dict:
    """改了一格：存整张（之后进这个页签照它摆），交回重算过的那一张。"""
    from bll import rebate_form as rf

    _require_rebate(user)
    rebate = rf.from_json(int(oid), body.model_dump())
    with open_conn() as conn:
        _visible_order(conn, int(oid))
        said = rf.save(conn, int(oid), rebate)
    return _rebate_view(rebate, said=said)


@router.post("/resources/folder/{oid}/rebate/rebuild",
             dependencies=[Depends(require_feature("orders.rebate")), *WRITABLE])
def rebate_rebuild(oid: int, user: WebUser = Depends(current_user)) -> dict:
    """「照合同重新带出」：扔掉改过的那一张、重新带出（浏览器先问过那一句）。"""
    from bll import rebate_form as rf

    _require_rebate(user)
    with open_conn() as conn:
        _visible_order(conn, int(oid))
        said = rf.forget(conn, int(oid))
        return _rebate_view(rf.build(conn, int(oid)), said=said)


@router.post("/resources/folder/{oid}/rebate/download", dependencies=ORDERS_PAGE)
def rebate_download(oid: int, body: RebateBody, user: WebUser = Depends(current_user)) -> dict:
    """「下载」：照眼前这一张（含还没存的改动）渲成 xlsx（不登记进档案），交回暂存里的来源与名字——浏览器照
    `preview/src/<来源>/content` 那条老路取下来（同整理页转出来的文件）。"""
    import secrets

    from bll import rebate_form as rf
    from bll.exports_rebate_xls import file_stem, render_rebate

    _require_rebate(user)
    with open_conn() as conn:
        _visible_order(conn, int(oid))
    rebate = rf.from_json(int(oid), body.model_dump())
    # 落进这个人暂存里一个新号目录：过 `uploads.keep_hours` 没人用由暂存那一扫收走（同交上来的文件）
    folder = staging.root_for(user) / secrets.token_hex(12)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{file_stem(rebate.customer, rebate.project)}.xlsx"
    out = Path(folder) / staging.safe_name(name)
    try:
        render_rebate(rebate, out_path=out)
    except (PermissionError, ValueError, OSError) as exc:
        import shutil

        from bll.errtext import said

        shutil.rmtree(folder, ignore_errors=True)
        raise forbidden(said(exc)) if isinstance(exc, PermissionError) else bad_request(said(exc)) from exc
    return {"source": f"staged-{folder.name}", "name": out.name}
