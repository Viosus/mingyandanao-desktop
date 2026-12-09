# -*- coding: utf-8 -*-
"""订单助手的三个工具（2026-12-09，`bll/ai/assist_tools.py`）：`inbox_answer` 的闸门、要不要弹卡、卡上那一句、写进审单详情；
两个界面动作落到资源页哪一个 focus。临时 SQLite、真审单详情判法、零模型。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.ai import assist_tools  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_order  # noqa: E402


@pytest.fixture
def conn(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "assist_tools.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    oid = add_order(c, order_no="JX260101001", project="歇甲庄")
    cf = add_file(c, oid, "A合同.xls", doc_kind="contract")
    add_contract(c, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")

    class _Conn:
        """sqlite 的连接挂不上别的属性：包一层，带着这一单的编号，其余照转。"""

        def __init__(self, inner, order_id):
            self._inner = inner
            self.oid = order_id

        def __getattr__(self, name):
            return getattr(self._inner, name)

    yield _Conn(c, oid)
    c.close()


def _res(conn):
    from bll.inbox import actions

    res, _change = actions.evaluate(conn, conn.oid)
    assert res is not None and res.items
    return res


def _missing_text(res):
    return next(r for r in res.items if r.status == "missing" and r.spec.kind == "text")


def _choice(res):
    return next(r for r in res.items if r.spec.kind == "choice" and r.spec.options and not r.spec.detail
                and r.status in ("missing", "inferred", "conflict"))


def test_precheck_refuses_unknown_items_and_off_list_options(conn):
    res = _res(conn)
    choice = _choice(res)
    base = {"order_id": conn.oid}
    assert assist_tools.precheck_inbox_answer(conn, {**base, "answers": []}) == "没给要记的项"
    assert "没有「不存在的项」" in assist_tools.precheck_inbox_answer(
        conn, {**base, "answers": [{"key": "不存在的项", "value": "x"}]})
    said = assist_tools.precheck_inbox_answer(conn, {**base, "answers": [{"key": choice.spec.key, "value": "编出来的"}]})
    assert said.startswith(f"「{choice.spec.label}」只能选：")
    text = _missing_text(res)
    assert "不是可推断的项" in assist_tools.precheck_inbox_answer(
        conn, {**base, "answers": [{"key": text.spec.key, "action": "confirm"}]})
    assert assist_tools.precheck_inbox_answer(conn, {**base, "answers": [{"key": text.spec.label, "value": "王总"}]}) == ""


def test_new_answers_go_straight_in_and_changes_ask_first(conn):
    res = _res(conn)
    text = _missing_text(res)
    args = {"order_id": conn.oid, "answers": [{"key": text.spec.key, "value": "王总"}]}
    assert assist_tools.asks_inbox_answer(conn, args) is False           # 填空着的：只新增，直接做（2026-11-05）
    out = json.loads(assist_tools.inbox_answer(conn, args))
    assert f"「{text.spec.label}：王总」" in out["结果"]
    after = _res(conn)
    row = next(r for r in after.items if r.spec.key == text.spec.key)
    assert row.status == "manual" and row.value == "王总"
    # 改人答过的那一格、撤回、这一单不算缺：弹卡
    assert assist_tools.asks_inbox_answer(conn, {"order_id": conn.oid,
                                                 "answers": [{"key": text.spec.key, "value": "李总"}]}) is True
    assert assist_tools.asks_inbox_answer(conn, {"order_id": conn.oid,
                                                 "answers": [{"key": text.spec.key, "action": "clear"}]}) is True


def test_choice_answers_are_written_as_the_listed_option(conn):
    res = _res(conn)
    choice = _choice(res)
    option = choice.spec.options[-1]
    out = json.loads(assist_tools.inbox_answer(conn, {"order_id": conn.oid,
                                                      "answers": [{"key": choice.spec.key, "value": option}]}))
    assert option in out["结果"]
    from bll.inbox import answers

    cell = answers.load(conn, conn.oid)[choice.spec.key]
    assert cell["mode"] == "fill" and cell["value"] == option


def test_brief_names_the_order_and_each_item(conn):
    res = _res(conn)
    text = _missing_text(res)
    b = assist_tools.brief_inbox_answer(conn, {"order_id": conn.oid, "answers": [{"key": text.spec.key, "value": "王总"}]})
    assert b.said.endswith("。") and "审单详情记 1 项" in b.said and "order" not in b.said
    assert b.lines == (f"{text.spec.label}：王总",)
    empty = assist_tools.brief_inbox_answer(None, {})
    assert empty.said.endswith("。")


def test_ui_actions_land_on_the_resources_page():
    from activity import ui_actions

    assert ui_actions.resolve("contract_fill", {"order_id": 7}) == ("orders", {"order_id": 7, "focus": "fill_preview"}, "")
    assert ui_actions.resolve("contract_finalize", {"order_id": "7"}) == ("orders", {"order_id": 7, "focus": "finalize"},
                                                                         "")
    page, params, why = ui_actions.resolve("contract_fill", {"order_id": "abc"})
    assert page == "" and "不是一个数" in why


def test_the_three_tools_are_registered_in_the_orders_group():
    from bll.ai import tools
    from bll.ai.tool_names import TOOL_NAME_ZH

    for name in ("inbox_answer", "contract_fill", "contract_finalize"):
        assert tools.group_of(name) == "orders"
        assert TOOL_NAME_ZH[name]
    spec = next(t for t in (tools.TOOLS.values() if isinstance(tools.TOOLS, dict) else tools.TOOLS)
                if t.name == "contract_finalize")
    assert spec.readonly is False and spec.surface == "ui"          # 放进已制合同恒弹卡
