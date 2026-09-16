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
- **云端为真，本机只是缓存**（2026-09-12 用户「绝对不能把读取本地文件变成主要读取方法」改的口径）：
  取件一律走 `materialize`，落 `<data_root>/cache/blobs/<桶名>/<对象键>`，**不再回写 `archive_path`**。
  `<data_root>/archive/` 从此只是「本地备份 + 人看的订单文件夹」，清掉也不影响读取。
  在此之前 `ensure_local` 把回取结果写成永久归档，云端文件被打开一次就「变成」本地文件，
  第二次起再也不走云端——那正是「读本地成了主路径」的机制。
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


def blob_source_dirs() -> list[str]:
    r"""补传找不着本体时，还允许去哪几个目录里翻。空名单（缺省）= 一个都不翻。

    2026-09-12 实见的历史包袱：#48 / #51 两份导出物的 `src_path` 记的是
    `D:\明之言ERPF系统_data\exports\…`，而那台机器的 data_root 早搬到 E 盘、
    导出目录也被人改到了 data_root 之外——`_relocated` 按 data_root 相对位置找不着，
    于是这两份永远补传不上去。给人一个「就在这几个目录里找」的出口。
    目录由人在设置页选（`paths.yaml` 在 `_WRITABLE` 白名单里，铁律 4）。
    """
    try:
        from bll.config import load_paths_config

        raw = (load_paths_config() or {}).get("blob_source_dirs") or []
    except Exception:  # noqa: BLE001 - 配置坏了就当没配，不猜
        return []
    return [str(d).strip() for d in raw if str(d).strip()]


_SOURCE_SCAN_CAP = 20000


def _from_source_dirs(row: dict) -> str:
    """在 `blob_source_dirs` 里找这份文件的本体。**找不到、或认不准，一律返回空串。**

    认定条件是**内容哈希逐位相符**，不是「同名」也不是「同名且同大小」：
    猜错的代价不是「没传」，是**把另一份文件的内容传上去并从此以假乱真**（铁律 3，
    同 `_relocated` 那条注释的理由）。所以：
    - `kind == 'url'` 的行不走这条路——那种行的 `files.sha256` 是 **URL 的哈希**
      （见 `stores.register_url_file`），拿它核内容永远不符，白扫一遍；况且它本来就有取件网址。
    - `files.sha256` 不是 64 位十六进制（插件直写的行可能什么都有）→ 不核对就不敢认，直接放弃。
    同名只是**便宜的预筛**：先按文件名找候选，`size_bytes` 有值就再筛一道大小，最后才算哈希。
    """
    if str(row.get("kind") or "") == "url":
        return ""
    want_sha = str(row.get("sha256") or "").strip().lower()
    if len(want_sha) != 64 or any(c not in "0123456789abcdef" for c in want_sha):
        return ""
    dirs = blob_source_dirs()
    if not dirs:
        return ""
    name = ""
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if raw and not raw.lower().startswith(("http://", "https://")):
            name = Path(raw.replace("\\", "/")).name
            if name:
                break
    if not name:
        return ""
    try:
        want_size = int(row.get("size_bytes")) if row.get("size_bytes") is not None else None
    except (TypeError, ValueError):
        want_size = None

    seen = 0
    for d in dirs:
        base = Path(d)
        try:
            if not base.is_dir():
                continue
            for cand in base.rglob(name):
                seen += 1
                if seen > _SOURCE_SCAN_CAP:
                    _log(f"在 {d} 下翻得太久了，停在 {_SOURCE_SCAN_CAP} 个候选")
                    return ""
                if not cand.is_file():
                    continue
                if want_size is not None and cand.stat().st_size != want_size:
                    continue
                if content_sha256(cand) == want_sha:
                    return str(cand)
        except OSError as exc:
            _log(f"翻 {d} 出错: {exc!r}")
    return ""


