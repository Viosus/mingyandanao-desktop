"""比对组组11（2026-11-05）：聊天截图里一张三行的表、两种玻璃（两行 15+pvb+15 夹胶、一行 8+pvb+8+16A+12 夹胶中空），
每一行的「备注」各写一遍加工要求；员工开的订单在 `docs/比对组/组11/`（不进 git）。

这里锁的是这一次写死在程序里的几样（`bll/formats/req_assemble.py` 与 `wording_pass` / `ai_form` 那几处）：
- 加工要求同一样不写两遍、同一道工序并成一行（用户：「把程序的逻辑相关的部分写死，比如“不要在加工要求中重复某一要求”」）；
- 几种玻璃要求不一样时写清是哪一种（叫法按产品名称数片、胶片、中空层，不问模型）、包装按每一种各写各的；
- 附加计费按个收、没写几个的在缺漏确认窗里问（木箱 300 元/个），答了整个重算；
- 需方写到「有限」就断了的补「公司」；
- 产品名称里只写了「PVB」的那一层也补本厂的胶片颜色，「双超白」「全超白」写进每一片；
- 每家厂都一样的那几条规则挪进随包（同 slug，公司库那一条在时照旧代替它）。
全部零联网（模型打桩）。"""

from __future__ import annotations

import pytest

CFG_A = "15mm超白钢化+PVB（透明）+15mm超白钢化"
CFG_B = "8mm超白钢化+PVB（透明）+8mm超白钢化+16A黑铝+12mm超白钢化"

SOURCE = """配置|高度|宽度|数量|备注|单价|
15+pvb+15双超白钢化夹胶|2978|1169|2|精磨四边、不打任何钢化标、封靓边|380|木箱包装300元/个标签打锦州项目
15+pvb+15双超白钢化夹胶|1014|1169|2|精磨四边、不打任何钢化标、封靓边|380|
8+pvb+8+16A黑铝+12全超白钢化夹胶中空|1641|6424|1|精磨四边正常打标|450|无需木箱包装标签打锦州项目
河北佰卓宏飞建筑材料有限 做个订单就行 项目名称“锦州项目”
含税出厂价，加工周期10天。"""

#: 真跑时模型照原件一行一行写回来的那一份（2026-11-05 沙箱里 qwen3.8-max 交回的原样）
PER_ROW = ["精磨四边。", "钢化：不打任何钢化标；", "夹层：PVB透明胶片；", "裸片，自提。",
           "精磨四边。", "钢化：不打任何钢化标；", "夹层：PVB透明胶片；", "裸片，自提。",
           "精磨四边。", "钢化：打CCC标+代码；", "夹层：PVB透明胶片；", "中空：黑铝，黑色结构胶；", "裸片，自提。"]


# ---------------------------------------------------------------- 同一样不写两遍

def test_identical_lines_are_written_once_and_same_process_lines_merge():
    from bll.formats.req_assemble import merge_lines

    got = merge_lines(["精磨四边。", "钢化：正弯；", "精磨四边。", "夹层：PVB透明胶片；", "夹层：PVB透明胶片；",
                       "钢化：正弯，打CCC标+代码；", "成品质量符合国标。", "成品质量符合国标"])
    assert got == ["精磨四边。", "钢化：正弯，打CCC标+代码；", "夹层：PVB透明胶片；", "成品质量符合国标。"]


def test_a_lone_line_is_left_exactly_as_written():
    from bll.formats.req_assemble import merge_lines

    lines = ["中空：黑色结构胶，黑铝，充氩气；飞边见图纸，飞边涂黑；", "木箱包装，自提。"]
    assert merge_lines(lines) == lines


def test_numbered_lines_are_renumbered_after_a_merge():
    from bll.formats.req_assemble import merge_lines

    got = merge_lines(["1、精磨四边。", "2、钢化：打CCC标+代码；", "3、钢化：打CCC标+代码；", "4、此单价含税。"])
    assert got == ["1、精磨四边。", "2、钢化：打CCC标+代码；", "3、此单价含税。"]


