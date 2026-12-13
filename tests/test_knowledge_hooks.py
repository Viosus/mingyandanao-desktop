"""公司知识层接进七个 LLM 入口（2026-09-26）：每个入口都带上挑出来的页、都记账，
**没有页时提示词与以前逐字相同**（既有三个来源一字不裁）。

不跑真模型：直接看拼出来的提示词。装配的页来源整份打桩（`bll.knowledge.sources.load_pages`）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.knowledge import sources  # noqa: E402
from bll.knowledge.model import Page, normalize  # noqa: E402
from bll.store import db  # noqa: E402


def _page(slug, body, **kw) -> Page:
    p = Page(slug=slug, title=slug, body=body, source="db", id=f"db:{slug}")
    for k, v in kw.items():
        setattr(p, k, v)
    return normalize(p)


@pytest.fixture
def pages(monkeypatch):
    got = {"pages": []}
    monkeypatch.setattr(sources, "load_pages", lambda *_a, **_k: (list(got["pages"]), {}))
    return got


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 对话

def test_chat_prompt_carries_rules_then_pages(conn, pages) -> None:
    """2026-09-30 起对话的规则也从规则库挑（原先 skill_entries 那一段并进来了）：规则段在前、知识段在后。
    （原名「…_and_keeps_the_two_tuple」：只回二元组的 `build_system_prompt` 2026-10-04 删了，生产代码早就
    直接调 `build_system_prompt_ex`；带不带 user_text 拼出来的提示词一样，下面照旧比着。）"""
    from bll.ai.chat_service import build_system_prompt_ex
    from bll.knowledge.assemble import RULES_HEAD

    pages["pages"] = [_page("rule-neg", "负色号是关闭层", feature="chat", kind="rule"),
                      _page("co", "本厂对账单按最低计费面积算", feature="chat"),
                      _page("fmt", "只给转格式的", feature="format")]
    prompt, fell_back, _asm = build_system_prompt_ex(conn, "check", "normal")
    assert not fell_back
    assert "负色号是关闭层" in prompt and "本厂对账单按最低计费面积算" in prompt
    assert "只给转格式的" not in prompt
    assert prompt.index(RULES_HEAD) < prompt.index("〔公司知识")
    p2, _fb, asm = build_system_prompt_ex(conn, "check", "normal", user_text="随便问一句")
    assert p2 == prompt and asm is not None and asm.included == ["db:co"]
    assert asm.rules == ["db:rule-neg"]
    # 维护模式那句仍在最后
    maint, _fb, _asm = build_system_prompt_ex(conn, "check", "maintenance")
    assert maint.index("〔公司知识") < maint.index("【本会话是维护模式】")


def test_chat_prompt_is_unchanged_when_there_are_no_pages(conn, pages) -> None:
    from bll.ai.chat_service import _HARD_RULES, build_system_prompt_ex

    prompt, _fb, _asm = build_system_prompt_ex(conn, "check", "normal")
    assert "〔公司知识" not in prompt and prompt.endswith(_HARD_RULES)


def test_chat_customer_page_needs_the_word_in_the_users_sentence(conn, pages) -> None:
    from bll.ai.chat_service import build_system_prompt_ex

    pages["pages"] = [_page("gl", "冠鲁的单子编号常写两遍", feature="chat", match_terms=("冠鲁",))]
    _p, _fb, asm = build_system_prompt_ex(conn, "check", "normal", user_text="看看订单")
    assert asm.included == []
    _p, _fb, asm = build_system_prompt_ex(conn, "check", "normal", user_text="冠鲁那一单怎么了")
    assert asm.included == ["db:gl"] and asm.probe_hits == {"db:gl": ["冠鲁"]}


def test_run_turn_notices_only_when_pages_were_dropped(conn, pages, monkeypatch, tmp_path) -> None:
    """裁了页原先发一句 notice；2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」，对话里不再说，
    只进回执（与「表没建」那类说明一样）。"""
    from bll.ai import chat_service
    from bll.ai.llm_client import ChatResult

    # 对话预算缺省 3000 字：第一页装得下、第二页装不下 → 正好裁一页
    pages["pages"] = [_page("a", "字" * 1800, feature="chat", priority=2),
                      _page("b", "字" * 1800, feature="chat", priority=2)]
    monkeypatch.setattr(chat_service, "chat",
                        lambda *a, **k: ChatResult(content="好的", tool_calls=[], finish_reason="stop"))
    svc = chat_service.ChatService(db_path=str(tmp_path / "erpf.db"))
    sid = svc.create_session("t")
    events = []
    svc.run_turn(sid, "你好", lambda kind, payload: events.append((kind, payload)))
    notices = [p for k, p in events if k == "notice"]
    assert not any("略去" in n for n in notices), events
    from bll.knowledge import knowledge_log

    rows = [json.loads(l) for l in knowledge_log.log_path().read_text(encoding="utf-8-sig").splitlines()]
    assert rows and rows[-1]["功能"] == "chat" and len(rows[-1]["为省篇幅略去"]) == 1


# ---------------------------------------------------------------- 转格式

def test_ai_form_prompt_appends_pages_after_the_rules_and_before_the_source(pages) -> None:
    from bll.formats.ai_form import _prompt

    rules = "〔规则 · 必须遵守〕\n规则1【需方和项目名称是两样东西】正文"
    plain, keys = _prompt("加工承揽合同", None, rules=rules)
    with_k, keys2 = _prompt("加工承揽合同", None, rules=rules, knowledge="〔公司知识〕\n〔db:x〕某页\n正文")
    assert keys == keys2
    assert with_k != plain and "〔db:x〕某页" in with_k
    assert with_k.index("〔db:x〕") > with_k.index("【这种单据在格式上的细节】")
    assert with_k.index("〔db:x〕") < with_k.index("【原文开始】")
    # 没有页：逐字相同
    assert _prompt("加工承揽合同", None, rules=rules, knowledge="")[0] == plain


def test_ai_form_picks_pages_by_layout_and_customer_words(pages) -> None:
    from bll.knowledge.assemble import Context, assemble

    pages["pages"] = [_page("c", "合同页", feature="format", layout="contract"),
                      _page("o", "订单页", feature="format", layout="order"),
                      _page("jx", "青岛锦绣的习惯", feature="format", match_terms=("青岛锦绣",))]
    got = assemble(Context(feature="format", layout="contract", text_probe="盖章：青岛锦绣前程"))
    assert set(got.included) == {"db:c", "db:jx"}
    got = assemble(Context(feature="format", layout="order", text_probe="无关"))
    assert got.included == ["db:o"]


def test_convert_log_records_pages_only_when_given(tmp_path, monkeypatch) -> None:
    from bll.formats import convert_log

    monkeypatch.setattr(convert_log, "log_path", lambda: tmp_path / "转格式记录.log")
    convert_log.record(layout_key="contract", model="m", prompt_chars=1, source_chars=2,
                       reply_chars=3, obj={}, rules=["shipped:rules/a"])
    convert_log.record(layout_key="contract", model="m", prompt_chars=1, source_chars=2,
                       reply_chars=3, obj={}, rules=["shipped:rules/a"], pages=["db:1"], omitted=[])
    rows = [json.loads(l) for l in (tmp_path / "转格式记录.log").read_text(encoding="utf-8-sig").splitlines()]
    assert "带了哪几页知识" not in rows[0]
    assert rows[1]["带了哪几页知识"] == ["db:1"] and rows[1]["为省篇幅略去"] == []


def test_custom_form_and_drawing_prompts_take_the_block_and_are_unchanged_without_it() -> None:
    from bll.formats.custom_form import BlankForm, build_prompt
    from bll.formats.drawing_brief import drawing_prompt

    form = BlankForm(ok=True, picture="A1=标题", nrows=3, ncols=2)
    plain = build_prompt(form)
    assert build_prompt(form, "") == plain
    got = build_prompt(form, "〔公司知识〕\n〔db:k〕页")
    assert "〔db:k〕页" in got and got.index("〔db:k〕") < got.index("【原始资料开始】")
    d0 = drawing_prompt("图上文字", ["a.dwg"], "规矩一")
    assert drawing_prompt("图上文字", ["a.dwg"], "规矩一", "") == d0
    d1 = drawing_prompt("图上文字", ["a.dwg"], "规矩一", "〔公司知识〕\n〔db:d〕图纸页")
    assert "〔db:d〕图纸页" in d1 and d1.index("〔db:d〕") < d1.index("【原文开始】")


# ---------------------------------------------------------------- 核对与识图

def test_ai_review_block_uses_doc_kinds_and_probe(pages) -> None:
    from bll.check.ai_review import FileView, _knowledge_block

    pages["pages"] = [_page("k", "料单核对要看重复编号", feature="check", doc_kind="material_list"),
                      _page("x", "别的单据", feature="check", doc_kind="contract"),
                      _page("f", "转格式的", feature="format")]
    views = [FileView(index=1, box="核对框 1", path="a.xls", name="a.xls",
                      module_kind="material_list", text="BL-503 两行")]
    text, note = _knowledge_block(views)
    assert "料单核对要看重复编号" in text and "别的单据" not in text and "转格式的" not in text
    assert note == ""


def test_ai_review_prompt_loader_walks_the_shared_search_path(monkeypatch, tmp_path) -> None:
    """`_prompt` 改走 `bll.config.load_prompt_text`：用户配置目录那份优先。"""
    from bll import config as cfg
    from bll.check import ai_review

    user_dir = tmp_path / "cfg"
    user_dir.mkdir()
    (user_dir / "prompt_check_ai.md").write_text("用户改过的核对提示词", encoding="utf-8")
    monkeypatch.setattr(cfg, "user_config_dir", lambda: user_dir)
    assert ai_review._prompt() == "用户改过的核对提示词"          # noqa: SLF001


def test_scan_prompt_carries_scan_pages_even_without_a_connection(pages) -> None:
    from bll.parsers.scan_material import _prompt

    pages["pages"] = [_page("s", "本厂料单的备注列常写图号", feature="scan"),
                      _page("c", "对话的", feature="chat")]
    got = _prompt(None)
    assert "本厂料单的备注列常写图号" in got and "对话的" not in got
    assert got.index("绝对不许编造编号") < got.index("〔公司知识")


# ---------------------------------------------------------------- 界面契约

def test_focus_dict_accepts_the_pages_tab() -> None:
    from activity.ui_actions import resolve

    page, params, why = resolve("focus_dict", {"tab": "pages", "keyword": "冠鲁"})
    assert (page, why) == ("dict", "") and params == {"focus": "pages", "keyword": "冠鲁"}
    _page_, _p, why = resolve("focus_dict", {"tab": "nope"})
    assert "pages" in why and "公司知识" in why


def test_prompt_chat_glosses_mention_the_pages_tab_and_rule_one_stays() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    # 0.14.0 放行审补了「我的记忆」（focus_dict 早就认 memory，提示词没跟上）；2026-10-08 话术库撤了、记忆改叫用户记忆；
    # 2026-12-11 加「原件」（知识库原件的管理页签）
    assert "focus_dict（打开知识库里的归一词典、AI 规矩、公司知识、行业通识、用户记忆、原件并定位）" in text
    assert "一、**凡是涉及库里数据的问题，必须先调工具，拿到返回再回答。**" in text
