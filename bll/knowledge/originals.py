"""知识库原件：拖进 / 导入「公司知识」「行业通识」的那份原来的文件，存进 OSS 的知识分区（2026-11-08）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」。在此之前，拖进来的本机文件、
「从文件导入」的 PDF / Word、网页版拖进来的，一律只留抽出来的字和来历里 12 位内容指纹；只有从资源页拖来的靠
`knowledge_pages.file_id` 连着业务文件那一行——那一行会被资源页删掉、会被 Excel 回传换键。

**原件 = `files` 一行**（`stores.register_kb_original`：`doc_kind = kind = 'kb_original'`、不挂单、不带客户），对象键
`<key_prefix>kb/<sha 前 2 位>/<sha><后缀>`（`blobs.key_prefix_for`），挂在 `knowledge_pages.file_id`；**不依赖那两张新表**，
发版当天起每份导入都存原件。原件只读：不回传、不改、不换键（那几道闸在 `bll/store/blobs.py`）；「换一份」一律另登记一行。

这一个模块管的几样（计划第二、三、四节）：
- `register`：登记一份（永不抛）。同一份内容（整份 sha256）已经有一行就用那一行——全文页、要点页、重导同一份共用一行一个对象；
  有行没上云就拿**这台机器自己的那一份**补传（别的机器登记的那一行，记着的路径这台读不到）。新登记的先拷一份**种子**：
  `<data_root>/cache/kb/<桶名>/<sha 前 16 位>/<原名>`（按桶分：同一台电脑先后连两家公司不串；原名主名截 120、后缀单独留），
  先写 `.part` 再换名、置只读、能带宏的老格式打「来自网络」标记（同 `blobs._put_cache` 的口径）。名字就是原名
  （`tools.name_of` 取路径最后一截）；落在数据盘 `cache/` 下，`blobs._trusted_local` 三种用途都认；不受网页暂存清理、
  人挪走原文件影响。上云成了：去掉只读、挪进同一个桶的 `blobs.cache_path_for`（缓存预热了，本机也不存两份）。
  超过 `originals.max_mb` 不存原件（`put_object` 整份在内存里），页照导，结果说「原件超过 N MB，没有存。」。
  `originals.enabled` 是急停开关。**先存页、后登记原件**：页存不进去就不留孤儿行（调用方守这个先后）。
- `upload` / `upload_missing`：`blobs.upload_pending` 不碰知识库原件（不然每台电脑都去补传别的机器登记、种子不在本机的原件，
  底栏每半小时红一次）；原件只由这里补传，**只挑种子在本机的、新的在前**；电脑版每轮补传先跑它，告警只按「本机该传却没传成」数。
- `describe`：一页挂着的原件还是不是原件（防还停在 1.13.0 的 Win7 改过、换过；判据只在这里，按证据分两种）：
  这一页有 `labels.orig_sha256`（新版存过的原件）——挂着的那一行必须 `doc_kind = 'kb_original'` 且 sha256 相等，不然「未提供」；
  没有——挂着的是业务那一行（2026-10-13 起从资源页拖来的老页）照旧当原件摆，看不看得见照业务行的 `hidden_file_ids`；
  来历里有内容指纹的，sha256 前 12 位还要等于它，对不上「未提供」。**「缺原件」= `describe` 给 None**：没有 file_id、那一行不在了、
  核对没过。
- `match_existing`：拖进来 / 导入一份文件之前，四条确定性认法看它是不是已经导过（只看同一归属的页）——
  ① 来历里的内容指纹 == sha 前 12 位；② 分类行记着的原件指纹 == sha（或者页挂着的就是记着这份内容的知识库原件那一行）；
  ③ 来历「从文件导入：名」名字一样、或只差 .doc / .docx / .wps；④ 同 slug 的参考资料页、没原件、全文与这次读出来的逐字相同
  （NFKC、空白归一）。①②④ 内容已证实、补原件不要权限；③ 只凭名字，要「维护知识库」（自己的页不要）。锦绣前程现有几十页是
  「从文件导入」/ `.erpfkb.md` 进来的、来历没有内容指纹，不防的话再拖一次会多出一份重复的页。
  2026-11-08 复核改了三处（`match_existing` 的文档串写着为什么）：①② 合起来算（第三次拖进来不再多存一份全文页）；③ 手上的证据
  说是另一份内容的页不算（同名的新版本导得进来）；④ 认这一份要存成新页时真会用的 slug（「从文件导入」的老国标页认得出）。
  终审又加一条：四条都只在看的人岗位**用得了的那一棵树**上认（`usable_pages`）——只用得了「行业通识」的人拖文件，不许认上
  （说出标题、挂原件、写要点到）一页公司知识。
- `attach` / `attach_path`：编辑小窗「补上原件 / 换一份」；`open_copy`：「打开」交给系统程序的是一份**临时只读副本**
  （系统临时目录下按 sha 分、用原名）——交缓存那份本身的话，人在 Word / Excel 里改了不回传，下次取件按哈希核对删掉。
- `plan_backfill`：开发机补原件工具的计划（认法 ①～④ 再加标准号与归一标题，只认唯一，要点页跟着全文页）。

几句结果话只说事实（铁律 12）：「原件还没上云：原因」「原件没存上：原因」「原件超过 N MB，没有存。」。纯 bll、零 Qt；
网页服务端也 import 这里，只用 Python 3.10 的写法。
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import stat
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext

#: 代码层缺省（升级上来的机器上 knowledge.yaml 没有 `originals` 这一段）。模板那一段与它逐项相等
DEFAULTS: dict = {
    "enabled": True,     # 急停开关：关了就不存原件（页照导）
    "max_mb": 100,       # 一份原件最多多大（MB）；`put_object` 整份在内存里
}
_CLAMPS = (("max_mb", 1, 500),)

TOO_BIG_SAID = "原件超过 {mb} MB，没有存。"
NOT_SAVED_SAID = "原件没存上：{why}"
NOT_ON_CLOUD_SAID = "原件还没上云：{why}"
NO_SEED_SAID = "本机没有这份原件。"
NOT_DB_PAGE_SAID = "这一页还没存进公司库，原件挂不上。"
NOT_KB_SAID = "这一行不是知识库原件。"
#: 「打开」那份临时副本拷不出来
COPY_FAILED_SAID = "原件拷不出来。"

#: 四条认法（计划第四节）
FINGERPRINT, ORIGINAL, FILENAME, SAME_TEXT = "fingerprint", "original", "filename", "same_text"
STEPS = (FINGERPRINT, ORIGINAL, FILENAME, SAME_TEXT)
#: 「从文件导入」的来历开头（`doc_import` 写的那一种）
FILE_HEAD = "从文件导入："
#: 只差这几种后缀的算同一份（厂里把 .doc 另存成 .docx 再拖进来）
WORD_SUFFIXES = (".doc", ".docx", ".wps")
#: 来历里的内容指纹：「（内容指纹 1a2b3c4d5e6f）」
_FP_RE = re.compile(r"（内容指纹\s*([0-9a-f]{12})）\s*$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
#: 文件名里换成 _ 的字（同网页版暂存 `web/server/staging.safe_name`：路径分隔符、Windows 不认的几个、控制字符）
_BAD_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_STEM_MAX = 120
#: 种子落在数据盘的哪一段下面
SEED_DIRS = ("cache", "kb")
#: 一次补传最多看几行（每一行都要看种子在不在本机）
_SCAN_CAP = 5000
_IN_CHUNK = 800

_LOG = logging.getLogger(__name__)


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `originals` 段，逐项盖在代码缺省上；数字越界夹回去、开关写坏了按缺省（铁律 4）。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = (_knowledge_settings(cfg) or {}).get("originals") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    if isinstance(got, dict):
        for key in DEFAULTS:
            if key in got and got[key] is not None:
                out[key] = got[key]
    raw = out.get("enabled")
    if isinstance(raw, str):
        out["enabled"] = raw.strip().lower() not in ("false", "no", "off", "0", "关", "")
    elif not isinstance(raw, bool):
        out["enabled"] = DEFAULTS["enabled"] if raw is None else bool(raw)
    for key, lo, hi in _CLAMPS:
        try:
            value = float(out[key])
            if value != value:      # NaN
                raise ValueError
            out[key] = int(min(max(value, lo), hi))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULTS[key]
    return out


# ---------------------------------------------------------------- 名字、种子

def safe_name(name) -> str:
    """原名去掉路径与不安全的字；主名截 120 个字、后缀单独留着（同网页版暂存那一份口径）。空了叫「未命名」。"""
    raw = str(name or "").replace("\\", "/").split("/")[-1]
    raw = _BAD_NAME_RE.sub("_", raw).strip().lstrip(".")
    if not raw:
        return "未命名"
    stem, dot, ext = raw.rpartition(".")
    if not dot:
        stem, ext = raw, ""
    stem = stem[:_STEM_MAX] or "未命名"
    ext = ext[:16]
    return f"{stem}.{ext}" if ext else stem


def _oss_cfg(client=None):
    from bll.store import blobs

    return client.cfg if client is not None else blobs._oss_cfg()          # noqa: SLF001 - 同一层的取配置


def _bucket(cfg) -> str:
    from bll.store import blobs

    return blobs._safe_seg(getattr(cfg, "bucket", "")) or "_unconfigured"   # noqa: SLF001 - 与缓存同一种桶名


def seed_path(sha256: str, name, *, cfg=None) -> Path:
    """一份原件的种子拷贝放哪儿：`<data_root>/cache/kb/<桶名>/<sha 前 16 位>/<原名>`。"""
    from bll.config import data_root

    cfg = cfg if cfg is not None else _oss_cfg()
    return data_root().joinpath(*SEED_DIRS, _bucket(cfg), str(sha256 or "")[:16], safe_name(name))


def content_sha(path) -> str:
    from bll.store import blobs

    return blobs.content_sha256(path)


def _writable(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def _readonly(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD)
    except OSError as exc:
        _LOG.info("原件：置只读没成 %s: %s", path.name, type(exc).__name__)


def _seal(path: Path) -> None:
    """种子与「打开」那份临时副本的收尾：能带宏的老格式**先**打「来自网络」标记、**再**置只读。

    2026-11-08 复核：原先先置只读再打标记——Windows 上只读文件的 `:Zone.Identifier` 流写不进去（PermissionError，
    `motw` 接住只记一行），`shutil.copyfile` 又不带流，于是交给 Word / Excel 的老格式（.doc / .xls / .ppt / .rtf）
    一份都没有标记、不进受保护的视图。拷的时候复用了已有的那一份只读副本（`_copy_into` 内容对得上就直接用它）也要
    先去掉只读、补上标记、再置回只读。"""
    from bll import motw

    if Path(path).suffix.lower() in motw.MACRO_CAPABLE_OLD:
        _writable(path)
        motw.mark_if_macro_capable(path)
    _readonly(path)


def _copy_into(src: Path, target: Path, sha: str) -> Path:
    """把 `src` 拷成 `target`（先写 `.part` 再换名），拷完核一遍内容。已经有一份内容一样的就直接用它。出错抛 OSError。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            if content_sha(target) == sha:
                return target
        except OSError:
            pass
        _writable(target)
    tmp = target.with_name(target.name + ".part")
    if tmp.exists():
        _writable(tmp)
    shutil.copyfile(src, tmp)
    os.replace(tmp, target)
    if content_sha(target) != sha:
        _writable(target)
        try:
            target.unlink()
        except OSError:
            pass
        raise OSError("拷的时候原件变了")
    return target


