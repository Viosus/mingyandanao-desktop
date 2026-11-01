"""大合同（《工程玻璃定作加工合同》Word 版）在整理页「转 Word」下面能转（2026-11-01）。

照 `docs/比对组/大合同1/` 里员工按这份格式出的那份 PDF 定的填法，逐条钉住：模板里一个样例值都不剩、8 列产品表、
合计 / 增值税（含税价拆）/ 大写格子、包装与提货方式只留勾上的那一项、说明第 1 条一口价、接货人、订单签字人、
诉讼法院 word_court、程序规则「合同上的格子没写时」预填、版式只在「转 Word」下面摆。
"""

from __future__ import annotations

import copy
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "大合同.docx"
SOURCE = ROOT / "docs" / "1锦绣前程合同玻璃.docx"

#: 原版草稿里上一单的样例值（客户、地址、单号、金额、尺寸、勾）与那家厂自己的字——模板里一个都不许剩
_SAMPLE_VALUES = ("鹏升", "丰台", "20261030051", "227757", "29608", "198148", "1600*9000", "19mm", "超白钢化",
                  "锦绣", "青县", "沧州", "中国银行", "100640161460", "√", "尺寸为9000", "2025年11月24日", "发货前付清全款")

#: 员工那份 PDF 的 11 行（高 宽 块数 单价）
_ROWS = [(1600, 9000, 13, 230), (1605, 5720, 8, 175), (1511, 3570, 4, 175), (1635, 9000, 7, 230),
         (1545, 9000, 1, 230), (1600, 9000, 11, 230), (1378, 5965, 3, 175), (1635, 9000, 11, 230),
         (1450, 9000, 1, 230), (1625, 9000, 9, 230), (1600, 9000, 10, 230)]


@pytest.fixture
def jx_big(monkeypatch, jx_company):
    """锦绣前程那份本厂资料，加上大合同专用的诉讼法院（服务器那份 2026-11-01 加的那一格）。"""
    from bll import company

    prof = copy.deepcopy(jx_company)
    prof["word_court"] = "沧州市青县人民法院"
    # 服务器上锦绣前程那份本厂资料 2026-10-16 加的那一句（《账号系统上线_管理员落地》7.9）：大合同的备注里不写，第六条就是它
    prof["contract_wording"]["before_price"] = ["成品质量符合国标。"]
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))
    return prof


def _data_values(**over):
    from bll.formats import price_fill

    items = [{"product_config": "19mm超白钢化", "glass_no": "", "height_mm": h, "width_mm": w, "qty": q,
              "area_m2": None, "unit_price": p, "amount": None} for h, w, q, p in _ROWS]
    price_fill.fill_items(items, [], min_area=0.5)
    total = round(sum(it[price_fill.EXACT_AMOUNT] for it in items), 2)
    req = ("原片采用金晶优质超白浮法玻璃\n精磨四边\n尺寸为9000mm的可小7mm\n成品质量符合国标。\n"
           "此单价含税含运费。\n铁架裸片，送至北京环达汽车装配有限公司。\n发货前付清余款")
    data = {"customer": "鹏升建设集团有限公司", "contract_no": "JX261030001", "project_name": "哈弗旧忠路4S店",
            "order_date": "2026 年 10月 30日", "items": items, "contract_extras": [], "total_amount": total,
            "deposit": 90000.0, "requirements": req}
    values = {"customer": "鹏升建设集团有限公司", "site_address": "北京市大兴区旧宫地区旧忠路15号",
              "project_name": "哈弗旧忠路4S店", "delivery_mode": "乙方送货",
              "delivery_address": "北京环达汽车装配有限公司北京市大兴区旧宫地区旧忠路15号",
              "receiver": "李总 13910301219", "lead_days": "15天", "deposit_days": "3", "payment_terms": "发货前付清全款",
              "acceptor": "李总：13910301219", "customer_address": "北京市丰台区西四环南路46号",
              "requirements": req, "price_terms": "一口价"}
    values.update(over)
    return data, values


