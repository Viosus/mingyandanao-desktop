# -*- coding: utf-8 -*-
"""幕墙立面图 → 玻璃尺寸统计（2026-09-29 用户：「s1 配置楼的玻璃尺寸统计是给 claude 平立面图做的，
现在要让 qwen 也能实现一样的功能」）。

读数在 `bll/dwg/elevation.py`（零模型），语义在 `bll/formats/glass_takeoff.py`（qwen，碰不到数字）。
这里用一张合成的立面图把每条判据钉住；真图（samples 里那份 S1 配套楼）有就跑一遍金标准，
和 Claude 那份逐项比（配置 + 宽 + 高 + 块数）。零联网：qwen 一律打桩。
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg import elevation as E  # noqa: E402
from bll.formats import glass_takeoff as G  # noqa: E402

RAIL = "8+1.52PVB+8mm 超白钢化夹层玻璃(玻璃栏板)"
IGU = "12(Low-E双银)+12Ar+12mm 超白中空钢化玻璃(暖边)"
DOOR = "8+1.52PVB+8mm 超白钢化夹层玻璃"
TRANSOM = "8(Low-E双银)+12Ar+8mm 超白中空钢化玻璃(暖边)"
ALU = "2.5mm月光米黄仿石铝板"
LEGEND = (("ANSI31", RAIL), ("ANSI32", IGU), ("ANSI33", ALU), ("ANSI34", DOOR), ("ANSI35", TRANSOM))


def _hatch(space, pattern: str, x0, y0, x1, y1, *, flip: bool = False):
    attribs = {"extrusion": (0, 0, -1)} if flip else {}
    h = space.add_hatch(dxfattribs=attribs)
    h.set_pattern_fill(pattern, scale=10)
    if flip:                                   # OCS 反向：存进去的 x 是反号的
        x0, x1 = -x1, -x0
    h.paths.add_polyline_path([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], is_closed=True)
    return h


def _dim(space, a, b, pos, *, vertical: bool = False, measure: bool = True):
    if vertical:
        d = space.add_linear_dim(base=(pos, a), p1=(pos + 100, a), p2=(pos + 100, b), angle=90)
    else:
        d = space.add_linear_dim(base=(a, pos), p1=(a, pos - 100), p2=(b, pos - 100), angle=0)
    d.render()
    if measure:                                # 真 CAD 存的文件都带组码 42；ezdxf 在内存里不写
        d.dimension.dxf.actual_measurement = abs(b - a)
    return d


def _legend(msp, x=-20000, y=20000):
    msp.add_text("图例", dxfattribs={"height": 600}).set_placement((x, y + 800))
    for i, (pat, name) in enumerate(LEGEND):
        yy = y - i * 1400
        _hatch(msp, pat, x, yy - 870, x + 2170, yy)
        msp.add_text(name, dxfattribs={"height": 500}).set_placement((x + 2900, yy - 700))


def _elevation_block(doc):
    """一个立面：玻璃区在图块里（要递归进去才读得到），铝板柱子用 OCS 反向的填充画。"""
    blk = doc.blocks.new("ELEV")
    _hatch(blk, "ANSI32", 0, 0, 10000, 5000)               # 主幕墙（门嵌在里面）
    _hatch(blk, "ANSI34", 4000, 0, 6000, 3000)             # 门扇
    _hatch(blk, "ANSI35", 4000, 3000, 6000, 5000)          # 门上亮子
    _hatch(blk, "ANSI33", 10000, 0, 10600, 5000, flip=True)  # 柱子（铝板）
    _hatch(blk, "ANSI32", 10600, 0, 14600, 5000)           # 柱子右边那块
    _hatch(blk, "ANSI31", 0, 5700, 14600, 7720)            # 栏板
    # 玻璃区里贴底边那一排（主幕墙取这一排）
    x = 0
    for w in (4000, 2000, 4000, 4600):
        _dim(blk, x, x + w, 500)
        x += w
    # 玻璃区里上面那一排（只进备注）
    for i in range(5):
        _dim(blk, i * 2000, i * 2000 + 2000, 4500)
    # 栏板顶上那一排（栏板取这一排），栏板区里那一排（不取）
    for i in range(10):
        _dim(blk, i * 1460, i * 1460 + 1460, 8000)
    _dim(blk, 0, 7300, 6000)
    _dim(blk, 7300, 14600, 6000)
    # 竖向
    _dim(blk, 0, 5000, -800, vertical=True)
    _dim(blk, 5700, 7720, -800, vertical=True)
    return blk


def _drawing(tmp_path: Path, name: str = "立面.dxf") -> Path:
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _elevation_block(doc)
    msp.add_blockref("ELEV", (100000, 0))
    msp.add_text("测试立面图", dxfattribs={"height": 800}).set_placement((107000, -3000))
    _legend(msp)
    # 远处一块没有任何分格标注的大玻璃（弧形门厅那种）：不编分块，进待确认
    _hatch(msp, "ANSI32", 200000, 0, 206000, 9000)
    path = tmp_path / name
    doc.saveas(path)
    return path


def _read(path: Path) -> E.ElevationRead:
    return E.read_elevations(ezdxf.readfile(str(path)), path=str(path))


def _rows(read, elevation: str | None = None) -> collections.Counter:
    c: collections.Counter = collections.Counter()
    for r in read.rows:
        if elevation is None or r.elevation == elevation:
            c[(r.part, r.config, r.w, r.h)] += r.qty
    return c


# ── 读数（零模型） ─────────────────────────────────────────────────────────
def test_legend_is_read_by_layout_and_glass_is_judged_by_its_text(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    legend = {e.pattern: e for e in read.legend}
    assert legend["ANSI32"].material == IGU and legend["ANSI32"].is_glass
    assert legend["ANSI33"].material == ALU and not legend["ANSI33"].is_glass, "铝板不是玻璃，看的是文字"
    assert "图例" in read.legend_note and "玻璃 4 种" in read.legend_note


def test_the_elevation_is_found_inside_a_block_and_named_by_its_title(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    names = {e.name: e for e in read.elevations}
    assert "测试立面图" in names and names["测试立面图"].name_how == "标题"
    assert len(read.elevations) == 2, "远处那块大玻璃是另一个立面"


def test_widths_follow_the_row_rule_and_other_rows_go_to_the_notes(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    rows = {(r.part, r.w): r for r in read.rows if r.elevation == "测试立面图"}
    # 栏板：栏板顶上那一排 1460 × 10，不取栏板区里那排 7300
    assert rows[("栏板玻璃", 1460.0)].qty == 10 and rows[("栏板玻璃", 1460.0)].h == 2020.0
    assert ("栏板玻璃", 7300.0) not in rows
    # 主幕墙：玻璃区里最低那一排；上面那排 2000+2000 写进备注
    main = rows[("主幕墙", 4000.0)]
    assert main.qty == 2 and main.h == 5000.0 and main.source == "图上标注"
    assert "上排为 2000+2000" in main.notes


def test_a_width_that_spans_a_column_is_kept_and_flagged(tmp_path) -> None:
    """所选那一排横跨柱子：照规则出表，冲突写进备注（Claude 工作流第 6 步）。柱子是 OCS 反向画的。"""
    read = _read(_drawing(tmp_path))
    row = next(r for r in read.rows if r.w == 4600.0)
    assert row.config == IGU
    assert any("跨柱" in n and "600" in n and ALU in n and "4000" in n for n in row.notes), row.notes


def test_a_door_inside_the_glass_is_split_into_leaf_and_transom(tmp_path) -> None:
    """门那一格拆成门扇 + 亮子。宽度有标注；**高度图上没标就是缺数据**，填充量得的数只当参考。"""
    read = _read(_drawing(tmp_path))
    got = _rows(read, "测试立面图")
    assert got[("门扇玻璃", DOOR, 2000.0, None)] == 1
    assert got[("门上亮子", TRANSOM, 2000.0, None)] == 1
    assert not any(k[0] == "主幕墙" and k[2] == 2000.0 for k in got), "门那一格不再按主幕墙另计"
    leaf = next(r for r in read.rows if r.part == "门扇玻璃")
    assert leaf.w_how == "图上标注" and leaf.h_how == E.MISSING and leaf.source == "高度缺数据"
    assert leaf.h_ref == 3000.0 and "按填充范围量" in leaf.ref_text
    assert "单扇尺寸待门窗深化" in "".join(leaf.notes)


def test_glass_without_any_division_goes_to_pending_not_invented(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    other = [p for p in read.pending if p.elevation != "测试立面图"]
    assert other and "没有分块尺寸" in other[0].reason and other[0].w == 6000.0
    assert not [r for r in read.rows if r.elevation != "测试立面图"], "没有分格就不编分块"
    # 标到了的玻璃不许再报「没标宽度的一截」：4600 那段玻璃大头在柱子右边那块区，
    # 它照样盖住了本区——先记覆盖、再判归属（南立面实跑出过两条假的待确认）
    assert not [p for p in read.pending if p.elevation == "测试立面图"], read.pending


def test_a_dimension_without_its_measured_value_is_not_guessed(tmp_path) -> None:
    """只认组码 42（CLAUDE.md：get_measurement 对对齐标注静默返回 0）。没有就当没这条标注。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI32", 0, 0, 2000, 3000)
    _dim(msp, 0, 2000, 500, measure=False)
    read = E.read_elevations(doc)
    assert not read.rows or all(r.w_how != "图上标注" for r in read.rows)


