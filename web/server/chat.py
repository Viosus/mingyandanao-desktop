"""网页版的明言AI：一人一份对话服务、一轮一件后台任务（2026-10-27 网页版第 4 期）。

照电脑版 `activity/chat_activity.py` 与 `bll/ai/stream.py`（Qt 线程包装）；对话内核就是 `bll/ai/chat_service.ChatService`，
一个字没改。这里只做电脑版那两层在浏览器上做不了、必须放在服务端的事：

1. **一人一份 `ChatService`**（`ChatHub`，按「公司|账号」）：工具组记忆、冻下来的用户记忆、规则助手查过的草稿都记在服务对象上，
   同一个人的几轮要落在同一份上；闲 `IDLE_S` 秒、手上没有在跑的也没有等确认的就扔掉（重启之后模型再打开一次就是了）。
   停止：服务的 `should_stop` 问的是**这一条线程上正在跑的那件任务**（`_JOB`，ContextVar；任务器提交时复制 context），
   同一个人两个对话各跑各的、停一个不连带另一个。
2. **一轮 = 一件后台任务**（`run_turn` / `resume`）：电脑版九种事件（`chunk / tool_call / tool_result / confirm_required /
   ui_action / file_ready / notice / done / error`）原样转成任务事件 `chat`（`{"k": 种类, …}`——不能直接叫 done / error：
   那是任务器自己的终态，SSE 推到那一条就停了，而依据表的文件卡排在回答的 done 之后）。分片攒 `_FLUSH_S` 秒一并（一个字一条事件太碎）。
3. **确认卡**（铁律 2）：这一轮挂起时把 `TurnState` 留在这个人名下（`UserChat.pending`，按对话编号），卡片原样交给浏览器；
   人点确认 / 取消 → 另起一件任务 `resume(state, approved)`。进程重启就没了：确认窗照实说这一轮已经不在了。
4. **界面动作**（`open_page / open_order / show_check_errors / open_form / focus_dict`，`activity/ui_actions.resolve` 同一份判据）：
   电脑版是壳层跳过去、回一句中文给模型；网页版在服务端解析好页面与参数，发一条 `navigate` 给浏览器去跳，
   **同一件任务里**拿「已转到「X」页。」接着 `resume`——不等浏览器回话（跳页在网页上不会失败；关了页签这一轮也照样说完）。
   解析不出来（没有这一页）照电脑版把原因回给模型。
5. **做出来的文件**（`file_ready`）：带 file_id 的交给导出产物那个接口下载（`/api/exports/files/{id}/content`，上没上云都认）；
   没有 file_id 的（依据表）在这个人名下记一个号，`GET /api/chat/files/{号}` 取——只认数据盘里的文件。
   同一条路上交来的选项（`{"choices": …}`，2026-12-15 `ask_choices`）发成 `choices` 事件，浏览器摆成一排键。
6. **对话按人分**：`bll/ai/chat_owner.py`（主人记在公司库里，2026-12-08 起电脑版、网页版同一份：同一个人两端看得见同一批对话）；别人的对话在这里一律当不在（404）。

说出去的话一律来自 bll（电脑版同一份）或这里几句只说结果与原因的（铁律 12），给模型的那句（「已转到「X」页。」）不在射程里。
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

_LOG = logging.getLogger(__name__)

#: 闲多久扔掉一个人的对话服务（秒）
IDLE_S = 2 * 3600
#: 流式分片攒多久并成一条事件（秒）
_FLUSH_S = 0.06
#: 一个人名下最多记几份做出来的文件的号（老的先丢）
_KEEP_FILES = 60

#: 这一条线程上正在跑的那件任务（`ChatService.should_stop` 问它）
_JOB: ContextVar[Any] = ContextVar("brain_web_chat_job", default=None)

GONE = "这个对话已经不在了。"
BUSY = "上一个问题还在回答，没发出去。"
WAITING = "还有一项写操作没确认，没发出去。"
EMPTY_TEXT = "没有要发的内容。"
STALE_CARD = "这一轮已经不在了，确认卡作废了。"
NAVIGATED = "已转到「{title}」页。"
NOT_BUILT = "网页版还没有「{title}」页，没有转过去。"
OPENED_FOLDER = "已打开{who}的文件夹。"


def _stopped() -> bool:
    job = _JOB.get()
    return job is not None and job.should_stop()


def _price_write_tools() -> tuple:
    """会改价目表的那几个 AI 工具（名单只在 `bll/ai/price_tools.PRICE_WRITE_TOOLS` 一处，电脑版 `ChatActivity` 同一份）。
    取不到按没有：只是报价页那几张表不跟着重读，对话照常。"""
    try:
        from bll.ai.price_tools import PRICE_WRITE_TOOLS

        return tuple(PRICE_WRITE_TOOLS)
    except Exception:  # noqa: BLE001
        return ()


@dataclass
class UserChat:
    service: Any
    #: 对话编号 → 等确认的那一轮
    pending: dict = field(default_factory=dict)
    #: 对话编号 → 等确认的那张卡（重新打开这个对话时照摆）
    cards: dict = field(default_factory=dict)
    #: 对话编号 → 正在跑的任务号
    running: dict = field(default_factory=dict)
    #: 号 → 做出来的文件（没有 file_id 的那几份）
    files: dict = field(default_factory=dict)
    last_used: float = field(default_factory=time.time)
    #: 可重入：判「这个对话是不是在跑」时（`running_job`）会顺手清掉已经跑完的那一条，调它的地方往往已经拿着这把锁
    lock: threading.RLock = field(default_factory=threading.RLock)

    def touch(self) -> None:
        self.last_used = time.time()

    def busy(self) -> bool:
        return bool(self.running or self.pending)


class ChatHub:
    """这一家厂（这个进程）所有人的对话服务。"""

    def __init__(self, idle_s: float = IDLE_S) -> None:
        self._users: dict[str, UserChat] = {}
        self._lock = threading.Lock()
        self._idle = float(idle_s)

    def get(self, user_key: str) -> UserChat:
        with self._lock:
            self._purge()
            uc = self._users.get(user_key)
            if uc is None:
                uc = UserChat(service=_new_service())
                self._users[user_key] = uc
        uc.touch()
        return uc

    def _purge(self) -> None:
        cutoff = time.time() - self._idle
        for key in [k for k, u in self._users.items() if u.last_used < cutoff and not u.busy()]:
            del self._users[key]


def _new_service():
    from bll.ai.chat_service import ChatService
    from bll.ai.tool_names import TOOL_NAME_ZH

    return ChatService(should_stop=_stopped, tool_names=TOOL_NAME_ZH)


# ---------------------------------------------------------------- 事件转发


def tool_json(name: str, arguments: str = "", result: str = "", *, cancelled: bool = False,
              wrote: bool = False, brief=None, title: str = "") -> dict:
    """工具条交给浏览器的样子（结果照电脑版截长）。`wrote`：没弹确认卡、直接做了的写操作（2026-11-05
    只新增的直接做），浏览器把结果那一句摆在名字下面（同电脑版 `ToolStrip(wrote=True)`）。

    `title` / `brief`（2026-12-06 用户点名要的自然语言说明）：名字下面「要做的事」那一句与展开里逐项「中文名：值」的
    几行。对话服务交来的（写操作）照用；没有的（只读工具、老记录）按参数现算通用渲染、句子空着
    （`chat_text.brief_for_display`，与电脑版工具条同一份）。原始参数收在「展开原始参数」后面：只读的照旧截长，
    写操作的不截（铁律 2）。"""
    from bll.ai.tool_names import tool_name_zh
    from bll.widgets.chat_text import TOOL_ARG_LIMIT, TOOL_RESULT_LIMIT, brief_for_display, clip, raw_args_text

    shown = brief_for_display(brief, name, arguments)
    return {"name": name, "zh": tool_name_zh(name), "title": str(title or shown.get("title") or ""),
            "brief": shown,
            "arguments": raw_args_text(arguments, 0 if (wrote or brief) else TOOL_ARG_LIMIT),
            "result": clip((result or "").strip(), TOOL_RESULT_LIMIT), "cancelled": bool(cancelled),
            "wrote": bool(wrote)}


def parts_json(text: str) -> list[dict]:
    from bll.widgets.chat_text import link_parts

    return [{"t": kind, "v": value} for kind, value in link_parts(text)]


def card_json(payload: dict) -> dict:
    """确认卡：标题是「确认{title}？」那一问，下面是程序拼的那一句与逐项「中文名：值」的几行（`brief`，2026-12-06
    用户点名要的自然语言说明），参数原值一字不差、收在「展开原始参数」后面（铁律 2）。

    对话服务没交 `brief` 的（老的挂起卡）按参数现算通用渲染（`chat_text.brief_for_display`）。`facts` 留给还没刷新的
    老页面：那一句与逐项行的纯文字（留一个版本）。"""
    from bll.ai.tool_names import tool_name_zh
    from bll.widgets.chat_text import brief_for_display, brief_text

    def one(it: dict) -> dict:
        name = str(it.get("name") or "")
        arguments = str(it.get("arguments") or "")
        brief = brief_for_display(it.get("brief"), name, arguments)
        return {"name": name, "zh": tool_name_zh(name), "title": str(it.get("title") or brief.get("title") or ""),
                "brief": brief, "facts": brief_text(brief), "arguments": arguments}

    # 模型一次交来几项要确认的写操作时合成一张卡（2026-11-05，`items`），每一项各有自己的那一句与参数原值
    items = [{"call_id": str(it.get("call_id") or ""), **one(it)}
             for it in (payload.get("items") or []) if isinstance(it, dict)]
    return {**one(payload), "items": items}


class Relay:
    """把 `ChatService` 的 on_event 转成任务事件 `chat`；顺手记下这一轮的终局与挂起。"""

    def __init__(self, job, uc: UserChat, session_id: int, built=None) -> None:
        self.job = job
        #: 浏览器上做好了的页（发这一句时交来的）；None = 不查
        self.built = set(built) if built is not None else None
        self.uc = uc
        self.session_id = int(session_id)
        self.final: Optional[str] = None
        self.error: str = ""
        self.card: Optional[dict] = None
        self.nav_result: str = ""
        self.wrote = False
        self.todos_changed = False
        self.prices_changed = False
        self.sessions_changed = False
        self.tools: list[str] = []
        self._buf: list[str] = []
        self._last = 0.0

    def _emit(self, data: dict) -> None:
        self.job.emit("chat", data)

    def flush(self) -> None:
        if self._buf:
            text = "".join(self._buf)
            self._buf.clear()
            self._emit({"k": "chunk", "text": text})
        self._last = time.monotonic()

    def __call__(self, kind: str, payload: Any = None) -> None:
        try:
            self._handle(kind, payload)
        except Exception:  # noqa: BLE001 - 转发出错不许把这一轮弄断，原因进日志
            _LOG.exception("明言AI 事件 %s 没转出去", kind)

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "chunk":
            self._buf.append(str(payload or ""))
            if time.monotonic() - self._last >= _FLUSH_S:
                self.flush()
            return
        self.flush()
        if kind == "tool_call":
            name = str(payload.get("name") or "")
            self.tools.append(name)
            self._emit({"k": "tool_call", **tool_json(name, str(payload.get("arguments") or ""),
                                                       wrote=payload.get("readonly") is False,
                                                       brief=payload.get("brief"),
                                                       title=str(payload.get("title") or ""))})
        elif kind == "tool_result":
            name = str(payload.get("name") or "")
            cancelled = bool(payload.get("cancelled"))
            if not cancelled:
                self._note_effect(name)
            self._emit({"k": "tool_result", **tool_json(name, result=str(payload.get("result") or ""),
                                                         cancelled=cancelled)})
        elif kind == "confirm_required":
            state = payload.get("state")
            card = card_json(payload)
            self.card = card
            if state is not None:
                with self.uc.lock:
                    self.uc.pending[self.session_id] = state
                    self.uc.cards[self.session_id] = card
            self._emit({"k": "confirm", "card": card})
        elif kind == "ui_action":
            self._navigate(payload)
        elif kind == "file_ready" and isinstance(payload, dict) and isinstance(payload.get("choices"), dict):
            # 明言AI 问话时带的几颗选项（2026-12-15 `ask_choices`）：浏览器摆成一排键，点一颗当他的下一句发
            got = payload["choices"]
            self._emit({"k": "choices", "question": str(got.get("question") or ""),
                        "options": [str(x) for x in got.get("options") or [] if str(x or "").strip()]})
        elif kind == "file_ready":
            self._emit({"k": "file", **self._file(payload)})
        elif kind == "notice":
            self._emit({"k": "notice", "text": str(payload or "")})
        elif kind == "done":
            final = str(payload or "")
            self.final = final
            self._emit({"k": "done", "text": final, "parts": parts_json(final)})
        elif kind == "error":
            self.error = str(payload or "")
            self._emit({"k": "error", "text": self.error})

    def _note_effect(self, name: str) -> None:
        from bll.ai.tools import TOOLS

        spec = TOOLS.get(name)
        if spec is not None and not spec.readonly:
            self.wrote = True
        if name in ("todo_add", "todo_update", "todo_delete"):
            self.todos_changed = True
        if name in _price_write_tools():
            # 改了价目表（2026-12-06「价目表维护」）：报价页开着「价目表」那一段时那几张表跟着重读
            self.prices_changed = True
        if name == "chat_session_delete":
            self.sessions_changed = True

    def _navigate(self, payload: dict) -> None:
        from activity.ui_actions import PAGE_TITLES, resolve

        if str(payload.get("action") or "") == "erp_push":
            # 录进 ERP（2026-11-18）只有电脑版：员工自己的 ERP 口令只存在本人电脑上
            self.nav_result = "网页版还没有「录进 ERP」，要在电脑版上录"
            return
        page, params, problem = resolve(str(payload.get("action") or ""), payload.get("arguments") or {})
        if problem:
            self.nav_result = problem
            return
        title = PAGE_TITLES.get(page, page)
        if self.built is not None and page not in self.built:
            self.nav_result = NOT_BUILT.format(title=title)
            return
        said = NAVIGATED.format(title=title)
        if page == "orders":
            params, said = locate_order(params)
        self._emit({"k": "navigate", "page": page, "params": {k: v for k, v in params.items()}})
        self.nav_result = said

    def _file(self, item: dict) -> dict:
        from web.server.routers.exports import preview_of

        name = str(item.get("name") or "").strip() or Path(str(item.get("path") or "")).name
        fid = item.get("file_id")
        out = {"name": name, "note": str(item.get("note") or ""), "preview": preview_of(name),
               "file_id": int(fid) if isinstance(fid, int) and not isinstance(fid, bool) else None, "token": ""}
        if out["file_id"] is None and item.get("path"):
            token = secrets.token_hex(12)
            with self.uc.lock:
                self.uc.files[token] = str(item["path"])
                while len(self.uc.files) > _KEEP_FILES:
                    self.uc.files.pop(next(iter(self.uc.files)))
            out["token"] = token
        return out


def locate_order(params: dict) -> tuple[dict, str]:
    """明言AI 点名一单（`open_order`）：交给资源页的参数与回给模型的那一句。

    电脑版是资源页自己按关键词在台账里找（`OrdersActivity.apply_params`：任务单命中优先，进它挂的那一单；
    否则订单表里含这几个字的第一单）；网页版在这里找好、交给浏览器一个 order_id。看不见的单（只看已确认的账号）当看不见说。"""
    from bll.errtext import said as said_of
    from bll.store import customer_overview, db
    from bll.store.order_filter import LedgerFilter, locate_task_sheet
    from bll.store.order_ops import order_said

    keyword = str(params.get("keyword") or "").strip()
    raw = params.get("order_id")
    try:
        conn = db.connect()
    except OSError as exc:
        return {}, f"没能定位：打不开数据库——{said_of(exc)}"
    try:
        if raw is not None:
            oid = int(raw)
            rows = customer_overview.list_orders(conn, LedgerFilter(order_ids=(oid,)))
            if rows:
                return {"order_id": oid}, OPENED_FOLDER.format(who=order_said(rows[0]))
            there = conn.execute("SELECT 1 FROM orders WHERE id = ?", (oid,)).fetchone()
            return {}, "那一单不在你能看的范围里。" if there else f"没有编号 {oid} 这一单。"
        hits, first = locate_task_sheet(conn, keyword)
        if hits and first is not None and first.get("order_id") is not None:
            oid = int(first["order_id"])
            rows = customer_overview.list_orders(conn, LedgerFilter(order_ids=(oid,)))
            head = (f"含「{keyword}」的生产任务单有 1 张，" if hits == 1
                    else f"含「{keyword}」的生产任务单有 {hits} 张，按第一张定位，")
            if rows:
                return {"order_id": oid}, head + OPENED_FOLDER.format(who=order_said(rows[0]))
        elif hits:
            return {}, ("含「{k}」的生产任务单有 1 张，这张任务单还没归到任何一单。" if hits == 1
                        else "含「{k}」的生产任务单有 {n} 张，第一张还没归到任何一单。").format(k=keyword, n=hits)
        keys = ("order_no", "customer", "project_name", "salesman", "order_date", "delivery_date")
        found = [r for r in customer_overview.list_orders(conn, LedgerFilter())
                 if keyword and keyword in " ".join(str(r.get(k) or "") for k in keys)]
        if not found:
            return {}, f"订单台账里没找到含「{keyword}」的单据。"
        head = f"含「{keyword}」的订单有 {len(found)} 个，打开了第一个，" if len(found) > 1 else ""
        return {"order_id": int(found[0]["id"])}, head + OPENED_FOLDER.format(who=order_said(found[0]))
    except OSError as exc:
        return {}, f"没能定位：打不开数据库——{said_of(exc)}"
    finally:
        conn.close()


def settle(uc: UserChat, relay: Relay, state) -> dict:
    """一轮跑到头或挂起之后：界面动作就地接着跑；等确认的留在这个人名下；交回这一件任务的结果。"""
    while state is not None and getattr(state, "awaiting_kind", "") == "ui_action":
        result = relay.nav_result
        relay.nav_result = ""
        state = uc.service.resume(state, True, relay, result=result)
    relay.flush()
    if relay.wrote:
        from web.server.routers.badges import invalidate_stages

        invalidate_stages()
    effects = {"todos": relay.todos_changed, "sessions": relay.sessions_changed, "wrote": relay.wrote,
               "prices": relay.prices_changed}
    if state is not None:
        with uc.lock:
            uc.pending[relay.session_id] = state
            if relay.card is not None:
                uc.cards[relay.session_id] = relay.card
        return {"state": "confirm", "card": uc.cards.get(relay.session_id), **effects}
    with uc.lock:
        uc.pending.pop(relay.session_id, None)
        uc.cards.pop(relay.session_id, None)
    if relay.error and relay.final is None:
        return {"state": "error", "error": relay.error, **effects}
    return {"state": "done", **effects}


def turn_job(uc: UserChat, session_id: int, text: str, context_files: list, built=None):
    """一轮问答的任务函数。`built`：浏览器上做好了的页（明言AI 要跳的页网页版没有时照实回给模型）。"""

    def work(job):
        token = _JOB.set(job)
        relay = Relay(job, uc, session_id, built)
        try:
            state = uc.service.run_turn(int(session_id), text, relay, context_files=context_files)
            return settle(uc, relay, state)
        finally:
            _JOB.reset(token)
            with uc.lock:
                if uc.running.get(int(session_id)) == job.id:
                    uc.running.pop(int(session_id), None)
            uc.touch()

    return work


def resume_job(uc: UserChat, session_id: int, state, approved: bool, built=None, skip=()):
    """确认卡点了之后那一件任务。`skip`：几项合成一张卡时人勾掉的那几项（工具调用编号）。"""

    def work(job):
        token = _JOB.set(job)
        relay = Relay(job, uc, session_id, built)
        try:
            out = uc.service.resume(state, bool(approved), relay, skip=tuple(skip or ()))
            return settle(uc, relay, out)
        finally:
            _JOB.reset(token)
            with uc.lock:
                if uc.running.get(int(session_id)) == job.id:
                    uc.running.pop(int(session_id), None)
            uc.touch()

    return work


# ---------------------------------------------------------------- 记录


def turn_json(turn: dict) -> dict:
    """一条记录交给浏览器的样子：谁说的、正文（助手的切好网址）、按 tool_calls_json 重建的工具条（坏了是 null）。

    存档里带着「要做的事」那一句的（写操作，2026-12-06）：工具条上摆那一句与结果（同电脑版重开对话）。"""
    from bll.widgets.chat_text import tool_trace

    role = str(turn.get("role") or "")
    text = str(turn.get("content") or "")
    trace = tool_trace(turn)
    out: dict = {"role": role, "text": text,
                 "tools": None if trace is None else [
                     tool_json(t["name"], t["arguments"], t["result"], brief=t.get("brief"), wrote=bool(t.get("brief")))
                     for t in trace]}
    if role == "assistant":
        out["parts"] = parts_json(text)
    return out


def running_job(state, uc: UserChat, session_id: int, user_key: str) -> str:
    """这个对话正在跑的任务号；任务已经不在（进程里清掉了、跑完了）的不算。"""
    from web.server.jobs import TERMINAL

    jid = uc.running.get(int(session_id))
    if not jid:
        return ""
    job = state.jobs.get(jid, user_key)
    if job is None or job.state in TERMINAL:
        with uc.lock:
            if uc.running.get(int(session_id)) == jid:
                uc.running.pop(int(session_id), None)
        return ""
    return jid


def product_path(uc: UserChat, token: str) -> Optional[Path]:
    """号 → 做出来的那份文件（只认数据盘里还在的）。"""
    raw = uc.files.get(str(token or ""))
    if not raw:
        return None
    from bll.config import data_root

    try:
        path = Path(raw).resolve()
        root = data_root().resolve()
    except OSError:
        return None
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path
