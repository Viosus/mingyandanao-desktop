"""底单上的手写记号说明了分组、填表那一步却照底单上印的分组抄了：程序认出来、单拎出来让模型只改这一处（2026-10-17）。

见 `bll/formats/mark_regroup.py` 文件头。全是合成样本（编号、尺寸、单价都是编的），真实客户单据不进 git。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE = "\n".join([
    "客户名称：某某玻璃制品有限公司",
    "某某玻璃 2026年10月5日 23:38",
    "画三角是15厘，其余是10厘",
    "@某某 客户刚确定好，再给改一下单子",
    "订货明细",
    "产品名称：15mm超白钢化",
    "1|A-01|2400|3100|1（打勾）|7.4400|130.00|967.20|",
    "2|A-02|2400（画了实心三角）|6500|1（打勾）|15.6000|170.00|2652.00|",
    "3|A-03|2400|5300|1（打勾）|12.7200|170.00|2162.40|",
    "产品名称：10mm超白钢化",
    "4|B-01|800|3400|1|2.7200|80.00|217.60|",
    "报价：15超白钢化4米以内130元一平方，4-7米170元一平方。10超白钢化4米以内80元一平方，6-7米130元一平方",
]) + "\n"

QUOTE = [{"product_config": "15mm超白钢化", "tiers": [{"tier": "4米以内", "unit_price": "130"},
                                                      {"tier": "4-7米", "unit_price": "170"}]},
         {"product_config": "10mm超白钢化", "tiers": [{"tier": "4米以内", "unit_price": "80"},
                                                      {"tier": "6-7米", "unit_price": "130"}]}]


def _items():
    rows = [("15mm超白钢化", "A-01", "2400", "3100", "7.4400", "130.00"),
            ("15mm超白钢化", "A-02", "2400", "6500", "15.6000", "170.00"),
            ("15mm超白钢化", "A-03", "2400", "5300", "12.7200", "170.00"),
            ("10mm超白钢化", "B-01", "800", "3400", "2.7200", "80.00")]
    return [{"product_config": p, "glass_no": g, "height_mm": h, "width_mm": w, "qty": "1",
             "area_m2": a, "unit_price": u, "amount": None} for p, g, h, w, a, u in rows]


def _reply(rows, quote=None) -> str:
    return json.dumps({"quote": QUOTE if quote is None else quote,
                       "rows": [{"no": i + 1, "glass_no": g, "product_config": p} for i, (g, p) in enumerate(rows)]},
                      ensure_ascii=False)


GOOD = [("A-01", "10mm超白钢化"), ("A-02", "15mm超白钢化"), ("A-03", "10mm超白钢化"), ("B-01", "10mm超白钢化")]


def _fake(payload: str, seen: list):
    from bll.ai.llm_client import ChatResult

    def chat(messages, **kw):
        seen.append(messages[0]["content"])
        return ChatResult(content=payload, finish_reason="stop")
    return chat


def test_the_explanation_is_read_and_only_glass_kinds_count() -> None:
    from bll.formats.mark_regroup import explain

    found = explain(SOURCE)
    assert found is not None
    assert (found.core, found.marked, found.others) == ("三角", "15厘", "10厘")
    assert explain("画了圈的改成夹胶，其他的是钢化").core == "圈"
    # 「画叉的不要了，其余照做」说的不是玻璃的种类，不归这一步管
    assert explain("画叉的不要了，其余照做") is None
    assert explain("画三角是10厘，其余是10厘") is None            # 两种一样，没得分
    assert explain("图纸不变，就是厚度有变") is None


def test_marked_rows_come_from_the_copied_marks_and_short_numbers_are_not_trusted() -> None:
    from bll.formats.mark_regroup import marked_rows

    assert marked_rows(_items(), SOURCE, "三角") == {1}
    # 「（打勾）」不是三角
    assert marked_rows(_items(), SOURCE, "勾") == {0, 1, 2}
    # 格子里抄进了记号的那一行也算
    items = _items()
    items[3]["height_mm"] = "800（画了三角）"
    assert marked_rows(items, SOURCE, "三角") == {1, 3}
    # 编号是「1」「12」这种认不准是哪一行的：宁可不改，不要改错行
    items = _items()
    items[0]["glass_no"] = "12"
    assert marked_rows(items, SOURCE, "三角") is None


def test_nothing_is_asked_when_the_grouping_already_follows_the_marks() -> None:
    from bll.formats import mark_regroup

    items = _items()
    for row in items:
        row["product_config"] = "15mm超白钢化" if row["glass_no"] == "A-02" else "10mm超白钢化"
    seen: list = []
    obj, res = mark_regroup.run({"items": items}, source_text=SOURCE, chat_fn=_fake(_reply(GOOD), seen))
    assert not seen and not res.ran and obj["items"] == items
    assert res.why == "填出来的分组已经照记号分了"
    # 原文里没有说明的一样不问
    obj, res = mark_regroup.run({"items": _items()}, source_text=SOURCE.replace("画三角是15厘，其余是10厘", ""),
                                chat_fn=_fake(_reply(GOOD), seen))
    assert not seen and not res.ran


def test_the_rows_are_regrouped_priced_by_the_program_and_gathered() -> None:
    from bll.formats import mark_regroup

    seen: list = []
    obj, res = mark_regroup.run({"items": _items(), "customer": "某某"}, source_text=SOURCE,
                                rules_text="规则1【改过的单子】按记号重新分组",
                                chat_fn=_fake(_reply(GOOD), seen))
    assert res.ran and res.done and res.marked == ["A-02"] and res.no_price == ["A-03"]
    prompt = seen[0]
    assert "画三角是15厘，其余是10厘" in prompt and "2 | A-02 | 2400 | 6500 | 1 | 有 | 15mm超白钢化" in prompt
    assert "15mm超白钢化、10mm超白钢化" in prompt and "按记号重新分组" in prompt and SOURCE.strip() in prompt
    got = [(r["glass_no"], r["product_config"], r["unit_price"], r["amount"]) for r in obj["items"]]
    # 换了种类的两行按 10mm 那一种的报价由程序落档：A-01 最长边 3100 在「4米以内」→ 80；A-03 最长边 5300
    # 落在「4米以内」与「6-7米」中间的空档：单价空着问人（2026-12-04 用户拍板，原先取上面那一档 130）。
    # 种类没换的两行单价照底单。
    # 同一种产品挨在一起：先「其余」那一种（改完之后第一行就是它）、再带记号的；组内照原来的先后
    assert got == [("A-01", "10mm超白钢化", "80", None), ("A-03", "10mm超白钢化", None, None),
                   ("B-01", "10mm超白钢化", "80.00", None), ("A-02", "15mm超白钢化", "170.00", None)]
    assert obj["customer"] == "某某"
    assert res.flags == ["按底单上的记号重新分了组：带记号的 1 行是「15mm超白钢化」、其余 3 行是「10mm超白钢化」。",
                         "这几行换了种类，原文的报价里取不出单价，空着：A-03。"]


def test_tiers_are_picked_by_the_program_from_the_longest_edge() -> None:
    from bll.formats.mark_regroup import price_for, tier_bounds

    assert tier_bounds("4米以内") == (0.0, 4000.0)
    assert tier_bounds("4-7米") == (4000.0, 7000.0)
    assert tier_bounds("6～7米") == (6000.0, 7000.0)
    assert tier_bounds("7米以上") == (7000.0, float("inf"))
    assert tier_bounds("出厂价") is None and tier_bounds(None) is None
    tiers = [(0.0, 4000.0, "80"), (6000.0, 7000.0, "130")]
    assert price_for(tiers, 3548) == "80" and price_for(tiers, 4000) == "80"
    assert price_for(tiers, 6500) == "130" and price_for(tiers, 7000.5) == "130", "档边上差一毫米以内也算"
    # 2026-12-04 用户「所有对不上的不确定的都要问人」：空档、比最高一档长一点都不替人取档（原先空档取上面那一档、
    # 比最高一档长出 5% 以内照最高那一档——员工把 7013、7079 毫米的两片照「4-7米」算），单价空着问人
    assert price_for(tiers, 5342) is None
    assert price_for(tiers, 7079) is None and price_for(tiers, 7500) is None
    assert price_for([(4000.0, 7000.0, "170")], 3000) is None     # 比最低一档还短：报价没报到
    assert price_for([(0.0, float("inf"), "180")], 9000) == "180"  # 不分档的一个价
    assert price_for(tiers, None) is None and price_for([], 3000) is None


def test_the_quote_is_checked_before_it_is_used() -> None:
    from bll.formats.mark_regroup import product_names, read_quote

    names = product_names(_items(), SOURCE)
    got = read_quote({"quote": QUOTE}, names, SOURCE)
    assert got == {"15mm超白钢化": [(0.0, 4000.0, "130"), (4000.0, 7000.0, "170")],
                   "10mm超白钢化": [(0.0, 4000.0, "80"), (6000.0, 7000.0, "130")]}
    bad = [{"product_config": "10mm超白钢化", "tiers": [{"tier": "4米以内", "unit_price": "88"}]},   # 88 原文里没有
           {"product_config": "15mm超白钢化", "tiers": [{"tier": "小片", "unit_price": "130"},       # 分档认不出
                                                       {"tier": "4-7米", "unit_price": "170"}]},
           {"product_config": "12mm超白钢化", "tiers": [{"tier": None, "unit_price": "80"}]}]          # 原文没写过这种
    assert read_quote({"quote": bad}, names, SOURCE) == {}
    single = [{"product_config": "10mm超白钢化", "tiers": [{"tier": None, "unit_price": "80"}]}]
    assert read_quote({"quote": single}, names, SOURCE) == {"10mm超白钢化": [(0.0, float("inf"), "80")]}
    # 模型照原话连单位抄（2026-10-17 真跑：「130元一平方」）：取开头那个数；两个数、带别的字的不认
    worded = [{"product_config": "10mm超白钢化", "tiers": [{"tier": "4米以内", "unit_price": "80元一平方"},
                                                          {"tier": "6-7米", "unit_price": 130}]}]
    assert read_quote({"quote": worded}, names, SOURCE) == {"10mm超白钢化": [(0.0, 4000.0, "80"), (6000.0, 7000.0, "130")]}
    from bll.formats.mark_regroup import quoted_price
    assert [quoted_price(x) for x in ("170 元/㎡", "80元每平米", "130.5", "80-130", "约80元", None)] == \
        ["170", "80", "130.5", None, None, None]


def test_what_cannot_be_checked_is_not_taken() -> None:
    from bll.formats import mark_regroup

    cases = [
        (GOOD[:3], "交回的行数和明细对不上"),
        ([("A-09", "10mm超白钢化")] + GOOD[1:], "第 1 行的编号对不上"),
        ([("A-01", "12mm超白钢化")] + GOOD[1:], "第 1 行的产品名称原文里没有：12mm超白钢化"),
        ([("A-01", "15mm超白钢化")] + GOOD[1:], "改完带记号的几行和其余几行没有分成两种"),
    ]
    for rows, why in cases:
        obj, res = mark_regroup.run({"items": _items()}, source_text=SOURCE, chat_fn=_fake(_reply(rows), []))
        assert res.ran and not res.done and res.why == why
        assert obj["items"] == _items()
    obj, res = mark_regroup.run({"items": _items()}, source_text=SOURCE, chat_fn=_fake("不是 JSON", []))
    assert not res.done and obj["items"] == _items()


def test_rows_without_a_usable_quote_are_left_without_a_price() -> None:
    from bll.formats import mark_regroup

    quote = [QUOTE[0], {"product_config": "10mm超白钢化", "tiers": [{"tier": "4米以内", "unit_price": "88"}]}]
    obj, res = mark_regroup.run({"items": _items()}, source_text=SOURCE, chat_fn=_fake(_reply(GOOD, quote), []))
    assert res.done and res.no_price == ["A-01", "A-03"]
    a01 = next(r for r in obj["items"] if r["glass_no"] == "A-01")
    assert a01["unit_price"] is None and a01["product_config"] == "10mm超白钢化" and a01["amount"] is None
    assert "这几行换了种类，原文的报价里取不出单价，空着：A-01、A-03。" in res.flags


def test_cells_filled_from_the_notes_are_left_alone() -> None:
    from bll.formats import mark_regroup

    obj, res = mark_regroup.run({"items": _items()}, source_text=SOURCE, chat_fn=_fake(_reply(GOOD), []),
                                protected={"items[2].unit_price"})
    assert res.done
    a03 = next(r for r in obj["items"] if r["glass_no"] == "A-03")
    assert a03["product_config"] == "10mm超白钢化" and a03["unit_price"] == "170.00"


def test_the_fill_step_runs_it_after_the_model(monkeypatch) -> None:
    """接在填表那一步之后：填表照底单上印的分组抄、这一步改过来，程序按报价落档、按改完的单价重算金额。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats.ai_form import PRICE_ASK, fill_doc_form
    from bll.formats.content import Content

    fill = {"customer": "某某玻璃制品有限公司", "contract_no": None, "order_date": None, "delivery_date": None,
            "requirements": "精磨四边。", "delivery_mode": None, "items": _items(), "extras": [],
            "total_qty": None, "total_area": None, "total_amount": None, "deposit": None, "balance": None,
            "texts": [], "note": "订货明细"}
    asked: list = []

    def fake_chat(messages, **kw):
        text = messages[0]["content"]
        asked.append(text)
        payload = _reply(GOOD) if text.startswith("你是填单员。原文是一张") else json.dumps(fill, ensure_ascii=False)
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    content = Content(path="x.pdf", kind="pdf_text", fmt="pdf_text", text=SOURCE, ok=True, note="文字版 PDF，共 1 页")
    form = fill_doc_form(content, "contract")
    assert form.ok, form.note
    assert len(asked) == 2 and form.regroup is not None and form.regroup.done
    got = [(r["glass_no"], r["product_config"], r["unit_price"], r["amount"]) for r in form.data["items"]]
    # A-03 落在两档中间的空档：单价空着、确认窗里问（2026-12-04 用户拍板，原先取上面那一档 130）
    assert got == [("A-01", "10mm超白钢化", 80.0, 595.2), ("A-03", "10mm超白钢化", None, None),
                   ("B-01", "10mm超白钢化", 80.0, 217.6), ("A-02", "15mm超白钢化", 170.0, 2652.0)]
    assert any(k.startswith(PRICE_ASK) for k, _label, _c in form.extra_asks), form.extra_asks
    assert "按底单上的记号重新分了组：带记号的 1 行是「15mm超白钢化」、其余 3 行是「10mm超白钢化」。" in form.flags
