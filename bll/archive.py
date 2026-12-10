"""压缩包：认出来、解到缓存、交回里面的文件（2026-11-18 用户「现在需要可以在所有功能里面读压缩包」）。

**做法：在入口把压缩包换成里面的文件**，下游一个字不用改——整理页、核对框、报价框、眼睛小窗的框
（`bll.check.from_files.expand_paths`）、导入（`bll.sources.importer`）、读文件（`bll.formats.content.read_contents`）、
明言AI 取库里的文件（`bll.ai.file_tools._fetch`）、知识库导入都先过这里。解出来的每一份就是一份普通文件：
按内容判档、PDF 选页、Excel 选工作表、图纸转换、逐片核对都照旧。

几种格式、谁来解：
- **zip / tar / tar.gz / gz / bz2 / xz**：Python 自带的模块解，哪台机器都行；
- **rar / 7z**：交给 7-Zip。**安装包随带一份 7-Zip 26.06**（2026-11-18 用户：「.rar需要能解，安装包可以带」；
  `tools/fetch_7zip.py` 按钉死的 sha256 取回、`ERPF.spec` 打进 `_internal/toolchain/7zip/`，LGPL 要的源码与许可证一起带），
  网页版服务器带它的 Linux 静态版 `7zzs`（`publish_web.sh` 放上去）。随包那份排第一，后面才是机器上已有的：
  装着的 7-Zip（`Program Files\\7-Zip\\7z.exe`）、WinRAR 带的 UnRAR.exe、**Windows 10 1803 起系统自带的
  `System32\\tar.exe`**（libarchive：rar4 / rar5 都认；Windows 10 那一版没带 lzma，常见的 7z 解不开）；Linux 上是
  `/usr/bin` 里的 7zz / 7z / bsdtar / unrar。**只认随包那份与这几个固定的系统位置**，不搜 PATH、不认数据盘——数据盘谁都写得进，
  往那儿放一个同名程序就替下一个解压的人跑了（同 2026-11-09 B10 CAD 转换器那条）。都没有就照实说「这台电脑解不开」。
  交给 7-Zip 时用 `-t` 钉死格式（按内容认出的 rar / rar5 / 7z / zip）：它认得的别的几十种格式（NTFS、WIM、SquashFS…，
  这两年修过好几个漏洞的那几种）的解析器一个都不碰。
- 认格式**只看内容**（魔数），不看后缀（同 `bll/formats/sniff`）；Office 文件也是 zip，`sniff._as_zip` 先认掉。

缓存：解到 `<data_root>/cache/archives/<内容指纹>/`，同一份压缩包（不管叫什么名字、从哪儿来）只解一次；
先解进临时目录、整个换名过去，解到一半断了不会留下半截。**这个目录别手清**：资源页导入压缩包时登记进库的是里面的文件，
没上云之前本机只有这一份（同 `cache/pasted/`、`cache/kb/`；设置页「清缓存」只清 `cache/blobs`）。

几道闸（参数在 `config/sources.yaml` 的 `archive` 段，代码层 `DEFAULTS` 同值）：
- 包里的路径：去掉开头的盘符与斜杠、带 `..` 的不解、Windows 不认的字换成「_」、`CON` 这类保留名前面加「_」；
- 份数、单份大小、加起来多大、压缩包本身多大都有上限，超了的照实说（解压炸弹）；外部程序边解边看目录多大，超了当场停；
- 包里套的压缩包接着解，最多 `max_depth` 层；
- 加了密码的不解（zip 逐份看，rar / 7z 整包），说一句；`__MACOSX`、`._` 开头的、`Thumbs.db` 与扫文件夹跳过的那几种
  （`scanner.skip_patterns`：Office 锁文件、CAD 自动备份…）不收，同拖文件夹进框；
- 外部程序解出来之后再走一遍：链接、跑到目录外面的一律删掉。

零 Qt、不联网、不落库。永不抛：解不开在 `Unpacked.error` 里说人话（铁律 6）。
"""

from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import lzma
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

#: 「从电脑上选」那几扇窗的过滤里摆哪几种压缩包后缀（2026-11-24）。**只管选文件窗里看不看得见**：
#: 认不认是压缩包照旧只看内容（`kind_of`），改了名的、没后缀的照样解
SUFFIXES = ("zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz")

#: 代码层缺省（`config/sources.yaml` 的 `archive` 段读不到时用；用例钉着与模板逐项相等）
DEFAULTS = {
    "max_files": 500,         # 一个压缩包里最多解几份文件
    "max_file_mb": 1024,      # 单份解出来最大多大
    "max_total_mb": 2048,     # 一个压缩包解出来加起来最大多大（压缩包本身也不许超过它）
    "max_depth": 3,           # 包里套的压缩包最多解几层（1 = 只解最外面那一层）
    "timeout_s": 600,         # 交给外部程序解 rar / 7z 时最多等多久
}

_RAR_MAGIC = b"Rar!\x1a\x07"
_7Z_MAGIC = b"7z\xbc\xaf\x27\x1c"
_GZ_MAGIC = b"\x1f\x8b"
_XZ_MAGIC = b"\xfd7zXZ\x00"
_ZIP_MAGIC = b"PK\x03\x04"

