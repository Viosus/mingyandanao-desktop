"""写法整理：原文整份给模型，不再按关键词挑行（2026-12-17 用户拍板）。

由来：用户「我严重怀疑把所有文字内容给模型读都比用程序读要准确」；原先 `_excerpt` 按关键词挑行，
一个关键词都不沾的行模型看不到（10-21、10-23、10-27 三次补词）。现在配置、加工要求两问都把原文整份给，
给多少跟填表那一步一样；超过上限用 `rule_review.clip_keep_notes`（截文件尾巴、临时信息留着）。
"""

from __future__ import annotations

from bll.formats import ai_form, rule_review
from bll.formats import wording_pass as w

# 一个老关键词都不沾的行（配置词、加工要求词、地址与面号那几个都不沾）
_PLAIN = "下周三之前要到工地"


def _page(slug: str, title: str):
    from bll.knowledge.model import Page

    return Page(slug=slug, title=title, body="正文", feature="format", layout="forms", kind="rule", priority=2,
                status="confirmed", source="shipped", id=f"shipped:t/{slug}")


class _Asks:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def __call__(self, prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        self.prompts.append(prompt)
        return {}, ""


def _run(monkeypatch, source: str) -> list[str]:
    asks = _Asks()
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = {"items": [{"product_config": "6超白钢+12A+6超白钢", "glass_no": "GS-01"}], "requirements": "粗磨四边"}
    w.run(obj, source_text=source, rule_pages=[_page("b", "玻璃配置写全称"), _page("c", "加工要求规则按此顺序")],
          facts=None, program_rules=[], layout_key="contract", cfg={})
    return asks.prompts


def test_a_line_without_any_old_keyword_still_reaches_both_questions(monkeypatch) -> None:
    prompts = _run(monkeypatch, f"GS-01 6超白钢+12A+6超白钢 2400 1200\n{_PLAIN}\n")
    assert len(prompts) == 2
    assert _PLAIN in prompts[0] and _PLAIN in prompts[1]


def test_a_too_long_source_is_clipped_but_keeps_the_notes(monkeypatch) -> None:
    from bll.formats.content import NOTES_NAME

    monkeypatch.setattr(rule_review, "fill_limit", lambda: 200)
    body = "文件内容行。" * 300
    notes = f"【第 2 份 / 共 2 份：{NOTES_NAME}】\n临时说：门口那块先做"
    source = f"【第 1 份 / 共 2 份：订单.xlsx】\n{body}\n\n{notes}"
    prompts = _run(monkeypatch, source)
    assert len(prompts) == 2
    for prompt in prompts:
        assert "临时说：门口那块先做" in prompt
        assert prompt.count("文件内容行。") < 300
