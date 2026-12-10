r"""取回安装包与网页版随带的 7-Zip（2026-11-18 用户：「.rar需要能解，安装包可以带」）。为什么要它见 `bll/archive.py` 文件头。

用法（`build_installer.bat` 在 PyInstaller 之前自动跑；网页版 `web/deploy/publish_web.sh` 打包前也跑）：
    python tools/fetch_7zip.py                 # 取回到 packaging/7zip/（Windows 那份 + Linux 那份 + 源码包）
    python tools/fetch_7zip.py --check         # 只查齐不齐、对不对，不联网
    python tools/fetch_7zip.py --check --linux # 只查网页版用的 Linux 那份

做的事：按下面钉死的地址下载（有缓存先用缓存，缓存在 packaging/7zip/.download/）→ 核 sha256 →
- Windows：官方安装包本身是一个 7z 自解压包，用官方的 7zr.exe（只认 7z 格式的单文件版，也钉了哈希）从里面只解出
  7z.exe、7z.dll、License.txt 三份，各自再核一遍 sha256；
- Linux（网页版服务器）：官方 tar.xz 里只取静态链接的 `7zzs` 与它的 License.txt（静态版不依赖服务器上的 .so 版本）；
- 源码包 `7z2606-src.7z` 放进 `source/`。
`README.txt` 进 git，这里只查它在不在。

**许可证**：7-Zip 主体是 GNU LGPL 2.1+，7z.dll 里解 RAR 的那部分带「unRAR 许可证限制」（不许拿它去做 RAR 压缩器——
我们只解压），另有几段 BSD。官方 License.txt 原样随带（它自己写着「二进制再分发要带上这份许可信息」），
LGPL 要的对应源码放进同一个安装包（同 LibreDWG 那份的做法：不用另外维护一个长期可用的下载地址）。
**我们没改它一个字节**，只按命令行调 7z.exe / 7zzs、交换的是文件。

**钉的是 26.06（2026-11-06）**：解压程序直接碰客户发来的文件，26.0x 每一版都修了安全漏洞（history.txt），取当时最新的。
换版本：改下面几个哈希、重跑一遍 `tests/test_archive.py`。

只用标准库。退出码：0 齐了；1 网络 / 读写出错；2 哈希对不上（别用）。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "packaging" / "7zip"

VERSION = "26.06"
_BASE = f"https://github.com/ip7z/7zip/releases/download/{VERSION}"

#: 用来拆官方安装包的 7zr.exe（只认 7z 格式）
EXTRACTOR = {
    "name": "7zr.exe",
    "url": f"{_BASE}/7zr.exe",
    "sha256": "e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc",
}
INSTALLER = {
    "name": "7z2606-x64.exe",
    "url": f"{_BASE}/7z2606-x64.exe",
    "sha256": "9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec",
}
#: 安装包里要的三份 → sha256（7z.exe 运行时自己从同一目录加载 7z.dll）。官方那份 readme.txt 不取：
#: Windows 上文件名不分大小写，它会盖掉我们进 git 的 README.txt（2026-11-18 第一次跑实见）
MEMBERS = {
    "7z.exe": "dc0493429fe28136fcb177a0e77c9875cbb3b0bff5f2f8eeba4df302e98cef76",
    "7z.dll": "500db9eb17f3c21b729ba41dd02ecfe1823da05028c7e4ba129084cc74cc364e",
    "License.txt": "519ac0a4bded9c18ea02e0afb71f663d8c47373bd9facd3ac96a79f51d77765d",
}
LINUX_TARBALL = {
    "name": "7z2606-linux-x64.tar.xz",
    "url": f"{_BASE}/7z2606-linux-x64.tar.xz",
    "sha256": "2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e",
}
#: Linux 那份放在 linux/ 下（7zzs 是静态链接版）
LINUX_MEMBERS = {
    "7zzs": "0b58a64e71ebdf53751cd954cad1cc552c6a11ef51336bee6acafbdc54c28c1f",
    "License.txt": "1790374e5352329cedb46ee3808930a88e9ca2f08b82b10fcf5cf605d2c301b1",
}
SOURCES = [
    {
        "name": "7z2606-src.7z",
        "url": f"{_BASE}/7z2606-src.7z",
        "sha256": "e0364d39e8208557d939472c9a12d02ed1c12f45ca402e3b408bcaa63b36dd93",
    },
]
#: 进 git 的那几份（这里只查在不在）
COMMITTED = ("README.txt",)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _say(msg: str) -> None:
    print(f"[7zip] {msg}", flush=True)


class Bad(Exception):
    """哈希对不上：东西不是我们核过的那一份，别用。"""


def _fetch(item: dict, cache: Path) -> Path:
    """缓存里有且哈希对就用缓存；否则下载到 .part、核过哈希才改名。"""
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / item["name"]
    if target.is_file():
        if _sha256(target) == item["sha256"]:
            _say(f"用缓存：{target}")
            return target
        _say(f"缓存里那份哈希不对，重新下载：{target}")
        target.unlink()
    part = target.with_name(target.name + ".part")
    for attempt in range(3):                   # GitHub 的下载偶尔半路断一下，再试两回
        _say(f"下载 {item['url']}")
        req = urllib.request.Request(item["url"], headers={"User-Agent": "erpf-build"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(part, "wb") as out:
                shutil.copyfileobj(resp, out, 1 << 20)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3)
    got = _sha256(part)
    if got != item["sha256"]:
        part.unlink()
        raise Bad(f"{item['name']} 的 sha256 是 {got}，钉的是 {item['sha256']}")
    part.replace(target)
    return target


def _check_files(folder: Path, members: dict, shown: str) -> list:
    problems = []
    for name, sha in members.items():
        p = folder / name
        if not p.is_file():
            problems.append(f"缺 {shown}{name}")
        elif _sha256(p) != sha:
            problems.append(f"{shown}{name} 的 sha256 不对")
    return problems


def check(dest: Path = DEST) -> list:
    """Windows 那份（安装包要的）缺什么、哪份不对（空表 = 齐了）。不联网。"""
    problems = [f"缺 {n}（这份进 git，从仓库取）" for n in COMMITTED if not (dest / n).is_file()]
    problems += _check_files(dest, MEMBERS, "")
    for item in SOURCES:
        problems += _check_files(dest / "source", {item["name"]: item["sha256"]}, "source/")
    return problems


def check_linux(dest: Path = DEST) -> list:
    """网页版用的 Linux 那份缺什么、哪份不对。不联网。"""
    problems = [f"缺 {n}（这份进 git，从仓库取）" for n in COMMITTED if not (dest / n).is_file()]
    problems += _check_files(dest / "linux", LINUX_MEMBERS, "linux/")
    for item in SOURCES:
        problems += _check_files(dest / "source", {item["name"]: item["sha256"]}, "source/")
    return problems


def _fetch_windows(dest: Path, cache: Path) -> None:
    if os.name != "nt":
        raise OSError("Windows 那份要在 Windows 上取（拆安装包用的 7zr.exe 是 Windows 程序）")
    extractor = _fetch(EXTRACTOR, cache)
    installer = _fetch(INSTALLER, cache)
    tmp = cache / "x"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    run = subprocess.run([str(extractor), "x", "-y", "-bd", f"-o{tmp}", str(installer), *MEMBERS],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         creationflags=flags, timeout=300)
    if run.returncode != 0:
        raise OSError(f"7zr.exe 拆不开安装包（退出码 {run.returncode}）：{run.stdout[-400:]!r}")
    dest.mkdir(parents=True, exist_ok=True)
    for name, sha in MEMBERS.items():
        got = tmp / name
        if not got.is_file():
            raise Bad(f"{INSTALLER['name']} 里没有 {name}")
        if _sha256(got) != sha:
            raise Bad(f"{name} 的 sha256 不对")
        shutil.copy2(str(got), str(dest / name))
    shutil.rmtree(tmp, ignore_errors=True)


def _fetch_linux(dest: Path, cache: Path) -> None:
    tarball = _fetch(LINUX_TARBALL, cache)
    out_dir = dest / "linux"
    out_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball, "r:xz") as tf:
        for name, sha in LINUX_MEMBERS.items():
            try:
                member = tf.getmember(name)
            except KeyError:
                raise Bad(f"{LINUX_TARBALL['name']} 里没有 {name}") from None
            src = tf.extractfile(member)
            if src is None:
                raise Bad(f"{LINUX_TARBALL['name']} 里的 {name} 不是普通文件")
            out = out_dir / name
            with src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            if _sha256(out) != sha:
                out.unlink()
                raise Bad(f"linux/{name} 的 sha256 不对")
    try:
        os.chmod(out_dir / "7zzs", 0o755)
    except OSError:
        pass


def fetch(dest: Path = DEST, cache: Path | None = None, *, windows: bool = True, linux: bool = True) -> None:
    cache = cache or (dest / ".download")
    if windows:
        _fetch_windows(dest, cache)
    if linux:
        _fetch_linux(dest, cache)
    (dest / "source").mkdir(parents=True, exist_ok=True)
    for item in SOURCES:
        shutil.copy2(str(_fetch(item, cache)), str(dest / "source" / item["name"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="取回安装包与网页版随带的 7-Zip")
    ap.add_argument("--dest", type=Path, default=DEST)
    ap.add_argument("--cache", type=Path, default=None, help="下载缓存目录（缺省 packaging/7zip/.download）")
    ap.add_argument("--check", action="store_true", help="只查 dest 齐不齐、对不对，不联网")
    ap.add_argument("--linux", action="store_true", help="只管网页版用的 Linux 那份")
    args = ap.parse_args(argv)
    windows = not args.linux
    if not args.check:
        try:
            fetch(args.dest, args.cache, windows=windows, linux=True)
        except Bad as exc:
            _say(f"哈希对不上，没有用：{exc}")
            return 2
        except (OSError, subprocess.SubprocessError) as exc:   # urllib 的网络错误也是 OSError 的子类
            _say(f"取不回来：{exc.__class__.__name__}: {exc}")
            return 1
    problems = check_linux(args.dest) if args.linux else check(args.dest) + check_linux(args.dest)
    for p in dict.fromkeys(problems):
        _say(p)
    if problems:
        return 1
    _say(f"齐了：7-Zip {VERSION} 在 {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
