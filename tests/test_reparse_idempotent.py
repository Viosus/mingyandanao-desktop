"""`tools/reparse_files.py --apply` 反复跑必须幂等（2026-09-08）。

为什么要有这个文件
------------------
解析器改好之后要拿归档副本重解析已登记的文件，这条路平时由维护的人手工跑，出问题
最不容易被发现。审查实测出来的那条：**无合同号的合同每跑一次 `--apply` 就新建一张单**
——它落到 `stores.upsert_order` 的无条件 INSERT，接着 `UPDATE files SET order_id` 改挂
过去、`_drop_stale_bindings` 把上一张单下的合同删掉，于是反复跑就反复留空壳单。
CLAUDE.md 记的「补片表按 DISTINCT sodjno 采用凭空多出 340 个空壳单」是同类事故，
当天已经实际发生并清理过一次，不该再来第二次。

修法：合同挂单改走 `importer.contract_order_id`（与导入链路同一份口径）——有号按号，
无号「认文件 → 认传进来的 order_id」，对本工具而言 `files.order_id` 就是那个当前单。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import db as db_mod, stores  # noqa: E402
from schemas.order import Contract, ContractPriceRow  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _counts(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("orders", "contracts", "files")}


def _seed_file(conn, tmp_path, *, contract_no: str):
    """登记一份合同文件（归档副本就在 tmp_path 里），返回 (files 行, 解析结果)。"""
    src = tmp_path / f"合同{contract_no or '无号'}.xls"
    src.write_bytes(b"pretend-a-contract" * 8)
    oid = stores.upsert_order(conn, contract_no="LS260908001", customer="河北金昌达玻璃制品有限公司")
    fid = stores.register_file(conn, src_path=src, kind="contract_xls", order_id=oid)
    conn.execute("UPDATE files SET doc_kind = 'contract', archive_path = ? WHERE id = ?",
                 (str(src), fid))
    conn.commit()
    parsed = Contract(contract_no=contract_no, customer="河北金昌达玻璃制品有限公司",
                      order_date="2026-08-17", delivery_date="2026-08-25",
                      price_rows=[ContractPriceRow(product_config="10mm钢化", area_m2=12.7,
                                                   unit_price=610.0, amount=7737.97)])
    return conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone(), parsed, src


def _run(conn, monkeypatch, tmp_path, row, parsed, src, times: int) -> list[str]:
    """跑 N 遍 --apply。解析与「找得到文件」都打桩，本测试只盯挂单与去重。"""
    import tools.reparse_files as rp
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(rp, "_readable_copy", lambda c, r, **_kw: (src, ""))
    monkeypatch.setattr(rp, "_classify", lambda p: ("contract", parsed, "xls"))
    said = []
    for _ in range(times):
        fresh = conn.execute("SELECT * FROM files WHERE id = ?", (int(row["id"]),)).fetchone()
        status, message = rp._reparse_one(conn, fresh, apply=True)   # noqa: SLF001
        assert status == "ok", message
        said.append(message)
    return said


def test_numbered_contract_reparse_is_idempotent(conn, monkeypatch, tmp_path):
    """有合同号：第一遍按号改挂到新单，之后两遍原地不动（这条本来就成立，锁住别退化）。"""
    row, parsed, src = _seed_file(conn, tmp_path, contract_no="20260818051-1")
    _run(conn, monkeypatch, tmp_path, row, parsed, src, 3)
    after = _counts(conn)
    assert after["orders"] == 2, after      # 原来那张 LS 单 + 按合同号定的那张
    assert after["contracts"] == 1, after
    assert after["files"] == 1


def test_unnumbered_contract_reparse_does_not_breed_shell_orders(conn, monkeypatch, tmp_path):
    """无合同号：跑三遍**单数不变**、合同不重复。

    修之前：每跑一遍新建一张单（orders 1→4），contracts 只剩最新那行挂在最新那张单上，
    前面几张全成了空壳；每遍还打一句「从单 N 改挂到按合同号定的单 N+1」。
    """
    row, parsed, src = _seed_file(conn, tmp_path, contract_no="")
    before = _counts(conn)
    said = _run(conn, monkeypatch, tmp_path, row, parsed, src, 3)
    after = _counts(conn)
    assert after["orders"] == before["orders"] == 1, (before, after)
    assert after["contracts"] == 1, after
    assert not any("改挂到" in m for m in said), said
    # 文件仍挂在原来那一单上，合同也跟着它
    fid = int(row["id"])
    oid = conn.execute("SELECT order_id FROM files WHERE id = ?", (fid,)).fetchone()[0]
    assert conn.execute("SELECT order_id FROM contracts WHERE file_id = ?",
                        (fid,)).fetchone()[0] == oid


def test_reparse_backfills_dates_onto_the_file_s_own_order(conn, monkeypatch, tmp_path):
    """无号合同重解析时，合同上的日期要补到**这份文件本来挂的那一单**上。"""
    row, parsed, src = _seed_file(conn, tmp_path, contract_no="")
    oid = int(row["order_id"])
    _run(conn, monkeypatch, tmp_path, row, parsed, src, 1)
    got = conn.execute("SELECT order_date, delivery_date FROM orders WHERE id = ?",
                       (oid,)).fetchone()
    assert got["order_date"] == "2026-08-17" and got["delivery_date"] == "2026-08-25"
