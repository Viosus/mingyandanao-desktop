"""这是哪一种安装包（2026-10-11 自动更新）：Win10 包还是 Win7 包、是不是冻结包。

下载页上两个变体并排（`tools/publish_release.Variant`：Win10 文件名不带后缀、Win7 带 `-win7`），清单也各一份。
客户端按自己的变体取清单：冻结包读 `_internal/build_info.json` 里打包时写的 `variant`（两份 spec 写）；
老包没有这一格时看界面库是不是 Qt 5（Win7 那一版经 `packaging/win7` 的垫片跑 PySide2）。
源码运行永远不算冻结包：只查、只显示，不装。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WIN10 = "win10"
WIN7 = "win7"
VARIANTS = (WIN10, WIN7)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """程序目录（冻结包是 ERPF.exe 所在目录；源码运行是仓库根）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def build_info() -> dict:
    """打包时写的 `build_info.json`（version / built_at / git_head / clean / variant）；读不到 {}。"""
    for p in (app_dir() / "_internal" / "build_info.json", app_dir() / "build_info.json"):
        try:
            if p.is_file():
                got = json.loads(p.read_text(encoding="utf-8"))
                return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            continue
    return {}


def current() -> str:
    """`win10` / `win7`。"""
    got = str(build_info().get("variant") or "").strip().lower()
    if got in VARIANTS:
        return got
    try:
        import PySide6

        if str(getattr(PySide6, "__version__", "") or "").startswith("5"):
            return WIN7
    except Exception:  # noqa: BLE001 - 没有界面库（纯 bll 环境）按 Win10 算
        pass
    return WIN10