#: 解出来的那个目录里记着这一包解出了什么（有它、文件都在才算解好了，下次直接用）
_MANIFEST = ".erpf-archive.json"
_MANIFEST_VERSION = 1

#: 包里不收的（压缩包软件、操作系统自己塞进去的东西，不是单据）
_JUNK_DIRS = frozenset({"__macosx"})
_JUNK_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})

#: Windows 不认的字与保留名
_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.IGNORECASE)
#: 解出来的路径超过这么长就不按包里的目录摆（Windows 老程序认不得 260 以上的路径）
_LONG_PATH = 240

#: 交给 7-Zip 的口令（见 `_command`）
_NO_PASSWORD = "erpf-no-password"

#: 测试与自检的开关：关了就不起外部程序（用例要的是「这台电脑解不开」那条路时用）
EXTERNAL_TOOLS = True


@dataclass
class Unpacked:
    """一个压缩包解出来的结果。"""

    path: str
    kind: str = ""
    #: 解出来的文件（本机路径），照包里的先后
    files: list[str] = field(default_factory=list)
    #: 没解的那几份与原因，每条一句人话
    skipped: list[str] = field(default_factory=list)
    #: 整包没解成的原因（空串 = 解成了，哪怕一份文件都没有）
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


@dataclass
class Expansion:
    """一串路径把压缩包换成里面的文件之后的样子（`expand_paths`）。"""

    files: list[str] = field(default_factory=list)
    #: 一句人话：解开了几个包、各几份、哪几份没解（没有压缩包时是空串）
    said: str = ""
    #: 解开了的压缩包（按放进来的先后，含包里套的）
    unpacked: list[Unpacked] = field(default_factory=list)
    #: 解出来的文件 → 它是从哪个压缩包里出来的（给人看的名字）
    origin: dict[str, str] = field(default_factory=dict)
    #: 解不开、照原样留在 `files` 里的压缩包 → 那一句原因（「压缩包「x」解不开：…」）
    failed: dict[str, str] = field(default_factory=dict)
    #: 这一趟一共解出了几份、多少字节（包里套包时每一层各有上限，乘起来还是能炸，所以这一趟另有一道总的上限）
    spent_files: int = 0
    spent_bytes: int = 0

    @property
    def any_archive(self) -> bool:
        return bool(self.unpacked) or bool(self.said)


# ---------------------------------------------------------------- 配置

def settings() -> dict:
    """`config/sources.yaml` 的 `archive` 段盖在 `DEFAULTS` 上（升级上来的机器那份没有这一段，照缺省）。"""
    out = dict(DEFAULTS)
    try:
        from bll.config import load_sources_config

        got = (load_sources_config() or {}).get("archive") or {}
    except Exception:  # noqa: BLE001 - 读不到配置照缺省
        got = {}
    if isinstance(got, dict):
        for key in DEFAULTS:
            value = got.get(key)
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if number > 0:
                out[key] = number
    return out


def cache_root() -> Path:
    from bll.config import data_path

    return data_path("cache", "archives")


def is_member(path: str | Path) -> bool:
    """这份文件是不是从某个压缩包里解出来的（落在 `cache_root()` 下面）。"""
    try:
        root = os.path.normcase(os.path.abspath(str(cache_root())))
        here = os.path.normcase(os.path.abspath(str(path)))
        return os.path.commonpath([root, here]) == root and here != root
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- 认

def kind_of_head(head: bytes) -> str:
    """只看开头那几百字节判：rar / 7z / gz / bz2 / xz / tar；zip 要往里看一眼，交给 `kind_of`。不是返回 ""。"""
    if not head:
        return ""
    if head.startswith(_RAR_MAGIC):
        return "rar"
    if head.startswith(_7Z_MAGIC):
        return "7z"
    if head.startswith(_XZ_MAGIC):
        return "xz"
    if head.startswith(_GZ_MAGIC) and len(head) > 2 and head[2] == 8:
        return "gz"
    if (head.startswith(b"BZh") and len(head) >= 10 and head[3:4] in b"123456789"
            and head[4:10] in (b"1AY&SY", b"\x17rE8P\x90")):
        return "bz2"
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar"
    return ""


def zip_is_archive(names) -> tuple[bool, str]:
    """一个 zip 里装的这些名字：是一个压缩包（交回 True），还是一份 Office / OpenDocument 文件（交回 False 与原因）。

    xlsx / docx / pptx / xlsb 在 `sniff._as_zip` 里先认掉了，这里只管剩下的：OpenDocument（ods / odt，
    第一份叫 `mimetype`）与 epub——它们也是 zip，按压缩包解出来是一堆 XML，不是单据。"""
    names = list(names or [])
    lowered = {str(n).lower() for n in names}
    if "mimetype" in lowered and any(n.lower().startswith(("content.xml", "meta-inf/")) for n in names):
        if any(n.lower() == "content.xml" for n in names):
            return False, "这是一份 OpenDocument 文件（WPS / LibreOffice 存的 ods / odt），程序读不了。"
        return False, "这是一份电子书（epub），程序读不了。"
    if "[content_types].xml" in lowered:
        return False, "这是一份 Office 文件，程序认不出是哪一种。"
    return True, ""


