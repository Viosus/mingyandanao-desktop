# -*- coding: utf-8 -*-
"""图纸组回归网（2026-11-28）：本机 `docs/图纸组/` 里每张有标准的真图纸读一遍，和它的标准比。

用户：「为什么每次出现新的 dwg 都很有可能读不出来」→ 普查下来读图的识别器各自只照一家绘图室写、没有回归网，
拍板按「回归网 → 编号认法收成一份并放宽 → 按结构 / 按值认 → 认不出时让模型读约定」一步步做，这是第一步。
判法与标准怎么写见 `tools/drawing_facts.py` 文件头，逐张跑、看命中表用 `tools/run_drawing_corpus.py`。

每张图两条要求：
- 没有记在案的「错」（标准里没写进「已知不稳」的项全要对）；
- 「已知不稳」里写着、这一次却已经对了的项要从标准里拿掉——哪一步把它兜住了，就把它锁住，不许悄悄退回去。

图纸组是客户的真图纸，不进 git（同比对组）；没有图纸组的电脑整份跳过。零模型、不联网，读的是转好的 `图纸.dxf`（不依赖 CAD 转换器）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "tools"))

import drawing_facts as df  # noqa: E402

ITEMS = df.corpus_items()


@pytest.mark.skipif(not ITEMS, reason="本机没有图纸组（docs/图纸组/，客户真图纸，不进 git）")
@pytest.mark.parametrize("folder", ITEMS, ids=[p.name for p in ITEMS])
def test_a_drawing_reads_as_its_standard(folder: Path):
    std = df.load_standard(folder) or {}
    facts = df.read_facts(folder / df.DRAWING_NAME)
    items = df.check(facts, std)
    wrong = [f"{i.key}：{i.detail}" for i in items if i.verdict == df.WRONG]
    assert not wrong, f"{folder.name} 读错了（没记在案）：\n" + "\n".join(wrong)
    stale = df.stale_known(items, std)
    assert not stale, (f"{folder.name} 这几项已经读对了，从标准.json 的「已知不稳」里拿掉，锁住它："
                       + "、".join(stale))


def test_the_judge_itself_catches_misses_and_extras():
    """判法自己的一条：编号没认出、多认、尺寸不对、数量不对各是一项，记在案的按编号豁免、没记的是错。"""
    facts = {"读得了": True, "为什么读不了": "", "小图": 2,
             "小图明细": [{"图号": "A-01", "图名": "", "配置": ["玻璃配置为6+12A+6"]},
                          {"图号": "设 计", "图名": "", "配置": []}],
             "玻璃": {"bl-01": [{"宽": 1000, "高": 2000, "数量": 2}],
                      "bl-02": [{"宽": 1500.4, "高": 900, "数量": 1}],
                      "jg-01": [{"宽": None, "高": None, "数量": 1}]},
             "玻璃原文": {"bl-01": "BL-01", "bl-02": "BL-02", "jg-01": "JG-01"},
             "轮廓": [{"编号": "", "宽": 240, "高": 4300, "孔": 4, "门夹": 0}]}
    std = {"小图": 2, "图号": ["A-01"], "配置": {"A-01": "6+12A+6"},
           "玻璃": {"BL-01": {"宽": 1000, "高": 2000, "数量": 3}, "BL-02": {"宽": 1500, "高": 900},
                    "BL-03": {"数量": 1}},
           "玻璃完整": True, "轮廓": [{"宽": 240, "高": 4300, "孔": 4}],
           df.KNOWN_KEY: ["玻璃编号:BL-03"]}
    got = {i.key: i for i in df.check(facts, std)}
    assert got["小图"].verdict == df.OK
    assert got["图号"].verdict == df.WRONG and "设 计" in got["图号"].detail      # 读错的图号是多出来的
    assert got["配置"].verdict == df.OK
    assert got["轮廓"].verdict == df.OK
    assert got["玻璃编号"].verdict == df.KNOWN and got["玻璃编号"].bad == ["BL-03"]
    assert got["多认"].verdict == df.WRONG and got["多认"].bad == ["JG-01"]
    assert got["尺寸"].verdict == df.OK                                          # 1500.4 对 1500 在容差里
    assert got["数量"].verdict == df.WRONG and got["数量"].bad == ["BL-01"]
    assert df.verdict(list(got.values())) == df.WRONG
    # BL-03 认出来了：记在案的那一条就该拿掉
    facts["玻璃"]["bl-03"] = [{"宽": None, "高": None, "数量": 1}]
    facts["玻璃原文"]["bl-03"] = "BL-03"
    assert df.stale_known(df.check(facts, std), std) == ["玻璃编号:BL-03"]
