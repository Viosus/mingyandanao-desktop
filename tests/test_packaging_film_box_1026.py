# -*- coding: utf-8 -*-
"""转合同 / 订单的包装那一行（2026-10-26 用户两条）：

1.「所有贴膜的信息归到包装的加工要求」——原先贴膜只在别的包装一样都没提时才写进包装（比对组组2「珍珠棉全密封箱」
   「双面整版贴客供保护膜」只印成「珍珠棉」），从此跟木箱这些一起写、排在最前；别的行（中空、钢化、膜系）里的贴膜拿掉；
2.「如果提到了用箱体包装，要在加工要求里面写到，如是木箱，就是“木箱包装”」——箱子写成「〈箱〉包装」、排在最后；
   「珍珠棉全密封箱」原先认不出是箱子（字面上没有「木箱」），整行只剩「珍珠棉」，现在算木箱。
3. 2026-10-27 用户：「防雨膜可以不写，箱子默认木箱，除非另说材质」——只说了箱子（「箱子」「装箱」「箱卡」）的写「木箱包装」，
   邮箱、集装箱、装箱单不算；防雨膜不写。

包装那一行由程序定型（`wording_pass.pack_line`），模型照规则写成什么样都按这一份改。
"""
from __future__ import annotations

import pytest

from bll.formats import ai_form, rule_review
from bll.formats import wording_pass as w


@pytest.mark.parametrize("source, want", [
    ("木箱 工厂装柜", "木箱包装"),
    ("出口包装，用适合海运的胶合板木箱", "木箱包装"),
    ("珍珠棉全密封箱，我司验货合格后装箱", "珍珠棉+木箱包装"),
    ("珍珠棉全密封箱，双面整版贴客供保护膜", "双面贴膜+珍珠棉+木箱包装"),
    ("室内面贴保护膜，标准木箱", "室内面贴膜+木箱包装"),
    ("15mm超白(平钢.贴膜)/3.04PVB/15mm超白(平钢.贴膜)，木箱", "贴膜+木箱包装"),
    ("纸箱包装", "纸箱包装"),
    ("铁架、裸片，双面贴膜", "双面贴膜+铁架+裸片"),
    ("双面贴膜结构胶", "双面贴膜"),
    ("不需要贴膜 木箱", "木箱包装"),
    ("不用木箱，裸片发货", "裸片"),
    ("注意保护膜面朝上，木箱", "木箱包装"),                 # 护着镀膜那一面，不是贴膜
    ("箱卡：中性箱卡，分 3 箱，我司验货合格后装箱", "木箱包装"),   # 只说了箱子、没说材质：木箱（2026-10-27）
    ("用箱子包装，自提", "木箱包装"),
    ("双面贴膜 装箱", "双面贴膜+木箱包装"),
    ("纸箱包装，装箱发货", "纸箱包装"),                        # 说了材质照材质
    ("防雨膜+标准木箱", "木箱包装"),                          # 防雨膜不写
    ("不用箱子，铁架", "铁架"),
    ("联系邮箱 abc@x.com", "裸片"),
    ("集装箱运输", "裸片"),
    ("附装箱单", "裸片"),
])
def test_packaging_puts_film_first_and_writes_box_packaging(source, want) -> None:
    assert w.packaging_of(source) == want


def test_no_default_box_when_the_factory_leaves_it_empty(monkeypatch) -> None:
    monkeypatch.setattr(w, "settings", lambda cfg=None: {**w.DEFAULTS, "box_default": ""})
    assert w.packaging_of("用箱子包装") == "裸片"
    assert w.packaging_of("木箱") == "木箱包装"


def test_the_box_words_come_from_the_config() -> None:
    cfg = {"wording": {"box_words": {"木箱": ["木箱"], "塑料箱": ["塑料箱", "周转箱"]}}}
    assert w.box_words(cfg) == {"木箱": ["木箱"], "塑料箱": ["塑料箱", "周转箱"]}
    assert w.box_words({"wording": {"box_words": {"": ["x"], "坏的": []}}}) == {}, "配坏了的那一项不用"
    assert set(w.box_words()) == {"木箱", "纸箱", "铁箱"}, "没配就是代码层缺省（升级机器读不到新增配置那个坑）"


@pytest.mark.parametrize("line, want", [
    ("中空：充氩气，双面贴膜结构胶；", "中空：充氩气，结构胶；"),
    ("钢化：打CCC标+代码，贴保护膜；", "钢化：打CCC标+代码；"),
    ("膜系QDE11-58，膜面在室外看第二面；室外面贴保护膜", "膜系QDE11-58，膜面在室外看第二面；"),
])
def test_film_comes_off_every_other_line(line, want) -> None:
    got, why = w._vet_line(line, "QDE11-58 第二面 CCC 贴膜", set())       # noqa: SLF001
    assert got == want and "贴膜写在包装那一行" in why


def test_the_packaging_line_carries_film_and_box_whatever_the_model_wrote() -> None:
    res = w.Result()
    lines = w._vet_lines(["精磨四边。", "钢化：打CCC标+代码，双面贴膜；", "珍珠棉+木箱，送货。"],      # noqa: SLF001
                         "珍珠棉全密封箱 双面整版贴客供保护膜 送货新华强工厂 3C加代码", [], res)
    assert lines[-1] == "双面贴膜+珍珠棉+木箱包装，送货。"
    assert lines[1] == "钢化：打CCC标+代码；"
    res = w.Result()
    lines = w._vet_lines(["精磨四边。", "双面贴膜。", "木箱，自提。"], "双面贴膜 木箱 出厂价", [], res)   # noqa: SLF001
    assert lines == ["精磨四边。", "双面贴膜+木箱包装，自提。"], "整行只说贴膜的那一行并进包装那一行"


def test_the_fixed_phrases_go_before_a_packaging_line_without_delivery() -> None:
    assert ai_form._PACK_LINE_RE.search("双面贴膜。") and ai_form._PACK_LINE_RE.search("木箱包装。")   # noqa: SLF001


@pytest.mark.parametrize("line, source, ok", [
    ("木箱包装，自提。", "木箱 自提", True),
    ("双面贴膜+珍珠棉+木箱包装，送货。", "珍珠棉全密封箱 双面整版贴客供保护膜 送货", True),
    ("纸箱包装。", "木箱", False),
    ("双面贴膜。", "木箱", False),
    ("裸片，自提。", "出厂价", True),
    ("木箱包装，自提。", "用箱子装 自提", True),            # 只说箱子：木箱
])
def test_the_review_accepts_the_written_forms_only_with_support(line, source, ok) -> None:
    assert rule_review._pack_line_ok(line, source) is ok          # noqa: SLF001
