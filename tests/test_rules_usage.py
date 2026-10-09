# -*- coding: utf-8 -*-
"""全公司共享的规则效果账（`bll/rules/usage.py`，2026-10-09）。

钉住的口径：本机回执是真身，补传只补新的、一行不重；老回执里的 `db:N` 换成搬家后的 `rule:M`；
数账按规则按版本，读不出库退回本机那份并说是本机的。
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


def _receipt(at, rules, vers, *, ran=False, bad=(), left=()):
    row = {"时间": at, "单据": "contract", "带了哪几条规则": list(rules), "规则版本": dict(vers)}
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


def test_tally_counts_by_rule_and_version(conn):
    _write([_receipt("2026-10-09 10:00:00", ["rule:1"], {"rule:1": "v1"}, ran=True, bad=["rule:1"], left=[]),
            _receipt("2026-10-09 11:00:00", ["rule:1"], {"rule:1": "v1"}, ran=True, bad=["rule:1"],
                     left=["rule:1"]),
            _receipt("2026-10-09 12:00:00", ["rule:1"], {"rule:1": "v2"})])
    usage.sync(conn)
    got, where = usage.tally(conn)
    assert where == "全公司"
    v1 = got["rule:1"].versions["v1"]
    assert (v1.carried, v1.reviewed, v1.breached, v1.left) == (2, 2, 2, 1)
    assert got["rule:1"].versions["v2"].carried == 1


def test_tally_falls_back_to_this_machine_when_the_table_cannot_be_read(tmp_path):
    import sqlite3

    raw = sqlite3.connect(tmp_path / "bare.db")
    raw.row_factory = sqlite3.Row
    _got, where = usage.tally(raw)
    assert where == "本机"
    raw.close()
