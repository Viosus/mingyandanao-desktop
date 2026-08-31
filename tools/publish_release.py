# -*- coding: utf-8 -*-
"""把刚出炉的安装包发布到「网页取包目录」（v0.4.1 收尾，2026-08-30 用户问
「网页上下载是最新版吗」——答案是链路里根本没有发布这一环，这里补上）。

用法：`build_installer.bat` 出完安装包后自动调用；也可手动跑。

发布目录在 `config/paths.yaml` 的 `release_dir` 里配（现场填网页服务器
取包的那个共享目录/本地目录）。**没配就如实说并跳过**——不猜路径、
不往任何没被指定的地方拷文件。

发布动作：
1. 找 `dist_installer/` 里**当前版本号**的安装包（版本取 bll/version.py——
   拷错版本比不拷更糟）；
2. 复制成两份：带版本号的原名 + 恒定名 `ERPF-Setup-latest.exe`
   （网页上挂恒定名链接就永远指向最新版，不用每次改网页）；
3. 旁边写 `ERPF-最新版本.txt`（版本号 + 发布时间 + 文件校验值），
   谁都能一眼核对网页上是不是最新。
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from bll.config import load_paths_config
    from bll.version import VERSION

    release_dir = str((load_paths_config() or {}).get("release_dir") or "").strip()
    if not release_dir:
        print("[发布] 没有配置发布目录（config/paths.yaml 的 release_dir），跳过发布。")
        print("[发布] 要让网页取包目录自动拿到新版，把那个目录填进去再重跑本脚本。")
        return 0

    setup = ROOT / "dist_installer" / f"ERPF-Setup-{VERSION}.exe"
    if not setup.is_file():
        print(f"[发布] 找不到当前版本的安装包：{setup}")
        print("[发布] 先跑 build_installer.bat；若版本号刚改过，确认 erpf.iss 已同步。")
        return 1

    target = Path(release_dir)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[发布] 发布目录建不出来（{exc}），没有发布。")
        return 1

    sha = hashlib.sha256(setup.read_bytes()).hexdigest()
    try:
        shutil.copy2(setup, target / setup.name)
        shutil.copy2(setup, target / "ERPF-Setup-latest.exe")
        (target / "ERPF-最新版本.txt").write_text(
            f"版本：{VERSION}\n"
            f"发布时间：{datetime.now():%Y-%m-%d %H:%M:%S}\n"
            f"文件：{setup.name}（ERPF-Setup-latest.exe 是同一份）\n"
            f"SHA-256：{sha}\n",
            encoding="utf-8")
    except OSError as exc:
        print(f"[发布] 拷贝失败（{exc}），发布目录里的文件可能不完整，请检查。")
        return 1

    print(f"[发布] 已发布 {setup.name}（{setup.stat().st_size / 1048576:.1f} MB）到 {target}")
    print(f"[发布] 网页挂 ERPF-Setup-latest.exe 这个恒定名即可，永远指向最新版。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