def content_for_upload(row: dict) -> tuple[bytes | None, str, str]:
    """这条记录要上传的内容。返回 (字节, 用来定后缀的文件名, 中文说明)。

    三个来源，**按可信度排**：本机实体（含数据盘搬家后的重定位）→ 人指定的找件目录里
    **内容哈希相符**的那一份 → 记在 src_path 里的取件网址。
    都拿不到就如实说是哪一种情况，不猜、不空传。
    """
    local = _local_path_of(row) or _from_source_dirs(row)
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


# ---------------------------------------------------------------- 本机缓存（2026-09-12）

def _oss_cfg() -> "oss.OssConfig":
    """当前 OSS 配置。**不要求它可用**——算缓存路径时配置没配好也得算得出来。"""
    from bll.config import load_oss_config

    return oss.OssConfig.from_dict(load_oss_config() or {})


def cache_root(cfg: "oss.OssConfig | None" = None) -> Path:
    """本机缓存根 `<data_root>/cache/blobs/<桶名>/`。

    **与 `archive/` 分开是有意的**（2026-09-12 用户「绝对不能把读取本地文件变成主要读取方法」）：
    `archive/` 是「本地备份 + 人看的订单文件夹」，缓存是「云端对象在本机的副本」，可随时清。
    按桶名分目录：RDS 与 OSS 每家客户公司各一套，换账号登录另一家时桶名不同，缓存天然隔离，
    不会把 A 公司的文件当成 B 公司同名文件读出来。
    """
    from bll.config import data_root

    cfg = cfg or _oss_cfg()
    bucket = _safe_seg(cfg.bucket) or "_unconfigured"
    return data_root() / "cache" / "blobs" / bucket


