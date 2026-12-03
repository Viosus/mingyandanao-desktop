# -*- coding: utf-8 -*-
"""核对那一半的复核修补（2026-11-09 天津武清区示范区「图纸放核对框 1、员工尺寸表放核对框 2」那一轮复核）。

每一条都拿改之前的写法跑过是红的：
- 约定 A：核对框里的 Excel 连「宽高空着、写了编号和数量」的行一起收（`parse_material_list(with_unsized=True)`）；
- sheets-2 / checkui-2：一边写了宽高、另一边那一行空着报「没写宽高」，「逐片尺寸数量 N 个」只数两边都写了宽高的；
  两边都没写的（S 弧）不报，记进计数的 skipped 与说明；图纸那一边没读出宽高的收成一句没核成；
- checkui-1：异形片另几条竖边只认和主高差得不多的（`alt_height_ratio`），报的时候摆出几条竖边；
- checkui-4：这张表别的行写了弯钢半径、这一行空着，另一边这一片有半径，报「没写弯钢半径」；整张表没有半径的不比；
- checkui-5：料单里没读出加工图编号说「没读出」不说「没写」；
- checkui-9：框的小结不把读不出的图纸数两遍；
- critic-1：图纸一片都没参与逐片比对（读不出 / 没读出带编号的玻璃 / 和料单放在同一个框里）要报出来，开头不许写「没发现问题」；
- critic-4：核对要求点名几片、这几片都比过都对上时开头写「没发现问题」并说比了哪几样；
- critic-6：一张图纸对整本员工表，另几张分表的编号收成一句没核成，不说「可能根本不是同一批玻璃」，合计只算对得上的那几张；
- critic-8：「没核」里图纸读不出写成「N 张图纸没读出来（原因）」，不截在括号里；
- reader-13：加工详图那几片不算进「图号与玻璃编号混着」的判断，框外几片带编号的玻璃不被当图号剔掉。

第二轮（2026-11-09，主会话口径 5 / 6 / 7，文件末尾那一节；每一条拿第一轮之后的写法跑过是红的）：
- 口径 6：「整张对不上收成一句」只在多出来的都在被查那一侧、范本是子集时；范本整张缺了、两边各有一组对不上照逐个报；
- 口径 5：图纸没参与逐片比对 (a) 读不出恒报、(b) 读出了却没给玻璃也没对图号（只读出图号的加工图、节点图除外）、
  (c) 和料单同框而另一框有逐片明细；只用了一个框时 (c) 只是一句没核成；不是 CAD 图纸的叫「PDF」；
- 只比了数量（S 弧、核对要求只核数量）记「逐片数量」，开头不说「什么都没核成」；coverage 说清几片比了半径；
- 口径 7：只写了宽或只写了高报「没写高」「没写宽」。

第三轮（2026-11-09，文件末尾那一节；每一条拿第二轮之后的写法跑过是红的）：
- 只写了一格的行，写了的那一格照比（容差同尺寸），对不上把数说出来；两边都没写全、两边都写了同一格的也比；
  点名这一片时 coverage 说「只比了写着的那一格」；
- 文字版 PDF 读成料单时说明里不接图纸读法那半句（「读出 2 行、2 页」）；
- 料单的几条解析提示拼成一句时不出「。；」；alt_height_ratio 模板里必须写着。

真文件（docs/比对组/天津武清区示范区，不进 git；DWG 要本机有 CAD 转换器）那几条文件不在就跳过。零联网、零模型。
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

from bll.check.cross_box import NOCOMPARE_ID, compare_boxes
from bll.check.from_files import Box, BoxFile, read_box, run_box_check
from schemas.order import CheckFinding, MaterialLine, MaterialList, MaterialSheet, TaskLine, TaskSheet
from tests import detail_drawings as dd
from tests.test_detail_check_and_takeoff import INS, LAM, _drawing, _good_rows, _report, _sheet

ROOT = Path(__file__).resolve().parents[1]

#: 测试自带的规则配置（不读现场 YAML）
CFG = {"rules": {
    "box-piece-diff": {"enabled": True, "severity": "error", "size_tol_mm": 1, "max_report": 5},
    "box-config-diff": {"enabled": False, "severity": "warning", "max_report": 5},
    "box-total-diff": {"enabled": True, "severity": "warning", "area_tol_m2": 0.01},
    "box-drawing-diff": {"enabled": False, "severity": "warning", "max_report": 5},
    "box-head-diff": {"enabled": True, "severity": "warning"},
}}


def _sheet_of(name: str, rows) -> MaterialSheet:
    """rows: [(编号, 宽, 高, 数量)] 或 [(编号, 宽, 高, 数量, 半径)]"""
    lines = []
    for i, r in enumerate(rows):
        no, w, h, q = r[:4]
        radius = r[4] if len(r) > 4 else None
        lines.append(MaterialLine(seq=i + 1, glass_no=no, width_mm=w, height_mm=h, qty=q, radius_mm=radius,
                                  piece_area_m2=(w * h / 1e6 if w and h else None),
                                  total_area_m2=(w * h / 1e6 * q if w and h and q else None)))
    return MaterialSheet(sheet_name=name, lines=lines)


def _ml(sheets: dict, *, src: str = "表.xlsx") -> MaterialList:
    return MaterialList(source_file=src, sheets=[_sheet_of(n, rows) for n, rows in sheets.items()])


def _box(label: str, *, mls=(), tss=(), drawings=(), files=None) -> Box:
    box = Box(label=label, material_lists=list(mls), task_sheets=list(tss), drawings=list(drawings))
    if files is None:
        files = [BoxFile(path=f"{label}-0.xlsx", read=True, note="（测试造的）")]
    box.files.extend(files)
    return box


def _real(f) -> bool:
    return f.severity != "info"


def _left_out_said(msg: str) -> bool:
    """「图纸没参与逐片比对」那三种说法（2026-12-02 收短后：没读出来 / 上没读出带编号的玻璃 / 放在同一个框里，没参与逐片比对）。"""
    return any(w in msg for w in ("没读出来", "上没读出带编号的玻璃", "没参与逐片比对"))


def _build(findings, checked=(), tallies=()) -> str:
    from bll.check.report_text import build

    return build(findings, checked_rules=list(checked), tallies=list(tallies), when="2026-11-09 00:00")


def _tallies(pocket: dict) -> list:
    from schemas.order import CheckTally

    return [CheckTally(rule_id=k, compared=v["compared"], skipped=v["skipped"], unit=v["unit"], note=v["note"])
            for k, v in pocket.items()]


def _fake_drawing(path: str, *, readable: bool = True, figures=(), note: str = "", details=None):
    """一份图纸对象（`bll.drawings.AnyDrawing` 那几格），`features.figures` 是图上读出的每一片。"""
    fx = SimpleNamespace(figures=list(figures)) if figures else None
    return SimpleNamespace(path=path, readable=readable, features=fx, pieces=None, drawing_nos=[], note=note,
                           details=details)


def _drawing_file(path: str, *, read: bool = True, note: str = "") -> BoxFile:
    return BoxFile(path=path, fmt="dwg" if path.endswith(".dwg") else "dxf", doc_kind="drawing", read=read, note=note)


def _figure(no: str, w, h, qty: int = 1):
    from bll.dwg.features import Figure

    return Figure(glass_no=no, width=w, height=h, qty=qty)


# ---------------------------------------------------------------- 约定 A：核对框里的 Excel 连宽高空着的行一起收

def test_the_check_box_reads_the_rows_whose_width_and_height_are_blank(tmp_path):
    xlsx = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    box = read_box([xlsx], label="核对框 2")
    lines = {ln.glass_no: ln for ml in box.material_lists for s in ml.sheets for ln in s.lines}
    assert "栏杆-05" in lines, list(lines)
    assert (lines["栏杆-05"].width_mm, lines["栏杆-05"].height_mm, lines["栏杆-05"].qty) == (None, None, 1)
    assert "共 4 行" in box.files[0].note


# ---------------------------------------------------------------- sheets-2 / checkui-2：一边没写宽高

def test_a_row_left_blank_on_one_side_is_reported_and_not_counted_as_compared():
    a = _box("核对框 1", mls=[_ml({"1103": [("BL-1", 1000.0, 2000.0, 1), ("BL-2", 1200.0, 2400.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"1103": [("BL-1", 1000.0, 2000.0, 1), ("BL-2", None, None, 1)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    said = [f for f in findings if "没写宽高" in f.message]
    assert len(said) == 1 and "BL-2" in said[0].message and "核对框 2 没写宽高" in said[0].message, \
        [f.message for f in findings]
    assert said[0].severity == "warning" and said[0].item == "BL-2"
    assert pocket["box-piece-diff"]["compared"] == 1, "只比了 BL-1 的尺寸"
    text = _build(findings, ["box-piece-diff"])
    assert "发现 1 处问题" in text and "没发现问题" not in text, text
    # 没写宽高的那一行没有面积：合计面积不比（加起来等于把它当 0，「合计面积对不上」是假的），说一句
    assert not any("合计面积对不上" in f.message for f in findings), [f.message for f in findings]
    assert "合计面积没比（核对框 2 另有 1 个编号没写面积）" in pocket["box-total-diff"]["note"], pocket["box-total-diff"]


def test_the_same_rows_without_area_on_both_sides_leave_the_rest_of_the_area_comparable():
    """同一份表的两个版本，S 弧那几行两边都没面积：不算那几片接着比合计面积。"""
    rows = [("BL-1", 1000.0, 2000.0, 1), ("S-1", None, None, 1)]
    a = _box("核对框 1", mls=[_ml({"s": rows}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": rows})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    got = pocket["box-total-diff"]
    assert got["compared"] == 2 and "两边都没写面积的 1 个编号不算" in got["note"], got


def test_both_sides_blank_is_not_reported_but_is_not_counted_either():
    """S 弧那几片两边都没写宽高：不报，可也不许算进「逐片尺寸数量」，说明里点名。"""
    a = _box("核对框 1", mls=[_ml({"1104": [("栏杆-01", 1456.0, 1315.0, 1), ("栏杆-05", None, None, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"1104": [("栏杆-01", 1456.0, 1315.0, 1), ("栏杆-05", None, None, 1)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    got = pocket["box-piece-diff"]
    assert got["compared"] == 1 and got["skipped"] == 1, got
    assert "栏杆-05" in got["note"] and "两边都没写宽高" in got["note"], got


def test_all_pieces_blank_on_both_sides_says_the_size_was_not_compared():
    a = _box("核对框 1", mls=[_ml({"s": [("S-1", None, None, 1)]}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("S-1", None, None, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert any(f.rule_id == NOCOMPARE_ID and "两边都没写宽高" in f.message for f in findings), \
        [f.message for f in findings]


def test_the_drawing_side_without_sizes_is_said_once_as_not_compared():
    """图纸那一边没读出宽高（不是人漏填）：收成一句没核成，不逐片报提醒。"""
    d = _fake_drawing("a.dxf", figures=[_figure("D-1", None, None), _figure("D-2", None, None)])
    a = _box("核对框 1", drawings=[d], files=[_drawing_file("a.dxf")])
    b = _box("核对框 2", mls=[_ml({"s": [("D-1", 1000.0, 2000.0, 1), ("D-2", 1000.0, 2000.0, 1)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    info = [f for f in findings if "图上有 2 个编号没读出宽高" in f.message]
    assert len(info) == 1, [f.message for f in findings]
    # 尺寸一片都没比，数量比了（第二轮：记成「逐片数量」，不算进「逐片尺寸数量」）
    from bll.check.cross_box import QTY_ONLY_UNIT

    assert pocket["box-piece-diff"]["compared"] == 2 and pocket["box-piece-diff"]["unit"] == QTY_ONLY_UNIT
    text = _build(findings, ["box-piece-diff"], _tallies(pocket))
    line = next(ln for ln in text.splitlines() if "没核：" in ln)
    assert "图上 2 个编号没读出宽高" in line, line
    assert "逐片数量 2 个" in text and "逐片尺寸数量" not in text, text


def test_a_scan_row_whose_size_was_not_read_is_a_note_not_a_blank_cell():
    """扫描件 / 照片是视觉模型抄的（`BoxFile.by_model`）：宽高空着多半是没读出来，不是单据上没写——不报「没写宽高」。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"抄出的表1": [("BL-1", None, None, 1)]}, src="扫描.pdf")],
             files=[BoxFile(path="扫描.pdf", fmt="pdf_scan", doc_kind="material_list", read=True, by_model=True)])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert not any("没写宽高" in f.message for f in findings), [f.message for f in findings]
    note = [f for f in findings if "有 1 个编号没读出宽高" in f.message]
    assert len(note) == 1 and note[0].severity == "info" and "图上" not in note[0].message
    line = next(ln for ln in _build(findings, ["box-piece-diff"]).splitlines() if "没核：" in ln)
    assert "1 个编号没读出宽高" in line and "None" not in line, line