def _make_seed(src: Path, sha: str, name: str, cfg) -> Path:
    target = _copy_into(src, seed_path(sha, name, cfg=cfg), sha)
    _seal(target)
    return target


def local_seed(row) -> str:
    """这一行原件在**这台机器上**的那份（种子）；没有回空串。判据同 `blobs` 取本机路径那一份（网络路径不碰、
    数据盘外的要内容对得上）——别的机器登记的那一行，记着的路径这台机器上没有。"""
    from bll.store import blobs

    try:
        return blobs._local_path_of(dict(row), blobs.UPLOAD) or ""        # noqa: SLF001 - 同一层的取本机路径
    except Exception:  # noqa: BLE001 - 判不出就当不在本机
        return ""


def _why_db(exc: Exception) -> str:
    said = errtext.said(exc) if isinstance(exc, OSError) else ""
    if not said:
        _LOG.warning("原件：库里登记没成：%s: %s", type(exc).__name__, exc)
    return (said or "库里没登记上").rstrip("。")


def _end(text: str) -> str:
    text = str(text or "").strip()
    return text if not text or text.endswith(("。", "！", "？")) else text + "。"


# ---------------------------------------------------------------- 登记、上传

def _register(conn, path, *, name: str = "", sha: str = "", send: bool = True,
              client=None) -> tuple[int | None, str, str]:
    """`register` 的内核：多交回整份内容的 sha256（调用方要把它记进分类行）。"""
    from bll.store import stores

    conf = settings()
    if not conf["enabled"]:
        _LOG.info("原件：originals.enabled 关着，这一份不存原件")
        return None, "", ""
    p = Path(str(path or ""))
    try:
        size = p.stat().st_size
        if not p.is_file():
            raise OSError("不是文件")
    except OSError:
        return None, NOT_SAVED_SAID.format(why="读不出这份文件。"), ""
    if size > conf["max_mb"] * 1024 * 1024:
        return None, TOO_BIG_SAID.format(mb=conf["max_mb"]), ""
    sha = str(sha or "").strip().lower()
    if not _SHA_RE.match(sha):
        try:
            sha = content_sha(p)
        except OSError:
            return None, NOT_SAVED_SAID.format(why="读不出这份文件。"), ""
    try:
        row = stores.find_kb_original(conn, sha)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return None, NOT_SAVED_SAID.format(why=_why_db(exc) + "。"), sha
    if row is not None:
        fid = int(row["id"])
        if str(row.get("oss_key") or "").strip() or not send:
            return fid, "", sha
        ok, said = upload(conn, fid, path=str(p), client=client)
        return fid, "" if ok else NOT_ON_CLOUD_SAID.format(why=_end(said)), sha
    cfg = _oss_cfg(client)
    try:
        seed = _make_seed(p, sha, name or p.name, cfg)
        st = seed.stat()
    except OSError as exc:
        _LOG.warning("原件：种子拷不进数据盘 %s: %s", p.name, exc)
        return None, NOT_SAVED_SAID.format(why="原件拷不进数据盘。"), sha
    try:
        fid = stores.register_kb_original(conn, sha256=sha, src_path=str(seed), size_bytes=st.st_size,
                                          mtime=st.st_mtime)
        conn.commit()
    except ValueError as exc:
        _rollback(conn)
        return None, NOT_SAVED_SAID.format(why=_end(str(exc))), sha
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return None, NOT_SAVED_SAID.format(why=_why_db(exc) + "。"), sha
    if not send:
        return fid, "", sha
    ok, said = upload(conn, fid, client=client)
    return fid, "" if ok else NOT_ON_CLOUD_SAID.format(why=_end(said)), sha


def register(conn, path, *, name: str = "", sha: str = "", send: bool = True, client=None) -> tuple[int | None, str]:
    """登记一份原件（见文件头），返回 (files 那一行的编号或 None, 那一句)。永不抛。
    那一句：全成了是空串；没上云「原件还没上云：原因」；没存成「原件没存上：原因」；太大「原件超过 N MB，没有存。」；
    急停开关关着也是空串（只记运行记录）。`send=False` 只登记不传（工具、测试用）。"""
    try:
        fid, said, _sha = _register(conn, path, name=name, sha=sha, send=send, client=client)
    except Exception as exc:  # noqa: BLE001 - 永不抛：原件没存成，页照在
        _LOG.warning("原件：登记出错：%s: %s", type(exc).__name__, exc)
        return None, NOT_SAVED_SAID.format(why="登记的时候出错了。")
    return fid, said


def _row(conn, file_id) -> dict | None:
    row = conn.execute("SELECT id, sha256, src_path, archive_path, oss_key, kind, doc_kind, order_id, customer,"
                       " mtime, size_bytes FROM files WHERE id = ?", (int(file_id),)).fetchone()
    return dict(row) if row is not None else None


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


