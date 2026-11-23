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
  云端图纸那种行（`kind='url'`）的 `files.sha256` 存的是 URL 的哈希（插件 erp-assistant 写的，以及
  2026-10-14 之前若依同步登记的老行，原 `stores.register_url_file`），
  拿它当键会把不同内容指到一起。`files.sha256` 本身一个字不改（register_file 的幂等靠它）。
- **同键即同内容**：传之前先 HEAD 一次，云上已有就只记键不重传（省流量，也让重复导入零成本）。
- **云端为真，本机只是缓存**（2026-09-12 用户「绝对不能把读取本地文件变成主要读取方法」改的口径）：
  取件一律走 `materialize`，落 `<data_root>/cache/blobs/<桶名>/<对象键>`，**不再回写 `archive_path`**。
  `<data_root>/archive/` 从此只是「本地备份 + 人看的订单文件夹」，清掉也不影响读取。
  在此之前 `ensure_local` 把回取结果写成永久归档，云端文件被打开一次就「变成」本地文件，
  第二次起再也不走云端——那正是「读本地成了主路径」的机制。
- 私有桶：本模块不产生任何可访问链接。原先另有一个给界面预览准备的 `preview_url`（临时签名 URL），
  界面一次都没接过它（预览一律先 `materialize` 取回本机再开），只剩用例在调，2026-10-04 卡顿与瘦身第五波
  删了；`oss.signed_get_url` 照旧留在 OssClient 上，只给 `tools/oss_smoke.py` 冒烟用。

知识库原件（2026-11-08，用户：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」）
------------------------------------------------------------------------------------------------
拖进「公司知识」「行业通识」的那份原件也是 `files` 的一行（`doc_kind = kind = 'kb_original'`，判据只在
`customer_overview.is_kb_original`），这里管它的几条：
- **键在 kb 分区**：`key_prefix_for` 对 kb 行给 `<配置的前缀>kb/`（两家公司都落在 `erpf/blobs/kb/`），别的行照旧；
  `_is_blob_key` 认得这一段——不认的话 kb 键静默不核哈希，缓存坏了也照样交出去。
- **原件只读**：`upload_file` 对 kb 行核「这次要传的字节 sha256 == files.sha256」，对不上不传（传上去就是另一份内容
  顶着原件的名义）；`resync_if_changed` 碰到 kb 行一律不回传（Excel 页、资源页「同步到云端」、AI `excel_set_cells`、
  网页 excel_work 走的都是它）；`materialize` 对 kb 行跳过「本机改过还没回传」那一步（缓存被谁改了，下一次按哈希核出来重取），
  还没上云、这一次也没传上去时，种子只在内容还是登记时那一份时才交出去（`_kb_seed_refusal`，2026-11-08 复核补的：
  原先传不上去就把种子照交，云存储没配好时连核都没核）。
- **补传分开**：`upload_pending` 不碰 kb 行——原件的种子只在登记它的那台机器上，别的机器去补传只会每半小时撞一次
  「本机没有这份文件」、底栏跟着红；kb 行由 `bll/knowledge/originals.upload_missing` 只挑种子在本机的传。
- `upload_file(content_path=)`：别的机器登记、还没上云的原件，这台机器拖进同一份时拿**这一份**补传（核同一道 sha），
  那一行记着的 src_path 一个字不改。
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from pathlib import Path

from bll import errtext
from bll.store import oss


def _log(msg: str) -> None:
    print(f"[blobs] {msg}", file=sys.stderr, flush=True)


def _file_row(conn: sqlite3.Connection, file_id: int) -> dict | None:
    # doc_kind 一起取（2026-11-08）：上传要按它分知识库原件与业务文件（键的分区、内容核对）
    row = conn.execute(
        "SELECT id, sha256, src_path, archive_path, oss_key, kind, doc_kind, order_id, customer"
        " FROM files WHERE id = ?", (int(file_id),)).fetchone()
    return dict(row) if row is not None else None


def _is_kb(row) -> bool:
    """这一行是不是知识库原件。判据只在 `customer_overview.is_kb_original`（延迟 import：那个模块要读配置、
    订单筛选，不让存储最底下这一层一导入就把它们带进来）。"""
    if row is None:
        return False
    from bll.store.customer_overview import is_kb_original

    return is_kb_original(row)


