"""合议（2026-10-24，`bll/formats/twice_vote.py`）：跑两遍不一样的格，两个模型各看一次对方的答案再挑一次。

用户：「为什么kimi和千问不是合作关系？两次跑完应该两者需要统一意见。」两边挑的一样、依据（逐字抄的一段原文）
程序核得上才用；两边都说原文没有就空着、不摆下拉；别的照旧问人。
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("openpyxl")

SRC = "天津市华晶玻璃有限公司\n玻璃 1620×6810= 7块\n单价180元/平方米，含税含运送至天津\n肖文：好的，明天定"


def _res():
    from bll.formats import twice

    a = {"customer": "肖文", "delivery_mode": "代办运输",
         "items": [{"glass_no": "", "height_mm": 6810, "width_mm": 1620, "qty": 7, "unit_price": 180}]}
    b = {"customer": None, "delivery_mode": None,
         "items": [{"glass_no": "", "height_mm": 1620, "width_mm": 6810, "qty": 7, "unit_price": 180}]}
    return twice.compare(a, b, header={"customer": "需方", "delivery_mode": "提货方式"}, source_text=SRC)


def _answers(**by_qid):
    return {"answers": [{"id": q, "选": pick, "依据": quote} for q, (pick, quote) in by_qid.items()]}


def _fake(monkeypatch, first: dict | None, second: dict | None) -> list:
    """主线程那一边回 `first`，`twice` 打头的线程那一边回 `second`（None = 那一边出错）。回发出去的提示词。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult, LlmError

    sent: list = []
    lock = threading.Lock()

    def fake(messages, **kw):
        other = threading.current_thread().name.startswith("twice")
        with lock:
            sent.append((other, messages[0]["content"]))
        got = second if other else first
        if got is None:
            raise LlmError("连不上模型服务")
        return ChatResult(content=json.dumps(got, ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake)
    return sent


def test_both_sides_agreeing_with_a_quote_settle_the_cell(monkeypatch):
    from bll.formats import twice, twice_vote

    res = _res()
    assert [c.path for c in res.cells] == ["customer", "delivery_mode", "items.0.size"]
    reply = _answers(q1=("空着", ""), q2=("代办运输", "含税含运送至天津"), q3=("1620×6810", "玻璃 1620×6810= 7块"))
    sent = _fake(monkeypatch, reply, reply)
    rep = twice_vote.run(res, source_a=SRC, kind_zh="加工承揽合同")
    assert rep.agreed == ["delivery_mode", "items.0.size"] and rep.blanked == ["customer"]
    took = {c.path: (c.take, c.agreed_blank) for c in res.cells}
    assert took == {"customer": (None, True), "delivery_mode": ("代办运输", False), "items.0.size": ("1620×6810", False)}
    assert res.receipt()["合议"]["定了的格"] == ["delivery_mode", "items.0.size"]
    # 候选：第一个模型那边按第一遍、第二遍的先后，第二个模型那边倒过来（「空着」恒在最后）
    mine = [t for other, t in sent if not other][0]
    theirs = [t for other, t in sent if other][0]
    assert "候选：6810×1620 / 1620×6810" in mine and "候选：1620×6810 / 6810×1620" in theirs
    assert "q1｜需方｜候选：肖文 / 空着" in mine and "q1｜需方｜候选：肖文 / 空着" in theirs
    # 先写理由再选（只让它挑一个时，两个模型都挑排在第一的那个）
    assert "先在「理由」里用一两句写清" in mine and '"理由":"…","依据":"…","选":"…"' in mine
    # 落到确认窗：定了的不问；两边都说原文没有的空白原版上的那一格不摆下拉
    obj = {"customer": "肖文", "delivery_mode": "代办运输",
           "items": [{"glass_no": "", "height_mm": 6810, "width_mm": 1620, "qty": 7}]}
    twice.settle(obj, res)
    assert obj["customer"] is None and obj["delivery_mode"] == "代办运输"
    assert (obj["items"][0]["height_mm"], obj["items"][0]["width_mm"]) == (1620.0, 6810.0)
    twice.asks_after_build(res, {"items": obj["items"]}, {}, ["customer"])
    assert res.asks == [] and res.choices == {}, "空白原版上的那一格照问（`_plan_asks` 问空着的空），只是不摆「肖文」"
    assert "customer" in res.protected(), "空着的那一格复查照样改不回"


def test_both_sides_saying_blank_still_asks_a_cell_that_is_not_on_the_template(monkeypatch):
    """两边都说原文没有，不在空白原版上的格（提货方式）照旧问、照旧摆：不问就是悄悄丢掉一遍写了的值。"""
    from bll.formats import twice, twice_vote

    res = _res()
    reply = _answers(q1=("空着", ""), q2=("空着", ""), q3=("定不了", ""))
    _fake(monkeypatch, reply, reply)
    rep = twice_vote.run(res, source_a=SRC)
    assert rep.blanked == ["customer", "delivery_mode"] and rep.agreed == []
    obj = {"customer": "肖文", "delivery_mode": "代办运输", "items": [{"glass_no": "", "height_mm": 6810, "width_mm": 1620}]}
    twice.settle(obj, res)
    twice.asks_after_build(res, {"items": obj["items"]}, {}, ["customer"])
    assert ("twice:delivery_mode", "提货方式") in res.asks
    assert res.choices["twice:delivery_mode"] == ["代办运输"] and "customer" not in res.choices


def test_a_disagreement_or_a_missing_answer_still_goes_to_the_person(monkeypatch):
    from bll.formats import twice_vote

    res = _res()
    a = _answers(q1=("肖文", "肖文：好的，明天定"), q2=("代办运输", "含税含运送至天津"), q3=("1620×6810", "1620×6810"))
    b = _answers(q1=("空着", ""), q2=("定不了", ""))
    _fake(monkeypatch, a, b)
    rep = twice_vote.run(res, source_a=SRC)
    assert rep.agreed == [] and rep.blanked == []
    assert rep.split == 1 and rep.unsure == 2
    assert all(c.take is None and not c.agreed_blank for c in res.cells)


def test_quotes_are_checked_against_the_original(monkeypatch):
    from bll.formats import twice_vote

    res = _res()
    bad = _answers(q1=("肖文", "肖文是需方"),                     # 原文里没有这一句
                   q2=("代办运输", "天津市华晶玻璃有限公司"),         # 这一句没说送货
                   q3=("1620×6810", "单价180元/平方米"))            # 两个数不在这一段里
    _fake(monkeypatch, bad, bad)
    rep = twice_vote.run(res, source_a=SRC)
    assert rep.unverified == 3 and rep.agreed == []
    mode = twice_vote.Question("q2", res.cells[1], ["代办运输", "空着"])
    assert twice_vote._match("乙方送货", mode) == "代办运输" and twice_vote._match("空着", mode) == "空着"   # noqa: SLF001
    q = twice_vote.Question("q1", res.cells[2], ["1620×6810", "6810×1620"])
    assert twice_vote.verified(q, "1620×6810", "玻璃 1620 × 6810 = 7块", [SRC]), "空白不同也认"
    assert not twice_vote.verified(q, "1620×6810", "玻璃 " + "很长" * 120, [SRC + "很长" * 120]), "太长的不算一段"


def test_the_other_copy_of_an_image_counts_as_the_original_too(monkeypatch):
    """图片两遍各抄一份：依据在哪一份里找得到都算（地址里「潞」「漷」这种认字不一样的）。"""
    from bll.formats import twice, twice_vote

    src_a = "需方地址：北京市通州区南区潞兴三街1号"
    src_b = "需方地址：北京市通州区南区漷兴三街1号"
    res = twice.compare({"customer_address": "北京市通州区南区潞兴三街1号"},
                        {"customer_address": "北京市通州区南区漷兴三街1号"},
                        header={"customer_address": "地址"}, source_text=src_a + "\n" + src_b, items=False)
    reply = _answers(q1=("北京市通州区南区漷兴三街1号", "北京市通州区南区漷兴三街1号"))
    sent = _fake(monkeypatch, reply, reply)
    rep = twice_vote.run(res, source_a=src_a, source_b=src_b)
    assert rep.agreed == ["customer_address"] and res.cells[0].take == "北京市通州区南区漷兴三街1号"
    assert "另一次从图上抄的字" in sent[0][1]


def test_one_side_failing_or_the_switch_off_changes_nothing(monkeypatch):
    from bll.formats import twice_vote

    res = _res()
    reply = _answers(q1=("空着", ""))
    _fake(monkeypatch, reply, None)
    rep = twice_vote.run(res, source_a=SRC)
    assert rep.calls_failed == 1 and rep.agreed == [] and rep.blanked == []
    res = _res()
    sent = _fake(monkeypatch, reply, reply)
    rep = twice_vote.run(res, source_a=SRC, cfg={"twice": {"vote": False}})
    assert not rep.ran and sent == [] and res.vote["没跑的原因"] == "合议关着"


def test_cells_already_taken_from_the_original_are_not_asked_again(monkeypatch):
    from bll.formats import twice, twice_vote

    res = twice.compare({"items": [{"glass_no": "A", "qty": "5"}]}, {"items": [{"glass_no": "A", "qty": "4"}]},
                        header={}, source_text="A 5片")
    assert res.cells[0].take == "5"
    sent = _fake(monkeypatch, {}, {})
    rep = twice_vote.run(res, source_a="A 5片")
    assert not rep.ran and sent == []


@pytest.mark.twice_pass
def test_filling_a_form_takes_what_both_sides_settle_on(monkeypatch):
    """填表那一路：两遍数量写得不一样、原文里两个数都有（不然比的时候就直接定了），合议两边都挑 5 → 用 5、不问。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats import any_export, ai_form
    from bll.formats.excel_layouts import load_layout
    from tests.test_format_ai_form import _content, _payload
    from tests.test_twice_pass import _items

    first = _payload()
    second = _payload(items=_items(r1={"qty": "1", "area_m2": None, "amount": None}))
    vote = json.dumps(_answers(q1=("5", "2  7920  3063  5  121.2948")), ensure_ascii=False)
    lock = threading.Lock()
    seen = {"vote": 0}

    def fake(messages, **kw):
        text = messages[0]["content"]
        other = threading.current_thread().name.startswith("twice")
        if text.startswith("两位填单员"):
            with lock:
                seen["vote"] += 1
            return ChatResult(content=vote, finish_reason="stop")
        out = second if other else first
        if kw.get("stream_cb"):
            kw["stream_cb"](out)
        return ChatResult(content=out, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake)
    form = ai_form.fill_doc_form(_content(), "contract")
    assert seen["vote"] == 2
    assert form.data["items"][1]["qty"] == 5 and form.data["total_amount"] == 93395.15
    assert form.twice.asks == [] and form.twice.vote["定了的格"] == ["items.1.qty"]
    asks = any_export._plan_asks(form, load_layout("contract"))           # noqa: SLF001
    assert not [k for k, _l, _v in asks if str(k).startswith("twice:")]
