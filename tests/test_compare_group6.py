# -*- coding: utf-8 -*-
"""比对组组6（2026-10-19 晚）：广东新华强（皇派）的委外订货单**扫描件**一页 → 员工开的《加工承揽合同》（不附明细）。

真跑（qwen3.8-max，沙箱）照出来、这里锁住的：
- 委外单印的面积是 Excel 显示的两位（15.86），员工照没取整的算（15.858161 × 740 = 11735.04）：金额要由程序算时，
  面积也改写成 4 位的实际面积，合计 32368.53 才对得上（照印出来的 15.86 乘是 11736.40，合计差了 4.47）；
  原件自己写了金额的那一行两格都不动（`price_fill`）。
- 扫描件整份直发时原文是空的，写法整理那一步原先一句都不核、配置那一步也看不到委外说明里的「3.04透明PVB」：
  现在摘句与逐句核都按**第一遍抄回的内容**（加工要求原句、说明段、附加计费、配置、抬头）——同抄图那条路的口径。
- 包装与提货那一行模型三遍写了三个样（「木箱，直发。」「珍珠棉+木箱，送货。」「珍珠棉全密封箱，我司验货合格后装箱。」）：
  由程序定型——包装只认原件提到的那几样、提货只认核得上的几种说法；模型漏了这一行就按原件补。
- 聊天里的地址行（「山东省烟台市某区某某路8号」）一个关键词都没有、原先没摘给模型：像地址、像送货说法的行也摘。
- 委外单号被填进了合同号（扫描件没有原文，原先那道「原文里『委外单号』后面写的」够不着）：当时问模型一格「客户自己的单号」，
  合同号等于它就清掉。2026-10-23 起合同号整个不问模型（那一格程序填订单号），那一格与 `_drop_outsourcing_no` 一起删了。
- 规则 8 里「原件写了结构胶就加 (结)」「说明写了透明 PVB 就加 (透明)」两条模型常漏，改由程序按原件补。
- 附加计费整笔收的那一项（运费 7500 元、1 项）只写名字与金额，不写「共计1项」「7500元/项」。
模型全是假的。
"""

from __future__ import annotations

import pytest

from bll.formats import price_fill, wording_pass


# ---------------------------------------------------------------- 面积印的是取整后的数

def test_a_printed_rounded_area_is_replaced_when_the_amount_is_computed() -> None:
    items = [
        {"height_mm": 2329, "width_mm": 6809, "qty": 1, "area_m2": 15.86, "unit_price": 740, "amount": None},
        {"height_mm": 2289, "width_mm": 6809, "qty": 1, "area_m2": 15.59, "unit_price": 740, "amount": None},
        {"height_mm": 1000, "width_mm": 1000, "qty": 1, "area_m2": 1.2, "unit_price": 100, "amount": None},
        {"height_mm": 6451, "width_mm": 1782, "qty": 2, "area_m2": 22.99, "unit_price": 700, "amount": 16093.0},
    ]
    got = price_fill.fill_items(items, [])
    assert [it["area_m2"] for it in items] == [15.8582, 15.5858, 1.2, 22.99], "取整后的样子换成 4 位实际面积；1.2 不是 1.0 取整后的样子；原件写了金额的不动"
    assert [it["amount"] for it in items] == [11735.04, 11533.49, 120.0, 16093.0]
    assert got.area_fixed_rows == [0, 1] and got.amount_rows == [0, 1, 2] and got.area_rows == []
    assert got.said() == ["2 行面积原件印的是取整后的数、按宽 × 高 × 数量写成 4 位、3 行金额按面积 × 单价算的（原件没写，程序算的）"]
    total = sum(it[price_fill.EXACT_AMOUNT] for it in items[:2]) + 1600 + 7500
    assert price_fill.money(total) == 32368.53, "员工合同的合计"


def test_is_rounded_of_knows_the_places_of_the_printed_number() -> None:
    from decimal import Decimal

    exact = Decimal("15.858161")
    assert price_fill.is_rounded_of(Decimal("15.86"), exact)
    assert price_fill.is_rounded_of(Decimal("15.858"), exact)
    assert price_fill.is_rounded_of(Decimal("15.8582"), exact)
    assert not price_fill.is_rounded_of(Decimal("15.85"), exact)
    assert price_fill.is_rounded_of(Decimal("15.9"), exact), "一位也是取整后的样子"
    assert not price_fill.is_rounded_of(Decimal("15.8"), exact)
    assert not price_fill.is_rounded_of(None, exact) and not price_fill.is_rounded_of(Decimal("1"), None)


