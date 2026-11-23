# -*- coding: utf-8 -*-
"""取件口径：云端为真，本机只是按对象键命名的缓存（2026-09-12 用户拍板）。

用户原话：「现在很多上传的文件都只是在 RDS 有个链接，文件本身还在本地，现在要做到去本地化，
可以在本地有备份，**绝对不能把读取本地文件变成主要读取方法**。」

在此之前读取侧是彻底的本地优先：`best_path` 只看本机路径，`ensure_local` 本机命中即返回、
拉回来还把 `archive_path` 回写成那份下载物——于是一份云端文件被打开一次就「变成」本地文件，
第二次起再也不走云端。本文件锁住翻转之后的那套口径。

零联网：OSS 全走 httpx.MockTransport；缓存目录由 conftest 的 `_isolate_blob_cache` 隔离到临时目录。
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import blobs, oss  # noqa: E402

_CFG = {
    "enabled": True,
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "erpf-private-test",
    "access_key_id": "AK_TEST",
    "access_key_secret": "SK_TEST",
    "key_prefix": "erpf/blobs/",
    "signed_url_ttl_s": 900,
}
_CFG_OBJ = oss.OssConfig.from_dict(_CFG)


def _client(handler) -> oss.OssClient:
    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


def _store_client(store: dict[str, bytes], calls: list[str] | None = None) -> oss.OssClient:
    """一个记着东西的假 OSS：PUT 存、HEAD 查、GET 取。`calls` 收所有请求方法+键。"""

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if calls is not None:
            calls.append(f"{request.method} {key}")
        if request.method == "PUT":
            store[key] = request.content
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        if request.method == "GET":
            if key in store:
                return httpx.Response(200, content=store[key])
            return httpx.Response(404)
        return httpx.Response(405)

    return _client(handler)


def _db() -> sqlite3.Connection:
    from bll.store import db as db_mod

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    for name, ddl in db_mod._TABLES.items():        # noqa: SLF001
        conn.execute(ddl.format(name=name))
    db_mod._ensure_columns(conn)                    # noqa: SLF001
    return conn


def _add_file(conn, path: Path, *, kind: str = "xls", archive: str | None = None) -> int:
    sha = blobs.content_sha256(path)
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status,"
        " parsed_json, customer, oss_key) VALUES(NULL,?,?,?,?,'registered','{}','','')",
        (sha, str(path), str(path) if archive is None else archive, kind))
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------- 缓存路径由键推导

def test_cache_path_comes_from_the_key_not_from_files_sha256():
    """缓存**按 `oss_key` 落盘**。

    为什么不能用 `files.sha256`（2026-09-12 实查共库）：插件 erp-assistant 写的 URL 行，
    那一列存的是 **URL 的哈希**（若依同步登记的老行也是——原 `stores.register_url_file`，2026-10-14 删了），与内容毫无关系；
    拿它当缓存文件名，两份不同内容会指到同一个位置。
    """
    key = "erpf/blobs/ab/" + "ab" * 32 + ".xlsx"
    got = blobs.cache_path_for(_CFG_OBJ, key)
    assert got.parts[-2:] == ("ab", "ab" * 32 + ".xlsx")
    assert got.parent.parent.name == "erpf-private-test"        # 按桶名分目录


def test_cache_path_handles_the_plugin_uuid_key():
    """插件那种 UUID 键也照抄结构落目录，不特殊对待、更不因为「认不出」就拒绝缓存。"""
    key = "erpf/blobs/erp-assistant/3f/3f7c1e22-0000-4a11-9d22-abcdef012345.png"
    got = blobs.cache_path_for(_CFG_OBJ, key)
    assert got.parts[-3:] == ("erp-assistant", "3f",
                              "3f7c1e22-0000-4a11-9d22-abcdef012345.png")


def test_cache_path_never_escapes_the_cache_root():
    """键是库里的一行字，谁都能写——不许用 `..` 把缓存写到别处去。"""
    got = blobs.cache_path_for(_CFG_OBJ, "erpf/blobs/../../../etc/passwd")
    assert blobs.cache_root(_CFG_OBJ) in got.parents


def test_two_buckets_never_share_a_cache_dir():
    """RDS 与 OSS 每家客户公司各一套：换账号登录另一家，桶名不同，缓存天然隔离。"""
    other = oss.OssConfig.from_dict({**_CFG, "bucket": "erpf-other-company"})
    key = "erpf/blobs/ab/" + "ab" * 32
    assert blobs.cache_path_for(_CFG_OBJ, key) != blobs.cache_path_for(other, key)


# ---------------------------------------------------------------- 该不该核哈希

def test_expected_sha_has_three_shapes():
    """ERPF 自己写的行用 `files.sha256`；URL 行用键里那 64 位；插件 UUID 键不核对。"""
    sha = "cd" * 32
    own = {"kind": "xls", "sha256": sha, "oss_key": f"erpf/blobs/cd/{sha}.xls"}
    assert blobs.expected_sha(_CFG_OBJ, own) == sha

    # URL 行：files.sha256 是 URL 的哈希，不能拿来核内容
    url_row = {"kind": "url", "sha256": "ff" * 32, "oss_key": f"erpf/blobs/cd/{sha}.dwg"}
    assert blobs.expected_sha(_CFG_OBJ, url_row) == sha

    plugin = {"kind": "other", "sha256": "ff" * 32,
              "oss_key": "erpf/blobs/erp-assistant/3f/3f7c1e22-0000-4a11-9d22-abcdef012345.png"}
    assert blobs.expected_sha(_CFG_OBJ, plugin) == ""       # 空 = 不核对，不是「核不过」


# ---------------------------------------------------------------- 本机改动判定

def test_unsynced_change_is_decided_by_explicit_branches(tmp_path):
    """四条分支都走一遍，**`mtime` 为 None 时不许抛**。

    `files.mtime` 大量为 None（`upload_file` 只在内容来自本机实体时才写它，本机从没有过
    实体的行就是 None），而 `None > x` 在 Python 3 上是 TypeError——在取件路径上抛异常，
    界面的表现就是「点了没反应」。
    """
    f = tmp_path / "a.xls"
    f.write_bytes(b"v1")
    sha = blobs.content_sha256(f)

    assert blobs.has_unsynced_local_change({"mtime": 1.0, "sha256": sha}, "") is False
    assert blobs.has_unsynced_local_change({"mtime": None, "sha256": sha}, str(f)) is False
    st = f.stat()
    assert blobs.has_unsynced_local_change({"mtime": st.st_mtime, "sha256": sha}, str(f)) is False

    f.write_bytes(b"v2 changed by hand")
    os.utime(f, (st.st_atime + 10, st.st_mtime + 10))
    assert blobs.has_unsynced_local_change({"mtime": st.st_mtime, "sha256": sha}, str(f)) is True


# ---------------------------------------------------------------- materialize 取件顺序

def test_cache_hit_does_not_touch_the_network(tmp_path):
    src = tmp_path / "料单.xls"
    src.write_bytes(b"cached-bytes")
    conn = _db()
    fid = _add_file(conn, src)
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))

    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    calls: list[str] = []
    first, _said = blobs.materialize(conn, row, client=_store_client(store, calls))
    assert Path(first).read_bytes() == b"cached-bytes"

    calls.clear()
    again, said = blobs.materialize(conn, row, client=_store_client(store, calls))
    assert again == first
    assert calls == [], "缓存命中还去联网，等于缓存没起作用"
    assert said == "", "缓存命中是常态，不该每次都说一句话"


def test_a_corrupted_cache_is_thrown_away_and_refetched(tmp_path):
    """缓存文件被改坏（磁盘错误、人手贱）→ 哈希对不上就删掉重下，**不许将错就错**。"""
    src = tmp_path / "料单.xls"
    src.write_bytes(b"good-bytes")
    conn = _db()
    fid = _add_file(conn, src)
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))
    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    src.unlink()                                    # 本机备份也没了，只能靠缓存/云端

    cache, _ = blobs.materialize(conn, row, client=_store_client(store))
    Path(cache).write_bytes(b"CORRUPTED")

    calls: list[str] = []
    got, said = blobs.materialize(conn, row, client=_store_client(store, calls))
    assert Path(got).read_bytes() == b"good-bytes"
    assert any(c.startswith("GET ") for c in calls), "缓存坏了却没重下"
    assert "已从云端取回" in said


def test_a_matching_local_backup_seeds_the_cache_without_downloading(tmp_path):
    """本机备份的内容与云端一致时，复制成缓存种子就行，别浪费一次下载。"""
    src = tmp_path / "料单.xls"
    src.write_bytes(b"same-bytes")
    conn = _db()
    fid = _add_file(conn, src)
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))
    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())

    calls: list[str] = []
    got, _said = blobs.materialize(conn, row, client=_store_client(store, calls))
    assert Path(got).read_bytes() == b"same-bytes"
    assert blobs.cache_root(_CFG_OBJ) in Path(got).parents
    assert not any(c.startswith("GET ") for c in calls), "本机就有一模一样的内容，不该下载"


def test_reading_never_writes_to_the_database(tmp_path):
    """**取件是只读的**：不回写 `archive_path`、不写 `mtime`。

    回写 `archive_path` 正是「云端文件被打开一次就变成本地文件」的那个机制——
    这条一放开，下一次读取就又绕开云端了。
    """
    src = tmp_path / "料单.xls"
    src.write_bytes(b"cloud-only")
    conn = _db()
    fid = _add_file(conn, src, archive="")
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))
    src.unlink()
    before = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())

    got, said = blobs.materialize(conn, before, client=_store_client(store))
    assert Path(got).read_bytes() == b"cloud-only"
    after = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    assert after["archive_path"] == ""
    assert after["mtime"] == before["mtime"]
    assert "已从云端取回" in said


def test_without_an_oss_key_it_says_so_and_falls_back_to_the_local_copy(tmp_path):
    """还没上云的，读本机那份，但**要说清它还没上云**（铁律 3）。"""
    src = tmp_path / "还没传.xls"
    src.write_bytes(b"local-only")
    conn = _db()
    fid = _add_file(conn, src)
    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())

    got, said = blobs.materialize(conn, row)
    assert got == str(src) and "还没上云" in said


def test_a_local_edit_wins_over_the_cloud_copy(tmp_path, monkeypatch):
    """用户拍板：本机改过还没回传的，**读本机改动并提示同步**，不拿云端旧内容盖掉它。

    改的那份在数据盘里本程序自己的地方（这里是归档副本）——数据盘以外的文件内容对不上登记值时
    一概不认（2026-11-04 安全评估 A7，`tests/test_blob_local_path_guard.py`）。
    """
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)
    (tmp_path / "archive").mkdir()
    src = tmp_path / "archive" / "料单.xls"
    src.write_bytes(b"v1")
    conn = _db()
    fid = _add_file(conn, src)
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))

    st = src.stat()
    src.write_bytes(b"v2 edited by hand")
    os.utime(src, (st.st_atime + 10, st.st_mtime + 10))

    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    got, said = blobs.materialize(conn, row, client=_store_client(store))
    assert Path(got).read_bytes() == b"v2 edited by hand"
    assert "同步" in said


def test_a_cloud_object_that_does_not_match_the_record_is_refused(tmp_path):
    """云上那份与库里记的哈希对不上：**不落盘、不将就**，如实说请管理员核对。"""
    src = tmp_path / "料单.xls"
    src.write_bytes(b"the-real-bytes")
    conn = _db()
    fid = _add_file(conn, src)
    store: dict[str, bytes] = {}
    blobs.upload_file(conn, fid, client=_store_client(store))
    src.unlink()
    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    store[row["oss_key"]] = b"SOMETHING ELSE ENTIRELY"       # 云上那份被换了

    got, said = blobs.materialize(conn, row, client=_store_client(store))
    assert got == "" and "对不上" in said


# ---------------------------------------------------------------- 回传

def test_resync_moves_the_cache_file_to_the_new_key(tmp_path):
    """在缓存那份上改完回传后，缓存要搬到**新键**的位置。

    不搬的话，下一次取件按新键去找缓存会扑空、按老键找到的又是新内容，一核哈希就判「坏了」，
    白下载一遍。
    """
    src = tmp_path / "料单.xlsx"
    src.write_bytes(b"v1")
    conn = _db()
    fid = _add_file(conn, src, archive="")
    store: dict[str, bytes] = {}
    cli = _store_client(store)
    blobs.upload_file(conn, fid, client=cli)
    src.unlink()

    row = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    old_key = row["oss_key"]
    cache, _ = blobs.materialize(conn, row, client=cli)

    st = Path(cache).stat()
    Path(cache).write_bytes(b"v2 edited in the excel page")
    os.utime(cache, (st.st_atime + 10, st.st_mtime + 10))

    changed, said = blobs.resync_if_changed(conn, fid, client=cli, local_path=cache)
    assert changed and "回传云端" in said
    new_key = conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()["oss_key"]
    assert new_key != old_key
    assert not blobs.cache_path_for(cli.cfg, old_key).exists()
    assert blobs.cache_path_for(cli.cfg, new_key).read_bytes() == b"v2 edited in the excel page"


def test_a_stale_backup_never_overwrites_a_newer_cloud_copy(tmp_path, monkeypatch):
    """**归档里那份老备份不是「本地改动」**，绝不许把它当新内容传上去。

    2026-09-12 实测踩到的：人在缓存那份上改完回传之后，`files.sha256` 已经是新内容，
    而 `archive/` 里还是老内容。只比「stat 一不一样」就会把老备份判成改动传上去，
    **把人刚改的东西悄悄覆盖回旧版**。判据必须是「比基准新」，与
    `has_unsynced_local_change` 同一条。
    """
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)   # 归档副本在数据盘里
    (tmp_path / "archive").mkdir()
    src = tmp_path / "archive" / "料单.xlsx"
    src.write_bytes(b"v1 the old backup")
    conn = _db()
    fid = _add_file(conn, src)                       # archive_path 就是 src
    store: dict[str, bytes] = {}
    cli = _store_client(store)
    blobs.upload_file(conn, fid, client=cli)

    edited = tmp_path / "编辑过的.xlsx"
    edited.write_bytes(b"v2 the edit people made")
    os.utime(edited, (src.stat().st_atime + 60, src.stat().st_mtime + 60))
    changed, _ = blobs.resync_if_changed(conn, fid, client=cli, local_path=str(edited))
    assert changed
    newest = conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()["oss_key"]

    # 现在回过头按老口径（认 archive_path）再来一次：绝不能把 v1 传上去
    again, said = blobs.resync_if_changed(conn, fid, client=cli)
    assert again is False and "备份" in said
    assert conn.execute("SELECT oss_key FROM files WHERE id=?",
                        (fid,)).fetchone()["oss_key"] == newest


# ---------------------------------------------------------------- 补传队列

def test_pending_sweep_drains_from_the_oldest(tmp_path, monkeypatch):
    """`upload_pending` 按 id **升序**取。

    降序时只要待传的行数超过 `limit`，库底那几份最早没上云的就永远轮不到——
    而它们恰恰是最可能本机实体已经不在了的。
    """
    conn = _db()
    ids = []
    for i in range(3):
        f = tmp_path / f"{i}.xls"
        f.write_bytes(f"bytes-{i}".encode())
        ids.append(_add_file(conn, f))
    store: dict[str, bytes] = {}
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: _store_client(store))

    ok, bad, _said = blobs.upload_pending(conn, limit=2)
    assert (ok, bad) == (2, 0)
    done = [int(r["id"]) for r in conn.execute(
        "SELECT id FROM files WHERE oss_key <> '' ORDER BY id")]
    assert done == ids[:2], "补传没有从最老的那几份开始"


def test_pending_limit_counts_only_what_this_machine_can_send(tmp_path, monkeypatch):
    """`limit` 只数真去传的那几份（2026-11-23）：别的电脑登记的几行排在前面（id 小）时，
    原先它们占满这一轮，这台电脑自己的那几份一份都轮不到。"""
    conn = _db()
    for i in range(3):
        conn.execute("INSERT INTO files(sha256, src_path, archive_path, kind, oss_key)"
                     " VALUES(?, ?, '', 'xls', '')", (f"{i:064x}", rf"Q:\别的电脑\{i}.xls"))
    mine = []
    for i in range(2):
        f = tmp_path / f"mine{i}.xls"
        f.write_bytes(f"mine-{i}".encode())
        mine.append(_add_file(conn, f))
    store: dict[str, bytes] = {}
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: _store_client(store))

    ok, bad, said = blobs.upload_pending(conn, limit=2)
    assert (ok, bad) == (2, 0)
    done = [int(r["id"]) for r in conn.execute("SELECT id FROM files WHERE oss_key <> '' ORDER BY id")]
    assert done == mine
    assert "另有 3 份的本体不在这台电脑上" in said


def test_sweep_does_not_send_a_same_named_file_with_other_content(tmp_path, monkeypatch):
    """两台电脑都用缺省数据盘、同一天给同一家客户导出过合同：库里那一行记的是另一台电脑那份（另一份内容），
    这台电脑的 exports 里正好有个同名文件。数据盘里本程序自己的地方，人点打开时不核内容（那是这台电脑自己的文件），
    补传那一轮却是替别的电脑传——内容哈希对不上就不传、也不算这台的失败（2026-11-23）。"""
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)
    (tmp_path / "exports").mkdir()
    f = tmp_path / "exports" / "20261116江辰合同.xlsx"
    f.write_bytes(b"this machine's own export")
    conn = _db()
    conn.execute("INSERT INTO files(sha256, src_path, archive_path, kind, doc_kind, oss_key)"
                 " VALUES(?, ?, '', 'export', 'converted', '')", ("cd" * 32, str(f)))
    store: dict[str, bytes] = {}
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: _store_client(store))

    ok, bad, _said = blobs.upload_pending(conn)
    assert (ok, bad) == (0, 0) and not store, "传上去的会是这台电脑那份，不是那一行登记的内容"

    # 内容对得上（就是这台电脑自己导出的那一份）照常传
    conn.execute("UPDATE files SET sha256 = ?", (blobs.content_sha256(f),))
    ok, bad, _said = blobs.upload_pending(conn)
    assert (ok, bad) == (1, 0) and store


def test_pending_count_counts_what_is_not_in_the_cloud(tmp_path):
    conn = _db()
    f = tmp_path / "a.xls"
    f.write_bytes(b"x")
    fid = _add_file(conn, f)
    assert blobs.pending_count(conn) == 1
    blobs.upload_file(conn, fid, client=_store_client({}))
    assert blobs.pending_count(conn) == 0


# ---------------------------------------------------------------- 找件目录（2026-09-15 删）

def test_there_is_no_source_dir_lookup_any_more(tmp_path, monkeypatch):
    """「补传时去人指定的本机目录里翻本体」（`blob_source_dirs`）2026-09-15 删：用户「指向本地目录的
    配置全不留」。云端为真、本机不再留备份之后，本体只认原件路径与取件网址；配置里写了目录也不认，
    哪怕那个目录里就躺着内容哈希逐位相符的一份。"""
    box = tmp_path / "老导出目录"
    box.mkdir()
    real = box / "提料单.xlsx"
    real.write_bytes(b"the genuine article")
    monkeypatch.setattr("bll.config.load_paths_config", lambda: {"blob_source_dirs": [str(box)]})
    assert not hasattr(blobs, "_from_source_dirs") and not hasattr(blobs, "blob_source_dirs")
    data, _n, why = blobs.content_for_upload(
        {"kind": "export", "sha256": blobs.content_sha256(real),
         "src_path": r"D:\早就没了\exports\提料单.xlsx", "archive_path": "",
         "size_bytes": real.stat().st_size})
    assert data is None and "没有可上传的内容" in why
