# -*- coding: utf-8 -*-
"""格式页「转换规则」小窗（2026-10-05，离屏）。

用户：「现在有一个问题是用户打开转换规则的时候不直观，最好在整理页面里面切换到了某一个功能以后打开规则就是一个
小窗口，只显示此功能相关的规则，比如切到了转excel里面的合同功能，那么窗口里就显示common和contract类的规则，
可以直接做维护」。拍板：有「审核确认」的人在这扇窗里存一条就生效；没有的照知识库那样存成待确认。

锁住的：
- `assemble.rules_for`（对外那一个判据）挑出来的、这一次真会带的那几条恒等于 `assemble` 挑的；拆判据之后
  `assemble` 挑规则与记命中词的结果和拆之前那份算法逐条一样（冻结了一份旧算法在这里比）；
- 小窗按「转成什么 + 第二个框那一条 + 框里有没有 CAD」列的就是装配会带的那几条：合同 = 各种单据 + 合同、
  框里有图纸再加图纸、订单不带合同的、订货明细**不带**各种单据（只带都适用、明细自己的、图纸那一族、客户专用；
  2026-10-05 用户拍板：「各种单据」讲的需方 / 项目名称 / 加工要求 / 提货方式明细表上没有）；
  不经过模型 / 不带规则的那几条只摆一句事实；这一条本身转不了的摆那一句原因；
- 小窗的分路（`_rules_scope`）和「确认转换」真走的分路（`_on_confirm`）逐条对得上（改分路时两边一起改）；
- 有「审核确认」的人存一条就确认、下一次装配就带上；没有的存成待确认、装配不带；版本那道闸照拦；
  存下的那一条不归这一条转换用的不当场确认；一格没改就点保存什么都不存；
- 列表上标「这一次带」的与「下一次会带 N 条」、与真装配三者一致（个人关掉盖住公司那一条时也一致）；
- 订货明细那条路（`ai_convert.to_table`）从此带规则（不带各种单据那几条）；
- 连不上公司库时摆本机快照、只能看；读库出错那一句只说一遍；
- 眼睛的整理小窗借着的那颗键开的是同一扇窗；窗里的确认框跟着格式页的测试开关走；
- 知识库那一页照旧（没有「哪一组」那一列，「用在哪」那个筛子还在）；窗上的字守铁律 5 / 12。
库是临时 SQLite，身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.probes_pages import carried_count, refresh_skills  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    """公司库换成这条用例自己的临时 SQLite（界面那几处 `db.connect()` 都连它）。"""
    from bll.store import db

    real = db.connect
    path = tmp_path / "rules.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real(path))
    return path


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture(autouse=True)
def _conflicts_inline(monkeypatch):
    """查冲突不起线程（模型是 mock 的，当场跑完）。"""
    from activity.knowledge_pages_panel import PagesPanel

    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)


def _rule(slug, title, *, layout="any", feature="format", status="confirmed", source="db", **kw):
    page_id = f"db:{slug}" if source == "db" else f"shipped:t/{slug}"
    return Page(slug=slug, title=title, body=f"{title}的正文", feature=feature, layout=layout, kind="rule",
                status=status, source=source, id=page_id, **kw)


def _window(scope, title="转 Excel · 加工承揽合同（附明细表）", none_said=""):
    from activity.format_rules_window import FormatRulesWindow

    return FormatRulesWindow(title, scope, none_said)


@pytest.fixture(autouse=True)
def _window_dialogs_off(monkeypatch):
    """小窗里删除 / 驳回的确认框：离屏不 exec（按没确认算）。每条用例结束复原类属性。"""
    from activity.format_rules_window import FormatRulesWindow

    monkeypatch.setattr(FormatRulesWindow, "_exec_dialogs", False)
    monkeypatch.setattr(FormatRulesWindow, "_confirm_dialogs", True)


def _ctx(layout="", drawing=False, **kw):
    from bll.knowledge.assemble import Context

    return Context(feature="format", layout=layout, drawing=drawing, **kw)


def _carried_ids(win) -> list:
    return [line.page.id for line in win.panel.lines if line.carried]


def _rule_row(conn, title: str):
    """规则中心里标题是这个的那一条：(状态, 适用, 版式)，眼前那一版（生效的优先）。没有回 None（2026-10-09）。"""
    return conn.execute("SELECT r.status, v.feature, v.layout FROM rules r JOIN rule_versions v"
                        " ON v.id = COALESCE(r.live_version_id, r.pending_version_id) WHERE v.title = ?",
                        (title,)).fetchone()


def _shown(ctx) -> list:
    """这一次会带、又摆在小窗里的那几条的编号：程序规则（随程序发的那几条，2026-10-12）照旧发给模型，但不摆、不数。"""
    from bll.knowledge.assemble import assemble
    from bll.knowledge.model import is_hard_rule

    return [p.id for p in assemble(ctx).rule_pages if not is_hard_rule(p)]


def _seed_company_copies() -> None:
    """把随程序发的那几条照抄成公司库里已确认的本厂规则（slug 前面加 co-）：程序规则 2026-10-12 起不摆了，
    空库上的小窗什么都不列，按「转成什么 + 版式 + 有没有图纸」分路的那几条用例要有东西可列才验得出来。"""
    from bll.knowledge.model import is_hard_rule
    from bll.knowledge.sources import load_shipped
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    files, _problems = load_shipped()
    conn = db.connect()
    try:
        for p in files:
            if is_hard_rule(p):
                insert_rule(conn, p.body, feature=p.feature, layout=p.layout, title=p.title, slug=f"co-{p.slug}",
                            priority=int(p.priority or 2))
    finally:
        conn.close()


# ---------------------------------------------------------------- 判据：rules_for 与 assemble 同一份

def _extra_pages():
    return [
        _rule("c1", "冠鲁专用", customer="山东冠鲁", layout="contract", priority=3),
        _rule("c2", "命中词规则", match_terms=("金昌达", "均质")),
        _rule("p1", "待确认的", status="pending", layout="forms"),
        _rule("h1", "关掉的", status="hidden", layout="contract"),
        _rule("a1", "都适用的", feature="any", layout="any"),
        _rule("s1", "对话阶段", feature="chat", stage="check"),
        _rule("d1", "单据种类", feature="check", doc_kind="contract"),
        _rule("o1", "别人的", owner="other"),
        _rule("i1", "收件规则：封胶", feature="inbox"),
        Page(slug="k1", title="知识页一", body="知识" * 50, feature="format", kind="doc", source="db", id="db:k1"),
        Page(slug="k2", title="客户档案", body="档案", feature="any", kind="profile", customer="山东冠鲁",
             source="db", id="db:k2", priority=3),
        Page(slug="r1", title="国标", body="条款", feature="any", kind="reference", source="db", id="db:r1"),
    ]


_CONTEXTS = (
    dict(feature="format", layout="contract"),
    dict(feature="format", layout="contract_flat", drawing=True),
    dict(feature="format", layout="order", text_probe="山东冠鲁 金昌达"),
    dict(feature="format", layout="statement_plain"),
    dict(feature="format", layout="detail", drawing=True),
    dict(feature="format", layout=""),
    dict(feature="format", layout="", drawing=True, text_probe="均质"),
    dict(feature="format", layout="drawing", drawing=True),
    dict(feature="chat", stage="check"),
    dict(feature="chat", mode="maintenance"),
    dict(feature="check", doc_kinds=("contract",), customers=("山东冠鲁",)),
    dict(feature="check", owner="sales"),
    dict(feature="scan"),
)


def _old_rule_pick(ctx, pages):
    """拆判据（2026-10-05）之前 `assemble` 挑规则那一段，原样冻结在这里：(规则编号的顺序, 命中词记账)。"""
    from bll.knowledge import assemble as A
    from bll.knowledge.model import has_step_in, is_inbox_page, is_rule

    owner = ctx.owner if ctx.owner is not None else ""
    probe = A._fold((ctx.text_probe or "")[:20000])                       # noqa: SLF001
    folded = {A._fold(c) for c in ctx.customers if str(c).strip()}       # noqa: SLF001
    rules, hits = [], {}
    for index, page in enumerate(pages):
        if page.status != "confirmed" or is_inbox_page(page) or page.kind == "reference":
            continue
        if page.owner and ctx.owner is not None and page.owner != owner:
            continue
        if page.feature not in ("any", ctx.feature):
            continue
        if not A._layout_ok(page, ctx) or not A._stage_ok(page, ctx):     # noqa: SLF001
            continue
        if page.doc_kind and page.doc_kind not in ctx.doc_kinds:
            continue
        if is_rule(page) and not has_step_in(page, ctx.layout):
            continue        # 2026-11-05：管合同的配置 / 加工要求规则在订货明细上没有那一步（同装配，`model.has_step_in`）
        hit, words = A._customer_hit(page, ctx, probe, folded)           # noqa: SLF001
        if not hit:
            continue
        if words:
            hits[page.id] = list(dict.fromkeys(words))
        if is_rule(page):
            rules.append((A._rule_rank(page), index, page.id))           # noqa: SLF001
    rules.sort(key=lambda t: (t[0], t[1]))
    return [r[2] for r in rules], hits


@every_row("ctx_kw", _CONTEXTS)
def test_rules_for_is_the_same_pick_as_assemble_and_assemble_did_not_change(ctx_kw) -> None:
    from bll.knowledge.assemble import Context, assemble, rules_for
    from bll.knowledge.sources import load_shipped

    shipped, problems = load_shipped()
    assert problems == []
    pages = shipped + _extra_pages()
    ctx = Context(**ctx_kw)
    got = assemble(ctx, pages=pages)
    lines = rules_for(ctx, pages)
    # 对外的判据挑出来、这一次真会带的那几条，就是装配挑的那几条（同一个顺序）
    assert [line.page.id for line in lines if line.carried] == got.rules
    assert [p.id for p in got.rule_pages] == got.rules
    # 拆判据之后，装配挑规则与记命中词和拆之前那份算法逐条一样
    old_rules, old_hits = _old_rule_pick(ctx, pages)
    assert got.rules == old_rules
    assert got.probe_hits == old_hits and list(got.probe_hits) == list(old_hits)
    # 不带的那几条也列着：待确认、已关掉的状态照实
    for line in lines:
        if line.page.status != "confirmed":
            assert not line.carried


def test_rules_for_groups_and_lists_pending_and_customer_rules() -> None:
    from bll.knowledge.assemble import rules_for

    pages = _extra_pages() + [_rule("f1", "各种单据的", layout="forms"),
                              _rule("ct", "合同的", layout="contract"),
                              _rule("dr", "图纸的", layout="drawing"),
                              _rule("or", "订单的", layout="order")]
    lines = rules_for(_ctx("contract", drawing=True), pages)
    by_id = {line.page.id: line for line in lines}
    assert by_id["db:a1"].group == "any" and by_id["db:f1"].group == "forms"
    assert by_id["db:ct"].group == "layout" and by_id["db:dr"].group == "drawing"
    # 2026-10-08 规则弃用客户：写着客户的老数据也不再是「客户专用」，照它的版式归组、照常带
    assert by_id["db:c1"].group == "layout" and by_id["db:c1"].carried and by_id["db:c1"].hits == ()
    assert by_id["db:p1"].page.status == "pending" and not by_id["db:p1"].carried
    assert by_id["db:h1"].page.status == "hidden" and not by_id["db:h1"].carried
    assert "db:or" not in by_id, "合同这一条转换不列订单的规则"
    assert "db:s1" not in by_id and "db:i1" not in by_id and "db:k1" not in by_id
    hit = {line.page.id: line for line in rules_for(_ctx("contract", text_probe="山东冠鲁来的单"), pages)}
    assert hit["db:c1"].carried and hit["db:c1"].hits == ()


def _layout_family():
    """每一种版式各一条已确认的规则（外加一条只对订货明细、点名客户的）。"""
    return [_rule("fam-any", "都适用的那条", layout="any"),
            _rule("fam-forms", "各种单据的那条", layout="forms"),
            _rule("fam-contract", "合同的那条", layout="contract"),
            _rule("fam-order", "订单的那条", layout="order"),
            _rule("fam-statement", "对账单的那条", layout="statement"),
            _rule("fam-detail", "明细的那条", layout="detail"),
            _rule("fam-drawing", "图纸的那条", layout="drawing"),
            _rule("fam-cust", "冠鲁明细专用", layout="detail", customer="山东冠鲁")]


def test_detail_carries_any_detail_drawing_and_customer_but_not_forms() -> None:
    """2026-10-05 用户拍板：订货明细**不带**「各种单据」那几条（讲的是需方 / 项目名称 / 加工要求 / 提货方式，
    明细表上没有这几格），只带「都适用」、明细自己的、原文来自 CAD 时图纸那一族、对得上的客户专用。
    判据在装配那一份（`assemble._layout_ok` 读 `model.DOC_LAYOUTS`），小窗走的 `rules_for` 与装配同一份；
    合同 / 订单 / 对账单照旧带各种单据。"""
    from bll.knowledge import versions
    from bll.knowledge.assemble import assemble, rules_for

    pages = _layout_family()

    def carried(ctx):
        lines = rules_for(ctx, pages)
        got = [line.page.title for line in lines if line.carried]
        assert got == [p.title for p in assemble(ctx, pages=pages).rule_pages]
        return got, {line.page.title for line in lines}

    got, listed = carried(_ctx("detail"))
    # 2026-10-08 规则弃用客户：写着客户的那条照它的版式（明细）带，原文提没提到都一样
    assert got == ["都适用的那条", "明细的那条", "冠鲁明细专用"]
    assert "各种单据的那条" not in listed, "订货明细连列都不列各种单据那几条（键就对不上）"
    got, _ = carried(_ctx("detail", drawing=True, text_probe="山东冠鲁的料单"))
    assert got == ["都适用的那条", "明细的那条", "冠鲁明细专用", "图纸的那条"]
    for layout, own in (("contract", "合同的那条"), ("contract_flat", "合同的那条"), ("order", "订单的那条"),
                        ("statement", "对账单的那条"), ("statement_plain", "对账单的那条")):
        got, _ = carried(_ctx(layout))
        assert got == ["都适用的那条", "各种单据的那条", own], layout
    # 版本组跟着同一份词表走：「各种单据」与「订货明细」两条从此碰不到一起
    forms, detail, contract = pages[1], pages[5], pages[2]
    assert not versions.scopes_meet(forms, detail)
    assert versions.scopes_meet(forms, contract)


def test_the_window_for_detail_lists_no_forms_rules(db_file, as_user) -> None:
    """格式页选「订货明细」开小窗：列的、标着会带的、「下一次会带 N 条」那一句，都不含「各种单据」那几条。"""
    from bll.rules import store
    from bll.store import db

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))
    conn = db.connect()
    try:
        for p in _layout_family():
            ok, said = store.add_page(conn, Page(slug=p.slug, title=p.title, body=p.body, feature="format",
                                                 layout=p.layout, kind="rule", status="confirmed",
                                                 customer=p.customer), updated_by="x")
            assert ok, said
    finally:
        conn.close()
    for layout, drawing, want in (("detail", False, {"都适用的那条", "明细的那条"}),
                                  ("detail", True, {"都适用的那条", "明细的那条", "图纸的那条"})):
        win = _window(_ctx(layout, drawing), title="转 Excel · 订货明细")
        _to_shared(win)                     # 打开时先摆「我自己」（2026-10-12），这几条是公司共享的
        try:
            titles = {line.page.title for line in win.panel.lines}
            carried = {line.page.title for line in win.panel.lines if line.carried}
            assert "各种单据的那条" not in titles and not any(p.layout == "forms" for p in win.panel.rows)
            assert want <= carried and "各种单据的那条" not in carried
            truth = _shown(_ctx(layout, drawing))
            assert sorted(_carried_ids(win)) == sorted(truth)
            assert f"下一次会带 {len(truth)} 条规则" in win.count.text()
        finally:
            win.deleteLater()


# ---------------------------------------------------------------- 格式页：按目标与版式开小窗

def _format_page(monkeypatch, kinds: dict, *, table: bool = False):
    from activity.format_activity import FormatActivity
    from bll.formats.sniff import Sniff

    page = FormatActivity()
    page._exec_dialogs = False                                           # noqa: SLF001
    paths = list(kinds)
    page._source_paths = paths                                           # noqa: SLF001
    page._source_path = paths[-1] if paths else ""                       # noqa: SLF001
    page._table_data = SimpleNamespace(rows=[1]) if table else None      # noqa: SLF001

    def fake(path):
        return Sniff(path=str(path), kind=kinds.get(str(path), "unknown")) if path else None

    monkeypatch.setattr(page, "_sniff_of", fake)
    monkeypatch.setattr(page, "_sniff_one", fake)
    return page


_PDF = {"合同.pdf": "pdf_text"}
_DWG = {"图.dwg": "drawing"}
_MIX = {"合同.pdf": "pdf_text", "图.dwg": "drawing"}

#: (目标, 第二个框, 框里放了什么, 期望的装配现场 (版式, 有没有图纸) 或 None)
_WITH_RULES = (
    ("xlsx", "contract", _PDF, ("contract", False)),
    ("xlsx", "contract_flat", _PDF, ("contract_flat", False)),
    ("xlsx", "contract", _DWG, ("contract", True)),
    ("xlsx", "contract", _MIX, ("contract", True)),
    ("xlsx", "order", _PDF, ("order", False)),
    ("xlsx", "statement", _PDF, ("statement", False)),
    ("xlsx", "detail", _PDF, ("detail", False)),
    ("pdf", "detail", {**_DWG, "b.pdf": "pdf_text"}, ("detail", True)),
    ("xlsx", "", _PDF, ("", False)),
    ("xlsx", "other", _DWG, ("", False)),
    ("text", "ai_xlsx", _DWG, ("", True)),
    ("xlsx", "contract", {}, ("contract", False)),
)


@pytest.mark.parametrize(("target", "option", "kinds", "want"), _WITH_RULES)
def test_the_window_lists_what_the_conversion_would_carry(monkeypatch, db_file, target, option, kinds,
                                                          want) -> None:
    _seed_company_copies()
    page = _format_page(monkeypatch, kinds)
    try:
        assert page.choose_target(target, option) == ""
        assert page._current_option() == option                          # noqa: SLF001
        page._open_rules()                                               # noqa: SLF001
        win = page.last_rules_window
        assert win is not None and win.panel is not None and win.none_label is None
        _to_shared(win)                     # 照抄出来的那几条是公司共享的（打开时先摆「我自己」）
        layout, drawing = want
        expect = _shown(_ctx(layout, drawing))
        assert sorted(_carried_ids(win)) == sorted(expect)
        assert not any(line.page.source == "shipped" for line in win.panel.lines), "程序规则不摆"
        assert carried_count(win) == len(expect)
        assert f"下一次会带 {len(expect)} 条规则" in win.count.text()
        groups = {line.group for line in win.panel.lines}
        heads = [win.panel.table.horizontalHeaderItem(c).text() for c in range(win.panel.table.columnCount())]
        assert heads[0] == "哪一组"
        if layout in ("contract", "contract_flat"):
            # 合同 = 管合同的那几条：2026-11-05 起随包里原先写「各种单据」的那几条也勾了订货明细，照抄出来的都是勾了几种的
            assert groups >= {"layout"}
            # 勾了几种版式的（2026-11-05 归类时挪进随包的那几条：合同、订单、订货明细）只要里面有合同就算
            from bll.knowledge.model import layout_set

            assert all(line.page.layout in ("any", "forms", "contract", "drawing")
                       or "contract" in (layout_set(line.page.layout) or ()) for line in win.panel.lines)
            assert any(win.panel.table.item(i, 0).text() == "加工承揽合同" for i in range(len(win.panel.rows)))
        if layout == "order":
            assert all(line.page.layout != "contract" for line in win.panel.lines), "订单不带合同的规则"
            assert "layout" in groups
        if layout == "detail":
            # 订货明细不带「各种单据」（2026-10-05 用户拍板）；随包的只有明细自己那一条（2026-10-14 加，备注只写这一片的事）
            # 与图纸那一族
            assert "forms" not in groups and groups <= {"drawing", "layout"}
        assert ("drawing" in groups) == drawing, "框里有 CAD 图纸才带图纸那一族"
        # 新加一条的缺省：适用 = 转格式，版式 = 这一条转换的版式（同族归一）
        win.panel.new_page()
        assert win.panel.feature.currentData() == "format"
        assert win.panel.layout_combo.currentData() == {"contract_flat": "contract", "": "any",
                                                        "other": "any"}.get(layout, layout)
        assert win.windowTitle().startswith(page._fmt_combo.currentText())     # noqa: SLF001
    finally:
        if getattr(page, "last_rules_window", None) is not None:
            page.last_rules_window.deleteLater()
        page.deleteLater()


#: (目标, 第二个框, 框里放了什么, 有没有料单表, 那一句)
_NO_RULES = (
    ("dxf", "underlay", {"a.png": "image"}, False, "_NO_MODEL_SAID"),
    ("image", "", {"a.pdf": "pdf_text"}, False, "_NO_MODEL_SAID"),
    ("pdf", "auto", _DWG, False, "_NO_MODEL_SAID"),
    ("text", "", _PDF, False, "_RAW_TEXT_SAID"),
    ("xlsx", "", _DWG, False, "_NO_MODEL_SAID"),
    ("xlsx", "glass_takeoff", _DWG, False, "_TAKEOFF_SAID"),
    ("xlsx", "", {"a.xls": "sheet"}, False, "_SHEET_SAID"),
    ("xlsx", "", {"a.png": "image"}, True, "_NO_MODEL_SAID"),
    ("xlsx", "detail", {"a.png": "image"}, True, "_NO_MODEL_SAID"),
    # 一份 Excel / CSV 交给「提取文字」的 qwen 整理：`to_document` 逐格照搬、不叫模型（2026-10-05 复核）
    ("text", "ai_txt", {"a.xls": "sheet"}, False, "_SHEET_SAID"),
    ("text", "ai_xlsx", {"a.csv": "csv"}, False, "_SHEET_SAID"),
    ("text", "ai_docx", {"a.xls": "sheet"}, False, "_SHEET_SAID"),
)


@pytest.mark.parametrize(("target", "option", "kinds", "table", "said"), _NO_RULES)
def test_zero_model_targets_say_so_in_one_line(monkeypatch, db_file, target, option, kinds, table, said) -> None:
    import activity.format_activity as fa

    page = _format_page(monkeypatch, kinds, table=table)
    try:
        assert page.choose_target(target, option) == ""
        page._open_rules()                                               # noqa: SLF001
        win = page.last_rules_window
        assert win.panel is None
        assert win.none_label.text() == getattr(fa, said)
    finally:
        page.last_rules_window.deleteLater()
        page.deleteLater()


@pytest.mark.parametrize(("target", "option"), [("text", "ai_txt"), ("text", "ai_xlsx"), ("xlsx", "")])
def test_one_excel_plus_notes_goes_to_the_model_so_rules_are_listed(monkeypatch, db_file, target, option) -> None:
    """一份 Excel / CSV + 框底下的临时信息：`read_contents` 并成几份、`to_document` 交给模型并带规则——
    窗里得照常列规则，不许说「逐格照搬」（2026-10-14 查缺补漏，2026-10-06 写文档时就记着没修）。"""
    import activity.format_activity as fa

    page = _format_page(monkeypatch, {"a.xls": "sheet"})
    try:
        page._src_box._notes.setPlainText("交货时间改成 10 月 30 日")         # noqa: SLF001
        assert page.choose_target(target, option) == ""
        page._open_rules()                                               # noqa: SLF001
        win = page.last_rules_window
        assert win.panel is not None, win.none_label.text()
        assert win.none_label is None or win.none_label.text() != fa._SHEET_SAID  # noqa: SLF001
        page.last_rules_window.deleteLater()
        page._src_box._notes.setPlainText("")                            # noqa: SLF001
        page._open_rules()                                               # noqa: SLF001
        assert page.last_rules_window.none_label.text() == fa._SHEET_SAID  # noqa: SLF001
    finally:
        page.last_rules_window.deleteLater()
        page.deleteLater()


def test_a_blocked_conversion_lists_no_rules_and_says_why(monkeypatch, db_file) -> None:
    """这一条本身转不了（CAD 图纸出不了 Word）：根本不会去问模型，窗里不列规则、不说「下一次会带 N 条」，
    摆的是「确认转换」那道闸 `_convert_blocked` 给的同一句原因（2026-10-05 复核）。"""
    page = _format_page(monkeypatch, _DWG)
    try:
        assert page.choose_target("docx") == ""
        blocked = page._convert_blocked("docx")                          # noqa: SLF001
        assert "CAD 图纸" in blocked
        page._open_rules()                                               # noqa: SLF001
        win = page.last_rules_window
        assert win.panel is None and win.count is None
        assert win.none_label.text() == blocked
    finally:
        page.last_rules_window.deleteLater()
        page.deleteLater()


def test_the_window_follows_the_pages_dialog_switch(monkeypatch, db_file) -> None:
    """窗里删除 / 驳回之前那扇确认框跟着格式页的测试开关走：离屏用例开的窗不会真去 exec（2026-10-05 复核：
    原先窗上的开关是写死的类属性，离屏开窗之后一点删除就卡住）。"""
    from activity.format_rules_window import FormatRulesWindow

    monkeypatch.setattr(FormatRulesWindow, "_exec_dialogs", True)
    page = _format_page(monkeypatch, _PDF)
    try:
        page.choose_target("xlsx", "contract")
        page._open_rules()                                               # noqa: SLF001
        assert page.last_rules_window._exec_dialogs is False             # noqa: SLF001
    finally:
        page.last_rules_window.deleteLater()
        page.deleteLater()


def _route_ctx(route, kinds, single):
    """「确认转换」真走的那条出口 → 那条出口装配规则时用的现场 (版式, 有没有图纸)；不带规则回 None。
    写的是各出口自己的口径：`_run_doc_plan` → `ai_form.fill_doc_form`（版式 + 图纸）、「其他」→ `custom_form`
    （只带「都适用」）、不指定 → `to_document`（Excel / CSV 一份时逐格照搬、不叫模型）、别的版式 → `to_table`。"""
    from bll.formats.any_export import DOC_LAYOUTS, export_content_as

    has_cad = any(k == "drawing" for k in kinds.values())
    kind, args = route
    if kind == "content":
        option = args[1]
        if option in DOC_LAYOUTS:
            return option, has_cad
        if option in ("outsource", "quote", "quote_word"):
            # 外协单（2026-11-23，`any_export._plan_outsource`）、报价单（2026-11-28，`_plan_quote`）照加工承揽合同那一条填
            return "contract", has_cad
        if option == "other":
            return "", False
        if not option:
            primary = list(kinds.values())[-1] if kinds else ""
            if primary in ("sheet", "csv") and single:
                return None
            return "", has_cad
        return option, has_cad
    if kind == "run" and args[0] is export_content_as:
        layout_key = args[1].get("layout_key", "")
        if not layout_key:
            # 不指定版式 → `to_document`：一份 Excel / CSV 第一步就逐格照搬，不叫模型
            primary = list(kinds.values())[-1] if kinds else ""
            if primary in ("sheet", "csv") and single:
                return None
        return layout_key, has_cad
    return None


_KIND_SETS = ({}, _PDF, {"a.pdf": "pdf_scan"}, {"a.png": "image"}, {"a.xls": "sheet"}, _DWG, _MIX,
              {"图1.dwg": "drawing", "图2.dxf": "drawing"})


def test_the_window_follows_the_same_route_as_confirm(monkeypatch, db_file) -> None:
    """小窗的分路（`_rules_scope`）和「确认转换」真走的分路（`_on_confirm`）逐条对得上：
    每一种目标 × 第二个框里摆得出来的每一条 × 框里的几种放法 × 有没有料单表，都核一遍。"""
    from bll.knowledge.assemble import Context

    checked = 0
    for kinds in _KIND_SETS:
        for table in (False, True):
            single = len(kinds) <= 1
            if table and not single:
                continue
            page = _format_page(monkeypatch, kinds, table=table)
            seen: list = []
            for name in ("_export_text", "_export_drawing", "_export_pdf_images", "_export_takeoff",
                         "_export_sheet_index", "_export_scan_with_layout", "_export_xlsx", "_export_pdf",
                         "_export_docx", "_export_dxf", "_export_underlay", "_export_sketch",
                         "_export_pdf_dxf", "_export_pdf_dxf_scaled"):
                monkeypatch.setattr(page, name, lambda *a, _n=name, **k: seen.append(("none", (_n,))))
            monkeypatch.setattr(page, "_export_content", lambda *a, **k: seen.append(("content", a)))
            monkeypatch.setattr(page, "_run_export", lambda fn, *a, **k: seen.append(("run", (fn, k))))
            monkeypatch.setattr(page, "_convert_blocked", lambda _t: "")
            monkeypatch.setattr(page, "_confirm_pdf_rotation", lambda _t: True)
            monkeypatch.setattr(page, "_ensure_reviewed", lambda *a, **k: True)
            try:
                for target in ("xlsx", "pdf", "docx", "dxf", "image", "text"):
                    if target in ("dxf", "image") and not single:
                        continue                 # 那两条一次只转一份，几份时「确认转换」本来就拦着
                    page.choose_target(target)
                    options = [o for o in page._options_for(target) if o[2]] or [("", "", True)]  # noqa: SLF001
                    for value, _text, _ok in options:
                        page.choose_target(target, value)
                        if page._current_option() != value:                    # noqa: SLF001
                            continue
                        seen.clear()
                        page._on_confirm()                                       # noqa: SLF001
                        assert len(seen) <= 1, (target, value, kinds, seen)
                        # 一条出口都没走到（转 DXF 却没有可用的做法）= 什么都不转，自然不带规则
                        want = _route_ctx(seen[0], kinds, single) if seen else None
                        _title, ctx, said = page._rules_scope()                  # noqa: SLF001
                        where = (target, value, kinds, table, seen[0][0] if seen else "")
                        if want is None:
                            assert ctx is None and said, where
                        else:
                            assert isinstance(ctx, Context) and (ctx.layout, ctx.drawing) == want, where
                        checked += 1
            finally:
                page.deleteLater()
    assert checked > 60


# ---------------------------------------------------------------- 在小窗里维护

def _to_mine(win) -> None:
    """点「我自己」那一栏（2026-10-12 收窄之后，小窗里只有这一栏能写规则）。"""
    win.panel.owner_tabs.buttons["mine"].click()
    _app.processEvents()


def _to_shared(win) -> None:
    """点「公司共享」那一栏（打开时先摆的是「我自己」，2026-10-12 用户「点开转换规则以后先显示我自己的规则」）。"""
    win.panel.owner_tabs.buttons["shared"].click()
    _app.processEvents()


def test_the_window_shows_only_the_switch_new_and_save(db_file, as_user) -> None:
    """2026-10-12 用户：「需要的功能只有以下：1. 切换公司共享和我自己的规则。2. 写新规则，如果是给自己。3. 确认选中、
    驳回选中、关掉选中、删除选中全在专门的ai规矩界面搞，这里不用。4. 在保存这一条右边不需要出现正在改。。。等等的提示」。
    看得见的键只剩「公司共享 / 我自己」、「新增一条」与「保存这一条」（2026-10-15 起「公司共享」那一栏也有：新加公司共享的
    规则）；表格只摆三列；没有检索、状态筛子、确认 / 驳回 / 关掉 / 删除、「正在改…」、二选一、历史版本、窗上的标题行与「关闭」键。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))      # 有权限的人也一样：维护在「AI 规矩」页签做
    win = _window(_ctx("contract"))
    try:
        win.show()
        _app.processEvents()
        panel = win.panel

        def shown_buttons() -> set:
            return {b.text() for b in win.findChildren(QPushButton) if b.isVisible() and b.text()}

        # 打开时先摆「我自己」（2026-10-12 用户「点开转换规则以后先显示我自己的规则」）
        assert panel.owner_tabs.current() == "mine" and panel.owner_filter.currentData() == "mine"
        assert shown_buttons() == {"公司共享", "我自己", "新增一条", "保存这一条"}
        assert not panel.editing.isVisible()
        _to_shared(win)
        assert shown_buttons() == {"公司共享", "我自己", "新增一条", "保存这一条"}
        for w in (panel.keyword, panel.status, panel.feature_filter, panel.owner_filter, panel.acts_box,
                  panel.confirm_btn, panel.reject_btn, panel.hide_btn, panel.delete_btn, panel.editing,
                  panel.history_btn, panel.conflict_box, panel.conflict_note, panel.keys_box, panel.workbench):
            assert not w.isVisible(), w.objectName() or type(w).__name__
        assert not any(lab.objectName() == "formatRulesTitle" for lab in win.findChildren(QLabel))
        head = panel.table.horizontalHeader()
        visible = [head.logicalIndex(at) for at in range(head.count()) if not head.isSectionHidden(head.logicalIndex(at))]
        assert [panel.table.horizontalHeaderItem(c).text() for c in visible] == ["哪一组", "状态", "标题"], \
            "只摆三列，标题在最后（撑满）"
        assert win.count.text().startswith("下一次会带 ")
        assert win.count.parentWidget() is panel, "那一句摆在面板最上面那一排，不另占一行"
        _to_mine(win)
        assert shown_buttons() == {"公司共享", "我自己", "新增一条", "保存这一条"}
        assert not panel.editing.isVisible()
    finally:
        win.deleteLater()


