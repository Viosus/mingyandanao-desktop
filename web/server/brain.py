"""网页版去明言大脑服务器（客户、会话记录、会后待办）的客户端（2026-10-26 网页版第 1 期）。

就是电脑版那一个 `bll.brain.client.BrainClient.from_login()`：它经 `bll.brain.session.current_session()` 取会话令牌，
网页版绑了请求上下文时取的是**这一次请求的人**的 glassauth 会话令牌（`bll/context.py` → `read_credential`）。
地址白名单、断网开关、`trust_env=False`、不跟随跳转都照电脑版。测试经 `app.state.brain.brain_transport` 注入假服务器。
"""

from __future__ import annotations


def client(state):
    """建一个按这一次请求的人取会话的客户端；建不成抛 BrainError（中文原因在 `.message`）。"""
    from bll.brain.client import BrainClient

    return BrainClient.from_login(transport=getattr(state, "brain_transport", None))
