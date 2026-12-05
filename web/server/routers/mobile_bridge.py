"""手机服务端（明言大脑·销售版）调网页版的那几条（2026-11-08 用户对手机那边拍板「第一种吧，没做的都做了」）。

为什么叫网页版读：手机服务端与网页版在同一台 ECS（1.6G 内存，同机还跑着账号服务、ERP 插件、下载页），网页版进程本来就跑着
这一家厂那一份收件箱后台（`web/server/inbox.InboxHub`，`inbox.auto` 开着、`MemoryHigh` 500M / `MemoryMax` 700M）。手机服务端
不另起读文件的进程，读文件、判工厂能不能做、客户标准对国标、转合同草稿都交给这一份；读到的进公司库 `inbox_facts`，手机服务端
现算结论时就读得到（手机那边跑的是电脑版收件引擎的快照，同一个库、同一套判法）。

**门：只给本机的手机服务端，绝不对外。**
- 只认直连：客户端地址是回环、而且请求里没有 `X-Forwarded-For` / `X-Real-IP`。nginx 转进来的请求一定带 `X-Forwarded-For`
  （`web/deploy/nginx_brain_web.conf` 每一组 location 都设了），进程端口本来就只绑 127.0.0.1；
- 认人：`X-Brain-Gls1` 是这个人的 gls1（手机服务端从账号服务取的 profile 里的 `server_token`），用本厂 `cloud_secret` 验签、
  公司对得上（`glassauth.identity_from`，同网页版每个请求重验一次）；限制、文件夹范围、岗位、看价都按它判，更改记录写「<账号>@手机」。
  姓名在 `X-Brain-Name`（UTF-8 百分号编码，只给显示用）；
- 没有会话 cookie、没有 CSRF（不是浏览器）；`web.yaml` 的 `bridge.enabled` 关着时这几条一律 404。

几条（字照电脑版、网页版那一份，不说 AI 怎么干的活，铁律 12）：
- `POST /api/bridge/inbox/scan` {order_ids}：手机资源页列完订单交来的那几单（同网页版资源页列完那一下，`hub.scan`）；只交得进他看得见的；
- `POST /api/bridge/inbox/{oid}/recheck` {include_old}：进文件夹、「重新核对」、「让 AI 读一遍」（`include_old`）——当场零模型算一遍、
  交给后台补读这一单（同网页版 `inbox_recheck`）；`POST …/stop`：「停止」（同网页版，只读的人不许）；
- `POST /api/bridge/inbox/states` {order_ids}：这几单在这一份收件箱里记着的状态片（正在读那一枚也在里面）与后台那一句结果；
- 合同草稿（电脑版 2026-10-21；网页版界面上照旧不做，这几条只给手机）：`GET /api/bridge/drafts/{oid}` 状态、
  `POST /api/bridge/drafts/{oid}` {force} 排一件、`GET …/file?name=` 那一份、`POST …/save` {name} 存进本单。
  **看不到价的人一律 403**（草稿上有单价金额）。
"""

from __future__ import annotations

import ipaddress
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from web.server.db import open_conn
from web.server.deps import WebUser

#: 认人的那两个请求头（手机服务端填）
GLS1_HEADER = "x-brain-gls1"
NAME_HEADER = "x-brain-name"
#: 更改记录里写谁（同手机服务端自己那一路 `<账号>@手机`）
ACTOR_TAIL = "@手机"

NOT_LOCAL = "这几条只给本机的手机服务端用。"
NO_TOKEN = "没带这个人的令牌。"
BAD_TOKEN = "这个人的令牌核对不上。"
BRIDGE_OFF = "手机服务端那几条没开。"
NO_PRICE = "这个账号看不到价钱，合同草稿上有单价金额，看不了。"
NO_DRAFT = "这份草稿已经不在了。"
STALE_DRAFT = "这一单的原件变了，这份草稿没存。"
SAVE_BROKEN = "没存进本单：登记这份合同时出错了。"


def _local(request: Request) -> bool:
    """直连本机：回环地址、没有反代加的那两个头。"""
    if request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip"):
        return False
    host = str(getattr(request.client, "host", "") or "")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


async def bridge_user(request: Request) -> WebUser:
    """这一次是手机服务端替谁来的：只认本机直连 + 验得过的 gls1。绑好这一次请求的上下文（同 `deps.current_user`）。"""
    from bll import context
    from bll.auth import limits
    from web.server import glassauth

    state = request.app.state.brain
    if not bool((state.settings.get("bridge") or {}).get("enabled", True)):
        raise HTTPException(status_code=404, detail=BRIDGE_OFF)
    if not _local(request):
        raise HTTPException(status_code=403, detail=NOT_LOCAL)
    token = str(request.headers.get(GLS1_HEADER) or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail=NO_TOKEN)
    ident = glassauth.identity_from(token, state.auth_cfg, state.company)
    if ident is None:
        raise HTTPException(status_code=401, detail=BAD_TOKEN)
    if limits.is_outsourcer(ident):          # 外协人员没有审单详情（同网页版外协只能看发给自己的文件）
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")
    name = unquote(str(request.headers.get(NAME_HEADER) or "")).strip()[:40]
    ctx = context.RequestContext(identity=ident, gls1=token, display_name=name or ident.username,
                                 actor=f"{ident.username}{ACTOR_TAIL}")
    context.set_for_task(ctx)
    return WebUser(ctx=ctx, csrf="", sid_hash="")


