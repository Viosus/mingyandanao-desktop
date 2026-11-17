# -*- coding: utf-8 -*-
"""订单号形态按公司下发（2026-11-16，明之言对客演示准备：明之言有自己的订单号前缀 MY，不能每台电脑手改 app.yaml）。

钉住的口径：
- 本厂资料（company.yaml，按公司下发）的 `order_no_pattern` 压过本机 app.yaml；写坏 / 没写照旧 app.yaml → 缺省 JX；
- 缺省形态的报错逐字不变（手机销售仓 `test_erpf_parity` 对拍的就是这一句）；改了形态不再拿 JX 举例，
  举例用 `order_no_example`，没写就不举——与手机销售仓 `erpf_text.order_no_problem` 逐字一样；
- 下发校验认这两格是文字。
"""

from __future__ import annotations

from bll.auth.company_provision import validate_company_yaml
from bll.store import order_ops


def _company(monkeypatch, **values):
    monkeypatch.setattr(order_ops, "_company_value", lambda key: values.get(key, ""))


def test_default_stays_jx_with_the_same_wording(monkeypatch):
    _company(monkeypatch)
    monkeypatch.setattr(order_ops, "_app_pattern", lambda: "")
    assert order_ops.order_no_pattern().pattern == r"^JX\d{9}$"
    assert order_ops.order_no_problem("MY260801004") == \
        "「MY260801004」不是订单号的形态（要像 JX260801004 这样：JX 后面 9 位数字）。"


def test_company_pattern_wins_over_app_yaml(monkeypatch):
    _company(monkeypatch, order_no_pattern=r"^MY\d{9}$", order_no_example="MY260801004")
    monkeypatch.setattr(order_ops, "_app_pattern", lambda: r"^JX\d{9}$")
    assert order_ops.is_order_no("my260801004") and order_ops.normalize_order_no(" my2608 01004 ") == "MY260801004"
    assert order_ops.order_no_problem("MY260801004") == ""
    assert order_ops.order_no_problem("JX260801004") == "「JX260801004」不是订单号的形态（要像 MY260801004 这样）。"
    _company(monkeypatch, order_no_pattern=r"^MY\d{9}$")
    assert order_ops.order_no_problem("JX1") == "「JX1」不是订单号的形态。", "没写例子就不举，绝不拿别家的号举例"


def test_broken_company_pattern_falls_back(monkeypatch):
    _company(monkeypatch, order_no_pattern="^MY[")
    monkeypatch.setattr(order_ops, "_app_pattern", lambda: r"^HT\d{4}$")
    assert order_ops.order_no_pattern().pattern == r"^HT\d{4}$"


def test_provisioned_company_yaml_accepts_the_two_keys():
    ok, why = validate_company_yaml('server_id: "mzy"\nname: "上海明之言玻璃技术有限公司"\n'
                                    'order_no_pattern: "^MY\\\\d{9}$"\norder_no_example: "MY260801004"\n')
    assert ok is not None and why == "" and ok["order_no_pattern"] == r"^MY\d{9}$"
    bad, why = validate_company_yaml('name: "x"\norder_no_pattern: [1]\n')
    assert bad is None and "order_no_pattern" in why