def _render(tmp_path, data, values, name="out.docx"):
    from bll import exports_big_contract as big

    return big.render_big_contract(data, values, out_path=tmp_path / name)


def _texts(path) -> list[str]:
    import docx

    from bll.formats.excel_layouts import _docx_texts

    return list(_docx_texts(docx.Document(str(path))))


def _all_text(path) -> str:
    return "\n".join(_texts(path))


def _table(path):
    import docx

    from bll.exports_contract import _unique_cells

    doc = docx.Document(str(path))
    return [[c.text for c in _unique_cells(r)] for r in doc.tables[0].rows]


# ---------------------------------------------------------------- 模板

def test_template_is_shipped_with_every_placeholder_and_no_sample_value() -> None:
    from tools.make_big_contract_template import EXPECTED_KEYS

    assert TEMPLATE.is_file(), "templates/大合同.docx 要进 git（tools/make_big_contract_template.py 生成）"
    with zipfile.ZipFile(TEMPLATE) as z:
        names = z.namelist()
        xml = "".join(z.read(n).decode("utf-8", "ignore") for n in names if n.endswith((".xml", ".rels")))
    text = _all_text(TEMPLATE)
    for key in EXPECTED_KEYS:
        assert "{{" + key + "}}" in text, key
    for bad in _SAMPLE_VALUES:
        assert bad not in text, f"模板里还留着样例值或本厂的字：{bad}"
    assert not any("activeX" in n for n in names), "WPS 的 ActiveX 复选框换成了文字的勾，不许带进模板"
    for bad in ("docVar", "KSOTemplateDocerSaveRecord", "Administrator", "微软"):
        assert bad not in xml, f"WPS 带进来的个人标识没清干净：{bad}"


def test_template_product_table_has_the_eight_columns_of_the_employee_pdf() -> None:
    rows = _table(TEMPLATE)
    head = ["".join(c.split()) for c in rows[0]]
    assert head[:8] == ["序号", "产品结构配置", "产品尺寸范围(mm)", "数量（块）", "数量(M2)", "产品单价(元/M2)",
                        "总价(元）", "备注"]
    items = [r for r in rows[1:] if r and r[0].strip().isdigit()]
    assert len(items) == 1 and items[0][1:] == [""] * 7, "模板里只留一行空的明细行（渲染时按行数复制）"


@pytest.mark.skipif(not SOURCE.is_file(), reason="原版大合同不进 git（docs/ 下的厂里文件）")
def test_generator_reproduces_the_shipped_template(tmp_path) -> None:
    from tools.make_big_contract_template import EXPECTED_KEYS, make_template

    out = tmp_path / "大合同.docx"
    placed, _removed = make_template(SOURCE, out)
    assert set(EXPECTED_KEYS) <= set(placed)
    with zipfile.ZipFile(out) as a, zipfile.ZipFile(TEMPLATE) as b:
        assert a.read("word/document.xml") == b.read("word/document.xml"), "模板改过但没重新生成（或反过来）"


# ---------------------------------------------------------------- 版式

def test_layout_reads_the_word_template_and_only_shows_under_word() -> None:
    from bll.formats import excel_layouts, planner
    from bll.formats.any_export import DOC_LAYOUTS, doc_format

    lay = excel_layouts.load_layout("big_contract")
    assert lay.ok and lay.fmt == "docx" and "big_contract" in DOC_LAYOUTS
    assert lay.columns[:4] == ["序号", "产品结构配置", "产品尺寸范围(mm)", "数量（块）"]
    assert doc_format("big_contract") == "docx" and doc_format("contract") == "xlsx"
    from bll.formats.sniff import Sniff

    box = planner.Box(primary=str(TEMPLATE), name=TEMPLATE.name, sniff=Sniff(path=str(TEMPLATE), kind="docx"),
                      kinds=("docx",))
    word = [k for k, _zh, ok in planner.options_for(box, "docx") if ok]
    excel = [k for k, _zh, ok in planner.options_for(box, "xlsx") if ok]
    assert "big_contract" in word and "contract" not in word
    assert "big_contract" not in excel and "contract" in excel
    assert planner.is_doc_plan("docx", "big_contract") and not planner.is_doc_plan("xlsx", "big_contract")
    assert planner.is_doc_plan("xlsx", "contract") and not planner.is_doc_plan("docx", "contract")
    assert planner.route(box, "docx", "big_contract").kind == "content"
    assert planner.doc_label("big_contract") == "Word（工程玻璃定作加工合同（大合同））"
    assert planner.doc_label("order") == "Excel（订单）"


