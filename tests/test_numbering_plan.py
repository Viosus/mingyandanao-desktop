"""玻璃编号图生成测试：入参转换（缺值如实跳过）+ DXF 往返验证（写盘→ezdxf 读回）。

不依赖真实样例 DWG、不联网、不读 config；所有尺寸数字都在用例里写死，
再断言图上出现的是同一批数字——生成器一旦"顺手补个默认值"就会挂在这里（铁律 3）。
往返验证一律走 write_numbering_dxf + ezdxf.readfile，而不是直接查内存文档，
因为存盘/读回这一趟才是现场真实链路（后续还要交给 ODA 转 DWG）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg import numbering_plan as np_mod                     # noqa: E402
from bll.dwg.numbering_plan import (                             # noqa: E402
    AUTO_COLUMNS_MAX,
    LAYER_COLORS,
    LAYER_DIM,
    LAYER_GLASS_NO,
    LAYER_NOTE,
    LAYER_OUTLINE,
    LAYER_TITLE,
    MISSING_TEXT,
    NOTE_MAX_CHARS,
    build_numbering_dxf,
    format_skipped,
    spec_from_material_lines,
    write_numbering_dxf,
)
from schemas.dwg import GlassPiece, NumberingPlanSpec            # noqa: E402
from schemas.order import MaterialLine                           # noqa: E402
from tests.every_row import every_row

GEN_AT = "2026-08-27"          # 固定生成日期：测试必须可复现，不许模块里取系统时间
TITLE_TEXT_COUNT = 5           # 标题栏恒 5 行：标题/图号/比例/日期/统计


# ------------------------------------------------------------------ 工具


def _piece(glass_no="A-1", w=1736.0, h=4653.8, qty=1, note="") -> GlassPiece:
    return GlassPiece(glass_no=glass_no, width_mm=w, height_mm=h, qty=qty, note=note)


def _spec(pieces, **kw) -> NumberingPlanSpec:
    kw.setdefault("title", "山东幕墙项目")
    kw.setdefault("drawing_no", "BLJG-001")
    kw.setdefault("scale_note", "1:50")
    return NumberingPlanSpec(pieces=pieces, **kw)


def _roundtrip(spec: NumberingPlanSpec, tmp_path: Path, name="编号图.dxf", generated_at=GEN_AT):
    """存盘再读回，返回 (doc, modelspace)——往返验证的统一入口。"""
    out = write_numbering_dxf(spec, tmp_path / name, generated_at=generated_at)
    assert Path(out).is_file()
    doc = ezdxf.readfile(out)
    return doc, doc.modelspace()


def _texts(msp, layer: str | None = None) -> list[str]:
    return [t.dxf.text for t in msp.query("TEXT") if layer is None or t.dxf.layer == layer]


def _rects(msp) -> list[tuple[float, float, float, float]]:
    """每个轮廓 LWPOLYLINE 的包围盒 (x0, y0, x1, y1)，按左上角排序（行优先阅读序）。"""
    boxes = []
    for poly in msp.query("LWPOLYLINE"):
        assert poly.dxf.layer == LAYER_OUTLINE
        assert poly.closed is True
        xs = [p[0] for p in poly.get_points("xy")]
        ys = [p[1] for p in poly.get_points("xy")]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return sorted(boxes, key=lambda b: (-b[3], b[0]))


def _expected_text_count(piece: GlassPiece) -> int:
    """单片文字条数：编号 + 尺寸 恒有；数量行仅 qty != 1 时有；备注行仅 note 非空时有。"""
    n = 2
    if piece.qty != 1:
        n += 1
    if piece.note.strip():
        n += 1
    return n


# ------------------------------------------------------------------ 入参转换


def test_spec_from_material_lines_converts_normal_rows():
    lines = [
        MaterialLine(seq=1, glass_no="A-1", width_mm=1736, height_mm=4653.8, qty=2, remark="磨边"),
        MaterialLine(seq=2, glass_no="B-7J", width_mm=800.5, height_mm=900, qty=1),
    ]
    spec, skipped = spec_from_material_lines(
        lines, title="山东幕墙项目", drawing_no="BLJG-001", scale_note="1:50"
    )

    assert skipped == []
    assert spec.title == "山东幕墙项目"
    assert spec.drawing_no == "BLJG-001"
    assert spec.scale_note == "1:50"
    assert [p.glass_no for p in spec.pieces] == ["A-1", "B-7J"]   # 顺序与入参一致，不排序
    assert (spec.pieces[0].width_mm, spec.pieces[0].height_mm) == (1736.0, 4653.8)
    assert (spec.pieces[1].width_mm, spec.pieces[1].height_mm) == (800.5, 900.0)
    assert spec.pieces[0].qty == 2
    assert spec.pieces[0].note == "磨边"


def test_spec_from_material_lines_skips_missing_size_and_reports():
    lines = [
        MaterialLine(seq=1, glass_no="A-1", width_mm=1736, height_mm=4653.8, qty=1),
        MaterialLine(seq=2, glass_no="A-2", width_mm=None, height_mm=900, qty=1),   # 宽缺
        MaterialLine(seq=3, glass_no="A-3", width_mm=800, height_mm=None, qty=1),   # 高缺
        MaterialLine(seq=4, glass_no="A-4", width_mm=None, height_mm=None, qty=1),  # 都缺
        MaterialLine(seq=5, glass_no="A-5", width_mm=0, height_mm=900, qty=1),      # 宽为 0
    ]
    spec, skipped = spec_from_material_lines(lines)

    assert [p.glass_no for p in spec.pieces] == ["A-1"]           # 只留尺寸齐全的
    assert [s.glass_no for s in skipped] == ["A-2", "A-3", "A-4", "A-5"]
    assert [s.seq for s in skipped] == [2, 3, 4, 5]

    reasons = {s.glass_no: s.reason for s in skipped}
    assert reasons["A-2"] == f"宽{MISSING_TEXT}"
    assert reasons["A-3"] == f"高{MISSING_TEXT}"
    assert reasons["A-4"] == f"宽{MISSING_TEXT}，高{MISSING_TEXT}"
    assert "0" in reasons["A-5"] and "正数" in reasons["A-5"]

    # 绝不用 0 / 猜测值顶替缺失尺寸：跳过的编号一个都不许出现在 pieces 里
    assert all(p.glass_no not in {"A-2", "A-3", "A-4", "A-5"} for p in spec.pieces)
    assert all(p.width_mm > 0 and p.height_mm > 0 for p in spec.pieces)

    msg = format_skipped(skipped)
    assert "4 条" in msg and "A-2" in msg and MISSING_TEXT in msg
    assert format_skipped([]) == ""


def test_spec_from_material_lines_qty_missing_is_not_guessed():
    lines = [
        MaterialLine(seq=1, glass_no="A-1", width_mm=800, height_mm=900, qty=None),
        MaterialLine(seq=2, glass_no="A-2", width_mm=800, height_mm=900, qty=0),
    ]
    spec, skipped = spec_from_material_lines(lines)

    assert skipped == []                       # 数量缺失不丢片（尺寸是真的）
    assert [p.qty for p in spec.pieces] == [0, 0]   # 记 0 = 未提供，不悄悄按 1 片


def test_spec_from_material_lines_empty_input():
    spec, skipped = spec_from_material_lines([])
    assert spec.pieces == [] and skipped == []


# ------------------------------------------------------------------ 往返验证


def test_roundtrip_entity_counts_and_layers(tmp_path: Path):
    pieces = [
        _piece("A-1", 1736, 4653.8, qty=2, note="磨边"),
        _piece("A-2", 800, 900, qty=1),
        _piece("A-3", 1200, 1500, qty=3),
    ]
    doc, msp = _roundtrip(_spec(pieces), tmp_path)

    # 图层齐全，且颜色与模块常量一致
    for name, color in LAYER_COLORS.items():
        assert name in doc.layers, f"缺图层 {name}"
        assert doc.layers.get(name).color == color

    assert len(msp.query("LWPOLYLINE")) == len(pieces)            # 一片一个矩形
    expected_texts = TITLE_TEXT_COUNT + sum(_expected_text_count(p) for p in pieces)
    assert len(msp.query("TEXT")) == expected_texts
    # 只画 LWPOLYLINE 与 TEXT，不掺别的实体类型
    assert {e.dxftype() for e in msp} == {"LWPOLYLINE", "TEXT"}


def test_roundtrip_glass_no_and_dim_texts(tmp_path: Path):
    pieces = [
        _piece("A-1", 1736, 4653.8, qty=1),
        _piece("B-7J", 800.5, 900, qty=1),
    ]
    _, msp = _roundtrip(_spec(pieces), tmp_path)

    assert set(_texts(msp, LAYER_GLASS_NO)) == {"A-1", "B-7J"}     # 编号都在，且在编号层
    dims = _texts(msp, LAYER_DIM)
    assert "1736×4653.8" in dims                                   # 整数不带 .0，小数留原值
    assert "800.5×900" in dims


def test_roundtrip_rect_vertices_match_piece_size(tmp_path: Path):
    pieces = [_piece("A-1", 1736, 4653.8), _piece("A-2", 800.5, 900)]
    _, msp = _roundtrip(_spec(pieces), tmp_path)

    sizes = sorted(
        (round(x1 - x0, 6), round(y1 - y0, 6)) for x0, y0, x1, y1 in _rects(msp)
    )
    assert sizes == [(800.5, 900.0), (1736.0, 4653.8)]             # 按真实 mm 画，不缩放

    # 顶点数恒为 4 且闭合（_rects 里已断言 closed）
    for poly in msp.query("LWPOLYLINE"):
        assert len(poly.get_points("xy")) == 4


def test_glass_no_missing_shows_placeholder(tmp_path: Path):
    _, msp = _roundtrip(_spec([_piece("", 800, 900)]), tmp_path)
    assert _texts(msp, LAYER_GLASS_NO) == [MISSING_TEXT]


# ------------------------------------------------------------------ 网格排布


def _rows_of(msp) -> list[int]:
    """按矩形顶边 y 分组统计每行片数（同一行的片顶边对齐）。"""
    tops: dict[float, int] = {}
    for _, _, _, y1 in _rects(msp):
        key = round(y1, 6)
        tops[key] = tops.get(key, 0) + 1
    return [tops[k] for k in sorted(tops, reverse=True)]


def test_columns_explicit_row_counts(tmp_path: Path):
    pieces = [_piece(f"A-{i}", 800, 900) for i in range(7)]
    _, msp = _roundtrip(_spec(pieces, columns=3), tmp_path)
    assert _rows_of(msp) == [3, 3, 1]                              # 行优先填满再换行


def test_columns_one_per_row(tmp_path: Path):
    pieces = [_piece(f"A-{i}", 800, 900) for i in range(3)]
    _, msp = _roundtrip(_spec(pieces, columns=1), tmp_path)
    assert _rows_of(msp) == [1, 1, 1]


@every_row("count", [1, 2, 4, 9, 13, 30])
def test_auto_columns_layout_never_overlaps(tmp_path: Path, count: int):
    # 故意混大小片：小片不能被大片的格位吃掉
    pieces = [
        _piece(f"A-{i}", 500 + 400 * (i % 4), 600 + 900 * (i % 3), qty=1 + i % 2)
        for i in range(count)
    ]
    _, msp = _roundtrip(_spec(pieces, columns=0), tmp_path / f"n{count}", name="自动排布.dxf")

    boxes = _rects(msp)
    assert len(boxes) == count
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            ax0, ay0, ax1, ay1 = boxes[i]
            bx0, by0, bx1, by1 = boxes[j]
            disjoint = ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0
            assert disjoint, f"第 {i} 片与第 {j} 片包围盒相交：{boxes[i]} / {boxes[j]}"

    assert max(_rows_of(msp)) <= AUTO_COLUMNS_MAX                  # 自动排布每行不超上限


def test_auto_columns_makes_near_square_grid(tmp_path: Path):
    _, msp = _roundtrip(_spec([_piece(f"A-{i}", 800, 900) for i in range(9)]), tmp_path)
    assert _rows_of(msp) == [3, 3, 3]                              # 9 片 → 3×3 近似方阵


def test_nonpositive_gap_falls_back_to_default(tmp_path: Path):
    """gap_mm 传 0 不能让相邻片贴死：按模块默认间距兜底。"""
    pieces = [_piece("A-1", 800, 900), _piece("A-2", 800, 900)]
    _, msp = _roundtrip(_spec(pieces, columns=2, gap_mm=0), tmp_path)
    boxes = _rects(msp)
    assert boxes[1][0] - boxes[0][2] >= np_mod.DEFAULT_GAP_MM


# ------------------------------------------------------------------ 数量 / 备注文字


def test_qty_text_only_when_not_single(tmp_path: Path):
    pieces = [
        _piece("A-1", 800, 900, qty=1),     # 单片：不写数量行
        _piece("A-2", 800, 900, qty=5),     # 多片：写「数量5片」
        _piece("A-3", 800, 900, qty=0),     # 未提供：如实写，不按 1 片处理
    ]
    _, msp = _roundtrip(_spec(pieces), tmp_path)

    dims = _texts(msp, LAYER_DIM)
    assert "数量5片" in dims
    assert f"数量{MISSING_TEXT}" in dims
    assert "数量1片" not in dims
    assert sum(1 for t in dims if t.startswith("数量")) == 2


def test_note_drawn_on_note_layer_and_truncated(tmp_path: Path):
    long_note = "注" * (NOTE_MAX_CHARS + 10)
    pieces = [
        _piece("A-1", 2000, 2000, note="短备注"),
        _piece("A-2", 2000, 2000, note=long_note),
        _piece("A-3", 2000, 2000, note=""),          # 无备注：不画备注行
    ]
    _, msp = _roundtrip(_spec(pieces), tmp_path)

    notes = _texts(msp, LAYER_NOTE)
    assert len(notes) == 2
    assert "短备注" in notes
    truncated = next(t for t in notes if t != "短备注")
    assert len(truncated) == NOTE_MAX_CHARS + 1 and truncated.endswith(np_mod.NOTE_ELLIPSIS)


# ------------------------------------------------------------------ 标题栏 / 可复现


def test_title_block_texts(tmp_path: Path):
    pieces = [_piece("A-1", 800, 900, qty=2), _piece("A-2", 800, 900, qty=3)]
    _, msp = _roundtrip(_spec(pieces), tmp_path)

    titles = _texts(msp, LAYER_TITLE)
    assert len(titles) == TITLE_TEXT_COUNT
    assert titles[0] == "山东幕墙项目"
    assert "图号：BLJG-001" in titles
    assert "比例：1:50" in titles
    assert f"生成日期：{GEN_AT}" in titles
    assert "共 2 种编号、5 片" in titles                            # 统计来自入参 qty，不编数


def test_title_block_missing_values_say_so(tmp_path: Path):
    spec = NumberingPlanSpec(pieces=[_piece("A-1", 800, 900, qty=0)])
    _, msp = _roundtrip(spec, tmp_path, generated_at="")

    titles = _texts(msp, LAYER_TITLE)
    assert titles[0] == MISSING_TEXT
    assert f"图号：{MISSING_TEXT}" in titles
    assert f"比例：{MISSING_TEXT}" in titles
    assert f"生成日期：{MISSING_TEXT}" in titles                   # 不许拿今天的日期顶上
    assert any(f"数量{MISSING_TEXT}" in t for t in titles)


def test_build_is_reproducible_no_system_clock():
    """同一份 spec + 同一日期必须产出同样的文字集合；模块内不许调 datetime.now()。"""
    spec = _spec([_piece("A-1", 1736, 4653.8, qty=2, note="磨边")])
    first = [t.dxf.text for t in build_numbering_dxf(spec, generated_at=GEN_AT).modelspace().query("TEXT")]
    second = [t.dxf.text for t in build_numbering_dxf(spec, generated_at=GEN_AT).modelspace().query("TEXT")]
    assert first == second

    # 结构性保证：模块根本不 import datetime/time，就不可能偷偷取系统时间
    source = Path(np_mod.__file__).read_text(encoding="utf-8")
    imports = [ln.strip() for ln in source.splitlines()
               if ln.startswith(("import ", "from ")) and "import" in ln]
    assert not any("datetime" in ln or ln.startswith("import time") for ln in imports), imports


def test_dxf_version_and_units(tmp_path: Path):
    doc, _ = _roundtrip(_spec([_piece("A-1", 800, 900)]), tmp_path)
    assert doc.dxfversion == "AC1024"                              # R2010
    assert doc.header["$INSUNITS"] == 4                            # 毫米


def test_all_texts_use_cjk_style(tmp_path: Path):
    """所有文字都绑中文样式，否则 CAD 里中文变问号（见模块头踩坑）。"""
    doc, msp = _roundtrip(_spec([_piece("A-1", 800, 900, note="磨边")]), tmp_path)
    assert np_mod.TEXT_STYLE_NAME in doc.styles
    assert {t.dxf.style for t in msp.query("TEXT")} == {np_mod.TEXT_STYLE_NAME}


def test_text_height_floor_for_small_pieces(tmp_path: Path):
    """小片按比例算出来的字高会糊成一团，必须被下限托住。"""
    _, msp = _roundtrip(_spec([_piece("A-1", 200, 300)]), tmp_path)
    for t in msp.query("TEXT"):
        assert t.dxf.height >= np_mod.MIN_TEXT_HEIGHT_MM

    _, msp_big = _roundtrip(_spec([_piece("B-1", 6000, 3000)]), tmp_path, name="大片.dxf")
    heights = [t.dxf.height for t in msp_big.query("TEXT") if t.dxf.layer == LAYER_GLASS_NO]
    assert heights[0] > np_mod.MIN_TEXT_HEIGHT_MM                   # 大片配大字


# ------------------------------------------------------------------ 中文路径 / 空图


def test_chinese_path_write_and_read_back(tmp_path: Path):
    out_dir = tmp_path / "明之言项目" / "02-玻璃编号图"
    spec = _spec([_piece("南楼-A1", 1736, 4653.8, qty=2, note="磨边、打孔")])
    out = write_numbering_dxf(spec, out_dir / "编号图-山东幕墙.dxf", generated_at=GEN_AT)

    assert Path(out).is_file() and Path(out).parent == out_dir.resolve()
    msp = ezdxf.readfile(out).modelspace()
    assert "南楼-A1" in _texts(msp, LAYER_GLASS_NO)
    assert "1736×4653.8" in _texts(msp, LAYER_DIM)
    assert "磨边、打孔" in _texts(msp, LAYER_NOTE)


def test_empty_pieces_produces_title_only_drawing(tmp_path: Path):
    """空明细不崩、不给空白图：只出标题栏 + 一行中文说明（拍板：不抛异常）。"""
    doc, msp = _roundtrip(_spec([]), tmp_path, name="空图.dxf")

    assert len(msp.query("LWPOLYLINE")) == 0
    assert len(_texts(msp, LAYER_TITLE)) == TITLE_TEXT_COUNT
    assert "共 0 种编号、0 片" in _texts(msp, LAYER_TITLE)
    assert _texts(msp, LAYER_NOTE) == [np_mod.EMPTY_PLAN_TEXT]
    for name in LAYER_COLORS:                                      # 空图也把图层建齐
        assert name in doc.layers


def test_all_pieces_skipped_still_builds(tmp_path: Path):
    """整批明细宽高都缺 → spec 为空，链路仍要走通并把跳过原因交给调用方。"""
    lines = [MaterialLine(seq=i, glass_no=f"A-{i}", width_mm=None, height_mm=None) for i in range(3)]
    spec, skipped = spec_from_material_lines(lines, title="缺尺寸批次")
    assert len(skipped) == 3

    _, msp = _roundtrip(spec, tmp_path, name="全跳过.dxf")
    assert len(msp.query("LWPOLYLINE")) == 0
    assert "缺尺寸批次" in _texts(msp, LAYER_TITLE)
