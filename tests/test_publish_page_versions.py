"""下载页每张卡说自己那一份的版本与时间（2026-09-11 实发时踩出来的）。

发 Win10 0.6.0 那一刻，Win7 那张卡被写成「0.6.0 · 22:41 · ERPF-Setup-0.6.0-win7.exe」——
而服务器上挂着的是 09-09 打的 0.5.9，那个带版本号的链接**实测 404**。
两个变体不是同一次发布出来的（Win7 版要在另一台 Python 3.8 构建机上打），
所以页面上一个版本号通吃两张卡必然说假话。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.publish_release import VARIANTS, _variant_card, build_download_page  # noqa: E402

_NOW = datetime(2026, 9, 11, 22, 41)
_SHA = "9e186add12a06638b28fc9156b41b68a74c3eef2a43696d42e241e27335dcbeb"


def test_card_uses_its_own_version_and_time_when_known() -> None:
    """服务器清单里读到了版本与时间，就按它写，别按本次发布写。"""
    card = _variant_card("0.6.0", VARIANTS["win7"],
                         {"size": 84531581, "sha": _SHA, "zip": True,
                          "version": "0.5.9", "published": "2026-09-09 08:53"}, _NOW)
    assert "ERPF-Setup-0.5.9-win7.exe" in card
    assert "ERPF-Setup-0.6.0-win7.exe" not in card, "这个文件根本不存在，写上去就是 404"
    assert "0.5.9·Windows 7 SP1 / 8" in card
    assert "2026-09-09 08:53" in card
    assert "2026-09-11 22:41" not in card


def test_card_falls_back_to_this_publish_when_unknown() -> None:
    """清单读不到就退回本次发布的值——退回可以，编不行（铁律 3）。"""
    card = _variant_card("0.6.0", VARIANTS["win10"],
                         {"size": 104361062, "sha": _SHA, "zip": True}, _NOW)
    assert "ERPF-Setup-0.6.0.exe" in card
    assert "2026-09-11 22:41" in card


def test_page_can_carry_two_different_versions() -> None:
    """一页两张卡、两个版本，各说各的，互不污染。"""
    html = build_download_page("0.6.0", _NOW, [
        (VARIANTS["win10"], {"size": 104361062, "sha": _SHA, "zip": True}),
        (VARIANTS["win7"], {"size": 84531581, "sha": _SHA, "zip": True,
                            "version": "0.5.9", "published": "2026-09-09 08:53"}),
    ])
    assert "ERPF-Setup-0.6.0.exe" in html and "ERPF-Setup-0.5.9-win7.exe" in html
    assert "ERPF-Setup-0.6.0-win7.exe" not in html
    assert "当前版本 0.6.0" in html          # 页眉仍报最新的那个
    assert "0.5.9·Windows 7 SP1 / 8" in html  # 但 Win7 那张卡如实写 0.5.9


def test_manifest_parsing_reads_version_and_time() -> None:
    """_remote_facts 解析的就是服务器上那份清单的格式（与 build_manifest 同源）。"""
    from tools.publish_release import build_manifest

    text = build_manifest("0.5.9", "ERPF-Setup-0.5.9-win7.exe", _SHA,
                          datetime(2026, 9, 9, 8, 53, 9), VARIANTS["win7"])
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    facts = {}
    for line in lines:
        if line.startswith("版本："):
            facts["version"] = line.split("：", 1)[1].strip()
        elif line.startswith("发布时间："):
            facts["published"] = line.split("：", 1)[1].strip()[:16]
    assert facts == {"version": "0.5.9", "published": "2026-09-09 08:53"}


def test_remote_facts_decodes_utf8(monkeypatch) -> None:
    """问服务器要事实时必须按 UTF-8 解码——清单里是中文。

    2026-09-11 实发踩到：加了 `cat 清单` 之后输出第一次带中文，而 subprocess 在
    Windows 上 text=True 走本地 GBK，一解码就抛 → `_remote_facts` 返回 None →
    **另一张卡直接从下载页上消失**，用那个系统的人找不到任何下载入口。
    同文件的 `_git()` 早为同一个原因写了 encoding="utf-8"。
    """
    import subprocess

    from tools import publish_release as pr

    seen = {}

    class _R:
        returncode = 0
        stdout = ("84531581\n" + "9" * 64 + "\nzip\n"
                  "版本：0.5.9\n适用系统：Windows 7 SP1 / 8\n发布时间：2026-09-09 08:53:09\n")
        stderr = ""

    def fake_run(cmd, **kw):
        seen.update(kw)
        return _R()

    monkeypatch.setattr(subprocess, "run", fake_run)
    facts = pr._remote_facts({"remote_dir": "/srv/erpf", "ssh_target": "u@h"},  # noqa: SLF001
                             pr.VARIANTS["win7"])
    assert seen.get("encoding") == "utf-8", "中文清单必须显式 utf-8 解码，否则卡片会整张消失"
    assert facts["version"] == "0.5.9" and facts["published"] == "2026-09-09 08:53"
    assert facts["size"] == 84531581 and facts["zip"] is True
