# -*- coding: utf-8 -*-
"""知识库「设备与加工能力」那一页由程序按格式读成参数表（2026-10-19，`bll/inbox/plant_parse`），外加判法新多的一档
「超过多长要跟车间确认」（`capability._machine` 的 `confirm_long`）与一组固定样本当回归闸门。

由来：真 qwen3.8-max 整页读参数表两遍各漏七到九格「300～22000」这种最大长边、把性能报告里试验配置的 12A 当成中空层、
两遍之间还差两格。用户拍板准确性第一、不考虑成本：数字由程序读，模型只复核（`process_review.extract`，测试在
`test_inbox_process_review.py`）。这里锁的：
- 「设备名：A～B，宽 C～D；能做 X」逐行读成格、每格带出自的那一句、全部过 `gate`；
- 作业指导书那几行（「切割压力（公斤）：…」「磨边线是…：…」）名字里带着设备名但不是设备那一行，一个数都不许读成尺寸；
- 页上两条约定：「最小 N 指两条边都不能小于 N」→ 只写长边范围的最小短边补成同一个数；「最大尺寸按钢化炉判」→ 只给一个最大值的
  设备最大短边填「不限」（切割 / 磨边 / 平钢化炉自己不套）；
- 平钢化炉「超过 N 的单子要跟车间确认」→ `confirm_long`，判到 N 与最大长边之间只判「要确认」，没填不算判断不了；
- 固定样本：拿这一页读出来的表判几片典型玻璃，结论钉死（改解析器、改判法都得过这一关）。
零模型、零 Qt。知识页是照厂里那一页的写法合成的，不带厂名。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import capability, plant_parse  # noqa: E402
from bll.inbox import process_review as pr  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, glass_spec, judge_line  # noqa: E402

PAGE = """〔db:4〕某厂：切割
刀轮角度按厚度选：135 度切 2～3mm，145 度切 4～8mm，155 度切 10～15mm。
切割压力（公斤）：4mm 1.18，5mm 1.22～1.25，6mm 1.3，8mm 1.4；以切透不爆口为准。
切割速度：4～8mm 100%，10mm 80%。
开机气压 6～8 公斤，刀头压力 0.7～1.8 公斤。

〔db:5〕某厂：磨边
磨边线是双边端头磨：检测台、双边磨、端头磨自动连线。双边机开合 300～3600，端头磨开到 6000；气压 6～8 公斤。
磨轮配置：1～3 号金刚轮（100、100、120 目），4 号树脂轮 140 目。

〔db:6〕某厂：钻孔与钻铣
钻孔机：气压 0.4～0.8MPa，上钻头压盘 0.5～0.8MPa；最小孔径 6mm。

