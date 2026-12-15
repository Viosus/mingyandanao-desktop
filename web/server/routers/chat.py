"""明言AI 的接口（2026-10-27 网页版第 4 期）。照电脑版 `activity/chat_activity.py`；内核与判据在 bll（`bll/ai/chat_service`、
`bll/ai/work_modes`、`bll/widgets/chat_text`、`bll/ai/session_files`），服务端那一层在 `web/server/chat.py`。

- `GET  /api/chat/meta`：问候、示例问题、先摆几条记录、工作模式与「创建工作模式」那扇窗要的几样；
- `GET  /api/chat/sessions`、`POST /api/chat/sessions`：这个人的对话（主人是他的那些，`bll/ai/chat_owner`，电脑版建的也算）、开新对话；
- `POST /api/chat/kb-guide`：开一个「知识库引导」对话、交回替人发的头一句（2026-11-22）；
- `POST /api/chat/agent-build`：开一个「创建助手」对话、交回替人发的头一句（2026-12-15「助手」：明言AI 带着建）；
- `POST /api/chat/kb-maintain`：开一个「知识库维护」对话，不替人发话（2026-11-24）；
- `POST /api/chat/price-maintain`：开一个「价目表维护」对话，不替人发话（2026-12-06）；
- `GET / PATCH / DELETE /api/chat/sessions/{sid}`：记录 + 模式 + 等确认的卡 + 在跑的任务 + 放进来的文件；改名；删；
- `PUT  /api/chat/sessions/{sid}/mode`：模式切换（维护模式验口令，口令只在这一次请求里走一遭）；
- `POST /api/chat/sessions/{sid}/turns`：发一句（后台任务，事件 `chat`）；`POST …/confirm`：确认卡点了；
- 放进对话的文件：`POST /api/chat/describe`（判读）、`GET /api/chat/parse-targets`（挂到哪一单）、
  `POST …/files`（让 AI 读 / 解析入库，后台任务；解析入库之后接着自动核对 → 报价试算）、`POST …/library`（库里的文件直接记进来）、
  `PUT …/files/{fid}/pages`（PDF 选页）、`POST /api/chat/stage-copy`（整理页转出来的文件拖进来：另挂一份暂存号）；
  卡片上的「核对项」（2026-11-05 对齐电脑版 file_drop）：`POST /api/chat/catalog`（读可以挑的那几样，任务）、
  `PUT …/files/{fid}/check`（勾的改了，名单跟着改；登记那一下 `…/files` 也收 `check`）；
- `GET  /api/chat/files/{号}`：依据表这类没登记进库的产物；`GET /api/chat/side`：功能栏「当前上下文」；
- 做出来的文件「存进文件夹」（2026-12-03）：`GET /api/chat/files/folder_menu`（那几项）、`GET /api/chat/files/folders`
  （挑单 / 新建那一扇）、`POST /api/chat/files/to_folder`（后台存，`to_folder.put_all_into_folder`）；
- `POST /api/chat/ask-text`：表格右键「问 AI」的问句（电脑版同一份拼法）；工作模式 `GET / POST / DELETE /api/chat/modes…`。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from web.server import chat as hub_mod
from web.server import staging
from web.server.db import bad_request, forbidden, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server import features as fx
from web.server.features import require_feature

_LOG = logging.getLogger(__name__)
# 岗位用不了「明言AI」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 放文件（`chat.files`）、模式切换（`chat.modes`）、常用工具栏（`chat.tools`）各在那几条接口上再拦一道；
# AI 的工具按岗位筛在 `bll/ai/tools.tool_schemas`（电脑版那一侧），这里不另筛
router = APIRouter(dependencies=[Depends(require_feature("chat"))])

NO_PASSPHRASE = "还没有配置维护口令，没切换到维护模式。"
WRONG_PASSPHRASE = "口令不对。"
TOO_MANY = "口令试错太多次了。"
NO_SUCH_FILE = "那份文件已经不在了。"
NO_SUCH_ACTION = "没有这一种做法。"
NOT_ATTACHED = "这份文件没挂到任何一单，没有自动核对。"
#: 底栏进度环上那一句的动词（同电脑版 `upload_tasks.run_task` 的 label）
IMPORT_VERB = "正在导入"
AUTO_CHECK_VERB = "自动核对"
#: 维护口令：每个人每 10 分钟最多试几次
PASS_WINDOW_S = 600
PASS_MAX = 5


def _hub(request: Request) -> hub_mod.ChatHub:
    state = request.app.state.brain
    hub = getattr(state, "chats", None)
    if hub is None:
        hub = hub_mod.ChatHub()
        state.chats = hub
    return hub


def _uc(request: Request, user: WebUser) -> hub_mod.UserChat:
    return _hub(request).get(user.key)


def _owned(sid: int) -> int:
    from bll.ai import chat_owner

    if not chat_owner.allows(sid):
        raise not_found(hub_mod.GONE)
    return int(sid)


def _mode_json(mode, me: str) -> dict:
    from bll.ai import work_modes

    return {"key": mode.key, "name": mode.name, "builtin": mode.builtin, "shared": not mode.owner,
            "instructions": mode.instructions, "groups": list(mode.groups), "strong": bool(mode.strong),
            "when": str(getattr(mode, "when", "") or ""), "db_id": mode.db_id,
            "can_change": work_modes.can_change(mode, me)}


def _modes_payload(modes, why: str) -> dict:
    from bll.ai import work_modes

    me = work_modes.who()
    # 「订单助手」那种（2026-12-12）不摆进模式列表：它是电脑版进订单文件夹时开的（网页版还没有，29 号账本「待做」）
    shown = [m for m in (modes or work_modes.builtins()) if getattr(m, "in_menu", True)]
    # `can_create`（2026-12-15）= 「创建助手」那一项摆不摆（明言AI 带着建，同电脑版 `work_modes.agent_build_allowed`；
    # 建不了的人不摆，不是灰着）
    return {"modes": [_mode_json(m, me) for m in shown], "why": why or "",
            "can_create": work_modes.agent_build_allowed(), "can_share": work_modes.can_share(), "can_mine": bool(me)}


def _names(modes) -> dict:
    return {m.key: m.name for m in modes}


def _session_row(row: dict, names: dict, uc: hub_mod.UserChat) -> dict:
    from bll.widgets.chat_text import session_label

    sid = int(row["id"])
    title = str(row.get("title") or "新对话")
    mode = str(row.get("mode") or "normal")
    return {"id": sid, "title": title, "mode": mode, "label": session_label(title, mode, names),
            "updated_at": str(row.get("updated_at") or ""),
            "running": bool(uc.running.get(sid)), "waiting": sid in uc.pending}


# ---------------------------------------------------------------- 名册与模式


@router.get("/chat/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes
    from bll.ai.tools import TOOL_GROUPS
    from bll.auth.maintenance import is_configured
    from bll.widgets import chat_text

    from bll.knowledge.model import LAYOUT_ZH, PICK_LAYOUTS

    conf = work_modes.settings()
    return {"greeting": chat_text.GREETING, "examples": list(chat_text.EXAMPLE_QUESTIONS),
            "history_turns": chat_text.history_render_turns(),
            # 确认卡与工具条上逐件那几行：先摆几条、点一次「另有 N 格」再补几条（2026-12-06，与电脑版同一份限值）
            "lines_shown": chat_text.LINES_SHOWN, "lines_page": chat_text.LINES_PAGE,
            "groups": [{"key": k, "label": entry[0]} for k, entry in TOOL_GROUPS.items()],
            "name_max": conf["name_max"], "instructions_max": conf["instructions_max"], "when_max": conf["when_max"],
            "maintenance_ready": bool(is_configured()),
            # 常用工具栏（2026-11-01 电脑版、11-02 网页版）：这个人此刻能用的那几样（看不到 AI 规则的人没有「优化转换规则」；
            # 岗位用不了「常用工具栏」（`chat.tools`）的一样都不摆）
            "tools": [{"key": k, "label": label, "icon": icon} for k, label, icon in chat_text.chat_tools()
                      if fx.allowed("chat.tools", user.ctx.identity)],
            # 「优化转换规则」那扇窗「改哪几类规则」那一排（同「AI 规矩」里「版式」那一排，电脑版 LayoutChecks）
            "layouts": [{"key": "any", "label": LAYOUT_ZH.get("any", "")}]
                       + [{"key": k, "label": LAYOUT_ZH.get(k, k)} for k in PICK_LAYOUTS],
            # 文件卡片上「核对项」那一扇的几个名字与那一格上的字（2026-11-05 对齐电脑版 file_drop；同核对页 check/meta 的 focus）
            "focus": _focus_meta()}


def _focus_meta() -> dict:
    from web.server.routers.check import _focus_meta as check_focus_meta

    return check_focus_meta()


@router.get("/chat/modes", dependencies=[Depends(require_feature("chat.modes"))])
def list_modes(user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes

    with open_conn() as conn:
        modes, why = work_modes.available(conn)
    return _modes_payload(modes, why)


class ModeBody(BaseModel):
    db_id: int | None = None
    name: str = ""
    instructions: str = ""
    groups: list[str] = Field(default_factory=list)
    strong: bool = False
    shared: bool = False
    #: 「什么时候用」（2026-12-15）；不给 = 改的时候照留
    when: str | None = None


@router.post("/chat/modes", dependencies=[Depends(require_feature("chat.modes"))])
def save_mode(body: ModeBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes

    with open_conn() as conn:
        ok, said, _saved = work_modes.save(conn, name=body.name, instructions=body.instructions, groups=body.groups,
                                           strong=body.strong, shared=body.shared, db_id=body.db_id, when=body.when)
        modes, why = work_modes.available(conn)
    return {"ok": bool(ok), "result": said, **_modes_payload(modes, why)}


@router.delete("/chat/modes/{key}", dependencies=[Depends(require_feature("chat.modes"))])
def delete_mode(key: str, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes

    with open_conn() as conn:
        said = work_modes.delete(conn, key)
        modes, why = work_modes.available(conn)
    return {"result": said, **_modes_payload(modes, why)}


# ---------------------------------------------------------------- 对话


@router.get("/chat/sessions")
def sessions(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes
    from bll.ai.chat_service import _sessions

    uc = _uc(request, user)
    with open_conn() as conn:
        rows = _sessions(conn)                 # 只列这个人的（`chat_owner`）
        modes, why = work_modes.available(conn)
    names = _names(modes)
    for sid in list(uc.running):
        hub_mod.running_job(request.app.state.brain, uc, sid, user.key)
    return {"sessions": [_session_row(r, names, uc) for r in rows], **_modes_payload(modes, why)}


class NewSessionBody(BaseModel):
    mode: str = "normal"


@router.post("/chat/sessions")
def new_session(body: NewSessionBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """开新对话：接着用眼前那个对话的模式（维护模式除外——每一次都要验口令，同电脑版 `_new_session`）。"""
    from bll.ai import work_modes

    mode = work_modes.normalize_key(body.mode)
    if mode == work_modes.MAINTENANCE:
        mode = work_modes.NORMAL
    uc = _uc(request, user)
    try:
        sid = uc.service.create_session(mode=mode)
    except OSError as exc:
        from bll.errtext import said

        raise bad_request(f"打不开数据库，开不了新对话：{said(exc)}") from exc
    return {"id": sid, "mode": mode}


@router.post("/chat/kb-guide")
def kb_guide(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「知识库引导」（2026-11-22；知识库页的「引导录入」与常用工具栏那一样，同电脑版 `ChatActivity.start_kb_guide`）：
    开一个「知识库引导」模式的新对话，交回替人发的头一句（浏览器打开这个对话、照常发出去）。
    用不了的人（看不到公司知识库、岗位用不了知识库）403、照实说一句。"""
    from bll.ai import work_modes
    from bll.errtext import said

    why = work_modes.kb_guide_refusal()
    if why:
        raise forbidden(why)
    uc = _uc(request, user)
    title = work_modes.kb_guide_session_title()
    try:
        sid = uc.service.create_session(mode=work_modes.KB_GUIDE)
        uc.service.rename_session(sid, title)
    except OSError as exc:
        raise bad_request(f"打不开数据库，没开始引导：{said(exc)}") from exc
    return {"id": sid, "mode": work_modes.KB_GUIDE, "title": title, "text": work_modes.KB_GUIDE_OPENING}


