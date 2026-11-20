"""关程序之后由谁来装、装完由谁把程序重新打开（2026-10-11 自动更新）。唯一一处 `subprocess.Popen`。

为什么是一个 .bat 而不是直接起安装器：
- 直接 `Popen(setup.exe)` 会 WinError 740——安装器要管理员（装在 Program Files），必须经 `start` / ShellExecute 起，UAC 那一下躲不掉；
- 安装器改 `ERPF.exe` 与 `_internal\\` 之前，老进程必须真的退干净。脚本先等这个 PID 退出（最多约 90 秒；`timeout` 没有控制台会直接退，
  用 `ping` 等一秒），再起安装器；
- 两行各自跑、**安装器退出码不管、程序一定重开**：人在 UAC 上点「否」（安装器退出码 2 / 5）也不会留下一台没程序的机器；
  用 `&&` 串起来的话拒绝 UAC 就不重开了；
- `/SILENT /NORESTART /SP- /SUPPRESSMSGBOXES /NORESTARTAPPLICATIONS`：静默装、不重启、不弹「要装吗」、不弹消息框、
  **不让 Inno 的 Restart Manager 自己重开程序**（它缺省会，和脚本那一句重开成两份）；`[Run]` 的「立即运行」是 `skipifsilent`，
  所以重开只靠脚本最后那一行；
- 脚本纯 ASCII，中文路径走参数（CreateProcessW 是 Unicode 的；写进 .bat 得按 GBK，Win7 上更不保险）；
- `tasklist` / `find` 写全路径 `%SystemRoot%\\System32\\…`：装了 Git 的机器 PATH 里排在前面的是 GNU find，
  `find /I "ERPF.exe"` 当场报用法错误、等待那一截就形同虚设（2026-10-11 开发机实测）；
- `spawn` 剥掉 `_PYI_*` / `_MEI*` / `QT_*` 环境变量（PyInstaller 6 经 env 传引导状态，继承给新起的程序会把它引到老的临时目录；
  `QT_*` 同 `bll/dwg/channels._run` 那条）；`CREATE_NO_WINDOW`，三路 DEVNULL，脚本自己留一份安装日志。

只在冻结包里用（`variant.is_frozen`）；源码运行永远不走到这里。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

#: 参数：PID、安装包、程序、日志；等老进程退出 → 静默装 → 重开程序
BAT_TEXT = "\r\n".join((
    "@echo off",
    "setlocal",
    'set "PID=%~1"',
    'set "SETUP=%~2"',
    'set "APP=%~3"',
    'set "LOG=%~4"',
    'set "EXE=%~nx3"',
    "set /a N=0",
    ":wait",
    '"%SystemRoot%\\System32\\tasklist.exe" /FI "PID eq %PID%" /NH 2>nul | "%SystemRoot%\\System32\\find.exe" /I "%EXE%" >nul',
    "if errorlevel 1 goto go",
    "set /a N+=1",
    "if %N% GEQ 90 goto go",
    "ping -n 2 127.0.0.1 >nul",
    "goto wait",
    ":go",
    'start "" /wait "%SETUP%" /SILENT /NORESTART /SP- /SUPPRESSMSGBOXES /NORESTARTAPPLICATIONS /LOG="%LOG%"',
    'start "" "%APP%"',
    "endlocal",
    "",
))
BAT_NAME = "erpf-update.cmd"
LOG_NAME = "install.log"

#: 只重开、不装（2026-11-19 设置页「更换存储位置」）：参数 PID、程序；等老进程退出 → 重开。
#: 写进系统临时目录、不写数据盘：要换的正是数据盘，原来那个也可能根本不在（没有 D 盘的电脑）
RESTART_BAT_TEXT = "\r\n".join((
    "@echo off",
    "setlocal",
    'set "PID=%~1"',
    'set "APP=%~2"',
    'set "EXE=%~nx2"',
    "set /a N=0",
    ":wait",
    '"%SystemRoot%\\System32\\tasklist.exe" /FI "PID eq %PID%" /NH 2>nul | "%SystemRoot%\\System32\\find.exe" /I "%EXE%" >nul',
    "if errorlevel 1 goto go",
    "set /a N+=1",
    "if %N% GEQ 90 goto go",
    "ping -n 2 127.0.0.1 >nul",
    "goto wait",
    ":go",
    'start "" "%APP%"',
    "endlocal",
    "",
))
RESTART_BAT_NAME = "erpf-restart.cmd"
_STRIP_ENV_PREFIXES = ("_PYI_", "_MEI", "QT_")


def write_relauncher(dir_: Path) -> Path:
    """把脚本写进 `dir_`（纯 ASCII、CRLF）。"""
    dir_ = Path(dir_)
    dir_.mkdir(parents=True, exist_ok=True)
    bat = dir_ / BAT_NAME
    with open(str(bat), "w", encoding="ascii", newline="") as fh:
        fh.write(BAT_TEXT)
    return bat


def app_exe() -> Path:
    """装完要重开的程序：冻结包就是 ERPF.exe 本身。"""
    return Path(sys.executable).resolve()


def build_command(bat: Path, pid: int, setup: Path, app: Path, log: Path) -> list:
    return ["cmd.exe", "/d", "/c", str(bat), str(int(pid)), str(setup), str(app), str(log)]


def command_line(cmd: list) -> str:
    """把命令表拼成交给 `cmd.exe /c` 的**一整串**：`cmd.exe /d /c ""脚本" "参数"…"`。

    2026-10-11 实测踩到的坑：按参数表起 `cmd /c`，Python 会给带空格 / 中文的每个参数加引号，cmd 看到 `/c` 后面
    以引号开头、里面又不止两个引号，就把**头尾两个引号剥掉**（`cmd /?` 写着这条规矩），脚本路径当场断成两截、
    什么都不跑、一个字不报。外面再套一层引号就是它要的样子。"""
    head, args = list(cmd[:3]), list(cmd[3:])
    inner = " ".join(f'"{a}"' for a in args)
    return " ".join(head) + f' "{inner}"'


def plan(setup_path: Path, dir_: Path | None = None) -> tuple:
    """准备好「关程序之后装」那一下：(命令行, 工作目录)。不起任何进程。"""
    from bll.update.client import updates_dir

    dir_ = Path(dir_) if dir_ is not None else updates_dir()
    bat = write_relauncher(dir_)
    cmd = build_command(bat, os.getpid(), Path(setup_path), app_exe(), dir_ / LOG_NAME)
    return cmd, dir_


def plan_restart(dir_: Path | None = None) -> tuple:
    """准备好「关程序之后重新打开」那一下：(命令行, 工作目录)。不起任何进程。只在冻结包里用。"""
    import tempfile

    dir_ = Path(dir_) if dir_ is not None else Path(tempfile.gettempdir()) / "erpf-restart"
    dir_.mkdir(parents=True, exist_ok=True)
    bat = dir_ / RESTART_BAT_NAME
    with open(str(bat), "w", encoding="ascii", newline="") as fh:
        fh.write(RESTART_BAT_TEXT)
    cmd = ["cmd.exe", "/d", "/c", str(bat), str(int(os.getpid())), str(app_exe())]
    return cmd, dir_


def child_env(env: dict | None = None) -> dict:
    base = dict(os.environ if env is None else env)
    return {k: v for k, v in base.items() if not k.upper().startswith(_STRIP_ENV_PREFIXES)}


def spawn(cmd: list, cwd) -> None:
    """起脚本，不等它（程序随后就退）。只在 `main._run_event_loop` 等完所有线程之后调。"""
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    line = command_line(cmd) if os.name == "nt" else list(cmd)
    subprocess.Popen(line, cwd=str(cwd), creationflags=flags, close_fds=True, env=child_env(),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
