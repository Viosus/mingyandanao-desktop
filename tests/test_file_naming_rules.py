# -*- coding: utf-8 -*-
"""文件起名单开一类（2026-11-14 用户：「现在合同的输出名字需要跟着锦绣前程的标准走，关于各种文件起名的规则可以单开一类」）。

钉的是承重口径（`bll/naming.py`、`bll/rules/program.py` 的 `file_name`）：
- 没有起名规则的厂：合同、订单、订货明细照 2026-11-05 那一种（年月日 + 客户 + 项目 + 单据），一字不变；对账单照它原来的名字；
- 有规则：照规则起；管哪几种单据看这一条的「版式」；「我自己」的那一条先、勾得少的先；
- 锦绣前程那一条：〈两位年月日〉〈客户〉 → 261031某某玻璃有限公司.xlsx；同名的接「_2」；
- 认不出的那一块不写、紧挨在它前面的字跟着不写；客户项目都认不出时那两块空着
  （2026-11-21 用户「没有客户和项目就空着，不要自己脑补」——来源文件名不再写进客户那一块）；
- 参数校验：只认那几块、文件名里放不了的字符不收、至少要有客户 / 项目 / 订单号；
- 规则中心：标题正文由参数写；「AI 规矩」页签「用在哪」写「文件起名」、单列一类（选别的功能不列它）；
  「转换规则」小窗里归「文件起名」那一组；起名的规则「用在哪」写成对话的钉回转格式。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll import naming  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.rules import program  # noqa: E402
from tests.every_row import every_row

DAY = datetime(2026, 10, 31, 10, 23, 45)


def _rule(pattern: str, *, layout: str = "contract", owner: str = "", status: str = "confirmed",
          rid: str = "rule:9", feature: str = "format") -> Page:
    title, body = program.render("file_name", {"pattern": pattern})
    return Page(slug=f"naming-{rid}", title=title, body=body, id=rid, feature=feature, layout=layout,
                kind="rule", owner=owner, status=status, source="db",
                extra={"enforce": "program", "type_code": "file_name", "params": {"pattern": pattern}})


# ---------------------------------------------------------------- 名字怎么拼

def test_jinxiu_standard_is_two_digit_date_and_customer():
    got = naming.render("〈两位年月日〉〈客户〉", customer="河北佰卓宏飞建筑材料有限公司", project="丰台一区",
                        kind="合同", now=DAY)
    assert got == "261031河北佰卓宏飞建筑材料有限公司"


def test_missing_piece_drops_the_text_right_before_it():
    pat = "〈两位年月日〉〈客户〉-〈项目〉"
    assert naming.render(pat, customer="甲公司", project="西安miumiu", now=DAY) == "261031甲公司-西安miumiu"
    assert naming.render(pat, customer="甲公司", project="", now=DAY) == "261031甲公司"
    # 前一块空着、后一块有：开头不留孤零零的「-」
    assert naming.render("〈客户〉-〈项目〉", customer="", project="某工程", now=DAY) == "某工程"


def test_no_customer_or_project_leaves_the_pieces_empty():
    """2026-11-21 用户「没有客户和项目就空着，不要自己脑补」：来源文件名不再写进客户那一块。"""
    assert naming.render("〈两位年月日〉〈客户〉", fallback="料单", now=DAY) == "261031"
    assert naming.render("〈年月日〉〈项目〉〈单据〉", fallback="料单", kind="订货明细", now=DAY) == "20261031订货明细"


def test_unsafe_characters_never_reach_the_file_name():
    got = naming.render("〈客户〉〈项目〉", customer="甲/乙", project="a:b", now=DAY)
    assert "/" not in got and ":" not in got


def test_all_pieces():
    got = naming.render("〈年月日〉_〈两位年月日〉_〈客户〉_〈项目〉_〈单据〉_〈订单号〉_〈时分秒〉", customer="甲",
                        project="乙", kind="订单", order_no="JX261031001", now=DAY)
    assert got == "20261031_261031_甲_乙_订单_JX261031001_102345"


@every_row("pattern, word", [
    ("", "要写"),
    ("〈两位年月日〉", "至少要有"),
    ("〈两位年月日〉〈需方〉", "认不出"),
    ("〈客户〉/〈项目〉", "放不了"),
    ("〈客户〉" + "很" * 21, "照写的字最多"),
    ("〈客户", "成对"),
])
def test_pattern_problems(pattern, word):
    bad = naming.problems(pattern)
    assert bad and any(word in b for b in bad), bad


def test_good_patterns_pass():
    for pat in ("〈两位年月日〉〈客户〉", "〈年月日〉〈客户〉〈项目〉〈单据〉", "〈订单号〉_〈时分秒〉", "〈客户〉-〈项目〉合同"):
        assert naming.problems(pat) == [], pat


# ---------------------------------------------------------------- 挑哪一条

def test_no_rule_keeps_the_2026_11_05_name():
    stem = naming.doc_stem("合同", "甲公司", "锦州项目", pages=[], owner="", now=DAY)
    assert stem == "20261031甲公司锦州项目合同"


def test_contract_rule_only_names_contracts():
    pages = [_rule("〈两位年月日〉〈客户〉", layout="contract")]
    assert naming.doc_stem("合同", "甲公司", "锦州项目", pages=pages, owner="", now=DAY) == "261031甲公司"
    # 大合同（Word）、不附明细的合同也是合同
    assert naming.doc_stem("合同", "甲公司", "", layout="big_contract", pages=pages, owner="", now=DAY) == "261031甲公司"
    assert naming.doc_stem("合同", "甲公司", "", layout="contract_flat", pages=pages, owner="", now=DAY) == "261031甲公司"
    # 订单不归它管：照缺省
    assert naming.doc_stem("订单", "甲公司", "锦州项目", pages=pages, owner="", now=DAY) == "20261031甲公司锦州项目订单"


def test_unconfirmed_or_wrong_feature_rules_do_not_name():
    for page in (_rule("〈两位年月日〉〈客户〉", status="pending"), _rule("〈两位年月日〉〈客户〉", feature="chat")):
        assert naming.doc_stem("合同", "甲公司", "", pages=[page], owner="", now=DAY) == "20261031甲公司合同"


def test_personal_rule_beats_company_rule_and_narrow_beats_wide():
    company_any = _rule("〈客户〉_〈时分秒〉", layout="any", rid="rule:1")
    company_contract = _rule("〈两位年月日〉〈客户〉", layout="contract", rid="rule:2")
    mine = _rule("〈订单号〉〈客户〉", layout="any", owner="czzhy", rid="rule:3")
    assert naming.doc_stem("合同", "甲", "", pages=[company_any, company_contract], owner="", now=DAY) == "261031甲"
    assert naming.doc_stem("订单", "甲", "", pages=[company_any, company_contract], owner="", now=DAY) == "甲_102345"
    assert naming.doc_stem("合同", "甲", "", order_no="JX1", pages=[company_any, company_contract, mine],
                           owner="czzhy", now=DAY) == "JX1甲"


def test_broken_rule_is_skipped():
    page = _rule("〈两位年月日〉〈客户〉")
    page.extra["params"] = {"pattern": "〈需方〉"}
    assert naming.doc_stem("合同", "甲", "", pages=[page], owner="", now=DAY) == "20261031甲合同"


def test_rule_that_writes_nothing_falls_back_to_the_default():
    page = _rule("〈订单号〉")
    assert naming.doc_stem("合同", "甲", "乙", pages=[page], owner="", now=DAY) == "20261031甲乙合同"


def test_rule_stem_is_none_without_a_rule():
    assert naming.rule_stem("对账单", "甲", "", pages=[], owner="") is None
    page = _rule("〈两位年月日〉〈客户〉对账单", layout="statement")
    assert naming.rule_stem("对账单", "甲", "", pages=[page], owner="", now=DAY) == "261031甲对账单"


# ---------------------------------------------------------------- 出口照它起名

def test_doc_file_name_uses_the_rule_and_appends_2(monkeypatch, tmp_path):
    from bll import exports
    from bll.knowledge import sources

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    monkeypatch.setattr(sources, "load_pages", lambda conn=None, owner=None, cfg=None: ([_rule("〈两位年月日〉〈客户〉")], {}))
    first = exports.doc_file_name("合同", "河北佰卓宏飞建筑材料有限公司", "丰台一区")
    from bll import clock

    day = clock.now().strftime("%y%m%d")
    assert first.name == f"{day}河北佰卓宏飞建筑材料有限公司.xlsx"
    first.write_bytes(b"x")
    second = exports.doc_file_name("合同", "河北佰卓宏飞建筑材料有限公司", "丰台一区")
    assert second.name == f"{day}河北佰卓宏飞建筑材料有限公司_2.xlsx"
    # 订单不归这一条管
    assert exports.doc_file_name("订单", "甲公司", "").name == f"{clock.now().strftime('%Y%m%d')}甲公司订单.xlsx"


def test_reading_rules_never_raises(monkeypatch):
    from bll.knowledge import sources

    def boom(*_a, **_k):
        raise OSError("快照读不出来")

    monkeypatch.setattr(sources, "load_pages", boom)
    assert naming.rule_pattern("contract") is None
    assert naming.doc_stem("合同", "甲", "", now=DAY) == "20261031甲合同"


def test_saved_stem_fills_blanks_from_the_order(monkeypatch):
    class _Conn:
        def execute(self, _sql, _args):
            class _Cur:
                def fetchone(self_inner):
                    return {"customer": "乙公司", "project_name": "某工程", "order_no": "JX9"}
            return _Cur()

    monkeypatch.setattr(naming, "rule_pattern", lambda layout, **_k: ("〈客户〉-〈项目〉", "rule:1")
                        if layout == "contract" else None)
    assert naming.saved_stem("contract", values={"customer": "甲公司"}, conn=_Conn(), order_id=1) == "甲公司-某工程"
    assert naming.saved_stem("order", values={"customer": "甲公司"}) is None


# ---------------------------------------------------------------- 规则中心里单开一类

def test_program_rule_type_is_registered_and_renders():
    assert "file_name" in program.TYPES
    assert program.validate("file_name", {"pattern": "〈两位年月日〉〈客户〉"}) == []
    assert program.validate("file_name", {"pattern": "〈两位年月日〉"})
    title, body = program.render("file_name", {"pattern": "〈两位年月日〉〈客户〉"})
    assert "〈两位年月日〉〈客户〉" in title
    assert "261031某某玻璃有限公司.xlsx" in body
    assert program.summary("file_name", {"pattern": "〈两位年月日〉〈客户〉"}).startswith("文件名")
    # 别的类型照旧不归它：apply 只跑 when_missing
    out = program.apply([("rule:1", "file_name", {"pattern": "〈客户〉"})], "", "", [], "contract")
    assert out.requirements == "" and not out.flags


def test_rules_page_lists_naming_rules_as_their_own_category():
    from bll.knowledge import listing

    naming_rule = _rule("〈两位年月日〉〈客户〉")
    other = Page(slug="x", title="配置写全称", body="……", id="rule:5", feature="format", kind="rule")
    keys = [k for k, _zh in listing.feature_choices(True)]
    assert naming.FILTER_KEY in keys
    assert naming.FILTER_KEY not in [k for k, _zh in listing.feature_choices(False)]
    assert listing.feature_hit(naming_rule, naming.FILTER_KEY)
    assert not listing.feature_hit(other, naming.FILTER_KEY)
    assert not listing.feature_hit(naming_rule, "format"), "选「转格式」不列起名的规则（单开一类）"
    assert listing.feature_hit(other, "format")
    cols = listing.columns(True)
    values = listing.row_values(naming_rule, True)
    assert values[cols.index("适用")] == naming.CATEGORY_ZH


def test_rules_window_groups_naming_rules_separately():
    from bll.formats import rules_window
    from bll.knowledge.assemble import Context, rules_for

    pages = [_rule("〈两位年月日〉〈客户〉")]
    lines = rules_for(Context(feature="format", layout="contract", owner=""), pages)
    assert [line.group for line in lines] == ["naming"]
    assert rules_window.group_said(lines[0]) == "文件起名"


def test_assistant_pins_naming_rules_to_format_and_lists_the_type():
    from bll.rules import assistant

    got = assistant.with_base_scope({"enforce": "program", "type": "file_name", "feature": "chat",
                                     "params": {"pattern": "〈两位年月日〉〈客户〉"}})
    assert got["feature"] == "format"
    cat = assistant.catalog()
    assert "file_name" in cat["type"]
    assert "〈两位年月日〉" in cat["params（file_name）"]["pattern"]
    page, bad = assistant.draft_page({**got, "layout": "contract"})
    assert not bad and page.title.startswith("文件名")
