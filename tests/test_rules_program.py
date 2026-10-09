# -*- coding: utf-8 -*-
"""程序执行的规则（`bll/rules/program.py`，2026-10-09）。

钉住的口径：
- 类型目录由开发者写，参数过程序校验；人看到的那句话由程序按参数写；
- 「原件没写时」：模型抄回来的与原文里都没有那几个字才算没写；条件不成立、版式没有加工要求那一栏的不动；
- 补的那一行接在编号条目末尾、往下接着编号，**原有的行一个字不动**；没编号的接在开头那几行后面；
- 补了就点名「按本厂缺省补的」；问人的那两种只多一问、不动正文；看不到原文时说一句。
"""

from __future__ import annotations

from bll.rules import program

GRIND = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
MARK = {"name": "钢化标", "detect": ["CCC", "3C", "钢化标", "自带标"], "value": "打CCC+代码", "mode": "ask_prefilled",
        "when": "always"}
SPACER = {"name": "中空", "detect": ["铝条", "暖边"], "value": "折弯铝条，黑色结构胶", "mode": "fill", "when": "insulated"}

REQ = "项目名称：某项目\n1、钢化：白色釉料；\n2、夹层：PVB透明胶片；\n裸片，自提。\n此单价含税。"
ITEMS = [{"product_config": "8mm超白钢化+1.52PVB+8mm超白钢化", "width_mm": 1200, "height_mm": 2400}]


def test_validate_takes_only_well_formed_params():
    assert program.validate("when_missing", GRIND) == []
    assert program.validate("dsl", GRIND), "类型目录之外的不收"
    bad = dict(GRIND, detect=[], mode="whatever", when="sometimes")
    problems = program.validate("when_missing", bad)
    assert len(problems) == 3
    assert program.validate("when_missing", dict(GRIND, when="small_piece")), "小于 N 毫米要写 N"
    assert program.validate("when_missing", dict(GRIND, value="")), "要补就得写本厂的写法"


def test_render_writes_the_sentence_people_see():
    title, body = program.render("when_missing", GRIND)
    assert title == "原件没写磨边，补「精磨四边」"
    assert "「磨」" in body and "不发给 AI" in body


def test_fill_inserts_after_the_numbered_block_and_leaves_every_line_alone():
    got = program.apply([("rule:1", "when_missing", GRIND)], REQ, "原文里也没有那一项", ITEMS, "contract")
    lines = got.requirements.splitlines()
    assert lines[3] == "3、磨边：精磨四边；"
    assert [line for line in lines if line != "3、磨边：精磨四边；"] == REQ.splitlines(), "原有的行一个字不动"
    assert got.added == ["磨边（精磨四边）"] and "按本厂缺省补的" in got.flags[0]


def test_nothing_is_added_when_either_the_reply_or_the_source_has_it():
    assert program.apply([("r", "when_missing", GRIND)], REQ + "\n精磨四边。", "", ITEMS, "contract").added == []
    got = program.apply([("r", "when_missing", GRIND)], REQ, "原件：粗磨两边", ITEMS, "contract")
    assert got.added == [] and got.requirements == REQ, "模型漏抄而原件写着别的写法时，补缺省值就是编数"


def test_conditions_and_layouts_gate_the_rule():
    assert program.apply([("r", "when_missing", SPACER)], REQ, "无", ITEMS, "contract").added == [], "不是中空"
    hollow = [{"product_config": "6mm+12Ar+6mm钢化中空"}]
    assert program.apply([("r", "when_missing", SPACER)], REQ, "无", hollow, "contract").added
    assert program.apply([("r", "when_missing", GRIND)], REQ, "无", ITEMS, "statement").requirements == REQ, \
        "对账单没有加工要求那一栏"
    small = dict(GRIND, when="small_piece", n=300)
    assert program.apply([("r", "when_missing", small)], REQ, "无", ITEMS, "contract").added == []
    tiny = [{"product_config": "6mm钢化", "width_mm": 254, "height_mm": 2639}]
    assert program.apply([("r", "when_missing", small)], REQ, "无", tiny, "contract").added


def test_ask_modes_only_add_a_question():
    got = program.apply([("rule:2", "when_missing", MARK)], REQ, "无", ITEMS, "contract")
    assert got.requirements == REQ and [(a.name, a.prefill, a.rule_ref) for a in got.asks] == [
        ("钢化标", "打CCC+代码", "rule:2")]
    empty = dict(MARK, mode="ask_empty")
    assert program.apply([("r", "when_missing", empty)], REQ, "无", ITEMS, "contract").asks[0].prefill == ""


def test_unnumbered_requirements_get_an_unnumbered_line_after_the_head():
    req = "项目名称：某项目\n钢化：打客户自带标；\n此单价含税。"
    got = program.apply([("r", "when_missing", GRIND)], req, "无", ITEMS, "contract")
    assert got.requirements.splitlines() == ["项目名称：某项目", "磨边：精磨四边；", "钢化：打客户自带标；", "此单价含税。"]


def test_it_says_so_when_it_cannot_see_the_source():
    got = program.apply([("r", "when_missing", GRIND)], REQ, "", ITEMS, "contract")
    assert any("程序看不到原文" in f for f in got.flags)


def test_broken_params_are_skipped_and_said():
    got = program.apply([("rule:9", "when_missing", {"name": "磨边"})], REQ, "无", ITEMS, "contract")
    assert got.requirements == REQ and "参数不对" in got.flags[0]


def test_a_program_rule_is_stored_with_the_sentence_the_program_writes(tmp_path, monkeypatch):
    from bll.auth import caps
    from bll.auth.service import Identity
    from bll.knowledge.model import Page
    from bll.rules import store
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("rev", "basic", "cloud", "jxqc",
                                                                          caps=("kb.review",)))
    conn = db.connect(tmp_path / "prog.db")
    try:
        page = Page(slug="", title="随便写的标题", body="模型写的正文", kind="rule", feature="format", layout="contract")
        page.extra = {"enforce": "program", "type_code": "when_missing", "params": GRIND}
        ok, _said, ref = store.propose(conn, page)
        assert ok
        v = store.get_version(conn, int(ref[4:]))
        assert (v.enforce, v.type_code, v.params) == ("program", "when_missing", GRIND)
        assert (v.title, v.body) == program.render("when_missing", GRIND), "正文由程序按参数写"
        bad = Page(slug="", title="x", body="y", kind="rule", feature="format", layout="contract")
        bad.extra = {"enforce": "program", "type_code": "when_missing", "params": {"name": "磨边"}}
        ok, said, _r = store.propose(conn, bad)
        assert not ok and said.startswith("程序规则的参数不对")
    finally:
        conn.close()