def upload(conn, file_id, *, path: str = "", client=None, progress=None) -> tuple[bool, str]:
    """把一份原件传上云：种子在这台机器上就传种子；不在（别的机器登记的）就读 `path` 这一份——核 sha、按 kb 键传、写 `oss_key`，
    那一行的 `src_path` 不改（`blobs.upload_file(content_path=)`）。传成了：种子挪进缓存、或拿 `path` 那一份预热缓存。
    `progress(已传字节, 总字节)` 给了才往下交（`blobs.materialize` 第 1 步走这里，2026-11-08 终审）。
    返回 (成没成, 那一句)。永不抛。"""
    from bll.store import blobs
    from bll.store.customer_overview import is_kb_original

    try:
        row = _row(conn, file_id)
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("原件：读不出那一行：%s: %s", type(exc).__name__, exc)
        return False, "读不出这条原件的记录。"
    if row is None:
        return False, "库里没有这条文件记录。"
    if not is_kb_original(row):
        return False, NOT_KB_SAID
    if str(row.get("oss_key") or "").strip():
        return True, "这份文件已经在云端了。"
    seed = local_seed(row)
    given = str(path or "").strip()
    more = {} if progress is None else {"progress": progress}     # 几处用例换上的假 upload_file 不认 progress
    try:
        if seed:
            ok, said = blobs.upload_file(conn, int(file_id), client=client, **more)
            if not ok and given:
                ok, said = blobs.upload_file(conn, int(file_id), client=client, content_path=given, **more)
                seed = "" if ok else seed
        elif given:
            ok, said = blobs.upload_file(conn, int(file_id), client=client, content_path=given, **more)
        else:
            return False, NO_SEED_SAID
    except Exception as exc:  # noqa: BLE001 - 上云是锦上添花，不许拖黄导入
        _rollback(conn)
        _LOG.warning("原件：上传出错：%s: %s", type(exc).__name__, exc)
        return False, "上传的时候出错了。"
    if ok:
        _warm(conn, int(file_id), seed=seed, given="" if seed else given, client=client)
    elif _on_cloud_now(conn, int(file_id)):
        # 同一份种子的另一行这期间传成了、顺手给这一行记上了对象键（`_share_key`）：这一行其实已经在云端
        return True, "这份文件已经在云端了。"
    return ok, said


def _on_cloud_now(conn, file_id: int) -> bool:
    try:
        row = conn.execute("SELECT oss_key FROM files WHERE id = ?", (int(file_id),)).fetchone()
    except Exception:  # noqa: BLE001
        return False
    return bool(row is not None and str(row["oss_key"] or "").strip())


def _share_key(conn, file_id: int, key: str, sha: str, seed: str) -> None:
    """种子挪走之前：同一份内容、**同一个种子**登记出来的另几行（两个人同时拖进同一份、拖进来与「从文件导入」并着跑，
    `find_kb_original` 两边都没找着，各插了一行）一起记上这个对象键——对象键按内容起，它们本来就是同一个对象。
    不记的话种子一挪走，那几行既没有对象键、也没有种子：补传一份都挑不着，取件说「还没上云，本机也找不到」，
    挂着它的页从此缺原件（2026-11-08 终审）。出错只记一行（这一份自己已经传成了）。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    if not _SHA_RE.match(str(sha or "").strip().lower()):
        return
    try:
        conn.execute("UPDATE files SET oss_key = ? WHERE doc_kind = ? AND sha256 = ? AND src_path = ?"
                     " AND (oss_key IS NULL OR oss_key = '') AND id <> ?",
                     (key, KB_ORIGINAL_KIND, str(sha).strip().lower(), str(seed), int(file_id)))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _LOG.info("原件：同一份种子的另几行没记上对象键：%s: %s", type(exc).__name__, exc)


def _warm(conn, file_id: int, *, seed: str, given: str, client=None) -> None:
    """传成了：种子去掉只读、挪进缓存（本机不存两份）；没有种子就拿给的那一份预热缓存。出错只记一行。"""
    from bll import motw
    from bll.store import blobs

    try:
        row = conn.execute("SELECT oss_key, sha256 FROM files WHERE id = ?", (int(file_id),)).fetchone()
        key = str((row["oss_key"] if row is not None else "") or "").strip()
        if not key:
            return
        cache = blobs.cache_path_for(_oss_cfg(client), key)
        cache.parent.mkdir(parents=True, exist_ok=True)
        if seed:
            _share_key(conn, int(file_id), key, str(row["sha256"] or ""), seed)
            src = Path(seed)
            _writable(src)
            if cache.is_file():
                _writable(cache)
            try:
                os.replace(src, cache)
            except OSError:
                tmp = cache.with_name(cache.name + ".part")
                shutil.copyfile(src, tmp)
                os.replace(tmp, cache)
                src.unlink()
            try:
                src.parent.rmdir()          # 这一份的种子目录空了就收掉（不空说明还放着别的，不动）
            except OSError:
                pass
        elif given and not cache.is_file():
            tmp = cache.with_name(cache.name + ".part")
            shutil.copyfile(given, tmp)
            os.replace(tmp, cache)
        motw.mark_if_macro_capable(cache)
    except Exception as exc:  # noqa: BLE001 - 预热不成下一次取件照样下载
        _LOG.info("原件：缓存没预热：%s: %s", type(exc).__name__, exc)


def upload_missing(conn, *, limit: int = 200, should_stop=None, client=None) -> tuple[int, int, str]:
    """补传还没上云、**种子在这台机器上**的原件，新的在前。返回 (成功数, 没传成数, 那一句)——没传成的只数这台机器
    该传却没传成的（别的机器登记、种子不在本机的，这里一份都不碰，底栏也就不为它们红）。没有要传的回 (0, 0, "")。永不抛。"""
    from bll.store import oss
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    try:
        rows = conn.execute("SELECT id, sha256, src_path, archive_path, oss_key, kind, doc_kind FROM files"
                            " WHERE doc_kind = ? AND (oss_key IS NULL OR oss_key = '') ORDER BY id DESC LIMIT ?",
                            (KB_ORIGINAL_KIND, _SCAN_CAP)).fetchall()
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("原件：读不出没上云的原件：%s: %s", type(exc).__name__, exc)
        return 0, 0, ""
    mine = [int(r["id"]) for r in rows if local_seed(r)][:max(0, int(limit))]
    if not mine:
        return 0, 0, ""
    cli = client or oss.load_client()
    if cli is None:
        return 0, 0, oss.status_text()
    ok_n = bad_n = 0
    reasons: dict[str, int] = {}
    for fid in mine:
        if should_stop is not None and should_stop():
            break
        ok, said = upload(conn, fid, client=cli)
        if ok:
            ok_n += 1
        else:
            bad_n += 1
            reasons[_end(said)] = reasons.get(_end(said), 0) + 1
    said = f"原件补传：成功 {ok_n} 份，没传成 {bad_n} 份。"
    if reasons:
        said += "　没传成的原因：" + "；".join(
            f"{why.rstrip('。')}（{n} 份）" for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]))
    return ok_n, bad_n, said


# ---------------------------------------------------------------- 原件管理（2026-12-11，知识库「原件」页签）
#
# 2026-12-12 复核改的四处（都钉在 tests/test_kb_originals_manager.py 末段）：
# - 「挂着的页」原先只按岗位那一段筛（`usable_pages`）、不看是谁的：一份原件同时挂在公司页与别人的个人页上时，别人那一页的
#   标题照样摆进「挂在」、写进删除问句。现在 `_page_refs` 交全部的页，给人看的只经 `_shown_pages`（同 `hidden_file_ids` 的口径）；
# - 孤儿 = **一页都没挂**。原先「他看得见的页一页都没挂」就算孤儿：只挂在别人的个人页、他岗位用不了那一段的页上的原件，
#   照样列给有「维护知识库」的人，打得开、删得掉（删的时候还把那几页的挂绳摘了）；
# - 删一份原件要它挂着的页他都看得见：还挂在他看不见的页上的不删（那几页没在问句里，他没确认过）；
# - 两行共用一个对象键 / 一份种子时（`_share_key` 那种）不删对象、不清种子；外协、看不到知识库的人一份都不列、不删。

def _page_refs(conn, ids) -> dict[int, list] | None:
    """这几份原件各被哪几页引用：{file_id: [Page]}——**全部的页**，不分是谁的、哪一类（给人看之前一律过 `_shown_pages`）。
    知识页那张表没建 = 一页都没有，回 {}；别的读不出回 None（判不出挂没挂：不当孤儿、不删）。"""
    from bll.knowledge import store

    out: dict[int, list] = {}
    ids = [int(i) for i in ids]
    for start in range(0, len(ids), _IN_CHUNK):
        chunk = ids[start:start + _IN_CHUNK]
        holes = ",".join("?" * len(chunk))
        try:
            got = conn.execute(f"SELECT * FROM {store.TABLE} WHERE file_id IN ({holes})"
                               " ORDER BY id DESC", chunk).fetchall()
        except Exception as exc:  # noqa: BLE001 - 只认「表没建」，别的当判不出
            _rollback(conn)
            if store.is_missing_table(exc):
                return {}
            _LOG.warning("原件：读不出挂在哪几页：%s: %s", type(exc).__name__, exc)
            return None
        for r in got:
            out.setdefault(int(r["file_id"]), []).append(store.row_to_page(r))
    return out


def _shown_pages(pages) -> list:
    """引用一份原件的页里，看的人看得见的那几页：公司共享的或他自己的个人页，不是规则 / 用户记忆 / 规则样本，而且那一页所在的
    页签他的岗位用得了（`usable_pages`）。判据同 `customer_overview._kb_seen_via_pages`——原件看不看得见按的就是它；
    别人的个人页一个字不带（页签上、问句里都不许说出别人的页）。"""
    from bll.knowledge.model import MEMORY_KIND, RULE_KIND, SAMPLE_KIND
    from bll.knowledge.sources import current_owner_name

    me = current_owner_name()
    mine = [p for p in pages or ()
            if str(getattr(p, "owner", "") or "") in ("", me)
            and str(getattr(p, "kind", "") or "") not in (RULE_KIND, MEMORY_KIND, SAMPLE_KIND)]
    return usable_pages(mine)


def _shut() -> str:
    """这个人根本碰不了知识库原件时那一句（外协人员、看不到公司知识库、岗位「公司知识」「行业通识」两段都用不了）；空串 = 放行。
    判据同 `customer_overview._kb_closed`（原件看不看得见的前三条）：两段的 `classify._base_refusal` 都拒。判不出当碰不了。"""
    from bll.knowledge import classify

    try:
        whys = [classify._base_refusal(sec) for sec in ("pages", "industry")]     # noqa: SLF001 - 同一层的闸
    except Exception:  # noqa: BLE001 - 判不出：往紧的方向错
        return "判不出这个账号能不能看知识库"
    return whys[0] if all(whys) else ""


def _others_use(conn, fid: int, *, key: str = "", sha: str = "") -> bool:
    """删 `fid` 这一行时，别的行还用不用这个对象键（`key`）/ 这份内容的知识库原件（`sha`：种子与缓存按它放）。
    两台电脑同时导同一份、拖进来与「从文件导入」并着跑，会登记出两行共用一个对象、一份种子（`_share_key`）——
    删一行就把另一行的原件弄没了。判不出当还用着（往不丢东西的方向错）。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    if key:
        sql, args = "SELECT id FROM files WHERE oss_key = ? AND id <> ? LIMIT 1", (key, int(fid))
    else:
        sql, args = ("SELECT id FROM files WHERE doc_kind = ? AND sha256 = ? AND id <> ? LIMIT 1",
                     (KB_ORIGINAL_KIND, str(sha or ""), int(fid)))
    try:
        return conn.execute(sql, args).fetchone() is not None
    except Exception:  # noqa: BLE001
        _rollback(conn)
        return True


