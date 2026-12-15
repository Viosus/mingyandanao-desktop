"""约定价（原「基价与加价规则」）的 bll 地基（2026-12-06，`bll/pricing/agreed.py` / `find.py`、`books.update_*`、
`engine.book_standings`、`brand_table.flat_rows(query=)`、`engine.delete_price_rows` 的堵洞）。

用户 2026-12-06：「现在条目太多，需要有搜索条目的功能」「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑」。
锁的事：
- **「在不在用」与报价时真挑哪一本是同一份判据**：对每个客户与「没有客户」，`pick_price_book` 挑中的正是 `book_standings`
  标「在用」的那一本；
- 每条读成一句话的句式表逐行（含边界：只有正则、只有面积上限、带条件的一口价、条件读不出来、停用、百分比……）；
- 小窗的格子与库里那几列来回一致（存进去再摆出来还是那几格）；「配置里包含」存成转义过的正则、读得回原字；
- 改已有的一条要「维护价格」、行不在了、成本模型那本不许、校验、没改不写库、更改记录里没有价钱；
- 搜索：空格隔开的词都要有、全角半角大小写不分；流动价格表筛过之后类别名落在摆出来的第一行、序号照原表、
  收着的「其他」只带出搜到的成员；
- 删价目行删不到流动价格表的行、「成本模型系数」那一行、留给老电脑的老格子；
- 调价单窗的厂家下拉取得到品牌（原先传 None 恒空）。
"""

from __future__ import annotations

import datetime as _dt
import json
import re

import pytest

from bll.pricing import agreed, books, engine, find
from bll.pricing import brand_table as bt
from bll.pricing import company_params as cp
from bll.pricing import cost_model as cm
from bll.store import db
from tests.every_row import every_row

TODAY = _dt.date(2026, 12, 6)


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(engine, "_today", lambda: TODAY)
    c = db.connect(":memory:")
    yield c
    c.close()


def _editor(monkeypatch, yes: bool = True) -> None:
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: yes)


def _customer(conn, name: str) -> int:
    cid = conn.execute("INSERT INTO customers(name) VALUES(?)", (name,)).lastrowid
    conn.commit()
    return int(cid)


def _book(conn, name="价目表", *, customer_id=None, enabled=1, valid_to="") -> int:
    bid = conn.execute("INSERT INTO price_books(name, customer_id, enabled, valid_to) VALUES(?,?,?,?)",
                       (name, customer_id, enabled, valid_to)).lastrowid
    conn.commit()
    return int(bid)


def _item(conn, book, config="6厚钢化", price=128.0, **more) -> int:
    cols = {"price_book_id": book, "product_config": config, "unit_price": price, **more}
    marks = ",".join("?" * len(cols))
    iid = conn.execute(f"INSERT INTO price_items({','.join(cols)}) VALUES({marks})", tuple(cols.values())).lastrowid
    conn.commit()
    return int(iid)


def _items(conn, book) -> list:
    """这一本的单价（库里的原始行；`books.list_items` 2026-12-06 随老面板删了，读的那一份是 `agreed.snapshot`）。"""
    return agreed.snapshot(conn).items.get(book, [])


def _rules(conn, book) -> list:
    """这一本另加的费用（库里的原始行，停用的也在）。"""
    return agreed.snapshot(conn).rules.get(book, [])


def _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0, cond=None, enabled=1, raw=None) -> int:
    text = raw if raw is not None else json.dumps(cond or {}, ensure_ascii=False)
    rid = conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                       " VALUES(?,?,?,?,?,?,0)", (book, name, kind, amount, text, enabled)).lastrowid
    conn.commit()
    return int(rid)


# ---------------------------------------------------------------- 在不在用 = 报价时真挑哪一本

def test_the_book_marked_in_use_is_the_one_quoting_picks(conn):
    a, b = _customer(conn, "甲玻璃"), _customer(conn, "乙玻璃")
    gone = _customer(conn, "丙玻璃")
    old_general = _book(conn, "通用旧")
    _item(conn, old_general)
    a_old = _book(conn, "甲·合同", customer_id=a)
    _item(conn, a_old)
    a_new = _book(conn, "甲·料单价", customer_id=a)
    _item(conn, a_new)
    b_empty = _book(conn, "乙·空的", customer_id=b)
    off = _book(conn, "通用停用", enabled=0)
    _item(conn, off)
    out = _book(conn, "通用过期", valid_to="2020-01-01")
    _item(conn, out)
    only_dead_rule = _book(conn, "通用只有停用的规则")
    _rule(conn, only_dead_rule, enabled=0)
    orphan = _book(conn, "丙·合同", customer_id=gone)
    _item(conn, orphan)
    conn.execute("DELETE FROM customers WHERE id = ?", (gone,))
    cost = _book(conn, cm.COST_BOOK_NAME)
    _rule(conn, cost, name="某一格", cond={"charge": "insulate"})
    new_general = _book(conn, "通用只有一条规则的新表")
    _rule(conn, new_general, name="异形加价", kind="percent_of_base", amount=15)
    conn.commit()

    standings = {b_["id"]: b_ for b_ in engine.book_standings(conn)}
    assert cost not in standings, "成本模型那本不是拿来直接报价的表"
    assert [b_["id"] for b_ in engine.book_standings(conn)] == sorted(standings, reverse=True), "编号大的在前"
    states = {bid: (s["state"], s["by"]) for bid, s in standings.items()}
    assert states == {
        old_general: ("beaten", new_general), a_old: ("beaten", a_new), a_new: ("used", None),
        b_empty: ("empty", None), off: ("off", None), out: ("out", None), only_dead_rule: ("empty", None),
        orphan: ("orphan", None), new_general: ("used", None),
    }
    # 同源：每个客户（与没有客户）挑中的正是标着「在用」的那一本；没有专属的落到通用那一本
    used = {s["customer_id"]: bid for bid, s in standings.items() if s["state"] == "used"}
    for cid in (a, b, None):
        picked = engine.pick_price_book(conn, customer_id=cid)
        assert picked is not None and picked["id"] == used.get(cid, used[None]), cid


