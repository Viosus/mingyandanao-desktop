"""AI 收件箱清单与判定（2026-09-28）。

清单逐题对问卷《业务员对接信息清单》HTML 里的 relation 属性；判定口径见 `bll/inbox/checklist.py` 文件头。
"""

from __future__ import annotations

from bll.inbox import checklist
from bll.inbox.checklist import (CONFIRMED, CONFLICT, INFERRED, MANUAL, MISSING, NOT_NEEDED, PARTIAL,
                                 PENDING, RECEIVED, Evidence)
from bll.inbox.config import inbox_settings


def _specs():
    return checklist.load_specs(inbox_settings())


def _by_key():
    return {s.key: s for s in _specs()}


# ---------------------------------------------------------------- 清单本身

def test_the_template_has_every_questionnaire_item_in_order():
    specs = _specs()
    keys = [s.key for s in specs]
    assert len(keys) == 33                     # 31 题，第 3 题三格
    nos = [s.no for s in specs]
    # 题号没读成 0：YAML 会把键名 no 读成布尔值「否」（当天真踩到一次）
    assert 0 not in nos
    assert nos == sorted(nos) and nos[0] == 1 and nos[-1] == 31
    assert keys[:5] == ["salesman", "order_date", "customer", "project_name", "contact_phone"]


def test_conditions_match_the_questionnaire_relations():
    s = _by_key()
    three = ["夹层", "中空", "夹层中空"]
    four = ["钢化单片", "夹层", "中空", "夹层中空"]
    assert s["temper"].when == {"process": three}
    assert s["mark"].when == {"process": four}
    assert s["heat_soak"].when == {"process": four}
    assert s["fly_edge"].when == {"process": three}
    for key in ("spacer", "gas", "sealant", "seal_depth"):
        assert s[key].when == {"process": ["中空", "夹层中空"]}, key
    for key in ("film_thickness", "film_color", "film_type"):
        assert s[key].when == {"process": ["夹层", "夹层中空"]}, key
    assert s["mark_drawing"].when == {"mark": ["打客户自带标"]}
    assert s["mark_position"].when == {"mark": ["打CCC", "打CCC+代码", "打客户自带标"]}
    assert s["delivery_address"].when == {"transport": ["我司送货（附位置）"]}
    assert s["shape_drawing"].when == {"shape": ["是（附图纸）"]}
    # 问卷上不带星号的两题
    assert s["invoice_info"].required is False
    assert s["mark_position"].required is False
    # 恒问的几题（问卷 relation 是「加工 1..5 任一」= 恒问）
    for key in ("coating", "edge", "shape", "cnc", "packaging", "transport"):
        assert s[key].when == {}, key


def test_upgraded_machine_config_still_gets_every_item():
    """数据盘那份 inbox.yaml 只写了一格开关：清单仍由随程序发的模板垫底（升级机器读不到新增段那个坑）。"""
    got = inbox_settings({"ai": {"auto_read_days": 3}})
    assert len(got["items"]) == 33
    assert got["ai"]["auto_read_days"] == 3
    assert got["ai"]["max_files_per_pass"] == 20        # 没写的开关照旧是缺省


# ---------------------------------------------------------------- 判定

def _resolve(evs, answers=None):
    settings = inbox_settings()
    res = checklist.resolve(checklist.load_specs(settings), evs, answers or {}, settings["synonyms"])
    return {r.spec.key: r for r in res}


def test_single_plain_pane_does_not_ask_temper_mark_or_heat_soak():
    got = _resolve([Evidence("process", "普通单片")])
    for key in ("temper", "mark", "heat_soak", "spacer", "film_thickness", "fly_edge"):
        assert got[key].status == NOT_NEEDED, key
    assert got["edge"].status == MISSING           # 恒问的照问


def test_unknown_process_makes_dependent_items_pending_not_missing():
    got = _resolve([])
    assert got["process"].status == MISSING
    assert got["temper"].status == PENDING
    assert "加工" in got["temper"].note
    # 待定的不算「缺」——缺的是「加工」那一项
    assert not got["temper"].counts_as_missing


