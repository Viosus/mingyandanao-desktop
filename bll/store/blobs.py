# -*- coding: utf-8 -*-
"""文件本体上云 / 回取：把 files 表里的每份文件送进 OSS，需要时再拉回本机（2026-09-06）。

定位
----
`bll/store/oss.py` 是「怎么跟 OSS 说话」，本模块是「哪份文件、什么时候上云、键记在哪」。
用户 2026-09-06 拍板：Excel 料单原件、图纸、聊天截图原图**全部上云**，不许只存本机——
在此之前 `files.archive_path` 只是本机路径，别的机器连同一个 RDS 也打不开
（docs/锦绣前程综合管理系统_结构说明.md 第九节第 6 条）。

口径
----
- **上云失败绝不拦主流程**：导入照常入库，`files.oss_key` 留空，日后可重传（同归档失败不拦的口径）。
  返回值一律 `(成功与否, 中文人话)`，调用方要不要显示自己决定（铁律 3 / 6）。
- **对象键按内容寻址**：键里的 sha256 取**文件真实字节**算出来的值，不用 `files.sha256`——
  云端图纸那种行的 `files.sha256` 存的是 URL 的哈希（见 stores.register_url_file），
  拿它当键会把不同内容指到一起。`files.sha256` 本身一个字不改（register_file 的幂等靠它）。
- **同键即同内容**：传之前先 HEAD 一次，云上已有就只记键不重传（省流量，也让重复导入零成本）。
- 回取落到与本地归档同一套三层目录 `<data_root>/archive/<客户>/<项目>/<单号>/`，
  与 bll/erp_link/drawings.ensure_local 的行为一致，回填 `archive_path / size_bytes / mtime`。
- 私有桶：本模块不产生任何公共可访问链接；要给界面预览用的是 `oss.signed_get_url`（临时签名）。
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from pathlib import Path

from bll.store import oss


def _log(msg: str) -> None:
    print(f"[blobs] {msg}", file=sys.stderr, flush=True)


def _file_row(conn: sqlite3.Connection, file_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, sha256, src_path, archive_path, oss_key, kind, order_id, customer"
        " FROM files WHERE id = ?", (int(file_id),)).fetchone()
    return dict(row) if row is not None else None


def _local_path_of(row: dict) -> str:
    """这条记录在本机能读到的路径：归档优先（原件可能被客户挪走），其次原件。URL 不算。"""
    archive = str(row.get("archive_path") or "").strip()
    if archive and Path(archive).is_file():
        return archive
    src = str(row.get("src_path") or "").strip()
    if src and not src.lower().startswith(("http://", "https://")) and Path(src).is_file():
        return src
    return ""


def content_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def upload_file(conn: sqlite3.Connection, file_id: int, *,
                client: "oss.OssClient | None" = None) -> tuple[bool, str]:
    """把一份文件传到 OSS 并回填 `files.oss_key`。返回 (成功与否, 中文说明)。

    已有 oss_key 的直接返回成功；云存储没配好返回 False 并说明（**不是异常**，不拦流程）。
    """
    row = _file_row(conn, file_id)
    if row is None:
        return False, "库里没有这条文件记录。"
    if str(row.get("oss_key") or "").strip():
        return True, "这份文件已经在云端了。"

    local = _local_path_of(row)
    if not local:
        return False, "本机没有这份文件的实体（可能是云端图纸还没下载），没有可上传的内容。"

    cli = client or oss.load_client()
    if cli is None:
        return False, oss.status_text()

    try:
        sha = content_sha256(local)
        data = Path(local).read_bytes()
    except OSError as exc:
        _log(f"读不了本机文件 {local}: {exc!r}")
        return False, "读不了本机上的这份文件，没上传。"

    key = oss.blob_key(cli.cfg.key_prefix, sha, Path(local).suffix)
    try:
        if not cli.object_exists(key):
            cli.put_object(key, data)
    except oss.OssUnavailable as exc:
        _log(f"上传失败 {key}: {exc!r}")
        return False, str(exc)

    conn.execute("UPDATE files SET oss_key = ? WHERE id = ?", (key, int(file_id)))
    conn.commit()
    return True, f"已上传到云端：{Path(local).name}"


def upload_pending(conn: sqlite3.Connection, *, limit: int = 200) -> tuple[int, int, str]:
    """把还没上云的文件批量补传（换机器 / 之前没配好云存储时用）。

    返回 (成功数, 失败数, 中文小结)。失败不抛——逐条尽力而为。
    """
    cli = oss.load_client()
    if cli is None:
        return 0, 0, oss.status_text()
    rows = conn.execute(
        "SELECT id FROM files WHERE oss_key = '' ORDER BY id DESC LIMIT ?", (int(limit),)
    ).fetchall()
    ok_n = bad_n = 0
    for r in rows:
        ok, _said = upload_file(conn, int(r["id"]), client=cli)
        ok_n += int(ok)
        bad_n += int(not ok)
    if not rows:
        return 0, 0, "没有待上传的文件，全都在云端了。"
    return ok_n, bad_n, f"补传完成：成功 {ok_n} 份，没传成 {bad_n} 份。"


def _download_target(conn: sqlite3.Connection, row: dict) -> Path:
    """回取时落到哪：与本地归档同一套三层目录 <客户>/<项目>/<单号>/<原文件名>。"""
    from bll.sources.importer import _NO_PROJECT, _archive_root, _safe_dir_name

    customer = str(row.get("customer") or "")
    project = order_no = ""
    oid = row.get("order_id")
    if oid is not None:
        o = conn.execute("SELECT contract_no, customer, project_name FROM orders WHERE id = ?",
                         (int(oid),)).fetchone()
        if o is not None:
            order_no = str(o["contract_no"] or "")
            project = str(o["project_name"] or "")
            customer = customer or str(o["customer"] or "")
    name = Path(str(row.get("archive_path") or "") or str(row.get("src_path") or "")).name
    if not name:
        name = str(row.get("oss_key") or "blob").rsplit("/", 1)[-1]
    return (_archive_root() / _safe_dir_name(customer) / _safe_dir_name(project or _NO_PROJECT)
            / _safe_dir_name(order_no) / name)


def ensure_local(conn: sqlite3.Connection, file_row: dict, *,
                 client: "oss.OssClient | None" = None) -> tuple[str, str]:
    """本机没有这份文件时从云端拉回来。返回 (本地路径, 中文说明)；拿不到时路径为空串。"""
    row = dict(file_row)
    local = _local_path_of(row)
    if local:
        return local, ""
    key = str(row.get("oss_key") or "").strip()
    if not key:
        return "", "这份文件本机没有、云端也没有备份，找不到实体。"

    cli = client or oss.load_client()
    if cli is None:
        return "", oss.status_text()
    try:
        data = cli.get_object(key)
    except oss.OssUnavailable as exc:
        _log(f"下载失败 {key}: {exc!r}")
        return "", str(exc)

    target = _download_target(conn, row)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except OSError as exc:
        _log(f"落盘失败 {target}: {exc!r}")
        return "", "文件从云端取回来了但写不进数据盘，请检查磁盘后重试。"

    fid = row.get("id")
    if fid is not None:
        try:
            stat = target.stat()
            conn.execute("UPDATE files SET archive_path = ?, mtime = ?, size_bytes = ? WHERE id = ?",
                         (str(target), stat.st_mtime, stat.st_size, int(fid)))
            conn.commit()
        except OSError:
            pass
    return str(target), f"已从云端取回 {target.name}。"


def preview_url(conn: sqlite3.Connection, file_id: int, *, ttl_s: int | None = None) -> tuple[str, str]:
    """给界面预览用的**临时签名 URL**（私有桶，默认 15 分钟）。返回 (url, 中文说明)。"""
    row = _file_row(conn, file_id)
    if row is None:
        return "", "库里没有这条文件记录。"
    key = str(row.get("oss_key") or "").strip()
    if not key:
        return "", "这份文件还没上云，没有云端链接。"
    cli = oss.load_client()
    if cli is None:
        return "", oss.status_text()
    return cli.signed_get_url(key, ttl_s=ttl_s), ""


def resync_if_changed(conn: sqlite3.Connection, file_id: int, *,
                      client: "oss.OssClient | None" = None) -> tuple[bool, str]:
    """本机用别的程序改过这份文件后，把新内容回传云端（2026-09-07 用户第 3 条
    「所有格式都需要可以用本地应用编辑，然后同步到云端」）。

    判变两步：先比 mtime / 大小（便宜），变了再算 sha256（准）；内容没变只更新 mtime。
    变了 → 按新内容寻址上传新对象、回填 sha256 / oss_key / mtime / size，记一笔变更日志。
    老对象留在云上（内容寻址，天然就是历史版本）。返回 (是否回传了, 中文说明)；失败不抛。
    """
    row = conn.execute(
        "SELECT id, sha256, src_path, archive_path, oss_key, order_id, mtime, size_bytes"
        " FROM files WHERE id = ?", (int(file_id),)).fetchone()
    if row is None:
        return False, "库里没有这条文件记录。"
    row = dict(row)
    local = _local_path_of(row)
    if not local:
        return False, "本机没有这份文件的实体，没有可回传的内容。"
    try:
        st = Path(local).stat()
    except OSError:
        return False, "读不了本机上的这份文件。"
    old_mtime = row.get("mtime")
    old_size = row.get("size_bytes")
    same_stat = (old_mtime is not None and abs(float(old_mtime) - st.st_mtime) < 1e-6
                 and old_size is not None and int(old_size) == st.st_size)
    if same_stat:
        return False, "文件没有改动。"
    try:
        sha = content_sha256(local)
    except OSError:
        return False, "读不了本机上的这份文件。"
    if sha == str(row.get("sha256") or ""):
        conn.execute("UPDATE files SET mtime = ?, size_bytes = ? WHERE id = ?",
                     (st.st_mtime, st.st_size, int(file_id)))
        conn.commit()
        return False, "文件内容没有变（只是重新保存过）。"

    cli = client or oss.load_client()
    if cli is None:
        return False, oss.status_text()
    try:
        data = Path(local).read_bytes()
        key = oss.blob_key(cli.cfg.key_prefix, sha, Path(local).suffix)
        if not cli.object_exists(key):
            cli.put_object(key, data)
    except (OSError, oss.OssUnavailable) as exc:
        _log(f"回传失败 {local}: {exc!r}")
        return False, f"本机改过了，但没能回传云端：{exc}"
    old_key = str(row.get("oss_key") or "")
    conn.execute("UPDATE files SET sha256 = ?, oss_key = ?, mtime = ?, size_bytes = ? WHERE id = ?",
                 (sha, key, st.st_mtime, st.st_size, int(file_id)))
    from bll.store import changelog

    changelog.record(conn, action="sync_cloud", entity_kind="file", entity_id=int(file_id),
                     order_id=row.get("order_id"), field="云端对象",
                     old=old_key.rsplit("/", 1)[-1][:16] if old_key else "",
                     new=key.rsplit("/", 1)[-1][:16], note=Path(local).name, commit=False)
    conn.commit()
    return True, f"已把本机改过的 {Path(local).name} 回传云端。"
