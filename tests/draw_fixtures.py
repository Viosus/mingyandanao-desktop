"""手画图转绘的测试夹具：一份自造的中性绘图标准，和几张现编的图的参数（2026-12-02）。

标准用 `tests/fixtures/drawing_standard_neutral.json`——数值故意和哪一家的都不一样（真的那一份只在那家的公司库里，
不进仓库）。图的尺寸都是现编的，不取自任何真实单据。
"""

from __future__ import annotations

import json
from pathlib import Path

from schemas.sketch import SketchSpec

STANDARD_PATH = Path(__file__).parent / "fixtures" / "drawing_standard_neutral.json"


def standard() -> dict:
    return json.loads(STANDARD_PATH.read_text(encoding="utf-8"))


def N(v, src: str = "typed") -> dict:
    return {"v": v, "src": src}


def R(to: str, v, way: str = "") -> dict:
    return {"to": to, "dist": N(v), "dir": way}


def rect(w=1200, h=2000, **more) -> dict:
    return {"kind": "rect", "outline": {"kind": "rect", "width": N(w), "height": N(h)}, **more}


#: 名字 → 参数（每一种图型、每一类特征至少一张；自检要全过）
SPECS: dict[str, dict] = {
    "光板": rect(),
    "四角孔": rect(holes=[{"id": f"h{i}", "dia": N(36), "at": [R(a, 110), R(b, 120)]}
                      for i, (a, b) in enumerate((("L", "B"), ("R", "B"), ("L", "T"), ("R", "T")), 1)],
                front={"v": "正面朝外"}),
    "对孔定位": rect(holes=[{"id": "h1", "dia": N(14), "at": [R("R", 90), R("B", 500)]},
                        {"id": "h2", "dia": N(14), "at": [R("R", 90), R("hole:h1", 900, "up")]}]),
    "方孔": rect(1100, 900, holes=[{"shape": "rect", "w": N(220), "h": N(180), "at": [R("L", 600), R("B", 400)]}]),
    "大孔": rect(1600, 1600, holes=[{"dia": N(150), "at": [R("R", 210), R("B", 190)]}]),
    "角上开口": rect(900, 1200, cutouts=[{"on": "TR", "w": N(120), "d": N(300), "inner_r": N(40)},
                                     {"on": "BR", "w": N(160), "d": N(170)}],
                 corners=[{"at": "TL", "r": N(25)}]),
    "边上方口": rect(1500, 1000, cutouts=[{"on": "B", "start": R("L", 500), "w": N(200), "d": N(120), "inner_r": N(20)}]),
    "边上弧口": rect(1700, 1300, cutouts=[{"on": "B", "shape": "arc", "start": R("L", 1000), "w": N(150), "d": N(50)}]),
    "水切线画法": rect(1700, 1300, cutouts=[{"on": "B", "shape": "arc", "start": R("R", 400), "w": N(150), "d": N(50),
                                         "draw_as": "waterjet"}]),
    "切角": rect(800, 800, corners=[{"at": "BR", "kind": "chamfer", "a": N(100), "b": N(60)}]),
    "门夹地锁": rect(700, 2100, hardware=[{"preset": "样例夹", "on": "TL"}, {"preset": "样例夹", "on": "BL"},
                                       {"preset": "样例锁", "on": "BR"}],
                 holes=[{"id": "h1", "dia": N(16), "at": [R("R", 100), R("B", 600)]}]),
    "蝴蝶夹": rect(650, 1900, hardware=[{"preset": "样例蝶", "on": "L", "start": R("T", 210)},
                                      {"preset": "样例蝶", "on": "L", "start": R("B", 200)}]),
    "卡槽": rect(1200, 900, hardware=[{"preset": "样例槽", "on": "L", "start": R("T", 240)},
                                    {"preset": "样例槽", "on": "R", "start": R("B", 240)},
                                    {"preset": "样例槽", "on": "T", "start": R("L", 220)}]),
    "彩釉带": rect(1200, 700, corners=[{"at": "TL", "r": N(80)}, {"at": "TR", "r": N(80)}],
                frit={"left": N(120.5), "right": N(120.5), "top": N(70), "bottom": N(25)}),
    "两片": rect(1700, 1300, pair={"kind": "ab", "label_a": {"v": "甲片有釉"}},
               holes=[{"id": "h1", "dia": N(12), "dia_b": N(16), "at": [R("L", 300), R("B", 90)]},
                      {"id": "h2", "dia": N(12), "at": [R("R", 300), R("B", 90)], "panes": "B"}], mark="BL"),
    "大小片": rect(2000, 1300, pair={"kind": "big_small", "step_left": N(55)}),
    # 合片开喇叭孔沉头：沉头只开在 A 片，B 片是直孔；孔都对着斜边定位（2026-12-12）
    "沉头两片": {"kind": "polygon", "pair": {"kind": "ab"},
             "outline": {"kind": "points", "width": N(1500), "height": N(900),
                         "points": [{"x": R("L", 0), "y": R("B", 0)}, {"x": R("R", 20), "y": R("B", 0)},
                                    {"x": R("R", 0), "y": R("T", 0)}, {"x": R("L", 30), "y": R("T", 0)}]},
             "holes": [{"id": f"h{i}", "shape": "countersunk", "dia": N(30), "dia_big": N(38), "dia_b": N(34),
                        "at": [R(side, 100), R(edge, dist)]}
                       for i, (side, edge, dist) in enumerate((("E4", "E3", 80), ("E2", "E3", 80),
                                                               ("E4", "E1", 200), ("E2", "E1", 200)), 1)]},
    "四边形": {"kind": "polygon", "outline": {"kind": "quad", "sides": [N(830), N(1060), N(850), N(1260)],
                                           "diag": N(1350)}},
    "顶点异形": {"kind": "polygon",
             "outline": {"kind": "points", "width": N(1000), "height": N(2000),
                         "points": [{"x": R("L", 0), "y": R("B", 0)}, {"x": R("R", 0), "y": R("B", 300)},
                                    {"x": R("R", 0), "y": R("T", 0)}, {"x": R("L", 0), "y": R("T", 400)}]},
             "holes": [{"id": "h1", "dia": N(20), "at": [R("L", 125), R("E1", 125)]}]},
    "异形开口": {"kind": "polygon",
             "outline": {"kind": "points", "width": N(1000), "height": N(2000),
                         "points": [{"x": R("L", 0), "y": R("B", 0)}, {"x": R("R", 0), "y": R("B", 0)},
                                    {"x": R("R", 0), "y": R("T", 0)}, {"x": R("L", 0), "y": R("T", 0)}]},
             "cutouts": [{"on": "V2", "w": N(700), "d": N(500)}]},
    "弧边": {"kind": "polygon",
           "outline": {"kind": "points", "width": N(1500), "height": N(1800),
                       "points": [{"x": R("L", 0), "y": R("B", 0)}, {"x": R("R", 0), "y": R("B", 0)},
                                  {"x": R("R", 0), "y": R("T", 0)}, {"x": R("L", 0), "y": R("T", 600)}],
                       "arcs": [{"edge": 3, "radius": N(4000), "bulge": "out"}]}},
    "圆弧直弯": {"kind": "arc_straight", "outline": {"kind": "rect", "height": N(1500)},
               "bend": {"radius": N(500), "angle": N(90), "straight_a": N(80), "straight_b": N(80),
                        "thickness": N(12)}},
    "圆弧无直段": {"kind": "arc_straight", "outline": {"kind": "rect", "height": N(1200)},
                "bend": {"arc_len": N(1000), "chord": N(900)}},
    "弯钢分面": rect(1400, 1600, kind="bent", cavity=True,
                  lites=[{"side": "inner", "text": {"v": "6白弯钢"}}, {"side": "outer", "text": {"v": "6镀膜弯钢"}}]),
    "平片分面": rect(1400, 900, lites=[{"side": "inner", "text": {"v": "8白钢"}},
                                    {"side": "outer", "text": {"v": "8白钢"}}]),
}


def spec(name: str) -> SketchSpec:
    return SketchSpec.model_validate(SPECS[name])
