# -*- coding: utf-8 -*-
"""明言AI 的「价目表维护」模式（2026-12-06，`bll/ai/work_modes.PRICE_MAINTAIN`）：模式那一半（零 Qt）。

用户 2026-12-06 要从报价页「价目表」那一段开一个明言AI 对话，帮人找条目、改价钱、整理流动价格、加工费、约定价、本厂参数。
工具那一半在 `tests/test_price_tools.py`，界面那一半在 `tests/test_price_maintain_offscreen.py`。钉住的口径：

- 随程序发的第七个模式，排在「知识库维护」后面、要口令的「维护模式」前面；一开始就开着「报价与价目表」那一组，全程强模型；
- 认得这个键（老对话里写着它照它答）；指令取提示词「## 工作模式：price_maintain」那一节，读不到用代码里那一句；
- 谁能用：岗位用得了报价页「价目表」那一段、又有「维护价格」的人；**判不出按没有**（价钱 fail closed）；用不了的那一句只说原因；
- 常用工具栏多一样「价目表维护」（同一个判据）；
- 环境快照多两格：价目表在哪个页签、选中的是哪一行；
- 提示词：「报价与价目表」那一组的用法里六个新工具都说到了、不再说「只有管理员」；铁律一那几句一个字没动；
- 这个模式的对话里：指令进第一条 system、那一组的工具从第一轮就在、走强模型；没有「维护价格」的人看不到成本价那几个工具。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import work_modes  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.pricing import books  # noqa: E402

NEW_TOOLS = ("price_search", "brand_table_edit", "cost_cell_add", "agreed_price_save", "cost_params",
             "cost_params_update")


def _editor(monkeypatch, on: bool) -> None:
    monkeypatch.setattr(books, "can_edit_prices", lambda: on)


def _prompt():
    from bll.ai.chat_service import split_prompt

    return split_prompt((ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8"))


def test_it_is_the_seventh_builtin_mode_with_the_pricing_group_open() -> None:
    from bll.ai.tools import TOOL_GROUPS

    keys = [m.key for m in work_modes.builtins()]
    assert keys.index("price_maintain") == keys.index("kb_maintain") + 1 == keys.index("maintenance") - 1
    mode = next(m for m in work_modes.builtins() if m.key == work_modes.PRICE_MAINTAIN)
    assert mode.name == work_modes.PRICE_MAINTAIN_TITLE == "价目表维护" and mode.builtin
    assert mode.groups == work_modes.PRICE_MAINTAIN_GROUPS == ("pricing",) and "pricing" in TOOL_GROUPS
    assert mode.strong and work_modes.strong_reason(mode) == "「价目表维护」模式"
    assert work_modes.normalize_key("price_maintain") == work_modes.PRICE_MAINTAIN
    assert set(NEW_TOOLS) < set(TOOL_GROUPS["pricing"][2]), "这一组里就有维护价目表的那六个工具"


def test_the_instructions_come_from_their_own_prompt_section() -> None:
    head, guides, modes = _prompt()
    text = modes["price_maintain"]
    assert "price_search" in text and "先找到再动手" in text and "同一批改动一次交完" in text
    assert "数只照他说的或调价通知上写的填" in text and "【应用此刻的样子】" in text
    assert "## 工作模式：price_maintain" not in head and "本对话是「价目表维护」" not in head, "只在这个模式下发给模型"
    assert all("本对话是「价目表维护」" not in g for g in guides.values()), "模式那一节不许混进工具组的用法"
    mode = next(m for m in work_modes.builtins() if m.key == work_modes.PRICE_MAINTAIN)
    block = work_modes.prompt_block(mode, modes)
    assert block.startswith("【本对话的工作模式：价目表维护】") and text in block
    # 数据盘上老的覆盖文件没有那一节：退回代码里那一句
    fallback = work_modes.prompt_block(mode, {})
    assert work_modes.PRICE_MAINTAIN_FALLBACK in fallback and "price_search" in fallback


def test_the_pricing_group_guide_covers_the_new_tools() -> None:
    head, guides, _modes = _prompt()
    guide = guides["pricing"]
    for name in NEW_TOOLS + ("cost_price_update", "price_rows_delete", "brand_prices", "cost_cells", "price_books"):
        assert name in guide, name
    assert "只有管理员" not in guide, "改价钱的是有「维护价格」的人，不只是管理员"
    assert "都会弹确认卡" in guide and "数只照用户说的或通知上写的填" in guide
    assert "read_file 读不出字" in guide and "convert_file" in guide, "图片与扫描件的调价通知要先转成文字"
    assert "图片也读得出字" not in guide
    # 报价那几条原样留着
    assert "quote_from_text" in guide and "利润系数不是算出来的" in guide and "本厂报价知识" in guide
    # 常驻段：【工具分组】里说得到这一组管价目表、这个模式里它一开始就开着
    assert "「价目表维护」对话里，这一组一开始就开着" in head and "开「报价与价目表」那一组" in head


def test_who_can_use_it(monkeypatch) -> None:
    from bll.auth import service

    monkeypatch.setattr(service, "can_admin", lambda cfg=None: False)
    monkeypatch.setattr(service, "can_see_price", lambda *a, **k: True)
    granted = Identity("zs", "pro", "cloud", "jxqc", caps=(caps.PRICE_EDIT,))
    plain = Identity("zs", "pro", "cloud", "jxqc")
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: granted)
    assert work_modes.price_maintain_allowed() and work_modes.price_maintain_refusal() == ""
    assert work_modes.resolve(None, work_modes.PRICE_MAINTAIN).key == work_modes.PRICE_MAINTAIN
    # 没有「维护价格」：不摆，那一句只说原因；老对话照普通对话答
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: plain)
    assert not work_modes.price_maintain_allowed()
    assert work_modes.price_maintain_refusal() == "没有「维护价格」权限。"
    assert work_modes.resolve(None, work_modes.PRICE_MAINTAIN).key == work_modes.NORMAL
    assert work_modes.PRICE_MAINTAIN not in [m.key for m in work_modes._shown_builtins()]   # noqa: SLF001
    # 管理员恒有
    monkeypatch.setattr(service, "can_admin", lambda cfg=None: True)
    assert work_modes.price_maintain_allowed()


def test_a_role_without_the_price_tables_cannot_use_it(monkeypatch) -> None:
    from bll.auth import features

    _editor(monkeypatch, True)
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "pricing.prices")
    assert not work_modes.price_maintain_allowed()
    assert work_modes.price_maintain_refusal() == features.hidden_said("pricing.prices") + "。"


def test_when_the_permission_cannot_be_told_it_is_not_offered(monkeypatch) -> None:
    """价钱 fail closed：权限判不出来（账号模块读坏了）按没有，不摆这个模式。"""
    def boom():
        raise RuntimeError("配置读坏了")

    monkeypatch.setattr(books, "can_edit_prices", boom)
    assert work_modes.price_maintain_allowed() is False
    assert work_modes.PRICE_MAINTAIN not in [m.key for m in work_modes._shown_builtins()]   # noqa: SLF001
    assert work_modes.price_maintain_refusal() == "没有「维护价格」权限。"


def test_the_tools_bar_lists_it_under_the_same_rule(monkeypatch) -> None:
    from bll.widgets import chat_text

    assert chat_text.CHAT_TOOLS[-1] == ("price_maintain", "价目表维护", "tag")
    _editor(monkeypatch, True)
    assert ("price_maintain", "价目表维护", "tag") in chat_text.chat_tools()
    _editor(monkeypatch, False)
    assert "price_maintain" not in [k for k, _n, _i in chat_text.chat_tools()]


def test_the_environment_says_which_price_tab_and_row_are_in_view() -> None:
    from bll.agent import env

    text = env.note({"page": "pricing", "page_title": "报价", "pricing_tab": "流动价格",
                     "pricing_item": "「8mm-12mm超白 金晶」（编号 12）"})
    assert "报价页此刻在「价目表」的「流动价格」页签，选中的是「8mm-12mm超白 金晶」（编号 12）。" in text
    assert "「这一行」「这一格」" in text and "「这一条」" in text
    tab_only = env.note({"page": "pricing", "page_title": "报价", "pricing_tab": "本厂参数"})
    assert "报价页此刻在「价目表」的「本厂参数」页签。" in tab_only and "「这一行」" not in tab_only
    plain = env.note({"page": "orders", "page_title": "资源"})
    assert "价目表" not in plain and "「这一行」" not in plain
    snap = env.Snapshot.from_dict({"pricing_tab": "约定价", "pricing_item": "价目表「恒大」（编号 3）"})
    assert snap.pricing_tab == "约定价" and snap.pricing_item == "价目表「恒大」（编号 3）" and not snap.empty()


def test_cost_price_tools_are_hidden_without_price_edit(monkeypatch) -> None:
    from bll.ai import tools
    from bll.ai.chat_service import TurnState, _denial

    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    _editor(monkeypatch, True)
    names = {s["function"]["name"] for s in tools.tool_schemas("normal", ["pricing"])}
    assert set(NEW_TOOLS) <= names
    _editor(monkeypatch, False)
    names = {s["function"]["name"] for s in tools.tool_schemas("normal", ["pricing"])}
    assert {"price_search", "agreed_price_save", "price_books"} <= names, "约定价那几样没有「维护价格」的人照样用"
    assert not ({"brand_table_edit", "cost_cell_add", "cost_params", "cost_params_update", "cost_price_update",
                 "brand_prices", "cost_cells"} & names), "成本价那几个不给模型看"
    said, _advice = _denial(tools.TOOLS["brand_table_edit"], TurnState(session_id=1, messages=[]))
    assert said == "这个账号没有「维护价格」权限，「改流动价格表」做不了，价钱没有动。"
    assert _denial(tools.TOOLS["agreed_price_save"], TurnState(session_id=1, messages=[])) == ("", "")


def test_a_price_maintain_session_starts_with_the_group_open_and_the_strong_model(tmp_path, monkeypatch) -> None:
    from bll import config as cfg_mod
    from bll.ai import chat_service as cs
    from bll.ai.llm_client import ChatResult
    from bll.store import db

    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    _editor(monkeypatch, True)
    shipped = cfg_mod.load_ai_routing_config
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: dict(shipped(), fast_model="快模型"))
    path = str(tmp_path / "chat.db")
    db.connect(path).close()
    svc = cs.ChatService(db_path=path, cfg={"mock": True})
    seen = {}
    routes = []
    real_route = cs.pick_route

    def fake_chat(messages, **kw):
        seen["system"] = messages[0]["content"]
        seen["all"] = [m["content"] for m in messages if m["role"] == "system"]
        seen["tools"] = {t["function"]["name"] for t in kw.get("tools") or []}
        return ChatResult(content="好")

    def spy(text, **kw):
        route = real_route(text, **kw)
        routes.append((kw.get("strong"), route.why))
        return route

    monkeypatch.setattr(cs, "chat", fake_chat)
    monkeypatch.setattr(cs, "pick_route", spy)
    sid = svc.create_session(mode=work_modes.PRICE_MAINTAIN)
    assert svc.session_mode(sid) == work_modes.PRICE_MAINTAIN
    svc.run_turn(sid, "把金晶的价上调 50", lambda *_a: None,
                 env={"page": "pricing", "page_title": "报价", "pricing_tab": "流动价格",
                      "pricing_item": "「8mm-12mm超白 金晶」（编号 12）"})
    assert "【本对话的工作模式：价目表维护】" in seen["system"] and "先找到再动手" in seen["system"]
    assert set(NEW_TOOLS) <= seen["tools"] and "cost_price_update" in seen["tools"], "「报价与价目表」那一组一开始就开着"
    assert routes and routes[0] == ("「价目表维护」模式", "「价目表维护」模式")
    assert any("选中的是「8mm-12mm超白 金晶」（编号 12）" in text for text in seen["all"]), "眼前选中的那一行交给了模型"
    # 没有「维护价格」的人打开这个老对话：照普通对话答，那一组不自己开着
    _editor(monkeypatch, False)
    seen.clear()
    svc.run_turn(sid, "你好", lambda *_a: None)
    assert "本对话的工作模式" not in seen["system"] and "brand_table_edit" not in seen["tools"]
