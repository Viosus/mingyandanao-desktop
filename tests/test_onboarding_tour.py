"""新手引导文案与明言AI 的 `app_guide` 工具（2026-10-11）。

钉住三件事：
① `config/prompt_tour.md` 这份随包的真文案本身合规——能解析、认门 8～11 步、每页 2～4 步、每步 70 字以内
   且最多三句、纯文字（铁律 5）、页名与锚都对得上壳层的名册（`activity/ui_actions`、`activity/nav_map`）；
② `bll/onboarding/tour.py` 的解析永不抛（写坏的行记进 `problems`）、`guide_text` 交回的就是文案原话；
③ `app_guide` 常驻、只读、有中文名、交回的就是 `guide_text`，`config/prompt_chat.md` 第七条写明它是
   「不许编界面」那条唯一的例外来源——用户问「X 在哪 / 怎么用」时答的和界面上第一次看到的是同一份。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bll.onboarding import tour

ROOT = Path(__file__).resolve().parents[1]
_TERMINATORS = "。！？"


def _plain_helpers():
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    return _pictograph_in, _MARKDOWN_MARKERS


@pytest.fixture(scope="module")
def real_tour() -> tour.Tour:
    text = (ROOT / "config" / "prompt_tour.md").read_text(encoding="utf-8-sig")
    return tour.parse(text)


# ================================================================ 1. 随包那份文案

def test_the_shipped_copy_parses_clean(real_tour) -> None:
    assert real_tour.problems == [], real_tour.problems
    assert 8 <= len(real_tour.app) <= 11, len(real_tour.app)
    assert real_tour.pages
    for key, steps in real_tour.pages.items():
        assert 2 <= len(steps) <= 4, f"{key}：{len(steps)} 步"


def test_every_step_is_short_and_plain(real_tour) -> None:
    pictograph_in, markers = _plain_helpers()
    steps = list(real_tour.app) + [s for ss in real_tour.pages.values() for s in ss]
    assert steps
    for s in steps:
        assert s.anchor and s.text
        assert len(s.text) <= 70, s.text
        assert sum(s.text.count(t) for t in _TERMINATORS) <= 3, s.text
        assert not pictograph_in(s.text), s.text
        assert not any(m in s.text for m in markers), s.text


def test_anchors_and_names_line_up_with_the_shell(real_tour) -> None:
    from activity import ui_actions

    sidebar_keys = [tour.anchor_kind(s.anchor) for s in real_tour.app]
    assert any(kind == "sidebar" for kind, _arg in sidebar_keys)
    for kind, arg in sidebar_keys:
        if kind == "sidebar":
            assert arg in ui_actions.KNOWN_PAGES, arg
    # AI 契约里的别名（kb / about）两边一致、落点相同
    assert set(tour.PAGE_ALIASES) <= set(ui_actions._OPEN_PAGE_ALIASES)          # noqa: SLF001
    for alias, target in tour.PAGE_ALIASES.items():
        assert ui_actions._OPEN_PAGE_ALIASES[alias][0] == target, alias        # noqa: SLF001
    # 侧栏上的名字就是壳层那份页名
    for key, zh in tour.PAGE_ZH.items():
        assert ui_actions.PAGE_TITLES.get(key) == zh, key
    assert set(tour.page_keys()) <= set(ui_actions.KNOWN_PAGES)
    assert set(real_tour.pages) <= set(ui_actions.KNOWN_PAGES)


def test_sidebar_groups_match_nav_map() -> None:
    from activity import nav_map

    expect = {}
    for label, items in nav_map.NAV_SECTIONS:
        for key, _label, _icon in items:
            expect[tour.page_key(key)] = label
    for key, _label, _icon in nav_map.NAV_BOTTOM:
        expect[tour.page_key(key)] = "最下面"
    assert tour.SIDEBAR_GROUP == expect
    assert tour.SIDEBAR_GROUP["home"] == "" and tour.SIDEBAR_GROUP["settings"] == "最下面"


# ================================================================ 2. 解析与 guide_text

def test_parse_records_problems_without_raising() -> None:
    got = tour.parse("## app\n- sidebar:home | 嗨\n这一行不是步骤\n## 奇怪的节\n- x | y\n")
    assert [s.text for s in got.app] == ["嗨"]
    assert len(got.problems) == 3, got.problems
    assert any("不是「- 锚 | 文案」" in p for p in got.problems)
    assert any("认不出的节名" in p for p in got.problems)
    assert any("不在任何一节里" in p for p in got.problems)
    alone = tour.parse("- x | y\n")
    assert not alone.app and not alone.pages and len(alone.problems) == 1
    # page:<key> 用的是栈里的 key；AI 契约里的别名换过来
    aliased = tour.parse("## page:kb\n- tabs | 四个页签。\n")
    assert list(aliased.pages) == ["dict"] and aliased.steps_for("kb") == aliased.steps_for("dict")
    assert tour.parse("").problems == [] and tour.anchor_kind("sidebar:kb") == ("sidebar", "dict")
    assert tour.anchor_kind("eye") == ("eye", "") and tour.anchor_kind("confirm") == ("widget", "confirm")


def test_copy_path_finds_the_shipped_file() -> None:
    p = tour.copy_path()
    assert p is not None and p.name == tour.COPY_FILE and p.is_file()
    assert p.resolve() == (ROOT / "config" / tour.COPY_FILE).resolve()


def test_guide_text_is_the_copy_verbatim(real_tour) -> None:
    said = tour.guide_text("整理")
    assert said.splitlines()[0] == "「整理」在侧栏「文件与知识」那一组。"
    assert "「整理」怎么用：" in said
    for s in real_tour.pages["format"]:
        assert s.text in said, s.text
    # 别名、key、中文名三种问法答的是同一份
    assert tour.guide_text("kb") == tour.guide_text("知识库") == tour.guide_text("dict")
    assert tour.guide_text("设置").splitlines()[0] == "「设置」在侧栏最下面。"
    assert tour.guide_text("首页").splitlines()[0] == "「首页」在侧栏最上面那几项里。"


def test_guide_text_unknown_page_lists_what_it_can_answer() -> None:
    # 2026-10-21 起「报价」有引导了（侧栏上自己的一项），这里换一页没有引导的问
    said = tour.guide_text("交付")
    assert said.startswith("没有「交付」这一页的引导。")
    for zh in tour.PAGE_ZH.values():
        assert zh in said


def test_guide_text_without_a_page_is_one_where_line_per_page() -> None:
    lines = tour.guide_text().splitlines()
    assert len(lines) == len(tour.PAGE_ZH)
    for zh in tour.PAGE_ZH.values():
        assert any(line.startswith(f"「{zh}」在侧栏") for line in lines), zh


def test_guide_text_says_why_when_the_copy_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(tour, "copy_path", lambda: None)
    assert tour.guide_text("整理") == f"找不到新手引导文案 {tour.COPY_FILE}"


# ================================================================ 3. app_guide 工具

def test_app_guide_is_a_resident_readonly_tool_with_a_chinese_name() -> None:
    from bll.ai import tools
    from ui.widgets.chat_bubbles import ToolStrip

    spec = tools.TOOLS["app_guide"]
    assert "app_guide" in tools.CORE_TOOLS
    assert spec.readonly and spec.surface == "data" and not spec.requires_mode and not spec.requires_cap
    assert spec.parameters["properties"]["page"]["type"] == "string"
    assert spec.parameters.get("required", []) == []
    assert spec.handler(None, {"page": "整理"}) == tour.guide_text("整理")
    assert spec.handler(None, {}) == tour.guide_text()
    assert ToolStrip._NAME_ZH.get("app_guide")                                   # noqa: SLF001
    core = [t["function"]["name"] for t in tools.tool_schemas("normal", [])]
    assert "app_guide" in core


def test_prompt_rule_seven_names_app_guide_as_the_only_exception() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    seven = text.split("\n七、", 1)[1].split("\n八、", 1)[0]
    assert "app_guide" in seven and "唯一的例外" in seven
    assert "一个字不补" in seven
