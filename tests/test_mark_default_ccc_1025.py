"""「正常打标」= 钢化：打CCC标+代码（2026-10-25 用户原话：「正常打标就是钢化打CCC标+代码」）。

此前写法整理那一步只认原件里的「CCC」「3C」当依据：原件写「正常打标」时，模型写的「打CCC标+代码」被当成没依据拿掉，
模型照抄成「钢化：正常打标」又没人改；程序规则 29（原件没写钢化标就问、预填「打CCC标+代码」）见到「打标」就当原件写了、
不问——于是这种单子的钢化那一行要么空着、要么写着「正常打标」。
锁：① `plain_mark_said`：「正常打标」「打钢化标」「钢化标」算说了，否定词、客户的标、「打标签」不算；② `_vet_line`：原件写了
正常打标时模型写的 CCC 留着、照抄的「正常打标」改成「打CCC标+代码」；原件没提、或说不打标的照旧拿掉；
③ `_vet_lines`：模型漏写时程序补上（钢化那一行有就接在后面、没有就补一行），客户的标 / 不打标 / 没提标的不补。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import wording_pass  # noqa: E402
from tests.every_row import every_row

CCC = "打CCC标+代码"


@every_row("source, want", [
    ("加工要求：精磨四边，正常打标，木箱包装", True),
    ("钢化：打钢化标", True),
    ("钢化标", True),
    ("钢标正弯", True),
    ("不打任何钢化标", False),
    ("不打标", False),
    ("无需打标", False),
    ("印客户商标", False),
    ("打客户自带标", False),
    ("蒙砂油印商标", False),
    ("箱上打标签", False),
    ("3C 标识", False),
    ("精磨四边 木箱", False),
    ("", False),
])
def test_plain_mark_said(source, want) -> None:
    assert wording_pass.plain_mark_said(source) is want


def test_ccc_written_by_the_model_survives_when_the_original_says_plain_mark() -> None:
    line, why = wording_pass._vet_line(f"钢化：{CCC}；", "精磨四边 正常打标 裸片", set())     # noqa: SLF001
    assert line == f"钢化：{CCC}；" and why == ""


def test_plain_mark_copied_by_the_model_is_rewritten_to_ccc() -> None:
    line, why = wording_pass._vet_line("钢化：正常打标；", "下单：正常打标", set())          # noqa: SLF001
    assert line == f"钢化：{CCC}；" and "正常打标" in why
    line, _why = wording_pass._vet_line("钢化：正弯，打钢化标；", "正弯 打钢化标", set())    # noqa: SLF001
    assert line == f"钢化：正弯，{CCC}；"


def test_ccc_is_still_dropped_when_the_original_says_nothing_or_says_no_mark() -> None:
    line, why = wording_pass._vet_line(f"钢化：{CCC}；", "精磨四边 木箱", set())           # noqa: SLF001
    assert "CCC" not in line and "原件里没写" in why
    line, _why = wording_pass._vet_line(f"钢化：{CCC}；", "不打任何钢化标", set())         # noqa: SLF001
    assert "CCC" not in line
    line, why = wording_pass._vet_line("钢化：不打任何钢化标；", "不打任何钢化标", set())   # noqa: SLF001
    assert line == "钢化：不打任何钢化标；" and why == ""
    line, why = wording_pass._vet_line("钢化：打客户自带标；", "打客户自带标", set())       # noqa: SLF001
    assert line == "钢化：打客户自带标；" and why == ""


def test_vet_lines_adds_the_ccc_mark_when_the_model_left_it_out() -> None:
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["均质：全钢化做均质处理；", "钢化：正弯；"], "正弯 正常打标 木箱", [], res)   # noqa: SLF001
    assert f"钢化：正弯，{CCC}；" in lines and any(CCC in d for d in res.dropped)
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["均质：全钢化做均质处理；"], "正常打标 裸片自提", [], res)              # noqa: SLF001
    assert f"钢化：{CCC}；" in lines and lines[-1].startswith("裸片")
    res = wording_pass.Result()
    lines = wording_pass._vet_lines([f"钢化：{CCC}；"], "正常打标", [], res)                                 # noqa: SLF001
    assert lines.count(f"钢化：{CCC}；") == 1 and not any(CCC in d for d in res.dropped), "本来就有的不再补"


@every_row("source", ["印客户商标", "不打任何钢化标", "精磨四边 木箱"])
def test_vet_lines_does_not_add_ccc_for_customer_marks_no_mark_or_silence(source) -> None:
    res = wording_pass.Result()
    lines = wording_pass._vet_lines(["均质：全钢化做均质处理；"], source, [], res)                          # noqa: SLF001
    assert not any("CCC" in ln for ln in lines)
