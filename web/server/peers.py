"""网页版只有一个网址、按账号进各自的库（2026-11-08 用户：「现在网页版是通过域名分库的，我希望账号分库，不要分网站」）。

**进程照旧一家一个**（`brain-web@<公司>`，各连各的库、各用各的私有桶、各有各的数据盘根）——数据隔离一点没松，
变的只是门口：
- 对外只有 `https://<主机>/brain/`。nginx 按 cookie `brain_company`（`ROUTE_COOKIE`）挑进程：
  `map $cookie_brain_company $brain_web_port`（`web/deploy/nginx_brain_web_map.conf`），没有这枚 cookie 的请求（登录页、
  登录那一下）落到缺省那一家；
- 登录在哪一家的进程上都行：它向账号服务登录时**不点名公司**，按账号服务交回的令牌、`/api/auth/companies` 认这个号该进哪家；
  正是这一家就在本进程建会话，是另一家就把账号服务的会话令牌交给那一家的进程（`POST 127.0.0.1:<端口>/api/internal/adopt`），
  那一家自己向账号服务换令牌、用**自己的**密钥验过签才建会话（本进程验不了别家的令牌、也碰不到别家的库）；
  最后这一家把会话 cookie 与 `brain_company` 一起交给浏览器，之后的请求 nginx 就送到那一家；
- 能进几家网页版的号（明之言内部那几个）先挑一家，同电脑版那条「一个账号进哪家由账号定」；
- `/api/internal/` 只认本机直连（回环地址、没有反代加的 `X-Forwarded-For` / `X-Real-IP`），nginx 那边也整段 404。

同机还有哪几家：缺省看数据盘根旁边那几个目录里的 `web/port.env`（`BRAIN_WEB_PORT=8661`，装机时本来就要写，
`web/deploy/DEPLOY.md` 第 3 步），`boot.configure_process` 设 `SCAN_ROOT`；测试与 `create_app(peers=...)` 直接给。
**加一家厂**：照旧建它的数据盘根与 port.env、起 `brain-web@<公司>`，再在 nginx 那份 map 里加一行（`tests/test_web_one_address.py`
钉着 map 与路由 cookie 的名字对得上）。
"""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path

#: nginx 拿它挑进程（`$cookie_brain_company`），改名要两边一起改
ROUTE_COOKIE = "brain_company"
#: 公司标识的样子（= 账号服务的 server_id、数据盘根的目录名）
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
#: 同机别家的数据盘根在哪个目录下（生产由 `boot.configure_process` 设成本家数据盘根的上一层；None = 不找）
SCAN_ROOT: Path | None = None

_PORT_RE = re.compile(r"^\s*BRAIN_WEB_PORT\s*=\s*(\d{2,5})\s*$", re.M)


def discover(root: Path | None = None) -> dict[str, int]:
    """`<root>/<公司>/web/port.env` 里写着端口的那几家：{公司: 端口}。目录名不像公司标识、端口读不出的跳过。"""
    base = root if root is not None else SCAN_ROOT
    out: dict[str, int] = {}
    if base is None:
        return out
    try:
        dirs = sorted(Path(base).iterdir())
    except OSError:
        return out
    for item in dirs:
        if not ID_RE.match(item.name):
            continue
        try:
            text = (item / "web" / "port.env").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found = _PORT_RE.search(text)
        if found and 1024 <= int(found.group(1)) <= 65535:
            out[item.name] = int(found.group(1))
    return out


def clean(peers: dict | None, own: str) -> dict[str, int]:
    """收拾成 {公司: 端口}，去掉本家与认不得的。"""
    out: dict[str, int] = {}
    for sid, port in (peers or {}).items():
        sid = str(sid or "").strip()
        try:
            num = int(port)
        except (TypeError, ValueError):
            continue
        if sid and sid != own and ID_RE.match(sid) and 1024 <= num <= 65535:
            out[sid] = num
    return out


def direct_local(request) -> bool:
    """这一次请求是本机直连来的：回环地址，而且没有反代加的那两个头（nginx 每一组 location 都设 `X-Forwarded-For`）。"""
    headers = request.headers
    if headers.get("x-forwarded-for") or headers.get("x-real-ip"):
        return False
    host = str(getattr(request.client, "host", "") or "")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class PeerDown(Exception):
    """那一家的进程没起来 / 没回对（给人看的话由调用方说）。"""


ADOPT_PATH = "/api/internal/adopt"


def adopt_at(port: int, session_token: str, *, timeout_s: float = 8.0, transport=None) -> dict:
    """把账号服务的会话令牌交给同机那一家的进程建会话，交回 {sid, cookie, max_age, me}。
    那一家说令牌不认（401）抛 `glassauth.AuthFailed`（照它的原因说）；连不上、回的不对抛 `PeerDown`。"""
    import logging

    import httpx

    from web.server import glassauth

    log = logging.getLogger(__name__)
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(f"http://127.0.0.1:{int(port)}{ADOPT_PATH}", json={"session_token": session_token})
    except httpx.HTTPError as exc:
        log.warning("把会话交给端口 %s 的网页版进程时连不上：%r", port, exc)
        raise PeerDown(str(exc)) from exc
    if resp.status_code == 401:
        try:
            detail = str(resp.json().get("detail") or "")
        except (ValueError, AttributeError):
            detail = ""
        raise glassauth.AuthFailed(detail or glassauth.EXPIRED)
    try:
        data = resp.json() if resp.status_code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("sid") or not data.get("cookie") or not isinstance(data.get("me"), dict):
        log.warning("端口 %s 的网页版进程交会话时回的不对：HTTP %s", port, resp.status_code)
        raise PeerDown(f"HTTP {resp.status_code}")
    try:
        max_age = int(data.get("max_age") or 0)
    except (TypeError, ValueError):
        max_age = 0
    return {"sid": str(data["sid"]), "cookie": str(data["cookie"]), "max_age": max_age, "me": data["me"]}
