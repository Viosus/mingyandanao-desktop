# -*- coding: utf-8 -*-
"""比对组「订单组1」（三张图 → 订单，2026-10-21）照出来的三处程序口径。

- 报价写「530不含税」（数后面没写「元」）原先认不出，原文只报了一个价、模型一行单价都没填时程序兜底填不上，三遍单价全空；
- 包装与提货那一行的「送货」原先只要原件哪儿有「送」「运」就收：单子上印着一格空的「送货地址：」、报价写「不含运费」，
  模型写的「送货」7 遍里 7 遍被收下，员工那份写的是「自提」；
- 写法整理摘原句的关键词里没有 3C / CCC / 代码：「白色的3C加代码就行」没摘进去，钢化那一行只写成「打CCC标」。
"""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("text, price", [
    ("8low-e+8夹胶，530不含税。某某", 530.0),
    ("350元一平方出厂", 350.0),
    ("单价530含税含运", 530.0),
    ("孔5元一个，门夹10元一个，165元", 165.0),
])
def test_a_price_without_yuan_is_still_the_glass_price(text, price) -> None:
    from bll.formats.ai_form import flat_glass_price

    got, line = flat_glass_price(text)
    assert got == price and line


@pytest.mark.parametrize("text", ["合计4160不含税", "13%含税", "定金 2000 含税"])
def test_totals_and_tax_rates_are_not_glass_prices(text) -> None:
    from bll.formats.ai_form import flat_glass_price

    assert flat_glass_price(text) == (None, "")


@pytest.mark.parametrize("text, ships", [
    ("送货地址：\n电话：", False),
    ("送货地址：", False),
    ("530不含运费", False),
    ("送货地址：天津西青", True),
    ("送到工地", True),
    ("运至天津", True),
    ("单价含运费", True),
])
def test_an_empty_address_label_or_no_freight_is_not_shipping(text, ships) -> None:
    from bll.formats.wording_pass import _ships_in

    assert _ships_in(text) is ships


def test_the_delivery_check_for_songhuo_uses_the_stricter_reading() -> None:
    from bll.formats.wording_pass import _delivery_checks

    rx, ok = next((rx, ok) for rx, ok in _delivery_checks() if rx.pattern == "送货")
    m = rx.search("裸片，送货。")
    assert not ok(m, "送货地址：\n530不含运费。某某") and ok(m, "送到工地，530元")


def test_ccc_words_are_picked_for_the_requirements_excerpt() -> None:
    from bll.formats import wording_pass

    for word in ("3C", "CCC", "代码"):
        assert word in wording_pass._REQ_WORDS                      # noqa: SLF001
    got = wording_pass._excerpt("白色的3C加代码就行\n今天天气不错", wording_pass._REQ_WORDS,   # noqa: SLF001
                                dict(wording_pass.DEFAULTS))
    assert "3C加代码" in got and "天气" not in got
