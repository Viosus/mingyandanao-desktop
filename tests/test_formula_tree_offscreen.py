"""计算明细树 `ui/widgets/formula_tree.py`（离屏，2026-10-21 独立报价功能）。

喂的是 `bll.quote_core.view_of(...)` 交出来的真东西（照 tests/test_quote_core.py 那一单造），锁这几件事：
1. 第一次画：根与它的直接子节点展开，再往下收着；重画（每改一格页面都会重画）之后收放、当前行照旧，
   而且收放按**路径**记——同一个 key 在两处出现时各收各的；
2. 能改的那一格双击 / F2 / 回车开编辑框，填的是原值；提交发 `value_edited(key, 去掉首尾空白的字)`，
   跟原值一样不发；不能改的开不出编辑框；
3. 右键：「改这一格」只对能改的、「恢复原值」只对本单改过的（发 `value_reset(key)`）、「复制」都有；
4. 客户版没有公式与来源，公式那一格一个字都不摆；
5. 算不出的节点右边不写值，公式那一格换成算不出的原因、用出错色；
6. 名字下面那行小字是数据：原值、底价、尾差、小计那一行的玻璃配置；
7. 当前行换了发 `node_selected(key)`；点箭头那一块收放；深浅两套主题都画得出来，窄了就折行不截断。

测试要看的私有状态在这个文件里直接取（`_nodes` / `_items` / `_delegate._geometry` / `_menu_for`），
不在类上开只给测试用的公开方法（`tests/test_no_dead_code.py`）。
"""

from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402

from tests import quote_mat  # noqa: E402
from bll.quote_core import QuoteItem, QuoteParams, Tables, build_ledger, view_of  # noqa: E402
from bll.widgets import theme  # noqa: E402
from ui.styles import loader  # noqa: E402
from ui.widgets import formula_tree as ft  # noqa: E402
from ui.widgets.formula_tree import FormulaTree  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _release_stale_input():
    """每条用例之后把 QTest 留下的「还按着」放掉（同 test_card_grid_offscreen：双击之后
    `mouseButtons()` 会记成左键一直按着，排在后面的别的文件选行就选错）。"""
    yield
    probe = QWidget()
    probe.resize(10, 10)
    probe.show()
    QTest.keyRelease(probe, Qt.Key.Key_Shift)
    QTest.mouseRelease(probe, Qt.MouseButton.LeftButton)
    probe.close()
    probe.deleteLater()


# ---------------------------------------------------------------- 造一单（照 tests/test_quote_core.py 那一单）

def _items(**gl2):
    second = dict(key="2", glass_no="GL-02", config="8白玻钢化", width_mm=Decimal(900), height_mm=Decimal(2100), qty=10)
    second.update(gl2)
    return [
        QuoteItem(key="1", glass_no="GL-01", config="6超白钢+12A+6LowE钢", width_mm=Decimal(1200),
                  height_mm=Decimal(1800), qty=20, holes=2),
        QuoteItem(**second),
    ]


def _tables():
    return Tables(
        book={"id": 1, "name": "通用"},
        items=[{"id": 12, "product_config": "6超白钢+12A+6LowE钢", "unit_price": 285.0}],
        rules=[{"id": 31, "name": "精磨四边", "kind": "per_meter", "amount": 3, "condition_json": "{}"},
               {"id": 32, "name": "打孔", "kind": "per_hole", "amount": 5,
                "condition_json": json.dumps({"config_pattern": "LowE"})}],
        # 2026-12-04：原片价摆成流动价格表的一类一个品牌、利润系数表换成缺省系数（tests/quote_mat.py，同 test_quote_core）
        cost_cells=quote_mat.convert([{"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1900,
                                       "rule_id": 901}]),
        cost_params=quote_mat.params({"enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97,
                                      "yield_rate_default": 0.85,
                                      "profit": [{"thickness_min": 5, "thickness_max": 19, "length_max_mm": 6000,
                                                  "factor": 0.5}]}),
    )


