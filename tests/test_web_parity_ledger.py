# -*- coding: utf-8 -*-
"""网页版对齐账本（2026-10-26 网页版第 0 期）：《使用手册》的每一章每一节，在 `docs/claude/平台/29-网页版.md` 第七节那张表里都有一行。

用户要的是「除了小眼睛悬浮和分页管理之外和客户端版功能完全一致」；电脑版每天都在长东西，两套界面迟早漂开。
这张表就是对齐的那把尺：手册加了一节（电脑版加了功能），同一笔里在账本加一行，写清网页版做了没有、哪一期做、不做的理由。
这里只查「每一节都有一行、状态写得对」，不替人判做没做。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "docs" / "使用手册.md"
LEDGER_DOC = ROOT / "docs" / "claude" / "平台" / "29-网页版.md"
STATUSES = {"已做", "待做", "不做", "文档"}


def manual_headings() -> set[tuple[str, str]]:
    """(章号, 节名或「**章标题**」)——没有小节的章用章标题那一行。"""
    out = set()
    chapter, title, has_section = "", "", {}
    for line in MANUAL.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\S+?)、", line)
        if m:
            chapter, title = m.group(1), line[3:].strip()
            has_section.setdefault((chapter, title), False)
            continue
        m = re.match(r"^### (.*)$", line)
        if m and chapter:
            out.add((chapter, m.group(1).strip()))
            has_section[(chapter, title)] = True
    out |= {(c, f"**{t}**") for (c, t), any_section in has_section.items() if not any_section}
    return out


def ledger_rows() -> list[list[str]]:
    text = LEDGER_DOC.read_text(encoding="utf-8")
    body = text.split("<!-- 账本开始 -->", 1)[1].split("<!-- 账本结束 -->", 1)[0]
    rows = []
    for line in body.splitlines():
        if not line.startswith("| ") or line.startswith("| 章 ") or "|---" in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    return rows


def test_every_manual_heading_has_a_ledger_row():
    have = {(r[0], r[1]) for r in ledger_rows()}
    missing = sorted(manual_headings() - have)
    assert not missing, ("《使用手册》里这几节在网页版对齐账本（docs/claude/平台/29-网页版.md 第七节）里没有一行——"
                         "加一行写清网页版做没做：" + "；".join(f"{c} {s}" for c, s in missing))


def test_ledger_has_no_rows_for_headings_the_manual_no_longer_has():
    chapters_only = {(r[0], r[1]) for r in ledger_rows() if r[1].startswith("**") and not r[2]}
    extra = sorted({(r[0], r[1]) for r in ledger_rows()} - manual_headings() - chapters_only)
    assert not extra, "账本里这几行手册里已经没有了（改了名就跟着改）：" + "；".join(f"{c} {s}" for c, s in extra)


def test_ledger_statuses_are_well_formed():
    bad = []
    for chapter, section, status, phase, note in ledger_rows():
        if section.startswith("**") and not status:
            continue                      # 有小节的章，那一行只是分组标题
        if status not in STATUSES:
            bad.append(f"{chapter} {section}：状态「{status}」")
        if status in ("已做", "待做") and not phase.isdigit():
            bad.append(f"{chapter} {section}：{status}要写哪一期")
        if status == "不做" and not note:
            bad.append(f"{chapter} {section}：不做要写理由")
    assert not bad, "\n".join(bad)