def test_blanks_have_short_names_and_the_picture_has_no_sample_values() -> None:
    from bll.formats import excel_layouts

    lay = excel_layouts.load_layout("big_contract")
    blanks = {b.key: b for b in excel_layouts.template_blanks(lay)}
    assert set(blanks) == {"customer", "site_address", "project_name", "delivery_address", "receiver", "lead_days",
                           "deposit_days", "payment_terms", "order_signer", "acceptor", "customer_rep",
                           "customer_address", "customer_bank", "customer_bank_account", "customer_tel"}
    assert blanks["lead_days"].label == "生产工期（天）" and blanks["receiver"].label == "接货人与电话"
    # 一段话里两个空：问哪一格只摆哪一格的「＿＿」
    assert blanks["receiver"].context.count("＿＿") == 1 and "接货人" not in blanks["delivery_address"].ask
    picture = excel_layouts.template_picture(lay)
    assert "【产品表】序号 | 产品结构配置" in picture and "合同编号：（订单号，程序填）" in picture
    assert "（本厂）" in picture and "{{" not in picture
    for bad in _SAMPLE_VALUES:
        assert bad not in picture
    assert excel_layouts.template_has(lay, "pickup_ship")


def test_fields_block_does_not_ask_project_name_twice() -> None:
    from bll.formats import ai_form, excel_layouts

    fields, keys = ai_form._fields_block(excel_layouts.load_layout("big_contract"))
    assert fields.count('"project_name"') == 1 and "project_name" in keys
    assert '"delivery_mode"' in fields, "提货方式照旧问（模板上是两处勾，不是空）"


@pytest.mark.rule_review
@pytest.mark.twice_pass
@pytest.mark.wording_pass
def test_big_contract_follows_the_contract_rules_and_gates() -> None:
    from bll.formats import ai_form, rule_review, twice, wording_pass
    from bll.knowledge.model import LAYOUT_ALIAS, layout_listed
    from bll.rules import program

    assert LAYOUT_ALIAS["big_contract"] == "contract"
    old = {"review": {"layouts": ["contract", "contract_flat", "order"]},
           "twice": {"enabled": True, "layouts": ["contract", "contract_flat"]},
           "wording": {"enabled": True, "layouts": ["contract", "contract_flat", "order"]}}
    # 升级上来的机器上那几段是装机那天抄的、没有 big_contract 这个名字：归合同那一类照样开
    assert rule_review.enabled_for("big_contract", old)
    assert twice.enabled_for("big_contract", old)
    assert wording_pass.enabled_for("big_contract", old)
    assert not layout_listed("big_contract", ["order"])
    assert ai_form._has_requirements_block("big_contract") and ai_form._contract_min_area("contract_flat") >= 0
    assert "big_contract" in program.LAYOUTS_WITH_REQUIREMENTS


# ---------------------------------------------------------------- 渲染

