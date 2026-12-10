"""「我的记忆」显示给人看的地方不摆英文码（2026-10-07 发 0.14.0 前的放行审）。

「记忆」页签原先把常用值写成 `salesman 常用值：张三`、单据一列直接写 `contract` / `statement`，编辑框里是
`格：salesman`——都是程序内部的模板键与版式码（铁律 6；共库口径「库里的码翻成中文，翻不出别摆原码」）。
存的正文格式不动，只翻显示。
"""

from __future__ import annotations

from bll.knowledge import memory
from bll.knowledge.model import Page


def _value_page(key: str, value: str, layout: str = "order") -> Page:
    return Page(slug="m", title="", body=f"格：{key}\n值：{value}", kind=memory.MEMORY_KIND, owner="zhang",
                feature="format", layout=layout)


def test_value_memories_are_shown_with_the_chinese_label() -> None:
    assert memory.shown_text(_value_page("salesman", "张三")) == "业务经理 常用值：张三"
    assert memory.shown_text(_value_page("customer_tel", "0532-1")) == "需方电话 常用值：0532-1"


def test_unknown_codes_never_show_up_raw() -> None:
    assert memory.key_label("weird_key") == "某一格"
    assert memory.shown_text(_value_page("weird_key", "x")) == "某一格 常用值：x"
    assert memory.layout_label("statement_seq") == "某一种单据"
    assert memory.layout_label("contract") and "contract" not in memory.layout_label("contract")
    assert memory.layout_label("any") == "" and memory.layout_label("") == ""


def test_preferences_are_shown_as_written() -> None:
    page = Page(slug="p", title="", body="回答先说结论", kind=memory.MEMORY_KIND, owner="zhang")
    assert memory.shown_text(page) == "回答先说结论"


def test_every_rememberable_key_has_a_label() -> None:
    conf = memory.settings({})
    for key in list(conf["personal_keys"]) + list(conf["customer_keys"]) + sorted(memory.NEVER_KEYS):
        assert memory.key_label(key) != "某一格", key


def test_the_panel_and_the_ai_tool_go_through_the_labels() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    # 知识库那一页的格子 2026-10-26 起由 bll/widgets/knowledge_text.memory_values 排（网页版同一份），页面转调它
    for rel in ("bll/widgets/knowledge_text.py", "bll/ai/memory_tools.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "{key} 常用值" not in src, rel
        assert "shown_text" in src and "layout_label" in src, rel
    panel = (root / "activity/memory_panel.py").read_text(encoding="utf-8")
    assert "{key} 常用值" not in panel and "memory_values" in panel