def kind_of(path: str | Path) -> str:
    """这份文件是不是压缩包、是哪一种（zip / rar / 7z / tar / gz / bz2 / xz）。不是返回 ""。永不抛。"""
    p = Path(str(path))
    try:
        with p.open("rb") as fh:
            head = fh.read(512)
    except OSError:
        return ""
    if head.startswith(_ZIP_MAGIC):
        try:
            with zipfile.ZipFile(str(p)) as z:
                names = z.namelist()
        except Exception:  # noqa: BLE001 - 打不开的 zip：当压缩包，解的时候照实说
            return "zip"
        if any(str(n).startswith(("xl/", "word/", "ppt/")) for n in names):
            return ""
        archive_like, _why = zip_is_archive(names)
        return "zip" if archive_like else ""
    return kind_of_head(head)


# ---------------------------------------------------------------- 解（对外）

def expand_paths(paths, *, names: dict | None = None, cfg: dict | None = None,
                 keep_members: bool = False) -> Expansion:
    """一串路径里的压缩包换成里面的文件，别的照原样（先后不变）。永不抛。

    `names`：路径 → 给人看的名字（云端取回的文件本机叫哈希名，调用方把库里的原名带过来）。
    解不开的压缩包**照原样留在清单里**：下游照旧看得见它（框里摆着、导入时只登记），原因在 `said`。
    `keep_members`（2026-11-24，核对框读文件时传）：本身就是从某个压缩包里解出来的压缩包（框里放进来时套得比
    `max_depth` 还深、没再解的那一个）不在这里再解一层——再解的话读出来的是它里面的文件，框里摆着的那一行对不上任何一份，
    跑完核对那一行就从框里消失了；照原样留着、原因记进 `failed`。
    """
    cfg = cfg or settings()
    out = Expansion()
    lines: list[str] = []
    for raw in paths or []:
        p = Path(str(raw))
        if not p.is_file() or not kind_of(p):
            out.files.append(str(raw))
            continue
        label = _label(p, names)
        if keep_members and is_member(p):
            out.files.append(str(raw))
            line = f"里面套的压缩包「{label}」超过 {cfg['max_depth']} 层，没再解"
            out.failed[str(raw)] = line + "。"
            lines.append(line)
            continue
        _expand_one(p, label, 1, cfg, out, lines)
    out.said = "；".join(lines) + ("。" if lines else "")
    return out


def unpack(path: str | Path, *, cfg: dict | None = None) -> Unpacked:
    """解一个压缩包（只解这一层）。同一份内容第二次直接交回上次解好的。永不抛。"""
    cfg = cfg or settings()
    p = Path(str(path))
    kind = kind_of(p)
    out = Unpacked(path=str(p), kind=kind)
    if not kind:
        out.error = "不是压缩包。"
        return out
    try:
        size = p.stat().st_size
    except OSError as exc:
        out.error = f"读不了（{exc.strerror or '打不开'}）。"
        return out
    cap = int(cfg["max_total_mb"]) * 1024 * 1024
    if size > cap:
        out.error = f"太大了（{_mb(size)}，超过上限 {cfg['max_total_mb']} MB），没有解。"
        return out
    try:
        digest = _sha256(p)
    except OSError as exc:
        out.error = f"读不了（{exc.strerror or '打不开'}）。"
        return out
    final = cache_root() / digest[:24]
    with _lock_for(digest):
        done = _read_manifest(final)
        if done is not None:
            out.files = [str(final / rel) for rel in done.get("files") or []]
            out.skipped = list(done.get("skipped") or [])
            return out
        try:
            final.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            out.error = f"解不开：缓存目录建不了（{exc.strerror or exc}）。"
            return out
        tmp = final.parent / f"{final.name}.part-{uuid.uuid4().hex[:8]}"
        try:
            tmp.mkdir()
            rels, skipped, error = _extract(p, kind, tmp, cfg)
            if error:
                out.error = error
                return out
            _write_manifest(tmp, kind, rels, skipped)
            if final.exists():
                shutil.rmtree(final, ignore_errors=True)     # 上次留下的残局（没有清单）
            os.replace(tmp, final)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，交回人话
            print(f"[archive] 解 {p} 没成: {exc!r}", file=sys.stderr, flush=True)
            out.error = out.error or "解不开（可能损坏了）。"
            return out
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
        out.files = [str(final / rel) for rel in rels]
        out.skipped = skipped
        return out


def tools_for(kind: str) -> list[tuple[str, Path]]:
    """这台机器上能解这一种的外部程序 [(风格, 路径)…]，按先后试：随包的 7-Zip 在前，其后只认固定的系统位置（见文件头）。"""
    if not EXTERNAL_TOOLS:
        return []
    wanted = {"rar": ("7z", "unrar", "bsdtar"), "7z": ("7z", "bsdtar"), "zip": ("7z", "bsdtar")}.get(kind, ())
    found: dict[str, list[Path]] = {"7z": [], "unrar": [], "bsdtar": []}
    for style, exe in _tool_candidates():
        try:
            if exe.is_file() and exe not in found[style]:
                found[style].append(exe)
        except OSError:
            continue
    return [(style, exe) for style in wanted for exe in found[style]]


