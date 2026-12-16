# -*- coding: utf-8 -*-
"""核对把附加计费、包装、运输算进钱里（2026-11-24）。

用户：「核对功能里面对于价格的理解有很大问题，只算了玻璃本身的价格，没有把包装、运输、额外加工费算进去」。
查实两处：合同合计自洽只加了**读得出来的**附加计费，而解析器只认「名目带共计 + 单价写元/」一种（PDF 合同一行都不读），
比对组组2 两份新华强合同报假的「合同金额不自洽」，差的正好是木箱 900、运费 1000；框与框之间从来不比钱。

锁的几件：附加计费一处认（`bll/parsers/extra_rows`），**缺省读法一行不多**（ERP 直连录入、整理页取合同的钱不回退）；
导入、重解析、核对框读文件才收新认的；合计自洽的几种分支；两框金额对账（`bll/check/box_money`）；看不到价的人不核钱。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from bll.check import box_money  # noqa: E402
from bll.check.engine import CheckContext  # noqa: E402
from bll.check.from_files import Box, run_box_check  # noqa: E402
from bll.check.rules import check_contract_vs_material  # noqa: E402
from bll.parsers import extra_rows as er  # noqa: E402
from schemas.order import (Contract, ContractExtraRow, ContractPriceRow, MaterialLine,  # noqa: E402
                           MaterialList, MaterialSheet)
from tests.every_row import every_row

openpyxl = pytest.importorskip("openpyxl")

G2 = ROOT / "docs" / "比对组" / "组2"
HUANGPAI = G2 / "10-14广东新华强玻璃科技有限公司-皇派  合同 .pdf"
PAIYA = G2 / "10-14广东新华强玻璃科技有限公派雅合同.pdf"
OUT_72 = G2 / "委外加工单W2610-0072.xls"
OUT_73 = G2 / "委外加工单W2610-0073.xls"
real_g2 = pytest.mark.skipif(not all(p.is_file() for p in (HUANGPAI, PAIYA, OUT_72, OUT_73)),
                             reason="比对组组2 的原件不在（不进 git）")

CVM = {"area_tol": 0.01, "amount_tol": 0.05, "severity": "error"}


# ---------------------------------------------------------------- 认法

def test_the_legacy_row_is_still_read_the_old_way() -> None:
    bucket, row = er.read_fee_row("成品孔共计8个", price_text="5元/个", amount=40.0)
    assert bucket == "strict" and (row.qty, row.unit, row.unit_price, row.amount) == (8.0, "个", 5.0, 40.0)
    # 缺省只认这一条：整笔的运费、不带共计的木箱一律不认
    assert er.read_fee_row("运费", amount=7500.0) is None
    assert er.read_fee_row("木箱", price_text="300元/个", amount=600.0) is None


@every_row("name, kw, bucket, got", [
    ("运费", {"amount": 7500.0}, "more", (None, "", None, 7500.0)),
    ("木箱", {"price_text": "300元/个", "amount": 600.0, "qty": 2}, "more", (2.0, "个", 300.0, 600.0)),
    ("J弯调弧共4个", {"price_text": "500元/个"}, "unpriced", (4.0, "个", 500.0, None)),
    ("调弧费", {"unit_price": 300.0}, "unpriced", (None, "", 300.0, None)),
    ("木箱2个", {"amount": 600.0}, "more", (2.0, "个", None, 600.0)),
    ("粘附框共计156.55米", {"amount": 1878.6}, "more", (156.55, "米", None, 1878.6)),
])
def test_new_fee_rows_are_read_when_asked(name, kw, bucket, got) -> None:
    b, row = er.read_fee_row(name, strict=False, **kw)
    assert b == bucket and (row.qty, row.unit, row.unit_price, row.amount) == got


@every_row("name, kw", [
    ("含税含运费到北京", {"amount": 100.0}),
    ("运费另计", {"amount": 100.0}),
    ("装箱要求：木箱包装", {"amount": 100.0}),
    ("N-BL-06；粘附框", {"amount": 100.0}),
    ("BL-01", {"amount": 100.0}),
    ("备注：发货前付清余款", {"amount": 100.0}),
    ("以下为空白", {}),
    ("产品名称：15mm超白钢化", {"amount": 100.0}),
    ("合计", {"amount": 100.0}),
    ("预付定金", {"amount": 100.0}),
    ("15mm超白钢化", {"unit_price": 300.0, "amount": 900.0}),
    ("木箱", {"area": 1.2, "amount": 100.0}),
    ("此单价含税含运费到北京市朝阳区某某工地", {"amount": 100.0}),
])
def test_rows_that_are_not_fees_are_refused(name, kw) -> None:
    assert er.read_fee_row(name, strict=False, **kw) is None, name


def test_fee_like_and_fee_key() -> None:
    assert er.fee_like("木箱2个") and er.fee_like("成品打孔共计36个")
    assert not er.fee_like("BL-01") and not er.fee_like("运费另计")
    syn = box_money.MONEY_DEFAULTS["synonyms"]
    assert er.fee_key("J弯调弧共4个", syn) == "调弧"
    assert er.fee_key("运输费", syn) == "运费" and er.fee_key("送货", syn) == "运费"
    assert er.fee_key("成品打孔共计36个", syn) == "打孔"
    assert er.fee_key("木箱包装", syn) == "木箱"
    assert er.fee_key("副框", syn) == "粘附框"
    assert er.fee_key("门夹开孔", syn) == "门夹开孔"      # 落进两组：不归


def test_the_template_sections_equal_the_code_defaults() -> None:
    cfg = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    assert er.fee_params(cfg) == er.fee_params({})
    assert set(cfg["fee_rows"]) == set(er.FEE_DEFAULTS)
    assert box_money.params_of(cfg) == box_money.params_of({})
    assert set(cfg["rules"]["box-money-diff"]) == set(box_money.MONEY_DEFAULTS)


# ---------------------------------------------------------------- 解析器：缺省一行不多，all_fees 才收

def _contract_with_fees(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司加工承揽合同"])
    ws.append(["供方：锦绣前程玻璃有限责任公司"])
    ws.append(["需方：某某玻璃有限公司"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元",
               "加工要求：\n如需代办运输运费另计。"])
    ws.append(["产品名称：15mm超白钢化"])
    ws.append(["", 2000, 1000, 2, 4.0, 300, 1200.0])
    ws.append(["调弧共计3个", "", "", "", "", "300元/个", 900.0])
    ws.append(["运费", "", "", "", "", "", 500.0])
    ws.append(["木箱", "", "", 2, "", "300元/个", 600.0])
    ws.append(["副框", "", "", "", "", "45元/米", ""])
    ws.append(["合    计", "", "", 2, 4.0, "", 3200.0])
    ws.append(["付款方式", "预付定金:", 1000.0, "提(送)货前应结算货款：", "", 2200.0])
    wb.save(path)
    return path


def _order_with_fees(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司订单"])
    ws.append(["客户名称：某某玻璃有限公司"])
    ws.append(["序号", "编号", "规    格", "", "数量（块）", "平方米", "单价\n（元/㎡）", "金额（元）", "备       注"])
    ws.append(["", "", "高度（mm）", "宽度（mm）", "", "", "", "", ""])
    ws.append(["产品名称:15mm超白钢化", "", "", "", "", "", "", "", ""])
    ws.append(["", "A1", 2000, 1000, 2, 4.0, 300, 1200.0, ""])
    ws.append(["", "运费", "", "", "", "", "", 500.0, ""])
    ws.append(["木箱", "", "", "", 2, "", "300元/个", 600.0, ""])
    ws.append(["合计", "", "", "", 2, 4.0, "", 2300.0, ""])
    ws.append(["注：若货物有质量问题须在收到货物三日内提出。"])
    ws.append(["合计金额", "", 2300.0, "预付订金", "", 1000.0, "", "应付余额", 1300.0])
    wb.save(path)
    return path


def test_contract_default_reading_is_unchanged_and_all_fees_reads_the_rest(tmp_path) -> None:
    from bll.parsers.xls_contract import parse_contract

    p = _contract_with_fees(tmp_path / "合同.xlsx")
    plain = parse_contract(str(p))
    # 第三笔：缺省读法收数量、单价都读得出的那几行（木箱 2 个 × 300元/个 原先因名目里没有「共计」不收）；只写金额的整笔运费照旧不收
    assert [e.name for e in plain.extra_rows] == ["调弧共计3个", "木箱"] and plain.unpriced_extras == []
    full = parse_contract(str(p), all_fees=True)
    assert [(e.name, e.amount) for e in full.extra_rows] == [("调弧共计3个", 900.0), ("运费", 500.0), ("木箱", 600.0)]
    assert [(e.name, e.unit_price) for e in full.unpriced_extras] == [("副框", 45.0)]
    assert full.price_rows == plain.price_rows and full.total_amount == plain.total_amount == 3200.0


def test_erp_reading_of_a_contract_does_not_gain_rows(tmp_path) -> None:
    """ERP 直连录入读合同的口子（`contract_diff.read_contract`）照旧缺省读法：一条新认出来的整笔运费没有数量单价，
    会拦住现在能录的单。"""
    from bll.rules.contract_diff import read_contract

    doc = read_contract(_contract_with_fees(tmp_path / "合同.xlsx"))
    assert "运费" not in [e["name"] for e in doc.extras]


def test_order_money_is_read_into_the_sheet(tmp_path) -> None:
    from tests.probes_column_map import read as parse_material_list

    p = _order_with_fees(tmp_path / "订单.xlsx")
    plain = parse_material_list(str(p))
    full = parse_material_list(str(p), all_fees=True)
    assert [len(s.lines) for s in plain.sheets] == [len(s.lines) for s in full.sheets] == [1]
    assert plain.sheets[0].notes == full.sheets[0].notes
    s = full.sheets[0]
    assert [(e.name, e.amount) for e in s.extras] == [("运费", 500.0), ("木箱", 600.0)]
    assert (s.total_amount, s.deposit, s.balance_due) == (2300.0, 1000.0, 1300.0)
    assert [(e.name, e.amount) for e in plain.sheets[0].extras] == [("木箱", 600.0)]     # 数量、单价都读得出：缺省也收（第三笔）


@real_g2
def test_the_pdf_contracts_of_group2_add_up() -> None:
    from bll.parsers.pdf_contract import parse_contract_pdf

    for path, want, total in ((HUANGPAI, [("木箱", 900.0)], 19392.07),
                              (PAIYA, [("木箱", 900.0), ("运费", 1000.0)], 22141.54)):
        plain = parse_contract_pdf(path)
        full = parse_contract_pdf(path, all_fees=True)
        assert plain.extra_rows == [] and full.price_rows == plain.price_rows
        assert full.requirements_text == plain.requirements_text, "右栏的加工要求不进附加计费"
        assert [(e.name, e.amount) for e in full.extra_rows] == want
        assert abs(sum(r.amount for r in full.price_rows) + sum(e.amount for e in full.extra_rows) - total) < 0.01
        ctx = CheckContext(contract=full)
        assert not [f for f in check_contract_vs_material(ctx, CVM) if "不自洽" in f.message]


# ---------------------------------------------------------------- 合计自洽的几种分支

def _contract(**kw) -> Contract:
    c = Contract(source_file="合同.xls", price_rows=[ContractPriceRow(product_config="15mm超白钢化", area_m2=4.0,
                                                                      unit_price=300.0, amount=1200.0)])
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _msgs(c, **ctx_kw):
    return [(f.severity, f.message) for f in check_contract_vs_material(CheckContext(contract=c, **ctx_kw), CVM)]


def test_all_fees_counted_means_no_false_mismatch() -> None:
    c = _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=1700.0)
    assert not [m for s, m in _msgs(c) if "不自洽" in m]


def test_an_unpriced_fee_explains_the_gap_instead_of_a_mismatch() -> None:
    c = _contract(unpriced_extras=[ContractExtraRow(name="副框", unit="米", unit_price=45.0)], total_amount=2100.0)
    got = _msgs(c)
    assert not [m for s, m in got if "不自洽" in m]
    assert ("info", "附加计费「副框」没写金额，合计没核（合计比各行相加多 900 元）") in got


def test_a_real_mismatch_lays_out_the_sum() -> None:
    c = _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=2000.0)
    errors = [m for s, m in _msgs(c) if s == "error"]
    assert errors == ["合同金额不自洽：各价档 1200 元 + 运费 500 元，应为 1700 元，合同写 2000 元"]


def test_no_price_rows_is_not_a_zero_sum() -> None:
    got = _msgs(Contract(source_file="合同.xls", total_amount=2000.0))
    assert not [m for s, m in got if "应为 0" in m or "不自洽" in m]
    assert ("info", "合同里没读出价档，无法核对合计金额自洽") in got


def test_without_price_permission_no_money_is_said() -> None:
    c = _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=2000.0)
    got = _msgs(c, money_ok=False)
    assert got == [("info", "看不到单价与金额，合同的价档、金额这次没核")]


def test_the_extra_rows_note_names_every_fee() -> None:
    c = _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)],
                  unpriced_extras=[ContractExtraRow(name="副框")], total_amount=1700.0)
    note = [m for s, m in _msgs(c) if m.startswith("附加计费行核不了")]
    assert len(note) == 1 and "运费" in note[0] and "副框" in note[0]


# ---------------------------------------------------------------- 两框金额对账

def _cbox(label, c) -> Box:
    return Box(label=label, contracts=[c])


def _order_list(source, *, amounts=(1200.0,), extras=(), total=None, deposit=None) -> MaterialList:
    lines = [MaterialLine(glass_no=f"A{i}", width_mm=1000, height_mm=2000, qty=2, total_area_m2=4.0,
                          unit_price=300.0, amount=a) for i, a in enumerate(amounts, 1)]
    sheet = MaterialSheet(sheet_name="订单", lines=lines, total_amount=total, deposit=deposit,
                          extras=[ContractExtraRow(name=n, amount=a) for n, a in extras])
    return MaterialList(source_file=source, has_price=True, sheets=[sheet])


def _run(boxes, **kw):
    pocket: dict = {}
    found, ran = box_money.compare_money(boxes, {}, tally=pocket, **kw)
    return found, ran, pocket


def test_equal_totals_are_counted_as_checked() -> None:
    a = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=1700.0))
    b = Box(label="核对框 2", material_lists=[_order_list("订单.xls", extras=[("运输费", 500.0)], total=1700.0)])
    found, ran, pocket = _run([a, b])
    assert found == [] and ran == ["box-money-diff"]
    assert pocket["box-money-diff"]["compared"] == 1 and "1700" in pocket["box-money-diff"]["note"]


def test_a_missing_fee_is_named() -> None:
    a = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=1700.0))
    b = Box(label="核对框 2", material_lists=[_order_list("订单.xls", total=1200.0)])
    found, ran, _p = _run([a, b])
    assert [f.message for f in found] == [
        "合计金额对不上：「核对框 1」1700 元，「核对框 2」1200 元；运费 500 元只在「核对框 1」有"]
    assert found[0].severity == "warning" and found[0].source_file == "订单.xls"


def test_glass_and_fee_differences_are_laid_out() -> None:
    a = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="运费", amount=500.0)], total_amount=1700.0))
    b = _cbox("核对框 2", Contract(source_file="b.pdf", price_rows=[ContractPriceRow(amount=1300.0)],
                                 extra_rows=[ContractExtraRow(name="送货", amount=600.0)], total_amount=1900.0))
    found, _ran, _p = _run([a, b])
    assert len(found) == 1
    assert "玻璃款 1200 对 1300" in found[0].message and "运费 500 对 600" in found[0].message


def test_a_contract_and_its_own_piece_list_count_once() -> None:
    c = _contract(total_amount=1200.0)
    own = _order_list("合同.xls", total=1200.0)
    a = Box(label="核对框 1", contracts=[c], material_lists=[own])
    b = Box(label="核对框 2", material_lists=[_order_list("订单.xls", total=1200.0)])
    found, ran, _p = _run([a, b])
    assert found == [] and ran == ["box-money-diff"]


def test_two_different_money_docs_in_one_box_are_not_guessed_between() -> None:
    a = Box(label="核对框 1", contracts=[_contract(total_amount=1200.0)],
            material_lists=[_order_list("订单甲.xls", total=1500.0)])
    b = Box(label="核对框 2", material_lists=[_order_list("订单乙.xls", total=1200.0)])
    found, ran, _p = _run([a, b])
    assert ran == [] and len(found) == 1 and found[0].severity == "info"
    assert "「核对框 1」里有 2 份带金额的单据" in found[0].message


def test_a_customer_list_without_money_is_not_compared() -> None:
    a = _cbox("核对框 1", _contract(total_amount=1200.0))
    b = Box(label="核对框 2", material_lists=[_order_list("料单.xls", amounts=(None,))])
    found, ran, _p = _run([a, b])
    assert found == [] and ran == []


def test_totals_missing_on_one_side_compare_item_by_item() -> None:
    a = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="木箱", amount=900.0)], total_amount=2100.0))
    b = Box(label="核对框 2", material_lists=[_order_list("委外单.xls")])
    found, ran, _p = _run([a, b])
    assert ran == ["box-money-diff"]
    assert [f.message for f in found] == ["金额对不上（「核对框 2」没写合计）：木箱 900 元只在「核对框 1」有。"]


def test_switched_off_or_without_price_permission_nothing_runs() -> None:
    a = _cbox("核对框 1", _contract(total_amount=1700.0))
    b = _cbox("核对框 2", _contract(total_amount=1200.0))
    assert box_money.compare_money([a, b], {"rules": {"box-money-diff": {"enabled": False}}}) == ([], [])
    assert box_money.compare_money([a, b], {}, money_ok=False) == ([], [])


def test_run_box_check_gates_money_by_permission() -> None:
    a = _cbox("核对框 1", _contract(total_amount=1700.0))
    b = _cbox("核对框 2", _contract(total_amount=1200.0))
    rep = run_box_check([a, b], money_ok=False)
    assert "box-money-diff" not in rep.checked_rules
    assert not [f for f in rep.findings if f.rule_id == "box-money-diff"]
    rep = run_box_check([a, b], money_ok=True)
    assert "box-money-diff" in rep.checked_rules
    assert [f for f in rep.findings if f.rule_id == "box-money-diff"]


def test_a_fee_row_is_not_read_as_a_glass_piece() -> None:
    from bll.check import box_content

    grid = [["编号", "宽度", "高度", "数量"], ["BL-01", "900", "1500", "1"], ["木箱2个", "", "", "2"],
            ["成品打孔共计36个", "", "", ""]]
    ml, _tables, _said = box_content.split_grids([("明细", grid)], source="明细.pdf")
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["BL-01"]


def test_a_generic_fee_is_compared_by_the_fee_total() -> None:
    """委外单总计行只写「附费: 900」、不说是什么费：两边按附加计费总数比，不说「木箱只在一边有」。"""
    a = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="木箱", amount=900.0)], total_amount=2100.0))
    b = Box(label="核对框 2", material_lists=[_order_list("委外单.xls", extras=[("附费", 900.0)], total=2100.0)])
    found, ran, pocket = _run([a, b])
    assert found == [] and ran == ["box-money-diff"]
    b2 = Box(label="核对框 2", material_lists=[_order_list("委外单.xls", extras=[("附费", 900.0)])])
    a2 = _cbox("核对框 1", _contract(extra_rows=[ContractExtraRow(name="木箱", amount=900.0),
                                               ContractExtraRow(name="运费", amount=1000.0)], total_amount=3100.0))
    found, _ran, _p = _run([a2, b2])
    assert len(found) == 1 and "附加计费 1900 对 900" in found[0].message
    assert "木箱 900 元只在" not in found[0].message


@real_g2
def test_the_outsource_orders_of_group2_against_their_contracts() -> None:
    """皇派：委外单总计行「附费 900 / 总额 19392.07」与合同一分不差，不报；派雅：合同多收运费 1000，报一条、点名附加计费。"""
    import main

    main._isolate_db_for_selftest()
    from bll.check.from_files import read_box
    from tests.probes_column_map import read as parse_material_list

    plain = parse_material_list(str(OUT_72))
    full = parse_material_list(str(OUT_72), all_fees=True)
    assert plain.sheets[0].total_amount is None and plain.sheets[0].extras == []
    assert full.sheets[0].total_amount == pytest.approx(19392.0689)
    assert [(e.name, e.amount) for e in full.sheets[0].extras] == [("附费", 900.0)]

    def money(contract, order):
        rep = run_box_check([read_box([str(contract)], label="核对框 1"), read_box([str(order)], label="核对框 2")],
                            money_ok=True)
        assert "box-money-diff" in rep.checked_rules
        return [f.message for f in rep.findings if f.rule_id == "box-money-diff"]

    assert money(HUANGPAI, OUT_72) == []
    said = money(PAIYA, OUT_73)
    assert len(said) == 1 and "「核对框 2」" in said[0] and "少 " not in said[0] and "附加计费 1900 对 900" in said[0]
