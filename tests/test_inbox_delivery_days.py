# -*- coding: utf-8 -*-
"""提到天数就是交货期：交货日期 = 下单日期往后 N 天（2026-10-25 用户「现在假如提到天数，一定是交货日期的相关信息。
直接累加到订货日期就是交货日期了」）。

锁的：收件箱里「交货日期」写成「7天」「约 15 天」的证据换成算出来的日子（下单日期取合同 / 任务单上的，没有才用订单登记的）、
状态不变、依据写在 rule 里；加工要求里的「N 天」零模型就扫得到；下单日期不止一个或没有就不算、说一句；「3天前」「工作日」不算；
整理页转合同那一侧（`ai_form._lead_days_in`）写明「工期」的优先、没有才认别处的「N 天」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import llm_client  # noqa: E402
from bll.formats import ai_form  # noqa: E402
from bll.inbox import delivery_days, service  # noqa: E402
from bll.inbox.checklist import INFERRED, MANUAL, RECEIVED, Evidence  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_order, add_task_sheet, item, new_db  # noqa: E402


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def test_days_in_recognises_only_a_single_day_count() -> None:
    assert delivery_days.days_in("7天") == 7
    assert delivery_days.days_in("约 15 天") == 15
    assert delivery_days.days_in("10个天") == 10
    assert delivery_days.days_in("7天内") == 7
    for value in ("2026-10-27", "10月27日", "7～10 天", "3天前", "7个工作日", "", "15"):
        assert delivery_days.days_in(value) is None, value


def test_contract_order_date_wins_and_the_rule_says_how(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="甲", order_date="2026-10-20")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="甲", order_date="2026.8.14", requirements="1、精磨四边\n2、交货期约15天")
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    row = item(res, "delivery_date")
    assert row.status == RECEIVED and row.value == "2026-08-29"
    ev = row.evidences[0]
    assert "约15天" in ev.rule and "2026-08-14" in ev.rule and "15 天" in ev.rule
    assert "约15天" in ev.quote
    assert not any("没算出" in n for n in res.notes)


def test_order_row_date_is_the_fallback(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="甲", order_date="2026-10-20")
    found = [Evidence("delivery_date", "7天", kind=RECEIVED, source="聊天记录", by_model=True)]
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    out, notes = delivery_days.apply(found, data)
    assert out[0].value == "2026-10-27" and out[0].kind == RECEIVED and not notes


def test_no_or_conflicting_order_date_leaves_the_value_and_says_so(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="甲", order_date="")
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    out, notes = delivery_days.apply([Evidence("delivery_date", "7天", kind=MANUAL, source="人工")], data)
    assert out[0].value == "7天" and notes and "没算出" in notes[0]
    two = [Evidence("order_date", "2026-10-01", kind=RECEIVED, source="合同"),
           Evidence("order_date", "2026-10-05", kind=RECEIVED, source="任务单"),
           Evidence("delivery_date", "7天", kind=RECEIVED, source="聊天")]
    out, notes = delivery_days.apply(two, data)
    assert out[-1].value == "7天" and notes


def test_task_sheet_remark_days_are_scanned_without_a_model(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="甲", order_date="2026-10-20")
    add_task_sheet(conn, oid, remark="客户要求 10 天交货，3天前已打样")
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    row = item(res, "delivery_date")
    assert row.value == "2026-10-30" and row.status == RECEIVED, (row.status, row.value, row.note)


def test_contract_fill_prefers_written_lead_days_then_any_days() -> None:
    assert ai_form._lead_days_in("工期20天，另外3天前发过图") == {20}
    assert ai_form._lead_days_in("15超白钢化 2558*858=1 350元一平方出厂。保定代丽,7天。") == {7}
    assert ai_form._lead_days_in("含税含运费，大概10天能做好") == {10}          # 没写「工期」也认
    assert ai_form._lead_days_in("付款后7天内发货，质保365天") == {7, 365}        # 两个数：`_delivery_from_lead` 不填
    assert ai_form._lead_days_in("工期 20 天，质保 365 天，含税") == {20}       # 写明了工期的压过别处的
    when, said = ai_form._delivery_from_lead("2026-10-20", "大概10天能做好")
    assert when == "2026 年 10月 30日" and "10 天" in said
