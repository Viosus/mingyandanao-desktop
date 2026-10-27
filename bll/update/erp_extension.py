"""ERP 助手扩展（LKD ERP 的浏览器插件）由电脑版代为更新（2026-10-27）。

由来
----
用户：「现在拓展能不能自动升级？不能就加一个功能」。扩展是**解压加载**的（`D:\\ERP拓展\\erp-assistant-extension`，
浏览器扩展管理页里「加载解压缩的扩展」），浏览器从不替这种扩展更新，每一版都要人下 zip、解压、重新加载。
三条路（上架 Edge 商店 / 扩展自己写自己的文件夹 / 电脑版代为更新）里用户选了**电脑版代为更新**：电脑版本来就有
签名校验的自动更新（`bll/update/`），这里多一路。

怎么走
------
1. `check()`：本厂资料（`company.yaml`）没写 ERP 地址就不去看——这个扩展只给用 LKD ERP 的厂，别的厂用不上。
   去 `<账号服务主机>/erpf/ERP-extension-latest.json` 取清单，用电脑版更新同一把发版公钥验签（`manifest.verify`），
   `product` 必须是 `erp-extension`（电脑版的清单没有这一格，不会被当成扩展的；反过来扩展的清单没有 `variant`，
   电脑版那一路也不收）、`erp_hosts` 里要有本厂 ERP 的主机、比本机文件夹里那一版新。
2. `install()`：下 zip 到 `<data_root>/cache/erp_extension/`，大小与 sha256 都对才用（`client.download`）；
   逐条核 zip（`validate_zip`）；解进 `<data_root>/erp_extension/v<版本>.part/`、改名成 `v<版本>/`，
   **最后一步**才把 `manifest.json` 写临时名再换上（同一个卷上一次换名，浏览器读到的要么是旧的、要么是新的）；
   只留最新 `KEEP_DIRS` 个版本目录。
3. 扩展那一侧（`background.js`）每几分钟、关掉一个 ERP 标签页时看一眼磁盘上的 `manifest.json`，比自己跑着的新、
   而且没开着 ERP 页面就 `chrome.runtime.reload()`——解压加载的扩展重新加载就是从磁盘重读
   （2026-10-26 无头 Edge 156 实测：改了磁盘上的 manifest，扩展自己 fetch 到新版本号，reload 之后跑的是新文件）。

为什么代码放在 `v<版本>/` 下
---------------------------
扩展跑着旧版、ERP 页面还开着的那段时间（可能好几个小时），它往页面里注入 adapter 读的是**磁盘上**那份文件；
同一个文件夹里原地覆盖的话，旧的 content script 配新的 adapter，一个版本一半。版本目录让旧版一直读自己那一份，
`manifest.json` 一换、扩展一重载就整份换到新目录。所以发版工具（`tools/publish_erp_extension.py`）把扩展打成
「最上层 manifest.json + v<版本>/ 下全部代码」，manifest 里的路径都接上 `v<版本>/`；`background.js` 按自己所在的
目录算注入路径，开发时直接加载源码文件夹（没有版本目录）也照样跑。

口径
----
- **服务器不能往扩展里塞代码**：扩展能对 ERP 做什么写在扩展自己的代码里（白名单），所以包必须签名、私钥只在发版机，
  验签在这台电脑上做——服务器被人动了也只能交一份验不过的清单。
- 版本只往新里换；同一版不重装；本机文件夹里的版本读不出当没装。
- 数据根目录不在就不建（2026-09-11 那次：指着一个不存在的盘，程序静默建了个空目录）。
- 上屏的话都在这里（登在 `tests/test_no_hints_ui.BLL_MESSAGE_MODULES`）；只说结果与原因（铁律 12）。
- 测试与自检：网络由 `client.block_network` 关着；用例注 `httpx.MockTransport`。纯 bll，零 Qt。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from bll import errtext
from bll.update import client, manifest, versions

#: 清单里 `product` 那一格（电脑版的清单没有它）
PRODUCT = "erp-extension"
#: 下载目录里的清单名（与电脑版的 `ERPF-latest*.json` 并排放）
MANIFEST_NAME = "ERP-extension-latest.json"
#: 数据盘上放扩展的文件夹（浏览器「加载解压缩的扩展」选的就是它）
FOLDER = "erp_extension"
#: 留几个版本目录（含现在这一版）：ERP 页面开着好几天没关的那台浏览器还在读老目录
KEEP_DIRS = 4
#: 包的上限：现在整份不到 100 KB，放宽到这么多已经是另一种东西了
MAX_ZIP_BYTES = 10 * 1024 * 1024
MAX_UNPACKED_BYTES = 30 * 1024 * 1024
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 500
#: 包里收的文件种类（浏览器扩展用得到的）
ALLOWED_SUFFIXES = frozenset({".js", ".json", ".html", ".css", ".png", ".jpg", ".gif", ".svg", ".ico",
                              ".webp", ".woff", ".woff2", ".txt"})

#: Chrome 扩展的版本号：一到四段、每段是数字
_VERSION_RE = re.compile(r"^\d{1,5}(\.\d{1,5}){0,3}$")
_FILE_RE = re.compile(r"^ERP-extension-(\d[0-9.]*)\.zip$")
_DIR_RE = re.compile(r"^v(\d{1,5}(?:\.\d{1,5}){0,3})$")
_PART_RE = re.compile(r"^v\d{1,5}(?:\.\d{1,5}){0,3}\.part$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

SAID_NO_ERP = "本厂资料里没有 ERP 地址，不用 ERP 助手扩展。"
SAID_BAD_SIG = "服务器上的 ERP 助手扩展签名验不过，没有更新。"
SAID_BAD_FIELDS = "服务器上的 ERP 助手扩展版本信息缺字段或不合规，没有更新。"
SAID_NOT_EXTENSION = "服务器上这份版本信息不是 ERP 助手扩展的，没有更新。"


@dataclass
class ExtensionInfo:
    version: str
    file: str
    size: int
    sha256: str
    url: str
    erp_hosts: tuple
    published_at: str = ""
    notes: str = ""


def folder() -> Path:
    """扩展放在哪：`<data_root>/erp_extension`（不建目录）。"""
    from bll.config import data_path

    return data_path(FOLDER)


def _cache_dir() -> Path:
    from bll.config import data_path

    return data_path("cache", FOLDER)


def said_latest(version: str) -> str:
    return f"ERP 助手扩展已是最新版本 {version}。"


def said_updated(version: str) -> str:
    return f"ERP 助手扩展已更新到 {version}。"


def installed_version(where: Path | None = None) -> str:
    """数据盘上那一版的版本号；没装、读不出都回空串。"""
    path = Path(where) if where is not None else folder()
    try:
        doc = json.loads((path / "manifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    ver = str((doc or {}).get("version") or "").strip() if isinstance(doc, dict) else ""
    return ver if _VERSION_RE.match(ver) else ""


def erp_host(prof: dict | None = None) -> str:
    """本厂 ERP 的主机名（小写）；本厂资料没写、写得不像网址都回空串。"""
    from bll.erp_web import check_url, configured_url

    url = configured_url(prof)
    if not url or check_url(url):
        return ""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def manifest_url(cfg: dict | None = None) -> tuple:
    """清单地址 (url, "") 或 ("", 原因)：与电脑版的清单同一个目录（账号服务那台主机的 /erpf/）。"""
    origin, why = client._origin(cfg)        # noqa: SLF001 - 同一个包里的拼法，只此一份
    if not origin:
        return "", why
    return f"{origin}{client.DOWNLOAD_PATH}{MANIFEST_NAME}?t={int(time.time())}", ""


def check(*, transport=None, auth_cfg: dict | None = None, prof: dict | None = None,
          timeout_s: float = 20, where: Path | None = None) -> tuple:
    """服务器上有没有比本机文件夹里新的扩展。返回 (ExtensionInfo, "有新版本 X。") 或 (None, 一句原因)。
    本厂资料没写 ERP 地址时一个请求都不发。`transport` / `auth_cfg` / `prof` / `where` 只给测试注。"""
    host = erp_host(prof)
    if not host:
        return None, SAID_NO_ERP
    url, why = manifest_url(auth_cfg)
    if not url:
        return None, why
    doc, why = client.fetch_manifest(url, timeout_s=timeout_s, transport=transport)
    if doc is None:
        return None, why
    payload, why = manifest.verify(doc)
    if payload is None:
        return None, f"{SAID_BAD_SIG}（{why}）"
    if str(payload.get("product") or "") != PRODUCT:
        return None, SAID_NOT_EXTENSION
    version = str(payload.get("version") or "").strip()
    file_name = str(payload.get("file") or "").strip()
    sha = str(payload.get("sha256") or "").strip().lower()
    try:
        size = int(payload.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    hosts = payload.get("erp_hosts")
    hosts = tuple(str(h).strip().lower() for h in hosts if str(h).strip()) if isinstance(hosts, list) else ()
    match = _FILE_RE.match(file_name)
    if (not _VERSION_RE.match(version) or not match or match.group(1) != version or not _HEX64.match(sha)
            or not 0 < size <= MAX_ZIP_BYTES or not hosts):
        return None, SAID_BAD_FIELDS
    if host not in hosts:
        return None, f"服务器上的 ERP 助手扩展不是给本厂 ERP（{host}）的，没有更新。"
    local = installed_version(where)
    if local and not versions.is_newer(version, local):
        return None, said_latest(local)
    info = ExtensionInfo(version=version, file=file_name, size=size, sha256=sha,
                         url=client.file_url(url, file_name), erp_hosts=hosts,
                         published_at=str(payload.get("published_at") or ""), notes=str(payload.get("notes") or ""))
    return info, f"ERP 助手扩展有新版本 {version}。"


# ------------------------------------------------------------ 包里装着什么

def _manifest_paths(doc: dict) -> list:
    """manifest 里引用的文件（扩展加载时要读的那几样）。通配的、网址都不算。"""
    out: list = []

    def add(value) -> None:
        if isinstance(value, str) and value.strip() and "*" not in value and "://" not in value:
            out.append(value.strip())

    background = doc.get("background")
    if isinstance(background, dict):
        add(background.get("service_worker"))
        for item in background.get("scripts") or []:
            add(item)
    for script in doc.get("content_scripts") or []:
        if isinstance(script, dict):
            for item in (script.get("js") or []) + (script.get("css") or []):
                add(item)
    for war in doc.get("web_accessible_resources") or []:
        if isinstance(war, dict):
            for item in war.get("resources") or []:
                add(item)
    icons = doc.get("icons")
    if isinstance(icons, dict):
        for item in icons.values():
            add(item)
    action = doc.get("action")
    if isinstance(action, dict):
        add(action.get("default_popup"))
        icon = action.get("default_icon")
        if isinstance(icon, dict):
            for item in icon.values():
                add(item)
        else:
            add(icon)
    add(doc.get("options_page"))
    options_ui = doc.get("options_ui")
    if isinstance(options_ui, dict):
        add(options_ui.get("page"))
    side_panel = doc.get("side_panel")
    if isinstance(side_panel, dict):
        add(side_panel.get("default_path"))
    return out


def _bad_name(name: str) -> str:
    """zip 里一个文件名哪里不对；没毛病回空串。"""
    if not name or "\\" in name or name.startswith("/") or ":" in name or "\x00" in name:
        return f"文件名「{name}」不合规"
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return f"文件名「{name}」不合规"
    return ""


def validate_zip(path: Path, version: str) -> tuple:
    """逐条核一份扩展包：返回 (manifest 那几个字节, "") 或 (None, 原因)。

    只收：最上层一份 `manifest.json`（版本号 = `version`、manifest_version 3、引用的文件都在 `v<版本>/` 下而且包里有），
    其余全在 `v<版本>/` 下；不许有 `..`、绝对路径、反斜杠、符号链接、重名、认不得的后缀，总数与大小有上限。
    发版工具打完包也拿它核一遍（`tools/publish_erp_extension.py`），客户端不收的包在发版机上就拦下。"""
    if not _VERSION_RE.match(str(version or "")):
        return None, "版本号不合规"
    prefix = f"v{version}/"
    try:
        zf = zipfile.ZipFile(str(path))
    except (OSError, zipfile.BadZipFile):
        return None, "不是一个 zip 包"
    with zf:
        infos = [i for i in zf.infolist() if not i.filename.endswith("/")]
        if not infos:
            return None, "包是空的"
        if len(infos) > MAX_FILES:
            return None, f"包里的文件超过 {MAX_FILES} 个"
        seen: set = set()
        total = 0
        manifest_bytes = None
        for info in infos:
            name = info.filename
            why = _bad_name(name)
            if why:
                return None, why
            key = name.lower()
            if key in seen:
                return None, f"包里有两个「{name}」"
            seen.add(key)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                return None, f"「{name}」是一个链接"
            if info.file_size > MAX_FILE_BYTES:
                return None, f"「{name}」太大"
            total += info.file_size
            if total > MAX_UNPACKED_BYTES:
                return None, "解开之后太大"
            if name == "manifest.json":
                try:
                    manifest_bytes = zf.read(info)
                except (OSError, zipfile.BadZipFile, RuntimeError):
                    return None, "manifest.json 读不出来"
                continue
            if not name.startswith(prefix) or len(name) <= len(prefix):
                return None, f"「{name}」不在 {prefix} 下"
            if PurePosixPath(name).suffix.lower() not in ALLOWED_SUFFIXES:
                return None, f"「{name}」这种文件扩展包里不该有"
        if manifest_bytes is None:
            return None, "包里没有 manifest.json"
        try:
            doc = json.loads(manifest_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            return None, "manifest.json 不是约定的格式"
        if not isinstance(doc, dict) or doc.get("manifest_version") != 3:
            return None, "manifest.json 不是约定的格式"
        if str(doc.get("version") or "") != str(version):
            return None, f"manifest.json 里的版本号是 {doc.get('version')}，不是 {version}"
        names = {i.filename for i in infos}
        for ref in _manifest_paths(doc):
            ref = ref.lstrip("/")
            if not ref.startswith(prefix) or ref not in names:
                return None, f"manifest.json 引用的「{ref}」包里没有"
        return manifest_bytes, ""


# ------------------------------------------------------------ 装

def _rmtree(path: Path) -> None:
    def _unlock(func, p, _exc) -> None:
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if not path.exists():
        return
    if sys.version_info >= (3, 12):     # onerror 3.12 起不推荐了；Win7 包是 3.8，只有 onerror
        shutil.rmtree(str(path), onexc=_unlock)
    else:
        shutil.rmtree(str(path), onerror=_unlock)


def _replace(src: Path, dst: Path, tries: int = 5) -> None:
    """换名，被别的程序一时开着的话隔一下再试（浏览器读 manifest 只开一下）。"""
    for i in range(tries):
        try:
            os.replace(str(src), str(dst))
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.2)


def _extract(zip_path: Path, version: str, dest: Path) -> None:
    """把 `v<版本>/` 下的文件解进 `dest`（`dest` 对应包里的 `v<版本>/`）。名字已经过 `validate_zip`。"""
    prefix = f"v{version}/"
    root = dest.resolve()
    with zipfile.ZipFile(str(zip_path)) as zf:
        for info in zf.infolist():
            name = info.filename
            if name.endswith("/") or not name.startswith(prefix):
                continue
            target = (dest / name[len(prefix):]).resolve()
            if root != target and root not in target.parents:
                raise ValueError(f"「{name}」解到了文件夹外面")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(str(target), "wb") as out:
                shutil.copyfileobj(src, out)


def prune(where: Path, current: str, keep: int = KEEP_DIRS) -> int:
    """只留最新 `keep` 个版本目录（含 `current`），删掉别的版本目录与没装完的 `.part`。
    认不出的名字一律不动。返回删了几个。"""
    if not where.is_dir():
        return 0
    found = []
    removed = 0
    for child in where.iterdir():
        if not child.is_dir():
            continue
        if _PART_RE.match(child.name):
            _rmtree(child)
            removed += 1
            continue
        m = _DIR_RE.match(child.name)
        if m:
            found.append((versions.parse(m.group(1)), child))
    found.sort(key=lambda item: item[0], reverse=True)
    kept = 0
    for _key, child in found:
        if child.name == f"v{current}" or kept < max(1, keep) - 1:
            if child.name != f"v{current}":
                kept += 1
            continue
        _rmtree(child)
        removed += 1
    return removed


def install(info: ExtensionInfo, *, transport=None, should_stop=None, report=None,
            where: Path | None = None) -> tuple:
    """下载、核、装这一版。返回 (版本号, "ERP 助手扩展已更新到 X。") 或 (None, 原因)。"""
    from bll.config import data_root

    root = data_root()
    if not root.is_dir():
        return None, f"数据根目录 {root} 不存在，没有放 ERP 助手扩展。"
    target = Path(where) if where is not None else folder()
    cache = _cache_dir()
    zip_path = cache / info.file
    if not client.file_matches(zip_path, size=info.size, sha256=info.sha256):
        got, why = client.download(info.url, zip_path, size=info.size, sha256=info.sha256, report=report,
                                   should_stop=should_stop, transport=transport)
        if got is None:
            return None, f"ERP 助手扩展没下载成：{why}"
    manifest_bytes, why = validate_zip(zip_path, info.version)
    if manifest_bytes is None:
        try:
            zip_path.unlink()
        except OSError:
            pass
        return None, f"下载下来的 ERP 助手扩展包不合规（{why}），没有用它。"
    if should_stop is not None and should_stop():
        return None, client.SAID_STOPPED
    vname = f"v{info.version}"
    part = target / (vname + ".part")
    final = target / vname
    tmp = target / "manifest.json.part"
    try:
        target.mkdir(parents=True, exist_ok=True)
        _rmtree(part)
        _extract(zip_path, info.version, part)
        if installed_version(target) == info.version:
            # 别的程序（另一个电脑版进程）已经装好了这一版
            _rmtree(part)
            return None, said_latest(info.version)
        _rmtree(final)              # 上次装到一半留下的；现在的 manifest 不指着它（版本比它老）
        _replace(part, final)
        tmp.write_bytes(manifest_bytes)
        _replace(tmp, target / "manifest.json")
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        _rmtree(part)
        try:
            tmp.unlink()
        except OSError:
            pass
        return None, f"ERP 助手扩展写不进数据盘：{errtext.said(exc)}"
    prune(target, info.version)
    try:
        zip_path.unlink()
    except OSError:
        pass
    return info.version, said_updated(info.version)


def status(prof: dict | None = None) -> str:
    """设置页「关于」那一格：本厂没用 ERP 回空串（那一行不摆）；装了写「版本（文件夹）」，没装写「未安装」。"""
    if not erp_host(prof):
        return ""
    ver = installed_version()
    return f"{ver}（{folder()}）" if ver else "未安装"