# ---------------------------------------------------------------- 解（内部）

def _expand_one(p: Path, label: str, depth: int, cfg: dict, out: Expansion, lines: list[str]) -> None:
    who = f"压缩包「{label}」" if depth == 1 else f"里面套的压缩包「{label}」"
    if (out.spent_files >= int(cfg["max_files"])
            or out.spent_bytes >= int(cfg["max_total_mb"]) * 1024 * 1024):
        # 这一趟已经解出这么多了：后面的压缩包不再解（照原样留在清单里）
        out.files.append(str(p))
        line = f"{who}没再解：这一次解出来的已经超过上限（{cfg['max_files']} 份或 {cfg['max_total_mb']} MB）"
        out.failed[str(p)] = line + "。"
        lines.append(line)
        return
    got = unpack(p, cfg=cfg)
    if not got.ok:
        out.files.append(str(p))
        line = f"{who}{got.error.rstrip('。')}"
        out.failed[str(p)] = line + "。"
        lines.append(line)
        return
    out.unpacked.append(got)
    out.spent_files += len(got.files)
    for f in got.files:
        try:
            out.spent_bytes += os.stat(f).st_size
        except OSError:
            continue
    slot = len(lines)
    lines.append("")                      # 先占位：外层那一句排在它里面套的那几句前面
    inner_files = 0
    nested_deep: list[str] = []
    for f in got.files:
        fp = Path(f)
        if kind_of(fp):
            if depth < int(cfg["max_depth"]):
                _expand_one(fp, fp.name, depth + 1, cfg, out, lines)
                continue
            nested_deep.append(fp.name)
        out.files.append(f)
        out.origin[f] = label
        inner_files += 1
    if got.files:
        bit = f"{who}解开了 {inner_files} 份" if inner_files else f"{who}里只有压缩包"
    elif got.skipped:
        bit = f"{who}里一份都没解出来"
    else:
        bit = f"{who}里没有文件"
    tails = list(got.skipped)
    if nested_deep:
        tails.append(f"里面套的压缩包超过 {cfg['max_depth']} 层，没再解：" + "、".join(nested_deep[:5])
                     + ("等" if len(nested_deep) > 5 else ""))
    lines[slot] = bit + ("（" + "；".join(tails) + "）" if tails else "")


def _extract(p: Path, kind: str, dest: Path, cfg: dict) -> tuple[list[str], list[str], str]:
    """解进 `dest`。交回 (解出来的相对路径, 没解的说明, 整包没成的原因)。"""
    if kind == "zip":
        rels, skipped, error, fallback = _extract_zip(p, dest, cfg)
        if not fallback:
            return rels, skipped, error
        # Python 解不了的压缩方法（Deflate64 这类）：整包交给外部程序
        _clear(dest)
        return _extract_external(p, kind, dest, cfg)
    if kind in ("tar", "gz", "bz2", "xz"):
        return _extract_tar_or_single(p, kind, dest, cfg)
    return _extract_external(p, kind, dest, cfg)


def _extract_zip(p: Path, dest: Path, cfg: dict) -> tuple[list[str], list[str], str, bool]:
    try:
        z = zipfile.ZipFile(str(p))
    except zipfile.BadZipFile:
        return [], [], "打不开（可能损坏了，或者是分卷压缩包的一部分）。", False
    except UnicodeDecodeError:
        return [], [], "", True                  # 标了 UTF-8 的名字其实不是 UTF-8（有的压缩软件这么存）：交给外部程序
    except OSError as exc:
        return [], [], f"读不了（{exc.strerror or '打不开'}）。", False
    rels: list[str] = []
    skipped: list[str] = []
    locked: list[str] = []
    unsafe: list[str] = []
    budget = _Budget(cfg)
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        for info in infos:
            name = _zip_name(info)
            parts = _safe_parts(name)
            if parts is None:
                unsafe.append(name)
                continue
            if _junk(parts):
                continue
            if info.flag_bits & 0x1:
                locked.append(parts[-1])
                continue
            why = budget.admit(info.file_size)
            if why:
                skipped.append(why)
                if budget.stopped:
                    break
                continue
            target = _target(dest, parts, len(rels))
            try:
                with z.open(info) as src:
                    _copy_capped(src, target, budget)
            except NotImplementedError:
                return [], [], "", True          # 压缩方法 Python 不认 → 交给外部程序
            except _TooBig as exc:
                _unlink(target)
                skipped.append(str(exc))
                if budget.stopped:
                    break
                continue
            except (zipfile.BadZipFile, OSError, EOFError, zlib.error) as exc:
                _unlink(target)
                skipped.append(f"{parts[-1]} 解不出来（{_why(exc)}）")
                continue
            rels.append(target.relative_to(dest).as_posix())
    if locked:
        skipped.append(f"{len(locked)} 份加了密码，没解：" + _few(locked))
    if unsafe:
        skipped.append(f"{len(unsafe)} 份路径不安全（带「..」），没解：" + _few(unsafe))
    if not rels and locked and not unsafe and len(skipped) == 1:
        return [], [], "加了密码，没有解。", False
    return rels, skipped, "", False


