"""集中式删除（bll/store/deletes.py，2026-09-04 用户第 5 条）。

锁：删文件连带解析内容与归档副本、原件不动；删单号只解绑；删任务单 / 沟通记录只删记录。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import chat_records, db, deletes, order_ops  # noqa: E402


def _seed(conn, tmp_path):
    src = tmp_path / "客户" / "料单.xls"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"src")
    archive = tmp_path / "archive" / "甲" / "N1" / "料单.xls"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"copy")
    fid = conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path, doc_kind) VALUES('x',?,?,'material_list')",
        (str(src), str(archive))).lastrowid
    ml = conn.execute("INSERT INTO material_lists(file_id) VALUES(?)", (fid,)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no) VALUES(?, 'G1')", (ml,))
    ts = conn.execute("INSERT INTO task_sheets(task_no, customer, file_id) VALUES('T1','甲',?)",
                      (fid,)).lastrowid
    conn.execute("INSERT INTO task_lines(task_sheet_id, glass_no) VALUES(?, 'G1')", (ts,))
    conn.execute("INSERT INTO contracts(file_id, contract_no) VALUES(?, 'C1')", (fid,))
    conn.commit()
    return fid, src, archive


def test_delete_files_cascades_and_keeps_source(monkeypatch, tmp_path):
    monkeypatch.setattr(deletes, "load_app_config", lambda: {"data_root": str(tmp_path)})
    conn = db.connect(":memory:")
    fid, src, archive = _seed(conn, tmp_path)

    said = deletes.delete_files(conn, [fid])
    assert "1 份文件" in said and "1 张任务单" in said and "1 份料单" in said and "1 份合同" in said
    assert "归档副本" in said and "原文件一个字节没动" in said
    assert src.is_file() and not archive.exists()
    for table in ("files", "material_lists", "material_lines", "task_sheets", "task_lines", "contracts"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert "没有选中" in deletes.delete_files(conn, [])
    conn.close()


def test_delete_files_never_touches_paths_outside_archive(monkeypatch, tmp_path):
    monkeypatch.setattr(deletes, "load_app_config", lambda: {"data_root": str(tmp_path / "root")})
    conn = db.connect(":memory:")
    outside = tmp_path / "别处" / "x.pdf"
    outside.parent.mkdir()
    outside.write_bytes(b"1")
    fid = conn.execute("INSERT INTO files(sha256, src_path, archive_path) VALUES('x','',?)",
                       (str(outside),)).lastrowid
    conn.commit()
    deletes.delete_files(conn, [fid])
    assert outside.is_file(), "archive_path 指到数据盘归档目录之外的文件不许删"
    conn.close()


def test_delete_files_keeps_shared_copy_and_source_inside_archive(monkeypatch, tmp_path):
    """复核意见：副本还有别的记录引用、或原件本身就在归档目录里时，不删。"""
    monkeypatch.setattr(deletes, "load_app_config", lambda: {"data_root": str(tmp_path)})
    conn = db.connect(":memory:")
    shared = tmp_path / "archive" / "甲" / "N1" / "共用.pdf"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"1")
    f1 = conn.execute("INSERT INTO files(sha256, src_path, archive_path) VALUES('a','D:/x/共用.pdf',?)",
                      (str(shared),)).lastrowid
    conn.execute("INSERT INTO files(sha256, src_path, archive_path) VALUES('a','D:/y/共用.pdf',?)",
                 (str(shared),))
    own = tmp_path / "archive" / "甲" / "N1" / "原件在归档里.dwg"
    own.write_bytes(b"2")
    f3 = conn.execute("INSERT INTO files(sha256, src_path, archive_path) VALUES('b',?,?)",
                      (str(own), str(own))).lastrowid
    conn.commit()

    said = deletes.delete_files(conn, [f1, f3])
    assert shared.is_file() and own.is_file()
    assert "2 份归档副本还有别的记录在用" in said and "原文件一个字节没动" in said
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    conn.close()


def test_delete_order_only_unbinds():
    conn = db.connect(":memory:")
    oid, no = order_ops.create_order(conn, customer="甲", contract_no="N1")
    fid = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('x','a',?)", (oid,)).lastrowid
    conn.execute("INSERT INTO task_sheets(task_no, customer, order_id) VALUES('T1','甲',?)", (oid,))
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title) VALUES('contract',?, 'x')", (oid,))
    mid = chat_records.add_message(conn, customer="甲", sender="s", content="c",
                                   sent_at="2026-09-01 10:00:00", order_id=oid)
    conn.commit()

    said = deletes.delete_order(conn, oid)
    assert "已删除合同号「N1」" in said and "1 条文件" in said and "1 条任务单" in said and "1 条沟通记录" in said
    assert "1 条表单草稿" in said
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM task_sheets").fetchone()[0] == 1
    assert conn.execute("SELECT order_id FROM chat_messages WHERE id=?", (mid,)).fetchone()[0] is None
    assert conn.execute("SELECT order_id FROM form_drafts").fetchone()[0] is None
    assert "已经不在了" in deletes.delete_order(conn, oid)
    conn.close()


def test_delete_task_sheets_and_chat():
    conn = db.connect(":memory:")
    ts = conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('T1','甲')").lastrowid
    conn.execute("INSERT INTO task_lines(task_sheet_id, glass_no) VALUES(?, 'G')", (ts,))
    mid = chat_records.add_message(conn, customer="甲", sender="s", content="c",
                                   sent_at="2026-09-01 10:00:00")
    conn.commit()
    assert "1 张任务单" in deletes.delete_task_sheets(conn, [ts])
    assert conn.execute("SELECT COUNT(*) FROM task_lines").fetchone()[0] == 0
    assert "1 条沟通记录" in deletes.delete_chat_messages(conn, [mid])
    assert conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0
    conn.close()