def test_no_book_at_all_means_nothing_in_use(conn):
    assert engine.book_standings(conn) == [] and engine.pick_price_book(conn) is None
    page = agreed.page(agreed.snapshot(conn))
    assert page == {"books": [], "book_id": None, "head": "", "items": [], "rules": []}


# ---------------------------------------------------------------- 每条读成一句话

@every_row("row, want", [
    ({"product_config": "6超白钢化+12A+6超白钢化", "unit_price": 380.0}, "6超白钢化+12A+6超白钢化：380 元/㎡"),
    ({"config_pattern": "钢化", "unit_price": 128}, "配置里有「钢化」的：128 元/㎡"),
    ({"product_config": "老写法", "config_pattern": re.escape("6+12A"), "unit_price": 128},
     "配置里有「6+12A」的：128 元/㎡"),                                  # 两格都写了：算钱只看正则，句子也只照正则读
    ({"config_pattern": "^8.*钢化$", "unit_price": 1.5}, "配置符合「^8.*钢化$」的：1.5 元/㎡"),
    ({"config_pattern": "[", "unit_price": 9}, "配置符合「[」的（这个写法程序读不懂，对不上任何玻璃）：9 元/㎡"),
    ({"unit_price": 9}, "配置未提供（对不上任何玻璃）：9 元/㎡"),
    ({"product_config": "8超白钢化", "thickness_mm": 8.0, "unit_price": 210}, "8超白钢化，厚 8mm：210 元/㎡"),
    ({"product_config": "x", "area_min_m2": 3, "unit_price": 210}, "x，单片 3 ㎡以上：210 元/㎡"),
    ({"product_config": "x", "area_max_m2": 2, "unit_price": 210}, "x，单片 2 ㎡以内：210 元/㎡"),
    ({"product_config": "x", "area_min_m2": 1, "area_max_m2": 3, "unit_price": 210}, "x，单片 1～3 ㎡：210 元/㎡"),
    ({"product_config": "x", "unit_price": 210, "min_charge_m2": 0.5}, "x：210 元/㎡，单片不足 0.5 ㎡按 0.5 ㎡算"),
    ({"product_config": "x", "unit_price": None}, "x：单价未提供"),
])
def test_a_unit_price_reads_as_one_sentence(row, want):
    assert agreed.item_sentence(row) == want
    assert agreed.item_sentence(row) == f"{agreed.item_what(row)}：{agreed.item_price(row)}"


def _r(kind="per_m2", amount=5, cond=None, **more) -> dict:
    return {"kind": kind, "amount": amount, "condition_json": json.dumps(cond or {}, ensure_ascii=False), **more}


@every_row("row, want", [
    (_r(), "每一行：每㎡加 5 元"),
    (_r("fixed", 200), "整单加 200 元（只收一次）"),
    (_r("per_hole", 5, {"remark_contains": ["打孔"]}), "备注或配置里有「打孔」：每孔加 5 元"),
    (_r("per_piece", 30, {"remark_contains": ["异形", "弧形"]}), "备注或配置里有「异形」或「弧形」：每片加 30 元"),
    (_r("per_m2", 20, {"config_pattern": "夹胶"}), "配置里有「夹胶」：每㎡加 20 元"),
    (_r("per_m2", 20, {"config_pattern": "^8.*"}), "配置符合「^8.*」：每㎡加 20 元"),
    (_r("per_m2", 20, {"config_pattern": "["}), "配置符合「[」（这个写法程序读不懂，这一条不加）：每㎡加 20 元"),
    (_r("per_m2", 8, {"area_min_m2": 3}), "单片 3 ㎡以上：每㎡加 8 元"),
    (_r("per_m2", 8, {"area_max_m2": 0.3}), "单片 0.3 ㎡以内：每㎡加 8 元"),
    (_r("per_m2", 8, {"area_min_m2": 1, "area_max_m2": 3}), "单片 1～3 ㎡：每㎡加 8 元"),
    (_r("per_m2", 8, {"length_min_m": 3}), "长边超过 3 米：每㎡加 8 元"),
    (_r("per_m2", 8, {"length_max_m": 6}), "长边不超过 6 米：每㎡加 8 元"),
    (_r("per_m2", 8, {"length_min_m": 3, "length_max_m": 6}), "长边超过 3 米、不超过 6 米：每㎡加 8 元"),
    (_r("per_m2", 8, {"width_min_m": 2.4}), "短边超过 2.4 米：每㎡加 8 元"),
    (_r("per_notch", 12, {"remark_contains": ["缺口"], "area_min_m2": 2, "length_min_m": 3}),
     "备注或配置里有「缺口」，单片 2 ㎡以上，长边超过 3 米：每个缺口加 12 元"),
    (_r("per_clamp", 10), "每一行：每个门夹加 10 元"),
    (_r("per_meter", 2.5), "每一行：按周长每米加 2.5 元"),
    (_r("percent_of_base", 15), "每一行：加基价的 15%"),
    (_r("fixed", 50, {"remark_contains": ["加急"]}), "备注或配置里有「加急」：这一行加 50 元"),
    (_r("per_m2", 5, {"以后的新键": 1}), "每一行：每㎡加 5 元"),          # 条件里只有程序不认得的键
    (_r("fixed", 200, {"以后的新键": 1}), "每一行：这一行加 200 元"),    # 一口价带着条件就不是整单一次
    ({"kind": "per_m2", "amount": 5, "condition_json": "{bad"}, "条件读不出来，这一条不加"),
    ({"kind": "fixed", "amount": 200, "condition_json": "{bad"}, "整单加 200 元（只收一次）"),
    (_r("per_m2", 5, enabled=0), "停用：每一行：每㎡加 5 元"),
    (_r("per_m2", None), "每一行：金额未提供"),
    (_r("fixed", None), "整单一次：金额未提供"),
    (_r("以后的算法", 5), "每一行：计价方式「以后的算法」程序不认得"),
])
def test_an_extra_charge_reads_as_one_sentence(row, want):
    assert agreed.rule_sentence(row) == want


