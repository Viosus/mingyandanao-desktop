"""资源页按 AI 收件箱状态筛选 / 排序（离屏，2026-10-21，借鉴黑湖科技调研那一批）。

锁的是意图：
- 检索栏多一格「收件状态」：按「谁来补」那几组筛已经列出来的单（不重查库），筛过要写进「按…筛选」那一句
  （首页那句跟着说），清除一并清掉；
- 排序多一种「按收件状态」：要向客户要的在最前，组头写组名；
- 被这一格筛掉的单照样接着交给收件箱核对（不然还没算出来的永远停在「还没核对」）；
- 点名要看的一单被这一格挡住时清掉这一格，并说出来；
- 状态变了、按收件状态排 / 筛着时，攒一攒整份重摆。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_resources_page_offscreen import _page, _settle, _table_nos  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    p, ids, _db = _page(monkeypatch, tmp_path)
    chips = {ids["A"]: ("缺 2 项", "alarm", ""), ids["B"]: ("齐了", "ok", "")}
    monkeypatch.setattr(p._inbox, "chip", lambda oid: chips.get(int(oid), ("", "", "")))   # noqa: SLF001
    scanned: list = []
    monkeypatch.setattr(p._inbox, "scan", lambda order_ids: scanned.append(list(order_ids)))  # noqa: SLF001
    p.refresh()
    _settle()
    p.ids, p.chips, p.scanned = ids, chips, scanned
    yield p
    p.close()
    p.deleteLater()
    _settle()


def _pick(page, group: str) -> None:
    combo = page._f_inbox                                   # noqa: SLF001
    combo.setCurrentIndex(combo.findData(group))
    _settle()


def test_the_inbox_filter_lists_only_that_group_and_says_so(page) -> None:
    assert sorted(_table_nos(page)) == ["JX-A", "JX-B", "JX-C"]
    _pick(page, "ask")
    assert _table_nos(page) == ["JX-A"]
    note = page._orders_note.text()                         # noqa: SLF001
    assert "收件状态「要向客户要的」" in note and note.startswith("按 ")
    assert page.feed_state()["filter_note"] == note and page.feed_state()["count"] == 1
    # 筛掉的两单照样交给收件箱接着核对（排在屏幕上那一张后面）
    page.refresh()
    _settle()
    assert page.scanned[-1][0] == page.ids["A"]
    assert set(page.scanned[-1]) == {page.ids["A"], page.ids["B"], page.ids["C"]}
    page._clear_filters()                                   # noqa: SLF001
    _settle()
    assert sorted(_table_nos(page)) == ["JX-A", "JX-B", "JX-C"]
    assert page._f_inbox.currentData() == ""                # noqa: SLF001
    assert "收件状态" not in page._orders_note.text()       # noqa: SLF001


def test_sorting_by_inbox_puts_what_to_ask_first_with_group_headers(page) -> None:
    page.set_sort("inbox", remember=False)
    assert _table_nos(page) == ["JX-A", "JX-C", "JX-B"]     # 红 → 还没核对 → 齐了
    heads = [it.title for it in page._folder_model.items() if not it.is_card]   # noqa: SLF001
    assert heads == ["要向客户要的", "还没核对", "齐了"]


def test_a_named_order_hidden_by_the_inbox_filter_clears_it_and_says_so(page) -> None:
    _pick(page, "ask")
    ok, said = page._ensure_visible(page.ids["B"])          # noqa: SLF001
    assert ok and "收件状态" in said
    assert page._f_inbox.currentData() == ""                # noqa: SLF001
    assert "JX-B" in _table_nos(page)


def test_a_status_change_regroups_after_a_short_wait(page) -> None:
    page.set_sort("inbox", remember=False)
    page.chips[page.ids["B"]] = ("缺 1 项", "alarm", "")
    page._on_inbox_changed(page.ids["B"])                   # noqa: SLF001
    assert page._inbox_refill_timer.isActive()              # noqa: SLF001
    page._inbox_refill_timer.timeout.emit()                 # noqa: SLF001 - 不真等 0.8 秒
    _settle()
    assert set(_table_nos(page)[:2]) == {"JX-A", "JX-B"} and _table_nos(page)[2] == "JX-C"


def test_without_inbox_sort_or_filter_a_status_change_does_not_refill(page) -> None:
    page._on_inbox_changed(page.ids["B"])                   # noqa: SLF001
    assert not page._inbox_refill_timer.isActive()          # noqa: SLF001
