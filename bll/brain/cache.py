# -*- coding: utf-8 -*-
"""点了才下载的录音与补充资料在本机放哪、放多大（2026-09-25 P8a）。

定位
----
客户与会话记录**不存本地副本**（见 `bll/brain/__init__.py`）。这里只是「点了播放 / 打开」之后
下载下来交给系统程序的那几个文件：`<data_root>/cache/brain/<账号>/{audio,files}`。
- **按账号分目录**：同一台机器换人登录，看不到上一个人的录音；
- **有大小上限**（`meetings.audio_cache_max_mb` / `attachment_cache_max_mb`），超了从最旧的删起；
- **目录不进配置**：`tests/test_no_local_disk_interfaces.py` 锁着「指向本地目录的配置全不留」，
  位置由 `data_root` 推出来，就这一处。

测试把模块级的 `_root()` 换成临时目录（`tests/conftest.py::_isolate_brain_cache`），
**测试绝不写进真数据盘**（本仓同类事故已经四回）。
这里的函数只算路径、不建目录；建目录在真正要写文件的那一刻（`client.download_*`）。

补充资料落盘的后缀只认白名单（2026-09-25 复核 R1#4 + R3#1）
------------------------------------------------------------
下载下来的文件会交给 `os.startfile` 用系统程序打开——后缀决定了**谁来打开它**。
服务器上的文件名是上传的人起的（手机端、网页、别的账号都能传），照搬后缀，一份叫
「报价说明.vbs」的文字就会被 Windows 当脚本直接跑起来（复核实测过）。所以：
- 落盘后缀只从 `SAFE_FILE_EXTS` 里挑，那里**只有数据格式**：带宏的 Office（docm / xlsm / pptm）、
  脚本、快捷方式、网页、可执行文件一律不在里面；
- 原文件名的后缀不在白名单时，按服务器登记的 `mime` / `kind`、再按回应的 Content-Type 找一个；
  `kind` 是 text 的最后落 `.txt`；还找不到就不下（`client` 报「这种格式不在电脑上直接打开」）；
- **原文件名只拿来显示**：落盘名 = `<资料 id>_<安全化后的主名>.<白名单后缀>`，主名太长只截主名，
  后缀留着（R1#7：原先整名截断，长文件名连后缀一起截掉，系统就不知道拿什么打开了）。

账号目录名带一截哈希（R1#11）：`<安全化后的账号名>_<原账号名 sha256 前 8 位>`。
Windows 不分大小写、安全化会把几个字符都换成 `_`、太长会截断——只用安全化后的名字，
「Zhang」和「zhang」、「a/b」和「a:b」会落进同一个目录，互相看得见对方的录音。
"""

from __future__ import annotations

import hashlib
import itertools
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Optional

#: 正在写的临时文件后缀；下完才原子改名成正式文件。临时文件名见 `part_path`（每次下载独有）
PART_SUFFIX = ".part"

#: 本进程里第几个临时文件（`next()` 在 GIL 下是原子的，几个线程同时取也不会撞号）
_PART_SEQ = itertools.count(1)

#: 录音的 Content-Type → 后缀（服务器 `audio_files.CONTAINER_MEDIA` 那几种，外加常见别名）
_AUDIO_TYPES = {
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/vnd.wave": "wav",
    "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/m4a": "m4a",
    "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/aac": "aac", "audio/x-aac": "aac", "audio/aacp": "aac",
    "audio/amr": "amr",
    "audio/ogg": "ogg", "audio/opus": "ogg",
    "audio/flac": "flac", "audio/x-flac": "flac",
    "audio/x-ms-wma": "wma",
}

#: 补充资料落盘时允许的后缀：**只有数据格式**（见文件头）。要加先想清楚「双击它会发生什么」。
SAFE_FILE_EXTS = frozenset({
    "pdf", "txt", "csv", "md", "json",
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "heic",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "mp3", "m4a", "wav", "amr", "mp4",
})

#: 补充资料的 MIME / Content-Type → 后缀（值必须都在 SAFE_FILE_EXTS 里，测试锁着）
_FILE_TYPES = {
    "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp",
    "image/bmp": "bmp", "image/heic": "heic",
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/vnd.ms-powerpoint": "ppt",
    "text/plain": "txt", "text/csv": "csv", "text/markdown": "md", "application/json": "json",
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/mpeg": "mp3",
    "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/amr": "amr", "video/mp4": "mp4",
}

#: 服务器登记的资料类型 → 后缀：只收**一种类型只对应一种后缀**的（image / excel 各有几种，靠 mime 定）
_KIND_EXTS = {"pdf": "pdf", "word": "docx", "text": "txt", "audio": "wav"}

#: 是网页的 Content-Type：门户页、登录页、运营商劫持页都长这样，绝不当成资料存进缓存
_HTML_TYPES = ("text/html", "application/xhtml+xml")

