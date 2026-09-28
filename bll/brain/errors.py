# -*- coding: utf-8 -*-
"""明言大脑接口的失败：一律变成 `BrainError`（中文人话 + 一个 kind），界面只认它（2026-09-25 P8a）。

三条口径（与手机端「客户端会话纪律」一致，别改松）
--------------------------------------------------
1. **只有 401 算登录失效**（`needs_login`）。超时、连不上、502（服务器那边的账号服务不可达）
   一律不算——网络抖一下就让人重新登录，比不提醒更糟。
2. **服务器的 `detail` 只在它是非空字符串且带汉字时才透传**。服务器的约定是 detail 一律人话中文，
   但 FastAPI 自己的 422 给的是英文数组（契约里记着的已知例外），所以 422 **一律不透传**，
   其余状态码的 detail 不是中文也不透传——英文、异常类名、令牌只进日志（stderr），不上界面。
3. **3xx 当认不出的回应**：客户端不跟重定向（令牌在请求头里，跟过去等于把它送给别的主机），
   而一个本该回 JSON 的接口回了跳转，多半是网络被拦截或地址填错了。
4. **5xx 带中文 detail 一律透传**（2026-09-27 S7）：原先只有 502 透传、其余 5xx 一律换成
   「服务器出错了（状态码 N）」，于是上传录音时服务器那句 500「录音存盘失败，请联系管理员检查
   服务器磁盘空间与目录权限」被吞掉，人只看到一个状态码。英文的 500（Internal Server Error）照旧不透传。

kind 一览（页面按它决定摆「去设置登录」还是「重试」）
----------------------------------------------------
`no_session` / `expired`（要登录）、`blocked`（本进程断网：测试、自检、截图）、`not_configured`、
`bad_host`（地址不在授权名单）、`timeout`、`offline`、`forbidden`、`not_found`、`conflict`、
`invalid`、`server`、`bad_response`、`cancelled`（人按了停）、
`disk`（下载下来了但存不进本机缓存目录；或要上传的录音文件在本机读不了、上传途中变大变小了）、
`busy`（缓存里那份正被别的程序打开着，换不上新的）、
`unsupported`（资料的格式不在本机直接打开的白名单里，为安全没下载——重试没用）。

服务器的原话透传之前还要过 `present.plain()`（2026-09-25 复核 R3#7）：detail 是服务器那边写的，
带着 emoji 与 Markdown 就原样上了界面。

请求可能已经到了服务器（`maybe_sent`，2026-09-27 第二轮 S7 复核 #29）
----------------------------------------------------------------
没拿到回应的失败分两种：连都没连上（连接失败、连接超时、等连接池超时、协议不对、请求头都没发出去）
——服务器肯定什么都没收到；其余的（读超时、连接被对方重置、对方提前断开……）请求可能已经到了、
服务器可能已经照做了，只是回话丢了。`from_transport` 照异常种类把 `maybe_sent` 标准；
不经它、直接构造的 BrainError 缺省按「超时才算可能已发」（与改之前的判据一致）。
用处：新建一场的回话丢了时，只有「可能已发」才提醒「服务器可能已经建了一场空的记录」——
原先只看 kind 是不是 timeout，于是连接被重置那一路漏了这句，连接超时那一路又多说了这句。
"""

from __future__ import annotations

import re
import sys
from typing import Any, Optional

#: 带汉字才算人话（服务器的 detail 约定是中文整句；英文一律不上界面）
_HAN_RE = re.compile(r"[一-鿿]")

# ── 固定文案（spec §2.3；页面与测试共用一份） ────────────────────────────────
STANDALONE_MSG = ("这台机器现在是单机模式，没有登录公司账号。客户和会话记录存在明言大脑的服务器上"
                  "（手机端和电脑版共用），要先到设置页「账号与权限」登录公司账号。")
NO_SESSION_MSG = ("还没登录公司账号。客户和会话记录存在明言大脑的服务器上，"
                  "到设置页「账号与权限」登录后就能看。")
NO_SESSION_TOKEN_MSG = ("这台机器登录过公司账号，但凭证里没有明言大脑要用的会话令牌（可能是老版本登录的）。"
                        "到设置页「账号与权限」重新登录一次就好。")
