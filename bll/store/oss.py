# -*- coding: utf-8 -*-
"""阿里云 OSS 对象存储客户端：所有业务文件（料单原件 / 图纸 / 聊天截图原图）的云端去向（2026-09-06）。

定位
----
共库（[[client-cloud-store-plan]]）之后，结构化数据进了 RDS，但**文件本体**此前只落本机
`<data_root>/archive/`，别的机器连同一个 RDS 也打不开（结构说明第九节第 6 条）。用户 2026-09-06 拍板：
Excel 料单原件、图纸、聊天截图原图**全部上云**，不许只存本地。本模块就是那个云端。

为什么不用 oss2 SDK（拍板留档）
--------------------------------
项目一贯避免重依赖（PyMySQL 选纯 Python、pdfplumber 绕 AGPL）。`oss2` 带一串 C 扩展依赖
（crcmod / pycryptodome / aliyun-python-sdk-core），装机与 PyInstaller 都更重。OSS 的 REST 接口
带 HMAC-SHA1 签名（V1）本身很简单，用已有的 httpx + hashlib/hmac 直接实现，**零新依赖**。

口径（与铁律对齐）
------------------
- 桶 / endpoint / 密钥全走 `config/oss.yaml`（`load_oss_config`），**不写死桶名**；oss.yaml 含密钥，
  与 llm.yaml / db.yaml 同口径**不进 git、不进安装包**，也不在 `bll/config._WRITABLE` 里。
  由 bll/auth/oss_provision.py 经公司账号登录下发（2026-09-06 起，与 db_provision 同一条路），没有服务器时
  也可管理员手工填。代码里只锁 **endpoint 必须是阿里云 OSS 域名**
  （`oss-<地域>.aliyuncs.com`，配置可改的白名单等于没有白名单）——桶被改也发不去别家。
- **桶必须私有**：对象含单价 / 客户名 / 聊天截图，下载一律用**带签名的临时 URL**（默认 15 分钟），
  绝不依赖桶公共读。
- 对象键**按内容寻址**（sha256）：`<前缀><sha 前2位>/<sha256><扩展名>`。同一文件传两次是同一个键，
  天然去重；客户改名 / 订单改挂都不会让键失效。人看的「客户/项目/单号」分层由接单页读 RDS 生成，
  不靠 OSS 键的目录结构。
- 连不上 / 没配好 → `OssUnavailable`（继承 OSError，调用方几十处 `except OSError` 自然接住）；
  文案是中文人话，**不含密钥**（铁律 6）。全程不打印任何密钥。
- httpx 一律 `trust_env=False`（防 Windows 系统代理劫持，同 provision 踩坑）；`transport` 只给测试注入。

**桶不是 ERPF 独占的（2026-09-08 拍板放行）**
--------------------------------------------
审桶时会看到一批**不是本模块写的**对象，键形如 `erpf/blobs/erp-assistant/<2位>/<UUID>.<ext>`
——UUID 不是 sha256，`blob_key` 出不了这种键，全仓搜 `erp-assistant` 也零命中。那是**插件**
`erp-assistant-cloud-server`（Node + mysql2）在往同一个桶写，用户 2026-09-08 明确「是插件，放行」。
**不要再当成入侵或密钥泄露去查**，也不要去删它的对象。两边靠前缀隔开，ERPF 只认自己
`blob_key` 生成的键；`files.oss_key` 里不会出现它们。

另有几个**孤儿对象**（云上有、`files` 表里没有对应行）：`tools/oss_smoke.py` 的冒烟测试残留
（几十字节的 .txt）、一个 8 字节的测试 .dxf、以及清库时留下的文书。成因是
**本模块从不删对象**——全仓只有 oss_smoke 调 `delete_object`。这是有意的（防误删），
代价是孤儿会积累，清理属人工运维动作。

客户端那把 RAM 子账号**没有整桶 ListObjects 权限**（会返回 "bucket does not belong to you"），
只能按前缀列举、按键精确读写。别写依赖「列举整桶」的代码。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import quote

import httpx

#: 允许的 endpoint：阿里云 OSS 的公网 / 内网地域域名。配置可改的白名单等于没有白名单，故写死在代码里。
_ENDPOINT_RE = re.compile(r"^oss-[a-z0-9-]+\.aliyuncs\.com$")

#: 知识库原件的分区（2026-11-08，用户：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」）：
#: 拖进「公司知识」「行业通识」的那份原件放在 `<key_prefix>kb/<sha 前 2 位>/<sha><后缀>`，与业务文件的
#: `<key_prefix><sha 前 2 位>/…` 分开。**接在配置的前缀后面**，不另起一个顶层目录：锦绣前程那把 RAM 密钥只许读写
#: `erpf/blobs/*`（不能删、不能列举），两家公司都落在 `erpf/blobs/kb/`。键怎么组只在 `blobs.key_prefix_for`。
KB_SUBDIR = "kb/"

#: 车间草稿本的页图分区（2026-12-02）：排单人的电脑把任务单页与图纸页出成 PNG，放在
#: `<key_prefix>shop/<sha 前 2 位>/<sha>.png`——内容寻址、只增不改（那把 RAM 密钥本来就删不了）。
#: 这些对象**不进 `files` 表**（不是业务文件），存取只在 `bll/shop/pages.py`。
SHOP_SUBDIR = "shop/"

#: 出单格式的模板分区（2026-12-03）：一家公司自己的单据格式（标记过的模板与它的原件）放在
#: `<key_prefix>tpl/<sha 前 2 位>/<sha><后缀>`——内容寻址、只增不改；**不进 `files` 表**，存取只在 `bll/formats/company_templates.py`。
TPL_SUBDIR = "tpl/"

#: 签名临时 URL 的默认有效期（秒）
_DEFAULT_TTL_S = 900
_TIMEOUT_S = 60.0

#: 上传报进度的门槛（字节）：不到 1 MiB 的文件一口气发出去，与从前逐字节相同（2026-09-27）。
#: 小文件分块只会多几次回调、多不了什么信息，而且既有的 MockTransport 用例读的是 `request.content`
#: ——流式发出去的请求体在 handler 里得先 `request.read()` 才有，小文件照旧发 bytes 就不用改它们。
_STREAM_MIN = 1 << 20
#: 流式上传每块多大：256 KiB 一块 → 一份 10 MB 的图纸报 40 次进度，圈看得出在走，回调又不至于刷屏
_CHUNK = 256 << 10


class OssUnavailable(OSError):
    """OSS 连不上 / 没配好 / 上传下载失败。继承 OSError，界面层 except OSError 接得住。"""


def _placeholder(value: str) -> bool:
    v = str(value or "").strip()
    return (not v) or v.startswith("TODO")


def endpoint_allowed(endpoint: str) -> bool:
    return bool(_ENDPOINT_RE.match(str(endpoint or "").strip().lower()))


@dataclass
class OssConfig:
    """oss.yaml 解出来的连接参数。含密钥，**不要打印**。"""

    endpoint: str
    bucket: str
    access_key_id: str
    access_key_secret: str
    key_prefix: str = "erpf/blobs/"
    signed_url_ttl_s: int = _DEFAULT_TTL_S
    enabled: bool = True

    @classmethod
    def from_dict(cls, cfg: dict) -> "OssConfig":
        try:
            ttl = int(cfg.get("signed_url_ttl_s") or _DEFAULT_TTL_S)
        except (TypeError, ValueError):
            ttl = _DEFAULT_TTL_S
        prefix = str(cfg.get("key_prefix") or "erpf/blobs/").lstrip("/")
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        return cls(
            endpoint=str(cfg.get("endpoint") or "").strip(),
            bucket=str(cfg.get("bucket") or "").strip(),
            access_key_id=str(cfg.get("access_key_id") or "").strip(),
            access_key_secret=str(cfg.get("access_key_secret") or ""),
            key_prefix=prefix,
            signed_url_ttl_s=ttl,
            enabled=bool(cfg.get("enabled", True)),
        )

    def is_ready(self) -> tuple[bool, str]:
        """配置齐不齐、合不合规。返回 (可用, 中文原因)。"""
        if not self.enabled:
            return False, "云存储在配置里被关掉了（oss.yaml 的 enabled: false）。"
        if not endpoint_allowed(self.endpoint):
            return False, ("云存储的 endpoint 不是阿里云 OSS 的地址"
                           "（应形如 oss-cn-beijing.aliyuncs.com），已拒绝连接。")
        if _placeholder(self.bucket):
            return False, "还没配置云存储的桶名（oss.yaml 的 bucket 还是占位符）。"
        if _placeholder(self.access_key_id) or _placeholder(self.access_key_secret):
            return False, "还没配置云存储的访问密钥（oss.yaml 里还是占位符）。"
        return True, ""


def blob_key(prefix: str, sha256: str, ext: str = "") -> str:
    """内容寻址的对象键：<前缀><sha 前2位>/<sha256><扩展名>。"""
    sha = str(sha256 or "").lower()
    ext = ("." + ext.lstrip(".")) if ext and not ext.startswith(".") else (ext or "")
    head = sha[:2] if len(sha) >= 2 else "00"
    return f"{prefix}{head}/{sha}{ext}"


def _content_type_for(key: str) -> str:
    guessed, _ = mimetypes.guess_type(key)
    return guessed or "application/octet-stream"


def _chunks_with_progress(data: bytes, progress):
    """把整份字节按 `_CHUNK` 切成一块块交给 httpx，每交出一块之后报一次 (已发, 总)。

    「已发」记的是**交给 httpx 的那一刻**，不是对端确认收到——socket 缓冲区里可能还压着最后几块，
    但它们的时序差只有毫秒级，圈上看不出来；要精确到对端确认得改 transport，不值。
    """
    total = len(data)
    sent = 0
    view = memoryview(data)
    while sent < total:
        piece = bytes(view[sent:sent + _CHUNK])
        yield piece
        sent += len(piece)
        progress(sent, total)


def _int_or_zero(value) -> int:
    try:
        return max(0, int(str(value or "0").strip()))
    except (TypeError, ValueError):
        return 0


class OssClient:
    """一个桶的读写。构造只存参数，不联网；每个方法各自发一次 https 请求。"""

    def __init__(self, cfg: OssConfig, *, transport: httpx.BaseTransport | None = None) -> None:
        ok, why = cfg.is_ready()
        if not ok:
            raise OssUnavailable(why)
        self.cfg = cfg
        self._transport = transport

    # ---- 签名 ----
    @property
    def host(self) -> str:
        return f"{self.cfg.bucket}.{self.cfg.endpoint}"

    def _authorization(self, method: str, key: str, date: str, *,
                       content_md5: str = "", content_type: str = "") -> str:
        """OSS 签名 V1（头部式）。StringToSign 见阿里云文档；本对象无 x-oss- 头也无子资源。"""
        canonical_resource = f"/{self.cfg.bucket}/{key}"
        string_to_sign = "\n".join([
            method.upper(), content_md5, content_type, date, canonical_resource,
        ])
        digest = hmac.new(self.cfg.access_key_secret.encode("utf-8"),
                          string_to_sign.encode("utf-8"), hashlib.sha1).digest()
        signature = base64.b64encode(digest).decode("ascii")
        return f"OSS {self.cfg.access_key_id}:{signature}"

    def _url(self, key: str) -> str:
        return f"https://{self.host}/{quote(key, safe='/')}"

    def _client(self) -> httpx.Client:
        return httpx.Client(trust_env=False, timeout=_TIMEOUT_S,
                            transport=self._transport, follow_redirects=False)

    # ---- 操作 ----
    def put_object(self, key: str, data: bytes, *, content_type: str | None = None,
                   progress=None) -> None:
        """上传一个对象。失败抛 OssUnavailable（中文，不含密钥）。

        `progress(已发字节, 总字节)`（2026-09-27 用户「上传的文件如果在上传中，给一个小的环形的进度条」）：
        给了回调**且**数据不小于 `_STREAM_MIN` 时，请求体改成一块块交给 httpx 的生成器，每发出一块回调一次；
        显式带 `Content-Length`——httpx 见到可迭代的请求体缺省会换成 chunked 编码，而 OSS 的 PUT 不收
        chunked，签名也是按整段算的。Content-MD5 照旧按**整份字节**先算好（签名要它，一个字节没变）。
        小文件、或者没人要进度时，发的还是从前那一份 bytes；小文件传成之后回调一次 (总, 总)，
        让进度圈也能走到头。回调在**发请求的线程上**被调，调用方别在里面碰控件。
        """
        ctype = content_type or _content_type_for(key)
        content_md5 = base64.b64encode(hashlib.md5(data).digest()).decode("ascii")  # noqa: S324 - OSS 完整性校验要 md5
        date = format_datetime(datetime.now(timezone.utc), usegmt=True)
        headers = {
            "Date": date,
            "Content-Type": ctype,
            "Content-MD5": content_md5,
            "Authorization": self._authorization("PUT", key, date,
                                                 content_md5=content_md5, content_type=ctype),
        }
        total = len(data)
        streamed = progress is not None and total >= _STREAM_MIN
        if streamed:
            headers["Content-Length"] = str(total)
            body = _chunks_with_progress(data, progress)
        else:
            body = data
        try:
            with self._client() as client:
                resp = client.put(self._url(key), content=body, headers=headers)
        except httpx.HTTPError as exc:
            raise OssUnavailable("连不上云存储，文件没上传成功。") from exc
        if resp.status_code not in (200, 201):
            raise OssUnavailable(f"云存储拒绝了这次上传（返回 {resp.status_code}），文件没上传成功。")
        if progress is not None and not streamed:
            progress(total, total)

    def object_exists(self, key: str) -> bool:
        date = format_datetime(datetime.now(timezone.utc), usegmt=True)
        headers = {"Date": date, "Authorization": self._authorization("HEAD", key, date)}
        try:
            with self._client() as client:
                resp = client.head(self._url(key), headers=headers)
        except httpx.HTTPError as exc:
            raise OssUnavailable("连不上云存储，查不了文件在不在。") from exc
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
        raise OssUnavailable(f"云存储返回了 {resp.status_code}，查不了文件在不在。")

    def get_object(self, key: str, *, progress=None) -> bytes:
        """下载一个对象的全部字节。`progress(已收字节, 总字节)` 每收到一段回调一次（2026-09-27）；
        总字节取响应头 Content-Length，没有就是 0（调用方按「不知道多大」处理，别除它）。"""
        date = format_datetime(datetime.now(timezone.utc), usegmt=True)
        headers = {"Date": date, "Authorization": self._authorization("GET", key, date)}
        try:
            with self._client() as client:
                with client.stream("GET", self._url(key), headers=headers) as resp:
                    if resp.status_code != 200:
                        raise OssUnavailable(
                            f"云存储返回了 {resp.status_code}，文件没下载下来（可能已被删）。")
                    total = _int_or_zero(resp.headers.get("content-length"))
                    parts: list[bytes] = []
                    got = 0
                    for piece in resp.iter_bytes():
                        parts.append(piece)
                        got += len(piece)
                        if progress is not None:
                            progress(got, total)
        except httpx.HTTPError as exc:
            raise OssUnavailable("连不上云存储，文件没下载下来。") from exc
        return b"".join(parts)

    def delete_object(self, key: str) -> None:
        """删一个对象。只给运维 / 冒烟收尾用——业务流程不删云端备份。"""
        date = format_datetime(datetime.now(timezone.utc), usegmt=True)
        headers = {"Date": date, "Authorization": self._authorization("DELETE", key, date)}
        try:
            with self._client() as client:
                resp = client.delete(self._url(key), headers=headers)
        except httpx.HTTPError as exc:
            raise OssUnavailable("连不上云存储，没删成。") from exc
        if resp.status_code not in (200, 204):
            raise OssUnavailable(f"云存储拒绝了这次删除（返回 {resp.status_code}）。")

    def signed_get_url(self, key: str, *, ttl_s: int | None = None) -> str:
        """给私有桶对象生成带签名的临时下载 URL（默认 15 分钟）。不联网。"""
        ttl = int(ttl_s or self.cfg.signed_url_ttl_s or _DEFAULT_TTL_S)
        expires = int(datetime.now(timezone.utc).timestamp()) + ttl
        canonical_resource = f"/{self.cfg.bucket}/{key}"
        string_to_sign = "\n".join(["GET", "", "", str(expires), canonical_resource])
        digest = hmac.new(self.cfg.access_key_secret.encode("utf-8"),
                          string_to_sign.encode("utf-8"), hashlib.sha1).digest()
        signature = base64.b64encode(digest).decode("ascii")
        query = (f"OSSAccessKeyId={quote(self.cfg.access_key_id, safe='')}"
                 f"&Expires={expires}&Signature={quote(signature, safe='')}")
        return f"{self._url(key)}?{query}"


def load_client(*, transport: httpx.BaseTransport | None = None) -> OssClient | None:
    """按 config/oss.yaml 造一个客户端。没配好 / 关掉了返回 None（不抛——上云是锦上添花，不拦主流程）。"""
    from bll.config import load_oss_config

    cfg = OssConfig.from_dict(load_oss_config() or {})
    ok, _why = cfg.is_ready()
    if not ok:
        return None
    try:
        return OssClient(cfg, transport=transport)
    except OssUnavailable:
        return None


def status_text() -> str:
    """设置页显示用：云存储配好没有（不含密钥）。"""
    from bll.config import load_oss_config

    cfg = OssConfig.from_dict(load_oss_config() or {})
    ok, why = cfg.is_ready()
    if not ok:
        return f"云存储未启用：{why}"
    return f"云存储已配置：桶 {cfg.bucket}，endpoint {cfg.endpoint}（对象私有，下载走临时签名 URL）。"
