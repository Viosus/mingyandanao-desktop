# -*- coding: utf-8 -*-
"""整理页转合同：需方像「地区 + 姓名」的散户写法时，缺漏确认窗里问一句是不是客户名称（2026-10-25）。

用户原话：「散户的名称格式是地区+姓名，遇到这个格式的输入时自动问用户这是不是客户名称。」

锁的：`form_check.verify` 不清那一格（「保定代丽」在聊天单上常常就是需方）、只在 `asks` 里登记；公司名、人在临时信息里
写过的名字不问；`any_export._plan_asks` 把它摆进确认窗、那个名字在下拉里；开关关着不问。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.formats import form_check  # noqa: E402

_CHAT = ("【第 1 份 / 共 1 份：聊天截图.png】\n"
         "15+瓷白+15双白玻夹胶，尺寸2558*858=1，精磨四边不钢化，350元一平方出厂。保定代丽 13800000000,7天。\n")


def test_a_walkin_name_is_kept_and_asked() -> None:
    obj = {"customer": "保定代丽"}
    rep = form_check.verify(obj, _CHAT, layout_key="contract")
    assert obj["customer"] == "保定代丽" and rep.cleared == 0
    assert rep.asks == [("customer", "需方", ["保定代丽"])]
    assert any("散户写法" in f and "保定" in f for f in rep.flags)


def test_a_company_name_is_not_asked() -> None:
    obj = {"customer": "北京江河幕墙股份有限公司"}
    rep = form_check.verify(obj, _CHAT + "需方：北京江河幕墙股份有限公司\n", layout_key="contract")
    assert not rep.asks


def test_a_name_written_in_the_notes_is_not_asked() -> None:
    obj = {"customer": "保定代丽"}
    text = _CHAT + "【第 2 份 / 共 2 份：临时信息】\n客户名称：保定代丽\n"
    rep = form_check.verify(obj, text, layout_key="contract")
    assert not rep.asks and obj["customer"] == "保定代丽"


def test_switch_off() -> None:
    obj = {"customer": "保定代丽"}
    rep = form_check.verify(obj, _CHAT, layout_key="contract", cfg={"verify": {"walkin_customer_ask": False}})
    assert not rep.asks


def test_plan_asks_puts_the_name_in_the_choices() -> None:
    from bll.formats import any_export
    from bll.formats.excel_layouts import load_layout

    layout = load_layout("contract")
    assert layout.ok
    form = SimpleNamespace(values={"customer": "保定代丽", "project_name": "x"}, twice=None, program_asks=[],
                           soft_asks=[("customer", "需方", ["保定代丽"])])
    asks = any_export._plan_asks(form, layout)
    keys = [k for k, _l, _v in asks]
    assert keys.count("customer") == 1
    label = next(l for k, l, _v in asks if k == "customer")
    assert label                                              # 模板上那一格的名字
    # 值填着（不清），确认窗里空着开、名字在下拉里
    assert next(v for k, _l, v in asks if k == "customer") == ""
