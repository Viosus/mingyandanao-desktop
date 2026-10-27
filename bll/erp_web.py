"""公司自己的 ERP：侧栏「ERP」用 Edge 开一个独立窗口（2026-10-15）。

由来
----
用户：「我设想的情况是员工可以直接在这个客户端里面登录公司自己的 erp」，第一家要用的厂，ERP 是 LKD 的那一套
（网页版，员工平时用浏览器登录）。评估过三种做法——Edge 独立窗口 / 嵌进页签用 Edge 内核（WebView2）/
嵌进页签用 Qt 自带的 Chromium——用户拍板**先做 Edge 独立窗口**（不用 UKey、没有 Win7 电脑要开 ERP）：
一两天、安装包不变；代价是它不在我们的页签里，ERP 下载的文件不会自动进订单文件夹。

现在
----
- **地址按公司下发**：本厂资料 `config/company.yaml` 的 `erp.url`（同收款户头那一族，`bll/company.py`），
  随包的模板是空的——这个软件不只给一家厂用，哪家的 ERP 地址都不许写进安装包。空着 = 侧栏不摆这一项。
- **Edge 的 app 模式**：`msedge --app=<地址>`，开出来的窗口没有地址栏、没有标签，像一个单独的程序；
  `--user-data-dir` 指到数据盘 `erp_web/<我们的登录账号>`——**每个账号各记各的 ERP 登录**，张三退出之后
  李四打开看不到张三的 ERP；也不碰这台电脑上人自己那份 Edge（书签、别的网站的登录都不混进来）。
- **ERP 的密码我们不存、不填**：登录是人在 ERP 自己的页面上登的，记住的只是 Edge 那份档案里的登录状态。
  已知一件说在明处：LKD 登录页的「记住密码」会把密码转码后存进浏览器、存 30 天（2026-10-15 读它的
  login.js 看到的），勾了它，那一份就落在上面那个目录里。Edge 窗口是它自己的进程，我们删不了它那一格。
- 找不到 Edge 就交给这台电脑的默认浏览器打开，并照实说一句；地址不像网址（不是 http / https、带了
  用户名密码、里面有空格）一律不打开——它会被原样拼进一条命令行。
- 起 Edge 用参数表、不经过 shell，环境剥掉我们自己的 `QT_*` / `_PYI_*`（`bll/update/launcher.child_env`）。
  Edge 窗口是独立进程，我们的程序关了它照开着。
- **ERP 助手扩展跟着带上**（2026-10-27）：电脑版代为更新的扩展装在数据盘 `erp_extension/`（`bll/update/erp_extension`），
  装了就 `--load-extension` 那个文件夹——这份档案是我们建的，没人会去它的扩展管理页手动加载。

测试与自检不起外部程序：`LAUNCH_ENABLED`（tests/conftest.py 会话级、`main._isolate_db_for_selftest` 都关）；
要看命令的用例自己打开它并换掉 `_popen` / `_startfile`。

没做的：嵌进页签（下一步，要先做 WebView2 的样品）；明言AI 没有「打开 ERP」的工具；ERP 里下载的文件
落在 Edge 那份档案自己的下载目录（缺省是 Windows 的「下载」），不进订单文件夹。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

#: 测试与自检全程关掉（tests/conftest.py 会话级兜底、main._isolate_db_for_selftest）：
#: 点一下侧栏就在开发机桌面上弹出一个 Edge 窗口，验证动作不许这样。
LAUNCH_ENABLED = True

#: 本厂资料里这一段的名字（`company.yaml` 的 `erp:`）
SECTION = "erp"
#: Edge 那份档案落在数据盘的哪个目录下（再往下按账号分）
PROFILE_DIR = "erp_web"
#: 网址最长多少个字（再长就不像一个登录页了，多半是贴错了东西）
MAX_URL_CHARS = 2048

_SAFE_PART = re.compile(r"[^\w.\-]")


def configured_url(prof: dict | None = None) -> str:
    """本厂资料里写的 ERP 地址原样（去首尾空白；没写、写的是 TODO 都当没有）。"""
    if prof is None:
        from bll.company import profile

        prof = profile()
    section = (prof or {}).get(SECTION)
    if not isinstance(section, dict):
        return ""
    text = str(section.get("url") or "").strip()
    return "" if text.upper().startswith("TODO") else text


def check_url(url: str) -> str:
    """这个地址能不能交给浏览器打开：能就回空串，不能回一句原因（不带句号）。"""
    text = str(url or "")
    if not text.strip():
        return "没有写"
    if len(text) > MAX_URL_CHARS:
        return f"超过 {MAX_URL_CHARS} 个字"
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return "里面有空格或控制字符"
    try:
        parts = urlsplit(text)
    except ValueError:
        return "认不出是一个网址"
    if parts.scheme.lower() not in ("http", "https"):
        return "不是 http 或 https 开头"
    if "@" in parts.netloc:
        return "地址里带了用户名或密码"
    try:
        host = parts.hostname or ""
    except ValueError:
        host = ""
    if not host:
        return "没有主机名"
    return ""


def _registry_edge() -> list[Path]:
    """注册表 App Paths 里登记的 msedge.exe（本机与当前用户两处）。"""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    found = []
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key) as handle:
                value, _kind = winreg.QueryValueEx(handle, "")
        except OSError:
            continue
        if value:
            found.append(Path(str(value).strip().strip('"')))
    return found


def _known_edge() -> list[Path]:
    """装 Edge 的几个常见位置（注册表没登记时兜底）。"""
    tail = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
    found = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            found.append(Path(base) / tail)
    return found


def find_edge() -> str:
    """这台电脑上 msedge.exe 的完整路径；找不到回空串。"""
    for path in [*_registry_edge(), *_known_edge()]:
        try:
            if path.is_file():
                return str(path)
        except OSError:
            continue
    return ""


def account_name() -> str:
    """Edge 档案按哪个名字分：登录了就是我们的账号名，单机是「本机」，没登录是「未登录」。"""
    try:
        from bll.auth.service import current_identity, load_auth_config

        conf = load_auth_config()
        if not bool(conf.get("enabled", False)):
            return "本机"
        who = current_identity(conf)
    except Exception as exc:  # noqa: BLE001 - 身份读不出就按没登录分，不拦打开
        print(f"[erp_web] 读身份失败：{exc!r}", file=sys.stderr, flush=True)
        return "未登录"
    if who.via == "standalone":
        return "本机"
    if who.authenticated and who.username:
        return who.username
    return "未登录"


def profile_dir(account: str) -> Path:
    """这个账号那份 Edge 档案的目录：`<data_root>/erp_web/<账号>`（名字里只留字母数字汉字与 . - _）。"""
    from bll.config import data_path

    name = _SAFE_PART.sub("_", str(account or "").strip()).lstrip(".") or "本机"
    return data_path(PROFILE_DIR, name)


def edge_command(edge: str, url: str, profile: Path, extension: Path | None = None) -> list[str]:
    """起 Edge app 窗口的参数表（不经过 shell，地址已经过 `check_url`）。

    `extension`（2026-10-27）：电脑版代为更新的 ERP 助手扩展所在的文件夹（`bll/update/erp_extension`）。这份 Edge 档案
    是我们自己建的，人不会去它的扩展管理页里加载扩展，所以用 `--load-extension` 带上（2026-10-26 无头 Edge 156 实测还认）；
    扩展之后的更新由它自己从这个文件夹换上。没装就不带。"""
    cmd = [edge, f"--app={url}", f"--user-data-dir={profile}",
           "--no-first-run", "--no-default-browser-check"]
    if extension is not None:
        cmd.append(f"--load-extension={extension}")
    return cmd


def managed_extension() -> Path | None:
    """电脑版装好的 ERP 助手扩展文件夹；没装（数据盘上没有能读的 manifest.json）回 None。"""
    try:
        from bll.update import erp_extension

        return erp_extension.folder() if erp_extension.installed_version() else None
    except Exception as exc:  # noqa: BLE001 - 读不出就不带扩展，ERP 照开
        print(f"[erp_web] 读 ERP 助手扩展失败：{exc!r}", file=sys.stderr, flush=True)
        return None


def _popen(cmd: list[str]) -> None:
    from bll.update.launcher import child_env

    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    subprocess.Popen(cmd, close_fds=True, creationflags=flags, env=child_env(),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _startfile(url: str) -> None:
    if os.name == "nt":
        os.startfile(url)  # noqa: S606 - 地址已经过 check_url，只认 http / https
    else:
        import webbrowser

        if not webbrowser.open(url):
            raise OSError("没有可用的浏览器")


def open_erp(prof: dict | None = None) -> tuple[bool, str]:
    """打开公司的 ERP。回（打开了没有, 一句结果）——结果只说成没成、为什么（铁律 12）。"""
    url = configured_url(prof)
    if not url:
        return False, "本厂资料里没有 ERP 地址。"
    problem = check_url(url)
    if problem:
        return False, f"本厂资料里的 ERP 地址不对：{problem}。"
    if not LAUNCH_ENABLED:
        return False, "这次没有打开 ERP：外部程序关着。"
    edge = find_edge()
    if edge:
        profile = profile_dir(account_name())
        try:
            profile.mkdir(parents=True, exist_ok=True)
        except OSError as exc:            # 建不出来交给 Edge 自己建；它也建不出来会自己说
            print(f"[erp_web] 建 Edge 档案目录失败：{exc!r}", file=sys.stderr, flush=True)
        try:
            _popen(edge_command(edge, url, profile, managed_extension()))
            return True, "已打开 ERP。"
        except OSError as exc:
            print(f"[erp_web] 起 Edge 失败：{exc!r}", file=sys.stderr, flush=True)
    try:
        _startfile(url)
    except OSError as exc:
        from bll.errtext import said

        return False, f"没打开 ERP：{said(exc)}"
    lead = "没找到 Edge" if not edge else "Edge 没起来"
    return True, f"{lead}，用默认浏览器打开了 ERP。"