def _inbox_feature(user: WebUser = Depends(bridge_user)) -> WebUser:
    """岗位用不了「审单详情」（`orders.inbox`）的人：同网页版收件箱那一页签，一律 403。"""
    from web.server.features import check

    check("orders.inbox", user.ctx.identity)
    return user


router = APIRouter()


class IdsBody(BaseModel):
    order_ids: list[int] = []


class RecheckBody(BaseModel):
    include_old: bool = False


class DraftBody(BaseModel):
    force: bool = False


class SaveBody(BaseModel):
    name: str = ""


def _hub(request: Request):
    hub = getattr(request.app.state.brain, "inbox", None)
    if hub is None:
        raise HTTPException(status_code=404, detail="收件箱没开。")
    return hub


def _visible_ids(order_ids) -> list[int]:
    """这几单里他看得见的（同网页版资源页那一份范围：只看已确认 / 文件夹范围 / 外协），先后照交来的。"""
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    ids = []
    for x in order_ids or ():
        try:
            oid = int(x)
        except (TypeError, ValueError):
            continue
        if oid not in ids:
            ids.append(oid)
    if not ids:
        return []
    with open_conn() as conn:
        rows = customer_overview.list_orders(conn, LedgerFilter(order_ids=tuple(ids)))
    seen = {int(r["id"]) for r in rows}
    return [i for i in ids if i in seen]


def _check_visible(oid: int) -> None:
    from web.server.routers.inbox import _check_visible as check

    check(int(oid))


def _state(hub, oid: int) -> dict:
    """一单在这一份收件箱里记着的：状态片（正在读也算）、后台那一句结果、后台忙不忙、版本。"""
    chip, level, tooltip = hub.chip(oid)
    return {"order_id": int(oid), "chip": chip, "level": level, "tooltip": tooltip,
            "reading": level == "busy", "said": hub.ai_said(oid), "busy": hub.is_busy(), "version": hub.version}


# ---------------------------------------------------------------- 收件箱

