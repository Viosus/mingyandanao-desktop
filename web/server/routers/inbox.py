"""资源页文件夹里「AI收件箱」页签与「检查项」窗（2026-10-27 网页版第 7 期），照电脑版 `ui/widgets/inbox_panel.py` +
`activity/orders_activity.py` 收件箱那一段 + `activity/inbox_items_flow.py`。

数与字一律是电脑版同一份：
- 摆什么（几组、每一行的名字 / 值 / 从哪来 / 悬停、下拉摆着哪一个、右键菜单、产品明细与尺寸展开的那几行、工艺审核与
  工厂能不能做、客户标准对国标）：`bll/inbox/view.payload`；
- 人点的那几下（补答 / 确认 / 撤回 / 不算缺 / 还是要问 / 几项一次记下 / 交收件规则 / 一句话写规则）与那一句：
  `bll/inbox/actions.py`——写完当场零模型算一遍这一单、按结论标订单状态，闸门一道不少；
- 检查项窗：`bll/inbox/custom_items`（读、新加 / 改、停用、恢复、删除、定级别；哪几颗键亮 `buttons_for`）；
- 一句话写规则：`bll/inbox/plain`（模型只翻译、程序认；人点「存」才存，草稿留在这个进程里、只给交它的那个人）；
- 跳回原件那一句：`bll/inbox/source_locate.locate`（取件在后台任务里，交回停到哪一页 / 哪一行、点亮哪一串）。

「页签上此刻摆着的那一份」是这一家厂那一份收件箱（`web/server/inbox.InboxHub`）里记着的这一单的结论：进页签那一下当场零模型
算一遍记进去，后台那一轮读完文件也记进去；写之前拿它核「摆的是不是这一单」（同电脑版）。
只看已确认的账号看不见的那几单，这里一律 404（同资源页 `_visible_order`）。字只说结果与原因（铁律 12），不说 AI 怎么干的活（10-15）。
"""

from __future__ import annotations

import secrets
import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「AI收件箱」（`orders.inbox`，2026-11-02）的人：这一页签的全部接口（含检查项窗、一句话写规则）403、照实说一句
router = APIRouter(dependencies=[Depends(require_feature("orders.inbox"))])

#: 一句话写规则的草稿：{(这个人, 草稿号): (订单 id, plain.Draft)}——人点「存」时拿号认那一份（一个人最多留几份）
_DRAFTS: dict = {}
_DRAFTS_LOCK = threading.Lock()
_DRAFTS_PER_USER = 8


class AnswerBody(BaseModel):
    key: str
    action: str = "fill"
    value: str = ""


class ManyBody(BaseModel):
    picks: dict = {}


class ChooseBody(BaseModel):
    key: str
    option: str


class ExcuseBody(BaseModel):
    mode: str = "once"
    why: str = ""
    scope: str = ""
    conds: list = []
    action: str = ""
    also_waive: bool = True


class SayBody(BaseModel):
    text: str = ""


class CommitBody(BaseModel):
    token: str = ""


class RecheckBody(BaseModel):
    include_old: bool = False


class LocateBody(BaseModel):
    file_id: int
    quote: str = ""


class ItemDraftBody(BaseModel):
    ref: str = ""
    label: str = ""
    kind: str = "text"
    options: list = []
    required: bool = True
    when: str = ""
    picked: list = []
    extra: list = []
    hint: str = ""
    reason: str = ""


class KeysBody(BaseModel):
    keys: list = []


class LevelsBody(BaseModel):
    keys: list = []
    level: str = ""
    reason: str = ""


class TemperBody(BaseModel):
    groups: dict = {}
    pieces: dict = {}


def _hub(request: Request):
    hub = getattr(request.app.state.brain, "inbox", None)
    if hub is None:
        raise not_found("收件箱没开。")
    return hub


