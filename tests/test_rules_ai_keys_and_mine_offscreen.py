"""规则编辑器不让人填阶段、级别、客户、命中词；「我自己」的规则单看、不用审核；首页第四张卡换成「新建订单文件夹」
（2026-10-08 用户：「“你还可以”板块里面，把添加知识库的快捷功能变成“新建订单文件夹”功能。转换规则里不要让用户自己
填写阶段和级别，ai自行判断，客户和命中词这两栏也砍掉不要让用户填写，特别是客户这一栏，直接在规则里全局弃用。此外，
用户需要能单门看到属于“我自己”的规则，这些规则不用审核能直接用。」）

锁：
- 「AI 规矩」页签编辑区看不到阶段 / 级别 / 客户 / 命中词四格，表里没有「客户」那一列；公司知识页签四格照旧在；
- 存一条新规则：阶段与级别由 `rule_keys.judge` 定（模型没配齐就退回全阶段 · 应当并说为什么）；模型回的不在词表里不采信；
  不是对话的规则阶段一律全阶段；改已有的一条、文字没动就不问、照原值；
- 规则里写的客户与命中词一律清掉（收件规则只留那个记号），装配不再看它们；
- 「我自己」筛子只列归我自己的；选它时新增一条缺省归我自己；我自己的规则存了就是已确认（改了也不退回待确认）、
  装配里只带给我自己；
- 资源页 `focus=new_folder` 弹新建那一扇，建好就进那个文件夹。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import rule_keys  # noqa: E402
from tests.probes_pages import refresh_skills  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    yield p
    p.deleteLater()


def _db_rows():
    """规则中心里每一条眼前那一行（2026-10-09）：{标题: 页}；同一条既生效又有等审的改法时取生效的那一行。"""
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        got, _why = store.list_pages(conn, owner=None, limit=5000)
        return {p.title: p for p in sorted(got, key=lambda p: p.status != "pending")}
    finally:
        conn.close()


# ---------------------------------------------------------------- 编辑区与表头

def test_rule_editor_hides_the_four_fields_but_knowledge_keeps_them(page) -> None:
    rules, pages = page._rules, page._pages                                          # noqa: SLF001
    for w in (rules.stage, rules.priority, rules.customer, rules.terms):
        assert w.isHidden(), w
    for w in (pages.stage, pages.priority, pages.customer, pages.terms):
        assert not w.isHidden(), w
    heads = [rules.table.horizontalHeaderItem(c).text() for c in range(rules.table.columnCount())]
    assert "客户" not in heads and "阶段" in heads and "级别" in heads
    heads = [pages.table.horizontalHeaderItem(c).text() for c in range(pages.table.columnCount())]
    assert "客户" in heads


# ---------------------------------------------------------------- AI 定阶段与级别

def test_decide_only_takes_vocabulary_and_forces_global_outside_chat() -> None:
    got = rule_keys.decide({"stage": "quote", "level": "必守"}, feature="chat", fallback=("global", 2))
    assert (got.stage, got.priority, got.by_model) == ("quote", 3, True)
    got = rule_keys.decide({"stage": "报价", "level": "提示"}, feature="chat", fallback=("global", 2))
    assert (got.stage, got.priority) == ("quote", 1)
    # 转格式的规则判了个阶段：装配那边全阶段的现场就再也带不上它——代码层恒全阶段
    got = rule_keys.decide({"stage": "quote", "level": "应当"}, feature="format", fallback=("global", 2))
    assert got.stage == "global"
    got = rule_keys.decide({"stage": "某天", "level": "很重要"}, feature="chat", fallback=("check", 3))
    assert (got.stage, got.priority, got.by_model) == ("check", 3, False)
    assert "阶段没判出来" in got.note and "级别没判出来" in got.note


def test_judge_without_a_model_falls_back_and_notes_why() -> None:
    got = rule_keys.judge("标题", "正文", feature="format", layout="any", fallback=("global", 2))
    assert (got.stage, got.priority, got.by_model) == ("global", 2, False) and got.note
    # 「阶段和级别没让 AI 定（…）」那一句（`rule_keys.said`）2026-10-15 删了：原因只记在 note 里，不上屏
    assert not hasattr(rule_keys, "said")


def test_judge_parses_the_model_reply(monkeypatch) -> None:
    from bll.ai import llm_client

    monkeypatch.setattr(rule_keys, "model_ready", lambda cfg=None: (True, ""))

    class _R:
        content = '好的 {"stage": "deliver", "level": "必守"}'

    seen = {}
    monkeypatch.setattr(llm_client, "chat", lambda messages, **k: seen.setdefault("m", messages) and _R())
    got = rule_keys.judge("发货前付清", "发货前要付清余款", feature="chat", layout="any")
    assert (got.stage, got.priority, got.by_model) == ("deliver", 3, True)
    assert "发货前要付清余款" in seen["m"][0]["content"]


def test_saving_a_new_rule_asks_for_the_keys_and_drops_customer(page, as_user, monkeypatch) -> None:
    as_user(_who(caps.RULES_EDIT, caps.KB_REVIEW))
    asked = []

    def fake(title, body, *, feature, layout, fallback=("global", 2), cfg=None, should_stop=None):
        asked.append((title, fallback))
        return rule_keys.decide({"stage": "quote", "level": "必守"}, feature=feature, fallback=fallback)

    monkeypatch.setattr(rule_keys, "judge", fake)
    from activity.knowledge_pages_panel import _pick

    panel = page._rules                                                              # noqa: SLF001
    refresh_skills(page)
    panel.new_page()
    panel.title.setText("报价要带税")
    panel.body.setPlainText("报价一律写含税价。")
    _pick(panel.feature, "chat")
    panel.customer.setText("某某门窗")                                              # 藏着也不许带进去
    panel.save()
    row = _db_rows()["报价要带税"]
    assert (row.stage, row.priority, row.customer, row.match_terms) == ("quote", 3, "", ())
    assert asked == [("报价要带税", ("global", 2))]
    # 「AI 定的是阶段…、级别…」2026-10-15 起不接在结果后面（表里那两列就是数据）
    assert "AI" not in panel.hint.text() and panel.hint.text().startswith("已记下「报价要带税」")

    # 改已有的一条、文字没动（只换了归属之外什么都没动）：不问，照原值
    asked.clear()
    refresh_skills(page)
    i = next(k for k, p in enumerate(panel.rows) if p.title == "报价要带税")
    panel.table.selectRow(i)
    panel.save()
    assert asked == [] and _db_rows()["报价要带税"].priority == 3
    # 文字动了：再问一次，退回用的是原来的那一份
    panel.body.setPlainText("报价一律写含税价，税点照合同。")
    panel.save()
    assert asked == [("报价要带税", ("quote", 3))]


def test_rules_never_carry_customer_or_terms_in_assembly() -> None:
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.model import Page, normalize

    p = normalize(Page(slug="x", title="只对冠鲁", body="冠鲁要精磨", kind="rule", customer="山东冠鲁",
                       match_terms=("冠鲁",), feature="format", id="db:1"))
    assert (p.customer, p.match_terms) == ("", ())
    old = Page(slug="y", title="老数据", body="老数据正文", kind="rule", customer="山东冠鲁",
               match_terms=("冠鲁",), feature="format", id="db:2")
    got = assemble(Context(feature="format", layout="contract", owner=""), pages=[old])
    assert "老数据" in got.text and "客户：" not in got.text, "库里留着客户的老规则照通用的带"
    knowledge = Page(slug="z", title="冠鲁档案", body="冠鲁的电话", kind="profile", customer="山东冠鲁",
                     feature="format", id="db:3")
    got = assemble(Context(feature="format", owner=""), pages=[knowledge])
    assert "冠鲁档案" not in got.text, "公司知识照旧按客户挑"


# ---------------------------------------------------------------- 我自己

def test_my_rules_are_listed_apart_and_need_no_review(page, as_user) -> None:
    as_user(_who(caps.RULES_EDIT, username="czlq"))                    # 没有「审核确认」
    from activity.knowledge_pages_panel import _pick
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.model import Page
    from bll.rules import store                          # 2026-10-09 起规则在规则中心
    from bll.store import db

    panel = page._rules                                                              # noqa: SLF001
    refresh_skills(page)
    _pick(panel.owner_filter, "mine")
    assert panel.rows == [], "我自己名下还没有规则"
    panel.new_page()
    assert panel.owner.currentData() == "czlq", "选「我自己」时新增一条缺省归我自己"
    panel.title.setText("我的写法")
    panel.body.setPlainText("备注写在最后一行。")
    panel.save()
    mine = _db_rows()["我的写法"]
    assert mine.owner == "czlq" and mine.status == "confirmed", "我自己的规则不用审核"
    assert [p.title for p in panel.rows] == ["我的写法"]

    # 公司共享的照旧是待确认的提议
    panel.new_page()
    _pick(panel.owner, "")
    panel.title.setText("公司的写法")
    panel.body.setPlainText("合同号别编。")
    panel.save()
    assert _db_rows()["公司的写法"].status == "pending"
    assert "公司的写法" not in [p.title for p in panel.rows], "「我自己」那一栏不列公司共享的"
    _pick(panel.owner_filter, "shared")
    assert "公司的写法" in [p.title for p in panel.rows] and "我的写法" not in [p.title for p in panel.rows]

    # 改我自己的：不退回待确认
    conn = db.connect()
    try:
        page_ = store.page_of(conn, f"rule:{mine.db_id}")
        page_.body = "备注写在最后一行，加句号。"
        ok, said = store.update_page(conn, f"rule:{mine.db_id}", page_)
        assert ok and "直接生效" in said
        assert _db_rows()["我的写法"].status == "confirmed"
        # 装配只带给我自己
        rows, _ = store.live_pages(conn, "czlq")
    finally:
        conn.close()
    assert "我的写法" in assemble(Context(feature="format", owner="czlq"), pages=rows).text
    other = [p for p in rows if p.title == "我的写法"]
    assert "我的写法" not in assemble(Context(feature="format", owner="别人"), pages=other).text
    assert isinstance(other[0], Page)


# ---------------------------------------------------------------- 新建订单文件夹

def test_resources_new_folder_opens_the_new_folder(monkeypatch) -> None:
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    try:
        assert "离屏模式不弹对话框" in page.apply_params({"focus": "new_folder"})
        monkeypatch.setattr(page, "_new_order_dialog",
                            lambda: page.create_order_no(customer="甲", project_name="新项目") and True)
        page.new_folder_dialog()
        assert page._folder_key is not None and page._folder_key == page.current_order_id()  # noqa: SLF001
    finally:
        page.deleteLater()
