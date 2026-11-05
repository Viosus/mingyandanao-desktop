"""给从网上取回来的文件打 Windows 的「来自网络」标记（Mark of the Web，NTFS 备用数据流 `:Zone.Identifier`）。

定位：浏览器、微信下下来的文件都带这个标记，Office 见到就先开在「受保护的视图」里、不跑宏，
Windows 也会对可执行文件弹一道「来自网络」的提醒。我们自己从 OSS / 明言大脑服务器取回来的文件
原先没有，于是同事放进云端的一份带宏的老版 .xls，在电脑版上双击就是满权限打开。

两处在用：
- `bll/brain/cache.py`（2026-09-25 P8a）：明言大脑会话记录的补充资料，一律打；
- `bll/store/blobs.py`（2026-11-04 安全评估 A7）：从 OSS 取回来落进缓存的文件，**只给能带宏的老格式打**
  （`MACRO_CAPABLE_OLD`）——新格式 .docx / .xlsx 不带宏，打了只会让人每次多点一下「启用编辑」。

**尽力而为**：不是 Windows、盘不是 NTFS（FAT 的 U 盘）、写不进去，都只记一行，不拦打开——
少一道防护比打不开强。只用标准库（销售端服务器拷 bll 快照）。
"""

from __future__ import annotations

import sys
from pathlib import Path

#: 「来自网络」标记的内容：ZoneId=3 = Internet 区域
ZONE_IDENTIFIER = "[ZoneTransfer]\r\nZoneId=3\r\n"

#: 能带宏（或能嵌可执行内容）、又是厂里天天在收的老格式。新格式里能带宏的（.docm / .xlsm 这一族）
#: 根本不交给系统打开（`bll/files_open.BLOCKED_SUFFIXES`），不在这里。
MACRO_CAPABLE_OLD = frozenset({".doc", ".dot", ".xls", ".xlt", ".xla", ".ppt", ".pot", ".pps", ".rtf"})


def _log(msg: str) -> None:
    print(f"[motw] {msg}", file=sys.stderr, flush=True)


def mark_from_internet(path: Path | str) -> bool:
    """给这份文件打上「来自网络」标记。打成了交 True；不是 Windows / 写不进去交 False（只记一行）。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        with open(str(path) + ":Zone.Identifier", "w", encoding="ascii", newline="") as fh:
            fh.write(ZONE_IDENTIFIER)
        return True
    except OSError as exc:
        _log(f"给 {Path(path).name} 打「来自网络」标记没成：{type(exc).__name__}")
        return False


def mark_if_macro_capable(path: Path | str) -> bool:
    """只给能带宏的老格式打标记（见 `MACRO_CAPABLE_OLD`）。不是这几种交 False、什么都不做。"""
    if Path(path).suffix.lower() not in MACRO_CAPABLE_OLD:
        return False
    return mark_from_internet(path)
