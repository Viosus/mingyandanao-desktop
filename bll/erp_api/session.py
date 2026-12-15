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

等多久（2026-11-23 用户报「录入的时候会出现『没有录进erp：erp没有回音（超时）』」）
----------------------------------------------------------------------------
原先每一次请求只等 30 秒。ERP 自己的网页每次请求等 **300 秒**（它的 `/App/app.js` 把 `Ext.Ajax` 的缺省超时改成了
300000 毫秒，几样重活写的是 30 分钟）——明细多的单子「快速录入」、重算整单、审核那几步，ERP 算着算着就过了 30 秒，
我们先放了手、说「没有回音」，而 ERP 那边多半还在做。现在照它自己的网页等：连上之后每一次读写等 `READ_TIMEOUT_S`
（本厂资料 `erp.timeout_s` 能改，`settings.order_settings`），连不上照旧十几秒就说（`CONNECT_TIMEOUT_S`）。
- 超时那一句说出卡在哪一步、等了多久（`STEPS` 按请求的路径认：「录明细时 ERP 没有回音（等了 300 秒）。」），
  路径与用时另记一行到 stderr（装出来的程序进 `<data_root>/logs/运行记录.log`）；**只记路径，不记参数**（登录那一步的参数里有口令）。
- 超过 `SLOW_LOG_S` 才回来的请求也记一行（下次再有人报慢，看运行记录就知道是哪一步）。
- 窗里人点了一下、界面线程上等着的那几次读（换客户、点「新建客户」）用 `with session.waiting(秒)` 少等一些——
  界面不该为 ERP 卡几分钟。
- **写请求超时不等于没写上**：ERP 可能还在做。录单那一串每一步都记账（`order_push.execute` 的 `on_state`），
  再录是接着同一张录、先清掉已有的明细再整份重录，所以不在这一层重发。