#: kb 行这一次要传的字节与登记时的内容对不上（2026-11-08）：原件只读，传上去就是另一份内容顶着原件的名义
KB_CONTENT_MISMATCH_SAID = "本机那份原件和登记时的内容对不上，没有上传。"
#: `content_path` 给的那一份与这一行登记的内容对不上（业务文件那一支；现在只有知识库原件会给 content_path）
GIVEN_CONTENT_MISMATCH_SAID = "这一份和登记时的内容对不上，没有上传。"
#: `content_path` 给的那一份读不到
GIVEN_CONTENT_UNREADABLE_SAID = "本机这一份读不到，没有上传。"
#: kb 行不回传（2026-11-08）：原件只读，改过的那份留在本机，下一次取件按哈希核出来重取
KB_NO_RESYNC_SAID = "这一份是知识库里的原件，不回传。"
#: 原件还没上云、这一次也没传上去，本机那份种子却和登记时的内容对不上（2026-11-08 复核）：不拿它当原件交出去
KB_SEED_CHANGED_SAID = "这份原件还没上云，本机那份和登记时的内容对不上，没有取用。"
#: 同上，本机那份种子读不出来（核不了内容，也就不交）
KB_SEED_UNREADABLE_SAID = "这份原件还没上云，本机那份读不出来。"
#: 要改知识库原件时那一句（2026-11-08）：AI `excel_set_cells`、网页 Excel 页保存与「转成 xlsx」之前说，一格都不写。
#: 放在这里是因为「原件只读」的口径在这个模块（上传核内容、不回传），两处调用方共用这一句
KB_READONLY_SAID = "这一份是知识库里的原件，只能看，没有改。"


def key_prefix_for(cfg: "oss.OssConfig", row) -> str:
    """这一行的对象键前缀：知识库原件 `<配置的前缀>kb/`，别的行就是配置的前缀（2026-11-08）。

    **从配置的前缀推**，不写死 `erpf/blobs/`：前缀是按公司下发的配置，两家现在都是 `erpf/blobs/`，
    kb 原件跟着落在 `erpf/blobs/kb/`——锦绣前程那把密钥只许读写 `erpf/blobs/*`，另起顶层目录就写不进去。"""
    prefix = str(getattr(cfg, "key_prefix", "") or "")
    return prefix + oss.KB_SUBDIR if _is_kb(row) else prefix


#: `_local_path_of` 的三种用途（2026-11-04 安全评估 A1 / A7）
READ, UPLOAD, EDITED = "read", "upload", "edited"


def _local_path_of(row: dict, purpose: str = READ) -> str:
    """这条记录在本机能读到的路径：归档优先（原件可能被客户挪走），其次原件。URL 不算。

    记着的路径指向**别的数据盘**时还会再试一次（见 `_relocated`）——
    出差包从 D 盘搬到 E 盘之后，库里那些老路径全都指不着了。

    **每一个候选都要过 `_trusted_local(…, purpose)`**（2026-11-04 安全评估 A1 / A7）：`erpf_files` 谁都能写，
    库里一行字不许指挥程序去读任意一份文件——网页服务端会把它交给浏览器，电脑版会把它补传进桶里。
    `purpose`：`READ` 交给本机打开 / 读、`UPLOAD` 当补传的内容、`EDITED` 当「本机改过要回传」的那一份。
    """
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if not raw or raw.lower().startswith(("http://", "https://")):
            continue
        if _remote_like(raw):
            continue                       # 先拦：is_file 一碰 UNC 路径就会去连那台机器
        hit = _trusted_local(raw, row, purpose)
        if hit:
            return hit
        moved = _relocated(raw)
        if moved:
            hit = _trusted_local(moved, row, purpose)
            if hit:
                return hit
    return ""


#: 数据盘根下面本程序自己往里放文件的几处：取件缓存（含粘贴的图、转正的副本）、导出产物、老的归档副本。
#: 库里记的路径落在这几处才不用核内容就认（2026-11-04 安全评估 A1 / A7）。
#: **`config/`、`auth/`、`logs/` 不在里面**——那里是密钥、登录凭证与运行记录。
_OWN_DIRS = ("cache", "exports", "archive")


def _remote_like(raw: str) -> bool:
    r"""网络路径与设备路径（`\\host\share`、`//host/x`、`\\?\…`、`\\.\…`）一律不碰。

    电脑版对一条 UNC 路径调 `is_file`，Windows 就会拿当前用户的身份去连那台机器——
    库里一行字就能把同事的 NTLM 哈希送出去。
    """
    return raw.replace("/", "\\").startswith("\\\\")


def _own_place(tail: tuple[str, ...]) -> bool:
    """数据盘根之后的相对位置是不是本程序自己放文件的地方。"""
    if not tail:
        return False
    if tail[0].casefold() in _OWN_DIRS:
        return True
    # 网页版每个人的暂存：<data_root>/web/users/<人>/staged/<号>/<原名>（web/server/staging.py）
    return (len(tail) >= 5 and tail[0].casefold() == "web" and tail[1].casefold() == "users"
            and tail[3].casefold() == "staged")


def _tail_in_data_root(path: Path) -> tuple[str, ...] | None:
    """这条路径在数据盘根里面的话，交回根之后的那几段；不在里面（或判不出）交 None。"""
    try:
        from bll.config import data_root

        root = data_root().resolve()
        return path.resolve().relative_to(root).parts
    except (ValueError, OSError, RuntimeError):
        return None
    except Exception:  # noqa: BLE001 - 配置读不到就当不在数据盘里
        return None


