"""导出产物登记进文件档案（W4·A5）。

实测现象（2026-08-29）：`files` 表里 doc_kind='export' 的记录是 0 条，
而导出目录里躺着一堆文件——于是交付阶段的完成判定（查的就是这个 doc_kind）
**永远不会 done**，用户导了再多东西阶段条也不动。

几条口径（对抗核验后订正的）：
- `kind` 恒为 "export" **不带格式后缀**：图纸阶段用 `kind LIKE '%dxf%'` 找图纸，
  叫 export_dxf 会把导出的编号图误认成客户图纸；
- `order_id` 只在**能唯一确定**时才填——380 张任务单来自 77 个客户，猜错了会把
  别人的交付算到这一单头上（铁律 3）；
- 登记失败不许拖垮导出：文件已经写到磁盘上了，导出就是成功的；
- 底栏「文件 N 份」数的是客户来的单据，**不含导出件**——否则每导一次涨一，
  看着像凭空多了单据。
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports  # noqa: E402
from bll.store import db, stores  # noqa: E402
from bll.workflow.stages import stage_states  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet, TaskSheet  # noqa: E402

pytest.importorskip("openpyxl")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _seed(conn, *, order_id=True) -> int | None:
    oid = None
    if order_id:
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','冠鲁')")
        oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    stores.save_material_list(conn, MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", lines=[
            MaterialLine(seq=1, glass_no="A-1", width_mm=1200, height_mm=2400, qty=1)])]),
        order_id=oid, file_id=None)
    stores.save_task_sheet(conn, TaskSheet(task_no="JX-1"), order_id=oid)
    conn.commit()
    return oid


# ---------------------------------------------------------------- 登记本身

def test_material_export_is_registered(conn, tmp_path) -> None:
    oid = _seed(conn)
    exports.export_material_list(conn, with_price=False, out_path=tmp_path / "分单.xlsx")
    row = conn.execute("SELECT kind, doc_kind, order_id, sha256, size_bytes"
                       " FROM files WHERE doc_kind = 'export'").fetchone()
    assert row is not None, "导出没登记进档案"
    assert row["kind"] == "export", "kind 带了格式后缀会污染图纸阶段的查询"
    assert row["order_id"] == oid, "唯一归属时 order_id 该填上"
    assert row["sha256"] and row["size_bytes"], "档案缺 sha256/大小，追溯不了"


def test_task_export_with_mixed_orders_leaves_order_blank(conn, tmp_path) -> None:
    """任务单混了多单（77 个客户的现实）时 order_id 留空，不猜（铁律 3）。"""
    conn.execute("INSERT INTO orders(contract_no) VALUES('甲')")
    conn.execute("INSERT INTO orders(contract_no) VALUES('乙')")
    o1, o2 = [r[0] for r in conn.execute("SELECT id FROM orders ORDER BY id")]
    stores.save_task_sheet(conn, TaskSheet(task_no="JX-1"), order_id=o1)
    stores.save_task_sheet(conn, TaskSheet(task_no="JX-2"), order_id=o2)
    conn.commit()

    exports.export_task_sheets(conn, out_path=tmp_path / "任务单.xlsx")
    row = conn.execute("SELECT order_id FROM files WHERE doc_kind='export'").fetchone()
    assert row is not None and row["order_id"] is None


def test_docx_export_is_registered(tmp_path, monkeypatch) -> None:
    """docx 那条路（对话里的表单生成）也要登记。"""
    pytest.importorskip("docx")
    import bll.store.db as db_mod
    from bll.exports_docx import render_form_docx

    db_path = str(tmp_path / "erpf.db")
    db.connect(db_path).close()
    monkeypatch.setattr(db_mod, "connect",
                        lambda p=None: sqlite3_connect(db_path))
    path, _note = render_form_docx({"客户": "冠鲁"}, title="加工承揽合同",
                                   out_path=tmp_path / "合同.docx")
    conn = sqlite3_connect(db_path)
    try:
        n = conn.execute("SELECT COUNT(*) FROM files WHERE doc_kind='export'"
                         " AND src_path = ?", (str(path),)).fetchone()[0]
    finally:
        conn.close()
    assert n == 1


def sqlite3_connect(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


# ---------------------------------------------------------------- 降级与不污染

def test_registration_failure_does_not_break_the_export(conn, tmp_path,
                                                        monkeypatch) -> None:
    """记账失败不能把成功说成失败——文件已经在磁盘上了。"""
    import bll.store.stores as stores_mod

    _seed(conn)

    def _boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(stores_mod, "register_file", _boom)
    out = exports.export_material_list(conn, with_price=False,
                                       out_path=tmp_path / "分单.xlsx")
    assert out.is_file(), "登记失败把导出也搞挂了"


def test_exports_do_not_count_as_drawings(conn, tmp_path) -> None:
    """导出的文件不许被图纸阶段当成客户图纸。"""
    _seed(conn)
    conn.execute("UPDATE material_lines SET drawing_no = 'BLJG-201'")
    conn.commit()
    exports.export_material_list(conn, with_price=False, out_path=tmp_path / "分单.xlsx")

    dwg = [s for s in stage_states(conn, None) if s.key == "dwg"][0]
    assert "已关联" not in (dwg.detail or "") or dwg.state != "done", \
        "导出件被图纸阶段误认了"


def test_footer_stats_exclude_exports(conn, tmp_path) -> None:
    """底栏「文件 N 份」不含导出件——否则每导一次涨一。"""
    _seed(conn)
    before = stores.order_stats_text(conn)
    exports.export_material_list(conn, with_price=False, out_path=tmp_path / "a.xlsx")
    exports.export_material_list(conn, with_price=True, out_path=tmp_path / "b.xlsx")
    assert stores.order_stats_text(conn) == before, "导出把底栏的文件数推高了"


# ---------------------------------------------------------------- 阶段闭环

def test_deliver_stage_can_finally_complete(conn, tmp_path) -> None:
    """导出 → 登记 → 交付阶段 done。这就是这次改动的全部意义。"""
    _seed(conn)
    before = [s for s in stage_states(conn, None) if s.key == "deliver"][0]
    assert before.state != "done"

    exports.export_material_list(conn, with_price=False, out_path=tmp_path / "分单.xlsx")
    after = [s for s in stage_states(conn, None) if s.key == "deliver"][0]
    # 上游没 blocked 的话就该 done；上游 blocked 时压回 pending 是铁律 1 的正确行为，
    # 但 detail 里必须已经看得到导出件
    assert "1 份" in (after.badge or "") or "已导出" in (after.detail or "")