def test_the_sentences_say_what_the_engine_actually_does():
    """句子照引擎的实际行为写：适用不适用拿 `quote_core.match.rule_applies` 对一遍（别各说各的）。"""
    from bll.quote_core.match import has_condition, rule_applies

    line = {"product_config": "8超白钢化", "width_mm": 1000, "height_mm": 2000, "remark": ""}
    for row in (_r("per_m2", 5, {"以后的新键": 1}), _r("per_m2", 5)):
        assert rule_applies(row, line) and agreed.rule_when(row) == "每一行"
    bad = {"kind": "per_m2", "amount": 5, "condition_json": "{bad"}
    assert not rule_applies(bad, line) and agreed.rule_when(bad) == "条件读不出来"
    whole = {"kind": "fixed", "amount": 9, "condition_json": "{bad"}
    assert not has_condition(whole) and agreed.rule_when(whole) == "整单一次"
    assert not rule_applies(_r("per_m2", 5, {"config_pattern": "["}), line)


def test_every_way_of_charging_has_a_sentence_and_a_unit():
    assert set(agreed.RULE_HOW) == set(engine.RULE_KINDS)
    form = agreed.rule_form()
    kinds = next(f for f in form["fields"] if f["key"] == "kind")
    assert [code for code, _zh in kinds["options"]] == list(engine.RULE_KINDS)
    assert all("（" in zh and "）" in zh for _code, zh in kinds["options"]), "下拉里每一项带着单位"


def test_contains_word_reads_back_what_the_window_wrote():
    for word in ("钢化", "6+12A", "a b", "Low-E(双银)", "8mm[超白]", "1.52PVB", "x|y", "50%#~&"):
        assert agreed.contains_word(re.escape(word)) == word
    for pattern in ("^8", "钢化$", ".*", r"\d+", "a|b", "(钢化)", "[68]", ""):
        assert agreed.contains_word(pattern) is None


# ---------------------------------------------------------------- 页面摆什么、搜索

def _two_books(conn):
    a = _customer(conn, "冠鲁玻璃")
    general = _book(conn, "价目表 1")
    i1 = _item(conn, general, "6超白钢化+12A+6超白钢化", 380)
    i2 = _item(conn, general, "8超白钢化", 210, area_min_m2=3)
    r1 = _rule(conn, general, "打孔费", "per_hole", 5, {"remark_contains": ["打孔"]})
    r2 = _rule(conn, general, "运费", "fixed", 200)
    special = _book(conn, "冠鲁·合同", customer_id=a)
    i3 = _item(conn, special, "10超白钢化", 260)
    return {"general": general, "special": special, "i1": i1, "i2": i2, "i3": i3, "r1": r1, "r2": r2}


def test_the_page_lists_books_and_reads_each_row(conn):
    ids = _two_books(conn)
    snap = agreed.snapshot(conn)
    page = agreed.page(snap)
    assert [b["cells"] for b in page["books"]] == [("冠鲁·合同", "冠鲁玻璃", "在用"), ("价目表 1", agreed.REST, "在用")]
    assert page["book_id"] == ids["special"] and page["head"] == "冠鲁·合同（冠鲁玻璃，在用）"
    assert [r["cells"] for r in page["items"]] == [(str(ids["i3"]), "10超白钢化", "260 元/㎡")]
    page = agreed.page(snap, ids["general"])
    assert page["head"] == f"价目表 1（{agreed.REST}，在用）"
    assert [r["text"] for r in page["items"]] == ["6超白钢化+12A+6超白钢化：380 元/㎡", "8超白钢化，单片 3 ㎡以上：210 元/㎡"]
    assert [r["cells"] for r in page["rules"]] == [
        (str(ids["r1"]), "打孔费", "备注或配置里有「打孔」：每孔加 5 元"), (str(ids["r2"]), "运费", "整单加 200 元（只收一次）")]
    assert len(agreed.BOOK_COLUMNS) == 3 == len(page["books"][0]["cells"])
    assert len(agreed.ITEM_COLUMNS) == 3 == len(page["items"][0]["cells"])
    assert len(agreed.RULE_COLUMNS) == 3 == len(page["rules"][0]["cells"])
    assert agreed.page(snap, 99999)["book_id"] == ids["special"], "选着的那本不在了就换成第一本"


def test_a_beaten_book_names_the_one_that_beat_it(conn):
    old = _book(conn, "价目表 1")
    _item(conn, old)
    new = _book(conn, "价目表 2")
    _item(conn, new)
    page = agreed.page(agreed.snapshot(conn), old)
    assert [b["cells"][2] for b in page["books"]] == ["在用", "被「价目表 2」顶掉"]
    assert page["head"] == f"价目表 1（{agreed.REST}，被「价目表 2」顶掉）" and page["book_id"] == old