#: (路径, 大小, 改动时间) → 内容 sha256。数据盘外的原件每次取件都要核一遍内容，记住省得反复读大文件。
_SHA_MEMO: dict[tuple[str, int, int], str] = {}
_SHA_MEMO_MAX = 512


def _memo_sha(path: Path) -> str:
    st = path.stat()
    key = (str(path), int(st.st_size), int(st.st_mtime_ns))
    hit = _SHA_MEMO.get(key)
    if hit is None:
        hit = content_sha256(path)
        if len(_SHA_MEMO) >= _SHA_MEMO_MAX:
            _SHA_MEMO.clear()
        _SHA_MEMO[key] = hit
    return hit


def _trusted_local(raw: str, row: dict, purpose: str = READ) -> str:
    """库里记的这条本机路径能不能当这份文件用。能用交回路径，不能用交空串。

    规矩（2026-11-04 安全评估 A1 / A7）：
    1. 网络路径、设备路径、相对路径一律不认；
    2. 落在数据盘里本程序自己放文件的几处（`_OWN_DIRS`、网页版暂存）三种用途都认；
    3. 别的地方：
       - **网页服务端一概不认**——服务器上数据盘以外是别家公司的数据盘与 `/opt/erpf/private`，
         交出去就进了浏览器；
       - 电脑版 `READ`（在这台机器上打开、读）照旧认——读的是这台机器自己的文件，不出这台机器；
       - 电脑版 `UPLOAD`（补传进桶里）只认**内容 sha256 等于这一行登记的**——往库里写一行指向同事本机
         某份文件的记录，写的人不知道那份文件的哈希，于是传不进桶里、他也就拿不到；
       - `EDITED`（当「本机改过要回传」的那一份）不认——人在程序里改的是缓存或归档那份，
         数据盘外的文件变了内容，回传就是把同事本机的文件送进桶里。
    """
    if not raw or _remote_like(raw):
        return ""
    path = Path(raw)
    try:
        if not path.is_absolute() or not path.is_file():
            return ""
    except OSError:
        return ""
    tail = _tail_in_data_root(path)
    if tail is not None and _own_place(tail):
        return raw
    from bll import context

    if context.current() is not None or purpose == EDITED:
        return ""
    if purpose == READ:
        return raw
    want = str(row.get("sha256") or "").strip().lower()
    if len(want) != 64:
        return ""
    try:
        return raw if _memo_sha(path) == want else ""
    except OSError:
        return ""


def _untrusted_local(row: dict) -> str:
    """记着的本机路径上确实有一份文件、却没过 `_trusted_local` 的话，交回那条路径（说给人听用）。

    网页服务端恒交空串：说「那份对不上」等于告诉浏览器服务器上那个位置有没有文件。
    """
    from bll import context

    if context.current() is not None:
        return ""
    for key in ("archive_path", "src_path"):
        raw = str(row.get(key) or "").strip()
        if not raw or raw.lower().startswith(("http://", "https://")) or _remote_like(raw):
            continue
        try:
            if Path(raw).is_absolute() and Path(raw).is_file():
                return raw
        except OSError:
            continue
    return ""


def _relocated(path: str) -> str:
    r"""路径记的是另一个数据盘时，按同样的相对位置在当前 data_root 下找一遍。找不到返回空串。

    2026-09-12 实见：exports 那两份记的是 `D:\明之言ERPF系统_data\exports\…`，
    而出差包早搬到 E 盘了（同 CLAUDE.md「data_root 写错 = 静默退回空库」那条事故的一家人）。
    文件其实还在，只是路径过期，于是「本机没有实体」，上云也就永远轮不到它。

    **只按 data_root 那一段之后的相对位置找，绝不满盘搜同名文件**——
    同名的不一定是同一份，猜错了传上去的就是另一份文件的内容（铁律 3）。

    先认设置页「更换存储位置」记下的「从哪儿搬来的」那几个文件夹（2026-11-19，`data_location.previous_roots`）：
    新位置的名字可以和原来那个不一样，光按名字认会认不出。
    """
    try:
        from bll import data_location
        from bll.config import data_root

        root = data_root()
        for old in data_location.previous_roots():
            if data_location.inside(path, old) and not data_location.same_place(path, old):
                tail = Path(os.path.relpath(os.path.abspath(path), os.path.abspath(str(old)))).parts
                if tail and ".." not in tail:
                    target = root.joinpath(*tail)
                    if target.is_file():
                        return str(target)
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
    （2026-09-12 实见 8 份图纸都是这样，记的是若依那个公共读桶上的一条网址）。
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

    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    allowed = fetch_hosts()
    if not host:
        return None, "这条记录的地址不是一个能取的网址。"
    if parts.scheme.lower() != "https":
        return None, "这条记录的地址不是 https 网址，没有去取。"
    if host not in allowed:
        return None, (f"不从「{host}」取文件——它不在允许的取件主机名单里"
                      "（名单在 config/oss.yaml 的 fetch_hosts）。")
    try:
        import httpx

        # 不跟跳转、不读系统代理（2026-11-04 安全评估 B10）：名单核的是这一个主机，
        # 跟着 3xx 走就等于名单外的地址也取；代理是本机环境变量，不该决定取件去哪儿
        resp = httpx.get(url, timeout=60.0, follow_redirects=False, trust_env=False)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 取不到就是取不到，如实说
        _log(f"取件失败 {url}: {exc!r}")
        return None, "去存放地址取这份文件没取到（网络不通或那边已经删了）。"
    return resp.content, ""