def test_without_a_login_the_window_opens_on_company_rules(db_file, as_user) -> None:
    """没登录（单机、或者凭证过期）：个人规则存不了，打开时摆公司共享，「我自己」那一栏里新增与保存都灰着；
    「公司共享」那一栏照样能新加一条（2026-10-15：单机模式没有登录这回事）。"""
    as_user(_who(username=""))
    _seed_company_copies()
    win = _window(_ctx("contract"))
    try:
        panel = win.panel
        assert panel.owner_tabs.current() == "shared" and panel.owner_filter.currentData() == "shared"
        assert panel.rows, "公司共享的照样列出来"
        assert panel.new_btn.isEnabled() and panel.save_btn.isEnabled() and not panel.save_btn.isHidden()
        _to_mine(win)
        assert not panel.new_btn.isEnabled() and panel.save_btn.isHidden()
    finally:
        win.deleteLater()


def test_the_window_shows_six_rules_and_six_body_lines(db_file, as_user) -> None:
    """「起码要一次能浏览六行规则和六行规则标题」：表格至少摆得下 6 行，正文至少摆得下 6 行——
    按 1366×768 的屏幕上这扇窗能拿到的大小（可用区 728 高、窗留 40 的边）量，两栏都量。"""
    from PySide6.QtCore import QEvent

    as_user(_who())
    win = _window(_ctx("contract"))
    try:
        win.resize(900, 688)
        win.show()
        _app.processEvents()
        for tab in ("shared", "mine"):
            win.panel.owner_tabs.buttons[tab].click()
            _app.processEvents()
            table, body = win.panel.table, win.panel.body
            rows = table.viewport().height() / table.verticalHeader().defaultSectionSize()
            assert rows >= 6, (tab, rows)
            doc = body.document().documentMargin() * 2
            lines = (body.viewport().height() - doc) / body.fontMetrics().lineSpacing()
            assert lines >= 6, (tab, lines)
        assert win.height() <= 728, "1366×768 的机器上放得下"
        # 换了字号（设置页改字号走的就是这一下）：重新量
        font = win.panel.body.font()
        font.setPointSizeF(font.pointSizeF() * 1.3)
        win.panel.body.setFont(font)
        _app.sendEvent(win.panel, QEvent(QEvent.Type.FontChange))
        _app.processEvents()
        body = win.panel.body
        assert body.minimumHeight() >= body.fontMetrics().lineSpacing() * 6
    finally:
        win.deleteLater()


