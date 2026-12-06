# -*- coding: utf-8 -*-
"""「价目表维护」的入口与接线（离屏，2026-12-06）：报价页「价目表」那一段页头的「AI 维护」、明言AI 常用工具栏
「价目表维护」、外壳把两边接起来、明言AI 改了价之后左边那张表跟着重读。

用户：「现在条目太多，需要有搜索条目的功能，更好的是配ai助手专门帮忙维护。」做法照「知识库维护」那一套
（`tests/test_kb_maintain_offscreen.py`），判据在 `bll/ai/work_modes.price_maintain_allowed`（岗位用得了价目表 + 有「维护价格」，
**判不出按没有**——价钱那一边一律 fail closed）。

钉住的口径：
- 常用工具栏多一样「价目表维护」，键上只有名字（铁律 12）；点了开一个「价目表维护」模式的新对话、**不替人发话**、
  对话名是当天日期；对话框里有没发的半句时不开始、说原因；没有「维护价格」的人不摆、硬调照实说一句；
- 报价页页头「AI 维护」只在「价目表」那一段、这个人用得了价目表维护与明言AI 时露着；点了请壳层开始，
  没有壳层时把原因写在这一页的结果行上、什么都不开；这一页的最小宽度不因它超过工作区下限；
- 环境快照：人看着「价目表」的哪个页签、选中的是哪一行（只有名字与编号，没有价）；不在那一段时一个字不交；
- 外壳：报价页的 `price_maintain_starter` 接的是外壳的 `start_price_maintain`；对话页的 `prices_changed`
  接到报价页的 `on_prices_changed_outside`——右边改了价，左边那张表重读、眼前的报价按新价重算。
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

_app = QApplication.instance() or QApplication([])

from bll.ai import work_modes  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.pricing import brand_table as bt  # noqa: E402
from bll.pricing import engine  # noqa: E402
from bll.quote import service  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

#: 成本模型那本里的一格加工费（「加工费」页签要有行可选）
COST_SEED = {"version": "2026", "cells": [
    {"charge": "insulate", "spacer_mm": 18, "length_max_m": 6, "amount": 50, "unit": "per_m2"},
]}


def _editor(monkeypatch, yes: bool = True) -> None:
    """有没有「维护价格」（管理员恒有：`books.can_edit_prices` 先问 `service.can_admin`）。"""
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: yes)


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "price_maintain_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    _editor(monkeypatch)
    monkeypatch.setattr("activity.pricing_activity.can_see_price", lambda: True)
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    return path


def _seed(db_path) -> dict:
    """流动价格一类两个品牌、加工费一格、约定价一本（一条单价、一条另加的费用）。"""
    conn = db_mod.connect(db_path)
    engine.seed_cost_model_book(conn, COST_SEED)
    rid, _ = bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)
    cat = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    bt.add_brand(conn, cat, "金晶", 1700)
    bt.add_brand(conn, cat, "其他", 1600, members=["奥华", "咸宁"])
    book = conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid
    item = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8超白钢化', 210)",
                        (book,)).lastrowid
    rule = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '运费', 'fixed', 200, '{}', 1, 0)", (book,)).lastrowid
    conn.commit()
    conn.close()
    return {"cat": cat, "book": int(book), "item": int(item), "rule": int(rule)}


def _page(params: dict | None = None):
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                                    # noqa: SLF001
    if params:
        page.apply_params(params)
    return page


@pytest.fixture
def chat(tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService

    _editor(monkeypatch)
    path = str(tmp_path / "price_maintain_chat.db")
    db_mod.connect(path).close()
    p = ChatActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    p._service = ChatService(db_path=path, cfg={"mock": True})   # noqa: SLF001
    p._reload_sessions()                                          # noqa: SLF001
    sent: list = []
    p._dispatch = lambda text: sent.append(text)                 # noqa: SLF001 - 不真起一轮
    p.sent = sent
    yield p
    p.close()
    p.deleteLater()


# ---------------------------------------------------------------- 明言AI 那一半

def test_the_tools_bar_has_it(chat) -> None:
    chip = chat._tools_bar.button("price_maintain")              # noqa: SLF001
    assert chip is not None and chip.text() == "价目表维护" and chip.toolTip() == "", "键上只有名字"
    assert not chip.isHidden()


def test_starting_opens_a_price_conversation_without_sending_anything(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    assert chat.use_tool("price_maintain") == ""
    sid = chat._session_id                                        # noqa: SLF001
    assert sid != before
    assert chat._service.session_mode(sid) == work_modes.PRICE_MAINTAIN   # noqa: SLF001
    assert chat._mode == work_modes.PRICE_MAINTAIN                 # noqa: SLF001
    assert chat.sent == [], "不替人发话：他是来改价的，先听他说"
    assert chat._input.toPlainText() == ""                         # noqa: SLF001
    assert chat._tools_bar.isHidden(), "点了其中一样就收起"        # noqa: SLF001
    rows = chat._service.sessions_with_history(with_history=False)["sessions"]   # noqa: SLF001
    assert next(s for s in rows if s["id"] == sid)["title"] == work_modes.kb_guide_session_title()


def test_a_half_typed_sentence_is_kept(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    chat._input.setPlainText("我正写到一半")                      # noqa: SLF001
    said = chat.start_price_maintain()
    assert said == "对话框里还有你没发的半句，没开始价目表维护。"
    assert chat._session_id == before and chat._input.toPlainText() == "我正写到一半"   # noqa: SLF001


def test_someone_without_the_price_right_has_no_entry(chat, monkeypatch) -> None:
    _editor(monkeypatch, False)
    before = chat._session_id                                     # noqa: SLF001
    chat._sync_rule_entries()                                     # noqa: SLF001
    assert chat._tools_bar.button("price_maintain").isHidden()    # noqa: SLF001
    assert chat.start_price_maintain() == caps.denied_said(caps.PRICE_EDIT) + "。"
    assert chat._session_id == before and chat.sent == []         # noqa: SLF001


def test_a_price_write_by_the_ai_is_announced_once_it_is_done(chat) -> None:
    from bll.ai.price_tools import PRICE_WRITE_TOOLS

    heard: list = []
    chat.prices_changed.connect(lambda: heard.append(1))
    chat._on_tool_result({"name": "price_books", "result": "列了几本"})          # noqa: SLF001 - 只读的不算
    chat._on_tool_result({"name": PRICE_WRITE_TOOLS[0], "result": "没有改", "cancelled": True})   # noqa: SLF001
    assert heard == [], "取消 / 被拦下的那一趟什么都没改"
    for name in PRICE_WRITE_TOOLS:
        chat._on_tool_result({"name": name, "result": "已改"})   # noqa: SLF001
    assert len(heard) == len(PRICE_WRITE_TOOLS)


# ---------------------------------------------------------------- 报价页那一半

def test_the_header_key_shows_only_in_the_price_section(db) -> None:
    _seed(db)
    page = _page()
    btn = page._maintain_btn                                      # noqa: SLF001
    assert btn.text() == "AI 维护" and btn.accessibleName() == "AI 维护" and btn.toolTip() == "", "键上只有名字"
    assert page.current_section() == "quote" and btn.isHidden(), "在「报价」那一段看到它不知道维护什么"
    page.apply_params({"focus": "prices", "tab": "brands"})
    assert page.current_section() == "prices" and not btn.isHidden()
    calls: list = []
    page.price_maintain_starter = lambda: calls.append(1) or ""
    btn.click()
    assert calls == [1]
    page.show_section("files")
    assert btn.isHidden()
    page.show_section("prices")
    assert not btn.isHidden()
    page.deleteLater()


def test_without_a_shell_the_reason_lands_on_this_pages_result_line(db) -> None:
    _seed(db)
    page = _page({"focus": "prices", "tab": "brands"})
    assert page.price_maintain_starter is None
    assert page.start_maintain() == "这里打不开明言AI，没开始价目表维护。"
    assert page._hint.text() == "这里打不开明言AI，没开始价目表维护。"   # noqa: SLF001
    page.deleteLater()


def test_someone_without_the_price_right_has_no_key(db, monkeypatch) -> None:
    _seed(db)
    _editor(monkeypatch, False)
    page = _page({"focus": "prices"})
    assert page.current_section() == "prices", "看得到价的人照旧看得到「约定价」"
    assert page._maintain_btn.isHidden()                          # noqa: SLF001
    calls: list = []
    page.price_maintain_starter = lambda: calls.append(1) or ""
    want = caps.denied_said(caps.PRICE_EDIT) + "。"
    assert page.start_maintain() == want and calls == [] and page._hint.text() == want   # noqa: SLF001
    page.deleteLater()


def test_someone_whose_role_has_no_chat_has_no_key(db, monkeypatch) -> None:
    _seed(db)
    ident = Identity("w", "pro", "cloud", "jxqc", caps=(caps.PRICE_EDIT,), role="价格员",
                     features=("pricing", "pricing.prices"))
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)
    page = _page({"focus": "prices"})
    assert page.current_section() == "prices" and work_modes.price_maintain_allowed()
    assert page._maintain_btn.isHidden(), "岗位用不了明言AI：点了也开不出对话，不摆"   # noqa: SLF001
    page.deleteLater()


def test_the_page_stays_within_the_work_area_minimum(db) -> None:
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    _seed(db)
    page = _page()
    page.setStyleSheet(load_app_stylesheet())
    page.resize(1100, 700)
    page.show()                                                   # 套上样式、摆出来再量（没摆出来时量到的不是真样子）
    _app.processEvents()
    assert page.minimumSizeHint().width() <= _WORK_MIN_W, ("quote", page.minimumSizeHint().width())
    for tab in ("brands", "fees", "books", "params"):
        page.apply_params({"focus": "prices", "tab": tab})
        _app.processEvents()
        assert not page._maintain_btn.isHidden()                  # noqa: SLF001
        assert page.minimumSizeHint().width() <= _WORK_MIN_W, (tab, page.minimumSizeHint().width())
    page.resize(_WORK_MIN_W, 700)
    _app.processEvents()
    btn = page._maintain_btn                                      # noqa: SLF001
    assert btn.width() >= btn.sizeHint().width(), "缩到最窄时那颗键不许被挤窄"
    assert btn.geometry().right() <= page.width()
    page.close()
    page.deleteLater()


def test_the_environment_hears_which_tab_and_which_row(db) -> None:
    ids = _seed(db)
    page = _page()
    assert page.env_focus() == {}, "不在「价目表」那一段：一个字不交"

    page.apply_params({"focus": "prices", "tab": "brands"})
    brands = page._prices.brands                                  # noqa: SLF001
    r = next(i for i, row in enumerate(brands.rows()) if row["brand"] == "金晶")
    brands._table.selectRow(r)                                    # noqa: SLF001
    rid = int(brands.rows()[r]["rule_id"])
    got = page.env_focus()
    assert got == {"pricing_tab": "流动价格", "pricing_item": f"「19超白 金晶」（编号 {rid}）"}
    assert "1700" not in str(got), "只有名字与编号，没有价"

    page._prices.show_tab("fees")                                 # noqa: SLF001
    fees = page._prices.fees                                      # noqa: SLF001
    assert fees._rule_rows, "加工费那一页要有行"                  # noqa: SLF001
    fees._rules_table.selectRow(0)                                # noqa: SLF001
    row = fees._rule_rows[0]                                      # noqa: SLF001
    assert page.env_focus() == {"pricing_tab": "加工费", "pricing_item": f"「{row['name']}」（编号 {row['id']}）"}

    page._prices.show_tab("books")                                # noqa: SLF001
    books = page._prices.books                                    # noqa: SLF001
    b = next(i for i, row in enumerate(books._book_rows) if row["id"] == ids["book"])   # noqa: SLF001
    books._book_table.selectRow(b)                                # noqa: SLF001
    assert page.env_focus() == {"pricing_tab": "约定价", "pricing_item": f"价目表「标准价目表」（编号 {ids['book']}）"}
    books._items_table.selectRow(0)                               # noqa: SLF001
    got = page.env_focus()
    assert got["pricing_item"] == f"价目表「标准价目表」（编号 {ids['book']}）的单价「8超白钢化」（编号 {ids['item']}）"
    assert "210" not in got["pricing_item"]
    books._items_table.clearSelection()                           # noqa: SLF001
    books._rules_table.selectRow(0)                               # noqa: SLF001
    assert page.env_focus()["pricing_item"] == (
        f"价目表「标准价目表」（编号 {ids['book']}）的另加的费用「运费」（编号 {ids['rule']}）")

    page._prices.show_tab("params")                               # noqa: SLF001
    assert page.env_focus() == {"pricing_tab": "本厂参数"}

    page.show_section("quote")
    assert page.env_focus() == {}
    page.deleteLater()


def test_a_price_changed_on_the_right_reloads_the_table_on_the_left(db) -> None:
    ids = _seed(db)
    page = _page({"focus": "prices", "tab": "brands"})
    panel = page._prices.brands                                   # noqa: SLF001
    table = panel._table                                          # noqa: SLF001
    assert [table.item(r, 3).text() for r in range(table.rowCount())] == ["1700", "1600"]
    conn = db_mod.connect()
    bt.add_brand(conn, ids["cat"], "南玻", 1800)                  # 明言AI 那边加了一个品牌（过了确认卡之后）
    conn.close()
    assert table.rowCount() == 2, "没人说，左边还是旧的"
    page.on_prices_changed_outside()
    assert "南玻" in [table.item(r, 2).text() for r in range(table.rowCount())]
    assert page._prices_dirty, "回到「报价」时眼前那一份还要按新价重算"   # noqa: SLF001
    page.deleteLater()


def test_a_price_changed_on_the_right_recomputes_the_quote_in_front(db, monkeypatch) -> None:
    _seed(db)
    page = _page()
    done: list = []
    monkeypatch.setattr(page, "_recompute_after_prices", lambda: done.append(1))
    assert page.current_section() == "quote"
    page.on_prices_changed_outside()
    assert done == [1] and not page._prices_dirty                 # noqa: SLF001
    page.show_section("files")
    page.on_prices_changed_outside()
    assert done == [1] and page._prices_dirty, "停在「报价文件」：先记着"   # noqa: SLF001
    page.show_section("quote")
    assert done == [1, 1] and not page._prices_dirty, "切回「报价」再算"   # noqa: SLF001
    page.deleteLater()


# ---------------------------------------------------------------- 外壳把两边接起来

def test_the_shell_wires_the_page_to_the_chat(monkeypatch) -> None:
    from activity.main_window import MainWindow

    _editor(monkeypatch)
    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        page = win._pages["pricing"]                              # noqa: SLF001
        assert page.price_maintain_starter == win.start_price_maintain
        calls: list = []
        monkeypatch.setattr(win._chat, "start_price_maintain", lambda: calls.append(1) or "")   # noqa: SLF001
        assert not win.is_chat_open()
        assert page.start_maintain() == ""
        assert calls == [1] and win.is_chat_open(), "右边打开明言AI，再交给对话页"

        win._go("pricing", {"focus": "prices", "tab": "books"})   # noqa: SLF001
        _app.processEvents()
        assert win.agent_env().get("pricing_tab") == "约定价", "环境快照照报价页摆着的页签说"
        page.show_section("quote")
        assert "pricing_tab" not in win.agent_env()

        heard: list = []
        monkeypatch.setattr(page, "on_prices_changed_outside", lambda: heard.append(1))
        win._chat.prices_changed.emit()                           # noqa: SLF001
        assert heard == [1], "右边改了价，左边那张表跟着重读"
    finally:
        win.close()