def test_cost_cells_and_the_params_row_are_not_extra_charges(conn):
    book = _book(conn, "价目表 1")
    _rule(conn, book, "真规则", "per_m2", 3)
    _rule(conn, book, "某一格", "per_m2", 45, {"charge": "insulate"})
    _rule(conn, book, cp.ROW_NAME, "per_m2", 0, {"params_of": cp.PARAMS_OF})
    assert [r["name"] for r in agreed.page(agreed.snapshot(conn))["rules"]] == ["真规则"]


def test_search_keeps_matching_books_and_rows(conn):
    ids = _two_books(conn)
    snap = agreed.snapshot(conn)
    # 搜条目：只留里面有条目对得上的那一本，右边只摆对上的
    page = agreed.page(snap, ids["special"], "8超白")
    assert [b["id"] for b in page["books"]] == [ids["general"]] and page["book_id"] == ids["general"]
    assert [r["id"] for r in page["items"]] == [ids["i2"]] and page["rules"] == []
    # 几个词都要有、全角与大小写不分
    assert [r["id"] for r in agreed.page(snap, None, "６超白  12a")["items"]] == [ids["i1"]]
    assert agreed.page(snap, None, "6超白 15A")["books"] == []
    # 搜另加的费用的名字或整句
    assert [r["id"] for r in agreed.page(snap, None, "运费")["rules"]] == [ids["r2"]]
    assert [r["id"] for r in agreed.page(snap, None, "每孔")["rules"]] == [ids["r1"]]
    # 靠价目表名 / 给谁用对上的那一本，条目一条没对上时摆全部
    page = agreed.page(snap, None, "冠鲁")
    assert [b["id"] for b in page["books"]] == [ids["special"]] and [r["id"] for r in page["items"]] == [ids["i3"]]
    page = agreed.page(snap, None, agreed.REST)
    assert [b["id"] for b in page["books"]] == [ids["general"]] and len(page["items"]) == 2 and len(page["rules"]) == 2
    # 价目表名连着条目一起对（2026-12-06 真模型试跑照出）：一个词落在价目表名上、一个落在这一条上也算这一条对上；
    # 只落在价目表名上的照旧算价目表对上（上面那两句）
    page = agreed.page(snap, None, "冠鲁 10超白")
    assert [b["id"] for b in page["books"]] == [ids["special"]] and [r["id"] for r in page["items"]] == [ids["i3"]]
    assert agreed.page(snap, None, "冠鲁 8超白")["books"] == [], "「8超白」在另一本里，两个词拼不成同一本的一条"
    # 原来选着的那本还在就不换
    assert agreed.page(snap, ids["general"], "超白")["book_id"] == ids["general"]
    assert agreed.page(snap, ids["special"], "")["book_id"] == ids["special"]


def test_find_terms_and_hit():
    assert find.terms("  ") == () and find.terms("６超白　12A 12a") == ("6超白", "12a")
    assert find.hit(["随便"], ()) is True
    assert find.hit(["6 超白钢化", "１２Ａ"], find.terms("12a 超白钢"))
    assert not find.hit(["6超", "白"], find.terms("超白")), "几段之间不连着比"
    rows = [{"n": "金晶"}, {"n": "奥华"}]
    assert find.keep(rows, "", lambda r: [r["n"]]) == rows and find.keep(rows, "奥", lambda r: [r["n"]]) == [rows[1]]


# ---------------------------------------------------------------- 小窗的格子与存

def _values(form: dict) -> dict:
    """小窗不改一格直接点确认交回来的那几格（同 `FieldsDialog.values`：藏着的不交、数是字、list 是几个名字）。"""
    now = {f["key"]: f["value"] for f in form["fields"]}
    out = {}
    for f in form["fields"]:
        if f["shown_when"]:
            other, wanted = f["shown_when"]
            if now.get(other) not in wanted:
                continue
        out[f["key"]] = list(f["value"]) if f["kind"] == "list" else f["value"]
    return out


