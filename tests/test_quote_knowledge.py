"""公司知识配套「报价」（2026-10-22）：「适用」多一档报价；报价页「相关知识」摆出来、明言AI 的报价试算交给模型。

用户原话：「当报价功能出现的时候，公司知识需要有配套的改进，有些文档会标记成适用于报价功能，然后被调用」；
追问怎么调用，选了「报价页上摆出来」「明言AI 报价时带上」——**不进算钱那一步**。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.knowledge.model import (FEATURE_ZH, QUOTE_FEATURE, QUOTE_STAGE, Page, is_quote_page,  # noqa: E402
                                 normalize, validate_keys)
from bll.quote import knowledge  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


def _page(title, body="正文", **kw) -> Page:
    kw.setdefault("feature", QUOTE_FEATURE)
    kw.setdefault("stage", QUOTE_STAGE)
    return Page(slug=title, title=title, body=body, id=f"db:{title}", **kw)


# ================================================================ 词表与钉阶段

def test_quote_is_a_feature_and_pins_its_stage_and_layout():
    assert FEATURE_ZH[QUOTE_FEATURE] == "报价"
    page = normalize(Page(slug="s", title="起步价", body="不足 2 ㎡ 按 2 ㎡", feature="quote",
                          stage="global", layout="contract"))
    assert page.stage == QUOTE_STAGE and page.layout == "any", "标了报价的阶段钉成报价、版式定在都适用"
    assert validate_keys(page) == []


def test_rules_memory_and_samples_cannot_be_marked_quote():
    for kind in ("rule", "memory", "sample"):
        page = normalize(Page(slug="s", title="t", body="b", feature="quote", kind=kind, owner="me"))
        assert any("只能是公司知识" in b for b in validate_keys(page)), kind


def test_old_editor_coercion_still_counts_and_carries_nowhere_else():
    """老版编辑器把「适用」退回都适用、阶段原样留着：报价这边照样认，转格式 / 核对 / 识图 / 对话（非报价阶段）都带不上。"""
    from bll.knowledge.assemble import Context, assemble

    coerced = _page("运费口径", feature="any")          # 都适用 + 报价阶段
    assert is_quote_page(coerced)
    for feature in ("format", "check", "scan"):
        got = assemble(Context(feature=feature), pages=[coerced])
        assert got.pages == [], feature
    assert assemble(Context(feature="chat", stage="global"), pages=[coerced]).pages == []
    native = _page("付款方式")                          # 适用 = 报价
    for feature in ("chat", "format", "check", "scan"):
        assert assemble(Context(feature=feature), pages=[native]).pages == [], feature


# ================================================================ 挑页

def test_pick_takes_only_confirmed_quote_pages_and_customer_ones_first():
    pages = [
        _page("通用起步价"),
        _page("都适用的普通页", feature="any", stage="global"),
        _page("还没确认的", status="pending"),
        _page("规则", kind="rule"),
        _page("示例幕墙的运费", customer="示例幕墙工程"),
        _page("别家的运费", customer="别的客户"),
        _page("超白玻璃加价说明", match_terms=("超白",)),
        _page("国标全文", kind="reference"),
    ]
    got = [p.title for p in knowledge.pick(pages, customer="示例幕墙工程", probe="10mm超白钢化")]
    assert got[:2] == ["示例幕墙的运费", "超白玻璃加价说明"], "这家客户 / 对得上的排前"
    assert set(got) == {"示例幕墙的运费", "超白玻璃加价说明", "通用起步价", "国标全文"}
    assert "超白玻璃加价说明" not in [p.title for p in knowledge.pick(pages, customer="示例幕墙工程", probe="6钢")]


def test_someone_elses_personal_page_is_not_picked():
    pages = [_page("我的口径", owner="me"), _page("他的口径", owner="him"), _page("公司的")]
    got = [p.title for p in knowledge.pick(pages, owner="me")]
    assert got == ["我的口径", "公司的"]


def test_for_model_skips_reference_and_names_what_did_not_fit():
    pages = [_page("国标全文", body="字" * 50, kind="reference"),
             _page("起步价", body="不足 2 ㎡ 按 2 ㎡ 计。", priority=2),
             _page("很长的一页", body="长" * 5000, priority=1)]
    got = knowledge.QuoteKnowledge(pages=knowledge.pick(pages))
    text = knowledge.for_model(got, cfg={"budget_chars": {"quote": 300}})
    assert text.startswith(knowledge.MODEL_HEAD)
    assert "起步价" in text and "国标全文" not in text
    assert "没带上的几页：很长的一页" in text
    assert knowledge.for_model(knowledge.QuoteKnowledge()) == ""


# ================================================================ 公司库里的页 → 明言AI 报价试算

@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "kb.db"))
    yield c
    c.close()


def _add(conn, page: Page) -> None:
    from bll.knowledge import store

    ok, said = store.add_page(conn, normalize(page))
    assert ok, said


def _seed_order(conn, customer="示例幕墙工程") -> int:
    oid = int(conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT001', ?)", (customer,)).lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id) VALUES(?)", (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                 " VALUES(?, '1-1', '6厚钢化', 1000, 2000, 2)", (ml,))
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.commit()
    return oid


def test_quote_preview_hands_the_quote_pages_to_the_model(conn, monkeypatch):
    import bll.auth.service as svc
    from bll.ai import biz_tools as bt

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: True)
    _seed_order(conn)
    out = json.loads(bt.quote_preview(conn, {"order_no": "HT001"}))
    assert "本厂报价知识" not in out, "没有标报价的页就不接"
    _add(conn, Page(slug="yf", title="运费口径", body="运费另计，按车次报。", feature="quote"))
    _add(conn, Page(slug="bj", title="别家的起步价", body="按 3 ㎡ 起。", feature="quote", customer="别的客户"))
    _add(conn, Page(slug="pt", title="都适用的普通页", body="与报价无关。"))
    out = json.loads(bt.quote_preview(conn, {"order_no": "HT001"}))
    kb = out["本厂报价知识"]
    assert kb.startswith(knowledge.MODEL_HEAD) and "运费另计，按车次报。" in kb
    assert "别家的起步价" not in kb and "都适用的普通页" not in kb
    assert out["合计金额元"] == "512", "知识只交给模型说口径，算出来的钱一分不动"


def test_load_reads_the_company_pages(conn):
    _add(conn, Page(slug="yf", title="运费口径", body="运费另计。", feature="quote"))
    got = knowledge.load(conn, customer="示例幕墙工程", probe="")
    assert [p.title for p in got.pages] == ["运费口径"]
    assert got.pages[0].stage == QUOTE_STAGE


# ================================================================ 报价页「相关知识」

def test_the_quote_page_shows_the_related_pages(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from bll.quote import service

    QApplication.instance() or QApplication([])
    path = str(tmp_path / "ui.db")
    real = db_mod.connect
    c = real(path)
    oid = _seed_order(c)
    c.close()
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(service, "current_role", lambda: "pro")

    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page.apply_params({"order_id": oid, "focus": "quote"})
    wb = page._workbench                                                   # noqa: SLF001
    tab = wb._center_tabs.buttons["knowledge"]                             # noqa: SLF001
    assert tab.text() == "相关知识" and wb._kb_split.isHidden()           # noqa: SLF001
    assert wb._kb_empty.text() == "没有用在报价上的公司知识。"             # noqa: SLF001

    c = real(path)
    _add(c, Page(slug="yf", title="运费口径", body="运费另计，按车次报。", feature="quote"))
    _add(c, Page(slug="kh", title="这家的付款", body="款到发货。", feature="quote", customer="示例幕墙工程"))
    c.close()
    page.apply_params({"order_id": oid, "focus": "quote"})
    assert tab.text() == "相关知识（2）"
    assert wb._kb_list.item(0).text() == "这家的付款（这家客户）"            # noqa: SLF001
    assert wb._kb_body.toPlainText() == "款到发货。"                       # noqa: SLF001
    wb._kb_list.setCurrentRow(1)                                           # noqa: SLF001
    assert wb._kb_body.toPlainText() == "运费另计，按车次报。"             # noqa: SLF001
    wb._center_tabs.set_current("knowledge")                               # noqa: SLF001
    wb._show_center("knowledge")                                           # noqa: SLF001
    assert wb._center.currentWidget() is wb._knowledge                     # noqa: SLF001
    assert wb.doc.overrides == {} and wb._total.text() == "512.00 元", "相关知识不动任何一块钱"  # noqa: SLF001
    wb.shutdown()


# ================================================================ 编辑器

def test_editor_offers_quote_only_on_the_knowledge_tab_and_locks_the_stage(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import _pick
    from bll.store import db

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    page = DictActivity()
    page._exec_dialogs = False                                             # noqa: SLF001
    page._confirm_dialogs = False                                          # noqa: SLF001
    pages, rules = page._pages, page._rules                                # noqa: SLF001
    assert pages.feature.findData(QUOTE_FEATURE) >= 0 and pages.feature_filter.findData(QUOTE_FEATURE) >= 0
    assert rules.feature.findData(QUOTE_FEATURE) == -1 and rules.feature_filter.findData(QUOTE_FEATURE) == -1
    pages.new_page()
    pages.title.setText("运费口径")
    pages.body.setPlainText("运费另计，按车次报。")
    _pick(pages.feature, QUOTE_FEATURE)
    assert pages.stage.currentData() == QUOTE_STAGE and not pages.stage.isEnabled()
    _pick(pages.feature, "chat")
    assert pages.stage.isEnabled()
    _pick(pages.feature, QUOTE_FEATURE)
    pages.save()
    from bll.knowledge import store

    c = db.connect()
    try:
        row = next(p for p in store.list_pages(c)[0] if p.title == "运费口径")
    finally:
        c.close()
    assert row.feature == QUOTE_FEATURE and row.stage == QUOTE_STAGE
