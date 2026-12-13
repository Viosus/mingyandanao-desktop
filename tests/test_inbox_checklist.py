"""AI 收件箱清单与判定（2026-09-28）。

清单 2026-10-21 起照《下单信息表（新）》与《必查-从客户那来的信息》（`docs/ai收件箱/`）；判定口径见
`bll/inbox/checklist.py` 文件头。改之前那份问卷清单的规则机器另在 `tests/inbox_builders.legacy_checklist` 上测。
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

def test_the_template_follows_the_order_form_in_order():
    specs = _specs()
    keys = [s.key for s in specs]
    assert len(keys) == 51
    nos = [s.no for s in specs]
    # 题号没读成 0：YAML 会把键名 no 读成布尔值「否」（当天真踩到一次）
    assert 0 not in nos
    assert nos == sorted(nos) and nos[0] == 1 and nos[-1] == 47
    # 2026-12-12：45～47 三项只跟着单据问（`only_with_docs`，订单包那两种单据），别的单子不摆；恒问的照旧 48 项
    assert len([s for s in specs if not s.only_with_docs]) == 48
    assert {s.key for s in specs if s.only_with_docs} == {"plan_arrival_date", "dispatch_site", "config_in_contract"}
    assert keys[:5] == ["order_date", "delivery_date", "customer", "project_name", "contact_phone"]
    # 下单信息表（新）的先后：返利 → 产品明细 → 原片要求 → 价格 → 形状 → 磨边 → 钻铣 → 彩釉 → 钢化 → 夹层 → 中空 → 包装 → 运输
    order = [keys.index(k) for k in ("rebate", "product_detail", "raw_glass", "price", "shape", "edge", "cnc",
                                     "frit", "temper", "laminated", "insulated", "packaging", "transport")]
    assert order == sorted(order)


def test_conditions_hang_the_small_items_under_their_big_one():
    """必查表上小字的那几项挂在大字那一项的「是」下面（2026-10-21）。"""
    s = _by_key()
    tempered = ["全钢", "半钢", "弯钢"]
    assert s["temper"].when == {}
    assert s["mark"].when == {"temper": tempered}
    assert s["heat_soak"].when == {"temper": tempered}
    for key in ("frit_pattern", "frit_color"):
        assert s[key].when == {"frit": ["是"]}, key
    for key in ("film_type", "film_color", "film_thickness"):
        assert s[key].when == {"laminated": ["是"]}, key
    for key in ("spacer_color", "spacer", "spacer_method", "gas", "sealant", "seal_depth"):
        assert s[key].when == {"insulated": ["是"]}, key
    assert s["frit_drawing"].when == {"frit_pattern": ["其他（附图纸）"]}
    assert s["mark_drawing"].when == {"mark": ["打客户自带标"]}
    assert s["mark_position"].when == {"mark": ["打CCC", "打CCC+代码", "打客户自带标"]}
    assert s["delivery_address"].when == {"transport": ["我司送货（附位置）"]}
    assert s["shape_drawing"].when == {"shape": ["是（附图纸）"]}
    for key in ("adhesive_frame", "u_channel", "fly_edge"):
        assert s[f"{key}_drawing"].when == {key: ["是（附图纸）"]}, key
    # 大字的、下单信息表上的都恒问
    for key in ("delivery_date", "raw_glass", "price", "shape", "edge", "cnc", "frit", "laminated", "insulated",
                "packaging", "transport", "fly_edge", "adhesive_frame", "u_channel", "rebate", "order_date"):
        assert s[key].when == {}, key


def test_levels_follow_the_must_check_sheet():
    """大字必查 = 重要；下单信息表上有、必查表上没有的 = 必答；小字的选项与两份表上都没有的 = 可不填；
    「是」之后要附的图与送货位置 = 重要（要向客户要）。"""
    s = _by_key()
    big = ("delivery_date", "customer", "project_name", "contact_phone", "product_detail", "sizes", "raw_glass",
           "price", "shape", "edge", "cnc", "frit", "temper", "laminated", "insulated", "packaging", "transport")
    for key in big:
        assert s[key].required and s[key].important, key
    for key in ("order_date", "rebate"):
        assert s[key].required and not s[key].important, key
    small = ("frit_pattern", "frit_color", "mark", "mark_position", "film_type", "film_color", "film_thickness",
             "spacer_color", "spacer", "spacer_method", "gas", "fly_edge", "adhesive_frame", "u_channel")
    gone = ("salesman", "invoice_info", "process", "coating", "heat_soak", "sealant", "seal_depth")
    for key in small + gone:
        assert not s[key].required and not s[key].important, key
    for key in ("shape_drawing", "cnc_drawing", "frit_drawing", "mark_drawing", "fly_edge_drawing",
                "adhesive_frame_drawing", "u_channel_drawing", "delivery_address"):
        assert s[key].required and s[key].important, key


def test_upgraded_machine_config_still_gets_every_item():
    """数据盘那份 inbox.yaml 只写了一格开关：清单仍由随程序发的模板垫底（升级机器读不到新增段那个坑）。"""
    got = inbox_settings({"ai": {"auto_read_days": 3}})
    assert len(got["items"]) == 51
    assert got["ai"]["auto_read_days"] == 3
    assert got["ai"]["max_files_per_pass"] == 20        # 没写的开关照旧是缺省


# ---------------------------------------------------------------- 判定

def _resolve(evs, answers=None):
    settings = inbox_settings()
    res = checklist.resolve(checklist.load_specs(settings), evs, answers or {}, settings["synonyms"])
    return {r.spec.key: r for r in res}


def test_single_plain_pane_does_not_ask_mark_film_or_spacer():
    got = _resolve([Evidence("temper", "不钢化"), Evidence("laminated", "否"), Evidence("insulated", "否")])
    for key in ("mark", "heat_soak", "spacer", "spacer_color", "gas", "film_thickness", "film_type"):
        assert got[key].status == NOT_NEEDED, key
    assert got["edge"].status == MISSING           # 恒问的照问


def test_unknown_big_items_make_their_small_items_pending_not_missing():
    got = _resolve([])
    for key in ("temper", "laminated", "insulated", "frit"):
        assert got[key].status == MISSING and got[key].counts_as_missing, key
    assert got["mark"].status == PENDING and "钢化" in got["mark"].note
    assert got["film_type"].status == PENDING and "夹层" in got["film_type"].note
    assert got["spacer"].status == PENDING and "中空" in got["spacer"].note
    # 待定的不算「缺」——缺的是大字那一项
    assert not got["mark"].counts_as_missing


def test_mixed_configs_ask_the_union():
    got = _resolve([Evidence("insulated", "是", scope="6+12A+6", lines=60),
                    Evidence("insulated", "否", scope="6钢", lines=15),
                    Evidence("laminated", "否", scope="6+12A+6", lines=60),
                    Evidence("laminated", "否", scope="6钢", lines=15),
                    Evidence("temper", "全钢", scope="6钢", lines=15)])
    assert got["insulated"].status == RECEIVED
    assert "是（60 行）" in got["insulated"].value and "否（15 行）" in got["insulated"].value
    assert got["spacer"].status == MISSING                # 中空那几行要问（可不填：不算缺）
    assert not got["spacer"].counts_as_missing
    assert got["film_type"].status == NOT_NEEDED          # 两种都不是夹层
    assert got["mark"].status == MISSING                  # 钢化的要问马克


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
    got = _resolve([Evidence("insulated", "是", scope="6+12A+6", lines=2),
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
           Evidence("temper", "全钢", scope="x", lines=1)]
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