@router.post("/bridge/inbox/scan")
def bridge_scan(body: IdsBody, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """手机资源页列完订单：这几单交给这一份收件箱比指纹、只重算变了的（`auto` 关着什么都不做）。"""
    hub = _hub(request)
    ids = _visible_ids(body.order_ids)
    if ids:
        hub.scan(ids)
    return {"scanned": len(ids), "busy": hub.is_busy(), "version": hub.version}


@router.post("/bridge/inbox/{oid}/recheck")
def bridge_recheck(oid: int, body: RecheckBody, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """进文件夹 /「重新核对」/「让 AI 读一遍」（`include_old`：连已经读过的文件也再读一遍）。"""
    from web.server.routers.inbox import _fresh

    hub = _hub(request)
    _check_visible(oid)
    _fresh(hub, int(oid))
    hub.recheck(int(oid), include_old=bool(body.include_old))
    return _state(hub, int(oid))


@router.post("/bridge/inbox/{oid}/stop")
def bridge_stop(oid: int, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """「停止」：这一轮停下来，排着的也不跑了（同网页版那一颗；只读的人不许）。"""
    from bll.auth import limits

    if limits.read_only(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")
    hub = _hub(request)
    _check_visible(oid)
    hub.stop()
    return _state(hub, int(oid))


@router.post("/bridge/inbox/states")
def bridge_states(body: IdsBody, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """这几单的状态片：{order_id: {chip, level, tooltip, reading, said}}（还没算过的三格是空串）+ 后台忙不忙、版本。"""
    hub = _hub(request)
    items = {}
    for oid in _visible_ids(body.order_ids):
        st = _state(hub, oid)
        items[str(oid)] = {k: st[k] for k in ("chip", "level", "tooltip", "reading", "said")}
    return {"items": items, "busy": hub.is_busy(), "version": hub.version}


# ---------------------------------------------------------------- 合同草稿

def _drafts(request: Request):
    hub = getattr(request.app.state.brain, "drafts", None)
    if hub is None:
        raise HTTPException(status_code=404, detail="合同草稿没开。")
    return hub


def _priced() -> None:
    from bll.auth.service import can_see_price

    try:
        ok = bool(can_see_price())
    except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
        ok = False
    if not ok:
        raise HTTPException(status_code=403, detail=NO_PRICE)


@router.get("/bridge/drafts/{oid}")
def draft_state(oid: int, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """这一单的合同草稿：排着 / 正在转 / 几点转好、每份的名字与还空着的格 / 没转成的原因 / 没有。"""
    _priced()
    _check_visible(oid)
    with open_conn() as conn:
        return _drafts(request).state(conn, int(oid))


@router.post("/bridge/drafts/{oid}")
def draft_request(oid: int, body: DraftBody, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """排一件（`force` = 人点「重新转」）。要不要真转由电脑版那一份 `contract_draft.make` 判（指纹没变不重转、只转最近来过资料的…）。"""
    _priced()
    _check_visible(oid)
    hub = _drafts(request)
    hub.request(user.key, int(oid), force=bool(body.force))
    with open_conn() as conn:
        return hub.state(conn, int(oid))


@router.get("/bridge/drafts/{oid}/file")
def draft_file(oid: int, name: str, request: Request, user: WebUser = Depends(_inbox_feature)) -> FileResponse:
    """草稿说明里记着的那一份 xlsx（名字对不上、文件不在 → 404）。"""
    _priced()
    _check_visible(oid)
    path = _drafts(request).file_path(int(oid), name)
    if path is None:
        raise HTTPException(status_code=404, detail=NO_DRAFT)
    return FileResponse(str(path), filename=path.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/bridge/drafts/{oid}/save")
def draft_save(oid: int, body: SaveBody, request: Request, user: WebUser = Depends(_inbox_feature)) -> dict:
    """「存进本单」：照那份草稿原样存（手机上没有缺漏确认窗，同电脑版「人改过 / 重启过照那份文件原样存」），落导出目录、
    登记 converted、上云，草稿随之拿掉（同电脑版 `_draft_save` / `_register_draft`）。原件变了的不存。"""
    import shutil

    from bll import clock, errtext
    from bll.auth import limits
    from bll.exports import export_root
    from bll.formats import contract_draft as cd
    from bll.store import stores
    from bll.store.order_ops import order_no_of, order_said_of

    if limits.read_only(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")
    _priced()
    _check_visible(oid)
    hub = _drafts(request)
    path = hub.file_path(int(oid), body.name)
    if path is None:
        return {"ok": False, "said": NO_DRAFT}
    with open_conn() as conn:
        if hub.state(conn, int(oid)).get("stale"):
            return {"ok": False, "said": STALE_DRAFT}
        no = order_no_of(conn, int(oid)) or f"单{int(oid)}"
        who = order_said_of(conn, int(oid))
        # 「AI 规矩」里有管合同的「文件起名」规则（2026-11-14，`bll/naming.py`）就照它起，客户与项目取这一单的；没有照原来的名字
        from bll import naming
        from bll.exports import fresh_path

        stem = naming.saved_stem("contract", conn=conn, order_id=int(oid))
        if stem:
            dest = fresh_path(Path(export_root()) / f"{stem}.xlsx")
        else:
            safe = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in no).strip() or f"单{int(oid)}"
            dest = Path(export_root()) / f"{safe}_加工承揽合同_{clock.stamp()}.xlsx"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        except OSError as exc:
            return {"ok": False, "said": f"存不下这份草稿：{errtext.said(exc)}"}
        fid = stores.register_export(conn, dest, order_id=int(oid), doc_kind="converted")
        if fid is None:
            return {"ok": False, "said": SAVE_BROKEN}
        row = conn.execute("SELECT oss_key FROM files WHERE id = ?", (int(fid),)).fetchone()
        cloud = bool(str((row["oss_key"] if row is not None else "") or "").strip())
        said = f"已存进{who}名下{'并上云' if cloud else '（还没上云）'}：{dest.name}。"
        bubbles = cd.companion_of(path)
        if bubbles:
            from bll.dwg.bubbles import companion_path

            target = companion_path(dest)
            try:
                shutil.copyfile(bubbles, target)
                if stores.register_export(conn, target, order_id=int(oid), doc_kind="converted") is None:
                    said += "编号对照图没存进去：登记时出错了。"
                else:
                    said += f"编号对照图：{target.name}。"
            except OSError:
                said += "编号对照图没存进去。"
    hub.drop_file(int(oid), body.name)
    return {"ok": True, "said": said, "name": dest.name, "file_id": int(fid)}


# ---------------------------------------------------------------- 散件审单（2026-11-08「AI审单」页「审几个文件」，`bll/inbox/loose.py`）
#
# 手机服务端自己登记散件（写 files / change_log 两行、上 OSS），读文件、放进云文件夹交给这一份（手机服务端不起读文件的进程）。
# 每一条都按这个人（验过的 gls1）重新收一遍文件：看不见的、知识库原件、有限制的人别人登记的散件一律不收，手机交来的编号不算数。

#: 这一份认得哪几样（手机服务端开「审几个文件」之前先问一声；对不上读文件版本的不开）。
#: `shop`（2026-12-02）：车间草稿本那几条在 `routers/shop_bridge.py`（`/api/bridge/shop/*`）；
#: `quote`（2026-12-04）：手机报价那几条在 `routers/quote_bridge.py`（`/api/bridge/quote/*`、`/api/bridge/prices/*`）
BRIDGE_FEATURES = ("inbox", "drafts", "loose", "shop", "quote")


class LooseBody(BaseModel):
    file_ids: list[int] = []
    include_old: bool = False


class LoosePutBody(BaseModel):
    file_ids: list[int] = []
    order_id: int | None = None
    new_order: dict | None = None


def _loose_feature(user: WebUser = Depends(bridge_user)) -> WebUser:
    """「审几个文件」（`audit.files`）用不了、只读账号：一律 403（同网页版「AI审单」那一页签）。"""
    from bll.auth import limits
    from web.server.features import check

    check("audit", user.ctx.identity)
    check("audit.files", user.ctx.identity)
    if limits.read_only(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")
    return user


def _loose_load(user: WebUser, file_ids):
    from bll.inbox import loose
    from web.server.db import open_conn

    with open_conn() as conn:
        return loose.load(conn, file_ids, username=user.ctx.username)


@router.get("/bridge/hello")
def bridge_hello(user: WebUser = Depends(bridge_user)) -> dict:
    """这一份网页版认得哪几样、判法与读文件的版本（手机服务端对得上读文件版本才开「审几个文件」）。"""
    from bll.inbox.ai_read import READER_REV
    from bll.inbox.service import LOGIC_VERSION

    return {"features": list(BRIDGE_FEATURES), "logic_version": int(LOGIC_VERSION), "reader_rev": int(READER_REV)}


@router.post("/bridge/loose/read")
def bridge_loose_read(body: LooseBody, request: Request, user: WebUser = Depends(_loose_feature)) -> dict:
    """排这几份散件读一遍（`include_old` = 「让 AI 读一遍」）。回 {audit_key, reading, queued, said, left, busy, version}。"""
    hub = _hub(request)
    data = _loose_load(user, body.file_ids)
    if not data.files:
        raise HTTPException(status_code=400, detail="没有要审的文件。")
    return hub.read_loose(user.key, user.ctx.username, [int(f["id"]) for f in data.files], data.audit_key,
                          reread=bool(body.include_old))


@router.post("/bridge/loose/states")
def bridge_loose_states(body: LooseBody, request: Request, user: WebUser = Depends(_loose_feature)) -> dict:
    hub = _hub(request)
    data = _loose_load(user, body.file_ids)
    return hub.loose_state(user.key, data.audit_key)


@router.post("/bridge/loose/stop")
def bridge_loose_stop(body: LooseBody, request: Request, user: WebUser = Depends(_loose_feature)) -> dict:
    hub = _hub(request)
    data = _loose_load(user, body.file_ids)
    return hub.stop_loose(user.key, data.audit_key)


@router.post("/bridge/loose/put")
def bridge_loose_put(body: LoosePutBody, request: Request, user: WebUser = Depends(_loose_feature)) -> dict:
    """放进云文件夹（`loose.put_into_folder`：追加进已有 / 新建一单，全在别处不建空单），那一单交给收件箱重算。
    回 {ok, said, order, created, attached, already, elsewhere, missing}。"""
    from bll.inbox import loose
    from bll.store import db
    from bll.widgets import format_text as ft
    from web.server.features import check

    check("orders.import", user.ctx.identity)
    if body.new_order is not None:
        check("orders.new", user.ctx.identity)
    elif body.order_id is None:
        raise HTTPException(status_code=400, detail=ft.TO_FOLDER_NO_TARGET)
    conn = db.connect()
    try:
        got = loose.put_into_folder(conn, body.file_ids, username=user.ctx.username,
                                    order_id=int(body.order_id) if body.new_order is None else None,
                                    new_order=dict(body.new_order) if body.new_order is not None else None)
    finally:
        conn.close()
    oid = int((got.order or {}).get("order_id") or 0) if got.ok else 0
    hub = getattr(request.app.state.brain, "inbox", None)
    if oid > 0 and hub is not None:
        hub.recheck(oid)
    return {"ok": bool(got.ok), "said": got.said, "order": got.order, "created": bool(got.created),
            "attached": int(got.attached), "already": int(got.already), "elsewhere": list(got.elsewhere),
            "missing": list(got.missing)}


__all__ = ["router", "bridge_user", "GLS1_HEADER", "NAME_HEADER", "BRIDGE_FEATURES"]