def managed_rows(conn, *, with_orphans: bool = False) -> tuple[list[dict], str]:
    """原件管理页签的列表：全部知识库原件（新的在前），每行是 `files` 那一行 + `name`（原名）+ `pages`（挂着的页里他看得见的那几页）。
    看得见的口径同 `hidden_file_ids`（外协、看不到知识库、岗位两段都用不了的一份都不列；没有一页他看得见的知识页引用它的不列）；
    `with_orphans`（有「维护知识库」的人）连**孤儿**也列——一页都没挂的（删掉一页之后留在云上的），管理页签要收拾它们；
    孤儿那一行带 `orphan: True`：**只能删，打不开、另存不了**（2026-12-12 复核：删掉一页个人知识页、原件就成了孤儿，
    谁传的说不清——原先有「维护知识库」的人谁都打得开、存得下别人个人页的原件；页签照它把打开与另存挡掉，`orphan_open_refusal`）。
    挂在别人的个人页、他岗位用不了那一段的页上的不是孤儿，照旧不列。返回 (行, 读库出错时那一句)。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND, hidden_file_ids

    if _shut():
        return [], ""
    try:
        got = conn.execute("SELECT id, sha256, src_path, archive_path, oss_key, size_bytes, mtime"
                           " FROM files WHERE doc_kind = ? ORDER BY id DESC",
                           (KB_ORIGINAL_KIND,)).fetchall()
    except Exception as exc:  # noqa: BLE001
        return [], _why_db(exc) + "。"
    rows = [dict(r) for r in got]
    if not rows:
        return [], ""
    ids = [int(r["id"]) for r in rows]
    try:
        hidden = hidden_file_ids(conn, ids, rows=rows)
    except Exception as exc:  # noqa: BLE001 - 判不出就当看不见（往紧的方向错）
        return [], _why_db(exc) + "。"
    refs = _page_refs(conn, ids)
    out = []
    for r in rows:
        fid = int(r["id"])
        hung = (refs or {}).get(fid, [])
        orphan = refs is not None and not hung
        if fid in hidden and not (with_orphans and orphan):
            continue
        out.append({**r, "name": _name_of(r), "pages": _shown_pages(hung), "orphan": orphan})
    return out, ""


#: 孤儿（一页都没挂的原件）打不开、另存不了时那一句（结果与原因，铁律 12）
ORPHAN_NOT_OPENED = "「{name}」没挂在哪一页知识页上，没有打开。"
ORPHAN_NOT_SAVED = "选中的原件里有 {n} 份没挂在哪一页知识页上，没有另存。"


def orphan_open_refusal(rows) -> tuple[list, int]:
    """原件页签上「打开」「另存为…」那一下能交出去的那几行（不是孤儿的），与挡下了几份孤儿：(能交的行, 挡下的份数)。
    孤儿只能删（见 `managed_rows`）。"""
    rows = list(rows or ())
    kept = [r for r in rows if not r.get("orphan")]
    return kept, len(rows) - len(kept)


def delete(conn, file_ids, *, with_pages: bool = False, updated_by: str = "",
           client=None) -> tuple[int, str]:
    """删除这几份知识库原件（原件管理，2026-12-11）。要「维护知识库」。
    `with_pages`：挂着的知识页**一起删**（走 `store.delete_pages`，它自己再过一道权限闸）；不一起删就先把挂绳摘掉
    （file_id 置空——那些页的「原件」从此是「未提供」，`describe` 判得出）；一起删没删干净的（库那边出错）剩下的照样摘掉，
    不留指着已经删掉那一行的 file_id。
    有对象键的**先删 OSS 对象**（RAM 子账号没给 DeleteObject 会 403——那一份整份不动、点名说原因；云上本来就没有的照删），
    对象删成了才删行；别的行还用着同一个对象键的不删对象（`_others_use`）。一份一份提交，提交成了才清本机的种子与缓存副本
    （同一份内容还有别的行时种子与缓存都留着：没上云的那一行，种子是它唯一的一份）。
    外协、看不到知识库、岗位两段都用不了的人一份都不删（`_shut`）；**还挂在他看不见的页上的不删**（别人的个人页、岗位用不了
    那一段的页、规则 / 用户记忆这类——问句里点名的只有他看得见的那几页）；整份都看不见的连名字都不说。
    返回 (删了几份, 那一句)。永不抛。"""
    from bll.auth import caps
    from bll.knowledge import store as kstore
    from bll.store.customer_overview import KB_ORIGINAL_HIDDEN_SAID, KB_ORIGINAL_KIND

    try:
        can = caps.has(caps.KB_EDIT)
    except Exception:  # noqa: BLE001 - 判不出当没有
        can = False
    if not can:
        return 0, "没有「维护知识库」权限，没有删。"
    shut = _shut()
    if shut:
        return 0, f"{shut}，没有删。"
    ids = []
    for i in file_ids or ():
        try:
            ids.append(int(i))
        except (TypeError, ValueError):
            continue
    ids = list(dict.fromkeys(ids))
    if not ids:
        return 0, "没有选中任何原件。"
    refs = _page_refs(conn, ids)
    if refs is None:
        return 0, "读不出这几份原件挂在哪几页上，没有删。"
    cli = client if client is not None else _oss_cfg()
    from bll.store import oss as oss_mod

    cli = cli if isinstance(cli, oss_mod.OssClient) else oss_mod.load_client()
    ok_n = 0
    notes: list[str] = []
    page_saids: list[str] = []
    tidy: list[tuple] = []
    for fid in ids:
        try:
            row = _row(conn, fid)
        except Exception as exc:  # noqa: BLE001
            _rollback(conn)
            notes.append(f"编号 {fid}：{_why_db(exc)}")
            continue
        if row is None:
            notes.append(f"编号 {fid}：没有这条文件记录")
            continue
        if not (str(row.get("doc_kind") or "") == KB_ORIGINAL_KIND):
            notes.append(NOT_KB_SAID)
            continue
        name = _name_of(row)
        hung = refs.get(fid, [])
        shown = _shown_pages(hung)
        if hung and not shown:
            notes.append(f"编号 {fid}：{KB_ORIGINAL_HIDDEN_SAID}")       # 整份都看不见：名字也不说
            continue
        if len(shown) < len(hung):
            notes.append(f"「{name}」还挂在你看不到的知识页上")
            continue
        key = str(row.get("oss_key") or "").strip()
        sha = str(row.get("sha256") or "").strip().lower()
        key_shared = bool(key) and _others_use(conn, fid, key=key)
        if key and not key_shared:
            if cli is None:
                notes.append(f"「{name}」：没配云存储")
                continue
            try:
                if cli.object_exists(key):
                    cli.delete_object(key)
            except OSError as exc:
                notes.append(f"「{name}」：{errtext.said(exc) or '删云端对象时出错了'}")
                continue
        keep_seed = bool(sha) and _others_use(conn, fid, sha=sha)
        # 挂着的页：一起删（store 再过权限闸），或摘掉挂绳（file_id 置空）；一起删没删干净的也摘掉
        if hung and with_pages:
            said = kstore.delete_pages(conn, [int(p.db_id) for p in hung if p.db_id is not None],
                                       updated_by=updated_by)
            if said and said not in page_saids:
                page_saids.append(said)
        try:
            if hung:
                conn.execute(f"UPDATE {kstore.TABLE} SET file_id = NULL WHERE file_id = ?", (fid,))
            conn.execute("DELETE FROM files WHERE id = ?", (fid,))
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            _rollback(conn)
            notes.append(f"「{name}」：{_why_db(exc)}")
            continue
        tidy.append((row, keep_seed, key_shared))
        ok_n += 1
    for row, keep_seed, key_shared in tidy:
        _tidy_local(row, seed=not keep_seed, cache=not (keep_seed or key_shared))
    head = f"已删除 {ok_n} 份原件。"
    bits = [head, *page_saids]
    if ok_n < len(ids) and notes:
        bits.append("没删成：" + "；".join(dict.fromkeys(n.rstrip("。") for n in notes)) + "。")
    return ok_n, " ".join(b for b in bits if b)


def _tidy_local(row, *, seed: bool = True, cache: bool = True) -> None:
    """删行之后的收尾：本机那份种子（`seed`）与缓存副本（`cache`）清掉（清不掉只记一行——下一次打开不再按它取件，
    留着只是占地方）。别的行还用着同一份内容 / 同一个对象键时调用方交 False，那一份留着。"""
    if seed:
        try:
            sha = str(row.get("sha256") or "").strip().lower()
            path = seed_path(sha, _name_of(row))
            _writable(path)
            try:
                path.unlink()
            except OSError:
                pass
            try:
                path.parent.rmdir()
            except OSError:
                pass
        except Exception:  # noqa: BLE001
            _LOG.info("原件：删行之后清种子没成")
    key = str(row.get("oss_key") or "").strip()
    if not key or not cache:
        return
    try:
        from bll.store import blobs

        cached = blobs.cache_path_for(_oss_cfg(), key)
        _writable(cached)
        try:
            cached.unlink()
        except OSError:
            pass
    except Exception:  # noqa: BLE001
        _LOG.info("原件：删行之后清缓存没成")


# ---------------------------------------------------------------- 一页挂着的原件

@dataclass
class Original:
    """一页挂着的原件（`describe` 判过、核对过的）。`visible` 为假时界面当「未提供」摆、不交编号。"""

    file_id: int
    name: str
    size: int | None = None
    oss_key: str = ""
    sha256: str = ""
    preview: str = "other"
    visible: bool = True
    #: 挂着的是业务那一行（2026-10-13 起从资源页拖来的老页），不是知识库原件
    legacy: bool = False

    @property
    def on_cloud(self) -> bool:
        return bool(self.oss_key)

    def to_dict(self) -> dict:
        """给网页版那一格：编号、原名、大小、上没上云、预览方式。"""
        from bll.store.customer_overview import size_text

        return {"file_id": self.file_id, "name": self.name, "size_text": size_text(self.size) if self.size else "",
                "on_cloud": self.on_cloud, "preview": self.preview}


def fingerprint_in(source_ref) -> str:
    """来历里的内容指纹（12 位）；没有回空串。"""
    m = _FP_RE.search(str(source_ref or ""))
    return m.group(1) if m else ""


def _name_of(row: dict) -> str:
    """一行 files 显示成什么名字（同 `bll.ai.tools.name_of` 的取法：归档名 → 原始路径名 → 对象键最后一截）。"""
    raw = str(row.get("archive_path") or row.get("src_path") or "")
    name = Path(raw.replace("\\", "/")).name if raw else ""
    if not name and row.get("oss_key"):
        name = str(row["oss_key"]).rsplit("/", 1)[-1]
    return name


def _files_rows(conn, ids) -> dict[int, dict]:
    out: dict[int, dict] = {}
    ids = sorted({int(i) for i in ids})
    for start in range(0, len(ids), _IN_CHUNK):
        chunk = ids[start:start + _IN_CHUNK]
        holes = ",".join("?" * len(chunk))
        for r in conn.execute("SELECT id, sha256, src_path, archive_path, oss_key, kind, doc_kind, size_bytes,"
                              f" order_id FROM files WHERE id IN ({holes})", chunk).fetchall():
            out[int(r["id"])] = dict(r)
    return out


def hidden_ids(conn, ids, rows=None, *, kb_vouched=None) -> set[int]:
    """这几份原件（或老页挂着的业务文件）里这个人看不见的（判据在 `customer_overview.hidden_file_ids`）。"""
    from bll.store.customer_overview import hidden_file_ids

    if kb_vouched:
        return hidden_file_ids(conn, ids, rows=rows, kb_vouched=kb_vouched)
    return hidden_file_ids(conn, ids, rows=rows)


def describe(conn, pages, *, shelf=None, pages_visible: bool = False) -> dict[str, Original | None]:
    """这几页各自挂着的原件：{页的 id（`Page.id`）: Original 或 None}。None = 「未提供」（缺原件）。
    一条 IN 查询读 files，看不看得见交给 `hidden_file_ids`（手上有行，一份原件都没有就不多查）。
    `pages_visible`（2026-11-08 终审）：调用方担保交进来的这几页**都是看的人看得见的**（知识库页签刷新时它列着的页：公司共享的、
    他自己的，岗位用得了的那一页签）——这几页挂着的知识库原件「有一页他看得见的页引用着」不用再查一趟库（刷新至多三趟往返）。
    按编号来的调用方（明言AI、编辑小窗那一页）不担保，照查。
    `shelf`（`classify.load` 读好的）给了就用它的原件指纹；不给就读一次。读不出 files 那张表时每一页都是 None。"""
    pages = [p for p in pages or () if str(getattr(p, "id", "") or "")]
    out: dict[str, Original | None] = {str(p.id): None for p in pages}
    ids = set()
    for p in pages:
        fid = getattr(p, "file_id", None)
        if fid not in (None, ""):
            try:
                ids.add(int(fid))
            except (TypeError, ValueError):
                continue
    if not ids:
        return out
    try:
        rows = _files_rows(conn, ids)
        from bll.store.customer_overview import is_kb_original as _kb

        vouched = {i for i, r in rows.items() if _kb(r)} if pages_visible else None
        hidden = hidden_ids(conn, list(rows), rows=list(rows.values()), kb_vouched=vouched) if rows else set()
    except Exception as exc:  # noqa: BLE001 - 判不出就当没有（往「未提供」那边错，不交编号）
        _LOG.warning("原件：读不出挂着的原件：%s: %s", type(exc).__name__, exc)
        return out
    if shelf is None:
        from bll.knowledge import classify

        shelf = classify.load(conn)
    from bll.store.customer_overview import is_kb_original, preview_kind, preview_table

    table = preview_table()
    for p in pages:
        try:
            row = rows.get(int(getattr(p, "file_id", None)))
        except (TypeError, ValueError):
            row = None
        if row is None:
            continue
        lab = shelf.label_of(p) if getattr(shelf, "ok", False) else None
        want = str(getattr(lab, "orig_sha256", "") or "").strip().lower()
        sha = str(row.get("sha256") or "").strip().lower()
        kb = is_kb_original(row)
        if want:
            good = kb and sha == want
        else:
            fp = fingerprint_in(getattr(p, "source_ref", ""))
            good = (not fp) or sha.startswith(fp)
        if not good:
            continue
        name = _name_of(row)
        size = row.get("size_bytes")
        out[str(p.id)] = Original(file_id=int(row["id"]), name=name, size=int(size) if size not in (None, "") else None,
                                  oss_key=str(row.get("oss_key") or ""), sha256=sha,
                                  preview=preview_kind(name, table), visible=int(row["id"]) not in hidden,
                                  legacy=not kb)
    return out


def cell(orig: Original | None) -> str:
    """原件那一格（数据）：「GB-T 11944-2025.pdf　2.3 MB」；没有、或看不见：「未提供」（铁律 3）。"""
    if orig is None or not orig.visible or not orig.name:
        return "未提供"
    if orig.size:
        from bll.store.customer_overview import size_text

        return f"{orig.name}　{size_text(orig.size)}"
    return orig.name


def cloud_text(orig: Original | None) -> str:
    """原件那一格的悬停（数据）：「云端：键」或「还没上云」；没有原件回空串。"""
    if orig is None or not orig.visible:
        return ""
    return f"云端：{orig.oss_key}" if orig.oss_key else "还没上云"


# ---------------------------------------------------------------- 导过没有：四条认法

@dataclass
class Match:
    """认上了已有的页：哪一条认法、认上的那几页（同一归属）、其中缺原件的那几页、那几页的原件（`describe`）。"""

    how: str
    pages: list
    missing: list = field(default_factory=list)
    originals: dict = field(default_factory=dict)

    @property
    def page(self):
        """摆给人看的那一页：全文页（参考资料）优先。"""
        return next((p for p in self.pages if getattr(p, "kind", "") == "reference"),
                    self.pages[0] if self.pages else None)


def _fold_name(name) -> str:
    return " ".join(unicodedata.normalize("NFKC", Path(str(name or "").replace("\\", "/")).name).casefold().split())


def same_file_name(a, b) -> bool:
    """两个文件名算不算同一份：NFKC + casefold 相同，或只差 .doc / .docx / .wps 后缀（认法 ③）。"""
    fa, fb = _fold_name(a), _fold_name(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    sa, ea = os.path.splitext(fa)
    sb, eb = os.path.splitext(fb)
    return bool(sa) and sa == sb and ea in WORD_SUFFIXES and eb in WORD_SUFFIXES


def squash(text) -> str:
    """比全文用：NFKC、空白归一（认法 ④）。"""
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split())


def _kb_ids_with_sha(conn, sha: str) -> list[int]:
    """这份内容（整份 sha256）登记过的知识库原件那几行的编号（正常只有一行；两台电脑同时登记可能多出一行）。读不出回空。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    try:
        rows = conn.execute("SELECT id FROM files WHERE doc_kind = ? AND sha256 = ?",
                            (KB_ORIGINAL_KIND, sha)).fetchall()
    except Exception as exc:  # noqa: BLE001 - 读不出就当没有（这一条证据不算）
        _LOG.warning("原件：读不出这份内容的原件行：%s: %s", type(exc).__name__, exc)
        return []
    return [int(r["id"]) for r in rows]


