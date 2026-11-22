"""自动更新的网络那一半（2026-10-11）：取清单、下载安装包、断网闸门。

- **地址从账号服务推**：客户机器知道公司服务器的唯一一处是 `auth.yaml` 的 `base_url`（登录之前就得有它），下载页就挂在
  同一台主机的 `/erpf/`（docs/发版与运维.md）。随包文本不许再写一遍地址（`tests/test_packaging.py`），所以这里只拼不写；
  主机不过 `auth_provision.base_url_allowed` 的白名单就不发请求——同登录口令只发给白名单主机那条口径。
- **下载流式写 `.part`、边下边算 sha256**，大小与哈希都对才改名；不对就删掉、说出来（半截安装包比没有更糟）。
  先看放安装包那块盘的剩余空间（1.2 倍包大小）；数据盘根上放不下就放临时文件夹（`updates_dir`）。`should_stop()` 为真就停、删半截。
- `httpx` 一律 `trust_env=False`、不跟跳转（与别处一致）；`transport=` 只给测试注 `httpx.MockTransport`。
- **断网闸门**（同 `bll/brain/client.block_network`）：测试、自检、截图把它关上，没注 transport 的请求一律不发、说原因。
- **带登录令牌**（2026-11-08 安全评估：下载页改成登录才能下，nginx 在 `/erpf/` 下的安装包前面问账号服务一句）：
  发往账号服务那台主机的请求带上这台机器的会话令牌（`X-Token`，同取私有配置那一套）；别的主机一律不带。
  没登录就不带，安装包那边回 401 时说「没登录公司账号」。过渡期清单与最新那份 Win10 安装包照旧公开
  （老电脑版不带令牌，要靠它们升上来），见《账号系统上线_管理员落地》第 12 节。
- **User-Agent 报版本**（同一天）：`ERPF/<版本>`。账号服务的会话只记登录那一刻的版本，自动更新之后不变，看不出
  还有没有老电脑版在跑；nginx 访问日志里取清单的 User-Agent 看得出（老版本是 `python-httpx/…`），过渡期什么时候能收靠它。
"""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from bll import errtext

#: 下载页在账号服务那台主机上的路径（nginx 静态目录，发版文档「云服务器网页下载」）
DOWNLOAD_PATH = "/erpf/"
_CHUNK = 256 * 1024
_BLOCKED = ""

SAID_NO_BASE_URL = "没有配账号服务地址，不知道去哪儿看新版本。"
SAID_HOST_NOT_ALLOWED = "账号服务地址不在允许的名单里，没去看新版本。"
SAID_NO_NET = "连不上下载服务器。"
SAID_NO_MANIFEST = "下载服务器上还没有版本信息。"
SAID_BAD_JSON = "版本信息读不出来（不是约定的格式）。"
SAID_STOPPED = "已停下来了。"
SAID_NO_SPACE = "放安装包的那块盘剩余空间不够，没下载。"
SAID_NOT_LOGGED_IN = "没登录公司账号，下载不了新版本。"
SAID_FORBIDDEN = "这个账号下载不了电脑版。"


def block_network(reason: str) -> None:
    """本进程不许再去下载服务器（测试、自检、截图）。"""
    global _BLOCKED
    _BLOCKED = str(reason or "").strip() or "这里不去下载服务器。"


def unblock_network() -> None:
    global _BLOCKED
    _BLOCKED = ""


def network_blocked() -> str:
    """断网的原因；没断返回空串。"""
    return _BLOCKED


#: 数据盘上放不下安装包时退到系统临时文件夹下的这一个（`updates_dir`）
FALLBACK_DIR_NAME = "erpf-updates"


