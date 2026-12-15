# -*- coding: utf-8 -*-
"""工艺审核错审的几处（2026-10-20 用户报）：

「1. 西安miumiu一单错误地将926*3332*15中的926识别成厚度。2. 最新的新华强一单中错误的把6809mm的边识别成大于9000mm，
并提醒超过了双室钢化炉的限制（9000mm）」

真库只读查下来是五处，都锁在这里：
- AI 读图纸文字时把整行「926*3332*15mm=2件」交成了这一行的 name，`glass_spec` 照「段首数字是厚度」读出 926mm 厚的玻璃
  → name 里的编号、宽高、数量去掉（`products.name_without_size`）；读出来厚过 60mm 的不当配置（`glass_spec`）；
- 「12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)」读不出（「/」分层）→ 每一片「判断不了」；
- 按产品判的模型写「最长边6809超过双室钢化炉限制」，原文是「双室不超过 9000」→ 比大小说反了的理由不收，存着的也不摆
  （`capability_ai.false_comparison`）；
- 按产品判的「判断不了」盖过了程序逐片判的「能做」；一种产品的「最短边150小于…」挂到了这种产品的每一片上
  → 只并有理由的外协 / 要确认、理由里提到的尺寸要是这一片的（`process_review._ai_reasons`）；
- 几份文件里写的同一片各判一次（新华强那单两片摆了六行）→ 跨来源同一片收成一行（`process_review._same_pieces`）。
全程零模型、临时库。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import llm_client  # noqa: E402
from bll.inbox import capability_ai as cai  # noqa: E402
from bll.inbox import glass_spec  # noqa: E402
from bll.inbox import process_review as pr  # noqa: E402
from bll.inbox import products as pm  # noqa: E402
from bll.inbox import service  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, GroupVerdict, Verdict  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order, new_db  # noqa: E402
from tests.test_inbox_process_review import _data, _record  # noqa: E402
from tests.every_row import every_row

#: 锦绣前程钢化作业指导书那一句（新华强那单模型拿它当依据）
XHQ_QUOTE = "作业指导书（2025-05-10）另写着单室长不超过 18000、双室不超过 9000，超过 18000 的单子要跟车间确认"


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def _piece(no, w, h, name, qty="1", source="料单《x》") -> pm.Piece:
    return pm.Piece(name=name, no=no, width=str(w), height=str(h), qty=qty, source=source, row=True)


# ---------------------------------------------------------------- 配置读法

def test_slash_separated_layers_are_read() -> None:
    spec = glass_spec.read("12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)")
    assert not spec.unreadable and spec.process == "夹层"
    assert [p.thickness_mm for p in spec.panes] == [12.0, 12.0] and [f.thickness_mm for f in spec.films] == [3.04]
    assert all(p.temper == glass_spec.TEMPER_FULL and p.homogenized for p in spec.panes), "平钢 = 钢化"
    half = glass_spec.read("15mm超白(半钢)/3.04PVB/15mm超白(半钢)")
    assert not half.unreadable and all(p.temper == glass_spec.TEMPER_HALF for p in half.panes)
    # 膜系号里的「-」、不跟数字的「/」照旧
    assert glass_spec.read("8QDE11-58(T)半钢+12A+8半钢").process == "中空"


def test_a_size_is_never_read_as_a_glass_thickness() -> None:
    spec = glass_spec.read("926*3332*15mm=2件")
    assert spec.unreadable and "926" in spec.unreadable, "926mm 不是玻璃厚度"
    assert glass_spec.MAX_PANE_MM == 60.0
    assert not glass_spec.read("19mm超白钢化").unreadable


def test_size_lines_given_as_the_name_keep_only_the_spec() -> None:
    assert pm.name_without_size("FX-39:2447*3334*15mm=1件", "FX-39") == "15mm"
    assert pm.name_without_size("926*3332*15mm=2件") == "15mm"
    assert pm.name_without_size("15mm超白钢化") == "15mm超白钢化", "不带尺寸的原样"
    assert pm.name_without_size("1200×800") == "", "只剩碎字就不要"
    got = pm.from_items([{"key": pm.SIZES_KEY, "value": "926*3332", "qty": "2", "name": "926*3332*15mm=2件",
                          "quote": "926*3332*15mm=2件"},
                         {"key": pm.SIZES_KEY, "value": "2447*3334", "qty": "1", "no": "FX-39",
                          "name": "FX-39:2447*3334*15mm=1件", "quote": "FX-39:2447*3334*15mm=1件"}],
                        source="《图纸》")
    assert [(p.name, p.no, p.width, p.height, p.qty) for p in got] == [
        ("15mm", "", "926", "3332", "2"), ("15mm", "FX-39", "2447", "3334", "1")]
    rv = pr.review(_data(), [], got, _record(), None)
    assert all("926mm" not in "".join(r.reasons) for r in rv.rows), "不再报「原片厚度 926mm」"


# ---------------------------------------------------------------- 比大小说反了

@every_row("why, quote, sizes, wrong", [
    ("最长边6809超过双室钢化炉限制，需跟车间确认", XHQ_QUOTE, [6809, 2329, 2289], True),
    ("6809 超过 9000，要跟车间确认", "", [6809, 2329], True),
    ("短边2289小于平钢化炉最小宽400", "平钢化炉：长 400～22000，宽不超过 3600。", [6809, 2289], True),
    # 说对了的不动
    ("最长边23000超过平钢化炉最大长边", "平钢化炉：长 400～22000，宽不超过 3600。", [23000, 2000], False),
    ("长边 19000 超过单室 18000", XHQ_QUOTE, [19000, 2000], False),
    ("最短边150小于平钢化炉最小宽400，需跟车间确认", "比上面各设备最小尺寸还小的片不直接说做不了，要跟车间确认",
     [150, 4207, 1148], False),
    ("宽 3700 超出钢化炉宽度", "平钢化炉：长 400～22000，宽不超过 3600。", [3700, 2000], False),
    # 「不超过」「没有小于」是说没超，不是说超了
    ("最短边 2500 不超过 3600，但最长边 4000 也在 22000 以内", "宽不超过 3600", [2500, 4000], False),
    ("短边 300 没有小于最小 300", "平钢化炉：长 400～22000，宽不超过 3600。", [300, 4000], False),
    # 没提这一单的尺寸、不是比大小的：不核
    ("先钢化后镀膜要外协", "没有自有镀膜线，镀膜要外协", [6809, 2329], False),
    ("最长边超过双室钢化炉限制", XHQ_QUOTE, [6809, 2329], False),
])
def test_false_comparison(why, quote, sizes, wrong) -> None:
    assert cai.false_comparison(why, quote, sizes) is wrong


def _job(products, sizes):
    return cai.Job(key="cap-x", payload="【这一单的产品】\n尺寸（毫米）：最长边 " + "、".join(str(x) for x in sizes),
                   knowledge=XHQ_QUOTE + "\n平钢化炉：长 400～22000，宽不超过 3600。",
                   products=list(products), sizes=list(sizes))


def test_the_gate_drops_a_backwards_comparison_without_dragging_the_product_to_unknown() -> None:
    name = "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质"
    raw = {"products": [{"product": name, "verdict": "要确认", "reasons": [
        {"verdict": "要确认", "why": "最长边6809超过双室钢化炉限制，需跟车间确认", "quote": XHQ_QUOTE},
        {"verdict": "能做", "why": "尺寸在平钢化炉范围内", "quote": "平钢化炉：长 400～22000，宽不超过 3600。"}]}]}
    kept, dropped = cai.gate(raw, _job([name], [6809, 2329]))
    assert kept[0]["verdict"] == OK and [r["verdict"] for r in kept[0]["reasons"]] == [OK]
    assert any("比大小说反了" in d for d in dropped)


def test_a_stored_backwards_comparison_is_not_shown() -> None:
    name = "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)"
    record = {"ok": True, "names": [name], "lines": {name: 2}, "products": [
        {"product": name, "verdict": "confirm", "reasons": [
            {"verdict": "confirm", "why": "最长边6809超过双室钢化炉限制，需跟车间确认", "quote": XHQ_QUOTE}]}]}
    shown = cai.verdict_of(record, sizes=[6809, 2329, 2289])
    assert shown.status == UNKNOWN and not any("6809" in r for g in shown.groups for r in g.reasons)
    # 不给尺寸（老调用方）照旧摆存着的
    assert cai.verdict_of(record).status == CONFIRM


# ---------------------------------------------------------------- 逐片：并按产品判、几份文件里的同一片

def test_product_level_unknown_does_not_override_the_programs_verdict() -> None:
    cap = Verdict(groups=[GroupVerdict("6钢+12A+6钢", UNKNOWN, 1, ["判断不了"], [(UNKNOWN, "判断不了")])])
    rv = pr.review(_data(), [], [_piece("A-1", 1200, 2400, "6钢+12A+6钢")], _record(), cap)
    assert rv.rows[0].status == OK and rv.rows[0].reasons == []


def test_a_product_reason_about_one_size_lands_only_on_that_piece() -> None:
    why = "要确认：最短边150小于平钢化炉最小宽400，需跟车间确认（依据：比上面各设备最小尺寸还小的片要跟车间确认）"
    other = "外协：先钢化后镀膜要外协（依据：没有自有镀膜线）"
    cap = Verdict(groups=[GroupVerdict("15mm超白钢化", OUTSOURCE, 3, [why, other], [(CONFIRM, why), (OUTSOURCE, other)])])
    rows = [_piece("1", 1148, 2400, "15mm超白钢化"), _piece("5", 150, 2400, "15mm超白钢化")]
    by = {r.no: r for r in pr.review(_data(), [], rows, _record(), cap).rows}
    assert f"按产品判：{why}" not in by["1"].reasons, "说的是 150 那一片，不挂到 1148 那一片上"
    assert f"按产品判：{other}" in by["1"].reasons and by["1"].status == OUTSOURCE, "没提尺寸的照旧每一片都并"
    assert by["5"].status == OUTSOURCE and f"按产品判：{other}" in by["5"].reasons


def test_the_same_piece_in_several_files_is_one_row() -> None:
    rows = [_piece("26101728.005.1", 6809, 2329, "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)", source="《家装》"),
            _piece("26101728.006.1", 6809, 2289, "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)", source="《家装》"),
            _piece("126101601100020", 2329, 6809, "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", source="《回传》"),
            _piece("126101601100040", 6809, 2289, "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", source="《回传》"),
            _piece("126101601100020", 6809, 2329, "12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", source="《委外》")]
    rv = pr.review(_data(), [], rows, _record(), None)
    assert [r.no for r in rv.rows] == ["26101728.005.1", "26101728.006.1"], "宽高不分先后，三份收成两片"
    assert rv.rows[0].source == "《家装》、《回传》、《委外》"
    assert rv.summary.startswith("2 片") or rv.total == 2


@every_row("second, merged", [
    (_piece("B", 2400, 1200, "6钢+12A+6钢", source="《二》"), True),
    (_piece("B", 1200, 2400, "6钢+12A+6钢", source="《一》"), False),           # 同一份文件里两行一样大：两片
    (_piece("B", 1200, 2400, "6钢+12A+6钢", qty="3", source="《二》"), False),  # 数量对不上
    (_piece("B", 1200, 2400, "8钢+12A+8钢", source="《二》"), False),           # 层次对不上
    (_piece("B", 1200, 2400, "读不出的写法", source="《二》"), True),              # 一边读不出：并
])
def test_only_the_same_piece_from_another_file_is_merged(second, merged) -> None:
    first = _piece("A", 1200, 2400, "6钢+12A+6钢", source="《一》")
    rv = pr.review(_data(), [], [first, second], _record(), None)
    assert rv.total == (1 if merged else 2)


def test_the_most_complete_readable_config_is_judged() -> None:
    rows = [_piece("FX-39", 2447, 3334, "15mm", source="《图纸》"),
            _piece("FX-39", 2447, 3334, "15mm超白钢化", source="《合同》")]
    rv = pr.review(_data(), [], rows, _record(), None)
    assert rv.total == 1 and rv.rows[0].name == "15mm超白钢化", "图纸只写厚度、合同写全称：拿全称判"


# ---------------------------------------------------------------- 端到端：存着的错判断 + 几份文件

def test_evaluate_end_to_end_on_the_xinhuaqiang_shape(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="", customer="广东新华强玻璃科技有限公司", project="")
    rows = [("12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", 6809, 2329),
            ("12mm超白钢化均质+3.04PVB(透明)+12mm超白钢化均质", 6809, 2289)]
    add_material(conn, oid, add_file(conn, oid, "委外单.xls", doc_kind="material_list"), rows)
    pr.store(conn, _record(_wide_plant()), inbox_settings())
    name = rows[0][0]
    cai.store(conn, oid, {"ok": True, "names": [name], "lines": {name: 2}, "files": [], "key": "", "products": [
        {"product": name, "verdict": "confirm", "reasons": [
            {"verdict": "confirm", "why": "最长边6809超过双室钢化炉限制，需跟车间确认", "quote": XHQ_QUOTE}]}]},
              inbox_settings())
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert res.review.summary == "2 片能做", res.review.rows
    assert not any("9000" in r or "6809" in r for g in res.capability.groups for r in g.reasons)


def _wide_plant() -> dict:
    """钢化炉、夹胶线够长（锦绣前程那几格：长 400～22000、宽不超过 3600）的参数表。"""
    from tests.test_inbox_process_review import _filled_plant

    plant = _filled_plant()
    for eq in plant["equipment"].values():
        params = eq.get("params") or {}
        for key in list(params):
            cell = params[key]
            value = cell.get("value") if isinstance(cell, dict) else cell
            if (key.startswith("max_long") or key == "autoclave_long") and isinstance(value, (int, float)):
                params[key] = {**cell, "value": 22000} if isinstance(cell, dict) else 22000
            if (key.startswith("max_short") or key == "autoclave_short") and isinstance(value, (int, float)):
                params[key] = {**cell, "value": 3600} if isinstance(cell, dict) else 3600
            if key == "confirm_long" and isinstance(value, (int, float)):
                params[key] = {**cell, "value": 18000} if isinstance(cell, dict) else 18000
    return plant
