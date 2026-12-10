"""车间草稿本的页图：放哪、怎么传、怎么取（2026-12-02）。

排单人的电脑把任务单页与对上的图纸页出成 PNG（`sheet_page.py` / `drawing_pages.py`），按内容的 sha256 寻址：
- **云上**：OSS `<key_prefix>shop/<sha 前 2 位>/<sha>.png`（`oss.SHOP_SUBDIR`）。直传 `OssClient`，**不进 `files` 表**
  （不是业务文件：不该出现在资源页、不占补传队列、还停在老版本的电脑也看不到它）。对象只增不改，那把密钥本来就删不了。
- **本机**：`<data_root>/shop/pages/<2 位>/<sha>.png` 是发布这一份的电脑留的底（单机没配云存储时只有这里，平板看不到）；
  `<data_root>/cache/shop/<桶>/…` 是别的电脑、网页版进程从云上取回来的缓存，超过 `pages.cache_mb` 从最旧的删。
- 取回来的字节先核 sha256 再落盘；对不上不要。

服务器上不渲染任何东西，只转发这些图。纯 bll、零 Qt。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
from pathlib import Path

from bll.store import oss

EXT = ".png"
NOT_HERE = "这一页的图取不回来。"
NO_CLOUD = "页图只在出这一版的那台电脑上，云存储没有配好，别的设备看不到。"
BAD_BYTES = "取回来的页图对不上，没有用。"

_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
_LOG = logging.getLogger(__name__)
#: 同一个 sha 的并发取件合并成一次下载
_FETCH_LOCKS: dict = {}
_FETCH_GUARD = threading.Lock()


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def valid_sha(sha) -> bool:
    return bool(_SHA_RE.match(str(sha or "")))


def _cfg() -> "oss.OssConfig":
    from bll.config import load_oss_config

    return oss.OssConfig.from_dict(load_oss_config() or {})


def object_key(sha: str, cfg: "oss.OssConfig | None" = None) -> str:
    cfg = cfg or _cfg()
    return oss.blob_key(str(cfg.key_prefix or "") + oss.SHOP_SUBDIR, sha, EXT)


def local_dir() -> Path:
    """发布这一份的电脑留的底。"""
    from bll.config import data_path

    return data_path("shop", "pages")


def cache_dir(cfg: "oss.OssConfig | None" = None) -> Path:
    """从云上取回来的缓存（按桶分开：换一家公司登录不会读到另一家的页图）。"""
    from bll.config import data_path

    cfg = cfg or _cfg()
    bucket = re.sub(r"[^A-Za-z0-9._-]", "_", str(cfg.bucket or "")) or "_unconfigured"
    return data_path("cache", "shop", bucket)


def _file_in(root: Path, sha: str) -> Path:
    return root / sha[:2] / f"{sha}{EXT}"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def keep_local(data: bytes) -> str:
    """把一张页图留在本机（发布端），交回它的 sha。已经有了就不再写。"""
    sha = sha_of(data)
    path = _file_in(local_dir(), sha)
    if not path.is_file():
        _write(path, data)
    return sha


def local_path(sha: str) -> Path | None:
    """这张页图在本机哪儿（留的底或缓存）；都没有回 None。"""
    if not valid_sha(sha):
        return None
    for root in (local_dir(), cache_dir()):
        path = _file_in(root, sha)
        if path.is_file():
            return path
    return None


def put(sha: str, *, client=None, progress=None) -> tuple:
    """把本机留底的那张页图传上云。云上已经有了就不传。交回 (传上去了没有, 那一句)。

    没配云存储：(False, NO_CLOUD)——不算错，单机的厂照样在这台电脑上用。传不上去：(False, 原因)。"""
    path = local_path(sha)
    if path is None:
        return False, NOT_HERE
    if client is None:
        client = oss.load_client()
    if client is None:
        return False, NO_CLOUD
    key = object_key(sha, client.cfg)
    try:
        if client.object_exists(key):
            return True, ""
        client.put_object(key, path.read_bytes(), content_type="image/png", progress=progress)
    except OSError as exc:
        return False, str(exc)
    return True, ""


def _lock_for(sha: str) -> threading.Lock:
    with _FETCH_GUARD:
        lock = _FETCH_LOCKS.get(sha)
        if lock is None:
            lock = _FETCH_LOCKS[sha] = threading.Lock()
        return lock


def fetch(sha: str, *, client=None) -> tuple:
    """拿到这张页图在本机的路径：本机有就用本机的，没有从云上取回来（核过 sha256 才落缓存）。交回 (路径 | None, 那一句)。"""
    if not valid_sha(sha):
        return None, NOT_HERE
    path = local_path(sha)
    if path is not None:
        return path, ""
    with _lock_for(sha):
        path = local_path(sha)
        if path is not None:
            return path, ""
        if client is None:
            client = oss.load_client()
        if client is None:
            return None, NOT_HERE
        try:
            data = client.get_object(object_key(sha, client.cfg))
        except OSError as exc:
            _LOG.warning("车间：页图 %s 取不回来：%s", sha[:12], exc)
            return None, NOT_HERE
        if sha_of(data) != sha:
            return None, BAD_BYTES
        path = _file_in(cache_dir(client.cfg), sha)
        try:
            _write(path, data)
        except OSError as exc:
            _LOG.warning("车间：页图 %s 落不了缓存：%s", sha[:12], exc)
            return None, NOT_HERE
        return path, ""


def prune(cache_mb: int | None = None) -> int:
    """缓存超过上限就从最久没用的删起，交回删了几张。发布端留的底不动。"""
    if cache_mb is None:
        from bll.shop.config import settings

        cache_mb = settings()["pages"]["cache_mb"]
    root = cache_dir()
    if not root.is_dir():
        return 0
    files = []
    total = 0
    for path in root.rglob(f"*{EXT}"):
        try:
            stat = path.stat()
        except OSError:
            continue
        files.append((stat.st_atime, stat.st_size, path))
        total += stat.st_size
    limit = int(cache_mb) * 1024 * 1024
    removed = 0
    for _atime, size, path in sorted(files):
        if total <= limit:
            break
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    return removed
