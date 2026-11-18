"""审单：世界上没有的玻璃规格（2026-11-17，`bll/inbox/glass_exists`）。

用户原话：「对于 21mm、22mm 等世界上不存在的玻璃制作要求并没有识别到。审单审查的不仅是工厂能不能做，还有『世界上是否
存在这样的玻璃』这种问题。」拍板：单片玻璃按 GB 11614（2、3、4、5、6、8、10、12、15、19、22、25mm——22、25 算有），
PVB 只有 0.38 的整数倍，中空层按 6～30mm。库是临时 SQLite，零模型。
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

from bll.inbox import custom_items, glass_exists, policy, service, view  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


# ---------------------------------------------------------------- 一条配置

@pytest.mark.parametrize("config, layer", [
    ("21mm超白钢化", "21mm 的单片玻璃"),
    ("7mm", "7mm 的单片玻璃"),
    ("4.5mm钢化", "4.5mm 的单片玻璃"),
    ("21+12A+6", "21mm 的单片玻璃"),
    ("6+1.0PVB+6", "PVB 1mm"),
    ("6+35A+6", "中空层 35mm"),
    ("6+5A+6", "中空层 5mm"),
])
def test_a_spec_nobody_makes_is_named(config, layer) -> None:
    layers, why = glass_exists.check_config(config)
    assert layer in layers and len(why) == len(layers)


@pytest.mark.parametrize("config", [
    "22mm钢化", "25mm超白", "19mm超白钢化", "3mm", "6C+12Ar+6C", "10+12A+10", "6+27A+6", "6+30A+6",
    "8+1.52PVB+8", "6+1.5PVB+6", "6钢+0.76PVB+6钢", "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)",
    "12+12Ar+12L0W-E+12Ar+12L0W-E(暖边)", "15+瓷白+15双白玻夹胶",
])
def test_real_specs_pass(config) -> None:
    assert glass_exists.check_config(config) == ((), ())


@pytest.mark.parametrize("config", [
    "21.52mm夹胶玻璃",     # 只有一片、写着夹胶：写的是总厚，拆不出每一片
    "8+1.52+8",            # 夹在中间、比最薄的玻璃还薄：没写名字的胶片（PVB 还是 SGP 认不出）
    "6+1.14+6",
    "45*45",               # 数字后面紧跟乘号：尺寸不是厚度
    "8+0.5SGP+8",          # SGP 不判
    "", "产品名称",          # 读不出的不判
])
def test_what_cannot_be_told_is_left_alone(config) -> None:
    assert glass_exists.check_config(config) == ((), ())


def test_the_lists_come_from_the_settings() -> None:
    """清单在 inbox.yaml `glass_exists` 段（铁律 4）：改了照新的判；关掉一种都不判；写坏的格子照缺省。"""
    cfg = {"glass_exists": {"pane_mm": [2, 3, 4, 5, 6, 8, 10, 12, 15, 19, 21, 22, 25]}}
    assert glass_exists.check_config("21mm钢化", cfg) == ((), ())
    assert glass_exists.check_config("7mm", cfg)[0] == ("7mm 的单片玻璃",)
    off = {"glass_exists": {"enabled": False}}
    assert not glass_exists.enabled(off)
    assert glass_exists.check([_piece("21mm钢化")], off) == []
    broken = {"glass_exists": {"pane_mm": "坏了", "spacer_max_mm": "x", "pvb_step_mm": None}}
    assert glass_exists.check_config("6+35A+6", broken)[0] == ("中空层 35mm",)
    assert glass_exists.check_config("21mm", broken)[0] == ("21mm 的单片玻璃",)


def test_code_defaults_equal_the_template() -> None:
    """代码层缺省与随包模板逐格相等（升级上来的机器读不到新增的那一段时照代码缺省）。"""
    from bll.config import load_template_yaml
    from bll.inbox.config import INBOX_DEFAULTS

    assert glass_exists.DEFAULTS == INBOX_DEFAULTS["glass_exists"] == load_template_yaml("inbox")["glass_exists"]


def _piece(name, *, source="料单《a.xls》", row=True, file_id=7):
    from bll.inbox.products import Piece

    return Piece(name=name, width="1200", height="800", qty="1", source=source, file_id=file_id, row=row)


def test_one_finding_per_kind_and_rows_add_up() -> None:
    pieces = [_piece("21mm钢化"), _piece("21mm钢化"), _piece("6+12A+6"), _piece("21mm钢化", source="合同《b.pdf》")]
    found = glass_exists.check(pieces)
    assert len(found) == 1
    f = found[0]
    assert f.config == "21mm钢化" and f.layers == ("21mm 的单片玻璃",) and f.lines == 3
    assert f.source == "料单《a.xls》" and f.file_id == 7


# ---------------------------------------------------------------- 一单

def _order(tmp_path, configs):
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="JX261117001", customer="某某门窗", project="某小区")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.11.17",
                 requirements="1、精磨四边\n2、铁架裸片\n3、客户自提")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [(c, 1200, 2400) for c in configs], project="某小区")
    return conn, oid


def test_the_review_names_glass_that_does_not_exist(tmp_path) -> None:
    conn, oid = _order(tmp_path, ["21mm超白钢化", "6+12A+6", "22mm钢化", "6+1.0PVB+6"])
    try:
        res = service.evaluate(conn, oid, model_evidence=[], plant={})
    finally:
        conn.close()
    names = {f.config: f.layers for f in res.nonexistent}
    assert names == {"21mm超白钢化": ("21mm 的单片玻璃",), "6+1.0PVB+6": ("PVB 1mm",)}
    chip, level = res.chip()
    assert chip == "不存在的玻璃 2 种" and level == service.LEVEL_IMPORTANT, "要向客户问清的：标红"
    assert "不存在的玻璃 2 种" in res.summary()
    text = res.followup_text()
    assert "下面几种玻璃没有这样的规格，请确认：" in text
    assert "- 21mm超白钢化：21mm 的单片玻璃" in text and "- 6+1.0PVB+6：PVB 1mm" in text
    # 网页版那一份：最上面一组、标红、三格
    data = view.payload(res)
    g = data["groups"][0]
    assert g["key"] == glass_exists.GROUP and g["title"] == "不存在的玻璃（2 种）"
    assert all(r["important"] for r in g["rows"])
    assert g["rows"][0]["cells"][1] == "21mm 的单片玻璃"
    assert "GB 11614" in g["rows"][0]["tooltip"]


def test_an_order_of_real_glass_says_nothing_about_it(tmp_path) -> None:
    conn, oid = _order(tmp_path, ["22mm钢化", "6钢+12A+6钢", "8+1.52PVB+8"])
    try:
        res = service.evaluate(conn, oid, model_evidence=[], plant={})
    finally:
        conn.close()
    assert res.nonexistent == []
    assert "不存在的玻璃" not in res.summary() and "不存在的玻璃" not in res.chip()[0]
    assert all(g["key"] != glass_exists.GROUP for g in view.payload(res)["groups"])


def test_only_nonexistent_glass_does_not_say_something_is_missing(tmp_path) -> None:
    """什么都不缺、只有世上没有的玻璃时，追问清单开头不说「还缺」。"""
    conn, oid = _order(tmp_path, ["21mm钢化"])
    try:
        res = service.evaluate(conn, oid, model_evidence=[], plant={})
    finally:
        conn.close()
    for r in res.items:
        r.required = False                       # 只看开头那句怎么写：清单上一项都不算缺
    text = res.followup_text()
    assert text.splitlines()[0].endswith("有几样要确认一下。")
    assert "21mm钢化" in text


def test_the_ai_tool_tells_the_model(tmp_path) -> None:
    import json

    from bll.ai import biz_tools

    conn, oid = _order(tmp_path, ["21mm超白钢化"])
    try:
        out = json.loads(biz_tools.inbox_status(conn, {"order_id": oid}))
    finally:
        conn.close()
    assert out["不存在的玻璃"][0]["玻璃配置"] == "21mm超白钢化"
    assert out["不存在的玻璃"][0]["没有的那几层"] == ["21mm 的单片玻璃"]


# ---------------------------------------------------------------- 电脑版那棵树

def test_the_panel_puts_it_first_in_red(tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    from ui.widgets.inbox_panel import InboxPanel
    from ui.widgets.line_icons import token_color

    _app = QApplication.instance() or QApplication([])
    conn, oid = _order(tmp_path, ["21mm超白钢化"])
    try:
        res = service.evaluate(conn, oid, model_evidence=[], plant={})
    finally:
        conn.close()
    panel = InboxPanel()
    panel.show_result(res)
    top = panel.tree().topLevelItem(0)
    assert top.text(0) == "不存在的玻璃（1 种）" and top.isExpanded()
    row = top.child(0)
    assert [row.text(c) for c in range(3)] == ["21mm超白钢化", "21mm 的单片玻璃", "料单《料单.xls》"] or \
        row.text(1) == "21mm 的单片玻璃"
    assert row.foreground(1).color() == token_color("state.error")
    assert "GB 11614" in row.toolTip(0)
    panel.deleteLater()


def test_the_logic_version_moved() -> None:
    """同样的资料卡片可能从「缺 N 项」变成「不存在的玻璃 N 种」：升级那天列着的单零模型重算一遍。"""
    assert service.LOGIC_VERSION >= 17
