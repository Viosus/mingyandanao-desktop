"""约定价那一页的「试算」（2026-12-06，`bll/quote/trial.book_trial`）。

用户 2026-12-06：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑。」——拿一个规格照这一本算一遍，
回几行：读到的规格与计费面积、单价照编号几、另加了哪几笔、小计、整单另加、合计。
锁的事：
- 算法就是报价那一份（`service.compute`），对上的单价与加上的费用带着编号（页面拿它点亮那几行）；
- **走成本模型时几行里没有成本层的数**（元/吨的原片价、利润系数、取材率、单片价）——试算谁都点得到；
- 算不出照实说缺什么、合计不给；同一句原因不说两遍；
- 不在用的那一本先说一句；不在有效期的那一本算钱时本来就不用，照实说没有用它；
- 没给规格、没读出玻璃、成本模型那本、这一本不在了、没有看价权限：各一句，不算；
- 什么都不写库。
"""

from __future__ import annotations

import datetime as _dt
import json

import pytest

from bll.pricing import books, engine
from bll.pricing import company_params as cp
from bll.pricing import cost_model as cm
from bll.quote import inputs, service, trial
from bll.quote_core.views import visible
from bll.store import db
from tests import quote_mat

TODAY = _dt.date(2026, 12, 6)

SEED = {"version": "2026", "cells": [
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 6, "amount": 1700, "unit": "per_ton"},
    {"charge": "insulate", "spacer_mm": 15, "length_max_m": 6, "amount": 45, "unit": "per_m2"},
    {"charge": "insulate", "spacer_mm": 18, "length_max_m": 6, "amount": 50, "unit": "per_m2"},
]}

INSULATED = "6超白钢化+16A+6超白钢化 1000×2000 1片"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(engine, "_today", lambda: TODAY)
    monkeypatch.setattr("bll.pricing.books.can_see_price", lambda: True)
    c = db.connect(":memory:")
    engine.seed_cost_model_book(c, SEED)
    # 原片价在流动价格表里；6mm 照薄玻璃那道阀门按 8mm 算，所以这一格是 8mm
    quote_mat.insert_into_db(c, [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 8, "amount": 1700}])
    yield c
    c.close()


def _book(conn, name="价目表 1", **more) -> int:
    cols = {"name": name, "enabled": 1, **more}
    bid = conn.execute(f"INSERT INTO price_books({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                       tuple(cols.values())).lastrowid
    conn.commit()
    return int(bid)


def _item(conn, book, config, price, **more) -> int:
    cols = {"price_book_id": book, "product_config": config, "unit_price": price, **more}
    iid = conn.execute(f"INSERT INTO price_items({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                       tuple(cols.values())).lastrowid
    conn.commit()
    return int(iid)


def _rule(conn, book, name, kind, amount, cond=None) -> int:
    rid = conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                       " VALUES(?,?,?,?,?,1,0)", (book, name, kind, amount, json.dumps(cond or {}, ensure_ascii=False))
                       ).lastrowid
    conn.commit()
    return int(rid)


def test_a_matched_price_and_every_extra_charge_is_told(conn):
    book = _book(conn)
    item = _item(conn, book, "8超白钢化", 210)
    holes = _rule(conn, book, "打孔费", "per_hole", 5, {"remark_contains": ["打孔"]})
    freight = _rule(conn, book, "运费", "fixed", 200)
    big = _rule(conn, book, "大板加价", "per_m2", 8, {"area_min_m2": 1})
    _rule(conn, book, "小片加价", "per_m2", 30, {"area_max_m2": 0.5})          # 这一片 2 ㎡，不适用
    before = conn.total_changes
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 2片 打孔2")
    assert got["ok"] is True and got["said"] == "合计 1,092.00 元。"
    assert got["lines"][:6] == [
        "8超白钢化 1000×2000 2 片：计费面积 4 ㎡",
        f"单价照编号 {item}：8超白钢化：210 元/㎡",
        f"另加「打孔费」20.00 元（编号 {holes}：备注或配置里有「打孔」：每孔加 5 元）",
        f"另加「大板加价」32.00 元（编号 {big}：单片 1 ㎡以上：每㎡加 8 元）",
        "小计 892.00 元",
        "整单另加「运费」200.00 元（只收一次）",
    ]
    assert not any("小片加价" in line for line in got["lines"])
    assert got["item_ids"] == [item] and got["rule_ids"] == [holes, big, freight]
    assert conn.total_changes == before, "试算什么都不写库"
    assert conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0] == 0


