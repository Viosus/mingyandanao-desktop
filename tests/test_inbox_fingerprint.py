"""收件箱的指纹：只重算变了的单（2026-09-28）。

文件归属与资源页进文件夹同一份五路并集（`customer_overview.order_file_marks`）；插件直写 `erpf_files`、
别的机器导入的文件，都要靠指纹变了被发现。
"""

from __future__ import annotations

from bll.inbox import answers, service
from bll.store import customer_overview
from tests.inbox_builders import add_file, add_material, add_order, new_db


def test_marks_follow_the_five_way_union_and_skip_exports(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    own = add_file(conn, oid, "合同.xls", doc_kind="contract")
    via = add_file(conn, None, "料单.xls", doc_kind="material_list")    # 自己没挂单，经料单挂上
    add_material(conn, oid, via, [("6钢", 100, 100)])
    add_file(conn, oid, "导出的合同.xlsx", doc_kind="export")
    got = customer_overview.order_file_marks(conn, [oid])[oid]
    assert [f["id"] for f in got] == sorted([own, via])


def test_a_directly_written_file_row_changes_only_that_order(tmp_path):
    conn = new_db(tmp_path)
    a = add_order(conn, contract_no="A")
    b = add_order(conn, contract_no="B")
    add_file(conn, a, "a.xls")
    before, _ = service.fingerprints(conn, [a, b])
    # 插件那种写法：直接往 files 里插一行，不经过导入
    conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                 (b, "c" * 64, "https://example.invalid/x.png", "customer_source"))
    conn.commit()
    after, files = service.fingerprints(conn, [a, b])
    assert before[a] == after[a]
    assert before[b] != after[b]
    assert len(files[b]) == 1


def test_manual_answer_changes_the_fingerprint(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    before, _ = service.fingerprints(conn, [oid])
    answers.fill(conn, oid, "salesman", "张三", actor="t@pc")
    after, _ = service.fingerprints(conn, [oid])
    assert before[oid] != after[oid]


def test_many_orders_are_chunked_under_the_sqlite_parameter_limit(tmp_path):
    conn = new_db(tmp_path)
    ids = [add_order(conn, contract_no=f"N{i}") for i in range(420)]
    add_file(conn, ids[-1], "last.xls")
    fps, files = service.fingerprints(conn, ids)
    assert len(fps) == 420 and len(files[ids[-1]]) == 1
