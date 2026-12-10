"""出错时给人看的那一句（铁律 6，2026-10-14 1.0 实战测试版前查缺补漏）。

由来：界面上有七十来处 `f"打不开数据库：{exc}"`、`f"没写成：{exc}"` 这种写法。连库那一路抛的是 `DbUnavailable`，
它的原文本来就是中文人话，照说没错；可同一个口子也接得住别的 OSError——文件被 Excel 占着、盘满、目录不在、
网络断开——它们的原文是 `[Errno 13] Permission denied: 'D:\\…'`、`[WinError 32] 另一个程序正在使用此文件…`，
原样摆到屏幕上就是铁律 6 禁的那种。

`said(exc)` 只做一件事：**原文已经是我们自己写的中文人话就原样交回**（DbUnavailable、各模块 raise 的
ValueError(中文)），否则按异常的种类说一句中文、把原文与类名写进运行记录（`bll/runlog`，没接上时就是 stderr）。
所以把 `{exc}` 换成 `{said(exc)}` 对原来就说得对的那些一个字不变，只改掉漏出来的那几种。
"""
from __future__ import annotations

import errno
import re
import sys

#: 带这些记号的就不是我们写的人话：errno / WinError 编号、Python 的类名与堆栈、英文的系统原文
_RAW = re.compile(r"\[(?:Errno|WinError) ?-?\d+\]|Traceback|\b[A-Z][A-Za-z]+(?:Error|Exception)\b|"
                  r"Errno \d+|errno|0x[0-9A-Fa-f]{6,}")
_CJK = re.compile(r"[\u4e00-\u9fff]")

#: 什么都认不出时的那一句
FALLBACK = "出了意外错误"


def _log(exc: BaseException) -> None:
    try:
        print(f"[errtext] {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - 记不下来就算了
        pass


def is_human(text: str) -> bool:
    """这一句是不是已经能直接给人看（有中文、没有 errno / 类名 / 堆栈这些原文记号）。"""
    text = str(text or "").strip()
    return bool(text) and bool(_CJK.search(text)) and not _RAW.search(text)


#: 加密连接的证书验不过时说的那一句（2026-11-09 安全评估第二期：账号服务、私有配置、明言大脑服务器改走 https）。
#: 那张证书是 Let's Encrypt 的短期证书（6 天一换），本机日期差出几天就验不过，最常见的原因就是这个。
CERT_SAID = "加密连接的证书验不过，这台电脑的日期和时间可能不对"


def cert_failed(exc: BaseException) -> bool:
    """这次连接失败是不是因为对方的证书没验过（顺着异常链找 `ssl.SSLCertVerificationError`）。

    httpx 把 ssl 的错包了两层（httpx.ConnectError ← httpcore.ConnectError ← ssl.SSLCertVerificationError），
    原文里带 `CERTIFICATE_VERIFY_FAILED`；两样都认，链上最多走 8 层。
    """
    import ssl

    seen = 0
    cur: BaseException | None = exc
    while cur is not None and seen < 8:
        if isinstance(cur, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(cur):
            return True
        cur = cur.__cause__ or cur.__context__
        seen += 1
    return False


def missing_drive(path) -> str:
    """`path` 所在的那个盘这台电脑上根本没有时说的那一句（「这台电脑上没有 D 盘」），有、或判不出就交空串。

    2026-11-22：没配过数据盘根的老版本指着 `D:/…`，没有 D 盘的电脑上建文件夹报 FileNotFoundError，
    `said` 照种类说成「文件或文件夹不在了」——人看了以为是哪份文件丢了，其实是整个盘不在。只认盘符（`X:`），
    网络路径、相对路径一律不判。"""
    import os
    from pathlib import PureWindowsPath

    try:
        drive = PureWindowsPath(str(path)).drive
    except Exception:  # noqa: BLE001 - 认不出就不说
        return ""
    if len(drive) != 2 or drive[1] != ":" or not drive[0].isalpha() or os.name != "nt":
        return ""
    try:
        there = os.path.exists(drive + "\\")
    except (OSError, ValueError):
        return ""
    return "" if there else f"这台电脑上没有 {drive[0].upper()} 盘"


def said(exc: BaseException, fallback: str = FALLBACK) -> str:
    """给人看的那一句。已经是人话就原样交回；否则按种类说中文，原文进运行记录。"""
    text = str(exc or "").strip()
    if is_human(text):
        return text
    try:
        from bll.store.dbapi import DbUnavailable
    except Exception:  # noqa: BLE001
        DbUnavailable = ()                                 # noqa: N806
    if DbUnavailable and isinstance(exc, DbUnavailable) and _CJK.search(text):
        return text                                        # 连库那几道诚实闸门的原因（带路径、带库名）原样说
    _log(exc)
    code = getattr(exc, "errno", None)
    winerror = getattr(exc, "winerror", None)
    # 下面几种是盘本身的事（2026-11-17：换公司登录每次都「取配置时出错了」，原因只在运行记录里）。
    # **排在「没有权限」前面**：Windows 把写保护、盘没准备好、CRC 错（19～36）都映射成 EACCES / PermissionError。
    if winerror == 1392:
        return "磁盘上这个文件或文件夹损坏了，读写不了"
    if winerror in (21, 1005, 1006):
        return "那块盘没有准备好，可能被拔掉了"
    if winerror in (23, 483, 1117) or code == errno.EIO:
        return "磁盘读写出错了，盘可能有坏道"
    if winerror == 19 or code == errno.EROFS:
        return "这块盘是只读的，写不进去"
    if winerror == 206 or code == errno.ENAMETOOLONG:
        return "路径太长了"
    if winerror in (225, 226):
        return "被杀毒软件拦下了"
    if isinstance(exc, PermissionError) or code == errno.EACCES or winerror in (5, 32, 33):
        return "没有权限，或文件正被别的程序（比如 Excel、WPS）打开着"
    if isinstance(exc, FileNotFoundError) or code == errno.ENOENT or winerror in (2, 3):
        return "文件或文件夹不在了"
    if code == errno.ENOSPC or winerror == 112:
        return "磁盘满了"
    if isinstance(exc, IsADirectoryError):
        return "那是一个文件夹，不是文件"
    if isinstance(exc, TimeoutError) or winerror in (10060, 121):
        return "等了太久没有回音"
    if isinstance(exc, ConnectionError) or winerror in (10051, 10054, 10061, 10065):
        return "网络连不上"
    if isinstance(exc, UnicodeError):
        return "文字编码认不出"
    if isinstance(exc, MemoryError):
        return "内存不够了"
    return fallback
