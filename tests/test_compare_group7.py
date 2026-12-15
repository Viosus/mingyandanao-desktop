# -*- coding: utf-8 -*-
"""比对组组7（2026-10-19）：一条聊天记录「15+瓷白+15双白玻夹胶，尺寸2558*858=1，精磨四边不钢化，350元一平方出厂。
保定代丽 13800000000,7天。」→ 员工开的《订单》（不是合同）。真跑（qwen3.8-max 填表）照出来的几处与改法：

- 「350元一平方出厂」的「出厂」是出厂价 = 自提：落地前核对（`form_check._check_delivery`）与写法整理的包装行
  （`wording_pass.pack_line`）两道闸同一份判据 `form_check.says_exworks`；「出厂日期」「出厂检验」不算；
- 交期只写「，7天。」、或第一遍把它抄成标题「工期」的一段：交货日期 = 订货日期往后 7 天（`ai_form._lead_days_in`）；
- 订单也填开单当天、也贴本厂固定话术（成品质量符合国标 / 此单价含税 / 尾段），同加工承揽合同（`_has_requirements_block`）；
- 订单的加工要求按本厂开关 `contract_wording.order_numbered` 编号，在出表那一步（确认窗里答的那几行也编得上）；
- 原件明说「不钢化」，钢化标那条程序规则不补不问（`program._negated`）；
- 配置闸门放行夹胶简写「15+瓷白+15双白玻夹胶」→「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」，改了数 / 颜色 / 钢化照拒。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from tests.every_row import every_row

CHAT = "15+瓷白+15双白玻夹胶，尺寸2558*858=1，精磨四边不钢化，350元一平方出厂。保定代丽 13800000000,7天。"
SHORT = "15+瓷白+15双白玻夹胶"
FULL = "15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻"


@pytest.fixture
def frozen_day(monkeypatch):
    """开单当天钉在北京时间 2026-10-20（员工开这张订单的那天）。"""
    from bll import clock

    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 20, 9, 0, tzinfo=timezone(timedelta(hours=8))))


def _wording(monkeypatch, **extra):
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_wording", lambda: {**ai_form._WORDING_DEFAULTS, **extra})


def _obj(**over) -> dict:
    obj = {"customer": "保定代丽", "order_date": None, "delivery_date": None, "delivery_mode": "自提",
           "items": [{"product_config": SHORT, "glass_no": None, "height_mm": "2558", "width_mm": "858",
                      "qty": "1", "area_m2": None, "unit_price": "350", "amount": None}],
           "requirements": "精磨四边。\n裸片，自提。", "texts": [{"title": "工期", "body": "7天"}]}
    obj.update(over)
    return obj


# ---------------------------------------------------------------- 出厂 = 自提

@every_row("text, ok", [
    ("350元一平方出厂。", True), ("含税出厂价", True), ("单价 350 元/㎡ 出厂", True), ("180/平方米出厂", True),
    ("出厂日期 2026-10-19", False), ("出厂检验合格", False), ("裸片 自提", False), ("", False), (None, False),
])
def test_says_exworks(text, ok):
    from bll.formats.form_check import says_exworks

    assert says_exworks(text) is ok


def test_the_delivery_mode_survives_the_gate_when_the_source_says_exworks():
    from bll.formats import form_check

    obj = {"delivery_mode": "自提"}
    form_check._check_delivery(obj, CHAT, form_check.VerifyReport())          # noqa: SLF001
    assert obj["delivery_mode"] == "自提"
    other = {"delivery_mode": "自提"}
    form_check._check_delivery(other, "15+瓷白+15 350元一平方 保定代丽", form_check.VerifyReport())   # noqa: SLF001
    assert other["delivery_mode"] is None, "原文一个提货词都没有照旧不采信"


def test_pack_line_keeps_self_pickup_backed_by_exworks():
    from bll.formats import wording_pass

    new, _ = wording_pass.pack_line(["裸片，自提。"], CHAT)
    assert new == "裸片，自提。"
    new, _ = wording_pass.pack_line(["裸片，自提。"], "15+瓷白+15 350元一平方 保定代丽")
    assert new == "裸片。", "没说出厂价、没说自提，自提那半句照旧拿掉"


# ---------------------------------------------------------------- 「7天」是交期

def test_lead_days_from_a_bare_tail_and_from_a_titled_text():
    from bll.formats import ai_form

    assert ai_form._lead_days_in(CHAT) == {7}                                  # noqa: SLF001
    assert ai_form._lead_days_in("", [{"title": "工期", "body": "7天"}]) == {7}  # noqa: SLF001
    # 2026-10-25 用户「提到天数一定是交货日期」：说明段标题不是工期的、「交货时间：15天内」这种没写「工期」的也认
    # （原先只认标题带工期的与行末光写的）；「天气」不是天数
    assert ai_form._lead_days_in("", [{"title": "联系人", "body": "7天"}]) == {7}    # noqa: SLF001
    assert ai_form._lead_days_in("", [{"title": "联系方式与工期", "body": "保定代丽\n13800000000,7天。"}]) == {7}  # noqa: SLF001
    assert ai_form._lead_days_in("高 2558 宽 858 数量 7 天气晴") == set()         # noqa: SLF001
    assert ai_form._lead_days_in("交货时间：15天内安排发货") == {15}            # noqa: SLF001
    assert ai_form._lead_days_in("工期 7 天；另一批 10天。") == {7, 10}           # noqa: SLF001


def test_delivery_is_the_order_day_plus_the_bare_lead():
    from bll.formats import ai_form

    when, said = ai_form._delivery_from_lead("2026 年 10月 20日", CHAT)          # noqa: SLF001
    assert when == "2026 年 10月 27日" and "7 天" in said
    when, _ = ai_form._delivery_from_lead("2026 年 10月 20日", "", texts=[{"title": "工期", "body": "7天"}])  # noqa: SLF001
    assert when == "2026 年 10月 27日"
    assert ai_form._delivery_from_lead("2026 年 10月 20日", "工期 7 天；另一批 10天。")[0] == ""   # noqa: SLF001


# ---------------------------------------------------------------- 订单：开单当天、固定话术、交期

def test_the_order_layout_takes_the_issue_day_the_fixed_wording_and_the_lead(monkeypatch, frozen_day):
    from bll.formats import ai_form

    _wording(monkeypatch, order_date_today=True, price_note="此单价含税", before_price=["成品质量符合国标。"],
             tail=["发货前付清余款", "如需代办运输运费另计。"], drop_when_ship=["如需代办运输运费另计。"])
    out = ai_form.FormResult()
    ai_form._build(out, _obj(), "order", [], needs_pickup=False, source_text=CHAT)        # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 20日"
    assert out.data["delivery_date"] == "2026 年 10月 27日", out.flags
    lines = out.data["requirements"].splitlines()
    assert lines == ["精磨四边。", "成品质量符合国标。", "此单价含税。", "裸片，自提。", "发货前付清余款",
                     "如需代办运输运费另计。"], lines


def test_the_statement_layout_still_keeps_the_original_date(monkeypatch, frozen_day):
    from bll.formats import ai_form

    _wording(monkeypatch, order_date_today=True, price_note="此单价含税")
    out = ai_form.FormResult()
    ai_form._build(out, _obj(order_date="2026.10.12"), "statement", [], needs_pickup=False)   # noqa: SLF001
    assert out.data["order_date"] == "2026 年 10月 12日"
    assert "此单价含税" not in out.data["requirements"]


# ---------------------------------------------------------------- 订单加工要求编号

def test_order_requirement_lines_get_numbered_but_the_head_and_the_sheet_block_do_not():
    from bll.exports_piece_sheet import number_requirement_lines as f

    text = "项目名称：某工程\n精磨四边。\n成品质量符合国标。\n此单价含税。\n裸片，自提。\n\n下单信息：\n 包装：木箱"
    assert f(text) == ("项目名称：某工程\n1、精磨四边。\n2、成品质量符合国标。\n3、此单价含税。\n4、裸片，自提。"
                       "\n\n下单信息：\n 包装：木箱")
    assert f("1、精磨四边。\n2、裸片。") == "1、精磨四边。\n2、裸片。"
    assert f("") == ""


def test_the_order_sheet_numbers_the_lines_only_when_the_factory_says_so(monkeypatch, tmp_path):
    from openpyxl import load_workbook

    from bll import exports_order_xls

    data = {"customer": "保定代丽", "order_date": "2026 年 10月 20日", "delivery_date": "2026 年 10月 27日",
            "items": [{"product_config": FULL, "glass_no": "", "height_mm": 2558, "width_mm": 858, "qty": 1,
                       "area_m2": 2.1948, "unit_price": 350, "amount": 768.17}],
            "total_qty": 1, "total_area": 2.1948, "total_amount": 768.17,
            "requirements": "精磨四边。\n成品质量符合国标。\n此单价含税。\n裸片，自提。"}

    def block(path) -> str:
        ws = load_workbook(path).active
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("加工要求"):
                    return c.value
        raise AssertionError("订单上没有加工要求那一栏")

    monkeypatch.setattr(exports_order_xls, "_numbered_requirements", lambda: True)
    path, _missing, _note = exports_order_xls.render_order_sheet(data, {}, out_path=tmp_path / "编号.xlsx")
    assert "1、精磨四边。" in block(path) and "4、裸片，自提。" in block(path)
    monkeypatch.setattr(exports_order_xls, "_numbered_requirements", lambda: False)
    path, _missing, _note = exports_order_xls.render_order_sheet(data, {}, out_path=tmp_path / "不编号.xlsx")
    assert "1、" not in block(path) and "精磨四边。" in block(path)


def test_the_numbering_switch_comes_from_the_factory_profile_and_must_be_a_boolean(monkeypatch, jx_company):
    from bll import company
    from bll.auth.company_provision import validate_company_yaml
    from bll.formats import ai_form

    prof = {**jx_company, "contract_wording": {**jx_company["contract_wording"], "order_numbered": True}}
    monkeypatch.setattr(company, "load_company_config", lambda: prof)
    assert ai_form._wording()["order_numbered"] is True                         # noqa: SLF001
    assert ai_form._WORDING_DEFAULTS["order_numbered"] is False                 # noqa: SLF001
    ok_text = 'name: "x"\ncontract_wording:\n  order_numbered: true\n'
    bad_text = 'name: "x"\ncontract_wording:\n  order_numbered: "true"\n'
    assert validate_company_yaml(ok_text)[1] == ""
    assert "order_numbered" in validate_company_yaml(bad_text)[1]


# ---------------------------------------------------------------- 「不钢化」：钢化标不补不问

def test_a_negated_process_is_neither_filled_nor_asked():
    from bll.rules import program

    stamp = ("rule:29", "when_missing", {"name": "钢化", "mode": "ask_prefilled", "value": "打CCC标+代码",
                                         "detect": ["CCC", "3C", "钢化标", "自带标", "打标", "钢标", "商标", "正标", "反标"]})
    items = [{"product_config": SHORT, "height_mm": 2558, "width_mm": 858}]
    got = program.apply([stamp], "精磨四边。", CHAT, items, "order")
    assert not got.asks and "钢化" not in got.requirements
    got = program.apply([stamp], "精磨四边。", "15+瓷白+15 精磨四边 350元一平方", items, "order")
    assert [a.name for a in got.asks] == ["钢化"], "原件没提钢化标也没说不钢化，照旧问"
    filled = ("rule:x", "when_missing", {"name": "钢化", "mode": "fill", "value": "打CCC标+代码",
                                         "detect": ["CCC", "钢化标"]})
    assert "钢化" not in program.apply([filled], "", "15+15 不钢化", items, "contract").requirements
    assert program._negated("钢化", "精磨四边不钢化") and not program._negated("钢化", "钢化：正弯")   # noqa: SLF001


# ---------------------------------------------------------------- 配置闸门：夹胶简写

@every_row("dst, ok", [
    (FULL, True),
    ("15mm白玻+PVB（瓷白）+15mm白玻", True),
    ("15mm超白+PVB（瓷白）+PVB（透明）+15mm超白", False),        # 添了原文里没有的玻璃颜色
    ("12mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻", False),        # 改了数字
    ("15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻钢化", False),    # 改了钢化程度
    ("15mm白玻+PVB（透明）+15mm白玻", False),                    # 丢了瓷白
    ("15mm白玻+1.52PVB（瓷白）+15mm白玻", False),               # 添了胶片厚度
    ("15mm白玻+PVB（瓷白）+PVB（透明）+PVB（透明）+15mm白玻", False),   # 一层胶片变三层？两层多出的……
])
def test_the_laminated_shorthand_is_accepted_only_as_the_same_glass(dst, ok):
    from bll.formats import sheet_facts

    why = sheet_facts._config_safe(SHORT, dst, CHAT)                            # noqa: SLF001
    assert (why == "") is ok, (dst, why)


def test_a_numbered_film_does_not_get_a_second_film_for_free():
    from bll.formats import sheet_facts

    why = sheet_facts._config_safe("6+1.52PVB+6", "6mm白玻+1.52PVB+PVB（透明）+6mm白玻", "6+1.52PVB+6 夹胶")   # noqa: SLF001
    assert why == "改了层数"
    assert sheet_facts._config_safe("6+1.52PVB+6", "6mm白玻+1.52PVB+6mm白玻", "6+1.52PVB+6") == "添了原文里没有的玻璃颜色"  # noqa: SLF001


def test_apply_config_names_rewrites_the_chat_shorthand_in_place():
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": SHORT}]
    changed, rejected = apply_config_names(rows, [{"原文": SHORT, "写成": FULL}], context=CHAT)
    assert changed == 1 and rows[0]["product_config"] == FULL and not rejected, rejected


def test_the_requirements_prompt_lets_a_rule_write_a_line_from_the_config():
    """订单那条本厂规则要按配置写一行胶片（2026-10-19 组7 真跑：开头那句「原件里没有的不许添」压住了它，模型一次都没写）。"""
    from bll.formats import wording_pass

    text = wording_pass._req_prompt("精磨四边不钢化", "", "", ["15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻"], [])   # noqa: SLF001
    assert "照配置写" in text and "原件里没有的一样都不许添" in text


def test_requirement_lines_are_sorted_by_process_and_the_rest_keep_their_order():
    """真跑两遍模型都把胶片那一行摆在磨边前面；员工的订单是 磨边 → 胶片 → 成品质量 → 价格 → 包装。"""
    from bll.rules import program

    got = program.sort_by_process(["PVB瓷白胶片，PVB透明胶片，胶片厚度无要求", "精磨四边。", "裸片，自提。"])
    assert got == ["精磨四边。", "PVB瓷白胶片，PVB透明胶片，胶片厚度无要求", "裸片，自提。"]
    kept = ["膜系XDTN0080，膜面在室外看第4面；", "精磨四边。", "钢化：正弯，打客户自带标；", "中空：黑铝，黑色结构胶；", "珍珠棉+木箱，送至三水。"]
    assert program.sort_by_process(kept) == kept, "已经按先后排好的一行不动"
    assert program.sort_by_process(["裸片。", "成品质量符合国标。", "精磨四边。"]) == ["精磨四边。", "裸片。", "成品质量符合国标。"]
    assert program.sort_by_process([]) == []


_ORDER_DATA = {"customer": "保定代丽", "order_date": "2026 年 10月 20日", "delivery_date": "2026 年 10月 27日",
               "items": [{"product_config": FULL, "glass_no": "", "height_mm": 2558, "width_mm": 858, "qty": 1,
                          "area_m2": 2.1948, "unit_price": 350, "amount": 768.17}],
               "total_qty": 1, "total_area": 2.1948, "total_amount": 768.17,
               "requirements": "精磨四边。\n成品质量符合国标。\n此单价含税。\n裸片，自提。"}


def _label_row(ws, label: str) -> int:
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.strip().startswith(label):
                return c.row
    raise AssertionError(f"表上没有「{label}」")


def test_the_order_prints_the_balance_as_the_total_when_no_deposit_was_given(monkeypatch, tmp_path):
    """2026-10-20 用户四选一「订单只填应付余额 = 合计，预付订金空着」；合同的缺省定金对订单不起作用。"""
    from openpyxl import load_workbook

    from bll import exports_order_xls

    _wording(monkeypatch, deposit_percent=30, deposit_round_to=100)
    assert exports_order_xls.money({"total_amount": 768.17}, {}) == (768.17, None, 768.17)
    assert exports_order_xls.money({"total_amount": 93395.15, "deposit": 19000.0}, {}) == (93395.15, 19000.0, 74395.15)
    assert exports_order_xls.money({"total_amount": None}, {}) == (None, None, None), "合计算不出三格都空着"
    path, missing, note = exports_order_xls.render_order_sheet(dict(_ORDER_DATA), {}, out_path=tmp_path / "余额.xlsx")
    ws = load_workbook(path).active
    row = _label_row(ws, "合计金额")
    assert round(ws.cell(row=row, column=3).value, 2) == 768.17
    assert ws.cell(row=row, column=6).value is None, "预付订金空着、不印 0"
    assert round(ws.cell(row=row, column=9).value, 2) == 768.17
    joined = "；".join(missing)
    assert "预付订金（订单上那一格空着）" in joined and "应付余额" not in joined and "缺省" not in note


def test_the_contract_fills_a_default_deposit_from_the_factory_profile_rounded_to_the_unit(monkeypatch):
    """2026-10-20 用户「合同默认收30%定金，并取整」→ 追问定「取整到千元」：两个数在本厂资料里，代码缺省 0 = 不补。"""
    from bll import exports_contract_xls as cx

    assert cx.default_deposit(93395.15) == (None, ""), "代码缺省不补，合同两格照 09-18 空着"
    _wording(monkeypatch, deposit_percent=30, deposit_round_to=1000)
    got, said = cx.default_deposit(93395.15)
    assert got == 28000.0 and "30%" in said and "千元" in said and "28000" in said and "合计 − 定金" in said
    got0, said0 = cx.default_deposit(768.17)
    assert got0 is None and "是 0" in said0 and "空着" in said0, "取成 0 的小单不印 0"
    assert cx.default_deposit(None) == (None, "")
    assert cx.money_with_default({"total_amount": 93395.15}, {}) == (28000.0, 65395.15, said)
    kept = cx.money_with_default({"total_amount": 93395.15, "deposit": 19000.0}, {})
    assert kept == (19000.0, 74395.15, ""), "原件写了定金的一个字不动"
    assert cx.money({"total_amount": 93395.15}, {}) == (None, None), "对账单那条路仍调 money，不补"
    _wording(monkeypatch, deposit_percent=30, deposit_round_to=1)
    assert cx.default_deposit(93395.15)[0] == 28019.0, "四舍五入"
    _wording(monkeypatch, deposit_percent=30, deposit_round_to=100)
    assert cx.default_deposit(93395.15)[0] == 28000.0
    _wording(monkeypatch, deposit_percent=0, deposit_round_to=1000)
    assert cx.default_deposit(93395.15) == (None, "")


def test_the_contract_sheet_prints_the_default_deposit_and_says_so(monkeypatch, tmp_path):
    from openpyxl import load_workbook

    from bll import exports_contract_xls as cx

    _wording(monkeypatch, deposit_percent=30, deposit_round_to=100)         # 768.17 × 30% = 230.45 → 200
    path, missing, note = cx.render_contract_flat_sheet(dict(_ORDER_DATA), {}, out_path=tmp_path / "合同.xlsx")
    # 应结算货款 2026-10-23 起是公式（=合计−定金，照员工的合同），算好的值存在文件里：按值读（data_only）
    ws = load_workbook(path, data_only=True)[load_workbook(path).sheetnames[0]]
    row = _label_row(ws, "预付定金")
    cells = [c.value for c in ws[row] if isinstance(c.value, (int, float)) and not isinstance(c.value, bool)]
    assert 200 in cells and any(round(float(x), 2) == 568.17 for x in cells)
    assert "按本厂缺省 30% 取整到百元填的 200 元" in note
    assert "预付定金（合同上那一格空着）" not in "；".join(missing)
    _wording(monkeypatch, deposit_percent=0, deposit_round_to=1)
    _path, missing, note = cx.render_contract_flat_sheet(dict(_ORDER_DATA), {}, out_path=tmp_path / "空着.xlsx")
    assert "预付定金（合同上那一格空着）" in "；".join(missing) and "缺省" not in note


def test_the_deposit_keys_come_from_the_factory_profile_and_are_validated(monkeypatch, jx_company):
    from bll import company
    from bll.auth.company_provision import validate_company_yaml
    from bll.formats import ai_form

    assert "deposit_percent" in company.WORDING_KEYS and "deposit_round_to" in company.WORDING_KEYS
    prof = {**jx_company, "contract_wording": {**jx_company["contract_wording"],
                                              "deposit_percent": 30, "deposit_round_to": 1000}}
    monkeypatch.setattr(company, "load_company_config", lambda: prof)
    assert ai_form._wording()["deposit_percent"] == 30 and ai_form._wording()["deposit_round_to"] == 1000   # noqa: SLF001
    assert ai_form._WORDING_DEFAULTS["deposit_percent"] == 0 and ai_form._WORDING_DEFAULTS["deposit_round_to"] == 1  # noqa: SLF001
    ok = 'name: "x"\ncontract_wording:\n  deposit_percent: 30\n  deposit_round_to: 1000\n'
    assert validate_company_yaml(ok)[0] is not None
    for bad in ('name: "x"\ncontract_wording:\n  deposit_percent: "30"\n',
                'name: "x"\ncontract_wording:\n  deposit_percent: 130\n',
                'name: "x"\ncontract_wording:\n  deposit_round_to: 0\n',
                'name: "x"\ncontract_wording:\n  deposit_round_to: true\n'):
        got, why = validate_company_yaml(bad)
        assert got is None and "deposit_" in why