def content_for_upload(row: dict) -> tuple[bytes | None, str, str]:
    """这条记录要上传的内容。返回 (字节, 用来定后缀的文件名, 中文说明)。

    两个来源，**按可信度排**：本机实体（含数据盘搬家后的重定位）→ 记在 src_path 里的取件网址。
    都拿不到就如实说是哪一种情况，不猜、不空传。
    （原第三个来源「人指定的找件目录 `blob_source_dirs` 里内容哈希相符的那一份」2026-09-15 删：
    用户「指向本地目录的配置全不留」。本机不再留备份之后，也没有「别处还有一份」可翻。）
    """
    local = _local_path_of(row, UPLOAD)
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
    if _untrusted_local(row):
        return None, "", "本机那份文件跟登记时的内容对不上，没有可上传的内容。"
    return None, "", NOT_HERE_SAID


#: 这一行的本体不在这台电脑上（别的电脑登记、还没传上去的那几份，或本体已经没了）
NOT_HERE_SAID = "本机没有这份文件的实体，也没有可取件的网址，没有可上传的内容。"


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
      （若依同步登记的老行也一样——原 `stores.register_url_file`，2026-10-14 删了；实测 id=1 与
      `sha256(src_path)` 逐字吻合）；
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
    """这个键是不是 `oss.blob_key` 那种**内容寻址**键。是就返回键里那 64 位 sha256，否则空串。

    知识库原件的键在前缀后面多一段 `kb/`（2026-11-08，`key_prefix_for`）也认——不认的话 kb 键在 `expected_sha`
    那里判成「核不了」，缓存里那份被改过也照样交出去。"""
    import re

    key = str(oss_key or "").strip()
    prefix = re.escape(str(cfg.key_prefix or ""))
    kb = re.escape(oss.KB_SUBDIR)
    m = re.match(rf"^{prefix}(?:{kb})?[0-9a-f]{{2}}/([0-9a-f]{{64}})(\.[^/]*)?$", key)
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


_FULL_COLS = ("id, sha256, src_path, archive_path, oss_key, kind, doc_kind, order_id,"
              " customer, mtime, size_bytes")