def _zip_name(info: zipfile.ZipInfo) -> str:
    """zip 里一份文件的名字：标了 UTF-8 的照用；有 Info-ZIP 的 Unicode 路径就用它；
    都没有时 Python 按 cp437 解的那一串退回原字节，先试 UTF-8、再试 GBK（中文 Windows 自带的压缩、WinRAR 存的 zip）。"""
    name = info.filename
    if not info.flag_bits & 0x800:
        uni = _unicode_extra(info.extra)
        if uni:
            name = uni
        else:
            try:
                raw = name.encode("cp437")
            except UnicodeEncodeError:
                raw = None
            if raw is not None:
                for enc in ("utf-8", "gbk"):
                    try:
                        name = raw.decode(enc)
                        break
                    except UnicodeDecodeError:
                        continue
    return name.replace("\\", "/")


def _unicode_extra(extra: bytes) -> str:
    """Info-ZIP Unicode Path 扩展字段（0x7075）里的 UTF-8 名字；没有返回 ""。"""
    i = 0
    data = bytes(extra or b"")
    while i + 4 <= len(data):
        tag = int.from_bytes(data[i:i + 2], "little")
        size = int.from_bytes(data[i + 2:i + 4], "little")
        body = data[i + 4:i + 4 + size]
        if tag == 0x7075 and len(body) > 5 and body[0] == 1:
            try:
                return body[5:].decode("utf-8")
            except UnicodeDecodeError:
                return ""
        i += 4 + size
    return ""


def _extract_tar_or_single(p: Path, kind: str, dest: Path, cfg: dict) -> tuple[list[str], list[str], str]:
    budget = _Budget(cfg)
    try:
        tf = tarfile.open(str(p), "r:*")
    except tarfile.ReadError:
        tf = None
    except (OSError, EOFError, lzma.LZMAError) as exc:
        return [], [], f"打不开（{_why(exc)}）。"
    if tf is None:
        if kind == "tar":
            return [], [], "打不开（可能损坏了）。"
        return _extract_single(p, kind, dest, budget)
    rels: list[str] = []
    skipped: list[str] = []
    unsafe: list[str] = []
    others = 0
    with tf:
        try:
            for member in tf:
                if member.isdir():
                    continue
                if not member.isfile():
                    others += 1                      # 链接、设备文件：不是单据，也可能指到外面去
                    continue
                parts = _safe_parts(member.name)
                if parts is None:
                    unsafe.append(member.name)
                    continue
                if _junk(parts):
                    continue
                why = budget.admit(member.size)
                if why:
                    skipped.append(why)
                    if budget.stopped:
                        break
                    continue
                src = tf.extractfile(member)
                if src is None:
                    continue
                target = _target(dest, parts, len(rels))
                try:
                    with src:
                        _copy_capped(src, target, budget)
                except _TooBig as exc:
                    _unlink(target)
                    skipped.append(str(exc))
                    if budget.stopped:
                        break
                    continue
                rels.append(target.relative_to(dest).as_posix())
        except (tarfile.TarError, OSError, EOFError, lzma.LZMAError, zlib.error) as exc:
            if not rels:
                return [], [], f"打不开（{_why(exc)}）。"
            skipped.append(f"后面的内容读不出来（{_why(exc)}）")
    if unsafe:
        skipped.append(f"{len(unsafe)} 份路径不安全（带「..」），没解：" + _few(unsafe))
    if others:
        skipped.append(f"{others} 个链接或特殊文件没解")
    return rels, skipped, ""


def _extract_single(p: Path, kind: str, dest: Path, budget: "_Budget") -> tuple[list[str], list[str], str]:
    """单独压缩的一份文件（a.pdf.gz 这种，不是 tar）：解出来就一份。名字取 gzip 头里记的原名，没有就去掉后缀。"""
    opener = {"gz": gzip.open, "bz2": bz2.open, "xz": lzma.open}[kind]
    name = _gzip_name(p) if kind == "gz" else ""
    if not name:
        stem = p.name
        for suffix in (".gz", ".gzip", ".bz2", ".xz", ".tgz"):
            if stem.lower().endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        name = stem if stem and stem != p.name else (p.stem or "解出来的文件")
    parts = _safe_parts(name) or ["解出来的文件"]
    target = _target(dest, parts[-1:], 0)
    try:
        with opener(str(p), "rb") as src:
            _copy_capped(src, target, budget)
    except _TooBig as exc:
        _unlink(target)
        return [], [], str(exc) + "。"
    except (OSError, EOFError, lzma.LZMAError, zlib.error) as exc:
        _unlink(target)
        return [], [], f"打不开（{_why(exc)}）。"
    return [target.relative_to(dest).as_posix()], [], ""