def test_two_insulating_lines_merge_into_one_item_list():
    from bll.formats.req_assemble import merge_lines

    got = merge_lines(["中空：黑铝，黑色结构胶；", "中空：折弯铝条；"])
    assert len(got) == 1 and got[0].startswith("中空：")
    assert all(x in got[0] for x in ("黑铝", "折弯铝条", "黑色结构胶")) and got[0].count("黑色结构胶") == 1


# ---------------------------------------------------------------- 是哪一种玻璃

def test_kind_labels_follow_the_product_names():
    from bll.formats.req_assemble import kind_label, labels_for

    assert labels_for([CFG_A, CFG_B]) == {CFG_A: "单夹胶玻璃", CFG_B: "夹层中空玻璃"}
    assert kind_label("6mm超白钢化+12A+6mm超白钢化") == "中空玻璃"
    assert kind_label("6mm超白钢化+12Ar+6mm超白钢化+12Ar+6mm超白钢化") == "三玻两腔中空玻璃"
    assert kind_label("12mm超白钢化") == "单片玻璃"
    two = labels_for(["15mm超白钢化+1.52PVB(透明)+15mm超白钢化", "6mm超白钢化+0.76PVB(透明)+6mm超白钢化"])
    assert two == {"15mm超白钢化+1.52PVB(透明)+15mm超白钢化": "15+15夹胶玻璃",
                   "6mm超白钢化+0.76PVB(透明)+6mm超白钢化": "6+6夹胶玻璃"}


def test_assemble_labels_only_what_differs():
    from bll.formats.req_assemble import assemble, labels_for

    labels = labels_for([CFG_A, CFG_B])
    got = assemble(["精磨四边。", "夹层：PVB透明胶片；"],
                   [(CFG_A, labels[CFG_A], ["钢化：不打任何钢化标；", "夹层：封靓边；"]),
                    (CFG_B, labels[CFG_B], ["钢化：打CCC标+代码；", "中空：黑铝，黑色结构胶；"])])
    assert "钢化：单夹胶玻璃不打任何钢化标，夹层中空玻璃打CCC标+代码；" in got
    assert "夹层：PVB透明胶片；单夹胶玻璃封靓边；" in got
    # 中空只有一种是中空玻璃：不写叫法
    assert "中空：黑铝，黑色结构胶；" in got
    assert got.count("精磨四边。") == 1


# ---------------------------------------------------------------- 写法整理那一步

def test_the_prompt_asks_per_product_only_when_there_are_several_glass_types():
    from bll.formats import wording_pass as wp

    two = wp._req_prompt("精磨四边", "规则", "", [CFG_A, CFG_B], [])
    one = wp._req_prompt("精磨四边", "规则", "", [CFG_A], [])
    assert "by_product" in two and "by_product" not in one


def test_per_product_answer_is_vetted_labelled_and_packed_per_product():
    from bll.formats import wording_pass as wp
    from bll.rules import program

    answer = {"requirements": ["精磨四边。", "夹层：PVB透明胶片；"],
              "by_product": [{"product": CFG_A, "requirements": ["钢化：不打任何钢化标；", "夹层：封靓边；",
                                                                 "木箱包装，自提。"]},
                             {"product": CFG_B, "requirements": ["钢化：打CCC标+代码；", "中空：黑铝，黑色结构胶；",
                                                                 "裸片，自提。"]}]}
    res = wp.Result()
    got = program.sort_by_process(wp._assemble_answer(answer, [CFG_A, CFG_B], SOURCE, [], res, mode="自提"))
    assert got == ["精磨四边。",
                   "钢化：单夹胶玻璃不打任何钢化标，夹层中空玻璃打CCC标+代码；",
                   "夹层：PVB透明胶片；单夹胶玻璃封靓边；",
                   "中空：黑铝，黑色结构胶；",
                   "单夹胶玻璃木箱包装，夹层中空玻璃裸片，自提。"]


def test_a_per_row_dump_still_comes_out_without_repeats():
    """模型没照「几种玻璃」那几句交、照原件一行一行写回来（真跑见过的那一份）：至少不写两遍。"""
    from bll.formats import wording_pass as wp

    got = wp._assemble_answer({"requirements": PER_ROW}, [CFG_A, CFG_B], SOURCE, [], wp.Result(), mode="自提")
    assert len(got) == len(set(got))
    assert sum(1 for x in got if x.startswith("夹层")) == 1 and sum(1 for x in got if x.startswith("钢化")) == 1
    assert sum(1 for x in got if "精磨四边" in x) == 1


