# -*- coding: utf-8 -*-
"""客户说某几块不做了：程序认出是哪几块（2026-11-24，`bll/formats/cancelled_pieces.py`）。

比对组3：PDF 上 FX-40 下面紧接一行「926*3332*15mm=2件」（右下角缺口，读图认成 L形），聊天里客户说「这两块开缺口的，
你们不要做了」，员工合同 5 片。存档的真跑里有两次出了 7 片：模型把 FX-40 两种尺寸一起丢了，补行只按编号补，
客户说不做的那两块跟着补了回来。用户：「比对组3的识别不出正确玻璃片数的问题依然存在」。
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from bll.dwg.features import FeatureIndex, Figure
from bll.formats import cancelled_pieces as cp
from bll.formats import row_guard
from bll.formats.content import Content

ROOT = Path(__file__).resolve().parents[1]

CHAT = ("肖文 2026年10月14日 03:51\n"
        "@张浩雨-锦绣前程 不好意思，这两块开缺口的，你们不要做了，因为这个到时候跟我厂里还有两块一起发广东的，"
        "我们自己做一下算了。")
CFG = "15mm超白钢化"


def _figures() -> list:
    return [
        Figure(glass_no="FX-39", qty=1, width=2447.0, height=3334.0, shape="矩形", kind="矩形"),
        Figure(glass_no="FX-39A", qty=1, width=4195.0, height=3334.0, shape="矩形", kind="矩形"),
        Figure(glass_no="FX-40", qty=2, width=439.0, height=3334.0, shape="矩形", kind="矩形"),
        Figure(glass_no="FX-40", qty=2, width=926.0, height=3332.0, shape="异形", kind="L形",
               shape_text="宽 926、高 3332、缺角宽 115、缺角高 5"),
        Figure(glass_no="FX-41", qty=1, width=2511.0, height=3329.0, shape="矩形", kind="矩形"),
    ]


def _content(chat: str = CHAT, figures=None) -> Content:
    figs = _figures() if figures is None else figures
    fx = FeatureIndex(counted=False, figures=figs)
    text = chat + "\n" + "\n".join(fx.digest_lines()) if figs else chat
    return Content(path="组3.pdf", kind="pdf", fmt="pdf_text", text=text, ok=True, features=fx if figs else None)


def _items(*, with_926=True, with_40=True) -> list:
    rows = [("FX-39", 3334, 2447, 1), ("FX-39A", 3334, 4195, 1)]
    if with_40:
        rows.append(("FX-40", 3334, 439, 2))
        if with_926:
            rows.append(("FX-40", 3332, 926, 2))
    rows.append(("FX-41", 3329, 2511, 1))
    return [{"glass_no": no, "height_mm": h, "width_mm": w, "qty": q, "product_config": CFG, "unit_price": 370}
            for no, h, w, q in rows]


def _sizes(items) -> list:
    return [(row_guard.norm_no(it["glass_no"]), float(it["height_mm"]), float(it["width_mm"]), float(it["qty"]))
            for it in items]


# ---------------------------------------------------------------- 核原话、对到哪几块（2026-12-17 第四笔 B4b：模型交回 not_made）

SAID = "这两块开缺口的，你们不要做了"


def _answer(*entries) -> dict:
    return {"not_made": list(entries)}


def _ent(no="", w=None, h=None, qty=None, said=SAID) -> dict:
    return {"glass_no": no, "width": w, "height": h, "qty": qty, "said": said}


def _from(answer, content=None, figures=None, items=None, cfg=None):
    content = content or _content()
    figs = _figures() if figures is None else figures
    return cp.from_answer(answer, content.text, figs, items, cfg)


def test_said_in_source_and_number_match() -> None:
    found = _from(_answer(_ent("FX-40", 926, 3332, 2)))
    assert [(c.no, c.w, c.h, c.qty) for c in found.cancels] == [("FX-40", 926.0, 3332.0, 2)]
    assert found.unresolved == []
    assert found.said() == ["原文里说不做了，没列：FX-40（926×3332，2 片）。"]


def test_the_said_may_differ_in_whitespace_only() -> None:
    found = _from(_answer(_ent("FX-40", 926, 3332, 2, said="这两块开缺口的， 你们不要做了")))
    assert len(found.cancels) == 1


def test_size_alone_points_at_the_group_either_way_round() -> None:
    for w, h in ((926, 3332), (3332, 926)):
        found = _from(_answer(_ent("", w, h, 2)))
        assert [(c.no, c.w) for c in found.cancels] == [("FX-40", 926.0)], (w, h)


def test_size_within_tolerance_counts() -> None:
    assert len(_from(_answer(_ent("FX-40", 927, 3331, 2))).cancels) == 1
    assert _from(_answer(_ent("FX-40", 930, 3332, 2))).cancels == []


def test_a_said_not_in_the_source_cancels_nothing() -> None:
    found = _from(_answer(_ent("FX-40", 926, 3332, 2, said="这两块不要了，我们自己做")))
    assert found.cancels == [] and found.unresolved == []
    assert found.unsaid == ["这两块不要了，我们自己做"]
    assert found.said() == ["「这两块不要了，我们自己做」这一句资料里找不到，那几片没去掉。"]


def test_an_empty_source_cancels_nothing() -> None:
    found = cp.from_answer(_answer(_ent("FX-40", 926, 3332, 2)), "", _figures())
    assert found.cancels == [] and len(found.unsaid) == 1


def test_a_number_with_two_sizes_and_no_size_given_is_the_whole_number() -> None:
    found = _from(_answer(_ent("FX-40")))
    assert sorted(c.w for c in found.cancels) == [439.0, 926.0]


def test_two_groups_and_nothing_to_choose_with_is_asked() -> None:
    """FX-40 下面两种尺寸都是 2 片：只给了块数、两种都对得上，拿不准是哪一种，一块都不去。"""
    found = _from(_answer(_ent("FX-40", qty=2)))
    assert found.cancels == [] and found.unresolved == [SAID]
    # 只给了一个尺寸、两种都碰得上（3332 / 3334 都在容差外，这里用宽 439 或 926 各只碰一种）
    assert [c.w for c in _from(_answer(_ent("FX-40", w=439))).cancels] == [439.0]


def test_the_count_chooses_between_sizes() -> None:
    figs = _figures()
    figs[2] = Figure(glass_no="FX-40", qty=3, width=439.0, height=3334.0, shape="矩形", kind="矩形")
    found = _from(_answer(_ent("FX-40", qty=2)), figures=figs)
    assert [c.w for c in found.cancels] == [926.0]


def test_nothing_matches_is_asked_not_guessed() -> None:
    found = _from(_answer(_ent("FX-99", 100, 200, 1)))
    assert found.cancels == [] and found.unresolved == [SAID]
    # 编号、尺寸都没给
    assert _from(_answer(_ent())).unresolved == [SAID]


def test_junk_answers_find_nothing() -> None:
    for answer in ({}, {"not_made": None}, {"not_made": "不做了"}, {"not_made": [1, "x", {"said": ""}]}, None):
        found = _from(answer)
        assert found.cancels == [] and found.unresolved == [], answer


def test_without_a_drawing_the_items_are_the_candidates() -> None:
    items = [{"glass_no": "BL-01", "height_mm": 1500, "width_mm": 900, "qty": 1},
             {"glass_no": "BL-02", "height_mm": 1600, "width_mm": 800, "qty": 1}]
    content = _content("BL-02 这块不做了。", figures=[])
    found = cp.from_answer(_answer(_ent("BL-02", said="BL-02 这块不做了")), content.text, None, items)
    assert [c.no for c in found.cancels] == ["BL-02"]
    obj = {"items": [dict(i) for i in items]}
    assert cp.drop(obj, found.cancels) == 1 and [i["glass_no"] for i in obj["items"]] == ["BL-01"]


def test_two_readings_merge_into_one_list() -> None:
    a = _from(_answer(_ent("FX-40", 926, 3332, 2)))
    b = _from(_answer(_ent("FX-40", 926, 3332, 2, said="这一遍抄到的别的说法")))
    merged = cp.merge(a, b)
    # 另一遍原话没抄成一字不差、说的又正是这一遍认出来的 FX-40：不再说找不到；说的是别的编号的照说
    assert len(merged.cancels) == 1 and merged.unresolved == [] and merged.unsaid == []
    other = _from(_answer(_ent("FX-41", 926, 3332, 2, said="这一遍抄到的别的说法")))
    assert cp.merge(a, other).unsaid == ["这一遍抄到的别的说法"]
    c = _from(_answer(_ent("FX-40", 926, 3332, 2, said="这两块开缺口的")))
    assert cp.merge(c, _from(_answer(_ent("FX-99", 1, 1, 1, said="这两块开缺口的")))).unresolved == []


def test_switching_it_off_finds_nothing() -> None:
    assert _from(_answer(_ent("FX-40", 926, 3332, 2)), cfg={"enabled": False}).cancels == []


def test_the_template_section_equals_the_code_defaults() -> None:
    raw = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))["cancelled_pieces"]
    assert cp.settings(raw) == cp.settings({}) == dict(cp.DEFAULTS)
    assert set(raw) == set(cp.DEFAULTS)


# ---------------------------------------------------------------- 拿掉、补行

def test_drop_takes_out_only_the_cancelled_rows() -> None:
    found = _from(_answer(_ent("FX-40", 926, 3332, 2)))
    obj = {"items": _items()}
    assert cp.drop(obj, found.cancels) == 1
    assert _sizes(obj["items"]) == _sizes(_items(with_926=False))


def test_restore_does_not_bring_the_cancelled_pair_back() -> None:
    """模型把 FX-40 两种尺寸一起丢了：补行只补 439 那两块（原先只按编号补，926 那两块跟着回来，一共 7 片）。"""
    content = _content()
    found = _from(_answer(_ent("FX-40", 926, 3332, 2)), content)
    obj = {"items": _items(with_40=False)}
    said = row_guard.restore_rows(obj, content, skip=found.cancels)
    assert said == ["照原件补上了 1 行逐片：FX-40。"]
    assert sorted(_sizes(obj["items"])) == sorted(_sizes(_items(with_926=False)))
    assert sum(float(i["qty"]) for i in obj["items"]) == 5
    # 没有 skip 时就是那次 7 片的样子（钉住病根）
    bad = {"items": _items(with_40=False)}
    row_guard.restore_rows(bad, content)
    assert sum(float(i["qty"]) for i in bad["items"]) == 7


def test_prose_alone_no_longer_stops_a_restore() -> None:
    """聊天里说不做了的，不再靠程序按词认：没有交进来的 skip 就照补（要挡归模型交回的 not_made）。"""
    rows = [("BL-01", 900, 1500, 1), ("BL-02", 800, 1600, 1), ("BL-03", 700, 1700, 1)]
    table = "玻璃编号|宽度|高度|数量\n" + "\n".join(f"{n}|{w}|{h}|{q}" for n, w, h, q in rows)
    for tail in ("BL-03 不做均质", "BL-03 这块不做了"):
        content = Content(path="料单.png", kind="image", fmt="image", text=table + "\n" + tail, ok=True)
        obj = {"items": [{"glass_no": n, "width_mm": w, "height_mm": h, "qty": q} for n, w, h, q in rows[:2]]}
        row_guard.restore_rows(obj, content)
        assert [row_guard.norm_no(i["glass_no"]) for i in obj["items"]] == ["BL-01", "BL-02", "BL-03"], tail


# ---------------------------------------------------------------- 整条路（假模型）

def _fake_reply(items: list) -> str:
    not_made = [{"glass_no": "FX-40", "width": 926, "height": 3332, "qty": 2,
                 "said": "不好意思，这两块开缺口的，你们不要做了"}]
    return json.dumps({"customer": "昆山越翔玻璃有限公司", "project": "西安miumiu", "requirements": "精磨四边。",
                       "items": items, "extras": [], "texts": [], "not_made": not_made}, ensure_ascii=False)


def _fill(monkeypatch, items: list):
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats import ai_form

    monkeypatch.setattr(client, "chat", lambda messages, **_kw: ChatResult(content=_fake_reply(items),
                                                                            finish_reason="stop"))
    return ai_form.fill_doc_form(_content(), "contract")


def test_contract_has_five_pieces_when_the_model_drops_all_of_fx40(monkeypatch) -> None:
    form = _fill(monkeypatch, _items(with_40=False))
    got = [(row_guard.norm_no(i["glass_no"]), float(i["width_mm"]), float(i["qty"])) for i in form.data["items"]]
    assert ("FX-40", 439.0, 2.0) in got and all(w != 926.0 for _n, w, _q in got)
    assert sum(q for *_x, q in got) == 5
    assert "原文里说不做了，没列：FX-40（926×3332，2 片）。" in form.flags


def test_contract_has_five_pieces_when_the_model_keeps_the_notched_pair(monkeypatch) -> None:
    form = _fill(monkeypatch, _items())
    got = [(row_guard.norm_no(i["glass_no"]), float(i["width_mm"]), float(i["qty"])) for i in form.data["items"]]
    assert all(w != 926.0 for _n, w, _q in got) and sum(q for *_x, q in got) == 5