def _gzip_name(p: Path) -> str:
    """gzip 头里记的原文件名（FNAME），没有返回 ""。"""
    try:
        with p.open("rb") as fh:
            head = fh.read(4096)
    except OSError:
        return ""
    if len(head) < 10 or not head[3] & 0x08:
        return ""
    i = 10
    if head[3] & 0x04 and len(head) >= 12:
        i += 2 + int.from_bytes(head[10:12], "little")
    end = head.find(b"\x00", i)
    if end < 0:
        return ""
    raw = head[i:end]
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc).replace("\\", "/").split("/")[-1]
        except UnicodeDecodeError:
            continue
    return ""


# ---- 外部程序（rar / 7z）

def _bundled_7z() -> list[Path]:
    """随包带的 7-Zip（`tools/fetch_7zip.py` 取回，`ERPF.spec` 打进 `_internal/toolchain/7zip/`）。

    装出来的程序在安装目录里（Program Files，普通用户写不进）；源码跑时是仓库里的 `packaging/7zip/`
    （开发机；网页版服务器上 `publish_web.sh` 把 Linux 那份 `linux/7zzs` 一起放上去）。
    """
    out: list[Path] = []
    if os.name == "nt":
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            out.append(Path(meipass) / "toolchain" / "7zip" / "7z.exe")
        if getattr(sys, "frozen", False):
            out.append(Path(sys.executable).resolve().parent / "_internal" / "toolchain" / "7zip" / "7z.exe")
    if not getattr(sys, "frozen", False):
        base = Path(__file__).resolve().parents[1] / "packaging" / "7zip"
        out.append(base / "7z.exe" if os.name == "nt" else base / "linux" / "7zzs")
    return out


def _tool_candidates() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = [("7z", exe) for exe in _bundled_7z()]
    if os.name == "nt":
        roots = []
        for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            value = os.environ.get(key)
            if value and value not in roots:
                roots.append(value)
        for root in roots:
            out.append(("7z", Path(root) / "7-Zip" / "7z.exe"))
        for root in roots:
            out.append(("unrar", Path(root) / "WinRAR" / "UnRAR.exe"))
        system = os.environ.get("SystemRoot") or r"C:\Windows"
        out.append(("bsdtar", Path(system) / "System32" / "tar.exe"))
    else:
        for folder in ("/usr/bin", "/usr/local/bin", "/bin"):
            out.append(("7z", Path(folder) / "7zz"))
            out.append(("7z", Path(folder) / "7z"))
        for folder in ("/usr/bin", "/usr/local/bin", "/bin"):
            out.append(("unrar", Path(folder) / "unrar"))
        for folder in ("/usr/bin", "/usr/local/bin", "/bin"):
            out.append(("bsdtar", Path(folder) / "bsdtar"))
    return out


def _seven_type(archive: Path, kind: str) -> str:
    """交给 7-Zip 时钉死按哪一种格式读（`-t`，理由见文件头）。rar 在 7-Zip 里分老格式与 rar5 两个解析器。"""
    if kind == "rar":
        try:
            with open(archive, "rb") as f:
                head = f.read(8)
        except OSError:
            head = b""
        return "rar5" if head.startswith(_RAR_MAGIC + b"\x01\x00") else "rar"
    return {"7z": "7z", "zip": "zip"}.get(kind, "")


def _command(style: str, exe: Path, archive: Path, dest: Path, kind: str = "") -> list[str]:
    if style == "7z":
        # 给一个不会对上的口令：没加密的包它不管，加了密的照「口令不对」报错退出（不传 -p 它会停下来问）
        # rar 的字典最大能到 64 GB，7-Zip 缺省肯为它占 4 GB 内存：压到 1 GB（客户的 rar 缺省字典 32 MB；
        # 网页版那台服务器一个进程最多 700 MB，一份故意造大的 rar 不该把它拖垮）
        typed = _seven_type(archive, kind)
        extra = [f"-t{typed}"] if typed else []
        if typed in ("rar", "rar5"):
            extra.append("-smemx1g")
        return [str(exe), "x", "-y", "-bd", "-p" + _NO_PASSWORD, *extra, f"-o{dest}", "--", str(archive)]
    if style == "unrar":
        return [str(exe), "x", "-y", "-p-", "-idq", str(archive), str(dest) + os.sep]
    return [str(exe), "-x", "-f", str(archive), "-C", str(dest)]


