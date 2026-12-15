# -*- coding: utf-8 -*-
"""规则的「版式」可以勾几种（2026-10-21，离屏）。

用户原话：「把合同制作的话术标准和这两个功能共享，把规则适用的范围改成可勾选制，而非武断的适用于全部或者适用于其一。」

锁住的：
- 写法只此几个函数（`bll/knowledge/model.py`）：`norm_layout` 归一（几种按 `PICK_LAYOUTS` 的次序用逗号接；合同、订单、对账单
  正好三种 = forms；**五种全勾不是 any**（2026-10-21 复核：都适用还管对话、核对、整理成文）；同族、中文叫法、自己带逗号的叫法都认）、`layout_set`、`legacy_layout`（老版本认得的那一个：只会比勾的少）、`layout_zh`；
- 装配：勾了几种的规则在那几种单据上都带、别的不带；勾了图纸的原文来自 CAD 时都带；对话里不带；分组与先后照旧认得出；
- 版本组：勾的那几种有一种碰得上就算碰得到；
- 存进公司库：`layout` 那一列是老版本认得的那一个，整串在 `params_json` 的 `layouts`；读回来是整串；
  程序规则的参数与它分开、各是各的；**1.2.1 那一份装配逻辑照那一列挑，只会少带不会多带**；
- 知识文件里「版式：合同、订单、订货明细」认得出、写得回去；
- 对话里 `skill_propose` 交「contract,order,detail」或一串、或中文名，存的都是整串；
- 编辑器：「版式」是一排勾选框（`LayoutChecks`）：「都适用」单独一格、五种单据各一格，最后一种取不掉；「AI 规矩」「公司知识」
  两个页签与格式页小窗都摆它（复核：知识页用下拉时 AI 写进来的几种摆不出来，人一存就变成都适用），小窗里新的一条缺省勾
  这一条转换的那一种；勾了几种存下去、摆回来照样勾着；「适用」不是转格式 / 都适用时定在都适用、灰着（摆已有的一条只灰不改值）。
库是临时 SQLite，身份 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "rules.db")
    yield c
    c.close()


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    from bll.store import db

    real = db.connect
    path = tmp_path / "rules_ui.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real(path))
    return path


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


def _ctx(layout="", drawing=False, feature="format"):
    from bll.knowledge.assemble import Context

    return Context(feature=feature, layout=layout, drawing=drawing)


def _page(layout, **kw):
    return Page(slug=kw.pop("slug", "x"), title=kw.pop("title", "某条规则"), body="正文", kind="rule",
                feature=kw.pop("feature", "format"), layout=layout, **kw)


# ---------------------------------------------------------------- 写法

@every_row("given, norm, legacy, zh", [
    ("any", "any", "any", "都适用"),
    ("", "any", "any", "都适用"),
    ("forms", "forms", "forms", "各种单据"),
    ("contract_flat", "contract", "contract", "加工承揽合同"),
    ("合同、订单", "contract,order", "contract", "加工承揽合同、订单"),
    (["detail", "order", "contract"], "contract,order,detail", "contract", "加工承揽合同、订单、订货明细"),
    ("contract,order,statement", "forms", "forms", "各种单据"),
    ("statement_plain，订货明细", "statement,detail", "statement", "对账单、订货明细"),
    ("contract,order,statement,detail", "contract,order,statement,detail", "forms",
     "加工承揽合同、订单、对账单、订货明细"),
    ("contract,order,statement,detail,drawing", "contract,order,statement,detail,drawing", "forms",
     "加工承揽合同、订单、对账单、订货明细、图纸"),
    ("加工承揽合同（不附，全写在第一页）、订单", "contract,order", "contract", "加工承揽合同、订单"),
    ("全部", "any", "any", "都适用"),
])
def test_the_layout_value_is_written_one_way(given, norm, legacy, zh) -> None:
    from bll.knowledge.model import layout_zh, legacy_layout, norm_layout

    assert norm_layout(given) == norm
    assert legacy_layout(given) == legacy
    assert layout_zh(given) == zh


def test_the_legacy_value_never_reaches_further_than_what_was_ticked() -> None:
    """老版本照 `legacy_layout` 挑：它管得着的版式一定在勾的那几种里（只会少带）。"""
    from itertools import combinations

    from bll.knowledge.model import PICK_LAYOUTS, layout_set, legacy_layout

    for n in range(1, len(PICK_LAYOUTS) + 1):
        for combo in combinations(PICK_LAYOUTS, n):
            ticked = layout_set(list(combo))
            old = layout_set(legacy_layout(list(combo)))
            if ticked is None:
                assert old is None
                continue
            assert old is not None and old <= ticked, (combo, legacy_layout(list(combo)))


def test_unknown_layout_words_are_reported_not_swallowed() -> None:
    from bll.knowledge.model import normalize, validate_keys

    page = _page("合同,abc")
    normalize(page)
    assert any("「版式」只能是" in b for b in validate_keys(page))
    ok = _page("合同、订单、订货明细")
    normalize(ok)
    assert ok.layout == "contract,order,detail" and not validate_keys(ok)


# ---------------------------------------------------------------- 装配

def test_a_rule_ticked_for_several_layouts_is_carried_in_each_of_them() -> None:
    from bll.knowledge.assemble import _layout_ok, rule_group

    page = _page("contract,order,detail")
    hit = [lay for lay in ("contract", "contract_flat", "order", "statement", "statement_plain", "detail", "")
           if _layout_ok(page, _ctx(lay))]
    assert hit == ["contract", "contract_flat", "order", "detail"]
    assert _layout_ok(page, _ctx("statement", drawing=True)) is False
    assert _layout_ok(page, _ctx(feature="chat")) is False
    assert rule_group(page) == "layout"
    drawing = _page("detail,drawing")
    assert _layout_ok(drawing, _ctx("order", drawing=True)) and not _layout_ok(drawing, _ctx("order"))
    forms = _page("contract,order,statement")
    assert rule_group(forms) == "forms" and not _layout_ok(forms, _ctx("detail"))


def test_assemble_carries_the_multi_layout_rule_on_order_and_detail(monkeypatch) -> None:
    from bll.knowledge import assemble as asm

    pages = [Page(slug="share", title="合同的话术给订单与明细也用", body="照合同那样写。", kind="rule", feature="format",
                  layout="contract,order,detail", status="confirmed", source="db", id="db:share"),
             Page(slug="only", title="只管合同", body="只合同。", kind="rule", feature="format",
                  layout="contract", status="confirmed", source="db", id="db:only")]
    monkeypatch.setattr("bll.knowledge.sources.load_pages", lambda *a, **k: (list(pages), {}))
    titles = {lay: [p.title for p in asm.assemble(_ctx(lay)).rule_pages if not p.id.startswith("shipped:")]
              for lay in ("contract", "order", "detail", "statement")}
    assert titles["contract"] == ["合同的话术给订单与明细也用", "只管合同"]
    assert titles["order"] == ["合同的话术给订单与明细也用"]
    assert titles["detail"] == ["合同的话术给订单与明细也用"]
    assert titles["statement"] == []


def test_version_groups_meet_when_any_ticked_layout_overlaps() -> None:
    from bll.knowledge.versions import scopes_meet

    assert scopes_meet(_page("contract,order"), _page("order,detail"))
    assert not scopes_meet(_page("contract,order"), _page("statement,detail"))
    assert scopes_meet(_page("forms"), _page("statement,detail"))
    assert not scopes_meet(_page("forms"), _page("detail"))
    assert scopes_meet(_page("drawing"), _page("detail"))
    assert scopes_meet(_page("any"), _page("detail"))


# ---------------------------------------------------------------- 存进公司库

def test_storing_keeps_the_old_column_readable_and_the_set_in_params(conn, monkeypatch) -> None:
    from bll.rules import store

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: _who(caps.KB_REVIEW, caps.RULES_EDIT))
    ok, _said, ref = store.propose(conn, _page("合同、订单、订货明细", slug="", title="勾了三种"), updated_by="t")
    assert ok, _said
    row = conn.execute("SELECT layout, params_json FROM rule_versions WHERE title = ?", ("勾了三种",)).fetchone()
    assert row["layout"] == "contract", "老版本只认一个值：写它认得的、只会少带的那一个"
    assert json.loads(row["params_json"]) == {"layouts": ["contract", "order", "detail"]}
    page = store.page_of(conn, ref)
    assert page.layout == "contract,order,detail"
    assert "layouts" not in (page.extra or {}).get("params", {}), "版式不混进参数里"


def test_a_single_or_forms_layout_writes_no_params(conn, monkeypatch) -> None:
    from bll.rules import store

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: _who(caps.KB_REVIEW, caps.RULES_EDIT))
    for title, layout in (("只合同", "contract"), ("三种单据", "contract,order,statement")):
        ok, said, _ref = store.propose(conn, _page(layout, slug="", title=title), updated_by="t")
        assert ok, said
    rows = {r["title"]: (r["layout"], r["params_json"]) for r in
            conn.execute("SELECT title, layout, params_json FROM rule_versions").fetchall()}
    assert rows["只合同"] == ("contract", "{}")
    assert rows["三种单据"] == ("forms", "{}")


def test_a_program_rule_keeps_its_params_apart_from_the_layouts(conn, monkeypatch) -> None:
    from bll.rules import store

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: _who(caps.KB_REVIEW, caps.RULES_EDIT))
    params = {"name": "磨边", "detect": ["磨"], "mode": "fill", "value": "精磨四边", "when": "always"}
    page = _page("contract,order,detail", slug="", title="x")
    page.extra = {"enforce": "program", "type_code": "when_missing", "params": dict(params)}
    ok, said, ref = store.propose(conn, page, updated_by="t")
    assert ok, said
    raw = json.loads(conn.execute("SELECT params_json FROM rule_versions").fetchone()["params_json"])
    assert raw == {**params, "layouts": ["contract", "order", "detail"]}
    back = store.page_of(conn, ref)
    assert back.layout == "contract,order,detail" and back.extra["params"] == params


def test_an_old_client_reading_the_column_carries_a_subset_only(conn, monkeypatch) -> None:
    """1.2.1 的装配只看 `layout` 那一列（`page.layout == want`、forms 管合同订单对账单）：照那一列挑出来的版式
    一定在勾的那几种里。"""
    from bll.rules import store

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: _who(caps.KB_REVIEW, caps.RULES_EDIT))
    old_doc_layouts = ("contract", "order", "statement")

    def old_layout_ok(column: str, want: str) -> bool:          # 照 1.2.1 那一份 `_layout_ok` 抄的
        if column in ("", "any"):
            return True
        if column == "forms":
            return want in old_doc_layouts
        return column == want

    for ticked in ("contract,order,detail", "order,detail", "contract,order,statement,detail", "detail,drawing"):
        title = f"勾了 {ticked}"
        ok, said, _ref = store.propose(conn, _page(ticked, slug="", title=title), updated_by="t")
        assert ok, said
        column = conn.execute("SELECT layout FROM rule_versions WHERE title = ?", (title,)).fetchone()["layout"]
        wanted = set(ticked.split(","))
        for want in ("contract", "order", "statement", "detail"):
            if old_layout_ok(column, want):
                assert want in wanted, (ticked, column, want)


# ---------------------------------------------------------------- 知识文件、对话

def test_knowledge_files_read_and_write_several_layouts() -> None:
    from bll.knowledge import pagefile

    text = "## share-it 合同的话术也给订单和明细\n- 适用：转格式\n- 版式：合同、订单、订货明细\n- 类型：规矩\n照合同那样写。\n"
    pages, problems = pagefile.parse(text, source="local")
    assert not problems and pages[0].layout == "contract,order,detail"
    again = pagefile.build(pages)
    assert "- 版式：加工承揽合同、订单、订货明细" in again


@pytest.mark.parametrize("layout", ["contract,order,detail", ["contract", "order", "detail"], "合同、订单、订货明细"])
def test_skill_propose_stores_the_whole_set(conn, monkeypatch, layout) -> None:
    from bll.ai import kb_tools
    from bll.rules import store

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: _who(caps.KB_REVIEW, caps.RULES_EDIT))
    said = kb_tools.skill_propose(conn, {"title": "合同话术共享", "body": "照合同那样写。", "feature": "format",
                                         "layout": layout})
    assert "合同话术共享" in said, said
    pages, _why = store.list_entries(conn, owner=None)
    got = next(p for p in pages if p.title == "合同话术共享")
    assert got.layout == "contract,order,detail"


# ---------------------------------------------------------------- 编辑器

def test_five_ticked_is_not_the_same_as_any() -> None:
    """复核：五种全勾只管这五种单据的转换；都适用的规则对话、核对里也带。"""
    from bll.knowledge.assemble import _layout_ok

    five = _page("contract,order,statement,detail,drawing")
    assert _layout_ok(five, _ctx("detail")) and _layout_ok(five, _ctx("order"))
    assert not _layout_ok(five, _ctx("", feature="chat")), "五种全勾的不进对话"
    assert not _layout_ok(five, _ctx("custom")), "「其他」版式不在这五种里"
    assert _layout_ok(_page("any"), _ctx("", feature="chat"))


def test_the_layout_checks_widget_keeps_at_least_one_and_speaks_the_stored_form() -> None:
    from ui.widgets.layout_checks import LayoutChecks

    w = LayoutChecks()
    assert w.currentData() == "any"
    assert w._any.isChecked() and all(b.isChecked() and not b.isEnabled() for b in w._boxes.values())   # noqa: SLF001
    w._any.setChecked(False)                         # noqa: SLF001
    assert all(b.isEnabled() for b in w._boxes.values()), "取消都适用：五种放开"   # noqa: SLF001
    assert w.currentData() == "contract,order,statement,detail,drawing", "五种全勾不是都适用"
    w._any.setChecked(True)                          # noqa: SLF001
    assert w.currentData() == "any"
    w.set_value("forms")
    assert w.currentData() == "forms"
    w.set_value("contract,detail")
    assert w.currentData() == "contract,detail"
    w._boxes["contract"].setChecked(False)          # noqa: SLF001
    assert w.currentData() == "detail"
    w._boxes["detail"].setChecked(False)            # noqa: SLF001
    assert w._boxes["detail"].isChecked() and w.currentData() == "detail", "最后一个取不掉"
    w.setCurrentIndex(0)
    assert w.currentData() == "any"
    for box in [w._any, *w._boxes.values()]:        # noqa: SLF001
        assert box.text() and box.toolTip() == ""
    w.set_value("contract,detail")
    w.lock_any(True, keep_value=True)
    assert w.currentData() == "contract,detail" and not w._any.isEnabled()   # noqa: SLF001
    assert not any(b.isEnabled() for b in w._boxes.values())                   # noqa: SLF001
    w.lock_any(True)
    assert w.currentData() == "any"
    w.lock_any(False)
    assert w._any.isEnabled()                        # noqa: SLF001


def test_both_tabs_use_checkboxes(db_file, as_user) -> None:
    from activity.dict_activity import DictActivity
    from ui.widgets.layout_checks import LayoutChecks

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT, caps.KB_EDIT))
    page = DictActivity()
    try:
        rules = page._rules                          # noqa: SLF001
        assert isinstance(rules.layout_combo, LayoutChecks) and rules.layout_row is not None
        assert isinstance(page._pages.layout_combo, LayoutChecks) and page._pages.layout_row is not None   # noqa: SLF001
        rules.new_page()
        rules.title.setText("合同的话术给订单与明细也用")
        rules.body.setPlainText("照合同那样写。")
        rules.layout_combo.set_value("contract,order,detail")
        rules.save()
        assert "合同的话术给订单与明细也用" in rules.hint.text(), rules.hint.text()
        row = next(p for p in rules.rows if p.title == "合同的话术给订单与明细也用")
        assert row.layout == "contract,order,detail"
        rules.select_page(row.db_id)
        _app.processEvents()
        assert rules.layout_combo.currentData() == "contract,order,detail", "摆回来照样勾着"
        col = [rules.table.horizontalHeaderItem(c).text() for c in range(rules.table.columnCount())].index("版式")
        r = [p.id for p in rules.rows].index(row.id)
        assert rules.table.item(r, col).text() == "加工承揽合同、订单、订货明细"
    finally:
        page.deleteLater()


def test_layout_locks_to_any_when_the_rule_is_not_for_conversion(db_file, as_user) -> None:
    """复核：版式只在转格式里看，「适用」换成对话这些时整排定在都适用、灰着；换回转格式放开。
    公司知识页勾几种照样存得进、摆得回来。"""
    from activity.dict_activity import DictActivity

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT, caps.KB_EDIT))
    page = DictActivity()
    try:
        rules = page._rules                          # noqa: SLF001
        rules.new_page()
        rules.layout_combo.set_value("contract,detail")
        rules.feature.setCurrentIndex(rules.feature.findData("chat"))
        assert rules.layout_combo.currentData() == "any"
        assert not rules.layout_combo._any.isEnabled()          # noqa: SLF001
        rules.feature.setCurrentIndex(rules.feature.findData("format"))
        assert rules.layout_combo._any.isEnabled()              # noqa: SLF001

        pages = page._pages                          # noqa: SLF001
        pages.new_page()
        pages.title.setText("订单与明细都看的一页")
        pages.body.setPlainText("说明。")
        pages.feature.setCurrentIndex(pages.feature.findData("format"))
        pages.layout_combo.set_value("order,detail")
        pages.save()
        row = next(p for p in pages.rows if p.title == "订单与明细都看的一页")
        assert row.layout == "order,detail"
        pages.select_page(row.db_id if row.db_id is not None else row.id)
        _app.processEvents()
        assert pages.layout_combo.currentData() == "order,detail", "摆回来照样勾着，不会悄悄变成都适用"
    finally:
        page.deleteLater()


def test_the_format_window_shows_the_layout_row_and_defaults_to_this_conversion(db_file, as_user) -> None:
    from activity.format_rules_window import FormatRulesWindow
    from bll.store import db

    as_user(_who())
    win = FormatRulesWindow("转 Excel · 订单", _ctx("order"), "")
    try:
        win.show()
        _app.processEvents()
        panel = win.panel
        panel.owner_tabs.buttons["mine"].click()
        _app.processEvents()
        panel.new_page()
        assert panel.layout_row.isVisible() and panel.layout_combo.isEnabled()
        assert panel.layout_combo.currentData() == "order", "新的一条缺省勾这一条转换的那一种"
        panel.title.setText("订单与明细共用的写法")
        panel.body.setPlainText("照合同那样写。")
        panel.layout_combo.set_value("order,detail")
        panel.save()
        conn = db.connect()
        try:
            row = conn.execute("SELECT layout, params_json FROM rule_versions WHERE title = ?",
                               ("订单与明细共用的写法",)).fetchone()
        finally:
            conn.close()
        assert row["layout"] == "order" and json.loads(row["params_json"]) == {"layouts": ["order", "detail"]}
        assert "订单与明细共用的写法" in [line.page.title for line in panel.lines if line.carried]
    finally:
        win.deleteLater()
