"""网页版去明言大脑服务器（客户、会话记录、会后待办）的客户端（2026-10-26 网页版第 1 期）。

就是电脑版那一个 `bll.brain.client.BrainClient.from_login()`：它经 `bll.brain.session.current_session()` 取会话令牌，
网页版绑了请求上下文时取的是**这一次请求的人**的 glassauth 会话令牌（`bll/context.py` → `read_credential`）。
地址白名单、断网开关、`trust_env=False`、不跟随跳转都照电脑版。测试经 `app.state.brain.brain_transport` 注入假服务器。
"""

from __future__ import annotations

from fastapi import HTTPException


def client(state):
    """建一个按这一次请求的人取会话的客户端；建不成抛 BrainError（中文原因在 `.message`）。"""
    from bll.brain.client import BrainClient

    return BrainClient.from_login(transport=getattr(state, "brain_transport", None))


def http_error(exc) -> HTTPException:
    """BrainError → HTTP：要登录的 401（会话在明言大脑那边不认了），其余 502；话照它说的。"""
    status = 401 if getattr(exc, "needs_login", False) else 502
    return HTTPException(status_code=status, detail=str(getattr(exc, "message", "") or exc))
