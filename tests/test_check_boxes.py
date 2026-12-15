"""按「核对框」核对（bll/check/from_files.py + cross_box.py）。2026-09-11 用户改核对页逻辑。

用户原话：「把文件拖进核对框1、核对框2进行自动核对……这部分最好少用 ai 辅助，能用模块用模块」。

锁的是这几条，每一条都踩过或差点踩到：
- **不落库**：按框核对只读文件，连 db 都不 import——这条一破，核对页就会往库里灌临时单
  （CLAUDE.md 记的 340 张空壳单是同类事故）。
- **刷屏闸门**：料单（194 片）对全厂导出的任务单（2880 片）会有 700 多个编号对不上，
  逐条列会把真正有用的「尺寸对不上」埋掉（同 rules.py 记着的 471 条误报）。
  多了就收成一条，但**必须如实给总数**。
- **容差来自 YAML**：料单带小数、ERP 取整，差不到 1mm 是取整不是错；这个数字在
  config/check_rules.yaml，不在 Python 里（铁律 4）。缺参数就如实说「参数未配置」，不猜。
- **同一批玻璃两种写法只算一份**：带价料单 + 提料分单一起放，片数面积不许翻倍。
- **读不出就说读不出**：扫描件、图片那一框如实报「没参与比对」，绝不假装对过了（铁律 3）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check.cross_box import compare_boxes  # noqa: E402
from bll.check.from_files import Box, BoxFile, read_box, run_box_check  # noqa: E402
from schemas.order import (  # noqa: E402
    Contract,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)

SAMPLES = ROOT / "samples"

#: 测试自带的规则配置（不读现场 YAML，免得现场改了容差把用例带红）
CFG = {"rules": {
    "box-piece-diff": {"enabled": True, "severity": "error",
                       "size_tol_mm": 1, "max_report": 5},
    "box-config-diff": {"enabled": False, "severity": "warning", "max_report": 5},
    "box-total-diff": {"enabled": True, "severity": "warning", "area_tol_m2": 0.01},
    "box-drawing-diff": {"enabled": True, "severity": "warning", "max_report": 5},
    "box-head-diff": {"enabled": True, "severity": "warning"},
}}


def _ml(rows, *, project: str = "歇甲城", src: str = "料单.xls",
        has_price: bool = True) -> MaterialList:
    """rows: [(编号, 宽, 高, 数量, 配置, 加工图编号)]"""
    lines = [MaterialLine(seq=i + 1, glass_no=no, width_mm=w, height_mm=h, qty=q,
                          piece_area_m2=(w * h / 1e6 if w and h else None),
                          total_area_m2=(w * h / 1e6 * q if w and h and q else None),
                          product_config=cfg, drawing_no=dno)
             for i, (no, w, h, q, cfg, dno) in enumerate(rows)]
    return MaterialList(source_file=src, project_name=project, has_price=has_price,
                        sheets=[MaterialSheet(sheet_name="1-玻璃单", project_name=project,
                                              lines=lines)])


def _ts(rows, *, task_no="JX260814016.1", customer="山东冠鲁", project="歇甲城",
        product="6+12A+6中空") -> TaskSheet:
    lines = [TaskLine(seq=i + 1, glass_no=no, width_mm=w, height_mm=h, qty=q,
                      area_m2=(round(w * h / 1e6, 2) if w and h else None))
             for i, (no, w, h, q) in enumerate(rows)]
    return TaskSheet(source_file="任务单.pdf", task_no=task_no, customer=customer,
                     project_name=project, product_name=product, lines=lines)


def _box(label, *, mls=(), tss=(), contracts=(), files=1) -> Box:
    box = Box(label=label, material_lists=list(mls), task_sheets=list(tss),
              contracts=list(contracts))
    for i in range(files):
        box.files.append(BoxFile(path=f"{label}-{i}.xls", name=f"{label}-{i}.xls",
                                 read=True, note="（测试造的）"))
    return box


def _ids(findings) -> list[str]:
    return [f.rule_id for f in findings]


def _msgs(findings, rule_id: str) -> list[str]:
    return [f.message for f in findings
            if f.rule_id == rule_id and f.severity != "info"]


# ---------------------------------------------------------------- 逐片比对

def test_same_glass_on_both_sides_reports_nothing() -> None:
    """两边一模一样就是一条发现都不该有——比对的可信度全靠这条。"""
    rows = [("BL-101", 1736.0, 4653.0, 2, "6+12A+6", "BLJG-101")]
    a = _box("核对框 1", mls=[_ml(rows)])
    b = _box("核对框 2", mls=[_ml(rows, src="料单副本.xls")])
    findings, _checked = compare_boxes([a, b], CFG)
    assert not [f for f in findings if f.severity != "info"], \
        [f.message for f in findings]


def test_size_within_tolerance_is_not_a_difference() -> None:
    """料单写 4653.8、ERP 写 4654——取整不是错。容差在 YAML（铁律 4）。"""
    a = _box("核对框 1", mls=[_ml([("BL-101", 1736.0, 4653.8, 2, "6+12A+6", "")])])
    b = _box("核对框 2", tss=[_ts([("BL-101", 1736.0, 4654.0, 2)])])
    findings, _ = compare_boxes([a, b], CFG)
    assert not _msgs(findings, "box-piece-diff"), "1mm 以内的取整差被当成错了"


def test_size_beyond_tolerance_is_reported_with_both_raw_values() -> None:
    a = _box("核对框 1", mls=[_ml([("BL-101", 1736.0, 4653.0, 2, "6+12A+6", "")])])
    b = _box("核对框 2", tss=[_ts([("BL-101", 1736.0, 4753.0, 2)])])
    findings, _ = compare_boxes([a, b], CFG)
    said = "".join(_msgs(findings, "box-piece-diff"))
    assert "BL-101" in said and "4653" in said and "4753" in said, said


def test_quantity_difference_is_reported() -> None:
    a = _box("核对框 1", mls=[_ml([("BL-101", 1736.0, 4653.0, 2, "", "")])])
    b = _box("核对框 2", tss=[_ts([("BL-101", 1736.0, 4653.0, 5)])])
    said = "".join(_msgs(compare_boxes([a, b], CFG)[0], "box-piece-diff"))
    assert "数量对不上" in said and "2 片" in said and "5 片" in said, said


def test_a_few_missing_numbers_are_listed_one_by_one() -> None:
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", ""),
                                   ("BL-102", 1000.0, 2000.0, 1, "", "")])])
    b = _box("核对框 2", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")],
                                  src="少一行.xls")])
    said = _msgs(compare_boxes([a, b], CFG)[0], "box-piece-diff")
    assert any("BL-102" in s for s in said), said


def test_many_missing_numbers_collapse_into_one_honest_line() -> None:
    """全厂导出的任务单对一个工程的料单会差几百个编号——收成一条，但总数不许丢。

    逐条列的后果实测过：700 多条把「尺寸对不上」那几条彻底埋掉（同 471 条误报那次）。
    """
    many = [(f"XX-{i:03d}", 1000.0, 2000.0, 1, "", "") for i in range(40)]
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    b = _box("核对框 2", mls=[_ml(many, src="全厂.xls")])
    said = _msgs(compare_boxes([a, b], CFG)[0], "box-piece-diff")
    collapsed = [s for s in said if "40 个玻璃编号" in s]
    assert collapsed, said
    assert len(said) <= 4, f"没收住，列了 {len(said)} 条"
    assert "XX-000" in collapsed[0], "收成一条也要给例子"


def test_missing_tolerance_parameter_says_so_instead_of_guessing() -> None:
    """YAML 缺参数 → info「参数未配置」，**不猜默认值**（判据同 rules.py）。"""
    cfg = {"rules": {"box-piece-diff": {"enabled": True, "max_report": 5}}}
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    b = _box("核对框 2", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    findings, _ = compare_boxes([a, b], cfg)
    said = "".join(f.message for f in findings if f.rule_id == "box-piece-diff")
    assert "size_tol_mm" in said and "未配置" in said, said


def test_disabled_rule_does_not_run() -> None:
    cfg = {"rules": dict(CFG["rules"], **{"box-piece-diff": {"enabled": False}})}
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    b = _box("核对框 2", mls=[_ml([("BL-999", 1000.0, 2000.0, 1, "", "")])])
    findings, checked = compare_boxes([a, b], cfg)
    assert "box-piece-diff" not in checked
    assert "box-piece-diff" not in _ids(findings)


# ---------------------------------------------------------------- 合计 / 抬头 / 图号

def test_totals_are_compared() -> None:
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 3, "", "")])])
    b = _box("核对框 2", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")],
                                  src="另一份.xls")])
    said = "".join(_msgs(compare_boxes([a, b], CFG)[0], "box-total-diff"))
    assert "合计片数对不上" in said and "3 片" in said and "1 片" in said, said


def test_different_customers_are_flagged_before_anything_else() -> None:
    """拿错单子是最贵的错——客户名对不上必须说出来。"""
    a = _box("核对框 1", contracts=[Contract(customer="山东冠鲁", project_name="歇甲城")])
    b = _box("核对框 2", tss=[_ts([("BL-101", 1000.0, 2000.0, 1)],
                                  customer="河北金昌达", project="歇甲城")])
    said = "".join(_msgs(compare_boxes([a, b], CFG)[0], "box-head-diff"))
    assert "客户对不上" in said and "山东冠鲁" in said and "河北金昌达" in said, said


def test_head_check_no_longer_compares_contract_numbers() -> None:
    """2026-10-23 用户「合同号和任务单号都弃用，只用订单号」：纸面合同号不读，抬头那一条也就不比它——
    两份合同只要客户、项目、供方一致就不报抬头对不上，报告里「核过 / 只有一边写了」也不再出现「合同号」。"""
    a = _box("核对框 1", contracts=[Contract(customer="山东冠鲁", project_name="歇甲城", supplier="锦绣")])
    b = _box("核对框 2", contracts=[Contract(customer="山东冠鲁", project_name="歇甲城", supplier="锦绣",
                                             source_file="新版.xls")])
    findings, _checked = compare_boxes([a, b], CFG)
    assert not _msgs(findings, "box-head-diff")
    assert not any("合同号" in f.message for f in findings), [f.message for f in findings]


def test_task_sheets_are_named_by_order_number_and_page() -> None:
    """任务单号不再当号上屏：跨框发现里写的是「生产任务单 <订单号>（第 N 页）」，页码让双击直接停到那一页。"""
    ts = _ts([("BL-101", 1000.0, 2000.0, 1)], task_no="JX260814016.2")
    ts.page_no = 12
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2100.0, 1, "", "")])])
    b = _box("核对框 2", tss=[ts])
    findings, _checked = compare_boxes([a, b], CFG)
    hit = [f for f in findings if f.rule_id == "box-piece-diff" and f.severity != "info"]
    assert hit, [f.message for f in findings]
    assert "生产任务单 JX260814016（第 12 页）/楼层编号 BL-101" in hit[0].at_where, hit[0].at_where
    assert "JX260814016.2" not in hit[0].where and "JX260814016.2" not in hit[0].message


def test_truncated_project_name_is_not_a_difference() -> None:
    """ERP 的项目名字段过短会截断（schemas/order.py 的注），一边是另一边的开头不算差异。"""
    a = _box("核对框 1", contracts=[Contract(customer="山东冠鲁",
                                             project_name="昌平区北七家镇歇甲庄村A地块")])
    b = _box("核对框 2", tss=[_ts([("BL-101", 1000.0, 2000.0, 1)],
                                  customer="山东冠鲁", project="昌平区北七家镇")])
    assert not _msgs(compare_boxes([a, b], CFG)[0], "box-head-diff")


def test_drawing_numbers_are_compared_across_boxes() -> None:
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "BLJG-101")])])
    b = _box("核对框 2", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "BLJG-999")],
                                  src="另一份.xls")])
    said = "".join(_msgs(compare_boxes([a, b], CFG)[0], "box-drawing-diff"))
    assert "BLJG-101" in said and "BLJG-999" in said, said


def test_rules_the_template_turns_off_stay_off_when_the_section_is_missing() -> None:
    """升级机器的 check_rules.yaml 是装机那天铺的、没有新段（2026-10-14 查缺补漏）：模板里写着关的
    box-drawing-diff / box-config-diff 没写时也算关——既不跑（不出那 45 条噪声），也不报进 checked。"""
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "6+12A+6", "BLJG-101")])])
    b = _box("核对框 2", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "6+12A+6钢化", "BLJG-999")],
                                  src="另一份.xls")])
    bare = {"rules": {k: v for k, v in CFG["rules"].items()
                      if k not in ("box-drawing-diff", "box-config-diff")}}
    findings, checked = compare_boxes([a, b], bare)
    assert not _msgs(findings, "box-drawing-diff") and not _msgs(findings, "box-config-diff")
    assert "box-drawing-diff" not in checked and "box-config-diff" not in checked
    assert "box-piece-diff" in checked
    import yaml

    shipped = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    from bll.check import cross_box

    for rid, on in cross_box._DEFAULT_ENABLED.items():
        assert shipped["rules"][rid]["enabled"] is on, rid


def test_config_diff_is_off_by_default_in_the_shipped_config() -> None:
    """料单写客户写法、任务单写厂内规范式，默认开会刷屏——模板里必须是关的。"""
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(
        encoding="utf-8"))
    assert cfg["rules"]["box-config-diff"]["enabled"] is False


# ---------------------------------------------------------------- 缺件与空框

def test_one_box_only_says_there_is_nothing_to_compare_against() -> None:
    """只有一个框有东西时**不许报「通过」**——没得比和对上了是两回事（铁律 3）。"""
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    b = Box(label="核对框 2")
    findings, _ = compare_boxes([a, b], CFG)
    said = "".join(f.message for f in findings)
    assert "没得比" in said, said


def test_unreadable_box_is_reported_as_not_participating() -> None:
    """整框都是扫描件时如实说这一框没参与，别让人把「没发现」当成「对上了」。"""
    a = _box("核对框 1", mls=[_ml([("BL-101", 1000.0, 2000.0, 1, "", "")])])
    b = Box(label="核对框 2", files=[BoxFile(path="扫描件.pdf", name="扫描件.pdf",
                                             fmt="pdf_scan", read=False,
                                             note="扫描件读不出")])
    said = "".join(f.message for f in compare_boxes([a, b], CFG)[0])
    assert "核对框 2" in said and "没参与比对" in said, said


def test_two_views_of_one_batch_in_one_box_are_not_counted_twice() -> None:
    """带价料单 + 提料分单放同一个框：同一批玻璃两种写法，片数不许翻倍。

    去重函数与 `from_db` 共用一份（`dedupe_material_views`）——`read_box` 末尾调的就是它。
    """
    from bll.check.from_db import dedupe_material_views

    rows = [("BL-101", 1000.0, 2000.0, 3, "6+12A+6", "")]
    box = Box(label="核对框 1", material_lists=[
        _ml(rows, src="带价料单.xls", has_price=True),
        _ml(rows, src="提料分单.xls", has_price=False)])
    box.material_lists, box.dropped_views = dedupe_material_views(box.material_lists)
    assert box.dropped_views == 1 and len(box.material_lists) == 1
    assert box.material_lists[0].has_price, "该留带价版（它是原始版本）"
    assert "只算一份" in box.summary_text() or not box.files


def test_read_box_dedupes_the_two_views() -> None:
    """口径写在 read_box 里，别让调用方各自记得去重。"""
    src = (ROOT / "bll" / "check" / "from_files.py").read_text(encoding="utf-8")
    assert "dedupe_material_views" in src
    assert src.count("dedupe_material_views") >= 3, "read_box 与 run_box_check 都要去重"


# ---------------------------------------------------------------- 不落库 / 不叫 AI

def test_box_check_never_touches_the_database() -> None:
    """按框核对只读文件。**一个字节都不写**——写了就会在库里留下临时单。"""
    src = (ROOT / "bll" / "check" / "from_files.py").read_text(encoding="utf-8")
    for banned in ("from bll.store import db", "db.connect(", "stores.save_",
                   "register_file", "archive_file"):
        assert banned not in src, f"from_files.py 里出现了写库/归档的调用：{banned}"


def test_box_check_never_calls_a_model() -> None:
    """用户：「这部分最好少用 ai 辅助，能用模块用模块」。电子文字这里是零 AI。

    2026-09-23 起**唯一的例外**是扫描件与图片（用户「不能因为给的是 pdf 或者 png 文件就不读
    其中文字了……至于是图还是文字，都要读」）：`from_files._transcribe` / `_recognize_table`
    借格式页那条路让视觉模型抄字。所以这条用例改成：模块顶层不许 import 模型那一层，
    模型相关的 import 只许出现在那两个函数体里（缩进的）；`cross_box` 仍然一字不许碰。
    2026-12-15 第二个例外：客户 Excel 的表头经 `bll/formats/column_map` 认（用户「宽和高的这些表头……模型一定是读的明白
    语义的」），也只许在函数体里 import。
    """
    import re

    src = (ROOT / "bll" / "check" / "from_files.py").read_text(encoding="utf-8")
    for banned in ("llm_client", "bll.ai.", "qwen"):
        assert banned not in src, f"from_files.py 里出现了模型调用：{banned}"
    top_level = [ln for ln in src.splitlines() if re.match(r"^(from|import)\s", ln)]
    assert not any("ai_convert" in ln or "scan_material" in ln or "formats.content" in ln
                   for ln in top_level), top_level
    inside = re.findall(r"^\s+from bll\.(formats\.ai_convert|parsers\.scan_material) import",
                        src, re.M)
    assert inside, "扫描件抄录那条路应该存在，且只在函数体里 import"
    assert not any("column_map" in ln for ln in top_level), top_level
    src = (ROOT / "bll" / "check" / "cross_box.py").read_text(encoding="utf-8")
    for banned in ("llm_client", "bll.ai.", "vision", "qwen", "ai_convert", "scan_material"):
        assert banned not in src, f"cross_box.py 里出现了模型调用：{banned}"


def test_cross_box_rules_have_chinese_names() -> None:
    """铁律 6：界面上给人看的是中文名，不是 box-piece-diff 这种 id。"""
    from bll.check.cross_box import RULE_IDS
    from bll.check.rules import rule_title

    for rid in RULE_IDS:
        assert rule_title(rid) != rid, f"{rid} 没有中文名"


def test_shipped_config_declares_every_cross_box_rule() -> None:
    """规则参数全在 YAML（铁律 4）——模板里漏一条，现场跑起来就是「参数未配置」。"""
    import yaml

    from bll.check.cross_box import RULE_IDS

    cfg = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(
        encoding="utf-8"))
    for rid in RULE_IDS:
        assert rid in cfg["rules"], f"config/check_rules.example.yaml 缺 {rid}"


# ---------------------------------------------------------------- 真实样例（没有就跳过）

MATERIAL = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"
SCAN = SAMPLES / "26.8.17山东冠鲁回传合同.pdf"
DXF = SAMPLES / "玻璃编号图.dxf"


@pytest.mark.skipif(not MATERIAL.is_file(), reason="samples/ 不在本机")
def test_read_box_recognises_a_material_list() -> None:
    box = read_box([str(MATERIAL)], label="核对框 1")
    assert len(box.material_lists) == 1
    assert box.files[0].doc_kind == "material_list" and box.files[0].read
    assert "料单" in box.summary_text()


@pytest.mark.skipif(not CONTRACT.is_file(), reason="samples/ 不在本机")
def test_read_box_recognises_a_contract_by_content_not_by_filename() -> None:
    """那份合同的文件名里一个「合同」都没有——判据只能看内容（同 importer 的判据）。"""
    assert "合同" not in CONTRACT.name
    box = read_box([str(CONTRACT)], label="核对框 2")
    assert len(box.contracts) == 1 and box.files[0].doc_kind == "contract"


@pytest.mark.skipif(not SCAN.is_file(), reason="samples/ 不在本机")
def test_scanned_pdf_is_reported_as_unreadable_not_guessed(monkeypatch) -> None:
    """扫描件 2026-09-23 起先让视觉模型抄字；模型抄不出（这里打桩成没成）就如实说没读，
    且**不能说「已登记档案」**——按框核对一个字节都没写，那句是假话。
    （2026-09-23 第一次跑时这条真打了模型：本机 llm.yaml 是真配置，`conftest` 从此把模型
    钉成 mock；这里再打一道桩，别让一条判扫描件的用例去等四分钟的真模型。）"""
    from bll.check import from_files as ff

    monkeypatch.setattr(ff, "_transcribe", lambda path: ("", "", "模型服务没配"))
    box = read_box([str(SCAN)], label="核对框 2")
    note = box.files[0].note
    assert box.files[0].fmt == "pdf_scan"
    assert not box.files[0].read and not box.has_content()
    # 原因照说；「让视觉模型抄录也没成」这层过程说法 2026-10-15 删了（界面上不说 AI 怎么干的活）
    assert "没读出内容" in note and "模型服务没配" in note and "视觉模型" not in note
    assert "只登记了档案" not in note, note


@pytest.mark.skipif(not DXF.is_file(), reason="samples/ 不在本机")
def test_cad_is_turned_into_text_before_comparing() -> None:
    """用户：「如果有图片或者cad，最好能先提取其中信息、转成文本形式再进行核对」。"""
    box = read_box([str(DXF)], label="核对框 2")
    assert box.drawings and box.drawings[0].readable
    assert box.drawings[0].texts, "DXF 里的文字没读出来"
    assert box.has_content()


def test_rules_that_never_ran_are_not_reported_as_checked() -> None:
    """只有一个框读出内容时，那 5 条跨框规则**一条都没跑过**，不许报进 checked。

    2026-09-16 用户报「什么都不放会出现两框逐片对账」。查实：`checked` 是照
    「YAML 里开着的」算出来的，与跑没跑无关，于是核对报告第一节写着
    「另有 3 条规则跑完没报问题：两框逐片对账、两框合计对账、两框抬头对不对得上」，
    而第三节同时写着「框与框之间没得比」——第一节那句是假话。
    判据同 `generic_diff.compare_tables`（回报这一趟真正评过的规则 id）。
    """
    a = _box("核对框 1", mls=[_ml([("BL-1", 1000, 2000, 2, "6+12A+6", "T6-01")])])
    findings, checked = compare_boxes([a], CFG)
    assert checked == [], checked
    assert [f.rule_id for f in findings] == ["box-nothing-to-compare"]

    # 一个框都没有内容时同理（框里放的全是扫描件、图片）
    blind = Box(label="核对框 2")
    blind.files.append(BoxFile(path="扫描件.pdf", name="扫描件.pdf", read=False,
                               note="（测试造的）"))
    assert compare_boxes([a, blind], CFG)[1] == []

    # 真比过的那一趟照旧报（这条是上面那条的反面，缺了就会被「一律返回空」骗过去）
    b = _box("核对框 2", mls=[_ml([("BL-1", 1000, 2000, 2, "6+12A+6", "T6-01")])])
    assert "box-piece-diff" in compare_boxes([a, b], CFG)[1]


@pytest.mark.skipif(not (MATERIAL.is_file() and CONTRACT.is_file()),
                    reason="samples/ 不在本机")
def test_run_box_check_also_runs_the_existing_rules() -> None:
    """现有十一条规则一条都不重写，照跑（合同对料单那条就在里面）。"""
    a = read_box([str(MATERIAL)], label="核对框 1")
    b = read_box([str(CONTRACT)], label="核对框 2")
    report = run_box_check([a, b])
    assert "contract-vs-material" in report.checked_rules
    assert "box-piece-diff" in report.checked_rules
    assert report.summary


# ---------------------------------------------------------------- 按内容判档（2026-09-17）

@pytest.mark.skipif(not (MATERIAL.is_file() and CONTRACT.is_file() and DXF.is_file()),
                    reason="samples/ 不在本机")
def test_the_box_judges_by_content_not_by_the_file_name(tmp_path) -> None:
    """改了名、去掉后缀的真文件照样认得出（2026-09-17 拍板，与格式页同一套判据）。

    要紧的不是手工改名，是**云端取回的文件按 oss_key 命名、天然可能没有原后缀**
    ——核对框菜单第一条就是「从这一单的文件里选（含云端）」。原先这里走
    `registry.detect_format` + `path.suffix` 兜底，那条路上这四份全部读不出来，
    界面只说一句「认不出这是什么格式」，人以为文件坏了。
    """
    import shutil

    cases = [(MATERIAL, "没有后缀", "material_list"),
             (CONTRACT, "改名.txt", "contract"),
             (DXF, "图.bin", "drawing")]
    for src, name, want in cases:
        dst = tmp_path / name
        shutil.copy(src, dst)
        box = read_box([str(dst)], label="核对框 1")
        got = box.files[0]
        assert got.doc_kind == want, f"{name} 判成了 {got.doc_kind}：{got.note}"
        assert got.read, f"{name} 判得出却读不出来：{got.note}"


def test_a_text_file_renamed_to_xls_is_not_forced_into_excel(tmp_path) -> None:
    """反过来也要守住：名字叫 .xls 的纯文本**不许**被当成 Excel 硬解。

    硬解出来的是假数据，比读不出糟得多（铁律 3）。
    """
    p = tmp_path / "其实是文本.xls"
    p.write_text("这是一段说明文字，不是表格。\n第二行。\n", encoding="utf-8")
    box = read_box([str(p)], label="核对框 1")
    got = box.files[0]
    assert got.fmt == "text" and got.doc_kind == "text"
    assert not box.material_lists and not box.contracts and not box.tables


def test_a_csv_with_a_title_row_is_still_a_table(tmp_path) -> None:
    """抬头独占一行的 CSV 仍然是表（2026-09-17）。

    `csv.Sniffer` 对这种文件当场「Could not determine delimiter」，整份判成纯文本
    ——明细一行都进不了比对，而真实导出的表**几乎都带抬头**。
    """
    p = tmp_path / "带抬头.csv"
    p.write_text("某某项目玻璃清单\n编号,宽度,高度,片数\nA-1,1000,2000,2\nA-2,900,1800,3\n",
                 encoding="utf-8-sig")
    box = read_box([str(p)], label="核对框 1")
    assert box.tables, box.files[0].note
    assert box.files[0].doc_kind == "table"
