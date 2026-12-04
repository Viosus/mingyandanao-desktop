"""跨文件核对引擎测试：手工构造小型 fixture 模型，逐条规则「应报／应过」+ 缺件场景。

不依赖真实样例文件、不 import 任何解析器（可能尚不存在）；
容差与词表从 config/check_rules.example.yaml 现读（同时校验 YAML 结构本身）。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check.engine import CheckContext, run_checks          # noqa: E402
from bll.check.rules import RULES                              # noqa: E402
from schemas.order import (                                    # noqa: E402
    Contract,
    ContractExtraRow,
    ContractPriceRow,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)


def _cfg() -> dict:
    with open(ROOT / "config" / "check_rules.example.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


CFG = _cfg()


def _params(rule_id: str) -> dict:
    return CFG["rules"][rule_id]


def _run_rule(rule_id: str, ctx: CheckContext):
    return RULES[rule_id](ctx, _params(rule_id))


# ------------------------------------------------------------------ fixture 工厂

def make_material(lines: list[MaterialLine], *, has_price: bool = False,
                  notes: list[str] | None = None, sheet_name: str = "1-玻璃单") -> MaterialList:
    return MaterialList(
        source_file="某项目玻璃单.xls",
        project_name="某项目",
        has_price=has_price,
        sheets=[MaterialSheet(sheet_name=sheet_name, lines=lines, notes=notes or [])],
    )


def make_task(lines: list[TaskLine] | None = None, *, flow: list[str] | None = None,
              remark: str = "", product_name: str = "", packaging: str = "",
              task_no: str = "JX260801004.1") -> TaskSheet:
    return TaskSheet(
        source_file="ReportServer.pdf",
        task_no=task_no,
        product_name=product_name,
        packaging=packaging,
        process_flow=flow or [],
        remark_raw=remark,
        lines=lines or [],
    )


def good_material_line(**kw) -> MaterialLine:
    base = dict(seq=1, glass_no="1-1", width_mm=1000.0, height_mm=2000.0, qty=2,
                piece_area_m2=2.000, total_area_m2=4.000, unit_price=100.0,
                drawing_no="BLJG-001", frame_drawing_no="-")
    base.update(kw)
    return MaterialLine(**base)


def good_task_line(**kw) -> TaskLine:
    base = dict(seq=1, glass_no="1-1", width_mm=1000.0, height_mm=2000.0, qty=2,
                area_m2=2.00, perimeter_m=6.00, process_req="图号：BLJG-001")
    base.update(kw)
    return TaskLine(**base)


def full_pass_context() -> CheckContext:
    """一套三单自洽的完整场景：所有规则都应零发现。"""
    material = make_material(
        [
            good_material_line(),
            good_material_line(seq=2, glass_no="1-2", width_mm=500.0, height_mm=1000.0,
                               qty=3, piece_area_m2=0.500, total_area_m2=1.500,
                               drawing_no="BLJG-002"),
        ],
        has_price=True,
    )
    contract = Contract(
        source_file="加工承揽合同.xls",
        price_rows=[ContractPriceRow(product_config="6钢化白玻", size_tier="6米以内",
                                     area_m2=5.5, unit_price=100.0, amount=550.0)],
        extra_rows=[ContractExtraRow(name="粘附框共计 10 米", qty=10.0, unit="米",
                                     unit_price=5.0, amount=50.0)],
        total_area_m2=5.5,
        total_amount=600.0,
        deposit=300.0,
        balance_due=300.0,
    )
    task = make_task(
        [
            good_task_line(),
            good_task_line(seq=2, glass_no="1-2", width_mm=500.0, height_mm=1000.0,
                           qty=3, area_m2=0.50, perimeter_m=3.00, process_req="图号：BLJG-002"),
        ],
        flow=["切割", "磨边", "钢化", "包装"],
        remark="切割：见图纸\n磨边：精磨边\n钢化：4-5个应力斑\n包装：木箱包装",
        product_name="6钢化白玻",
        packaging="木箱",
    )
    # 图纸也给全（2026-08-30 加了 drawing-crossref 规则）：料单点名的两个图号
    # 都在图里 → 双向都对得上，全场景零发现成立
    from bll.drawings import AnyDrawing

    drawing = AnyDrawing(path="D:/图纸/加工图.dxf", fmt="dxf", readable=True,
                         drawing_nos=["BLJG-001", "BLJG-002"])
    return CheckContext(contract=contract, material_lists=[material],
                        task_sheets=[task], drawings=[drawing])


# ------------------------------------------------------------------ 2 area-formula

def test_area_formula_pass():
    ctx = full_pass_context()
    assert _run_rule("area-formula", ctx) == []


def test_area_formula_material_piece_mismatch():
    # 1000×2000 应为 2.000㎡，写 2.005（差 0.005 > 料单容差 0.001）
    ctx = CheckContext(material_lists=[make_material(
        [good_material_line(piece_area_m2=2.005, total_area_m2=4.010)])])
    findings = _run_rule("area-formula", ctx)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "error"
    assert f.expected == "2.000" and f.actual == "2.005"
    assert "玻璃编号 1-1" in f.where


def test_area_formula_line_total_mismatch():
    # 2.000×2 应为 4.000，写 4.5
    ctx = CheckContext(material_lists=[make_material(
        [good_material_line(total_area_m2=4.5)])])
    findings = _run_rule("area-formula", ctx)
    assert len(findings) == 1
    assert findings[0].message.startswith("行总面积不对：")
    assert findings[0].expected == "4.000"


def test_area_formula_task_two_decimal_tolerance():
    # 1234×2345 = 2.89373㎡：写 2.89（2 位小数口径）应过；写 2.95 应报
    ok = make_task([good_task_line(width_mm=1234.0, height_mm=2345.0,
                                   area_m2=2.89, perimeter_m=7.16)])
    assert _run_rule("area-formula", CheckContext(task_sheets=[ok])) == []
    bad = make_task([good_task_line(width_mm=1234.0, height_mm=2345.0,
                                    area_m2=2.95, perimeter_m=7.16)])
    findings = _run_rule("area-formula", CheckContext(task_sheets=[bad]))
    assert len(findings) == 1
    # 2026-10-23：任务单号不再当号上屏，出处写订单号（去掉分单序）
    assert findings[0].where.startswith("生产任务单 JX260801004/"), findings[0].where
    assert "JX260801004.1" not in findings[0].where


def test_area_formula_missing_both_is_info():
    findings = _run_rule("area-formula", CheckContext())
    assert [f.severity for f in findings] == ["info"]
    assert "未提供" in findings[0].message


# ------------------------------------------------------------------ 3 perimeter-formula

def test_perimeter_pass_within_tolerance():
    # 2×(1000+2000)/1000 = 6.00；写 6.01（差 0.01 ≤ 0.02）应过
    ctx = CheckContext(task_sheets=[make_task([good_task_line(perimeter_m=6.01)])])
    assert _run_rule("perimeter-formula", ctx) == []


def test_perimeter_mismatch_reports():
    ctx = CheckContext(task_sheets=[make_task([good_task_line(perimeter_m=6.10)])])
    findings = _run_rule("perimeter-formula", ctx)
    assert len(findings) == 1
    assert findings[0].expected == "6.00" and findings[0].actual == "6.1"
    assert findings[0].severity == "error"


def test_perimeter_missing_task_is_info():
    findings = _run_rule("perimeter-formula", CheckContext())
    assert [f.severity for f in findings] == ["info"]


# ------------------------------------------------------------------ 4 contract-vs-material

def _cvm(ctx):
    """跑 contract-vs-material，把「附加计费行核不了」那条说明摘掉再断言。

    2026-09-15 起这条规则会**如实说一句**：合同上的粘附框/切边按米按个计费，
    料单是按片记的，这几行核不了（用户手写核对范本第（三）节列的正是它们）。
    夹具的合同带着一行 `extra_rows`，所以下面每个用例都会多出这一条。
    它不是「发现」而是「没核成」，各用例查的是发现，故单独摘出来断言一次。
    """
    return [f for f in _run_rule("contract-vs-material", ctx)
            if not f.message.startswith("附加计费行核不了")]


def test_contract_vs_material_pass():
    assert _cvm(full_pass_context()) == []


def test_contract_extra_charge_rows_are_reported_as_uncheckable():
    """合同上按米/按个计费的那几行**必须说一句核不了**（2026-09-15）。

    在此之前它们只是被加进「合计自洽」那道加法里：加得平就算过了，
    而 156.55 米粘附框到底是不是这一单该有的，从来没有任何规则问过，
    界面上也没有一个字说过这件事没查（铁律 3）。
    """
    ctx = full_pass_context()
    extra = [f for f in _run_rule("contract-vs-material", ctx)
             if f.message.startswith("附加计费行核不了")]
    assert len(extra) == 1, "几行附加计费收成一条说，不按行刷屏"
    assert extra[0].severity == "info", "这是「没核成」，不是「对不上」"
    assert "粘附框共计 10 米" in extra[0].message, "要点名是哪几行，不能只说个数"
    assert extra[0].message.startswith("附加计费行核不了"),         "原因写在开头——报告按第一个逗号前那截归组同因的几条"


def test_contract_price_tier_area_mismatch():
    ctx = full_pass_context()
    ctx.contract.price_rows[0].area_m2 = 9.5   # 料单同价合计 5.5
    findings = _cvm(ctx)
    assert len(findings) == 1
    assert findings[0].severity == "error"
    assert "面积对不上" in findings[0].message
    # 2026-10-23：纸面合同号不再读，合同按文件认
    assert findings[0].where == "合同 加工承揽合同.xls"


def test_two_contract_tiers_at_the_same_price_are_compared_together():
    """料单只按单价归组，合同上同一个单价的两档（不同配置、同价）要先加在一起再比（2026-10-14 真跑：
    金昌达 19mm 与 10mm 都是 610 元/㎡，原先每一档都拿去对整组面积，一份对的合同报出 2 条「必改」）。"""
    ctx = full_pass_context()
    ctx.contract.price_rows[0].area_m2 = 4.0
    ctx.contract.price_rows[0].amount = 400.0
    ctx.contract.price_rows.append(ContractPriceRow(product_config="6钢化超白", size_tier="6米以内",
                                                    area_m2=1.5, unit_price=100.0, amount=150.0))
    assert _cvm(ctx) == []
    ctx.contract.price_rows[1].area_m2 = 6.5                     # 两档加起来 10.5，料单 5.5：照样逮得到
    found = _cvm(ctx)
    assert len(found) == 1 and "2 个同价价档相加" in found[0].message, found


def test_contract_price_tier_not_found_in_material():
    ctx = full_pass_context()
    ctx.contract.price_rows.append(ContractPriceRow(
        product_config="8钢化", area_m2=3.0, unit_price=120.0, amount=360.0))
    ctx.contract.total_amount = 960.0
    ctx.contract.deposit = 480.0
    ctx.contract.balance_due = 480.0
    findings = _cvm(ctx)
    assert len(findings) == 1
    assert "找不到同单价" in findings[0].message


def test_contract_total_amount_mismatch():
    ctx = full_pass_context()
    ctx.contract.total_amount = 700.0   # 550+50=600；定金余款也随之对不上
    findings = _cvm(ctx)
    assert len(findings) == 2
    assert any("金额不自洽" in f.message for f in findings)
    assert any("定金" in f.message for f in findings)


def test_contract_deposit_balance_mismatch():
    ctx = full_pass_context()
    ctx.contract.balance_due = 250.0    # 300+250=550 ≠ 600
    findings = _cvm(ctx)
    assert len(findings) == 1
    assert "定金＋余款" in findings[0].message


def test_contract_missing_is_info():
    findings = _run_rule("contract-vs-material", CheckContext())
    assert len(findings) == 1
    assert findings[0].severity == "info"
    assert "合同未提供" in findings[0].message
    assert findings[0].actual == "未提供"


def test_contract_present_but_no_priced_material_is_info():
    ctx = full_pass_context()
    ctx.material_lists = []
    infos = [f for f in _cvm(ctx) if f.severity == "info"]
    assert len(infos) == 1
    assert "带价料单未提供" in infos[0].message


# ------------------------------------------------------------------ 5 flow-remark-consistency

def test_flow_remark_pass():
    assert _run_rule("flow-remark-consistency", full_pass_context()) == []


def test_flow_remark_forward_missing_entry():
    """正向检查只对 forward_required 里的前缀（中空等参数性工序）执行。"""
    task = make_task(flow=["切割", "中空", "包装"],
                     remark="切割：见图纸\n包装：木箱包装")
    findings = _run_rule("flow-remark-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "「中空」" in findings[0].message and "备注" in findings[0].message
    assert findings[0].severity == "warning"


def test_flow_remark_forward_skips_common_steps():
    """切割/磨边/钢化等常规工序缺备注行不报（380 页实测经常整行省略）。"""
    task = make_task(flow=["切割", "磨边", "钢化", "包装"], remark="包装：铁架、裸片")
    assert _run_rule("flow-remark-consistency", CheckContext(task_sheets=[task])) == []


def test_flow_remark_reverse_uses_subsheet_group_union():
    """分单共享备注块：备注条目在同订单另一分单的流程里有对应工序时不报。"""
    remark = "彩釉：信号白满版彩釉；\n包装：铁架、裸片"
    t1 = make_task(flow=["切割", "磨边", "钢化", "包装"], remark=remark, task_no="JX260802001.1")
    t2 = make_task(flow=["切割", "彩釉", "钢化", "包装"], remark=remark, task_no="JX260802001.2")
    findings = _run_rule("flow-remark-consistency", CheckContext(task_sheets=[t1, t2]))
    assert findings == []


def test_flow_remark_reverse_still_reports_when_whole_group_lacks_step():
    """整个分单组都没有该工序时照报（真缺）。"""
    remark = "彩釉：信号白满版彩釉；"
    t1 = make_task(flow=["切割", "钢化", "包装"], remark=remark, task_no="JX260802002.1")
    t2 = make_task(flow=["切割", "包装"], remark=remark, task_no="JX260802002.2")
    findings = _run_rule("flow-remark-consistency", CheckContext(task_sheets=[t1, t2]))
    assert len(findings) == 2  # 两张分单各报一次
    assert all("彩釉" in f.message for f in findings)


def test_flow_remark_reverse_missing_step():
    task = make_task(flow=["切割", "包装"],
                     remark="切割：见图纸\n中空：12A 暖边\n包装：木箱包装")
    findings = _run_rule("flow-remark-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "「中空：」" in findings[0].message and "流程缺少" in findings[0].message


def test_flow_remark_exempt_prefixes_not_reverse_checked():
    # 膜系/标签/注 无流程对应，不参与反向检查
    task = make_task(flow=["切割", "包装"],
                     remark="切割：见图纸\n膜系：AE1054\n标签：出口标\n注：轻拿轻放\n包装：木箱包装")
    assert _run_rule("flow-remark-consistency", CheckContext(task_sheets=[task])) == []


def test_flow_remark_missing_task_is_info():
    findings = _run_rule("flow-remark-consistency", CheckContext())
    assert [f.severity for f in findings] == ["info"]


# ------------------------------------------------------------------ 6 config-flow-consistency

def test_config_flow_pass():
    task = make_task(flow=["切割", "钢化", "中空", "包装"],
                     product_name="6钢化+12A+6钢化(结)")
    assert _run_rule("config-flow-consistency", CheckContext(task_sheets=[task])) == []


def test_config_flow_pvb_requires_lamination():
    task = make_task(flow=["切割", "钢化", "包装"],
                     product_name="6钢化+1.52PVB+6钢化")
    findings = _run_rule("config-flow-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "「PVB」" in findings[0].message and "夹层合片" in findings[0].message
    assert findings[0].severity == "error"


def test_config_flow_insulated_requires_hollow():
    task = make_task(flow=["切割", "钢化", "包装"], product_name="6钢化+12A+6钢化(结)")
    findings = _run_rule("config-flow-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "「(结)」" in findings[0].message and "中空" in findings[0].message


def test_config_flow_outsourced_step_accepted():
    # 外协钢化 也算满足"钢化"要求（YAML 列表任一命中）
    task = make_task(flow=["切割", "外协钢化", "包装"], product_name="6钢化白玻")
    assert _run_rule("config-flow-consistency", CheckContext(task_sheets=[task])) == []


def test_config_flow_missing_task_is_info():
    findings = _run_rule("config-flow-consistency", CheckContext())
    assert [f.severity for f in findings] == ["info"]


def test_config_flow_upstream_exempt_for_midchain_flow():
    """客户带料接续加工（流程从中段开始）：首工序之前的上游要求豁免。

    「中空,包装」的钢化/夹层/彩釉全在上游（玻璃进厂前已加工完），不报；
    但(结)→中空 在链上且流程已含中空，照常通过。
    """
    task = make_task(flow=["中空", "包装"],
                     product_name="12mm超白Low-e钢化+16Ar暖边(结)+12mm超白钢化")
    assert _run_rule("config-flow-consistency", CheckContext(task_sheets=[task])) == []


def test_config_flow_upstream_exempt_still_checks_downstream():
    """流程从钢化起：上游彩釉豁免，但下游(结)→中空缺失照报。"""
    task = make_task(flow=["钢化", "包装"], product_name="6彩釉钢化+12A+6钢化(结)")
    findings = _run_rule("config-flow-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "「(结)」" in findings[0].message


# ------------------------------------------------------------------ 7 packaging-consistency

def test_packaging_pass_same_word():
    task = make_task(packaging="木箱", remark="包装：木箱包装出口托")
    assert _run_rule("packaging-consistency", CheckContext(task_sheets=[task])) == []


def test_packaging_conflict_reports():
    task = make_task(packaging="木箱", remark="包装：铁架立放")
    findings = _run_rule("packaging-consistency", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "矛盾" in findings[0].message
    assert "木箱" in findings[0].message and "铁架" in findings[0].message
    assert findings[0].severity == "error"


def test_packaging_no_remark_entry_no_check():
    task = make_task(packaging="木箱", remark="注：轻拿轻放")
    assert _run_rule("packaging-consistency", CheckContext(task_sheets=[task])) == []


def test_packaging_missing_task_is_info():
    findings = _run_rule("packaging-consistency", CheckContext())
    assert [f.severity for f in findings] == ["info"]


# ------------------------------------------------------------------ 8 incoming-material

def test_incoming_material_conflict_reports():
    task = make_task(flow=["切割", "钢化", "包装"],
                     remark="注：客户带料，尺寸以来料为准")
    findings = _run_rule("incoming-material", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "客户带料" in findings[0].message and "切割" in findings[0].message
    assert findings[0].severity == "error"


def test_incoming_material_pass_without_cutting():
    task = make_task(flow=["钢化", "包装"], remark="注：客户提供原片")
    assert _run_rule("incoming-material", CheckContext(task_sheets=[task])) == []


def test_incoming_material_pass_without_keyword():
    task = make_task(flow=["切割", "钢化", "包装"], remark="注：轻拿轻放")
    assert _run_rule("incoming-material", CheckContext(task_sheets=[task])) == []


def test_incoming_material_missing_task_is_info():
    findings = _run_rule("incoming-material", CheckContext())
    assert [f.severity for f in findings] == ["info"]


def test_incoming_material_accessory_phrases_not_triggered():
    """辅料由客户提供（标签/釉料/附框/毛细管等）≠ 玻璃来料，不触发（2026-08-26 踩坑口径）。"""
    for remark in (
        "标签：成品标签客户提供，贴在室外面右下角。",
        "彩釉：局部满釉，见图纸，釉料由客户提供（CY12C7039Y）",
        "中空：粘附框见图纸，附框由客户提供；",
        "注：毛细管由客户提供。",
    ):
        task = make_task(flow=["切割", "钢化", "包装"], remark=remark)
        assert _run_rule("incoming-material", CheckContext(task_sheets=[task])) == [], remark


def test_incoming_material_glass_context_triggers():
    """「客户提供…玻璃/原片」限定语境命中。"""
    task = make_task(flow=["切割", "打孔", "包装"],
                     remark="切割：客户提供切磨好的玻璃；破损自负")
    findings = _run_rule("incoming-material", CheckContext(task_sheets=[task]))
    assert len(findings) == 1
    assert "切割" in findings[0].message


# ------------------------------------------------------------------ material-dup

def _dup_line(no: str, w: float, h: float, *, qty: int = 4,
              price: float | None = 370.0) -> MaterialLine:
    return MaterialLine(glass_no=no, width_mm=w, height_mm=h, qty=qty,
                        piece_area_m2=w * h / 1e6, total_area_m2=w * h / 1e6 * qty,
                        unit_price=price, product_config="6+12A+6")


def _two_sheets(first: list[MaterialLine], second: list[MaterialLine]) -> MaterialList:
    return MaterialList(source_file="料单.xls", has_price=True, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", lines=first),
        MaterialSheet(sheet_name="4-南立面玻璃", lines=second)])


def test_material_dup_same_number_same_size_written_twice_is_flagged():
    """冠鲁那一单的形态：编号、尺寸、数量、单价逐字相同的两行——提醒级，说清多出来多少。"""
    ml = _two_sheets([_dup_line("BL-503", 1500, 2000)], [_dup_line("BL-503", 1500, 2000)])
    ctx = CheckContext(material_lists=[ml])
    out = _run_rule("material-dup", ctx)
    assert len(out) == 1 and out[0].severity == "warning"
    assert "1-玻璃单" in out[0].message and "4-南立面玻璃" in out[0].message
    assert "逐字相同" in out[0].message
    assert "多出来的这 4 片合计 12.00㎡、按料单单价算 4440.00 元" in out[0].message
    assert ctx.tally["material-dup"]["note"] == "", "没有尺寸不同的编号就别多说那一句"


def test_material_dup_same_number_different_size_is_two_batches_not_a_dup():
    """2026-09-16 用户报：两批玻璃工艺相同、尺寸不同，被判成「同一批写了两次」。

    尺寸不同就是两片不同的玻璃，不出发现；但要在计数说明里说一句「按不同批次算」，
    读报告的人才知道这条规则看见了它们、而且是有意不报的（铁律 3：说在明处）。
    """
    ml = _two_sheets([_dup_line("BL-503", 1500, 2000)], [_dup_line("BL-503", 1200, 1800)])
    ctx = CheckContext(material_lists=[ml])
    assert _run_rule("material-dup", ctx) == []
    t = ctx.tally["material-dup"]
    assert t["compared"] == 1 and t["unit"] == "个玻璃编号"
    assert "1 个编号下写着几种不同尺寸，按不同批次算、不算写重" in t["note"]


def test_material_dup_only_the_size_that_repeats_is_reported():
    """同一个编号三行：两种尺寸，其中一种写了两遍——只报那一种，并把尺寸印在编号后面。"""
    ml = _two_sheets([_dup_line("BL-503", 1500, 2000), _dup_line("BL-503", 1200, 1800)],
                     [_dup_line("BL-503", 1200, 1800)])
    ctx = CheckContext(material_lists=[ml])
    out = _run_rule("material-dup", ctx)
    assert len(out) == 1
    assert out[0].message.startswith("玻璃编号「BL-503」（1200×1800）在这份料单里出现了 2 次")
    assert "1500" not in out[0].message
    assert "1 个编号下写着几种不同尺寸" in ctx.tally["material-dup"]["note"]


def test_material_dup_rows_without_full_size_still_get_a_reminder_that_says_so():
    """宽或高没写的两行分不出是不是同一批：照旧提醒，但要说明是「没写全尺寸」，
    片数 / 面积缺值时不写 0（铁律 3）。"""
    rows = [MaterialLine(glass_no="BL-9", width_mm=1500, height_mm=None, qty=None),
            MaterialLine(glass_no="BL-9", width_mm=1500, height_mm=None, qty=None)]
    ml = _two_sheets(rows[:1], rows[1:])
    out = _run_rule("material-dup", CheckContext(material_lists=[ml]))
    assert len(out) == 1
    assert "没写全尺寸" in out[0].message
    assert "0 片" not in out[0].message and "0.00㎡" not in out[0].message
    # 2026-09-28 铁律 12：说到多出来的那几行就停，「请确认…」那条嘱咐删了
    assert out[0].message.endswith("多出来的那几行。"), out[0].message
    assert "请确认" not in out[0].message


# ------------------------------------------------------------------ 9 drawing-ref

def test_drawing_ref_pass():
    assert _run_rule("drawing-ref", full_pass_context()) == []


def test_drawing_ref_feibian_prefix_and_frame_drawing():
    # "飞边图号：XXX"写法也认；副框图号也算存在
    material = make_material([good_material_line(frame_drawing_no="FKJG-007")])
    task = make_task([good_task_line(process_req="飞边图号：FKJG-007")])
    ctx = CheckContext(material_lists=[material], task_sheets=[task])
    assert _run_rule("drawing-ref", ctx) == []


def test_drawing_ref_not_found_reports():
    """关联得上的任务单（楼层编号在料单里）引用未知图号 → 报错。"""
    material = make_material([good_material_line()])
    task = make_task([good_task_line(glass_no="1-1", process_req="中空；图号：BLJG-999")])
    findings = _run_rule("drawing-ref", CheckContext(material_lists=[material], task_sheets=[task]))
    assert len(findings) == 1
    assert "BLJG-999" in findings[0].message
    assert "楼层编号 1-1" in findings[0].where
    assert findings[0].severity == "error"


def test_drawing_ref_unmatched_sheets_is_info():
    """scope=matched：任务单与料单关联不上（编号对不上）→ 单条 info，不逐图号报错。"""
    material = make_material([good_material_line()])
    task = make_task([good_task_line(glass_no="别的工程-05", process_req="图号：JG-YB-05")])
    findings = _run_rule("drawing-ref", CheckContext(material_lists=[material], task_sheets=[task]))
    assert [f.severity for f in findings] == ["info"]
    assert "关联不上" in findings[0].message


def test_drawing_ref_glassno_decor_stripped_for_matching():
    """楼层编号带「·1孔」「，直梯」修饰时剥掉再关联。"""
    material = make_material([good_material_line()])
    task = make_task([good_task_line(glass_no="1-1·1孔", process_req="图号：BLJG-001")])
    assert _run_rule("drawing-ref", CheckContext(material_lists=[material], task_sheets=[task])) == []


def test_drawing_ref_no_reference_no_findings():
    material = make_material([good_material_line()])
    task = make_task([good_task_line(process_req="中空合片")])
    assert _run_rule("drawing-ref", CheckContext(material_lists=[material], task_sheets=[task])) == []


def test_drawing_ref_refs_but_no_material_is_info():
    task = make_task([good_task_line(process_req="图号：BLJG-001")])
    findings = _run_rule("drawing-ref", CheckContext(task_sheets=[task]))
    assert [f.severity for f in findings] == ["info"]
    assert "料单未提供" in findings[0].message


# ------------------------------------------------------------------ 10 qty-reconcile

def test_qty_reconcile_pass():
    assert _run_rule("qty-reconcile", full_pass_context()) == []


def test_qty_reconcile_mismatch_is_warning():
    material = make_material([good_material_line(qty=10)])
    task = make_task([good_task_line(qty=8)])
    findings = _run_rule("qty-reconcile", CheckContext(material_lists=[material], task_sheets=[task]))
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "warning"
    assert f.expected == "10" and f.actual == "8"
    assert f.message == "片数对不上：料单合计 10 片，关联任务单合计 8 片"   # 2026-12-02 不再接「分批下单…属正常」


def test_qty_reconcile_one_side_missing_is_info():
    material = make_material([good_material_line()])
    findings = _run_rule("qty-reconcile", CheckContext(material_lists=[material]))
    assert [f.severity for f in findings] == ["info"]


# ------------------------------------------------------------------ 引擎整体

def test_run_checks_all_pass():
    report = run_checks(full_pass_context(), CFG)
    # 「对不上的」一条都没有；剩下的只有 info 级的「这一项没核成」
    # （夹具的合同带一行按米计费的附加行，料单按片记，核不了——2026-09-15 起如实说）。
    assert [f for f in report.findings if f.severity != "info"] == []
    assert report.passed is True
    assert report.checked_rules == list(RULES)
    assert "条规则" in report.summary and f"核对 {len(RULES)} 条" in report.summary


def test_run_checks_carries_tallies():
    """报告要能说「比了多少项」——零条发现与一项都没比必须分得开（2026-09-15）。"""
    report = run_checks(full_pass_context(), CFG)
    by_rule = {t.rule_id: t for t in report.tallies}
    assert by_rule["area-formula"].compared > 0, "面积规则逐行比过，必须报出条数"
    assert by_rule["contract-vs-material"].compared > 0
    assert by_rule["contract-vs-material"].unit == "个价档"


def test_run_checks_counts_and_passed_flag():
    ctx = full_pass_context()
    ctx.task_sheets[0].lines[0].area_m2 = 2.50   # 任务单单件面积错 → error（不影响合同对账）
    ctx.task_sheets[0].lines[0].qty = 1          # 片数 5 vs 4 → warning
    report = run_checks(ctx, CFG)
    assert report.passed is False
    errors = [f for f in report.findings if f.severity == "error"]
    warnings = [f for f in report.findings if f.severity == "warning"]
    assert len(errors) == 1 and errors[0].rule_id == "area-formula"
    assert len(warnings) == 1 and warnings[0].rule_id == "qty-reconcile"
    assert "1 处错误" in report.summary and "1 处提醒" in report.summary


def test_run_checks_missing_contract_info_does_not_fail():
    ctx = full_pass_context()
    ctx.contract = None
    report = run_checks(ctx, CFG)
    assert report.passed is True    # info 不拦截
    infos = [f for f in report.findings if f.severity == "info"]
    assert len(infos) == 1
    assert infos[0].rule_id == "contract-vs-material"
    assert "未提供" in infos[0].message
    assert "1 处说明" in report.summary


def test_run_checks_disabled_rule_skipped():
    cfg = copy.deepcopy(CFG)
    cfg["rules"]["qty-reconcile"]["enabled"] = False
    material = make_material([good_material_line(qty=10)])
    task = make_task([good_task_line(qty=8)],
                     flow=["切割", "包装"], remark="切割：见图纸\n包装：木箱包装")
    report = run_checks(CheckContext(material_lists=[material], task_sheets=[task]), cfg)
    assert "qty-reconcile" not in report.checked_rules
    assert all(f.rule_id != "qty-reconcile" for f in report.findings)


def test_run_checks_orders_findings_by_the_registry():
    """发现的先后 = 规则注册表的先后。

    原先这条叫 `..._rescale_gate_findings_come_first`，靠「复尺闸门置顶」来验。
    那条规则 2026-09-15 按用户要求删了，但**排序这件事本身仍要锁住**——
    删规则时顺手把它一起删掉，就等于悄悄丢了一条覆盖。
    """
    from bll.check.rules import RULES

    ctx = full_pass_context()
    ctx.material_lists[0].sheets[0].lines[0].piece_area_m2 = 9.99   # area-formula 报 error
    ctx.task_sheets[0].lines[0].perimeter_m = 9.99          # perimeter-formula 报 error
    report = run_checks(ctx, CFG)
    order = list(RULES)
    seen = [order.index(f.rule_id) for f in report.findings if f.rule_id in order]
    assert seen == sorted(seen), [f.rule_id for f in report.findings]
    assert report.passed is False


def test_run_checks_default_config_from_yaml():
    # rules_cfg=None 时现读 load_check_rules()（回落 example.yaml），应可正常跑通
    report = run_checks(CheckContext())
    assert report.passed is True
    assert set(report.checked_rules) == set(RULES)
    assert all(f.severity == "info" for f in report.findings)


# ------------------------------------------------------------------ material-dup：箱号（2026-11-29）

def _boxed(no: str, box: str, w: float = 1713, h: float = 1163, *, qty: int = 16) -> MaterialLine:
    """照「单据格式」读出来的一行：箱号记在备注里（`format_sheet.BOX_MARK`）。"""
    from bll.parsers.format_sheet import BOX_MARK

    remark = "层一R：2239；弓高：162.6" + (f"；{BOX_MARK}{box}" if box else "")
    return MaterialLine(glass_no=no, width_mm=w, height_mm=h, qty=qty, remark=remark)


def test_material_dup_rows_in_different_boxes_are_not_a_dup():
    """南玻那种一箱一行的加工单：同一个标签、同一个尺寸在几个箱里各一行，不提醒；计数说明里说一句。"""
    ml = _two_sheets([_boxed("BL-W1-C01", "2608110998"), _boxed("BL-W1-C01", "2608110999"),
                      _boxed("BL-W1-A01", "2608111032", 1712, 2968, qty=4)], [])
    ctx = CheckContext(material_lists=[ml])
    assert _run_rule("material-dup", ctx) == []
    t = ctx.tally["material-dup"]
    assert t["compared"] == 2
    assert t["note"] == "1 个编号按箱分了几行、箱号不同，不算写重"


def test_material_dup_the_same_box_twice_is_still_flagged_and_names_the_box():
    """箱号也一样的两行才是写重了：照旧提醒，把箱号印出来；另一箱那一行不算在里面。"""
    ml = _two_sheets([_boxed("BL-W1-C01", "2608110998"), _boxed("BL-W1-C01", "２６０８１１０９９８"),
                      _boxed("BL-W1-C01", "2608110999")], [])
    ctx = CheckContext(material_lists=[ml])
    out = _run_rule("material-dup", ctx)
    assert len(out) == 1
    assert out[0].message.startswith("玻璃编号「BL-W1-C01」（1713×1163，箱号 2608110998）在这份料单里出现了 2 次")
    assert "多出来的这 16 片" in out[0].message


def test_material_dup_a_row_without_a_box_number_keeps_the_old_reminder():
    """有一行没写箱号就分不出是不是另一箱：整组照旧提醒，不印箱号、也不说按箱分了。"""
    ml = _two_sheets([_boxed("BL-W1-C01", "2608110998"), _boxed("BL-W1-C01", "")], [])
    ctx = CheckContext(material_lists=[ml])
    out = _run_rule("material-dup", ctx)
    assert len(out) == 1 and "箱号" not in out[0].message
    assert out[0].message.startswith("玻璃编号「BL-W1-C01」（1713×1163）在这份料单里出现了 2 次")
    assert ctx.tally["material-dup"]["note"] == ""