def test_several_matches_say_which_one_was_taken(conn):
    book = _book(conn)
    first = _item(conn, book, "8超白钢化", 210)
    second = _item(conn, book, "8超白钢化", 215)
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 2片")
    assert got["lines"] == [
        "8超白钢化 1000×2000 2 片：计费面积 4 ㎡",
        f"单价照编号 {first}：8超白钢化：210 元/㎡（同样对得上的还有编号 {second}，取面积档最窄的这条）",
        "小计 840.00 元",
    ]
    assert got["said"] == "合计 840.00 元。" and got["item_ids"] == [first]


def test_no_match_goes_to_the_cost_model_and_shows_no_cost_layer(conn):
    """这一本里没有对上的单价：按成本模型算出的那个单价照印（它是给客户看的数），下面各层一个数都不印。"""
    book = _book(conn)
    _item(conn, book, "10超白钢化", 260)
    got = trial.book_trial(conn, book, INSULATED)
    assert got["lines"][0] == "6超白钢化+16A+6超白钢化 1000×2000 1 片：计费面积 2 ㎡"
    assert got["lines"][1].startswith("这一本里没有对上的单价，按成本模型算：167.82 元/㎡（6mm 按 8mm 算；")
    assert got["lines"][2] == "小计 335.64 元" and got["said"] == "合计 335.64 元。"
    assert got["item_ids"] == [] and got["rule_ids"] == []

    # 照同一条路把计算明细算出来：销售看不到的每一个节点，名字与要紧的几个数都不在那几行里
    items, _problems = inputs.parse_pasted(INSULATED)
    doc = service.new_from_items(items, source="paste")
    doc.price_book_id = book
    ledger = service.compute(conn, doc).ledger
    hidden = [n for n in ledger.nodes.values() if not visible(n, "sales")]
    assert {"取材率", "利润系数"} <= {n.name for n in hidden} and any(n.value == 1700 for n in hidden), \
        "这一条确实走了成本模型（有成本层的节点）"
    told = "\n".join(got["lines"] + [got["said"]])
    for node in hidden:
        assert node.name not in told, node.name
    for leak in ("1700", "1,700", "0.85", "0.97", "58.91", "34.0", "元/吨", "吨", "利润", "取材率", "原片", "密度", "破损"):
        assert leak not in told, leak


def test_a_row_that_cannot_be_priced_gives_no_total_and_says_why_once(conn):
    book = _book(conn)
    item = _item(conn, book, "8超白钢化", 210)
    got = trial.book_trial(conn, book, "25彩釉 1000×2000 1片")
    assert got["ok"] is True and got["said"] == "有 1 条算不出，合计不给。"
    assert got["lines"][0] == "25彩釉 1000×2000 1 片：计费面积 2 ㎡"
    assert got["lines"][1].startswith("单价算不出：") and "25彩釉" in got["lines"][1]
    assert got["lines"][2] == "这一条没有小计。", "单价算不出、小计跟着算不出：同一句原因不说两遍"
    # 单价对上了、尺寸没写：缺什么照实说
    got = trial.book_trial(conn, book, "8超白钢化 2片")
    assert got["said"] == "有 1 条算不出，合计不给。" and got["item_ids"] == [item]
    assert got["lines"] == [
        "8超白钢化 未提供×未提供 2 片：计费面积算不出",
        f"单价照编号 {item}：8超白钢化：210 元/㎡",
        "这一条算不出：料单这一行没有宽高也没有面积，算不出计费面积",
        "规格：第 1 行没读出尺寸",
    ]


def test_several_lines_are_one_glass_each(conn):
    book = _book(conn)
    item = _item(conn, book, "8超白钢化", 210)
    freight = _rule(conn, book, "运费", "fixed", 200)
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 2片\n" + INSULATED)
    assert [line for line in got["lines"] if line.startswith(("单价照", "这一本里没有", "小计", "整单另加"))] == [
        f"单价照编号 {item}：8超白钢化：210 元/㎡", "小计 840.00 元",
        got["lines"][4], "小计 335.64 元", "整单另加「运费」200.00 元（只收一次）"]
    assert got["lines"][4].startswith("这一本里没有对上的单价，按成本模型算：167.82 元/㎡")
    assert got["said"] == "合计 1,375.64 元。" and got["item_ids"] == [item] and got["rule_ids"] == [freight]