def _extract_external(p: Path, kind: str, dest: Path, cfg: dict) -> tuple[list[str], list[str], str]:
    tools = tools_for(kind)
    if not tools:
        if kind == "7z":
            return [], [], "解不开：这台电脑上没有能解 7z 的程序。"
        return [], [], f"解不开：这台电脑上没有能解 {kind} 的程序。"
    last = ""
    for style, exe in tools:
        _clear(dest)
        code, text, why = _run_watched(_command(style, exe, p, dest, kind), dest, cfg)
        if why:
            _clear(dest)
            return [], [], why
        rels, unsafe = _collect(dest)
        if code == 0 or (style in ("7z", "unrar") and code == 1):
            return _finish_external(rels, unsafe, cfg)
        if _locked_text(text):
            _clear(dest)
            return [], [], "加了密码，没有解。"
        if rels:
            out_rels, skipped, error = _finish_external(rels, unsafe, cfg)
            skipped.append("有的文件没解出来")
            return out_rels, skipped, error
        last = text
    print(f"[archive] 外部程序解不开 {p}: {last[-500:]!r}", file=sys.stderr, flush=True)
    if kind == "7z" and not any(style == "7z" for style, _exe in tools):
        return [], [], "解不开（可能损坏了；没装 7-Zip 的电脑解不了常见的 7z）。"
    return [], [], "解不开（可能损坏了，或者是分卷压缩包的一部分）。"


def _finish_external(rels: list[str], unsafe: int, cfg: dict) -> tuple[list[str], list[str], str]:
    skipped: list[str] = []
    keep: list[str] = []
    for rel in rels:
        parts = [s for s in rel.split("/") if s]
        if _junk(parts):
            continue
        keep.append(rel)
    limit = int(cfg["max_files"])
    if len(keep) > limit:
        skipped.append(f"超过 {limit} 份，只收了前 {limit} 份")
        keep = keep[:limit]
    if unsafe:
        skipped.append(f"{unsafe} 个链接或指到外面的文件没收")
    return keep, skipped, ""


