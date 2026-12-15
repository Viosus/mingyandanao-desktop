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
- 每个函数返回中文人话；删了什么、没删什么都说清（铁律 3）。界面上的确认框由
  调用方负责弹（本模块不碰 Qt，铁律 9）。

2026-10-04 卡顿与瘦身第五波：删任务单（`delete_task_sheets`）与删沟通记录（`delete_chat_messages`，
它会跳过从综合管理系统镜像来的跟进记录）两个函数删了。它们唯一的调用方是资源页那张任务单明细表与
沟通记录页签的右键「删除」，两样同日随 D2 一起删了（2026-09-08 起就不在任何布局里），之后只剩用例在调。
从此 ERPF 里**没有一条删任务单、删沟通记录的路**，删合同号也只解绑；变更日志里老的「删除任务单」记录照常认得。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def _archive_root() -> Path:
    """老备份目录 `<data_root>/archive/`。**转调 `importer._archive_root`**（2026-10-04）——原先这里是
    第二份同样的实现，各自去读 `load_app_config()["data_root"]`，换一处的隔离换不到另一处。
    延迟 import：删东西才用得上，不让这个存储层模块一导入就把导入那一整套带进来。"""
    from bll.sources.importer import _archive_root as _root

    return _root()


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


def _holder_key(path: str) -> str:
    """「哪几条记录指着同一个归档副本」用的键。

    2026-10-04 W10 复核：原先逐份 `SELECT COUNT(*) … WHERE archive_path = ?` 比的是**库里的**等于——
    共库表是 utf8mb4_0900_ai_ci，不分大小写（`D:/…` 与 `d:/…` 算同一个，在 Windows 上也确实是同一个文件）。
    成批改成 IN 查回来再在 Python 里配对之后，两边要用同一种宽松的比法，否则库里认作同一个的那条
    在这里配不上，副本就会在别人还指着它时被删掉。宽松只会让副本多留，不会多删。
    SQLite 上 IN 本来就逐字比，查回来的行逐字相同，这一步不改变结果。
    """
    return path.casefold()


def delete_files(conn: sqlite3.Connection, file_ids: list[int], *,
                 remove_archive: bool = True) -> str:
    """删若干份文件（档案行 + 解析内容 + 归档副本）。原件不动。

    库操作在一个事务里；归档副本在事务提交**之后**才真删——半截失败不会出现
    「记录还在、副本没了」。副本还有别的档案记录在引用、或它本身就是原件
    （src_path 指到归档目录里）时不删，并在文案里说明。

    **知识库原件不删**（2026-11-08，`customer_overview.is_kb_original`）：业务那一边本来列不出它，编号却可能被
    明言AI 或网页按编号交进来；删了它，引用它的知识页就丢了原件。跳过、不记更改记录，照实说跳过了几份。
    """
    from bll.auth import limits
    from bll.store.customer_overview import is_kb_original

    if limits.read_only():
        return limits.READ_ONLY_SAID + "，没有删。"      # 外协人员动不了（2026-11-02）
    ids = [int(i) for i in file_ids or []]
    if not ids:
        return "没有选中要删除的文件。"
    to_unlink: list[str] = []
    kept_copies = 0
    deleted = n_sheets = n_lists = n_contracts = 0
    kb_skipped = 0
    from bll.store import changelog
    from bll.store.stores import chunks, holes

    # 2026-10-04 W10：成批删（原先每份文件 9～10 条语句，删 5 份就是 50 来条、全在界面线程上）。
    # 结果与逐份删一模一样：同一个 id 选了两次只算一次；归档副本「还有别人在用」按**选中的先后**判——
    # 两份记录共用一个副本且都在这次删的里面时，先删的那份看见后一份还在、留着副本，
    # 后删的那份看见前一份已经没了、删掉副本（与原先逐份删的结果相同）。
    with conn:
        rows: dict[int, object] = {}
        for part in chunks(sorted(set(ids))):
            for r in conn.execute(
                    f"SELECT id, src_path, archive_path, oss_key, order_id, doc_kind FROM files"
                    f" WHERE id IN ({holes(len(part))})", part):
                rows[int(r["id"])] = r
        found: list[int] = []
        skipped: set[int] = set()
        for fid in ids:
            if fid in rows and is_kb_original(rows[fid]):
                skipped.add(fid)                 # 知识库原件不删（见文件说明）
                continue
            if fid in rows and fid not in found:
                found.append(fid)
        kb_skipped = len(skipped)
        deleted = len(found)
        # 更改记录里记的文件名与资源页显示的同一个取法（`bll.ai.tools.name_of`，2026-10-04 第五波合并；
        # 原先先看原始路径再看归档名，只有云端对象键的行记成空的）
        from bll.ai.tools import name_of

        for fid in found:
            row = rows[fid]
            changelog.record(conn, action="delete_file", entity_kind="file", entity_id=fid,
                             order_id=row["order_id"], old=name_of(dict(row)), commit=False)

        # 归档副本：只删数据盘归档目录里、且没人再引用、且不是原件本身的
        candidates = {}
        if remove_archive:
            for fid in found:
                archive = str(rows[fid]["archive_path"] or "")
                if archive and _under_archive(archive):
                    candidates[fid] = archive
        holders: dict[str, set[int]] = {}
        wanted = sorted(set(candidates.values()))
        for part in chunks(wanted):
            for r in conn.execute(
                    f"SELECT id, archive_path FROM files WHERE archive_path IN ({holes(len(part))})", part):
                holders.setdefault(_holder_key(str(r["archive_path"])), set()).add(int(r["id"]))
        gone: set[int] = set()
        for fid in found:
            archive = candidates.get(fid)
            if archive is not None:
                shared = holders.get(_holder_key(archive), set()) - gone - {fid}
                if shared or _same_file(str(rows[fid]["src_path"] or ""), archive):
                    kept_copies += 1
                else:
                    to_unlink.append(archive)
            gone.add(fid)

        # 解析出来的内容（合同那一条两处 IN，每批减半才守得住 999 个参数）
        for part in chunks(found, 450):
            marks = holes(len(part))
            sheet_ids = [int(r["id"]) for r in conn.execute(
                f"SELECT id FROM task_sheets WHERE file_id IN ({marks})", part)]
            n_sheets += len(sheet_ids)
            for sub in chunks(sheet_ids):
                conn.execute(f"DELETE FROM task_lines WHERE task_sheet_id IN ({holes(len(sub))})", sub)
            if sheet_ids:
                conn.execute(f"DELETE FROM task_sheets WHERE file_id IN ({marks})", part)
            list_ids = [int(r["id"]) for r in conn.execute(
                f"SELECT id FROM material_lists WHERE file_id IN ({marks})", part)]
            n_lists += len(list_ids)
            for sub in chunks(list_ids):
                conn.execute(f"DELETE FROM material_lines WHERE material_list_id IN ({holes(len(sub))})", sub)
            if list_ids:
                conn.execute(f"DELETE FROM material_lists WHERE file_id IN ({marks})", part)
            cur = conn.execute(f"DELETE FROM contracts WHERE file_id IN ({marks}) OR scan_file_id IN ({marks})",
                               (*part, *part))
            n_contracts += int(cur.rowcount or 0)
            conn.execute(f"UPDATE check_findings SET file_id = NULL WHERE file_id IN ({marks})", part)
            conn.execute(f"DELETE FROM files WHERE id IN ({marks})", part)

    removed_copies = 0
    for path in to_unlink:
        try:
            Path(path).unlink()
            removed_copies += 1
        except OSError:
            pass

    if not deleted:
        if kb_skipped:
            return KB_NOT_DELETED_ALONE_SAID.format(n=kb_skipped) if kb_skipped > 1 else KB_NOT_DELETED_ONE_SAID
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
    said = "，".join(bits) + "。"
    if kb_skipped:
        said += KB_NOT_DELETED_SAID.format(n=kb_skipped)
    return said