def test_the_detail_table_rewrites_a_rounded_area_too() -> None:
    roles = ["glass_no", "height", "width", "qty", "area", "unit_price", "amount"]
    rows = [["A", "2329", "6809", "1", "15.86", "740", ""], ["B", "1000", "1000", "1", "1.2", "100", ""]]
    got = price_fill.fill_table(rows, roles)
    assert rows[0][4] == "15.8582" and rows[0][6] == "11735.04"
    assert rows[1][4] == "1.2" and rows[1][6] == "120"
    assert got.area_fixed_rows == [0]


# ---------------------------------------------------------------- 委外单号不是合同号

def test_the_customers_own_number_never_reaches_the_contract_number_box() -> None:
    """2026-10-23 只用订单号：模型交回的合同号（这一单是委外单号 W2610-0109）一律不用，那一格程序填订单号。"""
    from bll.formats import ai_form

    out = ai_form.FormResult()
    ai_form._build(out, {"contract_no": "W2610-0109", "items": []}, "contract_flat", [])  # noqa: SLF001
    assert out.data["contract_no"] == out.values["contract_no"] == ""


def test_the_prompt_no_longer_asks_for_any_order_number() -> None:
    from bll.formats import ai_form

    assert "customer_order_no" not in ai_form._BODY_REST and "委外单号" not in ai_form._BODY_REST
    assert "contract_no" not in ai_form._BODY_REST and "contract_no" not in ai_form._FALLBACK_FIELDS
    assert not hasattr(ai_form, "_drop_outsourcing_no")


# ---------------------------------------------------------------- 包装与提货那一行

@pytest.mark.parametrize("source, want", [
    ("珍珠棉全密封箱，一件一个木箱，与已下单2套玻璃一起送货新华强工厂", "珍珠棉+木箱包装"),
    ("铁架、裸片", "铁架+裸片"),
    ("以上报价为含税含运费到货价格", "裸片"),
    ("不用木箱，裸片发货", "裸片"),
    ("免木箱 珍珠棉包好", "珍珠棉"),
])
def test_packaging_only_names_what_the_original_mentions(source, want) -> None:
    assert wording_pass.packaging_of(source) == want


@pytest.mark.parametrize("line, source, want", [
    ("珍珠棉全密封箱，我司验货合格后装箱。", "珍珠棉全密封箱 一件一个木箱 送货新华强工厂", "珍珠棉+木箱包装。"),
    ("木箱，直发。", "直发木箱 珍珠棉全密封箱", "珍珠棉+木箱包装。"),
    ("珍珠棉+木箱，与前面订单一起送至新华强工厂。", "珍珠棉全密封箱 一件一个木箱 与已下单2套玻璃一起送货新华强工厂", "珍珠棉+木箱包装，与前面订单一起送至新华强工厂。"),
    ("珍珠棉+木箱，送至杭州。", "珍珠棉 木箱 送货新华强工厂", "珍珠棉+木箱包装。"),
    ("裸片，自提。", "出厂价，裸片自提。", "裸片，自提。"),
    ("铁架+裸片，自提。", "铁架、裸片 含税含运费", "铁架+裸片。"),
    ("裸片，送至山东省烟台市某区某某路8号。", "聊天：山东省烟台市某区某某路8号 Location", "裸片，送至山东省烟台市某区某某路8号。"),
    ("木箱包装，工厂装柜。", "木箱 工厂装柜", "木箱包装，工厂装柜。"),
    ("裸片，送货。", "送货上门", "裸片，送货。"),
])
def test_the_packaging_line_is_shaped_by_the_program(line, source, want) -> None:
    new, _why = wording_pass.pack_line(line, source)
    assert new == want


def test_vet_lines_shapes_the_packaging_line_and_adds_it_when_missing() -> None:
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["钢化：打客户自带标。", "珍珠棉全密封箱，我司验货合格后装箱。", "木箱，送货。"],
                                     "蒙砂油印商标 珍珠棉全密封箱 一件一个木箱 送货新华强工厂", [], res)
    assert lines == ["钢化：打客户自带标。", "珍珠棉+木箱包装，送货。"], "几行包装合成一行：包装认原件、提货取第一条核得上的"
    assert any("合成「珍珠棉+木箱包装，送货。」" in d for d in res.dropped)
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["钢化：打客户自带标。"], "蒙砂油印商标", [], res)
    assert lines == ["钢化：打客户自带标。", "裸片。"] and any("按原件补了「裸片。」" in d for d in res.dropped)
    assert wording_pass._vet_lines([], "任何原文", [], wording_pass.Result()) == [], "一行都没有的不补"


