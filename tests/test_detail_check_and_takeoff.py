"""加工详图进核对与整理（2026-11-09 天津武清区示范区）：用户「把图纸放进核对框1，excel 放进核对框2」没法核对，
「往后需要直接根据图纸出表」。

- 料单读法：「弯钢半径」那一列（写成 R1578）认成半径；「合计」下面那几片没写尺寸的（S 弧）照样是料单行；
- 核对：图纸上按编号表读出的每一片进逐片比对，宽高、弯钢半径、数量都比；异形片几条竖边哪条都认；
  料单一个加工图编号都没写时，图上的图号不逐个报「料单里没有」；
- 整理：「玻璃尺寸表（加工图）」出员工那张表——配置按厚度 / 同一排认、弯玻璃写「弯钢化」、S 弧单列、面积公式带值。
"""
from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from tests import detail_drawings as dd

INS = "12钢化Low-e+12Ar+12钢化+12Ar+12钢化（双中空全超白玻璃)"
LAM = "8钢化+1.52Pvb+8钢化（夹层镀膜玻璃）"


def _drawing(tmp_path: Path, *, with_s_arc: bool = True, configs: bool = True, label_no: str = "") -> str:
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃1", 3031, 3592, thick=60.0)
    dd.detail(msp, 6000, 0, "栏杆玻璃28", 1878.4, 1000, curve=(1400.0, 1878.4, 18.0))
    dd.detail(msp, 12000, 0, "栏杆玻璃11", 1140, 1142.91, outline=[(0, -437), (1140, 0), (1140, 1142.91), (0, 704)],
              v_dims=[1141.19, 1142.91])
    if with_s_arc:
        dd.detail(msp, 18000, 0, "栏杆-05", 1453.36, 1315)
        dd.arc_dim(msp, (18300.0, 800.0), (19027.0, 790.0), "弧长728、半径8885.9")
        dd.arc_dim(msp, (19027.0, 790.0), (19753.4, 800.0), "弧长728、半径5619.1")
    if configs:
        # 节点图上写着的两套配置（各自摆在别处，按厚度认）
        msp.add_text(INS, dxfattribs={"height": 40}).set_placement((-5000, 50000))
        msp.add_text(LAM, dxfattribs={"height": 40}).set_placement((-5000, 60000))
    if label_no:
        msp.add_text(f"图号：{label_no}", dxfattribs={"height": 40}).set_placement((-5000, 70000))
    return dd.save(doc, tmp_path / "加工图.dxf")


