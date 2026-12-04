# -*- coding: utf-8 -*-
"""比对组的硬数据怎么判（`tools/compare_facts.py`，2026-11-24）。

用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题。」查下来这些错各有一两成的概率、
从来没稳过，而当时看的是「和员工那份差异 N 条」这个总数。这里钉的是把「对不对」落成机器判得了的那一层：
- 标准写了值的格子才核，没写（null）的不核，写「空着」的要它空着；
- 印出来的数不对、多一行、少一行、宽高对调、编号后面的记号不一样 = `错`；该有数的格子空着 = `问人`；
- 同一个编号两种尺寸各认各的（组3 FX-40 那种），转出来没写编号的行按尺寸认；
- 从一份真的 Excel 合同里读得出硬数据（读法就是对照员工那份时用的那一个）；
- 认定（`bless`）出来的标准拿原来那一份去核是全对。
全是合成数据，零模型。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import compare_facts as cf  # noqa: E402


def _facts(**kw) -> dict:
    base = {
        "逐片": [
            {"编号": "A-1", "编号下一行": "", "产品": "15mm超白钢化", "高": 3334, "宽": 2447, "数量": 1, "单价": 370},
            {"编号": "A-2；异形", "编号下一行": "", "产品": "15mm超白钢化", "高": 3334, "宽": 439, "数量": 2, "单价": 370},
        ],
        "附加计费": [{"名目": "副框共计38.17米", "数量": 38.17, "单价": 45, "金额": 1717.65}],
        "片数": 3, "合计金额": 5000.5, "预付定金": None,
        "抬头": {"需方": "", "项目名称": "某某项目", "提货方式": "自提", "交货时间": ""},
    }
    base.update(kw)
    return base


def _kinds(problems) -> list[tuple]:
    return [(p["级"], p["项"]) for p in problems]


def test_the_same_facts_pass_and_a_blessed_standard_matches_its_own_run() -> None:
    facts = _facts()
    expect = cf.bless(facts)
    assert cf.check(expect, facts) == [] and cf.verdict([]) == cf.OK
    assert "预付定金" not in expect and "需方" not in expect["抬头"], "空着的格子不进标准"
    assert "交货时间" not in expect["抬头"], "跟着当天日期走的不进标准"


def test_cells_the_standard_leaves_out_are_not_checked() -> None:
    expect = cf.bless(_facts())
    expect["逐片"][0]["单价"] = None
    del expect["合计金额"]
    got = _facts(合计金额=1.0)
    got["逐片"][0]["单价"] = 999
    assert cf.check(expect, got) == []


def test_a_wrong_number_is_wrong_and_a_blank_one_is_asking() -> None:
    expect = cf.bless(_facts())
    got = _facts()
    got["逐片"][0]["单价"] = 570
    got["逐片"][1]["数量"] = None
    got["片数"] = None
    problems = cf.check(expect, got)
    assert (cf.WRONG, "单价") in _kinds(problems) and (cf.ASK, "数量") in _kinds(problems)
    assert cf.verdict(problems) == cf.WRONG
    only_blank = [p for p in problems if p["级"] == cf.ASK]
    assert cf.verdict(only_blank) == cf.ASK
    said = cf.lines(problems)
    assert any("单价不对：应为 370，转出来是 570" in s for s in said) and any("数量空着" in s for s in said)


def test_swapped_height_and_width_is_said_once() -> None:
    expect = cf.bless(_facts())
    got = _facts()
    got["逐片"][0]["高"], got["逐片"][0]["宽"] = 2447, 3334
    problems = cf.check(expect, got)
    assert _kinds(problems) == [(cf.WRONG, "高宽")] and "对调" in problems[0]["实际"]


def test_a_missing_row_and_an_extra_row_are_wrong() -> None:
    expect = cf.bless(_facts())
    got = _facts()
    got["逐片"] = got["逐片"][:1] + [{"编号": "A-9", "编号下一行": "", "产品": "15mm超白钢化", "高": 100, "宽": 200,
                                    "数量": 4, "单价": 370}]
    problems = cf.check(expect, got)
    assert [(p["级"], p["项"], p["实际"]) for p in problems if p["项"] == "这一行"] == [
        (cf.WRONG, "这一行", "没有"), (cf.WRONG, "这一行", "多出来 4 片")]


def test_one_number_with_two_sizes_pairs_each_with_its_own() -> None:
    """同一个编号两种尺寸（一种客户说不做了）：多出来的那一种是「多一行」，不许把留下的那一种说成尺寸不对。"""
    expect = {"逐片": [{"编号": "F-40", "产品": "15mm超白钢化", "高": 3334, "宽": 439, "数量": 2, "单价": 370}]}
    got = {"逐片": [{"编号": "F-40；异形", "编号下一行": "", "产品": "15mm超白钢化", "高": 3332, "宽": 926, "数量": 2,
                    "单价": 370},
                   {"编号": "F-40", "编号下一行": "", "产品": "15mm超白钢化", "高": 3334, "宽": 439, "数量": 2,
                    "单价": 370}]}
    problems = cf.check(expect, got)
    assert [(p["项"], p["实际"]) for p in problems] == [("这一行", "多出来 2 片")]
    assert "3332×926" in problems[0]["哪儿"]


def test_marks_after_the_number_count() -> None:
    expect = cf.bless(_facts())
    got = _facts()
    got["逐片"][1]["编号"] = "A-2"
    problems = cf.check(expect, got)
    assert _kinds(problems) == [(cf.WRONG, "编号后面的记号")] and problems[0]["应为"] == "异形"


def test_a_row_without_its_number_is_found_by_size() -> None:
    expect = cf.bless(_facts())
    got = _facts()
    got["逐片"][0]["编号"] = ""
    problems = cf.check(expect, got)
    assert _kinds(problems) == [(cf.ASK, "编号")]


def test_blank_is_demanded_when_the_standard_says_so() -> None:
    expect = cf.bless(_facts())
    expect["合计金额"] = cf.BLANK
    assert _kinds(cf.check(expect, _facts())) == [(cf.WRONG, "合计金额")]
    assert cf.check(expect, _facts(合计金额=None)) == []


def test_extra_charges_match_by_what_they_are() -> None:
    expect = cf.bless(_facts())
    got = _facts(附加计费=[{"名目": "粘附框", "数量": 38.17, "单价": 45, "金额": 1717.65}])
    assert cf.check(expect, got) == [], "粘附框 / 副框是同一样"
    got = _facts(附加计费=[{"名目": "副框", "数量": None, "单价": 45, "金额": None},
                         {"名目": "运费", "数量": None, "单价": None, "金额": 500}])
    problems = cf.check(expect, got)
    assert (cf.ASK, "数量") in _kinds(problems) and (cf.ASK, "金额") in _kinds(problems)
    assert [p["哪儿"] for p in problems if p["实际"] == "多出来"] == ["附加计费「运费」"]


def test_head_cells_are_checked_only_when_named() -> None:
    expect = {"抬头": {"提货方式": "自提"}}
    assert cf.check(expect, _facts()) == []
    got = _facts()
    got["抬头"]["提货方式"] = "代办运输"
    assert _kinds(cf.check(expect, got)) == [(cf.WRONG, "提货方式")]


def test_no_standard_and_no_product_are_said() -> None:
    assert cf.verdict(cf.check(None, _facts())) == cf.NO_EXPECT
    problems = cf.check(cf.bless(_facts()), None)
    assert cf.verdict(problems) == cf.WRONG and "没转出来" in problems[0]["实际"]


def test_the_signature_ignores_row_order_but_not_values() -> None:
    a, b = _facts(), _facts()
    b["逐片"].reverse()
    assert cf.signature(a) == cf.signature(b)
    c = copy.deepcopy(a)
    c["逐片"][0]["宽"] = 2448
    assert cf.signature(a) != cf.signature(c) and cf.signature(None) == ""


def test_facts_from_the_built_data_of_a_word_contract() -> None:
    data = {"items": [{"product_config": "10mm超白钢化", "glass_no": "B-1\nR1500", "height_mm": 2000.0, "width_mm": 1000,
                       "qty": 2, "unit_price": 175.0}],
            "contract_extras": [{"name": "运费", "qty": None, "unit_price": None, "amount": 800}],
            "project_name": "某某项目"}
    facts = cf.facts_of_data(data, {"customer": "某某公司"})
    assert facts["逐片"] == [{"编号": "B-1", "编号下一行": "R1500", "产品": "10mm超白钢化", "高": 2000, "宽": 1000,
                            "数量": 2, "单价": 175}]
    assert facts["片数"] == 2 and facts["附加计费"][0]["金额"] == 800
    assert facts["抬头"]["项目名称"] == "某某项目" and facts["抬头"]["需方"] == "某某公司"
    assert cf.facts_of_data(None) is None


def test_facts_are_read_from_a_real_contract_workbook(tmp_path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["某某玻璃有限责任公司加工承揽合同"])
    ws.append(["供方：某某玻璃有限责任公司"])
    ws.append(["需方：某某建材有限公司"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元", "加工要求："])
    ws.append(["产品名称：15mm超白钢化"])
    ws.append(["A-1；异形", 2000, 1000, 2, 4.0, 300, 1200.0])
    ws.append(["A-2", 1500, 1000, 1, 1.5, 300, 450.0])
    ws.append(["调弧共计3个", "", "", "", "", "300元/个", 900.0])
    ws.append(["合    计", "", "", 3, 5.5, "", 2550.0])
    path = tmp_path / "合同.xlsx"
    wb.save(path)
    facts = cf.facts_of_file(path)
    assert [(r["编号"], r["高"], r["宽"], r["数量"], r["单价"], r["产品"]) for r in facts["逐片"]] == [
        ("A-1；异形", 2000, 1000, 2, 300, "15mm超白钢化"), ("A-2", 1500, 1000, 1, 300, "15mm超白钢化")]
    assert facts["片数"] == 3 and facts["合计金额"] == 2550
    assert [(e["名目"], e["金额"]) for e in facts["附加计费"]] == [("调弧共计3个", 900)]
    assert cf.facts_of_file(tmp_path / "没有这份.xlsx") is None


def test_a_cell_may_allow_several_spellings_until_someone_rules() -> None:
    """还没拍板的格子：标准写成一串，串里哪一种都算对；第三种写法才算变了样。"""
    facts = _facts()
    expect = cf.bless(facts)
    expect["抬头"]["项目名称"] = ["某某项目", "某某项目客供玻璃"]
    assert cf.check(expect, facts) == []
    facts["抬头"]["项目名称"] = "某某项目客供玻璃"
    assert cf.check(expect, facts) == []
    facts["抬头"]["项目名称"] = "某某项目客供玻璃尺寸_20260919"
    got = cf.check(expect, facts)
    assert [(p["级"], p["项"]) for p in got] == [(cf.WRONG, "项目名称")] and "或" in got[0]["应为"]
    facts["抬头"]["项目名称"] = ""
    assert [p["级"] for p in cf.check(expect, facts)] == [cf.ASK]
    expect["抬头"]["项目名称"] = ["某某项目", cf.BLANK]
    assert cf.check(expect, facts) == [], "串里有「空着」：空着也算对"


def test_product_names_are_compared_without_case_and_width() -> None:
    facts = _facts()
    expect = cf.bless(facts)
    expect["逐片"][0]["产品"] = "15MM超白钢化"
    assert cf.check(expect, facts) == []
    a, b = _facts(), _facts()
    b["逐片"][0]["产品"] = b["逐片"][0]["产品"].upper()
    assert cf.signature(a) == cf.signature(b), "只差大小写不算两种样子"


def test_a_star_lets_one_layer_be_written_any_way() -> None:
    """2026-12-03 用户：「组9的写法不重要，因为组9是锦绣前程的写法」——镀膜那一片员工、图纸、模型各写一种。
    标准里那一截写「*」：写什么都行，但只管一层之内（不跨「+」），别的层与钢化程度照核。"""
    facts = _facts()
    expect = cf.bless(facts)
    want = ["8mm超白半钢化+1.9PVB(透明)+8mm超白*Low-E*半钢化+16A(结)+15mm超白钢化",
            "8mm超白半钢化+1.9PVB(透明)+8mm超白*高透*半钢化+16A(结)+15mm超白钢化"]
    expect["逐片"][0]["产品"] = want
    for ok in ("8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E高透半钢化+16A(结)+15mm超白钢化",
               "8mm超白半钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）半钢化+16A(结)+15mm超白钢化",
               "8mm超白半钢化+1.9PVB(透明)+8mm超白双银高透半钢化+16A(结)+15mm超白钢化"):
        facts["逐片"][0]["产品"] = ok
        assert cf.check(expect, facts) == [], ok
    for bad in ("8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E钢化+16A(结)+15mm超白钢化",      # 钢化程度变了
                "8mm超白半钢化+1.9PVB(透明)+8mm超白半钢化+16A(结)+15mm超白钢化",              # 镀膜没了
                "8mm超白半钢化+1.9PVB(透明)+8mm超白Low-E+1.52PVB+8mm半钢化+16A(结)+15mm超白钢化"):  # 「*」不跨层
        facts["逐片"][0]["产品"] = bad
        assert [p["级"] for p in cf.check(expect, facts)] == [cf.WRONG], bad


def test_rows_without_a_number_in_the_standard_are_matched_by_size_only() -> None:
    """员工那份本来就没写编号（或者编号该写什么还没定）：标准里编号空着，转出来写了什么编号都不算错，按尺寸认行。"""
    facts = _facts()
    expect = cf.bless(facts)
    for row in expect["逐片"]:
        row["编号"] = ""
    assert cf.check(expect, facts) == []
    facts["逐片"][0]["高"], facts["逐片"][0]["宽"] = facts["逐片"][0]["宽"], facts["逐片"][0]["高"]
    assert [p["项"] for p in cf.check(expect, facts)] == ["高宽"]


def test_a_wrong_cell_on_the_known_unstable_list_does_not_count_as_wrong() -> None:
    """量过、记在案、还没由程序兜住的那几样（标准里那份产物写着「已知不稳」）：照样一条条交回来，只是级别是「已知」；
    名单外的不对照旧是「错」，该有数的格子空着照旧是「问人」。"""
    facts = _facts()
    expect = cf.bless(facts)
    expect[cf.KNOWN_KEY] = ["高宽"]
    facts["逐片"][0]["高"], facts["逐片"][0]["宽"] = facts["逐片"][0]["宽"], facts["逐片"][0]["高"]
    got = cf.check(expect, facts)
    assert [(p["级"], p["项"]) for p in got] == [(cf.KNOWN, "高宽")] and cf.verdict(got) == cf.KNOWN
    assert "记在案的不稳" in cf.lines(got)[0]
    facts["逐片"][1]["单价"] = 999
    got = cf.check(expect, facts)
    assert cf.verdict(got) == cf.WRONG, "名单外的那一格不对：照旧是错"
    facts["逐片"][1]["单价"] = None
    assert cf.verdict(cf.check(expect, facts)) == cf.ASK
    del expect[cf.KNOWN_KEY]
    facts["逐片"][1]["单价"] = 370
    assert cf.verdict(cf.check(expect, facts)) == cf.WRONG, "没记在案：对调就是错"
