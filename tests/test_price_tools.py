"""明言AI 维护价目表的六个工具（2026-12-06「价目表维护」模式，`bll/ai/price_tools.py` + `bll/pricing/brand_ops.py`）。

用户 2026-12-06 要明言AI 能在报价页「价目表」那一段帮人找条目、改价钱、整理流动价格、加工费、约定价、本厂参数。锁的事：

- **登记**：六个都在「报价与价目表」那一组的末尾（前面八个的先后不动）；四个写工具恒弹确认卡（新增也弹）、都有那一句
  （`brief`）与弹卡之前的检查（`precheck`）；成本价那几个要「维护价格」；
- **搜价目表**：一个词搜流动价格、加工费、约定价，每条读成一句、说在不在用；成本价两处只给有「维护价格」的人搜，
  没有的人照样搜得到约定价、并被告知没搜哪两处；
- **改流动价格表**：按「类别名 + 品牌名」指，对不上、重名不猜；一次几处、后一处认得前一处的结果；卡上那一句与执行同源
  （`brand_ops.plan` / `run`），排计划不写库；全做不了不弹卡；
- **加工费加一格**：认中文类别名与格名、能照已有的一格填；一样的一格不加（不弹卡）；价在流动价格表里的几类不许加；
- **存约定价**：新增能看价的都能加，改已有的要「维护价格」；价目表按名字找、对不上不猜；卡上读成的那一句就是存进去的那一条；
- **本厂参数**：只换交来的几项、别的照旧；**不带利润系数老表**（库里存着的原样留着）；值不对、和现在一样不弹卡；
- **堵洞**：`price_books` 不再列成本模型那本的内部编号；`price_rows_delete` 全是这条路不删的行时不弹卡；
  `cost_price_update` 的行号指不到流动价格表的类别行；
- 句子是事实陈述：句号结尾，不带参数名、工具英文名、箭头。

全部落在 `tmp_path` 的临时 SQLite 上，零联网。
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

from bll.ai import biz_tools, price_tools as pt  # noqa: E402
from bll.ai.tool_brief import Brief  # noqa: E402
from bll.ai.tools import TOOL_GROUPS, TOOLS  # noqa: E402
from bll.pricing import agreed, books, brand_ops, brand_table as bt  # noqa: E402
from bll.pricing import company_params as cp  # noqa: E402
from bll.pricing import price_updates as pu  # noqa: E402
from bll.store import db  # noqa: E402
from tests.test_no_arrow_literals import _PICTO  # noqa: E402
from tests.test_no_hints_ui import _is_name, _reminder_marker, _tail_marker  # noqa: E402

NEW_TOOLS = ("price_search", "price_lookup", "brand_table_edit", "cost_cell_add", "agreed_price_save",
             "cost_params", "cost_params_update", "wl_price_draft", "price_adjust_add_version")
WRITERS = ("brand_table_edit", "cost_cell_add", "agreed_price_save", "cost_params_update")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "prices.db"))
    yield c
    c.close()


@pytest.fixture
def editor(monkeypatch):
    """有「维护价格」、能看价。"""
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)


@pytest.fixture
def viewer(monkeypatch):
    """能看价、没有「维护价格」。"""
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)


@pytest.fixture
def blind(monkeypatch):
    """看不了价，也没有「维护价格」。"""
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)


def _brands(conn) -> dict:
    """流动价格表：8mm-12mm超白（金晶 1700 缺省、其他 1650 含奥华与咸宁）、胶片PVB（国产 20）。"""
    out = {}
    rid, said = bt.add_category(conn, "raw_glass", "8mm-12mm超白", glass="超白", thickness_min=8, thickness_max=12)
    assert rid is not None, said
    glass = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    out["金晶"], _ = bt.add_brand(conn, glass, "金晶", 1700)
    out["其他"], _ = bt.add_brand(conn, glass, "其他", 1650, members=["奥华", "咸宁"])
    bt.set_default(conn, glass, "金晶")
    rid, _ = bt.add_category(conn, "pvb", "胶片PVB")
    pvb = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    out["国产"], _ = bt.add_brand(conn, pvb, "国产", 20)
    return out


def _fees(conn) -> int:
    rid, said = pu.add_cell(conn, "insulate", {"spacer_mm": 12, "length_max_m": 6}, 23)
    assert rid is not None, said
    return rid


def _agreed(conn) -> dict:
    """约定价：标准价目表（其余客户用；6厚钢化 128、8厚钢化 150、另加「异形加价」15%）、恒大（给恒大地产；一条单价）。"""
    std = int(conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid)
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6厚钢化', 128)", (std,))
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8厚钢化', 150)", (std,))
    conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                 " VALUES(?, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
                 (std, json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False)))
    cid = int(conn.execute("INSERT INTO customers(name) VALUES('恒大地产')").lastrowid)
    own = int(conn.execute("INSERT INTO price_books(name, customer_id, enabled) VALUES('恒大', ?, 1)", (cid,)).lastrowid)
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6+12A+6 钢化中空', 185)",
                 (own,))
    conn.commit()
    return {"std": std, "own": own}


def _line(conn, category: str, brand: str):
    blk = next(b for b in bt.table(conn) if b.name == category)
    return next((bl for bl in blk.brands if bl.brand == brand), None)


def _rows(brief: Brief) -> dict:
    return {r.name: r.value for r in brief.rows}


def _plain(brief: Brief, tool: str) -> None:
    """那一句是事实陈述：句号结尾，上屏的字里没有参数名、工具英文名、箭头、「下一步」「提醒」的记号。"""
    assert isinstance(brief, Brief) and brief.said.strip() and brief.said.endswith("。"), (tool, brief)
    assert not brief.title or _is_name(brief.title), brief.title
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
        assert not _PICTO.search(text) and not _tail_marker(text) and not _reminder_marker(text), text


# ================================================================ 登记

def test_the_six_tools_sit_at_the_end_of_the_pricing_group():
    names = TOOL_GROUPS["pricing"][2]
    assert names[:8] == ("quote_preview", "quote_from_text", "quote_save", "price_books", "price_rows_delete",
                         "brand_prices", "cost_cells", "cost_price_update"), "前面八个的先后不动（前缀缓存）"
    assert names[8:] == NEW_TOOLS
    assert all(name in TOOLS for name in NEW_TOOLS)
    assert "只有管理员" not in TOOL_GROUPS["pricing"][1]


def test_writers_always_ask_and_say_what_they_do():
    for name in WRITERS:
        spec = TOOLS[name]
        assert spec.readonly is False and spec.asks is True, f"{name}：价目表的改动恒弹确认卡，新增也弹"
        assert spec.brief is not None and spec.precheck is not None and spec.preview is None, name
    for name in ("price_search", "cost_params"):
        assert TOOLS[name].readonly is True
    assert TOOLS["price_lookup"].readonly is True, "联动调价单价是只读工具（数字程序算，模型不碰钱）"
    assert TOOLS["wl_price_draft"].readonly is False and TOOLS["wl_price_draft"].asks is False, \
        "出草案只产一份文件（登记成转格式产物交进对话）、不动台账，不弹确认卡（2026-11-05「只新增的直接做」）"
    assert TOOLS["wl_price_draft"].brief is not None, "工具条上摆那一句"
    add = TOOLS["price_adjust_add_version"]
    assert add.readonly is False and add.asks is True, "给台账加一版是改已有的台账，弹确认卡"
    assert add.requires_cap == "price.edit" and add.brief is not None and add.precheck is not None
    for name in ("price_lookup", "wl_price_draft", "price_adjust_add_version"):
        assert TOOLS[name].needs_data == "price_adjust", "只给公司库里有联动调价台账的厂摆"
    for name in ("brand_table_edit", "cost_cell_add", "cost_params", "cost_params_update"):
        assert TOOLS[name].requires_cap == "price.edit", name
    assert TOOLS["agreed_price_save"].requires_cap == "", "没有「维护价格」的人也能加约定价（改已有的在工具里判）"
    assert TOOLS["price_search"].requires_cap == "", "没有「维护价格」的人照样搜得到约定价"
    assert set(WRITERS) < set(pt.PRICE_WRITE_TOOLS) and all(not TOOLS[n].readonly for n in pt.PRICE_WRITE_TOOLS)
    assert TOOLS["price_rows_delete"].precheck is not None


def test_each_has_a_chinese_name_and_the_strong_model_list_has_them():
    from bll.ai.tool_names import tool_name_zh

    assert [tool_name_zh(n) for n in NEW_TOOLS] == ["搜价目表", "查联动调价单价", "改流动价格表", "加工费加一格",
                                                    "存约定价", "查看本厂参数", "改本厂参数", "出调价书草案",
                                                    "加一版联动调价"]
    text = (ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8")
    heavy = text.split("heavy_tools:")[1].split("# 五、")[0]
    for name in ("price_search", "cost_price_update", "brand_table_edit", "cost_cell_add", "agreed_price_save",
                 "cost_params_update", "price_lookup", "price_adjust_add_version"):
        assert f"  - {name}" in heavy, name


# ================================================================ 搜价目表

def test_search_reads_every_hit_as_a_sentence(conn, editor):
    ids = _brands(conn)
    fee = _fees(conn)
    _agreed(conn)
    out = json.loads(pt.price_search(conn, {"keyword": "金晶"}))
    assert out["找到"] == 1
    hit = out["条目"][0]
    assert hit == {"在哪": "流动价格", "编号": ids["金晶"], "类别": "8mm-12mm超白", "品牌": "金晶",
                   "读作": "「8mm-12mm超白」金晶：1700 元/吨，这一类的缺省品牌", "在用": "在用"}
    # 「其他」里包含的品牌搜得到，说清价同「其他」；「其他」那一行自己没对上就不重复列
    member = json.loads(pt.price_search(conn, {"keyword": "奥华"}))["条目"]
    assert [m["读作"] for m in member] == ["「8mm-12mm超白」的「其他」里包含「奥华」，价同「其他」：1650 元/吨"]
    # 空格隔开的几个词都要有
    both = json.loads(pt.price_search(conn, {"keyword": "超白 其他"}))["条目"]
    assert [b["品牌"] for b in both] == ["其他"] and "包含：奥华、咸宁" in both[0]["读作"]
    # 加工费
    fees = json.loads(pt.price_search(conn, {"keyword": "中空", "where": "fees"}))["条目"]
    assert fees == [{"在哪": "加工费", "编号": fee, "读作": fees[0]["读作"], "在用": "在用"}]
    assert fees[0]["读作"].endswith("：23 元/㎡") and "12" in fees[0]["读作"]
    # 约定价：单价、另加的费用各读成那一页上的那一句，带是哪一张价目表、在不在用
    got = json.loads(pt.price_search(conn, {"keyword": "6厚"}))["条目"]
    assert got == [{"在哪": "约定价 · 单价", "编号": 1, "价目表": "标准价目表（其余客户）", "读作": "6厚钢化：128 元/㎡",
                    "在用": "在用"}]
    fee_hit = json.loads(pt.price_search(conn, {"keyword": "异形"}))["条目"]
    assert fee_hit[0]["在哪"] == "约定价 · 另加的费用" and fee_hit[0]["读作"] == "「异形加价」备注或配置里有「异形」：加基价的 15%"
    # 靠价目表的名字 / 给谁用对上的：只交这张表自己一条，不把整张倒出来
    book = json.loads(pt.price_search(conn, {"keyword": "恒大地产"}))["条目"]
    assert len(book) == 1 and book[0]["在哪"] == "约定价 · 价目表" and book[0]["价目表"] == "恒大（恒大地产）"
    assert book[0]["读作"] == "价目表「恒大」，给恒大地产用，单价 1 条、另加的费用 0 条"


def test_search_can_be_narrowed_and_capped(conn, editor):
    _brands(conn)
    _fees(conn)
    _agreed(conn)
    only = json.loads(pt.price_search(conn, {"keyword": "钢化", "where": "books"}))
    assert {h["在哪"] for h in only["条目"]} == {"约定价 · 单价"} and only["找到"] == 3
    assert json.loads(pt.price_search(conn, {"keyword": "钢化", "where": "约定价"})) == only, "也认中文名"
    capped = json.loads(pt.price_search(conn, {"keyword": "钢化", "where": "books", "limit": 2}))
    assert len(capped["条目"]) == 2 and capped["没列出的"] == "还有 1 条没列出来"
    assert pt.price_search(conn, {"keyword": "  "}) == "没给要找的词。"
    assert pt.price_search(conn, {"keyword": "x", "where": "订单"}).startswith("认不出要搜哪一处「订单」")
    assert pt.price_search(conn, {"keyword": "碳纤维"}) == "流动价格、加工费、约定价里没有含「碳纤维」的条目。"


def test_search_finds_a_kind_and_a_row_named_with_its_book(conn, editor):
    """2026-12-06 真模型试跑照出：搜「原片」原先搜不到（只搜类别名、品牌名）、搜「恒大 6+12A+6」原先也搜不到
    （单价那一条不带它所在价目表的名字），模型都要多绕一两次。"""
    ids = _brands(conn)
    _agreed(conn)
    raw = json.loads(pt.price_search(conn, {"keyword": "原片", "where": "brands"}))["条目"]
    assert {h["编号"] for h in raw if "编号" in h} == {ids["金晶"], ids["其他"]}, "种类「原片」搜得到原片那几类"
    assert "胶片" not in json.dumps(raw, ensure_ascii=False)
    assert json.loads(bt_prices(conn, "原片"))["流动价格表"][0]["类别"] == "8mm-12mm超白", "老工具 brand_prices 同一份判据"
    assert json.loads(bt_prices(conn, "８ＭＭ-12mm超白  金晶"))["流动价格表"][0]["品牌"][0]["品牌"] == "金晶", "折全角、认几个词"
    got = json.loads(pt.price_search(conn, {"keyword": "恒大 6+12A+6", "where": "books"}))["条目"]
    assert got == [{"在哪": "约定价 · 单价", "编号": 3, "价目表": "恒大（恒大地产）", "读作": "6+12A+6 钢化中空：185 元/㎡",
                    "在用": "在用"}]
    # 只对上价目表名的：照旧只交这张表自己一条，不把整本当成搜到的条目
    book = json.loads(pt.price_search(conn, {"keyword": "恒大", "where": "books"}))["条目"]
    assert [b["在哪"] for b in book] == ["约定价 · 价目表"]
    # 别家价目表里的同一种配置不算（「恒大」落在别处、「8厚」落在标准价目表上，拼不成一条）
    assert pt.price_search(conn, {"keyword": "恒大 8厚", "where": "books"}).startswith("约定价里没有含")


def bt_prices(conn, keyword: str) -> str:
    from bll.ai import biz_tools
    return biz_tools.brand_prices(conn, {"keyword": keyword})


def test_search_keeps_cost_prices_from_people_without_price_edit(conn, editor, monkeypatch):
    _brands(conn)
    _fees(conn)
    _agreed(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    out = json.loads(pt.price_search(conn, {"keyword": "钢化"}))
    assert {h["在哪"] for h in out["条目"]} == {"约定价 · 单价"}
    assert out["没搜的"] == "流动价格与加工费是内部成本价，这个账号没有「维护价格」权限，没有搜"
    assert "1700" not in pt.price_search(conn, {"keyword": "金晶"})
    assert pt.price_search(conn, {"keyword": "金晶", "where": "brands"}) == books.NO_PRICE_EDIT
    assert pt.price_search(conn, {"keyword": "中空", "where": "fees"}) == books.NO_PRICE_EDIT
    # 看不了价：约定价也不搜
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    said = pt.price_search(conn, {"keyword": "钢化"})
    assert "128" not in said and "没有搜" in said and not said.startswith("{")


def test_search_stops_at_the_role_gate(conn, editor, monkeypatch):
    from bll.auth import features

    _agreed(conn)
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "pricing.prices")
    said = pt.price_search(conn, {"keyword": "钢化"})
    assert said == features.hidden_said("pricing.prices") + "。" and "128" not in said
    for name in WRITERS:
        held = TOOLS[name].handler(conn, {})
        assert held.startswith(features.hidden_said("pricing.prices")), name
        assert TOOLS[name].precheck(conn, {}) == held, "弹卡之前就回同一句"


# ================================================================ 改流动价格表

def test_add_a_brand_by_names(conn, editor):
    _brands(conn)
    args = {"ops": [{"op": "add_brand", "category": "胶片PVB", "brand": "杜邦", "amount": 35}]}
    brief = pt.brief_brand_table_edit(conn, args)
    assert brief.said == "给流动价格表「胶片PVB」这一类加一个品牌「杜邦」，价 35 元/㎡/张。"
    assert brief.title == "加一个品牌" and _rows(brief) == {"哪一类": "胶片PVB", "品牌": "杜邦", "价格": "35 元/㎡/张"}
    _plain(brief, "brand_table_edit")
    assert _line(conn, "胶片PVB", "杜邦") is None, "排计划、出那一句都不写库"
    assert pt.precheck_brand_table_edit(conn, args) == ""
    assert pt.brand_table_edit(conn, args) == "已在「胶片PVB」里加「杜邦」。"
    assert _line(conn, "胶片PVB", "杜邦").amount == 35
    # 没说价就不写：先空着，卡上照实说
    blank = {"ops": [{"op": "add_brand", "category": "胶片PVB", "brand": "首诺"}]}
    assert pt.brief_brand_table_edit(conn, blank).said == "给流动价格表「胶片PVB」这一类加一个品牌「首诺」，价先空着。"
    pt.brand_table_edit(conn, blank)
    assert _line(conn, "胶片PVB", "首诺").amount is None


def test_split_out_merge_back_default_rename_and_delete(conn, editor):
    _brands(conn)
    split = {"ops": [{"op": "split_out", "category": "8mm-12mm超白", "brand": "奥华", "amount": 1720}]}
    brief = pt.brief_brand_table_edit(conn, split)
    assert brief.said == "把「奥华」从「8mm-12mm超白」的「其他」里单列出来，价 1720 元/吨（「其他」现在 1650 元/吨）。"
    assert brief.title == "单列出来"
    _plain(brief, "brand_table_edit")
    assert pt.brand_table_edit(conn, split) == "已把「奥华」从「其他」里单列出来。"
    assert _line(conn, "8mm-12mm超白", "奥华").amount == 1720
    assert _line(conn, "8mm-12mm超白", "其他").members == ["咸宁"]

    default = {"ops": [{"op": "set_default", "category": "8mm-12mm超白", "brand": "奥华"}]}
    assert pt.brief_brand_table_edit(conn, default).said == "把「8mm-12mm超白」的缺省品牌从「金晶」改成「奥华」。"
    assert pt.brand_table_edit(conn, default) == "「8mm-12mm超白」缺省用「奥华」。"

    rename = {"ops": [{"op": "rename_brand", "category": "胶片PVB", "brand": "国产", "new_name": "国产普通"}]}
    assert pt.brief_brand_table_edit(conn, rename).said == "把「胶片PVB」里的「国产」改名「国产普通」。"
    assert pt.brand_table_edit(conn, rename) == "已把「国产」改名「国产普通」。"

    merge = {"ops": [{"op": "merge_back", "category": "8mm-12mm超白", "brand": "奥华"}]}
    assert pt.brief_brand_table_edit(conn, merge).said == \
        "把「8mm-12mm超白」里单列的「奥华」（现在 1720 元/吨）并回「其他」（现在 1650 元/吨）。"
    assert pt.brand_table_edit(conn, merge) == "已把「奥华」并回「其他」。"
    assert _line(conn, "8mm-12mm超白", "奥华") is None

    drop = {"ops": [{"op": "delete_brand", "category": "胶片PVB", "brand": "国产普通"}]}
    assert pt.brief_brand_table_edit(conn, drop).said == "删掉流动价格表「胶片PVB」里的品牌「国产普通」（现在 20 元/㎡/张）。"
    assert pt.brand_table_edit(conn, drop) == "已删「国产普通」。"

    whole = {"ops": [{"op": "delete_category", "category": "8mm-12mm超白"}]}
    brief = pt.brief_brand_table_edit(conn, whole)
    assert brief.said == "删掉流动价格表「8mm-12mm超白」这一类，连同它的 2 个品牌：金晶 1700、其他 1650。"
    assert brief.title == "删一类"
    assert pt.brand_table_edit(conn, whole) == "已删「8mm-12mm超白」。"
    assert [b.name for b in bt.table(conn)] == ["胶片PVB"]


def test_several_changes_in_one_go_see_each_other(conn, editor):
    """一次交几处：新加的一类后一处就认得；卡上逐处一行；各处各自提交、各报各的结果。"""
    _brands(conn)
    args = {"ops": [
        {"op": "add_category", "category": "19超白", "kind": "原片", "glass": "超白", "thickness_min": 19,
         "thickness_max": 19, "brands": [{"brand": "金晶", "amount": 2650}, {"brand": "其他"}]},
        {"op": "add_brand", "category": "19超白", "brand": "奥华", "amount": 2600},
        {"op": "set_default", "category": "19超白", "brand": "金晶"},
        {"op": "move", "category": "19超白", "delta": -1},
    ]}
    steps = brand_ops.plan(conn, args["ops"])
    assert [s.why for s in steps] == ["", "", "", ""]
    assert steps[0].said == "给流动价格表加一类「19超白」（原片，超白，厚度 19mm），带品牌：金晶（2650 元/吨）、其他（价先空着）"
    assert steps[3].said == "把流动价格表「19超白」这一类上移 1 位"
    assert [b.name for b in bt.table(conn)] == ["8mm-12mm超白", "胶片PVB"], "排计划不写库"
    brief = pt.brief_brand_table_edit(conn, args)
    assert brief.said == "改流动价格表 4 处。" and len(brief.lines) == 4 and brief.unit == "处"
    _plain(brief, "brand_table_edit")
    said = pt.brand_table_edit(conn, args).splitlines()
    assert said[0] == "流动价格表改了 4 处。"
    assert said[1] == "已加一类「19超白」。已在「19超白」里加「金晶」。已在「19超白」里加「其他」。"
    assert said[2] == "已在「19超白」里加「奥华」。" and said[4] == "已把「19超白」这一类上移 1 位。"
    assert [b.name for b in bt.table(conn)] == ["8mm-12mm超白", "19超白", "胶片PVB"]
    blk = next(b for b in bt.table(conn) if b.name == "19超白")
    assert blk.default == "金晶" and [(bl.brand, bl.amount) for bl in blk.brands] == [("金晶", 2650), ("其他", None),
                                                                                    ("奥华", 2600)]
    # 两三处、句子不长的时候直接写在那一句里
    two = {"ops": [{"op": "rename_brand", "category": "胶片PVB", "brand": "国产", "new_name": "国产普通"},
                   {"op": "set_default", "category": "胶片PVB", "brand": "国产普通"}]}
    assert pt.brief_brand_table_edit(conn, two).said == \
        "改流动价格表 2 处：把「胶片PVB」里的「国产」改名「国产普通」；把「胶片PVB」的缺省品牌设成「国产普通」（原先没设）。"


def test_names_that_do_not_match_are_never_guessed(conn, editor):
    _brands(conn)
    before = [(b.name, [(bl.brand, bl.amount, tuple(bl.members)) for bl in b.brands]) for b in bt.table(conn)]
    cases = [
        ({"op": "add_brand", "category": "超白", "brand": "信义", "amount": 1}, "流动价格表里没有「超白」这一类"),
        ({"op": "delete_brand", "category": "8mm-12mm超白", "brand": "奥华"}, "「奥华」在「其他」里，没有单列"),
        ({"op": "split_out", "category": "8mm-12mm超白", "brand": "金晶"}, "「金晶」已经单列着"),
        ({"op": "split_out", "category": "8mm-12mm超白", "brand": "信义"}, "「8mm-12mm超白」里没有「信义」"),
        ({"op": "add_brand", "category": "8mm-12mm超白", "brand": "咸宁", "amount": 1}, "里已经有「咸宁」了"),
        ({"op": "merge_back", "category": "胶片PVB", "brand": "国产"}, "这一类没有「其他」"),
        ({"op": "set_default", "category": "8mm-12mm超白", "brand": "金晶"}, "和原来一样"),
        ({"op": "add_brand", "category": "胶片PVB", "brand": "杜邦", "amount": "贵"}, "价格要是数"),
        ({"op": "add_category", "category": "22超白", "kind": "原片"}, "原片要选超白还是白玻"),
        ({"op": "add_category", "category": "胶片PVB", "kind": "胶片PVB"}, "已经有「胶片PVB」这一类了"),
        ({"op": "move", "category": "8mm-12mm超白", "delta": -1}, "已经到头了"),
        ({"op": "paint", "category": "胶片PVB"}, "认不出要做哪一样"),
        ("改一下", "不是一步改动"),
    ]
    for raw, why in cases:
        args = {"ops": [raw]}
        held = pt.precheck_brand_table_edit(conn, args)
        assert why in held and held.endswith("没有改。"), (raw, held)
        brief = pt.brief_brand_table_edit(conn, args)
        assert "做不了" in brief.said and why in brief.said, (raw, brief.said)
        assert "没有做" in pt.brand_table_edit(conn, args) and why in pt.brand_table_edit(conn, args), raw
    # 原片有两类时，只说「原片」分不清是哪一类
    bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)
    twin = pt.precheck_brand_table_edit(conn, {"ops": [{"op": "delete_category", "category": "原片"}]})
    assert "有 2 类都对得上「原片」" in twin and "分不清是哪一类" in twin
    bt.delete_category(conn, next(b.cat for b in bt.table(conn) if b.name == "19超白"))
    assert [(b.name, [(bl.brand, bl.amount, tuple(bl.members)) for bl in b.brands]) for b in bt.table(conn)] == before
    assert pt.precheck_brand_table_edit(conn, {}) == "没给要改哪几处，没有改。"
    assert pt.brief_brand_table_edit(conn, {"ops": "全部"}).said == "改流动价格表（没给要改哪几处）。"


def test_one_bad_step_does_not_stop_the_others(conn, editor):
    _brands(conn)
    args = {"ops": [{"op": "add_brand", "category": "胶片PVB", "brand": "杜邦", "amount": 35},
                    {"op": "delete_brand", "category": "胶片PVB", "brand": "首诺"}]}
    assert pt.precheck_brand_table_edit(conn, args) == "", "有一处做得了就弹卡"
    brief = pt.brief_brand_table_edit(conn, args)
    assert brief.said == "改流动价格表 1 处；另有 1 处做不了。"
    assert brief.lines[1].startswith("删掉流动价格表「胶片PVB」里的品牌「首诺」（做不了：「胶片PVB」里没有「首诺」")
    said = pt.brand_table_edit(conn, args).splitlines()
    assert said[0] == "流动价格表改了 1 处，1 处没有做。" and said[1] == "已在「胶片PVB」里加「杜邦」。"
    assert said[2].startswith("删掉流动价格表「胶片PVB」里的品牌「首诺」：没有做，「胶片PVB」里没有「首诺」")


def test_without_price_edit_the_brand_table_stays_shut(conn, editor, monkeypatch):
    _brands(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    args = {"ops": [{"op": "delete_category", "category": "8mm-12mm超白"}]}
    assert pt.brand_table_edit(conn, args) == bt.NOT_ALLOWED == pt.precheck_brand_table_edit(conn, args)
    brief = pt.brief_brand_table_edit(conn, args)
    assert brief.said == "改流动价格表 1 处。" and not brief.rows and not brief.lines, "过不了闸：一个名字一个数都不摆"
    monkeypatch.setattr(books, "can_edit_prices", lambda: True)
    assert len(bt.table(conn)) == 2


def test_names_are_matched_whatever_the_width_or_case(conn, editor):
    _brands(conn)
    blocks = bt.table(conn)
    blk, why = brand_ops.find_category(blocks, "８MM-12mm 超白")
    assert blk is not None and blk.name == "8mm-12mm超白" and why == ""
    line, how, _why = brand_ops.find_brand(blk, " 奥华 ")
    assert line.brand == "其他" and how == "member"
    assert brand_ops.find_brand(blk, "金晶")[1] == "row"
    assert brand_ops.find_category(blocks, "")[1] == "没说是哪一类"
    assert brand_ops.find_category([], "胶片PVB")[1] == "流动价格表还没建"
    assert set(brand_ops.TITLES) == set(TOOLS["brand_table_edit"].parameters["properties"]["ops"]["items"]
                                        ["properties"]["op"]["enum"]), "能做的几样与工具声明的一一对应"


# ================================================================ 加工费加一格

def test_add_a_fee_cell_by_chinese_names(conn, editor):
    like = _fees(conn)
    args = {"charge": "中空", "values": {"间隔条mm": 16, "长边上限（米）": 6}, "amount": 25, "note": "12 月新加"}
    brief = pt.brief_cost_cell_add(conn, args)
    label = pu.label_of({"charge": "insulate", "spacer_mm": 16, "length_max_m": 6})
    assert brief.said == f"给加工费加一格「{label}」，价 25 元/㎡。"
    assert _rows(brief) == {"哪一类": "中空", "间隔条mm": "16", "长边上限（米）": "6", "价格": "25 元/㎡", "备注": "12 月新加"}
    _plain(brief, "cost_cell_add")
    assert pt.precheck_cost_cell_add(conn, args) == ""
    assert pt.cost_cell_add(conn, args) == f"已加一格「{label}」：25 元/㎡。"
    cells = [c for c in pu.book_cells(conn, pu.cost_book_id(conn)) if c.get("spacer_mm") == 16]
    assert len(cells) == 1 and cells[0]["amount"] == 25 and cells[0]["length_max_m"] == 6
    # 一样的一格不加，弹卡之前就说（带现在的价）
    again = pt.precheck_cost_cell_add(conn, args)
    assert again == f"加工费里已经有「{label}」这一格了（现在 25 元/㎡），没有加。" == pt.cost_cell_add(conn, args)
    assert pt.brief_cost_cell_add(conn, args).said.startswith("加工费加一格做不了：加工费里已经有")
    # 照已有的一格填，只写不一样的；不写哪一类就跟那一格
    near = {"like_rule_id": like, "values": {"spacer_mm": 20}, "amount": 27}
    label20 = pu.label_of({"charge": "insulate", "spacer_mm": 20, "length_max_m": 6})
    assert pt.brief_cost_cell_add(conn, near).said == f"给加工费加一格「{label20}」，价 27 元/㎡。"
    assert pt.cost_cell_add(conn, near) == f"已加一格「{label20}」：27 元/㎡。"


def test_fee_cells_that_cannot_be_added_say_why(conn, editor):
    like = _fees(conn)
    before = len(pu.book_cells(conn, pu.cost_book_id(conn)))
    cases = [
        ({"charge": "原片价", "values": {}, "amount": 1700}, "「原片价」的价在流动价格表里，加工费里不加"),
        ({"charge": "PVB 胶片", "amount": 20}, "「PVB 胶片」的价在流动价格表里，加工费里不加"),
        ({"charge": "喷砂", "amount": 5}, "加工费里没有「喷砂」这一类"),
        ({"amount": 5}, "没说加在哪一类"),
        ({"charge": "中空", "values": {"颜色": "黑"}, "amount": 5}, "「中空」这一类没有「颜色」这一格（只有：间隔条mm"),
        ({"charge": "中空", "values": {"间隔条mm": "厚"}, "amount": 5}, "「间隔条mm」要是数"),
        ({"charge": "中空", "values": {"间隔条mm": 9}}, "没给价格"),
        ({"charge": "中空", "values": {"间隔条mm": 9}, "amount": -1}, "金额不能是负数"),
        ({"charge": "打孔", "like_rule_id": like, "amount": 5}, f"编号 {like} 那一格是「中空」的，不是「打孔」的"),
        ({"like_rule_id": 9999, "amount": 5}, "加工费里没有编号 9999 那一格"),
    ]
    for args, why in cases:
        held = pt.precheck_cost_cell_add(conn, args)
        assert why in held and held.endswith("，没有加。"), (args, held)
        assert pt.cost_cell_add(conn, args) == held
        assert why in pt.brief_cost_cell_add(conn, args).said
    assert len(pu.book_cells(conn, pu.cost_book_id(conn))) == before


def test_fee_cells_need_price_edit(conn, editor, monkeypatch):
    _fees(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    args = {"charge": "中空", "values": {"间隔条mm": 16}, "amount": 25}
    assert pt.cost_cell_add(conn, args) == pu.NOT_ADMIN == pt.precheck_cost_cell_add(conn, args)
    brief = pt.brief_cost_cell_add(conn, args)
    assert brief.said == "给加工费加一格。" and not brief.rows


def test_cost_cells_tells_which_slots_a_kind_has(conn, editor):
    """加一格的格名照 `cost_cells` 写：给了哪一类（中文名也认）时多交「条件」与「这一类可填的格」。"""
    rid = _fees(conn)
    out = json.loads(biz_tools.cost_cells(conn, {"charge": "中空"}))
    assert out["共"] == 1 and out["这一类可填的格"] == ["间隔条mm", "长边下限（米）", "长边上限（米）"]
    assert out["格子"][0]["rule_id"] == rid and out["格子"][0]["类别"] == "中空" and out["格子"][0]["单位"] == "元/㎡"
    assert out["格子"][0]["条件"] == {"间隔条mm": 12, "长边上限（米）": 6}
    assert json.loads(biz_tools.cost_cells(conn, {"charge": "insulate"})) == out, "码照旧认"
    assert "条件" not in json.loads(biz_tools.cost_cells(conn, {}))["格子"][0]
    assert biz_tools.cost_cells(conn, {"charge": "喷砂"}).startswith("加工费里没有「喷砂」这一类（有：")
    gone = json.loads(biz_tools.cost_cells(conn, {"charge": "原片价"}))
    assert gone["共"] == 0 and "流动价格表" in gone["不在这里"]


# ================================================================ 存约定价

def test_add_a_price_to_a_book_by_name(conn, editor):
    ids = _agreed(conn)
    args = {"book": "恒大", "items": [{"config": "8+12A+8 钢化中空", "unit_price": 230}]}
    brief = pt.brief_agreed_price_save(conn, args)
    assert brief.said == "给价目表「恒大（恒大地产）」加一条单价「8+12A+8 钢化中空」：230 元/㎡。"
    assert brief.title == "加一条单价" and _rows(brief) == {"价目表": "恒大（恒大地产）", "内容": "8+12A+8 钢化中空：230 元/㎡"}
    _plain(brief, "agreed_price_save")
    assert pt.precheck_agreed_price_save(conn, args) == ""
    assert conn.execute("SELECT COUNT(*) FROM price_items").fetchone()[0] == 3, "排计划不写库"
    assert pt.agreed_price_save(conn, args) == "已在价目表「恒大（恒大地产）」里加一条单价「8+12A+8 钢化中空」：230 元/㎡。"
    saved = agreed.snapshot(conn).items[ids["own"]][-1]
    assert agreed.item_sentence(saved) == _rows(brief)["内容"], "卡上读成的那一句就是存进去的那一条"
    # 「配置里包含」、厚度、面积档、最小计费面积：照约定价页那扇小窗的口径
    wide = {"book": "标准价目表（其余客户）", "items": [{"config": "夹胶", "match": "配置里包含", "thickness_mm": 10,
                                                "area_min_m2": 3, "unit_price": 260, "min_charge_m2": 0.5}]}
    said = pt.brief_agreed_price_save(conn, wide).said
    assert said == ("给价目表「标准价目表（其余客户）」加一条单价「配置里有「夹胶」的，厚 10mm，单片 3 ㎡以上」："
                    "260 元/㎡，单片不足 0.5 ㎡按 0.5 ㎡算。")
    pt.agreed_price_save(conn, wide)
    row = agreed.snapshot(conn).items[ids["std"]][-1]
    assert row["config_pattern"] == "夹胶" and row["thickness_mm"] == 10 and row["min_charge_m2"] == 0.5


def test_change_a_price_reads_the_old_value(conn, editor):
    ids = _agreed(conn)
    args = {"items": [{"id": 1, "unit_price": 130}]}
    brief = pt.brief_agreed_price_save(conn, args)
    assert brief.said == "把价目表「标准价目表（其余客户）」里「6厚钢化」的单价从 128 元/㎡ 改成 130 元/㎡。"
    assert brief.title == "改一条单价"
    assert _rows(brief) == {"价目表": "标准价目表（其余客户）", "现在": "6厚钢化：128 元/㎡", "改成": "6厚钢化：130 元/㎡"}
    _plain(brief, "agreed_price_save")
    assert pt.agreed_price_save(conn, args) == "已改价目表「标准价目表（其余客户）」里的单价，现在是「6厚钢化」：130 元/㎡。"
    row = dict(conn.execute("SELECT product_config, unit_price FROM price_items WHERE id = 1").fetchone())
    assert row == {"product_config": "6厚钢化", "unit_price": 130.0}, "只动给了的那一格"
    # 和现在一样：不弹卡
    assert pt.precheck_agreed_price_save(conn, args).endswith("：没有存，和原来一样。")
    # 点名的那一张里没有这一条：不改
    wrong = {"book": "恒大", "items": [{"id": 1, "unit_price": 99}]}
    assert "这一条不在「恒大（恒大地产）」里" in pt.precheck_agreed_price_save(conn, wrong)
    assert "约定价里没有这一条单价" in pt.precheck_agreed_price_save(conn, {"items": [{"id": 404, "unit_price": 1}]})
    assert ids["std"] == 1


def test_extra_charges_are_added_and_changed(conn, editor):
    ids = _agreed(conn)
    args = {"book": "标准价目表", "fees": [{"name": "打孔", "kind": "按孔", "amount": 5, "words": ["孔"]}]}
    brief = pt.brief_agreed_price_save(conn, args)
    assert brief.said == "给价目表「标准价目表（其余客户）」加一条另加的费用「打孔」：备注或配置里有「孔」，每孔加 5 元。"
    assert brief.title == "加一条另加的费用"
    _plain(brief, "agreed_price_save")
    assert pt.agreed_price_save(conn, args) == \
        "已在价目表「标准价目表（其余客户）」里加一条另加的费用「打孔」：备注或配置里有「孔」，每孔加 5 元。"
    saved = agreed.snapshot(conn).rules[ids["std"]][-1]
    assert saved["kind"] == "per_hole" and agreed.rule_sentence(saved) == _rows(brief)["内容"]
    # 一口价不带条件 = 整单一次
    once = {"book": "标准价目表", "fees": [{"name": "运费", "kind": "一口价", "amount": 200}]}
    assert pt.brief_agreed_price_save(conn, once).said == \
        "给价目表「标准价目表（其余客户）」加一条另加的费用「运费」：整单加 200 元（只收一次）。"
    # 只改金额：什么时候加照旧，读出原来的
    rid = int(saved["id"])
    change = {"fees": [{"id": rid, "amount": 6}]}
    assert pt.brief_agreed_price_save(conn, change).said == \
        "把价目表「标准价目表（其余客户）」里另加的费用「打孔」从「每孔加 5 元」改成「每孔加 6 元」。"
    assert pt.agreed_price_save(conn, change) == \
        "已把价目表「标准价目表（其余客户）」里另加的费用「打孔」改成：备注或配置里有「孔」，每孔加 6 元。"
    row = dict(conn.execute("SELECT name, kind, amount, condition_json FROM price_rules WHERE id = ?", (rid,)).fetchone())
    assert row["amount"] == 6 and json.loads(row["condition_json"]) == {"remark_contains": ["孔"]}
    for bad, why in (({"name": "x", "kind": "按吨", "amount": 1}, "没有「按吨」这种算法"),
                     ({"name": "x", "amount": 1}, "没说怎么算"),
                     ({"name": "x", "kind": "按片", "amount": 1, "when": "整单一次"}, "整单一次只能选一口价"),
                     ({"name": "x", "kind": "按片", "amount": 1, "when": "有空再说"}, "什么时候加只有三种"),
                     ({"name": "", "kind": "按片", "amount": 1}, "规则名没填"),
                     ({"name": "x", "kind": "按片"}, "金额要大于 0")):
        held = pt.precheck_agreed_price_save(conn, {"book": "标准价目表", "fees": [bad]})
        assert why in held and "没有存" in held, (bad, held)


def test_a_new_book_and_several_rows_at_once(conn, editor):
    _agreed(conn)
    args = {"new_book": True, "items": [{"config": "5厚钢化", "unit_price": 110}, {"config": "", "unit_price": 1}],
            "fees": [{"name": "磨边", "kind": "按延米", "amount": 3}]}
    brief = pt.brief_agreed_price_save(conn, args)
    assert brief.said == "新建一张通用价目表，加 1 条单价、加 1 条另加的费用；另有 1 条做不了。"
    assert len(brief.lines) == 3 and "（做不了：配置没填）" in brief.lines[1]
    _plain(brief, "agreed_price_save")
    assert pt.precheck_agreed_price_save(conn, args) == ""
    said = pt.agreed_price_save(conn, args).splitlines()
    assert said[0] == "已新建一张通用价目表。"
    assert said[1] == "已在价目表「价目表 3（其余客户）」里加一条单价「5厚钢化」：110 元/㎡。"
    assert "没有存，配置没填" in said[2]
    assert said[3] == "已在价目表「价目表 3（其余客户）」里加一条另加的费用「磨边」：每一行，按周长每米加 3 元。"
    made = int(conn.execute("SELECT id FROM price_books WHERE name = '价目表 3'").fetchone()[0])
    assert conn.execute("SELECT COUNT(*) FROM price_items WHERE price_book_id = ?", (made,)).fetchone()[0] == 1
    # 每一条都做不了：不建表、不弹卡
    bad = {"new_book": True, "items": [{"config": "", "unit_price": 1}]}
    assert "没有存，配置没填" in pt.precheck_agreed_price_save(conn, bad)
    pt.agreed_price_save(conn, bad)
    assert conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0] == 3
    assert pt.brief_agreed_price_save(conn, {"new_book": True}).said == "新建一张通用价目表。"


def test_books_are_found_by_name_and_never_guessed(conn, editor):
    _agreed(conn)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 0)")
    conn.commit()
    item = {"items": [{"config": "5厚钢化", "unit_price": 110}]}
    twin = pt.precheck_agreed_price_save(conn, dict(item, book="标准价目表"))
    assert "有 2 张价目表都叫「标准价目表」" in twin and "分不清是哪一张，没有存。" in twin
    assert pt.precheck_agreed_price_save(conn, dict(item, book="3")) == "", "重名的按编号指"
    stopped = pt.brief_agreed_price_save(conn, dict(item, book="3"))
    assert _rows(stopped)["这张价目表"] == "停用", "不在用的价目表卡上说一句"
    assert "没有叫「万科」的价目表（有：" in pt.precheck_agreed_price_save(conn, dict(item, book="万科"))
    assert pt.precheck_agreed_price_save(conn, item).endswith("：没有存，没说存进哪一张价目表。")
    assert pt.precheck_agreed_price_save(conn, {"book": "恒大"}) == "没给要存的单价或另加的费用，没有存。"
    both = pt.precheck_agreed_price_save(conn, dict(item, book="恒大", new_book=True))
    assert "又要新建一张价目表、又点名了「恒大」" in both
    from bll.pricing.cost_model import COST_BOOK_NAME

    assert "成本模型价表里的条目不在这里改" in pt.precheck_agreed_price_save(conn, dict(item, book=COST_BOOK_NAME))


def test_adding_needs_only_the_price_gate_and_changing_needs_price_edit(conn, editor, monkeypatch):
    """界面上没有「维护价格」的人也能加约定价（照样弹卡）；改已有的要「维护价格」。"""
    _agreed(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    add = {"book": "恒大", "items": [{"config": "5厚钢化", "unit_price": 110}]}
    assert pt.precheck_agreed_price_save(conn, add) == ""
    assert pt.agreed_price_save(conn, add).startswith("已在价目表「恒大（恒大地产）」里加一条单价")
    change = {"items": [{"id": 1, "unit_price": 130}]}
    held = pt.precheck_agreed_price_save(conn, change)
    assert held.endswith("：没有存，" + books.NO_PRICE_EDIT) and pt.agreed_price_save(conn, change) == held
    assert conn.execute("SELECT unit_price FROM price_items WHERE id = 1").fetchone()[0] == 128
    # 看不了价：加也不行，卡上一个数都不摆
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    assert pt.agreed_price_save(conn, add).endswith("没有存。") and pt.precheck_agreed_price_save(conn, add) != ""
    brief = pt.brief_agreed_price_save(conn, add)
    assert brief.said == "存约定价 1 条。" and not brief.rows and "110" not in brief.said


# ================================================================ 本厂参数

def _stored(conn) -> dict:
    return cp.stored(conn)


def _seed_params(conn) -> None:
    eff = cp.form_values(conn)
    eff.pop("_stored", None)
    eff["cost_model"].update(profit_default=0.7, unnamed_glass="超白", enabled=True)
    eff["cost_model"]["profit"] = [{"thickness_min": 5, "thickness_max": 19, "factor": 0.66}]
    ok, said = cp.save(conn, eff, note="种子")
    assert ok, said


def test_params_are_listed_with_their_choices(conn, editor):
    _seed_params(conn)
    out = json.loads(pt.cost_params(conn, {}))
    by_name = {r["名字"]: r for r in out["本厂参数"]}
    assert set(by_name) == {name for _s, _k, name, _kind in cp.FIELDS}
    assert by_name["缺省利润系数"] == {"名字": "缺省利润系数", "现在": "0.7"}
    assert by_name["没写颜色按"] == {"名字": "没写颜色按", "现在": "超白", "可选": ["超白", "白玻"]}
    assert by_name["用成本模型自动算价"]["现在"] == "开" and by_name["用成本模型自动算价"]["可选"] == ["开", "关"]
    assert out["存在哪"] == "公司库" and out["最近改动"][0].endswith("（种子）")
    assert "0.66" not in json.dumps(out, ensure_ascii=False), "利润系数老表不摆"
    few = json.loads(pt.cost_params(conn, {"keyword": "利润"}))["本厂参数"]
    assert [r["名字"] for r in few] == ["缺省利润系数"]
    assert pt.cost_params(conn, {"keyword": "运费"}) == "本厂参数里没有名字含「运费」的项。"


def test_change_one_param_and_leave_the_rest(conn, editor):
    _seed_params(conn)
    before = _stored(conn)
    args = {"changes": {"缺省利润系数": 0.72}, "note": "12 月调"}
    brief = pt.brief_cost_params_update(conn, args)
    assert brief.said == "把本厂参数「缺省利润系数」从 0.7 改成 0.72。"
    assert _rows(brief) == {"哪一项": "缺省利润系数", "现在": "0.7", "改成": "0.72", "备注": "12 月调"}
    _plain(brief, "cost_params_update")
    assert pt.precheck_cost_params_update(conn, args) == ""
    assert _stored(conn) == before, "排计划不写库"
    said = pt.cost_params_update(conn, args)
    assert said.startswith(cp.SAVED) and said.endswith("改了：缺省利润系数。")
    after = _stored(conn)
    assert after["cost_model"]["profit_default"] == 0.72
    assert after["cost_model"]["profit"] == [{"thickness_min": 5, "thickness_max": 19, "factor": 0.66}], \
        "利润系数老表照库里存着的原样留着（不拿这台电脑的那一份盖）"
    changed = {(sec, key) for sec in after for key in after[sec] if after[sec][key] != before.get(sec, {}).get(key)}
    assert changed == {("cost_model", "profit_default")}, "只动交来的那一项"
    # 和现在一样：不弹卡
    assert pt.precheck_cost_params_update(conn, args) == "和原来一样，没有改。"


def test_items_the_company_library_does_not_hold_stay_out_of_it(conn, editor):
    """公司库里只存着几项时：改一项只动那一项，库里没有的项不拿这台电脑配置里的值填进去。"""
    ok, said = cp.save(conn, {"cost_model": {"profit_default": 0.7}}, note="只存了一项")
    assert ok, said
    assert _stored(conn) == {"cost_model": {"profit_default": 0.7}}
    shown = {r["名字"]: r["现在"] for r in json.loads(pt.cost_params(conn, {}))["本厂参数"]}
    args = {"changes": {"没写颜色按": "白玻"}}
    brief = pt.brief_cost_params_update(conn, args)
    assert _rows(brief)["现在"] == shown["没写颜色按"], "「现在」读的是现在用着的那一份（库里没有就是这台电脑配置里的）"
    assert "公司库里" not in _rows(brief)
    assert pt.cost_params_update(conn, args).startswith(cp.SAVED)
    assert _stored(conn) == {"cost_model": {"profit_default": 0.7, "unnamed_glass": "白玻"}}


def test_choices_and_switches_take_their_chinese_names(conn, editor):
    _seed_params(conn)
    args = {"changes": {"没写颜色按": "白玻", "用成本模型自动算价": "关", "rounding.policy": "面积先取整再乘单价"}}
    brief = pt.brief_cost_params_update(conn, args)
    assert brief.said.startswith("改本厂参数 3 项：「没写颜色按」从 超白 改成 白玻；「用成本模型自动算价」从 开 改成 关；")
    _plain(brief, "cost_params_update")
    assert pt.cost_params_update(conn, args).startswith(cp.SAVED)
    after = _stored(conn)
    assert after["cost_model"]["unnamed_glass"] == "白玻" and after["cost_model"]["enabled"] is False
    assert after["rounding"]["policy"] == "area_first"


def test_bad_params_never_reach_the_card(conn, editor):
    _seed_params(conn)
    before = _stored(conn)
    cases = [({"缺省利润系数": 1.5}, "「缺省利润系数」不能大于 1"),
             ({"缺省利润系数": "七折"}, "「缺省利润系数」要是数"),
             ({"缺省利润系数": ""}, "「缺省利润系数」没给新值"),
             ({"没写颜色按": "茶玻"}, "「没写颜色按」不认得「茶玻」（可选：超白、白玻）"),
             ({"用成本模型自动算价": "也许"}, "「用成本模型自动算价」只能是开或关"),
             ({"运费": 3}, "本厂参数里没有「运费」这一项（有："),
             ({"取材率下限": 0.95}, "「取材率下限」大于「取材率上限」")]
    for changes, why in cases:
        held = pt.precheck_cost_params_update(conn, {"changes": changes})
        assert why in held and held.endswith("，没有改。"), (changes, held)
        assert pt.cost_params_update(conn, {"changes": changes}) == held
        assert why in pt.brief_cost_params_update(conn, {"changes": changes}).said
    assert pt.precheck_cost_params_update(conn, {}) == "没给要改哪几项，没有改。"
    assert _stored(conn) == before


def test_params_not_yet_in_the_company_library_say_so(conn, editor):
    assert not _stored(conn)
    assert json.loads(pt.cost_params(conn, {}))["存在哪"] == "这台电脑的配置（还没存进过公司库）"
    args = {"changes": {"缺省利润系数": 0.72}}
    brief = pt.brief_cost_params_update(conn, args)
    assert _rows(brief)["公司库里"] == "还没存过，这一次连同现在用着的其余各项一起存，数不变"
    assert pt.cost_params_update(conn, args).startswith(cp.SAVED)
    stored = _stored(conn)
    assert stored["cost_model"]["profit_default"] == 0.72 and "profit" not in stored["cost_model"], \
        "这台电脑配置里的利润系数老表不许跟着存进公司库"


def test_params_need_price_edit(conn, editor, monkeypatch):
    _seed_params(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    args = {"changes": {"缺省利润系数": 0.72}}
    assert pt.cost_params(conn, {}) == books.NO_PRICE_EDIT
    assert pt.cost_params_update(conn, args) == books.NO_PRICE_EDIT == pt.precheck_cost_params_update(conn, args)
    brief = pt.brief_cost_params_update(conn, args)
    assert brief.said == "改本厂参数 1 项。" and "0.7" not in brief.said and not brief.rows


# ================================================================ 堵洞

def test_price_books_no_longer_lists_the_cost_book_rows(conn, editor):
    ids = _brands(conn)
    _fees(conn)
    made = _agreed(conn)
    out = json.loads(biz_tools.price_books(conn, {}))
    from bll.pricing.cost_model import COST_BOOK_NAME

    assert [b["名称"] for b in out["价目表"]] == ["标准价目表", "恒大", COST_BOOK_NAME]
    assert set(out["价目表"][2]) == {"id", "名称", "这一本"}, "成本模型那本只说有这么一本、去哪儿看，不数它里面的行"
    assert out["价目表"][1] == {"id": made["own"], "名称": "恒大", "给谁用": "恒大地产", "现在": "在用", "单价": 1,
                             "另加的费用": 0}
    cost = pu.cost_book_id(conn)
    said = biz_tools.price_books(conn, {"book_id": cost})
    assert str(ids["金晶"]) not in json.dumps(json.loads(said).get("另加的费用", "")) and "brand_prices" in said
    assert "单价" not in json.loads(said) and "另加的费用" not in json.loads(said)


def test_price_books_stops_at_the_gates(conn, editor, monkeypatch):
    from bll.auth import features

    _fees(conn)
    _agreed(conn)
    cost = pu.cost_book_id(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    assert biz_tools.price_books(conn, {"book_id": cost}) == "成本模型那本是内部成本价，没有「维护价格」权限看不到。"
    assert [b["名称"] for b in json.loads(biz_tools.price_books(conn, {}))["价目表"]] == ["标准价目表", "恒大"], \
        "没有「维护价格」的人连有这么一本都不列"
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "pricing.prices")
    assert biz_tools.price_books(conn, {}) == features.hidden_said("pricing.prices") + "。"


def test_deleting_rows_this_path_never_deletes_shows_no_card(conn, editor):
    ids = _brands(conn)
    fee = _fees(conn)
    _agreed(conn)
    spec = TOOLS["price_rows_delete"]
    held = spec.precheck(conn, {"table": "price_rules", "ids": [ids["金晶"], ids["其他"]]})
    assert held.startswith("2 条不在这里删（流动价格表的类别与品牌") and held.endswith("，一条都没有删。")
    assert spec.precheck(conn, {"table": "price_items", "ids": [404]}) == "编号 404 已经不在了，一条都没有删。"
    assert spec.precheck(conn, {"table": "price_rules", "ids": [fee, ids["金晶"]]}) == "", "有一条删得了就弹卡"
    assert spec.precheck(conn, {"table": "price_items", "ids": [1]}) == ""
    assert "table 只能是" in spec.precheck(conn, {"table": "orders", "ids": [1]})
    said = spec.handler(conn, {"table": "price_rules", "ids": [ids["金晶"]]})
    assert "这里没有删" in said and _line(conn, "8mm-12mm超白", "金晶") is not None


def test_deleting_needs_price_edit_before_the_card(conn, editor, monkeypatch):
    _agreed(conn)
    monkeypatch.setattr(books, "can_edit_prices", lambda: False)
    held = TOOLS["price_rows_delete"].precheck(conn, {"table": "price_items", "ids": [1]})
    assert held == "没有「维护价格」权限，单价一条都没有删。" == biz_tools.price_rows_delete(
        conn, {"table": "price_items", "ids": [1]})


def test_a_price_change_cannot_point_at_a_category_row(conn, editor):
    """改价的行号只认流动价格表的品牌行与加工费的格：指到类别行照「没有那一格」说。"""
    _brands(conn)
    _fees(conn)
    cat_row = next(r["rule_id"] for r in bt.rows(conn) if r.get("charge") == "mat_cat")
    said = biz_tools.cost_price_update(conn, {"changes": [{"rule_id": cat_row, "amount": 9}]})
    assert f"成本模型价表里没有编号 {cat_row} 那一格" in said and "没有要改的" in said
    assert dict(conn.execute("SELECT amount FROM price_rules WHERE id = ?", (cat_row,)).fetchone())["amount"] is None


# ================================================================ 交错了类型的参数：不抛，照样说得出一句

@pytest.mark.parametrize("tool", WRITERS + ("price_rows_delete", "cost_price_update"))
def test_empty_and_wrongly_typed_arguments_never_raise(tool, conn, editor):
    """`{}`、照声明交错了类型的两套参数、值全是 None：那一句、弹卡之前的检查、执行都不抛，也不动库。"""
    from tests.test_tool_brief import _wrong

    _brands(conn)
    _fees(conn)
    _agreed(conn)
    _seed_params(conn)
    spec = TOOLS[tool]
    props = (spec.parameters or {}).get("properties") or {}
    variants = [{}, {key: _wrong(prop, True) for key, prop in props.items()},
                {key: _wrong(prop, False) for key, prop in props.items()}, {key: None for key in props}]
    if tool in WRITERS:
        variants += [None, "改一下"]         # 这四个连参数整个不是对象也兜得住
    before = [tuple(r) for r in conn.execute("SELECT id, name, amount, condition_json FROM price_rules ORDER BY id")]
    items = [tuple(r) for r in conn.execute("SELECT id, product_config, unit_price FROM price_items ORDER BY id")]
    for args in variants:
        brief = spec.brief(conn, args, None)
        assert isinstance(brief, Brief) and brief.said.strip().endswith("。"), (tool, args, brief)
        held = spec.precheck(conn, args) if spec.precheck else "x"
        assert isinstance(held, str) and held, (tool, args, "认不出的参数不该弹卡")
        assert isinstance(spec.handler(conn, args), str), (tool, args)
    assert [tuple(r) for r in conn.execute("SELECT id, name, amount, condition_json FROM price_rules ORDER BY id")] == before
    assert [tuple(r) for r in conn.execute("SELECT id, product_config, unit_price FROM price_items ORDER BY id")] == items


@pytest.mark.parametrize("tool", ("price_search", "cost_params"))
def test_read_only_tools_take_odd_arguments_too(tool, conn, editor):
    _brands(conn)
    for args in ({}, None, {"keyword": ["甲"], "where": 3, "limit": "多"}, {"keyword": None}):
        assert isinstance(TOOLS[tool].handler(conn, args), str)
