"""明言AI 的联动调价与订单包工具（2026-12-10 中融驻场时那一笔；2026-12-12 细化：数据挪进各厂自己的公司库）。

用户 2026-12-12 拍板：中建五局那份合同的调价台账挪进中融自己的公司库（零 DDL，`form_drafts` 里 `order_id` 空着的一行），
以后的版本在明言AI 里加、过确认卡片；订单包规则同样进库。锁的事：

- **只给库里有那一类数据的厂摆**（`ToolSpec.needs_data` + `bll/ai/company_data.py`）：一次没查过不摆、查过没有不摆、有才摆；
  记 `TTL_S` 秒、过期才查；查不成照上一次记下的算，原因说「没查成」不说成「没有」；按库分开记；对话服务一轮开头查一次，
  硬调被 `_denial` 拦下；
- **联动调价**：查价照库里的台账（好几份时要说是哪一份）；出草案只交进对话、**不登记进库**（草案上有原合同单价与双方代表的
  电话，登记成没挂单的文件全公司都读得到，2026-12-12 复核），结果句不写本机路径、不留「价格数字需人工…核对确认后生效」
  那句（2026-10-15）；加一版过三道闸（岗位、看价、维护价格），弹卡之前就把这一版整个校一遍（核对价对不上、生效日期太早、
  按公式调却没给 B 都不弹卡），确认卡那一句说清哪份台账、第几版、哪天起生效、按公式调几个规格，公式参数改了的逐格摆
  「原来的 改成 这一版的」；
- **订单包**：分类照库里的规则（没配就说没配）；补单反查与结算清单收订单号 / 订单 id，看不见的那一单当找不到；
- **措辞**：工具描述、两个组的说明、提示词那两段与结果句不写哪一家、哪份合同、条款号、价格网站的哪一种价、项目编号。

全部零联网；库是 tmp_path 里的 SQLite；台账用 `tests/fixtures/price_adjust_ledger.yaml`（数同种子，人名电话是占位）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.ai import biz_tools, company_data  # noqa: E402
from bll.ai.chat_service import TurnState, _denial  # noqa: E402
from bll.ai.tool_brief import Brief  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from bll.ai.tools import TOOL_GROUPS, TOOLS, ToolContext, tool_schemas  # noqa: E402
from bll.pricing import books, price_adjust  # noqa: E402
from bll.parsers import wl_settle  # noqa: E402
from bll.store import db  # noqa: E402
from tests.inbox_builders import add_file, add_order  # noqa: E402
from tests.test_no_hints_ui import _is_name, _reminder_marker, _tail_marker  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"
LEDGER_TOOLS = ("price_lookup", "wl_price_draft", "price_adjust_add_version")
PACKAGE_TOOLS = ("wl_classify_package", "wl_supplement_lookup", "wl_settlement_check")
#: 通用的一份订单包规则（不是哪一个项目的编号）
RULES = {"prefixes": ["AB", "CD"], "supplement_nos": ["205", "305"], "break_marks": ["破损"],
         "sample_nos": ["009"], "sample_marks": ["送检"],
         "settlement_items": [{"name": "材料合同", "keys": ["合同"], "need": "复印件"},
                              {"name": "送货单", "keys": ["送货单"], "need": "原件"}],
         "basis": "合同里结算那一条"}
SNAP = json.dumps({"kind": "glass_takeoff", "fields": {}, "lines": [
    {"seq": 1, "glass_no": "BL01", "product_config": "6Low-E+16A+6mm钢化中空玻璃", "qty_total": 80},
    {"seq": 2, "glass_no": "BL02", "product_config": "6Low-E+16A+6mm钢化中空玻璃", "qty_total": 2},
]}, ensure_ascii=False)
#: 随包发出去的字里不许有的：一家厂、一份合同、一个项目、一个价格网站的东西
ONE_PARTY = ("五局", "中建", "正奇", "中融", "卓创", "江门", "信义", "5.5 条", "6.2 条", "ZQWL", "BLT", "221", "551")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "wl.db"))
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    """每条用例一份空的「库里有哪几类数据」（按库记的那一份是进程里的）。"""
    monkeypatch.setattr(company_data, "_CACHE", {})


@pytest.fixture
def editor(monkeypatch):
    """能看价、有「维护价格」。"""
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr(books, "can_edit_prices", lambda: True)


@pytest.fixture
def viewer(monkeypatch):
    """能看价、没有「维护价格」。"""
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)


@pytest.fixture
def blind(monkeypatch):
    """看不了价。"""
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)


def _ledger_cfg() -> dict:
    return yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))


def _seed(conn, *, ledger=True, rules=True) -> None:
    if ledger:
        price_adjust.save_ledger(conn, "wl", _ledger_cfg())
    if rules:
        wl_settle.save_rules(conn, RULES)


def _names(groups=("pricing", "orders")) -> set:
    return {s["function"]["name"] for s in tool_schemas("normal", list(groups))}


def _version8(**over) -> dict:
    """第 8 版的工具参数：原片价 B 74 元/重箱、按公式调，核对价照公式算好的那一行（同 test_price_adjust 的第 8 版）。"""
    v = {"confirm_date": "2026-05-06", "effective_date": "2026-05-01", "b_per_crate": 74, "by_formula": True,
         "examples": [{"spec": "10L+14A+8弯弧卡槽", "price": 321.65}]}
    v.update(over)
    return v


# ================================================================ 登记

def test_six_tools_are_registered_with_the_data_they_need():
    for name in LEDGER_TOOLS:
        assert TOOLS[name].needs_data == "price_adjust" and name in TOOL_GROUPS["pricing"][2], name
    for name in PACKAGE_TOOLS:
        assert TOOLS[name].needs_data == "order_package" and name in TOOL_GROUPS["orders"][2], name
        assert TOOLS[name].readonly is True
    assert TOOLS["price_lookup"].readonly is True
    draft = TOOLS["wl_price_draft"]
    assert draft.readonly is False and draft.asks is False, "只产一份文件，直接做（2026-11-05「只新增的直接做」）"
    assert draft.needs_ctx and draft.brief is not None, "产物交进对话、工具条上摆那一句"
    add = TOOLS["price_adjust_add_version"]
    assert add.readonly is False and add.asks is True, "改已有的台账，弹确认卡"
    assert add.requires_cap == "price.edit" and add.brief is not None and add.precheck is not None
    assert [tool_name_zh(n) for n in LEDGER_TOOLS + PACKAGE_TOOLS] == [
        "查联动调价单价", "出调价书草案", "加一版联动调价", "给提料单分类", "补单反查原单", "查结算缺什么"]
    # 每个要数据的工具，要的那一类都认得
    assert {spec.needs_data for spec in TOOLS.values() if spec.needs_data} <= set(company_data.KEYS)
    heavy = (ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8").split("heavy_tools:")[1]
    assert "  - price_adjust_add_version" in heavy.split("# 五、")[0]


# ================================================================ 只给库里有那一类数据的厂摆

def test_the_tools_are_hidden_until_the_database_has_the_data(conn, editor, monkeypatch):
    assert not set(LEDGER_TOOLS + PACKAGE_TOOLS) & _names(), "一次都没查过：不摆"
    assert company_data.why_not("price_adjust") == "没查成公司库里有没有联动调价台账", "没查过不说成没有"
    company_data.refresh(conn)
    assert not set(LEDGER_TOOLS + PACKAGE_TOOLS) & _names()
    assert company_data.why_not("price_adjust") == "公司库里没有联动调价台账"
    assert company_data.why_not("order_package") == "公司库里没有订单包规则"
    said, advice = _denial(TOOLS["price_lookup"], TurnState(session_id=1, messages=[]))
    assert said == "公司库里没有联动调价台账，「查联动调价单价」用不了。" and "price_lookup" in advice
    assert "price_lookup" not in said, "英文工具名只给模型"
    _seed(conn)
    company_data.refresh(conn)
    assert not set(LEDGER_TOOLS) & _names(), "记下的还没过期：不重查"
    monkeypatch.setattr(company_data, "TTL_S", 0)
    # 「desktop」「erp」不是公司库里的数据（看的是电脑版、本厂资料里的 ERP 地址，2026-12-14），这里只比库里那几类
    assert company_data.refresh(conn) - {"desktop", "erp"} == {"price_adjust", "order_package"}
    assert set(LEDGER_TOOLS + PACKAGE_TOOLS) <= _names()
    assert _denial(TOOLS["price_lookup"], TurnState(session_id=1, messages=[])) == ("", "")
    # 维护价格那一道照旧：没有的人看不见「加一版」，别的照常
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    assert "price_adjust_add_version" not in _names() and "price_lookup" in _names()


def test_only_one_kind_of_data_offers_only_its_tools(conn, editor):
    _seed(conn, ledger=False)
    company_data.refresh(conn)
    names = _names()
    assert set(PACKAGE_TOOLS) <= names and not set(LEDGER_TOOLS) & names


def test_refresh_queries_once_per_ttl_and_never_from_tool_schemas(conn, monkeypatch):
    calls = {"price_adjust": 0, "order_package": 0}

    def counting(name, answer):
        def check(c):
            calls[name] += 1
            return answer
        return check

    monkeypatch.setattr(company_data, "KEYS", {"price_adjust": (counting("price_adjust", True), "联动调价台账"),
                                               "order_package": (counting("order_package", False), "订单包规则")})
    company_data.refresh(conn)
    company_data.refresh(conn)
    for _ in range(3):
        tool_schemas("normal", ["pricing", "orders"])
    assert calls == {"price_adjust": 1, "order_package": 1}, "没过期不重查；摆工具表一条语句都不发"
    monkeypatch.setattr(company_data, "TTL_S", 0)
    company_data.refresh(conn)
    assert calls == {"price_adjust": 2, "order_package": 2}


def test_a_failed_check_keeps_what_was_known_and_retries_next_turn(conn, monkeypatch):
    state = {"ledger": True, "fail": False}

    def ledger_check(c):
        if state["fail"]:
            raise OSError("连不上")
        return state["ledger"]

    def rules_check(c):
        raise OSError("连不上")

    monkeypatch.setattr(company_data, "KEYS", {"price_adjust": (ledger_check, "联动调价台账"),
                                               "order_package": (rules_check, "订单包规则")})
    company_data.refresh(conn)
    assert company_data.offered("price_adjust") and not company_data.offered("order_package")
    assert company_data.why_not("order_package") == "没查成公司库里有没有订单包规则", "没查成不说成没有"
    state["fail"] = True
    company_data.refresh(conn)                       # 上一次有一类没查成：不等过期，这一轮再查
    assert company_data.offered("price_adjust"), "这一次没查成：照上一次记下的算"


def test_each_database_keeps_its_own_answer(conn, monkeypatch):
    which = {"db": "甲"}
    monkeypatch.setattr(company_data, "_db", lambda: which["db"])
    _seed(conn, rules=False)
    company_data.refresh(conn)
    assert company_data.offered("price_adjust")
    which["db"] = "乙"
    assert not company_data.offered("price_adjust"), "换了库：那边一次都没查过"
    which["db"] = "甲"
    assert company_data.offered("price_adjust")


class _Model:
    """假模型：第一次打开「报价与价目表」那一组，第二次答完；记下每次交给它的工具名。"""

    def __init__(self):
        self.tools: list = []
        self.n = 0

    def __call__(self, messages, **kwargs):
        from bll.ai.llm_client import ChatResult, ToolCall

        self.tools.append([t["function"]["name"] for t in kwargs.get("tools") or []])
        self.n += 1
        if self.n % 2 == 1:
            return ChatResult(tool_calls=[ToolCall(f"c{self.n}", "open_tools", json.dumps({"groups": ["pricing"]}))])
        return ChatResult(content="好的")


def test_a_turn_looks_at_the_database_and_the_tool_table_follows(tmp_path, editor, monkeypatch):
    import bll.ai.chat_service as cs

    path = str(tmp_path / "turn.db")
    db.connect(path).close()
    svc = cs.ChatService(db_path=path)
    model = _Model()
    monkeypatch.setattr(cs, "chat", model)
    sid = svc.create_session()
    assert svc.run_turn(sid, "这一单按哪版价算", lambda *_a: None) is None
    assert "quote_preview" in model.tools[1], "那一组打开了"
    assert "price_lookup" not in model.tools[1], "库里没有台账：打开那一组也看不见"
    conn = db.connect(path)
    try:
        _seed(conn, rules=False)
    finally:
        conn.close()
    monkeypatch.setattr(company_data, "TTL_S", 0)
    assert svc.run_turn(sid, "这一单按哪版价算", lambda *_a: None) is None
    assert "price_lookup" in model.tools[-1], "下一轮开头看过库里有台账了"


# ================================================================ 查联动调价单价

def test_price_lookup_reads_the_ledger_in_the_database(conn, editor):
    assert biz_tools.price_lookup(conn, {"order_date": "2025-11-18", "spec": "10L+14A+8弯弧卡槽"}) \
        == price_adjust.NO_LEDGER_SAID
    _seed(conn, rules=False)
    out = json.loads(biz_tools.price_lookup(conn, {"order_date": "2025-11-18", "spec": "10L+14A+8弯弧卡槽"}))
    assert out["适用单价（元/㎡）"] == "316.35" and out["版次"] == "第4版" and out["台账"]
    assert biz_tools.price_lookup(conn, {"spec": "x"}).startswith("参数缺失：order_date")
    # 第二份台账：没说是哪一份就照实说有几份，说了就照那一份
    price_adjust.save_ledger(conn, "other", _ledger_cfg(), title="另一份合同")
    said = biz_tools.price_lookup(conn, {"order_date": "2025-11-18", "spec": "10L+14A+8弯弧卡槽"})
    assert said.startswith("公司库里有 2 份调价台账")
    out = json.loads(biz_tools.price_lookup(conn, {"order_date": "2025-11-18", "spec": "10L+14A+8弯弧卡槽",
                                                   "ledger": "WL"}))
    assert out["适用单价（元/㎡）"] == "316.35"


def test_price_lookup_stops_at_the_price_gate(conn, blind):
    _seed(conn, rules=False)
    said = biz_tools.price_lookup(conn, {"order_date": "2025-11-18", "spec": "10L+14A+8弯弧卡槽"})
    assert "316" not in said and "价格" in said


# ================================================================ 出价格确认书草案

def _ctx():
    return ToolContext(session_id=1, mode="normal", source_ref="session:1/turn:1")


def test_the_draft_is_handed_to_the_conversation_but_not_registered(conn, editor):
    """2026-12-12 复核：草案上是原合同每一个单价、新价与双方代表的电话。原先登记成一行没挂单的转格式产物——没挂单的文件
    全公司都列得出、读得到（资源页「所有文件」、明言AI 找文件读文件、网页版按编号下载都不看价），看价那道闸就白设了。
    现在只交进对话（file_id 空着：电脑版照本机路径开，网页版发只给这个人的下载令牌），库里一行不写。"""
    _seed(conn, rules=False)
    before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    ctx = _ctx()
    said = biz_tools.wl_price_draft(conn, {"order_date": "2025-11-18", "b_per_crate": 69}, ctx)
    assert said.startswith("原片价 B 69 元/重箱（1380 元/吨），涨跌 -13.75%，超过阈值，按公式调价；11 个原合同规格")
    assert said.endswith("已经放进对话里了。")
    assert not re.search(r"[A-Za-z]:[\\/]|exports|\.xlsx", said), "结果句不写本机路径"
    assert not _reminder_marker(said) and not _tail_marker(said) and "核对" not in said, "不留提醒（2026-10-15）"
    assert "文件 #" not in said, "没登记，没有编号可说"
    [item] = ctx.outputs
    assert item["file_id"] is None and Path(item["path"]).is_file() and item["name"].endswith(".xlsx")
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == before, "库里一行不写"
    from openpyxl import load_workbook

    ws = load_workbook(item["path"]).active
    assert [ws[f"{c}7"].value for c in "DEFGH"] == [328, -220, 18, -11.6471, 316.35]


def test_the_draft_says_when_the_threshold_is_not_reached(conn, editor):
    _seed(conn, rules=False)
    said = biz_tools.wl_price_draft(conn, {"order_date": "2026-03-11", "b_per_crate": 76})
    assert "没超过阈值，单价调回原合同价" in said and said.endswith("已经出好了。"), "没有对话那一头：不说放进了对话"


def test_the_draft_refuses_what_it_cannot_do(conn, blind):
    assert biz_tools.wl_price_draft(conn, {"order_date": "2025-11-18", "b_per_crate": 69}).endswith("没有出草案。")


def test_the_draft_needs_a_price_and_a_ledger(conn, editor):
    assert biz_tools.wl_price_draft(conn, {"order_date": "2025-11-18", "b_per_crate": 69}) == price_adjust.NO_LEDGER_SAID
    _seed(conn, rules=False)
    for b in (0, -3, "不是数", None):
        assert "要是大于 0 的数" in biz_tools.wl_price_draft(conn, {"order_date": "2025-11-18", "b_per_crate": b})
    assert biz_tools.wl_price_draft(conn, {"b_per_crate": 69}).startswith("参数缺失：order_date")
    brief = biz_tools.brief_wl_price_draft(conn, {"order_date": "2025-11-18", "b_per_crate": 69})
    assert brief.said == "照联动调价台账「某某项目 玻璃采购合同（联动调价）」按原片价 B 69 元/重箱出价格确认书草案（下单日期 2025-11-18）。"


# ================================================================ 加一版联动调价

def test_adding_a_version_goes_through_the_ledger(conn, editor):
    _seed(conn, rules=False)
    tool = TOOLS["price_adjust_add_version"]
    args = _version8()
    assert tool.precheck(conn, args) == ""
    brief = tool.brief(conn, args, None)
    assert brief.said == ("给联动调价台账「某某项目 玻璃采购合同（联动调价）」加第 8 版，2026-05-01 起生效："
                          "原片价 B 74 元/重箱（1480 元/吨），按公式调 11 个原合同规格；带 1 个核对价。")
    assert brief.lines == ("「10L+14A+8弯弧卡槽」核对价 321.65 元/㎡",)
    _plain(brief, "price_adjust_add_version")
    said = tool.handler(conn, args)
    assert said.startswith("已给调价台账") and "第8版" in said, said
    ledger, _why = price_adjust.load_ledger(conn, "wl")
    assert [v.no for v in ledger.versions][-1] == 8
    out = json.loads(biz_tools.price_lookup(conn, {"order_date": "2026-05-02", "spec": "10L+14A+8弯弧卡槽"}))
    assert out["适用单价（元/㎡）"] == "321.65" and out["版次"] == "第8版"


def test_a_version_that_does_not_add_up_is_not_added(conn, editor):
    _seed(conn, rules=False)
    tool = TOOLS["price_adjust_add_version"]
    wrong = tool.handler(conn, _version8(examples=[{"spec": "10L+14A+8弯弧卡槽", "price": 300}]))
    assert "核对价对不上" in wrong and wrong.endswith("没有加。")
    early = tool.handler(conn, _version8(effective_date="2026-01-01"))
    assert "早" in early and early.endswith("没有加。")
    twice = tool.handler(conn, _version8(by_formula=False, items=[{"spec": "甲", "price": 9}, {"spec": "甲", "price": 8}]))
    assert twice == "单独定价里规格「甲」写了两遍，没有加。"
    assert tool.precheck(conn, {"items": "一条"}) == "单独定价（items）要是一串，每条一个规格，没有加。"
    ledger, _why = price_adjust.load_ledger(conn, "wl")
    assert len(ledger.versions) == 7, "说不通的一版一个字没写"


def test_single_priced_specs_can_be_a_version(conn, editor):
    _seed(conn, rules=False)
    args = {"confirm_date": "2026-05-06", "effective_date": "2026-05-01",
            "items": [{"spec": "新规格", "price": 188, "thickness_mm": 12, "note": "单独定价"}]}
    brief = TOOLS["price_adjust_add_version"].brief(conn, args, None)
    assert brief.said == "给联动调价台账「某某项目 玻璃采购合同（联动调价）」加第 8 版，2026-05-01 起生效：单独定价 1 个规格。"
    assert brief.lines == ("「新规格」单独定价 188 元/㎡",)
    TOOLS["price_adjust_add_version"].handler(conn, args)
    out = json.loads(biz_tools.price_lookup(conn, {"order_date": "2026-05-02", "spec": "新规格"}))
    assert out["适用单价（元/㎡）"] == "188"


def test_adding_a_version_stops_at_the_three_gates(conn, viewer):
    _seed(conn, rules=False)
    tool = TOOLS["price_adjust_add_version"]
    assert tool.handler(conn, _version8()) == books.NO_PRICE_EDIT
    assert tool.precheck(conn, _version8()) == books.NO_PRICE_EDIT, "弹卡之前就回同一句"
    assert tool.brief(conn, _version8(), None).said == "给联动调价台账加一版。", "过不了闸不带数"
    ledger, _why = price_adjust.load_ledger(conn, "wl")
    assert len(ledger.versions) == 7


def test_no_ledger_means_no_card(conn, editor):
    said = "公司库里还没有调价台账，没有加。"
    assert TOOLS["price_adjust_add_version"].precheck(conn, _version8()) == said, "弹卡之前与 handler 同一句"
    assert TOOLS["price_adjust_add_version"].handler(conn, _version8()) == said


@pytest.mark.parametrize("over, why", [
    ({"examples": [{"spec": "10L+14A+8弯弧卡槽", "price": 300}]}, "核对价对不上"),
    ({"examples": [{"spec": "没这个规格", "price": 300}]}, "不在原合同单价表里"),
    ({"effective_date": "2026-03-01"}, "比台账里最新的一版"),
    ({"b_per_crate": None}, "没有原片价 B"),
    ({"no": 7}, "重复"),
    ({"by_formula": False, "examples": []}, "既没有联动公式"),
])
def test_a_version_that_cannot_be_added_never_reaches_the_card(conn, editor, over, why):
    """2026-12-12 复核：弹卡之前只拦闸门、拼不成一版的参数、取不到的台账，核对价对不上、生效日期比最新一版早、按公式调却没给 B
    这几种照样弹卡，人点了确认才回「没有加」——确认卡描述了一件根本不会发生的事。现在弹卡之前就照 `plan_version` 整个校一遍，
    原因与 handler 那一句一样，库里一个字不写。"""
    _seed(conn, rules=False)
    tool = TOOLS["price_adjust_add_version"]
    args = _version8(**over)
    held = tool.precheck(conn, args)
    assert why in held and held.endswith("没有加。"), held
    assert tool.handler(conn, args) == held, "弹卡之前与执行时说同一句"
    ledger, _why = price_adjust.load_ledger(conn, "wl")
    assert len(ledger.versions) == 7


def test_a_turn_never_shows_a_card_for_a_version_that_cannot_be_added(tmp_path, editor, monkeypatch):
    """对话那一轮：说不通的一版被 `_held` 拦在弹卡之前（没有 confirm_required），工具条上是那一句原因。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall

    path = str(tmp_path / "turn.db")
    conn = db.connect(path)
    try:
        _seed(conn, rules=False)
    finally:
        conn.close()
    company_data.refresh(db.connect(path))
    args = _version8(effective_date="2026-03-01")
    replies = [ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["pricing"]}))]),
               ChatResult(tool_calls=[ToolCall("c2", "price_adjust_add_version", json.dumps(args))]),
               ChatResult(content="好的")]
    monkeypatch.setattr(cs, "chat", lambda messages, **kw: replies.pop(0))
    events: list = []
    svc = cs.ChatService(db_path=path)
    sid = svc.create_session()
    svc.run_turn(sid, "加第 8 版", lambda kind, payload=None: events.append((kind, payload)))
    assert not [p for k, p in events if k == "confirm_required"], "做不了的一版不弹卡"
    shown = [p for k, p in events if k == "tool_result" and (p or {}).get("name") == "price_adjust_add_version"]
    assert shown and "比台账里最新的一版" in shown[-1]["result"] and shown[-1]["result"].endswith("没有加。")


