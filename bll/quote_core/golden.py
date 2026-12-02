"""金标准用例：同一组输入，电脑版与销售服务端各算一遍，逐分相同（2026-10-21）。

用例在同目录 `golden_cases.json`，全是编出来的数（真实客户单据不进 git；拿真单据对账的那一份是
`tests/test_pricing_gold_shandong.py`，样例不在本机时跳过）。两边的测试都只调 `check_all()`：
返回对不上的那几句，空列表就是全对。

改了算法让某个用例的数变了：先想清楚是不是该变（铁律 1：算法改动要有理由），该变就改用例的期望值、
把 `version.CORE_VERSION` 加一，两边一起同步。

纯标准库。
"""

from __future__ import annotations

import datetime as _dt
import json
from decimal import Decimal
from pathlib import Path

from .build import build_ledger
from .model import QuoteItem, QuoteParams, Tables
from .num import D
from .version import CORE_VERSION

CASES_FILE = Path(__file__).with_name("golden_cases.json")


def _item(d: dict) -> QuoteItem:
    return QuoteItem.from_dict(d)


def _params(d: dict | None) -> QuoteParams:
    d = dict(d or {})
    for k in ("area_step_m2", "min_area_m2", "start_price", "max_discount_percent", "discount"):
        if d.get(k) is not None:
            d[k] = D(d[k])
    return QuoteParams(**d)


def run_case(case: dict):
    t = case.get("tables") or {}
    tables = Tables(book=t.get("book"), items=t.get("items") or [], rules=t.get("rules") or [],
                    cost_cells=t.get("cost_cells"), cost_params=t.get("cost_params"))
    items = [_item(i) for i in case.get("items") or []]
    today = _dt.date.fromisoformat(case["today"]) if case.get("today") else None   # 判生效日期用（2026-12-02）
    ledger, _steps = build_ledger(items, tables, _params(case.get("params")), overrides=case.get("overrides"),
                                  today=today)
    return ledger


def check_case(case: dict) -> list[str]:
    name = case.get("name") or "未命名"
    ledger = run_case(case)
    exp = case.get("expect") or {}
    bad: list[str] = []
    want_total = exp.get("total")
    got_total = ledger.total
    if (None if want_total is None else Decimal(want_total)) != got_total:
        bad.append(f"{name}：总报价应为 {want_total}，算出 {got_total}")
    for key, want in (exp.get("nodes") or {}).items():
        node = ledger.nodes.get(key)
        got = None if node is None else node.display()
        if (None if want is None else Decimal(want)) != got:
            bad.append(f"{name}：{key} 应为 {want}，算出 {got}")
    for key, want in (exp.get("missing") or {}).items():
        node = ledger.nodes.get(key)
        got = "" if node is None else node.missing
        if want not in got:
            bad.append(f"{name}：{key} 缺什么应含「{want}」，实际「{got}」")
    for key, want in (exp.get("residual") or {}).items():
        node = ledger.nodes.get(key)
        got = None if node is None else node.residual
        if (None if want is None else Decimal(want)) != got:
            bad.append(f"{name}：{key} 尾差应为 {want}，算出 {got}")
    return bad


def load_cases(path: Path | None = None) -> dict:
    return json.loads((path or CASES_FILE).read_text(encoding="utf-8"))


def check_all(path: Path | None = None) -> list[str]:
    """跑全部用例。用例文件写的算法版本和这份代码对不上，也算一条。"""
    data = load_cases(path)
    bad: list[str] = []
    if str(data.get("core_version")) != CORE_VERSION:
        bad.append(f"用例是按算法版本 {data.get('core_version')} 写的，这份代码是 {CORE_VERSION}")
    for case in data.get("cases") or []:
        bad += check_case(case)
    return bad