def test_a_rail_hidden_behind_a_canopy_is_measured_by_its_glass_lines(tmp_path) -> None:
    """栏板填充只画了露出来的 1200，玻璃竖线是 2020（东立面、泳池那几块）。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI31", 0, 820, 6000, 2020)
    for i in range(6):
        _dim(msp, i * 1000, i * 1000 + 1000, 2400)
        msp.add_line((i * 1000 + 500, 0), (i * 1000 + 500, 2020))
    read = E.read_elevations(doc)
    row = read.rows[0]
    assert row.h is None and row.h_how == E.MISSING, "图上没标高，量得的 2020 不许填进高那一格"
    assert row.h_ref == 2020.0 and "按玻璃竖线量" in row.ref_text and "只画了露出来的 1200" in row.ref_text
    assert read.missing_pieces == 6 and read.total_area == 0.0, "缺数据的那几块不进面积"


# ── 不编数（2026-09-30 用户：「claude 出的结果里面有几片玻璃其实是缺失了数据，但是依旧伪造数据标上去了，
#    望现在的版本不要伪造数据，没有数据可以提醒数据缺失」）───────────────────────────────
def test_stacked_dimensions_that_happen_to_add_up_are_only_a_reference(tmp_path) -> None:
    """同一条链上 750 + 1270 首尾相接正好盖住栏板：那可能是楼层标高的分段（洽谈区）、圆柱外包板的分块
    （南立面），不是这块玻璃的高。只写进「图上量得」，不填进高那一格。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI31", 0, 0, 3000, 2020)
    for i in range(3):
        _dim(msp, i * 1000, i * 1000 + 1000, 2400)
    _dim(msp, 0, 750, -800, vertical=True)
    _dim(msp, 750, 2020, -800, vertical=True)
    read = E.read_elevations(doc)
    row = read.rows[0]
    assert row.h is None and row.h_ref == 2020.0
    assert "750+1270" in row.ref_text and "不当尺寸用" in row.ref_text