def test_the_s_arc_piece_is_not_counted_in_the_report(tmp_path):
    dxf = _drawing(tmp_path)
    xlsx = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    _run, text = _report([dxf], [xlsx])
    assert "没发现问题" in text, text
    assert "逐片尺寸数量 3 个" in text, text


def test_an_employee_leaving_a_size_blank_is_reported_end_to_end(tmp_path):
    dxf = _drawing(tmp_path, with_s_arc=False)
    rows = _good_rows()
    rows[0] = (INS, "立面玻璃1", None, None, None, 1, None)
    _run, text = _report([dxf], [_sheet(tmp_path, rows)])
    assert "玻璃编号「立面玻璃1」：核对框 2 没写宽高，核对框 1 是 3031×3592" in text, text
    assert "没发现问题" not in text, text


# ---------------------------------------------------------------- checkui-1：异形片另几条竖边认到多远

def _parallelogram(tmp_path, name="p.dxf"):
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "栏杆-23", 1456, 2892.76, outline=[(0, 0), (1456, 0), (1456, 2892.76), (0, 2450.69)],
              v_dims=[2450.69, 2892.76])
    return dd.save(doc, tmp_path / name)


def _one_row(tmp_path, h, name="t.xlsx"):
    return _sheet(tmp_path, [(LAM, "栏杆-23；异形", None, 1456, h, 1, None)], name=name)


def test_a_far_shorter_edge_of_a_shaped_piece_is_reported(tmp_path):
    """栏杆-23 图上两条竖边 2892.76 / 2450.69，员工写成短的那条 2451：原先几条竖边哪条都认，报「没发现问题」。"""
    _run, text = _report([_parallelogram(tmp_path)], [_one_row(tmp_path, 2451)])
    assert "玻璃编号「栏杆-23」尺寸对不上" in text, text
    assert "图上几条竖边 2892.76 / 2450.69" in text, text


def test_a_close_edge_of_a_shaped_piece_still_matches(tmp_path):
    """平行四边形的栏板 1141.19 / 1142.91 差 1.7 mm：员工取哪条都认（0.5% 以内）。"""
    dxf = _drawing(tmp_path, with_s_arc=False)
    _run, text = _report([dxf], [_sheet(tmp_path, _good_rows())])
    assert "没发现问题" in text and "栏杆玻璃11" not in text.split("其余")[0], text


def test_the_alt_height_ratio_comes_from_the_rule_parameters():
    from bll.check.cross_box import BoxIndex, Piece, _piece_diff

    def idx(label, h, alts=()):
        out = BoxIndex(label=label)
        out.pieces["X-1"] = [Piece(glass_no="X-1", width_mm=1000.0, height_mm=h, qty=1, src_kind="drawing",
                                   alt_sizes=[(1000.0, v) for v in alts], group="g", group_name="g")]
        return out

    a, b = idx("核对框 1", 2000.0, alts=[1800.0]), idx("核对框 2", 1800.0)
    section = {"box-piece-diff": dict(CFG["rules"]["box-piece-diff"])}
    assert any("尺寸对不上" in f.message for f in _piece_diff(a, b, section)), "缺省 0.5%：差 200 mm 照报"
    section["box-piece-diff"]["alt_height_ratio"] = 0.2
    assert not any("尺寸对不上" in f.message for f in _piece_diff(a, b, section)), "配成 20% 就认"


def test_the_shipped_template_matches_the_code_default_for_the_alt_height_ratio():
    import yaml

    from bll.check.cross_box import PIECE_DEFAULTS

    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    section = (tpl.get("rules") or {}).get("box-piece-diff") or {}
    # 模板里必须写着这一格（铁律 4：新加的限值进模板），且与代码缺省相等。原先 `section.get(键, 缺省)`，模板里没有这一格也照样过
    assert "alt_height_ratio" in section
    assert section["alt_height_ratio"] == PIECE_DEFAULTS["alt_height_ratio"]


# ---------------------------------------------------------------- checkui-4：弯钢半径漏填