def _rules_visible(user: WebUser = Depends(current_user)) -> None:
    """一句话写规则、检查项这几个接口写的是 AI 规则：看不到 AI 规则的人 403（2026-11-01 权限管理，`bll/auth/limits.can_view_rules`）。
    要先认出是谁（`current_user` 绑上这一次请求的人）再判。"""
    from bll.auth import limits

    if not limits.can_view_rules():
        raise HTTPException(status_code=403, detail=limits.VIEW_HIDDEN_SAID[limits.RULES_HIDDEN] + "。")


def _check_visible(oid: int) -> None:
    from web.server.routers.resources import _visible_order

    with open_conn() as conn:
        _visible_order(conn, oid)


def _payload(hub, oid: int, said: str = "", *, ok: bool = True) -> dict:
    """这一单那一份结论交给浏览器（`view.payload`）+ 后台忙不忙、收件规则开关、版本、那一句。"""
    from bll.inbox import actions, view

    res = hub.result(oid)
    body = view.payload(res, ai_said=hub.ai_said(oid))
    if res is None:
        body["summary"] = "正在核对" if hub.is_busy() else "还没核对"
    body.update({
        "result": said, "ok": bool(ok), "busy": hub.is_busy(), "rules_on": actions.rules_on(),
        "version": hub.version, "id": int(oid),
    })
    return body


def _fresh(hub, oid: int) -> None:
    """当场零模型算一遍这一单、记进那一份（进页签、点「重新核对」）。连不上 / 出错照「还没核对」摆。"""
    from bll.inbox import actions

    res, _change = actions.evaluate_now(oid)
    if res is not None:
        hub.put_result(oid, res)


def _shown(hub, oid: int):
    """页签上此刻摆着的那一份：那一份里有就用它，没有（进程刚起、没进过页签）就当场算一遍。"""
    res = hub.result(oid)
    if res is None:
        _fresh(hub, oid)
        res = hub.result(oid)
    return res


def _apply(hub, oid: int, out) -> dict:
    if out.result is not None:
        hub.put_result(oid, out.result)
    return _payload(hub, oid, out.said, ok=out.ok)


def _who() -> str:
    from bll.knowledge.sources import current_proposer_label

    return current_proposer_label()


def _others(hub, oid: int) -> list:
    """这次核对过的另外几单（「不算缺」小窗试跑、一句话写规则要用）：这一份收件箱里记着结论的那几单。"""
    with hub._lock:                                   # noqa: SLF001 - 同一个进程里的那一份，读一眼不改
        ids = [i for i in hub._results if int(i) != int(oid)]   # noqa: SLF001
    return hub.results(ids)


# ---------------------------------------------------------------- 页签

@router.get("/inbox/{oid}")
def inbox_tab(oid: int, request: Request, fresh: bool = False, user: WebUser = Depends(current_user)) -> dict:
    """「AI收件箱」页签：`fresh=1`（进页签那一下）当场零模型算一遍、交给后台补读这一单还没读过的文件（同电脑版 `_inbox_enter`）；
    不带 = 只取那一份里记着的（页签开着、后台在读时隔几秒问一次）。"""
    hub = _hub(request)
    _check_visible(oid)
    if fresh or hub.result(oid) is None:
        _fresh(hub, oid)
        hub.recheck(oid)
    return _payload(hub, oid)