def _run_watched(cmd: list[str], dest: Path, cfg: dict) -> tuple[int, str, str]:
    """起外部程序，边跑边看目录多大、多少份；超了上限或超时就停掉。交回 (退出码, 输出, 停掉的原因)。"""
    from bll.update.launcher import child_env

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    cap = int(cfg["max_total_mb"]) * 1024 * 1024
    files_cap = int(cfg["max_files"]) * 4 + 100           # 先放宽一点：目录、垃圾文件也算在里面
    timeout = float(cfg["timeout_s"])
    try:
        proc = subprocess.Popen(cmd, cwd=str(dest), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=child_env(), creationflags=flags)
    except OSError as exc:
        return -1, str(exc), ""
    chunks: list[bytes] = []
    reader = threading.Thread(target=lambda: chunks.append(proc.stdout.read() if proc.stdout else b""),
                              daemon=True)
    reader.start()
    started = time.monotonic()
    why = ""
    while True:
        try:
            code = proc.wait(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            pass
        size, count = _dir_usage(dest)
        if size > cap:
            why = f"解出来超过上限 {cfg['max_total_mb']} MB，停下了，没有解。"
        elif count > files_cap:
            why = f"里面的文件太多（超过 {cfg['max_files']} 份），停下了，没有解。"
        elif time.monotonic() - started > timeout:
            why = f"解了 {int(timeout)} 秒还没解完，停下了。"
        if why:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            code = -1
            break
    reader.join(timeout=5)
    raw = b"".join(chunks)
    text = raw.decode("utf-8", errors="replace") if not os.name == "nt" else _decode_console(raw)
    return code, text, why


def _decode_console(raw: bytes) -> str:
    for enc in ("utf-8", "mbcs", "gbk"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _locked_text(text: str) -> bool:
    low = str(text or "").lower()
    return any(w in low for w in ("wrong password", "encrypted", "passphrase", "password", "加密", "密码"))


def _dir_usage(root: Path) -> tuple[int, int]:
    size = 0
    count = 0
    for folder, _dirs, files in os.walk(root):
        for name in files:
            count += 1
            try:
                size += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                continue
    return size, count


def _collect(root: Path) -> tuple[list[str], int]:
    """外部程序解出来的文件（相对路径，按路径排）；链接、跑到目录外面的删掉、计数。"""
    real_root = os.path.realpath(str(root))
    rels: list[str] = []
    dropped = 0
    for folder, dirs, files in os.walk(root, topdown=True):
        for name in list(dirs):
            full = os.path.join(folder, name)
            if _is_link(full):
                _remove_link(full)
                dirs.remove(name)
                dropped += 1
        for name in files:
            full = os.path.join(folder, name)
            if _is_link(full) or not _inside(os.path.realpath(full), real_root):
                _remove_link(full)
                dropped += 1
                continue
            rels.append(Path(full).relative_to(root).as_posix())
    rels.sort(key=lambda r: [s.casefold() for s in r.split("/")])
    return rels, dropped


def _is_link(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _remove_link(path: str) -> None:
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            os.rmdir(path)              # 目录联接：rmdir 只拆联接，不碰它指着的东西
        else:
            os.unlink(path)
    except OSError:
        pass


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:
        return False


# ---- 公共小件

class _TooBig(Exception):
    pass


class _Budget:
    """份数、单份大小、加起来多大的账。"""

    def __init__(self, cfg: dict) -> None:
        self.max_files = int(cfg["max_files"])
        self.max_file = int(cfg["max_file_mb"]) * 1024 * 1024
        self.max_total = int(cfg["max_total_mb"]) * 1024 * 1024
        self.cfg = cfg
        self.files = 0
        self.total = 0
        self.stopped = False

    def admit(self, declared: int) -> str:
        """收不收下一份。不收交回原因（`stopped` 为真 = 后面的都不收了）。"""
        if self.files >= self.max_files:
            self.stopped = True
            return f"超过 {self.max_files} 份，后面的没解"
        if declared > self.max_file:
            return f"有一份太大（{_mb(declared)}，超过上限 {self.cfg['max_file_mb']} MB），没解"
        if self.total + max(0, declared) > self.max_total:
            self.stopped = True
            return f"解出来超过上限 {self.cfg['max_total_mb']} MB，后面的没解"
        self.files += 1
        return ""

    def take(self, n: int, written: int) -> None:
        self.total += n
        if written > self.max_file:
            raise _TooBig(f"有一份太大（超过上限 {self.cfg['max_file_mb']} MB），没解")
        if self.total > self.max_total:
            self.stopped = True
            raise _TooBig(f"解出来超过上限 {self.cfg['max_total_mb']} MB，后面的没解")


def _copy_capped(src, target: Path, budget: _Budget) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with target.open("wb") as dst:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            written += len(chunk)
            budget.take(len(chunk), written)
            dst.write(chunk)


def _safe_parts(name: str) -> list[str] | None:
    """包里的路径拆成能落盘的几段。带 `..` 的交 None（不解）；开头的盘符与斜杠去掉。"""
    text = str(name or "").replace("\\", "/")
    text = re.sub(r"^[A-Za-z]:", "", text)
    parts = [s for s in text.split("/") if s not in ("", ".")]
    if not parts:
        return None
    if any(s == ".." for s in parts):
        return None
    out = []
    for s in parts:
        s = _BAD_CHARS.sub("_", s).rstrip(" .")
        if not s:
            s = "_"
        if _RESERVED.match(s):
            s = "_" + s
        out.append(s)
    return out


def _junk(parts) -> bool:
    if not parts:
        return True
    if any(str(s).casefold() in _JUNK_DIRS for s in parts[:-1]):
        return True
    name = str(parts[-1])
    if name.startswith("._") or name.casefold() in _JUNK_NAMES:
        return True
    try:
        from bll.sources.scanner import _should_skip_file, skip_patterns  # noqa: PLC2701 - 同一套跳过口径

        return _should_skip_file(name, skip_patterns())
    except Exception:  # noqa: BLE001 - 读不到配置就只按上面那几条
        return False


def _target(dest: Path, parts: list[str], index: int) -> Path:
    target = dest.joinpath(*parts)
    if len(str(target)) > _LONG_PATH:
        target = dest / "_" / f"{index:03d}_{parts[-1][-80:]}"
    base, n = target, 2
    while target.exists():
        target = base.with_name(f"{base.stem}_{n}{base.suffix}")
        n += 1
    return target


def _clear(dest: Path) -> None:
    for child in list(dest.iterdir()) if dest.exists() else []:
        if child.is_dir() and not _is_link(str(child)):
            shutil.rmtree(child, ignore_errors=True)
        else:
            _remove_link(str(child))


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _few(names, keep: int = 3) -> str:
    names = [Path(str(n).replace("\\", "/")).name or str(n) for n in names]
    return "、".join(names[:keep]) + ("等" if len(names) > keep else "")


def _why(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    low = text.lower()
    if "crc" in low or "bad" in low or "corrupt" in low or "invalid" in low or "truncated" in low:
        return "可能损坏了"
    if isinstance(exc, OSError) and getattr(exc, "strerror", None):
        return str(exc.strerror)
    return "可能损坏了"


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.0f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def _label(p: Path, names: dict | None) -> str:
    for key, value in (names or {}).items():
        if value and os.path.normcase(os.path.abspath(str(key))) == os.path.normcase(os.path.abspath(str(p))):
            return str(value)
    return p.name


# ---- 内容指纹、清单、锁

_SHA_MEMO: dict[tuple, str] = {}
_SHA_LOCK = threading.Lock()


def _sha256(p: Path) -> str:
    st = p.stat()
    key = (os.path.normcase(os.path.abspath(str(p))), st.st_size, st.st_mtime_ns)
    with _SHA_LOCK:
        hit = _SHA_MEMO.get(key)
    if hit:
        return hit
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    with _SHA_LOCK:
        if len(_SHA_MEMO) > 256:
            _SHA_MEMO.clear()
        _SHA_MEMO[key] = digest
    return digest


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(digest: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(digest)
        if lock is None:
            lock = _LOCKS[digest] = threading.Lock()
        return lock


def _read_manifest(final: Path) -> dict | None:
    try:
        data = json.loads((final / _MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != _MANIFEST_VERSION:
        return None
    files = data.get("files")
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        return None
    if any(not (final / f).is_file() for f in files):
        return None                       # 有人动过缓存里的文件：重解一遍
    return data


def _write_manifest(dest: Path, kind: str, rels: list[str], skipped: list[str]) -> None:
    (dest / _MANIFEST).write_text(json.dumps({"version": _MANIFEST_VERSION, "kind": kind, "files": rels,
                                              "skipped": skipped}, ensure_ascii=False), encoding="utf-8")
