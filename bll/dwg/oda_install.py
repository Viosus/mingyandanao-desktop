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
   之间、开头是 MSI 的魔数（OLE2）才改名；文件名取最后一跳的路径、只许 `*.msi`。
   **先走这台电脑设着的系统代理、连不上再直连**（2026-11-23，`system_proxy` / `_client_options`：浏览器靠代理上得了
   官网、程序原先只直连，就是「连不上 ODA 官网」）；
   2'. `check_file(path)`（2026-11-23，设置页「从文件安装…」）：官网怎么都连不上的机器，人在别的电脑上下好安装包拷过来，
   照样核后缀、大小、魔数、签名，人选的那份不删不改名；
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


def system_proxy() -> str:
    """这台电脑设着的代理：Windows「设置 → 网络 → 代理」里那一个（Clash 这类开了「系统代理」写的就是它），
    或 `HTTPS_PROXY` 这类环境变量。只认 http / https 代理（socks 要另装库）；没有交空串。

    2026-11-23 用户「ODA convertor 因为连不上官网所以下载不了」：这里原先 `trust_env=False`、一律直连，
    而工厂里能上 ODA 官网的电脑多半是靠系统代理出去的（开发机自己就设着 127.0.0.1:7897）——浏览器开得了官网，
    程序直连连不上。用代理不松任何一道闸：每一跳照样只认 https 与名单上的主机，TLS 证书照样验（代理只转发加密后的字节），
    下回来的照样核大小、MSI 魔数与 ODA 的数字签名。"""
    try:
        import urllib.request

        found = urllib.request.getproxies()
    except Exception as exc:  # noqa: BLE001 - 读不出代理设置就当没有
        _log(f"读不出代理设置：{exc!r}")
        return ""
    for key in ("https", "http"):
        val = str(found.get(key) or "").strip()
        if val and "://" not in val:
            val = "http://" + val
        if val.lower().startswith(("http://", "https://")):
            return val
    return ""


def _client_options(transport) -> list[dict]:
    """依次试哪几种连法（`httpx.Client` 的参数）。测试给了 transport 就只用它；
    否则这台电脑设着代理时**先走代理**（浏览器就是这么出去的），连不上再直连——代理软件关了、设置还留着的那种，
    代理那一下当场被拒，很快就落到直连。"""
    if transport is not None:
        return [{"transport": transport}]
    proxy = system_proxy()
    return ([{"proxy": proxy}] if proxy else []) + [{}]


def download(dest_dir, *, report=None, should_stop=None, transport=None, conf: dict | None = None) -> tuple:
    """从 ODA 官网把安装包下到 `dest_dir`。返回 (路径, "") 或 (None, 原因)。
    `report(已收字节, 总字节)` 在调用线程上回调（总字节不知道时是 0）。
    连法见 `_client_options`：走系统代理、直连，都连不上才说「连不上 ODA 官网」。"""
    import httpx

    if transport is None and _BLOCKED:
        return None, _BLOCKED
    conf = conf or settings()
    if not host_allowed(conf["url"], conf["hosts"]):
        return None, "下载地址不是 ODA 官网，没有下载。"
    dest_dir = Path(dest_dir)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _log(f"建目录失败 {dest_dir}: {exc!r}")
        return None, f"下载目录建不起来（{dest_dir}）。"
    stop = should_stop or (lambda: False)
    for opts in _client_options(transport):
        try:
            with httpx.Client(trust_env=False, timeout=float(conf["timeout_s"]), follow_redirects=False,
                              **opts) as client:
                return _fetch(client, conf, dest_dir, report, stop)
        except httpx.TransportError as exc:
            # 连不上、超时、代理拒了：换下一种连法（每一种都从官网那个地址重新起，S3 的签名链接 60 秒就过期）
            how = "走代理" if opts.get("proxy") else "直连"
            _log(f"{how}下载没连上：{exc!r}")
            continue
        except httpx.HTTPError as exc:
            _log(f"下载出错：{exc!r}")
            return None, SAID_NO_NET
    return None, SAID_NO_NET


def _fetch(client, conf: dict, dest_dir: Path, report, stop) -> tuple:
    """用这一个 client 跟着官网的跳转把安装包下下来（`download` 的里面那一半）。
    网络出错照样抛出去（`download` 换下一种连法），抛之前把写到一半的 `.part` 删掉。"""
    hosts = conf["hosts"]
    url = conf["url"]
    min_bytes = int(float(conf["min_mb"]) * 1024 * 1024)
    max_bytes = int(float(conf["max_mb"]) * 1024 * 1024)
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
            except Exception:
                _drop(part)                 # 下到一半网断了：不留半截，交给 download 换下一种连法
                raise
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


SAID_NOT_MSI = "选的不是 .msi 安装包，没有装。"
SAID_NO_FILE = "选的安装包读不到，没有装。"
SAID_PICKED_BAD = "选的不是 ODA 的安装包，没有装。"


def check_file(path, *, conf: dict | None = None, run=None) -> tuple[bool, str]:
    """人自己下好的安装包（「从文件安装…」，2026-11-23）：照官网那条路一样核——后缀 .msi、大小在 `min_mb`～`max_mb`、
    开头是 MSI 魔数、Windows 验得过 ODA 的数字签名，才交给安装程序。返回 (行, 原因)。

    为什么要这一条：程序直连、走代理都连不上 ODA 官网的机器（那条宽带出不了境），装转换器只剩人在别的电脑上
    用浏览器下好、拷过来。我们不替人去别处取（ODA 协议不许随商业软件分发，也不在自己服务器上放一份），
    安装包是人自己从 ODA 那儿拿的，协议也是人在 ODA 的安装程序里点的同意。**人选的那份文件不改名、不删**。"""
    conf = conf or settings()
    target = Path(str(path or ""))
    if target.suffix.lower() != ".msi":
        return False, SAID_NOT_MSI
    try:
        size = target.stat().st_size
        with open(target, "rb") as fh:
            head = fh.read(len(MSI_MAGIC))
    except OSError as exc:
        _log(f"读不了 {target}: {exc!r}")
        return False, SAID_NO_FILE
    min_bytes = int(float(conf["min_mb"]) * 1024 * 1024)
    max_bytes = int(float(conf["max_mb"]) * 1024 * 1024)
    if not (min_bytes <= size <= max_bytes) or head != MSI_MAGIC:
        return False, SAID_PICKED_BAD
    return verify_signature(target, signer=conf["signer"], run=run)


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
