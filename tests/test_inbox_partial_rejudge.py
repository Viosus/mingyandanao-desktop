# -*- coding: utf-8 -*-
"""只补判没判出来的那几种；文件名、整行尺寸不算产品（2026-10-22 用户：「可以有自动重判，但不是全盘重判，只重判没判出来的
可以嘛？关于文件名当成产品这种事情，能修就修。」）。

起因（真库只读查过）：新华强那单存着的判断是「最长边 6809 超过 9000」判的外协，比大小那道闸门之后理由删光、只剩一句没有理由的
「判断不了」；西安 miumiu 那单模型把文件名「西安miumiu.pdf」与整行「FX-39:2447*3334*15mm=1件」交成了产品明细。
- 产品名：`products.product_name`（文件名回空、整行尺寸只留规格）；
- 「没判出来」= 现在有、存着的判断里没有的，或「判断不了」却一句模型给的理由都没有的（`capability_ai.unsettled_names`）；
- 只拿这几种问一次模型（`InboxWorker._capability_partial`），并进存着的那一份（`merge_partial`），每种只补一次（`retried`）。
全程假模型、临时库。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.inbox import capability_ai as cai  # noqa: E402
from bll.inbox import products as pm  # noqa: E402
from bll.inbox.capability import OK, OUTSOURCE, UNKNOWN  # noqa: E402
from tests.test_inbox_capability_ai import (  # noqa: E402
    _ANSWER, _board_round, _evaluate, _install, _order, _pages,
)
from tests.every_row import every_row


# ---------------------------------------------------------------- 产品名

@every_row("value, file_name, want", [
    ("西安miumiu.pdf", "西安miumiu.pdf", ""),
    ("西安miumiu", "西安miumiu.pdf", ""),                 # 正是这份文件的名字（去掉后缀）
    ("下单资料-青岛沐鑫家居9.16.PDF", "别的.pdf", ""),       # 带文件后缀的一律不算
    ("报价单.xlsx", "", ""),
    ("FX-39:2447*3334*15mm=1件", "x.pdf", "15mm"),
    ("926*3332*15mm=2件", "x.pdf", "15mm"),
    ("6钢+12A+6钢", "x.pdf", "6钢+12A+6钢"),
    ("12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)", "x.pdf", "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)"),
    ("", "x.pdf", ""),
])
def test_product_name(value, file_name, want) -> None:
    assert pm.product_name(value, file_name) == want


def test_the_file_name_never_becomes_a_product() -> None:
    items = [{"key": pm.PRODUCT_KEY, "value": "西安miumiu.pdf", "quote": "西安miumiu.pdf"},
             {"key": pm.PRODUCT_KEY, "value": "FX-39:2447*3334*15mm=1件", "quote": "FX-39:2447*3334*15mm=1件"},
             {"key": pm.PRODUCT_KEY, "value": "8钢化", "quote": "8钢化"}]
    names = [p.name for p in pm.from_items(items, source="《西安miumiu.pdf》", file_name="西安miumiu.pdf")]
    assert names == ["15mm", "8钢化"]


# ---------------------------------------------------------------- 哪几种没判出来

def _rec(*products, **kw) -> dict:
    base = {"ok": True, "products": list(products)}
    base.update(kw)
    return base


def _p(name, verdict, *reasons) -> dict:
    return {"product": name, "verdict": verdict,
            "reasons": [{"verdict": v, "why": w, "quote": q} for v, w, q in reasons]}


def test_unsettled_are_the_missing_and_the_reasonless_unknowns() -> None:
    record = _rec(
        _p("6钢+12A+6钢", OUTSOURCE, (OUTSOURCE, "最长边 4000 超过 3600", "宽不超过 3600")),
        _p("8钢化", UNKNOWN, (UNKNOWN, "AI 没判这一种", "")),                    # 程序补的那一句：没判出来
        _p("10钢化", UNKNOWN, (UNKNOWN, "本厂资料里没写 10 毫米的原片", "")),     # 模型自己说的：判出来了
        _p("旧名字", OK, (OK, "能做", "长 400～22000")),
    )
    names = ["6钢+12A+6钢", "8钢化", "10钢化", "5钢化"]
    assert cai.unsettled_names(record, names) == ["8钢化", "5钢化"]
    # 补过一次的不再补；没判成的那一份（ok 为假）、知识库里没有的那一份不看
    assert cai.unsettled_names(dict(record, retried=["8钢化"]), names) == ["5钢化"]
    assert cai.unsettled_names(dict(record, ok=False), names) == []
    assert cai.unsettled_names(dict(record, no_knowledge=True), names) == []
    assert cai.unsettled_names(None, names) == []


def test_a_reason_that_compares_backwards_leaves_the_product_unsettled() -> None:
    """新华强那单的样子：唯一一条理由比大小说反了，删掉之后什么都不剩。"""
    record = _rec(_p("15mm", OUTSOURCE, (OUTSOURCE, "最长边6809超过双室钢化炉限制", "双室不超过 9000")))
    assert cai.unsettled_names(record, ["15mm"], sizes=[6809, 2000]) == ["15mm"]
    assert cai.unsettled_names(record, ["15mm"]) == []          # 不给尺寸就不核比大小（同 verdict_of）


def test_merge_partial_replaces_only_what_was_judged_again() -> None:
    record = _rec(_p("a", OUTSOURCE, (OUTSOURCE, "x", "y")), _p("b", UNKNOWN, (UNKNOWN, "AI 没判这一种", "")),
                  dropped=["d1"], pages=["P1"])
    got = {"ok": True, "products": [_p("b", OK, (OK, "能做", "长 400～22000")), _p("c", OK, (OK, "能做", "q"))],
           "dropped": ["d2"], "pages": ["P1", "P2"]}
    out = cai.merge_partial(record, got, ["b", "c"])
    assert [p["product"] for p in out["products"]] == ["a", "b", "c"]
    assert out["products"][0] == record["products"][0] and out["products"][1]["verdict"] == OK
    assert out["dropped"] == ["d1", "d2"] and out["pages"] == ["P1", "P2"]
    assert out["retried"] == ["b", "c"]
    # 这一问没成（没按格式回答）：判断一个字不动，只记下补过
    failed = cai.merge_partial(record, {"ok": False}, ["b"])
    assert failed["products"] == record["products"] and failed["retried"] == ["b"]


def test_the_verdict_shows_only_the_products_the_order_has_now() -> None:
    record = _rec(_p("西安miumiu.pdf", OUTSOURCE, (OUTSOURCE, "x", "y")),
                  _p("8钢化", OK, (OK, "能做", "长 400～22000")))
    v = cai.verdict_of(record, names=["8钢化", "15mm"])
    shown = {g.config: g.status for g in v.groups}
    assert shown == {"8钢化": OK, "15mm": UNKNOWN}             # 文件名那一种不摆，新名字那一种等补判
    assert "西安miumiu.pdf" not in v.summary


def test_needs_judging_looks_at_the_unsettled_only_when_names_are_given() -> None:
    record = _rec(_p("8钢化", OK, (OK, "能做", "q")), files=[])
    data = type("D", (), {"files": []})()
    assert not cai.needs_judging(record, data, has_products=True)
    assert cai.needs_judging(record, data, has_products=True, names=["8钢化", "10钢化"])
    assert not cai.needs_judging(dict(record, retried=["10钢化"]), data, has_products=True, names=["8钢化", "10钢化"])


# ---------------------------------------------------------------- 后台那一轮

def _products_part(prompt: str) -> str:
    """交给模型的那一段里「这一单的产品」那一节（后面加工要求的原句照旧整段带着，不按产品挑）。"""
    part = prompt.split("【这一单的产品】", 1)[1]
    return part.split("\n【", 1)[0]

def test_the_background_asks_again_only_for_the_one_that_was_skipped(tmp_path, monkeypatch) -> None:
    skipped = {"products": [p for p in _ANSWER["products"] if p["product"] != "8钢化"]}
    fake = _install(monkeypatch, skipped)
    conn, oid = _order(tmp_path)
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 1
    res = _evaluate(conn, oid)
    assert res.capability_pending                                # 「8钢化」模型没判：等补判
    fake.answer = {"products": [p for p in _ANSWER["products"] if p["product"] == "8钢化"]}
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 2
    part = _products_part(fake.prompts[-1])
    assert "8钢化" in part and "6钢+12A+6钢" not in part
    record = cai.stored_for(conn, oid)
    assert {p["product"]: p["verdict"] for p in record["products"]} == {"6钢+12A+6钢": OUTSOURCE, "8钢化": OK}
    res = _evaluate(conn, oid)
    assert not res.capability_pending and res.capability.chip == "外协 1 种"
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 2                                # 补齐了：不再问


def test_a_backwards_reason_stored_earlier_is_asked_again_once(tmp_path, monkeypatch) -> None:
    """存着的判断里一种产品的理由比大小说反了（闸门之前存的）：只拿这一种再问一次，问完还没判出来也不再问。"""
    wrong = {"products": [
        {"product": "6钢+12A+6钢", "verdict": "外协",
         "reasons": [{"why": "最长边4000超过22000", "quote": "长 400～22000"}]},
        _ANSWER["products"][1]]}
    fake = _install(monkeypatch, wrong)
    conn, oid = _order(tmp_path)
    real = cai.false_comparison
    monkeypatch.setattr(cai, "false_comparison", lambda *a, **k: False)      # 照闸门之前那样存下来
    _board_round(conn, oid, monkeypatch, _pages())
    monkeypatch.setattr(cai, "false_comparison", real)
    fake = _install(monkeypatch, {"products": []})                           # 这一回模型什么都没交
    res = _evaluate(conn, oid)
    assert res.capability_pending
    _board_round(conn, oid, monkeypatch, _pages())
    part = _products_part(fake.prompts[-1])
    assert len(fake.prompts) == 1 and "6钢+12A+6钢" in part and "8钢化" not in part
    assert not _evaluate(conn, oid).capability_pending
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 1