def _params(**over):
    p = dict(whole_items=[{"key": "rack", "name": "铁架", "amount": 400}], start_price=Decimal(20000))
    p.update(over)
    return QuoteParams(**p)


def _view(kind: str = "sales", *, overrides=None, items=None, params=None, role: str = "pro") -> dict:
    led, _ = build_ledger(items or _items(), _tables(), params or _params(), overrides=overrides)
    return view_of(led, kind, role=role)


def _tree(view: dict | None = None, width: int = 460) -> FormulaTree:
    tree = FormulaTree()
    tree.setStyleSheet(loader.load_base_stylesheet() + "\n" + loader.load_widget_stylesheet("formula_tree"))
    tree.resize(width, 900)
    tree.show()
    if view is not None:
        tree.set_view(view)
    _settle()
    return tree


def _settle() -> None:
    for _ in range(4):
        _app.processEvents()


def _done(tree: FormulaTree) -> None:
    tree.close()
    tree.deleteLater()
    _settle()


# ---------------------------------------------------------------- 只给测试看的探针（私有状态）

def _path(tree: FormulaTree, key: str) -> str:
    """这个 key 第一次出现的那一格的路径（按深度优先的先后）。"""
    for path in tree._items:
        if tree._nodes[path].get("key") == key:
            return path
    raise KeyError(key)


def _index(tree: FormulaTree, key: str):
    return tree._items[_path(tree, key)].index()


def _visible_keys(tree: FormulaTree) -> list[str]:
    out = []
    index = tree.model().index(0, 0)
    while index.isValid():
        out.append(tree._nodes[index.data(ft.ROLE_PATH)]["key"])
        index = tree.indexBelow(index)
    return out


def _geo(tree: FormulaTree, key: str):
    index = _index(tree, key)
    path = index.data(ft.ROLE_PATH)
    return tree._delegate._geometry(path, tree._nodes[path], int(index.data(ft.ROLE_DEPTH)),
                                    bool(index.data(ft.ROLE_KIDS)))


def _walk(node: dict):
    yield node
    for c in node.get("children") or []:
        yield from _walk(c)


def _menu_names(tree: FormulaTree, key: str) -> list[str]:
    menu = tree._menu_for(_index(tree, key))
    try:
        return [a.text() for a in menu.actions()]
    finally:
        menu.deleteLater()


def _editor(tree: FormulaTree):
    return tree.findChild(QLineEdit, "formulaTreeEditor")


# ---------------------------------------------------------------- 1. 第一次画与重画

def test_first_render_expands_the_root_and_its_direct_children_only() -> None:
    view = _view()
    tree = _tree(view)
    try:
        root = view["tree"]
        expected = [root["key"]]
        for child in root["children"]:
            expected.append(child["key"])
            expected.extend(g["key"] for g in child["children"])
        assert _visible_keys(tree) == expected
        assert tree.model().rowCount() == 1
        assert tree.isExpanded(_index(tree, "total")) and tree.isExpanded(_index(tree, "pre_total"))
        assert not tree.isExpanded(_index(tree, "item:1")) and not tree.isExpanded(_index(tree, "item:2"))
        # 每一个节点都在模型里（收着的也在）
        assert len(tree._items) == sum(1 for _ in _walk(root))
    finally:
        _done(tree)


def test_rerender_keeps_expansion_and_the_current_row() -> None:
    tree = _tree(_view())
    got = []
    tree.node_selected.connect(got.append)
    try:
        tree.setExpanded(_index(tree, "item:1"), True)
        tree.setExpanded(_index(tree, "item:1:base"), True)
        tree.setExpanded(_index(tree, "pre_total"), True)
        tree.setCurrentIndex(_index(tree, "item:1:unit_price"))
        assert got == ["item:1:unit_price"]
        tree.set_view(_view(overrides={"item:1:unit_price": "255"}))
        _settle()
        assert tree.isExpanded(_index(tree, "item:1")) and tree.isExpanded(_index(tree, "item:1:base"))
        assert not tree.isExpanded(_index(tree, "item:2"))
        assert tree._nodes[tree.currentIndex().data(ft.ROLE_PATH)]["key"] == "item:1:unit_price"
        assert got == ["item:1:unit_price"]                     # 还原到同一行不再发
        assert tree._nodes[_path(tree, "item:1:unit_price")]["value"] == "255.00"

        tree.setExpanded(_index(tree, "total"), False)
        tree.set_view(_view())
        _settle()
        assert not tree.isExpanded(_index(tree, "total"))
        assert _visible_keys(tree) == ["total"]
    finally:
        _done(tree)


