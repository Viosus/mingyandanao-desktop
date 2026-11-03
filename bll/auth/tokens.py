"""gls1 HMAC 令牌：云端签发、本机离线验签（不查库、不连网）。

来源：逐字节照抄公司统一账号服务 `D:\\GlassApp\\server\\accounts.py`
（`sign_server_token` / `verify_server_token` / `_MEMBERSHIP_RANK`，2026-07-12 云部署形态）。
ERPF 是单机部署，连不上账号库也要能判权限，所以只用「离线验签」这一半：
云端 8630 签发令牌 → 本机存盘 → 每次用 config 的 cloud_secret 验签。

口径（与公司实现必须一致，改一处就全线对不上）：
- 令牌 = `gls1.<b64url(payload) 去掉=号>.<hmac_sha256_hex>`
- payload = json.dumps({"u","m","s","e"}, separators=(",", ":"), ensure_ascii=False)
  —— 键序 u/m/s/e 固定、无空格、中文不转义，这三条任一变了签名就不同。
- sig = HMAC-SHA256(secret.utf8, b64.ascii).hexdigest()
- 验签用 secrets.compare_digest（防时序侧信道）；再比 payload["e"] 与当前时间。

踩坑：
- 过期比较是**字符串比较**，不是时间对象比较（`str(e) < now_iso`）。因为公司那边
  `e` 是 `datetime.now().isoformat(timespec="seconds")` 的**本地朴素时间**，同格式
  定长字符串按字典序即按时间序。此处照抄，不要"优化"成 datetime.fromisoformat——
  一旦两边解析口径不同（时区/毫秒），会出现云端认为有效、本机判过期的静默失效。
  （2026-08-27 核对 accounts.py:232 确认。）
- `e` 缺失时取 ""，"" 小于任何时间串 ⇒ 判过期 ⇒ 拒绝。这是公司实现的既有行为，
  等价于"没写有效期的令牌不认"，保守方向，照抄。
- 公司实现只 catch (ValueError, TypeError, KeyError)；若 payload 解出来不是 dict
  （例如 b64 内容是 `123`），`payload.get` 会抛 AttributeError 直接崩。此处多 catch
  一个 AttributeError：只把"崩"变成"返回 None"，不放宽任何一个能通过的令牌，
  接受集合与公司实现完全一致。

会员标签（2026-08-27 本项目拍板）：ERPF 用「基础/专业/管理员」。
注意公司 accounts.py 的 MEMBERSHIP_LABELS 是「普通/高级/管理」——同一账号在
GlassApp 与 ERPF 里的中文显示不同，仅文案层差异，等级键 basic/pro/admin 完全一致，
不影响验签与鉴权。若现场要求两端文案统一，改本文件的 MEMBERSHIP_LABELS 即可。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime

# 等级键：与公司账号服务的 _MEMBERSHIP_RANK 一致，是令牌里的 "m" 字段值，禁改。
MEMBERSHIP_RANK: dict[str, int] = {"basic": 0, "pro": 1, "admin": 2}

# 中文展示文案（仅 UI 用；见文件头拍板说明）
MEMBERSHIP_LABELS: dict[str, str] = {
    "basic": "基础",
    "pro": "专业",
    "admin": "管理员",
}

_PREFIX = "gls1"


def _now_iso() -> str:
    """当前时刻 ISO 秒级本地朴素时间串——与公司 accounts.py `_now()` 同口径。"""
    return datetime.now().isoformat(timespec="seconds")


def _as_now_str(now: str | datetime | None) -> str:
    """把可注入的 now 归一成比较用字符串（测试注入 datetime 或字符串都行）。"""
    if now is None:
        return _now_iso()
    if isinstance(now, datetime):
        return now.isoformat(timespec="seconds")
    return str(now)


def membership_label(membership: str) -> str:
    """等级键 → 中文文案；未知等级如实回显原值，不编造。"""
    return MEMBERSHIP_LABELS.get(str(membership), str(membership))


def rank_at_least(membership: str, level: str) -> bool:
    """会员等级闸：membership 是否达到 level（basic < pro < admin）。

    未知的 membership 记 -1（比 basic 还低，一律不放行）；未知的 level 视为
    "要求不可能满足"返回 False——宁可拦错也不放行，权限判定不做善意推测。
    """
    have = MEMBERSHIP_RANK.get(str(membership), -1)
    need = MEMBERSHIP_RANK.get(str(level))
    if need is None:
        return False
    return have >= need


def sign_gls1(secret: str, username: str, membership: str,
              server_id: str, expires_at: str, caps: list[str] | None = None,
              limits: list[str] | None = None, people: list[str] | None = None,
              role: str | None = None, features: list[str] | None = None) -> str:
    """签发 gls1 令牌。

    生产环境由云端账号服务签发（本机没有 secret 的签发权责）；这里保留实现
    是为了让测试能造令牌、以及现场排障时手工比对签名，属工具函数。
    `caps` 给了才写 `c`（2026-09-29，与账号服务 `sign_server_token` 同口径：键序 u/m/s/e/c）。
    `limits` 不空才写 `l`（2026-10-20，同口径：键序 u/m/s/e/c/l，没有限制的人令牌逐字节不变）。
    `people` 不是 None 才写 `p`（2026-11-01 文件夹可见范围，同口径：键序 u/m/s/e/c/l/p；None = 全部、不写，
    空列表照写——那是「只看自己」）。
    `role` / `features`（2026-11-02 岗位）：有岗位才写 `r`（岗位名）与 `f`（这个岗位能用的功能键，`bll/auth/features.py`），
    同口径：键序 u/m/s/e/c/l/p/r/f；没岗位的人令牌逐字节不变。
    """
    body = {"u": username, "m": membership, "s": server_id, "e": expires_at}
    if caps is not None:
        body["c"] = list(caps)
    if limits:
        body["l"] = list(limits)
    if people is not None:
        body["p"] = list(people)
    if role is not None:
        body["r"] = str(role)
    if features is not None:
        body["f"] = list(features)
    payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{_PREFIX}.{b64}.{sig}"


def verify_gls1(secret: str, token: str, *, now: str | datetime | None = None) -> dict | None:
    """离线验签 gls1 令牌：签名不符或已过期 → None（不抛异常）。

    返回 {username, membership, server_id, expires_at, caps, limits, people}。
    `caps`（2026-09-29，账号服务多公司改造 ②）= 令牌里的 `c`：这个人在这家公司的能力清单；
    老令牌没有这一格时是 **None**（与「有这一格但是空」分开——判据在 `bll/auth/caps.py`）。
    `limits`（2026-10-20）= 令牌里的 `l`：这个人在这家公司的限制清单（少给的，判据在 `bll/auth/limits.py`）；
    没有这一格就是空元组——没有限制的人账号服务根本不写它。
    `people`（2026-11-01）= 令牌里的 `p`：文件夹可见范围（能看「和哪些人相关」的订单文件夹，账号服务 `server/scopes.py`
    展开过的人：`u:账号` / `n:姓名`，自己在最前）；**None = 令牌里没有这一格 = 全部**（判据在 `bll/auth/limits.py`）。
    `role` / `features`（2026-11-02 岗位）= 令牌里的 `r` / `f`：岗位名与这个岗位能用的功能键；**没有这一格 = 没岗位 = 不限**
    （`features` 是 None、`role` 是空串；判据在 `bll/auth/features.py`）。
    `now` 可注入（字符串或 datetime），便于测过期分支。
    """
    if not secret or not token:
        return None
    try:
        prefix, b64, sig = str(token).split(".")
        if prefix != _PREFIX:
            return None
        expect = hmac.new(
            str(secret).encode("utf-8"), b64.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not secrets.compare_digest(sig, expect):
            return None
        # 去 = 号的 b64url 需补齐到 4 的倍数才能解（照抄公司补位写法）
        payload = json.loads(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
        expires_at = str(payload.get("e", ""))
        if expires_at < _as_now_str(now):
            return None
        caps = payload.get("c")
        limits = payload.get("l")
        people = payload.get("p")
        features = payload.get("f")
        return {
            "username": str(payload.get("u", "")),
            "membership": str(payload.get("m", "basic")),
            "server_id": str(payload.get("s", "")),
            "expires_at": expires_at,
            "caps": tuple(str(c) for c in caps) if isinstance(caps, list) else None,
            "limits": tuple(str(x) for x in limits) if isinstance(limits, list) else (),
            "people": tuple(str(x) for x in people) if isinstance(people, list) else None,
            "role": str(payload.get("r") or ""),
            "features": tuple(str(x) for x in features) if isinstance(features, list) else None,
        }
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def peek_gls1_expires(token: str) -> str:
    """不验签地取出令牌里的有效期（仅用于存盘留档/界面提示，禁用于鉴权判定）。

    鉴权一律走 verify_gls1；本函数读的是未经校验的自述数据，不可信。
    """
    try:
        prefix, b64, _sig = str(token).split(".")
        if prefix != _PREFIX:
            return ""
        payload = json.loads(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
        return str(payload.get("e", ""))
    except (ValueError, TypeError, KeyError, AttributeError):
        return ""
