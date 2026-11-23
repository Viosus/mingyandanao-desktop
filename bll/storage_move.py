"""更换存储位置：把数据盘根换到另一个文件夹（2026-11-19 用户：「设置里做一个改变存储路径的功能」）。

设置页「高级」那一组「更换存储位置…」：人挑一个文件夹 → `plan()` 判这一下要做什么、能不能做（零写盘）→
人在退出那道闸门上点了 → 后台 `execute()` 拷数据、记新位置（`bll/data_location`）→ 程序关掉重新打开，从此用新位置。

三种做法（`Plan.mode`），全由新文件夹里现在有什么定，不问人第二个问题：
- `copy`：新位置是空的（或还不在）、现在这个数据盘根里有东西——把数据拷过去再换；
- `use`：新位置里已经有一份明言大脑的数据（`erpf.db`、`config\\`、`auth\\` 有一样就算）——直接换用它，现在这份不拷；
- `switch`：现在这个数据盘根不在或是空的（一台没有 D 盘的电脑装上之后就是这样）——没东西可拷，只记新位置。
挑的是盘根（`E:\\`）、或者是一个装着别的东西的文件夹时，**在它下面另起一层**（名字照现在数据盘根的名字），
不往别人的文件夹里倒东西。

口径（别退回去）
1. **拷，不搬**：原来那个文件夹一个字节不动、不删。库里记着的本机路径（导出、没上云的知识库原件、压缩包解出来的成员）
   原样指着原来那一份照样读得到；人确认新位置用着没问题之后自己删。新位置记着「从哪儿搬来的」（`data_location.moved_from`），
   原来那一份删了之后 `blobs._relocated` 按它到新位置找。
2. **不拷 `cache\\blobs`**：那是云端文件的本机副本，随时可清（设置页「清理缓存」清的就是它），动辄几个 GB；
   换过去之后用到哪份再取。别的缓存（`cache\\kb` 还没上云的知识库原件、`cache\\archives` 解出来的压缩包成员、
   `cache\\pasted` 粘贴的图）本机只有那一份，照拷。
3. **库用 SQLite 自己的备份接口拷**（`sqlite3.Connection.backup`）：程序开着、库开着，逐字节拷 `erpf.db` 会拷到一半写着的样子；
   `-wal` / `-shm` 不拷（备份出来的就是完整的一份）。
4. **先拷进新位置里一个临时文件夹（`.erpf-moving-…`），全拷成了再挪出来**：拷到一半出错，删的只是这个我们自己建的临时文件夹，
   新位置原来就是空的；挪出来那一步是同一块盘上的改名，不会半途而废。
5. 拷不过去的文件分两种：运行记录（`logs\\`）、ERP 浏览器档案（`erp_web\\` 里除了 `erp_account.dat`）、
   其余缓存——拷不过去也照换，结果里说几份没拷过去；**别的任何一份拷不过去就整个不换**，说是哪一份、为什么。
6. 不许：网络位置（UNC、映射的网络盘——SQLite 放在网络盘上会坏）、程序自己的文件夹里、现在这个数据盘根里面、写不进去的、
   剩下的地方不够的。都在 `plan()` 里判、一个字不写（写不进去要试写一份再删掉，那一份是我们自己的）。
7. 记新位置在拷完之后、同一个后台活里做：人拷到一半点了退出，程序等它拷完记好再退，下次打开就是新位置。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from bll import data_location

COPY, USE, SWITCH = "copy", "use", "switch"

#: 不拷的（相对数据盘根、按段比、不分大小写）：云端文件的本机副本（口径 2）
_SKIP_DIRS = (("cache", "blobs"),)
#: 库与它的日志文件（口径 3：库另走备份接口）
_DB_NAME = "erpf.db"
_DB_SIDE = ("erpf.db-wal", "erpf.db-shm", "erpf.db-journal")
#: `cache\\` 下这几样本机只有一份，拷不过去就不换（口径 5）；`cache\\` 下别的拷不过去照换
_CACHE_KEEP = ("kb", "archives", "pasted", "inbox")
#: 认「已经是一份明言大脑的数据」用的几样（有一样就算）
_DATA_MARKS = (_DB_NAME, "config", "auth")
#: 看「是不是空的」时不算数的系统文件
_IGNORED = ("desktop.ini", "thumbs.db", "$recycle.bin", "system volume information")
#: 临时文件夹名的前缀（口径 4）
STAGING_PREFIX = ".erpf-moving-"
#: 剩下的地方要比拷的多出这么多才够（留给库长大、缓存、运行记录）
_SPARE_BYTES = 200 * 1024 * 1024
#: 挑盘根或装着别的东西的文件夹时另起的那一层的名字（现在的数据盘根没有名字时用它）
FALLBACK_NAME = "明言大脑电脑版_data"


@dataclass
class Plan:
    """挑了一个文件夹之后要做什么。`problem` 不空 = 不能做（那一句就是原因）。"""

    source: Path
    target: Path
    mode: str = ""
    problem: str = ""
    files: int = 0
    total: int = 0
    question: str = ""
    confirm: str = ""


@dataclass
class Outcome:
    ok: bool
    said: str
    skipped: list = field(default_factory=list)


def size_text(n: int) -> str:
    """字节数 → 「512 KB」「3.4 MB」「1.2 GB」。"""
    n = max(0, int(n or 0))
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024))} KB" if n else "0 KB"
    if n < 1024 ** 3:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 ** 3):.1f} GB"


def _visible_entries(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.name.casefold() not in _IGNORED]
    except OSError:
        return []


def _is_drive_root(path: Path) -> bool:
    return Path(path).parent == Path(path)


def _looks_like_data(folder: Path) -> bool:
    return any((folder / name).exists() for name in _DATA_MARKS)


def _network_like(path: Path) -> bool:
    """网络位置：UNC，或盘符是映射的网络盘（Windows `GetDriveTypeW` = 4）。"""
    text = str(path).replace("/", "\\")
    if text.startswith("\\\\"):
        return True
    if os.name != "nt":
        return False
    drive = os.path.splitdrive(text)[0]
    if not drive:
        return False
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")) == 4
    except Exception:  # noqa: BLE001 - 判不出就不当网络盘
        return False


def _program_dir() -> Path:
    """程序自己的文件夹：源码运行是仓库根，装出来的是安装目录（`_internal` 的上一层）。"""
    import sys

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


#: 「在文件管理器中显示」真起不起资源管理器（2026-11-23）。测试与自检不起外部程序：tests/conftest.py 会话级、
#: `main._isolate_db_for_selftest` 都关；要看起的是哪条命令的用例自己打开、把 `_spawn` 换掉
REVEAL_ENABLED = True


def _spawn(argv: list) -> None:
    """起一个不等它结束的外部程序（资源管理器）。单独一个函数：用例换掉它看命令。"""
    import subprocess

    subprocess.Popen(argv, close_fds=True)  # noqa: S603 - 参数是程序自己拼的固定程序 + 本机路径，不过 shell


def reveal(root: Path | str | None = None) -> tuple[bool, str]:
    """「在文件管理器中显示」（2026-11-23 用户：「现在还是没法在设置里面改数据库的位置，并且能直接在文件管理器里reveal」）：
    打开数据存放的那个文件夹；库在里面就把它选中（一眼看得见数据库是哪一份）。返回 (起没起来, 一句结果 / 原因)。

    只管数据盘根这一个文件夹（程序唯一一个指向本机目录的配置项）——2026-09-15「打开订单文件夹」那一族按库里记的
    本机路径去翻目录的入口照旧没有（`tests/test_no_local_disk_interfaces.py`）。文件夹不在只说不在，**不替人建**
    （2026-09-11：数据根目录写错时把它建出来，就是静默开一个空库）。"""
    from bll import errtext
    from bll.config import data_root

    folder = Path(root) if root is not None else data_root()
    if not folder.is_dir():
        return False, f"「{folder}」不在这台电脑上。"
    db = folder / _DB_NAME
    if not REVEAL_ENABLED:
        return True, f"已在文件管理器中显示「{folder}」。"
    try:
        if os.name == "nt":
            explorer = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "explorer.exe"
            # `/select,` 后面跟路径：打开那个文件夹并选中这一份；库还没建就只打开文件夹
            _spawn([str(explorer), "/select,", str(db)] if db.is_file() else [str(explorer), str(folder)])
        else:
            _spawn(["xdg-open", str(folder)])
    except OSError as exc:
        return False, f"打不开文件管理器：{errtext.said(exc)}"
    return True, f"已在文件管理器中显示「{folder}」。"


def _relative(path: Path, root: Path) -> tuple:
    return tuple(part.casefold() for part in path.relative_to(root).parts)


def _skipped_dir(rel: tuple) -> bool:
    return any(rel[:len(skip)] == skip for skip in _SKIP_DIRS)


def _optional(rel: tuple) -> bool:
    """拷不过去也照换的那几样（口径 5）。"""
    if not rel:
        return False
    if rel[0] == "logs":
        return True
    if rel[0] == "erp_web":
        return rel[-1] != "erp_account.dat"
    if rel[0] == "cache":
        return len(rel) < 2 or rel[1] not in _CACHE_KEEP
    return False


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        check = getattr(os.path, "isjunction", None)
        return bool(check and check(path))
    except OSError:
        return True


def _walk(source: Path):
    """要拷的每一份文件 (绝对路径, 相对段, 大小)。不跟链接与目录联接，不进 `_SKIP_DIRS`，库另算。"""
    if not source.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(source):
        here = Path(dirpath)
        keep = []
        for name in dirnames:
            sub = here / name
            if _is_link(sub) or name.startswith(STAGING_PREFIX):
                continue
            if _skipped_dir(_relative(sub, source)):
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in filenames:
            path = here / name
            rel = _relative(path, source)
            if len(rel) == 1 and (rel[0] == _DB_NAME or rel[0] in _DB_SIDE):
                continue
            if _is_link(path):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            yield path, rel, size


def _measure(source: Path) -> tuple[int, int]:
    files = total = 0
    for _path, _rel, size in _walk(source):
        files += 1
        total += size
    db = source / _DB_NAME
    if db.is_file():
        files += 1
        try:
            total += db.stat().st_size
        except OSError:
            pass
    return files, total


def _writable(folder: Path) -> str:
    """在 `folder`（要建就建）里试写一份再删掉；写得进去交空串，否则交原因。"""
    from bll import errtext

    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f"{STAGING_PREFIX}probe-{os.getpid()}.tmp"
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as exc:
        return errtext.said(exc)
    return ""


def plan(chosen: Path | str, current: Path | str | None = None) -> Plan:
    """人挑了 `chosen` 这个文件夹：判做法与能不能做。不建任何东西（试写那一份写完就删）。"""
    from bll.config import data_root

    source = Path(current) if current is not None else data_root()
    picked = Path(str(chosen or "").strip())
    out = Plan(source=source, target=picked)
    if not str(chosen or "").strip() or not picked.is_absolute():
        out.problem = "没有选文件夹。"
        return out
    if _network_like(picked):
        out.problem = "存储位置不能放在网络位置上。"
        return out
    target = picked
    if _is_drive_root(picked) or (picked.is_dir() and _visible_entries(picked) and not _looks_like_data(picked)):
        target = picked / (source.name or FALLBACK_NAME)
    out.target = target
    if data_location.same_place(target, source):
        out.problem = "现在用的就是这个文件夹。"
        return out
    if data_location.inside(target, source):
        out.problem = "新位置不能放在现在的数据文件夹里面。"
        return out
    if data_location.inside(target, _program_dir()):
        out.problem = "存储位置不能放在程序自己的文件夹里。"
        return out
    if target.is_dir() and _visible_entries(target) and not _looks_like_data(target):
        out.problem = f"「{target}」里已经有别的东西了。"
        return out
    has_data = source.is_dir() and bool(_visible_entries(source))
    if target.is_dir() and _looks_like_data(target):
        out.mode = USE
    elif has_data:
        out.mode = COPY
    else:
        out.mode = SWITCH
    if out.mode == COPY:
        out.files, out.total = _measure(source)
    why = _writable(target)
    if why:
        out.problem = f"「{target}」写不进去：{why}"
        return out
    if out.mode == COPY:
        try:
            free = shutil.disk_usage(target).free
        except OSError:
            free = None
        if free is not None and free < out.total + _SPARE_BYTES:
            out.problem = (f"「{target}」所在的盘只剩 {size_text(free)}，"
                           f"放不下要拷的 {size_text(out.total)}。")
            return out
    if out.mode == COPY:
        out.question = f"把数据拷到「{target}」，重新打开程序？"
        out.confirm = "拷过去"
    elif out.mode == USE:
        out.question = f"换用「{target}」里已有的数据，重新打开程序？"
        out.confirm = "换过去"
    else:
        out.question = f"以后数据存到「{target}」，重新打开程序？"
        out.confirm = "换过去"
    return out


def _backup_db(src: Path, dst: Path) -> None:
    """SQLite 自己的备份接口（口径 3）；拷完核一遍。"""
    source = sqlite3.connect(str(src), timeout=30)
    try:
        target = sqlite3.connect(str(dst))
        try:
            source.backup(target)
            row = target.execute("PRAGMA quick_check").fetchone()
            if not row or str(row[0]).lower() != "ok":
                raise OSError("拷出来的库核不过")
        finally:
            target.close()
    finally:
        source.close()


def execute(the_plan: Plan, *, progress: Optional[Callable[[int, int, str], None]] = None,
            by: str = "") -> Outcome:
    """照 `plan()` 交回的那一份做：拷（`copy`）、记新位置。在后台线程上跑。"""
    from bll import errtext

    if the_plan.problem or the_plan.mode not in (COPY, USE, SWITCH):
        return Outcome(False, the_plan.problem or "没有换存储位置。")
    source, target = the_plan.source, the_plan.target
    skipped: list = []
    if the_plan.mode == COPY:
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return Outcome(False, f"没有换存储位置：「{target}」建不出来：{errtext.said(exc)}")
        staging = target / f"{STAGING_PREFIX}{time.strftime('%Y%m%d%H%M%S')}-{os.getpid()}"
        try:
            failed = _copy_into(source, staging, the_plan.total, progress, skipped)
        except OSError as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return Outcome(False, f"没有换存储位置：{errtext.said(exc)}")
        if failed:
            shutil.rmtree(staging, ignore_errors=True)
            name, why = failed
            return Outcome(False, f"没有换存储位置：「{name}」拷不过去：{why}")
        try:
            for child in list(staging.iterdir()):
                os.replace(child, target / child.name)
            staging.rmdir()
        except OSError as exc:
            return Outcome(False, f"没有换存储位置：拷好的数据挪不到「{target}」：{errtext.said(exc)}")
    else:
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return Outcome(False, f"没有换存储位置：「{target}」建不出来：{errtext.said(exc)}")
    tail = ""
    if the_plan.mode == COPY:
        tail = f"原来那一份（{source}）没删。"
        if skipped:
            tail += f"有 {len(skipped)} 份运行记录、浏览器档案这类文件没拷过去。"
        if (source / "erp_extension").is_dir():
            tail += "浏览器里手动装过的 ERP 助手扩展还指着原来的文件夹。"
    note = f"存储位置换成了「{target}」。" + tail
    try:
        data_location.write(target, moved_from=source if the_plan.mode == COPY else None, by=by, note=note)
    except OSError as exc:
        head = f"数据拷到了「{target}」，" if the_plan.mode == COPY else ""
        return Outcome(False, f"{head}没有换过去：存储位置记不下来：{errtext.said(exc)}")
    if the_plan.mode == COPY:
        said = f"数据拷到了「{target}」，重新打开程序之后用它。" + tail
    else:
        said = f"重新打开程序之后数据存到「{target}」。"
    return Outcome(True, said, skipped)


def _copy_into(source: Path, staging: Path, total: int, progress, skipped: list):
    """拷进临时文件夹。全拷成了交 None；一份要紧的拷不过去交 (名字, 原因)（口径 5）。"""
    from bll import errtext

    staging.mkdir(parents=True, exist_ok=False)
    done = 0
    db = source / _DB_NAME
    if db.is_file():
        try:
            _backup_db(db, staging / _DB_NAME)
        except (OSError, sqlite3.Error) as exc:
            return _DB_NAME, errtext.said(exc) if isinstance(exc, OSError) else "库读不出来"
        try:
            done += db.stat().st_size
        except OSError:
            pass
        _report(progress, done, total, _DB_NAME)
    for path, rel, size in _walk(source):
        dst = staging.joinpath(*path.relative_to(source).parts)
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
        except OSError as exc:
            if _optional(rel):
                skipped.append(str(path))
            else:
                return str(path.relative_to(source)), errtext.said(exc)
        done += size
        _report(progress, done, total, path.name)
    return None


def _report(progress, done: int, total: int, name: str) -> None:
    if not callable(progress):
        return
    try:
        progress(int(done), int(total), str(name))
    except Exception:  # noqa: BLE001 - 报进度出错不能把拷数据拖黄
        pass


def progress_text(done: int, total: int) -> str:
    """拷到哪儿了那一句（设置页那一行）。"""
    if total <= 0:
        return "正在拷数据。"
    pct = min(100, int(done * 100 / total))
    return f"正在拷数据：{size_text(done)} / {size_text(total)}（{pct}%）"