def _full_row(conn: sqlite3.Connection, row: dict) -> dict:
    """把调用方给的（常常只有几列的）dict 补成全列。

    界面那几处传过来的行来自各自的 SELECT，往往没有 `mtime` / `sha256`——
    而缓存核对与「本机改动」判定正靠这两列，缺了就会走错分支。
    `doc_kind` 也以库为准（2026-11-08）：调用方交的旧行认不出知识库原件，取件就会按业务文件走「本机改过」那一步。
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
    for key in ("oss_key", "sha256", "mtime", "size_bytes", "kind", "doc_kind"):
        merged[key] = full[key]
    return merged


def _given_content(raw: str) -> tuple[bytes | None, str, str]:
    """`upload_file(content_path=)` 给的那一份本机文件的字节。返回 (字节, 文件名, 读不到时的中文说明)。
    网络路径、相对路径不碰（同 `_trusted_local` 的第 1 条：一碰 UNC 路径 Windows 就去连那台机器）。"""
    if _remote_like(raw):
        return None, "", GIVEN_CONTENT_UNREADABLE_SAID
    path = Path(raw)
    try:
        if not path.is_absolute() or not path.is_file():
            return None, "", GIVEN_CONTENT_UNREADABLE_SAID
        return path.read_bytes(), path.name, ""
    except OSError as exc:
        _log(f"读不了给的那一份 {raw}: {exc!r}")
        return None, "", GIVEN_CONTENT_UNREADABLE_SAID


def upload_file(conn: sqlite3.Connection, file_id: int, *,
                client: "oss.OssClient | None" = None, progress=None,
                content_path: str = "") -> tuple[bool, str]:
    """把一份文件传到 OSS 并回填 `files.oss_key`。返回 (成功与否, 中文说明)。

    已有 oss_key 的直接返回成功；云存储没配好返回 False 并说明（**不是异常**，不拦流程）。
    `progress(已发字节, 总字节)` 原样交给 `oss.put_object`（2026-09-27 进度圈）；云上已有同键、
    根本不用传的那条路**不回调**——没发过一个字节，报「传完了」是假话，调用方按「这一份跳过」算。

    知识库原件（2026-11-08，`customer_overview.is_kb_original`）：键落 kb 分区（`key_prefix_for`）；
    这次要传的字节 sha256 必须等于 `files.sha256`，对不上不传（`KB_CONTENT_MISMATCH_SAID`）——原件只读，
    种子被人改过、换过就不是登记时那一份了。

    `content_path`（2026-11-08）：给了就读**这一份**本机文件当内容，不看这一行记着的 src_path / archive_path——
    别的机器登记、还没上云的原件，记着的那条路径在这台机器上没有，只能拿这台机器自己的那一份补传。
    读到的字节同样要 sha256 == `files.sha256`（对不上不传）；这一行的 src_path 一个字不改，mtime / 大小也不写
    （那是登记那台机器上种子的样子，不是这一份的）。
    """
    row = _file_row(conn, file_id)
    if row is None:
        return False, "库里没有这条文件记录。"
    if str(row.get("oss_key") or "").strip():
        return True, "这份文件已经在云端了。"

    cli = client or oss.load_client()
    if cli is None:
        return False, oss.status_text()

    given = str(content_path or "").strip()
    kb = _is_kb(row)
    if given:
        data, name, why = _given_content(given)
    else:
        # 内容有三个来源：本机实体、数据盘搬家后的重定位、插件记在 src_path 里的取件网址
        data, name, why = content_for_upload(row)
    if data is None:
        return False, why

    sha = sha256_bytes(data)
    if kb or given:
        # 只认登记时那一份内容（见上）。kb 行的 files.sha256 就是整份内容的哈希（`stores.register_kb_original`）
        if sha != str(row.get("sha256") or "").strip().lower():
            return False, (KB_CONTENT_MISMATCH_SAID if kb else GIVEN_CONTENT_MISMATCH_SAID)
    key = oss.blob_key(key_prefix_for(cli.cfg, row), sha, Path(name).suffix)
    try:
        if not cli.object_exists(key):
            if progress is None:
                cli.put_object(key, data)
            else:
                cli.put_object(key, data, progress=progress)
    except oss.OssUnavailable as exc:
        _log(f"上传失败 {key}: {exc!r}")
        return False, errtext.said(exc)

    # 内容来自**本机一份真实文件**时，顺手把它的 mtime / 大小记成基准（2026-09-12）。
    # 这是 `has_unsynced_local_change` 判「本机改过没回传」的唯一基准：没有基准就判不出来。
    # **内容来自取件网址时绝不写** —— 本机压根没有实体，写一个 mtime 就是编一个不存在的事实，
    # 而基准一旦是编的，判据就全错（erpf-cc 2026-09-12 提醒）。
    # 内容来自 `content_path` 给的那一份时也不写（2026-11-08）：那不是这一行记着的那个文件
    local = "" if given else _local_path_of(row, UPLOAD)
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


def upload_pending(conn: sqlite3.Connection, *, limit: int = 200,
                   should_stop=None) -> tuple[int, int, str]:
    """把还没上云的文件批量补传（换机器 / 之前没配好云存储时用）。

    返回 (成功数, 失败数, 中文小结)。失败不抛——逐条尽力而为。

    **按 id 升序取，不是降序（2026-09-12 改）**：这一条挡的是「老行永远轮不到」。
    待传的行数一旦超过 `limit`，降序就每轮都只盯着最新那 200 行；传成的会退出待传集合、
    腾出的位置又被下一批新行补上，**库底那几份最早没上云的文件一辈子传不上去**，
    而它们恰恰是最可能本机实体已经不在了的。升序则相反：传成一个就永久少一个，
    队列从头往后排干，扫到的就是「最该救的那几份」。

    `should_stop()` 回真就在两份之间停下（2026-10-04：退出程序时补传那条线程要等它停，
    一整批在慢线路上要好几分钟；传到一半的那一份照旧传完，不留半截）。

    **知识库原件不在这里补传**（2026-11-08）：它的种子只在登记它的那台机器上，别的机器每一轮都来补传只会撞上
    「本机没有这份文件」、底栏每半小时红一次。kb 行由 `bll/knowledge/originals.upload_missing` 只挑种子在本机的传。

    **业务文件同一条口径（2026-11-23 用户「要解决客户端底部一直标红的问题」）**：这一轮每台电脑每半小时都跑、
    看的是整个公司库，而没上云的那几行多半是**别的电脑**登记、本体只在那台电脑上的（那天锦绣前程库里只剩一份：
    11-16 另一台电脑导出的合同，其余每台电脑每一轮都撞「本机没有这份文件」，底栏红着清不掉、人在这台电脑上
    也做不了任何事）。所以先挑这台电脑**拿得出内容**的行（`_here_to_send`）再传，拿不出的只数个数
    （第四句话里说、不算没传成），**底栏只为这台电脑本来能传、却没传成的那几份变红**。
    `limit` 也只数真去传的那几份——别的电脑的行排在前面时，原先会把这台电脑自己的几份挤出这一轮。
    那几份照旧算在设置页「待上云」里（`pending_count`），没有藏起来。
    """
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    cli = oss.load_client()
    if cli is None:
        return 0, 0, oss.status_text()
    rows = conn.execute(
        "SELECT id, sha256, src_path, archive_path, oss_key, kind, doc_kind, order_id, customer"
        " FROM files WHERE (oss_key IS NULL OR oss_key = '')"
        " AND (doc_kind IS NULL OR doc_kind <> ?)"
        " ORDER BY id ASC", (KB_ORIGINAL_KIND,)).fetchall()
    if not rows:
        return 0, 0, "没有待上传的文件，全都在云端了。"
    ok_n = bad_n = away = 0
    reasons: dict[str, int] = {}
    for r in rows:
        if should_stop is not None and should_stop():
            break
        row = dict(r)
        if not _here_to_send(row):
            away += 1
            continue
        if ok_n + bad_n >= int(limit):
            break
        ok, said = upload_file(conn, int(row["id"]), client=cli)
        if ok:
            ok_n += 1
        else:
            bad_n += 1
            reasons[said] = reasons.get(said, 0) + 1
    away_said = f"另有 {away} 份的本体不在这台电脑上，这里传不了。" if away else ""
    if not ok_n and not bad_n:
        return 0, 0, away_said or "没有待上传的文件，全都在云端了。"
    said = f"补传完成：成功 {ok_n} 份，没传成 {bad_n} 份。"
    if reasons:
        # **没传成的要说清是为什么**，不然人只看到一个数字，不知道是网络、是名单、
        # 还是文件本体真的没了（铁律 3 / 6）。同一个原因合并计数。
        said += "　没传成的原因：" + "；".join(
            f"{why}（{n} 份）" for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]))
    if away_said:
        said += "　" + away_said
    return ok_n, bad_n, said


def _here_to_send(row: dict) -> bool:
    """补传那一轮里，这一行在**这台电脑上**拿不拿得出能传的内容（2026-11-23，见 `upload_pending`）。

    - 取件网址：只有 https、主机在 `fetch_hosts` 名单里的才算（名单外的每台电脑都一样取不了，
      算成这台的失败就是每台电脑一起红）；取的时候网断了照旧算没传成。
    - 本机路径：要过 `_local_path_of(row, UPLOAD)`，**而且内容哈希要等于登记的那一份**。
      数据盘里本程序自己放文件的几处（exports / cache / archive）`_trusted_local` 不核内容就认——
      人一点打开时是对的（那是这台电脑自己的文件），可这一轮是每台电脑替别的电脑补传：
      两台电脑都用缺省数据盘、同一天给同一家客户导出过合同，文件名一模一样，
      这台就会把自己那份当成别人那一行的内容传上去（对象键按这一份的哈希起，`files.sha256` 却是那一份的，
      之后谁取件都核不过）。登记时没记内容哈希的老行不核，照原来那样传。
    - 读这份文件时出错（被占用、没权限）算拿得出：交给 `upload_file` 说原因——那是这台电脑上的事。
    """
    src = str(row.get("src_path") or "").strip()
    if src.lower().startswith(("http://", "https://")):
        from urllib.parse import urlsplit

        parts = urlsplit(src)
        return parts.scheme.lower() == "https" and (parts.hostname or "").lower() in fetch_hosts()
    local = _local_path_of(row, UPLOAD)
    if not local:
        return False
    sha = str(row.get("sha256") or "").strip().lower()
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        return True
    try:
        return content_sha256(local) == sha
    except OSError:
        return True


def _put_cache(target: Path, data: bytes) -> bool:
    """把字节原子落进缓存。失败只记日志返回 False（缓存写不进不该把取件整条路拖黄）。

    能带宏的老格式（.doc / .xls / .ppt / .rtf 这一族）落盘之后打「来自网络」标记（2026-11-04 安全评估 A7，
    `bll/motw.py`）：缓存里的文件是别人放进云端的，双击时 Office 先开在受保护的视图里、不跑宏。
    """
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except OSError as exc:
        _log(f"缓存落盘失败 {target}: {exc!r}")
        return False
    from bll import motw

    motw.mark_if_macro_capable(target)
    return True


def _kb_seed_refusal(row: dict, local: str) -> str:
    """还没上云、这一次也没传上去的知识库原件：本机那份种子能不能当原件交出去（2026-11-08 复核）。能交回空串，不能交回原因。

    只对 kb 行（`_is_kb`）：业务文件那一条照旧交本机那份（它是人刚放进来、还没传上去的东西）。kb 行的 `files.sha256`
    是登记时整份内容的哈希，种子被人改过、换过就不是原件了——`upload_file` 对它拒传，取件这一侧原先却照样把它交出去、
    只接一句「还没上云」；云存储没配好时 `upload_file` 一个字节都不读就退回来，种子连核都没核。所以在这里自己核一次
    （本机一次读盘，不走网）：对上了照旧交（计划「传不成交种子」），对不上、读不出都不交。"""
    if not _is_kb(row):
        return ""
    try:
        same = content_sha256(local) == str(row.get("sha256") or "").strip().lower()
    except OSError as exc:
        _log(f"读不了原件的种子 {local}: {exc!r}")
        return KB_SEED_UNREADABLE_SAID
    return "" if same else KB_SEED_CHANGED_SAID


def materialize(conn: sqlite3.Connection, file_row: dict, *,
                client: "oss.OssClient | None" = None, progress=None) -> tuple[str, str]:
    """把一条 files 记录变成**本机一个能打开的路径**。返回 (路径, 中文说明)；拿不到时路径为空串。

    `progress(已传字节, 总字节)`（2026-09-27）：第 1 步补传与第 5 步下载各自把它交下去；缓存命中、
    本机种子那几条路一个字节都不走网，**不回调**。只在给了回调时才往下传——几处用例把
    `upload_file` / 客户端的 `get_object` 换成了不认这个参数的假件。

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
       知识库原件的种子只在内容还是登记时那一份时才交（`_kb_seed_refusal`，2026-11-08 复核）。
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
        if fid is not None and local and _is_kb(row):
            # 知识库原件交给 `originals.upload`（2026-11-08 终审）：传成了它把种子去掉只读、挪进缓存（本机不存两份）；
            # 原先在这里直接 upload_file，种子留在 cache/kb 下、第 4 步又拷一份进缓存，从此一份原件在本机占两份
            from bll.knowledge import originals

            ok, said = originals.upload(conn, int(fid), client=client, progress=progress)
        elif fid is not None and (local or is_url):
            if progress is None:
                ok, said = upload_file(conn, int(fid), client=client)
            else:
                ok, said = upload_file(conn, int(fid), client=client, progress=progress)
        if fid is not None and (local or is_url):
            if ok:
                row = _full_row(conn, {"id": int(fid)})
                key = str(row.get("oss_key") or "").strip()
                local = _local_path_of(row)
            elif local:
                refused = _kb_seed_refusal(row, local)
                if refused:
                    return "", refused
                return local, f"这份文件还没上云（{said}），暂时读的是本机那份。"
            else:
                return "", said
        if not key:
            where = src or "未提供"
            return "", f"这份文件还没上云，本机也找不到（记录里写的是 {where}）。"

    # ---- 2. 本机改过、还没回传 ----
    # 知识库原件跳过这一步（2026-11-08）：原件只读、不回传，本机那份被谁改了都不是「人刚改完要留着」的东西，
    # 照下面按哈希核缓存、核不上就重取
    if not _is_kb(row) and has_unsynced_local_change(row, local):
        return local, "本机改过这份文件、还没同步到云端，打开的是本机那份。"

    cache = cache_path_for(cfg, key)
    want = expected_sha(cfg, row)

    # ---- 3. 缓存命中 ----
    if cache.is_file():
        from bll import motw

        if not want:
            motw.mark_if_macro_capable(cache)   # 老缓存里没标记的，这一次补上
            return str(cache), ""          # 插件的 UUID 键：核不了，只能信缓存
        try:
            if content_sha256(cache) == want:
                motw.mark_if_macro_capable(cache)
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
        data = cli.get_object(key) if progress is None else cli.get_object(key, progress=progress)
    except oss.OssUnavailable as exc:
        _log(f"下载失败 {key}: {exc!r}")
        return "", f"云端没取回来：{errtext.said(exc)}"
    if want and sha256_bytes(data) != want:
        # 云上那份与库里记的对不上：**不落盘、不将就**，这是数据完整性问题（铁律 3）
        return "", "云端那份文件与记录的哈希对不上，没有取用。"
    if not _put_cache(cache, data):
        return "", "文件从云端取回来了但写不进数据盘。"
    return str(cache), f"已从云端取回 {cache.name}。"