def test_adding_and_editing_a_unit_price_through_the_window(conn, monkeypatch):
    _editor(monkeypatch)
    book = _book(conn, "价目表 1")
    form = agreed.item_form()
    assert (form["title"], form["ok"]) == ("新增单价", "新增")
    assert [f["name"] for f in form["fields"]] == ["配置怎么对", "配置", "厚度mm", "单片面积下限㎡", "单片面积上限㎡",
                                                   "单价（元/㎡）", "最小计费面积㎡"]
    assert [code for code, _zh in form["fields"][0]["options"]] == ["exact", "contains"], "高级写法平时不摆"
    assert agreed.save_item(conn, book, {"mode": "exact", "config": "", "unit_price": "1"}) == (False, "配置没填。")
    assert agreed.save_item(conn, book, {"mode": "exact", "config": "x", "unit_price": "贵"}) == \
        (False, "「单价」要是数。")
    assert agreed.save_item(conn, book, {"mode": "exact", "config": "x", "unit_price": "-1"})[0] is False
    assert agreed.save_item(conn, book, {"mode": "exact", "config": "x", "unit_price": ""}) == (False, "单价要大于 0。")
    assert agreed.save_item(conn, book, {"mode": "exact", "config": "x", "unit_price": "9", "area_min_m2": "3",
                                         "area_max_m2": "1"}) == (False, "面积下限比上限大。")
    ok, _said = agreed.save_item(conn, book, {"mode": "contains", "config": "6+12A", "thickness_mm": "6",
                                              "unit_price": "1,280", "area_max_m2": "2", "min_charge_m2": "0.5"})
    assert ok
    row = _items(conn, book)[0]
    assert (row["product_config"], row["config_pattern"]) == ("", re.escape("6+12A"))
    assert agreed.item_sentence(row) == "配置里有「6+12A」的，厚 6mm，单片 2 ㎡以内：1280 元/㎡，单片不足 0.5 ㎡按 0.5 ㎡算"
    # 摆出来再原样存：一格没变
    form = agreed.item_form(row)
    assert (form["title"], form["ok"]) == ("修改单价", "修改")
    assert _values(form) == {"mode": "contains", "config": "6+12A", "thickness_mm": "6", "area_min_m2": "",
                             "area_max_m2": "2", "unit_price": "1280", "min_charge_m2": "0.5"}
    assert agreed.save_item(conn, book, _values(form), row["id"]) == (False, books.UNCHANGED)
    # 改成一模一样 + 清掉面积上限（空 = 不限）
    values = dict(_values(form), mode="exact", config="6超白钢化", area_max_m2="")
    assert agreed.save_item(conn, book, values, row["id"]) == (True, "已修改这一条单价。")
    row = _items(conn, book)[0]
    assert (row["product_config"], row["config_pattern"], row["area_max_m2"]) == ("6超白钢化", "", None)
    # 已经是复杂正则的那一条：多一项「高级写法」，原样带着
    rid = _item(conn, book, "", 99, config_pattern="^8.*钢化$")
    form = agreed.item_form(next(r for r in _items(conn, book) if r["id"] == rid))
    assert [code for code, _zh in form["fields"][0]["options"]] == ["exact", "contains", "regex"]
    assert _values(form)["mode"] == "regex" and _values(form)["config"] == "^8.*钢化$"
    assert agreed.save_item(conn, book, dict(_values(form), config="["), rid) == (False, "高级写法程序读不懂。")


def test_adding_and_editing_an_extra_charge_through_the_window(conn, monkeypatch):
    _editor(monkeypatch)
    book = _book(conn, "价目表 1")
    form = agreed.rule_form()
    assert (form["title"], form["ok"]) == ("新增另加的费用", "新增")
    assert _values(form) == {"name": "", "when": "every", "kind": "per_m2", "amount": ""}, "条件那几格只在「符合条件的行」时摆"
    base = {"name": "x", "kind": "per_m2", "amount": "5"}
    assert agreed.save_rule(conn, book, dict(base, when="once")) == (False, "整单一次只能选一口价。")
    assert agreed.save_rule(conn, book, dict(base, when="every", kind="fixed")) == (False, "一口价不带条件就是整单一次。")
    assert agreed.save_rule(conn, book, dict(base, when="cond")) == (False, "条件一格都没填。")
    assert agreed.save_rule(conn, book, dict(base, when="cond", area_min_m2="3", area_max_m2="1")) == \
        (False, "面积下限比上限大。")
    assert agreed.save_rule(conn, book, dict(base, when="cond", length_min_m="长")) == (False, "「长边超过m」要是数。")
    assert agreed.save_rule(conn, book, dict(base, when="every", name="")) == (False, "规则名没填。")
    assert agreed.save_rule(conn, book, dict(base, when="every", amount="")) == (False, "金额要大于 0。")
    ok, _said = agreed.save_rule(conn, book, {
        "name": "超长加价", "when": "cond", "kind": "per_m2", "amount": "8", "words": ["超长", " 加长 "],
        "config_has": "钢化(均质)", "length_min_m": "3", "length_max_m": "6", "area_min_m2": "", "width_max_m": "0"})
    assert ok
    row = agreed.snapshot(conn).rules[book][0]
    assert json.loads(row["condition_json"]) == {"remark_contains": ["超长", "加长"], "config_pattern": re.escape("钢化(均质)"),
                                                 "length_min_m": 3.0, "length_max_m": 6.0}
    assert agreed.rule_sentence(row) == \
        "备注或配置里有「超长」或「加长」，配置里有「钢化(均质)」，长边超过 3 米、不超过 6 米：每㎡加 8 元"
    form = agreed.rule_form(row)
    assert (form["title"], form["ok"]) == ("修改另加的费用", "修改")
    assert _values(form) == {"name": "超长加价", "when": "cond", "words": ["超长", "加长"], "config_has": "钢化(均质)",
                             "area_min_m2": "", "area_max_m2": "", "length_min_m": "3", "length_max_m": "6",
                             "width_min_m": "", "width_max_m": "", "kind": "per_m2", "amount": "8"}
    assert agreed.save_rule(conn, book, _values(form), row["id"]) == (False, books.UNCHANGED)
    # 改成整单一次的一口价：条件清掉
    assert agreed.save_rule(conn, book, {"name": "运费", "when": "once", "kind": "fixed", "amount": "200"}, row["id"]) == \
        (True, "已修改「运费」。")
    row = agreed.snapshot(conn).rules[book][0]
    assert row["condition_json"] == "{}" and agreed.rule_sentence(row) == "整单加 200 元（只收一次）"
    assert _values(agreed.rule_form(row))["when"] == "once"