def _safe_seg(text: str) -> str:
    """一段能当目录名的字符串（桶名/键段都可能带奇怪字符）。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in str(text or "").strip()).strip(". ")
    return out[:120]


def cache_path_for(cfg: "oss.OssConfig", oss_key: str) -> Path:
    """这个对象在本机缓存里的位置。**由 `oss_key` 推导，不由 `files.sha256`**。

    为什么不能用 `files.sha256`（2026-09-12 实查）：
    - 插件 erp-assistant 写的 URL 行，`files.sha256` 存的是 **URL 的哈希**
      （见 `stores.register_url_file`，实测 id=1 与 `sha256(src_path)` 逐字吻合）；
    - 那批件补传后的 `oss_key` 才是内容哈希，两者天然对不上。
    `oss_key` 是「要下载的那个对象」的唯一身份，不管它是 ERPF 的内容寻址键
    （`erpf/blobs/<2位>/<sha256><ext>`）还是插件的 UUID 键
    （`erpf/blobs/erp-assistant/<2位>/<UUID><ext>`），照抄它的结构落目录即可。
    """
    key = str(oss_key or "").strip().lstrip("/")
    prefix = str(cfg.key_prefix or "")
    rel = key[len(prefix):] if prefix and key.startswith(prefix) else key
    parts = [_safe_seg(p) for p in rel.split("/") if p not in ("", ".", "..")]
    if not parts:
        parts = ["blob"]
    return cache_root(cfg).joinpath(*parts)


def _is_blob_key(cfg: "oss.OssConfig", oss_key: str) -> str:
    """这个键是不是 `oss.blob_key` 那种**内容寻址**键。是就返回键里那 64 位 sha256，否则空串。"""
    import re

    key = str(oss_key or "").strip()
    prefix = re.escape(str(cfg.key_prefix or ""))
    m = re.match(rf"^{prefix}[0-9a-f]{{2}}/([0-9a-f]{{64}})(\.[^/]*)?$", key)
    return m.group(1) if m else ""


def expected_sha(cfg: "oss.OssConfig", row: dict) -> str:
    """这份文件的内容应当是什么哈希。**拿不准就返回空串 = 不核对**（只记日志，不拦）。

    三种形态（2026-09-12 实查共库 85 行得出，`CLAUDE.md`「读共库要兜得住没见过的值」同一条通则）：
    1. ERPF 自己写的行（`kind != 'url'` 且键是内容寻址）→ `files.sha256` 就是内容哈希；
    2. `kind == 'url'` 的行（插件送来的图纸，`files.sha256` 是 URL 哈希）→ 用**键里**那 64 位；
    3. 插件自己写的 UUID 键（`erpf/blobs/erp-assistant/…`，实见 #14 #15）→ 两者都不是内容哈希，
       **不核对**。那是插件的对象，我们手里没有它的哈希；拦下来等于把插件传的文件全判成坏的。
    """
    in_key = _is_blob_key(cfg, str(row.get("oss_key") or ""))
    if not in_key:
        return ""
    if str(row.get("kind") or "") == "url":
        return in_key
    own = str(row.get("sha256") or "").strip().lower()
    return own if len(own) == 64 else in_key


def has_unsynced_local_change(row: dict, local: str) -> bool:
    """本机这份改过、还没回传云端吗。

    用户 2026-09-12 拍板：「本机改过但没同步的，读本地并提示同步」——所以这条必须判准，
    判错了就会拿云端的旧内容盖掉人刚改的东西。

    **写成显式分支，不许靠比较隐式处理**：`files.mtime` 有大量 `None`
    （`upload_file` 不写它，只有 `ensure_local` 落盘时才回写；本机从没有过实体的行就是 None），
    而 `None > x` 在 Python 3 上直接 TypeError。
    """
    if not local:
        return False                       # 本机压根没有这份文件，谈不上「本地改动」
    known = row.get("mtime")
    if known is None:
        return False                       # 库里没记过基准时间，没法判「比基准新」
    try:
        st = Path(local).stat()
    except OSError:
        return False
    if st.st_mtime <= float(known) + 1.0:   # 1 秒容差：不同文件系统的时间精度不一样
        return False
    try:
        return content_sha256(local) != str(row.get("sha256") or "")
    except OSError:
        return False


def is_cached(row: dict, cfg: "oss.OssConfig | None" = None) -> bool:
    """这份文件在本机缓存里有没有（只看在不在，不核哈希）。界面标注用。"""
    key = str(row.get("oss_key") or "").strip()
    if not key:
        return False
    return cache_path_for(cfg or _oss_cfg(), key).is_file()


def pending_count(conn: sqlite3.Connection) -> int:
    """库里还有几份没上云。设置页用它告诉人「迁移完没完」。"""
    row = conn.execute("SELECT COUNT(1) AS n FROM files WHERE oss_key IS NULL OR oss_key = ''").fetchone()
    return int(row["n"] if row is not None else 0)


_FULL_COLS = ("id, sha256, src_path, archive_path, oss_key, kind, order_id,"
              " customer, mtime, size_bytes")


def _full_row(conn: sqlite3.Connection, row: dict) -> dict:
    """把调用方给的（常常只有几列的）dict 补成全列。

    界面那几处传过来的行来自各自的 SELECT，往往没有 `mtime` / `sha256`——
    而缓存核对与「本机改动」判定正靠这两列，缺了就会走错分支。
    """
    out = dict(row)
    fid = out.get("id")
    if fid is None:
        return out
    try:
        full = conn.execute(f"SELECT {_FULL_COLS} FROM files WHERE id = ?", (int(fid),)).fetchone()
    except Exception:  # noqa: BLE001 - 查不到就用调用方给的，别把取件整条路拖黄
        return out
    if full is None:
        return out
    merged = dict(full)
    merged.update({k: v for k, v in out.items() if v not in (None, "")})
    # 这几列以库里为准：调用方的行可能是旧的（补传/回传之后库里已经变了）
    for key in ("oss_key", "sha256", "mtime", "size_bytes", "kind"):
        merged[key] = full[key]
    return merged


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

    # 内容来自**本机一份真实文件**时，顺手把它的 mtime / 大小记成基准（2026-09-12）。
    # 这是 `has_unsynced_local_change` 判「本机改过没回传」的唯一基准：没有基准就判不出来。
    # **内容来自取件网址时绝不写** —— 本机压根没有实体，写一个 mtime 就是编一个不存在的事实，
    # 而基准一旦是编的，判据就全错（erpf-cc 2026-09-12 提醒）。
    local = _local_path_of(row)
    sets, params = ["oss_key = ?"], [key]
    if local:
        try:
            st = Path(local).stat()
            sets += ["mtime = ?", "size_bytes = ?"]
            params += [st.st_mtime, st.st_size]
        except OSError:
            pass
    conn.execute(f"UPDATE files SET {', '.join(sets)} WHERE id = ?", (*params, int(file_id)))
    conn.commit()
    return True, f"已上传到云端：{name}"


def upload_pending(conn: sqlite3.Connection, *, limit: int = 200) -> tuple[int, int, str]:
    """把还没上云的文件批量补传（换机器 / 之前没配好云存储时用）。

    返回 (成功数, 失败数, 中文小结)。失败不抛——逐条尽力而为。

    **按 id 升序取，不是降序（2026-09-12 改）**：这一条挡的是「老行永远轮不到」。
    待传的行数一旦超过 `limit`，降序就每轮都只盯着最新那 200 行；传成的会退出待传集合、
    腾出的位置又被下一批新行补上，**库底那几份最早没上云的文件一辈子传不上去**，
    而它们恰恰是最可能本机实体已经不在了的。升序则相反：传成一个就永久少一个，
    队列从头往后排干，扫到的就是「最该救的那几份」。
    """
    cli = oss.load_client()
    if cli is None:
        return 0, 0, oss.status_text()
    rows = conn.execute(
        "SELECT id FROM files WHERE oss_key IS NULL OR oss_key = ''"
        " ORDER BY id ASC LIMIT ?", (int(limit),)).fetchall()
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


def _put_cache(target: Path, data: bytes) -> bool:
    """把字节原子落进缓存。失败只记日志返回 False（缓存写不进不该把取件整条路拖黄）。"""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return True
    except OSError as exc:
        _log(f"缓存落盘失败 {target}: {exc!r}")
        return False


def materialize(conn: sqlite3.Connection, file_row: dict, *,
                client: "oss.OssClient | None" = None) -> tuple[str, str]:
    """把一条 files 记录变成**本机一个能打开的路径**。返回 (路径, 中文说明)；拿不到时路径为空串。

    定位（2026-09-12 用户：「要做到去本地化，可以在本地有备份，**绝对不能把读取本地文件
    变成主要读取方法**」）
    ------------------------------------------------------------------------------------
    在此之前，读取侧是彻底的本地优先：`best_path` 纯看本机路径、`ensure_local` 本地命中即返回
    且拉回来还回写 `archive_path`——云端文件被打开一次就「变成」本地文件，第二次起再也不走云端。
    现在翻过来：**云端对象（`files.oss_key`）是真值，本机只是按对象键命名的缓存**。

    取件顺序（每一步都有理由，别随手调换）：
    1. **没有 `oss_key`** = 还没上云。有本体（本机文件 / 取件网址）就**先补传**、传成了按云端走；
       传不上去时本机那份只是暂时的种子，交出去但把「还没上云 + 为什么」说全；连本体都没有就
       空手而归并说清楚（2026-09-15 起不再把本机那份直接当读取结果——那是「本机为真」）。
    2. **本机改过还没回传**（`has_unsynced_local_change`）→ **读本机那份**并提示同步。
       用户拍板：不覆盖、不弹窗——人刚改完的东西不能被云端的旧内容盖掉。
    3. **缓存命中且哈希对得上** → 用缓存（省流量的效果照旧有，只是不再拿它当真值）。
    4. **本机备份哈希对得上** → 复制成缓存种子，不下载。
    5. 下载 → 核哈希 → 落缓存。**取不到就取不到**，不再退回本机那份（它没过第 4 步的核对）。

    **读取路径零写库**：不回写 `archive_path`、不写 `mtime`——那是「本地备份」和「上传基准」的
    语义，取件只是取件。写库留给 `upload_file` / `resync_if_changed`。
    """
    row = _full_row(conn, dict(file_row))
    cfg = client.cfg if client is not None else _oss_cfg()
    key = str(row.get("oss_key") or "").strip()
    local = _local_path_of(row)

    # ---- 1. 还没上云：先补传，让云端成为真值 ----
    # 2026-09-15 用户「把整个应用里面所有链接本地盘的接口全都弃用」：原先本机有实体就直接
    # 当读取结果交出去——那正是「本机为真」。现在有本体（本机文件 / 取件网址）就**先传上去**，
    # 传成了走下面的缓存流程；传不上去（云存储没配好、网断了）时本机那份只是**暂时的种子**，
    # 交出去但把「还没上云 + 为什么」说全，人才知道这份文件别的机器还看不见。
    if not key:
        src = str(row.get("src_path") or "").strip()
        fid = row.get("id")
        is_url = src.lower().startswith(("http://", "https://"))
        if fid is not None and (local or is_url):
            ok, said = upload_file(conn, int(fid), client=client)
            if ok:
                row = _full_row(conn, {"id": int(fid)})
                key = str(row.get("oss_key") or "").strip()
                local = _local_path_of(row)
            elif local:
                return local, f"这份文件还没上云（{said}），暂时读的是本机那份；云存储通了会自动补传。"
            else:
                return "", said
        if not key:
            where = src or "未提供"
            return "", (f"这份文件还没上云，本机也找不到（记录里写的是 {where}）。"
                        "请把原件重新导入一次。")

    # ---- 2. 本机改过、还没回传 ----
    if has_unsynced_local_change(row, local):
        return local, "本机改过这份文件、还没同步到云端；打开的是本机那份，点「同步到云端」回传。"

    cache = cache_path_for(cfg, key)
    want = expected_sha(cfg, row)

    # ---- 3. 缓存命中 ----
    if cache.is_file():
        if not want:
            return str(cache), ""          # 插件的 UUID 键：核不了，只能信缓存
        try:
            if content_sha256(cache) == want:
                return str(cache), ""
        except OSError:
            pass
        _log(f"缓存与记录的哈希对不上，删掉重取：{cache}")
        try:
            cache.unlink()
        except OSError:
            pass

    # ---- 4. 本机备份当种子（哈希对得上才信）----
    if local and want:
        try:
            if content_sha256(local) == want and _put_cache(cache, Path(local).read_bytes()):
                return str(cache), ""
        except OSError:
            pass

    # ---- 5. 下载 ----
    # 走到这一步的本机副本**没有通过第 4 步的哈希核对**，与云端真值对不上（或核不了）。
    # 原先云取不到就把它交出去、加一句「可能不是最新的」——那是拿一份已知对不上的东西
    # 当结果，2026-09-15 起不再退回本机（用户「所有链接本地盘的接口全都弃用」）。
    cli = client or oss.load_client()
    if cli is None:
        return "", oss.status_text()
    try:
        data = cli.get_object(key)
    except oss.OssUnavailable as exc:
        _log(f"下载失败 {key}: {exc!r}")
        return "", f"云端没取回来：{exc}"
    if want and sha256_bytes(data) != want:
        # 云上那份与库里记的对不上：**不落盘、不将就**，这是数据完整性问题（铁律 3）
        return "", "云端那份文件与记录的哈希对不上，没有取用；请联系管理员核对。"
    if not _put_cache(cache, data):
        return "", "文件从云端取回来了但写不进数据盘，请检查磁盘后重试。"
    return str(cache), f"已从云端取回 {cache.name}。"


def ensure_local(conn: sqlite3.Connection, file_row: dict, *,
                 client: "oss.OssClient | None" = None) -> tuple[str, str]:
    """取件。名字留给既有调用方与测试；实现见 `materialize`（2026-09-12 起云端为真、本机为缓存）。"""
    return materialize(conn, file_row, client=client)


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
                      client: "oss.OssClient | None" = None,
                      local_path: str = "") -> tuple[bool, str]:
    """本机用别的程序改过这份文件后，把新内容回传云端（2026-09-07 用户第 3 条
    「所有格式都需要可以用本地应用编辑，然后同步到云端」）。

    判变两步：先比 mtime / 大小（便宜），变了再算 sha256（准）；内容没变只更新 mtime。
    变了 → 按新内容寻址上传新对象、回填 sha256 / oss_key / mtime / size，记一笔变更日志。
    老对象留在云上（内容寻址，天然就是历史版本）。返回 (是否回传了, 中文说明)；失败不抛。

    `local_path`：**改的那份到底在哪，由调用方说了算**（2026-09-12）。取件改成
    云端为真之后，Excel 编辑页打开的是 `cache/blobs/<键>` 那份缓存，而 `archive_path`
    指的是导入时留的备份——两份不是同一个文件。不传这个参数就退回老口径（认归档那份），
    旧调用方行为逐字不变。
    """
    row = conn.execute(
        "SELECT id, sha256, src_path, archive_path, oss_key, order_id, mtime, size_bytes"
        " FROM files WHERE id = ?", (int(file_id),)).fetchone()
    if row is None:
        return False, "库里没有这条文件记录。"
    row = dict(row)
    local = str(local_path or "").strip() or _local_path_of(row)
    if not local or not Path(local).is_file():
        return False, "本机没有这份文件的实体，没有可回传的内容。"
    # 说给人听的名字：缓存文件的文件名是一串哈希，报「已把 3f9a…c1.xlsx 回传」没人看得懂。
    shown = (Path(str(row.get("archive_path") or "")).name
             or Path(str(row.get("src_path") or "")).name or Path(local).name)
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
    if old_mtime is not None and st.st_mtime <= float(old_mtime) + 1.0:
        # **比基准旧的那份不是「本地改动」，是躺在那儿的备份**（2026-09-12 实测踩出来的）。
        # 本机现在有两份实体：`cache/blobs/<键>` 是取回来的副本，`archive/` 是导入时留的备份。
        # 人在缓存那份上改完回传之后，`files.sha256` 已经是新内容，而归档那份还是老内容——
        # 只比「stat 一不一样」就会把这份老备份当成新改动传上去，**把人刚改的东西悄悄覆盖回旧版**。
        # 改动一定让 mtime 变新，所以「不比基准新」就一定不是改动（1 秒容差同
        # `has_unsynced_local_change`，两处判据必须是同一条）。
        return False, "这份本机文件比云端那份旧，没有回传——它是导入时留的备份，不是刚改过的那份。"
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
    # 改的若是缓存里那份，它的文件名是**老键**——内容已经变了，名字就不再对应内容了。
    # 把它搬到新键的位置：不搬的话下次取件一核哈希就判「缓存坏了」，白下载一遍。
    if old_key and old_key != key:
        try:
            old_cache = cache_path_for(cli.cfg, old_key)
            if Path(local) == old_cache:
                new_cache = cache_path_for(cli.cfg, key)
                new_cache.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old_cache, new_cache)
                local = str(new_cache)
        except OSError as exc:
            _log(f"缓存改名失败 {old_key} -> {key}: {exc!r}")
    conn.execute("UPDATE files SET sha256 = ?, oss_key = ?, mtime = ?, size_bytes = ? WHERE id = ?",
                 (sha, key, st.st_mtime, st.st_size, int(file_id)))
    from bll.store import changelog

    changelog.record(conn, action="sync_cloud", entity_kind="file", entity_id=int(file_id),
                     order_id=row.get("order_id"), field="云端对象",
                     old=old_key.rsplit("/", 1)[-1][:16] if old_key else "",
                     new=key.rsplit("/", 1)[-1][:16], note=shown, commit=False)
    conn.commit()
    return True, f"已把本机改过的 {shown} 回传云端。"
