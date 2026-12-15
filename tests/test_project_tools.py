"""明言AI 的「项目文件夹」工具组（2026-12-13，`bll/ai/project_tools.py`）。

用户：「所有的功能都要能在明言AI的窗口里被调用，并且让客户能按照每一次的情况通过交互进行微调。」锁的事：
- 十八个工具都在「项目文件夹」那一组、有中文名；除了建项目与列项目，只给库里有项目的厂摆（`needs_data="project"`）；
- 2026-12-14「在项目里新建一批」（`project_batch_new`）：只新建一个、挂进项目，直接做；需方照项目；用不了新建的账号拦下；
- 读的直接跑、带钱的过看价闸（看不到价的人只看得到批次、面积、待定事项）；出表的直接做、交进对话、不登记进库；
- **确认卡**：新挂一个文件夹直接做、从别的项目挪过来弹卡；改项目、改批次、改行、移出、建项目都弹卡，卡那一句说清改哪几项
  「原来的 改成 新的」；做不了的（参数不对、规格台账里没有）弹卡之前就拦下；
- 微调走得通：补单不收钱、某几行按另一个规格算、记发货后出对账单、试算改价影响；
- 措辞：工具描述、组说明、提示词那一节不写哪一家、哪份合同、哪个项目编号。
零联网；用 tests/test_project_folder.py 那一套现造的提料单与临时库。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.ai import company_data, project_tools  # noqa: E402
from bll.ai.tool_brief import Brief  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from bll.ai.tools import TOOL_GROUPS, TOOLS, ToolContext, asks_card  # noqa: E402
from bll.projects import store  # noqa: E402
from tests.test_no_hints_ui import _is_name, _reminder_marker, _tail_marker  # noqa: E402
from tests.test_project_folder import ROW_12, ROW_U, _package, env  # noqa: E402,F401
from tests.test_wl_tools import ONE_PARTY  # noqa: E402

PROJECT_TOOLS = TOOL_GROUPS["project"][2]


def _ctx() -> ToolContext:
    return ToolContext(session_id=1, mode="normal", source_ref="session:1/turn:1")


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(company_data, "_CACHE", {})


@pytest.fixture
def seeing(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)


@pytest.fixture
def blind(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)


def _two_batches(env):
    conn, tmp = env
    a = _package(conn, tmp, "ZQWL-BLT509 2B#玻璃提料20251021", [("ZQWL-BLT509", [ROW_U, ROW_12], {})])
    b = _package(conn, tmp, "ZQWL-BLT321 补片20251219", [("ZQWL-BLT321", [ROW_12], {})])
    state, old = store.batch_of(conn, b)
    state.category = "补单"
    store.save_batch(conn, state, old=old)
    return conn, tmp, a, b


# ================================================================ 登记


def test_eighteen_tools_in_one_group_with_names_and_data_needs():
    assert len(PROJECT_TOOLS) == 18 and all(n in TOOLS for n in PROJECT_TOOLS)
    for name in PROJECT_TOOLS:
        assert tool_name_zh(name) != name, name
        want = "" if name in ("project_list", "project_create", "project_link") else "project"
        assert TOOLS[name].needs_data == want, name
    reads = {"project_list", "project_overview", "project_batches", "project_batch_detail", "project_new_specs",
             "project_supplement_lookup", "project_price_impact"}
    assert {n for n in PROJECT_TOOLS if TOOLS[n].readonly} == reads
    files = {"project_statement", "project_supply_detail", "project_settlement_draft", "project_new_spec_draft"}
    assert all(TOOLS[n].asks is False and TOOLS[n].needs_ctx for n in files)


def test_what_ships_names_no_party():
    from bll.ai.chat_service import split_tool_guides

    texts = [TOOLS[n].description for n in PROJECT_TOOLS] + [TOOL_GROUPS["project"][1]]
    _head, guides = split_tool_guides((ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8"))
    texts += guides["project"].splitlines()
    for text in texts:
        hit = [w for w in ONE_PARTY if w in text]
        assert not hit, (hit, text)
        assert not _reminder_marker(text), text


# ================================================================ 读


def test_overview_and_batches_show_money_only_to_people_who_see_prices(env, seeing):
    conn, _tmp, a, _b = _two_batches(env)
    said = project_tools.project_overview(conn, {})
    assert "某某未来城" in said and "合同额" in said and "补单送检收不收" in said
    rows = project_tools.project_batches(conn, {})
    assert f"{a}：ZQWL-BLT509" in rows and "版次 原合同价" in rows and "金额待定" in rows
    detail = project_tools.project_batch_detail(conn, {"batch": "BLT509"})
    assert "BL01" in detail and "元/㎡" in detail and "通长玻璃卡槽" in detail


def test_a_blind_person_sees_batches_but_no_money(env, blind):
    conn, _tmp, _a, _b = _two_batches(env)
    for said in (project_tools.project_overview(conn, {}), project_tools.project_batches(conn, {}),
                 project_tools.project_batch_detail(conn, {"batch": "BLT509"})):
        assert "元" not in said and "版次" not in said, said
    assert "没有出对账单" in project_tools.project_statement(conn, {"month": "2025-10"}, _ctx())
    assert project_tools.project_price_impact(conn, {"b_per_crate": 90, "effective_date": "2025-10-01"})


def test_supplement_lookup_and_new_specs(env, seeing):
    conn, _tmp, _a, _b = _two_batches(env)
    said = project_tools.project_supplement_lookup(conn, {"glass_nos": ["BL02", "BL99"]})
    assert said.count("BL02 在") == 2 and "没找到：BL99" in said
    assert "都对上了" in project_tools.project_new_specs(conn, {})


def test_price_impact_is_a_dry_run(env, seeing):
    conn, _tmp, _a, _b = _two_batches(env)
    before = conn.execute("SELECT values_json FROM form_drafts WHERE form_key LIKE 'price-adjust:%'").fetchall()
    said = project_tools.project_price_impact(conn, {"b_per_crate": 90, "effective_date": "2025-10-01"})
    assert "单价变了" in said and "改成" in said
    after = conn.execute("SELECT values_json FROM form_drafts WHERE form_key LIKE 'price-adjust:%'").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]


# ================================================================ 写与卡片


def test_link_new_is_direct_and_moving_asks(env):
    conn, tmp = env
    oid = _package(conn, tmp, "别的工程 20251021", [("XX-001", [ROW_12], {})], link_it=False)
    assert asks_card(TOOLS["project_link"], lambda: conn, {"order_ids": [oid]}) is False
    assert "挂进项目" in project_tools.project_link(conn, {"order_ids": [oid]})
    store.save_project(conn, "zq2", {"customer": "某某建设装饰有限公司"}, title="另一个项目")
    assert asks_card(TOOLS["project_link"], lambda: conn, {"project": "zq2", "order_ids": [oid]}) is True
    assert "挪到「另一个项目」" in project_tools.project_link(conn, {"project": "zq2", "order_ids": [oid]})


def test_fine_tuning_a_batch_goes_through_a_card_and_changes_the_totals(env, seeing):
    conn, _tmp, a, b = _two_batches(env)
    assert asks_card(TOOLS["project_batch_set"], lambda: conn, {"order_id": b, "charge": "不收"}) is True
    brief = TOOLS["project_batch_set"].brief(conn, {"order_id": b, "charge": "不收"}, None)
    assert "收不收钱：未提供 改成 不收" in brief.lines
    assert "收不收钱 未提供 改成 不收" in project_tools.project_batch_set(conn, {"order_id": b, "charge": "不收"})
    assert "不收钱" in project_tools.project_batches(conn, {})
    # 记发货、出对账单：只交进对话、不登记进库
    project_tools.project_batch_set(conn, {"order_id": a, "delivered_on": "2025-10-28"})
    ctx = _ctx()
    files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    said = project_tools.project_statement(conn, {"month": "2025-10"}, ctx)
    assert "2025-10 对账单：2 行" in said and ctx.outputs and ctx.outputs[0]["file_id"] is None
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == files
    assert store.issued_months(conn, "zq") == {"2025-10"}


def test_lines_can_be_priced_by_another_spec_or_skipped(env, seeing):
    conn, _tmp, a, _b = _two_batches(env)
    assert "台账里没有规格" in project_tools.precheck_project_line_set(conn, {"order_id": a, "glass_nos": ["BL02"],
                                                                         "spec": "乱写的规格"})
    said = project_tools.project_line_set(conn, {"order_id": a, "glass_nos": ["BL02"], "spec": "6L+12A+6弯弧"})
    assert "1 行改好了" in said
    detail = project_tools.project_batch_detail(conn, {"order_id": a})
    assert "按 6L+12A+6弯弧（人定）" in detail
    project_tools.project_line_set(conn, {"order_id": a, "glass_nos": ["BL01"], "extras": {"通长玻璃卡槽": False}})
    assert "通长玻璃卡槽" not in project_tools.project_batch_detail(conn, {"order_id": a}).split("BL02")[0]


def test_project_edits_show_old_and_new_and_refuse_nonsense(env, seeing):
    conn, _tmp = env
    assert project_tools.precheck_project_set(conn, {}) == "没有要改的。"
    assert "只认" in project_tools.precheck_project_set(conn, {"extras": [{"name": "x", "price": 1, "qty": "乱写"}]})
    brief = TOOLS["project_set"].brief(conn, {"contract_amount": 1200000, "bill_spare": True}, None)
    assert "合同额：1000000 改成 1200000" in brief.lines and "备料算不算钱：未提供 改成 是" in brief.lines
    assert "改好了" in project_tools.project_set(conn, {"contract_amount": 1200000})
    assert store.load_project(conn, "zq")[0].contract_amount == 1200000
    assert "已经有了" in project_tools.precheck_project_create(conn, {"key": "zq", "name": "重名"})
    assert "建好了" in project_tools.project_create(conn, {"key": "zq3", "name": "第三个", "contract_amount": 5})


@pytest.mark.parametrize("tool", sorted(n for n in PROJECT_TOOLS if not TOOLS[n].readonly))
def test_every_write_brief_reads_as_plain_chinese(tool, env, seeing):
    conn, _tmp, a, _b = _two_batches(env)
    args = {"order_id": a, "order_ids": [a], "glass_nos": ["BL01"], "charge": "收", "month": "2025-10",
            "contract_amount": 2, "key": "zq9", "name": "某项目"}
    brief = TOOLS[tool].brief(conn, args, None)
    assert isinstance(brief, Brief) and brief.said.strip().endswith("。"), (tool, brief)
    assert all(_is_name(r.name) for r in brief.rows), brief.rows
    props = list((TOOLS[tool].parameters or {}).get("properties") or {})
    for text in [brief.said, *(r.name for r in brief.rows), *brief.lines]:
        for key in props:
            assert not re.search(r"(?<![A-Za-z_])" + re.escape(key) + r"(?![A-Za-z_0-9])", text), (key, text)
        assert not _tail_marker(text) and not _reminder_marker(text), text


@pytest.mark.parametrize("tool", sorted(PROJECT_TOOLS))
@pytest.mark.parametrize("args", [{}, {"project": 7, "order_id": "x", "glass_nos": "BL01", "month": 3},
                                  {"order_ids": "不是一串", "extras": [1], "version": "x"}])
def test_odd_arguments_never_raise(tool, args, env, seeing):
    conn, _tmp = env
    spec = TOOLS[tool]
    out = spec.handler(conn, args, _ctx()) if spec.needs_ctx else spec.handler(conn, args)
    assert isinstance(out, str) and out
    if spec.brief is not None:
        assert isinstance(spec.brief(conn, args, None), Brief)
    if spec.precheck is not None:
        assert isinstance(spec.precheck(conn, args), str)


# ================================================================ 项目里新建一批（2026-12-14）


def test_a_new_batch_is_made_in_the_project_directly(env, monkeypatch):
    from bll.projects import timeline

    conn, _tmp = env
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: True)
    assert asks_card(TOOLS["project_batch_new"], lambda: conn, {"title": "ZQWL-BLT600 3A#玻璃提料20260110"}) is False
    brief = TOOLS["project_batch_new"].brief(conn, {"title": "ZQWL-BLT600 3A#玻璃提料20260110"}, None)
    assert isinstance(brief, Brief) and "某某未来城" in brief.said and "ZQWL-BLT600" in brief.said
    said = project_tools.project_batch_new(conn, {"title": "ZQWL-BLT600 3A#玻璃提料20260110"})
    assert "新建一批" in said, said
    row = conn.execute("SELECT id, customer, project_name FROM orders ORDER BY id DESC LIMIT 1").fetchone()
    assert row["customer"] == store.load_project(conn, "zq")[0].customer, "需方照项目"
    state, _old = store.batch_of(conn, int(row["id"]))
    assert state is not None and state.project == "zq", "挂进了这个项目"


def test_a_new_batch_is_refused_for_people_who_cannot_make_folders(env, monkeypatch):
    from bll.projects import timeline

    conn, _tmp = env
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: False)
    before = conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]
    assert project_tools.precheck_project_batch_new(conn, {}) == timeline.CANNOT_ADD_SAID
    assert timeline.CANNOT_ADD_SAID in project_tools.project_batch_new(conn, {})
    assert conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"] == before