def test_a_book_that_is_not_in_use_says_so_first(conn):
    old = _book(conn, "价目表 1")
    old_item = _item(conn, old, "8超白钢化", 100)
    new = _book(conn, "价目表 2")
    new_item = _item(conn, new, "8超白钢化", 210)
    spec = "8超白钢化 1000×2000 2片"
    assert trial.book_trial(conn, new, spec)["lines"][0] == "8超白钢化 1000×2000 2 片：计费面积 4 ㎡"
    got = trial.book_trial(conn, old, spec)                       # 被顶掉的照样照它算
    assert got["lines"][:3] == ["这一本现在没在用：被「价目表 2」顶掉。", "8超白钢化 1000×2000 2 片：计费面积 4 ㎡",
                                f"单价照编号 {old_item}：8超白钢化：100 元/㎡"]
    assert got["said"] == "合计 400.00 元。" and got["item_ids"] == [old_item]
    conn.execute("UPDATE price_books SET enabled = 0 WHERE id = ?", (new,))
    conn.commit()
    got = trial.book_trial(conn, new, spec)                       # 停用的也照它算
    assert got["lines"][0] == "这一本现在没在用：停用。" and got["item_ids"] == [new_item]
    assert got["said"] == "合计 840.00 元。"


def test_a_book_out_of_its_dates_is_not_used_and_the_lines_say_so(conn):
    """不在有效期的价目表算钱时整本不用（`quote_core.build_ledger`）：别说成「这一本里没有对上的单价」。"""
    book = _book(conn, "过期的", valid_to="2020-01-01")
    _item(conn, book, "8超白钢化", 100)
    _rule(conn, book, "运费", "fixed", 200)
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 2片")
    assert got["lines"] == ["这一本不在有效期，试算没有用它。", "8超白钢化 1000×2000 2 片：计费面积 4 ㎡",
                            "按成本模型算：58.91 元/㎡", "小计 235.64 元"]
    assert got["said"] == "合计 235.64 元。" and got["item_ids"] == [] and got["rule_ids"] == []


def test_the_start_price_is_told_when_it_bites(conn, monkeypatch):
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: True)
    assert cp.save(conn, {"quote": {"start_price": "2000"}})[0] is True
    book = _book(conn)
    _item(conn, book, "8超白钢化", 210)
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 2片")
    assert got["lines"][-2:] == ["小计 840.00 元", "不足整单起步价 2,000 元，按起步价算"]
    assert got["said"] == "合计 2,000.00 元。"
    got = trial.book_trial(conn, book, "8超白钢化 1000×2000 20片")
    assert got["lines"][-1] == "小计 8,400.00 元" and got["said"] == "合计 8,400.00 元。"


def test_what_is_not_tried_at_all(conn, monkeypatch):
    book = _book(conn)
    _item(conn, book, "8超白钢化", 210)
    cost = conn.execute("SELECT id FROM price_books WHERE name = ?", (cm.COST_BOOK_NAME,)).fetchone()[0]

    def refused(got, said):
        return got == {"ok": False, "said": said, "lines": [], "item_ids": [], "rule_ids": []}

    assert refused(trial.book_trial(conn, book, "  \n "), trial.NO_SPEC)
    assert refused(trial.book_trial(conn, book, None), trial.NO_SPEC)
    assert refused(trial.book_trial(conn, book, "随便写点什么"), trial.NO_ITEMS)
    assert refused(trial.book_trial(conn, cost, "8超白钢化 1000×2000 2片"), trial.COST_BOOK)
    assert refused(trial.book_trial(conn, 99999, "8超白钢化 1000×2000 2片"), books.BOOK_GONE)
    assert refused(trial.book_trial(conn, "不是编号", "8超白钢化 1000×2000 2片"), books.BOOK_GONE)
    assert refused(trial.book_trial(conn, None, "8超白钢化 1000×2000 2片"), books.NO_BOOK)
    monkeypatch.setattr("bll.pricing.books.can_see_price", lambda: False)
    assert refused(trial.book_trial(conn, book, "8超白钢化 1000×2000 2片"), books.price_denied_text())