def test_writing_my_own_rule_in_the_window_takes_effect_now(db_file, as_user) -> None:
    """在「我自己」那一栏新加一条：归我自己、不用审核、存了就生效，下一次转换就带上（没有任何权限的人也一样）；
    别的版式（订单）不带它。"""
    from bll.knowledge.assemble import assemble
    from bll.store import db

    as_user(_who())
    win = _window(_ctx("contract"))
    try:
        before = len(_shown(_ctx("contract")))
        _to_mine(win)
        panel = win.panel
        assert not panel.title.isReadOnly() and not panel.body.isReadOnly()
        panel.new_page()
        panel.title.setText("合同号照原件抄")
        panel.body.setPlainText("合同号一格照原件逐字抄，不补前缀。")
        panel.save()
        said = panel.hint.text()
        assert said.startswith("已记下「合同号照原件抄」") and "我自己的规则，直接生效" in said, said
        conn = db.connect()
        try:
            row = conn.execute("SELECT r.status, r.owner, v.feature, v.layout FROM rules r JOIN rule_versions v"
                               " ON v.id = r.live_version_id WHERE v.title = ?", ("合同号照原件抄",)).fetchone()
        finally:
            conn.close()
        assert tuple(row) == ("confirmed", "sales", "format", "contract")
        assert [p.title for p in panel.rows] == ["合同号照原件抄"], "「我自己」那一栏只列我自己的"
        got = assemble(_ctx("contract"))
        assert "合同号照原件抄" in [p.title for p in got.rule_pages]
        assert len(_shown(_ctx("contract"))) == before + 1 == carried_count(win)
        assert f"下一次会带 {before + 1} 条规则" in win.count.text()
        assert "合同号照原件抄" not in [p.title for p in assemble(_ctx("order")).rule_pages]
    finally:
        win.deleteLater()