BAD_HOST_MSG = ("明言大脑服务器地址不在授权名单里，为安全起见不会把登录凭证发过去。"
                "请联系管理员核对 config/brain.yaml 的 base_url。")
NOT_CONFIGURED_MSG = "还没有配置明言大脑服务器地址（config/brain.yaml 的 base_url），请联系管理员。"
#: base_url 写坏了（括号不配对、夹着 Tab、带账号密码……）：认不出是哪台主机，一次请求都不发
BAD_URL_MSG = ("明言大脑服务器地址写得不对，认不出是哪台主机（config/brain.yaml 的 base_url），"
               "请联系管理员核对。")
#: 下载时建缓存目录 / 开临时文件失败
DISK_MSG = "存不进本机缓存目录，请检查数据盘空间与权限。"
#: 上传录音时本机那个文件打不开 / 读不了（被删、被移走、被别的程序独占着；2026-09-27 S7）
FILE_READ_MSG = "读不了这个录音文件，请确认它还在、没被别的程序占着。"
#: 上传途中录音文件变大 / 变小了（还在录、还在下载或同步、被别的程序改写）：请求头里的长度已经定了，
#: 照读下去服务器收到的是半截或多出一截（2026-09-27 第二轮 S7 复核 #3）
FILE_GREW_MSG = "这个录音文件在上传途中变大了（可能还在录音、下载或同步），等它写完再传。"
FILE_SHRANK_MSG = "这个录音文件在上传途中变小了（可能被别的程序改写了），确认文件完好后再传。"
TIMEOUT_MSG = "明言大脑服务器太久没有回应，请稍后重试。"
EXPIRED_MSG = "明言大脑那边说登录已经过期了。请到设置页「账号与权限」重新登录一次。"
FORBIDDEN_MSG = "这个账号没有权限做这件事。"
NOT_FOUND_MSG = "要找的记录不存在，可能已经被删掉了。"
CONFLICT_MSG = "服务器现在不能做这件事（这条记录的状态不允许），请刷新后再试。"
INVALID_MSG = "提交的内容格式不对，服务器没收下。请重试；反复出现请联系管理员。"
TOO_LARGE_MSG = "录音文件太大，服务器没收下。"
BAD_RESPONSE_MSG = "明言大脑服务器返回的内容认不出来（可能是网络被拦截，或服务器地址填错了）。"
CANCELLED_MSG = "已停下来了。"
FALLBACK_MSG = "取明言大脑的数据时出错了，请重试；反复出现请联系管理员。"


def offline_msg(host: str) -> str:
    return f"连不上明言大脑服务器（{host or '未提供'}），请检查网络后重试。"


def server_msg(status: int) -> str:
    return f"明言大脑服务器出错了（状态码 {status}），请稍后重试；反复出现请联系管理员。"


def refused_msg(status: int) -> str:
    return f"明言大脑服务器没接这次请求（状态码 {status}），请稍后重试；反复出现请联系管理员。"


class BrainError(Exception):
    """一次失败。`message` 是可以直接上界面的中文；`detail` 是服务器原话（已判过是中文才留）；
    `maybe_sent`：没拿到回应时，请求可能已经到了服务器（见文件头；不给就按「超时才算」）。"""

    def __init__(self, kind: str, message: str, *, status: int = 0, detail: str = "",
                 maybe_sent: Optional[bool] = None) -> None:
        super().__init__(message)
        self.kind = str(kind or "server")
        self.message = str(message or FALLBACK_MSG)
        self.status = int(status or 0)
        self.detail = str(detail or "")
        self.maybe_sent = (self.kind == "timeout") if maybe_sent is None else bool(maybe_sent)

    @property
    def needs_login(self) -> bool:
        """要不要把人指去设置页登录。**只有没会话与 401**，超时与 502 都不算。"""
        return self.kind in ("no_session", "expired")

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"BrainError(kind={self.kind!r}, status={self.status}, message={self.message!r})"


def _log(msg: str) -> None:
    print(f"[brain] {msg}", file=sys.stderr, flush=True)