def ensure_local(conn: sqlite3.Connection, file_row: dict, *,
                 client: "oss.OssClient | None" = None, progress=None) -> tuple[str, str]:
    """取件。名字留给既有调用方与测试；实现见 `materialize`（2026-09-12 起云端为真、本机为缓存）。"""
    if progress is None:
        return materialize(conn, file_row, client=client)
    return materialize(conn, file_row, client=client, progress=progress)


#: doc_kind 一起取（2026-11-08）：知识库原件不回传，`rows_for_resync` 交出去的行要认得出它
_RESYNC_COLS = "id, sha256, src_path, archive_path, oss_key, doc_kind, order_id, mtime, size_bytes"

#: 一条 `IN (...)` 里最多放几个 id（MySQL / SQLite 的参数个数都远大于它，取个整数好算批次）
RESYNC_BATCH = 500


def rows_for_resync(conn: sqlite3.Connection, file_ids) -> dict:
    """「同步到云端」要回查的那几行，**每 500 个 id 一条 `SELECT … WHERE id IN (…)`**（2026-10-04 W05）。

    原先按钮里逐份 `resync_if_changed(conn, id)`，每份一次主键查询：范围视图列着 500 份时就是
    500 个来回，40 ms 的线路上界面僵 20 秒。返回 {id: 行}；库里没有的 id 不在里面。
    列与 `resync_if_changed` 自己查的那一份一字不差（交给它的 `row=` 就是这个）。"""
    ids = []
    for fid in file_ids or ():
        try:
            ids.append(int(fid))
        except (TypeError, ValueError):
            continue
    ids = list(dict.fromkeys(ids))
    out: dict = {}
    for start in range(0, len(ids), RESYNC_BATCH):
        chunk = ids[start:start + RESYNC_BATCH]
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT {_RESYNC_COLS} FROM files WHERE id IN ({holes})", chunk):
            row = dict(r)
            out[int(row["id"])] = row
    return out


