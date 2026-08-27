"""对话页：会话列表 + 消息流（流式气泡/工具卡/确认卡）+ 输入区。

交互参考 Claude（工具调用透明、写操作确认、流式输出），视觉走工控绿黑。
对话内核在 bll/ai/chat_service.py（QThread 包装 bll/ai/stream.py），本页只做界面。
llm mock=true（缺省模板配置）时全流程可离线演示。
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.ai.chat_service import ChatService, TurnState
from bll.ai.stream import ChatResumeWorker, ChatTurnWorker
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.chat_bubbles import ConfirmCard, MessageBubble, ToolCard


class ChatActivity(PageActivity):
    page_key = "chat"
    theme_key = "chat"
    page_title = "AI 对话"

    def _build(self) -> None:
        self._service: ChatService | None = None
        self._session_id: int | None = None
        self._worker: ChatTurnWorker | ChatResumeWorker | None = None
        self._current_bubble: MessageBubble | None = None
        self._pending_state: TurnState | None = None
        self._last_confirm_card: ConfirmCard | None = None
        self._session_titled = False

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # 左：会话列表
        panel = QFrame()
        panel.setObjectName("sessionPanel")
        panel.setFixedWidth(210)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(8, 8, 8, 8)
        pv.setSpacing(6)
        new_btn = QPushButton("新会话")
        set_btn_role(new_btn, "outline")
        new_btn.clicked.connect(self._new_session)
        pv.addWidget(new_btn)
        self._session_list = QListWidget()
        self._session_list.itemClicked.connect(self._on_session_clicked)
        pv.addWidget(self._session_list, stretch=1)
        root.addWidget(panel)

        # 右：消息流 + 输入
        right = QVBoxLayout()
        right.setSpacing(8)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        container = QWidget()
        self._messages = QVBoxLayout(container)
        self._messages.setContentsMargins(4, 4, 12, 4)
        self._messages.setSpacing(8)
        self._messages.addStretch()
        self._scroll.setWidget(container)
        right.addWidget(self._scroll, stretch=1)

        self._input = QPlainTextEdit()
        self._input.setObjectName("chatInput")
        self._input.setPlaceholderText("问订单、跑核对、查话术、记录事项……（Ctrl+Enter 发送）")
        self._input.setFixedHeight(72)
        right.addWidget(self._input)

        input_row = QHBoxLayout()
        self._hint = QLabel("")
        self._hint.setObjectName("chatHint")
        input_row.addWidget(self._hint)
        input_row.addStretch()
        self._send_btn = QPushButton("发送")
        set_btn_role(self._send_btn, "primary")
        self._send_btn.clicked.connect(self._send)
        input_row.addWidget(self._send_btn)
        right.addLayout(input_row)

        root.addLayout(right, stretch=1)
        wire_button_cursors(self)
        self._input.installEventFilter(self)

    # ---- 懒加载：首次显示时连库 ----

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._service is None:
            self._init_service()

    def _init_service(self) -> None:
        try:
            self._service = ChatService()
            self._reload_sessions()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")

    def _reload_sessions(self, select_id: int | None = None) -> None:
        assert self._service is not None
        self._session_list.clear()
        sessions = self._service.list_sessions()
        for s in sessions:
            item = QListWidgetItem(s["title"])
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            self._session_list.addItem(item)
        if not sessions:
            self._new_session()
            return
        target = select_id if select_id is not None else sessions[0]["id"]
        for i in range(self._session_list.count()):
            if self._session_list.item(i).data(Qt.ItemDataRole.UserRole) == target:
                self._session_list.setCurrentRow(i)
                break
        self._open_session(target)

    def _new_session(self) -> None:
        if self._service is None:
            return
        sid = self._service.create_session()
        self._session_titled = False
        self._reload_sessions(select_id=sid)

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid != self._session_id:
            self._session_titled = True  # 已有会话不再自动改名
            self._open_session(sid)

    def _open_session(self, session_id: int) -> None:
        assert self._service is not None
        self._session_id = session_id
        self._clear_messages()
        history = self._service.load_history(session_id)
        self._session_titled = bool(history)
        for turn in history:
            self._add_bubble(MessageBubble(turn["role"], turn["content"]))
            for t in json.loads(turn.get("tool_calls_json") or "[]"):
                card = ToolCard(str(t.get("name")), str(t.get("arguments") or ""))
                if t.get("result"):
                    card.set_result(str(t["result"]))
                self._add_widget(card, align_left=True)
        self._scroll_to_bottom()

    # ---- 消息流布局 ----

    def _clear_messages(self) -> None:
        while self._messages.count() > 1:  # 末尾 stretch 保留
            item = self._messages.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _add_widget(self, widget: QWidget, *, align_left: bool) -> None:
        row = QHBoxLayout()
        if align_left:
            row.addWidget(widget)
            row.addStretch()
        else:
            row.addStretch()
            row.addWidget(widget)
        self._messages.insertLayout(self._messages.count() - 1, row)
        self._scroll_to_bottom()

    def _add_bubble(self, bubble: MessageBubble) -> None:
        self._add_widget(bubble, align_left=(bubble.role != "user"))

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(
            self._scroll.verticalScrollBar().maximum()))

    # ---- 发送与事件 ----

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            key = QKeyEvent(event)
            if key.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                key.modifiers() & Qt.KeyboardModifier.ControlModifier
            ):
                self._send()
                return True
        return super().eventFilter(obj, event)

    def _send(self) -> None:
        if self._service is None or self._session_id is None or self._worker is not None:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self._add_bubble(MessageBubble("user", text))
        if not self._session_titled:
            self._service.rename_session(self._session_id, text[:20])
            self._session_titled = True
            row = self._session_list.currentRow()
            if row >= 0:
                self._session_list.item(row).setText(text[:20])
        self._set_busy(True)
        self._current_bubble = None
        worker = ChatTurnWorker(self._service, self._session_id, text, self)
        self._wire_worker(worker)
        self._worker = worker
        worker.start()

    def _wire_worker(self, worker) -> None:
        worker.chunk.connect(self._on_chunk)
        worker.tool_call.connect(self._on_tool_call)
        worker.tool_result.connect(lambda _p: None)
        worker.confirm_required.connect(self._on_confirm_required)
        worker.done.connect(self._on_done)
        worker.error.connect(self._on_error)
        worker.finished.connect(self._on_worker_finished)

    def _ensure_bubble(self) -> MessageBubble:
        if self._current_bubble is None:
            self._current_bubble = MessageBubble("assistant")
            self._add_bubble(self._current_bubble)
        return self._current_bubble

    def _on_chunk(self, piece: str) -> None:
        self._ensure_bubble().append_text(piece)
        self._scroll_to_bottom()

    def _on_tool_call(self, payload: dict) -> None:
        # 工具阶段开始：当前流式气泡收口（空气泡撤掉），工具卡入流
        if self._current_bubble is not None and not self._current_bubble.text():
            self._current_bubble.setParent(None)
            self._current_bubble.deleteLater()
        self._current_bubble = None
        self._add_widget(ToolCard(str(payload.get("name")), str(payload.get("arguments") or "")),
                         align_left=True)

    def _on_confirm_required(self, payload: dict) -> None:
        if self._current_bubble is not None and not self._current_bubble.text():
            self._current_bubble.setParent(None)
            self._current_bubble.deleteLater()
            self._current_bubble = None
        card = ConfirmCard(str(payload.get("name")), str(payload.get("description") or ""),
                           str(payload.get("arguments") or ""))
        card.decided.connect(self._on_confirm_decided)
        self._last_confirm_card = card
        self._add_widget(card, align_left=True)
        self._hint.setText("有一项写操作等待确认")

    def _on_confirm_decided(self, approved: bool) -> None:
        if self._service is None or self._pending_state is None:
            return
        self._hint.setText("")
        state = self._pending_state
        self._pending_state = None
        self._current_bubble = None
        worker = ChatResumeWorker(self._service, state, approved, self)
        self._wire_worker(worker)
        self._worker = worker
        worker.start()

    def _on_done(self, final: str) -> None:
        bubble = self._ensure_bubble()
        if not bubble.text():
            bubble.set_text(final)
        self._scroll_to_bottom()

    def _on_error(self, message: str) -> None:
        self._add_bubble(MessageBubble("assistant", f"（{message}）"))

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None and worker.state is not None and worker.state.awaiting:
            # 挂起等确认：不解锁发送（避免并发轮次搅乱确认队列）
            self._pending_state = worker.state
            return
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self._send_btn.setEnabled(not busy)
        self._input.setReadOnly(busy)
        if busy:
            self._hint.setText("助手思考中…")
        elif self._pending_state is None:
            self._hint.setText("")