def _content_pages(conn, owner: str, sha: str, steps, shelf) -> tuple[list, str, str, object]:
    """认法 ①② 合起来：**内容已经证实是这一份**的页（同一归属），按编号去重。返回 (页, 认法, 读库出错时那一句, shelf)。

    2026-11-08 复核：原先「第一条认上就停」——一份文件「从文件导入」过（全文那一页的原件指纹记在分类行里，认法 ②），
    或者老页按 ③ ④ 补上过原件，再拖一次会写一页要点（来历带内容指纹）；第三次拖进来，① 只认出那一页要点就停了、② 根本不看，
    `import_item` 以为全文那一页不在、**又存了一份全文页**——正是这四条认法要防的重复。所以 ① ② 两条（都按内容证实）一起看、
    合起来算；② 里再加一种证据：页挂着的 `file_id` 正是记着这份内容的知识库原件那一行（两张分类表没建时也认得出）——
    但分类行记着的原件指纹是**另一份**的不算（那一行被还停在 1.13.0 的电脑回传改过内容，不再是这一页的原件）。"""
    from bll.knowledge import classify, store
    from bll.knowledge.doc_digest import REF_HEAD

    found: dict[int, object] = {}
    by_fp: set[int] = set()
    fp = sha[:12]
    if FINGERPRINT in steps and fp:
        got, why = store.find_by_source_like(conn, owner, f"{REF_HEAD}%（内容指纹 {fp}）")
        if why:
            return [], "", why, shelf
        for p in got:
            if p.db_id is not None and p.source_ref.startswith(REF_HEAD) and fingerprint_in(p.source_ref) == fp:
                found.setdefault(int(p.db_id), p)
                by_fp.add(int(p.db_id))
    if ORIGINAL in steps:
        refs = classify.refs_with_original(conn, sha)
        ids = [int(r[3:]) for r in refs if r.startswith("db:") and r[3:].isdigit()]
        if ids:
            got, why = store.pages_by_ids(conn, ids)
            if why:
                return [], "", why, shelf
            for p in got:
                if (p.owner or "") == owner and p.db_id is not None:
                    found.setdefault(int(p.db_id), p)
        kb_ids = _kb_ids_with_sha(conn, sha)
        if kb_ids:
            got, why = store.find_by_file(conn, owner, kb_ids)
            if why:
                return [], "", why, shelf
            if got and shelf is None:
                shelf = classify.load(conn)
            for p in got:
                lab = shelf.label_of(p) if getattr(shelf, "ok", False) else None
                recorded = str(getattr(lab, "orig_sha256", "") or "").strip().lower()
                if recorded and recorded != sha:
                    continue
                found.setdefault(int(p.db_id), p)
    pages = usable_pages(found.values())
    if not pages:
        return [], "", "", shelf
    how = FINGERPRINT if any(int(p.db_id) in by_fp for p in pages) else ORIGINAL
    return pages, how, "", shelf


