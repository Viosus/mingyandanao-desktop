"""报价算法金标准（`bll/quote_core/golden_cases.json`）：销售服务端那一份跑同一组用例，两边逐分相同。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.quote_core.golden import check_all, load_cases  # noqa: E402


def test_golden_cases_all_pass():
    assert check_all() == []


def test_golden_cases_are_not_trivially_empty():
    cases = load_cases()["cases"]
    assert len(cases) >= 8
    assert all(c.get("expect") for c in cases)
