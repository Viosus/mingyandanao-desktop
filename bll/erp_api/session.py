"""和 ERP 的一次会话：登录、带着 cookie 调它网页自己用的同源接口（2026-11-17）。

登录照浏览器那一套
------------------
GET 首页取 `login2krnd` → POST `/Index/doLogin` {LoginName, PassWord, isclient=0, login2krnd, 其余空}。成功时 ERP 直接回
主界面那张页（200，不是 302）；没成回的还是登录页，`#l-l-msg` 里写着原因。**不碰 `jgjsevent.GetMacAndSign`**——那是 LKD
自己客户端的网卡签名，我们只走浏览器登录（isclient=0）。登录页另有一道 `/Index/ServiceChk`（服务费到期提醒），只是提醒，不调。

请求
----
- 只认本厂资料里那个 ERP 地址的主机，只认 https（口令走表单）；`trust_env=False`（不走系统代理）、`follow_redirects=False`
  （跳转一律当登录失效，不把 cookie 带去别处）。
- 会话过期：ERP 回来的是登录页或 302 → 重登一次再发；还不行就报。写请求重发是安全的——回登录页说明那一次没进到控制器。
- ERP 回 `{"success": false, "error": "…"}` 的，原因照它说的中文交出去（铁律 6）；回来的不是 JSON 也说人话。
- 口令只在这个对象里，**不写进任何日志、异常、结果**。

测试与自检零联网：`block_network(原因)` 之后，没注 transport 的会话一律不建（同 `bll/brain/client`）。
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import httpx

LOGIN_PATH = "/Index/doLogin"
#: 登录页里那个随机数（UKey 登录用，表单登录也照带）
_RND_RE = re.compile(r"""name=['"]login2krnd['"][^>]*value=['"]([0-9A-Za-z]+)['"]""")
_MSG_RE = re.compile(r"""id=['"]l-l-msg['"][^>]*>([^<]*)<""")
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

NOT_HTTPS = "本厂资料里的 ERP 地址不是 https，不在网上明文交口令。"
TIMEOUT = "ERP 没有回音（超时）。"
UNREACHABLE = "连不上 ERP。"
NOT_DATA = "ERP 回来的不是数据。"

_BLOCKED = ""


class ErpError(Exception):
    """ERP 那一步没成。`said` 是给人看的一句（中文、带句号）；`code` 给程序分支用：blocked / config / login / timeout /
    network / http / data / refused（ERP 自己说不行）/ verify（回读对不上）/ stopped。"""

    def __init__(self, said: str, *, code: str = ""):
        super().__init__(said)
        self.said = said
        self.code = code


def block_network(reason: str) -> None:
    """本进程不许再连 ERP（测试、自检、截图）。原因会原样出现在结果里。"""
    global _BLOCKED
    _BLOCKED = str(reason or "").strip() or "这里不连 ERP。"


def unblock_network() -> None:
    global _BLOCKED
    _BLOCKED = ""


def origin_of(url: str) -> str:
    """ERP 地址的 `https://主机[:端口]`；地址不对抛 ErpError（code=config）。"""
    from bll.erp_web import check_url

    problem = check_url(url)
    if problem:
        raise ErpError(f"本厂资料里的 ERP 地址不对：{problem}。", code="config")
    parts = urlsplit(str(url).strip())
    if parts.scheme.lower() != "https":
        raise ErpError(NOT_HTTPS, code="config")
    host = parts.hostname or ""
    return f"https://{host}" + (f":{parts.port}" if parts.port and parts.port != 443 else "")


def looks_like_login(text: str) -> bool:
    """这张页是不是 ERP 的登录页（会话过期时 ERP 回的就是它）。"""
    return LOGIN_PATH in text and "LoginName" in text


class ErpSession:
    """一个员工在 ERP 上的一次会话。用完 `close()`（或 with）。"""

    def __init__(self, url: str, username: str, password: str, *, transport: httpx.BaseTransport | None = None,
                 timeout: float = 30.0):
        if _BLOCKED and transport is None:
            raise ErpError(_BLOCKED, code="blocked")
        if not str(username or "").strip() or not password:
            raise ErpError("没有 ERP 账号或口令。", code="config")
        self.origin = origin_of(url)
        self.host = urlsplit(self.origin).hostname or ""
        self.username = str(username).strip()
        self._password = str(password)
        self._client = httpx.Client(base_url=self.origin, transport=transport, timeout=timeout, trust_env=False,
                                    follow_redirects=False, headers={"User-Agent": _UA})
        self._logged_in = False

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ErpSession":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ---- 登录 ----
    def _send(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            return self._client.request(method, path, **kw)
        except httpx.TimeoutException as exc:
            raise ErpError(TIMEOUT, code="timeout") from exc
        except httpx.HTTPError as exc:
            raise ErpError(UNREACHABLE, code="network") from exc

    def login(self) -> None:
        """登录（照浏览器那套表单）。没登上抛 ErpError(code=login)，原因用 ERP 自己写的那句。"""
        page = self._send("GET", "/")
        found = _RND_RE.search(page.text or "")
        data = {"LoginName": self.username, "PassWord": self._password, "userkey": "", "userval": "",
                "isclient": "0", "usermac": "", "usermacsign": "", "referer": "", "login2krnd": found.group(1) if found else ""}
        resp = self._send("POST", LOGIN_PATH, data=data)
        if resp.status_code in (301, 302, 303):
            where = resp.headers.get("location", "/")
            if urlsplit(where).netloc and urlsplit(where).hostname != self.host:
                raise ErpError("ERP 登录之后要跳到别的网站，没有跟过去。", code="login")
            resp = self._send("GET", urlsplit(where).path or "/")
        text = resp.text or ""
        if resp.status_code != 200 or looks_like_login(text):
            msg = _MSG_RE.search(text)
            why = (msg.group(1).strip() if msg else "") or "账号或口令不对"
            raise ErpError(f"没登上 ERP：{why}。", code="login")
        self._logged_in = True

    # ---- 请求 ----
    def _request(self, method: str, path: str, *, retry: bool = True, extra_headers: dict | None = None,
                 **kw) -> httpx.Response:
        if not self._logged_in:
            self.login()
        headers = {"X-Requested-With": "XMLHttpRequest", **(extra_headers or {})}
        resp = self._send(method, path, headers=headers, **kw)
        expired = resp.status_code in (301, 302, 303) or (
            "text/html" in resp.headers.get("content-type", "") and looks_like_login(resp.text or ""))
        if expired:
            if not retry:
                raise ErpError("ERP 的登录失效了，重登一次也没成。", code="login")
            self._logged_in = False
            self.login()
            return self._request(method, path, retry=False, extra_headers=extra_headers, **kw)
        if resp.status_code >= 400:
            raise ErpError(f"ERP 回了 {resp.status_code}。", code="http")
        return resp

    @staticmethod
    def _decode(resp: httpx.Response):
        text = resp.text or ""
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ErpError(NOT_DATA, code="data") from exc

    @staticmethod
    def _checked(data):
        """ERP 自己说没成（`success: false`）的，照它的原话抛出来。"""
        if isinstance(data, dict) and data.get("success") is False:
            why = str(data.get("error") or data.get("msg") or "").strip()
            raise ErpError(f"ERP 说：{why}" if why else "ERP 说没成。", code="refused")
        return data

    def get_json(self, path: str, params: dict | None = None):
        return self._checked(self._decode(self._request("GET", path, params=params)))

    def post_form(self, path: str, data: dict):
        return self._checked(self._decode(self._request("POST", path, data=data)))

    def post_json(self, path: str, body):
        """整条记录交 JSON（ERP 前端的 Ext 模型 `record.save()` / `erase()` 就是这样交的）。"""
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        resp = self._request("POST", path, content=payload, extra_headers={"Content-Type": "application/json"})
        return self._checked(self._decode(resp))

    def get_text(self, path: str) -> str:
        """取一份文本（ERP 前端的模型脚本这类）。"""
        return self._request("GET", path).text or ""


def open_session(*, account: str | None = None, transport: httpx.BaseTransport | None = None,
                 prof: dict | None = None) -> ErpSession:
    """按本厂资料里的 ERP 地址、这台电脑上记着的这个人的 ERP 账号开一次会话（还没登录，第一次请求时登）。"""
    from bll.erp_api import account as erp_account
    from bll.erp_web import configured_url
    from bll.errtext import said

    url = configured_url(prof)
    if not url:
        raise ErpError("本厂资料里没有 ERP 地址。", code="config")
    host = urlsplit(origin_of(url)).hostname or ""
    try:
        user, password = erp_account.credentials(host, account)
    except OSError as exc:
        raise ErpError(said(exc), code="config") from exc
    if not user:
        raise ErpError("这台电脑上还没有填 ERP 账号。", code="config")
    return ErpSession(url, user, password, transport=transport)