def busy_msg(what: str) -> str:
    """缓存里那份正被播放器 / 看图程序开着，新下的换不上去。"""
    return f"这份{what or '文件'}正被别的程序打开着，关掉再点。"


def chinese_detail(value: Any) -> str:
    """服务器 detail → 能上界面的那句；不是非空字符串、或一个汉字都没有 → 空串。

    先过 `present.plain()` 剥掉 emoji 与 Markdown 记号（文字与数字一个不动），剥完再判有没有汉字。
    """
    if not isinstance(value, str):
        return ""
    from bll.brain.present import plain   # 放函数里：present 不依赖本模块，这里也不在导入时拉它

    text = plain(value.strip())
    return text if text and _HAN_RE.search(text) else ""


def _detail_of(resp: Any) -> str:
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001 - 不是 JSON 就当没给原因
        return ""
    return chinese_detail(data.get("detail")) if isinstance(data, dict) else ""


def bad_response(why: str = "") -> BrainError:
    """回来的东西认不出（不是 JSON、形状不对、是个跳转）。原因只进日志。"""
    if why:
        _log(f"认不出的回应：{why}")
    return BrainError("bad_response", BAD_RESPONSE_MSG)


def from_response(resp: Any) -> BrainError:
    """一个非 2xx 的回应 → BrainError。映射表见 spec §2.3（文件头也写了三条口径）。"""
    status = int(getattr(resp, "status_code", 0) or 0)
    if 300 <= status < 400:
        location = ""
        try:
            location = str(resp.headers.get("location", ""))
        except Exception:  # noqa: BLE001
            pass
        err = bad_response(f"状态码 {status}，要跳到 {location or '未提供'}，没跟")
        err.status = status
        return err
    if status == 422:
        # FastAPI 的英文校验数组：一个字都不透传
        _log("422：服务器没收下请求体（英文校验信息只进日志，不上界面）")
        return BrainError("invalid", INVALID_MSG, status=status)
    detail = _detail_of(resp)
    if detail:
        _log(f"服务器回 {status}：{detail}")
    else:
        _log(f"服务器回 {status}（没有可上界面的中文原因）")
    if status == 401:
        return BrainError("expired", EXPIRED_MSG, status=status, detail=detail)
    if status == 403:
        return BrainError("forbidden", detail or FORBIDDEN_MSG, status=status, detail=detail)
    if status == 404:
        return BrainError("not_found", detail or NOT_FOUND_MSG, status=status, detail=detail)
    if status == 409:
        return BrainError("conflict", detail or CONFLICT_MSG, status=status, detail=detail)
    if status == 413:
        return BrainError("invalid", detail or TOO_LARGE_MSG, status=status, detail=detail)
    if status == 400:
        return BrainError("invalid", detail or INVALID_MSG, status=status, detail=detail)
    if status >= 500:
        # 502（账号服务不可达）、500（录音存盘失败）……服务器的中文原话都透传（口径 4）
        return BrainError("server", detail or server_msg(status), status=status, detail=detail)
    if 400 <= status < 500:
        return BrainError("server", detail or refused_msg(status), status=status, detail=detail)
    return bad_response(f"意外的状态码 {status}")


def from_transport(exc: BaseException, host: str = "") -> BrainError:
    """连接层失败（没拿到任何回应）→ BrainError。超时单独一种，其余都是「连不上」。

    `maybe_sent` 照异常种类标（文件头那一节）：连接失败 / 连接超时 / 等连接池超时 / 协议不对 /
    请求头都没发出去 = 服务器肯定没收到；其余的请求可能已经到了。
    """
    try:
        import httpx

        is_timeout = isinstance(exc, httpx.TimeoutException)
        never_sent = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout,
                                      httpx.UnsupportedProtocol, httpx.LocalProtocolError))
    except ImportError:  # pragma: no cover - httpx 是必装依赖
        is_timeout, never_sent = False, False
    _log(f"请求没拿到回应（{host or '未提供'}）：{type(exc).__name__}: {exc}")
    if is_timeout:
        return BrainError("timeout", TIMEOUT_MSG, maybe_sent=not never_sent)
    return BrainError("offline", offline_msg(host), maybe_sent=not never_sent)