#: 落盘名里主名最多留几个字（后缀另算，不截）
NAME_STEM_LIMIT = 100

#: 正在写的临时文件多久之内不删（别把另一场下载写到一半的文件删掉）
_PART_GRACE_S = 3600

_BAD_CHARS = '<>:"/\\|?*'
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                 *(f"LPT{i}" for i in range(1, 10))}


def _log(msg: str) -> None:
    print(f"[brain.cache] {msg}", file=sys.stderr, flush=True)


def _root() -> Path:
    """缓存根：`<data_root>/cache/brain`。测试会把这个函数整个换掉。"""
    from bll.config import data_root

    return data_root() / "cache" / "brain"


def safe_name(text: str, *, fallback: str = "_", limit: int = 80) -> str:
    """一段能当文件 / 目录名的字符串：去掉 Windows 不许的字符与控制字符，不许是 `.` / `..`。"""
    raw = str(text or "")
    out = "".join("_" if (ch in _BAD_CHARS or ord(ch) < 32) else ch for ch in raw)
    out = out.strip().strip(". ")
    if not out or out in (".", ".."):
        return fallback
    if out.split(".")[0].upper() in _WIN_RESERVED:
        out = "_" + out
    return out[:limit]


def user_dir(username: str) -> Path:
    """这个账号的缓存目录（不建）：`<安全化后的账号名>_<原账号名 sha256 前 8 位>`。
    没有账号名时前半截是 `_unknown`，同样带哈希，不和任何人的混。"""
    raw = str(username or "")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return _root() / f"{safe_name(raw, fallback='_unknown', limit=64)}_{digest}"


def audio_dir(username: str) -> Path:
    """录音缓存目录（不建）。"""
    return user_dir(username) / "audio"


def attachment_dir(username: str) -> Path:
    """补充资料缓存目录（不建）。"""
    return user_dir(username) / "files"


def _mime(content_type: str) -> str:
    return str(content_type or "").split(";", 1)[0].strip().lower()


def ext_for_content_type(content_type: str) -> str:
    """录音的 Content-Type → 后缀（不带点）；认不出返回空串（调用方据此报「认不出格式」）。"""
    return _AUDIO_TYPES.get(_mime(content_type), "")


def ext_for_file_type(content_type: str) -> str:
    """补充资料的 Content-Type → 后缀（一定在白名单里）；认不出返回空串。"""
    return _FILE_TYPES.get(_mime(content_type), "")


def is_html(content_type: str) -> bool:
    """回应是不是一张网页（门户页 / 登录页 / 劫持页）。"""
    return _mime(content_type) in _HTML_TYPES


def _split_name(filename: str) -> tuple:
    """(安全化后的主名, 小写后缀)；没有后缀时后缀是空串。"""
    clean = safe_name(filename, fallback="", limit=10_000)
    stem, dot, ext = clean.rpartition(".")
    if not dot:
        return clean, ""
    return stem, ext.strip().lower()


def attachment_ext(filename: Any = "", kind: Any = None, mime: Any = None,
                   content_type: Any = "") -> str:
    """补充资料落盘用哪个后缀（不带点，一定在 `SAFE_FILE_EXTS` 里）；一个都找不到返回空串。

    顺序：原文件名的后缀（在白名单里才用）→ 服务器登记的 mime → 服务器登记的 kind（只收一对一的）
    → 回应的 Content-Type → kind 是 text 落 txt。
    """
    _stem, ext = _split_name(str(filename or ""))
    if ext in SAFE_FILE_EXTS:
        return ext
    by_mime = ext_for_file_type(str(mime or ""))
    if by_mime:
        return by_mime
    k = str(kind or "").strip().lower()
    if k in _KIND_EXTS:
        return _KIND_EXTS[k]
    by_type = ext_for_file_type(str(content_type or ""))
    if by_type:
        return by_type
    return "txt" if k == "text" else ""


def attachment_file_name(aid: int, filename: Any, ext: str) -> str:
    """落盘名 `<id>_<主名>.<后缀>`：主名太长只截主名（后缀留着），没有主名用「附件<id>」。"""
    stem, _old = _split_name(str(filename or ""))
    stem = stem[:NAME_STEM_LIMIT].rstrip(". ") or f"附件{int(aid)}"
    return f"{int(aid)}_{stem}.{ext}"


