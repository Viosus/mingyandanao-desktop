# -*- coding: utf-8 -*-
"""「玻璃尺寸表（加工图）」那一条出口的复核修正（2026-11-09，天津武清区示范区那一批改动之后的对抗式复核 takeoff-1～12、critic-5）。

每一条都拿改之前的写法会红：
- takeoff-1：宽、高照图上印出来的数写（不再一律取一位小数），弯钢半径那一格写图上印的原文（「R3750.0」）；
- takeoff-2：工作表名、说明页、进度、产物名用框里显示的名字（云端取回的件本机叫一串哈希）；电脑版、网页版都交显示名；
- takeoff-3：剖面标了厚度、而唯一那一套 / 同一排认出的那一套总厚对不上，不填、写清两个数；
- takeoff-4：合计只在合计上面每一行都算得出来时才写那一格，缺的点名；S 弧排在合计下面；结果句读不出数量不说「M 块」；
- takeoff-5：结果句不挂「K 片配置没认上」「J 片 S弧没写尺寸」，那两样在说明页；
- takeoff-6：「弯半钢化」不再变成「弯半弯钢化」；
- takeoff-7：只有 multi_arc / arc_incomplete 才是 S 弧，几段弧不同心、单段弧没配上半径的照普通弯玻璃一行写；
- takeoff-8：框里有图纸就摆「玻璃尺寸表」「玻璃尺寸统计」两条，主文件是说明时选着的那一条不被换掉，说「只读图纸」；
- takeoff-9：缺省产物名撞上已有的文件接「_2」，同名同秒不盖掉；
- takeoff-10：没读成的那一份不再「。。」，说明页「读了哪几份图纸」不列它、另起一行写原因；
- takeoff-11：工作表名去重不分大小写、「说明」先占着；
- takeoff-12：同一套配置括号一全角一半角算一套；
- critic-5：明言AI `convert_file` 的「玻璃尺寸表（加工图）」（在 `test_ai_convert_more.py`）、图纸清单对加工详图不说「0 片」、
  孔与门夹表里没数过的写「-」。
零联网、零模型；图纸一律 `tests/detail_drawings` 现画。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests import detail_drawings as dd  # noqa: E402
from tests.test_detail_check_and_takeoff import INS, LAM, _drawing  # noqa: E402
from tests.every_row import every_row

SGP = "12钢化+2.28SGP+12钢化+2.28SGP+12钢化全超白玻璃"


@pytest.fixture(autouse=True)
def _min_area(monkeypatch):
    """锦绣前程那一份本厂资料：最低计费面积 0.5 ㎡（员工表上的公式就是这一条）。"""
    import bll.company as company

    monkeypatch.setattr(company, "statement_min_area", lambda prof=None: 0.5)


def _cells(path, sheet=0) -> dict:
    """{编号（去掉「；」后面那几个字）: [这一行 A～H 八格]}；合并的配置格认左上那一格。"""
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[sheet] if isinstance(sheet, int) else wb[sheet]
    top = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_col == 1 and rng.max_col == 1:
            for r in range(rng.min_row, rng.max_row + 1):
                top[r] = rng.min_row
    out = {}
    for r in range(2, ws.max_row + 1):
        no = ws.cell(r, 2).value
        if no:
            row = [ws.cell(r, c).value for c in range(1, 9)]
            row[0] = ws.cell(top.get(r, r), 1).value
            out[str(no).split("；")[0]] = row + [r]
    return out


def _total_row(ws) -> int:
    return next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value == "合计")


def _info(path) -> list[tuple]:
    ws = openpyxl.load_workbook(path)["说明"]
    return [(ws.cell(r, 1).value, ws.cell(r, 2).value) for r in range(1, ws.max_row + 1)]


def _piece(no, *, w=1000.0, h=2000.0, qty=1, curved=False, radius=None, radius_text="", multi_arc=False,
           arc_incomplete=False, flags=(), shape="矩形", thickness=(), frame=(0.0, 0.0, 3000.0, 5000.0)):
    from bll.dwg.detail_frames import DetailPiece

    return DetailPiece(glass_no=no, qty=qty, width=w, height=h, radius=radius, radius_text=radius_text,
                       curved=curved, multi_arc=multi_arc, arc_incomplete=arc_incomplete, shape=shape,
                       thickness=list(thickness), flags=list(flags), frame=frame, bbox=frame)


def _fake_read(pieces, texts=()):
    """`service.open_drawing_full` 读好的那个样子（出表只用 details 与 doc.texts）。"""
    return SimpleNamespace(details=SimpleNamespace(pieces=list(pieces), notes=[]),
                           doc=SimpleNamespace(texts=list(texts), warnings=[]))


def _text(s, y=0.0):
    return SimpleNamespace(text=s, y=y, space="Model")


# ---------------------------------------------------------------- takeoff-1：数照图上印出来的字

def test_widths_heights_and_radius_are_written_as_printed(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    # 标注样式留两位小数（4P / 2P 是整数，1103 的一部分是一位）：宽印「1381.25」——原先一律取一位小数写成 1381.2
    doc, msp = dd.new_doc(dimdec=2)
    dd.detail(msp, 0, 0, "立面玻璃1", 1381.2468, 3592.0, thick=60.0)
    msp.add_text(INS, dxfattribs={"height": 40}).set_placement((-5000, 50000))
    a = dd.save(doc, tmp_path / "两位.dxf")
    # 整数显示：组码 42 是 300.3121 / 5843.9015，图上印「300」「5844」
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "下沉电梯玻璃-01", 300.3121, 5843.9015, thick=40.0)
    msp.add_text(SGP, dxfattribs={"height": 40}).set_placement((-5000, 50000))
    b = dd.save(doc, tmp_path / "整数.dxf")
    # 一位小数、不去尾零（1F 那份的样式 dimdec=1、dimzin=1）：半径印「R3750.0」（1F玻璃-4A），员工表上照抄的就是这几个字——
    # 原先写成「R3750」
    doc, msp = dd.new_doc(dimdec=1, dimzin=1)
    dd.detail(msp, 0, 0, "1F玻璃-4A", 859.8, 2578.7, curve=(3750.0, 859.8, 18.0))
    msp.add_text(LAM, dxfattribs={"height": 40}).set_placement((-5000, 50000))
    c = dd.save(doc, tmp_path / "一位.dxf")
    out, said = export_detail_takeoff_xlsx([a, b, c], out_path=tmp_path / "t.xlsx")
    assert out, said
    assert _cells(out, 0)["立面玻璃1"][3:5] == [1381.25, 3592]
    assert _cells(out, 1)["下沉电梯玻璃-01"][3:5] == [300, 5844]
    row = _cells(out, 2)["1F玻璃-4A"]
    assert row[2] == "R3750.0" and row[3] == 859.8
    cached = openpyxl.load_workbook(out, data_only=True).worksheets[0]
    assert cached.cell(_cells(out, 0)["立面玻璃1"][-1], 7).value == pytest.approx(1381.25 * 3592 / 1e6)


def test_radius_cell_falls_back_to_the_number_without_a_printed_text(tmp_path):
    from bll.formats.detail_takeoff import plan_sheet, write_xlsx

    plan = plan_sheet(Path("x.dxf"), _fake_read([_piece("R-1", curved=True, radius=1400.0, w=1878.4)], [_text(LAM)]))
    out = write_xlsx([plan], tmp_path / "t.xlsx", min_area=0.5, files=["x.dxf"], notes=[])
    assert _cells(out)["R-1"][2] == "R1400"


# ---------------------------------------------------------------- takeoff-2：显示名

def test_display_names_name_the_sheets_the_notes_and_the_product(tmp_path, monkeypatch):
    """云端取回的件本机按内容寻址叫一串哈希：工作表名、说明页、进度、产物名一律用框里显示的名字。"""
    from bll.formats import detail_takeoff as DT

    cache = tmp_path / "cache"
    cache.mkdir()
    src_dir = tmp_path / "a"
    src_dir.mkdir()
    a = cache / ("c3" * 32 + ".dxf")
    shutil.copyfile(_drawing(src_dir, with_s_arc=False), a)
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86)
    b = cache / ("d4" * 32 + ".dxf")
    dd.save(doc, b)
    said_steps: list = []
    out, said = DT.export_detail_takeoff_xlsx([str(a), str(b)], names=["1103加工图.dwg", "1F玻璃加工图.dwg"],
                                              progress=said_steps.append)
    assert out, said
    assert Path(out).name.startswith("玻璃尺寸表_1103加工图等2份_")
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["1103加工图", "1F玻璃加工图", "说明"]
    info = _info(out)
    assert info[0] == ("读了哪几份图纸", "1103加工图.dwg、1F玻璃加工图.dwg")
    assert not any("c3c3" in str(x) or "d4d4" in str(x) for row in info for x in row)
    assert "正在读「1103加工图.dwg」" in said_steps and not any("c3c3" in s for s in said_steps)


def test_desktop_hands_the_shown_names_down(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    from bll.formats.planner import DETAIL_TAKEOFF
    from tests.probes_pages import wait_workers
    from tests.test_format_drawing_to_contract_offscreen import _page

    page = _page(monkeypatch, tmp_path)
    try:
        cached = tmp_path / ("ab" * 32 + ".dxf")
        shutil.copyfile(_drawing(tmp_path, with_s_arc=False), cached)
        page.open_path(str(cached), name="1F玻璃加工图.dwg", file_id=11)
        wait_workers(page)
        assert page.choose_target("xlsx", DETAIL_TAKEOFF) == ""
        jobs: list = []
        monkeypatch.setattr(page, "_submit", lambda job: jobs.append(job) or True)
        page._on_confirm()                                                      # noqa: SLF001
        QApplication.processEvents()
        assert len(jobs) == 1
        p = jobs[0].params
        assert p["kwargs"]["names"] == ["1F玻璃加工图.dwg"]
        out, said = p["fn"](p["src"], out_path=tmp_path / "t.xlsx", **p["kwargs"])
        assert openpyxl.load_workbook(out).sheetnames == ["1F玻璃加工图", "说明"], said
    finally:
        page.close()


# ---------------------------------------------------------------- takeoff-3：剖面厚度反证

def _cfg_drawing(tmp_path, name, configs, pieces):
    doc, msp = dd.new_doc()
    for no, x, y, w, h, thick in pieces:
        dd.detail(msp, x, y, no, w, h, thick=thick)
    for text, (x, y), height in configs:
        msp.add_text(text, dxfattribs={"height": height}).set_placement((x, y))
    return dd.save(doc, tmp_path / name)


def test_the_only_config_is_not_filled_when_the_section_thickness_contradicts_it(tmp_path):
    from bll.formats.detail_takeoff import NO_CONFIG, export_detail_takeoff_xlsx

    # 中空那套前面带了「双中空全超白玻璃：」认不出，图上只认出夹层那一套
    p = _cfg_drawing(tmp_path, "A.dxf",
                     [(LAM, (-5000, 60000), 40), ("双中空全超白玻璃：12钢化Low-e+12Ar+12钢化+12Ar+12钢化", (-5000, 50000), 40)],
                     [("立面玻璃1", 0, 0, 3031, 3592, 60.0), ("栏杆玻璃2", 6000, 0, 1140, 1140, 18.0),
                      ("栏杆玻璃3", 12000, 0, 1140, 1140, 0.0)])
    out, said = export_detail_takeoff_xlsx(p, out_path=tmp_path / "A.xlsx")
    rows = _cells(out)
    assert rows["立面玻璃1"][0] == NO_CONFIG                     # 剖面 60 对不上 17.52：不填
    assert "60" in rows["立面玻璃1"][7] and "17.52" in rows["立面玻璃1"][7]
    assert rows["栏杆玻璃2"][0] == LAM                           # 18 ≈ 17.52
    assert rows["栏杆玻璃3"][0] == LAM                           # 剖面没标厚度：照「只有一套」填
    assert said == "共 3 种编号 3 块（1 份图纸）。"


def test_the_row_config_is_not_filled_when_the_section_thickness_contradicts_it(tmp_path):
    from bll.formats.detail_takeoff import NO_CONFIG, export_detail_takeoff_xlsx

    p = _cfg_drawing(tmp_path, "B.dxf",
                     [(LAM, (-8000, 3000), 400), (SGP, (-8000, -17000), 400),
                      ("双中空全超白玻璃：12钢化Low-e+12Ar+12钢化+12Ar+12钢化", (-5000, 50000), 40)],
                     [("立面玻璃1", 0, 0, 3031, 3592, 60.0), ("栏杆玻璃2", 6000, 0, 1140, 1140, 18.0),
                      ("电梯玻璃3", 0, -20000, 1000, 3000, 40.56)])
    out, _said = export_detail_takeoff_xlsx(p, out_path=tmp_path / "B.xlsx")
    rows = _cells(out)
    assert rows["立面玻璃1"][0] == NO_CONFIG                     # 这一排写着夹层那套，可剖面是 60
    assert "这一排写着" in rows["立面玻璃1"][7] and "60" in rows["立面玻璃1"][7]
    assert rows["栏杆玻璃2"][0] == LAM and rows["电梯玻璃3"][0] == SGP


# ---------------------------------------------------------------- takeoff-4：合计

def test_totals_are_left_blank_where_a_row_cannot_be_counted(tmp_path):
    """有一片数量没读出来：合计数量与面积都不写（不把它当 0），合计行备注点名；结果句不说「M 块」。
    （读图那一层 2026-11-09 起数量认不出的编号表整张不认，这里直接给读好的片，管的是出表这一层。）"""
    from bll.formats.detail_takeoff import plan_sheet, result_sentence, write_xlsx

    plan = plan_sheet(Path("x.dxf"), _fake_read([_piece("立面玻璃1"), _piece("立面玻璃2", w=None),
                                                 _piece("立面玻璃3", qty=None)], [_text(LAM)]))
    out = write_xlsx([plan], tmp_path / "t.xlsx", min_area=0.5, files=["x.dxf"], notes=[])
    ws = openpyxl.load_workbook(out).worksheets[0]
    cached = openpyxl.load_workbook(out, data_only=True).worksheets[0]
    t = _total_row(ws)
    assert ws.cell(t, 6).value is None and ws.cell(t, 7).value is None, "缺数量：合计数量与面积都不写"
    assert cached.cell(t, 6).value is None and cached.cell(t, 7).value is None
    note = ws.cell(t, 8).value or ""
    assert "立面玻璃2 缺宽" in note and "立面玻璃3 缺数量" in note and "合计数量与面积都没写" in note
    assert result_sentence([plan]) == "共 3 种编号（1 份图纸）。", "有一片数量没读出来就不说「M 块」"


def test_the_quantity_total_stays_when_only_a_width_is_missing(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃1", 3031, 3592, thick=60.0)
    dd.detail(msp, 6000, 0, "立面玻璃2", 3031, 3592, thick=60.0, h_dims=[])     # 宽没标
    dd.detail(msp, 12000, 0, "立面玻璃3", 3031, 3592, thick=60.0, qty="2")
    msp.add_text(INS, dxfattribs={"height": 40}).set_placement((-5000, 50000))
    out, said = export_detail_takeoff_xlsx(dd.save(doc, tmp_path / "缺.dxf"), out_path=tmp_path / "t.xlsx")
    ws = openpyxl.load_workbook(out).worksheets[0]
    cached = openpyxl.load_workbook(out, data_only=True).worksheets[0]
    t = _total_row(ws)
    assert ws.cell(t, 6).value == f"=SUM(F2:F{t - 1})" and cached.cell(t, 6).value == 4
    assert ws.cell(t, 7).value is None and cached.cell(t, 7).value is None, "面积缺一片就不写合计面积（不悄悄少算）"
    assert "立面玻璃2 缺宽" in ws.cell(t, 8).value and "合计面积没写" in ws.cell(t, 8).value
    assert said == "共 3 种编号 4 块（1 份图纸）。"


def test_s_arcs_sit_below_the_total_and_an_all_s_arc_sheet_writes_no_zero(tmp_path):
    from bll.formats.detail_takeoff import S_ARC, plan_sheet, write_xlsx

    arcs = [_piece(f"栏杆-0{i}", w=None, curved=True, multi_arc=True, flags=["平面上是 2 段弧"]) for i in (5, 9)]
    plan = plan_sheet(Path("x.dxf"), _fake_read([_piece("栏杆-01", curved=True, radius=4161.0, radius_text="R4161",
                                                         w=1438.0, h=1315.0)] + arcs, [_text(LAM)]))
    out = write_xlsx([plan], tmp_path / "t.xlsx", min_area=0.5, files=["x.dxf"], notes=[])
    ws = openpyxl.load_workbook(out).worksheets[0]
    t = _total_row(ws)
    rows = _cells(out)
    assert rows["栏杆-01"][-1] < t < rows["栏杆-05"][-1] < rows["栏杆-09"][-1]
    assert rows["栏杆-05"][0].endswith(S_ARC)
    assert ws.cell(t, 6).value == f"=SUM(F2:F{t - 1})", "合计只加合计上面那几行（员工表那样）"
    only = plan_sheet(Path("y.dxf"), _fake_read(arcs, [_text(LAM)]))
    out2 = write_xlsx([only], tmp_path / "t2.xlsx", min_area=0.5, files=["y.dxf"], notes=[])
    ws2 = openpyxl.load_workbook(out2).worksheets[0]
    t2 = _total_row(ws2)
    assert t2 == 2 and ws2.cell(t2, 6).value is None and ws2.cell(t2, 7).value is None, "一行面积都没有不写 0"
    assert "S弧 2 片" in ws2.cell(t2, 8).value


# ---------------------------------------------------------------- takeoff-5：结果句

def test_the_result_sentence_carries_no_side_notes(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    out, said = export_detail_takeoff_xlsx(_drawing(tmp_path, configs=False), out_path=tmp_path / "t.xlsx")
    assert said == "共 4 种编号 4 块（1 份图纸）。", said
    info = dict(_info(out))
    assert "4 片配置没认上" in info["加工图.dxf"] and "1 片 S弧" in info["加工图.dxf"]


# ---------------------------------------------------------------- takeoff-6：弯钢化

@every_row("given, want", [
    ("6弯半钢化+12A+6弯半钢化", "6弯半钢化+12A+6弯半钢化"),
    ("6弯半钢化+12A+6钢化", "6弯半钢化+12A+6弯钢化"),
    ("6半钢化+12A+6钢化", "6弯半钢化+12A+6弯钢化"),
    ("12弯钢化+12Ar+12弯钢化", "12弯钢化+12Ar+12弯钢化"),
    (LAM, "8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）"),
])
def test_curved_config_never_writes_bend_twice(given, want):
    from bll.formats.detail_takeoff import curved_config

    assert curved_config(given) == want


# ---------------------------------------------------------------- takeoff-7：什么才是 S 弧

def test_only_multi_or_incomplete_arcs_are_s_arcs(tmp_path):
    from bll.formats.detail_takeoff import S_ARC, plan_sheet, write_xlsx

    off = _piece("偏心-1", w=None, h=1000.0, curved=True, flags=["平面上几段弧不同心（弧长700、弧长710）"])
    lone = _piece("单段-1", w=1878.4, h=1000.0, curved=True, flags=["平面上的弧（弧长1878.4）没找到对得上的半径标注"])
    short = _piece("没标全-1", w=None, h=1315.0, curved=True, arc_incomplete=True, flags=["弧长没标全"])
    plan = plan_sheet(Path("x.dxf"), _fake_read([off, lone, short], [_text(LAM)]))
    out = write_xlsx([plan], tmp_path / "t.xlsx", min_area=0.5, files=["x.dxf"], notes=[])
    ws = openpyxl.load_workbook(out).worksheets[0]
    t = _total_row(ws)
    rows = _cells(out)
    for no in ("偏心-1", "单段-1"):
        assert not rows[no][0].endswith(S_ARC) and rows[no][-1] < t, no
        assert rows[no][0] == "8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）"
    assert rows["单段-1"][2:5] == [None, 1878.4, 1000] and rows["单段-1"][6].startswith("=MAX(")
    assert "没找到对得上的半径标注" in rows["单段-1"][7]
    assert rows["偏心-1"][3] is None and "不同心" in rows["偏心-1"][7]
    assert rows["没标全-1"][0].endswith(S_ARC) and rows["没标全-1"][-1] > t
    assert plan.s_arcs == 1


# ---------------------------------------------------------------- takeoff-8：框里有图纸就摆、选着的不被换掉

def _box(kinds: dict):
    from bll.formats import planner
    from bll.formats.sniff import Sniff

    paths = list(kinds)
    primary = paths[-1] if paths else ""
    got = Sniff(path=primary, kind=kinds[primary]) if primary else None
    return planner.Box(primary=primary, name=Path(primary).name if primary else "", sniff=got,
                       kinds=tuple(kinds.values()), layouts=[])


@every_row("option", ["detail_takeoff", "glass_takeoff"])
def test_a_text_file_last_in_the_box_keeps_the_drawing_options(option):
    from bll.formats import planner

    mixed = _box({"图.dwg": "drawing", "说明.txt": "text"})          # 说明是最后放进来的（主文件）
    opts = planner.options_for(mixed, "xlsx")
    assert option in [o[0] for o in opts]
    assert planner.pick_option(opts, option) == option
    assert opts[0] == ("", "不指定", True), "混着别的文件时第 0 条交给模型整理，不叫「图纸清单」"
    assert planner.convert_blocked(mixed, "xlsx", option) == planner.ONLY_DRAWINGS_SAID
    assert planner.route(mixed, "xlsx", option).said == planner.ONLY_DRAWINGS_SAID
    assert not planner.rules_scope(mixed, "xlsx", option).carries
    unreadable = _box({"图.dwg": "drawing", "x.bak": "unknown"})
    assert planner.convert_blocked(unreadable, "xlsx", option) == planner.ONLY_DRAWINGS_SAID
    alone = _box({"说明.txt": "text"})
    assert planner.convert_blocked(alone, "xlsx", option) == "框里还没有图纸。"
    assert planner.route(alone, "xlsx", option).said == "框里还没有图纸。"
    two = _box({"a.dwg": "drawing", "b.dxf": "drawing"})
    assert planner.convert_blocked(two, "xlsx", option) == ""
    assert planner.route(two, "xlsx", option).kind == {"detail_takeoff": "detail_takeoff",
                                                        "glass_takeoff": "takeoff"}[option]
    pdf_and_dwg = _box({"图.dwg": "drawing", "合同.pdf": "pdf_text"})
    keys = [o[0] for o in planner.options_for(pdf_and_dwg, "xlsx")]
    assert planner.PDF_SAME in keys and option in keys


def _format_page(monkeypatch, kinds: dict):
    """整理页，判档打桩（同 `tests/test_format_rules_window._format_page`）。"""
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity
    from bll.formats.sniff import Sniff

    QApplication.instance() or QApplication([])
    page = FormatActivity()
    page._exec_dialogs = False                                           # noqa: SLF001

    def fake(path):
        return Sniff(path=str(path), kind=kinds.get(str(path), "unknown")) if path else None

    monkeypatch.setattr(page, "_sniff_of", fake)
    monkeypatch.setattr(page, "_sniff_one", fake)
    return page


def _set_box(page, kinds: dict) -> None:
    paths = list(kinds)
    page._source_paths = paths                                           # noqa: SLF001
    page._source_path = paths[-1] if paths else ""                       # noqa: SLF001
    page._table_data = None                                              # noqa: SLF001


def test_desktop_keeps_the_picked_table_when_a_note_file_comes_in(monkeypatch):
    """放进图纸、选好「玻璃尺寸表（加工图）」，再拖一份说明进来（说明成了主文件）：选着的那一条还在，提示条说「只读图纸」，
    点确认不交给模型（原先第二个框落回「不指定」、点确认走 qwen 整理）。"""
    from bll.formats import planner

    kinds = {"图.dwg": "drawing"}
    page = _format_page(monkeypatch, kinds)
    try:
        _set_box(page, kinds)
        assert page.choose_target("xlsx", planner.DETAIL_TAKEOFF) == ""
        assert page._current_option() == planner.DETAIL_TAKEOFF            # noqa: SLF001
        kinds["说明.txt"] = "text"
        _set_box(page, kinds)
        page._sync_convert_choices()                                      # noqa: SLF001
        assert page._current_option() == planner.DETAIL_TAKEOFF            # noqa: SLF001
        assert page._convert_blocked("xlsx") == planner.ONLY_DRAWINGS_SAID  # noqa: SLF001
        seen: list = []
        monkeypatch.setattr(page, "_export_content", lambda *a, **k: seen.append(("content", a)))
        monkeypatch.setattr(page, "_export_detail_takeoff", lambda *a, **k: seen.append(("detail", a)))
        page._on_confirm()                                                # noqa: SLF001
        assert seen == [] and page._hint.text() == planner.ONLY_DRAWINGS_SAID  # noqa: SLF001
        del kinds["说明.txt"]                                              # 拿掉说明：照常出表
        _set_box(page, kinds)
        page._sync_convert_choices()                                      # noqa: SLF001
        page._on_confirm()                                                # noqa: SLF001
        assert seen == [("detail", ())]
    finally:
        page.deleteLater()


def test_the_rules_window_follows_the_route_for_a_mixed_box(monkeypatch, tmp_path):
    """小窗的分路（`_rules_scope`）和「确认转换」真走的分路逐条对得上——主文件是说明、框里另有图纸的那一种
    （`tests/test_format_rules_window` 的交叉核对没放这一种）。"""
    from bll.knowledge.assemble import Context
    from bll.store import db
    from tests.test_format_rules_window import _route_ctx

    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real(tmp_path / "rules.db"))
    kinds = {"图.dwg": "drawing", "说明.txt": "text"}
    page = _format_page(monkeypatch, kinds)
    _set_box(page, kinds)
    seen: list = []
    for name in ("_export_text", "_export_drawing", "_export_pdf_images", "_export_takeoff", "_export_detail_takeoff",
                 "_export_sheet_index", "_export_scan_with_layout", "_export_xlsx", "_export_pdf", "_export_docx"):
        monkeypatch.setattr(page, name, lambda *a, _n=name, **k: seen.append(("none", (_n,))))
    monkeypatch.setattr(page, "_export_content", lambda *a, **k: seen.append(("content", a)))
    monkeypatch.setattr(page, "_run_export", lambda fn, *a, **k: seen.append(("run", (fn, k))))
    monkeypatch.setattr(page, "_confirm_pdf_rotation", lambda _t: True)
    monkeypatch.setattr(page, "_ensure_reviewed", lambda *a, **k: True)
    checked = 0
    try:
        page.choose_target("xlsx")
        for value, _text_, ok in page._options_for("xlsx"):              # noqa: SLF001
            if not ok:
                continue
            page.choose_target("xlsx", value)
            if page._current_option() != value:                          # noqa: SLF001
                continue
            seen.clear()
            page._on_confirm()                                            # noqa: SLF001
            want = _route_ctx(seen[0], kinds, False) if seen else None
            _title, ctx, said = page._rules_scope()                       # noqa: SLF001
            if want is None:
                assert ctx is None and said, value
            else:
                assert isinstance(ctx, Context) and (ctx.layout, ctx.drawing) == want, value
            checked += 1
    finally:
        page.deleteLater()
    assert checked >= 3


# ---------------------------------------------------------------- takeoff-9：同名同秒不盖掉

def _one(path: Path, no: str, thick=17.52, cfgs=(LAM,)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, no, 2000, 1500, thick=thick)
    for i, c in enumerate(cfgs):
        msp.add_text(c, dxfattribs={"height": 40}).set_placement((-5000, 60000 + 1000 * i))
    return dd.save(doc, path)


def test_two_same_named_drawings_in_the_same_second_do_not_overwrite(tmp_path, monkeypatch):
    import bll.clock as clock
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    monkeypatch.setattr(clock, "stamp", lambda: "20261109_120000")
    a = _one(tmp_path / "a" / "加工图.dxf", "Q-1")
    b = _one(tmp_path / "b" / "加工图.dxf", "Q-9")
    o1, _s1 = export_detail_takeoff_xlsx(a)
    o2, _s2 = export_detail_takeoff_xlsx(b)
    assert o1 and o2 and o1 != o2
    assert Path(o2).name == "玻璃尺寸表_加工图_20261109_120000_2.xlsx"
    assert openpyxl.load_workbook(o1).worksheets[0].cell(2, 2).value == "Q-1", "前一份没被盖掉"


def test_a_failed_write_leaves_no_placeholder_file(tmp_path, monkeypatch):
    import bll.clock as clock
    from bll.exports import export_root
    from bll.formats import detail_takeoff as DT

    monkeypatch.setattr(clock, "stamp", lambda: "20261109_130000")

    def boom(*_a, **_k):
        raise OSError("磁盘满了")

    monkeypatch.setattr(DT, "write_xlsx", boom)
    out, said = DT.export_detail_takeoff_xlsx(_one(tmp_path / "c" / "占位.dxf", "Z-1"))
    assert out == "" and "表写不出去" in said
    assert not [p for p in Path(export_root()).iterdir() if "占位" in p.name]


# ---------------------------------------------------------------- takeoff-10：没读成的那一份

def test_a_drawing_that_could_not_be_read_is_named_once_and_not_listed_as_read(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    bad = tmp_path / "c" / "bad.dxf"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"\x00\x01garbage not a dxf at all\x00" * 3)
    good = _one(tmp_path / "c" / "good.dxf", "G-1")
    out, said = export_detail_takeoff_xlsx([str(bad), good], out_path=tmp_path / "c" / "c.xlsx")
    assert out and "。。" not in said and said.endswith("。")
    assert said.startswith("共 1 种编号 1 块（1 份图纸）。没读成的：bad.dxf：")
    info = _info(out)
    assert info[0] == ("读了哪几份图纸", "good.dxf")
    assert any(a == "bad.dxf" and str(b).startswith("没读成：") for a, b in info)


# ---------------------------------------------------------------- takeoff-11：工作表名

def test_sheet_titles_are_unique_ignoring_case_and_leave_the_info_sheet_its_name(tmp_path):
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    p1 = _one(tmp_path / "d1" / "Plan.dxf", "P-1")
    p2 = _one(tmp_path / "d2" / "plan.dxf", "P-2")
    out, _said = export_detail_takeoff_xlsx([p1, p2], out_path=tmp_path / "d.xlsx")
    assert openpyxl.load_workbook(out).sheetnames == ["Plan", "plan(2)", "说明"]
    cached = openpyxl.load_workbook(out, data_only=True)
    for title in ("Plan", "plan(2)"):
        ws = cached[title]
        assert ws["G2"].value == pytest.approx(3.0) and ws["F3"].value == 1 and ws["G3"].value == pytest.approx(3.0), title
    p3 = _one(tmp_path / "d3" / "说明.dxf", "S-1")
    out, _said = export_detail_takeoff_xlsx([p3], out_path=tmp_path / "e.xlsx")
    assert openpyxl.load_workbook(out).sheetnames == ["说明(2)", "说明"]


# ---------------------------------------------------------------- takeoff-12：同一套配置写两遍

def test_one_config_written_with_full_and_half_width_brackets_is_one_config(tmp_path):
    from bll.formats.detail_takeoff import config_texts, export_detail_takeoff_xlsx

    ins2 = INS.replace("（", "(")
    assert config_texts([INS, ins2, LAM]) == [INS, LAM]
    out, said = export_detail_takeoff_xlsx(_one(tmp_path / "f" / "f.dxf", "立面玻璃1", thick=60.0, cfgs=(INS, ins2, LAM)),
                                           out_path=tmp_path / "f.xlsx")
    assert _cells(out)["立面玻璃1"][0] == INS, said


def test_row_marks_use_the_same_config_as_the_list():
    """按「同一排」认的那条配置字写法只差全角半角时，也认成清单里那一套（不然排上认出的和厚度认出的成了「两套」打架）。"""
    from bll.formats.detail_takeoff import config_marks, config_texts

    ins2 = INS.replace("（", "(")
    texts = [_text(INS, 100.0), _text(ins2, 200.0)]
    configs = config_texts(texts)
    assert {m[0] for m in config_marks(texts, configs)} == {INS}


# ---------------------------------------------------------------- critic-5：图纸清单

def test_the_sheet_list_counts_detail_pieces_and_lists_them(tmp_path):
    from bll.formats.drawing_sheets import export_sheet_index_xlsx

    out, said = export_sheet_index_xlsx(_drawing(tmp_path, with_s_arc=False), out_path=tmp_path / "s.xlsx")
    assert out, said
    assert "读出 0 种玻璃编号" not in said and "读出 3 种玻璃编号共 3 片" in said, said
    wb = openpyxl.load_workbook(out)
    ws = wb["玻璃清单"]
    head = [c.value for c in ws[1]]
    rows = {r[head.index("玻璃编号")]: r for r in ws.iter_rows(min_row=2, values_only=True)}
    assert {"立面玻璃1", "栏杆玻璃28", "栏杆玻璃11"} <= set(rows)
    r = rows["栏杆玻璃28"]
    assert r[head.index("玻璃配置")] == "8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）", "配置照玻璃尺寸表那一份认法"
    assert r[head.index("宽（mm）")] == 1878.4
    ws2 = wb["玻璃其他信息"]
    head2 = [c.value for c in ws2[1]]
    more = {x[head2.index("玻璃编号")]: x for x in ws2.iter_rows(min_row=2, values_only=True)}
    assert more["栏杆玻璃28"][head2.index("怎么读出来的")] == "加工详图（编号表 + 外框）"
    about = {x[0]: x[1] for x in wb["这份清单读了什么"].iter_rows(min_row=2, values_only=True)}
    assert "按每一片外框里的编号表读出 3 片加工详图" in about["加工详图"]
    assert "本清单不从加工图上读尺寸" not in about["尺寸"]


def test_uncounted_figures_show_a_dash_in_the_hole_table():
    from bll.dwg.features import Figure
    from bll.formats.drawing_sheets import _feature_rows, _One

    counted = Figure(glass_no="K-1", qty=1, width=1200.0, height=1000.0, holes=2, hole_dias=[20.0], clamps=0)
    blind = Figure(glass_no="K-2", qty=1, width=1200.0, height=1000.0, counted=False)
    read = SimpleNamespace(features=SimpleNamespace(figures=[counted, blind]))
    rows = {r["glass_no"]: r for r in _feature_rows([_One(path=Path("x.dxf"), name="x.dxf", read=read)])}
    assert (rows["K-2"]["holes"], rows["K-2"]["clamps"], rows["K-2"]["dias"]) == ("-", "-", "-")
    assert (rows["K-1"]["holes"], rows["K-1"]["clamps"], rows["K-1"]["dias"]) == (2, 0, "Ø20")


def _grid_drawing(path: Path) -> str:
    """分格画的（共用边、斜线一头搭在竖线中间，`tests/test_dwg_faces._grid_doc` 那种）：拼不成闭合环，`dwg_faces` 从编号出发
    沿线走出那一圈——这几片的孔与门夹没数过（`counted` 为假）。"""
    import ezdxf

    doc = ezdxf.new(setup=True)
    doc.linetypes.add("DASHED2", pattern=[10.0, 6.0, -4.0])
    msp = doc.modelspace()
    msp.add_line((0, 3000), (8000, 3000))
    msp.add_line((0, 0), (8000, 0))
    msp.add_line((0, 3000), (0, 0))
    msp.add_line((8000, 3000), (8000, 0))
    msp.add_line((3000, 3000), (0, 1000))
    msp.add_line((5000, 3000), (5000, 0), dxfattribs={"linetype": "DASHED2"})
    msp.add_text("D-XY-01", dxfattribs={"height": 100}).set_placement((500, 2500))
    msp.add_text("D-XY-02", dxfattribs={"height": 100}).set_placement((4000, 1500))
    doc.saveas(path)
    return str(path)


def test_traced_panes_show_a_dash_in_the_hole_table_of_the_sheet_list(tmp_path):
    """沿线走出来的那几片（不是加工详图）在图纸清单的「孔与门夹」表里也写「-」（2026-11-09 第二轮复核：`_NOT_COUNTED` 原先只说
    加工详图，这一种没有用例钉着；2026-11-09 之前这几格空着，读着像「数过了、没有孔」）。走的是真读图那一路。"""
    from bll.formats.drawing_sheets import export_sheet_index_xlsx

    out, said = export_sheet_index_xlsx(_grid_drawing(tmp_path / "分格.dxf"), out_path=tmp_path / "s.xlsx")
    assert out, said
    ws = openpyxl.load_workbook(out)["孔与门夹"]
    head = [c.value for c in ws[1]]
    rows = {r[head.index("玻璃编号")]: r for r in ws.iter_rows(min_row=2, values_only=True)}
    for no in ("D-XY-01", "D-XY-02"):
        r = rows[no]
        assert (r[head.index("孔（个/片）")], r[head.index("孔径")], r[head.index("门夹（个/片）")]) == ("-", "-", "-"), r
        assert "按线围出来的那一圈量的" in (r[head.index("要注意的")] or ""), r


# ---------------------------------------------------------------- 2026-11-09 第二轮复核

def test_drawing_options_survive_a_non_drawing_file_on_the_desktop(monkeypatch):
    """框还空着时先选好「玻璃尺寸表 / 玻璃尺寸统计」，再放进一份不是图纸的文件（说明 / 文字版 PDF / 矢量 PDF / 图片）或只写临时信息：
    选着的那一条还在（原先悄悄落回「不指定」），提示条说「框里还没有图纸。」，点确认不交给模型（takeoff-8 剩下那一半）。"""
    from bll.formats import planner

    for option in (planner.DETAIL_TAKEOFF, planner.TAKEOFF):
        for kinds, notes in (({"说明.txt": "text"}, ""), ({"合同.pdf": "pdf_text"}, ""),
                             ({"加工图.pdf": "pdf_vector"}, ""), ({"照片.png": "image"}, ""),
                             ({}, "交期 9 月 30 日")):
            page = _format_page(monkeypatch, dict(kinds))
            try:
                _set_box(page, {})
                assert page.choose_target("xlsx", option) == ""
                assert page._current_option() == option                            # noqa: SLF001
                _set_box(page, dict(kinds))
                if notes:
                    page._src_box.set_notes_text(notes)                             # noqa: SLF001
                page._sync_convert_choices()                                      # noqa: SLF001
                where = (option, kinds, notes)
                assert page._current_option() == option, where                     # noqa: SLF001
                assert page._convert_blocked("xlsx") == planner.NO_DRAWING_SAID, where  # noqa: SLF001
                seen: list = []
                for name in ("_export_content", "_export_detail_takeoff", "_export_takeoff", "_run_doc_plan",
                             "_export_pdf_same", "_export_sheet_index", "_run_export"):
                    monkeypatch.setattr(page, name, lambda *a, _n=name, **k: seen.append(_n))
                page._on_confirm()                                                # noqa: SLF001
                assert seen == [] and page._hint.text() == planner.NO_DRAWING_SAID, (where, seen)  # noqa: SLF001
            finally:
                page.deleteLater()


def test_the_config_section_matches_the_code_defaults():
    """铁律 4：认配置的词表与厚度容差进了 `config/formats.example.yaml` 的 `detail_takeoff` 段，代码层 `DEFAULTS` 同值
    （升级上来的机器上读不到新增的这一段，照缺省也得一模一样）。"""
    import yaml

    from bll.formats import detail_takeoff as DT

    tpl = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))
    assert tpl["detail_takeoff"] == DT.DEFAULTS
    assert set(DT.DEFAULTS) == {"glass_words", "thickness_tol_mm", "thickness_tol_ratio"}
    assert DT.settings({}) == DT.DEFAULTS
    # 写坏的那一格按缺省，别的格照用
    got = DT.settings({"glass_words": "钢化", "thickness_tol_mm": -1, "thickness_tol_ratio": "x"})
    assert got == DT.DEFAULTS
    got = DT.settings({"glass_words": ["弯钢", "", True], "thickness_tol_mm": 2, "thickness_tol_ratio": float("nan")})
    assert got["glass_words"] == ["弯钢"] and got["thickness_tol_mm"] == 2.0
    assert got["thickness_tol_ratio"] == DT.DEFAULTS["thickness_tol_ratio"]


def test_glass_words_and_the_thickness_tolerance_are_read_from_the_config_at_use_time(tmp_path, monkeypatch):
    """出一张表读一次 `detail_takeoff` 段：改了容差、加了词，下一次出表就照新的认（原先写死在代码里，厂里改不了）。"""
    import bll.config as config
    from bll.formats.detail_takeoff import NO_CONFIG, export_detail_takeoff_xlsx

    odd = "6超级+12A+6超级"                       # 不带缺省词表里任何一个字
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃1", 2000, 1500, thick=18.0)
    msp.add_text(LAM, dxfattribs={"height": 40}).set_placement((-5000, 60000))
    lam = dd.save(doc, tmp_path / "夹层.dxf")
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃2", 2000, 1500, thick=24.0)
    msp.add_text(odd, dxfattribs={"height": 40}).set_placement((-5000, 60000))
    other = dd.save(doc, tmp_path / "别的词.dxf")

    def run(cfg: dict, src: str, no: str) -> list:
        monkeypatch.setattr(config, "load_formats_config", lambda: {"detail_takeoff": cfg})
        out, said = export_detail_takeoff_xlsx(src, out_path=tmp_path / f"{no}_{len(cfg)}.xlsx")
        assert out, said
        return _cells(out)[no]

    assert run({}, lam, "立面玻璃1")[0] == LAM                      # 18 对 17.52：差 0.48，缺省 max(1 mm, 3%) 以内
    row = run({"thickness_tol_mm": 0.1, "thickness_tol_ratio": 0.0}, lam, "立面玻璃1")
    assert row[0] == NO_CONFIG and "18" in row[7] and "17.52" in row[7]
    assert run({}, other, "立面玻璃2")[0] == NO_CONFIG                # 缺省词表认不出它是一套配置
    assert run({"glass_words": ["超级"]}, other, "立面玻璃2")[0] == odd


def test_pieces_without_a_readable_quantity_are_listed_and_named_in_the_total(tmp_path):
    """编号表上数量那一格空着 / 写「两」：这一片照样进表（读图那一层第二轮复核口径 3），数量那一格空着、备注带上那一句；
    合计那两格不写（不把读不出的当 0）、合计行备注点名；结果句不说「M 块」；说明页记「N 片数量没读出来」。"""
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "立面玻璃1", 3031, 3592, thick=17.52)
    dd.detail(msp, 6000, 0, "立面玻璃2", 3031, 3592, thick=17.52, qty="")
    dd.detail(msp, 12000, 0, "立面玻璃3", 3031, 3592, thick=17.52, qty="两")
    msp.add_text(LAM, dxfattribs={"height": 40}).set_placement((-5000, 60000))
    out, said = export_detail_takeoff_xlsx(dd.save(doc, tmp_path / "Q.dxf"), out_path=tmp_path / "Q.xlsx")
    assert out, said
    assert said == "共 3 种编号（1 份图纸）。"
    rows = _cells(out)
    assert set(rows) == {"立面玻璃1", "立面玻璃2", "立面玻璃3"}
    assert rows["立面玻璃1"][5] == 1 and rows["立面玻璃2"][5] is None and rows["立面玻璃3"][5] is None
    assert rows["立面玻璃2"][6] is None and rows["立面玻璃3"][6] is None, "数量缺着不写面积公式"
    assert "数量那一格空着" in rows["立面玻璃2"][7]
    assert "「两」" in rows["立面玻璃3"][7]
    ws = openpyxl.load_workbook(out).worksheets[0]
    cached = openpyxl.load_workbook(out, data_only=True).worksheets[0]
    t = _total_row(ws)
    assert ws.cell(t, 6).value is None and ws.cell(t, 7).value is None
    assert cached.cell(t, 6).value is None and cached.cell(t, 7).value is None
    note = ws.cell(t, 8).value or ""
    assert "立面玻璃2 缺数量" in note and "立面玻璃3 缺数量" in note and "合计数量与面积都没写" in note
    assert "2 片数量没读出来" in dict(_info(out))["Q.dxf"]


def _on_arc(cx: float, cy: float, r: float, phi: float) -> tuple[float, float]:
    import math

    return (cx + r * math.sin(phi), cy - r * math.cos(phi))


def _arc_dimension_drawing(path: Path) -> str:
    """一片弯玻璃，平面上内外两面都只标了 ARC_DIMENSION（弧长标注）、没有半径标注（`tests/test_detail_frames` 口径 4 那种）：
    读图那一层按它自带的圆心量出半径 3750（标注样式 dimdec=0），`radius_text` 空着、说一句「图上没印」。"""
    import math

    doc, msp = dd.new_doc(dimdec=0)
    r_out, t, w = 3750.4, 18.0, 860.0
    dd.detail(msp, 0, 0, "AD-1", w, 2578.7)
    theta = w / r_out
    cx, cy = 300.0 + w / 2.0, 800.0 + r_out * math.cos(theta / 2.0)
    for r in (r_out, r_out - t):
        dd.arc_dimension(msp, (cx, cy), _on_arc(cx, cy, r, -theta / 2), _on_arc(cx, cy, r, theta / 2), r * theta)
    msp.add_text(LAM, dxfattribs={"height": 40}).set_placement((-5000, 60000))
    return dd.save(doc, path)


def test_a_radius_measured_from_an_arc_dimension_writes_r_and_the_reason(tmp_path):
    """ARC_DIMENSION 没配上半径标注、半径按它的圆心量出来（读图那一层口径 4）：弯钢半径那一格写「R」+ 数（图上没印原文），
    备注带上「半径是按弧长标注的圆心量出来的，图上没印」；图纸清单「图上的标注值」那一列也写上、标明是量的。"""
    from bll.formats.detail_takeoff import export_detail_takeoff_xlsx
    from bll.formats.drawing_sheets import export_sheet_index_xlsx

    src = _arc_dimension_drawing(tmp_path / "弧长标注.dxf")
    out, said = export_detail_takeoff_xlsx(src, out_path=tmp_path / "t.xlsx")
    assert out, said
    row = _cells(out)["AD-1"]
    assert row[0] == "8弯钢化+1.52Pvb+8弯钢化（夹层镀膜玻璃）"
    assert row[2] == "R3750" and row[3] == 860
    assert "半径是按弧长标注的圆心量出来的，图上没印" in row[7]
    out2, said2 = export_sheet_index_xlsx(src, out_path=tmp_path / "s.xlsx")
    assert out2, said2
    wb2 = openpyxl.load_workbook(out2)
    ws = wb2["玻璃清单"]
    head = [c.value for c in ws[1]]
    rows = {r[head.index("玻璃编号")]: r for r in ws.iter_rows(min_row=2, values_only=True)}
    assert rows["AD-1"][head.index("图上的标注值")] == "R3750（按圆心量的）"
    ws2 = wb2["玻璃其他信息"]
    head2 = [c.value for c in ws2[1]]
    more = {r[head2.index("玻璃编号")]: r for r in ws2.iter_rows(min_row=2, values_only=True)}
    assert "图上没印" in more["AD-1"][head2.index("要注意的")]