def test_a_group_that_names_no_known_product_counts_as_shared():
    from bll.formats import wording_pass as wp

    got = wp._groups_of({"by_product": [{"product": "别的玻璃", "requirements": ["钢化：正弯；"]},
                                        {"product": CFG_A, "requirements": ["夹层：封靓边；"]}]}, [CFG_A, CFG_B])
    assert got == [("", ["钢化：正弯；"]), (CFG_A, ["夹层：封靓边；"])]


def test_packaging_per_product_only_takes_words_the_source_says():
    from bll.formats import wording_pass as wp

    line, _why = wp.pack_line_by_product([], [("单夹胶玻璃", ["木箱包装，自提。"]), ("夹层中空玻璃", ["铁架，自提。"])],
                                         SOURCE, mode="自提")
    # 原件没提铁架：那一种照「没写包装」写裸片
    assert line == "单夹胶玻璃木箱包装，夹层中空玻璃裸片，自提。"
    same, _ = wp.pack_line_by_product(["木箱包装，自提。"], [("单夹胶玻璃", []), ("夹层中空玻璃", [])], SOURCE, mode="自提")
    assert same == "木箱包装，自提。"


# ---------------------------------------------------------------- 填表那一份：同一样不写两遍、附加计费的数量、需方补「公司」

def _build(obj, layout="order"):
    from bll.formats.ai_form import FormResult, _build

    out = FormResult()
    _build(out, obj, layout, source_text=SOURCE)
    return out


def _obj(**over):
    obj = {"customer": "河北佰卓宏飞建筑材料有限", "project_name": "锦州项目", "order_date": "2026 年 11月 05日",
           "items": [{"product_config": CFG_A, "height_mm": "2978", "width_mm": "1169", "qty": "2", "unit_price": "380"},
                     {"product_config": CFG_A, "height_mm": "1014", "width_mm": "1169", "qty": "2", "unit_price": "380"},
                     {"product_config": CFG_B, "height_mm": "1641", "width_mm": "6424", "qty": "1", "unit_price": "450"}],
           "extras": [{"name": "木箱包装", "unit": "个", "unit_price": "300"}],
           "requirements": "\n".join(PER_ROW), "delivery_mode": "自提"}
    obj.update(over)
    return obj


def test_build_never_prints_a_requirement_twice():
    out = _build(_obj())
    lines = [x for x in out.data["requirements"].splitlines() if x.strip()]
    assert len(lines) == len(set(lines)), lines
    assert sum(1 for x in lines if x.startswith("夹层")) == 1


def test_a_cut_off_company_name_gets_its_company():
    from bll.formats.ai_form import complete_company_name

    out = _build(_obj())
    assert out.data["customer"] == "河北佰卓宏飞建筑材料有限公司"
    assert complete_company_name("某某玻璃有限责任")[0] == "某某玻璃有限责任公司"
    assert complete_company_name("河北佰卓宏飞建筑材料有限公司") == ("河北佰卓宏飞建筑材料有限公司", "")
    assert complete_company_name("有限") == ("有限", "")


def test_a_per_piece_extra_without_a_count_is_asked_and_the_answer_rebuilds_the_money():
    from bll.formats.ai_form import EXTRA_ASK, rebuild

    obj = _obj()
    out = _build(obj)
    assert out.extra_asks == [(f"{EXTRA_ASK}0", "木箱数量（个）", [])]
    extra = out.data["contract_extras"][0]
    assert extra["name"] == "木箱" and extra["qty"] is None and extra["amount"] is None
    out.prebuild = {"obj": obj, "kwargs": {"layout_key": "order", "source_text": SOURCE}}
    values, data = rebuild(out, {f"{EXTRA_ASK}0": "1"})
    extra = data["contract_extras"][0]
    assert extra["qty"] == 1 and extra["amount"] == pytest.approx(300)