def test_a_single_dimension_is_the_only_thing_that_counts_as_a_height(tmp_path) -> None:
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI31", 0, 0, 3000, 2020)
    for i in range(3):
        _dim(msp, i * 1000, i * 1000 + 1000, 2400)
    _dim(msp, 0, 2020, -800, vertical=True)
    read = E.read_elevations(doc)
    assert {(r.w, r.h, r.source) for r in read.rows} == {(1000.0, 2020.0, "图上标注")}
    assert read.missing_pieces == 0 and not any(r.ref_text for r in read.rows)


def test_a_vertical_dimension_beside_a_column_is_not_lent_to_far_away_glass(tmp_path) -> None:
    """立面**边上**的竖向尺寸管整条带子；立面**中间**某个构件旁边那串只管它自己——南立面圆柱外包板
    那串里的 1059 曾被 18 米外一扇门的亮子拿去当了高。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI32", 0, 0, 2000, 3000)             # 左边一块，边上有竖向标注
    _hatch(msp, "ANSI32", 20000, 0, 22000, 1060)        # 远处一块矮的
    _hatch(msp, "ANSI32", 30000, 0, 32000, 3000)        # 最右边一块（让立面够宽）
    for x in (0, 20000, 30000):
        _dim(msp, x, x + 2000, 500)
    # 底下一串首尾相接的总尺寸把三块连成同一个立面（隔得远的玻璃区靠它并团）
    for a, b in ((0, 2000), (2000, 20000), (20000, 22000), (22000, 30000), (30000, 32000)):
        _dim(msp, a, b, -1500)
    _dim(msp, 0, 3000, -800, vertical=True)             # 边上：管整条带子
    _dim(msp, 0, 1059, 10000, vertical=True)            # 中间一根柱子旁边的分块，离那块矮玻璃 10 米
    read = E.read_elevations(doc)
    far = next(r for r in read.rows if r.x == 20000)
    assert far.h is None and far.h_how == E.MISSING, "中间那串不许借给 10 米外的玻璃"
    tall = [r for r in read.rows if r.h == 3000.0]
    assert sum(r.qty for r in tall) == 2, "边上那条照样管到最右边那块（与最左那块同尺寸，并成一行 ×2）"


def test_parameters_live_in_config_with_code_defaults() -> None:
    """铁律 4 + 升级机器读不到新增配置段那个坑：模板里有 elevation 段，代码层缺省逐项一样。"""
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    sec = tpl["elevation"]
    params = E.load_params()
    for key, value in sec.items():
        if key == "width_row":
            assert value == {"rail": E._DEFAULTS["width_row_rail"], "default": E._DEFAULTS["width_row_default"]}
            continue
        assert key in E._DEFAULTS, key
        assert value == E._DEFAULTS[key] or [float(v) for v in value] == E._DEFAULTS[key], key
    assert params["width_row_default"] == "bottom"


# ── qwen 那一半：碰不到数字 ────────────────────────────────────────────────
def test_the_review_gate_drops_anything_carrying_a_number_the_digest_lacks(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    source = G.digest(read)
    rid = read.rows[0].rid
    untitled = next(e.idx for e in read.elevations if e.name_how == "编号")
    review = G.validate_review({
        "parts": {rid: "栏板玻璃", "R999": "主幕墙", read.rows[1].rid: "主幕墙 1234"},
        "move": [{"row": rid, "why": "宽度只有 9999"}],
        "elevations": {str(untitled): "东侧门厅立面"},
        "checks": ["门扇高度是量出来的", "这一块应该是 7777 宽"],
    }, read, source)
    assert review.parts == {rid: "栏板玻璃"}, "不存在的行号、带数字的部位名都不收"
    assert not review.moves, "理由里的数在摘要里找不到，整条丢掉"
    assert review.checks == ["门扇高度是量出来的"]
    assert review.elevations == {untitled: "东侧门厅立面"}, "没读出图名的立面才能改名"
    assert review.dropped == 3


def test_titled_elevations_keep_their_title(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    titled = next(e for e in read.elevations if e.name_how == "标题")
    review = G.validate_review({"elevations": {str(titled.idx): "随便起的名"}}, read, G.digest(read))
    assert not review.elevations


def test_moved_rows_land_in_pending_and_numbers_never_change(tmp_path) -> None:
    read = _read(_drawing(tmp_path))
    before = {(r.config, r.w, r.h): r.qty for r in read.rows}
    target = next(r for r in read.rows if r.part == "门上亮子")
    review = G.AiReview(ran=True, parts={read.rows[0].rid: "栏板"}, moves={target.rid: "像是百叶"})
    G.apply_review(read, review)
    assert read.rows[0].part == "栏板"
    assert target.rid not in {r.rid for r in read.rows}
    # 2026-10-15：原因前不再挂「qwen 挪过来的：」（不讲 AI 怎么干的活），原因原样摆
    assert any(p.reason == "像是百叶" and p.w == 2000.0 for p in read.pending)
    after = {(r.config, r.w, r.h): r.qty for r in read.rows}
    assert all(before[k] == v for k, v in after.items()), "改名、挪行都不许动一个数"


# ── 2026-09-30 评测之后补的四条（qwen 跑 11 遍查出来的）──────────────────────────────────
def _review_fixture() -> E.ElevationRead:
    """四行：有标注的主幕墙 / 缺高的门扇 / 跨柱的主幕墙 / 缺高的栏板。"""
    def row(rid, part, w, h, notes=()):
        return E.TakeoffRow(rid, 1, "LM-01", "西立面", part, IGU, w, h, 1,
                            "图上标注" if w else E.MISSING, "图上标注" if h else E.MISSING, list(notes))
    read = E.ElevationRead()
    read.elevations = [E.ElevationInfo(1, "西立面", "标题", "LM-01", "", (0, 0, 1, 1))]
    read.rows = [row("R1", "主幕墙", 4000.0, 5050.0), row("R2", "门扇玻璃", 2000.0, None),
                 row("R3", "主幕墙", 4950.0, 5050.0, ["跨柱或饰面：含约 600 宽铝板，实际玻璃约 4350 宽"]),
                 row("R4", "栏板玻璃", 1000.0, None)]
    return read


def test_checks_telling_people_to_work_sizes_out_are_dropped() -> None:
    """flash 8 遍里 3 次建议「按立面整体比例、周边分格、设计意图拆分计算」——立面图上没有的数，算出来的
    就是编的。词表在 config/dwg.yaml 的 elevation.ai_guess_words（代码层同样缺省）。"""
    read = _review_fixture()
    review = G.validate_review({"checks": [
        "R2、R4 高度缺数据，需根据立面整体比例及相邻构件关系补全尺寸。",
        "R2 门扇高度需依据周边已标注的分格线或设计意图进行拆分计算。",
        "R2、R4 高度缺数据，需去门窗深化图或下单表补。",
    ]}, read, G.digest(read))
    assert review.checks == ["R2、R4 高度缺数据，需去门窗深化图或下单表补。"]
    assert review.guessing == 2


def test_row_references_outside_the_claimed_kind_are_removed() -> None:
    """qwen 写「R6-R11 缺数据」而 R10 是有标注的；写「R66至R72 门扇及亮子缺高」扫进了两行主幕墙。
    程序逐行核：一行属于它说的任一类就留，都不属于就从那句话里剔掉；剔光了整条不要。"""
    read = _review_fixture()
    review = G.validate_review({"checks": [
        "R1-R4：高度缺数据，需去门窗深化图补。",
        "R1至R3等门扇高度缺数据。",
        "R1、R3 备注显示跨柱或含饰面，需核实净宽。",
        "R1：缺数据。",
        "R12 不存在的行号原样留着给后面处理。",
    ]}, read, G.digest(read))
    assert review.checks[0] == "R2、R4：高度缺数据，需去门窗深化图补。"
    assert review.checks[1] == "R2等门扇高度缺数据。"
    assert review.checks[2] == "R3 备注显示跨柱或含饰面，需核实净宽。"
    assert "R1：缺数据。" not in review.checks, "点名的行一个都不属于它说的那一类，整条不成立"
    assert review.refs_removed == 2 + 2 + 1 + 1


def test_the_same_note_is_written_once(tmp_path) -> None:
    """两排别的链写出同一句「上排为 …」时只留一句（西立面那行实见重复了两遍）。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _legend(msp)
    _hatch(msp, "ANSI32", 0, 0, 4000, 5000)
    _dim(msp, 0, 4000, 500)
    for y in (3500, 4500):
        _dim(msp, 0, 2000, y)
        _dim(msp, 2000, 4000, y)
    read = E.read_elevations(doc)
    notes = read.rows[0].notes
    assert notes.count("上排为 2000+2000") == 1, notes