@router.get("/inbox-version")
def inbox_version(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """这一家厂那一份收件箱变了没有（资源页列表与页签拿它判要不要再取一次）。"""
    hub = _hub(request)
    return {"version": hub.version, "busy": hub.is_busy()}


@router.post("/inbox/{oid}/recheck")
def inbox_recheck(oid: int, body: RecheckBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「重新核对」/「让 AI 读一遍」（`include_old`：连已经读过的文件也再读一遍）。"""
    hub = _hub(request)
    _check_visible(oid)
    _fresh(hub, oid)
    hub.recheck(oid, include_old=bool(body.include_old))
    return _payload(hub, oid)


@router.post("/inbox/{oid}/stop", dependencies=WRITABLE)
def inbox_stop(oid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    hub = _hub(request)
    _check_visible(oid)          # 2026-11-04 安全评估：同页签其余几条，看不见的单不许碰
    hub.stop()
    return _payload(hub, oid)


@router.get("/inbox/{oid}/followup")
def inbox_followup(oid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """复制追问清单：要复制的那一段 + 那一句（`view.followup`）。复制那一下在浏览器里做。"""
    from bll.inbox import view

    hub = _hub(request)
    _check_visible(oid)
    text, said = view.followup(_shown(hub, oid))
    return {"text": text, "result": said}


@router.post("/inbox/{oid}/answer", dependencies=WRITABLE)
def inbox_answer(oid: int, body: AnswerBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """补答一格：fill / confirm / clear / ask / unask / unwaive（`actions.write`；waive 走「不算缺」那一条）。"""
    from bll.inbox import actions

    if body.action not in ("fill", "confirm", "clear", "ask", "unask", "unwaive"):
        raise bad_request("认不得这一下。")
    if body.action in ("fill", "confirm") and not body.value.strip():
        raise bad_request("空着没有记。")
    hub = _hub(request)
    _check_visible(oid)
    out = actions.write(oid, _shown(hub, oid), body.key, body.action, body.value.strip())
    return _apply(hub, oid, out)


@router.post("/inbox/{oid}/answers", dependencies=WRITABLE)
def inbox_answers(oid: int, body: ManyBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「是」那扇小窗里保存的几项：{项的键: [值, 具体]}（`actions.fill_many`）。"""
    from bll.inbox import actions

    picks = {str(k): tuple(str(x) for x in (v if isinstance(v, (list, tuple)) else [v]))
             for k, v in dict(body.picks or {}).items()}
    picks = {k: v for k, v in picks.items() if v and v[0].strip()}
    if not picks:
        raise bad_request("一项都没填。")
    hub = _hub(request)
    _check_visible(oid)
    return _apply(hub, oid, actions.fill_many(oid, _shown(hub, oid), picks))


@router.get("/inbox/{oid}/temper")
def inbox_temper(oid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「钢化」那一行旁边「逐片…」那扇窗要的数据（2026-12-07 用户第 12 条，`temper_pick.dialog_data`，电脑版同一份）。"""
    from bll.inbox import temper_pick

    hub = _hub(request)
    _check_visible(oid)
    return temper_pick.dialog_data(getattr(_shown(hub, oid), "temper", None))


@router.post("/inbox/{oid}/temper", dependencies=WRITABLE)
def inbox_temper_save(oid: int, body: TemperBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「逐片…」那扇窗保存的：{组键: [每一片]}、{行键: [每一片]}（`actions.save_temper`，只认窗里摆着的键）。"""
    from bll.inbox import actions

    hub = _hub(request)
    _check_visible(oid)
    return _apply(hub, oid, actions.save_temper(oid, _shown(hub, oid), dict(body.groups or {}), dict(body.pieces or {})))


@router.post("/inbox/{oid}/choose", dependencies=WRITABLE)
def inbox_choose(oid: int, body: ChooseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「值」那一格的下拉里选了一个（`view.choose_plan`）：不用再写什么的当场记下；要写具体的 / 后面跟着要问几项的
    回 `dialog`（浏览器摆那扇小窗，一格都不预填），保存时走 `/answers`。"""
    from bll.inbox import actions, view
    from bll.widgets.date_kind import looks_like_date

    hub = _hub(request)
    _check_visible(oid)
    shown = _shown(hub, oid)
    plan = view.choose_plan(shown, body.key, body.option)
    if plan is None:
        raise not_found("页签上没有这一项。")
    if plan["do"] in ("fill", "confirm"):
        return _apply(hub, oid, actions.write(oid, shown, body.key, plan["do"], plan["value"]))
    spec = plan["spec"]

    def field(child) -> dict:
        return {"key": child.key, "label": child.label, "kind": child.kind,
                "options": [{"value": o, "label": view.option_name(o)} for o in child.options],
                "date": looks_like_date(child.key, child.label)}

    seen: set = set()
    fields = []
    for c in plan["choices"]:
        for child in plan["follow"].get(c, []):
            if child.key not in seen:
                seen.add(child.key)
                fields.append(field(child))
    dialog = {"key": spec.key, "title": f"填写：{spec.label}", "label": spec.label,
              "choices": [{"value": c, "label": view.option_name(c)} for c in plan["choices"]],
              "detail": [c for c in plan["choices"] if c in spec.detail],
              "follow": {c: [f.key for f in plan["follow"].get(c, [])] for c in plan["choices"]},
              "fields": fields, "preset": plan["preset"]}
    out = _payload(hub, oid)
    out["dialog"] = dialog
    return out


# ---------------------------------------------------------------- 「不算缺」小窗与收件规则

def _rule_of(key: str, body: ExcuseBody, customer: str):
    """照人在窗里的选择拼一条 `policy.InboxRule`（同电脑版 `InboxExcuseDialog.rule`）；范围或处理没选回 None。"""
    from bll.inbox.policy import InboxRule

    if body.scope == "mine" and customer:
        customers = (customer,)
    elif body.scope == "all":
        customers = ()
    else:
        return None
    if not body.action:
        return None
    conds: dict = {}
    for pair in body.conds or []:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            conds.setdefault(str(pair[0]), []).append(str(pair[1]))
    return InboxRule(item=key, action=body.action, customers=customers,
                     conds=tuple((c, tuple(v)) for c, v in conds.items()), reason=body.why.strip())


def _excuse_ctx(hub, oid: int, key: str) -> dict:
    from bll import clock
    from bll.inbox import actions

    ctx = actions.excuse_context(_shown(hub, oid), oid, key, _others(hub, oid), who=_who(), at=clock.now_str()[:16])
    if ctx is None:
        raise not_found("页签上没有这一项。")
    return ctx


@router.get("/inbox/{oid}/excuse/{key}")
def excuse_info(oid: int, key: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「不算缺」小窗要摆的：两档能不能都摆（开关）、范围里的客户、条件能摆的值、能交哪几种处理。"""
    hub = _hub(request)
    _check_visible(oid)
    ctx = _excuse_ctx(hub, oid, key)
    return {"title": f"不算缺：{ctx['label']}", "label": ctx["label"], "key": key,
            "allow_rule": bool(ctx["allow_rule"]), "customer": str(ctx["customer"] or "").strip(),
            "classes": [{"key": k, "name": n, "values": list(v)} for k, n, v in ctx["classes"]],
            "actions": [{"key": c, "label": z} for c, z in ctx["actions"]]}


@router.post("/inbox/{oid}/excuse/{key}/preview")
def excuse_preview(oid: int, key: str, body: ExcuseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「以后都不算缺」那一档：将要交上去的规则全文、对这一单与另外几单的试跑、存不进去的原因（全是数据）。"""
    hub = _hub(request)
    _check_visible(oid)
    ctx = _excuse_ctx(hub, oid, key)
    rule = _rule_of(key, body, str(ctx["customer"] or "").strip())
    if rule is None:
        return {"text": "", "trial": [], "problems": [], "ready": False}
    text, problems = ctx["compose"](rule)
    trial = [str(x) for x in ctx["preview"](rule) or () if str(x)]
    problems = [str(p) for p in problems or ()]
    if problems:
        trial.append("存不进去：" + "；".join(p.rstrip("。") for p in problems))
    return {"text": text, "trial": trial, "problems": problems,
            "ready": bool(body.why.strip()) and not problems}


@router.post("/inbox/{oid}/excuse/{key}", dependencies=WRITABLE)
def excuse_do(oid: int, key: str, body: ExcuseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「不算缺」小窗点了「确定」：只这一单 → 标这一格；以后都不算缺 → 交一条待确认的收件规则（`actions.excuse`）。"""
    from bll.inbox import actions

    hub = _hub(request)
    _check_visible(oid)
    shown = _shown(hub, oid)
    if body.mode == "rule":
        ctx = _excuse_ctx(hub, oid, key)
        if not ctx["allow_rule"]:
            raise bad_request("这一项交不了规则。")
        rule = _rule_of(key, body, str(ctx["customer"] or "").strip())
        if rule is None or not body.why.strip():
            raise bad_request("范围、处理、理由没选全。")
        _text, problems = ctx["compose"](rule)
        if problems:
            raise bad_request("存不进去：" + "；".join(str(p).rstrip("。") for p in problems))
        opts = {"mode": "rule", "why": body.why.strip(), "rule": rule, "also_waive": bool(body.also_waive)}
    else:
        opts = {"mode": "once", "why": body.why.strip(), "rule": None, "also_waive": True}
    return _apply(hub, oid, actions.excuse(oid, shown, key, opts, who=_who()))


# ---------------------------------------------------------------- 一句话写规则

def _keep_draft(user_key: str, oid: int, draft) -> str:
    token = secrets.token_urlsafe(9)
    with _DRAFTS_LOCK:
        mine = [k for k in _DRAFTS if k[0] == user_key]
        for old in mine[:-(_DRAFTS_PER_USER - 1)] if len(mine) >= _DRAFTS_PER_USER else []:
            _DRAFTS.pop(old, None)
        _DRAFTS[(user_key, token)] = (int(oid), draft)
    return token


@router.post("/inbox/{oid}/say", dependencies=[Depends(_rules_visible)])
def say_draft(oid: int, body: SayBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """那一句交给后台翻译（一次模型调用）：回任务号；做完交回程序读到的那一句与草稿号（人点「存」才存）。"""
    from bll.inbox import actions

    text = body.text.strip()
    if not text:
        raise bad_request("没写什么。")
    hub = _hub(request)
    _check_visible(oid)
    order = actions.say_order(_shown(hub, oid), oid, _others(hub, oid))
    who = _who()
    state = request.app.state.brain
    owner = user.key

    def work(_job) -> dict:
        from bll.store import db

        conn = db.connect()
        try:
            draft = actions.say_draft(conn, text, order=order, who=who)
        finally:
            conn.close()
        token = _keep_draft(owner, oid, draft) if getattr(draft, "ok", False) else ""
        return {"lines": list(draft.lines()), "ok": bool(getattr(draft, "ok", False)), "token": token}

    return {"job": state.jobs.submit(user.key, "inbox_say", work, heavy=True).id}


@router.post("/inbox/{oid}/say/commit", dependencies=[Depends(_rules_visible), *WRITABLE])
def say_commit(oid: int, body: CommitBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """人点了「存」：只这一单的走补答那条路；别的交给规则中心（`actions.say_commit`）。存成了让收件箱按新规矩重算列着的单。"""
    from bll.inbox import actions

    with _DRAFTS_LOCK:
        got = _DRAFTS.pop((user.key, body.token), None)
    if got is None or int(got[0]) != int(oid):
        raise not_found("这一句的整理结果没有了。")
    hub = _hub(request)
    _check_visible(oid)
    out = actions.say_commit(oid, _shown(hub, oid), got[1], who=_who())
    if out.ok and out.extra.get("rescan"):
        with hub._lock:                                # noqa: SLF001
            ids = list(hub._results)                   # noqa: SLF001
        hub.scan(ids)
        hub.recheck(oid)
    return _apply(hub, oid, out)


# ---------------------------------------------------------------- 跳回原件那一句

@router.post("/inbox-locate")
def locate(body: LocateBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """双击一项 / 「打开出处文件」：取回出处文件、找那一句在哪儿（后台任务）。做完交回 {kind, page, needle, sheet, row, src}：
    pdf / scan 停到那一页点亮那一串；image 直接摆；sheet 去 Excel 编辑页停在那一行；别的下载。"""
    from web.server.routers.resources import NOT_UPLOADED, _file_row

    from bll.ai.tools import name_of

    with open_conn() as conn:
        row = _file_row(conn, body.file_id)
    if not str(row.get("oss_key") or "").strip():
        raise not_found(NOT_UPLOADED)
    state = request.app.state.brain
    fid, wanted, name = int(body.file_id), str(body.quote or ""), str(name_of(row) or row.get("file_name") or "")

    def work(_job) -> dict:
        from bll.inbox.source_locate import locate as find
        from bll.store import blobs, db

        conn = db.connect()
        try:
            path, said = blobs.materialize(conn, {"id": fid})
        finally:
            conn.close()
        if not path:
            raise RuntimeError(said or NOT_UPLOADED)
        spot = find(path, wanted)
        return {"kind": spot.kind, "page": spot.page, "needle": spot.needle, "sheet": spot.sheet, "row": spot.row,
                "src": f"lib-{fid}", "file_id": fid, "name": name}

    return {"job": state.jobs.submit(user.key, "inbox_locate", work).id}


# ---------------------------------------------------------------- 检查项窗

def _items_payload(result: str = "") -> dict:
    from bll.inbox import custom_items as ci

    with open_conn() as conn:
        base, layer = ci.read_state(conn)
    rows = ci.rows_of(base, layer)
    controls = ci.controls_of(base, layer)
    out = []
    for r in rows:
        item = r.item
        conds = [[str(c), list(v)] for c, v in (getattr(item, "conds", ()) or ())] if item is not None else []
        out.append({"key": r.key, "values": list(ci.row_cells(r)), "source": r.source, "status": r.status,
                    "ref": r.ref, "level": r.level, "level_ref": r.level_ref, "custom": r.custom,
                    "draft": {"label": r.label, "kind": r.kind, "options": list(r.options), "required": bool(r.required),
                              "conds": conds, "hint": r.hint or "", "reason": str(getattr(item, "reason", "") or "")}})
    return {"columns": list(ci.ITEM_COLUMNS), "rows": out,
            "controls": [{"key": k, "name": n, "options": list(o)} for k, n, o in controls],
            "kinds": [{"key": k, "label": z} for k, z in ci.KIND_CHOICES], "levels": list(ci.LEVELS),
            "no_condition": ci.NO_CONDITION, "result": result}


def _rows_named(keys) -> list:
    """浏览器交来的那几行（按键认；同一个键在表上只有一行）。"""
    from bll.inbox import custom_items as ci

    with open_conn() as conn:
        base, layer = ci.read_state(conn)
    want = [str(k) for k in keys or []]
    by_key = {r.key: r for r in ci.rows_of(base, layer)}
    return [by_key[k] for k in want if k in by_key]


def _draft_of(body: ItemDraftBody) -> tuple[dict, list]:
    """窗里人填的那几格 → (一份草稿, 窗里那一道查出的原因)（同电脑版 `InboxItemEditDialog.draft` / `_refresh`）。"""
    from bll.inbox.custom_items import NO_OPTION_PICKED

    kind = body.kind if body.kind in ("text", "choice", "file") else "text"
    opts = [str(o).strip() for o in body.options or [] if str(o).strip()] if kind == "choice" else []
    conds: list = []
    picked = [str(x) for x in body.picked or []]
    if body.when and picked:
        conds.append((str(body.when), tuple(picked)))
    conds += [(str(c), tuple(str(v) for v in o)) for c, o in body.extra or [] if c]
    draft = {"label": body.label.strip(), "kind": kind, "options": opts, "required": bool(body.required),
             "conds": conds, "hint": body.hint.strip(), "reason": body.reason.strip()}
    extra = [NO_OPTION_PICKED] if body.when and not picked else []
    return draft, extra


@router.get("/inbox-items", dependencies=[Depends(_rules_visible)])
def items_list(user: WebUser = Depends(current_user)) -> dict:
    return _items_payload()


@router.post("/inbox-items/buttons", dependencies=[Depends(_rules_visible)])
def items_buttons(body: KeysBody, user: WebUser = Depends(current_user)) -> dict:
    """选中这几行时那几颗键亮不亮（`custom_items.buttons_for`）；定级别那扇小窗缺省停在哪一个。"""
    from bll.inbox import custom_items as ci

    rows = _rows_named(body.keys)
    return {**ci.buttons_for(rows), "level_now": ci.common_level(rows)}


@router.post("/inbox-items/check", dependencies=[Depends(_rules_visible)])
def items_check(body: ItemDraftBody, user: WebUser = Depends(current_user)) -> dict:
    """存不存得进去（同 store 写入口那一道）：原因交回去摆在窗底下，有原因时「保存」灰着。"""
    from bll.inbox import custom_items as ci

    draft, extra = _draft_of(body)
    problems = [str(p) for p in ci.draft_problems(draft, body.ref)] + extra if draft["label"] else extra
    return {"problems": problems, "can_save": bool(draft["label"]) and not problems}


def _changed(request: Request) -> None:
    """清单变了：列着的单下一轮按新清单判（指纹里带着清单）。"""
    hub = getattr(request.app.state.brain, "inbox", None)
    if hub is not None:
        with hub._lock:                                # noqa: SLF001
            ids = list(hub._results)                   # noqa: SLF001
        hub.scan(ids)


@router.post("/inbox-items", dependencies=[Depends(_rules_visible)])
def items_save(body: ItemDraftBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """新加一项（`ref` 空）或给本厂加的那一项交一份改法（`custom_items.save_item`；有「审核确认」的人交了当场生效）。"""
    from bll.inbox import custom_items as ci

    draft, extra = _draft_of(body)
    if not draft["label"] or extra:
        raise bad_request("存不进去：" + "；".join(extra) if extra else "名字空着。")
    with open_conn() as conn:
        ok, said = ci.save_item(conn, ci.item_from_draft(draft), base_ref=body.ref)
    if ok:
        _changed(request)
    return {**_items_payload(said), "ok": bool(ok)}


@router.post("/inbox-items/stop", dependencies=[Depends(_rules_visible)])
def items_stop(body: KeysBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.inbox import custom_items as ci

    keys = ci.stop_keys(_rows_named(body.keys))
    if not keys:
        raise bad_request("选中的这几项停不了。")
    with open_conn() as conn:
        done, said = ci.stop_items(conn, keys)
    if done:
        _changed(request)
    return _items_payload(said)


@router.post("/inbox-items/restore", dependencies=[Depends(_rules_visible)])
def items_restore(body: KeysBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.inbox import custom_items as ci

    refs = [ref for ref in (ci.restore_ref(r) for r in _rows_named(body.keys)) if ref]
    if not refs:
        raise bad_request("选中的这几项没有可恢复的。")
    with open_conn() as conn:
        said = ci.withdraw(conn, refs)
    _changed(request)
    return _items_payload(said)


@router.post("/inbox-items/delete", dependencies=[Depends(_rules_visible)])
def items_delete(body: KeysBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.inbox import custom_items as ci

    refs = ci.delete_refs(_rows_named(body.keys))
    if not refs:
        raise bad_request("选中的这几项删不了。")
    with open_conn() as conn:
        said = ci.withdraw(conn, refs)
    _changed(request)
    return _items_payload(said)


@router.post("/inbox-items/levels", dependencies=[Depends(_rules_visible)])
def items_levels(body: LevelsBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """给选中的几项定级别：重要 / 必答 / 可不填（`custom_items.save_levels`，一项一条交给规则中心）。"""
    from bll.inbox import custom_items as ci

    rows = _rows_named(body.keys)
    if not rows or not ci.buttons_for(rows)["level"]:
        raise bad_request("选中的这几项定不了级别。")
    if body.level not in ci.LEVELS:
        raise bad_request(f"级别只认 {' / '.join(ci.LEVELS)}。")
    with open_conn() as conn:
        done, said = ci.save_levels(conn, [(r.key, str(r.level_ref or "")) for r in rows], body.level,
                                    reason=body.reason.strip())
    if done:
        _changed(request)
    return _items_payload(said)
