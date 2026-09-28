# -*- coding: utf-8 -*-
"""加载状态条：一句话 + 一颗可选的动作键 + 一个转圈（2026-09-25 P8a）。

**一个视图只用这一个控件说加载状态**（doc 21 §五.5）：「正在取」「没取回来」「要先登录」
「一家都没有」都在这一处说，别在页面上另摆一个 QLabel 说同一件事——两处各说各的，迟早一处过时。

三条口径
--------
- `show_error(err)`：`err.needs_login`（没会话 / 401）时键是「去设置登录」，点了发 `login_requested`，
  页面接去 `navigate("settings", {"focus": "account"})`；地址没配 / 不在授权名单 / 本进程断网，
  重试没用，只说原因不摆键；其余（超时、连不上、服务器出错……）给「重试」。
- **「列不出」绝不说成「没有」**：错误走 `show_error`，空列表走 `show_message`，两条路分开。
- 转圈用 `busy_spinner.BusySpinner`，藏起来时它自己停表（常驻 33ms 定时器会让进程永远不空闲）。

转圈时也可以摆一颗键（2026-09-27 第二轮 S7）：上传录音那几十秒到几分钟里，这一条同时说进度、
给一颗「停止」——`show_loading(text, action_text=, on_action=)` 两样都给才摆，只给一样当没给；
每一次调用都整条重摆、键只跟那一次的参数走——页面刷进度时要把键的两样一起带上，漏了键就没了。
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.busy_spinner import BusySpinner

LOGIN_ACTION = "去设置登录"
RETRY_ACTION = "重试"
DEFAULT_LOADING = "正在从明言大脑取数据……"

#: 重试没用的那几种（配置 / 授权名单 / 本进程断网 / 资料格式不在白名单）：只说原因，不摆键
_NO_RETRY_KINDS = ("bad_host", "not_configured", "blocked", "unsupported")


class StatePanel(QFrame):
    """`show_loading` / `show_message` / `show_error` / `clear`。什么都不说的时候整条藏起来。
    转圈与动作键可以同时在（上传中的「停止」），见文件头。"""

    #: 人点了「去设置登录」
    login_requested = Signal()
    #: 人点了动作键（任何一种；「去设置登录」时同时也发 login_requested）
    action_triggered = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("brainStatePanel")
        self.setProperty("tone", "info")
        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(12), T.px(8), T.px(12), T.px(8))
        row.setSpacing(T.px(10))

        self._spinner = BusySpinner(self, size=T.px(16))
        row.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignVCenter)

        self._text = QLabel("")
        self._text.setObjectName("brainStateText")
        # 纯文本：错误原因里可能带服务器原话、人输的搜索词，QLabel 缺省会把 <b> 之类当富文本渲染（R3#6）
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setWordWrap(True)
        self._text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self._text, 1)

        self._action = QPushButton("")
        set_btn_role(self._action, "outline")
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action.clicked.connect(self._on_action)
        self._action.hide()
        row.addWidget(self._action, 0, Qt.AlignmentFlag.AlignVCenter)

        self._on_action_cb: Optional[Callable[[], Any]] = None
        self._is_login = False
        self._error: Any = None
        self.hide()

    # ------------------------------------------------------------------ 说

    def show_loading(self, text: str = DEFAULT_LOADING, *, action_text: str = "",
                     on_action: Optional[Callable[[], Any]] = None) -> None:
        """正在取 / 正在传：转圈 + 一句话。`action_text` 与 `on_action` 都给了才摆一颗键
        （上传录音的「停止」）；缺省不摆。"""
        self._set(text or DEFAULT_LOADING, tone="info", busy=True,
                  action_text=action_text, on_action=on_action)

    def show_message(self, text: str, *, action_text: str = "",
                     on_action: Optional[Callable[[], Any]] = None, tone: str = "info") -> None:
        """一句话（空态、提示）+ 可选的一颗键。`tone`：info / warn。"""
        self._set(text, tone=tone, busy=False, action_text=action_text, on_action=on_action)

    def show_error(self, err: Any, *, retry: Optional[Callable[[], Any]] = None,
                   prefix: str = "") -> None:
        """没取回来 / 没存上。`prefix` 是页面给的开头（如「客户列表没取回来：」），后面接原因。"""
        message = str(getattr(err, "message", "") or err or "").strip() or "没取回来，请重试。"
        text = f"{prefix}{message}" if prefix else message
        if getattr(err, "needs_login", False):
            self._set(text, tone="warn", busy=False, action_text=LOGIN_ACTION, login=True)
        elif getattr(err, "kind", "") in _NO_RETRY_KINDS or retry is None:
            self._set(text, tone="warn", busy=False)
        else:
            self._set(text, tone="warn", busy=False, action_text=RETRY_ACTION, on_action=retry)
        self._error = err

    def clear(self) -> None:
        """什么都不说：藏起来、停转圈。"""
        self._spinner.stop()
        self._text.setText("")
        self._action.hide()
        self._on_action_cb = None
        self._is_login = False
        self._error = None
        self.hide()

    # ------------------------------------------------------------------ 查（测试与页面用）

    def message(self) -> str:
        return self._text.text()

    def action_text(self) -> str:
        """动作键上的字；没摆键返回空串。"""
        return self._action.text() if not self._action.isHidden() else ""

    def is_loading(self) -> bool:
        return self._spinner.is_spinning()

    def last_error(self) -> Any:
        return self._error

    def trigger_action(self) -> None:
        """替人点一下动作键（测试用；键藏着时什么都不做）。"""
        if not self._action.isHidden():
            self._on_action()

    # ------------------------------------------------------------------ 内部

    def _set(self, text: str, *, tone: str, busy: bool, action_text: str = "",
             on_action: Optional[Callable[[], Any]] = None, login: bool = False) -> None:
        self._error = None
        self._text.setText(str(text or ""))
        self.setProperty("tone", tone)
        refresh_style(self)
        self._is_login = login
        self._on_action_cb = on_action
        if action_text and (login or on_action is not None):
            self._action.setText(action_text)
            self._action.show()
        else:
            self._action.hide()
        self.show()
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()

    def _on_action(self) -> None:
        self.action_triggered.emit()
        if self._is_login:
            self.login_requested.emit()
            return
        cb = self._on_action_cb
        if cb is not None:
            cb()