def _writable_dir(path: Path) -> bool:
    """这个文件夹建得起来、也写得进一个文件（杀毒软件挡着、只读的盘，`mkdir` 照样不报错，写才报）。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".erpf-write-check"
        with open(str(probe), "wb"):
            pass
        probe.unlink()
        return True
    except OSError:
        return False


def updates_dir() -> Path:
    """下载下来的安装包放哪：`<data_root>/cache/updates/`；**那里建不起来或写不进就退到系统临时文件夹下的
    `erpf-updates`**（2026-11-22）。

    由来：1.20.0 及以前，没配过数据盘根的新电脑照老缺省指着 `D:/明之言ERPF系统_data`，没有 D 盘的电脑登录时
    「账号配置：存不进这台电脑的数据目录…」；自动更新又往同一个数据盘根里下安装包，于是修好它的 1.20.2 也下不下来，
    每一台都得人去下载页重装（服务器日志实查：那几台一直停在 1.20.0、清单取到了、安装包一次都没下）。数据盘根该在哪
    照旧由 `bll.config` 判、这里不改它，只让安装包有个地方落——下次数据盘根再出什么事，更新照样进得来。
    会建目录；临时文件夹也建不起来就照样交它，由 `download` 说原因。"""
    import tempfile

    from bll.config import data_path

    want = data_path("cache", "updates")
    if _writable_dir(want):
        return want
    alt = Path(tempfile.gettempdir()) / FALLBACK_DIR_NAME
    _writable_dir(alt)
    return alt


def manifest_name(variant: str) -> str:
    return "ERPF-latest-win7.json" if str(variant or "") == "win7" else "ERPF-latest.json"


def _origin(cfg: dict | None = None) -> tuple:
    """账号服务主机的 origin（`http://主机`）；拼不出回 ("", 原因)。"""
    try:
        from bll.auth.auth_provision import base_url_allowed
        from bll.auth.service import load_auth_config

        conf = cfg if cfg is not None else load_auth_config()
    except Exception:  # noqa: BLE001 - 配置读不出就当没配
        return "", SAID_NO_BASE_URL
    base = str((conf or {}).get("base_url") or "").strip()
    if not base or base.startswith("TODO"):
        return "", SAID_NO_BASE_URL
    try:
        parts = urlsplit(base)
    except ValueError:
        return "", SAID_NO_BASE_URL
    if parts.scheme not in ("http", "https") or not parts.netloc or "@" in parts.netloc:
        return "", SAID_NO_BASE_URL
    if not base_url_allowed(base):
        return "", SAID_HOST_NOT_ALLOWED
    return f"{parts.scheme}://{parts.netloc}", ""


def manifest_url(variant: str, cfg: dict | None = None) -> tuple:
    """这一种包的清单地址 (url, "") 或 ("", 原因)。带 `?t=` 让静态文件不被缓存。"""
    origin, why = _origin(cfg)
    if not origin:
        return "", why
    return f"{origin}{DOWNLOAD_PATH}{manifest_name(variant)}?t={int(time.time())}", ""


def file_url(manifest_url_text: str, file_name: str) -> str:
    """清单里那份安装包的地址：与清单同一个目录。"""
    base = str(manifest_url_text or "").split("?", 1)[0]
    return base.rsplit("/", 1)[0] + "/" + str(file_name or "")


def _auth_headers(url: str) -> dict:
    """发往账号服务那台主机的请求带上会话令牌；别的主机、没登录、读不出凭证一律不带（返回空 dict）。"""
    origin, _ = _origin()
    if not origin or not (str(url or "") + "/").startswith(origin + "/"):
        return {}
    try:
        from bll.auth.service import read_credential

        token = str(read_credential().get("session_token") or "").strip()
    except Exception:  # noqa: BLE001 - 凭证读不出就当没登录
        return {}
    return {"X-Token": token} if token else {}


def _status_said(status: int) -> str:
    if status == 404:
        return SAID_NO_MANIFEST
    if status == 401:
        return SAID_NOT_LOGGED_IN
    if status == 403:
        return SAID_FORBIDDEN
    return f"下载服务器回了 {status}。"


def user_agent() -> str:
    from bll.version import VERSION

    return f"ERPF/{VERSION}"


def _client(timeout_s: float, transport=None) -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=float(timeout_s), transport=transport, follow_redirects=False,
                        headers={"User-Agent": user_agent()})


def fetch_manifest(url: str, *, timeout_s: float = 20, transport=None) -> tuple:
    """GET 清单。返回 (dict, "") 或 (None, 原因)。"""
    if transport is None and _BLOCKED:
        return None, _BLOCKED
    try:
        with _client(timeout_s, transport) as client:
            resp = client.get(url, headers={"Cache-Control": "no-cache", **_auth_headers(url)})
    except httpx.HTTPError as exc:
        return None, (errtext.CERT_SAID + "。") if errtext.cert_failed(exc) else SAID_NO_NET
    if resp.status_code != 200:
        return None, _status_said(resp.status_code)
    try:
        doc = resp.json()
    except ValueError:
        return None, SAID_BAD_JSON
    if not isinstance(doc, dict):
        return None, SAID_BAD_JSON
    return doc, ""


def _drop(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def download(url: str, dest: Path, *, size: int, sha256: str, report=None, should_stop=None,
             transport=None, timeout_s: float = 60) -> tuple:
    """把安装包流式下到 `dest`（先写 `dest.part`）。返回 (dest, "") 或 (None, 原因)。
    `report(已收字节, 总字节, 文件名)` 在调用线程上回调；总字节不知道时给清单里的 `size`。"""
    if transport is None and _BLOCKED:
        return None, _BLOCKED
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    want = int(size or 0)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(str(dest.parent)).free
    except OSError as exc:
        return None, f"安装包存不下来（{dest.parent}）：{errtext.said(exc)}"
    if want and free < int(want * 1.2):
        return None, SAID_NO_SPACE
    hasher = hashlib.sha256()
    done = 0
    try:
        with _client(timeout_s, transport) as client, client.stream("GET", url, headers=_auth_headers(url)) as resp:
            if resp.status_code != 200:
                return None, _status_said(resp.status_code)
            try:
                total = int(resp.headers.get("content-length") or 0) or want
            except ValueError:
                total = want
            with open(str(part), "wb") as fh:
                for chunk in resp.iter_bytes(_CHUNK):
                    if should_stop is not None and should_stop():
                        fh.close()
                        _drop(part)
                        return None, SAID_STOPPED
                    fh.write(chunk)
                    hasher.update(chunk)
                    done += len(chunk)
                    if report is not None:
                        report(done, total if total > 0 else -1, dest.name)
    except httpx.HTTPError:
        _drop(part)
        return None, "下载中断：" + SAID_NO_NET
    except OSError as exc:
        _drop(part)
        return None, f"安装包存不下来（{dest.parent}）：{errtext.said(exc)}"
    if want and done != want:
        _drop(part)
        return None, f"下载下来的大小对不上（{done} / {want} 字节），没有用它。"
    if str(sha256 or "").strip().lower() != hasher.hexdigest():
        _drop(part)
        return None, "下载下来的文件哈希对不上，没有用它。"
    try:
        _drop(dest)
        part.replace(dest)
    except OSError as exc:
        _drop(part)
        return None, f"安装包存不下来（{dest.parent}）：{errtext.said(exc)}"
    return dest, ""


def file_matches(path: Path, *, size: int, sha256: str) -> bool:
    """本机已经有一份、而且大小与哈希都对（下过一次没装，这次不用再下）。"""
    try:
        path = Path(path)
        if not path.is_file() or (size and path.stat().st_size != int(size)):
            return False
        hasher = hashlib.sha256()
        with open(str(path), "rb") as fh:
            for chunk in iter(lambda: fh.read(_CHUNK), b""):
                hasher.update(chunk)
        return hasher.hexdigest() == str(sha256 or "").strip().lower()
    except OSError:
        return False
