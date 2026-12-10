"""中空那一行同一样不写两遍（2026-12-03 比对组组12）：原件抬头「结构胶，银铝条」，模型写了「中空：银铝条，…」，
锦绣前程那条「原件没写铝条就补折弯铝条」的认法词里没有「银」字，又补了一格，印成「中空：银铝条，折弯铝条」。
现在铝条那一格已经写着带说法的一格就不补（`program._slot_written`）；只写了名字的「铝条」照旧换成本厂写法，没写的照旧补。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_a_coloured_spacer_already_written_is_not_topped_up_with_the_factory_default():
    from bll.rules import program

    rules = [("30", "when_missing", {"detect": ["暖边", "间隔条", "铝框", "折弯"], "mode": "fill", "name": "铝条",
                                     "value": "折弯铝条", "when": "insulated"})]
    items = [{"product_config": "12mm钢化+12A+12mm钢化"}]
    got = program.apply(rules, "精磨四边。\n中空：银铝条，黑色结构胶；", "结构胶，银铝条", items, "contract")
    assert "折弯铝条" not in got.requirements and "银铝条" in got.requirements
    # 只写了名字的「铝条」照旧换成本厂写法；没写的照旧补
    got = program.apply(rules, "精磨四边。\n中空：铝条，黑色结构胶；", "", items, "contract")
    assert "折弯铝条" in got.requirements
    got = program.apply(rules, "精磨四边。", "", items, "contract")
    assert "中空：折弯铝条" in got.requirements
