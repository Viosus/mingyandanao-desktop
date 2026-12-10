"""岗位在网页版服务端的那道门（2026-11-02）：用不了的功能接口一律 403、照实说一句。

判据只在 `bll/auth/features.py`（单机 / 没登录 / admin / 没岗位 → 全有；别的按令牌里的 `f`）；这里只是把它接成 FastAPI 的依赖：
- `require_feature(key)`：一个依赖工厂——先认出是谁（`current_user`，FastAPI 一次请求只跑一遍），再按这个人的身份判。
  页面级的挂在整个 router 上（`APIRouter(dependencies=[Depends(require_feature("format"))])`），子功能级的挂在那一条接口上；
- `check(key, ident)`：接口里按请求体现判的（整理页「转成什么格式」按 `body.target` 判 `format.<目标>`）；
- `allowed(key, ident)`：只问不拦（交给浏览器的名册里去掉用不了的那几条：第二个框、菜单、页签）。
说的那一句是 `features.hidden_said`（「这个岗位用不了「X」」）加句号，同知识库那几段 `require_tab` 的写法（铁律 12：只说结果与原因）。
"""

from __future__ import annotations

from fastapi import Depends, HTTPException

from web.server.deps import WebUser, current_user


def allowed(key: str, ident=None) -> bool:
    """这个功能这个人能不能用（`bll/auth/features.allowed`）。判不出来当能用（同 bll：这道闸不是安全边界）。"""
    from bll.auth import features

    try:
        return features.allowed(key, ident)
    except Exception:  # noqa: BLE001 - 判不出不另加限制
        return True


def page_allowed(key: str, ident=None) -> bool:
    from bll.auth import features

    try:
        return features.page_allowed(key, ident)
    except Exception:  # noqa: BLE001 - 判不出不另加限制
        return True


def hidden_said(key: str) -> str:
    from bll.auth import features

    return features.hidden_said(key) + "。"


def check(key: str, ident=None) -> None:
    """用不了就 403，照实说一句。"""
    if not allowed(key, ident):
        raise HTTPException(status_code=403, detail=hidden_said(key))


def require_feature(key: str):
    """挂在 router 或某一条接口上的依赖：这个岗位用不了 `key` 就 403。"""

    def _gate(user: WebUser = Depends(current_user)) -> None:
        check(key, user.ctx.identity)

    return _gate
