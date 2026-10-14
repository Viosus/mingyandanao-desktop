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
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)      # 数据盘只认这一处（2026-10-04）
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


def test_the_change_log_names_a_deleted_file_like_the_resources_page(monkeypatch, tmp_path):
    """删文件时更改记录里记的文件名，与资源页显示的同一个取法（`bll.ai.tools.name_of`，2026-10-04 第五波合并）：
    原先只看原始路径与归档路径，只有云端对象键的那一份记成空串——更改记录里一行「删了」却不知道删的是哪份。"""
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)
    conn = db.connect(":memory:")
    fid = conn.execute("INSERT INTO files(sha256, src_path, oss_key, doc_kind)"
                       " VALUES('x', '', 'erpf/blobs/ab/合同.pdf', 'contract')").lastrowid
    conn.commit()
    deletes.delete_files(conn, [fid])
    old = conn.execute("SELECT old_value FROM change_log WHERE action = 'delete_file'").fetchone()[0]
    assert old == "合同.pdf", old
    conn.close()


def test_delete_files_never_touches_paths_outside_archive(monkeypatch, tmp_path):
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path / "root")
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
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)      # 数据盘只认这一处（2026-10-04）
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


def test_task_sheet_and_chat_deletes_are_gone():
    """删任务单 / 删沟通记录 2026-10-04 删了：唯一的调用方（资源页任务单明细表与沟通记录页签的右键
    「删除」）同日随 D2 删了，之后只剩用例在调。ERPF 里从此没有删这两样的路，删合同号只解绑（上一条）。"""
    assert not hasattr(deletes, "delete_task_sheets")
    assert not hasattr(deletes, "delete_chat_messages")
    # 原在 tests/test_erp_link.py（2026-10-14 随若依弃用删了）：从综合管理系统镜像进来的跟进记录
    # （chat_messages.source='crm_follow_up'）老行还在库里、照常显示；删模块里不许再长出一个碰 chat 的函数来
    assert not [name for name in dir(deletes) if "chat" in name.lower()]
