"""侧栏九项与全部页面 key 的对应（activity/nav_map.py，2026-09-24 明言大脑电脑版改版）。

锁三件事：每一个页面 key 打开时侧栏都知道亮哪一项（没有「开了一页、侧栏一项都不亮」）；
收进别处的页面亮它的归属项；过路页（Excel、表单）不改高亮。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from activity.nav_map import (  # noqa: E402
    FOLDED_OWNER,
    NAV_SECTIONS,
    SIDEBAR_KEYS,
    TRANSIENT,
    label_of,
    owner_of,
)
from activity.ui_actions import KNOWN_PAGES  # noqa: E402


def test_the_sidebar_is_what_the_user_asked_for() -> None:
    """用户定的：首页、资源、明言AI、整理、核对、知识库、客户、会话记录，最下面设置。
    2026-10-12 用户加了「待办」（「在侧边栏里面专门有一个地方可以管理待办事项」），摆在首页下面；
    2026-10-21 「报价」成了自己的一项（「报价应该是一个单独的功能」），摆在资源下面；
    2026-10-26 用户「侧边栏中报价功能放到文件和知识」：挪进「文件与知识」那一组，排在核对后面。
    2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见」：「AI审单」紧跟资源。
    2026-12-02 车间草稿本：「客户与拜访」后面一组「生产」，一项「车间」。"""
    labels = [label for _t, items in NAV_SECTIONS for _k, label, _i in items]
    assert labels == ["首页", "待办", "资源", "AI审单", "明言AI", "整理", "核对", "报价", "知识库", "客户", "会话记录",
                      "车间"]
    groups = {key: title for title, items in NAV_SECTIONS for key, _l, _i in items}
    assert groups["pricing"] == "文件与知识" and groups["orders"] == "" and groups["audit"] == ""
    assert groups["shop"] == "生产"
    assert SIDEBAR_KEYS[-1] == "settings" and label_of("settings") == "设置"
    assert label_of("orders") == "资源" and label_of("format") == "整理"


def test_every_known_page_lights_a_sidebar_item() -> None:
    for key in KNOWN_PAGES:
        assert owner_of(key, "home") in SIDEBAR_KEYS, f"打开「{key}」时侧栏一项都不亮"


def test_folded_pages_light_their_owner() -> None:
    assert FOLDED_OWNER == {"deliver": "orders", "dict": "kb", "about": "settings"}
    assert owner_of("pricing", "check") == "pricing", "报价 2026-10-21 起是侧栏上自己的一项"
    for key, owner in FOLDED_OWNER.items():
        assert owner_of(key, "check") == owner


def test_transient_pages_keep_the_current_highlight() -> None:
    assert TRANSIENT == {"excel", "form"}
    assert owner_of("excel", "check") == "check", "从核对页打开 Excel，侧栏仍亮着核对"
    assert owner_of("form", "orders") == "orders"
    assert owner_of("excel", "") == "orders", "没有来处时落在资源"


def test_unknown_key_lights_nothing() -> None:
    assert owner_of("no-such-page", "home") == ""
