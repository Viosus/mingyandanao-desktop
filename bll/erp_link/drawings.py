"""云端图纸：综合管理系统里的图纸 URL 登记进 files，并接进 ERPF 私有桶（2026-09-05 起）。

口径
----
- `tb_hrmpdteam_order.drawing_url` 是英文逗号分隔的多个阿里云 OSS URL（桶公共读）。登记走
  `stores.register_url_file`（kind='url'，sha256 取 URL）；登记完 `blobs.upload_file` 按
  `config/oss.yaml` 的 `fetch_hosts` 白名单取回本体传进私有桶。
- **下载来源白名单写死在代码里**（同 llm_provision 的做法）：只允许若依系统那个 OSS 桶的主机；
  别的主机一律不认——服务器被改了也不会把任意网址的东西拉进数据盘。
- 取件（打开 / 核对 / AI 读）统一走 `blobs.materialize`：落 `<data_root>/cache/blobs/`、不写库。
  原先这里的 `ensure_local`（把云端图纸下到 `<data_root>/archive/<客户>/<单号>/` 并回写
  `files.archive_path`）2026-09-15 删——用户「本机备份目录去掉」，且它在生产代码里早已零调用。
"""

from __future__ import annotations

import sqlite3
from urllib.parse import urlparse

#: 允许下载的主机（若依系统的 OSS 桶，见结构说明第四节）
_ALLOWED_DOWNLOAD_HOSTS = ("oceanjacy-big-event.oss-cn-beijing.aliyuncs.com",)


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

