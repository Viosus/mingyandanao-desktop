# -*- coding: utf-8 -*-
"""明言AI 的「知识库维护」模式（2026-11-24，`bll/ai/work_modes.KB_MAINTAIN`）。

用户原话：「公司知识库需要有一个独立的ai对话窗口做维护，可以直接从知识库进入，和明言助手共享历史和模型，其实就是明言助手的
知识库维护模式，纯粹为了方便用户使用。」拍板「右半边、另加新模式」（老的要口令的「维护模式」照旧留着）。

钉住的口径（业务那一半，零 Qt）：
- 随程序发的第六个模式，排在「知识库引导」后面、「维护模式」前面；一开始就开着知识库与规则、知识库引导、用户记忆三组，全程强模型；
- 认得这个键（老对话里写着它照它答）；指令取提示词「## 工作模式：kb_maintain」那一节，读不到用代码里那一句；
- 谁能用：岗位用得了知识库那一页、公司知识与 AI 规则两样里看得到一样；用不了的那一句只说原因；
- 常用工具栏多一样「知识库维护」（同一个判据）；
- 环境快照多两格：知识库页在哪个页签、选中的是哪一条。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import work_modes  # noqa: E402
from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


def test_it_is_the_sixth_builtin_mode_with_three_groups_open() -> None:
    from bll.ai.tools import TOOL_GROUPS

    mode = next(m for m in work_modes.builtins() if m.key == work_modes.KB_MAINTAIN)
    keys = [m.key for m in work_modes.builtins()]
    # 2026-12-06 起它和维护模式之间多了一个「价目表维护」：紧跟「知识库引导」、排在维护模式前面
    assert keys.index("kb_maintain") == keys.index("kb_guide") + 1 < keys.index("maintenance")
    assert mode.name == work_modes.KB_MAINTAIN_TITLE == "知识库维护"
    assert mode.groups == ("knowledge", "kb_guide", "memory") and all(g in TOOL_GROUPS for g in mode.groups)
    assert mode.strong and work_modes.strong_reason(mode) == "「知识库维护」模式"
    assert work_modes.normalize_key("kb_maintain") == work_modes.KB_MAINTAIN


def test_the_instructions_come_from_their_own_prompt_section() -> None:
    from bll.ai.chat_service import split_prompt

    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    head, guides, modes = split_prompt(text)
    assert "kb_maintain" in modes and "skill_list" in modes["kb_maintain"]
    assert "## 工作模式：kb_maintain" not in head, "只在这个模式下发给模型"
    mode = next(m for m in work_modes.builtins() if m.key == work_modes.KB_MAINTAIN)
    block = work_modes.prompt_block(mode, modes)
    assert block.startswith("【本对话的工作模式：知识库维护】") and modes["kb_maintain"] in block
    assert work_modes.KB_MAINTAIN_FALLBACK in work_modes.prompt_block(mode, {})
    # 「知识库与规则」那一组原先那句「不用开维护模式」改准了：普通对话与知识库维护模式里都能维护
    assert "不用开要口令的维护模式" in guides["knowledge"]


def test_who_can_use_it(monkeypatch) -> None:
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc"))
    assert work_modes.kb_maintain_allowed() and work_modes.kb_maintain_refusal() == ""
    # 看不到公司知识库、看得到 AI 规则：还能维护规则，照样摆（知识库引导那时不摆）
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN,)))
    assert work_modes.kb_maintain_allowed() and not work_modes.kb_guide_allowed()
    # 两样都看不到：不摆，那一句只说原因
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    assert not work_modes.kb_maintain_allowed()
    assert work_modes.kb_maintain_refusal() == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。"
    assert work_modes.resolve(None, work_modes.KB_MAINTAIN).key == work_modes.NORMAL, "老对话照普通对话答"


def test_a_role_without_the_knowledge_page_cannot_use_it(monkeypatch) -> None:
    from bll.auth import features

    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc"))
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "kb")
    assert not work_modes.kb_maintain_allowed()
    assert work_modes.kb_maintain_refusal() == features.hidden_said("kb") + "。"


def test_the_tools_bar_lists_it_under_the_same_rule(monkeypatch) -> None:
    from bll.widgets import chat_text

    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc"))
    assert ("kb_maintain", "知识库维护", "edit") in chat_text.chat_tools()
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    assert "kb_maintain" not in [k for k, _n, _i in chat_text.chat_tools()]


def test_the_environment_says_which_tab_and_item_are_in_view() -> None:
    from bll.agent import env

    text = env.note({"page": "dict", "page_title": "知识库", "knowledge_tab": "AI 规矩",
                     "knowledge_item": "「玻璃配置写全称」（编号 rule:8）"})
    assert "知识库页此刻在「AI 规矩」页签，选中的是「玻璃配置写全称」（编号 rule:8）。" in text
    assert "「这一条」" in text
    plain = env.note({"page": "orders", "page_title": "资源"})
    assert "知识库页" not in plain and "「这一条」" not in plain
    assert env.Snapshot.from_dict({"knowledge_tab": "公司知识"}).knowledge_tab == "公司知识"