〔db:2〕某厂：设备与加工能力
尺寸单位毫米；「最小 N」指两条边都不能小于 N。
- 切割：版面 22000×3660，玻璃厚度 3～22。
- 双边磨连线：长 300～22000，宽 300～3600；能四边精磨、能磨安全角。磨边作业指导书写端头磨开到 6000。
- CNC 加工中心：300～22000，能做直边倒角、圆边、异形边；异形靠 CNC。
- 钻孔：300～22000，最小孔径 6。
- 丝网印刷（彩釉）：300～22000。
- 平钢化炉：长 400～22000，宽不超过 3600。钢化作业指导书另写着单室长不超过 18000、双室不超过 9000，与设备表的 22000 对不上，超过 18000 的单子要跟车间确认。
- 弯钢化炉：400～14000，半径 2300～100000，拱高 4～520，能加工 Low-E。
- 均质（热浸炉）：400～22000。
- 夹胶线：合片 400～22000，高压釜 22000×3800；胶片 PVB、SGP、特殊中间层；合成片数不限；弯玻璃能夹胶。
- 中空线：400～22000；能做多玻多腔（三玻两腔）、能充氩气；间隔条用普通铝框、不锈钢；弯玻璃能做中空。
- 比上面各设备最小尺寸还小的片不直接说做不了，要跟车间确认。
- 包装：能做粘附框、覆保护膜、木箱、A 字架运输。
- 厂里没有：水刀、数码打印、多曲弯钢化炉、热弯炉（设备表上没填）。没有自有镀膜线，镀膜玻璃一律用离线镀膜原片；要先钢化后镀膜的，除特殊说明外外协。
- 工厂可加工的最大尺寸按钢化炉判。
"""


@pytest.fixture(scope="module")
def table():
    slots = pr.catalog()
    parsed = plant_parse.parse(PAGE, [s.path for s in slots])
    raw = {"values": [{"path": p, "value": v, "quote": parsed.quotes[p]} for p, v in parsed.values.items()]}
    values, quotes, dropped = pr.gate(raw, slots, PAGE)
    return parsed, values, quotes, dropped


def test_every_parsed_cell_passes_the_gate_and_the_counts_are_pinned(table) -> None:
    parsed, values, _quotes, dropped = table
    assert dropped == [] and set(values) == set(parsed.values)
    # 63 = 2026-11-15 多读两格：「高压釜 22000×3800」的宽、「半径 2300～100000」的最大半径
    assert len(values) == 63, "改了解析器要么这里跟着改、要么说清少了哪一格"
    assert values["equipment.laminating.params.autoclave_short"] == 3800
    assert values["equipment.temper_bent.params.radius_max"] == 100000


def test_device_lines_are_read_cell_by_cell(table) -> None:
    _parsed, v, q, _d = table
    assert (v["equipment.cutting.params.max_long"], v["equipment.cutting.params.max_short"]) == (22000, 3660)
    assert (v["equipment.cutting.params.thickness_min"], v["equipment.cutting.params.thickness_max"]) == (3, 22)
    assert q["equipment.cutting.params.max_long"] == "- 切割：版面 22000×3660，玻璃厚度 3～22。"
    e = "equipment.edging.params."
    assert (v[e + "min_long"], v[e + "max_long"], v[e + "min_short"], v[e + "max_short"]) == (300, 22000, 300, 3600)
    assert v[e + "four_edge_fine"] is True
    assert v["equipment.temper_flat.params.max_long"] == 22000 and v["equipment.temper_flat.params.max_short"] == 3600
    assert v["equipment.temper_flat.params.min_long"] == 400
    assert v["equipment.temper_bent.params.max_long"] == 14000 and v["equipment.temper_bent.params.radius_min"] == 2300
    assert v["equipment.temper_bent.params.lowe_ok"] is True
    assert v["equipment.laminating.params.autoclave_long"] == 22000 and v["equipment.laminating.params.max_plies"] == "不限"
    assert v["equipment.laminating.params.sgp_ok"] is True and v["equipment.laminating.params.bent_ok"] is True
    i = "equipment.insulating_line.params."
    assert v[i + "three_pane"] is True and v[i + "argon"] is True and v[i + "bent_ok"] is True
    assert v["equipment.drilling.params.hole_min"] == 6
    assert v["equipment.packing.params.wooden_case"] is True and v["equipment.packing.params.a_frame"] is True
    for dev in ("waterjet", "digital_print", "temper_multi_bent", "hot_bend"):
        assert v[f"equipment.{dev}.present"] is False, dev
    assert v["coating.own_line"] is False and v["coating.temper_after_coat_outsource"] is True
    assert "raw_glass.thicknesses_mm" not in v and "insulating.spacer_mm" not in v, "这一页没写的格不填"


def test_work_instruction_lines_never_become_sizes(table) -> None:
    """「切割压力（公斤）：…1.25」「磨边线是双边端头磨：…300～3600」这几行名字里带着设备名，不是设备那一行。"""
    _parsed, v, _q, _d = table
    assert v["equipment.cutting.params.max_long"] == 22000 and v["equipment.cutting.params.max_short"] == 3660
    assert v["equipment.edging.params.max_long"] == 22000
    assert plant_parse.device_of("切割压力（公斤）") is None and plant_parse.device_of("磨边线是双边端头磨") is None
    assert plant_parse.device_of("切割") == "cutting" and plant_parse.device_of("丝网印刷（彩釉）") == "screen_print"
    assert plant_parse.device_of("均质（热浸炉）") == "heat_soak" and plant_parse.device_of("弯钢化炉") == "temper_bent"
    # 钻孔机那一行只写了气压与孔径：气压不是尺寸，孔径照读
    assert "equipment.drilling.params.max_short" in v and v["equipment.drilling.params.hole_min"] == 6
    only = plant_parse.parse("钻孔机：气压 0.4～0.8MPa，最小孔径 6mm。", ["equipment.drilling.params.max_long",
                                                                       "equipment.drilling.params.hole_min"])
    assert only.values == {"equipment.drilling.params.hole_min": 6}


def test_page_conventions_fill_min_short_and_unlimited_max_short(table) -> None:
    _parsed, v, q, _d = table
    # 只写「长 400～22000，宽不超过 3600」：最小短边按「最小 N 指两条边」补 400，引文是写着 400 的那一句
    assert v["equipment.temper_flat.params.min_short"] == 400 and "400" in q["equipment.temper_flat.params.min_short"]
    # 只给一个范围的设备：最小长短边都是 A，最大短边「不限」（宽由切割 / 磨边 / 钢化管着）
    for dev in ("cnc", "drilling", "screen_print", "heat_soak", "laminating", "insulating_line", "temper_bent"):
        assert v[f"equipment.{dev}.params.max_short"] == "不限", dev
    assert v["equipment.cnc.params.min_long"] == 300 and v["equipment.cnc.params.min_short"] == 300
    assert v["equipment.insulating_line.params.min_short"] == 400
    # 页上没写那两句约定就不补
    bare = "- CNC 加工中心：300～22000，能做异形边。\n"
    got = plant_parse.parse(bare, [s.path for s in pr.catalog()])
    assert "equipment.cnc.params.min_short" not in got.values and "equipment.cnc.params.max_short" not in got.values
    assert got.values["equipment.cnc.params.min_long"] == 300 and got.values["equipment.cnc.params.max_long"] == 22000


def test_confirm_long_is_read_and_judged_as_a_confirm_tier(table) -> None:
    _parsed, v, q, _d = table
    assert v["equipment.temper_flat.params.confirm_long"] == 18000 and "18000" in q["equipment.temper_flat.params.confirm_long"]
    plant = pr.fill(pr.template_plant(), v)
    spec = glass_spec.read("10mm钢化")
    assert judge_line(spec, 15000, 3000, plant).status == OK
    mid = judge_line(spec, 20000, 3000, plant)
    assert mid.status == CONFIRM and any("长边 20000 超过 18000，要跟车间确认" in r for r in mid.reasons)
    assert judge_line(spec, 23000, 3000, plant).status == OUTSOURCE
    # 没填这一格不算判断不了（可选的一档）；最大长边没填的照旧判断不了
    plant2 = pr.fill(pr.template_plant(), {k: x for k, x in v.items() if not k.endswith("confirm_long")})
    assert judge_line(spec, 20000, 3000, plant2).status == OK
    plant3 = pr.fill(pr.template_plant(), {k: x for k, x in v.items() if not k.endswith("temper_flat.params.max_long")})
    assert judge_line(spec, 20000, 3000, plant3).status == UNKNOWN
    assert "equipment.temper_flat.params.confirm_long" in {s.path for s in pr.catalog()}, "骨架里有这一格"


def test_context_lines_only_carry_the_lines_about_that_group() -> None:
    ctx = plant_parse.context_lines(PAGE, "temper_flat")
    assert "平钢化炉" in ctx and "超过 18000 的单子要跟车间确认" in ctx and "最小 N" in ctx
    assert "夹胶线" not in ctx and "切割压力" not in ctx
    cut = plant_parse.context_lines(PAGE, "cutting")
    assert "版面 22000×3660" in cut and "切割压力" in cut and "平钢化炉" not in cut
    assert plant_parse.context_lines(PAGE, "digital_print").strip() != "", "「厂里没有」那一行也带着"
    assert plant_parse.group_of("equipment.temper_flat.params.max_long") == "temper_flat"
    assert plant_parse.group_of("raw_glass.thicknesses_mm") == "raw_glass" and plant_parse.group_of("coating.own_line") == "coating"


# ---------------------------------------------------------------- 固定样本：回归闸门

#: (配置, 宽, 高, 异形, 钻铣) → 结论。改了解析器或判法，这张表上任何一片变了都得说清为什么。
SAMPLES = [
    ("6mm钢化", 2000, 1000, False, False, OK),
    ("6+12A+6钢化中空", 2400, 1500, False, False, OK),
    ("6+9A+6钢化中空", 1500, 900, False, False, OK),
    ("8+1.52PVB+8钢化夹胶", 3000, 1800, False, False, OK),
    ("12mm超白钢化均质", 4000, 2000, False, False, OK),
    ("19mm超白钢化", 6000, 2500, False, False, OK),
    ("6mm白玻", 2000, 1000, False, False, OK),
    ("8mm弯钢化", 3000, 1500, False, False, OK),
    ("6mm钢化", 2000, 1000, True, False, OK),            # 异形靠 CNC，有
    ("6mm钢化", 2000, 1000, False, True, OK),            # 钻铣：CNC / 钻孔都有
    ("10mm钢化", 20000, 3000, False, False, CONFIRM),    # 18000 < 长边 ≤ 22000：要跟车间确认
    ("8mm钢化", 250, 600, False, False, CONFIRM),        # 254 宽那种小片：小于最小只判要确认
    ("10mm钢化", 23000, 3000, False, False, OUTSOURCE),  # 超过切割 / 磨边 / 钢化炉的最大长边
    ("6+12A+6钢化中空", 4000, 3700, False, False, OUTSOURCE),  # 短边 3700 超过钢化炉宽 3600
    ("8mm弯钢化", 15000, 2000, False, False, OUTSOURCE),  # 弯钢化炉最长 14000
]


@pytest.mark.parametrize("name,w,h,shape,drill,want", SAMPLES)
def test_fixed_samples_judged_from_the_parsed_table(table, name, w, h, shape, drill, want) -> None:
    _parsed, v, _q, _d = table
    plant = pr.fill(pr.template_plant(), v)
    line = judge_line(glass_spec.read(name), w, h, plant, shape=shape, drill=drill)
    assert line.status == want, f"{name} {w}×{h}: {capability.STATUS_ZH[line.status]}；{'；'.join(line.reasons)}"
    if want == OK:
        assert line.reasons == []


# ---------------------------------------------------------------- 查缺补漏表里的几种写法（2026-10-19）

SHEET_PAGE = """〔db:2〕某厂：设备与加工能力
尺寸单位毫米；「最小 N」指两条边都不能小于 N。
- 平钢化炉：长 400～22000，宽 400～3660。超过 18000 的单子要跟车间确认。
- 夹胶线：合片长 400～22000，宽 400～3660，高压釜 21000×3660；胶片 PVB、SGP，PVB 单张厚度不小于 1.52，SGP 单张厚度不小于 1.14，一道胶最多叠 2 张；合成片数不限；夹胶总厚度不限；整片重量不超过 10 吨；弯玻璃能夹胶。
- 中空线：长 400～22000，宽 400～3660；中空层厚度小于 30；中空总厚度不限；能充氩气。
- 单片最大重量 3800 公斤。
"""


def test_sheet_sentences_bounds_stack_and_weights() -> None:
    """厂里填的是「不小于 1.52」「小于 30」这种界、不是清单：清单格空着，界进自己那一格；重量不是尺寸。"""
    slots = pr.catalog()
    v = plant_parse.parse(SHEET_PAGE, [s.path for s in slots])
    values, quotes, dropped = pr.gate({"values": [{"path": p, "value": x, "quote": v.quotes[p]} for p, x in v.values.items()]},
                                      slots, SHEET_PAGE)
    assert not dropped and values == v.values
    assert values["interlayer.max_stack"] == 2 and "最多叠 2 张" in quotes["interlayer.max_stack"]
    assert "interlayer.pvb_mm" not in values and "interlayer.sgp_mm" not in values, "「不小于 1.52」不是清单"
    assert values["insulating.spacer_max_mm"] == 30 and "insulating.spacer_mm" not in values
    lam = "equipment.laminating.params."
    assert values[lam + "autoclave_long"] == 21000 and values[lam + "max_plies"] == "不限" and values[lam + "max_short"] == 3660
    assert values[lam + "max_long"] == 22000 and values["equipment.temper_flat.params.confirm_long"] == 18000
    sizes = {p: x for p, x in values.items() if p.startswith("equipment.") and isinstance(x, (int, float))}
    assert 10 not in sizes.values() and 3800 not in sizes.values(), "「10 吨」「3800 公斤」不是尺寸"


def test_spacer_over_the_factory_maximum_is_a_confirm() -> None:
    plant = pr.fill(pr.template_plant(), {"insulating.spacer_max_mm": 30})
    over = judge_line(glass_spec.read("6+32A+6钢化中空"), 1200, 800, plant)
    assert any(r == "中空层 32mm 超过工厂最大 30mm" for r in over.reasons)
    fine = judge_line(glass_spec.read("6+24A+6钢化中空"), 1200, 800, plant)
    assert not any("中空层" in r for r in fine.reasons)