def part_path(dest: Path) -> Path:
    """这一次下载写到哪个临时文件：`<正式名>.<进程号>-<本进程第几个>-<随机 6 位>.part`（不建）。

    **每次下载独有**（2026-09-25 复核 C5）：原先固定是 `<正式名>.part`，同一份资料连点两下「打开」，
    两次下载写同一个临时文件——Windows 上一方还开着它，另一方改名就撞上共享冲突（WinError 32），
    于是报「存不进本机缓存目录，请检查数据盘空间与权限」，紧接着文件又打开了，那句是假话。
    进程号 + 本进程序号保证同一台机器上不撞；随机那一截防的是进程号被复用时撞上上次崩掉留下的残片。
    结尾仍是 `.part`：`prune` 与 `find_cached` 都按这个后缀认临时文件，一处不用改。
    """
    dest = Path(dest)
    return dest.with_name(f"{dest.name}.{os.getpid()}-{next(_PART_SEQ)}-{secrets.token_hex(3)}"
                          f"{PART_SUFFIX}")


def file_sha256(path: Path) -> str:
    """文件的 sha256（小写十六进制）；读不出返回空串。"""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(block)
    except OSError:
        return ""
    return h.hexdigest()


def cached_ok(path: Path, size_bytes: Optional[int] = None, sha256: str = "") -> bool:
    """缓存里这一份能不能直接用：在、非空，服务器给了大小就比大小，给了 sha256 就比 sha256。"""
    try:
        st = Path(path).stat()
    except OSError:
        return False
    if st.st_size <= 0:
        return False
    if size_bytes is not None and st.st_size != int(size_bytes):
        return False
    if sha256 and file_sha256(Path(path)) != sha256:
        return False
    return True


#: 「来自网络」标记的内容：ZoneId=3 = Internet 区域（Windows 的 Mark of the Web）
_ZONE_IDENTIFIER = "[ZoneTransfer]\r\nZoneId=3\r\n"


def mark_from_internet(path: Path) -> bool:
    """给下下来的补充资料打上 Windows 的「来自网络」标记（NTFS 备用数据流 `:Zone.Identifier`）。

    为什么（2026-09-25 P8a 复核 R3#1 的余项）：资料后缀已经只认白名单，但白名单里收着 doc / xls / ppt
    这类老 Office 格式——它们本身能带宏。浏览器、微信下下来的文件都带这个标记，Office 见到就先开在
    「受保护的视图」里、不跑宏；我们自己下的文件原先没有，于是客户发来的一份带宏的 .xls 在电脑版上
    双击就是满权限打开。**尽力而为**：不是 Windows、盘不是 NTFS（FAT 的 U 盘）、写不进去，都只记一行，
    不拦打开——少一道防护比打不开强，而后缀白名单那一道仍然在。
    """
    if not sys.platform.startswith("win"):
        return False
    try:
        with open(str(path) + ":Zone.Identifier", "w", encoding="ascii", newline="") as fh:
            fh.write(_ZONE_IDENTIFIER)
        return True
    except OSError as exc:
        _log(f"给 {Path(path).name} 打「来自网络」标记没成：{type(exc).__name__}")
        return False


def _files(directory: Path) -> list:
    try:
        return [p for p in Path(directory).iterdir() if p.is_file()]
    except OSError:
        return []


def prune(directory: Path, max_mb: float, *, keep: Iterable[Path] = ()) -> int:
    """目录超过 `max_mb` 就从最旧的（按改动时间）删起，直到不超。返回删了几个。

    `keep` 里的文件不删（刚下完的那一个，哪怕它自己就比上限大，也得先交给人打开）；
    一小时内还在写的 `.part` 不删（可能是另一场下载写到一半）；上限不是正数 = 不限。
    删不掉就跳过并记一行，不抛——清缓存失败不该让「打开录音」失败。
    """
    try:
        limit = float(max_mb) * 1024 * 1024
    except (TypeError, ValueError):
        return 0
    if limit <= 0:
        return 0
    keep_set = set()
    for k in keep:
        try:
            keep_set.add(Path(k).resolve())
        except OSError:
            continue
    entries = []
    total = 0
    now = time.time()
    for p in _files(directory):
        try:
            st = p.stat()
        except OSError:
            continue
        total += st.st_size
        if p.name.endswith(PART_SUFFIX) and now - st.st_mtime < _PART_GRACE_S:
            continue
        try:
            if p.resolve() in keep_set:
                continue
        except OSError:
            continue
        entries.append((st.st_mtime, st.st_size, p))
    if total <= limit:
        return 0
    removed = 0
    for _mtime, size, p in sorted(entries, key=lambda e: e[0]):
        if total <= limit:
            break
        try:
            p.unlink()
        except OSError as exc:
            _log(f"清缓存删不掉 {p.name}：{exc}")
            continue
        total -= size
        removed += 1
    return removed


def find_cached(directory: Path, stem: str) -> Optional[Path]:
    """`<stem>.<任意后缀>` 且非空的那个正式文件（不认 `.part`）；没有返回 None。"""
    for p in _files(directory):
        if p.name.endswith(PART_SUFFIX):
            continue
        if p.stem == stem or p.name.startswith(stem + "."):
            try:
                if p.stat().st_size > 0:
                    return p
            except OSError:
                continue
    return None
