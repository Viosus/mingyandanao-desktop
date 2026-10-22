r"""取回 Win7 安装包随包带的 LibreDWG 读图通道（2026-10-22）。为什么要它见 `bll/dwg/libredwg.py` 文件头。

用法（Win7 构建脚本 `tools/build_win7.ps1` 在 PyInstaller 之前自动跑；开发机想试也可以手跑）：
    python tools/fetch_libredwg.py                        # 取回到 packaging/win7/libredwg/
    python tools/fetch_libredwg.py --cache C:\erpf7\cache\libredwg
    python tools/fetch_libredwg.py --check                # 只查 packaging/win7/libredwg/ 齐不齐、对不对，不联网

做的事：按下面钉死的地址下载（有缓存先用缓存）→ 核 sha256 → 从 zip 里只解出三个文件（dwg2dxf.exe、
libredwg-0.dll、libiconv-2.dll，各自再核一遍 sha256）→ 把两份源码包放进 `source/`。
`README.txt`、两份许可证全文、测试图纸 `probe.dwg` 是进 git 的，这里只查它们在不在。

**为什么连源码一起带**：LibreDWG 是 GPLv3、libiconv 是 LGPL-2.1。随我们的安装包发它们的二进制，
就要让拿到的人同样拿得到对应的源码与许可证——放进同一个安装包是最省心的（不用另外维护一个下载地址
「长期可用」）。**我们没改它们一个字节**，只按命令行调 `dwg2dxf.exe`、交换的是文件。
libiconv-2.dll 是 LibreDWG 那份 Windows 构建里自带的 1.18（文件版本信息写着），源码取 GNU 官方的 1.18。

**钉的是夜间版 0.14.8612，不是 0.14 稳定版**：稳定版在一份真实立面图（14MB，AutoCAD 2018 格式）上中途崩溃、
只留半截 DXF；夜间版转全了，21 份真实图纸的对照见 `bll/dwg/libredwg.py` 文件头。换版本要重做那一轮对照。
夜间版的发布页 GitHub 上可能会被删：下载过一次就留在 --cache 里（构建机缺省 C:\erpf7\cache\libredwg）。

只用标准库，Python 3.8 能跑（Win7 构建环境）。退出码：0 齐了；1 网络 / 读写出错；2 哈希对不上（别用）。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "packaging" / "win7" / "libredwg"

VERSION = "0.14.8612"
ZIP = {
    "name": f"libredwg-{VERSION}-win64.zip",
    "url": f"https://github.com/LibreDWG/libredwg/releases/download/{VERSION}/libredwg-{VERSION}-win64.zip",
    "sha256": "898b478e87b21785b90ace86efcb5670af8ba80468b3eab34027bb82a3a8f259",
}
#: zip 里要的三个文件 → sha256（dwg2dxf.exe 只依赖这两个 DLL 与系统的 kernel32 / msvcrt）
MEMBERS = {
    "dwg2dxf.exe": "27469ffe1252e9261133b935fd1a33d97b42825a79b9c2535d350b77f69aa38f",
    "libredwg-0.dll": "3f839625ef44c215dd1ebf02b1fc4cc22d7f4d7950f92f2fd6c5051bdb560519",
    "libiconv-2.dll": "ff31fa811f9c07cc7fdaa68c9e8bca3a7b4fdf6e0a079a58175ea58ba139c7ae",
}
SOURCES = [
    {
        "name": f"libredwg-{VERSION}.tar.xz",
        "url": f"https://github.com/LibreDWG/libredwg/releases/download/{VERSION}/libredwg-{VERSION}.tar.xz",
        "sha256": "8518443d9c5473c64ae8b90b7f380c45abebfb08a25b71145923020b2a66c4fe",
    },
    {
        "name": "libiconv-1.18.tar.gz",
        "url": "https://ftp.gnu.org/pub/gnu/libiconv/libiconv-1.18.tar.gz",
        "sha256": "3b08f5f4f9b4eb82f151a7040bfd6fe6c6fb922efe4b1659c66ea933276965e8",
    },
]
#: 进 git 的那几份（这里只查在不在）
COMMITTED = ("README.txt", "COPYING", "COPYING.LIB", "probe.dwg")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _say(msg: str) -> None:
    print(f"[libredwg] {msg}", flush=True)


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
    _say(f"下载 {item['url']}")
    req = urllib.request.Request(item["url"], headers={"User-Agent": "erpf-build"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(part, "wb") as out:
        shutil.copyfileobj(resp, out, 1 << 20)
    got = _sha256(part)
    if got != item["sha256"]:
        part.unlink()
        raise Bad(f"{item['name']} 的 sha256 是 {got}，钉的是 {item['sha256']}")
    part.replace(target)
    return target


def check(dest: Path = DEST) -> list:
    """`dest` 里缺什么、哪份不对（空表 = 齐了）。不联网。"""
    problems = []
    for name in COMMITTED:
        if not (dest / name).is_file():
            problems.append(f"缺 {name}（这份进 git，从仓库取）")
    for name, sha in MEMBERS.items():
        p = dest / name
        if not p.is_file():
            problems.append(f"缺 {name}")
        elif _sha256(p) != sha:
            problems.append(f"{name} 的 sha256 不对")
    for item in SOURCES:
        p = dest / "source" / item["name"]
        if not p.is_file():
            problems.append(f"缺 source/{item['name']}")
        elif _sha256(p) != item["sha256"]:
            problems.append(f"source/{item['name']} 的 sha256 不对")
    return problems


def fetch(dest: Path = DEST, cache: Path | None = None) -> None:
    cache = cache or (ROOT / "build" / "libredwg_cache")
    dest.mkdir(parents=True, exist_ok=True)
    zpath = _fetch(ZIP, cache)
    with zipfile.ZipFile(zpath) as zf:
        names = {Path(n).name: n for n in zf.namelist() if not n.endswith("/")}
        for member, sha in MEMBERS.items():
            inner = names.get(member)
            if inner is None:
                raise Bad(f"{ZIP['name']} 里没有 {member}")
            out = dest / member
            with zf.open(inner) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            if _sha256(out) != sha:
                out.unlink()
                raise Bad(f"{member} 的 sha256 不对")
    (dest / "source").mkdir(exist_ok=True)
    for item in SOURCES:
        shutil.copy2(str(_fetch(item, cache)), str(dest / "source" / item["name"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="取回 Win7 安装包随包带的 LibreDWG 读图通道")
    ap.add_argument("--dest", type=Path, default=DEST)
    ap.add_argument("--cache", type=Path, default=None, help="下载缓存目录（缺省 build/libredwg_cache）")
    ap.add_argument("--check", action="store_true", help="只查 dest 齐不齐、对不对，不联网")
    args = ap.parse_args(argv)
    if not args.check:
        try:
            fetch(args.dest, args.cache)
        except Bad as exc:
            _say(f"哈希对不上，没有用：{exc}")
            return 2
        except OSError as exc:            # urllib 的网络错误也是 OSError 的子类
            _say(f"取不回来：{exc.__class__.__name__}: {exc}")
            return 1
    problems = check(args.dest)
    for p in problems:
        _say(p)
    if problems:
        return 1
    _say(f"齐了：LibreDWG {VERSION} 在 {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
