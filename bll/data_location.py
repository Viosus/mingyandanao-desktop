"""数据存在哪儿：设置页「更换存储位置」记下的那一个文件夹（2026-11-19 用户：「设置里做一个改变存储路径的功能」）。

定位
    数据盘根（`bll.config.data_root()`）原先只认装机目录里那份 `config/app.yaml` 的 `data_root`——装在 Program Files 下，
    要管理员才改得动，设置页里没有任何地方能换；一台没有 D 盘的电脑装上之后数据盘根指着一个不存在的 `D:/…`。
    现在设置页能换：选好新文件夹、（需要的话）把现在的数据拷过去之后，新位置记在这里这一份小文件里，
    **`bll.config._data_root` 先看它**，没有才照旧看 app.yaml。

存在哪儿：`%ProgramData%\\明言大脑电脑版\\data_root.json`
    - **整台电脑一份，不按 Windows 账号分**：数据盘根原本就是整台电脑一份（app.yaml 在安装目录里）。按账号分的话，
      一个人把数据换到 E 盘之后，同一台电脑上另一个 Windows 账号还照旧往 D 盘那份单机库里记——就是两套数据；
    - 不放数据盘根里（它说的正是数据盘根在哪儿），也不放安装目录（Program Files 普通账号写不进去）；
    - ProgramData 下谁建的文件夹谁能改、别人只能读：建这个文件夹的时候顺手给「Users」组加上修改权限
      （`_open_up`，`icacls`，没成就算了——那时只有建它的那个账号改得动，别的账号读得到、照样生效）。
    - 非 Windows（网页版服务器）上没有这一份：`pointer_file()` 交 None，网页版的数据盘根照旧由 `web/server/boot.py` 定。

口径
    1. **一个进程只读一次**（`chosen_root`）：换了位置要重新打开程序才生效。程序开着时库连接、取件缓存、运行记录都指着
       原来那个文件夹，半路换掉就是一半写在这边一半写在那边。设置页存完立刻关程序、重新打开（`bll/update/launcher`）。
    2. **记着的文件夹不在也照用**（拔掉的移动硬盘、换了盘符）：不许悄悄退回 app.yaml 那一个——那正是 2026-09-11
       「数据根目录写错 = 静默退回空库」那次事故；照用它，`db.connection_status` 会照实说「数据根目录 X 不存在」。
    3. 记下从哪儿搬来的（`moved_from`，最近的在前，最多 `_KEEP_HISTORY` 个）：库里记着的本机路径（导出、
       没上云的知识库原件、压缩包里解出来的成员）还写着原来那个文件夹，`blobs._relocated` 按这份名单换到新位置找。
    4. 只用标准库（`bll.config` 在模块级 import 它，不能反过来 import 配置）。
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

#: 这份小文件所在的文件夹名（ProgramData 下面）与文件名
DIR_NAME = "明言大脑电脑版"
FILE_NAME = "data_root.json"

#: `moved_from` 最多记几个
_KEEP_HISTORY = 8

#: 测试缝：换成一个目录，读写都落在那里（tests/conftest.py 会话级换、`main._isolate_db_for_selftest` 也换）。
#: 为 None 时按 `%ProgramData%` 算。
DIR_OVERRIDE: Path | None = None

#: 本进程启动后第一次读到的那一份（口径 1）。键 "root" 不在 = 还没读过
_FROZEN: dict = {}


def pointer_dir() -> Path | None:
    """这份小文件所在的文件夹；不是 Windows（或认不出 ProgramData）交 None。"""
    if DIR_OVERRIDE is not None:
        return Path(DIR_OVERRIDE)
    if os.name != "nt":
        return None
    base = os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE") or ""
    if not base.strip():
        return None
    return Path(base) / DIR_NAME


def pointer_file() -> Path | None:
    """`%ProgramData%\\明言大脑电脑版\\data_root.json`；没有这一层时交 None。"""
    folder = pointer_dir()
    return None if folder is None else folder / FILE_NAME


def read() -> dict:
    """现在那份小文件里写着什么（不走口径 1 的冻结）。不在 / 读坏 / 不是字典一律交 {}。"""
    path = pointer_file()
    if path is None:
        return {}
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _root_of(data: dict) -> Path | None:
    raw = str(data.get("data_root") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else None


def chosen_root() -> Path | None:
    """设置页选过的数据盘根；没选过交 None（`bll.config._data_root` 照旧看 app.yaml）。

    一个进程只读一次（口径 1）：之后再改这份文件，要重新打开程序才换过去。"""
    if "root" not in _FROZEN:
        _FROZEN["root"] = _root_of(read())
    return _FROZEN["root"]


def pending_root() -> Path | None:
    """小文件里**现在**写着的那一个（重新打开程序之后会用它）；与本进程用着的数据盘根一样、或没写，交 None。"""
    after = _root_of(read())
    if after is None:
        return None
    try:
        from bll.config import data_root

        if same_place(data_root(), after):
            return None
    except Exception:  # noqa: BLE001 - 判不出就当要换
        pass
    return after


def previous_roots() -> list[Path]:
    """数据从哪几个文件夹搬来过（最近的在前）；没有交 []。"""
    out = []
    for raw in read().get("moved_from") or []:
        path = Path(str(raw or "").strip())
        if str(raw or "").strip() and path.is_absolute():
            out.append(path)
    return out


def norm(path: Path | str) -> str:
    """比较两个本机路径用的样子：绝对路径、统一分隔符、Windows 上不分大小写、去掉末尾的分隔符。"""
    text = os.path.normcase(os.path.normpath(os.path.abspath(str(path))))
    return text.rstrip("\\/") or text


def same_place(a: Path | str, b: Path | str) -> bool:
    return norm(a) == norm(b)


def inside(child: Path | str, parent: Path | str) -> bool:
    """`child` 是不是在 `parent` 里面（含就是它本身）。"""
    c, p = norm(child), norm(parent)
    if c == p:
        return True
    return c.startswith(p + os.sep) or (p.endswith(os.sep) and c.startswith(p))


def write(new_root: Path, *, moved_from: Path | None = None, by: str = "", note: str = "") -> Path:
    """记下新的数据盘根（原子写）。返回写到哪儿；写不进去照原样抛 OSError，调用方说原因。

    `note`：换过去之后第一次打开程序时底栏说的那一句（`take_note`；程序一换完就关掉重开，人在这一边看不到结果）。"""
    path = pointer_file()
    if path is None:
        raise OSError("这台电脑上没有地方记存储位置")
    folder = path.parent
    fresh = not folder.is_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if fresh:
        _open_up(folder)
    old = read()
    history = []
    if moved_from is not None:
        history.append(str(moved_from))
    for raw in old.get("moved_from") or []:
        text = str(raw or "").strip()
        if text and not any(same_place(text, h) for h in history) and not same_place(text, new_root):
            history.append(text)
    history = [h for h in history if not same_place(h, new_root)][:_KEEP_HISTORY]
    try:
        from bll.clock import now_str

        when = now_str()
    except Exception:  # noqa: BLE001 - 记不下时间也照记位置
        when = ""
    data = {"data_root": str(new_root), "moved_from": history, "changed_at": when, "changed_by": str(by or "")}
    if note:
        data["note"] = str(note)
    _dump(path, data)
    return path


def _dump(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def take_note() -> str:
    """换过存储位置之后第一次打开程序：交回当时那一句结果、并从小文件里拿掉（只说一次）。

    只在本进程用的正是小文件里写的那一个时才交（换回去了、改过了就不说）。拿不掉照样交，下次再说一遍。"""
    path = pointer_file()
    data = read()
    note = str(data.get("note") or "").strip()
    root = _root_of(data)
    now = chosen_root()
    if path is None or not note or root is None or now is None or not same_place(root, now):
        return ""
    data.pop("note", None)
    try:
        _dump(path, data)
    except OSError:
        pass
    return note


def _open_up(folder: Path) -> None:
    """新建的这个文件夹给「Users」组加上修改权限（口径「存在哪儿」第三条）。没成就算了。"""
    if os.name != "nt" or DIR_OVERRIDE is not None:
        return
    try:
        system = os.environ.get("SystemRoot") or r"C:\Windows"
        exe = str(Path(system) / "System32" / "icacls.exe")
        subprocess.run([exe, str(folder), "/grant", "*S-1-5-32-545:(OI)(CI)M"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except (OSError, subprocess.SubprocessError):
        pass