def test_the_same_key_in_two_places_keeps_its_own_expansion() -> None:
    leaf = {"key": "w", "name": "宽", "kind": "input", "unit": "mm", "value": "1200", "text": "1,200",
            "missing": "", "status": "", "children": []}
    shared = {"key": "x", "name": "共用", "kind": "calc", "unit": "", "value": "1", "text": "1",
              "missing": "", "status": "", "children": [leaf]}
    tree_dict = {"key": "r", "name": "根", "kind": "calc", "unit": "元", "value": "1", "text": "1",
                 "missing": "", "status": "",
                 "children": [{"key": "a", "name": "甲", "kind": "calc", "unit": "", "value": "1", "text": "1",
                               "missing": "", "status": "", "children": [shared]},
                              {"key": "b", "name": "乙", "kind": "calc", "unit": "", "value": "1", "text": "1",
                               "missing": "", "status": "", "children": [shared, shared]}]}
    tree = _tree({"tree": tree_dict})
    try:
        x_paths = [p for p in tree._items if tree._nodes[p]["key"] == "x"]
        assert len(x_paths) == 3 and len(set(x_paths)) == 3            # 同一父节点下出现两次也各有各的路径
        first = tree._items[x_paths[0]].index()
        tree.setExpanded(first, True)
        tree.set_view({"tree": tree_dict})
        _settle()
        states = [tree.isExpanded(tree._items[p].index()) for p in x_paths]
        assert states == [True, False, False]
    finally:
        _done(tree)


# ---------------------------------------------------------------- 2. 改值

def test_f2_opens_an_editor_with_the_raw_value_and_commit_emits_the_key() -> None:
    tree = _tree(_view())
    got = []
    tree.value_edited.connect(lambda key, text: got.append((key, text)))
    try:
        tree.expandAll()
        index = _index(tree, "item:1:unit_price")
        tree.setCurrentIndex(index)
        tree.scrollTo(index)
        QTest.keyClick(tree, Qt.Key.Key_F2)
        _settle()
        editor = _editor(tree)
        assert editor is not None and editor.isVisible()
        assert editor.text() == "285.00"
        editor.setText("  255 ")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert got == []                                   # 排到下一拍才发（页面一收到就重建模型）
        _settle()
        assert got == [("item:1:unit_price", "255")]
    finally:
        _done(tree)


def test_enter_and_double_click_also_edit_and_an_unchanged_value_is_not_sent() -> None:
    tree = _tree(_view())
    got = []
    tree.value_edited.connect(lambda key, text: got.append((key, text)))
    try:
        tree.expandAll()
        index = _index(tree, "whole:rack")
        tree.setCurrentIndex(index)
        tree.scrollTo(index)
        _settle()
        QTest.keyClick(tree, Qt.Key.Key_Return)
        _settle()
        editor = _editor(tree)
        assert editor is not None and editor.text() == "400.00"
        QTest.keyClick(editor, Qt.Key.Key_Return)          # 原样提交
        _settle()
        assert got == []

        # Qt6 的 QTest.mouseDClick 只发一个双击事件；真鼠标是「按下、松开、双击」——照实先点一下
        at = tree.visualRect(index).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        _settle()
        editor = _editor(tree)
        assert editor is not None and editor.isVisible() and editor.text() == "400.00"
        editor.setText("450")
        QTest.keyClick(editor, Qt.Key.Key_Tab)             # Tab 当回车：提交、关掉
        _settle()
        assert got == [("whole:rack", "450")]
    finally:
        _done(tree)


