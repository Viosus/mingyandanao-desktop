"""网页版「AI审单」页「审几个文件」那一半（2026-11-08，照电脑版 `activity/audit_activity.py`；判法在 `bll/inbox/loose.py`）。

用户 2026-11-08：「AI审单不仅仅审理已经建好的单子，随便放进去几个文件也应该能审，所以需要单独界面」→ 拍板「先审不建单」。
「云文件夹」那一半不在这里：网页版照资源页那一条（`GET /api/resources/orders`，卡片带角标、`inbox_counts` 各组几单）。

- `POST /api/audit/loose`（要「审几个文件」、能写）：上传暂存的几份（`tokens`）+ 库里已有的几份（`library`）→ 登记成散件
  （`loose.register_paths`，不解析、不建单）→ 交给这一家厂那一份收件箱读（`InboxHub.read_loose`）。后台任务（`jobs`），回 `job_id`。
- `GET /api/audit/loose?ids=`：这几份此刻的审单详情（零模型现算，`view.payload(read_only=False)`：散件那几行只有填写、确认、撤回、
  打开出处文件）、每一份读没读过、新建一单的预填、后台那一组的样子。**不触发读**。
- `POST /api/audit/loose/answer` / `answers` / `choose`（能写，2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里
  挑对的那一个」）：补答一格（填写 / 确认 / 撤回）、「是」那扇小窗的几项、「值」那一格的下拉（`view.choose_plan`：当场记下 / 回 `dialog`
  让浏览器摆那扇小窗 / 「其他…」浏览器自己弹补答那一扇）。写进去走 `bll/inbox/actions.write_loose` / `fill_many_loose`（按审单键存，
  `bll/inbox/loose_answers`），当场零模型重算，交回同 `GET` 那一份 + 那一句。浏览器交来的审单键与这一次现算的对不上就不写。
- `POST /api/audit/loose/carry`（能写）：框里拿掉了几份、不再读时，上一组人填的答案抄给这一组（`loose.carry_answers`）；
  登记（`POST /api/audit/loose`）与 `read` 也收 `from_key` 做同一件事。
- `GET /api/audit/loose/state?key=`：后台那一组的样子（页签开着、在读时隔几秒问一次；变了 `version` 再取一次详情）。
- `POST /api/audit/loose/read`（能写）：「让 AI 读一遍」（`include_old`）/「重新核对」；`POST /api/audit/loose/stop`：停。
- `POST /api/audit/loose/put`（要「导入资料」、新建还要「新建订单」、能写）：放进云文件夹（`loose.put_into_folder`，不建空壳单），
  那一单交给收件箱重算。后台任务。

每一条都按**这个人**重新收一遍文件（`loose.load(username=)`：看不见的、知识库原件、有限制的人别人登记的散件一律不收），浏览器交来的编号不算数。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from web.server import staging
from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature
from web.server.routers.resources_write import _ids, _reporter, _settle_staged

def _not_outsourcer(user: WebUser = Depends(current_user)) -> None:
    """外协人员（只看发给自己的文件）没有这一页：岗位上本来就没有它，这里再拦一道（同电脑版只读账号不摆「审几个文件」）。"""
    from fastapi import HTTPException

    from bll.auth import limits

    if limits.is_outsourcer(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID)


router = APIRouter(dependencies=[Depends(require_feature("audit")), Depends(_not_outsourcer)])

_FILES = [Depends(require_feature("audit.files"))]
#: 上传那一下的动词（底栏进度条上写的）
UPLOAD_VERB = "上传"


class LooseBody(BaseModel):
    tokens: list[str] = []
    library: list[int] = []
    #: 上一组的审单键（框里的文件变了：这一组还没有人填的答案时从它那儿抄，2026-12-12）
    from_key: str = ""


class ReadBody(BaseModel):
    ids: list[int] = []
    include_old: bool = False
    from_key: str = ""


class CarryBody(BaseModel):
    ids: list[int] = []
    from_key: str = ""


class LooseAnswerBody(BaseModel):
    ids: list[int] = []
    audit_key: str = ""
    key: str
    action: str = "fill"
    value: str = ""
    #: 页面上摆着的这一行的 `heard`（2026-12-12 复核，`actions.seen_for`）：服务端写的时候当场重算一份，记进 `seen` 的只认人看见过的
    heard: list[str] | None = None


class LooseManyBody(BaseModel):
    ids: list[int] = []
    audit_key: str = ""
    picks: dict = {}
    heard: dict | None = None


class LooseChooseBody(BaseModel):
    ids: list[int] = []
    audit_key: str = ""
    key: str
    option: str
    heard: list[str] | None = None


class StopBody(BaseModel):
    key: str = ""


class PutBody(BaseModel):
    ids: list[int] = []
    order_id: int | None = None
    new_order: dict | None = None


def _hub(request: Request):
    return getattr(getattr(request.app.state, "brain", None), "inbox", None)


def _parse_ids(text: str) -> list[int]:
    out = []
    for bit in str(text or "").replace("，", ",").split(","):
        bit = bit.strip()
        if bit.isdigit():
            out.append(int(bit))
    return _ids(out)


def _blank_state(key: str) -> dict:
    return {"audit_key": key, "reading": False, "queued": False, "said": "", "left": 0, "busy": False, "version": 0}


def _state(request: Request, user: WebUser, key: str) -> dict:
    hub = _hub(request)
    return hub.loose_state(user.key, key) if hub is not None and key else _blank_state(key)


@router.post("/audit/loose", dependencies=[*_FILES, *WRITABLE])
def register(body: LooseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """几份文件登记成散件、交给收件箱读（后台任务）。任务交回 {file_ids, audit_key, dropped, said}。"""
    paths = staging.take(user, body.tokens) if body.tokens else []
    library = _ids(body.library)
    if not paths and not library:
        raise bad_request("没有要审的文件")
    username = user.ctx.username
    hub = _hub(request)
    from_key = str(body.from_key or "").strip()

    def work(job):
        from bll.inbox import loose
        from bll.store import db

        conn = db.connect()
        try:
            ids, said = loose.register_paths(conn, [str(p) for p in paths], username=username,
                                             progress=_reporter(job, UPLOAD_VERB))
            if paths:
                _settle_staged(conn, paths)
            data = loose.load(conn, ids + [i for i in library if i not in ids], username=username)
            loose.carry_answers(conn, from_key, data)           # 框里加了文件：上一组人填的答案抄过来（2026-12-12）
        finally:
            conn.close()
        kept = [int(f["id"]) for f in data.files]
        if hub is not None and data.audit_key:
            hub.read_loose(user.key, username, kept, data.audit_key)
        return {"file_ids": kept, "audit_key": data.audit_key, "dropped": {k: list(v) for k, v in data.dropped.items()},
                "said": "；".join(said)}

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "audit_loose", work, heavy=True).id}


@router.get("/audit/loose", dependencies=_FILES)
def look(request: Request, ids: str = Query(""), user: WebUser = Depends(current_user)) -> dict:
    """这几份此刻的审单详情（零模型现算；散件那几行只有填写、确认、撤回、打开出处文件）。不触发读。"""
    wanted = _parse_ids(ids)
    if not wanted:
        raise bad_request("没有要审的文件")
    return _look(request, user, wanted)


def _look(request: Request, user: WebUser, wanted: list[int]) -> dict:
    """这几份此刻的样子（`GET /audit/loose` 与补答那几条交回的同一份）。"""
    from bll.inbox import loose, view
    from bll.widgets import audit_text, card_text

    with open_conn() as conn:
        data, res = loose.audit(conn, wanted, username=user.ctx.username)
        states = loose.file_states(conn, data) if data.files else {}
    st = _state(request, user, data.audit_key)
    if res is not None and st.get("reading"):
        res.reading = True                              # 后台正在读这一组：顶上那一枚写「正在读」（同电脑版卡片）
    from bll.inbox.evidence import _name_of           # noqa: PLC0415 - 文件显示名的取法只此一份

    files = [{"id": int(f["id"]), "name": _name_of(f), "state": states.get(int(f["id"]), "unread"),
              "elsewhere": sorted(data.elsewhere.get(int(f["id"])) or ())} for f in data.files]
    chip, level = res.chip() if res is not None else ("", "")
    return {"audit_key": data.audit_key, "files": files, "dropped": {k: list(v) for k, v in data.dropped.items()},
            "dropped_said": audit_text.not_taken(data.dropped),
            "inbox": view.payload(res, read_only=False) if res is not None else None,
            "chip": chip, "level": level, "corner": card_text.inbox_badge(chip, level),
            "followup": res.followup_text() if res is not None else "",
            "prefill": loose.new_order_fields(res), "state": st}


@router.get("/audit/loose/state", dependencies=_FILES)
def state(request: Request, key: str = Query(""), user: WebUser = Depends(current_user)) -> dict:
    return _state(request, user, str(key or "").strip())


@router.post("/audit/loose/read", dependencies=[*_FILES, *WRITABLE])
def read(body: ReadBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「让 AI 读一遍」（`include_old`：读失败过的也重读、工厂能不能做整份重判）/「重新核对」。"""
    from bll.inbox import loose

    hub = _hub(request)
    with open_conn() as conn:
        data = loose.load(conn, _ids(body.ids), username=user.ctx.username)
        loose.carry_answers(conn, str(body.from_key or "").strip(), data)
    if not data.files:
        raise bad_request("没有要审的文件")
    if hub is None:
        return _blank_state(data.audit_key)
    return hub.read_loose(user.key, user.ctx.username, [int(f["id"]) for f in data.files], data.audit_key,
                          reread=bool(body.include_old))