def _versions_of(conn, title: str) -> tuple:
    """标题是这个的那一条规则：(状态, 生效那一版的正文, 等审那一版的正文)。"""
    row = conn.execute("SELECT r.status, lv.body AS live, pv.body AS pending FROM rules r"
                       " LEFT JOIN rule_versions lv ON lv.id = r.live_version_id"
                       " LEFT JOIN rule_versions pv ON pv.id = r.pending_version_id"
                       " WHERE COALESCE(lv.title, pv.title) = ?", (title,)).fetchone()
    return (row["status"], row["live"], row["pending"]) if row is not None else None


@pytest.mark.parametrize("review", [True, False], ids=["reviewer", "proposer"])
def test_company_rules_can_be_edited_in_the_window(db_file, as_user, review) -> None:
    """2026-10-17 用户：「盘查一下整理页面不能修改选中的转换规则的问题」——原先「公司共享」那一栏已有的规则选中了只读、
    没有保存键。现在选中一条就能改、能存：存是交一份这一条的改法；有「审核确认」的存了就生效、下一次转换带的就是改过的
    那一版，没有的存成待确认、生效的那一版不动。一格没改就点保存什么都不存；存完接着改照样存得上。
    确认、驳回、关掉、删除照旧不在小窗里（右键菜单也没有删除与关掉）。"""
    from bll.knowledge.assemble import assemble
    from bll.store import db

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT) if review else _who())
    _seed_company_copies()
    conn = db.connect()
    try:
        seeded = conn.execute("SELECT COUNT(*) FROM rule_versions").fetchone()[0]
    finally:
        conn.close()
    win = _window(_ctx("contract"))
    try:
        win.show()
        _app.processEvents()
        _to_shared(win)
        panel = win.panel
        assert panel.rows and all(not p.owner for p in panel.rows), "「公司共享」那一栏只列公司共享的"
        i = next(i for i, p in enumerate(panel.rows) if p.layout == "contract")
        target = panel.rows[i]
        panel.table.selectRow(i)
        panel.show_selected()
        assert panel.title.text() == target.title and panel.body.toPlainText() == target.body
        assert not panel.title.isReadOnly() and not panel.body.isReadOnly() and panel.save_btn.isVisible()
        panel.save()
        assert panel.hint.text() == f"「{target.title}」没有改动。"
        conn = db.connect()
        try:
            assert conn.execute("SELECT COUNT(*) FROM rule_versions").fetchone()[0] == seeded, "一格没改不存"
        finally:
            conn.close()

        first = target.body + "\n- 补一句。"
        panel.body.setPlainText(first)
        panel.save_btn.click()
        _app.processEvents()
        said = panel.hint.text()
        conn = db.connect()
        try:
            got = _versions_of(conn, target.title)
        finally:
            conn.close()
        carried = {p.title: p.body for p in assemble(_ctx("contract")).rule_pages}
        if review:
            assert got == ("confirmed", first, None), (got, said)
            assert carried[target.title] == first, "下一次转换带的是改过的那一版"
        else:
            assert got == ("confirmed", target.body, first), (got, said)
            assert "待确认" in said, said
            assert carried[target.title] == target.body, "确认之前生效的那一版不动"
        # 存完编辑区摆着的还是这一条，照样能接着改、接着存
        assert not panel.body.isReadOnly() and panel.save_btn.isVisible()
        second = first + "\n- 再补一句。"
        panel.body.setPlainText(second)
        panel.save_btn.click()
        _app.processEvents()
        conn = db.connect()
        try:
            got = _versions_of(conn, target.title)
        finally:
            conn.close()
        assert got == (("confirmed", second, None) if review else ("confirmed", target.body, second)), \
            (got, panel.hint.text())
        # 右键菜单里没有删除与关掉那几项
        assert panel._row_menu._on_delete is None and panel._row_menu._extra is None   # noqa: SLF001
    finally:
        win.deleteLater()


