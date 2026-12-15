# -*- coding: utf-8 -*-
"""中空那几样「加工要求里写没写」只认写在该写的地方（2026-12-09，发 1.31.0 前的比对组真跑）。

武清（加工图）那一组一遍：模型把图纸技术要求「硅酮耐候密封胶涂黑，余同」原样抄进了加工要求，程序规则「原件没写结构胶，补
黑色结构胶」的认法里有「硅酮」「密封胶」，当成写了结构胶、没补，中空层少了「(结)」（员工那份写着「黑色结构胶」）；另一遍没抄
那一句就补上了。判「写没写」只在 `program._insulating_written` 一处：「中空：」那一行里的一格、开头名字就是它的一行、
说了是哪一种颜色的一行算写了；认法里的说法写在别处的整句里不算。回放库里那一遍录成了一盘（武清 2026-12-09-2139）。
"""
from __future__ import annotations

import pytest

from bll.rules import program
from tests.every_row import every_row

R31 = ("rule:31", "when_missing", {"name": "结构胶", "detect": ["结构胶", "硅酮", "密封胶"], "value": "黑色结构胶",
                                   "mode": "fill", "when": "insulated"})
R30 = ("rule:30", "when_missing", {"name": "铝条", "detect": ["铝条", "暖边", "间隔条"], "value": "折弯铝条",
                                   "mode": "fill", "when": "insulated"})
ITEMS = [{"product_config": "12mm超白Low-e钢化+12Ar+12mm超白钢化+12Ar+12mm超白钢化"}]
SOURCE = ("4、硅酮耐候密封胶涂黑，余同。\n5、附框与玻璃间内侧贴8*10双面贴，外侧注8*16双组分硅酮结构胶。\n"
          "此批玻璃尺寸均为最外围1层尺寸。")


def test_a_copied_sealant_sentence_does_not_count_as_structural_glue() -> None:
    req = ("中空：折弯铝条，充氩气；\n玻璃与双面贴接触面涂黑，余同\n硅酮耐候密封胶涂黑，余同\n成品质量符合国标。")
    got = program.apply([R30, R31], req, SOURCE, ITEMS, "contract")
    lines = got.requirements.splitlines()
    assert "中空：折弯铝条，黑色结构胶，充氩气；" in lines
    assert "硅酮耐候密封胶涂黑，余同" in lines                      # 抄来的那一句不归这条规则管，一个字不动


def test_both_ways_the_model_answered_end_up_the_same() -> None:
    copied = program.apply([R30, R31], "中空：折弯铝条，充氩气；\n硅酮耐候密封胶涂黑，余同", SOURCE, ITEMS, "contract")
    plain = program.apply([R30, R31], "中空：折弯铝条，充氩气；", SOURCE, ITEMS, "contract")
    assert [ln for ln in copied.requirements.splitlines() if ln.startswith("中空")] \
        == [ln for ln in plain.requirements.splitlines() if ln.startswith("中空")] \
        == ["中空：折弯铝条，黑色结构胶，充氩气；"]


@every_row("req", [
    "中空：折弯铝条，灰色硅酮胶，充氩气；",          # 中空那一行里写着
    "中空：折弯铝条，充氩气；\n结构胶：灰色结构胶；",  # 开头名字就是它
    "中空：折弯铝条，充氩气；\n用灰色结构胶",          # 哪一行写着名字本身
])
def test_glue_written_where_it_belongs_is_left_alone(req) -> None:
    got = program.apply([R31], req, SOURCE, ITEMS, "contract")
    assert "黑色结构胶" not in got.requirements


def test_the_judgment_itself() -> None:
    params = R31[2]
    assert not program._insulating_written(params, "中空：折弯铝条；\n硅酮耐候密封胶涂黑，余同")      # noqa: SLF001
    assert program._insulating_written(params, "中空：折弯铝条，硅酮胶；")                            # noqa: SLF001
    assert program._insulating_written(params, "密封胶：灰色；")                                       # noqa: SLF001
    assert not program._insulating_written(params, "外侧注双组分硅酮结构胶")                           # noqa: SLF001
    assert program._insulating_written(params, "结构胶灰色")                                           # noqa: SLF001
    assert not program._insulating_written(params, "")                                                # noqa: SLF001
