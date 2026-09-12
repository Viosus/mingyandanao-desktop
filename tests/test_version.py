"""版本号的一致性守卫。

`bll/version.py` 的文件头从 v0.2 起就声称「test_version 会盯着两边一致」，
但这个测试一直不存在——于是 version.py 走到 0.2.0、erpf.iss 停在 0.1.0、
功能已经到 v0.4，三处各说各话，网页上挂的安装包永远闹不清是哪一版。
承诺有测试就必须真有测试。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.version import APP_TITLE, DISPLAY_VERSION, VERSION  # noqa: E402


def test_version_is_semantic() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION), f"版本号不是 x.y.z:{VERSION}"


def test_display_version_matches_version() -> None:
    """界面短版本 = 大版本.次版本（不带修订号），别再出现顶栏与实际脱节。"""
    major, minor, _patch = VERSION.split(".")
    assert DISPLAY_VERSION == f"V{major}.{minor}", \
        f"DISPLAY_VERSION({DISPLAY_VERSION}) 与 VERSION({VERSION}) 对不上"
    assert DISPLAY_VERSION in APP_TITLE


def test_installer_version_matches() -> None:
    """**两个**安装脚本的 AppVersion 都必须与 bll/version.py 一致——安装包文件名
    （ERPF-Setup-x.y.z.exe / -win7.exe）就是拿它拼的，错了网页上的包名就是错的。

    2026-09-11 审出来的缺口：这条测试原先只盯 `erpf.iss`，于是 Win10 一路推到 0.6.1、
    `erpf_win7.iss` 还停在 0.5.9 都没人拦——下一次打 Win7 包会打出一个
    `ERPF-Setup-0.5.9-win7.exe`，而下载页按 bll/version.py 写成 0.6.1，
    「标着一个版本、其实是另一个」正是当天在下载页上真出过的事故。
    """
    for name in ("erpf.iss", "erpf_win7.iss"):
        iss = (ROOT / "installer" / name).read_text(encoding="utf-8-sig")
        m = re.search(r'#define AppVersion\s+"([^"]+)"', iss)
        assert m, f"{name} 里找不到 AppVersion"
        assert m.group(1) == VERSION, \
            f"{name} 的 AppVersion({m.group(1)}) 与 bll/version.py({VERSION}) 不一致"