def _sheet(tmp_path: Path, rows: list[tuple], name: str = "尺寸表.xlsx", s_rows: list[tuple] = ()) -> str:
    """员工那张表的样子：配置 | 编号 | 弯钢半径 | 宽（弧长） | 高 | 数量 | 面积，合计，合计下面再列 S 弧（尺寸空着）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "加工图"
    ws.append(["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积"])
    for r in rows:
        ws.append(list(r))
    ws.append(["合计", None, None, None, None, sum(r[5] for r in rows), None])
    for r in s_rows:
        ws.append(list(r))
    out = tmp_path / name
    wb.save(str(out))
    return str(out)


def _good_rows():
    return [(INS, "立面玻璃1", None, 3031, 3592, 1, 10.887352),
            ("8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）", "栏杆玻璃28", "R1400", 1878.4, 1000, 1, 1.8784),
            (LAM, "栏杆玻璃11；异形", None, 1140, 1141.2, 1, 1.300968)]


# ---------------------------------------------------------------- 料单读法

def test_bending_radius_column_and_size_less_rows_below_the_total_are_read(tmp_path):
    from tests.probes_column_map import read as parse_material_list

    path = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    # 没写宽高的行只给核对用（2026-11-09 复核约定 A：`with_unsized=True` 只有核对框这么读），缺省读法不收
    plain = parse_material_list(path)
    assert "栏杆-05" not in {ln.glass_no for s in plain.sheets for ln in s.lines}
    ml = parse_material_list(path, with_unsized=True)
    lines = {ln.glass_no: ln for s in ml.sheets for ln in s.lines}
    assert lines["栏杆玻璃28"].radius_mm == pytest.approx(1400)
    assert lines["立面玻璃1"].radius_mm is None
    s = lines["栏杆-05"]
    assert (s.width_mm, s.height_mm, s.qty) == (None, None, 1)
    assert s.product_config.endswith("S弧")
    assert ml.warnings == []          # 没写尺寸的那一行不算「公式没缓存值」、也不进面积对账


def test_size_less_rows_that_are_not_pieces_are_not_taken(tmp_path):
    from tests.probes_column_map import read as parse_material_list

    path = _sheet(tmp_path, _good_rows(), s_rows=[("备注", "单价另议", None, None, None, 1, None),
                                                  (None, "运费共计", None, None, None, 1, None)])
    nos = {ln.glass_no for s in parse_material_list(path, with_unsized=True).sheets for ln in s.lines}
    assert nos == {"立面玻璃1", "栏杆玻璃28", "栏杆玻璃11；异形"}


def test_contract_rows_stay_untouched_by_the_size_less_rows(tmp_path):
    """`PieceTable.rows`（合同、价档、单据渲染读它）不收没写尺寸的那几行，只进 `SheetRead.unsized`。"""
    from bll.formats import column_map
    from bll.formats.table_rows import piece_table
    from tests.probes_column_map import answer

    path = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    sr = column_map.read_material(path, ask=answer, ask_rows=answer, tiers=True).reads[0]
    assert [r.glass_no for r in piece_table(sr).rows] == ["立面玻璃1", "栏杆玻璃28", "栏杆玻璃11；异形"]
    assert [u[0].glass_no for u in sr.unsized] == ["栏杆-05"]


# ---------------------------------------------------------------- 核对

def _report(box1, box2) -> tuple:
    from bll.check import from_files, orchestrate

    run = orchestrate.run_boxes([("核对框 1", box1), ("核对框 2", box2)], use_ai=False)
    assert not run.error, run.error
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    return run, text


def test_drawing_in_box_1_checks_piece_by_piece_against_the_size_table(tmp_path):
    dxf = _drawing(tmp_path)
    xlsx = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    run, text = _report([dxf], [xlsx])
    assert "没发现问题" in text, text
    # S 弧（栏杆-05）两边都没写宽高：不报，也不算进「对上了：逐片尺寸数量」（2026-11-09 复核约定 C）
    assert "逐片尺寸数量 3 个" in text, text
    note = run.boxes[0].files[0].note
    assert "按编号表读出 4 片加工详图" in note


def test_a_wrong_width_and_a_wrong_radius_are_reported(tmp_path):
    dxf = _drawing(tmp_path, with_s_arc=False)
    rows = _good_rows()
    rows[0] = (INS, "立面玻璃1", None, 3051, 3592, 1, None)
    rows[1] = ("8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）", "栏杆玻璃28", "R1450", 1878.4, 1000, 1, None)
    _run, text = _report([dxf], [_sheet(tmp_path, rows)])
    assert "玻璃编号「立面玻璃1」尺寸对不上" in text, text
    assert "玻璃编号「栏杆玻璃28」弯钢半径对不上" in text, text


def test_a_shaped_piece_matches_either_vertical_edge(tmp_path):
    # 平行四边形栏板：员工写了左边那条 1141.2，图上最长的是 1142.9——两条都认
    dxf = _drawing(tmp_path, with_s_arc=False)
    _run, text = _report([dxf], [_sheet(tmp_path, _good_rows())])
    assert "栏杆玻璃11" not in text.split("其余")[0], text


def test_several_drawings_in_box_1(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    d1 = _drawing(a, with_s_arc=False)
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86)
    d2 = dd.save(doc, b / "1F.dxf")
    rows = _good_rows() + [(LAM, "1F玻璃-1A", None, 2154, 2711.9, 1, None)]
    run, text = _report([d1, d2], [_sheet(tmp_path, rows)])
    assert len(run.boxes[0].files) == 2
    assert "没发现问题" in text, text


def test_drawing_numbers_are_not_reported_when_the_table_has_no_drawing_number_column(tmp_path):
    dxf = _drawing(tmp_path, with_s_arc=False, label_no="WS3-106")
    _run, text = _report([dxf], [_sheet(tmp_path, _good_rows())])
    assert "料单的加工图编号里却没有这一号" not in text, text
    # 「没核」那一行说清图号没得比（2026-11-09 复核 checkui-5 起说「没读出」，不替原件说「没写」）
    assert "加工图编号" in text.split("其余")[-1], text


# ---------------------------------------------------------------- 整理：玻璃尺寸表

def test_detail_takeoff_writes_the_employee_table(tmp_path, monkeypatch):
    import bll.company as company
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    monkeypatch.setattr(company, "statement_min_area", lambda prof=None: 0.5)
    dxf = _drawing(tmp_path)
    out, said = export_detail_takeoff_xlsx(dxf, out_path=tmp_path / "表.xlsx")
    assert out, said
    # 结果只说一句（2026-11-09 复核 takeoff-5）：几片 S 弧只写进说明页与合计行备注
    assert said == "共 4 种编号 4 块（1 份图纸）。"
    wb = openpyxl.load_workbook(out)
    info = {wb["说明"].cell(r, 1).value: wb["说明"].cell(r, 2).value for r in range(1, wb["说明"].max_row + 1)}
    assert "1 片 S弧" in info["加工图.dxf"]
    ws = wb.worksheets[0]
    # 栏杆玻璃11 是异形、左右两条竖边不一样长：这一张表的高分成高1、高2 两列（2026-11-24 用户：「异形玻璃的宽高不能只显示一个」）
    assert [c.value for c in ws[1]] == ["配置", "编号", "弯钢半径", "宽（弧长）", "高1", "高2", "数量", "面积", "备注"]
    rows = {ws.cell(r, 2).value: [ws.cell(r, c).value for c in range(1, 10)] for r in range(2, ws.max_row + 1)
            if ws.cell(r, 2).value}
    merged_cfg = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_col == 1 and rng.max_col == 1:
            for r in range(rng.min_row, rng.max_row + 1):
                merged_cfg[ws.cell(r, 2).value] = ws.cell(rng.min_row, 1).value

    def cfg(no):
        return rows[no][0] or merged_cfg.get(no)

    assert cfg("立面玻璃1") == INS                                 # 剖面厚度 60 = 12+12+12+12+12
    assert cfg("栏杆玻璃28") == "8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）"     # 18 ≈ 17.52，弯的写「弯钢化」
    assert rows["栏杆玻璃28"][2:6] == ["R1400", 1878.4, 1000, None]       # 矩形只填高1
    assert cfg("栏杆玻璃11/异形") == LAM
    # 高照图上印的数（2026-11-09 复核 takeoff-1）：这份合成图的标注样式是缺省的那一种，印「1142.91」，不再取一位小数；
    # 两条竖边从左到右各一格，最大的那个就是原先那一个高
    assert rows["栏杆玻璃11/异形"][4:6] == [1141.19, 1142.91]
    assert "1141.2" in (rows["栏杆玻璃11/异形"][8] or "")
    assert cfg("栏杆-05").endswith("S弧")
    assert rows["栏杆-05"][2:6] == [None, None, None, None]
    assert "弧长728" in rows["栏杆-05"][8] and "高 1315" in rows["栏杆-05"][8]
    # 面积取高1、高2 里大的那个（面积一个数不变）
    assert rows["立面玻璃1"][7] == f"=MAX(D{_row_of(ws, '立面玻璃1')}*MAX(E{_row_of(ws, '立面玻璃1')}:F{_row_of(ws, '立面玻璃1')})/1000000,0.5)*G{_row_of(ws, '立面玻璃1')}"
    cached = openpyxl.load_workbook(out, data_only=True).worksheets[0]
    vals = {cached.cell(r, 2).value: cached.cell(r, 8).value for r in range(2, cached.max_row + 1)}
    assert vals["立面玻璃1"] == pytest.approx(3031 * 3592 / 1e6)
    odd = rows["栏杆玻璃11/异形"]
    assert vals["栏杆玻璃11/异形"] == pytest.approx(max(odd[3] * max(odd[4:6]) / 1e6, 0.5) * odd[6])
    total_row = next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value == "合计")
    assert ws.cell(total_row, 7).value.startswith("=SUM(G2:")
    # S 弧照员工的样子排在合计下面、不算在合计里（2026-11-09 复核 takeoff-4）
    assert cached.cell(total_row, 7).value == 3
    s_row = next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 2).value == "栏杆-05")
    assert s_row > total_row
    assert "S弧" in (ws.cell(total_row, 9).value or "")
    assert "说明" in wb.sheetnames
    assert "宽1、宽2…、高1、高2…" in info


def _row_of(ws, no: str) -> int:
    return next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 2).value == no)


def test_a_table_with_only_rectangles_keeps_one_width_and_one_height(tmp_path, monkeypatch):
    """一片都不用分的表：表头、公式与原先逐字一样（2026-11-24）。"""
    import bll.company as company
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    monkeypatch.setattr(company, "statement_min_area", lambda prof=None: 0.5)
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃1", 3031, 3592, thick=60.0)
    msp.add_text(INS, dxfattribs={"height": 400}).set_placement((-8000, 3000))
    out, said = export_detail_takeoff_xlsx(dd.save(doc, tmp_path / "矩形.dxf"), out_path=tmp_path / "t.xlsx")
    assert out, said
    wb = openpyxl.load_workbook(out)
    ws = wb.worksheets[0]
    assert [c.value for c in ws[1]] == ["配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积", "备注"]
    r = _row_of(ws, "立面玻璃1")
    assert ws.cell(r, 7).value == f"=MAX(D{r}*E{r}/1000000,0.5)*F{r}"
    info = {wb["说明"].cell(i, 1).value for i in range(1, wb["说明"].max_row + 1)}
    assert "宽1、宽2…、高1、高2…" not in info


def test_configs_follow_the_row_when_sections_carry_no_thickness(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    doc, msp = dd.new_doc()
    # 2P 那种：剖面上没标厚度（thick 给 0 画不出厚度标注），配置写在每一排最左边
    dd.detail(msp, 0, 0, "玻璃-04", 2968, 4665, thick=0.0)
    dd.detail(msp, 0, -20000, "栏杆-25", 1329, 3256, thick=0.0)
    msp.add_text(INS, dxfattribs={"height": 400}).set_placement((-8000, 3000))
    msp.add_text(LAM, dxfattribs={"height": 400}).set_placement((-8000, -17000))
    out, said = export_detail_takeoff_xlsx(dd.save(doc, tmp_path / "2P.dxf"), out_path=tmp_path / "t.xlsx")
    ws = openpyxl.load_workbook(out).worksheets[0]
    got = {ws.cell(r, 2).value: ws.cell(r, 1).value for r in range(2, ws.max_row + 1) if ws.cell(r, 2).value}
    assert got == {"玻璃-04": INS, "栏杆-25": LAM}, said


def test_no_config_on_the_drawing_says_not_provided(tmp_path):
    from bll.formats.detail_takeoff import NO_CONFIG, export_detail_takeoff_xlsx

    out, said = export_detail_takeoff_xlsx(_drawing(tmp_path, configs=False, with_s_arc=False),
                                           out_path=tmp_path / "t.xlsx")
    wb = openpyxl.load_workbook(out)
    ws = wb.worksheets[0]
    assert ws.cell(2, 1).value == NO_CONFIG
    note_col = [c.value for c in ws[1]].index("备注") + 1       # 这张表有一片异形分了高1、高2，备注不在第 8 列
    assert "配置没认上" in (ws.cell(2, note_col).value or "")
    # 几片配置没认上只写进说明页（2026-11-09 复核 takeoff-5），界面上那一句不挂
    assert "配置没认上" not in said
    info = {wb["说明"].cell(r, 1).value: wb["说明"].cell(r, 2).value for r in range(1, wb["说明"].max_row + 1)}
    assert "3 片配置没认上" in info["加工图.dxf"]


def test_a_drawing_without_details_does_not_produce_an_empty_table(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (2000, 0), (2000, 1000), (0, 1000)], close=True)
    out, said = export_detail_takeoff_xlsx(dd.save(doc, tmp_path / "x.dxf"), out_path=tmp_path / "t.xlsx")
    assert out == "" and "没认出一片一张的加工详图" in said
    assert not (tmp_path / "t.xlsx").exists()


def test_config_helpers():
    from bll.formats.detail_takeoff import config_thickness, config_texts, curved_config

    assert config_thickness(INS) == 60
    assert config_thickness(LAM) == pytest.approx(17.52)
    assert config_thickness("12钢化+2.28SGP+12钢化+2.28SGP+12钢化全超白玻璃") == pytest.approx(40.56)
    assert config_thickness("硅酮耐候密封胶") is None
    assert curved_config(INS) == "12弯钢化Low-e+12Ar+12弯钢化+12Ar+12弯钢化（双中空全超白玻璃)"
    assert curved_config("6半钢化+12A+6弯钢化") == "6弯半钢化+12A+6弯钢化"
    assert config_texts(["12x19高强硅酮结构密封胶&双面贴", INS, LAM, INS]) == [INS, LAM]


# ---------------------------------------------------------------- 整理页的判据

def _box(kinds, sniff_kind="drawing"):
    from types import SimpleNamespace

    from bll.formats.planner import Box

    return Box(primary="a.dwg", name="a.dwg", sniff=SimpleNamespace(kind=sniff_kind, zh="CAD 图纸", is_pdf=False,
                                                                    is_image_like=False, why=""),
               kinds=tuple(kinds), layouts=[])


def test_planner_offers_and_routes_the_detail_table():
    from bll.formats import planner

    opts = [o[0] for o in planner.options_for(_box(["drawing"]), "xlsx")]
    assert planner.DETAIL_TAKEOFF in opts
    assert planner.route(_box(["drawing", "drawing"]), "xlsx", planner.DETAIL_TAKEOFF).kind == "detail_takeoff"
    assert planner.convert_blocked(_box(["drawing", "sheet"]), "xlsx", planner.DETAIL_TAKEOFF) \
        == planner.ONLY_DRAWINGS_SAID
    assert planner.route(_box(["drawing", "sheet"]), "xlsx", planner.DETAIL_TAKEOFF).kind == "say"
    # 最后放进去的是一份说明（主文件不是图纸）、框里明明有图纸：说「只读图纸」，不说「还没有图纸」
    assert planner.convert_blocked(_box(["drawing", "text"], sniff_kind="text"), "xlsx", planner.DETAIL_TAKEOFF) \
        == planner.ONLY_DRAWINGS_SAID
    assert planner.route(_box(["drawing", "text"], sniff_kind="text"), "xlsx", planner.DETAIL_TAKEOFF).said \
        == planner.ONLY_DRAWINGS_SAID
    assert planner.convert_blocked(_box(["text"], sniff_kind="text"), "xlsx", planner.DETAIL_TAKEOFF) == "框里还没有图纸。"
    assert planner.rules_scope(_box(["drawing"]), "xlsx", planner.DETAIL_TAKEOFF).said == planner.DETAIL_TAKEOFF_SAID
    empty = planner.Box(layouts=[])
    assert planner.DETAIL_TAKEOFF in [o[0] for o in planner.options_for(empty, "xlsx")]
    # 框里放的不是图纸时也摆着（选着的不被换成「不指定」，2026-11-09 第二轮复核 takeoff-8），转不了说「框里还没有图纸。」
    text_only = _box(["text"], sniff_kind="text")
    assert planner.DETAIL_TAKEOFF in [o[0] for o in planner.options_for(text_only, "xlsx")]
    assert planner.pick_option(planner.options_for(text_only, "xlsx"), planner.DETAIL_TAKEOFF) == planner.DETAIL_TAKEOFF
    assert planner.route(text_only, "xlsx", planner.DETAIL_TAKEOFF).said == planner.NO_DRAWING_SAID
