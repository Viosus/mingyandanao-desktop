"""项目卡片悬停时间线的那一串（2026-12-13，`bll/projects/timeline.py`）。纯函数，不连库、不开窗。

钉着：先后照下单日期（人填 > 文件夹名里的日子 > 订单上的 > 录入那天，没日子排最后）；箭头上那几个字从文件夹名里摘
（去掉开头的单据编号、日子、「玻璃」「提料单」这些叫法，括号里的留着）；开头编号一样、字是前一批的（或多接几个字）写「重发」，
开头编号里没数字的几批（几次「破损」）不算重发；人定的补单 / 送检名字里没说的接在前面；摘不出来写「第 N 批」；
看不见的那几批不摆；项目卡片的字；首页那一份拿掉项目卡片。
"""

from __future__ import annotations

from datetime import date

from bll.projects import timeline as tl
from bll.widgets import card_text


def _orders(*names, created="2026-12-13 10:00:00"):
    return {n + 1: {"project_name": name, "order_no": "", "order_date": "", "created_at": created}
            for n, name in enumerate(names)}


def _steps(orders, extra=None):
    extra = extra or {}
    members = [{"order_id": oid, **extra.get(oid, {})} for oid in orders]
    return tl.steps(members, orders)


def test_purpose_drops_the_code_dates_and_doc_words() -> None:
    assert tl.purpose_core("XX-AB509-1A#塔楼23~26F玻璃提料单20251021") == "1A#塔楼23~26F"
    assert tl.purpose_core("XX-AB003-送检玻璃提料单20251230") == "送检"
    assert tl.purpose_core("XX-AB202a 2A#(塔吊、人货梯)玻璃提料单20251217") == "2A# 塔吊、人货梯"
    assert tl.purpose_core("XX-AB302~305 2B#玻璃提料（大面）20250619") == "2B# 大面"
    # 区间的后一个数最多和前一个一样长：「502~5031A」是「502~503」接「1A」
    assert tl.purpose_core("XX-AB502~5031A#塔楼玻璃提料单20250617") == "1A#塔楼"
    assert tl.purpose_core("XX-AB-YT-003-1A#塔楼阳台栏杆玻璃提料单（送工地）20260325") == "1A#塔楼阳台栏杆 送工地"
    assert tl.purpose_core("XX-AB破损玻璃提料表头20260110") == "破损"
    assert tl.purpose_core("破损玻璃补单20251219") == "破损补单"
    assert tl.purpose_core("2026.12.16") == ""


def test_steps_are_ordered_by_order_date_with_its_sources() -> None:
    orders = _orders("XX-AB510 二期20251030", "XX-AB509 一期20251021", "没有日子的一批", "人填过的一批")
    orders[3]["created_at"] = ""
    orders[4]["order_date"] = "2025-09-01"
    steps = _steps(orders, {4: {"order_date": "2025-08-01"}})
    assert [s.order_id for s in steps] == [4, 2, 1, 3]
    assert [s.when_from for s in steps] == [tl.FROM_PERSON, tl.FROM_NAME, tl.FROM_NAME, ""]
    assert steps[0].when == date(2025, 8, 1)
    assert steps[-1].when is None and steps[-1].when_text == ""


def test_order_date_and_created_day_are_the_fallbacks() -> None:
    orders = _orders("一批", "两批")
    orders[1]["order_date"] = "2025-07-02"
    steps = _steps(orders)
    assert [(s.title, s.when, s.when_from) for s in steps] == [
        ("一批", date(2025, 7, 2), tl.FROM_ORDER), ("两批", date(2026, 12, 13), tl.FROM_CREATED)]


def test_a_resend_says_so_and_what_changed() -> None:
    steps = _steps(_orders("XX-AB402~405 2C#玻璃提料（除电梯 塔吊）20250617",
                           "XX-AB402~405 2C#玻璃提料（除电梯 塔吊）20250618(A版替换加工图）",
                           "XX-AB-101-1A#2~6F玻璃提料单（送工地）20260413",
                           "XX-AB-101-1A#2~6F玻璃提料单（送工地）20260415"))
    assert [s.purpose for s in steps] == ["2C# 除电梯 塔吊", "重发 A版替换加工图", "1A#2~6F 送工地", "重发"]


def test_batches_without_a_numbered_code_are_never_resends() -> None:
    steps = _steps(_orders("XX-AB破损玻璃提料表20260112", "XX-AB破损玻璃提料表20260118",
                           "XX-AB003-送检玻璃提料单20251230", "XX-AB004-送检玻璃提料单20260201"))
    assert [s.purpose for s in steps] == ["送检", "破损", "破损", "送检"]


def test_a_person_set_category_is_said_and_empty_names_get_a_number() -> None:
    orders = _orders("XX-AB701 2B#20251101", "XX-AB20251102", "XX-AB破损20251103")
    steps = _steps(orders, {1: {"category": "补单"}, 3: {"category": "补单"}})
    assert [s.purpose for s in steps] == ["补单 2B#", "第 2 批", "破损"]


def test_folders_one_cannot_see_are_not_steps() -> None:
    orders = _orders("一批20250101")
    steps = tl.steps([{"order_id": 1}, {"order_id": 99}, {"order_id": "坏的"}], orders)
    assert [s.order_id for s in steps] == [1]


def test_data_text_is_data_only() -> None:
    step = _steps(_orders("XX-AB509 2B#玻璃提料20251021"))[0]
    text = tl.data_text(step)
    assert "XX-AB509 2B#玻璃提料20251021" in text and "2025-10-21" in text and "包名" in text


def test_project_card_and_the_home_copy() -> None:
    steps = _steps(_orders("XX-AB509 一期20251021", "XX-AB510 二期20260313"))
    card = card_text.project_card({"key": "zq", "name": "某某城", "customer": "某某装饰", "contract_no": "HT-1"}, steps,
                                  today=date(2026, 12, 13))
    assert card.kind == "project" and card.key == "project:zq" and card.row is None
    assert card.lines == ("某某装饰", "合同号 HT-1")
    assert card.footer == "2 批 · 最近 3月13日"
    assert card_text.project_key_of(card.key) == "zq" and card_text.project_key_of(5) == ""
    empty = card_text.project_card({"key": "k"}, [])
    assert empty.title_missing and empty.footer == "0 批" and empty.lines == ("需方：未提供",)
    folders = card_text.folder_cards([{"id": 1, "order_no": "", "customer": "c", "project_name": "p",
                                       "order_date": "2026-12-01", "created_at": "2026-12-01 09:00:00"}],
                                     sort_key="order_no")
    mixed = card_text.with_projects(folders, [card])
    assert [it.kind for it in mixed] == ["header", "project", "header", "folder"]
    assert mixed[2].title == card_text.FOLDERS_HEADER
    assert card_text.without_projects(mixed) == folders
    assert card_text.with_projects(folders, []) == folders


def test_can_add_follows_the_new_folder_and_project_gates(monkeypatch) -> None:
    from bll.auth import features, limits
    from bll.formats import to_folder

    monkeypatch.setattr(to_folder, "can_new_folder", lambda ident=None: True)
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: True)
    monkeypatch.setattr(limits, "read_only", lambda ident=None: False)
    assert tl.can_add()
    monkeypatch.setattr(limits, "read_only", lambda ident=None: True)
    assert not tl.can_add()
    monkeypatch.setattr(limits, "read_only", lambda ident=None: False)
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "orders.projects")
    assert not tl.can_add()
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: True)
    monkeypatch.setattr(to_folder, "can_new_folder", lambda ident=None: False)
    assert not tl.can_add()