@router.post("/chat/agent-build")
def agent_build(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「创建助手」（2026-12-15；「模式切换」里「创建助手」与常用工具栏那一样，同电脑版 `ChatActivity.start_agent_build`）：
    开一个「创建助手」模式的新对话，交回替人发的头一句（浏览器打开这个对话、照常发出去）——明言AI 一次问一件事、带着建。
    建不了的人（没登录、岗位用不了「模式切换」）403、照实说一句。"""
    from bll.ai import work_modes
    from bll.errtext import said

    why = work_modes.agent_build_refusal()
    if why:
        raise forbidden(why)
    uc = _uc(request, user)
    title = work_modes.kb_guide_session_title()
    try:
        sid = uc.service.create_session(mode=work_modes.AGENT_BUILD)
        uc.service.rename_session(sid, title)
    except OSError as exc:
        raise bad_request(f"打不开数据库，没开始建助手：{said(exc)}") from exc
    return {"id": sid, "mode": work_modes.AGENT_BUILD, "title": title, "text": work_modes.AGENT_BUILD_OPENING}


@router.post("/chat/kb-maintain")
def kb_maintain(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「知识库维护」（2026-11-24；知识库页的「AI 维护」与常用工具栏那一样，同电脑版 `ChatActivity.start_kb_maintain`）：
    开一个「知识库维护」模式的新对话，**不替人发话**（浏览器打开这个对话、光标放进对话框）。同一个对话历史、同一份模型路由。
    用不了的人（看不到公司知识库也看不到 AI 规则、岗位用不了知识库）403、照实说一句。"""
    from bll.ai import work_modes
    from bll.errtext import said

    why = work_modes.kb_maintain_refusal()
    if why:
        raise forbidden(why)
    uc = _uc(request, user)
    title = work_modes.kb_guide_session_title()
    try:
        sid = uc.service.create_session(mode=work_modes.KB_MAINTAIN)
        uc.service.rename_session(sid, title)
    except OSError as exc:
        raise bad_request(f"打不开数据库，没开始知识库维护：{said(exc)}") from exc
    return {"id": sid, "mode": work_modes.KB_MAINTAIN, "title": title}


@router.post("/chat/price-maintain")
def price_maintain(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「价目表维护」（2026-12-06；报价页「价目表」那一段的「AI 维护」与常用工具栏那一样，同电脑版
    `ChatActivity.start_price_maintain`）：开一个「价目表维护」模式的新对话，**不替人发话**（浏览器打开这个对话、
    光标放进对话框）。用不了的人（岗位用不了价目表、没有「维护价格」）403、照实说一句。"""
    from bll.ai import work_modes
    from bll.errtext import said

    why = work_modes.price_maintain_refusal()
    if why:
        raise forbidden(why)
    uc = _uc(request, user)
    title = work_modes.kb_guide_session_title()
    try:
        sid = uc.service.create_session(mode=work_modes.PRICE_MAINTAIN)
        uc.service.rename_session(sid, title)
    except OSError as exc:
        raise bad_request(f"打不开数据库，没开始价目表维护：{said(exc)}") from exc
    return {"id": sid, "mode": work_modes.PRICE_MAINTAIN, "title": title}


@router.get("/chat/sessions/{sid}")
def session_detail(sid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import session_files, work_modes
    from bll.ai.chat_service import _history

    _owned(sid)
    uc = _uc(request, user)
    with open_conn() as conn:
        row = conn.execute("SELECT id, title, mode FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            raise not_found(hub_mod.GONE)
        history_error = ""
        try:
            history = _history(conn, sid)
        except Exception as exc:  # noqa: BLE001 - 记录读不出单独说，列表照常（同电脑版 sessions_with_history）
            from bll.errtext import said

            _LOG.exception("读对话记录出错")
            history, history_error = [], said(exc)
        modes, _why = work_modes.available(conn)
    files, sends = session_files.load(sid)
    mode = str(row["mode"] or "normal")
    return {"id": sid, "title": str(row["title"] or "新对话"), "mode": mode,
            "mode_name": "" if mode == "normal" else _names(modes).get(mode, ""),
            "history": [hub_mod.turn_json(t) for t in history], "history_error": history_error,
            "card": uc.cards.get(sid) if sid in uc.pending else None,
            "job_id": hub_mod.running_job(request.app.state.brain, uc, sid, user.key),
            "files": files, "sends": sends}


class RenameBody(BaseModel):
    title: str = ""


@router.patch("/chat/sessions/{sid}")
def rename(sid: int, body: RenameBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _owned(sid)
    title = str(body.title or "").strip()
    if not title:
        raise bad_request("名字是空的，没改。")
    _uc(request, user).service.rename_session(sid, title)
    return {"ok": True, "title": title.strip()[:40]}


@router.delete("/chat/sessions/{sid}")
def delete(sid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """删一个对话。问句由服务端照电脑版那一句给（不带 confirm 先回 ask）。"""
    from bll.ai.chat_service import delete_session_rows

    _owned(sid)
    uc = _uc(request, user)
    if hub_mod.running_job(request.app.state.brain, uc, sid, user.key):
        raise bad_request("上一个问题还在回答，没删。")
    with open_conn() as conn:
        said = delete_session_rows(conn, sid)
    with uc.lock:
        uc.pending.pop(sid, None)
        uc.cards.pop(sid, None)
    return {"result": said}


@router.get("/chat/sessions/{sid}/ask-delete")
def ask_delete(sid: int, user: WebUser = Depends(current_user)) -> dict:
    """删之前那一问：「删除对话「X」和里面的 N 条记录？」（同电脑版 `_delete_confirm`，问题 + 对象名）。"""
    from bll.ai import work_modes
    from bll.widgets.chat_text import session_label

    _owned(sid)
    with open_conn() as conn:
        row = conn.execute("SELECT title, mode FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            raise not_found(hub_mod.GONE)
        n = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (sid,)).fetchone()[0]
        modes, _why = work_modes.available(conn)
    label = session_label(str(row["title"] or "新对话"), str(row["mode"] or "normal"), _names(modes))
    return {"ask": f"删除对话「{label}」和里面的 {int(n)} 条记录？"}


class ModeSwitchBody(BaseModel):
    mode: str
    passphrase: str = ""


@router.put("/chat/sessions/{sid}/mode", dependencies=[Depends(require_feature("chat.modes"))])
def switch_mode(sid: int, body: ModeSwitchBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai import work_modes

    _owned(sid)
    uc = _uc(request, user)
    if hub_mod.running_job(request.app.state.brain, uc, sid, user.key):
        raise bad_request("上一个问题还在回答，没切换模式。")
    key = work_modes.normalize_key(body.mode)
    if key == work_modes.MAINTENANCE:
        _check_passphrase(request, user, body.passphrase)
    try:
        mode = uc.service.set_session_mode(sid, key)
    except ValueError as exc:
        from bll.errtext import said

        raise bad_request(said(exc)) from exc
    with open_conn() as conn:
        modes, _why = work_modes.available(conn)
    name = _names(modes).get(mode, "普通对话")
    return {"mode": mode, "mode_name": "" if mode == "normal" else name, "result": f"已切换到「{name}」。"}


def _check_passphrase(request: Request, user: WebUser, passphrase: str) -> None:
    """维护口令：没配置就说没配置；试错有次数（按人）。口令原文不存、不回显、不进日志。"""
    from bll.auth.maintenance import is_configured, verify_passphrase

    if not is_configured():
        raise bad_request(NO_PASSPHRASE)
    hub = _hub(request)
    limiter = getattr(hub, "pass_limiter", None)
    if limiter is None:
        from web.server.ratelimit import LoginLimiter

        limiter = LoginLimiter(window_s=PASS_WINDOW_S, max_attempts=PASS_MAX)
        hub.pass_limiter = limiter
    addr = request.client.host if request.client else ""
    if not limiter.allow(addr, user.key):
        raise forbidden(TOO_MANY)
    passed, why = verify_passphrase(str(passphrase or ""))
    if not passed:
        raise forbidden(why or WRONG_PASSPHRASE)
    limiter.clear(addr, user.key)


# ---------------------------------------------------------------- 一轮


class TurnBody(BaseModel):
    text: str = ""
    #: 浏览器上做好了的页（`pages/registry.ts` 的 BUILT_PAGES）：明言AI 要跳的页网页版还没有时照实回给模型
    pages: list[str] | None = None


@router.post("/chat/sessions/{sid}/turns")
def send(sid: int, body: TurnBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """发一句：后台任务（事件 `chat`）。正在答、还有一张卡没确认时不发（同电脑版 `_busy_refusal`）。
    这个对话还没有一条记录、也不是维护模式时，拿这一句的前 20 个字起名（同电脑版 `_dispatch`；起名失败不拦发送）。"""
    from bll.ai import session_files
    from bll.widgets.chat_text import context_rows

    _owned(sid)
    text = str(body.text or "").strip()
    if not text:
        raise bad_request(hub_mod.EMPTY_TEXT)
    state = request.app.state.brain
    uc = _uc(request, user)
    with uc.lock:                                      # 判在不在跑与记下这一件是一步（同一个人两个页签同时发）
        if uc.running.get(sid) and hub_mod.running_job(state, uc, sid, user.key):
            raise bad_request(hub_mod.BUSY)
        if sid in uc.pending:
            raise bad_request(hub_mod.WAITING)
        _title_from(uc, sid, text)
        files, sends = session_files.load(sid)
        context = context_rows(files)
        session_files.save(sid, files, sends + 1)      # 发过一句：之后再放进来的文件是新的一批
        job = state.jobs.submit(user.key, "chat", hub_mod.turn_job(uc, sid, text, context, body.pages), heavy=True)
        uc.running[sid] = job.id
    return {"job_id": job.id}


def _title_from(uc: hub_mod.UserChat, sid: int, text: str) -> None:
    try:
        with open_conn() as conn:
            row = conn.execute("SELECT mode FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
            n = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (sid,)).fetchone()[0]
        if row is not None and int(n) == 0 and str(row["mode"] or "") != "maintenance":
            uc.service.rename_session(sid, text[:20])
    except Exception:  # noqa: BLE001 - 给对话起名不许拦住发送（2026-09-15）
        _LOG.exception("给对话起名失败（不拦发送）")


class ConfirmBody(BaseModel):
    approved: bool = False
    pages: list[str] | None = None
    #: 几项合成一张卡时人勾掉的那几项（工具调用编号，2026-11-05）
    skip: list[str] | None = None


@router.post("/chat/sessions/{sid}/confirm")
def confirm(sid: int, body: ConfirmBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _owned(sid)
    state = request.app.state.brain
    uc = _uc(request, user)
    with uc.lock:
        turn = uc.pending.pop(sid, None)
        uc.cards.pop(sid, None)
        if turn is None:
            raise bad_request(hub_mod.STALE_CARD)
        job = state.jobs.submit(user.key, "chat", hub_mod.resume_job(uc, sid, turn, body.approved, body.pages, body.skip or ()),
                                heavy=True)
        uc.running[sid] = job.id
    return {"job_id": job.id}


# ---------------------------------------------------------------- 放进对话的文件


class DescribeBody(BaseModel):
    token: str


@router.post("/chat/describe", dependencies=[Depends(require_feature("chat.files"))])
def describe(body: DescribeBody, user: WebUser = Depends(current_user)) -> dict:
    """浏览器刚交上来的那一份：格式、像什么单据、多大；能不能解析入库；PDF 几页。"""
    from bll.widgets import chat_text

    path = staging.take(user, [body.token])[0]
    fmt, _kind, detail = chat_text.describe_file(path, name=path.name)
    return {"token": body.token, "name": path.name, "fmt": fmt, "detail": detail,
            "can_parse": chat_text.can_parse(fmt), "pages": chat_text.pdf_pages(path) if fmt.startswith("pdf") else 0,
            "can_check": fmt in CHECK_PICK_FMTS}


# ---------------------------------------------------------------- 文件卡片上的「核对项」（2026-11-05 对齐电脑版 file_drop）

#: 「核对项」那一格只给这几种（读起来不叫模型、不转 CAD）。同电脑版 `ui/widgets/file_drop._CHECK_PICK_FMTS`
#: （那一份在 Qt 那一层，服务端 import 不了；`tests/test_web_parity_chat_shell.py` 钉着两份相同）
CHECK_PICK_FMTS = ("xls", "xlsx", "csv", "pdf_text", "docx", "doc", "text", "rtf", "xls_html", "xml_sheet")
#: 读出来没有能挑的、读没成（同电脑版 `file_drop._CatalogWorker` 那两句，测试钉着）
NOTHING_TO_PICK = "这份文件里没读出可以挑的项。"
CATALOG_FAILED = "这份文件没读成。"
#: 底栏进度环上那一句的动词（库里的那一份要先取回来）
FETCH_VERB = "正在取回"


def catalog_of_path(path: Path) -> dict:
    """把一份读一遍，收成「核对项」那一扇要摆的清单（同电脑版 `file_drop._CatalogWorker.run`，判据在 `bll/check/focus`）。
    回 {"catalog": {...} 或 None, "said": 没成时那一句}。只读，不碰库。"""
    from bll.check import focus as focus_mod
    from bll.check.from_files import read_box
    from web.server.routers.check import _catalog_json

    try:
        box = read_box([str(path)], label="核对框")
        fc = focus_mod.catalog_of([box]).file(str(path))
        if fc is None or not (fc.rows or len(fc.aspects) > 1 or fc.columns):
            return {"catalog": None, "said": NOTHING_TO_PICK}
        return {"catalog": _catalog_json(fc), "said": ""}
    except Exception as exc:  # noqa: BLE001 - 细节进日志，卡片上给人话
        _LOG.warning("读核对项没成 %s: %r", path.name, exc)
        return {"catalog": None, "said": CATALOG_FAILED}


class CatalogBody(BaseModel):
    #: 还没「让 AI 读」的那一份（暂存号）；读过的给 file_id（暂存那一份上了云就删了，按编号取回）
    token: str = ""
    file_id: int | None = None


@router.post("/chat/catalog", dependencies=[Depends(require_feature("chat.files"))])
def catalog(body: CatalogBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """文件卡片上点了「核对项」：读这一份（后台任务，库里那一份只在云上时先取回），交回可以挑的那几样。
    只给 `CHECK_PICK_FMTS` 那几种（扫描件、图片、图纸读起来要叫模型 / 转 CAD，电脑版那一格也不摆）。"""
    from bll.widgets import chat_text

    path: Path | None = None
    if body.token:
        try:
            path = staging.take(user, [body.token])[0]
        except Exception:  # noqa: BLE001 - 暂存那一份没了（上了云就删）：有编号就按编号取回
            path = None
    fid = None
    name = ""
    if path is None:
        if body.file_id is None:
            raise bad_request(NO_SUCH_FILE)
        from bll.ai.tools import name_of
        from web.server.routers.resources import _file_row

        with open_conn() as conn:
            row = _file_row(conn, int(body.file_id))        # 看不见的那一份在这里就 404
        fid, name = int(row["id"]), name_of(row) or f"文件{row['id']}"
    elif chat_text.sniff_fmt(path) not in CHECK_PICK_FMTS:
        return {"job_id": None, "catalog": None, "said": NOTHING_TO_PICK}

    def work(job):
        local = path
        if local is None:
            from bll.store import blobs, db
            from web.server.routers.check import _named_link

            conn = db.connect()
            try:
                def report(sent, total, *_a):
                    try:
                        job.progress(done=int(sent), total=int(total or 0), label=name, verb=FETCH_VERB)
                    except (TypeError, ValueError):
                        pass

                got, why = blobs.materialize(conn, {"id": fid}, progress=report)
            finally:
                conn.close()
            if not got:
                return {"catalog": None, "said": why or CATALOG_FAILED}
            local = _named_link(int(fid), name, Path(str(got)))
            if chat_text.sniff_fmt(local) not in CHECK_PICK_FMTS:
                return {"catalog": None, "said": NOTHING_TO_PICK}
        return catalog_of_path(Path(local))

    job = request.app.state.brain.jobs.submit(user.key, "chat_catalog", work, heavy=True)
    return {"job_id": job.id}


class CheckBody(BaseModel):
    #: 「核对项」勾的：{"items": [...], "aspects": [...], "columns": [...]}；空 = 全部核
    check: dict = Field(default_factory=dict)


@router.put("/chat/sessions/{sid}/files/{fid}/check", dependencies=[Depends(require_feature("chat.files"))])
def set_check(sid: int, fid: int, body: CheckBody, user: WebUser = Depends(current_user)) -> dict:
    """卡片上的「核对项」改了：名单里这一份跟着改，下一句起 check_files 只核那几行、那几样（同电脑版 `_on_card_pages`）。"""
    from bll.ai import session_files

    _owned(sid)
    files, sends = session_files.load(sid)
    hit = False
    for r in files:
        if int(r.get("file_id") or 0) == int(fid):
            r.pop("check", None)
            check = session_files.clean_check(body.check)
            if check:
                r["check"] = check
            hit = True
    if not hit:
        raise not_found(NO_SUCH_FILE)
    session_files.save(sid, files, sends)
    return {"files": files}


@router.get("/chat/parse-targets", dependencies=[Depends(require_feature("chat.files"))])
def parse_targets(current: int | None = Query(None), user: WebUser = Depends(current_user)) -> dict:
    """「解析入库 · 挂到哪一单」：订单（最近的在前，最多 200 条）+ 资源页开着的那一单（看得见才算）。"""
    from bll.store.order_ops import order_label, orders_for_selector

    with open_conn() as conn:
        try:
            orders = orders_for_selector(conn, [])[:200]
        except Exception:  # noqa: BLE001 - 列不出单子不该拦住导入（同电脑版）
            _LOG.exception("列订单失败")
            orders = []
        cur = None
        if current is not None:
            cur = next((o for o in orders if int(o["id"]) == int(current)), None)
            if cur is None:
                row = conn.execute("SELECT id, order_no, customer, project_name FROM orders WHERE id = ?",
                                   (int(current),)).fetchone()
                visible = row is not None and any(int(o["id"]) == int(current) for o in orders_for_selector(conn, []))
                cur = dict(row) if visible else None
    return {"orders": [{"id": int(o["id"]), "label": order_label(o)} for o in orders],
            "current": None if cur is None else {
                "order_id": int(cur["id"]), "order_no": str(cur.get("order_no") or ""),
                "project": str(cur.get("project_name") or "")}}


class FileBody(BaseModel):
    token: str
    action: str = "register"
    #: 解析入库挂到哪一单：current（资源页开着的那一单）/ pick（挑的那一单）/ none（先不挂单）
    where: str = "none"
    order_id: int | None = None
    pages: list[int] = Field(default_factory=list)
    page_total: int = 0
    #: 卡片上「核对项」勾的（2026-11-05 对齐电脑版 `_card_page_pick`）：登记那一下一起记进名单
    check: dict | None = None


@router.post("/chat/sessions/{sid}/files", dependencies=[Depends(require_feature("chat.files"))])
def decide_file(sid: int, body: FileBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """卡片上按了「让 AI 读」（登记 + 上云 + 拿编号）或「解析入库」（照选的那一单解析）——后台任务。
    拿到编号的记进这个对话的文件名单（`seq` = 放的时候已经发过几句）；解析入库成了、落进了哪一单，接着自动核对 → 报价试算
    （`bll/workflow/pipeline.after_import`，只核这份文件真正落到的那一单）。"""
    from bll.widgets import chat_text

    _owned(sid)
    action = str(body.action or "")
    if action not in ("register", "parse"):
        raise bad_request(NO_SUCH_ACTION)
    path = staging.take(user, [body.token])[0]
    order_id = int(body.order_id) if (action == "parse" and body.where in (chat_text.WHERE_CURRENT, chat_text.WHERE_PICK)
                                       and body.order_id is not None) else None
    where_label = ""
    if order_id is not None:
        with open_conn() as conn:
            from bll.store.order_ops import order_label, orders_for_selector

            hit = next((o for o in orders_for_selector(conn, []) if int(o["id"]) == order_id), None)
        if hit is None:
            raise not_found("这一单已不在当前范围里（被筛掉或删了）。")
        where_label = str(hit.get("order_no") or "") if body.where == chat_text.WHERE_CURRENT else order_label(hit)
    where_said = chat_text.where_said(body.where if order_id is not None else chat_text.WHERE_NONE, where_label) \
        if action == "parse" else ""
    pick = ({"pages": sorted({int(p) for p in body.pages if int(p) >= 0}), "page_total": max(0, int(body.page_total))}
            if body.pages else {})
    from bll.ai.session_files import clean_check

    check = clean_check(body.check)
    if check:
        pick["check"] = check

    def work(job):
        from bll.ai import session_files
        from bll.sources import importer
        from bll.store import db

        conn = db.connect()
        try:
            def report(sent, total):
                try:
                    job.progress(done=int(sent), total=int(total), label=path.name, verb=IMPORT_VERB)
                except (TypeError, ValueError):
                    pass

            result = importer.import_file(conn, str(path), parse=action == "parse", order_id=order_id, progress=report)
            said = chat_text.import_said(conn, result, action, order_id, where_said)
            out: dict[str, Any] = {"result": said, "ok": bool(result.ok), "file_id": result.file_id,
                                   "parsed": bool(getattr(result, "parsed", False)), "order_id": result.order_id,
                                   "pipeline": None}
            if result.ok and result.file_id:
                staging.drop_if_on_cloud(conn, path, result.file_id)
                files, sends = session_files.load(sid)
                many = list(getattr(result, "file_ids", None) or [])
                if len(many) > 1:
                    # 压缩包拆开解析入库的（2026-11-18，`importer._import_archive`）：里面每一份都记进这个对话
                    names = list(getattr(result, "file_names", None) or [])
                    for i, one in enumerate(many):
                        chat_text.remember_row(files, int(one), names[i] if i < len(names) else path.name, sends, {})
                else:
                    chat_text.remember_row(files, int(result.file_id), path.name, sends, pick)
                session_files.save(sid, files, sends)
                out["files"] = files
                from web.server.routers.badges import invalidate_stages

                invalidate_stages()
            if action == "parse" and out["parsed"]:
                if not result.order_id:
                    out["pipeline"] = {"steps": [NOT_ATTACHED], "suggestion": ""}
                else:
                    from bll.workflow.pipeline import after_import

                    job.progress(done=0, total=-1, label=path.name, verb=AUTO_CHECK_VERB)
                    outcome = after_import(conn, int(result.order_id))
                    out["pipeline"] = {"steps": list(outcome.steps), "suggestion": outcome.suggestion}
            return out
        finally:
            conn.close()

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "chat_file", work, heavy=True).id}


class LibraryBody(BaseModel):
    files: list[dict] = Field(default_factory=list)


@router.post("/chat/sessions/{sid}/library", dependencies=[Depends(require_feature("chat.files"))])
def add_library(sid: int, body: LibraryBody, user: WebUser = Depends(current_user)) -> dict:
    """资源页拖过来、粘过来的库里的文件：本来就登记着，直接记进这个对话（同电脑版 `on_library_files_dropped`）。"""
    from bll.ai import session_files
    from bll.ai.tools import name_of
    from bll.widgets import chat_text
    from web.server.routers.resources import _file_row

    _owned(sid)
    ids = []
    for f in body.files or []:
        try:
            ids.append(int(f.get("id")))
        except (TypeError, ValueError, AttributeError):
            continue
    if not ids:
        raise bad_request(NO_SUCH_FILE)
    with open_conn() as conn:
        rows = [_file_row(conn, fid) for fid in ids]      # 看不见的那一份在这里就 404
    files, sends = session_files.load(sid)
    for row in rows:
        chat_text.remember_row(files, int(row["id"]), name_of(row) or f"文件{row['id']}", sends)
    session_files.save(sid, files, sends)
    names = "、".join(f"{name_of(r) or '文件 #' + str(r['id'])}（文件编号 #{r['id']}）" for r in rows)
    return {"files": files, "sends": sends, "result": f"已放进对话：{names}。"}


class OptimizeEntry(BaseModel):
    #: 从电脑上交进来的那一份（暂存号）；资源页拖来的库里的文件给 file_id
    token: str = ""
    file_id: int | None = None
    name: str = ""


class OptimizeBody(BaseModel):
    human: list[OptimizeEntry] = Field(default_factory=list)
    inputs: list[OptimizeEntry] = Field(default_factory=list)
    notes: str = ""
    layouts: str | list[str] = "contract"


@router.post("/chat/rule-optimize", dependencies=[Depends(require_feature("chat.tools"))])
def rule_optimize(body: OptimizeBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「开始优化」（常用工具栏的第一样，同电脑版 `ChatActivity.start_rule_optimize`）：开一个「总结规则」模式的新对话、
    记下任务（改哪几类、临时信息，`bll/rules/optimize`）、文件按角色记进去，交回替人发的那一句（浏览器打开这个对话、
    文件传完了照常发出去）。库里的文件直接记；电脑上交进来的那几份在后台登记（事件 `chat_file`，交回 `files`）。"""
    from bll.ai import session_files, work_modes
    from bll.ai.tools import name_of
    from bll.auth import limits
    from bll.errtext import said
    from bll.rules import optimize
    from bll.widgets import chat_text
    from web.server.routers.resources import _file_row

    if not limits.can_view_rules():
        raise forbidden(limits.VIEW_HIDDEN_SAID[limits.RULES_HIDDEN] + "。")
    notes = str(body.notes or "").strip()
    human = [e for e in body.human if e.token or e.file_id is not None][:1]
    inputs = [e for e in body.inputs if e.token or e.file_id is not None]
    if not human:
        raise bad_request(optimize.NO_HUMAN)
    if not inputs and not notes:
        raise bad_request(optimize.NO_INPUT)
    library: list[tuple[str, int, str]] = []
    staged: list[tuple[str, str]] = []
    with open_conn() as conn:
        for role, entries in ((optimize.ROLE_HUMAN, human), (optimize.ROLE_INPUT, inputs)):
            for e in entries:
                if e.file_id is not None:
                    row = _file_row(conn, int(e.file_id))      # 看不见的那一份在这里就 404
                    library.append((role, int(row["id"]), name_of(row) or e.name or f"文件{row['id']}"))
                else:
                    staged.append((role, e.token))
    paths = staging.take(user, [t for _r, t in staged]) if staged else []
    task = optimize.make(body.layouts or "contract", notes)
    uc = _uc(request, user)
    try:
        sid = uc.service.create_session(mode=work_modes.RULE_LEARN)
        uc.service.rename_session(sid, optimize.session_title(task))
    except OSError as exc:
        raise bad_request(f"打不开数据库，没开始优化：{said(exc)}") from exc
    optimize.save(sid, task)
    files, sends = session_files.load(sid)
    for role, fid, name in library:
        chat_text.remember_row(files, fid, name, sends, role=role)
    session_files.save(sid, files, sends)
    human_names = [n for r, _f, n in library if r == optimize.ROLE_HUMAN] + \
        [p.name for (r, _t), p in zip(staged, paths) if r == optimize.ROLE_HUMAN]
    input_names = [n for r, _f, n in library if r == optimize.ROLE_INPUT] + \
        [p.name for (r, _t), p in zip(staged, paths) if r == optimize.ROLE_INPUT]
    request_text = optimize.request_text(task, human_names, input_names)
    try:
        # 任务（2026-11-08 agent 层，`bll/agent/tasks`）：存公司库，电脑版打开这个对话也接着跑
        uc.service.start_task(sid, work_modes.RULE_LEARN, title=optimize.session_title(task), goal=request_text,
                              state={"optimize": task.to_dict()})
    except OSError as exc:
        _LOG.warning("优化任务没存进库（照本机那份跑）: %r", exc)
    out = {"id": sid, "mode": work_modes.RULE_LEARN, "title": optimize.session_title(task),
           "text": request_text, "files": files, "job_id": None}
    if not paths:
        return out
    roles = [r for r, _t in staged]

    def work(job):
        from bll.sources import importer
        from bll.store import db

        conn = db.connect()
        try:
            notes_out: list[str] = []
            for i, (role, path) in enumerate(zip(roles, paths)):
                job.progress(done=i, total=len(paths), label=path.name, verb=IMPORT_VERB)
                result = importer.import_file(conn, str(path), parse=False)
                if result.ok and result.file_id:
                    staging.drop_if_on_cloud(conn, path, result.file_id)
                    rows, seq = session_files.load(sid)
                    chat_text.remember_row(rows, int(result.file_id), path.name, seq, role=role)
                    session_files.save(sid, rows, seq)
                else:
                    notes_out.append(chat_text.import_said(conn, result, "register", None, ""))
            rows, _seq = session_files.load(sid)
            return {"files": rows, "result": "\n".join(n for n in notes_out if n)}
        finally:
            conn.close()

    out["job_id"] = request.app.state.brain.jobs.submit(user.key, "chat_file", work, heavy=True).id
    return out


class StageCopyBody(BaseModel):
    src: str


@router.post("/chat/stage-copy", dependencies=[Depends(require_feature("chat.files"))])
def stage_copy(body: StageCopyBody, user: WebUser = Depends(current_user)) -> dict:
    """整理页「转出来的文件」拖到明言AI 上（2026-11-01）：那一份是这个人暂存里的产物（`staged-<号>`），另挂一个新号交给对话
    （同电脑版把导出目录里那份文件拖进对话 = 放进一份本机文件）。对话那边登记上云之后删的是这一份，整理页那一份照旧在。
    只认这个人自己的暂存；库里的文件走 `…/library`。"""
    from web.server.routers.preview import BAD_SOURCE, parse_source, source_path

    kind, _value = parse_source(body.src)
    if kind != "staged":
        raise bad_request(BAD_SOURCE)
    path, _ident, name = source_path(user, body.src)
    return {"token": staging.adopt(user, path, name), "name": name}


class PagesBody(BaseModel):
    pages: list[int] = Field(default_factory=list)
    page_total: int = 0


@router.put("/chat/sessions/{sid}/files/{fid}/pages", dependencies=[Depends(require_feature("chat.files"))])
def set_pages(sid: int, fid: int, body: PagesBody, user: WebUser = Depends(current_user)) -> dict:
    """卡片上的选页改了：名单里这一份跟着改，下一句起照新选的读（同电脑版 `_on_card_pages`）。空 = 整份。"""
    from bll.ai import session_files

    _owned(sid)
    files, sends = session_files.load(sid)
    hit = False
    for r in files:
        if int(r.get("file_id") or 0) == int(fid):
            r.pop("pages", None)
            r.pop("page_total", None)
            pages = session_files.clean_pages(body.pages)
            if pages:
                r["pages"] = pages
                r["page_total"] = max(0, int(body.page_total))
            hit = True
    if not hit:
        raise not_found(NO_SUCH_FILE)
    session_files.save(sid, files, sends)
    return {"files": files}


# ---------------------------------------------------------------- 做出来的文件、功能栏、问句

# 「存进文件夹」（2026-12-03，同电脑版 `activity/save_to_folder.py`）：明言AI 做出来的那份文件（试转出来的那一份没有编号、
# 只挂了一个号；转格式登记过的有编号）存进本单 / 已有文件夹 / 新建一单。判据 `bll/formats/to_folder.put_all_into_folder`
# （整理页同一份）；挑单那一扇照整理页（`folder_pick.payload`），这里另开是因为整理那几条接口只给用得了「整理」的岗位。
# **写在 `/chat/files/{token}` 前面**：FastAPI 按先后匹配，写在后面「folders」会被当成一个号。


@router.get("/chat/files/folder_menu")
def product_folder_menu(user: WebUser = Depends(current_user)) -> dict:
    """「存进文件夹」点了弹的几项（存进本单 / 存进已有文件夹 / 新建文件夹，`format_text.products_folder_menu`）与那几句结果。"""
    from bll.widgets import format_text as ft
    from web.server.routers.resources_write import _can_new_folder

    ident = user.ctx.identity
    return {"items": [{"key": k, "label": label} for k, label in ft.products_folder_menu(
                can_save=fx.allowed("format.save_material", ident), can_new=_can_new_folder(ident))],
            "said": {"cancelled": ft.SAVE_CANCELLED, "no_current": f"{ft.NO_CURRENT.rstrip('。')}，没有存进文件夹。"}}


@router.get("/chat/files/folders")
def product_folders(mode: str = Query("existing"), current: int | None = Query(None),
                    user: WebUser = Depends(current_user)) -> dict:
    """挑单那一扇（`mode=existing`）或新建那一扇的几格与客户名册（`mode=new`），同整理页 `GET format/folders`。"""
    from web.server import folder_pick
    from web.server.routers.resources_write import _can_new_folder

    if mode == "new":
        return folder_pick.payload(pack=True, can_new=_can_new_folder(user.ctx.identity), rows=False, new_form=True)
    return folder_pick.payload(current=current, pack=True, can_new=False, new_form=False)


class ProductToFolderBody(BaseModel):
    file_id: int | None = None
    token: str = ""
    name: str = ""
    order_id: int | None = None
    new_order: dict[str, str] | None = None


@router.post("/chat/files/to_folder", dependencies=WRITABLE)
def product_to_folder(body: ProductToFolderBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """存进文件夹（后台）：有编号的当「框里的库里文件」交（没挂单的归过来，在别的文件夹里的不挪）；只挂了号的当「转出来的文件」交
    （登记成 converted、上云、挂到这一单）。交回 `{job_id, said}`，任务做完交回 `{said, ok, order}`。"""
    from bll.formats.to_folder import BoxFile, Made
    from bll.widgets import format_text as ft

    if body.new_order is None and body.order_id is None:
        return {"said": ft.TO_FOLDER_NO_TARGET, "ok": False}
    if body.new_order is not None:
        fx.check("orders.new", user.ctx.identity)     # 岗位用不了「新建订单」：403 照实说（同整理页）
    if body.file_id is not None:
        files, made = [BoxFile(path="", name=body.name or f"#{int(body.file_id)}", file_id=int(body.file_id))], []
    else:
        path = hub_mod.product_path(_uc(request, user), body.token)
        if path is None:
            raise not_found(NO_SUCH_FILE)
        files, made = [], [Made(path=str(path), doc_kind="converted", name=body.name or path.name)]
    order_id = None if body.new_order is not None else int(body.order_id)
    new_order = dict(body.new_order) if body.new_order is not None else None
    state = request.app.state.brain

    def work(job):
        from bll.formats import to_folder as tf
        from bll.store import db

        def progress(done, total, name=""):
            job.progress(done=max(0, int(done or 0)), total=int(total or 0), label=str(name or ""), verb=ft.SAVE_VERB)

        conn = db.connect()
        try:
            got = tf.put_all_into_folder(conn, files, made, order_id=order_id, new_order=new_order, progress=progress)
        finally:
            conn.close()
        if got.ok:
            from web.server.routers.badges import invalidate_stages

            invalidate_stages()
        return {"said": got.said, "ok": bool(got.ok), "order": got.order}

    return {"job_id": state.jobs.submit(user.key, "chat_to_folder", work, heavy=True).id, "said": ft.save_started(1)}


@router.get("/chat/files/{token}")
def product(token: str, request: Request, inline: bool = Query(False), user: WebUser = Depends(current_user)):
    path = hub_mod.product_path(_uc(request, user), token)
    if path is None:
        raise not_found(NO_SUCH_FILE)
    disposition = "inline" if inline else "attachment"
    return FileResponse(str(path), headers={"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(path.name)}"})


@router.get("/chat/side")
def side(user: WebUser = Depends(current_user)) -> dict:
    """功能栏「当前上下文」（同电脑版 `ChatSidePanel._fill_context`）。读不出来照说原因，不当成「没有订单」。"""
    from bll.errtext import said
    from bll.widgets.chat_text import side_context

    try:
        with open_conn() as conn:
            return {"context": side_context(conn), "why": ""}
    except Exception as exc:  # noqa: BLE001
        if not isinstance(exc, OSError) and getattr(exc, "status_code", 0) != 503:
            _LOG.exception("读功能栏出错")
            return {"context": None, "why": "功能栏读不出来。"}
        detail = getattr(exc, "detail", "") or said(exc)
        return {"context": None, "why": f"读不到库：{detail}"}


#: 表格右键「问 AI」：哪一种表、问句里叫它什么（同电脑版 install_row_menu / install_card_menu 的 label）
ASK_LABELS = {"orders": "订单", "files": "文件", "final": "已制合同", "customers": "客户",
              # 权限管理那两张表（2026-11-02，同电脑版 access_activity 的 install_row_menu label）
              "accounts": "账号", "folders": "订单号",
              # 资源页文件夹里那张合同预览（2026-11-05，同电脑版 install_row_menu(kind="doc_preview", label="合同预览")）
              "doc_preview": "合同预览",
              # 外协管理页左边那张订单文件夹表（2026-11-05，同电脑版 outsource_activity 的 install_row_menu(label="订单文件夹")）
              "outsource_folders": "订单文件夹"}

#: 别的表（2026-11-05 网页版对齐）：`kind="table"` + `table=<下面的键>`，问句里叫它什么照电脑版那一张表的 install_row_menu label；
#: 行由浏览器交那一行的标识（order_no / glass_no / drawing_no / title / name / text 这几格，`default_question` 认它们），
#: 认不出就只说几条——同电脑版，一个字不编
ASK_TABLES = {"change_log": "变更", "check_finding": "核对发现", "excel_row": "表格行", "export_log": "导出记录",
              "products": "转出来的文件", "rules": "规则", "pages": "知识页", "memory": "记忆", "normalize": "归一映射",
              "roles": "岗位", "price_item": "约定单价", "price_rule": "另加的费用", "price_fee": "加工费", "quote_doc": "报价文件", "scan_row": "识别行"}
#: 表格行里交上来的哪几格算标识（`default_question` 认的键）；别的格一律不收
_ASK_ROW_KEYS = ("order_no", "glass_no", "drawing_no", "task_no", "rule_id", "title", "name", "text")


class AskBody(BaseModel):
    kind: str = "orders"
    #: 订单、文件：按编号从库里取那几行（同电脑版菜单拿的是表里那几行）
    ids: list[int] = Field(default_factory=list)
    #: 客户（手机端那一份，库里没有）、核对报告、AI收件箱页签：浏览器上那几行的样子
    rows: list[dict] = Field(default_factory=list)
    file_id: int | None = None
    name: str = ""
    #: AI收件箱页签：哪一单（问句里说是哪一单；看不见的那一单 404，同页签）
    order_id: int | None = None
    #: kind="table" 时是哪一张表（`ASK_TABLES` 的键）
    table: str = ""


@router.post("/chat/ask-text")
def ask_text(body: AskBody, user: WebUser = Depends(current_user)) -> dict:
    """「问 AI」那一句（只填进输入框，发不发由人）：表格右键的兜底、核对报告、Excel 页、AI收件箱页签，电脑版同一份拼法。"""
    if body.kind == "check":
        from bll.check import orchestrate

        return {"text": orchestrate.ask_about([r for r in body.rows if isinstance(r, dict)])}
    if body.kind == "inbox":
        from bll.inbox import view

        order = ""
        if body.order_id is not None:
            from web.server.routers.resources import _visible_order

            from bll.store.order_ops import order_said

            with open_conn() as conn:
                order = order_said(_visible_order(conn, int(body.order_id)))
        return {"text": view.ask_about([r for r in body.rows if isinstance(r, dict)], order=order)}
    if body.kind == "excel":
        from bll.excel.page_text import ask_ai_text

        return {"text": ask_ai_text(body.file_id, body.name)}
    if body.kind == "table":
        from bll.widgets.chat_text import default_question

        label = ASK_TABLES.get(body.table)
        if label is None:
            raise bad_request(NO_SUCH_ACTION)
        rows = [{k: str(r.get(k) or "")[:200] for k in _ASK_ROW_KEYS if r.get(k)}
                for r in body.rows[:200] if isinstance(r, dict)]
        return {"text": default_question(label, rows) if rows else ""}
    label = ASK_LABELS.get(body.kind)
    if label is None:
        raise bad_request(NO_SUCH_ACTION)
    from bll.widgets.chat_text import default_question

    if body.kind in ("customers", "accounts"):
        rows = [{"name": str(r.get("name") or "")} for r in body.rows if isinstance(r, dict)]
    elif body.kind == "doc_preview":
        # 同电脑版：那一张表的行不属于哪一份文件、也没有标识列（row_getter 只交 {"index": i}），问句只说几条
        rows = [{} for r in body.rows[:200] if isinstance(r, dict)]
    else:
        rows = _rows_of("orders" if body.kind in ("folders", "outsource_folders") else body.kind, body.ids[:200])
    return {"text": default_question(label, rows) if rows else ""}


def _rows_of(kind: str, ids: list[int]) -> list[dict]:
    """订单 / 文件那几行（看不见的那一行在这里就 404，同资源页）。"""
    if not ids:
        return []
    with open_conn() as conn:
        if kind == "orders":
            from bll.store import customer_overview
            from bll.store.order_filter import LedgerFilter

            got = {int(r["id"]): dict(r) for r in customer_overview.list_orders(
                conn, LedgerFilter(order_ids=tuple(int(i) for i in ids)))}
            return [got[int(i)] for i in ids if int(i) in got]
        from web.server.routers.resources import _file_row

        return [_file_row(conn, int(i)) for i in ids]
