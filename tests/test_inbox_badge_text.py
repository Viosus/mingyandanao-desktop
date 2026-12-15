"""文件夹右上角那枚角标的字（2026-11-08 用户「AI审单功能的『缺？项』没有实装到云文件夹的图标上」，`card_text.inbox_badge`）。

三端同一张表：电脑版画、网页版卡片 JSON 的 `corner`、手机服务端快照照用。这里把 `bll/inbox/service.InboxResult.chip()`
能说出的每一种整句都过一遍（加了新说法这里会红：要么角标表跟上，要么认它照原样），再钉组数那两样。
"""

from __future__ import annotations

import inspect
import re

import pytest

from bll.inbox import capability, process_review, service
from bll.widgets import card_text as ct
from tests.every_row import every_row


@every_row("chip, badge", [
    ("缺 3 项", "缺3"), ("缺 99 项", "缺99"), ("缺 100 项", "缺99+"), ("有冲突 2 项", "冲突2"),
    ("外协 4 片", "外协4"), ("外协 2 种", "外协2"), ("外协 5 行", "外协5"), ("需外协", "需外协"),
    ("待确认 1 项", "待确认1"), ("异形 / 钻铣没问到", "没问到"), ("钻铣没问到", "没问到"),
    ("未上传文件", "未上传"), ("完单", "完单"), ("齐了", "齐了"), ("齐了（2 项不算缺）", "齐了"),
    ("正在读", "正在读"), ("", ""), (None, ""), ("  缺 3 项  ", "缺3"), ("以后的新说法", "以后的新说法"),
])
def test_badge_table(chip, badge):
    assert ct.inbox_badge(chip) == badge


def test_every_chip_wording_the_engine_can_say_maps_to_a_short_badge():
    """`InboxResult.chip()` 与外协那两处的 f-string：每一种整句的开头都要在角标表里认得（认不得的会照原样长长一串挂上去）。"""
    sources = inspect.getsource(service.InboxResult.chip) + inspect.getsource(process_review) \
        + inspect.getsource(capability)
    said = set(re.findall(r'f?"((?:缺|有冲突|待确认|外协|需外协|未上传文件|正在读|齐了)[^"]*)"', sources))
    assert said, "引擎里应能找到状态片的几种说法"
    for text in said:
        sample = re.sub(r"\{[^}]*\}", "3", text)
        got = ct.inbox_badge(sample)
        assert len(got) <= 4 or got == sample == "需外协", (text, got)
    assert ct.inbox_badge(service.DONE_CHIP) == "完单"


def test_folder_card_corner_comes_from_its_chip_and_files_have_none():
    o = {"id": 7, "project_name": "乙", "order_date": "2026-09-28"}
    assert ct.folder_card(o).corner == ""
    assert ct.folder_card(o, inbox=("有冲突 2 项", "error", "")).corner == "冲突2"
    assert ct.file_card({"id": 3, "file_name": "料单.xlsx"}).corner == ""


def test_group_counts_keep_every_group_in_order_and_unknown_goes_to_pending():
    got = ct.inbox_group_counts(["alarm", "error", "warn", "", "busy", "ok", "done", "谁知道"])
    assert [(k, n) for k, _name, _lv, n in got] == [("ask", 2), ("fill", 1), ("minor", 0), ("pending", 3),
                                                    ("ok", 1), ("done", 1)]
    assert [name for _k, name, _lv, _n in got] == [name for _k, name, _lv in ct.INBOX_GROUPS]
    for key, _name, level, _n in got:
        assert ct.inbox_group(level) == key, "代表级别要落回自己那一组"
        assert level in ct.INBOX_COLORS
    assert [n for *_x, n in ct.inbox_group_counts([])] == [0] * len(ct.INBOX_GROUPS)
