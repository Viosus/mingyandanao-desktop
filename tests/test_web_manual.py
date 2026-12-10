# -*- coding: utf-8 -*-
"""网页版的《使用手册》（2026-10-27 网页版第 8 期）：`docs/使用手册_网页版.md` 只写和电脑版不一样的节，
网页版请求里明言AI 的 `app_guide` 照它答（`bll/onboarding/manual.py`）。

- 网页版那一份的每一节，标题都要在《使用手册》里找得到（对不上的那一节永远换不上，等于没写）；
- 对齐账本里网页版「不做 / 待做 / 文档」的每一节，网页版那一份都要换掉它（它自己，或带记号的上一级）——
  不然网页上问「怎么分屏」，模型会照电脑版的原文教人用一个网页上没有的东西；
- 电脑版（没绑网页请求上下文）一个字不变；网页版请求里换成网页版的说法。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import context  # noqa: E402
from bll.auth import service  # noqa: E402
from bll.onboarding import manual, tour  # noqa: E402

DESK = ROOT / "docs" / "使用手册.md"
WEB = ROOT / "docs" / "使用手册_网页版.md"
LEDGER_DOC = ROOT / "docs" / "claude" / "平台" / "29-网页版.md"


@pytest.fixture(autouse=True)
def _fresh_cache():
    manual._CACHE.clear()
    yield
    manual._CACHE.clear()


def _heading_paths(text: str) -> set[tuple]:
    """全部标题路径（不看正文，`##`～`####`；编号去掉，同 manual.parse 的口径）。"""
    out, stack = set(), []
    for raw in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^(#{1,4})\s+(.+?)\s*#*\s*$", raw)
        if not m:
            continue
        level = len(m.group(1))
        if level == 1:
            stack = []
            continue
        title = manual._clean_title(m.group(2))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        out.add(tuple(t for _lv, t in stack))
    return out


def _chapter_titles() -> dict[str, str]:
    """章号 → 章名（编号去掉）。"""
    out = {}
    for line in DESK.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\S+?)、(.+)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def _ledger_rows() -> list[list[str]]:
    text = LEDGER_DOC.read_text(encoding="utf-8")
    body = text.split("<!-- 账本开始 -->", 1)[1].split("<!-- 账本结束 -->", 1)[0]
    rows = []
    for line in body.splitlines():
        if not line.startswith("| ") or line.startswith("| 章 ") or "|---" in line:
            continue
        rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def test_every_web_section_matches_a_manual_heading():
    desk = _heading_paths(DESK.read_text(encoding="utf-8"))
    over = manual.overlay(WEB.read_text(encoding="utf-8"))
    assert over, "网页版那一份一节都没切出来"
    stray = [s.path_text for s, _whole in over if s.path not in desk]
    assert not stray, f"网页版那一份这几节在《使用手册》里没有同名的一节（改了名就跟着改）：{stray}"


def test_every_not_on_the_web_ledger_row_is_rewritten_for_the_web():
    chapters = _chapter_titles()
    over = manual.overlay(WEB.read_text(encoding="utf-8"))
    exact = {s.path for s, _whole in over}
    whole = {s.path for s, w in over if w}
    missing = []
    for chapter, section, status, _phase, _note in _ledger_rows():
        if status not in ("不做", "待做", "文档"):
            continue
        title = chapters.get(chapter, "")
        path = (title,) if section.startswith("**") else (title, section)
        covered = path in exact or any(path[:n] in whole for n in range(1, len(path)))
        if not covered:
            missing.append(f"{chapter} {section}（{status}）")
    assert not missing, ("这几节网页版没有（或不一样），但 docs/使用手册_网页版.md 里没写网页版的说法——"
                         "网页上问到它，明言AI 会照电脑版的原文教人：" + "；".join(missing))


def _web_ctx() -> context.RequestContext:
    ident = service.Identity(username="张三", membership="pro", via="cloud", server_id="jxqc")
    return context.RequestContext(identity=ident, session_token="s", gls1="g", display_name="张三")


def test_the_desktop_answers_do_not_change():
    desk = manual.parse(DESK.read_text(encoding="utf-8"))
    assert [s.path for s in manual.sections()] == [s.path for s in desk]
    assert [s.body for s in manual.sections()] == [s.body for s in desk]
    assert "开到单独的窗口" in manual.answer_text("怎么把页面拖出来单独开")


def test_web_requests_get_the_web_words():
    with context.bind(_web_ctx()):
        secs = manual.sections()
        paths = [s.path for s in secs]
        assert ("整理",) in paths
        # 整理第 5 期做了：那一章不再整节换掉，只换网页上不一样的那几节（拖出去 = 下载、CAD 转换器在服务器上）
        assert ("整理", "提取文字") in paths and not manual.missing_on_web(("整理",))
        body = {s.path: s.body for s in secs}
        # 2026-11-01 转出来的文件拖得出去了：网页上拖到桌面 = 下载（不再说「拖不出去」）
        produced = body[("整理", "「转出来的文件」：打开、修改、改名、拖走")]
        assert "拖到桌面" in produced and "拖不出去" not in produced
        # 2026-11-23 这张表多了「修改」「改名」、两颗存文件夹的键并成一颗「存进文件夹」，网页版同一天做了：
        # 「转出来的文件」那一节照网页版那一份答（网页上只有 Excel 能改）；「存进文件夹」那一节两边一样，照电脑版答
        assert "网页上只有 Excel（.xlsx）能改" in produced and "存进云文件夹" not in produced
        assert not manual.missing_on_web(("整理", "存进文件夹：页面上的文件一起存进一单"))
        packed = body[("整理", "存进文件夹：页面上的文件一起存进一单")]
        assert "不用先选中哪一份" in packed and "网页版还是两颗键" not in packed
        # 2026-11-01：「转换规则」小窗能维护、首页「你还可以」能管理能滑了——网页版那一份里删掉这两节，网页上照电脑版答
        assert not manual.missing_on_web(("整理", "转换规则小窗"))
        assert not manual.missing_on_web(("首页", "「你还可以」那一排卡片"))
        assert "保存这一条" in body[("整理", "转换规则小窗")] and "网页版的小窗" not in body[("整理", "转换规则小窗")]
        assert "管理" in body[("首页", "「你还可以」那一排卡片")]
        assert not any(p[0] == "小眼睛" and len(p) > 1 for p in paths)
        got = manual.answer_text("怎么分屏")
        assert "网页版没有分屏" in got and "按住页签" not in got
        assert manual.missing_on_web(("小眼睛",))
        # 收件箱第 7 期做了：网页版那一份里删掉那一节，网页上照电脑版答
        assert not manual.missing_on_web(("资源", "AI 收件箱：资料齐不齐"))
        assert not manual.missing_on_web(("知识库", "AI 规矩"))
        assert not manual.missing_on_web(("资源", "报价页")), "报价页第 6 期做了：网页版那一份里删掉那一节"
        assert not manual.missing_on_web(("核对",))
    assert manual.missing_on_web(("资源", "AI 收件箱：资料齐不齐")) == "", "电脑版不认网页版那一份"


def test_guide_text_on_the_web_leaves_out_pages_the_web_does_not_have():
    desk_list = tour.guide_text()
    assert "「整理」" in desk_list
    with context.bind(_web_ctx()):
        web_list = tour.guide_text()
        assert "「整理」" in web_list and "「报价」" in web_list and "「核对」" in web_list
        assert tour.guide_text("核对") == tour.guide_text("check")
        assert tour.guide_text("整理") == tour.guide_text("format")
    assert "网页版" not in tour.guide_text("整理")


def test_page_manual_paths_are_real_manual_sections():
    desk = _heading_paths(DESK.read_text(encoding="utf-8"))
    assert set(tour.PAGE_MANUAL_PATH) == set(tour.PAGE_ZH)
    bad = {k: p for k, p in tour.PAGE_MANUAL_PATH.items() if p not in desk}
    assert not bad, f"这几页指的《使用手册》那一节不存在：{bad}"


def test_merge_keeps_order_and_replaces_whole_subtrees():
    desk = manual.parse("# 手册\n\n## 一、甲\n\n甲的导言\n\n### 子一\n\n子一正文\n\n### 子二\n\n子二正文\n\n"
                        "## 二、乙\n\n### 乙一\n\n乙一正文\n\n## 三、丙\n\n丙正文\n")
    over = manual.overlay("# 网页版\n\n## 一、甲\n\n### 子二\n\n网页上的子二\n\n## 二、乙\n\n"
                          "<!-- 整节替换 -->\n网页上没有乙\n")
    got = manual.merge(desk, over)
    assert [(s.path, s.body) for s in got] == [
        (("甲",), "甲的导言"), (("甲", "子一"), "子一正文"), (("甲", "子二"), "网页上的子二"),
        (("乙",), "网页上没有乙"), (("丙",), "丙正文"),
    ]
    assert [s.order for s in got] == list(range(len(got)))
