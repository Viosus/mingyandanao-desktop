# -*- coding: utf-8 -*-
"""明言大脑（手机版服务器）HTTP 客户端 + 全局断网开关（2026-09-25 P8a）。

每个方法对着真仓库核过路径、参数、请求体与响应形状
（`D:\\明之言明言大脑（销售用app）\\server\\routers\\customers.py` / `meetings.py` / `audio_play.py` /
`attachments.py` 与 `shared/contract.md`，服务端 v0.12.1）。失败一律抛 `BrainError`。

安全口径（别改松）
------------------
- 令牌只放请求头 `X-Token`，**绝不拼进 URL 当 `?token=`**（服务器虽然认 `?token=`，
  但 URL 会进日志与历史记录）；令牌也绝不进日志与界面；
- `trust_env=False`：Windows 系统代理（含安全软件的静默代理）会劫走请求，公司在 GlassApp 上踩过；
- `follow_redirects=False`：跟着跳转走等于把请求头里的令牌送给跳转目标；3xx 当认不出的回应；
- `from_login()` 先查三样再建客户端，**前三样任一不过一次请求都不发**：
  本进程断网了 → 地址没配（或写坏了，认不出主机）→ 主机不在授权名单（`auth_provision.base_url_allowed`，
  与登录口令同一份代码级白名单）→ 最后才看有没有会话；
- 补充资料下下来要交给系统程序打开：**落盘后缀只认白名单**（`cache.attachment_ext`），回来一张网页
  一律拒收，缓存命中与下完都按服务器登记的大小 / sha256 核对（2026-09-25 复核 R1#4 / R3#1）。

上传录音、重新生成复盘、团队共享（2026-09-27 第二轮 S7 / P8b）
--------------------------------------------------------------
- `create_meeting` 的请求体**恒带 `mode`**：服务器缺 mode 时按 realtime（现场实时录音）建，
  而导入的录音要的是 `imported`；
- `upload_audio` 发多部分表单：文件那一格叫 `file`、另一格 `chunk_seq`（导入件整份只发 seq 0，
  同 seq 重传是原子覆盖，所以重试安全）。文件套一层 `_CancellableReader`：读一块之前先问「停不停」，
  每过 1 MiB 报一次进度；`fileno` / `seek` / `tell` 原样透传，httpx 靠它们事先算出 Content-Length，
  不会退成分块传输。**读出来的字节数钉死在那个长度上**：文件在上传途中变大 / 变小（还在录、还在同步）
  当场抛 `disk` 说清楚——原先照读到底，h11 抛自己的 LocalProtocolError，httpx 不翻译，
  一路冒到任务那一层变成一句笼统的「出错了」，服务器上那场空记录也没人收拾（第二轮 S7 复核 #3）；
- **停止 / 退出要能打断卡住的那一次发送**（第二轮 S7 复核 #4 / #5）：只在读下一块之前看「停不停」不够——
  网络卡住时一次 `send` 要等到写超时（`upload_s`，缺省 600 秒）才回来，请求体发完之后等回话也是这么长，
  这期间读文件那一层根本没被问到。所以上传在跑时另起一个守望线程，每 0.2 秒看一次「停不停」，
  一旦要停就关掉连接池（`self._transport.close()`，正在收发的那个 socket 当场报错），约一秒内停下；
  客户端照常能用（下一次请求另开连接，清理那场空记录要用）。自己停的一律按 `cancelled` 报，
  不管 httpx 先报的是写失败、读失败还是超时；
- 上传用 `timeout.upload_s`、重新生成用 `timeout.rerun_s`（各自按请求给，别的请求仍是 `read_s`）；
- `rerun_debrief` 服务器在请求里同步跑模型，**失败也回 200**（带 status=failed 与原因）——这里不看
  status 原样交回去，由页面判；
- 团队共享（archive）只有运营管理账号能读（别人 403），列表 limit 最多 200（`ARCHIVE_LIMIT_MAX`，
  不是会话记录的 500）。

断网开关
--------
`block_network(原因)` 之后 `from_login()` 一律抛 `BrainError("blocked", 原因)`。
测试（conftest 的 autouse 夹具）、`--selftest`、`--shots` 用它保证不打网。
**只挡 `from_login()` 这条路**：测试直接 `BrainClient(..., transport=MockTransport(...))` 照常能用。
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from bll.brain import cache
from bll.brain.errors import BrainError, bad_response, busy_msg, from_response, from_transport
from bll.brain.errors import (
    BAD_HOST_MSG,
    BAD_URL_MSG,
    CANCELLED_MSG,
    DISK_MSG,
    FILE_GREW_MSG,
    FILE_READ_MSG,
    FILE_SHRANK_MSG,
    NOT_CONFIGURED_MSG,
)
from bll.brain.models import (
    ArchiveDetail,
    ArchivePage,
    Attachment,
    Card,
    Customer,
    CustomerPage,
    Me,
    MeetingDetail,
    MeetingPage,
    PhoneHit,
    Recap,
    Segment,
)
from bll.brain.settings import ARCHIVE_LIMIT_MAX, MEETINGS_LIMIT_MAX, BrainSettings, load_settings

# MEETINGS_LIMIT_MAX（= 500）：服务器会话记录列表一次最多给几条（复核 C1/C20）。页面算 limit 时从这里取
# （`from bll.brain.client import MEETINGS_LIMIT_MAX`）；唯一真值写在 settings.py（那边的上限表也用它），
# 这里是同一个对象的转手，不另写一个 500。ARCHIVE_LIMIT_MAX（= 200，团队共享列表）同理。

#: 本进程断网的原因；空串 = 没断
_BLOCKED = ""

#: patch_meeting 里「这一格没给」的哨兵（与「给了 None = 清掉」区分开）
_UNSET: Any = object()

#: 下载 / 上传时每攒这么多字节报一次进度
_PROGRESS_STEP = 1024 * 1024
#: 上传在跑时，守望线程隔多少秒看一次「停不停」（停下来的延迟就是这么长）
_STOP_POLL_S = 0.2

#: 按电话查重：归一化后至少这么多位才发请求（与服务器 phone_norm.MIN_DIGITS 一致）
PHONE_MIN_DIGITS = 6
_NON_DIGIT = re.compile(r"\D+")

PHONE_TOO_SHORT = "电话号码不到 6 位数字。"          # 2026-09-28 铁律 12：只说原因，不接「请提供…」
NOTHING_TO_SAVE = "没有改动，不用保存。"
AUDIO_FORMAT_UNKNOWN = "认不出这段录音的格式"
#: 补充资料的格式不在白名单里（见 cache.py 文件头）：不下，不让系统拿别的程序去「打开」它
UNSAFE_FILE_TYPE = "这种格式不在电脑上直接打开，为安全没下载。"   # 铁律 12：不接「可以回手机上看」
#: 该是资料的地方回来一张网页（门户页、登录页、网络被劫持）：绝不当资料存进缓存
GOT_A_WEB_PAGE = "服务器回来的不是这份资料，而是一张网页（可能是网络被拦截了），没存到本机。"
#: 下下来的和服务器登记的大小 / 校验值对不上（连下两次都这样）
CHECKSUM_MISMATCH = "下载下来的和服务器登记的对不上（校验没过），没存到本机。"
#: 营业执照（契约 v0.31）：本机那份读不了
LICENSE_FILE_UNREADABLE = "读不了这份营业执照文件，看看是不是被别的程序占着。"
#: 传上去时按后缀给的类型（服务器按文件头判，这里只是给对方一个像样的 Content-Type）
_LICENSE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}


def disposition_name(header: str) -> str:
    """Content-Disposition → 文件名：优先 RFC5987 `filename*=UTF-8''…`（中文名），其次 `filename="…"`；
    去掉路径与 Windows 文件名里不许的字符；都没有回空串。"""
    from urllib.parse import unquote

    text = str(header or "")
    m = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", text, re.IGNORECASE)
    name = unquote(m.group(1).strip().strip('"')) if m else ""
    if not name:
        m = re.search(r'filename\s*=\s*"([^"]*)"', text, re.IGNORECASE)
        name = m.group(1) if m else ""
    name = re.split(r"[\\/]", name)[-1]
    return re.sub(r'[:*?"<>|\r\n\t]+', "", name).strip(" .")


#: 下载校验没过时最多下几次
_DOWNLOAD_ATTEMPTS = 2
#: 缓存里那份被别的程序开着、换不上时，另起名字最多试几个
_ALT_NAME_TRIES = 8
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def block_network(reason: str) -> None:
    """本进程不许再连明言大脑服务器（测试、自检、截图）。原因会原样出现在页面上。"""
    global _BLOCKED
    _BLOCKED = str(reason or "").strip() or "这里不连明言大脑服务器。"


def unblock_network() -> None:
    global _BLOCKED
    _BLOCKED = ""


def network_blocked() -> str:
    """断网的原因；没断返回空串。"""
    return _BLOCKED


def normalize_phone(raw: Any) -> str:
    """号码归一化（与服务器 `phone_norm.normalize_phone` 同口径）：只留数字，`86`+11 位手机号去掉 86。"""
    digits = _NON_DIGIT.sub("", str(raw or ""))
    rest = digits[2:]
    if digits.startswith("86") and len(rest) == 11 and rest.startswith("1"):
        return rest
    return digits


def _log(msg: str) -> None:
    print(f"[brain.client] {msg}", file=sys.stderr, flush=True)


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(str(url or "")).hostname or ""
    except ValueError:
        return ""


def _url_is_usable(url: str) -> bool:
    """base_url 能不能当成一台主机的地址用（2026-09-25 复核 R3#8）。

    写坏的地址原先一路抛到页面上：`http://[::1` 让授权名单那一步抛 ValueError，
    夹着 Tab 的让 httpx 抛 InvalidURL——都是英文异常，没有一句人话。这里先判：
    不许有空白与控制字符（`urlsplit` 会**悄悄删掉** Tab 再解析，判出来的主机与 httpx 真连的不一样）、
    不许带账号密码（`user@host` 这种写法就是拿来骗人看错主机的）、协议只认 http / https、
    主机与端口都得解析得出来。
    """
    from urllib.parse import urlsplit

    text = str(url or "")
    if not text or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return False
    try:
        parts = urlsplit(text)
        _port = parts.port
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https") or not host or "@" in parts.netloc:
        return False
    try:
        httpx.URL(text)
    except (httpx.InvalidURL, ValueError, TypeError):
        return False
    return True


def _hex64(value: Any) -> str:
    """服务器给的 sha256 → 小写 64 位十六进制；不像就当没给（空串）。"""
    text = str(value or "").strip().lower()
    return text if _HEX64.match(text) else ""


def _size(value: Any) -> Optional[int]:
    """服务器给的字节数 → 非负整数；布尔、负数、不是整数都当没给。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return int(value)