#: `delete_files` 跳过知识库原件时那一句（2026-11-08，结果，不指路）。计划里写的是「其中 N 份…」，前面那一句是
#: 「已删除 M 份文件的档案记录」——「其中」读起来像是那 M 份里有 N 份没删，自相矛盾，所以写「另有」
KB_NOT_DELETED_SAID = "另有 {n} 份是知识库里的原件，没有删。"
#: 选中的全是知识库原件时那一句（一份 / 几份）
KB_NOT_DELETED_ONE_SAID = "这一份是知识库里的原件，没有删。"
KB_NOT_DELETED_ALONE_SAID = "这 {n} 份都是知识库里的原件，没有删。"


def delete_order(conn: sqlite3.Connection, order_id: int) -> str:
    """删一单：只删 orders 行，名下的东西全部解绑、不删。"""
    from bll.auth import limits
    from bll.store.order_ops import order_said

    if limits.read_only():
        return limits.READ_ONLY_SAID + "，没有删。"      # 外协人员动不了（2026-11-02）
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        return "这一单已经不在了。"
    no = str(row["order_no"] or "")
    said = order_said(dict(row))
    counts = {}
    with conn:
        # 挂在项目里的批次记录（form_key 带单号）随单删掉，不留一行指向空的（2026-12-13，bll/projects）
        from bll.projects import store as project_store

        project_store.forget_batch(conn, int(order_id))
        # 回路账当场记下的绕路（2026-12-15，`bll/loop_detours`）同样随单删掉：解绑成空的那一行会撞草稿的唯一索引
        from bll import loop_detours

        loop_detours.forget(conn, int(order_id))
        for table, zh in (("files", "文件"), ("task_sheets", "任务单"),
                          ("material_lists", "料单"), ("contracts", "合同"),
                          ("chat_messages", "沟通记录"), ("check_runs", "核对记录"),
                          ("quotes", "报价"), ("form_drafts", "表单草稿")):
            cur = conn.execute(f"UPDATE {table} SET order_id = NULL WHERE order_id = ?",
                               (int(order_id),))
            if cur.rowcount:
                counts[zh] = int(cur.rowcount)
        from bll.store import changelog

        # 单删了之后 order_id 就指向空了，日志仍挂这个 id：按这一单看历史时能看到「它被删了」
        changelog.record(conn, action="delete_order", entity_kind="order", entity_id=int(order_id),
                         order_id=int(order_id), field="订单号", old=no or "未提供", commit=False)
        conn.execute("DELETE FROM orders WHERE id = ?", (int(order_id),))
    tail = ("，名下的 " + "、".join(f"{n} 条{zh}" for zh, n in counts.items()) +
            " 已解绑、内容都还在") if counts else ""
    return f"已删除{said}{tail}。"
