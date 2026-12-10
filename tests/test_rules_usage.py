# -*- coding: utf-8 -*-
"""全公司共享的规则效果账（`bll/rules/usage.py`，2026-10-09）。

钉住的口径：本机回执是真身，补传只补新的、一行不重；老回执里的 `db:N` 换成搬家后的 `rule:M`；
每一行按规则按版本记下查没查、没守住、改好没有（2026-10-15 起数账 `tally` 随界面上那一句效果账删了）。
2026-11-15 起按库分开：回执标着「库」，只补这个库的；没标的老回执只归接了老记账的那一家。
"""

from __future__ import annotations

import json

import pytest

from bll.rules import usage


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "usage.db")
    yield c
    c.close()


def _key():
    from bll.store.db_identity import db_key

    return db_key()


def _receipt(at, rules, vers, *, ran=False, bad=(), left=(), db="this"):
    row = {"时间": at, "单据": "contract", "带了哪几条规则": list(rules), "规则版本": dict(vers)}
    if db == "this":
        row["库"] = _key()
    elif db is not None:
        row["库"] = db
    if ran:
        row["复查"] = {"跑了": True, "查了几条": len(rules), "第一遍没守住": list(bad), "改完还剩": list(left)}
    return row


def _write(rows, *, append=False):
    from bll.formats.convert_log import log_path

    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a" if append else "w", encoding="utf-8-sig", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_sync_adds_only_new_rows_and_maps_old_ids(conn):
    conn.execute("INSERT INTO rules(id, slug, owner, status, legacy_ids) VALUES(12, 'a', '', 'confirmed', '12,15')")
    conn.commit()
    _write([_receipt("2026-10-09 10:00:00", ["db:15", "shipped:rules/fmt-x"], {"db:15": "aaa"},
                     ran=True, bad=["db:15"], left=[]),
            _receipt("2026-10-09 10:00:00", ["db:15"], {"db:15": "aaa"})])
    n, why = usage.sync(conn, actor="甲")
    assert (n, why) == (3, "")
    refs = [r[0] for r in conn.execute("SELECT ref FROM rule_usage ORDER BY id").fetchall()]
    assert refs == ["rule:12", "shipped:rules/fmt-x", "rule:12"], "搬家前的 db:15 认成 rule:12"
    assert usage.sync(conn) == (0, ""), "补过的不再补"
    _write([_receipt("2026-10-09 10:00:00", ["db:15"], {"db:15": "bbb"})], append=True)
    assert usage.sync(conn)[0] == 1, "同一秒里多出来的那一行也补上"


def test_sync_records_checked_violated_and_fixed_per_rule_and_version(conn):
    """库里的统计照记（2026-10-15 起界面上不再摆效果账、`tally` 删了，补传那一半不动）。"""
    _write([_receipt("2026-10-09 10:00:00", ["rule:1"], {"rule:1": "v1"}, ran=True, bad=["rule:1"], left=[]),
            _receipt("2026-10-09 11:00:00", ["rule:1"], {"rule:1": "v1"}, ran=True, bad=["rule:1"],
                     left=["rule:1"]),
            _receipt("2026-10-09 12:00:00", ["rule:1"], {"rule:1": "v2"})])
    usage.sync(conn)
    rows = [tuple(r) for r in conn.execute("SELECT fp, checked, violated, fixed FROM rule_usage WHERE ref = 'rule:1'"
                                           " ORDER BY id").fetchall()]
    assert rows == [("v1", 1, 1, 1), ("v1", 1, 1, 0), ("v2", 0, 0, 0)]
    assert not hasattr(usage, "tally")


def test_other_companies_receipts_are_never_uploaded_here(conn):
    """同一台电脑先后登录几家公司（2026-11-15）：别家的回执（规则编号是那家库里的）不补进这一家的库。"""
    _write([_receipt("2026-11-15 10:00:00", ["rule:7"], {"rule:7": "x"}, db="别家的库"),
            _receipt("2026-11-15 10:00:01", ["rule:8"], {"rule:8": "y"})])
    assert usage.sync(conn) == (1, "")
    refs = [r[0] for r in conn.execute("SELECT ref FROM rule_usage").fetchall()]
    assert refs == ["rule:8"]
    _write([_receipt("2026-11-15 10:00:02", ["rule:9"], {"rule:9": "z"}, db="别家的库")], append=True)
    assert usage.sync(conn) == (0, ""), "游标走过别家的行，但一行都不补"


def test_untagged_old_receipts_belong_only_to_whoever_takes_over_the_old_ledger(conn, tmp_path):
    from bll.config import data_root

    old = data_root() / "knowledge" / usage.STATE_FILE
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(json.dumps({"at": "2026-11-01 09:00:00", "n": 1}), encoding="utf-8")
    _write([_receipt("2026-11-01 09:00:00", ["rule:1"], {"rule:1": "a"}, db=None),
            _receipt("2026-11-02 09:00:00", ["rule:2"], {"rule:2": "b"}, db=None)])
    assert usage.sync(conn) == (1, ""), "接了老记账：从老游标往后补没标库的老回执"
    assert not old.exists(), "老记账收起来了，别家不会再接"
    assert list(old.parent.glob(usage.STATE_FILE + ".claimed-*"))


def test_a_company_without_the_old_ledger_skips_untagged_receipts(conn):
    _write([_receipt("2026-11-02 09:00:00", ["rule:2"], {"rule:2": "b"}, db=None),
            _receipt("2026-11-15 09:00:00", ["rule:3"], {"rule:3": "c"})])
    assert usage.sync(conn) == (1, "")
    assert [r[0] for r in conn.execute("SELECT ref FROM rule_usage").fetchall()] == ["rule:3"]