def test_a_node_that_cannot_be_edited_opens_no_editor() -> None:
    tree = _tree(_view())
    try:
        tree.expandAll()
        index = _index(tree, "item:1:base")
        tree.setCurrentIndex(index)
        QTest.keyClick(tree, Qt.Key.Key_F2)
        _settle()
        assert _editor(tree) is None or not _editor(tree).isVisible()
        assert "改这一格" not in _menu_names(tree, "item:1:base")
    finally:
        _done(tree)


# ---------------------------------------------------------------- 3. 右键

def test_reset_is_offered_only_for_overridden_nodes() -> None:
    tree = _tree(_view(overrides={"item:1:unit_price": "255"}))
    resets = []
    tree.value_reset.connect(resets.append)
    try:
        tree.expandAll()
        assert _menu_names(tree, "item:1:unit_price") == ["改这一格", "恢复原值", "复制"]
        assert _menu_names(tree, "item:2:unit_price") == ["改这一格", "复制"]
        assert _menu_names(tree, "item:1") == ["复制"]

        menu = tree._menu_for(_index(tree, "item:1:unit_price"))
        try:
            next(a for a in menu.actions() if a.text() == "恢复原值").trigger()
        finally:
            menu.deleteLater()
        assert resets == ["item:1:unit_price"]

        node = tree._nodes[_path(tree, "item:1")]
        menu = tree._menu_for(_index(tree, "item:1"))
        try:
            next(a for a in menu.actions() if a.text() == "复制").trigger()
        finally:
            menu.deleteLater()
        assert QApplication.clipboard().text() == f"{node['name']}  {node['text']} {node['unit']}"
    finally:
        _done(tree)


def test_edit_from_the_menu_opens_the_editor() -> None:
    tree = _tree(_view())
    try:
        tree.expandAll()
        menu = tree._menu_for(_index(tree, "item:1:holes"))
        try:
            next(a for a in menu.actions() if a.text() == "改这一格").trigger()
        finally:
            menu.deleteLater()
        _settle()
        editor = _editor(tree)
        assert editor is not None and editor.text() == "2"
    finally:
        _done(tree)


# ---------------------------------------------------------------- 4. 客户版

def test_customer_view_renders_without_formula_or_source() -> None:
    view = _view("customer")
    tree = _tree(view)
    try:
        tree.expandAll()
        _settle()
        assert len(tree._items) == sum(1 for _ in _walk(view["tree"]))
        drawn = []
        for path, node in tree._nodes.items():
            index = tree._items[path].index()
            geo = tree._delegate._geometry(path, node, int(index.data(ft.ROLE_DEPTH)),
                                           bool(index.data(ft.ROLE_KIDS)))
            assert geo.formula_text == "" and geo.formula is None, node["key"]
            assert geo.meta_text == "", node["key"]
            drawn.append(geo.value_text)
        assert "价目表" not in "".join(drawn)
        assert all("改这一格" not in _menu_names(tree, k) for k in ("item:1:unit_price", "whole:rack"))
        assert not tree.grab().isNull()
    finally:
        _done(tree)


# ---------------------------------------------------------------- 5. 算不出

def test_missing_rows_show_the_reason_instead_of_a_value() -> None:
    for kind in ("sales", "customer"):
        tree = _tree(_view(kind, items=_items(qty=None)))
        try:
            geo = _geo(tree, "item:2")
            assert geo.value_text == "" and geo.unit_text == ""
            assert geo.formula_text == "料单这一行没写数量" and geo.formula_kind == "error"
            root = _geo(tree, "total")
            assert root.value_text == "" and "算不出" in root.formula_text
            assert not tree.grab().isNull()
        finally:
            _done(tree)


# ---------------------------------------------------------------- 6. 名字下面那行数据