def test_the_digest_carries_the_text_under_each_elevation(tmp_path) -> None:
    """图名一般写在立面正下方。不给 qwen 这一段，立面名抹掉之后它 0/10 认得回来（没线索，不是瞎）。"""
    read = _read(_drawing(tmp_path))
    titled = next(e for e in read.elevations if e.name == "测试立面图")
    assert titled.below and titled.below[0] == "测试立面图"
    assert "立面正下方的文字（由近到远）：测试立面图" in G.digest(read)


def test_row_references_are_rewritten_to_the_sheet_serials() -> None:
    serial = {"R12": 12, "R71": 60, "R72": 61, "R73": 61, "R74": 62, "R75": 63}
    said = G.renumber("R12、R71-75 跨柱；R30 要看", serial, {"R30"})
    assert said == "第 12 行、第 60～63 行 跨柱；（R30 已挪去待确认） 要看"


# ── 出表 ──────────────────────────────────────────────────────────────────
def test_the_workbook_has_the_four_sheets_with_formulas(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(G, "review_with_ai", lambda read, **kw: G.AiReview(note="打桩：没调模型。"))
    out = tmp_path / "统计.xlsx"
    path, said = G.export_takeoff_xlsx(_drawing(tmp_path), out_path=out)
    assert path == str(out) and "块" in said and "㎡" in said and "待确认 1 处" in said
    assert "其中 2 块缺宽或高" in said
    import openpyxl

    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["玻璃明细", "按配置尺寸汇总", "未计入_待确认", "说明"]
    ws = wb["玻璃明细"]
    head = [c.value for c in ws[1]]
    assert head[:8] == ["序号", "图号", "立面", "部位", "玻璃配置", "宽 W(mm)", "高 H(mm)", "数量(块)"]
    assert head[10:12] == ["尺寸来源", "图上量得（仅供参考）"]
    assert head[12:16] == ["打孔", "飞边", "飞边涂黑", "挖缺"]
    body = [r for r in ws.iter_rows(min_row=2, values_only=True) if isinstance(r[0], int)]
    assert body and all(r[12:16] == ("未标注",) * 4 for r in body), "图上没有的写未标注，不编"
    assert body[0][8] == '=IF(AND(ISNUMBER(F2),ISNUMBER(G2)),F2*G2/1000000,"")'
    assert body[0][9] == '=IF(ISNUMBER(I2),I2*H2,"")'
    total = ws.max_row
    assert ws.cell(total, 8).value == f"=SUM(H2:H{total - 1})"
    assert "另有 2 块缺宽或高，面积没算进来" in ws.cell(total, 17).value
    # 缺数据：格子里写「缺数据」、标红，量得的数只在参考那一栏（门扇、亮子的高图上没标）
    gaps = [(i, r) for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2)
            if isinstance(r[0], int) and "缺数据" in (str(r[5]), str(r[6]))]
    assert len(gaps) == 2
    for i, r in gaps:
        assert r[6] == "缺数据" and r[10] == "高度缺数据" and "按填充范围量" in r[11]
        assert ws.cell(i, 7).fill.fgColor.rgb == "FFFFC7CE"
    # 有备注的格子填黄；色值 8 位（铁律 8）
    noted = next(i for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2) if r[16])
    assert ws.cell(noted, 17).fill.fgColor.rgb == "FFFFF2CC"
    ws2 = wb["按配置尺寸汇总"]
    assert str(ws2.cell(2, 4).value).startswith("=SUMIFS(玻璃明细!$H$2:$H$")
    assert all(isinstance(r[1], (int, float)) and isinstance(r[2], (int, float))
               for r in ws2.iter_rows(min_row=2, max_row=ws2.max_row - 3, values_only=True)), "汇总只汇宽高齐全的"
    check = [r for r in ws2.iter_rows(values_only=True) if str(r[0]).startswith("核对")][0]
    assert '">0"' in check[3], "核对比的是明细里宽高齐全的块数"
    assert ws2.cell(ws2.max_row, 1).value.startswith("缺宽或高") and "*缺数据" in ws2.cell(ws2.max_row, 4).value
    # 公式算出来的块数 = 明细的块数（按公式的意思在 Python 里算一遍，不靠 Excel）
    by_key = collections.Counter()
    for r in body:
        by_key[(r[4], r[5], r[6])] += r[7]
    for r in ws2.iter_rows(min_row=2, values_only=True):
        if r[0] and not str(r[0]).startswith(("合计", "核对", "缺宽或高")):
            assert (r[0], r[1], r[2]) in by_key
    lines = [r[0] for r in wb["说明"].iter_rows(values_only=True)]
    assert lines[0].startswith("结果：共 ") and "其中 2 块缺宽或高" in lines[0]
    assert lines[1].startswith("缺数据：2 块玻璃的宽或高图上没有标注") and "没有编数" in lines[1]
    # 2026-10-15：说明页不再说这一次请没请 qwen 看（不讲 AI 怎么干的活）
    assert not any("qwen" in str(x) or "打桩" in str(x) for x in lines)