@router.post("/audit/loose/carry", dependencies=[*_FILES, *WRITABLE])
def carry(body: CarryBody, user: WebUser = Depends(current_user)) -> dict:
    """框里拿掉了几份、这一次不再读：上一组人填的答案抄给这一组（`loose.carry_answers`）。交回抄了几格。"""
    from bll.inbox import loose

    with open_conn() as conn:
        data = loose.load(conn, _ids(body.ids), username=user.ctx.username)
        n = loose.carry_answers(conn, str(body.from_key or "").strip(), data)
    return {"audit_key": data.audit_key, "carried": int(n)}


# ---------------------------------------------------------------- 审单详情上人填的那几下（2026-12-12）

def _answered(request: Request, user: WebUser, wanted: list[int], out) -> dict:
    """写完之后交回的那一份：同 `GET /audit/loose`，外加那一句（`result`）、做成没有（`ok`）。"""
    body = _look(request, user, wanted)
    body.update({"result": out.said, "ok": bool(out.ok)})
    return body


@router.post("/audit/loose/answer", dependencies=[*_FILES, *WRITABLE])
def loose_answer(body: LooseAnswerBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """补答一格：fill / confirm / clear（`actions.write_loose`）。"""
    from bll.inbox import actions

    if body.action not in actions.LOOSE_ACTIONS:
        raise bad_request("认不得这一下。")
    if body.action in ("fill", "confirm") and not body.value.strip():
        raise bad_request("空着没有记。")
    wanted = _ids(body.ids)
    if not wanted:
        raise bad_request("没有要审的文件")
    out = actions.write_loose(wanted, body.audit_key, None, body.key, body.action, body.value.strip(),
                              username=user.ctx.username, heard=body.heard)
    return _answered(request, user, wanted, out)


@router.post("/audit/loose/answers", dependencies=[*_FILES, *WRITABLE])
def loose_answer_many(body: LooseManyBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「是」那扇小窗里保存的几项：{项的键: [值, 具体]}（`actions.fill_many_loose`）。"""
    from bll.inbox import actions

    picks = {str(k): tuple(str(x) for x in (v if isinstance(v, (list, tuple)) else [v]))
             for k, v in dict(body.picks or {}).items()}
    picks = {k: v for k, v in picks.items() if v and v[0].strip()}
    if not picks:
        raise bad_request("一项都没填。")
    wanted = _ids(body.ids)
    if not wanted:
        raise bad_request("没有要审的文件")
    heard = ({str(k): [str(x) for x in v if str(x)] for k, v in body.heard.items() if isinstance(v, (list, tuple))}
             if isinstance(body.heard, dict) else None)
    out = actions.fill_many_loose(wanted, body.audit_key, None, picks, username=user.ctx.username, heard=heard)
    return _answered(request, user, wanted, out)


@router.post("/audit/loose/choose", dependencies=[*_FILES, *WRITABLE])
def loose_choose(body: LooseChooseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「值」那一格的下拉里选了一个（`view.choose_plan`，同资源页那一份）：不用再写什么的当场记下；要写具体的 / 后面跟着要问几项的
    回 `dialog`（浏览器摆那扇小窗，一格都不预填，保存时走 `/answers`）；「其他…」浏览器自己弹补答那一扇，这里什么都不写。"""
    from bll.inbox import actions, loose, view

    wanted = _ids(body.ids)
    if not wanted:
        raise bad_request("没有要审的文件")
    with open_conn() as conn:
        _data, shown = loose.audit(conn, wanted, username=user.ctx.username)
    plan = view.choose_plan(shown, body.key, body.option) if shown is not None else None
    if plan is None:
        raise not_found("页面上没有这一项。")
    if plan["do"] == "other":
        return _look(request, user, wanted)
    if plan["do"] in ("fill", "confirm"):
        out = actions.write_loose(wanted, body.audit_key, shown, body.key, plan["do"], plan["value"],
                                  username=user.ctx.username, heard=body.heard)
        return _answered(request, user, wanted, out)
    got = _look(request, user, wanted)
    got["dialog"] = view.pick_dialog(plan)
    return got


@router.post("/audit/loose/stop", dependencies=[*_FILES, *WRITABLE])
def stop(body: StopBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    hub = _hub(request)
    key = str(body.key or "").strip()
    return hub.stop_loose(user.key, key) if hub is not None and key else _blank_state(key)


@router.post("/audit/loose/put", dependencies=[*_FILES, Depends(require_feature("orders.import")), *WRITABLE])
def put(body: PutBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「放进云文件夹」：追加进已有（`order_id`）或新建一单（`new_order`）。后台任务，交回 {said, ok, order, created, …}。"""
    from bll.widgets import format_text as ft

    if body.new_order is not None:
        from web.server import features as fx

        fx.check("orders.new", user.ctx.identity)
    elif body.order_id is None:
        raise bad_request(ft.TO_FOLDER_NO_TARGET)
    ids = _ids(body.ids)
    if not ids:
        raise bad_request(ft.TO_FOLDER_NOTHING)
    username = user.ctx.username
    hub = _hub(request)
    order_id = int(body.order_id) if body.new_order is None and body.order_id is not None else None
    new_order = dict(body.new_order) if body.new_order is not None else None

    def work(job):
        from bll.inbox import loose
        from bll.store import db

        conn = db.connect()
        try:
            got = loose.put_into_folder(conn, ids, username=username, order_id=order_id, new_order=new_order)
        finally:
            conn.close()
        oid = int((got.order or {}).get("order_id") or 0) if got.ok else 0
        if oid > 0:
            from web.server.routers.badges import invalidate_stages

            invalidate_stages()
            if hub is not None:
                hub.recheck(oid)
        return {"said": got.said, "ok": bool(got.ok), "order": got.order, "created": bool(got.created),
                "attached": int(got.attached), "already": int(got.already), "elsewhere": list(got.elsewhere),
                "missing": list(got.missing)}

    state_ = request.app.state.brain
    return {"job_id": state_.jobs.submit(user.key, "audit_put", work, heavy=True).id}


__all__ = ["router"]
