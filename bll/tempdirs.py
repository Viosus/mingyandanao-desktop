"""临时目录自己收拾：按前缀删掉临时目录里早就没人用的那几个（2026-11-09）。

定位：程序与测试在系统临时目录里建的工作目录，正常收尾时自己删；没删掉的（进程被杀、Windows 上
只读文件删不掉、自检与测试的沙箱有意留着给人事后看）靠这里在**下一次建同一种目录之前**收拾掉。
纯标准库，bll 与 tests 都能用。

由来：2026-11-09 清开发机 C 盘时 `%TEMP%` 下攒了约 9000 个本项目的目录、12 GB——
`erpf-selftest-*`（`main._isolate_db_for_selftest` 每次建一个、从不删）、`erpf_pytest_session_*`
（`tests/conftest.py` 每轮测试一个）、`erpf_oda_*` / `erpf_lrd_*`（转 DWG 的临时目录，源图纸只读时
rmtree 删不掉又不吭声；那个病同日已在 channels / libredwg 里修了，这里收的是修之前在客户电脑上攒下的）。

口径：
- **只认名字以 `prefix` 开头的目录**，前缀少于 6 个字符一律不认（防手误写成 "" 或 "tmp"）；
  文件、符号链接、Windows 的目录联接（junction）一律不碰。
- **「早就没人用」= 目录本身与里面每一样东西的修改时间都早于 `older_than_s` 秒以前**：只看目录自己的
  修改时间不够——一个跑了几个小时的进程只往深处的库文件里写，目录本身的时间不变。
- 只读文件先去掉只读位再删；被别的进程占着的删不掉就跳过（下次再来）。
- 一次最多删 `limit` 个（第一次遇上几千个积压时别把那一次启动 / 测试拖住太久，剩下的下次接着删）。
- `once=True`（缺省）时同一个进程里同一个目录下同一个前缀只收拾一次。
- **永不抛**：收拾临时目录绝不能成为第二个故障点。
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import time

#: 前缀最短几个字符（再短就可能误伤别的程序的临时目录）
MIN_PREFIX = 6

#: 一次最多删几个
DEFAULT_LIMIT = 300

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

#: 这个进程里收拾过的 (目录, 前缀)
_DONE: set = set()


def _retry_writable(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def remove_tree(path) -> bool:
    """删一棵目录，只读文件也删；删不掉的（被别的程序占着）跳过。删干净了回 True，永不抛。"""
    p = str(path)
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(p, onexc=_retry_writable)
        else:
            shutil.rmtree(p, onerror=_retry_writable)
    except OSError:
        pass
    return not os.path.lexists(p)


def _is_link(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
        return bool(attrs & _REPARSE)
    except OSError:
        return True


def _touched_since(top: str, cutoff: float) -> bool:
    """这棵目录里有没有修改时间晚于 cutoff 的东西（目录本身也算）。读不出的当作有（宁可不删）。"""
    for root, dirs, files in os.walk(top):
        for name in [root] + [os.path.join(root, n) for n in dirs + files]:
            try:
                if os.stat(name, follow_symlinks=False).st_mtime > cutoff:
                    return True
            except OSError:
                return True
    return False


def prune(prefix: str, older_than_s: float, *, parent=None, keep=(),
          limit: int = DEFAULT_LIMIT, once: bool = True) -> int:
    """删掉 `parent`（缺省系统临时目录）下名字以 `prefix` 开头、早就没人用的目录。回删掉了几个。"""
    try:
        if len(prefix or "") < MIN_PREFIX or not older_than_s or older_than_s <= 0 or limit <= 0:
            return 0
        base = os.path.abspath(str(parent) if parent else tempfile.gettempdir())
        key = (os.path.normcase(base), prefix)
        if once:
            if key in _DONE:
                return 0
            _DONE.add(key)
        cutoff = time.time() - float(older_than_s)
        skip = {os.path.normcase(os.path.abspath(str(k))) for k in keep}
        removed = 0
        with os.scandir(base) as it:
            entries = [e for e in it if e.name.startswith(prefix)]
        for entry in entries:
            if removed >= limit:
                break
            try:
                if _is_link(entry) or not entry.is_dir(follow_symlinks=False):
                    continue
                if os.path.normcase(os.path.abspath(entry.path)) in skip:
                    continue
                if entry.stat(follow_symlinks=False).st_mtime > cutoff:
                    continue
                if _touched_since(entry.path, cutoff):
                    continue
                if remove_tree(entry.path):
                    removed += 1
            except Exception:  # noqa: BLE001 - 收拾临时目录不能成为第二个故障点
                continue
        return removed
    except Exception:  # noqa: BLE001
        return 0
