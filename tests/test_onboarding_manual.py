"""《使用手册》按问题找节（`bll/onboarding/manual.py`，2026-10-14）。

读的就是仓库里真的 `docs/使用手册.md`：手册改了、节名换了，这里的典型问题要还能找到对的那一节——
找不到就说明手册那一节的标题写得让人搜不到（或者搜的那一套退化了），两样都要修。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from bll.onboarding import manual

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "docs" / "使用手册.md"


@pytest.fixture(autouse=True)
def _fresh_cache():
    manual._CACHE.update(key=None, sections=[], index=None)
    yield
    manual._CACHE.update(key=None, sections=[], index=None)


# ---------------------------------------------------------------- 切节

SAMPLE = """# 某软件 使用手册

导言写在总标题下面。

---

## 一、资源

资源页是订单的总入口。

### 订单文件夹

双击进文件夹。

#### 改状态

右键选「改状态」。

```
# 这一行在代码块里，不是标题
```

### 空着的一节
#### 只有下级

下级正文。

## 十二、设置

外观、账号。
"""


def test_parse_builds_title_paths_without_the_document_title_or_numbering() -> None:
    secs = manual.parse(SAMPLE)
    paths = [s.path_text for s in secs]
    assert paths == [
        "资源",
        "资源 › 订单文件夹",
        "资源 › 订单文件夹 › 改状态",
        "资源 › 空着的一节 › 只有下级",
        "设置",
    ]
    assert [s.level for s in secs] == [2, 3, 4, 4, 2]
    assert [s.order for s in secs] == list(range(len(secs)))


def test_parse_keeps_the_body_verbatim_and_ignores_headings_inside_code_fences() -> None:
    secs = {s.path_text: s for s in manual.parse(SAMPLE)}
    status = secs["资源 › 订单文件夹 › 改状态"]
    assert status.title == "改状态"
    assert "右键选「改状态」。" in status.body
    assert "# 这一行在代码块里，不是标题" in status.body
    # 分隔线不进正文；导言（总标题下、第一个 ## 之前）路径为空，不交
    assert all("---" not in s.body for s in secs.values())
    assert not any("导言" in s.body for s in secs.values())


def test_the_real_manual_is_found_and_split_into_small_sections() -> None:
    assert manual.manual_path() == MANUAL
    secs = manual.sections()
    assert len(secs) >= 100, "手册要切得出一件事一节的小节，问的时候才找得准"
    assert all(s.path and s.body for s in secs)
    tops = {s.path[0] for s in secs}
    for page in ("首页", "待办", "资源", "明言AI", "整理", "核对", "知识库", "客户", "会话记录", "设置", "小眼睛"):
        assert page in tops, f"手册里少了一章：{page}"


# ---------------------------------------------------------------- 找节

@pytest.mark.parametrize("question, must", [
    ("怎么设提醒", "提醒"),
    ("待办怎么设置提醒时间", "提醒"),
    ("报价在哪", "报价"),
    ("怎么改订单状态", "状态"),
    ("怎么把页签拖出来", "单独的窗口"),
    ("怎么分屏", "分屏"),
    ("CAD 转换器怎么装", "CAD"),
    ("怎么登录公司账号", "登录"),
    ("字太小了怎么调", "外观"),
    ("怎么重新看新手引导", "新手引导"),
    ("怎么导入料单", "导入"),
    ("双端同步是干什么的", "双端同步"),
    ("怎么上传录音", "上传录音"),
    ("返回键在哪", "返回"),
    ("怎么检查更新", "更新"),
])
def test_typical_questions_find_the_right_section_first(question: str, must: str) -> None:
    found = manual.search(question)
    assert found, f"「{question}」一节都没找到"
    assert must in found[0].path_text, (
        f"「{question}」排第一的是「{found[0].path_text}」，前三：{[s.path_text for s in found]}")


@pytest.mark.parametrize("question, chapter", [
    ("整理在哪", "整理"), ("核对怎么用", "核对"), ("待办在哪", "待办"), ("首页有什么", "首页"),
])
def test_asking_where_a_page_is_brings_its_chapter_intro_first(question: str, chapter: str) -> None:
    """去掉问话只剩一个页名时，那一章的导言排第一（正文里反复提到这个词的小节不许靠词频压过它）。"""
    assert manual.search(question)[0].path_text == chapter


def test_a_page_name_plus_a_specific_question_finds_the_specific_section() -> None:
    """页名后面还跟着具体的事（「待办怎么设置提醒时间」），不许把那一章的导言顶上来。"""
    first = manual.search("待办怎么设置提醒时间")[0]
    assert first.path[0] == "待办" and len(first.path) > 1


def test_a_lone_character_left_by_the_question_does_not_pull_in_unrelated_sections() -> None:
    """「核对怎么用」去掉「怎么」剩下的「用」不当检索词：前三节都得在核对那一章里。"""
    assert all(s.path[0] == "核对" for s in manual.search("核对怎么用"))


@pytest.mark.parametrize("question", ["今天天气怎么样", "帮我写一首诗", "股票明天涨不涨"])
def test_unrelated_questions_find_nothing(question: str) -> None:
    assert manual.search(question) == []
    assert manual.answer_text(question) == ""


def test_search_is_deterministic_and_respects_top_k() -> None:
    a = [s.path_text for s in manual.search("怎么分屏", top_k=5)]
    b = [s.path_text for s in manual.search("怎么分屏", top_k=5)]
    assert a == b and 1 <= len(a) <= 5
    assert len(manual.search("怎么分屏", top_k=1)) == 1
    assert manual.search("怎么分屏", top_k=0) == []
    assert manual.search("") == [] and manual.search("   ") == []


# ---------------------------------------------------------------- 交给模型的那一段

def test_answer_text_cites_each_section_and_stays_within_the_limit() -> None:
    text = manual.answer_text("怎么设提醒", top_k=3, max_chars=3000)
    assert text.startswith("【使用手册 › ")
    assert len(text) <= 3000
    first = manual.search("怎么设提醒")[0]
    assert f"【使用手册 › {first.path_text}】\n{first.body[:20]}" in text


def test_answer_text_truncates_a_long_first_section() -> None:
    text = manual.answer_text("怎么设提醒", max_chars=60)
    assert len(text) <= 60 and text.endswith("…")
    assert manual.answer_text("怎么设提醒", max_chars=0) == ""


def test_render_drops_whole_sections_that_do_not_fit() -> None:
    secs = manual.parse(SAMPLE)
    one = manual.render(secs[:1], max_chars=10_000)
    both = manual.render(secs[:2], max_chars=len(one) + 3)     # 第二节放不下：整节不放，不截半节
    assert both == one


# ---------------------------------------------------------------- 找不到手册

def test_no_manual_means_empty_results_not_an_error(monkeypatch) -> None:
    monkeypatch.setattr(manual, "manual_path", lambda: None)
    assert manual.sections() == []
    assert manual.search("怎么设提醒") == []
    assert manual.answer_text("怎么设提醒") == ""


def test_a_manual_that_vanished_after_lookup_is_treated_as_missing(monkeypatch, tmp_path) -> None:
    gone = tmp_path / "使用手册.md"
    monkeypatch.setattr(manual, "manual_path", lambda: gone)
    assert manual.sections() == [] and manual.search("报价在哪") == []


def test_frozen_package_reads_the_manual_next_to_the_exe(monkeypatch, tmp_path) -> None:
    """冻结包：安装脚本把手册装到 `{app}\\docs\\使用手册.md`，与 ERPF.exe 同级的 docs 目录（不在 _internal 下）。"""
    (tmp_path / "docs").mkdir()
    doc = tmp_path / "docs" / "使用手册.md"
    doc.write_text(SAMPLE, encoding="utf-8")
    monkeypatch.setattr(manual, "_frozen", lambda: True)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ERPF.exe"))
    assert manual.manual_path() == doc.resolve()


def test_sections_follow_the_file_when_it_changes(monkeypatch, tmp_path) -> None:
    doc = tmp_path / "使用手册.md"
    doc.write_text("## 甲\n\n正文。\n", encoding="utf-8")
    monkeypatch.setattr(manual, "manual_path", lambda: doc)
    assert [s.path_text for s in manual.sections()] == ["甲"]
    doc.write_text("## 乙乙\n\n另一份正文，长一些。\n", encoding="utf-8")
    assert [s.path_text for s in manual.sections()] == ["乙乙"]


# ---------------------------------------------------------------- 手册本身

_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")


def test_the_manual_has_no_emoji() -> None:
    hits = [f"{n}: {line.strip()}" for n, line in enumerate(MANUAL.read_text(encoding="utf-8").splitlines(), 1)
            if _EMOJI.search(line)]
    assert not hits, "手册里不许有 emoji：\n" + "\n".join(hits)