def test_program_rules_stay_read_only_in_the_window(db_file, as_user) -> None:
    """程序执行的规则（标题与正文由程序按参数写）在小窗里两栏都只能看：改了存的时候也会被程序写回去。"""
    import json

    from bll.store import db
    from tests.rules_fixtures import insert_rule

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))
    grind = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
    conn = db.connect()
    try:
        insert_rule(conn, "程序写的正文", feature="format", layout="contract", title="磨边（本厂缺省）",
                    slug="prog-grind", enforce="program", type_code="when_missing", params_json=json.dumps(grind))
        insert_rule(conn, "程序写的正文", feature="format", layout="contract", title="我的磨边缺省",
                    slug="prog-mine", owner="sales", enforce="program", type_code="when_missing",
                    params_json=json.dumps(grind))
    finally:
        conn.close()
    win = _window(_ctx("contract"))
    try:
        win.show()
        _app.processEvents()
        for tab, slug in (("shared", "prog-grind"), ("mine", "prog-mine")):
            win.panel.owner_tabs.buttons[tab].click()
            _app.processEvents()
            panel = win.panel
            i = next(i for i, p in enumerate(panel.rows) if p.slug == slug)
            panel.table.selectRow(i)
            panel.show_selected()
            assert panel.title.isReadOnly() and panel.body.isReadOnly() and not panel.save_btn.isVisible(), tab
            panel.save()
            assert panel.hint.text() == "这一条在这里改不了。", tab
    finally:
        win.deleteLater()