def test_the_excerpt_also_takes_address_lines() -> None:
    source = "特玻 王五\n4万定金 打款发货\n山东省烟台市某区某某路8号\nLocation\n收货人电话 姜13400001234\n随便一行"
    got = wording_pass._excerpt(source, wording_pass._REQ_WORDS, wording_pass.DEFAULTS, wording_pass._ADDRESS_RE)
    assert "山东省烟台市某区某某路8号" in got and "收货人电话" in got and "随便一行" not in got
    plain = wording_pass._excerpt(source, wording_pass._REQ_WORDS, wording_pass.DEFAULTS)
    assert "山东省烟台市某区某某路8号" not in plain, "不带地址那一道时照旧只按关键词"


# ---------------------------------------------------------------- 扫描件：按第一遍抄回的核

class _Asks:
    def __init__(self, answers: list[dict]):
        self.answers, self.prompts = list(answers), []

    def __call__(self, prompt, *, cfg=None, progress=None, pdf=None, should_stop=None):
        self.prompts.append(prompt)
        return (self.answers.pop(0) if self.answers else {}), ""


def _page(title: str, body: str = "x"):
    from bll.knowledge.model import Page

    return Page(slug=f"t-{title}", id=f"t:{title}", title=title, body=body, feature="format", layout="forms",
                kind="rule", priority=2, status="confirmed", source="shipped")


_FIRST_PASS = {
    "contract_no": "W2610-0109", "customer_order_no": "W2610-0109",
    "requirements": ("12厘/3.04透明PVB丽盛/12厘双超白双钢化均质，精磨双长直边，短边砂轮修\n"
                     "第3面皇派专用蒙砂油印商标3151反标右上角40*40\n珍珠棉全密封箱，中性QR二维码箱卡\n不用做均质"),
    "items": [{"product_config": "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)", "glass_no": "26101728.005.1",
               "height_mm": "2329", "width_mm": "6809", "qty": "1", "area_m2": "15.86", "unit_price": "740"}],
    "extras": [{"name": "木箱", "qty": "2", "unit": "个", "unit_price": "800"}, {"name": "运费", "qty": "1", "unit": "项"}],
    "texts": [{"title": "附加费说明", "body": "附加费：一件一个木箱，木箱800元/个*2个，与已下单2套玻璃一起送货新华强工厂，运费7500元"}],
}


def test_a_scan_is_vetted_against_the_first_pass(monkeypatch) -> None:
    from bll.formats import ai_form

    asks = _Asks([
        {"configs": [{"原文": "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)",
                      "写成": "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质"}]},
        {"requirements": ["钢化：打客户自带标。", "珍珠棉全密封箱，与已下单一起送货。", "送至杭州。"]},
    ])
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = {k: (list(v) if isinstance(v, list) else v) for k, v in _FIRST_PASS.items()}
    obj["items"] = [dict(_FIRST_PASS["items"][0])]
    res = wording_pass.run(obj, source_text="", pdf=("a.pdf", b"%PDF-1.4"),
                           rule_pages=[_page("玻璃配置写全称"), _page("加工要求规则按此顺序")],
                           facts=None, program_rules=[], layout_key="contract_flat", cfg={})
    assert res.ran and res.blind and res.receipt()["按第一遍抄回的核"] is True
    assert obj["items"][0]["product_config"] == "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", "（透明）在第一遍抄回的委外说明里，收"
    assert "3.04透明PVB" in asks.prompts[0] and "第一遍抄回的说明里和配置有关的几行" in asks.prompts[0]
    assert "看不到原件" in asks.prompts[1] and "一起送货新华强工厂" in asks.prompts[1]
    assert "第一遍抄回的说明与备注里有关的几行" in asks.prompts[1]
    # 工序那几行一律分号收尾（2026-11-05 `req_assemble.merge_lines`，写法整理交回之后过一遍）
    assert obj["requirements"].splitlines() == ["钢化：打客户自带标；", "珍珠棉+木箱包装，送货。"],         "两行包装合成一行：包装认第一遍抄回的（珍珠棉、木箱），提货取核得上的「送货」；「送至杭州」原件没有这个地点"


