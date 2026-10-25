"""`tools/erp_assistant_folders_to_jx.py`（2026-10-24）：插件按合同建的老文件夹改挂 JX。

用户拍板「能定的自动改，其余等人指定」：只绑一张 JX 的 S 文件夹填那个号，绑几张 / 没绑的不动；JX 文件夹补 `order_no`。
用临时 SQLite 造插件那几张表的形状（`erpf_assistant_bindings` 单机库本来没有，这里照共库建一张同名的）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import erp_assistant_folders_to_jx as tool  # noqa: E402

from bll.store import db, order_ops  # noqa: E402

HOST, CO = "bjjxqc.lkderp.com", "01"


def _ref(kind: str, no: str) -> str:
    return f"{HOST}|{CO}|{kind}|{no}"


def _folder(conn, kind: str, no: str, **extra) -> int:
    cur = conn.execute(
        "INSERT INTO orders(customer, project_name, status, source, external_ref, doc_no, order_no, contract_no)"
        " VALUES(?, ?, 'draft', 'erp-assistant', ?, ?, ?, ?)",
        (extra.get("customer", "甲"), "", _ref(kind, no), no, extra.get("order_no", ""), extra.get("contract_no", "")))
    return int(cur.lastrowid)


def _bind(conn, jx: str, s: str) -> None:
    conn.execute("INSERT INTO erpf_assistant_bindings(source_ref, target_ref) VALUES(?, ?)", (_ref("order", jx), _ref("contract", s)))


def _db():
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE erpf_assistant_bindings(source_ref TEXT, target_ref TEXT)")
    conn.execute("ALTER TABLE files ADD COLUMN entity_ref TEXT NOT NULL DEFAULT ''")
    return conn


def test_plan_splits_folders_into_fill_and_keep():
    conn = _db()
    one = _folder(conn, "contract", "S2608040001")          # 只绑一张 → 填
    _bind(conn, "JX260804001", "S2608040001")
    none = _folder(conn, "contract", "S2608040002")         # 没绑 → 不动
    many = _folder(conn, "contract", "S2608040003")         # 绑两张 → 不动
    _bind(conn, "JX260804003", "S2608040003")
    _bind(conn, "jx260804004.1", "S2608040003")
    jx = _folder(conn, "order", "JX260804005")              # JX 文件夹、号只在 doc_no → 填
    taken = _folder(conn, "contract", "S2608040006")        # 绑的那张 JX 已在电脑版的单上 → 不动
    _bind(conn, "JX260804006", "S2608040006")
    order_ops.create_order(conn, customer="乙", order_no="JX260804006")
    done = _folder(conn, "order", "JX260804007", order_no="JX260804007")   # 已有号 → 不动
    conn.commit()

    items = {i["id"]: i for i in tool.plan(conn)}
    assert items[one]["action"] == "fill" and items[one]["no"] == "JX260804001" and items[one]["jx_list"] == ["JX260804001"]
    assert items[none]["action"] == "keep" and "没有绑" in items[none]["why"]
    assert items[many]["action"] == "keep" and "绑着 2 张" in items[many]["why"] and "JX260804004" in items[many]["why"]
    assert items[jx]["action"] == "fill" and items[jx]["no"] == "JX260804005"
    assert items[taken]["action"] == "keep" and "已在编号" in items[taken]["why"]
    assert items[done]["action"] == "keep" and "已有订单号" in items[done]["why"]


def test_apply_fills_numbers_moves_refs_and_leaves_the_rest(capsys):
    conn = _db()
    one = _folder(conn, "contract", "S2608040001", contract_no="")
    _bind(conn, "JX260804001", "S2608040001")
    conn.execute("INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status, parsed_json, entity_ref)"
                 " VALUES(?, 'a', 'a.xls', '', 'xls', 'ok', '{}', ?)", (one, _ref("contract", "S2608040001")))
    none = _folder(conn, "contract", "S2608040002")
    jx = _folder(conn, "order", "JX260804005")
    conn.commit()

    done, failed = tool.apply(conn, tool.plan(conn))
    assert (done, failed) == (2, 0)
    row = dict(conn.execute("SELECT order_no, contract_no, external_ref FROM orders WHERE id = ?", (one,)).fetchone())
    assert row == {"order_no": "JX260804001", "contract_no": "JX260804001", "external_ref": _ref("order", "JX260804001")}
    assert conn.execute("SELECT entity_ref FROM files WHERE order_id = ?", (one,)).fetchone()["entity_ref"] == _ref("order", "JX260804001")
    kept = dict(conn.execute("SELECT order_no, external_ref FROM orders WHERE id = ?", (none,)).fetchone())
    assert kept == {"order_no": "", "external_ref": _ref("contract", "S2608040002")}
    assert conn.execute("SELECT order_no FROM orders WHERE id = ?", (jx,)).fetchone()["order_no"] == "JX260804005"
    logged = conn.execute("SELECT COUNT(*) AS n FROM change_log WHERE action = 'set_order_no'").fetchone()["n"]
    assert logged == 2
    out = capsys.readouterr().out
    assert "JX260804001" in out and "1 份文件改挂订单键" in out
    # 再跑一遍什么都不改（号都有了）
    assert tool.apply(conn, tool.plan(conn)) == (0, 0)


def test_dry_run_writes_nothing(monkeypatch, capsys):
    conn = _db()
    one = _folder(conn, "contract", "S2608040001")
    _bind(conn, "JX260804001", "S2608040001")
    conn.commit()
    class _NoClose:                                  # main() 跑完会 close，这里还要接着查库
        def __getattr__(self, name):
            return getattr(conn, name)

        def close(self):
            pass

    monkeypatch.setattr(tool, "_connect", lambda: _NoClose())
    assert tool.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "会改 1 个" in out and "填订单号 JX260804001" in out and "一个字都没写" in out
    assert conn.execute("SELECT order_no FROM orders WHERE id = ?", (one,)).fetchone()["order_no"] == ""
    assert tool.main([]) == 2