def test_render_matches_the_employee_contract(tmp_path, jx_big) -> None:
    data, values = _data_values()
    out, missing, note = _render(tmp_path, data, values)
    text = _all_text(out)
    assert "{{" not in text
    rows = _table(out)
    items = [r for r in rows if r and r[0].strip().isdigit()]
    assert len(items) == 11
    assert items[0][:7] == ["1", "19mm超白钢化", "1600*9000", "13", "187.20", "230", "43056.00"]
    assert items[1][:7] == ["2", "19mm超白钢化", "1605*5720", "8", "73.44", "175", "12852.84"]
    assert items[4][4] == "13.91" and items[7][4] == "161.87"
    assert items[0][7].split("\n") == ["原片采用金晶优质超白浮法玻璃", "精磨四边", "尺寸为9000mm的可小7mm"], \
        "备注只写加工要求：固定话术、包装提货、项目名称在合同别处"
    total_row = next(r[0] for r in rows if r[0].startswith("合计"))
    assert "230945.71" in total_row and "26568.98" in total_row and "204376.73" in total_row
    upper_row = next(r[0] for r in rows if r[0].startswith("大写"))
    assert "贰 拾 叁 万 零 仟 玖 佰 肆 拾 伍 元 柒 角 壹 分" in upper_row
    pack_row = next(r[0] for r in rows if r[0].startswith("包装方式"))
    assert pack_row == "包装方式：√铁架裸片包装"
    assert "1、本合同产品单价为含税含运费一口价。" in text
    assert "(选择以下其中一种" not in text and "甲方自提，乙方负责装货" not in text
    assert ("√方式2乙方负责送货至甲方指定北京环达汽车装配有限公司北京市大兴区旧宫地区旧忠路15号工地，"
            "接货人/联系电话：李总 13910301219。运输费用及破损乙方承担") in text
    assert "生产工期约为  15 天" in text
    assert "签定后  3 天内支付 9万元作为定金" in text
    assert "付款方式：  发货前付清全款   ，" in text
    assert "提出签字的书面订单" in text, "订单签字人没写：「由（ ）或（ ）」那半句删掉（员工那份就是这样）"
    assert "由甲方指定人员李总：13910301219在产品被运到" in text
    assert "可以向沧州市青县人民法院提起诉讼" in text
    assert "合同编号：JX261030001" in text
    assert "20 26年10月30日".replace(" ", "") in text.replace(" ", "")
    assert "日期：2026年10月30日" in text and "地址：北京市丰台区西四环南路46号" in text
    assert "开户银行：中国银行青县支行" in text and "100640161460" in text
    assert "定作方：鹏升建设集团有限公司" in text and "位于[北京市大兴区旧宫地区旧忠路15号]的哈弗旧忠路4S店项目" in text
    assert "提货方式" not in "".join(missing) and "单价说明" not in "".join(missing)
    assert "产品表 11 行" in note


def test_unknown_delivery_mode_keeps_both_ways_unticked(tmp_path, jx_big) -> None:
    data, values = _data_values(delivery_mode="", price_terms="", receiver="")
    out, missing, _note = _render(tmp_path, data, values)
    text = _all_text(out)
    assert "(选择以下其中一种" in text and "方式1：甲方自提" in text and "方式2乙方负责送货" in text
    assert "√方式" not in text
    assert "接货人/联系电话" not in text
    assert any("提货方式" in m for m in missing)
    # 说明第 1 条没定：照模板原句，并说一句
    assert "1、本合同产品单价为开口价" in text and any("单价说明" in m for m in missing)


def test_self_pickup_keeps_only_way_one_and_box_packing(tmp_path, jx_big) -> None:
    req = "精磨四边。\n双面贴膜+木箱包装，自提。"
    data, values = _data_values(delivery_mode="甲方自提", requirements=req, order_signer="张三、李四",
                                acceptor="", price_terms="开口价")
    data["requirements"] = req
    out, _missing, _note = _render(tmp_path, data, values)
    text = _all_text(out)
    assert "√方式1：甲方自提，乙方负责装货；" in text and "方式2乙方负责送货" not in text
    rows = _table(out)
    assert next(r[0] for r in rows if r[0].startswith("包装方式")) == "包装方式：√木箱包装（双面贴膜）"
    assert "提出由张三或李四签字的书面订单" in text
    assert "由甲方指定人员（" in text, "验收人员没写：留模板那两个括号"
    assert "1、本合同产品单价为开口价" in text