def test_the_extra_count_ask_reaches_the_missing_info_window():
    from types import SimpleNamespace

    from bll.formats.any_export import _plan_asks

    form = SimpleNamespace(values={}, extra_asks=[("extra:0", "木箱数量（个）", [])])
    asks = _plan_asks(form, SimpleNamespace(template=""))      # 没有模板：只看程序要问的那几项
    assert ("extra:0", "木箱数量（个）", "") in asks


def test_frame_and_lump_extras_are_not_asked_here():
    out = _build(_obj(extras=[{"name": "运费", "unit": "项", "unit_price": "500"},
                              {"name": "木箱", "unit": "个", "qty": "2", "unit_price": "300"}]))
    assert out.extra_asks == []


# ---------------------------------------------------------------- 产品名称：程序写得准的那几样

@pytest.mark.parametrize(("src", "want"), [
    ("15+pvb+15双超白钢化夹胶", "15mm超白钢化+PVB(透明)+15mm超白钢化"),
    ("8+pvb+8+16A黑铝+12全超白钢化夹胶中空", "8mm超白钢化+PVB(透明)+8mm超白钢化+16A黑铝+12mm超白钢化"),
    ("15mm超白钢化+PVB+15mm超白钢化", "15mm超白钢化+PVB(透明)+15mm超白钢化"),
])
def test_bare_film_gets_the_default_colour_and_double_colours_spread(src, want):
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config(src, "", temper="钢化", film_color="透明", glass_color="超白")[0] == want


# ---------------------------------------------------------------- 归类：随包规则

def test_the_universal_rules_ship_under_the_company_slugs():
    from bll.formats.wording_pass import split_rules
    from bll.knowledge.sources import load_shipped

    pages, problems = load_shipped()
    assert problems == []
    by = {p.slug: p for p in pages if p.kind == "rule"}
    for slug in ("fmt-requirements-general", "不写入合同的玻璃", "比对组-玻璃肋也要做", "jx-chat-unit-price",
                 "比对组-改过的单子与手写记号"):
        assert slug in by, slug
    _fill, configs, reqs = split_rules(list(by.values()))
    assert by["fmt-requirements-general"] in reqs and by["fmt-product-config-full-name"] in configs
    assert "封靓边" in by["fmt-requirements-general"].body


def test_a_company_copy_still_replaces_the_shipped_rule_with_the_same_slug():
    from bll.knowledge.model import Page
    from bll.knowledge.sources import load_shipped, merge

    shipped, _ = load_shipped()
    mine = Page(slug="不写入合同的玻璃", title="不写入合同的玻璃", body="本厂那一份", kind="rule", feature="format",
                layout="contract,order,detail", status="confirmed", source="db", owner="")
    got = [p for p in merge(shipped, [mine]) if p.slug == "不写入合同的玻璃"]
    assert [p.body for p in got] == ["本厂那一份"]
    closed = Page(slug="不写入合同的玻璃", title="不写入合同的玻璃", body="本厂那一份", kind="rule", feature="format",
                  layout="contract,order,detail", status="hidden", source="db", owner="")
    got = [p for p in merge(shipped, [closed]) if p.slug == "不写入合同的玻璃"]
    assert [p.source for p in got] == ["shipped"]


# ---------------------------------------------------------------- 真跑之后补的三道（2026-11-05 同日）

def test_a_shared_item_written_only_in_one_kinds_rows_moves_to_that_kind():
    """表里只有 15+pvb+15 那两行写「封靓边」，模型把它写在都一样那一份里：程序照原件的行挪到单夹胶玻璃下面。"""
    from bll.formats import wording_pass as wp
    from bll.rules import program

    answer = {"requirements": ["精磨四边。", "夹层：PVB透明胶片，封靓边；"],
              "by_product": [{"product": CFG_A, "requirements": ["钢化：不打任何钢化标；", "木箱包装，自提。"]},
                             {"product": CFG_B, "requirements": ["钢化：打CCC标+代码；", "裸片，自提。"]}]}
    got = program.sort_by_process(wp._assemble_answer(answer, [CFG_A, CFG_B], SOURCE, [], wp.Result(), mode="自提"))
    assert "夹层：PVB透明胶片；单夹胶玻璃封靓边；" in got