def test_a_blank_bending_radius_in_a_sheet_with_radii_is_reported():
    a = _box("核对框 1", mls=[_ml({"图": [("栏杆-20", 1456.0, 1506.0, 1, 4597.0)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"2P": [("栏杆-19", 1456.0, 1342.0, 1, 4532.0), ("栏杆-20", 1456.0, 1506.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    said = [f for f in findings if "没写弯钢半径" in f.message]
    assert len(said) == 1 and "栏杆-20" in said[0].message and "R4597" in said[0].message, \
        [f.message for f in findings]
    assert said[0].severity == "warning"


def test_a_sheet_without_any_radius_is_not_flagged():
    a = _box("核对框 1", mls=[_ml({"图": [("栏杆-20", 1456.0, 1506.0, 1, 4597.0)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"表": [("栏杆-19", 1456.0, 1342.0, 1), ("栏杆-20", 1456.0, 1506.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert not any("弯钢半径" in f.message for f in findings), [f.message for f in findings]


# ---------------------------------------------------------------- checkui-5：没读出加工图编号

def test_no_drawing_number_in_the_table_is_said_as_not_read():
    from bll.check.engine import CheckContext
    from bll.check.rules import check_drawing_crossref

    ml = _ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})
    ctx = CheckContext(material_lists=[ml], drawings=[
        SimpleNamespace(path="节点图.dxf", readable=True, drawing_nos=["WS3-106", "WS3-107"], note="")])
    msgs = [f.message for f in check_drawing_crossref(ctx, {"severity": "warning"})]
    assert any("料单里没读出加工图编号" in m for m in msgs), msgs
    assert not any("没写加工图编号" in m for m in msgs), msgs


# ---------------------------------------------------------------- checkui-9：框的小结

def test_the_box_summary_does_not_count_an_unreadable_drawing_twice():
    good = _fake_drawing("好.dxf", readable=True)
    bad = _fake_drawing("坏.dxf", readable=False)
    box = Box(label="核对框 1", drawings=[good, bad],
              files=[_drawing_file("好.dxf", read=True), _drawing_file("坏.dxf", read=False, note="DXF 读不了。")])
    said = box.summary_text()
    assert said == "图纸 2 张（其中 1 张读不出文字）", said


# ---------------------------------------------------------------- critic-1：图纸一片都没参与逐片比对

_NO_CHANNEL = "这是 DWG，转成 DXF 那一步没成，图内文字读不出来，只有缩略图与版本号。本机还没有可用的 CAD 通道。"


def test_unreadable_drawings_are_reported_with_the_reason():
    names = ["1103.dwg", "2P.dwg"]
    drawings = [_fake_drawing(n, readable=False, note=_NO_CHANNEL) for n in names]
    a = _box("核对框 1", drawings=drawings, files=[_drawing_file(n, read=False, note=_NO_CHANNEL) for n in names])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, checked = compare_boxes([a, b], CFG, tally={})
    warn = [f for f in findings if f.severity == "warning" and "没读出来" in f.message]
    assert len(warn) == 1, [f.message for f in findings]
    msg = warn[0].message
    assert "2 张图纸" in msg and "1103.dwg" in msg and "2P.dwg" in msg and "本机还没有可用的 CAD 通道" in msg, msg
    text = _build(findings, checked)
    assert "发现 1 处问题" in text and "没发现问题" not in text, text


def test_a_drawing_without_numbered_glass_is_reported():
    """读出来了、图上一片带编号的玻璃都没有（编号表认不出、LibreDWG 转出的中文没解开）：原先照样「没发现问题」。"""
    d = _fake_drawing("变体.dxf", figures=[_figure("", 1000.0, 2000.0)],
                      details=SimpleNamespace(notes=["有 1 个外框里落着不止一张编号表（DUP-1、DUP-1），分不清标注是哪一片的，没读这几片。"]))
    a = _box("核对框 1", drawings=[d], files=[_drawing_file("变体.dxf")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    warn = [f for f in findings if f.severity == "warning" and "没读出带编号的玻璃" in f.message]
    assert len(warn) == 1 and "变体.dxf" in warn[0].message and "不止一张编号表" in warn[0].message, \
        [f.message for f in findings]
    assert warn[0].source_file == "变体.dxf"


def test_drawings_sharing_a_box_with_the_table_in_the_only_box_are_a_note():
    """口径 5 (c)（2026-11-09 第二轮）：只用了一个框（另一框空着）——「单框放料单加编号图」那种老用法——只是一句没核成，
    进「没核」那一行，不许多出提醒（第一轮按「别的框一样东西都没读出就报提醒」写的，主会话改了口径）。"""
    d = _fake_drawing("1103.dxf", figures=[_figure("BL-1", 1000.0, 2000.0)])
    ml = _ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})
    a = _box("核对框 1", mls=[ml], drawings=[d], files=[_drawing_file("1103.dxf"), BoxFile(path="表.xlsx", read=True)])
    empty = Box(label="核对框 2")
    findings, checked = compare_boxes([a, empty], CFG, tally={})
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    note = [f for f in findings if "和料单放在同一个框里" in f.message]
    assert len(note) == 1 and note[0].severity == "info" and "1103.dxf" in note[0].message, [f.message for f in findings]
    line = next(ln for ln in _build(findings, checked).splitlines() if "没核：" in ln)
    assert "图纸和料单放在同一个框里" in line, line


def test_the_not_checked_phrase_survives_brackets_in_the_drawing_names():
    """文件名里自己带括号（「1104-下沉庭院加工图2P（玻璃）.dxf」）：「没核」那一行照样说成「图纸和料单放在同一个框里」。"""
    names = ["1103（玻璃）.dxf", "1104-下沉庭院加工图2P（玻璃）.dxf"]
    drawings = [_fake_drawing(n, figures=[_figure(f"BL-{i}", 1000.0, 2000.0)]) for i, n in enumerate(names, 1)]
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})], drawings=drawings,
             files=[_drawing_file(n) for n in names] + [BoxFile(path="表.xlsx", read=True)])
    findings, checked = compare_boxes([a, Box(label="核对框 2")], CFG, tally={})
    line = next(ln for ln in _build(findings, checked).splitlines() if "没核：" in ln)
    assert "图纸和料单放在同一个框里" in line, line


def test_a_drawing_next_to_the_table_is_reported_when_the_other_box_has_pieces():
    """口径 5 (c)：图上给出了带编号的玻璃、因为和料单同框没参与，而另一个框里有逐片明细——报提醒（第一轮这里只是一句没核成）。"""
    d = _fake_drawing("编号图.dxf", figures=[_figure("BL-1", 1000.0, 2000.0)])
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})], drawings=[d],
             files=[_drawing_file("编号图.dxf"), BoxFile(path="表.xlsx", read=True)])
    ts = TaskSheet(source_file="任务单.pdf", task_no="JX260814016.1",
                   lines=[TaskLine(seq=1, glass_no="BL-1", width_mm=1000.0, height_mm=2000.0, qty=1)])
    b = _box("核对框 2", tss=[ts])
    findings, checked = compare_boxes([a, b], CFG, tally={})
    warn = [f for f in findings if "和料单放在同一个框里" in f.message]
    assert len(warn) == 1 and warn[0].severity == "warning" and "编号图.dxf" in warn[0].message,         [f.message for f in findings]


def test_a_drawing_next_to_the_table_is_a_note_when_the_other_box_has_no_pieces():
    """另一个框有东西、却没有逐片明细（只有价档的合同、只有图号的图）：不是 (c) 的提醒，只是一句没核成。"""
    d = _fake_drawing("编号图.dxf", figures=[_figure("BL-1", 1000.0, 2000.0)])
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})], drawings=[d],
             files=[_drawing_file("编号图.dxf"), BoxFile(path="表.xlsx", read=True)])
    node = _fake_drawing("节点图.dxf")
    node.drawing_nos = ["WS3-106"]
    b = _box("核对框 2", drawings=[node], files=[_drawing_file("节点图.dxf")])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert any("和料单放在同一个框里" in f.message and f.severity == "info" for f in findings),         [f.message for f in findings]
    assert not any("和料单放在同一个框里" in f.message and _real(f) for f in findings)