def test_court_falls_back_to_the_factory_court(tmp_path, jx_company) -> None:
    data, values = _data_values()
    out, _missing, _note = _render(tmp_path, data, values)
    assert "可以向河北省青县人民法院提起诉讼" in _all_text(out)


def test_missing_money_is_left_blank_not_zero(tmp_path, jx_big) -> None:
    data, values = _data_values()
    data["total_amount"] = None
    data["deposit"] = None
    for it in data["items"]:
        it["amount"] = None
    out, missing, _note = _render(tmp_path, data, values)
    rows = _table(out)
    total_row = next(r[0] for r in rows if r[0].startswith("合计"))
    assert "0.00" not in total_row and "RMB" in total_row
    upper_row = next(r[0] for r in rows if r[0].startswith("大写"))
    assert not any(ch in upper_row for ch in "零壹贰叁肆伍陆柒捌玖")
    assert any("合计" in m for m in missing)


def test_empty_items_raise_unless_allowed(tmp_path, jx_big) -> None:
    from bll import exports_big_contract as big

    data, values = _data_values()
    data["items"] = []
    with pytest.raises(ValueError):
        big.render_big_contract(data, values, out_path=tmp_path / "a.docx")
    out, missing, note = big.render_big_contract(data, values, out_path=tmp_path / "b.docx", allow_empty=True)
    assert out.is_file() and "产品表是空的" in note


# ---------------------------------------------------------------- 钱与说明第 1 条

def test_vat_is_split_out_of_the_tax_inclusive_total() -> None:
    from bll import exports_big_contract as big

    assert big.split_vat(230945.71, 13) == ("26568.98", "204376.73")
    assert big.split_vat(None, 13) == ("", "") and big.split_vat(100, 0) == ("", "")
    assert big.vat_percent({}) == 13 and big.vat_percent({"big_contract": {"vat_percent": 9}}) == 9
    for bad in ("x", True, -1, 150):
        assert big.vat_percent({"big_contract": {"vat_percent": bad}}) == 13


def test_upper_slots() -> None:
    from bll import exports_big_contract as big

    assert big.upper_slots(230945.71) == "　 仟 　 佰 贰 拾 叁 万 零 仟 玖 佰 肆 拾 伍 元 柒 角 壹 分"
    assert big.upper_slots(0.5).endswith("零 元 伍 角 零 分")
    assert big.upper_slots(None) == " ".join(f"　 {u}" for u in "仟佰拾万仟佰拾元角分")
    assert big.upper_slots(123456789.5).startswith("壹亿")


def test_price_terms_come_from_the_source_or_are_asked() -> None:
    from bll import exports_big_contract as big

    assert big.price_fixed("单价含税含运费一口价")["price_terms"] == "一口价"
    assert big.price_fixed("开口价，随原片价格调整")["price_terms"] == "开口价"
    assert "price_terms" not in big.price_fixed("9米:230/平米")
    assert "price_terms" not in big.price_fixed("一口价……开口价")          # 两样都说了交给人定
    assert big.price_fixed("不含税出厂价") == {"price_tax": "不含税", "price_freight": "不含运费"}
    choices = big.price_choices("19超白钢化单片", "")
    assert len(choices) == 3 and choices[-1].startswith("本合同产品单价为开口价, 合同产品在玻璃原片价格±5%以内")
    assert choices[0].endswith("含运费一口价。") and not choices[1].endswith("含运费一口价。")
    assert len(big.price_choices("19超白钢化单片", "乙方送货")) == 2


def test_one_price_sentence_uses_the_factory_price_note(jx_company) -> None:
    from bll import exports_big_contract as big

    assert big.one_price_sentence("", "", True) == "本合同产品单价为含税含运费一口价。"
    assert big.one_price_sentence("", "", False) == "本合同产品单价为含税一口价。"
    assert big.one_price_sentence("不含税", "不含运费", True) == "本合同产品单价为不含税一口价。"


# ---------------------------------------------------------------- 程序规则「合同上的格子没写时」