def test_a_formula_override_is_shown_on_the_card(conn, editor):
    """2026-12-12 复核：这一版另给的公式参数（基准 A、阈值、折算系数、取材率）原先只在「展开原始参数」里——改了 A 就改了
    这一天起每个原合同规格的价。现在那一句说公式参数改了几项，逐项行里每一格「原来的 改成 这一版的」。"""
    _seed(conn, rules=False)
    tool = TOOLS["price_adjust_add_version"]
    args = _version8(formula={"a_price_per_ton": 1500}, examples=[])
    assert tool.precheck(conn, args) == ""
    brief = tool.brief(conn, args, None)
    assert "公式参数改了 1 项" in brief.said, brief.said
    rows = {r.name: r.value for r in brief.rows}
    assert rows["基准A"] == "1600 元/吨 改成 1500 元/吨", rows
    assert not any(name in rows for name in ("不调价的涨跌幅", "折算系数", "取材率")), "没改的不摆"
    _plain(brief, "price_adjust_add_version")
    from bll.ai import tool_brief

    shown = tool_brief.payload(brief, "price_adjust_add_version", args, conn)
    assert {"name": "基准A", "value": "1600 元/吨 改成 1500 元/吨"} in shown["rows"], "卡片上看得见，不只在原始参数里"
    # 照台账缺省（不另给参数）：一格都没改，不摆
    plain = tool.brief(conn, _version8(), None)
    assert "公式参数" not in plain.said and "基准A" not in {r.name for r in plain.rows}
    # 加了 A=1500 那一版之后再照缺省加一版：A 从 1500 回到 1600 也是改，照样摆出来
    assert tool.handler(conn, args).startswith("已给调价台账")
    back = _version8(effective_date="2026-06-01", examples=[])
    rows = {r.name: r.value for r in tool.brief(conn, back, None).rows}
    assert rows.get("基准A") == "1500 元/吨 改成 1600 元/吨", rows


