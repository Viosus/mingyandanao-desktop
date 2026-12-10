# -*- coding: utf-8 -*-
"""知识库原件的存储那一半（2026-11-08，用户：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，
所以需要 oss 的一个新分区存储，也需要一个用文件夹和 tag 分类的知识管理格式。」）。

钉的是存储层那几条（计划第一、二节）：
- 两张可选表 `knowledge_folders` / `knowledge_labels`：建表原文、MySQL 列宽（两个 utf8mb4_bin）、两条唯一索引，不进必需名单、
  不补列；SQLite 建得出、唯一索引撞得出来；
- 原件那一行（`stores.register_kb_original` / `find_kb_original`）：doc_kind = kind = kb_original、不挂单、不记更改记录；
  去重只认 kb 行；`register_file` 的去重与补单号、`_file_id_index`、`order_of_file` 不碰它；`set_doc_kind` 两个方向都拒；
- 键在 kb 分区（`blobs.key_prefix_for`），业务文件的键一个字不变；`_is_blob_key` / `expected_sha` 认 kb 键（缓存被改过照样核出来）；
- 原件只读：上传核「这次的字节 == 登记的 sha256」；`content_path` 拿这台机器的那一份补传、那一行的路径与种子样子不动；
  `resync_if_changed` 拒；`materialize` 跳过「本机改过还没回传」，还没上云时只交没被改过的种子（2026-11-08 复核）；
  `upload_pending` 不碰 kb 行。

零联网：OSS 一律是 httpx.MockTransport 的假桶；数据盘、库、缓存都由 conftest 隔离到临时目录。
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import blobs, db, oss, stores  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND  # noqa: E402

_CFG = {
    "enabled": True,
    "endpoint": "oss-cn-beijing.aliyuncs.com",
    "bucket": "erpf-private-test",
    "access_key_id": "AK_TEST",
    "access_key_secret": "SK_TEST",
    "key_prefix": "erpf/blobs/",
    "signed_url_ttl_s": 900,
}
CFG = oss.OssConfig.from_dict(_CFG)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _store_client(store: dict, calls: list | None = None) -> oss.OssClient:
    """一个记着东西的假桶：PUT 存、HEAD 查、GET 取。`calls` 收「方法 键」。"""

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.lstrip("/")
        if calls is not None:
            calls.append(f"{request.method} {key}")
        if request.method == "PUT":
            store[key] = request.read()
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        if request.method == "GET":
            return httpx.Response(200, content=store[key]) if key in store else httpx.Response(404)
        return httpx.Response(405)

    return oss.OssClient(oss.OssConfig.from_dict(_CFG), transport=httpx.MockTransport(handler))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "kb.db"))
    yield c
    c.close()


def _seed(name: str, data: bytes) -> Path:
    """原件的种子拷贝：`<data_root>/cache/kb/<桶>/<sha 前 16 位>/<原名>`（计划第二节的位置；在数据盘 cache 下，三种用途都认）。"""
    from bll.config import data_root

    path = data_root() / "cache" / "kb" / "erpf-private-test" / _sha(data)[:16] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _kb_row(conn, *, sha: str, src: str, size=None, mtime=None, oss_key: str = "") -> int:
    """一行知识库原件，照 `stores.register_kb_original` 的样子直接写（那个函数自己的样子在
    `test_register_and_find_a_kb_original` 里逐格钉着）——这样下面这几条在老代码上跑得到它们要钉的那一步。"""
    fid = int(conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, oss_key, kind, doc_kind, parse_status,"
        " parsed_json, customer, mtime, size_bytes) VALUES(NULL,?,?,'',?,?,?,'registered','{}','',?,?)",
        (sha, src, oss_key, KB_ORIGINAL_KIND, KB_ORIGINAL_KIND, mtime, size)).lastrowid)
    conn.commit()
    return fid


def _kb(conn, name: str, data: bytes) -> tuple[int, Path]:
    path = _seed(name, data)
    st = path.stat()
    return _kb_row(conn, sha=_sha(data), src=str(path), size=len(data), mtime=st.st_mtime), path


def _business(conn, path: Path, *, doc_kind: str = "contract", order_id=None) -> int:
    fid = int(conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status) VALUES(?,?,?,?,?,'registered')",
        (order_id, blobs.content_sha256(path), str(path), "xls", doc_kind)).lastrowid)
    conn.commit()
    return fid


def _row(conn, fid: int) -> dict:
    return dict(conn.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone())


# ---------------------------------------------------------------- 两张可选表（计划第一节）

def test_the_folder_and_label_tables_are_optional_with_binary_keys(tmp_path):
    """两张可选表：管理员建之前照样连得上库（不进必需名单、不补列），MySQL 上比名字的两列逐字节比、唯一索引两条。"""
    from bll.store import dbapi

    for name in ("knowledge_folders", "knowledge_labels"):
        assert name in db._OPTIONAL_TABLES and name not in db._TABLES, name           # noqa: SLF001
        assert name not in db._ADDED_COLUMNS, "补列会让全体新客户端在建表之前连不上库"  # noqa: SLF001
    cols = {n: [c for c, _d in dbapi.parse_columns(db._OPTIONAL_TABLES[n].format(name=n))]   # noqa: SLF001
            for n in ("knowledge_folders", "knowledge_labels")}
    assert cols["knowledge_folders"] == ["id", "section", "parent_id", "name", "name_key", "sort_order",
                                         "created_at", "updated_at", "updated_by"]
    assert cols["knowledge_labels"] == ["id", "page_ref", "folder_id", "tags", "orig_sha256", "orig_name",
                                        "updated_at", "updated_by"]
    types = db._MYSQL_COLUMN_TYPES                                                          # noqa: SLF001
    assert types["knowledge_folders.section"] == "VARCHAR(16)"
    assert types["knowledge_folders.name_key"] == "VARCHAR(100) COLLATE utf8mb4_bin"
    assert types["knowledge_labels.page_ref"] == "VARCHAR(191) COLLATE utf8mb4_bin"

    schema = db.mysql_schema("erpf_")
    ddl = dict(schema["tables"])
    assert "name_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL DEFAULT ''" in ddl["knowledge_folders"]
    assert "section VARCHAR(16) NOT NULL DEFAULT 'pages'" in ddl["knowledge_folders"]
    assert "parent_id BIGINT NOT NULL DEFAULT 0" in ddl["knowledge_folders"]
    assert "page_ref VARCHAR(191) COLLATE utf8mb4_bin NOT NULL DEFAULT ''" in ddl["knowledge_labels"]
    idx = {name: sql for name, _t, sql in schema["indexes"]}
    assert idx["idx_kfolders_sibling"] == ("CREATE UNIQUE INDEX idx_kfolders_sibling ON erpf_knowledge_folders"
                                           " (section, parent_id, name_key)")
    assert idx["idx_klabels_ref"] == "CREATE UNIQUE INDEX idx_klabels_ref ON erpf_knowledge_labels (page_ref)"

    # SQLite 上照建，唯一索引撞得出来（几台机器同时建同一层的同名文件夹、同一页写两行分类）
    c = db.connect(str(tmp_path / "ddl.db"))
    try:
        c.execute("INSERT INTO knowledge_folders(section, parent_id, name, name_key) VALUES('pages', 0, '工艺', '工艺')")
        c.execute("INSERT INTO knowledge_folders(section, parent_id, name, name_key)"
                  " VALUES('industry', 0, '工艺', '工艺')")                     # 另一棵树：不撞
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO knowledge_folders(section, parent_id, name, name_key)"
                      " VALUES('pages', 0, '工 艺', '工艺')")
        c.execute("INSERT INTO knowledge_labels(page_ref, folder_id, tags) VALUES('db:7', 1, '钢化')")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO knowledge_labels(page_ref) VALUES('db:7')")
        row = dict(c.execute("SELECT * FROM knowledge_folders WHERE id = 1").fetchone())
        assert row["section"] == "pages" and row["parent_id"] == 0 and row["sort_order"] == 0
        assert row["updated_by"] == "" and row["created_at"]
    finally:
        c.close()


# ---------------------------------------------------------------- 原件那一行

def test_register_and_find_a_kb_original(conn):
    data = b"%PDF-1.7 GB/T 11944"
    seed = _seed("GB-T 11944-2025.pdf", data)
    fid = stores.register_kb_original(conn, sha256=_sha(data).upper(), src_path=str(seed), size_bytes=len(data),
                                      mtime=seed.stat().st_mtime)
    conn.commit()
    row = _row(conn, fid)
    assert row["doc_kind"] == KB_ORIGINAL_KIND and row["kind"] == KB_ORIGINAL_KIND, "kind 不写 drawing / image"
    assert row["order_id"] is None and row["customer"] == "" and row["parse_status"] == "registered"
    assert row["sha256"] == _sha(data) and row["src_path"] == str(seed) and row["size_bytes"] == len(data)
    assert row["mtime"] == pytest.approx(seed.stat().st_mtime) and row["oss_key"] == ""
    assert row["archive_path"] == "" and row["parsed_json"] == "{}"
    assert conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0] == 0, "原件不记更改记录"
    # 上面那几条用例直接写的行（`_kb_row`）与它逐格一样
    direct = _row(conn, _kb_row(conn, sha=_sha(data), src=str(seed), size=len(data), mtime=row["mtime"]))
    assert {k: direct[k] for k in direct if k not in ("id", "created_at")} == {
        k: row[k] for k in row if k not in ("id", "created_at")}

    again = int(direct["id"])                                       # 同 sha 有几行：交最新那一行
    assert stores.find_kb_original(conn, _sha(data))["id"] == again
    assert stores.find_kb_original(conn, _sha(data).upper())["id"] == again
    conn.execute("DELETE FROM files WHERE id = ?", (again,))
    assert stores.find_kb_original(conn, _sha(data))["id"] == fid
    # 业务那一边同样内容的文件不算原件
    other = b"same content in a contract"
    loose = Path(seed.parent / "合同.pdf")
    loose.write_bytes(other)
    _business(conn, loose)
    assert stores.find_kb_original(conn, _sha(other)) is None
    assert stores.find_kb_original(conn, "not-a-sha") is None and stores.find_kb_original(conn, "") is None
    with pytest.raises(ValueError, match="内容指纹"):
        stores.register_kb_original(conn, sha256="abc", src_path=str(seed), size_bytes=1, mtime=None)
    with pytest.raises(ValueError, match="本机"):
        stores.register_kb_original(conn, sha256=_sha(data), src_path="  ", size_bytes=1, mtime=None)


def test_business_bookkeeping_never_lands_on_a_kb_row(conn):
    """`register_file` 撞上同 sha 同路径的原件另登记一行（不补单号、不让 register_export 改它的类型）；
    `_file_id_index` 与 `order_of_file`（导合同「认文件」）也不认它。"""
    data = b"seed bytes"
    fid, seed = _kb(conn, "工艺.docx", data)
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX261108001', '甲客户')").lastrowid)
    got = stores.register_file(conn, src_path=seed, kind="docx", order_id=oid)
    assert got != fid
    exported = stores.register_export(conn, seed, order_id=oid)
    assert exported not in (None, fid)
    row = _row(conn, fid)
    assert row["order_id"] is None and row["doc_kind"] == KB_ORIGINAL_KIND and row["kind"] == KB_ORIGINAL_KIND
    index = stores._file_id_index(conn)                                       # noqa: SLF001
    assert fid not in index.values()
    # 还停在 1.13.0 的电脑给原件挂了单：导一份同样内容的合同时，「认文件」不认它
    conn.execute("DELETE FROM files WHERE id IN (?, ?)", (got, exported))
    conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (oid, fid))
    conn.commit()
    assert stores.order_of_file(conn, seed) is None


def test_set_doc_kind_refuses_both_directions(conn, tmp_path):
    fid, _seed_path = _kb(conn, "原件.pdf", b"kb")
    loose = tmp_path / "料单.xls"
    loose.write_bytes(b"biz")
    biz = _business(conn, loose, doc_kind="material_list")
    locked = stores.set_doc_kind(conn, fid, "contract")
    reserved = stores.set_doc_kind(conn, biz, KB_ORIGINAL_KIND)
    assert _row(conn, fid)["doc_kind"] == KB_ORIGINAL_KIND
    assert _row(conn, biz)["doc_kind"] == "material_list"
    assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'set_doc_kind'").fetchone()[0] == 0
    assert (locked, reserved) == (stores.KB_KIND_LOCKED_SAID, stores.KB_KIND_RESERVED_SAID)
    from bll.store import customer_overview as co

    assert co.DOC_KIND_ZH[KB_ORIGINAL_KIND] == "知识库原件", "更改记录、确认卡按码翻得出中文"
    assert KB_ORIGINAL_KIND not in co.EDITABLE_DOC_KINDS, "「改单据类型」里没有这一项"
    assert KB_ORIGINAL_KIND in co._NOT_CUSTOMER_DOC_KINDS                      # noqa: SLF001
    # 业务文件照常能改
    assert "改成「合同」" in stores.set_doc_kind(conn, biz, "contract")


# ---------------------------------------------------------------- 键与前缀

def test_kb_keys_go_into_the_kb_partition_and_business_keys_do_not_move(conn, tmp_path):
    store: dict = {}
    cli = _store_client(store)
    data = b"%PDF kb original"
    fid, _seed_path = _kb(conn, "GB-T 15763.2-2025.pdf", data)
    loose = tmp_path / "合同.xls"
    loose.write_bytes(b"business bytes")
    biz = _business(conn, loose)

    assert blobs.upload_file(conn, fid, client=cli)[0]
    assert blobs.upload_file(conn, biz, client=cli)[0]
    kb_key = _row(conn, fid)["oss_key"]
    sha_biz = _sha(b"business bytes")
    assert kb_key == f"erpf/blobs/kb/{_sha(data)[:2]}/{_sha(data)}.pdf"
    assert _row(conn, biz)["oss_key"] == f"erpf/blobs/{sha_biz[:2]}/{sha_biz}.xls", "业务文件的键一个字不变"
    assert set(store) == {kb_key, f"erpf/blobs/{sha_biz[:2]}/{sha_biz}.xls"}

    assert blobs.key_prefix_for(CFG, {"doc_kind": KB_ORIGINAL_KIND}) == "erpf/blobs/kb/"
    assert blobs.key_prefix_for(CFG, {"doc_kind": "contract"}) == "erpf/blobs/"
    assert blobs.key_prefix_for(CFG, None) == "erpf/blobs/"
    other = oss.OssConfig.from_dict({**_CFG, "key_prefix": "corp/x"})
    assert blobs.key_prefix_for(other, {"doc_kind": KB_ORIGINAL_KIND}) == "corp/x/kb/", "从配置的前缀推"


def test_blob_key_check_and_expected_sha_cover_kb_keys():
    sha = "ab" * 32
    kb_key = f"erpf/blobs/kb/ab/{sha}.pdf"
    assert blobs._is_blob_key(CFG, kb_key) == sha                              # noqa: SLF001
    assert blobs._is_blob_key(CFG, f"erpf/blobs/ab/{sha}.xls") == sha          # noqa: SLF001
    assert blobs._is_blob_key(CFG, "erpf/blobs/kb/erp-assistant/3f/3f7c1e22-0000.png") == ""   # noqa: SLF001
    assert blobs._is_blob_key(CFG, f"erpf/blobs/kbx/ab/{sha}.pdf") == ""       # noqa: SLF001
    row = {"oss_key": kb_key, "kind": KB_ORIGINAL_KIND, "sha256": sha, "doc_kind": KB_ORIGINAL_KIND}
    assert blobs.expected_sha(CFG, row) == sha


def test_a_tampered_kb_cache_is_caught_and_fetched_again(conn, tmp_path):
    """kb 键原先不认 → `expected_sha` 判「核不了」→ 缓存里那份被改过也照样交出去。
    （别的机器传上去的原件：这台机器上没有种子，只有云端那份与这台的缓存。）"""
    calls: list = []
    data = b"%PDF the real original"
    key = f"erpf/blobs/kb/{_sha(data)[:2]}/{_sha(data)}.pdf"
    store = {key: data}
    cli = _store_client(store, calls)
    fid = _kb_row(conn, sha=_sha(data), src=str(tmp_path / "另一台" / "原件.pdf"), oss_key=key)
    cache = blobs.cache_path_for(cli.cfg, key)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(b"somebody edited this copy")
    path, _note = blobs.materialize(conn, {"id": fid}, client=cli)
    assert f"GET {key}" in calls
    assert Path(path) == cache and cache.read_bytes() == data


# ---------------------------------------------------------------- 原件只读：上传核内容、content_path

def test_upload_refuses_a_kb_seed_whose_bytes_changed(conn):
    store: dict = {}
    cli = _store_client(store)
    fid, seed = _kb(conn, "原件.pdf", b"%PDF registered content")
    seed.write_bytes(b"%PDF somebody rewrote the seed")
    ok, said = blobs.upload_file(conn, fid, client=cli)
    assert ok is False and store == {} and _row(conn, fid)["oss_key"] == ""
    assert said == blobs.KB_CONTENT_MISMATCH_SAID


def test_content_path_uploads_this_machines_copy_and_leaves_the_row_alone(conn, tmp_path):
    """别的机器登记、还没上云的原件：记着的那条路径这台机器上没有，拿这台机器自己的一份补传（同一道 sha）。"""
    store: dict = {}
    cli = _store_client(store)
    data = b"%PDF registered on another machine"
    elsewhere = tmp_path / "另一台" / "cache" / "kb" / "原件.pdf"          # 不建：这台机器上没有这条路径
    fid = _kb_row(conn, sha=_sha(data), src=str(elsewhere), size=4321, mtime=1000.0)
    assert blobs.upload_file(conn, fid, client=cli)[0] is False          # 不给 content_path：传不了

    here = tmp_path / "这一台" / "GB-T 11944-2025.pdf"
    here.parent.mkdir(parents=True)
    here.write_bytes(data)
    ok, _said = blobs.upload_file(conn, fid, client=cli, content_path=str(here))
    assert ok
    row = _row(conn, fid)
    assert row["oss_key"] == f"erpf/blobs/kb/{_sha(data)[:2]}/{_sha(data)}.pdf" and store[row["oss_key"]] == data
    assert row["src_path"] == str(elsewhere), "src_path 一个字不改"
    assert (row["mtime"], row["size_bytes"]) == (1000.0, 4321), "种子的样子不改"

    # 给的那一份内容不对：不传
    other_fid = _kb_row(conn, sha=_sha(b"x"), src=str(elsewhere), size=1)
    assert blobs.upload_file(conn, other_fid, client=cli, content_path=str(here)) == (
        False, blobs.KB_CONTENT_MISMATCH_SAID)
    # 读不到的路径（相对路径、网络路径）：不碰
    assert blobs.upload_file(conn, other_fid, client=cli, content_path="原件.pdf") == (
        False, blobs.GIVEN_CONTENT_UNREADABLE_SAID)
    assert blobs.upload_file(conn, other_fid, client=cli, content_path=r"\\some-host\share\原件.pdf") == (
        False, blobs.GIVEN_CONTENT_UNREADABLE_SAID)
    assert _row(conn, other_fid)["oss_key"] == ""

    # 业务文件给 content_path：同一道 sha，键照旧是业务那一种
    loose = tmp_path / "料单.xls"
    loose.write_bytes(b"biz rows")
    biz = _business(conn, loose)
    wrong = tmp_path / "别的.xls"
    wrong.write_bytes(b"not the same")
    assert blobs.upload_file(conn, biz, client=cli, content_path=str(wrong)) == (
        False, blobs.GIVEN_CONTENT_MISMATCH_SAID)
    assert blobs.upload_file(conn, biz, client=cli, content_path=str(loose))[0]
    assert _row(conn, biz)["oss_key"].startswith(f"erpf/blobs/{_sha(b'biz rows')[:2]}/")


def test_resync_never_sends_a_kb_original_back(conn):
    store: dict = {}
    calls: list = []
    cli = _store_client(store, calls)
    data = b"%PDF original"
    fid, seed = _kb(conn, "原件.pdf", data)
    assert blobs.upload_file(conn, fid, client=cli)[0]
    before = _row(conn, fid)
    seed.write_bytes(b"%PDF edited in Word")
    os.utime(seed, (before["mtime"] + 60, before["mtime"] + 60))
    calls.clear()
    first = blobs.resync_if_changed(conn, fid, client=cli, local_path=str(seed))
    fresh = blobs.rows_for_resync(conn, [fid])[fid]
    batched = blobs.resync_if_changed(conn, fid, client=cli, local_path=str(seed), row=fresh)
    bare = {k: v for k, v in fresh.items() if k != "doc_kind"}
    no_kind = blobs.resync_if_changed(conn, fid, client=cli, local_path=str(seed), row=bare)
    after = _row(conn, fid)
    assert (after["sha256"], after["oss_key"], after["mtime"]) == (before["sha256"], before["oss_key"], before["mtime"])
    assert not any(c.startswith("PUT") for c in calls)
    assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'sync_cloud'").fetchone()[0] == 0
    assert fresh["doc_kind"] == KB_ORIGINAL_KIND, "批量取的那一行带 doc_kind"
    assert first == batched == (False, blobs.KB_NO_RESYNC_SAID)
    assert no_kind == (False, blobs.KB_NO_RESYNC_SAID), "交来的行没带 doc_kind 也认得出"


def test_materialize_skips_the_local_change_step_for_kb_rows(conn):
    """业务文件「本机改过、比基准新、内容不同」时读本机那份；原件不认这一步——照哈希核缓存、取云端那份。"""
    store: dict = {}
    cli = _store_client(store)
    data = b"%PDF the original"
    fid, seed = _kb(conn, "原件.pdf", data)
    assert blobs.upload_file(conn, fid, client=cli)[0]
    base = _row(conn, fid)["mtime"]
    seed.write_bytes(b"%PDF changed locally")
    os.utime(seed, (base + 120, base + 120))
    assert blobs.has_unsynced_local_change(_row(conn, fid), str(seed)), "按业务文件的判法，这一份算本机改过"
    path, note = blobs.materialize(conn, {"id": fid}, client=cli)
    assert Path(path) != seed and Path(path).read_bytes() == data
    assert "本机改过" not in note
    # 调用方交来一份旧行、上面写着别的单据类型：doc_kind 以库为准（`_full_row`），照样按原件走
    stale, _note = blobs.materialize(conn, {"id": fid, "doc_kind": "contract"}, client=cli)
    assert stale == path


# ---------------------------------------------------------------- 补传

def test_upload_pending_leaves_kb_rows_to_the_knowledge_side(conn, tmp_path, monkeypatch):
    store: dict = {}
    cli = _store_client(store)
    monkeypatch.setattr(oss, "load_client", lambda transport=None: cli)
    loose = tmp_path / "合同.xls"
    loose.write_bytes(b"business")
    biz = _business(conn, loose)
    kb = _kb_row(conn, sha=_sha(b"elsewhere"), src=str(tmp_path / "别处" / "x.pdf"), size=9)
    ok, bad, said = blobs.upload_pending(conn)
    assert (ok, bad) == (1, 0), said
    assert _row(conn, biz)["oss_key"] and _row(conn, kb)["oss_key"] == ""
    assert not any(k.startswith("erpf/blobs/kb/") for k in store)


# ---------------------------------------------------------------- 取件：还没上云的原件只交没被改过的种子（2026-11-08 复核）

def test_materialize_hands_out_a_kb_seed_only_while_it_is_unchanged(conn, tmp_path, monkeypatch):
    """原件还没上云、这一次也没传上去：种子被人改过就不拿它当原件交出去。两种「没传上去」都一样——
    内容对不上被 `upload_file` 拒了的那一次，和云存储没配好、`upload_file` 一个字节都没读就退回来的那一次
    （原先这两条都把改过的种子交出去，只接一句「还没上云」：原件只读那一道在取件这一侧漏了）。
    种子没被改过、只是这一次传不上去：照旧交种子并说还没上云（计划「传不成交种子」）。业务文件那一条一个字不变。"""
    store: dict = {}
    cli = _store_client(store)
    data = b"%PDF the registered original"
    fid, seed = _kb(conn, "原件.pdf", data)
    seed.write_bytes(b"%PDF somebody rewrote the seed")
    assert blobs.materialize(conn, {"id": fid}, client=cli) == ("", blobs.KB_SEED_CHANGED_SAID)
    assert store == {} and _row(conn, fid)["oss_key"] == ""

    monkeypatch.setattr(oss, "load_client", lambda transport=None: None)          # 云存储没配好
    assert blobs.materialize(conn, {"id": fid}) == ("", blobs.KB_SEED_CHANGED_SAID)

    def unreadable(_path):
        raise OSError("拒绝访问")

    real_sha = blobs.content_sha256
    monkeypatch.setattr(blobs, "content_sha256", unreadable)      # 不用 monkeypatch.undo()：那会连 conftest 的隔离一起撤掉
    assert blobs.materialize(conn, {"id": fid}) == ("", blobs.KB_SEED_UNREADABLE_SAID)
    monkeypatch.setattr(blobs, "content_sha256", real_sha)

    seed.write_bytes(data)                                                         # 种子放回登记时那一份
    path, said = blobs.materialize(conn, {"id": fid})
    assert Path(path) == seed, said
    assert said.startswith("这份文件还没上云（") and said.endswith("暂时读的是本机那份。"), said

    loose = tmp_path / "合同.xls"                                                  # 业务文件：照旧交本机那份
    loose.write_bytes(b"business v1")
    biz = _business(conn, loose)
    loose.write_bytes(b"business v2, edited before it ever reached the cloud")
    path, _said = blobs.materialize(conn, {"id": biz})
    assert Path(path) == loose