def test_a_scan_keeps_a_delivery_place_the_first_pass_mentions(monkeypatch) -> None:
    from bll.formats import ai_form

    asks = _Asks([{"configs": []},
                  {"requirements": ["钢化：打客户自带标。", "珍珠棉+木箱，与前面订单一起送至新华强工厂。"]}])
    monkeypatch.setattr(ai_form, "_ask", asks)
    obj = {k: (list(v) if isinstance(v, list) else v) for k, v in _FIRST_PASS.items()}
    obj["items"] = [dict(_FIRST_PASS["items"][0])]
    wording_pass.run(obj, source_text="", rule_pages=[_page("玻璃配置写全称"), _page("加工要求规则按此顺序")],
                     facts=None, program_rules=[], layout_key="contract_flat", cfg={})
    assert obj["requirements"].splitlines() == ["钢化：打客户自带标；", "珍珠棉+木箱包装，与前面订单一起送至新华强工厂。"]


def test_first_pass_text_gathers_what_the_model_copied() -> None:
    text = wording_pass.first_pass_text(_FIRST_PASS)
    for piece in ("3.04透明PVB", "一起送货新华强工厂", "木箱 个", "26101728.005.1"):
        assert piece in text
    assert "W2610-0109" not in text, "抬头那几格只带需方名、项目名、提货方式、送货地点、说明"
    assert "3.04透明PVB" not in wording_pass.first_pass_text(_FIRST_PASS, requirements=False)
    assert "一起送货新华强工厂" in wording_pass.first_pass_text(_FIRST_PASS, requirements=False)
    assert wording_pass.first_pass_text("不是字典") == ""


# ---------------------------------------------------------------- (结) / (透明) 由程序按原件补

@pytest.mark.parametrize("config, context, want, added", [
    ("8超白+1.52PVB+8半钢化(双银XDTN0080Low-E)+12Ar+8+1.52PVB+8半钢化(超级节能膜)夹胶中空玻璃",
     "玻璃四边粗磨，间隔条连续折弯，用结构胶合片；结构胶深8mm",
     "8超白+1.52PVB+8半钢化(双银XDTN0080Low-E)+12Ar(结)+8+1.52PVB+8半钢化(超级节能膜)夹胶中空玻璃", ["(结)"]),
    ("12mm超白双银Low-E钢化+12Ar+12mm超白钢化", "用结构胶合片", "12mm超白双银Low-E钢化+12Ar(结)+12mm超白钢化", ["(结)"]),
    ("15mm超白钢化+18Ar暖边(结)+15mm超白钢化", "结构胶深8mm", "15mm超白钢化+18Ar暖边(结)+15mm超白钢化", []),
    ("12mm超白双银Low-E钢化+12Ar+12mm超白钢化", "不用结构胶", "12mm超白双银Low-E钢化+12Ar+12mm超白钢化", []),
    ("12mm超白双银Low-E钢化+12Ar+12mm超白钢化", "", "12mm超白双银Low-E钢化+12Ar+12mm超白钢化", []),
    ("12mm超白钢化均质+3.04PVB+12mm超白钢化均质", "12厘/3.04透明PVB丽盛/12厘",
     "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", ["(透明)"]),
    ("12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", "3.04透明PVB", "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", []),
    ("12mm超白钢化+3.04PVB+12mm超白钢化", "灰色PVB胶片", "12mm超白钢化+3.04PVB+12mm超白钢化", []),
])
def test_source_marks_follow_the_original(config, context, want, added) -> None:
    from bll.formats.sheet_facts import source_marks

    got, notes = source_marks(config, context)
    assert got == want and notes == added


def test_apply_config_names_adds_the_marks_even_when_the_model_changed_nothing() -> None:
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": "12mm超白双银Low-E钢化+12Ar+12mm超白钢化"}] * 2
    rows = [dict(r) for r in rows]
    n, notes = apply_config_names(rows, None, context="用结构胶合片")
    assert n == 0 and [r["product_config"] for r in rows] == ["12mm超白双银Low-E钢化+12Ar(结)+12mm超白钢化"] * 2
    assert notes == ["玻璃配置「12mm超白双银Low-E钢化+12Ar(结)+12mm超白钢化」：原件写了结构胶 / 透明胶片 / 暖边，(结) 由程序补的"]
    rows = [{"product_config": "12钢化(超白双银XDTN0080Low-E)+12Ar+12超白钢化中空玻璃"}]
    n, notes = apply_config_names(rows, [{"原文": "12钢化(超白双银XDTN0080Low-E)+12Ar+12超白钢化中空玻璃",
                                           "写成": "12mm超白双银Low-E钢化+12Ar+12mm超白钢化"}],
                                   context="XDTN0080 用结构胶合片")
    assert n == 1 and rows[0]["product_config"] == "12mm超白双银Low-E钢化+12Ar(结)+12mm超白钢化"