def test_a_drawing_that_did_take_part_is_not_reported():
    d = _fake_drawing("1103.dxf", figures=[_figure("BL-1", 1000.0, 2000.0)])
    a = _box("核对框 1", drawings=[d], files=[_drawing_file("1103.dxf")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert not any(_left_out_said(f.message) for f in findings), [f.message for f in findings]


# ---------------------------------------------------------------- critic-6：一张图纸对整本员工表

def _whole_table(extra_on_first_sheet=()):
    first = [("A-1", 1000.0, 2000.0, 1), ("A-2", 1100.0, 2000.0, 1)] + list(extra_on_first_sheet)
    other = [(f"B-{i}", 900.0, 1800.0, 1) for i in range(1, 9)]
    return _ml({"1103": first, "1104": other})


def test_other_sheets_of_the_table_are_one_note_not_a_different_batch():
    a = _box("核对框 1", mls=[_ml({"图": [("A-1", 1000.0, 2000.0, 1), ("A-2", 1100.0, 2000.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_whole_table()])
    pocket: dict = {}
    findings, checked = compare_boxes([a, b], CFG, tally=pocket)
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    assert not any("不是同一批" in f.message for f in findings)
    note = [f for f in findings if "另有 8 个编号在分表「1104」上" in f.message]
    assert len(note) == 1 and note[0].severity == "info", [f.message for f in findings]
    assert "「核对框 1」的 2 个编号在「核对框 2」里都有" in note[0].message
    assert pocket["box-piece-diff"]["compared"] == 2
    assert pocket["box-total-diff"]["compared"] >= 1 and "只算" in pocket["box-total-diff"]["note"]
    from schemas.order import CheckTally

    tallies = [CheckTally(rule_id=k, compared=v["compared"], skipped=v["skipped"], unit=v["unit"], note=v["note"])
               for k, v in pocket.items()]
    text = _build(findings, checked, tallies)
    assert "没发现问题" in text and "逐片尺寸数量 2 个" in text, text
    assert "「核对框 2」另有 8 个编号在别的分表上" in text, text


def test_an_extra_row_on_the_matched_sheet_is_still_reported_one_by_one():
    a = _box("核对框 1", mls=[_ml({"图": [("A-1", 1000.0, 2000.0, 1), ("A-2", 1100.0, 2000.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_whole_table(extra_on_first_sheet=[("A-3", 1200.0, 2000.0, 1)])])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert any("玻璃编号「A-3」只在「核对框 2」里有" in f.message and _real(f) for f in findings), \
        [f.message for f in findings]


def test_two_unrelated_batches_are_counted_with_examples_not_guessed_about():
    """一边多出一整批编号：收成一条、给总数与例子；2026-12-02 起不再猜「两边可能根本不是同一批玻璃」（用户「越简洁越好」）。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-101", 1000.0, 2000.0, 1)]}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"t": [(f"XX-{i:03d}", 1000.0, 2000.0, 1) for i in range(40)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert "「核对框 2」有 40 个玻璃编号在「核对框 1」里找不到：XX-000、XX-001、XX-002、XX-003、XX-004 等" \
        in [f.message for f in findings], [f.message for f in findings]
    assert not any("不是同一批" in f.message for f in findings)


# ---------------------------------------------------------------- critic-4：核对要求点名了几片

def test_named_pieces_that_all_match_open_with_no_problem_found(tmp_path):
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path, with_s_arc=False)
    xlsx = _sheet(tmp_path, _good_rows())
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False,
                                picks={xlsx: {"items": ["立面玻璃1", "栏杆玻璃28"]}})
    assert not run.error, run.error
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "这一次什么都没核成" not in text, text
    assert "没发现问题" in text and "逐片尺寸数量 2 个" in text, text
    assert "这 2 个编号「核对框 1」「核对框 2」里都有，比了尺寸、数量" in text, text


def test_named_pieces_with_only_the_quantity_asked_say_only_the_quantity(tmp_path):
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path, with_s_arc=False)
    xlsx = _sheet(tmp_path, _good_rows())
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False,
                                picks={xlsx: {"items": ["立面玻璃1"], "aspects": ["qty"]}})
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "这 1 个编号「核对框 1」「核对框 2」里都有，比了数量。" in text, text
    assert "没发现问题" in text, text
    # 只比了数量就说「逐片数量」，不算进「逐片尺寸数量」（2026-11-09 第二轮）
    assert "对上了：逐片数量 1 个" in text and "逐片尺寸数量" not in text, text


def test_a_named_piece_with_a_wrong_size_is_still_a_problem(tmp_path):
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path, with_s_arc=False)
    rows = _good_rows()
    rows[0] = (INS, "立面玻璃1", None, 3051, 3592, 1, None)
    xlsx = _sheet(tmp_path, rows)
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False,
                                picks={xlsx: {"items": ["立面玻璃1"]}})
    rows_ = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows_, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "发现 1 处问题" in text and "立面玻璃1" in text, text


def test_drawing_codes_count_as_present_for_the_coverage_line(tmp_path):
    """图纸上读出的玻璃也算「这个框里有」（原先只认料单与表格的行，图纸那一框一个编号都没有）。"""
    from bll.check import focus as focus_mod

    dxf = _drawing(tmp_path, with_s_arc=False)
    boxes = [read_box([dxf], label="核对框 1"), read_box([_sheet(tmp_path, _good_rows())], label="核对框 2")]
    cat = focus_mod.catalog_of(boxes)
    assert cat.piece_boxes() == ["核对框 1", "核对框 2"]
    assert cat.boxes_having("立面玻璃1") == ["核对框 1", "核对框 2"]


# ---------------------------------------------------------------- critic-8：「没核」里图纸读不出

def _unread(name: str, note: str) -> CheckFinding:
    return CheckFinding(rule_id="drawing-crossref", severity="info",
                        message=f"图纸「{name}」读不出文字内容（{note}），本次没参与图号核对", where=f"图纸 {name}")


def test_unreadable_drawings_collapse_into_one_phrase_with_the_reason():
    big = "这份 DWG 转成 DXF 后有 159 MB，超过自动读取的上限 80 MB，这一次没有读。"
    rows = [_unread(n, _NO_CHANNEL) for n in ("1103.dwg", "1104-下沉庭院加工图2P（玻璃）.dwg", "4P.dwg", "1F.dwg")]
    rows.append(_unread("平立面.dwg", big))
    text = _build(rows, ["drawing-crossref"])
    line = next(ln for ln in text.splitlines() if "没核：" in ln)
    assert "4 张图纸没读出来（本机还没有可用的 CAD 通道）" in line, line
    assert "1 张图纸没读出来（这份 DWG 转成 DXF 后有 159 MB，超过自动读取的上限 80 MB，这一次没有读）" in line, line
    assert "（这是 DWG；" not in line and line.count("（") == line.count("）"), line


def test_an_unknown_reason_is_not_cut_inside_brackets():
    rows = [CheckFinding(rule_id="x-rule", severity="info", message="甲表（第一张，第二张）没核，因为没有乙表")]
    line = next(ln for ln in _build(rows, ["x-rule"]).splitlines() if "没核：" in ln)
    assert "甲表（第一张，第二张）没核" in line, line


# ---------------------------------------------------------------- reader-13：详图与框外带编号的玻璃混在一张图上

def test_numbered_outlines_next_to_detail_frames_are_not_dropped_as_drawing_numbers(tmp_path):
    from bll.check.box_content import drawing_pieces
    from bll.drawings import open_any_drawing

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    for i, (no, w, h) in enumerate([("BL-101", 1500, 2400), ("BL-102", 1500, 2400), ("BL-103", 1800, 2400)]):
        x0, y0 = 6000 + i * 4000, 0
        pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
        for p, q in zip(pts, pts[1:] + pts[:1]):
            msp.add_line(p, q)
        dd.mtext(msp, x0 + w / 2, y0 + h / 2, no, 250)
        dd.lin_dim(msp, (x0, y0 + h), (x0 + w, y0 + h), vertical=False)
        dd.lin_dim(msp, (x0, y0), (x0, y0 + h), vertical=True)
    d = open_any_drawing(dd.save(doc, tmp_path / "mixed.dxf"), full=True)
    nos = {p["no"] for p in drawing_pieces(d)}
    assert {"A-1", "BL-101", "BL-102", "BL-103"} <= nos, nos


# ---------------------------------------------------------------- 真文件（docs/比对组/天津武清区示范区，不进 git）

WQ = ROOT / "docs" / "比对组" / "天津武清区示范区"
FOUR = ["1103天津武清区示范区1F-玻璃加工图.dwg", "1104-下沉庭院加工图2P（玻璃）.dwg",
        "1105-下沉庭院加工图4P（玻璃）.dwg", "1F玻璃加工图.dwg"]
EMP = WQ / "天津武清区示范区.xlsx"
S1, S2 = "1103天津武清区示范区1F", "1104-下沉庭院加工图2P"


def _have_real() -> bool:
    return EMP.is_file() and all((WQ / n).is_file() for n in FOUR)


def _have_cad() -> bool:
    try:
        from bll.dwg.channels import find_oda_converter

        return bool(find_oda_converter())
    except Exception:  # noqa: BLE001
        return False


real = pytest.mark.skipif(not _have_real(), reason="真样例（docs/比对组/天津武清区示范区）不在这台机器上")
real_cad = pytest.mark.skipif(not (_have_real() and _have_cad()), reason="真样例或 CAD 转换器不在这台机器上")


@pytest.fixture(scope="module")
def wq_drawings():
    """四份插件加工图读一次（DWG 要转 DXF，一份几秒），整个模块共用。"""
    return read_box([str(WQ / n) for n in FOUR], label="核对框 1")


def _as(box: Box, label: str) -> Box:
    return dataclasses.replace(box, label=label)


def _run_real(box1: Box, box2: Box) -> str:
    from bll.check.from_files import describe_boxes
    from bll.check.report_text import build

    rep = run_box_check([box1, box2])
    return build(rep.findings, checked_rules=rep.checked_rules, tallies=rep.tallies, scope=describe_boxes([box1, box2]))


def _edited(tmp_path, edits) -> str:
    wb = openpyxl.load_workbook(str(EMP))
    for sheet, cell, value in edits:
        wb[sheet][cell] = value
    out = tmp_path / "改过的.xlsx"
    wb.save(str(out))
    return str(out)


@real_cad
def test_real_four_drawings_against_the_employee_table_both_ways(wq_drawings):
    table = read_box([str(EMP)], label="核对框 2")
    text = _run_real(wq_drawings, table)
    assert "没发现问题" in text and "逐片尺寸数量 155 个" in text, text
    back = _run_real(_as(table, "核对框 1"), _as(wq_drawings, "核对框 2"))
    assert "没发现问题" in back and "逐片尺寸数量 155 个" in back, back


@real_cad
def test_real_three_edits_are_all_reported(wq_drawings, tmp_path):
    xlsx = _edited(tmp_path, [(S1, "D3", 3100), (S2, "C47", "R4000"), (S2, "F33", 2)])
    text = _run_real(wq_drawings, read_box([xlsx], label="核对框 2"))
    assert "玻璃编号「示范区1F-立面玻璃2」尺寸对不上" in text, text
    assert "玻璃编号「栏杆-20」弯钢半径对不上" in text, text
    assert "玻璃编号「栏杆-01」数量对不上" in text, text


@real_cad
def test_real_blank_size_and_blank_radius_are_reported(wq_drawings, tmp_path):
    xlsx = _edited(tmp_path, [(S1, "D3", None), (S1, "E3", None), (S2, "C47", None)])
    text = _run_real(wq_drawings, read_box([xlsx], label="核对框 2"))
    assert "玻璃编号「示范区1F-立面玻璃2」：核对框 2 没写宽高" in text, text
    assert "玻璃编号「栏杆-20」：核对框 2 没写弯钢半径" in text, text


@real_cad
def test_real_short_edge_and_copied_down_height_are_reported(wq_drawings, tmp_path):
    xlsx = _edited(tmp_path, [(S2, "E50", 2451), (S2, "E46", 1315)])
    text = _run_real(wq_drawings, read_box([xlsx], label="核对框 2"))
    assert "玻璃编号「栏杆-23」尺寸对不上" in text and "玻璃编号「栏杆-19」尺寸对不上" in text, text


@real_cad
def test_real_one_drawing_against_the_whole_table(wq_drawings):
    one = Box(label="核对框 1", files=[wq_drawings.files[0]], drawings=[wq_drawings.drawings[0]])
    text = _run_real(one, read_box([str(EMP)], label="核对框 2"))
    assert "不是同一批" not in text, text
    assert "没发现问题" in text and "逐片尺寸数量 39 个" in text, text


@real
def test_real_drawings_without_a_cad_channel_are_named_with_the_reason(monkeypatch):
    from bll.dwg import channels, libredwg

    monkeypatch.setattr(channels, "find_oda_converter", lambda *a, **k: "")
    monkeypatch.setattr(libredwg, "AUTO_FIND", False)
    drawings = read_box([str(WQ / n) for n in FOUR], label="核对框 1")
    if any(f.read for f in drawings.files):
        pytest.skip("这台机器的 dwg.yaml 里配了转换器路径，关不掉")
    text = _run_real(drawings, read_box([str(EMP)], label="核对框 2"))
    assert "没发现问题" not in text, text
    assert "4 张图纸" in text and "没读出来：本机还没有可用的 CAD 通道" in text, text
    assert "（这是 DWG；" not in text, text

# ================================================================ 第二轮（2026-11-09，主会话口径 5 / 6 / 7 + 复核那几条）

_S_A = [(f"A-{i}", 1000.0 + i, 2000.0, 1) for i in range(1, 6)]
_S_B = [(f"B-{i}", 900.0 + i, 1800.0, 2) for i in range(1, 9)]


# ---------------------------------------------------------------- 口径 6：只有被查那一侧整张多出来、范本是子集才收成一句

def test_a_whole_sheet_missing_on_the_checked_side_is_still_reported():
    """范本两张分表、被查只有第一张（员工漏勾了一张表 / 删了一张）：照改动之前逐个报，合计照算全部（复核 blocker）。"""
    a = _box("核对框 1", mls=[_ml({"1-玻璃单": _S_A, "4-南立面": _S_B}, src="范本.xlsx")])
    b = _box("核对框 2", mls=[_ml({"1-玻璃单": _S_A}, src="被查.xlsx")])
    pocket: dict = {}
    findings, checked = compare_boxes([a, b], CFG, tally=pocket)
    errors = [f for f in findings if f.severity == "error" and "找不到" in f.message]
    assert len(errors) == 1 and "「核对框 1」有 8 个玻璃编号在「核对框 2」里找不到" in errors[0].message, \
        [f.message for f in findings]
    assert "不是同一批" not in errors[0].message, "被查那 5 个编号范本里都有，不说「可能根本不是同一批」"
    assert any("合计片数对不上：核对框 1 共 21 片，核对框 2 共 5 片" in f.message for f in findings), \
        [f.message for f in findings]
    assert not any("另有" in f.message and "在分表" in f.message for f in findings)
    assert "只算" not in pocket["box-total-diff"]["note"], pocket["box-total-diff"]
    text = _build(findings, checked, _tallies(pocket))
    assert "没发现问题" not in text, text


def test_a_task_sheet_covering_one_sheet_of_the_list_is_still_reported():
    """料单两张分表 × 任务单只下了第一张：任务单整张分表没下是真问题，照改动之前报。"""
    a = _box("核对框 1", mls=[_ml({"1-玻璃单": _S_A, "4-南立面": _S_B}, src="料单.xlsx")])
    ts = TaskSheet(source_file="任务单.pdf", task_no="JX260814016.1",
                   lines=[TaskLine(seq=i + 1, glass_no=no, width_mm=w, height_mm=h, qty=q)
                          for i, (no, w, h, q) in enumerate(_S_A)])
    b = _box("核对框 2", tss=[ts])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert any(f.severity == "error" and "「核对框 1」有 8 个玻璃编号在「核对框 2」里找不到" in f.message
               for f in findings), [f.message for f in findings]
    assert any("合计片数对不上" in f.message for f in findings)


def test_a_renumbered_sheet_is_reported_on_both_sides():
    """员工把一整张图的编号换了写法（1F玻璃-1A 写成 1F-1A）：两边各有一组对不上，照改动之前逐个报，不收成两句没核成。"""
    a = _box("核对框 1", mls=[_ml({"1103": _S_A, "1F": [("F-1", 900.0, 1800.0, 1), ("F-2", 900.0, 1800.0, 1)]},
                                 src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"1103": _S_A, "1F": [("G-1", 900.0, 1800.0, 1), ("G-2", 900.0, 1800.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    msgs = [f.message for f in findings if f.severity == "error"]
    for no, side in (("F-1", "核对框 1"), ("F-2", "核对框 1"), ("G-1", "核对框 2"), ("G-2", "核对框 2")):
        assert any(f"玻璃编号「{no}」只在「{side}」里有" in m for m in msgs), msgs
    assert not any("另有" in f.message and "在分表" in f.message for f in findings), [f.message for f in findings]


def test_a_checked_side_that_only_adds_whole_sheets_still_collapses():
    """被查多出来的整张分表、范本那几片被查里都有：照旧收成一句没核成（一张图纸对整本员工表），合计只算对得上的那张。"""
    a = _box("核对框 1", mls=[_ml({"图": _S_A}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"1103": _S_A, "1104": _S_B})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    assert not [f for f in findings if _real(f)], [f.message for f in findings]
    assert any("「核对框 2」另有 8 个编号在分表「1104」上" in f.message for f in findings)
    assert "只算「核对框 2」的分表「1103」" in pocket["box-total-diff"]["note"], pocket["box-total-diff"]


@real_cad
def test_real_four_drawings_against_three_ticked_sheets_report_the_missing_drawing(wq_drawings):
    """真文件（复核 blocker 的原样）：四份加工图放框 1，员工表只勾了三张（1F 那张没勾）——1F 那 10 片与合计片数都要报出来。"""
    names = openpyxl.load_workbook(str(EMP), read_only=True).sheetnames
    three = [n for n in names if "1F玻璃" not in n]
    text = _run_real(wq_drawings, read_box([str(EMP)], label="核对框 2", sheets={str(EMP): three}))
    assert "没发现问题" not in text, text
    assert "发现 11 处问题" in text, text
    assert "玻璃编号「1F玻璃-1A」只在「核对框 1」里有" in text, text
    assert "合计片数对不上：核对框 1 共 166 片，核对框 2 共 156 片" in text, text


# ---------------------------------------------------------------- 口径 5：图纸没参与逐片比对，三种情形

def test_unreadable_drawings_next_to_the_table_in_the_only_box_are_reported():
    """(a) 不论同框有什么都报：读不出的 DWG 和员工表一起进了框 1（明言AI 不点名编号时就这样），另一框空着（复核 s4 / s12）。"""
    names = ["1103.dwg", "2P.dwg"]
    drawings = [_fake_drawing(n, readable=False, note=_NO_CHANNEL) for n in names]
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})], drawings=drawings,
             files=[_drawing_file(n, read=False, note=_NO_CHANNEL) for n in names] + [BoxFile(path="表.xlsx", read=True)])
    findings, checked = compare_boxes([a, Box(label="核对框 2")], CFG, tally={})
    warn = [f for f in findings if f.severity == "warning" and "没读出来：" in f.message]
    assert len(warn) == 1 and "本机还没有可用的 CAD 通道" in warn[0].message, [f.message for f in findings]
    assert "发现 1 处问题" in _build(findings, checked)


def test_a_box_of_only_unreadable_drawings_is_said_once_in_the_not_checked_line():
    """「没核」那一行不把读不出的图纸说两遍：「N 张图纸没读出来（原因）」说过了，就不再接「N 份文件都没读出来」。"""
    names = ["1103.dwg", "2P.dwg"]
    a = _box("核对框 1", drawings=[_fake_drawing(n, readable=False, note=_NO_CHANNEL) for n in names],
             files=[_drawing_file(n, read=False, note=_NO_CHANNEL) for n in names])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, checked = compare_boxes([a, b], CFG, tally={})
    assert not any("份文件都没读出可核对的内容" in f.message for f in findings), [f.message for f in findings]
    rows = findings + [_unread(n, _NO_CHANNEL) for n in names]
    line = next(ln for ln in _build(rows, checked).splitlines() if "没核：" in ln)
    assert "2 张图纸没读出来（本机还没有可用的 CAD 通道）" in line and "份文件都没读出来" not in line, line


def test_unreadable_drawings_stay_in_the_report_when_only_a_few_pieces_are_named():
    """点名了几片、图纸又没读出来：「没读出来：」那条提醒照摆（它不带编号，原先被当成「不在这次要求里」藏掉，
    报告只写「另有 1 处问题不在这次要求里」，为什么没比成一个字都看不到）。"""
    from bll.check import focus as focus_mod

    names = ["1103.dwg", "2P.dwg"]
    a = _box("核对框 1", drawings=[_fake_drawing(n, readable=False, note=_NO_CHANNEL) for n in names],
             files=[_drawing_file(n, read=False, note=_NO_CHANNEL) for n in names])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1), ("BL-2", 1000.0, 2000.0, 1)]})])
    boxes = [a, b]
    findings, _ = compare_boxes(boxes, CFG, tally={})
    cat = focus_mod.catalog_of(boxes)
    got = focus_mod.apply(findings, [], focus_mod.parse("只核 BL-1", cat), cat, CFG)
    assert any("没读出来：" in f.message for f in got.findings), [f.message for f in got.findings]
    assert got.hidden == 0, got.lines


def test_a_box_with_an_unreadable_scan_still_says_the_files_were_not_read():
    """读不出的不全是图纸（还有一份扫描件）：「N 份文件都没读出来」照说。"""
    a = _box("核对框 1", drawings=[_fake_drawing("1103.dwg", readable=False, note=_NO_CHANNEL)],
             files=[_drawing_file("1103.dwg", read=False, note=_NO_CHANNEL),
                    BoxFile(path="扫描.pdf", fmt="pdf_scan", read=False, note="扫描件读不出")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert any("「核对框 1」里的 2 份文件都没读出可核对的内容" in f.message for f in findings), [f.message for f in findings]


def _node(name: str = "节点图.dxf", nos=("WS3-106", "WS3-107"), figures=()):
    d = _fake_drawing(name, figures=figures)
    d.drawing_nos = list(nos)
    return d


def test_a_node_drawing_with_only_drawing_numbers_is_not_a_warning():
    """(b) 的例外：只读出图号、图上一片玻璃都没有（节点图、加工图），料单没读出加工图编号——老用法「料单 × 节点图 对图号」
    不多出提醒（图号没得比由 drawing-crossref 在「没核」里说）。"""
    a = _box("核对框 1", drawings=[_node()], files=[_drawing_file("节点图.dxf")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert not any(_left_out_said(f.message) for f in findings), [f.message for f in findings]


def test_a_drawing_that_took_part_in_the_drawing_number_check_is_not_a_warning():
    """(b)：图上的图号和料单的加工图编号对上了（参加了图号核对，T6 料单 × 加工图那种）：不报。"""
    d = _node("加工图.dxf", nos=("BLJG-101",), figures=[_figure("", 1000.0, 2000.0)])
    ml = MaterialList(source_file="料单.xlsx", sheets=[MaterialSheet(sheet_name="s", lines=[
        MaterialLine(seq=1, glass_no="BL-1", width_mm=1000.0, height_mm=2000.0, qty=1, drawing_no="BLJG-101")])])
    a = _box("核对框 1", mls=[ml])
    b = _box("核对框 2", drawings=[d], files=[_drawing_file("加工图.dxf")])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    assert not any(_left_out_said(f.message) for f in findings), [f.message for f in findings]


def test_a_shaped_drawing_without_numbers_is_a_warning_even_beside_a_used_one():
    """(b)：图上读出了玻璃轮廓、却一片编号都没认出来（编号表改了表头），同框另一份图纸参与了也照报提醒
    （第一轮那里只是一句没核成；主会话口径 5 不分同框有没有别的图纸）。"""
    bad = _node("变体.dxf", nos=("WS3-101",), figures=[_figure("", 1000.0, 2000.0)])
    good = _fake_drawing("1103.dxf", figures=[_figure("A-1", 1000.0, 2000.0)])
    a = _box("核对框 1", drawings=[bad, good], files=[_drawing_file("变体.dxf"), _drawing_file("1103.dxf")])
    b = _box("核对框 2", mls=[_ml({"s": [("A-1", 1000.0, 2000.0, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    warn = [f for f in findings if "没读出带编号的玻璃" in f.message]
    assert len(warn) == 1 and warn[0].severity == "warning" and "变体.dxf" in warn[0].message, \
        [f.message for f in findings]


def test_a_text_pdf_that_gave_nothing_is_named_as_a_pdf_not_a_drawing():
    """员工尺寸表打印成的 PDF（判成文字版）什么都没读出：报提醒，照它是什么叫「PDF」，不叫「图纸」（第二轮第 6 条）。"""
    good = _fake_drawing("加工图.dxf", figures=[_figure("A-1", 1000.0, 2000.0)])
    a = _box("核对框 1", drawings=[good], files=[_drawing_file("加工图.dxf")])
    pdf = _fake_drawing("尺寸表.pdf")
    b = _box("核对框 2", drawings=[pdf], files=[BoxFile(path="尺寸表.pdf", fmt="pdf_text", doc_kind="drawing",
                                                         read=True, note="这份 PDF 有文字层，读出 2 行、2 页。")])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    warn = [f for f in findings if "没读出带编号的玻璃" in f.message]
    assert len(warn) == 1 and warn[0].severity == "warning", [f.message for f in findings]
    assert "「核对框 2」里的 PDF「尺寸表.pdf」上没读出带编号的玻璃" in warn[0].message, warn[0].message
    assert "图纸" not in warn[0].message, warn[0].message


def test_the_box_summary_calls_a_text_pdf_a_pdf():
    """框的小结同一个叫法：判成文字版的 PDF 数成「PDF 1 份」，不数成「图纸 1 张」（第二轮第 6 条）。"""
    pdf = _fake_drawing("尺寸表.pdf")
    box = Box(label="核对框 2", drawings=[pdf, _fake_drawing("加工图.dxf")],
              files=[BoxFile(path="尺寸表.pdf", fmt="pdf_text", doc_kind="drawing", read=True),
                     _drawing_file("加工图.dxf")])
    assert box.summary_text() == "图纸 1 张、PDF 1 份", box.summary_text()


# ---------------------------------------------------------------- 只比了数量：「逐片数量」，不说「什么都没核成」

def test_all_pieces_blank_on_both_sides_count_as_quantities_compared():
    from bll.check.cross_box import QTY_ONLY_UNIT

    rows = [("S-1", None, None, 1), ("S-2", None, None, 2)]
    a = _box("核对框 1", mls=[_ml({"s": rows}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": rows})])
    pocket: dict = {}
    findings, checked = compare_boxes([a, b], CFG, tally=pocket)
    assert pocket["box-piece-diff"]["compared"] == 2 and pocket["box-piece-diff"]["unit"] == QTY_ONLY_UNIT
    text = _build(findings, checked, _tallies(pocket))
    assert "没发现问题" in text and "这一次什么都没核成" not in text, text
    assert "逐片数量 2 个" in text and "逐片尺寸数量" not in text, text
    line = next(ln for ln in text.splitlines() if "没核：" in ln)
    assert "2 个编号两边都没写宽高，尺寸没比" in line, line


def test_named_s_arcs_say_only_the_quantity_was_compared(tmp_path):
    """核对要求只点了 S 弧（两边都没写宽高）：开头不说「这一次什么都没核成」，对上了「逐片数量 1 个」，与 coverage 不打架（复核 s13）。"""
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path)
    xlsx = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False, focus_text="只核 栏杆-05")
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "这一次什么都没核成" not in text and "没发现问题" in text, text
    assert "对上了：逐片数量 1 个" in text and "逐片尺寸数量" not in text, text
    assert "这 1 个编号「核对框 1」「核对框 2」里都有，比了数量（有一边没有宽高，尺寸没比）。" in text, text


def test_named_s_arcs_with_only_the_size_asked_compared_nothing(tmp_path):
    """只核 S 弧的尺寸：尺寸一片都没比成，数量又不在要求里——不许拿数量顶成「对上了」，开头照实说什么都没核成。"""
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path)
    xlsx = _sheet(tmp_path, _good_rows(), s_rows=[(f"{LAM}S弧", "栏杆-05", None, None, None, 1, None)])
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False,
                                focus_text="只核 栏杆-05 的尺寸")
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "对上了" not in text, text
    assert "这 1 个编号「核对框 1」「核对框 2」里都有，一样都没比成（有一边没有宽高，尺寸没比）。" in text, text


def test_coverage_says_how_many_pieces_had_their_radius_compared(tmp_path):
    """点名的几片里只有一片是弯的：写「1 片的弯钢半径」，不说成每一片都比了半径（第二轮第 5 条）。"""
    from bll.check import from_files, orchestrate

    dxf = _drawing(tmp_path, with_s_arc=False)
    xlsx = _sheet(tmp_path, _good_rows())
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [xlsx])], use_ai=False,
                                picks={xlsx: {"items": ["立面玻璃1", "栏杆玻璃28"]}})
    rows = [f.model_dump() for f in run.report.findings]
    text = orchestrate.report_text(rows, rules=run.report.checked_rules, tallies=run.report.tallies,
                                   scope=from_files.describe_boxes(run.boxes), focus_lines=run.focus_lines)
    assert "这 2 个编号「核对框 1」「核对框 2」里都有，比了尺寸、数量、1 片的弯钢半径。" in text, text


# ---------------------------------------------------------------- 口径 7：只写了宽或只写了高

@pytest.mark.parametrize("w, h, said", [(1000.0, None, "没写高"), (None, 2000.0, "没写宽"), (None, None, "没写宽高")])
def test_a_half_written_size_names_what_is_missing(w, h, said):
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", w, h, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    got = [f.message for f in findings if f.item == "BL-1" and f.severity == "warning"]
    assert got == [f"玻璃编号「BL-1」：核对框 2 {said}，核对框 1 是 1000×2000"], [f.message for f in findings]


def test_both_sides_half_written_are_said_as_not_fully_written():
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, None, 1)]}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, None, 1)]})])
    pocket: dict = {}
    findings, checked = compare_boxes([a, b], CFG, tally=pocket)
    assert any("两边都没写全宽高" in f.message for f in findings), [f.message for f in findings]
    assert "两边都没写全宽高、只比了数量的：BL-1" in pocket["box-piece-diff"]["note"], pocket["box-piece-diff"]
    line = next(ln for ln in _build(findings, checked, _tallies(pocket)).splitlines() if "没核：" in ln)
    assert "1 个编号两边都没写全宽高，尺寸没比" in line, line


# ================================================================ 第三轮（2026-11-09，每一条拿第二轮之后的写法跑过是红的）

# ---------------------------------------------------------------- 只写了一格的行，写了的那一格照比

@pytest.mark.parametrize("w, h, said", [(1210.0, None, "没写高、宽是 1210"), (None, 2500.0, "没写宽、高是 2500")])
def test_a_half_written_size_that_is_wrong_says_the_written_number(w, h, said):
    """宽写成 1210、高空着（容差 1 mm）：原先只说「没写高」，和宽写对时一字不差；现在把写着的数说出来，级别跟这条规则走。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-2", 1200.0, 2400.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-2", w, h, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    got = [f for f in findings if f.item == "BL-2"]
    assert [f.message for f in got] == [f"玻璃编号「BL-2」：核对框 2 {said}，核对框 1 是 1200×2400"], \
        [f.message for f in findings]
    assert got[0].severity == "error" and got[0].actual == f"核对框 2：{said}", got[0]


def test_a_half_written_size_within_tolerance_keeps_the_plain_reminder():
    """写着的那一格在容差里（1200.5 对 1200，容差 1 mm）：照旧是「没写高」那一句提醒，不摆数。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-2", 1200.0, 2400.0, 1)]}, src="图.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-2", 1200.5, None, 1)]})])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    got = [f for f in findings if f.item == "BL-2"]
    assert [(f.message, f.severity) for f in got] == [("玻璃编号「BL-2」：核对框 2 没写高，核对框 1 是 1200×2400", "warning")]


def test_the_template_side_half_written_and_wrong_is_said_on_that_side():
    """范本那一侧只写了宽、宽又写错了：说的是范本那一框，落点也指它（同「没写宽高」那一句）。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-2", 1210.0, None, 1)]}, src="范本.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-2", 1200.0, 2400.0, 1)]}, src="被查.xlsx")])
    findings, _ = compare_boxes([a, b], CFG, tally={})
    got = [f for f in findings if f.item == "BL-2"]
    assert [f.message for f in got] == ["玻璃编号「BL-2」：核对框 1 没写高、宽是 1210，核对框 2 是 1200×2400"], \
        [f.message for f in findings]
    assert got[0].source_file == "范本.xlsx", got[0]


def test_a_half_written_height_is_checked_against_the_odd_shaped_edges():
    """图上异形片几条竖边：只写了高的那一行，高是图上那条主高照对；写成离主高远的另一条边（2451）照报，并摆出几条竖边。"""
    from bll.dwg.features import Figure

    detail = SimpleNamespace(heights=[2893.0, 2451.0])
    fig = Figure(glass_no="栏杆-23", width=1456.0, height=2893.0, qty=1, shape="异形", detail=detail)
    a = _box("核对框 1", drawings=[_fake_drawing("2P.dxf", figures=[fig])], files=[_drawing_file("2P.dxf")])
    for h, want in ((2893.4, None), (2451.0, "玻璃编号「栏杆-23」：核对框 2 没写宽、高是 2451，核对框 1 是 1456×2893"
                                              "（核对框 1 图上几条竖边 2893 / 2451）")):
        b = _box("核对框 2", mls=[_ml({"s": [("栏杆-23", None, h, 1)]})])
        findings, _ = compare_boxes([a, b], CFG, tally={})
        got = [f for f in findings if f.item == "栏杆-23"]
        if want is None:
            assert [(f.message, f.severity) for f in got] == \
                [("玻璃编号「栏杆-23」：核对框 2 没写宽，核对框 1 是 1456×2893", "warning")], [f.message for f in findings]
        else:
            assert [f.message for f in got] == [want] and got[0].severity == "error", [f.message for f in findings]


def test_both_sides_half_written_with_different_widths_are_reported():
    """两边都只写了宽、宽差 10 mm：原先只记一句「两边都没写全宽高」，现在两边都写了的那一格照比。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1200.0, None, 1)]}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1210.0, None, 1)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    got = [f for f in findings if f.item == "BL-1"]
    assert [f.message for f in got] == [
        "玻璃编号「BL-1」宽对不上：核对框 1 是 1200，核对框 2 是 1210（核对框 1 没写高，核对框 2 没写高）"], \
        [f.message for f in findings]
    assert got[0].severity == "error", got[0]
    assert "两边都没写全宽高、只比了数量的" not in pocket["box-piece-diff"]["note"], pocket["box-piece-diff"]


@pytest.mark.parametrize("w2, want", [
    (1210.0, "这 1 个编号「核对框 1」「核对框 2」里都有，比了数量（有一边只写了宽或高，只比了写着的那一格）。"),
    (None, "这 1 个编号「核对框 1」「核对框 2」里都有，比了数量（有一边没有宽高，尺寸没比）。"),
])
def test_coverage_says_only_the_written_one_was_compared_for_a_half_written_piece(w2, want):
    """点名一片只写了宽的：写着的那一格比过了（对不上就报），coverage 不再说「尺寸没比」；宽高都空着的照旧（第三轮）。"""
    from bll.check import focus as F

    boxes = [_box("核对框 1", mls=[_ml({"s": [("BL-2", 1200.0, 2400.0, 1)]}, src="图.xlsx")]),
             _box("核对框 2", mls=[_ml({"s": [("BL-2", w2, None, 1)]})])]
    cat = F.catalog_of(boxes)
    assert F._compared_said(F.parse("只核 BL-2", cat), cat) == want


@real_cad
def test_real_a_wrong_width_with_a_blank_height_says_the_width(wq_drawings, tmp_path):
    xlsx = _edited(tmp_path, [(S1, "D3", 3100), (S1, "E3", None)])
    text = _run_real(wq_drawings, read_box([xlsx], label="核对框 2"))
    assert "玻璃编号「示范区1F-立面玻璃2」：核对框 2 没写高、宽是 3100，核对框 1 是 3031×3592" in text, text


# ---------------------------------------------------------------- 文字版 PDF 读成料单：说明里不接图纸读法那半句

def _fake_pdf_reading(monkeypatch, *, drawing_nos=(), images=()):
    """`_read_document_pdf` 里读图纸、读内容、划表那几步打桩：图纸读法那一句是「读出 2 行、2 页」，划出来的是 70 行料单。"""
    from bll import drawings as _drawings
    from bll.check import box_content

    doc = SimpleNamespace(path="尺寸表.pdf", readable=True, features=None, pieces=None, details=None,
                          drawing_nos=list(drawing_nos), note="这份 PDF 有文字层，读出 2 行、2 页。")
    monkeypatch.setattr(_drawings, "open_any_drawing", lambda *a, **k: doc)
    monkeypatch.setattr(box_content, "read_content",
                        lambda *a, **k: SimpleNamespace(ok=True, text="x", grids=[("p1", [["a"]])], images=list(images)))
    monkeypatch.setattr(box_content, "usable_grids", lambda grids: list(grids))
    ml = _ml({"第 1 页": [(f"A-{i}", 1000.0, 2000.0, 1) for i in range(70)]}, src="尺寸表.pdf")
    monkeypatch.setattr(box_content, "split_grids", lambda grids, *, source: (ml, [], "料单 70 行"))


@pytest.mark.parametrize("lead, nos, want", [
    ("", (), "料单 70 行。"),
    ("按生产任务单读出 2 张，但一行明细都没有，不当任务单用；", (), "按生产任务单读出 2 张，但一行明细都没有，不当任务单用；料单 70 行。"),
    ("", ("WS3-101", "WS3-102"), "料单 70 行；文字里有 2 个图号。"),
])
def test_a_text_pdf_read_as_a_material_list_drops_the_drawing_reader_half(monkeypatch, lead, nos, want):
    """员工尺寸表打印成的 PDF：原先写「这份 PDF 有文字层，读出 2 行、2 页；料单 70 行。」，「2 行」是 pdfium 数的文字行，
    和「70 行」放在一起读着矛盾。读成料单时只说料单（前面那句「不当任务单用」照留，文字里的图号照说个数）。"""
    from bll.check import from_files

    _fake_pdf_reading(monkeypatch, drawing_nos=nos)
    box = Box(label="核对框 2")
    from_files._read_document_pdf(box, Path("尺寸表.pdf"), Path("尺寸表.pdf"), "pdf_text", lead=lead)
    assert box.files[-1].doc_kind == "material_list" and box.files[-1].note == want, box.files[-1].note


def test_a_text_pdf_that_is_not_a_material_list_keeps_the_drawing_reader_note(monkeypatch):
    """没读成料单的照旧（图纸读法那一句是这一份唯一的说明）。"""
    from bll import drawings as _drawings
    from bll.check import box_content, from_files

    doc = SimpleNamespace(path="说明.pdf", readable=True, features=None, pieces=None, details=None, drawing_nos=[],
                          note="这份 PDF 有文字层，读出 12 行、1 页。")
    monkeypatch.setattr(_drawings, "open_any_drawing", lambda *a, **k: doc)
    monkeypatch.setattr(box_content, "read_content",
                        lambda *a, **k: SimpleNamespace(ok=True, text="x", grids=[], images=[]))
    monkeypatch.setattr(box_content, "usable_grids", lambda grids: list(grids))
    monkeypatch.setattr(box_content, "split_grids", lambda grids, *, source: (None, [], ""))
    box = Box(label="核对框 2")
    from_files._read_document_pdf(box, Path("说明.pdf"), Path("说明.pdf"), "pdf_text")
    assert box.files[-1].note == "这份 PDF 有文字层，读出 12 行、1 页。", box.files[-1].note


@real
def test_real_the_employee_pdf_note_says_only_the_material_list():
    pdf = WQ / "武清区示范区第一批东立面，下沉庭院.pdf"
    if not pdf.is_file():
        pytest.skip("员工尺寸表打成的 PDF 不在这台机器上")
    box = read_box([str(pdf)], label="核对框 2")
    note = box.files[-1].note
    assert note.startswith("料单 70 行") and "有文字层，读出" not in note, note


# ---------------------------------------------------------------- 料单的几条解析提示拼成一句：不出「。；」

def test_parser_warnings_are_joined_without_doubled_full_stops(monkeypatch):
    from bll.check import from_files
    from bll.sources import importer

    ml = _ml({"s": [("A-1", 1000.0, 2000.0, 1)]}, src="表.xlsx")
    ml.warnings = ["「s」表里 4 格是公式、没有缓存值（2 行的宽/高/面积因此缺失）。", "「s」表的合计对不上（1 片对 2 片）。"]
    monkeypatch.setattr(importer, "_sniff_xls", lambda path, kind, **_kw: ("material_list", ml))
    monkeypatch.setattr(from_files, "_material_with_unsized", lambda path, parsed: parsed)
    box = Box(label="核对框 2")
    from_files._read_sheet(box, Path("表.xlsx"), "xlsx")
    note = box.files[-1].note
    assert "。；" not in note and "。。" not in note and note.endswith("。"), note
    assert "（2 行的宽/高/面积因此缺失）；「s」表的合计对不上（1 片对 2 片）。" in note, note


# ---------------------------------------------------------------- 第三轮（主会话）：没写数量的行不当 0 加进合计片数

def test_a_row_without_quantity_on_one_side_leaves_the_piece_total_uncompared():
    """料单组第三轮放进来了合计下面写全了宽高、数量空着的一片（组2 那种排法）：原先合计片数把它当 0 加，
    报「合计片数对不上：3 对 2」，那是替原件编了一个数。现在一边有、一边没有数量时合计片数不比，说一句（同面积那一条）。"""
    a = _box("核对框 1", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1), ("BL-2", 1200.0, 2400.0, 2)]}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": [("BL-1", 1000.0, 2000.0, 1), ("BL-2", 1200.0, 2400.0, None)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    assert not any("合计片数对不上" in f.message for f in findings), [f.message for f in findings]
    assert "合计片数没比（核对框 2 另有 1 个编号没写数量）" in pocket["box-total-diff"]["note"], pocket["box-total-diff"]
    assert pocket["box-total-diff"]["skipped"] >= 1


def test_the_same_rows_without_quantity_on_both_sides_leave_the_rest_of_the_piece_total_comparable():
    rows = [("BL-1", 1000.0, 2000.0, 1), ("BL-2", 1200.0, 2400.0, None)]
    a = _box("核对框 1", mls=[_ml({"s": rows}, src="a.xlsx")])
    b = _box("核对框 2", mls=[_ml({"s": rows + [("BL-3", 900.0, 900.0, 3)]})])
    pocket: dict = {}
    findings, _ = compare_boxes([a, b], CFG, tally=pocket)
    said = [f.message for f in findings if "合计片数对不上" in f.message]
    assert said and "共 1 片" in said[0] and "共 4 片" in said[0], [f.message for f in findings]
    assert "两边都没写数量的 1 个编号不算" in pocket["box-total-diff"]["note"], pocket["box-total-diff"]