def test_stopping_writes_no_half_file(tmp_path) -> None:
    out = tmp_path / "不该有.xlsx"
    path, said = G.export_takeoff_xlsx(_drawing(tmp_path), out_path=out, should_stop=lambda: True)
    assert path == "" and said == G.STOPPED and not out.exists()


def test_a_drawing_without_a_legend_says_why(tmp_path) -> None:
    doc = ezdxf.new(setup=True)
    _hatch(doc.modelspace(), "ANSI32", 0, 0, 2000, 3000)
    p = tmp_path / "没图例.dxf"
    doc.saveas(p)
    path, said = G.export_takeoff_xlsx(p, out_path=tmp_path / "x.xlsx", use_ai=False)
    assert path == "" and "图例" in said


def test_the_model_output_goes_through_the_gate_end_to_end(tmp_path, monkeypatch) -> None:
    """qwen 打桩回一段 JSON：改名落地、带怪数的核实被丢、说明页点名丢了几条。"""
    from bll.formats import ai_convert

    def fake_ask(prompt, **kw):
        assert "所有数字都是程序算的" in prompt and "【明细" in prompt
        rid = re.search(r"^(R\d+)｜测试立面图｜门上亮子", prompt, re.M).group(1)
        return {"parts": {rid: "门亮子"}, "move": [], "elevations": {},
                "checks": ["门扇宽度看标注", "差了 31415 毫米"]}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake_ask)
    path, _said = G.export_takeoff_xlsx(_drawing(tmp_path), out_path=tmp_path / "q.xlsx")
    import openpyxl

    wb = openpyxl.load_workbook(path)
    parts = {r[3] for r in wb["玻璃明细"].iter_rows(min_row=2, values_only=True) if isinstance(r[0], int)}
    assert "门亮子" in parts and "门上亮子" not in parts
    lines = [r[0] for r in wb["说明"].iter_rows(values_only=True)]
    text = "\n".join(lines)
    assert "- 门扇宽度看标注" in text and "31415" not in text
    # 2026-10-15：闸门照样丢，但「丢了几条」「qwen 看过的」不再写进说明页；待核实那一节的标题不署名
    assert "已整条丢掉" not in text and "qwen" not in text and "看出来的" not in text
    assert "待核实：" in text


