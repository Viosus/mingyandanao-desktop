"""生成车间草稿本两端对拍用的标注测试数据（2026-12-02）。

电脑版的画布（Python，`bll/shop/ink.py`）与手机 App 的画布（Dart，销售仓 `mobile_app/lib/shop/shop_ink.dart`）
各有一份笔迹的量化、抽稀、简化、断笔与勾的字形；同一笔在两块屏上要一个样，所以两边拿**同一份** JSON 对拍：
这里照 Python 那一份算出输入与期望输出，写进 `tests/fixtures/shop_ink_vectors.json`；
`tests/test_shop_ink_vectors.py` 钉着文件与现算的一致，Dart 那边的测试读同一份文件（复制过去）逐条比。

改了 `ink.py` 的算法要重跑：
    .venv/Scripts/python.exe tools/make_shop_ink_vectors.py          # 重写文件
    .venv/Scripts/python.exe tools/make_shop_ink_vectors.py --check  # 只比，不写（不一致退出码 1）

输入是固定种子的伪随机笔迹加几条手写的边界情形，重跑的结果逐字节相同。
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.shop import ink  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "shop_ink_vectors.json"
VERSION = 1


def _wobble(rng: random.Random, n: int, step: float) -> list:
    """一笔手写：从页上一点出发，方向慢慢拐、带一点抖。坐标是点（保留两位小数，和客户端采到的一样带小数）。"""
    x, y = rng.uniform(50, 700), rng.uniform(50, 500)
    angle = rng.uniform(0, 2 * math.pi)
    pts = []
    for _ in range(n):
        pts.append([round(x, 2), round(y, 2)])
        angle += rng.uniform(-0.35, 0.35)
        x += math.cos(angle) * step + rng.uniform(-0.15, 0.15)
        y += math.sin(angle) * step + rng.uniform(-0.15, 0.15)
        x, y = min(max(x, 0.0), 842.0), min(max(y, 0.0), 595.0)
    return pts


def build() -> dict:
    rng = random.Random(20261202)
    strokes = [
        [],
        [[10, 10]],
        [[10, 10], [10.02, 10.03]],
        [[0, 0], [50, 0.1], [100, 0]],
        [[0, 0], [50, 30], [100, 0]],
        [[5.04, 5.05], [5.06, 5.94], [300.449, 20.451], [300.45, 20.55]],
        [[100, 100]] * 5,
        _wobble(rng, 12, 6.0),
        _wobble(rng, 80, 2.5),
        _wobble(rng, 300, 1.2),
        _wobble(rng, 900, 3.0),
        _wobble(rng, 1500, 4.0),
        [[i * 1.0, 200 + (40 if i % 2 else 0)] for i in range(700)],          # 锯齿：一个点都简化不掉，要断笔
    ]
    prepare = []
    for points in strokes:
        for max_points in (500, 50):
            prepare.append({"points": points, "max_points": max_points,
                            "out": ink.prepare(points, max_points=max_points)})
    stages = []
    for points in strokes:
        q = ink.quantize(points)
        t = ink.thin(q)
        stages.append({"points": points, "quantized": q, "thinned": t, "simplified": ink.simplify(t)})
    cells = [[500, 100, 540, 134], [500.5, 100.25, 534.5, 150.75], [0, 0, 34, 34], [700, 400, 756, 434],
             [10, 10, 30, 90]]
    ticks = [{"cell": cell, "glyph": ink.tick_glyph(cell), "width": ink.tick_width(cell)} for cell in cells]
    log = [
        {"seq": 1, "cid": "a1", "op": "tick", "layer": "钢化", "row": "r1"},
        {"seq": 2, "cid": "a2", "op": "tick", "layer": "磨边", "row": "r1"},
        {"seq": 3, "cid": "a3", "op": "untick", "layer": "磨边", "row": "r1"},
        {"seq": 4, "cid": "s1", "op": "stroke", "layer": "钢化", "page": "p1"},
        {"seq": 5, "cid": "s2", "op": "stroke", "layer": "钢化", "page": "p1"},
        {"seq": 6, "cid": "e1", "op": "erase", "layer": "钢化", "target": "s1"},
        {"seq": 7, "cid": "e2", "op": "erase", "layer": "磨边", "target": "s2"},
        {"seq": 8, "cid": "a4", "op": "tick", "layer": "磨边", "row": "r2"},
        {"seq": 9, "cid": "s3", "op": "stroke", "layer": "排单", "page": "p2"},
        {"seq": 10, "cid": "a5", "op": "untick", "layer": "钢化", "row": "r1"},
        {"seq": 11, "cid": "a6", "op": "tick", "layer": "钢化", "row": "r1"},
        {"seq": 12, "cid": "e3", "op": "erase", "layer": "排单", "target": "nope"},
    ]
    folded = ink.fold(log)
    fold = {"marks": log,
            "ticks": sorted([row, layer, mark["cid"]] for (row, layer), mark in folded["ticks"].items()),
            "strokes": {page: [m["cid"] for m in marks] for page, marks in sorted(folded["strokes"].items())}}
    return {"version": VERSION, "scale": ink.SCALE, "min_step": ink.MIN_STEP, "simplify_tol": ink.SIMPLIFY_TOL,
            "w_min": ink.W_MIN, "w_max": ink.W_MAX, "pen_widths": list(ink.PEN_WIDTHS),
            "prepare": prepare, "stages": stages, "ticks": ticks, "fold": fold}


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"


def main(argv) -> int:
    text = dumps(build())
    if "--check" in argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("一致" if same else "不一致：重跑 tools/make_shop_ink_vectors.py")
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(text.encode("utf-8"))
    print(f"已写 {OUT}（{len(text)} 字）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
