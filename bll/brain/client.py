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
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from bll.brain import cache
from bll.brain.errors import BrainError, bad_response, busy_msg, from_response, from_transport
from bll.brain.errors import (
    BAD_HOST_MSG,
    BAD_URL_MSG,
    CANCELLED_MSG,
    DISK_MSG,
    NOT_CONFIGURED_MSG,
)
from bll.brain.models import (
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
from bll.brain.settings import MEETINGS_LIMIT_MAX, BrainSettings, load_settings

# MEETINGS_LIMIT_MAX（= 500）：服务器会话记录列表一次最多给几条（复核 C1/C20）。页面算 limit 时从这里取
# （`from bll.brain.client import MEETINGS_LIMIT_MAX`）；唯一真值写在 settings.py（那边的上限表也用它），
# 这里是同一个对象的转手，不另写一个 500。

#: 本进程断网的原因；空串 = 没断
_BLOCKED = ""

#: patch_meeting 里「这一格没给」的哨兵（与「给了 None = 清掉」区分开）
_UNSET: Any = object()

#: 下载时每攒这么多字节报一次进度
_PROGRESS_STEP = 1024 * 1024

#: 按电话查重：归一化后至少这么多位才发请求（与服务器 phone_norm.MIN_DIGITS 一致）
PHONE_MIN_DIGITS = 6
_NON_DIGIT = re.compile(r"\D+")

PHONE_TOO_SHORT = "请提供电话号码（至少 6 位数字）"
NOTHING_TO_SAVE = "没有改动，不用保存。"
AUDIO_FORMAT_UNKNOWN = "认不出这段录音的格式"
#: 补充资料的格式不在白名单里（见 cache.py 文件头）：不下，不让系统拿别的程序去「打开」它
UNSAFE_FILE_TYPE = "这种格式不在电脑上直接打开，为安全没下载。可以回手机上看这份资料。"
#: 该是资料的地方回来一张网页（门户页、登录页、网络被劫持）：绝不当资料存进缓存
GOT_A_WEB_PAGE = "服务器回来的不是这份资料，而是一张网页（可能是网络被拦截了），没存到本机。"
#: 下下来的和服务器登记的大小 / 校验值对不上（连下两次都这样）
CHECKSUM_MISMATCH = "下载下来的和服务器登记的对不上（校验没过），没存到本机，请稍后重试。"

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
        self._http = httpx.Client(
            base_url=self.base_url, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(self.settings.read_s, connect=self.settings.connect_s),
            headers=headers, transport=transport)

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
              body: Any = _UNSET) -> httpx.Response:
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        kwargs: Dict[str, Any] = {"params": clean or None}
        if body is not _UNSET:
            kwargs["json"] = body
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

    def get_meeting(self, mid: int) -> MeetingDetail:
        """`GET /api/meetings/{mid}`（全量）。"""
        return MeetingDetail.from_api(self._json("GET", f"/api/meetings/{int(mid)}"))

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

    def delete_meeting(self, mid: int) -> None:
        """`DELETE /api/meetings/{mid}`：录音原件真删，转写与复盘留着。已共享的服务器 409（原话照说）。"""
        self._json("DELETE", f"/api/meetings/{int(mid)}")

    def finish_meeting(self, mid: int) -> str:
        """`POST /api/meetings/{mid}/finish`：提交生成复盘（超时已停的场也收）。返回新状态（transcribing）。"""
        data = self._json("POST", f"/api/meetings/{int(mid)}/finish", body={})
        status = data.get("status")
        if not isinstance(status, str) or not status:
            raise bad_response("结束录音回的形状不对：没有 status")
        return status

    def set_card(self, mid: int, card_id: int, *, resolved: Optional[bool] = None,
                 acknowledged: Optional[bool] = None) -> Card:
        """`PATCH /api/meetings/{mid}/cards/{cid}`：勾待办（resolved）/ 标已读（acknowledged），至少给一个。"""
        body: Dict[str, Any] = {}
        if resolved is not None:
            body["resolved"] = bool(resolved)
        if acknowledged is not None:
            body["acknowledged"] = bool(acknowledged)
        if not body:
            raise BrainError("invalid", NOTHING_TO_SAVE)
        return Card.from_api(self._json("PATCH", f"/api/meetings/{int(mid)}/cards/{int(card_id)}",
                                        body=body))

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
