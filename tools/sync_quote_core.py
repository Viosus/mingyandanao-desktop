"""把报价算法 `bll/quote_core` 原样带一份到销售服务端（2026-10-21 独立报价功能）。

电脑版是这个包的家；销售服务端（`D:\\明之言明言大脑（销售用app）\\server\\quote_core`）用这份同步过去的拷贝，
两边各跑同一组金标准用例（`golden_cases.json`），同一份输入报出同一个价。

用法：
    python tools/sync_quote_core.py --check [目标目录]   # 只比，不写；对不上返回 1 并列出哪几份不一样
    python tools/sync_quote_core.py --apply [目标目录]   # 拷过去，并写 VENDORED.txt（版本号与每份文件的 sha256）

不给目标目录就用销售仓库的缺省位置。目标目录里多出来的 .py（这边已经删了的）一并列出，`--apply` 时删掉。
包里只用标准库、只包内相互引用（`tests/test_quote_core_purity.py` 盯着），所以拷过去不用改一个字。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "bll" / "quote_core"
DEFAULT_DST = Path(r"D:\明之言明言大脑（销售用app）\server\quote_core")
_SUFFIXES = (".py", ".json")


def _files(base: Path) -> dict[str, Path]:
    return {p.name: p for p in sorted(base.iterdir()) if p.is_file() and p.suffix in _SUFFIXES} if base.is_dir() else {}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _version() -> str:
    text = (SRC / "version.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("CORE_VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "?"


def compare(dst: Path) -> list[str]:
    """对不上的那几句（空 = 一模一样）。"""
    src_files, dst_files = _files(SRC), _files(dst)
    out = []
    for name, path in src_files.items():
        other = dst_files.get(name)
        if other is None:
            out.append(f"目标里没有 {name}")
        elif _sha(other) != _sha(path):
            out.append(f"{name} 不一样")
    for name in dst_files:
        if name not in src_files:
            out.append(f"目标里多出 {name}（这边已经没有了）")
    return out


def apply(dst: Path) -> list[str]:
    dst.mkdir(parents=True, exist_ok=True)
    src_files = _files(SRC)
    for name in list(_files(dst)):
        if name not in src_files:
            (dst / name).unlink()
    lines = [f"CORE_VERSION {_version()}", f"来自 {SRC}"]
    for name, path in src_files.items():
        shutil.copy2(path, dst / name)
        lines.append(f"{_sha(path)}  {name}")
    (dst / "VENDORED.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return compare(dst)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把 bll/quote_core 同步到销售服务端", allow_abbrev=False)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="只比，不写")
    mode.add_argument("--apply", action="store_true", help="拷过去")
    ap.add_argument("target", nargs="?", default=str(DEFAULT_DST))
    args = ap.parse_args(argv)
    dst = Path(args.target)
    problems = compare(dst) if args.check else apply(dst)
    if problems:
        print("\n".join(problems))
        return 1
    print(f"一致（算法版本 {_version()}）：{dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