@pytest.mark.parametrize("review", [True, False], ids=["reviewer", "proposer"])
def test_adding_a_company_rule_in_the_window(db_file, as_user, review) -> None:
    """2026-10-15 用户：「转换规则的小弹窗里面需要可以新增公司共享规则，现在文本框虽然在，但是没有新增按键，没法往空框里
    写东西」。在「公司共享」那一栏点「新增一条」写一条：归公司（归属空着）、用在这一条转换（转格式 + 合同）；
    有「审核确认」的存了就生效、下一次转换就带上，没有的存成待确认、这一次不带。存完那一条照样能接着改
    （2026-10-17，原先存完就只能看）。"""
    from bll.knowledge.assemble import assemble
    from bll.store import db

    title = "需方照红章写全称"
    as_user(_who(caps.KB_REVIEW) if review else _who())
    win = _window(_ctx("contract"))
    try:
        win.show()
        _app.processEvents()
        _to_shared(win)
        panel = win.panel
        assert panel.new_btn.isVisible() and panel.new_btn.isEnabled()
        panel.new_btn.click()
        _app.processEvents()
        assert not panel.title.isReadOnly() and not panel.body.isReadOnly() and panel.save_btn.isVisible()
        panel.title.setText(title)
        panel.body.setPlainText("需方一格照红章上的字样写公司全称。")
        panel.save_btn.click()
        _app.processEvents()
        said = panel.hint.text()
        conn = db.connect()
        try:
            row = conn.execute("SELECT r.status, r.owner, v.feature, v.layout FROM rules r JOIN rule_versions v"
                               " ON v.id = COALESCE(r.live_version_id, r.pending_version_id) WHERE v.title = ?",
                               (title,)).fetchone()
        finally:
            conn.close()
        assert row is not None, said
        assert (row[1] or "", row[2], row[3]) == ("", "format", "contract"), (tuple(row), said)
        carried = [p.title for p in assemble(_ctx("contract")).rule_pages]
        if review:
            assert row[0] == "confirmed", said
            assert title in carried
        else:
            assert row[0] == "pending", said
            assert "待确认" in said, said
            assert title not in carried
        assert title in [p.title for p in panel.rows], "存下的这一条列在「公司共享」那一栏"
        assert all(not p.owner for p in panel.rows)
        # 存下的这一条编辑区还摆着、照样能改（2026-10-17）；一格没改就点保存什么都不存
        assert not panel.title.isReadOnly() and not panel.body.isReadOnly() and panel.save_btn.isVisible()
        panel.save()
        assert panel.hint.text() == f"「{title}」没有改动。"
        # 再点「新增一条」又能写下一条
        panel.new_btn.click()
        _app.processEvents()
        assert not panel.body.isReadOnly() and panel.save_btn.isVisible()
    finally:
        win.deleteLater()


