"""一键下载安装 ODA File Converter（2026-10-12 用户：「把 ODA converter 直接包进安装包，不要让用户自己下了」）。

**为什么不是随包发**（问过用户，拍板「应用内一键下载安装」）：ODA 的《Community User Agreement》（2025-09 版）3.1.1 写明
「may not directly or indirectly resell or distribute a Community Application, or any part thereof, as part of any
commercial application」——ODA File Converter 属于它说的「other free stand-alone utilities」，官网 FAQ 也写着
非会员只能用于非商业用途。我们的安装包是卖给工厂的，打进去就是违约。所以：程序替人从 ODA 官网把安装包下回来、
核过签名、交给 ODA 自己的安装程序（人在那里面点同意），装完照旧由 `channels.find_oda_converter` 自动找到。
人不用自己去找下载页，ODA 那份协议也是人自己点的同意。

流程（纯 bll、零 Qt；线程与界面在 `activity/settings_activity.py` 的 CAD 那一组）：
1. `supported()`：只在 Windows 10 及以上做（官网只发 Qt6 版，Win7 上起不来）；
2. `download(dest_dir, report=, should_stop=)`：GET 官网下载地址 → 它 301 到 ODA 在亚马逊 S3 上的签名链接（60 秒过期）→
   流式写 `.part`。**不跟随自动跳转**：每一跳手工判，只认 https、只认名单上的主机（`hosts`）；大小在 `min_mb`～`max_mb`
   之间、开头是 MSI 的魔数（OLE2）才改名；文件名取最后一跳的路径、只许 `*.msi`；
3. `verify_signature(path)`：Windows 自己的 Authenticode 判（`Get-AuthenticodeSignature`）：状态 Valid、签名人里有
   `signer`（缺省 OPEN DESIGN ALLIANCE）才放行——网上下来的东西，签名对不上一律不装；
4. `launch_installer(path)`：`msiexec /i` 起 ODA 的安装程序（带界面，UAC 由它自己要），返回进程，调用方轮询它退出；
   `result_said(code)` 把 msiexec 的退出码说成人话。
下载地址、主机名单、大小上下限、签名人在 `config/dwg.yaml` 的 `oda_install` 段（铁律 4），代码层有同一份缺省（升级上来的
机器那份 dwg.yaml 没有这一段）。**断网闸门** `block_network`（同 `bll/update/client`）：测试、自检、截图把它关上。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

#: `config/dwg.yaml` 的 `oda_install` 段没写时用这些（模板与这份逐格相等，测试钉着）
INSTALL_DEFAULTS = {
    "url": "https://www.opendesign.com/guestfiles/get?filename=ODAFileConverter_QT6_vc16_amd64dll.msi",
    "hosts": ["www.opendesign.com", "oda-qt.s3.eu-central-1.amazonaws.com"],
    "min_mb": 5,
    "max_mb": 300,
    "signer": "OPEN DESIGN ALLIANCE",
    "timeout_s": 60,
}

#: MSI（OLE2 复合文档）的开头八个字节
MSI_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
_CHUNK = 256 * 1024
_MAX_HOPS = 5
_BLOCKED = ""

SAID_OLD_WINDOWS = "这台机器是 Windows 10 以前的系统，ODA 官网的转换器只支持 Windows 10 及以上。"
SAID_NOT_WINDOWS = "只有 Windows 上能装 ODA 转换器。"
SAID_NO_NET = "连不上 ODA 官网。"
SAID_STOPPED = "已停下来了，这一次没有下载完。"
SAID_BAD_FILE = "下回来的不是 ODA 的安装包，没有装。"
SAID_BAD_SIGNATURE = "安装包的签名对不上 ODA，没有装。"
SAID_CANT_VERIFY = "验不了安装包的签名，没有装。"


def _log(msg: str) -> None:
    print(f"[oda-install] {msg}", file=sys.stderr, flush=True)


def block_network(reason: str) -> None:
    """本进程不许再去 ODA 官网（测试、自检、截图）。"""
    global _BLOCKED
    _BLOCKED = str(reason or "").strip() or "这里不去 ODA 官网。"


def unblock_network() -> None:
    global _BLOCKED
    _BLOCKED = ""


def network_blocked() -> str:
    return _BLOCKED


def settings() -> dict:
    """`oda_install` 段，逐格回退到 `INSTALL_DEFAULTS`。每次用现读（铁律 4）。"""
    try:
        from bll.config import load_dwg_config

        raw = (load_dwg_config() or {}).get("oda_install") or {}
    except Exception:  # noqa: BLE001 - 配置读不出就按缺省
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(INSTALL_DEFAULTS)
    url = str(raw.get("url") or "").strip()
    if url:
        out["url"] = url
    hosts = raw.get("hosts")
    if isinstance(hosts, list) and all(isinstance(h, str) and h.strip() for h in hosts) and hosts:
        out["hosts"] = [h.strip().lower() for h in hosts]
    for key in ("min_mb", "max_mb", "timeout_s"):
        try:
            value = float(raw.get(key, out[key]))
        except (TypeError, ValueError, OverflowError):
            continue
        if value > 0 and value != float("inf"):
            out[key] = value
    signer = str(raw.get("signer") or "").strip()
    if signer:
        out["signer"] = signer
    return out


def supported() -> tuple[bool, str]:
    """这台机器能不能一键装：(能, "") 或 (不能, 原因)。"""
    if os.name != "nt":
        return False, SAID_NOT_WINDOWS
    try:
        major = sys.getwindowsversion().major
    except AttributeError:
        return False, SAID_NOT_WINDOWS
    if major < 10:
        return False, SAID_OLD_WINDOWS
    return True, ""


def installers_dir() -> Path:
    """下回来的安装包放哪：`<data_root>/cache/oda/`（不建目录，要建由调用方建）。"""
    from bll.config import data_path

    return data_path("cache", "oda")


def host_allowed(url: str, hosts) -> bool:
    """只认 https、只认名单上的主机（逐字相等，不认子域名、不认带账号密码的地址）。"""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return False
    return parts.hostname.lower() in {str(h).lower() for h in hosts}


def _file_name(url: str) -> str:
    """最后一跳的文件名：只许字母数字点横线下划线、只许 .msi；不像就用固定名字。"""
    name = Path(urlsplit(url).path).name
    if re.fullmatch(r"[A-Za-z0-9._-]{1,120}\.msi", name or ""):
        return name
    return "ODAFileConverter.msi"


def _drop(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def download(dest_dir, *, report=None, should_stop=None, transport=None, conf: dict | None = None) -> tuple:
    """从 ODA 官网把安装包下到 `dest_dir`。返回 (路径, "") 或 (None, 原因)。
    `report(已收字节, 总字节)` 在调用线程上回调（总字节不知道时是 0）。"""
    import httpx

    if transport is None and _BLOCKED:
        return None, _BLOCKED
    conf = conf or settings()
    hosts = conf["hosts"]
    url = conf["url"]
    if not host_allowed(url, hosts):
        return None, "下载地址不是 ODA 官网，没有下载。"
    dest_dir = Path(dest_dir)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _log(f"建目录失败 {dest_dir}: {exc!r}")
        return None, f"下载目录建不起来（{dest_dir}）。"
    min_bytes = int(float(conf["min_mb"]) * 1024 * 1024)
    max_bytes = int(float(conf["max_mb"]) * 1024 * 1024)
    stop = should_stop or (lambda: False)
    try:
        with httpx.Client(trust_env=False, timeout=float(conf["timeout_s"]), transport=transport,
                          follow_redirects=False) as client:
            for _hop in range(_MAX_HOPS):
                with client.stream("GET", url) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        nxt = str(resp.headers.get("location") or "")
                        if not nxt:
                            return None, "ODA 官网没有给出下载地址。"
                        nxt = str(resp.url.join(nxt))
                        if not host_allowed(nxt, hosts):
                            _log(f"跳到了名单外的地址：{urlsplit(nxt).hostname}")
                            return None, "ODA 官网把下载转到了名单外的地址，没有下载。"
                        url = nxt
                        continue
                    if resp.status_code != 200:
                        return None, f"ODA 官网回了 {resp.status_code}，没有下载。"
                    total = int(resp.headers.get("content-length") or 0)
                    if total and not (min_bytes <= total <= max_bytes):
                        return None, SAID_BAD_FILE
                    dest = dest_dir / _file_name(url)
                    part = dest.with_name(dest.name + ".part")
                    got = 0
                    head = b""
                    try:
                        with open(part, "wb") as fh:
                            for chunk in resp.iter_bytes(_CHUNK):
                                if stop():
                                    fh.close()
                                    _drop(part)
                                    return None, SAID_STOPPED
                                if len(head) < len(MSI_MAGIC):
                                    head += chunk[:len(MSI_MAGIC) - len(head)]
                                fh.write(chunk)
                                got += len(chunk)
                                if got > max_bytes:
                                    fh.close()
                                    _drop(part)
                                    return None, SAID_BAD_FILE
                                if report is not None:
                                    report(got, total)
                    except OSError as exc:
                        _log(f"写不下 {part}: {exc!r}")
                        _drop(part)
                        return None, "安装包存不下来（数据盘写不进去）。"
                    if got < min_bytes or (total and got != total) or head != MSI_MAGIC:
                        _drop(part)
                        return None, SAID_BAD_FILE
                    try:
                        os.replace(part, dest)
                    except OSError as exc:
                        _log(f"改名失败 {part}: {exc!r}")
                        _drop(part)
                        return None, "安装包存不下来（数据盘写不进去）。"
                    return dest, ""
            return None, "ODA 官网跳转太多次，没有下载。"
    except httpx.HTTPError as exc:
        _log(f"下载出错：{exc!r}")
        return None, SAID_NO_NET


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def verify_signature(path, *, signer: str = "", run=None) -> tuple[bool, str]:
    """Windows 自己判这份安装包的数字签名：状态 Valid、签名人里有 `signer` 才放行。返回 (行, 原因)。
    `run` 只给测试换掉起 PowerShell 那一下（收命令行，回 (退出码, 输出)）。"""
    signer = str(signer or settings()["signer"]).strip().upper()
    target = str(Path(path))
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:ERPF_ODA_MSI; "
              "Write-Output ([string]$s.Status); Write-Output ([string]$s.SignerCertificate.Subject)")
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]
    if run is None:
        def run(command):
            env = dict(os.environ)
            env["ERPF_ODA_MSI"] = target                 # 路径走环境变量：中文路径、引号都不用转义
            done = subprocess.run(command, capture_output=True, text=True, timeout=60, env=env,
                                  creationflags=_no_window(), stdin=subprocess.DEVNULL)
            return done.returncode, done.stdout or ""
    try:
        code, out = run(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        _log(f"起 PowerShell 验签名失败：{exc!r}")
        return False, SAID_CANT_VERIFY
    lines = [line.strip() for line in str(out or "").splitlines() if line.strip()]
    if code != 0 or not lines:
        _log(f"验签名没出结果：退出码 {code}，输出 {out!r}")
        return False, SAID_CANT_VERIFY
    status = lines[0]
    subject = lines[1].upper() if len(lines) > 1 else ""
    if status != "Valid" or signer not in subject:
        _log(f"签名不对：{status} / {subject}")
        return False, SAID_BAD_SIGNATURE
    return True, ""


def launch_installer(path, *, popen=None):
    """起 ODA 的安装程序（`msiexec /i`，带界面；要管理员时 UAC 由它自己弹）。返回进程对象，调用方轮询它退出。
    剥掉我们自己的 Qt / PyInstaller 环境变量（同 `bll/update/launcher.child_env`）。`popen` 只给测试换。"""
    from bll.update.launcher import child_env

    cmd = ["msiexec.exe", "/i", str(Path(path))]
    return (popen or subprocess.Popen)(cmd, env=child_env(), close_fds=True, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def result_said(code) -> tuple[bool, str]:
    """msiexec 的退出码 → (装好了没有, 一句话)。装好了的那句由调用方接上找到的路径。"""
    try:
        code = int(code)
    except (TypeError, ValueError):
        return False, "ODA 的安装程序没有正常结束。"
    if code in (0, 3010, 1641):
        return True, "ODA 转换器装好了。"
    if code == 1602:
        return False, "ODA 的安装程序被取消了，没有装。"
    if code == 1618:
        return False, "另一个安装程序正在运行，ODA 转换器没有装。"
    if code == 1223:
        return False, "没有同意管理员权限，ODA 转换器没有装。"
    return False, f"ODA 的安装程序没装成（退出码 {code}）。"