def test_items_found_in_every_kinds_rows_or_nowhere_stay_shared():
    from bll.formats.req_assemble import attribute

    groups = [(CFG_A, "单夹胶玻璃", []), (CFG_B, "夹层中空玻璃", [])]
    kept, moved = attribute(["钢化：打CCC标+代码；", "夹层：精磨四边；"], groups, SOURCE)
    assert kept == ["钢化：打CCC标+代码；", "夹层：精磨四边；"] and moved == groups


def test_argon_is_dropped_when_no_gap_is_argon_and_the_source_never_says_so():
    from bll.formats.ai_form import _tidy_insulating

    items = [{"product_config": CFG_B}]
    assert _tidy_insulating("中空：黑铝条，黑色结构胶，充氩气；", items, SOURCE) == "中空：黑铝条，黑色结构胶；"
    # 原件说了充氩气（哪怕配置写的是 A）照留；看不到原文的不动
    assert "充氩气" in _tidy_insulating("中空：黑铝条，充氩气；", items, SOURCE + "\n中空充氩气")
    assert "充氩气" in _tidy_insulating("中空：黑铝条，充氩气；", items, "")


def test_a_box_priced_per_piece_in_the_source_comes_back_when_the_model_drops_it():
    out = _build(_obj(extras=[]))
    assert [(x["name"], x["unit"], x["unit_price"]) for x in out.data["contract_extras"]] == [("木箱", "个", 300)]
    assert out.extra_asks and out.extra_asks[0][1] == "木箱数量（个）"


def test_plain_mark_with_a_bare_ccc_becomes_the_factory_wording():
    from bll.formats import wording_pass as wp

    assert wp._vet_line("钢化：打CCC标；", "精磨四边正常打标", set())[0] == "钢化：打CCC标+代码；"
    assert wp._vet_line("钢化：打CCC标；", "只打CCC标，不要代码", set())[0] == "钢化：打CCC标；"


def test_a_process_line_ends_with_a_semicolon():
    from bll.formats.req_assemble import merge_lines

    assert merge_lines(["中空：折弯铝条，黑色结构胶；飞边见图纸，飞边涂黑。", "精磨四边。"]) == \
        ["中空：折弯铝条，黑色结构胶；飞边见图纸，飞边涂黑；", "精磨四边。"]


def test_the_migration_script_only_reads_by_default(monkeypatch, capsys):
    """公司库那一半的迁移脚本：没有 --apply 一个字不写；--apply 不带 --all-upgraded 当场停下。"""
    import importlib
    import sys

    monkeypatch.syspath_prepend("tools")
    mig = importlib.import_module("rules_restructure_20261105")
    monkeypatch.setattr(sys, "argv", ["x", "--apply"])
    assert mig.main() == 2
    assert "每一台电脑都升上来之后" in capsys.readouterr().out
    # 换成本厂那一半的新一版：标题照旧分到写法整理的那一步（「加工要求」/「配置」）
    from bll.formats.wording_pass import is_config_rule, is_requirements_rule
    from types import SimpleNamespace

    assert is_requirements_rule(SimpleNamespace(title=mig.NEW_VERSIONS[38][1]))
    assert is_config_rule(SimpleNamespace(title=mig.PRODUCT_STYLE_TITLE))
    from bll.rules import program

    for _rid, (_no, params, _why) in mig.PROGRAM_PARAMS.items():
        assert program.validate("when_missing", params) == []


def test_the_answer_also_reaches_a_box_row_the_program_added():
    """模型没交木箱那一行、程序照原件补的：确认窗里答了几个，重算之后那一行有数量、有金额。"""
    from bll.formats.ai_form import EXTRA_ASK, rebuild

    obj = _obj(extras=[])
    out = _build(obj)
    key = out.extra_asks[0][0]
    assert key.startswith(EXTRA_ASK)
    out.prebuild = {"obj": obj, "kwargs": {"layout_key": "order", "source_text": SOURCE}}
    _values, data = rebuild(out, {key: "2"})
    extra = data["contract_extras"][0]
    assert extra["name"] == "木箱" and extra["qty"] == 2 and extra["amount"] == pytest.approx(600)
