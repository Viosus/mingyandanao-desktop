"""收件箱的玻璃配置读法（`bll/inbox/glass_spec.py`，2026-09-28）。"""

from __future__ import annotations

import pytest

from bll.inbox.glass_spec import read
from tests.every_row import every_row


@every_row("config, process", [
    ("6钢", "钢化单片"),
    ("6mm", "普通单片"),
    ("6半钢", "钢化单片"),
    ("6超白钢+12A+6超白钢", "中空"),
    ("8+1.14PVB+8", "夹层"),
    ("8超白+1.52PVB+8超白（双银Low-E）+12Ar+10钢化", "夹层中空"),
])
def test_process_from_structure(config, process):
    assert read(config).process == process


def test_argon_is_only_what_is_written():
    """工艺标准：R 代表充氩气，不充则不写——报价的读法把两者当一样，收件箱要分开。"""
    assert [s.argon for s in read("6+12Ar+6").spacers] == [True]
    assert [s.argon for s in read("6+12A+6").spacers] == [False]
    assert [s.argon for s in read("6+16AR+6").spacers] == [True]


def test_film_origin_is_not_defaulted():
    """报价缺省是国产；收件箱里没写就是没写。"""
    assert read("8+1.52PVB+8").films[0].origin == ""
    assert read("8+1.52进口SGP+8").films[0].origin == "进口"
    film = read("8+1.14国产PVB（透明）+8").films[0]
    assert (film.origin, film.kind, film.color) == ("国产", "PVB", "透明")


def test_coating_kinds():
    assert read("6双银Low-E+12A+6").panes[0].coat == "双银"
    assert read("6三银Low-E+12A+6").panes[0].coat == "三银"
    assert read("6Low-E+12A+6").panes[0].coat == "?"          # 没写几银，交给推断
    assert read("6+12A+6").has_coating is False


def test_temper_per_pane_and_tail_descriptor():
    assert [p.temper for p in read("6钢+12A+6").panes] == ["全钢", ""]
    # 末尾的描述词对每片都适用
    assert [p.temper for p in read("6+12A+6钢化中空玻璃").panes] == ["全钢", "全钢"]
    assert [p.temper for p in read("6半钢+12A+6不钢").panes] == ["半钢", "不钢化"]


def test_unreadable_is_said_not_guessed():
    assert read("").unreadable
    assert read("钢化玻璃6mm").unreadable
    assert read("钢化玻璃6mm").process == ""