def usable_pages(pages) -> list:
    """这几页里，看的人的岗位**用得了它那一棵树**的那几页（`classify._base_refusal`：外协、看不到公司知识库、岗位那一段用不了的
    一页都不算）。四条认法都只在这几页里认（2026-11-08 复核）：原先只看归属不看页签——只用得了「行业通识」的人往行业通识拖一份
    文件名对得上某一页公司知识的文件，结果那一句就把那一页的标题和编号说给了他（明言AI 那条路还交给模型），按内容认上的还会把
    原件挂到那一页公司知识上、再往公司知识里写一页要点。用不了的那一棵树上的页当没认上：这一份照常导进他要导的那一页签。"""
    from bll.knowledge import classify

    ok: dict[str, bool] = {}
    out = []
    for p in pages or ():
        sec = classify.section_of(p)
        if sec not in ok:
            try:
                ok[sec] = not classify._base_refusal(sec)                  # noqa: SLF001 - 同一层的闸
            except Exception:  # noqa: BLE001 - 判不出就当用不了（往紧的方向错：多导一份，不漏一个标题）
                ok[sec] = False
        if ok[sec]:
            out.append(p)
    return out


def _other_content(page, orig, shelf, sha: str) -> bool:
    """认法 ③（只凭名字）认上的这一页，自己手上的证据说它是**另一份内容**：分类行记着的原件指纹、或挂着的原件的 sha256
    对不上这一份。这种页不算认上（2026-11-08 复核：同名的新版本——改过的《内控质量标准》——原先被 ③ 拦成「已有…没有再导」、
    永远导不进来；拿新内容去「补」它，还会把新版挂成旧版文字的原件）。认不出证据的（老页没原件、没记指纹）照算认上。"""
    if not sha:
        return False
    lab = shelf.label_of(page) if getattr(shelf, "ok", False) else None
    recorded = str(getattr(lab, "orig_sha256", "") or "").strip().lower()
    if recorded and recorded != sha:
        return True
    have = str(getattr(orig, "sha256", "") or "").strip().lower() if orig is not None else ""
    return bool(have) and have != sha