@pytest.mark.parametrize("tool", ("price_adjust_add_version", "wl_price_draft", "price_lookup"))
def test_odd_arguments_never_raise(tool, conn, editor):
    from tests.test_tool_brief import _wrong

    _seed(conn, rules=False)
    spec = TOOLS[tool]
    props = (spec.parameters or {}).get("properties") or {}
    variants = [{}, None, "改一下", {key: _wrong(prop, True) for key, prop in props.items()},
                {key: _wrong(prop, False) for key, prop in props.items()}, {key: None for key in props}]
    for args in variants:
        if spec.brief is not None:
            brief = spec.brief(conn, args, None)
            assert isinstance(brief, Brief) and brief.said.endswith("。"), (tool, args, brief)
        if spec.precheck is not None:
            assert isinstance(spec.precheck(conn, args), str)
        assert isinstance(spec.handler(conn, args) if not spec.needs_ctx else spec.handler(conn, args, None), str)
    ledger, _why = price_adjust.load_ledger(conn, "wl")
    assert len(ledger.versions) == 7, "交错了的参数一版都没加上"


# ================================================================ 订单包

def test_classify_follows_the_rules_in_the_database(conn):
    assert biz_tools.wl_classify_package(conn, {"takeoff_no": "AB-CD-305", "application": "2B#"}) \
        == "这家厂的公司库里没有订单包规则，分不了类。"
    assert biz_tools.wl_classify_package(conn, {}).startswith("参数缺失：takeoff_no")
    _seed(conn, ledger=False)

    def kind(no, app, **more):
        return json.loads(biz_tools.wl_classify_package(conn, {"takeoff_no": no, "application": app, **more}))["分类"]

    assert kind("AB-CD-305", "2B#") == "补单"
    assert kind("AB-CD-423", "2C#破损玻璃") == "补单"
    assert kind("AB-CD009", "样片") == "送检"
    assert kind("AB-CD-101", "1A#", remarks="送检") == "送检"
    assert kind("AB-CD-101", "1A#1F~6F") == "常规"