def test_saving_my_untouched_rule_stores_nothing(db_file, as_user) -> None:
    """「我自己」那一栏选中自己的一条、一格没改就点保存：什么都不存（2026-10-05 复核那一条照旧）；改了一个字就照常存、照常生效。"""
    from bll.rules import store
    from bll.store import db

    as_user(_who())
    conn = db.connect()
    try:
        ok, said = store.add_page(conn, Page(slug="mine-1", title="我的合同规则", body="原来的写法。", feature="format",
                                             layout="contract", kind="rule", status="pending", owner="sales"),
                                  updated_by="sales")
        assert ok, said
    finally:
        conn.close()
    win = _window(_ctx("contract"))
    try:
        _to_mine(win)
        panel = win.panel
        i = next(i for i, p in enumerate(panel.rows) if p.title == "我的合同规则")
        panel.table.selectRow(i)
        panel.show_selected()
        assert not panel.body.isReadOnly() and not panel.save_btn.isHidden()
        panel.save()
        assert panel.hint.text() == "「我的合同规则」没有改动。"
        conn = db.connect()
        try:
            assert conn.execute("SELECT COUNT(*) FROM rule_versions").fetchone()[0] == 1
        finally:
            conn.close()
        panel.body.setPlainText("原来的写法。\n- 补一句。")
        panel.save()
        assert panel.hint.text().startswith("已记下「我的合同规则」"), panel.hint.text()
        conn = db.connect()
        try:
            assert _rule_row(conn, "我的合同规则")[0] == "confirmed"
            assert conn.execute("SELECT COUNT(*) FROM rule_versions").fetchone()[0] == 2
        finally:
            conn.close()
    finally:
        win.deleteLater()


def test_offline_the_window_shows_the_local_snapshot_read_only(monkeypatch, as_user) -> None:
    from bll.knowledge import snapshot
    from bll.store import db

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))
    snapshot.write([_rule("snap-1", "快照里的合同规则", layout="contract", db_id=5)])

    def refuse(*_a, **_k):
        raise OSError("连不上公司库")

    monkeypatch.setattr(db, "connect", refuse)
    win = _window(_ctx("contract"))
    try:
        panel = win.panel
        assert panel.offline
        assert panel.save_btn.isHidden(), "「我自己」那一栏连不上公司库时也改不了"
        _to_shared(win)
        assert "快照里的合同规则" in [p.title for p in panel.rows]
        assert not panel.save_btn.isEnabled() and not panel.new_btn.isEnabled()
        assert not panel.confirm_btn.isEnabled() and not panel.delete_btn.isEnabled()
        said = panel.hint.text()
        assert "连不上公司库" in said and "本机" in said and "改不了" in said, said
        # 那一句「会带几条」照的正是转格式那条路读的东西（文件 + 快照）

        assert carried_count(win) == len(_shown(_ctx("contract")))
    finally:
        win.deleteLater()


def test_the_list_agrees_with_the_count_when_a_personal_hide_covers_a_company_rule(db_file, as_user) -> None:
    """公司已确认一条盖住随包「各种单据」的第一条，这个人自己又把同名的关掉了：装配不带公司那一条（个人关掉连同名的
    公司那条也关掉，`sources.merge`）。列表上标「这一次带」的、「下一次会带 N 条」那一句、真装配，三者一致
    （2026-10-05 复核：原先列表自己仿了一份合页，公司那一条在列表上写着会带）。"""
    from bll.knowledge.assemble import assemble, rules_for
    from bll.knowledge.sources import load_pages
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))
    from bll.knowledge.model import layout_set

    # 随包里原先写「各种单据」的那几条 2026-11-05 起写的是「合同、订单、对账单、订货明细」
    first = next(line.page for line in rules_for(_ctx("contract"))
                 if line.page.source == "shipped" and "order" in (layout_set(line.page.layout) or ()))
    conn = db.connect()
    try:
        for owner, title, status in (("", "公司改的各种单据", "confirmed"), ("sales", "我关掉", "hidden")):
            insert_rule(conn, "正文", status=status, feature="format", layout="forms", owner=owner, title=title,
                        slug=first.slug)
    finally:
        conn.close()
    win = _window(_ctx("contract"))
    try:
        _to_shared(win)                     # 打开时先摆「我自己」；公司那一条在「公司共享」那一栏
        conn = db.connect()
        try:
            pages, _status = load_pages(conn, owner="sales")
        finally:
            conn.close()
        truth = [p.id for p in assemble(_ctx("contract", owner="sales"), pages=pages).rule_pages
                 if p.source != "shipped"]
        assert sorted(_carried_ids(win)) == sorted(truth)
        assert carried_count(win) == len(truth)
        assert f"下一次会带 {len(truth)} 条规则" in win.count.text()
        company = next(i for i, line in enumerate(win.panel.lines) if line.page.title == "公司改的各种单据")
        assert not win.panel.lines[company].carried
        assert "这一次不带" in win.panel.table.item(company, 0).text()
    finally:
        win.deleteLater()


def test_a_db_read_error_is_said_once(db_file, as_user, monkeypatch) -> None:
    """读公司库出错（表没建）：列表那一句和刷快照那一句是同一句，提示条上只说一遍（2026-10-05 复核；
    2026-10-09 起小窗读的是规则中心）。"""
    from bll.rules import store

    as_user(_who(caps.KB_REVIEW, caps.RULES_EDIT))
    monkeypatch.setattr(store, "list_pages", lambda *a, **k: ([], store.MISSING_SAID))
    monkeypatch.setattr(store, "live_pages", lambda *a, **k: ([], store.MISSING_SAID))
    win = _window(_ctx("contract"))
    try:
        assert win.panel.hint.text().count(store.MISSING_SAID) == 1, win.panel.hint.text()
    finally:
        win.deleteLater()


# ---------------------------------------------------------------- 订货明细从此带规则

