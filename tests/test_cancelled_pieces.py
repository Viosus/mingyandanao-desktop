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


# ---------------------------------------------------------------- 认那一句、对到哪几块

def test_the_notched_pair_is_found() -> None:
    found = cp.find(_content(), _figures())
    assert [(c.no, c.w, c.h, c.qty) for c in found.cancels] == [("FX-40", 926.0, 3332.0, 2)]
    assert found.unresolved == []
    assert found.said() == ["原文里说不做了，没列：FX-40（926×3332，2 片）。"]


def test_a_message_split_across_two_lines_still_counts() -> None:
    chat = "@张浩雨-锦绣前程 不好意思，这两块开缺口的\n你们不要做了，因为这个到时候跟我厂里还有两块一起发广东的"
    assert [(c.no, c.w) for c in cp.find(_content(chat), _figures()).cancels] == [("FX-40", 926.0)]


def test_a_count_alone_points_at_nothing() -> None:
    """「我厂里还有两块一起发广东的，我们自己做一下算了」只有块数：说的是客户自己那两块，不认、也不说对不上。"""
    found = cp.find(_content("我厂里还有两块一起发广东的，我们自己做一下算了。"), _figures())
    assert found.cancels == [] and found.unresolved == []


def test_not_doing_a_process_is_not_cancelling_the_glass() -> None:
    for chat in ("这两块开缺口的不用做均质。", "这两块开缺口的，均质不要做了。", "这两块开缺口的不要磨边。",
                 "开缺口的那两块去掉保护膜。"):
        found = cp.find(_content(chat), _figures())
        assert found.cancels == [] and found.unresolved == [], chat


def test_an_ambiguous_count_cancels_nothing_and_says_so() -> None:
    """FX-40 下面两种尺寸都是 2 片，「FX-40 那两块」对不上是哪两块：一块都不去，照实说。"""
    found = cp.find(_content("FX-40 那两块不要做了。"), _figures())
    assert found.cancels == []
    assert found.said() == ["原文说「FX-40 那两块不要做了」，对不上是哪几块，没去掉。"]


def test_a_number_alone_cancels_every_size_under_it() -> None:
    found = cp.find(_content("FX-40 不做了。"), _figures())
    assert sorted(c.w for c in found.cancels) == [439.0, 926.0]


def test_a_size_points_at_the_group() -> None:
    found = cp.find(_content("926 的那两块我们自己做。"), _figures())
    assert [(c.no, c.w, c.qty) for c in found.cancels] == [("FX-40", 926.0, 2)]


def test_a_feature_no_piece_has_cancels_nothing() -> None:
    found = cp.find(_content("带孔的那两块不要了。"), _figures())
    assert found.cancels == [] and len(found.unresolved) == 1


def test_without_a_drawing_the_items_are_the_candidates() -> None:
    items = [{"glass_no": "BL-01", "height_mm": 1500, "width_mm": 900, "qty": 1},
             {"glass_no": "BL-02", "height_mm": 1600, "width_mm": 800, "qty": 1}]
    found = cp.find(_content("BL-02 这块不做了。", figures=[]), None, items)
    assert [c.no for c in found.cancels] == ["BL-02"]
    obj = {"items": [dict(i) for i in items]}
    assert cp.drop(obj, found.cancels) == 1 and [i["glass_no"] for i in obj["items"]] == ["BL-01"]
    # 只有特征、没有图纸可核：对不上，不去
    assert cp.find(_content("开缺口那块不要了。", figures=[]), None, items).cancels == []


def test_two_readings_merge_into_one_list() -> None:
    a = cp.find(_content(), _figures())
    b = cp.find(_content("（这一遍没抄到那一句）"), _figures())
    merged = cp.merge(a, b)
    assert len(merged.cancels) == 1 and merged.unresolved == []


def test_switching_it_off_finds_nothing() -> None:
    assert cp.find(_content(), _figures(), cfg={"enabled": False}).cancels == []


def test_the_template_section_equals_the_code_defaults() -> None:
    raw = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))["cancelled_pieces"]
    assert cp.settings(raw) == cp.settings({}) == {k: (list(v) if isinstance(v, list) else v)
                                                    for k, v in cp.DEFAULTS.items()}
    assert set(raw) == set(cp.DEFAULTS)


# ---------------------------------------------------------------- 拿掉、补行

def test_drop_takes_out_only_the_cancelled_rows() -> None:
    found = cp.find(_content(), _figures())
    obj = {"items": _items()}
    assert cp.drop(obj, found.cancels) == 1
    assert _sizes(obj["items"]) == _sizes(_items(with_926=False))


def test_restore_does_not_bring_the_cancelled_pair_back() -> None:
    """模型把 FX-40 两种尺寸一起丢了：补行只补 439 那两块（原先只按编号补，926 那两块跟着回来，一共 7 片）。"""
    content = _content()
    found = cp.find(content, _figures())
    obj = {"items": _items(with_40=False)}
    said = row_guard.restore_rows(obj, content, skip=found.cancels)
    assert said == ["照原件补上了 1 行逐片：FX-40。"]
    assert sorted(_sizes(obj["items"])) == sorted(_sizes(_items(with_926=False)))
    assert sum(float(i["qty"]) for i in obj["items"]) == 5
    # 没有 skip 时就是那次 7 片的样子（钉住病根）
    bad = {"items": _items(with_40=False)}
    row_guard.restore_rows(bad, content)
    assert sum(float(i["qty"]) for i in bad["items"]) == 7


def test_a_process_note_on_a_number_no_longer_blocks_restoring_it() -> None:
    """「BL-03 不做均质」说的是工序：原先 `_CANCEL_RE` 认「不做」就当这块不要了、不补；现在照补。"""
    rows = [("BL-01", 900, 1500, 1), ("BL-02", 800, 1600, 1), ("BL-03", 700, 1700, 1)]
    table = "玻璃编号|宽度|高度|数量\n" + "\n".join(f"{n}|{w}|{h}|{q}" for n, w, h, q in rows)
    content = Content(path="料单.png", kind="image", fmt="image", text=table + "\nBL-03 不做均质", ok=True)
    obj = {"items": [{"glass_no": n, "width_mm": w, "height_mm": h, "qty": q} for n, w, h, q in rows[:2]]}
    row_guard.restore_rows(obj, content)
    assert [row_guard.norm_no(i["glass_no"]) for i in obj["items"]] == ["BL-01", "BL-02", "BL-03"]
    # 真说这块不做了的照旧不补
    content2 = Content(path="料单.png", kind="image", fmt="image", text=table + "\nBL-03 这块不做了", ok=True)
    obj2 = {"items": [{"glass_no": n, "width_mm": w, "height_mm": h, "qty": q} for n, w, h, q in rows[:2]]}
    assert row_guard.restore_rows(obj2, content2) == ["BL-03 原文里说不做了，没列。"]


# ---------------------------------------------------------------- 整条路（假模型）

def _fake_reply(items: list) -> str:
    return json.dumps({"customer": "昆山越翔玻璃有限公司", "project": "西安miumiu", "requirements": "精磨四边。",
                       "items": items, "extras": [], "texts": []}, ensure_ascii=False)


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