def test_settlement_check_follows_the_rules_and_the_visible_order(conn, monkeypatch):
    oid = add_order(conn)
    add_file(conn, oid, "项目材料采购合同.pdf", doc_kind="contract")
    assert biz_tools.wl_settlement_check(conn, {"order_id": oid}) == "这家厂的公司库里没有订单包规则，没有查。"
    wl_settle.save_rules(conn, {"supplement_nos": ["205"]})
    assert biz_tools.wl_settlement_check(conn, {"order_id": oid}) == "这家厂的订单包规则里没配结算要附的资料，没有查。"
    wl_settle.save_rules(conn, RULES)
    out = json.loads(biz_tools.wl_settlement_check(conn, {"order_id": oid}))
    assert out["缺"] == ["送货单"] and out["找到的"] == {"材料合同": ["项目材料采购合同.pdf"]}
    assert out["要原件还是复印件"] == {"材料合同": "复印件", "送货单": "原件"} and "看不出" in out["说明"]
    add_file(conn, oid, "送货单.xls", doc_kind="other")
    assert json.loads(biz_tools.wl_settlement_check(conn, {"order_no": "JX260814051"}))["缺"] == "都在"
    from bll.auth import limits

    monkeypatch.setattr(limits, "can_see", lambda c, order, ident=None: False)
    said = biz_tools.wl_settlement_check(conn, {"order_id": oid})
    assert said.startswith(f"订单 id {oid} 那一单不在你能看的范围里"), said