def _matched(conn, how: str, pages: list, shelf, desc: dict | None = None) -> Match:
    """认上的那几页摆成一份 `Match`。`desc` 是已经 `describe` 过的（③ ④ 筛的时候读过一遍，不再读第二遍）。"""
    from bll.knowledge import classify

    if desc is None:
        if shelf is None:
            shelf = classify.load(conn)
        desc = describe(conn, pages, shelf=shelf)
    desc = {str(p.id): desc.get(str(p.id)) for p in pages}
    missing = [p for p in pages if desc.get(str(p.id)) is None]
    return Match(how=how, pages=pages, missing=missing, originals=desc)


def match_existing(conn, *, owner: str, sha: str, name: str, title: str = "", body: str | None = None,
                   shelf=None, steps=STEPS, slugs=()) -> tuple[Match | None, str]:
    """这一份（整份 sha256、原名、读出来的标题与全文）是不是已经导过（文件头四条认法，只看 `owner` 那一归属的页）。
    返回 (认上的那一份或 None, 读库出错时那一句)。`body` 不给就不跑 ④（还没读全文）。

    先后（2026-11-08 复核）：①② 都按内容证实，一起看、合起来算（`_content_pages`）；都没有才看 ③（只凭名字，
    手上的证据说是另一份内容的页不算，`_other_content`）；再没有才看 ④。`slugs` 是这一份要存成新页时**真会用的** slug
    （「从文件导入」认出封面的国标按标准号起 slug，`doc_import._standard_page`；拖进来的按标题）——不给就照 `title` 算一个；
    原先一律照标题现算，「从文件导入」的老国标页那个按标准号起的 slug 永远对不上，④ 认不出它。"""
    from bll.knowledge import store
    from bll.knowledge.model import REFERENCE, slugify

    sha = str(sha or "").strip().lower()
    owner = str(owner or "")
    content_done = False
    for step in steps:
        if step in (FINGERPRINT, ORIGINAL):
            if content_done or not sha:
                continue
            content_done = True
            pages, how, why, shelf = _content_pages(conn, owner, sha, steps, shelf)
            if why:
                return None, why
            if pages:
                return _matched(conn, how, pages, shelf), ""
        elif step == FILENAME and name:
            got, why = store.find_by_source_like(conn, owner, f"{FILE_HEAD}%")
            if why:
                return None, why
            pages = usable_pages(p for p in got if p.source_ref.startswith(FILE_HEAD)
                                 and same_file_name(p.source_ref[len(FILE_HEAD):], name))
            if pages:
                from bll.knowledge import classify

                if shelf is None:
                    shelf = classify.load(conn)
                desc = describe(conn, pages, shelf=shelf)
                pages = [p for p in pages if not _other_content(p, desc.get(str(p.id)), shelf, sha)]
                if pages:
                    return _matched(conn, FILENAME, pages, shelf, desc), ""
        elif step == SAME_TEXT and body is not None:
            wanted = [str(s) for s in (slugs or ()) if str(s or "").strip()]
            if not wanted and str(title or "").strip():
                wanted = [slugify(title)]
            pages = []
            seen: dict = {}
            for slug in dict.fromkeys(wanted):
                page, why = store.find_by_slug(conn, owner, slug)
                if why:
                    return None, why
                if page is None or page.kind != REFERENCE or squash(page.body) != squash(body):
                    continue
                if not usable_pages([page]):
                    continue                 # 他用不了那一棵树：当没认上（`usable_pages`）
                if any(p.db_id == page.db_id for p in pages):
                    continue
                if shelf is None:
                    from bll.knowledge import classify

                    shelf = classify.load(conn)
                seen.update(describe(conn, [page], shelf=shelf))
                if seen.get(str(page.id)) is None:
                    pages.append(page)       # 有原件的不算：④ 只补没原件的那一页
            if pages:
                return _matched(conn, SAME_TEXT, pages, shelf, seen), ""
    return None, ""


# ---------------------------------------------------------------- 挂原件

def attach(conn, pages, file_id: int, *, sha256: str, name: str = "", gate: bool = True,
           updated_by: str = "") -> tuple[int, str]:
    """把一行原件挂到这几页上（`store.set_file`，只改 file_id、不退回待确认），再把原件指纹记进分类行（不说话）。
    `gate`：改已有的公司页要「维护知识库」（自己的页不要）；内容已证实是同一份的（认法 ①②④）、刚导进来的页传 False。
    返回 (挂上了几页, 那一句)。"""
    from bll.knowledge import classify, store

    pages = [p for p in pages or () if getattr(p, "db_id", None) is not None]
    if not pages:
        return 0, NOT_DB_PAGE_SAID
    n, said = store.set_file(conn, [p.db_id for p in pages], file_id, only_if_empty=False, gate=gate)
    if n:
        classify.note_original(conn, pages, sha256=sha256, name=name, updated_by=updated_by)
    return n, said


def heal(conn, match: Match, path, *, name: str, sha: str, updated_by: str = "",
         client=None) -> tuple[bool, str, int | None]:
    """认上了已有的页（`match_existing`）：缺原件的补上这一份；原件在、只是还没上云的，这台机器有同一份就拿它补传。
    ③（只凭名字）要「维护知识库」（自己的页不要），没有就什么都不动。
    返回 (补上了没有, 原件那一句——没上云 / 没存成, 这一份原件的编号)。永不抛。"""
    try:
        if not match.missing:
            note = ""
            fid = None
            for orig in match.originals.values():
                if orig is None or orig.legacy:
                    continue
                fid = fid if fid is not None else orig.file_id
                if orig.on_cloud:
                    continue
                ok, said = upload(conn, orig.file_id, path=str(path), client=client)
                if not ok:
                    note = NOT_ON_CLOUD_SAID.format(why=_end(said))
            return False, note, fid
        if match.how == FILENAME:
            from bll.knowledge import classify

            if not classify.can_label(match.missing):
                return False, "", None
        fid, note, real_sha = _register(conn, path, name=name, sha=sha, client=client)
        if fid is None:
            return False, note, None
        n, said = attach(conn, match.missing, fid, sha256=real_sha or sha, name=name, gate=False,
                         updated_by=updated_by)
        if not n:
            return False, note or said, fid
        return True, note, fid
    except Exception as exc:  # noqa: BLE001 - 补原件没成不该把导入的结果吞掉
        _LOG.warning("原件：补原件出错：%s: %s", type(exc).__name__, exc)
        return False, NOT_SAVED_SAID.format(why="补原件的时候出错了。"), None


def attach_path(conn, page, path, *, name: str = "", updated_by: str = "", client=None) -> tuple[bool, str]:
    """编辑小窗「补上原件 / 换一份」：拿这一份文件登记（同一份内容已经有一行就用那一行），挂到这一页上（换一份 = 另挂一行，
    旧行不动）。改已有的公司页要「维护知识库」，自己的个人页不要。返回 (成没成, 那一句)。永不抛。"""
    from bll.knowledge import classify

    if getattr(page, "db_id", None) is None:
        return False, NOT_DB_PAGE_SAID
    try:
        why = classify._pages_refusal([page])                       # noqa: SLF001 - 同一层的闸
    except Exception:  # noqa: BLE001 - 判不出就当不许（往紧的方向错）
        why = "判不出能不能改这一页"
    if why:
        return False, f"{why}，原件没有挂上。"
    shown = name or Path(str(path or "")).name
    try:
        fid, note, sha = _register(conn, path, name=shown, client=client)
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("原件：补上原件出错：%s: %s", type(exc).__name__, exc)
        return False, NOT_SAVED_SAID.format(why="登记的时候出错了。")
    if fid is None:
        return False, note or NOT_SAVED_SAID.format(why="没登记上。")
    n, said = attach(conn, [page], fid, sha256=sha, name=shown, gate=True, updated_by=updated_by)
    if not n:
        return False, said
    head = f"已给「{getattr(page, 'title', '') or '这一页'}」挂上原件「{shown}」。"
    return True, head + note


# ---------------------------------------------------------------- 打开：临时只读副本

def open_root() -> Path:
    """临时只读副本放哪儿：系统临时目录下一个专门的文件夹（测试换掉它）。"""
    return Path(tempfile.gettempdir()) / "明言大脑原件"


