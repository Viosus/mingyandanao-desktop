# -*- coding: utf-8 -*-
"""tools/rules_black_spacer_20261217.patch_snapshot 的离线自检（不连库）。页是现造的：真快照在 docs/比对组（不进 git），
规则写进公司库、留底刷新以后旧半句就没了。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import rules_black_spacer_20261217 as m  # noqa: E402


def _pages() -> list[dict]:
    return [{"slug": m.SLUG, "body": "产品名称照全称写：\n- 中空层：" + m.OLD + "原件把 Low-E 敲成「L0W-E」的照原件写。"},
            {"slug": "jx-config-word-black-spacer", "body": "产品名称里的「黑色铝条」，程序写成「黑铝」。"}]


def test_patch_changes_exactly_that_half_sentence():
    pages = _pages()
    out = m.patch_snapshot(pages)
    assert out[1] == pages[1] and pages[0]["body"].count(m.OLD) == 1, "别的页、原来那份都不动"
    assert out[0]["body"] == pages[0]["body"].replace(m.OLD, m.NEW)
    assert "只在备注、图上、说明里写了黑色铝条的，写进加工要求的中空那一行" in out[0]["body"]


def test_patch_twice_raises():
    with pytest.raises(AssertionError):
        m.patch_snapshot(m.patch_snapshot(_pages()))