# ---------------------------------------------------------------- 附加计费行

def test_a_lump_sum_extra_is_written_as_name_and_amount_only() -> None:
    from bll.exports_piece_sheet import _extra_rows

    rows = _extra_rows({"contract_extras": [
        {"name": "木箱", "qty": 2, "unit": "个", "unit_price": 800, "amount": 1600},
        {"name": "运费", "qty": 1, "unit": "项", "unit_price": 7500, "amount": 7500},
        {"name": "粘附框", "qty": 156.55, "unit": "米", "unit_price": 12, "amount": 1878.6},
    ]})
    assert [(r["glass_no"], r["price_text"]) for r in rows] == [
        ("木箱共计2个", "800元/个"), ("运费", ""), ("粘附框共计156.55米", "12元/米")]


# ---------------------------------------------------------------- 第二次重跑照出来的（2026-10-20 凌晨）

def test_first_pass_text_leaves_out_the_customers_address() -> None:
    obj = dict(_FIRST_PASS, customer_address="河北省沧州市青县开发区", customer_tel="0757-81039807",
               delivery_place="送货新华强工厂", note="委外订货单")
    text = wording_pass.first_pass_text(obj)
    assert "河北省沧州市青县开发区" not in text and "0757" not in text
    assert "送货新华强工厂" in text and "委外订货单" in text


def test_the_own_address_is_neither_the_customers_nor_a_delivery_place(jx_company) -> None:
    from bll.formats import form_check

    assert form_check.same_place("河北省沧州市青县开发区", "河北省沧州市青县经济开发区北区")
    assert form_check.same_place("河北省沧州市青县经济开发区北区", "河北省 沧州市 青县经济开发区北区")
    assert not form_check.same_place("广东省佛山市三水区", "河北省沧州市青县经济开发区北区")
    assert not form_check.same_place("", "河北省沧州市青县经济开发区北区")
    obj = {"customer": "广东新华强玻璃科技有限公司", "customer_address": "河北省沧州市青县开发区", "items": []}
    rep = form_check.verify(obj, "", layout_key="contract_flat")
    assert obj["customer_address"] is None and obj["customer"] == "广东新华强玻璃科技有限公司"
    assert any("需方地址「河北省沧州市青县开发区」是本厂的地址" in f for f in rep.flags)
    new, why = wording_pass.pack_line(["木箱，送至河北省沧州市青县开发区。"],
                                      "直发木箱 珍珠棉全密封箱 河北省沧州市青县开发区 送货新华强工厂")
    assert new == "珍珠棉+木箱包装。" and "本厂" not in new and why


