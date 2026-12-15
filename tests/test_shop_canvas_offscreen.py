"""车间草稿本的画布与任务单窗（`ui/widgets/shop_canvas.py`、`ui/widgets/shop_sheet_window.py`，2026-12-02）。

锁：
- **坐标**：页的局部坐标就是页的点——贴没贴页图、缩放到几倍，同一笔的 `pts` 画在同一个地方；页图按「页宽点 / 图宽像素」缩上去；
- **笔**：合成的按下 / 移动 / 抬起发出一条 stroke，`pts` 等于 `ink.prepare(同样的点)`、图层是当前层、过得了服务端那道形状核对；
  超长的一笔断成几条（后一条的头 = 前一条的尾），撤销时一起擦；
- **勾**：点一行（点在哪儿都算）发当前层的 `tick`、再点发 `untick`，字形就是 `ink.tick_glyph`；点「图」那一格发 `drawing_requested`；
  当前层不可写、不可见、这张单锁着时一条都不发；
- **进来的标注**：按 cid 去重、照序号折（与 `ink.fold` 对得上），画在各自图层的容器里，图层一藏整层不见；`untick` / `erase` 去掉对应的项；
- **对账**：`rejected` 的撤掉并把原因发出来，`ok` 的变实、回声再来不重画，`noop` 照服务端的样子留着；
- **橡皮**只擦当前层的笔；**撤销**对笔迹发 `erase`、对勾发反向的；
- **换一版清单**：勾按行键接上、版面没动的页上的手写留着；
- **窗**：`show_sheet` 之后对每个 sha 发一次 `page_wanted`；撤回 / 走完流程 / ERP 里撤了时画布锁住、最上面那一行写着那一句；
  版本变了发 `reload_wanted`（只发一次）；图层面板不可写的层单选灰着；页签与画布互相跟着走；关窗发一次 `closed`；
- **字**：窗里每个控件的悬停要么空、要么是它的名字或数据，没有图形字符（铁律 5 / 12）。

合成鼠标一律手搓 `QMouseEvent` 发到 `viewport()`：Win7 那套 PySide2 上 `QTest.mouseMove(控件)` 只挪光标、不发事件。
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
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsEllipseItem, QGraphicsPathItem, QWidget  # noqa: E402

from bll.shop import config as shop_config  # noqa: E402
from bll.shop import ink, model, text  # noqa: E402
from tests import probes_shop as ps  # noqa: E402
from ui.widgets import shop_canvas  # noqa: E402
from ui.widgets.shop_canvas import ShopCanvas  # noqa: E402
from ui.widgets.shop_sheet_window import ShopSheetWindow  # noqa: E402
from tests.every_row import every_row

pytestmark = pytest.mark.usefixtures("no_slot_errors")

_app = QApplication.instance() or QApplication([])

FLOW = ["切割", "磨边", "钢化", "中空"]
PLANNER = shop_config.DEFAULTS["layers"]["planner"]
SHEET = "spage1"
DRAWING = "dabcp1"
SHEET_SHA = "a" * 64
DRAWING_SHA = "b" * 64
PAGE_W, PAGE_H = 842.0, 595.0
ROW_H = 34
MAX_POINTS = shop_config.DEFAULTS["marks"]["max_points"]


# ---------------------------------------------------------------- 假清单

def _flow() -> list:
    return shop_config.flow_colors(FLOW, shop_config.settings({}))


def _color(layer: str) -> str:
    return {f["name"]: f["color"] for f in _flow()}[layer]


def _row(i: int, *, y0=None, drawings=None) -> dict:
    y0 = 100 + i * ROW_H if y0 is None else y0
    return {"key": f"row{i + 1}", "seq": i + 1, "glass_no": f"BL-{i + 1:02d}", "w": 1000 + i, "h": 2000, "qty": 2,
            "page": 0, "y0": y0, "y1": y0 + ROW_H,
            "cells": {s: [500 + j * 40, y0, 540 + j * 40, y0 + ROW_H] for j, s in enumerate(FLOW)},
            "dwg": [440, y0, 480, y0 + ROW_H],
            "drawings": ([DRAWING] if i == 0 else []) if drawings is None else drawings}


def _rows(n: int = 3) -> list:
    return [_row(i) for i in range(n)]


def _pages() -> list:
    return [{"key": SHEET, "sha": SHEET_SHA, "w": PAGE_W, "h": PAGE_H, "title": "任务单"},
            {"key": DRAWING, "sha": DRAWING_SHA, "w": 1191.0, "h": 842.0, "title": "BLJG-201 幕墙玻璃加工图"}]


def _manifest(*, changed=(), sheet_key: str = SHEET, rows=None) -> dict:
    return {"v": 1, "task": {"task_no": "JX260801004.1"}, "flow": _flow(),
            "pages": [{"key": sheet_key, "sha": SHEET_SHA, "w": PAGE_W, "h": PAGE_H, "px": [1754, 1240]}],
            "rows": _rows() if rows is None else rows,
            "drawings": [{"key": DRAWING, "sha": DRAWING_SHA, "w": 1191, "h": 842, "px": [2481, 1754],
                          "title": "BLJG-201 幕墙玻璃加工图", "how": "ref", "pending": False}],
            "changed": list(changed), "synced_at": "2026-12-02 10:00:00"}


def _opened(*, state: str = model.RELEASED, writable=("钢化",), rev: int = 1, sheet_id: int = 7, **kw) -> dict:
    """`bll/shop/service.open_sheet` 交回的那个样子。"""
    head = {"id": sheet_id, "state": state, "state_zh": model.STATE_ZH[state], "rev": rev, "mark_seq": 0,
            "synced_at": "2026-12-02 10:00:00"}
    sheet = {"id": sheet_id, "task_no": "JX260801004.1", "order_no": "JX260801004", "customer": "某客户",
             "project": "某项目", "product": "6mm钢化", "flow": list(FLOW), "rev": rev, "state": state,
             "state_zh": model.STATE_ZH[state], "synced_at": "2026-12-02 10:00:00"}
    return {"sheet": sheet, "manifest": _manifest(**kw), "layers": FLOW + [PLANNER], "writable": list(writable),
            "head": head}


# ---------------------------------------------------------------- 手

def _settle_events() -> None:
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()


def _canvas(*, writable=("钢化",), active: str = "钢化", tool: str = shop_canvas.TOOL_HAND, rows=None) -> ShopCanvas:
    canvas = ShopCanvas()
    canvas.resize(900, 700)
    canvas.set_pages(_pages())
    canvas.set_rows(_rows() if rows is None else rows, _flow())
    canvas.set_writable(writable)
    canvas.set_active_layer(active)
    canvas.set_tool(tool)
    canvas.show()
    _app.processEvents()
    return canvas


def _collect(signal) -> list:
    got: list = []
    signal.connect(lambda *args: got.append(args[0] if len(args) == 1 else args))
    return got


def _mouse(kind, pos, button, buttons) -> QMouseEvent:
    # 六个参数那种写法 PySide6 与 Win7 那套 PySide2 都认
    return QMouseEvent(kind, QPointF(pos), QPointF(pos), button, buttons, Qt.KeyboardModifier.NoModifier)


def _press(canvas, pos) -> None:
    QApplication.sendEvent(canvas.viewport(), _mouse(QEvent.Type.MouseButtonPress, pos, Qt.MouseButton.LeftButton,
                                                     Qt.MouseButton.LeftButton))


def _move(canvas, pos) -> None:
    QApplication.sendEvent(canvas.viewport(), _mouse(QEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton,
                                                     Qt.MouseButton.LeftButton))


def _release(canvas, pos) -> None:
    QApplication.sendEvent(canvas.viewport(), _mouse(QEvent.Type.MouseButtonRelease, pos, Qt.MouseButton.LeftButton,
                                                     Qt.MouseButton.NoButton))


def _click(canvas, pos) -> None:
    _press(canvas, pos)
    _release(canvas, pos)


def _drag(canvas, points) -> None:
    _press(canvas, points[0])
    for pos in points[1:]:
        _move(canvas, pos)
    _release(canvas, points[-1])


def _at(canvas, key: str, x: float, y: float) -> QPoint:
    return ps.view_pos(canvas, key, x, y)


def _wheel(canvas, delta: int, mods) -> None:
    pos = QPointF(canvas.viewport().rect().center())
    QApplication.sendEvent(canvas.viewport(), QWheelEvent(pos, pos, QPoint(0, 0), QPoint(0, delta),
                                                          Qt.MouseButton.NoButton, mods,
                                                          Qt.ScrollPhase.NoScrollPhase, False))
    # 带修饰键的事件之后补一次不带修饰键的抬键：离屏平台会把全局修饰键停在那儿，后面的用例跟着遭殃
    QTest.keyRelease(canvas, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)


def _stroke(layer: str, pts, *, page: str = SHEET, seq: int = 0, color: str = "#D4380D", w: int = 20) -> dict:
    mark = {"cid": ink.new_cid(), "op": "stroke", "layer": layer, "page": page, "color": color, "w": w,
            "pts": list(pts)}
    if seq:
        mark["seq"] = seq
    return mark


def _tick(layer: str, row: str, *, op: str = "tick", seq: int = 0) -> dict:
    mark = {"cid": ink.new_cid(), "op": op, "layer": layer, "row": row}
    if seq:
        mark["seq"] = seq
    return mark


def _erase(layer: str, target: str, *, seq: int = 0) -> dict:
    mark = {"cid": ink.new_cid(), "op": "erase", "layer": layer, "target": target}
    if seq:
        mark["seq"] = seq
    return mark


def _path_pts(item) -> list:
    """一条笔迹项的折线顶点（页的点 ×10、取整），好跟操作里的 `pts` 比。"""
    path = item.path()
    out = []
    for i in range(path.elementCount()):
        el = path.elementAt(i)
        out.extend((int(round(el.x * ink.SCALE)), int(round(el.y * ink.SCALE))))
    return out


def _page_png(path: Path, width: int = 1684, height: int = 1190) -> str:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    assert image.save(str(path))
    return str(path)


# ================================================================ 坐标

def test_a_stroke_sits_at_the_same_page_points_with_or_without_the_image_and_at_any_zoom(tmp_path) -> None:
    canvas = _canvas()
    try:
        mark = _stroke("磨边", [1000, 1000, 3000, 2500, 5000, 1200], seq=1)
        canvas.apply_marks([mark])
        item = ps.stroke_item(canvas, mark["cid"])
        page = ps.page_item(canvas, SHEET)
        assert isinstance(item, QGraphicsPathItem) and _path_pts(item) == mark["pts"]
        assert abs(item.pen().widthF() - 2.0) < 1e-9, "线宽 = w / 10 点"
        assert item.pen().capStyle() == Qt.PenCapStyle.RoundCap and item.pen().joinStyle() == Qt.PenJoinStyle.RoundJoin
        assert item.pen().color().name().upper() == mark["color"]
        assert abs(page.rect().width() - PAGE_W) < 1e-9 and abs(page.rect().height() - PAGE_H) < 1e-9

        first = item.mapToScene(item.path().elementAt(0).x, item.path().elementAt(0).y)
        assert abs(first.x() - (page.pos().x() + 100.0)) < 1e-6 and abs(first.y() - (page.pos().y() + 100.0)) < 1e-6

        canvas.set_page_image(SHEET_SHA, _page_png(tmp_path / "页.png"))       # 图是页的两倍宽：每像素半个点
        pix = ps.pix_item(canvas, SHEET)
        assert pix is not None and abs(pix.scale() - PAGE_W / 1684.0) < 1e-9
        covered = pix.sceneBoundingRect()
        assert abs(covered.width() - PAGE_W) < 0.01 and abs(covered.left() - page.pos().x()) < 0.01
        assert pix.zValue() < ps.layer_item(canvas, SHEET, "磨边").zValue(), "页图垫在标注下面"

        before = ps.zoom(canvas)
        canvas.zoom_by(2.0)
        assert abs(ps.zoom(canvas) - before * 2.0) < 1e-9 and not ps.fit_sticks(canvas)
        assert ps.stroke_item(canvas, mark["cid"]) is item and _path_pts(item) == mark["pts"], "缩放不动笔迹的坐标"
        again = item.mapToScene(item.path().elementAt(0).x, item.path().elementAt(0).y)
        assert abs(again.x() - first.x()) < 1e-6 and abs(again.y() - first.y()) < 1e-6
    finally:
        canvas.close()
        _settle_events()


def test_the_same_hand_movement_gives_the_same_points_at_two_zoom_levels() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        target = [(120.0, 110.0), (180.0, 150.0), (260.0, 120.0)]
        _drag(canvas, [_at(canvas, SHEET, x, y) for x, y in target])
        canvas.zoom_by(1.7)
        _drag(canvas, [_at(canvas, SHEET, x, y) for x, y in target])
        assert len(got) == 2
        a, b = got[0][0]["pts"], got[1][0]["pts"]
        assert len(a) == len(b) == 6
        # 视口位置取整到像素，两种缩放下落回页上差不到一个像素（≈ 1 点 = 10 分点）
        assert all(abs(x - y) <= 12 for x, y in zip(a, b)), (a, b)
        assert all(abs(v - int(t * ink.SCALE)) <= 12 for v, t in zip(a, [c for p in target for c in p])), a
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 笔

def test_a_pen_stroke_goes_out_as_one_prepared_stroke_on_the_active_layer() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        canvas.set_pen("", ink.PEN_WIDTHS[2])
        hand = [_at(canvas, SHEET, x, y) for x, y in ((100, 100), (140, 130), (200, 120), (260, 180), (300, 181))]
        _drag(canvas, hand)

        assert len(got) == 1 and isinstance(got[0], list) and len(got[0]) == 1
        op = got[0][0]
        on_page = [ps.page_point(canvas, pos) for pos in hand]
        assert {key for key, _x, _y in on_page} == {SHEET}
        expected = ink.prepare([(x, y) for _key, x, y in on_page], max_points=MAX_POINTS)
        assert len(expected) == 1 and op["pts"] == expected[0], "抬笔时做的就是 ink.prepare 那一套"
        assert all(isinstance(v, int) and not isinstance(v, bool) for v in op["pts"])
        assert (op["op"], op["layer"], op["page"]) == ("stroke", "钢化", SHEET)
        assert op["w"] == ink.PEN_WIDTHS[2] and op["color"] == _color("钢化"), "没挑墨色：跟着当前图层的颜色"
        assert ink.norm_cid(op["cid"]) == op["cid"]
        cleaned, why = ink.clean_op(op, max_points=MAX_POINTS, max_bytes=32768)
        assert cleaned is not None, why

        # 先乐观地画上：在当前层的容器里，淡一档（还没回话）
        item = ps.stroke_item(canvas, op["cid"])
        assert item is not None and item.parentItem() is ps.layer_item(canvas, SHEET, "钢化")
        assert item.opacity() < 1.0 and ps.pending_cids(canvas) == [op["cid"]]
        assert _path_pts(item) == op["pts"]

        canvas.set_pen("#2f6fe0", ink.PEN_WIDTHS[0])
        _drag(canvas, hand[:2])
        assert got[1][0]["color"] == "#2F6FE0" and got[1][0]["w"] == ink.PEN_WIDTHS[0]
    finally:
        canvas.close()
        _settle_events()


def test_a_tap_with_the_pen_is_a_dot_and_a_stroke_off_the_page_is_clamped() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        spot = _at(canvas, SHEET, 300, 300)
        _click(canvas, spot)
        dot = got[0][0]
        assert len(dot["pts"]) in (2, 4) and len(set(zip(dot["pts"][0::2], dot["pts"][1::2]))) == 1
        item = ps.stroke_item(canvas, dot["cid"])
        assert isinstance(item, QGraphicsEllipseItem), "只有一个点：画直径等于线宽的实心圆"
        assert abs(item.rect().width() - dot["w"] / 10.0) < 1e-9

        # 从页里写到页的左边外面：出页的那一截贴着边（服务端存之前做的也是这一下）
        outside = QPoint(_at(canvas, SHEET, 0, 200).x() - 40, _at(canvas, SHEET, 0, 200).y())
        _drag(canvas, [_at(canvas, SHEET, 60, 200), outside])
        clamped = got[1][0]
        assert min(clamped["pts"][0::2]) == 0
        assert clamped["pts"] == ink.clamp_to_page(clamped["pts"], PAGE_W, PAGE_H)
        assert ink.clean_op(clamped, max_points=MAX_POINTS, max_bytes=32768)[0] is not None

        # 落笔不在任何一页上：什么都不发
        gap = QPoint(spot.x(), _at(canvas, SHEET, 0, PAGE_H).y() + 3)
        assert ps.page_point(canvas, gap)[0] is None
        _drag(canvas, [gap, QPoint(gap.x() + 30, gap.y())])
        assert len(got) == 2
    finally:
        canvas.close()
        _settle_events()


def test_a_very_long_stroke_is_cut_into_linked_strokes_and_undone_together() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        canvas.set_limits(4)
        got = _collect(canvas.ops_made)
        zigzag = [_at(canvas, SHEET, 80 + 30 * i, 300 + (40 if i % 2 else -40)) for i in range(12)]
        _drag(canvas, zigzag)
        assert len(got) == 1
        ops = got[0]
        expected = ink.prepare([ps.page_point(canvas, pos)[1:] for pos in zigzag], max_points=4)
        assert len(expected) > 1 and [op["pts"] for op in ops] == expected
        for prev, nxt in zip(ops, ops[1:]):
            assert prev["pts"][-2:] == nxt["pts"][:2], "下一笔的第一个点 = 上一笔的最后一个点"
            assert len(prev["pts"]) // 2 <= 4
        assert len({op["cid"] for op in ops}) == len(ops) and ps.undo_depth(canvas) == 1

        canvas.undo()
        erases = got[1]
        assert [e["op"] for e in erases] == ["erase"] * len(ops)
        assert {e["target"] for e in erases} == {op["cid"] for op in ops} and {e["layer"] for e in erases} == {"钢化"}
        assert ps.stroke_cids(canvas) == set()
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 勾

def test_clicking_a_row_ticks_the_active_layers_cell_and_clicking_again_unticks_it() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        drawings = _collect(canvas.drawing_requested)
        _click(canvas, _at(canvas, SHEET, 200, 117))            # 第 1 行左边空白处：点在这一行哪儿都算
        op = got[0][0]
        assert (op["op"], op["layer"], op["row"]) == ("tick", "钢化", "row1") and ink.norm_cid(op["cid"])
        assert ink.clean_op(op, max_points=MAX_POINTS, max_bytes=32768)[0] is not None

        item = ps.tick_item(canvas, "row1", "钢化")
        cell = _rows()[0]["cells"]["钢化"]
        assert _path_pts(item) == ink.tick_glyph(cell), "勾的字形只有 ink.tick_glyph 这一份"
        assert abs(item.pen().widthF() - ink.tick_width(cell) / 10.0) < 1e-9
        assert item.pen().color().name().upper() == _color("钢化")
        assert item.parentItem() is ps.layer_item(canvas, SHEET, "钢化") and item.opacity() < 1.0

        _click(canvas, _at(canvas, SHEET, 510, 151))            # 第 2 行、点在「切割」那一格里：照旧只认当前层
        assert (got[1][0]["op"], got[1][0]["layer"], got[1][0]["row"]) == ("tick", "钢化", "row2")
        assert ps.tick_keys(canvas) == {("row1", "钢化"), ("row2", "钢化")}

        _click(canvas, _at(canvas, SHEET, 700, 117))            # 再点第 1 行：取反
        assert (got[2][0]["op"], got[2][0]["layer"], got[2][0]["row"]) == ("untick", "钢化", "row1")
        assert ps.tick_item(canvas, "row1", "钢化") is None

        _click(canvas, _at(canvas, SHEET, 200, 60))             # 表头那一截不是哪一行
        assert len(got) == 3 and drawings == []
    finally:
        canvas.close()
        _settle_events()


def test_the_drawing_cell_asks_for_the_matched_drawing_page_and_never_ticks() -> None:
    for tool in (shop_canvas.TOOL_HAND, shop_canvas.TOOL_TICK):
        canvas = _canvas(tool=tool)
        try:
            got = _collect(canvas.ops_made)
            drawings = _collect(canvas.drawing_requested)
            _click(canvas, _at(canvas, SHEET, 460, 117))        # 第 1 行「图」那一格：对上了一张
            assert drawings == [DRAWING] and got == []
            _click(canvas, _at(canvas, SHEET, 460, 151))        # 第 2 行没对上图纸：不跳，也不当成点这一行
            assert drawings == [DRAWING] and got == []
            if tool == shop_canvas.TOOL_HAND:
                _click(canvas, _at(canvas, SHEET, 200, 117))    # 平移工具下点一行：什么都不做
                assert got == []
        finally:
            canvas.close()
            _settle_events()


def test_only_rows_matched_to_a_drawing_get_a_mark_in_their_drawing_cell() -> None:
    canvas = _canvas()
    try:
        rows = {r["key"]: r for r in _rows()}
        want = {k for k, r in rows.items() if r.get("drawings")}
        assert want and ps.dwg_rows(canvas) == want
        assert len(want) < len(rows)                                    # 没对上图纸的行没有记号
        again = [dict(r, drawings=[]) for r in _rows()]
        canvas.set_rows(again, _flow())                                  # 换一版、一行都没对上：记号全拿掉
        assert ps.dwg_rows(canvas) == set()
    finally:
        canvas.close()
        _settle_events()


def test_a_drag_in_tick_mode_pans_instead_of_ticking() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        start = _at(canvas, SHEET, 200, 117)
        _drag(canvas, [start, QPoint(start.x() + 5, start.y() + 40), QPoint(start.x() + 5, start.y() + 80)])
        assert got == [] and ps.tick_keys(canvas) == set()
    finally:
        canvas.close()
        _settle_events()


def test_nothing_is_written_when_the_layer_is_not_writable_or_the_sheet_is_locked() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        drawings = _collect(canvas.drawing_requested)
        row, far = _at(canvas, SHEET, 200, 117), _at(canvas, SHEET, 320, 260)

        def poke() -> None:
            for tool in (shop_canvas.TOOL_TICK, shop_canvas.TOOL_PEN, shop_canvas.TOOL_ERASER):
                canvas.set_tool(tool)
                assert ps.tool_now(canvas) == shop_canvas.TOOL_HAND, "写不了的时候都退成平移"
                _click(canvas, row)
                _drag(canvas, [row, far])
            canvas.undo()

        canvas.set_active_layer("切割")                          # 当前层不在可写的那几层里
        poke()
        canvas.set_active_layer("")                              # 只看
        poke()
        canvas.set_active_layer("钢化")
        canvas.set_layer_visible("钢化", False)                  # 当前层藏着
        poke()
        canvas.set_layer_visible("钢化", True)
        canvas.set_locked(True)                                  # 这张单现在不能写
        poke()
        assert got == [] and ps.tick_keys(canvas) == set() and ps.stroke_cids(canvas) == set()

        canvas.set_tool(shop_canvas.TOOL_HAND)
        _click(canvas, _at(canvas, SHEET, 460, 117))             # 锁着照样能点「图」跳过去
        assert drawings == [DRAWING]

        canvas.set_locked(False)
        canvas.set_tool(shop_canvas.TOOL_TICK)
        _click(canvas, row)
        assert len(got) == 1 and got[0][0]["op"] == "tick"
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 进来的标注

def test_incoming_marks_are_deduplicated_and_drawn_inside_their_layers() -> None:
    canvas = _canvas()
    try:
        tick = _tick("切割", "row1", seq=1)
        ink_a = _stroke("磨边", [1000, 3000, 4000, 3000], seq=2, color="#389E0D", w=40)
        ink_b = _stroke("钢化", [2000, 2000, 2000, 6000], page=DRAWING, seq=3)
        dot = _stroke("磨边", [5000, 5000], seq=4, w=40)
        canvas.apply_marks([ink_b, tick, dot, ink_a])            # 乱着来的一批：照序号画
        items = {m["cid"]: ps.stroke_item(canvas, m["cid"]) for m in (ink_a, ink_b, dot)}
        tick_item = ps.tick_item(canvas, "row1", "切割")
        assert all(items.values()) and tick_item is not None
        assert items[ink_a["cid"]].parentItem() is ps.layer_item(canvas, SHEET, "磨边")
        assert items[ink_b["cid"]].parentItem() is ps.layer_item(canvas, DRAWING, "钢化")
        assert tick_item.parentItem() is ps.layer_item(canvas, SHEET, "切割")
        assert tick_item.pen().color().name().upper() == _color("切割"), "勾的颜色 = 那一层的颜色"
        assert items[ink_a["cid"]].pen().color().name().upper() == "#389E0D", "笔迹用它自己的颜色"
        assert isinstance(items[dot["cid"]], QGraphicsEllipseItem) and abs(items[dot["cid"]].rect().width() - 4.0) < 1e-9
        assert all(item.opacity() == 1.0 for item in list(items.values()) + [tick_item]), "服务端来的是实的"
        assert ps.pending_cids(canvas) == []

        canvas.apply_marks([tick, ink_a, ink_b, dot])            # 同一批再来一次：一条都不重画
        assert {m["cid"]: ps.stroke_item(canvas, m["cid"]) for m in (ink_a, ink_b, dot)} == items
        assert ps.tick_item(canvas, "row1", "切割") is tick_item
        assert ps.stroke_cids(canvas) == set(items) and ps.tick_keys(canvas) == {("row1", "切割")}

        # 图层按工艺流程的先后叠着：后一道工序在上面
        assert ps.layer_item(canvas, SHEET, "切割").zValue() < ps.layer_item(canvas, SHEET, "磨边").zValue()

        canvas.set_layer_visible("磨边", False)
        assert not ps.layer_item(canvas, SHEET, "磨边").isVisible()
        assert not items[ink_a["cid"]].isVisible() and not items[dot["cid"]].isVisible()
        assert tick_item.isVisible() and items[ink_b["cid"]].isVisible(), "别的图层不受牵连"
        late = _stroke("磨边", [100, 100, 900, 900], page=DRAWING, seq=5)
        canvas.apply_marks([late])                               # 藏着的图层后来才用到的那一页，容器也是藏着的
        assert not ps.stroke_item(canvas, late["cid"]).isVisible()
        canvas.set_layer_visible("磨边", True)
        assert items[ink_a["cid"]].isVisible() and ps.stroke_item(canvas, late["cid"]).isVisible()
    finally:
        canvas.close()
        _settle_events()


def test_untick_and_erase_take_their_items_away_and_the_page_agrees_with_fold() -> None:
    canvas = _canvas()
    try:
        ink_a = _stroke("磨边", [1000, 3000, 4000, 3000], seq=2)
        ink_b = _stroke("钢化", [1000, 4000, 4000, 4000], seq=3)
        log = [_tick("切割", "row1", seq=1), ink_a, ink_b, _tick("钢化", "row2", seq=4)]
        canvas.apply_marks(log)
        assert ps.tick_keys(canvas) == {("row1", "切割"), ("row2", "钢化")}

        more = [_tick("切割", "row1", op="untick", seq=5),
                _erase("钢化", ink_a["cid"], seq=6),             # 擦与被擦的不在同一层：不作数
                _erase("钢化", ink_b["cid"], seq=7),
                _tick("切割", "row3", seq=8), _tick("切割", "row3", op="untick", seq=9), _tick("切割", "row3", seq=10),
                _tick("磨边", "没有这一行", seq=11)]
        canvas.apply_marks(more)
        assert ps.tick_item(canvas, "row1", "切割") is None
        assert ps.stroke_item(canvas, ink_b["cid"]) is None and ps.stroke_item(canvas, ink_a["cid"]) is not None

        folded = ink.fold(log + more)
        known_rows = {r["key"] for r in _rows()}
        assert ps.tick_keys(canvas) == {key for key in folded["ticks"] if key[0] in known_rows}
        assert ps.stroke_cids(canvas) == {m["cid"] for marks in folded["strokes"].values() for m in marks}

        # 晚到的小序号压不过已经有的大序号（同一个 (行, 图层) 上序号最大的说了算）
        canvas.apply_marks([_tick("切割", "row3", op="untick", seq=3)])
        assert ps.tick_item(canvas, "row3", "切割") is not None
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 对账

def test_settling_drops_the_rejected_op_and_says_why_and_keeps_the_rest() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        said = _collect(canvas.said)
        _click(canvas, _at(canvas, SHEET, 200, 117))
        _click(canvas, _at(canvas, SHEET, 200, 151))
        canvas.set_tool(shop_canvas.TOOL_PEN)
        _drag(canvas, [_at(canvas, SHEET, 100, 300), _at(canvas, SHEET, 200, 340)])
        tick1, tick2, stroke = got[0][0], got[1][0], got[2][0]
        assert ps.pending_cids(canvas) == [tick1["cid"], tick2["cid"], stroke["cid"]] and ps.undo_depth(canvas) == 3

        why = text.MARK_LAYER.format(layers="磨边")
        canvas.settle([{"cid": tick1["cid"], "status": "rejected", "seq": 0, "said": why},
                       {"cid": tick2["cid"], "status": "ok", "seq": 11, "said": ""},
                       {"cid": stroke["cid"], "status": "ok", "seq": 12, "said": ""},
                       {"cid": ink.new_cid(), "status": "ok", "seq": 13, "said": ""}])      # 不是这扇窗写的：不理
        assert ps.tick_item(canvas, "row1", "钢化") is None, "被退回的那个勾撤掉"
        assert said == [why, text.TICKED.format(seq="2", layer="钢化")]
        kept, stroke_item = ps.tick_item(canvas, "row2", "钢化"), ps.stroke_item(canvas, stroke["cid"])
        assert kept.opacity() == 1.0 and stroke_item.opacity() == 1.0, "认了的变实"
        assert ps.pending_cids(canvas) == [] and ps.undo_depth(canvas) == 2, "被退回的那一下不留在撤销里"

        # 自己那几条的回声随后跟着增量来了：不重画
        canvas.apply_marks([dict(tick2, seq=11), dict(stroke, seq=12)])
        assert ps.tick_item(canvas, "row2", "钢化") is kept and ps.stroke_item(canvas, stroke["cid"]) is stroke_item
    finally:
        canvas.close()
        _settle_events()


def test_noop_keeps_what_the_server_already_has_and_an_echo_before_the_reply_counts_as_settled() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        said = _collect(canvas.said)
        _click(canvas, _at(canvas, SHEET, 200, 117))
        tick = got[0][0]
        canvas.settle([{"cid": tick["cid"], "status": "noop", "seq": 0, "said": text.MARK_NOOP_TICKED}])
        item = ps.tick_item(canvas, "row1", "钢化")
        assert item is not None and item.opacity() == 1.0, "别的设备先勾了：照服务端的样子留着"
        assert said == [text.MARK_NOOP_TICKED] and ps.undo_depth(canvas) == 0

        _click(canvas, _at(canvas, SHEET, 200, 151))
        second = got[1][0]
        canvas.apply_marks([dict(second, seq=21, by="me")])       # 回声比回话先到
        assert ps.pending_cids(canvas) == [] and ps.tick_item(canvas, "row2", "钢化").opacity() == 1.0
        canvas.settle([{"cid": second["cid"], "status": "ok", "seq": 21, "said": ""}])
        assert ps.tick_item(canvas, "row2", "钢化") is not None and len(said) == 1
    finally:
        canvas.close()
        _settle_events()


def test_a_rejected_stroke_disappears_and_a_rejected_erase_puts_the_stroke_back() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        said = _collect(canvas.said)
        _drag(canvas, [_at(canvas, SHEET, 100, 300), _at(canvas, SHEET, 200, 340)])
        stroke = got[0][0]
        canvas.settle([{"cid": stroke["cid"], "status": "rejected", "seq": 0, "said": text.MARK_PAGE_FULL}])
        assert ps.stroke_cids(canvas) == set() and said == [text.MARK_PAGE_FULL] and ps.undo_depth(canvas) == 0

        theirs = _stroke("钢化", [1000, 4000, 4000, 4000], seq=5)
        canvas.apply_marks([theirs])
        canvas.set_tool(shop_canvas.TOOL_ERASER)
        _click(canvas, _at(canvas, SHEET, 250, 400))
        erase = got[1][0]
        assert (erase["op"], erase["target"]) == ("erase", theirs["cid"]) and ps.stroke_cids(canvas) == set()
        canvas.settle([{"cid": erase["cid"], "status": "rejected", "seq": 0, "said": text.MARK_NO_STROKE}])
        assert ps.stroke_cids(canvas) == {theirs["cid"]}, "擦没成：那一笔回来"
        assert said[-1] == text.MARK_NO_STROKE
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 橡皮与撤销

def test_the_eraser_only_takes_strokes_of_the_active_layer() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_ERASER)
    try:
        got = _collect(canvas.ops_made)
        mine = _stroke("钢化", [1000, 3000, 5000, 3000], seq=1)
        other = _stroke("磨边", [1000, 3000, 5000, 3000], seq=2)      # 叠在同一处、另一层
        away = _stroke("钢化", [1000, 5000, 5000, 5000], seq=3)
        canvas.apply_marks([mine, other, away])

        _click(canvas, _at(canvas, SHEET, 300, 380))              # 两笔中间的空白处：什么都不擦
        assert got == []
        _click(canvas, _at(canvas, SHEET, 300, 301))              # 离那一笔一个点：擦到
        erase = got[0][0]
        assert (erase["op"], erase["layer"], erase["target"]) == ("erase", "钢化", mine["cid"])
        assert ink.clean_op(erase, max_points=MAX_POINTS, max_bytes=32768)[0] is not None
        assert ps.stroke_cids(canvas) == {other["cid"], away["cid"]}, "另一层叠着的那一笔还在"
        _click(canvas, _at(canvas, SHEET, 300, 301))              # 同一处再点：当前层这里已经没有笔了
        assert len(got) == 1

        canvas.settle([{"cid": erase["cid"], "status": "ok", "seq": 4, "said": ""}])
        _drag(canvas, [_at(canvas, SHEET, 200, 460), _at(canvas, SHEET, 200, 500), _at(canvas, SHEET, 200, 540)])
        assert got[1][0]["target"] == away["cid"], "按住拖过去也擦"
        assert ps.stroke_cids(canvas) == {other["cid"]}
    finally:
        canvas.close()
        _settle_events()


def test_undo_erases_my_last_stroke_and_reverses_my_last_tick() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        canvas.undo()
        assert got == [], "没有可撤的：什么都不做"

        _drag(canvas, [_at(canvas, SHEET, 100, 300), _at(canvas, SHEET, 200, 340)])
        stroke = got[0][0]
        canvas.set_tool(shop_canvas.TOOL_TICK)
        _click(canvas, _at(canvas, SHEET, 200, 117))
        tick = got[1][0]
        canvas.settle([{"cid": stroke["cid"], "status": "ok", "seq": 1, "said": ""}])     # 一条认了、一条还没回话

        canvas.undo()
        back = got[2][0]
        assert (back["op"], back["layer"], back["row"]) == ("untick", "钢化", "row1") and back["cid"] != tick["cid"]
        assert ps.tick_item(canvas, "row1", "钢化") is None

        canvas.undo()
        wipe = got[3][0]
        assert (wipe["op"], wipe["layer"], wipe["target"]) == ("erase", "钢化", stroke["cid"])
        assert ps.stroke_cids(canvas) == set()

        canvas.undo()
        assert len(got) == 4 and ps.undo_depth(canvas) == 0

        # 撤销出来的那两条不进撤销（不然来回翻）；擦掉的那一笔别人的标注撤不到
        theirs = _stroke("钢化", [1000, 4000, 4000, 4000], seq=9)
        canvas.apply_marks([theirs])
        canvas.undo()
        assert len(got) == 4 and ps.stroke_cids(canvas) == {theirs["cid"]}
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 换一版清单

def test_a_new_revision_keeps_ticks_by_row_key_and_ink_on_pages_that_did_not_move() -> None:
    canvas = _canvas(tool=shop_canvas.TOOL_TICK)
    try:
        got = _collect(canvas.ops_made)
        on_sheet = _stroke("钢化", [1000, 3000, 4000, 3000], seq=1)
        on_drawing = _stroke("钢化", [1000, 3000, 4000, 3000], page=DRAWING, seq=2)
        canvas.apply_marks([on_sheet, on_drawing, _tick("切割", "row1", seq=3), _tick("切割", "row2", seq=4)])
        _click(canvas, _at(canvas, SHEET, 200, 185))              # 第 3 行自己勾一个，还没回话
        mine = got[0][0]

        # 新一版：任务单页的版面变了（页键换了）、第 1 行挪了位置、第 2 行没了；图纸页没动
        moved = _row(0, y0=300)
        pages = [dict(_pages()[0], key="spage2"), _pages()[1]]
        canvas.set_pages(pages)
        canvas.set_rows([moved, _row(2)], _flow())
        assert ps.page_keys(canvas) == ["spage2", DRAWING]
        tick = ps.tick_item(canvas, "row1", "切割")
        assert _path_pts(tick) == ink.tick_glyph(moved["cells"]["切割"]), "勾跟着那一行走到新位置"
        assert tick.parentItem() is ps.layer_item(canvas, "spage2", "切割")
        assert ps.tick_item(canvas, "row2", "切割") is None, "那一行没了：不画"
        assert ps.tick_item(canvas, "row3", "钢化").opacity() < 1.0, "没回话的那一条也接上"
        assert ps.stroke_cids(canvas) == {on_drawing["cid"]}, "图纸页没动手写留着；任务单页换了键，旧页上的不画"

        canvas.settle([{"cid": mine["cid"], "status": "ok", "seq": 5, "said": ""}])
        canvas.set_rows([_row(0), _row(1), _row(2)], _flow())     # 那一行又回来了：勾还在数据里
        assert ps.tick_keys(canvas) == {("row1", "切割"), ("row2", "切割"), ("row3", "钢化")}

        canvas.clear()                                            # 换了一张任务单：全忘掉
        canvas.set_pages(_pages())
        canvas.set_rows(_rows(), _flow())
        assert ps.tick_keys(canvas) == set() and ps.stroke_cids(canvas) == set() and ps.undo_depth(canvas) == 0
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 行、页、缩放、页图

def test_lighting_a_row_and_marking_changed_rows_sit_under_the_marks() -> None:
    canvas = _canvas()
    try:
        canvas.apply_marks([_tick("切割", "row2", seq=1)])
        canvas.set_changed(["row2", "没有这一行"])
        assert ps.changed_rows(canvas) == {"row2"}
        canvas.light_row("row2")
        lit = ps.lit_item(canvas)
        band = lit.rect()
        assert abs(band.top() - _rows()[1]["y0"]) < 1e-9 and abs(band.height() - ROW_H) < 1e-9
        assert abs(band.width() - PAGE_W) < 1e-9
        layer_z = ps.layer_item(canvas, SHEET, "切割").zValue()
        assert 0 <= lit.zValue() < layer_z, "垫在页图之上、标注之下"
        assert lit.brush().color().alpha() < 255
        canvas.light_row("")
        assert ps.lit_item(canvas) is None
    finally:
        canvas.close()
        _settle_events()


def test_showing_a_page_scrolls_there_and_tells_which_page_is_in_view() -> None:
    canvas = _canvas()
    try:
        pages = _collect(canvas.page_changed)
        assert canvas.current_page() == SHEET
        canvas.show_page(DRAWING)
        assert pages == [DRAWING] and canvas.current_page() == DRAWING
        top = canvas.mapFromScene(ps.page_item(canvas, DRAWING).sceneBoundingRect().topLeft())
        bar = canvas.verticalScrollBar()
        assert abs(top.y()) <= 2 or bar.value() == bar.maximum(), "那一页的顶在视口顶上（最后一页比视口矮时滚到底）"
        assert 0 <= top.y() < canvas.viewport().height()
        assert abs(ps.zoom(canvas) * 1191.0 - canvas.viewport().width()) < 30, "粘着适应宽度：照这一页的宽度重算"
        canvas.show_page("没有这一页")
        canvas.show_page(DRAWING)
        assert pages == [DRAWING]
        canvas.show_page(SHEET)
        assert pages == [DRAWING, SHEET]
    finally:
        canvas.close()
        _settle_events()


def test_ctrl_wheel_zooms_within_bounds_and_plain_wheel_scrolls() -> None:
    canvas = _canvas()
    try:
        fitted = ps.zoom(canvas)
        assert ps.fit_sticks(canvas) and abs(fitted * PAGE_W - canvas.viewport().width()) < 30
        _wheel(canvas, 120, Qt.KeyboardModifier.ControlModifier)
        assert ps.zoom(canvas) > fitted and not ps.fit_sticks(canvas)
        zoomed = ps.zoom(canvas)
        before = canvas.verticalScrollBar().value()
        _wheel(canvas, -120, Qt.KeyboardModifier.NoModifier)
        assert ps.zoom(canvas) == zoomed and canvas.verticalScrollBar().value() > before, "不带 Ctrl 是滚动"

        canvas.zoom_by(1000.0)
        assert abs(ps.zoom(canvas) - 8.0) < 1e-9
        canvas.zoom_by(1e-6)
        assert abs(ps.zoom(canvas) - 0.1) < 1e-9
        canvas.show_page(SHEET)
        canvas.fit_width()                                        # 适应的是眼前这一页的宽度
        assert ps.fit_sticks(canvas) and abs(ps.zoom(canvas) * PAGE_W - canvas.viewport().width()) < 30
        canvas.resize(600, 700)
        _app.processEvents()
        assert abs(ps.zoom(canvas) * PAGE_W - canvas.viewport().width()) < 30, "粘着的适应宽度跟着窗口重算"
    finally:
        canvas.close()
        _settle_events()


def test_page_images_are_read_only_near_the_viewport_and_a_broken_one_is_said_once(tmp_path) -> None:
    canvas = ShopCanvas()
    try:
        said = _collect(canvas.said)
        canvas.resize(700, 500)
        pages = [{"key": f"p{i}", "sha": f"{i:064d}", "w": PAGE_W, "h": PAGE_H, "title": f"任务单 {i + 1}"}
                 for i in range(12)]
        canvas.set_pages(pages)
        canvas.show()
        _app.processEvents()
        good = _page_png(tmp_path / "页.png", 842, 595)
        for page in pages:
            canvas.set_page_image(page["sha"], good)
        assert ps.pix_item(canvas, "p0") is not None and ps.pix_item(canvas, "p11") is None, "离得远的页先不读"
        for page in pages:
            canvas.show_page(page["key"])
            assert ps.pix_item(canvas, page["key"]) is not None
        held = [p["key"] for p in pages if ps.pix_item(canvas, p["key"]) is not None]
        assert "p11" in held and "p0" not in held and len(held) <= 6, held

        broken = tmp_path / "坏的.png"
        broken.write_bytes(b"not an image")
        canvas.show_page("p0")
        canvas.set_page_image(pages[0]["sha"], str(broken))
        assert ps.pix_item(canvas, "p0") is not None, "已经贴上的那张不因为后来的坏文件掉下来"
        canvas.set_pages(pages)                                   # 重摆之后要重读：这回读的是坏文件
        ps.load_images(canvas)
        ps.load_images(canvas)
        assert ps.pix_item(canvas, "p0") is None and said == [shop_canvas.IMAGE_BROKEN], "读不出来只说一次"
    finally:
        canvas.close()
        _settle_events()


# ================================================================ 窗

def _window(opened=None) -> ShopSheetWindow:
    window = ShopSheetWindow()
    window.resize(1100, 720)
    if opened is not None:
        window.show_sheet(opened)
    window.show()
    _app.processEvents()
    return window


def test_show_sheet_asks_once_for_every_page_image_it_does_not_have(tmp_path) -> None:
    window = ShopSheetWindow()
    try:
        wanted = _collect(window.page_wanted)
        opened = _opened()
        opened["manifest"]["drawings"].append({"key": "dabcp2", "sha": DRAWING_SHA, "w": 1191, "h": 842,
                                               "title": "", "how": "ref", "pending": False})       # 两页同一张图
        window.show_sheet(opened)
        assert wanted == [SHEET_SHA, DRAWING_SHA], "一个 sha 只要一次"
        assert ps.tab_titles(window) == ["任务单", "BLJG-201 幕墙玻璃加工图", "图纸 2"]
        assert "JX260801004.1" in window.windowTitle()

        window.set_page_image(SHEET_SHA, _page_png(tmp_path / "页.png"))
        canvas = ps.canvas_of(window)
        ps.load_images(canvas)
        assert ps.pix_item(canvas, SHEET) is not None

        window.show_sheet(_opened(rev=2))                         # 同一张单出了新版本：到手的页图留着
        assert wanted == [SHEET_SHA, DRAWING_SHA, DRAWING_SHA]
        ps.load_images(canvas)
        assert ps.pix_item(canvas, SHEET) is not None

        window.show_sheet(_opened(sheet_id=8))                    # 换了一张单：页图重新要
        assert wanted[-2:] == [SHEET_SHA, DRAWING_SHA] and ps.image_paths(canvas) == {}
    finally:
        window.close()
        _settle_events()


@every_row(("state", "sentence"), [(model.WITHDRAWN, text.WITHDRAWN), (model.DONE, text.DONE),
                                                 (model.GONE, text.GONE)])
def test_a_sheet_that_is_withdrawn_done_or_gone_is_locked_and_says_so(state: str, sentence: str) -> None:
    window = _window(_opened(state=state, writable=()))
    try:
        canvas = ps.canvas_of(window)
        assert ps.locked(canvas) and ps.alert_text(window) == sentence
        head = ps.head_text(window)
        for part in ("JX260801004.1", "某客户", "某项目", model.STATE_ZH[state],
                     text.SYNCED_AT.format(at="2026-12-02 10:00:00")):
            assert part in head, (part, head)
        for tool in (shop_canvas.TOOL_TICK, shop_canvas.TOOL_PEN, shop_canvas.TOOL_ERASER):
            assert not ps.tool_button(window, tool).isEnabled()
        assert not ps.undo_button(window).isEnabled()
    finally:
        window.close()
        _settle_events()


def test_a_released_sheet_is_writable_and_changed_rows_are_called_out() -> None:
    window = _window(_opened(changed=["row2"]))
    try:
        canvas = ps.canvas_of(window)
        assert not ps.locked(canvas) and ps.alert_text(window) == text.CHANGED
        assert ps.changed_rows(canvas) == {"row2"}
        assert ps.tool_button(window, shop_canvas.TOOL_TICK).isEnabled()
        window.show_sheet(_opened(rev=2))
        assert ps.alert_text(window) == "" and ps.changed_rows(canvas) == set()

        blank = _opened(sheet_id=9)
        blank["sheet"].update(customer="", project="")
        window.show_sheet(blank)
        assert "客户：未提供" in ps.head_text(window) and "项目：未提供" in ps.head_text(window), "缺值如实说"
    finally:
        window.close()
        _settle_events()


def test_set_head_locks_on_a_state_change_and_asks_to_reload_once_per_new_revision() -> None:
    window = _window(_opened())
    try:
        canvas = ps.canvas_of(window)
        reloads = _collect(window.reload_wanted)
        head = dict(_opened()["head"])
        window.set_head(head)
        assert reloads == [] and not ps.locked(canvas)

        window.set_head(dict(head, rev=2, synced_at="2026-12-02 11:00:00"))
        window.set_head(dict(head, rev=2, synced_at="2026-12-02 11:00:00"))       # 隔几秒又来一次：不再发
        assert len(reloads) == 1 and ps.locked(canvas) and ps.alert_text(window) == text.CHANGED
        assert text.SYNCED_AT.format(at="2026-12-02 11:00:00") in ps.head_text(window)
        window.show_sheet(_opened(rev=2))
        assert not ps.locked(canvas) and ps.alert_text(window) == ""

        head2 = dict(_opened(rev=2)["head"])
        window.set_head(dict(head2, state=model.WITHDRAWN))
        assert ps.locked(canvas) and ps.alert_text(window) == text.WITHDRAWN and len(reloads) == 1
        assert model.STATE_ZH[model.WITHDRAWN] in ps.head_text(window)
        window.set_head(dict(head2, state=model.RELEASED))        # 又下发了：能写哪几层要重取
        assert not ps.locked(canvas) and len(reloads) == 2 and ps.alert_text(window) == ""
    finally:
        window.close()
        _settle_events()


def test_the_layer_panel_shows_my_layers_and_greys_out_the_ones_i_cannot_write() -> None:
    window = _window(_opened(writable=("磨边", "钢化")))
    try:
        canvas = ps.canvas_of(window)
        rows = ps.layer_rows(window)
        assert list(rows) == FLOW + [PLANNER]
        assert {name: write.isEnabled() for name, (_show, write) in rows.items()} == {
            "切割": False, "磨边": True, "钢化": True, "中空": False, PLANNER: False}
        assert [name for name, (_show, write) in rows.items() if write.isChecked()] == ["磨边"], "缺省写可写的第一层"
        assert ps.active_layer(canvas) == "磨边"
        assert {name: show.isChecked() for name, (show, _write) in rows.items()} == {
            "切割": False, "磨边": True, "钢化": True, "中空": False, PLANNER: True}, "缺省显示可写的那几层与排单"
        assert all(ps.layer_shown(canvas, name) == show.isChecked() for name, (show, _write) in rows.items())
        assert not rows["磨边"][0].isEnabled(), "正在写的那一层恒显示"

        rows["切割"][0].setChecked(True)
        rows["钢化"][0].setChecked(False)
        assert ps.layer_shown(canvas, "切割") and not ps.layer_shown(canvas, "钢化")
        rows["钢化"][1].setChecked(True)                           # 改写「钢化」：它跟着显示出来
        assert ps.active_layer(canvas) == "钢化" and ps.layer_shown(canvas, "钢化")
        assert rows["钢化"][0].isChecked() and not rows["钢化"][0].isEnabled() and rows["磨边"][0].isEnabled()
        assert ps.ink_chips(window)[0].ink == _color("钢化"), "图层色那一枚跟着当前图层"

        window.show_sheet(_opened(writable=("磨边", "钢化"), rev=2))      # 出了新版本：人挑的留着
        rows = ps.layer_rows(window)
        assert ps.active_layer(canvas) == "钢化" and rows["切割"][0].isChecked() and rows["钢化"][1].isChecked()

        window.show_sheet(_opened(writable=(), sheet_id=8))        # 另一张单、一层都写不了：全显示、只能看
        rows = ps.layer_rows(window)
        assert all(show.isChecked() for show, _write in rows.values())
        assert not any(write.isEnabled() or write.isChecked() for _show, write in rows.values())
        assert ps.active_layer(canvas) == "" and not ps.tool_button(window, shop_canvas.TOOL_PEN).isEnabled()
    finally:
        window.close()
        _settle_events()


def test_the_tool_buttons_drive_the_canvas_and_writing_goes_out_through_ops_ready() -> None:
    window = _window(_opened())
    try:
        canvas = ps.canvas_of(window)
        ops = _collect(window.ops_ready)
        tick, pen = ps.tool_button(window, shop_canvas.TOOL_TICK), ps.tool_button(window, shop_canvas.TOOL_PEN)
        assert ps.tool_now(canvas) == shop_canvas.TOOL_HAND and ps.pen_tools_hidden(window)

        tick.click()
        assert ps.tool_now(canvas) == shop_canvas.TOOL_TICK and tick.isChecked()
        _click(canvas, _at(canvas, SHEET, 200, 117))
        assert len(ops) == 1 and isinstance(ops[0], list)
        sent = ops[0][0]
        assert (sent["op"], sent["layer"], sent["row"]) == ("tick", "钢化", "row1") and isinstance(sent["cid"], str)

        pen.click()
        assert ps.tool_now(canvas) == shop_canvas.TOOL_PEN and not tick.isChecked() and not ps.pen_tools_hidden(window)
        assert ps.pen(canvas) == ("", ink.PEN_WIDTHS[1]), "缺省：图层色、中档线宽"
        ps.width_chips(window)[2].click()
        ps.ink_chips(window)[1].click()
        from bll.widgets.viewer_text import PEN_COLORS

        assert ps.pen(canvas) == (PEN_COLORS[0][1].upper(), ink.PEN_WIDTHS[2])
        _drag(canvas, [_at(canvas, SHEET, 100, 300), _at(canvas, SHEET, 200, 340)])
        stroke = ops[1][0]
        assert stroke["op"] == "stroke" and stroke["color"] == PEN_COLORS[0][1].upper() and stroke["w"] == ink.PEN_WIDTHS[2]
        assert all(type(v) is int for v in stroke["pts"]), "经信号出去的点还是整数"
        ps.ink_chips(window)[0].click()
        assert ps.pen(canvas)[0] == ""

        pen.click()                                               # 再点一下亮着的那颗：回到拖动平移
        assert ps.tool_now(canvas) == shop_canvas.TOOL_HAND and not pen.isChecked() and ps.pen_tools_hidden(window)

        window.settle([{"cid": sent["cid"], "status": "rejected", "seq": 0, "said": text.MARK_NO_ROW}])
        assert ps.said_text(window) == text.MARK_NO_ROW and ps.tick_keys(canvas) == set()
        window.say("")
        assert ps.said_text(window) == ""

        ps.undo_button(window).click()                            # 撤那一笔
        assert ops[2][0]["op"] == "erase" and ops[2][0]["target"] == stroke["cid"]
        window.apply_marks([_tick("切割", "row3", seq=4)])
        assert ps.tick_keys(canvas) == {("row3", "切割")}
    finally:
        window.close()
        _settle_events()


def test_ctrl_z_in_the_window_undoes_the_last_thing_i_wrote() -> None:
    window = _window(_opened())
    try:
        canvas = ps.canvas_of(window)
        ops = _collect(window.ops_ready)
        ps.tool_button(window, shop_canvas.TOOL_TICK).click()
        _click(canvas, _at(canvas, SHEET, 200, 117))
        QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        QTest.keyRelease(window, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        assert [batch[0]["op"] for batch in ops] == ["tick", "untick"]
    finally:
        window.close()
        _settle_events()


def test_tabs_and_canvas_follow_each_other_and_the_drawing_cell_jumps_to_its_page() -> None:
    window = _window(_opened())
    try:
        canvas = ps.canvas_of(window)
        assert ps.current_tab(window) == 0 and canvas.current_page() == SHEET
        ps.pick_tab(window, 1)
        assert canvas.current_page() == DRAWING
        ps.pick_tab(window, 0)
        assert canvas.current_page() == SHEET

        _click(canvas, _at(canvas, SHEET, 460, 117))              # 第 1 行「图」那一格
        assert canvas.current_page() == DRAWING and ps.current_tab(window) == 1

        window.light_row("row3")                                  # 点亮任务单上的一行：页签跟回去
        assert ps.lit_item(canvas) is not None and ps.current_tab(window) == 0
        window.show_sheet(_opened(rev=2))                         # 换一版：停在原来那一页
        ps.pick_tab(window, 1)
        window.show_sheet(_opened(rev=3))
        assert ps.current_tab(window) == 1 and canvas.current_page() == DRAWING
    finally:
        window.close()
        _settle_events()


def test_turning_a_page_turns_only_the_view_and_marks_keep_their_page_points() -> None:
    """2026-12-07 用户：查看窗加一颗「转页」——扫描图纸横着扫进来的。只转看的样子，存的操作照旧是原页的点。"""
    canvas = _canvas(tool=shop_canvas.TOOL_PEN)
    try:
        got = _collect(canvas.ops_made)
        target = [(120.0, 110.0), (180.0, 150.0), (260.0, 120.0)]
        _drag(canvas, [_at(canvas, SHEET, x, y) for x, y in target])
        before = got[-1][0]["pts"]

        canvas.show_page(DRAWING)
        assert canvas.rotate_page() == DRAWING and ps.page_turns(canvas, DRAWING) == 1
        drawing = ps.page_item(canvas, DRAWING)
        box = drawing.mapToParent(drawing.rect()).boundingRect()
        assert abs(box.width() - 842.0) < 1e-6 and abs(box.height() - 1191.0) < 1e-6, "横着的图转成竖着的"
        assert canvas.current_page() == DRAWING, "转完停在这一页"
        sheet = ps.page_item(canvas, SHEET)
        assert box.top() > sheet.mapToParent(sheet.rect()).boundingRect().bottom(), "页照旧一页接一页往下排"

        canvas.rotate_page(SHEET)                                # 任务单页也能转：勾、笔落回原页的同一个点
        _drag(canvas, [_at(canvas, SHEET, x, y) for x, y in target])
        after = got[-1][0]["pts"]
        assert len(after) == len(before) and all(abs(x - y) <= 12 for x, y in zip(before, after)), (before, after)
        assert after[0] == before[0] or abs(after[0] - before[0]) <= 12

        canvas.set_tool(shop_canvas.TOOL_TICK)
        _click(canvas, _at(canvas, SHEET, 700, 117))              # 第 1 行
        assert (got[-1][0]["op"], got[-1][0]["row"]) == ("tick", "row1")

        canvas.set_pages(_pages())                                # 换一版清单：转过的样子留着
        assert ps.page_turns(canvas, SHEET) == 1 and ps.page_turns(canvas, DRAWING) == 1
        for _ in range(3):
            canvas.rotate_page(DRAWING)
        assert ps.page_turns(canvas, DRAWING) == 0 and ps.page_item(canvas, DRAWING).rotation() == 0.0
    finally:
        canvas.close()
        _settle_events()


def test_the_window_has_a_turn_page_button_that_turns_the_page_in_view() -> None:
    window = _window(_opened())
    try:
        canvas = ps.canvas_of(window)
        ps.pick_tab(window, 1)
        buttons = [w for w in window.findChildren(QWidget) if w.accessibleName() == "转页"]
        assert len(buttons) == 1
        buttons[0].click()
        _app.processEvents()
        assert ps.page_turns(canvas, DRAWING) == 1 and ps.page_turns(canvas, SHEET) == 0
        assert ps.current_tab(window) == 1
    finally:
        window.close()
        _settle_events()


def test_closing_the_window_says_so_once() -> None:
    window = _window(_opened())
    closed = _collect(window.closed)
    window.close()
    _settle_events()
    assert len(closed) == 1
    window.show()
    _app.processEvents()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    _settle_events()
    assert len(closed) == 2 and not window.isVisible()
    never_shown = ShopSheetWindow()
    quiet = _collect(never_shown.closed)
    never_shown.close()
    _settle_events()
    assert quiet == []


def test_every_word_in_the_window_is_a_name_or_data_and_nothing_is_a_pictograph() -> None:
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _offenders, _visible_texts

    window = _window(_opened(changed=["row1"]))
    try:
        ps.tool_button(window, shop_canvas.TOOL_PEN).click()       # 线宽与墨色那一排露出来一起查
        window.say(text.MARK_LAYER.format(layers="钢化"))
        _app.processEvents()
        widgets = [window] + list(window.findChildren(QWidget))
        named = [w for w in widgets if w.toolTip()]
        assert len(named) >= 7 + 3 + 7, "工具条七颗、三档线宽、七枚墨色都得有名字"
        for w in widgets:
            tip = w.toolTip()
            assert not tip or tip == w.accessibleName() or w.property("tipKind") == "data", (type(w).__name__, tip)
        names = {w.accessibleName() for w in widgets if w.accessibleName()}
        for name in ("勾", "笔", "橡皮", "撤销", "放大", "缩小", "适应宽度", "转页", "细", "中", "粗", "图层色", "显示", "写这一层"):
            assert name in names, name

        found = _visible_texts(window)
        found.append(("窗口标题", window.windowTitle()))
        found += [("页签", title) for title in ps.tab_titles(window)]
        assert any("JX260801004.1" in said for _where, said in found)
        assert not _offenders(found), _offenders(found)
        assert not runtime_offenders(window, "车间任务单窗"), runtime_offenders(window, "车间任务单窗")
    finally:
        window.close()
        _settle_events()