def test_condition_keys_the_program_does_not_know_survive_an_edit(conn, monkeypatch):
    _editor(monkeypatch)
    book = _book(conn, "价目表 1")
    rid = _rule(conn, book, "老规则", "per_m2", 5, {"以后的新键": [1, 2], "config_pattern": "^8.*"})
    row = agreed.snapshot(conn).rules[book][0]
    form = agreed.rule_form(row)
    assert "config_regex" in [f["key"] for f in form["fields"]] and "config_has" not in [f["key"] for f in form["fields"]]
    assert next(f for f in form["fields"] if f["key"] == "config_regex")["name"] == "配置高级写法"
    assert agreed.save_rule(conn, book, dict(_values(form), config_regex="["), rid) == (False, "配置高级写法程序读不懂。")
    values = dict(_values(form), area_min_m2="2")
    assert agreed.save_rule(conn, book, values, rid)[0] is True
    cond = json.loads(agreed.snapshot(conn).rules[book][0]["condition_json"])
    assert cond == {"以后的新键": [1, 2], "config_pattern": "^8.*", "area_min_m2": 2.0}, "选「符合条件的行」时原样带着"
    assert agreed.save_rule(conn, book, dict(values, when="every"), rid)[0] is True
    assert agreed.snapshot(conn).rules[book][0]["condition_json"] == "{}", "选另两种时清掉"


def test_editing_the_book_itself(conn, monkeypatch):
    _editor(monkeypatch)
    cid = _customer(conn, "冠鲁玻璃")
    book = _book(conn, "价目表 1")
    _item(conn, book)
    snap = agreed.snapshot(conn)
    form = agreed.book_form(snap.books[0], agreed.customer_names(conn))
    assert (form["title"], form["ok"]) == ("改这一本", "修改")
    assert [f["name"] for f in form["fields"]] == ["名字", "给谁用", "用不用"]
    assert form["fields"][1]["options"] == (("", agreed.REST), ("冠鲁玻璃", "冠鲁玻璃"))
    assert _values(form) == {"name": "价目表 1", "customer": "", "enabled": "1"}
    assert agreed.save_book(conn, book, _values(form)) == (False, books.UNCHANGED)
    assert agreed.save_book(conn, book, {"name": "", "customer": "", "enabled": "1"}) == (False, "名字没填。")
    assert agreed.save_book(conn, book, {"name": "x", "customer": "没有这家", "enabled": "1"}) == \
        (False, "客户档案里没有「没有这家」。")
    assert agreed.save_book(conn, book, {"name": cm.COST_BOOK_NAME, "customer": "", "enabled": "1"})[0] is False
    assert agreed.save_book(conn, book, {"name": "冠鲁·合同", "customer": "冠鲁玻璃", "enabled": "0"}) == \
        (True, "已修改价目表「冠鲁·合同」。")
    row = dict(conn.execute("SELECT name, customer_id, enabled FROM price_books WHERE id = ?", (book,)).fetchone())
    assert row == {"name": "冠鲁·合同", "customer_id": cid, "enabled": 0}
    page = agreed.page(agreed.snapshot(conn))
    assert page["books"][0]["cells"] == ("冠鲁·合同", "冠鲁玻璃", "停用"), "停用的照摆在左边、能再改回来"
    log = dict(conn.execute("SELECT action, entity_kind, field, old_value, new_value FROM change_log"
                            " ORDER BY id DESC LIMIT 1").fetchone())
    assert log == {"action": "update_price_book", "entity_kind": "price_books", "field": "名字、给谁用、用不用",
                   "old_value": "价目表 1", "new_value": "冠鲁·合同"}


def test_a_book_whose_customer_is_gone_does_not_quietly_become_everyones(conn, monkeypatch):
    _editor(monkeypatch)
    cid = _customer(conn, "丙玻璃")
    book = _book(conn, "丙·合同", customer_id=cid)
    _item(conn, book)
    conn.execute("DELETE FROM customers WHERE id = ?", (cid,))
    conn.commit()
    snap = agreed.snapshot(conn)
    page = agreed.page(snap)
    assert page["books"][0]["cells"] == ("丙·合同", "未提供", "客户档案里没有了")
    assert page["head"] == "丙·合同（客户档案里没有了）"
    form = agreed.book_form(snap.books[0], agreed.customer_names(conn))
    who = form["fields"][1]
    assert who["value"] == agreed.KEEP_CUSTOMER and who["options"][-1] == (agreed.KEEP_CUSTOMER, "客户档案里没有了")
    assert agreed.save_book(conn, book, dict(_values(form), name="丙·老合同"))[0] is True
    assert conn.execute("SELECT customer_id FROM price_books WHERE id = ?", (book,)).fetchone()[0] == cid, \
        "只改了名字，挂着的客户不许跟着清掉"


# ---------------------------------------------------------------- 改已有的一条：权限、校验、更改记录

def test_editing_needs_the_price_capability_but_adding_does_not(conn, monkeypatch):
    _editor(monkeypatch, False)
    book = _book(conn, "价目表 1")
    assert books.add_item(conn, book, product_config="x", unit_price=9)[0] is True, "新增照旧（能看价的人都能加）"
    assert books.add_rule(conn, book, name="r", kind="per_m2", amount=1)[0] is True
    item = _items(conn, book)[0]["id"]
    rule = _rules(conn, book)[0]["id"]
    for got in (books.update_item(conn, item, unit_price=10), books.update_rule(conn, rule, amount=2),
                books.update_book(conn, book, name="y")):
        assert got == (False, books.NO_PRICE_EDIT)
    assert _items(conn, book)[0]["unit_price"] == 9
    assert conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0] == 0