def test_supplement_lookup_finds_the_original_rows(conn, monkeypatch):
    oid = add_order(conn)
    fid = add_file(conn, oid, "AB-CD-101 提料单.xls", doc_kind="glass_takeoff")
    conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?", (SNAP, fid))
    conn.commit()
    said = biz_tools.wl_supplement_lookup(conn, {"order_no": "JX260814051", "glass_nos": ["ｂｌ01"]})
    assert "BL01" in said and "80 块" in said, "全角、小写的编号也对得上"
    said = biz_tools.wl_supplement_lookup(conn, {"order_id": oid, "glass_nos": ["BL99"]})
    assert "没找到" in said
    assert biz_tools.wl_supplement_lookup(conn, {"order_id": oid}).startswith("参数缺失：glass_nos")
    assert biz_tools.wl_supplement_lookup(conn, {"glass_nos": ["BL01"]}).startswith("参数缺失：order_no")
    from bll.auth import limits

    monkeypatch.setattr(limits, "can_see", lambda c, order, ident=None: False)
    assert "不在你能看的范围里" in biz_tools.wl_supplement_lookup(conn, {"order_id": oid, "glass_nos": ["BL01"]})


# ================================================================ 措辞

def test_what_ships_to_every_factory_names_no_party():
    """工具描述、两个组的说明、提示词那两段：随包发给每一家厂，不写哪一家、哪份合同、条款号、价格网站的哪一种价、
    项目编号；也不留「价格数字需人工…核对确认后生效」那句（2026-10-15）。"""
    from bll.ai.chat_service import split_tool_guides

    texts = [TOOLS[n].description for n in LEDGER_TOOLS + PACKAGE_TOOLS]
    texts += [TOOL_GROUPS["pricing"][1], TOOL_GROUPS["orders"][1]]
    _head, guides = split_tool_guides((ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8"))
    texts += [line for key in ("pricing", "orders") for line in guides[key].splitlines()
              if any(n in line for n in LEDGER_TOOLS + PACKAGE_TOOLS) or "联动调价" in line or "订单包" in line]
    for text in texts:
        hit = [w for w in ONE_PARTY if w in text]
        assert not hit, (hit, text)
        assert not _reminder_marker(text) and "生效——" not in text, text


def _plain(brief: Brief, tool: str) -> None:
    """那一句是事实陈述：句号结尾，上屏的字里没有参数名、工具英文名、「下一步」「提醒」的记号。"""
    assert brief.said.strip().endswith("。"), brief
    assert all(_is_name(row.name) for row in brief.rows), brief.rows
    props = (TOOLS[tool].parameters or {}).get("properties") or {}
    names = list(props)
    for prop in props.values():
        nested = prop.get("properties") or (prop.get("items") or {}).get("properties") or {}
        names += list(nested)
    for text in [brief.said, brief.title, *(r.name for r in brief.rows), *brief.lines]:
        for key in names:
            assert not re.search(r"(?<![A-Za-z_])" + re.escape(key) + r"(?![A-Za-z_0-9])", text), (key, text)
        assert not any(name in text for name in TOOLS), text
        assert not _tail_marker(text) and not _reminder_marker(text), text
