"""侧栏「外协管理」那一页（2026-11-02 网页版，对齐电脑版「外协（第一步）」那一笔，手册十八章）。

有「外发给外协」权限的人（`bll/auth/caps.SHARE_OUT`：admin 恒有、外协人员恒没有）把某个订单文件夹里勾中的几份文件发给勾中的
几个外协人员，或收回。判据、写法、字全在 bll 一份，路由只组装：
- 哪份文件发给了谁：`bll/store/file_shares`（form_drafts 一人一文件一行、整份换、收回、记更改记录；不在这一单名下的不给发、
  没有权限写不了——闸门在那里，这里只是先一步 403 说一句）；
- 外协名单：账号服务 `GET /api/auth/access/outsourcers`（`bll/auth/outsource_admin.list_outsourcers`，经这个进程连账号服务的那个口）；
  取不到把那一句放 `note`，文件夹那一半照摆；页上的字（页名、键名、表头、窗题、那几句）也从那里取；
- 文件夹照这个人的限制列（`customer_overview.list_orders`），一单的文件照五路并集（`order_file_rows`，含本系统出的产物——
  转出来的合同也要能发给外协）；文件名 `bll/ai/tools.name_of`、单据类型 `customer_overview.doc_kind_zh`。
没有权限一律 403 照实说一句（`caps.denied_said`）；看不见的单 404（`limits.hidden_said`）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from web.server.db import forbidden, not_found, open_conn
from web.server.deps import WebUser, current_user

router = APIRouter()


def _require_share_out() -> None:
    from bll.auth import caps

    if not caps.has(caps.SHARE_OUT):
        raise forbidden(caps.denied_said(caps.SHARE_OUT))


def _glass_args(request: Request) -> dict:
    """outsource_admin 用这个进程连账号服务的那个口（本机 8630）；测试里是假账号服务。"""
    glass = request.app.state.brain.glass
    return {"transport": getattr(glass, "_transport", None), "base_url": glass.base_url}


def _texts() -> dict:
    from bll.auth import outsource_admin as oa

    return {"title": oa.PAGE_TITLE, "share": oa.SHARE_BTN, "share_title": oa.SHARE_TITLE,
            "files_count": oa.FILES_COUNT_TEXT, "no_folder": oa.NO_FOLDER,
            "no_files_picked": oa.NO_FILES_PICKED, "no_outsourcers": oa.NO_OUTSOURCERS}


def _people(request: Request) -> tuple[list | None, str]:
    """本公司的外协人员：(名单, 取不到 / 一个都没有时那一句)。取不到是 None（账号形状对的照旧收，名字照账号写）。"""
    from bll.auth import outsource_admin as oa

    return oa.list_outsourcers(**_glass_args(request))


def _people_json(people) -> list[dict]:
    return [{"username": p.username, "name": p.name, "label": p.label} for p in people or []]


def _visible_order(conn, oid: int) -> dict:
    from bll.auth import limits
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    rows = customer_overview.list_orders(conn, LedgerFilter(order_ids=(int(oid),)))
    if not rows:
        raise not_found(limits.hidden_said())
    return dict(rows[0])


def _folder_views(conn, rows: list[dict]) -> list[dict]:
    from bll.auth import outsource_admin as oa
    from bll.store import file_shares
    from bll.store.order_ops import order_no_text

    counts = file_shares.shared_counts(conn, [r["id"] for r in rows])
    out = []
    for r in rows:
        n = int(counts.get(int(r["id"]), 0))
        out.append({"id": int(r["id"]), "order_no": order_no_text(r), "customer": str(r.get("customer") or ""),
                    "project_name": str(r.get("project_name") or ""), "shared": n,
                    "shared_text": oa.SHARED_COUNT_TEXT.format(n=n) if n else ""})
    return out


def _file_views(conn, oid: int, people) -> list[dict]:
    """这一单的文件（五路并集，含本系统出的产物）与每份发给了谁。"""
    from bll.ai.tools import name_of
    from bll.auth import outsource_admin as oa
    from bll.store import file_shares
    from bll.store.customer_overview import doc_kind_zh, order_file_rows

    shares = file_shares.shares_of_order(conn, int(oid))
    out = []
    for r in order_file_rows(conn, int(oid), include_outputs=True):
        users = list(shares.get(int(r["id"]), []))
        out.append({"id": int(r["id"]), "name": name_of(r) or oa.NO_FILE_NAME, "doc_kind_zh": doc_kind_zh(r.get("doc_kind")),
                    "created_at": str(r.get("created_at") or ""), "shared_to": users,
                    "shared_text": "、".join(oa.labels_of(users, people or []))})
    return out


def _files_note(files: list[dict]) -> str:
    from bll.auth import outsource_admin as oa

    return oa.FILES_NOTE.format(n=len(files), shared=sum(1 for f in files if f["shared_to"]))


@router.get("/outsource")
def outsource_state(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """进门 / 「刷新」：这个人看得见的订单文件夹（各有几份发出去了）、本公司的外协名单、表头与页上的字。"""
    from bll.auth import outsource_admin as oa
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    _require_share_out()
    people, why = _people(request)
    with open_conn() as conn:
        folders = _folder_views(conn, customer_overview.list_orders(conn, LedgerFilter()))
    return {
        "folders": folders,
        "outsourcers": _people_json(people),
        "note": why,
        "folder_note": oa.FOLDERS_NOTE.format(n=len(folders), shared=sum(1 for f in folders if f["shared"])),
        "columns": {"folders": list(oa.FOLDER_COLUMNS), "files": list(oa.FILE_COLUMNS)},
        "texts": _texts(),
    }


@router.get("/outsource/folder/{oid}")
def outsource_folder(oid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """点中一个文件夹：这一单的文件，每份写着发给了谁。看不见的单 404 照实说。"""
    from bll.store.order_ops import order_no_text

    _require_share_out()
    people, _why = _people(request)
    with open_conn() as conn:
        row = _visible_order(conn, oid)
        files = _file_views(conn, oid, people)
    return {"id": int(oid), "order_no": order_no_text(row), "customer": str(row.get("customer") or ""),
            "project_name": str(row.get("project_name") or ""), "files": files, "note": _files_note(files)}


class ShareBody(BaseModel):
    oid: int = 0
    file_ids: list[int] = Field(default_factory=list)
    usernames: list[str] = Field(default_factory=list)


@router.post("/outsource/share")
def outsource_share(body: ShareBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「外协可见…」点了「确定」：把这几份的「外协可见」整份换成这几个人（一个都不勾 = 收回），`file_shares.set_shares`
    一道闸不少；要发给的账号不在本公司外协名单里的不发（名单取不到时只收形状对的账号，名字照账号写）。存完这一单的文件重读一遍。"""
    from bll.auth import outsource_admin as oa
    from bll.store import file_shares

    _require_share_out()
    people, _why = _people(request)
    users = file_shares.clean_users(body.usernames)
    if people is not None:
        known = {p.username for p in people}
        strangers = [u for u in users if u not in known]
        if strangers:
            with open_conn() as conn:
                _visible_order(conn, body.oid)
                files = _file_views(conn, body.oid, people)
            return {"ok": False, "said": oa.NOT_OUTSOURCER_SAID.format(names="、".join(strangers)),
                    "files": files, "note": _files_note(files)}
    with open_conn() as conn:
        _visible_order(conn, body.oid)
        ok, said = file_shares.set_shares(conn, int(body.oid), body.file_ids, body.usernames,
                                          said_people="、".join(oa.labels_of(users, people or [])))
        files = _file_views(conn, body.oid, people)
    return {"ok": bool(ok), "said": said, "files": files, "note": _files_note(files)}