def test_the_delivery_place_the_first_pass_copied_fills_the_line_when_the_model_did_not(jx_company) -> None:
    src = "直发木箱 珍珠棉全密封箱 交货地点 送三水 与已下单2套玻璃一起送货新华强工厂"
    new, _ = wording_pass.pack_line(["珍珠棉全密封箱，我司验货合格后装箱。"], src, place="送三水")
    assert new == "珍珠棉+木箱包装，送至三水。"
    new, _ = wording_pass.pack_line(["木箱。"], src, place="送货新华强工厂")
    # 原件说「与已下单2套玻璃一起送货新华强工厂」、送的正是这一家：程序写「与前面订单一起送至〈地点〉」（2026-12-08 规则 38 删成一句时写死）
    assert new == "珍珠棉+木箱包装，与前面订单一起送至新华强工厂。"
    new, _ = wording_pass.pack_line(["木箱，送至新华强工厂。"], src, place="送三水")
    assert new == "珍珠棉+木箱包装，送至三水。", "送到哪儿以第一遍交回的为准（它看的是整份原件、按「聊天里最后说的为准」挑的）"
    new, _ = wording_pass.pack_line(["珍珠棉+木箱，与前面订单一起送至新华强工厂。"], src, place="送三水")
    assert new == "珍珠棉+木箱包装，与前面订单一起送至三水。", "「与前面订单一起」留着、地点换成第一遍交回的"
    chat = "开票信息 烟台国晶玻璃有限公司 山东省烟台市某区某园路2号 聊天：山东省烟台市某区某某路8号 含税含运费"
    new, _ = wording_pass.pack_line(["裸片，送至山东省烟台市某区某园路2号。"], chat, place="山东省烟台市某区某某路8号")
    assert new == "裸片，送至山东省烟台市某区某某路8号。", "组5 第三次真跑：开票资料上的注册地址不是送货地点"
    new, _ = wording_pass.pack_line(["裸片，自提。"], "出厂价，裸片自提。送三水", place="送三水")
    assert new == "裸片，自提。", "模型写的自提核得上就照旧"
    new, _ = wording_pass.pack_line(["木箱。"], src, place="河北省沧州市青县开发区")
    assert new == "珍珠棉+木箱包装。", "本厂地址不算"
    new, _ = wording_pass.pack_line(["木箱。"], src, place="杭州")
    assert new == "珍珠棉+木箱包装。", "原件里没有的地点不算"


def test_numbers_inside_a_decimal_are_not_counted_as_missing() -> None:
    res = wording_pass.Result()
    source = "8超白+1.52PVB+8半钢化(双银XDTN0080Low-E)+12Ar 膜在室外数第4面"
    lines = wording_pass._vet_lines(["膜系XDTN0080，1.52PVB夹胶中空膜面在室外看第4面；", "裸片。"], source, [], res)
    assert lines[0] == "膜系XDTN0080，1.52PVB夹胶中空膜面在室外看第4面；", res.dropped
    lines = wording_pass._vet_lines(["胶深 18mm；", "裸片。"], source, [], res)
    assert lines[0] == "裸片。" or "18" in " ".join(res.dropped), "18 原件里没有，照旧拿掉"


def test_address_lines_are_excerpted_before_the_cap_is_hit() -> None:
    noisy = "\n".join(f"MQ4-{i:02d} 1.396 1.66 1 黑色铝条 2.317 钢化" for i in range(80))
    source = noisy + "\n4万定金\n山东省烟台市某区某某路8号\nLocation"
    got = wording_pass._excerpt(source, wording_pass._REQ_WORDS, {"source_lines": 60, "source_chars": 4000},
                                wording_pass._ADDRESS_RE)
    assert "山东省烟台市某区某某路8号" in got
    assert got.splitlines()[0] == "山东省烟台市某区某某路8号", "地址那几行排在前面"
    assert len(got.splitlines()) <= 60


def test_a_film_brand_is_not_a_raw_glass_brand() -> None:
    source = "12厘/3.04透明PVB丽盛/12厘双超白双钢化均质，精磨双长直边，皇派专用蒙砂油印商标"
    assert "丽盛" in wording_pass._film_brands(source) and "信义" not in wording_pass._film_brands(source)
    text, why = wording_pass._vet_line("丽盛原片；钢化：打客户自带标。", source, set())
    assert text == "钢化：打客户自带标。" and "丽盛" in why
    assert wording_pass._raw_glass_brand("丽盛原片；精磨双长直边。", source) == ""
    assert wording_pass._raw_glass_brand("信义原片；精磨四边。", "原片用信义原片，精磨四边") == "信义"
    assert wording_pass._raw_glass_brand("信义原片；精磨四边。", "没提品牌") == ""


def test_the_grinding_line_keeps_a_real_raw_glass_brand(monkeypatch) -> None:
    res = wording_pass.Result()
    rules = [("rule:27", "when_missing", {"name": "磨边", "mode": "fill", "value": "精磨四边", "bare": True})]
    lines = wording_pass._vet_lines(["信义原片；精磨双长直边，短边砂轮修。", "裸片。"], "原片用信义原片，精磨双长直边", rules, res)
    assert lines[0] == "信义原片；精磨四边。"
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["丽盛原片；精磨双长直边。", "裸片。"], "3.04透明PVB丽盛 精磨双长直边", rules, res)
    assert lines[0] == "精磨四边。", "胶片的牌子不当原片"


def test_the_prompt_asks_for_the_delivery_place() -> None:
    from bll.formats import ai_form

    assert "delivery_place" in ai_form._BODY_REST