def test_field_default_program_rule() -> None:
    from bll.rules import program

    ok = {"field": "deposit_days", "value": "3"}
    assert program.validate("field_default", ok) == []
    assert program.validate("field_default", {"field": "deposit_days", "value": "三天"})
    assert program.validate("field_default", {"field": "total_amount", "value": "1"})
    assert program.validate("field_default", {"field": "payment_terms", "value": "x" * 31})
    title, body = program.render("field_default", {"field": "payment_terms", "value": "发货前付清全款"})
    assert title == "原件没写付款方式，预填「发货前付清全款」" and "缺漏确认窗" in body
    assert "付款方式" in program.summary("field_default", {"field": "payment_terms", "value": "发货前付清全款"})
    rules = [("rule:1", "field_default", ok), ("rule:2", "field_default", {"field": "lead_days", "value": "x"}),
             ("rule:3", "when_missing", {"name": "磨边"})]
    assert program.field_defaults(rules) == {"deposit_days": "3"}
    # 加工要求那一步不碰它
    got = program.apply(rules[:1], "精磨四边。", "", [], "big_contract")
    assert got.requirements == "精磨四边。" and not got.asks


def test_plan_prefills_factory_defaults_and_adds_the_two_questions() -> None:
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult
    from bll.formats.content import Content
    from bll.formats.excel_layouts import load_layout

    form = FormResult(ok=True, values={"customer": "甲公司", "receiver": "李总 139"}, data={"items": []})
    form.field_defaults = {"deposit_days": "3", "payment_terms": "发货前付清全款"}
    plan = any_export.DocPlan(layout_key="big_contract", title="x", form=form)
    plan.asks = any_export._plan_asks(form, load_layout("big_contract"))
    asked = {k: v for k, _label, v in plan.asks}
    assert asked["deposit_days"] == "3" and asked["payment_terms"] == "发货前付清全款" and asked["lead_days"] == ""
    any_export._plan_big_contract(plan, form, Content(ok=True, text="9米:230/平米"))
    keys = [k for k, _l, _v in plan.asks]
    assert "delivery_mode" in keys and "price_terms" in keys
    assert plan.choices["delivery_mode"] == ["乙方送货", "甲方自提"]
    assert plan.choices["acceptor"] == ["李总 139"]
    plan.defaults = {"deposit_days": "3"}
    plan.remembered = {"customer_tel": "1"}
    assert any_export._auto_filled(plan) == {"deposit_days": "3", "customer_tel": "1"}


def test_render_plan_merges_the_program_decided_price_terms(tmp_path, jx_big) -> None:
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    data, values = _data_values(price_terms="")
    plan = any_export.DocPlan(layout_key="big_contract", title="工程玻璃定作加工合同（大合同）",
                              form=FormResult(ok=True, values=values, data=data), ok=True)
    plan.fixed = {"price_terms": "一口价"}
    path, said = any_export.render_plan(plan, out_path=tmp_path / "p.docx")
    assert path and "本合同产品单价为含税含运费一口价。" in _all_text(path), said
    # 人在确认窗里挑了开口价那一句：照人挑的
    path2, _said = any_export.render_plan(plan, out_path=tmp_path / "q.docx", filled={"price_terms": "开口价"})
    assert "1、本合同产品单价为开口价" in _all_text(path2)


# ---------------------------------------------------------------- 本厂资料

def test_word_court_falls_back_and_is_validated(monkeypatch) -> None:
    from bll import company
    from bll.auth.company_provision import validate_company_yaml

    filled = company.Filled()
    got = company.template_values({"name": "甲厂", "court": "某某法院"}, filled, keys=["company_word_court"])
    assert got["company_word_court"] == "某某法院" and not filled.court_default
    filled = company.Filled()
    got = company.template_values({"name": "甲厂"}, filled, keys=["company_word_court"])
    assert got["company_word_court"] == company.COURT_DEFAULT and filled.court_default
    assert validate_company_yaml('name: "甲厂"\nword_court: "某市某县人民法院"\n')[0] is not None
    assert validate_company_yaml('name: "甲厂"\nword_court: true\n')[0] is None