def test_the_detail_path_now_carries_the_rules(tmp_path, monkeypatch) -> None:
    """订货明细（`any_export._organize` → `ai_convert.to_table`）原先一次都不经过装配；2026-10-05 接上，
    同日用户拍板**不带「各种单据」那几条**：只带都适用、明细自己的、图纸那一族（原文来自 CAD 时）。"""
    from bll.formats import ai_convert, any_export
    from bll.knowledge import snapshot
    from bll.knowledge.assemble import RULES_HEAD_HARD, assemble

    src = tmp_path / "明细.txt"
    src.write_text("编号 高度 宽度 数量\nA1 1000 500 2\n", encoding="utf-8")
    seen: list = []

    def fake(prompt, **_k):
        seen.append(prompt)
        return {"headers": ["编号"], "rows": [["A1"]], "note": "假的"}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake)
    # 公司库里每种版式各一条（转格式读的是本机快照）
    snapshot.write([_rule(p.slug, p.title, layout=p.layout, db_id=i + 1)
                    for i, p in enumerate(_layout_family()) if not p.customer])
    path, _said = any_export.export_content_as(src, fmt="xlsx", layout_key="detail",
                                               out_path=tmp_path / "明细.xlsx")
    assert path and seen
    want = assemble(_ctx("detail"))
    assert [p.title for p in want.rule_pages if p.source != "shipped"] == ["都适用的那条", "明细的那条"]
    # 随包的：2026-11-05 起管合同的那几条也管订货明细（用户「把所有适用于合同的规则都适用于大合同、订单、订货明细」），
    # 标题带「配置」「加工要求」的那三条在订货明细上没有那一步、不带（`model.has_step_in`）；
    # 加上明细自己那一条与归类时从公司库挪进随包的那四条
    assert [p.slug for p in want.rule_pages if p.source == "shipped"] == [
        "fmt-customer-vs-project", "fmt-customer-on-stamp", "fmt-date-style", "fmt-delivery-mode", "fmt-delivery-date",
        "fmt-contract-header", "fmt-contract-money-copy", "fmt-detail-remarks", "不写入合同的玻璃",
        "比对组-玻璃肋也要做", "jx-chat-unit-price", "比对组-改过的单子与手写记号"]
    assert RULES_HEAD_HARD in seen[-1]          # 带着随包那条明细规则（程序规则）时是这一版抬头
    for p in want.rule_pages:
        assert f"【{p.title}】" in seen[-1]
    for gone in ("各种单据的那条", "合同的那条", "图纸的那条"):
        assert f"【{gone}】" not in seen[-1], gone
    # 随包的「各种单据」七条也一条都没进来
    shipped_forms = [p.title for p in assemble(_ctx("contract")).rule_pages if p.layout == "forms"]
    assert shipped_forms and not any(f"【{t}】" in seen[-1] for t in shipped_forms)
    # 原文来自 CAD 图纸时图纸那一族也带（随包的五条 + 库里那一条），各种单据照旧不带
    monkeypatch.setattr(ai_convert, "from_drawing", lambda _c: True)
    seen.clear()
    any_export.export_content_as(src, fmt="xlsx", layout_key="detail", out_path=tmp_path / "明细2.xlsx")
    drawing = assemble(_ctx("detail", drawing=True))
    from bll.knowledge.model import layout_set

    # 勾了几种版式的（2026-11-05 挪进随包的那几条）里面有订货明细就算
    assert {("detail" if "detail" in (layout_set(p.layout) or ()) and p.layout not in ("any", "drawing") else p.layout)
            for p in drawing.rule_pages} == {"any", "detail", "drawing"}
    assert len(drawing.rules) > len(want.rules)
    for p in drawing.rule_pages:
        assert f"【{p.title}】" in seen[-1]
    assert not any(f"【{t}】" in seen[-1] for t in shipped_forms + ["各种单据的那条"])


def test_the_detail_prompt_is_unchanged_when_only_forms_rules_exist(tmp_path, monkeypatch) -> None:
    """只有随包规则（各种单据 / 合同 / 订单 / 对账单 / 图纸）时，非图纸的订货明细一条都挑不到：提示词与接上装配
    之前逐字相同，不出现规则那一段（2026-10-05：明细不带「各种单据」）。"""
    from bll.formats import ai_convert, any_export
    from bll.knowledge.assemble import RULES_HEAD

    src = tmp_path / "明细.txt"
    src.write_text("编号 高度 宽度 数量\nA1 1000 500 2\n", encoding="utf-8")
    seen: list = []
    monkeypatch.setattr(ai_convert, "_ask_text",
                        lambda prompt, **_k: (seen.append(prompt) or
                                              ({"headers": ["编号"], "rows": [["A1"]], "note": "假的"}, "")))
    path, _said = any_export.export_content_as(src, fmt="xlsx", layout_key="detail",
                                               out_path=tmp_path / "明细.xlsx")
    assert path and seen and RULES_HEAD not in seen[-1]


def test_to_document_scan_and_image_branches_carry_the_rules_too(monkeypatch) -> None:
    """不指定版式那条（`to_document`）原先只有文字那一支带规则，整份 PDF 直发与看图那两支不带——小窗说
    「下一次会带 N 条」对扫描件就成了假话。现在三支都带（2026-10-05）。"""
    from bll.formats import ai_convert
    from bll.formats.content import Content
    from bll.knowledge import snapshot

    snapshot.write([_rule("any-1", "所有单据都要写全称", layout="any", db_id=9)])
    asked: list = []

    def fake_text(prompt, **_k):
        asked.append(prompt)
        return {"doc_type": "合同", "fields": [{"name": "合同号", "value": "X"}]}, ""

    def fake_vision(prompt, _images, **_k):
        asked.append(prompt)
        return {"doc_type": "合同", "fields": [{"name": "合同号", "value": "X"}]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake_text)
    monkeypatch.setattr(ai_convert, "_ask_vision", fake_vision)
    monkeypatch.setattr(ai_convert, "transcribe_first", lambda c, **_k: (c, ""))
    scan = Content(path="扫描.pdf", kind="pdf_scan", fmt="pdf_scan", ok=True, raw_pdf=("扫描.pdf", b"%PDF-1.4"))
    photo = Content(path="照片.png", kind="image", fmt="image", ok=True, images=[b"\x89PNG"])
    for content in (scan, photo):
        asked.clear()
        doc = ai_convert.to_document(content)
        assert doc.ok and asked and "【所有单据都要写全称】" in asked[-1], content.kind


# ---------------------------------------------------------------- 眼睛的整理小窗借着那颗键

def test_the_eye_docks_borrowed_rules_button_opens_the_same_window(db_file) -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        page = win._pages["format"]                                       # noqa: SLF001
        page._exec_dialogs = False                                        # noqa: SLF001
        page.choose_target("xlsx", "contract")
        win._dock.open_for("format", win._eye)                            # noqa: SLF001
        _app.processEvents()
        assert page.dialog_host is not None
        page._rules_btn.click()                                           # noqa: SLF001
        dlg = page.last_rules_window
        assert dlg is not None and dlg.parentWidget() is page.dialog_host
        assert sorted(_carried_ids(dlg)) == sorted(_shown(_ctx("contract")))
        dlg.deleteLater()
        win._dock.close_dock()                                            # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------- 知识库那一页照旧；窗上的字

def test_the_knowledge_page_panel_is_unchanged(db_file) -> None:
    from activity.dict_activity import DictActivity

    page = DictActivity()
    try:
        refresh_skills(page)
        panel = page._rules                                               # noqa: SLF001
        assert panel.scope is None and panel.lines == []
        heads = [panel.table.horizontalHeaderItem(c).text() for c in range(panel.table.columnCount())]
        assert heads[0] == "编号" and "哪一组" not in heads
        assert not panel.feature_filter.isHidden() and not panel.import_btn.isHidden()
        assert panel.feature.currentData() == "any", "新加一条的缺省照旧是都适用"
    finally:
        page.deleteLater()


@pytest.mark.parametrize("which", ["list", "none"])
def test_the_window_text_is_plain_and_carries_no_hints(db_file, which) -> None:
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _offenders, _visible_texts

    if which == "list":
        win = _window(_ctx("contract", drawing=True))
    else:
        import activity.format_activity as fa

        win = _window(None, title="转 DXF · 描图底", none_said=fa._NO_MODEL_SAID)  # noqa: SLF001
    try:
        found = _visible_texts(win)
        found.append(("窗口标题", win.windowTitle()))
        assert any(text for _w, text in found)
        assert not _offenders(found)
        assert not runtime_offenders(win, "FormatRulesWindow")
    finally:
        win.deleteLater()
