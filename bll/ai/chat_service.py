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

    def resume(self, state: TurnState, approved: bool, on_event) -> TurnState | None:
        """确认卡片的回程：approved=执行队首写操作；否则替模型收到「用户取消」。"""
        if not state.awaiting or not state.queue:
            return None
        call = state.queue[0]
        if approved:
            result = self._exec_tool(call, on_event)
        else:
            result = "用户取消了该操作，未执行。"
            state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                     "result": result, "cancelled": True})
            on_event("tool_result", {"name": call.name, "result": result, "cancelled": True})
        state.messages.append({"role": "tool", "tool_call_id": call.call_id, "content": result})
        state.queue.pop(0)
        state.awaiting = False
        return self._loop(state, on_event)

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
        """执行队列里的工具调用。遇到写操作 → 抛确认事件并返回 False（挂起）。"""
        while state.queue:
            call = state.queue[0]
            spec = TOOLS.get(call.name)
            if spec is None:
                result = f"没有叫「{call.name}」的工具"
                state.tool_trace.append({"name": call.name, "arguments": call.arguments,
                                         "result": result})
            elif spec.readonly:
                on_event("tool_call", {"name": call.name, "arguments": call.arguments,
                                       "readonly": True})
                result = self._exec_tool(call, on_event)
            else:
                on_event("confirm_required", {
                    "name": call.name,
                    "description": spec.description,
                    "arguments": _pretty_args(call.arguments),
                })
                return False
            state.messages.append({"role": "tool", "tool_call_id": call.call_id,
                                   "content": result})
            state.queue.pop(0)
        return True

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
