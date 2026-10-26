# -*- coding: utf-8 -*-
"""AI 收件箱认出客户名之后：对上档案 / 简写记别名 / 散户先问 / 对不上建档（2026-10-25，`bll/inbox/customer_link.py`）。

锁的：
- 简写：结论里说一句、交结论那一刻把这一单的几种写法记成那一家的别名，下一次逐字对上、不再说；
- 散户写法：「客户名称」那一行从「已收到」改成「可推断」（页签上要人确认），卡片上多一项待确认；人确认了才建档；
  人自己填的名字算定了；
- 对不上：建档（来源「AI收件箱」）、别的写法记成别名、更改记录一笔；幂等；
- 可能是哪几家：只摆出来，一个字不写；
- 开关关着不建档不记别名；像测试单的名字不建档、不说。
全程临时库、零模型。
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
from bll.inbox import answers, customer_link, service  # noqa: E402
from bll.inbox.checklist import CONFIRMED, INFERRED, RECEIVED  # noqa: E402
from bll.store import customer_match as cm  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_order, item, new_db  # noqa: E402


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def _customers(conn):
    return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT name, source, aliases_json FROM customers")}


def _changes(conn):
    return [(r[0], r[1], r[2]) for r in conn.execute("SELECT action, field, new_value FROM change_log ORDER BY id")]


def _seed_customer(conn, name="山东冠鲁建设集团有限公司"):
    conn.execute("INSERT INTO customers(name, aliases_json, source) VALUES(?,?,?)", (name, "[]", "manual"))
    conn.commit()


def _evaluate(conn, oid):
    return service.evaluate(conn, oid, model_evidence=[], plant={})


def test_abbreviation_is_said_then_recorded_as_alias(tmp_path) -> None:
    conn = new_db(tmp_path)
    _seed_customer(conn)
    oid = add_order(conn, customer="冠鲁")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="山东冠鲁玻璃")
    res = _evaluate(conn, oid)
    link = res.customer_link
    assert (link.kind, link.customer, link.name) == (cm.ABBREV, "山东冠鲁建设集团有限公司", "山东冠鲁玻璃")
    assert link.aliases == ["冠鲁"]
    assert "简写" in link.said and link.said in res.notes
    assert item(res, "customer").status == RECEIVED            # 简写不是散户写法，不改状态
    said = customer_link.sync(conn, res)
    assert "别名" in said and said in res.notes and link.said not in res.notes
    assert _customers(conn)["山东冠鲁建设集团有限公司"][1] == '["山东冠鲁玻璃", "冠鲁"]'
    assert [c[0] for c in _changes(conn)] == ["customer_alias", "customer_alias"]
    # 下一次逐字对上：不说、不写
    again = _evaluate(conn, oid)
    assert again.customer_link.kind == cm.EXACT and not again.customer_link.said
    assert customer_link.sync(conn, again) == "" and len(_changes(conn)) == 2


def test_walkin_name_is_asked_then_created_when_confirmed(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="保定代丽", project="")
    res = _evaluate(conn, oid)
    row = item(res, "customer")
    assert row.status == INFERRED and "散户写法" in row.note and res.tally.to_confirm >= 1
    assert res.customer_link.kind == cm.WALKIN and not res.customer_link.confirmed
    assert customer_link.sync(conn, res) == "" and not _customers(conn)       # 没确认不建
    answers.confirm(conn, oid, "customer", row.value)
    res = _evaluate(conn, oid)
    assert item(res, "customer").status == CONFIRMED and res.customer_link.confirmed
    said = customer_link.sync(conn, res)
    assert said.startswith("已新建客户档案「保定代丽」")
    assert _customers(conn)["保定代丽"][0] == customer_link.SOURCE
    assert ("create_customer", "客户名称", "保定代丽") in _changes(conn)
    # 建了档：下一次逐字对上，那一行回到「已收到」
    again = _evaluate(conn, oid)
    assert again.customer_link.kind == cm.EXACT and item(again, "customer").status == RECEIVED


def test_a_name_typed_by_a_person_counts_as_confirmed(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="", project="")
    answers.fill(conn, oid, "customer", "青县王明")
    res = _evaluate(conn, oid)
    assert res.customer_link.kind == cm.WALKIN and res.customer_link.confirmed
    assert customer_link.sync(conn, res).startswith("已新建客户档案「青县王明」")


def test_unknown_company_is_created_with_its_other_writings_as_aliases(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="廊坊顺捷", project="")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="廊坊顺捷门窗有限公司")
    res = _evaluate(conn, oid)
    assert res.customer_link.kind == cm.NEW and res.customer_link.name == "廊坊顺捷门窗有限公司"
    assert "还没有档案" in res.customer_link.said
    said = customer_link.sync(conn, res)
    assert "廊坊顺捷门窗有限公司" in said and "廊坊顺捷" in said
    got = _customers(conn)
    assert got["廊坊顺捷门窗有限公司"] == (customer_link.SOURCE, '["廊坊顺捷"]')
    # 幂等：再交一次什么都不做
    assert customer_link.sync(conn, _evaluate(conn, oid)) == ""
    assert sum(1 for c in _changes(conn) if c[0] == "create_customer") == 1


def test_ambiguous_names_are_listed_and_nothing_is_written(tmp_path) -> None:
    conn = new_db(tmp_path)
    _seed_customer(conn, "山东冠鲁建设集团有限公司")
    _seed_customer(conn, "冠鲁")
    oid = add_order(conn, customer="山东冠鲁玻璃", project="")
    res = _evaluate(conn, oid)
    assert res.customer_link.kind == cm.AMBIGUOUS and set(res.customer_link.candidates) == {"山东冠鲁建设集团有限公司", "冠鲁"}
    assert any("可能是" in n for n in res.notes)
    assert customer_link.sync(conn, res) == "" and len(_customers(conn)) == 2


def test_junk_and_switch_off(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="测试客户", project="")
    res = _evaluate(conn, oid)
    assert res.customer_link.kind == cm.JUNK and not res.customer_link.said
    assert customer_link.sync(conn, res) == "" and not _customers(conn)
    oid2 = add_order(conn, order_no="JX260814052", customer="廊坊顺捷门窗有限公司", project="")
    res2 = _evaluate(conn, oid2)
    assert res2.customer_link.kind == cm.NEW
    monkeypatch.setattr(cm, "load_params", lambda cfg=None: dict(cm.DEFAULTS, auto_create=False))
    assert customer_link.sync(conn, res2) == "" and not _customers(conn)


def test_no_customer_name_means_no_link(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, customer="", project="")
    res = _evaluate(conn, oid)
    assert res.customer_link is None and customer_link.sync(conn, res) == ""