def resync_if_changed(conn: sqlite3.Connection, file_id: int, *,
                      client: "oss.OssClient | None" = None,
                      local_path: str = "", row: dict | None = None,
                      on_moved=None) -> tuple[bool, str]:
    """本机用别的程序改过这份文件后，把新内容回传云端（2026-09-07 用户第 3 条
    「所有格式都需要可以用本地应用编辑，然后同步到云端」）。

    判变两步：先比 mtime / 大小（便宜），变了再算 sha256（准）；内容没变只更新 mtime。
    变了 → 按新内容寻址上传新对象、回填 sha256 / oss_key / mtime / size，记一笔变更日志。
    老对象留在云上（内容寻址，天然就是历史版本）。返回 (是否回传了, 中文说明)；失败不抛。

    `local_path`：**改的那份到底在哪，由调用方说了算**（2026-09-12）。取件改成
    云端为真之后，Excel 编辑页打开的是 `cache/blobs/<键>` 那份缓存，而 `archive_path`
    指的是导入时留的备份——两份不是同一个文件。不传这个参数就退回老口径（认归档那份），
    旧调用方行为逐字不变。

    `row`：调用方**刚从库里**批量取来的那一行（`rows_for_resync`，2026-10-04 W05）。给了就不再逐份查；
    必须是新鲜的（判「比基准新」靠的正是库里那一格 mtime / sha256），别拿列表里缓存的行冒充。

    `on_moved(新路径)`（2026-10-12）：回传成功后缓存文件会被 `os.replace` 到按新内容取的键上，改的那份从此
    **换了路径**——Excel 页原先不知道，第二次保存就「找不到文件」。给了这个回调就在搬完之后把新路径交回去。
    回调抛了只记日志，不影响回传的结果。

    **知识库原件不回传**（2026-11-08）：回 (False, `KB_NO_RESYNC_SAID`)，库与云端一个字不动——原件只读，
    回传就是把改过的内容按新键传上去、把那一行的 sha256 / oss_key 换掉，原件从此就不是原件了。
    """
    if row is None:
        row = conn.execute(
            f"SELECT {_RESYNC_COLS} FROM files WHERE id = ?", (int(file_id),)).fetchone()
        if row is None:
            return False, "库里没有这条文件记录。"
    row = dict(row)
    if "doc_kind" not in row:
        # 调用方交的行没带 doc_kind（`rows_for_resync` 交的都带）：认不出是不是原件就查一下，不当它是业务文件
        got = conn.execute("SELECT doc_kind FROM files WHERE id = ?", (int(file_id),)).fetchone()
        row["doc_kind"] = (got["doc_kind"] if got is not None else "") or ""
    if _is_kb(row):
        return False, KB_NO_RESYNC_SAID
    local = str(local_path or "").strip() or _local_path_of(row, EDITED)
    if not local or not Path(local).is_file():
        return False, "本机没有这份文件的实体，没有可回传的内容。"
    # 说给人听的名字：缓存文件的文件名是一串哈希，报「已把 3f9a…c1.xlsx 回传」没人看得懂。
    # 取法与资源页同一份（`bll.ai.tools.name_of`，2026-10-04 第五波合并），都没有才退回本机那份的名字
    from bll.ai.tools import name_of

    shown = name_of(row) or Path(local).name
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
        return False, f"本机改过了，但没能回传云端：{errtext.said(exc)}"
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
                if callable(on_moved):
                    try:
                        on_moved(local)
                    except Exception as exc:  # noqa: BLE001 - 回调是调用方的事，不许拖累回传
                        _log(f"on_moved 回调出错 {local}: {exc!r}")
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
