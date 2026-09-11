"""删除操作集中地（2026-09-04 用户第 5、6 条）。

「操作界面不仅要有存入功能，还要有删除功能」「可以通过 AI 去进行存储、管理和改写，
但是不能用于删除」——所以所有删除都收在这一个模块里，只有界面（activity/）调它；
bll/ai/tools.py **禁止 import 本模块**（tests/test_ai_no_delete.py 锁着）。

口径
----
- 删文件：删 files 行 + 由它解析出来的内容（合同 / 料单 / 任务单及其明细）+ 数据盘上的
  归档副本；**客户目录里的原件一个字节不动**（那是只读的地盘，bll/sources/store.py）。
- 删单号：只删 orders 这一行；挂在它名下的文件 / 任务单 / 料单 / 合同 / 沟通记录
  **只解绑**（order_id 置空），内容都还在，可以再归到别的单号。
- 删任务单 / 沟通记录：删记录本身；沟通记录的附件文件不动。
- 每个函数返回中文人话；删了什么、没删什么都说清（铁律 3）。界面上的确认框由
  调用方负责弹（本模块不碰 Qt，铁律 9）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll.config import load_app_config


def _archive_root() -> Path:
    root = Path(str(load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
    return root / "archive"


def _under_archive(path: str) -> bool:
    """只有数据盘归档目录里的副本才允许删——别的路径一律当作原件不动。"""
    if not path:
        return False
    try:
        p = Path(path).resolve()
        root = _archive_root().resolve()
    except OSError:
        return False
    return root in p.parents


def _same_file(a: str, b: str) -> bool:
    if not a or not b:
        return False
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a == b


def delete_files(conn: sqlite3.Connection, file_ids: list[int], *,
                 remove_archive: bool = True) -> str:
    """删若干份文件（档案行 + 解析内容 + 归档副本）。原件不动。

    库操作在一个事务里；归档副本在事务提交**之后**才真删——半截失败不会出现
    「记录还在、副本没了」。副本还有别的档案记录在引用、或它本身就是原件
    （src_path 指到归档目录里）时不删，并在文案里说明。
    """
    ids = [int(i) for i in file_ids or []]
    if not ids:
        return "没有选中要删除的文件。"
    to_unlink: list[str] = []
    kept_copies = 0
    deleted = n_sheets = n_lists = n_contracts = 0
    from bll.store import changelog

    with conn:
        for fid in ids:
            row = conn.execute("SELECT src_path, archive_path, order_id FROM files WHERE id = ?",
                               (fid,)).fetchone()
            if row is None:
                continue
            deleted += 1
            changelog.record(conn, action="delete_file", entity_kind="file", entity_id=fid,
                             order_id=row["order_id"],
                             old=Path(str(row["src_path"] or row["archive_path"] or "")).name,
                             commit=False)
            # 解析出来的内容
            for ts in conn.execute("SELECT id FROM task_sheets WHERE file_id = ?", (fid,)):
                conn.execute("DELETE FROM task_lines WHERE task_sheet_id = ?", (ts["id"],))
                n_sheets += 1
            conn.execute("DELETE FROM task_sheets WHERE file_id = ?", (fid,))
            for ml in conn.execute("SELECT id FROM material_lists WHERE file_id = ?", (fid,)):
                conn.execute("DELETE FROM material_lines WHERE material_list_id = ?", (ml["id"],))
                n_lists += 1
            conn.execute("DELETE FROM material_lists WHERE file_id = ?", (fid,))
            cur = conn.execute("DELETE FROM contracts WHERE file_id = ? OR scan_file_id = ?",
                               (fid, fid))
            n_contracts += int(cur.rowcount or 0)
            conn.execute("UPDATE check_findings SET file_id = NULL WHERE file_id = ?", (fid,))
            # 归档副本：只删数据盘归档目录里、且没人再引用、且不是原件本身的
            archive = str(row["archive_path"] or "")
            src = str(row["src_path"] or "")
            if remove_archive and archive and _under_archive(archive):
                shared = int(conn.execute(
                    "SELECT COUNT(*) FROM files WHERE archive_path = ? AND id <> ?",
                    (archive, fid)).fetchone()[0])
                if shared or _same_file(src, archive):
                    kept_copies += 1
                else:
                    to_unlink.append(archive)
            conn.execute("DELETE FROM files WHERE id = ?", (fid,))

    removed_copies = 0
    for path in to_unlink:
        try:
            Path(path).unlink()
            removed_copies += 1
        except OSError:
            pass

    if not deleted:
        return "这些文件记录已经不在了。"
    bits = [f"已删除 {deleted} 份文件的档案记录"]
    parsed = []
    if n_sheets:
        parsed.append(f"{n_sheets} 张任务单")
    if n_lists:
        parsed.append(f"{n_lists} 份料单")
    if n_contracts:
        parsed.append(f"{n_contracts} 份合同")
    if parsed:
        bits.append("连同解析出来的 " + "、".join(parsed))
    if removed_copies:
        bits.append(f"数据盘上的 {removed_copies} 份归档副本也已删除")
    if kept_copies:
        bits.append(f"另有 {kept_copies} 份归档副本还有别的记录在用（或它本身就是原件）没有删")
    bits.append("原文件一个字节没动")
    return "，".join(bits) + "。"


def delete_task_sheets(conn: sqlite3.Connection, ids: list[int]) -> str:
    """删任务单（连同明细）。磁盘上的原始文件不动。"""
    clean = [int(i) for i in ids or []]
    if not clean:
        return "没有选中要删除的任务单。"
    from bll.store import changelog

    with conn:
        for i in clean:
            ts = conn.execute("SELECT task_no, order_id FROM task_sheets WHERE id = ?", (i,)).fetchone()
            if ts is not None:
                changelog.record(conn, action="delete_task_sheet", entity_kind="task_sheet", entity_id=i,
                                 order_id=ts["order_id"], old=str(ts["task_no"] or ""), commit=False)
        conn.executemany("DELETE FROM task_lines WHERE task_sheet_id = ?", [(i,) for i in clean])
        conn.executemany("DELETE FROM task_sheets WHERE id = ?", [(i,) for i in clean])
    return f"已从列表中删除 {len(clean)} 张任务单（磁盘上的原始文件没有动）。"


def delete_chat_messages(conn: sqlite3.Connection, ids: list[int]) -> str:
    """删沟通记录。从综合管理系统镜像来的（source='crm_follow_up'）**跳过**：
    真源在那边，删了下次同步又回来，只会让人误以为删掉了。"""
    clean = [int(i) for i in ids or []]
    if not clean:
        return "没有选中要删除的沟通记录。"
    holes = ",".join("?" * len(clean))
    mirrored = {int(r[0]) for r in conn.execute(
        f"SELECT id FROM chat_messages WHERE id IN ({holes}) AND source = 'crm_follow_up'", clean)}
    own = [i for i in clean if i not in mirrored]
    with conn:
        conn.executemany("DELETE FROM chat_messages WHERE id = ?", [(i,) for i in own])
    bits = []
    if own:
        bits.append(f"已删除 {len(own)} 条沟通记录（附件文件没有动）")
    if mirrored:
        bits.append(f"{len(mirrored)} 条来自综合管理系统的跟进记录没有删，只能在那边删")
    return "，".join(bits) + "。"


def delete_order(conn: sqlite3.Connection, order_id: int) -> str:
    """删一个单号：只删 orders 行，名下的东西全部解绑、不删。"""
    row = conn.execute("SELECT contract_no FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if row is None:
        return "这个合同号已经不在了。"
    no = str(row["contract_no"] or "")
    counts = {}
    with conn:
        for table, zh in (("files", "文件"), ("task_sheets", "任务单"),
                          ("material_lists", "料单"), ("contracts", "合同"),
                          ("chat_messages", "沟通记录"), ("check_runs", "核对记录"),
                          ("quotes", "报价"), ("form_drafts", "表单草稿")):
            cur = conn.execute(f"UPDATE {table} SET order_id = NULL WHERE order_id = ?",
                               (int(order_id),))
            if cur.rowcount:
                counts[zh] = int(cur.rowcount)
        from bll.store import changelog

        # 单号删了之后 order_id 就指向空了，日志仍挂这个 id：按单号看历史时能看到「它被删了」
        changelog.record(conn, action="delete_order", entity_kind="order", entity_id=int(order_id),
                         order_id=int(order_id), field="合同号", old=no, commit=False)
        conn.execute("DELETE FROM orders WHERE id = ?", (int(order_id),))
    tail = ("，名下的 " + "、".join(f"{n} 条{zh}" for zh, n in counts.items()) +
            " 已解绑、内容都还在") if counts else ""
    return f"已删除合同号「{no}」{tail}。"
