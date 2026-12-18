# -*- coding: utf-8 -*-
"""tools/rules_sealant_20261217.patch_snapshot 的离线自检（不连库）。页是现造的：真快照在数据盘与 docs/比对组（不进 git），
规则写进公司库、留底刷新以后旧文字就没了。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import rules_sealant_20261217 as m  # noqa: E402


def _pages() -> list[dict]:
    body = ("- 中空那一行照「中空：〈铝条〉，〈结构胶〉；」写：结构胶写颜色；" + m.OLD + "\n- 飞边写在这一行末尾。\n"
            "依据：2026-10-23 比对组组7。" + m.OLD_BASIS)
    return [{"slug": m.SLUG, "body": body}, {"slug": "jx-req-film", "body": "- 膜面：" + m.OLD}]


def test_patch_changes_exactly_those_two_places():
    pages = _pages()
    out = m.patch_snapshot(pages)
    assert out[1] == pages[1] and pages[0]["body"].count(m.OLD) == 1, "别的页、原来那份都不动"
    body = out[0]["body"]
    assert body.count(m.NEW) == 1 and body.count(m.NEW_BASIS) == 1
    assert "耐候密封胶（图纸上常写「硅酮耐候密封胶涂黑」）不是中空的结构胶，不写进这一行" in body
    assert body.endswith("挤掉了黑色结构胶）。")


def test_patch_twice_raises():
    """换过一次，旧的那半句（以「。」收尾）已经没有了，再换一次停下。"""
    with pytest.raises(AssertionError):
        m.patch_snapshot(m.patch_snapshot(_pages()))


def test_a_missing_rule_page_raises():
    with pytest.raises(AssertionError):
        m.patch_snapshot([{"slug": "jx-req-film", "body": m.OLD}])
