"""Excel 编辑页往库里登记东西的那一步（2026-10-26 网页版第 2 期从 `activity/excel_activity._register_copy` 挪来）。

电脑版与网页版同一份：「转成 xlsx」出的那份**登记成库里新的一份**（原件那一行的 order_id / 客户跟过去），之后按 file_id
打开、保存后回传云端（2026-10-12 人性化改动第 5 条 (d)：原先副本没 file_id、不回传、换台机器就没了）。
开库、取回本机路径这两步由调用方做（电脑版 `db.connect` + `files_open.local_path_for`；网页版在后台任务里开库、
按 file_id 开一份工作副本）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from bll.excel import page_text


def register_copy(conn, out, source_file_id=None):
    """把转出来的 xlsx 登记进库。回 (file_id, 一句话)；登记没成时 file_id 为 None、那句话说原因。

    一句话：登记成了是「登记成库里新的一份。」（没上云再接原因），没成是「没有登记进库：原因」。
    """
    from bll.sources.importer import import_file

    try:
        order_id, customer = None, ""
        if source_file_id is not None:
            row = conn.execute("SELECT order_id, customer FROM files WHERE id = ?",
                               (int(source_file_id),)).fetchone()
            if row is not None:
                order_id = row[0]
                customer = str(row[1] or "")
        result = import_file(conn, out, parse=False, order_id=order_id, customer=customer)
    except Exception as exc:  # noqa: BLE001 - 登记是旁路，转出来的文件照样能开
        print(f"[excel] 登记转出来的 xlsx 失败 {Path(str(out))}: {exc!r}", file=sys.stderr, flush=True)
        return None, page_text.NOT_REGISTERED
    if not result.ok or result.file_id is None:
        return None, page_text.not_registered(result.message)
    cloud = str(getattr(result, "cloud_note", "") or "")
    return int(result.file_id), page_text.registered_copy(cloud)