def test_update_only_touches_what_was_given_and_never_logs_prices(conn, monkeypatch):
    _editor(monkeypatch)
    book = _book(conn, "价目表 1")
    item = _item(conn, book, "6厚钢化", 128.0, thickness_mm=6, area_min_m2=1)
    rule = _rule(conn, book, "打孔费", "per_hole", 5, {"remark_contains": ["打孔"]})
    assert books.update_item(conn, item, unit_price=131.5) == (True, "已修改这一条单价。")
    row = _items(conn, book)[0]
    assert (row["product_config"], row["thickness_mm"], row["area_min_m2"], row["unit_price"]) == ("6厚钢化", 6, 1, 131.5)
    assert books.update_item(conn, item, unit_price=131.5) == (False, books.UNCHANGED)
    assert books.update_item(conn, item, unit_price=0) == (False, "单价要大于 0。")
    assert books.update_item(conn, item, area_min_m2=0, thickness_mm=0)[0] is True, "0 = 不限（存成空）"
    row = _items(conn, book)[0]
    assert (row["thickness_mm"], row["area_min_m2"]) == (None, None)
    assert books.update_item(conn, 99999, unit_price=1) == (False, books.ROW_GONE)
    assert books.update_item(conn, "x", unit_price=1) == (False, books.ROW_GONE)

    assert books.update_rule(conn, rule, amount=6) == (True, "已修改「打孔费」。")
    got = _rules(conn, book)[0]
    assert (got["name"], got["kind"], got["amount"], got["enabled"]) == ("打孔费", "per_hole", 6, 1)
    assert json.loads(got["condition_json"]) == {"remark_contains": ["打孔"]}, "没给条件就不动条件"
    assert books.update_rule(conn, rule, amount=6) == (False, books.UNCHANGED)
    assert books.update_rule(conn, rule, kind="没有的") == (False, "没有这种计价方式。")
    assert books.update_rule(conn, rule, condition={"config_pattern": "["}) == (False, "配置的高级写法程序读不懂。")
    assert books.update_rule(conn, rule, name="钻孔费", condition={}) == (True, "已修改「钻孔费」。")
    assert books.update_rule(conn, 99999, amount=1) == (False, books.ROW_GONE)

    logs = [dict(r) for r in conn.execute(
        "SELECT action, entity_kind, entity_id, field, old_value, new_value, note FROM change_log ORDER BY id")]
    assert [(l["action"], l["entity_kind"], l["entity_id"], l["field"], l["old_value"]) for l in logs] == [
        ("update_price_row", "price_items", item, "单价", "6厚钢化"),
        ("update_price_row", "price_items", item, "厚度、面积下限", "6厚钢化"),
        ("update_price_row", "price_rules", rule, "金额", "打孔费"),
        ("update_price_row", "price_rules", rule, "名字、什么时候加", "打孔费"),
    ]
    assert all(l["note"] == f"价目表 {book}" and l["new_value"] == "" for l in logs)
    assert not any(n in json.dumps(logs, ensure_ascii=False) for n in ("128", "131.5")), "更改记录不记价钱"
    from bll.store.changelog import ACTION_ZH

    assert ACTION_ZH["update_price_row"] == "改约定价条目" and ACTION_ZH["update_price_book"] == "改价目表"


def test_the_cost_model_book_is_not_edited_from_here(conn, monkeypatch):
    _editor(monkeypatch)
    cost = _book(conn, cm.COST_BOOK_NAME)
    cell = _rule(conn, cost, "中空 12A", "per_m2", 45, {"charge": "insulate"})
    params = _rule(conn, cost, cp.ROW_NAME, "per_m2", 0, {"params_of": cp.PARAMS_OF})
    item = _item(conn, cost, "不该有的", 1)
    plain = _book(conn, "价目表 1")
    stray = _rule(conn, plain, "混进来的格子", "per_m2", 1, {"charge": "hole"})
    for got in (books.update_rule(conn, cell, amount=46), books.update_rule(conn, params, amount=1),
                books.update_item(conn, item, unit_price=2), books.update_book(conn, cost, name="x"),
                books.update_rule(conn, stray, amount=2)):
        assert got == (False, books.COST_NOT_HERE)
    assert agreed.snapshot(conn).books[0]["id"] == plain and len(agreed.snapshot(conn).books) == 1


def test_adding_a_rule_takes_a_whole_condition(conn):
    """老的 `trigger=`（一个触发词）2026-12-06 随老面板删了：条件一律整份给。"""
    book = _book(conn, "价目表 1")
    assert books.add_rule(conn, book, name="a", kind="per_m2", amount=1,
                          condition={"remark_contains": ["异形"]}) == (True, "已添加「a」。")
    with pytest.raises(TypeError):
        books.add_rule(conn, book, name="z", kind="per_m2", amount=1, trigger="异形")
    assert books.add_rule(conn, book, name="b", kind="per_m2", amount=1,
                          condition={"length_min_m": 3, "config_pattern": "夹胶"})[0] is True
    assert books.add_rule(conn, book, name="c", kind="per_m2", amount=1, condition={"config_pattern": "["}) == \
        (False, "配置的高级写法程序读不懂。")
    assert books.add_rule(conn, book, name="d", kind="per_m2", amount=1,
                          condition={"width_min_m": 3, "width_max_m": 2}) == (False, "短边下限比上限大。")
    conds = [json.loads(r["condition_json"]) for r in _rules(conn, book)]
    assert conds == [{"remark_contains": ["异形"]}, {"length_min_m": 3, "config_pattern": "夹胶"}]
    assert all(r["enabled"] == 1 for r in _rules(conn, book))


# ---------------------------------------------------------------- 堵洞：删价目行删不到的三种行

