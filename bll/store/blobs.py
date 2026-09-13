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
    """这条记录在本机能读到的路径：归档优先（原件可能被客户挪走），其次原件。URL 不算。

    记着的路径指向**别的数据盘**时还会再试一次（见 `_relocated`）——
    出差包从 D 盘搬到 E 盘之后，库里那些老路径全都指不着了。
    """
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if not raw or raw.lower().startswith(("http://", "https://")):
            continue
        if Path(raw).is_file():
            return raw
        moved = _relocated(raw)
        if moved:
            return moved
    return ""


def _relocated(path: str) -> str:
    r"""路径记的是另一个数据盘时，按同样的相对位置在当前 data_root 下找一遍。找不到返回空串。

    2026-09-12 实见：exports 那两份记的是 `D:\明之言ERPF系统_data\exports\…`，
    而出差包早搬到 E 盘了（同 CLAUDE.md「data_root 写错 = 静默退回空库」那条事故的一家人）。
    文件其实还在，只是路径过期，于是「本机没有实体」，上云也就永远轮不到它。

    **只按 data_root 那一段之后的相对位置找，绝不满盘搜同名文件**——
    同名的不一定是同一份，猜错了传上去的就是另一份文件的内容（铁律 3）。
    """
    try:
        from bll.config import load_app_config

        root = Path(str(load_app_config().get("data_root") or ""))
    except Exception:  # noqa: BLE001 - 配置读不到就当重定位不了
        return ""
    if not root.name:
        return ""
    parts = Path(path.replace("\\", "/")).parts
    if root.name not in parts:
        return ""
    tail = parts[parts.index(root.name) + 1:]
    if not tail:
        return ""
    target = root.joinpath(*tail)
    return str(target) if target.is_file() else ""


def fetch_hosts() -> list[str]:
    """回补上云时，允许从哪些主机取文件本体。空名单 = 一个 URL 都不取。

    为什么必须是白名单（铁律 4 也要求它在配置里）：插件 erp-assistant 把文件放在若依
    那个**公共读**桶上，`files.src_path` 记的是一条 URL 而不是本机路径
    （2026-09-12 实见 8 份图纸都是这样，`https://oceanjacy-big-event.oss-cn-beijing.aliyuncs.com/jxqcsystem/…`）。
    要把这些本体接进 ERPF 自己的私有桶，就得去那个 URL 取一次。
    而 `erpf_files` 表**谁都能写**（插件直连、任何有库口令的人也能），
    不设名单等于让库里的一行字指挥客户端去访问任意地址。
    """
    try:
        from bll.config import load_oss_config

        raw = (load_oss_config() or {}).get("fetch_hosts") or []
    except Exception:  # noqa: BLE001 - 配置坏了就当不允许取，不猜
        return []
    return [str(h).strip().lower() for h in raw if str(h).strip()]


def _url_bytes(url: str) -> tuple[bytes | None, str]:
    """从 URL 取文件本体。返回 (字节, 中文说明)；不允许或取不到时字节为 None。"""
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").lower()
    allowed = fetch_hosts()
    if not host:
        return None, "这条记录的地址不是一个能取的网址。"
    if host not in allowed:
        return None, (f"不从「{host}」取文件——它不在允许的取件主机名单里"
                      "（名单在 config/oss.yaml 的 fetch_hosts）。")
    try:
        import httpx

        resp = httpx.get(url, timeout=60.0, follow_redirects=True)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 取不到就是取不到，如实说
        _log(f"取件失败 {url}: {exc!r}")
        return None, "去存放地址取这份文件没取到（网络不通或那边已经删了）。"
    return resp.content, ""


def content_for_upload(row: dict) -> tuple[bytes | None, str, str]:
    """这条记录要上传的内容。返回 (字节, 用来定后缀的文件名, 中文说明)。

    三个来源，**按可信度排**：本机实体（含数据盘搬家后的重定位）→ 记在 src_path 里的
    取件网址。都拿不到就如实说是哪一种情况，不猜、不空传。
    """
    local = _local_path_of(row)
    if local:
        try:
            return Path(local).read_bytes(), Path(local).name, ""
        except OSError as exc:
            _log(f"读不了本机文件 {local}: {exc!r}")
            return None, "", "读不了本机上的这份文件，没上传。"

    src = str(row.get("src_path") or "").strip()
    if src.lower().startswith(("http://", "https://")):
        data, said = _url_bytes(src)
        if data is None:
            return None, "", said
        from urllib.parse import unquote, urlsplit

        return data, unquote(Path(urlsplit(src).path).name), ""
    return None, "", "本机没有这份文件的实体，也没有可取件的网址，没有可上传的内容。"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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

    cli = client or oss.load_client()
    if cli is None:
        return False, oss.status_text()

    # 内容有三个来源：本机实体、数据盘搬家后的重定位、插件记在 src_path 里的取件网址
    data, name, why = content_for_upload(row)
    if data is None:
        return False, why

    sha = sha256_bytes(data)
    key = oss.blob_key(cli.cfg.key_prefix, sha, Path(name).suffix)
    try:
        if not cli.object_exists(key):
            cli.put_object(key, data)
    except oss.OssUnavailable as exc:
        _log(f"上传失败 {key}: {exc!r}")
        return False, str(exc)

    conn.execute("UPDATE files SET oss_key = ? WHERE id = ?", (key, int(file_id)))
    conn.commit()
    return True, f"已上传到云端：{name}"


def upload_pending(conn: sqlite3.Connection, *, limit: int = 200) -> tuple[int, int, str]:
    """把还没上云的文件批量补传（换机器 / 之前没配好云存储时用）。

    返回 (成功数, 失败数, 中文小结)。失败不抛——逐条尽力而为。
    """
    cli = oss.load_client()
    if cli is None:
        return 0, 0, oss.status_text()
    rows = conn.execute(
        "SELECT id FROM files WHERE oss_key IS NULL OR oss_key = ''"
        " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    if not rows:
        return 0, 0, "没有待上传的文件，全都在云端了。"
    ok_n = bad_n = 0
    reasons: dict[str, int] = {}
    for r in rows:
        ok, said = upload_file(conn, int(r["id"]), client=cli)
        if ok:
            ok_n += 1
        else:
            bad_n += 1
            reasons[said] = reasons.get(said, 0) + 1
    said = f"补传完成：成功 {ok_n} 份，没传成 {bad_n} 份。"
    if reasons:
        # **没传成的要说清是为什么**，不然人只看到一个数字，不知道是网络、是名单、
        # 还是文件本体真的没了（铁律 3 / 6）。同一个原因合并计数。
        said += "　没传成的原因：" + "；".join(
            f"{why}（{n} 份）" for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]))
    return ok_n, bad_n, said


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
