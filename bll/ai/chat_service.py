"""对话编排服务：消息组装 → 模型（流式/工具循环）→ 读写分级执行 → 会话留痕。

确认闸门（铁律 2）的实现位置：
- 模型发起的工具调用先进 `_process_queue`；readonly 工具当场执行；
- 写操作工具**不执行**，把 (工具名, 参数原值) 通过 on_event("confirm_required", …) 抛给
  UI 弹确认卡片，本轮暂停（返回 TurnState）；
- 用户点确认 → resume(state, approved=True) 才真正执行；点取消 → 给模型回一条
  「用户取消了该操作」的工具结果，模型继续把话说完。
事件回调 on_event(kind, payload)：
  chunk(str) / tool_call(dict) / tool_result(dict) / confirm_required(dict) /
  done(str 最终回复) / error(str 中文人话)。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll.ai.llm_client import ChatResult, LlmError, ToolCall, chat, snapshot_messages
from bll.ai.sanitize import sanitize_reply
from bll.ai.tools import TOOLS, tool_schemas
from bll.store import db

_ROOT = Path(__file__).resolve().parents[2]
_PROMPT_PATH = _ROOT / "config" / "prompt_chat.md"

# 每轮工具循环的安全上限（防模型兜圈；到限后强制收口）
_MAX_TOOL_ROUNDS = 8
# 带入上下文的历史轮数上限
_HISTORY_TURNS = 30


@dataclass
class TurnState:
    """一轮对话的可暂停状态（等确认时挂起在这里）。"""

    session_id: int
    messages: list[dict]
    queue: list[ToolCall] = field(default_factory=list)
    tool_trace: list[dict] = field(default_factory=list)
    rounds: int = 0
    db_path: str | None = None
    awaiting: bool = False
    #: 在等什么：
    #: - ""          没在等
    #: - "confirm"   等用户点确认卡片（写操作）
    #: - "ui_action" 等 UI 在主线程里执行完界面动作并回灌中文结果
    awaiting_kind: str = ""


def _system_prompt() -> str:
    if _PROMPT_PATH.is_file():
        return _PROMPT_PATH.read_text(encoding="utf-8")
    return "你是明之言ERPF系统的 AI 助手。数字只能来自工具返回或用户原话，查不到如实说。"


class ChatService:
    """无 UI 依赖的对话内核（bll 层；Qt 线程包装见 bll/ai/stream.py）。"""

    def __init__(self, db_path: str | None = None, cfg: dict | None = None,
                 should_stop=None) -> None:
        self._db_path = db_path
        self._cfg = cfg  # None = 每次调用现读 config/llm.yaml
        # 可选的中断查询函数（UI 的「停止」按钮接这里）：返回 True 即尽快收笔。
        # 只在分片之间与工具轮之间检查——不硬杀 HTTP 连接，避免留下半截状态。
        self._should_stop = should_stop

    def _stopped(self) -> bool:
        return bool(self._should_stop and self._should_stop())

    def _connect(self) -> sqlite3.Connection:
        return db.connect(self._db_path)

    # ---- 会话管理 ----

    def create_session(self, title: str = "") -> int:
        conn = self._connect()
        try:
            cur = conn.execute("INSERT INTO chat_sessions(title) VALUES(?)", (title or "新会话",))
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def rename_session(self, session_id: int, title: str) -> None:
        conn = self._connect()
        try:
            conn.execute("UPDATE chat_sessions SET title = ? WHERE id = ?",
                         (title.strip()[:40] or "新会话", session_id))
            conn.commit()
        finally:
            conn.close()

    def delete_session(self, session_id: int) -> str:
        """删一个会话，连它的全部对话轮次一起（用户反馈第 2 条）。返回中文人话。

        **必须同事务删两张表**：`chat_turns.session_id` 上既没有外键也没有
        ON DELETE CASCADE（见 `bll/store/db.py`，全库都是靠列名约定连的），
        只删 `chat_sessions` 会留下一堆永远读不到的孤儿轮次，越攒越多。
        """
        conn = self._connect()
        try:
            row = conn.execute("SELECT title FROM chat_sessions WHERE id = ?",
                               (session_id,)).fetchone()
            if row is None:
                return "这个会话已经不在了。"
            n = conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?",
                             (session_id,)).fetchone()[0]
            with conn:                      # 一个事务，中途出错整体回滚
                conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            title = str(row["title"] or "新会话")
            return f"已删除会话「{title}」，连同 {n} 条对话记录。"
        finally:
            conn.close()

    def list_sessions(self) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, title, updated_at FROM chat_sessions ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def load_history(self, session_id: int) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT role, content, tool_calls_json FROM chat_turns"
                " WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ---- 一轮对话 ----

    def run_turn(self, session_id: int, user_text: str, on_event) -> TurnState | None:
        """执行一轮。需要确认时返回挂起的 TurnState（UI 拿它调 resume）；否则返回 None。"""
        history = self.load_history(session_id)[-_HISTORY_TURNS:]
        messages: list[dict] = [{"role": "system", "content": _system_prompt()}]
        for turn in history:
            messages.append({"role": turn["role"], "content": turn["content"]})
        messages.append({"role": "user", "content": user_text})

        self._save_turn(session_id, "user", user_text)
        state = TurnState(session_id=session_id, messages=messages, db_path=self._db_path)
        return self._loop(state, on_event)

    def resume(self, state: TurnState, approved: bool = True, on_event=None, *,
               result: str | None = None) -> TurnState | None:
        """挂起状态的回程。两种挂起共用这一个入口：

        - **确认卡片**（awaiting_kind="confirm"）：`approved=True` 执行队首写操作，
          否则替模型收到「用户取消」。
        - **界面动作**（awaiting_kind="ui_action"）：`result` 传 UI 在主线程里执行
          后返回的**中文人话**（如「已打开核对页并定位到 8 条错误」），当作工具
          结果回灌给模型——模型据此才知道自己干成了什么。

        位置参数顺序保持 `(state, approved, on_event)` 不动：`svc.resume(state, True, ev)`
        这种既有调用一字不用改。
        """
        if not state.awaiting or not state.queue:
            return None
        call = state.queue[0]

        if state.awaiting_kind == "ui_action":
            said = (result or "").strip() or "界面动作已执行，但没拿到结果说明。"
            state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                     "result": said})
            on_event("tool_result", {"name": call.name, "result": said})
            tool_result = said
        elif approved:
            spec = TOOLS.get(call.name)
            if spec is not None and spec.surface == "ui":
                # 会改数据的界面动作：确认过了，现在才抛给 UI 去执行
                state.awaiting = True
                return self._suspend_for_ui(state, call, spec, on_event)
            tool_result = self._exec_tool(call, on_event)
        else:
            tool_result = "用户取消了该操作，未执行。"
            state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                     "result": tool_result, "cancelled": True})
            on_event("tool_result", {"name": call.name, "result": tool_result,
                                     "cancelled": True})

        state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                               "content": tool_result})
        state.queue.pop(0)
        state.awaiting = False
        state.awaiting_kind = ""
        return self._loop(state, on_event)

    def _suspend_for_ui(self, state: TurnState, call: ToolCall, spec,
                        on_event) -> TurnState:
        """确认通过后，把界面动作抛出去并继续挂起等结果。"""
        self._emit_ui_action(state, call, spec, on_event)
        return state

    # ---- 内部循环 ----

    def _loop(self, state: TurnState, on_event) -> TurnState | None:
        while True:
            if not self._process_queue(state, on_event):
                state.awaiting = True
                return state  # 等确认
            if state.rounds >= _MAX_TOOL_ROUNDS:
                final = "工具调用次数达到本轮上限，先说到这里——请把需求拆小一点再问我。"
                on_event("done", final)
                self._finish(state, final)
                return None
            if self._stopped():
                final = "（已按你的要求停止）"
                on_event("done", final)
                self._finish(state, final)
                return None
            state.rounds += 1
            partial: list[str] = []

            def _emit(piece: str) -> None:
                partial.append(piece)
                on_event("chunk", piece)

            try:
                result: ChatResult = chat(
                    state.messages,
                    cfg=self._cfg,
                    tools=tool_schemas(),
                    stream_cb=_emit,
                    should_stop=self._should_stop,
                )
            except LlmError as e:
                on_event("error", str(e))
                self._finish(state, f"（模型调用失败：{e}）")
                return None
            if self._stopped():
                # 停在半路：把已经吐出来的话留档，标明是中断的，不装作说完了
                text = sanitize_reply("".join(partial))
                final = (text + "\n（已停止）") if text else "（已按你的要求停止）"
                on_event("done", final)
                self._finish(state, final)
                return None
            if result.tool_calls:
                state.messages.append({
                    "role": "assistant",
                    "content": result.content or "",
                    "tool_calls": [
                        {"id": c.call_id, "type": "function",
                         "function": {"name": c.name, "arguments": c.arguments}}
                        for c in result.tool_calls
                    ],
                })
                state.queue.extend(result.tool_calls)
                continue
            # 净化一次再交付：提示词管不住的 emoji/Markdown 由代码兜住
            # （UI 纯文字铁律；只去格式记号，不改文字与数字）
            final = sanitize_reply(result.content) or "（模型没有返回内容）"
            on_event("done", final)
            self._finish(state, final)
            return None

    def _process_queue(self, state: TurnState, on_event) -> bool:
        """执行队列里的工具调用。需要挂起时返回 False。

        二维分级（surface × readonly）——**这张表是闸门，别简化**：

        | surface | readonly | 行为 |
        |---|---|---|
        | data | True  | 当场执行 |
        | data | False | 弹确认卡片，用户点确认才执行（铁律 2） |
        | ui   | True  | 纯导航（切页/定位/聚焦）→ 直接抛 ui_action，不弹卡 |
        | ui   | False | 改数据或产文件的界面动作 → **仍先弹确认卡片** |

        最后一行是关键：没有它，AI 只要把写操作包装成「界面动作」就能绕过确认
        闸门，铁律 2 就漏了。
        """
        while state.queue:
            call = state.queue[0]
            spec = TOOLS.get(call.name)
            if spec is None:
                result = f"没有叫「{call.name}」的工具"
                state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                         "result": result})
            elif spec.surface == "ui":
                if not spec.readonly:
                    # 会改数据的界面动作：先过确认闸门，确认后才走 ui_action
                    state.awaiting_kind = "confirm"
                    on_event("confirm_required", {
                        "name": call.name,
                        "description": spec.description,
                        "arguments": _pretty_args(call.arguments),
                        # state 随事件一起送出，见 _emit_ui_action 的口径说明
                        "state": state,
                    })
                    return False
                self._emit_ui_action(state, call, spec, on_event)
                return False
            elif spec.readonly:
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": True})
                result = self._exec_tool(call, on_event)
            else:
                state.awaiting_kind = "confirm"
                on_event("confirm_required", {
                    "name": call.name,
                    "description": spec.description,
                    "arguments": _pretty_args(call.arguments),
                    "state": state,
                })
                return False
            state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                                   "content": result})
            state.queue.pop(0)
        return True

    def _emit_ui_action(self, state: TurnState, call: ToolCall, spec, on_event) -> None:
        """把界面动作抛给 UI（主线程执行），本轮挂起等结果回灌。

        **payload 里必须带上 `state`**（2026-08-29 修的 bug）：这个事件是在工作线程
        **还在跑**的时候发出的，比 QThread 的 `finished` 先到主线程。UI 侧原先靠
        `finished` 才拿得到 TurnState，于是回灌那一步撞上空值守卫**静默返回**——
        表现是「页面跳过去了，然后 AI 再也不说话」。
        state 挂在 payload 上，UI 就不必对信号顺序做任何假设。
        confirm_required 同理（它有同一个坑，只是要用户手快才踩得到）。
        """
        state.awaiting_kind = "ui_action"
        on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                               "readonly": spec.readonly})
        on_event("ui_action", {
            "action": spec.ui_action,
            "name": call.name,
            "arguments": _parse_args(call.arguments),
            "state": state,
        })

    def _exec_tool(self, call: ToolCall, on_event) -> str:
        try:
            args = json.loads(call.arguments) if call.arguments.strip() else {}
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            return "工具参数不是合法 JSON，请重试并给出正确的参数"
        spec = TOOLS[call.name]
        conn = self._connect()
        try:
            result = spec.handler(conn, args)
        except Exception as e:  # noqa: BLE001 - 工具内部错误给模型可读文案，细节进日志
            import sys
            print(f"[tool] {call.name} 执行异常: {e!r}", file=sys.stderr, flush=True)
            result = f"工具执行出错（{call.name}），请换个方式或稍后再试"
        finally:
            conn.close()
        return result

    def _finish(self, state: TurnState, final: str) -> None:
        trace = state.tool_trace or _trace_from_messages(state.messages)
        self._save_turn(state.session_id, "assistant", final, trace)

    def _save_turn(self, session_id: int, role: str, content: str,
                   tool_trace: list[dict] | None = None) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO chat_turns(session_id, role, content, tool_calls_json)"
                " VALUES(?,?,?,?)",
                (session_id, role, content,
                 json.dumps(tool_trace or [], ensure_ascii=False)),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = datetime('now', 'localtime')"
                " WHERE id = ?", (session_id,))
            conn.commit()
        finally:
            conn.close()


def _parse_args(arguments: str) -> dict:
    """工具参数 → dict（解析不出就给空 dict，绝不猜内容）。"""
    try:
        obj = json.loads(arguments) if arguments.strip() else {}
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def _pretty_args(arguments: str) -> str:
    """工具参数 → 确认卡片上的原值回显（解析失败原样给，不遮不改）。"""
    try:
        obj = json.loads(arguments)
        return json.dumps(obj, ensure_ascii=False, indent=1)
    except ValueError:
        return arguments


def _trace_from_messages(messages: list[dict]) -> list[dict]:
    """从消息序列提取本轮工具调用留痕（assistant.tool_calls + tool 结果配对）。"""
    results: dict[str, str] = {}
    for m in messages:
        if m.get("role") == "tool":
            results[str(m.get("tool_call_id"))] = str(m.get("content") or "")
    trace: list[dict] = []
    for m in snapshot_messages(messages):
        if m.get("role") != "assistant":
            continue
        for c in m.get("tool_calls") or []:
            fn = c.get("function") or {}
            trace.append({
                "name": fn.get("name"), "arguments": fn.get("arguments"),
                "result": results.get(str(c.get("id")), ""),
            })
    return trace
