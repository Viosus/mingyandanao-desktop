"""合同 → 它的文件：有电子原件就指原件，只有扫描件才指扫描件（2026-10-04 D4 补的活用例）。

口径出自 2026-08-27 真实模型实测那一条：「有电子原件一律用原件（回传合同的原件就是那份合同 XLS）」。
原先锁这句话的只有 `tests/test_pdf_scan.py` 里 `prefer_source` 那一条——而 `bll/parsers/pdf_scan.py`
2026-09-16 起应用里一处都不 import，2026-10-04 随 D4 连同那份测试一起删了。
真正在跑这条口径的是 `bll/store/links._from_contract`（右键「打开所属文件」、核对页双击跳原件都走它），
它此前自己一条用例都没有，这里补上。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db, links  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _file(conn, src: str, doc_kind: str) -> int:
    cur = conn.execute("INSERT INTO files(src_path, sha256, kind, doc_kind) VALUES(?,?,?,?)",
                       (src, "x" * 8, "k", doc_kind))
    return int(cur.lastrowid)


def _contract(conn, file_id, scan_file_id) -> int:
    cur = conn.execute("INSERT INTO contracts(contract_no, file_id, scan_file_id) VALUES(?,?,?)",
                       ("20260814051-1", file_id, scan_file_id))
    conn.commit()
    return int(cur.lastrowid)


def test_contract_prefers_the_electronic_original_over_the_scan(conn) -> None:
    original = _file(conn, "D:/单据/26.8.13山东冠鲁合同.xls", "contract")
    scan = _file(conn, "D:/单据/26.8.17山东冠鲁回传合同.pdf", "contract")
    cid = _contract(conn, original, scan)

    ref = links.resolve_file(conn, "contract", {"id": cid})
    assert ref.ok
    assert ref.file_id == original
    assert ref.src_path.endswith("合同.xls")


def test_contract_with_only_a_scan_points_at_the_scan(conn) -> None:
    scan = _file(conn, "D:/单据/26.8.17山东冠鲁回传合同.pdf", "contract")
    cid = _contract(conn, None, scan)

    ref = links.resolve_file(conn, "contract", {"id": cid})
    assert ref.ok and ref.file_id == scan


def test_original_row_gone_falls_back_to_the_scan(conn) -> None:
    """合同行记着原件编号、而那一条档案已经被删：退回扫描件，不给一个打不开的引用。"""
    scan = _file(conn, "D:/单据/回传合同.pdf", "contract")
    cid = _contract(conn, 9999, scan)

    ref = links.resolve_file(conn, "contract", {"id": cid})
    assert ref.ok and ref.file_id == scan


def test_contract_without_any_file_says_why(conn) -> None:
    cid = _contract(conn, None, None)

    ref = links.resolve_file(conn, "contract", {"id": cid})
    assert not ref.ok
    assert ref.why_not and "合同" in ref.why_not