def test_delete_price_rows_keeps_brand_rows_the_params_row_and_retired_cells(conn, monkeypatch):
    _editor(monkeypatch)
    cost = _book(conn, cm.COST_BOOK_NAME)
    cat = _rule(conn, cost, "类别", "per_ton", None, {"charge": "mat_cat", "cat": "c1"})
    brand = _rule(conn, cost, "品牌", "per_ton", 1700, {"charge": "mat_price", "cat": "c1", "brand": "金晶"})
    params = _rule(conn, cost, cp.ROW_NAME, "per_m2", 0, {"params_of": cp.PARAMS_OF})
    retired = _rule(conn, cost, "raw_glass 超白 6", "per_ton", 1700, {"charge": "raw_glass"})
    fee = _rule(conn, cost, "insulate 12", "per_m2", 45, {"charge": "insulate"})
    plain = _book(conn, "价目表 1")
    rule = _rule(conn, plain, "打孔费", "per_hole", 5)
    said = engine.delete_price_rows(conn, "price_rules", [cat, brand, params, retired, fee, rule, 99999])
    assert said == (f"已删除 1 条加工费（编号 {fee}）。已删除 1 条另加的费用（编号 {rule}）。"
                    f"编号 {cat} 是流动价格表的行，这里没有删。编号 {brand} 是流动价格表的行，这里没有删。"
                    "「成本模型系数」那一行不能删。"
                    f"编号 {retired} 是留给还没升级的电脑用的老格子，没有删。"
                    "编号 99999 已经不在了。")
    left = {int(r[0]) for r in conn.execute("SELECT id FROM price_rules")}
    assert left == {cat, brand, params, retired}
    assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'delete_price_row'").fetchone()[0] == 2
    assert engine.delete_price_rows(conn, "price_rules", [params]) == "「成本模型系数」那一行不能删。一条都没有删。"
    assert engine.delete_price_rows(conn, "price_rules", [cat]) == f"编号 {cat} 是流动价格表的行，这里没有删。一条都没有删。"


# ---------------------------------------------------------------- 流动价格表的搜索、调价单窗的厂家下拉

@pytest.fixture
def brands(conn, monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    monkeypatch.setattr(bt, "_today", lambda: TODAY)
    rid, _ = bt.add_category(conn, "raw_glass", "8mm-12mm超白", glass="超白", thickness_min=8, thickness_max=12)
    c1 = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    bt.add_brand(conn, c1, "金晶", 1700)
    other, _ = bt.add_brand(conn, c1, "其他", 1650, members=["奥华", "咸宁"])
    rid, _ = bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)
    c2 = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    bt.add_brand(conn, c2, "金晶", 2650)
    bt.add_brand(conn, c2, "奥华")
    bt.add_category(conn, "raw_glass", "22超白", glass="超白", thickness_min=22, thickness_max=22)
    return {"conn": conn, "other": other}


def _cells(rows):
    return [r["cells"][:3] for r in rows]


def test_searching_the_brand_table(brands):
    blocks = bt.table(brands["conn"], TODAY)
    full = bt.flat_rows(blocks)
    assert bt.flat_rows(blocks, query="") == full and bt.flat_rows(blocks, query="   ") == full
    assert _cells(full) == [("1", "8mm-12mm超白", "金晶"), ("2", "", "其他"), ("3", "19超白", "金晶"),
                            ("4", "", "奥华"), ("5", "22超白", "")]
    # 类别名对上：这一类全摆；收着的「其他」照旧收着
    assert _cells(bt.flat_rows(blocks, query="19")) == [("3", "19超白", "金晶"), ("4", "", "奥华")]
    # 品牌名对上：类别名落在摆出来的第一行、序号照原表
    assert _cells(bt.flat_rows(blocks, query="其他")) == [("2", "8mm-12mm超白", "其他")]
    # 成员被搜到：「其他」那一行照摆，下面只摆搜到的那一个；另一类里单列着的同名品牌也在
    got = bt.flat_rows(blocks, query="奥华")
    assert _cells(got) == [("2", "8mm-12mm超白", "其他"), ("", "", "　奥华"), ("4", "19超白", "奥华")]
    assert [r.get("hit") for r in got] == [None, True, None]
    # 几个词都要有（类别名 + 成员名）
    assert _cells(bt.flat_rows(blocks, query="8MM 咸宁")) == [("2", "8mm-12mm超白", "其他"), ("", "", "　咸宁")]
    assert bt.flat_rows(blocks, query="19 咸宁") == []
    # 展开着、「其他」自己对上的：成员全摆（同不搜的时候）
    opened = bt.flat_rows(blocks, expanded={brands["other"]}, query="其他")
    assert _cells(opened) == [("2", "8mm-12mm超白", "其他"), ("", "", "　奥华"), ("", "", "　咸宁")]
    assert all("hit" not in r for r in opened)
    # 还没有品牌的空类别，类别名对上才摆；不搜价
    assert _cells(bt.flat_rows(blocks, query="22")) == [("5", "22超白", "")]
    assert bt.flat_rows(blocks, query="1700") == [] and bt.flat_rows(blocks, query="2650") == []


def test_the_notice_window_gets_the_brands(brands):
    assert books.cost_suppliers(brands["conn"]) == bt.suppliers(bt.rows(brands["conn"]))
    assert "金晶" in books.cost_suppliers(brands["conn"])


def test_the_fee_table_search_columns_are_the_name_and_the_supplier():
    assert [books.COST_COLUMNS[i] for i in books.COST_FIND_COLS] == ["哪一格", "厂家"]
