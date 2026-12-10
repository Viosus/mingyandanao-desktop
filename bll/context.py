"""请求上下文：网页版里「这一次是谁在用」（2026-10-26 网页版第 0 期）。

由来：用户要一个明言大脑的网页版（计划 `docs/claude/平台/29-网页版.md`）。服务端直接 import 同一仓库里的
`bll/`，而 bll 里「谁在用」原先全按**进程**定：身份读 `<data_root>/auth/credential.json`
（`bll/auth/service.current_identity`）、更改记录写「账号@机器名」（`bll/store/changelog.actor_name`）、
本会话文件与手写待办各是数据盘上的一份文件。网页版一个进程同时服务一家厂的好几个人，这几处要能按**这一次请求**取值。

口径（只有一条判据，别加第二条）
------------------------------
- `current()` 是 None = 没有请求上下文 = **走原来那条路，逐字不变**。电脑版从不调 `bind`，所以电脑版里
  `current()` 恒为 None——每个钩子只在开头加一个 `if ctx is not None`，`tests/test_web_context.py` 钉着
  「没绑的时候与改前一样」。
- 绑了的时候：身份就是 `identity`（网页服务端用本厂 `auth.yaml` 的 `cloud_secret` 验过的 gls1 拼出来的
  `bll.auth.service.Identity`，via 恒为 cloud）；凭证内容由 `credential()` 交出（不碰磁盘）；更改记录的 actor
  是 `actor`（「账号@网页」）；按人存的文件落 `user_dir()`（`<data_root>/web/users/<人>/…`）。
- 用 `contextvars` 而不是换模块属性：销售端服务器那套「把 current_identity 换成按请求取值的函数 + 一把大锁」
  只能串行（`server/erpf_inbox.py` 文件头第 4、5 条），网页版几个人同时聊天、同时转格式就会串人。
  ContextVar 每个请求一份；后台任务线程由调用方 `contextvars.copy_context().run(...)` 带过去
  （`web/server/jobs.py`）。普通 `threading.Thread` **不**继承它——那正是想要的：没绑上下文的线程走原路。

只用标准库（2026-10-26 销售端会话提醒）：销售端服务器拷一份 `bll/` 快照在自己的环境里 import，
这里不许在模块顶层 import fastapi、Qt 或销售端没有的依赖；数据盘位置照旧只从 `bll.config.data_path` 出。
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

#: 网页版按人存的文件落在 `<data_root>/web/users/<user_slug>/` 下
USERS_DIR = ("web", "users")


@dataclass(frozen=True)
class RequestContext:
    """一次请求里「谁在用」。字段只读；换人就换一份新的。"""

    #: `bll.auth.service.Identity`（这里不 import 它，免得 auth 与本模块互相 import）
    identity: Any
    #: glassauth 的会话令牌（`X-Token`）：取明言大脑服务器的客户 / 会话记录要用（`bll/brain/session.py`）
    session_token: str = ""
    #: 验过签的 gls1（`profile.server_token`）
    gls1: str = ""
    #: 账号服务 profile 里的中文姓名；只给显示用，判权一律看 identity
    display_name: str = ""
    #: 更改记录里写谁（缺省「账号@网页」）
    actor: str = ""
    #: 给模型调用换配置留的口（第 0 期不接；None = 照 llm.yaml）
    llm_cfg: Optional[dict] = field(default=None, compare=False)
    #: 现在的密码是不是统一的初始密码（2026-11-26，账号服务登录 / profile 响应顶层那一格；`bll/auth/password.py`）
    password_initial: bool = False

    @property
    def username(self) -> str:
        return str(getattr(self.identity, "username", "") or "")

    @property
    def server_id(self) -> str:
        return str(getattr(self.identity, "server_id", "") or "")

    def actor_text(self) -> str:
        """更改记录的 actor：给了就用给的，没给是「账号@网页」。"""
        return self.actor or f"{self.username or '未登录'}@网页"

    def credential(self) -> dict:
        """与 `bll/auth/service.read_credential()` 同形的一份凭证内容（不碰磁盘，每次一份新的 dict）。"""
        ident = self.identity
        return {
            "token": self.gls1,
            "session_token": self.session_token,
            "username": self.username,
            "membership": str(getattr(ident, "membership", "") or ""),
            "server_id": self.server_id,
            "name": self.display_name,
            "password_initial": bool(self.password_initial),
        }


_CURRENT: ContextVar[Optional[RequestContext]] = ContextVar("erpf_request_context", default=None)


def current() -> Optional[RequestContext]:
    """这一次请求的上下文；没绑（电脑版恒是这样）返回 None。"""
    return _CURRENT.get()


@contextmanager
def bind(ctx: RequestContext) -> Iterator[RequestContext]:
    """在这一段里把上下文换成 `ctx`，出来放回原样（嵌套照样成立）。"""
    token = _CURRENT.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT.reset(token)


def set_for_task(ctx: Optional[RequestContext]) -> None:
    """把上下文设到**当前这一份 context** 上、不负责放回。

    只给「每次请求本来就是一份新 context」的地方用（网页服务端的请求依赖：每个请求跑在自己的 asyncio 任务里，
    任务一结束那份 context 就扔了）。别的地方一律用 `bind`。"""
    _CURRENT.set(ctx)


_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def user_slug(server_id: str, username: str) -> str:
    """一个人的目录名：认得出是谁（公司_账号，不安全的字换成 _）+ 原名的短哈希（换法撞了也分得开）。"""
    raw = f"{server_id}|{username}"
    readable = _SAFE.sub("_", f"{server_id}_{username}").strip("._") or "user"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"{readable[:48]}_{digest}"


def user_dir(*parts: str, ctx: Optional[RequestContext] = None) -> Path:
    """这个人自己的文件放哪儿：`<data_root>/web/users/<user_slug>/<parts…>`。**不建目录**（同 `data_path`）。

    没有上下文时抛 RuntimeError——调它的地方必须先判 `current()`，没绑就走原来那条路。"""
    ctx = ctx if ctx is not None else current()
    if ctx is None:
        raise RuntimeError("没有请求上下文，不能取按人存的位置")
    from bll.config import data_path

    return Path(data_path(*USERS_DIR, user_slug(ctx.server_id, ctx.username), *parts))


def make_user_dir(ctx: Optional[RequestContext] = None) -> Path:
    """建好这个人的目录并返回它（网页服务端登录 / 每次绑上下文时调）。

    **数据盘根本身不在就不建**、抛 FileNotFoundError：同 `bll/todos/local_store` 与 2026-09-11 那条事故
    （data_root 指错了，程序把那个目录 mkdir 出来、静默开了个空库）。只建 `<data_root>/web/users/<人>/` 这几层。"""
    from bll.config import data_root

    root = data_root()
    if not root.is_dir():
        raise FileNotFoundError(f"数据根目录 {root} 不存在")
    target = user_dir(ctx=ctx)
    target.mkdir(parents=True, exist_ok=True)
    return target
