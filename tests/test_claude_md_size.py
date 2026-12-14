"""CLAUDE.md 不许再长回去；拍板原文目录要齐（2026-12-13）。

由来：CLAUDE.md 一路按日期往里追加拍板经过，长到 68.6 万字。每个 Claude Code 会话、每个子代理启动都要整份读进来，
额度大半花在它身上。2026-12-13 用户拍板拆分：拍板原文逐字搬进 `docs/claude/拍板/`（一个功能一份，与代码地图同名），
CLAUDE.md 只留铁律、跨功能常设规矩与「动哪一块先读哪份」，上限 3 万字。以后拍板追加到 `拍板/` 那一份末尾，CLAUDE.md 不动。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAUDE_MD = ROOT / "CLAUDE.md"
DECISIONS = ROOT / "docs" / "claude" / "拍板"

#: 上限（字符数）。用户 2026-12-13 定的：2 万字信息密度可能太低，给到 3 万字。
LIMIT = 30_000


def test_claude_md_stays_short() -> None:
    n = len(CLAUDE_MD.read_text(encoding="utf-8"))
    assert n <= LIMIT, (
        f"CLAUDE.md 有 {n} 字，超过上限 {LIMIT}。拍板经过追加到 docs/claude/拍板/ 对应那份末尾，"
        "CLAUDE.md 只在出现跨功能的新规矩时加一行")


def test_every_decision_file_is_indexed_and_exists() -> None:
    index = (DECISIONS / "索引.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^## \[([^\]]+\.md)\]", index, flags=re.M))
    on_disk = {p.name for p in DECISIONS.glob("*.md")} - {"索引.md"}
    assert listed, "索引里一份都没列"
    assert listed == on_disk, f"索引与目录对不上：只在索引里 {sorted(listed - on_disk)}，只在目录里 {sorted(on_disk - listed)}"


def test_claude_md_points_to_the_decision_folder() -> None:
    text = CLAUDE_MD.read_text(encoding="utf-8")
    assert "docs/claude/拍板/" in text
    for target in re.findall(r"`拍板/([^`]+?\.md)`", text):
        assert (DECISIONS / target).exists(), f"CLAUDE.md 点名的 拍板/{target} 不存在"
