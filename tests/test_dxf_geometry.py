"""读图纠错「看得到图」（2026-09-08 用户）：bll/dwg/geometry 摊几何 + ui/widgets/dxf_view 画图。

锁定的口径：
- 曲线展平成折线、块里挂 0 层的线随块引用所在层、关闭的层 off=True 默认不画；
- 大图按点数上限截断时 truncated=True 且 note 如实说，不静默；
- 视图按层分组：点亮一层其余压暗，关闭层可勾出来看，DWG 没通道时能退回位图。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def make_dxf(path: Path) -> Path:
    """三个业务层 + 一个关闭层 + 一个块：够覆盖展平 / 继承 / 关闭 / 文字四条口径。"""
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.layers.add("GLASS", color=3)
    doc.layers.add("AUX", color=8)
    off = doc.layers.add("OFF", color=7)
    off.off()
    blk = doc.blocks.new("FRAME")
    blk.add_line((0, 0), (10, 0))                       # 块里挂 0 层
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "GLASS"})
    msp.add_circle((500, 500), 100, dxfattribs={"layer": "GLASS"})
    msp.add_lwpolyline([(0, 0), (0, 800), (1000, 800)], dxfattribs={"layer": "AUX"})
    msp.add_text("BLJG-201", dxfattribs={"layer": "GLASS", "height": 50}).set_placement((10, 10))
    msp.add_line((0, 0), (5, 5), dxfattribs={"layer": "OFF"})
    msp.add_blockref("FRAME", (2000, 2000), dxfattribs={"layer": "AUX"})
    doc.saveas(str(path))
    return path


# ---------------------------------------------------------------- 几何抽取

def test_geometry_flattens_curves_and_groups_by_layer(tmp_path: Path) -> None:
    from bll.dwg.geometry import extract_geometry

    geom = extract_geometry(make_dxf(tmp_path / "图.dxf"))
    assert geom.ok and not geom.truncated
    glass = geom.layers["GLASS"]
    assert len(glass.polylines) == 2                    # 直线 + 圆（展平成折线）
    assert max(len(pts) for _rgb, pts in glass.polylines) > 8
    assert glass.rgb == (0, 255, 0) and not glass.off
    assert [t[3] for t in glass.texts] == ["BLJG-201"]
    assert glass.entity_count == 3                       # LINE + CIRCLE + TEXT


def test_block_entities_on_layer_zero_follow_the_insert_layer(tmp_path: Path) -> None:
    from bll.dwg.geometry import extract_geometry

    geom = extract_geometry(make_dxf(tmp_path / "块.dxf"))
    aux = geom.layers["AUX"]
    assert len(aux.polylines) == 2                       # 多段线 + 块里那根线（随块所在层）
    assert not geom.layers["0"].polylines
    minx, miny, maxx, maxy = geom.bbox
    assert maxx >= 2010 and maxy >= 2000                 # 块按插入点平移到了世界坐标


def test_off_layer_is_marked_and_kept(tmp_path: Path) -> None:
    from bll.dwg.geometry import extract_geometry

    geom = extract_geometry(make_dxf(tmp_path / "关.dxf"))
    off = geom.layers["OFF"]
    assert off.off and len(off.polylines) == 1           # 画得出来，但默认不显示


def test_truncation_is_reported_not_silent(tmp_path: Path) -> None:
    from bll.dwg.geometry import extract_geometry

    geom = extract_geometry(make_dxf(tmp_path / "大.dxf"), max_points=3)
    assert geom.truncated and "只画了前 3 个点" in geom.note
    assert set(geom.layers) >= {"GLASS", "AUX", "OFF", "0"}   # 图层名单仍是全的


def test_unreadable_inputs_say_why(tmp_path: Path) -> None:
    from bll.dwg.geometry import extract_geometry

    assert "找不到" in extract_geometry(tmp_path / "没有.dxf").note
    dwg = tmp_path / "x.dwg"
    dwg.write_bytes(b"AC1032" + b"\0" * 64)
    assert "先转成 DXF" in extract_geometry(dwg).note
    bad = tmp_path / "坏.dxf"
    bad.write_text("not a dxf", encoding="utf-8")
    assert "读不出来" in extract_geometry(bad).note


# ---------------------------------------------------------------- 视图

def test_view_groups_layers_highlights_and_toggles(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from bll.dwg.geometry import extract_geometry
    from ui.widgets.dxf_view import DxfView

    _app = QApplication.instance() or QApplication([])
    view = DxfView()
    view.load_geometry(extract_geometry(make_dxf(tmp_path / "看.dxf")))
    assert view.has_drawing()
    assert set(view.layer_names()) >= {"GLASS", "AUX", "OFF"}
    assert not view.is_layer_visible("OFF") and view.is_layer_off("OFF")

    view.highlight({"GLASS"})
    assert view.highlighted() == {"GLASS"}
    assert view.layer_opacity("GLASS") == 1.0 and view.layer_opacity("AUX") < 0.2
    view.highlight(None)
    assert view.layer_opacity("AUX") == 1.0 and not view.highlighted()

    view.set_layer_visible("OFF", True)
    assert view.is_layer_visible("OFF")


def test_view_falls_back_to_bitmap(tmp_path: Path) -> None:
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QApplication

    from ui.widgets.dxf_view import DxfView

    _app = QApplication.instance() or QApplication([])
    png = tmp_path / "缩略图.png"
    pix = QPixmap(40, 30)
    pix.fill(QColor("black"))
    assert pix.save(str(png), "PNG")
    view = DxfView()
    assert view.load_image(png) and view.has_drawing()
    assert not view.load_image(tmp_path / "没有.png")