def test_data_line_shows_original_floor_and_note() -> None:
    tree = _tree(_view(overrides={"item:1:unit_price": "255"}, params=_params(max_discount_percent=Decimal(5))))
    try:
        tree.expandAll()
        unit = _geo(tree, "item:1:unit_price")
        assert "原值 285.00 元/㎡" in unit.meta_text and "底价 270.75 元/㎡" in unit.meta_text
        assert unit.value_text == "255.00"
        assert _geo(tree, "item:1").meta_text == "6超白钢+12A+6LowE钢"    # 小计那一行的 note 是玻璃配置
        assert _geo(tree, "item:2:unit_price").meta_text == ""
    finally:
        _done(tree)


def test_data_line_shows_the_residual() -> None:
    a = QuoteItem(key="a", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1005), qty=1)
    b = QuoteItem(key="b", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1005), qty=1)
    led, _ = build_ledger([a, b], Tables(book={"id": 1, "name": "通"},
                                         items=[{"id": 1, "product_config": "6钢", "unit_price": 1}]),
                          QuoteParams())
    tree = _tree(view_of(led, "sales", role="pro"))
    try:
        assert "尾差 -0.01 元" in _geo(tree, "total").meta_text
    finally:
        _done(tree)


def test_formula_slot_prefers_the_substituted_formula_without_the_restated_value() -> None:
    nodes = {n["key"]: n for n in _walk(_view()["tree"])}
    assert ft.formula_slot(nodes["item:1:base"]) == ("43.2000 ㎡ × 285.00 元/㎡", "plain")
    text, _kind = ft.formula_slot(nodes["item:1:unit_price"])
    assert text == nodes["item:1:unit_price"]["formula"] and "价目表" in text     # 参数叶子：出处
    assert ft.formula_slot(nodes["item:1:width"]) == ("原件", "plain")             # 输入叶子：来历
    assert ft.formula_slot(nodes["item:1:perimeter"])[0] == nodes["item:1:perimeter"]["formula"]


# ---------------------------------------------------------------- 7. 选中、箭头、主题、折行

def test_clicking_the_chevron_toggles_and_enter_toggles_a_parent() -> None:
    tree = _tree(_view())
    got = []
    tree.node_selected.connect(got.append)
    try:
        index = _index(tree, "item:1")
        assert not tree.isExpanded(index)
        geo = _geo(tree, "item:1")
        top = tree.visualRect(index).top()
        at = QPoint(int(geo.chevron.center().x()), int(top + geo.chevron.center().y()))
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        _settle()
        assert tree.isExpanded(_index(tree, "item:1"))
        assert got and got[-1] == "item:1"
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        _settle()
        assert not tree.isExpanded(_index(tree, "item:1"))

        tree.setCurrentIndex(_index(tree, "item:1"))
        QTest.keyClick(tree, Qt.Key.Key_Return)
        _settle()
        assert tree.isExpanded(_index(tree, "item:1"))
        assert _editor(tree) is None
    finally:
        _done(tree)


@every_row("mode", ["light", "dark"])
def test_paints_in_both_themes_and_wraps_instead_of_truncating(mode: str) -> None:
    theme.set_mode(mode)
    tree = _tree(_view(overrides={"item:1:unit_price": "255"}), width=260)
    try:
        tree.expandAll()
        _settle()
        assert not tree.grab().isNull()
        geo = _geo(tree, "total")
        assert geo.formula is not None and geo.formula.lineCount() > 1
        drawn = "".join(geo.formula.lineAt(i).textLength() * "x" for i in range(geo.formula.lineCount()))
        assert len(drawn) == len(geo.formula_text)                    # 每个字都排进了某一行
        assert tree.sizeHintForRow(0) >= geo.height
        wide = _tree(_view(overrides={"item:1:unit_price": "255"}), width=900)
        try:
            assert _geo(wide, "total").height < geo.height
        finally:
            _done(wide)
    finally:
        _done(tree)


def test_the_widget_carries_no_tooltips() -> None:
    tree = _tree(_view())
    try:
        assert tree.toolTip() == "" and tree.viewport().toolTip() == ""
        for path, item in tree._items.items():
            assert not item.toolTip(), path
        assert "formula_tree" in loader.WIDGET_STYLES
    finally:
        _done(tree)