# ── 真图金标准：samples 里那份 S1 配套楼，与 Claude 出的那份逐项比 ──────────────
SAMPLE = ROOT / "samples" / "S1配套楼" / "S1配套平立面图.dwg"
CLAUDE = ROOT / "samples" / "S1配套楼" / "S1配套楼_玻璃尺寸统计_claude.xlsx"


def _norm_cfg(c: str) -> str:
    return re.sub(r"\s+", "", c).replace("mm", "")


@pytest.mark.skipif(not (SAMPLE.is_file() and CLAUDE.is_file()), reason="真图样例只在开发机上（samples/ 不进 git）")
def test_the_real_s1_elevations_match_the_claude_takeoff() -> None:
    """两条，都是 2026-09-30 用户那句「不要伪造数据」之后的口径：
    ① 这边**宽高都有标注**的那些块（实测 179 块），和 Claude 那份一块不差；
    ② Claude 那份里图上没有依据的那几类（东立面 19+3.04SGP 写的 5870 借自泳池那张、LM-02 栏板写的 2020
       图上一条都没有、南立面右段写的 4650 沿用左段），这边必须是「缺数据」。"""
    from bll.dwg import service

    ok, _why = service.probe_channel()
    if not ok:
        pytest.skip("本机没有可用的 CAD 通道，DWG 转不了")
    read, why, _notes = G.read_drawing(SAMPLE)
    assert read is not None, why
    import openpyxl

    ws = openpyxl.load_workbook(CLAUDE)["玻璃明细"]
    alias = {"4~6轴立面": "洽谈区北立面", "5~7轴立面": "洽谈区南立面", "N~J轴立面": "棋牌室西立面图",
             "P~M轴立面": "桌球室东立面图", "22~24轴立面": "泳池南立面图", "21~28轴立面": "泳池北立面图"}
    theirs: dict = collections.defaultdict(collections.Counter)
    for r in ws.iter_rows(min_row=2, values_only=True):
        if isinstance(r[0], int):
            theirs[alias.get(r[2], r[2])][(_norm_cfg(r[4]), int(r[5]), int(r[6]))] += int(r[7])
    ours: dict = collections.defaultdict(collections.Counter)
    for r in read.rows:
        if r.complete:
            ours[r.elevation][(_norm_cfg(r.config), int(round(r.w)), int(round(r.h)))] += r.qty
    assert set(theirs) == {e.name for e in read.elevations}, "立面对不上"
    complete = sum(sum(c.values()) for c in ours.values())
    same = sum(sum((theirs[k] & ours[k]).values()) for k in ours)
    assert complete >= 170 and same == complete, f"宽高都有标注的 {complete} 块里只有 {same} 块和 Claude 一样"
    invented = [("东立面", "19+3.04SGP"), ("棋牌室西立面图", "(玻璃栏板)"), ("泳池南立面图", "(玻璃栏板)"),
                ("泳池北立面图", "(玻璃栏板)")]
    for el, cfg in invented:
        rows = [r for r in read.rows if r.elevation == el and cfg in r.config]
        assert rows and all(r.h is None and r.h_how == E.MISSING for r in rows), f"{el}{cfg} 的高图上没有，不许有数"
    south_right = [r for r in read.rows if r.elevation == "南立面" and r.part == "主幕墙" and r.w in (4704, 5580, 4677)]
    assert len(south_right) == 3 and all(r.h is None for r in south_right), "右段不许套左段的 4650"
    assert {e.sheet_no for e in read.elevations} == {"LM-01", "LM-02"}
    assert all(len(r.notes) == len(set(r.notes)) for r in read.rows), "同一句备注只写一次"
    assert all(e.name in e.below for e in read.elevations), "每个立面正下方的文字里都带着它的图名（给 qwen 的线索）"
