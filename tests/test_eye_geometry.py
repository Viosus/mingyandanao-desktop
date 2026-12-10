"""小眼睛摆位算术（`ui/widgets/eye_geometry.py`，P7：眼睛浮到桌面，位置按屏幕可用区算）。

纯函数，只拿手写的 QRect 当「屏幕」——多屏、负坐标、屏幕拔掉这几种情形在离屏平台上
造不出来（那里只有一块屏），全靠这一份用例钉住。只有 `live_screens` 那两条要一个真的
QApplication，而且期望值一律从当下的 `availableGeometry` 现取，**不写死尺寸**
（离屏的屏幕在 PySide6 上是 800x800、PySide2 上是 800x600）。

锁的几件事：
- 四个角各按自己的边距摆，边距比屏还大时钳回屏里（落在对面那条边上），不会跑出去；
- 「最近的角 + 到那个角的真实距离」与「按角和距离摆回去」互逆；
- 吸附阈值的边界：差 1 像素吸、正好等于不吸；贴边时贴的是哪条边要看角；
- 挑屏：名字 > 落点所在 > 离落点最近 > 第一块；空列表给 None；负坐标的副屏照样认；
- 泡、气泡、半屏浮层怎么摆都不出可用区；
- 模块本身：只 import QtCore / QtGui 的值类型，且没有 Python 3.8（Win7 版）上会炸的运行时写法。
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRect, QSize  # noqa: E402

from ui.widgets import eye_geometry as geo  # noqa: E402
from ui.widgets.eye_geometry import (  # noqa: E402
    above_or_below,
    anchor_pos,
    beside,
    clamp_pos,
    edge_of,
    half_rect,
    live_screens,
    margin_for,
    nearest_corner,
    pick_area,
    snap_margin,
)

EYE = QSize(64, 64)
PRIMARY = QRect(0, 0, 1600, 900)
#: 摆在主屏左边的副屏：x 是负的
LEFT_OF = QRect(-1920, 0, 1920, 1080)
#: 摆在主屏右边的副屏
RIGHT_OF = QRect(1600, 0, 1920, 1080)
#: 同样 1600x900、原点各不相同（含负坐标）的三块，用来证明算术不假设屏幕从 0 开始
SAME_SIZE_AREAS = (PRIMARY, QRect(-1600, 0, 1600, 900), QRect(200, -900, 1600, 900))


def _inside(area: QRect, pos: QPoint, size: QSize, pad: int = 0) -> bool:
    return area.adjusted(pad, pad, -pad, -pad).contains(QRect(pos, size))


def _grid(area: QRect, size: QSize, steps: int = 7):
    """把一个 `size` 大的锚点摆满整块可用区（含四角与四边），一格一个。"""
    for i in range(steps):
        for j in range(steps):
            x = area.x() + (area.width() - size.width()) * i // (steps - 1)
            y = area.y() + (area.height() - size.height()) * j // (steps - 1)
            yield QRect(QPoint(x, y), size)


# ---------------------------------------------------------------- 角与边距


@pytest.mark.parametrize("area", SAME_SIZE_AREAS)
@pytest.mark.parametrize("corner, rel", [
    ("tl", (30, 40)),
    ("tr", (1600 - 64 - 30, 40)),
    ("bl", (30, 900 - 64 - 40)),
    ("br", (1600 - 64 - 30, 900 - 64 - 40)),
    ("??", (1600 - 64 - 30, 900 - 64 - 40)),   # 认不得的角按右下
])
def test_each_corner_anchors_at_its_distance(area, corner, rel) -> None:
    p = anchor_pos(area, EYE, corner, (30, 40))
    assert (p.x(), p.y()) == (area.x() + rel[0], area.y() + rel[1])


@pytest.mark.parametrize("corner", ["bl", "br", "tl", "tr"])
def test_margin_bigger_than_the_area_is_clamped_back_inside(corner) -> None:
    area = QRect(-1920, 100, 1920, 1080)
    p = anchor_pos(area, EYE, corner, (5000, 5000))
    assert _inside(area, p, EYE)
    # 左边的角被推到右边那条边上，上边的角被推到下边——钳回屏里，不是跑出去
    far_x = area.x() + area.width() - EYE.width() if corner in ("bl", "tl") else area.x()
    far_y = area.y() + area.height() - EYE.height() if corner in ("tl", "tr") else area.y()
    assert (p.x(), p.y()) == (far_x, far_y)
    # 负边距同样钳回来
    assert _inside(area, anchor_pos(area, EYE, corner, (-300, -300)), EYE)


def test_something_bigger_than_the_area_is_pinned_top_left() -> None:
    """放不下时钉在左上角加 pad：浮层的标题栏与「收起」在上面，至少能把它关掉。"""
    area = QRect(-500, -400, 300, 200)
    big = QSize(900, 700)
    assert clamp_pos(area, big, 10000, 10000, pad=6) == QPoint(-494, -394)
    assert clamp_pos(area, big, -10000, -10000) == area.topLeft()


@pytest.mark.parametrize("area", [PRIMARY, LEFT_OF, QRect(300, -1080, 1920, 1080)])
@pytest.mark.parametrize("fx, fy, corner", [
    (0.1, 0.1, "tl"), (0.9, 0.1, "tr"), (0.1, 0.9, "bl"), (0.9, 0.9, "br"),
])
def test_nearest_corner_for_each_quadrant(area, fx, fy, corner) -> None:
    cx = area.x() + int(area.width() * fx)
    cy = area.y() + int(area.height() * fy)
    rect = QRect(cx - 32, cy - 32, 64, 64)
    assert nearest_corner(area, rect) == corner


def test_nearest_corner_on_the_centre_line_is_bottom_right() -> None:
    area = QRect(-1920, 0, 1920, 1080)
    centred = QRect(area.x() + (area.width() - 64) // 2, area.y() + (area.height() - 64) // 2,
                    64, 64)
    assert nearest_corner(area, centred) == "br"


@pytest.mark.parametrize("area", [PRIMARY, LEFT_OF, QRect(300, -1080, 1920, 1080)])
@pytest.mark.parametrize("corner", ["bl", "br", "tl", "tr"])
def test_margin_for_and_anchor_pos_are_inverse(area, corner) -> None:
    for rect in _grid(area, EYE):
        margin = margin_for(area, rect, corner)
        assert margin[0] >= 0 and margin[1] >= 0
        assert anchor_pos(area, rect.size(), corner, margin) == rect.topLeft()


def test_margin_for_is_never_negative_even_off_the_area() -> None:
    off = QRect(PRIMARY.x() + PRIMARY.width() + 50, -80, 64, 64)
    for corner in ("bl", "br", "tl", "tr"):
        mx, my = margin_for(PRIMARY, off, corner)
        assert mx >= 0 and my >= 0


@pytest.mark.parametrize("x, snapped", [(11, 0), (12, 12), (13, 13), (0, 0), (-3, 0)])
def test_snap_margin_threshold(x, snapped) -> None:
    """差 1 像素吸到边上，正好等于阈值不吸；竖向一格不动。"""
    assert snap_margin((x, 57), 12) == (snapped, 57)


def test_snap_zero_means_no_snapping() -> None:
    assert snap_margin((1, 5), 0) == (1, 5)
    assert snap_margin((0, 5), 0) == (0, 5)


@pytest.mark.parametrize("corner, edge", [
    ("bl", "left"), ("tl", "left"), ("br", "right"), ("tr", "right"), ("??", "right"),
])
def test_edge_of_depends_on_the_corner(corner, edge) -> None:
    assert edge_of(corner, (0, 200)) == edge
    assert edge_of(corner, (1, 200)) == ""


@pytest.mark.parametrize("area", [PRIMARY, LEFT_OF])
def test_a_drop_near_the_right_edge_becomes_a_flush_tab(area) -> None:
    """松手流程：落点离右边 5 像素，吸成 0，画成贴右边的边签，摆回去正好贴边。"""
    dropped = QRect(area.x() + area.width() - EYE.width() - 5, area.y() + 300, 64, 64)
    corner = nearest_corner(area, dropped)
    margin = snap_margin(margin_for(area, dropped, corner), 12)
    assert corner == "tr"
    assert margin == (0, 300)
    assert edge_of(corner, margin) == "right"
    p = anchor_pos(area, EYE, corner, margin)
    assert p.x() + EYE.width() == area.x() + area.width()


# ---------------------------------------------------------------- 挑屏


def test_pick_area_prefers_the_saved_name() -> None:
    screens = [("P", PRIMARY), ("B", RIGHT_OF)]
    # 名字对得上时，哪怕落点在主屏上也认名字
    assert pick_area(screens, "B", QPoint(10, 10)) == ("B", RIGHT_OF)


def test_pick_area_by_the_screen_under_the_point() -> None:
    screens = [("P", PRIMARY), ("B", RIGHT_OF)]
    assert pick_area(screens, "拔掉了", QPoint(2000, 500)) == ("B", RIGHT_OF)
    assert pick_area(screens, at=QPointF(1700.5, 20.25)) == ("B", RIGHT_OF)


def test_pick_area_by_the_nearest_screen_when_the_point_is_off_every_screen() -> None:
    screens = [("P", PRIMARY), ("B", RIGHT_OF)]
    assert pick_area(screens, at=QPoint(9000, 300)) == ("B", RIGHT_OF)
    assert pick_area(screens, at=QPoint(-5000, 300)) == ("P", PRIMARY)
    assert pick_area(screens, at=QPoint(800, -4000)) == ("P", PRIMARY)


def test_pick_area_falls_back_to_the_first_screen() -> None:
    screens = [("P", PRIMARY), ("B", RIGHT_OF)]
    assert pick_area(screens) == ("P", PRIMARY)
    assert pick_area(screens, "拔掉了") == ("P", PRIMARY)


def test_pick_area_with_no_screens_is_none() -> None:
    assert pick_area([]) is None
    assert pick_area([], "P", QPoint(1, 1)) is None


def test_an_empty_name_is_never_matched_by_name() -> None:
    screens = [("", PRIMARY), ("B", RIGHT_OF)]
    assert pick_area(screens, "", QPoint(2000, 10)) == ("B", RIGHT_OF)


def test_a_screen_left_of_the_primary_at_negative_x() -> None:
    screens = [("P", PRIMARY), ("L", LEFT_OF)]
    # 分界线：x=-1 在左边那块上，x=0 在主屏上
    assert pick_area(screens, at=QPoint(-1, 500)) == ("L", LEFT_OF)
    assert pick_area(screens, at=QPoint(0, 500)) == ("P", PRIMARY)
    # 在左边那块上松手：锚角、量距离、摆回去，全程不离开那块屏
    dropped = QRect(-1500, 700, 64, 64)
    name, area = pick_area(screens, at=dropped.center())
    assert name == "L"
    corner = nearest_corner(area, dropped)
    assert corner == "bl"
    p = anchor_pos(area, EYE, corner, margin_for(area, dropped, corner))
    assert p == dropped.topLeft() and p.x() < 0
    # 右下角贴边：在左边那块上就是贴着 x=-1 那条边，不会被钳回主屏
    p = anchor_pos(area, EYE, "br", (0, 200))
    assert p.x() + EYE.width() == 0 and _inside(area, p, EYE)


def test_an_unplugged_screen_falls_back_and_the_eye_stays_reachable() -> None:
    """B 拔掉了：名字留着认不到，落点也不在任何一块上，就落到最近的那块并钳进去。"""
    was_on_b = QPoint(3000, 800)
    name, area = pick_area([("P", PRIMARY)], "B", was_on_b)
    assert name == "P"
    p = anchor_pos(area, EYE, "br", (0, 200))
    assert _inside(area, p, EYE)


# ---------------------------------------------------------------- 泡、气泡、浮层


def test_above_or_below_goes_above_when_there_is_room() -> None:
    anchor = QRect(500, 500, 64, 64)
    size = QSize(120, 200)
    p = above_or_below(PRIMARY, anchor, size, 8, 4)
    assert p.y() + size.height() + 8 == anchor.y()
    assert p.x() * 2 + size.width() == anchor.x() * 2 + anchor.width()      # 横向居中


def test_above_or_below_goes_below_when_there_is_no_room_above() -> None:
    anchor = QRect(500, 30, 64, 64)
    size = QSize(120, 200)
    p = above_or_below(PRIMARY, anchor, size, 8, 4)
    assert p.y() == anchor.y() + anchor.height() + 8


@pytest.mark.parametrize("area", [PRIMARY, LEFT_OF, QRect(40, -700, 600, 400)])
@pytest.mark.parametrize("size", [QSize(120, 200), QSize(400, 380)])
def test_above_or_below_never_leaves_the_area(area, size) -> None:
    for anchor in _grid(area, EYE):
        assert _inside(area, above_or_below(area, anchor, size, 8, 4), size, 4)


def test_beside_goes_right_when_there_is_room() -> None:
    anchor = QRect(PRIMARY.x(), 400, 64, 64)
    size = QSize(300, 90)
    p, tail = beside(PRIMARY, anchor, size, 12, 4)
    assert tail == "left"                          # 气泡在右边，小三角在它左侧指着眼睛
    assert p.x() == anchor.x() + anchor.width() + 12
    assert p.y() * 2 + size.height() == anchor.y() * 2 + anchor.height()   # 竖向居中


def test_beside_flips_to_the_left_when_there_is_no_room_on_the_right() -> None:
    area = LEFT_OF
    anchor = QRect(area.x() + area.width() - 64, 400, 64, 64)      # 贴右边的边签
    size = QSize(300, 90)
    p, tail = beside(area, anchor, size, 12, 4)
    assert tail == "right"
    assert p.x() + size.width() + 12 == anchor.x()


def test_beside_takes_the_roomier_side_when_neither_fits() -> None:
    area = QRect(0, 0, 400, 300)
    size = QSize(260, 90)
    p, tail = beside(area, QRect(80, 100, 64, 64), size, 12, 4)
    assert tail == "left" and _inside(area, p, size, 4)
    p, tail = beside(area, QRect(260, 100, 64, 64), size, 12, 4)
    assert tail == "right" and _inside(area, p, size, 4)


@pytest.mark.parametrize("area", [PRIMARY, LEFT_OF, QRect(40, -700, 600, 400)])
@pytest.mark.parametrize("size", [QSize(300, 90), QSize(500, 300)])
def test_beside_never_leaves_the_area(area, size) -> None:
    for anchor in _grid(area, EYE):
        p, tail = beside(area, anchor, size, 12, 4)
        assert tail in ("left", "right")
        assert _inside(area, p, size, 4)


def test_half_rect_takes_the_right_half_at_full_height() -> None:
    area = QRect(0, 0, 1920, 1040)
    assert half_rect(area, 0.5, 420) == QRect(960, 0, 960, 1040)
    # 与桌面用例里写开的那条式子一致
    w = min(area.width(), max(420, int(area.width() * 0.5)))
    assert half_rect(area, 0.5, 420) == QRect(area.right() + 1 - w, area.y(), w, area.height())


def test_half_rect_min_width_bigger_than_half() -> None:
    area = QRect(0, 0, 1920, 1040)
    assert half_rect(area, 0.5, 1200) == QRect(720, 0, 1200, 1040)


def test_half_rect_min_width_bigger_than_the_area() -> None:
    area = QRect(0, 0, 1920, 1040)
    assert half_rect(area, 0.5, 5000) == area


def test_half_rect_on_a_screen_at_negative_coordinates() -> None:
    area = QRect(-1920, -200, 1920, 1040)
    r = half_rect(area, 0.5, 420)
    assert r == QRect(-960, -200, 960, 1040)
    assert r.x() + r.width() == area.x() + area.width()


# ---------------------------------------------------------------- 真屏幕


def _app():
    # 要 QApplication 不要 QGuiApplication：整套一起跑时后面的用例会拿 instance() 去建控件
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_live_screens_lists_the_real_screens_primary_first() -> None:
    from PySide6.QtGui import QGuiApplication

    _app()
    got = live_screens()
    primary = QGuiApplication.primaryScreen()
    assert got, "离屏平台至少有一块屏"
    assert got[0] == (primary.name(), primary.availableGeometry())
    assert len(got) == len(QGuiApplication.screens())
    assert all(isinstance(name, str) and not area.isEmpty() for name, area in got)
    assert pick_area(got) == got[0]


class _FakeScreen:
    def __init__(self, name: str, rect: QRect, *, dead: bool = False, serial: str | None = None) -> None:
        self._name, self._rect, self._dead, self._serial = name, rect, dead, serial

    def name(self) -> str:
        if self._dead:
            raise RuntimeError("Internal C++ object (QScreen) already deleted.")
        return self._name

    def serialNumber(self) -> str:  # noqa: N802 - Qt 的名字
        return self._serial or ""

    def availableGeometry(self) -> QRect:  # noqa: N802 - Qt 的名字
        return QRect(self._rect)


def _fake_app(monkeypatch, screens, primary, *, running: bool = True) -> None:
    class _App:
        @staticmethod
        def instance():
            return object() if running else None

        @staticmethod
        def screens():
            return list(screens)

        @staticmethod
        def primaryScreen():  # noqa: N802 - Qt 的名字
            return primary

    monkeypatch.setattr(geo, "QGuiApplication", _App)


def test_live_screens_without_an_app_or_screens_is_empty(monkeypatch) -> None:
    _fake_app(monkeypatch, [], None, running=False)
    assert live_screens() == []
    _fake_app(monkeypatch, [], None)
    assert live_screens() == []


def test_live_screens_puts_primary_first_and_skips_dying_screens(monkeypatch) -> None:
    left = _FakeScreen("L", LEFT_OF)
    main = _FakeScreen("P", PRIMARY)
    dying = _FakeScreen("X", RIGHT_OF, dead=True)
    empty = _FakeScreen("E", QRect())
    _fake_app(monkeypatch, [left, dying, main, empty], main)
    assert live_screens() == [("P", PRIMARY), ("L", LEFT_OF)]


def test_two_monitors_of_the_same_model_get_different_names(monkeypatch) -> None:
    """Qt6 在 Windows 上 name() 是显示器型号：两块同型号的屏要认得出谁是谁（P7 复核）。
    没有序列号时按位置编号（主屏换了也不变）；有序列号时接在型号后面。"""
    right = _FakeScreen("DELL U2419H", RIGHT_OF)
    main = _FakeScreen("DELL U2419H", PRIMARY)
    _fake_app(monkeypatch, [right, main], main)
    names = dict((area.x(), name) for name, area in live_screens())
    assert len(set(names.values())) == 2
    assert names[PRIMARY.x()] == "DELL U2419H" and names[RIGHT_OF.x()] == "DELL U2419H#2"
    _fake_app(monkeypatch, [right, main], right)            # 主屏换成右边那块：号不跟着变
    names = dict((area.x(), name) for name, area in live_screens())
    assert names[RIGHT_OF.x()] == "DELL U2419H#2"
    a = _FakeScreen("DELL U2419H", PRIMARY, serial="A1")
    b = _FakeScreen("DELL U2419H", RIGHT_OF, serial="B2")
    _fake_app(monkeypatch, [a, b], a)
    assert [n for n, _ in live_screens()] == ["DELL U2419H|A1", "DELL U2419H|B2"]


def test_an_old_saved_name_shared_by_two_screens_picks_by_position() -> None:
    screens = [("DELL", PRIMARY), ("DELL", RIGHT_OF)]
    inside_b = QPoint(RIGHT_OF.x() + 10, RIGHT_OF.y() + 10)
    assert pick_area(screens, "DELL", at=inside_b) == ("DELL", RIGHT_OF)
    assert pick_area(screens, "DELL") == ("DELL", PRIMARY)


# ---------------------------------------------------------------- 模块本身


_SRC = (ROOT / "ui" / "widgets" / "eye_geometry.py").read_text(encoding="utf-8")


def test_module_only_imports_value_types() -> None:
    """纯算术：不建控件、不读配置、不碰主题。"""
    allowed = {"__future__", "typing", "PySide6.QtCore", "PySide6.QtGui"}
    tree = ast.parse(_SRC)
    got = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            got.add(node.module)
        elif isinstance(node, ast.Import):
            got.update(alias.name for alias in node.names)
    assert got <= allowed, f"多 import 了：{sorted(got - allowed)}"


def _runtime_nodes(tree: ast.AST):
    """遍历会在运行时求值的节点：跳过注解（有 `from __future__ import annotations`，注解不求值）。"""
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.returns is not None:
                skip.add(id(node.returns))
            args = node.args
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if a is not None and a.annotation is not None:
                    skip.add(id(a.annotation))
        elif isinstance(node, ast.AnnAssign):
            skip.add(id(node.annotation))
    todo = [tree]
    while todo:
        node = todo.pop()
        if id(node) in skip:
            continue
        yield node
        todo.extend(ast.iter_child_nodes(node))


def test_module_has_no_runtime_syntax_that_breaks_python_38() -> None:
    """Win7 版是 Python 3.8：`tuple[str, QRect]`、`X | None` 写在注解外面就当场抛。"""
    tree = ast.parse(_SRC, feature_version=(3, 8))
    assert any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
               and any(a.name == "annotations" for a in n.names) for n in tree.body)
    bad = []
    for node in _runtime_nodes(tree):
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id in {"tuple", "list", "dict", "set", "frozenset", "type"}):
            bad.append(f"第 {node.lineno} 行：{node.value.id}[...]")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            bad.append(f"第 {node.lineno} 行：X | Y")
    assert not bad, "这些写法在 Python 3.8 上运行时会抛：\n" + "\n".join(bad)