def _version() -> str:
    try:
        from bll.version import VERSION

        return str(VERSION)
    except Exception:  # noqa: BLE001
        return "unknown"


class BrainClient:
    """一个会话一个客户端（线程里建、线程里用、用完关）。可当上下文管理器用。"""

    def __init__(self, base_url: str, token: str, settings: Optional[BrainSettings] = None, *,
                 username: str = "", transport: Optional[httpx.BaseTransport] = None) -> None:
        self.settings = settings if settings is not None else load_settings()
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.username = str(username or "")
        self.host = _host_of(self.base_url)
        headers = {"X-Token": str(token or ""),
                   "User-Agent": f"MingYanBrainDesktop/{_version()}",
                   "Accept": "application/json"}
        # 自己握着传输层（= httpx 不给 transport 时自己建的那一个：trust_env=False、其余缺省）：
        # 上传时要从守望线程里关它的连接池，把卡在一次发送上的上传打断（见文件头）
        self._transport: httpx.BaseTransport = (
            transport if transport is not None else httpx.HTTPTransport(trust_env=False))
        self._http = httpx.Client(
            base_url=self.base_url, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(self.settings.read_s, connect=self.settings.connect_s),
            headers=headers, transport=self._transport)

    # ------------------------------------------------------------------ 建 / 关

    @classmethod
    def from_login(cls, *, transport: Optional[httpx.BaseTransport] = None,
                   settings: Optional[BrainSettings] = None) -> "BrainClient":
        """按本机登录状态建一个客户端。检查顺序见文件头；前三样不过，一次请求都不发。"""
        if transport is None and _BLOCKED:
            raise BrainError("blocked", _BLOCKED)
        s = settings if settings is not None else load_settings()
        base = s.base_url
        if not base or base.upper().startswith("TODO"):
            raise BrainError("not_configured", NOT_CONFIGURED_MSG)
        if not _url_is_usable(base):
            _log("服务器地址写坏了，认不出主机，不发凭证（base_url 原文只看配置文件，不进日志）")
            raise BrainError("not_configured", BAD_URL_MSG)
        from bll.auth.auth_provision import base_url_allowed

        try:
            allowed = base_url_allowed(base)
        except ValueError:                 # 授权名单那一步自己解析不了：当不在名单里
            allowed = False
        if not allowed:
            _log(f"服务器地址不在授权名单里，不发凭证：{_host_of(base) or '认不出主机'}")
            raise BrainError("bad_host", BAD_HOST_MSG)
        from bll.brain.session import current_session

        token, username, why = current_session()
        if not token:
            raise BrainError("no_session", why)
        return cls(base, token, s, username=username, transport=transport)

    def close(self) -> None:
        try:
            self._http.close()
        except Exception:  # noqa: BLE001 - 关不掉也不该让调用方失败
            pass

    def __enter__(self) -> "BrainClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------------ 公共请求

    def _send(self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None,
              body: Any = _UNSET, files: Optional[Dict[str, Any]] = None,
              data: Optional[Dict[str, Any]] = None,
              timeout: Optional[float] = None) -> httpx.Response:
        """发一次请求。`files` / `data` 给了就是多部分表单（此时绝不再带 JSON 体）；
        `timeout` 是这一次的秒数（上传、重新生成各有各的），连接那一段仍按 `connect_s`。"""
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        kwargs: Dict[str, Any] = {"params": clean or None}
        if files is not None or data is not None:
            if files is not None:
                kwargs["files"] = files
            if data is not None:
                kwargs["data"] = data
        elif body is not _UNSET:
            kwargs["json"] = body
        if timeout is not None:
            kwargs["timeout"] = httpx.Timeout(float(timeout), connect=self.settings.connect_s)
        try:
            resp = self._http.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            raise from_transport(exc, self.host) from None
        except httpx.HTTPError as exc:
            _log(f"{method} {path} 没发出去：{type(exc).__name__}")
            raise bad_response("请求没能发出去") from None
        if not (200 <= resp.status_code < 300):
            raise from_response(resp)
        return resp

    def _json(self, method: str, path: str, **kw: Any) -> Dict[str, Any]:
        resp = self._send(method, path, **kw)
        try:
            data = resp.json()
        except ValueError:
            raise bad_response(f"{method} {path} 回的不是 JSON"
                               f"（{resp.headers.get('content-type', '未提供')}）") from None
        if not isinstance(data, dict):
            raise bad_response(f"{method} {path} 回的 JSON 不是对象")
        return data

    @staticmethod
    def _need_list(data: Dict[str, Any], key: str, where: str) -> None:
        if not isinstance(data.get(key), list):
            raise bad_response(f"{where} 回的形状不对：没有 {key} 列表")

    # ------------------------------------------------------------------ 我

    def me(self) -> Me:
        """`GET /api/me`。"""
        return Me.from_api(self._json("GET", "/api/me"))

    # ------------------------------------------------------------------ 客户

    def list_customers(self, q: str = "", limit: Optional[int] = None,
                       offset: int = 0) -> CustomerPage:
        """`GET /api/customers?q=&limit=&offset=`：q 同时搜名称、简称、联系人姓名与电话。"""
        params = {"limit": int(limit or self.settings.customer_page_size), "offset": int(offset)}
        text = str(q or "").strip()
        if text:
            params["q"] = text
        data = self._json("GET", "/api/customers", params=params)
        self._need_list(data, "items", "客户列表")
        return CustomerPage.from_api(data)

    def get_customer(self, cid: int) -> Customer:
        """`GET /api/customers/{cid}`（别人名下的一律 404）。"""
        return Customer.from_api(self._json("GET", f"/api/customers/{int(cid)}"))

    def create_customer(self, payload: Dict[str, Any]) -> Customer:
        """`POST /api/customers`。联系人上的 id 一律去掉（新客户没有旧联系人可对应）。"""
        body = copy.deepcopy(dict(payload or {}))
        contacts = body.get("contacts")
        if isinstance(contacts, list):
            body["contacts"] = [{k: v for k, v in c.items() if k != "id"}
                                for c in contacts if isinstance(c, dict)]
        return Customer.from_api(self._json("POST", "/api/customers", body=body))

    def update_customer(self, cid: int, patch: Dict[str, Any]) -> Customer:
        """`PATCH /api/customers/{cid}`：只发改了的字段；contacts 一出现就是全量清单。

        空的改动不发请求（发了服务器也只会刷一下改动时间，让别处误以为这边改过）。
        """
        body = dict(patch or {})
        if not body:
            raise BrainError("invalid", NOTHING_TO_SAVE)
        return Customer.from_api(self._json("PATCH", f"/api/customers/{int(cid)}", body=body))

    def delete_customer(self, cid: int) -> None:
        """`DELETE /api/customers/{cid}`（服务器软删，挂在它名下的记录还在）。"""
        self._json("DELETE", f"/api/customers/{int(cid)}")

    def customer_recap(self, cid: int, meetings: Optional[int] = None) -> Recap:
        """`GET /api/customers/{cid}/recap?meetings=`：不给场数就用配置的，配置是 null 就让服务器定。"""
        n = meetings if meetings is not None else self.settings.recap_meetings
        params = {"meetings": int(n)} if n is not None else None
        return Recap.from_api(self._json("GET", f"/api/customers/{int(cid)}/recap", params=params))

    def lookup_by_phone(self, phone: str, limit: int = 20) -> List[PhoneHit]:
        """`GET /api/customers/lookup?phone=&limit=`：按电话查联系人（只见自己名下）。

        归一化后不足 6 位直接说清、**不发请求**（服务器也会 400，没必要打一次网）。
        """
        norm = normalize_phone(phone)
        if len(norm) < PHONE_MIN_DIGITS:
            raise BrainError("invalid", PHONE_TOO_SHORT)
        data = self._json("GET", "/api/customers/lookup",
                          params={"phone": norm, "limit": int(limit)})
        self._need_list(data, "items", "按电话查联系人")
        return [PhoneHit.from_api(x) for x in data["items"] if isinstance(x, dict)]

    # ------------------------------------------------------------------ 营业执照与开票申请单（契约 v0.31）

    def upload_license(self, cid: int, path: Any, *, file_name: str = "") -> Customer:
        """`PUT /api/customers/{cid}/license`：一家一份，换了覆盖。JPG / PNG / PDF 由服务器按文件头判
        （不是这三种回 400「营业执照只收 JPG、PNG 图片或 PDF」，原句照说）。返回改后的客户（带 license）。
        `file_name` 给了就用它当服务器上记的原名（网页版的临时文件名不是人认得的那个）。"""
        p = Path(str(path))
        try:
            data = p.read_bytes()
        except OSError as exc:
            _log(f"要传的营业执照文件打不开：{type(exc).__name__}")
            raise BrainError("disk", LICENSE_FILE_UNREADABLE) from None
        mime = _LICENSE_MIME.get(p.suffix.lower(), "application/octet-stream")
        name = Path(str(file_name or "")).name or p.name or "营业执照"
        return Customer.from_api(self._json("PUT", f"/api/customers/{int(cid)}/license",
                                            files={"file": (name, data, mime)},
                                            timeout=self.settings.upload_s))

    def delete_license(self, cid: int) -> Customer:
        """`DELETE /api/customers/{cid}/license`（没有也成）→ 改后的客户（license 为 None）。"""
        return Customer.from_api(self._json("DELETE", f"/api/customers/{int(cid)}/license"))

    def read_license(self, cid: int) -> Dict[str, Any]:
        """`POST /api/customers/{cid}/license/read`：从已存的执照读出名称 / 统一社会信用代码 / 住所
        （契约 license_read，只给建议、不落库）。看图模型慢，按「重新生成复盘」那个等法。"""
        return self._json("POST", f"/api/customers/{int(cid)}/license/read", body={},
                          timeout=self.settings.rerun_s)

    def download_license(self, cid: int, username: str = "", *, file_name: str = "",
                         cancel: Optional[Callable[[], bool]] = None,
                         progress: Optional[Callable[[str], None]] = None) -> Path:
        """`GET /api/customers/{cid}/license` → 本机缓存（同补充资料那个目录），交给系统程序打开。
        后缀只认白名单（图片 / PDF），回来一张网页一律拒收（同 `download_attachment`）。每次都重下（换过就变了）。"""
        directory = cache.attachment_dir(username or self.username)

        def name_for(resp: httpx.Response) -> str:
            ctype = resp.headers.get("content-type", "")
            if cache.is_html(ctype):
                raise BrainError("bad_response", GOT_A_WEB_PAGE)
            ext = cache.attachment_ext(file_name, None, None, ctype)
            if not ext:
                raise BrainError("unsupported", UNSAFE_FILE_TYPE)
            stem = cache.safe_name(Path(str(file_name or "")).stem, fallback="营业执照", limit=40)
            return f"license_{int(cid)}_{stem}.{ext}"

        dest = self._download(f"/api/customers/{int(cid)}/license", directory, name_for,
                              cancel=cancel, progress=progress, what="营业执照")
        cache.mark_from_internet(dest)
        return dest

    def invoice_request_draft(self, cid: int) -> Dict[str, Any]:
        """`GET /api/customers/{cid}/invoice_request`：开票申请单预检（契约 invoice_request_draft：购买方五格、
        没填的格、提醒、申请人 / 日期、单位候选、最多几行）。"""
        data = self._json("GET", f"/api/customers/{int(cid)}/invoice_request")
        if not isinstance(data.get("buyer"), dict):
            raise bad_response("开票申请预检回的形状不对：没有 buyer")
        return data

    def invoice_request_xlsx(self, cid: int, body: Dict[str, Any]) -> Tuple[bytes, str]:
        """`POST /api/customers/{cid}/invoice_request.xlsx`：按填的明细出开票申请单（数字服务器算、写值）。
        回 (文件内容, 服务器给的文件名「<YYMMDD><抬头>开票申请.xlsx」)；请求体坏的 400 原句照说。"""
        resp = self._send("POST", f"/api/customers/{int(cid)}/invoice_request.xlsx", body=dict(body or {}),
                          timeout=self.settings.rerun_s)
        if cache.is_html(resp.headers.get("content-type", "")):
            raise BrainError("bad_response", GOT_A_WEB_PAGE)
        name = disposition_name(resp.headers.get("content-disposition", "")) or f"开票申请_{int(cid)}.xlsx"
        return resp.content, name

    # ------------------------------------------------------------------ 会话记录（服务器叫 meeting）

    def list_meetings(self, customer_id: Optional[int] = None, limit: Optional[int] = None,
                      offset: int = 0) -> MeetingPage:
        """`GET /api/meetings?customer_id=&limit=&offset=`：一律只见自己录的（admin 也一样）。

        limit 夹到 [1, `MEETINGS_LIMIT_MAX`]、offset 不许为负（2026-09-25 复核 C1/C20）：服务器超了就回
        400「limit 须为 1 到 500 之间的整数」——攒过 500 场之后页面的安静重取与整段重取原先每次都撞上，
        刷新、轮询、写后重取全部失败，英文参数名还跟着上了界面。**夹住只是兜底**：回来的条数可能比要的少，
        页面要自己按 total 分段取（`MEETINGS_LIMIT_MAX` 就是给页面算这个用的）。
        """
        want = int(limit or self.settings.meeting_page_size)
        lim = max(1, min(MEETINGS_LIMIT_MAX, want))
        if lim != want:
            _log(f"会话记录列表要 {want} 条，超出服务器的 1～{MEETINGS_LIMIT_MAX}，按 {lim} 条取")
        params = {"limit": lim, "offset": max(0, int(offset or 0)),
                  "customer_id": int(customer_id) if customer_id is not None else None}
        data = self._json("GET", "/api/meetings", params=params)
        self._need_list(data, "items", "会话记录列表")
        return MeetingPage.from_api(data)

    def get_meeting(self, mid: int, *, timeout: Optional[float] = None) -> MeetingDetail:
        """`GET /api/meetings/{mid}`（全量）。`timeout` 给了就按它等读回话（上传失败后的清理只等 10 秒；
        连接那一段仍按 `connect_s`）。"""
        return MeetingDetail.from_api(self._json("GET", f"/api/meetings/{int(mid)}",
                                                 timeout=timeout))

    def get_transcript(self, mid: int) -> List[Segment]:
        """`GET /api/meetings/{mid}/transcript` → segments（seq 升序）。"""
        data = self._json("GET", f"/api/meetings/{int(mid)}/transcript")
        self._need_list(data, "segments", "转写")
        return [Segment.from_api(x) for x in data["segments"] if isinstance(x, dict)]

    def minutes_text(self, mid: int) -> str:
        """`GET /api/meetings/{mid}/minutes.md` → Markdown 原文（上界面前页面要过 present.plain）。"""
        resp = self._send("GET", f"/api/meetings/{int(mid)}/minutes.md")
        ctype = str(resp.headers.get("content-type", "")).lower()
        if ctype and not (ctype.startswith("text/") and "html" not in ctype):
            raise bad_response(f"纪要回的不是文字（{ctype}）")
        return resp.text

    def client_minutes_text(self, mid: int) -> str:
        """对客纪要（手机销售仓契约 v0.30）：`GET /api/meetings/{mid}/client_minutes.md` → Markdown 原文。
        服务端确定性拼、只带客户能确认的；还没生成过回 409「这条记录还没有对客纪要…」（照原话交给页面）。"""
        resp = self._send("GET", f"/api/meetings/{int(mid)}/client_minutes.md")
        ctype = str(resp.headers.get("content-type", "")).lower()
        if ctype and not (ctype.startswith("text/") and "html" not in ctype):
            raise bad_response(f"对客纪要回的不是文字（{ctype}）")
        return resp.text

    def ensure_ppt(self, mid: int) -> bool:
        """这一场有没有生成过汇报 PPT（v0.30 `GET /ppt`）；没有就让服务端生成一份（`POST /ppt`，一次模型调用、十几秒）。
        返回这一次是不是新生成的。"""
        got = self._json("GET", f"/api/meetings/{int(mid)}/ppt")
        if isinstance(got, dict) and got.get("plan"):
            return False
        # 一次模型调用，与「重新生成复盘」同一个等法（brain.yaml 的 rerun_s）
        self._json("POST", f"/api/meetings/{int(mid)}/ppt", body={}, timeout=self.settings.rerun_s)
        return True

    def download_ppt(self, mid: int, username: str = "", *,
                     cancel: Optional[Callable[[], bool]] = None,
                     progress: Optional[Callable[[str], None]] = None) -> Path:
        """汇报 PPT：没生成过先生成，再 `GET /api/meetings/{mid}/minutes.pptx` 下到本机缓存（同补充资料那个目录），
        交给电脑上的 PowerPoint / WPS 打开。每次都重下（重新生成之后内容会变）。"""
        self.ensure_ppt(mid)
        directory = cache.attachment_dir(username or self.username)

        def name_for(resp: httpx.Response) -> str:
            if cache.is_html(resp.headers.get("content-type", "")):
                raise BrainError("bad_response", GOT_A_WEB_PAGE)
            return f"{int(mid)}_汇报.pptx"

        dest = self._download(f"/api/meetings/{int(mid)}/minutes.pptx", directory, name_for,
                              cancel=cancel, progress=progress, what="PPT")
        cache.mark_from_internet(dest)
        cache.prune(directory, self.settings.attachment_cache_max_mb, keep=[dest])
        return dest

    def patch_meeting(self, mid: int, *, customer_id: Any = _UNSET, contact_id: Any = _UNSET,
                      visit_purpose: Any = _UNSET, conversation_kind: Any = _UNSET,
                      title: Any = _UNSET, tags: Any = _UNSET) -> MeetingDetail:
        """`PATCH /api/meetings/{mid}`：**只发给了的键**；显式给 None 就发 null（= 解除 / 清掉）。

        - customer_id=None 解除关联；只换客户不给联系人时，服务器会把不属于新客户的联系人置空；
        - visit_purpose / conversation_kind=None 清除（性质清除 = 交回 AI 判定）；
        - title / tags=None 清掉手改、回落 AI 生成的；tags=[] 是明确清空。
        改目的 / 性质不会自动重算复盘。
        """
        body: Dict[str, Any] = {}
        for key, val in (("customer_id", customer_id), ("contact_id", contact_id),
                         ("visit_purpose", visit_purpose),
                         ("conversation_kind", conversation_kind), ("title", title),
                         ("tags", tags)):
            if val is not _UNSET:
                body[key] = list(val) if isinstance(val, (list, tuple)) else val
        if not body:
            raise BrainError("invalid", NOTHING_TO_SAVE)
        return MeetingDetail.from_api(self._json("PATCH", f"/api/meetings/{int(mid)}", body=body))

    def set_share(self, mid: int, shared: bool) -> MeetingDetail:
        """`POST /api/meetings/{mid}/share {shared}`：共享给运营 / 撤回共享。只存手机的场服务器 400。"""
        return MeetingDetail.from_api(self._json("POST", f"/api/meetings/{int(mid)}/share",
                                                 body={"shared": bool(shared)}))

    def delete_meeting(self, mid: int, *, timeout: Optional[float] = None) -> None:
        """`DELETE /api/meetings/{mid}`：录音原件真删，转写与复盘留着。已共享的服务器 409（原话照说）。
        `timeout` 给了就按它等读回话（上传失败 / 退出时清理那一场只等 10 秒；连接那一段仍按 `connect_s`）。
        删掉的 / 看不见的场服务器回 404（`not_found`）。"""
        self._json("DELETE", f"/api/meetings/{int(mid)}", timeout=timeout)

    def finish_meeting(self, mid: int) -> str:
        """`POST /api/meetings/{mid}/finish`：提交生成复盘（超时已停的场也收）。返回新状态（transcribing）。"""
        data = self._json("POST", f"/api/meetings/{int(mid)}/finish", body={})
        status = data.get("status")
        if not isinstance(status, str) or not status:
            raise bad_response("结束录音回的形状不对：没有 status")
        return status

    def set_card(self, mid: int, card_id: int, *, resolved: Optional[bool] = None,
                 acknowledged: Optional[bool] = None, remind_at: Any = _UNSET,
                 title: Optional[str] = None) -> Card:
        """`PATCH /api/meetings/{mid}/cards/{cid}`：勾待办（resolved）/ 标已读（acknowledged）/ 提醒时间（`remind_at`，
        契约 v0.13，`YYYY-MM-DD HH:MM`，None = 清掉）/ 改内容（`title`，契约 v0.26 同版另一组，只有手动待办能改），至少给一个。"""
        body: Dict[str, Any] = {}
        if resolved is not None:
            body["resolved"] = bool(resolved)
        if acknowledged is not None:
            body["acknowledged"] = bool(acknowledged)
        if remind_at is not _UNSET:
            body["remind_at"] = remind_at or None
        if title is not None:
            body["title"] = str(title)
        if not body:
            raise BrainError("invalid", NOTHING_TO_SAVE)
        return Card.from_api(self._json("PATCH", f"/api/meetings/{int(mid)}/cards/{int(card_id)}",
                                        body=body))

    def delete_card(self, mid: int, card_id: int) -> None:
        """`DELETE /api/meetings/{mid}/cards/{cid}`（契约 v0.12）：只删得了手动待办，AI 提的服务器回 400 原话。"""
        self._json("DELETE", f"/api/meetings/{int(mid)}/cards/{int(card_id)}")

    def list_todos(self, *, resolved: Optional[bool] = None, limit: int = 200,
                   offset: int = 0) -> Tuple[List[Card], Optional[int]]:
        """`GET /api/todos`（契约 v0.5）：本人全部待办（记录上的 + 个人待办），未完成在前。返回 (这一页, 总数)；
        服务器没给总数时总数是 None（调用方就翻到空页为止，别拿这一页的条数当总数——那会漏掉后面几页）。"""
        params: Dict[str, Any] = {"limit": max(1, min(200, int(limit))), "offset": max(0, int(offset))}
        if resolved is not None:
            params["resolved"] = 1 if resolved else 0
        data = self._json("GET", "/api/todos", params=params)
        self._need_list(data, "items", "待办清单")
        items = [Card.from_api(x) for x in data["items"] if isinstance(x, dict)]
        total = data.get("total")
        return items, (int(total) if isinstance(total, int) and not isinstance(total, bool) else None)

    def add_todo(self, title: str, remind_at: Optional[str] = None) -> Card:
        """`POST /api/todos`（契约 v0.26 同版另一组）：加一条个人待办。老服务器没有这个接口回 404 / 405。"""
        body: Dict[str, Any] = {"title": str(title)}
        if remind_at:
            body["remind_at"] = str(remind_at)
        return Card.from_api(self._json("POST", "/api/todos", body=body))

    # ------------------------------------------------------------------ 上传录音 / 重新生成复盘

    def create_meeting(self, *, mode: str = "imported", segment_kind: str = "in_person",
                       customer_id: Optional[int] = None, contact_id: Optional[int] = None,
                       visit_purpose: Optional[str] = None) -> MeetingDetail:
        """`POST /api/meetings`：建一场（status=recording）。

        请求体**恒带 `mode` 与 `segment_kind`**（服务器缺 mode 按 realtime 建，导入的录音必须说 imported；
        电话录音不是另一种 mode，是 imported + segment_kind=phone）；客户、联系人、目的只发给了的。
        回来的全量没有 id 就当认不出（后面的上传要拿它当地址）。
        """
        body: Dict[str, Any] = {"mode": str(mode), "segment_kind": str(segment_kind)}
        if customer_id is not None:
            body["customer_id"] = int(customer_id)
        if contact_id is not None:
            body["contact_id"] = int(contact_id)
        if visit_purpose is not None:
            body["visit_purpose"] = str(visit_purpose)
        m = MeetingDetail.from_api(self._json("POST", "/api/meetings", body=body))
        if m.id is None:
            raise bad_response("新建记录回的形状不对：没有 id")
        return m

    def upload_audio(self, mid: int, path: Any, *, chunk_seq: int = 0,
                     cancel: Optional[Callable[[], bool]] = None,
                     progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """`POST /api/meetings/{mid}/audio`：多部分表单，文件那一格 `file`、另一格 `chunk_seq`。

        导入的录音整份只发 seq 0（服务器那边多块非 wav 拼不起来，放不了）。按 `timeout.upload_s` 等
        （两段发送之间的上限，不是总时长）。返回服务器原样的 `{ok, received_chunks, share_state}`。
        - 本机文件打不开 / 读到一半读不了 → `disk`「读不了这个录音文件…」（不说成服务器出错）；
          上传途中文件变大 / 变小 → `disk`（`FILE_GREW_MSG` / `FILE_SHRANK_MSG`）；
        - `cancel()` 为真 → `cancelled`：读下一块之前会看一次；卡在一次发送上、或请求体发完在等回话时，
          守望线程约一秒内关掉连接把它打断（见文件头）。已发的那半截服务器不会收成一段录音。
          自己停的时候 httpx 先报的多半是别的（写失败、读失败、超时），**只要要停了一律算 cancelled**；
        - 发请求体那一层偶尔漏出库自己的异常（httpx 不翻译的）→ 也翻成 BrainError，类名只进日志；
        - 回来的 `ok` 不是 true → 认不出的回应。
        请求体整份发完、服务器也回了 ok 之后才要停的，这里照常返回（录音确实到了）——
        要不要作废由调用方看 `cancel()` 决定（`upload.import_recording` 会删掉那一场、不提交）。
        """
        stopped = cancel or (lambda: False)
        if stopped():
            raise BrainError("cancelled", CANCELLED_MSG)
        p = Path(str(path))
        try:
            fh = open(p, "rb")
        except OSError as exc:
            _log(f"要上传的录音文件打不开：{type(exc).__name__}")
            raise BrainError("disk", FILE_READ_MSG) from None
        try:
            total: Optional[int] = os.fstat(fh.fileno()).st_size
        except OSError:
            total = None
        reader = _CancellableReader(fh, total=total, cancel=stopped, progress=progress)
        watch = _StopWatch(stopped, self._abort_transfers) if cancel is not None else None
        try:
            data = self._json("POST", f"/api/meetings/{int(mid)}/audio",
                              files={"file": (p.name or "recording", reader,
                                              "application/octet-stream")},
                              data={"chunk_seq": str(int(chunk_seq))},
                              timeout=self.settings.upload_s)
        except BrainError as err:
            if (reader.cancelled or stopped()) and err.kind != "cancelled":
                _log(f"上传是自己停的，掐断连接时先报了 {err.kind}，按「已停下来了」算")
                # 请求体已经整份交出去了（在等回话时被打断）：录音可能已经到了服务器
                raise BrainError("cancelled", CANCELLED_MSG, maybe_sent=reader.finished) from None
            raise
        except Exception as exc:  # noqa: BLE001 - 库里漏出来的异常（h11 等）不许原样冒上去
            _log(f"上传录音时漏出一个没翻译的异常：{type(exc).__name__}")
            if reader.cancelled or stopped():
                raise BrainError("cancelled", CANCELLED_MSG, maybe_sent=reader.finished) from None
            raise bad_response("上传录音时发请求体那一层出错") from None
        finally:
            if watch is not None:
                watch.stop()
            reader.close()
        if data.get("ok") is not True:
            raise bad_response("上传录音回的形状不对：ok 不是 true")
        return dict(data)

    def _abort_transfers(self) -> None:
        """守望线程里调：关掉传输层的连接池——正在收发的那个 socket 当场报错，卡住的上传就此停下。
        客户端本身不关，下一次请求另开连接（上传停下之后还要删那场空记录）。"""
        try:
            self._transport.close()
        except Exception as exc:  # noqa: BLE001 - 关不掉就等超时，不能让守望线程抛
            _log(f"停止上传时关连接没成：{type(exc).__name__}")

    def rerun_debrief(self, mid: int, use_attachments: bool = True) -> MeetingDetail:
        """`POST /api/meetings/{mid}/debrief {use_attachments}`：服务器同步重跑 AI 复盘，回全量。

        按 `timeout.rerun_s` 等（九次上下的模型调用，一两分钟）。**失败也回 200**
        （status=failed、fail_reason 说原因），这里原样交回去不抛——成没成由页面看 status 判。
        服务器只拦 recording / transcribing（409），别的状态放不放行由页面在发请求之前自己把关。
        """
        return MeetingDetail.from_api(self._json(
            "POST", f"/api/meetings/{int(mid)}/debrief",
            body={"use_attachments": bool(use_attachments)}, timeout=self.settings.rerun_s))

    # ------------------------------------------------------------------ 团队共享（archive，只有运营管理账号）

    def list_archive(self, customer_id: Optional[int] = None, date_from: Optional[str] = None,
                     date_to: Optional[str] = None, limit: Optional[int] = None,
                     offset: int = 0) -> ArchivePage:
        """`GET /api/archive/meetings?customer_id=&date_from=&date_to=&limit=&offset=`：销售共享出来的记录。

        只有运营管理账号能读，别人服务器回 403「该功能仅运营管理账号可用」（原话透传）。
        limit 缺省取会话记录那一页的条数、再夹到 [1, `ARCHIVE_LIMIT_MAX`]（服务器超了回 400）；
        offset 不许为负。日期是 `YYYY-MM-DD`，空的不发。
        """
        want = int(limit or min(self.settings.meeting_page_size, ARCHIVE_LIMIT_MAX))
        lim = max(1, min(ARCHIVE_LIMIT_MAX, want))
        if lim != want:
            _log(f"团队共享列表要 {want} 条，超出服务器的 1～{ARCHIVE_LIMIT_MAX}，按 {lim} 条取")
        params: Dict[str, Any] = {
            "limit": lim, "offset": max(0, int(offset or 0)),
            "customer_id": int(customer_id) if customer_id is not None else None}
        for key, val in (("date_from", date_from), ("date_to", date_to)):
            text = str(val or "").strip()
            if text:
                params[key] = text
        data = self._json("GET", "/api/archive/meetings", params=params)
        self._need_list(data, "items", "团队共享列表")
        return ArchivePage.from_api(data)

    def get_archive(self, mid: int) -> ArchiveDetail:
        """`GET /api/archive/meetings/{mid}` → `{item, summary_text, audio_url}`（没共享 / 已删一律 404）。"""
        return ArchiveDetail.from_api(self._json("GET", f"/api/archive/meetings/{int(mid)}"))

    # ------------------------------------------------------------------ 补充资料

    def list_attachments(self, owner_kind: str, owner_id: int) -> List[Attachment]:
        """`GET /api/attachments?owner_kind=&owner_id=`（不含正文；一场最多 20 份，一次取全）。"""
        data = self._json("GET", "/api/attachments",
                          params={"owner_kind": str(owner_kind), "owner_id": int(owner_id),
                                  "limit": 200})
        self._need_list(data, "items", "补充资料列表")
        return [Attachment.from_api(x) for x in data["items"] if isinstance(x, dict)]

    # ------------------------------------------------------------------ 下载

    def download_audio(self, mid: int, username: str = "", *, audio_sha256: Optional[str] = None,
                       cancel: Optional[Callable[[], bool]] = None,
                       progress: Optional[Callable[[str], None]] = None) -> Path:
        """`GET /api/meetings/{mid}/audio`（令牌在请求头）→ 本机缓存里的一个文件，交给系统程序打开。

        文件名 `<mid>_<sha 前 12 位 | nosha>.<后缀>`；后缀看 Content-Type，认不出就报「认不出这段录音的格式」。
        **知道 sha 且那个文件已经在、非空，就不再下**（缓存命中）；不知道 sha 的一律重下
        （音频可能还在变）。写到 `.part` 再原子改名，下一半断了不会留下一个看着完整的坏文件。
        下完按 `audio_cache_max_mb` 清一次缓存（刚下的这个不删）。
        """
        user = username or self.username
        directory = cache.audio_dir(user)
        sha = re.sub(r"[^0-9a-fA-F]", "", str(audio_sha256 or ""))[:12].lower()
        stem = f"{int(mid)}_{sha or 'nosha'}"
        if sha:
            hit = cache.find_cached(directory, stem)
            if hit is not None:
                return hit

        def name_for(resp: httpx.Response) -> str:
            ext = cache.ext_for_content_type(resp.headers.get("content-type", ""))
            if not ext:
                _log(f"录音的 Content-Type 认不出：{resp.headers.get('content-type', '未提供')}")
                raise BrainError("bad_response", AUDIO_FORMAT_UNKNOWN)
            return f"{stem}.{ext}"

        dest = self._download(f"/api/meetings/{int(mid)}/audio", directory, name_for,
                              cancel=cancel, progress=progress, what="录音")
        cache.prune(directory, self.settings.audio_cache_max_mb, keep=[dest])
        return dest

    def download_attachment(self, aid: int, username: str = "", filename: str = "", *,
                            attachment: Any = None, kind: Any = None, mime: Any = None,
                            size_bytes: Any = None, sha256: Any = None,
                            cancel: Optional[Callable[[], bool]] = None,
                            progress: Optional[Callable[[str], None]] = None) -> Path:
        """`GET /api/attachments/{aid}/file` → 本机缓存 `<aid>_<主名>.<白名单后缀>`。

        页面把列表里那一项整个交进来（`attachment=`，`models.Attachment` 或 dict）最省事：
        文件名、kind、mime、size_bytes、sha256 都从它取；单独给的参数优先。三条口径（R1#4 / R3#1）：
        - **后缀只认白名单**（`cache.attachment_ext`）：找不到安全的后缀就不下，报「这种格式不在电脑上
          直接打开」——原文件名只拿来显示；
        - **回来一张网页一律拒收**（门户页、登录页），不让它顶着资料的名字进缓存；
        - **缓存命中要核对**：服务器给了大小就比大小、给了 sha256 就比 sha256，对不上删掉重下；
          下完也核一次，对不上再下一次，还不对就报「校验没过」、不留文件。
        只给 aid + filename（老调用方式）照样安全：后缀照白名单判，只是少了核对。
        """
        def pick(explicit: Any, key: str) -> Any:
            if explicit is not None and explicit != "":
                return explicit
            if attachment is None:
                return None
            return attachment.get(key) if isinstance(attachment, dict) \
                else getattr(attachment, key, None)

        filename = str(pick(filename, "filename") or "")
        kind, mime = pick(kind, "kind"), pick(mime, "mime")
        expect_size, expect_sha = _size(pick(size_bytes, "size_bytes")), _hex64(pick(sha256, "sha256"))
        user = username or self.username
        directory = cache.attachment_dir(user)
        known_ext = cache.attachment_ext(filename, kind, mime)
        if known_ext:
            existing = directory / cache.attachment_file_name(aid, filename, known_ext)
            if cache.cached_ok(existing, expect_size, expect_sha):
                cache.mark_from_internet(existing)     # 老缓存里没标记的，这一次补上
                return existing
            try:
                if existing.exists():
                    _log(f"资料 #{int(aid)} 的缓存与服务器登记的对不上，删掉重下")
                    existing.unlink()
            except OSError:
                pass                      # 删不掉（多半是正开着）：下面下好了另起名字放

        def name_for(resp: httpx.Response) -> str:
            ctype = resp.headers.get("content-type", "")
            if cache.is_html(ctype):
                _log(f"资料 #{int(aid)} 回来的是网页（{ctype}），不当资料存")
                raise BrainError("bad_response", GOT_A_WEB_PAGE)
            ext = known_ext or cache.attachment_ext(filename, kind, mime, ctype)
            if not ext:
                _log(f"资料 #{int(aid)} 找不到安全的后缀（kind={kind!r} mime={mime!r} "
                     f"Content-Type={ctype or '未提供'}），不下")
                raise BrainError("unsupported", UNSAFE_FILE_TYPE)
            return cache.attachment_file_name(aid, filename, ext)

        dest: Optional[Path] = None
        for attempt in range(_DOWNLOAD_ATTEMPTS):
            try:
                dest = self._download(f"/api/attachments/{int(aid)}/file", directory, name_for,
                                      cancel=cancel, progress=progress, what="资料",
                                      expect_size=expect_size, expect_sha=expect_sha)
                break
            except _Mismatch:
                _log(f"资料 #{int(aid)} 第 {attempt + 1} 次下载校验没过")
        if dest is None:
            raise BrainError("bad_response", CHECKSUM_MISMATCH)
        # 「来自网络」标记：带宏的老 Office 格式由 Office 开在受保护的视图里（见 cache.mark_from_internet）
        cache.mark_from_internet(dest)
        cache.prune(directory, self.settings.attachment_cache_max_mb, keep=[dest])
        return dest

    def _download(self, path: str, directory: Path, name_for: Callable[[httpx.Response], str], *,
                  cancel: Optional[Callable[[], bool]], progress: Optional[Callable[[str], None]],
                  what: str, expect_size: Optional[int] = None, expect_sha: str = "") -> Path:
        """流式下到这一次独有的临时文件（`cache.part_path`，结尾 `.part`），核对（给了大小 / sha256 才核）
        后原子改名成正式文件。

        失败分开说（R1#6）：建目录 / 开临时文件 / 写不进去 → `disk`「存不进本机缓存目录」；
        改名改不过去而正式文件在 → 多半是播放器还开着它，另起一个名字放（`-2`、`-3`……），
        都放不下才报 `busy`「正被别的程序打开着，关掉再点」。核对没过抛 `_Mismatch`（调用方决定重下）。
        """
        from bll.brain.present import download_progress_text

        stopped = cancel or (lambda: False)
        if stopped():
            raise BrainError("cancelled", CANCELLED_MSG)
        part: Optional[Path] = None
        try:
            with self._http.stream("GET", path) as resp:
                if not (200 <= resp.status_code < 300):
                    try:
                        resp.read()
                    except httpx.HTTPError:
                        pass
                    raise from_response(resp)
                dest = directory / name_for(resp)
                try:
                    directory.mkdir(parents=True, exist_ok=True)
                    part = cache.part_path(dest)       # 每次下载独有（C5），同一份连点两下不撞
                    fh = open(part, "wb")
                except OSError as exc:
                    _log(f"建缓存目录 / 开临时文件失败：{type(exc).__name__}: {exc}")
                    raise BrainError("disk", DISK_MSG) from None
                total_raw = resp.headers.get("content-length")
                try:
                    total = int(total_raw) if total_raw else None
                except ValueError:
                    total = None
                done = 0
                next_report = 0
                hasher = hashlib.sha256()
                with fh:
                    for chunk in resp.iter_bytes():
                        if stopped():
                            raise BrainError("cancelled", CANCELLED_MSG)
                        try:
                            fh.write(chunk)
                        except OSError as exc:
                            _log(f"写本机缓存失败：{type(exc).__name__}: {exc}")
                            raise BrainError("disk", DISK_MSG) from None
                        hasher.update(chunk)
                        done += len(chunk)
                        if progress is not None and done >= next_report:
                            progress(download_progress_text(done, total, what))
                            next_report = done + _PROGRESS_STEP
                if done <= 0:
                    raise bad_response(f"{path} 回了个空文件")
                if (expect_size is not None and done != expect_size) \
                        or (expect_sha and hasher.hexdigest() != expect_sha):
                    _log(f"{path} 下下来 {done} 字节，与服务器登记的大小 / sha256 对不上")
                    raise _Mismatch()
                if progress is not None:
                    progress(download_progress_text(done, total, what))
                final = _settle(part, dest, what)
                part = None
                return final
        except httpx.TransportError as exc:
            raise from_transport(exc, self.host) from None
        except httpx.HTTPError as exc:
            _log(f"下载 {path} 中途出错：{type(exc).__name__}")
            raise bad_response(f"{path} 下到一半认不出了") from None
        except OSError as exc:
            _log(f"写本机缓存失败：{type(exc).__name__}: {exc}")
            raise BrainError("disk", DISK_MSG) from None
        finally:
            if part is not None:
                try:
                    part.unlink()
                except OSError:
                    pass


class _CancellableReader:
    """包一层要上传的录音文件：httpx 每读一块之前先问「停不停」，每过 1 MiB 报一次进度（2026-09-27 S7）。

    - `read()` 先看 `cancel()`：为真就记下 `cancelled` 并抛 `BrainError("cancelled")`——这个异常
      从 httpx 发请求体的循环里原样冒出来（httpx 只翻译它自己的异常），请求就停在半截；
    - 读本机文件出错（被移走、被别的程序独占）抛 `disk`「读不了这个录音文件」，不让 OSError 冒上去；
    - **读出来的总字节数钉死在 `total` 上**（第二轮 S7 复核 #3）：请求头里的 Content-Length 是开始前量的，
      文件在上传途中变大（还在录、还在下载或同步）照读下去就多出一截、变小就少一截，h11 抛自己的
      LocalProtocolError、httpx 不翻译，一路冒到任务那一层。所以一次最多给到 `total`，到了 `total`
      再偷看一个字节：还有 → `disk`「变大了」；没到 `total` 就读到了头 → `disk`「变小了」；
    - 进度句走 `present.upload_progress_text`：第一块读完报一次，之后每过 `_PROGRESS_STEP` 报一次，
      读到末尾再报一次（末句带总大小）；
    - `fileno` / `seek` / `tell` / `close` 原样透传：httpx 先 `fileno()` + `fstat` 量出文件大小，
      于是请求头里是 Content-Length、不会退成分块传输（有的代理与 nginx 配置不收分块上传）；
      `seek` 之后已传的字节数跟着改（httpx 发之前会先 seek 回开头）。
    """

    def __init__(self, fh: Any, *, total: Optional[int] = None,
                 cancel: Optional[Callable[[], bool]] = None,
                 progress: Optional[Callable[[str], None]] = None) -> None:
        from bll.brain.present import upload_progress_text   # 同 _download：present 在用时才拉

        self._fh = fh
        self._total = total
        self._cancel = cancel or (lambda: False)
        self._progress = progress
        self._text = upload_progress_text
        self.cancelled = False
        #: 读到了头（整份请求体都交给 httpx 了）：之后再要停，录音可能已经到了服务器
        self.finished = False
        self.done = 0
        self._next_report = 0
        self._last_said = -1

    def read(self, n: int = -1) -> bytes:
        if self._cancel():
            self.cancelled = True
            raise BrainError("cancelled", CANCELLED_MSG)
        if n == 0:
            return b""
        want = n
        if self._total is not None:
            left = self._total - self.done
            if left <= 0:
                if self._read(1):                              # 该到头了还读得出来：文件变大了
                    _log("要上传的录音文件在上传途中变大了，停在请求头说的长度上")
                    raise BrainError("disk", FILE_GREW_MSG)
                self.finished = True
                self._say()                                   # 读到末尾：最后一句带上总大小
                return b""
            want = left if n is None or n < 0 else min(n, left)
        chunk = self._read(want)
        if chunk:
            self.done += len(chunk)
            at_end = self._total is not None and self.done >= self._total
            if self.done >= self._next_report or at_end:
                self._say()
                self._next_report = self.done + _PROGRESS_STEP
        elif self._total is not None and self.done < self._total:
            _log(f"要上传的录音文件在上传途中变小了：读到 {self.done} 字节就到头，请求头说的是 {self._total}")
            raise BrainError("disk", FILE_SHRANK_MSG)
        else:
            self.finished = True
            self._say()                                       # 读到末尾：最后一句带上总大小
        return chunk

    def _read(self, n: Optional[int]) -> bytes:
        try:
            return self._fh.read(n)
        except OSError as exc:
            _log(f"读要上传的录音文件读到一半出错：{type(exc).__name__}")
            raise BrainError("disk", FILE_READ_MSG) from None

    def _say(self) -> None:
        if self._progress is None or self.done == self._last_said:
            return
        self._last_said = self.done
        self._progress(self._text(self.done, self._total))

    def seek(self, offset: int, whence: int = 0) -> int:
        pos = self._fh.seek(offset, whence)
        self.done = self._fh.tell()
        self._next_report = self.done
        return pos

    def tell(self) -> int:
        return self._fh.tell()

    def fileno(self) -> int:
        return self._fh.fileno()

    def close(self) -> None:
        try:
            self._fh.close()
        except OSError:
            pass


class _StopWatch:
    """上传在跑时另起的守望线程：每 `_STOP_POLL_S` 秒看一次「停不停」，要停就调一次 `on_stop`
    （关连接池，把卡在一次发送 / 等回话上的上传打断；2026-09-27 第二轮 S7 复核 #4 / #5）。

    `stop()` 之后**绝不会再调 `on_stop`**（锁住判断与调用）：上传一结束客户端还要接着删那场空记录，
    这时再关一次连接池就把那一次删除也掐了。守望线程是 daemon，最多晚 `_STOP_POLL_S` 秒自己退出。
    """

    def __init__(self, stopped: Callable[[], bool], on_stop: Callable[[], None]) -> None:
        self._stopped = stopped
        self._on_stop = on_stop
        self._done = threading.Event()
        self._lock = threading.Lock()
        self.fired = False
        self._thread = threading.Thread(target=self._run, name="brain-upload-stopwatch", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._done.wait(_STOP_POLL_S):
            try:
                want = bool(self._stopped())
            except Exception as exc:  # noqa: BLE001 - 问不出就不守了，照读文件那一层的判断走
                _log(f"上传守望线程问「停不停」出错：{type(exc).__name__}")
                return
            if not want:
                continue
            with self._lock:
                if self._done.is_set():
                    return
                self.fired = True
                self._on_stop()
            return

    def stop(self) -> None:
        with self._lock:
            self._done.set()


class _Mismatch(Exception):
    """下下来的与服务器登记的大小 / sha256 对不上（`.part` 已由 `_download` 删掉）。"""


def _settle(part: Path, dest: Path, what: str) -> Path:
    """`.part` 改名成正式文件；正式文件被别的程序开着换不上时另起名字，都不行就说人话。"""
    try:
        os.replace(part, dest)
        return dest
    except OSError as exc:
        if not dest.exists():
            _log(f"临时文件改名失败：{type(exc).__name__}: {exc}")
            raise BrainError("disk", DISK_MSG) from None
        _log(f"{dest.name} 正被别的程序开着，换不上新下的：{type(exc).__name__}")
    for n in range(2, 2 + _ALT_NAME_TRIES):
        alt = dest.with_name(f"{dest.stem}-{n}{dest.suffix}")
        try:
            os.replace(part, alt)
            return alt
        except OSError:
            continue
    raise BrainError("busy", busy_msg(what))
