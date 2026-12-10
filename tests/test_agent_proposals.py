# -*- coding: utf-8 -*-
"""agent 层第 3 步：事件驱动的提议（`bll/agent/proposals.py`、`pipeline.after_import` 的接线，2026-11-08）。

要钉住的：提议只在缺重要项 / 有冲突 / 核出错误时有；字照收件箱与核对的结论拼、一个数不编；一单一种事一个人只提一次
（账在公司库）；缺的项换了算新的一件事；开关关着不提；核对接力报错时把提议带回来。零联网。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.agent import proposals  # noqa: E402
from bll.inbox import service  # noqa: E402
from bll.inbox.checklist import CONFLICT, MISSING, RECEIVED, ItemSpec, Tally  # noqa: E402
from bll.store import db  # noqa: E402

ORDER = {"id": 12, "order_no": "JX260814015", "customer": "山东冠鲁", "project_name": "A 地块"}


def _item(key, label, status, *, important=False, required=True):
    return SimpleNamespace(spec=ItemSpec(key=key, no=1, label=label, important=important, required=required),
                           status=status, effective_required=required, excused_kind="")


def _res(items, *, files=("f",), done=False, reading=False, **tally):
    res = service.InboxResult(order_id=12, order=ORDER, tally=Tally(**tally), files=list(files))
    res.items = items
    res.final_files = ["c"] if done else []
    res.reading = reading
    return res


def test_missing_important_items_become_one_todo_naming_them():
    res = _res([_item("tel", "联系人电话", MISSING, important=True), _item("deliver", "交货日期", MISSING, important=True),
                _item("edge", "磨边", MISSING, required=False), _item("qty", "数量", RECEIVED)],
               missing=2, important_missing=2)
    p = proposals.from_inbox(res, ORDER)
    assert p is not None and p.kind == proposals.KIND_INBOX
    assert p.title == "订单号「JX260814015」：向客户要 联系人电话、交货日期"
    assert p.key == "inbox:important:deliver,tel"


def test_conflicts_are_proposed_only_when_nothing_important_is_missing():
    res = _res([_item("tel", "联系人电话", CONFLICT)], conflict=1)
    p = proposals.from_inbox(res, {"order_no": "", "customer": "甲", "project_name": "乙"})
    assert p.title == "「甲 · 乙」这一单（订单号未提供）：联系人电话 两份资料说得不一样，核一下哪个对"
    assert p.key == "inbox:conflict:tel"


def test_nothing_is_proposed_when_complete_done_reading_or_only_optional_missing():
    assert proposals.from_inbox(_res([_item("qty", "数量", RECEIVED)]), ORDER) is None
    assert proposals.from_inbox(_res([_item("tel", "电话", MISSING, important=True)], missing=1, important_missing=1,
                                     done=True), ORDER) is None
    assert proposals.from_inbox(_res([_item("tel", "电话", MISSING, important=True)], missing=1, important_missing=1,
                                     reading=True), ORDER) is None
    assert proposals.from_inbox(_res([_item("tel", "电话", MISSING)], missing=1), ORDER) is None, "缺的不重要不提"
    assert proposals.from_inbox(_res([_item("tel", "电话", MISSING, important=True)], files=(), missing=1,
                                     important_missing=1), ORDER) is None, "文件夹里一份文件都没有不提"
    assert proposals.from_inbox(None, ORDER) is None


def test_check_errors_become_a_todo_and_zero_does_not():
    assert proposals.from_check(ORDER, 12, 0) is None
    p = proposals.from_check(ORDER, 12, 3)
    assert p.title == "订单号「JX260814015」：核对出 3 处错误要处理" and p.key == "check:errors:3"
    for bad in ("→", "请", "点「"):
        assert bad not in p.title


def _conn(tmp_path):
    conn = db.connect(str(tmp_path / "p.db"))
    conn.execute("INSERT INTO orders(id, order_no, customer, project_name) VALUES(12, 'JX260814015', '山东冠鲁', 'A 地块')")
    conn.commit()
    return conn


def test_the_same_thing_is_offered_once_per_person_and_order(tmp_path, monkeypatch):
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    conn = _conn(tmp_path)
    res = _res([_item("tel", "联系人电话", MISSING, important=True)], missing=1, important_missing=1)
    first = proposals.offer_inbox(conn, res)
    assert [p.title for p in first] == ["订单号「JX260814015」：向客户要 联系人电话"]
    assert proposals.offer_inbox(conn, res) == [], "同一个人同一单同一件事不再提"
    row = conn.execute("SELECT form_key, order_id, values_json FROM form_drafts").fetchone()
    assert row["form_key"] == "agent-proposal" and row["order_id"] == 12 and "zhy" in row["values_json"]
    # 缺的项换了 = 新的一件事；别人也各提一次
    res2 = _res([_item("tel", "联系人电话", MISSING, important=True), _item("deliver", "交货日期", MISSING, important=True)],
                missing=2, important_missing=2)
    assert len(proposals.offer_inbox(conn, res2)) == 1
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "lq")
    assert len(proposals.offer_inbox(conn, res)) == 1
    assert conn.execute("SELECT COUNT(*) FROM form_drafts").fetchone()[0] == 1, "一单一行"
    conn.close()


def test_the_switch_turns_proposals_off(tmp_path, monkeypatch):
    from bll import config

    conn = _conn(tmp_path)
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"proposals": False}})
    res = _res([_item("tel", "联系人电话", MISSING, important=True)], missing=1, important_missing=1)
    assert proposals.offer_inbox(conn, res) == [] and proposals.offer_check(conn, 12, 3) == []
    assert conn.execute("SELECT COUNT(*) FROM form_drafts").fetchone()[0] == 0
    conn.close()


def test_said_counts_what_was_made():
    assert proposals.said([]) == ""
    one = proposals.Proposal(proposals.KIND_CHECK, "k", "订单号「X」：核对出 3 处错误要处理", 1)
    assert proposals.said([one]) == "已记一条待办：订单号「X」：核对出 3 处错误要处理"
    assert proposals.said([one.to_dict(), one.to_dict()]).startswith("已记 2 条待办：")


def test_the_pipeline_brings_a_proposal_back_when_the_check_has_errors(tmp_path, monkeypatch):
    from bll.workflow import pipeline

    conn = _conn(tmp_path)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    monkeypatch.setattr("bll.check.from_db.run_check_from_db", lambda c, oid: (77, "核了"))
    for i in range(2):                                     # 核对记录 77 下直接插两条错误
        conn.execute("INSERT INTO check_findings(check_run_id, rule_id, severity, message, dismissed)"
                     " VALUES(77, 'r', 'error', ?, 0)", (f"错 {i}",))
    conn.commit()
    out = pipeline.after_import(conn, 12)
    assert out.order_id == 12 and out.errors == 2
    assert [p["title"] for p in out.proposals] == ["订单号「JX260814015」：核对出 2 处错误要处理"]
    assert pipeline.after_import(conn, 12).proposals == [], "第二次同样的错误数不再提"
    conn.close()