测试与自检零联网：`block_network(原因)` 之后，没注 transport 的会话一律不建（同 `bll/brain/client`）。
"""

from __future__ import annotations

import json
import re
import sys
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx

LOGIN_PATH = "/Index/doLogin"
#: 登录页里那个随机数（UKey 登录用，表单登录也照带）
_RND_RE = re.compile(r"""name=['"]login2krnd['"][^>]*value=['"]([0-9A-Za-z]+)['"]""")
_MSG_RE = re.compile(r"""id=['"]l-l-msg['"][^>]*>([^<]*)<""")
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

NOT_HTTPS = "本厂资料里的 ERP 地址不是 https，不在网上明文交口令。"
UNREACHABLE = "连不上 ERP。"
NOT_DATA = "ERP 回来的不是数据。"

#: 连上之后每一次读写等多久（秒）：同 ERP 自己的网页（`/App/app.js` 里 `Ext.Ajax` 的缺省 300000 毫秒）
READ_TIMEOUT_S = 300.0
#: 连不上多久就说（秒）
CONNECT_TIMEOUT_S = 15.0
#: `erp.timeout_s` 许填的范围（秒）；出了范围用 `READ_TIMEOUT_S`
TIMEOUT_RANGE_S = (30.0, 1800.0)
#: 用了这么久才回来的请求记一行到运行记录（秒）
SLOW_LOG_S = 20.0
#: 窗里人点了一下、界面线程上等着的那几次读最多等多久（秒，`ErpSession.waiting`）
UI_WAIT_S = 60.0

#: 请求的路径 → 这一步叫什么（超时那一句用；按最长的前缀认，认不出不说是哪一步）
STEPS = (
    ("/Index/doLogin", "登录"),
    ("/app/model/", "读 ERP 的字段表"),
    ("/BaseItemKind/", "读产品清单"),
    ("/BaseItem/List", "读产品清单"),
    ("/BaseItem/Line", "读产品的层"),
    ("/BaseItem/ProDict", "读工序字典"),
    ("/BaseItem/VerifyWipSort", "核工序先后"),
    ("/BaseItem/Add", "新建产品"),
    ("/BaseItem/", "读写产品"),
    ("/Customer/List", "读客户清单"),
    ("/Customer/", "新建客户"),
    ("/Project/List", "读项目"),
    ("/Project/", "新建项目"),
    ("/DataDict/", "读数据字典"),
    ("/CodeFormat/", "取新单号"),
    ("/SellOrder/SaleSoTurnAdd", "挂销售合同"),
    ("/SellOrder/SaleSoTurn", "读销售合同"),
    ("/SaleSoCtrl/", "建销售合同"),
    ("/SellOrder/Edit", "建订单的表头"),
    ("/SellOrder/RapidInput", "录明细"),
    ("/SellOrder/QuickEditLine", "填编号与单价"),
    ("/SellOrder/DelLine", "删明细"),
    ("/SellOrder/List", "读订单"),
    ("/SellOrder/Line", "读明细"),
    ("/SellOrder/DtlFee", "录明细加工费"),
    ("/SellOrder/AddFJFee", "录附加费"),
    ("/SellOrder/EditFJFee", "录附加费"),
    ("/SellOrder/DelFJFee", "删附加费"),
    ("/SellOrder/FJFee", "读附加费"),
    ("/SellOrder/SizeQR", "尺寸确认"),
    ("/SellOrder/SOWip", "读工艺流程"),
    ("/SellOrder/SopWipsEdit", "改工艺流程"),
    ("/SellOrder/SopWipPass", "工艺确认"),
    ("/SellOrder/TaskLine", "读生产任务单的明细"),
    ("/SellOrder/JudgeSoRepeat", "审核前检查"),
    ("/SellOrder/AccountsCheck", "审核前检查"),
    ("/BillOperate/", "审核"),
    ("/ProduceTask/", "读生产任务单"),
)

_BLOCKED = ""


def step_of(path: str) -> str:
    """这一次请求是在做哪一步（给人看的几个字）；认不出回空串。"""
    path = str(path or "")
    best, name = "", ""
    for prefix, title in STEPS:
        if path.startswith(prefix) and len(prefix) > len(best):
            best, name = prefix, title
    return name


def timeout_said(path: str, seconds: float) -> str:
    """超时那一句：卡在哪一步、等了多久（只说原因，铁律 12）。"""
    step = step_of(path)
    waited = f"（等了 {int(round(seconds))} 秒）"
    return f"{step}时 ERP 没有回音{waited}。" if step else f"ERP 没有回音{waited}。"


def read_timeout(value) -> float:
    """`erp.timeout_s` 写的数 → 真用的秒数（不是数、出了 `TIMEOUT_RANGE_S` 用缺省）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return READ_TIMEOUT_S
    low, high = TIMEOUT_RANGE_S
    return float(value) if low <= float(value) <= high else READ_TIMEOUT_S


def _log(text: str) -> None:
    """记一行到 stderr（装出来的程序进运行记录）。只许是路径、用时与 ERP 回话的要点（`_gist`），
    绝不带交上去的参数（口令在登录那一步的参数里）。"""
    try:
        print(f"[erp] {text}", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - 记不下来不碍事
        pass


#: 出错时记进运行记录的那一段 ERP 回话最多几个字
GIST_CHARS = 300
_SCRIPT_RE = re.compile(r"(?is)<(script|style)\b.*?</\1\s*>")
_TAG_RE = re.compile(r"<[^>]+>")
#: ERP 说没成时原因写在哪一格（先后照 ERP 前端各处读的：`error`、`msg`、`message`、审核那几个的 `errmsg`）
_WHY_KEYS = ("error", "msg", "message", "Message", "errmsg")


def _gist(text) -> str:
    """ERP 回话的要点：去掉网页标签与脚本、并掉空白、截到 `GIST_CHARS` 字。

    2026-12-15 排查「写入时格式不符引起的录入失败」：ERP 回 500 错误页、回来的不是数据时，人只看到「ERP 回了 500。」
    「ERP 回来的不是数据。」，错误页里 ERP 自己写的那句原因（字段格式不对、字段太长……）哪儿都没留下，事后查不了。
    给人看的那一句不变（错误页多是英文的异常原文，铁律 6），要点只进运行记录。"""
    t = _SCRIPT_RE.sub(" ", str(text or ""))
    return " ".join(_TAG_RE.sub(" ", t).split())[:GIST_CHARS]


def _where(resp) -> str:
    try:
        return f"{resp.request.method} {resp.request.url.path}"
    except Exception:  # noqa: BLE001 - 手造的回话没有 request
        return ""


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
                 timeout: float = READ_TIMEOUT_S):
        if _BLOCKED and transport is None:
            raise ErpError(_BLOCKED, code="blocked")
        if not str(username or "").strip() or not password:
            raise ErpError("没有 ERP 账号或口令。", code="config")
        self.origin = origin_of(url)
        self.host = urlsplit(self.origin).hostname or ""
        self.username = str(username).strip()
        self._password = str(password)
        #: 连上之后每一次读写等多久（秒）；`waiting()` 里临时换短
        self.timeout_s = float(timeout)
        self._client = httpx.Client(base_url=self.origin, transport=transport, timeout=self._timeout(), trust_env=False,
                                    follow_redirects=False, headers={"User-Agent": _UA})
        self._logged_in = False

    def _timeout(self) -> httpx.Timeout:
        connect = min(CONNECT_TIMEOUT_S, self.timeout_s)
        return httpx.Timeout(self.timeout_s, connect=connect, pool=connect)

    @contextmanager
    def waiting(self, seconds: float):
        """这一段里每一次请求最多等 `seconds` 秒（界面线程上等着的那几次读用：不让窗为 ERP 卡几分钟）。
        只许换短，比会话本来等得久的不认。"""
        before = self.timeout_s
        try:
            self.timeout_s = min(before, max(1.0, float(seconds)))
        except (TypeError, ValueError):
            self.timeout_s = before
        try:
            yield self
        finally:
            self.timeout_s = before

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ErpSession":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ---- 登录 ----
    def _send(self, method: str, path: str, **kw) -> httpx.Response:
        began = time.monotonic()
        try:
            resp = self._client.request(method, path, timeout=self._timeout(), **kw)
        except (httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise ErpError(UNREACHABLE, code="network") from exc
        except httpx.TimeoutException as exc:
            took = time.monotonic() - began
            _log(f"{method} {path} 没有回音，等了 {took:.0f} 秒")
            raise ErpError(timeout_said(path, took), code="timeout") from exc
        except httpx.HTTPError as exc:
            raise ErpError(UNREACHABLE, code="network") from exc
        took = time.monotonic() - began
        if took >= SLOW_LOG_S:
            _log(f"{method} {path} 用了 {took:.0f} 秒")
        return resp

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
            _log(f"{method} {path} 回了 {resp.status_code}：{_gist(resp.text)}")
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
            _log(f"{_where(resp)} 回来的不是数据：{_gist(text)}")
            raise ErpError(NOT_DATA, code="data") from exc

    @staticmethod
    def _checked(data):
        """ERP 自己说没成（`success: false`）的，照它的原话抛出来。原因认 `_WHY_KEYS` 那几格
        （2026-12-15：原先只认 error / msg，ERP 写在 `message` 里的原因丢了，人只看到「ERP 说没成。」）；
        一格都没写的把整份回话的要点记进运行记录。"""
        if isinstance(data, dict) and data.get("success") is False:
            why = next((str(data[k]).strip() for k in _WHY_KEYS
                        if data.get(k) not in (None, "") and str(data[k]).strip()), "")
            if why:
                _log(f"ERP 说没成：{why[:GIST_CHARS]}")
            else:
                _log(f"ERP 说没成、没写原因：{_gist(json.dumps(data, ensure_ascii=False))}")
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
    """按本厂资料里的 ERP 地址、这台电脑上记着的这个人的 ERP 账号开一次会话（还没登录，第一次请求时登）。
    每一次请求等多久照本厂资料 `erp.timeout_s`（没写 = `READ_TIMEOUT_S`）。"""
    from bll.erp_api import account as erp_account
    from bll.erp_api.settings import order_settings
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
    return ErpSession(url, user, password, transport=transport, timeout=order_settings(prof)["timeout_s"])
