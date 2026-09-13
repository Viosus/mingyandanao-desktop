"""云端图纸：综合管理系统里的图纸 URL 登记进 files，预览时按需下载到数据盘归档（2026-09-05）。

口径
----
- `tb_hrmpdteam_order.drawing_url` 是英文逗号分隔的多个阿里云 OSS URL（桶公共读）。登记走
  `stores.register_url_file`（kind='url'，sha256 取 URL），不下载。
- **下载来源白名单写死在代码里**（同 llm_provision 的做法）：只允许若依系统那个 OSS 桶的主机；
  别的主机一律不下——服务器被改了也不会把任意网址的东西拉进数据盘。
- 落到 `<data_root>/archive/<客户>/<单号>/<原文件名>`，与本地导入的归档同一套目录；下载后回填
  `files.archive_path / size_bytes / mtime`，之后 bll/files_open.best_path 就能像本地文件一样打开。
- httpx 一律 `trust_env=False`；`transport` 只给测试注入。失败如实说（铁律 3 / 6）。
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

#: 允许下载的主机（若依系统的 OSS 桶，见结构说明第四节）
_ALLOWED_DOWNLOAD_HOSTS = ("oceanjacy-big-event.oss-cn-beijing.aliyuncs.com",)
_TIMEOUT_S = 30.0


def split_urls(text) -> list[str]:
    """逗号分隔的 URL 串 → 去空去重的列表（保持顺序）。"""
    out: list[str] = []
    for part in str(text or "").replace("\n", ",").split(","):
        u = part.strip()
        if u and u not in out:
            out.append(u)
    return out


def is_url(path: str) -> bool:
    return str(path or "").lower().startswith(("http://", "https://"))


def host_allowed(url: str) -> bool:
    try:
        host = (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return False
    return bool(host) and host in _ALLOWED_DOWNLOAD_HOSTS


def register_url_files(conn: sqlite3.Connection, order_id: int | None, customer: str,
                       urls: list[str]) -> int:
    """把若干云端图纸登记进 files（幂等），并顺手把本体接进 ERPF 私有桶。返回本次新登记的份数。

    **登记完要上云**（2026-09-12 补）：在此之前这条路只写下一条 URL，文件本体一直留在
    综合管理系统那个公共读桶上——ERPF 库里那 8 份图纸就是这么来的，「RDS 里只有个链接」
    说的正是它们。`blobs.upload_file` 会按 `config/oss.yaml` 的 `fetch_hosts` 白名单
    去取件再传进私有桶；主机不在名单里、或取不到，都只记日志不拦登记（登记本身是有效的）。
    """
    from bll.store import blobs
    from bll.store.stores import register_url_file

    new = 0
    for url in urls:
        before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        fid = register_url_file(conn, url, order_id=order_id, customer=customer)
        after = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        new += int(after > before)
        try:
            ok, said = blobs.upload_file(conn, int(fid))
            if not ok:
                import sys

                print(f"[drawings] 图纸 {fid} 没进私有桶（已登记，可补传）：{said}",
                      file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - 上云是旁路，绝不拦住登记
            import sys

            print(f"[drawings] 上云失败 {url}: {exc!r}", file=sys.stderr, flush=True)
    return new


def _target_path(conn: sqlite3.Connection, file_row: dict, url: str) -> Path:
    from bll.sources.importer import _archive_root, _safe_dir_name

    customer = str(file_row.get("customer") or "")
    order_no = ""
    oid = file_row.get("order_id")
    if oid is not None:
        row = conn.execute("SELECT contract_no, customer FROM orders WHERE id = ?", (int(oid),)).fetchone()
        if row is not None:
            order_no = str(row["contract_no"] or "")
            customer = customer or str(row["customer"] or "")
    name = unquote(Path(urlparse(url).path).name)
    if not name:
        name = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12] + ".bin"
    return _archive_root() / _safe_dir_name(customer) / _safe_dir_name(order_no) / name


def ensure_local(conn: sqlite3.Connection, file_row: dict, *,
                 transport: httpx.BaseTransport | None = None) -> tuple[str, str]:
    """云端图纸落到本机归档。返回 (本地路径, 中文说明)；失败时路径为空串。已下载的直接返回。"""
    archive = str(file_row.get("archive_path") or "")
    if archive and Path(archive).exists():
        return archive, ""
    url = str(file_row.get("src_path") or "").strip()
    if not is_url(url):
        return "", "这不是云端文件，没有可下载的地址。"
    if not host_allowed(url):
        return "", ("这份图纸的地址不在允许下载的名单里（只认综合管理系统的文件桶），"
                    "没有下载。请联系管理员核对。")
    target = _target_path(conn, file_row, url)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        with httpx.Client(trust_env=False, timeout=_TIMEOUT_S, transport=transport,
                          follow_redirects=False) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    return "", f"云端返回 {resp.status_code}，图纸没下载下来（文件可能已被移走）。"
                with open(tmp, "wb") as f:
                    for chunk in resp.iter_bytes():
                        f.write(chunk)
        os.replace(tmp, target)
    except httpx.HTTPError as exc:
        import sys

        print(f"[erp_link] 下载失败 {url}: {exc!r}", file=sys.stderr, flush=True)
        return "", "连不上云端，图纸没下载下来，请检查网络后重试。"
    except OSError as exc:
        import sys

        print(f"[erp_link] 落盘失败 {url}: {exc!r}", file=sys.stderr, flush=True)
        return "", "图纸下载了但写不进数据盘，请检查磁盘后重试。"
    try:
        stat = target.stat()
        mtime, size = stat.st_mtime, stat.st_size
    except OSError:
        mtime, size = None, None
    fid = file_row.get("id")
    if fid is not None:
        conn.execute("UPDATE files SET archive_path = ?, mtime = ?, size_bytes = ? WHERE id = ?",
                     (str(target), mtime, size, int(fid)))
        conn.commit()
    return str(target), f"已从云端下载 {target.name} 到数据盘归档。"
