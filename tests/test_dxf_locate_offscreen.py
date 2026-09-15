"""图纸定位：把视野挪到某个图号上（2026-09-14 第二期）。

在此之前 `ui/widgets/dxf_view.DxfView` 只能按**图层**点亮（`highlight`），
图号具体画在哪儿一点办法都没有——核对页报「料单点名了图号 BLJG-201，图纸里没有」，
人打开图之后还得自己在几百条标注里找。

两条必须如实说的边界（本文件逐条锁住）：
- 每层只画前 `_MAX_TEXTS_PER_LAYER` 条文字（幕墙图上千条标注，全画拖慢缩放），
  落在这之外的图号**图上根本没画**，挪过去是空的；
- 画的时候 y 取负（CAD 向上为正），所以居中用的是场景坐标不是 DXF 原坐标。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

DXF = ROOT / "samples" / "玻璃编号图.dxf"


@pytest.fixture
def view():
    from ui.widgets.dxf_view import DxfView

    _app = QApplication.instance() or QApplication([])
    return DxfView()


def test_center_on_an_empty_view_says_so_instead_of_crashing(view) -> None:
    """没装图就调也不许抛——Qt 槽里抛异常的表现正好是「点了没反应」。"""
    found, said = view.center_on_text("BLJG-201")
    assert not found and "没找到" in said
    assert view.center_on_text("") == (False, "")


@pytest.mark.skipif(not DXF.is_file(), reason="要真实样例图纸")
def test_center_on_a_real_drawing_number(view) -> None:
    from bll.dwg.geometry import extract_geometry

    view.load_geometry(extract_geometry(DXF))
    before = view.transform()
    found, said = view.center_on_text("BL-101")
    assert found and "BL-101" in said
    assert view.transform() != before, "挪过去要真的改变视图"
    assert view._marker is not None, "要留一个记号，不然人不知道挪到哪了"  # noqa: SLF001


@pytest.mark.skipif(not DXF.is_file(), reason="要真实样例图纸")
def test_a_number_that_is_not_on_the_drawing_is_reported(view) -> None:
    """找不到就说找不到，并点明「可能超出显示上限」这条真实原因。"""
    from bll.dwg.geometry import extract_geometry

    view.load_geometry(extract_geometry(DXF))
    found, said = view.center_on_text("根本没有这个号")
    assert not found
    assert "没找到" in said and "显示上限" in said


@pytest.mark.skipif(not DXF.is_file(), reason="要真实样例图纸")
def test_marker_is_replaced_not_piled_up(view) -> None:
    from bll.dwg.geometry import extract_geometry

    view.load_geometry(extract_geometry(DXF))
    view.center_on_text("BL-101")
    first = view._marker                                    # noqa: SLF001
    view.center_on_text("BL-102")
    assert view._marker is not first                        # noqa: SLF001
    assert first not in view._scene.items(), "上一个记号要撤掉，不能越积越多"  # noqa: SLF001


def test_format_page_defers_centring_until_the_drawing_is_read(tmp_path, monkeypatch) -> None:
    """读图跑在 QThread 里，`open_path` 返回时图还没画出来——当场居中必然落空。"""
    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    f = tmp_path / "图.dxf"
    f.write_text("0\nSECTION\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(page._view, "center_on_text",                 # noqa: SLF001
                        lambda n, **k: (calls.append(n), (False, ""))[1])
    page.apply_params({"path": str(f), "drawing_no": "BLJG-201"})
    assert calls == [], "图还没读完就不许居中"
    assert page._pending_drawing_no == "BLJG-201"                     # noqa: SLF001


def test_check_page_hands_drawings_to_the_format_page(tmp_path, monkeypatch) -> None:
    """核对页自己没有图纸预览，也不该为这一条破例装一个。"""
    from activity.check_activity import CheckActivity
    from bll.check.locate import LocatePlan

    _app = QApplication.instance() or QApplication([])
    page = CheckActivity()
    went = []
    monkeypatch.setattr(page, "go", lambda key, params=None: went.append((key, params)))
    page._open_plan(LocatePlan(kind="dxf", path=str(tmp_path / "图.dxf"),  # noqa: SLF001
                               drawing_no="BLJG-201", ok=True, depth="drawing_no"))
    assert went and went[0][0] == "format"
    assert went[0][1]["drawing_no"] == "BLJG-201"
    assert went[0][1]["focus"] == "readhints"
