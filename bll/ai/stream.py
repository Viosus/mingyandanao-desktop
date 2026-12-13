"""对话工作线程：ChatService 跑在 QThread，事件经信号发回主线程（界面不僵）。

信号种类：chunk / tool_call / tool_result / confirm_required / ui_action /
file_ready（工具产出的文件）/ notice（流内旁白）/ done / error。

一轮 = 一个 ChatTurnWorker。写操作确认流程：
  worker 发 confirm_required 信号并结束（服务返回挂起的 TurnState，存在 worker.state）；
  UI 弹确认卡片 → 用户点确认/取消 → 用 ChatResumeWorker(state, approved) 继续。
本线程不碰任何 Qt 控件（AnnotationApp worker 范式）。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from bll.ai.chat_service import ChatService, TurnState
from bll.store.dbapi import DbUnavailable


class _BaseChatWorker(QThread):
    chunk = Signal(str)
    tool_call = Signal(dict)
    tool_result = Signal(dict)
    confirm_required = Signal(dict)
    #: 界面动作请求：{action, name, arguments}。Qt 跨线程信号自动排队，
    #: 到主线程才执行——工作线程绝不许碰控件。
    ui_action = Signal(dict)
    #: 工具产出了一份文件：{file_id, name, path, note}。对话页据此摆一张能点开的卡片
    #: （2026-09-20 用户「可以在会话中给到用户加工好的文件」）。**不带 state**，
    #: 也不影响本轮流程——卡片摆不出来不该把一次成功的转换说成失败。
    file_ready = Signal(dict)
    #: 流内旁白（如「提示词文件丢了，本轮用的是内置兜底」）。不是终局事件，
    #: 不动 busy 状态；payload 是纯文字，**不带 state**。
    notice = Signal(str)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, service: ChatService, parent=None) -> None:
        super().__init__(parent)
        # 把线程的中断标志接给服务：UI 点「停止」→ requestInterruption() →
        # 服务在分片/工具轮之间看到即收笔（不硬杀连接，避免半截状态）。
        service._should_stop = self.isInterruptionRequested  # noqa: SLF001
        self._service = service
        self.state: TurnState | None = None

    def _on_event(self, kind: str, payload) -> None:
        # 挂起类事件带着 TurnState 过来：**先把它挂到 worker 上再 emit**。
        # 这两个事件是在 run() 还没返回时发出的，比 QThread 的 finished 早到主线程；
        # UI 侧原先只能从 finished 拿 state，于是回灌那一步撞空值静默返回
        # ——表现就是「页面跳了，AI 再也不说话」（2026-08-29 修）。
        # Qt 队列信号的投递带内存屏障，emit 之前的写对接收方可见，这样是安全的。
        if kind in ("ui_action", "confirm_required") and isinstance(payload, dict):
            state = payload.pop("state", None)
            if state is not None:
                self.state = state

        if kind == "chunk":
            self.chunk.emit(str(payload))
        elif kind == "tool_call":
            self.tool_call.emit(dict(payload))
        elif kind == "tool_result":
            self.tool_result.emit(dict(payload))
        elif kind == "confirm_required":
            self.confirm_required.emit(dict(payload))
        elif kind == "ui_action":
            self.ui_action.emit(dict(payload))
        elif kind == "file_ready":
            self.file_ready.emit(dict(payload))
        elif kind == "notice":
            self.notice.emit(str(payload))
        elif kind == "done":
            self.done.emit(str(payload))
        elif kind == "error":
            self.error.emit(str(payload))


class ChatTurnWorker(_BaseChatWorker):
    """发起一轮对话。"""

    def __init__(self, service: ChatService, session_id: int, user_text: str, parent=None, *,
                 context_files: list | None = None, env: dict | None = None) -> None:
        super().__init__(service, parent)
        self._session_id = session_id
        self._user_text = user_text
        #: 这个会话里用户刚放进对话的文件（新的在前），对话页给的；工具不传编号时默认用它们
        self._context_files = list(context_files or [])
        #: 壳层拼的环境快照（`bll/agent/env`，2026-11-08）：人在哪一页、当前单、审单详情、整理框里的文件；没有就是空
        self._env = dict(env or {})

    def run(self) -> None:  # noqa: D102
        try:
            self.state = self._service.run_turn(self._session_id, self._user_text, self._on_event,
                                                context_files=self._context_files, env=self._env)
        except DbUnavailable as e:
            # 它的消息本来就是中文人话（主机名 + 原因），原样给用户。
            # 兜底那句「对话处理出错了」会把「连不上公司数据库」这个真原因盖掉
            # ——2026-09-11「AI 看不到云数据库」查起来绕远路，一半是被它盖的。
            self.error.emit(str(e))
        except Exception as e:  # noqa: BLE001 - 兜底：异常进日志，界面给人话
            import sys
            print(f"[chat] 轮次异常: {e!r}", file=sys.stderr, flush=True)
            self.error.emit("对话处理出错了。")   # 2026-09-28 铁律 12：不接「请重试 / 联系管理员」


class ChatResumeWorker(_BaseChatWorker):
    """挂起回程：确认卡片的是/否，或界面动作执行完的中文结果。

    `result` 只在界面动作回程时给：UI 在主线程里跳完页、拿到 `apply_params()`
    返回的中文人话，经这里回灌给模型——模型据此才知道自己干成了什么。
    `skip`：几项合成一张卡时人勾掉的那几项（工具调用编号，2026-11-05）。
    `env`：点卡 / 界面动作做完那一刻在界面线程上重新拼的环境快照（2026-12-12）；None = 照用这一轮开头那一份。
    """

    def __init__(self, service: ChatService, state: TurnState, approved: bool = True,
                 parent=None, *, result: str | None = None, skip=(), env: dict | None = None) -> None:
        super().__init__(service, parent)
        self._resume_state = state
        self._approved = approved
        self._result = result
        self._skip = tuple(skip or ())
        self._env = dict(env) if env is not None else None

    def run(self) -> None:  # noqa: D102
        try:
            self.state = self._service.resume(
                self._resume_state, self._approved, self._on_event, result=self._result, skip=self._skip,
                env=self._env)
        except DbUnavailable as e:
            self.error.emit(str(e))
        except Exception as e:  # noqa: BLE001
            import sys
            print(f"[chat] 确认回程异常: {e!r}", file=sys.stderr, flush=True)
            self.error.emit("操作执行出错了。")
        finally:
            # 回程用完的那一份上下文放掉（2026-10-04 卡顿排查 F6-9）：还要接着挂起的话
            # 它已经在 self.state 上（resume 返回的就是同一份），这里只是不再多攥一个引用
            self._resume_state = None
