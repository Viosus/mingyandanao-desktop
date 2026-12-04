# -*- coding: utf-8 -*-
"""车间草稿本：两端对拍用的标注测试数据与现在的算法一致（2026-12-02）。

电脑版（`bll/shop/ink.py`）与手机 App（Dart）各有一份笔迹的量化、抽稀、简化、断笔与勾的字形，两边读同一份
`tests/fixtures/shop_ink_vectors.json` 逐条比。这里钉两件事：文件就是 `tools/make_shop_ink_vectors.py` 现算出来的那一份
（改了算法没重跑当场红）；文件里的期望输出自己说得通（断出来的每一笔不超上限、首尾相接）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import make_shop_ink_vectors as gen  # noqa: E402


def test_the_fixture_is_what_the_generator_makes_today() -> None:
    assert gen.OUT.is_file(), "先跑 tools/make_shop_ink_vectors.py"
    assert gen.OUT.read_text(encoding="utf-8") == gen.dumps(gen.build())


def test_the_expected_outputs_hold_together() -> None:
    data = json.loads(gen.OUT.read_text(encoding="utf-8"))
    assert data["version"] == gen.VERSION and data["scale"] == 10
    long_ones = 0
    for case in data["prepare"]:
        parts = case["out"]
        for part in parts:
            assert len(part) % 2 == 0 and 1 <= len(part) // 2 <= case["max_points"]      # 只有一个点的是一个墨点
        for a, b in zip(parts, parts[1:]):
            assert a[-2:] == b[:2]
        long_ones += len(parts) > 1
    assert long_ones >= 4                      # 至少有几条真的断了笔
    for case in data["stages"]:
        assert len(case["simplified"]) <= len(case["thinned"]) <= len(case["quantized"])
    assert data["fold"]["ticks"] == [["r1", "钢化", "a6"], ["r2", "磨边", "a4"]]
    assert data["fold"]["strokes"] == {"p1": ["s2"], "p2": ["s3"]}