def test_mixed_configs_ask_the_union():
    got = _resolve([Evidence("process", "中空", scope="6+12A+6", lines=60),
                    Evidence("process", "钢化单片", scope="6钢", lines=15)])
    assert got["process"].status == RECEIVED
    assert "中空（60 行）" in got["process"].value and "钢化单片（15 行）" in got["process"].value
    assert got["spacer"].status == MISSING                # 中空那几行要问
    assert got["film_type"].status == NOT_NEEDED          # 两种都不是夹层
    assert got["mark"].status == MISSING                  # 钢化单片与中空都要问马克


def test_two_sources_disagreeing_is_a_conflict():
    got = _resolve([Evidence("edge", "精磨四边", source="合同"), Evidence("edge", "粗磨", source="料单备注")])
    assert got["edge"].status == CONFLICT
    same = _resolve([Evidence("edge", "精磨四边"), Evidence("edge", "四边精磨")])
    assert same["edge"].status == RECEIVED


def test_text_containment_is_not_a_conflict():
    got = _resolve([Evidence("project_name", "冠鲁（A地块）"), Evidence("project_name", "冠鲁（A地块）一期")])
    assert got["project_name"].status == RECEIVED
    assert got["project_name"].value == "冠鲁（A地块）一期"


def test_fallback_inference_gives_way_to_a_real_source_without_conflict():
    got = _resolve([Evidence("contact_phone", "0531-1234567", kind=INFERRED, fallback=True, rule="客户资料"),
                    Evidence("contact_phone", "13800000000", source="下单资料")])
    assert got["contact_phone"].status == RECEIVED
    assert got["contact_phone"].value == "13800000000"


def test_standard_based_inference_disagreeing_with_the_text_is_a_conflict():
    """配置写 12A（按工艺标准 = 不充气），加工要求写充氩——要营运去问，不许悄悄挑一个。"""
    got = _resolve([Evidence("process", "中空", scope="6+12A+6", lines=2),
                    Evidence("gas", "否", kind=INFERRED, rule="12A 不带 R", scope="6+12A+6", lines=2),
                    Evidence("gas", "充氩气", source="合同")])
    assert got["gas"].status == CONFLICT


def test_manual_answer_is_most_trusted_but_still_conflicts_with_the_original():
    got = _resolve([], {"salesman": {"mode": "fill", "value": "张三", "by": "a@pc", "at": "2026-09-28 10:00"}})
    assert got["salesman"].status == MANUAL and got["salesman"].value == "张三"
    clash = _resolve([Evidence("salesman", "李四", source="任务单")],
                     {"salesman": {"mode": "fill", "value": "张三"}})
    assert clash["salesman"].status == CONFLICT


def test_confirmation_only_holds_while_the_inferred_value_is_unchanged():
    evs = [Evidence("heat_soak", "否", kind=INFERRED, fallback=True, rule="没提均质"),
           Evidence("process", "中空", scope="x", lines=1)]
    ok = _resolve(evs, {"heat_soak": {"mode": "confirm", "value": "否"}})
    assert ok["heat_soak"].status == CONFIRMED
    stale = _resolve(evs, {"heat_soak": {"mode": "confirm", "value": "是"}})
    assert stale["heat_soak"].status == INFERRED


def test_partial_counts_as_missing_and_optional_missing_does_not():
    got = _resolve([Evidence("sizes", "2 / 3 行有宽高", partial="1 行没写宽高")])
    assert got["sizes"].status == PARTIAL and got["sizes"].counts_as_missing
    assert got["invoice_info"].status == MISSING and not got["invoice_info"].counts_as_missing


def test_choice_values_map_to_the_questionnaire_options():
    s = _by_key()
    syn = inbox_settings()["synonyms"]
    assert checklist.match_option(s["rebate"], "无返利", syn) == "否"          # 最长的词赢
    assert checklist.match_option(s["rebate"], "返利按5%", syn) == "是（提供价格）"
    assert checklist.match_option(s["mark"], "打3C标+代码", syn) == "打CCC+代码"
    assert checklist.match_option(s["transport"], "自提（√）", syn) == "客户自提"
    assert checklist.match_option(s["edge"], "倒棱", syn) == ""               # 归不上就是归不上