def open_copy(path, name, *, sha: str = "") -> tuple[str, str]:
    """「打开」交给系统程序的那一份：系统临时目录下按 sha 分、用原名的一份**只读副本**（缓存那份保持可写，设置页「清缓存」删得掉）。
    能带宏的老格式打「来自网络」标记（先打标记再置只读，`_seal`）。返回 (副本的路径, 拷不出来时那一句)。永不抛。"""
    src = Path(str(path or ""))
    try:
        if not src.is_file():
            return "", NO_SEED_SAID
        sha = str(sha or "").strip().lower()
        if not _SHA_RE.match(sha):
            sha = content_sha(src)
        target = open_root() / sha[:16] / safe_name(name or src.name)
        _copy_into(src, target, sha)
        _seal(target)
        return str(target), ""
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("原件：临时副本拷不出来：%s: %s", type(exc).__name__, exc)
        return "", COPY_FAILED_SAID


# ---------------------------------------------------------------- 开发机补原件工具的计划

#: 标准号（**不锚定**，文件名里夹在别的字中间也认）：「GbT 11944」「GB_T 15763.3」「GB-T 15763.2」「GBT+15763.1」「GB/T 11944」
#: 「GB 46030」「JC/T 2071」都认。`model._STANDARD_CODE_RE` 锚在开头，文件名「01 中空玻璃GbT 11944-2025-.pdf」用不了它
_CODE_RE = re.compile(r"(?<![A-Za-z])(GB|JGJ|JC|JG)\s*[/_\-+]?\s*(T|Z)?\s*[/_\-+\s]*?(\d{3,6}(?:\.\d{1,3})*)", re.I)
#: 归一标题时去掉的：开头的序号、文件名末尾的副本记号「(1)」「[1]」、全部空白与标点
_LEAD_NO_RE = re.compile(r"^\d{1,3}\s*[.、．\s]\s*")
_COPY_MARK_RE = re.compile(r"(?:[（(\[【]\s*\d{1,2}\s*[)）\]】])+$")
_PUNCT_RE = re.compile(r"[\s\-_—–·.,，。:：;；()（）\[\]【】+＋/／、\"'“”‘’《》<>]+")


def standard_code(text) -> str:
    """一串字（文件名、标题）里的标准号，归成「GB/T 11944」这种写法；没有回空串。"""
    m = _CODE_RE.search(unicodedata.normalize("NFKC", str(text or "")))
    if not m:
        return ""
    head = m.group(1).upper()
    kind = (m.group(2) or "").upper()
    return f"{head}/{kind} {m.group(3)}" if kind else f"{head} {m.group(3)}"


def norm_title(text) -> str:
    """归一的标题：NFKC + casefold、去后缀、去开头序号、去末尾的副本记号、去掉全部空白与标点（只拿来比）。"""
    raw = unicodedata.normalize("NFKC", str(text or "")).strip()
    stem, ext = os.path.splitext(raw)
    if ext.lower() in (".pdf", ".doc", ".docx", ".wps", ".txt", ".xls", ".xlsx", ".md"):
        raw = stem
    raw = _LEAD_NO_RE.sub("", raw)
    raw = _COPY_MARK_RE.sub("", raw.strip())
    return _PUNCT_RE.sub("", raw.casefold())


@dataclass
class Backfill:
    """补原件计划的一行：哪一份文件、认上哪一页（全文页优先）、跟着的要点页、怎么认上的；认不上 / 认出好几页时 `said` 是那一句。"""

    path: str
    name: str
    page: object | None = None
    followers: list = field(default_factory=list)
    how: str = ""
    said: str = ""


def _candidates(conn, sha: str, name: str, pages: list, missing: set, shelf, read_text,
                path: str) -> tuple[str, list]:
    """一份文件按认法挨个找：(认法, 认上的全文页)。第一条有结果就停（结果可能不止一页 = 认不准）。"""
    from bll.knowledge.doc_digest import REF_HEAD

    fp = sha[:12]
    by_ref = {}
    if getattr(shelf, "ok", False):
        by_ref = {ref: lab for ref, lab in shelf.labels.items() if lab.orig_sha256 == sha}
    rules = [
        (FINGERPRINT, lambda p: p.source_ref.startswith(REF_HEAD) and fingerprint_in(p.source_ref) == fp),
        (ORIGINAL, lambda p: f"db:{p.db_id}" in by_ref),
        (FILENAME, lambda p: p.source_ref.startswith(FILE_HEAD)
         and same_file_name(p.source_ref[len(FILE_HEAD):], name)),
    ]
    for how, hit in rules:
        got = [p for p in pages if hit(p)]
        if got:
            return how, got
    if read_text is not None:
        try:
            text = read_text(path)
        except Exception:  # noqa: BLE001 - 读不出就跳过这一条认法
            text = None
        if text:
            got = [p for p in pages if p.kind == "reference" and p.db_id in missing and squash(p.body) == squash(text)]
            if got:
                return SAME_TEXT, got
    code = standard_code(name)
    if code:
        got = [p for p in pages if p.kind == "reference" and standard_code(p.title) == code]
        if got:
            return "code", got
    want = norm_title(name)
    if want:
        got = [p for p in pages if p.kind == "reference" and norm_title(p.title) == want]
        if got:
            return "title", got
    return "", []


def plan_backfill(conn, files, *, owner: str = "", read_text=None, shelf=None) -> list[Backfill]:
    """开发机补原件工具的计划（计划第四节）：每一份文件认一页**缺原件的全文页**（认法 ①～④，再加标准号与归一标题），
    **只认唯一**——一份文件认出好几页、或好几份文件认到同一页，一律不配、说一句；要点页（「标题（要点）」、同一来历）跟着全文页。
    `read_text(路径)` 给了才跑 ④（要读全文，慢）。只读，一个字不写。"""
    from bll.knowledge import classify, store

    pages, why = store.list_pages(conn, owner=str(owner or ""), limit=5000)
    if why:
        return [Backfill(path=str(f), name=Path(str(f)).name, said=why) for f in files or ()]
    pages = [p for p in pages if (p.owner or "") == str(owner or "")]
    if shelf is None:
        shelf = classify.load(conn)
    desc = describe(conn, pages, shelf=shelf)
    missing = {p.db_id for p in pages if desc.get(str(p.id)) is None}
    fulls = [p for p in pages if p.kind == "reference"]
    plan: list[Backfill] = []
    for f in files or ():
        path = str(f)
        name = Path(path).name
        try:
            sha = content_sha(path)
        except OSError:
            plan.append(Backfill(path=path, name=name, said="读不出这份文件。"))
            continue
        how, got = _candidates(conn, sha, name, fulls, missing, shelf, read_text, path)
        row = Backfill(path=path, name=name, how=how)
        if not got:
            row.said = "没认出是哪一页。"
        elif len(got) > 1:
            row.said = "认出好几页：" + "".join(f"「{p.title}」" for p in got[:4]) + "。"
        elif got[0].db_id not in missing:
            row.said = f"「{got[0].title}」已经有原件了。"
        else:
            row.page = got[0]
        plan.append(row)
    taken: dict[int, list[Backfill]] = {}
    for row in plan:
        if row.page is not None:
            taken.setdefault(int(row.page.db_id), []).append(row)
    for pid, rows in taken.items():
        if len(rows) > 1:
            for row in rows:
                row.said = f"好几份文件都认到「{row.page.title}」。"
                row.page = None
    for row in plan:
        if row.page is None:
            continue
        full = row.page
        row.followers = [p for p in pages if p.kind == "doc" and p.db_id in missing
                         and (p.title == f"{full.title}（要点）"
                              or (full.source_ref and p.source_ref == full.source_ref))]
    return plan


__all__ = [
    "Backfill", "COPY_FAILED_SAID", "DEFAULTS", "FILENAME", "FILE_HEAD", "FINGERPRINT", "Match", "NOT_ON_CLOUD_SAID",
    "NOT_SAVED_SAID",
    "ORIGINAL", "Original", "SAME_TEXT", "STEPS", "TOO_BIG_SAID", "attach", "attach_path", "cell", "cloud_text",
    "content_sha", "describe", "fingerprint_in", "heal", "hidden_ids", "local_seed", "match_existing", "norm_title",
    "open_copy", "open_root", "plan_backfill", "register", "safe_name", "same_file_name", "seed_path", "settings",
    "squash", "standard_code", "upload", "upload_missing", "usable_pages",
]
