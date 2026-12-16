"""整理页「转 Excel」里的《价格确认书（联动调价）》（2026-12-15，`bll/formats/wl_price_doc.py`）。

用户：「反而是erp模板和调价通知书还更需要一点」「转excel和ai里有就行」。锁的事：
- 模型只抄下单日期与原片价 B，程序核：日子认不出不收、价不大于 0 不收、元/吨由程序 ÷ 20；两种单位对不上两边都摆、不预选；
- 读不出的、几份台账挑哪一份，在缺漏确认窗里问；读全了、只有一份台账不问；
- 闸门同明言AI 的 `wl_price_draft`（岗位、看价），过不了不调模型；库里没有台账照实说；
- 算法与版式只在 `wl_draft`（同一份台账、同一个 B 出来的数与明言AI 那一份一样）；出的文件不登记进库。

零联网；库是 tmp_path 里的 SQLite；台账用 `tests/fixtures/price_adjust_ledger.yaml`（同 `test_wl_tools.py`）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from bll.formats import wl_price_doc as wl
from bll.pricing import books, price_adjust
from bll.store import db

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "wl.db")


@pytest.fixture
def conn(db_path):
    c = db.connect(db_path)
    yield c
    c.close()


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)


@pytest.fixture
def blind(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)


def _seed(conn, key="wl", title=""):
    price_adjust.save_ledger(conn, key, yaml.safe_load(FIXTURE.read_text(encoding="utf-8")), title=title)
    conn.commit()


class _Content:
    def __init__(self, text="", images=None):
        self.text, self.images, self.raw_pdf = text, list(images or []), None


# ---------------------------------------------------------------- 程序核模型抄回来的

def test_what_the_model_copied_is_checked_by_the_program():
    rows = [("wl", "某某项目")]
    got = wl.reading_from({"order_date": "2025年11月18日", "b_per_crate": "69"}, rows)
    assert (got.order_date, got.b_per_crate, got.b_choices) == ("2025-11-18", "69", [])
    # 元/吨写的由程序换成元/重箱
    assert wl.reading_from({"b_per_ton": 1380}, rows).b_per_crate == "69"
    # 两种都写了、对得上：收；对不上：两边都摆，一个不预选
    assert wl.reading_from({"b_per_crate": 69, "b_per_ton": 1380}, rows).b_per_crate == "69"
    both = wl.reading_from({"b_per_crate": 69, "b_per_ton": 1400}, rows)
    assert both.b_per_crate == "" and both.b_choices == ["69", "70"]
    # 认不出的不收
    for bad in ({"order_date": "下周"}, {"b_per_crate": 0}, {"b_per_crate": -3}, {"b_per_crate": "七十"}, "不是字典"):
        got = wl.reading_from(bad, rows)
        assert got.order_date == "" and got.b_per_crate == "" and got.b_choices == []


def test_only_what_is_missing_or_disagrees_is_asked():
    one = [("wl", "某某项目")]
    full = wl.reading_from({"order_date": "2025-11-18", "b_per_crate": 69}, one)
    assert wl.asks(full) == ([], {})
    empty = wl.reading_from({}, one)
    assert wl.asks(empty) == ([("order_date", "下单日期", ""), ("b_per_crate", "原片价 B（元/重箱）", "")], {})
    two = [("wl", "某某项目"), ("other", "另一份合同")]
    asks, choices = wl.asks(wl.reading_from({"order_date": "2025-11-18", "b_per_crate": 69, "b_per_ton": 1400}, two))
    assert [a[0] for a in asks] == ["b_per_crate", "ledger"] and all(a[2] == "" for a in asks)
    assert choices == {"b_per_crate": ["69", "70"], "ledger": ["某某项目", "另一份合同"]}


# ---------------------------------------------------------------- 线程里那一半

def test_the_plan_reads_the_two_values_with_the_linked_price_named(conn, db_path, editor, monkeypatch):
    _seed(conn)
    seen = {}

    def fake(content, prompt, **_kw):
        seen["prompt"] = prompt
        return {"order_date": "2025-11-18", "b_per_crate": 69}

    monkeypatch.setattr(wl, "_ask_model", fake)
    reading, why = wl.plan(_Content("今天下单，原片 69 元/重箱"), conn_factory=lambda: db.connect(db_path))
    assert why == "" and reading.order_date == "2025-11-18" and reading.b_per_crate == "69"
    assert reading.ledgers == [("wl", "某某项目 玻璃采购合同（联动调价）")]
    assert "【今天】" in seen["prompt"] and "江门信义浮法普通白玻" in seen["prompt"], "联动的价取台账，不写死"
    assert "b_per_ton" in seen["prompt"], "提示词来自 config/prompt_wl_price_read.md"


def test_an_empty_box_asks_everything_without_calling_the_model(conn, db_path, editor, monkeypatch):
    _seed(conn)
    monkeypatch.setattr(wl, "_ask_model", lambda *a, **k: pytest.fail("框里什么都没有，不调模型"))
    reading, why = wl.plan(None, conn_factory=lambda: db.connect(db_path))
    assert why == "" and [a[0] for a in wl.asks(reading)[0]] == ["order_date", "b_per_crate"]


def test_the_gates_and_a_missing_ledger_stop_before_the_model(conn, db_path, blind, monkeypatch):
    monkeypatch.setattr(wl, "_ask_model", lambda *a, **k: pytest.fail("过不了闸不调模型"))
    _seed(conn)
    reading, why = wl.plan(_Content("69"), conn_factory=lambda: db.connect(db_path))
    assert reading is None and why.endswith("没有出价格确认书。")


def test_no_ledger_is_said_as_it_is(db_path, editor, monkeypatch):
    monkeypatch.setattr(wl, "_ask_model", lambda *a, **k: pytest.fail("没有台账不调模型"))
    reading, why = wl.plan(_Content("69"), conn_factory=lambda: db.connect(db_path))
    assert reading is None and why == price_adjust.NO_LEDGER_SAID


# ---------------------------------------------------------------- 落文件

def test_the_draft_matches_the_assistant_one_and_is_not_registered(conn, editor, tmp_path):
    _seed(conn)
    before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    reading = wl.reading_from({"order_date": "2025-11-18", "b_per_crate": 69}, wl.ledgers(conn))
    out = tmp_path / "价格确认书.xlsx"
    path, said = wl.render(reading, conn=conn, out_path=out)
    assert path == str(out) and out.is_file()
    assert said == ("下单日期 2025-11-18，原片价 B 69 元/重箱（1380 元/吨），涨跌 -13.75%，超过阈值，按公式调价；"
                    "11 个原合同规格的新单价算好了。")
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == before, "库里一行不写"
    from openpyxl import load_workbook

    ws = load_workbook(out).active
    assert [ws[f"{c}7"].value for c in "DEFGH"] == [328, -220, 18, -11.6471, 316.35], "同明言AI 那一份"


def test_what_the_person_filled_wins_and_bad_answers_are_said(conn, editor, tmp_path):
    _seed(conn)
    _seed(conn, "other", title="另一份合同")
    reading = wl.reading_from({}, wl.ledgers(conn))
    assert wl.render(reading, conn=conn, out_path=tmp_path / "a.xlsx")[1] == wl.NO_DATE
    filled = {"order_date": "2026-3-11", "b_per_crate": "76"}
    assert wl.render(reading, conn=conn, out_path=tmp_path / "a.xlsx", filled=filled)[1] == wl.NO_LEDGER
    names = [name for _key, name in reading.ledgers]
    assert len(set(names)) == 2 and names[1].endswith("（other）"), "叫法一样的接编号，下拉里分得开"
    path, said = wl.render(reading, conn=conn, out_path=tmp_path / "a.xlsx", filled={**filled, "ledger": names[1]})
    assert path and "没超过阈值，单价调回原合同价" in said
    assert wl.render(reading, conn=conn, filled={**filled, "order_date": "改天"})[1] == wl.NOT_A_DATE.format(v="改天")
    assert wl.render(reading, conn=conn, filled={**filled, "b_per_crate": "0"})[1] == wl.NOT_A_PRICE.format(v="0")
    assert wl.render(wl.reading_from({}, [("wl", "x")]), conn=None, filled=filled)[1] == wl.NO_DB


# ---------------------------------------------------------------- 整理页第二个框、出口

def test_the_option_shows_only_where_the_ledger_is_and_routes_like_a_document():
    from bll.formats import any_export, planner

    assert planner.WL_PRICE == any_export.WL_PRICE_LAYOUT == wl.KEY and planner.WL_PRICE_NAME == wl.NAME
    keys = lambda box: [o[0] for o in planner.options_for(box, "xlsx")]  # noqa: E731
    assert planner.WL_PRICE not in keys(planner.Box(notes="72"))
    assert planner.WL_PRICE in keys(planner.Box(notes="72", wl_price=True))
    assert planner.WL_PRICE not in [o[0] for o in planner.options_for(planner.Box(notes="72", wl_price=True), "docx")]
    box = planner.Box(notes="12 月 15 日下单，原片 72", wl_price=True)
    assert planner.convert_blocked(box, "xlsx", planner.WL_PRICE) == ""
    assert planner.route(box, "xlsx", planner.WL_PRICE).kind == "content"
    assert planner.is_doc_plan("xlsx", planner.WL_PRICE) and not planner.is_doc_plan("docx", planner.WL_PRICE)
    assert planner.doc_label(planner.WL_PRICE) == "Excel（价格确认书（联动调价））"
    scope = planner.rules_scope(box, "xlsx", planner.WL_PRICE)
    assert not scope.carries and scope.said == planner.WL_PRICE_SAID


def test_the_format_exit_plans_asks_and_lands_without_registering(editor, monkeypatch, tmp_path):
    from bll.formats import any_export

    c = db.connect()
    try:
        _seed(c)
        before = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    finally:
        c.close()
    monkeypatch.setattr(wl, "_ask_model", lambda content, prompt, **_k: (
        {"order_date": "2025-11-18"} if "下单" in content.text else pytest.fail("临时信息没交给模型")))
    plan = any_export.plan_doc_with_layout([], layout_key=wl.KEY, notes="2025 年 11 月 18 日下单")
    assert plan.ok and plan.kind == "wl_price" and plan.title == wl.NAME
    assert [a[0] for a in plan.asks] == ["b_per_crate"], "读出来的不问，没读出来的问"
    c = db.connect()
    try:
        out = tmp_path / "确认书.xlsx"
        path, said = any_export.render_plan(plan, conn=c, out_path=out, filled={"b_per_crate": "69"})
        assert path == str(out) and said.startswith("下单日期 2025-11-18，原片价 B 69 元/重箱")
        assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == before, "不登记进库"
    finally:
        c.close()


def test_the_format_exit_stops_at_the_gate_before_reading(blind, monkeypatch):
    from bll.formats import any_export

    monkeypatch.setattr(any_export, "read_contents", lambda *a, **k: pytest.fail("过不了闸不读文件"))
    plan = any_export.plan_doc_with_layout(["x.png"], layout_key=wl.KEY, notes="72")
    assert not plan.ok and plan.note.endswith("没有出价格确认书。")
