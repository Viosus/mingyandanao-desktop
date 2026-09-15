"""同一份文件改挂到另一个单再导一次，明细必须**搬过去**，不许再存一份（2026-09-14）。

为什么要有这个文件
------------------
用户报「rds 里有脏数据」，查出真库 `material_lists` 里同一个 `file_id=50` 挂着两行、
各 75 行明细，`material_lines` 因此 150 行、每片算两遍（核对与报价的面积/片数全部翻倍）。
`change_log` 把整条链记全了：

    16:03  建单 395 → 导入 file 50 → 料单#13(order_id=395)
    16:46  建单 396 → 导入**同一个 file 50** → 去重键从 (50,395) 变成 (50,396)
                                             → 没删旧的，新建 料单#14(order_id=396)
    16:47  delete_order 396 ─┐ 按设计「只删 orders 行、名下的东西解绑不删」
    16:48  delete_order 395 ─┘ → 两行 order_id 都置 NULL，塌缩成同一个键 (50, NULL)

塌缩之后两行互相看不见，除非有人恰好不挂单再导一次这份文件，否则永远删不掉对方。

根因是 `save_material_list` / `save_contract`（无号那一支）的去重键把 `order_id` 算进去了。
依据 `files` 表自身——`register_file` 按 (sha256, 路径) 幂等、`files.order_id` 是单值列，
一份文件只有一行、只能挂一个单——去重键只认 `file_id` 就够，改挂＝搬过去不是复制一份。
`tools/reparse_files.py:115` 早就是这个写法，这次把两处对齐。

有号合同那一支（按 `contract_no` + order_id）**故意不动**：那是按合同号认身份，同号必同单。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import db as db_mod, stores  # noqa: E402
from schemas.order import Contract, MaterialLine, MaterialList, MaterialSheet  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _file(tmp_path, name: str = "料单.xls") -> Path:
    p = tmp_path / name
    p.write_bytes(b"\xd0\xcf\x11\xe0 fake xls bytes")
    return p


def _ml() -> MaterialList:
    return MaterialList(sheets=[MaterialSheet(sheet_name="1-玻璃单", lines=[
        MaterialLine(seq=1, glass_no="BL-101", product_config="6超白钢化",
                     width_mm=1736.0, height_mm=4653.8, qty=1,
                     total_area_m2=8.0789968, unit_price=570.0),
    ])])


def _counts(conn) -> tuple[int, int, int]:
    n = lambda t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
    return n("files"), n("material_lists"), n("material_lines")


def test_reimport_under_another_order_moves_the_lines(conn, tmp_path):
    """真库那次事故的最小复现：同一份文件先挂 A 单、再挂 B 单导一次。"""
    src = _file(tmp_path)
    a = stores.upsert_order(conn, contract_no="LS-A", customer="沧州吴红胜")
    b = stores.upsert_order(conn, contract_no="LS-B", customer="北京周红波")

    fid1 = stores.register_file(conn, src_path=src, kind="material_xls", order_id=a)
    stores.save_material_list(conn, _ml(), order_id=a, file_id=fid1)

    fid2 = stores.register_file(conn, src_path=src, kind="material_xls", order_id=b)
    assert fid2 == fid1, "register_file 按 (sha256, 路径) 幂等，必须是同一行档案"
    stores.save_material_list(conn, _ml(), order_id=b, file_id=fid2)

    assert _counts(conn) == (1, 1, 1), "一份文件只该有一份明细，改挂是搬过去不是复制"
    row = conn.execute("SELECT order_id FROM material_lists").fetchone()
    assert row["order_id"] == b, "搬过去之后应该挂在最后一次导入的那个单上"


def test_reimport_without_order_also_replaces(conn, tmp_path):
    """先挂单、后不挂单（真库里 delete_order 解绑后的形态）同样只留一份。"""
    src = _file(tmp_path)
    a = stores.upsert_order(conn, contract_no="LS-A", customer="甲")
    fid = stores.register_file(conn, src_path=src, kind="material_xls", order_id=a)
    stores.save_material_list(conn, _ml(), order_id=a, file_id=fid)
    stores.save_material_list(conn, _ml(), order_id=None, file_id=fid)

    assert _counts(conn) == (1, 1, 1)
    assert conn.execute("SELECT order_id FROM material_lists").fetchone()["order_id"] is None


def test_unnumbered_contract_reimport_under_another_order_moves(conn, tmp_path):
    """无号合同同理（save_contract 的 file_id 分支）。"""
    src = _file(tmp_path, "无号合同.xls")
    a = stores.upsert_order(conn, contract_no="LS-A", customer="甲")
    b = stores.upsert_order(conn, contract_no="LS-B", customer="乙")
    fid = stores.register_file(conn, src_path=src, kind="contract_xls", order_id=a)

    stores.save_contract(conn, Contract(customer="甲"), order_id=a, file_id=fid)
    stores.save_contract(conn, Contract(customer="乙"), order_id=b, file_id=fid)

    rows = conn.execute("SELECT order_id, customer FROM contracts").fetchall()
    assert len(rows) == 1, "无号合同也只该留一行"
    assert rows[0]["order_id"] == b


def test_numbered_contract_still_scoped_by_order(conn, tmp_path):
    """有号合同那一支**故意不动**：按合同号认身份，两个号各留各的。"""
    src = _file(tmp_path, "有号合同.xls")
    a = stores.upsert_order(conn, contract_no="X-1", customer="甲")
    b = stores.upsert_order(conn, contract_no="X-2", customer="乙")
    fid = stores.register_file(conn, src_path=src, kind="contract_xls", order_id=a)

    stores.save_contract(conn, Contract(contract_no="X-1", customer="甲"), order_id=a, file_id=fid)
    stores.save_contract(conn, Contract(contract_no="X-2", customer="乙"), order_id=b, file_id=fid)

    assert conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 2
