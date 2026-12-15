# -*- coding: utf-8 -*-
"""明言AI 工作模式（2026-10-16，`bll/ai/work_modes.py`）：后台那一半。

用户原话：「把总结规则做成ai会话的一个既定模式，以后会有更多的工作模式，所以你要把这个模式的开关设置成一个
"模式切换"的按钮，按下以后会有工作模式的列表，以及创建工作模式。」

钉住的口径：
- 随程序发的三个：普通对话 / 总结规则 / 维护模式；总结规则一开始就开着「规则学习」「知识库与规则」「文件转换与表格」三组、全程强模型、
  指令取提示词文件「## 工作模式：rule_learn」那一节（那一节不进常驻段、也不混进工具组的用法）；
- 人建的存在 form_drafts（老版本看不见），公司知识那张表里一行都不多；「我自己」的别人看不见；
- 权限：「我自己」的要登录；「公司共享」的建、改、删要「维护 AI 规则」；
- 对话的模式记在 chat_sessions.mode，认不得的当普通对话；人建的删了照普通对话答；
- 一轮对话里：指令进第一条 system、组开着、分流走强模型。
身份用 monkeypatch 钉住（`bll.auth.caps._identity` + `current_owner_name`），库是临时 SQLite。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import work_modes  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


def _who(*granted, username="sales"):
    return Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "modes.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username if ident else "")
    return use


# ---------------------------------------------------------------- 随程序发的三个

def test_builtins_are_normal_rule_learn_and_maintenance_in_that_order() -> None:
    from bll.ai.tools import MAINTENANCE_GROUPS, TOOL_GROUPS

    keys = [m.key for m in work_modes.builtins()]
    # 2026-11-15 多一个「填设备参数」、2026-11-22 多一个「知识库引导」、2026-11-24 多一个「知识库维护」、
    # 2026-12-06 多一个「价目表维护」，都排在维护模式前面；2026-12-12「订单助手」排在最后、不摆进「模式切换」；
    # 2026-12-15「创建助手」排在它后面，也不摆进列表（由「创建助手…」开）
    assert keys == ["normal", "rule_learn", "plant", "kb_guide", "kb_maintain", "price_maintain", "maintenance",
                    "order_flow", "agent_build"]
    names = [m.name for m in work_modes.builtins()]
    assert names == ["普通对话", "总结规则", "填设备参数", "知识库引导", "知识库维护", "价目表维护", "维护模式", "订单助手",
                     "创建助手"]
    build = work_modes.builtins()[8]
    assert build.groups == ("agents",) and build.strong and not build.in_menu and "agents" in TOOL_GROUPS
    flow = work_modes.builtins()[7]
    assert flow.groups == ("orders",) and not flow.strong and not flow.in_menu and "orders" in TOOL_GROUPS
    assert all(m.in_menu for m in work_modes.builtins()[:7])
    price = work_modes.builtins()[5]
    assert price.groups == ("pricing",) and price.strong and "pricing" in TOOL_GROUPS
    keep = work_modes.builtins()[4]
    assert keep.groups == ("knowledge", "kb_guide", "memory") and keep.strong
    guide = work_modes.builtins()[3]
    assert guide.groups == ("kb_guide",) and guide.strong and "kb_guide" in TOOL_GROUPS
    plant = work_modes.builtins()[2]
    assert plant.groups == ("plant",) and plant.strong and "plant" in TOOL_GROUPS
    rule = work_modes.builtins()[1]
    assert rule.groups == ("rule_learn", "knowledge", "files") and rule.strong
    assert set(rule.groups) <= set(TOOL_GROUPS)
    assert work_modes.builtins()[6].groups == tuple(MAINTENANCE_GROUPS)
    assert all(m.builtin for m in work_modes.builtins())


def test_unknown_keys_fall_back_to_normal() -> None:
    assert work_modes.normalize_key("rule_learn") == "rule_learn"
    assert work_modes.normalize_key("custom:12") == "custom:12"
    for bad in ("", None, "custom:", "custom:x", "admin", "maintenance "):
        assert work_modes.normalize_key(bad) == ("maintenance" if bad == "maintenance " else "normal")


def test_rule_learn_instructions_come_from_their_own_prompt_section() -> None:
    from bll.ai import chat_service as cs

    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    head, guides, modes = cs.split_prompt(text)
    assert "rule_learn" in modes and "contract_diff" in modes["rule_learn"]
    assert "## 工作模式：" not in head and "本对话是「总结规则」" not in head, "模式的指令不许进常驻段"
    assert all("## 工作模式：" not in g and "本对话是「总结规则」" not in g for g in guides.values()), \
        "模式那一节不许混进工具组的用法（它排在提示词最后，紧挨着「规则学习」那一组）"
    assert "rule_trial" in guides["rule_learn"], "「规则学习」那一组的用法还是完整的"
    block = work_modes.prompt_block(work_modes.builtins()[1], modes)
    assert block.startswith("【本对话的工作模式：总结规则】") and modes["rule_learn"] in block
    # 数据盘上老的覆盖文件没有那一节：退回代码里那一句
    assert work_modes.RULE_LEARN_FALLBACK in work_modes.prompt_block(work_modes.builtins()[1], {})
    assert work_modes.prompt_block(work_modes.builtins()[0], modes) == ""
    assert work_modes.prompt_block(work_modes.builtins()[6], modes) == ""
    # 「填设备参数」的指令来自它自己那一节，读不到退回代码里那一句
    assert "plant" in modes and "plant_answer" in modes["plant"] and "plant_backtest" in guides["plant"]
    plant_block = work_modes.prompt_block(work_modes.builtins()[2], modes)
    assert plant_block.startswith("【本对话的工作模式：填设备参数】") and modes["plant"] in plant_block
    assert work_modes.PLANT_FALLBACK in work_modes.prompt_block(work_modes.builtins()[2], {})


# ---------------------------------------------------------------- 人建的：存、读、权限

def test_a_personal_mode_needs_a_login_and_only_its_owner_sees_it(conn, as_user) -> None:
    as_user(_who(username=""))
    ok, said, _m = work_modes.save(conn, name="出报价", instructions="先查价目表")
    assert not ok and said == "没登录，存不了只给自己用的助手。"
    as_user(_who(username="zhang"))
    ok, said, mode = work_modes.save(conn, name="出报价", instructions="先查价目表", groups=["pricing"])
    assert ok and said == "已存下助手「出报价」。" and mode.key.startswith("custom:")
    mine, why = work_modes.load_custom(conn)
    assert not why and [m.name for m in mine] == ["出报价"] and mine[0].owner == "zhang"
    as_user(_who(username="li"))
    assert work_modes.load_custom(conn)[0] == [], "别人只给自己用的模式，换个人看不见"
    assert work_modes.resolve(conn, mode.key).key == "normal", "看不见的模式照普通对话答"
    assert "别人只给自己用" in work_modes.delete(conn, mode.key)


def test_a_shared_mode_needs_the_rules_edit_cap(conn, as_user) -> None:
    as_user(_who(username="sales"))
    ok, said, _m = work_modes.save(conn, name="对账", instructions="逐笔对", shared=True)
    assert not ok and said == "没有「维护 AI 规则」权限，公司共享的助手没存。"
    as_user(_who(caps.RULES_EDIT, username="boss"))
    ok, said, mode = work_modes.save(conn, name="对账", instructions="逐笔对", shared=True, strong=True)
    assert ok and mode.owner == ""
    as_user(_who(username="sales"))
    seen, _why = work_modes.load_custom(conn)
    assert [m.name for m in seen] == ["对账"] and seen[0].strong, "公司共享的人人看得见"
    assert not work_modes.can_change(seen[0])
    said = work_modes.delete(conn, mode.key)
    assert "没有「维护 AI 规则」权限" in said and work_modes.load_custom(conn)[0], "没权限删不掉"
    ok, said, _m = work_modes.save(conn, name="对账二", instructions="改", db_id=mode.db_id)
    assert not ok and "没有「维护 AI 规则」权限" in said


def test_validation_says_why_and_stores_nothing(conn, as_user) -> None:
    as_user(_who(username="zhang"))
    cases = (
        (dict(name="  ", instructions="x"), "名称是空的，没存。"),
        (dict(name="一" * 13, instructions="x"), "名称最多 12 个字，没存。"),
        (dict(name="空的"), "指令和打开的工具都是空的，没存。"),
        (dict(name="长的", instructions="字" * 2001), "指令最多 2000 个字，没存。"),
        (dict(name="总结规则", instructions="x"), "已经有叫「总结规则」的助手了，没存。"),
        (dict(name="创建助手", instructions="x"), "已经有叫「创建助手」的助手了，没存。"),
        (dict(name="短的", instructions="x", when="字" * 61), "「什么时候用」最多 60 个字，没存。"),
        (dict(name="怪组", groups=["nope"]), "没有这几组工具：nope，没存。"),
    )
    for kw, said in cases:
        ok, got, _m = work_modes.save(conn, **kw)
        assert not ok and got == said, (kw, got)
    assert work_modes.load_custom(conn)[0] == []
    assert work_modes.save(conn, name="只开组", groups=["pricing", "check"])[0], "只开几组、不写指令也行"
    ok, said, _m = work_modes.save(conn, name="只 开 组", instructions="x")
    assert not ok and "已经有叫" in said, "名字比的时候不看空白"


def test_limits_come_from_ai_routing_yaml(conn, as_user, monkeypatch) -> None:
    as_user(_who(username="zhang"))
    monkeypatch.setattr("bll.config.load_ai_routing_config",
                        lambda: {"work_modes": {"name_max": 3, "instructions_max": "坏的"}})
    conf = work_modes.settings()
    assert conf == {"name_max": 3, "instructions_max": work_modes.DEFAULTS["instructions_max"],
                    "when_max": work_modes.DEFAULTS["when_max"]}
    assert work_modes.save(conn, name="四个字的", instructions="x")[1] == "名称最多 3 个字，没存。"
    # 模板与代码层缺省同值（升级上来的机器那份 yaml 没有这一段）
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8"))
    assert tpl["work_modes"] == work_modes.DEFAULTS


def test_custom_modes_live_in_form_drafts_and_never_in_company_knowledge(conn, as_user) -> None:
    """老版本只按自己认得的 form_key 读 form_drafts，看不见这几行；公司知识那张表一行都不多（老版本的
    「公司知识」页签与参考资料检索会把认不得的类型当知识页）。"""
    as_user(_who(caps.RULES_EDIT, username="boss"))
    work_modes.save(conn, name="出报价", instructions="先查价目表", shared=True)
    rows = conn.execute("SELECT form_key, order_id, title, values_json FROM form_drafts").fetchall()
    assert len(rows) == 1 and rows[0]["form_key"].startswith(work_modes.FORM_PREFIX)
    assert "_" not in work_modes.FORM_PREFIX, "MySQL 的 LIKE 把 _ 当通配"
    assert rows[0]["order_id"] is None and rows[0]["title"] == "出报价"
    data = json.loads(rows[0]["values_json"])
    assert data["owner"] == "" and data["instructions"] == "先查价目表"
    try:
        n = conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0]
    except Exception:  # noqa: BLE001 - 这个库里没那张表也算「一行都不多」
        n = 0
    assert n == 0


def test_edit_keeps_the_owner_and_delete_reverts_its_chats_to_normal(conn, as_user) -> None:
    as_user(_who(username="zhang"))
    _ok, _said, mode = work_modes.save(conn, name="出报价", instructions="先查价目表")
    ok, said, edited = work_modes.save(conn, name="报价", instructions="照价目表算", groups=["pricing"],
                                       shared=True, db_id=mode.db_id)
    assert ok and said == "已改好助手「报价」。"
    assert edited.owner == "zhang" and edited.key == mode.key, "改的时候归属不变、键不变"
    got = work_modes.resolve(conn, mode.key)
    assert got.name == "报价" and got.groups == ("pricing",)
    assert work_modes.delete(conn, mode.db_id) == "已删除助手「报价」。"
    assert work_modes.resolve(conn, mode.key).key == "normal"
    assert work_modes.delete(conn, mode.key) == "没有这个助手了。"
    assert work_modes.delete(conn, "rule_learn") == "随程序发的助手删不了。"


# ---------------------------------------------------------------- 对话里：模式记在哪、怎么起作用

def _service(tmp_path):
    from bll.ai.chat_service import ChatService
    from bll.store import db

    path = str(tmp_path / "chat.db")
    db.connect(path).close()
    return ChatService(db_path=path, cfg={"mock": True})


def test_sessions_remember_their_mode_and_unknown_ones_become_normal(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    sid = svc.create_session(mode="rule_learn")
    assert svc.session_mode(sid) == "rule_learn"
    assert svc.session_mode(svc.create_session(mode="admin")) == "normal"
    before = svc.sessions_with_history(sid)["sessions"]
    assert svc.set_session_mode(sid, "custom:7") == "custom:7"
    assert svc.session_mode(sid) == "custom:7"
    assert [s["id"] for s in svc.sessions_with_history(sid)["sessions"]] == [s["id"] for s in before], \
        "换模式不算这个对话有了新内容，列表不重排"
    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: False)
    with pytest.raises(ValueError, match="维护口令"):
        svc.set_session_mode(sid, "maintenance")
    assert svc.session_mode(sid) == "custom:7"


def test_the_session_list_read_carries_the_modes_in_the_same_connection(tmp_path, monkeypatch) -> None:
    from bll.store import db as db_mod

    svc = _service(tmp_path)
    svc.create_session()
    calls = []
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda *a, **k: calls.append(1) or real(*a, **k))
    entry = svc.sessions_with_history()
    assert len(calls) == 1
    # 单机模式有「维护价格」，「价目表维护」摆着（没有的人不摆，见 tests/test_price_maintain.py）
    assert [m.key for m in entry["modes"]][:7] == ["normal", "rule_learn", "plant", "kb_guide", "kb_maintain",
                                                   "price_maintain", "maintenance"]
    assert entry["modes_why"] == ""


def test_rule_learn_mode_opens_its_groups_routes_heavy_and_adds_its_block(tmp_path, monkeypatch) -> None:
    from bll import config as cfg_mod
    from bll.ai import chat_service as cs
    from bll.ai.llm_client import ChatResult

    # 2026-11-17 起随包口径把分流关了（fast_model 留空）；要看「这个模式强制走强模型」得有个快模型可让
    shipped = cfg_mod.load_ai_routing_config
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: dict(shipped(), fast_model="快模型"))
    svc = _service(tmp_path)
    seen = {}

    def fake_chat(messages, **kw):
        seen["system"] = messages[0]["content"]
        seen["tools"] = {t["function"]["name"] for t in kw.get("tools") or []}
        return ChatResult(content="好")

    routes = []
    real_route = cs.pick_route

    def spy(text, **kw):
        route = real_route(text, **kw)
        routes.append((kw.get("strong"), route.profile, route.why))
        return route

    monkeypatch.setattr(cs, "chat", fake_chat)
    monkeypatch.setattr(cs, "pick_route", spy)
    sid = svc.create_session(mode="rule_learn")
    svc.run_turn(sid, "你好", lambda *_a: None)
    assert "【本对话的工作模式：总结规则】" in seen["system"]
    assert {"contract_diff", "rule_trial", "skill_check", "skill_propose", "convert_file", "excel_read"} <= seen["tools"], \
        "「规则学习」「知识库与规则」「文件转换与表格」三组一开始就开着（原件多半是扫描件，要先 convert_file 抄成文字）"
    assert routes and routes[0][0] == "「总结规则」模式" and routes[0][2] == "「总结规则」模式"

    # 普通对话：这几样都没有
    seen.clear()
    routes.clear()
    svc.run_turn(svc.create_session(), "你好", lambda *_a: None)
    assert "本对话的工作模式" not in seen["system"]
    assert "contract_diff" not in seen["tools"]
    assert routes[0][0] == ""


def test_a_custom_mode_reaches_the_prompt_and_its_groups(tmp_path, monkeypatch, as_user) -> None:
    from bll.ai import chat_service as cs
    from bll.ai.llm_client import ChatResult
    from bll.store import db

    as_user(_who(username="zhang"))
    svc = _service(tmp_path)
    c = db.connect(svc._db_path)                                   # noqa: SLF001
    try:
        _ok, _said, mode = work_modes.save(c, name="出报价", instructions="报价先查价目表，再按面积算",
                                           groups=["pricing"])
    finally:
        c.close()
    seen = {}

    def fake_chat(messages, **kw):
        seen["system"] = messages[0]["content"]
        seen["tools"] = {t["function"]["name"] for t in kw.get("tools") or []}
        return ChatResult(content="好")

    monkeypatch.setattr(cs, "chat", fake_chat)
    sid = svc.create_session(mode=mode.key)
    svc.run_turn(sid, "这一单多少钱", lambda *_a: None)
    # 2026-12-15 人建的叫「助手」：头一行程序写（名字、键、铁律照旧），下一行起是人写的做法
    assert f"【本对话的助手：出报价（{mode.key}）】" in seen["system"]
    assert "\n报价先查价目表，再按面积算" in seen["system"]
    assert "quote_preview" in seen["tools"]

    # 删了这个模式：那个对话照普通对话答
    c = db.connect(svc._db_path)                                   # noqa: SLF001
    try:
        work_modes.delete(c, mode.key)
    finally:
        c.close()
    svc.run_turn(sid, "这一单多少钱", lambda *_a: None)
    assert "本对话的助手" not in seen["system"]


def test_the_router_takes_the_strong_reason() -> None:
    from bll.ai.router import FAST, HEAVY, pick_route

    cfg = {"enabled": True, "fast_model": "flash", "heavy_model": "max", "heavy_min_chars": 120,
           "heavy_keywords": ["核对"]}
    assert pick_route("你好", rounds=1, cfg=cfg).profile == FAST
    route = pick_route("你好", rounds=1, cfg=cfg, strong="「出报价」模式")
    assert route.profile == HEAVY and route.why == "「出报价」模式"
    assert work_modes.strong_reason(work_modes.builtins()[6]) == "", "维护模式照 heavy_in_maintenance 走"
    assert work_modes.strong_reason(work_modes.builtins()[5]) == "「价目表维护」模式"
    assert work_modes.strong_reason(work_modes.builtins()[2]) == "「填设备参数」模式"
